"""`key` (j108 spec D1): the key sessions of an autonomous project, the ones whose main loop ran on Fable (off since 2026-12-09: sessions_fable.KEY_MAIN_LOOP_ON_FABLE).
Default: the lead of each open project; no lead -> the coordinator. A per-session flag (`sessions.key_flag`) changes
that: on adds, off removes. Attended mode: the set is shown, and changes nothing."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from pathlib import Path

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import (_stamp, AGREEMENT, NOT_SET_UP, process_state, Record, Refusal,
                           State)
from sessions_transcript import find_transcript, read_title
from sessions_coordination import holder_record, _is_coordinator, project_coordinator
from sessions_directory import build_directory, Caller, find_caller, _session_caller, _terminal_caller
from sessions_relayed import is_user_press, TAKEN_NAME
from sessions_resolve import resolve_session
from sessions_files import _reading, _writing, load_session_files, unlisted_labels
from sessions_mode import AUTONOMOUS, read_mode

ACTIONS = ('on', 'off')
WHO_MAY = ('Only your own terminal changes a key flag; in mode autonomous also the coordinator, for another session, '
           'and a lead, for the coordinator.')


@dataclasses.dataclass(frozen=True)
class KeySession:
    session_id: str
    name: str | None
    why: str  # `lead of p<id>` | `coordinator` | `flag`


def key_sessions(project: Path, records: Iterable[Record] = (),
                 state_of: Callable[[int, int | None], State] | None = None) -> list[KeySession]:
    """Leads of open projects in project order, no Codex chat (none -> the coordinator), then the flags: on
    adds (why `flag`), off removes. The coordinator is the holder's running process's current conversation id when
    `records` show it (as run_key counts it: /clear keeps the role), else the id that took the role. Flags match the id
    shown. Name: the session's record's, else None."""
    with _reading(project) as conn:
        leads = store.open_project_leads(conn) if conn is not None else {}
        try:
            flags = store.key_flags(conn) if conn is not None else {}
        except store.StoreError:  # a file without the flag column (j108 final M6): no flags, the defaults stand
            flags = {}
    outside = unlisted_labels(project)  # a Codex chat that leads has no main loop to put on a model
    found = {session_id: f'lead of p{number}' for session_id, number in leads.items() if session_id not in outside}
    if not found:
        coordinator = project_coordinator(project)
        if coordinator is not None and coordinator.holder:
            running = holder_record(coordinator, records, state_of or process_state)
            current = running.session_id if running is not None else ''
            found[current or coordinator.holder] = 'coordinator'
    for session_id, on in flags.items():
        if on:
            found.setdefault(session_id, 'flag')
        else:
            found.pop(session_id, None)
    files = load_session_files(project)
    return [KeySession(session_id, files[session_id].name if session_id in files else None, why)
            for session_id, why in found.items()]


def is_key(project: Path, session_id: str | None, records: Iterable[Record] = (),
           state_of: Callable[[int, int | None], State] | None = None) -> bool:
    return bool(session_id) and any(key.session_id == session_id for key in key_sessions(project, records, state_of))


def _shown_name(root: Path, key: KeySession) -> str:
    """The record's name, else the conversation's title, else the id's start."""
    if key.name:
        return key.name
    transcript = find_transcript(root, key.session_id)
    return (read_title(transcript, key.session_id) if transcript else None) or key.session_id[:8]


def _coordinator_ids(caller: Caller, state_of: Callable[[int, int | None], State]) -> set[str]:
    """The coordinator's conversation ids: the one that took the role and its process's current one."""
    coordinator = project_coordinator(caller.root)
    if coordinator is None:
        return set()
    holder = holder_record(coordinator, caller.records, state_of)
    return {coordinator.holder} | ({holder.session_id} if holder is not None else set())


def _list(root: Path, env: Mapping[str, str], state_of: Callable[[int, int | None], State]) -> int:
    caller = find_caller(root, env, need_records=False)
    project = caller.root
    if not (project / AGREEMENT).is_file():
        raise Refusal(NOT_SET_UP)
    for key in key_sessions(project, caller.records, state_of):  # records: /clear keeps the coordinator role (L1)
        print(f'{_shown_name(root, key)}: {key.why}')
    if read_mode(project) != AUTONOMOUS:
        print('(no effect: mode attended)')
    return 0


def run_key(root: Path, env: Mapping[str, str], now: datetime, target: str | None, action: str | None,
            state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`key [<session> on|off]`: bare lists the key sessions with why; a change is the terminal's, or in mode
    autonomous the coordinator's for another session or a lead's for the coordinator. Never a session's own flag.
    Each change writes a decided row. No `CLAUDE_CODE_SESSION_ID` and no Claude Code process above (`_terminal_only`,
    j68's check, used whole) = the terminal: no caller == target check, the row says `user`; the same strength as the
    mode switch."""
    if target is None and action is None:
        return _list(root, env, state_of)
    if target is None or action not in ACTIONS:
        raise Refusal('key <session> on|off: name the session and on or off.')
    session = 'CLAUDE_CODE_SESSION_ID' in env
    if session:
        caller = _session_caller(root, env)
        project = caller.root
    else:
        project = _terminal_caller(root, env)
        caller = find_caller(root, env, need_records=False)
    directory = build_directory(root, env, now, state_of, caller=caller)
    who = resolve_session(directory, target, include_closed=True, files=load_session_files(project))
    by = 'user'
    if session:
        own = directory.aliases.get(caller.session_id, caller.session_id)
        if directory.aliases.get(who.session_id, who.session_id) == own:
            raise Refusal(f'A session never changes its own key flag: {WHO_MAY}')
        if read_mode(project) != AUTONOMOUS:
            raise Refusal(WHO_MAY)
        with _reading(project) as conn:
            leads = store.open_project_leads(conn) if conn is not None else {}
        coordinator = project_coordinator(project)
        allowed = (coordinator is not None and _is_coordinator(caller, coordinator, state_of)) or (
            caller.session_id in leads and who.session_id in _coordinator_ids(caller, state_of))
        if not allowed:
            raise Refusal(WHO_MAY)
        by = directory.display.get(own) or caller.session_id[:8]
        if is_user_press(by):
            raise Refusal(TAKEN_NAME.format(name=by))
    with _writing(project) as conn:
        store.set_key_flag(conn, who.session_id, action == 'on')
        store.add_decision(conn, _stamp(now), by, f'key {who.name} {action}', '', False, None)
    print(f'{who.name}: key flag {action}.')
    return 0
