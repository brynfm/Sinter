"""The user's press on an offer made without a button card: `offer --json` gives Sinter's VS Code extension the words
of its Start question, and `launch --offer UUID`, in the terminal the press opens or the user's own, makes the offer an
opened session's row once, just before Claude Code starts.

An offer is written by the proven coordinator or the user's terminal. Only `--offer` starts one: the extension also runs
plain `launch UUID` for files in the board folder, which any chat can write. `_terminal_only` stops a chat that runs it
by mistake; it is no lock: a chat with a shell can start `claude` itself, and change the brief after the press.

Part of sessions.py, one module per area."""
from __future__ import annotations

import dataclasses
import functools
import json
import shlex
import sys
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import sessions_launch as launching
import sessions_opened_store as opened
import sessions_store as store
from sessions_base import CODEX_CHAT_ID, config_root, CORE_ROLES, NOT_SET_UP, process_state, Record, Refusal, _stamp, State
from sessions_coordination import project_coordinator
from sessions_directory import _terminal_only, build_directory, find_caller
from sessions_files import _reading, _writing
from sessions_offer import _load, _replace, brief_changed, JOINED, LAPSED, Offer, OFFERED, STARTED, WITHDRAWN
from sessions_seat_move_lines import offered_seat
from sessions_transcript import find_transcript

ONLY_A_PRESS = ('{handle} ({name}) is an offer, and only your press starts it: Start in VS Code, or start on the '
                "board's row under Needs you.")
OLD_QUESTION = ("This question is old: its offer is over or was replaced. Nothing started. Press the newest question, or ask in the "
                "coordinator's chat again.")
ENDED = {WITHDRAWN: 'was withdrawn', LAPSED: 'is too old'}
OPEN_AGAIN = {'pi': ': sessions.py resume {joined} shows how to open it again',
              'codex': ': codex resume, run in the project folder, lists it'}  # Sinter keeps no id of a Codex chat
OPEN_AGAIN_IN_VS_CODE = {**OPEN_AGAIN, 'codex': ": Codex's own list in VS Code shows it"}  # no `codex` command here
NOT_HERE = '{handle} ({name}) is no Claude offer: nothing started.'
NAME_HELD = 'A running or opening session is called {name} already, so {handle} starts nothing: ask the coordinator for another name.'


def startable(root: Path, project: Path, now: datetime) -> list[Offer]:
    """The open offers `launch` can start, oldest first: not one whose brief is gone (its session forgotten), nor one
    whose chat exists and never took the offer. An outside chat has no row or transcript under the offer's id: its own
    fields are judged instead, and an unknown tool's offer is never listed as a Claude one."""
    with _reading(project) as conn:
        if conn is None:
            return []
        waiting = [offer for offer in _load(conn)[1] if not offer.card and offer.state_at(now) == OFFERED
                   and opened.brief_copy(project, offer.uuid).is_file()]
        rows = {offer.uuid: opened.opened_row(conn, offer.uuid) for offer in waiting}

    def can_start(offer: Offer) -> bool:
        if offer.harness:
            from sessions_offer_outside import is_sound  # lazy: heavy, and only an outside offer needs it
            return is_sound(offer)
        row = rows[offer.uuid]
        return (row is None or row['opened_state'] != 'running') and find_transcript(root, offer.uuid) is None
    return [offer for offer in waiting if can_start(offer)]


def board_offers(root: Path, project: Path, now: datetime, records: list[Record] | None = None) -> list[dict[str, str]]:
    """`records`: as seat_offers'."""
    seat = [{'uuid': each['uuid'], 'name': each['name'], 'at': each['at'],
             'why': f"{each['harness']}: {each['why']}" if 'harness' in each else each['why']}
            for each in seat_offers(root, project, records, now)]
    return [{'uuid': offer.uuid, 'name': offer.name, 'why': f'{offer.label}: {offer.why}' if offer.harness else offer.why,
             'at': offer.at}
            for offer in startable(root, project, now)] + seat


def seat_offers(root: Path, project: Path, records: list[Record] | None, now: datetime) -> list[dict[str, Any]]:
    """The new chat for the coordinator's seat, while its start waits for the press. `records`: every chat's; None: a closed
    Claude chat it was offered to cannot be told from an open one."""
    from sessions_seat_start import offered  # call time: it reads the seat's parts, above this module
    with _reading(project) as conn:
        return offered(conn, root, records, now) if conn is not None else []


def print_startable(root: Path, env: Mapping[str, str], now: datetime) -> int:
    caller = find_caller(root, env, need_records=False)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    from sessions_join_pressed import joins  # call time, all: they load the messages', the landings' and the seat's parts
    from sessions_land_press import landings
    from sessions_seat_backup import backup_list
    from sessions_seat_press import seat_press
    from sessions_seat_silent import look_behind, WINDOW
    print(json.dumps({'project': str(caller.root), 'offers': [
        {'uuid': offer.uuid, 'name': offer.name, 'why': offer.why, 'model': offer.model, 'config': offer.config,
         'by': offer.by, 'chat': offer.chat if CODEX_CHAT_ID.fullmatch(offer.chat) else '', **(_outside_words(offer, env) if offer.harness else _role_word(offer))}
        for offer in startable(root, caller.root, now)] + [
            {name: value for name, value in entry.items() if name != 'at'}
            for entry in seat_offers(root, caller.root, caller.every_record, now)], 'seat': offered_seat(root, caller.root, caller.every_record, now),
        'seatPress': seat_press(root, caller.root, env, caller.every_record, now), 'joins': joins(caller.root, env, now),
        'landings': landings(caller.root, now), 'backup': backup_list(caller.root, env, caller.every_record, now)}))
    look_behind(caller.root, env, now, WINDOW)
    return 0


def _outside_words(offer: Offer, env: Mapping[str, str]) -> dict[str, str | bool | None]:
    """`model` null: an extension too old to say what starts takes no such entry, so it never asks. `letsIn`: the question may
    say that the press lets the chat in, and an extension too old to say it leaves the chat to its code."""
    from sessions_join_started import may_let_in  # call time, both: they load most of the skill
    from sessions_offer_outside import CODEX
    said: dict[str, str | bool | None] = {'model': None, 'harness': offer.label, 'adds': offer.adds}
    return {**said, 'letsIn': True} if offer.harness == CODEX and may_let_in(env, offer.uuid) else said


def _role_word(offer: Offer) -> dict[str, str]:
    """The core role the press gives a Claude chat, for its question; a stored word that is none stays out."""
    return {'role': offer.role} if not offer.harness and offer.role in CORE_ROLES else {}


def starting_line(offer: Offer) -> str:
    """What a start in a terminal says of the offer, where no question came before it. The offering chat by its id alone:
    it chose its label itself."""
    by = f', offered as coordinator by Codex chat {offer.chat}' if offer.chat else ''
    role = f' with the core role {said}' if (said := _role_word(offer).get('role')) else ''
    return f'Starting {offer.name}, a {offer.label} chat{role}, from {offer.handle}{by}.'


def outside_offer(env: Mapping[str, str], project: Path, uuid: str, pressed: bool) -> Offer | None:
    """The Pi or Codex offer this press names, once the press itself is allowed; None for a Claude offer or no offer,
    which `start_offer` and `launch` judge."""
    offer, _ = _found(project, uuid)
    if offer is None or not offer.harness:
        return None
    if not pressed:
        raise Refusal(ONLY_A_PRESS.format(handle=offer.handle, name=offer.name))
    refuse_other_account(f'{offer.handle} ({offer.name})', offer.config, env)
    _terminal_only(env)
    return offer


def refuse_old_question(project: Path, uuid: str) -> None:
    """A press of an id that no offer and no opened session has: its question stood there longer than its offer."""
    if _found(project, uuid)[0] is None and launching._opened(project, uuid) is None:
        raise Refusal(OLD_QUESTION)


def start_offer(root: Path, env: Mapping[str, str], project: Path, uuid: str, now: datetime, pressed: bool,
                state_of: Callable[[int, int | None], State] = process_state) -> Callable[[], None]:
    """Before `launch`: an open offer becomes started, with its opened row; anything `launch` may not start is refused.
    Writes nothing for an id no offer has, or one whose chat exists: `launch` resumes that as before. `pressed`:
    `--offer` was given. Returns the way back, for a `launch` that then starts no program.
    Never claims the project: the command's own transaction would then stay open for as long as Claude Code runs."""
    offer, row = _found(project, uuid)
    if offer is None or offer.card:
        return _nothing
    if offer.harness:  # backstop: `outside_offer` took it before; past here it would start as a Claude chat
        raise Refusal(NOT_HERE.format(handle=offer.handle, name=offer.name))
    refuse_other_account(f'{offer.handle} ({offer.name})', offer.config, env)
    if find_transcript(config_root(env), row['conversation_id'] if row is not None else offer.uuid) is not None:
        return _nothing
    if not pressed:
        raise Refusal(ONLY_A_PRESS.format(handle=offer.handle, name=offer.name))
    _terminal_only(env)
    running, unsure = names_running(root, env, now, state_of)
    coordinator = project_coordinator(project)
    with _writing(project) as conn:
        found = still_offered(conn, project, offer, now)
        if any((held or '').casefold() == found.name.casefold() for session_id, held in running.items()
               if session_id != found.uuid):  # its own chat, still at a first question: launch says it is open
            raise Refusal(NAME_HELD.format(name=found.name, handle=found.handle))
        try:
            new_row = _write_row(conn, project, found, env, now, running, unsure,
                                 store.key_of(conn, coordinator.holder) if coordinator is not None else None)
        except opened.NameTaken:
            raise Refusal(NAME_HELD.format(name=found.name, handle=found.handle)) from None
        started = dataclasses.replace(found, state=STARTED, started_at=_stamp(now))
        _replace(conn, project, started, now)
    if found.chat or _role_word(found):
        print(starting_line(found), flush=True)  # before the program takes the screen
    return functools.partial(_undo, project, found, started, new_row, now)


def names_running(root: Path, env: Mapping[str, str], now: datetime,
                  state_of: Callable[[int, int | None], State]) -> tuple[dict[str, str | None], bool]:
    """The running sessions' names by id, and whether a record that could not be read may hide one."""
    directory = build_directory(root, env, now, state_of, caller=find_caller(root, env))
    return ({row.session_id: directory.display.get(row.session_id) or row.name for row in directory.running},
            directory.unreadable > 0)


def still_offered(conn: store.Connection, project: Path, offer: Offer, now: datetime) -> Offer:
    """The offer as the start's own write reads it: gone, not open or its brief changed -> refused."""
    found = next((each for each in _load(conn)[1] if each.uuid == offer.uuid), None)
    if found is None or not opened.brief_copy(project, offer.uuid).is_file():
        raise Refusal(f'{offer.handle} ({offer.name}) is gone: ask the coordinator to offer it again.')
    _refuse_not_open(found, now)
    if brief_changed(project, found):
        raise Refusal(f'{offer.handle} ({offer.name}) starts nothing: its brief was changed after the offer. Ask the '
                      'coordinator to offer it again.')
    return found


def _nothing() -> None:
    """The way back of a start that wrote nothing."""


def _undo(project: Path, before: Offer, started: Offer, new_row: bool, now: datetime) -> None:
    with _writing(project) as conn:
        if next((each for each in _load(conn)[1] if each.uuid == started.uuid), None) != started:
            return  # joined, or started again, meanwhile
        _replace(conn, project, before, now)
        if new_row and (key := store.key_of(conn, started.uuid)) is not None:
            opened.delete_opening(conn, key)


def refuse_other_account(name: str, config: str, env: Mapping[str, str]) -> None:
    """The offerer's account folder is where the chat's names, transcript and state are looked up: started on another,
    a second chat could later start under the same id."""
    here = launching.env_delta(env).get(launching.KEPT_ENV) or ''
    if here == config or (here and config and launching._same_folder(here, config)):
        return
    to_do = account_step(config) or f'Clear {launching.KEPT_ENV} there'
    raise Refusal(f'{name} belongs to {config or "the default account folder"}, this terminal '
                  f'to {here or "the default one"}: nothing started. {to_do}, then run the same line again.')


def account_step(config: str) -> str:
    """What the user's own terminal needs first, '' for the default account."""
    if not config:
        return ''
    quoted = "'" + config.replace("'", "''") + "'"  # PowerShell's own escape
    return 'Run ' + (f'$env:{launching.KEPT_ENV} = {quoted}' if sys.platform == 'win32'
                     else f'export {launching.KEPT_ENV}={shlex.quote(config)}') + ' in it first'


def _found(project: Path, uuid: str) -> tuple[Offer | None, Any]:
    with _reading(project) as conn:
        offer = next((each for each in _load(conn)[1] if each.uuid == uuid.strip().lower()), None)
        return offer, opened.opened_row(conn, offer.uuid) if conn is not None and offer is not None else None


def _refuse_not_open(offer: Offer, now: datetime) -> None:
    state = offer.state_at(now)
    if state == JOINED and offer.harness:
        import sessions_msg_ring as ring  # call time: it loads what finds and starts programs
        ways = OPEN_AGAIN if ring.extension_only() is None else OPEN_AGAIN_IN_VS_CODE
        again = ways.get(offer.harness, '').format(joined=offer.joined_name)
        raise Refusal(f'{offer.handle} ({offer.name}) joined already{again}.')
    if state == JOINED:
        raise Refusal(f'{offer.handle} ({offer.name}) is already running or was: the board lists it as {offer.joined_name}.')
    if state == STARTED:
        raise Refusal(f'{offer.handle} ({offer.name}) was started at {offer.started_at} already: look for its terminal. '
                      f'It can be started again {opened.OPEN_START_MINUTES} minutes after that if it never came up.')
    if state != OFFERED:
        raise Refusal(f'{offer.handle} ({offer.name}) {ENDED[state]}, so nothing starts: ask the coordinator to offer it '
                      'again.')


def _write_row(conn: store.Connection, project: Path, offer: Offer, env: Mapping[str, str], now: datetime,
               running: Mapping[str, str | None], unsure: bool, parent: int | None) -> bool:
    """Whether the row is new, not one from a start that never came up."""
    route = start_route(project, offer.uuid, offer.name, env)
    key = store.key_of(conn, offer.uuid)
    if key is None:
        opened.record_opening(conn, offer.uuid, offer.name, parent, route, offer.model, _stamp(now), running.keys(),
                              unsure=unsure, cwd=str(project))
    else:
        opened.renew_opening(conn, key, parent, route, _stamp(now), running.keys(), unsure=unsure)
    return key is None


def start_route(project: Path, uuid: str, name: str, env: Mapping[str, str]) -> str:
    """VS Code's terminal, or the tmux session its extension wraps the start in (tmux hides TERM_PROGRAM)."""
    in_code = env.get('TERM_PROGRAM') == 'vscode' or (
        'TMUX' in env and launching.tmux_has(launching.tmux_session(project, uuid, name)))
    return 'vscode' if in_code else 'console'
