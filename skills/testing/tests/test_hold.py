"""hold: a heavy command runs while it holds the machine's test turn; a second hold waits, then exits 75; the exit code
passes through; killing hold ends its command on Windows. Real processes, the queue and slot folders in tmp_path."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / 'skill' / 'testing.py'


def hold(tmp_path, *args, wait=None, flags=()):
    env = {**os.environ, 'SINTER_TEST_QUEUE_DIR': str(tmp_path / 'queue'), 'SINTER_TEST_SLOTS': '1',
           'CLAUDE_CONFIG_DIR': str(tmp_path / 'claude'), 'SINTER_TESTS_DIR': str(tmp_path / 'records')}
    env.pop('SINTER_TEST_TURN', None)
    words = [sys.executable, str(SCRIPT), 'hold', *flags, *(['--wait-seconds', str(wait)] if wait is not None else []),
             '--', *args]
    return subprocess.Popen(words, cwd=tmp_path, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def wait_for(path, seconds=30):
    for _ in range(int(seconds * 10)):
        if path.exists() and path.read_text():  # there, and written: a reader can come between the two
            return True
        time.sleep(0.1)
    return False


def test_a_hold_passes_the_exit_code_and_a_second_hold_waits_for_it_then_pauses(tmp_path):
    inside, release = tmp_path / 'inside.txt', tmp_path / 'release.txt'
    first = hold(tmp_path, sys.executable, '-c',
                 f"import pathlib, time\npathlib.Path({str(inside)!r}).write_text('x')\n"
                 f"while not pathlib.Path({str(release)!r}).exists(): time.sleep(0.1)\nraise SystemExit(7)")
    assert wait_for(inside), 'the first hold never started its command'
    second = hold(tmp_path, sys.executable, '-c', 'print(1)', wait=1)
    out, err = second.communicate(timeout=60)
    release.write_text('go')  # the first command ends only after the second gave up: no fixed sleep
    assert second.returncode == 75 and out == '' and 'PAUSED' in err, (second.returncode, out, err)  # nothing ran
    assert first.wait(timeout=60) == 7
    lines = [json.loads(line) for path in (tmp_path / 'records').rglob('holds.jsonl')
             for line in path.read_text(encoding='utf-8').splitlines()]
    assert [(line['held'], line['exit'], line['program']) for line in lines] == [
        ([0], 7, Path(sys.executable).name)], lines  # the one that ran, not the one that gave up
    third = hold(tmp_path, sys.executable, '-c', 'print(2)')  # the turn is free again
    out, err = third.communicate(timeout=60)
    assert third.returncode == 0 and out.strip() == '2', (out, err)
    if sys.platform == 'win32' or sys.platform.startswith('linux'):  # the real cap call works here: no silent miss
        assert 'no width cap' not in err, err


def test_a_hold_without_a_command_or_with_no_slots_is_a_usage_error(tmp_path):
    for done in (hold(tmp_path), hold(tmp_path, 'x', flags=['--slots', '0'])):
        out, err = done.communicate(timeout=60)
        assert done.returncode == 2, (out, err)
    never = hold(tmp_path, 'no-such-tool --token=x')  # one quoted string: nothing ran, its arguments go on no record
    out, err = never.communicate(timeout=60)
    assert never.returncode == 2 and not list((tmp_path / 'records').rglob('holds.jsonl')), (out, err)


@pytest.mark.skipif(sys.platform != 'win32', reason='the kill-on-close job is Windows only')
def test_killing_hold_ends_its_command_and_frees_the_turn(tmp_path):
    inside = tmp_path / 'inside.txt'
    first = hold(tmp_path, sys.executable, '-c',
                 f"import pathlib, time\npathlib.Path({str(inside)!r}).write_text(str(__import__('os').getpid()))\ntime.sleep(60)")
    assert wait_for(inside)
    child = int(inside.read_text())
    first.kill()
    first.communicate(timeout=30)
    for _ in range(100):  # the job closes with the process: the command goes
        alive = subprocess.run(['tasklist', '/FI', f'PID eq {child}', '/NH'], capture_output=True, text=True).stdout
        if str(child) not in alive:
            break
        time.sleep(0.1)
    assert str(child) not in alive, 'the command outlived its hold'
    again = hold(tmp_path, sys.executable, '-c', 'print(3)', wait=20)
    out, err = again.communicate(timeout=60)
    assert again.returncode == 0 and out.strip() == '3', (out, err)


# Width cap: `hold` itself, the job, affinity and process calls patched: no real job, affinity or command here.
class FakeKernel:
    def __init__(self, refuse_affinity=False):
        self.refuse_affinity, self.limits, self.assigned, self.closed = refuse_affinity, [], [], []

    def CreateJobObjectW(self, attributes, name):
        return 42

    def SetInformationJobObject(self, job, kind, info, size):
        basic = info._obj.Basic  # byref's object: its values at this call
        self.limits.append((basic.LimitFlags, basic.Affinity))
        return 0 if self.refuse_affinity and len(self.limits) == 2 else 1

    def AssignProcessToJobObject(self, job, process):
        self.assigned.append(process)
        return 1

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return 1


class FakeProcess:
    started = []

    def __init__(self, argv, env=None, preexec_fn=None):
        self._handle = 7
        FakeProcess.started.append(argv)
        if preexec_fn is not None:
            try:
                preexec_fn()
            except Exception as err:  # as Popen does: the child never runs the command
                raise subprocess.SubprocessError('Exception occurred in preexec_fn.') from err

    def wait(self, timeout=None):
        return 0


@pytest.fixture
def held_two_slots(monkeypatch, tmp_path):
    """`hold` taking 2 slots of 4 workers from slot 0 of a 32-thread machine, everything outside it faked."""
    import testing_hold
    import testing_slots
    monkeypatch.setattr(testing_slots, 'machine_threads', lambda *args: 32)
    monkeypatch.setattr(testing_hold, '_current_affinity', lambda: 0xFFFF)
    monkeypatch.setattr(testing_hold.subprocess, 'Popen', FakeProcess)
    FakeProcess.started = []
    env = {**os.environ, 'SINTER_TEST_SLOTS': '2', 'SINTER_TEST_WORKERS': '4'}
    said = []

    def run():
        code = testing_hold.hold([sys.executable, '-c', 'pass'], env, 'k-hold', tmp_path, 2, 5, said.append,
                                 records=tmp_path / 'records')
        return code, said
    return testing_hold, run


def test_hold_sets_affinity_after_kill_on_close(held_two_slots, monkeypatch):
    testing_hold, run = held_two_slots
    kernel = FakeKernel()
    monkeypatch.setattr(testing_hold, '_system', lambda: 'win32')
    monkeypatch.setattr(testing_hold, '_kernel', lambda: kernel)
    code, said = run()
    assert code == 0 and len(FakeProcess.started) == 1 and said == [], said
    assert kernel.limits == [(0x2000, 0), (0x2010, 0xFF)] and kernel.assigned == [7] and kernel.closed == []
    width_mask = testing_hold.width_mask
    assert width_mask(0xFFFF, [1, 3], 4) == 0xF0F0  # slot 2 between them stays out
    assert width_mask(0x0F, [0, 1], 4) == 0x0F and width_mask(0xFF, [5], 4) == 0xFF  # clamped; empty -> allowed


def test_hold_affinity_refused_keeps_job(held_two_slots, monkeypatch):
    testing_hold, run = held_two_slots
    kernel = FakeKernel(refuse_affinity=True)
    monkeypatch.setattr(testing_hold, '_system', lambda: 'win32')
    monkeypatch.setattr(testing_hold, '_kernel', lambda: kernel)
    code, said = run()
    assert code == 0 and said == ['hold: no width cap here'] and len(FakeProcess.started) == 1
    assert kernel.limits == [(0x2000, 0), (0x2010, 0xFF)] and kernel.assigned == [7] and kernel.closed == []
    monkeypatch.setattr(testing_hold, '_current_affinity', lambda: 0)  # affinity unreadable: said, job only
    kernel.limits, said[:] = [], []
    code, said = run()
    assert code == 0 and said == ['hold: no width cap here'] and kernel.limits == [(0x2000, 0)]


def test_posix_hold_sets_affinity(held_two_slots, monkeypatch):
    testing_hold, run = held_two_slots
    pinned = []
    monkeypatch.setattr(testing_hold, '_system', lambda: 'linux')
    monkeypatch.setattr(os, 'sched_setaffinity', lambda pid, cpus: pinned.append((pid, set(cpus))), raising=False)
    code, said = run()
    assert code == 0 and pinned == [(0, set(range(8)))] and said == [], said

    def refuse(pid, cpus):
        raise OSError(22, 'refused')
    monkeypatch.setattr(os, 'sched_setaffinity', refuse)  # refused in the child: said, then started uncapped
    FakeProcess.started = []
    code, said = run()
    assert code == 0 and said == ['hold: no width cap here: Exception occurred in preexec_fn.'], said
    assert len(FakeProcess.started) == 2
    monkeypatch.delattr(os, 'sched_setaffinity', raising=False)
    monkeypatch.delattr(os, 'sched_getaffinity', raising=False)
    monkeypatch.setattr(testing_hold, '_current_affinity', lambda: 0)  # what a real Mac reads
    monkeypatch.setattr(testing_hold, '_system', lambda: 'darwin')
    said[:] = []
    code, said = run()
    assert code == 0 and said == ['hold: no width cap on this system']
