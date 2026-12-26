"""speed (j616): delivery time per finished job of this project, by week of landing, and where the wall time went:
waiting for the test turn, tests, review, set aside, rest. Design docs/2026-12-16-delivery-speed-command-design.md.
Gather (sessions.db, git, the test records, the token store) apart from compute (pure, on plain rows) apart from text.
Read-only: writes no store, database or record; unknown is None (shown '-'), never 0."""

from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
import statistics
import textwrap
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import git_start
import sessions_store as store
from sessions_base import DATABASE, MOVE_NOTE, STAMP_FORMAT, _parse_moment
from sessions_rename import testing_module
from sessions_tokens import JOBS_LAYOUT, StoreTooNew, _monday, agent_jobs, read_store, week_of
from sessions_tokens_jobs import project_key_of, working_project

REPORT_WEEKS = 4
LINE_CHARS = 100
TITLE_CHARS = 40
GIT_SECONDS = 60
PARTS = (('turnWait', 'Turn wait'), ('tests', 'Tests'), ('review', 'Review'), ('aside', 'Set aside'),
         ('rest', 'Rest'))
LANDING = re.compile(r'^j(\d+):|\(j(\d+)\)\s*$')  # `j12: ...` or `... (j12)`; \d+ whole, so j123 is never j12
REVIEW_WORD = re.compile(r'\breview', re.IGNORECASE)  # re-review too, never `preview`
MOVED = MOVE_NOTE.partition('{')[0]  # how a move's history row starts, after any prefix
DOCS = 'docs/'  # a commit touching only these is no landing

Interval = tuple[float, float]


# -- intervals

def union(intervals: Iterable[Interval]) -> list[Interval]:
    """Sorted, overlapping or touching ones merged, empty ones dropped."""
    merged: list[Interval] = []
    for begin, end in sorted(interval for interval in intervals if interval[1] > interval[0]):
        if merged and begin <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((begin, end))
    return merged


def covered(intervals: Iterable[Interval]) -> float:
    """Seconds inside any of them: overlaps once."""
    return sum(end - begin for begin, end in union(intervals))


def _clipped(intervals: Iterable[Interval], begin: float, end: float) -> list[Interval]:
    return [(max(low, begin), min(high, end)) for low, high in intervals if high > begin and low < end]


def without(intervals: Iterable[Interval], away: Iterable[Interval]) -> list[Interval]:
    """What of `intervals` lies outside `away`."""
    left = union(intervals)
    for begin, end in union(away):
        left = [piece for low, high in left for piece in ((low, min(high, begin)), (max(low, end), high))
                if piece[1] > piece[0]]
    return left


# -- compute

def _week(moment: datetime) -> str:
    return week_of(moment.astimezone().date())


def _pickups(currents: Iterable[Mapping]) -> tuple[dict[int, datetime], dict[int, list[Interval]]]:
    """Per job: when a session first made it its current job, and the times since then its owner had another current."""
    first: dict[int, datetime] = {}
    by_owner: dict[int, list[Mapping]] = {}
    for row in sorted(currents, key=lambda row: row['at']):  # stable: one second's rows in the order written
        first.setdefault(row['job'], row['at'])
        if row['owner'] is not None:
            by_owner.setdefault(row['owner'], []).append(row)
    aside: dict[int, list[Interval]] = {}
    for rows in by_owner.values():
        seen: set[int] = set()
        for row, end in zip(rows, [row['at'].timestamp() for row in rows[1:]] + [math.inf]):
            for other in seen - {row['job']}:
                aside.setdefault(other, []).append((row['at'].timestamp(), end))
            seen.add(row['job'])
    return first, aside


def _landings(commits: Iterable[Mapping]) -> dict[int, datetime]:
    """Per job: its newest commit changing a path outside docs/."""
    found: dict[int, datetime] = {}
    for row in commits:
        match = LANDING.search(row['subject'])
        if match and any(not path.startswith(DOCS) for path in row['paths']):
            number = int(match[1] or match[2])
            if number not in found or row['time'] > found[number]:
                found[number] = row['time']
    return found


def _spans(records: Iterable[Mapping] | None, sessions: set[str], begin: float, end: float,
           aside: list[Interval]) -> list[Interval] | None:
    """The owner session's records inside the job's time, not those made while it worked on another job."""
    if records is None:
        return None
    mine = [(row['time'].timestamp(), row['time'].timestamp() + row['seconds']) for row in records
            if row['session'] in sessions]
    return without(_clipped(mine, begin, end), aside)


def _entry(job: Mapping, begin: datetime, landing: datetime, rows: Mapping, first_wait: datetime | None,
           away: list[Interval]) -> dict:
    low, high = begin.timestamp(), landing.timestamp()
    sessions, name = set(job['sessions']), f"j{job['id']}"
    aside = _clipped(away, low, high)
    reviews = None if rows['reviews'] is None else _clipped(
        [(row['first'].timestamp(), row['last'].timestamp()) for row in rows['reviews']
         if row['job'] == name and REVIEW_WORD.search(row['description'] or '')], low, high)
    waited = first_wait is not None and landing >= first_wait  # before the first record its wait sits in rest
    entry: dict[str, Any] = {'id': job['id'], 'job': name, 'title': job['title'], 'week': _week(landing),
                             'start': begin, 'landing': landing, 'wallSeconds': round(high - low, 1)}
    known: list[Interval] = []
    for part, found in (('turnWait', _spans(rows['waits'], sessions, low, high, aside) if waited else None),
                        ('tests', _spans(rows['runs'], sessions, low, high, aside)), ('review', reviews),
                        ('aside', aside)):
        if found is None:
            entry[f'{part}Seconds'] = None
            continue
        before = covered(known)
        known += found
        entry[f'{part}Seconds'] = round(covered(known) - before, 1)  # first match: what came before keeps it
    entry['restSeconds'] = round(high - low - covered(known), 1)
    return entry


def _percentile(values: list[float], fraction: float) -> float | None:
    """Linear between the nearest ranks; one value: itself."""
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _week_row(label: str, entries: list[dict]) -> dict:
    walls = [entry['wallSeconds'] for entry in entries]
    row: dict[str, Any] = {'week': label, 'jobs': len(entries), 'wallMedianSeconds': _median(walls),
                           'wallP80Seconds': _percentile(walls, 0.8)}
    for part, _ in PARTS:
        row[f'{part}Share'] = _median([entry[f'{part}Seconds'] / entry['wallSeconds'] for entry in entries
                                       if entry[f'{part}Seconds'] is not None and entry['wallSeconds'] > 0])
    return row


def compute(rows: Mapping, now: datetime, weeks: int = REPORT_WEEKS) -> dict:
    """The report from plain rows: jobs [{id, title, closedAt, sessions}] (None: no database), currents [{job, owner,
    at}],
    commits [{subject, time, paths}] (None: no git), runs and waits [{session, time, seconds}] (None: no file),
    reviews [{job, description, first, last}] (None: no token store). Weeks: this one so far and weeks - 1 before."""
    current = _monday(now.astimezone().date())
    labels = [week_of(current - timedelta(weeks=back)) for back in range(max(1, weeks))]
    (starts, aside), landings = _pickups(rows['currents'] or []), _landings(rows['commits'] or [])
    first_wait = min((row['time'] for row in rows['waits']), default=None) if rows['waits'] is not None else None
    entries, left = [], {'noStart': 0, 'noLanding': 0}
    for job in rows['jobs'] or []:
        begin, landing = starts.get(job['id']), landings.get(job['id'])
        if begin is None or landing is None or landing < begin:
            moment = job['closedAt'] or landing  # left out: counted in the week it closed
            if moment is not None and _week(moment) in labels:
                left['noStart' if begin is None else 'noLanding'] += 1
            continue
        if _week(landing) in labels:
            entries.append(_entry(job, begin, landing, rows, first_wait, aside.get(job['id'], [])))
    entries.sort(key=lambda entry: (entry['landing'], entry['id']), reverse=True)
    return {'weeks': labels, 'weekRows': [_week_row(label, [entry for entry in entries if entry['week'] == label])
                                          for label in labels],
            'jobs': entries, 'leftOut': left,
            'sources': {'database': rows['jobs'] is not None, 'git': rows['commits'] is not None,
                        'runs': rows['runs'] is not None, 'waits': rows['waits'] is not None,
                        'tokenStore': rows['reviews'] is not None}}


def as_json(data: Any) -> Any:
    """ISO stamps for moments, the rest as is."""
    if isinstance(data, datetime):
        return data.astimezone(timezone.utc).strftime(STAMP_FORMAT)
    if isinstance(data, dict):
        return {key: as_json(value) for key, value in data.items()}
    if isinstance(data, list):
        return [as_json(value) for value in data]
    return data


# -- gather

def _current_rows(history: Iterable[tuple]) -> list[dict]:
    """(job, its owner now, stamp, note) rows in the order written -> the pickups. Rows before a job's last move were
    another session's: owner None, they tell its start only. The move's own `current` row is no pickup."""
    found: dict[int, list[dict]] = {}
    for number, owner, stamp, note in history:
        moment, mine = _parse_moment(stamp), found.setdefault(number, [])
        if moment is None:
            continue
        if note == store.CURRENT_NOTE:
            mine.append({'job': number, 'owner': owner, 'at': moment})
            continue
        if mine and mine[-1]['at'] == moment:
            mine.pop()
        for row in mine:
            row['owner'] = None
    return [row for mine in found.values() for row in mine]


def database_rows(project: Path) -> dict | None:
    """Done jobs with their owner's conversation ids (former ones too), and every time any job became its
    owner's current one (job_history keeps these; `starts` holds one day); None: no sessions.db."""
    path = project / DATABASE
    if not path.is_file():
        return None
    try:
        connection = store.connect(path, read_only=True)
    except store.StoreError:
        return None
    try:
        owners: dict[int, set[str]] = {}
        for session, conversation in [*connection.execute('SELECT id, conversation_id FROM sessions'),
                                      *connection.execute('SELECT session, conversation_id FROM former_ids')]:
            owners.setdefault(session, set()).add(conversation)
        jobs = [{'id': number, 'title': title, 'closedAt': _parse_moment(closed),
                 'sessions': sorted(owners.get(owner, ()))}
                for number, title, closed, owner in connection.execute(
                    "SELECT id, title, closed_at, owner FROM jobs "
                    f"WHERE closed_how = 'done' AND closed_at IS NOT NULL AND {store._VISIBLE_JOB}")]
        currents = _current_rows(tuple(row) for row in connection.execute(
            'SELECT job_history.job, jobs.owner, job_history.at, job_history.note FROM job_history JOIN jobs '
            'ON jobs.id = job_history.job WHERE job_history.note = ? OR instr(job_history.note, ?) > 0 '
            'ORDER BY job_history.rowid', (store.CURRENT_NOTE, MOVED)))
    except sqlite3.Error:
        return None
    finally:
        connection.close()
    return {'jobs': jobs, 'currents': currents}


def commit_rows(project: Path) -> list[dict] | None:
    """main's commits: subject, committer time, paths changed; None: no git or no main."""
    told = git_start.text(project, 'log', 'main', '--no-renames', '--format=%x1e%ct%x09%s', '--name-only', '--',
                          seconds=GIT_SECONDS)
    if told is None:
        return None
    rows = []
    for block in told.replace('\r\n', '\n').split('\x1e')[1:]:  # a message saved with CRLF: its subject ends in CR
        head, _, rest = block.partition('\n')
        stamp, _, subject = head.partition('\t')
        if stamp.isdigit():
            rows.append({'subject': subject, 'time': datetime.fromtimestamp(int(stamp), timezone.utc),
                         'paths': sorted(line for line in rest.splitlines() if line.strip())})
    return rows


def _jsonl(path: Path, marker: str = '') -> list[dict] | None:
    """The objects of a JSON-lines file holding `marker`, line by line (runs.jsonl is large); broken lines skipped.
    None: no file."""
    try:
        handle = open(path, encoding='utf-8', errors='replace')
    except OSError:
        return None
    found = []
    with handle:
        for line in handle:
            if marker not in line:
                continue  # skip the parse: most lines of a large file
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                found.append(value)
    return found


def _span_rows(values: Iterable[dict]) -> list[dict]:
    rows = []
    for value in values:
        who, seconds = value.get('who'), value.get('seconds')
        session = who.get('session') if isinstance(who, dict) else None
        moment = _parse_moment(value.get('time'))
        if isinstance(session, str) and moment is not None and isinstance(seconds, (int, float)) and \
                not isinstance(seconds, bool) and seconds >= 0:
            rows.append({'session': session, 'time': moment, 'seconds': seconds})
    return rows


def run_lines(folder: Path, marker: str = '') -> list[dict] | None:
    """runs.jsonl without the lines a Codex chat's sandbox wrote (testing_fold.MARK): their figures can be forged."""
    values = _jsonl(folder / 'runs.jsonl', marker)
    return None if values is None else [value for value in values if value.get('sandbox', False) is False]


def run_rows(folder: Path) -> list[dict] | None:
    """runs.jsonl's run lines (time = the run's start), by session."""
    values = run_lines(folder, '"run"')
    return None if values is None else _span_rows(value for value in values if value.get('kind') == 'run')


def wait_rows(folder: Path) -> list[dict] | None:
    """waits.jsonl (testing_waits): each wait for the test turn, by session."""
    values = _jsonl(folder / 'waits.jsonl')
    return None if values is None else _span_rows(values)


def record_folder(project: Path, env: Mapping[str, str]) -> Path | None:
    """testing.py's record folder for the project, by its own rules; None: testing.py not found or failing."""
    try:
        return Path(testing_module(env).record_dir(project, env))
    except Exception:  # noqa: BLE001  a report without test figures beats none
        return None


def _description(claude: Path, path: str) -> str:
    """The agent's .meta.json description, beside its transcript; '' when unreadable."""
    transcript = Path(claude, 'projects', *path.split('/'))
    try:
        meta = json.loads(transcript.with_name(transcript.stem + '.meta.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return ''
    description = meta.get('description') if isinstance(meta, dict) else None
    return description if isinstance(description, str) else ''


def review_rows(claude: Path, project: Path, wanted: set[str] | None = None) -> list[dict] | None:
    """The project's agent transcripts with a resolved job (in `wanted` when given): job, description, first and last
    call. None: no token store, unreadable, or one never scanned for jobs."""
    try:
        connection = read_store(claude)
    except (StoreTooNew, sqlite3.Error):
        return None
    if connection is None:
        return None
    rows = []
    try:
        if connection.execute('PRAGMA user_version').fetchone()[0] < JOBS_LAYOUT:
            return None
        key_wanted = project_key_of(project).casefold()  # Windows: the drive letter's case varies by client
        keys = [key for (key,) in connection.execute('SELECT DISTINCT project_key FROM agent_links')
                if key.casefold() == key_wanted]
        for key in keys:
            spans = {path: (first, last) for path, first, last in connection.execute(
                'SELECT path, MIN(first_at), MAX(last_at) FROM job_tokens WHERE project_key = ? GROUP BY path', (key,))}
            for path, (_, job) in agent_jobs(connection, key).items():
                first, last = spans.get(path, (None, None))
                if job and (wanted is None or job in wanted) and first is not None and last is not None:
                    rows.append({'job': job, 'description': _description(claude, path),
                                 'first': datetime.fromtimestamp(first, timezone.utc),
                                 'last': datetime.fromtimestamp(last, timezone.utc)})
    except sqlite3.Error:
        return None
    finally:
        connection.close()
    return rows


def speed_report(claude: Path, project: Path, env: Mapping[str, str], now: datetime, weeks: int) -> dict:
    database = database_rows(project)
    folder = record_folder(project, env)
    rows = {'jobs': None if database is None else database['jobs'],
            'currents': [] if database is None else database['currents'], 'commits': commit_rows(project),
            'runs': None if folder is None else run_rows(folder),
            'waits': None if folder is None else wait_rows(folder),
            'reviews': review_rows(claude, project, {f"j{job['id']}" for job in (database or {}).get('jobs', [])})}
    return {'project': project.as_posix(), **compute(rows, now, weeks)}


# -- text

def _wrapped(text: str) -> list[str]:
    return textwrap.wrap(text, width=LINE_CHARS, subsequent_indent='  ', break_on_hyphens=False) or ['']


def _duration(seconds: float | None) -> str:
    if seconds is None:
        return '-'
    if seconds < 90 * 60:
        return f'{seconds / 60:.0f}m'
    return f'{seconds / 3600:.1f}h' if seconds < 48 * 3600 else f'{seconds / 86400:.1f}d'


def _share(share: float | None) -> str:
    return '-' if share is None else f'{share:.0%}'


def _minutes(seconds: float | None) -> str:
    return '-' if seconds is None else f'{seconds / 60:,.0f}'


def _week_lines(data: dict) -> list[str]:
    lines = [f"  {'Week':<10}{'Jobs':>5}{'Wall median':>13}{'Wall 80%':>10}"
             + ''.join(f'{label:>11}' for _, label in PARTS)]
    for row in data['weekRows']:
        lines.append(f"  {row['week']:<10}{row['jobs']:>5}{_duration(row['wallMedianSeconds']):>13}"
                     f"{_duration(row['wallP80Seconds']):>10}"
                     + ''.join(f"{_share(row[f'{part}Share']):>11}" for part, _ in PARTS))
    return lines


def _job_lines(data: dict) -> list[str]:
    if not data['jobs']:
        return ['No finished job landed in these weeks.']
    lines = [f"  {'Job':<7}{'Title':<{TITLE_CHARS + 1}}{'Wall':>7}" + ''.join(f'{label:>11}' for _, label in PARTS)]
    for entry in data['jobs']:
        title = entry['title'] if len(entry['title']) <= TITLE_CHARS else entry['title'][:TITLE_CHARS - 1] + '…'
        lines.append(f"  {entry['job']:<7}{title:<{TITLE_CHARS + 1}}{_minutes(entry['wallSeconds']):>7}"
                     + ''.join(f"{_minutes(entry[f'{part}Seconds']):>11}" for part, _ in PARTS))
    return lines


def _notes(data: dict, jobs: bool) -> list[str]:
    sources = data['sources']
    unknown = ['turn wait for a job landed before the first wait record (its wait sits in rest)']
    if not sources['runs']:
        unknown.append('tests: no test record of this project')
    if not sources['tokenStore']:
        unknown.append('review: no token store with job figures (sessions.py tokens --update)')
    notes = ["Wall: from the first time the job was its session's current one to its last commit on main changing a "
             'path outside docs/ (subject `j<id>: ...` or `... (j<id>)`), committer time; whole clock, nights '
             'included.',
             'Parts in minutes.' if jobs else "Parts: the median share of wall over the week's jobs.",
             'Each minute counts once, first match: turn wait (waiting for the test turn), tests (test runs of the '
             "job owner's session), review (agents described as a review), set aside (another job was "
             "the session's current one), rest (building, landing, waiting for people, nights).",
             'Test minutes count for the job that was current then.',
             '- = not recorded: ' + '; '.join(unknown) + '.']
    if not sources['git']:
        notes.append('No git history of main here: no landing found.')
    return [line for note in notes for line in _wrapped(note)]


def _left_line(left: Mapping[str, int]) -> str:
    if not left['noStart'] and not left['noLanding']:
        return 'Left out: none.'
    return f"Left out: {left['noStart']:,} with no start recorded, {left['noLanding']:,} with no code landed."


def format_speed(data: dict, jobs: bool = False) -> list[str]:
    """The text view, prose within LINE_CHARS; the last line says what was left out."""
    project = data.get('project')
    head = f"Delivery time per finished job{f', {project}' if project else ''}: weeks {', '.join(data['weeks'])} "
    lines = _wrapped(head + '(week of landing), newest first.')
    if not data['sources']['database']:
        lines += _wrapped(f'No readable sessions database at {project}/{DATABASE.as_posix()}: no finished jobs.')
    lines += _job_lines(data) if jobs else _week_lines(data)
    return lines + [''] + _notes(data, jobs) + [_left_line(data['leftOut'])]


def run_speed(claude: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace,
              project: Path | None = None) -> int:
    """`speed [--weeks N] [--jobs] [--json]` or `speed --roles [--days N] [--json]`, for the working folder's project
    (a worktree's main tree)."""
    if getattr(args, 'roles', False):
        from sessions_speed_roles import run_speed_roles  # noqa: PLC0415  it imports this module
        return run_speed_roles(project or working_project(), env, now, args.days, args.json)
    data = speed_report(claude, project or working_project(), env, now, max(1, args.weeks or REPORT_WEEKS))
    if args.json:
        print(json.dumps(as_json(data), indent=2))
    else:
        print('\n'.join(format_speed(data, jobs=args.jobs)))
    return 0
