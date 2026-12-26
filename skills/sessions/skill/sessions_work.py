"""queue, job, jobs and triage.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import json
import os
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path

import sessions_fold  # beside this script: replaced jobs folded under the new one (j478)
import sessions_jobs  # beside this script: job stages (spec 2026-10-15 stage 2)
import sessions_labels  # beside this script: sender labels on queue and backlog add (j478)
import sessions_next  # beside this script: next lines as jobs (stage 4)
import sessions_notes  # beside this script: notes on a job, the unread notes line (j478)
import sessions_notes_store as notes_store  # beside this script: possible-repeat flags on job lines (j478)
import sessions_owner  # beside this script: a retitle keeps the old title in history (j478 F3)
import sessions_projects  # beside this script: projects' counting, date check and holds (spec 2026-10-16)
import sessions_relabel  # beside this script: a reopen undoing a relabel marks its note read (j478)
import sessions_role_reopen as role_reopen  # beside this script: a job a Codex chat closed for its role
import sessions_role_standby as standby  # beside this script: no work for a chat whose role moved on
import sessions_repeat  # beside this script: possible repeats, flagged and cleared (j478)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
import sessions_triage  # beside this script: each session triages its own list (j478 T)
from sessions_base import (
    _age, _clock, EVENTS_DIR, JOB_ACTIONS, JOB_HANDLE, KEPT_NOTE, KEPT_QUIET_DAYS, _line, MERGE_NOTE,
    CUT_REST, _cut_text, _one_line,
    ORIGIN_WORDS, process_state, _queue_items, Queued, Record, RecordsUnavailable, Refusal, ROLE_UNREADABLE,
    SHELF_PREFIX, _stamp, State, TEMP_MAX_AGE, _trim_job)
from sessions_coordinator_gate import CoordinatorCaller, outside_caller
from sessions_coordinator_out import DONE, others_words, outcome
from sessions_files import (
    once_saved, _input_text, last_job_id, load_session_files, _own_key, project_root, _reading, SessionFile, _unlink_once_saved,
    _unlink_text_file_once_saved, _writing)
from sessions_ask_items import asks_on_user, stuck_on_user
from sessions_coordination import (
    BY_PROCESS, Coordinator, coordinator_process, holder_record, _next_queue_id, own_process, _queue_data, queued_for,
    _save_coordinator, say_unavailable)
from sessions_seat import project_seat, ROLE_ADDRESS, seat_name, Seated
from sessions_directory import (build_directory, Caller, Directory, find_caller, _holder_name, _mine, _owner_name,
                                _session_caller)
from sessions_harness import session_word
from sessions_links import linked_folder
from sessions_own_folder import own_folder, STAMPED_NAME
from sessions_role_shelf import named_chat, NEXT_CLAIM
from sessions_project_commands import (
    _after_targets, _job_links, _link_facts, _link_tags, _link_words, _linked_line, _project_named)
from sessions_external import _one_line as external_one_line, frame_external, title_of
from sessions_handed import FLAG_WITH_DONE, BUILD_SAID, check_handed_to, close_done
from sessions_here_line import _job_progress
from sessions_handover import _ids_of, _queued_handle, _refuse_unbuilt
from sessions_park import park_key
from sessions_sender_verbs import sender_line  # j325 Q1: a sender title hides its body
from sessions_decisions import print_decision_count
from sessions_workload import session_work

# spec D3: a peer's filing proves its sender by process and conversation; outside agents send instead
PEER_UNPROVEN = ('queue files work as a running session of this project: run it from that session (outside agents: '
                 'sessions.py send --external).')


NO_FOLD_HERE = '--replaces is for a Claude chat: a fold is kept under its row. File the work without it.'


def _proven_id(root: Path, env: Mapping[str, str]) -> str | None:
    """The caller's proven session id (j676 D1 M2: never the raw env id); records unreadable -> None, and
    _session_caller refuses with ROLE_UNREADABLE as before."""
    try:
        return find_caller(root, env).session_id
    except RecordsUnavailable:
        return None


def run_queue(root: Path, env: Mapping[str, str], now: datetime, session: str | None, job: str | None = None,
              text_file: str | None = None, drop: str | None = None,
              state_of: Callable[[int, int | None], State] = process_state, project: str | None = None,
              phase: str | None = None, text: str | None = None, work: bool = False, note: bool = False,
              into: int | None = None, replaces: Sequence[int] | None = None) -> int:
    """`queue`: the coordinator records work for a session, running or closed, without a message (no turn of its
    context), lists what it holds, or drops an item. The session sees each item in its backlog as j<id>. Any other
    session of the project files work the same way with --job, and listing and --drop stay the coordinator's (D3,
    spec 2026-10-17: `_queue_for_peer`). Every filing is labelled (j478 P1: --work, --note, --into jN, or the
    title's first word): a note reserves no queue id."""
    labels = {'work': work, 'note': note, 'into': into}
    if drop is not None and (job is not None or text_file is not None or text is not None or work or note
                             or into is not None):  # a label flag too: never silently ignored (ledger M-T5-4)
        raise Refusal('--drop takes nothing else: drop an item, or queue one.')
    if job is None and drop is None and (work or note or into is not None):  # re-review B3: listing takes none
        raise Refusal('A label flag goes with --job: listing a queue takes no --work, --note or --into.')
    if (text_file is not None or text is not None) and job is None:
        raise Refusal('--text and --text-file need --job: the job in one line, the text for the rest.')
    if text_file is not None and text is not None:
        raise Refusal('Give --text or --text-file, not both.')
    if (project is not None or phase is not None) and job is None:
        raise Refusal('--project and --phase go with --job: the queued job is linked as it is recorded.')
    if replaces is not None and (job is None or drop is not None):
        raise Refusal('--replaces goes with --job: the new work the old jobs fold under.')
    _link_words(project, phase)
    writes = job is not None or drop is not None
    outside = outside_caller(root, env, 'queue', writes=writes, power='queue')
    if outside is not None:
        if replaces is not None:
            raise Refusal(NO_FOLD_HERE)
        return _queue_as_coordinator(root, env, now, outside, outside.chat or '', session, job, text_file, drop, project,
                                     phase, text, labels, None)
    as_coordinator = job is None or _proven_id(root, env) == ''  # None: records unreadable, refused below
    import sessions_role
    if as_coordinator:  # j508 D7: listing, --drop, a filing from no session: role check before the write scope
        sessions_role.fence(root, 'queue', env)
    caller = _session_caller(root, env, unreadable=ROLE_UNREADABLE, writes=writes)
    seated = project_seat(caller.root)
    if seated is None:
        raise Refusal("This project has no coordinator: queue records work in a project that has one (/sessions, §8).")
    coordinator = seated.record
    if not isinstance(coordinator, Coordinator):  # held outside Claude: every session here files as a peer
        return _queue_for_peer(root, env, now, caller, seated, None, session, job, text_file, drop, state_of, project,
                               phase, text, labels, replaces)
    holder = holder_record(coordinator, caller.records, state_of)
    proven = coordinator_process(caller, coordinator, state_of)  # spec D1: a forged CLAUDE_PID takes no branch here
    if proven is None:
        say_unavailable()  # D1a: chain unreadable -> env identity, as before (filing passes)
    if proven is False or holder is None:
        return _queue_for_peer(root, env, now, caller, seated, holder, session, job, text_file, drop, state_of,
                               project, phase, text, labels, replaces)
    if not as_coordinator:  # j508 D7: a session's filing as holder; the fence reuses the scope's connection
        sessions_role.fence(root, 'queue', env)
    return _queue_as_coordinator(root, env, now, CoordinatorCaller(caller, coordinator, state_of), holder.session_id,
                                 session, job, text_file, drop, project, phase, text, labels, replaces)


def _outside_text(caller: Caller, env: Mapping[str, str], text_file: str) -> str:
    from sessions_msg_send import text_from_file  # call time: it sits above this part
    return text_from_file(project_root(Path.cwd()), caller.root, env, text_file, 'text')


def _queue_as_coordinator(root: Path, env: Mapping[str, str], now: datetime, pacer: CoordinatorCaller, own_id: str,
                          session: str | None, job: str | None, text_file: str | None, drop: str | None,
                          project: str | None, phase: str | None, text: str | None, labels: Mapping,
                          replaces: Sequence[int] | None) -> int:
    """`queue` by the coordinator, proven: `own_id` is its conversation, or its chat outside Claude. That chat has no
    sessions row: its id is kept as who queued the item (Queued.by), and its text file stays where it is."""
    caller, coordinator, state_of, chat = pacer.caller, pacer.record, pacer.state_of, pacer.chat

    def own_row(conn: store.Connection) -> int | None:
        return _own_key(conn, caller, None) if chat is None else None

    def consumed() -> None:
        if text_file is not None and chat is None:
            _unlink_text_file_once_saved(Path(text_file))
    if (session or '').strip() == chat:
        raise Refusal('The coordinator does no project work: queue it for the session that will do it.')
    directory = build_directory(root, env, now, state_of, caller=caller)
    files = load_session_files(caller.root)
    who = named_chat(directory, session or '', shelf=True, files=files, antigravity=True,
                     follow_merged=True)  # spec D4: an outside row's backlog (AG, Pi)
    if who.session_id == own_id:
        raise Refusal('The coordinator does no project work: queue it for the session that will do it.')
    ids, done = _ids_of(who.session_id, directory, files)
    items = queued_for(coordinator, ids, done)
    current = _queue_items(coordinator.data)
    if drop is not None:
        number = _queued_handle(drop)
        target = next((item for item in items if item.id == number), None)
        if target is None:
            raise Refusal(f'{who.shown} has no queued j{number}. What it has:\n'  # spec G4: name prose, command apart
                          f'  sessions.py queue {session_word(who.name, who.session_id, directory, files)}')
        if target.external is not None:  # j58 R28: one drop path for outside work
            raise Refusal(f'j{number} is outside work: sessions.py external drop j{number} drops it.')
        with _writing(caller.root) as conn:  # D4: a command's drop closes it, after-target or not
            store.close_job(conn, number, 'dropped', _stamp(now), 'command', 'dropped from the queue')
            unfolded = sessions_fold.unfold_said(conn, number, 'queue --drop', _stamp(now),
                                                 own_row(conn))
        kept = {key: (name, [item for item in held if item.id != number]) for key, (name, held) in current.items()}
        _save_coordinator(caller, {**coordinator.data, 'queue': _queue_data(kept)}, f'drop j{number}', now)
        outcome(DONE, f'j{number}')
        print('\n'.join([f'Dropped j{number} for {who.shown}: {others_words(target.job)}.', *unfolded]))
        return 0
    if job is None:
        print(f'{who.shown}: nothing queued.' if not items else others_words('\n'.join(
            [f'{who.shown}:'] + [f'  {item.handle}  {item.job}  (queued {_clock(item.queued)}'
                                + (f' by {item.sender.name}' if item.sender is not None else
                                   f' by {_by_coordinator(item.by)}' if item.by is not None else '') + ')'
                                if item.external is None else
                                f'  {item.handle}  {item.job}  (from outside {item.external}, unverified)'
                                for item in items])))
        return 0
    if chat is not None:
        text = _outside_text(caller, env, text_file) if text_file is not None else store.sanitize(text or '')
        job = store.sanitize(job)
    else:
        text = _input_text(text_file, 'text') if text_file is not None else text or ''
    joins = _project_named(caller, project)
    key = park_key(who.session_id, directory.files.get(who.session_id) or files.get(who.session_id))  # review F1
    filing = sessions_labels.label_message(
        caller.root, lambda conn: (store.party(conn, key, who.name), own_row(conn)),
        target_id=who.session_id, target_name=who.shown, sender_name=chat or
        directory.display.get(caller.session_id) or caller.session_id[:8], origin='queued', title=job, text=text, labels=labels, stamp=_stamp(now),
        waiting=sessions_labels.waits_on(directory.waits, directory.aliases, caller.session_id, who.session_id),
        linked=joins is not None, replaces=replaces or (), coordinator=True,
        guard=lambda conn, label: standby.refuse_filing(conn, key, who.name, label),
        name_of=lambda conversation: _owner_name(root, directory, conversation))
    if filing.labelled.note is not None:
        outcome(DONE, f'n{filing.labelled.note}')
        sessions_labels.note_filed(caller.root, filing)
        consumed()
        return 0
    line, text = _trim_job(filing.label.title, text)
    text = _cut_text(text, 'ask the coordinator for the rest')
    number = _next_queue_id(coordinator.data, files, last_job_id(caller.root))
    _, held = current.get(key, (who.name, []))
    current[key] = (who.name, held + [Queued(id=number, job=line, text=text, queued=_stamp(now), by=chat)])
    _save_coordinator(caller, {**coordinator.data, 'queue': _queue_data(current), 'queueLast': number},
                      f'queue the work for {who.name}', now, added=[number])
    if joins is not None:  # C1: after the save, on the same transaction; the queue's own rows never carry it
        with _writing(caller.root) as conn:
            store.link_job(conn, number, joins['id'], None if phase in (None, 'none') else phase)
    outcome(DONE, f'j{number}')
    consumed()
    print(f'Queued for {who.shown} as j{number}: {others_words(line)}. ' + (
        NEXT_CLAIM if who.session_id.startswith(SHELF_PREFIX) else
        'It sees it in its backlog; grant it when its turn comes.'))
    if joins is not None:
        print(_linked_line(number, joins, None if phase in (None, 'none') else phase))
    sessions_labels.warn(caller.root, filing, f'j{number}')
    once_saved(lambda: print_decision_count(caller.root, env, line))  # never changes the queue
    return 0


def _queue_for_peer(root: Path, env: Mapping[str, str], now: datetime, caller: Caller, seated: Seated,
                    holder: Record | None, session: str | None, job: str | None, text_file: str | None,
                    drop: str | None, state_of: Callable[[int, int | None], State], project: str | None,
                    phase: str | None, text: str | None = None, labels: Mapping | None = None,
                    replaces: Sequence[int] | None = None) -> int:
    """`queue` from a session that is not the coordinator (D3): it files work for another session of the project,
    running or closed, and nothing is sent, so nothing wakes it. One queued job under that session with the caller as
    its sender, written in this command's transaction (store.queue_work); never through the coordinator's record,
    which would name the coordinator as every new item's sender. The receiver sees it in its backlog, `from` the
    caller. Listing a queue and --drop stay the coordinator's. The sender is proven first (spec D3): the process
    CLAUDE_PID names runs this command, and holds this conversation or held it before a /clear."""
    if job is None or drop is not None:
        closed = (f"Listing a queue and --drop are the coordinator's, and "
                  f'{_holder_name(root, seated.record, caller.records)} is the coordinator, not this session. '
                  f'{BY_PROCESS}' if isinstance(seated.record, Coordinator) else
                  f"Listing a queue and --drop are the coordinator's: {seat_name(caller.root, seated.seat)}. Write to "
                  f'it: {ROLE_ADDRESS}.')
        raise Refusal(f'{closed} To file work for another session: queue SESSION --job "<one line>" '
                      '(--text-file for the rest).')
    files = load_session_files(caller.root)
    mine, _ = _mine(caller, files)
    own, unavailable = own_process(caller, state_of)
    if own is None or not (own.session_id == caller.session_id
                           or (mine is not None and own.session_id in mine.former_ids)):
        raise Refusal(PEER_UNPROVEN)
    if unavailable:
        say_unavailable()  # D1a: chain unreadable -> env identity, the conversation match still applied
    directory = build_directory(root, env, now, state_of, caller=caller)
    who = named_chat(directory, session or '', shelf=True, files=files, antigravity=True,
                     follow_merged=True)  # spec D4: an outside row's backlog (AG, Pi)
    if (holder is not None and who.session_id == holder.session_id) or who.session_id == seated.seat.chat:
        raise Refusal('The coordinator does no project work: send it a message instead.')
    if directory.aliases.get(who.session_id, who.session_id) == directory.aliases.get(caller.session_id,
                                                                                     caller.session_id):
        raise Refusal('A session files no work for itself: job new "<title>" adds to its own.')
    text = _input_text(text_file, 'text') if text_file is not None else text or ''
    joins = _project_named(caller, project)
    key = park_key(who.session_id, directory.files.get(who.session_id) or files.get(who.session_id))  # as the queue
    sender_name = directory.display.get(directory.aliases.get(caller.session_id, caller.session_id)) or \
        caller.session_id[:8]
    filing = sessions_labels.label_message(
        caller.root, lambda conn: (store.party(conn, key, who.name), _own_key(conn, caller, mine)),
        target_id=who.session_id, target_name=who.shown, sender_name=sender_name, origin='queued', title=job,
        text=text, labels=labels or {}, stamp=_stamp(now), linked=joins is not None, replaces=replaces or (),
        guard=lambda conn, label: standby.refuse_filing(conn, key, who.name, label),
        name_of=lambda conversation: _owner_name(root, directory, conversation),
        waiting=sessions_labels.waits_on(directory.waits, directory.aliases, caller.session_id, who.session_id))
    if filing.labelled.note is not None:
        sessions_labels.note_filed(caller.root, filing)
        if text_file is not None:
            _unlink_text_file_once_saved(Path(text_file))
        return 0
    line, text = _trim_job(filing.label.title, text)
    text = _cut_text(text, CUT_REST)
    with _writing(caller.root) as conn:
        number = store.queue_work(conn, key, who.name, _own_key(conn, caller, mine), caller.session_id, sender_name,
                                  line, text, _stamp(now))
        if joins is not None:
            store.link_job(conn, number, joins['id'], None if phase in (None, 'none') else phase)
    if text_file is not None:
        _unlink_text_file_once_saved(Path(text_file))
    print(f'Queued for {who.shown} as j{number}: {line}. ' + (
        NEXT_CLAIM if who.session_id.startswith(SHELF_PREFIX) else
        'It is in its backlog, from you; nothing was sent to wake it.'))
    if joins is not None:
        print(_linked_line(number, joins, None if phase in (None, 'none') else phase))
    sessions_labels.warn(caller.root, filing, f'j{number}')
    once_saved(lambda: print_decision_count(caller.root, env, line))  # never changes the queue
    return 0


def _job_sender(row) -> str | None:
    """Who a job came from: a handover's sender, or the session that filed queued work (D3; the coordinator's own
    queued items name none), or the outside harness that sent it (j58, its name re-cleaned: the database is
    same-user writable); None for the rest."""
    if row['origin'] == 'queued':
        return row['origin_name'] or None
    if row['origin'] == 'external':
        return external_one_line(row['origin_name'] or '') or None
    return None if row['origin'] in ORIGIN_WORDS else (row['origin_name'] or (row['origin_id'] or '')[:8])


def _by_coordinator(chat: str) -> str:
    """Who queued an item as coordinator outside Claude: true after the seat moved on too."""
    return f'the coordinator of then, {chat} (Codex)'


def _job_origin(row) -> str:
    sender = _job_sender(row)
    if row['origin'] == 'queued':
        by = store.queued_by(row['origin_id']) if not sender else None
        return (f'queued from {sender}' if sender else f'queued by {_by_coordinator(by)}' if by is not None else
                ORIGIN_WORDS['queued'])
    if row['origin'] == 'external':  # j58 R18
        return f'from outside {sender}' if sender else ORIGIN_WORDS['external']
    return ORIGIN_WORDS.get(row['origin']) or f"from {sender}"


def _job_title(row) -> str:
    """A job's title to print; an outside job's re-cleaned (same-user writable database, j58)."""
    if row['origin'] == 'external':
        return title_of(row['title'] or '')
    return row['title'] or '(no title)'


def _job_shown(row, block: str) -> str:
    """`job`'s show: an outside job's text (a sender title instead of its body, Q1) framed, then its block."""
    if row['origin'] != 'external':
        return block
    shown = sender_line(row['title']) or row['text'] or row['title'] or ''
    return frame_external(row['origin_name'] or '', shown) + '\n' + block


def _job_waiting(row, files: Mapping[str, SessionFile], user: str = 'you') -> str | None:
    """Needs you (J35): the owner's state, shown on its current job. `user`: what another reader's page calls them."""
    file = files.get(row['owner_id']) if row['current'] else None
    if file is None:
        return None
    if asks_on_user(file.asks) or stuck_on_user(file.status, file.asks):  # j142: answered: its session's
        return user
    return file.waiting.on_name if file.waiting is not None else None


def _job_line(row, now: datetime, files: Mapping[str, SessionFile], owner: str | None = None,
              place: int | None = None, links: Sequence[str] = (), lead: Sequence[str] = (), user: str = 'you') -> str:
    """`lead`: tags shown before the title, in brackets (the board's facts: a long title's cut never takes them).
    `user`: _job_waiting's."""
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
    waiting = None if row['closed_at'] else _job_waiting(row, files, user)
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
    """`job`'s words: [j<id>] [done | drop | current | reopen | keep], or new "<title>"."""
    rest, handle = list(words), None
    if rest and JOB_HANDLE.fullmatch(rest[0]):
        handle = int(rest.pop(0)[1:])
    if not rest:
        return handle, None, None
    if len(rest) == 1 and rest[0] in JOB_ACTIONS:
        return handle, rest[0], None
    if handle is None and len(rest) == 2 and rest[0] == 'new':
        return None, 'new', _line('new', rest[1])
    raise Refusal('job takes [j<id>] [done | drop | current | reopen [--keep-current] | keep], or new "<title>" '
                  '[--replaces j<A>,j<B>], with --stage, --title, --merge, --not-repeat, --unfold, '
                  '--project with --phase, --after, --owner <session>, or --to-triage --why; the coordinator: '
                  '--for-owner (--because, --refold).')


def _reopen(conn: store.Connection, key: int | None, number: int | None, stamp: str,
            keys: Sequence[int] = (), keep_current: bool = False) -> int:
    """`job j<id> reopen` (CIDE #19): a job closed by mistake open again, at the stage it had, and current. `keys`:
    the session's rows under every id it has had (sessions_triage.own_keys), so whatever triage close closed reopens
    (task 12 review I2); one held under a former id's row reopens not current (the own row keeps its one current
    job). `keep_current` (j478 F7): reopened, not current; a `next` job refused (the next status write drops it)."""
    if number is None:
        raise Refusal('job reopen takes the closed job: job j<id> reopen.')
    found = store.job(conn, number)
    if found is None or (found['owner'] != key and found['owner'] not in keys):
        if found is not None and (said := role_reopen.by_holder(conn, found, key, stamp, keep_current)):
            _say(said)
            return 0
        raise Refusal(f'j{number} is not a job of yours (sessions.py jobs --all lists them).')
    if found['closed_at'] is None:
        raise Refusal(f'j{number} is open: nothing to reopen.')
    if found['origin'] == 'external' and found['closed_how'] == 'dropped':  # j58 R27: the coordinator's drop stands
        raise Refusal(f'j{number} is outside work that was dropped: it stays dropped.')
    if keep_current and found['origin'] == 'next':  # never current, never set aside: the next write drops it again
        raise Refusal(f'j{number} came from your next list: the next status write would drop it again. Reopen it '
                      f'without --keep-current, or list it: sessions.py status --next j{number}.')
    former = found['owner'] != key  # ledger M-T12-3: current under that row = a second current job
    undone = sessions_relabel.relabelled_note(conn, number, [*keys, *([key] if key is not None else [])])
    if undone is not None and undone['promoted'] is not None:  # ledger M-T8-2: one open job per piece of work
        raise Refusal(f"j{number} was relabelled as note n{undone['id']}, and n{undone['id']} is work again as "
                      f"j{undone['promoted']}: that job carries it (sessions.py job j{undone['promoted']}).")
    stage = store.reopen_job(conn, number, stamp, 'session', make_current=not (keep_current or former))
    print(f"Reopened j{number} at {stage}, " + ('under a former id of yours, not made current' if former
                                                else 'not made current' if keep_current else 'your current job')
          + f": {found['title']}.")
    _say(sessions_fold.reopen_closed_with(conn, number, stamp, 'session', key))  # j478 S: what closed with it
    _say(standby.reopened_lines(conn, number))
    _say(sessions_fold.pickup(conn, number) if not (keep_current or former) else [])
    if undone is not None:  # spec P1: the relabel undone, its note is not news
        notes_store.mark_notes_read(conn, [undone['id']], stamp, key)
        print(f"n{undone['id']} marked read: j{number} is work again.")
    return 0


def _say(lines: Iterable[str]) -> None:
    for line in lines:
        print(line)


def _own_open(conn: store.Connection, key: int | None, number: int):
    """Job `number`, open and owned by row `key` (None: a caller with no row, which owns none), else a Refusal."""
    found = store.job(conn, number) if key is not None else None
    if found is None or found['closed_at'] is not None or found['owner'] != key:
        raise Refusal(f'j{number} is not an open job of yours (sessions.py jobs lists them).')
    return found


def owned_open(caller: Caller, number: int):
    """Job `number` when open and the caller's own, else a Refusal; reads only, makes no row (j703 catch-up --drop
    checks it before any git step)."""
    mine, _ = _mine(caller, load_session_files(caller.root))
    with _reading(caller.root) as conn:
        if conn is None:  # no database: the caller owns no job
            raise Refusal(f'j{number} is not an open job of yours (sessions.py jobs lists them).')
        return _own_open(conn, _own_key(conn, caller, mine, make=False), number)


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
            why: str | None = None, not_repeat: bool = False, replaces: Sequence[int] | None = None,
            unfold: bool = False, keep_current: bool = False, for_owner: bool = False, because: str | None = None,
            to_triage: bool = False, owner: str | None = None, refold: bool = False,
            handed_to: str | None = None) -> int:
    """`job`: this session's current job, or one by handle with its history; the session's corrections (spec stage
    2): --stage (any direction), done, drop, new, current, reopen (CIDE #19), --merge, --title; its project and
    phase, and what it comes after (projects spec); --not-repeat clears a possible-repeat flag (j478). --event-file,
    --agent-seen: the mod's reports. --keep-current: with reopen, the current job stays current (j478 F7)."""
    words = list(words)
    alone = not (words or not_repeat or unfold or keep_current or for_owner or to_triage or refold) and all(
        value is None for value in (stage, title, merge, project, phase, after, why, replaces, because, owner, handed_to))
    if agent_seen is not None:
        if not alone or event_file is not None:
            raise Refusal('--agent-seen takes nothing else.')
        return _agent_seen(root, env, now, agent_seen)
    if event_file is not None:
        if not alone:
            raise Refusal('--event-file takes nothing else.')
        return _job_event(root, env, now, event_file)
    handle, action, new_title = _job_words(words)
    asked = sessions_owner.asked_change(handle, action, title, owner, unfold, refold, for_owner, to_triage, because,
                                        why, keep_current)  # j478 F1, F2: checked before anything is read
    if why is not None and ((action not in ('drop', 'keep') and asked is None) or not _one_line(why).strip()):
        raise Refusal('--why is the reason for a drop, a keep, --for-owner or --to-triage, one line: job j<id> drop '
                      '--why "<reason>", '
                      'job j<id> keep --why "<why it is still valid>".')
    if handed_to is not None and action != 'done':
        raise Refusal(FLAG_WITH_DONE)
    if action == 'keep' and (handle is None or why is None):  # j478 B: owner only, checked at the write
        raise Refusal('job keep takes the job and why it is still valid: job j<id> keep --why "<line>".')
    kept = _line('--why', why) if action == 'keep' else ''  # every check before the first write
    if action == 'new' and (project is not None or phase is not None or after is not None):
        raise Refusal('job new makes the job; link it in a second command (job --project p<id>, job --after j<id>).')
    if replaces is not None and action != 'new':
        raise Refusal('--replaces goes with job new "<title>" (or queue, backlog add): the old jobs fold under it.')
    if unfold and handle is None:
        raise Refusal('--unfold takes the folded job: job j<id> --unfold.')
    if keep_current and action != 'reopen':
        raise Refusal('--keep-current goes with reopen: job j<id> reopen --keep-current.')
    changes = [name for name, value in (('an action', action), ('--stage', stage), ('--title', title),
                                        ('--merge', merge), ('--project' if project is not None else '--phase',
                                                             project if project is not None else phase),
                                        ('--after', after),
                                        ('--not-repeat', True if not_repeat else None),
                                        ('--unfold', True if unfold else None), ('--owner', owner),
                                        ('--to-triage', True if to_triage else None),
                                        ('--refold', True if refold else None)) if value is not None]  # P8
    if len(changes) > 1:
        raise Refusal(f'One change at a time: {" and ".join(changes)} given.')
    _link_words(project, phase, phase_alone=True)
    targets = _after_targets(after) if after is not None else None
    caller = _session_caller(root, env, writes=bool(changes))
    files = load_session_files(caller.root)
    mine, _ = _mine(caller, files)
    if asked is not None:
        return sessions_owner.run_owner_change(root, env, now, caller, mine, files, asked, state_of)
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
            on_job = sessions_notes.job_note_lines(conn, found['id']) if found is not None and conn is not None else []
            folded = sessions_fold.folded_lines(conn, found['id']) if found is not None and conn is not None else []
            if found is not None and conn is not None:
                repeats = {found['id']: notes_store.repeats_of(conn, found['id'], True)}
                links += sessions_repeat.repeat_tags(repeats, found['id'])
                links += sessions_fold.fold_tags(sessions_fold.open_folds(conn), found['id'])
        if history is not None:
            owner = _owner_name(root, build_directory(root, env, now, caller=caller), found['owner_id'])
            print(_job_shown(found, _job_block(found, now, files, history, owner, links)))
        else:
            print(_job_shown(found, _job_block(found, now, files, links=links)) if found is not None
                  else 'No current job.')
        _say(on_job + folded)
        return 0
    stamp = _stamp(now)
    directory = build_directory(root, env, now, state_of, caller=caller) if replaces or action == 'reopen' else None
    with _writing(caller.root) as conn:
        if handle is not None and action not in ('new', 'reopen') and not unfold:  # j478 M4, M-T11-4: owner check
            _own_open(conn, _own_key(conn, caller, mine, make=False), handle)  # before any write (a Refusal commits)
        key = _own_key(conn, caller, mine)
        assert key is not None  # make=True always gives a row
        if action == 'new':
            named = (None if sessions_jobs.UNTITLED.fullmatch(new_title)
                     else sessions_next.job_named(new_title, store.open_jobs(conn, key)))
            if named is not None:  # R46: a listed job of that title, not a twin
                store.make_current(conn, named, stamp)
                print(f"j{named} is your current job: {store.job(conn, named)['title']}.")
                _say(sessions_fold.pickup(conn, named) + _replaces(conn, root, directory, named, replaces, key, stamp))
                return 0
            number = store.new_job(conn, key, new_title, 'intake', stamp, 'session', current=True)
            print(f'j{number} is your current job: {new_title}.')
            _say(_replaces(conn, root, directory, number, replaces, key, stamp))
            flagged = sessions_repeat.flag_repeat(conn, number, [key], stamp, key,  # spec P2.4; not on a reuse
                                                  skip=sessions_fold.folded_ids(conn, number))
            if flagged is not None:
                print(flagged)
            return 0
        if action == 'reopen':
            assert directory is not None  # built above for a reopen
            session_id = directory.aliases.get(caller.session_id, caller.session_id)
            return _reopen(conn, key, handle, stamp, sessions_triage.own_keys(conn, directory, session_id),
                           keep_current)
        if unfold and handle is not None:
            print(f'j{handle} unfolded from j{sessions_fold.unfold(conn, handle, stamp, key)}: back in your queue.')
            return 0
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
            if sessions_owner.retitle(conn, number, _line('--title', title), stamp, 'session'):
                print(f'j{number} is called {_one_line(title)}.')
            else:  # task 13 review m4: no row, no clock restart
                print(f'j{number} is already called {_one_line(title)}: nothing changed.')
        elif merge is not None:
            match = JOB_HANDLE.fullmatch(merge.strip())
            target = _own_open(conn, key, int(match.group(1))) if match is not None else None
            if target is None or target['id'] == number:
                raise Refusal(f'--merge names another open job of yours, j<id>: {merge} is not one.')
            sessions_fold.check_merge(conn, number, target['id'])
            sessions_fold.carry_folds(conn, number, target['id'], stamp, key)
            store.close_job(conn, number, 'merged', stamp, 'session', MERGE_NOTE.format(target=target['id']))
            store.make_current(conn, target['id'], stamp)
            print(f"Merged j{number} into j{target['id']}, now current: {target['title']}.")
            _say(sessions_fold.pickup(conn, target['id']))
        elif not_repeat:
            cleared = sessions_repeat.clear_repeat(conn, number, stamp, key)
            print(f"j{number} is not a repeat of {', '.join(f'j{other}' for other in cleared)}: flag cleared.")
        elif action == 'keep':  # j478 B: activity, stage unchanged; not tagged to triage for KEPT_QUIET_DAYS
            store.add_history(conn, number, found['stage'], stamp, 'session', KEPT_NOTE.format(why=kept))
            print(f'j{number} kept ({kept}): not tagged to triage again for {KEPT_QUIET_DAYS} days.')
        elif action == 'current':
            store.make_current(conn, number, stamp)
            print(f"j{number} is your current job: {found['title']}.")
            _say(sessions_fold.pickup(conn, number))
            holds = sessions_projects.held(store.after_edges(conn, for_display=True)).get(number, [])
            if holds:  # the person's word outranks the order: started, and said
                waits_on = ', '.join('unavailable job' if edge['after'] is None else f"j{edge['after']}"
                                     for edge in holds)
                print(f'j{number} comes after {waits_on}, still open: started on the word given.', file=sys.stderr)
        else:
            handed = check_handed_to(conn, handed_to, number) if action == 'done' else None
            if action == 'done' and handed is None:
                _refuse_unbuilt(found)
            how = 'done' if action == 'done' else 'dropped'
            note = _line('--why', why) if why is not None else ''
            _say(sessions_fold.folded_lines(conn, number))  # spec S: the folded list first, then the close
            together = sessions_fold.close_folded(conn, number, how, stamp, 'session')
            if handed is not None:
                close_done(conn, number, handed, stamp)
            else:
                store.close_job(conn, number, how, stamp, 'session', note)
            promoted = store.current_job(conn, key)
            print(f"Closed j{number} ({how}): {found['title']}."
                  + (f" Current: j{promoted['id']}." if promoted is not None else '')
                  + (BUILD_SAID.format(target=handed['id']) if handed is not None else ''))
            _say(sessions_fold.closed_lines(conn, number, together))
            if promoted is not None and found['current']:  # the set-aside job back; not current: no pickup (M-T9-3)
                _say(sessions_fold.pickup(conn, promoted['id']))
    return 0


def _replaces(conn: store.Connection, root: Path, directory: Directory | None, number: int,
              replaces: Sequence[int] | None, key: int, stamp: str) -> list[str]:
    """`job new --replaces`: the listed jobs folded under job `number` (the caller its owner), said."""
    if not replaces:
        return []
    assert directory is not None  # run_job builds it whenever replaces is given
    return sessions_fold.apply_replaces(conn, number, replaces, key, False, stamp,
                                        lambda conversation: _owner_name(root, directory, conversation))


def run_triage(root: Path, env: Mapping[str, str], now: datetime, words: Iterable[str] = (), hints: bool = False,
               why: str | None = None, done: bool = False,
               state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`triage` (j478 T, sessions_triage): no words lists the session's own list (--hints), `close j1,j5 --why ...
    [--done]` closes exactly those, `done` stamps. Each flag goes with its own words only."""
    words = list(words)
    action = words[0] if words else None
    if action not in (None, 'close', 'done') or (action == 'done' and len(words) > 1):
        raise Refusal('triage takes no words (your list), close j<N>,j<M> --why "<line>" [--done], or done.')
    if (hints and action is not None) or ((why is not None or done) and action != 'close'):
        raise Refusal('--hints goes with triage alone; --why and --done go with triage close.')
    if action == 'close':
        return sessions_triage.run_triage_close(root, env, now, words[1:], why, done, state_of)
    if action == 'done':
        return sessions_triage.run_triage_done(root, env, now)
    return sessions_triage.run_triage_list(root, env, now, hints, state_of)


def _same_folder(first: Path, second: Path) -> bool:
    return os.path.normcase(os.path.realpath(first)) == os.path.normcase(os.path.realpath(second))


def _sweep_events(folder: Path, keep: Path) -> None:
    """Event files a day old (a run failed twice): their moment has passed; never replayed (R30).
    Only files named as the mod names them."""
    if linked_folder(folder) is not None:  # the look before the read is old by now
        return
    for path in folder.glob('*.json'):
        with contextlib.suppress(OSError):
            if (path != keep and STAMPED_NAME.fullmatch(path.name)
                    and time.time() - path.stat().st_mtime > TEMP_MAX_AGE.total_seconds()):
                path.unlink()


def _job_event(root: Path, env: Mapping[str, str], now: datetime, event_file: str) -> int:
    """`job --event-file`: the mod's report of a main-loop call that may move this session's job (J27). The file is
    deleted once what it said is saved; a busy database leaves it for the mod's retry."""
    caller = _session_caller(root, env, need_records=False)
    folder, path = own_folder(caller.root, EVENTS_DIR), Path(event_file)
    if not STAMPED_NAME.fullmatch(path.name) or not _same_folder(path.parent, folder):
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
             since: str | None = None, state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`jobs`: open jobs, this session's or (--all) every session's; --closed: the last 50 closed, --since a local
    date (R28). A chat of another tool reads --all checked, with nothing of any chat's own: no triage, no notes."""
    since_stamp = None
    if since is not None:
        if not closed:
            raise Refusal('--since goes with --closed.')
        try:
            day = datetime.strptime(since, '%Y-%m-%d')
        except ValueError as error:
            raise Refusal('--since is a date, like 2026-10-15.') from error
        since_stamp = _stamp(day.astimezone())  # that local midnight
    from sessions_jobs_outside import outside_reader  # call time: it sits above this part
    outside = outside_reader(root, env) if everyone else None
    caller = _session_caller(root, env, writes=False) if outside is None else outside.caller
    if not everyone and not closed:  # j478 T: a session looking for its next task triages first when due
        sessions_triage.print_first(root, env, now, caller, state_of)
    files = load_session_files(caller.root)
    mine = _mine(caller, files)[0] if outside is None else None
    with _reading(caller.root) as conn:
        key = _own_key(conn, caller, mine, make=False) if conn is not None and not everyone else None
        rows = [] if conn is None or (key is None and not everyone) else store.job_list(conn, key, closed, since_stamp)
        facts = _link_facts(conn) if rows and conn is not None else ({}, {})
        repeats = notes_store.repeat_pairs(conn) if rows and conn is not None else {}
        held = sessions_fold.open_folds(conn) if rows and conn is not None else {}
    directory = build_directory(root, env, now, caller=caller) if everyone and rows else None
    places: dict[int, int] = {}
    counted: dict[int, int] = {}
    for row in sorted((row for row in rows if row['next_rank'] is not None),
                      key=lambda row: (row['owner'], row['next_rank'], row['id'])):
        counted[row['owner']] = counted.get(row['owner'], 0) + 1
        places[row['id']] = counted[row['owner']]  # R55: its place on its owner's list, gaps closed
    lines = [_job_line(row, now, files, _owner_name(root, directory, row['owner_id']) if directory else None,
                       place=places.get(row['id']),
                       links=_link_tags(row, *facts) + sessions_repeat.repeat_tags(repeats, row['id'])
                       + sessions_fold.fold_tags(held, row['id']), user='you' if outside is None else 'the user')
             for row in rows]
    if outside is not None:
        lines = [outside.job_line(row['id'], line) for row, line in zip(rows, lines)]
    print('\n'.join(lines) or 'No jobs.')
    if outside is None:
        sessions_notes.print_unread(caller, mine)
    return 0
