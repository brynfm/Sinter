"""Whose hooks git may run while Sinter merges, rebases or makes a work tree: only those from a folder no commit can
change. A project whose core.hooksPath lies in its own tree (husky, `.githooks`) would run a hook the landed branch
itself brings. The hooks folder in main's `.git` and a user's own outside the project run as ever.
Imports git_start alone: the worktree hooks load this file too. Part of sessions.py, one module per area."""
from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import git_start

LEFT_OUT = ('Hooks in {folder} left out here: that folder lies in the project, where a commit can change it, so git '
            'ran none of them. Run by hand what you need from them.')
STARTS_NOTHING = ('-c', 'core.fsmonitor=false')
OFF = ('-c', f'core.hooksPath={git_start.NOWHERE}')
AT_A_TREE = ('post-checkout', 'post-index-change', 'reference-transaction')  # git's, when a work tree is made
AT_A_BRANCH = ('reference-transaction',)  # git's, when a branch is deleted
AT_A_LANDING = (*AT_A_TREE, 'pre-rebase', 'post-rewrite', 'pre-merge-commit', 'post-merge', 'prepare-commit-msg',
                'commit-msg', 'pre-commit', 'post-commit', 'applypatch-msg', 'pre-applypatch', 'post-applypatch')
LANDING_TREES = 'sinter-land'  # sessions_land_branch.RECORD_FOLDER: trees of a landed branch, inside the store
_told: set[str] = set()


@dataclass(frozen=True)
class Choice:
    options: tuple[str, ...]  # git's, before its verb
    left_out: str | None = None  # the hooks folder git would have used, when a hook for the call is in it
    project: str = ''  # its main tree

    def tell(self) -> None:
        """One line a project and run; stderr: a hook's stdout is its answer."""
        if self.left_out is not None and self.project not in _told:
            _told.add(self.project)
            print(LEFT_OUT.format(folder=self.left_out), file=sys.stderr)


@dataclass(frozen=True)
class _Where:
    top: str  # the work tree git runs in: a relative core.hooksPath counts from there
    main: str | None  # None: a bare repository, or a store kept elsewhere
    store: str


def choice(folder: Path | str, *trees: Path | str, tree: git_start.Tree | None = None,
           env: Mapping[str, str] | None = None, names: tuple[str, ...] = AT_A_LANDING) -> Choice:
    """For a merge, a rebase or a `worktree add` in `folder`. `trees`: more work trees a chat writes in, the one to be
    made too. `tree`: `folder` judged by main's record. `names`: the hooks git has for that call. What cannot be
    settled runs no hook."""
    where = _where(folder, tree)
    named = None if where is None else _named(where, folder, tree, env)
    if where is None or named is None:
        return Choice((*STARTS_NOTHING, *OFF))
    hooks = _from(where.top, named)
    # before the store: a landing's own tree lies in there
    linked = [root for root in (where.top, *trees) if where.main is None or not _is_same(root, where.main)]

    def is_out_of_reach(place: str) -> bool:
        return not any(_below(form, root) is not None for form in _forms(place) for root in linked) and (
            _is_kept(place, where.store)
            or where.main is None or all(_below(form, where.main) is None for form in _forms(place)))
    # git counts a relative folder from the tree it stands in: the one just made too
    places = (hooks, *(_from(root, named) for root in trees if not _is_in_its_git_file(root, named)))
    within = next((place for place in places if not is_out_of_reach(place)), None)
    if within is None:
        return Choice(STARTS_NOTHING)
    has_one = holds(hooks, names) or holds(within, names)
    return Choice((*STARTS_NOTHING, *OFF), within if has_one else None, where.main or where.top)


def holds(folder: str, names: tuple[str, ...]) -> bool:
    """One of the hooks `names` lies in `folder`; husky's `_` has a file for each, which runs the one beside `_`."""
    place = os.path.dirname(folder) if os.path.basename(folder) == '_' else folder
    return any(os.path.isfile(os.path.join(place, name)) for name in names)


def tree_folders(main: Path) -> tuple[str, ...]:
    """Main's hooks folder where it lies in the tree, as an entry of PROTECTED_BRANCH: a landing that changes it changes
    what git starts. `<folder>/_` is husky's: its files run the ones beside it."""
    where = _where(main, None)
    named = None if where is None else _named(where, main, None, None)
    if where is None or named is None:
        return ()
    hooks = _from(where.top, named)
    found = []
    for form in _forms(hooks):
        below = _below(form, where.top)
        if below is not None and _below(form, where.store) is None:
            below = below[:-1].rstrip('/') if below == '_' or below.endswith('/_') else below
            found.append(f'{below or "*"}/')
    return tuple(dict.fromkeys(found))


def _where(folder: Path | str, tree: git_start.Tree | None) -> _Where | None:
    if tree is not None:
        main = os.path.abspath(tree.main)
        return _Where(os.path.abspath(tree.folder), main, os.path.join(main, '.git'))
    place = git_start.place(folder)
    if place is None:
        return None
    if place.own == place.common:
        return _Where(str(place.top), str(place.top), str(place.common))
    return _Where(str(place.top), str(place.common.parent) if place.common.name == '.git' else None, str(place.common))


def _from(root: Path | str, named: str) -> str:
    return os.path.normpath(os.path.join(root, named))


def _named(where: _Where, folder: Path | str, tree: git_start.Tree | None,
           env: Mapping[str, str] | None) -> str | None:
    """The hooks folder git would use, as the config names it; None: it cannot be told, or an empty name."""
    try:
        said = git_start.git(folder, 'config', '--get', '--type=path', 'core.hooksPath', tree=tree, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    if said.returncode == 1:  # not set
        return os.path.join(where.store, 'hooks')
    named = os.fsdecode(said.stdout).rstrip('\r\n')
    return named if said.returncode == 0 and named else None


def _is_in_its_git_file(root: Path | str, named: str) -> bool:
    """A relative `.git/hooks`, seen from a tree still to be made: its `.git` will be a file, so no hook lies there."""
    return not os.path.isabs(named) and Path(os.path.normpath(named)).parts[:1] == ('.git',) and not os.path.lexists(root)


def _is_kept(hooks: str, store: str) -> bool:
    """In the store by its name and past every link: `.git/hooks` may be a link into the project. The landing trees in
    there hold a branch's files."""
    below = [_below(form, store) for form in _forms(hooks)]
    return all(rest is not None and rest.split('/')[0].lower() != LANDING_TREES for rest in below)


def _forms(path: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys((os.path.abspath(path), os.path.realpath(path))))


def _is_same(first: Path | str, second: Path | str) -> bool:
    names, others = ({os.path.normcase(form) for form in _forms(str(path))} for path in (first, second))
    if names & others:
        return True
    try:  # another case or a short name of the same folder
        return os.path.samefile(first, second)
    except (OSError, ValueError):
        return False


def _below(path: str, root: Path | str) -> str | None:
    """`path` from `root` on, with `/`, '' for `root` itself; None: not in it."""
    whole = Path(path)
    for above in (whole, *whole.parents):
        if _is_same(above, root):
            rest = whole.relative_to(above).as_posix()  # by the text: os.path.relpath raises for `nul`
            return '' if rest == '.' else rest
    return None
