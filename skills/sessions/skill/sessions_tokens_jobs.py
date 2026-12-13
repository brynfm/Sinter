"""tokens --jobs (j71): tokens per finished job. Figures from the token store's job rows (sessions_tokens.job_rows),
titles and closing times from the project's sessions.db. Kind from the title at report time, never stored; per job,
per kind per week, `look:` flags against the kind's median. Spec docs/2026-11-12-tokens-per-job-spec.md items 7-8.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import os
import re
import sqlite3
import statistics
import textwrap
from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path, PurePath

import sessions_store as store
from sessions_base import DATABASE, _parse_moment
from sessions_files import project_root
from sessions_tokens import (BACKFILL_WEEKS, INPUT_EQUIVALENT_WEIGHTS, job_rows, jobless_transcripts, _millions,
                             _monday, NO_TRANSCRIPTS, read_store, _share_percent, _thousands, week_of)
from sessions_tokens_read import JOB_COUNTS

REPORT_WEEKS = 2  # `tokens --jobs` window by default, and the plain view's jobs line
# Kind of job (spec item 7): first match wins, review before fix; then plan (a plan file or total), else build.
KINDS = (('review', re.compile(r'\b(re-?review|review|audit|security)\b', re.IGNORECASE)),
         ('fix', re.compile(r'\bfix(es|ed)?\b', re.IGNORECASE)),
         ('research', re.compile(r'\b(study|research|check|look into|investigate)\b', re.IGNORECASE)))
INPUT_FLAG_TIMES = 2  # look: input-equivalent over this many times its kind's median in the window...
INPUT_FLAG_JOBS = 3  # ...once the kind has this many jobs there, overlapped ones left out
OVERLAP_START_MINUTES = 10  # ~: two jobs' first calls on one transcript at most this far apart, the first running on
SMALL_TOKENS = 100_000  # below it a figure shows in thousands (`55k`), so a small job never reads 0.0M
REREADS_FLAG = 5  # look: rereads over this
THINKING_FLAG = 0.7  # look: thinking share of output over this
LINE_CHARS = 100
TITLE_CHARS = 31
TOOLS_SHOWN = 4
INDENT = ' ' * 8


def job_kind(title: str, plan_file: str | None, plan_total: int | None) -> str:
    """review, fix, research (from the title), plan (a plan file or total set), else build."""
    for kind, pattern in KINDS:
        if pattern.search(title or ''):
            return kind
    return 'plan' if plan_file or plan_total is not None else 'build'


def project_key_of(root: PurePath) -> str:
    """The folder under {claude}/projects Claude Code keeps a project's transcripts in: its path with every character
    but a letter or digit as '-' (C:/Dev/Sinter -> C--Dev-Sinter)."""
    return re.sub(r'[^A-Za-z0-9]', '-', str(root))


def main_tree(root: Path) -> Path:
    """A linked worktree's main tree (its `.git` file's gitdir, that folder's commondir: the main `.git`), where its
    sessions live; any other folder as given."""
    try:
        line = (root / '.git').read_text(encoding='utf-8').strip() if (root / '.git').is_file() else ''
        if not line.startswith('gitdir:'):
            return root
        admin = root / line.removeprefix('gitdir:').strip()  # absolute, or relative to the worktree
        common = Path(os.path.normpath(admin / (admin / 'commondir').read_text(encoding='utf-8').strip()))
    except OSError:
        return root  # no commondir: a submodule's or a repository's own gitdir
    return common.parent if common.name == '.git' else root


def working_project() -> Path:
    """The working folder's project: its root, a worktree's main tree."""
    return main_tree(project_root(Path.cwd()))


def _same_key(stored: str, wanted: str) -> bool:
    return os.path.normcase(stored) == os.path.normcase(wanted)  # Windows: the drive letter's case varies by client


def finished_jobs(project: Path) -> list[dict] | None:
    """The project's done jobs (id, title, closed_at, plan_file, plan_total); None: no sessions.db or unreadable."""
    path = project / DATABASE
    if not path.is_file():
        return None
    try:
        connection = store.connect(path, read_only=True)
    except store.StoreError:
        return None
    try:
        return [dict(row) for row in connection.execute(
            "SELECT id, title, origin, closed_at, plan_file, plan_total FROM jobs "  # origin: the store cleans the title
            f"WHERE closed_how = 'done' AND closed_at IS NOT NULL AND {store._VISIBLE_JOB}")]
    except sqlite3.Error:
        return None  # a database never filled or older than plan columns: no jobs to name
    finally:
        connection.close()


def _merged(rows: Iterable[dict]) -> dict[str, dict]:
    """job_rows' rows per job: one project under two keys (a drive letter's case) summed."""
    by_job: dict[str, dict] = {}
    for row in rows:
        mine = by_job.get(row['job'])
        if mine is None:
            by_job[row['job']] = {**row, 'tools': dict(row['tools']), 'spans': list(row['spans'])}
            continue
        for name in (*JOB_COUNTS, 'rereads', 'agents', 'input_equivalent'):
            mine[name] += row[name]
        for category, tokens in row['tools'].items():
            mine['tools'][category] = mine['tools'].get(category, 0) + tokens
        mine['spans'] += row['spans']
    return by_job


def overlapped(rows: Iterable[dict]) -> set[str]:
    """Jobs run together: on a session transcript, two jobs whose first calls there are at most OVERLAP_START_MINUTES
    apart, the earlier's last call there after the later's first. Back to back (one ended, the next began) or coming
    back to a job later (a coordinator returns to its jobs all day) is no overlap; none ('') is no job. First call,
    not the go event: the store keeps no go time. A job resumed later on one transcript keeps a late last call there,
    so stays marked: exact needs per-run spans (ledger ruling)."""
    spans: dict[str, list[tuple[str, float, float]]] = {}
    for row in rows:
        if row['job']:
            for path, first, last in row['spans']:
                spans.setdefault(path, []).append((row['job'], first, last))
    found: set[str] = set()
    for jobs in spans.values():
        for index, (job, first, last) in enumerate(jobs):
            for other, start, end in jobs[index + 1:]:
                earlier_last, later_first = (last, start) if first <= start else (end, first)
                if other != job and abs(first - start) <= OVERLAP_START_MINUTES * 60 and earlier_last > later_first:
                    found |= {job, other}
    return found


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _entry(job: dict, row: dict, week: str, overlap: bool) -> dict:
    output, thought = row['output'], row['thinking'] + row['thinking_estimated']
    raw_input = row['uncached'] + row['cache_write'] + row['cache_read']  # unweighted, as the tool tokens
    return {'id': job['id'], 'job': f"j{job['id']}",
            'kind': job_kind(job['title'], job['plan_file'], job['plan_total']), 'title': job['title'],
            'closedAt': job['closed_at'], 'week': week,
            'inputEquivalent': row['input_equivalent'], 'calls': row['calls'], 'uncached': row['uncached'],
            'cacheWrite': row['cache_write'], 'cacheRead': row['cache_read'], 'output': output,
            'thinking': row['thinking'], 'thinkingEstimated': row['thinking_estimated'],
            'thinkingShare': thought / output if output else None, 'agents': row['agents'], 'reads': row['reads'],
            'rereads': row['rereads'], 'overlap': overlap, 'flags': [],
            'tools': [{'name': name, 'tokens': tokens, 'share': tokens / raw_input if raw_input else None}
                      for name, tokens in sorted(row['tools'].items(), key=lambda item: (-item[1], item[0]))]}


def _flags(entry: dict, median: float | None, jobs: int) -> list[dict]:
    flags = []
    if not entry['overlap'] and median and jobs >= INPUT_FLAG_JOBS and \
            entry['inputEquivalent'] > INPUT_FLAG_TIMES * median:
        flags.append({'flag': 'input', 'value': entry['inputEquivalent'] / median})
    if entry['rereads'] > REREADS_FLAG:
        flags.append({'flag': 'rereads', 'value': entry['rereads']})
    if entry['thinkingShare'] is not None and entry['thinkingShare'] > THINKING_FLAG:
        flags.append({'flag': 'thinking', 'value': entry['thinkingShare']})
    return flags


def _kind_weeks(entries: list[dict], labels: list[str]) -> list[dict]:
    """Per shown week (newest first), per kind: its jobs, medians over those not overlapped, and the change of the
    median input-equivalent against the week before (labels' last: before the window, for that only)."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for entry in entries:
        groups.setdefault((entry['week'], entry['kind']), []).append(entry)
    rows = []
    for index, label in enumerate(labels[:-1]):
        for kind in sorted({kind for week, kind in groups if week == label}):
            mine = groups[(label, kind)]
            basis = [entry for entry in mine if not entry['overlap']]
            median = _median([entry['inputEquivalent'] for entry in basis])
            before = _median([entry['inputEquivalent'] for entry in groups.get((labels[index + 1], kind), [])
                              if not entry['overlap']])
            rows.append({'week': label, 'kind': kind, 'jobs': len(mine), 'overlapped': len(mine) - len(basis),
                         'medianInputEquivalent': median,
                         'medianThinkingShare': _median([entry['thinkingShare'] for entry in basis
                                                         if entry['thinkingShare'] is not None]),
                         'medianRereads': _median([entry['rereads'] for entry in basis]),
                         'priorMedianInputEquivalent': before,
                         'change': median / before - 1 if median is not None and before else None})
    return rows


def report_data(rows: list[dict], finished: list[dict] | None, jobless: int, now: datetime, weeks: int) -> dict:
    """The report from one project's job rows and done jobs: jobs closed in the window's weeks (this one so far and
    the weeks - 1 before), newest first; a job's figures are all its calls, any week."""
    by_job = _merged(rows)
    overlap = overlapped(by_job.values())
    current = _monday(now.astimezone().date())
    labels = [week_of(current - timedelta(weeks=back)) for back in range(max(1, weeks) + 1)]
    shown_weeks = labels[:-1]
    entries, missing = [], 0
    for job in finished or []:
        moment = _parse_moment(job['closed_at'])
        week = week_of(moment.astimezone().date()) if moment is not None else ''
        if week not in labels:
            continue
        row = by_job.get(f"j{job['id']}")
        if row is None:
            missing += week in shown_weeks
            continue
        entries.append((moment, _entry(job, row, week, f"j{job['id']}" in overlap)))
    entries.sort(key=lambda pair: (pair[0], pair[1]['id']), reverse=True)
    every = [entry for _, entry in entries]
    shown = [entry for entry in every if entry['week'] in shown_weeks]
    basis: dict[str, list[float]] = {}
    for entry in shown:
        if not entry['overlap']:
            basis.setdefault(entry['kind'], []).append(entry['inputEquivalent'])
    for entry in shown:
        entry['flags'] = _flags(entry, _median(basis.get(entry['kind'], [])), len(basis.get(entry['kind'], [])))
    none = by_job.get('', {}).get('input_equivalent', 0)
    whole = sum(row['input_equivalent'] for row in by_job.values())
    thought = sum(entry['thinking'] + entry['thinkingEstimated'] for entry in shown)
    return {'weeks': shown_weeks, 'hasJobRows': any(job for job in by_job), 'database': finished is not None,
            'jobs': shown, 'kinds': _kind_weeks(every, labels),
            'medianInputEquivalent': _median([entry['inputEquivalent'] for entry in shown if not entry['overlap']]),
            'none': {'inputEquivalent': none, 'share': none / whole if whole else None},
            'estimatedThinkingShare': sum(entry['thinkingEstimated'] for entry in shown) / thought if thought else None,
            'joblessTranscripts': jobless, 'withoutFigures': missing,
            'flags': sum(len(entry['flags']) for entry in shown)}


def job_report(claude: Path, project: Path | None, now: datetime, weeks: int = REPORT_WEEKS) -> dict | None:
    """The report for the project rooted at `project` (None: the working folder's), from the store, never a scan.
    None before the first scan. StoreTooNew: a newer layout."""
    connection = read_store(claude)
    if connection is None:
        return None
    project = project or working_project()
    wanted = project_key_of(project)
    try:
        stored = {path.split('/', 1)[0] for (path,) in connection.execute('SELECT path FROM transcripts')}
        keys = sorted(key for key in stored if _same_key(key, wanted))
        rows = [row for key in keys for row in job_rows(connection, key)]
        jobless = sum(jobless_transcripts(connection, key) for key in keys)
    except sqlite3.OperationalError:
        return None  # the file there, its tables not yet: a first scan just began
    finally:
        connection.close()
    data = report_data(rows, finished_jobs(project), jobless, now, weeks)
    return {'project': project.as_posix(), 'projectKeys': keys, **data}


def _amount(tokens: float) -> str:
    return f'{_millions(tokens)}M' if tokens >= SMALL_TOKENS else _thousands(tokens)


def _wrapped(text: str, indent: str = '  ') -> list[str]:
    return textwrap.wrap(text, width=LINE_CHARS, subsequent_indent=indent, break_on_hyphens=False) or ['']


def _flag_text(flag: dict, kind: str) -> str:
    if flag['flag'] == 'input':
        return f"input {flag['value']:.1f}x the {kind} median"
    if flag['flag'] == 'rereads':
        return f"{flag['value']:,} rereads"
    return f"thinking {_share_percent(flag['value'])}"


def _job_lines(entry: dict) -> list[str]:
    think = _share_percent(entry['thinkingShare'])
    if entry['thinkingEstimated'] and entry['thinkingShare'] is not None:
        think = '≈' + think
    title = entry['title'] if len(entry['title']) <= TITLE_CHARS else entry['title'][:TITLE_CHARS - 1] + '…'
    lines = [f"{'~' if entry['overlap'] else ' '}{entry['job']:<7}{entry['kind']:<9}{title:<32}"
             f"{_amount(entry['inputEquivalent']):>8}{_thousands(entry['output']):>8}{think:>7}"
             f"{entry['agents']:>8,}{entry['rereads']:>9,}".rstrip()]
    tools = ' · '.join(f"{tool['name'].removeprefix('tool:')} {_share_percent(tool['share'])}"
                       for tool in entry['tools'][:TOOLS_SHOWN])
    if tools:
        lines += _wrapped(f'{INDENT}tools: {tools}', INDENT)
    if entry['flags']:
        lines += _wrapped(f"{INDENT}look: " + '; '.join(_flag_text(flag, entry['kind']) for flag in entry['flags']),
                          INDENT)
    return lines


def _kind_line(row: dict) -> str:
    jobs = f"{row['jobs']}" + (f" ~{row['overlapped']}" if row['overlapped'] else '')
    median = row['medianInputEquivalent']
    rereads = row['medianRereads']
    change = '-' if row['change'] is None else f"{row['change']:+.0%}"
    return (f"  {row['week']:<10}{row['kind']:<10}{jobs:>8}{'-' if median is None else _amount(median):>13}"
            f"{_share_percent(row['medianThinkingShare']):>11}{'-' if rereads is None else f'{rereads:g}':>13}"
            f"  {change}")


def _footnotes(data: dict) -> list[str]:
    weights = ', '.join(f'{name} {weight:g}' for name, weight in INPUT_EQUIVALENT_WEIGHTS.items())
    none = data['none']
    jobless = data['joblessTranscripts']
    notes = [f"In-eq: input-equivalent tokens ({weights}), the session's and its agents' calls, any week. Out "
             'includes thinking; Think = thinking share of output; Rereads = Read calls of a range already read.',
             "tools: a tool's results as a share of the job's input, unweighted (a cache read counts whole), summed "
             'over every call they stayed in context.',
             f'~ = started within {OVERLAP_START_MINUTES} min of another job on one transcript (first calls) while '
             'that one still ran: left out of the medians and the input flag.',
             f"look: input over {INPUT_FLAG_TIMES}x its kind's median (at least {INPUT_FLAG_JOBS} jobs of the kind), "
             f'over {REREADS_FLAG} rereads, thinking over {_share_percent(THINKING_FLAG)}.',
             f"none (no job current): {_amount(none['inputEquivalent'])} input-equivalent, "
             f"{_share_percent(none['share'])} of this project's job figures.",
             f"Thinking marked ≈ is estimated from its text: {_share_percent(data['estimatedThinkingShare'])} of the "
             'thinking shown.',
             'Rereads count Read calls only: files read through Bash are not counted.',
             'Not seen: a current job the coordinator mod set without a sessions.py call; `job new` (its id is only '
             'in the answer); the job a close or `backlog done` made current when that answer was cut or reworded. A '
             'new transcript after /clear counts as none until its next job event.',
             f"{jobless:,} transcript{'s have' if jobless != 1 else ' has'} no job figures: read before job "
             f'attribution, older than {BACKFILL_WEEKS} weeks or gone.']
    if data['withoutFigures']:
        count = data['withoutFigures']
        notes.append(f"{count:,} finished job{'s have' if count != 1 else ' has'} no token figures: no stored call "
                     'of this project ran while it was current (set by the coordinator mod or `job new` only, its '
                     f'transcripts older than {BACKFILL_WEEKS} weeks or gone).')
    if len(data['weeks']) > BACKFILL_WEEKS:
        notes.append(f'Weeks more than {BACKFILL_WEEKS} back may be partial: transcripts already older than that '
                     'when job figures began have none.')
    return [line for note in notes for line in _wrapped(note)]


def format_job_report(data: dict | None) -> list[str]:
    """The text view, lines within LINE_CHARS."""
    if data is None:
        return [NO_TRANSCRIPTS]
    lines = _wrapped(f"Tokens per finished job, {data['project']}: weeks {', '.join(data['weeks'])}, newest first.")
    if not data['hasJobRows']:
        lines.append('No job figures for this project yet.')
    elif not data['database']:
        lines += _wrapped(f"No readable sessions database at {data['project']}/{DATABASE.as_posix()}: no finished "
                          'jobs to name.')
    elif not data['jobs']:
        lines.append('No finished job with token figures in these weeks.')
    else:
        lines.append(f"{'':1}{'Job':<7}{'Kind':<9}{'Title':<32}{'In-eq':>8}{'Out':>8}{'Think':>7}{'Agents':>8}"
                     f"{'Rereads':>9}")
        for entry in data['jobs']:
            lines += _job_lines(entry)
        lines += ['', f"  {'Week':<10}{'Kind':<10}{'Jobs':>8}{'Med in-eq':>13}{'Med think':>11}{'Med rereads':>13}"
                      '  In-eq vs week before']
        lines += [_kind_line(row) for row in data['kinds']]
    return lines + [''] + _footnotes(data)


def jobs_line(data: dict | None) -> str:
    """The plain view's one line on jobs; '' while the project has no job rows."""
    if not data or not data['hasJobRows']:
        return ''
    median = data['medianInputEquivalent']
    return (f"Jobs done, last {len(data['weeks'])} weeks: {len(data['jobs']):,}, median input-equivalent "
            f"{'-' if median is None else _amount(median)}, look: {data['flags']:,} "
            '(sessions.py tokens --jobs).')
