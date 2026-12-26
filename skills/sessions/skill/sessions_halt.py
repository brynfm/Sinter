"""`halt` (j765, docs/2026-12-18-j758-zero-token-coordination-design.md D4): the user's stop, pause or wrap-up for the
whole project, in the store (settings `user_halt`). While one stands every automatic sender gets "hold": advance grants
and sends nothing, the board carries it (`halt`, one `held:` line) and the coordinator mod's decide sends no Carry on
and wakes for no stall. Never held: the user's own prompts, a session's own manual sends (send, grant).
Set and cleared only with the user's words: typed in the caller's own window, or relayed by the coordinator
(--relayed: its own process, the rule of `ask --for --answer --text`). Any proven session may set one; only the
coordinator's proven own process clears it (review I2: holding is the safe side), with the user's words, never on
its own decision, or the owner at the console (role_identity.owner_at_console: the user's own terminal, a vacant seat
included). No halt is set in a project with no coordinator. Accepted residual (review j769 M2): the coordinator's own
subagents share its process proof, so one could end a halt; every other session's subagents cannot. Part of
sessions.py, one module per area."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

import role_identity as identity  # the owner's console proof (approvals --apply's, msg admit's)
import sessions_store as store  # beside this script: the project's sessions database
import sessions_user_view as user_view  # process_walk read through the module: tests set the walk there
import sessions_wake_file as wake_file
from sessions_base import _clock, _line, NOT_SET_UP, process_state, Refusal, SESSION_ID, _stamp, State
from sessions_coordination import Coordinator, coordinator_process
from sessions_coordinator_store import note_pacing
from sessions_seat import closed_to_seat, project_seat
from sessions_directory import build_directory, find_caller, _session_caller
from sessions_files import _reading, _writing

SETTING = 'user_halt'  # {'state': STATES or None (resumed), 'at', 'by', 'session', 'relayed', 'words'}
STATES = ('stop', 'pause', 'wrap-up')
RESUME = 'resume'
NONE_STANDS = 'No stop, pause or wrap-up stands: automatic sends go out.'
NEEDS_WORDS = ("halt {action} needs --words: the user's words, word for word. The user's stop, pause, wrap-up or "
               "resume only: never a session's or the coordinator's own decision.")
RELAY_REFUSED = ("--relayed is the coordinator's, from its proven own process (as ask --for --answer). A coordinator "
                 "whose process cannot be proven here uses the mod's sessions tool, or asks the user to type it in "
                 "a session's own window; never records relayed words as typed.")
RESUME_REFUSED = ("halt resume is the coordinator's, from its proven own process: ask the coordinator to record the "
                  "user's resume. The user's request in this window goes ahead as their own prompt.")
USER_ENDS = ' The user ends a halt in their own terminal: sessions.py halt resume --words "<their words>".'
UNREADABLE_BY = 'an unreadable halt record'  # M3: a stored halt this version cannot read still holds
NOTHING_TO_RESUME = 'No stop, pause or wrap-up stands: nothing to resume.'
NO_COORDINATOR = ("This project has no coordinator, so nothing would hold sends and no session could end a halt: none "
                  'set. Stop sessions in their own windows.')
CONSOLE_REFUSED = ("halt resume without a session is the user's own, at their own terminal (never a Herdr window): the "
                   'console check did not pass. Nothing changed. A coordinator outside Claude Code (Codex, Pi) records the user\'s resume '
                   'with --relayed.')
AT_CONSOLE = 'the user at the console'


@dataclasses.dataclass(frozen=True)
class Halt:
    state: str  # one of STATES
    since: str  # stamp
    by: str  # the session that recorded it, by name
    relayed: bool  # the coordinator relayed the user's words; else typed in `by`'s own window
    words: str


def _halt_from(value: object) -> Halt | None:
    """The standing halt as stored; None only with no setting or a resume (`state` null). Fails closed (review M3,
    as the mod): any other value this version cannot read is a standing stop, said so."""
    if value is None or (isinstance(value, dict) and value.get('state') is None):
        return None
    fields = value if isinstance(value, dict) else {}
    since, by, words = fields.get('at'), fields.get('by'), fields.get('words')
    if (fields.get('state') not in STATES or not isinstance(since, str) or not isinstance(by, str)
            or not isinstance(words, str)):
        return Halt(state='stop', since=since if isinstance(since, str) else '', by=UNREADABLE_BY, relayed=False,
                    words='')
    return Halt(state=fields['state'], since=since, by=by, relayed=fields.get('relayed') is True, words=words)


def current(project: Path) -> Halt | None:
    """The project's standing halt, read in the command's own scope when it has one; None with no database."""
    with _reading(project) as conn:
        return standing_in(conn) if conn is not None else None


def standing_in(conn: store.Connection) -> Halt | None:
    """current, on a connection that is open."""
    try:
        return _halt_from(store.get_setting(conn, SETTING))
    except ValueError:  # no JSON: it stands, as any other this version cannot read
        return _halt_from({'state': UNREADABLE_BY})


def held_line(halt: Halt) -> str:
    """The one line a held send leaves on the board and in advance's answer."""
    return f'held: {halt.state} since {_clock(halt.since)} ({"relayed by" if halt.relayed else "typed in"} {halt.by})'


def stop_line(halt: Halt) -> str:
    """go's answer to every caller while a halt stands: no new step; the step under way is not undone."""
    how = 'relayed by' if halt.relayed else 'typed in'
    then = 'finish the step in hand, then park' if halt.state == 'wrap-up' else 'start no new step'  # review M4
    return f'Stop: {halt.state} since {_clock(halt.since)} ({how} {halt.by}); {then}.'


def outside_line(project: Path, halt: Halt) -> str:
    """stop_line for a chat outside Claude, with how it ends; a private session name reads "a chat"."""
    from sessions_external import _holds_private  # call time: it loads most of the skill
    shown = dataclasses.replace(halt, by='a chat') if _holds_private(project, halt.by) else halt
    return stop_line(shown) + USER_ENDS


def halt_data(halt: Halt | None) -> dict | None:
    """The board's `halt` (board.ts BoardHalt): what the mod holds its sends on. The words stay out: `halt` shows
    them."""
    if halt is None:
        return None
    return {'state': halt.state, 'since': halt.since, 'by': halt.by, 'relayed': halt.relayed, 'line': held_line(halt)}


def advance_held(halt: Halt) -> tuple[dict, list[str]]:
    """advance's answer while a halt stands: nothing granted, released or sent; `halt` tells the mod to hold nothing
    of a Done's (no next work went out, so it is delivered)."""
    answer: dict = {'released': [], 'sends': [], 'needs': [], 'cleared': [], 'halt': halt_data(halt)}
    return answer, [f"{held_line(halt)}: advance grants and sends nothing until the user's resume."]


def run_halt(root: Path, env: Mapping[str, str], now: datetime, action: str | None, words: str | None,
             relayed: bool = False, as_json: bool = False,
             state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`halt`: alone, what stands (--json: {"halt": data or null}); stop, pause or wrap-up records the user's words
    and holds every automatic send; resume, with the user's words, ends it."""
    if action is None:
        caller = find_caller(root, env)
        if not caller.set_up:
            raise Refusal(NOT_SET_UP)
        halt = current(caller.root)
        if as_json:
            print(json.dumps({'halt': halt_data(halt)}))
        else:
            print(NONE_STANDS if halt is None else f'{held_line(halt)}. The user\'s words: "{halt.words}"')
        return 0
    if action not in (*STATES, RESUME):
        raise Refusal(f'halt takes {", ".join(STATES)} or {RESUME}.')
    if not (words or '').strip():
        raise Refusal(NEEDS_WORDS.format(action=action))
    said = _line('--words', words)
    if action == RESUME and not relayed and not SESSION_ID.fullmatch(env.get('CLAUDE_CODE_SESSION_ID', '')):
        project, name, session = _console_owner(root, env), AT_CONSOLE, None  # j769 I1: the owner's own terminal
    else:
        project, name, session = _session_writer(root, env, now, action, relayed, state_of)
    halt = Halt(state=action, since=_stamp(now), by=name, relayed=relayed, words=said)
    with _writing(project) as conn:
        standing = standing_in(conn)
        if action == RESUME and standing is None:
            print(NOTHING_TO_RESUME)
            return 0
        store.set_setting(conn, SETTING, {'state': None if action == RESUME else action, 'at': halt.since, 'by': name,
                                          'session': session, 'relayed': relayed, 'words': said})
        if action == RESUME:
            note_pacing(conn, store.read_coordinator(conn) or {})  # a coordinator outside Claude: its plan goes on now
    if standing is not None and action == RESUME:
        print(f'Resumed: the {standing.state} since {_clock(standing.since)} ended; automatic sends go out again.')
        wake_file.wake_cleared(project, env, now)
        from sessions_claude_wake import halt_ended  # call time: it reads the halt from here
        halt_ended(root, project)
    else:
        print(f"{held_line(halt)}: advance, the mod's Carry on and its stall wakes hold until the user's resume "
              '(sessions.py halt resume --words "<their words>").')
    return 0


def _console_owner(root: Path, env: Mapping[str, str]) -> Path:
    """j769 I1 (b): the project a resume typed at the owner's own terminal ends; Refusal unless the console proof
    passes (no harness in the walk or env, the code typed back)."""
    caller = find_caller(root, env)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    walk = user_view.process_walk()
    if walk is None or not identity.owner_at_console(env, walk, identity.open_console(), 'end the halt'):
        raise Refusal(CONSOLE_REFUSED)
    return caller.root


def _session_writer(root: Path, env: Mapping[str, str], now: datetime, action: str, relayed: bool,
                    state_of: Callable[[int, int | None], State]) -> tuple[Path, str, str]:
    """A session's write: its project, its name with its short id (a name alone can pass as the user's), its id. Setting
    needs a coordinator in any tool; relaying or resuming, a Claude one's own process."""
    caller = _session_caller(root, env)
    seated = project_seat(caller.root)
    if seated is None and action != RESUME:
        raise Refusal(NO_COORDINATOR)
    if relayed or action == RESUME:
        holder = seated.record if seated is not None else None
        if not isinstance(holder, Coordinator) or coordinator_process(caller, holder, state_of) is not True:
            closed = closed_to_seat(caller.root, 'halt --relayed' if relayed else 'halt resume by a session')
            raise Refusal(closed + USER_ENDS if closed is not None else RELAY_REFUSED if relayed else RESUME_REFUSED)
    directory = build_directory(root, env, now, state_of, caller=caller)
    you = next((row for row in directory.running if row.is_you), None)
    short = caller.session_id[:8]
    name = f'{you.name} ({short})' if you is not None and you.name else short
    return caller.root, name, caller.session_id
