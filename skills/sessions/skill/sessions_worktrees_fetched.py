"""Whether a repository in a build folder is only what a build fetched (CMake's FetchContent and its like): nothing in it
is only there, so it goes with its worktree. Anything not known here is work: the answer is then no. Every commit a log
or a branch names must be one a server's branch or tag holds: a log's words alone do not say where a commit came from.
Whoever wrote in the worktree wrote this repository: its config is read as a file and never run by. Git asks through a
git folder made here, that holds a config of ours, a copy of the index and the way to the objects."""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import git_start
from sessions_machine import places_dir

# What a clone, a fetch and a checkout leave in `.git`; COMMIT_EDITMSG, modules, worktrees, lfs, a merge under way: work.
LEFT_BY_A_FETCH = frozenset(('HEAD', 'config', 'description', 'hooks', 'info', 'index', 'logs', 'objects', 'refs',
                             'packed-refs', 'shallow', 'branches', 'FETCH_HEAD', 'ORIG_HEAD'))
REF_KINDS = frozenset(('heads', 'remotes', 'tags'))  # stash, notes and others: made here
SERVER = r'(?:(?:https?|ssh|git)://|[\w.-]+@[\w.-]+:)'  # a path may lie in the same worktree
FROM_A_SERVER = re.compile(SERVER)
LOG_LINE = re.compile(r'([0-9a-f]{40}) ([0-9a-f]{40}) [^\t]* (\d+) [+-]\d{4}\t(.*)')
# What brings no commit of its own; what makes one says commit, merge, rebase, pull, cherry-pick, ... A fetch that names
# `<from>:<to>` may have put a folder's commit where the server's are.
BRINGS_NONE = re.compile(rf'clone: from {SERVER}|checkout: |reset: |branch: (?:Created from|Reset to) |fetch(?: [^ :]+)*: ')
REF = re.compile(rf'([0-9a-f]{{40}}) (refs/(?:{"|".join(sorted(REF_KINDS))})/.+)')
FETCHED = re.compile(rf"([0-9a-f]{{40}})\t(?:not-for-merge)?\t(?:.* of )?{SERVER}")  # a line of FETCH_HEAD
NO_COMMIT = '0' * 40
OF_THE_DISK = frozenset(('core.filemode', 'core.symlinks', 'core.ignorecase', 'core.precomposeunicode',
                         'core.autocrlf', 'core.longpaths'))
KNOWN = re.compile(r'core\.(repositoryformatversion|bare|logallrefupdates)|advice\..*|'
                   r'remote\..*\.(fetch|tagopt)|branch\..*\.(remote|merge)')
MOST_BYTES = 4 * 1024 * 1024  # of one log or list: a fetched one is a few lines
MOST_INDEX_BYTES = 256 * 1024 * 1024
CLONE_SECONDS = 2  # a clone writes its tags as it writes its first log line; a disk may round a file's time up to this


class _Work(Exception):
    """Something there is no fetch's, or cannot be read."""


def is_only_fetched(folder: Path) -> bool:
    """`folder` holds a `.git`. False: something may be only there, or it cannot be told."""
    try:
        store = folder / '.git'
        _refuse_unknown(store)
        # Not the temp folder: a sandboxed chat writes there, and git runs by what is in this one.
        looks = places_dir(os.environ).with_name('looks')
        looks.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='fetched-', dir=looks) as made:
            return _is_unchanged(folder, store, Path(made))
    except (_Work, OSError, ValueError, subprocess.SubprocessError):
        return False


def _refuse_unknown(store: Path) -> None:
    if not stat.S_ISDIR(_plain(store).st_mode) or {entry.name for entry in os.scandir(store)} - LEFT_BY_A_FETCH:
        raise _Work
    if os.path.lexists(store / 'objects' / 'info' / 'alternates'):  # objects kept elsewhere
        raise _Work
    if {entry.name for entry in os.scandir(store / 'refs')} - REF_KINDS:
        raise _Work
    if any(not path.name.endswith('.sample') for path in _files(store / 'hooks')) or any(
            path.name != 'exclude' for path in _files(store / 'info') if path != store / 'info' / 'refs'):
        raise _Work
    if any(True for _ in _files(store / 'refs' / 'tags')):  # a clone packs the tags it brings: this one came later
        raise _Work


def _logged(store: Path) -> tuple[str, int, set[str]]:
    """HEAD's commit, the clone's time and every commit a log names, once each log says that none was made here. A log
    is written to wherever it is there."""
    first = last = None
    named = set()
    for log in _files(store / 'logs'):
        for line in _lines(log):
            told = LOG_LINE.fullmatch(line)
            if told is None or not BRINGS_NONE.match(told[4]):
                raise _Work
            named |= {told[1], told[2]}
            if log == store / 'logs' / 'HEAD':
                first, last = first or told, told
    if first is None or last is None or first[1] != NO_COMMIT or not first[4].startswith('clone: '):
        raise _Work  # git drops old lines: what was before is not known
    return last[2], int(first[3]), named - {NO_COMMIT}


def _refs(store: Path, cloned: int) -> dict[str, str]:
    """{name: commit or tag}. _Work: tags packed after the clone, one made here may be among them."""
    refs: dict[str, str] = {}
    packed = store / 'packed-refs'
    if os.path.lexists(packed):
        if _plain(packed).st_mtime > cloned + CLONE_SECONDS:
            raise _Work
        for line in _lines(packed):
            if line[:1] not in ('#', '^'):
                refs.update([_ref(line)])
    for path in _files(store / 'refs'):
        name, told = path.relative_to(store).as_posix(), '\n'.join(_lines(path))
        if not (path.name == 'HEAD' and told.startswith('ref: refs/remotes/')):
            refs.update([_ref(f'{told} {name}')])
    return refs


def _ref(line: str) -> tuple[str, str]:
    told = REF.fullmatch(line)
    if told is None:  # git may read a name here that this does not
        raise _Work
    return told[2], told[1]


def _refuse_own_commits(store: Path, made: Path, env: dict[str, str], cloned: int, named: set[str]) -> None:
    refs = _refs(store, cloned)
    here = {sha for name, sha in refs.items() if name.startswith('refs/heads/')}
    servers = {sha for name, sha in refs.items() if not name.startswith('refs/heads/')}
    if os.path.lexists(store / 'FETCH_HEAD'):
        for line in _lines(store / 'FETCH_HEAD'):
            fetched = FETCHED.match(line)
            if fetched is None:  # `origin` led to a folder for a while
                raise _Work
            servers.add(fetched[1])
    if os.path.lexists(store / 'shallow'):
        (made / 'shallow').write_text('\n'.join([*_lines(store / 'shallow'), '']), encoding='ascii', newline='\n')
    asked = [*named, *here, *(f'^{sha}' for sha in servers)]
    counted = git_start.git(made, 'rev-list', '--count', '--stdin', env=env, data='\n'.join([*asked, '']).encode())
    if counted.returncode != 0 or counted.stdout.strip() != b'0':
        raise _Work


def _settings(store: Path, made: Path) -> str:
    """A config of ours: how the disk was found to be, nothing else. _Work: a setting not known here."""
    _lines(store / 'config')
    asked = git_start.git(made, 'config', '--list', '-z', '--file', str(store / 'config'))
    if asked.returncode != 0:
        raise _Work
    disk, servers = [], 0
    for entry in asked.stdout.decode('utf-8').split('\0')[:-1]:
        name, _, value = entry.partition('\n')
        if name in OF_THE_DISK and value in ('true', 'false'):
            disk.append(f'\t{name.partition(".")[2]} = {value}\n')
        elif name.startswith('remote.') and name.endswith('.url') and FROM_A_SERVER.match(value):
            servers += 1
        elif not KNOWN.fullmatch(name):
            raise _Work
    if not servers:
        raise _Work
    return '[core]\n\trepositoryformatversion = 0\n\tbare = false\n' + ''.join(disk)


def _is_unchanged(folder: Path, store: Path, made: Path) -> bool:
    head, cloned, named = _logged(store)
    (made / 'config').write_text(_settings(store, made), encoding='utf-8', newline='\n')
    (made / 'HEAD').write_text(head + '\n', encoding='ascii', newline='\n')
    (made / 'refs').mkdir()
    _plain(store / 'objects')
    index = _plain(store / 'index')
    if not stat.S_ISREG(index.st_mode) or index.st_size > MOST_INDEX_BYTES:
        return False
    shutil.copyfile(store / 'index', made / 'index')
    os.utime(made / 'index', ns=(index.st_atime_ns, index.st_mtime_ns))  # git reads again what is no older than this
    env = {key: value for key, value in os.environ.items() if key.upper() not in git_start.LEADING_AWAY}
    env |= {'GIT_DIR': str(made), 'GIT_WORK_TREE': str(folder), 'GIT_OBJECT_DIRECTORY': str(store / 'objects')}
    _refuse_own_commits(store, made, env, cloned, named)
    listed = git_start.git(folder, 'ls-files', '-v', '-s', '-z', env=env)
    if listed.returncode != 0:
        return False
    for row in listed.stdout.split(b'\0')[:-1]:
        if not row.startswith(b'H '):  # git is told not to look at it, or a merge left it
            return False
        if row.startswith(b'H 160000 '):
            name = os.fsdecode(row.partition(b'\t')[2])
            if os.path.isabs(name) or os.path.splitdrive(name)[0] or name[:1] in ('/', '\\') or '..' in re.split(
                    r'[/\\]', name) or _holds_something(folder / name):
                return False
    # own: by our config. dirty: a submodule would be asked by its own.
    status = git_start.git(folder, 'status', '--porcelain', '--ignored', '--untracked-files=all',
                           '--ignore-submodules=dirty', env=env, own=True, seconds=300)
    return status.returncode == 0 and not status.stdout and not status.stderr


def _holds_something(folder: Path) -> bool:
    try:
        return bool(os.listdir(folder))
    except FileNotFoundError:
        return False


def _plain(path: Path) -> os.stat_result:
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_reparse_tag', 0)):
        raise _Work
    return info


def _files(folder: Path) -> Iterator[Path]:
    if not os.path.lexists(folder):
        return
    _plain(folder)
    for entry in os.scandir(folder):
        path = Path(entry.path)
        if stat.S_ISDIR(_plain(path).st_mode):
            yield from _files(path)
        else:
            yield path


def _lines(path: Path) -> list[str]:
    info = _plain(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size > MOST_BYTES:
        raise _Work
    lines = path.read_bytes().decode('utf-8', 'replace').split('\n')
    if lines.pop():  # cut short, or not written by git
        raise _Work
    return lines
