"""One heavy test run at a time: the OS lock, the wait, and what a waiting run does."""
import errno
import hashlib
import os
import re
import subprocess
import sys
import time

import pytest
import testing_turn
import testing_turn_wait
from testing_budget import Gate
from conftest import NO_WINDOW, SKILL
from test_run import project, run_lines, script, with_one  # noqa: F401  (the fixture)
from testing_queue import CALL_LIMIT_SECONDS, POLL_SECONDS, RESERVE_S, WAITING, Queue
from testing_slots import Need

SECOND = 10 ** 9
NOW = 1_800_000_000 * SECOND
ONE_SLOT = {'SINTER_TEST_SLOTS': '1'}  # take and turn --wait count the slots of the env they are given
JOINER = ("import sys, time; sys.path.insert(0, sys.argv[1]); import testing_queue; from pathlib import Path\n"
          "testing_queue.Queue(Path(sys.argv[2])).join('dead', 30.0)\n"
          "print('joined', flush=True); time.sleep(60)")
HOLDER =("import sys, time; sys.path.insert(0, sys.argv[1]); import testing_turn; from pathlib import Path\n"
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
    found = turn.take({**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(where)}, project, limit, said.append, **seams)
    return turn, found, said


def test_a_second_taker_is_told_and_takes_it_after_release(tmp_path):
    first, found, _ = take(tmp_path)
    assert found is None and first.descriptors
    second, found, _ = take(tmp_path)
    assert second.descriptors == [] and found.startswith('this project, since ')
    assert take(tmp_path, project='q')[1].startswith('another project')
    first.release()
    third, found, _ = take(tmp_path)
    assert found is None and third.descriptors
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


def test_only_a_claude_code_session_that_is_no_pi_worker_waits_long_by_default(monkeypatch):
    monkeypatch.delenv('SINTER_TEST_HARD_CALL_LIMIT')
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    monkeypatch.delenv('SINTER_PI_RUN', raising=False)
    assert testing_turn.hard_limited() and testing_turn.wait_limit(0) == 570  # another harness: the call-limit cap
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 'abc')
    assert not testing_turn.hard_limited()
    assert testing_turn.wait_limit(0) == testing_turn.wait_limit(900) == testing_turn.WAIT_SECONDS == 1200
    assert 'not waited' not in testing_turn.wait_note(testing_turn.WAIT_SECONDS, 900)
    monkeypatch.setenv('SINTER_PI_RUN', '1')
    assert testing_turn.hard_limited()  # a Pi worker is killed at its call limit
    monkeypatch.delenv('SINTER_PI_RUN')
    monkeypatch.setenv('SINTER_TEST_HARD_CALL_LIMIT', '0')
    assert not testing_turn.hard_limited()  # the env wins both ways: 0 = no cap
    monkeypatch.setenv('SINTER_TEST_HARD_CALL_LIMIT', '1')
    assert testing_turn.hard_limited()


def test_a_memory_pause_is_asked_again_until_memory_frees_or_the_wait_ends(monkeypatch):
    monkeypatch.setenv('SINTER_TEST_HARD_CALL_LIMIT', '0')
    monkeypatch.delenv('SINTER_TEST_MEMORY_WAIT_SECONDS')
    short, free = Gate(pause='memory 1 GiB', kind='memory'), Gate()
    answers, said, naps, now = [short, short, free], [], [], [0.0]
    ask = lambda: answers.pop(0)  # noqa: E731
    sleep = lambda seconds: (naps.append(seconds), now.__setitem__(0, now[0] + seconds))  # noqa: E731
    assert testing_turn.wait_for_memory(ask, said.append, sleep, lambda: now[0]) is free
    assert naps == [testing_turn.MEMORY_POLL_SECONDS] * 2 and len(said) == 1
    now[0], naps[:] = 0.0, []
    program = Gate(pause='blender runs', kind='program')
    assert testing_turn.wait_for_memory(lambda: program, said.append, sleep, lambda: now[0]) is program and naps == []
    stuck = Gate(pause='memory 1 GiB', kind='memory')
    assert testing_turn.wait_for_memory(lambda: stuck, said.append, sleep, lambda: now[0]) is stuck
    assert sum(naps) >= testing_turn.WAIT_SECONDS  # bounded: it gave up at the end of the wait


def test_the_wait_leaves_room_for_the_run():
    assert testing_turn.wait_limit(0) == 570  # CALL_LIMIT_SECONDS less CALL_MARGIN_SECONDS
    assert testing_turn.wait_limit(100) == 470
    assert testing_turn.wait_limit(400) == 170
    assert testing_turn.wait_limit(900) == 0


def test_a_token_is_honoured_only_while_its_lock_is_held(tmp_path):
    first = take(tmp_path)[0]
    env = {**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(tmp_path), **first.child_env()}
    nested = testing_turn.Turn()
    assert nested.take(env, 'p', 0, print) is None and nested.nested and nested.descriptors == []
    first.release()
    after = testing_turn.Turn()
    assert after.take(env, 'p', 0, print) is None and not after.nested and after.descriptors
    after.release()


def test_a_folder_that_cannot_lock_runs_with_a_note(tmp_path):
    (tmp_path / 'file').write_text('')
    turn, found, said = take(tmp_path / 'file' / 'queue')
    assert found is None and turn.descriptors == [] and 'cannot take the test turn' in said[0]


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
    env = {**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(tmp_path), **first.child_env()}
    nested = testing_turn.Turn()
    assert nested.take(env, 'p', 0, print) is None and nested.nested
    first.release()


def test_no_home_folder_runs_with_a_note(tmp_path, monkeypatch):
    def none(env):
        raise RuntimeError('no home')

    monkeypatch.setattr(testing_turn, 'folder', none)
    turn, found, said = take(tmp_path)
    assert found is None and turn.descriptors == [] and 'cannot take the test turn' in said[0]


def test_a_lock_error_that_is_not_held_runs_with_a_note(tmp_path, monkeypatch):
    def refuse(descriptor):
        raise OSError(errno.ENOLCK, 'no locks')

    monkeypatch.setattr(testing_turn, '_lock', refuse)
    turn, found, said = take(tmp_path)
    assert found is None and turn.descriptors == [] and 'cannot take the test turn' in said[0]


def test_the_lock_is_not_inherited(tmp_path):
    first = take(tmp_path)[0]
    assert not os.get_inheritable(first.descriptors[0][1])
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
    monkeypatch.setattr(testing, '_busy_gate',
                        lambda env, argv, **options: asked.append('busy') or testing.testing_budget.GO)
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


def queued(where, now):
    """A queue on the clock now[0] (ns); its retry naps are never slept."""
    return Queue(where, lambda: now[0], lambda seconds: None)


def stepped(now):
    """take's clock and sleep on now[0]: a nap moves the wait clock and the tickets' clock together."""
    naps = []

    def sleep(seconds):
        naps.append(seconds)
        now[0] += round(seconds * SECOND)

    return naps, (lambda: now[0] / SECOND), sleep


def holding(where):
    """A run that holds the turn and has no ticket."""
    turn = testing_turn.Turn()
    assert turn.try_take(where, 'p') is None
    return turn


def keys(where, now):
    return [ticket.key for ticket in queued(where, now).listing()]


def eventually(check):
    """Windows frees a killed process's locks a moment after it ends."""
    for _ in range(40):
        if check():
            return True
        time.sleep(0.05)
    return False


def test_three_polls_take_the_turn_in_arrival_order(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    queue, first = queued(where, now), holding(where)
    runs = {name: testing_turn.Turn() for name in 'abc'}
    for count, name in enumerate('abc', 1):  # arrival order: a, b, c
        now[0] += SECOND
        assert runs[name].poll(queue, name, now[0], 'p').endswith(f', place {count} of {count}')
    first.release()
    taken = []
    for _ in 'abc':
        now[0] += SECOND
        took = [name for name in 'cba' if name not in taken and runs[name].poll(queue, name, now[0], 'p') is None]
        taken += took
        for name in took:
            runs[name].release()
    assert taken == ['a', 'b', 'c'] and keys(where, now) == []


def test_a_newcomer_behind_a_present_ticket_does_not_jump(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    queue, first = queued(where, now), holding(where)
    waiter, newcomer = testing_turn.Turn(), testing_turn.Turn()
    assert waiter.poll(queue, 'w', now[0], 'p').endswith(', place 1 of 1')
    first.release()  # free, and the waiter has not polled since
    now[0] += SECOND
    assert newcomer.poll(queue, 'n', now[0], 'p').endswith(', place 2 of 2') and newcomer.descriptors == []
    assert waiter.poll(queue, 'w', now[0], 'p') is None and waiter.descriptors
    waiter.release()
    newcomer.release()


def test_a_timed_out_waiter_keeps_its_place_and_its_retry_adopts_it(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    env, first, said = {**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(where)}, holding(where), []
    naps, clock, sleep = stepped(now)
    waiter = testing_turn.Turn(now_ns=lambda: now[0])
    found = waiter.take(env, 'p', 12.0, said.append, clock=clock, sleep=sleep, key='w')
    assert naps == [5, 5, 2] and len(said) == 1 and found.endswith(', place 1 of 1, reserved'), found
    assert waiter.ticket is None
    queue, newcomer = queued(where, now), testing_turn.Turn()
    assert newcomer.poll(queue, 'n', now[0], 'p').endswith(', place 2 of 2')
    first.release()
    assert newcomer.poll(queue, 'n', now[0], 'p') is not None and newcomer.descriptors == []  # reserved ahead
    retry = testing_turn.Turn(now_ns=lambda: now[0])
    assert retry.take(env, 'p', 0, said.append, key='w') is None and retry.descriptors
    assert keys(where, now) == ['n']  # adopted, not a new ticket behind the newcomer
    retry.release()
    assert newcomer.poll(queue, 'n', now[0], 'p') is None
    newcomer.release()


def test_a_limit_zero_run_leaves_a_reservation_and_says_reserved(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    first, said = holding(where), []
    run = testing_turn.Turn(now_ns=lambda: now[0])
    found = run.take({**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(where)}, 'p', 0, said.append, key='k')
    assert re.fullmatch(r'this project, since \d\d:\d\d, place 1 of 1, reserved', found), found
    assert said == [] and run.ticket is None and run.descriptors == []
    [kept] = queued(where, now).listing()
    assert (kept.key, kept.touched_ns) == ('k', NOW) and not queued(where, now).present(kept)
    first.release()


def test_leave_keep_true_makes_release_a_noop(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    first = holding(where)
    reserved = testing_turn.Turn(now_ns=lambda: now[0])
    assert reserved.take({**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(where)}, 'p', 0, [].append, key='r').endswith(', reserved')
    reserved.release()
    waiter = testing_turn.Turn()
    assert waiter.poll(queued(where, now), 'w', now[0], 'p') is not None
    assert keys(where, now) == ['r', 'w']
    waiter.release()  # a wait cut short: its own ticket goes
    assert keys(where, now) == ['r']
    first.release()


def test_a_crashed_waiter_blocks_only_reserve_s(tmp_path):
    where = tmp_path / 'queue'
    proc = subprocess.Popen([sys.executable, '-c', JOINER, str(SKILL), str(where)], stdout=subprocess.PIPE,
                            text=True, creationflags=NO_WINDOW)
    try:
        assert proc.stdout.readline().strip() == 'joined'
    finally:
        proc.kill()
        proc.communicate()
    [dead] = Queue(where).listing()
    now = [dead.touched_ns + SECOND]
    queue, run = queued(where, now), testing_turn.Turn()
    assert run.poll(queue, 'k', now[0], 'p').endswith(', place 2 of 2') and run.descriptors == []
    now[0] = dead.touched_ns + RESERVE_S * SECOND
    assert eventually(lambda: run.poll(queue, 'k', now[0], 'p') is None)
    run.release()


def test_a_nested_run_creates_no_ticket(tmp_path):
    where = tmp_path / 'queue'
    first = take(where)[0]
    nested = testing_turn.Turn()
    env = {**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(where), **first.child_env()}
    assert nested.take(env, 'p', 0, print, key='k') is None and nested.nested and nested.ticket is None
    assert not (where / WAITING).exists()
    first.release()


def test_a_reserved_run_that_never_returns_blocks_nobody_after_reserve_s(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    first = holding(where)
    gone = testing_turn.Turn(now_ns=lambda: now[0])
    assert gone.take({**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(where)}, 'p', 0, [].append, key='r').endswith(', reserved')
    first.release()  # free; the reservation's owner never comes back
    queue, later = queued(where, now), testing_turn.Turn()
    now[0] += RESERVE_S * SECOND - SECOND
    assert later.poll(queue, 'l', now[0], 'p') is not None and later.descriptors == []
    now[0] += SECOND
    assert later.poll(queue, 'l', now[0], 'p') is None
    later.release()


def test_a_ticket_folder_that_cannot_be_made_runs_unqueued_after_the_lock_notes(tmp_path):
    where = tmp_path / 'queue'
    where.mkdir()
    (where / WAITING).write_text('')  # no ticket folder can be made here
    turn, said = testing_turn.Turn(), []
    assert turn.take({**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(where)}, 'p', 0, said.append, key='k') is None
    assert turn.descriptors and len(said) == 1 and 'running unqueued' in said[0], said
    turn.release()
    (tmp_path / 'file').write_text('')
    turn, said = testing_turn.Turn(), []
    assert turn.take({**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(tmp_path / 'file' / 'queue')}, 'p', 0, said.append, key='k') is None
    assert len(said) == 1 and said[0].startswith('cannot take the test turn'), said


def key_of(root):
    """The worktree key as the spec defines it: sha256 of the resolved root."""
    return hashlib.sha256(str(root.resolve()).encode('utf-8')).hexdigest()


def test_the_key_survives_a_commit_that_changes_the_units(project, tmp_path, monkeypatch):
    heavy(project, monkeypatch)  # a/x.py changed
    base, where = project.repo.git('rev-parse', 'HEAD'), tmp_path / 'queue'
    first = holding(where)
    try:
        assert project.run('--since', base).code == 75  # units: a
        [made] = Queue(where).listing()
        project.repo.write('b/y.py', 'changed\n')
        project.repo.commit()
        again = project.run('--since', base)  # units: a and b, a new HEAD
        [kept] = Queue(where).listing()
    finally:
        first.release()
    assert again.code == 75 and 'testing.py run with --queue' in again.out, again.out
    assert 'foreground: testing.py turn --wait' in again.out, again.out
    key = key_of(project.repo.path)
    assert (made.key, kept.key, kept.created_ns, kept.path.name) == (key, key, made.created_ns, made.path.name)
    assert [path.name for path in (where / WAITING).iterdir()] == [made.path.name]
    assert testing_turn.worktree_key(project.repo.path / 'a' / '..') == key


def reserve(where, *keys):
    """Reservations of `keys`, as runs that waited behind a holder leave them."""
    first = holding(where)
    try:
        for key in keys:
            found = testing_turn.Turn().take({**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(where)}, 'p', 0, [].append, key=key)
            assert found.endswith(', reserved'), found
    finally:
        first.release()


def test_a_light_run_deletes_its_reservation(project, tmp_path):
    where, key = tmp_path / 'queue', key_of(project.repo.path)
    reserve(where, key, 'another worktree')
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--target', 'a', '--plan').code == 0
    assert len(Queue(where).listing()) == 2  # a plan touches no ticket
    assert project.run('--target', 'a').code == 0  # light: no turn taken
    assert [ticket.key for ticket in Queue(where).listing()] == ['another worktree']
    with_one(project)
    for args in (('--one', 'a', 'a/x.py'), ('--files', 'docs/x.md')):  # both return before the turn is asked
        reserve(where, key)
        result = project.run(*args)
        assert result.code == 0, result.out + result.err
        assert [ticket.key for ticket in Queue(where).listing()] == ['another worktree'], args


def test_the_key_is_the_worktree_not_its_main_repository(project, tmp_path, monkeypatch):
    import testing
    heavy(project, monkeypatch)
    where, first = tmp_path / 'queue', holding(tmp_path / 'queue')
    try:
        assert project.run('--target', 'a').code == 75  # the main tree's run leaves a reservation
    finally:
        first.release()
    worktree = tmp_path / 'wt'
    project.repo.git('worktree', 'add', '-q', '--detach', str(worktree), 'HEAD')
    monkeypatch.setattr(testing, '_is_heavy', lambda *_: False)
    assert project.run('--target', 'a', cwd=worktree).code == 0  # light, another worktree: not its reservation
    assert [ticket.key for ticket in Queue(where).listing()] == [key_of(project.repo.path)]
    assert project.run('--target', 'a').code == 0
    assert Queue(where).listing() == []


def test_two_runs_one_worktree_do_not_adopt_a_present_ticket(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    env, first = {**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(where)}, holding(where)
    key = testing_turn.worktree_key(tmp_path)
    waiting = testing_turn.Turn(now_ns=lambda: now[0])
    assert waiting.poll(queued(where, now), key, now[0], 'p').endswith(', place 1 of 1')
    for _ in range(2):  # the second run leaves a reservation; its retry adopts that one, never the waiting ticket
        now[0] += SECOND
        run = testing_turn.Turn(now_ns=lambda: now[0])
        found = run.take(env, 'p', 0, [].append, sleep=lambda seconds: None, key=key)
        assert found.endswith(', place 2 of 2, reserved'), found
        present, reserved = queued(where, now).listing()
        assert present.created_ns == waiting.ticket.created_ns and queued(where, now).present(present)
        assert reserved.key == key and not queued(where, now).present(reserved)
        assert reserved.created_ns == NOW + SECOND  # made once, then adopted
    waiting.release()
    first.release()


class ReadOnly(Queue):
    """A ticket folder this run can read and not write."""

    def join(self, key, expected_s, need=None, urgent=False, project=''):
        raise PermissionError(errno.EACCES, 'read-only folder')


def test_a_read_only_folder_runs_unqueued_yielding_to_older_present_tickets(tmp_path, monkeypatch):
    where, now = tmp_path / 'queue', [NOW]
    reserved = queued(where, now).join('reserved', 30.0)
    queued(where, now).leave(reserved, keep=True, now=NOW)  # older, absent, still blocking by time: never waited for
    older, newer, seen = queued(where, now).join('older', 30.0), [], []
    monkeypatch.setattr(testing_turn, 'Queue', ReadOnly)
    naps, clock, step = stepped(now)
    run, said = testing_turn.Turn(now_ns=lambda: now[0]), []

    def sleep(seconds):
        first_nap = not naps
        step(seconds)
        if first_nap:  # turn.lock free all along, yet the run waited: the older run goes, a younger one comes
            seen.append(list(run.descriptors))
            queued(where, now).leave(older, keep=False, now=now[0])
            newer.append(queued(where, now).join('newer', 30.0))

    now[0] += SECOND
    assert run.take({**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(where)}, 'p', 12.0, said.append, clock=clock, sleep=sleep,
                    key='k') is None
    assert seen == [[]] and naps == [5] and run.descriptors
    assert len(said) == 2 and 'running unqueued' in said[0] and said[1].startswith('waiting for another'), said
    assert queued(where, now).present(newer[0])  # a younger waiting run is not waited for
    assert [ticket.key for ticket in queued(where, now).listing()] == ['reserved', 'newer']
    run.release()
    queued(where, now).leave(newer[0], keep=False, now=now[0])


def test_a_lock_error_after_joining_deletes_the_ticket(tmp_path, monkeypatch):
    where = tmp_path / 'queue'

    def refuse(descriptor):
        raise OSError(errno.ENOLCK, 'no locks')

    monkeypatch.setattr(testing_turn, '_lock', refuse)
    turn, said = testing_turn.Turn(), []
    found = turn.take({**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(where)}, 'p', 12.0, said.append, sleep=lambda seconds: None,
                      key='k')
    assert found is None and turn.ticket is None and turn.descriptors == []
    assert len(said) == 1 and said[0].startswith('cannot take the test turn'), said
    assert Queue(where).listing() == []


def test_a_waiter_behind_others_names_no_past_holder(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    queue, first = queued(where, now), holding(where)
    runs = [testing_turn.Turn() for _ in range(3)]
    found = runs[0].poll(queue, 'a', now[0], 'p')
    assert re.fullmatch(r'this project, since \d\d:\d\d, place 1 of 1', found), found  # the head: who holds it
    first.release()  # free; turn.info still names that holder, and the head has not polled since
    found = runs[1].poll(queue, 'b', now[0], 'p')
    assert re.fullmatch(r'1 run queued ahead, last holder this project, since \d\d:\d\d, place 2 of 2', found), found
    found = runs[2].poll(queue, 'c', now[0], 'p')
    assert found.startswith('2 runs queued ahead, last holder this project') and found.endswith('place 3 of 3')
    for run in runs:
        run.release()


def test_paused_text_names_run_queue_and_the_place(tmp_path):
    where, said = tmp_path / 'queue', []
    first = holding(where)
    try:
        found = testing_turn.take_for(testing_turn.Turn(), tmp_path, 700.0, said.append, 'k')
    finally:
        first.release()
    note = testing_turn.paused_note(found)
    assert note.startswith('PAUSED: another test run holds the machine (another project'), note
    assert note.endswith(f'): reserved (place 1 of 1, lapses after {RESERVE_S} s); to wait for it: the same testing.py '
                         f'run with --queue, in the background (waits {testing_turn.QUEUE_MINUTES} min, longer while the queue moves); '
                         'foreground: testing.py turn --wait'), note
    assert any('not waited' in line for line in said), said


def queue_clock(monkeypatch, first=None, release_at=None, moves_until=0):
    """`run`'s Turn.take on a fake clock (POLL 60 s): `first` lets go once `release_at` s have passed, and until
    `moves_until` a run takes its slot at each nap. The naps."""
    now, naps, take = [0.0], [], testing_turn.Turn.take

    def sleep(seconds):
        naps.append(seconds)
        now[0] += seconds
        if first is not None and now[0] <= moves_until:
            first.info['taken_s'] = time.time() + now[0]
            first._write_infos()
        if release_at is not None and now[0] >= release_at and first.descriptors:
            first.release()

    monkeypatch.setattr(testing_turn, 'POLL_SECONDS', 60)
    seams = {'clock': lambda: now[0], 'sleep': sleep}
    monkeypatch.setattr(testing_turn.Turn, 'take', lambda self, *args, **kwargs: take(self, *args, **kwargs, **seams))
    return naps


def test_run_queue_waits_past_the_run_limit_and_records_the_wait(project, tmp_path, monkeypatch):
    # j791: a background job run waits QUEUE_MINUTES, not the 0 s limit `heavy` sets; runs once the holder lets go
    heavy(project, monkeypatch)
    monkeypatch.setenv(testing_turn.HARD_CALL_LIMIT_ENV, '0')  # a Claude Code session: no call cap
    first = holding(tmp_path / 'queue')
    naps = queue_clock(monkeypatch, first, release_at=720)
    try:
        result = project.run('--target', 'a', '--queue')
    finally:
        first.release()
    assert result.code == 0 and sum(naps) == 720, (result.out, naps)
    [line] = [line for line in project.lines() if line['kind'] == 'run']
    assert line['turn_wait_s'] == 720.0, line
    assert Queue(tmp_path / 'queue').listing() == []  # taken: no ticket left


@pytest.mark.parametrize('moves_until, waits', [(0, 30), (1200, 50), (9000, 90)])
def test_run_queue_past_its_bound_pauses_and_keeps_the_ticket(project, tmp_path, monkeypatch, moves_until, waits):
    """Fault: it gives up its place while the runs before it still take their turns; or never gives up."""
    heavy(project, monkeypatch)
    monkeypatch.setenv(testing_turn.HARD_CALL_LIMIT_ENV, '0')
    first = holding(tmp_path / 'queue')
    naps = queue_clock(monkeypatch, first, moves_until=moves_until)
    try:
        result = project.run('--target', 'a', '--queue')
        [kept] = Queue(tmp_path / 'queue').listing()
    finally:
        first.release()
    assert result.code == 75 and waits <= sum(naps) / 60 <= waits + 1, (result.out, naps)
    assert 'reserved (place 1 of 1' in result.out and f'waited {sum(naps):.0f} s' in result.out
    assert kept.key == key_of(project.repo.path) and not Queue(tmp_path / 'queue').present(kept)


def test_run_queue_under_a_call_cap_keeps_todays_limit(project, tmp_path, monkeypatch):
    # j791 final F2: a Pi worker or Codex call cannot outlive a 30 min wait; it pauses at once with its ticket
    heavy(project, monkeypatch)
    monkeypatch.setenv(testing_turn.HARD_CALL_LIMIT_ENV, '1')
    first = holding(tmp_path / 'queue')
    naps = queue_clock(monkeypatch)
    try:
        result = project.run('--target', 'a', '--queue')
    finally:
        first.release()
    assert result.code == 75 and sum(naps) == 0, (result.out, naps)


def test_run_without_queue_waits_todays_limit(project, tmp_path, monkeypatch):
    heavy(project, monkeypatch)
    monkeypatch.setattr(testing_turn, 'WAIT_SECONDS', 120)
    monkeypatch.setenv('SINTER_TEST_HARD_CALL_LIMIT', '0')  # the flat WAIT_SECONDS, whatever the run's estimate
    first = holding(tmp_path / 'queue')
    naps = queue_clock(monkeypatch)
    try:
        result = project.run('--target', 'a')
    finally:
        first.release()
    assert result.code == 75 and sum(naps) == 120, (result.out, naps)


def wait_turn(where, now, key='w', during=None, env=None):
    """`turn --wait` on the clock now[0]; during(naps) runs after each nap. (exit code, lines said, naps)."""
    naps, clock, step = stepped(now)
    said = []

    def sleep(seconds):
        step(seconds)
        if during is not None:
            during(naps)

    code = testing_turn_wait.wait_turn(env or {**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(where)}, key, 'p', said.append, clock=clock,
                                  sleep=sleep, now_ns=lambda: now[0])
    return code, said, naps


def test_turn_wait_exits_0_when_head_and_free_and_leaves_a_reservation(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    first = holding(where)
    code, said, naps = wait_turn(where, now, during=lambda naps: len(naps) == 2 and first.release())
    assert code == 0 and naps == [5, 5]
    assert len(said) == 1 and said[0].startswith('turn --wait: place 1 of 1, waited 10 s') and 'run now' in said[0]
    [kept] = queued(where, now).listing()
    assert (kept.key, kept.touched_ns) == ('w', now[0]) and not queued(where, now).present(kept)
    assert queued(where, now).blocking(kept, now[0] + (RESERVE_S - 1) * SECOND)  # the hand-off window
    run = holding(where)  # the probe let turn.lock go: the real run takes it
    run.release()


def test_turn_wait_keeps_the_runs_own_length(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    asked = queued(where, now)
    asked.leave(asked.join('w', 200.0, Need(1)), keep=True, now=NOW)
    assert wait_turn(where, now)[0] == 0
    [kept] = asked.listing()
    assert (kept.expected_s, kept.slots) == (200.0, 1)  # its place in the queue rests on it


def test_turn_wait_exits_75_on_timeout_and_keeps_the_ticket(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    first, ahead = holding(where), queued(where, now).join('ahead', 30.0)
    code, said, naps = wait_turn(where, now)
    first.release()
    assert code == 75 and sum(naps) == CALL_LIMIT_SECONDS - testing_turn.CALL_MARGIN_SECONDS
    assert set(naps) == {POLL_SECONDS}
    assert len(said) == 1 and 'place 2 of 2' in said[0] and 'PAUSED' in said[0], said
    _, kept = queued(where, now).listing()
    assert (kept.key, kept.touched_ns) == ('w', now[0]) and not queued(where, now).present(kept)
    queued(where, now).leave(ahead, keep=False, now=now[0])


def test_the_real_run_adopts_what_turn_wait_left_and_takes_the_lock(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    lapsed = queued(where, now).join('lapsed', 30.0)
    queued(where, now).leave(lapsed, keep=True, now=NOW)  # an older absent ticket
    now[0] += RESERVE_S * SECOND  # it blocks nobody now; it keeps its place for its own key
    assert wait_turn(where, now)[0] == 0
    run = testing_turn.Turn(now_ns=lambda: now[0])  # limit 0: a run too long to wait
    found = run.take({**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(where)}, 'p', 0, [].append, sleep=lambda seconds: None, key='w')
    assert found is None and run.descriptors
    assert keys(where, now) == ['lapsed']  # adopted, then deleted on taking
    run.release()


def test_a_newcomer_yields_to_the_reservation_during_the_hand_off(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    assert wait_turn(where, now)[0] == 0
    now[0] += SECOND
    newcomer = testing_turn.Turn()
    assert newcomer.poll(queued(where, now), 'n', now[0], 'p').startswith('1 run queued ahead')
    assert newcomer.descriptors == []
    run = testing_turn.Turn(now_ns=lambda: now[0])
    assert run.take({**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(where)}, 'p', 0, [].append, key='w') is None
    run.release()
    assert newcomer.poll(queued(where, now), 'n', now[0], 'p') is None
    newcomer.release()


def test_a_newcomer_takes_after_reserve_s_when_the_real_run_never_comes(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    assert wait_turn(where, now)[0] == 0
    newcomer = testing_turn.Turn()
    now[0] += RESERVE_S * SECOND - SECOND
    assert newcomer.poll(queued(where, now), 'n', now[0], 'p') is not None and newcomer.descriptors == []
    now[0] += SECOND
    assert newcomer.poll(queued(where, now), 'n', now[0], 'p') is None
    newcomer.release()


def test_a_present_head_waiting_in_turn_wait_is_not_skipped(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    first, newcomer, polls = holding(where), testing_turn.Turn(), []

    def during(naps):
        if len(naps) == 1:  # turn --wait waits at the head; a newcomer comes; the holder goes before either polls
            polls.append(newcomer.poll(queued(where, now), 'n', now[0], 'p'))
            first.release()
            polls.append(newcomer.poll(queued(where, now), 'n', now[0], 'p'))

    code, _, naps = wait_turn(where, now, during=during)
    assert code == 0 and naps == [5] and newcomer.descriptors == []
    assert len(polls) == 2 and all(found.startswith('1 run queued ahead') for found in polls), polls
    newcomer.release()


def test_turn_wait_in_a_nested_run_exits_0_at_once(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    first = take(where)[0]
    env = {**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(where), **first.child_env()}
    code, _, naps = wait_turn(where, now, env=env)
    assert code == 0 and naps == [] and not (where / WAITING).exists()
    first.release()


def test_turn_without_wait_is_exit_2(capsys):
    import testing
    with pytest.raises(SystemExit) as raised:
        testing.main(['turn'])
    assert raised.value.code == 2 and '--wait' in capsys.readouterr().err


def test_turn_wait_times_out_as_head_naming_the_holder(tmp_path):
    where, now = tmp_path / 'queue', [NOW]
    first = holding(where)
    code, said, _ = wait_turn(where, now)
    first.release()
    assert code == 75 and len(said) == 1 and 'place 1 of 1' in said[0] and 'PAUSED, held (this project' in said[0]


def test_turn_wait_with_no_queue_folder_goes_ahead(tmp_path):
    (tmp_path / 'file').write_text('')
    code, said, naps = wait_turn(tmp_path / 'file', [NOW])
    assert code == 0 and naps == [] and len(said) == 1 and 'unavailable' in said[0], said


def test_turn_wait_goes_ahead_when_turn_lock_cannot_be_opened(tmp_path, monkeypatch):
    def refuse(where, slot=0):
        raise PermissionError(errno.EACCES, 'read-only')  # an open error, never a held lock

    monkeypatch.setattr(testing_turn, '_open', refuse)
    code, said, naps = wait_turn(tmp_path / 'queue', [NOW])
    assert code == 0 and naps == [] and 'run now' in said[0], said  # as the real run: it goes on unqueued
    assert not testing_turn.held({**ONE_SLOT, 'SINTER_TEST_QUEUE_DIR': str(tmp_path / 'queue')})


def test_turn_wait_from_a_project_keys_its_ticket_by_the_worktree(project, tmp_path):
    result = project.repo.cli('turn', '--wait')
    assert result.code == 0 and 'run now' in result.out, result.out + result.err
    [kept] = Queue(tmp_path / 'queue').listing()
    assert kept.key == key_of(project.repo.path) == testing_turn.worktree_key(project.repo.path)


def test_a_nested_run_leaves_its_worktrees_reservation(project, tmp_path, monkeypatch):
    where, key = tmp_path / 'queue', key_of(project.repo.path)
    reserve(where, key)
    first = holding(where)
    monkeypatch.setenv('SINTER_TEST_TURN', first.token)  # started by the holder's target
    try:
        project.repo.write('a/x.py', 'changed\n')
        assert project.run('--target', 'a').code == 0  # light
        assert project.run('--files', 'docs/x.md').code == 0  # returns early
    finally:
        first.release()
    assert [ticket.key for ticket in Queue(where).listing()] == [key]


def test_plan_names_the_runs_queued_for_the_turn(project, tmp_path):
    reserve(tmp_path / 'queue', 'another worktree')
    project.repo.write('a/x.py', 'changed\n')
    [before] = Queue(tmp_path / 'queue').listing()
    result = project.run('--target', 'a', '--plan')
    assert result.code == 0 and '1 run queued for the test turn' in result.out, result.out
    [after] = Queue(tmp_path / 'queue').listing()
    assert after.touched_ns == before.touched_ns  # read only


def test_release_unlocks_before_closing(tmp_path, monkeypatch):
    calls, real = [], testing_turn._unlock
    monkeypatch.setattr(testing_turn, '_unlock', lambda descriptor: (calls.append(descriptor), real(descriptor)))
    turn = take(tmp_path)[0]
    descriptor = turn.descriptors[0][1]
    turn.release()
    assert calls == [descriptor] and turn.descriptors == []
