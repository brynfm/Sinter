"""A waiting Codex chat let into this project's messages, or sent away, by the user's press in VS Code: what its windows read
(`joins` of `offer --json`) and `msg admit --pressed`. The press is proven (sessions_press) before anything is read. It gives
what a code gives, never a role or the seat. Part of sessions.py, one module per area."""
from __future__ import annotations

import argparse
from collections.abc import Mapping
from datetime import datetime, timedelta
from pathlib import Path

import sessions_msg_members as members
import sessions_msg_ring as ring
import sessions_msg_store as msg_store
import sessions_msg_trust as msg_trust
import sessions_press as press
from sessions_base import _stamp
from sessions_files import _reading, _writing, once_saved
from sessions_store import classified, Connection

JOIN_QUIET_MINUTES = 60  # no question after a No, whichever thread asks: a Codex can open new threads without end
ASKS_USER = 'VS Code on this PC may ask the user; else the code below.'
FORM = 'msg admit takes one code, or from VS Code --pressed <id> <label hash>. Nothing changed.'
LOOK_AGAIN = ('That chat no longer waits as you were asked: it has a new name, is in already, or its code ran out. Nothing changed. '
              'VS Code asks you again when the chat asks to join again.')
SHUT_OUT = ('That chat was shut out of this project\'s messages before, so a press in VS Code does not let it in. The code it shows '
            'still does. Nothing changed.')
REFUSED = 'Not let in: {chat}. For {minutes} minutes VS Code asks about no Codex chat; a code still lets one in.'
NOT_RUNG = 'That chat could not be woken from here: say in its own window that it is in.'


def joins(project: Path, env: Mapping[str, str], now: datetime) -> list[dict[str, str | bool]]:
    """What VS Code asks about, oldest first. `opened`: Codex's own file shows that the user opened that chat in this project's
    folder. `at`: when its code was made, so a new code is a new question. A fault never stops what stands beside it in the
    answer."""
    try:
        store = msg_store.readable_root(project)
        if store is None:
            return []
        with _reading(store) as conn:
            if conn is None or not asks_user(conn, now):
                return []
            stamp = _stamp(now)
            waiting = [chat for chat in msg_store.live_members(conn) if chat.state == 'pending' and not members._expired(chat, stamp)
                       and not msg_store.was_revoked(conn, chat.thread_hash)]
        return [{'id': members._clean(chat.member_id), 'label': members._clean(chat.label), 'hash': members._sha(chat.label),
                 'opened': msg_trust.user_opened(env, project, chat.thread_hash), 'at': chat.joined_at or ''} for chat in waiting]
    except Exception:  # noqa: BLE001 - as the docstring says
        return []


def asks_user(conn: Connection, now: datetime) -> bool:
    """Where a press can be proven at all, and not for a while after a No. Whether this chat may be asked about is
    `was_revoked`'s to say: one that was shut out comes back by a code alone."""
    if press.PLATFORM != 'win32':
        return False
    with classified(conn.path):
        return conn.execute('SELECT 1 FROM chat_members WHERE ended_by = ? AND ended_at > ? LIMIT 1', (
            members.REFUSED, _stamp(now - timedelta(minutes=JOIN_QUIET_MINUTES)))).fetchone() is None


def tell_windows(project: Path, text: str) -> None:
    from sessions_seat_handover import _tell_windows  # call time: it loads the seat's parts
    _tell_windows(project, text)


def run_pressed(root: Path, args: argparse.Namespace, env: Mapping[str, str], now: datetime) -> int:
    """`msg admit [--no] <id> <label hash> --pressed`."""
    from sessions_seat_press import NOT_PROVEN, UNPROVEN_EXIT  # call time: it loads the seat's parts
    if not args.pressed or len(args.code) != 2:
        return members._say(FORM)
    member, label_hash = args.code
    if (why := press.why_not_pressed(env, f"{'refuse' if args.no else 'admit'} {member} {label_hash}")) is not None:
        members._say(NOT_PROVEN.format(why=why))
        return UNPROVEN_EXIT
    project = members._project(root, env)
    if project is None:
        return members._say(members.no_store(root, env))
    stamp = _stamp(now)
    with _writing(project) as conn:
        chat = msg_store.chat_member(conn, member)
        if chat is None or chat.state != 'pending' or members._sha(chat.label) != label_hash or (
                members._expired(chat, stamp) and not args.no):
            return members._say(LOOK_AGAIN)
        if not args.no and msg_store.was_revoked(conn, chat.thread_hash):
            return members._say(SHUT_OUT)
        if args.no:
            members._ended(conn, chat, 'left', stamp, members.REFUSED)
            said = [REFUSED.format(chat=members._clean(msg_store.chat_named(chat)), minutes=JOIN_QUIET_MINUTES)]
        else:
            said = members.let_in(conn, project, chat, msg_trust.BY_PRESS, now)
    print(*said, sep='\n')
    tell_windows(project, f"{stamp} {member} {'refused' if args.no else 'let in'}")
    if not args.no:  # after the commit: the woken chat needs the lock, and reads its row
        once_saved(lambda: print(ring.RUNG if ring.ring_admitted(env, project, chat, now) else NOT_RUNG))
    return 0
