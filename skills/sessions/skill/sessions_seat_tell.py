"""What a program files for a coordinator outside Claude: one message to the role, in the name of the chat whose act it
is. A Claude holder gets a job or a note there instead, from the caller. Part of sessions.py, one module per area."""
from __future__ import annotations

import hashlib
from pathlib import Path

import sessions_msg_store as msg_store
import sessions_role_store as roles
import sessions_store as store
from sessions_base import Refusal
from sessions_seat import CHAT_GONE, CLAUDE, is_running, seat_name, Seated, WAY_OUT

KIND = 'note'
WITHHELD = ' The rest is left out: it holds a name this project keeps private, or the list of those cannot be read.'

UNTOLD = '{name} coordinates here and could not be told: {reason}.'
BOX_FULL = 'it holds {count} messages it has not read'


def tell_coordinator(conn: store.Connection, project: Path, seated: Seated, sender: str | None, sender_harness: str,
                     text: str, plain: str, stamp: str) -> int | None:
    """The stored message's id, in the caller's own write. `plain`: numbers and member ids alone, sent in place of a
    `text` that holds a private name or cannot be checked. None, nothing stored: a Claude holder, no sender, the seat's
    own chat as the sender, a coordinating chat that has left, or a full box. Never rings, never refuses."""
    if (seated.seat.harness == CLAUDE or not sender or sender == seated.seat.chat
            or _out_of_reach(conn, seated) is not None):
        return None
    said = store.sanitize(text)
    body = plain if _is_held_back(conn, project, said) else said
    body_hash = hashlib.sha256(body.encode('utf-8')).hexdigest()
    number = msg_store.insert_message(conn, msg_store.Message(
        0, sender, sender_harness, None, roles.COORDINATOR, KIND, None, body, body_hash, stamp, None, None, None))
    msg_store.log(conn, stamp, sender, 'send', {'id': number, 'kind': KIND, 'program': True,
                                                'to': f'role:{roles.COORDINATOR}'})
    return number


def why_untold(conn: store.Connection, project: Path, seated: Seated, sender: str | None) -> str | None:
    """Who coordinates outside Claude and why no message reaches it, once tell_coordinator stored none; None: no such
    holder, or the holder itself is the one who speaks."""
    if seated.seat.harness == CLAUDE or sender == seated.seat.chat:
        return None
    reason = _out_of_reach(conn, seated)
    return UNTOLD.format(name=seat_name(project, seated.seat, conn), reason=reason) if reason is not None else None


def _out_of_reach(conn: store.Connection, seated: Seated) -> str | None:
    if is_running(seated, conn, ()) is False:
        return f'{CHAT_GONE}: {WAY_OUT}'
    count = msg_store.count_uncollected(conn, to_role=roles.COORDINATOR)
    return BOX_FULL.format(count=count) if count >= msg_store.UNCOLLECTED_PER_RECIPIENT else None


def _is_held_back(conn: store.Connection, project: Path, text: str) -> bool:
    """By the main tree's list and `project`'s; a project without a list: nothing is private, as in `msg send`."""
    from sessions_role_private import Shown  # call time: it imports the directory, which imports the seat's readers
    try:
        main = msg_store.task_root(project)
    except Refusal:  # git did not say where the main tree's list is
        return True
    return Shown(conn, main, project, needs_list=False).holds(text)
