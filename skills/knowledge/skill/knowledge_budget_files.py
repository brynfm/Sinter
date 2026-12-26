"""Budget read set: confined file reads and hardened git calls for `budget` and `fits`. Part of knowledge.py.

Imports nothing from knowledge_budget: every limit (byte cap, git timeout) is a required parameter, KB passes its
constants. Guards:
- Read: a path that leads to another host than the root's is never opened; realpath inside the root's realpath (component-wise `commonpath` on normcased paths, never a string prefix),
  regular files only (FIFO, device, folder never opened), at most `cap` bytes, one normalising decode.
- Git: every call through `git()`; hostile repo config (a project folder from anywhere) must not run a program.
  Keys and reasoning: Sinter's rule-budget evidence, git-keys.md.
"""

from __future__ import annotations

import codecs
import os
import signal
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from knowledge_links import leads_to_network

NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: a console child must not flash a window over a full-screen program
READ_CHUNK = 1 << 16
# Before the subcommand. Command-line `-c` outranks every config file, include.path / includeIf ones too.
HARDENING = ('--no-pager',
             '-c', 'core.fsmonitor=false',  # hook mode runs a program on every index read; `true` starts a daemon
             '-c', 'core.useBuiltinFSMonitor=false',  # Git for Windows 2.32-2.35 spelling of the daemon switch
             '-c', 'core.hooksPath=')
# Transport off: a partial clone's missing object makes cat-file / rev-parse fetch from the promisor remote, which runs
# remote.<x>.uploadpack, core.sshCommand, ext:: commands, remote helpers, credential helpers. Per-protocol config keys
# outrank `-c protocol.allow=never`, the env allow list outranks them all; no real transport is named `none`.
TRANSPORT_OFF = {'GIT_NO_LAZY_FETCH': '1', 'GIT_ALLOW_PROTOCOL': 'none'}
# Inherited from a caller (a git hook sets GIT_DIR): would point git at another repository than `top`, or (the
# pathspec keys) change what START_PATHSPECS and `./`-prefixed paths match: GIT_LITERAL_PATHSPECS empties the list.
REPOSITORY_ENV = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY',
                  'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_COMMON_DIR', 'GIT_NAMESPACE', 'GIT_CEILING_DIRECTORIES',
                  'GIT_DISCOVERY_ACROSS_FILESYSTEM', 'GIT_LITERAL_PATHSPECS', 'GIT_GLOB_PATHSPECS',
                  'GIT_NOGLOB_PATHSPECS', 'GIT_ICASE_PATHSPECS')
NOT_A_TREE = ('not a git repository', 'dubious ownership', 'must be run in a work tree')
START_PATHSPECS = (':(glob)**/CLAUDE.md', ':(glob)**/CLAUDE.local.md', ':(glob)**/AGENTS.md',
                   ':(glob)**/.claude/rules/**')
FILE_MODES = ('100644', '100755')  # a tree entry that is a file: never 040000 folder, 160000 submodule, 120000 link


class BudgetFilesError(Exception):
    """Base: the message is the reason, printed after the caller's own prefix."""


class Unreadable(BudgetFilesError):
    pass


class NotUtf8(BudgetFilesError):
    pass


class CannotList(BudgetFilesError):
    pass


class NoGit(BudgetFilesError):
    """git missing, or `top` not a work tree."""


class UnknownRef(BudgetFilesError):
    pass


class GitTimeout(CannotList):
    """Past the timeout: `ignored_start_files` answers None, every other call CannotList."""


def inside(path: Path, root: Path) -> bool:
    return not leads_to_network(path, root) and _really_inside(path, root)


def _really_inside(path: Path, root: Path) -> bool:
    try:
        real_path = os.path.normcase(os.path.realpath(path))
        real_root = os.path.normcase(os.path.realpath(root))
        return os.path.commonpath([real_path, real_root]) == real_root
    except (OSError, ValueError):  # ValueError: other drive, or mixed absolute and relative
        return False


def _decode(data: bytes, final: bool) -> str:
    """UTF-8, one BOM stripped, CRLF -> LF. `final=False`: a sequence cut by the byte cap is dropped, not an error."""
    decoder = codecs.getincrementaldecoder('utf-8-sig')(errors='strict')
    try:
        text = decoder.decode(data, final=final)
    except UnicodeDecodeError as error:
        raise NotUtf8(f'not UTF-8 at byte {error.start}') from None
    return text.replace('\r\n', '\n')


def normalise(data: bytes) -> str:
    return _decode(data, final=True)


def read_inside(path: Path, root: Path, cap: int) -> tuple[str, int] | None:
    """(text of at most `cap` bytes, st_size); None when outside the root, a link out, missing or not a regular file.
    Raises Unreadable on a read error, NotUtf8."""
    if leads_to_network(path, root):  # before realpath, which follows the link
        return None
    real = os.path.realpath(path)
    if not _really_inside(Path(real), root):
        return None
    return _read_regular(path, real, cap)


def read_named(path: Path, cap: int) -> tuple[str, int] | None:
    """`read_inside` with no root: a file the caller named itself (`fits --text-file` F, often in a temp folder)."""
    return _read_regular(path, os.path.realpath(path), cap)


def _read_regular(path: Path, real: str, cap: int) -> tuple[str, int] | None:
    try:
        before = os.stat(real)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        raise Unreadable(f'{path}: {error.strerror or error}') from None
    if not stat.S_ISREG(before.st_mode):
        return None
    # O_NONBLOCK: a FIFO swapped in after the stat cannot block the open; O_NOFOLLOW: nor a link swapped in.
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_NOFOLLOW', 0)
    try:
        descriptor = os.open(real, flags)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise Unreadable(f'{path}: {error.strerror or error}') from None
    chunks: list[bytes] = []
    try:
        status = os.fstat(descriptor)
        if not stat.S_ISREG(status.st_mode):
            return None
        left = max(cap, 0)
        while left > 0:
            chunk = os.read(descriptor, min(left, READ_CHUNK))
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
    except OSError as error:
        raise Unreadable(f'{path}: {error.strerror or error}') from None
    finally:
        os.close(descriptor)
    data = b''.join(chunks)
    return _decode(data, final=status.st_size <= len(data)), status.st_size


def _git_program() -> list[str] | None:
    """git from PATH's absolute folders only: never the current folder (Windows searches it first; a project's own
    git.exe would run), never a .cmd/.bat (cmd.exe re-parses its arguments)."""
    name = 'git.exe' if os.name == 'nt' else 'git'
    for folder in os.environ.get('PATH', '').split(os.pathsep):
        folder = folder.strip().strip('"')
        if not folder or not os.path.isabs(folder):
            continue
        candidate = os.path.join(folder, name)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return [candidate]
    return None


def _environment(real_top: str) -> dict[str, str]:
    environment = {key: value for key, value in os.environ.items() if key.upper() not in REPOSITORY_ENV}
    environment.update(TRANSPORT_OFF)
    environment['GIT_CEILING_DIRECTORIES'] = os.path.dirname(real_top)  # `top` itself or nothing: no parent repo
    environment['LC_ALL'] = 'C'  # English messages: NOT_A_TREE matching
    return environment


def _kill_tree(process: subprocess.Popen) -> None:
    """Windows' git.exe is a launcher: killing it alone leaves the real git running."""
    try:
        if sys.platform == 'win32':
            taskkill = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'taskkill.exe')
            subprocess.run([taskkill, '/F', '/T', '/PID', str(process.pid)], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, creationflags=NO_WINDOW)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        process.kill()
        process.wait(timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def _run(top: Path, args: tuple[str, ...], timeout: float, cap: int | None = None) -> tuple[int, bytes, str]:
    """(exit code, stdout of at most `cap` bytes, stderr). Output goes to temp files, not pipes: a grandchild still
    holding a pipe would hang the wait past the timeout."""
    program = _git_program()
    if program is None:
        raise NoGit('git not found')
    real_top = os.path.realpath(top)
    if not os.path.isdir(real_top):
        raise NoGit(f'not a folder: {top}')
    options: dict = {'creationflags': NO_WINDOW} if sys.platform == 'win32' else {'start_new_session': True}
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            process = subprocess.Popen([*program, *HARDENING, *args], cwd=real_top, env=_environment(real_top),
                                       stdin=subprocess.DEVNULL, stdout=out, stderr=err, **options)
        except OSError as error:
            raise NoGit(f'git cannot start: {error.strerror or error}') from None
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(process)
            raise GitTimeout(f'git {args[0] if args else ""} past {timeout:g} s') from None
        out.seek(0)
        err.seek(0)
        return code, out.read(-1 if cap is None else max(cap, 0)), err.read().decode('utf-8', 'replace')


def _failure(args: tuple[str, ...], code: int, stderr: str) -> BudgetFilesError:
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    reason = lines[0] if lines else f'git {args[0] if args else ""} exit {code}'
    if any(marker in stderr for marker in NOT_A_TREE):
        return NoGit(reason)
    return CannotList(reason)


def git(top: Path, *args: str, timeout: float) -> str:
    """stdout of hardened `git <args>` run in `top`. NoGit: git missing or not a work tree; CannotList: any other
    failure or past `timeout`."""
    code, out, err = _run(top, args, timeout)
    if code != 0:
        raise _failure(args, code, err)
    return out.decode('utf-8', 'surrogateescape')


def _null_list(text: str) -> list[str]:
    return [entry for entry in text.split('\0') if entry]


def file_list(top: Path, timeout: float) -> list[str]:
    """Tracked and unignored untracked files, posix paths relative to `top`."""
    return _null_list(git(top, 'ls-files', '-z', '--cached', '--others', '--exclude-standard', timeout=timeout))


def _plain_ref(ref: str) -> bool:
    return bool(ref) and not ref.startswith('-') and '\0' not in ref


def ref_exists(top: Path, ref: str, timeout: float) -> bool:
    if not _plain_ref(ref):
        return False
    args = ('rev-parse', '--verify', '--quiet', f'{ref}^{{commit}}')
    code, _, err = _run(top, args, timeout)
    if code in (0, 1):
        return code == 0
    raise _failure(args, code, err)


def blob(top: Path, ref: str, path: str, timeout: float, cap: int) -> tuple[str, int] | None:
    """`path` at `ref` as `read_inside` gives a disk file: (normalised text of at most `cap` bytes, object size);
    plain `cat-file blob`: no textconv, no filters. None = absent at ref, or not a file there. UnknownRef: `ref`
    names no commit; NotUtf8."""
    if not ref_exists(top, ref, timeout):
        raise UnknownRef(ref)
    # ls-tree, not `rev-parse <ref>:<path>`: the entry's mode tells a file from a folder, a submodule or a link with
    # no object read (a folder's id made cat-file fail). --literal-pathspecs: a name is never pathspec magic.
    listed = git(top, '--literal-pathspecs', 'ls-tree', '-z', '-l', ref, '--', path, timeout=timeout)
    found: tuple[str, int] | None = None
    for entry in _null_list(listed):
        meta, _, name = entry.partition('\t')
        fields = meta.split()  # mode, type, id, size padded with spaces (`-l`)
        if name == path and len(fields) == 4 and fields[0] in FILE_MODES:
            if not fields[3].isdigit():  # `-`: the object is missing (a partial clone; never fetched)
                raise CannotList(f'{ref}:{path}: object missing')
            found = fields[2], int(fields[3])
    if found is None:
        return None
    object_id, size = found
    read_args = ('cat-file', 'blob', object_id)
    code, out, err = _run(top, read_args, timeout, cap)
    if code != 0:
        raise _failure(read_args, code, err)
    return _decode(out, final=size <= len(out)), size


def is_ignored(top: Path, path: str, timeout: float) -> bool:
    """`path` relative to `top`. `./` first: a leading `:` is pathspec magic (`:(exclude)`, `:/`), which check-ignore
    parses even after `--` and refuses `:(literal)` / --literal-pathspecs outright."""
    args = ('check-ignore', '-q', '--', './' + path)
    code, _, err = _run(top, args, timeout)
    if code in (0, 1):
        return code == 0
    raise _failure(args, code, err)


def ignored_start_files(top: Path, timeout: float) -> list[str] | None:
    """Git-ignored CLAUDE.md, CLAUDE.local.md, AGENTS.md and `.claude/rules/` files below `top` (start folders never in
    the file list); None past `timeout`."""
    try:
        listed = git(top, 'ls-files', '-z', '--others', '--ignored', '--exclude-standard', '--', *START_PATHSPECS,
                     timeout=timeout)
    except GitTimeout:
        return None
    return _null_list(listed)
