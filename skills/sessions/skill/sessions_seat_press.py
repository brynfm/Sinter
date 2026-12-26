"""The coordinator's seat moved by the user's press in VS Code: what its windows read for it (`seatPress` of `offer --json`),
`role claim coordinator --takeover --to <chat> --pressed <key>`, and `offer --pressed <uuid>`, the press on a start. Each press
is proven (sessions_press) before anything is read. The same move by the user's typed code: without `--pressed`, to a Codex
chat or a new one. The holder keeps the seat until the other chat has it. Part of sessions.py, one module per area."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TypeVar

import role_facts as facts
import role_identity as identity
import sessions_press as press
import sessions_role as role
import sessions_role_release as hand
import sessions_role_seat as seat_verbs
import sessions_role_store as roles
import sessions_seat_handover as handover
import sessions_seat_move as moves
import sessions_seat_move_lines as lines
import sessions_seat_silent as silent
import sessions_seat_start as starts
import sessions_store as store
from sessions_base import _stamp, LIMIT_PERCENT, Record, Refusal
from sessions_directory import find_caller
from sessions_files import _reading, _writing, once_saved
from sessions_role_store import COORDINATOR
from sessions_seat import CLAUDE
from sessions_seat_silent import Held, held_seat

Answer = TypeVar('Answer')
KNOWN_MAX = 4  # chats listed that held the seat before
NEVER_CONFIRMED = '{name}, never confirmed'
UNPROVEN_EXIT = 3  # `offer --pressed`: the press alone was not seen, so the line for a terminal still helps

FORM = '--pressed goes with role claim coordinator --takeover --to <chat>, and --because with a reason Sinter knows. Nothing changed.'
START_FORM = 'offer --pressed <id> takes no other option. Nothing started.'
NOT_PROVEN = 'Sinter cannot see that your press in VS Code started this: {why}. Nothing changed.'
NO_COORDINATOR = 'This project has no coordinator yet, so there is no seat to move. Nothing changed.'
UNKNOWN_HOLDER = "Which chat holds the coordinator's seat cannot be told here, so it cannot be moved this way."
ANSWERS_AGAIN = '{name} answers again. Nothing changed.'
WAY_OUT = ' To give the seat to a Claude chat, run this in your own terminal, in {folder}: `{line}`. Nothing changed.'
LOOK_AGAIN = 'The seat has changed since you were asked: look again. Nothing changed.'
IS_HOLDER = '{name} holds the seat already. Nothing changed.'
NO_TARGET = 'The seat goes only to a chat that held it before, or to a new one. Nothing changed.'
TYPED_FORM = 'Without --pressed, --because does not go with this chat. Nothing changed.'
TYPED_OFFER = "The coordinator's seat is offered to {name} until {time}. {stays} until that chat has taken it."
HOLDER_KEEPS, NOBODY_HOLDS = '{name} keeps it', 'Nobody holds it'
START_IT = 'To start it, run this in your own terminal, in {folder}: `{line}`. The chat it starts takes the seat by itself.'
NOT_RUNG = "That chat could not be woken from here: open it, and say there: take the coordinator's seat."
NOT_OPEN = 'This question is old: its offer is over, was replaced or was started already. Nothing started. Press the newest question.'
NOT_NOTED = 'Sinter could not write down your press ({why}). Nothing changed: tell whoever set up Sinter.'


# -- what VS Code reads ----------------------------------------------------------------------------------------------

def seat_press(root: Path, project: Path, env: Mapping[str, str], records: list[Record] | None, now: datetime
               ) -> dict[str, object] | None:
    """None: no coordinator, or nobody ever held the seat. `error`: this cannot be told; it never stops the offers beside it."""
    try:
        if seat_verbs.setup_first(project, COORDINATOR):
            return None
        with _reading(project) as conn:
            held = held_seat(conn) if conn is not None else None
            if conn is None or held is None:
                return None
            holder, seen = moves.NOBODY, None
            if isinstance(held, Held):
                name, seen = moves._seat_shown(conn, project, held.seat), silent.last_sign(conn, root, held.seat, records)
                holder = name if held.seat.revision else NEVER_CONFIRMED.format(name=name)
            said = {'key': seat_key(conn, now), 'holder': holder, 'seen': _stamp(seen) if seen is not None else None,
                    'targets': _targets(conn, project, env, held.chat if isinstance(held, Held) else '', now),
                    'silent': silent.question(conn, root, project, records, env, now)}
        return {**said, 'provable': press.why_not_pressed(env, None) is None}
    except Exception:  # noqa: BLE001 - as the docstring says
        return {'error': True}


def seat_key(conn: store.Connection, now: datetime) -> str:
    """Another one after any change of the seat, its record or its newest offer, but for the backup's: an old question's press is
    void."""
    seat, record = roles.binding(conn, COORDINATOR), moves._record(conn)
    stands = [None if seat is None else [seat.revision, seat.holder, seat.reserved_for],
              None if record is None else [record.holder, record.pid, record.proc_start, store.key_of(conn, record.holder)],
              moves.key_part(conn, now)]
    return hashlib.sha256(json.dumps(stands).encode('utf-8')).hexdigest()[:16]


def _targets(conn: store.Connection, project: Path, env: Mapping[str, str], holder: str, now: datetime) -> list[dict[str, str | None]]:
    """`holder`: its chat, never a target; '': nobody."""
    from sessions_offer_outside import CODEX_RUN  # call time: it loads the listing
    full = {tool for tool in (CLAUDE, handover.CODEX) if _is_at_limit(tool, env, now)}
    known = [chat for chat in handover._held_before(conn) if chat[1] in (CLAUDE, handover.CODEX) and chat[1] not in full
             and chat[0] != holder and handover._why_gone(conn, *chat) is None and moves.holds_work(conn, chat[0]) is None]
    found = [_target(chat, tool, moves.chat_shown(conn, project, chat, tool),
                     lines.chat_let_in(conn, chat) if tool != CLAUDE else None) for chat, tool in known[:KNOWN_MAX]]
    if starts.questions_left(project, now) is None:
        return found
    has_codex = (Path.home() / CODEX_RUN).is_file()
    return found + [_target(word, tool, moves.NEW_CHAT.format(tool=tool.capitalize()), None)
                    for word, tool in reversed(handover.NEW.items()) if tool not in full and (tool == CLAUDE or has_codex)]


def _target(to: str, tool: str, name: str, let_in: str | None) -> dict[str, str | None]:
    return {'to': to, 'name': name, 'tool': tool, 'letIn': let_in}


def _is_at_limit(tool: str, env: Mapping[str, str], now: datetime) -> bool:
    """By the account in use; unknown: no."""
    import sessions_accounts as accounts  # call time, both: only a question asks for them
    import sessions_other_usage as other
    try:
        if tool == CLAUDE:
            account = accounts.in_use(accounts.load(accounts.accounts_path(env)), now)
            return account is not None and accounts.at_limit(account, now)
        newest = next((each for each in other.other_tools(env, now) if each['tool'] == tool), None)
        return newest is not None and any((window['percentUsed'] or 0) >= LIMIT_PERCENT for window in newest['windows'])
    except Exception:  # noqa: BLE001 - an unreadable reading takes no target away
        return False


# -- the press on a target -------------------------------------------------------------------------------------------

def run_press(root: Path, args: argparse.Namespace, env: Mapping[str, str], now: datetime) -> int:
    if (args.role != COORDINATOR or not args.takeover or not args.to or args.dry_run or args.mine is not None
            or args.because not in (None, *silent.KINDS)):
        return _refused(FORM)
    if (why := press.why_not_pressed(env, f'seat {args.pressed} {args.to}')) is not None:
        return _refused(NOT_PROVEN.format(why=why))
    try:
        return _pressed(root, _Order(moves.PRESS, args.to, args.pressed, args.because or ''), env, now)
    except Refusal as refusal:
        return _refused(str(refusal))


def _refused(words: str, code: int = 1) -> int:
    print(words)
    return code


def _pressed(root: Path, order: _Order, env: Mapping[str, str], now: datetime) -> int:
    caller = find_caller(root, env, need_records=False)
    project, records = role.main_tree(caller.root), caller.every_record
    if project is None or seat_verbs.setup_first(project, COORDINATOR):
        raise Refusal(NO_COORDINATOR)
    ready, noted = _ready(root, project, env, order, records, now), list[str]()

    def answer(conn: store.Connection, move: moves.Move) -> dict[str, object]:
        if not move.to:
            noted.append(move.start_uuid)  # in the same step: no offer without it
            _note(project, move.start_uuid, now)
            return {'start': starts.entry(conn, project, move)}
        closed = lines._closed_claude(conn, root, records, move)
        return {'open': closed} if closed is not None else {}
    try:
        move, said = _offered(root, project, env, order, ready, records, now, answer)
    except BaseException:
        for uuid in noted:
            starts.drop_note(uuid)
        raise
    print(json.dumps(said))
    handover._tell_windows(project, f'{move.made} seat offered')

    def tell() -> None:  # after the commit; the answer stays one line of JSON
        with contextlib.redirect_stdout(io.StringIO()):
            moves.tell_target(root, project, env, move)
    once_saved(tell)
    return 0


# -- what the user ordered, pressed or typed -------------------------------------------------------------------------

@dataclass(frozen=True)
class _Order:
    by: str  # of moves.BY_USER
    to: str
    key: str  # the seat's, as the user saw it
    because: str = ''  # of silent.KINDS: why Sinter asked


@dataclass(frozen=True)
class _Ready:
    """What is found out before the write: its reads are slow."""
    plan: handover._Plan
    facts: dict[str, object]
    tip: str | None
    config: str


def _ready(root: Path, project: Path, env: Mapping[str, str], order: _Order, records: list[Record] | None, now: datetime) -> _Ready:
    from sessions_launch import offered_config  # call time: it loads the listing
    with _reading(project) as conn:
        if conn is None:
            raise Refusal(NO_COORDINATOR)
        plan, bound = _planned(conn, root, project, env, order, records, now), roles.binding(conn, COORDINATOR)
        if (refusal := handover._name_refusal(conn, root, project, env, plan, '')) is not None:
            raise Refusal(refusal)
        found = dict(facts.collect_facts(project, bound.claim_tip if bound else None, conn))
    if not plan.target and (refusal := handover._start_refusal(project, plan.to_harness, env, now)) is not None:
        raise Refusal(refusal)
    return _Ready(plan, found, seat_verbs._main_tip(project), offered_config(root, env, is_outside=False))


def _offered(root: Path, project: Path, env: Mapping[str, str], order: _Order, ready: _Ready, records: list[Record] | None,
             now: datetime, answer: Callable[[store.Connection, moves.Move], Answer]) -> tuple[moves.Move, Answer]:
    """The offer, while everything the user saw still stands. `answer`: made in the same write."""
    with _writing(project) as conn:
        if _planned(conn, root, project, env, order, records, now) != ready.plan:
            raise Refusal(LOOK_AGAIN)
        move = moves.offer(conn, now, to=ready.plan.target, harness=ready.plan.to_harness, by=order.by, tip=ready.tip,
                           facts=ready.facts, text='', config=ready.config, because=order.because)
        if isinstance(move, str):
            raise Refusal(move)
        return move, answer(conn, move)


def _planned(conn: store.Connection, root: Path, project: Path, env: Mapping[str, str], order: _Order,
             records: list[Record] | None, now: datetime) -> handover._Plan:
    to, held = order.to, held_seat(conn)
    if held is None:
        raise Refusal(NO_COORDINATOR if roles.binding(conn, COORDINATOR) is None else UNKNOWN_HOLDER + _way_out(project))
    if seat_key(conn, now) != order.key:
        raise Refusal(LOOK_AGAIN)
    name = moves._seat_shown(conn, project, held.seat) if isinstance(held, Held) else ''
    if order.because:
        from sessions_seat_backup import silent_but_for_its_wake  # call time: it loads the pick's parts
        found = silent.cannot_answer(conn, root, project, records, env, now)
        is_waking = found is None and order.because == silent.SILENT and silent_but_for_its_wake(conn, project, now) is not None
        if not is_waking and (found is None or found.kind != order.because):
            raise Refusal(ANSWERS_AGAIN.format(name=name) if found is None and name else LOOK_AGAIN)
    holder = (held.seat.harness, held.chat) if isinstance(held, Held) else ('', '')
    if to in handover.NEW:
        return handover._Plan(order.by, *holder, '', handover.NEW[to])
    if isinstance(held, Held) and to == held.chat and not moves.has_left(conn, held.seat.member):
        raise Refusal(IS_HOLDER.format(name=name))
    if order.by == moves.TYPED:  # at the user's own console any chat they let in; a press: only one that held the seat
        chat = handover._named(conn, to)
    else:
        chat = next((each for each in handover._held_before(conn) if each[0] == to and each[1] in (CLAUDE, handover.CODEX)), None)
    if chat is None:
        raise Refusal(NO_TARGET)
    if (why := handover._why_gone(conn, *chat) or moves.holds_work(conn, to)) is not None:
        raise Refusal(handover.CANNOT.format(name=moves.chat_shown(conn, project, *chat), why=why))
    return handover._Plan(order.by, *holder, *chat)


def _way_out(project: Path) -> str:
    from sessions_offer import _script_line  # call time: it loads the listing
    return WAY_OUT.format(folder=project, line=_script_line('role claim coordinator --takeover --to <chat>'))


def _note(project: Path, uuid: str, now: datetime) -> None:
    try:
        starts.note_press(project, uuid, now)
    except OSError as error:
        raise Refusal(NOT_NOTED.format(why=type(error).__name__)) from error


# -- the same by the user's typed code -------------------------------------------------------------------------------

def run_typed(root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str], stamp: str) -> int | None:
    """`role claim coordinator --takeover --to <Codex chat | new-codex | new-claude>` at the user's own console. None: any other
    target; a Claude member has the seat at once (sessions_role_seat.takeover)."""
    to, now = args.to.strip(), hand.moment(stamp)
    if to.casefold() in handover.NEW:
        to = to.casefold()
    else:
        with _reading(project) as conn:
            chat = handover._named(conn, to) if conn is not None else None
        if chat is None or chat[1] != handover.CODEX:
            return None
        to = chat[0]
    try:
        if seat_verbs.setup_first(project, COORDINATOR):
            raise Refusal(seat_verbs.SETUP_FIRST)
        if args.because is not None:
            raise Refusal(TYPED_FORM)
        records = find_caller(root, env, need_records=False).every_record
        with _reading(project) as conn:
            if conn is None:
                raise Refusal(NO_COORDINATOR)
            order, asked = _Order(moves.TYPED, to, seat_key(conn, now)), _asked(conn, project, to)
        ready = _ready(root, project, env, order, records, now)
        if not identity.owner_at_console(env, identity.read_walk(), identity.open_console(), asked):  # before any write
            raise _NotTheUser(role.OWNER_ONLY)
        move, said = _offered(root, project, env, order, ready, records, now,
                              lambda conn, move: _typed_answer(conn, project, move, now))
    except Refusal as refusal:
        with _writing(project) as conn:
            role._log(conn, stamp, COORDINATOR, None, 'takeover refused',
                      {'refusal': 'owner proof' if isinstance(refusal, _NotTheUser) else str(refusal), 'to': to})
        return _refused(str(refusal))
    print('\n'.join(said))
    handover._tell_windows(project, f'{move.made} seat offered')

    def tell() -> None:  # after the commit: the woken chat needs the lock, and reads the row
        if not moves.tell_target(root, project, env, move):
            print(NOT_RUNG)
    once_saved(tell)
    return 0


class _NotTheUser(Refusal):
    """The code was not typed back at the user's own console."""


def _asked(conn: store.Connection, project: Path, to: str) -> str:
    """What the code is typed for: the chat, and how it was let in."""
    if to in handover.NEW:
        return f'move {COORDINATOR} to {moves.NEW_CHAT.format(tool=handover.NEW[to].capitalize())}'
    return f'move {COORDINATOR} to {moves.chat_shown(conn, project, to, handover.CODEX)}{lines.LET_IN[lines.chat_let_in(conn, to)]}'


def _typed_answer(conn: store.Connection, project: Path, move: moves.Move, now: datetime) -> list[str]:
    from sessions_offer import _account_line, _script_line  # call time: it loads the listing
    time, is_empty = moves.clock(move.ends), moves.former_holder(conn, move) is None
    stays = NOBODY_HOLDS if is_empty else HOLDER_KEEPS.format(name=lines._former_name(conn, project, move))
    said = [TYPED_OFFER.format(name=moves.chat_shown(conn, project, move.to, move.harness), time=time, stays=stays)]
    if move.to:
        said += [*handover._about_codex(conn, project, move, time, now), handover.SAY_THERE]
    else:
        account = _account_line(str(move.start['config'])).strip()
        said += [START_IT.format(folder=project, line=_script_line(f'launch --offer {move.start_uuid}')),
                 *([account] if account else []), *handover._about_new(move)]
    return [*said, *([] if move.revision else [handover.FIRST_BINDING])]


# -- the press on a start --------------------------------------------------------------------------------------------

def run_start_pressed(root: Path, args: argparse.Namespace, env: Mapping[str, str], now: datetime) -> int:
    """The press is written down for the `launch --pressed` that follows, for an open start alone that leaves a record."""
    if any(value for name, value in vars(args).items() if name not in ('command', 'pressed')):
        return _refused(START_FORM)
    if (why := press.why_not_pressed(env, f'start {args.pressed}')) is not None:
        return _refused(NOT_PROVEN.format(why=why), UNPROVEN_EXIT)
    try:
        project = find_caller(root, env, need_records=False).root
        if not _is_open_start(root, project, env, args.pressed, now):
            return _refused(NOT_OPEN)
        _note(project, args.pressed, now)
    except Refusal as refusal:
        return _refused(str(refusal))
    print('{}')
    return 0


def _is_open_start(root: Path, project: Path, env: Mapping[str, str], uuid: str, now: datetime) -> bool:
    from sessions_join_started import may_let_in  # call time, both: they load most of the skill
    from sessions_offer_start import startable
    with _reading(project) as conn:
        move = moves.open_move(conn, now) if conn is not None else None
    if move is not None and move.start_uuid == uuid:
        return not move.started and move.harness in moves.NEW_CHATS
    return any(offer.uuid == uuid and offer.harness == handover.CODEX and may_let_in(env, uuid)
               for offer in startable(root, project, now))
