"""The backup coordinator: the one chat the user picked by a press (`role backup --pick`), and whether it is due to take the
seat with nobody pressing (`due`). A doubt = not due. What decides is read from the folders of the operating system's account
and from the processes, never from a place the caller's environment names. Not stopped: a program with the user's own rights
that writes the state folder or ends the coordinator; a Codex holder's signs come from the project's store alone. Part of
sessions.py, one module per area."""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import hashlib
import json
import os
import sys
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import outside_hook_high_water as high_water
import role_identity as identity
import sessions_accounts as accounts
import sessions_base
import sessions_msg_store as msg_store
import sessions_press as press
import sessions_role_store as roles
import sessions_seat_handover as handover
import sessions_seat_move as moves
import sessions_seat_move_lines as lines
import sessions_seat_silent as silent
import sessions_store as store
from sessions_base import (_parse_moment, _record_data, _stamp, account_folders, config_root, DATABASE, load_records, own_root, process_state,
                           Record, record_state, Refusal, State, this_machine_stamp)
from sessions_coordination import record_from
from sessions_files import _reading, _writing, agents_running, limits_in, write_atomic
from sessions_links import is_link
from sessions_outside_rows import NEVER_SEEN
from sessions_role_store import COORDINATOR
from sessions_seat import CLAUDE, Seat
from sessions_seat_silent import CLOSED, Held, held_seat, LIMIT, SILENT, Silent, StateOf, Vacant
from sessions_transcript import find_transcript, read_last_request, RequestNotInTail, TRANSCRIPT_REACH

BACKUP_LIMIT_MINUTES = 60  # a limit that ends sooner is waited out
BACKUP_IDLE_MINUTES = 5  # full is less than 100 percent: a holder that answered a moment ago still works
BACKUP_CLOSED_MINUTES = 15  # a reload closes every chat, and each morning the coordinator's tab is closed at first
BACKUP_WAKE_MINUTES = 4  # so long a silent holder may take to answer its wake
LOOK_SECONDS = 240  # between looks; under the mod's own 5 minutes, or each count would end a look late
BACKUP_WAKE_GAP_SECONDS = 330  # nobody looked for longer after the wake: it may have slept. VS Code alone looks every 300, and a little
BACKUP_HOLDS_MINUTES = 20  # so long the user's question waits for the backup, from the first look
HOLDS_AGAIN = timedelta(days=1)  # a coordinator stays for weeks: its next case may hold the question back again
BACKUP_DOUBT_MINUTES = 15  # looks that can tell nothing for so long are said: one alone meets a file in the middle of a write
BACKUP_GAP_MINUTES = 15  # nobody looked for longer (the computer slept): the count begins anew
BACKUP_MOVES_PER_DAY = 2
BACKUP_OFFERS_PER_DAY = 6  # each costs the backup a turn
BACKUP_WAKES_PER_DAY = 6  # each costs the holder a turn
BACKUP_RINGS = 3  # tries to wake the backup, for one offer
CHOICES_MAX = 20  # Claude chats listed

FOLDER = 'seat-backup'  # in Sinter's state folder: outside every sandbox, and never copied along with a project
CASE_KEY = 'seat_backup'  # settings: the case that stands, as the looks count it
WAKE_LOGGED = 'backup wake'  # role_log's action for a wake of the holder
PICK_LOGGED = 'backup picked'
DOUBT_LOGGED = 'backup look cannot tell'
NONE = 'none'  # the word of `--pick`
UNPROVEN_EXIT = 3
OPEN, SHUT = 'open', 'closed'
LAST_SEEN = 'last seen {time}'

FORM = '--pick goes with --pressed: the user picks the backup in VS Code, with "Pick the Backup Coordinator". Nothing changed.'
NOT_PROVEN = 'Sinter cannot see that your press in VS Code started this: {why}. Nothing changed.'
NO_COORDINATOR = 'This project has no coordinator yet, so it needs no backup. Nothing changed.'
LOOK_AGAIN = 'The list has changed since you saw it: look again. Nothing changed.'
NOT_LISTED = 'That chat cannot be the backup: it is not in the list. Nothing changed.'
NOT_SAVED = 'Sinter could not write down your pick ({why}). Nothing changed: tell whoever set up Sinter.'
PICKED = ('{name} is the backup coordinator now. It takes the seat by itself when the coordinator is at a limit that lasts another '
          'hour or more, or is closed or silent while a chat waits. To undo it: "Pick the Backup Coordinator", then "No backup".')
PICKED_NONE = 'This project has no backup coordinator now.'
SAME_ACCOUNT = "At that account's limit neither can answer. A Codex chat can."
SANDBOX = "If Codex asks you before each of its commands, set up Codex's sandbox."

HAS_ENDED = 'it has left the project or was shut out'
OTHER_CHAT = 'the chat you picked is not there any more'
IS_SHUT = 'its chat is closed: open it'
TOOL_FULL = '{tool} is at its limit too'
NOT_PICKED = 'no backup is picked'
IT_HOLDS = 'it coordinates already'
SEAT_LEFT = 'the seat lost its chat, so only your press moves it'
OTHER_OFFER = 'the seat is offered to another chat'
MOVED_ENOUGH = 'it took the seat {count} times within a day'
OFFERED_ENOUGH = 'the seat was offered to it {count} times within a day'
NOT_REACHED = 'it could not be woken {count} times: open it, then pick it again'
WOKEN_ENOUGH = 'the coordinator was woken {count} times within a day'

LIMIT_SOON = "the coordinator's limit ends at {time}, within the hour"
CLOSED_UNPROVEN = 'Sinter cannot prove that the coordinator is closed'
OUT_OF_SIGHT, NEW_CHAT, SIGNS, UNREAD = 'out of sight', 'new chat', 'signs', 'unread '  # a doubt's reason, as its file holds it
NO_ANSWER_SEEN = f"the last {TRANSCRIPT_REACH[-1] >> 20} MB of the coordinator's chat hold no answer of a model"
NO_ANSWER_YET = "the coordinator's present conversation holds no answer of a model yet"
SIGNS_UNPROVEN = 'what Sinter can read proves neither that it works nor that it stopped'
DOUBTS = {OUT_OF_SIGHT: NO_ANSWER_SEEN, NEW_CHAT: NO_ANSWER_YET, SIGNS: SIGNS_UNPROVEN}
NOT_READ = 'Sinter could not read what it needs ({kind})'  # UNREAD and the error's class

LINE = 'Backup: {name}{state}.'
LINE_CANNOT = ' It cannot take the seat now: {why}.'
LINE_DOUBT = ' Since {time} Sinter cannot tell whether the coordinator still answers, so the backup does not come: {why}.'
LINE_HOLDS = 'Backup: none while {name} coordinates.'
LINE_NONE = 'Backup: none. The user picks one in VS Code: "Pick the Backup Coordinator".'
LINE_ENDED = 'Backup: none. {name} cannot be it any more: {why}.'
LINE_UNREADABLE = 'Backup: Sinter cannot read which chat was picked. The user picks it again in VS Code: "Pick the Backup Coordinator".'
LINE_NOBODY_LOOKS = ('No Claude chat is open here. If VS Code is closed too, nothing checks whether the coordinator still answers: '
                     'open VS Code or a Claude chat of this project.')


class Unsure(Exception):
    """What was read proves neither that the holder can answer nor that it cannot. Its text, where it has one: a doubt's reason."""


@dataclass(frozen=True)
class Pick:
    project: str  # the main tree's real path
    harness: str
    chat: str  # a Claude chat's row, a Codex chat's member id
    thread: str  # Codex: the thread's hash; Claude: the conversation. A row can be renamed or replaced, this cannot
    made: str


# -- the pick's file -------------------------------------------------------------------------------------------------

def _main(conn: store.Connection) -> str:
    return os.path.realpath(identity.project_main(conn.path))


def _file(main: str) -> Path:
    """OSError: no home folder, or the folder is a link."""
    folder = high_water.root().with_name(FOLDER)
    with contextlib.suppress(FileNotFoundError):
        if is_link(os.lstat(folder)):
            raise OSError(f'{FOLDER} is a link')
    return folder / f'{hashlib.sha256(os.path.normcase(main).encode("utf-8")).hexdigest()}.json'


def read_pick(conn: store.Connection) -> Pick | None:
    """Whole or not at all: OSError or ValueError where it cannot be read. None: no backup."""
    main = _main(conn)
    path = _file(main)
    try:
        if is_link(os.lstat(path)):
            raise OSError('the pick is a link')
        said = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    names = {field.name for field in dataclasses.fields(Pick)}
    if not isinstance(said, dict) or said.keys() != names or not all(isinstance(each, str) and each for each in said.values()):
        raise ValueError('the pick is damaged')
    pick = Pick(**said)
    is_chat = pick.chat.isdecimal() if pick.harness == CLAUDE else pick.harness == handover.CODEX
    if os.path.normcase(pick.project) != os.path.normcase(main) or not is_chat:
        raise ValueError("the pick is another project's, or no chat's")
    return pick


def _write_pick(conn: store.Connection, pick: Pick | None) -> None:
    path = _file(_main(conn))
    if pick is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    write_atomic(path, json.dumps(dataclasses.asdict(pick)))


def mark_look(project: Path, now: datetime) -> None:
    """Now is the last look."""
    write_atomic((project / DATABASE).with_name(moves.MARK_FILE), _stamp(now))


def _doubt_file(project: Path) -> Path:
    return (project / DATABASE).with_name(moves.DOUBT_FILE)


def _read_doubt(project: Path) -> tuple[datetime, datetime, str] | None:
    """The first and the last of the looks in a row that could tell nothing, and the last one's reason."""
    try:
        first, last, reason = _doubt_file(project).read_text(encoding='utf-8').split('\n')
    except (OSError, ValueError):
        return None
    began, ended = _parse_moment(first), _parse_moment(last)
    return (began, ended, reason) if began is not None and ended is not None and began <= ended else None


def note_doubt(project: Path, reason: str, now: datetime) -> datetime | None:
    """After a look: the `reason` it could tell nothing, '' once one can. Since when, where that has lasted."""
    if not reason:
        _doubt_file(project).unlink(missing_ok=True)
        return None
    before = _read_doubt(project)
    goes_on = before is not None and timedelta(0) <= now - before[1] <= timedelta(minutes=BACKUP_GAP_MINUTES)
    since = before[0] if before is not None and goes_on else now
    write_atomic(_doubt_file(project), '\n'.join([_stamp(since), _stamp(now), reason]))
    return since if now - since >= timedelta(minutes=BACKUP_DOUBT_MINUTES) else None


def lasting_doubt(project: Path, now: datetime) -> tuple[datetime, str] | None:
    """Since when no look can tell, and why; None too where nobody looked lately."""
    found = _read_doubt(project)
    if (found is None or found[1] - found[0] < timedelta(minutes=BACKUP_DOUBT_MINUTES)
            or not timedelta(0) <= now - found[1] <= timedelta(minutes=BACKUP_GAP_MINUTES)):
        return None
    return found[0], doubt_words(found[2])


def doubt_words(reason: str) -> str:
    """The user reads these: the file's own text never gets there, whoever wrote it."""
    kind = reason.removeprefix(UNREAD)
    if kind != reason and kind.isidentifier():
        return NOT_READ.format(kind=kind)
    return DOUBTS.get(reason, DOUBTS[SIGNS])


def was_logged(conn: store.Connection, action: str, since: datetime) -> bool:
    with store.classified(conn.path):
        row = conn.execute('SELECT at FROM role_log WHERE role = ? AND action = ? ORDER BY rowid DESC LIMIT 1', (COORDINATOR, action)).fetchone()
    return row is not None and moves._moment(row[0]) >= since


# -- who can be the backup -------------------------------------------------------------------------------------------

def _thread(conn: store.Connection, chat: str, harness: str) -> str:
    if harness == CLAUDE:
        return store.conversation_of(conn, int(chat)) or ''
    found = msg_store.chat_member(conn, chat)
    return found.thread_hash if found is not None else ''


def _why_ended(conn: store.Connection, pick: Pick) -> str | None:
    """Why the pick names nobody any more: it is over until the user picks again."""
    if handover._why_gone(conn, pick.chat, pick.harness) is not None:
        return HAS_ENDED
    from sessions_role_seat import _conversations  # call time: it sits above this part
    known = _conversations(conn, (int(pick.chat),)) if pick.harness == CLAUDE else {_thread(conn, pick.chat, pick.harness)}
    return None if pick.thread in known else OTHER_CHAT


def _why_not_now(conn: store.Connection, pick: Pick, records: list[Record] | None, env: Mapping[str, str], now: datetime,
                 state_of: StateOf) -> str | None:
    """Why a pick that stands could not take the seat now. `env` names the usage readings alone."""
    from sessions_role_seat import claude_chat_open  # call time, both: they sit above this part
    from sessions_seat_press import _is_at_limit
    if (why := moves.holds_work(conn, pick.chat)) is not None:
        return why
    if pick.harness == CLAUDE and claude_chat_open(conn, pick.chat, records, state_of) is False:
        return IS_SHUT
    return TOOL_FULL.format(tool=pick.harness.capitalize()) if _is_at_limit(pick.harness, env, now) else None


def why_not_coming(conn: store.Connection, pick: Pick, records: list[Record] | None, env: Mapping[str, str], now: datetime,
                   state_of: StateOf) -> str | None:
    return _why_ended(conn, pick) or _why_not_now(conn, pick, records, env, now, state_of) or why_no_offer(conn, pick, now)


def _state(conn: store.Connection, chat: str, harness: str, records: list[Record] | None, now: datetime,
           state_of: StateOf = process_state) -> str:
    """'' where it cannot be told. Nobody can look into a Codex chat: never open or closed."""
    from sessions_role_seat import claude_chat_open  # call time: it sits above this part
    if harness == CLAUDE:
        return {True: OPEN, False: SHUT, None: ''}[claude_chat_open(conn, chat, records, state_of)]
    seen = _parse_moment(msg_store.last_use(conn, chat))
    return LAST_SEEN.format(time=moves.clock_day(seen, now)) if seen is not None else NEVER_SEEN


def _choices(conn: store.Connection, holder: str, records: list[Record] | None) -> list[tuple[str, str]]:
    """The chats that may be picked: Codex chats, then Claude chats, the open ones first. `holder`: its chat, never one."""
    from sessions_role_seat import claude_chat_open  # call time: it sits above this part
    codex = [(chat.member_id, chat.harness) for chat in msg_store.live_members(conn) if chat.harness == handover.CODEX]
    rows = [(row, CLAUDE) for row in handover._claude_rows(conn)]
    found = [chat for chat in codex + rows if chat[0] != holder and _thread(conn, *chat)
             and handover._why_gone(conn, *chat) is None and moves.holds_work(conn, chat[0]) is None]
    claude = sorted((chat for chat in found if chat[1] == CLAUDE), key=lambda chat: not claude_chat_open(conn, chat[0], records))
    return [chat for chat in found if chat[1] != CLAUDE] + claude[:CHOICES_MAX]


def _list_key(conn: store.Connection, choices: Collection[tuple[str, str]], pick: Pick | None) -> str:
    """Another one after any change of what the list showed: an old list's press is void."""
    listed = sorted([chat, harness, moves._label(conn, chat, harness), _thread(conn, chat, harness)] for chat, harness in choices)
    stands = [_main(conn), listed, None if pick is None else [pick.harness, pick.chat, pick.thread, pick.made]]
    return hashlib.sha256(json.dumps(stands).encode('utf-8')).hexdigest()[:16]


def _read_or_not(conn: store.Connection) -> tuple[Pick | None, bool]:
    """The pick, and whether it could be read."""
    try:
        return read_pick(conn), True
    except (OSError, ValueError):
        return None, False


def _held_chat(held: Held | Vacant) -> str:
    return held.chat if isinstance(held, Held) else ''


# -- what VS Code reads ----------------------------------------------------------------------------------------------

def backup_list(project: Path, env: Mapping[str, str], records: list[Record] | None, now: datetime) -> dict[str, object] | None:
    """`backup` of `offer --json`; None: no coordinator, or nobody ever held the seat. `now`: the present pick. `error`: words for
    the user; it never stops the answer beside it."""
    from sessions_role_seat import setup_first  # call time, both: they sit above this part
    from sessions_seat_look import last_and_back
    try:
        if setup_first(project, COORDINATOR):
            return None
        with _reading(project) as conn:
            held = held_seat(conn) if conn is not None else None
            if conn is None or held is None:
                return None

            def entry(chat: str, tool: str) -> dict[str, object]:
                return {'to': chat, 'name': moves.chat_shown(conn, project, chat, tool), 'tool': tool,
                        'letIn': lines.chat_let_in(conn, chat) if tool != CLAUDE else None,
                        'state': _state(conn, chat, tool, records, now)}
            (pick, is_read), choices = _read_or_not(conn), _choices(conn, _held_chat(held), records)
            present = None
            if pick is not None:
                why = _why_ended(conn, pick) or (IT_HOLDS if pick.chat == _held_chat(held) else
                                                 why_not_coming(conn, pick, records, env, now, process_state))
                present = {**entry(pick.chat, pick.harness), 'why': why}
            return {'key': _list_key(conn, choices, pick), 'now': present, 'choices': [entry(*chat) for chat in choices],
                    **last_and_back(conn, config_root(env), project, records, env, now), **({} if is_read else {'error': LINE_UNREADABLE})}
    except Exception:  # noqa: BLE001 - as the docstring says
        return {'key': '', 'now': None, 'choices': [], 'last': None, 'back': None, 'error': LINE_UNREADABLE}


# -- the pick, and the line that shows it ----------------------------------------------------------------------------

def run_backup(root: Path, args: argparse.Namespace, env: Mapping[str, str], now: datetime) -> int:
    if args.look is not None:
        from sessions_seat_look import run_look  # call time: it imports this module
        return run_look(root, args, env, now)
    if (args.pick is None) != (args.pressed is None):
        return _said(FORM, 1)
    if args.pick is not None and (why := press.why_not_pressed(env, f'backup {args.pressed} {args.pick}')) is not None:
        return _said(NOT_PROVEN.format(why=why), UNPROVEN_EXIT)
    import sessions_role as role  # call time, all: they sit above this part
    from sessions_directory import find_caller
    from sessions_role_seat import setup_first
    caller = find_caller(root, env, need_records=False)
    project, records = role.main_tree(caller.root), caller.every_record
    if project is None or setup_first(project, COORDINATOR):
        return _said(NO_COORDINATOR, 1)
    if args.pick is None:
        return _said('\n'.join(backup_lines(project, records, env, now)) or NO_COORDINATOR, 0)
    try:
        print(_picked(project, args.pick, args.pressed, records, now))
    except Refusal as refusal:
        return _said(str(refusal), 1)
    handover._tell_windows(project, f'{_stamp(now)} backup picked')
    return 0


def _said(words: str, code: int) -> int:
    print(words)
    return code


def _picked(project: Path, chosen: str, key: str, records: list[Record] | None, now: datetime) -> str:
    """The file is written last, in the store's own write: a list that changed meanwhile picks nobody."""
    with _writing(project) as conn:
        held = held_seat(conn)
        if held is None:
            raise Refusal(NO_COORDINATOR)
        choices, before = _choices(conn, _held_chat(held), records), _read_or_not(conn)[0]
        if _list_key(conn, choices, before) != key:
            raise Refusal(LOOK_AGAIN)
        pick = next((Pick(_main(conn), harness, chat, _thread(conn, chat, harness), _stamp(now))
                     for chat, harness in choices if chat == chosen), None)
        if pick is None and chosen != NONE:
            raise Refusal(NOT_LISTED)
        roles.log(conn, now.strftime(moves.STAMP), COORDINATOR, 0, None, PICK_LOGGED, {'to': pick.chat if pick is not None else None})
        if (move := moves.open_move(conn, now)) is not None and move.by == moves.BACKUP:
            moves.end(conn, move, moves.REPICKED, now)
        said = PICKED_NONE if pick is None else _picked_words(conn, project, pick, held)
        try:
            _write_pick(conn, pick)
        except (OSError, Refusal) as error:
            raise Refusal(NOT_SAVED.format(why=type(error).__name__)) from error
    with contextlib.suppress(OSError, Refusal):  # without its mark a look comes later
        if pick is None:
            for name in (moves.MARK_FILE, moves.TRIED_FILE, moves.DOUBT_FILE):
                (project / DATABASE).with_name(name).unlink(missing_ok=True)
        else:
            mark_look(project, now)
    return said


def _picked_words(conn: store.Connection, project: Path, pick: Pick, held: Held | Vacant) -> str:
    said = [PICKED.format(name=moves.chat_shown(conn, project, pick.chat, pick.harness))]
    if pick.harness != CLAUDE:
        return '\n'.join([*said, handover.NOBODY_DOES, SANDBOX])
    return '\n'.join([*said, *([SAME_ACCOUNT] if isinstance(held, Held) and held.seat.harness == CLAUDE else [])])


def backup_lines(project: Path, records: list[Record] | None, env: Mapping[str, str], now: datetime,
                 state_of: StateOf = process_state, is_brief: bool = False) -> list[str]:
    """For the board and `role backup`: the backup and whether it can come. `is_brief`: the listing's, none where nobody is
    picked. `records`: every chat's; None: unreadable."""
    try:
        with _reading(project) as conn:
            held = held_seat(conn) if conn is not None else None
            if conn is None or held is None:
                return []
            pick, is_read = _read_or_not(conn)
            if pick is None:
                return [LINE_UNREADABLE] if not is_read else [] if is_brief or press.PLATFORM != 'win32' else [LINE_NONE]
            name = moves.chat_shown(conn, project, pick.chat, pick.harness)
            if (why := _why_ended(conn, pick)) is not None:
                return [LINE_ENDED.format(name=name, why=why)]
            if pick.chat == _held_chat(held):
                return [LINE_HOLDS.format(name=name)]
            state = _state(conn, pick.chat, pick.harness, records, now, state_of)
            why = why_not_coming(conn, pick, records, env, now, state_of)
            said = LINE.format(name=name, state=f', {state}' if state else '') + (LINE_CANNOT.format(why=why) if why is not None else '')
            if why is None and (doubt := lasting_doubt(project, now)) is not None:
                said += LINE_DOUBT.format(time=moves.clock_day(doubt[0], now), why=doubt[1])
            has_eyes = is_brief or records is None or any(
                record_state(record, state_of) != State.GONE and store.key_of(conn, record.session_id) is not None for record in records)
            return [said, *([] if has_eyes else [LINE_NOBODY_LOOKS])]
    except Exception:  # noqa: BLE001 - no board waits for this line
        return []


# -- whether the holder can answer, strictly -------------------------------------------------------------------------

def account_home() -> Path:
    """The home folder of the operating system's account, whatever the environment says. OSError: it has none."""
    return high_water.PROFILE_DIR() if sys.platform == 'win32' else high_water.PASSWD_HOME()


@dataclass(frozen=True)
class _Machine:
    """What a look reads of this computer."""
    folders: tuple[Path, ...]  # every Claude folder of this home
    records: list[Record]  # of all of them
    accounts_env: dict[str, str]  # names the accounts' file, for the readers that take an environment
    state_of: StateOf


def _machine(home: Path, state_of: StateOf) -> _Machine:
    if sessions_base.PID_NAMESPACE_NESTED():  # every process of the host reads as gone from in here
        raise Unsure
    folders, found = (home / '.claude', *account_folders(home)), list[Record]()
    for folder in folders:
        try:
            os.listdir(folder / 'sessions')  # the reader below takes a folder it may not list for an empty one
        except FileNotFoundError:
            continue
        records, unreadable = load_records(folder, this_machine_stamp(folder, {})[0])
        if unreadable:
            raise Unsure
        found += records
    path = accounts.state_dir(own_root(home) or home / '.claude') / 'accounts.json'
    return _Machine(folders, found, {f'{accounts.ENV_PREFIX}ACCOUNTS': str(path)}, state_of)


def strict_answer(conn: store.Connection, project: Path, seat: Seat, case: Case | None, now: datetime, home: Path | None = None,
                  state_of: StateOf = process_state) -> Silent | None:
    """cannot_answer for a move with nobody pressing: CLOSED, LIMIT and SILENT alone, each on its own proof. Any failure is
    raised. `case`: the one that stands, whose wake is no sign of the holder. `home`: tests alone."""
    found = _strictly(conn, project, seat, case, now, _machine(home or account_home(), state_of))
    return found[0] if found is not None and found[1] <= now else None


def silent_but_for_its_wake(conn: store.Connection, project: Path, now: datetime, state_of: StateOf = process_state) -> Silent | None:
    """For what the user is asked and presses: a silent holder was woken, and that wake alone reads as its sign. The case need not
    stand any more: the backup may have failed to come. As for a look, a later trace is no sign either: another chat's message leaves one."""
    held, case = held_seat(conn), read_case(conn)
    woken = _parse_moment(case.woken) if case is not None else None
    if (not isinstance(held, Held) or case is None or woken is None or woken > now
            or (case.revision, case.holder) != (held.seat.revision, held.seat.member)):
        return None
    try:
        if ((acted := silent.last_act(conn, held.seat)) is not None and acted > woken) or not silent.paces(conn, project, now):
            return None  # before the machine is read: a working coordinator keeps its last wake's stamp
        machine = _machine(account_home(), state_of)
        folder, record = _folder_and_record(conn, held.seat, machine)
        found = silent.read_answer(conn, folder, project, machine.records, machine.accounts_env, now, state_of)
        if found is not None and found.kind != SILENT or waits_its_limit_out(conn, held.seat, machine.accounts_env, now):
            return None
        return _still_silent(conn, folder, held.seat, record, case, now)
    except Exception:  # noqa: BLE001 - what cannot be read proves nothing
        return None


def _strictly(conn: store.Connection, project: Path, seat: Seat, case: Case | None, now: datetime, machine: _Machine
              ) -> tuple[Silent, datetime] | None:
    """What keeps the holder from answering, and from when on that counts."""
    folder, record = _folder_and_record(conn, seat, machine)
    found = silent.read_answer(conn, folder, project, machine.records, machine.accounts_env, now, machine.state_of)
    if found is not None and found.kind == CLOSED:
        _prove_closed(conn, seat, machine)
        return _at_its_limit(conn, folder, seat, None, now, machine) or (found, now)
    if found is not None and found.kind == LIMIT:
        if record is None:
            raise Unsure
        return _at_its_limit(conn, folder, seat, record, now, machine)
    if found is None and case is not None and case.kind == SILENT and case.woken:
        found = _still_silent(conn, folder, seat, record, case, now)
    if found is None or found.kind != SILENT:
        return None
    if waits_its_limit_out(conn, seat, machine.accounts_env, now):
        if record is not None:
            _last_answer(folder, record.session_id)  # raised where it is out of sight: silent._works_on took that for work
        return None
    if record is not None and _last_answer(folder, record.session_id) is None:
        # a new conversation: the one before may hold an answer of a moment ago. The user's question goes by the signs alone
        raise Unsure(NEW_CHAT)
    return found, now


def _folder_and_record(conn: store.Connection, seat: Seat, machine: _Machine) -> tuple[Path, Record | None]:
    """The Claude folder the holder runs on, and its record; outside Claude it has neither."""
    if seat.harness != CLAUDE:
        return machine.folders[0], None
    record = silent._record_of(conn, seat, machine.records, machine.state_of)
    return _transcript_folder(machine.folders, {seat.conversation, record.session_id if record is not None else None} - {None}), record


def _transcript_folder(folders: tuple[Path, ...], conversations: Collection[str | None]) -> Path:
    """The Claude folder the holder runs on. In none of them: it runs on a folder nobody here can read."""
    found = [(path.stat().st_mtime, folder) for folder in folders for conversation in conversations
             if (path := find_transcript(folder, conversation or '')) is not None]
    if not found:
        raise Unsure
    return max(found)[1]


def _prove_closed(conn: store.Connection, seat: Seat, machine: _Machine) -> None:
    """Its very process is gone, and so is each one that a record of any Claude folder names the chat with: a crash leaves its
    record behind."""
    from sessions_role_seat import _conversations  # call time: it sits above this part
    pid, start = conn.execute('SELECT pid, proc_start FROM sessions WHERE id = ?', (int(seat.member),)).fetchone() or (None, None)
    began = identity.start_value(start)
    if pid is None or began is None or machine.state_of(int(pid), began) != State.GONE:
        raise Unsure
    names = _conversations(conn, (int(seat.member),))
    for folder in machine.folders:
        stamp = this_machine_stamp(folder, {})[0]
        for path in (folder / 'sessions').glob('*.json'):
            data = _record_data(path)  # another machine's or system's record too: the listing's reader leaves those out
            if data is None or data['sessionId'] in names and not _has_ended(data, stamp, machine.state_of):
                raise Unsure


def _has_ended(data: dict, stamp: str, state_of: StateOf) -> bool:
    """Whether that record's process ran on this very system and is gone: a record that does not say where it ran proves nothing."""
    domain, began = data.get('pidDomain'), identity.start_value(data.get('procStart'))
    return (isinstance(domain, str) and domain.casefold() == stamp.casefold() and began is not None
            and state_of(int(data['pid']), began) == State.GONE)


def _account_in_use(env: Mapping[str, str], now: datetime) -> accounts.Account | None:
    """None: not known. It raises on a file it cannot read."""
    return accounts.in_use(accounts.load_for_write(accounts.accounts_path(env)), now)


def waits_its_limit_out(conn: store.Connection, seat: Seat, env: Mapping[str, str], now: datetime) -> bool:
    """Its own limit is not over, and nothing shows that the user switched accounts: it is quiet because it is refused, and no wake
    can be answered."""
    until = _parse_moment(limits_in(conn).get(seat.conversation or ''))
    if until is None or until <= now:
        return False
    account = _account_in_use(env, now)
    return account is None or accounts.at_limit(account, now)


def _at_its_limit(conn: store.Connection, folder: Path, seat: Seat, record: Record | None, now: datetime, machine: _Machine
                  ) -> tuple[Silent, datetime] | None:
    """The account in use is known and full for long, and the holder is not at work: paid use goes on past a limit. `record`: None
    for a chat proven closed, which is at no work. From when on: a while after its last answer."""
    reset, soonest = limits_in(conn).get(seat.conversation or ''), now + timedelta(minutes=BACKUP_LIMIT_MINUTES)
    until = _parse_moment(reset)
    if until is None or until < soonest:
        return None
    account = _account_in_use(machine.accounts_env, now)
    frees = accounts._frees_at(account, now) if account is not None else None
    if frees is None or frees < soonest:
        return None
    if record is not None and (record.status != 'idle' or agents_running(record, store.agents_counts(conn).get(record.session_id))):
        return None
    answered = _last_answer(folder, record.session_id if record is not None else seat.conversation or '')
    taken = silent.read_at(conn, seat.conversation)
    if answered is None or taken is None:
        raise Unsure
    if answered > taken and now - answered < timedelta(minutes=silent.SEAT_QUIET_MINUTES):  # a reading is saved at a whole point only
        return None
    return (Silent(LIMIT, silent.AT_LIMIT.format(time=moves.clock_day(until, now)), reset),
            answered + timedelta(minutes=BACKUP_IDLE_MINUTES))


def holder_answers(conn: store.Connection, project: Path, seat: Seat, kind: str, since: datetime, now: datetime,
                   home: Path | None = None, state_of: StateOf = process_state) -> bool | None:
    """At the claim. False: it still cannot answer, for the same `kind`; True: it proved since then that it does; None: neither.
    What cannot be read is raised."""
    if not silent.paces(conn, project, now):  # the user's stop came since
        return None
    machine = _machine(home or account_home(), state_of)
    record = silent._record_of(conn, seat, machine.records, machine.state_of)
    if kind == LIMIT and _answered_since(machine, seat, record, since):  # first: a reading saved after that answer is full again
        return True
    found = _strictly(conn, project, seat, read_case(conn), now, machine)
    if found is not None and found[0].kind == kind and found[1] <= now:
        return False
    if (acted := silent.last_act(conn, seat)) is not None and acted > since:
        return True
    if record is None:
        return None
    return True if kind == CLOSED or _answered_since(machine, seat, record, since) else None  # CLOSED: it is open again


def _answered_since(machine: _Machine, seat: Seat, record: Record | None, since: datetime) -> bool | None:
    """None: its present conversation holds no answer at all, which tells nothing of the one before."""
    conversation = record.session_id if record is not None else seat.conversation or ''
    answered = _last_answer(_transcript_folder(machine.folders, {seat.conversation, conversation} - {None}), conversation)
    return answered > since if answered is not None else None


def _has_answered(conn: store.Connection, seat: Seat, woken: str, now: datetime, machine: _Machine) -> bool | None:
    """Whether the holder did something itself, or a model answered it, since the wake `woken`. None: it cannot be told."""
    since, acted = _parse_moment(woken), silent.last_act(conn, seat)
    if since is None or since > now:
        return None
    if acted is not None and acted > since:
        return True
    try:
        return seat.harness == CLAUDE and _answered_since(machine, seat, silent._record_of(conn, seat, machine.records, machine.state_of), since)
    except Exception:  # noqa: BLE001 - a doubt is no answer
        return None


def _last_answer(folder: Path, conversation: str) -> datetime | None:
    transcript = find_transcript(folder, conversation)
    request = read_last_request(transcript) if transcript is not None else None
    return request[0] if request is not None else None


def _still_silent(conn: store.Connection, folder: Path, seat: Seat, record: Record | None, case: Case, now: datetime) -> Silent | None:
    """After the wake: it is written to the transcript and changes the chat's state, so only a model's answer and the holder's own
    acts count. They must be as old as at first: whoever writes the store can write a wake that never was."""
    if seat.harness == CLAUDE and record is None:
        raise Unsure
    if record is not None and (record.status == 'waiting' or agents_running(record, store.agents_counts(conn).get(record.session_id))):
        return None
    answered, woken = _last_answer(folder, record.session_id) if record is not None else None, _parse_moment(case.woken)
    quiet_since = now - timedelta(minutes=silent.SEAT_QUIET_MINUTES)
    if woken is None or any(sign is not None and (sign > woken or sign > quiet_since) for sign in (silent.last_act(conn, seat), answered)):
        return None
    if record is not None and answered is None:  # as in _strictly
        raise Unsure(NEW_CHAT)
    sign = _parse_moment(case.sign)
    return Silent(SILENT, silent.NO_SIGN.format(time=moves.clock_day(sign, now)), case.sign) if sign is not None else None


# -- when it is due --------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Case:
    """The settle row: whoever writes the store can write it, so it can hasten or hold up, never prove. The user's question is
    held back BACKUP_HOLDS_MINUTES a day at most, unless a chat writes the store."""
    revision: int  # with `holder`: whose case
    holder: str
    kind: str = ''  # '': none stands
    first: str = ''  # its minutes count from here
    last: str = ''
    woken: str = ''  # SILENT: the wake's own stamp, one for the whole case; it and `sign` outlast the case
    sign: str = ''  # SILENT: the holder's last one before its wake
    held_from: str = ''  # the first look of any case of this holder within a day: how long the user's question is held back


@dataclass(frozen=True)
class Due:
    kind: str
    words: str  # why the holder cannot answer; no label, no private name
    episode: str = ''  # a stamp: the limit's end, or the holder's last sign


@dataclass(frozen=True)
class Settling:
    """The case stands, not long enough yet."""
    kind: str
    words: str
    at: datetime  # due from then on, if it still stands
    must_wake: bool = False  # this very look has to wake the holder, once its row is written


@dataclass(frozen=True)
class Unable:
    """The backup does not come: the user's question says or shows why."""
    why: str


@dataclass(frozen=True)
class CanAnswer:
    """No case: the holder answers, waits for the user, or nobody needs it."""


@dataclass(frozen=True)
class Unknown:
    """This look proves nothing: it writes neither row nor mark. `reason`: of the doubt; '': nobody needs the backup now."""
    reason: str = dataclasses.field(default='', compare=False)


Look = Due | Settling | Unable | CanAnswer | Unknown


def read_case(conn: store.Connection) -> Case | None:
    found = store.get_setting(conn, CASE_KEY)
    if not isinstance(found, dict) or found.keys() != {field.name for field in dataclasses.fields(Case)}:
        return None
    is_whole = all(type(value) is int if name == 'revision' else isinstance(value, str) for name, value in found.items())
    return Case(**found) if is_whole else None


def write_case(conn: store.Connection, case: Case) -> None:
    store.set_setting(conn, CASE_KEY, dataclasses.asdict(case))


def due(conn: store.Connection, project: Path, env: Mapping[str, str], now: datetime, home: Path | None = None,
        state_of: StateOf = process_state) -> tuple[Look, Case | None]:
    """Whether the backup takes the seat now, and the row to write (None: as it is). Reads only: the caller writes the row, in
    its own write. `env` names the usage readings of the backup's tool alone, which can only hold it back. `home`: tests alone."""
    try:
        look, case = _judged(conn, project, env, now, home, state_of)
    except Exception as error:  # noqa: BLE001 - what cannot be read proves nothing
        return Unknown(_why_unknown(error)), None
    return look, case if case != read_case(conn) else None


def _why_unknown(error: Exception) -> str:
    if isinstance(error, RequestNotInTail):
        return OUT_OF_SIGHT
    return (str(error) or SIGNS) if isinstance(error, Unsure) else UNREAD + type(error).__name__


def _judged(conn: store.Connection, project: Path, env: Mapping[str, str], now: datetime, home: Path | None,
            state_of: StateOf) -> tuple[Look, Case | None]:
    pick, held, before = read_pick(conn), held_seat(conn), read_case(conn)
    if held is None:
        raise Unsure
    seat = held.seat if isinstance(held, Held) else None
    is_same = before is not None and seat is not None and (before.revision, before.holder) == (seat.revision, seat.member)
    ended = emptied(before) if before is not None and is_same else before
    if (why := _why_not_at_all(conn, pick, held, now)) is not None:
        return Unable(why), ended
    assert pick is not None and seat is not None  # as just asked
    if not silent.paces(conn, project, now):
        return CanAnswer(), ended
    case = _going_on(before, now) if is_same else None
    machine = _machine(home or account_home(), state_of)
    has_answered = _has_answered(conn, seat, before.woken, now, machine) if before is not None and is_same else None
    if before is not None and has_answered:  # else a new conversation in its chat, without an answer yet, reads as silence
        ended = unwoken(before)
    kept = dataclasses.replace(before, kind=SILENT) if before is not None and case is None and has_answered is False else None
    # `kept`: no case stands, but its wake is unanswered. The new case begins at once, as the user is told; it owes a wake of its own.
    try:
        found = _strictly(conn, project, seat, case or kept, now, machine)
    except Exception:  # noqa: BLE001 - goes on, unless nobody would miss the answer
        until = _parse_moment(limits_in(conn).get(seat.conversation or ''))
        if _is_needed(conn, seat, LIMIT if until is not None and until > now else SILENT, now, machine):
            raise
        return Unknown(), before
    if found is None or not _is_needed(conn, seat, found[0].kind, now, machine):
        return CanAnswer(), ended
    if (why := why_not_coming(conn, pick, machine.records, {**env, **machine.accounts_env}, now, state_of)) is not None:
        return Unable(why), ended
    if case is None or case.kind != found[0].kind:
        began = _parse_moment(before.held_from) if before is not None and is_same else None  # in the future: it stays, as past
        held_from = _stamp(began if began is not None and now - began <= HOLDS_AGAIN else now)
        sign = _sign_before(conn, seat, kept, machine) if kept is not None and found[0].kind == SILENT else ''
        case = Case(seat.revision, seat.member, found[0].kind, first=_stamp(now), sign=sign, held_from=held_from)
    elif _slept_after_wake(case, now):
        case = dataclasses.replace(case, first=_stamp(now))
    return _settled(conn, dataclasses.replace(case, last=_stamp(now)), *found, now, ended)


def _sign_before(conn: store.Connection, seat: Seat, kept: Case, machine: _Machine) -> str:
    """For the case after one whose wake nobody answered: the sign before that wake, else the user is asked again what they closed. A
    trace too late to be the wake's own counts as a new sign."""
    folder, record = _folder_and_record(conn, seat, machine)
    woken, sign = _parse_moment(kept.woken), silent._last_sign(conn, folder, seat, record)
    is_later = woken is not None and sign is not None and sign > woken + timedelta(minutes=BACKUP_GAP_MINUTES)
    return _stamp(sign) if sign is not None and is_later else kept.sign


def _why_not_at_all(conn: store.Connection, pick: Pick | None, held: Held | Vacant, now: datetime) -> str | None:
    if pick is None:
        return NOT_PICKED
    if not isinstance(held, Held) or moves.has_left(conn, held.seat.member):
        return SEAT_LEFT
    if pick.chat == held.chat:
        return IT_HOLDS
    move = moves.open_move(conn, now)
    return OTHER_OFFER if move is not None and move.by != moves.BACKUP else None


def emptied(case: Case) -> Case:
    """No case stands; whose it was, `held_from` and the wake stay: the wake's trace still reads as the holder's sign. The next case
    wakes it anew."""
    return dataclasses.replace(case, kind='', first='', last='')


def unwoken(case: Case) -> Case:
    """No case stands, and no wake is left to explain a sign."""
    return dataclasses.replace(emptied(case), woken='', sign='')


def _going_on(before: Case | None, now: datetime) -> Case | None:
    """The case of the last look; None: a new count begins. A clock set back, or a computer that slept, proves no time."""
    if before is None or not before.kind:
        return None
    first, last, woken = (_parse_moment(text) for text in (before.first, before.last, before.woken))
    if first is None or last is None or before.woken and woken is None or max(first, last, woken or last) > now:
        return None
    return before if now - last <= timedelta(minutes=BACKUP_GAP_MINUTES) else None


def _slept_after_wake(case: Case, now: datetime) -> bool:
    """The computer may have slept while the holder had its time to answer."""
    first, last = _parse_moment(case.first), _parse_moment(case.last)
    return (case.woken != '' and first is not None and last is not None and last - first < timedelta(minutes=BACKUP_WAKE_MINUTES)
            and now - last > timedelta(seconds=BACKUP_WAKE_GAP_SECONDS))


def _is_needed(conn: store.Connection, seat: Seat, kind: str, now: datetime, machine: _Machine) -> bool:
    """At a limit every chat of that account stands still, so nobody is left to wait: an open day is enough."""
    record = record_from(store.read_coordinator(conn))
    if kind == LIMIT and record is not None and record.day is not None and record.day.open:
        return True
    return silent.waits(conn, seat, machine.records, now, machine.state_of)[0] > 0


def why_no_offer(conn: store.Connection, pick: Pick, now: datetime) -> str | None:
    """Too many within a day, or its chat could not be woken."""
    last, picked = moves.newest(conn), _parse_moment(pick.made)
    if (last is not None and last.by == moves.BACKUP and (last.state, last.why, last.to) == (moves.ENDED, moves.NOT_WOKEN, pick.chat)
            and moves._moment(last.made) > now - timedelta(days=1) and (picked is None or picked <= moves._moment(last.made))):
        return NOT_REACHED.format(count=BACKUP_RINGS)
    if _logged(conn, 'claim', now) >= BACKUP_MOVES_PER_DAY:
        return MOVED_ENOUGH.format(count=BACKUP_MOVES_PER_DAY)
    if _logged(conn, 'offer', now) >= BACKUP_OFFERS_PER_DAY and moves.open_move(conn, now) is None:  # an open one is only renewed
        return OFFERED_ENOUGH.format(count=BACKUP_OFFERS_PER_DAY)
    return None


def why_no_wake(conn: store.Connection, now: datetime) -> str | None:
    return WOKEN_ENOUGH.format(count=BACKUP_WAKES_PER_DAY) if _logged(conn, WAKE_LOGGED, now) >= BACKUP_WAKES_PER_DAY else None


def why_no_case(conn: store.Connection, seat: Seat, kind: str, env: Mapping[str, str], now: datetime, state_of: StateOf) -> str | None:
    """Why the backup stays away though the user is told that the coordinator cannot answer, for `kind`; None: not known."""
    if kind == CLOSED:
        try:
            strict_answer(conn, identity.project_main(conn.path), seat, None, now, state_of=state_of)
        except Exception:  # noqa: BLE001 - what a look takes for no proof
            return CLOSED_UNPROVEN
    until = _parse_moment(limits_in(conn).get(seat.conversation or ''))
    is_soon = until is not None and now < until < now + timedelta(minutes=BACKUP_LIMIT_MINUTES)
    if until is None or not is_soon or kind not in (LIMIT, SILENT) or not waits_its_limit_out(conn, seat, env, now):
        doubt = lasting_doubt(identity.project_main(conn.path), now)
        return doubt[1] if doubt is not None else None
    return LIMIT_SOON.format(time=moves.clock_day(until, now))


def _logged(conn: store.Connection, action: str, now: datetime) -> int:
    """How often within a day, by the backup. A stamp ahead of the clock counts."""
    with store.classified(conn.path):
        rows = conn.execute("SELECT at FROM role_log WHERE role = ? AND action = ? AND json_extract(detail, '$.by') = ? "
                            'ORDER BY rowid DESC LIMIT ?', (COORDINATOR, action, moves.BACKUP, BACKUP_WAKES_PER_DAY)).fetchall()
    return sum(moves._moment(at) > now - timedelta(days=1) for (at,) in rows)


def _settled(conn: store.Connection, case: Case, found: Silent, counts_from: datetime, now: datetime, ended: Case | None
             ) -> tuple[Look, Case | None]:
    if case.kind == SILENT and not case.woken:
        if (why := why_no_wake(conn, now)) is not None:
            return Unable(why), ended
        woken = dataclasses.replace(case, woken=_stamp(now), sign=case.sign or found.episode or '')
        return Settling(SILENT, found.words, now + timedelta(minutes=BACKUP_WAKE_MINUTES), must_wake=True), woken
    began, at = _parse_moment(case.first), counts_from
    assert began is not None  # _going_on read it, or it was written now
    if case.kind != LIMIT:
        at = began + timedelta(minutes=BACKUP_CLOSED_MINUTES if case.kind == CLOSED else BACKUP_WAKE_MINUTES)
    return (Due(case.kind, found.words, found.episode or '') if now >= at else Settling(case.kind, found.words, at)), case
