"""`ask --for S --decide aN --option K --why "<reason>" [--taste]`: the coordinator picks one of the options a session gave with its
own question, for the user. Always in an autonomous project; elsewhere only where the user allowed it beforehand and is
away. Every doubt refuses. Part of sessions.py, one module per area."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

import sessions_halt
import sessions_land_press as land_press
import sessions_relayed as relayed
import sessions_store as store
import sessions_while_away as while_away
from sessions_ask import _ask_number, _place_back, _refuse_unrelayable, _their_ask
from sessions_ask_items import Ask, DECIDED, FROM_COORDINATOR, key_of, OWN
from sessions_base import _clock, _line, LINE_MAX, _one_line, process_state, Refusal, _stamp, State
from sessions_coordination import BY_PROCESS, coordinator_process, project_coordinator
from sessions_directory import build_directory, _mine, send_address, _session_caller
from sessions_files import load_session_files, _writing
from sessions_land_worktree import OK_WORDS
from sessions_mode import AUTONOMOUS
from sessions_park import park_of
from sessions_remote import _remote_of
from sessions_resolve import resolve_session
from sessions_seat import outside_seat

ONLY = 'Only the coordinator decides an ask for the user, from its own proven process.'
WAITS = 'A chat outside Claude coordinates now: the answer waits until the seat is back with Claude.'
OWN_CARD = 'That is you: a question of your own is never decided by you; the user answers it.'
FILE_OPTIONS = 'a{id} has fewer than two options: ask the chat to file options, one per line (ask --why --detail).'


def options_of(detail: str) -> list[str]:
    return [line.strip() for line in detail.splitlines() if line.strip()]


def _is_autonomous(conn: store.Connection) -> bool:
    try:
        return store.get_setting(conn, 'mode') == AUTONOMOUS
    except ValueError:  # not JSON
        return False


def _why_not_now(conn: store.Connection, project: Path) -> str | None:
    """Why nobody may decide here now, whatever the ask."""
    halt = sessions_halt.standing_in(conn)
    if halt is not None:
        return f'the user\'s {halt.state} stands: nothing is decided until they resume'
    if _is_autonomous(conn):
        return None
    if (why := while_away.why_not(conn, project)) is not None:
        return f'the coordinator may not decide for the user in this project: {why}'
    remote = _remote_of(store.get_setting(conn, 'remote'))
    if not remote.on:
        return 'the user is not away (remote is off): ask them'
    return f'the user typed here at {_clock(remote.typed_at)}: ask them' if remote.typed_at else None


def _why_not_this(conn: store.Connection, key: int, ask_id: int) -> str | None:
    """Why this ask is not the coordinator's to decide, read in the write."""
    with store.classified(conn.path):
        row = conn.execute('SELECT turn, origin FROM asks WHERE session = ? AND id = ?', (key, ask_id)).fetchone()
        waits = conn.execute('SELECT 1 FROM ask_answers WHERE session = ? AND id = ?', (key, ask_id)).fetchone()
    if waits is not None:
        return f'a{ask_id} has an answer its chat has not read yet: nothing replaces it'
    if row is None:
        return f'a{ask_id} is closed'
    if row['turn']:  # the chat's next prompt drops it, and an answer with it
        return f'a{ask_id} is a question its turn or a dialog left open: the chat files it itself, with its options'
    if land_press.names_ask(conn, ask_id):
        return f'a{ask_id} is a landing\'s question: only the user\'s press answers it'
    if _is_autonomous(conn):
        return f'a{ask_id} was put there by the coordinator: the chat files its own question' \
            if row['origin'] == FROM_COORDINATOR else None
    if row['origin'] != OWN:
        return f'nothing shows that the chat filed a{ask_id} itself: it files its own question'
    return f'a{ask_id}: the user has it on the phone' if _on_phone(conn, ask_id) else None


def _on_phone(conn: store.Connection, ask_id: int) -> bool:
    """By the ask's id alone, which counts across the project: a /clear changes the session's. Or by another open ask
    with the same question: the phone shows them as one entry, and this one may have come after the push."""
    buzzed = {key.rpartition('#')[2] for key in _remote_of(store.get_setting(conn, 'remote')).buzzed}
    with store.classified(conn.path):
        keys = {str(row['id']): key_of(row['run'], row['why']) for row in conn.execute('SELECT id, run, why FROM asks')}
    return str(ask_id) in buzzed or keys.get(str(ask_id)) in {keys[number] for number in buzzed & keys.keys()}


def _shorter(text: str, over: int) -> str:
    return text if over <= 0 or len(text) <= 3 else text[:max(len(text) - over - 3, 0)] + '...'


def decided_line(ask_id: int, session: str, question: str, option: str, why: str) -> str:
    """The decided log's line: always `Ask aN of S: ` first, so no option reads as a landing's or a push's OK. Too long:
    the question is cut first, then the option; the answer's own row keeps all."""
    def whole() -> str:
        return f'Ask a{ask_id} of {_one_line(session)}: {question} -> {option}{"" if option.endswith(".") else "."} {why}'
    question, option, why = map(_one_line, (question, option, why))
    question = _shorter(question, len(whole()) - LINE_MAX)
    option = _shorter(option, len(whole()) - LINE_MAX)
    line = whole() if len(whole()) <= LINE_MAX else whole()[:LINE_MAX - 3] + '...'
    if line.startswith(OK_WORDS):
        raise Refusal('Nothing decided: the line would read as a landing\'s or a push\'s OK.')
    return line


def run_decide(root: Path, env: Mapping[str, str], now: datetime, name: str, ask: str, option: int, why: str,
               state_of: Callable[[int, int | None], State] = process_state, taste: bool = False) -> int:
    reason = _line('--why', why)
    caller = _session_caller(root, env)
    files = load_session_files(caller.root)
    mine, _ = _mine(caller, files)
    coordinator = project_coordinator(caller.root)
    if coordinator is None:
        raise Refusal(WAITS if outside_seat(caller.root) is not None else ONLY)
    if coordinator_process(caller, coordinator, state_of) is not True:  # None too: unreadable is no proof
        raise Refusal(f'{ONLY} {BY_PROCESS}')
    directory = build_directory(root, env, now, state_of, caller=caller)
    who = resolve_session(directory, name, files=files)
    if who.session_id == caller.session_id or (mine is not None and who.session_id in mine.former_ids):
        raise Refusal(OWN_CARD)
    target = files.get(who.session_id)
    held = list(target.asks) if target is not None else []
    found = _their_ask(who, held, _ask_number(ask, '--decide'))
    _refuse_undecidable(found, found.run, found.at_pc)
    options = options_of(found.detail)
    if len(options) < 2:
        raise Refusal(FILE_OPTIONS.format(id=found.id))
    if not 1 <= option <= len(options):
        raise Refusal(f'--option takes 1 to {len(options)}, the number of a line of a{found.id}\'s options.')
    chosen, stamp = options[option - 1], _stamp(now)
    line = decided_line(found.id, who.name, found.why, chosen, reason)
    with _writing(caller.root) as conn:
        seated = project_coordinator(caller.root)
        if seated is None or coordinator_process(caller, seated, state_of) is not True:
            raise Refusal(f'{ONLY} {BY_PROCESS}')
        key = store.key_of(conn, who.session_id)
        no = _why_not_now(conn, caller.root) or (_why_not_this(conn, key, found.id) if key is not None else 'no record')
        if no is not None:
            raise Refusal(f'Nothing decided: {no}.')
        on_phone = _on_phone(conn, found.id)
        written = relayed.record_relayed(conn, who.session_id, found, chosen, stamp, DECIDED,
                                         decided=(caller.session_id, reason))
        if written is None:
            raise Refusal(f'Nothing decided: a{found.id} is closed.')
        if written != ('', False):
            _refuse_undecidable(found, *written)
            raise Refusal(f'Nothing decided: a{found.id} waits for the user.')
        number = store.add_decision(conn, stamp, seated.holder, line, f'ask a{found.id} of {_one_line(who.name)}', taste,
                                    found.job)
    print(f'Decided for the user (d{number}): {who.name} a{found.id}, option {option}: {chosen}')
    if on_phone:
        print('The user has it on the phone too: say there that it is decided.')
    coordinated, wake = (caller, seated), f'Decided a{found.id}: run sessions.py ask --decision a{found.id}.'
    if (park := park_of(seated, who.session_id, target, now)) is not None:
        print(f'{who.name} is parked ({park.reason}): no line to send; it reads the answer once it goes on.')
        return 0
    row = next((row for row in directory.running if row.session_id == who.session_id), None)
    _place_back(root, env, now, who, row, found, directory, coordinated, state_of)
    address = send_address(row, directory.sharing(row)) if row is not None else None
    print(f'Wake {who.name}: send to {address} the line: {wake}' if address else
          f'{who.name} has no address now: it sees the answer in sessions.py ask when it next runs.')
    return 0


def _refuse_undecidable(found: Ask, run: str, at_pc: bool) -> None:
    _refuse_unrelayable(found.id, run, at_pc)
    if found.dialog:
        raise Refusal(f'a{found.id} is an open dialog: only the PC answers it.')
