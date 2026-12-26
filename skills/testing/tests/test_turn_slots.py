"""Test slots: a heavy run takes N slot locks; first-come order, nested runs, memory and shared units between holders.
Holders are made in process (another descriptor locks as another run does); free memory is pinned."""
import dataclasses
import errno
import json
import os
from pathlib import Path

import pytest
import testing
import testing_budget
import testing_peak
import testing_slots
import testing_turn
import testing_turn_wait
from testing_queue import CALL_LIMIT_SECONDS, WAITING, Queue, Ticket
from testing_slots import ALL, Need
from testing_turn import Turn
from test_run import project  # noqa: F401  (the fixture: testing.py in process)

GIB = testing_budget.GIB
SECOND = 10 ** 9
NOW = 1_800_000_000 * SECOND


def room(monkeypatch, gib):
    """Free memory pinned: the busy gate's room reads `gib`; None = unreadable."""
    found = None if gib is None else testing_budget.Memory(gib + testing_budget.FLOOR_GIB, None)
    monkeypatch.setattr(testing_budget, 'read_memory', lambda *args, **kwargs: found)


def slots_of(turn) -> list:
    return [slot for slot, _ in turn.descriptors]


@pytest.fixture
def two_slots(monkeypatch):
    """K = 2 on any machine; memory roomy unless a test pins it."""
    monkeypatch.setenv('SINTER_TEST_SLOTS', '2')
    monkeypatch.setattr(testing_slots, 'machine_threads', lambda *args: 16)
    room(monkeypatch, 1000)
    monkeypatch.setattr(testing_peak, 'holder_rss', lambda info: 0)  # a holder made here is this pytest process


def hold_raw(where: Path, slot: int, info: dict | None) -> int:
    """Another run holding one slot, its info as given (None: no info written)."""
    descriptor = testing_turn._open(where, slot)
    testing_turn._lock(descriptor)
    if info is not None:
        testing_turn.info_path(where, slot).write_text(json.dumps(info), encoding='utf-8')
    return descriptor


def let_go(descriptor: int) -> None:
    testing_turn._unlock(descriptor)
    os.close(descriptor)


def test_two_runs_hold_two_slots_at_once(tmp_path, two_slots):
    where, first, second, third = tmp_path / 'queue', Turn(), Turn(), Turn()
    assert first.try_take(where, 'p', need=Need(1)) is None and slots_of(first) == [0]
    assert second.try_take(where, 'p', need=Need(1)) is None and slots_of(second) == [1]
    assert second.overlap == {0}
    found = third.try_take(where, 'p', need=Need(1))
    assert found.startswith('2 of 2 slots held: this project, since '), found
    assert third.descriptors == []
    first.release(), second.release()


def test_a_two_slot_need_waits_for_both(tmp_path, two_slots):
    where, first, second = tmp_path / 'queue', Turn(), Turn()
    assert first.try_take(where, 'p', need=Need(1)) is None
    assert second.try_take(where, 'p', need=Need(2)) is not None and second.descriptors == []
    assert testing_turn._lock_free(where, 1)
    first.release()


def test_a_slot_lost_mid_take_releases_the_ones_taken(tmp_path, two_slots, monkeypatch):
    where, real, calls = tmp_path / 'queue', testing_turn._lock, []

    def lock(descriptor):  # another run holds slot 1: its lock in the pass and on the second probe
        calls.append(descriptor)
        if len(calls) in (2, 3):
            raise OSError(errno.EACCES, 'held')
        real(descriptor)

    monkeypatch.setattr(testing_turn, '_lock', lock)
    run = Turn()
    assert run.try_take(where, 'p', need=Need(2)) is not None and run.descriptors == []
    monkeypatch.setattr(testing_turn, '_lock', real)
    assert testing_turn._lock_free(where, 0) and testing_turn._lock_free(where, 1)


def test_full_takes_every_slot_present_and_a_targeted_run_never_a_foreign_one(tmp_path, two_slots):
    where = tmp_path / 'queue'
    where.mkdir()
    (where / 'turn-2.lock').write_text('')  # another config folder's larger slot count
    full = Turn()
    assert full.try_take(where, 'p') is None and slots_of(full) == [0, 1, 2]
    full.release()
    first, second, third = Turn(), Turn(), Turn()
    assert first.try_take(where, 'p', need=Need(1)) is None and second.try_take(where, 'p', need=Need(1)) is None
    assert third.try_take(where, 'p', need=Need(1)) is not None and third.descriptors == []
    assert testing_turn._lock_free(where, 2)
    first.release(), second.release()


def test_a_slot_that_cannot_be_opened_counts_as_absent(tmp_path, two_slots, monkeypatch):
    where = tmp_path / 'queue'
    held = hold_raw(where, 0, {'token': 'x', 'project': 'p', 'since': '10:00', 'slots': [0], 'reserve_bytes': 0})
    real = os.open

    def no_new_files(path, flags, *rest):  # a folder this run can read and not write
        if flags & os.O_CREAT and not Path(path).exists():
            raise PermissionError(errno.EACCES, 'read-only folder')
        return real(path, flags, *rest)

    monkeypatch.setattr(testing_turn.os, 'open', no_new_files)
    run = Turn()
    found = run.try_take(where, 'p', need=Need(1))  # an OSError here would run unqueued
    monkeypatch.setattr(testing_turn.os, 'open', real)
    assert found is not None and run.descriptors == []
    assert not (where / 'turn-1.lock').exists()
    let_go(held)


def test_a_need_short_of_openable_slots_never_runs_beside_another(tmp_path, two_slots, monkeypatch):
    where = tmp_path / 'queue'
    where.mkdir()
    (where / 'turn.lock').write_text('')
    (where / 'turn-2.lock').write_text('')  # another config folder's slot, held now
    held = hold_raw(where, 2, holder_info([2]))
    real = os.open

    def no_new_files(path, flags, *rest):  # turn-1.lock cannot be made here
        if flags & os.O_CREAT and not Path(path).exists():
            raise PermissionError(errno.EACCES, 'read-only folder')
        return real(path, flags, *rest)

    monkeypatch.setattr(testing_turn.os, 'open', no_new_files)
    run = Turn()
    found = run.try_take(where, 'p', need=Need(2))  # one slot of two openable: never beside slot 2's run
    monkeypatch.setattr(testing_turn.os, 'open', real)
    assert found is not None and run.descriptors == [], found
    let_go(held)
    monkeypatch.setattr(testing_turn.os, 'open', no_new_files)
    alone_after = run.try_take(where, 'p', need=Need(2))  # alone: the openable slots, never a stall
    monkeypatch.setattr(testing_turn.os, 'open', real)
    assert alone_after is None and slots_of(run) == [0]
    run.release()


def test_take_counts_the_slots_of_the_env_it_is_given(tmp_path, two_slots, monkeypatch):
    monkeypatch.setenv('SINTER_TEST_SLOTS', '1')  # the process; the env passed asks for two
    where, first, second = tmp_path / 'queue', Turn(), Turn()
    assert first.try_take(where, 'p', need=Need(1), slots=2) is None
    env = {'SINTER_TEST_QUEUE_DIR': str(where), 'SINTER_TEST_SLOTS': '2'}
    assert second.take(env, 'p', 0, [].append, need=Need(1)) is None and slots_of(second) == [1]
    first.release(), second.release()


def test_a_second_take_on_one_turn_is_refused(tmp_path, two_slots):
    where, run = tmp_path / 'queue', Turn()
    assert run.try_take(where, 'p', need=Need(1)) is None
    with pytest.raises(AssertionError):
        run.try_take(where, 'p', need=Need(1))
    assert slots_of(run) == [0] and testing_turn._lock_free(where, 1)
    run.release()
    assert testing_turn._lock_free(where, 0)


def test_an_old_format_holder_blocks_every_slot(tmp_path, two_slots):
    where = tmp_path / 'queue'
    held = hold_raw(where, 0, {'token': 'x', 'project': 'p', 'since': '10:00'})
    run = Turn()
    assert run.try_take(where, 'p', need=Need(1)) is not None and run.descriptors == []
    let_go(held)


def test_a_shared_unit_in_the_same_record_folder_waits(tmp_path, two_slots):
    where, first, second, other = tmp_path / 'queue', Turn(), Turn(), Turn()
    assert first.try_take(where, 'p', need=Need(1, 0, 'f', ('testing',))) is None
    found = second.try_take(where, 'p', need=Need(1, 0, 'f', ('testing', 'x')))
    assert found is not None and found.startswith('testing running in another run: '), found
    assert second.descriptors == []
    assert other.try_take(where, 'p', need=Need(1, 0, 'g', ('testing',))) is None
    first.release(), other.release()
    assert first.try_take(where, 'p', need=Need(1, 0, 'f', ('full',))) is None  # one command: it runs every target
    assert second.try_take(where, 'p', need=Need(1, 0, 'f', ('testing',))) is not None
    first.release()


def test_the_memory_gate_applies_only_on_overlap(tmp_path, two_slots, monkeypatch):
    room(monkeypatch, 1)
    where, first, second = tmp_path / 'queue', Turn(), Turn()
    assert first.try_take(where, 'p', need=Need(1, 8 * GIB)) is None and not first.memory_gated
    found = second.try_take(where, 'p', need=Need(1, 8 * GIB))
    assert found is not None and 'memory 1.0 GiB room < 16.0 GiB needed' in found, found
    assert second.memory_gated and second.descriptors == []
    first.release()


def test_memory_unreadable_overlaps_never_and_alone_runs(tmp_path, two_slots, monkeypatch):
    room(monkeypatch, None)
    where, first, second = tmp_path / 'queue', Turn(), Turn()
    assert first.try_take(where, 'p', need=Need(1)) is None
    found = second.try_take(where, 'p', need=Need(1))
    assert found is not None and 'memory unknown' in found and second.descriptors == []
    first.release()


def test_a_two_slot_holder_counts_once_in_the_memory_gate(tmp_path, monkeypatch):
    monkeypatch.setenv('SINTER_TEST_SLOTS', '3')
    monkeypatch.setattr(testing_slots, 'machine_threads', lambda *args: 32)
    room(monkeypatch, 9)
    where, first, second = tmp_path / 'queue', Turn(), Turn()
    assert first.try_take(where, 'p', need=Need(2, 4 * GIB)) is None and slots_of(first) == [0, 1]
    assert second.try_take(where, 'p', need=Need(1, 4 * GIB)) is None and slots_of(second) == [2]
    first.release(), second.release()


def test_every_held_slot_names_the_holder_token(tmp_path, two_slots):
    where, run = tmp_path / 'queue', Turn()
    assert run.try_take(where, 'p', need=Need(2, 3 * GIB, 'f', ('u',))) is None
    for slot in (0, 1):
        info = json.loads(testing_turn.info_path(where, slot).read_text(encoding='utf-8'))
        assert info['token'] == run.token and info['reserve_bytes'] == 3 * GIB and info['slots'] == [0, 1]
        assert info['record_folder'] == 'f' and info['units'] == ['u'] and info['project'] == 'p'
    run.release()


def test_a_child_of_a_slot_1_holder_is_nested(tmp_path, two_slots):
    where, first, parent = tmp_path / 'queue', Turn(), Turn()
    assert first.try_take(where, 'other', need=Need(1)) is None
    assert parent.try_take(where, 'p', need=Need(1)) is None and slots_of(parent) == [1]
    child, env = Turn(), {'SINTER_TEST_QUEUE_DIR': str(where), **parent.child_env()}
    assert child.take(env, 'p', 0, [].append, key='k') is None
    assert child.nested and child.descriptors == [] and not (where / WAITING).exists()
    assert testing_turn.nested(env)
    first.release(), parent.release()


def test_a_stale_token_on_a_free_slot_is_not_nested(tmp_path, two_slots):
    where, gone = tmp_path / 'queue', Turn()
    assert gone.try_take(where, 'p') is None
    env = {'SINTER_TEST_QUEUE_DIR': str(where), **gone.child_env()}
    gone.release()
    child = Turn()
    assert child.take(env, 'p', 0, [].append) is None and not child.nested
    child.release()


def test_release_frees_every_slot(tmp_path, two_slots):
    where, run = tmp_path / 'queue', Turn()
    assert run.try_take(where, 'p', need=Need(2)) is None and slots_of(run) == [0, 1]
    run.release()
    assert run.descriptors == [] and testing_turn._lock_free(where, 0) and testing_turn._lock_free(where, 1)


def test_held_counts_and_plan_notes_name_the_slots(tmp_path, two_slots):
    where = tmp_path / 'queue'
    env, first, second = {'SINTER_TEST_QUEUE_DIR': str(where), 'SINTER_TEST_SLOTS': '2'}, Turn(), Turn()
    assert testing_turn.held(env) == 0 and testing_turn.plan_notes(env) == []
    assert first.try_take(where, 'p', need=Need(1)) is None
    assert testing_turn.held(env) == 1 and testing_turn.plan_notes(env) == ['test slots: 1 of 2 held']
    assert second.try_take(where, 'p', need=Need(1)) is None
    assert testing_turn.held(env) == 2
    assert testing_turn.plan_notes(env) == ['test slots: 2 of 2 held: a heavy run would wait for one']
    first.release(), second.release()


def test_one_slot_text_is_unchanged(tmp_path):
    where, first, second = tmp_path / 'queue', Turn(), Turn()
    assert first.try_take(where, 'p') is None
    assert second.try_take(where, 'p').startswith('this project, since ')
    first.release()


def test_run_fields_name_the_slots_the_overlap_and_the_wait(tmp_path, two_slots):
    where, first, second = tmp_path / 'queue', Turn(), Turn()
    assert first.run_fields() == {}
    assert first.try_take(where, 'p', need=Need(1)) is None and second.try_take(where, 'p', need=Need(1)) is None
    assert second.run_fields() == {'slots': [1], 'overlap': [0], 'turn_wait_s': 0.0}
    assert first.others_held() == [1] and first.run_fields()['overlap'] == [1]
    first.release(), second.release()


def turn_wait(where, now, key='w', during=None):
    """`turn --wait` with K = 2 on the clock now[0] (ns); during() runs after each nap. (exit code, lines said)."""
    said = []

    def sleep(seconds):
        now[0] += round(seconds * SECOND)
        if during is not None:
            during()

    env = {'SINTER_TEST_QUEUE_DIR': str(where), 'SINTER_TEST_SLOTS': '2'}
    code = testing_turn_wait.wait_turn(env, key, 'p', said.append, clock=lambda: now[0] / SECOND, sleep=sleep,
                                       now_ns=lambda: now[0])
    return code, said


def reserve(where, now, need, key='w'):
    """The reservation a paused run of `need` left."""
    queue = Queue(where, lambda: now[0], lambda seconds: None)
    queue.leave(queue.join(key, 30.0, need), keep=True, now=now[0])


def holder_info(slots, **more):
    return {'token': 'x', 'project': 'q', 'since': '10:00', 'slots': slots, 'reserve_bytes': 0, **more}


def test_wait_limit_stretches_the_expected_run_when_it_may_overlap():
    margin = CALL_LIMIT_SECONDS - testing_turn.CALL_MARGIN_SECONDS
    assert testing_turn.wait_limit(margin / testing_slots.OVERLAP_FACTOR + 1, True) == 0
    assert testing_turn.wait_limit(margin / testing_slots.OVERLAP_FACTOR - 1, True) > 0
    assert testing_turn.wait_limit(margin / testing_slots.OVERLAP_FACTOR + 1, False) > 0


def test_a_run_that_takes_every_slot_is_not_stretched(tmp_path, two_slots):
    where = tmp_path / 'queue'  # the isolated fixture's queue folder
    held = [hold_raw(where, slot, holder_info([0, 1])) for slot in (0, 1)]
    notes = {}
    for name, need in (('all', ALL), ('two', Need(2)), ('one', Need(1))):
        said = []
        assert testing_turn.take_for(Turn(), tmp_path, 600.0, said.append, need=need) is not None
        notes[name] = said[-1]
    for descriptor in held:
        let_go(descriptor)
    assert 'about 10 min' in notes['all'] and 'about 10 min' in notes['two'], notes
    assert 'about 13 min' in notes['one'], notes  # beside another it may take OVERLAP_FACTOR longer


def test_turn_wait_exits_0_only_when_the_reserved_need_fits(tmp_path, two_slots):
    where, now = tmp_path / 'queue', [NOW]
    reserve(where, now, Need(2))
    held = hold_raw(where, 1, holder_info([1]))
    code, said = turn_wait(where, now)
    assert code == 75 and 'PAUSED' in said[-1], said
    let_go(held)
    assert turn_wait(where, now)[0] == 0


def test_turn_wait_on_a_fresh_ticket_needs_every_slot(tmp_path, two_slots):
    where, now = tmp_path / 'queue', [NOW]
    held = hold_raw(where, 1, holder_info([1]))
    code, said = turn_wait(where, now)
    let_go(held)
    assert code == 75 and 'PAUSED' in said[-1], said


def test_turn_wait_checks_the_memory_gate_on_overlap(tmp_path, two_slots, monkeypatch):
    room(monkeypatch, 1)
    where, now = tmp_path / 'queue', [NOW]
    reserve(where, now, Need(1, 8 * GIB))
    held = hold_raw(where, 0, holder_info([0]))
    code, said = turn_wait(where, now)
    let_go(held)
    assert code == 75 and 'memory' in said[-1], said


def test_turn_wait_waits_for_a_shared_unit(tmp_path, two_slots):
    where, now = tmp_path / 'queue', [NOW]
    reserve(where, now, Need(1, 0, 'f', ('a',)))
    held = hold_raw(where, 0, holder_info([0], record_folder='f', units=['a']))
    code, said = turn_wait(where, now)
    let_go(held)
    assert code == 75 and 'a running in another run' in said[-1], said


def test_turn_wait_takes_no_slot(tmp_path, two_slots):
    where, now = tmp_path / 'queue', [NOW]
    reserve(where, now, Need(1))
    assert turn_wait(where, now)[0] == 0
    assert testing_turn._lock_free(where, 0) and testing_turn._lock_free(where, 1)


def test_a_shared_unit_matches_the_record_folder_however_written(tmp_path, two_slots):
    where, first, second = tmp_path / 'queue', Turn(), Turn()
    (tmp_path / 'records').mkdir(exist_ok=True)
    written = str(tmp_path / 'x' / '..' / 'records')
    written = written.upper() if os.name == 'nt' else written  # Windows paths ignore case
    assert first.try_take(where, 'p', need=Need(1, 0, written, ('a',))) is None
    found = second.try_take(where, 'p', need=Need(1, 0, str(tmp_path / 'records'), ('a',)))
    assert found is not None and found.startswith('a running in another run: '), found
    first.release()


def heavy(project, monkeypatch):
    """Target a changed and heavy; no wait; the busy gate always says go (this machine's load never decides)."""
    monkeypatch.setattr(testing, '_is_heavy', lambda *_: True)
    monkeypatch.setattr(testing, '_busy_gate', lambda env, argv, **options: testing_budget.GO)
    monkeypatch.setattr(testing_turn, 'WAIT_SECONDS', 0)
    project.repo.write('a/x.py', 'changed\n')


def runs(project) -> list:
    return [line for line in project.lines() if line['kind'] == 'run']


def test_a_targeted_run_takes_one_slot_beside_another(project, tmp_path, two_slots, monkeypatch):
    heavy(project, monkeypatch)
    other = Turn()
    assert other.try_take(tmp_path / 'queue', 'q', need=Need(1, 0, str(tmp_path / 'elsewhere'), ('a',))) is None
    result = project.run('--target', 'a')
    other.release()
    assert result.code == 0, result.out
    [line] = runs(project)
    assert line['slots'] == [1] and line['overlap'] == [0] and isinstance(line['turn_wait_s'], float), line


def test_a_second_worktree_queues_for_a_shared_unit(project, tmp_path, two_slots, monkeypatch):
    heavy(project, monkeypatch)
    other = Turn()
    assert other.try_take(tmp_path / 'queue', 'q', need=Need(1, 0, str(project.folder), ('a',))) is None
    result = project.run('--target', 'a')
    other.release()
    assert result.code == 75, result.out
    [line] = project.lines()
    assert line['kind'] == 'paused' and line['reason'].startswith('test turn held (a running in another run'), line
    keys = [ticket.key for ticket in Queue(tmp_path / 'queue').listing()]
    assert keys == [testing_turn.worktree_key(project.repo.path)]  # the reservation kept


def test_a_full_run_starts_on_the_one_free_slot(project, tmp_path, two_slots, monkeypatch):
    heavy(project, monkeypatch)
    project.data['full']['side_by_side'] = True
    project.set_map()
    monkeypatch.setenv(testing_turn.HARD_CALL_LIMIT_ENV, '0')  # a caller cut at the call limit asks for the whole need
    held = hold_raw(tmp_path / 'queue', 1, holder_info([1]))
    result = project.run('--full')
    let_go(held)
    assert result.code == 0 and 'fewer test slots than asked' in result.out, result.out
    assert all(line['slots'] == [0] and line['settled'] for line in runs(project)) and runs(project), result.out


def test_a_dash_n_8_target_needs_two_slots_and_a_dash_n_4_one(project, two_slots, monkeypatch):
    heavy(project, monkeypatch)
    data = project.data
    for target, workers in zip(data['targets'], ('8', '4')):
        target['command'] = ['{python}', '-m', 'pytest', target['name'], '-n', workers]
    project.set_map(data)
    needs = []

    def take_for(turn, root, expected, note, key='', need=ALL, urgent=False, limit=None):
        needs.append(need)
        return 'a holder'  # nothing launches

    monkeypatch.setattr(testing_turn, 'take_for', take_for)
    assert project.run('--target', 'a').code == 75 and project.run('--target', 'b').code == 75
    assert [(need.slots, need.units[0]) for need in needs] == [(2, 'a'), (1, 'b')], needs
    assert all(len(need.units) == 2 and need.units[1].startswith('content ') for need in needs), needs


def test_a_memory_gated_wait_records_reason_memory(project, tmp_path, two_slots, monkeypatch):
    heavy(project, monkeypatch)
    room(monkeypatch, 1)
    held = hold_raw(tmp_path / 'queue', 0, holder_info([0], reserve_bytes=8 * GIB))
    result = project.run('--target', 'a')
    let_go(held)
    assert result.code == 75, result.out
    [line] = project.lines()
    assert line['kind'] == 'paused' and line['reason'] == 'memory', line


def test_a_targeted_plan_never_widens_to_full_after_the_take(project, monkeypatch):
    heavy(project, monkeypatch)
    real, calls = testing.plan_run, []

    def plan_run(*args, **kwargs):
        found = real(*args, **kwargs)
        calls.append(found)
        return dataclasses.replace(found, full=True) if len(calls) == 2 else found  # committed meanwhile

    monkeypatch.setattr(testing, 'plan_run', plan_run)
    assert project.run('--target', 'a').code == 0
    assert len(calls) == 2 and [line['target'] for line in runs(project)] == ['a']


def test_run_lines_name_the_peak_scope(project, monkeypatch):
    project.repo.write('a/x.py', 'changed\n')
    def peak(outcome):
        outcome.peak_rss_bytes = 123

    after_wait(monkeypatch, peak)
    assert project.run('--target', 'a').code == 0
    [line] = runs(project)
    assert line['peak_scope'] == testing_peak.PEAK_SCOPE, line


# -- a later run never pauses or throttles an earlier one; a pause before the first heavy unit keeps the place


def gate_spy(monkeypatch, pause_for=()):
    """The busy gate pauses for the units in `pause_for`, else goes; returns each call's ignore_cpu."""
    calls: list = []

    def gate(env, argv, **options):
        calls.append(options.get('ignore_cpu', False))
        return testing_budget.Gate(pause='stub busy') if any(unit in argv for unit in pause_for) else testing_budget.GO

    monkeypatch.setattr(testing, '_busy_gate', gate)
    return calls


def after_wait(monkeypatch, action):
    """`action(outcome)` runs as each started unit's wait returns, before the runner sees the outcome."""
    real = testing.start_command

    def start_command(*args, **kwargs):
        found = real(*args, **kwargs)
        if isinstance(found, testing.Outcome):
            return found
        wait = found.wait

        def waited():
            outcome = wait()
            action(outcome)
            return outcome

        found.wait = waited
        return found

    monkeypatch.setattr(testing, 'start_command', start_command)


def after_unit(monkeypatch, action, unit_index=0):
    """`action` runs inside unit `unit_index`'s run, after its tests (another run starting meanwhile). Counts only
    units whose wait returned: a CANNOT RUN at start has no wait and is never counted (no test here has one)."""
    seen = []

    def each(outcome):
        if len(seen) == unit_index:
            action()
        seen.append(outcome.name)

    after_wait(monkeypatch, each)


def both_changed(project, monkeypatch):
    heavy(project, monkeypatch)
    project.repo.write('b/y.py', 'changed\n')
    for target in project.data['targets']:  # the unit's name in its argv: the gate spy tells the units apart
        target['command'] = ['{python}', f'{target["name"]}/t.py', target['name']]
    project.set_map()


def test_a_later_run_does_not_throttle_an_earlier_one(project, tmp_path, two_slots, monkeypatch):
    both_changed(project, monkeypatch)
    calls, later = gate_spy(monkeypatch), Turn()
    after_unit(monkeypatch, lambda: later.try_take(tmp_path / 'queue', 'q', need=Need(1, 0, 'elsewhere', ('z',))))
    result = project.run('--target', 'a', 'b')
    later.release()
    assert result.code == 0, result.out
    assert calls == [False, True], calls
    assert [line['overlap'] for line in runs(project)] == [[1], [1]]


def test_the_earlier_runs_line_names_an_overlap_that_began_later(project, tmp_path, two_slots, monkeypatch):
    heavy(project, monkeypatch)
    later = Turn()
    after_unit(monkeypatch, lambda: later.try_take(tmp_path / 'queue', 'q', need=Need(1, 0, 'elsewhere', ('z',))))
    result = project.run('--target', 'a')
    later.release()
    assert result.code == 0, result.out
    [line] = runs(project)
    assert line['slots'] == [0] and line['overlap'] == [1], line


def test_alone_the_cpu_limb_applies(project, two_slots, monkeypatch):
    both_changed(project, monkeypatch)
    calls = gate_spy(monkeypatch)
    assert project.run('--target', 'a', 'b').code == 0
    assert calls == [False, False], calls
    assert [line['overlap'] for line in runs(project)] == [[], []]


def test_a_busy_pause_before_the_first_heavy_unit_keeps_the_place(project, tmp_path, two_slots, monkeypatch):
    both_changed(project, monkeypatch)
    monkeypatch.setattr(testing, '_is_heavy', lambda config, records, unit, full: unit == 'b')  # a light, b heavy
    gate_spy(monkeypatch, pause_for=('b',))
    first = project.run('--target', 'a', 'b')
    assert first.code == 75 and 'PAUSED: the machine is busy' in first.out, first.out
    assert testing_turn.reserved_note() in first.out, first.out
    queue = Queue(tmp_path / 'queue')
    own = testing_turn.worktree_key(project.repo.path)
    [kept] = queue.listing()
    assert kept.key == own and kept.slots == 1 and kept.units[:2] == ('a', 'b'), kept
    newcomer = queue.join('newcomer', 0.0)
    assert queue.order(newcomer)[1:] == (2, 2)
    joined = []
    real_join = Queue.join

    def join(self, key, expected_s, need=None, urgent=False, project=''):
        ticket = real_join(self, key, expected_s, need)
        joined.append((key, ticket.path.name))
        return ticket

    monkeypatch.setattr(Queue, 'join', join)
    gate_spy(monkeypatch)
    retry = project.run('--target', 'a', 'b')
    queue.leave(newcomer, keep=False, now=queue.now_ns())
    assert retry.code == 0, retry.out
    assert joined == [(own, kept.path.name)], joined


def test_an_already_running_pause_before_the_first_heavy_unit_keeps_the_place(project, tmp_path, monkeypatch):
    heavy(project, monkeypatch)
    locks = project.folder / 'locks'
    locks.mkdir(parents=True, exist_ok=True)
    (locks / 'a.lock').write_text(f'pid {os.getpid()}\ntimeout 600', encoding='utf-8')  # a live holder
    result = project.run('--target', 'a')
    assert result.code == 75 and 'PAUSED: a is already running' in result.out, result.out
    assert testing_turn.reserved_note() in result.out, result.out
    keys = [ticket.key for ticket in Queue(tmp_path / 'queue').listing()]
    assert keys == [testing_turn.worktree_key(project.repo.path)]


def test_a_busy_pause_after_a_heavy_unit_ran_leaves_no_place(project, tmp_path, two_slots, monkeypatch):
    both_changed(project, monkeypatch)
    gate_spy(monkeypatch, pause_for=('b',))
    result = project.run('--target', 'a', 'b')
    assert result.code == 75 and 'PAUSED: the machine is busy' in result.out, result.out
    assert 'queue place kept' not in result.out, result.out
    assert Queue(tmp_path / 'queue').listing() == []


# -- review fixes


def test_a_replan_never_runs_a_unit_the_slots_were_not_taken_for(project, monkeypatch):
    heavy(project, monkeypatch)
    project.repo.write('b/y.py', 'changed\n')
    real, calls = testing.plan_run, []

    def plan_run(config, root, records, args, now):
        calls.append(args)
        if len(calls) == 2:  # b selected meanwhile: the slot info names a only, another worktree may run b
            args.target = ['a', 'b']
        return real(config, root, records, args, now)

    monkeypatch.setattr(testing, 'plan_run', plan_run)
    assert project.run('--target', 'a').code == 0
    assert len(calls) == 2 and [line['target'] for line in runs(project)] == ['a']


def test_a_queued_wait_after_a_memory_gated_try_is_not_reason_memory(tmp_path, two_slots, monkeypatch):
    room(monkeypatch, 1)
    where = tmp_path / 'queue'
    held = hold_raw(where, 0, holder_info([0], reserve_bytes=8 * GIB))
    now = [NOW]
    run = Turn(now_ns=lambda: now[0])
    queue = Queue(where, lambda: now[0], lambda seconds: None)
    older = Ticket(created_ns=NOW - SECOND, token='0123456789abcdef', key='older', touched_ns=0, expected_s=0.0,
                   path=queue.tickets / f'{NOW - SECOND:020d}-0123456789abcdef.json')

    def sleep(seconds):  # after the memory-gated try, an older run's reservation stands again ahead
        now[0] += round(seconds * SECOND)
        if not older.path.exists():
            assert queue.restore(older, now[0])

    env = {'SINTER_TEST_QUEUE_DIR': str(where), 'SINTER_TEST_SLOTS': '2'}
    found = run.take(env, 'p', 10.0, lambda line: None, clock=lambda: (now[0] - NOW) / SECOND, sleep=sleep,
                     key='k', need=Need(1, 8 * GIB))
    let_go(held)
    run.release()
    assert found is not None and 'queued ahead' in found, found
    assert not run.memory_gated


def test_a_second_take_on_a_held_turn_joins_no_ticket(tmp_path, two_slots):
    where, run = tmp_path / 'queue', Turn()
    assert run.try_take(where, 'p', need=Need(1)) is None
    env = {'SINTER_TEST_QUEUE_DIR': str(where), 'SINTER_TEST_SLOTS': '2'}
    with pytest.raises(AssertionError):
        run.take(env, 'p', 0.0, lambda line: None, key='k', need=Need(1))
    assert Queue(where).listing() == []
    run.release()


def test_the_holder_free_first_is_named_across_midnight(tmp_path, two_slots):
    where = tmp_path / 'queue'
    where.mkdir()
    for slot, until, epoch in ((0, '23:58', 1_000_000.0), (1, '00:03', 1_000_300.0)):
        info = holder_info([slot], since='23:50', until=until, until_epoch_s=epoch)
        testing_turn.info_path(where, slot).write_text(json.dumps(info), encoding='utf-8')
    assert 'expected free ~23:58' in testing_turn._holder(where, 'p', [0, 1], 2)
    run = Turn()
    assert run.try_take(where / 'own', 'p', 60.0, need=Need(1)) is None
    assert isinstance(testing_turn._info(where / 'own', 0).get('until_epoch_s'), float)
    run.release()


def test_a_probe_seen_at_the_take_is_no_overlap(tmp_path, two_slots, monkeypatch):
    where, run = tmp_path / 'queue', Turn()
    probe = [hold_raw(where, 1, holder_info([1]))]  # an instant's lock on slot 1; its last holder's info stays
    real = Turn._keep

    def keep(self, *args):
        if probe:
            let_go(probe.pop())  # the probe lets go: nobody runs there
        real(self, *args)

    monkeypatch.setattr(Turn, '_keep', keep)
    assert run.try_take(where, 'p', need=Need(1)) is None
    assert run.overlap == set() and run.run_fields()['overlap'] == []
    run.release()


def test_a_probe_seen_while_running_is_no_overlap(tmp_path, two_slots, monkeypatch):
    where, run, other = tmp_path / 'queue', Turn(), Turn()
    assert run.try_take(where, 'p', need=Need(1)) is None
    real, probes = testing_turn._lock_free, []

    def lock_free(folder, slot=0):
        probes.append(slot)
        return False if len(probes) == 1 else real(folder, slot)  # slot 1 held for one probe's instant

    monkeypatch.setattr(testing_turn, '_lock_free', lock_free)
    assert run.others_held() == [] and run.overlap == set()
    assert other.try_take(where, 'p', need=Need(1)) is None
    assert run.others_held() == [1] and run.overlap == {1}  # a real holder is still seen
    run.release(), other.release()


# -- final review fixes


def test_a_run_that_came_and_went_inside_one_unit_is_overlap(project, tmp_path, two_slots, monkeypatch):
    heavy(project, monkeypatch)
    later = Turn()

    def came_and_went():  # starts after this unit's first probe, runs a unit, ends before its last probe
        assert later.try_take(tmp_path / 'queue', 'q', need=Need(1, 0, 'elsewhere', ('z',))) is None
        later.unit_started('z')
        later.release()

    after_unit(monkeypatch, came_and_went)
    result = project.run('--target', 'a')
    assert result.code == 0, result.out
    [line] = runs(project)
    assert line['slots'] == [0] and line['overlap'] == [1], line


def test_a_run_that_took_a_slot_and_ran_nothing_is_no_overlap(project, tmp_path, two_slots, monkeypatch):
    heavy(project, monkeypatch)
    later = Turn()

    def took_and_paused():  # took its slot, paused before its first unit (busy, unit lock, all reused), let go
        assert later.try_take(tmp_path / 'queue', 'q', need=Need(1, 0, 'elsewhere', ('z',))) is None
        later.release()

    after_unit(monkeypatch, took_and_paused)
    result = project.run('--target', 'a')
    assert result.code == 0, result.out
    [line] = runs(project)
    assert line['slots'] == [0] and line['overlap'] == [], line


def test_a_unit_that_ended_before_the_other_run_came_reads_alone(project, tmp_path, two_slots, monkeypatch):
    both_changed(project, monkeypatch)
    later = Turn()
    after_unit(monkeypatch, lambda: later.try_take(tmp_path / 'queue', 'q', need=Need(1, 0, 'elsewhere', ('z',))),
               unit_index=1)
    result = project.run('--target', 'a', 'b')
    later.release()
    assert result.code == 0, result.out
    assert {line['target']: line['overlap'] for line in runs(project)} == {'a': [], 'b': [1]}


def test_a_lock_refused_for_a_probes_instant_never_refuses_on_stale_info(tmp_path, two_slots, monkeypatch):
    where, run = tmp_path / 'queue', Turn()
    where.mkdir()
    record = str(tmp_path / 'records')
    stale = holder_info([1], record_folder=record, units=['a'])  # its run ended long ago
    testing_turn.info_path(where, 1).write_text(json.dumps(stale), encoding='utf-8')
    real, locks = testing_turn._lock, []

    def lock(descriptor):
        locks.append(descriptor)
        if len(locks) == 2:  # slot 1, first pass: a probe holds it for an instant
            raise OSError(errno.EACCES, 'held')
        real(descriptor)

    monkeypatch.setattr(testing_turn, '_lock', lock)
    assert run.try_take(where, 'p', need=Need(1, 0, record, ('a',))) is None
    assert slots_of(run) == [0]
    run.release()


def test_a_heavy_unit_that_cannot_start_leaves_the_place_for_a_later_pause(project, two_slots, monkeypatch):
    both_changed(project, monkeypatch)
    gate_spy(monkeypatch, pause_for=('b',))
    real = testing.start_command

    def start_command(unit, *args, **kwargs):
        if unit == 'a':
            return testing.Outcome(unit, 'CANNOT RUN', None, 0.0, testing.now_utc(), 'stub: cannot start')
        return real(unit, *args, **kwargs)

    monkeypatch.setattr(testing, 'start_command', start_command)
    result = project.run('--target', 'a', 'b')
    assert result.code == 75 and testing_turn.reserved_note() in result.out, result.out


def test_others_reserves_lists_one_reserve_per_other_holder(tmp_path, two_slots):
    where = tmp_path / 'queue'
    held = [hold_raw(where, 1, holder_info([1], reserve_bytes=5 * GIB))]
    turn = Turn()
    assert testing_turn.take_for(turn, tmp_path, 60.0, lambda text: None, need=Need(1)) is None
    try:
        assert turn.others_reserves() == [5 * GIB]
    finally:
        let_go(held[0])
        turn.release()
    assert Turn().others_reserves() == []  # no slots held: no holders to name
