"""go: may this session start this task now.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

import sessions_projects  # beside this script: projects' counting, date check and holds (spec 2026-10-16)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import _clock, _line, NO_DAY_STARTS_MAX, process_state, Queued, _stamp, State, STOP, _unstuck
from sessions_files import load_session_files, once_saved, _own_key, _payload, _reading, SessionFile, _writing
from sessions_agreement import _agreement_owner
from sessions_coordination import (
    clearance, Grant, holder_record, _my_queued, _named_own_job, _own_jobs, OwnJob, _pause_text, project_coordinator)
from sessions_directory import build_directory, Caller, _holder_name, _mine, _owner_name, _session_caller, _waits_on
from sessions_day import past_share
from sessions_decisions import print_decisions
from sessions_handover import _job_ref, _write_own
from sessions_mode import SHARE_SPENT
from sessions_board import _caller_grant
from sessions_park import park_of

# j438 (the user, 2026-10-21): every session at least thinks about the skills it has, for repeatable work. Told at each
# new start; the session alone decides which fit, none included (never the coordinator). A resumed task was told once.
SKILLS_NUDGE = 'Think which of your skills fit it, then start.'


def _record_start(caller: Caller, mine: SessionFile | None, previous: Path | None, now: datetime, day: str,
                  task: str, by: str, grant: str = '') -> None:
    """Write a start into the caller's own file, dropping other days' starts (with no day on file, all but the
    newest NO_DAY_STARTS_MAX). Its status line then says it is doing the task (its job leaves the next list as it
    becomes current: stage 4), and a stuck line clears (board truth §2)."""
    payload = _payload(mine, caller.session_id)
    start = {'day': day, 'task': task, 'at': _stamp(now), 'by': by, **({'grant': grant} if by == 'grant' else {})}
    payload['starts'] = [kept for kept in payload['starts'] if kept['day'] == day] + [start]
    if not day:
        payload['starts'] = payload['starts'][-NO_DAY_STARTS_MAX:]
    status = payload['status'] or {'doing': '', 'next': [], 'stuck': '', 'at': ''}
    payload['status'] = {**_unstuck(status), 'doing': task, 'at': _stamp(now)}
    _write_own(caller, payload, previous, 'record the start')


def run_go(root: Path, env: Mapping[str, str], now: datetime, task: str | None = None,
           entry: int | str | None = None, state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`go`: may this session start this task now? 0 and a line starting `Go` when it may; STOP and what to do
    instead when it may not. The first that applies answers: no coordinator; the coordinator itself; the task
    already started; a paused day; a running sender waiting on this session; clearance left; the coordinator not
    running; no day open; a grant used up; no grant. A start that goes is written into the session's own file; go
    run again for a task already started today spends nothing, whatever the status line says now (j150: a reload, a
    reworded line). A grant used up with the current job started today and open names it (j168). A start that goes
    keeps the session's jobs (spec stage 2, R23): a named job becomes current; a task with no current job resumes a
    set-aside job of that title, else starts one at intake."""
    caller = _session_caller(root, env, unreadable="Could not read Claude Code's session records, so go cannot say "
                                                   'whether this task may start: tell the user in one line, and stop.')
    mine, previous = _mine(caller, load_session_files(caller.root))
    sender, number = '', None
    if entry is not None:
        held = list(mine.backlog) if mine is not None else []
        found = _job_ref(entry, held, _my_queued(caller, mine), _own_jobs(caller, mine))
        number = found.id
        if isinstance(found, Queued):
            line = found.job or f'queued {found.handle}'
            sender = found.sender.session_id if found.sender is not None else ''  # the coordinator's: no one waits
        elif isinstance(found, OwnJob):
            line = found.job or f'j{found.id}'  # its own job (stage 4): its title, no sender
        else:
            line, sender = found.job or f'job j{found.id}', found.from_id  # _job_ref matches by id: never id-less
    else:
        line = _line('--task', task)
        named_job = _named_own_job(caller, mine, line)
        if named_job is not None:  # R54: the job's title, as --entry records it
            number, line = named_job['id'], named_job['title'] or line
            held = next((item for item in (mine.backlog if mine is not None else ()) if item.id == number), None)
            sender = held.from_id if held is not None else sender  # a handover: its sender may wait on it
            filed = next((item for item in _my_queued(caller, mine) if item.id == number), None)
            sender = filed.sender.session_id if filed is not None and filed.sender is not None else sender  # as filed
    stop = (_dropped_stop(caller, number) or _held_stop(root, env, now, caller, number)) if number is not None \
        else None
    if stop is not None:  # P1: the project's order, before every pacing rule, no coordinator too
        print(stop)
        return STOP
    code = _go_answer(root, env, now, caller, mine, previous, line, sender, state_of, number)
    if code == 0:
        _go_job(caller, mine, now, line, number)
        once_saved(lambda: print_decisions(caller.root, env, line))  # after the start is saved; never changes `code`
    return code


def _dropped_stop(caller: Caller, number: int) -> str | None:
    """go's STOP for a task of a dropped project (analysis and design spec): the user decides its fate; None
    otherwise (no database yet, a queued id with no job, no project, or a project open or done)."""
    with _reading(caller.root) as conn:
        found = store.job(conn, number) if conn is not None else None
        project = store.project(conn, found['project']) if conn is not None and found is not None \
            and found['project'] is not None else None
    if project is None or project['closed_how'] != 'dropped':
        return None
    return (f"STOP: j{number} is in p{project['id']}, dropped. Ask the user: drop it (job j{number} drop) or unlink "
            f'it (job j{number} --project none).')


def _held_stop(root: Path, env: Mapping[str, str], now: datetime, caller: Caller, number: int) -> str | None:
    """go's STOP for a held job (P1): which open jobs it comes after, whose, at what stage; None when not held."""
    with _reading(caller.root) as conn:
        holds = sessions_projects.held(store.after_edges(conn)).get(number, []) if conn is not None else []
    if not holds:
        return None
    directory = build_directory(root, env, now, caller=caller)
    targets = ', '.join(f"j{edge['after']} ({_owner_name(root, directory, edge['after_owner_id'])}, "
                        f"{edge['after_stage']})" for edge in holds)
    return (f'STOP: j{number} comes after {targets}, still open. Start another task; to start it anyway, the user '
            f'says so and you run job j{number} current.')


def _go_job(caller: Caller, mine: SessionFile | None, now: datetime, line: str, number: int | None) -> None:
    """The current-job rules for a start that goes: the named job becomes current; a task with no current job
    resumes the set-aside job of that title, else starts a job at intake."""
    stamp = _stamp(now)
    with _writing(caller.root) as conn:
        key = _own_key(conn, caller, mine)
        if number is not None:
            found = store.job(conn, number)
            if found is not None and found['closed_at'] is None and found['owner'] == key:
                store.make_current(conn, number, stamp)
            return
        if store.current_job(conn, key) is not None:
            return
        aside = next((job for job in store.open_jobs(conn, key) if job['set_aside'] and job['title'] == line), None)
        if aside is not None:
            store.make_current(conn, aside['id'], stamp)
        else:
            store.new_job(conn, key, line, 'intake', stamp, 'command', current=True)


def _go_answer(root: Path, env: Mapping[str, str], now: datetime, caller: Caller, mine: SessionFile | None,
               previous: Path | None, line: str, sender: str,
               state_of: Callable[[int, int | None], State], number: int | None = None) -> int:
    """go's answer for a task already named (run_go's rules, in order); `number`, its job's id when it has one."""
    coordinator = project_coordinator(caller.root)
    if coordinator is None:
        print('Go (no coordinator here).')
        return 0
    holder = holder_record(coordinator, caller.records, state_of)
    if holder is not None and caller.own is not None and holder.pid == caller.own.pid:
        print('Go (you are the coordinator).')
        return 0
    day = coordinator.day
    day_id = day.id if day is not None else ''
    if mine is not None and any(start.task == line and start.day == day_id for start in mine.starts):
        if mine.status is not None and mine.status.stuck:  # resumed: no longer stuck (board truth §2)
            payload = _payload(mine, caller.session_id)
            payload['status'] = {**_unstuck(payload['status']), 'at': _stamp(now)}
            _write_own(caller, payload, previous, 'clear the stuck line')
        print(f'Go (already started: {line}).')
        return 0
    park = park_of(coordinator, caller.session_id, mine, now)
    if park is not None:  # j55: before the pause and wait rules; work the user asks for in its own window never runs go
        print(f'Not cleared: parked since {_clock(_stamp(park.since))} ({park.reason}), by {park.by}. Your own '
              "user's requests go ahead.")
        return STOP
    if day is not None and day.paused_at(now):  # before the cycle rule: a wait across a pause is accepted
        print(f'{_pause_text(day)}: start nothing new; write your status line and stop.')
        return STOP
    if sender:
        directory = build_directory(root, env, now, state_of, caller=caller)
        if _waits_on(directory, sender, {caller.session_id} | ({mine.session_id} if mine is not None else set())):
            _record_start(caller, mine, previous, now, day_id, line, 'wait')
            name = directory.display.get(directory.aliases.get(sender, sender), sender[:8])
            print(f'Go: {name} is waiting on this. {SKILLS_NUDGE}')
            return 0
    is_open = day is not None and day.open
    grant = _caller_grant(coordinator, caller, mine)
    left = clearance(grant, mine.starts if mine is not None else ()) if is_open else 0
    if left and grant is not None:
        spent_share = past_share(caller.root, now)  # a grant made before the share ran out stops here too (j85 review)
        if spent_share is not None:
            print(SHARE_SPENT.format(share=spent_share))
            return STOP
        named = _granted_jobs(grant)  # j199: a grant naming jobs clears those only; one naming none, any
        if number is not None and named and number not in named:
            handles = ', '.join(f'j{job}' for job in named)
            print(f'Not cleared: your grant is for {handles}, not j{number}: go --entry {handles.split(", ")[0]}, '
                  f'or send {_holder_name(root, coordinator, caller.records)} one line (j{number} next?) and stop.')
            return STOP
        _record_start(caller, mine, previous, now, day_id, line, 'grant', grant.granted)
        following = _next_granted(caller, mine, named, number, day_id) if left > 1 else None
        if left <= 1:
            cleared = 'this is the last one cleared.'
        else:
            cleared = f'{left - 1} more cleared after this one' + (
                f' (next: go --entry j{following}).' if following is not None else '.')
        print(f'Go: {cleared} {SKILLS_NUDGE}')
        return 0
    if holder is None:
        print(f'The coordinator is not running: tell {_agreement_owner(caller.root)} in one line and stop.')
        return STOP
    if not is_open:
        print('Not cleared: no day is open. Write your status line and stop.')
        return STOP
    if grant is not None:
        name = _holder_name(root, coordinator, caller.records)
        # A job named, not a --task line: a --task run keeps its first job current, so naming that would mislead.
        started = _started_current(caller, mine, day_id, line) if number is not None else None
        if started is not None:
            print(f'Batch used up. j{started[0]} ({started[1]}), your current job, started today and is still open: '
                  f'to carry on with it, go --entry j{started[0]} (spends nothing), and job j{number} drop if '
                  f'j{number} is part of it. Else send {name} one line (done, next, more?) and stop.')
            return STOP
        print(f'Batch used up: send {name} one line (done, next, more?) and stop.')
        return STOP
    print('Not cleared: this waits for the coordinator, who sees it on the board. If it told you to go, no grant is on '
          'record, and this decides: send it one line. Write your status line and stop.')
    return STOP


GRANTED_JOB = re.compile(r'\bj([1-9][0-9]{0,8})\b')


def _granted_jobs(grant: Grant) -> list[int]:
    """The jobs a grant's tasks line names by handle, in its order, once each."""
    return list(dict.fromkeys(int(found) for found in GRANTED_JOB.findall(grant.tasks)))


def _next_granted(caller: Caller, mine: SessionFile | None, named: list[int], number: int | None,
                  day_id: str) -> int | None:
    """j55 D6: the job to go on with after job `number`, the first the grant names after it that is still open and not
    started today (a start under its title); None for a grant naming no job or a job it does not name."""
    if number is None or number not in named:
        return None
    started = {start.task for start in (mine.starts if mine is not None else ()) if start.day == day_id}
    with _reading(caller.root) as conn:
        for job in named[named.index(number) + 1:]:
            found = store.job(conn, job) if conn is not None else None
            if found is not None and found['closed_at'] is None and found['title'] not in started:
                return job
    return None


def _started_current(caller: Caller, mine: SessionFile | None, day_id: str, line: str) -> tuple[int, str] | None:
    """The caller's current job, open, started today and not the task go names, as (id, title); else None. Its rest,
    listed as a next task, became a job of its own (j168)."""
    if mine is None:
        return None
    with _reading(caller.root) as conn:
        key = _own_key(conn, caller, mine, make=False) if conn is not None else None
        found = store.current_job(conn, key) if conn is not None and key is not None else None
    if found is None or found['closed_at'] is not None or found['title'] == line:
        return None
    started = any(start.task == found['title'] and start.day == day_id for start in mine.starts)
    return (found['id'], found['title']) if started else None
