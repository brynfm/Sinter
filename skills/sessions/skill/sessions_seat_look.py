"""The backup coordinator takes over with nobody pressing: a look (`role backup --look`) counts how long the coordinator does not
answer and offers the seat to the user's pick, the claim asks for the same proof again, and the user's question waits for it a
while. When it is due: sessions_seat_backup. A doubt changes nothing. Part of sessions.py, one module per area."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import role_facts as facts
import role_identity as identity
import sessions_msg_store as msg_store
import sessions_role_store as roles
import sessions_seat_backup as backup
import sessions_seat_handover as handover
import sessions_seat_move as moves
import sessions_seat_move_lines as lines
import sessions_seat_silent as silent
import sessions_store as store
from sessions_base import _parse_moment, _stamp, config_root, DATABASE, process_state, Record
from sessions_files import _reading, _writing, write_atomic
from sessions_role_store import COORDINATOR
from sessions_seat import CLAUDE, Seat
from sessions_seat_backup import Case, Due, Look, LOOK_SECONDS, Pick, Settling, Unable, Unknown
from sessions_seat_silent import CLOSED, Held, held_seat, LIMIT, SILENT, StateOf

SOONEST_SECONDS = 15
ANSWERED = 'inbox'  # msg_log: a woken coordinator outside Claude looked, and nothing was there

RESUME = 'codex resume'  # run in the project's folder, it lists the chat: Sinter keeps no id of one
IN_VS_CODE = 'vscode'  # no `codex` command here: Codex's own list in VS Code shows terminal chats too
NEITHER: dict[str, object] = {'last': None, 'back': None}

KEEPS = 'The coordinator answers again: the seat stays with it.'
NOT_PICKED = 'The user picked another backup since, or none: the seat stays where it is. Nothing changed.'


# -- the look --------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class _Stands:
    """What a look read, and its write finds again: else another look, the user or a chat was faster."""
    key: str
    pick: Pick | None
    case: Case | None
    move: moves.Move | None


@dataclass(frozen=True)
class _Ready:
    """Found out before the write: its reads are slow."""
    facts: dict[str, object]
    tip: str | None


@dataclass
class _Done:
    """What is left to do after the write."""
    again: int | None = None
    ring: moves.Move | None = None
    wake: Case | None = None
    is_news: bool = False  # an offer was made or has ended: the windows read it


def run_look(root: Path, args: argparse.Namespace, env: Mapping[str, str], now: datetime) -> int:
    """It trusts nothing its caller says; `args.look`: who looked, for the log alone."""
    import sessions_role as role  # call time, both: they sit above this part
    from sessions_directory import find_caller
    if args.pick is not None or args.pressed is not None:
        print(backup.FORM)
        return 1
    project = role.main_tree(find_caller(root, env, need_records=False).root)
    again = look(project, env, now, args.look) if project is not None and _mark(project).is_file() else None
    if args.json:
        print(json.dumps({'again': again}))
    return 0


def _mark(project: Path) -> Path:
    return (project / DATABASE).with_name(moves.MARK_FILE)


def look(project: Path, env: Mapping[str, str], now: datetime, who: str, home: Path | None = None,
         state_of: StateOf = process_state) -> int | None:
    """One look, and what it brings about; in how many seconds the same caller looks again, None: not on this look's account.
    `home`, `state_of`: tests alone."""
    with contextlib.suppress(OSError):
        silent.note_try(project, now)
    found = _look(project, env, now, who, home, state_of)
    if not isinstance(found, Unknown):
        return found
    with contextlib.suppress(OSError, store.StoreError):
        if (since := backup.note_doubt(project, found.reason, now)) is not None:
            with _writing(project) as conn:
                if not backup.was_logged(conn, backup.DOUBT_LOGGED, since):
                    roles.log(conn, now.strftime(moves.STAMP), COORDINATOR, 0, None, backup.DOUBT_LOGGED,
                              {'by': moves.BACKUP, 'looked': who, 'why': backup.doubt_words(found.reason)})
    return None


def _look(project: Path, env: Mapping[str, str], now: datetime, who: str, home: Path | None, state_of: StateOf) -> int | None | Unknown:
    with _reading(project) as conn:
        if conn is None or backup._read_or_not(conn)[0] is None:
            return None
        seen, case = backup.due(conn, project, env, now, home, state_of)
        if isinstance(seen, Unknown):
            return seen
        with contextlib.suppress(OSError):
            backup.note_doubt(project, '', now)
        before, ready = _stands(conn, now), None
        if isinstance(seen, Due) and _own(conn, now) is None:
            seen, ready = _made_ready(conn, project, env, seen, before)
            if ready is None and (counted := case or before.case) is not None:
                case = backup.emptied(counted)
        elif isinstance(seen, Settling) and seen.must_wake and _is_refused(conn, project, env, before):
            # a wake costs the holder a turn and one of the day's few: none for a backup that could not be offered the seat
            seen, case = Unable(moves.CANNOT_COME), backup.emptied(before.case) if before.case is not None else None
    with _writing(project) as conn:
        if _stands(conn, now) != before:
            return None
        if case is not None:
            backup.write_case(conn, case)
        done = _carry_out(conn, seen, before, ready, now, who)
    with contextlib.suppress(OSError):  # without it the next look comes sooner
        backup.mark_look(project, now)
    if done.is_news:
        handover._tell_windows(project, f'{_stamp(now)} seat offered to the backup, or not any more')
    if done.wake is not None:
        _wake(project, env, done.wake, now)
    if done.ring is not None:
        _ring(project, env, done.ring)
    return done.again


def _stands(conn: store.Connection, now: datetime) -> _Stands:
    from sessions_seat_press import seat_key  # call time: it loads the listing's parts
    return _Stands(seat_key(conn, now), backup._read_or_not(conn)[0], backup.read_case(conn), moves.newest(conn))


def _own(conn: store.Connection, now: datetime) -> moves.Move | None:
    move = moves.open_move(conn, now)
    return move if move is not None and move.by == moves.BACKUP else None


def _is_refused(conn: store.Connection, project: Path, env: Mapping[str, str], before: _Stands) -> bool:
    """Whether the handover's own check of private names keeps the seat from the pick."""
    held, pick = held_seat(conn), before.pick
    assert isinstance(held, Held) and pick is not None  # `due` asked for both
    plan = handover._Plan(moves.BACKUP, held.seat.harness, held.chat, pick.chat, pick.harness)
    return handover._name_refusal(conn, config_root(env), project, env, plan, '') is not None


def _made_ready(conn: store.Connection, project: Path, env: Mapping[str, str], seen: Due, before: _Stands) -> tuple[Look, _Ready | None]:
    import sessions_role_seat as seat_verbs  # call time: it sits above this part
    if _is_refused(conn, project, env, before):
        return Unable(moves.CANNOT_COME), None
    bound = roles.binding(conn, COORDINATOR)
    return seen, _Ready(dict(facts.collect_facts(project, bound.claim_tip if bound else None, conn)), seat_verbs._main_tip(project))


def _carry_out(conn: store.Connection, seen: Look, before: _Stands, ready: _Ready | None, now: datetime, who: str) -> _Done:
    """In the look's write: the offer, its renewal or its end, or the wake's line."""
    own, pick = _own(conn, now), before.pick
    if not isinstance(seen, Due):
        if own is not None:
            moves.end(conn, own, moves.CANNOT_COME if isinstance(seen, Unable) else moves.NOT_NEEDED, now)
        if not isinstance(seen, Settling):
            return _Done(is_news=own is not None)
        wait = max(SOONEST_SECONDS, min(LOOK_SECONDS, int((seen.at - now).total_seconds())))
        woken = backup.read_case(conn) if seen.must_wake else None
        if woken is not None:
            roles.log(conn, now.strftime(moves.STAMP), COORDINATOR, woken.revision, woken.holder, backup.WAKE_LOGGED,
                      {'by': moves.BACKUP, 'looked': who})
        return _Done(wait, wake=woken, is_news=own is not None)
    if own is not None:
        return _renewed(conn, own, seen, now)
    if ready is None or pick is None or backup.why_no_offer(conn, pick, now) is not None:
        return _Done()
    move = moves.offer(conn, now, to=pick.chat, harness=pick.harness, by=moves.BACKUP, tip=ready.tip, facts=ready.facts, text='',
                       because=seen.kind, episode=seen.episode, looked=who)
    return _Done(LOOK_SECONDS, ring=move, is_news=True) if isinstance(move, moves.Move) else _Done()


def _renewed(conn: store.Connection, own: moves.Move, seen: Due, now: datetime) -> _Done:
    """One offer as long as the case stands, so a backup in a long turn takes it when that ends. A ring that failed is tried again."""
    is_rung, rings = own.backup['rung'], own.backup['rings']
    if not is_rung and rings >= backup.BACKUP_RINGS:
        moves.end(conn, own, moves.NOT_WOKEN, now)
        return _Done(is_news=True)
    move = moves.renew(conn, own, now, kind=seen.kind, episode=seen.episode, rings=rings if is_rung else rings + 1)
    return _Done(LOOK_SECONDS, ring=None if is_rung else move)


def _ring(project: Path, env: Mapping[str, str], move: moves.Move) -> None:
    """After the commit: the woken chat needs the lock, and reads the row."""
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            is_told = moves.tell_target(config_root(env), project, env, move)
    except Exception:  # noqa: BLE001 - the offer stands, and the next look tries again
        return
    if is_told and not move.backup['rung']:
        with _writing(project) as conn:
            moves.rung(conn, move.start_uuid)


def _wake(project: Path, env: Mapping[str, str], case: Case, now: datetime) -> None:
    """Ask the holder for a sign. One that could not be asked was not woken: its count begins anew."""
    import sessions_msg_ring as ring  # call time: it loads what finds and starts programs
    is_asked = False
    with contextlib.suppress(Exception):
        with _reading(project) as conn:
            assert conn is not None  # written a moment ago
            chat, harness = silent.chat_of(conn, case.holder)
            member = msg_store.chat_member(conn, chat) if harness != CLAUDE else None
        if harness == CLAUDE:  # every chat's mod asks then, and `role seat-move` tells the holder alone
            write_atomic((project / DATABASE).with_name(moves.NUDGE_FILE), f'{case.woken} wake')
            is_asked = True
        else:
            is_asked = member is not None and ring.ring_holder(env, project, member, now)
    if not is_asked:
        with _writing(project) as conn:
            if backup.read_case(conn) == case:
                backup.write_case(conn, backup.unwoken(case))


def is_waking(conn: store.Connection) -> bool:
    case = backup.read_case(conn)
    return case is not None and case.kind == SILENT and case.woken != ''


def woken_at(conn: store.Connection, rows: Collection[str], now: datetime) -> str | None:
    """For `role seat-move --json`: when the calling chat, of `rows`, was asked for a sign as the silent coordinator; None: it was
    not, or its time to answer is over."""
    case, seat = backup.read_case(conn), moves.known_seat(conn)
    if (case is None or case.kind != SILENT or case.holder not in rows or seat is None
            or (seat.revision, seat.member) != (case.revision, case.holder)):
        return None
    woken = _parse_moment(case.woken)
    return case.woken if woken is not None and timedelta(0) <= now - woken < timedelta(minutes=backup.BACKUP_GAP_MINUTES) else None


def note_answer(conn: store.Connection, chat: str, stamp: str) -> None:
    """`msg inbox` of a woken coordinator outside Claude, with nothing in it: the look alone is its answer."""
    case = backup.read_case(conn)
    if case is not None and case.woken and silent.chat_of(conn, case.holder)[0] == chat:
        msg_store.log(conn, stamp, chat, ANSWERED, {})
        if not case.kind:  # else each later look of it adds a line
            backup.write_case(conn, backup.unwoken(case))


# -- what is said meanwhile -------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Coming:
    """Of the backup, while the coordinator cannot answer."""
    at: datetime | None = None  # about when it takes over; past: it was asked to; None: it is not on its way
    waits: bool = False  # it is, and not for too long yet, or nobody has looked: the user need not act
    why: str | None = None  # why it does not come; None: nobody is picked, or nothing is known against it


def coming(conn: store.Connection, records: list[Record] | None, env: Mapping[str, str], kind: str, now: datetime,
           state_of: StateOf = process_state, due_from: datetime | None = None) -> Coming:
    """Whether the backup is on its way, to a coordinator that cannot answer for `kind`, one of silent.KINDS. The settle row can
    hold the user back BACKUP_HOLDS_MINUTES at most; a fault here holds nobody back. `due_from`: a look that began since would have
    found the case; None: nobody waits for a look."""
    try:
        return _coming(conn, records, env, kind, now, state_of, due_from)
    except Exception:  # noqa: BLE001 - as the docstring says
        return Coming()


def _coming(conn: store.Connection, records: list[Record] | None, env: Mapping[str, str], kind: str, now: datetime,
            state_of: StateOf, due_from: datetime | None) -> Coming:
    pick, held, found = backup._read_or_not(conn)[0], held_seat(conn), backup.read_case(conn)
    if pick is None:
        return Coming()
    why = (backup._why_not_at_all(conn, pick, held, now) if held is not None else None) or backup.why_not_coming(
        conn, pick, records, env, now, state_of)
    if why is not None or not isinstance(held, Held):
        return Coming(why=why)
    case = found if found is not None and (found.revision, found.holder) == (held.seat.revision, held.seat.member) else None
    own, stands = _own(conn, now), backup._going_on(case, now)
    if own is None and (stands is None or kind == CLOSED and stands.kind not in (CLOSED, LIMIT)):  # no look has counted it
        if kind == SILENT and (why := backup.why_no_wake(conn, now)) is not None:
            return Coming(why=why)
        if due_from is not None and _is_unlooked(conn, held.seat, kind, due_from):
            return Coming(waits=True)
        return Coming(why=backup.why_no_case(conn, held.seat, kind, env, now, state_of))
    return Coming(_about(own, stands, now), case is not None and _holds(case, now))


def _is_unlooked(conn: store.Connection, seat: Seat, kind: str, due_from: datetime) -> bool:
    """Whether no look began since. Without the mark none ever does."""
    project = identity.project_main(conn.path)
    began = silent.read_at(conn, seat.conversation) if kind == LIMIT else None  # a look before its limit found it at work
    tried = silent.last_try(project)
    return _mark(project).is_file() and (tried is None or tried < max(due_from, began or due_from))


def _about(own: moves.Move | None, stands: Case | None, now: datetime) -> datetime:
    """An offer is taken when the backup's turn ends; at a limit that is all there is to wait for."""
    if own is not None:
        return moves._moment(own.made) + timedelta(minutes=moves.SEAT_MOVE_MINUTES)
    assert stands is not None  # one of them stands, as _coming asked
    minutes = {CLOSED: backup.BACKUP_CLOSED_MINUTES, SILENT: backup.BACKUP_WAKE_MINUTES}.get(stands.kind, moves.SEAT_MOVE_MINUTES)
    began = _parse_moment(stands.first)
    at = began + timedelta(minutes=minutes) if began is not None else now
    return at if at > now else now + timedelta(minutes=moves.SEAT_MOVE_MINUTES)  # the next look offers it


def _holds(case: Case, now: datetime) -> bool:
    began = _parse_moment(case.held_from)
    return began is not None and timedelta(0) <= now - began < timedelta(minutes=backup.BACKUP_HOLDS_MINUTES)


# -- once the backup has the seat -------------------------------------------------------------------------------------

def last_and_back(conn: store.Connection, root: Path, project: Path, records: list[Record] | None, env: Mapping[str, str], now: datetime
                  ) -> dict[str, object]:
    """`last` and `back` of `backup` in `offer --json`, as long as the backup holds the seat it took by itself; null else. `last`:
    that move; `at` tells it from every other. `back`: the chat that had the seat can answer again; its `to` and `key` are the seat
    press's own."""
    try:
        move, since = moves.newest(conn), lines.backup_since(conn)
        if move is None or since is None:
            return NEITHER
        former = lines._former_name(conn, project, move)
        import sessions_msg_ring as ring  # call time: it loads what finds and starts programs
        resume = {} if move.harness == CLAUDE else {'resume': RESUME if ring.extension_only() is None else IN_VS_CODE}
        last = {'at': _stamp(since), 'to': move.to, 'name': moves.chat_shown(conn, project, move.to, move.harness), 'tool': move.harness,
                'former': former, 'words': lines.why_moved(former, move, now), **resume}
        return {'last': last, 'back': _back(conn, root, project, records, env, move, since, now)}
    except Exception:  # noqa: BLE001 - the list of chats beside it stands without them
        return NEITHER


def _back(conn: store.Connection, root: Path, project: Path, records: list[Record] | None, env: Mapping[str, str], move: moves.Move,
          since: datetime, now: datetime) -> dict[str, object] | None:
    from sessions_seat_press import _targets, seat_key  # call time: it loads the listing's parts
    former = moves.former_holder(conn, move)
    if former is None:
        return None
    chat, _ = silent.chat_of(conn, former)
    target = next((each for each in _targets(conn, project, env, move.to, now) if each['to'] == chat), None)  # none at its limit
    if target is None or not _can_answer(conn, root, records, former, move, since, now):
        return None
    return {'key': seat_key(conn, now), 'to': chat, 'name': target['name']}


def _can_answer(conn: store.Connection, root: Path, records: list[Record] | None, former: str, move: moves.Move, since: datetime,
                now: datetime) -> bool:
    """A chat of Claude's must be open; then what kept it from answering must be over, or it did something since."""
    from sessions_role_seat import claude_chat_open  # call time: it sits above this part
    chat, harness = silent.chat_of(conn, former)
    is_claude = harness == CLAUDE
    if is_claude and claude_chat_open(conn, chat, records) is not True:
        return False
    kind, until = move.backup['kind'], _parse_moment(move.backup['episode'])
    if kind == CLOSED or kind == LIMIT and until is not None and until <= now:
        return True
    conversation = store.conversation_of(conn, int(chat)) if is_claude else None
    signs = (silent.last_act(conn, Seat(former, harness, '', None if is_claude else chat, conversation, '', 0)),
             backup._last_answer(root, conversation) if conversation else None)
    return any(sign is not None and sign > since for sign in signs)


# -- the claim -------------------------------------------------------------------------------------------------------

def asked_again(project: Path, now: datetime, chat: str, thread: str | None, home: Path | None = None,
                state_of: StateOf = process_state) -> Callable[[store.Connection, moves.Move], str | None] | None:
    """Before the claim's write: is `chat` the user's pick still, and does the coordinator still not answer? The answer is `take`'s
    `asked`, which looks in the write whether that still holds. None: no offer by the backup is open. `thread`: the one Sinter's
    tool proved; None: a Claude chat, proven by its row."""
    with _reading(project) as conn:
        move = _own(conn, now) if conn is not None else None
        if conn is None or move is None:
            return None
        pick = backup._read_or_not(conn)[0]
        if not _is_pick(conn, pick, move, chat, thread):
            return lambda conn, found: NOT_PICKED
        answers = _answers(conn, project, move, now, home, state_of)

    def asked(conn: store.Connection, found: moves.Move) -> str | None:
        if found.start_uuid != move.start_uuid or backup._read_or_not(conn)[0] != pick:
            return moves.DOUBT
        held = held_seat(conn)
        acted = silent.last_act(conn, held.seat) if isinstance(held, Held) else None
        if answers or acted is not None and acted >= moves._moment(found.made):
            moves.end(conn, found, moves.ANSWERS_AGAIN, now)
            handover._tell_windows(project, f'{_stamp(now)} the coordinator answers again')
            return KEEPS
        if answers is None or not isinstance(held, Held):  # ended, so the next look offers it anew and tells the backup
            moves.end(conn, found, moves.UNPROVEN, now)
            handover._tell_windows(project, f'{_stamp(now)} the backup did not get the seat')
            return moves.DOUBT
        return None
    return asked


def _is_pick(conn: store.Connection, pick: Pick | None, move: moves.Move, chat: str, thread: str | None) -> bool:
    return (pick is not None and pick.chat == chat == move.to and pick.harness == move.harness
            and (pick.harness == CLAUDE) == (thread is None) and thread in (None, pick.thread) and backup._why_ended(conn, pick) is None)


def _answers(conn: store.Connection, project: Path, move: moves.Move, now: datetime, home: Path | None, state_of: StateOf) -> bool | None:
    held = held_seat(conn)
    try:
        return backup.holder_answers(conn, project, held.seat, move.backup['kind'], moves._moment(move.made), now, home, state_of
                                     ) if isinstance(held, Held) else None
    except Exception:  # noqa: BLE001 - what cannot be read proves nothing
        return None
