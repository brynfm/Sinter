"""Test slots: how many heavy test runs share this machine at once, what one run needs (slots, memory reserve), and
the memory check before a run overlaps another. Pure: reads only what it is passed, the CPU count and free memory."""
from __future__ import annotations

import math
import os
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Collection, Iterable, Mapping, NamedTuple, Sequence

import testing_budget
import testing_peak

WORKERS = 4                # pytest workers one slot holds
MAX_DEFAULT_SLOTS = 2      # slots without ENV_SLOTS, however large the machine
OVERLAP_FACTOR = 1.3       # a run that may overlap another is expected to take up to this much longer (waits, measure)
RESERVE_FACTOR = 1.5       # memory reserve = the largest recorded peak times this until KNOWN_PEAKS are on record
PEAK_MARGIN = 0.25         # from then on: at least this much above the largest peak that counts
LONE_PEAK = 1.5            # the largest peak does not count while it alone is this many times the next
PEAK_HISTORY = 10          # the reserve reads a unit's last this many eligible run lines
KNOWN_FULL_RUNS = 3        # passed runs whose peaks make a one-command full tier's memory known
KNOWN_PEAKS = 5            # from this many on, a unit's peaks replace the share a worker is given unseen
ENV_WORKERS = 'SINTER_TEST_WORKERS'            # workers per slot
ENV_RESERVE = 'SINTER_TEST_RESERVE_THREADS'    # threads kept for the rest of the machine; default half
ENV_SLOTS = 'SINTER_TEST_SLOTS'                # slots asked for, capped by what the threads hold
CPU_MAX = Path('/sys/fs/cgroup/cpu.max')       # cgroup v2 CPU quota: '<quota> <period>' or 'max <period>'


class Settle(NamedTuple):
    """The smaller share a run takes while another holds a slot it asks for; seconds: expected at that width."""
    slots: int
    reserve_bytes: int
    seconds: float = 0.0


@dataclass(frozen=True)
class Need:
    """What one run takes: `slots` (None = every slot; the turn caps it at the slot count), its memory reserve in
    bytes, and its record folder and units to run (a unit shared with another holder of that folder waits)."""
    slots: int | None
    reserve_bytes: int = 0
    record_folder: str = ''
    units: tuple[str, ...] = ()
    settle: Settle | None = None  # None: all or nothing


ALL = Need(None, 0)


def _env_int(env: Mapping[str, str], name: str) -> int | None:
    try:
        return int(str(env.get(name, '')).strip())
    except ValueError:
        return None


def machine_threads(cpu_max: Path = CPU_MAX) -> int:
    """CPU threads this process may use, capped by a cgroup quota when one is set."""
    counter = getattr(os, 'process_cpu_count', None)
    threads = (counter() if callable(counter) else None) or testing_budget.usable_cpus()
    try:
        parts = cpu_max.read_text().split()
        if len(parts) == 2 and parts[0] != 'max':
            quota, period = int(parts[0]), int(parts[1])
            if quota > 0 and period > 0:
                threads = min(threads, max(quota // period, 1))
    except (OSError, ValueError):
        pass
    return max(threads, 1)


def workers_per_slot(env: Mapping[str, str]) -> int:
    value = _env_int(env, ENV_WORKERS)
    return value if value is not None and value >= 1 else WORKERS


def slot_count(env: Mapping[str, str], threads: int) -> int:
    """Slots the threads hold after the reserve: (threads - reserve) // workers per slot, at least one; ENV_SLOTS
    asks for a number up to that, else at most MAX_DEFAULT_SLOTS."""
    reserve = _env_int(env, ENV_RESERVE)
    reserve = reserve if reserve is not None and reserve >= 1 else threads // 2
    formula = max(1, (threads - reserve) // workers_per_slot(env))
    asked = _env_int(env, ENV_SLOTS)
    return min(max(asked, 1), formula) if asked is not None else min(MAX_DEFAULT_SLOTS, formula)


def unit_need(command: Sequence[str], env: Mapping[str, str]) -> int:
    """Slots one unit takes: the workers its pytest -n starts, per slot; a command without -n takes one."""
    asked = testing_budget.workers_asked(command)
    return max(1, math.ceil((asked or 0) / workers_per_slot(env)))


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _eligible(record: Mapping[str, Any], unit: str) -> bool:
    peak = _int(record.get('peak_rss_bytes'))
    return (record.get('kind') == 'run' and record.get('target') == unit and record.get('passed') is True
            and not record.get('reused') and not record.get('files')  # narrowed: part of the target's memory
            and record.get('reason') != 'all skipped'
            and peak is not None and peak > 0
            and record.get('peak_scope', testing_peak.PEAK_SCOPE) == testing_peak.PEAK_SCOPE)


def whole_runs(records: Iterable[Mapping[str, Any]], unit: str) -> int:
    """How many run lines can stand for the unit's memory."""
    return sum(_eligible(record, unit) for record in records)


def _asked_peak(record: Mapping[str, Any], most_workers: int | None = None) -> float:
    """A tree peak from a run with fewer workers than asked, scaled back to the asked workers."""
    peak = float(record['peak_rss_bytes'])
    workers = record.get('workers')
    if testing_peak.PEAK_SCOPE == 'tree' and isinstance(workers, Mapping):
        asked, used = _int(workers.get('asked')), _int(workers.get('used'))
        if asked is not None and used is not None:
            if most_workers is not None:
                asked = max(min(asked, most_workers), used)  # never down: half the workers take over half the memory
            return peak * asked / max(used, 1)
    return peak


def _set_aside(peaks: Sequence[float]) -> float:
    """What a unit of KNOWN_PEAKS or more peaks (oldest first) sets aside. One outlier does not decide once a run
    after it was normal; a second brings the high figure back, and peaks that vary keep the distance from the middle
    one to the largest as their margin."""
    kept = sorted(peaks)
    if kept[-1] > LONE_PEAK * kept[-2] and peaks[-1] != kept[-1]:
        kept.pop()
    top = kept[-1]
    return min(top + max(PEAK_MARGIN * top, top - statistics.median(kept)), RESERVE_FACTOR * top)


def _peaks(records: Iterable[Mapping[str, Any]], unit: str, asked: int | None, most_workers: int | None) -> list[float]:
    """The unit's last PEAK_HISTORY peaks, oldest first: passed, not reused run lines measured this machine's way. A
    'largest' peak is one process: counted once per worker plus the runner itself. A narrowed or failed run since the
    oldest of them says only that the unit takes at least so much: it joins KNOWN_PEAKS or more of them where that is
    near their top, an odd one of their own left out."""
    times = (asked or 0) + 1 if testing_peak.PEAK_SCOPE == 'largest' else 1
    whole: list[tuple[int, float]] = []
    parts: list[tuple[int, float]] = []
    for at, record in enumerate(records):
        if _eligible(record, unit):
            whole.append((at, _asked_peak(record, most_workers) * times))
        elif _eligible({**record, 'passed': True, 'files': None}, unit):
            parts.append((at, float(record['peak_rss_bytes']) * times))
    whole = whole[-PEAK_HISTORY:]
    sizes = [peak for _, peak in whole]
    if len(whole) < KNOWN_PEAKS:
        return sizes
    top, second = max(sizes), sorted(sizes)[-2]
    near = max((second if top > LONE_PEAK * second else top) / LONE_PEAK, statistics.median(sizes) * LONE_PEAK)
    joined = [part for part in parts if part[0] > whole[0][0] and part[1] > near][-PEAK_HISTORY:]
    return [peak for _, peak in sorted(whole + joined)]


def _peaks_known(peaks: Sequence[float], asked: int | None) -> bool:
    """Whether they stand for the unit's memory: not one process of a command that hides how many it starts."""
    return len(peaks) >= KNOWN_PEAKS and (testing_peak.PEAK_SCOPE == 'tree' or asked is not None)


def unit_reserve(records: Iterable[Mapping[str, Any]], unit: str, command: Sequence[str],
                 most_workers: int | None = None) -> int:
    """Bytes of memory one unit reserves, from its recorded peaks; at least a share per asked worker, a small one once
    KNOWN_PEAKS are on record. most_workers: the worker cap it starts with."""
    asked = testing_budget.workers_asked(command)
    if asked is not None and most_workers is not None:
        asked = min(asked, most_workers)
    peaks = _peaks(records, unit, asked, most_workers)
    if _peaks_known(peaks, asked):
        return int(max(_set_aside(peaks), max(asked or 1, 1) * testing_budget.LEAST_WORKER_GIB * testing_budget.GIB))
    least = testing_budget.workers_gib(asked or 1) * testing_budget.GIB
    return int(max(least, RESERVE_FACTOR * max(peaks, default=0)))


def unit_share(records: Iterable[Mapping[str, Any]], unit: str, command: Sequence[str], lone: bool
               ) -> testing_budget.Share:
    """What the busy gate counts per pytest worker of the unit: the standard share until KNOWN_PEAKS are on record, and
    never more than it (no unit waits that went before). On the smaller floor a unit of one worker, nothing beside it
    (`lone`), counts its largest peak, an outlier too; any other the standard share."""
    asked = testing_budget.workers_asked(command)
    peaks, workers = _peaks(records, unit, asked, None), max(asked or 1, 1)
    if not _peaks_known(peaks, asked):
        return testing_budget.Share()
    most, least = testing_budget.PER_WORKER_GIB, testing_budget.LEAST_WORKER_GIB
    each, single = (max(min(size / workers / testing_budget.GIB, most), least)
                    for size in (_set_aside(peaks), max(peaks)))
    return testing_budget.Share(each, single if lone and workers == 1 else most)


def known_peak(records: Iterable[Mapping[str, Any]], unit: str) -> int | None:
    """The largest peak of the unit's last PEAK_HISTORY eligible run lines, bytes; None when none is known."""
    eligible = [record for record in records if _eligible(record, unit)][-PEAK_HISTORY:]
    return int(max(_asked_peak(record) for record in eligible)) if eligible else None


def shared_units(one: Collection[str], other: Collection[str]) -> list[str]:
    """The units two runs of one project both run. 'full' (the tier as one command) runs what every target runs."""
    if 'full' in one or 'full' in other:
        return sorted(set(other if 'full' in one else one))
    return sorted(set(one) & set(other))


def _full_command_known(records: Sequence[Mapping[str, Any]]) -> bool:
    """Whether a one-command full tier's memory is on record. Only a tree peak counts: the largest single process says
    nothing of how many the command starts."""
    return testing_peak.PEAK_SCOPE == 'tree' and sum(_eligible(r, 'full') for r in records) >= KNOWN_FULL_RUNS


def run_need(units: Iterable[tuple[str, Sequence[str]]], records: Sequence[Mapping[str, Any]],
             env: Mapping[str, str], full: bool, record_folder: str = '', pack: bool = False) -> Need:
    """A run's need from the units it will run: one that packs its units into lanes (`pack`) takes the slots all its
    units need at once (their sum; its full tier every normal slot); else the largest unit's slots, a full tier too:
    more would stand empty. A full tier that is a single command ('full') takes every slot until its own runs have
    shown its memory. The reserve: the largest unit's, of every unit going at once when packing. Settles for the
    largest unit's slots: one waiting for every slot holds a free one empty."""
    chosen = list(units)
    names = tuple(name for name, _ in chosen)
    if not chosen:
        return Need(1, int(testing_budget.workers_gib(1) * testing_budget.GIB), record_folder, ())
    reserves = sorted((unit_reserve(records, name, command) for name, command in chosen), reverse=True)
    needs = [unit_need(command, env) for _, command in chosen]
    known = 'full' not in names or _full_command_known(records)
    every = full and (pack or not known)
    slots = None if every else sum(needs) if pack else max(needs)
    most = slot_count(env, machine_threads())
    at_once = min(sum(needs), most) if pack else 1
    reserve = sum(reserves[:at_once])
    asked = most if every else min(sum(needs), most) if pack else max(needs)
    least = max(needs)
    settle = Settle(least, sum(reserves[:least if pack else 1])) if least < asked and known else None
    return Need(slots, reserve, record_folder, names, settle)


MEMORY_UNKNOWN = 'memory unknown: no overlap'


def memory_short(own: int, others: Iterable[int],
                 memory: Callable[[], testing_budget.Memory | None] | None = None, in_use: int = 0) -> str | None:
    """None when the busy gate's room holds this run's reserve and every other holder's; else why not. in_use: bytes
    the others hold now (out of free memory already, yet inside their reserves): added back to the room. Memory
    unreadable: never overlap."""
    found = (memory or testing_budget.read_memory)()
    if found is None:
        return MEMORY_UNKNOWN
    held = list(others)
    lone = not held and own <= testing_budget.SINGLE_RUN_BYTES  # one small run: the smaller floor, as the busy gate's
    room = testing_budget.room_gib(found, testing_budget.SINGLE_FLOOR_GIB if lone else testing_budget.FLOOR_GIB) \
        + in_use / testing_budget.GIB  # single worker
    needed = (own + sum(held)) / testing_budget.GIB
    return None if room >= needed else f'memory {room:.1f} GiB room < {needed:.1f} GiB needed'
