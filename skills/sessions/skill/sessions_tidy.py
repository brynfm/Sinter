"""tidy --empty: leftover folder trees that hold no file. Part of sessions.py.

Only `rmdir`, deepest folder first: the system refuses a folder that holds anything, so no race, clock or link can cost
a file. Files in scratch are never deleted."""

from __future__ import annotations

import os
import stat
import time
from collections.abc import Iterator, Mapping
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from sessions_base import AGREEMENT, _home, _plural, _real, Refusal
from sessions_files import project_root

# Ships off: turning it on is the user's yes to removing empty folders at EMPTY_DAYS.
REMOVE_EMPTY_FOLDERS = False
EMPTY_DAYS = 7
STOP_AFTER_SECONDS = 600  # asked between entries; a first run meets hundreds of thousands of folders, the next goes on
SYSTEM_TEMP = '/tmp'  # POSIX; tests replace it
TEST_FOLDERS = 'sinter-tests'  # testing_launch.py's --basetemp root
PROJECT_SCRATCH = ('.cache', 'scratch')
REPOSITORY_MARKS = ('.git', 'HEAD')  # HEAD: a bare repository
SWITCHED_OFF = 'Removing empty folders is switched off until the user agrees to it: only --dry-run works.'


class Found(NamedTuple):
    folders: int  # all under the place
    bare: list[str]  # to remove, parents before children


def _is_link(info: os.stat_result) -> bool:
    """A symlink, or on Windows any reparse point (junctions too): Python 3.10 and 3.11 have no is_junction."""
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & 0x400)


def _changed(info: os.stat_result) -> float:
    """A folder's last change, a file taken out of it included: one emptied a minute ago is still in use."""
    return max(info.st_mtime, info.st_ctime)  # ctime: made (Windows), last changed (POSIX)


def _long(path: str) -> str:
    """Windows' long form: test folders pass 260 characters."""
    return path if os.name != 'nt' or path.startswith('\\\\') else '\\\\?\\' + os.path.abspath(path)


def bare_folders(top: Path, cutoff: float) -> Found:
    """The folders at and under `top` with nothing but folders beneath, all unchanged since `cutoff`. A folder that
    holds a file, a link, another disk or an unreadable part keeps itself and its parents; so does a repository all it
    holds (an empty refs/ is part of it)."""
    paths, parents, keep, repository, git_folders = [_long(str(top))], [-1], [False], [False], {}
    index, disk = 0, None  # disk: the one `top` lies in, so a disk mounted on `top` itself is another
    while index < len(paths):
        path = paths[index]
        try:
            info = os.lstat(path)
            disk = os.lstat(os.path.dirname(path)).st_dev if disk is None else disk
            if _is_link(info) or info.st_dev != disk:
                raise OSError('a link, or another disk mounted here')
            keep[index] = _changed(info) >= cutoff
            with os.scandir(path) as entries:
                for entry in entries:
                    entry_info = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(entry_info.st_mode) and not _is_link(entry_info):
                        if entry.name == '.git':
                            git_folders[index] = len(paths)
                        paths.append(entry.path)
                        parents.append(index)
                        keep.append(False)
                        repository.append(False)
                    else:
                        keep[index] = True
                        repository[index] = repository[index] or entry.name in REPOSITORY_MARKS
        except OSError:  # its mark may be in the part not read
            keep[index] = repository[index] = True
        index += 1
    for index in range(len(paths) - 1, 0, -1):  # children come after their parent
        keep[parents[index]] = keep[parents[index]] or keep[index]
    for index, git_folder in git_folders.items():
        repository[index] = repository[index] or keep[git_folder]
    for index in range(1, len(paths)):
        repository[index] = repository[index] or repository[parents[index]]
        keep[index] = keep[index] or repository[parents[index]]
    return Found(len(paths), [path for path, kept in zip(paths, keep) if not kept])


def _real_folders(folder: Path) -> list[Path]:
    """A folder's own folders, sorted, links left out; none when it is a link, another user's, a repository, or
    unreadable."""
    try:
        info = os.lstat(folder)
        if _is_link(info) or (hasattr(os, 'getuid') and info.st_uid != os.getuid()):
            return []
        with os.scandir(folder) as listing:
            entries = list(listing)
        if any(entry.name in REPOSITORY_MARKS for entry in entries):
            return []
        return sorted(Path(entry.path) for entry in entries if entry.is_dir(follow_symlinks=False)
                      and not _is_link(entry.stat(follow_symlinks=False)))
    except OSError:
        return []


def _temp_folders(env: Mapping[str, str]) -> list[Path]:
    if os.name == 'nt':
        named = [env.get('CLAUDE_CODE_TMPDIR'), env.get('TEMP'), env.get('TMP')]
    else:
        named = [env.get('CLAUDE_CODE_TMPDIR'), env.get('TMPDIR'), SYSTEM_TEMP]
    return list(dict.fromkeys(Path(os.path.realpath(name)) for name in named if name))


def places(env: Mapping[str, str], project: Path) -> Iterator[tuple[str, Path]]:
    """(kind, folder) for each folder that may go. What holds them stays: a running session was told its scratchpad's
    path, and a listed folder that is missing has no effect in the Linux sandbox."""
    claude_names = [*([f'claude-{os.getuid()}'] if hasattr(os, 'getuid') else []), 'claude']
    test_roots: set[str] = set()  # one temp folder can lie in another that is named too
    for temp in _temp_folders(env):
        for name in claude_names:
            for group in _real_folders(temp / name):  # `s`, or a project
                for session in _real_folders(group):
                    for folder in _real_folders(session / 'scratchpad'):
                        yield 'Claude scratch', folder
        for parent in (temp, *(temp / name for name in claude_names)):  # a run in the sandbox has Claude's temp folder
            tests = parent / TEST_FOLDERS
            if _is_linked(parent) or str(tests) in test_roots:
                continue
            test_roots.add(str(tests))
            for test_project in _real_folders(tests):
                for folder in _real_folders(test_project):
                    yield 'Sinter test', folder
    home = _home()
    if home is not None and _real(project) == _real(home):
        return  # a home folder kept in git: ~/.cache/scratch is another program's
    if not ((project / '.git').exists() or (project / AGREEMENT).is_file()) or _is_linked(project / PROJECT_SCRATCH[0]):
        return
    for folder in _real_folders(project.joinpath(*PROJECT_SCRATCH)):
        yield 'project scratch', folder


def _is_linked(path: Path) -> bool:
    try:
        return _is_link(os.lstat(path))
    except OSError:
        return False


def _remove(folders: list[str]) -> int:
    """Removed, deepest first. One that is no longer empty, or gone, is left to the next run. A parent swapped for a
    link since the walk could cost an empty folder of the same name elsewhere, never a file: Windows has no dir_fd."""
    removed = 0
    for path in reversed(folders):
        try:
            if not _is_link(os.lstat(path)):  # swapped since the walk: rmdir on a Windows junction removes the junction
                os.rmdir(path)
                removed += 1
        except OSError:
            pass
    return removed


def run_tidy_empty(env: Mapping[str, str], now: datetime, dry_run: bool) -> int:
    """`tidy --empty`: remove folder trees without a file, untouched for EMPTY_DAYS; --dry-run only counts."""
    if not dry_run and not REMOVE_EMPTY_FOLDERS:
        raise Refusal(SWITCHED_OFF)
    cutoff = now.timestamp() - EMPTY_DAYS * 86400
    stop_at = time.monotonic() + STOP_AFTER_SECONDS
    seen: dict[str, list[int]] = {}
    stopped = False
    for kind, folder in places(env, project_root(Path.cwd())):
        if time.monotonic() > stop_at:
            stopped = True
            break
        found = bare_folders(folder, cutoff)
        counts = seen.setdefault(kind, [0, 0])
        counts[0] += found.folders
        counts[1] += len(found.bare) if dry_run else _remove(found.bare)
    if not seen:
        print('No scratch or test folder found.')
    for kind, (folders, bare) in seen.items():
        print(f'{"Would remove" if dry_run else "Removed"} {bare} of {_plural(folders, f"{kind} folder")}: no file in '
              f'them, unchanged for {EMPTY_DAYS} days.')
    if stopped:
        print(f'Stopped after {STOP_AFTER_SECONDS // 60} minutes; the next run goes on.')
    return 0
