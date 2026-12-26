"""Whether the coordinator can answer, and which chats wait for it: what VS Code's question, the board and go's stop say
(`silent` of `offer --json`). Reads only, but for go's stamp of a chat it stopped and the look it starts. A doubt = it can answer. Part of
sessions.py, one module per area."""
from __future__ import annotations

import contextlib
import io
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sessions_halt as halts
import sessions_msg_members as msg_members
import sessions_msg_store as msg_store
import sessions_msg_unread as unread
import sessions_role_store as roles
import sessions_seat_move as moves
import sessions_store as store
from sessions_agreement import _coordinator_part
from sessions_base import _parse_moment, _stamp, AGREEMENT, DATABASE, process_state, Record, State
from sessions_coordination import CoordinatorRecord, grant_for, record_from
from sessions_files import _reading, agents_running, limits_in, once_saved, SHELF_PREFIX, write_atomic
from sessions_role_store import COORDINATOR
from sessions_seat import CLAUDE, Seat, seat_name, WAY_OUT
from sessions_transcript import find_transcript, read_last_request, RequestNotInTail

StateOf = Callable[[int, 'int | None'], State]
SEAT_LIMIT_MINUTES = 15  # a limit that ends sooner is waited out
SEAT_QUIET_MINUTES = 30  # no sign for so long, and a wait as old
SEAT_WAIT_MINUTES = 5  # so long somebody waits before the user is asked
SAME_WAIT_MINUTES = 60  # a stop within it goes on with the wait before; yesterday's stop makes no wait of today old
WAIT_HOURS = 4  # so long a stop of go counts: nobody still sits on this morning's, and nothing else may ever end it

LOOKS_APART_SECONDS = 60  # a window reads every few seconds while an offer stands, and each reading brings a look
WINDOW = 'window'  # who looked, of `role backup --look`: VS Code

EMPTY, LEFT, CLOSED, LIMIT, SILENT = KINDS = 'empty', 'left', 'closed', 'limit', 'silent'
WAITS_KEY = 'seat_waits'  # settings: the row of a Claude chat go stopped for the coordinator -> when
# What the holder does itself. Other chats' acts stand under its id too: each ring, an admission, a revocation.
OWN_MESSAGE_ACTS = ('send', 'collect', 'join', 'inbox', 'done')

NOBODY_HOLDS = 'nobody holds it'
KEPT_FOR = 'it is kept for {name} by an older Sinter'
IS_CLOSED, HAS_LEFT = 'its chat is closed', 'its chat has left'
USER = msg_members.OWNER  # Silent.by
SHUT_OUT, SHUT_OUT_BY_CHAT, SHUT_OUT_BY_USER = 'it was shut out', 'chat {chat} shut it out', 'the user shut it out'
AT_LIMIT = 'at its limit until {time}'
NO_SIGN = 'no sign since {time}'
SEAT_IS_EMPTY = "The coordinator's seat is empty: {words}."
CANNOT_ANSWER = 'The coordinator cannot answer: {words}.'
WAY = f' {WAY_OUT[0].upper()}{WAY_OUT[1:]}.'
BACKUP_COMES = " The user's backup takes over at about {time}."
BACKUP_ASKED = " The user's backup is asked to take over."
BACKUP_PICKED = ' The user picked a backup: it takes over by itself if this lasts.'


@dataclass(frozen=True)
class Held:
    seat: Seat
    chat: str  # the holder's, as targets are named


@dataclass(frozen=True)
class Vacant:
    """The seat had a holder and has none that can act."""
    kept_for: str = ''  # the member an older Sinter reserved it for


@dataclass(frozen=True)
class Silent:
    kind: str
    words: str  # no label, no private name
    episode: str | None  # a stamp: the same kind again is another case once it differs
    by: str | None = None  # LEFT: the Claude chat that shut it out, or USER; None: neither, or not known


@dataclass(frozen=True)
class Said:
    text: str
    tells_user: bool  # False: the backup is on its way, so nobody needs to tell the user yet


# -- the seat --------------------------------------------------------------------------------------------------------

def held_seat(conn: store.Connection) -> Held | Vacant | None:
    """None: it was never held, or its holder is unknown here."""
    binding, seat = roles.binding(conn, COORDINATOR), moves.known_seat(conn)
    if seat is not None:
        return Held(seat, seat.chat or seat.member)
    if binding is not None:
        return Vacant(binding.reserved_for or '') if binding.holder is None else None
    return Vacant() if moves._record(conn) is not None else None  # a record whose chat has no row


def chat_of(conn: store.Connection, member_id: str) -> tuple[str, str]:
    member = roles.member(conn, COORDINATOR, member_id)
    return (member.chat_member or member_id, member.harness) if member is not None else (member_id, CLAUDE)


def last_sign(conn: store.Connection, root: Path, seat: Seat, records: list[Record] | None) -> datetime | None:
    """The newest thing the holder did itself. `root`: Claude's config folder."""
    return _last_sign(conn, root, seat, _record_of(conn, seat, records))


def _record_of(conn: store.Connection, seat: Seat, records: list[Record] | None,
               state_of: StateOf = process_state) -> Record | None:
    from sessions_role_seat import claude_record  # call time: it sits above this part
    return claude_record(conn, seat.member, records, state_of) if seat.harness == CLAUDE and records is not None else None


def _last_sign(conn: store.Connection, root: Path, seat: Seat, record: Record | None) -> datetime | None:
    signs = [last_act(conn, seat)]
    if record is not None:
        signs.append(record.status_updated_at)
    for conversation in {seat.conversation, record.session_id if record is not None else None} - {None}:
        transcript = find_transcript(root, conversation or '')
        with contextlib.suppress(FileNotFoundError):
            signs.append(datetime.fromtimestamp(transcript.stat().st_mtime, timezone.utc) if transcript else None)
    return max((sign for sign in signs if sign is not None), default=None)


def last_act(conn: store.Connection, seat: Seat) -> datetime | None:
    """The newest thing it did through Sinter: no message that reached it counts."""
    signs = [_parse_moment(msg_store.last_use(conn, seat.chat))] if seat.chat else []
    with store.classified(conn.path):
        if seat.harness == CLAUDE:
            row = conn.execute('SELECT at FROM statuses WHERE session = ?', (int(seat.member),)).fetchone()
            signs.append(_parse_moment(row[0]) if row is not None else None)
        else:
            acts = ', '.join('?' * len(OWN_MESSAGE_ACTS))
            signs.append(_parse_moment(conn.execute(
                f'SELECT MAX(at) FROM msg_log WHERE member_id = ? AND action IN ({acts})', (seat.chat, *OWN_MESSAGE_ACTS)).fetchone()[0]))
            # An offer by the user's press or for the backup, and the holder's wake, are logged under its id: Sinter's acts. A
            # claim is the chat's own. This log's stamps carry the local offset.
            logged = conn.execute("SELECT at FROM role_log WHERE member_id IN (?, ?) AND json_extract(detail, '$.press') IS NULL "
                                  "AND (action = 'claim' OR json_extract(detail, '$.by') IS NOT ?) ORDER BY rowid DESC LIMIT 1",
                                  (seat.member, seat.chat, moves.BACKUP)).fetchone()
            signs.append(moves._moment(logged[0]) if logged is not None else None)
    return max((sign for sign in signs if sign is not None), default=None)


# -- whether it can answer -------------------------------------------------------------------------------------------

def cannot_answer(conn: store.Connection, root: Path, project: Path, records: list[Record] | None, env: Mapping[str, str],
                  now: datetime, state_of: StateOf = process_state) -> Silent | None:
    """The state alone, whoever waits: a quiet holder nobody needs is `silent` here (`standing` asks for the wait). None: it
    can answer, a halt, a pause or a closed day stands, or a reading failed. `records`: every chat's; None: unreadable."""
    try:
        return read_answer(conn, root, project, records, env, now, state_of)
    except Exception:  # noqa: BLE001 - as the docstring says
        return None


def read_answer(conn: store.Connection, root: Path, project: Path, records: list[Record] | None, env: Mapping[str, str],
                now: datetime, state_of: StateOf = process_state) -> Silent | None:
    """cannot_answer, but a reading that failed is raised. `env` names the accounts' file alone."""
    if not paces(conn, project, now):
        return None
    held = held_seat(conn)
    if held is None:
        return None
    if isinstance(held, Vacant):
        return Silent(EMPTY, _kept_words(conn, project, held.kept_for) if held.kept_for else NOBODY_HOLDS, None)
    return _held_answer(conn, root, held.seat, records, env, now, state_of)


def paces(conn: store.Connection, project: Path, now: datetime) -> bool:
    """Whether this project has a coordinator whose answer is awaited: no halt, pause or closed day."""
    return bool(_coordinator_part((project / AGREEMENT).read_text(encoding='utf-8'))) and not _is_stopped(conn, now)


def _is_stopped(conn: store.Connection, now: datetime) -> bool:
    record = record_from(store.read_coordinator(conn))
    day = record.day if record is not None else None
    return halts.standing_in(conn) is not None or day is not None and (not day.open or day.paused_at(now))


def _kept_words(conn: store.Connection, project: Path, member_id: str) -> str:
    chat, harness = chat_of(conn, member_id)
    return KEPT_FOR.format(name=seat_name(project, Seat(chat, harness, '', chat, None, '', 0), conn))


def _held_answer(conn: store.Connection, root: Path, seat: Seat, records: list[Record] | None, env: Mapping[str, str],
                 now: datetime, state_of: StateOf) -> Silent | None:
    from sessions_role_seat import claude_chat_open  # call time: it sits above this part
    if seat.harness != CLAUDE:
        if moves.has_left(conn, seat.member):
            return _left(conn, seat.member)
        return _silence(conn, root, seat, None, now)
    if claude_chat_open(conn, seat.member, records, state_of) is False:
        return Silent(CLOSED, IS_CLOSED, None)
    reset = limits_in(conn).get(seat.conversation or '')
    until = _parse_moment(reset)
    if (until is not None and until - now > timedelta(minutes=SEAT_LIMIT_MINUTES)
            and is_held_by_limit(conn, root, seat.conversation or '', env, now)):
        return Silent(LIMIT, AT_LIMIT.format(time=moves.clock_day(until, now)), reset)
    record = _record_of(conn, seat, records, state_of)
    if record is None or record.status == 'waiting':  # for the user's own answer
        return None
    if agents_running(record, store.agents_counts(conn).get(record.session_id)):  # its own files may rest all that while
        return None
    return _silence(conn, root, seat, record, now)


def _left(conn: store.Connection, member_id: str) -> Silent:
    member = roles.member(conn, COORDINATOR, member_id)
    chat = msg_store.chat_member(conn, member.chat_member) if member is not None and member.chat_member else None
    if chat is not None and chat.ended_by in (USER, msg_members.REFUSED):
        return Silent(LEFT, SHUT_OUT_BY_USER, None, USER)
    if chat is not None and (chat.ended_by or '').isdecimal():
        return Silent(LEFT, SHUT_OUT_BY_CHAT.format(chat=chat.ended_by), None, chat.ended_by)
    is_own = member is not None and member.left_at is not None or chat is not None and chat.ended_by == chat.member_id
    return Silent(LEFT, HAS_LEFT if is_own else SHUT_OUT, None)


def is_held_by_limit(conn: store.Connection, root: Path, conversation: str, env: Mapping[str, str], now: datetime) -> bool:
    """Whether a limit its own reading names still stops a Claude chat: not on another account, nor on paid use."""
    return _is_account_full(env, now) and not _works_on(conn, root, conversation, now)


def _works_on(conn: store.Connection, root: Path, conversation: str, now: datetime) -> bool:
    """Whether a model answered it after its full reading, and lately: paid use goes on past a limit, and one may be lifted.
    The file's time proves nothing: a message that wakes a chat at its limit is written there too. A doubt = it works."""
    transcript = find_transcript(root, conversation)
    taken = read_at(conn, conversation)
    try:
        request = read_last_request(transcript) if transcript is not None else None
    except (OSError, RequestNotInTail):
        return True
    return (request is not None and taken is not None and request[0] > taken
            and now - request[0] < timedelta(minutes=SEAT_QUIET_MINUTES))


def read_at(conn: store.Connection, conversation: str | None) -> datetime | None:
    """When that chat's own usage was last read."""
    return next((_parse_moment(row['at']) for row in store.usage_readings(conn) if row['conversation_id'] == conversation), None)


def _is_account_full(env: Mapping[str, str], now: datetime) -> bool:
    """The account in use, an unknown one too: after a switch the holder's own reading is the old account's."""
    import sessions_accounts as accounts  # call time: a limit alone asks for it
    account = accounts.in_use(accounts.load(accounts.accounts_path(env)), now)
    return account is None or accounts.at_limit(account, now)


def _silence(conn: store.Connection, root: Path, seat: Seat, record: Record | None, now: datetime) -> Silent | None:
    sign = _last_sign(conn, root, seat, record)
    if sign is None or now - sign < timedelta(minutes=SEAT_QUIET_MINUTES):
        return None
    return Silent(SILENT, NO_SIGN.format(time=moves.clock_day(sign, now)), _stamp(sign))


# -- who waits -------------------------------------------------------------------------------------------------------

def waits(conn: store.Connection, seat: Seat | None, records: list[Record] | None, now: datetime,
          state_of: StateOf = process_state) -> tuple[int, str | None]:
    """How many chats wait for the coordinator, and since when. `seat`: its holder, or None."""
    from sessions_role_seat import claude_chat_open  # call time: it sits above this part
    own = {seat.member, seat.chat or seat.member} if seat is not None else set[str]()
    found = [(message.from_member, message.created_at) for message in msg_store.uncollected(conn, sorted(own), [COORDINATOR], -1)
             if not unread.is_quiet(conn, message) and not _has_gone(conn, message, records, state_of)]
    pacing = record_from(store.read_coordinator(conn))
    stopped = [(chat, at) for chat, at in _stamps(conn).items()
               if not _is_old(at, WAIT_HOURS * 60, now) and _still_waits(conn, pacing, chat, at, records, state_of)]
    with store.classified(conn.path):
        lines = conn.execute("SELECT session, stuck_on, at FROM statuses WHERE stuck != '' AND stuck_on IS NOT NULL").fetchall()
    stopped += [(str(session), at) for session, on, at in lines
                if on in own or on == SHELF_PREFIX + COORDINATOR or str(store.key_of(conn, on)) in own]
    found += [each for each in stopped if claude_chat_open(conn, each[0], records, state_of)]
    known = [(chat, moment) for chat, at in found if chat not in own and (moment := _parse_moment(at)) is not None and moment <= now]
    return len({chat for chat, _ in known}), _stamp(min(moment for _, moment in known)) if known else None


def _has_gone(conn: store.Connection, message: msg_store.Message, records: list[Record] | None, state_of: StateOf) -> bool:
    """Whether its sender can wait no more. Nobody can look into a chat of another tool that has no row here: it waits."""
    from sessions_role_seat import claude_chat_open  # call time: it sits above this part
    sender = message.from_member
    if message.from_harness == CLAUDE:
        return sender.isdecimal() and claude_chat_open(conn, sender, records, state_of) is False
    return msg_store.chat_member(conn, sender) is not None and msg_store.chat_gone(conn, sender)


def _stamps(conn: store.Connection) -> dict[str, str]:
    found = store.get_setting(conn, WAITS_KEY)
    return {chat: at for chat, at in found.items() if chat.isdecimal() and isinstance(at, str)} if isinstance(found, dict) else {}


def _still_waits(conn: store.Connection, pacing: CoordinatorRecord | None, chat: str, since: str, records: list[Record] | None,
                 state_of: StateOf) -> bool:
    """Whether nothing the coordinator did since that stop may have cleared it: a day opened, places for that chat. The stamp
    does not say what the stop was for: either ends it."""
    from sessions_role_seat import claude_record  # call time: it sits above this part
    stopped = _parse_moment(since)
    if stopped is None or records is None or pacing is None:
        return False
    grant = grant_for(pacing, store.conversation_of(conn, int(chat)) or '', claude_record(conn, chat, records, state_of))
    acts = [*([pacing.day.id] if pacing.day is not None else []), *([grant.granted] if grant is not None else [])]
    return all((acted := _parse_moment(act)) is not None and acted < stopped for act in acts)


def wait_began(conn: store.Connection, row: int, records: list[Record] | None, now: datetime, state_of: StateOf = process_state) -> str:
    """Since when the chat of `row`, which go stops now, waits. One that asks again and again waits since its first stop."""
    before = _stamps(conn).get(str(row), '')
    first = _parse_moment(before)
    is_same = (first is not None and timedelta(0) <= now - first < timedelta(minutes=SAME_WAIT_MINUTES)
               and _still_waits(conn, record_from(store.read_coordinator(conn)), str(row), before, records, state_of))
    return before if is_same else _stamp(now)


def note_stop(conn: store.Connection, row: int, is_for_coordinator: bool, records: list[Record] | None, now: datetime,
              state_of: StateOf = process_state) -> None:
    """After a go of row `row`: its stamp, or none any more; a chat that has closed since loses its own."""
    before = _stamps(conn)
    after = {chat: at for chat, at in before.items() if chat != str(row)}
    if is_for_coordinator:
        from sessions_role_seat import claude_chat_open  # call time: it sits above this part, and most calls drop a stamp
        after = {chat: at for chat, at in after.items() if claude_chat_open(conn, chat, records, state_of) is not False}
        after[str(row)] = wait_began(conn, row, records, now, state_of)
    if after != before:
        store.set_setting(conn, WAITS_KEY, after)


def has_stamp(conn: store.Connection, row: int) -> bool:
    return str(row) in _stamps(conn)


# -- a look for the backup, behind a command -------------------------------------------------------------------------

def note_try(project: Path, now: datetime) -> None:
    """A look begins."""
    write_atomic((project / DATABASE).with_name(moves.TRIED_FILE), _stamp(now))


def last_try(project: Path) -> datetime | None:
    try:
        return _parse_moment((project / DATABASE).with_name(moves.TRIED_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def look_behind(project: Path, env: Mapping[str, str], now: datetime, who: str) -> None:
    """`role backup --look` behind the running command's own write and answer, which nothing here changes: by itself, or at
    WINDOW apart from it, as VS Code reads the answer once the command has ended. No backup picked: one missing file is all it
    costs, so this stands here and not in sessions_seat_look."""
    try:
        last = _parse_moment((project / DATABASE).with_name(moves.MARK_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return
    if not any(each is not None and timedelta(0) <= now - each < timedelta(seconds=LOOKS_APART_SECONDS) for each in (last, last_try(project))):
        once_saved(lambda: _look_apart(project, env, now) if who == WINDOW else _look_here(project, env, now, who))


def _look_here(project: Path, env: Mapping[str, str], now: datetime, who: str) -> None:
    from sessions_seat_look import look  # call time: it sits above this part
    sys.stdout.flush()  # a ring takes seconds
    with contextlib.redirect_stdout(io.StringIO()):
        look(project, env, now, who)


def _look_apart(project: Path, env: Mapping[str, str], now: datetime) -> None:
    from sessions_msg_ring_due import spawn  # call time: it loads what finds and starts programs
    sys.stdout.flush()
    with contextlib.suppress(OSError):
        note_try(project, now)  # not left to the look: one that dies at its start would keep the user's question away for good
    spawn(project, env, ('role', 'backup', '--look', WINDOW))


# -- what is said ----------------------------------------------------------------------------------------------------

def standing(conn: store.Connection, root: Path, project: Path, records: list[Record] | None, env: Mapping[str, str],
             now: datetime, state_of: StateOf = process_state) -> tuple[Silent, int, str | None] | None:
    """cannot_answer as a person is told it, with `waits`: `silent` only once a wait is as old, as a coordinator that nobody
    needs is quiet too. A wake that nobody answered is no sign: `silent` goes on, with the sign before it."""
    from sessions_seat_backup import silent_but_for_its_wake  # call time: it sits above this part
    found = cannot_answer(conn, root, project, records, env, now, state_of)
    if found is None or found.kind == SILENT:
        found = silent_but_for_its_wake(conn, project, now, state_of) or found
    if found is None:
        return None
    held = held_seat(conn)
    count, since = waits(conn, held.seat if isinstance(held, Held) else None, records, now, state_of)
    return (found, count, since) if found.kind != SILENT or _is_old(since, SEAT_QUIET_MINUTES, now) else None


def _is_old(since: str | None, minutes: int, now: datetime) -> bool:
    moment = _parse_moment(since)
    return moment is not None and now - moment >= timedelta(minutes=minutes)


def question(conn: store.Connection, root: Path, project: Path, records: list[Record] | None, env: Mapping[str, str],
             now: datetime) -> dict[str, object] | None:
    """`silent` of `offer --json`: what VS Code asks the user about; None: nothing, or the question waits for the backup, on its way or
    not looked for yet: this reading brings that look (never at CLOSED: its chat can be opened at once). `reopen`: the holder's conversation. `backupAt`: about when
    the backup takes over; past: it was asked to; null: it is not on its way, `why` where that is known."""
    from sessions_seat_look import coming  # call time, both: they sit above this part
    from sessions_seat_move_lines import closed_conversation
    try:
        found = standing(conn, root, project, records, env, now)
        if found is None or not _is_old(found[2], SEAT_WAIT_MINUTES, now):
            return None
        (silent, count, since), held = found, held_seat(conn)
        backup = coming(conn, records, env, silent.kind, now, due_from=_due_from(silent, since))
        if backup.waits and silent.kind != CLOSED:
            return None
        reopen = closed_conversation(conn, root, records, held.seat.member) if silent.kind == CLOSED and isinstance(held, Held) else None
        return {'kind': silent.kind, 'words': silent.words, 'episode': silent.episode, 'waiting': count, 'since': since,
                'reopen': reopen, 'by': silent.by, 'backupAt': _stamp(backup.at) if backup.at is not None else None, 'why': backup.why}
    except Exception:  # noqa: BLE001 - the command that moves the seat works without the question
        return None


def _due_from(found: Silent, since: str | None) -> datetime | None:
    """From when on the question may be asked, a chat waiting since `since`. None: it waits for no look."""
    waited, sign = _parse_moment(since), _parse_moment(found.episode)
    if waited is None or sign is None or found.kind not in (LIMIT, SILENT):
        return None
    return waited + timedelta(minutes=SEAT_WAIT_MINUTES) if found.kind == LIMIT else max(waited, sign) + timedelta(minutes=SEAT_QUIET_MINUTES)


def silent_line(root: Path, project: Path, records: list[Record] | None, env: Mapping[str, str], now: datetime,
                state_of: StateOf = process_state, says_way: bool = True) -> str | None:
    """said_silent's text alone, for the board."""
    said = said_silent(root, project, records, env, now, state_of, says_way)
    return said.text if said is not None else None


def said_silent(root: Path, project: Path, records: list[Record] | None, env: Mapping[str, str], now: datetime,
                state_of: StateOf = process_state, says_way: bool = True, stopped: str = '') -> Said | None:
    """Why the coordinator cannot answer, and that the backup comes or what the user can do; None: it can. `says_way`: False
    where another line of the same answer says it. `stopped`: the conversation go stops now, whose own wait counts, not the
    oldest."""
    from sessions_seat_look import coming  # call time: it sits above this part
    try:
        with _reading(project) as conn:
            found = standing(conn, root, project, records, env, now, state_of) if conn is not None else None
            if conn is None or found is None:
                return None
            row = store.key_of(conn, stopped) if stopped else None
            waits_since = found[2] if not stopped else _stamp(now) if row is None else wait_began(conn, row, records, now, state_of)
            due_from = [_parse_moment(waits_since), _due_from(found[0], found[2]) if found[0].kind == SILENT else None]
            backup = coming(conn, records, env, found[0].kind, now, state_of, max((each for each in due_from if each is not None), default=None))
        text = (SEAT_IS_EMPTY if found[0].kind == EMPTY else CANNOT_ANSWER).format(words=found[0].words)
        if backup.at is not None:
            text += BACKUP_COMES.format(time=moves.clock_day(backup.at, now)) if backup.at > now else BACKUP_ASKED
        elif backup.waits:
            text += BACKUP_PICKED
        return Said(text + (WAY if says_way and not backup.waits else ''), not backup.waits)
    except Exception:  # noqa: BLE001 - neither answer waits for this line
        return None
