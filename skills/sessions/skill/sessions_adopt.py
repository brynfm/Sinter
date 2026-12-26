"""adopt, forget, recover-prompt (and the handoff note it reads).
Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from sessions_base import (
    FORMER_IDS_MAX, LINE_MAX, NOT_SET_UP, _plural, process_state, QUEUE_DONE_MAX,
    _parse_stamp, Refusal, SESSION_ID, _stamp, State, Who)
from sessions_transcript import find_transcript, read_title
from sessions_agreement import _script_path
from sessions_outside_rows import is_outside
import sessions_role_standby as standby
import sessions_role_work as work
import sessions_store as store
from sessions_files import (forget_session_file, last_ask_id, load_session_files, _payload, _reading,
                            SessionFile, _writing)
from sessions_ask_items import ASK_NAME, ask_data, ask_stands_for
from sessions_coordination import Coordinator, project_coordinator, _queued_of
from sessions_seat import project_seat
from sessions_directory import build_directory, Caller, Directory, find_caller, _identity, _mine, _session_caller
from sessions_resolve import resolve_session, UnknownSession
from sessions_state import OLD_STATE_NAME, state_dir
from sessions_handover import _write_own
from sessions_harness import _pool_ids, short_id
from sessions_opened_store import brief_ids, drop_briefs, forget_unstarted

HOLDS_SEAT = "{name} holds this project's coordinator role: hand the role on first."
NAMES_FREE = 'names {names} are free again'  # forget of a merge target: its retired names (spec M7, R10)


def _closed_named(root: Path, directory: Directory, files: Mapping[str, SessionFile], key: str) -> Who | None:
    """The one closed session's file under this name (its title, else its registered name), for adopt and forget
    when the name also belongs to a running session (review D3: the user renamed the new conversation first)."""
    found = []
    for sid, file in files.items():
        if sid in directory.aliases or sid in directory.merged.ids or is_outside(sid):
            continue  # running or carried over; a merged source's leftover: MERGED_INTO stands; outside row: TARGET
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


def _carried_wait(payload: dict, source: SessionFile, recipient: SessionFile | None,
                  numbers: Mapping[int, int]) -> None:
    """After merging, exactly the same requests must be able to release the retained wait."""
    kept = recipient.status if recipient is not None else None
    old = kept or source.status
    if old is None or old.stuck_on != 'user' or not old.stuck:
        return
    held = recipient.asks if recipient is not None else ()
    line = old.stuck
    if kept is None:
        expected = {numbers[a.id] for a in source.asks if ask_stands_for(old, a)}
        # Literal questions stay intact. Only explicit references in a copied status are renumbered.
        if not any(not a.run and a.why == line for a in source.asks):
            line = ASK_NAME.sub(lambda m: f'(ask a{numbers[int(m[1])]})' if int(m[1]) in numbers else m[0], line)
    else:
        expected = {a.id for a in held if ask_stands_for(old, a)}
    if len(line) > LINE_MAX:
        raise Refusal('The carried wait would lose a question reference. Nothing changed. '
                      'Review the original wait with the coordinator before adopting.')
    after = replace(old, stuck=line)
    moved = (replace(a, id=numbers[a.id]) for a in source.asks)
    if {a.id for a in (*held, *moved) if ask_stands_for(after, a)} != expected:
        raise Refusal('Adoption would tie the wait to a different question. Nothing changed. '
                      'Review both sets of requests with the coordinator before adopting.')
    payload['status']['stuck'] = line


def _role_checks(conn: store.Connection, mine: SessionFile | None, theirs: SessionFile, caller: Caller) -> list[str]:
    """Refusal when the two chats may not become one: a role each, or this one on standby. The lines to say."""
    rows = [row for file in (mine, theirs) if file is not None
            and (row := store.key_of(conn, file.session_id)) is not None]
    gone = store.key_of(conn, theirs.session_id)
    closed = () if gone is None else (gone,)  # adopt takes closed chats only
    if (two_roles := work.join_refusal(conn, rows, closed)) is not None:
        raise Refusal(two_roles)
    into = store.key_of(conn, mine.session_id if mine is not None else caller.session_id)
    if (moved_on := standby.join_refusal(conn, into, closed)) is not None:
        raise Refusal(moved_on)
    return work.keep_apart(conn, rows)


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
    seated = project_seat(caller.root)
    coordinator = seated.record if seated is not None else None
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
    carried = theirs.asks
    numbers = {item.id: number for number, item in enumerate(carried, last + 1)}
    _carried_wait(payload, theirs, mine, numbers)
    for item in carried:
        carried_item = ask_data(item)
        # The old turn and its dialog ended. The options, PC requirement and urgency still apply.
        carried_item.pop('turn', None)
        carried_item.pop('dialog', None)
        payload['asks'].append({**carried_item, 'id': numbers[item.id]})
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
    with _writing(caller.root) as conn:
        said += _role_checks(conn, mine, theirs, caller)
    _write_own(caller, payload, previous, f'adopt {who.name}', absorbs=theirs.session_id,
               carried_asks=numbers)
    lines = [f'Adopted {who.name} ({theirs.session_id[:8]}): {"; ".join(said) or "its ids alone"}.']
    if isinstance(coordinator, Coordinator) and coordinator.holder == theirs.session_id:
        lines.append("It held this project's coordinator role: register --coordinator takes it, if the user asks.")
    if who.name != theirs.session_id[:8]:
        lines.append(f'Name this chat "{who.name}": the renameSession tool when your list has it (isAskedFor true only if '
                     'the user said yes to that name here), else ask the user to type /rename.')
    print('\n'.join(lines + rebuild_steps(root, theirs, adopted_role=payload.get('role', ''))))
    return 0


HANDOFFS_FOLDER = 'handoffs'  # <state folder>/<this>/<session id>/: hooks/compact-handoff.py HANDOFFS
USED_NOTE = 'handoff.used-*.md'  # a fed note, renamed by hooks/compact-handoff.py


def handoff_folders(root: Path, session_id: str) -> list[Path]:
    """A session's handoff folders, best first: in the state folder, then in an old install's (the state move copies:
    a session started before it keeps writing there)."""
    folders = [state_dir(root) / HANDOFFS_FOLDER / session_id, root / OLD_STATE_NAME / HANDOFFS_FOLDER / session_id]
    return folders[:1] if folders[0] == folders[1] else folders


def handoff_note(root: Path, file: SessionFile) -> Path | None:
    """A session's handoff note: its live handoff.md under its id or a former one, newest id first; else its newest
    used note. The path alone: never read."""
    folders = [folder for sid in (file.session_id, *reversed(file.former_ids)) if SESSION_ID.fullmatch(sid)
               for folder in handoff_folders(root, sid)]
    for folder in folders:
        if (folder / 'handoff.md').is_file():
            return folder / 'handoff.md'
    used: list[tuple[float, Path]] = []
    for folder in folders:
        for path in folder.glob(USED_NOTE) if folder.is_dir() else ():
            with contextlib.suppress(OSError):
                used.append((path.stat().st_mtime, path))
    return max(used)[1] if used else None


def rebuild_steps(root: Path, file: SessionFile, *, adopted_role: str | None = None) -> list[str]:
    """How a conversation that took over a closed session's role rebuilds its context from durable sources (adopt and
    recover-prompt print these; GitHub #43). Names the handoff note's path, never its contents."""
    script = f'python "{_script_path(root)}"'
    status = file.status
    at = _parse_stamp(status.at) if status is not None else None
    when = f' ({_stamp(at)})' if at is not None else ''
    said = ((f'"{status.doing}"' + (f' (next: {"; ".join(status.next)})' if status.next else ''))
            if status is not None else 'none recorded')
    note = handoff_note(root, file)
    registration = []
    if file.role and file.role != 'coordinator' and file.role != adopted_role:
        if adopted_role is None:  # A recovery prompt cannot know which chat will use it.
            current = 'Adoption keeps the registration of the receiving chat.'
        elif adopted_role:
            current = f'This chat kept its {adopted_role} tag.'
        else:
            current = 'This chat has no explicit tag.'
        registration.append(f'The previous role tag was {file.role}. {current} Check coverage with {script} ready. '
                            'Confirm the intended role with the user before changing registration.')
    return ['Rebuild its context from durable sources only, in this order:',
            f"- Its open jobs: {script} jobs (yours once adopted), then {script} job j<id> for each one's facts.",
            f'- Its backlog: {script} backlog.',
            *([f'- Check {script} ask for current request numbers after adoption.'] if file.asks else []),
            f'- Historical status{when}: {said}.',
            *([f'- Its handoff note: {note.as_posix()} (read it).'] if note is not None else []),
            '- The memory index (MEMORY.md): read only its lines on this part, and the files they name.',
            "Read only the files those name. Honour the project's confidentiality rules.",
            'Check old notes and status against current work and outstanding requests.',
            *registration,
            'Report to the coordinator in three lines: who you are, what you hold (flag conflicts), '
            'what you would do next.',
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
    # The name is prose only: the prompt is pasted into a chat that runs its commands, so they carry the id key.
    name = ' '.join(who.name.split())
    key = short_id(who.session_id, _pool_ids(directory, files))
    # quoted: a title shaped like the prompt's own `Run python ...` line must not open the output as one
    head = (f'"{name}": its transcript exists, so resuming it (/resume) may be better than this prompt.' if present
            else f'"{name}" ({key}): its transcript is gone. Paste the prompt below into a new session in this '
                 'project.')
    state = 'closed' if present else 'lost'
    print('\n'.join([head, '', f'You take over the session "{name}", whose conversation is {state}. In order:',
                     f'Run python "{_script_path(root)}" adopt {key} (the user agreed by pasting this).',
                     *rebuild_steps(root, theirs)]))
    return 0


def run_forget(root: Path, env: Mapping[str, str], now: datetime, session: str | None,
               state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`forget`: delete a closed session's file, its role note and history with it, on the user's word only. A
    running session, under any id it has had, and the coordinator's holder are refused."""
    caller = _session_caller(root, env)
    directory = build_directory(root, env, now, state_of, caller=caller)
    files = load_session_files(caller.root)
    try:
        who = _closed_target(root, directory, files, session or '')
    except UnknownSession:  # j404: an opened session that never registered has no file; not-found only (review M1)
        unstarted = forget_unstarted(caller.root, session or '', directory.aliases, now)
        if unstarted is None:
            raise
        print(f'Forgot {unstarted}: it never started.')
        return 0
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
        raise Refusal(HOLDS_SEAT.format(name=who.name))
    seated = project_seat(caller.root)
    if seated is not None and seated.seat.chat == who.session_id:  # a holder outside Claude
        raise Refusal(HOLDS_SEAT.format(name=who.name))
    file = files.get(who.session_id)
    if file is None:
        raise Refusal(f'{who.name} has no file in this project to forget.')
    with _reading(caller.root) as conn:
        row = store._key_of(conn, file.session_id, follow_merged=False) if conn is not None else None  # as it deletes
        if conn is not None and row is not None and (refused := work.forget_refusal(conn, row, who.name)) is not None:
            raise Refusal(refused)
    briefs = brief_ids(caller.root, file.session_id)  # an opened session's brief copy goes with it (review M4)
    freed = forget_session_file(caller.root, file.session_id, _stamp(now))
    drop_briefs(caller.root, briefs)
    print(f'Forgot {who.name}: its file is deleted.')
    if freed:
        print(NAMES_FREE.format(names=', '.join(freed)))
    return 0
