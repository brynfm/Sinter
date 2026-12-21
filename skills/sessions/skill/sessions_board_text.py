"""Text board and here presentation for session, work and day summaries."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path

from sessions_when import when_text
from sessions_base import (
    ACTIVE_MINUTES, _age, BOARD_LINE_MAX, _clock, _cut, HERE_PART_MAX, NOT_RUNNING_DAYS, Queued, Record, _stamp,
    _stuck_kind)
from sessions_files import SessionFile, Status
from sessions_ask_items import answered_stuck, Ask, ask_repeats_stuck, DIALOG_MARK
from sessions_coordination import _budget, Coordinator, _spent_text
from sessions_directory import Directory, Row
from sessions_external import BOARD_MORE, board_line
from sessions_work import _job_progress
from sessions_accounts import accounts_path, load as load_accounts
from sessions_pace import places_now
from sessions_park import Park
from sessions_day import _place_name, _started_today, weighted_used, _working
from sessions_workload import _ids_of, triage_due, triage_stamp, triage_text, Work
from sessions_board_activity import _warm_deadline, _unchecked, _stuck_on_name, StuckWork
from sessions_background import TESTS_ONLY_NOTE


def _board_state(row: Row, now: datetime, unseen: bool = False) -> str:
    """A running session's state as the board shows it, with how long it has stood when it is not busy and has
    stood ACTIVE_MINUTES or more: a cleared session idle that long stopped without a Done or Stuck line. Then its
    cache (warm and cold, spec 2026-10-17; j290): cold, or until when a wake stays warm (not busy: a turn keeps it
    warm; a time past and not cold = a small context, cheap to wake), and its context size."""
    until = _warm_deadline(row)
    cache = ', cold' if row.warmth.cold else (f', warm to {_clock(_stamp(until))}' if until is not None and until > now
                                               else '')
    size = f', {round(row.warmth.context / 1000)}k context' if row.warmth.context is not None else ''
    testing = f', {TESTS_ONLY_NOTE}' if row.background_tests else ''  # j791 T3
    return _board_standing(row, now, unseen) + testing + cache + size


def _doing_with_handle(doing: str, job: int) -> str:
    """A doing line led by its current job's handle; once only (j435: "j435 j435 ..." when the line had it)."""
    return doing if re.match(rf'j{job}(?!\d)', doing, re.IGNORECASE) else f'j{job} {doing}'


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


def _outside_lines(shown: Sequence[dict], more: int) -> list[str]:
    """The text board's clearing lines: BOARD_LINE each, fitted to BOARD_LINE_MAX; then BOARD_MORE."""
    return [board_line(item['id'], item['name'], item['session'], item['title'], BOARD_LINE_MAX) for item in shown] \
        + ([BOARD_MORE.format(n=more)] if more else [])


def _stuck_mark(item: StuckWork) -> str:
    """A stuck item's age mark."""
    if item.answered:
        return 'answered: run wait --done'
    return f'{"unanswered" if item.kind == "wait" else "unpicked"} {item.hours}h'


def _stuck_lines(stuck: Sequence[StuckWork]) -> list[str]:
    """The coordinator's Stuck work section: each item, those past twice their age marked overdue; the mark
    before the free text, which the line's cut may take (titles run past BOARD_LINE_MAX)."""
    if not stuck:
        return []
    overdue = sum(item.overdue for item in stuck)
    lines = ['', f'Stuck work: {len(stuck)}' + (f', {overdue} overdue' if overdue else '') + ':']
    for item in stuck:
        what = {'cleared': f'cleared {item.what}', 'wait': f'waits on {item.what}'}.get(item.kind) or \
            f'handover j{item.jobs[0]} ({item.what})'
        lines.append(f'  {item.name} [{_stuck_mark(item)}' + ('; overdue' if item.overdue else '')
                     + f'] {what}')
    return lines


def _triage_lines(coordinator: Coordinator | None, directory: Directory, rows: list[Row], works: Mapping[str, Work],
                  now: datetime) -> list[str]:
    """j478 T: `triage: NAME due (last DATE|never)` for each running session whose triage is due, for the
    coordinator's eyes only (it wakes no one). The running coordinator is not in `rows`; closed sessions: no line."""
    names = [(row.session_id, row.name or row.short_id) for row in rows if row.merged_into is None]
    return [triage_text(name, stamp[0] if (stamp := triage_stamp(coordinator.data, _ids_of(directory, session_id)))
                        is not None else None)
            for session_id, name in names if coordinator is not None and session_id in works
            and triage_due(coordinator, _ids_of(directory, session_id), works[session_id], now)]


def _with_handles(status: Status, file: SessionFile | None) -> list[str]:
    """A session's next tasks as the board shows them: each with its job's handle (stage 4)."""
    ids = file.next_jobs if file is not None else ()
    return [f'j{number} {line}' for number, line in zip(ids, status.next)] if ids else list(status.next)


def _old_gone_line(directory: Directory) -> str | None:
    """The closed sessions quiet over NOT_RUNNING_DAYS whose transcript is gone, in one line (cut by the board)."""
    names = [entry.name or entry.short_id for entry in directory.old if entry.transcript_gone]
    return f'transcript gone, closed over {NOT_RUNNING_DAYS} days: ' + ', '.join(names) if names else None


def _questions_lines(summary: dict, now: datetime) -> list[str]:
    """j171 D4: the text board's line on the user's open questions; none when there are none. j385: its nudge on a
    line of its own (board lines cut at BOARD_LINE_MAX)."""
    oldest = summary['oldest']
    if not summary['open'] or oldest is None:
        return []
    line = (f"Questions: {summary['open']} open ({summary['newToday']} new today); "
            f"oldest {oldest['name']} a{oldest['id']}, {_age(oldest['at'], now)}.")
    return [line, summary['nudge']] if summary['nudge'] else [line]


def _here_part(text: str) -> str:
    return text if len(text) <= HERE_PART_MAX else text[:HERE_PART_MAX - 3] + '...'


def _here_line(job, left: tuple[int, int] | None, next_jobs: Sequence[int], status: Status | None,
               park: Park | None = None, asks: Sequence[Ask] = (), *, now: datetime) -> str:
    """A session's own line: its park first (j55), its current job (stage, plan progress) or what it says it is doing,
    what is left of its grant, its next job; a wait last. A question for the user is the whole line; one with its
    answer recorded (`asks`, j145) waits on this session: `answered:` last, never `waiting on you`."""
    kind = _stuck_kind(status)
    answered = answered_stuck(status, asks)
    if kind == 'user' and not answered:
        return _cut(f'waiting on you: {status.stuck}')
    parts = []
    if park is not None:
        until = f' until {when_text(_stamp(park.until), now)}' if park.until is not None else ''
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
