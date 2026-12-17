"""sessions_gpu (j272 Task 3, spec D2b-D2d, D5b): the machine-wide GPU record gpu.json beside the test's temp
{pi_state}: holds, waiters, freed, needs; take, release, free, wait; the `gpu` command. Session processes are faked:
pids in ALIVE run, any other has ended."""
import argparse
import json
import os
import sys
import threading
from datetime import timedelta
from pathlib import Path

import pytest

import sessions_gpu as gpu
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, START, alive, cli, coordinated, coordinator_file, crew, project
from sessions_base import Refusal
from sessions_files import _writing
from sessions_pi_state import pi_file_lock as file_lock

ALIVE = {100, 101, 102}
STAMP = '2026-10-06T19:00:00Z'


@pytest.fixture(autouse=True)
def fake_processes(monkeypatch):
    """Sessions 100-102 run (start = pid * 10)."""
    monkeypatch.setattr(gpu, '_alive', lambda pid, start, view: pid in ALIVE)
    monkeypatch.setattr(gpu, 'process_creation_time', lambda pid: pid * 10)


def env(pid=100):
    return {'CLAUDE_PID': str(pid)} if pid is not None else {}


def opened(root, job):
    return True


def waiter(root, kind, session=SID_B, job='j9'):
    return gpu.Waiter(gpu.root_key(root), session, job, kind)


def take(kind, root, session=SID_A, job='j7', pid=100, now=NOW, servers=(), probed=(), job_open=opened,
         wait=True):
    return gpu.take(env(pid), kind, root, session, job, f'{kind} step', now, list(servers), list(probed), job_open,
                    gpu.Waiter(gpu.root_key(root), session, job, kind) if wait else None)


def blocking(kind, now=NOW, servers=(), probed=(), job_open=opened):
    return gpu.blocking_holder(env(), kind, now, list(servers), list(probed), job_open)


def record():
    return json.loads(gpu.gpu_path(env()).read_text(encoding='utf-8'))


def roots(tmp_path):
    return project(tmp_path, 'alpha'), project(tmp_path, 'beta')


def named(root):
    return Path(gpu.root_key(root)).name  # Windows folds case: the text shows the stored spelling


# -- take --------------------------------------------------------------------------------------------


def test_take_engine_free_card(tmp_path):
    alpha, _ = roots(tmp_path)
    taken, holder = take('engine', alpha)
    assert taken and holder == gpu.Holder('engine', gpu.root_key(alpha), SID_A, 100, 1000, holder.view, 'j7',
                                          '2026-10-06T20:00:00Z', 'engine step')
    assert gpu.gpu_path(env()) == tmp_path / 'gpu.json'
    data = record()
    assert data['holders'] == [{'kind': 'engine', 'root': gpu.root_key(alpha), 'session': SID_A, 'pid': 100,
                                'start': 1000, 'view': holder.view, 'job': 'j7', 'since': '2026-10-06T20:00:00Z',
                                'what': 'engine step'}]
    assert data['settings'] == {'engineStepMaxMinutes': 120} and data['waiters'] == []


def test_take_engine_refused_by_local_holder_records_waiter(tmp_path):
    alpha, beta = roots(tmp_path)
    _, local = take('local', alpha)
    taken, blocker = take('engine', beta, session=SID_B, job='j9', pid=101)
    assert not taken and blocker == local
    data = record()
    assert [held['kind'] for held in data['holders']] == ['local']
    assert data['waiters'] == [{'root': gpu.root_key(beta), 'session': SID_B, 'job': 'j9', 'kind': 'engine'}]
    take('engine', beta, session=SID_B, job='j9', pid=101)  # asked again: one waiter, not two
    assert len(record()['waiters']) == 1


def test_same_kind_allowed(tmp_path):
    alpha, beta = roots(tmp_path)
    assert take('engine', alpha)[0] and take('engine', beta, session=SID_B, job='j9', pid=101)[0]
    assert take('engine', alpha)[0]  # the same step taken again: one hold, its time renewed
    assert [(held['root'], held['job']) for held in record()['holders']] == [(gpu.root_key(beta), 'j9'),
                                                                            (gpu.root_key(alpha), 'j7')]


def test_concurrent_take_one_wins(tmp_path):
    alpha, beta = roots(tmp_path)
    barrier, results = threading.Barrier(2), {}

    def racer(kind, root, session, job, pid):
        barrier.wait()
        results[kind] = take(kind, root, session=session, job=job, pid=pid)

    threads = [threading.Thread(target=racer, args=('local', alpha, SID_A, 'j7', 100)),
               threading.Thread(target=racer, args=('engine', beta, SID_B, 'j9', 101))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(taken for taken, _ in results.values()) == [False, True]
    assert len(record()['holders']) == 1 and len(record()['waiters']) == 1


def test_file_lock_blocks_other_thread(tmp_path):
    path, held, done = tmp_path / 'x.lock', threading.Event(), threading.Event()

    def holder():
        with file_lock(path, NOW, 'busy: {holder} {path}', 5):
            with file_lock(path, NOW, 'busy: {holder} {path}', 5):  # the same thread again: no wait on itself
                held.set()
                done.wait(30)

    thread = threading.Thread(target=holder)
    thread.start()
    try:
        assert held.wait(30)
        with pytest.raises(Refusal, match='busy: pid '):
            with file_lock(path, NOW, 'busy: {holder} {path}', 0.2):
                pytest.fail('another thread holds the lock')
    finally:
        done.set()
        thread.join(30)
    assert not path.exists()
    with file_lock(path, NOW, 'busy: {holder} {path}', 0.2):
        assert path.exists()


# -- releases ----------------------------------------------------------------------------------------


def test_release_returns_waiters_once(tmp_path):
    alpha, beta = roots(tmp_path)
    take('local', alpha)
    take('engine', beta, session=SID_B, job='j9', pid=101)
    assert gpu.release(env(), alpha, SID_A, None, NOW) == [waiter(beta, 'engine')]
    assert gpu.release(env(), alpha, SID_A, None, NOW) == []
    assert record()['holders'] == [] and record()['waiters'] == []
    assert gpu.freed_waiters(env()) == [waiter(beta, 'engine')]
    assert gpu.consume_freed(env(), alpha, SID_B) == []  # another project's: kept
    assert gpu.consume_freed(env(), beta, SID_B) == [waiter(beta, 'engine')]
    assert gpu.consume_freed(env(), beta, SID_B) == [] and gpu.freed_waiters(env()) == []


def test_release_by_job_keeps_other_holds(tmp_path):
    alpha, _ = roots(tmp_path)
    take('engine', alpha, job='j7')
    take('engine', alpha, job='j8')
    gpu.release(env(), alpha, SID_A, 'j8', NOW)
    assert [held['job'] for held in record()['holders']] == ['j7']


def test_freed_kept_a_day(tmp_path):
    alpha, beta = roots(tmp_path)
    take('local', alpha)
    take('engine', beta, session=SID_B, job='j9', pid=101)
    gpu.release(env(), alpha, SID_A, None, NOW)
    gpu.set_need(env(), alpha, 'j7', 'engine', NOW + timedelta(hours=23))
    assert gpu.freed_waiters(env()) == [waiter(beta, 'engine')]
    gpu.set_need(env(), alpha, 'j7', 'engine', NOW + timedelta(hours=25))
    assert gpu.freed_waiters(env()) == []


def test_dead_holder_is_released_and_waiters_listed(tmp_path, monkeypatch):
    alpha, beta = roots(tmp_path)
    _, local = take('local', alpha)
    take('engine', beta, session=SID_B, job='j9', pid=101)
    assert blocking('engine') == (local, [])
    monkeypatch.setattr(gpu, '_alive', lambda pid, start, view: False)
    assert blocking('engine') == (None, [waiter(beta, 'engine')])
    assert record()['holders'] == [] and record()['waiters'] == []
    assert gpu.freed_waiters(env()) == [waiter(beta, 'engine')]


def test_release_on_dead_session(tmp_path):
    alpha, beta = roots(tmp_path)
    take('local', alpha, pid=103)  # process 103 has ended
    take('local', alpha, session=SID_C, job='j8', pid=None)  # a terminal's hold: no process, lives until released
    taken, blocker = take('engine', beta, session=SID_B, job='j9', pid=101)
    assert not taken and blocker.job == 'j8' and blocker.pid is None
    assert [held['job'] for held in record()['holders']] == ['j8']


def test_stale_engine_step_after_max_minutes(tmp_path):
    alpha, _ = roots(tmp_path)
    _, engine = take('engine', alpha)
    assert blocking('local', now=NOW + timedelta(minutes=120)) == (engine, [])
    data = record()
    data['settings']['engineStepMaxMinutes'] = 240
    gpu.gpu_path(env()).write_text(json.dumps(data), encoding='utf-8')
    assert blocking('local', now=NOW + timedelta(minutes=121)) == (engine, [])
    data['settings']['engineStepMaxMinutes'] = 120
    gpu.gpu_path(env()).write_text(json.dumps(data), encoding='utf-8')
    assert blocking('local', now=NOW + timedelta(minutes=121)) == (None, [])
    assert record()['holders'] == []


def test_release_on_stale_step(tmp_path):
    alpha, beta = roots(tmp_path)
    take('engine', alpha)
    take('local', beta, session=SID_B, job='j9', pid=101, now=NOW + timedelta(minutes=1))
    later = NOW + timedelta(minutes=121)
    taken, holder = take('local', beta, session=SID_B, job='j9', pid=101, now=later)
    assert taken and holder.kind == 'local'
    data = record()
    assert data['stale'] == [{'kind': 'engine', 'root': gpu.root_key(alpha), 'session': SID_A, 'job': 'j7',
                              'what': 'engine step', 'since': '2026-10-06T20:00:00Z', 'at': '2026-10-06T22:01:00Z'}]
    assert gpu.freed_waiters(env()) == [] and record()['waiters'] == []  # its own entries go with its take


def job_in(folder, sid=SID_A, current=True):
    with _writing(folder) as conn:
        owner = store.party(conn, sid, 'guns')
        return owner, store.new_job(conn, owner, 'Render the scene', 'build', STAMP, 'command', current)


def held_then(tmp_path, change):
    """A local hold on an open job of alpha's database; `change` moves that job on; the hold is released."""
    alpha, beta = roots(tmp_path)
    owner, number = job_in(alpha)
    _, local = take('local', alpha, job=f'j{number}', job_open=gpu.job_open)
    take('engine', beta, session=SID_B, job='j9', pid=101, job_open=gpu.job_open)
    assert blocking('engine', job_open=gpu.job_open) == (local, [])
    with _writing(alpha) as conn:
        change(conn, owner, number)
    assert blocking('engine', job_open=gpu.job_open) == (None, [waiter(beta, 'engine')])


def test_release_on_job_done(tmp_path):
    held_then(tmp_path, lambda conn, owner, number: store.close_job(conn, number, 'done', STAMP, 'command'))


def test_release_on_dropped(tmp_path):
    held_then(tmp_path, lambda conn, owner, number: store.close_job(conn, number, 'dropped', STAMP, 'command'))


def test_release_on_set_aside(tmp_path):
    held_then(tmp_path, lambda conn, owner, number: store.new_job(conn, owner, 'Another', 'build', STAMP, 'command',
                                                                  True))


def test_release_on_wait_recorded(tmp_path):
    held_then(tmp_path, lambda conn, owner, number: conn.execute(
        'INSERT INTO waits (session, on_session, on_id, on_name, job, then_text, since) VALUES (?, NULL, ?, ?, ?, ?, ?)',
        (owner, SID_B, 'ships', 'Fit the gun', '', STAMP)))


def test_job_open_unknown_keeps_the_hold(tmp_path):
    alpha, _ = roots(tmp_path)
    assert gpu.job_open(gpu.root_key(alpha), 'j7')  # no database: only a sure end releases
    owner, number = job_in(alpha)
    assert gpu.job_open(gpu.root_key(alpha), f'j{number}') and gpu.job_open(gpu.root_key(alpha), 'j999')


def test_job_not_closed_ends_only_on_close(tmp_path):
    """j352 T10 F4 (spec D2c): keep-up liveness; aside, waiting and unknown stay live, only a closed job ends it."""
    alpha, _ = roots(tmp_path)
    key = gpu.root_key(alpha)
    assert gpu.job_not_closed(key, 'j7')  # no database
    owner, number = job_in(alpha)
    with _writing(alpha) as conn:
        other = store.new_job(conn, owner, 'Another', 'build', STAMP, 'command', True)  # sets `number` aside
        conn.execute('INSERT INTO waits (session, on_session, on_id, on_name, job, then_text, since) '
                     'VALUES (?, NULL, ?, ?, ?, ?, ?)', (owner, SID_B, 'ships', 'Fit the gun', '', STAMP))
    assert (gpu.job_state(key, f'j{number}'), gpu.job_state(key, f'j{other}')) == ('aside', 'waiting')
    assert gpu.job_not_closed(key, f'j{number}') and gpu.job_not_closed(key, f'j{other}')
    with _writing(alpha) as conn:
        store.close_job(conn, number, 'done', STAMP, 'command')
    assert not gpu.job_not_closed(key, f'j{number}')


# -- what else holds the card --------------------------------------------------------------------------


def test_probe_counts_foreign_server(tmp_path):
    alpha, _ = roots(tmp_path)
    url = 'http://127.0.0.1:8080'
    blocker, _ = blocking('engine', probed=[url])
    assert blocker.kind == 'local' and blocker.what == f'local model at {url}'
    assert blocking('local', probed=[url]) == (None, [])
    take('engine', alpha, session=SID_B, job='j9', pid=101)
    taken, held = take('engine', alpha, probed=[url])
    assert not taken and held.what == f'local model at {url}' and record()['waiters'] == []  # no release will come
    assert gpu.gpu_wait(env(), 'engine', NOW, [], [url], opened, waiter(alpha, 'engine')) == held
    assert record()['waiters'] == []
    assert gpu.blocked_text(held) == (f'GPU used by a local model loaded outside Sinter at {url}: unload it, then run '
                                      'again. No wake will come.')


def test_server_entries_count_as_local(tmp_path):
    alpha, _ = roots(tmp_path)
    server = gpu.Holder('local', gpu.root_key(alpha), '', 4000, 1, 'host', '', '', 'server llama')
    assert blocking('engine', servers=[server]) == (server, [])
    assert blocking('local', servers=[server]) == (None, [])
    assert take('engine', alpha, servers=[server]) == (False, server)


def test_two_roots_see_each_other(tmp_path):
    alpha, beta = roots(tmp_path)
    _, local = take('local', alpha)
    assert take('engine', beta, session=SID_B, job='j9', pid=101) == (False, local)
    assert gpu.gpu_line(env(), NOW).startswith(f'GPU: local, {SID_A[:8]} j7 ({named(alpha)})')


def test_gpu_wait_records_waiter_atomically(tmp_path):
    alpha, beta = roots(tmp_path)
    _, local = take('local', alpha)
    assert gpu.gpu_wait(env(), 'engine', NOW, [], [], opened, waiter(beta, 'engine')) == local
    assert [held['kind'] for held in record()['holders']] == ['local']
    assert record()['waiters'] == [{'root': gpu.root_key(beta), 'session': SID_B, 'job': 'j9', 'kind': 'engine'}]


def test_gpu_wait_free_writes_nothing(tmp_path):
    alpha, beta = roots(tmp_path)
    assert gpu.gpu_wait(env(), 'engine', NOW, [], [], opened, waiter(beta, 'engine')) is None
    assert not gpu.gpu_path(env()).exists()
    take('engine', alpha)
    before = gpu.gpu_path(env()).read_bytes()
    assert gpu.gpu_wait(env(), 'engine', NOW, [], [], opened, waiter(beta, 'engine')) is None
    assert gpu.gpu_path(env()).read_bytes() == before


# -- needs, keys, texts, the store -----------------------------------------------------------------------


def test_need_round_trip(tmp_path):
    alpha, beta = roots(tmp_path)
    assert gpu.need_of(env(), alpha, 'j7') is None
    gpu.set_need(env(), alpha, 'j7', 'engine', NOW)
    assert gpu.need_of(env(), alpha, 'j7') == 'engine' and gpu.need_of(env(), beta, 'j7') is None
    assert record()['needs'] == {f'{gpu.root_key(alpha)}|j7': 'engine'}
    gpu.set_need(env(), alpha, 'j7', None, NOW)
    assert gpu.need_of(env(), alpha, 'j7') is None and record()['needs'] == {}


def test_needs_of_closed_jobs_pruned(tmp_path):
    alpha, _ = roots(tmp_path)
    _, number = job_in(alpha)
    gpu.set_need(env(), alpha, f'j{number}', 'local', NOW)
    with _writing(alpha) as conn:
        store.close_job(conn, number, 'done', STAMP, 'command')
    gpu.set_need(env(), alpha, 'j999', 'engine', NOW)
    assert record()['needs'] == {f'{gpu.root_key(alpha)}|j999': 'engine'}


def test_root_spellings_match(tmp_path):
    alpha, _ = roots(tmp_path)
    spellings = [str(alpha), alpha.as_posix() + '/']
    if sys.platform == 'win32':
        spellings += [str(alpha).lower(), str(alpha).upper().replace('\\', '/')]
    gpu.set_need(env(), spellings[0], 'j7', 'engine', NOW)
    assert all(gpu.need_of(env(), spelled, 'j7') == 'engine' for spelled in spellings)
    assert len({gpu.root_key(spelled) for spelled in spellings}) == 1


def test_gpu_line_texts(tmp_path):
    alpha, beta = roots(tmp_path)
    assert gpu.gpu_line(env(), NOW) == 'GPU: free'
    take('local', alpha)
    take('local', alpha, session=SID_C, job='', pid=102)
    take('engine', beta, session=SID_B, job='j9', pid=101)
    assert gpu.gpu_line(env(), NOW) == (f'GPU: local, {SID_A[:8]} j7 ({named(alpha)}), {SID_C[:8]} ({named(alpha)}); '
                                        f'waiting: {SID_B[:8]} j9 ({named(beta)}) for engine')
    assert gpu.gpu_line(env(), NOW + timedelta(days=1)).startswith('GPU: local')  # a local hold never goes stale


def test_wake_lines_same_project_marked(tmp_path):
    alpha, beta = roots(tmp_path)
    waiters = [waiter(alpha, 'engine'), waiter(beta, 'engine', session='', job='j3')]
    assert gpu.wake_lines(waiters, alpha) == [f'GPU free: {SID_B[:8]} j9 ({named(alpha)}) waits - send it one line',
                                              f'GPU free: a terminal j3 ({named(beta)}) waits']


def test_unreachable_store(tmp_path, monkeypatch):
    alpha, _ = roots(tmp_path)
    blocker = tmp_path / 'blocker'
    blocker.write_text('a file where the gpu folder should be', encoding='utf-8')
    monkeypatch.setenv('SINTER_PI_STATE', str(blocker / 'pi-state'))
    for call in (lambda: take('engine', alpha), lambda: gpu.set_need(env(), alpha, 'j7', 'engine', NOW),
                 lambda: gpu.need_of(env(), alpha, 'j7'), lambda: gpu.gpu_line(env(), NOW),
                 lambda: gpu.release(env(), alpha, SID_A, None, NOW)):
        with pytest.raises(gpu.GpuUnreachable, match='GPU record unreachable'):
            call()


# -- the command ------------------------------------------------------------------------------------------


def session_env(sid, pid):
    return {'CLAUDE_CODE_SESSION_ID': sid, 'CLAUDE_PID': str(pid)}


def test_gpu_command_round_trip(tmp_path, capsys):
    here = named(project(tmp_path))
    assert cli(tmp_path, 'gpu', 'need', 'j7', 'engine', **session_env(SID_A, 100)) == 0
    assert gpu.need_of(env(), project(tmp_path), 'j7') == 'engine'
    assert cli(tmp_path, 'gpu', 'take', '--kind', 'local', '--job', 'j7', **session_env(SID_A, 100)) == 0
    assert cli(tmp_path, 'gpu', 'take', '--kind', 'engine', '--job', 'j9', **session_env(SID_B, 101)) == 75
    capsys.readouterr()
    assert cli(tmp_path, 'gpu', **session_env(SID_B, 101)) == 0
    assert capsys.readouterr().out == (f'GPU: local, {SID_A[:8]} j7 ({here}); waiting: {SID_B[:8]} j9 ({here}) for '
                                       'engine\n')
    assert cli(tmp_path, 'gpu', 'release', **session_env(SID_A, 100)) == 0
    assert capsys.readouterr().out == ('GPU holds released: 1.\n'
                                       f'GPU free: {SID_B[:8]} j9 ({here}) waits - send it one line\n')
    assert cli(tmp_path, 'gpu', 'take', '--kind', 'engine', '--job', 'j9', **session_env(SID_B, 101)) == 0
    assert gpu.freed_waiters(env()) == []  # its own wake used up by its take
    assert cli(tmp_path, 'gpu', 'need', 'j7', 'none', **session_env(SID_A, 100)) == 0
    assert gpu.need_of(env(), project(tmp_path), 'j7') is None


def test_gpu_take_refusal_names_the_holder(tmp_path, capsys):
    here = named(project(tmp_path))
    cli(tmp_path, 'gpu', 'take', '--kind', 'local', '--job', 'j7', **session_env(SID_A, 100))
    capsys.readouterr()
    assert cli(tmp_path, 'gpu', 'take', '--kind', 'engine', **session_env(SID_B, 101)) == 75
    assert capsys.readouterr().out == (f'GPU held by local: {SID_A[:8]} j7 ({here}). Wait: you will be told when it '
                                       'is free.\n')


def test_hold_survives_taking_process(tmp_path, monkeypatch):
    monkeypatch.setattr(gpu, '_alive', lambda pid, start, view: pid == 4242)
    assert cli(tmp_path, 'gpu', 'take', '--kind', 'engine', '--job', 'j7', **session_env(SID_A, 4242)) == 0
    held = record()['holders'][0]
    assert held['pid'] == 4242 and held['start'] == 42420 and held['pid'] != os.getpid()
    blocker, _ = blocking('local')
    assert blocker is not None and blocker.pid == 4242  # the gpu take process ended; its session runs on


def test_terminal_take_holds_without_a_process(tmp_path):
    """No CLAUDE_PID: the parent may be a launcher ending with the command (py, a venv shim), so no process."""
    assert cli(tmp_path, 'gpu', 'take', '--kind', 'engine') == 0
    held = record()['holders'][0]
    assert held['pid'] is None and held['start'] is None and held['session'] == ''


def test_hold_without_process_goes_stale(tmp_path):
    alpha, _ = roots(tmp_path)
    _, local = take('local', alpha, job='', pid=None)
    assert blocking('engine', now=NOW + timedelta(minutes=120)) == (local, [])
    assert blocking('engine', now=NOW + timedelta(minutes=121)) == (None, [])


def test_release_of_nothing_wakes_nobody(tmp_path):
    alpha, beta = roots(tmp_path)
    take('local', alpha)
    take('engine', beta, session=SID_B, job='j9', pid=101)
    assert gpu.release(env(), alpha, SID_C, None, NOW) == []  # SID_C held nothing here
    assert len(record()['waiters']) == 1 and gpu.freed_waiters(env()) == []


def test_take_clears_its_own_waiter(tmp_path):
    alpha, beta = roots(tmp_path)
    server = gpu.Holder('local', gpu.root_key(alpha), '', 4000, 1, 'host', '', '', 'server llama')
    take('engine', beta, session=SID_B, job='j9', pid=101, servers=[server])
    assert len(record()['waiters']) == 1
    assert take('engine', beta, session=SID_B, job='j9', pid=101)[0]  # the server went: no release, no wake
    assert record()['waiters'] == []


def test_needs_of_closed_jobs_pruned_on_every_write(tmp_path):
    alpha, _ = roots(tmp_path)
    _, number = job_in(alpha)
    gpu.set_need(env(), alpha, f'j{number}', 'local', NOW)
    with _writing(alpha) as conn:
        store.close_job(conn, number, 'done', STAMP, 'command')
    take('engine', alpha)
    assert record()['needs'] == {}


def test_corrupt_record_says_how_to_repair(tmp_path):
    gpu.gpu_path(env()).write_text('{not json', encoding='utf-8')
    with pytest.raises(gpu.GpuUnreachable, match='move it aside'):
        gpu.need_of(env(), tmp_path, 'j7')


def test_command_with_unreachable_record(tmp_path, monkeypatch, capsys):
    blocker = tmp_path / 'blocker'
    blocker.write_text('a file where the gpu folder should be', encoding='utf-8')
    monkeypatch.setenv('SINTER_PI_STATE', str(blocker / 'pi-state'))
    assert cli(tmp_path, 'gpu', 'take', '--kind', 'engine', **session_env(SID_A, 100)) == 0
    said = capsys.readouterr().out
    assert said.startswith('GPU record unreachable: ') and said.endswith(': not checked.\n')
    assert cli(tmp_path, 'gpu', 'need', 'j7', 'engine', **session_env(SID_A, 100)) != 0
    assert 'GPU record unreachable: ' in capsys.readouterr().out


def gpu_args(*words):
    parser = argparse.ArgumentParser()
    gpu.add_gpu_parser(parser.add_subparsers(dest='command'))
    return parser.parse_args(['gpu', *words])


def test_free_is_coordinator_only(tmp_path, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    here = project(tmp_path)
    take('engine', here, job='j7')
    take('local', here, session=SID_B, job='j9', pid=101)
    with pytest.raises(Refusal, match='gpu free is the coordinator'):
        gpu.run_gpu(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path), **session_env(SID_A, 100)}, NOW,
                    gpu_args('free', 'j7'), state_of=alive)
    assert len(record()['holders']) == 1
    coordinator = {'CLAUDE_CONFIG_DIR': str(tmp_path), **session_env(SID_C, 102)}
    assert gpu.run_gpu(tmp_path, coordinator, NOW, gpu_args('free', 'j7'), state_of=alive) == 0
    assert capsys.readouterr().out == (f'GPU hold of j7 ({named(here)}) freed.\n'
                                       f'GPU free: {SID_B[:8]} j9 ({named(here)}) waits - send it one line\n')
    assert record()['holders'] == []
    with pytest.raises(Refusal, match='No GPU hold for j7'):
        gpu.run_gpu(tmp_path, coordinator, NOW, gpu_args('free', 'j7', '--project', str(here)), state_of=alive)


def test_bad_job_handle_refused(tmp_path):
    with pytest.raises(Refusal, match='not a job handle'):
        gpu.run_gpu(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)}, NOW, gpu_args('need', 'seven', 'engine'))


# -- final fix pass (j352: final review M6, ledger T3-N2, T7-R1, T8-M1, T9-M1, T9-M2) ---------------------------------


def test_busy_lock_is_a_wait_for_release_and_need(tmp_path, capsys, monkeypatch):
    """Ledger T7-R1 (plan: 75 for every wait): gpu release and gpu need exit 75 on a busy gpu.lock, as take does."""
    held, done = threading.Event(), threading.Event()

    def holder():
        with gpu.gpu_lock(env(), NOW):
            held.set()
            done.wait(30)

    monkeypatch.setattr(gpu, 'LOCK_WAIT_SECONDS', 0.1)
    thread = threading.Thread(target=holder)
    thread.start()
    try:
        assert held.wait(30)
        for verb in (('release',), ('need', 'j7', 'engine')):
            assert cli(tmp_path, 'gpu', *verb, **session_env(SID_A, 100)) == 75
            assert capsys.readouterr().out.startswith('Another command is changing the GPU record (')
    finally:
        done.set()
        thread.join(30)


def test_take_keeps_its_waiter_for_the_other_kind(tmp_path):
    """Ledger T3-N2: a take clears only its own kind's waiting entry."""
    alpha, beta = roots(tmp_path)
    take('local', alpha)
    take('engine', beta, session=SID_B, job='j9', pid=101)  # waits for engine
    assert take('local', beta, session=SID_B, job='j9', pid=101)[0]  # same kind as the holder: taken
    assert record()['waiters'] == [{'root': gpu.root_key(beta), 'session': SID_B, 'job': 'j9', 'kind': 'engine'}]


def old_record(tmp_path):
    """gpu.json: a freed waiter and a stale note past KEEP_HOURS, and a freed waiter whose stamp cannot be read."""
    old = gpu._stamp(NOW - timedelta(hours=gpu.KEEP_HOURS + 1))
    here = gpu.root_key(project(tmp_path))
    gpu.gpu_path(env()).write_text(json.dumps({
        'holders': [],
        'freed': [{'root': here, 'session': SID_B, 'job': 'j9', 'kind': 'local', 'at': old},
                  {'root': here, 'session': SID_C, 'job': 'j8', 'kind': 'local', 'at': 'yesterday'}],
        'stale': [{'kind': 'engine', 'root': here, 'session': SID_A, 'job': 'j7', 'what': 'engine step',
                   'since': old, 'at': old}]}), encoding='utf-8')


def test_freed_waiters_past_keep_hours_hidden_from_every_reader(tmp_path):
    """Final review M6: the reader settle uses cuts at KEEP_HOURS, as freed_lines does; an unreadable stamp too."""
    old_record(tmp_path)
    assert gpu.freed_waiters(env(), NOW) == []


def test_bare_gpu_hides_old_and_unreadable_entries(tmp_path, capsys):
    """Ledger T8-M1 (stale note cut on read), T9-M1 (unreadable stamp hidden), T9-M2 (freed past KEEP_HOURS)."""
    old_record(tmp_path)
    assert cli(tmp_path, 'gpu', **session_env(SID_A, 100)) == 0
    assert capsys.readouterr().out == 'GPU: free\n'


def test_job_state_opens_a_share_by_the_empty_authority_uri(monkeypatch):
    """j661: SQLite refuses file://server/...; a share needs file:////server/.... resolve, is_file stubbed: no network."""
    opened = []

    def connect(target, **_):
        opened.append(target)
        raise gpu.sqlite3.OperationalError('refused')

    monkeypatch.setattr(gpu.sqlite3, 'connect', connect)
    monkeypatch.setattr(Path, 'resolve', lambda self, strict=False: self)
    monkeypatch.setattr(Path, 'is_file', lambda self: True)
    assert gpu.job_state('//server/share/work', 'j1') == 'unknown'
    assert opened == ['file:////server/share/work/' + Path(gpu.DATABASE).as_posix() + '?mode=ro']
