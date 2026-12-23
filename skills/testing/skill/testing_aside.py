"""When a waiting run lets a later one pass in the test queue (testing_turn.py): only while its own project's run keeps
it from starting, and only when it can still start the moment that run ends."""
from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from pathlib import Path
from typing import Any

import testing_budget
import testing_peak
import testing_slots
from testing_queue import Ticket
from testing_turn import _holder_reserves, _info, _lock_free, _same_folder, _shared_unit, _still_held, slot_indices


def _fits_after(where: Path, ticket: Ticket, blocker: Mapping[str, Any], own_reserve: int, slots: int,
                mine: Collection[int]) -> bool:
    """Whether memory still holds the older `ticket` beside a run of `own_reserve` once `blocker`, its own project's
    run, has ended and given back what it holds."""
    free = testing_budget.read_memory()
    held_now = {slot: info for slot in slot_indices(where, slots) if slot not in mine and not _lock_free(where, slot)
                and (info := _info(where, slot)).get('token') != blocker.get('token')}
    wanted = ticket.settle.reserve_bytes if ticket.settle is not None else ticket.reserve_bytes
    in_its_place = max(wanted - testing_peak.holder_rss(blocker), 0)
    return testing_slots.memory_short(own_reserve, [in_its_place, *_holder_reserves(held_now)], lambda: free) is None


def steps_aside(where: Path, own: Ticket, slots: int, mine: Collection[int] = (),
                own_reserve: int | None = None) -> Callable[[Ticket], bool]:
    """Whether an older ticket steps aside for `own`: a run of its record folder holds one of its units now, on slots
    that are enough for it, and memory will hold it beside `own`. Read from the holder's info at every poll, nothing
    stored: the ticket is head again for every run the moment that run ends, and can start. Never for a run that would
    hold one of the ticket's units itself, nor a ticket of more slots (it needs others' too) or every slot. `mine`:
    slots this run holds, `own_reserve` for them (else the least it may take)."""
    if own_reserve is None:
        own_reserve = own.settle.reserve_bytes if own.settle is not None else own.reserve_bytes
    infos: dict[int, dict[str, Any]] = {}
    passed: list[Ticket] = []

    def aside(ticket: Ticket) -> bool:
        least = ticket.settle.slots if ticket.settle is not None else ticket.slots
        if least is None or not ticket.units:
            return False
        if set(ticket.units) & set(own.units) and _same_folder(ticket.record_folder, own.record_folder):
            return False
        if passed and not (set(ticket.units) & set(passed[-1].units)
                           and _same_folder(ticket.record_folder, passed[-1].record_folder)):
            return False  # each must wait for the one passed before it, else two start at once and lack `own`'s slot
        for slot in range(slots):  # the short lane's slot is no place for a queued run
            if slot in mine:
                continue
            info = infos.setdefault(slot, _info(where, slot))
            if _shared_unit(info, ticket.record_folder, ticket.units) is None:
                continue
            held_slots = info.get('slots') if isinstance(info.get('slots'), list) else []
            if least <= len(held_slots) and _still_held(where, [slot]) and not _lock_free(where, slot):
                fits = _fits_after(where, ticket, info, own_reserve, slots, mine)
                passed.extend([ticket] if fits else [])
                return fits
        return False

    return aside
