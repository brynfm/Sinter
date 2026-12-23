"""Short lane: a run expected to end soon takes its own slot beside held normal slots; a long run still waits."""
import json
import os
from types import SimpleNamespace

import pytest
import testing_budget
import testing_short
import testing_slots
import testing_turn
from testing_queue import Queue
from testing_slots import ALL, Need
from testing_turn import Turn


@pytest.fixture
def two_slots(monkeypatch):
    monkeypatch.setenv('SINTER_TEST_SLOTS', '2')
    monkeypatch.setattr(testing_slots, 'machine_threads', lambda *args: 16)
    room = testing_budget.Memory(1000 + testing_budget.FLOOR_GIB, None)
    monkeypatch.setattr(testing_budget, 'read_memory', lambda *args, **kwargs: room)


def never_sleep(_seconds):
    raise AssertionError('the short run waited')


def test_a_short_run_goes_ahead_while_every_normal_slot_is_held(tmp_path, two_slots):
    where = tmp_path / 'queue'
    first, second = Turn(), Turn()
    assert first.try_take(where, 'p', need=Need(1)) is None and second.try_take(where, 'p', need=Need(1)) is None
    short, said = Turn(), []
    assert testing_short.take(short, 'p', 60.0, said.append, Need(1), sleep=never_sleep) is None
    assert [slot for slot, _ in short.descriptors] == [testing_turn.SHORT_SLOT]
    assert short.run_fields()['lane'] == 'short' and short.overlap == {0, 1}
    assert testing_turn.SHORT_SLOT in first.others_held()  # the holders count it as overlap
    long = Turn()
    assert long.take(os.environ, 'p', 0, said.append, 600.0, need=ALL) is not None and long.descriptors == []
    for turn in (first, second, short):
        turn.release()


def test_a_full_run_never_takes_the_short_slot(tmp_path, two_slots):
    where = tmp_path / 'queue'
    short = Turn()
    assert short.try_short(where, 'p', 60.0, Need(1)) is None
    full = Turn()
    assert full.try_take(where, 'p', need=ALL) is None
    assert sorted(slot for slot, _ in full.descriptors) == [0, 1]
    short.release(), full.release()


def test_only_a_known_short_targeted_run_qualifies():
    config = SimpleNamespace(target=lambda unit: SimpleNamespace(budget_seconds={'a': 60, 'b': 150}.get(unit)))
    hooks = SimpleNamespace(_unit_expected=lambda records, plan, unit: None)
    plan, full = SimpleNamespace(full=False), SimpleNamespace(full=True)
    assert testing_short.short_seconds(config, [], plan, ['a'], hooks, {}) == 60
    assert testing_short.short_seconds(config, [], plan, ['a', 'b'], hooks, {}) is None  # 210 s: too long
    assert testing_short.short_seconds(config, [], plan, ['c'], hooks, {}) is None       # nothing known
    assert testing_short.short_seconds(config, [], full, ['a'], hooks, {}) is None
    assert testing_short.short_seconds(config, [], plan, ['a'], hooks, {'SINTER_BEHIND': '1'}) is None
    peak = [{'kind': 'run', 'target': 'a', 'passed': True, 'peak_rss_bytes': 3 * testing_budget.GIB}]
    assert testing_short.short_seconds(config, peak, plan, ['a'], hooks, {}) is None


def test_a_short_lane_unit_runs_two_pytest_workers():
    gate = testing_short.capped(testing_budget.Gate(asked=8))
    assert gate.workers == 2 and gate.record == {'asked': 8, 'used': 2, 'why': 'short lane'}
    assert testing_short.capped(testing_budget.Gate(asked=2)).workers is None


def test_the_lane_reserves_for_its_own_worker_cap():
    unit = ['python', '-m', 'pytest', '-n', '4']
    share = int(testing_budget.workers_gib(testing_short.SHORT_WORKERS) * testing_budget.GIB)
    need = testing_short.lane_need([('a', unit), ('b', unit), ('c', unit)], [], 'f', True)
    assert need == Need(1, testing_short.SHORT_LANES * share, 'f', ('a', 'b', 'c'))
    assert testing_short.lane_need([('a', unit), ('b', unit)], [], 'f', False).reserve_bytes == share


def test_a_go_gate_is_capped_from_the_command():
    gate = testing_short.capped(testing_budget.GO, ['{python}', '-m', 'pytest', '-n', '4'])
    assert gate.workers == 2 and gate.asked == 4


def test_a_short_run_never_takes_a_normal_slot_from_a_reservation(tmp_path, two_slots, monkeypatch):
    monkeypatch.setattr(testing_turn, 'WAIT_SECONDS', 0)
    where = tmp_path / 'queue'
    lane = Turn()
    assert lane.try_short(where, 'p', 60.0, Need(1)) is None  # the lane is busy
    queue = Queue(where)
    ticket = queue.join('another worktree', 600.0)
    queue.leave(ticket, keep=True, now=queue.now_ns())  # a full run's reserved place
    short = Turn()
    assert testing_short.take(short, 'p', 60.0, [].append, Need(1), sleep=never_sleep) is not None
    assert short.descriptors == []
    lane.release()


def test_a_short_run_with_queue_waits_its_queue_limit_for_the_lane(tmp_path, two_slots, monkeypatch):
    # j791: run --queue sets turn.queue_limit; the short lane waits that long, not wait_limit (0 here)
    monkeypatch.setattr(testing_turn, 'WAIT_SECONDS', 0)
    where, now, naps = tmp_path / 'queue', [0.0], []
    lane = Turn()
    assert lane.try_short(where, 'p', 60.0, Need(1)) is None  # the lane is busy
    queue = Queue(where)
    ticket = queue.join('another worktree', 600.0)
    queue.leave(ticket, keep=True, now=queue.now_ns())  # a reserved place: no normal slot either

    def sleep(seconds):
        naps.append(seconds)
        now[0] += seconds
        if now[0] >= 300:
            lane.release()

    short = Turn()
    short.queue_limit = 600.0
    assert testing_short.take(short, 'p', 60.0, [].append, Need(1), clock=lambda: now[0], sleep=sleep) is None
    assert sum(naps) == 300 and short.waited_s == 300 and short.lane == 'short', naps
    short.release()


def test_a_lane_wait_tells_memory_from_a_held_lane(tmp_path, two_slots, monkeypatch):
    where, now, beside, lane = tmp_path / 'queue', [0.0], Turn(), Turn()
    enough = testing_budget.read_memory()
    low = testing_budget.Memory(testing_budget.FLOOR_GIB, None)
    assert beside.try_take(where, 'p', need=Need(1)) is None
    queue = Queue(where)
    queue.leave(queue.join('another worktree', 600.0), keep=True, now=queue.now_ns())  # no normal slot either
    monkeypatch.setattr(testing_budget, 'read_memory', lambda *args, **kwargs: low)

    def sleep(seconds):
        now[0] += seconds
        if not lane.descriptors:
            monkeypatch.setattr(testing_budget, 'read_memory', lambda *args, **kwargs: enough)
            assert lane.try_short(where, 'p', 60.0, Need(1)) is None

    short = Turn()
    short.queue_limit, short.records = 20.0, tmp_path / 'records'
    need = Need(1, testing_budget.GIB)
    assert testing_short.take(short, 'p', 60.0, [].append, need, clock=lambda: now[0], sleep=sleep) is not None
    assert short.memory_gated is False  # the pause names the lane's holder
    line = json.loads((tmp_path / 'records' / 'waits.jsonl').read_text(encoding='utf-8'))
    assert line['why'] == {'memory': 5.0, 'slots': 15.0} and line['lane'] == 'short'
    lane.release()
    beside.release()


def test_a_lane_wait_with_a_normal_slot_free_but_no_memory_says_memory(tmp_path, two_slots, monkeypatch):
    now, lane, short = [0.0], Turn(), Turn()
    assert lane.try_short(tmp_path / 'queue', 'p', 60.0, Need(1)) is None
    low = testing_budget.Memory(testing_budget.FLOOR_GIB, None)
    monkeypatch.setattr(testing_budget, 'read_memory', lambda *args, **kwargs: low)
    short.queue_limit = 10.0
    held = testing_short.take(short, 'p', 60.0, [].append, Need(1, testing_budget.GIB), clock=lambda: now[0],
                              sleep=lambda seconds: now.__setitem__(0, now[0] + seconds))
    assert held is not None and short.memory_gated and short.waited_for == {'memory': 10.0}
    lane.release()


def test_the_short_lane_is_not_counted_as_a_normal_slot(tmp_path, two_slots):
    lane = Turn()
    assert lane.try_short(tmp_path / 'queue', 'p', 60.0, Need(1)) is None
    assert testing_turn.held(os.environ) == 0
    lane.release()


def test_a_memory_refusal_of_the_lane_names_memory(tmp_path, two_slots, monkeypatch):
    monkeypatch.setattr(testing_turn, 'WAIT_SECONDS', 0)
    room = testing_budget.Memory(5 + testing_budget.FLOOR_GIB, None)
    monkeypatch.setattr(testing_budget, 'read_memory', lambda *args, **kwargs: room)
    where, gib = tmp_path / 'queue', testing_budget.GIB
    first, second = Turn(), Turn()
    assert first.try_take(where, 'p', need=Need(1, 0)) is None and second.try_take(where, 'p', need=Need(1, 0)) is None
    for turn in (first, second):  # their reserves, as a run with history writes them
        turn.info['reserve_bytes'] = 10 * gib
        turn._write_infos()
    short = Turn()
    assert testing_short.take(short, 'p', 60.0, [].append, Need(1, gib), sleep=never_sleep) is not None
    assert short.memory_gated
    first.release(), second.release()
