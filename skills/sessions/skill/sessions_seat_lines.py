"""How the coordinator's seat reads in the board, the listing, check, ready and a status line's answer: the holder's
name, and whether it runs or, for a tool nobody can look into, when it was last seen. Part of sessions.py, one module
per area."""
from __future__ import annotations

import os
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from sessions_base import _parse_moment, process_state, Record, State
from sessions_coordination import Coordinator, holder_record, holder_running
from sessions_files import _reading
from sessions_outside_rows import NEVER_SEEN
from sessions_seat import (CHAT_GONE, is_running, last_seen, project_seat, seat_address, seat_name, Seated,
                           WAY_OUT)
from sessions_transcript import find_transcript, read_title

if TYPE_CHECKING:  # annotations only: the directory imports this module
    from sessions_directory import Caller

StateOf = Callable[[int, 'int | None'], State]
SEAT_LINE = 'The coordinator here is {name} (write to it: {address}). {seen}.'


def _holder_name(root: Path, coordinator: Coordinator, records: Iterable[Record]) -> str:
    """A Claude coordinator's name as the listing shows it: its process's current conversation title, else the title
    of the conversation that took the role, else the first eight characters of that id."""
    record = holder_record(coordinator, records)
    for session_id in ([record.session_id] if record is not None else []) + [coordinator.holder]:
        transcript = find_transcript(root, session_id)
        name = read_title(transcript, session_id) if transcript else None
        if name:
            return name
    return coordinator.holder[:8]


def seated_name(root: Path, project: Path, seated: Seated, records: Iterable[Record]) -> str:
    """The holder's name in any tool. `root`: Claude's config folder, `project`: the seat's."""
    if isinstance(seated.record, Coordinator):
        return _holder_name(root, seated.record, records)
    return seat_name(project, seated.seat)


def _standing(project: Path, seated: Seated, records: Iterable[Record],
              state_of: StateOf) -> tuple[bool | None, str | None]:
    """Whether the holder runs (is_running), and when a holder outside Claude was last seen."""
    if isinstance(seated.record, Coordinator):
        return holder_running(seated.record, records, state_of), None
    with _reading(project) as conn:
        assert conn is not None  # the seat was read from this store
        return is_running(seated, conn, records, state_of), last_seen(seated.seat, conn)


def seat_state(project: Path, seated: Seated, records: Iterable[Record], state_of: StateOf = process_state) -> str:
    """`running` or `not running` for a Claude holder; never either for another tool's, which nobody can look into."""
    running, seen = _standing(project, seated, records, state_of)
    if isinstance(seated.record, Coordinator):
        return 'running' if running else 'not running'
    return seen_text(seen) if running is not False else f'{CHAT_GONE}: {WAY_OUT}'


def seen_text(seen: str | None) -> str:
    moment = _parse_moment(seen)
    return f'last seen {moment.astimezone().strftime("%Y-%m-%d %H:%M")}' if moment is not None else NEVER_SEEN


def seat_words(root: Path, project: Path, seated: Seated, records: Iterable[Record],
               state_of: StateOf = process_state) -> str:
    """The holder and how it stands, as they follow `coordinator `."""
    name, state = seated_name(root, project, seated, records), seat_state(project, seated, records, state_of)
    return f'{name} ({state})' if isinstance(seated.record, Coordinator) else f'{name}, {state}'


def coordinator_view(root: Path, project: Path, seated: Seated, holder: Record | None, records: Iterable[Record],
                     state_of: StateOf = process_state) -> dict:
    """What board --json says of who holds the seat; the board adds what the holder's row and file tell. `holder`: a
    Claude holder's process record. Another tool's holder alone has `harness` and `lastSeen`, and reads as running until
    its chat has left."""
    running, seen = _standing(project, seated, records, state_of)
    view = {'name': seated_name(root, project, seated, records), 'id': seated.seat.member,
            'running': running is not False}
    if isinstance(seated.record, Coordinator):
        return {**view, 'id': holder.session_id if holder is not None else seated.record.holder}
    return {**view, 'harness': seated.seat.harness, 'lastSeen': seen}


def _coordinator_line(root: Path, caller: Caller, state_of: StateOf = process_state) -> str:
    """One line naming the project's coordinator, or '' when it has none."""
    seated = project_seat(caller.root)
    if seated is None:
        return ''
    if not isinstance(seated.record, Coordinator):
        return _outside_line(caller.root, seated)
    name = _holder_name(root, seated.record, caller.records)
    if not caller.records_read:
        return f'The coordinator here is {name}. Whether it is running could not be checked.'
    running = holder_running(seated.record, caller.records, state_of)
    record = holder_record(seated.record, caller.records) if running else None
    send_to = f' (send to uds:{record.pipe})' if record is not None and record.pipe else ''  # a Done goes here
    return f'The coordinator here is {name}{send_to}.' + ('' if running else ' It is not running.')


def _outside_line(project: Path, seated: Seated) -> str:
    name, (running, seen) = seat_name(project, seated.seat), _standing(project, seated, (), process_state)
    if running is False:  # nobody reads what is sent there
        return f'The coordinator here is {name}, and {CHAT_GONE}: {WAY_OUT}.'
    return SEAT_LINE.format(name=name, address=seat_address(seated.seat), seen=seen_text(seen).capitalize())


def listing_seat_lines(project: Path, records: list[Record] | None = None) -> list[str]:
    """The listing's lines on a coordinator outside Claude, which has no row there to carry the mark, on the backup that took the
    seat by itself, and on the one the user picked. `records`: the chats that run; None: not told."""
    seated = project_seat(project)
    if seated is None:
        return []
    from sessions_seat_backup import backup_lines  # call time, both: they load the seat's parts, above this module
    from sessions_seat_move_lines import backup_holds
    said, now = [_outside_line(project, seated)] if not isinstance(seated.record, Coordinator) else [], datetime.now(timezone.utc)
    with _reading(project) as conn:
        held = backup_holds(conn, project, now) if conn is not None else None
    return [*said, *([held] if held is not None else []), *backup_lines(project, records, os.environ, now, is_brief=True)]
