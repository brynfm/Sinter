"""Own-tree load (j497 T5): CPU threads the calling session's own child processes burn, between two snapshots.

`busy` (plain or --own) holds the session's next heavy start (exit 75) while its own tree uses more than the limit.
One file per session (`places_dir/own/<session id>.json`): pid, start, CPU seconds, threads, over, at; no names, no
paths. Names only in the printed held line. Several writers (its tick, its busy calls, its agents' shell calls): each
replaces the file whole (temp + os.replace), last writer wins; never merge fields read-modify-write.
Window: the stored look when MIN_ELAPSED..OWN_FRESH_SECONDS old (the tick: ..OWN_TICK_WINDOW_SECONDS), else (busy) an
OWN_SAMPLE_SECONDS sample in the call; the tick stores a look, no verdict.
Fail open: no snapshot, no session record or any error -> no verdict, never a hold.
Detached processes (`start /b`, a double fork) leave the tree: their CPU is never counted."""
from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sessions_machine import _atomic_write, _sweep as _sweep_temps, places_dir

OWN_FOLDER = 'own'
MIN_ELAPSED = 5.0  # seconds between snapshots before a verdict: a shorter window reads noise
OWN_FRESH_SECONDS = 120.0  # a stored look older than this dilutes a burst: busy samples in-call instead
# The tick's diff window (sample=False): 2.5 coordinator tick intervals (TICK_MS, mods/coordinator/hooks/decide.ts:94);
# ticks run TICK_MS after the last one finished, so always over OWN_FRESH_SECONDS apart. Other sessions tick every
# ROLE_RECHECK_MS (10 min, register.ts:51): past this window, so they rely on busy's in-call sample.
OWN_TICK_WINDOW_SECONDS = 300.0
OWN_READ_FRESH_SECONDS = 180.0  # read_own: one tick + margin, so a stale over never refuses for long
OWN_SAMPLE_SECONDS = 1.0  # busy's in-call sample
SAME_START = 0.01  # seconds: a pid with another start is another process (pid reused)
STALE_SECONDS = 2 * 86400  # own files of sessions gone this long are swept on write
TOP_NAMES = 3
ENV_OWN_THREADS = 'SINTER_OWN_THREADS'
# HOLD_WIDTH_FORMULA (review F3): the default limit = `testing.py hold`'s width, slot_count x workers_per_slot
# (skills/testing/skill/testing_slots.py), copied: no cross-skill import. A full-width hold plus any other work of the
# session is over (strict `>`), by ruling. test_own_load pins the copy against testing_slots.
HOLD_WORKERS = 4  # testing_slots.WORKERS
HOLD_MAX_DEFAULT_SLOTS = 2  # testing_slots.MAX_DEFAULT_SLOTS
ENV_TEST_WORKERS = 'SINTER_TEST_WORKERS'
ENV_TEST_RESERVE = 'SINTER_TEST_RESERVE_THREADS'
ENV_TEST_SLOTS = 'SINTER_TEST_SLOTS'
CPU_MAX = Path('/sys/fs/cgroup/cpu.max')  # testing_slots.CPU_MAX


def _threads(cpu_max: Path = CPU_MAX) -> int:
    """Copy of testing_slots.machine_threads (testing_budget.usable_cpus inlined)."""
    counter = getattr(os, 'process_cpu_count', None)
    affinity = getattr(os, 'sched_getaffinity', None)
    threads = (counter() if callable(counter) else None) or (len(affinity(0)) if affinity else (os.cpu_count() or 1))
    try:
        parts = cpu_max.read_text().split()
        if len(parts) == 2 and parts[0] != 'max':
            quota, period = int(parts[0]), int(parts[1])
            if quota > 0 and period > 0:
                threads = min(threads, max(quota // period, 1))
    except (OSError, ValueError):
        pass
    return max(threads, 1)


def _env_int(env: Mapping[str, str], name: str) -> int | None:
    try:
        return int(str(env.get(name, '')).strip())
    except ValueError:
        return None


def hold_width(env: Mapping[str, str], threads: int) -> int:
    """testing_slots.slot_count(env, threads) x workers_per_slot(env), copied."""
    workers = _env_int(env, ENV_TEST_WORKERS)
    workers = workers if workers is not None and workers >= 1 else HOLD_WORKERS
    reserve = _env_int(env, ENV_TEST_RESERVE)
    reserve = reserve if reserve is not None and reserve >= 1 else threads // 2
    formula = max(1, (threads - reserve) // workers)
    asked = _env_int(env, ENV_TEST_SLOTS)
    slots = min(max(asked, 1), formula) if asked is not None else min(HOLD_MAX_DEFAULT_SLOTS, formula)
    return slots * workers

sleep = time.sleep  # the in-call sample's wait: the tests' seam
clock = time.time  # every default 'now' here and the tick part's time: the tests' seam
HELD = ("Held: this session's own processes use {threads:.1f} threads (limit {limit}){names}. Wait for them to "
        'finish. Processes started detached (start /b, a double fork) are not counted.')
FILETIME_EPOCH = 11644473600  # seconds from 1601-01-01 (Windows FILETIME) to 1970-01-01


@dataclass(frozen=True)
class Proc:
    pid: int
    parent: int
    created: float  # Unix epoch seconds
    cpu_seconds: float  # user + kernel
    name: str


@dataclass(frozen=True)
class OwnLoad:
    threads: float
    over: bool
    names: list[str]  # top TOP_NAMES by CPU delta

    def line(self, limit: int) -> str:
        named = f": {', '.join(self.names)}" if self.names else ''
        return HELD.format(threads=self.threads, limit=limit, names=named)


def own_limit(env: Mapping[str, str]) -> int:
    """SINTER_OWN_THREADS, else the hold width (HOLD_WIDTH_FORMULA)."""
    asked = _env_int(env, ENV_OWN_THREADS)
    return asked if asked is not None and asked >= 1 else hold_width(env, _threads())


def _windows_snapshot() -> list[Proc]:
    """NtQuerySystemInformation(SystemProcessInformation): one call for every process (j497 T4: 2.4 ms median for
    440 processes, against seconds for CIM)."""
    import ctypes  # noqa: PLC0415  Windows only
    from ctypes import wintypes  # noqa: PLC0415

    class UnicodeString(ctypes.Structure):
        _fields_ = [('Length', wintypes.USHORT), ('MaximumLength', wintypes.USHORT), ('Buffer', ctypes.c_void_p)]

    class ProcessInformation(ctypes.Structure):  # SYSTEM_PROCESS_INFORMATION, leading fields
        _fields_ = [
            ('NextEntryOffset', wintypes.ULONG), ('NumberOfThreads', wintypes.ULONG),
            ('WorkingSetPrivateSize', ctypes.c_longlong), ('HardFaultCount', wintypes.ULONG),
            ('NumberOfThreadsHighWatermark', wintypes.ULONG), ('CycleTime', ctypes.c_ulonglong),
            ('CreateTime', ctypes.c_longlong), ('UserTime', ctypes.c_longlong), ('KernelTime', ctypes.c_longlong),
            ('ImageName', UnicodeString), ('BasePriority', ctypes.c_long), ('UniqueProcessId', ctypes.c_void_p),
            ('InheritedFromUniqueProcessId', ctypes.c_void_p)]

    ntdll = getattr(ctypes, 'WinDLL')('ntdll')
    system_process_information, length_mismatch = 5, 0xC0000004
    size = 1 << 20
    for _ in range(8):  # the table grows between calls: retry with the size it asked for
        buffer = ctypes.create_string_buffer(size)
        needed = wintypes.ULONG(0)
        status = ntdll.NtQuerySystemInformation(system_process_information, buffer, size,
                                                ctypes.byref(needed)) & 0xFFFFFFFF
        if status == length_mismatch:
            size = max(size * 2, needed.value + 65536)
            continue
        if status != 0:
            raise OSError(f'NtQuerySystemInformation status {status:#x}')
        break
    else:
        raise OSError('process table kept growing')
    found: list[Proc] = []
    base, offset = ctypes.addressof(buffer), 0
    while True:
        entry = ProcessInformation.from_address(base + offset)
        image = entry.ImageName
        name = ctypes.wstring_at(image.Buffer, image.Length // 2) if image.Buffer and image.Length else ''
        found.append(Proc(entry.UniqueProcessId or 0, entry.InheritedFromUniqueProcessId or 0,
                          entry.CreateTime / 1e7 - FILETIME_EPOCH, (entry.UserTime + entry.KernelTime) / 1e7, name))
        if not entry.NextEntryOffset:
            return found
        offset += entry.NextEntryOffset


def _linux_snapshot(proc_root: Path = Path('/proc')) -> list[Proc]:
    """/proc/<pid>/stat: ppid field 4, utime 14 + stime 15 and starttime 22 in clock ticks; boot time from /proc/stat."""
    ticks = getattr(os, 'sysconf')('SC_CLK_TCK')  # POSIX only
    boot = next(float(line.split()[1]) for line in (proc_root / 'stat').read_text().splitlines()
                if line.startswith('btime '))
    found: list[Proc] = []
    for folder in proc_root.iterdir():
        if not folder.name.isdigit():
            continue
        try:
            text = (folder / 'stat').read_text(errors='replace')
        except OSError:  # gone since the listing
            continue
        head, _, rest = text.rpartition(')')
        fields = rest.split()
        if len(fields) < 20:
            continue
        found.append(Proc(int(folder.name), int(fields[1]), boot + int(fields[19]) / ticks,
                          (int(fields[11]) + int(fields[12])) / ticks, head.partition('(')[2]))
    return found


def snapshot() -> list[Proc]:
    """Every process now; [] where unreadable or on another platform (fail open)."""
    try:
        if sys.platform == 'win32':
            return _windows_snapshot()
        if sys.platform.startswith('linux'):
            return _linux_snapshot()
    except (OSError, ValueError, StopIteration):
        return []
    return []


def tree(procs: list[Proc], root_pid: int) -> list[Proc]:
    """The root's descendants. A process created before its named parent is no child: its parent pid was reused."""
    by_pid = {proc.pid: proc for proc in procs}
    if root_pid not in by_pid:
        return []
    children: dict[int, list[Proc]] = {}
    for proc in procs:
        if proc.pid != proc.parent:
            children.setdefault(proc.parent, []).append(proc)
    found: list[Proc] = []
    seen = {root_pid}
    waiting = [by_pid[root_pid]]
    while waiting:
        parent = waiting.pop()
        for child in children.get(parent.pid, []):
            if child.pid in seen or child.created < parent.created:
                continue
            seen.add(child.pid)
            found.append(child)
            waiting.append(child)
    return found


def own_file(env: Mapping[str, str], session_id: str) -> Path:
    return places_dir(env) / OWN_FOLDER / f'{session_id}.json'


@dataclass(frozen=True)
class _Look:
    """A stored look: when, {pid: (created, cpu seconds)}, and the verdict it gave (None: none)."""
    at: float
    cpu: dict[int, tuple[float, float]]
    threads: float | None
    over: bool | None


def _previous(path: Path) -> _Look | None:
    """The session's last stored look; None when missing, half-written or unreadable. Sweeps the folder's temp files
    a kill left between write and replace (review F7: sessions_machine's rule, STALE_SECONDS there)."""
    try:
        _sweep_temps(list(path.parent.glob('*.tmp')))
    except OSError:
        pass
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        cpu = {int(pid): (float(pair[0]), float(pair[1])) for pid, pair in data['cpu'].items()}
        threads, over = data.get('threads'), data.get('over')
        return _Look(float(data['at']), cpu, None if threads is None else float(threads),
                     over if isinstance(over, bool) else None)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        return None


def _sweep(folder: Path, keep: Path, now: float) -> None:
    for path in folder.glob('*.json'):
        try:
            if path != keep and now - path.stat().st_mtime > STALE_SECONDS:
                path.unlink()
        except OSError:
            pass


def _store(path: Path, members: list[Proc], now: float, verdict: OwnLoad | None) -> None:
    body: dict[str, Any] = {'at': now, 'cpu': {str(proc.pid): [proc.created, proc.cpu_seconds] for proc in members},
                            'threads': None if verdict is None else round(verdict.threads, 3),
                            'over': None if verdict is None else verdict.over}
    try:
        _atomic_write(path, json.dumps(body))
        _sweep(path.parent, path, now)
    except OSError:  # read-only folder (sandbox): no baseline kept, never a failure
        pass


def _cpu_map(members: list[Proc]) -> dict[int, tuple[float, float]]:
    return {proc.pid: (proc.created, proc.cpu_seconds) for proc in members}


def _verdict(env: Mapping[str, str], before: dict[int, tuple[float, float]], at: float, members: list[Proc],
             window: float) -> OwnLoad | None:
    """Threads over `window` seconds since the look `at`. A pid counts by its CPU since then when its start matches; a
    process started since then counts whole; one gone since then, or a pid reused before then, is skipped. A CPU count
    that went down (a broken reading) -> None."""
    deltas: list[tuple[float, str]] = []
    for proc in members:
        earlier = before.get(proc.pid)
        if earlier is not None and abs(earlier[0] - proc.created) <= SAME_START:
            used = proc.cpu_seconds - earlier[1]
        elif proc.created >= at:
            used = proc.cpu_seconds  # started since the look: all its CPU falls in the window
        else:
            continue
        if used < 0:
            return None
        if used > 0:
            deltas.append((used, proc.name))
    threads = sum(used for used, _ in deltas) / window
    deltas.sort(key=lambda pair: pair[0], reverse=True)
    names = list(dict.fromkeys(name for _, name in deltas if name))[:TOP_NAMES]
    return OwnLoad(threads, threads > own_limit(env), names)


def update_own(env: Mapping[str, str], session_id: str, root_pid: int, now: float | None = None,
               sample: bool = True) -> OwnLoad | None:
    """The session tree's verdict, its look stored for the next call. None = no verdict (fail open).
    - Stored look MIN_ELAPSED..OWN_FRESH_SECONDS old (a tick, sample=False: ..OWN_TICK_WINDOW_SECONDS): diff against it.
    - Under MIN_ELAPSED old: the stored look kept (the window keeps growing) and its own verdict returned.
    - None, older than that or ahead of the clock (a clock step): `sample` (busy) takes OWN_SAMPLE_SECONDS
      in this call (snapshot, sleep, snapshot; a monotonic window); without it (a tick) the look is stored, no verdict.
    Root missing from the snapshot: None, nothing stored."""
    now = clock() if now is None else now
    procs = snapshot()
    if not any(proc.pid == root_pid for proc in procs):
        return None
    members = tree(procs, root_pid)
    path = own_file(env, session_id)
    previous = _previous(path)
    elapsed = None if previous is None else now - previous.at
    if previous is not None and elapsed is not None and 0 <= elapsed < MIN_ELAPSED:
        if previous.threads is None or previous.over is None:
            return None
        return OwnLoad(previous.threads, previous.over, [])  # names are never stored
    longest = OWN_FRESH_SECONDS if sample else OWN_TICK_WINDOW_SECONDS
    if previous is not None and elapsed is not None and MIN_ELAPSED <= elapsed <= longest:
        verdict = _verdict(env, previous.cpu, previous.at, members, elapsed)
        _store(path, members, now, verdict)
        return verdict
    if not sample:
        _store(path, members, now, None)
        return None
    started = time.monotonic()
    sleep(OWN_SAMPLE_SECONDS)
    later = snapshot()
    window = max(OWN_SAMPLE_SECONDS, time.monotonic() - started)  # never shorter than asked (a test's sleep is none)
    if not any(proc.pid == root_pid for proc in later):
        return None
    members_later = tree(later, root_pid)
    verdict = _verdict(env, _cpu_map(members), now, members_later, window)
    _store(path, members_later, now + window, verdict)
    return verdict


def read_own(env: Mapping[str, str], session_id: str, now: float | None = None) -> bool | None:
    """The session's stored verdict when its look is under OWN_READ_FRESH_SECONDS old; None when older, ahead of
    the clock, without a verdict, missing, half-written or unreadable."""
    now = clock() if now is None else now
    look = _previous(own_file(env, session_id))
    if look is None or not 0 <= now - look.at <= OWN_READ_FRESH_SECONDS:
        return None
    return look.over


def _caller(root: Path, env: Mapping[str, str]) -> tuple[str, int] | None:
    """The calling session's id and pid (its record's pid is the tree's root); None without a session record."""
    import sessions_directory  # noqa: PLC0415  read at call time (the tests' seam); heavy import, busy and tick only
    from sessions_base import SESSION_ID  # noqa: PLC0415
    own = sessions_directory.find_caller(root, env, need_records=False).own
    if own is None or not SESSION_ID.fullmatch(own.session_id or ''):
        return None
    return own.session_id, own.pid


def caller_load(root: Path, env: Mapping[str, str]) -> OwnLoad | None:
    """The calling session's verdict; None without a session record."""
    try:
        found = _caller(root, env)
        return None if found is None else update_own(env, found[0], found[1])
    except Exception:  # ruling (review F5): the own check fails open; plain busy has printed the machine's verdict
        return None


def tick_part(root: Path, env: Mapping[str, str]) -> dict[str, Any] | None:
    """Tick part `own` (j497 T6): the calling session's look stored, never a sleep (the tick's time limit is shared;
    the window spans two ticks). Its verdict is mainly the coordinator's (ticks every TICK_MS); other sessions tick
    past OWN_TICK_WINDOW_SECONDS, so they rely on busy's in-call sample. Dated at the part, never the tick's start
    (earlier parts take seconds; a busy look stored meanwhile is not overwritten as ahead of the clock). None: no
    session record or any error (fail open, never the part's error). No budget skip: the snapshot measured 2.4 ms (T4).
    """
    try:
        found = _caller(root, env)
        if found is None:
            return None
        load = update_own(env, found[0], found[1], clock(), sample=False)
    except Exception:  # noqa: BLE001 - fail open: the tick's other parts and busy's own sample stand
        return None
    return {'over': None if load is None else load.over,
            'threads': None if load is None else round(load.threads, 3)}
