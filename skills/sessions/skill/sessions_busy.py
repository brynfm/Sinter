"""busy (j208): is this machine free for costly work? A heavy program the user named running, or CPU, memory or GPU
loaded, or a disk it writes to low, says busy, so a session holds a full build, a whole test suite, a render or a large
download.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from program_lookup import find_program, windows_system
from sessions_base import config_root, NO_WINDOW, read_settings
from sessions_busy_top import Table, snapshot, top, top_line
from sessions_own_load import own_limit, OwnLoad
from sessions_strays import Stray, machine_lines, machine_state, stray_lines

MACHINE_BUSY = 75  # EX_TEMPFAIL: try again later, as a project's own gate pause answers
# Percent in use at which the machine counts as loaded. Memory: ~90% is usual with many sessions open (measured
# 89-92% here, 2026-10-17, nothing heavy running), so only near exhaustion counts.
BUSY_AT = {'cpu': 85.0, 'memory': 95.0, 'gpu': 85.0}
# Free GiB under which heavy work holds: room for what is already running to finish, never a cap on use (owner
# 2026-12-17). Measured: an agent worktree with its build output holds 5 GiB (2026-10-28: 22, 114 GiB) to 14 GiB
# (j188: 2, 28.6 GB), so three at once need up to 43; at the 300 MB/s seen 2026-12-17, 50 GiB lasts under 3 minutes.
# A small disk (hosted machine, laptop) holds at the share instead, else it would always read busy.
LOW_DISK_GIB = 50.0
LOW_DISK_SHARE = 0.10
LOAD_NAMES = {'cpu': 'CPU', 'memory': 'memory', 'gpu': 'GPU'}
SAMPLE_SECONDS = 0.5  # CPU use is measured over this long
NAMES_CUT = sys.platform.startswith('linux')  # `ps -o comm=` there cuts a name at COMM_CHARS (review C-F19)
LATE_LIST = 'an unknown program (the process list did not come in time)'  # in `running`, which the test runner holds on
COMM_CHARS = 15  # Linux TASK_COMM_LEN 16, less the closing NUL


def heavy_programs(env: Mapping[str, str]) -> list[tuple[str, bool]]:
    """The coordinator mod's `heavyPrograms` option, as (lower-case name, matches by prefix); [] when unset or the
    settings cannot be read."""
    _, data, _ = read_settings(config_root(env))
    configs = data.get('pluginConfigs') if isinstance(data, dict) else None
    text = next((config.get('options', {}).get('heavyPrograms') for key, config in (configs or {}).items()
                 if key.startswith('coordinator@') and isinstance(config, dict)
                 and isinstance(config.get('options'), dict)), None)
    names = [part.strip().lower() for part in text.split(',')] if isinstance(text, str) else []
    return [(name[:-1], True) if name.endswith('*') else (name, False) for name in names if name]


def running_programs() -> list[str] | None:
    """Every running process's name, without `.exe`; None when the list cannot be read; subprocess.TimeoutExpired when it
    came too late. Windows: tasklist (seconds on a loaded machine) only when the system call fails."""
    windows = sys.platform == 'win32'
    if windows and (table := snapshot()):
        return [each.name for each in table.values()]
    command = [os.path.join(windows_system(), 'tasklist.exe'), '/FO', 'CSV', '/NH'] if windows else ['ps', '-A', '-o', 'comm=']
    try:
        ran = subprocess.run(command, capture_output=True, text=True, timeout=15,
                             creationflags=NO_WINDOW if windows else 0)
    except subprocess.TimeoutExpired:
        raise
    except (OSError, subprocess.SubprocessError):
        return None
    if ran.returncode != 0:
        return None
    if windows:
        names = [line.split('","')[0].strip('"') for line in ran.stdout.splitlines() if line.startswith('"')]
        return [name[:-4] if name.lower().endswith('.exe') else name for name in names]
    return [Path(line.strip()).name for line in ran.stdout.splitlines() if line.strip()]


def _windows_status() -> Any:
    """GlobalMemoryStatusEx's struct (load, free = ullAvailPhys, page_free = ullAvailPageFile, ...); None if unreadable."""
    import ctypes
    from ctypes import wintypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [('length', wintypes.DWORD), ('load', wintypes.DWORD)] + [
            (name, ctypes.c_ulonglong) for name in ('total', 'free', 'page_total', 'page_free', 'virtual_total',
                                                    'virtual_free', 'extended_free')]

    status = MemoryStatus()
    status.length = ctypes.sizeof(MemoryStatus)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    return status if kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else None


def _windows_load() -> tuple[float | None, float | None]:
    """(CPU, memory) percent in use: GetSystemTimes over SAMPLE_SECONDS, GlobalMemoryStatusEx."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    status = _windows_status()
    memory = float(status.load) if status is not None else None

    def times() -> tuple[int, int] | None:
        idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        if not kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        value = lambda moment: (moment.dwHighDateTime << 32) | moment.dwLowDateTime  # noqa: E731
        return value(idle), value(kernel) + value(user)  # kernel time includes idle time

    first = times()
    time.sleep(SAMPLE_SECONDS)
    second = times()
    if first is None or second is None or second[1] <= first[1]:
        return None, memory
    return round(100 * (1 - (second[0] - first[0]) / (second[1] - first[1])), 1), memory


def _linux_load() -> tuple[float | None, float | None]:
    """(CPU, memory) percent in use: /proc/stat over SAMPLE_SECONDS, /proc/meminfo's MemAvailable."""
    def times() -> tuple[int, int] | None:
        try:
            fields = [int(part) for part in Path('/proc/stat').read_text().splitlines()[0].split()[1:]]
        except (OSError, ValueError, IndexError):
            return None
        return fields[3] + (fields[4] if len(fields) > 4 else 0), sum(fields)  # idle + iowait, all

    try:
        info = dict(line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines() if ':' in line)
        total, available = (int(info[key].split()[0]) for key in ('MemTotal', 'MemAvailable'))
        memory: float | None = round(100 * (1 - available / total), 1) if total else None
    except (OSError, ValueError, KeyError):
        memory = None
    first = times()
    time.sleep(SAMPLE_SECONDS)
    second = times()
    if first is None or second is None or second[1] <= first[1]:
        return None, memory
    return round(100 * (1 - (second[0] - first[0]) / (second[1] - first[1])), 1), memory


def darwin_cpu(text: str) -> float | None:
    """CPU percent in use from `top -l 2` output: the last sample's idle share (the first counts from boot)."""
    idle = re.findall(r'CPU usage:.*?([\d.]+)% idle', text)
    return round(100 - float(idle[-1]), 1) if idle else None


def darwin_memory(text: str) -> float | None:
    """Memory percent in use from `memory_pressure`: what it does not call free, system-wide."""
    free = re.search(r'free percentage:\s*(\d+(?:\.\d+)?)%', text)
    return round(100 - float(free.group(1)), 1) if free else None


def darwin_load(run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> tuple[float | None, float | None]:
    """(CPU, memory) percent in use on macOS, which has no /proc: `top` over one second, `memory_pressure`."""
    def read(command: list[str], parse: Callable[[str], float | None]) -> float | None:
        try:
            done = run(command, capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            return None
        return parse(done.stdout) if done.returncode == 0 else None

    return read(['top', '-l', '2', '-n', '0', '-s', '1'], darwin_cpu), read(['memory_pressure'], darwin_memory)


def _gpu_load() -> float | None:
    """The busiest NVIDIA GPU's use in percent, from nvidia-smi; None without one."""
    tool = find_program('nvidia-smi')
    if tool is None:
        return None
    try:
        ran = subprocess.run([tool, '--query-gpu=utilization.gpu', '--format=csv,noheader,nounits'],
                             capture_output=True, text=True, timeout=10,
                             creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
        values = [float(line) for line in ran.stdout.split() if line.strip()]
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return max(values) if ran.returncode == 0 and values else None


GIB = 1024 ** 3


def _memory_rows(run: Callable[..., Any] | None,
                 which: Callable[[str], str | None]) -> list[tuple[float, float] | None] | None:
    """nvidia-smi memory.total, memory.used (MiB) per card, None for a row it answers unreadably (N/A); None without
    nvidia-smi or when it fails."""
    tool = which('nvidia-smi')
    if tool is None or run is None:
        return None
    try:
        ran = run([tool, '--query-gpu=memory.total,memory.used', '--format=csv,noheader,nounits'],
                  capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if ran.returncode != 0:
        return None
    rows: list[tuple[float, float] | None] = []
    for line in ran.stdout.splitlines():
        if not line.strip():
            continue
        try:
            total, used = (float(part) for part in line.split(','))
        except ValueError:
            rows.append(None)
            continue
        rows.append((total, used))
    return rows


def free_vram_gb(run: Callable[..., Any] | None = subprocess.run,
                 which: Callable[[str], str | None] = find_program) -> float | None:
    """Free video memory in GiB of the NVIDIA GPU with most free (nvidia-smi memory.total - memory.used, MiB); None
    without nvidia-smi or when it answers nothing readable. `run` and `which` are test seams."""
    rows = _memory_rows(run, which)
    free = [total - used for total, used in (row for row in rows or [] if row is not None)]  # T1-M4: N/A row skipped
    return round(max(free) / 1024, 2) if free else None


def gpu_cards(run: Callable[..., Any] | None = subprocess.run,
              which: Callable[[str], str | None] = find_program) -> list[tuple[float, float]] | None:
    """(total GiB, used GiB) of each NVIDIA card, from free_vram_gb's query (j374 fit); [] when it lists none. None
    without nvidia-smi, when it fails, or when any card's row cannot be read: a fit must see every card."""
    rows = _memory_rows(run, which)
    if rows is None or any(row is None for row in rows):
        return None
    return [(round(total / 1024, 2), round(used / 1024, 2)) for total, used in (row for row in rows if row is not None)]


def _linux_available_gb(text: str) -> float | None:
    """MemAvailable + SwapFree (kB) of /proc/meminfo text, in GiB."""
    info = {key: parts[0] for key, rest in (line.split(':', 1) for line in text.splitlines() if ':' in line)
            if (parts := rest.split()) and parts[0].isdigit()}
    if 'MemAvailable' not in info:
        return None
    return round((int(info['MemAvailable']) + int(info.get('SwapFree', 0))) / 1024 ** 2, 2)


def _darwin_available_gb(text: str) -> float | None:
    """(free + inactive pages) x page size of `vm_stat` text, in GiB."""
    size = re.search(r'page size of (\d+) bytes', text)
    pages = [re.search(rf'Pages {name}:\s*(\d+)', text) for name in ('free', 'inactive')]
    if size is None or not all(pages):
        return None
    return round(sum(int(found.group(1)) for found in pages if found) * int(size.group(1)) / GIB, 2)


def _available_source(platform: str) -> Any:
    if platform == 'win32':
        return _windows_status()
    if platform == 'darwin':
        return subprocess.run(['vm_stat'], capture_output=True, text=True, timeout=10).stdout
    return Path('/proc/meminfo').read_text()


def available_ram_gb(platform: str | None = None, source: Callable[[], Any] | None = None) -> float | None:
    """Memory a local model can still claim, in GiB. Windows: free commit (ullAvailPageFile; `ramGb` is the commit
    delta, a model's working set is far below its commit); Linux: MemAvailable + SwapFree; macOS: vm_stat free +
    inactive. None if unreadable. `platform` and `source` (text, or the Windows struct) are test seams."""
    platform = platform or sys.platform
    try:
        data = (source or (lambda: _available_source(platform)))()
        if platform == 'win32':
            return round(data.page_free / GIB, 2) if data is not None else None
        if platform == 'darwin':
            return _darwin_available_gb(data)
        if platform.startswith('linux'):
            return _linux_available_gb(data)
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        return None
    return None


def _headroom_source(platform: str) -> Any:
    """The Windows struct; on Linux (/proc/meminfo text, overcommit mode: '0' when unreadable)."""
    if platform == 'win32':
        return _windows_status()
    try:
        mode = Path('/proc/sys/vm/overcommit_memory').read_text()
    except OSError:
        mode = '0'
    return Path('/proc/meminfo').read_text(), mode


def _linux_headroom(meminfo: str, mode: str) -> tuple[float | None, float | None]:
    """MemAvailable; commit = CommitLimit - Committed_AS under strict overcommit (mode 2) only: other modes enforce
    no commit limit, and Committed_AS past it is normal there."""
    pairs = (line.split(':', 1) for line in meminfo.splitlines() if ':' in line)
    kib = {key.strip(): int(parts[0]) for key, rest in pairs if (parts := rest.split()) and parts[0].isdigit()}
    if 'MemAvailable' not in kib:
        return None, None
    strict = mode.strip() == '2' and 'CommitLimit' in kib and 'Committed_AS' in kib
    commit = round((kib['CommitLimit'] - kib['Committed_AS']) / 1024 ** 2, 2) if strict else None
    return round(kib['MemAvailable'] / 1024 ** 2, 2), commit


def memory_headroom(platform: str | None = None,
                    source: Callable[[], Any] | None = None) -> tuple[float | None, float | None]:
    """(physical GiB free, commit GiB left) for `busy --json`, as the test runner reads them in process
    (testing_budget): Windows ullAvailPhys, ullAvailPageFile; Linux _linux_headroom. (None, None) elsewhere or
    unreadable. `platform` and `source` (_headroom_source's answer) are test seams."""
    platform = platform or sys.platform
    try:
        if platform == 'win32':
            status = (source or (lambda: _headroom_source(platform)))()
            return (None, None) if status is None else (round(status.free / GIB, 2), round(status.page_free / GIB, 2))
        if platform.startswith('linux'):
            return _linux_headroom(*(source or (lambda: _headroom_source(platform)))())
    except (OSError, ValueError, AttributeError, TypeError):
        return None, None
    return None, None


def machine_load(gpu: bool = True) -> dict[str, float | None]:
    """CPU, memory and GPU percent in use; None: unreadable here, or not asked for."""
    cpu, memory = _windows_load() if sys.platform == 'win32' else darwin_load() if sys.platform == 'darwin' else (
        _linux_load() if Path('/proc/stat').exists() else (None, None))
    return {'cpu': cpu, 'memory': memory, 'gpu': _gpu_load() if gpu else None}


def _temp_folder() -> Path:
    """The temp folder named; gettempdir() alone moves on from one whose disk is completely full."""
    named = (Path(value) for key in ('TMPDIR', 'TEMP', 'TMP') if (value := os.environ.get(key)))
    return next((path for path in named if path.is_dir()), None) or Path(tempfile.gettempdir())


def disk_rows(env: Mapping[str, str], usage: Callable[[Path], Any] = shutil.disk_usage) -> list[dict[str, Any]]:
    """Each disk work here writes to (this folder's, the temp folder's, Claude's config folder's), once: its name, GiB
    free, the GiB under which heavy work holds, whether it is low. One that cannot be read is left out."""
    rows: dict[int, dict[str, Any]] = {}
    for place in (Path.cwd, _temp_folder, lambda: config_root(env)):
        try:
            folder = place()
            device = folder.stat().st_dev
            if device in rows:
                continue
            space = usage(folder)
        except (OSError, ValueError):
            continue
        limit = min(LOW_DISK_GIB, space.total / GIB * LOW_DISK_SHARE)
        free = space.free / GIB
        rows[device] = {'disk': folder.drive or folder.as_posix(), 'free_gib': round(free, 1),
                        'hold_under_gib': round(limit, 1), 'low': free < limit}
    return list(rows.values())


def _is_heavy(name: str, want: str, prefix: bool) -> bool:
    """A process name (lower case) is a heavy program named `want` (`want*` when prefix). Where names are cut, a name
    of exactly COMM_CHARS matches a longer exact `want` by its start: `UnrealEditor-Cmd` lists as `UnrealEditor-Cm`."""
    if prefix:
        return name.startswith(want) or (NAMES_CUT and len(name) == COMM_CHARS and want.startswith(name))
    return name == want or (NAMES_CUT and len(name) == COMM_CHARS and want[:COMM_CHARS] == name)


def _measure(env: Mapping[str, str], processes: Callable[[], list[str] | None],
             load: Callable[[], dict[str, float | None]]) -> tuple[list[str], dict[str, float | None], list[str]]:
    """(heavy programs running, load measured, reasons busy). Reads no process list when no heavy program is named."""
    wanted = heavy_programs(env)
    try:
        names = (processes() or []) if wanted else []
        running = list(dict.fromkeys(name for name in names if any(_is_heavy(name.lower(), want, prefix)
                                                                    for want, prefix in wanted)))
    except subprocess.TimeoutExpired:
        running = [LATE_LIST]
    measured = load()
    reasons = [f'{name} runs' for name in running] + [
        f'{LOAD_NAMES[key]} at {measured[key]:g}%' for key in BUSY_AT
        if measured.get(key) is not None and (measured[key] or 0) >= BUSY_AT[key]]
    return running, measured, reasons


def busy_reasons(env: Mapping[str, str], processes: Callable[[], list[str] | None] = running_programs,
                 load: Callable[[], dict[str, float | None]] = machine_load) -> list[str]:
    """Why the machine is busy, [] when free: run_busy's test without its output (the token scan prints its own)."""
    return _measure(env, processes, load)[2]


def run_busy(env: Mapping[str, str], as_json: bool = False, ignore_disk: bool = False,
             processes: Callable[[], list[str] | None] = running_programs,
             load: Callable[[], dict[str, float | None]] | None = None,
             machine: Callable[[], tuple[list[Stray], int | None]] = machine_state,
             processes_top: Callable[[], Table] = snapshot, clock: Callable[[], float] = time.monotonic,
             headroom: Callable[[], tuple[float | None, float | None]] | None = None,
             disks: Callable[[Mapping[str, str]], list[dict[str, Any]]] | None = None,
             own: Callable[[], OwnLoad | None] | None = None) -> int:
    """`busy`: 0 and `Free: ...` when the machine has room for costly work; MACHINE_BUSY and why when a heavy
    program runs, memory is at its limit or a disk is low (disk_rows; CPU and GPU load never hold work). Names tool calls still running long (sessions_strays); those
    never make it busy: a wrong guess there would hold every session's work until someone stopped it; --json leaves
    them out, and the GPU's load: no reader there, and each costs a program start. --ignore-disk:
    for a step that writes little (reopening a chat), low disk never holds it. --json adds
    free memory in GiB and the limits (`busy_at`): the test runner decides from them, never from `busy`.
    `own` (plain busy only, never --json): the calling session's own-tree verdict (sessions_own_load); over its limit
    -> MACHINE_BUSY and the held line after the machine's lines."""
    before, started = processes_top(), clock()
    running, measured, reasons = _measure(env, processes, load or (lambda: machine_load(gpu=not as_json)))
    reasons = [reason for reason in reasons if not reason.startswith(('CPU at', 'GPU at'))]  # load never holds work
    space = [] if ignore_disk else (disks or disk_rows)(env)  # read at call time: the tests' conftest stub applies
    low = [row for row in space if row['low']]
    reasons += [f"disk {row['disk']} has {row['free_gib']:g} GiB free (holds under {row['hold_under_gib']:g})"
                for row in low]
    full = [key for key in ('memory', 'cpu') if (measured.get(key) or 0) >= BUSY_AT[key]]
    using: list[dict[str, Any]] = []
    if full:  # before machine(): its own queries must not count
        using = top(before, processes_top(), clock() - started, os.cpu_count() or 1, full[0])
    if as_json:
        avail, commit = (headroom or memory_headroom)()  # read at call time: the tests' conftest stub applies
        print(json.dumps({'busy': bool(reasons), 'running': running, **{key: measured.get(key) for key in BUSY_AT},
                          'reasons': reasons, 'top': using,
                          'avail_gib': avail, 'commit_avail_gib': commit, 'busy_at': BUSY_AT,
                          'disks': space}))
        return MACHINE_BUSY if reasons else 0
    long_running, handles = machine()
    if reasons:
        print(f'Busy: {", ".join(reasons)}. Hold costly work (a full build, a whole test suite, a render, a large '
              'download): do lighter work, tell the user once.')
        if using:
            print(top_line(using, full[0]))
        if low:
            print('To free disk: sessions.py worktrees (in each project) lists its worktrees with their size; --clean '
                  'removes merged ones.')
    else:
        known = [f'{LOAD_NAMES[key]} {measured[key]:g}%' for key in BUSY_AT if measured.get(key) is not None]
        print(f'Free: {", ".join(known)}.' if known else 'Free: load unknown.')
    for line in [*stray_lines(long_running), *machine_lines(handles)]:
        print(line)
    load_now = own() if own is not None else None
    if load_now is not None and load_now.over:
        print(load_now.line(own_limit(env)))
    return MACHINE_BUSY if reasons or (load_now is not None and load_now.over) else 0


def run_own(env: Mapping[str, str], as_json: bool, own: Callable[[], OwnLoad | None]) -> int:
    """`busy --own`: the calling session's own-tree check only (testing.py run and hold ask it before a turn).
    MACHINE_BUSY when over; no session record or no verdict yet: over null, exit 0."""
    limit = own_limit(env)
    load_now = own()
    over = None if load_now is None else load_now.over
    line = load_now.line(limit) if load_now is not None and load_now.over else None
    if as_json:
        print(json.dumps({'over': over, 'threads': None if load_now is None else round(load_now.threads, 2),
                          'limit': limit, 'line': line}))
    elif line is not None:
        print(line)
    elif load_now is None:
        print('Own: no reading (no session record, its process not found, or the process list unreadable).')
    else:
        print(f"Own: this session's own processes use {load_now.threads:.1f} threads (limit {limit}).")
    return MACHINE_BUSY if over else 0
