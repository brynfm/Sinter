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


def test_reserve_skips_reused_and_other_scope_records(monkeypatch):
    monkeypatch.setattr(testing_peak, 'PEAK_SCOPE', 'tree')
    big = 9 * GIB
    records = [peak_line(peak=GIB), peak_line(peak=big, reused=['b']),
               peak_line(peak=big, peak_scope='largest'), peak_line(peak=0), peak_line(peak=None),
               peak_line('other', peak=big), {**peak_line(peak=big), 'kind': 'paused'}]
    assert testing_slots.unit_reserve(records, 'a', PYTEST) == int(1.5 * GIB)


@pytest.mark.parametrize('peaks, reserve', [
    ([9, *[2] * 10], 2.5),              # older than the last ten: gone
    ([2, 2, 2, 2, 6, 2], 2.5),          # one outlier does not decide,
    ([2, 2, 2, 2, 2, 6], 9),            # but until a run after it was normal: it may be the unit's new size
    ([2, 2, 2, 6, 6, 2], 9),            # a second brings it back
    ([2, 2, 2, 2.8, 3, 2], 4),          # peaks that vary: the largest and its distance from the middle one
    ([0.1] * 5, 0.25)])
def test_what_a_unit_sets_aside_from_its_peaks(monkeypatch, peaks, reserve):
    """Faults: one odd run holds memory for ten runs; a unit that varies, or that has grown, is cut to its old size."""
    monkeypatch.setattr(testing_peak, 'PEAK_SCOPE', 'tree')
    records = [peak_line(peak=int(peak * GIB)) for peak in peaks]
    assert testing_slots.unit_reserve(records, 'a', PYTEST) == pytest.approx(reserve * GIB, rel=1e-6)


def test_a_high_peak_seen_again_in_a_narrowed_or_failed_run_is_no_odd_one(monkeypatch):
    """Faults: a unit whose part runs or failed runs reach the peak again sets aside its small size; a small part run,
    or one scaled up from fewer workers, moves the figure; an odd whole run hides them; they stand in for whole runs."""
    monkeypatch.setattr(testing_peak, 'PEAK_SCOPE', 'tree')
    whole = [peak_line(peak=GIB)] * 4 + [peak_line(peak=3 * GIB)] + [peak_line(peak=GIB)] * 2
    part = {**peak_line(peak=3 * GIB), 'files': ['x']}
    failed, fewer = peak_line(peak=3 * GIB, passed=False), {'asked': 4, 'used': 0}
    assert testing_slots.unit_reserve(whole, 'a', PYTEST) == int(1.25 * GIB)
    for again in (part, failed, {**part, 'workers': fewer}):
        assert testing_slots.unit_reserve([*whole, again], 'a', PYTEST) == int(4.5 * GIB)
        assert testing_slots.unit_reserve([again, *whole], 'a', PYTEST) == int(1.25 * GIB)  # before the oldest: gone
    assert testing_slots.unit_reserve([*whole, {**part, 'peak_rss_bytes': GIB}], 'a', PYTEST) == int(1.25 * GIB)
    odd = [peak_line(peak=5 * GIB if at == 2 else GIB) for at in range(6)]
    assert testing_slots.unit_reserve([*odd, *[failed] * 6], 'a', PYTEST) > 3 * GIB
    assert testing_slots.unit_share([peak_line(peak=GIB // 4), *[failed] * 6], 'a', PYTEST, True) == testing_budget.Share()


def test_one_process_of_a_command_that_hides_how_many_it_starts_stands_for_nothing(monkeypatch):
    monkeypatch.setattr(testing_peak, 'PEAK_SCOPE', 'largest')
    lines = [peak_line(peak=GIB // 5)] * 6
    assert testing_slots.unit_reserve(lines, 'a', ['cargo', 'test']) == GIB
    assert testing_slots.unit_share(lines, 'a', ['cargo', 'test'], True) == testing_budget.Share()
    assert testing_slots.unit_reserve(lines, 'a', PYTEST_4) == pytest.approx(1.25 * GIB, rel=1e-6)  # 4 workers + 1


def test_the_gates_worker_share_comes_from_recorded_use_and_is_never_above_the_standard_one(monkeypatch):
    """Faults: a unit runs on fewer workers though its own use fits; a big unit waits that started before; a unit of
    one worker starts on the smaller floor where its outlier does not fit."""
    monkeypatch.setattr(testing_peak, 'PEAK_SCOPE', 'tree')

    def fits(peaks, command, free, lone=True):
        share = testing_slots.unit_share([peak_line(peak=int(peak * GIB)) for peak in peaks], 'a', command, lone)
        return testing_budget.fit_workers(testing_budget.Memory(free, None), share)

    assert (fits([1.6] * 4, PYTEST_4, 4.1), fits([1.6] * 5, PYTEST_4, 4.1)) == (2, 4)
    assert fits([40] * 5, PYTEST_4, 6.1) == 4 and fits([8] * 5, PYTEST, 2.1) == 1
    assert (fits([0.4] * 5, PYTEST, 1.5), fits([*[0.4] * 4, 0.9, 0.4], PYTEST, 1.5)) == (1, 0)
    assert fits([0.4] * 5, PYTEST, 1.5, lone=False) == 0  # what runs beside it may still take the rest
    assert fits([1] * 5, PYTEST_4, 1.9) == 0  # cut to one worker: more than its part


def test_reserve_floor_is_one_worker_per_asked_worker():
    assert testing_slots.unit_reserve([], 'a', PYTEST_4) == 4 * GIB
    assert testing_slots.unit_reserve([], 'a', PYTEST) == GIB


def test_run_need_full_is_all_slots_and_names_its_units(monkeypatch):
    monkeypatch.setattr(testing_slots, 'machine_threads', lambda *args: 4)  # one slot: nothing smaller to settle for
    units = [('a', PYTEST_4), ('b', PYTEST)]
    assert testing_slots.run_need(units, [], {}, True, 'folder', pack=True) == testing_slots.Need(None, 4 * GIB, 'folder',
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
    peaks = [peak_line(unit, peak=GIB) for unit in ('a', 'b') for _ in range(testing_slots.KNOWN_PEAKS)]
    alone = testing_slots.unit_reserve(peaks, 'a', PYTEST_4)
    packed = testing_slots.run_need(small, peaks, two, False, 'f', pack=True)
    assert packed.reserve_bytes == 2 * alone and packed.settle == testing_slots.Settle(1, alone)
    assert testing_slots.run_need(small, peaks, two, False, 'f').settle is None
    wide = [('a', PYTEST_4), ('c', ['python', '-m', 'pytest', '-n', '8'])]
    for full in (False, True):  # one unit needs both
        assert testing_slots.run_need(wide, peaks, two, full, 'f', pack=True).settle is None
    full = testing_slots.run_need(small, peaks, two, True, 'f', pack=True)
    assert full.slots is None and full.settle.slots == 1, full  # asks for every slot, settles for one
    assert testing_slots.run_need(small, peaks, two, True, 'f').slots == 1  # one unit at a time: more stand empty


def test_a_one_command_full_tier_takes_one_slot_once_its_own_runs_have_shown_its_memory(monkeypatch):
    two, command = {'SINTER_TEST_SLOTS': '2', 'SINTER_TEST_RESERVE_THREADS': '1'}, [('full', ['tests/run_all.sh'])]
    if testing_slots.slot_count(two, testing_slots.machine_threads()) < 2:
        pytest.skip('a machine of one slot: nothing smaller to settle for')
    monkeypatch.setattr(testing_slots.testing_peak, 'PEAK_SCOPE', 'tree')
    lines = [peak_line('full', peak=4 * GIB) for _ in range(testing_slots.KNOWN_FULL_RUNS)]
    for few in ([], lines[1:], [*lines[1:], {**lines[0], 'reason': 'all skipped'}]):
        assert testing_slots.run_need(command, few, two, True, 'f').slots is None
    known = testing_slots.run_need(command, lines, two, True, 'f')
    assert (known.slots, known.reserve_bytes, known.settle) == (1, 6 * GIB, None), known
    monkeypatch.setattr(testing_slots.testing_peak, 'PEAK_SCOPE', 'largest')  # one process says nothing of its number
    largest = [{**line, 'peak_scope': 'largest'} for line in lines]
    assert testing_slots.run_need(command, largest, two, True, 'f').slots is None


def test_memory_short_uses_the_busy_gates_room(monkeypatch):
    reading = lambda: Memory(20.0, 9.0)  # noqa: E731 - room 9 / 1.5 - 2 = 4 GiB
    assert testing_slots.memory_short(3 * GIB, [3 * GIB], reading) == 'memory 4.0 GiB room < 6.0 GiB needed'
    assert testing_slots.memory_short(2 * GIB, [2 * GIB], reading) is None
    assert testing_slots.memory_short(GIB, [], lambda: None) == 'memory unknown: no overlap'
    assert testing_slots.memory_short(3 * GIB, [3 * GIB], reading, in_use=2 * GIB) is None  # running units' use now
    assert testing_slots.memory_short(3 * GIB, [3 * GIB], reading, in_use=GIB) == 'memory 5.0 GiB room < 6.0 GiB needed'
    monkeypatch.setattr(testing_budget, 'read_memory', reading)  # no reader passed: the busy gate's, at call time
    assert testing_slots.memory_short(3 * GIB, [3 * GIB]) == 'memory 4.0 GiB room < 6.0 GiB needed'
