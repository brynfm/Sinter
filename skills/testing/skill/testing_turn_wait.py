"""`testing.py turn --wait`: waits in the foreground for this worktree's place in the test queue (testing_turn.py), runs
nothing and leaves the place as a reservation for the real run."""
from __future__ import annotations

import argparse
import os
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any

from testing_aside import steps_aside
from testing_queue import CALL_LIMIT_SECONDS, POLL_SECONDS, RESERVE_S, Queue
from testing_turn import CALL_MARGIN_SECONDS, Turn, _nested, _slot_count, folder, worktree_key
from testing_waits import record_wait


def wait_turn(env: Mapping[str, str], key: str, project: Path | str, say: Callable[[str], None],
              clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
              now_ns: Callable[[], int] = time.time_ns, records: Path | None = None) -> int:
    """`turn --wait`: a present ticket in first-come order, for a flat CALL_LIMIT_SECONDS - CALL_MARGIN_SECONDS. 0: head
    and the ticket's need fits now (a reservation keeps its run's need; a fresh ticket needs every slot), by the same
    try as the real run, every lock let go at once: the ticket stays, touched now, for the real run to adopt by key
    within RESERVE_S (newcomers yield to it meanwhile). 75: still waiting, the ticket kept, the line naming what it
    waits for. One line; no tests run, no run record; a wait of a second or more leaves a
    line in `records` (testing_waits)."""
    try:
        where = folder(env)
        if _nested(env, where):
            say('turn --wait: started by the run that holds the turn: go ahead')
            return 0
        queue = Queue(where, now_ns, sleep)
        ticket = queue.join(key, 0.0)  # need None: an adopted reservation keeps its run's need
    except (OSError, RuntimeError) as err:  # RuntimeError: no home folder
        say(f'turn --wait: test turn queue unavailable ({err}): go ahead, unqueued')
        return 0
    with suppress(OSError):
        queue.clean(now_ns())  # litter of runs long gone
    need = ticket.need()
    slots, limit, started = _slot_count(env), CALL_LIMIT_SECONDS - CALL_MARGIN_SECONDS, clock()
    started_ns, code, probe = now_ns(), None, Turn()
    try:
        while True:
            head, place, count = queue.order(ticket, steps_aside(where, ticket, slots))
            waited, holder, probe.refused = clock() - started, '', 'order'
            if head is ticket:
                try:
                    holder = probe._try_slots(where, project, 0.0, need, slots, keep=False)
                except OSError:  # the slots cannot lock here: the real run goes on unqueued
                    holder = None
            if holder is None:
                queue.leave(ticket, keep=True, now=now_ns())
                say(f'turn --wait: place {place} of {count}, waited {waited:.0f} s: free, run now (this worktree '
                    f'keeps the place {RESERVE_S} s)')
                code = 0
                return code
            if waited >= limit:
                ahead = f'held ({holder})' if head is ticket else f'{place - 1} queued ahead'
                say(f'turn --wait: place {place} of {count}, waited {waited:.0f} s: PAUSED, {ahead}; the place is kept')
                code = 75
                return code
            probe.nap(min(POLL_SECONDS, limit - waited), sleep)
            queue.refresh(ticket)
    finally:
        queue.leave(ticket, keep=True, now=now_ns())  # timeout or interruption: a reservation; no-op once left
        record_wait(records, started_ns, clock() - started, code == 0, probe.waited_for, need)


def add_parser(commands: Any) -> None:
    turn = commands.add_parser('turn', help="the machine's test turn, first-come; runs no tests, writes no run record")
    turn.add_argument('--wait', action='store_true', required=True,
                      help=f"wait in the foreground (tool timeout {CALL_LIMIT_SECONDS} s) for this worktree's place; "
                           'exit 0: run at once, 75: still held, the place kept')


def command(args: argparse.Namespace) -> int:
    import testing  # noqa: PLC0415  testing.py imports this module: imported when called, never at load
    root = testing.repo_root(Path.cwd()) or Path.cwd()
    return wait_turn(os.environ, worktree_key(root), testing.main_root(root), print,
                     records=testing.record_dir(root, os.environ))
