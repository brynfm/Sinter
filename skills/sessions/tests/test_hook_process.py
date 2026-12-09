"""outside_hook_process: the process identity code Claude rows and Pi hooks share (j350 T1: moved from sessions_base)."""
import os
import subprocess
import sys

import pytest

import outside_hook_process as process
import sessions
import sessions_base
from helpers import WINDOWS, patch_all
from outside_hook_process import State
from test_liveness import FakeKernel32

MOVED = ('State', 'process_state', 'process_creation_time', '_kernel32', '_creation_filetime', '_windows_state',
         '_stat_fields', '_posix_state', '_ps_start', '_darwin_state', '_linux_state', '_read_proc', '_lstart_seconds',
         '_int_or_none', 'PROCESS_QUERY_LIMITED_INFORMATION', 'STILL_ACTIVE', 'ERROR_INVALID_PARAMETER',
         'FILETIME_PER_SECOND', 'PS_SECONDS', 'LSTART_FORMAT')


def one_start_later_by_two_seconds(created: int) -> int | None:
    """Two seconds after `created`, in the platform's unit; None where the unit is not pinned."""
    if sys.platform == 'win32':
        return created + 2 * process.FILETIME_PER_SECOND
    if sys.platform.startswith('linux'):
        return created + 2 * os.sysconf('SC_CLK_TCK')
    if sys.platform == 'darwin':
        return created + 2
    return None


def test_process_module_parity():
    for name in MOVED:
        assert getattr(sessions_base, name) is getattr(process, name), name
    parts = list(sessions._PARTS)
    assert parts.index(process) < parts.index(sessions_base)
    created = process.process_creation_time(os.getpid())
    if created is not None:
        assert process.process_state(os.getpid(), created) is State.RUNNING
        later = one_start_later_by_two_seconds(created)
        if later is not None:
            assert process.process_state(os.getpid(), later) is State.GONE
    child = subprocess.Popen([sys.executable, '-c', 'pass'])
    child.wait()
    assert process.process_state(child.pid, None) is State.GONE


@WINDOWS
def test_access_denied_unverified(monkeypatch):
    kernel32 = FakeKernel32(open_error=5)
    script = lambda: kernel32
    patch_all(monkeypatch, '_kernel32', script)
    assert process._kernel32 is script
    assert process.process_state(4242, None) is State.UNVERIFIED
