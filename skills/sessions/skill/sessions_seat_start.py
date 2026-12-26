"""A new chat for the coordinator's seat, started by the user's press (`launch --offer <uuid>`): the question, the start, and
the record by which Sinter's tool, or the started Claude chat's own command, knows that chat again. Whoever takes the seat
may push, so whatever cannot be told is refused. The record lies in Sinter's state folder, outside every project: no
sandboxed chat writes there. A chat with a shell of the user's rights that sets out to press can: `_terminal_only` stops a
mistake, it is no lock. Part of sessions.py, one module per area."""
from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import outside_hook_high_water as high_water
import role_identity as identity
import role_note_text as note_text
import sessions_role_store as roles
import sessions_seat_move as moves
import sessions_store as store
from sessions_base import NO_WINDOW, process_state, Record, Refusal, State
from sessions_files import _reading, _writing
from sessions_links import is_link
from sessions_role_store import COORDINATOR
from sessions_seat import CLAUDE

SEAT_STARTS_PER_DAY = 4  # past it no question; the line in the user's own terminal still works
PRESS_SECONDS = 60  # a press starts its chat at once: so long no window asks again, and so long its note holds
SEAT_START_ASK_SECONDS = 120  # so long a chat that is there may take to come
FOLDER = 'seat-starts'
KEPT_DAYS = 2
HELP_SECONDS = 10
LABEL_MAX = 60
PURPOSES = ('seat', 'join')
OPENED, USED = '.json', '.used'
PRESSED, TAKEN = '.pressed', '.taken'  # the note of a press VS Code proved, no record: in no count
TERMINAL = 'terminal'  # Start.how: the user's own line there; else moves.PRESS
FILE_NAME = re.compile(moves.START_ID.pattern + r'\.(?:json|used)')
NOTE_NAME = re.compile(moves.START_ID.pattern + r'\.(?:pressed|taken)')
PACKAGE = '@openai'
NO_DAEMON = '--no-daemon'  # else the tool's server runs under a shared program, and nothing shows which chat it serves
NOTE = "Started by the user's press to take the coordinator's seat."
QUOTES = re.compile('["\u00ab\u00bb\u201c-\u201f\u2033\uff02]')

CODEX_TEXT = "Call `sessions`, Sinter's tool, with the verb take_seat. Then read its `msg inbox`."
CLAUDE_TEXT = 'Run these one by one: {register}; {claim}; {inbox}.'

WHY = "It takes the coordinator's seat, held until then by {holder}."
WHY_INSTEAD = "It takes the coordinator's seat in place of {asked}, which has not come; held until then by {holder}."
ONLY_A_PRESS = ("{name} is a chat for the coordinator's seat, and only the user's press starts it: Start in VS Code, or the "
                'line with launch --offer in their own terminal. Nothing started.')
IN_MAIN = "Run this in the project's main folder, {main}. Nothing started."
STARTED_AT = ("{name} was started at {time}: look for its terminal. If that is gone, ask in the coordinator's chat again. "
              'Nothing started.')
IS_OVER = "The offer to {name} is over: {why}. Ask in the coordinator's chat again. Nothing started."
NOT_DUE = '{name} may still take the seat itself. Nothing started.'
CANNOT_TELL = ('Sinter cannot tell which Claude chats run here: a file that says so cannot be read. Nothing started. Close the '
               "Claude chats you do not need and {again}. If that does not help, ask in the coordinator's chat to "
               'hand the seat to a chat that is already open.')
NOT_FIRST = "This id belongs to a chat that is there already, so nothing started. Ask in the coordinator's chat again."
RUN_AGAIN, PRESS_ON_BOARD = 'run the same line again', 'press Start again on the board'
PRESS_AGAIN = f"{PRESS_ON_BOARD}, or run Move the Coordinator's Seat"
NO_PRESS = 'No press of the last minute in VS Code stands behind this line. Nothing started: {again}.'
CHANGED = 'The offer changed at this moment. Nothing started: {again}.'
CANNOT_SEE = ('Sinter cannot see which programs run here, so the new chat could not take the seat. Nothing started. Try your '
              'own terminal, outside any sandbox.')
NO_RECORD = "Sinter could not write its record of the start ({why}). Nothing started: tell whoever set up Sinter."
NO_FOLDER = ('Sinter cannot read the folder where it notes which chats it started{folder}. Until that is put right it starts '
             'no chat for the seat: tell whoever set up Sinter.')
NAME_HELD = "Another chat here is called {name} already. Nothing started: ask in the coordinator's chat again."
STARTING = "Starting {name}, {chat}, to take the coordinator's seat of this project."
NOT_UP = '{name} did not start ({error}). The offer stands: {again} once that is put right.'
NO_CODEX = 'Codex was not found here: install it, then ask again.'
NO_CLAUDE = 'Claude Code was not found here: install it, then ask again.'
WRAPPED = ('The {tool} command here is a script around the program, and Sinter would not know the chat it starts. Install '
           '{tool} {way}, then ask again.')
OTHER_NAME = ('The Codex program here is the file {file}, and Sinter knows a Codex chat again only when that file is called codex. '
              'Install Codex with npm, then ask again.')
CODEX_WAY, CLAUDE_WAY = 'with npm or as its own program', 'as its own program, or its VS Code extension'
OLD_CODEX = 'This Codex cannot start a chat of its own yet: update Codex, then try again.'
NO_HELP = 'Codex did not answer when asked for its options: start it once yourself, then try again.'


class WrongProgram(Refusal):
    """The program found is no Codex or Claude Code whose chat Sinter could know again: another install or version helps."""


# -- the record ------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Start:
    uuid: str
    purpose: str  # one of PURPOSES: what it lets the started chat do, and nothing else
    project: str  # the main tree's real path
    pid: int  # `launch`'s own, as role_identity.Proc has them
    created: int
    program: str  # real paths: codex, or node and codex.js; claude
    script: str  # '' where the program is no script
    made: str
    how: str = TERMINAL  # a record from before says nothing


def _folder() -> Path:
    return high_water.root().with_name(FOLDER)


def _entries(kind: re.Pattern[str] = FILE_NAME) -> list[Path]:
    """The records' files, or the notes'. OSError where the folder is a link or cannot be read."""
    folder = _folder()
    try:
        if is_link(os.lstat(folder)):
            raise OSError(f'{FOLDER} is a link')
        return [path for path in folder.iterdir() if kind.fullmatch(path.name)]
    except FileNotFoundError:
        return []


def _made_tidy() -> Path:
    folder = _folder()
    with contextlib.suppress(FileExistsError):  # a file of that name: _entries refuses it; FileExistsError is the uuid's alone
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    for path in [*_entries(), *_entries(NOTE_NAME)]:
        with contextlib.suppress(OSError):
            if os.lstat(path).st_mtime < time.time() - KEPT_DAYS * 86400:
                path.unlink()
    return folder


def note_press(project: Path, uuid: str, now: datetime) -> None:
    """The newest press counts. The caller proved it (sessions_press)."""
    path = _made_tidy() / (uuid + PRESSED)
    drop_note(uuid)
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', encoding='utf-8') as file:
        json.dump({'project': os.path.realpath(project), 'made': now.strftime(moves.STAMP)}, file)


def drop_note(uuid: str) -> None:
    with contextlib.suppress(OSError):
        (_folder() / (uuid + PRESSED)).unlink()


def take_note(project: Path, uuid: str, now: datetime, again: str = PRESS_ON_BOARD) -> None:
    """Uses up the note of the press behind `launch --pressed`; a Refusal where there is none of now and of this project."""
    try:
        path = _folder() / (uuid + PRESSED)
        taken = path.with_suffix(TAKEN)
        os.replace(path, taken)  # of two launches one gets it
        is_plain = not is_link(os.lstat(taken))
        said = json.loads(taken.read_text(encoding='utf-8')) if is_plain else {}
        taken.unlink()
        age = now - datetime.strptime(said['made'], moves.STAMP)
        if timedelta(seconds=-1) < age <= timedelta(seconds=PRESS_SECONDS) and _same(said['project'], os.path.realpath(project)):
            return
    except (OSError, KeyError, TypeError, ValueError):
        pass
    raise Refusal(NO_PRESS.format(again=again))


def write(start: Start) -> None:
    """A uuid starts once: FileExistsError for one that was written, used or not."""
    folder = _made_tidy()
    path = folder / (start.uuid + OPENED)
    if os.path.lexists(path.with_suffix(USED)):
        raise FileExistsError(path)
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', encoding='utf-8') as file:
        json.dump(dataclasses.asdict(start), file)


def drop(uuid: str) -> None:
    """A start that brought up no program: it does not count."""
    with contextlib.suppress(FileNotFoundError):
        (_folder() / (uuid + OPENED)).unlink()


def use(start: Start) -> bool:
    """Once: False where another call had it."""
    path = _folder() / (start.uuid + OPENED)
    try:
        os.rename(path, path.with_suffix(USED))
    except OSError:
        return False
    return True


def was_used(uuid: str) -> bool:
    try:
        return os.path.lexists(_folder() / (uuid + USED))
    except OSError:  # an account without a home folder
        return False


def _read(path: Path, project: str | Path) -> Start | None:
    try:
        if is_link(os.lstat(path)):
            return None
        start = Start(**json.loads(path.read_text(encoding='utf-8')))
        datetime.strptime(start.made, moves.STAMP)
        texts = (start.uuid, start.purpose, start.project, start.program, start.script, start.how)
        is_whole = all(isinstance(text, str) for text in texts) and type(start.pid) is int and type(start.created) is int
        return start if (is_whole and start.uuid == path.stem and start.purpose in PURPOSES
                         and _same(start.project, os.path.realpath(project))) else None
    except (OSError, TypeError, ValueError):
        return None


def questions_left(project: Path, now: datetime) -> int | None:
    """How often VS Code still asks today; None: the folder cannot be read, and `launch` starts nothing either. It counts
    chats that were started, used or not; a stamp ahead of the clock counts. No bound on what writes offers: each new one
    can bring up a question while this is above 0."""
    try:
        starts = [start for path in _entries() if (start := _read(path, project)) is not None and start.purpose == 'seat']
    except OSError:
        return None
    recent = {start.uuid for start in starts if datetime.strptime(start.made, moves.STAMP) > now - timedelta(days=1)}
    return max(0, SEAT_STARTS_PER_DAY - len(recent))


def no_folder() -> str:
    try:
        folder = f', {_folder()}'
    except OSError:  # an account without a home folder: there is none to name
        folder = ''
    return NO_FOLDER.format(folder=folder)


# -- whose program stands above --------------------------------------------------------------------------------------

def _windows_program_file(pid: int) -> str:
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                  ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        raise OSError(f'process {pid} cannot be opened')
    try:
        size = wintypes.DWORD(1 << 15)
        text = ctypes.create_unicode_buffer(size.value)
        if not kernel.QueryFullProcessImageNameW(handle, 0, text, ctypes.byref(size)) or not text.value:
            raise OSError(f'process {pid} names no program file')
        return text.value
    finally:
        kernel.CloseHandle(handle)


def program_file(pid: int) -> str:
    """The file a process runs, from the system: never its name, which whoever starts it can choose."""
    if sys.platform == 'win32':
        return _windows_program_file(pid)
    if sys.platform.startswith('linux'):
        return os.readlink(identity.PROC_ROOT / str(pid) / 'exe')
    return identity._macos_exe_path(pid)


def _real(path: str) -> str:
    return os.path.realpath(path, strict=True)


def _same(one: str, other: str) -> bool:
    return os.path.normcase(one) == os.path.normcase(other)


def _runs(process: identity.Proc, *files: str) -> bool:
    found = _real(program_file(process.pid))
    return any(_same(found, file) for file in files)


def started_above(walk: list[identity.Proc] | None, purpose: str, project: Path) -> Start | None:
    """The unused record of the `launch` that started the Codex chat this process serves: Sinter's Pythons, one codex, the
    node between only where `launch` started one, then `launch` itself. Nothing else may stand between."""
    return _found(walk, purpose, project, _is_codex_of)


def started_claude_above(walk: list[identity.Proc] | None, project: Path) -> Start | None:
    """The same for a command of a started Claude chat: the nearest claude stands directly under `launch`."""
    return _found(walk, 'seat', project, _is_claude_of)


def _found(walk: list[identity.Proc] | None, purpose: str, project: Path,
           is_of: Callable[[list[identity.Proc], Start], bool]) -> Start | None:
    try:
        starts = [start for path in _entries() if path.suffix == OPENED
                  and (start := _read(path, project)) is not None and start.purpose == purpose]
        found = next((start for start in starts if walk and is_of(walk, start)), None)
        # A number can go to another program between the list and the look at its file: the same list again, or nothing
        return found if found is not None and walk and identity.read_walk(walk[0].pid) == walk else None
    except (OSError, ValueError, AttributeError):  # AttributeError: a system without the call that names the file
        return None


def _is_launch(process: identity.Proc, start: Start) -> bool:
    return (process.pid, process.created) == (start.pid, start.created)


def own_pythons(pid: int) -> list[str]:
    """The Python that process `pid` runs, this one's launcher and the program behind it."""
    files = [_real(program_file(pid))]
    for name in (sys.executable, getattr(sys, '_base_executable', sys.executable)):
        with contextlib.suppress(OSError):  # the Store's link to its Python cannot be followed
            files.append(_real(name))
    return files


def _is_codex_of(walk: list[identity.Proc], start: Start) -> bool:
    own = own_pythons(walk[0].pid)
    at = 0
    while at < len(walk) and _runs(walk[at], *own):
        at += 1
    above = walk[at:]
    if not at or len(above) < 2 or identity._short_name(above[0].name) != 'codex' or above[0].pid == 1:
        return False
    if not start.script:
        return _runs(above[0], start.program) and _is_launch(above[1], start)
    folder = _package(start.script)
    return (len(above) > 2 and folder is not None and _is_node_of(above[1], start) and _is_launch(above[2], start)
            and Path(os.path.normcase(folder)) in Path(os.path.normcase(_real(program_file(above[0].pid)))).parents)


def _package(script: str) -> Path | None:
    return next((folder for folder in Path(script).parents if folder.name == PACKAGE), None)


def _is_node_of(process: identity.Proc, start: Start) -> bool:
    if not _runs(process, start.program):  # never its name: on Linux a node may give its main thread another one
        return False
    arguments = process.arguments
    if arguments is None and sys.platform.startswith('linux'):
        arguments = identity._linux_arguments(identity.PROC_ROOT / str(process.pid))
    if arguments is None:  # macOS joins them: the whole line, or nothing
        return process.command == ' '.join([start.program, start.script, NO_DAEMON, _text_given(start)])
    script = identity._node_script(arguments)
    return script is not None and _same(script, start.script)


def _text_given(start: Start) -> str:
    if start.purpose == 'seat':
        return CODEX_TEXT
    from sessions_offer_outside import first_message  # call time: it loads the listing
    return first_message(Path(start.project), start.uuid)


def _is_claude_of(walk: list[identity.Proc], start: Start) -> bool:
    nearest = identity.harness_row(walk)
    if nearest is None or identity._short_name(nearest.name) != 'claude' or nearest.claude_unproven or start.script:
        return False
    above = walk[walk.index(nearest) + 1:]
    return bool(above) and _is_launch(above[0], start) and _runs(nearest, start.program)


# -- the program to start --------------------------------------------------------------------------------------------

def _help(argv: list[str], env: Mapping[str, str]) -> str | None:
    try:
        ran = subprocess.run([*argv, '--help'], capture_output=True, stdin=subprocess.DEVNULL, timeout=HELP_SECONDS,
                             env=dict(env), creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except (OSError, subprocess.SubprocessError):
        return None
    return (ran.stdout + ran.stderr).decode('utf-8', 'replace') if ran.returncode == 0 else None


def _is_program(path: str, name: str) -> bool:
    """The program itself by its own file name, the one the chain is read by; no script around it."""
    return identity._short_name(path) == name and not _is_script(path)


def _is_script(path: str) -> bool:
    with open(path, 'rb') as file:
        return file.read(2) in (b'#!', b'')


def program(harness: str, env: Mapping[str, str], help_of: Callable[[list[str], Mapping[str, str]], str | None] | None = None
            ) -> list[str]:
    """[program] or [node, codex.js], by real path. A Refusal says what to do where `launch` would start a chat that Sinter
    could not know again."""
    import sessions_msg_ring  # call time, both: they load what finds programs
    import sessions_usage_probe
    is_claude = harness == CLAUDE
    if is_claude:
        claude = sessions_usage_probe.claude_program(env)
        argv = [str(claude)] if claude is not None else None
    else:
        argv = sessions_msg_ring.codex_program()
    if not argv:
        raise Refusal(NO_CLAUDE if is_claude else NO_CODEX)
    wrapped = WrongProgram(WRAPPED.format(tool='Claude Code' if is_claude else 'Codex',
                                          way=CLAUDE_WAY if is_claude else CODEX_WAY))
    try:
        real = [_real(part) for part in argv]
        if not is_claude and len(real) == 1 and real[0].endswith('.js'):  # npm's link off Windows
            node = sessions_msg_ring.find_program('node')
            if node is None:
                raise wrapped
            real.insert(0, _real(node))
        if is_claude and identity.CLAUDE_EXE.search(real[0]):  # its installer's link leads to `claude/versions/1.2.3`
            name = identity._short_name(real[0])
        else:
            name = 'claude' if is_claude else 'node' if len(real) == 2 else 'codex'
        if not _is_program(real[0], name):
            is_renamed = not is_claude and len(real) == 1 and not _is_script(real[0])
            raise WrongProgram(OTHER_NAME.format(file=Path(real[0]).name)) if is_renamed else wrapped
    except OSError:
        raise wrapped from None
    if len(real) == 2 and _package(real[1]) is None:
        raise wrapped
    if not is_claude:
        said = (help_of or _help)(real, env)
        if said is None:
            raise Refusal(NO_HELP)
        if NO_DAEMON not in said:
            raise WrongProgram(OLD_CODEX)
    return real


def first_text(harness: str) -> str:
    """Constants alone, and no order to obey a message: others write those."""
    if harness != CLAUDE:
        return CODEX_TEXT
    from sessions_offer import _script_line  # call time: it loads the listing. Reads alike in bash and PowerShell
    return CLAUDE_TEXT.format(register=_script_line(f'register --note "{NOTE}"'), claim=_script_line('role claim coordinator'),
                              inbox=_script_line('msg inbox'))


# -- the question ----------------------------------------------------------------------------------------------------

def chat_name(uuid: str, length: int = 4) -> str:
    """Neutral: it stays with the chat after the seat has moved on."""
    return f'chat {uuid[:length]}'


def offered(conn: store.Connection, root: Path, records: list[Record] | None, now: datetime) -> list[dict[str, Any]]:
    """The start as one more entry of `offer --json`; none while the chat it was offered to may still come. `records`: every
    chat's (Caller.every_record)."""
    move = moves.open_move(conn, now)
    if move is None or not move.start_uuid or move.started or move.harness not in moves.NEW_CHATS:
        return []
    if move.by in moves.BY_USER and now < moves._moment(move.made) + timedelta(seconds=PRESS_SECONDS):
        return []
    project = identity.project_main(conn.path)
    if not _is_due(conn, root, move, records, now) or not questions_left(project, now):
        return []
    return [entry(conn, project, move)]


def entry(conn: store.Connection, project: Path, move: moves.Move) -> dict[str, Any]:
    """`seat`: tells VS Code, before it starts this one, that the press has to be written down."""
    holder = _holder_named(conn, project, move)
    why = WHY_INSTEAD.format(asked=move.to, holder=holder) if move.to else WHY.format(holder=holder)
    kind = {'model': 'opus'} if move.harness == CLAUDE else {'model': None, 'harness': 'Codex', 'adds': ''}
    return {'uuid': move.start_uuid, 'name': chat_name(move.start_uuid), 'why': why, **kind,
            'config': str(move.start['config']), 'by': COORDINATOR, 'at': move.made, 'seat': True}


def _is_due(conn: store.Connection, root: Path, move: moves.Move, records: list[Record] | None, now: datetime) -> bool:
    if not move.to:
        return True
    if move.harness != CLAUDE:
        return now >= moves._moment(move.made) + timedelta(seconds=SEAT_START_ASK_SECONDS)
    from sessions_role_seat import claude_chat_open  # call time, both: they sit above this part
    from sessions_transcript import find_transcript
    conversation = store.conversation_of(conn, int(move.to))
    return (claude_chat_open(conn, move.to, records) is False
            and (conversation is None or find_transcript(root, conversation) is None))


def _holder_named(conn: store.Connection, project: Path, move: moves.Move) -> str:
    """`<id> ("<label>")`: the label, a chat's own words, last and quoted; none where it holds a private name."""
    from sessions_role_private import Shown  # call time: it loads the directory
    chat, harness = moves.former_holder(conn, move), CLAUDE
    if chat is None:
        return moves.NOBODY
    member = roles.member(conn, COORDINATOR, chat)
    if member is not None and member.harness != CLAUDE:
        chat, harness = member.chat_member or chat, member.harness
    label = QUOTES.sub("'", note_text.one_line(moves._label(conn, chat, harness)))
    if not label or Shown(conn, project, project, needs_list=False).holds(label):
        return chat
    return f'{chat} ("{label if len(label) <= LABEL_MAX else label[:LABEL_MAX - 1] + "…"}")'


# -- the press -------------------------------------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def start_seat(root: Path, env: Mapping[str, str], project: Path, uuid: str, now: datetime, pressed: bool,
               popen: Callable[..., Any] = subprocess.Popen, state_of: Callable[[int, int | None], State] = process_state,
               clock: Callable[[], datetime] = _now, proved: bool = False) -> int | None:
    """`launch` of the seat's own start: the new chat as this terminal's program, until it ends; its exit code. None: the id
    is no such start, or `launch` resumes its chat. SEAT_STARTS_PER_DAY does not bind it. `proved`: the line says that VS Code
    proved the press, whose note is taken before the first write."""
    again = PRESS_AGAIN if proved else RUN_AGAIN
    import sessions_launch as launching  # call time, all: they load the listing
    import sessions_offer_outside as outside
    import sessions_offer_start as starting
    from sessions_directory import _terminal_only, find_caller
    from sessions_msg_store import msg_root
    from sessions_transcript import find_transcript
    uuid = uuid.strip().lower()
    with _reading(project) as conn:
        move = moves.newest(conn) if conn is not None else None
    if move is None or not move.start_uuid or move.start_uuid != uuid:
        return None
    name = chat_name(uuid)
    has_transcript = find_transcript(root, uuid) is not None
    if move.started and move.harness == CLAUDE and has_transcript:  # pressed or not: only its opened row lets `launch` resume it
        return None
    if not pressed:
        raise Refusal(ONLY_A_PRESS.format(name=name))
    _terminal_only(env)
    main = msg_root(project)
    if not _same(os.path.realpath(main), os.path.realpath(project)):
        raise Refusal(IN_MAIN.format(main=main))
    starting.refuse_other_account(name, str(move.start['config']), env)
    if move.started:
        raise Refusal(STARTED_AT.format(name=name, time=moves.clock(move.started)))
    state = launching.conversation_state(root, env, uuid, state_of)
    if has_transcript or state == launching.RUNNING:
        raise Refusal(NOT_FIRST)
    if move.harness == CLAUDE and state != launching.NOT_RUNNING:  # Codex starts no conversation of that id
        raise Refusal(CANNOT_TELL.format(again=again))
    unmarked = outside.unmarked_environment(env)
    argv = program(move.harness, unmarked)
    walk = identity.read_walk()
    if not walk:
        raise Refusal(CANNOT_SEE)
    record = Start(uuid, 'seat', os.path.realpath(project), walk[0].pid, walk[0].created, argv[0],
                   argv[1] if len(argv) == 2 else '', now.strftime(moves.STAMP),
                   moves.PRESS if proved else TERMINAL)
    text = first_text(move.harness)
    if move.harness == CLAUDE:
        argv = launching._claude_argv(argv[0], name, uuid, launching.DEFAULT_MODEL, text, resume=False)
    else:
        argv = [*argv, NO_DAEMON, text]
    records = find_caller(root, env, need_records=False).every_record
    running, is_unsure = starting.names_running(root, env, now, state_of) if move.harness == CLAUDE else ({}, False)
    key, is_written = None, False
    if proved:
        take_note(project, uuid, now, again)
    try:
        with _writing(project) as conn:
            if moves.newest(conn) != move:
                raise Refusal(CHANGED.format(again=again))
            if moves.open_move(conn, now) is None:
                raise Refusal(IS_OVER.format(name=name, why=moves.why_over(conn, move, now) or moves.MOVED_ON))
            if not _is_due(conn, root, move, records, now):
                raise Refusal(NOT_DUE.format(name=moves.chat_shown(conn, project, move.to, move.harness)))
            if store.key_of(conn, uuid) is not None:
                raise Refusal(NOT_FIRST)
            try:
                drop(uuid)  # of a `launch` killed before its row was saved: that row says it never started
                write(record)
            except FileExistsError:
                raise Refusal(NOT_FIRST) from None
            except OSError as error:
                raise Refusal(NO_RECORD.format(why=type(error).__name__)) from error
            is_written = True  # the record first: alone it opens nothing, and the row says it is there
            started = moves.press(conn, move, now)
            if move.harness == CLAUDE:
                key = _opening(conn, project, uuid, name, env, now, running, is_unsure)
    except BaseException:
        if is_written:
            with contextlib.suppress(OSError):  # the refusal's own words come first; alone the record opens nothing
                drop(uuid)
        raise
    came_up: list[Any] = []

    def start(*args: Any, **options: Any) -> Any:
        came_up.append(popen(*args, **options))
        return came_up[0]
    try:
        print(STARTING.format(name=name, chat=moves.NEW_CHAT.format(tool=move.harness.capitalize())), flush=True)
        return launching.run_here(argv, project, unmarked, start)
    except OSError as error:
        if came_up:
            raise
        print(NOT_UP.format(name=name, error=error, again=again))
        return 1
    finally:
        if came_up:
            with contextlib.suppress(store.StoreError), _writing(project) as conn:
                moves.end_started(conn, uuid, clock())
        else:
            _undo(project, uuid, started, move, key)


def _opening(conn: store.Connection, project: Path, uuid: str, name: str, env: Mapping[str, str], now: datetime,
             running: Mapping[str, str | None], is_unsure: bool) -> int:
    import sessions_offer_start as starting  # call time, both: as above
    import sessions_opened_store as opened
    from sessions_base import _stamp
    from sessions_launch import DEFAULT_MODEL
    if any((held or '').casefold() == name for held in running.values()):
        raise Refusal(NAME_HELD.format(name=name))
    try:
        return opened.record_opening(conn, uuid, name, None, starting.start_route(project, uuid, name, env), DEFAULT_MODEL,
                                     _stamp(now), running.keys(), unsure=is_unsure, cwd=str(project))
    except opened.NameTaken:
        raise Refusal(NAME_HELD.format(name=name)) from None


def _undo(project: Path, uuid: str, started: moves.Move, before: moves.Move, key: int | None) -> None:
    """No program came up: the user can press again at once."""
    from sessions_opened_store import delete_opening
    with _writing(project) as conn:
        moves.unpress(conn, started, before)
        if key is not None:
            delete_opening(conn, key)
    with contextlib.suppress(OSError):  # last: a record that stays opens nothing once `launch` has ended
        drop(uuid)
