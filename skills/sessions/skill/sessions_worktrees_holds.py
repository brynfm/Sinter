"""What a worktree holds that its removal would take without git saying so: edits to files git is told to skip, another
worktree inside it, a repository in an ignored build folder, what only git's record of it holds (_record). Every cleaner asks here (sessions_worktrees, _landed, _pi,
hooks/worktree-remove.py). What a Codex chat left there, which only _landed lets go. Part of sessions.py, one module per area."""
from __future__ import annotations

import importlib.util
import os
import re
import stat
import sys
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType

import git_start
from chat_hook import CHAT_KEY, HANDOFFS, USED_NOTE
from sessions_worktrees import _blocks, _entry_is_link, _failed, _git, _is_build, _listed
from sessions_worktrees_fetched import is_only_fetched
from sessions_worktrees_record import own_work

UNSEEN = ('files git skips checking (skip-worktree or assume-unchanged): {files}; git update-index --no-skip-worktree '
          'or --no-assume-unchanged FILE shows their edits')
CHAT_RECORDS = ('.claude', 'session-roles', 'tests')  # testing_fold.TREE_PARTS; its two files are named below
CHAT_FILE = re.compile(rf"{re.escape('/'.join(HANDOFFS))}/{CHAT_KEY.pattern}/(handoff\.md|{USED_NOTE.pattern})"
                       rf"|{re.escape('/'.join(CHAT_RECORDS))}/(runs\.jsonl|records\.lock)")
CHAT_IDLE_DAYS = 7  # no session record shows a Codex chat: the age of its files and their folders says that it left
LONGEST_PATH = 259  # Windows: git without core.longpaths deletes no longer one, and leaves half a tree
CHAT_THERE = "a Codex chat's handoff note or test records, written in the last {days} days: {files}"
NOT_KEPT = "a Codex chat's test records could not be copied into the project's: {folder}"


def unseen_work(main: Path, tree: Path) -> list[str]:
    """Why the tree stays though git status calls it clean; [] = nothing in the way."""
    return _marked_files(tree) + _inner_worktrees(main, tree) + own_work(main, tree)


def _marked_files(tree: Path) -> list[str]:
    """Why a tree stays whose files are marked skip-worktree (`S`) or assume-unchanged (a lowercase tag): git status and
    git worktree remove's own check see no edit of theirs (review B-6)."""
    ran = _git(tree, 'ls-files', '-v', '-z')
    if ran.returncode != 0:
        return [_failed(ran, 'git ls-files')]
    marked = [entry[2:] for entry in ran.stdout.split('\0') if entry[:1] == 'S' or entry[:1].islower()]
    held = [name for name in marked if not _is_absent(tree, name)]
    return [UNSEEN.format(files=_listed(held))] if held else []


def _is_absent(tree: Path, name: str) -> bool:
    """A marked file not on disk (a sparse checkout) has nothing to lose. A name the decoding may have changed, or any
    other error, is no proof of that."""
    if '\ufffd' in name or '\n' in name:
        return False
    try:
        os.lstat(tree / name)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except (OSError, ValueError):
        pass
    return False


def loose_entries(tree: Path, ignored: Sequence[str]) -> list[str]:
    """The ignored entries a removal must not take unasked: those that are no build output by name, and a build folder
    with a repository or worktree in it, whose commits and edits may be nowhere else (a fetched one's are elsewhere)."""
    return [entry for entry in ignored
            if not _is_build(entry) or entry.endswith('/') and _holds_repository(tree / entry)]


def chat_entries(main: Path, tree: Path, entries: Sequence[str]) -> tuple[list[str], list[str]]:
    """Of `entries` (loose_entries'): (those that hold nothing but a Codex chat's handoff notes and test records, those
    of them written in the last CHAT_IDLE_DAYS). A landed tree may go with the first, never with the second."""
    oldest = time.time() - CHAT_IDLE_DAYS * 86400
    written = {entry: when for entry in entries if (when := _chat_written(main, tree, entry)) is not None}
    return list(written), [entry for entry, when in written.items() if when > oldest]


def _chat_written(main: Path, tree: Path, entry: str) -> float | None:
    """When `entry` last changed, its folders too: a note given back to its chat is renamed, its own time kept. None:
    another file or a link in it, a folder that cannot be read, a path git may fail to delete."""
    newest, left = 0.0, [entry.rstrip('/')]
    try:
        while left:
            name = left.pop()
            info = os.lstat(tree / name)
            newest = max(newest, info.st_mtime)
            if sys.platform == 'win32' and len(str(tree / name)) > LONGEST_PATH and not _takes_long_paths(main, tree):
                return None
            if stat.S_ISDIR(info.st_mode) and not getattr(info, 'st_reparse_tag', 0):
                left += [f'{name}/{inner}' for inner in os.listdir(tree / name)]
            elif not (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and CHAT_FILE.fullmatch(name)):
                return None
    except (OSError, ValueError):
        return None
    return newest


def _takes_long_paths(main: Path, tree: Path) -> bool:
    return _git(git_start.Tree(main, tree), 'config', '--type=bool', 'core.longpaths').stdout.strip() == 'true'


def keep_chat_records(main: Path, tree: Path, env: Mapping[str, str]) -> str:
    """The test records a Codex chat left in `tree` into the project's own, as the chat's next start would; why they are
    not there, else ''."""
    if not tree.joinpath(*CHAT_RECORDS).is_dir():
        return ''
    from sessions_rename import testing_module  # function level: a removal hook loads this module
    testing = testing_module(env)
    folding, folder, now = folding_module(testing), testing.record_dir(main, env), datetime.now(timezone.utc)
    folding.fold(tree, folder, now)
    return '' if folding.is_folded(tree, folder, now) else NOT_KEPT.format(folder=folder.as_posix())


def folding_module(testing: ModuleType) -> ModuleType:
    """The testing_fold.py beside `testing`."""
    spec = importlib.util.spec_from_file_location('sinter_testing_fold',
                                                  Path(str(testing.__file__)).with_name('testing_fold.py'))
    assert spec is not None and spec.loader is not None
    folding = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(folding)
    return folding


def _holds_repository(folder: Path) -> bool:
    """A `.git` at any depth, links not followed, but for a repository a build only fetched; True too when a folder cannot be
    read."""
    folders = [str(folder)]
    try:
        while folders:
            with os.scandir(folders.pop()) as entries:
                for entry in entries:
                    if entry.name.lower() == '.git':
                        if is_only_fetched(Path(entry.path).parent):
                            continue
                        return True
                    if entry.is_dir(follow_symlinks=False) and not _entry_is_link(entry):
                        folders.append(entry.path)
    except OSError:
        return True
    return False


def _inner_worktrees(main: Path, tree: Path) -> list[str]:
    """Why a tree stays with another worktree of the repository in it: a removal takes that one's edits too. One
    whose folder is gone, still on git's list, has none."""
    listed = _git(main, 'worktree', 'list', '--porcelain')
    if listed.returncode != 0:
        return [_failed(listed, 'git worktree list')]
    own = os.path.normcase(os.path.realpath(tree))
    inner = [block['worktree'] for block in _blocks(listed.stdout) if 'worktree' in block
             and os.path.normcase(os.path.realpath(block['worktree'])).startswith(own + os.sep)
             and os.path.lexists(block['worktree'])]
    return [f'another worktree lies in it: {_listed(inner)}'] if inner else []
