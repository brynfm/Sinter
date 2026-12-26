"""Session activity, stuck work and close eligibility shared by the board and roadmap."""
from __future__ import annotations

import dataclasses
import math
import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path

from sessions_base import (
    CHEAP_CONTEXT, CLEARED_STUCK_HOURS, OPENED_FILE, REOPEN_WAIT_MINUTES, USER_QUIET_MINUTES, FRESH_START_SECONDS,
    HANDOVER_STUCK_HOURS, STUCK_OVERDUE_TIMES, WAIT_STUCK_HOURS, _parse_stamp, _text, Record, STALE_GAP_MINUTES,
    STALE_MINUTES, _stamp, QUIET_MINUTES)
from sessions_files import agents_running, SessionFile, Status
from sessions_ask_items import Ask, asks_on_user, stuck_on_user
from sessions_coordination import CoordinatorRecord
from sessions_background import is_working
from sessions_directory import Directory, Dormant, Row
from sessions_park import park_of
from sessions_day import _clearance_of, _started_today, _working
from sessions_here_line import _file_status  # noqa: F401  (re-exported)
from sessions_reopen import _dashboard_json
from sessions_seen import read_seen


def _warm_deadline(row: Row) -> datetime | None:
    """When a wake of this session starts to cost a cache re-write (j290): its warm_until, past or not; None while its
    turn runs (that keeps it warm), when not known, or when its context is under CHEAP_CONTEXT (cheap whenever)."""
    busy = row.record is not None and row.record.status == 'busy'
    cheap = row.warmth.context is not None and row.warmth.context < CHEAP_CONTEXT
    return None if busy or cheap else row.warmth.warm_until


def quiet_since(row: Row, now: datetime, saved: tuple[int, str] | None, pi_runs: int) -> datetime | None:
    """Since when a running turn has made no step, once that is QUIET_MINUTES: it may hang. None: not busy, not checked,
    or an agent of its own at work (`saved`: its count and when, as project_agents gives it). Its end is a step too."""
    record = row.record
    if record is None or record.status != 'busy' or _unchecked(row) or pi_runs or agents_running(record, saved):
        return None
    signs = (record.status_updated_at, row.warmth.stepped_at, _parse_stamp(saved[1]) if saved is not None else None)
    since = max((sign for sign in signs if sign is not None), default=None)
    return since if since is not None and now - since >= timedelta(minutes=QUIET_MINUTES) else None


def _unchecked(row: Row) -> bool:
    """Its process could not be checked (State.UNVERIFIED): the board shows it unknown, never busy or idle."""
    return row.status.endswith(', unverified')


def _stale(row: Row, status: Status | None, now: datetime) -> bool:
    """A status line the session has worked past (board truth §4): STALE_MINUTES old or more, and the session busy
    now or its last state change STALE_GAP_MINUTES or more after the line. A change stamped after now counts for
    nothing, and a session with no record is never stale."""
    written = _parse_stamp(status.at) if status is not None else None
    record = row.record
    if written is None or record is None or now - written < timedelta(minutes=STALE_MINUTES):
        return False
    if record.status == 'busy':
        return True
    changed = record.status_updated_at
    return changed is not None and changed <= now and changed - written >= timedelta(minutes=STALE_GAP_MINUTES)


def _stuck_on_name(directory: Directory, session_id: str) -> str:
    """The session a stuck line waits on: its name now when running, its last when closed, else its id's start."""
    current = directory.aliases.get(session_id, session_id)
    if current in directory.display:
        return directory.display[current]
    closed = [entry for entry in directory.dormant + directory.old if entry.session_id == session_id]
    return (closed[0].name or closed[0].short_id) if closed else session_id[:8]


GRANT_HANDLE = re.compile(r'\bj(\d+)\b')


@dataclasses.dataclass(frozen=True)
class StuckWork:
    """Work nobody picked up past its age (j42 T3): a grant unstarted, a handover unmoved, a wait unanswered.
    Derived on each read, never stored: the same item every refresh until it moves."""
    kind: str  # 'cleared', 'handover' or 'wait'
    session_id: str
    name: str
    jobs: tuple[int, ...]
    what: str  # the grant's tasks, the handover's title, or `<waited on>: <job>`
    since: datetime  # its last move: the age runs from here
    hours: int
    overdue: bool  # STUCK_OVERDUE_TIMES its age: the coordinator's to take back or drop, never the user's (j649)
    answered: bool = False  # a wait whose hand-back is in the waiter's backlog: it owes `wait --done`, never overdue

    def data(self) -> dict:
        return {'kind': self.kind, 'session': self.session_id, 'name': self.name, 'jobs': list(self.jobs),
                'what': self.what, 'since': _stamp(self.since), 'hours': self.hours, 'overdue': self.overdue,
                'answered': self.answered,
                'needsYou': False}  # constant: older board pages still read it; stuck work never needs the user


def _stuck_job_view(row) -> dict:
    """A job row's fields the stuck sweep reads, keyed as board --json's jobs are."""
    return {'stageAt': row['stage_at'] or row['created_at'], 'current': bool(row['current']),
            'closedAt': row['closed_at'], 'origin': row['origin']}


def _stuck_work(coordinator: CoordinatorRecord | None, directory: Directory, files: Mapping[str, SessionFile],
                jobs: Mapping[int, Mapping], now: datetime) -> list[StuckWork]:
    """Each session's stuck work, running sessions then closed ones. A queued job never cleared waits by design: only a
    grant flags. A grant: clearance left, its session neither busy nor waiting (a prompt, an ask, a stuck line, a
    wait), no job it names current; its age from the latest of the grant, a start under it, a named job's stage move,
    the session's last turn (its record's state change). A wait on a flagged handover of the same job: that one item,
    naming the waiter. A wait whose hand-back came: `answered`, aged from it. A parked session's handovers and an
    unanswered wait on it: never (j55). A stamp after now (another clock) is passed over; an item with no readable
    first stamp is skipped, never guessed."""
    out: list[StuckWork] = []

    def flag(kind: str, session_id: str, name: str, numbers: Sequence[int], what: str, first: datetime | None,
             later: Sequence[datetime | None], hours: int) -> None:
        if first is None or first > now:
            return
        since = max(moment for moment in (first, *later) if moment is not None and moment <= now)
        age = now - since
        if age < timedelta(hours=hours):
            return
        out.append(StuckWork(kind, session_id, name, tuple(numbers), what, since, int(age.total_seconds() // 3600),
                             age >= timedelta(hours=hours * STUCK_OVERDUE_TIMES)))

    shown: list[tuple[str, str, SessionFile | None, Row | None]] = [
        (row.session_id, row.name or row.short_id, directory.files.get(row.session_id), row)
        for row in directory.running if not row.empty]
    shown += [(entry.session_id, entry.name or entry.short_id, files.get(entry.session_id), None)
              for entry in directory.dormant]
    current_id = directory.aliases.get
    handovers: dict[tuple[str, str, str], int] = {}  # (owner, sender, title) -> its item's place in `out`
    for session_id, name, file, row in shown:
        record = row.record if row is not None else None
        grant, left = _clearance_of(coordinator, row, file) if coordinator is not None and row is not None \
            else (None, 0)
        # Busy (j291: its background run too), or waiting on the user or another session: its item or wait says so.
        held = (record is not None and record.status in ('busy', 'waiting')) or bool(row and row.background) or (
            file is not None and (bool(file.asks) or file.waiting is not None
                                  or (file.status is not None and bool(file.status.stuck))))
        if grant is not None and left and not held:
            numbers = [int(number) for number in GRANT_HANDLE.findall(grant.tasks)]
            current = file.current_job if file is not None else None
            if not any(jobs.get(number, {}).get('current') or number == current for number in numbers):
                starts = [_parse_stamp(start.at) for start in (file.starts if file is not None else ())
                          if start.by == 'grant' and start.grant == grant.granted]
                moved = [_parse_stamp(jobs[number]['stageAt']) for number in numbers if number in jobs]
                turn = record.status_updated_at if record is not None else None
                flag('cleared', session_id, name, numbers, grant.tasks, _parse_stamp(grant.granted),
                     [*starts, *moved, turn], CLEARED_STUCK_HOURS)
        if file is None or park_of(coordinator, session_id, file, now) is not None:
            continue  # parked (j55): its handovers wait by design; asking about one would wake it
        for entry in file.backlog:
            job = jobs.get(entry.id) if entry.id is not None else None
            if entry.id is not None and job is not None and job['origin'] == 'handover' and not job['current'] \
                    and not job['closedAt']:
                if 'title' in job and _text(job['title']) != entry.job:
                    continue  # the earlier handover and the published job no longer agree
                flag('handover', session_id, name, [entry.id], entry.job, _parse_stamp(job['stageAt']), [],
                     HANDOVER_STUCK_HOURS)
                if out and out[-1].kind == 'handover' and out[-1].jobs == (entry.id,):
                    handovers[(session_id, current_id(entry.from_id, entry.from_id), entry.job)] = len(out) - 1
    for session_id, name, file, row in shown:  # after every handover: a wait may name one further down
        wait = file.waiting if file is not None else None
        if file is None or wait is None:
            continue
        on = current_id(wait.on_id, wait.on_id)
        place = handovers.get((on, session_id, wait.job))
        if place is not None:  # one piece of work: the handover's item, naming the waiter
            out[place] = dataclasses.replace(out[place], what=f'{out[place].what}; {name} waits on it')
            continue
        since = _parse_stamp(wait.since)
        back = [moment for entry in file.backlog if current_id(entry.from_id, entry.from_id) == on
                and (moment := _parse_stamp(entry.received)) is not None and since is not None and moment > since]
        if back:  # its hand-back came and `wait --done` was not run: never the user's to chase
            flag('wait', session_id, name, [], f'{wait.on_name}: {wait.job}', max(back), [], WAIT_STUCK_HOURS)
            if out and out[-1].kind == 'wait' and out[-1].session_id == session_id:
                out[-1] = dataclasses.replace(out[-1], overdue=False, answered=True)
            continue
        if park_of(coordinator, on, directory.files.get(on) or files.get(on), now) is None:  # a parked one: not asked
            flag('wait', session_id, name, [], f'{wait.on_name}: {wait.job}', since, [], WAIT_STUCK_HOURS)
    return out


def _stuck_on_user(file: SessionFile | None) -> bool:
    """Its stuck line waits on the user: an answered ask's question waits on its session (j142)."""
    return file is not None and stuck_on_user(file.status, file.asks)


def _asks_of(file: SessionFile | None) -> list[Ask]:
    """The asks that wait on the user (an answered one waits on its session: j142)."""
    return asks_on_user(file.asks) if file is not None else []


def _closed_on_board(directory: Directory) -> list[Dormant]:
    """The closed sessions the board may show: the listing's recent ones, and older ones whose transcript is gone."""
    return directory.dormant + [entry for entry in directory.old if entry.transcript_gone]


def finished_unseen(row: Row, file: SessionFile | None, seen: Mapping[str, datetime], now: datetime) -> bool:
    """j209 U3: its work ended while the user was not watching. A verified idle record with a state change, no
    background run of its own (j291: still working); not the coordinator, not an empty row; nothing waiting on the
    user (an ask, a prompt, a stuck line: Needs you shows those);
    seen (SEEN_FILE's stamp, else its process start: never looked at since) before it went idle, FRESH_START_SECONDS
    or more after its process started (sooner = the start itself, no work). A prompt makes it
    busy, so the state ends by itself. `now`: the caller's clock, for a stamp ahead of it (clocks) read as now."""
    record = row.record
    if record is None or row.empty or row.coordinator or _unchecked(row) or record.status != 'idle' or (
            is_working(row) or record.status_updated_at is None or row.status.startswith('waiting')):
        return False
    if _asks_of(file) or _stuck_on_user(file):
        return False
    if record.started_at is not None and (
            record.status_updated_at - record.started_at < timedelta(seconds=FRESH_START_SECONDS)):
        return False  # review I1: Claude Code stamps the state as its process starts (a reload, a reopen)
    seen_at = seen.get(row.session_id) or record.started_at
    return seen_at is None or min(seen_at, now) < min(record.status_updated_at, now)


@dataclasses.dataclass(frozen=True)
class CloseFacts:
    """j169 R2, R3: what close_by_coordinator reads. `opened`: OPENED_FILE, {id: openedAt ms}; `seen`: SEEN_FILE
    (read_seen; finished_unseen reads it too)."""
    opened: Mapping[str, int]
    seen: Mapping[str, datetime]


def _ms(moment: datetime) -> int:
    return round(moment.timestamp() * 1000)


def _whole_ms(value: object) -> int | None:
    """An OPENED_FILE value as ms: an integer (or a float with no fraction); else None. Python's json takes Infinity,
    NaN, 1e999: int() of them raised, failing every board and mod tick (T1 m1)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    return None


def close_facts_of(project: Path) -> CloseFacts:
    """OPENED_FILE: damaged reads as {}, an entry not a whole ms is skipped. SEEN_FILE: read_seen (damaged file or
    value = never seen). Remote and presence: not read (j169 rev 3: the same at the PC and away)."""
    entries = _dashboard_json(project, OPENED_FILE)
    opened = {sid: ms for sid, ms in ((sid, _whole_ms(value)) for sid, value in entries.items())
              if ms is not None} if isinstance(entries, dict) else {}
    return CloseFacts(opened=opened, seen=read_seen(project))


def coordinator_opened(facts: CloseFacts, session_id: str, started_at: datetime | None) -> bool:
    """j169 R2: the extension opened this id (OPENED_FILE entry) and its process started within REOPEN_WAIT_MINUTES
    after (ms, ends included). A /clear's new id has no entry; a reload's restart falls past the wait; no startedAt:
    never."""
    opened_at = facts.opened.get(session_id)
    if opened_at is None or started_at is None:
        return False
    return opened_at <= _ms(started_at) <= opened_at + REOPEN_WAIT_MINUTES * 60_000


def used_lately(facts: CloseFacts, session_id: str, now: datetime) -> bool:
    """j169 R3: SEEN_FILE stamps it within USER_QUIET_MINUTES (a stamp ahead of now counts as now); none: not used."""
    seen_at = facts.seen.get(session_id)
    return seen_at is not None and now - min(seen_at, now) < timedelta(minutes=USER_QUIET_MINUTES)


def close_by_coordinator(row: Row, file: SessionFile | None, closable: bool, facts: CloseFacts, now: datetime) -> bool:
    """j169 R3: the coordinator may close this tab now: coordinator-opened, can_close (`closable`; never the
    coordinator), no stuck line, no question (waitingFor), not used within USER_QUIET_MINUTES. Never one the user
    opened."""
    record = row.record
    stuck = file.status.stuck if file is not None and file.status is not None else ''
    return (closable and record is not None and record.waiting_for is None and not stuck
            and coordinator_opened(facts, row.session_id, record.started_at)
            and not used_lately(facts, row.session_id, now))


def _minutes_since(moment: datetime | None, now: datetime) -> int | None:
    return None if moment is None else max(0, int((now - moment).total_seconds() // 60))


def _day_done_and_running(coordinator: CoordinatorRecord, directory: Directory, holder: Record | None, now: datetime,
                          files: Mapping[str, SessionFile]) -> tuple[int, int]:
    """Today's starts as done and running: running = a working session whose latest start is today's, done = the
    rest."""
    day = coordinator.day
    started = _started_today(day, files.values())  # every session file, as the board counts
    running = 0
    for row in _working(coordinator, directory, holder, now):
        file = directory.files.get(row.session_id)
        if file is not None and any(start.day == day.id for start in file.starts):
            running += 1
    return max(0, started - running), running
