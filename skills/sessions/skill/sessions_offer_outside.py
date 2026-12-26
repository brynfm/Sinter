"""An offer for a chat of another tool (`offer --harness pi|codex`): what refuses it, its brief, the words the offer
prints, the start on the user's press, and the end of the offer by that chat's own join.

Pi's join takes a project role, so an offer asks what `pi session join` would ask of that role; a role new to the
project is kept in the offer (`adds`), so what the user reads before the press is what the join may add. A Codex chat
joins under a label, which gives it no role. The join's own tree is asked about only as far as git and one commit: its
size, the disk, a locked tree or another's in its place are left to the join, which says why.

The started chat's environment names its offer (OFFER_ENV). That is no secret, the uuid stands in the brief's path: it
stops another chat's mistake, it is no lock. Offers are rows any chat with a shell can write, so `by` holds only as
far as the database does.

Part of sessions.py, one module per area."""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import subprocess
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import outside_hook_core as core
import sessions_launch as launching
import sessions_msg_ring
import sessions_offer_start as starting
import sessions_opened_store as opened
import sessions_pi_models
import sessions_pi_seat as pi_seat
import sessions_pi_session as pi_session
import sessions_role_work as work
import sessions_store as store
from sessions_base import config_root, process_state, Refusal, _stamp, State
from sessions_coordination import _coordinator_from
from sessions_seat import outside_seat, seat_of
from sessions_seat_tell import tell_coordinator, why_untold
from sessions_external import NAMES_FULL, NAMES_MAX, PI_RUN_SHAPED, private_check, RUN_SHAPED
from sessions_files import _reading, _writing
from sessions_msg_members import _label_refusal
from sessions_msg_store import msg_root
from sessions_offer import (_account_line, ASK_AGAIN, brief_changed, brief_lines, _load, _replace, _script_line, _tell,
                            _valid_name, COORDINATOR, JOINED, Offer, OFFERED, OUTSIDE, python_word, START_HELD, STARTED, WITHDRAWN)
from sessions_outside import _prefix
from sessions_pi_caller import PI_NO_COORDINATOR
from sessions_pi_session_install import extension_dir

PI, CODEX = OUTSIDE
CODEX_RUN = '.codex/sinter/run.py'  # in the user's home: Sinter installs its Codex part nowhere else

CLAUDE_ONLY = 'offer: {option} is only for a Claude chat: leave it out.'
PI_ROLE = ('offer: a Pi chat joins one project role: give --role, 1 to 32 lowercase letters, digits and hyphens, never '
           'coordinator.')
CODEX_ROLE = 'offer: a Codex chat gets a role from the user: role join. Leave --role out.'
HEAD_SECONDS = 10
IN_WORKTREE = "offer: run this in the project's main folder, {main}."
PRIVATE_BRIEF = ('offer: the brief of a {label} chat holds a name this project keeps private: say it without, in --name, '
                 '--role, --owns, --why, --not, --read and --first.')
NO_PROGRAM = '{label} is not installed here, or not through npm: the user installs it, then try again.'
NO_PI_EXTENSION = ("Sinter's Pi extension is not installed here: the user runs sinter.py install, with --harness pi where Pi has its "
                   'own Sinter, then try again.')
NO_COMMIT = ('A Pi chat works in its own copy of the project: it needs git and one commit. The user makes the first '
             'commit, then try again.')
NO_CODEX_PART = 'Sinter is not installed for Codex: the user runs sinter.py install --harness codex, then try again.'
MAKE_COORDINATOR = ' The user asks a Claude chat to be the coordinator first.'
TWIN_OFFERED = '{handle} already offers {what}: withdraw it first (sessions.py offer --withdraw {handle}).'
TWIN_STARTED = ('{handle} has {what} and was started at {at}: offer something else, or try again {minutes} minutes after '
                'that if it never came up.')
WHEN_FREE = ' Offer another role, or this one again when it is free.'
NEW_BY_COORDINATOR = ('{name} is new in this project, and only the coordinator offers a new Pi role: ask it, or type '
                      '/sinter-join {role} in Pi yourself.')
NOT_SOUND = ('This offer starts nothing: it does not read as one this version of Sinter wrote. Update Sinter, or ask the '
             'coordinator to offer it again.')
NOT_NOW = ('{why}\nNothing started; {handle} ({name}) stays open. To offer, withdraw or rename anything: ask the '
           'coordinator.')
STARTED_BEFORE = 'Started at {at} too, and nobody joined: look for that terminal first.'
NOT_UP = '{handle} ({name}) did not start ({error}): it is offered again, so press start again once that is put right.'
BRIEF_CHANGED = '{handle} ({name}): its brief was changed after the offer: tell the user, then stop. Nothing joined.'
OFFER_WITHDRAWN = '{handle} ({name}) was withdrawn: tell the user, then stop. Nothing joined.'
PI_IN = 'A Pi chat is in as {joined} from {handle}. Nothing to do: close this line.'
CODEX_IN = 'A Codex chat named {joined} is in, so {handle} is closed. Nothing to do: close this line.'
CODEX_EDITED = ('A Codex chat named {joined} is in, so {handle} is closed, but its brief was edited after the offer: read '
                '{brief} and ask the user what that chat was told.')
LETS_IN = ("Start in VS Code, where the question says so, or that line lets the chat into this project's messages without a code: "
           'messages and a job list of its own, no role. If the chat shows a code all the same, they carry it to a Claude chat.')
JOINS = (" Your press lets it join this project's messages without a code, if Codex has Sinter's tool. If it shows a code all "
         'the same, carry that to a Claude chat.')
NEEDS_CODE = ' Sinter cannot let it in by this press here: if it shows a code, carry that to a Claude chat.'
OTHER_CODEX = ' An up-to-date Codex, installed with npm or as its own program, needs none.'
CHAT_MARKS = ('PI_SESSION_FILE', 'SINTER_PI_RUN', 'SINTER_PI_VERSION')  # not SINTER_PI_STATE: the user may set it
CHAT_MARK_STARTS = ('ANTIGRAVITY_', 'CLAUDE_CODE_')


def refuse_options(args: argparse.Namespace) -> None:
    """What the offer's own words rule out, before anything is read or written."""
    for option, given in (('--card', args.card), ('--model', args.model)):
        if given:
            raise Refusal(CLAUDE_ONLY.format(option=option))
    if args.harness == CODEX:
        if args.role:
            raise Refusal(CODEX_ROLE)
        return
    if not _pi_role(args.role):
        raise Refusal(PI_ROLE)
    if RUN_SHAPED.fullmatch(args.role):
        raise Refusal('offer: ' + PI_RUN_SHAPED.format(name=pi_name(args.role)))


def _pi_role(role: object) -> bool:
    return isinstance(role, str) and core.ROLE_PATTERN.fullmatch(role) is not None and role != COORDINATOR


def pi_name(role: str) -> str:
    return f'{PI}:{role}'


def is_sound(offer: Offer) -> bool:
    """Whether a stored outside offer has the fields `offer` writes. Any chat with a shell can write the settings row,
    and its words reach the user's question and a command line; the uuid stands in the chat's first message."""
    if not (isinstance(offer.uuid, str) and launching._UUID.fullmatch(offer.uuid)):
        return False
    if not (isinstance(offer.name, str) and _valid_name(offer.name)):
        return False
    if offer.harness == PI:
        return _pi_role(offer.role) and offer.adds in ('', pi_name(offer.role))
    return offer.harness == CODEX and offer.role == '' and offer.adds == ''


def added_name(conn: store.Connection, args: argparse.Namespace) -> str:
    """`Offer.adds`: the outside name a Pi chat's join would add, '' when the project knows it."""
    if args.harness != PI or pi_name(args.role) in pi_session.known_roles(conn, store.externals(conn)):
        return ''
    return pi_name(args.role)


def refuse_private(project: Path, folder: Path, label: str, args: argparse.Namespace, words: tuple[str, ...]) -> None:
    """Before the brief is written: another company's tool reads it. Only what a person wrote: the project folder and
    the script's path are the brief's own, and the chat works there and sees both anyway. The names lists are those a
    message to such a chat is checked by: the caller folder's, its project's and the main tree's; an unreadable one
    refuses."""
    is_private = private_check(*{project, folder, msg_root(project)})
    if any(is_private(text) for text in (*words, args.role or '', args.first or '', *(args.not_yours or ()),
                                         *(args.read or ()))):
        raise Refusal(PRIVATE_BRIEF.format(label=label))


def refuse_worktree(project: Path) -> None:
    """Before the brief is written: the chat joins in the main tree's store, so an offer kept in a linked worktree's
    would never close."""
    main = msg_root(project)
    if not pi_session._same(main, str(project)):
        raise Refusal(IN_WORKTREE.format(main=main))


def refuse_now(conn: store.Connection, project: Path, env: Mapping[str, str], offer: Offer, now: datetime) -> None:
    """What the machine and the board rule out at this moment: asked in the offer's write and again at the press."""
    program = sessions_pi_models.pi_command if offer.harness == PI else sessions_msg_ring.codex_program
    if program() is None:
        raise Refusal(NO_PROGRAM.format(label=offer.label))
    _refuse_twin(conn, offer, now)
    if offer.harness == PI:
        _refuse_pi(conn, project, env, offer)
    else:
        _refuse_codex(conn, project, offer, now)


def _refuse_twin(conn: store.Connection, offer: Offer, now: datetime) -> None:
    for other in _load(conn)[1]:
        state = other.state_at(now)
        if not other.harness or other.uuid == offer.uuid or state not in (OFFERED, STARTED):
            continue
        same_name = other.name.casefold() == offer.name.casefold()
        if not same_name and not (offer.harness == other.harness == PI and other.role == offer.role):
            continue
        what = f'the name {offer.name}' if same_name else pi_name(offer.role)
        raise Refusal(TWIN_OFFERED.format(handle=other.handle, what=what) if state == OFFERED else
                      TWIN_STARTED.format(handle=other.handle, what=what, at=other.started_at,
                                          minutes=opened.OPEN_START_MINUTES))


def _refuse_pi(conn: store.Connection, project: Path, env: Mapping[str, str], offer: Offer) -> None:
    role, name = offer.role, pi_name(offer.role)
    if seat_of(conn) is None:
        raise Refusal(PI_NO_COORDINATOR + MAKE_COORDINATOR)
    if not _has_extension(env):
        raise Refusal(NO_PI_EXTENSION)
    if work.carries_work(conn, role):
        raise Refusal(work.WORK_LATER.format(role=role, harness='Pi') + ' Offer another role.')
    _refuse_held_seat(conn, project, env, offer)
    listed = store.externals(conn)
    if name not in pi_session.known_roles(conn, listed):
        if not offer.adds:
            raise Refusal(pi_session.NOT_ADDED.format(name=name, handle=offer.handle))
        if offer.by != COORDINATOR:
            raise Refusal(NEW_BY_COORDINATOR.format(name=name, role=role))
    if name not in listed and len(listed) >= NAMES_MAX:  # the join lists a known role's name too, under the same cap
        raise Refusal(NAMES_FULL.format(most=NAMES_MAX))
    # make_tree branches from it; asked inside the database's write, so a git that hangs is given up soon
    if pi_session._git(project, 'rev-parse', '--verify', 'HEAD', timeout=HEAD_SECONDS).returncode != 0:
        raise Refusal(NO_COMMIT)


def _has_extension(env: Mapping[str, str]) -> bool:
    try:
        return (extension_dir(core.pi_agent_dir(env)) / 'index.ts').is_file()
    except ValueError:  # a relative PI_CODING_AGENT_DIR names no folder here
        return False


def _refuse_held_seat(conn: store.Connection, project: Path, env: Mapping[str, str], offer: Offer) -> None:
    """The join's own question, asked for a row no chat has yet, so an offer and its join never differ. The user's
    takeover command is left out: it names the chat to seat, and there is none."""
    row, name, harness = core.PI_PREFIX + offer.uuid, pi_name(offer.role), pi_session.harness()
    seen = pi_seat.read(conn, offer.role, row, env)
    try:
        pi_session._join_checks(row, name, [name], store.read_sessions(conn), harness, core.pi_state_dir(env), project,
                                seen)
    except Refusal as refusal:
        moves = pi_seat.owner_moves(_prefix(harness), offer.role, row)
        raise Refusal(str(refusal).removesuffix(moves).rstrip() + WHEN_FREE) from None


def _refuse_codex(conn: store.Connection, project: Path, offer: Offer, now: datetime) -> None:
    if not (Path.home() / CODEX_RUN).is_file():
        raise Refusal(NO_CODEX_PART)
    problem = _label_refusal(conn, project, offer.name, None, _stamp(now))
    if problem is not None:
        raise Refusal(f'A Codex chat joins under its name, and {problem}: offer it under another name.')


def outside_brief(project: Path, name: str, owns: str, why: str, args: argparse.Namespace, chat: str = '') -> str:
    """The chat's whole brief: its first message only names this file. `chat`: Offer.chat."""
    if args.harness == PI:
        before = [f"Before anything else, unless you did it already, run: {_script_line(f'pi session join --role {args.role}')}",
                  'Refused: tell the user what it says, then stop.']
        first, closing = 'wait for your first task.', ''  # Pi's join prints how chats work together
    else:
        join = f'{python_word()} "$HOME/{CODEX_RUN}" sessions/sessions.py msg join --label "{name}"'
        before = ["Before anything else, unless you did it already: call `sessions`, Sinter's tool, with the verb join_started. "
                  "It works when the user's press let this chat into the project's messages.",
                  'It says that the offer was withdrawn: tell the user, then stop.',
                  f'Refused for another reason, or no such tool or verb: run: {join}',
                  'It prints a line for the user: show it word for word, then go on. Refused too: tell the user what it says, '
                  'then stop.',
                  'Code expired: run the same line again, label unchanged.']  # the label is how the offer is found
        first = 'read your messages (msg inbox), then wait for your first task.'
        closing = 'How chats work together here: the sinter-roles skill.'
    return brief_lines(project, name, owns, why, args, before=before, first=first, closing=closing, chat=chat)


def offered_text(offer: Offer, project: Path, hides: Callable[[str], bool]) -> str:
    """The only words the user has before the press when no VS Code asks: what starts, and what it adds. `hides`: as
    _offered_text's."""
    adds = f' It adds {offer.adds} to this project.' if offer.adds else ''
    lets_in, code = ('--lets-in ', f'\n{LETS_IN}') if offer.harness == CODEX else ('', '')
    by_hand = (f'No VS Code: they run the line below in their own terminal, opened in {project}.{adds}\n'
               f'  {_script_line(f"launch {lets_in}--offer {offer.uuid}")}\n{_account_line(offer.config)}'.rstrip('\n') + code)
    return (f'{offer.handle} offers a {offer.label} chat {offer.name}; nothing starts until the user does it.\n'
            f"In VS Code, Sinter's side bar asks the user now: Start {offer.name}? One press starts it in a terminal in "
            f'{project}. Tell them so.\n'
            f'{ASK_AGAIN}\n'
            "No question there: they press start on the board's row for it (Needs you).\n"
            + (START_HELD + adds if hides(by_hand) else by_hand))


# -- the press ----------------------------------------------------------------------------------------------------------

def start_outside(project: Path, env: Mapping[str, str], offer: Offer, now: datetime,
                  popen: Callable[..., Any] = subprocess.Popen,
                  state_of: Callable[[int, int | None], State] = process_state, *, lets_in: bool = False, proved: bool = False
                  ) -> int:
    """The pressed offer's chat as this terminal's program, until it ends: its exit code. The caller proved the press
    (`outside_offer`). `lets_in`: that press lets a Codex chat join without a code, where Sinter can know the chat again; where
    not, it starts as ever. Every check and the take of the offer are one write, committed before the program starts and
    never the command's own transaction, which would hold every session's writes while the chat runs."""
    import sessions_join_started as joining  # call time, both: they import this module
    import sessions_seat_start as starts
    running, _ = starting.names_running(config_root(env), env, now, state_of)
    lets_in = lets_in and offer.harness == CODEX
    program, is_wrong_codex = joining.program(unmarked_environment(env)) if lets_in else (None, False)
    is_recorded = False
    if proved:  # VS Code proved the press; an offer that is over or was started says so first
        with _reading(project) as reader:
            assert reader is not None  # the offer was read from it
            starting.still_offered(reader, project, offer, now)
        starts.take_note(project, offer.uuid, now)
    try:
        with _writing(project) as conn:
            found = starting.still_offered(conn, project, offer, now)
            if not is_sound(found):
                raise Refusal(NOT_SOUND)
            _refuse_name_taken(conn, found, running, now)
            try:
                refuse_now(conn, project, env, found, now)
            except Refusal as refusal:
                raise Refusal(NOT_NOW.format(why=refusal, handle=found.handle, name=found.name)) from None
            argv = _start_argv(project, found)
            if program is not None and joining.record(
                    project, found.uuid, program, now, starts.moves.PRESS if proved else starts.TERMINAL):
                argv, is_recorded = [*program, starts.NO_DAEMON, first_message(project, found.uuid)], True
            started = dataclasses.replace(found, state=STARTED, started_at=_stamp(now))
            _replace(conn, project, started, now)
    except BaseException:
        if is_recorded:
            with contextlib.suppress(OSError):  # the refusal's own words come first
                starts.drop(offer.uuid)
        raise
    came_up: list[Any] = []

    def start(*args: Any, **options: Any) -> Any:
        came_up.append(popen(*args, **options))
        return came_up[0]
    try:
        if found.started_at:
            print(STARTED_BEFORE.format(at=found.started_at))
        needs_code = NEEDS_CODE + (OTHER_CODEX if is_wrong_codex else '')
        way_in = JOINS if is_recorded else needs_code if lets_in else ''
        print(_starting_text(found) + way_in, flush=True)  # before the program takes the screen
        return launching.run_here(argv, project, child_environment(env, found.uuid), start)
    except OSError as error:
        if came_up:
            raise
        print(NOT_UP.format(handle=found.handle, name=found.name, error=error))
        return 1
    finally:
        if not came_up:
            starting._undo(project, found, started, False, now)
            if is_recorded:
                with contextlib.suppress(OSError):  # last: a record that stays opens nothing once `launch` has ended
                    starts.drop(found.uuid)


def _refuse_name_taken(conn: store.Connection, offer: Offer, running: Mapping[str, str | None], now: datetime) -> None:
    """The offer's own rule asked again: no Claude chat, running or opening, took the name since."""
    if (any((held or '').casefold() == offer.name.casefold() for held in running.values())
            or opened._holder(conn, offer.name, opened._cutoff(now), lambda chat: chat in running) is not None):
        raise Refusal(starting.NAME_HELD.format(name=offer.name, handle=offer.handle))


def first_message(project: Path, uuid: str) -> str:
    """Only a path inside the project, made from the uuid."""
    return launching.first_prompt(opened.brief_copy(project, uuid).relative_to(project))


def _start_argv(project: Path, offer: Offer) -> list[str]:
    """The tool's own program, never npm's `.cmd`: cmd.exe would read the arguments again."""
    program = sessions_pi_models.pi_command() if offer.harness == PI else sessions_msg_ring.codex_program()
    if program is None:
        raise Refusal(NO_PROGRAM.format(label=offer.label))
    return [*program, *(('--name', offer.name) if offer.harness == PI else ()), first_message(project, offer.uuid)]


def _starting_text(offer: Offer) -> str:
    """The consent text of a press in the user's own terminal, which no question came before."""
    return starting.starting_line(offer) + (
        f' It adds {offer.adds} to this project.' if offer.adds else '')


def unmarked_environment(env: Mapping[str, str]) -> dict[str, str]:
    """`env` without any chat's marks, so the new chat is taken for nobody else."""
    return {key: value for key, value in launching.child_env(env).items()
            if key.upper() not in CHAT_MARKS and not key.upper().startswith(CHAT_MARK_STARTS)}


def child_environment(env: Mapping[str, str], uuid: str) -> dict[str, str]:
    """unmarked_environment with its own offer named."""
    return {**unmarked_environment(env), opened.OFFER_ENV: uuid}


# -- the join -----------------------------------------------------------------------------------------------------------

def pressed_for(conn: store.Connection, project: Path, env: Mapping[str, str], role: str,
                now: datetime) -> Offer | None:
    """The offer the user pressed to start this Pi chat for `role`, while no chat has joined it; None: a join like any
    other. What it is worth: the module's docstring. A brief changed since, or an offer withdrawn since, refuses the join:
    the chat was started to follow that brief."""
    uuid = env.get(opened.OFFER_ENV, '').strip().lower()
    offer = next((each for each in _load(conn)[1] if each.uuid == uuid), None) if uuid else None
    if offer is None or not is_sound(offer) or (offer.harness, offer.role) != (PI, role):
        return None
    _refuse_withdrawn(offer)
    if not _is_begun(offer, now):
        return None
    if brief_changed(project, offer):
        raise Refusal(BRIEF_CHANGED.format(handle=offer.handle, name=offer.name))
    return offer


def _refuse_withdrawn(offer: Offer) -> None:
    """Started, then taken back, or its coordinator shut out."""
    if offer.started_at and offer.state == WITHDRAWN:
        raise Refusal(OFFER_WITHDRAWN.format(handle=offer.handle, name=offer.name))


def _is_begun(offer: Offer, now: datetime) -> bool:
    """Pressed and not ended: past OPEN_START_MINUTES too, when it can be pressed again but its chat may still come."""
    return bool(offer.started_at) and offer.state_at(now) in (OFFERED, STARTED)


def started_codex(conn: store.Connection, name: str, now: datetime) -> Offer | None:
    """The pressed offer a Codex chat of this label answers. Any Codex chat can take the label: it grants nothing."""
    return next((offer for offer in _begun_codex(conn, now) if offer.name.casefold() == name.casefold()), None)


def begun_codex(conn: store.Connection, uuid: str, now: datetime) -> Offer | None:
    """The same by the offer's own id, which the record of the press names: so that chat alone reads that it was withdrawn.
    A label proves no press, and a withdrawn offer never keeps its label from another chat."""
    offer = next((each for each in _codex_offers(conn) if each.uuid == uuid), None)
    if offer is None:
        return None
    _refuse_withdrawn(offer)
    return offer if _is_begun(offer, now) else None


def _begun_codex(conn: store.Connection, now: datetime) -> list[Offer]:
    return [offer for offer in _codex_offers(conn) if _is_begun(offer, now)]


def _codex_offers(conn: store.Connection) -> list[Offer]:
    return [offer for offer in _load(conn)[1] if offer.harness == CODEX and is_sound(offer)]


def close_offer(conn: store.Connection, project: Path, offer: Offer, joined_by: str, joined_name: str,
                now: datetime) -> str | None:
    """In the join's own write: the offer is joined, and the coordinator's backlog, or its messages where it runs outside
    Claude, says who came. Answers why a coordinator outside Claude could not be told, for the caller to print."""
    words = PI_IN if offer.harness == PI else CODEX_EDITED if brief_changed(project, offer) else CODEX_IN
    _replace(conn, project, dataclasses.replace(offer, state=JOINED, ended_at=_stamp(now), joined_by=joined_by,
                                                joined_name=joined_name), now)
    brief = opened.brief_copy(project, offer.uuid).relative_to(project).as_posix()
    said = words.format(joined=joined_name, handle=offer.handle, brief=brief)
    if (seated := outside_seat(project, conn)) is not None:
        sent = tell_coordinator(conn, project, seated, joined_by, offer.harness, said,
                                words.format(joined=joined_by, handle=offer.handle, brief=brief), _stamp(now))
        return why_untold(conn, project, seated, joined_by) if sent is None else None
    coordinator = _coordinator_from(store.read_coordinator(conn))
    if coordinator is not None:
        _tell(conn, coordinator.holder, store.key_of(conn, joined_by), joined_by, offer.name, said, now)
    return None
