"""export --json: the project's projects and jobs as one versioned object for outside readers (j199, spec
docs/2026-11-26-export-json-spec.md). Read-only on a current database; names from the database alone (D6).
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import sessions_projects  # beside this script: projects' counting, date check and holds (spec 2026-10-16)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import MERGE_NOTE_PATTERN, NOT_SET_UP, Refusal, _stamp, _stuck_kind
from sessions_board import _repeats_wait  # the board's rule: a stuck line `wait` wrote is that wait (D11)
from sessions_coordination import _today_start
from sessions_directory import find_caller
from sessions_files import _reading, _session_file, ask_stands_for, SessionFile, stuck_on_user
from sessions_project_commands import PROJECT_HANDLE, _project_row, _project_view

EXPORT_VERSION = 1  # the contract's version (D14); unrelated to the database's SCHEMA_VERSION
# A stamp as stored and as --since takes it; [0-9], never the Unicode digit class: other scripts' digits are no stamp.
STAMP_TEXT = re.compile('[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z')
DATES_RULE = ("CIDE holds actual dates only: created, stage changes, closed, and a project's start and due; no "
              'planned task dates.')
EXPORT_USAGE = 'export prints data: sessions.py export --json [--project p<id>] [--since STAMP] [--with-text].'

_JOBS = ('SELECT jobs.id, jobs.title, jobs.origin, jobs.stage, jobs.project, jobs.phase, jobs.owner, jobs.owner_name, '
         'jobs.closed_how, jobs.created_at, jobs.stage_at, jobs.closed_at, jobs.set_aside, jobs.text FROM jobs '
         f'WHERE {store._VISIBLE_JOB} ORDER BY jobs.id')  # origin with title: the store cleans outside titles
_AFTER = ('SELECT job_after.job, job_after.after FROM job_after JOIN jobs ON jobs.id = job_after.after '
          f'WHERE {store._VISIBLE_JOB} ORDER BY job_after.job, job_after.after')  # every target in the export
_JOB_HISTORY = 'SELECT job, stage, at, by, note FROM job_history ORDER BY rowid'


def run_export(root: Path, env: Mapping[str, str], now: datetime, as_json: bool, project: str | None,
               since: str | None, with_text: bool) -> int:
    """`export --json`: one line of JSON, ASCII only. Every check a Refusal before anything is read; inside or
    outside a Claude Code session (D2)."""
    if not as_json:
        raise Refusal(EXPORT_USAGE)
    match = PROJECT_HANDLE.fullmatch(project) if project is not None else None
    if project is not None and match is None:
        raise Refusal(f'--project is a project handle, p<id>, like p3: {project!r} is not one.')
    if since is not None and not STAMP_TEXT.fullmatch(since):
        raise Refusal(f"--since is a stamp, YYYY-MM-DDTHH:MM:SSZ, like a previous export's as_of: {since!r} is not "
                      'one.')
    caller = find_caller(root, env, need_records=False)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    with _reading(caller.root) as conn:
        data = export_data(conn, now, int(match.group(1)) if match is not None else None, since, with_text)
    print(json.dumps(data))
    return 0


def export_data(conn: store.Connection | None, now: datetime, project: int | None, since: str | None,
                with_text: bool) -> dict:
    """The export's object (D7), keys in their final order; `conn` None: no database yet, empty lists. `as_of` is
    the command's start, before its read."""
    if project is not None:
        _project_row(conn, project)  # unknown, or no database: the `project` command's refusal (D3)
    names, prefixes = _names(conn) if conn is not None else ({}, {})
    projects = _projects(conn, now, names, with_text) if conn is not None else []
    jobs = _jobs(conn, names, prefixes, with_text) if conn is not None else []
    return {'schema_version': EXPORT_VERSION, 'as_of': _stamp(now), 'since': since, 'project': project,
            'dates_rule': DATES_RULE,
            'projects': [shown for shown in projects if project is None or shown['id'] == project],
            'jobs': [job for job in jobs if _selected(job, project, since)]}


def _selected(job: Mapping, project: int | None, since: str | None) -> bool:
    """--project: its jobs (D13); --since: a job with a stamp at or after it (D12), compared as text once checked: a
    stored '' or malformed stamp is None by now, so never matches. Applied last, so `after` and `merged_into` resolve
    over every job, inside the filter or not."""
    if project is not None and job['project'] != project:
        return False
    stamps = [job['created_at'], job['stage_at'], job['closed_at'], job['set_aside'],
              *(step['at'] for step in job['history']), *(item['since'] for item in job['waiting_on'])]
    return since is None or any(stamp is not None and stamp >= since for stamp in stamps)


def _stamp_or_none(text: object) -> str | None:
    """A stored stamp as it is; '' or malformed -> None (D12)."""
    return text if isinstance(text, str) and STAMP_TEXT.fullmatch(text) else None


def _names(conn: store.Connection) -> tuple[dict[int, str], dict[int, str]]:
    """Each session row's stored name, and its conversation id's start. Left out: '', none, and a name that is that
    start (an untitled session's directory name): no id is exported (D6)."""
    with store.classified(conn.path):
        rows = conn.execute('SELECT id, name, conversation_id FROM sessions').fetchall()
    prefixes = {row['id']: row['conversation_id'][:8] for row in rows}
    return {row['id']: row['name'] for row in rows if row['name'] and row['name'] != prefixes[row['id']]}, prefixes


def _projects(conn: store.Connection, now: datetime, names: Mapping[int, str], with_text: bool) -> list[dict]:
    """Every project by id (D8); state as `project --json` reads it, by the local day at the command's start."""
    counts = sessions_projects.progress(store.project_counts(conn))
    day = _today_start(now).date()
    found = []
    for row in store.projects(conn, True, ''):
        whole, phases, check = _project_view(row, counts, day)
        history = [{'at': _stamp_or_none(item['at']), 'by': item['by'],
                    **({'change': store.sanitize(item['change'])} if with_text else {})}
                   for item in store.project_history(conn, row['id'])]
        shown = {
            'id': row['id'], 'handle': f"p{row['id']}", 'name': row['name'], 'lead': names.get(row['lead']),
            'start': row['start'], 'due': row['due'], 'state': check.state,
            'percent': sessions_projects.percent(whole), 'done': whole.done, 'counted': whole.counted,
            'phases': [{'phase': phase, 'done': phases[phase].done, 'counted': phases[phase].counted}
                       for phase in (*sessions_projects.PHASES, None) if phase in phases],
            'created_at': _stamp_or_none(row['created_at']), 'closed_at': _stamp_or_none(row['closed_at']),
            'closed_how': row['closed_how'], 'rank': row['rank'], 'history': history}
        if with_text:
            shown.update(due_why=store.sanitize(row['due_why']),
                         docs=store.sanitize(row['docs']) if row['docs'] is not None else None)
        found.append(shown)
    return found


def _jobs(conn: store.Connection, names: Mapping[int, str], prefixes: Mapping[int, str], with_text: bool
          ) -> list[dict]:
    """Every job the listings show, open or closed, any owner, by id (D9). The name kept on a job is no owner when
    it is the owner row's id start (D6)."""
    with store.classified(conn.path):
        rows = conn.execute(_JOBS).fetchall()
        edges = conn.execute(_AFTER).fetchall()
        steps = conn.execute(_JOB_HISTORY).fetchall()
    ids = {row['id'] for row in rows}
    waiting = _waiting(conn, names, {row['id'] for row in rows if row['closed_at'] is None})
    after: dict[int, list[int]] = {}
    for edge in edges:
        after.setdefault(edge['job'], []).append(edge['after'])
    history: dict[int, list[dict]] = {}
    merged: dict[int, int] = {}
    for step in steps:  # by rowid: a later merge note replaces an earlier one (D10)
        match = MERGE_NOTE_PATTERN.fullmatch(step['note']) if isinstance(step['note'], str) else None
        if match is not None and int(match.group(1)) in ids:  # its target in this export
            merged[step['job']] = int(match.group(1))
        history.setdefault(step['job'], []).append({
            'stage': step['stage'], 'at': _stamp_or_none(step['at']), 'by': step['by'],
            **({'note': store.sanitize(step['note'])} if with_text else {})})
    found = []
    for row in rows:
        kept = row['owner_name'] if row['owner_name'] != prefixes.get(row['owner']) else None
        shown = {
            'id': row['id'], 'handle': f"j{row['id']}", 'title': row['title'], 'origin': row['origin'],
            'stage': row['stage'], 'project': row['project'], 'phase': row['phase'],
            'owner': names.get(row['owner']) or kept or None,
            'counted': sessions_projects.is_counted(row['closed_how']),
            'created_at': _stamp_or_none(row['created_at']), 'stage_at': _stamp_or_none(row['stage_at']),
            'closed_at': _stamp_or_none(row['closed_at']), 'closed_how': row['closed_how'],
            'merged_into': merged.get(row['id']) if row['closed_how'] == 'merged' else None,  # reopened: none
            'after': after.get(row['id'], []), 'set_aside': _stamp_or_none(row['set_aside']),
            'waiting_on': waiting.get(row['id'], []),
            'history': history.get(row['id'], [])}
        if with_text:
            shown['text'] = store.sanitize(row['text'])
        found.append(shown)
    return found


def _waiting(conn: store.Connection, names: Mapping[int, str], open_jobs: set[int]) -> dict[int, list[dict]]:
    """What each open job waits on (D11), from the session rows the board reads: each item on the job it names when
    that job is open, else on its owner's current job, else on none. By since, nulls first, then kind by name."""
    found: dict[int, list[dict]] = {}
    for data in store.read_sessions(conn):
        file = _session_file(data, conn.path.parent / f"{data['sessionId']}.json")
        if file is None:
            continue
        for job, item in _waits_of(conn, file, names):
            placed = job if job in open_jobs else file.current_job if file.current_job in open_jobs else None
            if placed is not None:
                found.setdefault(placed, []).append(item)
    return {job: sorted(items, key=lambda item: (item['since'] is not None, item['since'] or '', item['kind']))
            for job, items in found.items()}


def _waits_of(conn: store.Connection, file: SessionFile, names: Mapping[int, str]) -> list[tuple[int | None, dict]]:
    """One session's waits, each once, as (the job it names, its item); no ask, wait or stuck text (D11)."""
    asking = [ask for ask in file.asks if not ask.answer and not ask.later]  # answered: it waits on its session
    found: list[tuple[int | None, dict]] = [
        (ask.blocks if ask.blocks is not None else ask.job,
         {'kind': 'user', 'ask': ask.id, 'since': _stamp_or_none(ask.at)}) for ask in asking]
    if file.waiting is not None:  # named as a stuck line is, never by the wait's own on_name (D6 over D11)
        waited = store.key_of(conn, file.waiting.on_id)
        found.append((None, {'kind': 'session', 'name': names.get(waited) if waited is not None else None,
                             'since': _stamp_or_none(file.waiting.since)}))
    status = file.status
    if status is None or not status.stuck or _repeats_wait(status, file):
        return found
    kind, since = _stuck_kind(status), _stamp_or_none(status.at)
    if kind == 'session':
        key = store.key_of(conn, status.stuck_on)  # follows former ids (D6)
        item: dict = {'kind': 'session', 'name': names.get(key) if key is not None else None, 'since': since}
    elif kind == 'blocked':
        item = {'kind': 'blocked', 'since': since}
    elif stuck_on_user(status, file.asks) and not any(ask_stands_for(status, ask) for ask in asking):
        item = {'kind': 'user', 'ask': None, 'since': since}
    else:  # answered (answered_stuck), or an open ask's item says it
        return found
    return [*found, (status.stuck_job, item)]
