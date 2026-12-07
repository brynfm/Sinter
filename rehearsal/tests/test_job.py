"""Job Object spawn, watchdog and leftover check (plan Task 9, I3, M5). Windows-only tests skip elsewhere; every child a
test starts ends in the `spawned` fixture, even on failure; every wait is bounded."""
import os
import sys
import threading
import time
from pathlib import Path

import pytest

import job

WINDOWS_ONLY = pytest.mark.skipif(sys.platform != 'win32', reason='Job Objects are Windows-only')
STAGE = r'C:\sr\20261205-1'
CHILD = '''
import subprocess, sys, time
grandchild = subprocess.Popen([sys.executable, '-I', '-c', 'import time; time.sleep(60)'])
print(grandchild.pid, flush=True)
time.sleep(60)
'''
ECHO = '''
import sys
for line in sys.stdin:
    print(line.strip().upper(), flush=True)
'''
NOISY = '''
import sys
sys.stderr.write('x' * 100000 + 'END')
'''


class SilentChild:
    """Stands in for JobChild: `lines()` blocks until `terminate_tree` runs (bounded at 5 s)."""

    def __init__(self):
        self.ended = threading.Event()

    def lines(self):
        self.ended.wait(5)
        yield from ()

    def terminate_tree(self):
        self.ended.set()


class FakeTimer:
    def __init__(self, seconds, function):
        self.seconds, self.function = seconds, function
        self.started = self.cancelled = False

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True


@pytest.fixture
def spawned():
    children = []
    yield children
    for child in children:
        child.terminate_tree()


def quiet_env(tmp_path):
    """Smallest env a Windows Python starts with; temp confined to the test folder."""
    env = {'TEMP': str(tmp_path), 'TMP': str(tmp_path)}
    env.update({key: os.environ[key] for key in ('SystemRoot', 'SystemDrive') if key in os.environ})
    return env


def spawn(tmp_path, spawned, code):
    child = job.spawn_in_job([sys.executable, '-I', '-X', 'utf8', '-c', code], quiet_env(tmp_path), tmp_path)
    spawned.append(child)
    return child


def read_lines(child, seconds=10.0, first_only=False):
    """child.lines() on a daemon thread, joined with a bound; None when it did not finish in time."""
    found = []

    def read():
        lines = child.lines()
        found.append(next(lines, None) if first_only else list(lines))

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(seconds)
    return found[0] if found else None


def wait_until(condition, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return condition()


def test_watchdog_fires_on_a_silent_child():
    child = SilentChild()
    watchdog = job.Watchdog(0.05, child.terminate_tree)
    started = time.monotonic()
    watchdog.start()
    try:
        assert list(child.lines()) == []
    finally:
        watchdog.cancel()
    assert time.monotonic() - started < 2
    assert child.ended.is_set()
    assert watchdog.fired


def test_watchdog_cancel_never_fires():
    timers = []

    def factory(seconds, function):
        timers.append(FakeTimer(seconds, function))
        return timers[-1]

    expired = []
    watchdog = job.Watchdog(0.05, lambda: expired.append(True), timer_factory=factory)
    watchdog.start()
    watchdog.cancel()
    timers[0].function()  # a timer whose callback runs as cancel lands
    assert timers[0].seconds == 0.05 and timers[0].started and timers[0].cancelled
    assert expired == []
    assert not watchdog.fired


def test_survivors_names_rows_holding_the_stage():
    rows = [
        job.ProcessRow(101, r'"C:\Tools\node.exe" C:\sr\20261205-1\server.js', r'C:\Tools\node.exe'),
        job.ProcessRow(102, 'tool', r'C:\SR\20261205-1\bin\tool.exe'),
        job.ProcessRow(103, 'python C:/sr/20261205-1/x.py', ''),
        job.ProcessRow(104, 'sh -c /c/sr/20261205-1/run.sh', ''),
        job.ProcessRow(105, r'C:\sr\20261205-10\y.exe', r'C:\sr\20261205-10\y.exe'),
        job.ProcessRow(106, 'notepad.exe', r'C:\Windows\notepad.exe'),
        job.ProcessRow(107, '', ''),
    ]
    assert [row.pid for row in job.survivors(Path(STAGE), rows)] == [101, 102, 103, 104]


def test_survivors_use_redact_path_forms():
    """One path-form rule for scrub and survivors (M6): the JSON-inside-JSON form counts too."""
    import redact
    assert not hasattr(job, '_stage_forms')
    assert job.path_forms is redact.path_forms
    rows = [job.ProcessRow(201, r'node -e "C:\\\\sr\\\\20261205-1\\\\x"', ''),
            job.ProcessRow(202, r'node C:\\\\sr\\\\20261205-10\\\\x', '')]
    assert [row.pid for row in job.survivors(Path(STAGE), rows)] == [201]


@pytest.mark.skipif(sys.platform != 'win32', reason='Job Objects exist on Windows only')
def test_spawn_flags_hide_the_console(tmp_path, monkeypatch):
    seen = {}

    def refusing_popen(*args, **kwargs):
        seen.update(kwargs)
        raise OSError('stop before any process starts')

    monkeypatch.setattr(job.subprocess, 'Popen', refusing_popen)
    with pytest.raises(OSError):
        job.spawn_in_job(['x.exe'], {}, tmp_path)
    assert seen['creationflags'] == job.CREATE_SUSPENDED | job.CREATE_NEW_PROCESS_GROUP | job.CREATE_NO_WINDOW


def test_rows_from_json_takes_one_object_and_null_fields():
    assert job.rows_from_json('{"ProcessId":7,"CommandLine":null,"ExecutablePath":null}') == [
        job.ProcessRow(7, '', '')]
    assert job.rows_from_json('[{"ProcessId":8,"CommandLine":"tool run","ExecutablePath":"tool.exe"},'
                              '{"ProcessId":null,"CommandLine":"x","ExecutablePath":"x"}]') == [
        job.ProcessRow(8, 'tool run', 'tool.exe')]
    assert job.rows_from_json('') == []
    assert job.rows_from_json('null') == []


def test_spawn_off_windows_raises_job_unsupported(monkeypatch, tmp_path):
    monkeypatch.setattr(job.sys, 'platform', 'linux')
    with pytest.raises(job.JobUnsupported):
        job.spawn_in_job([sys.executable, '-c', 'pass'], {}, tmp_path)


@WINDOWS_ONLY
def test_terminate_tree_kills_child_and_grandchild(tmp_path, spawned):
    child = spawn(tmp_path, spawned, CHILD)
    line = read_lines(child, first_only=True)
    assert line and line.strip().isdigit(), child.stderr_tail()
    grandchild = int(line)
    assert job.process_alive(child.pid) and job.process_alive(grandchild)
    child.terminate_tree()
    assert wait_until(lambda: not job.process_alive(child.pid) and not job.process_alive(grandchild), 5)


@WINDOWS_ONLY
def test_terminate_tree_twice_after_exit_is_safe(tmp_path, spawned):
    child = spawn(tmp_path, spawned, 'pass')
    assert wait_until(lambda: child.poll() is not None, 10)
    child.terminate_tree()
    child.terminate_tree()
    assert child.poll() == 0


@WINDOWS_ONLY
def test_pipes_carry_utf8_lines(tmp_path, spawned):
    child = spawn(tmp_path, spawned, ECHO)
    child.write_line('café')
    child.close_stdin()
    assert read_lines(child) == ['CAFÉ']


@WINDOWS_ONLY
def test_stderr_tail_keeps_the_last_64_kib(tmp_path, spawned):
    child = spawn(tmp_path, spawned, NOISY)
    assert wait_until(lambda: child.poll() is not None, 10)
    tail = child.stderr_tail()
    assert tail.endswith('END')
    assert 32 * 1024 < len(tail.encode('utf-8')) <= job.STDERR_TAIL_BYTES == 64 * 1024
