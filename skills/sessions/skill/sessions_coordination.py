"""The coordinator's file: its day, grants, usage budget and queue.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import dataclasses
import math
import os
import re
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

import role_identity  # beside this script: the process walk (j682)
import sessions_next  # beside this script: next lines as jobs (stage 4)
import sessions_process_chain  # chain_state read at call time: tests replace its readers
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import (
    AGREEMENT, AGREEMENT_LOCK_FILE, DEFAULT_AT_ONCE, DEFAULT_WEEK_DAYS,
    FILES_DIR, LOCK_GONE_TRIES, LOCK_STALE_SECONDS, LOCK_WAIT_SECONDS, _number, parse_filetime, _parse_moment, _parse_stamp,
    process_out_of_view, process_state, _queue_items, record_state, QUEUE_ORPHAN_DAYS, Queued, Record, Refusal,
    _same_start, SESSION_ID, _stamp, State,
    _text, WEEK_DAYS, WINDOW_SLACK, WriteFailed, JOB_HANDLE)
from sessions_files import load_session_files, _own_key, _reading, SessionFile, Start, _writing
from sessions_agreement import _coordinator_part
from sessions_own_folder import refuse_linked, refuse_outside
from sessions_when import when_text

if TYPE_CHECKING:  # annotations only: a run-time import here would be a cycle
    from sessions_directory import Caller


@dataclasses.dataclass(frozen=True)
class Day:
    """The coordinator's working day, opened and closed on the user's word."""
    id: str  # when it opened: the starts made in it carry this
    closed: str  # when it closed; '' while it is open
    auto: bool  # auto day: the coordinator clears work on its own judgment, within the total
    at_once: int  # the most sessions working at once
    total: int | None  # the most tasks the day may start; None: unlimited, chosen on purpose (day open needs one)
    paused_until: str = ''  # a stamp: before it, go and grant start nothing new; '' when never paused
    pause_reason: str = ''
    pace: bool = False  # j440: the places at once follow the week's pace (sessions_pace.py)

    @property
    def open(self) -> bool:
        return not self.closed

    def paused_at(self, now: datetime) -> bool:
        """Paused: open, and now before the pause's stamp. A pause lapses by itself, with no write."""
        until = _parse_stamp(self.paused_until)
        return self.open and until is not None and now < until


@dataclasses.dataclass(frozen=True)
class Grant:
    """The coordinator's clearance for a session's next tasks."""
    session_id: str  # the conversation it was granted to
    name: str
    count: int
    tasks: str
    granted: str  # when: the starts made under it carry this
    pid: int | None  # the process it was granted to, which a /clear keeps
    proc_start: int | None
    giver: str = ''  # the chat outside Claude that gave it; '': a Claude coordinator, or no chat id


def _day(item: object) -> Day | None:
    if not isinstance(item, dict) or _parse_stamp(_text(item.get('id'))) is None:
        return None
    return Day(id=_text(item.get('id')), closed=_text(item.get('closed')), auto=item.get('mode') == 'auto',
               at_once=_number(item.get('atOnce')) or DEFAULT_AT_ONCE, total=_number(item.get('total')),
               paused_until=_text(item.get('pausedUntil')), pause_reason=_text(item.get('pauseReason')),
               pace=item.get('pace') is True)


def _day_data(day: Day) -> dict:
    """A day as the coordinator's file holds it; the pause only while one is set."""
    data = {'id': day.id, 'closed': day.closed or None, 'mode': 'auto' if day.auto else 'normal',
            'atOnce': day.at_once, 'total': day.total}
    if day.paused_until:
        data |= {'pausedUntil': day.paused_until, 'pauseReason': day.pause_reason}
    if day.pace:
        data['pace'] = True
    return data


def _tomorrow(now: datetime) -> datetime:
    """The next local midnight: built as a wall-clock time, so a day across a clock change ends at its midnight."""
    return datetime.combine(now.astimezone().date() + timedelta(days=1), datetime.min.time()).astimezone()


def _today_start(now: datetime) -> datetime:
    """This local day's midnight, built as _tomorrow builds the next one."""
    return datetime.combine(now.astimezone().date(), datetime.min.time()).astimezone()


def _pause_text(day: Day, now: datetime) -> str:
    return f'Paused until {when_text(day.paused_until, now)} ({day.pause_reason})'


@dataclasses.dataclass(frozen=True)
class AccountDay:
    """One tracked account's day in the ledger (usage accounts D6): its unweighted move today and its last
    seven-day reading. Weighted by size only when read, so a size change re-weights today."""
    anchor: int  # the account's weekly reset anchor when last written (sessions_accounts.anchor_of)
    moved: float  # percent of its window used today: deltas in one window, a new window's whole percent
    last: float | None  # its last reading's percent
    resets_at: str
    at: str  # when that reading was taken: its local date is the day `moved` counts


@dataclasses.dataclass(frozen=True)
class Budget:
    """The daily usage budget's ledger: how much of the seven-day window today has used, from the readings the
    coordinator mod reports (`budget`). Today's share of the week is 100 / week_days percent."""
    week_days: int = DEFAULT_WEEK_DAYS  # 5 or 7; 0 = off
    date: str = ''  # the local date of the readings `used` counts: a reading starts the day it was taken in
    used: float = 0.0  # percent of the window used since that day's first reading
    last: float | None = None  # the last reading's percent
    resets_at: str = ''  # when the last reading's window resets
    at: str = ''  # when the last reading was taken
    left: str = ''  # the reset time of the meter an account switch left today: its readings count nothing (j202)
    accounts: tuple[AccountDay, ...] = ()  # tracking mode (j276 D6): one per tracked account read
    spent_reported: str = ''  # tracking mode: the local date `justSpent` was last reported in

    @property
    def share(self) -> float | None:
        """Today's share of the week, in percent of the window; None when the budget is off."""
        return round(100 / self.week_days, 1) if self.week_days else None


def _spent_text(ledger: Budget, now: datetime, used: float | None = None) -> str | None:
    """The warning once today's share of the week is used; None while it is not, or the budget is off. A warning,
    never a pause: only the user pauses, on purpose (j275, the user 2026-10-18). Every change that can
    spend the share says it: a reading, a new day, a shorter week, the board. `used`: today's used weighted across
    tracked accounts (sessions_day.weighted_used), else the ledger's own."""
    share, used = ledger.share, ledger.used if used is None else used
    if share is None or ledger.date != now.astimezone().date().isoformat() or used < share:
        return None
    # Halves up, as toFixed(1) in the mod and side bar: format rounds 1.25 to even, 1.2 against their 1.3.
    days = Decimal(used / share).quantize(Decimal('0.1'), ROUND_HALF_UP)
    return f"today's usage share is spent ({days} days' worth): a warning, the day runs on; usage never pauses work"


def _percent(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        return None
    return value


def _account_day(item: object) -> AccountDay | None:
    """One stored account day; None when it does not parse (dropped, never fatal)."""
    if not isinstance(item, dict):
        return None
    anchor, at = item.get('anchor'), _text(item.get('at'))
    if not isinstance(anchor, int) or isinstance(anchor, bool) or anchor < 0 or not at:
        return None
    return AccountDay(anchor=anchor, moved=_percent(item.get('moved')) or 0.0, last=_percent(item.get('last')),
                      resets_at=_text(item.get('resetsAt')), at=at)


def _budget(item: object) -> Budget:
    if not isinstance(item, dict):
        return Budget()
    week = item.get('weekDays')
    days = item.get('accounts')
    return Budget(week_days=week if week in WEEK_DAYS and not isinstance(week, bool) else DEFAULT_WEEK_DAYS,
                  date=_text(item.get('date')), used=_percent(item.get('used')) or 0.0,
                  last=_percent(item.get('last')), resets_at=_text(item.get('resetsAt')), at=_text(item.get('at')),
                  left=_text(item.get('left')),
                  accounts=tuple(day for day in map(_account_day, days if isinstance(days, list) else [])
                                 if day is not None),
                  spent_reported=_text(item.get('spentReported')))


def _budget_data(budget: Budget) -> dict:
    """A ledger as the coordinator's file holds it; the left meter, the account days and the date justSpent was
    reported only while set, so a ledger without accounts is written as before them."""
    data: dict[str, object] = {'weekDays': budget.week_days, 'date': budget.date or None, 'used': budget.used,
                               'last': budget.last, 'resetsAt': budget.resets_at or None, 'at': budget.at or None}
    data |= {'left': budget.left} if budget.left else {}
    if budget.accounts:
        data['accounts'] = [{'anchor': day.anchor, 'moved': day.moved, 'last': day.last,
                             'resetsAt': day.resets_at or None, 'at': day.at} for day in budget.accounts]
    return data | ({'spentReported': budget.spent_reported} if budget.spent_reported else {})


def _same_window(old: str, new: str) -> bool:
    """Whether two readings' reset times name one seven-day window: within WINDOW_SLACK (a reset time recomputed per
    response may wander), or either unknown."""
    before, after = _parse_moment(old), _parse_moment(new)
    return before is None or after is None or abs(after - before) < WINDOW_SLACK


def _window_ended(resets_at: str, moment: datetime) -> bool:
    """Whether a window had reset by `moment` (within WINDOW_SLACK); unknown counts as ended."""
    ends = _parse_moment(resets_at)
    return ends is None or moment >= ends - WINDOW_SLACK


def _grant(session_id: object, item: object) -> Grant | None:
    if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id) or not isinstance(item, dict):
        return None
    count, pid = _number(item.get('count')), item.get('pid')
    if count is None:
        return None
    return Grant(session_id=session_id, name=_text(item.get('name')) or session_id[:8], count=count,
                 tasks=_text(item.get('tasks')), granted=_text(item.get('granted')),
                 pid=pid if isinstance(pid, int) and not isinstance(pid, bool) else None,
                 proc_start=parse_filetime(item.get('procStart')), giver=_text(item.get('giver')))


PLAN_STATES = ('pending', 'granted', 'done')
_PLAN_JOB = re.compile(rf'\b{JOB_HANDLE.pattern}\b')


def plan_items(data: Mapping) -> list[dict]:
    """The day's plan (j549 D1) as the coordinator's data holds it: items in order, a damaged one left out."""
    raw = data.get('plan')
    return [dict(item) for item in (raw if isinstance(raw, list) else ())
            if isinstance(item, dict) and isinstance(item.get('id'), str) and isinstance(item.get('sessionId'), str)
            and item.get('state') in PLAN_STATES and isinstance(item.get('tasks'), str)]


def _plan_named(tasks: str) -> list[int]:
    """The jobs a tasks line names by handle, in order, once each."""
    return list(dict.fromkeys(int(found) for found in _PLAN_JOB.findall(tasks)))


def plan_line(data: Mapping) -> str | None:
    """The board's Plan line (D5): items not done, in order, then how many are; None without a plan."""
    items = plan_items(data)
    if not items:
        return None
    parts = [f"{item['id']} {item.get('name')} {', '.join(f'j{n}' for n in _plan_named(item['tasks']))} "
             f"{item['state']}" for item in items if item['state'] != 'done']
    done = sum(1 for item in items if item['state'] == 'done')
    return 'Plan: ' + '; '.join(parts + ([f'{done} done'] if done else [])) + '.'


@dataclasses.dataclass(frozen=True, kw_only=True)
class CoordinatorRecord:
    """A project's coordinator record in its sessions database, whoever holds the seat (sessions_seat)."""
    since: str
    data: dict  # the whole record: a write keeps what it does not change
    day: Day | None = None
    grants: tuple[Grant, ...] = ()


@dataclasses.dataclass(frozen=True, kw_only=True)
class Coordinator(CoordinatorRecord):
    """The Claude chat that holds the role."""
    holder: str  # the conversation that took the role
    pid: int | None
    proc_start: int | None


Held = TypeVar('Held', bound=CoordinatorRecord)


def record_from(data: object) -> CoordinatorRecord | None:
    """The record without its holder; None when it is no dict."""
    return CoordinatorRecord(since=_text(data.get('since')), data=data, **_pacing(data)) if isinstance(data, dict) else None


def regranted(held: Held, data: dict) -> Held:
    """`held` after a write in work: the day and grants of `data`, the same holder."""
    return dataclasses.replace(held, data=data, **_pacing(data))


def _pacing(data: dict) -> dict:
    grants = data.get('grants') if isinstance(data.get('grants'), dict) else {}
    return {'day': _day(data.get('day')), 'grants': tuple(grant for grant in (_grant(key, value) for key, value in
                                                                              grants.items()) if grant is not None)}


def _coordinator_from(data: object) -> Coordinator | None:
    """The Claude coordinator as its data holds it; None when no Claude session took the role (sessions_seat knows one
    outside Claude) or the data is damaged."""
    holder = data.get('holder') if isinstance(data, dict) else None
    if not isinstance(holder, str) or not SESSION_ID.fullmatch(holder):
        return None
    pid = data.get('holderPid')
    return Coordinator(holder=holder, pid=pid if isinstance(pid, int) and not isinstance(pid, bool) else None,
                       proc_start=parse_filetime(data.get('holderProcStart')), since=_text(data.get('since')),
                       data=data, **_pacing(data))


def load_coordinator(project: Path, foreign: bool = False) -> Coordinator | None:
    """The project's coordinator: its database's record; None with no database yet. `foreign`: another
    project's database, read only (_reading)."""
    with _reading(project, foreign) as conn:
        return _coordinator_from(store.read_coordinator(conn)) if conn is not None else None


def write_coordinator(project: Path, data: dict, stamp: str, changed: Iterable[int] = (),
                      added: Iterable[int] = ()) -> None:
    """Write the coordinator's record whole. Only the session taking the role writes it, through the script.
    `changed`: the queued jobs whose owner, title or text the command itself edited; `added`: the ids it gives new
    items (store.write_coordinator)."""
    with _writing(project) as conn:
        store.write_coordinator(conn, data, stamp, changed, added)


def agreement_lock(project: Path) -> contextlib.AbstractContextManager[None]:
    """Hold the project's agreement lock: `space` and setup's refresh both read-modify-write the agreement whole.
    Refusal where that file is a link or lies behind one that leaves the project."""
    refuse_outside(project, project / AGREEMENT, replaced=True)
    return _project_lock(project, AGREEMENT_LOCK_FILE, "The project's agreement is busy (another write holds it): "
                                                       'try again in a moment.')


def _project_lock(project: Path, name: str, busy: str) -> contextlib.AbstractContextManager[None]:
    """A lock file in the project's sessions folder (file_lock)."""
    return file_lock(project / FILES_DIR / name, busy)


@contextlib.contextmanager
def file_lock(path: Path, busy: str) -> Iterator[None]:
    """A lock taken by creating `path`; one older than LOCK_STALE_SECONDS was left by a write that died. `busy` is
    the refusal when it stays held past LOCK_WAIT_SECONDS."""
    refuse_linked(path.parent)
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    refused = 0
    while True:
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            refused = 0
            try:
                age = time.time() - path.stat().st_mtime
            except OSError:
                continue  # released between the two calls
            if age > LOCK_STALE_SECONDS:
                try:
                    path.unlink()
                    continue
                except OSError:  # may not delete it: held
                    pass
            if time.monotonic() >= deadline:
                raise Refusal(busy) from None
            time.sleep(0.05)
        except PermissionError:
            # Windows: a holder's file is being deleted. None there each time: a real fault.
            refused = 0 if os.path.lexists(path) else refused + 1
            if os.name != 'nt' or refused > LOCK_GONE_TRIES:
                raise
            if time.monotonic() >= deadline:
                raise Refusal(busy) from None
            time.sleep(0.05)
    try:
        os.write(handle, str(os.getpid()).encode('ascii'))
        os.close(handle)
        yield
    finally:
        with contextlib.suppress(OSError):
            path.unlink()


@dataclasses.dataclass(frozen=True)
class OwnJob:
    """One of the caller's own open jobs named by handle (stage 4: its next list, its requests): no sender."""
    id: int
    job: str


def _own_jobs(caller: Caller, mine: SessionFile | None) -> list:
    """The caller's open jobs, as rows (empty with no database or no row yet)."""
    with _reading(caller.root) as conn:
        key = _own_key(conn, caller, mine, make=False) if conn is not None else None
        return list(store.open_jobs(conn, key)) if key is not None else []


def _named_own_job(caller: Caller, mine: SessionFile | None, line: str):
    """The caller's open job a `go --task` line names (stage 4, D5): by leading handle, else by title, listed
    first. An unresolved leading handle cannot spend a grant as a free-text start."""
    jobs = _own_jobs(caller, mine)
    number = sessions_next.job_named(line, jobs)
    if number is None and (missing := sessions_next.handle_of(line)) is not None:
        raise Refusal(f'You have no open j{missing} (see backlog).')
    return next((job for job in jobs if job['id'] == number), None) if number is not None else None


def queued_for(coordinator: CoordinatorRecord | None, ids: Iterable[str], done: Iterable[int]) -> list[Queued]:
    """A session's queued work, open only: the items under any id it has had, minus those it finished, in queue
    order (ids grow as items are queued)."""
    if coordinator is None:
        return []
    queue, finished = _queue_items(coordinator.data), set(done)
    found = {item.id: item for sid in ids for item in queue.get(sid, ('', []))[1] if item.id not in finished}
    return [found[number] for number in sorted(found)]


def _next_queue_id(data: Mapping[str, object], files: Mapping[str, SessionFile], last_job: int = 0) -> int:
    """The next item's id: past every id ever counted, held or finished, so a reset coordinator record never gives
    a new item an id some session already lists as finished (review S14), and past every job id the database gave
    (an item is a job, under its own id)."""
    held = [item.id for _, items in _queue_items(data).values() for item in items]
    finished = [number for file in files.values() for number in file.queue_done]
    return 1 + max([_number(data.get('queueLast')) or 0, *held, *finished, last_job])


def _tidied_queue(data: Mapping[str, object], files: Mapping[str, SessionFile], now: datetime) -> dict:
    """The queue as the coordinator's next write keeps it: items under an id a session had before a /clear move to
    its file's id; finished items go; a key naming no session file goes once its newest item is QUEUE_ORPHAN_DAYS
    old (from the write only: its jobs stay open, spec W); empty keys go."""
    current = {former: file.session_id for file in files.values() for former in file.former_ids}
    current.update((sid, sid) for sid in files)
    finished = {number for file in files.values() for number in file.queue_done}
    cutoff = now - timedelta(days=QUEUE_ORPHAN_DAYS)
    kept: dict[str, tuple[str, list[Queued]]] = {}
    for key, (name, items) in _queue_items(data).items():
        target = current.get(key)
        if target is None:
            newest = max((_parse_stamp(item.queued) for item in items if _parse_stamp(item.queued)), default=None)
            if newest is None or newest < cutoff:
                continue
            target = key
        held_name, held = kept.get(target, (name, []))
        merged = {item.id: item for item in (*held, *items) if item.id not in finished}
        kept[target] = (name if key == target else held_name, [merged[number] for number in sorted(merged)])
    return _queue_data(kept)


def _queue_data(queue: Mapping[str, tuple[str, list[Queued]]]) -> dict:
    """The queue as the coordinator's record holds it, empty keys left out."""
    return {key: {'name': name, 'items': [{'id': q.id, 'job': q.job, 'text': q.text, 'queued': q.queued,
                                           **({'sender': {'id': q.sender.session_id, 'name': q.sender.name}}
                                              if q.sender is not None else {}),
                                           **({'external': q.external} if q.external is not None else {}),
                                           **({'by': q.by} if q.by is not None else {})}
                                          for q in items]}
            for key, (name, items) in queue.items() if items}


def holder_record(coordinator: Coordinator, records: Iterable[Record],
                  state_of: Callable[[int, int | None], State] | None = None) -> Record | None:
    """The record of the process holding the role. First the process that took it, judged by pid and start time
    as _continued judges a changed conversation: a /clear never vacates the role, the process holds it under its
    new conversation id. Then, newest first, a process running the conversation that took it: a restart resumes
    that conversation in a new process, and may leave the old process's record behind. With `state_of`, a
    process that has ended is passed over, and one verified as running wins over one that cannot be checked:
    our own sessions can always be checked, so such a record is most likely an ended process whose pid went
    to a process Windows will not open."""
    records = list(records)
    by_process = [record for record in records
                  if coordinator.pid is not None and coordinator.proc_start is not None
                  and record.pid == coordinator.pid and record.proc_start is not None
                  and _same_start(record.proc_start, coordinator.proc_start)]
    by_conversation = sorted((record for record in records if record.session_id == coordinator.holder),
                             key=lambda record: record.proc_start or 0, reverse=True)
    candidates = by_process + by_conversation
    if state_of is None:
        return next(iter(candidates), None)
    states = [(record, record_state(record, state_of)) for record in candidates]
    return next((record for wanted in (State.RUNNING, State.UNVERIFIED) for record, state in states
                 if state is wanted), None)


def holder_running(coordinator: Coordinator, records: Iterable[Record],
                   state_of: Callable[[int, int | None], State] = process_state) -> bool:
    """Whether a process holding the role still runs. Unverified counts as running: a role is never taken on a
    guess."""
    return holder_record(coordinator, records, state_of) is not None


# -- the caller's process (spec D1, D1a, D7) ------------------------------------------------------------------------
Chain = Callable[[int, 'Caller'], bool | None]  # (pid, caller) -> pid in the caller's process chain; None unreadable
UNAVAILABLE_LINE = '(process check unavailable here: identity by environment)'
BY_PROCESS = "(checked by process: run it from the coordinator's own session)"
_unavailable_said = False  # say_unavailable prints once per run; conftest resets it


def _real_chain(pid: int, caller: Caller) -> bool | None:
    """CHAIN's default: this process's chain state; `caller` unused (an outside caller type may need it later)."""
    return sessions_process_chain.chain_state(pid)


CHAIN: Chain = _real_chain  # the one test seam: read as sessions_coordination.CHAIN, never imported by name


def _real_nested() -> bool:
    """j682: this process's Claude runs under another harness (a Codex chat's `claude -p`): that harness's worker. An
    unreadable walk says nothing here (own_process answers for it). Its own row is left out: unproven for an npm Claude
    on macOS, which caller_proof binds (R1-I1)."""
    walk = role_identity.read_walk()
    if walk is None:
        return False
    own = role_identity.harness_row(walk)
    above = walk[walk.index(own) + 1:] if own is not None else walk
    return role_identity.under_other_harness(os.environ, above)


NESTED: Callable[[], bool] = _real_nested  # a test seam like CHAIN


def say_unavailable() -> None:
    """Tell the user once per run that identity came from the environment: the process chain is unreadable here."""
    global _unavailable_said
    if not _unavailable_said:
        _unavailable_said = True
        print(UNAVAILABLE_LINE, file=sys.stderr)


def own_process(caller: Caller, state_of: Callable[[int, int | None], State] = process_state,
                chain: Chain | None = None) -> tuple[Record | None, bool]:
    """(proven own record, unavailable). Proven = the record CLAUDE_PID picked runs (UNVERIFIED never counts for
    authority) and its pid is in this process's chain. Chain unreadable, or the record's process out of view (the
    Bash sandbox: the rule `check` applies) -> (that record, True): env identity, never a proof."""
    own = caller.own
    if own is None:
        return None, False
    if process_out_of_view(own):
        return own, True
    state = (chain or CHAIN)(own.pid, caller)
    if state is None:
        return own, True
    if state is True and record_state(own, state_of) is State.RUNNING:
        return own, False
    return None, False


def coordinator_process(caller: Caller, coordinator: Coordinator,
                        state_of: Callable[[int, int | None], State] = process_state,
                        chain: Chain | None = None) -> bool | None:
    """Whether the caller is the role holder's process (proves the process, not that the row is the owner's).
    None = chain unreadable and today's env compare holds (an UNVERIFIED holder too: a sandboxed coordinator's
    records are out of view); the caller decides what None may do. A Claude under another harness never is (j682):
    `claude -p --resume` of the holder's conversation from a Codex chat runs as the holder's record."""
    own, unavailable = own_process(caller, state_of, chain)
    if own is None or NESTED():
        return False
    holder = holder_record(coordinator, caller.records, state_of)
    if unavailable:
        return None if holder is not None and holder.pid == own.pid else False
    return (holder is not None and record_state(holder, state_of) is State.RUNNING and holder.pid == own.pid
            and own.proc_start is not None and holder.proc_start is not None
            and _same_start(own.proc_start, holder.proc_start))


def _is_coordinator(caller: Caller, coordinator: Coordinator,
                    state_of: Callable[[int, int | None], State] = process_state) -> bool:
    """The caller is the role holder's process, proven by its process chain (spec D1). Chain unreadable: identity by
    environment, as before, said once (D1a)."""
    found = coordinator_process(caller, coordinator, state_of)
    if found is None:
        say_unavailable()
    return found is not False


def grant_for(coordinator: CoordinatorRecord, session_id: str, record: Record | None) -> Grant | None:
    """A session's grant: the one given to its conversation, else the one given to its process (pid and start
    time), which a /clear keeps while the conversation id changes."""
    mine = next((grant for grant in coordinator.grants if grant.session_id == session_id), None)
    if mine is not None or record is None or record.proc_start is None:
        return mine
    return next((grant for grant in coordinator.grants if grant.pid == record.pid and grant.proc_start is not None
                 and _same_start(grant.proc_start, record.proc_start)), None)


def clearance(grant: Grant | None, starts: Iterable[Start]) -> int:
    """What is left of a grant: its count, less the starts made under it."""
    if grant is None:
        return 0
    return max(0, grant.count - sum(1 for start in starts if start.by == 'grant' and start.grant == grant.granted))


def _holds_role(session_id: str, file: SessionFile | None, coordinator: Coordinator | None) -> bool:
    """Whether this conversation, or one it continues (/clear), took the role."""
    return coordinator is not None and (session_id == coordinator.holder
                                        or (file is not None and coordinator.holder in file.former_ids))


def project_coordinator(project: Path, foreign: bool = False) -> Coordinator | None:
    """The project's Claude coordinator (in any tool: sessions_seat.project_seat): its role file, while the project's
    agreement has the coordinator section. Without the section the role does not count, so setup --no-coordinator ends
    it. `foreign`: load_coordinator's."""
    try:
        text = (project / AGREEMENT).read_text(encoding='utf-8')
    except OSError:
        return None
    return load_coordinator(project, foreign) if _coordinator_part(text) else None


def _queued_of(coordinator: CoordinatorRecord | None, session_id: str, file: SessionFile | None) -> list[Queued]:
    """The work the coordinator queued for a session, under any id it has had, not yet finished."""
    ids = [session_id, *((file.session_id, *file.former_ids) if file is not None else ())]
    return queued_for(coordinator, ids, file.queue_done if file is not None else ())


def _my_queued(caller: Caller, mine: SessionFile | None) -> list[Queued]:
    from sessions_seat import project_seat  # call time: it imports this module
    seated = project_seat(caller.root)
    return _queued_of(seated.record if seated is not None else None, caller.session_id, mine)


def _save_coordinator(caller: Caller, data: dict, what: str, now: datetime, changed: Iterable[int] = (),
                      added: Iterable[int] = ()) -> None:
    """Write the coordinator's record, its queue tidied (_tidied_queue; a re-keyed id needs no `changed`: reads fold
    every key). A failed write changes nothing, and says so in one line (WriteFailed). `changed`, `added`: as in
    write_coordinator."""
    queue = _tidied_queue(data, load_session_files(caller.root), now)
    data = {key: value for key, value in data.items() if key != 'queue'}
    if queue:
        data['queue'] = queue
    try:
        write_coordinator(caller.root, data, _stamp(now), changed, added)
    except OSError as error:
        raise WriteFailed(f'Could not {what} ({error}). Nothing changed; try again in a moment.') from error
