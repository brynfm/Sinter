"""Tests for whether the process behind a record is still that session: Windows, Linux and other POSIX."""
import ctypes
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

import pytest

import sessions
from helpers import patch_all  # noqa: E402
from helpers import LINUX, START, WINDOWS
from sessions import State


@WINDOWS
def test_this_process_with_its_own_start_time_is_running():
    created = sessions.process_creation_time(os.getpid())
    assert created
    assert sessions.process_state(os.getpid(), created) is State.RUNNING
    assert sessions.process_state(os.getpid(), created + sessions.FILETIME_PER_SECOND // 2) is State.RUNNING
    assert sessions.process_state(os.getpid(), None) is State.RUNNING


@WINDOWS
def test_a_reused_process_id_is_gone():
    created = sessions.process_creation_time(os.getpid())
    assert sessions.process_state(os.getpid(), created + 2 * sessions.FILETIME_PER_SECOND) is State.GONE


@WINDOWS
def test_an_exited_process_is_gone():
    child = subprocess.Popen([sys.executable, '-c', 'pass'])
    child.wait()
    assert sessions.process_state(child.pid, None) is State.GONE


@WINDOWS
def test_a_process_id_nothing_can_have_is_gone():
    # Measured 2026-10-06: OpenProcess answers error 87 (no such process) for this id.
    assert sessions.process_state(2**32 - 4, None) is State.GONE


@WINDOWS
def test_a_process_this_user_may_not_open_is_not_hidden():
    # pid 4 is the System process: OpenProcess refuses it with error 5 unless elevated. A stale row
    # costs one failed send; a hidden live session costs "that session does not exist".
    assert sessions.process_state(4, None) is not State.GONE


class FakeKernel32:
    """The kernel32 calls the Windows check makes, scripted, so each answer Windows can give is pinned exactly.

    Its answers take the real calls' shapes: a NULL handle is None, a BOOL is 0 or 1, and a successful
    call writes its result through the ctypes byref argument it was given.
    """
    HANDLE = 1234

    def __init__(self, open_error=None, exit_code=sessions.STILL_ACTIVE, exit_code_unreadable=False,
                 created=START, times_unreadable=False):
        self.open_error, self.exit_code, self.exit_code_unreadable = open_error, exit_code, exit_code_unreadable
        self.created, self.times_unreadable = created, times_unreadable
        self.closed = []

    def OpenProcess(self, access, inherit, pid):
        if self.open_error is not None:
            ctypes.set_last_error(self.open_error)
            return None
        return self.HANDLE

    def GetExitCodeProcess(self, handle, code):
        if self.exit_code_unreadable:
            return 0
        code._obj.value = self.exit_code
        return 1

    def GetProcessTimes(self, handle, created, exited, kernel, user):
        if self.times_unreadable:
            return 0
        created._obj.dwHighDateTime, created._obj.dwLowDateTime = self.created >> 32, self.created & 0xFFFFFFFF
        return 1

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return 1


def scripted(monkeypatch, **answers):
    kernel32 = FakeKernel32(**answers)
    patch_all(monkeypatch, '_kernel32', lambda: kernel32)
    return kernel32


@WINDOWS
@pytest.mark.parametrize('answers, expected', [
    ({}, State.RUNNING),
    ({'created': START + 2 * sessions.FILETIME_PER_SECOND}, State.GONE),
    ({'exit_code': 0}, State.GONE),
])
def test_the_scripted_kernel32_answers_as_the_real_one_does(monkeypatch, answers, expected):
    # The control for the scripted tests below: answering every call, it gives what the real-process tests give.
    kernel32 = scripted(monkeypatch, **answers)
    assert sessions.process_state(4242, START) is expected
    assert kernel32.closed == [FakeKernel32.HANDLE]


@WINDOWS
@pytest.mark.parametrize('error, expected', [(87, State.GONE), (5, State.UNVERIFIED), (6, State.UNVERIFIED)])
def test_only_no_such_process_hides_a_session_windows_will_not_open(monkeypatch, error, expected):
    # 87 is "no such process". 5 (access denied), or any other refusal, means the process exists and this
    # user may not open it: a stale row costs one failed send, a hidden live session costs much more.
    scripted(monkeypatch, open_error=error)
    assert sessions.process_state(4242, START) is expected


@WINDOWS
@pytest.mark.parametrize('unreadable', ['exit_code_unreadable', 'times_unreadable'])
def test_a_process_that_opens_but_cannot_be_read_is_unverified_and_its_handle_closed(monkeypatch, unreadable):
    kernel32 = scripted(monkeypatch, **{unreadable: True})
    assert sessions.process_state(4242, START) is State.UNVERIFIED
    assert kernel32.closed == [FakeKernel32.HANDLE]


STAT = '4242 (claude) S 1 4242 4242 0 -1 4194560 1201 0 0 0 52 11 0 0 20 0 9 0 7712345 1290240 2048'


def test_the_start_time_is_field_22_of_a_proc_stat_line_whatever_the_command_name_holds():
    assert sessions._stat_fields(STAT) == ('S', '7712345')
    assert sessions._stat_fields(STAT.replace('(claude)', '(node) (x 2)')) == ('S', '7712345')
    assert sessions._stat_fields('4242 (claude) S 1') is None
    assert sessions._stat_fields('garbage') is None


def proc(text=None, error=None):
    """/proc as the Linux check reads it, for process 4242 only."""
    def read(path):
        assert path == '/proc/4242/stat'
        if error is not None:
            raise error
        return text
    return read


def no_kill(pid, signal):
    raise AssertionError('os.kill was called')


@pytest.mark.parametrize('read, start, expected', [
    (proc(STAT), 7712345, State.RUNNING),
    (proc(STAT), 7712346, State.GONE),  # the pid was reused
    (proc(STAT), None, State.RUNNING),
    (proc(STAT.replace(') S ', ') Z ')), 7712345, State.GONE),  # a zombie
    (proc(error=FileNotFoundError()), 7712345, State.GONE),
    (proc('4242 (claude) S'), 7712345, State.UNVERIFIED),
])
def test_linux_judges_a_session_by_its_proc_start_time(read, start, expected):
    assert sessions._linux_state(4242, start, read=read, kill=no_kill) is expected


def test_linux_with_proc_hidden_falls_back_to_kill_and_cannot_vouch_for_the_start():
    def exists(pid, signal):
        assert (pid, signal) == (4242, 0)

    assert sessions._linux_state(4242, 7712345, read=proc(error=PermissionError()), kill=exists) is State.UNVERIFIED


@pytest.mark.parametrize('outcome, expected', [
    (None, State.RUNNING), (ProcessLookupError(), State.GONE), (PermissionError(), State.UNVERIFIED)])
def test_elsewhere_on_posix_a_session_is_judged_by_kill_zero(outcome, expected):
    def kill(pid, signal):
        assert signal == 0
        if outcome is not None:
            raise outcome

    assert sessions._posix_state(4242, State.RUNNING, kill=kill) is expected


@WINDOWS
def test_kill_zero_is_refused_on_windows_where_it_would_terminate_the_session():
    # A process id nothing can have (error 87), so even a broken guard terminates nothing.
    with pytest.raises(RuntimeError):
        sessions._posix_state(2**32 - 4, State.RUNNING)


@LINUX
def test_on_linux_this_process_with_its_own_start_time_is_running():
    started = sessions.process_creation_time(os.getpid())
    assert started
    assert sessions.process_state(os.getpid(), started) is State.RUNNING
    assert sessions.process_state(os.getpid(), started + 1) is State.GONE
    assert sessions.process_state(os.getpid(), None) is State.RUNNING


@LINUX
def test_on_linux_an_exited_process_is_gone():
    child = subprocess.Popen([sys.executable, '-c', 'pass'])
    child.wait()
    assert sessions.process_state(child.pid, None) is State.GONE


# -- a process's arguments (j631 live check 2026-10-27): a `claude -p` a session starts inherits its environment, and
# its record says `interactive`, entrypoint `claude-vscode`, like the VS Code panel's: only its command line tells.

def test_a_print_run_is_told_by_its_arguments():
    assert sessions.started_to_print(['claude', '-p', 'ok'])
    assert sessions.started_to_print(['claude', '--print', '--no-session-persistence', 'ok'])
    assert not sessions.started_to_print(['claude.exe', '--output-format', 'stream-json', '--input-format',
                                          'stream-json', '--permission-mode=auto'])  # the VS Code panel, measured


@pytest.mark.skipif(not (sys.platform == 'win32' or sys.platform.startswith('linux')), reason='Windows or /proc')
def test_a_running_process_has_its_arguments_and_an_exited_one_none():
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)', '-p', 'a b'])
    try:
        # Linux: Popen can return before exec has set the new argv: exec closes CLOEXEC fds (Popen's error pipe too) first,
        # so /proc/<pid>/cmdline reads empty in that window; fork too.
        arguments = None
        for _ in range(50):
            arguments = sessions.process_arguments(child.pid)
            if arguments is not None:
                break
            time.sleep(0.1)
        assert arguments is not None and arguments[-3:] == ['import time; time.sleep(30)', '-p', 'a b']
    finally:
        child.kill()
        child.wait()
    assert sessions.process_arguments(child.pid) is None


# -- macOS (CIDE #12): Claude Code writes procStart as `ps -o lstart` text there ---------------------

LSTART = 'Mon Oct 19 19:15:50 2026'


def utc(*fields):
    return int(datetime(*fields, tzinfo=timezone.utc).timestamp())


def test_a_macos_procstart_date_parses_to_utc_seconds():
    # Claude Code runs ps with TZ=UTC (measured on the MacBook, CIDE #12): never the machine's zone.
    assert sessions.parse_filetime(LSTART) == utc(2026, 10, 19, 19, 15, 50)
    assert sessions.parse_filetime('Mon Oct  5 09:01:02 2026') == utc(2026, 10, 5, 9, 1, 2)
    assert sessions.parse_filetime('Mon Oct 19 2026') is None


@pytest.mark.skipif(not hasattr(time, 'tzset'), reason='time.tzset: POSIX only')
def test_a_macos_procstart_is_utc_in_any_local_zone(monkeypatch):
    monkeypatch.setenv('TZ', 'Europe/Zurich')
    time.tzset()
    try:
        assert sessions.parse_filetime(LSTART) == utc(2026, 10, 19, 19, 15, 50)
    finally:
        monkeypatch.undo()
        time.tzset()


def ps(output='', error=None):
    def run(argv, **kwargs):
        assert argv == ['/bin/ps', '-o', 'lstart=', '-p', '4242']  # j260 I1: never a PATH `ps`
        assert kwargs['env'] == {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TZ': 'UTC'}
        if error is not None:
            raise error
        return subprocess.CompletedProcess(argv, 0 if output else 1, stdout=output, stderr='')
    return run


def test_macos_reads_a_process_start_from_ps():
    assert sessions._ps_start(4242, run=ps(LSTART + '\n')) == sessions.parse_filetime(LSTART)
    assert sessions._ps_start(4242, run=ps('')) is None
    assert sessions._ps_start(4242, run=ps(error=OSError())) is None
    assert sessions._ps_start(4242, run=ps(error=subprocess.TimeoutExpired('ps', 5))) is None


def kill_with(outcome):
    def kill(pid, signal):
        assert (pid, signal) == (4242, 0)
        if outcome is not None:
            raise outcome
    return kill


STARTED = 1_792_000_000


@pytest.mark.parametrize('outcome, recorded, now, expected', [
    (None, STARTED, STARTED, State.RUNNING),
    (None, STARTED, STARTED + 1, State.RUNNING),  # lstart is whole seconds
    (None, STARTED, STARTED + 3600, State.GONE),  # the pid was reused
    (None, STARTED, None, State.UNVERIFIED),  # ps could not say
    (None, None, STARTED, State.RUNNING),  # no start recorded: existence only, as before
    (ProcessLookupError(), STARTED, None, State.GONE),
    (PermissionError(), STARTED, STARTED, State.UNVERIFIED),
])
def test_macos_judges_a_session_by_its_start_time(outcome, recorded, now, expected):
    assert sessions._darwin_state(4242, recorded, start_of=lambda pid: now, kill=kill_with(outcome)) is expected
