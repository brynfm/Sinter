"""here and state: this session's own line, its part of the board (--json), whether a session runs; the
caller's grant that go reads too. Part of sessions.py, one module per area."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path

import sessions_store as store  # beside this script: the project's sessions database
from sessions_base import process_state, RecordsUnavailable, Refusal, SESSION_ID, SID_SHAPE, State
from sessions_files import _key, load_session_files, _own_key, project_root, _reading, SessionFile
from sessions_coordination import clearance, CoordinatorRecord, Grant, grant_for
from sessions_seat import holder_record_of, project_seat
from sessions_directory import build_directory, Caller, find_caller, _mine, _session_caller
from sessions_park import park_of
from sessions_here_line import _file_status, _here_line


def _caller_grant(coordinator: CoordinatorRecord, caller: Caller, mine: SessionFile | None) -> Grant | None:
    """The caller's grant: its own, else the conversation its file was carried over from (a /clear)."""
    grant = grant_for(coordinator, caller.session_id, caller.own)
    if grant is None and mine is not None and mine.session_id != caller.session_id:
        grant = grant_for(coordinator, mine.session_id, None)
    return grant


def run_here(root: Path, env: Mapping[str, str], now: datetime,
             state_of: Callable[[int, int | None], State] = process_state, as_json: bool = False) -> int:
    """`here`: this session's own line, which the coordinator mod shows above its chat box after every turn. Prints
    nothing outside a set-up project or for a caller it cannot place: never a refusal, and writes nothing. --json
    (j116): the line and this session's part of the board, for the mod's pane beside the chat; `null` where the
    line is nothing."""
    if as_json:
        print(json.dumps(here_json(root, env, now, state_of)))
        return 0
    line = here_line(root, env, now, state_of)
    if line is not None:
        print(line)
    return 0


def _here_caller(root: Path, env: Mapping[str, str]) -> Caller | None:
    try:
        return _session_caller(root, env, writes=False)
    except Refusal:
        return None  # outside a set-up project, or a caller it cannot place: nothing to say


def here_line(root: Path, env: Mapping[str, str], now: datetime,
              state_of: Callable[[int, int | None], State] = process_state) -> str | None:
    """`here`'s line, as data; None where `here` prints nothing."""
    caller = _here_caller(root, env)
    return None if caller is None else _here_text(root, env, now, state_of, caller, load_session_files(caller.root))


def coordinator_line(board: dict) -> str | None:
    """here_line for the coordinator from its own board (tick): nothing is read again."""
    if board['caller']['id'] is None:  # no session id: `here` says nothing (_session_caller)
        return None
    from sessions_board_text import _coordinator_here_line
    day = board['day'] or {'open': False, 'total': None, 'started': 0, 'running': 0}
    done = max(0, day['started'] - day['running'])  # as _day_done_and_running
    return _coordinator_here_line(day['open'], day['total'], done, day['running'], board['needs']['count'])


def coordinator_pane(board: dict) -> dict | None:
    """here_json for the coordinator from its own board (tick)."""
    line = coordinator_line(board)
    return None if line is None else _pane_of(board, line, board['caller']['id'])


def _pane_of(board: dict, line: str, row: str | None) -> dict:
    """`row`: the caller's own chat."""
    from sessions_board_views import _here_data  # at call time: the plain line runs after every turn
    return {**_here_data(board, line), 'chat': next((chat for chat in board['chats'] if chat['row'] == row), None)}


def here_json(root: Path, env: Mapping[str, str], now: datetime,
              state_of: Callable[[int, int | None], State] = process_state) -> dict | None:
    """`here --json`'s answer, as data."""
    from sessions_board import board_data  # at call time, as above
    from sessions_chat_view import caller_row
    caller = _here_caller(root, env)
    if caller is None:
        return None
    files = load_session_files(caller.root)
    directory = build_directory(root, env, now, state_of, caller=caller)
    board = board_data(root, caller, directory, files, now, state_of, env)
    line = _here_text(root, env, now, state_of, caller, files, board['needs']['count'])
    return _pane_of(board, line, caller_row(env, caller.session_id))


def _here_text(root: Path, env: Mapping[str, str], now: datetime, state_of: Callable[[int, int | None], State],
               caller: Caller, files: Mapping[str, SessionFile], waiting: int | None = None) -> str:
    """`here`'s line: the coordinator's day, or the session's job, clearance and next. `waiting`: the board's count,
    read here when the caller has no board."""
    mine, _ = _mine(caller, files)
    seated = project_seat(caller.root)
    coordinator = seated.record if seated is not None else None
    holder = holder_record_of(seated, caller.records, state_of)
    if coordinator is not None and holder is not None and caller.own is not None and holder.pid == caller.own.pid:
        from sessions_board_activity import _day_done_and_running
        from sessions_board_text import _coordinator_here_line
        from sessions_needs import read_needs
        directory = build_directory(root, env, now, state_of, caller=caller)
        if waiting is None:
            waiting = read_needs(root, directory, files, now, caller.every_record).count
        day = coordinator.day
        done, running = (_day_done_and_running(coordinator, directory, holder, now, files) if day is not None and day.open
                         else (0, 0))
        return _coordinator_here_line(day is not None and day.open, day.total if day is not None else None, done,
                                      running, waiting)
    with _reading(caller.root) as conn:
        key = _own_key(conn, caller, mine, make=False) if conn is not None else None
        job = store.current_job(conn, key) if key is not None else None
    left = None
    if coordinator is not None and coordinator.day is not None and coordinator.day.open:
        grant = _caller_grant(coordinator, caller, mine)
        if grant is not None:
            left = (clearance(grant, mine.starts if mine is not None else ()), grant.count)
    park = park_of(coordinator, caller.session_id, mine, now)
    return _here_line(job, left, mine.next_jobs if mine is not None else (), _file_status(mine), park,
                      mine.asks if mine is not None else (), now=now)


def run_state(root: Path, env: Mapping[str, str], session: str | None,
              state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`state`: is this session running, under its id or as a conversation that had it before a /clear? Read-only,
    for the side bar's reopen (S5), which opens a closed conversation only on exit 0. A full id, or eight or more
    characters of a session file's id. Anything it cannot be sure of says `unknown`: a reopen of a running session
    would start a second copy of it."""
    key = (session or '').strip()
    try:
        caller = find_caller(root, env)
    except RecordsUnavailable:
        caller = None
    found = None
    if caller is not None and not caller.unreadable:  # an unread record might be it
        matches = [sid for sid in load_session_files(caller.root)
                   if len(key) >= 8 and sid.casefold().startswith(key.casefold())]
        whole = SESSION_ID.fullmatch(key) is not None and len(key) == len(SID_SHAPE)
        found = matches[0] if len(matches) == 1 else key if whole else None
    if caller is None or found is None:
        print('unknown')
        return 1
    # Every project's sessions: one running from a worktree or another clone roots elsewhere (review D2).
    directory = build_directory(root, env, datetime.now(timezone.utc), state_of, everything=True, caller=caller)
    running = found in directory.aliases
    # j552 review M2: a running conversation in a project whose database went unread could have had this id before
    # a /clear. Only such a project blocks: an unread one with nothing running leaves the answer as it was.
    if not running and any(row.record is not None and row.record.cwd
                           and _key(project_root(Path(row.record.cwd))) in directory.unread_projects
                           for row in directory.running):
        print('unknown')
        return 1
    print('running' if running else 'not running')
    return 1 if running else 0
