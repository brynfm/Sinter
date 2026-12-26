"""The coordinator's seat on its way to another chat, there or yet to be started: the project's one offer, and taking it. The holder keeps
the seat until the other chat has it, so an offer nobody takes changes nothing. No other module reads or writes the row.
Part of sessions.py, one module per area."""
from __future__ import annotations

import dataclasses
import json
import re
import uuid
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import role_identity as identity
import sessions_msg_store as msg_store
import sessions_role_store as roles
import sessions_store as store
from sessions_base import DATABASE
from sessions_coordination import _coordinator_from, Coordinator
from sessions_coordinator_store import SEAT_FROM
from sessions_files import _reading, write_atomic
from sessions_role_store import COORDINATOR
from sessions_seat import CLAUDE, Seat, seat_name, seat_of

SEAT_MOVE_MINUTES = 10  # an offer's life
SEAT_MOVES_PER_HOUR = 6  # each offer wakes a chat
MOVE_KEY = 'seat_move'  # settings: the newest offer, kept after its end
OFFERED, DONE, ENDED = 'offered', 'done', 'ended'
STAMP = '%Y-%m-%dT%H:%M:%S%z'  # the role log's
NUDGE_FILE = 'seat.stamp'  # beside the store: a change makes every Claude chat's mod ask whether the offer is its own
MARK_FILE = 'backup.stamp'  # beside the store: a backup is picked, and when it was last looked at. It decides nothing.
TRIED_FILE = 'backup.tried'  # beside it: when a look last began, one that could tell nothing too
DOUBT_FILE = 'backup.doubt'  # beside it: since when no look can tell, and why; none once one can
NEW_CHATS = (CLAUDE, 'codex')  # the tools `launch` starts a chat of for the seat
START_KEYS = {'uuid', 'started', 'config', 'asked'}
BACKUP_KEYS = {'kind', 'episode', 'key', 'rings', 'rung'}
START_ID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
PRESS = 'press'  # Move.by: the user's press in VS Code, not the holder
TYPED = 'typed'  # Move.by: the user's typed code in a terminal
BACKUP = 'backup'  # Move.by: nobody at that moment; the user picked the chat beforehand (sessions_seat_backup)
BY_USER = (PRESS, TYPED)  # neither needs a holder: they move an empty seat, a reserved one, and one whose chat has left
ASKED = 'asked'  # the log's `press` of a move no question led to
TOOL = 'tool'  # `take`'s proof of a chat that Sinter's tool for Codex names

NOT_TAKEN = 'nobody took it in time'
CLOCK_BACK = 'the clock was set back since'
MOVED_ON = 'the seat has moved since'
HOLDER_LEFT = 'the chat that offered it has left'
TARGET_LEFT = 'the chat it was offered to has left'
MERGED = 'two chats were merged: ask again'
KEPT = 'its holder keeps it'
CLOSED_EARLY = 'the new chat was closed before it took the seat'
ANSWERS_AGAIN = 'the coordinator answers again'
NOT_NEEDED = 'the backup is not due now'
CANNOT_COME = 'the backup cannot take it now'
NOT_WOKEN = 'the backup could not be woken'
REPICKED = 'the user changed the backup'
UNPROVEN = 'Sinter could not prove that the coordinator does not answer'
STORED = (MERGED, KEPT, CLOSED_EARLY, ANSWERS_AGAIN, NOT_NEEDED, CANNOT_COME, NOT_WOKEN, REPICKED, UNPROVEN)  # the reasons written into a row; the others are worked out when read
UNKNOWN = 'the reason is not known'

TOO_MANY = 'The seat was offered {count} times within an hour. The next offer goes at {time}. Nothing changed.'
NOT_OFFERED = 'The seat cannot be offered now: {why}. Nothing changed.'
HOLDS_ROLE = 'it holds {role}: release {role} first'
STILL_BUSY = 'This chat cannot take the seat: {why}, then take it. The offer stands until {time}.'
NO_OFFER = ("No open offer of the coordinator's seat names this chat. The user says in the coordinator's chat: hand the seat "
            'to it.')
MOVED_BY_USER = 'The user moved the seat meanwhile: it goes to another chat.'
REPLACED = ('This start was replaced by a newer offer, so this chat does not get the seat. The user presses the newest question, or '
            "asks in the coordinator's chat again.")
DOUBT = ('Sinter cannot prove now that the coordinator does not answer, so the seat stays with it. If it still does not answer, '
         'you are asked again.')
OVER = "The offer of the coordinator's seat to this chat is over: {why}. "
STAYED = 'The seat stayed with {name}: ask there again.'
ELSEWHERE = 'The seat is with {name} now: ask there.'
USED_UP = 'This start is used up. '
NEW_CHAT = 'a new {tool} chat'
NOBODY = 'nobody'  # in place of the former holder's name
VACANT = 'Nobody holds the seat now: ask the user.'


@dataclass(frozen=True)
class Move:
    revision: int  # the seat's when offered; 0: held by the record alone, no binding
    holder: str  # the member id; '': nobody, BY_USER alone; revision 0: _key of the record's holder
    to: str  # a Claude chat's row, a Codex chat's chat_members id; '': a new chat, until it has taken the seat
    harness: str  # the target's
    by: str  # how the holder was proven, or one of BY_USER
    made: str
    ends: str
    state: str
    why: str  # of an end other than taking
    tip: str | None  # main's, for the claim: the taker may be unable to run git
    facts: dict
    text: str
    taken_by: str  # the new holder's member id
    proof: str  # how the taker was proven
    # uuid: the one start this offer allows; started: '' or when the user pressed; config: the account folder it runs on;
    # asked: `to` as offered. {}: a row from before
    start: dict = field(default_factory=dict)
    # BACKUP alone. kind, episode: why the holder could not answer, as sessions_seat_silent tells it; key: key_part of the row it
    # replaced; rings: how often its chat was rung, rung: whether that worked
    backup: dict = field(default_factory=dict)

    @property
    def start_uuid(self) -> str:
        return str(self.start.get('uuid', ''))

    @property
    def started(self) -> str:
        return str(self.start.get('started', ''))

    @property
    def asked(self) -> str:
        return str(self.start.get('asked', ''))

    def is_by_start(self) -> bool:
        """Whether the chat the user's press started took the seat, not the chat first named."""
        return self.state == DONE and bool(self.started) and self.to != self.asked


@dataclass(frozen=True)
class Taken:
    move: Move
    revision: int  # the seat's now
    member: str  # the new holder's member id
    former: str  # who wrote the note: the old holder's member id, or Sinter where nobody held the seat


# -- the row ---------------------------------------------------------------------------------------------------------

def newest(conn: store.Connection) -> Move | None:
    """The newest offer, open or over; None: none was made, or the row is damaged."""
    try:
        found = store.get_setting(conn, MOVE_KEY)
        move = Move(**found) if isinstance(found, dict) else None
        if move is None or not _is_whole(move):
            return None
        _moment(move.made), _moment(move.ends)
        return move
    except (TypeError, ValueError):
        return None


def _is_whole(move: Move) -> bool:
    texts = (move.holder, move.to, move.harness, move.by, move.made, move.ends, move.why, move.text, move.taken_by,
             move.proof)
    return (type(move.revision) is int and move.revision >= 0 and all(isinstance(text, str) for text in texts)
            and isinstance(move.facts, dict) and (move.tip is None or isinstance(move.tip, str))
            and move.state in (OFFERED, DONE, ENDED) and _is_start(move) and _is_backup(move))


def _is_backup(move: Move) -> bool:
    if move.by != BACKUP:
        return move.backup == {}
    said = move.backup
    return (isinstance(said, dict) and said.keys() == BACKUP_KEYS and isinstance(said['kind'], str) and isinstance(said['episode'], str)
            and isinstance(said['key'], list | None) and type(said['rings']) is int and type(said['rung']) is bool)


def _is_start(move: Move) -> bool:
    start = move.start
    if start == {}:
        return move.to != ''
    if not isinstance(start, dict) or start.keys() != START_KEYS or not all(isinstance(each, str) for each in start.values()):
        return False
    if start['started']:
        _moment(start['started'])
    return START_ID.fullmatch(start['uuid']) is not None and (move.to != '' or move.harness in NEW_CHATS)


def key_part(conn: store.Connection, now: datetime) -> list | None:
    """What the newest offer adds to seat_key (sessions_seat_press). The backup's adds what stood before it, so that the user's
    press on a question already on the screen holds."""
    move = newest(conn)
    if move is None or move.by == BACKUP:
        return move.backup['key'] if move is not None else None
    return [move.start_uuid, move.made, move.started, move.state, why_over(conn, move, now)]


def open_move(conn: store.Connection, now: datetime) -> Move | None:
    """The offer that can be taken now. The store alone is read: a holder that closed its window keeps its offer."""
    move = newest(conn)
    return move if move is not None and move.state == OFFERED and why_over(conn, move, now) is None else None


def why_over(conn: store.Connection, move: Move, now: datetime) -> str | None:
    """Why `move` can no longer be taken; None: it can, or it was. A row's own words are never passed on: whatever writes
    the store would speak to the user in Sinter's name."""
    if move.state == ENDED:
        return move.why if move.why in STORED else UNKNOWN
    if move.state != OFFERED:
        return None
    if now < _moment(move.made):
        return CLOCK_BACK
    return NOT_TAKEN if now >= _moment(move.ends) else _why_void(conn, move)


def _why_void(conn: store.Connection, move: Move) -> str | None:
    seat = roles.binding(conn, COORDINATOR)
    if move.revision:
        is_same = seat is not None and (seat.revision, seat.holder or '') == (move.revision, move.holder)
    else:
        record = _record(conn)
        is_same = seat is None and record is not None and _key(record) == move.holder
    former = former_holder(conn, move) if is_same else None
    if not is_same or former is None and move.by not in BY_USER:
        return MOVED_ON
    if former is not None and move.by not in BY_USER and has_left(conn, former):
        return HOLDER_LEFT
    return TARGET_LEFT if _is_target_gone(conn, move) else None


def has_left(conn: store.Connection, member_id: str) -> bool:
    member = roles.member(conn, COORDINATOR, member_id)
    return member is not None and (member.left_at is not None or msg_store.chat_gone(conn, member.chat_member))


def _is_target_gone(conn: store.Connection, move: Move) -> bool:
    if not move.to:
        return False
    member = role_member(conn, move.to, move.harness)
    if member is not None and member.left_at is not None:
        return True
    if move.harness != CLAUDE:
        return msg_store.chat_gone(conn, move.to)
    return not move.to.isdecimal() or store.conversation_of(conn, int(move.to)) is None


def former_holder(conn: store.Connection, move: Move) -> str | None:
    """The member id of the chat that had the seat; None: nobody had it, or a record's holder that has no row here."""
    if move.revision:
        return move.holder or None
    try:
        row = store.key_of(conn, str(json.loads(move.holder)[0]))
    except (ValueError, LookupError, TypeError):
        return None
    return str(row) if row is not None else None


def known_seat(conn: store.Connection) -> Seat | None:
    """seat_of, but None for a record's holder that has no row here: nobody can ask there."""
    seat = seat_of(conn)
    return seat if seat is not None and (seat.revision or store.key_of(conn, seat.conversation or '') is not None) else None


def role_member(conn: store.Connection, chat: str, harness: str) -> roles.Member | None:
    """The chat's member of the coordinator's role, left or not."""
    if harness == CLAUDE:
        return roles.member(conn, COORDINATOR, chat)
    found = [member for member in roles.members(conn, COORDINATOR) if member.chat_member == chat]
    return next((member for member in found if member.left_at is None), found[-1] if found else None)


def _record(conn: store.Connection) -> Coordinator | None:
    return _coordinator_from(store.read_coordinator(conn))


def _key(record: Coordinator) -> str:
    return json.dumps([record.holder, record.pid, record.proc_start])


def _moment(stamp: str) -> datetime:
    return datetime.strptime(stamp, STAMP)


def clock(stamp: str) -> str:
    """A stamp as the user's own clock shows it."""
    return _moment(stamp).astimezone().strftime('%H:%M')


def clock_day(moment: datetime, now: datetime) -> str:
    """As `clock`, with its day where that is another one."""
    local = moment.astimezone()
    return local.strftime('%H:%M' if local.date() == now.astimezone().date() else '%Y-%m-%d %H:%M')


def _write(conn: store.Connection, move: Move) -> Move:
    row = dataclasses.asdict(move)
    store.set_setting(conn, MOVE_KEY, row if move.backup else {name: value for name, value in row.items() if name != 'backup'})
    return move


# -- offering --------------------------------------------------------------------------------------------------------

def too_many(conn: store.Connection, now: datetime) -> str | None:
    """Why no further offer is made now. The backup's have a limit of their own, and use none of the holder's up."""
    with store.classified(conn.path):
        rows = conn.execute("SELECT at FROM role_log WHERE role = ? AND action = 'offer' AND json_extract(detail, '$.by') IS NOT ? "
                            'ORDER BY rowid DESC LIMIT ?', (COORDINATOR, BACKUP, SEAT_MOVES_PER_HOUR)).fetchall()
    recent = [made for (at,) in rows if (made := _moment(at)) > now - timedelta(hours=1)]
    if len(recent) < SEAT_MOVES_PER_HOUR:
        return None
    return TOO_MANY.format(count=len(recent), time=clock((min(recent) + timedelta(hours=1)).strftime(STAMP)))


def offer(conn: store.Connection, now: datetime, *, to: str, harness: str, by: str, tip: str | None,
          facts: Mapping[str, object], text: str, config: str = '', because: str = '',
          episode: str = '', looked: str = '') -> Move | str:
    """The seat offered to chat `to` ('': a new one) in place of any other offer, in the caller's write, which proved the
    holder there, or the user (`by` of BY_USER). `config`: the account folder a started chat runs on. `because`: why Sinter
    asked the user, or why the backup comes, with `episode` (Move.backup) and who looked. A text: why not, nothing written."""
    if by == BACKUP and open_move(conn, now) is not None:  # never in the place of one a chat or the user made
        return NOT_OFFERED.format(why=MOVED_ON)
    if by not in (*BY_USER, BACKUP) and (refusal := too_many(conn, now)) is not None:
        return refusal
    seat, record = roles.binding(conn, COORDINATOR), _record(conn)
    if seat is not None and (seat.holder is not None or by in BY_USER):
        revision, holder = seat.revision, seat.holder or ''
    elif seat is None and record is not None:
        revision, holder = 0, _key(record)
    else:
        return NOT_OFFERED.format(why=MOVED_ON)
    made, ends = now.strftime(STAMP), (now + timedelta(minutes=SEAT_MOVE_MINUTES)).strftime(STAMP)
    move = Move(revision, holder, to, harness, by, made, ends, OFFERED, '', tip, dict(facts), text, '', '',
                {'uuid': str(uuid.uuid4()), 'started': '', 'config': config, 'asked': to},
                {'kind': because, 'episode': episode, 'key': key_part(conn, now), 'rings': 1, 'rung': harness == CLAUDE}
                if by == BACKUP else {})
    if (why := _why_void(conn, move)) is not None:
        return NOT_OFFERED.format(why=why)
    roles.log(conn, made, COORDINATOR, revision, former_holder(conn, move), 'offer',
              {**_target_logged(move), 'by': by, 'ends': ends, **({'press': because or ASKED} if by in BY_USER else {}),
               **({'because': because, 'looked': looked} if by == BACKUP else {})})
    return _write(conn, move)


def renew(conn: store.Connection, move: Move, now: datetime, **backup: object) -> Move | None:
    """The backup's offer `move` for SEAT_MOVE_MINUTES more, in the caller's write. None, nothing written: the row is not that very
    offer any more. `made` stays: what the holder did since the offer is counted from it."""
    if move.by != BACKUP or newest(conn) != move or open_move(conn, now) is None:
        return None
    return _write(conn, dataclasses.replace(move, ends=(now + timedelta(minutes=SEAT_MOVE_MINUTES)).strftime(STAMP),
                                            backup={**move.backup, **backup}))


def rung(conn: store.Connection, start_uuid: str) -> None:
    """The ring for the backup's offer of that id has reached its chat."""
    move = newest(conn)
    if move is not None and move.by == BACKUP and move.start_uuid == start_uuid:
        _write(conn, dataclasses.replace(move, backup={**move.backup, 'rung': True}))


def end(conn: store.Connection, move: Move, why: str, now: datetime) -> None:
    """The holder takes its offer back, the chat started for it has closed, or the backup is not needed: with `press` or by
    BACKUP, the log's line is no sign of the holder it stands under."""
    _write(conn, dataclasses.replace(move, state=ENDED, why=why))
    roles.log(conn, now.strftime(STAMP), COORDINATOR, move.revision, former_holder(conn, move), 'offer ended',
              {**_target_logged(move), 'why': why, **({'press': ASKED} if move.by in BY_USER and why != KEPT else {}),
               **({'by': BACKUP} if move.by == BACKUP and why != KEPT else {})})


def _target_logged(move: Move) -> dict[str, str | None]:
    return {'to': move.to} if move.to else {'to': None, 'new': move.harness, 'start': move.start_uuid}


# -- a chat the user's press starts ----------------------------------------------------------------------------------

def press(conn: store.Connection, move: Move, now: datetime) -> Move:
    """The start of open `move`, once, in the caller's write. Its time runs anew: the new chat may ask the user to sign in
    or to trust the folder first."""
    return _write(conn, dataclasses.replace(move, start={**move.start, 'started': now.strftime(STAMP)},
                                            ends=(now + timedelta(minutes=SEAT_MOVE_MINUTES)).strftime(STAMP)))


def unpress(conn: store.Connection, pressed: Move, before: Move) -> bool:
    """No program came up: `before` again, while the row is still the one `press` wrote."""
    if newest(conn) != pressed:
        return False
    _write(conn, before)
    return True


def end_started(conn: store.Connection, start_uuid: str, now: datetime) -> bool:
    """The started chat is gone: an offer to it alone is over. One that names a chat stays: that chat can still take it."""
    move = open_move(conn, now)
    if move is None or move.to or not move.started or move.start_uuid != start_uuid:
        return False
    end(conn, move, CLOSED_EARLY, now)
    return True


def merged(conn: store.Connection, gone: str, into: str) -> None:
    """Row `gone` merges into `into` (roles.repoint, before `gone` goes): an open offer from or to either is over, and one
    that is over names the row that stays."""
    move = newest(conn)
    if move is None or not {gone, into} & {move.to, move.asked, move.taken_by, former_holder(conn, move)}:
        return
    renamed = dataclasses.replace(move, to=into if move.to == gone else move.to,
                                  holder=into if move.holder == gone else move.holder,
                                  taken_by=into if move.taken_by == gone else move.taken_by,
                                  start={**move.start, 'asked': into} if move.asked == gone else move.start)
    _write(conn, dataclasses.replace(renamed, state=ENDED, why=MERGED) if move.state == OFFERED else renamed)


def holds_work(conn: store.Connection, chat: str) -> str | None:
    """A chat with a building role takes no second one: why, or None."""
    from sessions_role_work import is_building  # call time: it sits above this part
    building = [name for name in msg_store.roles_held_by(conn, chat) if is_building(name)]
    return HOLDS_ROLE.format(role=building[0]) if building else None


def tell_target(root: Path, project: Path, env: Mapping[str, str], move: Move) -> bool:
    """Wake the chat the seat was offered to; whether it was told. Called once the offer is saved and its lock is gone."""
    if move.by in (*BY_USER, BACKUP) or move.harness == CLAUDE and move.to:  # the holder may be closed, and asks once it is open
        write_atomic((project / DATABASE).with_name(NUDGE_FILE), move.made)
    if move.harness == CLAUDE and move.to:
        return True
    if not move.to:  # nobody is there to wake: VS Code asks the user
        return True
    import sessions_msg_ring as ring  # call time: it loads what finds and starts programs
    with _reading(project) as conn:
        chat = msg_store.chat_member(conn, move.to) if conn is not None else None
    if chat is None or chat.state != 'member' or not ring.ring_seat(env, project, chat, _moment(move.made), move.by == BACKUP):
        return False
    print(ring.RUNG)
    return True


# -- taking ----------------------------------------------------------------------------------------------------------

def take(conn: store.Connection, chat: str, proof: str, now: datetime,
         process: tuple[int | None, str | None] = (None, None), project: Path | None = None,
         start_uuid: str = '', begin: Callable[[], bool] = lambda: True, how: str = '',
         asked: Callable[[store.Connection, Move], str | None] | None = None, root: Path | None = None) -> Taken | str:
    """The seat to `chat` by its open offer, all in the caller's write, which proved the chat there; nothing but the store
    is written. A text: why not, nothing written. `start_uuid`: the start the caller proved this chat came from, by its
    record and the programs above it, never by the id alone. `begin`: called after the last refusal and before the first
    write; False: that start is used up. `how`: how that start was pressed, for the log. `process`: a Claude chat's own, now. `project`: its main
    tree, where the store may lie elsewhere (Sinter's tool). `asked`: an offer by BACKUP needs it (sessions_seat_look.asked_again):
    why its holder keeps the seat; that alone may write, the offer's end. `root`: the taker's Claude config folder, kept for a
    chat outside Claude: until its first command that alone says where it is at home."""
    from sessions_role_seat import SETUP_FIRST, setup_first  # call time, both: they sit above this part
    from sessions_role import _checked_harness
    from sessions_role_release import WRITER
    project = project or identity.project_main(conn.path)
    if setup_first(project, COORDINATOR):
        return SETUP_FIRST
    move = open_move(conn, now)
    is_its_start = move is not None and bool(start_uuid and move.started) and move.start_uuid == start_uuid
    if move is None or not (is_its_start or move.to == chat):
        last = newest(conn)
        is_replaced = bool(start_uuid) and last is not None and last.start_uuid != start_uuid
        return late(conn, project, (chat,), now, start_uuid) or (REPLACED if is_replaced else NO_OFFER)
    if (why := holds_work(conn, chat)) is not None:  # claimed since the offer
        return STILL_BUSY.format(why=why, time=clock(move.ends))
    if move.by == BACKUP and (why := asked(conn, move) if asked is not None else DOUBT) is not None:
        return why
    _checked_harness(move.harness)  # raises before the first write
    stamp, former, revision = now.strftime(STAMP), former_holder(conn, move), move.revision
    if not begin():
        return used_up(conn, project)
    move = dataclasses.replace(move, to=chat)
    if not revision and former is not None:
        revision = _bind(conn, former, stamp)
    member = _joined(conn, move, stamp)
    revision = roles.move_seat(conn, COORDINATOR, revision or None, holder=member, reserved_for=None, fence_hash=None,
                               claim_tip=move.tip, since=stamp)
    if move.harness == CLAUDE and process[0] is not None and process[1] is not None:
        roles.refresh_process(conn, member, process[0], process[1])  # before the record, which copies it
    store.write_coordinator(conn, {**(store.read_coordinator(conn) or {}), **_seat_from(conn, move, root)}, stamp)
    roles.write_note(conn, COORDINATOR, revision, former or WRITER, stamp, move.facts, move.text)
    move = _write(conn, dataclasses.replace(move, state=DONE, taken_by=member, proof=proof))
    roles.log(conn, stamp, COORDINATOR, revision, member, 'claim',
              {'from': former, 'to': member, 'by': move.by, 'proof': proof,
               **({'start': start_uuid, 'how': how} if is_its_start else {})})
    return Taken(move, revision, member, former or WRITER)


def _seat_from(conn: store.Connection, move: Move, root: Path | None) -> dict[str, object]:
    seat = known_seat(conn) if move.harness != CLAUDE and root is not None else None
    if seat is None or root is None:
        return {}
    from sessions_plan_run import runs_from  # call time: it sits above this part
    return {SEAT_FROM: runs_from(root, seat)}


def _bind(conn: store.Connection, former: str, stamp: str) -> int:
    """The seat's first binding, for the holder the record alone named: the move's own from."""
    record = _record(conn)
    assert record is not None  # an open offer of revision 0 was made by it
    if roles.member(conn, COORDINATOR, former) is None:
        start = str(record.proc_start) if record.proc_start is not None else None
        _add(conn, former, int(former), CLAUDE, _label(conn, former, CLAUDE), stamp, (record.pid, start))
    revision = roles.move_seat(conn, COORDINATOR, None, holder=former, reserved_for=None, fence_hash=None,
                               claim_tip=None, since=stamp)
    roles.log(conn, stamp, COORDINATOR, revision, former, 'bound', {'from': None, 'to': former})
    return revision


def _joined(conn: store.Connection, move: Move, stamp: str) -> str:
    """The taker's member id; a chat that is no member yet becomes one."""
    member = role_member(conn, move.to, move.harness)
    if member is not None:
        return member.member_id
    label = _label(conn, move.to, move.harness)
    if move.harness == CLAUDE:
        return _add(conn, move.to, int(move.to), CLAUDE, label, stamp)
    return _add(conn, msg_store.mint_codex_id(conn), None, move.harness, label, stamp, chat=move.to)


def _add(conn: store.Connection, member_id: str, row: int | None, harness: str, label: str, stamp: str,
         process: tuple[int | None, str | None] = (None, None), chat: str | None = None) -> str:
    roles.add_member(conn, roles.Member(COORDINATOR, member_id, row, harness, *process, label, stamp, 'move', None,
                                        chat))
    return member_id


def used_up(conn: store.Connection, project: Path) -> str:
    seat = known_seat(conn)
    return USED_UP + (VACANT if seat is None else STAYED.format(name=_seat_shown(conn, project, seat)))


def _seat_shown(conn: store.Connection, project: Path, seat: Seat) -> str:
    return chat_shown(conn, project, seat.chat or seat.member, seat.harness)


def late(conn: store.Connection, project: Path, chats: Collection[str], now: datetime, start_uuid: str = '') -> str | None:
    """What one of `chats`, or the chat of that start, is told that came too late; None: the newest offer means none of
    them, or one of them took it. The user's own, within its time, is told to all: it may have replaced the backup's."""
    move = newest(conn)
    if move is None or not _means(conn, move, chats, start_uuid):
        is_users = move is not None and not start_uuid and move.by in BY_USER and why_over(conn, move, now) is None
        return MOVED_BY_USER if is_users and move is not None and now < _moment(move.made) + timedelta(minutes=SEAT_MOVE_MINUTES) else None
    seat, why = known_seat(conn), why_over(conn, move, now)
    if why is None:
        if move.state != DONE or move.to in chats or seat is not None and (seat.chat or seat.member) in chats:
            return None
        return VACANT if seat is None else ELSEWHERE.format(name=_seat_shown(conn, project, seat))
    if seat is None:
        return OVER.format(why=why) + VACANT
    said = STAYED if seat.member == former_holder(conn, move) else ELSEWHERE
    return OVER.format(why=why) + said.format(name=_seat_shown(conn, project, seat))


def _means(conn: store.Connection, move: Move, chats: Collection[str], start_uuid: str) -> bool:
    if move.to and move.to in chats or move.asked and move.asked in chats:
        return True
    if not move.started:
        return False
    return move.start_uuid == start_uuid or (move.harness == CLAUDE
                                             and str(store.key_of(conn, move.start_uuid)) in chats)


# -- names -----------------------------------------------------------------------------------------------------------

def chat_shown(conn: store.Connection, project: Path, chat: str, harness: str) -> str:
    """A chat as every text about the seat names it: its id, its label only where that holds no private name."""
    if not chat:
        return NEW_CHAT.format(tool=harness.capitalize())
    return seat_name(project, Seat(chat, harness, _label(conn, chat, harness), chat, None, '', 0), conn)


def _label(conn: store.Connection, chat: str, harness: str) -> str:
    if harness != CLAUDE:
        found = msg_store.chat_member(conn, chat)
        return found.label if found is not None else ''
    with store.classified(conn.path):
        row = (conn.execute('SELECT name FROM sessions WHERE id = ?', (int(chat),)).fetchone()
               if chat.isdecimal() else None)
    member = roles.member(conn, COORDINATOR, chat)
    return str(row[0]) if row is not None and row[0] else member.label if member is not None else ''
