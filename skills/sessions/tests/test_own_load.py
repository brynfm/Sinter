"""j497 T5: own-tree verdict and `busy`. A session whose own child processes burn more threads than the limit gets its
next heavy start held (exit 75). Synthetic snapshots only: the conftest stub keeps the real process list out."""
import importlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import sessions
import sessions_directory
import sessions_own_load
from sessions_own_load import Proc, read_own, update_own

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
ROOT = Proc(100, 1, 1000.0, 3.0, 'claude.exe')
LOW = {'cpu': 10.0, 'memory': 40.0, 'gpu': 3.0}


def shots(at):
    """Two snapshots, the first stored as the look at `at`: two children of the root use 20 s of CPU each between them;
    a pid reused before its named parent started, one gone by the second look and one whose start changed before the
    first look never count."""
    first = [ROOT, Proc(101, 100, 1001.0, 10.0, 'builder.exe'), Proc(102, 101, 1002.0, 5.0, 'worker.exe'),
             Proc(103, 100, 900.0, 50.0, 'reused.exe'), Proc(104, 100, 1003.0, 1.0, 'gone.exe'),
             Proc(105, 100, 1004.0, 1.0, 'restarted.exe')]
    second = [ROOT, Proc(101, 100, 1001.0, 30.0, 'builder.exe'), Proc(102, 101, 1002.0, 25.0, 'worker.exe'),
              Proc(103, 100, 900.0, 500.0, 'reused.exe'), Proc(105, 100, at - 1.0, 90.0, 'restarted.exe')]
    return first, second


def feed(monkeypatch, *snapshots):
    queue = list(snapshots)
    monkeypatch.setattr(sessions_own_load, 'snapshot', lambda: queue.pop(0))
    monkeypatch.setattr(sessions_own_load, 'sleep', lambda seconds: None)  # the in-call sample's window stays 1.0 s
    return queue


def test_own_verdict(monkeypatch):
    for session_id, limit, held in (('s7', '7', True), ('s8', '8', False)):  # 8.0 threads: over means past the limit
        env = {**os.environ, 'SINTER_OWN_THREADS': limit}
        first, second = shots(2000.0)
        later = 2205.0  # 200 s on: the stored look is stale; a child born in the sample counts whole
        third = [ROOT, Proc(101, 100, 1001.0, 33.0, 'builder.exe'), Proc(102, 101, 1002.0, 28.0, 'worker.exe'),
                 Proc(106, 100, later + 0.5, 2.0, 'new.exe')]
        feed(monkeypatch, first, first, first, second, second, third)
        sampled = update_own(env, session_id, 100, now=1999.0)  # first call: a 1 s sample in the call, stored at 2000
        assert sampled is not None and sampled.threads == 0.0 and sampled.over is False
        again = update_own(env, session_id, 100, now=2002.0)  # under 5 s: the stored verdict, baseline kept
        assert again == sessions_own_load.OwnLoad(0.0, False, [])
        load = update_own(env, session_id, 100, now=2005.0)
        assert load is not None and load.threads == 8.0 and load.over is held, (limit, load)
        assert load.names == ['builder.exe', 'worker.exe']
        stored = json.loads(sessions_own_load.own_file(env, session_id).read_text(encoding='utf-8'))
        assert stored['at'] == 2005.0 and stored['over'] is held and 'builder.exe' not in json.dumps(stored)
        stale = update_own(env, session_id, 100, now=later)  # 3 + 3 + 2 (new.exe, whole) over the 1 s sample
        assert stale is not None and stale.threads == 8.0 and stale.over is held, (limit, stale)
        assert stale.names == ['builder.exe', 'worker.exe', 'new.exe']
    feed(monkeypatch, [Proc(101, 100, 1001.0, 30.0, 'builder.exe')])
    assert update_own(env, 's9', 100, now=2010.0) is None  # the root is not in the snapshot: no verdict


def caller(monkeypatch, tmp_path):
    """A session record (pid 100) for find_caller; its look stored 10 s ago (4 threads since: limit 3 holds)."""
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'claude'), 'SINTER_PLACES_DIR': str(tmp_path / 'places'),
           'SINTER_OWN_THREADS': '3'}
    monkeypatch.setattr(sessions_directory, 'find_caller',
                        lambda root, env, need_records=True: SimpleNamespace(own=SimpleNamespace(pid=100, session_id='s1')))
    real = sessions.run_busy
    monkeypatch.setattr('sessions_busy.run_busy', lambda env, as_json, ignore_disk, own=None: real(
        env, as_json, ignore_disk, processes=lambda: [], load=lambda: dict(LOW), machine=lambda: ([], None),
        processes_top=lambda: {}, headroom=lambda: (None, None), own=own))
    at = NOW.timestamp() - 11.0
    monkeypatch.setattr(sessions_own_load, 'clock', lambda: NOW.timestamp())  # busy's look 10 s after the stored one, whatever the machine's load
    first, second = shots(at + 1.0)
    feed(monkeypatch, first, first)
    assert update_own(env, 's1', 100, now=at) is not None  # the in-call sample: stored at at + 1 s
    return env, feed(monkeypatch, second)


def test_busy_plain_holds_own(monkeypatch, tmp_path, capsys):
    env, _ = caller(monkeypatch, tmp_path)
    assert sessions.main(['busy'], env, NOW) == 75
    out = capsys.readouterr().out
    assert out.startswith('Free:')  # the machine's verdict first, unchanged
    assert "Held: this session's own processes use 4.0 threads (limit 3): builder.exe, worker.exe." in out


def test_busy_json_machine_only(monkeypatch, tmp_path, capsys):
    env, unread = caller(monkeypatch, tmp_path)
    assert sessions.main(['busy', '--json'], env, NOW) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown['busy'] is False and 'over' not in shown and unread  # no own snapshot taken
    assert sessions.main(['busy', '--own', '--json'], env, NOW) == 75
    own = json.loads(capsys.readouterr().out)
    assert own['over'] is True and own['limit'] == 3 and 'builder.exe' in own['line'] and 3.9 < own['threads'] < 4.1


def test_tick_own_part(monkeypatch, tmp_path, capsys):
    """j497 T6: ticks store the session's looks, dated at the part, never sleeping (the tick's time limit is shared).
    A look up to OWN_TICK_WINDOW_SECONDS old gives a verdict (ticks run over OWN_FRESH_SECONDS apart); older: a new
    look, none. read_own: the verdict up to OWN_READ_FRESH_SECONDS; stale, ahead of the clock, half-written: None."""
    env, _ = caller(monkeypatch, tmp_path)  # limit 3
    own_file = sessions_own_load.own_file(env, 's1')
    own_file.unlink()  # no look yet: the first tick stores one, no verdict
    start = NOW.timestamp()
    first, second = shots(start)
    burst = [ROOT, Proc(101, 100, 1001.0, 430.0, 'builder.exe'), Proc(102, 101, 1002.0, 25.0, 'worker.exe')]

    def no_sleep(seconds):
        raise AssertionError('the tick part slept')

    feed(monkeypatch, first, second, burst, burst)
    monkeypatch.setattr(sessions_own_load, 'sleep', no_sleep)
    tick = importlib.import_module('sessions_tick')
    monkeypatch.setattr(tick, '_seat', lambda *_: (True, False, None))  # the coordinator's tick: no other has the part (j964)

    def own_part(at):
        monkeypatch.setattr(sessions_own_load, 'clock', lambda: at)  # the part's time, never the tick's start
        capsys.readouterr()
        assert tick.run_tick(tmp_path, env, NOW) == 0
        return json.loads(capsys.readouterr().out)['own']

    none = {'exit': 0, 'data': {'over': None, 'threads': None}}
    assert own_part(start) == none
    assert own_part(start + 130.0) == {'exit': 0, 'data': {'over': False, 'threads': 0.308}}  # 40 CPU s / 130 s
    at = start + 260.0
    assert own_part(at) == {'exit': 0, 'data': {'over': True, 'threads': 3.077}}  # 400 CPU s / 130 s, limit 3
    stored = json.loads(own_file.read_text(encoding='utf-8'))
    assert stored['at'] == at and stored['over'] is True and 'builder.exe' not in json.dumps(stored)
    assert read_own(env, 's1', at + 179.0) is True
    assert read_own(env, 's1', at + 181.0) is None  # stale
    assert read_own(env, 's1', at - 5.0) is None  # ahead of the clock
    assert own_part(at + 310.0) == none  # past the tick window: a new look only
    own_file.write_text('{"at": ', encoding='utf-8')  # half-written
    assert read_own(env, 's1', at + 310.0) is None
    monkeypatch.setattr(sessions_directory, 'find_caller',
                        lambda root, env, need_records=True: SimpleNamespace(own=None))
    assert own_part(start) == {'exit': 0, 'data': None}  # no session record: skipped, never the part's error


def test_default_limit_is_the_hold_width(monkeypatch):
    """Review F3: the default limit copies testing.py hold's width (slot_count x workers_per_slot), env knobs too."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'testing' / 'skill'))
    testing_slots = importlib.import_module('testing_slots')
    knobs = ({}, {'SINTER_TEST_WORKERS': '3'}, {'SINTER_TEST_RESERVE_THREADS': '2'}, {'SINTER_TEST_SLOTS': '5'})
    for threads in (8, 12, 16, 24):
        for env in knobs:
            width = testing_slots.slot_count(env, threads) * testing_slots.workers_per_slot(env)
            assert sessions_own_load.hold_width(env, threads) == width, (threads, env)
    monkeypatch.setattr(sessions_own_load, '_threads', lambda: 24)
    assert sessions_own_load.own_limit({}) == 8 and sessions_own_load.own_limit({'SINTER_OWN_THREADS': '5'}) == 5


def test_reader_sweeps_stale_temp_files(tmp_path):
    """Review F7: a temp file a kill left in the own folder goes once old; a young one (a write under way) stays."""
    env = {'SINTER_PLACES_DIR': str(tmp_path / 'places')}
    folder = sessions_own_load.own_file(env, 's1').parent
    folder.mkdir(parents=True)
    old, young = folder / 's1.json.a.tmp', folder / 's2.json.b.tmp'
    old.write_text('{')
    young.write_text('{')
    os.utime(old, (time.time() - 3600, time.time() - 3600))
    assert read_own(env, 's1') is None and not old.exists() and young.exists()
