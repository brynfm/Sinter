"""Which programs use the machine, for `busy`: two snapshots of the process table, the CPU time between them, by
program name. Names only, never a command line or a path: they reach transcripts and run records.
Every failure answers {}: the busy verdict stands without the names."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple

from sessions_base import NO_WINDOW, PS, PS_ENV


class Proc(NamedTuple):
    name: str
    cpu_seconds: float
    memory_mb: float


Table = dict[tuple[int, Any], Proc]  # (pid, start time): a reused pid is a new process

LENGTH_MISMATCH = 0xC0000004
SYSTEM_PROCESS_INFORMATION = 5


def _plain(name: str) -> str:
    return name[:-4] if name.lower().endswith('.exe') else name


def _windows() -> Table:
    import ctypes
    from ctypes import wintypes

    class UnicodeString(ctypes.Structure):
        _fields_ = [('Length', wintypes.USHORT), ('MaximumLength', wintypes.USHORT), ('Buffer', ctypes.c_void_p)]

    class Entry(ctypes.Structure):  # SYSTEM_PROCESS_INFORMATION up to the last field read
        _fields_ = [('NextEntryOffset', wintypes.ULONG), ('NumberOfThreads', wintypes.ULONG),
                    ('WorkingSetPrivateSize', ctypes.c_longlong), ('HardFaultCount', wintypes.ULONG),
                    ('NumberOfThreadsHighWatermark', wintypes.ULONG), ('CycleTime', ctypes.c_ulonglong),
                    ('CreateTime', ctypes.c_longlong), ('UserTime', ctypes.c_longlong),
                    ('KernelTime', ctypes.c_longlong), ('ImageName', UnicodeString), ('BasePriority', wintypes.LONG),
                    ('UniqueProcessId', ctypes.c_size_t)]

    query = getattr(ctypes, 'WinDLL')('ntdll').NtQuerySystemInformation
    query.restype = ctypes.c_long
    query.argtypes = [ctypes.c_int, ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]
    size = 1 << 20
    for _ in range(4):
        buffer = ctypes.create_string_buffer(size)
        needed = wintypes.ULONG()
        status = query(SYSTEM_PROCESS_INFORMATION, buffer, size, ctypes.byref(needed)) & 0xFFFFFFFF
        if status == 0:
            break
        if status != LENGTH_MISMATCH:
            return {}
        size = needed.value + (1 << 16)
    else:
        return {}
    table: Table = {}
    offset = 0
    while True:
        entry = Entry.from_buffer(buffer, offset)
        pid, image = entry.UniqueProcessId, entry.ImageName
        if pid and image.Buffer and image.Length:
            name = _plain(ctypes.wstring_at(image.Buffer, image.Length // 2))
            table[pid, entry.CreateTime] = Proc(name, (entry.UserTime + entry.KernelTime) / 1e7,
                                                entry.WorkingSetPrivateSize / 2 ** 20)
        if not entry.NextEntryOffset:
            return table
        offset += entry.NextEntryOffset


def linux_row(stat: str, statm: str, tick: int, page: int) -> tuple[Any, Proc]:
    """(start time, Proc) from /proc/<pid>/stat and statm. The name stands in brackets and may hold blanks."""
    opened, closed = stat.index('('), stat.rindex(')')
    fields = stat[closed + 2:].split()  # from field 3 (state): utime 14, stime 15, starttime 22
    resident = int(statm.split()[1]) * page
    return fields[19], Proc(stat[opened + 1:closed], (int(fields[11]) + int(fields[12])) / tick, resident / 2 ** 20)


def _linux(root: Path = Path('/proc')) -> Table:
    tick, page = getattr(os, 'sysconf')('SC_CLK_TCK'), getattr(os, 'sysconf')('SC_PAGE_SIZE')
    table: Table = {}
    for folder in root.iterdir():
        if not folder.name.isdigit():
            continue
        try:
            start, proc = linux_row((folder / 'stat').read_text(errors='replace'),
                                    (folder / 'statm').read_text(), tick, page)
        except (OSError, ValueError, IndexError):
            continue  # ended, or not ours to read
        table[int(folder.name), start] = proc
    return table


def darwin_table(text: str) -> Table:
    """`ps -A -o pid=,lstart=,time=,rss=,comm=`: lstart is five words, time M:SS.ss, rss in KB, comm a full path."""
    table: Table = {}
    for line in text.splitlines():
        words = line.split(None, 8)
        if len(words) < 9:
            continue
        try:
            seconds = 0.0
            for part in words[6].split(':'):
                seconds = seconds * 60 + float(part)
            pid, resident = int(words[0]), int(words[7])
        except ValueError:
            continue
        table[pid, ' '.join(words[1:6])] = Proc(words[8].rsplit('/', 1)[-1], seconds, resident / 1024)
    return table


def _darwin() -> Table:
    ran = subprocess.run([PS, '-A', '-o', 'pid=,lstart=,time=,rss=,comm='], capture_output=True, text=True,
                         timeout=15, env=PS_ENV, creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    return darwin_table(ran.stdout) if ran.returncode == 0 else {}


def snapshot() -> Table:
    try:
        if sys.platform == 'win32':
            return _windows()
        return _darwin() if sys.platform == 'darwin' else _linux()
    except Exception:  # names are an extra: nothing here may change the busy verdict
        return {}


def top(before: Mapping[tuple[int, Any], Proc], after: Mapping[tuple[int, Any], Proc], seconds: float, cpus: int,
        by: str, limit: int = 3) -> list[dict[str, Any]]:
    """The programs using most `by` ('cpu' or 'memory'), processes of one name added up, this process left out.
    cpu: percent of the whole machine over `seconds`; a process seen only in `after` counts all its CPU time."""
    rows: dict[str, dict[str, Any]] = {}
    own = os.getpid()
    for key, proc in after.items():
        if key[0] == own or not before:
            continue
        spent = max(0.0, proc.cpu_seconds - (before[key].cpu_seconds if key in before else 0.0))
        row = rows.setdefault(proc.name, {'name': proc.name, 'count': 0, 'cpu': 0.0, 'memory_mb': 0.0})
        row['count'] += 1
        row['cpu'] += 100 * spent / (seconds * cpus) if seconds > 0 and cpus else 0.0
        row['memory_mb'] += proc.memory_mb
    field = 'cpu' if by == 'cpu' else 'memory_mb'
    found = sorted((row for row in rows.values() if row[field] >= 0.5), key=lambda row: -row[field])[:limit]
    return [{**row, 'cpu': round(row['cpu'], 1), 'memory_mb': round(row['memory_mb'])} for row in found]


def top_line(rows: list[dict[str, Any]], by: str) -> str:
    if not rows:
        return ''
    parts = []
    for row in rows:
        share = f'{row["cpu"]:.0f}%' if by == 'cpu' else f'{row["memory_mb"] / 1024:.1f} GB'
        count = f' x{row["count"]}' if row['count'] > 1 else ''
        parts.append(f'{row["name"]}{count} ({share})')
    return 'Using it: ' + ', '.join(parts) + '.'
