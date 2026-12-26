"""go: may this session start this task now.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import re
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Literal

import outside_hook_core as core
import sessions_fold  # beside this script: a job's folded jobs listed at pickup (j478)
import sessions_gpu as gpu  # beside this script: the machine-wide GPU record (j272, spec D5b)
import sessions_projects  # beside this script: projects' counting, date check and holds (spec 2026-10-16)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
import sessions_triage  # beside this script: triage first when due (j478 T)
from sessions_store import Connection
from sessions_base import (AGREEMENT, _clock, _line, NO_DAY_STARTS_MAX, process_state, Queued, Refusal, _stamp, State,
                           STOP, _unstuck, LINE_MAX, WriteFailed)
from sessions_files import load_session_files, once_saved, _own_key, _payload, _reading, SessionFile, Start, _writing
from sessions_agreement import _agreement_owner, agreement_style, parse_spaces, space_of, _spaces_part, WORKSPACE
from sessions_command_words import printed_word
from sessions_coordination import (
    clearance, Coordinator, CoordinatorRecord, Grant, _my_queued, _named_own_job, _own_jobs, OwnJob, _pause_text)
from sessions_seat import (CLAUDE, holder_record_of, is_running, last_seen, PACES_ONLY, project_seat, ROLE_ADDRESS,
                           seat_name, Seated, WAY_OUT)
from sessions_seat_move_lines import to_session
from sessions_seat_lines import seen_text
from sessions_seat_silent import look_behind, Said
from sessions_directory import (build_directory, Caller, Directory, _holder_name, _identity, _mine, _owner_name,
                                _session_caller, _waits_on)
from sessions_day import past_share, _releases
from sessions_decisions import print_decisions
from sessions_handover import _job_ref, text_elsewhere, _write_own
from sessions_mode import SHARE_SPENT
from sessions_here import _caller_grant
from sessions_park import Park, park_of
from sessions_role_standby import chat_roles
from sessions_when import when_text
from sessions_state import state_dir
import sessions_halt  # beside this script: the user's stop, pause or wrap-up (j765)

# j438 (the user, 2026-10-21): every session at least thinks about the skills it has, for repeatable work. Told at each
# new start; the session alone decides which fit, none included (never the coordinator). A resumed task was told once.
SKILLS_NUDGE = 'Think which of your skills fit it, then start.'
GPU_ENGINE_GO = 'Take the GPU with sessions.py gpu take --kind engine before each engine run; gpu release after.'
GPU_STUCK = 'GPU wait: '  # go's and gpu take's GPU stop as the stuck line (D2b); a later Go clears only that line


def _record_start(caller: Caller, mine: SessionFile | None, previous: Path | None, now: datetime, day: str,
                  task: str, by: str, grant: Grant | None, number: int | None = None) -> None:
    """Write a start into the caller's own file (retained_starts: which of the earlier ones stay). Its status line then
    says it is doing the task (its job leaves the next list as it becomes current: stage 4), and a stuck line clears
    (board truth §2). `grant`: the one that stands, spent by a `grant` start alone. `number`: the job started."""
    payload = _payload(mine, caller.session_id)
    granted = grant.granted if grant is not None else None
    start = {'day': day, 'task': task, 'at': _stamp(now), 'by': by, **({'grant': granted} if by == 'grant' else {})}
    payload['starts'] = retained_starts(payload['starts'], start, granted)
    if number is not None:
        payload['startJobs'] = [*payload.get('startJobs', ()), [start['at'], task, number]]
    status = payload['status'] or {'doing': '', 'next': [], 'stuck': '', 'at': ''}
    payload['status'] = {**_unstuck(status), 'doing': task, 'at': _stamp(now)}
    _write_own(caller, payload, previous, 'record the start')


def run_go(root: Path, env: Mapping[str, str], now: datetime, task: str | None = None,
           entry: int | str | None = None, state_of: Callable[[int, int | None], State] = process_state,
           needs: str | None = None) -> int:
    """`go`: may this session start this task now? 0 and a line starting `Go` when it may; STOP and what to do instead
    when it may not. The first that applies answers: the GPU held by the other kind (`needs`, else the job's recorded
    need: engine or local); no coordinator, or one outside Claude whose chat has left; the coordinator itself; the task
    already started; a park; a paused day; a
    running sender waiting on this session; clearance left; a Claude coordinator not running; no day open; a grant used up;
    no grant.
    A start that goes is written into the session's own file; go run again for a task already started today spends
    nothing, whatever the status line says now (j150: a reload, a reworded line). A grant used up with the current job
    started today and open names it (j168). A start that goes keeps the session's jobs (spec stage 2, R23): a named job
    becomes current; a task with no current job resumes a set-aside job of that title, else starts one at intake.
    Before all of them: the user's halt (j765) stops every caller."""
    caller = _session_caller(root, env, unreadable="Could not read Claude Code's session records, so go cannot say "
                                                   'whether this task may start: tell the user in one line, and stop.')
    halt = sessions_halt.current(caller.root)  # j765: the user's halt stops every caller first; nothing is written
    if halt is not None:
        print(sessions_halt.stop_line(halt))
        return STOP
    mine, previous = _mine(caller, load_session_files(caller.root))
    sender, number, elsewhere = '', None, False
    if entry is not None:
        number, line, sender, elsewhere = _entry_work(caller, mine, entry)
    else:
        line = _line('--task', task)
        named_job = _named_own_job(caller, mine, line)
        if named_job is not None:  # R54: the job's title, as --entry records it
            number, line = named_job['id'], named_job['title'] or line
            held = next((item for item in (mine.backlog if mine is not None else ()) if item.id == number), None)
            sender = held.from_id if held is not None else sender  # a handover: its sender may wait on it
            filed = next((item for item in _my_queued(caller, mine) if item.id == number), None)
            sender = filed.sender.session_id if filed is not None and filed.sender is not None else sender  # as filed
    try:
        facts, unchecked = _gpu_facts(env, now, caller, _claude_facts(root, env, now, caller, mine, number,
                                                                      state_of), line, needs)
    except gpu.GpuBusy as busy:  # review M1: a wait, never a broken command
        from sessions_busy import MACHINE_BUSY  # the command's own import, as run_gpu's
        print(busy)
        return MACHINE_BUSY
    decision = go_decision(facts, line, now)
    waiter = ''
    if sender and decision.kind in AFTER_SENDER:  # the one rule needing the directory: built only when it can answer
        directory = build_directory(root, env, now, state_of, caller=caller)
        if _waits_on(directory, sender, {caller.session_id} | ({mine.session_id} if mine is not None else set())):
            decision = go_decision(dataclasses.replace(facts, sender_waits=True), line, now)
            waiter = directory.display.get(directory.aliases.get(sender, sender), sender[:8])
    decision = _after_triage(decision, facts, line, now,
                             lambda: sessions_triage.caller_due(root, env, now, caller, state_of))
    code = _claude_answer(root, caller, mine, previous, now, line, facts, decision, waiter,
                          lambda: _repository(root, env, now, caller, mine),
                          lambda: _why_silent(root, caller, env, now, state_of, says_way=not facts.seat_name))
    if code != 0:
        _note_stop(caller, mine, now, decision.kind in WAITS_FOR_COORDINATOR, state_of)
    if unchecked is not None:
        print(unchecked)
    for offered in to_session(caller.root, caller.session_id, now):
        print(offered)
    once_saved(lambda: _close_landing_asks(caller.root, now))
    if code != 0 and decision.kind in WAITS_FOR_COORDINATOR:
        look_behind(caller.root, env, now, 'go')
    if code == 0:
        _go_job(caller, mine, now, line, number)
        if elsewhere:
            print(f'Its text: sessions.py backlog show j{number}')
        once_saved(lambda: print_decisions(caller.root, env, line))  # after the start is saved; never changes `code`
        _print_fanout(root)
    return code


def _entry_work(caller: Caller, mine: SessionFile | None, entry: int | str) -> tuple[int | None, str, str, bool]:
    """One of the caller's jobs, by its handle: its number, its line, who may wait on it (else ''), and whether the bare
    `backlog` leaves its text out. A Refusal for a job it does not have."""
    held, queued = list(mine.backlog) if mine is not None else [], _my_queued(caller, mine)
    found = _job_ref(entry, held, queued, _own_jobs(caller, mine))
    if isinstance(found, Queued):
        line = found.job or f'queued {found.handle}'
        sender = found.sender.session_id if found.sender is not None else ''  # the coordinator's: no one waits
    elif isinstance(found, OwnJob):
        line, sender = found.job or f'j{found.id}', ''  # its own job (stage 4): its title, no sender
    else:
        line, sender = found.job or f'job j{found.id}', found.from_id  # _job_ref matches by id: never id-less
    return found.id, line, sender, text_elsewhere(found, held, queued)


def _after_triage(decision: GoDecision, facts: GoFacts, line: str, now: datetime,
                  is_due: Callable[[], bool]) -> GoDecision:
    """`decision`, or triage first in its place. `is_due` builds a directory: asked only where it can answer."""
    if decision.kind not in AFTER_TRIAGE or not is_due():
        return decision
    return go_decision(dataclasses.replace(facts, triage_due=True), line, now)


def cleared_work(root: Path, env: Mapping[str, str], now: datetime, caller: Caller, mine: SessionFile | None,
                 state_of: Callable[[int, int | None], State]) -> tuple[GoFacts, dict[int | None, GoDecision]]:
    """What `go` would answer now under the caller's grant, by each open job the grant names, in its order; one that names
    none: by None, for a task with no job. Reads only: the start is `run_go`'s to write. Whether the GPU is free, `go`
    alone asks: its answer files the chat as waiting for it."""
    facts = _claude_facts(root, env, now, caller, mine, None, state_of)
    is_due = functools.cache(lambda: sessions_triage.caller_due(root, env, now, caller, state_of))
    named = _granted_jobs(facts.grant) if facts.grant is not None else []
    if not named:
        return facts, {None: _after_triage(go_decision(facts, '', now), facts, '', now, is_due)}
    answers: dict[int | None, GoDecision] = {}
    for number in named:
        if number not in facts.open_titles:
            continue
        try:
            line = _entry_work(caller, mine, f'j{number}')[1]  # a bare number is refused
        except Refusal:  # another chat's: `go` refuses it
            continue
        found = _claude_facts(root, env, now, caller, mine, number, state_of)
        answers[number] = _after_triage(go_decision(found, line, now), found, line, now, is_due)
    return facts, answers


def _close_landing_asks(root: Path, now: datetime) -> None:
    """Questions about landings that VS Code asks no more leave Needs you: `go` runs often, a landing may never come."""
    from sessions_land_press import close_over  # call time: it loads the landings' parts
    close_over(root, now)


def _print_fanout(root: Path) -> None:
    from sessions_fanout import GO_LINE  # here: a stop needs neither
    from sessions_level import is_extended
    if is_extended(state_dir(root)):
        print(GO_LINE)


# -- the decision both callers share (spec D3 [I5]): Claude go here, an Antigravity chat's in sessions_ag -------------

# go's rules, in the order they answer
GO_KINDS = ('dropped', 'held', 'gpu_held', 'paid_spend', 'no_coordinator', 'seat_dead', 'coordinator', 'started',
            'parked', 'paused', 'sender_waits', 'share_spent', 'other_job', 'triage_first', 'cleared',
            'coordinator_gone', 'day_not_open', 'used_up_current', 'used_up', 'no_grant')
AFTER_SENDER = GO_KINDS[GO_KINDS.index('sender_waits') + 1:]  # answers a waiting sender overrides
AFTER_TRIAGE = ('cleared',)  # j478 T, R14: the one answer a due triage replaces: work would start (a stop stands)


@dataclasses.dataclass(frozen=True)
class GoFacts:
    """What go decides on: the project database's facts, and three a Claude caller reads from records (an
    Antigravity caller leaves them at their defaults: it reads no records, D9)."""
    coordinator: CoordinatorRecord | None
    starts: tuple[Start, ...] = ()  # the row's own
    grant: Grant | None = None
    number: int | None = None  # the job go names; None: a --task line with no job
    project: int | None = None  # that job's project and how it closed (None: open, or none)
    closed_how: str | None = None
    holds: tuple[tuple[int | None, str, str], ...] = ()  # the open jobs it comes after: (id, owner's name, stage)
    share_spent: int | None = None  # past_share: the share used up, else None
    park: Park | None = None
    open_titles: Mapping[int, str] = dataclasses.field(default_factory=dict)  # the grant's named jobs still open
    current: tuple[int, str] | None = None  # the row's current open job: (id, title)
    is_coordinator: bool = False  # record facts
    sender_waits: bool = False
    coordinator_running: bool = True
    gpu_holder: str | None = None  # the stop text naming the other kind's holder (blocked_text); Claude go only
    gpu_kind: str | None = None  # the task's GPU need: engine or local
    gpu_stuck: str | None = None  # the stuck line a GPU stop writes; None: the caller's own engine step
    pi_job_started: bool | None = None  # Pi only: this job id is current or set aside on the caller's row
    paid_spend: str | None = None  # j402 D4: a Pi session's wind-down stop text; None: no stop (Claude, AG)
    triage_due: bool = False  # j478 T: the caller's own triage is due (Claude go only)
    seat: Literal['dead', 'outside', 'claude'] = 'claude'  # with_seat: 'dead': outside Claude, and its chat has left
    seat_name: str = ''  # the holder's, outside Claude
    seat_seen: str = ''  # and when that chat was last seen


@dataclasses.dataclass(frozen=True)
class GoDecision:
    kind: str  # one of GO_KINDS
    code: int  # 0 or STOP
    left: int = 0  # the grant's clearance left before this start
    named: tuple[int, ...] = ()  # the jobs the grant names
    following: int | None = None  # the next granted job after this one, for a Go with more left


def go_decision(facts: GoFacts, line: str, now: datetime) -> GoDecision:
    """go's rules in order, on facts alone; the first that applies answers. A project's order (dropped, held) comes
    before every pacing rule, no coordinator too (P1), then the GPU (j272 D5b: the coordinator and a task started
    earlier are checked too), then a Pi session's paid spend at wind-down (j402 D4: today's started task goes on, no
    coordinator needed); a task started today spends nothing; a park before the pause
    (j55), the pause before a waiting sender; a grant's clearance before the coordinator running, the day open and
    the grant used up (j168: naming the open current job started today). A due triage (j478 T) replaces only the
    clearance itself, after the share and the grant's other jobs (R14: never a stop, never a grant of its own).
    A seat outside Claude paces as a Claude one does; whether that chat runs cannot be seen, so it never answers
    coordinator_gone; one whose chat has left stops nobody."""
    number = facts.number
    if number is not None and facts.closed_how == 'dropped':
        return GoDecision('dropped', STOP)
    if number is not None and facts.holds:
        return GoDecision('held', STOP)
    if facts.gpu_holder is not None:
        return GoDecision('gpu_held', STOP)
    coordinator = facts.coordinator
    if facts.pi_job_started is None:
        matches = [start for start in facts.starts if start.task == line]
    else:
        matches = [start for start in facts.starts if facts.pi_job_started and start.pi_job == number]
    if facts.paid_spend is not None and not (coordinator is not None and coordinator.day is not None and any(
            start.day == coordinator.day.id for start in matches)):
        return GoDecision('paid_spend', STOP)  # j402 D4: wind-down stops new work; today's started task goes on
    if coordinator is None:
        return GoDecision('no_coordinator', 0)
    if facts.seat == 'dead':
        return GoDecision('seat_dead', 0)
    if facts.is_coordinator:
        return GoDecision('coordinator', 0)
    day = coordinator.day
    day_id = day.id if day is not None else ''
    if any(start.day == day_id and _resumable(start, facts) for start in matches):
        return GoDecision('started', 0)
    if facts.park is not None:
        return GoDecision('parked', STOP)
    if day is not None and day.paused_at(now):
        return GoDecision('paused', STOP)
    if facts.sender_waits:
        return GoDecision('sender_waits', 0)
    grant = facts.grant
    is_open = day is not None and day.open
    left = clearance(grant, facts.starts) if is_open else 0
    if left and grant is not None:
        named = tuple(_granted_jobs(grant))  # j199: a grant naming jobs clears those only; one naming none, any
        if facts.share_spent is not None:  # a grant made before the share ran out stops here too (j85 review)
            return GoDecision('share_spent', STOP, left, named)
        if number is not None and named and number not in named:
            return GoDecision('other_job', STOP, left, named)
        waiting = _not_started(facts, grant, named) if number is None else ()
        if waiting and left <= len(waiting):  # what is left is for the jobs it names
            return GoDecision('other_job', STOP, left, waiting)
        if facts.triage_due:  # j478 T, R14: replaces only a start; every stop above and below holds; nothing spent
            return GoDecision('triage_first', STOP)
        return GoDecision('cleared', 0, left, named, _following(facts, named, day_id) if left > 1 else None)
    if not facts.coordinator_running:
        return GoDecision('coordinator_gone', STOP)
    if not is_open:
        return GoDecision('day_not_open', STOP)
    if grant is not None:
        current = facts.current  # a job named, not a --task line: a --task run keeps its first job current
        if number is not None and current is not None:
            pi = facts.pi_job_started is not None
            different = current[0] != number if pi else current[1] != line
            if different and any(s.day == day_id and (s.pi_job == current[0] if pi else s.task == current[1])
                                 for s in facts.starts):
                return GoDecision('used_up_current', STOP)
        return GoDecision('used_up', STOP)
    return GoDecision('no_grant', STOP)


def _resumable(start: Start, facts: GoFacts) -> bool:
    """j292: a start made under a grant resumes free only while the session holds a grant (any: a re-grant mid-task
    keeps it) or is parked (j55, owner 2026-12-05: a park stops new work only). Taken back: the grant rules answer."""
    return start.by != 'grant' or facts.grant is not None or facts.park is not None


def _not_started(facts: GoFacts, grant: Grant, named: tuple[int, ...]) -> tuple[int, ...]:
    """The jobs a grant names that are open and not started under it: each still needs one of its starts."""
    started = {start.task for start in facts.starts if start.by == 'grant' and start.grant == grant.granted}
    return tuple(job for job in named if job in facts.open_titles and facts.open_titles[job] not in started)


def _following(facts: GoFacts, named: tuple[int, ...], day_id: str) -> int | None:
    """j55 D6: the job to go on with after job `number`, the first the grant names after it that is still open and not
    started today (a start under its title); None for a grant naming no job or a job it does not name."""
    if facts.number is None or facts.number not in named:
        return None
    pi = facts.pi_job_started is not None
    started = {s.pi_job if pi else s.task for s in facts.starts if s.day == day_id}
    for job in named[named.index(facts.number) + 1:]:
        if job in facts.open_titles and (job if pi else facts.open_titles[job]) not in started:
            return job
    return None


def retained_starts(prior: list[dict], start: dict, grant: str | None) -> list[dict]:
    """`start` after its day's earlier ones and, whatever their day, the charges under the row's standing `grant` (its
    stamp; None: it has none): a day roll carries a grant unchanged, and without them it would fill up again. With
    no day on file, the newest NO_DAY_STARTS_MAX."""
    def keep(item: dict) -> bool:
        return item.get('day') == start['day'] or (grant is not None and item.get('by') == 'grant'
                                                    and item.get('grant') == grant)
    kept = [item for item in prior if keep(item)] + [start]
    return kept if start['day'] else kept[-NO_DAY_STARTS_MAX:]


def pi_starts(conn: Connection, key: int, starts: tuple[Start, ...]) -> tuple[Start, ...]:
    """Resolve old titles once for this decision. Keep every grant charge, including ambiguous records."""
    with store.classified(conn.path):
        ids = core.pi_start_ids(conn, key, [(s.task, s.pi_job) for s in starts])
    return tuple(dataclasses.replace(s, pi_job=job) for s, job in zip(starts, ids))


def outside_started(conn: Connection, key: int, starts: tuple[Start, ...], number: int, title: str, pi: bool) -> bool:
    """Completion uses the same Pi identity as go. Antigravity accepts its title or handle as before."""
    if pi:
        return any(s.pi_job == number for s in pi_starts(conn, key, starts))
    tasks = {start.task.strip().casefold() for start in starts}
    return bool(title and title.casefold() in tasks) or f'j{number}' in tasks


def go_facts(conn: Connection | None, coordinator: CoordinatorRecord | None, starts: tuple[Start, ...],
             grant: Grant | None, number: int | None, key: int | None, share_spent: int | None, park: Park | None,
             owner_of: Callable[[str], str], is_coordinator: bool = False,
             coordinator_running: bool = True, pi: bool = False) -> GoFacts:
    """The database facts both callers read alike; `key`, the row's own (its current job); `owner_of` names a hold's
    owner by conversation id, called only for a job held and not dropped (Claude go builds its directory then)."""
    found = store.job(conn, number) if conn is not None and number is not None else None
    project = store.project(conn, found['project']) if conn is not None and found is not None \
        and found['project'] is not None else None
    edges = sessions_projects.held(store.after_edges(conn, for_display=True)).get(number, []) \
        if conn is not None and number is not None else []
    dropped = project is not None and project['closed_how'] == 'dropped'
    holds = tuple((None, '', '') if edge['after'] is None else
                  (edge['after'], owner_of(edge['after_owner_id']), edge['after_stage']) for edge in edges) \
        if edges and not dropped else ()
    named = _granted_jobs(grant) if grant is not None else []
    jobs = [store.job(conn, job) for job in named] if conn is not None else []
    current = store.current_job(conn, key) if conn is not None and key is not None else None
    pi_started = None
    if pi:
        if starts and conn is not None and key is not None:
            starts = pi_starts(conn, key, starts)
        pi_started = found is not None and found['owner'] == key and (
            bool(found['current']) or found['set_aside'] is not None)
    return GoFacts(coordinator, starts, grant, number, project['id'] if project is not None else None,
                   project['closed_how'] if project is not None else None, holds, share_spent, park,
                   {job['id']: job['title'] for job in jobs if job is not None and job['closed_at'] is None},
                   (current['id'], current['title']) if current is not None else None,
                   is_coordinator=is_coordinator, coordinator_running=coordinator_running, pi_job_started=pi_started)


def with_seat(facts: GoFacts, conn: Connection | None, project: Path, seated: Seated | None) -> GoFacts:
    """`facts` with the seat's holder outside Claude, and whether its chat is still there; as they are for any other."""
    if conn is None or seated is None or seated.seat.harness == CLAUDE:
        return facts
    shown = dataclasses.replace(seated.seat, member=seated.seat.chat or seated.seat.member)  # the id its messages have
    return dataclasses.replace(facts, seat='dead' if is_running(seated, conn, ()) is False else 'outside',
                               coordinator_running=True, seat_name=seat_name(project, shown, conn),
                               seat_seen=seen_text(last_seen(seated.seat, conn)))


def _claude_facts(root: Path, env: Mapping[str, str], now: datetime, caller: Caller, mine: SessionFile | None,
                  number: int | None, state_of: Callable[[int, int | None], State]) -> GoFacts:
    """Claude go's facts: the database's, its grant (a /clear's carried one too), and the coordinator's record."""
    seated = project_seat(caller.root)
    coordinator = seated.record if seated is not None else None
    grant = _caller_grant(coordinator, caller, mine) if coordinator is not None else None
    holder = holder_record_of(seated, caller.records, state_of)

    built: list[Directory] = []  # one directory for every hold's owner, built at the first

    def owner_of(conversation: str) -> str:
        if not built:
            built.append(build_directory(root, env, now, caller=caller))
        return _owner_name(root, built[0], conversation)

    with _reading(caller.root) as conn:
        key = _own_key(conn, caller, mine, make=False) if conn is not None and mine is not None else None
        facts = go_facts(conn, coordinator, tuple(mine.starts) if mine is not None else (), grant, number, key,
                         past_share(caller.root, now) if grant is not None else None,
                         park_of(coordinator, caller.session_id, mine, now) if coordinator is not None else None,
                         owner_of, is_coordinator=holder is not None and caller.own is not None
                         and holder.pid == caller.own.pid, coordinator_running=holder is not None)
        return with_seat(facts, conn, caller.root, seated)


def _gpu_facts(env: Mapping[str, str], now: datetime, caller: Caller, facts: GoFacts, line: str,
               needs: str | None) -> tuple[GoFacts, str | None]:
    """j272 D5b: the task's GPU need (`needs`, else its job's recorded one) and the other kind's holder. Untagged:
    facts unchanged, nothing written. A rule before the GPU's answering (dropped, held): no check, no waiter.
    Else this session's freed entries are taken off, then one check-and-set (gpu_wait) records the waiter when
    held. Reads server.json without its lock, never writes it (D2d). With a line: the record unreachable, not
    checked; the line says where and why (review M5). gpu.lock busy past its wait: GpuBusy."""
    job = f'j{facts.number}' if facts.number is not None else ''
    try:
        kind = needs or (gpu.need_of(env, caller.root, job) if job else None)
        if kind is None:
            return facts, None
        facts = dataclasses.replace(facts, gpu_kind=kind)
        if GO_KINDS.index(go_decision(facts, line, now).kind) < GO_KINDS.index('gpu_held'):
            return facts, None
        gpu.consume_freed(env, caller.root, caller.session_id, now)
        servers, probed = gpu._gathered(env) if kind == 'engine' else ([], [])  # local: only engine holds block
        blocker = gpu.gpu_wait(env, kind, now, servers, probed, gpu.job_open,
                               gpu.Waiter(gpu.root_key(caller.root), caller.session_id, job, kind))
    except gpu.GpuUnreachable as error:
        return facts, ' '.join(gpu.NOT_CHECKED.format(error=error).splitlines())
    if blocker is None:
        return facts, None
    own = gpu.own_hold(blocker, caller.root, caller.session_id)  # review M3: only its release frees it
    return dataclasses.replace(facts, gpu_holder=gpu.refused_text(blocker, caller.root, caller.session_id),
                               gpu_stuck=None if own else _stuck_text(blocker, line)), None


def _stuck_text(blocker: gpu.Holder, task: str) -> str:
    stuck = f'{GPU_STUCK}{gpu.held_line(blocker)}; task: {task}'
    return stuck if len(stuck) <= LINE_MAX else stuck[:LINE_MAX - 1] + '…'


def take_stuck(root: Path, env: Mapping[str, str], now: datetime, blocker: gpu.Holder, kind: str, job: str) -> None:
    """D2b (final review I1): `gpu take`'s exit 75 as the stuck line go's stop writes (GPU_STUCK: the next Go clears
    it), tied to its job. None from a terminal, a project not set up, a merged tab, or for the caller's own engine
    step (only its release frees it, as go)."""
    try:
        caller = _session_caller(root, env, need_records=False)
    except Refusal:
        return
    if gpu.own_hold(blocker, caller.root, caller.session_id):
        return
    mine, previous = _mine(caller, load_session_files(caller.root))
    try:
        _set_gpu_stuck(caller, mine, previous, now, _stuck_text(blocker, f'{kind} step' + (f' {job}' if job else '')),
                       int(job[1:]) if job else None)
    except WriteFailed as failed:  # the stop stands without its stuck line
        print(failed)


def _set_gpu_stuck(caller: Caller, mine: SessionFile | None, previous: Path | None, now: datetime, text: str,
                   number: int | None) -> None:
    """D2b (review I1): go's GPU stop as the caller's stuck line on `blocked`, tied to its own open job; written
    straight into its own file (run_status would print). The same line already there: no write (keeps its since)."""
    status = mine.status if mine is not None else None
    if status is not None and status.stuck == text and status.stuck_on == 'blocked':
        return
    payload = _payload(mine, caller.session_id)
    old = payload['status'] or {'doing': '', 'next': [], 'stuck': '', 'at': ''}
    tied = number is not None and any(job['id'] == number for job in _own_jobs(caller, mine))
    payload['status'] = {**_unstuck(old), 'stuck': text, 'stuckOn': 'blocked',
                         **({'stuckJob': number} if tied else {}), 'at': _stamp(now)}
    _write_own(caller, payload, previous, 'set the stuck line')


def _clear_gpu_stuck(caller: Caller, mine: SessionFile | None, previous: Path | None, now: datetime) -> None:
    """A Go that records no start (no coordinator, the coordinator) clears go's own GPU stuck line, only that one."""
    status = mine.status if mine is not None else None
    if status is None or status.stuck_on != 'blocked' or not status.stuck.startswith(GPU_STUCK):
        return
    payload = _payload(mine, caller.session_id)
    payload['status'] = {**_unstuck(payload['status']), 'at': _stamp(now)}
    _write_own(caller, payload, previous, 'clear the stuck line')


def _repository(root: Path, env: Mapping[str, str], now: datetime, caller: Caller,
                mine: SessionFile | None) -> str | None:
    """In a workspace, the Repository line: the caller's space's folders (its name or its role's in a space's
    sessions list), absolute; none named in no space or a space naming none. None per project or with no agreement
    readable."""
    try:
        text = (caller.root / AGREEMENT).read_text(encoding='utf-8')
    except OSError:
        return None
    if agreement_style(text) != WORKSPACE:
        return None
    spaces = parse_spaces(_spaces_part(text))
    roles_of = chat_roles(caller.root, {caller.session_id: mine} if mine is not None else {})
    where = space_of(spaces, _identity(root, env, caller, now)['name'], roles_of(caller.session_id))
    folders = next((space.folders for space in spaces.spaces if space.name == where), ())
    if folders:
        return REPOSITORY.format(', '.join((caller.root / folder).as_posix() for folder in folders))
    return NO_REPOSITORY.format('<space>' if where is None else printed_word(where, '<space>'))


NO_GRANT = ('Not cleared: this waits for the coordinator{sees}. If it told you to go, no grant is '
            'on record, and this decides: send it one line. Write your status line and stop.')
TAKEN_BACK = ('Not cleared: your grant was taken back at {}; this waits for the coordinator{}. '
              'Write your status line and stop.')
ON_BOARD = ', who sees it on the board'  # a Claude one
REPOSITORY = 'Repository: {}: cd there before git, testing.py, knowledge.py or backup.py; name it in agent briefs.'
NO_REPOSITORY = ('Repository: none named (sessions.py space change {} --folder ...): cd into the repository you '
                 'work in before git, testing.py, knowledge.py or backup.py.')
PLAIN = {'no_coordinator': 'Go (no coordinator here).', 'coordinator': 'Go (you are the coordinator).',
         'day_not_open': 'Not cleared: no day is open. Write your status line and stop.'}
SEAT_GO = {'seat_dead': 'Go (the chat that coordinated, {name}, is gone: nobody coordinates here). Tell the user in '
                        'one line: ' + WAY_OUT + '.'}
SEAT_ASK = '{name} coordinates: ' + ROLE_ADDRESS + ' --text "<one line>". {seen}.'
SEAT_STOP = (SEAT_ASK + ' No answer: tell the user in one line, '
             'in that chat, say: hand the seat to Claude. Where that chat is gone, ' + WAY_OUT + '.')
ASKS_COORDINATOR = ('other_job', 'day_not_open', 'used_up_current', 'used_up', 'no_grant')  # the stops it alone lifts
# The stops that leave the chat nothing to go on with until the coordinator acts: 'other_job' and 'used_up_current' name work
WAITS_FOR_COORDINATOR = ('coordinator_gone', 'day_not_open', 'used_up', 'no_grant')
NAMES_WAY_OUT = (*ASKS_COORDINATOR, 'coordinator_gone', 'seat_dead')  # where the text says why the coordinator cannot answer
TELL_USER = '{why} Tell the user so in one line.'
BACKUP_STOP = 'The coordinator is not running. Write your status line and stop.'


def plain_text(kind: str, facts: GoFacts) -> str | None:
    """An answer that is one fixed line in every tool; None for one that needs more."""
    if kind == 'no_grant':
        return NO_GRANT.format(sees=ON_BOARD if facts.seat != 'outside' else '')
    return SEAT_GO[kind].format(name=facts.seat_name) if kind in SEAT_GO else PLAIN.get(kind)


def seat_words(kind: str, facts: GoFacts, tells_user: bool = True) -> str | None:
    """Under an answer a coordinator outside Claude gave: what its word covers, or how it is reached; else None. `tells_user`:
    False while the user's backup is on its way."""
    if facts.seat != 'outside':
        return None
    if kind in ('cleared', 'paused') or (kind == 'parked' and facts.park is not None and facts.park.by == 'coordinator'):
        return PACES_ONLY.format(name=facts.seat_name)
    stop = SEAT_STOP if tells_user else SEAT_ASK
    return stop.format(name=facts.seat_name, seen=facts.seat_seen.capitalize()) if kind in ASKS_COORDINATOR else None


def _claude_answer(root: Path, caller: Caller, mine: SessionFile | None, previous: Path | None, now: datetime,
                   line: str, facts: GoFacts, decision: GoDecision, waiter: str,
                   repository: Callable[[], str | None] | None = None,
                   why_silent: Callable[[], Said | None] = lambda: None) -> int:
    """Claude go's words for a decision, and its writes: a resume clears the stuck line, a start is recorded (before
    the line is printed: a refused write says no Go). `repository`: the Repository line, asked for only after a
    start-allowing answer to anyone but the coordinator. `why_silent`: why the coordinator cannot
    answer, asked for only where the answer sends the chat to it."""
    kind, number, coordinator = decision.kind, facts.number, facts.coordinator
    day = coordinator.day if coordinator is not None else None
    day_id = day.id if day is not None else ''

    def boss() -> str:
        return _holder_name(root, coordinator, caller.records) if isinstance(coordinator, Coordinator) else facts.seat_name

    silence = why_silent() if kind in NAMES_WAY_OUT else None
    tells_user = silence is None or silence.tells_user
    released = _releases(coordinator).get(caller.session_id) if kind == 'no_grant' and coordinator else None
    if released is not None:  # j292: the take-back's stamp, while the coordinator's record keeps it
        print(TAKEN_BACK.format(_clock(_stamp(released)), ON_BOARD if facts.seat != 'outside' else ''))
    elif (said := plain_text(kind, facts)) is not None:
        print(said)
        if decision.code == 0:
            try:
                _clear_gpu_stuck(caller, mine, previous, now)
            except WriteFailed as failed:  # ledger T7-N1: the Go stands; the line stays until a later Go
                print(failed)
    elif kind == 'dropped':
        print(f'STOP: j{number} is in p{facts.project}, dropped. Ask the user: drop it (job j{number} drop) or unlink '
              f'it (job j{number} --project none).')
    elif kind == 'held':
        targets = ', '.join('unavailable job' if after is None else f'j{after} ({owner}, {stage})'
                            for after, owner, stage in facts.holds)
        print(f'STOP: j{number} comes after {targets}, still open. Start another task; to start it anyway, the user '
              f'says so and you run job j{number} current.')
    elif kind == 'gpu_held':
        print(facts.gpu_holder)
        try:
            if facts.gpu_stuck is not None:
                _set_gpu_stuck(caller, mine, previous, now, facts.gpu_stuck, number)
        except WriteFailed as failed:  # the stop stands without its stuck line; its sentence says so (T7-N3)
            print(failed)
    elif kind == 'paid_spend':
        print(facts.paid_spend)
    elif kind == 'started':
        if mine is not None and mine.status is not None and mine.status.stuck:  # resumed: no longer stuck (§2)
            payload = _payload(mine, caller.session_id)
            payload['status'] = {**_unstuck(payload['status']), 'at': _stamp(now)}
            _write_own(caller, payload, previous, 'clear the stuck line')
        print(f'Go (already started: {line}).')
    elif kind == 'parked' and facts.park is not None:  # j55: work the user asks for in its own window never runs go
        park = facts.park
        print(f'Not cleared: parked since {when_text(_stamp(park.since), now)} ({park.reason}), by {park.by}. Your own '
              "user's requests go ahead.")
    elif kind == 'paused' and day is not None:  # before the cycle rule: a wait across a pause is accepted
        print(f'{_pause_text(day, now)}: start nothing new; write your status line and stop.')
    elif kind == 'triage_first':  # j478 T: no start, no stuck line cleared: nothing written
        print(sessions_triage.TRIAGE_FIRST)
    elif kind == 'sender_waits':
        _record_start(caller, mine, previous, now, day_id, line, 'wait', facts.grant, facts.number)
        print(f'Go: {waiter} is waiting on this. {SKILLS_NUDGE}')
    elif kind == 'share_spent':
        print(SHARE_SPENT.format(share=facts.share_spent))
    elif kind == 'other_job':
        handles = ', '.join(f'j{job}' for job in decision.named)
        first = f'j{decision.named[0]}'
        if number is None:
            print(f'Not cleared: what is left of your grant is for {handles}, and this names none. A step of one: '
                  f'start the line with its number (go --task "{first}: ..."). Other work: send {boss()} one line and stop.')
        else:
            print(f'Not cleared: your grant is for {handles}, not j{number}: go --entry {first}, '
                  f'or send {boss()} one line (j{number} next?) and stop.')
    elif kind == 'cleared' and facts.grant is not None:
        _record_start(caller, mine, previous, now, day_id, line, 'grant', facts.grant, facts.number)
        print(f'Go: {cleared_text(decision, "go --entry j{}")} {SKILLS_NUDGE}')
    elif kind == 'coordinator_gone':
        print(f'The coordinator is not running: tell {_agreement_owner(caller.root)} in one line and stop.' if tells_user else BACKUP_STOP)
    elif kind == 'used_up_current' and facts.current is not None:
        started, title = facts.current
        print(f'Batch used up. j{started} ({title}), your current job, started today and is still open: to carry on '
              f'with it, go --entry j{started} (spends nothing), and job j{number} drop if j{number} is part of it. '
              f'Else send {boss()} one line (done, next, more?) and stop.')
    else:  # used_up
        print(f'Batch used up: send {boss()} one line (done, next, more?) and '
              'stop.')
    if silence is not None:  # the others' own text says to tell
        print(TELL_USER.format(why=silence.text) if kind in ASKS_COORDINATOR and tells_user else silence.text)
    if (said := seat_words(kind, facts, tells_user)) is not None:
        print(said)
    if decision.code == 0 and facts.gpu_kind == 'engine':
        print(GPU_ENGINE_GO)
    said = repository() if decision.code == 0 and kind != 'coordinator' and repository is not None else None
    if said is not None:  # j225: every answer that lets work start, in a workspace
        print(said)
    return decision.code


def _why_silent(root: Path, caller: Caller, env: Mapping[str, str], now: datetime,
                state_of: Callable[[int, int | None], State], says_way: bool) -> Said | None:
    """`says_way`: not under a seat outside Claude, whose own words here say WAY_OUT (SEAT_STOP, SEAT_GO)."""
    from sessions_seat_silent import said_silent  # call time: a start that is cleared needs none of it
    return said_silent(root, caller.root, caller.every_record, env, now, state_of, says_way, stopped=caller.session_id)


def _note_stop(caller: Caller, mine: SessionFile | None, now: datetime, is_for_coordinator: bool,
               state_of: Callable[[int, int | None], State]) -> None:
    """A stopped chat's stamp, for the user's question about a coordinator that cannot answer. Read first: most stops have
    nothing to write. The answer is said already, so nothing that fails here changes it."""
    from sessions_seat_silent import has_stamp, note_stop  # call time, as above
    try:
        if not is_for_coordinator:
            with _reading(caller.root) as conn:
                key = _own_key(conn, caller, mine, make=False) if conn is not None else None
                if conn is None or key is None or not has_stamp(conn, key):
                    return
        with _writing(caller.root) as conn:
            row = _own_key(conn, caller, mine)
            if row is not None:
                note_stop(conn, row, is_for_coordinator, caller.every_record, now, state_of)
    except Exception:  # noqa: BLE001 - as the docstring says
        return


def cleared_text(decision: GoDecision, next_line: str) -> str:
    """A Go's count: the last one, or how many more (and the next job: `next_line`, {} for its id)."""
    if decision.left <= 1:
        return 'this is the last one cleared.'
    more = f'{decision.left - 1} more cleared after this one'
    return more + (f' (next: {next_line.format(decision.following)}).' if decision.following is not None else '.')


def _go_job(caller: Caller, mine: SessionFile | None, now: datetime, line: str, number: int | None) -> None:
    """The current-job rules for a start that goes: the named job becomes current; a task with no current job
    resumes the set-aside job of that title, else starts a job at intake."""
    stamp = _stamp(now)
    folded: list[str] = []  # pickup (spec S): a job made current lists its folded jobs
    from sessions_seat_silent import note_stop  # call time: it sits above this part
    with _writing(caller.root) as conn:
        key = _own_key(conn, caller, mine)
        if key is not None:
            with contextlib.suppress(Exception):  # the stamp of its last stop; the start stands without it
                note_stop(conn, key, False, None, now)
        if number is not None:
            found = store.job(conn, number)
            if found is not None and found['closed_at'] is None and found['owner'] == key:
                store.make_current(conn, number, stamp)
                folded = sessions_fold.pickup(conn, number)
        elif store.current_job(conn, key) is not None:
            pass
        elif (aside := next((job for job in store.open_jobs(conn, key)
                             if job['set_aside'] and job['title'] == line), None)) is not None:
            store.make_current(conn, aside['id'], stamp)
            folded = sessions_fold.pickup(conn, aside['id'])
        else:
            store.new_job(conn, key, line, 'intake', stamp, 'command', current=True)
    for each in folded:
        print(each)


GRANTED_JOB = re.compile(r'\bj([1-9][0-9]{0,8})\b')


def _granted_jobs(grant: Grant) -> list[int]:
    """The jobs a grant's tasks line names by handle, in its order, once each."""
    return list(dict.fromkeys(int(found) for found in GRANTED_JOB.findall(grant.tasks)))
