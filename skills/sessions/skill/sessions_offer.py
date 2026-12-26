"""`offer`: a new session the user starts with one button. The coordinator (or the user's own terminal) writes the
offer: a brief file and one entry in the project's settings row `offers`; nothing starts. With `--card` it prints the
title and prompt for the chat's own button tool; else Sinter's VS Code extension asks the user (sessions_offer_start),
and it prints what the user can run or paste instead. In the new chat `register --offer UUID` closes the offer and gives the row its role and its place under the coordinator of that moment;
then the chat takes its name: registering first, a refused second chat never holds it.
`--harness` offers a Pi or Codex chat instead (sessions_offer_outside): its own join closes the offer, never `register`.
A coordinator that is a Codex chat offers the same way, proven by sessions_coordinator_gate; `Offer.chat` names it.

The entries live in one settings row, never a table: a new table is a schema step, which waits for the minimum
reader. Each change runs in the command's write transaction, so of two joins one wins. The
prompt names the uuid, never oN: numbers count per project, so o3 is another role elsewhere.

Part of sessions.py, one module per area."""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import sys
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import harness_table
import sessions_coordinator_out as out
import sessions_msg_store as msg_store
import sessions_opened_store as opened
import sessions_store as store
from sessions_agreement import _agreement_owner
from sessions_base import (_one_line, _parse_moment, _parse_stamp, board_page, command_word, CORE_ROLES, NOT_SET_UP, NOTE_MAX, process_state, Refusal, ROLE_UNREADABLE,
                           _stamp, State)
from sessions_coordination import _holds_role, coordinator_process, project_coordinator
from sessions_coordinator_gate import (CoordinatorCaller, NEW_ROLE_FORM, NOT_THE_SEAT, OFFER_FORM, only_from_its_process,
                                       outside_caller, StateOf)
from sessions_relayed import is_user_press, TAKEN_NAME
from sessions_seat import CLAUDE, outside_seat, PACES_ONLY, seat_name
from sessions_seat_tell import tell_coordinator, why_untold
from sessions_directory import (_derived_address_in, _folder, _identity, _mine, _session_caller, _terminal_caller,
                                build_directory, Caller, find_caller)
from sessions_files import _reading, _writing, load_session_files, write_atomic
from sessions_launch import DEFAULT_MODEL, model_allowed, MODEL_RULE, offered_config

SETTING = 'offers'
OFFER_DAYS = 3  # an offer nobody pressed lapses, day open or not
KEPT_DAYS = 30  # an ended offer stays known this long: a card left in a chat can still be pressed
PROMPT_MAX = 1500  # the button tool's limit on its prompt
TITLE_MAX = 60
NAME_MAX = 40
COORDINATOR, TERMINAL = 'coordinator', 'terminal'  # who wrote the offer: the question names the second
OUTSIDE = ('pi', 'codex')  # `--harness`; no value: a Claude chat
CLAUDE_ROLES = tuple(role for role in CORE_ROLES if role != COORDINATOR)
CHANGED = 'changed'  # at a join only: its brief is not the offered one, so the offer ends as withdrawn
OFFERED, STARTED, JOINED, WITHDRAWN, LAPSED = 'offered', 'started', 'joined', 'withdrawn', 'lapsed'
NUDGE_FILE = 'offers.stamp'  # in the board folder: a change tells the extension to read `offer --json`; holds no offer
ASKED_FILE = 'offers.asked.json'  # there too, written by the extension: {uuid: when a window last showed its question}.
# Any chat can write it: only words for a person, never read to refuse or allow anything.
ASKED_MINUTES = 1  # an open window asks within seconds
NOT_ASKED = ('no VS Code window has said it asked: closed, or on an older Sinter extension. The user reloads that window '
             "(Reload Window), or presses Start on the board's row.")
ASK_AGAIN = 'In a minute, run sessions.py offer: it says whether VS Code asked.'
SCRIPT = Path(__file__).resolve().with_name('sessions.py')

COORDINATOR_ONLY = ("offer is the coordinator's: ask it for the session you need, or the user runs this in their own "
                    'terminal.')
OR_TERMINAL = ' The user may also run this in their own terminal.'
NEW_ROLE = 'offer of a Pi role that is new to this project'
START_HELD = ("Without VS Code: the line for a terminal holds a name this project keeps private, so it is not shown here. The "
              "user presses Start in VS Code, or on the board's row.")
BAD_NAME = 'offer: the name {name!r} takes letters, digits, spaces, - and _ only, starts with a letter or digit, and has at most {most} characters.'
UNKNOWN = ('No offer {uuid} in {project}. If your prompt names another project folder, this chat is in the wrong one: '
           'tell the user to open a new chat in that folder and paste the prompt there. Else the offer is long gone: '
           'ask the user what this chat is for, then register with --note.')
HELD = ('A running session is called {name} already, so {handle} stays open and nothing is registered: tell the user in one '
        'line, then stop.')
AGAIN = '{handle} is yours already, nothing changed. To change your note: register --note.'
TAKEN = '{handle} ({name}) is already taken by {by}: tell the user in one line, then stop. Nothing registered.'
NOT_CLAUDE = ('{handle} ({name}) is for a {label} chat, and this is a Claude chat: nothing registered. Tell the user in one '
              'line, then stop.')
IS_COORDINATOR = "{handle} is for a new chat, and this one is the coordinator: nothing changed."
RENAME = ('Now name this chat "{name}": call the renameSession tool with that title and isAskedFor false; no such tool: ask '
          'the user to type /rename {name}.')


@dataclasses.dataclass(frozen=True)
class _Offerer:
    """Who offers, proven. `pacer`: a coordinator outside Claude, by its own proof."""
    caller: Caller
    by: str
    state_of: StateOf
    pacer: CoordinatorCaller | None = None

    @property
    def chat(self) -> str:
        return (self.pacer.chat or '') if self.pacer is not None else ''


@dataclasses.dataclass(frozen=True)
class Offer:
    id: int
    uuid: str
    name: str
    role: str
    owns: str
    why: str
    at: str
    state: str = OFFERED
    ended_at: str = ''
    joined_by: str = ''
    joined_name: str = ''
    card: bool = False  # the chat's own button carries it: never asked by the extension, never startable by `launch`
    model: str = ''
    config: str = ''  # the offerer's CLAUDE_CONFIG_DIR when not the default: the session runs on that account
    started_at: str = ''
    brief: str = ''  # sha256 of the brief as written: the file is any chat's to change until the press. '': not kept
    by: str = ''
    chat: str = ''  # the coordinator's own chat where it runs outside Claude, not its id as a role member: a revoke is the chat's
    harness: str = ''  # '': a Claude chat; else one of OUTSIDE, or a newer version's
    adds: str = ''  # `pi:<role>` when the project did not know it as the offer was made: the user agrees to this one
    rest: dict[str, Any] = dataclasses.field(default_factory=dict)  # fields a newer version wrote: kept as they are

    @property
    def handle(self) -> str:
        return f'o{self.id}'

    def press_adds(self, name: str) -> bool:
        """Whether the user's press stands in for the typed confirm of this new outside name: the user read it before the
        press, and the coordinator offered it, outside Claude only where its own process was seen (_refuse_unseen)."""
        return self.by == COORDINATOR and self.adds == name

    @property
    def label(self) -> str:
        """The offered chat's tool, as a person reads it."""
        found = harness_table.load().harnesses.get(self.harness or CLAUDE)
        return found.label if found is not None else 'unknown tool'

    def state_at(self, now: datetime) -> str:
        """Started and never registered within OPEN_START_MINUTES: offered again."""
        if self.state == STARTED and not _older(self.started_at, now, minutes=opened.OPEN_START_MINUTES):
            return STARTED
        if self.state not in (OFFERED, STARTED):
            return self.state
        return LAPSED if _older(self.started_at or self.at, now, days=OFFER_DAYS) else OFFERED


def _older(stamp: str, now: datetime, days: int = 0, minutes: int = 0) -> bool:
    moment = _parse_stamp(stamp)
    return moment is None or now - moment > timedelta(days=days, minutes=minutes)


def _from_row(row: object) -> Offer | None:
    """None: no offer any version wrote (a field missing, a text that is none), so one bad row stops no other's use."""
    if not isinstance(row, Mapping):
        return None
    known = {field.name for field in dataclasses.fields(Offer)} - {'rest'}
    try:
        offer = Offer(**{key: value for key, value in row.items() if key in known},
                      rest={key: value for key, value in row.items() if key not in known})
    except TypeError:
        return None
    return offer if all(isinstance(getattr(offer, field.name), str) for field in dataclasses.fields(Offer)
                        if field.type == 'str') else None


def _row(offer: Offer) -> dict[str, Any]:
    known = dataclasses.asdict(offer)
    return {**known.pop('rest'), **known}


def _load(conn: store.Connection | None) -> tuple[int, list[Offer]]:
    """The last number given and the offers kept, oldest first; a row that is no offer is left out. Every reader comes
    through here, so an offer of a chat that was shut out reads as withdrawn to all of them, after the press too."""
    data = store.get_setting(conn, SETTING) if conn is not None else None
    if conn is None or not isinstance(data, dict):
        return 0, []
    return int(data.get('last', 0)), [
        dataclasses.replace(offer, state=WITHDRAWN) if _is_shut_out(conn, offer) else offer
        for row in data.get('rows', []) if (offer := _from_row(row)) is not None]


def _is_shut_out(conn: store.Connection, offer: Offer) -> bool:
    """Whether the chat outside Claude that made this offer was thrown out since, or was never let in. One that left, or lost
    the seat, keeps its offers, as a Claude coordinator does; a joined one keeps its state: its chat is in."""
    return bool(offer.chat) and offer.state in (OFFERED, STARTED) and msg_store.is_shut_out(conn, offer.chat, offer.at)


def _save(conn: store.Connection, last: int, offers: list[Offer], now: datetime) -> list[str]:
    """Writes them, those KEPT_DAYS past their end left out; returns the uuids whose briefs can go: never a joined
    one's, whose session may still read it. A stored row `_load` leaves out is written back as it is."""
    data = store.get_setting(conn, SETTING)
    unread = [row for row in data.get('rows', []) if _from_row(row) is None] if isinstance(data, dict) else []
    gone = [offer for offer in offers if _older(offer.ended_at or offer.at, now, days=KEPT_DAYS)]
    store.set_setting(conn, SETTING, {'last': last, 'rows': [
        *unread, *(_row(offer) for offer in offers if offer not in gone)]})
    return [offer.uuid for offer in gone if offer.state != JOINED]


def _replace(conn: store.Connection, project: Path, changed: Offer, now: datetime) -> None:
    last, offers = _load(conn)
    opened.drop_briefs(project, _save(conn, last, [changed if offer.uuid == changed.uuid else offer
                                                   for offer in offers], now))


def run_offer(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace,
              state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`offer`: lists open offers; `--name ... --owns ... --why ...` writes one; `--withdraw oN` ends one."""
    if args.pressed is not None:
        from sessions_seat_press import run_start_pressed  # call time: it loads the seat's parts
        return run_start_pressed(root, args, env, now)
    if args.withdraw:
        return _withdraw(_offerer(root, env, state_of).caller.root, now, args.withdraw)
    if args.name is None:
        if any((args.owns, args.why, args.role, args.not_yours, args.read, args.first, args.card, args.model,
                args.harness)):
            raise Refusal('offer: --name is missing.')
        if args.json:
            from sessions_offer_start import print_startable
            return print_startable(root, env, now)
        return _list(root, env, now)
    if not args.owns or not args.why:
        raise Refusal('offer --name takes --owns (what the session carries) and --why (why it is due now).')
    return _make(root, env, now, args, state_of)


def _offerer(root: Path, env: Mapping[str, str], state_of: Callable[[int, int | None], State]
             ) -> _Offerer:
    """The caller, proven: the Codex chat with the seat, the coordinator's own process, else the user's terminal. The first
    holds the project's write from here on, so its seat cannot move before the offer is saved. The user's stop refuses
    nothing here: no offer starts without their press."""
    pacer = outside_caller(root, env, OFFER_FORM, writes=True)
    if pacer is not None:
        return _Offerer(pacer.caller, COORDINATOR, pacer.state_of, pacer)
    if 'CLAUDE_CODE_SESSION_ID' not in env:
        _terminal_caller(root, env)
        return _Offerer(find_caller(root, env, need_records=False), TERMINAL, state_of)
    caller = _session_caller(root, env, unreadable=ROLE_UNREADABLE)
    coordinator = project_coordinator(caller.root)
    if coordinator is None or coordinator_process(caller, coordinator, state_of) is not True:
        seated = outside_seat(caller.root) if coordinator is None else None
        raise Refusal(COORDINATOR_ONLY if seated is None else
                      NOT_THE_SEAT.format(verb=OFFER_FORM, name=seat_name(caller.root, seated.seat)) + OR_TERMINAL)
    return _Offerer(caller, COORDINATOR, state_of)


def _list(root: Path, env: Mapping[str, str], now: datetime) -> int:
    pacer = outside_caller(root, env, OFFER_FORM, writes=False)  # another Codex chat reads no offer
    caller = pacer.caller if pacer is not None else find_caller(root, env, need_records=False)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    with _reading(caller.root) as conn:
        offers = [offer for offer in _load(conn)[1] if offer.state_at(now) == OFFERED]
    from sessions_offer_start import startable  # lazy: that module imports this one
    asked, askable = _asked(caller.root, now), {offer.uuid for offer in startable(root, caller.root, now)}
    print('\n'.join(f'{offer.handle}  {offer.name}  since {offer.at}  {out.others_words(offer.why)}'
                    + (f' ({offer.label})' if offer.harness else '') + (
                        _asked_line(offer, asked.get(offer.uuid), now) if offer.uuid in askable else '')
                    for offer in offers)
          or 'No open offers.')
    return 0


def _asked(project: Path, now: datetime) -> dict[str, datetime]:
    """ASKED_FILE's readable entries; none when missing or damaged. A time no kept offer can have is left out: the local
    clock raises on year 1."""
    try:
        data = json.loads((board_page(project).parent / ASKED_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError, RecursionError):
        return {}
    return {uuid: moment for uuid, stamp in data.items() if (moment := _parse_moment(stamp)) is not None
            and abs(now - moment) <= timedelta(days=KEPT_DAYS)} if isinstance(data, dict) else {}


def _asked_line(offer: Offer, asked: datetime | None, now: datetime) -> str:
    """For an offer a window asks about: `startable`, so never a card's."""
    if asked is not None:
        return f'\n    VS Code asked {asked.astimezone():%H:%M}'
    return f'\n    {NOT_ASKED}' if _older(offer.at, now, minutes=ASKED_MINUTES) else ''


def _withdraw(project: Path, now: datetime, handle: str) -> int:
    with _writing(project) as conn:
        found = next((offer for offer in _load(conn)[1] if offer.handle == handle.strip().lower()), None)
        if found is None:
            raise Refusal(f'No offer {handle} here (sessions.py offer lists the open ones).')
        if found.state_at(now) != OFFERED:
            raise Refusal(f'{found.handle} ({found.name}) is {found.state_at(now)} already.')
        _replace(conn, project, dataclasses.replace(found, state=WITHDRAWN, ended_at=_stamp(now)), now)
        begun = opened.opened_row(conn, found.uuid) is not None
    out.outcome(out.DONE, found.handle)
    print(f'{found.handle} ({found.name}) withdrawn. ' + (
        'It was started before: a chat of it that still runs is not stopped.' if found.harness and found.started_at else
        'A button still showing in a chat then starts a chat with no role.' if found.card else
        'It was started before: a chat of it that still runs gets no role.' if begun else
        'Its Start button, if still showing, starts nothing.'))
    return 0


def _valid_name(name: str) -> bool:
    """Any alphabet's letters with their marks, digits, space, - and _: safe in a title and on every command line."""
    return (0 < len(name) <= NAME_MAX and unicodedata.category(name[0])[0] in 'LN'
            and all(each in ' -_' or unicodedata.category(each)[0] in 'LMN' for each in name))


def _plain(text: str) -> str:
    """Without invisible controls: one that turns the reading direction would show the user's question reversed. The
    two joiners stay: words need them."""
    return ''.join(each for each in text if each.isspace() or each in '\u200c\u200d'
                   or unicodedata.category(each) not in ('Cc', 'Cf'))


def _cleaned(args: argparse.Namespace) -> argparse.Namespace:
    """What a chat outside Claude wrote for the brief, cleaned as a message is; --not and --read one line each."""
    lines = {key: [_one_line(store.sanitize(each)) for each in getattr(args, key) or ()] for key in ('not_yours', 'read')}
    return argparse.Namespace(**{**vars(args), **lines, 'first': store.sanitize(args.first or '').strip()})


def _make(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace,
          state_of: Callable[[int, int | None], State]) -> int:
    if args.harness:
        import sessions_offer_outside as outside  # lazy: that module imports this one
        outside.refuse_options(args)
    elif args.role and args.role not in CLAUDE_ROLES:
        raise Refusal(f'offer: argument --role: invalid choice: {args.role!r} (choose from {", ".join(CLAUDE_ROLES)})')
    name, owns, why = (' '.join(text.split()) for text in (unicodedata.normalize('NFC', args.name), _plain(args.owns),
                                                           _plain(args.why)))
    if not _valid_name(name):
        raise Refusal(BAD_NAME.format(name=name, most=NAME_MAX))
    if len(owns) > NOTE_MAX:
        raise Refusal(f'offer: --owns {"takes" if args.harness else "becomes the note,"} at most {NOTE_MAX} characters; '
                      f'this one is {len(owns)}. Details go in --first.')
    if args.card and args.model:
        raise Refusal('offer: a chat started by the button tool takes the model the user has set: leave --model out.')
    model = '' if args.card or args.harness else args.model or DEFAULT_MODEL
    if model and not model_allowed(model):
        raise Refusal(f'offer: --model takes {MODEL_RULE}.')
    offerer = _offerer(root, env, state_of)
    caller, project, state_of = offerer.caller, offerer.caller.root, offerer.state_of
    config = '' if args.card else offered_config(root, env, is_outside=offerer.pacer is not None)
    args = _cleaned(args) if offerer.chat else args  # before the check for private names: a hidden sign could split one
    address = _derived_address_in(owns, {_folder(record.cwd) for record in caller.records} | {caller.folder.name})
    if address and not args.harness:  # register would refuse it, after the user pressed
        raise Refusal(f'offer: --owns becomes the note, which names sessions by name, never by address: {address}.')
    directory = build_directory(root, env, now, state_of, caller=caller)
    running = {row.session_id: directory.display.get(row.session_id) or row.name for row in directory.running}
    _refuse_held(name, running, {entry.name: entry.session_id for entry in (*directory.dormant, *directory.old)
                                 if entry.name})
    uuid = str(uuid4())
    copy = opened.brief_copy(project, uuid)
    prompt = '' if args.harness else prompt_text(project, name, uuid, copy, _agreement_owner(project),
                                                 tells_coordinator=not offerer.chat)
    if len(prompt) > PROMPT_MAX:
        raise Refusal(f'offer: the prompt would be {len(prompt)} characters, over the button\'s {PROMPT_MAX}: the '
                      'project folder or the name is too long.')
    if args.harness:
        brief = outside.outside_brief(project, name, owns, why, args, offerer.chat)
        outside.refuse_private(project, caller.folder, harness_table.get(args.harness).label, args, (name, owns, why))
        outside.refuse_worktree(project)
    else:
        brief = brief_text(project, name, owns, why, args, '' if args.card else uuid, offerer.chat)
    write_atomic(copy, brief)
    try:
        with _writing(project) as conn:
            last, offers = _load(conn)
            _refuse_offered(conn, name, offers, running, now)
            offer = Offer(last + 1, uuid, name, args.role or '', owns, why, _stamp(now), card=args.card, model=model,
                          config=config, brief=_digest(brief.encode('utf-8')), by=offerer.by, chat=offerer.chat,
                          harness=args.harness or '', adds=outside.added_name(conn, args) if args.harness else '')
            _refuse_unseen(offerer, offer)
            if args.harness:
                outside.refuse_now(conn, project, env, offer, now)
            gone = _save(conn, offer.id, [*offers, offer], now)
            if not args.card:
                store.after_commit(conn, lambda: nudge(project, f'{offer.at} {offer.handle}'))
    except BaseException:
        copy.unlink(missing_ok=True)
        raise
    opened.drop_briefs(project, gone)
    hides = out.name_check().holds if offerer.pacer is not None else _hides_nothing
    out.outcome(out.DONE, offer.handle)
    print(outside.offered_text(offer, project, hides) if args.harness else _offered_text(offer, prompt, project, hides))
    return 0


def _refuse_unseen(offerer: _Offerer, offer: Offer) -> None:
    """An offer that adds an outside name: asked of the name the write found new. The user's press then stands in for the
    confirm they would type, so a chat's id in the environment is not enough."""
    if offer.adds and offerer.pacer is not None and not offerer.pacer.may(NEW_ROLE_FORM):
        raise Refusal(only_from_its_process(NEW_ROLE))


def _hides_nothing(text: str) -> bool:
    return False


def _digest(brief: bytes) -> str:
    return hashlib.sha256(brief).hexdigest()


def brief_changed(project: Path, offer: Offer) -> bool:
    if not offer.brief:
        return False
    try:
        return _digest(opened.brief_copy(project, offer.uuid).read_bytes()) != offer.brief
    except OSError:
        return True


def nudge(project: Path, text: str) -> None:
    """Only where a board folder is: no extension watches elsewhere. `text` is never read, only that it changed."""
    folder = board_page(project).parent
    if folder.is_dir():
        write_atomic(folder / NUDGE_FILE, text)


def _refuse_held(name: str, running: Mapping[str, str | None], closed: Mapping[str, str]) -> None:
    if is_user_press(name):
        raise Refusal('offer: ' + TAKEN_NAME.format(name=name) + '.')
    wanted = name.casefold()
    if any((held or '').strip().casefold() == wanted for held in running.values()):
        raise Refusal(f'offer: a running session is called {name}: pick another name.')
    twin = next((session_id for held, session_id in closed.items() if held.strip().casefold() == wanted), None)
    if twin is not None:
        raise Refusal(f'offer: {name} is a closed session: reopen it from the board, or free the name first:\n'
                      f'  sessions.py forget {command_word(name, twin)}')


def _refuse_offered(conn: store.Connection, name: str, offers: list[Offer], running: Mapping[str, str | None],
                    now: datetime) -> None:
    """Names other offers and sessions still opening hold: read in the write, so two offers never share one."""
    twin = next((offer for offer in offers
                 if offer.state_at(now) == OFFERED and offer.name.casefold() == name.casefold()), None)
    if twin is not None:
        raise Refusal(f'offer: {twin.handle} already offers {twin.name}: withdraw it first '
                      f'(sessions.py offer --withdraw {twin.handle}).')
    if opened._holder(conn, name, opened._cutoff(now), lambda conversation: conversation in running) is not None:
        raise Refusal(f'offer: an opened session holds the name {name}: pick another.')


def brief_text(project: Path, name: str, owns: str, why: str, args: argparse.Namespace, join: str = '',
               chat: str = '') -> str:
    """The new session's whole brief: no length limit, since the prompt only names the file. `join`: the offer's uuid
    when `launch` may start it: its first message only names this file, and it has its name already. `chat`: Offer.chat; its
    coordinator reads of the join from run_join, wherever the seat is by then."""
    before = [f'Before anything else, unless you did it already: {_register_step(join)}',
              'Refused: tell the user what it says, then stop.',
              *([] if chat else ['Then, when the project has a coordinator, send it one line with the /sessions skill: your '
                                 'name, and that you are here.'])] if join else []
    return brief_lines(project, name, owns, why, args, before=before, chat=chat,
                       role=f'Your core role: {args.role} (register --offer sets it).' if args.role else '',
                       first='write your status line, then wait: the coordinator or '
                             f'{_agreement_owner(project)} gives you your first task.',
                       closing='How sessions work together here: .claude/rules/sessions.md and the /sessions skill.')


def brief_lines(project: Path, name: str, owns: str, why: str, args: argparse.Namespace, *, before: Sequence[str],
                first: str, closing: str, role: str = '', chat: str = '') -> str:
    """A brief of any tool's chat: `before` its own first steps, `first` its first step when the offer gives none. The brief
    is that chat's first prompt, so with a `chat` (Offer.chat; `args` as _cleaned gives them) it opens with what that chat's
    word is worth, and nothing that chat wrote can pass for a line of the brief or of the user."""
    head, first_step = list[str](), [f'First step: {args.first or first}']
    if chat:
        from sessions_external import BODY_PREFIX  # call time, both: they load most of the skill
        from sessions_msg_task import LIMITS
        head = [PACES_ONLY.format(name=chat), LIMITS, '']
        if args.first:
            first_step = ['First step, in the words of the chat that offered you:',
                          *(BODY_PREFIX + line for line in args.first.split('\n'))]
    lines = [*head, f'You are the {name} session for {project.name}, in {project}.', *(['', *before] if before else []), '',
             f'You own: {owns}', f'Why now: {why}', *([role] if role else []),
             *(f'Not yours: {each}' for each in args.not_yours or ())]
    if args.read:
        lines += ['', 'Read first:', *(f'- {each}' for each in args.read)]
    lines += ['', *first_step, *(['', closing] if closing else []), '']
    return '\n'.join(lines)


def prompt_text(project: Path, name: str, uuid: str, brief: Path, owner: str, *, tells_coordinator: bool = True) -> str:
    """The new chat's first message. Register first: a withdrawn or taken offer stops it before it takes the name or
    does any work. `tells_coordinator`: not for an offer of a chat outside Claude, as in brief_text."""
    return (f'You are the {name} session for the project in {project}. {owner} started this chat for that, so do these '
            'steps now, without asking:\n'
            f'1. {_register_step(uuid)}\n'
            '   Refused: tell the user what it says, then stop.\n'
            f'2. Name this chat "{name}": call the renameSession tool (mcp__claude-vscode__renameSession; ToolSearch '
            f'loads it) with that title and isAskedFor false. No such tool: ask the user to type /rename {name}, and '
            'go on.\n'
            f'3. Read {brief.as_posix()} and follow it.' + (
                '\n4. When the project has a coordinator, send it one line with the /sessions skill: your name, and that you '
                'are here.' if tells_coordinator else ''))


def python_word() -> str:
    return 'python' if sys.platform == 'win32' else 'python3'


def _script_line(words: str) -> str:
    return f'{python_word()} "{SCRIPT.as_posix()}" {words}'


def _register_step(uuid: str) -> str:
    words = f'register --offer {uuid}'
    return f'Register: the sessions tool with the words {words}, or in a shell: {_script_line(words)}'


def _account_line(config: str) -> str:
    from sessions_offer_start import account_step  # lazy: that module imports this one
    step = account_step(config)
    return f'  ({step}: this session belongs to that account.)\n' if step else ''


def _offered_text(offer: Offer, prompt: str, project: Path, hides: Callable[[str], bool] = _hides_nothing) -> str:
    """`hides`: whether the reader may not see a text; half a line to run, or half a prompt, is worse than none."""
    title = f'{offer.name}: {offer.why}'
    title = title if len(title) <= TITLE_MAX else title[:TITLE_MAX - 1].rstrip() + '…'
    head = f'{offer.handle} offers {offer.name}; nothing starts until the user does it.'
    if offer.card:
        return (f'{head}\nCall your button tool (suggestSession) now, both texts as they stand.\ntitle: {title}\nprompt:\n'
                f'{prompt}')
    by_hand = (f'No VS Code: they run this in their own terminal, opened in {project}:\n'
               f'  {_script_line(f"launch --offer {offer.uuid}")}\n{_account_line(offer.config)}'
               f'No terminal: they paste this as the first message of a new Claude Code chat in {project}:\n{prompt}')
    return (f"{head}\nIn VS Code, Sinter's side bar asks the user now: Start {offer.name}? One press starts it. Tell them so.\n"
            f'{ASK_AGAIN}\n'
            "No question there: they press start on the board's row for it (Needs you).\n"
            + (START_HELD if hides(by_hand) else by_hand))


def run_join(root: Path, env: Mapping[str, str], now: datetime, uuid: str,
             state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`register --offer UUID`: the registration, with the offer's note, role and place; the offer closes with it, in
    one transaction. An ended offer registers the chat with no role: the user did press."""
    caller = _session_caller(root, env, need_records=False)
    project, coordinator = caller.root, project_coordinator(caller.root)
    with _reading(project) as conn:
        offer = next((each for each in _load(conn)[1] if each.uuid == uuid.strip().lower()), None)
    if offer is None:
        raise Refusal(UNKNOWN.format(uuid=uuid, project=project))
    if offer.harness:
        raise Refusal(NOT_CLAUDE.format(handle=offer.handle, name=offer.name, label=offer.label))
    mine, _ = _mine(caller, load_session_files(project))
    if _holds_role(caller.session_id, mine, coordinator):
        raise Refusal(IS_COORDINATOR.format(handle=offer.handle))
    if offer.joined_by in {caller.session_id, *((mine.session_id, *mine.former_ids) if mine is not None else ())}:
        print(AGAIN.format(handle=offer.handle))
        return 0
    state = offer.state_at(now)
    if state == JOINED:
        raise Refusal(TAKEN.format(handle=offer.handle, name=offer.name, by=offer.joined_name))
    if state not in (WITHDRAWN, LAPSED) and brief_changed(project, offer):
        state = CHANGED
    valid = state not in (WITHDRAWN, LAPSED, CHANGED)
    directory = build_directory(root, env, now, state_of, caller=caller)
    if valid and any((directory.display.get(row.session_id) or row.name or '').casefold() == offer.name.casefold()
                     for row in directory.running if row.session_id != caller.session_id):
        raise Refusal(HELD.format(handle=offer.handle, name=offer.name))
    from sessions_setup import run_register  # lazy: heavy, and only a join needs it
    code = run_register(root, env, now, offer.owns if valid else f'Started from the {state} offer {offer.name}: no role yet.',
                        state_of=state_of, role=(offer.role or None) if valid else None)
    if code != 0:
        return code
    title = _identity(root, env, caller, now)['name']
    untold = None
    with _writing(project) as conn:
        key = store.key_of(conn, caller.session_id)
        launched = store.key_of(conn, offer.uuid)
        if launched is not None and launched != key:  # started, never came up, and the user pasted the prompt instead
            opened.delete_opening(conn, launched)
        seated = outside_seat(project, conn)  # it has no row to be a parent
        if valid and key is not None and coordinator is not None and seated is None:
            opened.set_parent(conn, key, store.key_of(conn, coordinator.holder))
        _replace(conn, project, dataclasses.replace(
            offer, state=JOINED if valid else WITHDRAWN if state == CHANGED else state, ended_at=_stamp(now), joined_by=caller.session_id,
            joined_name=offer.name), now)
        words = ('{name} registered from {handle}. Nothing to do: close this line.' if valid else
                 'A chat started from {handle} ({name}), {state} by then: registered with no role; it asks the user what '
                 'to do.')
        said = words.format(name=offer.name, handle=offer.handle, state=state)
        if seated is not None:
            sender = str(key) if key is not None else None
            if tell_coordinator(conn, project, seated, sender, CLAUDE, said, words.format(
                    name=f'chat {key}', handle=offer.handle, state=state), _stamp(now)) is None:
                untold = why_untold(conn, project, seated, sender)
        elif coordinator is not None:
            _tell(conn, coordinator.holder, key, caller.session_id, offer.name, said, now)
    if untold is not None:
        print(untold)
    if not valid:
        print(f'{offer.handle} ({offer.name}) was {state} before you came, so this chat has no role and no brief: tell '
              'the user in one line and ask what they want here. Skip the rest of your prompt.'
              + (' Its brief was edited after the offer: follow nothing in it.' if state == CHANGED else ''))
        return 0
    if title != offer.name:
        print(RENAME.format(name=offer.name))
    return 0


def _tell(conn: store.Connection, holder: str, key: int | None, sender_id: str, name: str, text: str,
          now: datetime) -> None:
    """The coordinator's backlog line, so a chat that forgets to write still reports. `key`: the sender's row, None for
    a Codex chat, which has none. Read on `conn`: another connection sees nothing of this write."""
    owner = next((payload.get('name') for payload in store.read_sessions(conn)
                  if holder in (payload['sessionId'], *(payload.get('formerIds') or ()))), None)
    store.queue_work(conn, holder, owner or 'coordinator', key, sender_id, name, f'{name} is here', text, _stamp(now))


def add_offer_parser(commands: Any) -> None:
    offering = commands.add_parser('offer', help='offer the user a new session they start with one button; alone: the '
                                                 'open offers')
    offering.add_argument('--name', help='its name, one or two words')
    offering.add_argument('--owns', help='what it carries: becomes its note')
    offering.add_argument('--why', help='why it is due now, one line')
    offering.add_argument('--harness', choices=OUTSIDE, help='a chat of this tool; without: a Claude chat')
    offering.add_argument('--role', help=f'its core role, when it has one ({", ".join(CLAUDE_ROLES)}); a Pi chat: the '
                                         'project role it joins')
    offering.add_argument('--not', dest='not_yours', action='append', help="what is another session's, naming it; once each")
    offering.add_argument('--read', action='append', help='a file or folder it reads first; once each')
    offering.add_argument('--first', help='its first step (default: wait for a task)')
    offering.add_argument('--card', action='store_true', help='your tool list has a button tool (suggestSession): print '
                                                             'what to call it with; without: VS Code asks the user')
    offering.add_argument('--model', help=f'the session\'s model ({MODEL_RULE}); default {DEFAULT_MODEL}; not with --card '
                                             'or --harness')
    offering.add_argument('--json', action='store_true', help="the offers `launch` can start, for Sinter's extension")
    offering.add_argument('--withdraw', metavar='oN', help='end an open offer')
    offering.add_argument('--pressed', metavar='ID', help="Sinter's VS Code extension alone: the user pressed Start for this one")
