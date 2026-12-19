"""tick (j597): the coordinator mod's cycle in one process: the day roll, the board, advance and the coordinator's here
line, in that order, each part its own write transaction and its own answer (the data its command prints, or what that
command would say and exit with). A failed part never hides another's answer. Part of sessions.py."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

import sessions_files
import sessions_store as store  # beside this script: the project's sessions database
from sessions_base import (BUSY, FALLBACK, NEWER, _parse_stamp, process_state, RecordsForeign, RecordsUnavailable,
                           Refusal, State, unwritable_line, WriteFailed)
from sessions_coordination import holder_record, project_coordinator
from sessions_directory import find_caller
from sessions_mode import AUTONOMOUS, read_mode
from sessions_day import day_roll_json
from sessions_advance import advance_json
from sessions_board import board_json
from sessions_here import here_json, here_line
from sessions_msg_ring_due import tick_part as rings_part
from sessions_own_load import tick_part as own_part


def failure_of(error: BaseException) -> tuple[str, int] | None:
    """What a command's failure says and exits with (sessions.py's _main and each tick part); None: not one of
    these, so it is raised."""
    if isinstance(error, RecordsForeign):
        return (f"None of the {error.foreign} session record(s) carries this machine's stamp ({error.stamp}), so "
                f'this script cannot tell which sessions run here.\n{FALLBACK}'), 1
    if isinstance(error, RecordsUnavailable):
        return FALLBACK, 1
    if isinstance(error, Refusal):
        return str(error), 2
    if isinstance(error, WriteFailed):
        return unwritable_line(error) or str(error), 1
    if isinstance(error, store.StoreReadOnly):
        return unwritable_line(error), 1
    if isinstance(error, store.StoreBusy):
        return BUSY, 2
    if isinstance(error, store.StoreNewer):
        return NEWER, 1
    if isinstance(error, store.StoreDamaged):
        newest = store.newest_backup(error.path.parent) if error.path is not None else None
        return (f'{error.path} is damaged ({error.detail}): tell the user, and stop. '
                + (f'The newest backup is {newest}.' if newest is not None else 'There is no backup yet.')), 1
    if isinstance(error, OSError):  # a read-only .claude or a dangling state link: one line; anything else raised
        answer = unwritable_line(error)
        return None if answer is None else (answer, 1)
    return None


def run_tick(root: Path, env: Mapping[str, str], now: datetime, pane: bool = False,
             state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`tick --json`: one JSON line. `roll` only in the coordinator's own session of an autonomous project (the mod's
    rule); `board` always; `advance` (the day open, not paused: routinedone.ts planOpen), `here` (the line) and with
    --pane `pane` (`here --json`) only when the board names the caller the coordinator. A part is {exit 0, data} or
    {exit, error}; a missing key was not run. The board is read after the roll and before advance, as before.
    A saved answer the mod must act on ends the run early, so no later part pushes it past the mod's limit (review
    cut 1 F1): a roll that rolled -> the board alone after it (its write brings the next tick, which advances); an
    advance that acted (_acted) -> no `here`, `pane` (the mod runs its own `here`)."""
    answer: dict[str, dict] = {}
    if _rolls(root, env, state_of):
        answer['roll'] = _part(lambda: day_roll_json(root, env, now, state_of))
    answer['board'] = _part(lambda: board_json(root, env, now, state_of))
    answer['rings'] = _part(lambda: rings_part(root, env, now))  # j772: every caller; writes no row, never waits
    answer['own'] = _part(lambda: own_part(root, env))  # j497 T6: every caller's own look; no sleep, no row
    board = answer['board'].get('data')
    rolled = (answer.get('roll', {}).get('data') or {}).get('rolled') is True
    if board is not None and board['caller']['isCoordinator'] and not rolled:
        if _plan_open(board.get('day'), now):
            answer['advance'] = _part(lambda: advance_json(root, env, now, state_of))
        if not _acted(answer.get('advance')):
            answer['here'] = _part(lambda: here_line(root, env, now, state_of))
            if pane:
                answer['pane'] = _part(lambda: here_json(root, env, now, state_of))
    print(json.dumps(answer))
    return 0


def _acted(part: dict | None) -> bool:
    """An advance answer the mod acts on (routinedone.ts advanceSent): sends to deliver, releases or lapses to note."""
    data = (part or {}).get('data') or {}
    return any(data.get(key) for key in ('sends', 'released', 'lapsed'))


def _rolls(root: Path, env: Mapping[str, str], state_of: Callable[[int, int | None], State]) -> bool:
    """The coordinator's own session in an autonomous project, as the board reads both (caller.isCoordinator,
    projectMode.mode). Not decidable (records or database unreadable): no roll; the board's part says why."""
    try:
        caller = find_caller(root, env)
        if not caller.set_up or caller.own is None or read_mode(caller.root) != AUTONOMOUS:
            return False
        coordinator = project_coordinator(caller.root)
        holder = holder_record(coordinator, caller.records, state_of) if coordinator is not None else None
        return holder is not None and holder.pid == caller.own.pid
    except Exception:  # noqa: BLE001 - the board part reports the failure
        return False


def _plan_open(day: dict | None, now: datetime) -> bool:
    """routinedone.ts planOpen on the board's day: open, and no pause running past now."""
    if not day or not day.get('open'):
        return False
    until = _parse_stamp(day.get('pausedUntil') or '')
    return until is None or until <= now


def _part(work: Callable[[], object]) -> dict:
    """One part as a command of its own: its own write transaction (spec J8), committed or rolled back alone."""
    found: list[object] = []

    def keep() -> int:
        found.append(work())
        return 0

    try:
        _own_scope(keep)
    except Exception as error:  # noqa: BLE001 - a failed part never hides another's answer
        failure = failure_of(error)
        text, code = failure if failure is not None else (f'{type(error).__name__}: {error}', 1)
        return {'exit': code, 'error': text}
    return {'exit': 0, 'data': found[0]}


def _own_scope(run: Callable[[], int]) -> int:
    """sessions_files._in_scope for one part, the tick command's own scope set aside meanwhile; that scope never
    claimed a project (the tick writes nothing itself), so no transaction of it is open."""
    outer = sessions_files._WRITES
    if outer is not None and outer.conn is not None:
        raise RuntimeError('tick: its own scope holds a transaction; a part cannot have one of its own')
    sessions_files._WRITES = None
    try:
        return sessions_files._in_scope(run)
    finally:
        sessions_files._WRITES = outer
