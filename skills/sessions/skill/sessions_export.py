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
from sessions_base import MERGE_NOTE_PATTERN, NOT_SET_UP, Refusal, _stamp
from sessions_coordination import _today_start
from sessions_directory import find_caller
from sessions_files import _reading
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
    names = _names(conn) if conn is not None else {}
    return {'schema_version': EXPORT_VERSION, 'as_of': _stamp(now), 'since': since, 'project': project,
            'dates_rule': DATES_RULE,
            'projects': _projects(conn, now, names, with_text) if conn is not None else [],
            'jobs': _jobs(conn, names, with_text) if conn is not None else []}


def _stamp_or_none(text: object) -> str | None:
    """A stored stamp as it is; '' or malformed -> None (D12)."""
    return text if isinstance(text, str) and STAMP_TEXT.fullmatch(text) else None


def _names(conn: store.Connection) -> dict[int, str]:
    """Each session row's stored name; '' and none left out (D6)."""
    with store.classified(conn.path):
        rows = conn.execute('SELECT id, name FROM sessions').fetchall()
    return {row['id']: row['name'] for row in rows if row['name']}


def _projects(conn: store.Connection, now: datetime, names: Mapping[int, str], with_text: bool) -> list[dict]:
    """Every project by id (D8); state as `project --json` reads it, by the local day at the command's start."""
    counts = sessions_projects.progress(store.project_counts(conn))
    day = _today_start(now).date()
    found = []
    for row in store.projects(conn, True, ''):
        whole, phases, check = _project_view(row, counts, day)
        history = [{'at': _stamp_or_none(item['at']), 'by': item['by'],
                    **({'change': item['change']} if with_text else {})}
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
            shown.update(due_why=row['due_why'], docs=row['docs'])
        found.append(shown)
    return found


def _jobs(conn: store.Connection, names: Mapping[int, str], with_text: bool) -> list[dict]:
    """Every job the listings show, open or closed, any owner, by id (D9)."""
    with store.classified(conn.path):
        rows = conn.execute(_JOBS).fetchall()
        edges = conn.execute(_AFTER).fetchall()
        steps = conn.execute(_JOB_HISTORY).fetchall()
    ids = {row['id'] for row in rows}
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
            **({'note': step['note']} if with_text else {})})
    found = []
    for row in rows:
        shown = {
            'id': row['id'], 'handle': f"j{row['id']}", 'title': row['title'], 'origin': row['origin'],
            'stage': row['stage'], 'project': row['project'], 'phase': row['phase'],
            'owner': names.get(row['owner']) or row['owner_name'] or None,
            'counted': sessions_projects.is_counted(row['closed_how']),
            'created_at': _stamp_or_none(row['created_at']), 'stage_at': _stamp_or_none(row['stage_at']),
            'closed_at': _stamp_or_none(row['closed_at']), 'closed_how': row['closed_how'],
            'merged_into': merged.get(row['id']) if row['closed_how'] == 'merged' else None,  # reopened: none
            'after': after.get(row['id'], []), 'set_aside': _stamp_or_none(row['set_aside']),
            'waiting_on': [],  # D11: not built yet
            'history': history.get(row['id'], [])}
        if with_text:
            shown['text'] = store.sanitize(row['text'])
        found.append(shown)
    return found
