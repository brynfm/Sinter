"""tokens --jobs (j71 Task B, spec items 7-8): tokens per finished job, from a synthetic token store and sessions.db in
tmp_path. The scan itself: test_tokens_jobs.py."""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import PurePosixPath, PureWindowsPath

import pytest

import sessions_store as sstore
import sessions_tokens as store
import sessions_tokens_jobs as report
from sessions_tokens_read import JOB_COUNTS, JOB_VERSION

NOW = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)  # a Thursday: this week 2026-W46, last week W45
THIS_WEEK, LAST_WEEK, WEEK_BEFORE = '2026-11-10T12:00:00Z', '2026-11-04T12:00:00Z', '2026-10-28T12:00:00Z'
M = 1_000_000
HOUR = 3600


def project_of(tmp_path):
    return tmp_path / 'work' / 'demo'


def key_of(tmp_path):
    return report.project_key_of(project_of(tmp_path))


def claude_of(tmp_path):
    return tmp_path / 'claude'


def done(number, title, closed_at=THIS_WEEK, how='done', plan_file=None, plan_total=None):
    return number, title, closed_at, how, plan_file, plan_total


def database(tmp_path, jobs):
    """The project's sessions.db holding jobs (id, title, closed_at, closed_how, plan_file, plan_total); a .git
    marks the folder a project root."""
    (project_of(tmp_path) / '.git').mkdir(parents=True, exist_ok=True)
    conn = sstore.connect(project_of(tmp_path) / '.claude' / 'session-roles' / 'sessions.db')
    sstore.begin_write(conn)
    sstore.create(conn)
    for number, title, closed_at, how, plan_file, plan_total in jobs:
        conn.execute("INSERT INTO jobs (id, owner, title, text, origin, created_at, closed_at, closed_how, plan_file, "
                     "plan_total) VALUES (?, 1, ?, '', 'request', '2026-10-01T00:00:00Z', ?, ?, ?, ?)",
                     (number, title, closed_at, how, plan_file, plan_total))
    sstore.commit(conn)
    conn.close()


def call(session, job, span=(0, 10), day='2026-11-10', key=None, **figures):
    return session, job, span, day, key, figures


def hour(number):
    """A minute of calls `number` hours in: far from another job's start, so no overlap mark."""
    return number * HOUR, number * HOUR + 60


def tokens_db(tmp_path, calls=(), reads=(), tools=(), transcripts=(), bucket=False):
    """The token store: job_tokens rows (call()), job_reads (session, job, count), job_tool_tokens (session, job,
    category, tokens), transcripts (session, job_version); bucket: one buckets row, so the plain view has a week."""
    claude, own = claude_of(tmp_path), key_of(tmp_path)
    connection = store.open_store(claude)
    try:
        for session, job, (first_at, last_at), day, key, figures in calls:
            key = key or own
            connection.execute(
                f"INSERT INTO job_tokens (path, project_key, job, day, {', '.join(JOB_COUNTS)}, first_at, last_at) "
                f"VALUES (?, ?, ?, ?, {', '.join('?' * len(JOB_COUNTS))}, ?, ?)",
                (f'{key}/{session}.jsonl', key, job, day, *[figures.get(name, 0) for name in JOB_COUNTS],
                 first_at, last_at))
            connection.execute("INSERT OR IGNORE INTO transcripts (path, version, offset, size, mtime, state, "
                               "job_version) VALUES (?, 4, 0, 0, 0, '{}', ?)", (f'{key}/{session}.jsonl', JOB_VERSION))
        for session, job, count in reads:
            connection.execute("INSERT INTO job_reads VALUES (?, ?, ?, 0, 'a.py', '', ?)",
                               (f'{own}/{session}.jsonl', own, job, count))
        for session, job, category, amount in tools:
            connection.execute("INSERT INTO job_tool_tokens VALUES (?, ?, ?, '2026-11-10', ?, ?)",
                               (f'{own}/{session}.jsonl', own, job, category, amount))
        for session, job_version in transcripts:
            connection.execute("INSERT OR REPLACE INTO transcripts (path, version, offset, size, mtime, state, "
                               "job_version) VALUES (?, 4, 0, 0, 0, '{}', ?)", (f'{own}/{session}.jsonl', job_version))
        if bucket:
            connection.execute("INSERT INTO buckets (path, day, project, kind, model, effort, calls, uncached, "
                               "cache_write, cache_read, output, compactions, compaction_pre, version) VALUES "
                               "(?, '2026-11-10', 'demo', 'main', 'claude-opus', 'high', 1, 10, 0, 0, 5, 0, 0, 4)",
                               (f'{own}/s1.jsonl',))
    finally:
        connection.close()


def build(tmp_path, weeks=report.REPORT_WEEKS):
    return report.job_report(claude_of(tmp_path), project_of(tmp_path), NOW, weeks)


def entries(data):
    return {entry['job']: entry for entry in data['jobs']}


def text(data):
    return '\n'.join(report.format_job_report(data))


def args(**given):
    values = dict(update=False, detach=False, if_older=None, quiet=False, weekly_checks=False, json=False, weeks=None,
                  project=None, no_update=True, jobs=False)
    return argparse.Namespace(**{**values, **given})


# -- kind (spec item 7)

def test_the_kind_rule_is_the_first_match_review_before_fix():
    cases = [('Security review of the guard', None, None, 'review'),
             ('Review fixes for the board', None, None, 'review'),
             ('Re-review the fix', None, None, 'review'), ('Audit the hooks', None, None, 'review'),
             ('fix the login', None, None, 'fix'), ('Fixes for the pane', None, None, 'fix'),
             ('Fixed the scan', None, None, 'fix'), ('Study the cache', None, None, 'research'),
             ('Look into the stall', None, None, 'research'), ('Check the gate', 'p.md', None, 'research'),
             ('Tokens per job', 'docs/plan.md', None, 'plan'), ('Tokens per job', None, 4, 'plan'),
             ('Tokens per job', None, None, 'build'), ('Prefix the line', None, None, 'build'),
             ('Reviewer page', None, None, 'build')]
    assert [report.job_kind(title, plan_file, total) for title, plan_file, total, _ in cases] == \
        [kind for *_, kind in cases]


# -- which jobs, which week (spec item 8)

def test_only_done_jobs_show_newest_first_in_the_week_they_closed(tmp_path):
    database(tmp_path, [done(1, 'One'), done(2, 'Two', '2026-11-11T09:00:00Z'), done(3, 'Dropped', how='dropped'),
                        done(4, 'Merged', how='merged'), done(5, 'Five', LAST_WEEK), done(6, 'Six', WEEK_BEFORE),
                        done(7, 'Seven', '2026-10-01T12:00:00Z')])
    tokens_db(tmp_path, calls=[call('s1', f'j{n}', uncached=M) for n in range(1, 8)]
              + [call('s1', 'j1', day='2026-10-20', uncached=M),  # an older day of j1: its total counts it
                 call('s9', 'j1', key='c--work-other', uncached=5 * M)])  # another project's j1: not this one
    data = build(tmp_path)
    assert data['weeks'] == ['2026-W46', '2026-W45']
    assert [entry['job'] for entry in data['jobs']] == ['j2', 'j1', 'j5']
    assert entries(data)['j5']['week'] == '2026-W45' and entries(data)['j1']['week'] == '2026-W46'
    assert entries(data)['j1']['inputEquivalent'] == 2 * M
    assert [entry['job'] for entry in build(tmp_path, weeks=1)['jobs']] == ['j2', 'j1']
    lines = report.format_job_report(data)
    assert [line[1:].split()[0] for line in lines if line[1:2] == 'j'] == ['j2', 'j1', 'j5']


# -- overlap

def test_two_jobs_started_close_together_on_one_transcript_are_marked(tmp_path):
    database(tmp_path, [done(n, f'Build {n}') for n in range(1, 7)])
    limit = report.OVERLAP_START_MINUTES * 60
    tokens_db(tmp_path, calls=[
        call('s1', '', (0, 99_999), uncached=M),  # none starts with everything: never an overlap
        call('s1', 'j1', (0, 400), uncached=10 * M), call('s1', 'j2', (180, 300), uncached=10 * M),  # 3 min apart
        call('s2', 'j3', (0, 3 * HOUR), uncached=M),  # j3 comes back to s2 after j4: no overlap
        call('s2', 'j4', (2 * HOUR, 2 * HOUR + 60), uncached=2 * M),
        call('s3', 'j5', (0, 10), uncached=2 * M),  # j1's start time on another transcript: no overlap
        call('s3', 'j6', (limit + 1, limit + 60), uncached=3 * M)])  # 10 min + 1 s after j5: no overlap
    data = build(tmp_path)
    assert {job: entry['overlap'] for job, entry in entries(data).items()} == \
        {'j1': True, 'j2': True, 'j3': False, 'j4': False, 'j5': False, 'j6': False}
    assert data['medianInputEquivalent'] == 2 * M  # 2.5 M with j1 and j2 in
    assert [entry['flags'] for entry in data['jobs']] == [[]] * 6  # j1: 5x the median, but marked
    kind = data['kinds'][0]
    assert (kind['kind'], kind['jobs'], kind['overlapped'], kind['medianInputEquivalent']) == ('build', 6, 2, 2 * M)
    lines = report.format_job_report(data)
    assert [line[:3] for line in lines if line[1:2] == 'j'] == [' j6', ' j5', ' j4', ' j3', '~j2', '~j1']


def test_a_job_started_on_the_limit_after_another_is_marked_on_any_transcript_it_shares(tmp_path):
    database(tmp_path, [done(n, f'Build {n}') for n in range(1, 4)])
    tokens_db(tmp_path, calls=[
        call('s1', 'j1', (0, 700), uncached=M), call('s1', 'j2', (report.OVERLAP_START_MINUTES * 60, HOUR), uncached=M),
        call('s2', 'j3', (0, 60), uncached=M), call('s4', 'j1', (5 * HOUR, 6 * HOUR), uncached=M)])
    assert {job: entry['overlap'] for job, entry in entries(build(tmp_path)).items()} == \
        {'j1': True, 'j2': True, 'j3': False}


# -- flags

def test_flags_fire_just_over_their_thresholds(tmp_path):
    database(tmp_path, [done(1, 'Build one'), done(2, 'Build two'), done(3, 'Build three'),
                        done(4, 'Fix one'), done(5, 'Fix two'), done(6, 'Fix three')])
    tokens_db(tmp_path, calls=[
        call('s1', 'j1', hour(0), uncached=M, output=100, thinking=70),  # 70%: not over
        call('s1', 'j2', hour(1), uncached=M, output=100, thinking=60, thinking_estimated=11),  # 71%
        call('s1', 'j3', hour(2), uncached=2 * M + 500, output=100),  # exactly 2x the build median
        call('s1', 'j4', hour(3), uncached=M), call('s1', 'j5', hour(4), uncached=M),
        call('s1', 'j6', hour(5), uncached=2 * M + 1)],  # just over 2x the fix median
        reads=[('s1', 'j1', 6), ('s1', 'j2', 7)])  # 5 rereads, 6 rereads
    found = {job: [(flag['flag'], flag['value']) for flag in entry['flags']]
             for job, entry in entries(build(tmp_path)).items()}
    assert found == {'j1': [], 'j2': [('rereads', 6), ('thinking', pytest.approx(0.71))], 'j3': [], 'j4': [], 'j5': [],
                     'j6': [('input', pytest.approx(2.000001))]}
    data = build(tmp_path)
    assert data['flags'] == 3
    assert entries(data)['j2']['thinkingShare'] == pytest.approx(0.71)
    shown = text(data)
    assert 'look: 6 rereads; thinking 71%' in shown and 'look: input 2.0x the fix median' in shown


def test_the_input_flag_needs_three_jobs_of_the_kind(tmp_path):
    database(tmp_path, [done(1, 'Build one'), done(2, 'Build two'), done(3, 'Fix it')])
    tokens_db(tmp_path, calls=[call('s1', 'j1', hour(0), uncached=M), call('s1', 'j2', hour(1), uncached=9 * M),
                               call('s1', 'j3', hour(2), uncached=M)])
    assert [entry['flags'] for entry in build(tmp_path)['jobs']] == [[], [], []]


# -- per kind per week

def test_the_kind_week_lines_compare_with_the_week_before(tmp_path):
    database(tmp_path, [done(1, 'Build a'), done(2, 'Build b', '2026-11-11T12:00:00Z'), done(3, 'Build c', LAST_WEEK),
                        done(4, 'Build d', WEEK_BEFORE), done(5, 'Fix a')])
    tokens_db(tmp_path, calls=[call('s1', 'j1', hour(0), uncached=M), call('s1', 'j2', hour(1), uncached=3 * M),
                               call('s1', 'j3', hour(2), uncached=M), call('s1', 'j4', hour(3), uncached=4 * M),
                               call('s1', 'j5', hour(4), uncached=M, output=10, thinking=5)],
              reads=[('s1', 'j1', 3), ('s1', 'j2', 4)])
    data = build(tmp_path)
    rows = [(row['week'], row['kind'], row['jobs'], row['medianInputEquivalent'], row['medianRereads'],
             row['change']) for row in data['kinds']]
    assert rows == [('2026-W46', 'build', 2, 2 * M, 2.5, pytest.approx(1.0)),
                    ('2026-W46', 'fix', 1, M + 50, 0, None),
                    ('2026-W45', 'build', 1, M, 0, pytest.approx(-0.75))]
    assert data['kinds'][1]['medianThinkingShare'] == 0.5
    shown = text(data)
    assert '+100%' in shown and '-75%' in shown and 'j4' not in shown


# -- footnotes

def test_the_footnotes_say_what_none_holds_estimates_and_jobless_transcripts(tmp_path):
    database(tmp_path, [done(1, 'Build one'), done(9, 'Never current')])
    tokens_db(tmp_path, calls=[call('s1', '', (0, 1), uncached=3 * M),
                               call('s1', 'j1', (2, 3), uncached=M - 500, output=100, thinking=30,
                                    thinking_estimated=10)],
              transcripts=[('s1', JOB_VERSION), ('old1', 0), ('old2', 0)])
    data = build(tmp_path)
    assert (data['none']['inputEquivalent'], data['none']['share']) == (3 * M, 0.75)
    assert data['estimatedThinkingShare'] == 0.25 and data['joblessTranscripts'] == 2 and data['withoutFigures'] == 1
    shown = ' '.join(text(data).split())
    for needle in ('none (no job current): 3.0M input-equivalent, 75% of', '≈40%',
                   'estimated from its text: 25% of the thinking shown', 'read through Bash are not counted',
                   'the coordinator mod set', '`job new` (its id is only in the answer)', 'after /clear counts as none',
                   "the session's and its agents' calls, any week", "share of the job's input, unweighted",
                   'set by the coordinator mod or `job new` only',
                   '2 transcripts have no job figures',
                   f'~ = started within {report.OVERLAP_START_MINUTES} min of another job on one transcript',
                   f'older than {store.BACKFILL_WEEKS} weeks', '1 finished job has no token figures',
                   'uncached 1, cache_write 1.25, cache_read 0.1, output 5'):
        assert needle in shown, needle


# -- the plain view's line, the JSON, the width

def test_the_plain_view_has_a_jobs_line_only_when_job_rows_exist(tmp_path, monkeypatch, capsys):
    database(tmp_path, [done(1, 'Build one'), done(2, 'Build two')])
    monkeypatch.chdir(project_of(tmp_path))
    tokens_db(tmp_path, calls=[call('s1', '', uncached=M)], bucket=True)
    assert store.run_tokens(claude_of(tmp_path), {}, NOW, args()) == 0
    assert 'Jobs done' not in capsys.readouterr().out
    tokens_db(tmp_path, calls=[call('s1', 'j1', hour(1), uncached=M), call('s1', 'j2', hour(2), uncached=3 * M)],
              reads=[('s1', 'j2', 9)])
    assert store.run_tokens(claude_of(tmp_path), {}, NOW, args()) == 0
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith('Jobs done')]
    assert lines == ['Jobs done, last 2 weeks: 2, median input-equivalent 2.0M, look: 1 (sessions.py tokens --jobs).']


def test_jobs_json_has_its_shape_and_null_before_a_scan(tmp_path, monkeypatch, capsys):
    project_of(tmp_path).mkdir(parents=True)
    monkeypatch.chdir(project_of(tmp_path))
    assert store.run_tokens(claude_of(tmp_path), {}, NOW, args(jobs=True, json=True)) == 0
    assert capsys.readouterr().out.strip() == 'null'
    database(tmp_path, [done(1, 'Build one')])
    tokens_db(tmp_path, calls=[call('s1', 'j1', uncached=M, output=10)], tools=[('s1', 'j1', 'tool:Read', 40)])
    assert store.run_tokens(claude_of(tmp_path), {}, NOW, args(jobs=True, json=True)) == 0
    data = json.loads(capsys.readouterr().out)
    assert set(data) == {'project', 'projectKeys', 'weeks', 'hasJobRows', 'database', 'jobs', 'kinds',
                         'medianInputEquivalent', 'none', 'estimatedThinkingShare', 'joblessTranscripts',
                         'withoutFigures', 'flags'}
    assert set(data['jobs'][0]) == {'id', 'job', 'kind', 'title', 'closedAt', 'week', 'inputEquivalent', 'calls',
                                    'uncached', 'cacheWrite', 'cacheRead', 'output', 'thinking', 'thinkingEstimated',
                                    'thinkingShare', 'agents', 'reads', 'rereads', 'tools', 'overlap', 'flags'}
    assert data['jobs'][0]['tools'] == [{'name': 'tool:Read', 'tokens': 40, 'share': 40 / M}]
    assert set(data['kinds'][0]) == {'week', 'kind', 'jobs', 'overlapped', 'medianInputEquivalent',
                                     'medianThinkingShare', 'medianRereads', 'priorMedianInputEquivalent', 'change'}
    assert data['projectKeys'] == [key_of(tmp_path)]
    assert store.run_tokens(claude_of(tmp_path), {}, NOW, args(jobs=True)) == 0
    assert capsys.readouterr().out.startswith('Tokens per finished job, ')


def test_every_line_fits_100_characters(tmp_path):
    database(tmp_path, [done(1, 'A very long title ' * 6), done(2, 'Fix ' + 'x' * 90), done(3, 'Review it'),
                        done(4, 'Review that'), done(5, 'Review more')])
    tokens_db(tmp_path, calls=[call('s1', 'j1', (0, 10), uncached=123 * M, output=9 * M, thinking=8 * M),
                               call('s1', 'j2', (5, 20), uncached=M), call('s2', 'j3', hour(0), uncached=M),
                               call('s2', 'j4', hour(1), uncached=M), call('s2', 'j5', hour(2), uncached=9 * M)],
              reads=[('s1', 'j1', 40)], transcripts=[('old', 0)],
              tools=[('s1', 'j1', f'mcp:a-very-long-server-name-{n}', 10 ** 9) for n in range(8)])
    data = build(tmp_path)
    assert all(entry['flags'] for entry in data['jobs'] if entry['job'] in ('j1', 'j5'))
    lines = report.format_job_report(data) + [report.jobs_line(data)]
    assert max(len(line) for line in lines) <= report.LINE_CHARS, max(lines, key=len)


def test_a_project_key_is_its_path_with_every_other_character_a_dash():
    assert report.project_key_of(PureWindowsPath('C:/Dev/Sinter')) == 'C--Dev-Sinter'
    assert report.project_key_of(PurePosixPath('/home/a/my.project')) == '-home-a-my-project'


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows folders fold case')
def test_on_windows_a_drive_letter_in_either_case_is_the_same_project(tmp_path):
    database(tmp_path, [done(1, 'Build one')])
    own = key_of(tmp_path)
    other = own[0].swapcase() + own[1:]
    tokens_db(tmp_path, calls=[call('s1', 'j1', uncached=M), call('s2', 'j1', (20, 30), key=other, uncached=M)])
    data = build(tmp_path)
    assert entries(data)['j1']['inputEquivalent'] == 2 * M and sorted(data['projectKeys']) == sorted([own, other])


# -- final fix pass (.superpowers/j71-final-review.md, ledger)

def test_back_to_back_jobs_are_not_marked_and_interleaved_ones_are(tmp_path):
    database(tmp_path, [done(n, f'Build {n}') for n in range(1, 5)])
    tokens_db(tmp_path, calls=[
        call('s1', 'j1', (0, 50), uncached=M), call('s1', 'j2', (180, 300), uncached=M),  # j1 ended before j2 began
        call('s2', 'j3', (0, 400), uncached=M), call('s2', 'j4', (180, 300), uncached=M)])  # j3 ran on after j4 began
    assert {job: entry['overlap'] for job, entry in entries(build(tmp_path)).items()} == \
        {'j1': False, 'j2': False, 'j3': True, 'j4': True}


def test_tools_show_their_share_of_the_jobs_raw_input(tmp_path):
    database(tmp_path, [done(1, 'Build one')])
    tokens_db(tmp_path, calls=[call('s1', 'j1', uncached=M, cache_write=M, cache_read=2 * M)],
              tools=[('s1', 'j1', 'tool:Read', 1_240_000), ('s1', 'j1', 'mcp:x', 40_000)])
    data = build(tmp_path)
    assert entries(data)['j1']['tools'] == [{'name': 'tool:Read', 'tokens': 1_240_000, 'share': pytest.approx(0.31)},
                                            {'name': 'mcp:x', 'tokens': 40_000, 'share': pytest.approx(0.01)}]
    assert 'tools: Read 31% · mcp:x 1%' in text(data)


def test_a_job_under_a_tenth_of_a_million_shows_thousands(tmp_path):
    database(tmp_path, [done(1, 'Build one')])
    tokens_db(tmp_path, calls=[call('s1', 'j1', uncached=45_000, output=2000)])
    lines = report.format_job_report(build(tmp_path))
    job = next(line for line in lines if line.startswith(' j1'))
    kind = next(line for line in lines if line.startswith('  2026-W46'))
    assert ' 55k ' in job and ' 55k ' in kind  # 45k + 2k output x 5; was 0.1 (0.0 under 50k)


def test_weeks_past_the_backfill_window_are_said_to_be_partial(tmp_path):
    database(tmp_path, [done(1, 'Build one')])
    tokens_db(tmp_path, calls=[call('s1', 'j1', uncached=M)])
    note = f'Weeks more than {store.BACKFILL_WEEKS} back may be partial'
    assert note not in ' '.join(text(build(tmp_path, weeks=store.BACKFILL_WEEKS)).split())
    assert note in ' '.join(text(build(tmp_path, weeks=store.BACKFILL_WEEKS + 1)).split())


def test_a_worktree_reports_its_main_trees_project(tmp_path, monkeypatch):
    database(tmp_path, [done(1, 'Build one')])
    tokens_db(tmp_path, calls=[call('s1', 'j1', uncached=M)])
    main = project_of(tmp_path)
    tree, admin = main / '.claude' / 'worktrees' / 'agent-x', main / '.git' / 'worktrees' / 'agent-x'
    admin.mkdir(parents=True)
    tree.mkdir(parents=True)
    (admin / 'commondir').write_text('../..\n', encoding='utf-8')
    (tree / '.git').write_text(f'gitdir: {admin.as_posix()}\n', encoding='utf-8')
    monkeypatch.chdir(tree)
    data = report.job_report(claude_of(tmp_path), None, NOW)
    assert data is not None and data['project'] == main.as_posix() and [e['job'] for e in data['jobs']] == ['j1']


def test_the_plain_views_jobs_line_is_the_named_projects_only(tmp_path, monkeypatch, capsys):
    database(tmp_path, [done(1, 'Build one')])
    monkeypatch.chdir(project_of(tmp_path))
    tokens_db(tmp_path, calls=[call('s1', 'j1', uncached=M)], bucket=True)
    connection = store.open_store(claude_of(tmp_path))
    try:
        connection.execute("INSERT INTO buckets (path, day, project, kind, model, effort, calls, uncached, "
                           "cache_write, cache_read, output, compactions, compaction_pre, version) VALUES "
                           "('c--other/s.jsonl', '2026-11-10', 'other', 'main', 'claude-opus', 'high', 1, 10, 0, 0, 5, "
                           "0, 0, 4)")
    finally:
        connection.close()
    for project, shown in (('other', False), ('demo', True), (None, True)):
        assert store.run_tokens(claude_of(tmp_path), {}, NOW, args(project=project)) == 0
        assert ('Jobs done' in capsys.readouterr().out) is shown, project
