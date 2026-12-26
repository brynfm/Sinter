"""An offered Codex chat joins this project's messages without a code, by the user's press on the offer: the record the
press leaves before the program starts, and `join_started` of Sinter's tool, which asks for that record and uses it up. It
gives what a code gives, never a role or the seat. What cannot be told leaves the code as the way. Part of sessions.py, one
module per area."""
from __future__ import annotations

import os
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import role_identity as identity
import sessions_msg_members as members
import sessions_msg_store as msg_store
import sessions_offer_outside as outside
import sessions_seat_move as moves
import sessions_seat_start as starts
import sessions_seat_tool as seat_tool
import sessions_store as store
from sessions_base import _stamp, Refusal
from sessions_files import _writing
from sessions_merge_names import merged_away_line

JOIN = 'join'  # the record's purpose
CODE_WAY = ' A code can still let this chat in: msg join.'
NOT_SEEN = "Refused: Sinter cannot see that the user's press on an offer started this chat to let it in." + CODE_WAY
WAS_REVOKED = 'Refused: this chat was thrown out of this project, so no press lets it in.' + CODE_WAY
IS_OVER = 'Refused: the offer that started this chat is over, or was answered by another chat.' + CODE_WAY
NOT_SAVED = 'Refused: Sinter could not save that this chat is in, and a press lets a chat in only once.' + CODE_WAY
IS_IN = 'This chat is a member here already ({member}). Nothing changed.'
JOINED = "joined {label} ({member}): the user's press let this chat in"


# -- the press -----------------------------------------------------------------------------------------------------------

def may_let_in(env: Mapping[str, str], uuid: str) -> bool:
    """What the question promises, as far as files tell: no program is asked for its options, so the start may still have to
    leave the chat to its code."""
    try:
        starts.program(outside.CODEX, env, lambda *_: starts.NO_DAEMON)
        starts._entries()
    except (Refusal, OSError):
        return False
    return not starts.was_used(uuid)


def program(env: Mapping[str, str]) -> tuple[list[str] | None, bool]:
    """The Codex whose chat can be known again; None: the chat starts as ever and needs a code. Also whether another Codex
    would help. It runs Codex once: never inside a write."""
    try:
        return starts.program(outside.CODEX, env), False
    except Refusal as refusal:
        return None, isinstance(refusal, starts.WrongProgram)


def record(project: Path, uuid: str, argv: list[str], now: datetime, how: str = starts.TERMINAL) -> bool:
    """Before the program and the offer's row: alone it opens nothing. False where it cannot be written, or an earlier start of
    this offer was used up. An unused one goes: the newest press counts."""
    walk = identity.read_walk()
    if not walk:
        return False
    try:
        starts.drop(uuid)
        starts.write(starts.Start(uuid, JOIN, os.path.realpath(project), walk[0].pid, walk[0].created, argv[0],
                                  argv[1] if len(argv) == 2 else '', now.strftime(moves.STAMP), how))
    except OSError:  # FileExistsError too
        return False
    return True


# -- the tool's verb -----------------------------------------------------------------------------------------------------

def run_join_started(root: Path, env: Mapping[str, str], now: datetime, given: members.ChatHash) -> int:
    project = members._project(root, env, given)
    if project is None:
        raise Refusal(members.no_store(root, env, given))
    start, used = starts.started_above(identity.read_walk(), JOIN, project), list[starts.Start]()
    try:
        with _writing(project) as conn:
            said = _let_in(conn, project, given, now, start, used)
    except (Refusal, store.StoreError):
        if not used:
            raise
        raise Refusal(NOT_SAVED) from None
    print(*said, sep='\n')
    return 0


def _let_in(conn: store.Connection, project: Path, given: members.ChatHash, now: datetime, start: starts.Start | None,
            used: list[starts.Start]) -> list[str]:
    """One write. All that can refuse is asked before the start is used up; `used` gets it at that moment."""
    row = msg_store.chat_member_by_thread(conn, given.value)
    if row is not None and row.state == 'member':
        return [IS_IN.format(member=row.member_id)]
    if start is None:
        raise Refusal(NOT_SEEN)
    if msg_store.was_revoked(conn, given.value):
        raise Refusal(WAS_REVOKED)
    offer = outside.begun_codex(conn, start.uuid, now)
    if offer is None:
        raise Refusal(IS_OVER)
    chat, stamp = row.member_id if row is not None else msg_store.mint_codex_id(conn), _stamp(now)
    problem = members._label_refusal(conn, project, offer.name, chat, stamp, given.folder)
    if problem is not None:
        raise Refusal(f'Refused: {problem}.{CODE_WAY}')
    if not starts.use(start):
        raise Refusal(NOT_SEEN)
    used.append(start)
    seat_tool.admit_started(conn, given, row, chat, offer.name, stamp)
    untold = outside.close_offer(conn, project, offer, chat, offer.name, now)
    merged_away = merged_away_line(conn, offer.name, now, lambda line: members._holds_private(project, line))
    return [JOINED.format(label=offer.name, member=chat), members.ADMITTED, *filter(None, (merged_away, untold))]
