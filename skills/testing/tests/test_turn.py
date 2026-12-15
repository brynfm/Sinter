"""One heavy test run at a time: the OS lock, the wait, and what a waiting run does."""
import errno
import os
import re
import subprocess
import sys

import pytest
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


def take(where, project='p', limit=0.0, **seams):  # seams: expected, clock, sleep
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


def test_a_waiter_is_told_when_the_holder_expects_to_be_done(tmp_path):
    # j579: the caller retries once at the right moment
    first, found, _ = take(tmp_path, expected=600)
    assert found is None
    _, found, _ = take(tmp_path)
    assert re.fullmatch(r'this project, since \d\d:\d\d, expected free ~\d\d:\d\d', found), found
    first.release()
    plain, _, _ = take(tmp_path)  # no estimate: no end time
    _, found, _ = take(tmp_path)
    assert re.fullmatch(r'this project, since \d\d:\d\d', found), found
    plain.release()


@pytest.mark.parametrize('limit, expected, words', [
    (0.0, 700.0, 'not waited: this run alone is expected to take about 12 min'),
    (0.0, 100.0, 'waited 0 s'),
    (300.0, 100.0, 'waited 300 s'),
])
def test_the_pause_says_why_it_did_or_did_not_wait(limit, expected, words):
    assert words in testing_turn.wait_note(limit, expected)


def test_take_for_notes_why_a_held_turn_paused(tmp_path):
    proc, said = holder(tmp_path / 'queue'), []
    try:
        found = testing_turn.take_for(testing_turn.Turn(), tmp_path, 700.0, said.append)
    finally:
        proc.kill()
        proc.wait()
    assert found and found.startswith('another project')
    assert any('not waited' in line for line in said), said


def test_paused_note_names_the_holder():
    note = testing_turn.paused_note('this project, since 04:16')
    assert note.startswith('PAUSED') and 'this project, since 04:16' in note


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
    assert found is not None and naps == [5, 5, 2] and len(said) == 1 and 'up to 12 s (until ' in said[0]
    first.release()


def test_the_wait_leaves_room_for_the_run():
    assert testing_turn.wait_limit(0) == testing_turn.WAIT_SECONDS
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


def test_a_run_started_by_a_holder_that_could_not_list_itself_does_not_wait_on_it(tmp_path):
    (tmp_path / 'turn.info').mkdir()  # the info write fails
    first = take(tmp_path)[0]
    env = {'SINTER_TEST_QUEUE_DIR': str(tmp_path), **first.child_env()}
    nested = testing_turn.Turn()
    assert nested.take(env, 'p', 0, print) is None and nested.nested
    first.release()


def test_no_home_folder_runs_with_a_note(tmp_path, monkeypatch):
    def none(env):
        raise RuntimeError('no home')

    monkeypatch.setattr(testing_turn, 'folder', none)
    turn, found, said = take(tmp_path)
    assert found is None and turn.descriptor is None and 'cannot take the test turn' in said[0]


def test_a_lock_error_that_is_not_held_runs_with_a_note(tmp_path, monkeypatch):
    def refuse(descriptor):
        raise OSError(errno.ENOLCK, 'no locks')

    monkeypatch.setattr(testing_turn, '_lock', refuse)
    turn, found, said = take(tmp_path)
    assert found is None and turn.descriptor is None and 'cannot take the test turn' in said[0]


def test_the_lock_is_not_inherited(tmp_path):
    first = take(tmp_path)[0]
    assert not os.get_inheritable(first.descriptor)
    first.release()


def test_plan_says_the_turn_is_held_and_takes_none(project, tmp_path):
    project.repo.write('a/x.py', 'changed\n')
    assert 'test turn held' not in project.run('--target', 'a', '--plan').out
    proc = holder(tmp_path / 'queue')
    try:
        assert 'test turn held by another run' in project.run('--target', 'a', '--plan').out
    finally:
        proc.kill()
        proc.wait()


@pytest.mark.parametrize('gone', [False, True])
def test_the_plan_is_made_again_after_the_turn_and_kept_if_the_new_one_is_empty(project, monkeypatch, gone):
    import testing
    heavy(project, monkeypatch)
    real, calls = testing.plan_run, []

    def plan(*args):
        made = real(*args)
        calls.append(made)
        if len(calls) == 2 and gone:
            made.error, made.units = 'base gone', []
        return made

    monkeypatch.setattr(testing, 'plan_run', plan)
    assert project.run('--target', 'a').code == 0
    assert len(calls) == 2 and [line['target'] for line in run_lines(project)] == ['a']


@pytest.mark.parametrize('nested', [False, True])
def test_busy_is_asked_after_the_turn_and_never_by_a_nested_run(project, monkeypatch, nested):
    import testing
    heavy(project, monkeypatch)
    asked = []
    monkeypatch.setattr(testing, '_busy_reason', lambda env: asked.append('busy') and None)
    first = None
    if nested:
        first = take(testing_turn.folder(os.environ))[0]
        monkeypatch.setenv('SINTER_TEST_TURN', first.token)
    try:
        assert project.run('--target', 'a').code == 0
    finally:
        if first:
            first.release()
    assert bool(asked) is not nested
