"""Test slots (testing_slots): how many heavy runs share the machine, what one run needs, its memory reserve, and the
memory check before two runs overlap. Fakes only: no real CPU count or memory reading decides a test."""
import pytest

import testing_budget
import testing_peak
import testing_slots
from testing_budget import Memory

GIB = 1024 ** 3
PYTEST_4 = ['python', '-m', 'pytest', '-n', '4']
PYTEST = ['python', '-m', 'pytest']


def peak_line(unit='a', peak=GIB, **fields):
    """A passed run line of `unit` with a peak; fields override."""
    return {'kind': 'run', 'target': unit, 'passed': True, 'peak_rss_bytes': peak, **fields}


@pytest.mark.parametrize('threads, env, slots', [
    (4, {}, 1), (8, {}, 1), (16, {}, 2), (32, {}, 2), (1, {}, 1),
    (32, {'SINTER_TEST_SLOTS': '4'}, 4), (16, {'SINTER_TEST_SLOTS': '9'}, 2), (16, {'SINTER_TEST_SLOTS': '0'}, 1),
    (16, {'SINTER_TEST_WORKERS': '0'}, 2), (16, {'SINTER_TEST_RESERVE_THREADS': 'x'}, 2),
    (16, {'SINTER_TEST_WORKERS': '2', 'SINTER_TEST_SLOTS': '4'}, 4)])
def test_slot_count(threads, env, slots):
    assert testing_slots.slot_count(env, threads) == slots


def test_cgroup_quota_caps_the_threads(tmp_path, monkeypatch):
    monkeypatch.setattr(testing_slots.os, 'process_cpu_count', lambda: 16, raising=False)
    monkeypatch.setattr(testing_budget, 'usable_cpus', lambda: 16)
    cpu_max = tmp_path / 'cpu.max'
    cpu_max.write_text('400000 100000\n')
    assert testing_slots.machine_threads(cpu_max) == 4
    cpu_max.write_text('max 100000\n')
    assert testing_slots.machine_threads(cpu_max) == 16
    assert testing_slots.machine_threads(tmp_path / 'missing') == 16


@pytest.mark.parametrize('command, need', [
    (['python', '-m', 'pytest', '-n', '4'], 1), (['python', '-m', 'pytest', '-n8'], 2),
    (['python', '-m', 'pytest', '--numprocesses=12'], 3), (['python', '-m', 'pytest', '-n', '0'], 1),
    (['python', '-m', 'pytest'], 1), (['node', '--test'], 1), (['make', '-n', '8'], 1)])
def test_unit_need(command, need):
    assert testing_slots.unit_need(command, {}) == need


def test_unit_need_auto_counts_what_xdist_starts(monkeypatch):
    monkeypatch.setenv('PYTEST_XDIST_AUTO_NUM_WORKERS', '16')
    assert testing_slots.unit_need(['python', '-m', 'pytest', '-n', 'auto'], {}) == 4


def test_reserve_largest_scope_multiplies_by_workers_plus_one(monkeypatch):
    monkeypatch.setattr(testing_peak, 'PEAK_SCOPE', 'largest')
    assert testing_slots.unit_reserve([peak_line(peak=2 * GIB)], 'a', PYTEST_4) == 15 * GIB


def test_reserve_scales_a_degraded_tree_peak_back_to_the_asked_workers(monkeypatch):
    monkeypatch.setattr(testing_peak, 'PEAK_SCOPE', 'tree')
    line = peak_line(peak=2 * GIB, workers={'asked': 4, 'used': 2, 'why': 'memory'})
    assert testing_slots.unit_reserve([line], 'a', PYTEST_4) == int(4 * GIB * 1.5)


def test_reserve_skips_reused_failed_and_other_scope_records(monkeypatch):
    monkeypatch.setattr(testing_peak, 'PEAK_SCOPE', 'tree')
    big = 9 * GIB
    records = [peak_line(peak=GIB), peak_line(peak=big, passed=False), peak_line(peak=big, reused=['b']),
               peak_line(peak=big, peak_scope='largest'), peak_line(peak=0), peak_line(peak=None),
               peak_line('other', peak=big), {**peak_line(peak=big), 'kind': 'paused'}]
    assert testing_slots.unit_reserve(records, 'a', PYTEST) == int(1.5 * GIB)


def test_reserve_takes_the_max_of_the_last_ten(monkeypatch):
    monkeypatch.setattr(testing_peak, 'PEAK_SCOPE', 'tree')
    records = [peak_line(peak=9 * GIB)] + [peak_line(peak=GIB)] * 10
    assert testing_slots.unit_reserve(records, 'a', PYTEST) == int(1.5 * GIB)
    records[5] = peak_line(peak=3 * GIB)
    assert testing_slots.unit_reserve(records, 'a', PYTEST) == int(4.5 * GIB)


def test_reserve_floor_is_one_worker_per_asked_worker():
    assert testing_slots.unit_reserve([], 'a', PYTEST_4) == 4 * GIB
    assert testing_slots.unit_reserve([], 'a', PYTEST) == GIB


def test_run_need_full_is_all_slots_and_names_its_units():
    units = [('a', PYTEST_4), ('b', PYTEST)]
    assert testing_slots.run_need(units, [], {}, True, 'folder') == testing_slots.Need(None, 4 * GIB, 'folder',
                                                                                         ('a', 'b'))
    assert testing_slots.run_need(units, [], {}, False, 'folder') == testing_slots.Need(1, 4 * GIB, 'folder',
                                                                                          ('a', 'b'))
    assert testing_slots.run_need([], [], {}, False, 'folder') == testing_slots.Need(1, GIB, 'folder', ())


def test_a_packing_run_takes_the_slots_its_units_need_together_not_every_slot():
    small = [('a', PYTEST), ('b', PYTEST)]
    assert testing_slots.run_need(small, [], {}, False, 'f', pack=True).slots == 2  # two one-slot units: two slots
    assert testing_slots.run_need(small, [], {}, True, 'f', pack=True).slots is None  # the full tier: every slot
    assert testing_slots.run_need([('a', PYTEST_4)], [], {}, False, 'f', pack=True).slots == 1
    many = [('a', PYTEST), ('b', PYTEST), ('c', PYTEST)]
    assert testing_slots.run_need(many, [], {}, False, 'f', pack=True).slots == 3  # more than the slots: the turn caps it
    two = testing_slots.run_need(small, [], {}, False, 'f', pack=True)
    assert two.reserve_bytes == 2 * GIB  # two units go at once: their reserves add (one worker's share each)
    assert testing_slots.run_need(small, [], {}, False, 'f').reserve_bytes == GIB  # not packing: the largest

def test_a_packing_run_settles_for_its_largest_units_share_and_reserves_what_its_units_took():
    small, two = [('a', PYTEST_4), ('b', PYTEST_4)], {'SINTER_TEST_SLOTS': '2', 'SINTER_TEST_RESERVE_THREADS': '1'}
    if testing_slots.slot_count(two, testing_slots.machine_threads()) < 2:
        pytest.skip('a machine of one slot: nothing smaller to settle for')
    peaks = [peak_line(unit, peak=GIB) for unit in ('a', 'b') for _ in range(testing_slots.FLOORLESS_PEAKS)]
    alone = testing_slots.unit_reserve(peaks, 'a', PYTEST_4, floor=False)
    packed = testing_slots.run_need(small, peaks, two, False, 'f', pack=True)
    assert packed.reserve_bytes == 2 * alone and packed.settle == testing_slots.Settle(1, alone)
    assert testing_slots.run_need(small, peaks, two, True, 'f', pack=True).settle is None  # the full tier: every slot
    assert testing_slots.run_need(small, peaks, two, False, 'f').settle is None
    wide = [('a', PYTEST_4), ('c', ['python', '-m', 'pytest', '-n', '8'])]
    assert testing_slots.run_need(wide, peaks, two, False, 'f', pack=True).settle is None  # one unit needs both


def test_memory_short_uses_the_busy_gates_room(monkeypatch):
    reading = lambda: Memory(20.0, 9.0)  # noqa: E731 - room 9 / 1.5 - 2 = 4 GiB
    assert testing_slots.memory_short(3 * GIB, [3 * GIB], reading) == 'memory 4.0 GiB room < 6.0 GiB needed'
    assert testing_slots.memory_short(2 * GIB, [2 * GIB], reading) is None
    assert testing_slots.memory_short(GIB, [], lambda: None) == 'memory unknown: no overlap'
    assert testing_slots.memory_short(3 * GIB, [3 * GIB], reading, in_use=2 * GIB) is None  # running units' use now
    assert testing_slots.memory_short(3 * GIB, [3 * GIB], reading, in_use=GIB) == 'memory 5.0 GiB room < 6.0 GiB needed'
    monkeypatch.setattr(testing_budget, 'read_memory', reading)  # no reader passed: the busy gate's, at call time
    assert testing_slots.memory_short(3 * GIB, [3 * GIB]) == 'memory 4.0 GiB room < 6.0 GiB needed'
