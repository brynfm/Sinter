"""Tests for job attribution in the token scan (j71, docs/2026-11-12-tokens-per-job-spec.md items 1-6): the job
timeline per transcript, calls merged by message.id with their thinking, reads and rereads, agent links resolved at
report time, the job tables, the backfill of stored reads and the input-equivalent weights."""
import argparse
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sessions_tokens as store
import sessions_tokens_read as tokens
from tokens_fixtures import at, compact, raw, response, tool_result, user_text

NOW = datetime(2026, 10, 29, 12, 0, tzinfo=timezone.utc)
KEY = 'c--work-demo'
OTHER_KEY = 'c--work-other'
SESSIONS = 'mcp__coordinator__sessions'
SLASH = chr(92)  # a Windows path's separator, built so no tool layer halves it
REPO = Path(__file__).resolve().parents[3]
LAYOUT_2_TRANSCRIPTS = ('CREATE TABLE transcripts (path TEXT PRIMARY KEY, version INTEGER NOT NULL, offset INTEGER '
                        'NOT NULL, size INTEGER NOT NULL, mtime REAL NOT NULL, state TEXT NOT NULL, tail TEXT NOT NULL '
                        "DEFAULT '')")


def windows(path):
    return path.replace('/', SLASH)


def source(kind='main', project=KEY, **meta):
    return tokens.Source(project=project, kind=kind, meta_model='', meta_effort='', warm_minutes=55, **meta)


def sessions_call(id, ts, use_id, args, outputs=(20,)):
    return response(id, ts, 3, 1000, 0, list(outputs), tool_uses=[(use_id, SESSIONS, {'args': list(args)})])


def plain_call(id, ts, outputs=(30,), tool_uses=()):
    return response(id, ts, 2, 100, 1000, list(outputs), tool_uses=list(tool_uses))


def event(id, ts, use_id, args, answer='ok'):
    """A sessions tool call and its answer, a minute later."""
    return sessions_call(id, at(ts), use_id, args) + tool_result(use_id, answer, at(ts + 0.5))


def thinking(text, values, chars=None):
    """A response's assistant entries given usage.output_tokens_details.thinking_tokens (None: absent) and, with
    chars, thinking text of that many characters each."""
    lines, index = [], 0
    for line in text.splitlines(keepends=True):
        entry = json.loads(line)
        if entry.get('type') == 'assistant':
            if values[index] is not None:
                entry['message']['usage']['output_tokens_details'] = {'thinking_tokens': values[index]}
            for part in entry['message']['content'] if chars else []:
                if part.get('type') == 'thinking':
                    part['thinking'] = 'x' * chars[index]
            index += 1
        lines.append(json.dumps(entry) + '\n')
    return ''.join(lines)


def read(tmp_path, text, src=None, name='t.jsonl'):
    path = tmp_path / name
    path.write_bytes(text.encode('utf-8'))
    contribution, offset, state = tokens.read_file(path, 0, tokens.ReadState(), src or source())
    assert offset == path.stat().st_size
    return contribution, state


def by_job(contribution):
    """Per job over its days: calls, output, thinking, thinking estimated."""
    jobs: dict = {}
    for (job, _day), totals in contribution.jobs.items():
        mine = jobs.setdefault(job, [0, 0, 0, 0])
        for index, value in enumerate((totals.calls, totals.output, totals.thinking, totals.thinking_estimated)):
            mine[index] += value
    return {job: tuple(values) for job, values in jobs.items()}


def calls_by_job(contribution):
    return {job: values[0] for job, values in by_job(contribution).items()}


# -- the job timeline (spec item 1)

def test_go_then_a_call_counts_for_that_job(tmp_path):
    text = (user_text('start', at(0))
            + sessions_call('m1', at(1), 'g1', ['go', '--entry', 'j5'])
            + tool_result('g1', 'Go: this is the last one cleared. Think it through.', at(2))
            + plain_call('m2', at(3))
            + plain_call('m3', at(4)))
    contribution, state = read(tmp_path, text)
    assert calls_by_job(contribution) == {'': 1, 'j5': 2}  # the go call itself: before its result, on none
    assert state.job == 'j5' and state.job_version == tokens.JOB_VERSION


def test_go_answered_stop_or_an_error_does_not_switch(tmp_path):
    failed = json.loads(tool_result('c1', 'No job j7.', at(6)))
    failed['message']['content'][0]['is_error'] = True
    text = (event('m1', 1, 'g1', ['go', '--entry', 'j5'], 'Go: 1 more cleared after this one.')
            + event('m2', 3, 'g2', ['go', '--entry', 'j6'], 'Stop: j5 is cleared first.')
            + sessions_call('m3', at(5), 'c1', ['job', 'j7', 'current']) + raw(failed)
            + plain_call('m4', at(7)))
    contribution, state = read(tmp_path, text)
    assert calls_by_job(contribution) == {'': 1, 'j5': 3} and state.job == 'j5'


def test_closing_the_current_job_returns_to_none_and_closing_another_does_not(tmp_path):
    text = (event('m1', 1, 'e1', ['job', 'j5', 'current'])  # none
            + event('m2', 2, 'e2', ['job', 'j9', 'done'])  # j5: not the current one, stays j5
            + event('m3', 3, 'e3', ['backlog', 'done', 'j5'])  # j5 -> none
            + event('m4', 4, 'e4', ['job', 'j6', 'current'])  # none
            + event('m5', 5, 'e5', ['status', '--job-done', 'j6', '--doing', '', '--next', 'j7'])  # j6 -> none
            + event('m6', 6, 'e6', ['job', 'j7', 'current'])  # none
            + event('m7', 7, 'e7', ['job', 'j7', 'drop'])  # j7 -> none
            + plain_call('m8', at(8)))
    contribution, state = read(tmp_path, text)
    assert calls_by_job(contribution) == {'': 4, 'j5': 2, 'j6': 1, 'j7': 1} and state.job == ''


def test_a_shell_command_running_sessions_py_is_an_event_and_a_plan_label_is_not(tmp_path):
    shell = 'cd /c/Dev/demo; python "C:/Users/u/.claude/skills/sessions/sessions.py" job j7 current'
    text = (plain_call('m1', at(1), tool_uses=[('b1', 'Bash', {'command': shell})]) + tool_result('b1', 'ok', at(2))
            + plain_call('m2', at(3), tool_uses=[('b2', 'PowerShell', {'command': 'python sessions.py job j90B done'})])
            + tool_result('b2', 'ok', at(4))
            + plain_call('m3', at(5), tool_uses=[('b3', 'Bash', {'command': 'echo job j7 done'})])  # no sessions.py
            + tool_result('b3', 'job j7 done', at(6))
            + plain_call('m4', at(7)))
    contribution, _ = read(tmp_path, text)
    assert calls_by_job(contribution) == {'': 1, 'j7': 3}


def test_job_events_read_args_lists_and_shell_text_in_order():
    assert tokens.job_events(SESSIONS, {'args': ['go', '--entry', 'j71']}) == [('go', 'j71')]
    command = 'python sessions.py job j3 done && python sessions.py go --entry j4'
    assert tokens.job_events('Bash', {'command': command}) == [('clear', 'j3'), ('go', 'j4')]
    assert tokens.job_events('Bash', {'command': 'git log --grep "job j3 done"'}) == []
    assert tokens.job_events(SESSIONS, {'args': ['job', 'j90B', 'current']}) == []
    assert tokens.job_events(SESSIONS, {'args': ['jobs']}) == []
    assert tokens.job_events('Read', {'file_path': '/x/sessions.py'}) == []


def test_a_copied_event_takes_effect_once(tmp_path):
    go = sessions_call('m1', at(1), 'g1', ['go', '--entry', 'j5']) + tool_result('g1', 'Go: cleared.', at(2))
    copy = (plain_call('m3', at(5), tool_uses=[('g1', SESSIONS, {'args': ['go', '--entry', 'j5']})])
            + tool_result('g1', 'Go: cleared.', at(6)))
    text = go + event('m2', 3, 'd1', ['job', 'j5', 'done']) + copy + plain_call('m4', at(7))
    contribution, state = read(tmp_path, text)
    assert calls_by_job(contribution) == {'': 3, 'j5': 1} and state.job == ''


# -- calls and thinking (spec item 2)

def test_a_multi_entry_call_counts_once_thinking_too(tmp_path):
    text = thinking(response('m1', at(1), 3, 4000, 0, [5, 300, 300]), [40, 120, 120])
    contribution, _ = read(tmp_path, text)
    assert by_job(contribution) == {'': (1, 300, 120, 0)}


def test_thinking_without_a_figure_is_estimated_apart_and_a_figure_replaces_the_estimate(tmp_path):
    estimated = thinking(response('m1', at(1), 3, 4000, 0, [5, 300]), [None, None], chars=[400, 800])
    replaced = thinking(response('m2', at(2), 3, 100, 4003, [5, 80]), [None, 70], chars=[400, 0])
    contribution, _ = read(tmp_path, estimated + replaced)
    assert by_job(contribution) == {'': (2, 380, 70, 300)}  # 1200 chars / 4; m2's 100 estimated, then its 70


def test_a_call_split_across_two_reads_counts_once(tmp_path):
    text = (event('m1', 1, 'g1', ['go', '--entry', 'j5'], 'Go: cleared.')
            + thinking(response('m2', at(3), 3, 4000, 1000, [5, 200, 300]), [10, 60, 90]))
    whole, _ = read(tmp_path, text, name='whole.jsonl')
    cut = text.index('\n', text.index('"m2"')) + 1  # after m2's first entry
    path = tmp_path / 'halves.jsonl'
    path.write_bytes(text[:cut].encode('utf-8'))
    first, offset, state = tokens.read_file(path, 0, tokens.ReadState(), source())
    path.write_bytes(text.encode('utf-8'))
    second, _, _ = tokens.read_file(path, offset, state, source())
    first.add_jobs(second)
    assert by_job(first) == by_job(whole) == {'': (1, 20, 0, 0), 'j5': (1, 300, 90, 0)}


# -- reads (spec item 4)

def read_call(number, use_id, arguments):
    return (plain_call(f'm{number}', at(number), tool_uses=[(use_id, 'Read', arguments)])
            + tool_result(use_id, 'line\n' * 5, at(number + 0.5)))


def test_read_keys_fold_case_slashes_and_worktrees():
    assert tokens.read_key(windows('C:/Dev/Sinter/.claude/worktrees/agent-a1/skills/x.py')) == 'c:/dev/sinter/skills/x.py'
    assert tokens.read_key('C:/Dev/Sinter/.worktrees/feature/README.md') == 'c:/dev/sinter/readme.md'
    assert tokens.read_key('/home/u/Repo/File.py') == '/home/u/Repo/File.py'
    assert tokens.read_key('.claude/worktrees/x/a.py') == 'a.py'


def test_chunked_reads_are_not_rereads_and_the_same_range_twice_is(tmp_path):
    name = windows('C:/Dev/Demo/a.py')
    text = (read_call(1, 'r1', {'file_path': name, 'offset': 1, 'limit': 150})
            + read_call(2, 'r2', {'file_path': name, 'offset': 151, 'limit': 150})
            + read_call(3, 'r3', {'file_path': 'c:/dev/demo/A.py', 'offset': 1, 'limit': 150})
            + read_call(4, 'r4', {'file_path': name}))
    contribution, _ = read(tmp_path, text)
    assert contribution.reads == {('', 0, 'c:/dev/demo/a.py', '1:150'): 2, ('', 0, 'c:/dev/demo/a.py', '151:150'): 1,
                                  ('', 0, 'c:/dev/demo/a.py', ''): 1}
    assert sum(totals.reads for totals in contribution.jobs.values()) == 4


def test_a_compaction_starts_a_new_read_segment(tmp_path):
    text = (read_call(1, 'r1', {'file_path': '/w/a.py'}) + compact(at(2), 5000, 1000)
            + read_call(3, 'r2', {'file_path': '/w/a.py'}))
    contribution, _ = read(tmp_path, text)
    assert contribution.reads == {('', 0, '/w/a.py', ''): 1, ('', 1, '/w/a.py', ''): 1}


# -- the store: tables, agents, resolver (spec items 3-4)

def main_path(claude, key=KEY):
    return claude / 'projects' / key / 'session-1.jsonl'


def agent_path(claude, name='agent-a', key=KEY):
    return claude / 'projects' / key / 'session-1' / 'subagents' / f'{name}.jsonl'


def write(path, text, meta=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    if meta is not None:
        path.with_name(path.name.removesuffix('.jsonl') + '.meta.json').write_text(json.dumps(meta), encoding='utf-8')


def main_text(agent_use='ag1'):
    """On j5 from m2: m2 reads a file twice in one range and starts an agent."""
    return (event('m1', 1, 'g1', ['go', '--entry', 'j5'], 'Go: cleared.')
            + thinking(plain_call('m2', at(3), outputs=(5, 40), tool_uses=[
                ('r1', 'Read', {'file_path': '/w/a.py'}), ('r2', 'Read', {'file_path': '/w/a.py'}),
                (agent_use, 'Agent', {'description': 'Build', 'prompt': 'Build it'})]), [3, 9])
            + tool_result('r1', 'a' * 400, at(3.2)) + tool_result('r2', 'a' * 400, at(3.3))
            + tool_result(agent_use, 'built', at(20))
            + response('m3', at(21), 2, 1000, 1100, [30]))  # new input: the results' tool categories


def agent_text(brief='Build it', agent_use=None):
    calls = response('a1', at(11), 3, 6000, 0, [4, 250])
    if agent_use:  # this agent starts one of its own
        calls = response('a1', at(11), 3, 6000, 0, [4, 250], tool_uses=[(agent_use, 'Agent', {'prompt': 'more'})])
    return user_text(brief, at(10)) + calls + response('a2', at(13), 1, 400, 6003, [7, 90])


def meta(use_id='ag1', description='Build', depth=1):
    return {'agentType': 'lean-worker', 'model': 'sonnet', 'effort': 'high', 'toolUseId': use_id,
            'description': description, 'spawnDepth': depth}


def update(claude, now=NOW):
    return store.update(claude, now, 55)


def jobs(claude, project_key=None):
    connection = store.read_store(claude)
    assert connection is not None
    try:
        return {(row['project_key'], row['job']): row for row in store.job_rows(connection, project_key)}
    finally:
        connection.close()


def figures(claude):
    """(project key, job) -> calls, output, thinking, agents, rereads."""
    return {key: (row['calls'], row['output'], row['thinking'], row['agents'], row['rereads'])
            for key, row in jobs(claude).items()}


def dump(claude, tables=None):
    connection = sqlite3.connect(store.db_path(claude))
    try:
        return {table: sorted(tuple(row) for row in connection.execute(f'SELECT * FROM {table}'))
                for table in tables or [name for name in store._PATH_TABLES]}
    finally:
        connection.close()


def test_the_parents_job_at_its_agent_call_takes_the_agent(tmp_path):
    write(main_path(tmp_path), main_text())
    write(agent_path(tmp_path), agent_text(), meta())
    update(tmp_path)
    assert figures(tmp_path) == {(KEY, ''): (1, 20, 0, 0, 0), (KEY, 'j5'): (4, 410, 9, 1, 1)}
    row = jobs(tmp_path)[(KEY, 'j5')]
    assert row['spans'] == [[f'{KEY}/session-1.jsonl', tokens._epoch(at(3)), tokens._epoch(at(21))]]
    assert set(row['tools']) == {'mcp:coordinator', 'tool:Read', 'tool:Agent'}
    assert row['input_equivalent'] == store.input_equivalent(row)


def test_an_agent_counts_for_its_briefs_job_line_else_one_job_in_its_description(tmp_path):
    write(main_path(tmp_path), main_text('ag1') + plain_call('m4', at(22), tool_uses=[('ag2', 'Agent', {})])
          + plain_call('m5', at(23), tool_uses=[('ag3', 'Agent', {})]))
    write(agent_path(tmp_path, 'agent-a'), agent_text('Job: j8\n\nBuild it.'), meta('ag1'))
    write(agent_path(tmp_path, 'agent-b'), agent_text(), meta('ag2', 'Review j9 T2'))
    write(agent_path(tmp_path, 'agent-c'), agent_text(), meta('ag3', 'Compare j9 with j10'))  # two: the parent's
    update(tmp_path)
    found = figures(tmp_path)
    assert {key: values[0] for key, values in found.items()} == {(KEY, ''): 1, (KEY, 'j5'): 6, (KEY, 'j8'): 2,
                                                                 (KEY, 'j9'): 2}
    assert (found[(KEY, 'j8')][3], found[(KEY, 'j9')][3], found[(KEY, 'j5')][3]) == (1, 1, 1)


def test_an_agent_scanned_before_its_parent_still_resolves(tmp_path):
    write(agent_path(tmp_path), agent_text(), meta())
    update(tmp_path)
    assert figures(tmp_path) == {(KEY, ''): (2, 340, 0, 1, 0)}  # its parent's call not read yet
    write(main_path(tmp_path), main_text())
    update(tmp_path)
    assert figures(tmp_path)[(KEY, 'j5')] == (4, 410, 9, 1, 1)


def test_a_nested_agent_counts_for_its_parent_agents_job(tmp_path):
    write(main_path(tmp_path), main_text())
    write(agent_path(tmp_path, 'agent-a'), agent_text('Job: j8', agent_use='ag9'), meta('ag1'))
    write(agent_path(tmp_path, 'agent-b'), agent_text(), meta('ag9', 'More', depth=2))
    write(agent_path(tmp_path, 'agent-c'), agent_text(agent_use='ag10'), meta('ag1x'))  # its own call: none known
    write(agent_path(tmp_path, 'agent-d'), agent_text(), meta('ag10', 'More', depth=2))
    update(tmp_path)
    found = {key: (values[0], values[3]) for key, values in figures(tmp_path).items()}
    assert found == {(KEY, ''): (1 + 4, 2), (KEY, 'j5'): (2, 0), (KEY, 'j8'): (4, 2)}


def test_the_same_job_in_two_projects_stays_apart(tmp_path):
    write(main_path(tmp_path), main_text())
    write(main_path(tmp_path, OTHER_KEY), event('m1', 1, 'g1', ['go', '--entry', 'j5'], 'Go.') + plain_call('m2', at(2)))
    update(tmp_path)
    assert figures(tmp_path)[(KEY, 'j5')][0] == 2 and figures(tmp_path)[(OTHER_KEY, 'j5')][0] == 1
    assert set(jobs(tmp_path, OTHER_KEY)) == {(OTHER_KEY, ''), (OTHER_KEY, 'j5')}


def test_job_rows_sum_to_the_buckets_and_tool_tokens_match_the_categories(tmp_path):
    write(main_path(tmp_path), main_text())
    write(agent_path(tmp_path), agent_text(), meta())
    update(tmp_path)
    connection = sqlite3.connect(store.db_path(tmp_path))
    try:
        columns = 'SUM(calls), SUM(uncached), SUM(cache_write), SUM(cache_read), SUM(output)'
        assert (connection.execute(f'SELECT {columns} FROM job_tokens').fetchone()
                == connection.execute(f'SELECT {columns} FROM buckets').fetchone())
        tools = dict(connection.execute('SELECT category, SUM(tokens) FROM job_tool_tokens GROUP BY category'))
        categories = dict(connection.execute("SELECT category, SUM(tokens) FROM categories WHERE category LIKE 'tool:%' "
                                             "OR category LIKE 'mcp:%' GROUP BY category"))
    finally:
        connection.close()
    assert tools == categories and tools['tool:Read'] > 0


def test_a_rescan_neither_doubles_nor_keeps_old_job_rows(tmp_path):
    write(main_path(tmp_path), main_text())
    write(agent_path(tmp_path), agent_text(), meta())
    update(tmp_path)
    first = dump(tmp_path)
    assert update(tmp_path).files_read == 0 and dump(tmp_path) == first
    write(main_path(tmp_path), event('m1', 1, 'g1', ['go', '--entry', 'j6'], 'Go.') + plain_call('m2', at(2)))
    assert update(tmp_path).rescanned == 1  # shrunk: read again from the start
    # The agent's Agent call went with the old rows: it falls to none.
    assert {key: values[0] for key, values in figures(tmp_path).items()} == {(KEY, ''): 1 + 2, (KEY, 'j6'): 1}


def test_two_runs_store_what_one_does(tmp_path):
    whole, halves = tmp_path / 'whole', tmp_path / 'halves'
    text = main_text()
    write(main_path(whole), text)
    write(agent_path(whole), agent_text(), meta())
    cut = text.index('\n', text.index('"m2"')) + 1 + 40  # mid-call, mid-line
    write(main_path(halves), text[:cut])
    write(agent_path(halves), agent_text(), meta())
    update(halves)
    with open(main_path(halves), 'ab') as handle:
        handle.write(text[cut:].encode('utf-8'))
    stamp = main_path(halves).stat().st_mtime + 2
    os.utime(main_path(halves), (stamp, stamp))
    update(halves)
    update(whole)
    assert dump(halves) == dump(whole)


# -- migration and backfill (spec item 5)

def to_layout_2(claude, gone_version=None):
    """The store as layout 2 left it: no job tables, transcripts without job_version, states without job fields.
    gone_version: add a gone transcript's row under that definition version."""
    connection = sqlite3.connect(store.db_path(claude))
    try:
        for table in store.JOB_TABLES:
            connection.execute(f'DROP TABLE {table}')
        rows = connection.execute('SELECT path, version, offset, size, mtime, state, tail FROM transcripts').fetchall()
        connection.execute('DROP TABLE transcripts')
        connection.execute(LAYOUT_2_TRANSCRIPTS)
        for path, version, offset, size, mtime, state, tail in rows:
            data = {name: value for name, value in json.loads(state).items() if name not in tokens.JOB_STATE_FIELDS}
            connection.execute('INSERT INTO transcripts VALUES (?, ?, ?, ?, ?, ?, ?)',
                               (path, version, offset, size, mtime, json.dumps(data), tail))
        if gone_version is not None:
            connection.execute("INSERT INTO transcripts VALUES ('gone/x.jsonl', ?, 10, 10, 1.0, '{}', '')",
                               (gone_version,))
        connection.execute('PRAGMA user_version = 2')
        connection.commit()
    finally:
        connection.close()


def older_definition(claude):
    connection = sqlite3.connect(store.db_path(claude))
    try:
        return connection.execute('SELECT COUNT(*) FROM transcripts WHERE version < ?',
                                  (store.DEFINITION_VERSION,)).fetchone()[0]
    finally:
        connection.close()


def test_a_layout_2_store_is_backfilled_to_what_a_fresh_scan_stores(tmp_path):
    upgraded, fresh = tmp_path / 'upgraded', tmp_path / 'fresh'
    text = main_text()
    cut = text.index('\n', text.index('"m2"')) + 1  # between m2's entries: its thinking 3 -> 9 arrives after
    write(main_path(upgraded), text[:cut])
    write(agent_path(upgraded), agent_text(), meta())
    update(upgraded)
    to_layout_2(upgraded, gone_version=store.DEFINITION_VERSION - 1)
    assert older_definition(upgraded) == 1
    with open(main_path(upgraded), 'ab') as handle:
        handle.write(text[cut:].encode('utf-8'))
    stamp = main_path(upgraded).stat().st_mtime + 2
    os.utime(main_path(upgraded), (stamp, stamp))
    result = update(upgraded)
    assert (result.files_read, result.rescanned, result.backfilled) == (2, 0, 2)
    write(main_path(fresh), text)
    write(agent_path(fresh), agent_text(), meta())
    update(fresh)
    assert dump(upgraded) == dump(fresh)  # job rows backfilled; the other rows neither doubled nor read again
    assert older_definition(upgraded) == 1  # the upgrade marks no transcript as counted under an older definition
    connection = sqlite3.connect(store.db_path(upgraded))
    try:
        assert connection.execute('PRAGMA user_version').fetchone()[0] == store.STORE_LAYOUT == 3
        versions = dict(connection.execute('SELECT path, job_version FROM transcripts'))
        assert versions == {f'{KEY}/session-1.jsonl': tokens.JOB_VERSION,
                            f'{KEY}/session-1/subagents/agent-a.jsonl': tokens.JOB_VERSION, 'gone/x.jsonl': 0}
    finally:
        connection.close()
    assert update(upgraded).files_read == 0  # backfilled once


def test_the_backfill_stops_at_its_window(tmp_path):
    write(main_path(tmp_path), main_text())
    write(agent_path(tmp_path), agent_text(), meta())
    old = (NOW - timedelta(weeks=store.BACKFILL_WEEKS, days=1)).timestamp()
    os.utime(main_path(tmp_path), (old, old))
    update(tmp_path)
    to_layout_2(tmp_path)
    result = update(tmp_path)
    assert (result.files_read, result.backfilled) == (1, 1)  # the agent; the old main transcript left as it was
    connection = store.read_store(tmp_path)
    assert connection is not None
    try:
        assert store.jobless_transcripts(connection) == 1 and store.jobless_transcripts(connection, OTHER_KEY) == 0
        paths = {row[0] for row in connection.execute('SELECT path FROM job_tokens')}
    finally:
        connection.close()
    assert paths == {f'{KEY}/session-1/subagents/agent-a.jsonl'}


# -- weights (spec item 6)

def test_the_weights_have_one_source_and_the_mod_names_it():
    assert store.INPUT_EQUIVALENT_WEIGHTS == {'uncached': 1, 'cache_write': 1.25, 'cache_read': 0.1, 'output': 5}
    row = {'uncached': 10, 'cache_write': 100, 'cache_read': 1000, 'output': 2}
    assert store.input_equivalent(row) == 10 + 125 + 100 + 10
    mod = (REPO / 'mods' / 'coordinator' / 'hooks' / 'agents.ts').read_text(encoding='utf-8')
    assert 'INPUT_EQUIVALENT_WEIGHTS' in mod
    for weight, field in (('1.25', 'cache_creation_input_tokens'), ('0.1', 'cache_read_input_tokens'),
                          ('5', 'output_tokens')):
        assert f'{weight} * usage.{field}' in mod


# -- fix round 1 (review .superpowers/j71-taskA-review.md)

def test_every_cli_form_of_a_close_or_a_current_is_an_event():
    # I1: sessions_base JOB_ACTIONS = done, drop, current, reopen; bare `job done|drop` and `--job-done`: the current.
    cases = {('job', 'j7', 'drop'): [('clear', 'j7')], ('job', 'j7', 'dropped'): [('clear', 'j7')],
             ('job', 'done'): [('clear', '')], ('job', 'drop'): [('clear', '')],
             ('status', '--job-done'): [('clear', '')], ('status', '--job-done', '--doing', 'x'): [('clear', '')],
             ('status', '--job-done=j6'): [('clear', 'j6')], ('job', 'j7', 'reopen'): [('current', 'j7')],
             ('go', '--entry=j4'): [('go', 'j4')], ('job', 'current'): [], ('job', 'new', 'Fix job done twice'): []}
    for args, events in cases.items():
        assert tokens.job_events(SESSIONS, {'args': list(args)}) == events, args


def test_a_bare_close_clears_the_current_job_and_reopen_makes_one_current(tmp_path):
    text = (event('m1', 1, 'g1', ['go', '--entry', 'j5'], 'Go: cleared.')
            + event('m2', 2, 'e1', ['status', '--job-done', '--next', 'j6'])  # j5 -> none
            + event('m3', 3, 'e2', ['job', 'j5', 'reopen'])  # none -> j5
            + event('m4', 4, 'e3', ['job', 'drop'])  # j5 -> none
            + plain_call('m5', at(5)))
    contribution, state = read(tmp_path, text)
    assert calls_by_job(contribution) == {'': 3, 'j5': 2} and state.job == ''


def test_only_the_sessions_py_command_of_a_shell_text_is_read():
    # M1: a grep of sessions.py names it, runs none of its commands.
    assert tokens.job_events('Bash', {'command': 'grep -n "job j5 done" C:/x/sessions.py'}) == []
    assert tokens.job_events('Bash', {'command': 'echo job j5 done; python sessions.py go --entry j6 | tail'}) == [
        ('go', 'j6')]


def test_a_command_the_sessions_tool_refused_takes_no_effect(tmp_path):
    # M2: the coordinator tool answers a refused command with a last line `(exit N)`, never is_error.
    text = (event('m1', 1, 'e1', ['job', 'j7', 'current'], 'No job j7.\n(exit 1)')
            + event('m2', 2, 'e2', ['job', 'j8', 'current'], 'j8 is current.\n(exit 0)')
            + plain_call('m3', at(3)))
    contribution, state = read(tmp_path, text)
    assert calls_by_job(contribution) == {'': 2, 'j8': 1} and state.job == 'j8'


def test_job_rows_on_a_store_not_yet_scanned_since_layout_2_are_empty(tmp_path):
    # M3: read_store opens a layout-2 store unmigrated: no job tables yet.
    write(main_path(tmp_path), main_text())
    update(tmp_path)
    to_layout_2(tmp_path)
    connection = store.read_store(tmp_path)
    assert connection is not None
    try:
        assert store.job_rows(connection) == [] and store.jobless_transcripts(connection) == 0
    finally:
        connection.close()


def test_a_copied_agent_call_in_another_transcript_does_not_take_the_agent(tmp_path):
    # M4: a fork copies the Agent call (same tool_use id) under another job: the parent's own call counts.
    write(main_path(tmp_path), main_text())
    fork = tmp_path / 'projects' / KEY / 'session-9.jsonl'
    write(fork, event('m1', 1, 'g1', ['go', '--entry', 'j9'], 'Go.')
          + plain_call('m2', at(3), tool_uses=[('ag1', 'Agent', {'prompt': 'Build it'})]))
    write(agent_path(tmp_path), agent_text(), meta())
    update(tmp_path)
    assert figures(tmp_path)[(KEY, 'j5')][3] == 1 and figures(tmp_path)[(KEY, 'j9')][3] == 0


def test_a_git_bash_path_folds_with_its_windows_form():
    # M5: folded only; repo-relative needs the project root, which the reader does not know.
    assert (tokens.read_key('/c/Dev/Sinter/README.md', windows_cwd=True) == tokens.read_key('C:/Dev/Sinter/readme.md')
            == 'c:/dev/sinter/readme.md')


# -- fix round 2 (re-review .superpowers/j71-taskA-rereview.md)

RUN = 'python ~/.claude/skills/sessions/sessions.py'


def with_cwd(text, cwd):
    """`text` with every entry's cwd `cwd`."""
    return ''.join(json.dumps({**json.loads(line), 'cwd': cwd}) + '\n' for line in text.splitlines())


def test_a_separator_inside_quotes_stays_in_its_word():
    # N1: --doing/--next free text holds `|`, `&`, `;`: only one outside quotes ends a command.
    cases = {f'{RUN} status --doing "review | fix" --job-done': [('clear', '')],
             f'{RUN} status --doing "A & B" --next j7 --job-done j5': [('clear', 'j5')],
             f"{RUN} status --doing 'x; y' --job-done j5 && {RUN} go --entry j6 || echo no": [('clear', 'j5'),
                                                                                             ('go', 'j6')]}
    for command, events in cases.items():
        for shell in ('Bash', 'PowerShell'):
            assert tokens.job_events(shell, {'command': command}) == events, (shell, command)


def test_a_continued_line_is_one_command_and_each_line_another():
    # N2: Bash continues a line with a backslash at its end, PowerShell with a backtick.
    for shell, mark in (('Bash', SLASH + '\n'), ('Bash', SLASH + '\r\n'), ('PowerShell', '`\n')):
        command = f'{RUN} status {mark}  --job-done j5'
        assert tokens.job_events(shell, {'command': command}) == [('clear', 'j5')], (shell, repr(command))
    command = f'{RUN} job j5 done\n{RUN} go --entry j6'
    assert tokens.job_events('Bash', {'command': command}) == [('clear', 'j5'), ('go', 'j6')]


def test_sessions_py_inside_a_quoted_word_runs_no_command_and_the_script_argument_does():
    # N3: a commit message or an echo naming a command runs none.
    for command in ('git commit -m "docs: sessions.py go --entry j6 now"', 'echo "run sessions.py job j6 current now"'):
        assert tokens.job_events('Bash', {'command': command}) == [], command
    python = windows('C:/Python313/python.exe')
    script = windows('C:/Users/u/.claude/skills/sessions/sessions.py')
    cases = {('PowerShell', f'& "{script}" job j7 current'): [('current', 'j7')],
             ('PowerShell', f'& "{python}" "{script}" job j7 current'): [('current', 'j7')],
             ('PowerShell', f'cd ..; python {script} job j7 drop'): [('clear', 'j7')],
             ('Bash', f'PYTHONUTF8=1 python3 {RUN[7:]} go --entry j6 2>&1 | tail -5'): [('go', 'j6')],
             ('Bash', '~/.claude/skills/sessions/sessions.py job j7 current'): [('current', 'j7')]}
    for (shell, command), events in cases.items():
        assert tokens.job_events(shell, {'command': command}) == events, (shell, repr(command))


def test_a_merge_makes_its_target_current_and_a_close_makes_the_promoted_job_current(tmp_path):
    # N4: sessions_work run_job: --merge closes the current job and makes its target current; closing the current
    # job names the one the store promoted (`Current: jN.`); closing another leaves the current one.
    assert tokens.job_events(SESSIONS, {'args': ['job', '--merge', 'j6']}) == [('current', 'j6')]
    assert tokens.job_events(SESSIONS, {'args': ['job', 'j5', '--merge=j6']}) == [('current', 'j6')]
    text = (event('m1', 1, 'g1', ['go', '--entry', 'j5'], 'Go: cleared.')
            + event('m2', 2, 'e1', ['job', '--merge', 'j6'], 'Merged j5 into j6, now current: T.')  # j5 -> j6
            + event('m3', 3, 'e2', ['job', 'j6', 'done'], 'Closed j6 (done): T. Current: j4.')  # j6 -> j4
            + event('m4', 4, 'e3', ['status', '--job-done'], 'Closed j4: T. Current: j2.\n')  # j4 -> j2
            + event('m5', 5, 'e4', ['job', 'j9', 'done'], 'Closed j9 (done): T. Current: j8.')  # not current: j2
            + plain_call('m6', at(6)))
    contribution, state = read(tmp_path, text)
    assert calls_by_job(contribution) == {'': 1, 'j5': 1, 'j6': 1, 'j4': 1, 'j2': 2} and state.job == 'j2'


def test_a_git_bash_drive_folds_only_in_a_windows_transcript(tmp_path):
    # N5: `/x/` is a drive in Git Bash on Windows only; a POSIX one-letter folder and WSL `/mnt/c/` stay as written.
    assert tokens.read_key('/w/a.py') == '/w/a.py' and tokens.read_key('/D/Foo') == '/D/Foo'
    assert tokens.read_key('/mnt/c/Dev/X.py', windows_cwd=True) == '/mnt/c/Dev/X.py'
    calls = read_call(1, 'r1', {'file_path': '/c/Dev/X.py'})
    posix, posix_state = read(tmp_path, calls, name='posix.jsonl')
    on_windows, windows_state = read(tmp_path, with_cwd(calls, windows('C:/Dev/Demo')), name='windows.jsonl')
    assert list(posix.reads) == [('', 0, '/c/Dev/X.py', '')]
    assert list(on_windows.reads) == [('', 0, 'c:/dev/x.py', '')]
    assert (posix_state.windows_cwd, windows_state.windows_cwd) == (False, True)
    assert tokens.ReadState.from_json(windows_state.to_json()).windows_cwd is True
    assert tokens.ReadState.from_json({'job': 'j5'}).windows_cwd is False  # a state stored before the field


def test_a_job_id_written_with_leading_zeros_is_the_same_job(tmp_path):
    # N6: the CLI reads j<N> as a number (JOB_HANDLE): j07 = j7.
    assert tokens.job_events(SESSIONS, {'args': ['job', 'j07', 'done']}) == [('clear', 'j7')]
    assert tokens.job_events(SESSIONS, {'args': ['go', '--entry', 'j007']}) == [('go', 'j7')]
    assert tokens.description_job('Review j07, then j7') == 'j7'
    text = event('m1', 1, 'g1', ['go', '--entry', 'j7'], 'Go.') + event('m2', 2, 'e1', ['job', 'j07', 'done'])
    _, state = read(tmp_path, text + plain_call('m3', at(3)))
    assert state.job == ''
    brief = user_text('Job: j07\n\nBuild it.', at(0)) + plain_call('a1', at(1))
    contribution, agent_state = read(tmp_path, brief, source('agent'), 'agent.jsonl')
    assert agent_state.brief_job == 'j7' and contribution.link is not None and contribution.link.brief_job == 'j7'


# -- final fix pass (.superpowers/j71-final-review.md, ledger A2, note on B M4)

SCRIPT = RUN.split(' ', 1)[1]


def test_a_quoted_separator_alone_is_a_word():
    for shell in ('Bash', 'PowerShell'):
        for word in ('"|"', "'|'", '";"', '"&&"'):
            command = f'{RUN} status --doing {word} --job-done j5'
            assert tokens.job_events(shell, {'command': command}) == [('clear', 'j5')], (shell, command)


def test_interpreter_options_before_the_script_still_run_it():
    for command in (f'python -X utf8 {SCRIPT} go --entry j6', f'python3 -u -W ignore {SCRIPT} go --entry j6',
                    f'py -3 {SCRIPT} go --entry j6', f'python -Xutf8 -B {SCRIPT} go --entry j6'):
        assert tokens.job_events('Bash', {'command': command}) == [('go', 'j6')], command
    for command in (f'python -m pytest {SCRIPT} go --entry j6', f'python -c "print(1)" {SCRIPT} go --entry j6'):
        assert tokens.job_events('Bash', {'command': command}) == [], command


def test_a_command_whose_first_word_is_not_python_or_the_script_runs_none():
    for command in (f'echo python {SCRIPT} job j6 current', f'echo {SCRIPT} job j6 current',
                    f'cd /w && echo {RUN} job j6 current', f'time python {SCRIPT} job j6 current'):
        assert tokens.job_events('Bash', {'command': command}) == [], command
    assert tokens.job_events('Bash', {'command': f'X=1 Y=2 {RUN} job j6 current'}) == [('current', 'j6')]


def test_an_unclosed_quote_drops_its_own_command_only():
    cases = {('Bash', f'{RUN} job j5 done; echo "it'): [('clear', 'j5')],
             ('Bash', f'{RUN} job j5 done --note "it'): [],
             ('Bash', f"{RUN} job j5 done  # it's done\n{RUN} go --entry j6"): [('clear', 'j5'), ('go', 'j6')],
             ('PowerShell', f"{RUN} job j5 done\ngit commit -m @'\nIt's done.\n'@"): [('clear', 'j5')],
             ('PowerShell', f"{RUN} job j5 done # it's done"): [('clear', 'j5')]}
    for (shell, command), events in cases.items():
        assert tokens.job_events(shell, {'command': command}) == events, (shell, repr(command))


def test_a_job_line_in_any_case_with_or_without_its_j_or_indented_names_the_job(tmp_path):
    # Note on B M4: one rule with the mod's hasJobLine (mods/coordinator/hooks/agents.ts JOB_LINE).
    for line in ('Job: J71', 'Job: 71', '  Job: j71', 'job:j71'):
        brief = user_text(f'{line}\n\nBuild it.', at(0)) + plain_call('a1', at(1))
        _, state = read(tmp_path, brief, source('agent'), 'agent.jsonl')
        assert state.brief_job == 'j71', line
    _, state = read(tmp_path, user_text('Job: none\n\nBuild it.', at(0)) + plain_call('a1', at(1)), source('agent'),
                    'agent.jsonl')
    assert state.brief_job == ''


def view(**given):
    """`tokens --jobs` (no --update): a foreground scan, then the report."""
    values = dict(update=False, detach=False, if_older=None, quiet=False, weekly_checks=False, json=False, weeks=None,
                  project=None, no_update=False, jobs=True)
    return argparse.Namespace(**{**values, **given})


def test_a_foreground_scan_leaves_the_backfill_to_a_detached_scan(tmp_path, monkeypatch, capsys):
    # Final review I2: the backfill re-reads every transcript of the window: minutes in a tool call.
    write(main_path(tmp_path), main_text())
    write(agent_path(tmp_path), agent_text(), meta())
    update(tmp_path)
    to_layout_2(tmp_path)
    monkeypatch.setattr(store, 'busy_reasons', lambda env: [])
    monkeypatch.chdir(tmp_path)
    reads, started = [], []
    real_read = store.read_file

    def counted(path, offset, state, source, end=None):
        reads.append(end)
        return real_read(path, offset, state, source, end=end)

    monkeypatch.setattr(store, 'read_file', counted)

    def start(claude, if_older):
        started.append((claude, if_older))
        return True

    line = 'job figures still filling: 2 transcripts waiting (a background scan is reading them)'
    for arguments in (view(), view(jobs=False)):
        assert store.run_tokens(tmp_path, {}, NOW, arguments, start_scan=start) == 0
        assert line in capsys.readouterr().out
    assert [end for end in reads if end is not None] == []  # no job-only pass ran
    assert started == [(tmp_path, None)] * 2
    assert update(tmp_path).backfilled == 2  # the detached scan's update does it
    started.clear()
    assert store.run_tokens(tmp_path, {}, NOW, view(), start_scan=start) == 0
    assert 'still filling' not in capsys.readouterr().out and started == []


def test_a_store_too_new_for_a_detached_scan_is_logged(tmp_path, monkeypatch):
    # Final review M1: a detached scan has no console: the refusal goes to tokens.log.
    write(main_path(tmp_path), main_text())
    update(tmp_path)
    connection = sqlite3.connect(store.db_path(tmp_path))
    connection.execute(f'PRAGMA user_version = {store.STORE_LAYOUT + 1}')
    connection.close()
    monkeypatch.setattr(store, 'busy_reasons', lambda env: [])
    arguments = argparse.Namespace(update=True, detach=False, if_older=None, quiet=True, weekly_checks=False)
    assert store.run_tokens(tmp_path, {}, NOW, arguments) == 1
    assert f'has layout {store.STORE_LAYOUT + 1}' in store.log_path(tmp_path).read_text(encoding='utf-8')
