"""Small lanes: two extra slots (testing_turn.SHORT_SLOTS) for a run expected to end within SHORT_SECONDS, a full tier
too, without the queue. What asks for more (a unit above SHORT_PEAK_GIB) tries once, then queues. There: one unit at a
time, pytest -n at most SHORT_WORKERS where the command shows one, a short run's unit stopped after
LANE_TIMEOUT_SECONDS. A longer queued run: small_need. Never a nested run or a behind pass."""
from __future__ import annotations

import dataclasses
import os
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import testing_budget
import testing_slots
import testing_turn
from testing_give_back import clear_short_wait, mark_short_wait
from testing_queue import POLL_SECONDS, Queue
from testing_records import BEHIND_ENV, SLOWER_HISTORY
from testing_slots import Need
from testing_waits import record_wait

SHORT_SECONDS = 180     # a run expected to take at most this long may use the short lane
SHORT_PEAK_GIB = 2      # a unit's recorded peak above this: one try, then the queue
LANE_TIMEOUT_SECONDS = 4 * SHORT_SECONDS
SHORT_WORKERS = 2       # both lanes together: one normal slot's workers


def short_seconds(config: Any, records: Sequence[Mapping[str, Any]], plan: Any, units: Sequence[str], hooks: Any,
                  env: Mapping[str, str] = os.environ,
                  commands: Mapping[str, Sequence[str]] | None = None) -> float | None:
    """The run's expected seconds when it qualifies for the short lane; else None. `commands`: each unit's argv, for
    what the worker cap adds to a full tier used to every slot."""
    if env.get(BEHIND_ENV) or testing_turn.nested(env) or not units:
        return None
    total = 0.0
    for unit in units:
        seconds = hooks._unit_expected(records, plan, unit)
        if seconds is None:
            seconds = None if unit == 'full' else config.target(unit).budget_seconds or None
        if seconds is None:
            return None
        if plan.full and commands is not None:
            seconds *= max((testing_budget.workers_asked(commands[unit]) or 0) / SHORT_WORKERS, 1)
        if unit not in plan.narrowed:
            seconds = max(seconds, _slowest_in_lane(records, unit))
        total += seconds
    return total if total <= SHORT_SECONDS else None


def _slowest_in_lane(records: Sequence[Mapping[str, Any]], unit: str) -> float:
    """The unit's longest lane run among its last SLOWER_HISTORY whole runs, 0 without one: a capped or stopped lane
    run never reaches its median, so a unit that outgrew the lane would keep taking it. Later runs push it out."""
    recent = [record for record in records if record.get('kind') == 'run' and record.get('target') == unit
              and not record.get('reused') and not record.get('files')][-SLOWER_HISTORY:]
    return max((float(record.get('seconds') or 0) for record in recent
                if record.get('lane') and (record.get('passed') or record.get('reason') == 'timeout')), default=0.0)


def waits_for_lane(records: Sequence[Mapping[str, Any]], plan: Any, units: Sequence[str]) -> bool:
    """Whether the run stays with the lane until it is free (take); else one try, then the queue (try_once)."""
    return not plan.full and all((testing_slots.known_peak(records, unit) or 0) <= SHORT_PEAK_GIB * testing_budget.GIB
                                 for unit in units)


def try_once(turn: testing_turn.Turn, project: Path | str, expected: float, need: Need, in_lane: Need, full: bool,
             env: Mapping[str, str] = os.environ) -> bool:
    """One try, no wait: a full tier's normal slots when nobody waits for them, else the lane. False: queue."""
    try:
        where = testing_turn.folder(env)
        whole = dataclasses.replace(need, settle=None)  # one slot of two is no better than the lane
        wide = full and not _tickets_waiting(where, turn.key) and turn.try_take(where, project, expected, whole) is None
        if wide:
            turn.need = need  # with what it may give back
        if not wide and turn.try_short(where, project, expected, in_lane) is not None:
            return False
    except (OSError, RuntimeError):  # RuntimeError: no home folder; the queue says what it cannot do
        return False
    turn.drop_reservation()
    return True


def timeout(turn: Any, seconds: float) -> float:
    """A unit's time limit: in the lane never above LANE_TIMEOUT_SECONDS, or one hang shuts every short run out."""
    return min(seconds, LANE_TIMEOUT_SECONDS) if getattr(turn, 'lane', '') == 'short' else seconds


def lane_need(units: Sequence[tuple[str, Sequence[str]]], records: Sequence[Mapping[str, Any]],
              record_folder: str) -> Need:
    """The run's need there: one slot, its largest unit's memory at the lane's worker cap."""
    reserve = max((testing_slots.unit_reserve(records, name, command, most_workers=SHORT_WORKERS)
                   for name, command in units), default=0)
    return Need(1, reserve, record_folder, tuple(name for name, _ in units))


def small_need(units: Sequence[tuple[str, Sequence[str]]], records: Sequence[Mapping[str, Any]], need: Need,
               packs: bool, env: Mapping[str, str] = os.environ) -> Need | None:
    """A long run's need there when it is as fast there; None: normal slots only. `need`: its need of those."""
    if packs or need.slots is None or env.get(BEHIND_ENV):
        return None
    for name, command in units:
        peak = testing_slots.known_peak(records, name)
        if peak is None or peak > SHORT_PEAK_GIB * testing_budget.GIB \
                or (testing_budget.workers_asked(command) or 0) > SHORT_WORKERS:
            return None
    return lane_need(units, records, need.record_folder)


def _tickets_waiting(where: Path, own_key: str = '') -> bool:
    """A queued run or a reserved place (another worktree's) waits for the normal slots: a short run never takes one
    before it."""
    try:
        queue = Queue(where)
        now = queue.now_ns()
        return any(ticket.key != own_key and queue.blocking(ticket, now) for ticket in queue.listing())
    except OSError:
        return False


def take(turn: testing_turn.Turn, project: Path | str, expected: float, note: Callable[[str], None], need: Need,
         env: Mapping[str, str] = os.environ, clock: Callable[[], float] = time.monotonic,
         sleep: Callable[[float], None] = time.sleep, in_lane: Need | None = None) -> str | None:
    """A small lane's slot (its need there: `in_lane`, else `need`), else a free normal slot when no ticket waits;
    polled up to wait_limit. None: go ahead; else who holds them (the caller pauses, exit 75)."""
    limit = testing_turn.wait_limit(expected, may_overlap=True) if turn.queue_limit is None else turn.queue_limit
    started, started_ns, told, got = clock(), time.time_ns(), False, False
    turn.waited_for = {}
    where, marked = None, False
    slots = (need.settle or need).slots  # the fewest it can start on
    try:
        where = testing_turn.folder(env)
        while True:
            holder = turn.try_short(where, project, expected, in_lane or need)
            memory, refused, for_a_slot = turn.memory_gated, turn.refused, False
            if holder is not None and not _tickets_waiting(where, turn.key):
                holder = None if turn.try_take(where, project, expected, need) is None else holder
                for_a_slot = slots == 1 and turn.refused == 'slots' and refused != 'unit'
                if not turn.memory_gated:  # memory names the pause, whichever try it refused; else the lane's reason
                    turn.memory_gated, turn.refused = memory, refused
            if holder is None:
                turn.waited_s, got = clock() - started, True
                turn.drop_reservation()
                return None
            left = limit - (clock() - started)
            if left <= 0:
                note(f'test turn {testing_turn.wait_note(limit, expected, True)}')
                return holder
            if not told:
                note(f'small lanes: waiting for another test run ({holder}), up to {limit:.0f} s')
                told = True
            if for_a_slot:
                mark_short_wait(where, need)
            elif marked:
                clear_short_wait(where)
            marked = for_a_slot
            turn.nap(min(POLL_SECONDS, left), sleep)
    except (OSError, RuntimeError) as err:  # RuntimeError: no home folder
        got = True
        note(f'cannot take the test turn ({err}): running without waiting for other runs')
        return None
    finally:
        if marked and where is not None:
            clear_short_wait(where)
        record_wait(turn.records, started_ns, clock() - started, got, turn.waited_for, in_lane or need, 'short')


def capped(gate: testing_budget.Gate, command: Sequence[str] = (), most: int = SHORT_WORKERS) -> testing_budget.Gate:
    """A short-lane unit's gate: pytest -n at most `most` (recorded as fewer workers: no timing baseline). A go gate
    (asked None) reads the -n from the unit's command."""
    if gate.asked is None and gate.workers is None:
        gate = dataclasses.replace(gate, asked=testing_budget.workers_asked(command))
    if gate.pause is not None or not gate.asked or gate.asked <= most:
        return gate
    if gate.workers is not None and gate.workers <= most:
        return gate
    return dataclasses.replace(gate, workers=most, why=f'{gate.why}, short lane' if gate.why else 'short lane')
