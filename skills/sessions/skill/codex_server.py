"""Sinter's tool for a Codex chat: an MCP server over stdio that Codex starts itself (`run.py server`), outside its
sandbox, with the user's rights. It takes only a call the table holds, from the chat Codex names in `_meta`, in a set-up
project whose store is that project's own, and hands it to one child process (`run.py server-child`). Whatever cannot
be told is refused. The chat's thread id goes nowhere but into its hash."""
from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import IO

os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')  # Windows: a git.exe a chat left in the project never runs

import role_identity as identity  # noqa: E402 -- after the line above
import sessions_msg_members as members  # noqa: E402
from codex_server_table import checked, Entry, tools, unsure  # noqa: E402
from sessions_base import _one_line, AGREEMENT, DATABASE, FILES_DIR, NO_WINDOW, own_root, Refusal  # noqa: E402
from sessions_codex_gate import CODEX_ENV  # noqa: E402
from sessions_files import project_root  # noqa: E402
from sessions_pi_job import kill_tree  # noqa: E402
from sessions_setup_agents import COMMAND, is_set_up, NOT_SET_UP  # noqa: E402

FRAME_MAX = 1 << 20  # bytes of one message from Codex
ANSWER_MAX = 1 << 19  # bytes of the child's whole answer: 64 KiB of text, every character escaped
CHILD_SECONDS = 60
END_SECONDS = 10
PROTOCOLS = ('2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25')  # the newest last
CALLER_MARKS = (*CODEX_ENV, 'CODEX_TOOL_CALL_ID')  # in a chat's own shell; never where Codex starts a server
# GIT_*: no program a repository's own config names runs with a git started here
GIT_SETTINGS = {'GIT_CONFIG_COUNT': '2', 'GIT_CONFIG_KEY_0': 'core.fsmonitor', 'GIT_CONFIG_VALUE_0': 'false',
                'GIT_CONFIG_KEY_1': 'core.hooksPath', 'GIT_CONFIG_VALUE_1': os.devnull}
CHILD_ENVIRONMENT = frozenset({
    'PATH', 'PATHEXT', 'SYSTEMROOT', 'COMSPEC', 'HOME', 'USERPROFILE', 'TEMP', 'TMP', 'TMPDIR', 'APPDATA',
    'LOCALAPPDATA', 'LANG', 'LC_ALL', 'CODEX_HOME', 'CLAUDE_CONFIG_DIR'})
_PYTHON = re.compile(r'python[0-9.]*w?|pyw?')  # a venv's launcher and the Python launcher stand between
_CODEX = re.compile(r'codex')  # the program itself, none of its helpers
_THREAD = re.compile(r'[A-Za-z0-9_-]{1,128}')
PARSE, REQUEST, METHOD, PARAMETERS = -32700, -32600, -32601, -32602  # JSON-RPC's error codes

NO_CHAT = 'Refused: Codex did not say which chat calls.'
SUBAGENT = 'Refused: a sub-agent cannot use this tool; its chat can.'
GIT_FAILED = 'Refused: git cannot tell which project this folder belongs to.'
NOT_ITS_TREE = "Refused: this folder's .git names another project, which does not list this folder as its worktree."
OTHER_STORE = "Refused: this project's {name} is a link to a place that is not this project's own."
NOT_STARTED = "Sinter's tool could not start: {why}."
TOO_LONG = "Sinter's tool took over {seconds:g} s and was ended."
TOO_MUCH = "Sinter's tool answered more than it may and was ended."
NO_ANSWER = ("Sinter's tool ended without an answer. If this repeats, Sinter was changed or removed: start a new "
             'chat.')


@dataclass(frozen=True)
class Request:
    """One checked call. `folder`: the chat's own tree; `project`: its main tree."""
    thread_hash: str
    entry: Entry
    options: Mapping[str, str | bool]
    project: Path
    folder: Path


@dataclass(frozen=True)
class Answer:
    text: str
    refused: bool


# -- may it serve ------------------------------------------------------------------------------------------------------

def caller_mark(env: Mapping[str, str]) -> str | None:
    """The first of a Codex chat's own shell variables in `env`, an empty one too."""
    held = {name.upper() for name in env}
    return next((name for name in CALLER_MARKS if name in held), None)


def start_problem(env: Mapping[str, str], walk: list[identity.Proc] | None) -> str | None:
    """Why this process may not serve; None: Codex started it itself. Stops an accidental start from a chat's shell; no
    boundary: what runs beside Codex with the user's rights needs no server."""
    mark = caller_mark(env)
    if mark is not None:
        return f'its environment holds {mark}, as in a chat\'s shell'
    if not walk:
        return 'the programs above it cannot be read'
    above = (identity._short_name(process.name) for process in walk[1:])
    parent = next((name for name in above if _PYTHON.fullmatch(name) is None), None)
    if parent is None or not parent.startswith('codex'):
        return f'it was started by {_one_line(parent) if parent else "no program that still runs"}, not by Codex'
    return None


def is_codex_above(walk: list[identity.Proc] | None) -> bool:
    """Whether `codex` itself, by its exact name, stands directly above this Python and its launchers. Its helper programs
    run what a chat types, and in a sandbox's own list of processes codex is the first one: neither counts."""
    for at, process in enumerate(walk or ()):
        name = identity._short_name(process.name)
        if _PYTHON.fullmatch(name) is None:
            return at > 0 and _CODEX.fullmatch(name) is not None and process.pid != 1
    return False


# -- which project -----------------------------------------------------------------------------------------------------

def _same(one: str | Path, other: str | Path) -> bool:
    return os.path.normcase(os.path.realpath(one)) == os.path.normcase(os.path.realpath(other))


def _lists_worktree(main: Path, top: Path) -> bool:
    """`top` is a linked worktree `main`'s repository knows: `.git` is text a chat can write, the entry it must point to
    names the folder back and lies in the main tree."""
    link = top / '.git'
    if link.is_symlink() or not link.is_file():
        return False
    word, _, named = link.read_text(encoding='utf-8').strip().partition(' ')
    entry = Path(os.path.realpath(top / named))
    if (word != 'gitdir:' or not named or entry.parent.name != 'worktrees' or len(entry.parents) < 3
            or not _same(entry.parents[2], main)):
        return False
    return _same(entry / (entry / 'gitdir').read_text(encoding='utf-8').strip(), link)


def trees(folder: Path) -> tuple[Path, Path]:
    """(main tree, the tree `folder` is in); a Refusal where git cannot tell, or the two do not name each other."""
    top = project_root(folder)
    try:
        database = identity.project_db(top)
        if database is None:
            if os.path.lexists(top / '.git'):  # git says no repository, the folder says one: broken
                raise Refusal(GIT_FAILED)
            return Path(os.path.realpath(top)), top  # resolved, as git's answer: the child holds the store to it
        main = identity.project_main(database)
        if not _same(main, top) and not _lists_worktree(main, top):
            raise Refusal(NOT_ITS_TREE)
    except (identity.ProjectUnknown, OSError, ValueError) as error:
        raise Refusal(GIT_FAILED) from error
    return main, top


def own_place(main: str, folder: str) -> bool:
    """Whether `folder` is where setup leaves `main`'s state folder (both resolved): in its usual place, or
    (`setup --state-dir`) inside the project, outside any .claude, in no project of its own."""
    root, place = os.path.normcase(main), Path(os.path.normcase(folder))
    if place == Path(os.path.normcase(Path(root) / FILES_DIR)):
        return True
    if Path(root) not in place.parents or '.claude' in place.relative_to(root).parts:
        return False
    between = list(place.parents)[:len(place.relative_to(root).parts) - 1]
    return not any(os.path.lexists(each / '.git') or (each / AGREEMENT).exists() for each in (place, *between))


def linked_file(folder: str) -> str | None:
    """The refusal for a store file in `folder` that is a link, or no plain file; one that is absent is none."""
    for ending in ('', '-wal', '-shm', '-journal'):
        name = DATABASE.name + ending
        try:
            found = os.lstat(os.path.join(folder, name))
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(found.st_mode) or found.st_nlink > 1:  # a hard link may be another project's file
            return OTHER_STORE.format(name=name)
    return None


def store_problem(main: Path) -> str | None:
    """Why `main`'s store may not be opened: its folder or file leads to a place that is not its own. A chat can
    write in its project: the child asks again, of the file it holds (codex_server_store)."""
    try:
        folder = os.path.realpath(main / FILES_DIR)
        if not os.path.isdir(folder) or not own_place(os.path.realpath(main), folder):
            return OTHER_STORE.format(name=FILES_DIR.as_posix())
        return linked_file(folder)
    except (OSError, ValueError):
        return OTHER_STORE.format(name=FILES_DIR.as_posix())


def _project(cwd: Path) -> tuple[Path, Path]:
    main, top = trees(cwd)
    if not is_set_up(main):
        python = 'python' if sys.platform == 'win32' else 'python3'
        named = own_root(Path.home()) is not None or (main / AGREEMENT).is_file()
        raise Refusal(NOT_SET_UP.format(folder=_one_line(str(main)), command=python + COMMAND.removeprefix('python')
                                        + ('' if named else ' --user "<your name>"')))
    problem = store_problem(main)
    if problem is not None:
        raise Refusal(problem)
    return main, top


# -- one call ----------------------------------------------------------------------------------------------------------

def _thread(meta: object) -> str:
    """The calling chat's thread id, as Codex names it with each call; a sub-agent carries its chat's session id."""
    if not isinstance(meta, dict):
        raise Refusal(NO_CHAT)
    thread, turn = meta.get('threadId'), meta.get('x-codex-turn-metadata')
    if not isinstance(thread, str) or _THREAD.fullmatch(thread) is None:
        raise Refusal(NO_CHAT)
    sources = [each.get('thread_source') for each in (meta, turn) if isinstance(each, dict)]
    if meta.get('sessionId') != thread or 'subagent' in sources:
        raise Refusal(SUBAGENT if isinstance(meta.get('sessionId'), str) else NO_CHAT)
    return thread


def _call(params: Mapping[str, object], cwd: Path, start: Callable[[Request], Answer]) -> Answer:
    try:
        thread_hash = members._sha(_thread(params.get('_meta')))
        given = params.get('arguments')
        known = isinstance(given, dict) and given.keys() <= {'verb', 'options'}
        verb, options = (given.get('verb'), given.get('options')) if isinstance(given, dict) and known else (None, None)
        entry, options = checked(params.get('name'), verb, options)
        main, top = _project(cwd)
        return start(Request(thread_hash, entry, options, main, top))
    except Refusal as refusal:
        return Answer(str(refusal), True)
    except Exception as error:  # its text may hold what the chat sent
        return Answer(f'Refused: {type(error).__name__}.', True)


# -- the child ---------------------------------------------------------------------------------------------------------

def child_environment(env: Mapping[str, str]) -> dict[str, str]:
    kept = {name: value for name, value in env.items()
            if (name.upper() if os.name == 'nt' else name) in CHILD_ENVIRONMENT}
    return {**kept, **GIT_SETTINGS, 'NoDefaultCurrentDirectoryInExePath': '1'}


def _feed(stream: IO[bytes], body: bytes) -> None:
    with contextlib.suppress(OSError), stream:  # a child that ended without reading
        stream.write(body)


def _end(process: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        kill_tree(process.pid)
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        process.kill()
        process.wait(END_SECONDS)


def _said(raw: bytes) -> Answer | None:
    try:
        found = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(found, dict) or not isinstance(found.get('text'), str) or not isinstance(found.get('refused'), bool):
        return None
    return Answer(found['text'], found['refused'])


def run_child(command: list[str], env: Mapping[str, str], request: Request, seconds: float = CHILD_SECONDS) -> Answer:
    """One call in a process of its own, no console; past `seconds` or ANSWER_MAX its whole tree is ended."""
    body = json.dumps({'thread_hash': request.thread_hash, 'tool': request.entry.tool, 'verb': request.entry.verb,
                       'options': dict(request.options), 'project': str(request.project),
                       'folder': str(request.folder)}).encode()
    look = unsure(request.entry, request.options)
    try:
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=request.project,
            env=child_environment(env), creationflags=NO_WINDOW if sys.platform == 'win32' else 0,
            start_new_session=sys.platform != 'win32')
    except (OSError, ValueError) as error:
        return Answer(NOT_STARTED.format(why=type(error).__name__), True)
    assert process.stdin is not None and process.stdout is not None
    output, got = process.stdout, []
    end = time.monotonic() + seconds
    threading.Thread(target=_feed, args=(process.stdin, body), daemon=True).start()
    reader = threading.Thread(target=lambda: got.append(output.read(ANSWER_MAX + 1)), daemon=True)
    reader.start()
    reader.join(seconds)
    late, much = reader.is_alive(), bool(got) and len(got[0]) > ANSWER_MAX
    if not late and not much:
        try:
            process.wait(max(0.1, end - time.monotonic()))
        except subprocess.TimeoutExpired:
            late = True
    if late or much:
        _end(process)
        reader.join(END_SECONDS)
    if not reader.is_alive():  # closing under a read would wait for it
        output.close()
    if late or much:
        return Answer((TOO_LONG.format(seconds=seconds) if late else TOO_MUCH) + look, True)
    return _said(got[0] if got else b'') or Answer(NO_ANSWER + look, True)


# -- the loop ----------------------------------------------------------------------------------------------------------

def frames(stream: IO[bytes]) -> Iterator[bytes]:
    """The lines of `stream`. Of one past FRAME_MAX only its start, the rest read away in pieces; one without an end is
    dropped: who sent it is gone."""
    while line := stream.readline(FRAME_MAX + 1):
        piece = line
        while not piece.endswith(b'\n'):
            piece = stream.readline(FRAME_MAX)
            if not piece:
                return
        yield line


def _error(number: object, code: int, text: str) -> dict[str, object]:
    return {'jsonrpc': '2.0', 'id': number, 'error': {'code': code, 'message': text}}


def _message(line: bytes) -> dict[str, object]:
    """The message `line` holds; {'error': ...} as the answer when it holds none."""
    if len(line) > FRAME_MAX:
        return _error(None, REQUEST, f'a message is at most {FRAME_MAX} bytes')
    try:
        message = json.loads(line)
    except (ValueError, RecursionError):
        return _error(None, PARSE, 'no JSON')
    number = message.get('id') if isinstance(message, dict) else None
    if not isinstance(message, dict) or isinstance(number, bool) or not isinstance(number, (str, int, type(None))) or (
            'method' in message and not isinstance(message['method'], str)):
        return _error(None, REQUEST, 'no JSON-RPC request')
    return {'request': message}


def serve(lines: Iterable[bytes], write: Callable[[bytes], None], start: Callable[[Request], Answer],
          env: Mapping[str, str], cwd: Path, *,
          walk: Callable[[], list[identity.Proc] | None] = identity.read_walk) -> int:
    """Answers each of `lines` in turn until they end (0), or refuses to serve at all (2). `start` runs one checked
    call; `cwd` is the chat's folder; `walk` this process's chain upward."""
    problem = start_problem(env, walk())
    if problem is not None:
        print(f"Sinter's tool is started by Codex itself, never by hand: {problem}.", file=sys.stderr)
        return 2
    begun = False
    for line in lines:
        if not line.strip():
            continue
        found = _message(line)
        request = found.get('request')
        if not isinstance(request, dict):
            reply = found
        elif 'method' not in request or 'id' not in request:  # an answer, or a notification: nothing is due
            continue
        else:
            reply = _reply(request, begun, cwd, start)
            begun = begun or (request['method'] == 'initialize' and 'result' in reply)
        try:
            write(json.dumps(reply).encode() + b'\n')
        except (OSError, ValueError):  # Codex is gone
            return 0
    return 0


def _reply(request: Mapping[str, object], begun: bool, cwd: Path,
           start: Callable[[Request], Answer]) -> dict[str, object]:
    number, method = request['id'], request['method']
    params = {} if request.get('params') is None else request['params']
    if method not in ('initialize', 'ping', 'tools/list', 'tools/call'):
        return _error(number, METHOD, 'unknown method')
    if not isinstance(params, dict):
        return _error(number, PARAMETERS, 'params is no object')
    result: dict[str, object] = {}
    if method == 'initialize':
        asked = params.get('protocolVersion')
        result = {'protocolVersion': asked if asked in PROTOCOLS else PROTOCOLS[-1], 'capabilities': {'tools': {}},
                  'serverInfo': {'name': 'sinter', 'version': '1'}}
    elif method != 'ping' and not begun:
        return _error(number, REQUEST, 'initialize comes first')
    elif method == 'tools/list':
        result = {'tools': tools()}
    elif method == 'tools/call':
        answer = _call(params, cwd, start)
        result = {'content': [{'type': 'text', 'text': answer.text}], 'isError': answer.refused}
    return {'jsonrpc': '2.0', 'id': number, 'result': result}


def main(arguments: list[str]) -> int:
    """`arguments`: the run.py that started this one, which starts each child too: it finds Sinter's folder anew."""
    if len(arguments) != 1 or not os.path.isabs(arguments[0]):
        print("Sinter's tool is started by Codex itself, never by hand.", file=sys.stderr)
        return 2
    for name in [name for name in os.environ if name.upper().startswith('GIT_')]:
        del os.environ[name]  # one could name another repository
    os.environ.update(GIT_SETTINGS)
    output = sys.stdout.buffer
    sys.stdout = sys.stderr  # a stray print never lands between the answers

    def write(data: bytes) -> None:
        output.write(data)
        output.flush()
    start = functools.partial(run_child, [sys.executable, '-I', arguments[0], 'server-child'], os.environ)
    cwd = Path.cwd()
    try:
        return serve(frames(sys.stdin.buffer), write, start, os.environ, cwd)
    except (KeyboardInterrupt, OSError):  # the pipe broke
        return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
