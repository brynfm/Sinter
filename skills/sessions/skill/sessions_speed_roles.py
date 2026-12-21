"""speed --roles (j791 T2, j786 step 0): test cost per session role over the last N days, from the project's test
record (runs.jsonl) and its sessions.db names; with the place-full minutes advance logs. Read-only: writes nothing.
Gather apart from compute (pure, on plain rows) apart from text; unknown is None (shown '-'), never 0."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import sessions_store as store
from sessions_base import DATABASE, _parse_moment
from sessions_place_full import minutes as place_full_minutes, since as place_full_since
from sessions_speed import _jsonl, _percentile, _wrapped, as_json, record_folder

ROLES_DAYS = 7
JOIN_SECONDS = 120  # a run line starting this soon after its invocation's last end belongs to it
UNREGISTERED_ROLE = 'unregistered'
ROLE_CHARS = 16
PAUSE_KINDS_SHOWN = 4  # the rest summed as 'other'
REASON_CHARS = 40
MEASURED_DAYS = 1  # place-full measured for less than this: the figure covers only advance's runs


# -- rows (runs.jsonl lines -> plain rows)

def _session(value: Mapping) -> str | None:
    who = value.get('who')
    session = who.get('session') if isinstance(who, dict) else None
    return session if isinstance(session, str) and session else None


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        return None
    return float(value)


def _reason(text: object) -> str:
    """A pause's reason kind: the text before any '(' detail (a holder's name) or reading ('CPU at 97.7%'), capped;
    readings would make every pause its own kind (real run 2026-12-19)."""
    kind = re.split(r'[(\d]', text, maxsplit=1)[0] if isinstance(text, str) else ''
    kind = re.sub(r'(\s+at)?[\s:.,]*$', '', kind)
    return kind[:REASON_CHARS] or 'unknown'


def record_rows(values: Iterable[Mapping]) -> dict[str, list[dict]]:
    """runs.jsonl objects -> runs [{session, head, target, time, seconds, turnWait}], jobRuns [{session, job, time,
    failed}], pauses [{session, time, reason}]; a line without a readable time is skipped."""
    rows: dict[str, list[dict]] = {'runs': [], 'jobRuns': [], 'pauses': []}
    for value in values:
        kind, moment = value.get('kind'), _parse_moment(value.get('time'))
        if moment is None:
            continue
        if kind == 'run':
            seconds = _number(value.get('seconds'))
            if seconds is not None:
                head = value.get('head')
                rows['runs'].append({'session': _session(value), 'head': head if isinstance(head, str) else None,
                                     'target': value.get('target'), 'time': moment, 'seconds': seconds,
                                     'turnWait': _number(value.get('turn_wait_s')) or 0.0})
        elif kind == 'job-run' and isinstance(value.get('job'), str):
            rows['jobRuns'].append({'session': _session(value), 'job': value['job'], 'time': moment,
                                    'failed': bool(value.get('failed'))})
        elif kind == 'paused':
            rows['pauses'].append({'session': _session(value), 'time': moment, 'reason': _reason(value.get('reason'))})
    return rows


# -- compute

def invocations(runs: Iterable[Mapping]) -> list[dict]:
    """Run lines of one session and head, each starting within JOIN_SECONDS of the invocation's last end so far, as
    one invocation: {session, start, seconds = wall (first start to last end) + its turn wait once, turnWait}. A turn
    wait repeats on every target line of one run: the largest counts, once."""
    found: list[dict] = []
    open_by_key: dict[tuple, dict] = {}
    for row in sorted(runs, key=lambda row: row['time']):
        key = (row['session'], row['head'])
        begin = row['time']
        end = begin + timedelta(seconds=row['seconds'])
        current = open_by_key.get(key)
        if current is None or begin > current['end'] + timedelta(seconds=JOIN_SECONDS):
            current = {'session': row['session'], 'start': begin, 'end': end, 'turnWait': row['turnWait']}
            open_by_key[key] = current
            found.append(current)
        else:
            current['end'] = max(current['end'], end)
            current['turnWait'] = max(current['turnWait'], row['turnWait'])
    return [{'session': item['session'], 'start': item['start'], 'turnWait': item['turnWait'],
             'seconds': (item['end'] - item['start']).total_seconds() + item['turnWait']} for item in found]


def _minutes(seconds: float | None) -> float | None:
    return None if seconds is None else round(seconds / 60, 1)


def _figures(units: list[dict], job_runs: list[dict], firsts: list[dict], pauses: list[dict]) -> dict[str, Any]:
    seconds = [unit['seconds'] for unit in units]
    return {'jobRuns': len(job_runs), 'jobs': len({row['job'] for row in job_runs}),
            'firstRunFailedShare': sum(row['failed'] for row in firsts) / len(firsts) if firsts else None,
            'testRuns': len(units), 'testMinutes': _minutes(sum(seconds)),
            'testMinutesP50': _minutes(_percentile(seconds, 0.5)),
            'testMinutesP90': _minutes(_percentile(seconds, 0.9)),
            'turnWaitMinutes': _minutes(sum(unit['turnWait'] for unit in units)),
            'pauses': dict(sorted(Counter(row['reason'] for row in pauses).items(),
                                  key=lambda item: (-item[1], item[0])))}


def _unknown() -> dict[str, Any]:
    return {key: None for key in ('jobRuns', 'jobs', 'firstRunFailedShare', 'testRuns', 'testMinutes',
                                  'testMinutesP50', 'testMinutesP90', 'turnWaitMinutes', 'pauses')}


def _place_full(place_full: Mapping, now: datetime) -> tuple[float | None, str | None]:
    found, began = place_full.get('minutes'), place_full.get('since')
    if found is None or began is None:
        return None, 'not measured'
    note = 'measured only while advance ran' if now - began < timedelta(days=MEASURED_DAYS) else None
    return round(found, 1), note


def compute_roles(runs: list[dict] | None, job_runs: list[dict] | None, pauses: list[dict] | None,
                  names: Mapping[str, str] | None, place_full: Mapping, now: datetime, days: int) -> dict:
    """Per role (the session's registered name, former ids mapped; unknown -> `unregistered`) over the last `days`:
    job-runs, jobs, the share of jobs whose first job-run (ever) fell here and failed, test invocations with their
    minutes (sum, p50, p90), turn-wait minutes, pauses by reason; totals; place-full minutes. runs/job_runs/pauses
    None: no test record. place_full = {minutes, since} (None: not measured)."""
    begin = now - timedelta(days=days)
    known = names or {}

    def role(session: str | None) -> str:
        return known.get(session or '', UNREGISTERED_ROLE)

    def inside(moment: datetime) -> bool:
        return begin <= moment <= now

    full_minutes, full_note = _place_full(place_full, now)
    result: dict[str, Any] = {'days': days, 'from': begin, 'to': now, 'placeFullMinutes': full_minutes,
                              'placeFullNote': full_note, 'sources': {'runs': runs is not None,
                                                                       'database': names is not None}}
    if runs is None or job_runs is None or pauses is None:
        return {**result, 'roles': [], 'totals': _unknown()}
    units = [unit for unit in invocations(runs) if inside(unit['start'])]
    firsts: dict[str, dict] = {}
    for row in sorted(job_runs, key=lambda row: row['time']):
        firsts.setdefault(row['job'], row)
    first_rows = [row for row in firsts.values() if inside(row['time'])]
    window_job_runs = [row for row in job_runs if inside(row['time'])]
    window_pauses = [row for row in pauses if inside(row['time'])]
    roles = sorted({role(row['session']) for row in (*units, *window_job_runs, *window_pauses)})
    rows = []
    for name in roles:
        rows.append({'role': name, **_figures([row for row in units if role(row['session']) == name],
                                              [row for row in window_job_runs if role(row['session']) == name],
                                              [row for row in first_rows if role(row['session']) == name],
                                              [row for row in window_pauses if role(row['session']) == name])})
    rows.sort(key=lambda row: (-(row['testMinutes'] or 0), row['role']))
    return {**result, 'roles': rows, 'totals': _figures(units, window_job_runs, first_rows, window_pauses)}


# -- gather (read-only)

def role_names(project: Path) -> dict[str, str] | None:
    """Conversation id (former ones too) -> the session's registered name, from sessions.db opened read-only
    (mode=ro); None: no database or unreadable. A session with no name is left out (-> unregistered)."""
    path = project / DATABASE
    if not path.is_file():
        return None
    try:
        connection = store.connect(path, read_only=True)
    except store.StoreError:
        return None
    try:
        rows = [*connection.execute('SELECT conversation_id, name FROM sessions'),
                *connection.execute('SELECT former_ids.conversation_id, sessions.name FROM former_ids '
                                    'JOIN sessions ON sessions.id = former_ids.session')]
    except sqlite3.Error:
        return None
    finally:
        connection.close()
    return {conversation: name for conversation, name in rows if isinstance(name, str) and name}


def roles_report(project: Path, env: Mapping[str, str], now: datetime, days: int) -> dict:
    folder = record_folder(project, env)
    values = None if folder is None else _jsonl(folder / 'runs.jsonl')
    rows = None if values is None else record_rows(values)
    place_full = {'minutes': place_full_minutes(project, now - timedelta(days=days), now),
                  'since': place_full_since(project)}
    data = compute_roles(None if rows is None else rows['runs'], None if rows is None else rows['jobRuns'],
                         None if rows is None else rows['pauses'], role_names(project), place_full, now, days)
    return {'project': project.as_posix(), **data}


# -- text

def _shown(minutes: float | None) -> str:
    return '-' if minutes is None else f'{minutes:.0f}m'


def _count(value: int | None) -> str:
    return '-' if value is None else f'{value:,}'


def _pauses(found: Mapping[str, int] | None) -> str:
    if found is None:
        return '-'
    if not found:
        return '0'
    shown = list(found.items())[:PAUSE_KINDS_SHOWN]  # most first (_figures sorts)
    rest = sum(found.values()) - sum(count for _, count in shown)
    parts = [f'{reason} {count}' for reason, count in shown] + ([f'other {rest}'] if rest else [])
    return f"{sum(found.values())} ({', '.join(parts)})"


def _line(label: str, row: Mapping) -> str:
    share = row['firstRunFailedShare']
    name = label if len(label) <= ROLE_CHARS else label[:ROLE_CHARS - 1] + '…'
    return (f"  {name:<{ROLE_CHARS + 1}}{_count(row['jobRuns']):>8}{_count(row['jobs']):>6}"
            f"{'-' if share is None else f'{share:.0%}':>12}{_count(row['testRuns']):>6}"
            f"{_shown(row['testMinutesP50']):>6}{_shown(row['testMinutesP90']):>6}{_shown(row['testMinutes']):>8}"
            f"{_shown(row['turnWaitMinutes']):>11}  {_pauses(row['pauses'])}")


def format_roles(data: dict) -> list[str]:
    """One line per role, a totals line, the place-full line, then what the figures mean."""
    project = data.get('project')
    lines = _wrapped(f"Test cost per session role{f', {project}' if project else ''}: last {data['days']} days. "
                     'Read-only.')
    if not data['sources']['runs']:
        lines += _wrapped('Tests unknown: no test record of this project.')
    elif not data['sources']['database']:
        lines += _wrapped(f'No readable sessions database at {project}/{DATABASE.as_posix()}: every role unregistered.')
    lines.append(f"  {'Role':<{ROLE_CHARS + 1}}{'Job-runs':>8}{'Jobs':>6}{'1st failed':>12}{'Runs':>6}{'p50':>6}"
                 f"{'p90':>6}{'Tests':>8}{'Turn wait':>11}  Pauses")
    lines += [_line(row['role'], row) for row in data['roles']]
    lines.append(_line('Total', data['totals']))
    full, note = data['placeFullMinutes'], data['placeFullNote']
    shown = 'not measured' if full is None else f"{full:.0f} min in {data['days']} days while a job waited"
    lines.append(f"Places full: {shown}" + (f' ({note})' if note and full is not None else '') + '.')
    notes = ['Runs: test invocations (run lines of one session and head, each starting within '
             f'{JOIN_SECONDS // 60} min of the last end); p50, p90 and Tests: their minutes, wall plus turn wait once.',
             '1st failed: of the jobs whose first job-run fell in these days, the share that failed.',
             'Places full: counted only on advance runs; a project without the coordinator mod shows less.',
             'Pauses: by reason. - = not recorded.']
    return lines + [''] + [line for note in notes for line in _wrapped(note)]


def run_speed_roles(project: Path, env: Mapping[str, str], now: datetime, days: int | None, as_json_out: bool) -> int:
    """`speed --roles [--days N] [--json]`; always exit 0 (unknown shown, never an error)."""
    data = roles_report(project, env, now, max(1, days or ROLES_DAYS))
    if as_json_out:
        print(json.dumps(as_json(data), indent=2))
    else:
        print('\n'.join(format_roles(data)))
    return 0
