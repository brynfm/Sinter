"""Tests for the token view's store (j743): every transcript read once, incrementally, into {claude}/sinter/tokens.db;
a later read adds to the same rows, a shrunk or rewound transcript is replaced, a gone one keeps its days, a new
definition version rescans what remains. The command holds while the machine is busy and runs one scan at a time."""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

import sessions_busy
import sessions_tokens as store
from sessions_base import State
from tokens_fixtures import at, response, tool_result, user_text

NOW = datetime(2026, 10, 29, 12, 0, tzinfo=timezone.utc)
KEY = 'demo-key'


def main_text():
    return (user_text('please look', at(0))
            + response('m1', at(1), 3, 4000, 0, [5, 300], tool_uses=[('t1', 'Read', {'file': 'a'})])
            + tool_result('t1', 'x' * 900, at(2))
            + response('m2', at(3), 2, 500, 4003, [8, 8, 120], text='done'))


def agent_text():
    return (user_text('do the task', at(10))
            + response('a1', at(11), 3, 6000, 0, [4, 250], effort='', tool_uses=[('t9', 'Grep', {'p': 'q'})])
            + tool_result('t9', 'y' * 600, at(12))
            + response('a2', at(13), 1, 400, 6003, [7, 90], effort=''))


def main_path(claude):
    return claude / 'projects' / KEY / 'session-1.jsonl'


def agent_path(claude):
    return claude / 'projects' / KEY / 'session-1' / 'subagents' / 'agent-abc.jsonl'


def write(path, text, meta=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    if meta is not None:
        path.with_name(path.name.removesuffix('.jsonl') + '.meta.json').write_text(json.dumps(meta), encoding='utf-8')


def append(path, text):
    with open(path, 'ab') as handle:
        handle.write(text.encode('utf-8'))
    stamp = path.stat().st_mtime + 2  # a later mtime, as a real append makes, however coarse the clock
    os.utime(path, (stamp, stamp))


def seed(claude):
    write(main_path(claude), main_text())
    write(agent_path(claude), agent_text(), {'agentType': 'lean-worker', 'model': 'sonnet', 'effort': 'high'})


def update(claude):
    return store.update(claude, NOW, 55)


def dump(claude):
    """Every stored number, path by path, without the open read state."""
    connection = store.read_store(claude)
    assert connection is not None
    try:
        tables = {}
        for table in ('buckets', 'categories', 'cache', 'input_histogram', 'agents', 'skipped'):
            rows = connection.execute(f'SELECT * FROM {table}').fetchall()
            tables[table] = sorted(tuple(row) for row in rows)
        return tables
    finally:
        connection.close()


def totals(claude, path=None):
    connection = store.read_store(claude)
    try:
        where, values = ('WHERE path = ?', (path,)) if path else ('', ())
        return connection.execute(f'SELECT SUM(calls), SUM(uncached + cache_write + cache_read), SUM(output) '
                                  f'FROM buckets {where}', values).fetchone()
    finally:
        connection.close()


def args(**given):
    defaults = {'update': True, 'detach': False, 'if_older': None, 'quiet': True}
    return argparse.Namespace(**{**defaults, **given})


def free(monkeypatch):
    monkeypatch.setattr(store, 'busy_reasons', lambda env: [])


def env_for(claude):
    return {'CLAUDE_CONFIG_DIR': str(claude)}


def test_update_in_two_runs_equals_one(tmp_path):
    whole, halves = tmp_path / 'whole', tmp_path / 'halves'
    seed(whole)
    main, agent = main_text(), agent_text()
    # Cut both mid-response (between a response's entries) and mid-line.
    main_cut = main.index('"m2"')
    main_cut = main.index('\n', main_cut) + 1 + 40
    agent_cut = agent.index('"a1"')
    agent_cut = agent.index('\n', agent_cut) + 1  # after a1's first entry: its output 4 -> 250 arrives later
    write(main_path(halves), main[:main_cut])
    write(agent_path(halves), agent[:agent_cut], {'agentType': 'lean-worker', 'model': 'sonnet', 'effort': 'high'})
    first = update(halves)
    assert first.files_read == 2
    append(main_path(halves), main[main_cut:])
    append(agent_path(halves), agent[agent_cut:])
    second = update(halves)
    assert second.files_read == 2 and second.rescanned == 0
    assert first.bytes_read + second.bytes_read == len(main.encode()) + len(agent.encode())
    one = update(whole)
    assert one.files_read == 2
    assert dump(halves) == dump(whole)
    assert update(halves).files_read == 0  # nothing changed: nothing opened


def test_the_agent_row_carries_meta_and_first_input(tmp_path):
    seed(tmp_path)
    update(tmp_path)
    rows = dump(tmp_path)
    (agent,) = rows['agents']
    assert agent[0] == f'{KEY}/session-1/subagents/agent-abc.jsonl'
    assert 'agent:lean-worker' in agent and 'high' in agent
    kinds = {row[3] for row in rows['buckets']}
    assert kinds == {'main', 'agent:lean-worker'}


def test_a_deleted_transcript_keeps_its_days(tmp_path):
    seed(tmp_path)
    update(tmp_path)
    before = dump(tmp_path)
    agent_path(tmp_path).unlink()
    result = update(tmp_path)
    assert result.files_read == 0 and result.vanished == 0
    assert dump(tmp_path) == before


def test_a_shrunk_transcript_is_replaced_not_doubled(tmp_path):
    seed(tmp_path)
    update(tmp_path)
    path = f'{KEY}/session-1.jsonl'
    calls, input_total, _ = totals(tmp_path, path)
    assert calls == 2
    shorter = user_text('again', at(0)) + response('n1', at(1), 3, 4000, 0, [5, 300])
    write(main_path(tmp_path), shorter)
    result = update(tmp_path)
    assert result.rescanned == 1
    assert totals(tmp_path, path) == (1, 4003, 300)


def test_a_rewound_mtime_is_replaced_not_doubled(tmp_path):
    seed(tmp_path)
    update(tmp_path)
    path = main_path(tmp_path)
    before = totals(tmp_path, f'{KEY}/session-1.jsonl')
    stamp = path.stat().st_mtime - 100
    os.utime(path, (stamp, stamp))
    assert update(tmp_path).rescanned == 1
    assert totals(tmp_path, f'{KEY}/session-1.jsonl') == before


def test_a_transcript_vanishing_mid_run_is_skipped_and_kept(tmp_path, monkeypatch):
    seed(tmp_path)
    update(tmp_path)
    before = dump(tmp_path)
    listed = store.list_transcripts(tmp_path / 'projects')
    agent_path(tmp_path).unlink()  # listed, then deleted before it is read (the mod's daily tidy)
    append(main_path(tmp_path), user_text('more', at(20)))
    monkeypatch.setattr(store, 'list_transcripts', lambda projects: listed)
    result = update(tmp_path)
    assert result.vanished == 1 and result.files_read == 1
    after = dump(tmp_path)
    assert after['agents'] == before['agents']
    agent_rows = [row for row in before['buckets'] if row[3] != 'main']
    assert [row for row in after['buckets'] if row[3] != 'main'] == agent_rows


def test_busy_exits_75_and_writes_nothing(tmp_path, monkeypatch, capsys):
    seed(tmp_path)
    monkeypatch.setattr(store, 'busy_reasons', lambda env: ['CPU at 97%'])
    assert store.run_tokens(tmp_path, env_for(tmp_path), NOW, args()) == sessions_busy.MACHINE_BUSY == 75
    assert not (tmp_path / 'sinter').exists()
    out = capsys.readouterr().out
    assert out.count('\n') == 1 and 'CPU at 97%' in out


def test_a_running_scan_refuses_a_second_and_a_stale_lock_is_taken(tmp_path, monkeypatch, capsys):
    seed(tmp_path)
    free(monkeypatch)
    lock = tmp_path / 'sinter' / 'tokens.lock'
    lock.parent.mkdir(parents=True)
    lock.write_text(json.dumps({'pid': 4242, 'start': 7}), encoding='utf-8')
    monkeypatch.setattr(store, 'process_state', lambda pid, start: State.RUNNING)
    assert store.run_tokens(tmp_path, env_for(tmp_path), NOW, args()) == 0
    assert capsys.readouterr().out == 'A token scan already runs (pid 4242).\n'
    assert not store.db_path(tmp_path).exists() and lock.exists()
    monkeypatch.setattr(store, 'process_state', lambda pid, start: State.GONE)
    assert store.run_tokens(tmp_path, env_for(tmp_path), NOW, args()) == 0
    assert capsys.readouterr().out == ''  # --quiet: nothing on success
    assert store.last_update(tmp_path) == NOW
    assert not lock.exists()  # released


def test_a_lock_being_written_holds_and_old_junk_is_taken(tmp_path, monkeypatch, capsys):
    seed(tmp_path)
    free(monkeypatch)
    lock = tmp_path / 'sinter' / 'tokens.lock'
    lock.parent.mkdir(parents=True)
    lock.write_text('', encoding='utf-8')  # a scan between creating its lock and writing its pid
    assert store.run_tokens(tmp_path, env_for(tmp_path), NOW, args()) == 0
    assert capsys.readouterr().out == 'A token scan already runs.\n'
    assert not store.db_path(tmp_path).exists()
    stamp = lock.stat().st_mtime - 60
    os.utime(lock, (stamp, stamp))  # still empty a minute on: junk
    assert store.run_tokens(tmp_path, env_for(tmp_path), NOW, args()) == 0
    assert store.last_update(tmp_path) == NOW and not lock.exists()


def test_the_lock_is_held_while_a_scan_runs(tmp_path, monkeypatch):
    seed(tmp_path)
    free(monkeypatch)
    seen = []

    def scan(claude, now, warm, backfill=True):
        seen.append(json.loads((claude / 'sinter' / 'tokens.lock').read_text(encoding='utf-8'))['pid'])
        return store.UpdateResult(0, 0, 0, 0)

    monkeypatch.setattr(store, 'update', scan)
    assert store.run_tokens(tmp_path, env_for(tmp_path), NOW, args()) == 0
    assert seen == [os.getpid()]


def test_detach_returns_at_once(tmp_path, monkeypatch):
    seed(tmp_path)
    launched = []

    class FakePopen:
        def __init__(self, command, **options):
            launched.append((command, options))

    monkeypatch.setattr(store.subprocess, 'Popen', FakePopen)
    monkeypatch.setattr(store, 'update', lambda *a: (_ for _ in ()).throw(AssertionError('scanned in-process')))
    monkeypatch.setattr(store, 'busy_reasons', lambda env: (_ for _ in ()).throw(AssertionError('busy in-process')))
    assert store.run_tokens(tmp_path, env_for(tmp_path), NOW, args(detach=True, if_older=60)) == 0
    ((command, options),) = launched
    command = command[command.index(sys.executable):]
    assert command[1].endswith('sessions.py')
    assert command[2:] == ['tokens', '--update', '--quiet', '--weekly-checks', '--if-older', '60']
    assert options['env']['CLAUDE_CONFIG_DIR'] == str(tmp_path)
    assert options['stdin'] == options['stdout'] == options['stderr'] == subprocess.DEVNULL
    assert not store.db_path(tmp_path).exists()


def test_the_detached_launch_lowers_priority_without_preexec(tmp_path, monkeypatch):
    launched = []

    class FakePopen:
        def __init__(self, command, **options):
            launched.append((command, options))

    monkeypatch.setattr(store.subprocess, 'Popen', FakePopen)
    monkeypatch.setattr(store.shutil, 'which', lambda name: '/usr/bin/nice' if name == 'nice' else None)
    assert store.start_detached_update(tmp_path, None, platform='win32')
    assert store.start_detached_update(tmp_path, None, platform='linux')
    monkeypatch.setattr(store.shutil, 'which', lambda name: None)
    assert store.start_detached_update(tmp_path, None, platform='linux')
    (windows, windows_options), (posix, posix_options), (bare, bare_options) = launched
    assert windows[0] == sys.executable
    flags = windows_options['creationflags']
    assert flags & 0x00000008 and flags & 0x08000000 and flags & 0x00004000  # detached, no window, below normal
    assert posix[:4] == ['/usr/bin/nice', '-n', '10', sys.executable]
    assert bare[0] == sys.executable  # no nice on the machine: normal priority, still its own session
    for options in (posix_options, bare_options):
        assert options['start_new_session'] is True and 'preexec_fn' not in options and 'creationflags' not in options


def test_if_older_skips_a_fresh_store(tmp_path, monkeypatch):
    seed(tmp_path)
    free(monkeypatch)
    assert store.run_tokens(tmp_path, env_for(tmp_path), NOW, args()) == 0
    before = dump(tmp_path)
    append(main_path(tmp_path), response('m3', at(30), 1, 100, 4500, [50]))
    soon = NOW + timedelta(minutes=30)
    assert store.run_tokens(tmp_path, env_for(tmp_path), soon, args(if_older=60)) == 0
    assert dump(tmp_path) == before and store.last_update(tmp_path) == NOW
    later = NOW + timedelta(minutes=61)
    assert store.run_tokens(tmp_path, env_for(tmp_path), later, args(if_older=60)) == 0
    assert dump(tmp_path) != before and store.last_update(tmp_path) == later


def test_a_new_definition_version_rescans_present_and_keeps_gone(tmp_path, monkeypatch):
    seed(tmp_path)
    update(tmp_path)
    before = dump(tmp_path)
    agent_path(tmp_path).unlink()
    monkeypatch.setattr(store, 'DEFINITION_VERSION', store.DEFINITION_VERSION + 1)
    result = update(tmp_path)
    assert result.rescanned == 1 and result.files_read == 1
    main_rows = f'{KEY}/session-1.jsonl'
    connection = store.read_store(tmp_path)
    try:
        versions = dict(connection.execute('SELECT kind, MAX(version) FROM buckets GROUP BY kind').fetchall())
        agent_version = connection.execute('SELECT version FROM agents').fetchone()[0]
    finally:
        connection.close()
    assert versions == {'main': store.DEFINITION_VERSION, 'agent:lean-worker': store.DEFINITION_VERSION - 1}
    assert agent_version == store.DEFINITION_VERSION - 1
    assert totals(tmp_path, main_rows) == (2, 3 + 4000 + 2 + 500 + 4003, 420)  # replaced, not doubled
    after = dump(tmp_path)
    assert after['agents'] == before['agents']


def test_read_store_creates_no_file(tmp_path):
    assert store.read_store(tmp_path) is None
    assert store.last_update(tmp_path) is None
    assert not (tmp_path / 'sinter').exists()


def test_busy_reasons_matches_run_busy(tmp_path, capsys):
    (tmp_path / 'settings.json').write_text(json.dumps(
        {'pluginConfigs': {'coordinator@sinter-mods': {'options': {'heavyPrograms': 'Blender, Resolve-*'}}}}),
        encoding='utf-8')
    env = env_for(tmp_path)
    cases = [(['explorer', 'Resolve-Studio'], {'cpu': 10.0, 'memory': 40.0, 'gpu': 3.0}),
             (['explorer'], {'cpu': 99.0, 'memory': 96.0, 'gpu': None}),
             ([], {'cpu': 10.0, 'memory': 40.0, 'gpu': 3.0})]
    for running, load in cases:
        reasons = sessions_busy.busy_reasons(env, processes=lambda: list(running), load=lambda: dict(load))
        assert capsys.readouterr().out == ''
        sessions_busy.run_busy(env, True, processes=lambda: list(running), load=lambda: dict(load),
                               processes_top=dict, headroom=lambda: (None, None))
        said = json.loads(capsys.readouterr().out)['reasons']  # busy drops CPU and GPU load; the token scan keeps them
        assert said == [reason for reason in reasons if not reason.startswith(('CPU at', 'GPU at'))]
    assert reasons == []


# -- fix round 1 (review-t2.md)

def test_two_takers_of_a_stale_lock_one_wins(tmp_path, monkeypatch):
    lock = store.lock_path(tmp_path)
    lock.parent.mkdir(parents=True)
    stale = json.dumps({'pid': 4242, 'start': 7})
    lock.write_text(stale, encoding='utf-8')
    first, started = [], []

    def state(pid, start):
        if pid == 4242 and not started:  # B has read the stale lock; A takes it over before B acts
            started.append(True)
            first.append(store._take_lock(tmp_path))
            return State.GONE
        return State.GONE if pid == 4242 else State.RUNNING

    monkeypatch.setattr(store, 'process_state', state)
    second = store._take_lock(tmp_path)
    assert first == [None]  # A won
    assert second == os.getpid()  # B saw A's lock and backed off
    assert json.loads(lock.read_text(encoding='utf-8'))['pid'] == os.getpid()  # A's lock is in place
    assert sorted(path.name for path in lock.parent.iterdir()) == ['tokens.lock']  # nothing left aside


def test_a_stale_lock_gone_before_the_takeover_backs_off(tmp_path, monkeypatch):
    lock = store.lock_path(tmp_path)
    lock.parent.mkdir(parents=True)
    lock.write_text(json.dumps({'pid': 4242}), encoding='utf-8')

    def state(pid, start):
        lock.unlink()  # another scan renamed it aside in the meantime
        return State.GONE

    monkeypatch.setattr(store, 'process_state', state)
    assert store._take_lock(tmp_path) == 0
    assert not lock.exists()


def test_a_failing_transcript_is_counted_logged_and_the_rest_stored(tmp_path, monkeypatch):
    seed(tmp_path)
    real = store.read_file

    def flaky(path, offset, state, source):
        if path.name.startswith('agent-'):
            raise ValueError('reader bug on an odd line')
        return real(path, offset, state, source)

    monkeypatch.setattr(store, 'read_file', flaky)
    result = update(tmp_path)
    assert (result.files_read, result.failed) == (1, 1)
    assert store.last_update(tmp_path) == NOW
    rows = dump(tmp_path)
    assert rows['agents'] == [] and {row[3] for row in rows['buckets']} == {'main'}
    log = (tmp_path / 'sinter' / 'tokens.log').read_text(encoding='utf-8')
    assert 'agent-abc.jsonl' in log and 'ValueError: reader bug on an odd line' in log
    monkeypatch.setattr(store, 'read_file', real)
    retried = update(tmp_path)  # its row was never written: the next scan reads it
    assert (retried.files_read, retried.failed) == (1, 0)
    assert len(dump(tmp_path)['agents']) == 1


def test_the_log_keeps_its_last_200_lines(tmp_path, monkeypatch):
    seed(tmp_path)
    log = tmp_path / 'sinter' / 'tokens.log'
    log.parent.mkdir(parents=True)
    log.write_text(''.join(f'old {number}\n' for number in range(250)), encoding='utf-8')
    monkeypatch.setattr(store, 'read_file', lambda *a: (_ for _ in ()).throw(RuntimeError('boom')))
    assert update(tmp_path).failed == 2
    lines = log.read_text(encoding='utf-8').splitlines()
    assert len(lines) == 200 and lines[0] == 'old 52' and 'RuntimeError: boom' in lines[-1]


def test_a_failing_update_in_the_command_is_logged(tmp_path, monkeypatch, capsys):
    seed(tmp_path)
    free(monkeypatch)
    monkeypatch.setattr(store, 'update', lambda *a: (_ for _ in ()).throw(sqlite3.DatabaseError('disk image')))
    assert store.run_tokens(tmp_path, env_for(tmp_path), NOW, args()) == 1
    assert 'DatabaseError: disk image' in (tmp_path / 'sinter' / 'tokens.log').read_text(encoding='utf-8')
    assert 'tokens.log' in capsys.readouterr().out
    assert not store.lock_path(tmp_path).exists()


def test_a_read_changes_nothing_in_an_existing_store(tmp_path):
    seed(tmp_path)
    update(tmp_path)
    before, data = dump(tmp_path), store.db_path(tmp_path).read_bytes()
    connection = store.read_store(tmp_path)
    try:
        connection.execute('PRAGMA query_only = 0')  # a read-only open, not a promise the connection can lift
        with pytest.raises(sqlite3.OperationalError):
            connection.execute("INSERT INTO meta (name, value) VALUES ('x', 'y')")
    finally:
        connection.close()
    assert store.last_update(tmp_path) == NOW
    assert dump(tmp_path) == before and store.db_path(tmp_path).read_bytes() == data


def test_a_rewritten_transcript_is_read_again_from_the_start(tmp_path):
    seed(tmp_path)
    update(tmp_path)
    other = tmp_path / 'other'
    rewritten = (user_text('a different start, longer than the old file ' * 100, at(0))
                 + response('r1', at(1), 7, 2000, 0, [9, 400]) + response('r2', at(2), 1, 300, 2007, [50]))
    assert len(rewritten.encode()) > main_path(tmp_path).stat().st_size
    write(main_path(tmp_path), rewritten)
    stamp = main_path(tmp_path).stat().st_mtime + 5
    os.utime(main_path(tmp_path), (stamp, stamp))  # larger and newer: neither a shrink nor a rewind
    result = update(tmp_path)
    assert result.rescanned == 1
    write(main_path(other), rewritten)
    update(other)
    path = f'{KEY}/session-1.jsonl'
    assert totals(tmp_path, path) == totals(other, path) == (2, 7 + 2000 + 1 + 300 + 2007, 450)


def test_a_store_from_a_newer_layout_is_refused(tmp_path, capsys, monkeypatch):
    seed(tmp_path)
    update(tmp_path)
    connection = sqlite3.connect(store.db_path(tmp_path))
    assert connection.execute('PRAGMA user_version').fetchone()[0] == store.STORE_LAYOUT == 3
    connection.execute('PRAGMA user_version = 99')
    connection.commit()
    connection.close()
    with pytest.raises(store.StoreTooNew):
        store.read_store(tmp_path)
    with pytest.raises(store.StoreTooNew):
        update(tmp_path)
    free(monkeypatch)
    assert store.run_tokens(tmp_path, env_for(tmp_path), NOW, args()) == 1
    out = capsys.readouterr().out
    assert out.count('\n') == 1 and 'layout 99' in out


def test_a_store_from_before_layouts_gains_the_tail_column(tmp_path):
    seed(tmp_path)
    store.db_path(tmp_path).parent.mkdir(parents=True)
    connection = sqlite3.connect(store.db_path(tmp_path))
    connection.execute('CREATE TABLE transcripts (path TEXT PRIMARY KEY, version INTEGER NOT NULL, offset INTEGER '
                       'NOT NULL, size INTEGER NOT NULL, mtime REAL NOT NULL, state TEXT NOT NULL)')
    connection.execute("INSERT INTO transcripts VALUES ('gone/x.jsonl', 1, 10, 10, 1.0, '{}')")
    connection.commit()
    connection.close()
    result = update(tmp_path)
    assert result.files_read == 2
    connection = store.read_store(tmp_path)
    try:
        assert connection.execute('PRAGMA user_version').fetchone()[0] == store.STORE_LAYOUT
        rows = dict(connection.execute('SELECT path, tail FROM transcripts').fetchall())
    finally:
        connection.close()
    assert rows['gone/x.jsonl'] == '' and all(rows[name] for name in rows if name != 'gone/x.jsonl')


def test_an_unchanged_transcript_without_a_tail_gains_one_and_resumes(tmp_path):
    # Final review M1: rows from layout 0 carry tail ''; an unchanged file's tail is written at the next scan, so its
    # first growth resumes where it stopped instead of reading it all again.
    seed(tmp_path)
    update(tmp_path)
    connection = store.open_store(tmp_path)
    connection.execute("UPDATE transcripts SET tail = ''")
    connection.close()
    assert update(tmp_path).files_read == 0
    connection = store.read_store(tmp_path)
    try:
        rows = connection.execute('SELECT path, offset, tail FROM transcripts').fetchall()
    finally:
        connection.close()
    assert len(rows) == 2
    assert all(tail == store._tail(tmp_path / 'projects' / path, offset) != '' for path, offset, tail in rows)
    append(main_path(tmp_path), response('m3', at(5), 2, 100, 4505, [40]))
    result = update(tmp_path)
    assert (result.files_read, result.rescanned) == (1, 0)


def test_if_older_is_checked_again_once_the_lock_is_held(tmp_path, monkeypatch):
    seed(tmp_path)
    free(monkeypatch)
    real_update, real_take = store.update, store._take_lock
    scans = []

    def take(claude):
        real_update(claude, NOW, 55)  # another scan finished between the first check and the lock
        return real_take(claude)

    monkeypatch.setattr(store, '_take_lock', take)
    monkeypatch.setattr(store, 'update', lambda *a: scans.append(a))
    later = NOW + timedelta(minutes=1)
    assert store.run_tokens(tmp_path, env_for(tmp_path), later, args(if_older=60)) == 0
    assert scans == [] and store.last_update(tmp_path) == NOW
    assert not store.lock_path(tmp_path).exists()


TEST_COLUMNS = 'SUM(test_runs), SUM(test_wait_seconds), SUM(test_runs_long), SUM(test_background)'


def test_test_runs_reach_the_calls_bucket_row(tmp_path):
    text = (user_text('run them', at(0))
            + response('m1', at(1), 3, 4000, 0, [5, 300], tool_uses=[('t1', 'Bash', {'command': 'pytest -q'})])
            + tool_result('t1', 'ok', at(5))
            + response('m2', at(6), 2, 500, 4003, [8], tool_uses=[('t2', 'Bash', {'command': 'pytest -q',
                                                                                  'run_in_background': True})])
            + tool_result('t2', 'started', at(6.1)))
    write(main_path(tmp_path), text)
    update(tmp_path)
    connection = store.read_store(tmp_path)
    try:
        assert connection.execute(f'SELECT {TEST_COLUMNS} FROM buckets').fetchone() == (1, 240, 1, 1)
    finally:
        connection.close()


def test_a_layout_1_store_gains_the_test_columns_and_keeps_its_rows(tmp_path):
    store.db_path(tmp_path).parent.mkdir(parents=True)
    connection = sqlite3.connect(store.db_path(tmp_path))
    connection.execute('CREATE TABLE transcripts (path TEXT PRIMARY KEY, version INTEGER NOT NULL, offset INTEGER '
                       "NOT NULL, size INTEGER NOT NULL, mtime REAL NOT NULL, state TEXT NOT NULL, tail TEXT NOT NULL "
                       "DEFAULT '')")
    connection.execute(  # layout 1's buckets: no test columns
        'CREATE TABLE buckets (path TEXT NOT NULL, day TEXT NOT NULL, project TEXT NOT NULL, kind TEXT NOT NULL, '
        'model TEXT NOT NULL, effort TEXT NOT NULL, calls INTEGER NOT NULL, uncached INTEGER NOT NULL, '
        'cache_write INTEGER NOT NULL, cache_read INTEGER NOT NULL, output INTEGER NOT NULL, compactions INTEGER '
        'NOT NULL, compaction_pre INTEGER NOT NULL, version INTEGER NOT NULL, '
        'PRIMARY KEY (path, day, project, kind, model, effort))')
    connection.execute("INSERT INTO transcripts VALUES ('gone/x.jsonl', 3, 10, 10, 1.0, '{}', 'abc')")
    connection.execute("INSERT INTO buckets VALUES ('gone/x.jsonl', '2026-10-01', 'demo', 'main', 'm', 'high', "
                       '4, 1, 2, 3, 9, 0, 0, 3)')
    connection.execute('PRAGMA user_version = 1')
    connection.commit()
    connection.close()
    seed(tmp_path)
    assert update(tmp_path).files_read == 2
    connection = store.read_store(tmp_path)
    try:
        assert connection.execute('PRAGMA user_version').fetchone()[0] == store.STORE_LAYOUT == 3
        kept = connection.execute(f"SELECT calls, output, {TEST_COLUMNS} FROM buckets WHERE path = 'gone/x.jsonl'")
        assert kept.fetchone() == (4, 9, 0, 0, 0, 0)
        assert connection.execute('SELECT COUNT(*) FROM buckets').fetchone()[0] == 3
    finally:
        connection.close()


def test_read_store_opens_a_share_by_the_empty_authority_uri(monkeypatch):
    """j661: SQLite refuses file://server/...; a share needs file:////server/.... resolve, is_file stubbed: no network."""
    opened = []

    class Refused(Exception):
        pass

    def connect(target, **_):
        opened.append(target)
        raise Refused

    share = store.Path('//server/share/state/tokens.db')
    monkeypatch.setattr(store, 'db_path', lambda claude: share)
    monkeypatch.setattr(store.sqlite3, 'connect', connect)
    monkeypatch.setattr(store.Path, 'resolve', lambda self, strict=False: self)
    monkeypatch.setattr(store.Path, 'is_file', lambda self: True)
    with pytest.raises(Refused):
        store.read_store(store.Path('//server/share/claude'))
    assert opened == ['file:////server/share/state/tokens.db?mode=ro']
