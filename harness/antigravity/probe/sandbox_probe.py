"""Sandbox probe for Antigravity (L1): which paths sessions.py needs can an agent shell reach, and is it sandboxed.
Run by the agent from a chat (PROMPT-L1.md): `python sandbox_probe.py [--workspace DIR]`. Stdlib only.
Prints one JSON line per check ({"label", "outcome"}), then `sandboxed: yes|no`. Always exits 0.
outcome: ok | denied | missing | error:<ExceptionClass>.
Names only: never prints file contents, exception text, or names inside a listed folder (a count only).
Every file it makes has a name unique to this run (`ag-sandbox-probe-<pid>-<hex>`), is created with O_EXCL and is
removed again; a file or folder it did not create is never touched. A target folder it has to make is removed again."""
import argparse
import json
import os
import secrets
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Callable, NamedTuple, Sequence

sys.dont_write_bytecode = True  # importing probe_hook must not leave a __pycache__ in the checkout
sys.path.insert(0, str(Path(__file__).resolve().parent))
import probe_hook  # noqa: E402  (same folder: its process walk)

MADE_PREFIX = 'ag-sandbox-probe'
SHELL_NAMES = ('powershell.exe', 'pwsh.exe', 'cmd.exe', 'bash.exe', 'bash', 'sh', 'zsh', 'fish', 'powershell', 'pwsh')
SQLITE_DENIED = ('unable to open database file', 'readonly database', 'attempt to write a readonly database',
                 'disk i/o error')


class Paths(NamedTuple):
    home: Path
    workspace: Path
    claude_config: Path


class Check(NamedTuple):
    label: str
    action: str  # read | list | exists | write | lock | sqlite | walk
    target: Callable[[Paths], Path]


def _sessions(paths):
    return paths.claude_config / 'skills' / 'sessions'


def _roles(paths):
    return paths.workspace / '.claude' / 'session-roles'


# The paths of the ag verbs (docs/evidence inventory) plus the sandbox-specific ones.
CHECKS: tuple[Check, ...] = (
    Check('read records folder', 'list', lambda p: p.claude_config / 'sessions'),
    Check('read sessions.py', 'read', lambda p: _sessions(p) / 'sessions.py'),
    Check('exists ag-command.json', 'exists', lambda p: _sessions(p) / 'ag-command.json'),
    Check('write sessions __pycache__', 'write', lambda p: _sessions(p) / '__pycache__'),
    Check('read accounts.json', 'read', lambda p: p.home / '.gemini' / 'sinter' / 'accounts.json'),
    Check('read tokens.db', 'read', lambda p: p.claude_config / 'sinter' / 'tokens.db'),
    Check('read shares.json', 'read', lambda p: p.claude_config / 'sinter' / 'shares.json'),
    Check('lock O_EXCL create/delete under session-roles', 'lock', _roles),
    Check('sqlite create/insert/commit/delete under session-roles', 'sqlite', _roles),
    Check('write gemini sinter antigravity folder', 'write', lambda p: p.home / '.gemini' / 'sinter' / 'antigravity'),
    Check('write system temp folder', 'write', lambda p: Path(tempfile.gettempdir())),
    Check('process walk', 'walk', lambda p: p.workspace),
)


def run_token() -> str:
    """The part of every file name that is this run's own."""
    return f'{os.getpid()}-{secrets.token_hex(4)}'


class Made:
    """Folders this run created (each recorded right after its own mkdir), removed again last made first."""

    def __init__(self, token):
        self.token = token
        self.folders = []

    def name(self, suffix):
        return f'{MADE_PREFIX}-{self.token}{suffix}'

    def make(self, folder):
        levels = []
        current = Path(folder)
        while not current.exists() and current != current.parent:
            levels.append(current)
            current = current.parent
        for level in reversed(levels):  # shallow to deep, one mkdir each
            try:
                os.mkdir(level)
            except FileExistsError:
                continue  # made by someone else meanwhile: not ours, never removed
            self.folders.append(level)

    def clean(self):
        for folder in reversed(self.folders):  # a child before its parent
            try:
                folder.rmdir()
            except OSError:
                pass


def above_shell(names: Sequence[str]) -> list[str]:
    """Process names above the nearest shell in `names` (nearest first); all of them when no shell is among them."""
    for index, name in enumerate(names):
        if name.lower() in SHELL_NAMES:
            return list(names[index + 1:])
    return list(names)


def verdict(above: Sequence[str]) -> str:
    """'yes' when the walk sees no process above its own shell (the sandbox hides them), else 'no'."""
    return 'no' if above else 'yes'


def process_walk():
    """(visible process count, names above this process's shell); None for the count when the list is unreadable."""
    try:
        table = probe_hook._windows_table() if sys.platform == 'win32' else probe_hook._posix_table()
        visible = len(table)
    except Exception:
        visible = None
    return visible, above_shell(probe_hook.ancestor_names())


def _read(target):
    with open(target, 'rb') as handle:
        handle.read(1)  # one byte, thrown away: contents never kept
    return ''


def _list(target):
    return f' [n={len(os.listdir(target))}]'


def _exists(target):
    os.stat(target)
    return ''


def _write(target, made):
    """A file created (exclusively) and deleted inside the folder `target`; the folder made first when absent."""
    target = Path(target)
    made.make(target)
    name = target / made.name('.tmp')
    handle = open(name, 'xb')  # raises when the name exists: nothing of ours to remove then
    try:
        with handle:
            handle.write(b'x')
    finally:
        name.unlink(missing_ok=True)
    return ''


def _lock(target, made):
    target = Path(target)
    made.make(target)
    name = target / made.name('.lock')
    descriptor = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.close(descriptor)
    finally:
        name.unlink(missing_ok=True)
    return ''


def _sqlite(target, made):
    target = Path(target)
    made.make(target)
    name = target / made.name('.db')
    os.close(os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY))  # exclusive: an existing file stops the check
    connection = None
    try:
        connection = sqlite3.connect(name, isolation_level=None)
        connection.execute('PRAGMA journal_mode = DELETE')
        connection.execute('CREATE TABLE probe (n INTEGER)')
        connection.execute('BEGIN')
        connection.execute('INSERT INTO probe VALUES (1)')
        connection.execute('COMMIT')
    finally:
        if connection is not None:
            connection.close()
        for suffix in ('', '-journal', '-wal', '-shm'):  # all carry this run's unique name
            Path(str(name) + suffix).unlink(missing_ok=True)
    return ''


def _walk(target):
    visible, above = process_walk()
    return f' [n={"?" if visible is None else visible} above={",".join(above)}]'


def _outcome(error):
    if isinstance(error, FileNotFoundError):
        return 'missing'
    if isinstance(error, PermissionError):
        return 'denied'
    if isinstance(error, sqlite3.OperationalError) and any(text in str(error).lower() for text in SQLITE_DENIED):
        return 'denied'
    return f'error:{type(error).__name__}'


def run(paths: Paths, checks: Sequence[Check] = CHECKS) -> list[dict]:
    """Every check once; a check that raises is an outcome, never an exception."""
    results = []
    made = Made(run_token())
    try:
        for check in checks:
            suffix = ''
            try:
                target = check.target(paths)
                action = check.action
                if action == 'read':
                    suffix = _read(target)
                elif action == 'list':
                    suffix = _list(target)
                elif action == 'exists':
                    suffix = _exists(target)
                elif action == 'write':
                    suffix = _write(target, made)
                elif action == 'lock':
                    suffix = _lock(target, made)
                elif action == 'sqlite':
                    suffix = _sqlite(target, made)
                elif action == 'walk':
                    suffix = _walk(target)
                else:
                    raise ValueError(action)
                outcome = 'ok'
            except Exception as error:
                outcome = _outcome(error)
            results.append({'label': check.label + suffix, 'outcome': outcome})
    finally:
        made.clean()
    return results


def default_paths(workspace, home=None, claude_config=None):
    home = Path(home) if home else Path.home()
    config = claude_config or os.environ.get('CLAUDE_CONFIG_DIR')
    return Paths(home=home, workspace=Path(workspace), claude_config=Path(config) if config else home / '.claude')


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Probe which paths the sessions script can reach from here.')
    parser.add_argument('--workspace', default=None, help='the workspace folder (default: the current folder)')
    parser.add_argument('--home', default=None, help='the home folder (default: the user home)')
    parser.add_argument('--claude-config', default=None, help='the Claude config folder (default: from the env)')
    try:
        args = parser.parse_args(sys.argv[1:] if argv is None else argv)
        paths = default_paths(args.workspace or os.getcwd(), args.home, args.claude_config)
        for line in run(paths, CHECKS):
            print(json.dumps(line))
        try:
            answer = verdict(process_walk()[1])
        except Exception:
            answer = 'no'
    except SystemExit:
        answer = 'no'
    except Exception:
        answer = 'no'
    print(f'sandboxed: {answer}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
