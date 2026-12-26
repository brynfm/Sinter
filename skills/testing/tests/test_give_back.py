"""Several slots only while nobody else could use one, and the small lanes' longer runs. In a real run: test_lanes."""
import pytest
import testing_budget
import testing_give_back
import testing_short
import testing_slots
import testing_turn
from testing_queue import Queue
from testing_slots import Need, Settle
from test_turn_share import GIB, Waiter, holding, of, release, room, where  # noqa: F401  (where: the fixture)

BOTH = Need(2, 2 * GIB, 'mine', ('a', 'b'), Settle(1, GIB))
HOLD = Need(None, 0)


@pytest.mark.parametrize('waits, slots', [
    ([], [0, 1]), ([of('other', 'x')], [0]), ([of('mine', 'a')], [0, 1]), ([of('other', 'x', slots=2)], [0, 1]),
    ([HOLD, of('other', 'x')], [0, 1]), ([of('mine', 'a'), of('other', 'x')], [0]),
    ([of('mine', 'a', slots=2), of('other', 'x')], [0, 1]),
    ([of('other', 'x', reserve=6 * GIB)], [0, 1])])
def test_a_run_starts_on_both_slots_only_while_nobody_could_use_one(where, monkeypatch, waits, slots):  # noqa: F811
    """Faults: both taken before a run that waits; a slot left empty for one that could not start on it (its unit,
    width or memory), or that stands behind such a one."""
    room(monkeypatch, 6)
    queue = Queue(where)
    tickets = [queue.join(f'another {number}', 60.0, need) for number, need in enumerate(waits)]
    run = Waiter(where, 'mine', BOTH)
    run.queue.now_ns = queue.now_ns  # one clock
    run.turn.queue, run.turn.ticket = run.queue, run.queue.join('mine', 1.0, BOTH, urgent=True)  # ahead
    assert run.turn.poll(run.queue, 'mine', queue.now_ns(), 'p', 0.0, BOTH) is None and run.slots() == slots
    assert bool(run.turn.settled) == (slots == [0])
    release(run)
    for ticket in tickets:
        queue.leave(ticket, keep=False, now=queue.now_ns())


def test_a_place_whose_owner_is_gone_gets_no_slot_back(where):  # noqa: F811
    run, queue = holding(where, BOTH), Queue(where)
    ticket = queue.join('gone', 60.0, of('other', 'x'))
    assert testing_give_back.slots_to_keep(run) == 1
    queue.leave(ticket, keep=True, now=queue.now_ns())
    assert testing_give_back.slots_to_keep(run) is None
    release(run)


def short_wait(where, need, held):
    """What the run on both slots is asked while a short run of `need` waits (None: keep all), and after it."""
    asked, clock = [], iter(range(0, 10_000, 5))
    turn = testing_turn.Turn()
    turn.queue_limit = 12.0
    refused = testing_short.take(turn, 'p', 5.0, lambda _line: None, need, env={'SINTER_TEST_QUEUE_DIR': str(where)},
                                 clock=lambda: next(clock),
                                 sleep=lambda _seconds: asked.append(testing_give_back.slots_to_keep(held)))
    assert refused is not None
    return asked, testing_give_back.slots_to_keep(held)


def test_a_short_run_that_finds_both_small_lanes_held_gets_a_big_one_back(where, monkeypatch):  # noqa: F811
    """Faults: it has no ticket, so a run on both slots never learns of it; its mark outlives it, or stands for a run
    that waits for something else."""
    run = holding(where, BOTH)
    assert short_wait(where, of('mine', 'a'), run)[0].count(1) == 0  # both small lanes free: it waits for a unit
    lanes = [testing_turn.Turn() for _ in testing_turn.SHORT_SLOTS]
    assert all(lane.try_short(where, 'p', 5.0, of(f'lane {number}', 'x')) is None for number, lane in enumerate(lanes))
    asked, after = short_wait(where, of('other', 'x'), run)
    assert asked and set(asked) == {1} and after is None
    assert set(short_wait(where, of('mine', 'a'), run)[0]) == {None}  # its unit runs: a slot would not start it
    lanes.pop().release()
    room(monkeypatch, 3)  # what is left of memory holds it only once the run on both slots keeps one
    asked, _ = short_wait(where, of('other', 'x', reserve=2 * GIB), run)
    assert asked and set(asked) == {1}
    run.unit_started('a')
    run.give_back(1)
    assert testing_turn._lock_free(where, 1) and not testing_turn._lock_free(where, 0)
    assert testing_turn._info(where, 0)['slots'] == [0] and 1 not in run.taken_since(0)
    release(run, *lanes)


def test_a_long_run_takes_the_second_small_lane_only_while_test_runs_hold_every_normal_slot(where):  # noqa: F811
    """Faults: it stays queued though a small lane would do; it shuts the short runs out; it starts beside a build
    whose memory nobody knows."""
    first, second = holding(where, of('f', 'a')), holding(where, of('g', 'b'))
    ahead, long, more = (Waiter(where, name, of(name, 'd')) for name in ('ahead', 'long', 'more'))
    long.turn.small, more.turn.small = long.need, more.need
    assert ahead.poll() is not None and long.poll() is None and more.poll() is not None
    assert long.slots() == [testing_turn.SHORT_SLOTS[1]] and long.turn.lane == 'small'
    assert testing_short.timeout(long.turn, 9000.0) == 9000.0  # a long run: the short runs' limit is not its own
    release(long, second)
    assert more.poll() is not None and more.slots() == []
    release(first, ahead)
    build = holding(where, HOLD)
    assert more.poll() is not None and more.slots() == []
    release(build, more)


def test_a_run_whose_unit_runs_in_a_small_lane_lets_the_next_pass(where):  # noqa: F811
    """Fault: a normal slot stands free for the whole length of the long run in the small lane."""
    first, second = holding(where, of('f', 'a')), holding(where, of('g', 'b'))
    long = Waiter(where, 'long', of('i', 'd'))
    long.turn.small = long.need
    assert long.poll() is None
    release(second)
    same, other = Waiter(where, 'same', of('i', 'd')), Waiter(where, 'other', of('h', 'c'))
    assert 'd running in another run' in same.poll()
    assert other.poll() is None and other.slots() == [1]
    release(first, long, same, other)


def test_only_a_run_as_fast_in_a_small_lane_may_take_one():
    """Fault: a run that needs four workers, much or unknown memory sits in a lane of two."""
    peak = {'kind': 'run', 'target': 'a', 'passed': True, 'peak_rss_bytes': GIB,
            'peak_scope': testing_slots.testing_peak.PEAK_SCOPE}
    plain, wide = [('a', ['tests/a.sh'])], [('a', ['python', '-m', 'pytest', '-n', '4'])]
    one = of('f', 'a')
    assert testing_short.small_need(plain, [peak], one, False, {}).units == ('a',)
    for units, records, need, packs in (
            (plain, [], one, False), (plain, [peak], one, True), (wide, [peak], one, False),
            (plain, [peak], HOLD, False),
            (plain, [{**peak, 'peak_rss_bytes': testing_short.SHORT_PEAK_GIB * testing_budget.GIB + 1}], one, False)):
        assert testing_short.small_need(units, records, need, packs, {}) is None
