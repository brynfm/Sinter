"""How the offer of the coordinator's seat reads: to the chat it was made to, for all on the board, and to the mod. Reads
only. Part of sessions.py, one module per area."""
from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from datetime import datetime, timedelta
from pathlib import Path

import role_identity as identity
import sessions_msg_store as msg_store
import sessions_msg_trust as msg_trust
import sessions_role_store as roles
import sessions_seat_move as moves
import sessions_seat_silent as silent
import sessions_store as store
from sessions_base import _parse_moment, Record, Refusal
from sessions_files import _reading
from sessions_role_store import COORDINATOR
from sessions_seat import CLAUDE
from sessions_transcript import find_transcript

SHOWN_HOURS = 24  # how long the board names the last offer
BY_CLAUDE = 'sessions.py role claim coordinator'
BY_TOOL = "`sessions`, Sinter's tool, with the verb take_seat"
TO_YOU = "The coordinator hands you this project's seat, until {time}: {way}."
TO_YOU_BY_USER = "The user hands you this project's coordinator's seat {by}, until {time}: {way}."
TO_BACKUP = ('You are the backup coordinator the user picked, and the coordinator does not answer. Its seat is offered to you until '
             '{time}: {way}.')
FROM_YOU = ("The coordinator's seat went to {name} at {time}, the user's backup, because this chat did not answer ({kind}). It "
            'coordinates now, not this chat. Do not take it back: the user can.')
WHY = {silent.CLOSED: '{name} was closed', silent.LIMIT: '{name} was at its limit until {time}',
       silent.SILENT: '{name} gave no sign since {time}'}
DID_NOT_ANSWER = '{name} did not answer'
YOU_TOOK = 'You are the backup the user picked: {why}.'
IN_PERSON = {moves.PRESS: 'by a press in VS Code', moves.TYPED: 'by a code typed in a terminal'}
OFFERED = ("The coordinator's seat is offered to {name}{by} until {time}; {keeps} until that chat has taken it, with {way}.")
HOLDER_KEEPS, NOBODY_KEEPS = 'its holder keeps it', 'nobody holds it'
MOVED = "The coordinator's seat went from {former} to {name}, offered at {time}{let_in}."
MOVED_BY_USER = "The coordinator's seat went from {former} to {name}{by}, at {time}{let_in}."
MOVED_TO_BACKUP = "The coordinator's seat went from {former} to {name}, your backup, at {time}: {why}{let_in}."
BACKUP_HOLDS = 'Coordinator: {name}, your backup, since {time}: {why}{let_in}.'
BY_YOU = {moves.PRESS: ' by your press', moves.TYPED: ' by your typed code', moves.BACKUP: ', your backup,'}
OVER = "The offer of the coordinator's seat to {name} at {time} is over: {why}."
CODE, TRUST, START, PRESS = 'code', 'trust', 'start', 'press'
LET_IN = {CODE: '; you let that chat in with a code',
          TRUST: "; that chat was let in by the folder's trust switch: you may never have looked at it",
          START: ', started by your press', PRESS: '; you let that chat in with a press in VS Code', None: ''}
UNPROVEN = 'Which chat this is cannot be told yet: ask again.'
SeatData = dict[str, dict[str, object] | None]  # {open, last}: one of them, the other None


def to_chat(conn: store.Connection, chat: str, now: datetime) -> list[str]:
    """What the chat with the open offer is told, and one outside Claude that the backup replaced, until it uses messages again;
    none for every other."""
    move = moves.open_move(conn, now)
    if move is None or move.to != chat:
        return _replaced(conn, chat, now)
    way = f'run {BY_CLAUDE}' if move.harness == CLAUDE else f'call {BY_TOOL}'
    if move.by == moves.BACKUP:
        return [TO_BACKUP.format(time=moves.clock(move.ends), way=way)]
    return [(TO_YOU_BY_USER if move.by in moves.BY_USER else TO_YOU).format(
        by=IN_PERSON.get(move.by), time=moves.clock(move.ends), way=way)]


def _replaced(conn: store.Connection, chat: str, now: datetime) -> list[str]:
    move, since = moves.newest(conn), backup_since(conn)
    former = moves.former_holder(conn, move) if move is not None and since is not None else None
    if move is None or since is None or former is None or silent.chat_of(conn, former)[0] != chat:
        return []
    used = _parse_moment(msg_store.last_use(conn, chat))
    return [FROM_YOU.format(name=move.to, time=moves.clock_day(since, now), kind=move.backup['kind'])] if used is None or used <= since else []


def backup_since(conn: store.Connection) -> datetime | None:
    """Since when the backup holds the seat it took by itself; None: it does not."""
    move, seat = moves.newest(conn), roles.binding(conn, COORDINATOR)
    if move is None or move.by != moves.BACKUP or move.state != moves.DONE or seat is None or seat.holder != move.taken_by:
        return None
    return moves._moment(seat.since)


def why_moved(name: str, move: moves.Move, now: datetime) -> str:
    """Why the backup came, in words of our own: the row's are never passed on. `name`: the former holder's."""
    moment = _parse_moment(move.backup['episode'])
    words = WHY.get(move.backup['kind'], DID_NOT_ANSWER)
    if moment is None and '{time}' in words:
        words = DID_NOT_ANSWER
    return words.format(name=name, time=moves.clock_day(moment, now) if moment is not None else '')


def backup_holds(conn: store.Connection, project: Path, now: datetime) -> str | None:
    """Who coordinates since when and why, as long as the backup that took the seat by itself holds it."""
    move, since = moves.newest(conn), backup_since(conn)
    if move is None or since is None:
        return None
    return _of_backup(BACKUP_HOLDS, conn, project, move, moves.clock_day(since, now), now)


def _of_backup(text: str, conn: store.Connection, project: Path, move: moves.Move, time: str, now: datetime) -> str:
    former = _former_name(conn, project, move)
    return text.format(name=moves.chat_shown(conn, project, move.to, move.harness), former=former, time=time,
                       why=why_moved(former, move, now), let_in=LET_IN[_let_in(conn, move)])


def to_taker(project: Path, now: datetime) -> str:
    """The first line for the backup that just took the seat."""
    with _reading(project) as conn:
        move = moves.newest(conn) if conn is not None else None
        assert conn is not None and move is not None and move.by == moves.BACKUP  # it took it by this row
        return YOU_TOOK.format(why=why_moved(_former_name(conn, project, move), move, now))


def to_session(project: Path, session_id: str, now: datetime) -> list[str]:
    """to_chat for a Claude chat, by its conversation."""
    with _reading(project) as conn:
        row = store.key_of(conn, session_id) if conn is not None and session_id else None
        return to_chat(conn, str(row), now) if conn is not None and row is not None else []


def seat_lines(conn: store.Connection, project: Path, now: datetime) -> list[str]:
    """For all: the open offer, else the last one for a day, or as long as the backup holds the seat by it."""
    if (held := backup_holds(conn, project, now)) is not None:
        return [held]
    move = _shown(conn, now)
    if move is None:
        return []
    name = moves.chat_shown(conn, project, move.to, move.harness)
    if moves.open_move(conn, now) is not None:
        way = BY_CLAUDE if move.harness == CLAUDE else BY_TOOL
        keeps = NOBODY_KEEPS if moves.former_holder(conn, move) is None else HOLDER_KEEPS
        return [OFFERED.format(name=name, by=BY_YOU.get(move.by, ''), time=moves.clock(move.ends), keeps=keeps, way=way)]
    time, why = moves.clock(move.made), moves.why_over(conn, move, now)
    if why is not None:
        return [OVER.format(name=name, time=time, why=why)]
    if move.by == moves.BACKUP:
        return [_of_backup(MOVED_TO_BACKUP, conn, project, move, time, now)]
    let_in, is_by_user = _let_in(conn, move), move.by in moves.BY_USER
    return [(MOVED_BY_USER if is_by_user else MOVED).format(  # the same act started the chat too: said once
        former=_former_name(conn, project, move), name=name, time=time, by=BY_YOU.get(move.by),
        let_in='' if is_by_user and let_in == START else LET_IN[let_in])]


def board_lines(project: Path, now: datetime) -> list[str]:
    with _reading(project) as conn:
        return seat_lines(conn, project, now) if conn is not None else []


def board_seat(project: Path, now: datetime) -> SeatData | None:
    """seat_lines as data; None: nothing to show."""
    with _reading(project) as conn:
        move = _shown(conn, now) if conn is not None else None
        return _as_data(conn, project, move, now) if conn is not None and move is not None else None


def _as_data(conn: store.Connection, project: Path, move: moves.Move, now: datetime) -> SeatData:
    """`pressed`: the user moved it, not the holder, by a press or a typed code. `backup`, there where it is so: neither did."""
    about = {'pressed': move.by in moves.BY_USER, 'to': move.to or None, 'tool': move.harness, 'name': moves.chat_shown(conn, project, move.to, move.harness),
             **({'backup': True} if move.by == moves.BACKUP else {})}
    if moves.open_move(conn, now) is not None:
        return {'open': {**about, 'ends': move.ends}, 'last': None}
    return {'open': None, 'last': {**about, 'letIn': _let_in(conn, move), 'by': _former_name(conn, project, move),
                                   'at': move.made, 'why': moves.why_over(conn, move, now)}}


def offered_seat(root: Path, project: Path, records: list[Record] | None, now: datetime) -> SeatData | None:
    """board_seat for VS Code's windows. `open` also says who offers (`by`), when it was made (`at`: `last.at` of the same
    offer) and `closedClaude`; `last` whether its sentence is true still (`holds`): the chat it names holds the seat, or
    nobody does; both `typed`: the user moved it by a code typed in a terminal, not by a press.
    `records`: every chat's (Caller.every_record)."""
    with _reading(project) as conn:
        move = _shown(conn, now) if conn is not None else None
        if conn is None or move is None:
            return None
        data = _as_data(conn, project, move, now)
        if data['open'] is not None:
            data['open'].update(typed=move.by == moves.TYPED, at=move.made, by=_former_name(conn, project, move),
                                closedClaude=_closed_claude(conn, root, records, move))
        elif data['last'] is not None:
            seat, named = moves.known_seat(conn), move.taken_by if move.state == moves.DONE else moves.former_holder(conn, move)
            data['last'].update(typed=move.by == moves.TYPED, holds=(seat.member if seat is not None else None) == named)
        return data


def _closed_claude(conn: store.Connection, root: Path, records: list[Record] | None, move: moves.Move) -> str | None:
    return closed_conversation(conn, root, records, move.to) if move.harness == CLAUDE and move.to else None


def closed_conversation(conn: store.Connection, root: Path, records: list[Record] | None, chat: str) -> str | None:
    """The conversation Claude Code resumes for that Claude chat; None: it runs, that cannot be told, or there is nothing to
    resume."""
    from sessions_role_seat import claude_chat_open  # call time: it sits above this part
    conversation = store.conversation_of(conn, int(chat))
    if conversation is None or find_transcript(root, conversation) is None:
        return None
    return conversation if claude_chat_open(conn, chat, records) is False else None


def run_seat_move(project: Path, env: Mapping[str, str], now: datetime) -> int:
    """`role seat-move --json`, the mod's look: whether the open offer is the calling Claude chat's, and whether its own
    offer was taken. Of another chat's offer it says nothing. `by`, where the user moves the seat to the caller: one of moves.BY_USER.
    `wake`, where it stands: when the caller, a coordinator that gave no sign for long, was asked for one."""
    from sessions_seat_look import is_waking, woken_at  # call time: it sits above this part
    made, by, handed, wake = None, None, None, None
    with _reading(project) as conn:
        move = moves.newest(conn) if conn is not None else None
        if conn is not None and (move is not None or is_waking(conn)):
            caller = identity.resolve(env, project, identity.read_walk(), conn)
            rows = set(map(str, caller.session_rows))
            wake = woken_at(conn, rows, now)
        if conn is not None and move is not None:
            is_open = moves.open_move(conn, now) is not None
            # An answer counts as a look, and the offer would pass unseen. Claude Code may still write the record that
            # proves a chat opened a moment ago; its session id alone, no proof, says whose offer it is.
            is_named = move.to not in rows and move.to == str(store.key_of(conn, env.get(identity.SESSION_ENV, '')))
            if is_open and (not caller.walk_readable or is_named):
                raise Refusal(UNPROVEN)
            made = move.made if is_open and move.harness == CLAUDE and move.to in rows else None
            by = move.by if made is not None and move.by in moves.BY_USER else None
            handed = _handed(conn, move, rows, now)
    print(json.dumps({'mine': made is not None, 'made': made, 'handed': handed,
                      **{name: value for name, value in (('by', by), ('wake', wake)) if value is not None}}))
    return 0


def _handed(conn: store.Connection, move: moves.Move, rows: Collection[str], now: datetime) -> dict[str, str] | None:
    """Who has the seat since when, while the taker still holds it and the caller is who had it. `at`: with its day once that is
    past, as a chat may be opened weeks later. `by`: how it went, of moves.BY_USER where the user moved it; BACKUP: with `because`,
    one of silent.KINDS."""
    seat = roles.binding(conn, COORDINATOR)
    if (move.state != moves.DONE or not move.to or moves.former_holder(conn, move) not in rows or seat is None
            or seat.holder != move.taken_by):
        return None
    return {'id': move.to, 'at': moves.clock_day(moves._moment(seat.since), now), 'by': move.by,
            **({'because': move.backup['kind']} if move.by == moves.BACKUP and move.backup['kind'] in silent.KINDS else {})}


def _shown(conn: store.Connection, now: datetime) -> moves.Move | None:
    """The newest offer while the board names it."""
    move = moves.newest(conn)
    return move if move is not None and now < moves._moment(move.made) + timedelta(hours=SHOWN_HOURS) else None


def _former_name(conn: store.Connection, project: Path, move: moves.Move) -> str:
    former = moves.former_holder(conn, move)
    if former is None:
        return moves.NOBODY
    member = roles.member(conn, COORDINATOR, former)
    if member is not None and member.harness != CLAUDE:
        return moves.chat_shown(conn, project, member.chat_member or former, member.harness)
    return moves.chat_shown(conn, project, former, CLAUDE)


def _let_in(conn: store.Connection, move: moves.Move) -> str | None:
    """How the chat came to this project's messages; None: a Claude chat that was there, which nobody lets in."""
    if move.is_by_start():
        return START
    return chat_let_in(conn, move.to) if move.harness != CLAUDE else None


def chat_let_in(conn: store.Connection, chat_id: str) -> str | None:
    chat = msg_store.chat_member(conn, chat_id)
    ways = {msg_trust.BY_TRUST: TRUST, msg_trust.BY_START: START, msg_trust.BY_PRESS: PRESS}
    return ways.get(chat.admitted_by or '', CODE) if chat is not None else None
