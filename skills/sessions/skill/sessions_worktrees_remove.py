"""The one way Sinter has git remove a worktree: the links in it go first, so git deletes nothing outside it.

Git for Windows takes a junction, or a volume mounted in a folder, for a plain folder: `git worktree remove` enters it
and deletes the files behind it. Linux and macOS: git leaves a symlink's target alone, but enters a mount.
Standard library only: hooks/worktree-remove.py comes here through sessions_worktrees."""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

LINK_STAYS = 113  # remove_worktree's exit code when it never started git: no code git gives
NAME_SURROGATE = 0x20000000  # the reparse tag bit of every entry that stands for another place (junction, symlink, mount)
MOUNTS = Path('/proc/self/mountinfo')
MOUNTED = 'something is mounted in it, at {place}: unmount that first'
HELD = 'a program may hold a file there: close it, then delete the folder'


class LinkStays(OSError):
    """A link or mount under the tree that cannot go first: the tree stays whole."""


def remove_worktree(run: Callable[..., subprocess.CompletedProcess], tree: Path | str,
                    *options: str) -> subprocess.CompletedProcess:
    """`git worktree remove OPTIONS TREE` by `run` (git's words in, its result out; it runs in another tree of the
    repository), once no link is left in the tree. One that stays: nothing deleted, exit LINK_STAYS, stderr says which.
    `--force`: the caller has just looked for work in the tree, or it is Sinter's own."""
    if not os.path.isabs(tree):  # git would read it from another folder than this look does
        raise ValueError(f'remove_worktree needs a full path: {tree}')
    gone: list[str] = []
    try:
        _links_away(None if '--force' in options else run, os.path.normpath(tree), gone)
    except OSError as error:
        why = str(error) if isinstance(error, LinkStays) else f'its folders could not be read ({error})'
        return subprocess.CompletedProcess(['git', 'worktree', 'remove', str(tree)], LINK_STAYS, '',
                                           f'no file deleted: {why}{_named(gone)}')
    # left open: a link made from here on, while git walks the tree, is not seen
    removed = run('worktree', 'remove', *options, str(tree))
    if removed.returncode != 0 and gone and isinstance(removed.stderr, str):
        removed.stderr = f'{_named(gone)[2:]}; {removed.stderr.strip()}'  # first: callers cut a long reason
    return removed


def delete_folder(tree: Path) -> str:
    """A worktree folder git no longer lists, deleted; why it stays, else ''. Python's delete leaves a junction's target
    alone but enters a mount."""
    try:
        if sys.platform != 'win32' and (mounted := _mounts_in(os.path.realpath(tree))):
            return MOUNTED.format(place=mounted[0])
    except OSError as error:
        return f'its folders could not be read ({error})'
    shutil.rmtree(tree, ignore_errors=True)
    return HELD if tree.exists() else ''


def _named(gone: Sequence[str]) -> str:
    return f"; links taken away: {', '.join(gone[:3])}{', ...' if len(gone) > 3 else ''}" if gone else ''


def _links_away(asked: Callable[..., subprocess.CompletedProcess] | None, tree: str, gone: list[str]) -> None:
    """Fills `gone` with the names of the links taken away. All are found, and none that must stay, before the first
    goes. `asked`: git, for a removal without --force: a link gone from the place of something tracked is a deletion
    to it, and it would refuse a tree already changed."""
    root = _long(tree) if sys.platform == 'win32' else tree
    try:
        if _is_link(os.lstat(root)):
            raise LinkStays('the worktree folder is itself a link')
    except (FileNotFoundError, NotADirectoryError):
        return  # git drops its entry alone
    if sys.platform != 'win32':
        if mounted := _mounts_in(os.path.realpath(tree)):
            raise LinkStays(MOUNTED.format(place=mounted[0]))
        return
    links = [(path, os.path.relpath(path, root).replace(os.sep, '/'), info) for path, info in _links_in(root)]
    if links and asked:
        tracked = _tracked(asked, tree)
        for _, name, _ in links:
            if any(path == name or path.startswith(name + '/') for path in tracked):
                raise LinkStays(f'{name} is a link where the repository tracks something: delete the folder by hand')
    for path, name, info in links:
        try:
            (os.rmdir if info.st_file_attributes & stat.FILE_ATTRIBUTE_DIRECTORY else os.unlink)(path)
        except OSError as error:
            raise LinkStays(f'the link {name} could not be taken away ({error.strerror or error})') from None
        if os.path.lexists(path):
            raise LinkStays(f'the link {name} is still there')
        gone.append(name)


def _is_link(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        and info.st_reparse_tag & NAME_SURROGATE)


def _long(path: str) -> str:
    """Past Windows' 260 characters too: a link that deep is not to be missed."""
    if path.startswith('\\\\?\\'):
        return path
    return '\\\\?\\UNC\\' + path[2:] if path.startswith('\\\\') else '\\\\?\\' + path


def _links_in(root: str) -> Iterator[tuple[str, os.stat_result]]:
    """Every link under `root`, none entered. A folder that cannot be read raises: a link in it would be missed."""
    folders = [root]
    while folders:
        with os.scandir(folders.pop()) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                if _is_link(info):
                    yield entry.path, info
                elif stat.S_ISDIR(info.st_mode):
                    folders.append(entry.path)


def _tracked(run: Callable[..., subprocess.CompletedProcess], tree: str) -> list[str]:
    listed = run('-C', tree, 'ls-files', '-z')
    if listed.returncode != 0:
        raise LinkStays('git ls-files failed: cannot tell what the repository tracks')
    text = listed.stdout if isinstance(listed.stdout, str) else listed.stdout.decode('utf-8', 'replace')
    return text.split('\0')


def _mounts_in(tree: str) -> Sequence[str]:
    try:
        return mounts_below(MOUNTS.read_text(encoding='utf-8', errors='surrogateescape'), tree)
    except OSError:  # no such list (macOS): each folder asked
        return [path for path, _, _ in os.walk(tree, onerror=_unread) if path != tree and os.path.ismount(path)]


def _unread(error: OSError) -> None:
    raise error


def mounts_below(mountinfo: str, tree: str) -> list[str]:
    """The mount points at or under `tree` in the text of /proc/self/mountinfo (field 5; space, tab, newline and
    backslash written as octal). A bind mount of the same disk shows only here."""
    points = []
    for line in mountinfo.splitlines():
        fields = line.split(' ')
        if len(fields) > 4:
            point = fields[4]
            for octal, char in (('\\040', ' '), ('\\011', '\t'), ('\\012', '\n'), ('\\134', '\\')):
                point = point.replace(octal, char)
            points.append(point)
    return [point for point in points if point == tree or point.startswith(tree.rstrip('/') + '/')]
