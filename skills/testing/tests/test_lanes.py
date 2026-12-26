"""Lanes (testing_lanes): the scheduler that runs full-tier units side by side. Pure parts take fakes only."""
import json
import os
import re
import runpy
import signal
import subprocess
import sys
import threading
import types
import time
from datetime import datetime, timezone

import pytest

import testing
import testing_budget
import testing_give_back
import testing_lanes
import testing_launch
import testing_turn
import testing_peak
import testing_short
import testing_slots
from testing_lanes import Unit
from testing_queue import Queue
from test_run import line_of, project  # noqa: F401  (the fixture: testing.py in process)

GIB = 1024 ** 3
PYTEST_4 = ['python', '-m', 'pytest', '-n', '4']
GONE_SECONDS = 10  # a killed tree's last process is reaped within this


def unit(name, expected=None, lanes=1, alone=False, reserve=GIB):
    return Unit(name, lanes, expected, alone, reserve)


def names(units):
    return [each.name for each in units]


def fits(_unit):
    return True


@pytest.mark.parametrize('side_by_side, held, slot_count, lanes', [
    (False, 2, 2, 1), (True, 2, 2, 2), (True, 2, 1, 1), (True, 1, 2, 1), (True, 0, 2, 1), (True, 4, 3, 3)])
def test_lane_count(side_by_side, held, slot_count, lanes):
    assert testing_lanes.lane_count(side_by_side, held, slot_count) == lanes


def test_ordered_unknown_first_then_longest_alone_last():
    units = [unit('short', 5), unit('lone-short', 1, alone=True), unit('new'), unit('long', 50),
             unit('lone-long', 9, alone=True), unit('new2'), unit('mid', 20)]
    assert names(testing_lanes.ordered(units)) == ['new', 'new2', 'long', 'mid', 'short', 'lone-long', 'lone-short']


def test_ordered_is_stable_among_equals():
    units = [unit('b', 10), unit('a', 10), unit('c', 10)]
    assert names(testing_lanes.ordered(units)) == ['b', 'a', 'c']


def test_lanes_one_keeps_plan_order_one_at_a_time():
    waiting = [unit('z', 1), unit('a', 99, alone=True)]
    assert testing_lanes.next_start(waiting, [], 1, fits).name == 'z'
    assert testing_lanes.next_start(waiting, [unit('x')], 1, fits) is None


def test_skips_a_unit_that_does_not_fit_for_the_next_that_does():
    waiting = [unit('wide', 10, lanes=2), unit('narrow', 5)]
    assert testing_lanes.next_start(waiting, [unit('running')], 2, fits).name == 'narrow'
    big_memory = [unit('hungry', 10), unit('light', 5)]
    assert testing_lanes.next_start(big_memory, [unit('running')], 2, lambda each: each.name != 'hungry').name == 'light'


def test_nothing_starts_when_lanes_are_full():
    assert testing_lanes.next_start([unit('a')], [unit('b'), unit('c')], 2, fits) is None


def test_need_is_capped_at_the_lanes():
    wide = unit('wide', 10, lanes=4)
    assert testing_lanes.next_start([wide], [], 2, fits) is wide
    assert testing_lanes.next_start([unit('next')], [wide], 2, fits) is None


def test_alone_never_starts_beside_a_running_unit():
    assert testing_lanes.next_start([unit('lone', alone=True)], [unit('running')], 2, fits) is None


def test_nothing_starts_beside_a_running_alone_unit():
    assert testing_lanes.next_start([unit('other')], [unit('lone', alone=True)], 2, fits) is None


def test_idle_with_units_waiting_always_starts_one_without_asking_memory():
    asked = []

    def refuse(each):
        asked.append(each.name)
        return False

    assert testing_lanes.next_start([unit('lone', alone=True)], [], 2, refuse).name == 'lone'
    assert testing_lanes.next_start([unit('a', lanes=5)], [], 2, refuse).name == 'a'
    assert asked == []
    assert testing_lanes.next_start([], [], 2, refuse) is None


def test_memory_refusal_only_while_something_runs():
    assert testing_lanes.next_start([unit('a')], [unit('b')], 2, lambda _unit: False) is None


def test_packed_seconds_greedy_estimate():
    units = [unit('a', 10), unit('b', 6), unit('c', 4), unit('new')]
    assert testing_lanes.packed_seconds(units, 1) == 20
    assert testing_lanes.packed_seconds(units, 2) == 10
    assert testing_lanes.packed_seconds([unit('a', 10), unit('lone', 3, alone=True), unit('b', 2)], 2) == 13
    assert testing_lanes.packed_seconds([], 2) == 0


def test_a_workers_share_gives_way_to_five_recorded_peaks(monkeypatch):
    monkeypatch.setattr(testing_peak, 'PEAK_SCOPE', 'tree')
    line = {'kind': 'run', 'target': 'a', 'passed': True, 'peak_rss_bytes': GIB}
    assert testing_slots.unit_reserve([line] * 4, 'a', PYTEST_4) == 4 * GIB
    assert testing_slots.unit_reserve([line] * 5, 'a', PYTEST_4) == int(1.25 * GIB)


# -- start and wait apart: a worker thread waits, the main thread may kill


def alive(pid):
    """The process exists and has not exited."""
    if sys.platform == 'win32':
        import ctypes
        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000 | 0x00100000, False, pid)  # QUERY_LIMITED_INFORMATION | SYNCHRONIZE
        if not handle:
            return False
        try:
            return kernel.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT: still running
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def gone(pid):
    deadline = time.monotonic() + GONE_SECONDS
    while alive(pid):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


GRANDCHILD = ('import pathlib, subprocess, sys, time\n'
              "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'],\n"
              "                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))\n"
              'pathlib.Path(sys.argv[1]).write_text(str(child.pid))\n'
              'time.sleep(120)\n')


def test_kill_from_main_while_a_thread_waits_leaves_no_grandchild(tmp_path):
    (tmp_path / 'logs').mkdir()
    pid_file = tmp_path / 'grandchild.pid'
    running = testing_launch.start_command('t', [sys.executable, '-c', GRANDCHILD, str(pid_file)], tmp_path, tmp_path,
                                           300, False, threaded=True)
    assert isinstance(running, testing_launch.Running), running
    outcomes = []
    waiter = threading.Thread(target=lambda: outcomes.append(running.wait()), daemon=True)
    waiter.start()
    deadline = time.monotonic() + 60
    while not (pid_file.exists() and pid_file.read_text().strip().isdigit()):
        assert time.monotonic() < deadline, 'the grandchild never started'
        time.sleep(0.05)
    grandchild = int(pid_file.read_text())
    assert alive(grandchild)
    running.kill()
    running.kill()  # idempotent
    waiter.join(60)
    assert not waiter.is_alive()
    assert outcomes[0].word == 'FAIL', outcomes
    assert gone(grandchild)


@pytest.mark.parametrize('threaded', [True, False])
def test_a_threaded_posix_launch_lowers_after_start_never_in_preexec_fn(tmp_path, monkeypatch, threaded):
    (tmp_path / 'logs').mkdir()
    monkeypatch.setattr(testing_launch, 'WINDOWS', False)  # the POSIX path, on any machine
    monkeypatch.setattr(os, 'PRIO_PROCESS', 0, raising=False)
    monkeypatch.setattr(os, 'PRIO_PGRP', 1, raising=False)
    monkeypatch.setattr(os, 'getpriority', lambda which, who: 0, raising=False)
    lowered, given = [], {}
    monkeypatch.setattr(os, 'setpriority', lambda which, who, value: lowered.append((which, who, value)),
                        raising=False)

    class Proc:
        pid = 4242

    monkeypatch.setattr(testing_launch.testing_job, 'start',
                        lambda command, **kwargs: given.update(kwargs) or (Proc(), None))
    testing_launch.start_command('t', [sys.executable, '-c', 'pass'], tmp_path, tmp_path, 30, False, threaded=threaded)
    assert ('preexec_fn' in given) is not threaded, given
    assert lowered == ([(1, 4242, testing_launch.POSIX_NICE)] if threaded else []), lowered


def test_start_command_cannot_run_is_an_outcome(tmp_path):
    (tmp_path / 'logs').mkdir()
    found = testing_launch.start_command('t', ['no-such-program-xyz'], tmp_path, tmp_path, 30, False)
    assert isinstance(found, testing_launch.Outcome) and found.word == 'CANNOT RUN'


# -- the unit loop (run_units) through a whole run


def test_a_full_run_with_a_cannot_run_target_is_not_passed_and_exits_3(project):
    project.data['targets'][0]['command'] = ['no-such-program-xyz']
    project.set_map()
    project.repo.commit()
    result = project.run('--full')
    assert result.code == 3 and line_of('CANNOT RUN', 'a', result.out) and line_of('PASS', 'b', result.out), result.out
    full = [line for line in project.lines() if line['target'] == 'full']
    assert len(full) == 1 and full[0]['passed'] is False, project.lines()


def test_gate_kind_names_what_paused():
    limits = {'busy_at': {'cpu': 90, 'memory': 90}}
    assert testing_budget.gate({**limits, 'running': ['obs']}, None).kind == 'program'
    low = testing_budget.gate(limits, None, memory=lambda: testing_budget.Memory(0.01, None))
    assert low.pause and low.kind == 'memory'
    assert testing_budget.gate({'busy': True, 'reasons': ['something']}, None).kind == ''
    assert testing_budget.GO.kind == ''
    older = {'busy': True, 'reasons': ['memory at 95%', 'CPU at 99%']}  # an older sessions skill: reasons only
    assert testing_budget.gate(older, None, ignore_cpu=True).kind == 'memory'  # CPU ignored: memory alone stands
    assert testing_budget.gate(older, None).kind == ''


# -- lanes through a whole run: two slots held, targets as scripts that stamp a shared log

NL = chr(10)
LIMIT_SECONDS = 60  # a script's wait for another unit: far past any real start


def lane_script(name, wait_for=None, wait_gone=False, code=0, body=()):
    """A target: stamps 'start NAME', then waits (limit) for unit `wait_for`'s start stamp when LANES_WAIT is set,
    or for the file WAIT_GONE to go (a unit lock the runner lets go), runs body, stamps 'stop NAME', exits code."""
    lines = ['import os, pathlib, sys, time',
             "log = pathlib.Path(os.environ['STAMP_LOG'])",
             'def stamp(word):',
             "    while True:  # Windows appends are not atomic: two units' stamps at once lost one",
             "        try:",
             "            os.close(os.open(str(log) + '.lock', os.O_CREAT | os.O_EXCL))",
             "            break",
             "        except OSError:",
             "            time.sleep(0.005)",
             "    with open(log, 'a', encoding='utf-8') as out:",
             f"        out.write(word + ' ' + {name!r} + chr(10))",
             "    os.unlink(str(log) + '.lock')",
             'def wait(done):',
             f'    deadline = time.monotonic() + {LIMIT_SECONDS}',
             '    while not done():',
             '        if time.monotonic() > deadline:',
             "            stamp('gave-up')",
             '            sys.exit(1)',
             '        time.sleep(0.05)',
             "stamp('start')"]
    if wait_for:
        lines += ["if os.environ.get('LANES_WAIT'):",
                  f"    wait(lambda: ('start ' + {wait_for!r}) in log.read_text(encoding='utf-8').splitlines())"]
    if wait_gone:
        lines += ["wait(lambda: not os.path.exists(os.environ['WAIT_GONE']))"]
    lines += [*body, "stamp('stop')", f'sys.exit({code})']
    return NL.join(lines) + NL


@pytest.fixture
def lanes(project, monkeypatch, tmp_path):
    """A full run takes two slots; memory always fits (the machine's own room never decides a test)."""
    monkeypatch.setenv('SINTER_TEST_SLOTS', '2')
    monkeypatch.setattr(testing_slots, 'machine_threads', lambda *args: 16)
    monkeypatch.setattr(testing_slots, 'memory_short', lambda *args, **kwargs: None)
    monkeypatch.setenv('STAMP_LOG', str(tmp_path / 'stamps.txt'))
    monkeypatch.setenv('WAIT_GONE', str(project.folder / 'locks' / 'a.lock'))
    return project


def arrange(project, scripts, side_by_side=True, alone=(), timeouts=None):
    """Targets named by `scripts` (a, b, then c ...), each running its script; commits."""
    project.data['targets'] = [{'name': name, 'paths': [f'{name}/**'], 'command': ['{python}', f'{name}/t.py'],
                                **({'alone': True} if name in alone else {}),
                                **({'timeout_seconds': timeouts[name]} if timeouts and name in timeouts else {})}
                               for name in scripts]
    project.data['full'] = {'budget_minutes': 5, **({'side_by_side': True} if side_by_side else {})}
    for name, text in scripts.items():
        project.repo.write(f'{name}/t.py', text)
    project.set_map()
    project.repo.commit()


def stamps(project):
    log = project.tmp / 'stamps.txt'
    return log.read_text(encoding='utf-8').split(NL)[:-1] if log.exists() else []


def most_at_once(lines):
    now = most = 0
    for line in lines:
        word = line.split()[0]
        now += 1 if word == 'start' else -1 if word == 'stop' else 0
        most = max(most, now)
    return most


def runs(project):
    return {line['target']: (line['passed'], line['exit'], line['reason']) for line in project.lines()
            if line.get('kind') == 'run'}


def two_lanes_for(name, monkeypatch):
    """Unit `name` takes both lanes: nothing runs beside it, and the unit after it starts on an idle run."""
    real = testing_slots.unit_need
    mine = f'{name}/t.py'
    monkeypatch.setattr(testing_slots, 'unit_need', lambda command, env: 2 if any(
        str(part).replace(os.sep, '/').endswith(mine) for part in command) else real(command, env))


def test_without_side_by_side_two_slots_run_one_unit_at_a_time(lanes):
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b')}, side_by_side=False)
    result = lanes.run('--full')
    assert result.code == 0, result.out
    assert stamps(lanes) == ['start a', 'stop a', 'start b', 'stop b'], stamps(lanes)
    assert all(line.get('slots') == [0] for line in lanes.lines() if line.get('kind') == 'run'), lanes.lines()
    assert 'wall' not in result.out.split(NL)[-2], result.out
    lines = record_of(lanes)
    assert not any('beside' in line or 'lanes' in line for line in lines.values()), lines
    assert lines['full']['seconds'] == round(lines['a']['seconds'] + lines['b']['seconds'], 3), lines


def test_side_by_side_overlaps_with_whole_blocks_and_the_serial_records(lanes, monkeypatch):
    out_lines = [f"print('a-says-{n}')" for n in range(3)]
    scripts = {'a': lane_script('a', wait_for='b', code=1, body=out_lines), 'b': lane_script('b', wait_for='a')}
    arrange(lanes, scripts)
    monkeypatch.setenv('LANES_WAIT', '1')
    result = lanes.run('--full')
    assert result.code == 1 and line_of('FAIL', 'a', result.out) and line_of('PASS', 'b', result.out), result.out
    assert most_at_once(stamps(lanes)) == 2 and 'gave-up' not in ' '.join(stamps(lanes)), stamps(lanes)
    shown = result.out.split(NL)
    block = shown[shown.index(line_of('FAIL', 'a', result.out)) + 1:]
    block = block[:next(i for i, line in enumerate(block) if not line.startswith(' '))]
    assert [line for line in block if 'says' in line] == [f'  | a-says-{n}' for n in range(3)], result.out
    assert 'wall' in shown[-2], result.out
    side = runs(lanes)
    assert side['a'][:2] == (False, 1) and side['b'][:2] == (True, 0) and side['full'][0] is False, side
    monkeypatch.delenv('LANES_WAIT')
    lanes.use_record('serial')
    arrange(lanes, scripts, side_by_side=False)
    serial = lanes.run('--full')
    assert serial.code == result.code and runs(lanes) == side, (serial.out, runs(lanes), side)


def test_a_targeted_run_of_two_units_packs_them_into_lanes_like_the_full_tier(lanes, monkeypatch):
    given, real = [], testing_lanes.run_units
    monkeypatch.setattr(testing_lanes, 'run_units', lambda ctx, to_run: given.append(ctx.lanes) or real(ctx, to_run))
    monkeypatch.setenv('LANES_WAIT', '1')  # each waits for the other's start: only a side by side run passes
    arrange(lanes, {'a': lane_script('a', wait_for='b'), 'b': lane_script('b', wait_for='a')})
    lanes.data['targets'][0]['budget_seconds'] = lanes.data['targets'][1]['budget_seconds'] = 100  # heavy, not short
    lanes.set_map()
    lanes.repo.write('a/x.py', 'changed' + NL)
    lanes.repo.write('b/y.py', 'changed' + NL)
    result = lanes.run('--since', 'HEAD')
    assert result.code == 0 and sorted(stamps(lanes)[:2]) == ['start a', 'start b'], (result.out, stamps(lanes))
    assert all(line.get('slots') == [0, 1] for line in lanes.lines()), lanes.lines()  # one run, every slot
    assert given == [2], given


def test_a_targeted_run_of_two_units_goes_on_the_one_free_slot_one_at_a_time_and_says_so(lanes, monkeypatch):
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b')})
    lanes.data['targets'][0]['budget_seconds'] = lanes.data['targets'][1]['budget_seconds'] = 100  # heavy, not short
    lanes.set_map()
    lanes.repo.write('a/x.py', 'changed' + NL)
    lanes.repo.write('b/y.py', 'changed' + NL)
    other = testing_turn.Turn()
    where = testing_turn.folder(os.environ)
    assert other.try_take(where, 'q', need=testing_slots.Need(1, 0, 'elsewhere', ('z',))) is None
    result = lanes.run('--since', 'HEAD')
    other.release()
    assert result.code == 0 and most_at_once(stamps(lanes)) == 1, (result.out, stamps(lanes))
    assert 'fewer test slots than asked' in result.out, result.out
    assert all(line['slots'] == [1] and line['settled'] for line in lanes.lines()), lanes.lines()


def test_a_run_of_small_units_takes_one_small_lane_one_unit_at_a_time_on_its_workers(lanes, monkeypatch):
    capped, real_cap = [], testing_short.capped
    monkeypatch.setattr(testing_short, 'capped', lambda gate, command, *most: capped.append(most) or real_cap(gate, command, *most))
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b')})
    lanes.data['targets'][0]['budget_seconds'] = lanes.data['targets'][1]['budget_seconds'] = 60  # heavy and short
    lanes.set_map()
    lanes.repo.write('a/x.py', 'changed' + NL)
    lanes.repo.write('b/y.py', 'changed' + NL)
    result = lanes.run('--since', 'HEAD')
    assert result.code == 0 and most_at_once(stamps(lanes)) == 1 and len(capped) == 2, (result.out, stamps(lanes))
    assert all(line.get('lane') == 'short' and line.get('slots') == [testing_turn.SHORT_SLOTS[0]]
               for line in lanes.lines()), lanes.lines()


def test_a_run_on_two_slots_gives_one_back_at_its_next_units_end_once_another_run_waits(lanes, monkeypatch):
    """Faults: it keeps both to its end; it gives up a slot a unit still uses; it stops; its record hides it."""
    queue = Queue(testing_turn.folder(os.environ))
    waiting, free = [], []
    started, ended = testing_turn.Turn.unit_started, testing_turn.Turn.unit_ended

    def on_start(turn, unit):
        started(turn, unit)
        if unit == 'b' and not waiting:
            waiting.append(queue.join('another worktree', 60.0, testing_slots.Need(1, 0, 'other', ('x',))))
        free.append((unit, testing_turn._lock_free(queue.tickets.parent, 1)))

    monkeypatch.setattr(testing_turn.Turn, 'unit_started', on_start)
    monkeypatch.setenv('LANES_WAIT', '1')
    arrange(lanes, {'a': lane_script('a', wait_for='b'), 'b': lane_script('b', wait_for='a'), 'c': lane_script('c'),
                    'd': lane_script('d')})
    result = lanes.run('--full')
    queue.leave(waiting[0], keep=False, now=queue.now_ns())
    assert result.code == 0 and len(runs(lanes)) == 5, result.out
    assert free == [('a', False), ('b', False), ('c', True), ('d', True)], (free, stamps(lanes))
    assert most_at_once(stamps(lanes)[4:]) <= 1 and 'another run waits' in result.out, stamps(lanes)
    assert record_of(lanes)['full']['settled'], record_of(lanes)


def test_a_slot_no_unit_uses_goes_back_at_once_and_short_memory_then_waits(lanes, monkeypatch):
    """Faults: the idle slot is kept to the long unit's end; on one slot one short memory reading ends the run."""
    queue, hold = Queue(testing_turn.folder(os.environ)), lanes.tmp / 'b-goes-on'
    hold.write_text('', encoding='utf-8')
    monkeypatch.setenv('WAIT_GONE', str(hold))
    monkeypatch.setenv('SINTER_TEST_MEMORY_WAIT_SECONDS', '30')
    monkeypatch.setattr(testing_turn, 'MEMORY_POLL_SECONDS', 0.01)
    monkeypatch.setattr(testing_lanes, 'POLL_SECONDS', 0.0)
    waiting, given, short = [], [], [testing_budget.Gate(pause='memory: 0.5 GiB free', kind='memory')]
    keeps, back = testing_give_back.slots_to_keep, testing_turn.Turn.give_back

    def on_ask(turn):
        kept = keeps(turn)
        if 'stop a' in stamps(lanes) and not waiting:  # joins after a's end was looked at: only the idle look is left
            waiting.append(queue.join('another worktree', 60.0, testing_slots.Need(1, 0, 'other', ('x',))))
        return kept

    def on_give(turn, keep):
        back(turn, keep)
        given.append(stamps(lanes))
        hold.unlink()

    monkeypatch.setattr(testing_give_back, 'slots_to_keep', on_ask)
    monkeypatch.setattr(testing_turn.Turn, 'give_back', on_give)
    monkeypatch.setattr(testing, '_busy_gate', lambda env, argv, ignore_cpu=False, **_options:
                        short.pop() if given and short else testing_budget.GO)
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b', wait_gone=True), 'c': lane_script('c')}, alone=('c',))
    result = lanes.run('--full')
    queue.leave(waiting[0], keep=False, now=queue.now_ns())
    assert result.code == 0 and 'PAUSED' not in result.out and not short, result.out
    assert len(given) == 1 and 'stop b' not in given[0], given
    assert stamps(lanes)[-2:] == ['start c', 'stop c'], stamps(lanes)


def test_a_targeted_run_of_one_unit_stays_serial(lanes, monkeypatch):
    given, real = [], testing_lanes.run_units
    monkeypatch.setattr(testing_lanes, 'run_units', lambda ctx, to_run: given.append(ctx.lanes) or real(ctx, to_run))
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b')})
    lanes.data['targets'][0]['budget_seconds'] = 100
    lanes.set_map()
    lanes.repo.write('a/x.py', 'changed' + NL)
    assert lanes.run('--since', 'HEAD').code == 0 and given == [1], given


def test_a_cannot_run_target_in_lanes_is_not_passed_and_exits_3(lanes):
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b')})
    lanes.data['targets'][0]['command'] = ['no-such-program-xyz']
    lanes.set_map()
    lanes.repo.commit()
    result = lanes.run('--full')
    assert result.code == 3 and line_of('CANNOT RUN', 'a', result.out) and line_of('PASS', 'b', result.out), result.out
    assert len(re.findall(r'^CANNOT RUN +a ', result.out, re.M)) == 1, result.out  # said once, before the runs
    assert runs(lanes)['full'][0] is False, lanes.lines()


@pytest.mark.parametrize('second', [False, True])
def test_one_timeout_lets_every_other_unit_run_and_a_second_starts_nothing_more(lanes, second):
    slow = lane_script('b', body=['time.sleep(60)']) if second else lane_script('b', wait_gone=True)
    scripts = {'a': lane_script('a', body=['time.sleep(60)']), 'b': slow, 'c': lane_script('c')}
    arrange(lanes, scripts, timeouts={'a': 3, 'b': 3} if second else {'a': 3}, alone=('c',))
    result = lanes.run('--full')
    assert result.code == 1 and 'timed out' in line_of('FAIL', 'a', result.out), result.out
    assert runs(lanes)['a'] == (False, None, 'timeout'), lanes.lines()
    if second:
        assert 'timed out; not run: c' in result.out and 'start c' not in stamps(lanes), result.out
    else:
        assert runs(lanes)['b'][0] is True and runs(lanes)['c'][0] is True and 'STOPPED' not in result.out, result.out


def test_exit_75_beside_a_running_unit_lets_it_finish_and_pauses(lanes):
    scripts = {'a': lane_script('a', code=75), 'b': lane_script('b', wait_gone=True), 'c': lane_script('c')}
    arrange(lanes, scripts)
    result = lanes.run('--full')
    assert result.code == 75 and 'PAUSED: a exited 75' in result.out, result.out
    assert 'start c' not in stamps(lanes) and 'stop b' in stamps(lanes), stamps(lanes)
    assert set(runs(lanes)) == {'b'} and runs(lanes)['b'][0] is True, lanes.lines()
    paused = [line for line in lanes.lines() if line.get('kind') == 'paused']
    assert [line['unit'] for line in paused] == ['a'], paused


def test_a_named_program_while_units_run_stops_the_tier(lanes, monkeypatch):
    def gate(env, argv, ignore_cpu=False, **_options):
        return testing_budget.Gate(pause='obs runs', kind='program') if 'b/t.py' in argv else testing_budget.GO

    monkeypatch.setattr(testing, '_busy_gate', gate)
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b'), 'c': lane_script('c')})
    result = lanes.run('--full')
    assert result.code == 75 and 'PAUSED: the machine is busy (obs runs): b waits' in result.out, result.out
    assert stamps(lanes) == ['start a', 'stop a'] and set(runs(lanes)) == {'a'}, (stamps(lanes), lanes.lines())
    assert [line['unit'] for line in lanes.lines() if line.get('kind') == 'paused'] == ['b'], lanes.lines()


def test_a_unit_this_worktree_already_runs_stops_the_tier(lanes):
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b'), 'c': lane_script('c')})
    held = lanes.folder / 'locks' / 'b.lock'
    held.parent.mkdir(parents=True, exist_ok=True)
    tree = testing_turn.worktree_key(lanes.repo.path)
    held.write_text(NL.join([f'pid {os.getpid()}', 'timeout 600', f'tree {tree}']), encoding='utf-8')
    result = lanes.run('--full')
    assert result.code == 75 and f'PAUSED: b is already running (pid {os.getpid()})' in result.out, result.out
    assert stamps(lanes) == ['start a', 'stop a'] and set(runs(lanes)) == {'a'}, (stamps(lanes), lanes.lines())
    assert [line['unit'] for line in lanes.lines() if line.get('kind') == 'paused'] == ['b'], lanes.lines()


def test_memory_short_runs_one_at_a_time_never_paused(lanes, monkeypatch):
    monkeypatch.setattr(testing_slots, 'memory_short', lambda *args, **kwargs: 'memory 1 GiB room < 2 GiB needed')
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b')})
    result = lanes.run('--full')
    assert result.code == 0 and 'PAUSED' not in result.out, result.out
    assert stamps(lanes) == ['start a', 'stop a', 'start b', 'stop b'], stamps(lanes)


@pytest.mark.parametrize('answer', [testing_budget.Gate(pause='memory: 0.5 GiB free', kind='memory'),
                                    testing_budget.Gate(asked=4, workers=2, why='memory'),
                                    {'busy': True, 'reasons': ['memory at 95%', 'CPU at 99%']}])  # an older skill
def test_a_memory_answer_while_own_units_run_waits_and_asks_again(lanes, monkeypatch, answer):
    asked = []

    def gate(env, argv, ignore_cpu=False, **_options):
        asked.append((argv[-1], ignore_cpu))
        if isinstance(answer, dict):  # a busy reading: the real verdict on it
            return testing_budget.gate(answer if ignore_cpu else {}, argv, ignore_cpu=ignore_cpu)
        return answer if ignore_cpu else testing_budget.GO

    monkeypatch.setattr(testing, '_busy_gate', gate)
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b')})
    result = lanes.run('--full')
    assert result.code == 0 and 'PAUSED' not in result.out, result.out
    assert stamps(lanes) == ['start a', 'stop a', 'start b', 'stop b'], stamps(lanes)
    assert asked == [('a/t.py', False), ('b/t.py', True), ('b/t.py', False)], asked


@pytest.mark.parametrize('side_by_side, others', [(True, []), (False, []), (False, [7])])
def test_every_gate_asks_with_the_units_own_worker_share(lanes, monkeypatch, side_by_side, others):
    """Faults: a caller drops the share, or takes a unit beside another run for a lone one; it reads the peaks of a
    full command that was changed since."""
    monkeypatch.setattr(testing_turn.Turn, 'others_held', lambda turn: others)
    asked = []
    monkeypatch.setattr(testing_lanes, 'worker_share', lambda ctx, unit, argv, lone: (unit, lone))
    monkeypatch.setattr(testing, '_busy_gate', lambda env, argv, ignore_cpu=False, share=None:
                        asked.append(share) or testing_budget.GO)
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b')}, side_by_side=side_by_side)
    assert lanes.run('--full').code == 0
    assert asked == [('a', not others), ('b', not side_by_side and not others)]
    config = types.SimpleNamespace(hashes={'full': 'now'})
    lines = [{'target': 'full', 'config': 'before'}, {'target': 'full', 'config': 'now'}, {'target': 'a', 'config': 'x'}]
    assert testing_lanes.own_peaks(config, lines) == lines[1:]


def test_cpu_at_its_limit_from_own_units_still_overlaps(lanes, monkeypatch):
    loads = iter([{}])  # before the run: an idle machine; once its units run: CPU at the limit (their own load)
    monkeypatch.setattr(testing, '_busy_load', lambda env: next(loads, {'busy': True, 'reasons': ['CPU at 99%']}))
    arrange(lanes, {'a': lane_script('a', wait_for='b'), 'b': lane_script('b', wait_for='a')})
    monkeypatch.setenv('LANES_WAIT', '1')
    result = lanes.run('--full')
    assert result.code == 0 and most_at_once(stamps(lanes)) == 2, (result.out, stamps(lanes))


def test_an_alone_unit_runs_last_with_nothing_beside_it(lanes):
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b'), 'c': lane_script('c')}, alone=('a',))
    result = lanes.run('--full')
    assert result.code == 0, result.out
    order = stamps(lanes)
    assert order[-2:] == ['start a', 'stop a'] and most_at_once(order[:-2]) <= 2, order


def test_a_worker_exception_fails_the_unit_and_kills_its_tree(lanes, monkeypatch):
    pids = []
    real_wait = testing_launch.Running.wait

    def broken(self):
        if self.name != 'b':
            return real_wait(self)
        pids.append(self.proc.pid)
        raise RuntimeError('boom')

    monkeypatch.setattr(testing_launch.Running, 'wait', broken)
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b', body=['time.sleep(120)'])})
    result = lanes.run('--full')
    assert result.code == 1 and line_of('FAIL', 'b', result.out) and line_of('PASS', 'a', result.out), result.out
    assert pids and gone(pids[0]), pids
    assert runs(lanes)['b'][0] is False and 'boom' in runs(lanes)['b'][2], lanes.lines()


def interrupt_once_running(lanes, monkeypatch, sleepers, quick=''):
    """Targets: each of `sleepers` writes its pid and sleeps; `quick` (when named) runs first and ends. Ctrl+C lands
    once every sleeper has started. Returns the sleepers' pids, filled in then."""
    pid_dir = lanes.tmp / 'pids'
    pid_dir.mkdir()
    body = ["pathlib.Path(os.environ['PID_DIR'], os.environ['UNIT']).write_text(str(os.getpid()))",
            'time.sleep(120)']
    monkeypatch.setenv('PID_DIR', str(pid_dir))
    scripts = {**({quick: lane_script(quick)} if quick else {}),
               **{name: lane_script(name, body=[f"os.environ['UNIT'] = {name!r}", *body]) for name in sleepers}}
    arrange(lanes, scripts)
    found, real, calls = [], testing_lanes._next_result, []

    def interrupted(results, _meanwhile=None):
        calls.append(1)
        if quick and len(calls) == 1:  # the quick unit's end
            return real(results)
        deadline = time.monotonic() + LIMIT_SECONDS
        while len(list(pid_dir.iterdir())) < len(sleepers):
            assert time.monotonic() < deadline, 'the units never started'
            time.sleep(0.05)
        found.extend(int(path.read_text()) for path in pid_dir.iterdir())
        raise KeyboardInterrupt

    monkeypatch.setattr(testing_lanes, '_next_result', interrupted)
    return found


@pytest.mark.parametrize('extra', [(), ('--no-record',)])
def test_an_interrupt_while_two_units_run_leaves_no_child_and_no_lock(lanes, monkeypatch, extra):
    found = interrupt_once_running(lanes, monkeypatch, 'ab')
    with pytest.raises(KeyboardInterrupt):
        lanes.run('--full', *extra)
    assert len(found) == 2 and all(gone(pid) for pid in found), found
    locks = lanes.folder / 'locks'
    assert not (locks.exists() and list(locks.glob('*.lock'))), list(locks.glob('*.lock'))


def test_an_interrupt_ends_a_units_own_cpu_probe(lanes, monkeypatch):
    two_lanes_for('a', monkeypatch)  # b starts on an idle run, after a: it takes its own reading
    probes = []

    def start_probe(env):
        probes.append(subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'],
                                       **testing_launch.tree_popen_kwargs()))
        return probes[-1]

    monkeypatch.setattr(testing, '_start_cpu_probe', start_probe)
    monkeypatch.setattr(testing, '_read_cpu_probe', lambda probe: testing_launch.kill_tree(probe))  # read: ends it
    found = interrupt_once_running(lanes, monkeypatch, 'b', quick='a')
    with pytest.raises(KeyboardInterrupt):
        lanes.run('--full')
    ended = [gone(probe.pid) for probe in probes]
    for probe in probes:
        if probe.poll() is None:
            testing_launch.kill_tree(probe)
    assert len(probes) == 2 and all(ended), ended
    assert len(found) == 1 and gone(found[0]), found


def test_a_second_interrupt_cannot_cut_the_abort_short(lanes, monkeypatch):
    seen, real_kill = [], testing_launch.Running.kill

    def kill(self):
        seen.append(signal.getsignal(signal.SIGINT))
        real_kill(self)

    monkeypatch.setattr(testing_launch.Running, 'kill', kill)
    before = signal.getsignal(signal.SIGINT)
    found = interrupt_once_running(lanes, monkeypatch, 'ab')
    with pytest.raises(KeyboardInterrupt):
        lanes.run('--full')
    assert len(found) == 2 and all(gone(pid) for pid in found), found
    assert seen and all(handler is signal.SIG_IGN for handler in seen), seen
    assert signal.getsignal(signal.SIGINT) is before


def test_ctrl_c_on_a_lone_unit_ends_its_test_and_the_runner_says_so(lanes, tmp_path, monkeypatch, capsys):
    """The whole program, in process: a real Ctrl+C would reach pytest's own console."""
    pid_file = tmp_path / 'pid'
    arrange(lanes, {'a': lane_script('a', body=[f'pathlib.Path({str(pid_file)!r}).write_text(str(os.getpid()))',
                                                'time.sleep(120)'])}, side_by_side=False)

    def interrupted(_proc, _timeout):
        deadline = time.monotonic() + LIMIT_SECONDS
        while not (pid_file.exists() and pid_file.read_text()):
            assert time.monotonic() < deadline, 'the unit never started'
            time.sleep(0.05)
        raise KeyboardInterrupt

    monkeypatch.setattr(testing_launch, 'wait_with_peak', interrupted)
    monkeypatch.setattr(sys, 'argv', ['testing.py', 'run', '--full'])
    monkeypatch.chdir(lanes.repo.path)
    with pytest.raises(SystemExit) as ended:
        runpy.run_path(testing.__file__, run_name='__main__')
    assert ended.value.code == 130 and gone(int(pid_file.read_text()))
    assert 'Stopped (Ctrl+C)' in capsys.readouterr().err


def test_toggling_side_by_side_or_alone_keeps_reuse(lanes):
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b')}, side_by_side=False)
    assert lanes.run('--full').code == 0
    lanes.data['full']['side_by_side'] = True
    lanes.data['targets'][0]['alone'] = True
    lanes.set_map()
    again = lanes.run('--full')
    assert again.code == 0 and line_of('REUSED', 'full', again.out) and len(stamps(lanes)) == 4, again.out


@pytest.mark.parametrize('side_by_side, expected', [(False, 1600.0), (True, 1000.0)])
def test_slot_info_expects_the_lanes_packed_time(lanes, monkeypatch, side_by_side, expected):
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b')}, side_by_side=side_by_side)
    lanes.folder.mkdir(parents=True, exist_ok=True)
    history = [{'kind': 'run', 'target': name, 'passed': True, 'seconds': seconds, 'time': '2026-10-01T11:00:00Z'}
               for name, seconds in (('a', 1000), ('b', 600))]  # above the short lane's limit: it queues
    (lanes.folder / 'runs.jsonl').write_text(''.join(json.dumps(line) + NL for line in history), encoding='utf-8')
    said = []
    real = testing_turn.take_for

    def take_for(turn, root, seconds, note, key='', need=testing_slots.ALL, urgent=False, limit=None):
        said.append(seconds)
        return real(turn, root, seconds, note, key, need, urgent, limit)

    monkeypatch.setattr(testing_turn, 'take_for', take_for)
    assert lanes.run('--full').code == 0
    assert said == [expected], said


def test_the_first_cpu_reading_comes_before_the_first_start(lanes, monkeypatch):
    events = []
    real_start = testing.start_command
    monkeypatch.setattr(testing, '_start_cpu_probe', lambda env: events.append('probe start') or 'probe')
    monkeypatch.setattr(testing, '_read_cpu_probe', lambda probe: events.append('probe read') or 42.0)
    def start(name, *args, **kwargs):
        events.append(f'start {name}')
        return real_start(name, *args, **kwargs)

    monkeypatch.setattr(testing, 'start_command', start)
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b')})
    assert lanes.run('--full').code == 0
    assert events[:4] == ['probe start', 'probe read', 'start a', 'start b'], events
    assert events.count('probe start') == 1, events
    assert all(line['cpu_percent'] == 42.0 for line in lanes.lines() if line.get('target') in ('a', 'b')), lanes.lines()


def test_the_first_reading_reuses_the_gate_asked_before_the_first_unit(lanes, monkeypatch):
    monkeypatch.setattr(testing, '_busy_load', lambda env: {'busy': False, 'cpu': 37.0})
    started = []
    monkeypatch.setattr(testing, '_start_cpu_probe', lambda env: started.append('probe') or 'probe')
    monkeypatch.setattr(testing, '_read_cpu_probe', lambda probe: 99.0)
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b')})
    assert lanes.run('--full').code == 0
    assert not started, 'a second busy reading before the first unit'
    assert all(line['cpu_percent'] == 37.0 for line in record_of(lanes).values()), lanes.lines()


class DoneProbe:
    """A CPU probe that has already exited: dropping it kills nothing."""

    def poll(self):
        return 0


def test_a_unit_started_idle_drops_its_reading_once_another_starts_beside_it(lanes, monkeypatch):
    two_lanes_for('a', monkeypatch)  # b starts on an idle run, c at once beside it
    answers = iter([42.0, 99.0])  # the run's first reading; then b's own, were it read
    monkeypatch.setattr(testing, '_start_cpu_probe', lambda env: DoneProbe())
    monkeypatch.setattr(testing, '_read_cpu_probe', lambda probe: next(answers))
    arrange(lanes, {name: lane_script(name) for name in 'abc'})
    assert lanes.run('--full').code == 0
    lines = record_of(lanes)
    assert lines['b']['beside'] == ['c'] and lines['b']['cpu_percent'] == lines['c']['cpu_percent'] == 42.0, lines


@pytest.mark.parametrize('rss, counted', [(5, 5), (1024 * GIB, None)])  # None: capped at the unit's reserve
def test_memory_room_counts_what_running_units_use_now(lanes, monkeypatch, rss, counted):
    calls = []

    def memory_short(own, others, memory=None, in_use=0):
        calls.append((list(others), in_use))

    monkeypatch.setattr(testing_slots, 'memory_short', memory_short)
    monkeypatch.setattr(testing_peak, 'rss_now', lambda proc: rss)
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b')})
    assert lanes.run('--full').code == 0
    others, in_use = calls[0]
    assert in_use == (others[0] if counted is None else counted), calls


def test_memory_unreadable_says_once_that_units_run_one_at_a_time(lanes, monkeypatch):
    monkeypatch.setattr(testing_slots, 'memory_short', lambda *args, **kwargs: 'memory unknown: no overlap')
    arrange(lanes, {name: lane_script(name) for name in 'abc'})
    result = lanes.run('--full')
    assert result.code == 0 and most_at_once(stamps(lanes)) == 1, (result.out, stamps(lanes))
    said = [line for line in result.out.split(NL) if 'memory unknown' in line]
    assert len(said) == 1 and 'one at a time' in said[0], result.out


def test_one_slot_asked_with_an_old_second_slot_lock_stays_serial(lanes, monkeypatch):
    monkeypatch.setenv('SINTER_TEST_SLOTS', '1')
    where = testing_turn.folder(os.environ)
    where.mkdir(parents=True, exist_ok=True)
    testing_turn.lock_path(where, 1).write_text('')  # left by a run on more slots: a whole run takes it too
    arrange(lanes, {'a': lane_script('a'), 'b': lane_script('b')})
    result = lanes.run('--full')
    assert result.code == 0 and stamps(lanes) == ['start a', 'stop a', 'start b', 'stop b'], (result.out, stamps(lanes))
    assert all(line.get('slots') == [0, 1] for line in lanes.lines()), lanes.lines()


# -- what a lanes run records

def readings(monkeypatch, *values):
    """The CPU probe answers `values` in turn (the run's first reading, then each idle unit's own)."""
    answers = iter(values)
    monkeypatch.setattr(testing, '_start_cpu_probe', lambda env: 'probe')
    monkeypatch.setattr(testing, '_read_cpu_probe', lambda probe: next(answers))


def record_of(project):
    return {line['target']: line for line in project.lines() if line.get('kind') == 'run'}


def test_side_by_side_lines_name_beside_and_the_full_line_reads_the_wall(lanes, monkeypatch):
    scripts = {'a': lane_script('a'), 'b': lane_script('b', wait_for='c'), 'c': lane_script('c', wait_for='b')}
    arrange(lanes, scripts, alone=('a',))
    monkeypatch.setenv('LANES_WAIT', '1')
    monkeypatch.setattr(testing_peak, 'PEAK_SCOPE', 'largest')  # a child-wide peak: says nothing beside others
    readings(monkeypatch, 42.0, 99.0)  # before b and c start; then a's own, alone after them
    assert lanes.run('--full').code == 0
    lines = record_of(lanes)
    assert lines['b']['beside'] == ['c'] and lines['c']['beside'] == ['b'] and 'beside' not in lines['a'], lines
    assert lines['b']['peak_rss_bytes'] is None and 'peak_scope' not in lines['b'], lines['b']
    full, units = lines['full'], [lines[name]['seconds'] for name in 'abc']
    assert max(units) <= full['seconds'] < sum(units) and 'beside' not in full and full['lanes'] == 2, (full, units)
    assert full['cpu_percent'] == 42.0 and lines['a']['cpu_percent'] == 99.0, lines
    assert full['committed_tree'] is True and all('committed_tree' not in lines[name] for name in 'abc'), lines


def test_a_slow_beside_target_still_raises_over_budget(lanes, monkeypatch):
    scripts = {'a': lane_script('a', wait_for='b'), 'b': lane_script('b', wait_for='a', body=['time.sleep(1.5)'])}
    arrange(lanes, scripts)
    lanes.data['targets'][1]['budget_seconds'] = 1  # beside: judged against 1 s x the overlap factor
    lanes.set_map()
    lanes.repo.commit()
    monkeypatch.setenv('LANES_WAIT', '1')
    readings(monkeypatch, 0.0)
    assert lanes.run('--full').code == 0
    flags = json.loads((lanes.folder / 'status.json').read_text(encoding='utf-8'))['flags']
    assert flags['over_budget'] == ['b'] and record_of(lanes)['b']['beside'] == ['a'], (flags, lanes.lines())


def test_the_full_line_of_a_lanes_run_starts_at_its_earliest_unit():
    early, late = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc), datetime(2026, 12, 1, 12, 5, tzinfo=timezone.utc)
    tier = [testing.Outcome('a', 'PASS', 0, 5.0, late, cpu_percent=99.0), testing.Outcome('b', 'PASS', 0, 4.0, early)]
    beside = testing_lanes.Ran(side_units={'b': ['c']}, wall_seconds=6.5, first_cpu_percent=42.0)
    assert testing_lanes.tier_timing(beside, tier) == (6.5, early, 42.0)
    assert testing_lanes.tier_timing(testing_lanes.Ran(), tier) == testing_lanes.tier_timing(None, tier) \
        == (9.0, late, 99.0)
