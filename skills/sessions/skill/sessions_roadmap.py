"""`roadmap`: the project's roadmap page, static, per project: the database's jobs and projects as `roadmap-data.js`
beside the page files (`skills/sessions/includes.json`). Reads only: data first, so a busy database leaves the old page
whole. Future = counts and order, never a predicted date."""
from __future__ import annotations

import contextlib
import os
import sqlite3
import tempfile
from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timedelta, tzinfo
from pathlib import Path

import sessions_projects
import sessions_store as store
from sessions_base import NOT_SET_UP, _parse_stamp, Refusal, ROADMAP_DATA_FILE as DATA_FILE, ROADMAP_FOLDER, _stamp
from sessions_board import _agents_running, _stuck_job_view, _stuck_on_name, _stuck_work
from sessions_pi_board import pi_snapshot
from sessions_coordination import Coordinator, project_coordinator
from sessions_directory import build_directory, Directory, find_caller
from sessions_files import data_script, _reading, _replace_with_retries, write_atomic
from sessions_progress import PlanProgress
from sessions_project_commands import _project_view

PAGE_FILES = ('index.html', 'style.css', 'app.js')
FONTS_DIR = 'fonts'
OVERVIEW = Path('docs') / 'project-overview.md'
SESSIONS_MAX = 8
CLOSED_SHOWN = timedelta(days=30)  # a closed project with no open job stays this long, then only counts as older


def page_folder() -> Path:
    return Path(__file__).resolve().parent / 'roadmap'


def _local_date(stamp: str, zone: tzinfo | None = None) -> str:
    """A UTC stamp's local date (`zone`: this machine's); text that is no stamp keeps its first ten characters."""
    moment = _parse_stamp(stamp)
    return moment.astimezone(zone).date().isoformat() if moment is not None else stamp[:10]


def _sessions(conn: store.Connection, directory: Directory) -> tuple[list[dict], int, int, int]:
    """Running sessions first, then any other with a status, each part newest status first, at most SESSIONS_MAX; and
    the running count, then agents and stuck over all of them, before that cap. An empty tab is no session, status or
    not (the board lists those apart)."""
    current = directory.aliases
    running = {row.session_id: row.record for row in directory.running if not row.empty}
    tabs = {row.session_id for row in directory.running if row.empty}
    statuses = store.statuses_with_conversation(conn)
    next_jobs = store.next_job_titles(conn)
    status_of = {current.get(row['conversation_id'], row['conversation_id']): row for row in statuses}  # newest wins
    next_of: dict[str, str] = {}
    for row in next_jobs:  # `statuses.next` is always '[]': next lines live in jobs.next_rank
        next_of.setdefault(current.get(row['conversation_id'], row['conversation_id']), row['title'])
    saved = {current.get(session, session): count for session, count in store.agents_counts(conn).items()}
    pi = pi_snapshot()  # j240: the Pi runs, read once
    found: list[tuple[bool, str, str, dict]] = []  # not running, when, name, the session's data
    for session in {*running, *status_of} - tabs:
        status = status_of.get(session)
        name = _stuck_on_name(directory, session)
        found.append((session not in running, status['at'] if status is not None else '', name,
                      {'name': name,
                       'doing': status['doing'] if status is not None else '',
                       'next': next_of.get(session, ''),
                       'stuck': status['stuck'] if status is not None else '',
                       'stuckOn': status['stuck_on'] if status is not None else None,
                       'agents': _agents_running(running.get(session), saved.get(session)) + pi.live(session)}))
    found.sort(key=lambda item: item[2])
    found.sort(key=lambda item: item[1], reverse=True)
    found.sort(key=lambda item: item[0])
    return ([item[3] for item in found[:SESSIONS_MAX]], len(running), sum(item[3]['agents'] for item in found),
            sum(bool(item[3]['stuck']) for item in found))


def _needs_you(conn: store.Connection, directory: Directory) -> int:
    """Open asks (no answer yet) of running sessions: a closed session's old ask is nobody's to answer now."""
    running = {row.session_id for row in directory.running if not row.empty}
    return sum(directory.aliases.get(session, session) in running for session in store.unanswered_ask_sessions(conn))


def _job_order(row: sqlite3.Row) -> tuple:
    """Done by when closed, then open by next rank, backlog order, id; no rank or order after those with one."""
    if row['closed_at']:
        return 0, row['closed_at'], row['id']
    return (1, row['next_rank'] is None, row['next_rank'] or 0, row['backlog_order'] is None,
            row['backlog_order'] or 0, row['id'])


def _job_data(row: sqlite3.Row, held: Mapping[int, list]) -> dict:
    return {'id': row['id'], 'title': row['title'], 'stage': row['stage'],
            'closed': _local_date(row['closed_at']) if row['closed_at'] else None,
            'planDone': row['plan_done'], 'planTotal': row['plan_total'],
            'model': row['model'], 'effort': row['effort'],
            'waitsOn': [edge['after'] for edge in held.get(row['id'], []) if edge['after'] is not None]}


def _jobs_data(rows: list, held: Mapping[int, list]) -> list[dict]:
    return [_job_data(row, held) for row in sorted(rows, key=_job_order)]


def _is_shown(project: sqlite3.Row, holding_open: set[int], now: datetime) -> bool:
    if project['closed_at'] is None or project['id'] in holding_open:
        return True
    closed = _parse_stamp(project['closed_at'])
    return closed is not None and closed >= now - CLOSED_SHOWN


def _groups(conn: store.Connection, jobs: list, now: datetime) -> tuple[list[dict], int]:
    """The projects shown, rank first (none last), then id, then the jobs linked to none; and how many closed projects
    are too old to show, whose jobs are left out too."""
    projects = store.projects(conn, closed=True, today=_stamp(now))
    counts = sessions_projects.progress(store.project_counts(conn))
    held = sessions_projects.held(store.after_edges(conn, for_display=True))
    holding_open = {row['project'] for row in jobs if row['closed_at'] is None and row['project'] is not None}
    shown = [row for row in projects if _is_shown(row, holding_open, now)]
    older = {row['id'] for row in projects} - {row['id'] for row in shown}
    linked: dict[int | None, list] = {}
    known = {row['id'] for row in shown}
    for row in jobs:
        if row['project'] not in older:
            linked.setdefault(row['project'] if row['project'] in known else None, []).append(row)
    today = now.astimezone().date()
    groups = []
    for row in sorted(shown, key=lambda item: (item['rank'] is None, item['rank'] or 0, item['id'])):
        whole, _, check = _project_view(row, counts, today)
        groups.append({'id': row['id'], 'name': row['name'], 'rank': row['rank'], 'due': row['due'],
                       'dateState': check.state, 'closedHow': row['closed_how'], 'open': whole.counted - whole.done,
                       'done': whole.done, 'jobs': _jobs_data(linked.get(row['id'], []), held)})
    loose = linked.get(None, [])
    if loose:
        done = sum(row['closed_how'] == 'done' for row in loose)  # `jobs` holds no dropped or merged one
        groups.append({'id': None, 'name': None, 'rank': None, 'due': None, 'dateState': None, 'closedHow': None,
                       'open': len(loose) - done, 'done': done, 'jobs': _jobs_data(loose, held)})
    return groups, len(older)


def _snapshot(conn: store.Connection | None, overview: str | None, name: str, directory: Directory,
              now: datetime, coordinator: Coordinator | None) -> tuple[dict, dict[int, str]]:
    """The page's data, `window.__ROADMAP__`. No database yet (None): nothing to draw but the name and overview.
    `needsYou` counts the board's Needs you items of running sessions: open asks, and stuck work past twice its age."""
    data: dict = {'name': name, 'generatedAt': _stamp(now), 'overview': overview, 'sessionCount': 0, 'agentsTotal': 0,
                  'stuckTotal': 0, 'sessions': [], 'needsYou': 0, 'waits': 0, 'days': {}, 'groups': [], 'olderProjects': 0}
    if conn is None:
        return data, {}
    data['sessions'], data['sessionCount'], data['agentsTotal'], data['stuckTotal'] = _sessions(conn, directory)
    data['waits'] = store.waits_count(conn)
    rows = store.jobs_not_dropped(conn)
    stuck = _stuck_work(coordinator, directory, {}, {row['id']: _stuck_job_view(row) for row in rows}, now)
    data['needsYou'] = _needs_you(conn, directory) + sum(item.needs_you for item in stuck)
    # Every done job, its project shown or not: the days are the project's whole history.
    days = Counter(_local_date(row['closed_at']) for row in rows if row['closed_how'] == 'done' and row['closed_at'])
    data['days'] = dict(sorted(days.items()))
    data['groups'], data['olderProjects'] = _groups(conn, rows, now)
    # Plan paths stay separate from the page, even while the snapshot is in memory.
    return data, {row['id']: row['plan_file'] for row in rows if row['plan_file'] and not row['closed_at']}


def _with_progress(data: dict, plans: dict[int, str], root: Path) -> dict:
    progress = PlanProgress(root)
    for group in data['groups']:
        for job in group['jobs']:
            plan = plans.get(job['id'])
            if plan:
                job['planDone'] = progress.done(plan, job['planDone'], job['planTotal'], closed=False)
    return data


def roadmap_data(conn: store.Connection | None, overview: str | None, name: str, directory: Directory,
                 now: datetime, coordinator: Coordinator | None = None) -> dict:
    """Build the page data using a caller-owned connection."""
    data, plans = _snapshot(conn, overview, name, directory, now, coordinator)
    return _with_progress(data, plans, directory.root)


def _read_overview(project: Path) -> str | None:
    try:
        return (project / OVERVIEW).read_text(encoding='utf-8', errors='replace')
    except OSError:  # missing or unreadable alike: the page draws without it
        return None


def _write_bytes_atomic(target: Path, content: bytes) -> None:
    """`write_atomic` for bytes: a font is no text."""
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp = tempfile.mkstemp(prefix=target.name + '.', suffix='.tmp', dir=target.parent)
    try:
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(content)
        _replace_with_retries(temp, target)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp)


def _page_names(source: Path) -> list[Path]:
    """The page's files, relative to `source`; refused whole when one is missing, so nothing half copies."""
    missing = [name for name in PAGE_FILES if not (source / name).is_file()]
    if missing:
        raise Refusal(f"The roadmap page's files are not in {source} ({', '.join(missing)}): install Sinter again.")
    fonts = source / FONTS_DIR
    return [Path(name) for name in PAGE_FILES] + sorted(path.relative_to(source) for path in fonts.glob('*')
                                                        if path.is_file())


def _copy_page(source: Path, names: list[Path], target: Path) -> None:
    """The page's files as bytes, each only when it differs; fonts gone from `source` removed."""
    for name in names:
        content = (source / name).read_bytes()
        old = target / name
        if not old.is_file() or old.read_bytes() != content:
            _write_bytes_atomic(old, content)
    for path in (target / FONTS_DIR).glob('*'):
        if path.is_file() and path.relative_to(target) not in names:
            with contextlib.suppress(OSError):  # a browser may hold it: harmless, the next run tries again
                path.unlink()


def run_roadmap(root: Path, env: Mapping[str, str], now: datetime, source: Path | None = None) -> int:
    """`roadmap`: writes the page under the project's session folder and prints where. `source`: the page's files."""
    caller = find_caller(root, env)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    folder = source if source is not None else page_folder()
    names = _page_names(folder)  # before the database: a refusal upgrades nothing
    directory = build_directory(root, env, now, caller=caller)
    overview = _read_overview(caller.root)
    with _reading(caller.root) as conn:
        data, plans = _snapshot(conn, overview, caller.root.name or str(caller.root), directory, now,
                                project_coordinator(caller.root))
    # Release the SQLite read transaction before consulting any SDD workspace.
    data = _with_progress(data, plans, directory.root)
    target = caller.root / ROADMAP_FOLDER
    _copy_page(folder, names, target)
    write_atomic(target / DATA_FILE, data_script('__ROADMAP__', data))
    print(target / 'index.html')
    return 0
