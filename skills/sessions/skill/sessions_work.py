"""adopt, forget, queue, job and jobs.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sessions_jobs  # beside this script: job stages (spec 2026-10-15 stage 2)
import sessions_next  # beside this script: next lines as jobs (stage 4)
import sessions_projects  # beside this script: projects' counting, date check and holds (spec 2026-10-16)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import (
    _age, ASKS_MAX, CLOSE_IDLE_MINUTES, _clock, EVENTS_DIR, FILES_DIR, find_transcript, FORMER_IDS_MAX, JOB_ACTIONS, JOB_HANDLE, _line, MERGE_NOTE,
    _cut_text, _one_line, NOT_SET_UP, TRIAGE_OVER, ORIGIN_WORDS, _plural, process_state, QUEUE_DONE_MAX, _queue_items, Queued,
    _parse_stamp, read_title, Record, Refusal, ROLE_UNREADABLE, SESSION_ID, _stamp, State, TEMP_MAX_AGE, _trim_job,
    Who)
from sessions_agreement import _script_path
from sessions_files import (
    asks_on_user, once_saved, stuck_on_user,
    forget_session_file, _input_text, last_ask_id, last_job_id, load_session_files, _own_key, _payload, _reading, SessionFile,
    _unlink_once_saved, _unlink_text_file_once_saved, _writing)
from sessions_coordination import (
    Coordinator, holder_record, _next_queue_id, project_coordinator, _queue_data, queued_for, _queued_of,
    _save_coordinator)
from sessions_directory import (
    build_directory, Caller, Directory, find_caller, _holder_name, _identity, _mine, _owner_name, resolve_session,
    _session_caller)
from sessions_project_commands import (
    _after_targets, _job_links, _link_facts, _link_tags, _link_words, _linked_line, _print_kept, _project_named)
from sessions_external import _one_line as external_one_line, frame_external, title_of
from sessions_handover import _ids_of, _queued_handle, _refuse_unbuilt, _write_own
from sessions_park import park_key
from sessions_setup import _git
from sessions_decisions import print_decisions
from sessions_workload import _ids_of as conversation_ids, session_work


def _closed_named(root: Path, directory: Directory, files: Mapping[str, SessionFile], key: str) -> Who | None:
    """The one closed session's file under this name (its title, else its registered name), for adopt and forget
    when the name also belongs to a running session (review D3: the user renamed the new conversation first)."""
    found = []
    for sid, file in files.items():
        if sid in directory.aliases:
            continue  # running, or carried over by a running conversation
        transcript = find_transcript(root, sid)
        name = (read_title(transcript, sid) if transcript else None) or file.name
        if name and name.casefold() == key.strip().casefold():
            found.append(Who(name, sid))
    if len(found) > 1:
        raise Refusal(f'{len(found)} closed sessions are called {key.strip()}: name one by the start of its id '
                      f'({", ".join(who.session_id[:8] for who in found)}).')
    return found[0] if found else None


def _closed_target(root: Path, directory: Directory, files: Mapping[str, SessionFile], key: str) -> Who:
    """The session adopt or forget names: as resolve_session finds it, except that a name a running session and a
    closed one share means the closed one (review D3)."""
    try:
        who = resolve_session(directory, key, files=files)
    except Refusal:
        closed = _closed_named(root, directory, files, key)
        if closed is None:
            raise
        return closed
    if who.session_id in directory.aliases:
        return _closed_named(root, directory, files, key) or who
    return who


def run_adopt(root: Path, env: Mapping[str, str], now: datetime, session: str | None,
              state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`adopt`: this conversation takes over a closed session's role, on the user's word only (spec D2): its note,
    status line and wait where this one has none, its open requests before this one's own, its finished queue ids,
    its commands for the user (renumbered), its starts of the open day (as `adopted`, so the day's count holds and no
    grant is spent: S19), and its ids, so its queued work and the requests naming it follow. Its file goes once this
    one is written. Grants do not move: the coordinator grants again."""
    caller = _session_caller(root, env)
    directory = build_directory(root, env, now, state_of, caller=caller)
    if caller.session_id not in directory.aliases:
        raise Refusal('This conversation is not among the running sessions here: adopt from the one taking the role.')
    files = load_session_files(caller.root)
    who = _closed_target(root, directory, files, session or '')
    now_id = directory.aliases.get(who.session_id)
    if now_id == caller.session_id:
        earlier = ' (an id it had before, or one it adopted)' if who.session_id != caller.session_id else ''
        raise Refusal(f'{who.name} is this conversation already{earlier}.')
    if now_id is not None:
        raise Refusal(f'{who.name} is running: adopt only a closed session.')
    theirs = files.get(who.session_id)
    if theirs is None:
        raise Refusal(f'{who.name} has no file in this project to adopt.')
    mine, previous = _mine(caller, files)
    coordinator = project_coordinator(caller.root)
    day = coordinator.day if coordinator is not None else None
    payload = {**_payload(mine, caller.session_id), **_identity(root, env, caller, now)}
    adopted = _payload(theirs, theirs.session_id)
    said: list[str] = []
    if payload['note'] is None and theirs.note:
        payload['note'] = theirs.note
        said.append('its note')
    elif theirs.note:
        said.append(f'kept your note (its note: {theirs.note})')
    if payload['status'] is None and adopted['status'] is not None:
        payload['status'] = adopted['status']
        said.append('its status line')
    if adopted['backlog']:
        before = ', before your own' if payload['backlog'] else ''
        payload['backlog'] = adopted['backlog'] + payload['backlog']
        said.append(_plural(len(adopted['backlog']), 'open request') + before)
    if payload['waiting'] is None and theirs.waiting is not None:
        payload['waiting'] = adopted['waiting']
        said.append(f'its wait on {theirs.waiting.on_name}')
    queued = _queued_of(coordinator, theirs.session_id, theirs)
    if queued:
        said.append(_plural(len(queued), 'queued item'))
    payload['queueDone'] = sorted({*payload['queueDone'], *theirs.queue_done})[-QUEUE_DONE_MAX:]
    held = mine.asks if mine is not None else ()
    last = max([mine.ask_last if mine is not None else 0, *(item.id for item in held),
                last_ask_id(caller.root)])  # d111: carried asks take new project-wide ids
    room = max(0, ASKS_MAX - len(held))
    carried, dropped = theirs.asks[:room], theirs.asks[room:]
    for number, item in enumerate(carried, last + 1):
        payload['asks'].append({'id': number, 'run': item.run, 'why': item.why, 'at': item.at,
                                **({'job': item.job} if item.job is not None else {}),
                                **({'blocks': item.blocks} if item.blocks is not None else {}),  # job ids survive adopt
                                **({'detail': item.detail} if item.detail else {}),
                                **({'atPc': True} if item.at_pc else {})})
    payload['askLast'] = last + len(carried)  # d111: the adopted session's ask_last stays held, carried or not
    if carried:
        handles = ', '.join(f'a{number}' for number in range(last + 1, last + 1 + len(carried)))
        said.append(_plural(len(carried), 'command') + f' for the user, now {handles}')
    today = day.id if day is not None and day.open else None
    starts = [{'day': start.day, 'task': start.task, 'at': start.at, 'by': 'adopted'}
              for start in theirs.starts if today is not None and start.day == today]
    if starts:
        payload['starts'] += starts
        said.append(_plural(len(starts), 'start') + ' today')
    former = [sid for sid in (*theirs.former_ids, theirs.session_id) if sid != caller.session_id]
    payload['formerIds'] = ([sid for sid in payload['formerIds'] if sid not in former] + former)[-FORMER_IDS_MAX:]
    _write_own(caller, payload, previous, f'adopt {who.name}', absorbs=theirs.session_id,
               carried_asks={item.id: number for number, item in enumerate(carried, last + 1)})
    lines = [f'Adopted {who.name} ({theirs.session_id[:8]}): {"; ".join(said) or "its ids alone"}.']
    if dropped:
        lines.append(f'Not carried (at most {ASKS_MAX} wait): {"; ".join(item.run or item.why for item in dropped)}. Tell the '
                     'user.')
    if coordinator is not None and coordinator.holder == theirs.session_id:
        lines.append("It held this project's coordinator role: register --coordinator takes it, if the user asks.")
    if who.name != theirs.session_id[:8]:
        lines.append(f'Ask the user to rename this conversation "{who.name}" (/rename).')
    print('\n'.join(lines + rebuild_steps(root, theirs)))
    return 0


HANDOFFS = ('cide', 'handoffs')  # <config root>/<these>/<session id>/: hooks/compact-handoff.py HANDOFFS
USED_NOTE = 'handoff.used-*.md'  # a fed note, renamed by hooks/compact-handoff.py


def handoff_note(root: Path, file: SessionFile) -> Path | None:
    """A session's handoff note: its live handoff.md under its id or a former one, newest id first; else its newest
    used note. The path alone: never read."""
    folders = [root.joinpath(*HANDOFFS, sid) for sid in (file.session_id, *reversed(file.former_ids))
               if SESSION_ID.fullmatch(sid)]
    for folder in folders:
        if (folder / 'handoff.md').is_file():
            return folder / 'handoff.md'
    used: list[tuple[float, Path]] = []
    for folder in folders:
        for path in folder.glob(USED_NOTE) if folder.is_dir() else ():
            with contextlib.suppress(OSError):
                used.append((path.stat().st_mtime, path))
    return max(used)[1] if used else None


def rebuild_steps(root: Path, file: SessionFile) -> list[str]:
    """How a conversation that took over a closed session's role rebuilds its context from durable sources (adopt and
    recover-prompt print these; GitHub #43). Names the handoff note's path, never its contents."""
    script = f'python "{_script_path(root)}"'
    status = file.status
    said = ((f'"{status.doing}"' + (f' (next: {"; ".join(status.next)})' if status.next else ''))
            if status is not None else 'none recorded')
    note = handoff_note(root, file)
    return ['Rebuild its context from durable sources only, in this order:',
            f"- Its open jobs: {script} jobs (yours once adopted), then {script} job j<id> for each one's facts.",
            f'- Its backlog: {script} backlog.',
            f'- Its last status line: {said}.',
            *([f'- Its handoff note: {note.as_posix()} (read it).'] if note is not None else []),
            '- The memory index (MEMORY.md): read only its lines on this part, and the files they name.',
            "Read only the files those name. Honour the project's confidentiality rules.",
            'Report to the coordinator in three lines: who you are, what you hold, what you would do next.',
            f'Start no work until {script} go says go.']


def run_recover_prompt(root: Path, env: Mapping[str, str], now: datetime, session: str | None,
                       state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`recover-prompt`: a paste-ready prompt for a new session here to adopt a closed session and rebuild its context
    (GitHub #43: its transcript gone, its role kept). Writes nothing; the name resolves as adopt's does."""
    caller = find_caller(root, env)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    directory = build_directory(root, env, now, state_of, caller=caller)
    files = load_session_files(caller.root)
    who = _closed_target(root, directory, files, session or '')
    if who.session_id in directory.aliases:
        raise Refusal(f'{who.name} is running: recover only a closed session.')
    theirs = files.get(who.session_id)
    if theirs is None:
        raise Refusal(f'{who.name} has no file in this project to recover.')
    present = any(find_transcript(root, sid) is not None for sid in (theirs.session_id, *theirs.former_ids))
    head = (f'{who.name}: its transcript exists, so resuming it (/resume) may be better than this prompt.' if present
            else f'{who.name} ({theirs.session_id[:8]}): its transcript is gone. Paste the prompt below into a new '
                 'session in this project.')
    state = 'closed' if present else 'lost'
    print('\n'.join([head, '', f'You take over the session "{who.name}", whose conversation is {state}. In order:',
                     f'Run python "{_script_path(root)}" adopt "{who.name}" (the user agreed by pasting this).',
                     *rebuild_steps(root, theirs)]))
    return 0


def run_forget(root: Path, env: Mapping[str, str], now: datetime, session: str | None,
               state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`forget`: delete a closed session's file, its role note and history with it, on the user's word only. A
    running session, under any id it has had, and the coordinator's holder are refused."""
    caller = _session_caller(root, env)
    directory = build_directory(root, env, now, state_of, caller=caller)
    files = load_session_files(caller.root)
    who = _closed_target(root, directory, files, session or '')
    now_id = directory.aliases.get(who.session_id)
    own = files.get(caller.session_id)
    # A copy adopt could not delete (review D4): this conversation holds its role in its own file already.
    leftover = (now_id == caller.session_id and who.session_id != caller.session_id and own is not None
                and who.session_id in own.former_ids)
    if now_id is not None and not leftover:
        as_now = f' (as {directory.display[now_id]})' if now_id != who.session_id else ''
        raise Refusal(f'{who.name} is running{as_now}: forget only a closed session.')
    coordinator = project_coordinator(caller.root)
    if coordinator is not None and coordinator.holder == who.session_id:
        raise Refusal(f"{who.name} holds this project's coordinator role: hand the role on first.")
    file = files.get(who.session_id)
    if file is None:
        raise Refusal(f'{who.name} has no file in this project to forget.')
    forget_session_file(caller.root, file.session_id, _stamp(now))
    print(f'Forgot {who.name}: its file is deleted.')
    return 0


def run_queue(root: Path, env: Mapping[str, str], now: datetime, session: str | None, job: str | None = None,
              text_file: str | None = None, drop: str | None = None,
              state_of: Callable[[int, int | None], State] = process_state, project: str | None = None,
              phase: str | None = None, text: str | None = None) -> int:
    """`queue`: the coordinator records work for a session, running or closed, without a message (no turn of its
    context), lists what it holds, or drops an item. The session sees each item in its backlog as j<id>. Any other
    session of the project files work the same way with --job, and listing and --drop stay the coordinator's (D3,
    spec 2026-10-17: `_queue_for_peer`)."""
    if drop is not None and (job is not None or text_file is not None or text is not None):
        raise Refusal('--drop takes nothing else: drop an item, or queue one.')
    if (text_file is not None or text is not None) and job is None:
        raise Refusal('--text and --text-file need --job: the job in one line, the text for the rest.')
    if text_file is not None and text is not None:
        raise Refusal('Give --text or --text-file, not both.')
    if (project is not None or phase is not None) and job is None:
        raise Refusal('--project and --phase go with --job: the queued job is linked as it is recorded.')
    _link_words(project, phase)
    caller = _session_caller(root, env, unreadable=ROLE_UNREADABLE, writes=job is not None or drop is not None)
    coordinator = project_coordinator(caller.root)
    if coordinator is None:
        raise Refusal("This project has no coordinator: queue records work in a project that has one (/sessions, §8).")
    holder = holder_record(coordinator, caller.records, state_of)
    if holder is None or caller.own is None or holder.pid != caller.own.pid:
        return _queue_for_peer(root, env, now, caller, coordinator, holder, session, job, text_file, drop, state_of,
                               project, phase, text)
    directory = build_directory(root, env, now, state_of, caller=caller)
    files = load_session_files(caller.root)
    who = resolve_session(directory, session or '', files=files)
    if who.session_id == holder.session_id:
        raise Refusal('The coordinator does no project work: queue it for the session that will do it.')
    ids, done = _ids_of(who.session_id, directory, files)
    items = queued_for(coordinator, ids, done)
    current = _queue_items(coordinator.data)
    if drop is not None:
        number = _queued_handle(drop)
        target = next((item for item in items if item.id == number), None)
        if target is None:
            raise Refusal(f'{who.name} has no queued j{number}: queue {who.name} lists what it has.')
        if target.external is not None:  # j58 R28: one drop path for outside work
            raise Refusal(f'j{number} is outside work: sessions.py external drop j{number} drops it.')
        with _writing(caller.root) as conn:  # D4: a command's drop closes it, after-target or not
            store.close_job(conn, number, 'dropped', _stamp(now), 'command', 'dropped from the queue')
        kept = {key: (name, [item for item in held if item.id != number]) for key, (name, held) in current.items()}
        kept_open = _save_coordinator(caller, {**coordinator.data, 'queue': _queue_data(kept)}, f'drop j{number}', now)
        print(f'Dropped j{number} for {who.name}: {target.job}.')
        _print_kept(caller, kept_open)
        return 0
    if job is None:
        print(f'{who.name}: nothing queued.' if not items else '\n'.join(
            [f'{who.name}:'] + [f'  {item.handle}  {item.job}  (queued {_clock(item.queued)}'
                                + (f' by {item.sender.name}' if item.sender is not None else '') + ')'
                                if item.external is None else
                                f'  {item.handle}  {item.job}  (from outside {item.external}, unverified)'
                                for item in items]))
        return 0
    text = _input_text(text_file, 'text') if text_file is not None else text or ''
    line, text = _trim_job(job, text)
    text = _cut_text(text, 'ask the coordinator for the rest')
    joins = _project_named(caller, project)
    number = _next_queue_id(coordinator.data, files, last_job_id(caller.root))
    key = park_key(who.session_id, directory.files.get(who.session_id) or files.get(who.session_id))  # review F1
    _, held = current.get(key, (who.name, []))
    current[key] = (who.name, held + [Queued(id=number, job=line, text=text, queued=_stamp(now))])
    kept_open = _save_coordinator(caller, {**coordinator.data, 'queue': _queue_data(current), 'queueLast': number},
                                  f'queue the work for {who.name}', now)
    if joins is not None:  # C1: after the save, on the same transaction; the queue's own rows never carry it
        with _writing(caller.root) as conn:
            store.link_job(conn, number, joins['id'], None if phase in (None, 'none') else phase)
    if text_file is not None:
        _unlink_text_file_once_saved(Path(text_file))
    print(f'Queued for {who.name} as j{number}: {line}. It sees it in its backlog; grant it when its turn comes.')
    if joins is not None:
        print(_linked_line(number, joins, None if phase in (None, 'none') else phase))
    _print_kept(caller, kept_open)
    once_saved(lambda: print_decisions(caller.root, env, line))  # never changes the queue
    return 0


def _queue_for_peer(root: Path, env: Mapping[str, str], now: datetime, caller: Caller, coordinator: Coordinator,
                    holder: Record | None, session: str | None, job: str | None, text_file: str | None,
                    drop: str | None, state_of: Callable[[int, int | None], State], project: str | None,
                    phase: str | None, text: str | None = None) -> int:
    """`queue` from a session that is not the coordinator (D3): it files work for another session of the project,
    running or closed, and nothing is sent, so nothing wakes it. One queued job under that session with the caller as
    its sender, written in this command's transaction (store.queue_work); never through the coordinator's record,
    which would name the coordinator as every new item's sender. The receiver sees it in its backlog, `from` the
    caller. Listing a queue and --drop stay the coordinator's."""
    if job is None or drop is not None:
        raise Refusal(f"Listing a queue and --drop are the coordinator's, and "
                      f'{_holder_name(root, coordinator, caller.records)} is the coordinator, not this session. To file '
                      'work for another session: queue SESSION --job "<one line>" (--text-file for the rest).')
    directory = build_directory(root, env, now, state_of, caller=caller)
    files = load_session_files(caller.root)
    who = resolve_session(directory, session or '', files=files)
    if holder is not None and who.session_id == holder.session_id:
        raise Refusal('The coordinator does no project work: send it a message instead.')
    if directory.aliases.get(who.session_id, who.session_id) == directory.aliases.get(caller.session_id,
                                                                                     caller.session_id):
        raise Refusal('A session files no work for itself: job new "<title>" adds to its own.')
    text = _input_text(text_file, 'text') if text_file is not None else text or ''
    line, text = _trim_job(job, text)
    text = _cut_text(text, "the rest is in the sender's conversation")
    joins = _project_named(caller, project)
    mine, _ = _mine(caller, files)
    key = park_key(who.session_id, directory.files.get(who.session_id) or files.get(who.session_id))  # as the queue
    sender_name = directory.display.get(directory.aliases.get(caller.session_id, caller.session_id)) or \
        caller.session_id[:8]
    with _writing(caller.root) as conn:
        number = store.queue_work(conn, key, who.name, _own_key(conn, caller, mine), caller.session_id, sender_name,
                                  line, text, _stamp(now))
        if joins is not None:
            store.link_job(conn, number, joins['id'], None if phase in (None, 'none') else phase)
    if text_file is not None:
        _unlink_text_file_once_saved(Path(text_file))
    print(f'Queued for {who.name} as j{number}: {line}. It is in its backlog, from you; nothing was sent to wake it.')
    if joins is not None:
        print(_linked_line(number, joins, None if phase in (None, 'none') else phase))
    once_saved(lambda: print_decisions(caller.root, env, line))  # never changes the queue
    return 0


def _job_progress(row) -> str:
    if not row['plan_file']:
        return row['stage']
    total = row['plan_total']
    return f"{row['stage']} {row['plan_done'] or 0}/{total if total is not None else '?'}"


def _job_sender(row) -> str | None:
    """Who a job came from: a handover's sender, or the session that filed queued work (D3; the coordinator's own
    queued items name none), or the outside harness that sent it (j58, its name re-cleaned: the database is
    same-user writable); None for the rest."""
    if row['origin'] == 'queued':
        return row['origin_name'] or None
    if row['origin'] == 'external':
        return external_one_line(row['origin_name'] or '') or None
    return None if row['origin'] in ORIGIN_WORDS else (row['origin_name'] or (row['origin_id'] or '')[:8])


def _job_origin(row) -> str:
    sender = _job_sender(row)
    if row['origin'] == 'queued':
        return f'queued from {sender}' if sender else ORIGIN_WORDS['queued']
    if row['origin'] == 'external':  # j58 R18
        return f'from outside {sender}' if sender else ORIGIN_WORDS['external']
    return ORIGIN_WORDS.get(row['origin']) or f"from {sender}"


def _job_title(row) -> str:
    """A job's title to print; an outside job's re-cleaned (same-user writable database, j58)."""
    if row['origin'] == 'external':
        return title_of(row['title'] or '')
    return row['title'] or '(no title)'


def _job_shown(row, block: str) -> str:
    """`job`'s show of one job: an outside job's text first, framed (EXTERNAL_HEADER, body behind `  | `), then its
    block, ours; any other job's block alone."""
    if row['origin'] != 'external':
        return block
    return frame_external(row['origin_name'] or '', row['text'] or row['title'] or '') + '\n' + block


def _job_waiting(row, files: Mapping[str, SessionFile]) -> str | None:
    """Needs you (J35): the owner's state, shown on its current job."""
    file = files.get(row['owner_id']) if row['current'] else None
    if file is None:
        return None
    if asks_on_user(file.asks) or stuck_on_user(file.status, file.asks):  # j142: answered: its session's
        return 'you'
    return file.waiting.on_name if file.waiting is not None else None


def _job_line(row, now: datetime, files: Mapping[str, SessionFile], owner: str | None = None,
              place: int | None = None, links: Sequence[str] = (), lead: Sequence[str] = ()) -> str:
    """`lead`: tags shown before the title, in brackets (the board's facts: a long title's cut never takes them)."""
    tags = [owner] if owner else []
    if row['closed_at']:
        tags.append(f"{row['closed_how']} {_age(row['closed_at'], now)} ago")
    else:
        if row['current'] or row['set_aside']:
            tags.append('current' if row['current'] else 'set aside')
        if place:
            tags.append(f'next {place}')
        tags.append(f"{_age(row['stage_at'] or row['created_at'], now)} in {row['stage']}")
    tags.append(_job_origin(row))
    waiting = None if row['closed_at'] else _job_waiting(row, files)
    if waiting:
        tags.append(f'waiting on {waiting}')
    tags += links
    front = f"  [{'; '.join(lead)}]" if lead else ''
    return f"j{row['id']}  {_job_progress(row)}{front}  {_job_title(row)}  ({'; '.join(tags)})"


def _job_block(row, now: datetime, files: Mapping[str, SessionFile], history=None, owner: str | None = None,
               links: Sequence[str] = ()) -> str:
    lines = [_job_line(row, now, files, owner, links=links)]
    if row['plan_file']:
        lines.append(f"   plan {row['plan_file']}" + (f", task {row['plan_task']}" if row['plan_task'] else ''))
    if history is not None:
        lines.append('   history:')
        lines += [f"   {item['at'].replace('T', ' ').rstrip('Z')[:16]}  {item['stage']}  {item['by']}"
                  + (f"  {item['note']}" if item['note'] else '') for item in history]
    return '\n'.join(lines)


def _job_words(words: list[str]) -> tuple[int | None, str | None, str | None]:
    """`job`'s words: [j<id>] [done | drop | current | reopen], or new "<title>"."""
    rest, handle = list(words), None
    if rest and JOB_HANDLE.fullmatch(rest[0]):
        handle = int(rest.pop(0)[1:])
    if not rest:
        return handle, None, None
    if len(rest) == 1 and rest[0] in JOB_ACTIONS:
        return handle, rest[0], None
    if handle is None and len(rest) == 2 and rest[0] == 'new':
        return None, 'new', _line('new', rest[1])
    raise Refusal('job takes [j<id>] [done | drop | current | reopen], or new "<title>", with --stage, --title, '
                  '--merge, '
                  '--project with --phase, or --after.')


def _reopen(conn: store.Connection, key: int | None, number: int | None, stamp: str) -> int:
    """`job j<id> reopen` (CIDE #19): a job closed by mistake open again, at the stage it had, and current."""
    if number is None:
        raise Refusal('job reopen takes the closed job: job j<id> reopen.')
    found = store.job(conn, number)
    if found is None or found['owner'] != key:
        raise Refusal(f'j{number} is not a job of yours (sessions.py jobs --all lists them).')
    if found['closed_at'] is None:
        raise Refusal(f'j{number} is open: nothing to reopen.')
    if found['origin'] == 'external' and found['closed_how'] == 'dropped':  # j58 R27: the coordinator's drop stands
        raise Refusal(f'j{number} is outside work that was dropped: it stays dropped.')
    stage = store.reopen_job(conn, number, stamp, 'session')
    print(f"Reopened j{number} at {stage}, your current job: {found['title']}.")
    return 0


def _own_open(conn: store.Connection, key: int, number: int):
    found = store.job(conn, number)
    if found is None or found['closed_at'] is not None or found['owner'] != key:
        raise Refusal(f'j{number} is not an open job of yours (sessions.py jobs lists them).')
    return found


def _agent_seen(root: Path, env: Mapping[str, str], now: datetime, seen: str) -> int:
    """The mod's report of an agent, on the session's current job. None current: nothing, no error."""
    caller = _session_caller(root, env, writes=True)
    mine, _ = _mine(caller, load_session_files(caller.root))
    with _writing(caller.root) as conn:
        key = _own_key(conn, caller, mine)
        found = store.current_job(conn, key) if key is not None else None
        if found is not None:
            store.keep_agent_level(conn, found['id'], seen)
    return 0


def run_job(root: Path, env: Mapping[str, str], now: datetime, words: Iterable[str] = (), stage: str | None = None,
            title: str | None = None, merge: str | None = None, event_file: str | None = None,
            project: str | None = None, phase: str | None = None, after: list[str] | None = None,
            state_of: Callable[[int, int | None], State] = process_state, agent_seen: str | None = None,
            why: str | None = None) -> int:
    """`job`: this session's current job, or one by handle with its history; the session's corrections (spec stage
    2): --stage (any direction), done, drop, new, current, reopen (CIDE #19), --merge, --title; its project and phase, and what it
    comes after (projects spec). --event-file, --agent-seen: the mod's reports."""
    words = list(words)
    if agent_seen is not None:
        if words or any(value is not None for value in (stage, title, merge, event_file, project, phase, after, why)):
            raise Refusal('--agent-seen takes nothing else.')
        return _agent_seen(root, env, now, agent_seen)
    if event_file is not None:
        if words or any(value is not None for value in (stage, title, merge, project, phase, after, why)):
            raise Refusal('--event-file takes nothing else.')
        return _job_event(root, env, now, event_file)
    handle, action, new_title = _job_words(words)
    if why is not None and (action != 'drop' or not _one_line(why).strip()):
        raise Refusal('--why is the reason for a drop, one line: job j<id> drop --why "<reason>".')
    if action == 'new' and (project is not None or phase is not None or after is not None):
        raise Refusal('job new makes the job; link it in a second command (job --project p<id>, job --after j<id>).')
    changes = [name for name, value in (('an action', action), ('--stage', stage), ('--title', title),
                                        ('--merge', merge), ('--project' if project is not None else '--phase',
                                                             project if project is not None else phase),
                                        ('--after', after)) if value is not None]  # P8: a project and phase, one
    if len(changes) > 1:
        raise Refusal(f'One change at a time: {" and ".join(changes)} given.')
    _link_words(project, phase, phase_alone=True)
    targets = _after_targets(after) if after is not None else None
    caller = _session_caller(root, env, writes=bool(changes))
    files = load_session_files(caller.root)
    mine, _ = _mine(caller, files)
    if project is not None or phase is not None or targets is not None:
        return _job_links(root, env, now, caller, mine, handle, project, phase, targets, state_of)
    if not changes:
        history = None
        with _reading(caller.root) as conn:
            if handle is not None:
                found = store.job(conn, handle) if conn is not None else None
                if found is None:
                    raise Refusal(f'There is no j{handle} (sessions.py jobs --all lists them).')
                history = store.history(conn, handle)
            else:
                key = _own_key(conn, caller, mine, make=False) if conn is not None else None
                found = store.current_job(conn, key) if key is not None else None
            links = _link_tags(found, *_link_facts(conn)) if found is not None and conn is not None else []
        if history is not None:
            owner = _owner_name(root, build_directory(root, env, now, caller=caller), found['owner_id'])
            print(_job_shown(found, _job_block(found, now, files, history, owner, links)))
        else:
            print(_job_shown(found, _job_block(found, now, files, links=links)) if found is not None
                  else 'No current job.')
        return 0
    stamp = _stamp(now)
    with _writing(caller.root) as conn:
        key = _own_key(conn, caller, mine)
        if action == 'new':
            named = (None if sessions_jobs.UNTITLED.fullmatch(new_title)
                     else sessions_next.job_named(new_title, store.open_jobs(conn, key)))
            if named is not None:  # R46: a listed job of that title, not a twin
                store.make_current(conn, named, stamp)
                print(f"j{named} is your current job: {store.job(conn, named)['title']}.")
                return 0
            number = store.new_job(conn, key, new_title, 'intake', stamp, 'session', current=True)
            print(f'j{number} is your current job: {new_title}.')
            return 0
        if action == 'reopen':
            return _reopen(conn, key, handle, stamp)
        found = _own_open(conn, key, handle) if handle is not None else store.current_job(conn, key)
        if found is None:
            raise Refusal('You have no current job: name one by its handle (sessions.py jobs lists yours).')
        number = found['id']
        if stage is not None:
            if stage not in store.STAGES[:-1]:
                raise Refusal(f'--stage is one of {", ".join(store.STAGES[:-1])}; a finished job: job done.')
            store.set_stage(conn, number, stage, stamp, 'session', 'correction')
            print(f'j{number} is at {stage}.')
        elif title is not None:
            store.set_fields(conn, number, title=_line('--title', title))
            print(f'j{number} is called {_one_line(title)}.')
        elif merge is not None:
            match = JOB_HANDLE.fullmatch(merge.strip())
            target = _own_open(conn, key, int(match.group(1))) if match is not None else None
            if target is None or target['id'] == number:
                raise Refusal(f'--merge names another open job of yours, j<id>: {merge} is not one.')
            store.close_job(conn, number, 'merged', stamp, 'session', MERGE_NOTE.format(target=target['id']))
            store.make_current(conn, target['id'], stamp)
            print(f"Merged j{number} into j{target['id']}, now current: {target['title']}.")
        elif action == 'current':
            store.make_current(conn, number, stamp)
            print(f"j{number} is your current job: {found['title']}.")
            holds = sessions_projects.held(store.after_edges(conn)).get(number, [])
            if holds:  # the person's word outranks the order: started, and said
                waits_on = ', '.join(f"j{edge['after']}" for edge in holds)
                print(f'j{number} comes after {waits_on}, still open: started on the word given.', file=sys.stderr)
        else:
            if action == 'done':
                _refuse_unbuilt(found)
            how = 'done' if action == 'done' else 'dropped'
            store.close_job(conn, number, how, stamp, 'session', _line('--why', why) if why is not None else '')
            promoted = store.current_job(conn, key)
            print(f"Closed j{number} ({how}): {found['title']}."
                  + (f" Current: j{promoted['id']}." if promoted is not None else ''))
    return 0


def run_triage(root: Path, env: Mapping[str, str], now: datetime, words: Iterable[str] = ()) -> int:
    """`triage done` (j161 4b, R7): the session's triage turn ends with it. Stamps today and its current open-job count
    in the coordinator's data (`triage[conversationId] = {date, count}`), so the board raises no triage line until the
    count rises by TRIAGE_OVER // 2 or a day passes. Refused for a caller that is no session of this project, and in a
    project with no coordinator (the stamp has no home)."""
    if list(words) != ['done']:
        raise Refusal('triage takes done: sessions.py triage done, at the end of your triage turn.')
    caller = _session_caller(root, env, need_records=False)
    coordinator = project_coordinator(caller.root)
    if coordinator is None:
        raise Refusal('This project has no coordinator: the triage stamp lives in its record, so nothing was written.')
    directory = build_directory(root, env, now, caller=caller)
    session_id = directory.aliases.get(caller.session_id, caller.session_id)
    work = session_work(caller.root, directory, coordinator, now).get(session_id)
    if work is None or not {session_id, caller.session_id} & set(load_session_files(caller.root)):
        raise Refusal('This session is not registered in this project: register it first (sessions.py register).')
    today = now.astimezone().date().isoformat()
    with _writing(caller.root) as conn:
        written = store.set_triage_stamp(conn, session_id, work.open_jobs, today)  # jobs only, as triage_due (M-c)
    if not written:
        raise Refusal('This project has no coordinator record: nothing was written.')
    print(f'Triage stamped for {today}: {work.open_jobs} open jobs. The board raises triage again if the count rises '
          f'by {TRIAGE_OVER // 2} or tomorrow.')
    return 0


def _same_folder(first: Path, second: Path) -> bool:
    return os.path.normcase(os.path.realpath(first)) == os.path.normcase(os.path.realpath(second))


def _sweep_events(folder: Path, keep: Path) -> None:
    """Event files a day old (a run failed twice): their moment has passed; never replayed (R30)."""
    for path in folder.glob('*.json'):
        with contextlib.suppress(OSError):
            if path != keep and time.time() - path.stat().st_mtime > TEMP_MAX_AGE.total_seconds():
                path.unlink()


def _job_event(root: Path, env: Mapping[str, str], now: datetime, event_file: str) -> int:
    """`job --event-file`: the mod's report of a main-loop call that may move this session's job (J27). The file is
    deleted once what it said is saved; a busy database leaves it for the mod's retry."""
    caller = _session_caller(root, env, need_records=False)
    folder, path = caller.root / FILES_DIR / EVENTS_DIR, Path(event_file)
    if path.suffix != '.json' or not _same_folder(path.parent, folder):
        raise Refusal(f'An event file lives in {folder.as_posix()}; {event_file} is not there: nothing read.')
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = None
    mine, _ = _mine(caller, load_session_files(caller.root))  # opens the write: busy raises before the delete
    _unlink_once_saved(path)
    _sweep_events(folder, path)
    event = sessions_jobs.read_event(data)
    if event is None:
        print('Not an event: nothing changed.')
        return 0
    with _writing(caller.root) as conn:
        key = _own_key(conn, caller, mine)
        gates = store.get_setting(conn, 'gates')
        said = sessions_jobs.apply_event(conn, key, event, _stamp(now), caller.root, caller.folder,
                                         [p for p in gates if isinstance(p, str)] if isinstance(gates, list) else [])
    print('\n'.join(said) if said else 'No job change.')
    return 0


def run_jobs(root: Path, env: Mapping[str, str], now: datetime, everyone: bool = False, closed: bool = False,
             since: str | None = None) -> int:
    """`jobs`: open jobs, this session's or (--all) every session's; --closed: the last 50 closed, --since a local
    date (R28)."""
    since_stamp = None
    if since is not None:
        if not closed:
            raise Refusal('--since goes with --closed.')
        try:
            day = datetime.strptime(since, '%Y-%m-%d')
        except ValueError as error:
            raise Refusal('--since is a date, like 2026-10-15.') from error
        since_stamp = _stamp(day.astimezone())  # that local midnight
    caller = _session_caller(root, env, writes=False)
    files = load_session_files(caller.root)
    mine, _ = _mine(caller, files)
    with _reading(caller.root) as conn:
        key = _own_key(conn, caller, mine, make=False) if conn is not None and not everyone else None
        rows = [] if conn is None or (key is None and not everyone) else store.job_list(conn, key, closed, since_stamp)
        facts = _link_facts(conn) if rows and conn is not None else ({}, {})
    directory = build_directory(root, env, now, caller=caller) if everyone and rows else None
    places: dict[int, int] = {}
    counted: dict[int, int] = {}
    for row in sorted((row for row in rows if row['next_rank'] is not None),
                      key=lambda row: (row['owner'], row['next_rank'], row['id'])):
        counted[row['owner']] = counted.get(row['owner'], 0) + 1
        places[row['id']] = counted[row['owner']]  # R55: its place on its owner's list, gaps closed
    print('\n'.join(_job_line(row, now, files, _owner_name(root, directory, row['owner_id']) if directory else None,
                              place=places.get(row['id']), links=_link_tags(row, *facts)) for row in rows)
          or 'No jobs.')
    return 0


FINISHED_STAGES = ('review', 'gates')  # j161 4c: a `(jN)` commit after the job reached one says its work is done
STALE_GIT_SECONDS = 5  # review I4: the board's git lookup gives up so; a hung git leaves that job unnamed
STALE_GIT_CANDIDATES = 20  # commits whose message has a line ending `(jN)`: the newest whose subject does wins
JOB_SUBJECT = re.compile(r'\(j([0-9]+)\)[ \t]*$')


@dataclasses.dataclass(frozen=True)
class Stale:
    """A job that looks finished but is still open (j161 spec 4c): its session's name, idle minutes and last commit."""
    job: int
    name: str
    idle_minutes: int
    commit_at: datetime | None


def _reached_finish(history: Sequence, stage: str) -> datetime | None:
    """When the job last reached review or gates and stayed there (the first of its trailing rows in those stages);
    None while its stage is neither: a job sent back to build is not finished."""
    if stage not in FINISHED_STAGES:
        return None
    reached = None
    for row in reversed(history):
        if row['stage'] not in FINISHED_STAGES:
            break
        reached = _parse_stamp(row['at'])
    return reached


def _last_job_commit(repo: Path, number: int, since: datetime | None = None) -> datetime | None:
    """When the newest commit on any branch whose subject ends `(jN)` was made, from `since` on when given (the walk
    stops there); None with none, no git, or git past STALE_GIT_SECONDS. Any author: git cannot tell which session
    made a commit; the job's number stands for its owner (review m3). A timeout reads as no commit: `jobs --stale`
    then says `last commit none` (N4)."""
    said = _git(repo, 'log', '--all', f'--max-count={STALE_GIT_CANDIDATES}', '--format=%ct%x09%s', '-E',
                f'--grep=\\(j{number}\\)$', *([f'--since={_stamp(since)}'] if since is not None else []),
                timeout=STALE_GIT_SECONDS)
    for line in (said or '').splitlines():
        stamp, _, subject = line.partition('\t')
        named = JOB_SUBJECT.search(subject)
        if named is not None and named.group(1) == str(number) and stamp.isdigit():
            return datetime.fromtimestamp(int(stamp), timezone.utc)
    return None


def stale_jobs(project: Path, directory: Directory, files: Mapping[str, SessionFile], now: datetime,
               commits: bool = True) -> list[Stale]:
    """Running sessions whose current job looks finished (j161 4c): the job open, the session idle CLOSE_IDLE_MINUTES+
    (as can_close reads idle: never busy), and its last `(jN)` commit after the job reached review or gates, or its
    status `doing` empty. Git runs only for those idle with an open current job; `commits=False` skips it where
    `doing` alone decides (the board's count). Unverified and empty rows: never."""
    found: list[tuple[str, int, bool, datetime | None, int]] = []
    with _reading(project) as conn:
        if conn is None:
            return []
        for row in directory.running:
            record = row.record
            if (record is None or row.empty or row.status.endswith(', unverified') or record.status != 'idle'
                    or record.status_updated_at is None
                    or now - record.status_updated_at < timedelta(minutes=CLOSE_IDLE_MINUTES)):
                continue
            job = None
            former = sorted(conversation_ids(directory, row.session_id) - {row.session_id})
            for conversation in [row.session_id, *former]:
                key = store.key_of(conn, conversation)
                job = store.current_job(conn, key) if key is not None else None
                if job is not None:
                    break
            if job is None or job['closed_at'] is not None:
                continue
            file = directory.files.get(row.session_id) or files.get(row.session_id)
            empty = file is None or file.status is None or not file.status.doing
            found.append((row.name or row.short_id, job['id'], empty,
                          _reached_finish(store.history(conn, job['id']), job['stage']),
                          int((now - record.status_updated_at).total_seconds() // 60)))
    out = []
    for name, number, empty, reached, idle in found:
        # Doing set: only a commit after the finish counts, so the walk stops there; empty: any, for the line's age.
        commit_at = (_last_job_commit(project, number, None if empty else reached)
                     if commits or (not empty and reached is not None) else None)
        if empty or (commit_at is not None and reached is not None and commit_at >= reached):
            out.append(Stale(number, name, idle, commit_at))
    return out


def stale_line(item: Stale, now: datetime) -> str:
    """`jobs --stale`'s line: `jN open, last commit Nh ago, idle Nm (NAME)`; `last commit none` with none found."""
    commit = ('none' if item.commit_at is None
              else f'{max(0, int((now - item.commit_at).total_seconds() // 3600))}h ago')
    return f'j{item.job} open, last commit {commit}, idle {item.idle_minutes}m ({item.name})'


def run_stale_jobs(root: Path, env: Mapping[str, str], now: datetime,
                   state_of: Callable[[int, int | None], State] | None = None) -> int:
    """`jobs --stale` (j161 4c, the no-mod path): every running session's job that looks finished, one line each."""
    caller = _session_caller(root, env, writes=False)
    directory = build_directory(root, env, now, state_of or process_state, caller=caller)
    found = stale_jobs(caller.root, directory, load_session_files(caller.root), now)
    print('\n'.join(stale_line(item, now) for item in found) or 'No job looks finished.')
    return 0
