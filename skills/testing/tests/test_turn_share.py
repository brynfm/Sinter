"""Sharing the slots while runs wait: a run held up by its own project's run lets the next pass, a run of several units
settles for one free slot, other holders' memory counts once; files written by an older runner, both ways."""
import json
import os
import subprocess
import sys

import pytest
import testing_budget
import testing_peak
import testing_slots
import testing_turn
import testing_turn_wait
from testing_queue import SECOND_NS, WAITING, Queue
from testing_slots import Need, Settle
from testing_turn import Turn

GIB = testing_budget.GIB
NOW = 1_800_000_000 * SECOND_NS


@pytest.fixture
def where(tmp_path, monkeypatch):
    """Two slots on any machine, memory roomy, what this process holds not counted."""
    monkeypatch.setenv('SINTER_TEST_SLOTS', '2')
    monkeypatch.setattr(testing_slots, 'machine_threads', lambda *args: 16)
    room(monkeypatch, 1000)
    monkeypatch.setattr(testing_peak, 'holder_rss', lambda info: 0)
    return tmp_path / 'queue'


def room(monkeypatch, gib):
    monkeypatch.setattr(testing_budget, 'read_memory',
                        lambda *args, **kwargs: testing_budget.Memory(gib + testing_budget.FLOOR_GIB, None))


def of(folder, *units, slots=1, reserve=0, settle=None):
    return Need(slots, reserve, folder, units, settle)


class Waiter:
    """A run waiting in the queue: poll() -> None once it holds its slots, else what it waits for."""

    def __init__(self, where, key, need):
        self.turn, self.queue, self.key, self.need = Turn(lambda: NOW), Queue(where, lambda: NOW), key, need
        self.queue.sleep = lambda _seconds: None

    def poll(self):
        return self.turn.poll(self.queue, self.key, NOW, 'p', 0.0, self.need)

    def slots(self):
        return [slot for slot, _ in self.turn.descriptors]


def holding(where, need, expected=0.0):
    turn = Turn()
    assert turn.try_take(where, 'p', expected, need=need) is None
    return turn


def release(*runs):
    for run in runs:
        (run.turn if isinstance(run, Waiter) else run).release()


# -- a run held up by its own project's run

def test_the_next_run_passes_one_that_waits_for_its_own_projects_run(where):
    first = holding(where, of('f', 'a'))
    second, other = Waiter(where, 'second', of('f', 'a')), Waiter(where, 'other', of('g', 'z'))
    assert 'a running in another run' in second.poll()
    assert other.poll() is None and other.slots() == [1]
    first.release()
    late = Waiter(where, 'late', of('h', 'y'))
    assert 'queued ahead' in late.poll()  # free slot 0 is the older run's, whoever polls first
    assert second.poll() is None and second.slots() == [0]
    release(second, other, late)


def test_a_run_passing_when_the_other_projects_run_just_ended_lets_go(where, monkeypatch):
    first, beside = holding(where, of('f', 'a')), holding(where, of('h', 'y'))
    second, other = Waiter(where, 'second', of('f', 'a')), Waiter(where, 'other', of('g', 'z'))
    second.poll()
    real = other.turn.try_take

    def ends_in_between(*args, **kwargs):
        first.release()  # after the queue was read, before the slot is tried
        return real(*args, **kwargs)

    monkeypatch.setattr(other.turn, 'try_take', ends_in_between)
    assert 'an older run goes first' in other.poll() and other.slots() == [] and other.turn.ticket is not None
    assert second.poll() is None and second.slots() == [0]
    release(second, other, beside)


@pytest.mark.parametrize('waiting, passing', [
    (of('f', 'a', 'b'), of('f', 'b')),              # it would hold the older run's unit itself: passed for ever
    (of('f', 'a', slots=2), of('g', 'z')),          # needs a slot more than its project's run frees
    (Need(None, 0, 'f', ('a',)), of('g', 'z'))])    # the full tier: every slot
def test_a_run_that_passing_would_delay_is_never_passed(where, waiting, passing):
    first = holding(where, of('f', 'a'))
    second, other = Waiter(where, 'second', waiting), Waiter(where, 'other', passing)
    assert second.poll() is not None
    assert 'queued ahead' in other.poll()
    release(first, second, other)


@pytest.mark.parametrize('third, passes', [(of('f', 'a', 'c'), True), (of('f', 'c'), False)])
def test_two_older_runs_are_passed_only_when_one_waits_for_the_other_anyway(where, third, passes):
    first = holding(where, of('f', 'a', 'c'))
    waiting = Waiter(where, 'second', of('f', 'a')), Waiter(where, 'third', third)
    assert all(run.poll() is not None for run in waiting)
    other = Waiter(where, 'other', of('g', 'z'))
    assert (other.poll() is None) is passes
    release(first, other, *waiting)


def test_runs_passed_wait_one_for_the_other_in_a_row(where):
    first = holding(where, of('f', 'a', 'c'))
    waiting = [Waiter(where, name, of('f', *units)) for name, units in (('2', 'ac'), ('3', 'a'), ('4', 'c'))]
    assert all(run.poll() is not None for run in waiting)
    other = Waiter(where, 'other', of('g', 'z'))
    assert other.poll() is not None  # 3 and 4 start together once 2 ends
    release(first, other, *waiting)


def test_a_holders_estimated_end_comes_from_the_epoch_clock(where, monkeypatch):
    monkeypatch.setattr(testing_turn.time, 'time', lambda: 1000.0)  # a local time crosses clock changes
    first = holding(where, of('f', 'a'), 60.0)
    assert first.info['until_epoch_s'] == 1060.0
    release(first)


def test_a_run_never_passes_one_that_memory_would_not_hold_beside_it(where, monkeypatch):
    room(monkeypatch, 8)
    first = holding(where, of('f', 'a', reserve=2 * GIB))
    second = Waiter(where, 'second', of('f', 'a', reserve=4 * GIB))
    second.poll()
    big = Waiter(where, 'big', of('g', 'z', reserve=5 * GIB))
    small = Waiter(where, 'small', of('h', 'y', reserve=4 * GIB))
    assert 'queued ahead' in big.poll()
    release(big)
    assert small.poll() is None  # 4 + 4: both fit once the first ends
    first.release()
    assert second.poll() is None
    release(second, small)


def test_a_free_slots_leftover_info_lets_nobody_pass(where):
    holding(where, of('f', 'a')).release()  # its info stays
    second, other = Waiter(where, 'second', of('f', 'a')), Waiter(where, 'other', of('g', 'z'))
    second.turn._join(second.queue, 'second', 0.0, NOW, second.need)
    assert 'queued ahead' in other.poll()
    release(second, other)


def test_turn_wait_passes_too(where):
    first = holding(where, of('f', 'a'))
    second = Waiter(where, 'second', of('f', 'a'))
    second.poll()
    Queue(where, lambda: NOW).leave(Queue(where, lambda: NOW).join('w', 1.0, of('g', 'z')), keep=True, now=NOW)
    said = []
    code = testing_turn_wait.wait_turn({'SINTER_TEST_QUEUE_DIR': str(where), 'SINTER_TEST_SLOTS': '2'}, 'w', 'p',
                                       said.append, clock=lambda: 0.0, sleep=pytest.fail, now_ns=lambda: NOW)
    assert code == 0, said
    release(first, second)


# -- a run that settles for less

PACKED = of('g', 'x', 'y', slots=2, reserve=6 * GIB, settle=Settle(1, 4 * GIB, 600.0))


def test_a_packing_run_starts_on_the_one_free_slot_and_says_so(where):
    first = holding(where, of('f', 'a'))
    run = Waiter(where, 'k', PACKED)
    assert run.poll() is None and run.slots() == [1]
    fields = run.turn.run_fields()
    assert fields['slots'] == [1] and fields['settled'].startswith('1 of 2 slots held'), fields
    info = testing_turn._info(where, 1)
    assert info['reserve_bytes'] == 4 * GIB and info['until_epoch_s'] - info['taken_s'] == pytest.approx(600, abs=5)
    release(first, run)


def test_a_packing_run_takes_both_when_both_are_free(where):
    run = Waiter(where, 'k', PACKED)
    assert run.poll() is None and run.slots() == [0, 1] and 'settled' not in run.turn.run_fields()
    release(run)


FULL = Need(None, 6 * GIB, 'f', ('a', 'b'), Settle(1, 4 * GIB, 600.0))


def test_a_full_run_starts_on_the_one_free_slot_and_steps_aside_for_its_own_projects_run(where):
    first = holding(where, of('f', 'a'))  # runs one of its units: it cannot start beside it
    full, other = Waiter(where, 'full', FULL), Waiter(where, 'other', of('g', 'z'))
    assert 'a running in another run' in full.poll()
    ticket = Queue(where, lambda: NOW).listing()[0]
    assert (ticket.slots, ticket.units, ticket.settle) == (None, FULL.units, FULL.settle)
    assert other.poll() is None and other.slots() == [1]  # not held up behind it
    first.release()
    assert full.poll() is None and full.slots() == [0], 'one slot free: enough'
    release(full, other)


def test_a_short_run_passes_a_long_one_that_came_first_and_the_long_one_goes_next(where, monkeypatch):
    first, second = holding(where, of('f', 'a')), holding(where, of('g', 'b'))
    clock = [NOW]
    runs = [Waiter(where, name, of(name, name)) for name in ('long', 'short')]
    for run, length in zip(runs, (1800.0, 60.0)):
        run.queue.now_ns = lambda: clock[0]
        run.poll = lambda run=run, length=length: run.turn.poll(run.queue, run.key, clock[0], 'p', length, run.need)
        assert run.poll() is not None
        clock[0] += 60 * SECOND_NS
    long, short = runs
    first.release()
    assert long.poll() is not None and short.poll() is None
    second.release()
    assert long.poll() is None
    release(long, short)


def test_a_one_command_full_run_that_may_settle_is_passed_only_by_other_projects(where):
    first = holding(where, of('f', 'a'))
    full = Waiter(where, 'full', Need(None, 6 * GIB, 'f', ('full',), Settle(1, 6 * GIB, 60.0)))
    own, other = Waiter(where, 'own', of('f', 'b')), Waiter(where, 'other', of('g', 'z'))
    assert full.poll() is not None
    assert own.poll() is not None, 'it runs b too: they would hold each other up'
    release(own)
    assert other.poll() is None and other.slots() == [1]
    first.release()
    assert full.poll() is None and full.slots() == [0]
    release(full, other)


def test_a_ticket_keeps_its_smaller_share_for_turn_wait(where):
    queue = Queue(where, lambda: NOW)
    own = queue.join('w', 1.0, PACKED)
    queue.refresh(own)
    queue.leave(own, keep=True, now=NOW)
    first = holding(where, of('f', 'a'))
    said = []
    code = testing_turn_wait.wait_turn({'SINTER_TEST_QUEUE_DIR': str(where), 'SINTER_TEST_SLOTS': '2'}, 'w', 'p',
                                       said.append, clock=lambda: 0.0, sleep=pytest.fail, now_ns=lambda: NOW)
    assert code == 0, said
    first.release()


def test_a_caller_cut_at_the_call_limit_settles_only_while_the_longer_run_still_fits(where, monkeypatch):
    monkeypatch.setenv(testing_turn.HARD_CALL_LIMIT_ENV, '1')
    first, clock = holding(where, of('f', 'a')), [0.0]
    env = {'SINTER_TEST_QUEUE_DIR': str(where), 'SINTER_TEST_SLOTS': '2'}

    def take(seconds, beside=None):
        """The waited seconds when it got its slots, else None; `beside` ends after 100 s."""
        clock[0], run = 0.0, Turn()

        def sleep(nap):
            clock[0] += nap
            if beside is not None and clock[0] >= 100:
                beside.release()

        need = of('g', 'x', 'y', slots=2, settle=Settle(1, 0, seconds))
        holder = run.take(env, 'p', 300.0, lambda _text: None, 200.0, clock=lambda: clock[0], sleep=sleep, key='k',
                          need=need)
        run.release()
        return clock[0] if holder is None else None

    assert take(400.0) == 0  # 400 s, stretched, fits the call
    assert take(500.0) is None  # never fits: both slots or nothing, for the whole wait
    assert take(400.0, holding(where, of('h', 'z'))) is None  # one slot free after 100 s: too late for it
    assert take(300.0, holding(where, of('h', 'z'))) == 100
    first.release()


@pytest.mark.parametrize('stored', [None, [1, 5], [2, 5, 1.0], [0, 5, 1.0], [1, -5, 1.0], [1, 5, 'x'], [True, 5, 1.0]])
def test_a_malformed_smaller_share_reads_as_none(where, stored):
    path = where / WAITING / f'{NOW:020d}-ab.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'key': 'k', 'touched_ns': NOW, 'expected_s': 1.0, 'slots': 2, 'settle': stored}))
    [ticket] = Queue(where, lambda: NOW).listing()
    assert (ticket.slots, ticket.settle) == (2, None)


# -- memory another holder has taken already

def test_a_holders_memory_in_use_is_not_asked_for_twice(where, monkeypatch):
    room(monkeypatch, 6)
    first = holding(where, of('f', 'a', reserve=8 * GIB))
    waiting = Waiter(where, 'k', of('g', 'z', reserve=2 * GIB))
    assert 'memory' in waiting.poll()
    monkeypatch.setattr(testing_peak, 'holder_rss', lambda info: 5 * GIB)  # 3 of its 8 left to take
    assert waiting.poll() is None
    release(first, waiting)


def test_a_holder_names_its_process(where):
    first = holding(where, of('f', 'a'))
    info = testing_turn._info(where, 0)
    assert info['pid'] == os.getpid() and isinstance(info['taken_s'], float)
    first.release()


def test_an_error_reading_a_holder_leaves_no_slot_locked(where, monkeypatch):
    first = holding(where, of('f', 'a'))

    def fails(_info):
        raise OSError(1450, 'short of resources')

    monkeypatch.setattr(testing_peak, 'holder_rss', fails)
    run = Turn()
    with pytest.raises(OSError):
        run.try_take(where, 'p', need=of('g', 'z'))
    with pytest.raises(OSError):
        run.try_short(where, 'p', 1.0, of('g', 'z'))
    assert testing_turn._lock_free(where, 1) and testing_turn._lock_free(where, testing_turn.SHORT_SLOTS[0])
    first.release()


def test_an_os_error_in_the_process_list_reads_as_unknown(monkeypatch):
    psutil = pytest.importorskip('psutil')

    def fails(*_args, **_named):
        raise OSError(1450, 'short of resources')

    monkeypatch.setattr(psutil, 'Process', fails)
    assert testing_peak.holder_rss({'pid': os.getpid(), 'taken_s': 4e9}) == 0


def test_a_holder_over_its_reserve_gives_no_room_away(where, monkeypatch):
    first, second = holding(where, of('f', 'a', reserve=2 * GIB)), holding(where, of('g', 'z', reserve=GIB))
    monkeypatch.setattr(testing_peak, 'holder_rss', lambda info: 3 * GIB)
    assert second.others_reserves() == [0]
    release(first, second)


def test_what_a_holder_holds_is_unknown_unless_its_process_took_the_slots():
    psutil = pytest.importorskip('psutil')
    taken = 4e9  # after this process started
    here = {'pid': os.getpid(), 'taken_s': taken}
    before = testing_peak.holder_rss(here)
    child = subprocess.Popen([sys.executable, '-c', 'print(1, flush=True); input()'], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE)
    try:
        child.stdout.readline()  # up: its memory no longer grows between two readings
        runner = psutil.Process().memory_info().rss
        assert before < testing_peak.holder_rss(here) < testing_peak._tree_rss(os.getpid()) - runner // 2
    finally:
        child.communicate(b'x')
    assert testing_peak.holder_rss({'pid': os.getpid(), 'taken_s': 1.0}) == 0  # the id given to a later process
    gone = subprocess.Popen([sys.executable, '-c', ''])
    gone.wait()
    pid = gone.pid
    del gone  # Windows keeps the id while a handle is open
    assert testing_peak.holder_rss({'pid': pid, 'taken_s': 1.0}) == 0
    for info in ({}, {'pid': os.getpid()}, {'pid': 'x', 'taken_s': taken}, {'pid': True, 'taken_s': taken},
                 {'pid': -1, 'taken_s': taken}):
        assert testing_peak.holder_rss(info) == 0


def test_no_psutil_counts_the_whole_reserve(monkeypatch):
    monkeypatch.setattr(testing_peak, 'psutil', None)
    assert testing_peak.holder_rss({'pid': os.getpid(), 'taken_s': 4e9}) == 0


# -- beside a runner of an older version (it reads fields by name and writes neither settle, pid nor taken_s)

def test_an_older_runners_ticket_and_info_are_read_as_whole_and_all_or_none(where, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setenv('SINTER_TEST_SLOTS', '2')
    monkeypatch.setattr(testing_slots, 'machine_threads', lambda *args: 16)
    room(monkeypatch, 9)
    old = testing_turn._open(where, 0)
    testing_turn._lock(old)
    testing_turn.info_path(where, 0).write_text(json.dumps({
        'token': 'x', 'project': 'q', 'since': '10:00', 'reserve_bytes': 8 * GIB, 'slots': [0], 'record_folder': 'f',
        'units': ['a']}))
    path = where / WAITING / f'{NOW - 1:020d}-ab.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'key': 'old', 'touched_ns': NOW, 'expected_s': 1.0, 'slots': 1, 'reserve_bytes': 0,
                                'record_folder': 'f', 'units': ['a'], 'urgent': False}))
    run = Waiter(where, 'k', of('g', 'z', reserve=2 * GIB))
    assert 'memory' in run.poll()  # passed the old ticket (its project's run holds its unit); 8 + 2 GiB > 9
    run.need = of('g', 'z', reserve=GIB)
    assert run.poll() is None
    testing_turn._free(old)
    run.turn.release()


def test_an_older_runner_finds_every_field_it_reads(where):
    run = Waiter(where, 'k', PACKED)
    first = holding(where, of('g', 'x'))
    run.poll()
    [path] = (where / WAITING).iterdir()
    ticket, info = json.loads(path.read_text(encoding='utf-8')), testing_turn._info(where, 0)
    assert {name: ticket[name] for name in ('key', 'slots', 'reserve_bytes', 'record_folder', 'units', 'urgent')} == {
        'key': 'k', 'slots': 2, 'reserve_bytes': 6 * GIB, 'record_folder': 'g', 'units': ['x', 'y'], 'urgent': False}
    assert (info['slots'], info['reserve_bytes'], info['record_folder'], info['units']) == ([0], 0, 'g', ['x'])
    release(first, run)
