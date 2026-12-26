"""The command `park`: whose work stops until it is lifted (the data: sessions_park).
Part of sessions.py, one module per area."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

import sessions_store as store
from sessions_base import _line, process_state, Refusal, ROLE_UNREADABLE, _stamp, State, Who
from sessions_coordination import Coordinator, _save_coordinator
from sessions_coordinator_gate import outside_caller
from sessions_coordinator_out import DONE, NO_CHANGE, outcome, short
from sessions_day import _is_coordinator, _releases, _take_back, _until_moment
from sessions_directory import build_directory, _mine, _session_caller
from sessions_files import load_session_files
from sessions_harness import session_word
from sessions_park import _list_parks, park_found, park_key, parks_data
from sessions_resolve import resolve_session
from sessions_seat import project_seat, seat_address
from sessions_seat_lines import seated_name
from sessions_when import when_text
from sessions_workload import _ids_of

NEVER_PARKED = 'The coordinator is never parked: it does no project work, and it paces the others.'
NAME_THE_CHAT = 'Name the chat whose park it lifts: park <chat> --off.'


def run_park(root: Path, env: Mapping[str, str], now: datetime, session: str | None, reason: str | None,
             until: str | None, off: bool, state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`park` (j55 D1): a parked session is never ready, nudged, placed or granted until lifted or `until`. The
    coordinator parks and lifts any other session; any other session parks only itself and lifts only its own park.
    Parking takes its grant back with its granted plan items (D3); queued jobs stay queued. Bare: the list, no write."""
    listing = session is None and reason is None and until is None and not off
    if off and (reason is not None or until is not None):
        raise Refusal('--off takes no --reason or --until.')
    if not listing and not off and reason is None:
        raise Refusal('--reason is needed: why the session is parked, on one line.')
    line = _line('--reason', reason) if reason is not None else ''
    moment = _until_moment(now, until) if until is not None else None
    outside = outside_caller(root, env, 'park', writes=not listing)
    if outside is not None:
        state_of = outside.state_of
        line = _line('--reason', store.sanitize(reason)) if reason is not None else ''
    caller = outside.caller if outside is not None else _session_caller(
        root, env, unreadable=ROLE_UNREADABLE, writes=not listing)  # writes: read in the claim
    seated = project_seat(caller.root)
    if seated is None:
        raise Refusal("This project has no coordinator: parks are kept in the coordinator's record (/sessions, §8).")
    coordinator = seated.record
    by_coordinator = outside is not None or (
        isinstance(coordinator, Coordinator) and _is_coordinator(caller, coordinator, state_of))
    directory = build_directory(root, env, now, state_of, caller=caller)
    if listing:
        return _list_parks(coordinator, directory, now)
    files = load_session_files(caller.root)
    own = directory.aliases.get(caller.session_id, caller.session_id)
    if outside is not None and (session is None or session.strip() == outside.chat):
        raise Refusal(NAME_THE_CHAT if off else NEVER_PARKED)
    if session is None:
        who = Who(directory.display.get(own) or caller.session_id[:8], caller.session_id)
    else:
        who = resolve_session(directory, session, include_closed=True, files=files)
    is_self = directory.aliases.get(who.session_id, who.session_id) == own
    if by_coordinator and is_self and not off:  # a park set before it took the role still lifts
        raise Refusal(NEVER_PARKED)
    coordinator_name = seated_name(root, caller.root, seated, caller.records)
    address = f' ({where})' if (where := seat_address(seated.seat)) is not None else ''
    if not by_coordinator and not is_self:
        raise Refusal(f'Only the coordinator parks another session: `park --reason` parks this one; ask '
                      f'{coordinator_name}{address} to park {who.name}.')
    file = _mine(caller, files)[0] if is_self else directory.files.get(who.session_id) or files.get(who.session_id)
    found = park_found(coordinator, who.session_id, file, now)
    if found is not None and found[1].by == 'coordinator' and not by_coordinator:
        raise Refusal(f'{who.name} is parked by the coordinator: '
                      f"ask it ({coordinator_name}{address}); it lifts a park on the user's word.")
    kept = parks_data(coordinator, now)  # lapsed parks dropped at every write
    if found is not None:
        kept.pop(found[0])
    data = {key: value for key, value in coordinator.data.items() if key != 'parks'}
    if off:
        if found is None:
            outcome(NO_CHANGE, short(who.session_id))
            print(f'{who.name} is not parked.')
            return 0
        ids = _ids_of(directory, who.session_id)  # park's take-back stamped it: dropped, else not ready ACTIVE_MINUTES
        released = {sid: _stamp(moment) for sid, moment in _releases(coordinator).items() if sid not in ids}
        _save_coordinator(caller, {**data, **({'released': released} if 'released' in data else {}),
                                   **({'parks': kept} if kept else {})}, f'unpark {who.name}', now)
        outcome(DONE, short(who.session_id))
        print(f'Unparked {who.name}.')
        return 0
    kept[park_key(who.session_id, file)] = {'by': 'coordinator' if by_coordinator else 'self', 'since': _stamp(now),
                                            'until': _stamp(moment) if moment is not None else None,
                                            'reason': line, 'name': who.name}
    taken = _take_back(coordinator, directory, who, now)
    changes = dict(taken.changes)
    if taken.grant is None:
        changes.pop('released')  # no grant: nothing released by hand
    _save_coordinator(caller, {**data, **changes, 'parks': kept}, f'park {who.name}', now)
    outcome(DONE, short(who.session_id))
    removed = [item for item, _ in taken.removed]
    took = (f'grant taken back ({taken.left} of {taken.grant.count} left)' if taken.grant is not None
            else 'no grant to take back')
    print(f'Parked {who.name}: {took}' + (f', {", ".join(removed)} removed from the plan' if removed else '')
          + f'; no ready wake, nudge, place or grant until '
            f'`park {session_word(who.name, who.session_id, directory, files)} --off`'
          + (f' or {when_text(_stamp(moment), now)}' if moment is not None else '') + '.')
    return 0
