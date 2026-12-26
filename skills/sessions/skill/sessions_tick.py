"""tick: the coordinator mod's cycle in one process: the day roll, the board, advance and the coordinator's here
line, in that order, each part its own write transaction and its own answer (the data its command prints, or what that
command would say and exit with). A failed part never hides another's answer. Part of sessions.py."""

from __future__ import annotations

import contextlib
import json
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

import sessions_files
import sessions_store as store  # beside this script: the project's sessions database
from sessions_base import (BUSY, FALLBACK, NEWER, _parse_stamp, process_state, record_state, RecordsForeign,
                           RecordsUnavailable, Refusal, State, unwritable_line, WriteFailed)
from sessions_directory import Caller, find_caller
from sessions_mode import AUTONOMOUS, read_mode
from sessions_msg_ring_due import tick_part as rings_part
from sessions_own_load import tick_part as own_part
from sessions_peer_board import peer_board
from sessions_seat import holder_record_of, project_seat
from sessions_links import away_words
from sqlite_journal import NOT_FROM_HERE, NOT_OURS


FOREIGN_JOURNAL = ('{journal} was not written by Sinter, so the sessions database beside it stays closed and nothing was '
                   'changed: tell the user, and stop. Did this project come from someone else, the user looks at its '
                   '.claude/session-roles folder before using it here. Else they move that one file aside, then run '
                   'this again.')
LINKED_ENTRY = ('{link} is a link. Sinter uses only files and folders of its own in .claude/session-roles, so it stopped '
                'and changed nothing: tell the user, and stop. The user removes the link, or moves it out of that folder, '
                'then runs this again. Did this project come from someone else, the user looks at that folder first.')
NOT_PLAYED_BACK = ('{detail}. A program was stopped half-way through a write, and until that is undone the sessions '
                   'database stays closed. {again} tell the user, and stop. Do not move that file. ')
RUN_AGAIN, FOR_GOOD = 'Run this again; the same again:', 'Running this again will not help:'
ANOTHER_DOES = ('This command may not undo it: its sandbox keeps it out of your user folder, or that folder cannot be '
                'written. In Claude Code or Codex: go on with what needs no sessions command, end your turn, then run '
                "this again (the turn's end undoes it). In another tool, or still the same: any sessions.py command in "
                "the user's own terminal undoes it;")


def _newest_backup(error: store.StoreError) -> str:
    newest = store.newest_backup(error.path.parent) if error.path is not None else None
    return f'The newest backup is {newest}.' if newest is not None else 'There is no backup yet.'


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
        return unwritable_line(error) or str(error), 1
    if isinstance(error, store.StoreBusy):
        return BUSY, 2
    if isinstance(error, store.StoreNewer):
        return NEWER, 1
    if isinstance(error, store.StoreForeign):
        if NOT_OURS not in error.detail:
            again = (ANOTHER_DOES if NOT_FROM_HERE in error.detail else FOR_GOOD if 'too large' in error.detail
                     else RUN_AGAIN)
            return NOT_PLAYED_BACK.format(detail=error.detail, again=again) + _newest_backup(error), 1
        return FOREIGN_JOURNAL.format(journal=error.path), 1
    if isinstance(error, store.StoreLinked):
        return away_words(Path(error.path)) or LINKED_ENTRY.format(link=error.path), 1
    if isinstance(error, sessions_files.StoreGone):
        return str(error), 1
    if isinstance(error, store.StoreDamaged):
        return f'{error.path} is damaged ({error.detail}): tell the user, and stop. {_newest_backup(error)}', 1
    if isinstance(error, OSError):  # a read-only .claude or a dangling state link: one line; anything else raised
        answer = unwritable_line(error)
        return None if answer is None else (answer, 1)
    return None


StateOf = Callable[[int, int | None], State]


# The parts below load most of the skill, and a chat that is not the coordinator needs none of them: at call time.
def day_roll_json(root: Path, env: Mapping[str, str], now: datetime, state_of: StateOf) -> dict:
    from sessions_day import day_roll_json as run
    return run(root, env, now, state_of)


def board_json(root: Path, env: Mapping[str, str], now: datetime, state_of: StateOf) -> dict:
    from sessions_board import board_json as run
    return run(root, env, now, state_of)


def advance_json(root: Path, env: Mapping[str, str], now: datetime, state_of: StateOf) -> dict:
    from sessions_advance import advance_json as run
    return run(root, env, now, state_of)


def here_line(board: dict) -> str | None:
    from sessions_here import coordinator_line as run
    return run(board)


def here_json(board: dict) -> dict | None:
    from sessions_here import coordinator_pane as run
    return run(board)


def run_tick(root: Path, env: Mapping[str, str], now: datetime, pane: bool = False,
             state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`tick --json`: one JSON line. `roll` only in the coordinator's own session of an autonomous project (the mod's
    rule); `board` always, the short one (peer_board) for a chat beside a Claude coordinator that runs, whose own ticks
    do what a full board does besides answering (its mod off: nobody does until a `board`); `advance` (the day open, not paused: routinedone.ts planOpen), `here` (the line) and with
    --pane `pane` (`here --json`) only when the board names the caller the coordinator, both from that board (what an
    advance that sent nothing still wrote: the next tick's). A part is {exit 0, data} or
    {exit, error}; a missing key was not run. The board is read after the roll and before advance, as before.
    A saved answer the mod must act on ends the run early, so no later part pushes it past the mod's limit (review
    cut 1 F1): a roll that rolled -> the board alone after it (its write brings the next tick, which advances); an
    advance that acted (_acted) -> no `here`, `pane` (the mod runs its own `here`)."""
    answer: dict[str, dict] = {}
    holds, rolls, peer = _seat(root, env, state_of)
    if rolls:
        answer['roll'] = _part(lambda: day_roll_json(root, env, now, state_of))
    short = _part(lambda: peer_board(peer)) if peer is not None else None
    answer['board'] = (short if short is not None and short['exit'] == 0
                       else _part(lambda: board_json(root, env, now, state_of)))
    answer['rings'] = _part(lambda: rings_part(root, env, now))  # j772: every caller; writes no row, never waits
    if holds:  # no sleep, no row; other chats tick too seldom for a verdict (OWN_TICK_WINDOW_SECONDS)
        answer['own'] = _part(lambda: own_part(root, env))
    board = answer['board'].get('data')
    rolled = (answer.get('roll', {}).get('data') or {}).get('rolled') is True
    if board is not None and board['caller']['isCoordinator'] and not rolled:
        if _plan_open(board.get('day'), now):
            answer['advance'] = _part(lambda: advance_json(root, env, now, state_of))
        if not _acted(answer.get('advance')):
            answer['here'] = _part(lambda: here_line(board))
            if pane:
                answer['pane'] = _part(lambda: here_json(board))
    if board is not None and (board.get('coordinator') or {}).get('harness'):  # held outside Claude, whom no mod advances
        with contextlib.suppress(Exception):  # nobody waits for this part: no error of it costs the others their answer
            from sessions_plan_run import run_plan_on  # call time: it sits above this part
            ran = run_plan_on(root, find_caller(root, env).root, env, now, 'tick')
            if ran is not None:
                answer['plan'] = {'exit': 0, 'data': {'granted': [given.item for given in ran.granted]}}
        with contextlib.suppress(Exception):
            from sessions_beat import from_tick  # call time, as above
            from_tick(root, env, now)
    print(json.dumps(answer))
    return 0


def _acted(part: dict | None) -> bool:
    """An advance answer the mod acts on (routinedone.ts advanceSent): sends to deliver, releases or lapses to note."""
    data = (part or {}).get('data') or {}
    return any(data.get(key) for key in ('sends', 'released', 'lapsed'))


def _seat(root: Path, env: Mapping[str, str], state_of: StateOf) -> tuple[bool, bool, Caller | None]:
    """As the board reads them (caller.isCoordinator, projectMode.mode): the caller holds the coordinator's seat; its
    tick rolls the day (an autonomous project); the caller, when another Claude chat holds the seat and is known to run.
    Not decidable (records or database unreadable): none of them; the full board's part says why."""
    try:
        caller = find_caller(root, env)
        if not caller.set_up or caller.own is None:
            return False, False, None
        holder = holder_record_of(project_seat(caller.root), caller.records, state_of)
        if holder is None:
            return False, False, None
        if holder.pid == caller.own.pid:
            return True, read_mode(caller.root) == AUTONOMOUS, None
        if holder.session_id == caller.own.session_id:  # the coordinator's conversation in a second window
            return False, False, None
        return False, False, caller if record_state(holder, state_of) is State.RUNNING else None
    except Exception:  # noqa: BLE001 - the board part reports the failure
        return False, False, None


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
