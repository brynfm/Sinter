"""Room for a test run, in GiB, not percent: free memory read in process (`read_memory`; self-contained, other
modules reuse it), and the busy gate's answer from it plus `sessions.py busy --json`: run as asked, run pytest with
fewer workers (-n), or pause. Only the launch argv changes: the recorded command, config and ids stay the map's."""

from __future__ import annotations

import math
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

FLOOR_GIB = 2.0           # left free for the rest of the machine
PER_WORKER_GIB = 1.0      # one pytest worker
COMMIT_FACTOR = 1.5       # commit headroom must hold this times the need: workers commit more than they touch
CPU_BUSY_WORKERS = 2      # CPU at its busy limit: at most this many workers (the run is below normal priority already)
GIB = 1024 ** 3
KIB_PER_GIB = 1024 ** 2
WORKER_OPTIONS = ('-n', '--numprocesses')
ALL_CPUS = ('auto', 'logical')


@dataclass(frozen=True)
class Memory:
    avail_gib: float          # physical memory a run can take now
    commit_gib: float | None  # commit left before allocations fail; None = no limit enforced, or unknown


def _windows_status() -> Any:
    """GlobalMemoryStatusEx's struct; None if the call fails."""
    import ctypes
    from ctypes import wintypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [('dwLength', wintypes.DWORD), ('dwMemoryLoad', wintypes.DWORD)] + [
            (name, ctypes.c_ulonglong) for name in ('ullTotalPhys', 'ullAvailPhys', 'ullTotalPageFile',
                                                    'ullAvailPageFile', 'ullTotalVirtual', 'ullAvailVirtual',
                                                    'ullAvailExtendedVirtual')]

    status = MemoryStatus()
    status.dwLength = ctypes.sizeof(MemoryStatus)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    return status if kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else None


def _linux_source() -> tuple[str, str]:
    """/proc/meminfo text and the overcommit mode ('0' when unreadable: no strict limit known)."""
    try:
        mode = Path('/proc/sys/vm/overcommit_memory').read_text()
    except OSError:
        mode = '0'
    return Path('/proc/meminfo').read_text(), mode


def _linux_memory(meminfo: str, overcommit: str) -> Memory | None:
    """MemAvailable; commit = CommitLimit - Committed_AS under strict overcommit (mode 2) only: in the other modes the
    kernel enforces no commit limit, and Committed_AS past it is normal."""
    pairs = (line.split(':', 1) for line in meminfo.splitlines() if ':' in line)
    kib = {key.strip(): int(parts[0]) for key, rest in pairs if (parts := rest.split()) and parts[0].isdigit()}
    if 'MemAvailable' not in kib:
        return None
    strict = overcommit.strip() == '2' and 'CommitLimit' in kib and 'Committed_AS' in kib
    commit = round((kib['CommitLimit'] - kib['Committed_AS']) / KIB_PER_GIB, 2) if strict else None
    return Memory(round(kib['MemAvailable'] / KIB_PER_GIB, 2), commit)


def read_memory(platform: str | None = None, source: Callable[[], Any] | None = None) -> Memory | None:
    """Free memory now. Windows: ullAvailPhys, ullAvailPageFile (commit left); Linux: see _linux_memory; None elsewhere
    or unreadable. `platform` and `source` (the Windows struct; Linux (meminfo, overcommit mode)) are test seams."""
    platform = platform or sys.platform
    try:
        if platform == 'win32':
            status = (source or _windows_status)()
            return None if status is None else Memory(round(status.ullAvailPhys / GIB, 2),
                                                      round(status.ullAvailPageFile / GIB, 2))
        if platform.startswith('linux'):
            return _linux_memory(*(source or _linux_source)())
    except (OSError, ValueError, AttributeError, TypeError):
        return None
    return None


def need_gib(workers: int) -> float:
    """Physical memory a run of `workers` pytest workers needs free (an in-process run counts as one)."""
    return FLOOR_GIB + max(workers, 1) * PER_WORKER_GIB


def fit_workers(memory: Memory) -> int:
    """Most workers the memory holds: physical past the floor, and commit at COMMIT_FACTOR times the need."""
    room = memory.avail_gib if memory.commit_gib is None else min(memory.avail_gib, memory.commit_gib / COMMIT_FACTOR)
    return max(math.floor((room - FLOOR_GIB) / PER_WORKER_GIB), 0)


def _pytest_start(command: Sequence[str]) -> int | None:
    """Where pytest's own arguments start: after `-m pytest`, or after a `pytest` program; None when not pytest."""
    if command and Path(re.split(r'[\\/]', command[0])[-1]).stem.lower() == 'pytest':
        return 1
    found = next((index for index in range(len(command) - 1) if command[index:index + 2] == ['-m', 'pytest']), None)
    return None if found is None else found + 2


def _workers_option(command: Sequence[str]) -> tuple[int, str, str] | None:
    """The last -n of a pytest command: (index of the token holding the value, prefix before it, the value)."""
    start = _pytest_start(list(command))
    if start is None:
        return None
    found: tuple[int, str, str] | None = None
    for index in range(start, len(command)):
        token = command[index]
        if token == '--':
            break
        if token in WORKER_OPTIONS and index + 1 < len(command):
            here = (index + 1, '', command[index + 1])
        elif token.startswith('--numprocesses='):
            here = (index, '--numprocesses=', token.split('=', 1)[1])
        elif token.startswith('-n') and len(token) > 2:  # -nN, -n=N
            prefix = '-n=' if token.startswith('-n=') else '-n'
            here = (index, prefix, token[len(prefix):])
        else:
            continue
        if here[2].isdigit() or here[2] in ALL_CPUS:
            found = here
    return found


def workers_asked(command: Sequence[str], cpus: int) -> int | None:
    """Workers a pytest command asks for with -n (auto, logical = `cpus`); None when not pytest or no -n."""
    found = _workers_option(command)
    if found is None:
        return None
    return cpus if found[2] in ALL_CPUS else int(found[2])


def with_workers(command: Sequence[str], workers: int | None) -> list[str]:
    """The command with its -n value set to `workers`; as it is when None or not a pytest -n command."""
    found = None if workers is None else _workers_option(command)
    rewritten = list(command)
    if found is not None:
        rewritten[found[0]] = f'{found[1]}{workers}'
    return rewritten


@dataclass(frozen=True)
class Gate:
    """The machine's answer for one unit: pause (why), or go with `workers` pytest workers (None: the argv as
    written)."""
    pause: str | None = None
    asked: int | None = None
    workers: int | None = None
    why: str | None = None    # memory, cpu, or both

    @property
    def scale(self) -> float:
        """Timeout factor: fewer workers take longer, never a false failure from slowness."""
        return self.asked / max(self.workers, 1) if self.asked and self.workers is not None else 1.0

    @property
    def record(self) -> dict[str, Any] | None:
        """The run line's `workers`: set only when fewer workers ran (OVER BUDGET and SLOWER then skip the run)."""
        return None if self.workers is None else {'asked': self.asked, 'used': self.workers, 'why': self.why}

    def note(self, unit: str) -> str | None:
        if self.workers is None:
            return None
        return (f'FEWER WORKERS: {unit} runs pytest -n {self.workers}, asked {self.asked} ({self.why}); '
                f'timeout x{self.scale:.3g}')


GO = Gate()


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _from_busy(load: Mapping[str, Any]) -> Memory | None:
    avail = _number(load.get('avail_gib'))
    return None if avail is None else Memory(avail, _number(load.get('commit_avail_gib')))


def _short_text(memory: Memory) -> str:
    one = need_gib(1)
    if memory.avail_gib < one:
        return f'memory: {memory.avail_gib:g} GiB free, one test worker needs {one:g}'
    return f'memory: {memory.commit_gib:g} GiB commit left, one test worker needs {COMMIT_FACTOR * one:g}'


def gate(load: Mapping[str, Any], command: Sequence[str] | None,
         memory: Callable[[], Memory | None] | None = None, cpus: int | None = None) -> Gate:
    """Pause only for a named heavy program, a GPU at its limit, or memory short of one worker; else fewer pytest
    workers when memory holds fewer than asked or CPU is at its limit; else as asked. `load` = `sessions.py busy
    --json`: {} (no sessions skill, no answer) -> as asked; no `busy_at` (an older skill) -> its own verdict. Memory:
    `memory` (default read_memory), else the busy reading's GiB."""
    if not load:
        return GO
    limits = load.get('busy_at')
    if not isinstance(limits, dict):
        reasons = load.get('reasons')
        text = ', '.join(str(reason) for reason in reasons) if isinstance(reasons, list) else ''
        return Gate(pause=text or 'sessions.py busy') if load.get('busy') is True else GO
    running = load.get('running')
    if isinstance(running, list) and running:
        return Gate(pause=', '.join(f'{name} runs' for name in running))
    gpu, gpu_limit = _number(load.get('gpu')), _number(limits.get('gpu'))
    if gpu is not None and gpu_limit is not None and gpu >= gpu_limit:
        return Gate(pause=f'GPU at {gpu:g}%')
    found = (memory or read_memory)() or _from_busy(load)
    fit = None if found is None else fit_workers(found)
    if found is not None and fit is not None and fit < 1:
        return Gate(pause=_short_text(found))
    asked = workers_asked(command or (), cpus or os.cpu_count() or 1)
    if asked is None:
        return GO
    used, why = asked, []
    if fit is not None and fit < used:
        used, why = fit, ['memory']
    cpu, cpu_limit = _number(load.get('cpu')), _number(limits.get('cpu'))
    if cpu is not None and cpu_limit is not None and cpu >= cpu_limit and used > CPU_BUSY_WORKERS:
        used, why = CPU_BUSY_WORKERS, [*why, 'cpu']
    if used >= asked:
        return GO
    return Gate(asked=asked, workers=used if used >= 2 else 0, why=', '.join(why))
