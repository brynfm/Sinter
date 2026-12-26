"""A Pi chat and a role's seat (j614 S2b T7). Join: a free seat, or one whose Claude holder's process is gone
(sessions_role_seat.holder_gone), is taken; one reserved for another or held by a live member of any tool is refused
naming the owner's command (`role claim <role> --takeover --to <pi member>`, behind identity.owner_at_console): no
extension-confirm route (decision 2026-12-13: no new handover authority). Role powers: never a Pi chat's. The owner's
takeover to or from a Pi member: that row's name, state `bound` and wake file follow the binding in its write, and a
one-turn line for its hook (core.KEY_SEAT_MOVED). Only the seat moves; jobs, grant and starts move only on a Pi-to-Pi
takeover after /new (sessions_outside_takeover). Part of sessions.py, one module per area."""
from __future__ import annotations

import contextlib
import json
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TypeGuard

import outside_hook_core as core
import sessions_outside_rows as outside_rows
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
import sessions_wake_file as wake_file
from role_fence import ROLE_POWERS
from sessions_base import RecordsUnavailable, Refusal, State, config_root, process_state
from sessions_external import NAMES_FULL, NAMES_MAX
from sessions_pi_roles_migrate import PI_NAME_PREFIX, PI_ROW_PREFIX

POWER_ROLE = ('{role} carries powers a Pi chat cannot use (it cannot read the board or act on them): a Pi chat never '
              'joins or holds {role}.')
OWNER_MOVES = ('Only the user moves it, typing in their own terminal (not a chat): {prefix} role claim {role} '
               '--takeover --to {member_id}')  # a Pi row id: pi- + the id rule
SEAT_HELD = '{role} is held by {label} ({harness} member {member}), still running. '  # + OWNER_MOVES
SEAT_RESERVED = '{role} is reserved for {label} ({harness} member {member}). '  # + OWNER_MOVES
TO_OTHER_ROLE = '{member} is joined as {held}: it runs `pi session leave` first. Nothing moved.'
TO_NO_ROW = '{member} has no session row on this board: nothing moved.'
LABEL_MAX = 64  # chars of a member label kept in the moved line's key (the hook cleans it again)


@dataclass(frozen=True)
class Seen:
    """A role's seat as one read holds it, for a Pi join."""
    seat: roles.Binding | None
    named: roles.Member | None  # the holder's member row, else the reserved one's
    gone: bool  # the holder is another tool's and its process is gone (holder_gone) as judged on the join's read
    carries_work: bool = False  # its jobs move with the seat: no Pi chat takes it yet


def is_pi(member_id: str | None) -> TypeGuard[str]:
    return isinstance(member_id, str) and member_id.startswith(PI_ROW_PREFIX)


def read(conn: store.Connection, role: str, row: str, env: Mapping[str, str], judged: Seen | None = None,
         state_of: Callable[[int, int | None], State] = process_state,
         records: Callable[[], list | None] | None = None) -> Seen:
    """The seat as `conn` holds it. `judged` (the join's write): the read's gone verdict kept only for the same holder
    at the same revision, and then judged again (review N1: a holder may resume during make_tree); none: holder_gone
    asked now. `records`: Claude's records, read once for many roles (the pick list); None -> read here."""
    seat, carries = roles.binding(conn, role), work.carries_work(conn, role)
    who = (seat.holder or seat.reserved_for) if seat is not None else None
    named = roles.member(conn, role, who) if who else None
    if seat is None or seat.holder is None or seat.holder == row or is_pi(seat.holder):
        return Seen(seat, named, False, carries)
    if judged is not None:  # review N1: a gone verdict is judged again here, never carried across make_tree
        same = judged.seat is not None and (judged.seat.holder, judged.seat.revision) == (seat.holder, seat.revision)
        if not (judged.gone and same):
            return Seen(seat, named, False, carries)
    import sessions_role_seat as role_seat  # call time: it sits above this part; tests replace holder_gone
    return Seen(seat, named, role_seat.holder_gone(conn, seat, records() if records else _records(env), state_of),
                carries)


def _records(env: Mapping[str, str]) -> list | None:
    """Claude's session records (holder_gone's evidence); any unreadable -> None: the holder never judged gone."""
    from sessions_directory import find_caller  # call time: it sits above this part
    try:
        found = find_caller(config_root(env), env)
    except (RecordsUnavailable, OSError):
        return None
    return None if found.unreadable else list(found.records)  # review N2: a record unread -> never judged gone


def owner_moves(prefix: str, role: str, row: str) -> str:
    return OWNER_MOVES.format(prefix=prefix, role=role, member_id=row)


def refusal(role: str, row: str, seen: Seen | None, prefix: str) -> str | None:
    """Why Pi row `row` may not take `role`'s seat: a role power; reserved for another; held by a live member of
    another tool. A Pi holder: None here (the join's takeable check owns it)."""
    if role in ROLE_POWERS:
        return POWER_ROLE.format(role=role)
    if seen is None or seen.seat is None:
        return None
    if seen.carries_work:
        return work.WORK_LATER.format(role=role, harness='Pi')
    seat = seen.seat
    if seat.holder == row or is_pi(seat.holder) or (seat.holder is not None and seen.gone):
        return None
    if seat.holder is None and seat.reserved_for in (None, row):
        return None
    text = SEAT_HELD if seat.holder is not None else SEAT_RESERVED
    member = seat.holder or seat.reserved_for
    found = seen.named
    return text.format(role=role, member=_one_line(member), label=_one_line(found.label) if found else '-',
                       harness=_one_line(found.harness) if found else 'unknown') + owner_moves(prefix, role, row)


def _one_line(text: object) -> str:
    return ' '.join(str(text).split())


# -- the owner's takeover --------------------------------------------------------------------------------------------

def target_refusal(conn: store.Connection, role: str, target: roles.Member) -> str | None:
    """A Pi member as the takeover's --to: never a role power; its row on the board, joined as no other role; the
    externals row addable. Read only, before the seat moves."""
    if not is_pi(target.member_id):
        return None
    if role in ROLE_POWERS:
        return POWER_ROLE.format(role=role)
    payload = _payload(conn, target.member_id)
    if payload is None:
        return TO_NO_ROW.format(member=target.member_id)
    held = payload.get('name')
    if isinstance(held, str) and held and held != PI_NAME_PREFIX + role:
        return TO_OTHER_ROLE.format(member=target.member_id, held=_one_line(held))
    listed = store.externals(conn)
    if PI_NAME_PREFIX + role not in listed and len(listed) >= NAMES_MAX:
        return NAMES_FULL.format(most=NAMES_MAX)
    return None


@contextlib.contextmanager
def following(project: Path, env: Mapping[str, str]) -> Iterator[Callable[..., None]]:
    """Inside the takeover's write transaction: yields follow(conn, role, before, to, to_label, stamp). The state
    writes it made are put back, best effort, when the body fails (the transaction rolls back); a commit failing at the
    command's end is not seen (as sessions_pi_session.bound_cleared). Wake files go after the commit."""
    folder = core.pi_state_dir(env)
    undo: list[Callable[[], None]] = []
    drops: list[str] = []  # Pi rows whose wake file goes once the body has passed (review N4: undo keeps it)

    def follow(conn: store.Connection, role: str, before: str | None, to: str, to_label: str, stamp: str) -> None:
        if before == to:
            return
        name = PI_NAME_PREFIX + role
        if is_pi(before):
            _lose(conn, folder, project, name, before, _one_line(to_label)[:LABEL_MAX] or to, stamp, undo)
            drops.append(before)
        if is_pi(to):
            _gain(conn, folder, project, name, to, stamp, undo)

    try:
        yield follow
    except BaseException:
        for step in reversed(undo):
            with contextlib.suppress(Refusal):
                step()
        raise
    for row in drops:
        wake_file.drop_later(folder, row)


def _payload(conn: store.Connection, row: str) -> dict | None:
    return next((payload for payload in store.read_sessions(conn) if payload['sessionId'] == row), None)


def _lose(conn: store.Connection, folder: Path, project: Path, name: str, row: str, to_label: str, stamp: str,
          undo: list[Callable[[], None]]) -> None:
    """The old Pi holder: its name cleared, `bound` removed and the moved line left (state lock busy -> Refusal, the
    move rolled back: never two holders in effect); following drops its wake file. It stays a member (msg reads)."""
    payload = _payload(conn, row)
    if payload is not None and payload.get('name') == name:
        store.write_session(conn, {**payload, 'name': None, 'updatedAt': stamp}, stamp)
    before = _set_state(folder, row, project, name, {'name': name, 'to': to_label, 'gained': False}, required=False)
    if before is not None:
        undo.append(lambda: _restore(folder, row, before))


def _gain(conn: store.Connection, folder: Path, project: Path, name: str, row: str, stamp: str,
          undo: list[Callable[[], None]]) -> None:
    """The new Pi holder (target_refusal passed): the externals row, its name, a placeholder `bound` (no tree yet: the
    hook's path refuses writes until its join makes the tree) and the moved line. State not writable -> Refusal."""
    if name not in store.externals(conn):
        store.add_external(conn, name, stamp)
    payload = _payload(conn, row)
    if payload is None:  # target_refusal read it in this transaction
        raise Refusal(TO_NO_ROW.format(member=row))
    store.write_session(conn, {**payload, 'name': name, 'updatedAt': stamp}, stamp)
    before = _set_state(folder, row, project, name, {'name': name, 'gained': True}, required=True)
    if before is not None:
        undo.append(lambda: _restore(folder, row, before))


def _set_state(folder: Path, row: str, project: Path, name: str, moved: dict, required: bool) -> dict | None:
    """Under the core lock: gained -> `bound` {name, tree ''} unless already this name with a tree; lost -> `bound`
    of this name removed; both -> core.KEY_SEAT_MOVED = `moved`. Returns the two keys as they were (for _restore);
    None: no state of this project's (required -> Refusal)."""
    path = core.state_file(folder, row)
    try:
        with core.locked(core.lock_file(path), outside_rows.STATE_LOCK_WAIT_S):
            data = _state(path)
            if not (isinstance(data, dict) and outside_rows.ours(data, project)):
                if required:
                    raise Refusal(outside_rows.STATE_UNWRITTEN.format(path=path.as_posix()))
                return None
            before = {key: data[key] for key in (core.KEY_BOUND, core.KEY_SEAT_MOVED) if key in data}
            held = data.get(core.KEY_BOUND)
            held_name = held.get(core.BOUND_NAME) if isinstance(held, dict) else None
            tree = held.get(core.BOUND_TREE) if isinstance(held, dict) else None
            if moved['gained'] and not (held_name == name and isinstance(tree, str) and tree):
                data[core.KEY_BOUND] = {core.BOUND_NAME: name, core.BOUND_TREE: ''}
            elif not moved['gained'] and held is not None and held_name in (name, None):
                del data[core.KEY_BOUND]
            data[core.KEY_SEAT_MOVED] = moved
            if not core.write_atomic(path, data):
                raise Refusal(outside_rows.STATE_UNWRITTEN.format(path=path.as_posix()))
            return before
    except core.LockBusy:
        raise Refusal(outside_rows.STATE_LOCKED.format(path=path.as_posix())) from None


def _restore(folder: Path, row: str, before: dict) -> None:
    """A failed takeover's undo: `bound` and the moved key as _set_state found them. Lock busy or no file: left."""
    path = core.state_file(folder, row)
    try:
        with core.locked(core.lock_file(path), outside_rows.STATE_LOCK_WAIT_S):
            data = _state(path)
            if not isinstance(data, dict):
                return
            for key in (core.KEY_BOUND, core.KEY_SEAT_MOVED):
                data.pop(key, None)
                if key in before:
                    data[key] = before[key]
            core.write_atomic(path, data)
    except core.LockBusy:
        return


def _state(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
