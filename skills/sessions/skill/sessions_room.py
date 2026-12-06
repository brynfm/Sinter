"""Tree room (Pi sessions plan R7): may a new worktree of a revision be checked out: its checkout estimate under the
cap, the disk left above the free floor. One check for the WorktreeCreate hook (hooks/worktree-create.py loads this file
as it loads sessions code; missing -> it refuses: install incomplete) and a Pi session's join (plan T4b). Cap and floor
stay the hook's MAX_TREE_MB and MIN_FREE_GB: callers pass them. Stdlib only, no sessions import: the hook loads it
without sessions.py. Part of sessions.py, one module per area."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from typing import Any

MB = 1024 * 1024
GB = 1024 * MB
NO_LAZY_FETCH = {'GIT_NO_LAZY_FETCH': '1'}  # git 2.44+: the estimate never fetches a missing blob
SOURCE = 'hooks/worktree-create.py'  # where MAX_TREE_MB and MIN_FREE_GB are defined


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


def checkout_bytes(root: str, rev: str, fix: str) -> int:
    """Estimated checkout size of `rev`: the sum of its tree's blob sizes (an LFS file: its pointer; a submodule: 0).
    Partial clone: a blob not local is never fetched to size it; any such blob refuses (`fix` ends that text)."""
    listed = _git(root, 'ls-tree', '-r', '-l', '-z', rev)
    if listed.returncode != 0:
        raise RoomRefused(f'git ls-tree {rev} failed in {root}: {listed.stderr.strip()}')
    total = unknown = 0
    for entry in listed.stdout.split('\0'):
        fields = entry.partition('\t')[0].split()  # mode, type, object, size (not local: BAD)
        if len(fields) != 4 or fields[1] != 'blob':
            continue  # a submodule (commit), or the empty tail
        if fields[3].isdigit():
            total += int(fields[3])
        else:
            unknown += 1
    if unknown:
        raise RoomRefused(f'refused: partial clone: sizes unknown for {unknown} files of {rev} (not local; none '
                          f'fetched to measure them); {fix}')
    return total


def check_room(root: str, rev: str, max_tree_mb: float, min_free_gb: float, fix: str,
               disk_usage: Callable[[str], Any]) -> str | None:
    """The refusal when `rev`'s checkout is estimated over the cap, would leave its disk under the free floor, or
    cannot be sized; None: room. `fix` ends a refusal: what the caller does instead."""
    try:
        estimate = checkout_bytes(root, rev, fix)
    except RoomRefused as refusal:
        return str(refusal)
    if estimate > max_tree_mb * MB:
        return (f'refused: the checkout of {rev} is estimated at {megabytes(estimate)} (tracked file bytes), over the '
                f'cap of {max_tree_mb} MB (MAX_TREE_MB in {SOURCE}): {fix}')
    free = disk_usage(root).free
    if free - estimate < min_free_gb * GB:
        return (f'refused: {free / GB:,.1f} GiB free on the disk of {root}, {(free - estimate) / GB:,.1f} GiB after '
                f'this tree (estimated {megabytes(estimate)}), under the floor of {min_free_gb} GiB (MIN_FREE_GB in '
                f'{SOURCE}): {fix}')
    return None
