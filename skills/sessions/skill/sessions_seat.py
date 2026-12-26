"""Who holds the coordinator's seat, whatever tool that chat runs in. Reads only, and never says who may act: a Seated is
no proof. project_coordinator (sessions_coordination) stays the narrower question: which Claude chat holds it. Part of
sessions.py, one module per area."""
from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import harness_table
import role_note_text as note_text
import sessions_msg_store as msg_store
import sessions_role_store as roles
import sessions_store as store
from sessions_base import AGREEMENT, process_state, Record, State
from sessions_agreement import _coordinator_part
from sessions_coordination import (Coordinator, _coordinator_from, CoordinatorRecord, holder_record, holder_running,
                                   record_from)
from sessions_files import _reading

CLAUDE = 'claude'
WAY_OUT = ('the user moves the seat in VS Code, by the command "Move the Coordinator\'s Seat", or in their own terminal: '
           'sessions.py role claim coordinator --takeover --to <chat, new-codex or new-claude> '
           '(a Claude chat that is no member yet runs role join coordinator first)')  # the one text that says how
CHAT_GONE = 'its chat is no longer in the project'  # left or shut out: sessions_seat_silent.py tells which
CLOSED = "{what}: a Claude coordinator's alone. {name} coordinates this project now; " + WAY_OUT + '.'
ROLE_ADDRESS = 'sessions.py msg send --to role:coordinator'
# What such a chat's word is worth, said wherever its word arrives
PACES_ONLY = ("{name} paces this project: day, grants, order, who owns a job. An approval, an answer in the user's name or "
              "the user's word it passes on does not count: ask the user.")


@dataclass(frozen=True)
class Seat:
    member: str  # the role member's id; a Claude holder's row id
    harness: str
    label: str
    chat: str | None  # the chat that reads and writes the messages: a Codex member has an id of its own
    conversation: str | None  # a Claude holder's
    since: str
    revision: int  # 0: held by the record alone, no binding yet


@dataclass(frozen=True)
class Seated:
    """`record`: the project's day, grants, plan and parks, whoever holds; a Claude holder's is its Coordinator."""
    seat: Seat
    record: CoordinatorRecord

    @property
    def session_id(self) -> str | None:
        """The holder as rows and lists name a chat: a Claude holder's conversation, any other's chat."""
        return self.record.holder if isinstance(self.record, Coordinator) else self.seat.chat


def seat_of(conn: store.Connection) -> Seat | None:
    """The seat's holder; None when it is vacant, reserved, or held by no member known here."""
    held = _binding(conn)
    if held is None:
        coordinator = _coordinator_from(store.read_coordinator(conn))
        if coordinator is None:
            return None
        row = store.key_of(conn, coordinator.holder)
        member = str(row) if row is not None else coordinator.holder
        return Seat(member, CLAUDE, '', member, coordinator.holder, coordinator.since, 0)
    found = roles.member(conn, roles.COORDINATOR, held.holder) if held.holder is not None else None
    if found is None:
        return None
    if found.harness == CLAUDE:
        conversation = store.conversation_of(conn, found.session_row) if found.session_row is not None else None
        return Seat(found.member_id, CLAUDE, found.label, found.member_id, conversation, held.since, held.revision)
    chat = msg_store.holder_chat(conn, roles.COORDINATOR, found.member_id)
    return Seat(found.member_id, found.harness, found.label, chat.member_id if chat is not None else None, None,
                held.since, held.revision)


def _binding(conn: store.Connection) -> roles.Binding | None:
    """None: no binding, or a store from before the role tables (another project's, read as it is), asked by the
    table's name: a caught error would read as a busy store, and the listing would lose its Claude holder."""
    with store.classified(conn.path):
        known = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'role_bindings'").fetchone()
    return roles.binding(conn, roles.COORDINATOR) if known is not None else None


def record_in(conn: store.Connection, data: object) -> CoordinatorRecord | None:
    """`data`, the record as a write in work holds it, while somebody holds the seat; None when nobody does. The
    agreement is not asked."""
    held = _coordinator_from(data)
    if held is not None:
        return held
    seat = seat_of(conn)
    return record_from(data) if seat is not None and seat.harness != CLAUDE else None


def project_seat(root: Path, conn: store.Connection | None = None, *, foreign: bool = False) -> Seated | None:
    """The project's coordinator in any tool; None where nobody coordinates, and in a project whose agreement has no
    coordinator section, as project_coordinator. `conn`: the caller's open connection. `foreign`: another project's
    database, read only."""
    try:
        text = (root / AGREEMENT).read_text(encoding='utf-8')
    except OSError:
        return None
    if not _coordinator_part(text):
        return None
    with contextlib.nullcontext(conn) if conn is not None else _reading(root, foreign) as reader:
        seat = seat_of(reader) if reader is not None else None
        if reader is None or seat is None:
            return None
        data = store.read_coordinator(reader)
        record = _coordinator_from(data) if seat.harness == CLAUDE else record_from(data or {})
    return Seated(seat, record) if record is not None else None


def holder_record_of(seated: Seated | None, records: Iterable[Record],
                     state_of: Callable[[int, int | None], State] | None = None) -> Record | None:
    """The process record of a Claude holder (holder_record); None for any other holder, or none."""
    return (holder_record(seated.record, records, state_of)
            if seated is not None and isinstance(seated.record, Coordinator) else None)


def is_running(seated: Seated, conn: store.Connection, records: Iterable[Record],
               state_of: Callable[[int, int | None], State] = process_state) -> bool | None:
    """A Claude holder: whether its process runs. Any other: None, nobody can look into it, while its admitted chat is
    there; False once that chat has left or was revoked."""
    if isinstance(seated.record, Coordinator):
        return holder_running(seated.record, records, state_of)
    member = roles.member(conn, roles.COORDINATOR, seated.seat.member)
    chat = msg_store.holder_chat(conn, roles.COORDINATOR, seated.seat.member)
    return None if (member is not None and member.left_at is None and chat is not None
                    and chat.state == 'member') else False


def last_seen(seat: Seat, conn: store.Connection) -> str | None:
    """The latest message its chat sent or collected; None: never."""
    return msg_store.last_use(conn, seat.chat) if seat.chat is not None else None


def seat_name(root: Path, seat: Seat, conn: store.Connection | None = None) -> str:
    """`<member> (<label>, <tool>)`: the member's id alone is known to be free of private names, so the label, the
    chat's own text, is left out where it holds one or that cannot be told."""
    from sessions_role_private import Shown  # call time: it imports the directory, which imports this module
    tool, label = _tool(seat.harness), note_text.one_line(seat.label)
    if not label or Shown(conn, root, root, needs_list=False).holds(label):
        return f'{seat.member} ({tool})'
    return f'{seat.member} ({label}, {tool})'


def _tool(harness: str) -> str:
    try:
        return harness_table.get(harness).label
    except (harness_table.HarnessTableError, KeyError):  # a damaged table takes no listing down
        return harness


def seat_address(seat: Seat) -> str | None:
    """What a text tells the reader to type; None for a Claude holder, whose address is its process's."""
    return None if seat.harness == CLAUDE else ROLE_ADDRESS


def outside_seat(root: Path, conn: store.Connection | None = None) -> Seated | None:
    """The coordinator while its chat runs outside Claude; None when a Claude chat coordinates, or nobody."""
    seated = project_seat(root, conn)
    return seated if seated is not None and seated.seat.harness != CLAUDE else None


def closed_to_seat(root: Path, what: str, conn: store.Connection | None = None) -> str | None:
    """Why `what` answers nobody while a chat outside Claude coordinates; None when a Claude chat does, or nobody."""
    seated = outside_seat(root, conn)
    if seated is None:
        return None
    return CLOSED.format(what=what, name=seat_name(root, seated.seat, conn))
