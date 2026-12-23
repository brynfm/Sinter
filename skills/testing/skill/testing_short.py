"""Short lane: a targeted run expected to end soon (every unit's seconds known, sum <= SHORT_SECONDS, recorded peak
memory <= SHORT_PEAK_GIB where known) takes one extra slot (testing_turn.SHORT_SLOT) without the queue, so a few
minutes of tests never wait behind a long run. Busy gate and memory check still apply; pytest -n capped at
SHORT_WORKERS; a run of two or more units goes up to SHORT_LANES of them side by side when the map opts
in. The full tier, nested runs and behind passes never use it."""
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
from testing_queue import POLL_SECONDS, Queue
from testing_records import BEHIND_ENV
from testing_slots import Need
from testing_waits import record_wait

SHORT_SECONDS = 180     # a run expected to take at most this long may use the short lane
SHORT_PEAK_GIB = 2      # ... when no unit's recorded peak memory is above this
SHORT_WORKERS = 2       # pytest workers in the lane: it runs beside full runs
SHORT_LANES = 2         # units a packing run goes side by side in the lane (SHORT_LANES x SHORT_WORKERS = one slot's workers)


def short_seconds(config: Any, records: Sequence[Mapping[str, Any]], plan: Any, units: Sequence[str], hooks: Any,
                  env: Mapping[str, str] = os.environ) -> float | None:
    """The run's expected seconds when it qualifies for the short lane; else None."""
    if plan.full or env.get(BEHIND_ENV) or testing_turn.nested(env) or not units:
        return None
    total = 0.0
    for unit in units:
        seconds = hooks._unit_expected(records, plan, unit)
        if seconds is None:
            seconds = config.target(unit).budget_seconds or None
        if seconds is None:
            return None
        peak = testing_slots.known_peak(records, unit)
        if peak is not None and peak > SHORT_PEAK_GIB * testing_budget.GIB:
            return None
        total += seconds
    return total if total <= SHORT_SECONDS else None


def lane_need(units: Sequence[tuple[str, Sequence[str]]], records: Sequence[Mapping[str, Any]], record_folder: str,
              packs: bool) -> Need:
    """The run's need in the lane: one slot, and the memory of the units it has going at once, each at the lane's
    worker cap."""
    reserves = sorted((testing_slots.unit_reserve(records, name, command, floor=False, most_workers=SHORT_WORKERS)
                       for name, command in units), reverse=True)
    return Need(1, sum(reserves[:SHORT_LANES if packs else 1]), record_folder, tuple(name for name, _ in units))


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
    """The short lane's slot (its need there: `in_lane`, else `need`), else a free normal slot when no ticket waits;
    polled up to wait_limit. None: go ahead; else who holds them (the caller pauses, exit 75)."""
    limit = testing_turn.wait_limit(expected, may_overlap=True) if turn.queue_limit is None else turn.queue_limit
    started, started_ns, told, got = clock(), time.time_ns(), False, False
    turn.waited_for = {}
    try:
        where = testing_turn.folder(env)
        while True:
            holder = turn.try_short(where, project, expected, in_lane or need)
            memory, refused = turn.memory_gated, turn.refused
            if holder is not None and not _tickets_waiting(where, turn.key):
                holder = None if turn.try_take(where, project, expected, need) is None else holder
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
                note(f'short lane: waiting for another test run ({holder}), up to {limit:.0f} s')
                told = True
            turn.nap(min(POLL_SECONDS, left), sleep)
    except (OSError, RuntimeError) as err:  # RuntimeError: no home folder
        got = True
        note(f'cannot take the test turn ({err}): running without waiting for other runs')
        return None
    finally:
        record_wait(turn.records, started_ns, clock() - started, got, turn.waited_for, in_lane or need, 'short')


def capped(gate: testing_budget.Gate, command: Sequence[str] = ()) -> testing_budget.Gate:
    """A short-lane unit's gate: pytest -n at most SHORT_WORKERS (recorded as fewer workers: no timing baseline). A go
    gate (asked None) reads the -n from the unit's command."""
    if gate.asked is None and gate.workers is None:
        gate = dataclasses.replace(gate, asked=testing_budget.workers_asked(command))
    if gate.pause is not None or not gate.asked or gate.asked <= SHORT_WORKERS:
        return gate
    if gate.workers is not None and gate.workers <= SHORT_WORKERS:
        return gate
    return dataclasses.replace(gate, workers=SHORT_WORKERS, why=f'{gate.why}, short lane' if gate.why else 'short lane')
