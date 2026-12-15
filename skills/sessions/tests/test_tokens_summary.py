"""Tests for the token view's summary (j743 task 3): the weekly ratio, input and output from the store's rows, medians
from the input histogram and the agent rows, markers from token-changes.json and first-seen ids, the categories and
cache view this week, the who rows, the text view and the command."""
import argparse
import json
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

import sessions_busy
import sessions_tokens as store
from sessions_tokens_read import bucket_of
import sessions
from tokens_fixtures import at, response, user_text

NOW = datetime(2026, 11, 3, 12, 0, tzinfo=timezone.utc)  # Tuesday of 2026-W45, the same local date from UTC-11 to +11
SUNDAY, MONDAY, W43 = '2026-11-01', '2026-11-02', '2026-10-20'
_count = [0]


def put(claude, day, project='demo', kind='main', model='claude-opus-5-5', effort='xhigh', calls=1, uncached=0,
        write=0, read=0, output=0, compactions=0, pre=0, categories=None, cache=None, inputs=(), path=None,
        tests=(0, 0, 0, 0)):
    """One buckets row, with its categories, cache and histogram rows; inputs: each call's input; tests: test_runs,
    test_wait_seconds, test_runs_long, test_background."""
    _count[0] += 1
    path = path or f'{project}/t{_count[0]}.jsonl'
    connection = store.open_store(claude)
    try:
        key = (path, day, project, kind, model, effort)
        columns = ('path', *store.KEY_COLUMNS, *store.TOTAL_COLUMNS, 'version')
        connection.execute(f'INSERT INTO buckets ({", ".join(columns)}) VALUES ({", ".join("?" * len(columns))})',
                           (*key, calls, uncached, write, read, output, compactions, pre, *tests,
                            store.DEFINITION_VERSION))
        for name, tokens in (categories or {}).items():
            connection.execute('INSERT INTO categories VALUES (?, ?, ?, ?, ?, ?, ?, ?)', (*key, name, tokens))
        for label, tokens in (cache or {}).items():
            connection.execute('INSERT INTO cache VALUES (?, ?, ?, ?, ?, ?, ?, ?)', (*key, label, tokens))
        histogram: dict[int, int] = {}
        for value in inputs:
            histogram[bucket_of(value)] = histogram.get(bucket_of(value), 0) + 1
        for bucket, count in histogram.items():
            connection.execute('INSERT INTO input_histogram VALUES (?, ?, ?, ?, ?, ?, ?, ?)', (*key, bucket, count))
        connection.execute("INSERT OR REPLACE INTO meta VALUES ('last_update', ?)", (NOW.isoformat(),))
    finally:
        connection.close()
    return path


def put_agent(claude, day, first_input, total_input, kind='agent:lean-worker', project='demo'):
    _count[0] += 1
    connection = store.open_store(claude)
    try:
        connection.execute('INSERT INTO agents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                           (f'{project}/s/subagents/agent-{_count[0]}.jsonl', day, project, kind, 'claude-sonnet-5',
                            'high', first_input, total_input, 10, 3, store.DEFINITION_VERSION))
    finally:
        connection.close()


def cli(claude, *argv):
    return sessions.main(list(argv), {'CLAUDE_CONFIG_DIR': str(claude)}, NOW)


def near(value, expected):
    return value is not None and abs(value - expected) <= 0.06 * expected


def week(data, label):
    return next(row for row in data['weeks'] if row['label'] == label)


def counted(monkeypatch):
    calls, real = [], store._summary

    def spy(*args):
        calls.append(args)
        return real(*args)

    monkeypatch.setattr(store, '_summary', spy)
    return calls


def test_an_unchanged_store_is_summed_once_and_stamped_each_time(tmp_path, monkeypatch):
    put(tmp_path, MONDAY, read=1000, output=10, inputs=(1000,))
    calls = counted(monkeypatch)
    first = store.summary(tmp_path, NOW)
    second = store.summary(tmp_path, NOW.replace(minute=5))
    assert len(calls) == 1 and second['generatedAt'] == '2026-11-03T12:05:00Z'
    assert {**second, 'generatedAt': ''} == {**first, 'generatedAt': ''}


def test_a_write_another_day_or_another_scope_sums_again(tmp_path, monkeypatch):
    put(tmp_path, MONDAY, read=1000, output=10, inputs=(1000,))
    calls = counted(monkeypatch)
    store.summary(tmp_path, NOW)
    put(tmp_path, MONDAY, read=2000, output=10, inputs=(2000,))
    assert store.summary(tmp_path, NOW)['weeks'][0]['input'] == 3000
    store.summary(tmp_path, NOW.replace(day=4))
    store.summary(tmp_path, NOW.replace(day=4), project='demo')
    store.summary(tmp_path, NOW.replace(day=4), project='demo', weeks=2)
    assert len(calls) == 5


def test_the_entry_is_keyed_by_every_file_that_shapes_the_numbers(tmp_path):
    put(tmp_path, MONDAY, read=1000, output=10, inputs=(1000,))
    store.summary(tmp_path, NOW)
    kept = json.loads((store.state_dir(tmp_path) / 'tokens-summary.json').read_text(encoding='utf-8'))
    stamps = kept['key'][2]  # changes file, then the three code files
    assert len(stamps) == 4 and all(stamps)


@pytest.mark.parametrize('broken', ['garbage', 'folder'])
def test_an_unusable_cache_file_is_computed_around(tmp_path, broken):
    put(tmp_path, MONDAY, read=1000, output=10, inputs=(1000,))
    cache = store.state_dir(tmp_path) / 'tokens-summary.json'
    if broken == 'folder':
        cache.mkdir()
    else:
        cache.write_text('[', encoding='utf-8')
    assert store.summary(tmp_path, NOW)['weeks'][0]['input'] == 1000
    assert store.summary(tmp_path, NOW)['weeks'][0]['input'] == 1000
    assert not list(cache.parent.glob('tokens-summary.json.*'))


def test_ratio_input_and_output_per_week_from_buckets(tmp_path):
    put(tmp_path, SUNDAY, uncached=1000, write=9000, read=90000, output=500, calls=2, inputs=(40_000, 60_000))
    put(tmp_path, MONDAY, read=600_000, output=2000, calls=3, inputs=(100_000, 200_000, 300_000))
    put(tmp_path, W43, read=5000, output=0, calls=1, inputs=(5000,))
    data = store.summary(tmp_path, NOW)
    assert [row['label'] for row in data['weeks']] == ['2026-W45', '2026-W44', '2026-W43']  # the oldest data bounds it
    current, last, oldest = data['weeks']
    assert current['soFar'] is True and last['soFar'] is False and oldest['soFar'] is False
    assert (current['input'], current['output'], current['calls'], current['ratio']) == (600_000, 2000, 3, 300.0)
    assert (last['input'], last['output'], last['calls'], last['ratio']) == (100_000, 500, 2, 200.0)
    assert oldest['ratio'] is None  # no output: no ratio
    assert near(current['inputPerCallMedian'], 200_000) and near(current['inputPerCallP90'], 300_000)
    assert near(last['inputPerCallMedian'], 40_000) and near(last['inputPerCallP90'], 60_000)
    assert data['scope'] == 'all' and data['lastUpdate'] == '2026-11-03T12:00:00Z'
    assert len(store.summary(tmp_path, NOW, weeks=2)['weeks']) == 2


def test_an_empty_current_week_is_still_the_first_row(tmp_path):
    put(tmp_path, W43, read=5000, output=10, inputs=(5000,))
    data = store.summary(tmp_path, NOW)
    assert [row['label'] for row in data['weeks']] == ['2026-W45', '2026-W44', '2026-W43']
    assert data['weeks'][0]['calls'] == 0 and data['weeks'][0]['inputPerCallMedian'] is None


def test_agent_medians_come_from_agent_rows(tmp_path):
    put(tmp_path, MONDAY, kind='agent:lean-worker', read=1_000_000, output=10, inputs=(1_000_000,))
    for first, total in ((10_000, 100_000), (20_000, 300_000), (30_000, 200_000)):
        put_agent(tmp_path, MONDAY, first, total)
    put_agent(tmp_path, '2026-11-03', None, 400_000)  # its first call in an earlier read: no start, still an input
    put(tmp_path, SUNDAY, kind='agent:lean-worker', read=70_000, output=10, inputs=(70_000,))
    put_agent(tmp_path, SUNDAY, 50_000, 70_000)
    data = store.summary(tmp_path, NOW)
    assert (week(data, '2026-W45')['agentStartMedian'], week(data, '2026-W45')['agentInputMedian']) == (20_000, 250_000)
    assert (week(data, '2026-W44')['agentStartMedian'], week(data, '2026-W44')['agentInputMedian']) == (50_000, 70_000)


def test_markers_from_file_and_first_seen(tmp_path, monkeypatch):
    put(tmp_path, W43, output=1, read=10)  # the data's first week: nothing "first seen"
    put(tmp_path, SUNDAY, model='claude-sonnet-5', output=1, read=10)
    put(tmp_path, MONDAY, kind='agent:lean-worker', output=1, read=10)
    put(tmp_path, W43, kind='agent:?', output=1, read=10)  # agent rows start with the mains: lean-worker is new
    changes = [{'date': '2026-11-02', 'title': 'cut A', 'metrics': ['rewriteCold']},
               {'date': '2026-10-27', 'title': 'cut B', 'metrics': ['agentInputMedian']}]
    connection = store.read_store(tmp_path)
    try:
        found = store.markers(connection, changes)
    finally:
        connection.close()
    assert found == {'2026-W45': ['cut A', 'first seen: agent lean-worker'],
                     '2026-W44': ['cut B', 'first seen: claude-sonnet-5']}
    shipped = json.loads((Path(store.__file__).with_name('token-changes.json')).read_text(encoding='utf-8'))
    week_keys = set(store.summary(tmp_path, NOW)['weeks'][0])
    assert shipped and all(set(change) == {'date', 'title', 'metrics'} for change in shipped)
    assert all(set(change['metrics']) <= week_keys and change['metrics'] for change in shipped)
    assert all(date.fromisoformat(change['date']) for change in shipped)  # a mistyped date would drop its marker
    own = tmp_path / 'changes.json'
    own.write_text(json.dumps(changes), encoding='utf-8')
    monkeypatch.setattr(store, 'CHANGES_PATH', own)
    data = store.summary(tmp_path, NOW)
    assert week(data, '2026-W44')['markers'] == ['cut B', 'first seen: claude-sonnet-5']
    assert week(data, '2026-W43')['markers'] == []


def test_first_seen_needs_a_source_stored_before_that_week(tmp_path):
    """Agent transcripts are deleted after 30 days, so agent rows start later than main rows: an id first seen in a
    source's own first stored week is retention, not a change, and gets no marker."""
    w40, w42, w43, w44, w45 = '2026-09-28', '2026-10-12', '2026-10-19', '2026-10-26', '2026-11-02'
    put(tmp_path, w40, output=1, read=10)  # mains start W40
    put(tmp_path, w42, kind='agent:T', model='claude-m', output=1, read=10)  # agents start W42: M and T no marker
    put(tmp_path, w43, model='claude-n', output=1, read=10)  # N first in mains in W43: a marker
    put(tmp_path, w44, kind='agent:T', model='claude-n', output=1, read=10)
    put(tmp_path, w45, kind='agent:U', output=1, read=10)  # U first in agents in W45: a marker
    put(tmp_path, w45, model='claude-m', output=1, read=10)  # M in mains later: still first seen in W42
    connection = store.read_store(tmp_path)
    try:
        found = store.markers(connection, [])
    finally:
        connection.close()
    assert found == {'2026-W43': ['first seen: claude-n'], '2026-W45': ['first seen: agent U']}


def test_a_store_without_tables_yet_is_none(tmp_path):
    """A first scan has made the file but not its tables: the read answers None, never raises."""
    path = store.db_path(tmp_path)
    path.parent.mkdir(parents=True)
    sqlite3.connect(path).close()
    assert path.is_file()
    assert store.summary(tmp_path, NOW) is None


def test_categories_and_cache_this_week_sorted(tmp_path):
    put(tmp_path, MONDAY, read=950, uncached=50, output=5, inputs=(1000,),
        categories={'messages': 100, 'prompt': 300, 'thinking dropped': -50, 'tool:Read': 200, 'instructions': 450},
        cache={'read': 900, 'new': 50, 'rewrite cold': 100, 'rewrite other': 7, 'rewrite after thinking drop': 3})
    put(tmp_path, SUNDAY, read=10, output=1, inputs=(10,), categories={'prompt': 10})
    data = store.summary(tmp_path, NOW)
    assert data['categories']['thisWeek'] == [
        {'name': 'instructions', 'tokens': 450}, {'name': 'prompt', 'tokens': 300},
        {'name': 'tool:Read', 'tokens': 200}, {'name': 'messages', 'tokens': 100},
        {'name': 'thinking dropped', 'tokens': -50}]
    assert data['categories']['lastWeek'] == [{'name': 'prompt', 'tokens': 10}]
    assert [row['key'] for row in data['cache']] == ['read', 'rewrite cold', 'new', 'rewrite other',
                                                     'rewrite after thinking drop']
    current = data['weeks'][0]
    assert (current['rewriteCold'], current['rewriteOther'], current['rewriteAfterDrop']) == (100, 7, 3)
    assert current['instructionsShare'] == 0.45


def test_project_filter_and_temporary_row(tmp_path):
    put(tmp_path, MONDAY, project='demo', read=1000, output=10, inputs=(1000,))
    put(tmp_path, MONDAY, project='temporary', kind='agent:general-purpose', model='claude-sonnet-5', effort='high',
        read=500, output=5, inputs=(500,))
    put(tmp_path, MONDAY, project='beta', read=200, output=2, inputs=(200,))
    data = store.summary(tmp_path, NOW)
    assert data['weeks'][0]['input'] == 1700  # temporary inside the totals
    assert [row['project'] for row in data['who']] == ['demo', 'temporary', 'beta']
    assert data['who'][1] == {'project': 'temporary', 'kind': 'agent:general-purpose', 'model': 'claude-sonnet-5',
                              'effort': 'high', 'input': 500, 'output': 5}
    demo = store.summary(tmp_path, NOW, project='demo')
    assert demo['scope'] == 'demo' and demo['weeks'][0]['input'] == 1000
    assert [row['project'] for row in demo['who']] == ['demo']
    assert store.summary(tmp_path, NOW, project='temporary')['weeks'][0]['input'] == 500
    shares = {row['id']: row['share'] for row in data['weeks'][0]['models']}
    assert shares == {'claude-opus-5-5': 1200 / 1700, 'claude-sonnet-5': 500 / 1700}
    assert data['weeks'][0]['models'][0]['id'] == 'claude-opus-5-5'


def test_skipped_kinds_and_unexplained_share(tmp_path):
    path = put(tmp_path, MONDAY, read=10_000, output=10, inputs=(10_000,), categories={'unexplained': 30,
                                                                                     'prompt': 9970})
    connection = store.open_store(tmp_path)
    try:
        connection.execute('INSERT INTO skipped VALUES (?, ?, ?)', (path, 'dev-mods', 3))
        connection.execute('INSERT INTO skipped VALUES (?, ?, ?)', ('other/x.jsonl', 'dev-mods', 2))
        connection.execute('INSERT INTO skipped VALUES (?, ?, ?)', (path, 'malformed line', 9))
    finally:
        connection.close()
    data = store.summary(tmp_path, NOW)
    assert data['skipped'] == [{'kind': 'malformed line', 'count': 9}, {'kind': 'dev-mods', 'count': 5}]
    assert data['unexplainedShare'] == 0.003


def test_text_view_names_the_footnote_facts(tmp_path):
    put(tmp_path, MONDAY, read=600_000, output=2000, calls=3, inputs=(100_000, 200_000, 300_000),
        categories={'prompt': 600_000}, cache={'read': 600_000})
    lines = store.format_tokens(store.summary(tmp_path, NOW))
    assert 'Input includes cache reads; output includes thinking.' in lines
    assert 'Not recorded: compaction requests (shown apart, estimated) and small helper requests.' in lines
    text = '\n'.join(lines)
    assert 'so far' in text and '≈' in text and '100%' in text and '2026-W45' in text
    assert len(lines) <= 60 and all(len(line) <= 120 for line in lines)


def test_no_transcripts_yet(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(store, 'busy_reasons', lambda env: [])
    assert store.format_tokens(None) == ['No transcripts read yet.']
    claude = tmp_path / 'fresh'
    claude.mkdir()
    assert cli(claude, 'tokens') == 0  # no projects folder: an empty store, the view says so
    assert capsys.readouterr().out.strip() == 'No transcripts read yet.'
    assert cli(claude, 'tokens', '--json', '--no-update') == 0
    assert capsys.readouterr().out.strip() == 'null'


def test_the_view_updates_first_unless_told_not_to(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(store, 'busy_reasons', lambda env: [])
    path = tmp_path / 'projects' / 'demo-key' / 'session-1.jsonl'
    path.parent.mkdir(parents=True)
    path.write_text(user_text('hi', at(0)) + response('m1', at(1), 3, 4000, 0, [5, 300]), encoding='utf-8')
    assert cli(tmp_path, 'tokens', '--no-update') == 0
    assert capsys.readouterr().out.strip() == 'No transcripts read yet.'
    assert cli(tmp_path, 'tokens', '--json', '--weeks', '3') == 0
    data = json.loads(capsys.readouterr().out)
    assert sum(row['input'] for row in data['weeks']) == 4003 and len(data['weeks']) <= 3


def test_a_busy_machine_shows_the_stored_summary(tmp_path, monkeypatch, capsys):
    put(tmp_path, MONDAY, read=1000, output=10, inputs=(1000,))
    monkeypatch.setattr(store, 'busy_reasons', lambda env: ['CPU 97%'])
    monkeypatch.setattr(store, 'update', lambda *a, **k: (_ for _ in ()).throw(AssertionError('scanned')))
    arguments = argparse.Namespace(update=False, detach=False, if_older=None, quiet=False, json=False, weeks=12,
                                   project=None, no_update=False)
    assert store.run_tokens(tmp_path, {}, NOW, arguments) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith('Busy: CPU 97%') and any('2026-W45' in line for line in out[1:])
    assert sessions_busy.MACHINE_BUSY == 75


def test_a_newer_store_is_one_line_in_the_view(tmp_path, monkeypatch, capsys):
    put(tmp_path, MONDAY, read=1000, output=10)
    connection = store.open_store(tmp_path)
    connection.execute(f'PRAGMA user_version = {store.STORE_LAYOUT + 1}')
    connection.close()
    assert cli(tmp_path, 'tokens', '--no-update') == 1
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1 and 'layout' in out[0]


def test_a_project_with_no_calls_says_so(tmp_path, capsys):
    put(tmp_path, MONDAY, read=1000, output=10, inputs=(1000,))
    assert cli(tmp_path, 'tokens', '--no-update', '--project', 'nosuch') == 0
    assert capsys.readouterr().out.strip() == 'No calls for project nosuch.'
    assert cli(tmp_path, 'tokens', '--no-update', '--project', 'nosuch', '--json') == 0
    assert capsys.readouterr().out.strip() == 'null'
    assert cli(tmp_path, 'tokens', '--no-update', '--project', 'demo') == 0
    assert '2026-W45' in capsys.readouterr().out


def test_negative_categories_always_show_signed_after_the_top_rows(tmp_path):
    # Final review I1: negatives sort last, so the top rows never reached them; each shows, signed, on a `less` line
    # per week, in the rows' number format.
    many = {f'tool:T{n}': 1_000_000 + n for n in range(10)}  # more positives than the text view's top rows
    negatives = {'thinking dropped': -400_000, 'model change': -30_000, 'unexplained': -5_000}
    this_input = sum(many.values()) + sum(negatives.values())
    put(tmp_path, MONDAY, read=this_input, output=10, inputs=(this_input,), categories={**many, **negatives})
    put(tmp_path, SUNDAY, read=1_900_000, output=10, inputs=(1_900_000,),
        categories={'prompt': 2_000_000, 'thinking dropped': -100_000})
    lines = store.format_tokens(store.summary(tmp_path, NOW))
    less = [line for line in lines if line.lstrip().startswith('less')]
    assert less == ['  less this week: thinking dropped -0.4M -4% · model change -0.0M -0.3% · unexplained -0.0M -0.1%',
                    '  less last week: thinking dropped -0.1M -5%']
    assert sum('thinking dropped' in line for line in lines) == 2  # never also in the top rows
    assert sum('tool:T' in line for line in lines) == store.TEXT_CATEGORIES


def test_shares_keep_a_decimal_under_one_percent_and_their_sign(tmp_path):
    # Final review M2 and M6: 0.46% is 0.5%, never 0%; a share too small to show keeps its sign.
    assert [store._share_percent(share) for share in (0.0046, 0.46, -0.0046, -0.041, 0.0004, -0.0004, None)] == [
        '0.5%', '46%', '-0.5%', '-4%', '<0.1%', '>-0.1%', '-']
    assert store._share_percent(-0.00004, 2) == '>-0.01%'
    put(tmp_path, MONDAY, read=1000, output=10, inputs=(1000,))
    first = store.format_tokens(store.summary(tmp_path, NOW))[0]
    assert 'last scan 2026-11-03' in first and 'store read' not in first


def test_transcripts_counted_under_an_older_definition_are_said(tmp_path):
    # Final review M4: rows of transcripts gone from disk keep the version that made them; the view says how many.
    path = put(tmp_path, MONDAY, read=1000, output=10, inputs=(1000,))
    other = put(tmp_path, MONDAY, project='beta', read=500, output=5, inputs=(500,))
    connection = store.open_store(tmp_path)
    try:
        for name, version in ((path, store.DEFINITION_VERSION), (other, store.DEFINITION_VERSION - 1),
                              ('gone/x.jsonl', store.DEFINITION_VERSION - 1)):
            connection.execute('INSERT INTO transcripts (path, version, offset, size, mtime, state, tail) '
                               "VALUES (?, ?, 10, 10, 1.0, '{}', '')", (name, version))
    finally:
        connection.close()
    data = store.summary(tmp_path, NOW)
    assert data['olderDefinition'] == 2
    assert '2 transcripts counted under an older definition (their files are gone).' in store.format_tokens(data)
    assert store.summary(tmp_path, NOW, project='beta')['olderDefinition'] == 1
    one = store.format_tokens(store.summary(tmp_path, NOW, project='beta'))
    assert '1 transcript counted under an older definition (its file is gone).' in one
    assert store.summary(tmp_path, NOW, project='demo')['olderDefinition'] == 0
    assert not any('older definition' in line for line in store.format_tokens(store.summary(tmp_path, NOW, 12, 'demo')))


def test_the_legend_says_what_the_top_shares_are(tmp_path):
    put(tmp_path, MONDAY, read=1000, output=10, inputs=(1000,))
    text = ' '.join(line.strip() for line in store.format_tokens(store.summary(tmp_path, NOW)))
    assert "Top model/effort: share of the week's input." in text


def test_weeks_carry_hours_waiting_on_tests(tmp_path):
    put(tmp_path, MONDAY, read=1000, output=10, inputs=(1000,), tests=(2, 4500, 1, 1))
    put(tmp_path, MONDAY, project='other', read=1000, output=10, inputs=(1000,), tests=(1, 900, 0, 0))
    put(tmp_path, SUNDAY, read=1000, output=10, inputs=(1000,), tests=(1, 1800, 0, 2))
    data = store.summary(tmp_path, NOW)
    current, last = data['weeks'][:2]
    assert (current['testHours'], current['testRuns'], current['testRunsLong'], current['testBackground']) == (
        1.5, 3, 1, 1)
    assert (last['testHours'], last['testRuns'], last['testRunsLong'], last['testBackground']) == (0.5, 1, 0, 2)
    assert data['testLongMinutes'] == 3
    assert store.summary(tmp_path, NOW, project='other')['weeks'][0]['testHours'] == 0.25
    lines = store.format_tokens(data)
    text = ' '.join(line.strip() for line in lines)
    assert ('Waiting on tests: 1.5 h this week, 0.5 h last week (wall time: includes lock waits and permission '
            'prompts; overlapping runs add together); this week 3 runs, 1 over 3 min, 1 started in the background '
            '(not timed).') in text
    assert all(len(line) <= 120 for line in lines)
