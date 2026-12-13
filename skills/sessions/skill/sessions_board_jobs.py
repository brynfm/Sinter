"""Jobs and projects on the text and JSON boards."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from pathlib import Path

import sessions_projects
import sessions_store as store
from sessions_base import BOARD_CLOSED_MAX, _parse_stamp, _stamp
from sessions_files import SessionFile
from sessions_coordination import _today_start, _tomorrow
from sessions_directory import Directory, _owner_name
from sessions_project_commands import (
    _link_facts, _link_tags, _namer, _project_data, PROJECT_HISTORY_BOARD, _project_order, _project_text_line,
    _project_view)
from sessions_external import frame_external
from sessions_work import _job_line, _job_sender, _job_title, _job_waiting, sender_line
from sessions_stale import _reached_finish
from sessions_jobs import fact_tags
from sessions_progress import PlanProgress
from sessions_board_outside import pi_tip_lines

_BoardReader = Callable[[Path], AbstractContextManager[store.Connection | None]]


def board_job_rows(project: Path, now: datetime, directory: Directory,
                   _reading: _BoardReader) -> tuple[list, list[str]]:
    """The text board's jobs and Pi commit lines share the same read."""
    with _reading(project) as conn:
        if conn is None:
            return [], []
        today = _stamp(_today_start(now))
        rows, _ = store.board_jobs(conn, today, BOARD_CLOSED_MAX)
        return rows, pi_tip_lines(conn, directory.pi_sessions, rows, today, _stamp(_tomorrow(now)))


BOARD_STAGES = tuple(reversed(store.STAGES[1:-1]))  # the Jobs block's order: furthest first, gates to spec


def board_jobs_lines(root: Path, project: Path, directory: Directory, files: Mapping[str, SessionFile],
                     now: datetime, rows: Sequence, _reading: _BoardReader) -> list[str]:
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


def _publishable_job(row) -> bool:
    """Only complete writer states may supply job content. A clearance never grants work."""
    when, by = row['cleared_at'], row['cleared_by']
    if row['origin'] != 'external':
        return row['origin'] in ('handover', 'queued', 'request', 'log', 'next') and when is None and by is None
    stamp = _parse_stamp(when) if by == 'coordinator' and isinstance(when, str) and len(when) == 20 else None
    return stamp is not None and _stamp(stamp) == when


def board_jobs_data(root: Path, project: Path, directory: Directory, files: Mapping[str, SessionFile],
                    now: datetime, _reading: _BoardReader) -> tuple[list[dict] | None, list[dict]]:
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
