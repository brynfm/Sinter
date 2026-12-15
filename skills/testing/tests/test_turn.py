"""One heavy test run at a time: the OS lock, the wait, and what a waiting run does."""
import subprocess
import sys
import time

import testing_turn
from conftest import NO_WINDOW, SKILL
from test_run import project, run_lines, script  # noqa: F401  (the fixture)

HOLDER = ("import sys, time; sys.path.insert(0, sys.argv[1]); import testing_turn; from pathlib import Path\n"
          "turn = testing_turn.Turn(); assert turn.try_take(Path(sys.argv[2]), Path('p')) is None\n"
          "if len(sys.argv) > 3:\n"
          "    import subprocess; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'])\n"
          "print('held', flush=True); time.sleep(60)")


def holder(where, *extra):
    proc = subprocess.Popen([sys.executable, '-c', HOLDER, str(SKILL), str(where), *extra], stdout=subprocess.PIPE,
                            text=True, creationflags=NO_WINDOW)
    assert proc.stdout.readline().strip() == 'held'
    return proc


def take(where, project='p', limit=0.0, **seams):
    turn, said = testing_turn.Turn(), []
    found = turn.take({'SINTER_TEST_QUEUE_DIR': str(where)}, project, limit, said.append, **seams)
    return turn, found, said


def test_a_second_taker_is_told_and_takes_it_after_release(tmp_path):
    first, found, _ = take(tmp_path)
    assert found is None and first.descriptor is not None
    second, found, _ = take(tmp_path)
    assert second.descriptor is None and found.startswith('this project, since ')
    assert take(tmp_path, project='q')[1].startswith('another project')
    first.release()
    third, found, _ = take(tmp_path)
    assert found is None and third.descriptor is not None
    third.release()


def test_a_killed_holder_frees_the_lock(tmp_path):
    proc = holder(tmp_path)
    try:
        assert take(tmp_path)[1] is not None
    finally:
        proc.kill()
        proc.wait()
    turn, found, _ = take(tmp_path, limit=5.0)
    assert found is None
    turn.release()


def test_a_child_that_outlives_the_holder_does_not_keep_the_lock(tmp_path):
    proc = holder(tmp_path, 'child')
    proc.kill()
    proc.wait()
    turn, found, _ = take(tmp_path, limit=5.0)
    assert found is None
    turn.release()


def test_the_wait_says_so_once_and_ends_at_its_limit(tmp_path):
    first = take(tmp_path)[0]
    now, naps = [0.0], []

    def sleep(seconds):
        naps.append(seconds)
        now[0] += seconds

    _, found, said = take(tmp_path, limit=12.0, clock=lambda: now[0], sleep=sleep)
    assert found is not None and naps == [5, 5, 2] and len(said) == 1 and 'up to 12 s' in said[0]
    first.release()


def test_the_wait_leaves_room_for_the_run():
    assert testing_turn.wait_limit(None) == testing_turn.WAIT_SECONDS
    assert testing_turn.wait_limit(100) == testing_turn.WAIT_SECONDS
    assert testing_turn.wait_limit(400) == 170
    assert testing_turn.wait_limit(900) == 0


def test_a_token_is_honoured_only_while_its_lock_is_held(tmp_path):
    first = take(tmp_path)[0]
    env = {'SINTER_TEST_QUEUE_DIR': str(tmp_path), **first.child_env()}
    nested = testing_turn.Turn()
    assert nested.take(env, 'p', 0, print) is None and nested.nested and nested.descriptor is None
    first.release()
    after = testing_turn.Turn()
    assert after.take(env, 'p', 0, print) is None and not after.nested and after.descriptor is not None
    after.release()


def test_a_folder_that_cannot_lock_runs_with_a_note(tmp_path):
    (tmp_path / 'file').write_text('')
    turn, found, said = take(tmp_path / 'file' / 'queue')
    assert found is None and turn.descriptor is None and 'cannot take the test turn' in said[0]


def heavy(project, monkeypatch, seconds_target='a'):
    import testing
    monkeypatch.setattr(testing, '_is_heavy', lambda *_: True)
    monkeypatch.setattr(testing_turn, 'WAIT_SECONDS', 0)
    project.repo.write('a/x.py', 'changed\n')


def test_a_held_turn_pauses_the_run_before_anything_runs(project, tmp_path, monkeypatch):
    heavy(project, monkeypatch)
    proc = holder(tmp_path / 'queue')
    try:
        result = project.run('--target', 'a')
    finally:
        proc.kill()
        proc.wait()
    assert result.code == 75 and 'another test run holds the machine' in result.out
    [line] = project.lines()
    assert line['kind'] == 'paused' and 'test turn held' in line['reason']
    assert project.run('--target', 'a', '--no-record').code == 0  # free again


def test_a_light_run_takes_no_turn(project, tmp_path):
    project.repo.write('a/x.py', 'changed\n')
    proc = holder(tmp_path / 'queue')
    try:
        assert project.run('--target', 'a').code == 0
    finally:
        proc.kill()
        proc.wait()


def test_the_turn_is_released_only_after_the_records_are_written(project, monkeypatch):
    import testing
    heavy(project, monkeypatch)
    order = []
    release, append = testing_turn.Turn.release, testing._append_lines
    monkeypatch.setattr(testing_turn.Turn, 'release', lambda self: (order.append('release'), release(self)))
    monkeypatch.setattr(testing, '_append_lines', lambda *a: (order.append('record'), append(*a))[1])
    assert project.run('--target', 'a').code == 0
    assert order == ['record', 'release'], order


def test_a_run_that_writes_no_record_still_takes_the_turn(project, tmp_path, monkeypatch):
    heavy(project, monkeypatch)
    proc = holder(tmp_path / 'queue')
    try:
        assert project.run('--target', 'a', '--no-record').code == 75
    finally:
        proc.kill()
        proc.wait()
    assert project.lines() == []
