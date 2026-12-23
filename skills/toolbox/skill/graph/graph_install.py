"""The machine's one Graphify install in <state>: the setup lock, the Python choice, the venv build, pruning.

Deletes only folders directly in <state> it made itself: tmp-graphify-<pid>*, and <version> venvs holding its marker.
"""
from __future__ import annotations

import contextlib
import errno
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import BinaryIO, Callable, Iterator, Mapping

import graph_run
from graph_fresh import is_link

if sys.platform == 'win32':
    import msvcrt
else:
    import fcntl

SETUP_LOCK_FILE = 'setup.lock'
LOCK_WAIT_SECONDS = 10
PROBE_TIMEOUT_SECONDS = 30
VENV_TIMEOUT_SECONDS = 300
PIP_TIMEOUT_SECONDS = 900
AUDIT_TIMEOUT_SECONDS = 60
START_TIMEOUT_SECONDS = 60
MOVE_TRIES = 5  # Windows: a virus scanner holds fresh files for a moment
SHOWN_LINES = 8

MIN_PYTHON, END_PYTHON = (3, 11, 5), (3, 15)  # upstream's requires-python
PYTHON_CANDIDATES = (
    [('py', f'-3.{minor}') for minor in (14, 13, 12, 11)] if os.name == 'nt'
    else [(f'python3.{minor}',) for minor in (14, 13, 12, 11)] + [('python3',)])
PYTHON_PROBE = 'import sys; print(sys.implementation.name, *sys.version_info[:3])'

VERSION_FOLDER = re.compile(r'\d+(?:\.\d+){1,3}(?:(?:a|b|rc|\.post)\d+)?')
TEMP_FOLDER = re.compile(r'tmp-graphify-\d+(?:-old\d+)?')
# The compiled packages too: graphify alone imports nothing, and they stop loading when the base Python moves.
START_CHECK = ['-I', '-c', 'import graphify, networkx, numpy, rapidfuzz, yaml, tree_sitter']
Say = Callable[[str], None]


class SetupError(Exception):
    """A message for the person. code 0 = an expected refusal, 1 = something failed."""

    def __init__(self, message: str, code: int = 0):
        super().__init__(message)
        self.code = code


def _try_lock(handle: BinaryIO) -> bool:
    try:
        if sys.platform == 'win32':
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            return False
        raise
    return True


def _unlock(handle: BinaryIO) -> None:
    if sys.platform == 'win32':
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(handle, fcntl.LOCK_UN)


@contextlib.contextmanager
def setup_lock(state: Path) -> Iterator[None]:
    """One setup or remove at a time on this machine; the system frees the lock when its holder dies."""
    state.mkdir(parents=True, exist_ok=True)
    with (state / SETUP_LOCK_FILE).open('a+b') as handle:
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while not _try_lock(handle):
            if time.monotonic() >= deadline:
                raise SetupError('setup running in another session; try again when it is done')
            graph_run.sleep(0.5)
        try:
            yield
        finally:
            with contextlib.suppress(OSError):  # closing frees it too
                _unlock(handle)


def move(source: Path, target: Path) -> None:
    for attempt in range(MOVE_TRIES):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == MOVE_TRIES - 1:
                raise
            graph_run.sleep(1)


def write_file(path: Path, data: bytes) -> None:
    """Temp file + replace, the old file's mode kept: a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + '.', suffix='.tmp')
    try:
        with os.fdopen(handle, 'wb') as out:
            out.write(data)
        if path.exists():
            shutil.copymode(path, name)
        move(Path(name), path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def delete_tree(folder: Path) -> bool:
    """Delete a folder, never through a link (rmtree unlinks the links inside it). False = something is left."""
    if is_link(folder):
        return False
    for attempt in range(3):
        if attempt:
            graph_run.sleep(1)
        try:
            shutil.rmtree(folder)
            break
        except OSError:
            continue
    return not os.path.lexists(folder)


def outside_path(path: str, main: Path) -> str:
    """PATH without relative entries and folders inside the repository: its programs never build the install."""
    entries = [entry.strip('"') for entry in path.split(os.pathsep)]
    return os.pathsep.join(entry for entry in entries
                           if os.path.isabs(entry) and not graph_run.inside(Path(entry), main))


def _path_of(env: Mapping[str, str]) -> str:
    return next((value for name, value in env.items() if name.upper() == 'PATH'), '')


def _tail(result: graph_run.ChildResult, state: Path) -> str:
    """The child's last lines, the state folder unnamed."""
    text = graph_run.scrub(result.stderr.strip() or result.stdout.strip(), state)
    return '\n'.join(f'  {line}' for line in text.splitlines()[-SHOWN_LINES:]) or '  no output'


def find_python(state: Path, env: dict[str, str], main: Path) -> list[str]:
    """The command of a CPython Graphify supports: this one, else the candidates on PATH."""
    commands = [[sys.executable]] if sys.executable else []
    for name, *arguments in PYTHON_CANDIDATES:
        if program := graph_run.find_program(name, _path_of(env), str(main)):
            commands.append([program, *arguments])
    for command in commands:
        result = graph_run.run_child([*command, '-I', '-c', PYTHON_PROBE], state, env, PROBE_TIMEOUT_SECONDS)
        found = re.fullmatch(r'cpython (\d+) (\d+) (\d+)', result.stdout.strip())
        if result.code == 0 and found and MIN_PYTHON <= tuple(map(int, found.groups())) < END_PYTHON:
            return command
    raise SetupError('code graph needs Python 3.11.5 or newer, below 3.15: none found')


def _temp_folder(state: Path, suffix: str = '') -> Path:
    return state / f'tmp-graphify-{os.getpid()}{suffix}'


def _is_install(folder: Path) -> bool:
    """Made by a finished setup: the state folder may hold a person's own venvs too."""
    return (VERSION_FOLDER.fullmatch(folder.name) is not None and not is_link(folder)
            and (folder / 'pyvenv.cfg').is_file() and (folder / graph_run.INSTALL_MARKER).is_file())


def installed(state: Path) -> bool:
    """The pinned version's venv, built from this very lock file."""
    folder = state / (graph_run.pinned_version() or 'unpinned')
    return _is_install(folder) and graph_run.venv_python(folder).is_file() and graph_run.built_from_lock(folder)


def starts(state: Path, env: dict[str, str]) -> bool:
    """The install still runs: on Windows its python.exe outlives the Python it was made with."""
    python = graph_run.venv_python(state / (graph_run.pinned_version() or 'unpinned'))
    return graph_run.run_child([str(python), *START_CHECK], state, env, START_TIMEOUT_SECONDS).code == 0


def any_install(state: Path) -> bool:
    """An install of ours or a part of one still to delete."""
    return any(_is_install(folder) or _is_leftover(folder) for folder in _children(state))


def _put_in_place(built: Path, target: Path) -> None:
    """Rename into place; an outdated install steps aside first and comes back when that fails."""
    aside = built.with_name(built.name + '-old0')
    try:
        if os.path.lexists(target):
            move(target, aside)
        move(built, target)
    except BaseException:
        if aside.is_dir() and not os.path.lexists(target):
            move(aside, target)
        raise


def install(state: Path, env: dict[str, str], main: Path, say: Say) -> None:
    """Build the pinned venv under a temporary name, then rename it. A failure leaves no trace of it. Lock held."""
    version = graph_run.pinned_version()
    if version is None or not VERSION_FOLDER.fullmatch(version):
        raise SetupError('graphify.lock is missing or names no version', 1)
    target, built = state / version, _temp_folder(state)
    if os.path.lexists(target) and not _is_install(target):
        raise SetupError(f'the folder {version} in the state folder is not an install of ours; '
                         'nothing changed. Move it away, then run setup again', 1)
    python = find_python(state, env, main)
    _delete_leftovers(state)
    say(f'installing Graphify {version} (a few minutes)')
    built.mkdir()  # fails when an undeletable leftover has the name: never build into old files
    try:
        steps = (
            ('Python environment', [*python, '-I', '-m', 'venv', str(built)], VENV_TIMEOUT_SECONDS),
            ('pip install', [str(graph_run.venv_python(built)), '-I', '-m', 'pip', 'install',
                             '--disable-pip-version-check', '--no-input', '--require-hashes', '--no-deps',
                             '--only-binary', ':all:', '-r', str(graph_run.LOCK_FILE)], PIP_TIMEOUT_SECONDS),
            # exit 0 is no proof: a pip config may have sent the packages elsewhere
            ('start check', [str(graph_run.venv_python(built)), *START_CHECK], START_TIMEOUT_SECONDS))
        digest = graph_run.lock_digest()
        for name, command, timeout in steps:
            result = graph_run.run_child(command, state, env, timeout)
            if result.code != 0:
                raise SetupError(f'install failed ({name}); nothing installed:\n{_tail(result, state)}', 1)
        (built / graph_run.INSTALL_MARKER).write_text(digest + '\n', encoding='utf-8')
        _put_in_place(built, target)
    except BaseException:
        if not delete_tree(built):
            say('a temporary install folder is still in use; the next setup deletes it')
        raise


def audit(state: Path, env: dict[str, str], main: Path) -> str:
    """pip-audit's answer about the installed packages, for the person to read; never a reason to stop."""
    program = graph_run.find_program('pip-audit', _path_of(env), str(main))
    venv = state / (graph_run.pinned_version() or 'unpinned')
    packages = next(iter(sorted([*venv.glob('Lib/site-packages'), *venv.glob('lib/python3*/site-packages')])), None)
    if program is None or packages is None:
        return 'pip-audit not run'
    result = graph_run.run_child([program, '--path', str(packages)], state, env, AUDIT_TIMEOUT_SECONDS)
    if result.code is None:
        return f'pip-audit {result.stderr}'
    text = graph_run.scrub('\n'.join(part.strip() for part in (result.stderr, result.stdout) if part.strip()), state)
    return f'pip-audit: {text or "no output"}'


def _children(state: Path) -> list[Path]:
    return sorted(state.iterdir()) if state.is_dir() else []


def _is_leftover(folder: Path) -> bool:
    return TEMP_FOLDER.fullmatch(folder.name) is not None and folder.is_dir() and not is_link(folder)


def _delete_leftovers(state: Path) -> list[str]:
    """Temporary folders of a setup that died: the lock is ours, so none is in work. Names of those left."""
    return [folder.name for folder in _children(state) if _is_leftover(folder) and not delete_tree(folder)]


def prune(state: Path, everything: bool = False) -> list[str]:
    """Delete old installs except the pinned one and the newest other; `everything`: all. Names of those left. A
    version folder is renamed first: Windows refuses that while a file in it is open, so it stays whole. A running
    Python does not stop the rename: the files it has loaded stay, under the temporary name, for the next run."""
    current = None if everything else graph_run.pinned_version()
    others = sorted((folder for folder in _children(state) if _is_install(folder) and folder.name != current),
                    key=lambda folder: [int(part) for part in re.findall(r'\d+', folder.name)], reverse=True)
    left = []
    for index, folder in enumerate(others if everything else others[1:], 1):
        try:
            os.rename(folder, _temp_folder(state, f'-old{index}'))
        except OSError:
            left.append(folder.name)
    return left + _delete_leftovers(state)
