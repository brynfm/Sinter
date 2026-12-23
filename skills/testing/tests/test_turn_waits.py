"""waits.jsonl: one line per wait for the test turn of 1 s or more, however it ends; a failed write changes nothing."""
import json
import os

import pytest
import testing
import testing_budget
import testing_peak
import testing_slots
import testing_turn
import testing_turn_wait
from test_run import project  # noqa: F401  the fixture
from test_turn import NOW, holding, stepped
from testing_queue import Queue
from testing_slots import ALL, Need, Settle
from testing_waits import record_wait


def lines(folder):
    path = folder / 'waits.jsonl'
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


def take_waiting(tmp_path, records, limit=12.0, release_after=None, interrupt_after=None):
    """Turn.take against a holder on a stepped clock. (result, lines said)."""
    where, now = tmp_path / 'queue', [NOW]
    first = holding(where)
    naps, clock, step = stepped(now)

    def sleep(seconds):
        step(seconds)
        if release_after is not None and len(naps) == release_after:
            first.release()
        if interrupt_after is not None and len(naps) == interrupt_after:
            raise KeyboardInterrupt

    turn, said = testing_turn.Turn(now_ns=lambda: now[0]), []
    turn.records = records
    try:
        found = turn.take({'SINTER_TEST_QUEUE_DIR': str(where)}, 'p', limit, said.append, clock=clock, sleep=sleep)
    finally:
        turn.release()
        first.release()
    return found, said


def test_a_wait_under_a_second_leaves_no_line(tmp_path):
    turn = testing_turn.Turn()
    turn.records = tmp_path / 'records'
    assert turn.take({'SINTER_TEST_QUEUE_DIR': str(tmp_path / 'queue')}, 'p', 12.0, print) is None
    turn.release()
    assert lines(tmp_path / 'records') == []


def test_a_wait_that_got_the_turn_leaves_one_line(tmp_path, monkeypatch):
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 'session-1')
    found, _ = take_waiting(tmp_path, tmp_path / 'records', release_after=2)
    assert found is None
    [line] = lines(tmp_path / 'records')
    assert line['got'] is True and line['seconds'] == 10 and line['who']['session'] == 'session-1'
    assert line['time'] == '2027-01-15T08:00:00Z'  # NOW, the wait's start


def test_the_line_says_what_the_run_waited_for_and_wanted_to_run(tmp_path, monkeypatch):
    monkeypatch.setenv('SINTER_TEST_SLOTS', '2')
    monkeypatch.setattr(testing_slots, 'machine_threads', lambda *args: 16)
    monkeypatch.setattr(testing_peak, 'holder_rss', lambda info: 0)
    where, now, folder = tmp_path / 'queue', [NOW], tmp_path / 'records'
    monkeypatch.setattr(testing_budget, 'read_memory', lambda *args, **kwargs: testing_budget.Memory(1000.0, None))
    beside, first = testing_turn.Turn(), testing_turn.Turn()
    assert beside.try_take(where, 'p', need=Need(1, 0, 'g', ('z',))) is None
    assert first.try_take(where, 'p', need=Need(1, 0, 'f', ('a',))) is None
    ahead = Queue(where, lambda: now[0]).join('older', 1.0, Need(1, 0, 'h', ('y',)))
    naps, clock, step = stepped(now)

    def sleep(seconds):
        step(seconds)
        if len(naps) == 1:
            Queue(where, lambda: now[0]).leave(ahead, keep=False, now=now[0])  # then: both slots held
        elif len(naps) == 3:
            beside.release()  # then: its own unit runs in `first`
        elif len(naps) == 4:
            first.release()
            assert beside.try_take(where, 'p', need=Need(1, 0, 'g', ('z',))) is None
            low = testing_budget.Memory(testing_budget.FLOOR_GIB, None)
            monkeypatch.setattr(testing_budget, 'read_memory', lambda *args, **kwargs: low)
        elif len(naps) == 5:
            beside.release()

    turn = testing_turn.Turn(now_ns=lambda: now[0])
    turn.records = folder
    found = turn.take({'SINTER_TEST_QUEUE_DIR': str(where), 'SINTER_TEST_SLOTS': '2'}, 'p', 60.0, lambda _said: None,
                      clock=clock, sleep=sleep, key='own', need=Need(1, testing_budget.GIB, 'f', ('a', 'b')))
    turn.release()
    assert found is None
    [line] = lines(folder)
    assert line['why'] == {'order': 5.0, 'slots': 10.0, 'unit': 5.0, 'memory': 5.0} and line['seconds'] == 25
    assert line['units'] == ['a', 'b'] and line['slots'] == 1


def test_a_paused_wait_leaves_one_line(tmp_path):
    found, _ = take_waiting(tmp_path, tmp_path / 'records')
    assert found is not None
    [line] = lines(tmp_path / 'records')
    assert line['got'] is False and line['seconds'] == 12


def test_an_interrupted_wait_leaves_one_line(tmp_path):
    with pytest.raises(KeyboardInterrupt):
        take_waiting(tmp_path, tmp_path / 'records', interrupt_after=1)
    [line] = lines(tmp_path / 'records')
    assert line['got'] is False and line['seconds'] == 5


def test_an_unwritable_folder_changes_no_result_or_output(tmp_path):
    blocker = tmp_path / 'a-file'
    blocker.write_text('', encoding='utf-8')
    written = take_waiting(tmp_path / 'one', tmp_path / 'records')
    refused = take_waiting(tmp_path / 'two', blocker / 'records')
    assert refused[0] is not None and (refused[0] is None) == (written[0] is None)
    assert [said.split(' (until ')[0] for said in refused[1]] == [said.split(' (until ')[0] for said in written[1]]


def turn_wait(tmp_path, records, release=True):
    where, now = tmp_path / 'queue', [NOW]
    first = holding(where)
    naps, clock, step = stepped(now)

    def sleep(seconds):
        step(seconds)
        if release and len(naps) == 2:
            first.release()

    said = []
    try:
        code = testing_turn_wait.wait_turn({'SINTER_TEST_QUEUE_DIR': str(where)}, 'w', 'p', said.append, clock=clock,
                                      sleep=sleep, now_ns=lambda: now[0], records=records)
    finally:
        first.release()
    return code, said


def test_turn_wait_leaves_one_line_however_it_ends(tmp_path):
    assert turn_wait(tmp_path / 'got', tmp_path / 'records')[0] == 0
    assert turn_wait(tmp_path / 'paused', tmp_path / 'records', release=False)[0] == 75
    got, paused = lines(tmp_path / 'records')
    assert (got['got'], got['seconds']) == (True, 10) and paused['got'] is False and paused['seconds'] > 60
    assert got['why'] == {'slots': 10.0} and got['lane'] == '' and got['slots'] is got['least'] is None


def test_turn_wait_into_an_unwritable_folder_keeps_its_exit_and_line(tmp_path):
    blocker = tmp_path / 'a-file'
    blocker.write_text('', encoding='utf-8')
    assert turn_wait(tmp_path / 'one', blocker / 'records') == turn_wait(tmp_path / 'two', tmp_path / 'records')


def test_a_torn_last_line_stays_apart_from_the_next(tmp_path):
    (tmp_path / 'waits.jsonl').write_text('{"time": "2026', encoding='utf-8')
    assert record_wait(tmp_path, NOW, 5, True, {}, Need(2, 0, 'f', ('a',), Settle(1, 0)))
    torn, line = (tmp_path / 'waits.jsonl').read_text(encoding='utf-8').splitlines()
    assert torn == '{"time": "2026' and json.loads(line)['seconds'] == 5
    assert (json.loads(line)['slots'], json.loads(line)['least']) == (2, 1)


# -- the commands hand their record folder over

class Stop(Exception):
    pass


@pytest.mark.parametrize('words, recorded', [(['run', '--full'], True), (['run', '--full', '--no-record'], False)])
def test_a_run_names_its_record_folder_before_it_can_wait(project, monkeypatch, words, recorded):
    def stop(*_args):
        raise Stop
    monkeypatch.chdir(project.repo.path)
    monkeypatch.setattr(testing, 'plan_run', stop)
    turn = testing_turn.Turn()
    with pytest.raises(Stop):
        testing._run_turn(testing.build_parser().parse_args(words), turn)
    assert turn.records == (testing.record_dir(project.repo.path, os.environ) if recorded else None)


def test_turn_wait_names_its_record_folder(project, monkeypatch):
    given = {}
    monkeypatch.chdir(project.repo.path)
    monkeypatch.setattr(testing_turn_wait, 'wait_turn', lambda *_args, **named: given.update(named) or 0)
    assert testing_turn_wait.command(None) == 0
    assert given == {'records': testing.record_dir(project.repo.path, os.environ)}
