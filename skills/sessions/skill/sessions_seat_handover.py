"""`role release coordinator --to <claude | codex | new-claude | new-codex | chat>`, the holder's offer of its seat, and `role claim coordinator` of the
Claude chat it was offered to. The row and its rules are sessions_seat_move's. Part of sessions.py, one module per area."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import role_facts as facts
import role_identity as identity
import role_note_text as note_text
import sessions_coordinator_out as out
import sessions_msg_store as msg_store
import sessions_msg_trust as msg_trust
import sessions_role as role
import sessions_role_codex as codex
import sessions_role_plan as planning
import sessions_role_private as private
import sessions_role_release as hand
import sessions_role_seat as seat_verbs
import sessions_role_store as roles
import sessions_role_work as work
import sessions_seat_move as moves
import sessions_seat_start as starts
import sessions_store as store
from sessions_base import AG_PREFIX, CODEX_CHAT_ID, DATABASE, Refusal, SHELF_PREFIX
from sessions_coordinator_gate import CoordinatorCaller, outside_caller
from sessions_directory import find_caller
from sessions_files import _reading, _writing, once_saved, write_atomic
from sessions_role_store import COORDINATOR
from sessions_seat import CLAUDE
from sessions_seat_move_lines import to_taker

FORM = 'role release coordinator'
CODEX = 'codex'
NEW = {'new-claude': CLAUDE, 'new-codex': CODEX}  # words of the verb, read before any chat's name
PI_PREFIX = 'pi-'
LISTED_MAX = 20

NOT_REGISTERED = 'This chat holds the seat and has no row here: run sessions.py register first. Nothing changed.'
NOT_A_CHAT = 'There is no Claude or Codex chat {given} here that can take the seat. Nothing changed.{chats}'
CHATS = '\n{tool} chats here:\n{lines}'
CANNOT = '{name} cannot take the seat: {why}. Nothing changed.'
WAITS = 'it waits for its admission'
WAS_REVOKED = 'it was thrown out here'
LEFT_ROLE = "it has left the coordinator's role ({join})"
JOIN_HERE, JOIN_CODEX = 'there: role join coordinator', 'role join coordinator --harness codex --chat {chat}'
UNKNOWN_TO_CODEX = 'it never held the seat, and only a Claude coordinator hands the seat to such a chat'

KEEPS = 'You keep the seat.{ended}'
OFFER_ENDED = ' The offer to {name} is over.'
SAME_OFFER = '{name} has this offer already, until {time}. Nothing changed.'
SAME_START = 'This offer stands already. Nothing changed.'
TELL = 'Tell the user:'
OFFERED_NEW = ("I offered the coordinator's seat to {chat}. {ask} I keep the seat until that chat has taken it. If it is not "
               'started by {time}, the offer ends and the seat stays here.')
ASKS = ('VS Code asks now: Start {name}? One press starts it, and it takes the seat by itself. If no question comes, run '
        'this in your own terminal, in {folder}: `{line}`.')
ASKS_NO_MORE = ('VS Code does not ask this time: {count} chats or more were started for the seat within a day. Run this in '
                'your own terminal, in {folder}: `{line}`. The chat it starts takes the seat by itself.')
FIRST_START = 'A first start may ask you to sign in or to trust this folder: answer there.'
ON_A_MAC = ('This was never tried on a Mac. If Sinter cannot tell there that your press started the chat, it refuses it the '
            'seat, and the seat stays here.')
ASKED_LATER = 'If that chat has not taken the seat after {minutes} minutes, VS Code asks whether to start a new one.'
OFFERED = ("I offered the coordinator's seat to {name}. I keep the seat until it says it has it, until {time}: not taken "
           'by then, the seat stays here.')
BY_CODE = 'You let that chat in with a code.'
BY_START = 'You started that chat yourself with a press.'
BY_PRESS = 'You let that chat in with a press in VS Code.'
BY_TRUST = "That chat was let in by the folder's trust switch: you may never have looked at it."
NO_TOOL = ("If it has not taken the seat by {time}, that chat may lack Sinter's tool: `python sinter.py status`. Its window may "
           'be closed, too: open that chat.')
NOBODY_DOES = ('While it holds the seat, open Claude chats go on by the plan it holds (`plan`, `advance`); nobody does these: '
               'new work outside that plan, the board page kept fresh with no Claude '
               'chat open, side-bar requests, notifications, reopening a closed chat. A push of protected files, '
               'protected landings and `decided` wait for a Claude chat or for you.')
OPEN_IT = 'That chat is closed: open it, and it takes the seat by itself.'
MAYBE_CLOSED = 'If that chat is closed, open it.'
SAY_THERE = "If it does not take the seat by itself, say in that chat: take the coordinator's seat."
STAYS_HERE = "This chat's own backlog, questions and notes stay with it."
FIRST_BINDING = 'From then on push, land and publish ask who holds the seat.'
NOT_RUNG = "That chat could not be woken from here. Tell the user: in that chat, say: take the coordinator's seat."


@dataclass(frozen=True)
class _Plan:
    by: str  # how the holder is proven
    harness: str  # the holder's
    chat: str  # the holder's
    target: str  # a chat's id; the holder's own: it keeps the seat; '': a new chat
    to_harness: str


def hand_over(root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str], stamp: str) -> int:
    """An offer, always: this verb never empties the seat nor keeps it for anybody. The holder is proven twice, before
    the slow reads and again in the write."""
    if (flags := hand.flags_refusal(args)) is not None:
        return role._say(flags)
    if seat_verbs.setup_first(project, COORDINATOR):
        return role._say(seat_verbs.SETUP_FIRST)
    now = hand.moment(stamp)
    outside = outside_caller(root, env, FORM, writes=False)
    walk = identity.read_walk() if outside is None else None
    with _reading(project) as conn:
        if conn is None:
            return role._say(seat_verbs.NOT_HELD.format(role=COORDINATOR))
        plan = _planned(conn, project, env, walk, outside, args.to)
        if isinstance(plan, str):
            return role._say(plan)
        is_kept = plan.target == plan.chat
        opened = moves.open_move(conn, now)
        if is_kept and opened is None:
            out.outcome(out.NO_CHANGE)
            print(KEEPS.format(ended=''))
            return 0
        # A press that led nowhere locks nobody out: asked again, a new offer replaces one that was started. The backup's would end
        # with this very act of the holder.
        if opened is not None and not opened.started and opened.by != moves.BACKUP and (opened.to, opened.harness) == (plan.target, plan.to_harness):
            out.outcome(out.NO_CHANGE, plan.target or plan.to_harness)
            if not plan.target:
                print('\n'.join([SAME_START, *_answer(conn, project, opened, None, now)]))
                return 0
            print(SAME_OFFER.format(name=moves.chat_shown(conn, project, plan.target, plan.to_harness),
                                    time=moves.clock(opened.ends)))
            return 0
        if not is_kept and (refusal := moves.too_many(conn, now)) is not None:
            return role._say(refusal)
        bound = roles.binding(conn, COORDINATOR)
    text, refusal = '', None
    found, tip, is_open = dict[str, object](), None, None
    if not is_kept:
        text, refusal = seat_verbs._note_text(args, codex.Speech(root, project, env, None))
        with _reading(project) as conn:
            assert conn is not None  # read a moment ago
            refusal = refusal or _name_refusal(conn, root, project, env, plan, text)
            if refusal is not None:
                return role._say(refusal)
            found = dict(facts.collect_facts(project, bound.claim_tip if bound else None, conn))
            is_open = _is_open(conn, root, env, outside, plan)
        if not plan.target and (refusal := _start_refusal(project, plan.to_harness, env, now)) is not None:
            return role._say(refusal)
        tip = seat_verbs._main_tip(project)
    from sessions_launch import offered_config  # call time: it loads the listing
    config = '' if is_kept else offered_config(root, env, is_outside=outside is not None)
    if outside is not None:
        outside = outside_caller(root, env, FORM, writes=True)
    with _writing(project) as conn:
        if _planned(conn, project, env, walk, outside, args.to) != plan:
            return role._say(hand.CHANGED)
        if is_kept:
            return _kept(conn, project, now)
        move = moves.offer(conn, now, to=plan.target, harness=plan.to_harness, by=plan.by, tip=tip, facts=found, text=text,
                           config=config)
        if isinstance(move, str):
            return role._say(move)
        said = _answer(conn, project, move, is_open, now)
    out.outcome(f'offered to {move.to or "a new chat"}', f'revision {move.revision}')
    print('\n'.join(said))

    def tell() -> None:  # after the commit: the woken chat needs the lock, and reads the row
        try:
            is_told = moves.tell_target(root, project, env, move)
        except Exception:  # noqa: BLE001 - the offer stands; that nobody was told must still be said
            is_told = False
        if not is_told and move.harness != CLAUDE:
            print(NOT_RUNG)
    _tell_windows(project, f'{move.made} seat offered')  # before the ring, which can take seconds
    once_saved(tell)
    return 0


def _start_refusal(project: Path, harness: str, env: Mapping[str, str], now: datetime) -> str | None:
    """Why `launch` could start no such chat here."""
    from sessions_offer_outside import CODEX_RUN, NO_CODEX_PART, unmarked_environment  # call time: as above
    if harness == CODEX and not (Path.home() / CODEX_RUN).is_file():
        return NO_CODEX_PART
    if starts.questions_left(project, now) is None:
        return starts.no_folder()
    try:
        starts.program(harness, unmarked_environment(env))
    except Refusal as refusal:
        return str(refusal)
    return None


def _tell_windows(project: Path, text: str) -> None:
    """VS Code's windows read `offer --json` again, once this command is saved."""
    from sessions_offer import nudge  # call time: it loads the listing
    once_saved(lambda: nudge(project, text))


def tell_taken(project: Path, stamp: str) -> None:
    """After a move its holder did not make: the windows, and every Claude chat's mod: a former coordinator's chat reloaded since the offer has seen its stamp already."""
    def tell() -> None:
        write_atomic((project / DATABASE).with_name(moves.NUDGE_FILE), f'{stamp} taken')
    _tell_windows(project, f'{stamp} the seat was taken')
    once_saved(tell)


def _planned(conn: store.Connection, project: Path, env: Mapping[str, str], walk: list[identity.Proc] | None,
             outside: CoordinatorCaller | None, given: str) -> _Plan | str:
    """Who offers and to whom, or why not."""
    if outside is not None:
        assert outside.seat is not None and outside.chat is not None  # a proven chat outside Claude
        by, harness, chat = outside.proof or '', outside.seat.harness, outside.chat
    else:
        chat, refusal = _claude_holder(conn, project, env, walk)
        if refusal is not None:
            return refusal
        by, harness = 'session', CLAUDE
    target = _target(conn, project, given.strip(), harness, chat)
    return target if isinstance(target, str) else _Plan(by, harness, chat, *target)


def _claude_holder(conn: store.Connection, project: Path, env: Mapping[str, str],
                   walk: list[identity.Proc] | None) -> tuple[str, str | None]:
    """(the holder's row, why the caller is not it)."""
    caller = identity.resolve(env, project, walk, conn)
    asker = planning._by_session(conn, COORDINATOR, caller, joined=False)
    seat = roles.binding(conn, COORDINATOR)
    if seat is not None:
        return seat.holder or '', seat_verbs._release_refusal(conn, COORDINATOR, seat, asker)
    record = seat_verbs._legacy(conn)
    if record is None:
        return '', seat_verbs.NOT_HELD.format(role=COORDINATOR)
    if (record.holder not in seat_verbs._conversations(conn, caller.session_rows)
            and not identity.runs_as(env, walk, record.pid, record.proc_start)):
        return '', asker.refusal or seat_verbs.HELD.format(role=COORDINATOR, member=record.holder[:8], harness=CLAUDE)
    row = store.key_of(conn, record.holder)
    return str(row), NOT_REGISTERED if row is None else None


# -- the target ------------------------------------------------------------------------------------------------------

def _target(conn: store.Connection, project: Path, given: str, harness: str, holder: str) -> tuple[str, str] | str:
    """(chat, its tool), or why there is none. ('', tool): a new chat."""
    if (new := NEW.get(given.casefold())) is not None:
        return '', new
    held = _held_before(conn)
    if (tool := given.casefold()) in (CLAUDE, CODEX):
        if tool == harness:  # the chat of that tool that held the seat last is the holder
            return holder, harness
        chat = next((each for each in held if each[1] == tool and _why_gone(conn, *each) is None), None)
        if chat is None:
            return '', tool
    else:
        chat = _named(conn, given)
    if chat is None:
        return NOT_A_CHAT.format(given=note_text.one_line(given), chats=_chats(conn, project, CLAUDE)
                                 + _chats(conn, project, CODEX))
    if chat[0] == holder:
        return chat
    why = _why_gone(conn, *chat) or moves.holds_work(conn, chat[0])
    if why is None and harness != CLAUDE and chat not in held:
        why = UNKNOWN_TO_CODEX
    return chat if why is None else CANNOT.format(name=moves.chat_shown(conn, project, *chat), why=why)


def _held_before(conn: store.Connection) -> list[tuple[str, str]]:
    """The chats that held the seat, the last one first. By the log's column: a merge of rows leaves the detail as it was."""
    found = list[tuple[str, str]]()
    for (member_id,) in conn.execute("SELECT member_id FROM role_log WHERE role = ? AND action IN "
                                     "('claim', 'takeover', 'bound') ORDER BY rowid DESC", (COORDINATOR,)):
        member = roles.member(conn, COORDINATOR, member_id) if member_id else None
        chat = member.chat_member if member is not None and member.harness != CLAUDE else member_id
        if member is not None and chat and (chat, member.harness) not in found:
            found.append((chat, member.harness))
    return found


def _named(conn: store.Connection, given: str) -> tuple[str, str] | None:
    """The chat of that id, or the one Claude chat of that name."""
    if CODEX_CHAT_ID.fullmatch(given):
        member = roles.member(conn, COORDINATOR, given)  # `role show` names the member, not its chat
        chat = msg_store.chat_member(conn, member.chat_member if member is not None and member.chat_member else given)
        return (chat.member_id, chat.harness) if chat is not None and chat.harness == CODEX else None
    rows = _claude_rows(conn)
    named = [row for row in rows if row == given] or [row for row, name in rows.items()
                                                      if given and name.casefold() == given.casefold()]
    return (named[0], CLAUDE) if len(named) == 1 else None


def _claude_rows(conn: store.Connection) -> dict[str, str]:
    return {str(row['id']): row['name'] or '' for row in conn.execute(
        'SELECT id, name, conversation_id FROM sessions WHERE has_file = 1 ORDER BY id DESC')
        if not row['conversation_id'].startswith((AG_PREFIX, PI_PREFIX, SHELF_PREFIX))
        and not CODEX_CHAT_ID.fullmatch(row['conversation_id'])}


def _why_gone(conn: store.Connection, chat: str, harness: str) -> str | None:
    if harness == CLAUDE:
        if chat not in _claude_rows(conn):
            return msg_store.CHAT_GONE
    else:
        found = msg_store.chat_member(conn, chat)
        if found is None or found.state == 'left':
            return msg_store.CHAT_GONE
        if found.state == 'revoked' or msg_store.was_revoked(conn, found.thread_hash):
            return WAS_REVOKED
        if found.state != 'member':
            return WAITS
    member = moves.role_member(conn, chat, harness)
    if member is not None and member.left_at is not None:
        return LEFT_ROLE.format(join=JOIN_HERE if harness == CLAUDE else JOIN_CODEX.format(chat=chat))
    return None


def _chats(conn: store.Connection, project: Path, tool: str) -> str:
    ids = (list(_claude_rows(conn)) if tool == CLAUDE else
           [chat.member_id for chat in msg_store.live_members(conn) if chat.harness == tool and chat.state == 'member'])
    lines = '\n'.join(f'  {moves.chat_shown(conn, project, chat, tool)}' for chat in ids[:LISTED_MAX])
    return CHATS.format(tool=tool.capitalize(), lines=lines) if lines else ''


# -- what is checked and said ----------------------------------------------------------------------------------------

def _name_refusal(conn: store.Connection, root: Path, project: Path, env: Mapping[str, str], plan: _Plan,
                  text: str) -> str | None:
    """A Codex chat writes or reads this note: no private name goes in it, and to it only where that can be told."""
    if CODEX not in (plan.harness, plan.to_harness):
        return None
    shown = private.loaded(conn, root, project, env, needs_list=plan.to_harness == CODEX)
    if plan.to_harness == CODEX and (unlisted := shown.list_refusal(COORDINATOR)) is not None:
        return unlisted
    return private.NAME_IN_NOTE if text and shown.unchecked is None and shown.holds(text) else None


def _is_open(conn: store.Connection, root: Path, env: Mapping[str, str], outside: CoordinatorCaller | None,
             plan: _Plan) -> bool | None:
    """Whether the Claude chat runs; None: another tool's, or that cannot be told."""
    if plan.to_harness != CLAUDE or not plan.target:
        return None
    if outside is None:
        return seat_verbs.claude_chat_open(conn, plan.target, find_caller(root, env, need_records=False).every_record)
    return seat_verbs.claude_chat_open(conn, plan.target, outside.caller.every_record, outside.state_of)


def _answer(conn: store.Connection, project: Path, move: moves.Move, is_open: bool | None,
            now: datetime) -> list[str]:
    time = moves.clock(move.ends)
    if not move.to:
        return _answer_new(project, move, time, now)
    said = [TELL, OFFERED.format(name=moves.chat_shown(conn, project, move.to, move.harness), time=time)]
    if move.harness == CLAUDE:
        said += [*([] if is_open else [OPEN_IT if is_open is False else MAYBE_CLOSED]), SAY_THERE]
    else:
        said += _about_codex(conn, project, move, time, now)
    return [*said, STAYS_HERE, *([] if move.revision else [FIRST_BINDING])]


def _about_codex(conn: store.Connection, project: Path, move: moves.Move, time: str, now: datetime) -> list[str]:
    """What the user knows of the Codex chat that is offered the seat: how it was let in first."""
    chat = msg_store.chat_member(conn, move.to)
    let_in = chat.admitted_by or '' if chat is not None else ''
    return [{msg_trust.BY_TRUST: BY_TRUST, msg_trust.BY_START: BY_START, msg_trust.BY_PRESS: BY_PRESS}.get(let_in, BY_CODE), NO_TOOL.format(time=time),
            *([ASKED_LATER.format(minutes=starts.SEAT_START_ASK_SECONDS // 60)] if starts.questions_left(project, now) else []),
            NOBODY_DOES]


def _answer_new(project: Path, move: moves.Move, time: str, now: datetime) -> list[str]:
    from sessions_offer import _account_line, _script_line  # call time: it loads the listing
    left = starts.questions_left(project, now)
    ask = starts.no_folder() if left is None else (ASKS if left else ASKS_NO_MORE).format(
        name=starts.chat_name(move.start_uuid), folder=project, count=starts.SEAT_STARTS_PER_DAY,
        line=_script_line(f'launch --offer {move.start_uuid}'))
    account = _account_line(str(move.start['config'])).strip()
    said = [TELL, OFFERED_NEW.format(chat=moves.NEW_CHAT.format(tool=move.harness.capitalize()), ask=ask, time=time),
            *([account] if account else [])]
    return [*said, *_about_new(move), STAYS_HERE, *([] if move.revision else [FIRST_BINDING])]


def _about_new(move: moves.Move) -> list[str]:
    return [FIRST_START, *([ON_A_MAC] if sys.platform == 'darwin' else []), NOBODY_DOES] if move.harness != CLAUDE else []


def _kept(conn: store.Connection, project: Path, now: datetime) -> int:
    move, ended = moves.open_move(conn, now), ''
    if move is not None:
        moves.end(conn, move, moves.KEPT, now)
        _tell_windows(project, f'{now.strftime(moves.STAMP)} seat kept')
        ended = OFFER_ENDED.format(name=moves.chat_shown(conn, project, move.to, move.harness))
    out.outcome(out.DONE)
    print(KEEPS.format(ended=ended))
    return 0


# -- a Claude chat takes it ------------------------------------------------------------------------------------------

NOT_STARTED_HERE = ("Sinter cannot see that this chat was started by the user's press, so the seat stays where it is. This "
                    "can happen when the command runs in a sandbox. Tell the user; only if the user agrees, run this same line "
                    'outside the sandbox.')
REGISTER_FIRST = 'This chat has no row here yet: run sessions.py register first, then this again. The offer stands.'


def _started_row(conn: store.Connection, move: moves.Move) -> str | None:
    """The row of the Claude chat the user's press started, by its first id: a /clear keeps the row."""
    row = store.key_of(conn, move.start_uuid) if move.started else None
    return str(row) if row is not None else None


def claim_offered(root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str], stamp: str) -> int | None:
    """`role claim coordinator` of the Claude chat with the open offer. None: it has none, the seat's other rules answer."""
    now = hand.moment(stamp)
    if args.dry_run or args.mine:  # refused there
        return None
    with _reading(project) as conn:
        move = moves.open_move(conn, now) if conn is not None else None
        if conn is None or move is None or move.harness != CLAUDE:
            return None
        walk = identity.read_walk()
        rows, started, start = set(map(str, identity.resolve(env, project, walk, conn).session_rows)), None, None
        if move.to not in rows:
            started = _started_row(conn, move)
            if started is None or started not in rows:
                return None
            if started not in _claude_rows(conn):
                return role._say(REGISTER_FIRST)
    if started is not None:
        start = starts.started_claude_above(walk, project)
        if start is None or start.uuid != move.start_uuid:
            if not starts.was_used(move.start_uuid):
                return role._say(NOT_STARTED_HERE)
            with _reading(project) as conn:  # its first claim was not saved
                return role._say(moves.used_up(conn, project) if conn is not None else hand.CHANGED)
    process, asked = role._own_process(root, env), None
    if move.by == moves.BACKUP:
        from sessions_seat_look import asked_again  # call time: it imports this module
        asked = asked_again(project, now, move.to, None)
    with _writing(project) as conn:
        caller = identity.resolve(env, project, walk, conn)
        chat = move.to if start is None else started or ''
        is_proven = caller.how in ('env', 'bridge') and chat in map(str, caller.session_rows)
        taken = hand.CHANGED if not is_proven else moves.take(conn, chat, 'session', now, process, asked=asked, root=root) if start is None else (
            moves.take(conn, chat, 'session', now, process, start_uuid=start.uuid, begin=lambda: starts.use(start), how=start.how, root=root))
        if isinstance(taken, str):
            role._log(conn, stamp, COORDINATOR, chat, 'claim refused', {'refusal': taken, 'how': caller.how})
            return role._say(taken)
        writer = note_text.note_writer(conn, COORDINATOR, taken.former, work.chat_name(conn, COORDINATOR, taken.former))
    first = [to_taker(project, now)] if taken.move.by == moves.BACKUP else []
    if taken.move.by in (*moves.BY_USER, moves.BACKUP):
        tell_taken(project, stamp)
    print('\n'.join([*first, f'you hold {COORDINATOR} now (revision {taken.revision})',
                     *note_text.framed_note(writer, taken.move.facts, taken.move.text)]))
    if not role.fence_installed(project):
        print(role.NO_HOOK)
    return 0
