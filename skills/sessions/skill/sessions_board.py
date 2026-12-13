"""The board (text and JSON), here and state.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import dataclasses
import json
import math
import os
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sessions_gh_closed  # beside this script: asks for closed GitHub issues clear (j189)
import sessions_notes  # beside this script: unread notes per session, refused messages (j478)
import sessions_owner  # beside this script: close-ask on a closed session (j478 F5)
from sessions_when import when_text  # beside this script: a park or pause stamp's date when not today (j478 F4)
import sessions_projects  # beside this script: projects' counting, date check and holds (spec 2026-10-16)
import sessions_relayed  # beside this script: the coordinator's relayed answers, kept until seen (j377 G10)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import (
    ACTIVE_MINUTES, _age, ASK_NOW_SLACK, ASKS_NUDGE, ASKS_WALK, BOARD_CLOSED_MAX, BOARD_LINE_MAX, BOARD_NEXT_MAX, CHEAP_CONTEXT, CLEARED_STUCK_HOURS, _clock,
    CLOSE_FILE, CLOSE_IDLE_MINUTES, FILES_DIR, OPENED_FILE, REOPEN_WAIT_MINUTES, USER_QUIET_MINUTES,
    _cut, FRESH_START_SECONDS, HANDOVER_STUCK_HOURS, HERE_PART_MAX, NOT_RUNNING_DAYS, NOT_SET_UP, notebook_line, STUCK_NEEDS_YOU_TIMES, WAIT_STUCK_HOURS,
    _parse_moment, _parse_stamp, _plural, _text, grant_job_ids, LINE_MAX,
    process_state, Queued, Record, RecordsUnavailable, Refusal, ROADMAP_DATA_FILE, ROADMAP_FOLDER, SESSION_ID,
    SID_SHAPE, STALE_GAP_MINUTES,
    STALE_MINUTES, _stamp, State, _stuck_kind, WARM_MINUTES)
from sessions_files import (agents_running as _agents_running, answered_stuck, Ask, ask_repeats_stuck, asks_on_user, DIALOG_MARK, group_asks, stuck_on_user, load_session_files, _own_key, project_agents, project_gates,
                            project_limits, project_usage, _reading, SessionFile, Status, write_atomic)
from sessions_agreement import _agreement_owner, project_spaces, space_of
from sessions_coordination import (
    _budget, _budget_data, clearance, Coordinator, Grant, grant_for, holder_record, holder_running, plan_items,
    plan_line, _spent_text, project_coordinator, _queued_of, _today_start, _tomorrow)
from sessions_background import is_working
from sessions_directory import (
    build_directory, Caller, _columns, _coordinator_instructions, Directory, Dormant, find_caller,
    former_names, _holder_name, _mine, outside_stand_ins, _owner_name, Row, _session_caller)
from sessions_resolve import resolve_session
from sessions_merge_proof import BOARD_ORPHANS, board_orphans
from sessions_merge_suggest import brief_line as merge_brief_line
from sessions_ready import candidates_line  # j387 R13: the coordinator's brief
from sessions_project_commands import (
    _link_facts, _link_tags, _namer, _project_data, PROJECT_HISTORY_BOARD, _project_order, _project_text_line,
    _project_view)
from sessions_external import _one_line, BOARD_MORE, board_line, BOARD_SHOWN, frame_external
from sessions_work import _job_line, _job_progress, _job_sender, _job_title, _job_waiting, sender_line
from sessions_stale import _reached_finish, stale_jobs
from sessions_jobs import fact_tags
from sessions_progress import PlanProgress
from sessions_setup import read_settings
from sessions_mode import ATTENDED, read_day_start, read_mode
from sessions_claude_md import mode_label
from sessions_accounts import accounts_path, board_entries, load as load_accounts
from sessions_state import env_value, state_dir
from sessions_fable import board_guard, board_marks
from sessions_pace import places_now
from sessions_park import Park, park_of
from sessions_spend import spend_advice
from sessions_raised import raised_data, start_refresh_when_due
from sessions_remote import _name as _asker_name, read_remote
import sessions_tokens  # the token view's summary (j743): read from its store, never a scan
from sessions_nesting import nested_lines, read_openings, unstarted_data  # j404: opened sessions under their parent
from sessions_pi_board import PiSnapshot, pi_snapshot
from sessions_outside_rows import AG_HEADING, ag_cells, ag_item
from sessions_board_outside import pi_block, pi_items, pi_tip_lines
from sessions_day import (outside_places, _clearance_of, past_share, _place, _place_name, _releases, _spoken,
                          _started_today, weighted_used, _working)
from sessions_reopen import _dashboard_json, reopen_failed, reopen_pending, reopen_reasons
from sessions_advance import _hand_releases, not_offered, place_holders, plan_not_running, _room
from sessions_seen import read_seen
from sessions_workload import (NO_WORK, _ids_of, open_me, open_me_text, ready_text, reopen_failed_text, session_work,
                               top_data, triage_due, triage_stamp, triage_text, Work)


def _board_state(row: Row, now: datetime, unseen: bool = False) -> str:
    """A running session's state as the board shows it, with how long it has stood when it is not busy and has
    stood ACTIVE_MINUTES or more: a cleared session idle that long stopped without a Done or Stuck line. Then its
    cache (warm and cold, spec 2026-10-17; j290): cold, or until when a wake stays warm (not busy: a turn keeps it
    warm; a time past and not cold = a small context, cheap to wake), and its context size."""
    until = _warm_deadline(row)
    cache = ', cold' if row.warmth.cold else (f', warm to {_clock(_stamp(until))}' if until is not None and until > now
                                               else '')
    size = f', {round(row.warmth.context / 1000)}k context' if row.warmth.context is not None else ''
    return _board_standing(row, now, unseen) + cache + size


def _doing_with_handle(doing: str, job: int) -> str:
    """A doing line led by its current job's handle; once only (j435: "j435 j435 ..." when the line had it)."""
    return doing if re.match(rf'j{job}(?!\d)', doing, re.IGNORECASE) else f'j{job} {doing}'


def _warm_deadline(row: Row) -> datetime | None:
    """When a wake of this session starts to cost a cache re-write (j290): its warm_until, past or not; None while its
    turn runs (that keeps it warm), when not known, or when its context is under CHEAP_CONTEXT (cheap whenever)."""
    busy = row.record is not None and row.record.status == 'busy'
    cheap = row.warmth.context is not None and row.warmth.context < CHEAP_CONTEXT
    return None if busy or cheap else row.warmth.warm_until


def _unchecked(row: Row) -> bool:
    """Its process could not be checked (State.UNVERIFIED): the board shows it unknown, never busy or idle."""
    return row.status.endswith(', unverified')


def _board_standing(row: Row, now: datetime, unseen: bool = False) -> str:
    if _unchecked(row):  # T2: its process could not be checked; its record's state is a guess, its time too
        if row.record is not None and row.record.status == 'waiting':  # a prompt it may hold: still the user's
            return f'unknown (may be waiting: {row.record.waiting_for})' if row.record.waiting_for \
                else 'unknown (may be waiting)'
        return 'unknown'
    changed = row.record.status_updated_at if row.record is not None else None
    if row.record is None or row.record.status == 'busy' or changed is None:
        return row.status
    mark = ', not seen' if unseen else ''  # finished_unseen (j209 U4); `idle for` stays: coordinator.md's cue
    if now - changed < timedelta(minutes=ACTIVE_MINUTES):
        return row.status + mark
    return f'{row.status} for {_age(_stamp(changed), now)}{mark}'


def _board_details(file: SessionFile | None, queued: list[Queued] | None = None) -> list[str]:
    """A session's commands waiting for the user, its open requests (their job lines, never their text), the work
    queued for it, and its wait, as the board shows them. Stuck work: its own section, never marked here too."""
    lines = [f'  answered: {item.run or item.why}' if item.answer else f'  run: {item.run}' if item.run
             else f'  asks you ({DIALOG_MARK}): {item.why}' if item.dialog
             else f'  asks you: {item.why}' for item in (file.asks if file is not None else ())]  # j142
    if file is not None and file.backlog:
        lines.append(f'  open: {len(file.backlog)} ' + '; '.join(
            f'from {entry.from_name}: {entry.job} ({_clock(entry.received)})' for entry in file.backlog))
    if file is not None and file.waiting is not None:
        lines.append(f'  waits on {file.waiting.on_name}: {file.waiting.job}')
    if queued:
        lines.append(f'  queued: {len(queued)} (first: {_queued_text(queued[0])})')
    return lines


def _queued_text(item: Queued) -> str:
    """A queued job's line on the text board, with who filed it when a session did (D3)."""
    if item.external is not None:  # j58 R21: outside work says so; its title is one cleaned line
        return f'{item.job}, from outside {item.external}, unverified'
    return item.job + (f', from {item.sender.name}' if item.sender is not None else '')


def _queued_data(item: Queued, directory: Directory) -> dict:
    """A queued job as board --json carries it; `sender` (the filing session: its id now, its name now) only when a
    session filed it, so the coordinator's own items read as before."""
    data: dict = {'id': item.id, 'job': item.job, 'queued': item.queued}
    if item.sender is not None:
        current = directory.aliases.get(item.sender.session_id, item.sender.session_id)
        data['sender'] = {'id': current, 'name': directory.display.get(current) or item.sender.name}
    if item.external is not None:  # j58 R21, R25: its outside name marks it; its body never rides the board
        data['from'] = item.external
    return data


def _day_line(coordinator: Coordinator, directory: Directory, holder: Record | None,
              files: Mapping[str, SessionFile], now: datetime, project: Path,
              env: Mapping[str, str] | None = None) -> str:
    """The board's line on the coordinator's day: its mode and how its numbers stand."""
    day = coordinator.day
    if day is None:
        return 'Day: none open.'
    if not day.open:
        return f'Day: closed at {_clock(day.closed)}.'
    holders = [_place_name(coordinator, row, directory, now) for row in _working(coordinator, directory, holder, now)]
    total = 'tasks unlimited' if day.total is None else f'{_started_today(day, files.values())} of {day.total} started'
    paused = (f', paused until {when_text(day.paused_until, now)} ({day.pause_reason})' if day.paused_at(now) else '')
    ledger = _budget(coordinator.data.get('budget'))
    spent = _spent_text(ledger, now, weighted_used(ledger, load_accounts(accounts_path(env)), now))
    places, why = places_now(day, coordinator, project, now, env)
    held = (f'{len(holders)} of {places} places held' + (f' ({", ".join(holders)})' if holders else '')
            + (f', {why}' if why else ''))
    return (f'Day: open since {_clock(day.id)}, {"auto" if day.auto else "normal"} day, {held}, '
            f'{total}{paused}' + (f'; {spent}' if spent else '') + '.')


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


def _stuck_line(status: Status, owner: str, directory: Directory, asks: Sequence[Ask] = ()) -> str:
    """`asks`: the session's own; an answered one's question shows answered, never needs the user (j142)."""
    if answered_stuck(status, asks):
        return f'  stuck, answered: {status.stuck}'
    kind = _stuck_kind(status)
    label = {'user': f'needs {owner}', 'blocked': 'blocked'}.get(kind) or \
        f'waiting on {_stuck_on_name(directory, status.stuck_on)}'
    return f'  stuck, {label}: {status.stuck}'


def _ask_has_stuck(status: Status, asks: Sequence[Ask]) -> bool:
    """An answered stuck line whose words are an answered ask's: the board's `answered:` line says it once (j145)."""
    return answered_stuck(status, asks) and ask_repeats_stuck(status, asks)


def _repeats_wait(status: Status, file: SessionFile | None) -> bool:
    """A stuck line `wait` wrote: the board's `waits on` line already says it."""
    wait = file.waiting if file is not None else None
    return wait is not None and status.stuck_on == wait.on_id and status.stuck == wait.job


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
    needs_you: bool  # STUCK_NEEDS_YOU_TIMES its age: a Needs you item for the user
    answered: bool = False  # a wait whose hand-back is in the waiter's backlog: it owes `wait --done`, never a Needs you

    def data(self) -> dict:
        return {'kind': self.kind, 'session': self.session_id, 'name': self.name, 'jobs': list(self.jobs),
                'what': self.what, 'since': _stamp(self.since), 'hours': self.hours, 'needsYou': self.needs_you,
                'answered': self.answered}


def _stuck_job_view(row) -> dict:
    """A job row's fields the stuck sweep reads, keyed as board --json's jobs are."""
    return {'stageAt': row['stage_at'] or row['created_at'], 'current': bool(row['current']),
            'closedAt': row['closed_at'], 'origin': row['origin']}


def _sees_outside(caller: Caller, holder: Record | None) -> bool:
    """Who the board shows uncleared outside work to (j58 T5): the coordinator, who clears it, and the user (no
    session in the env: a terminal, the dashboard). An ordinary session sees none: not its work until cleared."""
    return not caller.session_id or (holder is not None and caller.own is not None and holder.pid == caller.own.pid)


def _outside_waiting(root: Path, project: Path, directory: Directory) -> tuple[list[dict], int]:
    """Uncleared open outside jobs, oldest first: the first BOARD_SHOWN as board --json's `outside` (title cleaned,
    unescaped), and how many more."""
    with _reading(project) as conn:
        rows = store.uncleared_externals(conn) if conn is not None else []
    shown = [{'id': row['id'], 'name': _one_line(row['origin_name'] or '') or 'unnamed',
              'session': _one_line(_owner_name(root, directory, row['owner_id']) or row['session_name'] or '')
              or 'a session', 'title': store.title_of(row['title'] or '')} for row in rows[:BOARD_SHOWN]]
    return shown, max(0, len(rows) - BOARD_SHOWN)


def _outside_lines(shown: Sequence[dict], more: int) -> list[str]:
    """The text board's clearing lines: BOARD_LINE each, fitted to BOARD_LINE_MAX; then BOARD_MORE."""
    return [board_line(item['id'], item['name'], item['session'], item['title'], BOARD_LINE_MAX) for item in shown] \
        + ([BOARD_MORE.format(n=more)] if more else [])


def _board_job_rows(project: Path, now: datetime, directory: Directory) -> tuple[list, list[str]]:
    """The text board's jobs and Pi commit lines share the same read."""
    with _reading(project) as conn:
        if conn is None:
            return [], []
        today = _stamp(_today_start(now))
        rows, _ = store.board_jobs(conn, today, BOARD_CLOSED_MAX)
        return rows, pi_tip_lines(conn, directory.pi_sessions, rows, today, _stamp(_tomorrow(now)))


def _stuck_work(coordinator: Coordinator | None, directory: Directory, files: Mapping[str, SessionFile],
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
                             age >= timedelta(hours=hours * STUCK_NEEDS_YOU_TIMES)))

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
                out[-1] = dataclasses.replace(out[-1], needs_you=False, answered=True)
            continue
        if park_of(coordinator, on, directory.files.get(on) or files.get(on), now) is None:  # a parked one: not asked
            flag('wait', session_id, name, [], f'{wait.on_name}: {wait.job}', since, [], WAIT_STUCK_HOURS)
    return out


def _stuck_mark(item: StuckWork) -> str:
    """A stuck item's age mark."""
    if item.answered:
        return 'answered: run wait --done'
    return f'{"unanswered" if item.kind == "wait" else "unpicked"} {item.hours}h'


def _stuck_lines(stuck: Sequence[StuckWork], owner: str) -> list[str]:
    """The coordinator's Stuck work section: each item, those past twice their age marked for the user; the mark
    before the free text, which the line's cut may take (titles run past BOARD_LINE_MAX)."""
    if not stuck:
        return []
    mine = sum(item.needs_you for item in stuck)
    lines = ['', f'Stuck work: {len(stuck)}' + (f', {mine} for {owner}' if mine else '') + ':']
    for item in stuck:
        what = {'cleared': f'cleared {item.what}', 'wait': f'waits on {item.what}'}.get(item.kind) or \
            f'handover j{item.jobs[0]} ({item.what})'
        lines.append(f'  {item.name} [{_stuck_mark(item)}' + (f'; for {owner}' if item.needs_you else '')
                     + f'] {what}')
    return lines


def format_board(root: Path, caller: Caller, directory: Directory, files: Mapping[str, SessionFile],
                 now: datetime, state_of: Callable[[int, int | None], State] = process_state,
                 brief: bool = False, env: Mapping[str, str] | None = None,
                 relayed: list[sessions_relayed.RelayedAnswer] | None = None) -> str:
    """One compact page about the caller's project for its coordinator: each session's state, status line, open
    requests (their job lines, never their text) and wait. The coordinator's own row is the header, with its own
    stuck line, requests and wait under it. Every line is cut at BOARD_LINE_MAX characters but the header's
    first lines, which may carry a long path. `brief` (j55 D4): the same rows and gone lines; the stuck work and
    the projects at risk as one count line each (none when 0), merge candidates the same for the coordinator
    (j235); no empty-tab line, no Jobs block."""
    coordinator = project_coordinator(caller.root)
    holder = holder_record(coordinator, caller.records, state_of) if coordinator is not None else None
    if coordinator is None:
        who = 'no coordinator'
    else:
        running = holder_running(coordinator, caller.records, state_of)
        who = (f'coordinator {_holder_name(root, coordinator, caller.records)} '
               f'({"running" if running else "not running"})')
    lines = [f'{caller.root.name or caller.root}: {who}. {now.astimezone().strftime("%Y-%m-%d %H:%M")}.']
    from sessions_trust_check import board_store_lines
    lines.extend(board_store_lines(os.environ if env is None else env, project=caller.root))
    mode = mode_label(caller.root)
    if mode != ATTENDED:  # attended: the header as before (j68 D2)
        day = coordinator.day if coordinator is not None else None
        lines.append(f'mode: {mode} · day: {"auto" if day is not None and day.open and day.auto else "normal"}')
    is_coordinator = holder is not None and caller.own is not None and holder.pid == caller.own.pid
    if is_coordinator:
        lines.append(f'You are the coordinator: your instructions are {_coordinator_instructions()}')
        lines += [line for line in [notebook_line(caller.root)] if line]
    if coordinator is not None:
        lines.append(_day_line(coordinator, directory, holder, files, now, caller.root, env)
                     + (' Remote: on.' if read_remote(caller.root).on else ''))
    head = len(lines)  # these are read whole (a cut path is useless); every line after them is cut
    plan = plan_line(coordinator.data) if coordinator is not None else None
    if plan:  # the day's plan (j549 D5), cut to fit as the lines below
        lines.append(plan)
    owner = _agreement_owner(caller.root)
    job_rows, pi_commits = _board_job_rows(caller.root, now, directory)
    stuck = _stuck_work(coordinator, directory, files, {row['id']: _stuck_job_view(row) for row in job_rows}, now)
    if holder is not None:
        own = directory.files.get(holder.session_id)
        if own is not None and own.status is not None and own.status.stuck and not _repeats_wait(own.status, own) \
                and not _ask_has_stuck(own.status, own.asks):
            lines.append(_stuck_line(own.status, owner, directory, own.asks))
        lines += _board_details(own)
    lines.append('')
    lines += _questions_lines(_ask_summary(directory, _shown_asks(directory), now), now)  # j171 D4: above its rows
    if _sees_outside(caller, holder):  # j58 T5: outside work waiting for the coordinator's clear or drop
        lines += _outside_lines(*_outside_waiting(root, caller.root, directory))
    rows = [row for row in directory.running
            if (holder is None or row.session_id != holder.session_id) and not row.empty]
    empty = sum(1 for row in directory.running if row.empty)
    works = session_work(caller.root, directory, coordinator, now, files)
    failed = reopen_failed(caller.root, now)
    refused = reopen_reasons(root, caller.root, now)  # j427; j445: a lapsed claim with none says so
    unread = sessions_notes.unread_counts(caller.root, directory, files)  # j478: never work, never ready
    gone = [(entry, block) for entry in directory.dormant
            if (block := sessions_notes.closed_block(entry.name or entry.short_id, _board_gone_lines(
                entry, coordinator, files, works.get(entry.session_id, NO_WORK), entry.session_id in failed,
                refused.get(entry.session_id)), unread.get(entry.session_id, 0)))]
    openings = read_openings(caller.root, now, directory.aliases)  # j404: a child's lines directly under its parent's
    folded = _old_gone_line(directory)  # one line however many: the coordinator reads this board each wake
    spaces = project_spaces(caller.root)
    agents = directory.saved_agents
    pi = directory.pi  # j240: the Pi runs, read once for this board
    facts = close_facts_of(caller.root)
    closing = {row.session_id for row in rows if close_by_coordinator(
        row, directory.files.get(row.session_id), can_close(row, coordinator, directory, files,
                                                            works.get(row.session_id, NO_WORK).keeps_open, now, agents,
                                                            pi),
        facts, now)}  # j169 R3: the `auto close` mark
    unoffered = not_offered(coordinator, directory, holder.pid if holder is not None else None, caller.root,
                            now, works) if coordinator is not None else {}  # j191
    unseen = [row for row in rows if finished_unseen(row, directory.files.get(row.session_id), facts.seen, now)]  # j209
    shown = {row.session_id: _board_row_lines(row, coordinator, directory.files.get(row.session_id), now, owner,
                                              directory, works.get(row.session_id, NO_WORK), row.session_id in closing,
                                              unoffered.get(row.session_id), row in unseen)
             + sessions_notes.board_lines(unread.get(row.session_id, 0)) for row in rows}
    if not spaces.spaces:
        lines += nested_lines(openings, [(row.session_id, shown[row.session_id]) for row in rows]
                              + [(entry.session_id, block) for entry, block in gone], openings.unstarted)
    else:  # each space in the agreement's order, then the sessions in none (spec §3)
        for label in [space.name for space in spaces.spaces] + [None]:
            members = [row for row in rows if space_of(spaces, row.name) == label]
            closed = [(entry.session_id, block) for entry, block in gone if space_of(spaces, entry.name) == label]
            unstarted = [row for row in openings.unstarted if space_of(spaces, row.name) == label]
            if not members and not closed and not unstarted:
                continue
            unknown = sum(1 for row in members if _unchecked(row))  # T2: neither busy nor idle
            busy = sum(1 for row in members if is_working(row) and not _unchecked(row))
            waiting = sum(1 for row in members if _asks_of(directory.files.get(row.session_id))
                          or row.status.startswith('waiting')  # unknown too: its record may hold a prompt
                          or _stuck_on_user(directory.files.get(row.session_id)))
            counts = ([f'{busy} busy'] if busy else []) + ([f'{unknown} unknown'] if unknown else []) + (
                [f'{waiting} wait{"s" if waiting == 1 else ""} on the user'] if waiting else [])
            lines.append(f'[{label or "No space"}] {len(members)} running'
                         + (': ' + ', '.join(counts) if counts else ''))
            lines += nested_lines(openings, [(row.session_id, shown[row.session_id]) for row in members] + closed,
                                  unstarted)
    if directory.antigravity:  # spec D2: the third class, under the sessions
        held = outside_places(coordinator, directory, now)
        lines.append(AG_HEADING.format(count=len(directory.antigravity)))
        lines += _columns([ag_cells(row, held.get(row.session_id)) for row in directory.antigravity])
    if directory.pi_sessions:  # Pi spec D1: under the Antigravity rows
        lines += pi_block(directory.pi_sessions, outside_places(coordinator, directory, now))
        lines += pi_commits
    if unseen:  # j209 U4: one line under the sessions
        lines.append(f'{len(unseen)} finished, not seen: ' + ', '.join(row.name or row.short_id for row in unseen))
    if folded:
        lines.append(folded)
    if empty and not brief:  # nothing typed since opened or /clear: no row, one line (board truth §6)
        lines.append(f'{empty} empty Claude tab{"s" if empty > 1 else ""} (nothing typed since opened or cleared): '
                     f'use or close {"them" if empty > 1 else "it"}.')
    if coordinator is not None:  # j78: a place held idle while another waits for one; the release that frees it
        by_id = {row.session_id: row for row in [*directory.running, *outside_stand_ins(directory)]}  # B3a-M4, Pi D7
        for session_id, idle in place_holders(coordinator, directory, holder, caller, now, env, files,
                                                  works).items():
            name = by_id[session_id].name or by_id[session_id].short_id
            lines.append(f'{name} cleared and idle {idle} min, holding a place: grant {name} --count 0 frees it')
    for row in rows:  # j161: no work, idle long enough: its tab can go (one click in the views, Part 3)
        record = row.record
        if record is not None and record.status_updated_at is not None and can_close(
                row, coordinator, directory, files, works.get(row.session_id, NO_WORK).keeps_open, now, agents, pi):
            idle = int((now - record.status_updated_at).total_seconds() // 60)
            lines.append(f'can close: {row.name or row.short_id} (nothing queued, idle {idle} min)')
    lines += _triage_lines(coordinator, directory, rows, works, now)
    lines += pi.board_lines(caller.session_id, now, caller.root)  # j240: the pi line, the caller's unreviewed runs
    stale = len(stale_jobs(caller.root, directory, files, now, commits=False))  # j161 4c: brief too
    if stale:
        lines.append(f'{_plural(stale, "job")} look{"s" if stale == 1 else ""} finished: jobs --stale')
    orphans = board_orphans(caller.root, directory)  # j219 M10: only when a merge left one
    lines += [BOARD_ORPHANS.format(count=orphans)] if orphans else []
    if relayed is None:  # j377 G10: brief too, for the user to spot a stray; run_board passes the rows it stamps
        relayed = sessions_relayed.relayed_of(caller.root, now, _names_of(directory))
    newest = sessions_relayed.newest(relayed)  # own name: `shown` above holds another type
    more = [f'  +{len(relayed) - len(newest)} more (board --json)'] if len(newest) < len(relayed) else []
    lines += ['Relayed answers:', *(f'  {sessions_relayed.relay_line(item, BOARD_LINE_MAX - 2)}'
                                    for item in newest), *more] if relayed else []
    if _sees_outside(caller, holder):  # j478: refused unlabelled messages, the coordinator's (and the user's)
        lines += sessions_notes.refused_lines(sessions_notes.refused_rows(root, caller.root, directory, now))
    if brief:
        at_risk = _projects_at_risk(caller.root, now)
        lines += ([f'Stuck work: {len(stuck)} (board)'] if stuck else []) + (
            [f'Projects at risk: {at_risk} (board)'] if at_risk else [])
        if is_coordinator:  # j235: the coordinator's alone (review M3); none without candidates
            lines += [line for line in [merge_brief_line(caller.root, now), candidates_line(caller.root)] if line]
        return '\n'.join(lines[:head] + [_cut(line) for line in lines[head:]])
    lines += _stuck_lines(stuck, owner)
    lines += _board_jobs_lines(root, caller.root, directory, files, now, job_rows)
    return '\n'.join(lines[:head] + [_cut(line) for line in lines[head:]])


def _triage_lines(coordinator: Coordinator | None, directory: Directory, rows: list[Row], works: Mapping[str, Work],
                  now: datetime) -> list[str]:
    """j478 T: `triage: NAME due (last DATE|never)` for each running session whose triage is due, for the
    coordinator's eyes only (it wakes no one). The running coordinator is not in `rows`; closed sessions: no line."""
    names = [(row.session_id, row.name or row.short_id) for row in rows if row.merged_into is None]
    return [triage_text(name, stamp[0] if (stamp := triage_stamp(coordinator.data, _ids_of(directory, session_id)))
                        is not None else None)
            for session_id, name in names if coordinator is not None and session_id in works
            and triage_due(coordinator, _ids_of(directory, session_id), works[session_id], now)]


def _closed_triage(coordinator: Coordinator | None, directory: Directory, entry: Dormant, work: Work,
                   now: datetime) -> bool:
    """The `triage` flag of a closed entry in the board JSON: false (j478 T: a closed session is never due)."""
    return False


def _projects_at_risk(project: Path, now: datetime) -> int:
    """How many open projects are at risk or late (coordinator.md: tell the user), for the brief board."""
    with _reading(project) as conn:
        if conn is None:
            return 0
        rows = [row for row in store.projects(conn, False, _stamp(_today_start(now))) if row['closed_at'] is None]
        counts = sessions_projects.progress(store.project_counts(conn)) if rows else {}
    return sum(1 for row in rows if _project_view(row, counts, _today_start(now).date())[2].state in ('at risk', 'late'))


def _stuck_on_user(file: SessionFile | None) -> bool:
    """Its stuck line waits on the user: an answered ask's question waits on its session (j142)."""
    return file is not None and stuck_on_user(file.status, file.asks)


def _asks_of(file: SessionFile | None) -> list[Ask]:
    """The asks that wait on the user (an answered one waits on its session: j142)."""
    return asks_on_user(file.asks) if file is not None else []


def _file_status(file: SessionFile | None) -> Status | None:
    return file.status if file is not None else None


def _with_handles(status: Status, file: SessionFile | None) -> list[str]:
    """A session's next tasks as the board shows them: each with its job's handle (stage 4)."""
    ids = file.next_jobs if file is not None else ()
    return [f'j{number} {line}' for number, line in zip(ids, status.next)] if ids else list(status.next)


def _board_row_lines(row: Row, coordinator: Coordinator | None, file: SessionFile | None, now: datetime,
                     owner: str, directory: Directory, work: Work, closing: bool = False,
                     unoffered: str | None = None, unseen: bool = False) -> list[str]:
    """A running session on the board: its state, ready count (`N ready[, passed over Nh]`: the coordinator's order,
    final review I1 I2; `, not offered: <why>`: advance's reason it would not offer that work, j191), `auto close`
    (`closing`: j169 D9) and status line, next tasks, park, clearance, stuck line and details."""
    lines = []
    status = file.status if file is not None else None
    name = (row.name or row.short_id) + former_names(directory, row.session_id)  # j219: `(was A, B)`
    state = _board_state(row, now, unseen)
    ready = f'; {ready_text(work)}' if work.ready else ''  # in the parentheses: a long doing is cut, never this
    if work.ready and unoffered is not None and unoffered not in ('busy', 'cleared', 'parked') \
            and not unoffered.startswith('waiting'):  # the row shows these already
        ready += f', not offered: {unoffered}'
    ready += f'; {work.to_triage} to triage' if work.to_triage else ''  # j478 B
    ready += '; auto close' if closing else ''
    if status is None:
        lines.append(f'{name} ({state}; no status{ready})')
    else:
        stale = ', may be out of date' if _stale(row, status, now) else ''
        doing = status.doing or 'nothing'
        if status.doing and file is not None and file.current_job is not None:
            doing = _doing_with_handle(status.doing, file.current_job)  # R48: a granted handle stays in sight
        lines.append(f'{name} ({state}; status {_age(status.at, now)} old{stale}{ready}): {doing}')
        if status.next:
            lines.append('  next: ' + '; '.join(_with_handles(status, file)[:BOARD_NEXT_MAX]))
    park = park_of(coordinator, row.session_id, file, now)
    if park is not None:
        until = f', until {when_text(_stamp(park.until), now)}' if park.until is not None else ''
        lines.append(f'  parked: {park.reason} (by {park.by} since {when_text(_stamp(park.since), now)}{until})')
    grant, left = _clearance_of(coordinator, row, file) if coordinator is not None else (None, 0)
    if grant is not None:
        lines.append(f'  cleared: {left} of {grant.count} left ({grant.tasks})')
    if status is not None and status.stuck and not _repeats_wait(status, file) \
            and not _ask_has_stuck(status, file.asks if file is not None else ()):
        lines.append(_stuck_line(status, owner, directory, file.asks if file is not None else ()))
    return lines + _board_details(file, _queued_of(coordinator, row.session_id, file))


def _closed_on_board(directory: Directory) -> list[Dormant]:
    """The closed sessions the board may show: the listing's recent ones, and older ones whose transcript is gone."""
    return directory.dormant + [entry for entry in directory.old if entry.transcript_gone]


def _old_gone_line(directory: Directory) -> str | None:
    """The closed sessions quiet over NOT_RUNNING_DAYS whose transcript is gone, in one line (cut by the board)."""
    names = [entry.name or entry.short_id for entry in directory.old if entry.transcript_gone]
    return f'transcript gone, closed over {NOT_RUNNING_DAYS} days: ' + ', '.join(names) if names else None


def _board_gone_lines(entry: Dormant, coordinator: Coordinator | None, files: Mapping[str, SessionFile],
                      work: Work, did_not_start: bool = False, why: str | None = None) -> list[str]:
    """A closed session on the board (j161 spec Part 1): its transcript gone -> its line as before (GitHub #43:
    `recover-prompt` brings it back); ready work -> `open me`; work, none ready -> a quiet `closed, N held`; no work
    -> no line. Unanswered asks under it as `asks you` (they wait on the user: never open me). `why`: the
    extension's reason a reopen did not start (j427): its did-not-start line from the first refusal."""
    file = files.get(entry.session_id)
    if file is None:
        return []
    if entry.transcript_gone:
        if work.to_triage or work.folded:
            # No per-title fold map here. open_jobs includes tags, excludes folds and answered asks.
            counts = [f'{work.to_triage} to triage'] if work.to_triage else []
            if work.folded:
                counts.append(f'{work.folded} folded')
            lines = [f'not running: {entry.name or entry.short_id}', '  transcript gone: recover-prompt',
                     '  ' + ', '.join(counts)]
            if work.open_jobs > work.to_triage:
                lines.append('  ' + _plural(work.open_jobs - work.to_triage, 'other job'))
            if file.status is not None:
                lines.append(f'  status: {file.status.doing or "nothing"}')
            return lines
        queued = _queued_of(coordinator, entry.session_id, file)
        parts = (['transcript gone: recover-prompt']
                 + ([f'{len(file.backlog)} open: ' + '; '.join(item.job for item in file.backlog)]
                    if file.backlog else [])
                 + ([f'{len(queued)} queued: ' + '; '.join(map(_queued_text, queued))] if queued else [])
                 + ([f'status: {file.status.doing or "nothing"}'] if file.status is not None else []))
        return [f'not running: {entry.name or entry.short_id} ({"; ".join(parts)})']
    name = entry.name or entry.short_id
    asks = [f'  asks you: {item.why}' for item in asks_on_user(file.asks)]
    shown = f'{name} (coordinator)' if entry.coordinator else name
    if open_me(work, entry.transcript_gone):
        return [reopen_failed_text(name, why) if did_not_start or why
                else open_me_text(name, work, entry.coordinator)] + asks
    if work.work or work.to_triage:  # j478 B: tagged jobs alone: `closed, N to triage`, never open me
        parts = [('parked' if work.parked else f'{work.work} held')] if work.work else []
        parts += [f'{work.to_triage} to triage'] if work.to_triage else []
        return [f'{shown}: closed, ' + ', '.join(parts)] + asks
    return [f'{shown}: closed'] + asks if asks else []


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


def can_close(row: Row, coordinator: Coordinator | None, directory: Directory, files: Mapping[str, SessionFile],
              work: int, now: datetime, agents: Mapping[str, tuple[int, str]], pi: PiSnapshot | None = None) -> bool:
    """A running session whose tab can close (j161 spec Part 1, ruling R5): not the coordinator, no work, no grant,
    idle CLOSE_IDLE_MINUTES+ (as place_holders reads idle: so not busy), no agent running (`agents`: project_agents;
    an idle main loop with agents at work is working, final review I3), no other running session waits on it, not
    parked, no unanswered ask. Unverified and empty rows: never."""
    record = row.record
    if (record is None or row.empty or row.coordinator or row.merged_into is not None
            or row.status.endswith(', unverified') or work):
        return False  # a merged source's tab: its row says to close it; never a retired name in can close (R9)
    if _agents_running(record, agents.get(row.session_id)) or (pi or pi_snapshot()).live(row.session_id):  # Pi run = agent
        return False
    if record.status != 'idle' or row.background or record.status_updated_at is None or (
            now - record.status_updated_at < timedelta(minutes=CLOSE_IDLE_MINUTES)):
        return False  # j291: idle on its own background run is working
    file = directory.files.get(row.session_id) or files.get(row.session_id)
    return ((coordinator is None or grant_for(coordinator, row.session_id, record) is None)
            and row.session_id not in directory.waits.values()
            and park_of(coordinator, row.session_id, file, now) is None
            and not asks_on_user(file.asks if file is not None else ()))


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


BOARD_STAGES = tuple(reversed(store.STAGES[1:-1]))  # the Jobs block's order: furthest first, gates to spec


def _board_jobs_lines(root: Path, project: Path, directory: Directory, files: Mapping[str, SessionFile],
                      now: datetime, rows: Sequence) -> list[str]:
    """The text board's Jobs block (stage 3): open jobs past intake, furthest stage first, one line each; intake and
    done today as counts. The coordinator reads this board each wake: 40 intake lines would cost every read."""
    today = _stamp(_today_start(now))
    tomorrow = _stamp(_tomorrow(now))
    with _reading(project) as conn:
        if conn is None:
            return []
        facts = _link_facts(conn)
        seen = store.job_facts(conn, [row['id'] for row in rows if not row['closed_at']])
        projects = [row for row in store.projects(conn, False, today) if row['closed_at'] is None]
        counts = sessions_projects.progress(store.project_counts(conn)) if projects else {}
    lines = []
    if projects:  # the coordinator's day line names a project at risk or late from these
        lines += ['', 'Projects:']
        for row in sorted(projects, key=_project_order):
            whole, _, check = _project_view(row, counts, _today_start(now).date())
            lead = _owner_name(root, directory, row['lead_id']) if row['lead_id'] else None
            lines.append('  ' + _project_text_line(row, whole, check, lead))
    open_rows = [row for row in rows if not row['closed_at']]
    done = sum(1 for row in rows if row['closed_at'] and row['closed_how'] == 'done'
               and today <= row['closed_at'] < tomorrow)
    if not open_rows and not done:
        return lines
    names: dict[str, str] = {}

    def name(row) -> str:
        owner = row['owner_id']
        if owner not in names:
            names[owner] = _owner_name(root, directory, owner)
        return names[owner]

    rank = {stage: place for place, stage in enumerate(BOARD_STAGES)}
    past = sorted((row for row in open_rows if row['stage'] != 'intake'),
                  key=lambda row: (rank.get(row['stage'], len(BOARD_STAGES)), -row['current'],
                                   row['stage_at'] or '', row['id']))
    intake = Counter(name(row) for row in open_rows if row['stage'] == 'intake')
    lines += ['', f'Jobs: {len(past)} past intake, {sum(intake.values())} at intake, {done} done today.']
    lines += ['  ' + _job_line(row, now, files, name(row), links=_link_tags(row, *facts),
                               lead=fact_tags(seen.get(row['id'], {}))) for row in past]
    if intake:
        lines.append(f'  intake: {sum(intake.values())} ('
                     + ', '.join(f'{who} {count}' for who, count in sorted(intake.items(), key=lambda item:
                                                                            (-item[1], item[0]))) + ')')
    return lines


def _minutes_since(moment: datetime | None, now: datetime) -> int | None:
    return None if moment is None else max(0, int((now - moment).total_seconds() // 60))


def _publishable_job(row) -> bool:
    """Only complete writer states may supply job content. A clearance never grants work."""
    when, by = row['cleared_at'], row['cleared_by']
    if row['origin'] != 'external':
        return row['origin'] in ('handover', 'queued', 'request', 'log', 'next') and when is None and by is None
    stamp = _parse_stamp(when) if by == 'coordinator' and isinstance(when, str) and len(when) == 20 else None
    return stamp is not None and _stamp(stamp) == when


class _BoardTitles:
    """One source for repeated titles across separate reads. Only pre-database files have no jobs table."""

    def __init__(self, jobs: list[dict] | None, coordinator: Coordinator | None):
        self.legacy = jobs is None
        self.legacy_queue = self.legacy and coordinator is not None and coordinator.legacy_queue
        self.rows = {job['id']: job for job in jobs or [] if job['closedAt'] is None}

    def requests(self, file: SessionFile | None) -> list[dict]:
        out = []
        for entry in (file.backlog if file is not None else ()):
            if not self.legacy or entry.id is not None:
                job = self.rows.get(entry.id) if entry.id is not None else None
                if not job or job['origin'] != 'handover' or _text(job['title']) != entry.job:
                    continue
            out.append({'from': entry.from_name, 'job': entry.job, 'received': entry.received})
        return out

    def queue(self, items: list[Queued], directory: Directory) -> list[dict]:
        out = []
        for item in items:
            if not self.legacy_queue or item.external is not None:
                job = self.rows.get(item.id)
                if not job or job['origin'] != ('external' if item.external is not None else 'queued') or (
                        _text(job['title'])[:LINE_MAX] != item.job):
                    continue
            out.append(_queued_data(item, directory))
        return out

    def upcoming(self, file: SessionFile | None) -> dict:
        if file is None or file.status is None:
            return {'next': [], 'nextJobs': []}
        if self.legacy and not file.next_jobs:
            return {'next': list(file.status.next), 'nextJobs': []}
        pairs = [(n, line) for n, line in zip(file.next_jobs, file.status.next)
                 if n in self.rows and _text(self.rows[n]['title'] or f'j{n}')[:LINE_MAX] == line]
        return {'next': [line for _, line in pairs], 'nextJobs': [n for n, _ in pairs]}

    def top(self, work: Work) -> dict:
        if work.top is not None:
            job = self.rows.get(work.top)
            if not job or job['title'] != work.title:
                return {}
        return top_data(work)


def _shown_asks(directory: Directory) -> list[list[tuple[SessionFile, Ask]]]:
    """j171 D3, D4: the asks on the board that wait on the user, as the user's items: running sessions only, answered
    ones left out (the page's openAsksOf), grouped once by the one rule (`group_asks`)."""
    found = [(file, ask) for row in directory.running if not row.empty
             for file in [directory.files.get(row.session_id)] if file is not None for ask in asks_on_user(file.asks)]
    return group_asks(found)


def _shown_of(group: list[tuple[SessionFile, Ask]]) -> tuple[SessionFile, Ask]:
    """j171 D3: a group's shown ask = its oldest neither `later` nor at-PC, else its oldest. Guards: decide.ts toasts
    and wakes only non-sameAs asks, so a blocking member must be the shown one to reach the phone."""
    return group[0]  # group_asks puts it first


def _same_as(directory: Directory, groups: list[list[tuple[SessionFile, Ask]]]) -> dict[tuple[str, int], str]:
    """j171 D3: each member but its group's shown ask (`_shown_of`) -> `NAME aN` of the shown ask."""
    out = {}
    for group in groups:
        shown_file, shown_ask = _shown_of(group)
        for file, ask in group:
            if ask is not shown_ask:
                out[(file.session_id, ask.id)] = f'{_asker_name(directory, shown_file)} a{shown_ask.id}'
    return out


def _ask_summary(directory: Directory, groups: list[list[tuple[SessionFile, Ask]]], now: datetime) -> dict:
    """j171 D4 `askSummary`: the user's items open (a group once, later ones in), those asked on `now`'s local day
    (by the group's shown ask), the oldest item, and the text board's nudge line (j385: the page copies it)."""
    firsts = [_shown_of(group) for group in groups]
    today = now.astimezone().date()
    moments = [_parse_moment(ask.at) for _, ask in firsts]
    oldest = min(firsts, key=lambda item: (item[1].at, item[1].id), default=None)
    return {'open': len(firsts), 'newToday': sum(1 for moment in moments
                                                 if moment is not None and moment.astimezone().date() == today),
            'oldest': None if oldest is None else {'name': _asker_name(directory, oldest[0]), 'id': oldest[1].id,
                                                   'at': oldest[1].at},
            'nudge': _ask_nudge(len(firsts))}


def _ask_nudge(open_count: int) -> str | None:
    """j385: no cap on asks, so from ASKS_NUDGE open a review nudge; past ASKS_WALK, a walk-through offer."""
    if open_count > ASKS_WALK:
        return (f'Past {ASKS_WALK}: the coordinator offers the user a chat walk-through (all at once, or the '
                f'{ASKS_NUDGE} oldest first).')
    if open_count >= ASKS_NUDGE:
        return 'Review them: ask --done the answered ones.'
    return None


def _questions_lines(summary: dict, now: datetime) -> list[str]:
    """j171 D4: the text board's line on the user's open questions; none when there are none. j385: its nudge on a
    line of its own (board lines cut at BOARD_LINE_MAX)."""
    oldest = summary['oldest']
    if not summary['open'] or oldest is None:
        return []
    line = (f"Questions: {summary['open']} open ({summary['newToday']} new today); "
            f"oldest {oldest['name']} a{oldest['id']}, {_age(oldest['at'], now)}.")
    return [line, summary['nudge']] if summary['nudge'] else [line]


def _asks_data(file: SessionFile | None, record: Record | None, now: datetime,
               same_as: Mapping[tuple[str, int], str] | None = None) -> list[dict]:
    """A session's asks (j441): a command or, `run` empty, a question; `now` for a turn's question its session has
    taken no turn since: the prompt is waiting on the user's reply now (j444), not only something still owed.
    j171: `later` only when set; `sameAs` (`same_as`, from `_same_as`) only on another running session's duplicate."""
    changed = record.status_updated_at if record is not None and record.status != 'busy' else None
    out = []
    for item in file.asks if file is not None else ():
        at = _parse_moment(item.at)
        waiting = item.turn and changed is not None and at is not None and at >= changed - ASK_NOW_SLACK
        out.append({'id': item.id, 'run': item.run, 'why': item.why, 'at': item.at, 'job': item.job, 'blocks': item.blocks,
                    'turn': item.turn, 'dialog': item.dialog, 'now': waiting, 'detail': item.detail, 'atPc': item.at_pc,
                    'answered': bool(item.answer)})
        if item.later:
            out[-1]['later'] = True
        same = (same_as or {}).get((file.session_id, item.id)) if file is not None else None
        if same is not None:
            out[-1]['sameAs'] = same
    return out


def _wait_data(file: SessionFile | None, directory: Directory) -> dict | None:
    """What a session waits on: `id`, the waited-on session's id now (a /clear followed), and `cold`, whether it runs
    cold (the coordinator never counts: a message to it always goes) -- the coordinator decides on a cold one's waiter."""
    wait = file.waiting if file is not None else None
    if wait is None:
        return None
    current = directory.aliases.get(wait.on_id, wait.on_id)
    row = next((row for row in directory.running if row.session_id == current), None)
    return {'name': wait.on_name, 'job': wait.job, 'since': wait.since, 'id': current,
            'cold': row is not None and row.warmth.cold and not row.coordinator}


def _board_jobs(root: Path, project: Path, directory: Directory, files: Mapping[str, SessionFile],
                now: datetime) -> tuple[list[dict] | None, list[dict]]:
    """board --json's jobs (stage 3): open, closed today, the newest BOARD_CLOSED_MAX closed; and its projects: open,
    closed today, closed with an open task still linked (P5). The owner's name, `closedToday` (local date), a
    project's numbers and state, and whether a job is held are decided here: the page only displays. A job closed
    outside today carries no text (R42). Read after load_session_files: `waiting` may lag `sessions` by one beat
    (plan review P9)."""
    today = _stamp(_today_start(now))
    tomorrow = _stamp(_tomorrow(now))
    with _reading(project) as conn:
        if conn is None:
            return None, []  # legacy session files have their own lists and no database job keys
        rows, histories = store.board_jobs(conn, today, BOARD_CLOSED_MAX)
        rows = [row for row in rows if _publishable_job(row)]
        seen = store.job_facts(conn, [row['id'] for row in rows])
        projects_by_id = {row['id']: row for row in store.projects(conn, True, '')}
        edges = store.after_edges(conn, for_display=True)
        shown = store.projects(conn, False, today)
        counts = sessions_projects.progress(store.project_counts(conn)) if shown else {}
        project_history = {row['id']: store.project_history(conn, row['id'], PROJECT_HISTORY_BOARD) for row in shown}
    named = _namer(root, directory)
    held = sessions_projects.held(edges)
    after: dict[int, list[dict]] = {}
    for edge in edges:
        if edge['after'] is None:
            continue
        after.setdefault(edge['job'], []).append({'handle': f"j{edge['after']}", 'open': edge['after_closed_at'] is None,
                                                  'owner': named(edge['after_owner_id'])[1]})
    progress = PlanProgress(project)
    out = []
    for row in rows:
        owner, owner_name = named(row['owner_id'])
        joined = projects_by_id.get(row['project']) if row['project'] is not None else None
        closed_today = bool(row['closed_at']) and today <= row['closed_at'] < tomorrow
        text = '' if row['closed_at'] and not closed_today else sender_line(row['title']) or row['text'] or ''
        if row['origin'] == 'external':  # j58: outside text pre-framed for the dashboard, the pane and here --json
            text = frame_external(row['origin_name'] or '', text) if text else ''
        out.append({
            'id': row['id'], 'handle': f"j{row['id']}",
            'title': _job_title(row) if row['origin'] == 'external' else row['title'] or '',
            'text': text,
            'owner': {'id': owner, 'name': owner_name}, 'stage': row['stage'],
            'stageAt': row['stage_at'] or row['created_at'], 'createdAt': row['created_at'],
            'plan': None if not row['plan_file'] else {'file': row['plan_file'], 'task': row['plan_task'],
                                                      'done': progress.done(row['plan_file'], row['plan_done'],
                                                                            row['plan_total'], bool(row['closed_at'])),
                                                      'total': row['plan_total']},
            'origin': row['origin'],
            'clearedAt': row['cleared_at'],  # j58: when the coordinator cleared outside work; null for any other job
            'from': _job_sender(row),
            'current': bool(row['current']), 'setAside': row['set_aside'], 'closedAt': row['closed_at'],
            'closedHow': row['closed_how'], 'closedToday': closed_today,
            'waiting': None if row['closed_at'] else _job_waiting(row, files),
            'project': None if row['project'] is None else {
                'handle': f"p{row['project']}", 'name': joined['name'] if joined is not None else '',
                'phase': row['phase'], 'closedHow': joined['closed_how'] if joined is not None else None},
            'after': after.get(row['id'], []), 'held': row['id'] in held,
            'facts': seen.get(row['id'], {}),  # job facts (OpenRig pick 3): only what calls showed; {}: none yet
            # j161 4c (review I1): when it reached review or gates and stayed; the mod reads this, no TS copy of the rule
            'finishedAt': None if row['closed_at'] or (reached := _reached_finish(histories.get(row['id'], []),
                                                                                row['stage'])) is None
            else _stamp(reached),
            'history': [{'stage': item['stage'], 'at': item['at'], 'by': item['by'], 'note': item['note'] or ''}
                        for item in histories.get(row['id'], [])]})
    day = _today_start(now).date()
    return out, [_project_data(row, counts, day, named, project_history[row['id']])
                 for row in sorted(shown, key=_project_order)]


def _graph_facts(row: Row | None, now: datetime, agents: Mapping[str, tuple[int, str]] | None = None,
                 pi: PiSnapshot | None = None) -> dict:
    """What a bar in the board's graph is drawn from: a session's, and the coordinator's (j381); a closed one's none.
    `agents`: each session's saved count (`project_agents`); one saved before its process started counts none (a
    reload restarts the session and its mod, and its agents died with the old process)."""
    record = row.record if row is not None else None
    busy = row is not None and is_working(row)  # j291: its background run too; warmth reads the record alone
    deadline = _warm_deadline(row) if row is not None else None
    return {'isBusy': busy, 'cold': row.warmth.cold if row is not None else False,
            'warmUntil': _stamp(deadline) if deadline is not None else None,
            'context': row.warmth.context if row is not None else None,
            'idleMinutes': None if busy or record is None else _minutes_since(record.status_updated_at, now),
            'agents': _agents_running(record, (agents or {}).get(row.session_id) if row is not None else None)
            + ((pi or pi_snapshot()).live(row.session_id) if row is not None else 0),  # closed: no row, none shown
            'background': list(row.background_lines) if row is not None else [],  # j475: its background tasks
            'backgroundRunning': sum(1 for line in row.background_lines if line['state'] == 'running')
            if row is not None else 0}


# Claude Code's `"auto"` window: 400k (2.1.336 prompt "Autocompact now defaults to 400k", 2026-12-05). Graph fill only.
AUTO_WINDOW_TOKENS = 400_000


def _context_cap(root: Path) -> int | None:
    """The context size a session compacts at (j382): `modelSettings.opus.autoCompactWindow` (sessions run opus; j255:
    Sinter sets its window there) over the top-level one, as Claude Code reads them. None when unset, unreadable or odd."""
    _, settings, _ = read_settings(root)
    if not isinstance(settings, dict):
        return None
    per_model = settings.get('modelSettings')
    opus = per_model.get('opus') if isinstance(per_model, dict) else None
    value = opus.get('autoCompactWindow') if isinstance(opus, dict) else None
    value = settings.get('autoCompactWindow') if value is None else value
    if value == 'auto':
        return AUTO_WINDOW_TOKENS
    return value if type(value) is int and value > 0 else None


def _tokens_summary(root: Path, now: datetime) -> dict | None:
    """The token view's summary for the board (j743): the store read, never scanned or written; any error -> None,
    so the board always answers (a scan writing it never holds a reader: WAL)."""
    try:
        return sessions_tokens.summary(root, now)
    except Exception:
        return None


def _typed(value: object, kind: type | tuple[type, ...], nullable: bool = False) -> object:
    """`value` when it is of `kind` (bool never counts as a number), else ValueError: a record the page cannot draw."""
    if value is None and nullable:
        return None
    if isinstance(value, bool) != (kind is bool) or not isinstance(value, kind):
        raise ValueError(f'{value!r} is not {kind}')
    return value


def _strings(value: object) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f'{value!r} is not a list of strings')
    return value


def _tests_view(status: dict) -> dict:
    """status.json (testing.py, plan Shared interfaces) as the board's TestsStatus (board.ts); a missing key or a
    wrong type raises. Minutes = seconds / 60 to 0.1."""
    last, flags = status['last_full'], status['flags']
    full = None if last is None else {
        'at': _typed(last['time'], str), 'passed': _typed(last['passed'], bool),
        'minutes': round(float(_typed(last['seconds'], (int, float))) / 60, 1)}  # type: ignore[arg-type]
    return {'root': _typed(status['root'], str), 'updated': _typed(status['updated'], str),
            'budgetMinutes': _typed(status['budget_minutes'], (int, float), nullable=True), 'lastFull': full,
            'checked': _typed(status['checked'], str, nullable=True),
            'flags': {'overBudget': _strings(flags['over_budget']), 'slower': _strings(flags['slower']),
                      'fellBack': _typed(flags['fell_back'], int), 'fellBackTop': _strings(flags['fell_back_top']),
                      'checkDue': _typed(flags['check_due'], bool)}}


def _refuse_constant(name: str) -> object:
    """json.loads hook: NaN and Infinity in a record would make the board's JSON invalid for JSON.parse."""
    raise ValueError(f'{name} in a test record')


def _tests_status(claude: Path, project: Path) -> dict | None:
    """The project's test status (j752 D7): the status.json under the record base ($SINTER_TESTS_DIR, else
    {claude}/sinter/tests) whose `root` is this project; read only. An unreadable or malformed record is skipped, so
    the board always answers: None when no readable one matches."""
    try:
        base = Path(env_value(os.environ, 'TESTS_DIR') or state_dir(claude) / 'tests')
        want = os.path.normcase(os.path.realpath(project))
        paths = sorted(base.glob('*/status.json'))
    except Exception:
        return None
    for path in paths:
        try:
            status = json.loads(path.read_text(encoding='utf-8'), parse_constant=_refuse_constant)
            if os.path.normcase(os.path.realpath(status['root'])) != want:
                continue
            return _tests_view(status)
        except Exception:
            continue
    return None


def _roadmap_at(project: Path) -> str | None:
    """When `sessions.py roadmap` last wrote the page's data: the data file's mtime; None with no readable file."""
    try:
        written = (project / ROADMAP_FOLDER / ROADMAP_DATA_FILE).stat().st_mtime
        return _stamp(datetime.fromtimestamp(written, timezone.utc))
    except OSError:
        return None


def _names_of(directory: Directory) -> dict[str, str]:
    """Conversation id -> the name the board shows, for the relayed-answers lines (j377 G10)."""
    return {row.session_id: row.name for row in (*directory.running, *directory.dormant, *directory.old) if row.name}


def board_data(root: Path, caller: Caller, directory: Directory, files: Mapping[str, SessionFile], now: datetime,
               state_of: Callable[[int, int | None], State] = process_state,
               env: Mapping[str, str] | None = None,
               relayed: list[sessions_relayed.RelayedAnswer] | None = None) -> dict:
    """The board as data, for the coordinator mod (`board --json`): format_board's facts, raw (stamps, minutes,
    flags), never a request's text in `sessions` (open jobs and today's carry theirs: the page shows it on a click,
    spec stage 3, R42). The coordinator is described apart and left out of `sessions`."""
    coordinator = project_coordinator(caller.root)
    holder = holder_record(coordinator, caller.records, state_of) if coordinator is not None else None
    you = next((row for row in directory.running if row.is_you), None)
    facts = close_facts_of(caller.root)  # j169 R3: closeByCoordinator; facts.seen: finishedUnseen (j209)
    data: dict = {
        'generatedAt': _stamp(now), 'project': str(caller.root), 'projectName': caller.root.name or str(caller.root),
        'caller': {'name': you.name if you is not None else None, 'id': caller.session_id or None,
                   'isCoordinator': holder is not None and caller.own is not None and holder.pid == caller.own.pid},
        'coordinator': None, 'day': None, 'sessions': [], 'emptyTabs': [], 'notRunning': [], 'closedBars': [],
        'budget': None,
        'usage': None, 'accounts': [], 'jobs': [], 'projects': [], 'contextCap': _context_cap(root),
        'warmMinutes': WARM_MINUTES, 'lineMax': BOARD_LINE_MAX,  # j161: the text board's cut, for the page's open-me text
        'closeIdleMinutes': CLOSE_IDLE_MINUTES,  # j161 4c: the mod's finished-not-closed wait, no TS copy
        'userQuietMinutes': USER_QUIET_MINUTES,  # j169 final I1: the mod's wait before re-asking a refused close
        # j161 Part 2: the mod's reopen choice reads these, no TS copy. reopening: the fresh ask holding a place
        # (reopen_pending); planNotRunning: pending or granted plan items whose session is not running (advance's
        # plan_not_running: a granted one closed by a restart reopens first in its turn, j433), in order.
        'reopenWaitMinutes': REOPEN_WAIT_MINUTES, 'reopening': None, 'planNotRunning': [],
        'today': {'date': now.astimezone().date().isoformat(), 'endsAt': _stamp(_tomorrow(now))},
        'remote': read_remote(caller.root).on,  # the switch (j631); in force only while the coordinator runs
        # j68 D6: the mod rolls the day only in mode autonomous; `project` stays the path
        'projectMode': {'mode': read_mode(caller.root), 'dayStart': read_day_start(caller.root),
                        'label': mode_label(caller.root)}}
    spaces = project_spaces(caller.root)
    shown = _shown_asks(directory)  # j171: grouped once for the whole board
    same_as = _same_as(directory, shown)
    data['askSummary'] = _ask_summary(directory, shown, now)
    # j58 T5 (R6): uncleared outside work for the coordinator's and the user's board; an ordinary session's: none
    data['outside'], data['outsideMore'] = (_outside_waiting(root, caller.root, directory)
                                            if _sees_outside(caller, holder) else ([], 0))
    data['spaces'] = [{'name': space.name, 'purpose': space.purpose, 'sessions': list(space.sessions),
                       'folders': list(space.folders)} for space in spaces.spaces]
    data['usage'] = project_usage(caller.root)
    data['tokens'] = _tokens_summary(root, now)
    pi = directory.pi  # j240: the Pi runs, read once for this board
    data['pi'] = pi.summary(now)  # None without models.json
    data['tests'] = _tests_status(root, caller.root)
    data['roadmapAt'] = _roadmap_at(caller.root)
    # j276 D8: tracked and prompted accounts; j497 D5: the switch advice, on seven days with no budget as the side bar
    registry = load_accounts(accounts_path(env))
    week_days = _budget(coordinator.data.get('budget')).week_days if coordinator is not None else 7
    data['accounts'] = board_entries(registry, now, {anchor: dataclasses.asdict(item) for anchor, item in
                                                     spend_advice(registry, now, week_days).items()})
    data['fableGuard'] = board_guard(os.environ if env is None else env, now)  # j116 D8: the attended verdict
    # j108 D3: the marker of each key session (autonomous project); {} otherwise
    marks = board_marks(caller.root, os.environ if env is None else env, now, caller.records, state_of)
    limits = project_limits(caller.root)
    agents = directory.saved_agents
    data['gates'] = project_gates(caller.root)
    jobs, data['projects'] = _board_jobs(root, caller.root, directory, files, now)
    titles = _BoardTitles(jobs, coordinator)
    data['jobs'] = jobs or []
    data['stuck'] = [item.data() for item in _stuck_work(coordinator, directory, files,
                                                         {job['id']: job for job in data['jobs']}, now)]
    # Sinter's own board only, else empty; every board reader passes here, the mod's and `--publish`'s (j1)
    start_refresh_when_due(root, caller.root, now)
    data['raised'] = raised_data(root, caller.root, [job for job in data['jobs'] if not job['closedAt']])
    works = session_work(caller.root, directory, coordinator, now, files)  # j161: work, ready, open me, can close
    unread = sessions_notes.unread_counts(caller.root, directory, files)  # j478: notesUnread, never work or ready
    data['refused'] = (sessions_notes.refused_rows(root, caller.root, directory, now)  # j478: the last day's
                       if _sees_outside(caller, holder) else [])
    failed = reopen_failed(caller.root, now)  # j161 Part 2: the mod's record of reopens that did not start today
    refused = reopen_reasons(root, caller.root, now)  # j427: the extension's reason (j445: or none given); bar's beside reopenFailed
    openings = read_openings(caller.root, now, directory.aliases)  # j404: each entry's parent and opened state
    data['staleJobs'] = len(stale_jobs(caller.root, directory, files, now, commits=False))  # j161 4c, mod: no copy
    if orphans := board_orphans(caller.root, directory):  # j219 M10: the key only when a merge left one
        data['mergeOrphans'] = orphans
    if relayed is None:  # j377 G10: run_board passes the rows it stamps
        relayed = sessions_relayed.relayed_of(caller.root, now, _names_of(directory))
    if relayed:  # the key only when any
        data['relayedAnswers'] = [sessions_relayed.relay_data(item) for item in relayed]
    working: set[str] = set()
    holds_place: dict[str, int] = {}
    releases: dict[str, datetime] = {}
    release_holds: dict[str, datetime] = {}  # j191: the releases that still keep a session from ready
    unoffered: dict[str, str] = {}  # j191: why advance would not offer a session work (absent: it would)
    if coordinator is not None:
        own = directory.files.get(holder.session_id) if holder is not None else None
        data['coordinator'] = {
            'name': _holder_name(root, coordinator, caller.records),
            'id': holder.session_id if holder is not None else coordinator.holder,
            'running': holder_running(coordinator, caller.records, state_of),
            'fableMark': marks.get(holder.session_id if holder is not None else coordinator.holder),
            'state': holder.status if holder is not None else None,
            'stuck': own.status.stuck if own is not None and own.status is not None else '',
            'stuckKind': _stuck_kind(_file_status(own)),
            'stuckAnswered': answered_stuck(_file_status(own), own.asks if own is not None else ()),  # j142, j145
            'open': titles.requests(own), 'waitsOn': _wait_data(own, directory), 'asks': _asks_data(own, holder, now, same_as),
            'notesUnread': unread.get(holder.session_id if holder is not None else coordinator.holder, 0),
            **_graph_facts(next((row for row in directory.running
                                 if holder is not None and row.session_id == holder.session_id), None), now, agents, pi)}
        working = {row.session_id for row in _working(coordinator, directory, holder, now)}
        data['reopening'] = reopen_pending(directory, now)
        reopen_plan = plan_not_running(plan_items(coordinator.data), directory, files, works, include_held=True)
        data['planNotRunning'] = [item for item in reopen_plan if 'hold' not in item]
        if len(reopen_plan) != len(data['planNotRunning']):
            data['reopenPlan'] = reopen_plan  # j483: include holds in order. Older readers see only ready jobs.
        holds_place = place_holders(coordinator, directory, holder, caller, now, env, files, works)
        releases = _releases(coordinator)
        release_holds = _hand_releases(coordinator, now)
        unoffered = not_offered(coordinator, directory, holder.pid if holder is not None else None, caller.root, now,
                                works)
        day = coordinator.day
        if day is not None:
            places, why = places_now(day, coordinator, caller.root, now, env) if day.open else (day.at_once, None)
            data['day'] = {'open': day.open, 'mode': 'auto' if day.auto else 'normal', 'since': day.id,
                           'closed': day.closed or None, 'atOnce': day.at_once, 'total': day.total,
                           'pace': day.pace, 'atOnceNow': places, 'paceNote': why,
                           'working': len(working) if day.open else 0, 'started': _started_today(day, files.values()),
                           'running': _day_done_and_running(coordinator, directory, holder, now, files)[1]
                           if day.open else 0,
                           'pausedUntil': day.paused_until if day.paused_at(now) else None,
                           'pauseReason': day.pause_reason if day.paused_at(now) else None}
            # j161 Part 2: advance's _room (the week's share, the day's total) as the mod's reopen reads it
            spent_share = past_share(caller.root, now) if day.open else None
            data['day'].update({'shareSpent': spent_share,
                                'room': day.open and _room(day, coordinator, directory, files, spent_share)})
        ledger = _budget(coordinator.data.get('budget'))  # defaults before any reading: the page's controls show
        used = weighted_used(ledger, load_accounts(accounts_path(env)), now)  # j276 D6: weighted as read
        plain = {key: value for key, value in _budget_data(ledger).items()
                 if key not in ('accounts', 'spentReported')}  # the per-account days stay in the ledger
        data['budget'] = {**plain, 'budget': ledger.share,
                          'usedToday': used if ledger.date == data['today']['date'] else 0.0}
    held = outside_places(coordinator, directory, now)  # spec D2 [I1]: beside sessions[], never in it
    data['antigravity'] = [ag_item(row, held.get(row.session_id)) for row in directory.antigravity]
    data['piSessions'] = pi_items(directory.pi_sessions, held)  # Pi spec D1 [m5]: AG keys + model, costToday
    for row in directory.running:
        if holder is not None and row.session_id == holder.session_id:
            continue
        if row.empty:
            opened = row.record.status_updated_at if row.record is not None else None
            data['emptyTabs'].append({'id': row.session_id, 'shortId': row.short_id,
                                      'openedAt': _stamp(opened) if opened is not None else None})
            continue
        record, file = row.record, directory.files.get(row.session_id)
        status = file.status if file is not None else None
        grant, left = _clearance_of(coordinator, row, file) if coordinator is not None else (None, 0)
        released = releases.get(row.session_id)
        place = _place(coordinator, row, directory, now) if coordinator is not None and record is not None else None
        spoken = _spoken(file, now)
        park = park_of(coordinator, row.session_id, file, now)
        work = works.get(row.session_id, NO_WORK)
        closable = can_close(row, coordinator, directory, files, work.keeps_open, now, agents, pi)
        started = record.started_at if record is not None else None
        data['sessions'].append({
            'name': row.name, 'id': row.session_id, 'shortId': row.short_id,
            'state': record.status if record is not None else row.status,
            'waitingFor': record.waiting_for if record is not None else None,
            'unverified': row.status.endswith(', unverified'), **_graph_facts(row, now, agents, pi),
            'limitedUntil': limits.get(row.session_id),
            'releasedAt': _stamp(released) if released is not None else None,
            'releaseHolds': row.session_id in release_holds, 'notReady': unoffered.get(row.session_id),
            'status': None if status is None else {
                'doing': status.doing, **titles.upcoming(file),
                'currentJob': file.current_job, 'stuck': status.stuck,
                'stuckKind': _stuck_kind(status),
                # j142; stuckKind stays: '' reads as the user's
                'stuckAnswered': answered_stuck(status, file.asks if file is not None else ()),
                'stuckOn': _stuck_on_name(directory, status.stuck_on) if _stuck_kind(status) == 'session' else None,
                'stuckJob': status.stuck_job, 'at': status.at, 'ageMinutes': _minutes_since(_parse_stamp(status.at), now),
                'stale': _stale(row, status, now)},
            'cleared': None if grant is None else {'left': left, 'count': grant.count, 'tasks': grant.tasks,
                                                   'grantedAt': grant.granted,
                                                   'jobs': sorted(grant_job_ids(grant.tasks))},
            'open': titles.requests(file), 'waitsOn': _wait_data(file, directory),
            'asks': _asks_data(file, record, now, same_as),
            'queued': titles.queue(_queued_of(coordinator, row.session_id, file), directory),
            'countsAsWorking': row.session_id in working, 'place': place if row.session_id in working else None,
            'spokenAt': _stamp(spoken) if spoken is not None else None, 'space': space_of(spaces, row.name),
            'park': _park_data(park) if park is not None else None, 'holdsPlace': row.session_id in holds_place,
            'fableMark': marks.get(row.session_id), 'work': work.work, 'ready': work.ready, **_passed_data(work),
            'toTriage': work.to_triage,
            'canClose': closable, 'startedAt': _ms(started) if started is not None else None,  # j169 R2, R3
            'closeByCoordinator': close_by_coordinator(row, file, closable, facts, now),
            'triage': triage_due(coordinator, _ids_of(directory, row.session_id), work, now),
            'finishedUnseen': finished_unseen(row, file, facts.seen, now),  # j209 U4
            'notesUnread': unread.get(row.session_id, 0),
            **openings.data(row.session_id)})  # j404: parent's conversation id, opened state
    for entry in _closed_on_board(directory):
        file = files.get(entry.session_id)
        work = works.get(entry.session_id, NO_WORK)
        if file is None or (not work.work and not work.to_triage and not entry.transcript_gone):  # j161 [I3]
            continue
        queued = titles.queue(_queued_of(coordinator, entry.session_id, file), directory)
        requests = titles.requests(file)
        data['notRunning'].append({**({'reopenFailed': True} if entry.session_id in failed else {}),
                                   **({'reopenWhy': refused[entry.session_id]} if entry.session_id in refused else {}),
                                   'name': entry.name, 'id': entry.session_id, 'open': len(requests),
                                   'queued': len(queued),
                                   'doing': file.status.doing if file.status is not None else None,
                                   'space': space_of(spaces, entry.name),
                                   # its tasks, kept on the board while it is closed (board truth §8)
                                   **titles.upcoming(file),
                                   'currentJob': file.current_job if file.status is not None else None,
                                   'requests': requests, 'queuedJobs': queued,
                                   'openMe': open_me(work, entry.transcript_gone), 'work': work.work,
                                   'ready': work.ready, 'toTriage': work.to_triage, **titles.top(work),
                                   **_passed_data(work),
                                   'notesUnread': unread.get(entry.session_id, 0),
                                   'triage': _closed_triage(coordinator, directory, entry, work, now),
                                   **({'coordinator': True} if entry.coordinator else {}),
                                   **({'transcriptGone': True} if entry.transcript_gone else {}),
                                   **openings.data(entry.session_id)})
    data['notRunning'] += [unstarted_data(row, space_of(spaces, row.name)) for row in openings.unstarted]  # j404
    # j161 d125: the graph draws every registered closed session; the lists keep reading notRunning
    for entry in (*directory.dormant, *directory.old):
        if entry.session_id in directory.aliases:
            continue  # a running session's former id: counted under it (review M1)
        work = works.get(entry.session_id, NO_WORK)
        data['closedBars'].append({**({'reopenFailed': True, **({'reopenWhy': refused[entry.session_id]}
                                                              if entry.session_id in refused else {})}
                                      if entry.session_id in failed else {}),
                                   'id': entry.session_id, 'name': entry.name, 'space': space_of(spaces, entry.name),
                                   'work': work.work, 'ready': work.ready, 'toTriage': work.to_triage,
                                   'notesUnread': unread.get(entry.session_id, 0),
                                   'openMe': open_me(work, entry.transcript_gone), **titles.top(work),
                                   'triage': _closed_triage(coordinator, directory, entry, work, now),
                                   **openings.tab_data(entry.session_id),  # j404
                                   **({'coordinator': True} if entry.coordinator else {}),
                                   **({'transcriptGone': True} if entry.transcript_gone else {})})  # j167: drawn lost
    return data


def _passed_data(work: Work) -> dict:
    """`passedOver` (hours) of a running or closed entry in the board JSON: only once aged (final review I2)."""
    return {'passedOver': work.passed_over} if work.passed_over is not None else {}


def _park_data(park: Park) -> dict:
    """A park as board.ts's Park reads it: stamps as `releasedAt`."""
    return {'by': park.by, 'since': _stamp(park.since), 'until': _stamp(park.until) if park.until is not None else None,
            'reason': park.reason}


def _caller_grant(coordinator: Coordinator, caller: Caller, mine: SessionFile | None) -> Grant | None:
    """The caller's grant: its own, else the conversation its file was carried over from (a /clear)."""
    grant = grant_for(coordinator, caller.session_id, caller.own)
    if grant is None and mine is not None and mine.session_id != caller.session_id:
        grant = grant_for(coordinator, mine.session_id, None)
    return grant


def _here_part(text: str) -> str:
    return text if len(text) <= HERE_PART_MAX else text[:HERE_PART_MAX - 3] + '...'


def _here_line(job, left: tuple[int, int] | None, next_jobs: Sequence[int], status: Status | None,
               park: Park | None = None, asks: Sequence[Ask] = (), now: datetime | None = None) -> str:
    """A session's own line: its park first (j55), its current job (stage, plan progress) or what it says it is doing,
    what is left of its grant, its next job; a wait last. A question for the user is the whole line; one with its
    answer recorded (`asks`, j145) waits on this session: `answered:` last, never `waiting on you`."""
    kind = _stuck_kind(status)
    answered = answered_stuck(status, asks)
    if kind == 'user' and not answered:
        return _cut(f'waiting on you: {status.stuck}')
    parts = []
    if park is not None:
        until = ((f' until {when_text(_stamp(park.until), now) if now is not None else _clock(_stamp(park.until))}')
                 if park.until is not None else '')
        parts.append(f'parked{until}: {_here_part(park.reason)}')
    if job is not None:
        parts.append(f"j{job['id']} {_job_progress(job)}")
    else:
        parts.append(_here_part(status.doing) if status is not None and status.doing else 'no current task')
    if left is not None:
        parts.append(f'cleared {left[0]} of {left[1]}')
    if next_jobs:
        parts.append(f'next j{next_jobs[0]}' + (f' +{len(next_jobs) - 1}' if len(next_jobs) > 1 else ''))
    if status is not None and answered:
        parts.append(f'answered: {_here_part(status.stuck)}')
    elif kind:
        parts.append(f"{'blocked' if kind == 'blocked' else 'waits'}: {_here_part(status.stuck)}")
    return _cut(' · '.join(parts))


def _coordinator_here_line(day_open: bool, total: int | None, done: int, running: int, waiting: int) -> str:
    """The coordinator's own line: who waits on the user, and the day's tasks done and running of its total (user
    2026-10-15: "started 12 of 12" read as finished while three still ran)."""
    parts = ['coordinator'] + ([f'{waiting} waiting on you'] if waiting else [])
    if not day_open:
        return ' · '.join(parts + ['no day open'])
    return ' · '.join(parts + [f'{done} done, {running} running' + (f' of {total}' if total is not None
                                                                      else ', unlimited')])


def _day_done_and_running(coordinator: Coordinator, directory: Directory, holder: Record | None, now: datetime,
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


def run_here(root: Path, env: Mapping[str, str], now: datetime,
             state_of: Callable[[int, int | None], State] = process_state, as_json: bool = False) -> int:
    """`here`: this session's own line, which the coordinator mod shows above its chat box after every turn. Prints
    nothing outside a set-up project or for a caller it cannot place: never a refusal, and writes nothing. --json
    (j116): the line and this session's part of the board, for the mod's pane beside the chat; `null` where the
    line is nothing."""
    try:
        caller = _session_caller(root, env, writes=False)
    except Refusal:
        if as_json:
            print('null')
        return 0
    files = load_session_files(caller.root)
    line = _here_text(root, env, now, state_of, caller, files)
    if not as_json:
        print(line)
        return 0
    directory = build_directory(root, env, now, state_of, caller=caller)
    print(json.dumps(_here_data(board_data(root, caller, directory, files, now, state_of, env), line)))
    return 0


def _here_data(board: dict, line: str) -> dict:
    """This session's part of the board (the mod's Here type): its row, or the coordinator's part for the
    coordinator; its open jobs and those closed today, each with its history; the day."""
    me = board['caller']['id']
    coordinating = board['caller']['isCoordinator']
    return {'at': board['generatedAt'], 'line': line, 'name': board['caller']['name'], 'isCoordinator': coordinating,
            'session': next((row for row in board['sessions'] if row['id'] == me), None),
            'coordinator': board['coordinator'] if coordinating else None,
            'jobs': [job for job in board.get('jobs') or []
                     if job['owner']['id'] == me and (job['closedAt'] is None or job['closedToday'])],
            'day': board['day'], 'remote': board.get('remote', False)}


def _here_text(root: Path, env: Mapping[str, str], now: datetime, state_of: Callable[[int, int | None], State],
               caller: Caller, files: Mapping[str, SessionFile]) -> str:
    """`here`'s line: the coordinator's day, or the session's job, clearance and next."""
    mine, _ = _mine(caller, files)
    coordinator = project_coordinator(caller.root)
    holder = holder_record(coordinator, caller.records, state_of) if coordinator is not None else None
    if holder is not None and caller.own is not None and holder.pid == caller.own.pid:
        directory = build_directory(root, env, now, state_of, caller=caller)
        waiting = sum(1 for row in directory.running if (row.record is None or row.record.pid != holder.pid)
                      and (_stuck_on_user(directory.files.get(row.session_id))
                           or _asks_of(directory.files.get(row.session_id))))  # CIDE #17: as the board counts
        waiting += sum(1 for row in [*directory.antigravity, *directory.pi_sessions]
                       if row.stuck and row.stuck_on == 'user')  # as kept; Pi rows too (Pi spec D1)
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
                      mine.asks if mine is not None else (), now)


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
    print('running' if running else 'not running')
    return 1 if running else 0


def run_board(root: Path, env: Mapping[str, str], now: datetime,
              state_of: Callable[[int, int | None], State] = process_state, as_json: bool = False,
              brief: bool = False) -> int:
    """`board`: what every session in this project is doing, on one page, for the coordinator; with `--json`, the
    same as data for the coordinator mod (ASCII, so a piped cp1252 stdout never fails); with `--brief`, the page
    without its Jobs block (j55 D4). It clears only the asks for GitHub issues now closed (j189); any session, or a
    subagent, may run it."""
    caller = find_caller(root, env)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    directory = build_directory(root, env, now, state_of, caller=caller)
    files = load_session_files(caller.root)
    if sessions_gh_closed.clear_closed_quietly(root, env, now, caller, files):  # j189: asks for closed issues clear
        directory, files = build_directory(root, env, now, state_of, caller=caller), load_session_files(caller.root)
    relayed = sessions_relayed.relayed_of(caller.root, now, _names_of(directory))  # j377 G10: read once, so
    if as_json:  # the stamp marks only the rows printed (M2)
        print(json.dumps(board_data(root, caller, directory, files, now, state_of, env, relayed=relayed)))
    else:
        print(format_board(root, caller, directory, files, now, state_of, brief=brief, env=env, relayed=relayed))
    printed = relayed if as_json else sessions_relayed.newest(relayed)  # text: the newest only (M3)
    sessions_relayed.mark_shown_quietly(caller.root, _stamp(now), printed)  # after printing; never fails it
    return 0


def run_close_ask(root: Path, env: Mapping[str, str], now: datetime, session: str,
                  state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`close-ask` (j169 D5): ask the claude-board extension to close a session's tab, only while the board marks it
    `closeByCoordinator`: CLOSE_FILE {id, at}, written whole (temp + replace). The mod and a no-mod coordinator both call it; the
    tab itself is the extension's (it re-checks on a fresh board)."""
    caller = find_caller(root, env)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    directory = build_directory(root, env, now, state_of, caller=caller)
    who = resolve_session(directory, session, include_closed=True)  # j478 F5: a closed one is told, not unknown
    files = load_session_files(caller.root)
    data = board_data(root, caller, directory, files, now, state_of, env)
    if data['coordinator'] is not None and data['coordinator']['id'] == who.session_id:
        raise Refusal(f'{who.name} is the coordinator: never closed by close-ask.')
    if all(row.session_id != who.session_id for row in directory.running):
        closed = files.get(who.session_id)
        raise Refusal(sessions_owner.closed_text(who, closed.asks if closed is not None else ()))
    row = next((item for item in data['sessions'] if item['id'] == who.session_id), None)
    if row is None or not row['closeByCoordinator']:
        # the first failing check in close_by_coordinator's order (final review M3)
        facts = close_facts_of(caller.root)
        running = next((item for item in directory.running if item.session_id == who.session_id), None)
        started = running.record.started_at if running is not None and running.record is not None else None
        why = ('it is not a session on the board' if row is None
               else 'it cannot close now (work, agents, a grant, an ask, or idle too briefly)' if not row['canClose']
               else 'it has a stuck line or a question open' if row['waitingFor'] or (row['status'] or {}).get('stuck')
               else 'the coordinator did not reopen it' if not coordinator_opened(facts, who.session_id, started)
               else f'the user looked at it in the last {USER_QUIET_MINUTES} minutes')
        raise Refusal(f'{who.name} is not marked auto close: {why}.')
    stamp = now.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
    write_atomic(caller.root / FILES_DIR / 'dashboard' / CLOSE_FILE, json.dumps({'id': who.session_id, 'at': stamp}))
    print(f'Asked to close {who.name}.')
    return 0
