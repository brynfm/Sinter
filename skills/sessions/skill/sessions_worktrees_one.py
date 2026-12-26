"""`worktrees --remove PATH`: one worktree of any kind removed, in place of a typed `git worktree remove`, which the guard
refuses: git goes through a junction or a mount in the tree and deletes what is behind it. Its branch stays."""
from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from functools import partial
from pathlib import Path

import git_start
from sessions_base import Refusal
from sessions_command_words import printed_word
from sessions_worktrees import HONEST_STATUS, _blocks, _git, _listed, _path_is_link, _real, _short, _status, _taken, _unquote, cannot_tell
from sessions_worktrees_holds import loose_entries, unseen_work
from sessions_worktrees_landed import _relation, _sessions, session_running
from sessions_worktrees_record import entry_holds, off_branch, records_of
from sessions_worktrees_remove import remove_worktree

NOT_LISTED = '{path} is no worktree of this repository: run this from a folder in it. `git worktree list` shows them.'
KEPT = '{path}: nothing removed. {why}'
MAIN_TREE = 'It is the main tree.'
LOCKED = 'It is locked ({reason}): if nobody needs that lock, git worktree unlock it, then again.'
ON_NO_BRANCH = 'Its commit {commit} is on no branch: keep it with git branch NAME {commit}, then again.'
INSIDE = 'This command runs from inside it: go to {main} first, then again.'
OWN_CHAT = ('This chat itself started there: leave it, and ask the user to close this chat and have the tree removed from '
            'another one.')
IN_USE = 'A session works there ({pids}): once it is closed, again.'
NO_GIT_FILE = ('Its .git file is missing. Move what is wanted out of the folder, take away any junction or mount in it (never what '
               'it leads to), delete the folder, then again.')
SUBMODULE = ('It holds a submodule, whose commits and edits may be nowhere else. By hand: see that they are kept, and that no '
             'junction or mount is in the tree (take such a link away, never what it leads to); then the user types git '
             'worktree remove --force in a terminal of theirs.')
CANNOT_LOOK = ('{why}. By hand: see that nothing there is uncommitted, and that no junction or mount is in it (take such a link '
               'away, never what it leads to); then the user types git worktree remove in a terminal of theirs.')
LOOSE = 'Ignored files would go with it: {files}. Move out what is wanted, delete the rest, then again.'
CHANGED = 'It has changes: {files}. Commit what is wanted on its branch, undo the rest, then again.'
PART_WAY = ('{path}: removed in part ({why}). Git no longer lists it; a program may hold a file there. Close that program and '
            'delete what is left of the folder, nothing more.')


def _changes(main: Path, path: Path) -> list[str]:
    ran = _git(git_start.Tree(main, path), *HONEST_STATUS, '--no-optional-locks', 'status', '--porcelain', '-unormal')
    return [_unquote(line[3:]) for line in ran.stdout.splitlines()] if ran.returncode == 0 else []


def _is_on_a_branch(main: Path, commit: str) -> bool:
    ran = _git(main, 'for-each-ref', '--count=1', '--contains', commit, 'refs/heads', 'refs/remotes', 'refs/tags')
    return ran.returncode == 0 and bool(ran.stdout.strip())


def _has_files(place: Path) -> bool:
    """A file of its own at any depth: what a link or a mount leads to is no part of the tree, and stays."""
    if _path_is_link(place) or os.path.ismount(place):
        return False
    if not place.is_dir():
        return True
    try:
        return any(_has_files(entry) for entry in place.iterdir())
    except OSError:
        return True


def _in_use(main: Path, path: Path, cwd: Path, env: Mapping[str, str]) -> str | None:
    if _relation(cwd, path) != 'outside':
        return INSIDE.format(main=main.as_posix())
    records, unsure = _sessions(env)
    if unsure:
        return '; '.join(unsure) + '.'
    here = [record for record in records
            if (not record.cwd or _relation(record.cwd, path) != 'outside') and session_running(record)]
    if any(record.session_id == env.get('CLAUDE_CODE_SESSION_ID') for record in here):
        return OWN_CHAT
    return IN_USE.format(pids=', '.join(f'pid {record.pid}' for record in here)) if here else None


def _would_be_lost(main: Path, path: Path) -> str | None:
    if not os.path.lexists(path / '.git'):
        return NO_GIT_FILE
    dirty, ignored = _status(main, path)
    why = cannot_tell(main, path) if dirty < 0 else ''
    if 'submodule' in why or any(os.path.lexists(record / 'modules') for record in records_of(main, path)):
        return SUBMODULE
    if why:
        return CANNOT_LOOK.format(why=why)
    if dirty:
        return CHANGED.format(files=_listed(_changes(main, path)))
    if unseen := unseen_work(main, path) + off_branch(main, path):
        return '; '.join(unseen) + '.'
    loose = [entry for entry in loose_entries(path, ignored) if _has_files(path / entry)]
    return LOOSE.format(files=_listed(loose)) if loose else None


def _listed_blocks(folder: Path) -> list[dict[str, str]]:
    listed = _git(folder, 'worktree', 'list', '--porcelain') if folder.is_dir() else None
    return _blocks(listed.stdout) if listed is not None and listed.returncode == 0 else []


def _found(cwd: Path, path: Path) -> tuple[list[dict[str, str]], dict[str, str]]:
    """By the word of the repository the command runs in. The tree's own word, which whoever works in it can write, only
    says where to run it: git runs the programs a repository's config names."""
    blocks = _listed_blocks(cwd)
    for block in blocks:
        if _real(block['worktree']) == _real(path):
            return blocks, block
    alike = [block['worktree'] for block in blocks[1:] if _real(Path(block['worktree']).name) == _real(path.name)]
    others = [] if alike else _listed_blocks(path)
    hint = f' One is called so: {alike[0]}.' if len(alike) == 1 else ''
    if others:
        python = 'python' if sys.platform == 'win32' else 'python3'
        hint = (f" By its own word it is one of {others[0]['worktree']}. If you know that repository: "
                f"cd {printed_word(others[0]['worktree'], '<that folder>')}, then {python} "
                f"{printed_word(Path(__file__).with_name('sessions.py').as_posix(), '<sessions.py>')} worktrees --remove "
                f"{printed_word(path.as_posix(), '<path>')}")
    raise Refusal(NOT_LISTED.format(path=path.as_posix()) + hint)


def run_remove(cwd: Path, given: str, env: Mapping[str, str]) -> int:
    blocks, block = _found(cwd, Path(os.path.abspath(cwd / given)))
    main, path, branch = Path(blocks[0]['worktree']), Path(block['worktree']), _short(block.get('branch'))
    shown, is_gone = path.as_posix(), not os.path.lexists(path)
    why = None
    if block is blocks[0]:
        why = MAIN_TREE
    elif 'locked' in block:
        why = LOCKED.format(reason=block['locked'] or 'no reason given')
    elif branch is None and not _is_on_a_branch(main, block['HEAD']):
        why = ON_NO_BRANCH.format(commit=block['HEAD'][:12])
    elif is_gone:
        why = '; '.join(entry_holds(main, path)) or None
    else:
        why = _in_use(main, path, cwd, env) or _would_be_lost(main, path)
    if why is not None:
        raise Refusal(KEPT.format(path=shown, why=why))
    removed = remove_worktree(partial(_git, main), path) if is_gone else _taken(main, path)
    if removed.returncode != 0:
        said, still = removed.stderr.strip()[:300], _listed_blocks(main)
        is_listed = not still or any(_real(each['worktree']) == _real(path) for each in still)
        print(KEPT.format(path=shown, why=said) if is_listed else PART_WAY.format(path=shown, why=said))
        return 1
    print(f'removed {shown}' + (' (its folder was missing: only its entry in git)' if is_gone else '')
          + (f'; branch {branch} stays' if branch else ''))
    return 0
