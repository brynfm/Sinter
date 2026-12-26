"""Room for a test run, in GiB, not percent: free memory read in process (`read_memory`; self-contained, other
modules reuse it), and the busy gate's answer from it plus the sessions skill's `busy --json`: run as asked, run pytest with
fewer workers (-n), or pause. Only the launch argv changes: the recorded command, config and ids stay the map's."""

from __future__ import annotations

import math
import os
import re
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Mapping, NamedTuple, Sequence

FLOOR_GIB = 2.0           # left free for the rest of the machine
SINGLE_FLOOR_GIB = 1.0    # the same for a lone run of one worker: 90% of runs peak under 1.1 GiB (measured 2026-12-17)
PER_WORKER_GIB = 1.0      # one pytest worker of a unit whose own use is not on record
LEAST_WORKER_GIB = 0.25   # one of a unit whose use is, at least
COMMIT_FACTOR = 1.5       # commit headroom must hold this times the need: workers commit more than they touch
CPU_BUSY_WORKERS = 2      # CPU at its busy limit: at most this many workers (the run is below normal priority already)
MAX_TIMEOUT_SCALE = 4.0   # fewer workers stretch the timeout at most this much: past it a run is hung, not slow
GIB = 1024 ** 3
SINGLE_RUN_BYTES = int(1.5 * GIB)  # a lone run reserving up to this keeps the SINGLE_FLOOR_GIB floor
KIB_PER_GIB = 1024 ** 2
WORKER_OPTIONS = ('-n', '--numprocesses')
MAX_PROCESSES = '--maxprocesses'
ALL_CPUS = ('auto', 'logical')
RUNNERS = ('uv', 'poetry')  # `<runner> run pytest ...`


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


def workers_gib(workers: int) -> float:
    """Memory `workers` pytest workers take (an in-process run counts as one), floor not included."""
    return max(workers, 1) * PER_WORKER_GIB


def need_gib(workers: int) -> float:
    """Physical memory a run of `workers` pytest workers needs free (an in-process run counts as one)."""
    return FLOOR_GIB + workers_gib(workers)


def room_gib(memory: Memory, floor: float = FLOOR_GIB) -> float:
    """Memory a test run may take: physical, and commit at COMMIT_FACTOR times the need, less the floor. The busy
    gate and the test slots' memory check read this one room."""
    room = memory.avail_gib if memory.commit_gib is None else min(memory.avail_gib, memory.commit_gib / COMMIT_FACTOR)
    return room - floor


class Share(NamedTuple):
    """Memory the gate counts for one pytest worker of a unit (testing_slots.unit_share), and for its only one."""
    worker_gib: float = PER_WORKER_GIB
    single_gib: float = PER_WORKER_GIB


def fit_workers(memory: Memory, share: Share = Share()) -> int:
    """Most workers the room holds; one worker fits on the smaller SINGLE_FLOOR_GIB floor (a lone run leaves less)."""
    fit = max(math.floor(room_gib(memory) / share.worker_gib), 0)
    return fit if fit >= 1 or room_gib(memory, SINGLE_FLOOR_GIB) < share.single_gib else 1


def _program(token: str) -> str:
    return Path(re.split(r'[\\/]', token)[-1]).stem.lower()


def _pytest_start(command: Sequence[str]) -> int | None:
    """Where pytest's own arguments start: after a `pytest` program (also `uv run pytest`, `poetry run pytest`),
    `-m pytest` or `-mpytest`; None when not pytest. addopts and PYTEST_ADDOPTS are never read: an -n there stays."""
    first = 0
    if len(command) > 2 and _program(command[0]) in RUNNERS and command[1] == 'run':
        first = next((index for index in range(2, len(command)) if not command[index].startswith('-')), len(command))
    if first < len(command) and _program(command[first]) == 'pytest':
        return first + 1
    for index, token in enumerate(command):
        if token == '-mpytest':
            return index + 1
        if token == '-m' and list(command[index + 1:index + 2]) == ['pytest']:
            return index + 2
    return None


def _workers_option(command: Sequence[str]) -> tuple[tuple[int, str, str] | None, int | None]:
    """A pytest command's last -n: (index of the token holding the value, prefix before it, the value); and its last
    --maxprocesses. (None, None) when not pytest."""
    start = _pytest_start(command)
    found: tuple[int, str, str] | None = None
    most: int | None = None
    if start is None:
        return None, None
    for index in range(start, len(command)):
        token = command[index]
        if token == '--':
            break
        cap = command[index + 1] if token == MAX_PROCESSES and index + 1 < len(command) else \
            token.split('=', 1)[1] if token.startswith(f'{MAX_PROCESSES}=') else ''
        if cap.isdigit():
            most = int(cap)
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
    return found, most


def usable_cpus() -> int:
    """CPUs this process may run on: xdist's count without psutil."""
    affinity = getattr(os, 'sched_getaffinity', None)
    return len(affinity(0)) if affinity else (os.cpu_count() or 1)


def cpu_counts() -> dict[str, int]:
    """Workers xdist starts for -n auto and -n logical: PYTEST_XDIST_AUTO_NUM_WORKERS; else, when psutil imports,
    physical cores (auto) and logical ones; else usable_cpus() for both."""
    override = os.environ.get('PYTEST_XDIST_AUTO_NUM_WORKERS', '')
    if override.isdigit() and int(override) > 0:
        return {'auto': int(override), 'logical': int(override)}
    try:
        import psutil
    except ImportError:
        return {'auto': usable_cpus(), 'logical': usable_cpus()}
    either = psutil.cpu_count() or usable_cpus()
    return {'auto': psutil.cpu_count(logical=False) or either, 'logical': psutil.cpu_count(logical=True) or either}


def workers_asked(command: Sequence[str], cpus: Mapping[str, int] | None = None) -> int | None:
    """Workers xdist starts for a pytest command's -n (auto, logical: `cpus`, default cpu_counts()), capped by
    --maxprocesses; None when not pytest or no -n."""
    found, most = _workers_option(command)
    if found is None:
        return None
    asked = (cpus or cpu_counts())[found[2]] if found[2] in ALL_CPUS else int(found[2])
    return asked if most is None else min(asked, most)


def with_workers(command: Sequence[str], workers: int | None) -> list[str]:
    """The command with its -n value set to `workers`; as it is when None or not a pytest -n command."""
    found = None if workers is None else _workers_option(command)[0]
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
    kind: str = ''            # what paused: 'memory', 'program'; '' = go, or an older skill's verdict
    cpu: float | None = field(default=None, compare=False)  # the reading's CPU percent: a lanes run's first reading

    @property
    def scale(self) -> float:
        """Timeout factor: fewer workers take longer; capped so a hung run is still caught."""
        if not self.asked or self.workers is None:
            return 1.0
        return min(self.asked / max(self.workers, 1), MAX_TIMEOUT_SCALE)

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


def _short_text(memory: Memory, share: Share) -> str:
    one = round(FLOOR_GIB + share.worker_gib, 1)
    if memory.avail_gib < one:
        return f'memory: {memory.avail_gib:g} GiB free, one test worker needs {one:g}'
    return f'memory: {memory.commit_gib:g} GiB commit left, one test worker needs {COMMIT_FACTOR * one:g}'


def gate(load: Mapping[str, Any], command: Sequence[str] | None,
         memory: Callable[[], Memory | None] | None = None, cpus: Mapping[str, int] | None = None,
         ignore_cpu: bool = False, share: Share = Share()) -> Gate:
    """Pause only for a named heavy program or memory short of one worker; else fewer pytest
    workers when memory holds fewer than asked or CPU is at its limit; else as asked. `load` = the sessions skill's `busy
    --json`: {} (no sessions skill, no answer) -> as asked; no `busy_at` (an older skill) -> its own verdict. Memory:
    `memory` (default read_memory), else the busy reading's GiB. `ignore_cpu`: the CPU limb is skipped (a later run's
    CPU never pauses or throttles an earlier one); memory and named programs still apply. The answer carries the
    reading's CPU percent. `share`: the memory of one worker."""
    return replace(_verdict(load, command, memory, cpus, ignore_cpu, share), cpu=_number(load.get('cpu'))) if load else GO


def _verdict(load: Mapping[str, Any], command: Sequence[str] | None, memory: Callable[[], Memory | None] | None,
             cpus: Mapping[str, int] | None, ignore_cpu: bool, share: Share) -> Gate:
    limits = load.get('busy_at')
    if not isinstance(limits, dict):  # an older skill: its reasons; memory alone = kind memory (a lanes run waits)
        reasons = load.get('reasons')
        reasons = [str(reason) for reason in reasons] if isinstance(reasons, list) else []
        kept = [reason for reason in reasons if not (ignore_cpu and reason.startswith('CPU at'))]
        if load.get('busy') is not True or (reasons and not kept):
            return GO
        memory_only = bool(kept) and all(reason.startswith('memory at') for reason in kept)
        return Gate(pause=', '.join(reasons) or 'the machine is busy', kind='memory' if memory_only else '')
    running = load.get('running')
    if isinstance(running, list) and running:
        return Gate(pause=', '.join(f'{name} runs' for name in running), kind='program')
    found = (memory or read_memory)() or _from_busy(load)
    if found is None:  # no GiB reading on this machine: the percent verdict, as before
        percent, percent_limit = _number(load.get('memory')), _number(limits.get('memory'))
        if percent is not None and percent_limit is not None and percent >= percent_limit:
            return Gate(pause=f'memory at {percent:g}%', kind='memory')
    fit = None if found is None else fit_workers(found, share)
    if found is not None and fit is not None and fit < 1:
        return Gate(pause=_short_text(found, share), kind='memory')
    asked = workers_asked(command or (), cpus)
    if asked is None:
        return GO
    used, why = asked, []
    if fit is not None and fit < used:
        used, why = fit, ['memory']
    cpu, cpu_limit = _number(load.get('cpu')), _number(limits.get('cpu'))
    if not ignore_cpu and cpu is not None and cpu_limit is not None and cpu >= cpu_limit and used > CPU_BUSY_WORKERS:
        used, why = CPU_BUSY_WORKERS, [*why, 'cpu']
    if used >= asked:
        return GO
    return Gate(asked=asked, workers=used if used >= 2 else 0, why=', '.join(why))
