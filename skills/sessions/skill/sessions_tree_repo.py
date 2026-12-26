"""Whose repository a worktree hook works in, and what its config may start there.

The project's own `.git` is out of a chat's reach. A repository a chat made or cloned inside the project is not: its
config and hooks are that chat's word, and a hook of Claude Code runs outside its sandbox. Such a one still gets its
worktrees, but runs no hook of its own, and none is made or removed there while its config names a program for files.
Imports git_start and sessions_land_hooks alone: hooks/worktree-create.py and worktree-remove.py load it. Part of
sessions.py, one module per area."""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import git_start
import sessions_land_hooks

ALL_ITS_OWN = frozenset(('local', 'worktree'))  # git's scopes for what the repository's files say, includes too
STARTS = r'^(filter\..*\.(clean|smudge|process)|lfs\.extension\..*\.(clean|smudge)|hook\..*\.command|core\.hookspath)$'
GIT_LFS = re.compile(r'git-lfs (clean|smudge|filter-process)( --skip)?( --)?( %f)?')
HOOKS_PATH = 'core.hookspath'
NAMES_A_PROGRAM = ("the git config of {top} is not the project's own, and it names a program git would run: {names}. "
                   "{what}. Know the program? Start a session in that repository's main folder, or take the setting out "
                   'of its config (git config --unset).')
CONFIG_UNREAD = "the git config of {top} is not the project's own, and it cannot be read ({why}). {what}."
HOOKS_OFF = "hooks of {top} left out: they are not the project's own. Run by hand what you need from them."
THROUGH_A_FILE = ('{top} is reached through a `.git` that is a file or a link (a linked work tree, a submodule), which a '
                  'chat can change, and the git config it leads to names a program git would run: {names}. {what}. Know the '
                  "program? Name it in your own git config (git config --global) in place of the repository's, or, for a "
                  "linked work tree, start the session in the repository's main folder.")
HOOKS_OFF_THERE = ('hooks of {top} left out: it is reached through a `.git` that is a file or a link, which a chat can '
                   'change. Run by hand what you need from them.')


@dataclass(frozen=True)
class Repository:
    top: str
    main: Path | None  # its main work tree; None: a bare repository, or a store kept elsewhere
    store: str  # its git folder, the one its work trees share
    outer: tuple[str, ...]  # the project's own trees, when this is not one of them
    strange: frozenset[str]  # the scopes of its config a chat may have written
    settings: tuple[tuple[str, str, str], ...] = ()  # (scope, key, value) of what STARTS names; read when strange
    unread: str = ''
    is_ours: bool = False  # the project's own store, yet strange: the project has no plain `.git` folder

    def refusal(self, what: str) -> str | None:
        """Why git must not touch its files; None: go on. `what`: the caller's sentence on what is left undone."""
        if self.unread:
            return CONFIG_UNREAD.format(top=self.top, why=self.unread, what=what)
        named = [key for scope, key, value in self.settings
                 if scope in self.strange and key != HOOKS_PATH and value and not GIT_LFS.fullmatch(value)]
        words = THROUGH_A_FILE if self.is_ours else NAMES_A_PROGRAM
        return words.format(top=self.top, names=', '.join(dict.fromkeys(named)), what=what) if named else None

    def hooks(self, tree: Path | str,
              names: tuple[str, ...] = sessions_land_hooks.AT_A_TREE) -> tuple[tuple[str, ...], str | None]:
        """(git's options before its verb, a line when one of the hooks `names` was left out) for a call that makes
        `tree` or drops its branch."""
        scope, folder = next(((scope, value) for scope, key, value in reversed(self.settings) if key == HOOKS_PATH),
                             ('local', ''))  # unset: the folder in its own store
        if scope in self.strange:
            held = os.path.join(self.top, os.path.expanduser(folder)) if folder else os.path.join(self.store, 'hooks')
            is_far = folder[:1] in ('/', '\\') and folder[1:2] in ('/', '\\')  # a look would sign in to that computer
            return ((*sessions_land_hooks.STARTS_NOTHING, *sessions_land_hooks.OFF),
                    (HOOKS_OFF_THERE if self.is_ours else HOOKS_OFF).format(top=self.top)
                    if is_far or sessions_land_hooks.holds(held, names) else None)
        chosen = sessions_land_hooks.choice(self.top, tree, *self.outer, names=names)
        return chosen.options, (None if chosen.left_out is None
                                else sessions_land_hooks.LEFT_OUT.format(folder=chosen.left_out))


def look(top: Path | str) -> Repository:
    """`top`: a work tree's top level. Read anew each time: a chat can change the folder between two looks."""
    git_start.forget_places()
    here = git_start.place(top)
    main = here.common.parent if here is not None and here.common.name == '.git' else None
    store = str(here.common if here is not None else Path(top) / '.git')
    project = _own_project(top)
    strange: frozenset[str] = frozenset()
    is_one = here is not None and project is not None and project.common == here.common
    if here is None or project is None or not is_one or not _is_plain(project):
        strange = ALL_ITS_OWN
    elif here.own != here.common and os.path.lexists(here.own / 'config.worktree'):
        strange = frozenset(('worktree',))  # a linked tree's record is its chat's to write
    if not strange:
        return Repository(str(top), main, store, (), strange)
    outer = () if project is None else (str(project.top),)
    if project is not None and project.common.name == '.git':
        outer += (str(project.common.parent),)
    try:
        said = git_start.git(top, 'config', '--get-regexp', '-z', '--show-scope', STARTS)
        why = '' if said.returncode in (0, 1) else said.stderr.decode('utf-8', 'replace').strip()[:200] or 'git failed'
    except (OSError, subprocess.SubprocessError) as error:
        why = str(error)
    if why:
        return Repository(str(top), main, store, outer, strange, unread=why, is_ours=is_one)
    parts = said.stdout.decode('utf-8', 'surrogateescape').split('\0')
    cut = [(scope, entry.partition('\n')) for scope, entry in zip(parts[::2], parts[1::2])]
    rows = tuple((scope, key, value) for scope, (key, _, value) in cut)
    return Repository(str(top), main, store, outer, strange, rows, is_ours=is_one)


def _is_plain(project: git_start.Place) -> bool:
    """The project's `.git` is the store itself, a folder. A file or a link there lies in the project, so what git tells
    by it is its chat's word: it may name any store."""
    held, top = os.path.join(str(project.top), '.git'), os.path.realpath(project.top)
    return os.path.isdir(held) and len({os.path.normcase(path) for path in (
        os.path.realpath(held), os.path.join(top, '.git'), os.path.realpath(project.common))}) == 1


def _own_project(top: Path | str) -> git_start.Place | None:
    """The project's own repository: Claude Code names its folder to a hook; else the one around `top`, or `top`
    itself when there is none."""
    named = os.environ.get('CLAUDE_PROJECT_DIR')
    if named:
        return git_start.place(named)
    return git_start.place(os.path.dirname(os.path.abspath(top))) or git_start.place(top)
