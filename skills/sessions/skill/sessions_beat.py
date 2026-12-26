"""beat: what a Claude coordinator's mod does by itself, while a chat outside Claude coordinates: the day opens, the page is
written, the user gets notices, the coordinator hears of a plan that needs it. Caused by an open Claude chat's tick or a VS Code
window on the board, at most once in EVERY; it takes neither a chat, a job nor a text from whoever causes it. Part of sessions.py."""
from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import role_identity as identity
import sessions_coordinator_store as marks
import sessions_msg_store as msg_store
import sessions_plan_run as plan_run
import sessions_role_store as roles
import sessions_store as store
from sessions_base import _parse_moment, _parse_stamp, _stamp, DATABASE
from sessions_codex_gate import CODEX_ENV
from sessions_coordination import _budget as _ledger
from sessions_directory import find_caller, unnamed_caller
from sessions_files import _claim, _reading, _writing, once_saved, project_usage
from sessions_mode import AUTONOMOUS, read_day_start, read_mode
from sessions_seat import CLAUDE, is_running, project_seat, Seat, Seated

TICK, WINDOW, COMMAND = 'tick', 'window', 'command'  # what a beat came from
MARK = 'beat'  # the store's setting: when a beat was last claimed, for whom, and whether its process took it
EVERY = timedelta(seconds=110)
WINDOW_NEAR = timedelta(minutes=5)  # since a window's last beat: one is there to open a closed chat
SET_BACK = timedelta(minutes=1)  # a mark this far ahead: the clock was set back; less: two ticks that began close together
TAKEN_WITHIN = timedelta(seconds=60)  # a claim whose process has not begun by then is given up
ENDS_AFTER = 60.0  # seconds: nobody waits for it, so nobody else would end one that hangs
WRITE_ENDS = 5.0  # seconds more for a write of the store that is open then
NOT_DUE = 'not due'
FOR_A_REQUEST = ('requests', 'plan', 'page')  # the steps of a beat that a side bar request alone makes due
NOT_HERE = 'nothing to do here: no chat outside Claude coordinates this project from this place'
# Every variable by which a gate tells whose shell a command runs in. They reach the beat from the chat above the tick; there
# nothing stands above any more that would cancel them. CLAUDE_CONFIG_DIR and CODEX_HOME say where things are: they stay.
CALLER_MARKS = frozenset({identity.SESSION_ENV, 'CLAUDE_PID', 'CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT', *identity.PI_ENV_KEYS,
                          'SINTER_PI_PID', 'AI_AGENT', *CODEX_ENV, 'CODEX_TOOL_CALL_ID'})
CALLER_MARKS_START = ('ANTIGRAVITY_', 'CODEX_SANDBOX')


@dataclass(frozen=True)
class Beat:
    """One beat, as each of its steps reads it."""
    root: Path
    project: Path
    env: Mapping[str, str]
    now: datetime
    member: str | None  # who caused it, for the log's lines alone
    revision: int  # the seat's when it began
    by: str = TICK
    shared: dict[str, object] = field(default_factory=dict)  # what one step leaves for a later one
    began: float = field(default_factory=time.monotonic)

    def elapsed(self) -> timedelta:
        return timedelta(seconds=time.monotonic() - self.began)


# -- where, by whom, how often ------------------------------------------------------------------------------------------

def _is_place(data: Mapping, root: Path, seat: Seat) -> bool:
    """Whether the holder is at home here. Where its commands ran says it alone; until one ran, where it took the seat does:
    either of two places would else count as its own."""
    ran = data.get(marks.RUNS_FROM)
    is_known = isinstance(ran, dict) and ran.get('chat') == seat.chat and ran.get('revision') == seat.revision
    return plan_run._is_from(ran if is_known else data.get(marks.SEAT_FROM), plan_run.runs_from(root, seat))


def standing(conn: store.Connection, root: Path, project: Path) -> Seated | None:
    """The seat a beat works for from here: outside Claude, its chat joined and not thrown out, this place its own."""
    seated = project_seat(project, conn)
    if seated is None or seated.seat.harness == CLAUDE or seated.seat.chat is None:
        return None
    if not _is_place(seated.record.data, root, seated.seat):
        return None
    if is_running(seated, conn, ()) is False or msg_store.is_shut_out(conn, str(seated.seat.chat), seated.seat.since):
        return None
    return seated


def _is_due(kept: object, now: datetime) -> bool:
    at = _parse_stamp(str(kept.get('at'))) if isinstance(kept, dict) else None
    return at is None or not -SET_BACK <= now - at <= EVERY


def _claimed(root: Path, project: Path, env: Mapping[str, str], now: datetime, by: str) -> tuple[Seated, str | None] | None:
    """This beat is the caller's: the seat and who caused it, once the mark is written. Looked at first without the write lock."""
    with _reading(project) as conn:
        if (conn is None or standing(conn, root, project) is None or not _is_due(store.get_setting(conn, MARK), now)
                or not plan_run._may_cause(conn, project, env)):
            return None
    _claim(project)
    with _writing(project) as conn:
        seated = standing(conn, root, project)
        if seated is None or not _is_due(store.get_setting(conn, MARK), now):
            return None
        member = plan_run._member(conn, root, env, project, seated)
        kept = store.get_setting(conn, MARK)
        window = _stamp(now) if by == WINDOW else kept.get('window') if isinstance(kept, dict) else None  # a tick's beat may follow it
        store.set_setting(conn, MARK, {'at': _stamp(now), 'member': member, 'by': by, 'taken': by != TICK, 'window': window})
    return seated, member


def is_window_near(conn: store.Connection, now: datetime) -> bool:
    kept = store.get_setting(conn, MARK)
    at = _parse_stamp(str(kept.get('window'))) if isinstance(kept, dict) else None
    return at is not None and -SET_BACK <= now - at <= WINDOW_NEAR


def _taken(root: Path, project: Path, now: datetime) -> tuple[Seated, str | None] | None:
    """The claim a tick made for the process it started: the seat, and who caused it."""
    def is_waiting(kept: object) -> bool:
        at = _parse_stamp(str(kept.get('at'))) if isinstance(kept, dict) and kept.get('taken') is False else None
        return at is not None and timedelta(0) <= now - at < TAKEN_WITHIN
    with _reading(project) as conn:
        if conn is None or not is_waiting(store.get_setting(conn, MARK)):
            return None
    _claim(project)
    with _writing(project) as conn:
        kept = store.get_setting(conn, MARK)
        seated = standing(conn, root, project)
        if seated is None or not isinstance(kept, dict) or not is_waiting(kept):
            return None
        store.set_setting(conn, MARK, {**kept, 'taken': True})
    return seated, str(kept['member']) if kept.get('member') is not None else None


# -- the start from a tick ---------------------------------------------------------------------------------------------

def without_marks(env: Mapping[str, str]) -> dict[str, str]:
    return {name: value for name, value in env.items()
            if name.upper() not in CALLER_MARKS and not name.upper().startswith(CALLER_MARKS_START)}


def from_tick(root: Path, env: Mapping[str, str], now: datetime) -> None:
    """A beat is due -> it is claimed for this tick's chat, and a process of its own runs it: the tick waits for nothing. The
    gates are asked here, where the chat still stands above."""
    from sessions_msg_ring_due import spawn  # call time: a due beat alone starts one
    from sessions_tick import _own_scope  # call time: it sits above this part

    def run() -> int:
        project = find_caller(root, env).root
        if _claimed(root, project, env, now, TICK) is not None:
            once_saved(lambda: _started(spawn, project, env))
        return 0
    with contextlib.suppress(Exception):  # the next tick looks again
        _own_scope(run)


def _called(root: Path, project: Path, env: Mapping[str, str]) -> tuple[Seated, str | None] | None:
    """A side bar request waits: a beat of FOR_A_REQUEST is due whatever the mark says, and leaves the mark as it is. A tick
    never asks this: a file alone starts no beat of its own."""
    from sessions_beat_requests import is_waiting  # call time: it reads this part's Beat
    with _reading(project) as conn:
        seated = standing(conn, root, project) if conn is not None else None
        if conn is None or seated is None or not is_waiting(conn, project) or not plan_run._may_cause(conn, project, env):
            return None
        return seated, plan_run._member(conn, root, env, project, seated)


def for_a_request(root: Path, project: Path, env: Mapping[str, str]) -> bool | None:
    """`account` wrote a request here: one beat for it, as a lone chat's tick may come after the request has lapsed. False: no
    beat works here, or not for this caller. None: the next beat applies it, as this chat's shell may be sandboxed: a beat started
    there could not write the accounts' registry, and would use the request up."""
    from privacy_sandbox import sandbox_on  # call time, as in from_tick
    from sessions_msg_ring_due import spawn
    with contextlib.suppress(Exception):  # the request is written: the command's answer stands
        if _called(root, project, env) is None:
            return False
        return None if sandbox_on(env, project) else spawn(project, without_marks(env), ('beat',))
    return False


def _started(spawn: Callable[..., bool], project: Path, env: Mapping[str, str]) -> None:
    spawn(project, without_marks(env), ('beat',))


# -- one beat ----------------------------------------------------------------------------------------------------------

def _end(projects: Sequence[Path]) -> None:
    """The process ends, whatever it waits for. The store's journal is there while a write is open: a coordinator in a sandbox
    may not undo one that was cut off, so its commands would stop until another program opens the store."""
    last = time.monotonic() + WRITE_ENDS
    while time.monotonic() < last and any(os.path.lexists(f'{project / DATABASE}-journal') for project in projects):
        time.sleep(0.02)
    os._exit(1)


@contextlib.contextmanager
def _ending(projects: Sequence[Path]) -> Iterator[None]:
    """_end after ENDS_AFTER. `projects`: filled once the project is known."""
    timer = threading.Timer(ENDS_AFTER, _end, (projects,))
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()


def run_beat(root: Path, env: Mapping[str, str], now: datetime, as_json: bool = False, is_window: bool = False) -> int:
    """`beat`: each step in a write of its own, and a failed one costs only itself. `is_window`: a VS Code window waits for the
    answer, so the ring goes to a process of its own; and it can open a chat."""
    from sessions_beat_ring import send_handed  # call time: it reads this part's Beat
    from sessions_tick import _own_scope  # call time, as above
    projects: list[Path] = []
    found: list[Beat] = []
    steps = list(STEPS)

    def begin() -> int:
        project = projects[0]
        with _reading(project) as conn:
            if conn is None or standing(conn, root, project) is None:
                return 1
        # a tick's claim is left to the process that the tick started
        by, taken = (WINDOW, None) if is_window else (TICK, _taken(root, project, now))
        if taken is None:
            by = by if is_window else COMMAND
            taken = _claimed(root, project, env, now, by)
        if taken is None:
            taken = _called(root, project, env)
            steps[:] = [(name, step) for name, step in STEPS if name in FOR_A_REQUEST]
        if taken is not None:
            found.append(Beat(root, project, without_marks(env), now, taken[1], taken[0].seat.revision, by))
        return 0

    with _ending(projects):
        projects.append(find_caller(root, env, need_records=False).root)
        is_elsewhere = _own_scope(begin)
        ran = [name for name, step in steps if _ran(found[0], name, step)] if found else []
        if not is_window and not is_elsewhere and send_handed(root, projects[0], without_marks(env), now):
            ran.append('sent')
    answer: dict[str, object] = {'ran': ran} if found or ran else {'why': NOT_HERE if is_elsewhere else NOT_DUE}
    print(json.dumps(answer) if as_json else ', '.join(ran) or str(answer.get('why') or '') or 'nothing was due')
    return 0


def _ran(beat: Beat, name: str, step: Callable[[Beat], bool]) -> bool:
    """One step; whether it did something. Its error: one line in the log, the same once an hour."""
    from sessions_tick import _own_scope  # call time, as above
    done: list[bool] = []

    def run() -> int:
        done.append(step(beat))
        return 0
    try:
        _own_scope(run)
    except Exception as error:  # noqa: BLE001 - the steps after it still run
        with contextlib.suppress(Exception):
            _own_scope(lambda: _failed(beat, name, error))
        return False
    finally:
        marks.MARKS.clear()  # the beat's own step runs the plan: none is run again at the command's end
    return bool(done and done[0])


def _failed(beat: Beat, name: str, error: Exception) -> int:
    plan_run._log_failure(beat.project, beat.now, name, error, FAILED)
    return 0


def in_the_seat(beat: Beat, conn: store.Connection) -> Seated | None:
    """The seat, asked again in a step's own write: still the one this beat began for."""
    seated = standing(conn, beat.root, beat.project)
    return seated if seated is not None and seated.seat.revision == beat.revision else None


def _roll(beat: Beat) -> bool:
    """Today's day from the last one's numbers. Nothing of the holder's is needed: a day opened gives nobody work."""
    from sessions_day import _local_moment, _no_roll, _roll as roll  # call time: they load most of the rest
    with _reading(beat.project) as conn:
        seated = in_the_seat(beat, conn) if conn is not None else None
    start = read_day_start(beat.project)
    if (seated is None or read_mode(beat.project) != AUTONOMOUS or f'{_local_moment(beat.now):%H:%M}' < start
            or _no_roll(seated.record.day, beat.now, start) is not None):
        return False
    _claim(beat.project)
    with _writing(beat.project) as conn:
        seated = in_the_seat(beat, conn)
        if seated is None or read_mode(beat.project) != AUTONOMOUS:
            return False
        rolled = roll(unnamed_caller(beat.root, beat.project), seated.record, beat.now, start)
        if isinstance(rolled, str):
            return False
        roles.log(conn, _stamp(beat.now), roles.COORDINATOR, seated.seat.revision, beat.member, ROLLED,
                  {'cause': 'beat', 'for': seated.seat.member, 'day': rolled[0], 'grants': rolled[1]})
    return True


def _budget(beat: Beat) -> bool:
    """The newest seven-day reading a Claude chat saved here, into the ledger."""
    from sessions_usage import _newer, accounts_path, keep_reading, load_for_write  # call time, as above
    usage = project_usage(beat.project) or {}
    seven, at = usage.get('sevenDay'), str(usage.get('at') or '')
    moment = _parse_moment(at)
    if not isinstance(seven, dict) or moment is None:
        return False
    registry = load_for_write(accounts_path(beat.env))
    _claim(beat.project)
    with _writing(beat.project) as conn:
        seated = in_the_seat(beat, conn)
        if seated is None or not _newer(at, _ledger(seated.record.data.get('budget')).at):
            return False
        keep_reading(unnamed_caller(beat.root, beat.project), seated.record, registry, beat.now, float(seven['percentUsed']),
                     seven.get('resetsAt'), at, moment)
    return True


def _page(beat: Beat) -> bool:
    from sessions_beat_page import page  # call time: it reads this part's Beat
    return page(beat)


def _live(beat: Beat) -> bool:
    from sessions_beat_page import live_list  # call time, as above
    return live_list(beat)


def _notices(beat: Beat) -> bool:
    from sessions_beat_notices import tell  # call time, as above
    return tell(beat)


def _show(beat: Beat) -> bool:
    from sessions_beat_notices import show  # call time, as above
    return show(beat)


def _message_rings(beat: Beat) -> bool:
    """The messages' rings due now, in a process of their own: where no Claude chat ticks, nothing else fires them."""
    from sessions_msg_ring_due import any_due, BY_ITSELF, spawn  # call time, as above
    return any_due(beat.project, beat.now, by_itself=True) and spawn(beat.project, beat.env, BY_ITSELF)


def _ring(beat: Beat) -> bool:
    from sessions_beat_ring import ring  # call time, as above
    return ring(beat)


def _reopen(beat: Beat) -> bool:
    if beat.by != WINDOW:  # nobody would take it, and a try would be gone
        return False
    from sessions_beat_reopen import reopen  # call time, as above
    return reopen(beat)


def _requests(beat: Beat) -> bool:
    from sessions_beat_requests import apply  # call time, as above
    return apply(beat)


def _plan(beat: Beat) -> bool:
    failed: list[str] = []
    ran = plan_run.run_plan_on(beat.root, beat.project, beat.env, beat.now, 'beat', causer=beat.member, failed=failed)
    beat.shared.update(plan=ran, broken=failed[0] if failed else None)  # no `ran` alone does not say that it failed
    return ran is not None and ran.is_written


ROLLED, FAILED = 'day rolled', plan_run.STEP_FAILED  # role_log's actions
STEPS: tuple[tuple[str, Callable[[Beat], bool]], ...] = (
    ('roll', _roll), ('budget', _budget), ('requests', _requests), ('plan', _plan), ('page', _page), ('live', _live),
    ('notices', _notices), ('shown', _show), ('message rings', _message_rings), ('ring', _ring), ('closed chat', _reopen))
