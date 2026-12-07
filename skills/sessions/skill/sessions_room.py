"""Tree room (Pi sessions plan R7): may a new worktree of a revision be checked out: its checkout estimate under the
cap, the disk left above the free floor. One check for the WorktreeCreate hook (hooks/worktree-create.py loads this file
as it loads sessions code; missing -> it refuses: install incomplete) and a Pi session's join (plan T4b). Cap and floor
stay the hook's MAX_TREE_MB and MIN_FREE_GB: callers pass them. Stdlib only, no sessions import: the hook loads it
without sessions.py. Part of sessions.py, one module per area."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable
from typing import Any

MB = 1024 * 1024
GB = 1024 * MB
NO_LAZY_FETCH = {'GIT_NO_LAZY_FETCH': '1'}  # git 2.44+: the estimate never fetches a missing blob
SOURCE = 'hooks/worktree-create.py'  # where MAX_TREE_MB and MIN_FREE_GB are defined
LFS_POINTER = b'version https://git-lfs.github.com/spec/v1\n'  # an LFS pointer's first line (git-lfs spec v1)
LFS_POINTER_MAX = 1024  # git-lfs takes a blob as a pointer only below this size (its blobSizeCutoff)
LFS_SIZE = re.compile(rb'^size (\d+)$', re.MULTILINE)  # the pointer's line naming its file's size in bytes


class RoomRefused(Exception):
    """Why no tree can be sized or fits: the message."""


def _git(root: str, *args: str) -> subprocess.CompletedProcess[str]:
    """A git read in `root`, stdin closed (Git for Windows asks y/n on a held file only when it can read an answer)."""
    try:
        return subprocess.run(['git', *args], cwd=root, capture_output=True, text=True, encoding='utf-8',
                              errors='replace', stdin=subprocess.DEVNULL, env={**os.environ, **NO_LAZY_FETCH},
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except OSError as error:  # no git on PATH, or root gone
        raise RoomRefused(f'git could not run in {root}: {error}') from error


def megabytes(size: float) -> str:
    return f'{size / MB:,.1f} MB' if size < 10 * MB else f'{size / MB:,.0f} MB'


def checkout_bytes(root: str, rev: str, fix: str, lfs: bool = False) -> int:
    """Estimated checkout size of `rev`: the sum of its tree's blob sizes (an LFS file: its pointer, or with `lfs`, a
    tree that smudges, the size its pointer names (N-M3); a submodule: 0). Partial clone: a blob not local is never
    fetched to size it; any such blob refuses (`fix` ends that text)."""
    listed = _git(root, 'ls-tree', '-r', '-l', '-z', rev)
    if listed.returncode != 0:
        raise RoomRefused(f'git ls-tree {rev} failed in {root}: {listed.stderr.strip()}')
    total = unknown = 0
    small: list[tuple[str, int]] = []  # (object, size) of each blob small enough to be an LFS pointer
    for entry in listed.stdout.split('\0'):
        fields = entry.partition('\t')[0].split()  # mode, type, object, size (not local: BAD)
        if len(fields) != 4 or fields[1] != 'blob':
            continue  # a submodule (commit), or the empty tail
        if fields[3].isdigit():
            total += int(fields[3])
            if lfs and int(fields[3]) < LFS_POINTER_MAX:
                small.append((fields[2], int(fields[3])))
        else:
            unknown += 1
    if unknown:
        raise RoomRefused(f'refused: partial clone: sizes unknown for {unknown} files of {rev} (not local; none '
                          f'fetched to measure them); {fix}')
    named = lfs_sizes(root, sorted({item for item, _ in small})) if small else {}
    return total + sum(named[item] - size for item, size in small if item in named)


def lfs_sizes(root: str, objects: list[str]) -> dict[str, int]:
    """Object id -> the file size its LFS pointer names, for each of `objects` (local blobs) that is a pointer."""
    try:
        read = subprocess.run(['git', 'cat-file', '--batch'], cwd=root, capture_output=True,
                              input=''.join(item + '\n' for item in objects).encode('ascii'),
                              env={**os.environ, **NO_LAZY_FETCH},
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except OSError as error:
        raise RoomRefused(f'git could not run in {root}: {error}') from error
    if read.returncode != 0:
        raise RoomRefused(f'git cat-file failed in {root}: {read.stderr.decode("utf-8", "replace").strip()}')
    data, at = read.stdout, 0
    named: dict[str, int] = {}
    while (end := data.find(b'\n', at)) != -1:
        header = data[at:end].split()  # object, type, size; `<object> missing` has no size
        at = end + 1
        if len(header) != 3 or not header[2].isdigit():
            continue
        body, at = data[at:at + int(header[2])], at + int(header[2]) + 1
        found = LFS_SIZE.search(body) if body.startswith(LFS_POINTER) else None
        if found:
            named[header[0].decode('ascii')] = int(found.group(1))
    return named


def check_room(root: str, rev: str, max_tree_mb: float, min_free_gb: float, fix: str,
               disk_usage: Callable[[str], Any], lfs: bool = False) -> str | None:
    """The refusal when `rev`'s checkout is estimated over the cap, would leave its disk under the free floor, or
    cannot be sized; None: room. `fix` ends a refusal: what the caller does instead. `lfs`: as checkout_bytes."""
    try:
        estimate = checkout_bytes(root, rev, fix, lfs)
    except RoomRefused as refusal:
        return str(refusal)
    if estimate > max_tree_mb * MB:
        counted = 'tracked file bytes, LFS files at full size' if lfs else 'tracked file bytes'
        return (f'refused: the checkout of {rev} is estimated at {megabytes(estimate)} ({counted}), over the '
                f'cap of {max_tree_mb} MB (MAX_TREE_MB in {SOURCE}): {fix}')
    free = disk_usage(root).free
    if free - estimate < min_free_gb * GB:
        return (f'refused: {free / GB:,.1f} GiB free on the disk of {root}, {(free - estimate) / GB:,.1f} GiB after '
                f'this tree (estimated {megabytes(estimate)}), under the floor of {min_free_gb} GiB (MIN_FREE_GB in '
                f'{SOURCE}): {fix}')
    return None
