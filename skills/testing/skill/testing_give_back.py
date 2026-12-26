"""A run holds several test slots only while nobody waits for one: it starts on one when another run waits, and gives
the others back at its next unit's end once one does. A run waiting for a small lane has no ticket: it leaves a mark."""
from __future__ import annotations

import json
from contextlib import suppress
from pathlib import Path

import testing_budget
import testing_peak
import testing_slots
from testing_queue import SECOND_NS, Queue, Ticket
from testing_turn import Turn, _holder_reserves, _info, _lock_free, _shared_unit, slot_indices

SHORT_WAITS = 'short-waits'  # beside the slot locks: written at each poll of a short run that one slot would help
SHORT_WAITS_SECONDS = 15


def least(need: testing_slots.Need | Ticket) -> tuple[int | None, int]:
    """The fewest slots it can start on (None: every slot), and its memory reserve there."""
    share = need if need.settle is None else need.settle
    return share.slots, share.reserve_bytes


def mark_short_wait(where: Path, need: testing_slots.Need) -> None:
    found = {'reserve_bytes': least(need)[1], 'record_folder': need.record_folder, 'units': list(need.units)}
    with suppress(OSError):
        (where / SHORT_WAITS).write_text(json.dumps(found), encoding='utf-8')


def clear_short_wait(where: Path) -> None:
    """Another short run that waits writes it again at its next poll."""
    with suppress(OSError):
        (where / SHORT_WAITS).unlink()


def _short_reserve(where: Path, infos: list[dict]) -> int | None:
    """The memory reserve of a short run that waits for one slot now; None: none, or for a unit a holder runs."""
    try:
        path = where / SHORT_WAITS
        if Queue(where).now_ns() - path.stat().st_mtime_ns >= SHORT_WAITS_SECONDS * SECOND_NS:
            return None
        found = json.loads(path.read_text(encoding='utf-8'))
        if any(_shared_unit(info, found['record_folder'], found['units']) for info in infos):
            return None
        return int(found['reserve_bytes'])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _next_reserve(where: Path, infos: list[dict], own: Ticket | None) -> int | None:
    """The memory reserve of the ticket next for a slot that comes free; None: it would stay empty. One whose unit a
    holder runs lets the next pass (testing_aside); one that needs every slot, or whose owner is gone, does not."""
    queue = Queue(where)
    for ticket in queue.waiting():
        if own is not None and ticket.path == own.path:
            continue
        if ticket.wide():
            return None
        if any(_shared_unit(info, ticket.record_folder, ticket.units) for info in infos):
            continue
        return least(ticket)[1] if queue.present(ticket) else None
    return None


def somebody_waits(where: Path, need: testing_slots.Need, slots: int, own: Ticket | None = None,
                   holder: Turn | None = None) -> bool:
    """Whether another run could start now on a slot that `need`'s run leaves it, beside what that run settles for.
    `own`: its ticket while it waits; `holder`: once it holds its slots. Unreadable: nobody."""
    mine = {slot for slot, _ in holder.descriptors} if holder is not None else set()
    others = {slot: _info(where, slot) for slot in slot_indices(where, slots)
              if slot not in mine and not _lock_free(where, slot)}
    infos = [{'record_folder': need.record_folder, 'units': list(need.units)}, *others.values()]
    try:
        reserves = [_next_reserve(where, infos, own), _short_reserve(where, infos)]
    except OSError:
        return False
    if reserves == [None, None]:
        return False
    free = testing_budget.read_memory()
    held = testing_peak.holder_rss(holder.info) if holder is not None else 0
    beside = [max(least(need)[1] - held, 0), *_holder_reserves(others)]
    return any(reserve is not None and testing_slots.memory_short(reserve, beside, lambda: free) is None
               for reserve in reserves)


def slots_to_keep(turn: Turn) -> int | None:
    """How many of its slots the run keeps when another run waits for one now; None: all."""
    settle = turn.need.settle
    if settle is None or turn.lane or turn.where is None or len(turn.descriptors) <= settle.slots:
        return None
    return settle.slots if somebody_waits(turn.where, turn.need, turn.slot_count, holder=turn) else None
