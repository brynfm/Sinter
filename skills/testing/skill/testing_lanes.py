"""Lanes: the full tier's units side by side, as many at once as the run's slots hold. The scheduler (pure) and
run_units, the one entry every run's units go through: lanes 1 = the serial loop (one unit at a time, plan order),
else _Lanes."""
from __future__ import annotations

import dataclasses
import os
import queue
import signal
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import testing_budget
import testing_copies
import testing_give_back
import testing_peak
import testing_peak_reset
import testing_short
import testing_slots
import testing_turn
from testing_launch import PAUSED_EXIT, Outcome, Running, kill_tree
from testing_queue import POLL_SECONDS
from testing_records import now_utc

RESULT_POLL_SECONDS = 0.5  # the main thread's wait for a unit's end, in steps: Ctrl+C lands within one (Windows)
JOIN_SECONDS = 30          # after an interrupt or error: the longest wait for every worker thread, all together


@dataclass(frozen=True)
class Unit:
    """One unit to schedule: the lanes it takes (testing_slots.unit_need), its expected seconds (None = no record
    yet), whether it runs with no other unit, and its memory reserve (unit_reserve)."""
    name: str
    lanes: int
    expected: float | None
    alone: bool
    reserve_bytes: int


def lane_count(side_by_side: bool, held: int, slot_count: int) -> int:
    """Units a run may have going at once: the slots it holds, capped by the machine's slot count; 1 when the map
    did not opt in."""
    return max(1, min(held, slot_count)) if side_by_side else 1


def run_lanes(config: Any, full: bool, startable: int, turn: Any) -> int:
    """Units a run has going at once: lane_count; a small lane is one slot, so one at a time."""
    return lane_count(packs_lanes(config, full, startable), len(turn.descriptors), turn.slot_count)


def packs_lanes(config: Any, full: bool, unit_count: int) -> bool:
    """One queue that finishes each run fast: the full tier, and a targeted run of two or more units, go side by
    side when the map opts in (full.side_by_side). Units share the slots the run holds, by memory."""
    return bool(config.full.side_by_side) and (full or unit_count > 1)


def ordered(units: Sequence[Unit]) -> list[Unit]:
    """Lanes order: units that may share first, unknown expected first (learn them early), then longest first; alone
    units last, the same way. Stable among equals."""
    return sorted(units, key=lambda each: (each.alone, each.expected is not None, -(each.expected or 0)))


def next_start(waiting: Sequence[Unit], running: Sequence[Unit], lanes: int,
               fits_memory: Callable[[Unit], bool]) -> Unit | None:
    """The waiting unit to start now, or None to wait for one to end. Idle with units waiting -> always the first,
    no memory question (as a serial run). Else the first that fits the free lanes (need capped at `lanes`) and
    memory; an alone unit only when idle, nothing beside a running alone unit."""
    if not waiting:
        return None
    if not running:
        return waiting[0]
    if lanes <= 1 or any(each.alone for each in running):
        return None
    free = lanes - sum(min(each.lanes, lanes) for each in running)
    for candidate in waiting:
        if not candidate.alone and min(candidate.lanes, lanes) <= free and fits_memory(candidate):
            return candidate
    return None


def packed_seconds(units: Sequence[Unit], lanes: int) -> float:
    """Greedy estimate of the wall seconds `units` take in `lanes` (memory assumed to fit); unknown expected = 0."""
    waiting = ordered(units) if lanes > 1 else list(units)
    running: list[tuple[float, Unit]] = []
    now = 0.0
    while waiting:
        chosen = next_start(waiting, [each for _, each in running], lanes, lambda _unit: True)
        if chosen is None:
            now = min(end for end, _ in running)
            running = [(end, each) for end, each in running if end > now]
            continue
        waiting.remove(chosen)
        running.append((now + (chosen.expected or 0.0), chosen))
    return max([now] + [end for end, _ in running])


@dataclass
class LaneContext:
    """What the unit loop reads from the run. hooks: the testing module, read at call time (tests patch it)."""
    config: Any
    root: Path
    folder: Path
    work: Path
    records: Sequence[Mapping[str, Any]]
    plan: Any
    turn: Any
    report: Any
    args: Any
    cannot: Mapping[str, str]
    gates: dict[str, testing_budget.Gate]
    recordable: bool
    lanes: int
    hooks: Any


@dataclass
class Ran:
    """What the loop did. started: every unit given an outcome, CANNOT RUN included, plan order (the record and a
    pause read it). paused: (note, unit, reason) to stop on; None: ran to the end or stopped at a second timeout."""
    outcomes: dict[str, Outcome] = field(default_factory=dict)
    side_units: dict[str, list[str]] = field(default_factory=dict)
    started: list[str] = field(default_factory=list)
    paused: tuple[str, str, str] | None = None
    wall_seconds: float = 0.0
    first_cpu_percent: float | None = None
    lanes: int = 1


def side_fields(ran: Ran | None, unit: str) -> dict[str, Any]:
    """A unit line's fields from running beside own units: `beside` (plan order); no peak where it is read per child
    process ('largest': RUSAGE_CHILDREN mixes the units). {} when it ran with none beside it. The full line: `lanes`
    when any unit ran beside another (its seconds are then the wall clock, else the sum)."""
    if unit == 'full':
        return {'lanes': ran.lanes} if ran is not None and ran.side_units else {}
    names = ran.side_units.get(unit) if ran is not None else None
    if not names:
        return {}
    return {'beside': names, **({'peak_rss_bytes': None} if testing_peak.PEAK_SCOPE == 'largest' else {})}


def tier_timing(ran: Ran | None, tier: Sequence[Outcome]) -> tuple[float, datetime, float | None]:
    """The full line's seconds, start and CPU reading. Any unit beside another: the wall clock, the earliest start and
    the reading taken before the first unit (later ones read own load); else the sum and the first unit's."""
    if ran is not None and ran.side_units:
        return ran.wall_seconds, min((o.started for o in tier), default=now_utc()), ran.first_cpu_percent
    return (round(sum(o.seconds for o in tier), 3), tier[0].started if tier else now_utc(),
            tier[0].cpu_percent if tier else None)


def is_alone(config: Any, unit: str) -> bool:
    return unit != 'full' and config.target(unit).alone


def own_peaks(config: Any, records: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The run lines whose memory still counts: not a full command that was changed since, nor a peak whose cause was
    fixed (testing_peak_reset)."""
    return [record for record in testing_peak_reset.counting(records)
            if record.get('target') != 'full' or record.get('config') == config.hashes['full']]


def worker_share(ctx: LaneContext, unit: str, argv: Sequence[str], lone: bool) -> testing_budget.Share:
    return testing_slots.unit_share(own_peaks(ctx.config, ctx.records), unit, argv, lone)


def lane_units(ctx: LaneContext, to_run: Sequence[str]) -> list[Unit]:
    """The units a lanes run starts (CANNOT RUN left out), in start order (ordered)."""
    units, peaks = [], own_peaks(ctx.config, ctx.records)
    for name in (name for name in to_run if name not in ctx.cannot):
        argv, junit = ctx.hooks._unit_command(ctx.config, name, ctx.plan, ctx.root)
        resolved = ctx.hooks.resolve_argv(argv, os.environ, Path('junit.xml') if junit else None, ctx.root,
                                          Path('basetemp'))
        command = resolved[0] if resolved is not None else argv
        most = testing_short.SHORT_WORKERS if getattr(ctx.turn, 'lane', '') == 'short' else None
        reserve = testing_slots.unit_reserve(peaks, name, command, most_workers=most)
        units.append(Unit(name, testing_slots.unit_need(command, os.environ),
                          ctx.hooks._unit_expected(ctx.records, ctx.plan, name),
                          is_alone(ctx.config, name), reserve))
    return ordered(units)


def first_unit(ctx: LaneContext, to_run: Sequence[str]) -> str | None:
    """The first unit run_units starts: a pre-asked gate belongs to it."""
    if ctx.lanes > 1:
        return next((unit.name for unit in lane_units(ctx, to_run)), None)
    return next((unit for unit in to_run if unit not in ctx.cannot), None)


def turn_or_holder(turn: Any, config: Any, root: Path, records: Sequence[Mapping[str, Any]], plan: Any,
                   report: Any, hooks: Any) -> str | None:
    """A heavy unit that can start: the machine's test slots its units need, before anything runs. None: go ahead;
    else their holder. The need comes from the -n each unit is launched with, never a degraded count. The slot
    info's expected end: the units packed into the lanes the run would get (history, else budget; unknown adds 0)."""
    heavy, units, startable = False, [], []
    for unit in (unit for unit in plan.units if unit not in plan.reused):
        argv, junit = hooks._unit_command(config, unit, plan, root)  # a narrowed target: its chosen files
        resolved = hooks.resolve_argv(argv, os.environ, Path('junit.xml') if junit else None, root, Path('basetemp'))
        if resolved is None:
            continue
        startable.append((unit, resolved[0]))
        heavy = heavy or hooks._is_heavy(config, records, unit, plan.full)
        if (seconds := hooks._unit_expected(records, plan, unit)) is None:
            seconds = config.full.budget_minutes * 60 if unit == 'full' else config.target(unit).budget_seconds
        units.append(Unit(unit, testing_slots.unit_need(resolved[0], os.environ), seconds, is_alone(config, unit), 0))
    if not heavy:
        return turn.drop_reservation()  # light: now, not at release
    packs = packs_lanes(config, plan.full, len(startable))
    alike = own_peaks(config, records)
    need = testing_slots.run_need(startable, alike, os.environ, plan.full,
                                  str(hooks.record_dir(root, os.environ)), pack=packs)
    names = [unit for unit, _ in startable]
    shown = testing_copies.turn_names(config, names, root, getattr(plan, 'target_ids', {}))
    need = dataclasses.replace(need, units=shown)
    short = testing_short.short_seconds(config, records, plan, names, hooks, commands=dict(startable))
    slots = testing_slots.slot_count(os.environ, testing_slots.machine_threads())
    if need.settle is not None:
        seconds = packed_seconds(units, lane_count(packs, need.settle.slots, slots))
        need = dataclasses.replace(need, settle=need.settle._replace(seconds=seconds))
    in_lane = dataclasses.replace(testing_short.lane_need(startable, alike, need.record_folder), units=shown)
    small = testing_short.small_need(startable, alike, need, packs)
    turn.small = small and dataclasses.replace(small, units=shown)
    expected = packed_seconds(units, lane_count(packs, slots, slots))
    if short is not None and testing_short.waits_for_lane(alike, plan, names):
        holder = testing_short.take(turn, hooks.main_root(root), short, report.note, need, in_lane=in_lane)
    elif short is not None and testing_short.try_once(turn, hooks.main_root(root), expected, need, in_lane, plan.full):
        holder = None
    else:
        holder = testing_turn.take_for(turn, hooks.main_root(root), expected, report.note, turn.key, need,
                                       plan.asked_full, turn.queue_limit)
    if holder is None and turn.settled:
        report.note(f'fewer test slots than asked, units go fewer at a time: {turn.settled}')
    return holder


def run_units(ctx: LaneContext, to_run: list[str]) -> Ran:
    """Runs the units: lanes 1 one at a time in plan order (below), else side by side (_Lanes)."""
    return _run_serial(ctx, to_run) if ctx.lanes <= 1 else _Lanes(ctx, to_run).run()


def _timeouts_stop(outcomes: Mapping[str, Outcome], unit: str, waiting: Sequence[str], turn: testing_turn.Turn,
                   note: Callable[[str], None]) -> bool:
    """`unit` just hit its time limit: whether the run starts nothing more. One is a hang or a tight limit of its own,
    and the others still give their result; a second one = a starved machine, where more units add load. In the short runs'
    lane one is enough: a run that long keeps the short ones out."""
    hit = [name for name, outcome in outcomes.items() if outcome.word == 'FAIL' and outcome.reason == 'timeout']
    stop = len(hit) > 1 or getattr(turn, 'lane', '') == 'short'
    if waiting:
        note(f'STOPPED: {", ".join(hit)} timed out; not run: {", ".join(waiting)}' if stop else
             f'{unit} timed out; the rest still run: {", ".join(waiting)}')
    return stop


def _run_serial(ctx: LaneContext, to_run: list[str]) -> Ran:
    """One at a time in plan order: gate, lock, start, wait, report. Stops at a busy gate, a held lock or exit 75
    (Ran.paused) and after a second timeout (later units not started)."""
    hooks, config, turn, report = ctx.hooks, ctx.config, ctx.turn, ctx.report
    ran, clock = Ran(), time.monotonic()
    ran_heavy = False  # a pause before the first heavy unit keeps the queue place; after it, a later run's CPU
    for index, unit in enumerate(to_run):  # never pauses or throttles this one
        if unit in ctx.cannot:
            outcome = Outcome(unit, 'CANNOT RUN', None, 0.0, now_utc(), ctx.cannot[unit])
        else:
            argv, junit = hooks._unit_command(config, unit, ctx.plan, ctx.root)  # narrowed: its chosen files
            heavy = hooks._is_heavy(config, ctx.records, unit, ctx.plan.full) and not turn.nested
            others = turn.others_held() if heavy else []
            if unit not in ctx.gates and heavy:
                ctx.gates[unit] = testing_turn.wait_for_memory(lambda: hooks._busy_gate(
                    os.environ, argv, ignore_cpu=ran_heavy and bool(others),
                    share=worker_share(ctx, unit, argv, not turn.others_held())), report.note)
                if (busy := ctx.gates[unit].pause) is not None:
                    place = '' if ran_heavy else hooks._place_kept(turn)
                    ran.paused = (f'PAUSED: the machine is busy ({busy}): {unit} waits for a free machine{place}',
                                  unit, busy)
                    break
            gate = ctx.gates.get(unit, testing_budget.GO)
            if getattr(turn, 'lane', '') == 'short':
                gate = testing_short.capped(gate, argv)
            if (fewer := gate.note(unit)) is not None:
                report.note(fewer)
            timeout = testing_short.timeout(turn, hooks._timeout(config, unit) * gate.scale)
            locked = ctx.work == ctx.folder  # no record folder, no machine-wide lock
            holder, copy = testing_copies.take(ctx, unit, timeout) if locked else (None, unit)
            if holder is not None:
                place = '' if ran_heavy else hooks._place_kept(turn)
                ran.paused = (f'PAUSED: {unit} is already running ({holder}): rerun when that run ends{place}',
                              unit, f'already running ({holder})')
                break
            turn.unit_started(unit)  # launched: overlap for others from now; with unit_ended: its line's overlap
            probe = hooks._start_cpu_probe(os.environ) if ctx.recordable else None
            try:
                found = hooks.start_command(unit, argv, ctx.root, ctx.work, timeout, junit, turn.child_env(),
                                            gate.workers, copy=copy)
                outcome = found if isinstance(found, Outcome) else found.wait()
            finally:
                if locked:
                    hooks._release_lock(ctx.folder, copy)
            turn.unit_ended(unit)  # a run that came (and maybe went) during this unit: named on its line
            ran_heavy = ran_heavy or (heavy and outcome.word != 'CANNOT RUN')  # no heavy work ran: place kept
            outcome.cpu_percent, outcome.workers = hooks._read_cpu_probe(probe), gate.record
            if outcome.word == 'CANNOT RUN':
                report.say(f'{"CANNOT RUN":<11}{unit}  ({outcome.reason})')
        ran.outcomes[unit] = outcome
        ran.started.append(unit)
        report.result(outcome, keep_log=ctx.work == ctx.folder)
        if outcome.word == 'PAUSED':  # the machine asked to wait: stop at once
            ran.paused = (f'PAUSED: {unit} exited {PAUSED_EXIT}; later targets not run', unit, f'exited {PAUSED_EXIT}')
            break
        if outcome.word == 'FAIL' and outcome.reason == 'timeout' and _timeouts_stop(
                ran.outcomes, unit, [u for u in to_run[index + 1:] if u not in ctx.cannot], turn, report.note):
            break
    ran.wall_seconds = round(time.monotonic() - clock, 3)
    return ran


@dataclass
class _Live:
    """A unit started in a lanes run, until its end is handled."""
    unit: Unit
    gate: testing_budget.Gate
    lock: str | None  # its lock's name; None: it took none
    probe: Any                                        # its own CPU probe (started idle); None: the run's first reading
    beside: set[str] = field(default_factory=set)     # own units that ran while it ran


def _wait(running: Running, results: queue.Queue, started: datetime, clock: float) -> None:
    """A worker thread's whole job: wait for the unit and post its Outcome. Any error ends its tree first and posts
    FAIL with why: the main thread never waits on a lane that died."""
    try:
        outcome = running.wait()
    except BaseException as err:
        try:
            running.kill()
        finally:
            results.put(Outcome(running.name, 'FAIL', None, round(time.monotonic() - clock, 3), started,
                                f'runner error: {err!r}'))
        return
    results.put(outcome)


def _next_result(results: queue.Queue, meanwhile: Callable[[], None] = lambda: None) -> Outcome:
    """The next unit's end. Timed gets: a plain get never wakes for Ctrl+C on Windows. `meanwhile`: run at each step."""
    while True:
        try:
            return results.get(timeout=RESULT_POLL_SECONDS)
        except queue.Empty:
            meanwhile()


class _Lanes:
    """One run of lanes > 1. The main thread owns every decision and all state: gate, memory, unit locks, turn,
    probes, starts, report, outcomes. A worker thread per unit only waits (_wait). While own units run: memory first,
    then the gate (own CPU ignored); a memory or fewer-workers answer waits for a unit to end and is asked again (never
    kept); a named program or other pause, a lock another run holds, exit 75 or a second timeout start nothing more:
    the running units finish and are reported."""

    def __init__(self, ctx: LaneContext, to_run: list[str]) -> None:
        self.ctx, self.to_run, self.ran = ctx, to_run, Ran(lanes=ctx.lanes)
        self.waiting = lane_units(ctx, to_run)
        self.live: dict[str, _Live] = {}
        self.processes: dict[str, Running] = {}
        self.locked: set[str] = set()
        self.probes: list[Any] = []
        self.threads: list[threading.Thread] = []
        self.results: queue.Queue = queue.Queue()
        self.stopped = False
        self.ran_heavy = False  # as the serial loop: a pause before any heavy unit keeps the queue place
        self.clock: float | None = None  # the first start
        self.said_unknown = False  # memory unreadable: said once
        self.asked_waiting = float('-inf')  # when the queue was last read for a run that waits (_idle_slot_back)

    def run(self) -> Ran:
        ctx, ran = self.ctx, self.ran
        try:
            for unit in self.to_run:
                if unit in ctx.cannot:
                    self._finish(Outcome(unit, 'CANNOT RUN', None, 0.0, now_utc(), ctx.cannot[unit]))
            asked = ctx.gates.get(self.waiting[0].name) if self.waiting else None  # the gate asked before the run
            if asked is not None and asked.cpu is not None:
                ran.first_cpu_percent = asked.cpu  # its reading: no second one
            elif ctx.recordable and self.waiting:  # read before any start: own units' load would hide them from judging
                probe = self._probe()
                ran.first_cpu_percent = ctx.hooks._read_cpu_probe(probe)
                self._forget(probe)
            while self.live or (self.waiting and not self.stopped):
                if not self._slot_back():
                    self._start_what_fits()
                if not self.live:
                    break
                self._finish(_next_result(self.results, self._idle_slot_back))
                while not self.results.empty():  # all that ended, before a start: two limits at once stop
                    self._finish(self.results.get())
        except BaseException:
            self._abort()
            raise
        for thread in self.threads:
            thread.join(JOIN_SECONDS)  # each has posted its outcome: ends at once
        ran.started = [unit for unit in self.to_run if unit in ran.outcomes]
        ran.wall_seconds = round(time.monotonic() - self.clock, 3) if self.clock is not None else 0.0
        return ran

    def _slot_back(self) -> bool:
        """Another run waits: this one goes down to the slots it can do with, once its running units fit them. True:
        they do not yet, so nothing new starts."""
        self.asked_waiting = time.monotonic()
        keep = testing_give_back.slots_to_keep(self.ctx.turn) if self.ctx.lanes > 1 else None
        if keep is None:
            return False
        if sum(min(entry.unit.lanes, self.ctx.lanes) for entry in self.live.values()) > keep:
            return True
        self.ctx.turn.give_back(keep)
        self.ctx.lanes = keep
        self.ctx.report.note(f'another run waits: {keep} test slot(s) kept, units go fewer at a time')
        return False

    def _idle_slot_back(self) -> None:
        """While units run: a slot none of them uses goes back without waiting for one to end."""
        if self.ctx.lanes > 1 and time.monotonic() - self.asked_waiting >= POLL_SECONDS:
            self._slot_back()

    def _start_what_fits(self) -> None:
        while not self.stopped:
            running = [entry.unit for entry in self.live.values()]
            chosen = next_start(self.waiting, running, self.ctx.lanes, self._fits)
            if chosen is None or not self._start(chosen):
                return

    def _fits(self, candidate: Unit) -> bool:
        """Candidate, running and other runs' reserves fit the room plus what the running units hold now (each up to
        its reserve: free memory already leaves it out). Memory unreadable: said once, then one at a time."""
        free = testing_budget.read_memory()  # before what the runs hold: one ending in between counts as held
        reserves = [entry.unit.reserve_bytes for entry in self.live.values()] + self.ctx.turn.others_reserves()
        in_use = sum(min(testing_peak.rss_now(self.processes[name].proc), entry.unit.reserve_bytes)
                     for name, entry in self.live.items() if name in self.processes)
        short = testing_slots.memory_short(candidate.reserve_bytes, reserves, lambda: free, in_use=in_use)
        if short == testing_slots.MEMORY_UNKNOWN and not self.said_unknown:
            self.said_unknown = True
            self.ctx.report.note(f'NOTE: {short}: no free memory reading on this machine, units run one at a time')
        return short is None

    def _start(self, chosen: Unit) -> bool:
        """Starts `chosen`. False: wait for a unit to end (the gate's answer), or stopped."""
        ctx, hooks, turn, unit = self.ctx, self.ctx.hooks, self.ctx.turn, chosen.name
        argv, junit = hooks._unit_command(ctx.config, unit, ctx.plan, ctx.root)
        heavy = hooks._is_heavy(ctx.config, ctx.records, unit, ctx.plan.full) and not turn.nested
        gate = ctx.gates.get(unit)
        if gate is None and heavy:
            ignore_cpu = bool(self.live) or (self.ran_heavy and bool(turn.others_held()))
            ask = lambda: hooks._busy_gate(  # noqa: E731
                os.environ, argv, ignore_cpu=ignore_cpu,
                share=worker_share(ctx, unit, argv, not self.live and not turn.others_held()))
            gate = ask() if self.live else testing_turn.wait_for_memory(ask, ctx.report.note)
            if self.live and (gate.kind == 'memory' or (gate.pause is None and gate.workers is not None)):
                return False  # own units hold the memory: ask again when one ends
            ctx.gates[unit] = gate
            if gate.pause is not None:
                return self._stop(f'PAUSED: the machine is busy ({gate.pause}): {unit} waits for a free machine'
                                  f'{self._place()}', unit, gate.pause)
        gate = gate or testing_budget.GO
        if getattr(turn, 'lane', '') == 'short':
            gate = testing_short.capped(gate, argv)
        timeout = testing_short.timeout(turn, hooks._timeout(ctx.config, unit) * gate.scale)
        locked = ctx.work == ctx.folder  # no record folder, no machine-wide lock
        holder, copy = testing_copies.take(ctx, unit, timeout) if locked else (None, unit)
        if holder is not None:
            return self._stop(f'PAUSED: {unit} is already running ({holder}): rerun when that run ends{self._place()}',
                              unit, f'already running ({holder})')
        if locked:
            self.locked.add(copy)
        if (fewer := gate.note(unit)) is not None:
            ctx.report.note(fewer)
        self.waiting.remove(chosen)
        own_probe = ctx.recordable and not self.live and self.clock is not None  # idle, not the first: as serial
        entry = _Live(chosen, gate, copy if locked else None, self._probe() if own_probe else None)
        self.live[unit] = entry
        turn.unit_started(unit)
        started, clock = now_utc(), time.monotonic()
        self.clock = clock if self.clock is None else self.clock
        found = hooks.start_command(unit, argv, ctx.root, ctx.work, timeout, junit, turn.child_env(), gate.workers,
                                    threaded=True, copy=copy)
        if isinstance(found, Outcome):  # CANNOT RUN at start: never ran beside anything
            self._finish(found)
            return True
        self.processes[unit] = found
        for name, other in self.live.items():
            if name != unit:
                other.beside.add(unit)
                entry.beside.add(name)
                self._drop_probe(other)  # its reading would hold this unit's load: it takes the run's first
        self.ran_heavy = self.ran_heavy or heavy
        thread = threading.Thread(target=_wait, args=(found, self.results, started, clock), daemon=True,
                                  name=f'lane {unit}')
        self.threads.append(thread)
        thread.start()
        return True

    def _finish(self, outcome: Outcome) -> None:
        ctx, hooks, ran, unit = self.ctx, self.ctx.hooks, self.ran, outcome.name
        entry = self.live.pop(unit, None)
        self.processes.pop(unit, None)
        if entry is not None:
            if entry.lock is not None:
                hooks._release_lock(ctx.folder, entry.lock)
                self.locked.discard(entry.lock)
            ctx.turn.unit_ended(unit)
            if entry.probe is not None:
                outcome.cpu_percent = hooks._read_cpu_probe(entry.probe)
                self._forget(entry.probe)
            else:
                outcome.cpu_percent = ran.first_cpu_percent
            outcome.workers = entry.gate.record
            if entry.beside:
                ran.side_units[unit] = [name for name in self.to_run if name in entry.beside]
        if outcome.word == 'CANNOT RUN' and unit not in ctx.cannot:  # ctx.cannot: said before the runs
            ctx.report.say(f'{"CANNOT RUN":<11}{unit}  ({outcome.reason})')
        ran.outcomes[unit] = outcome
        ctx.report.result(outcome, keep_log=ctx.work == ctx.folder)
        if outcome.word == 'PAUSED':  # the machine asked to wait
            self._stop(f'PAUSED: {unit} exited {PAUSED_EXIT}; later targets not run', unit, f'exited {PAUSED_EXIT}')
        elif outcome.word == 'FAIL' and outcome.reason == 'timeout' and not self.stopped:
            names = {each.name for each in self.waiting}
            self.stopped = _timeouts_stop(ran.outcomes, unit, [n for n in self.to_run if n in names], ctx.turn,
                                          ctx.report.note)

    def _stop(self, note: str, unit: str, reason: str) -> bool:
        """Start nothing more; the first pause is the one recorded. False: for _start."""
        if self.ran.paused is None:
            self.ran.paused = (note, unit, reason)
        self.stopped = True
        return False

    def _place(self) -> str:
        return '' if self.ran_heavy else self.ctx.hooks._place_kept(self.ctx.turn)

    def _probe(self) -> Any:
        probe = self.ctx.hooks._start_cpu_probe(os.environ)
        if probe is not None:
            self.probes.append(probe)
        return probe

    def _forget(self, probe: Any) -> None:
        if probe in self.probes:
            self.probes.remove(probe)

    def _drop_probe(self, entry: _Live) -> None:
        if entry.probe is not None:
            if entry.probe.poll() is None:
                kill_tree(entry.probe)
            self._forget(entry.probe)
            entry.probe = None

    def _abort(self) -> None:
        """Interrupt or error on the main thread: every unit's tree and every probe ends, the workers get a time limit,
        the unit locks go; the caller re-raises. A second Ctrl+C meanwhile is ignored: it would leave children."""
        main = threading.current_thread() is threading.main_thread()
        previous = signal.signal(signal.SIGINT, signal.SIG_IGN) if main else None
        try:
            for running in list(self.processes.values()):
                running.kill()
            for probe in self.probes:
                if probe.poll() is None:
                    kill_tree(probe)
            deadline = time.monotonic() + JOIN_SECONDS
            for thread in self.threads:
                thread.join(max(0.0, deadline - time.monotonic()))
        finally:
            for lock in list(self.locked):
                self.ctx.hooks._release_lock(self.ctx.folder, lock)
            self.locked.clear()
            if main:
                signal.signal(signal.SIGINT, previous if previous is not None else signal.default_int_handler)
