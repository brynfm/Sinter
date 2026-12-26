"""Is the git folder a project names its own? A `.git` file or link may name any repository of the user's, and a git config
any folder as its work tree: a command that writes hooks, git's config, the index or the exclude file asks here first."""
from __future__ import annotations

import os
from pathlib import Path

import git_start
from sessions_base import Refusal
from sessions_own_folder import is_linked

ELSEWHERE = ("this project's git config says its files lie in another folder (core.worktree), so nothing is written. Take "
             'that setting out, then again.')
MOVED_TREE = ("this project's .git names a repository that knows no worktree here, so nothing is written there. Only if you "
              'moved this worktree by hand: run git worktree repair in it, then again.')
KEPT_APART = ("this project's .git names a git folder kept elsewhere that does not say it is this project's, so nothing is "
              "written there. If no other project uses that folder: set core.worktree in its config to this project's folder, "
              'then again. If another one does: this project needs a repository of its own.')


def refuse_foreign_store(folder: Path) -> None:
    if (problem := store_problem(folder)) is not None:
        raise Refusal(problem)


def store_problem(folder: Path) -> str | None:
    """Why no command writes in the git folder `folder` names; None: it is the project's own, or there is none."""
    place = git_start.place(folder)
    if place is None:
        store = git_start.text(folder, 'rev-parse', '--git-common-dir')
        if store is None:
            return None
        store = os.path.join(folder, store)
        is_inside = _is_below(store, _holder(folder)) or _is_below(folder, store)
        is_bare = git_start.text(folder, 'rev-parse', '--is-bare-repository') == 'true'
        return (None if is_bare else ELSEWHERE) if is_inside else KEPT_APART
    named = _named_by(place.top)
    if named is None or _same(named) != _same(place.own):
        return ELSEWHERE if _is_below(place.common, _holder(folder)) else KEPT_APART
    if _same(place.own) != _same(place.common):
        return None if _knows_worktree(place) else MOVED_TREE
    if not is_linked(place.top / '.git') and _same(place.common) == _same(place.top / '.git'):
        return None
    if _is_named_as_tree(place):  # a submodule, or a git folder kept elsewhere that says so
        return None
    return KEPT_APART


def _same(path: Path | str) -> str:
    return os.path.normcase(os.path.realpath(path))


def _is_below(folder: Path | str, top: Path | str) -> bool:
    return (_same(folder) + os.sep).startswith(_same(top).rstrip(os.sep) + os.sep)


def _holder(folder: Path) -> Path:
    """The folder that holds the `.git` git found from `folder`; `folder` itself where there is none."""
    here = Path(os.path.abspath(folder))
    return next((place for place in (here, *here.parents) if os.path.lexists(place / '.git')), here)


def _named_by(top: Path) -> Path | None:
    entry = top / '.git'
    if entry.is_dir():
        return entry
    try:
        held = entry.read_text(encoding='utf-8', errors='surrogateescape').strip()
    except (OSError, ValueError):
        return None
    return top / held.removeprefix('gitdir:').strip() if held.startswith('gitdir:') else None


def _knows_worktree(place: git_start.Place) -> bool:
    try:
        with open(place.own / 'gitdir', encoding='utf-8', errors='surrogateescape') as held:
            told = os.path.join(place.own, held.read().strip())
    except (OSError, ValueError):
        return False
    # The record lies in that repository: one elsewhere can say anything.
    return _same(place.own.parent) == _same(place.common / 'worktrees') and _same(told) == _same(place.top / '.git')


def _is_named_as_tree(place: git_start.Place) -> bool:
    for name in ('config', 'config.worktree'):  # git moves the setting to the second for a sparse checkout
        tree = git_start.text(place.top, 'config', '--get', '--file', str(place.common / name), 'core.worktree')
        if tree and _same(os.path.join(place.common, tree)) == _same(place.top):
            return True
    return False
