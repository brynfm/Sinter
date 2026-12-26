"""Graphify boundary: the child's environment, the argument allowlist, the child run and its retries."""
from __future__ import annotations

import contextlib
import functools
import hashlib
import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

import git_start

HERE = Path(__file__).resolve().parent
LOCK_FILE = HERE / 'graphify.lock'  # the pin: its `graphifyy==<version>` line names the venv folder
STATE_ENV = 'SINTER_GRAPH_STATE'
INSTALL_MARKER = '.sinter-lock-sha256'  # in a venv setup made: sha256 of the graphify.lock it was built from
STATE_NAME = 'sinter'  # the product's local state folder name (%LOCALAPPDATA% on Windows, ~/.local/state elsewhere)

# Child env: only these pass from the caller; FORCED_ENV is set over anything inherited. Ambient model keys or a
# backend switch would send code off the machine (security F1).
ALLOWED_ENV = ('PATH', 'SYSTEMROOT', 'TEMP', 'TMP', 'HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA')
FORCED_ENV = {
    'GRAPHIFY_BACKEND': 'none',
    'GRAPHIFY_NO_AUTO_REFRESH': '1',
    'GRAPHIFY_QUERY_LOG_DISABLE': '1',
    'GRAPHIFY_NO_TIPS': '1',
    'GRAPHIFY_NO_CTA': '1',
    'PYTHONHASHSEED': '0',  # else upstream's `update` starts itself again: a second process a timeout misses
    'NoDefaultCurrentDirectoryInExePath': '1',  # Windows: a bare `rg` or `git` never resolves to the child's cwd
    # Graphify asks git for its file list: nothing the repository's config names starts there either
    **git_start.QUIET,
    'GIT_CONFIG_COUNT': str(len(git_start.OFF)),
    **{f'GIT_CONFIG_{part}_{at}': word for at, setting in enumerate(git_start.OFF)
       for part, word in zip(('KEY', 'VALUE'), setting.split('=', 1))},
}

NAME_LOOKUPS = ('def', 'callers', 'callees', 'tests', 'affected')
FILE_LOOKUPS = ('importers', 'outline')
LOOKUPS = NAME_LOOKUPS + FILE_LOOKUPS
WRAPPER_COMMANDS = ('update', 'status', 'setup', 'remove')  # take no arguments
DEPTH_LOOKUPS = ('callers', 'affected')  # the only flag passed: --depth N
MAX_DEPTH = 10
MAX_ARGUMENT = 200
# Never passed, any subcommand: an explicit --backend beats GRAPHIFY_BACKEND=none; the rest redirect reads or writes.
REFUSED_FLAGS = ('--backend', '--model', '--postgres', '--out', '--graph')
DRIVE = re.compile(r'^[A-Za-z]:')

LOOKUP_TIMEOUT_SECONDS = 60
UPDATE_TIMEOUT_SECONDS = 180
KILL_WAIT_SECONDS = 5  # for the pipes of a killed child: a process of its own that got away may hold them open
RETRIES = 3  # after the first try; Windows replace window (upstream paths.py rename-aside)
RETRY_DELAY_SECONDS = 1
LOAD_FAILURES = ('graph file not found', 'could not load graph')  # upstream terse.load_graph messages
TIMED_OUT, NOT_STARTED = 'timed out', 'could not start'  # stderr of a ChildResult without an exit code
TRACEBACK = 'Traceback (most recent call last)'
sleep = time.sleep  # test seam


class Refused(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class ChildResult:
    code: int | None  # None = no exit code: stderr is TIMED_OUT or NOT_STARTED
    stdout: str
    stderr: str


def state_dir(environ: Mapping[str, str]) -> Path:
    """<state>: SINTER_GRAPH_STATE, else <local state>/sinter/tools/graphify. Checked by state_problem before use."""
    if value := environ.get(STATE_ENV):
        return Path(value)
    if sys.platform == 'win32':
        base = Path(environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
    else:
        base = Path.home() / '.local' / 'state'
    return base / STATE_NAME / 'tools' / 'graphify'


def inside(path: Path, root: Path) -> bool:
    """path is root or below it: as written, with links followed, or under another spelling of root (`\\\\?\\`, a
    share, macOS letter case), which only the disk can tell."""
    for resolve in (os.path.abspath, os.path.realpath):
        inner, outer = os.path.normcase(resolve(path)), os.path.normcase(resolve(root))
        if inner == outer or inner.startswith(outer.rstrip(os.sep) + os.sep):
            return True
        for folder in (Path(resolve(path)), *Path(resolve(path)).parents):
            with contextlib.suppress(OSError):  # not there yet
                if os.path.samefile(folder, root):
                    return True
    return False


def state_problem(state: Path, repositories: list[Path]) -> str | None:
    """A repository must not supply the record, the marker or the Python that lookups trust."""
    if state.is_absolute() and not any(inside(state, root) for root in repositories):
        return None
    return f'code graph unavailable: its state folder ({STATE_ENV}) must be absolute and outside the repository'


def lock_digest() -> str:
    return hashlib.sha256(LOCK_FILE.read_bytes()).hexdigest()


def built_from_lock(venv: Path) -> bool:
    """The venv's marker names this very lock file."""
    try:
        return (venv / INSTALL_MARKER).read_text(encoding='utf-8').strip() == lock_digest()
    except (OSError, ValueError):
        return False


def pinned_version(lock: Path = LOCK_FILE) -> str | None:
    try:
        text = lock.read_text(encoding='utf-8')
    except OSError:
        return None
    found = re.search(r'^graphifyy==([0-9A-Za-z.+-]+)', text, re.MULTILINE)
    return found.group(1) if found else None


def venv_python(venv: Path) -> Path:
    return venv / 'Scripts' / 'python.exe' if os.name == 'nt' else venv / 'bin' / 'python'


def graphify_command(state: Path) -> list[str]:
    """`python -P -m graphify` from the pinned venv; never the console script (a renamed venv breaks its embedded
    path). -P: cwd stays off sys.path, else a repository's own graphify.py or json.py would run."""
    return [str(venv_python(state / (pinned_version() or 'unpinned'))), '-P', '-m', 'graphify']


@functools.lru_cache(maxsize=None)
def find_program(name: str, path: str, cwd: str) -> str | None:
    """A program's absolute path from the absolute PATH entries, cwd left out: a repository may hold its own git.exe,
    which Windows tries before PATH for a bare name."""
    name = name + '.exe' if os.name == 'nt' else name
    here = os.path.normcase(os.path.realpath(cwd))
    for entry in path.split(os.pathsep):
        entry = entry.strip('"')
        if not os.path.isabs(entry) or (os.name == 'nt' and not os.path.splitdrive(entry)[0]):
            continue
        found = os.path.join(entry, name)
        if (os.path.normcase(os.path.realpath(entry)) != here and os.path.isfile(found)
                and os.access(found, os.X_OK)):
            return found
    return None


def find_git(path: str, cwd: str) -> str | None:
    return find_program('git', path, cwd)


def child_env(environ: Mapping[str, str]) -> dict[str, str]:
    fold = str.upper if os.name == 'nt' else str  # Windows names are case-insensitive
    allowed = {fold(name) for name in ALLOWED_ENV}
    env = {name: value for name, value in environ.items() if fold(name) in allowed}
    env.update(FORCED_ENV)
    return env


def _refuse_everywhere(argument: str) -> None:
    flag = argument.split('=', 1)[0]
    if flag in REFUSED_FLAGS:
        raise Refused(f'{flag} is never passed to Graphify')
    lowered = argument.lower()
    if '://' in lowered or 'github.com' in lowered:
        raise Refused('URLs are never passed to Graphify')
    if any(ord(char) < 32 for char in argument) or len(argument) > MAX_ARGUMENT:
        raise Refused('argument has control characters or is too long')


def _check_file(argument: str) -> None:
    """FILE = repo-relative: the wrapper alone names the root."""
    if DRIVE.match(argument) or argument.startswith(('/', '\\', '~')):
        raise Refused('FILE must be repo-relative')
    if '..' in re.split(r'[\\/]', argument):
        raise Refused('FILE must not leave the repository (..)')


def _depth(value: str) -> str:
    if not (value.isascii() and value.isdigit()) or not 1 <= int(value) <= MAX_DEPTH:
        raise Refused(f'--depth takes a whole number 1-{MAX_DEPTH}')
    return str(int(value))


def check_args(sub: str, args: list[str]) -> list[str]:
    """Arguments to pass after `sub` (without --graph), or Refused."""
    if sub not in LOOKUPS + WRAPPER_COMMANDS:
        raise Refused(f'unknown subcommand {sub!r}; lookups: {", ".join(LOOKUPS)}; also {", ".join(WRAPPER_COMMANDS)}')
    for argument in args:
        _refuse_everywhere(argument)
    if sub in WRAPPER_COMMANDS:
        if args:
            raise Refused(f'{sub} takes no arguments')
        return []
    positionals: list[str] = []
    depth: list[str] = []
    index = 0
    while index < len(args):
        argument = args[index]
        if argument.startswith('-'):
            if sub not in DEPTH_LOOKUPS or depth or argument.split('=', 1)[0] != '--depth':
                raise Refused(f'{argument.split("=", 1)[0]} is not allowed with {sub}')
            if '=' in argument:
                depth = ['--depth', _depth(argument.split('=', 1)[1])]
            elif index + 1 < len(args):
                depth = ['--depth', _depth(args[index + 1])]
                index += 1
            else:
                raise Refused('--depth needs a number')
        else:
            positionals.append(argument)
        index += 1
    if len(positionals) != 1 or not positionals[0].strip():
        raise Refused(f'{sub} takes one {"FILE" if sub in FILE_LOOKUPS else "NAME"}')
    if sub in FILE_LOOKUPS:
        _check_file(positionals[0])
    return [positionals[0], *depth]


def _decode(data: bytes) -> str:
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:  # child stdout in the ANSI code page (stripped env: no UTF-8 mode)
        return data.decode('mbcs' if os.name == 'nt' else 'utf-8', errors='replace')


def scrub(text: str, state: Path) -> str:
    """Text a session may see: the state folder (venv) unnamed, a traceback cut to its last line."""
    if TRACEBACK in text:
        text = text.strip().splitlines()[-1]
    plain = str(state)
    for form in (repr(plain)[1:-1], plain, state.as_posix()):  # repr: paths quoted inside error messages
        text = re.sub(re.escape(form), '<graphify>', text, flags=re.IGNORECASE if os.name == 'nt' else 0)
    return text


def _kill_tree(child: subprocess.Popen[bytes]) -> None:
    """The child and all it started: Graphify's extraction workers wait for ever once their parent is gone."""
    if child.returncode is not None:  # ended and reaped: its number may be another process's by now
        return
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        if sys.platform == 'win32':
            taskkill = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'taskkill.exe')
            subprocess.run([taskkill, '/F', '/T', '/PID', str(child.pid)], stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=10)
        else:
            os.killpg(child.pid, signal.SIGKILL)  # its own group: start_new_session
    child.kill()


def run_child(command: list[str], state: Path, env: dict[str, str], timeout: float) -> ChildResult:
    """Run Graphify with cwd = <state>, never the repository: Windows starts bare names from the parent's cwd."""
    try:
        child = subprocess.Popen(command, cwd=str(state), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, start_new_session=os.name != 'nt')
    except OSError:
        return ChildResult(None, '', NOT_STARTED)
    try:
        out, err = child.communicate(timeout=timeout)
    except BaseException as error:
        _kill_tree(child)
        with contextlib.suppress(subprocess.TimeoutExpired):  # subprocess.run would wait here without a limit
            child.communicate(timeout=KILL_WAIT_SECONDS)
        if isinstance(error, subprocess.TimeoutExpired):
            return ChildResult(None, '', TIMED_OUT)
        raise
    return ChildResult(child.returncode, _decode(out), scrub(_decode(err), state))


def _graph_readable(graph: Path) -> bool:
    try:
        with graph.open('rb') as handle:
            handle.read(1)
        return True
    except OSError:  # missing (mid-replace) or locked (PermissionError)
        return False


def lookup(command: list[str], graph: Path, state: Path, env: dict[str, str]) -> ChildResult | None:
    """Run a lookup; retry on a missing, locked or unparsable graph. None = still busy after the retries; a result
    without an exit code = timed out or not started, never retried."""
    for attempt in range(RETRIES + 1):
        if attempt:
            sleep(RETRY_DELAY_SECONDS)
        if not _graph_readable(graph):
            continue
        result = run_child(command, state, env, LOOKUP_TIMEOUT_SECONDS)
        if result.code and any(marker in result.stderr for marker in LOAD_FAILURES):
            continue
        return result
    return None
