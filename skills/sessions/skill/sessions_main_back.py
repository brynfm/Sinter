"""`main-back`: the coordinator puts the project's main folder back on `main`, once a look proves nothing is lost: no
operation under way, no uncommitted change or unheld file the switch would touch, every commit left behind still on a
branch. After the switch the files are looked at again: git leaves one behind that another program holds open. The
guards refuse the typed git line for everyone. Part of sessions.py, one module per area."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import git_start
import sessions_land_worktree as worktree
from sessions_coordination import project_coordinator
from sessions_land_ignored import nothing_in_the_way
from sessions_land_state import LandError, _text, common_dir, land_lock, main_tree, read_record, run_git
from sessions_store import sanitize

COMMAND = 'main-back'
TARGET, TARGET_REF = 'main', 'refs/heads/main'
SHORT = 12
NAMES_SHOWN = 10
# In the main tree's git folder: an operation stopped mid-way, or a git at work (a lock)
UNDER_WAY = ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply', 'sequencer', 'BISECT_LOG',
             'index.lock', 'HEAD.lock')
HONEST = ('-c', 'core.fsmonitor=false')  # a monitor that misses an edit: git would write over it
SWITCH = (*HONEST, 'switch', '--quiet', '--no-guess', '--no-overwrite-ignore', '--no-recurse-submodules',
          TARGET)
ONLY_COORDINATOR = ("REFUSED: only the project's coordinator, from its own session, puts the main folder back. Send "
                    'it one line. Nothing changed.')
LED_AWAY = 'REFUSED: {name} is set here: git would look at another folder. Unset it. Nothing changed.'
OPERATION = 'REFUSED: {name} is in the git folder of {main}: an operation is under way there. Nothing changed.'
BATCH_OPEN = 'REFUSED: a batch is open on the branch the main folder is on: land --close it first. Nothing changed.'
NO_MAIN = 'REFUSED: this project has no local branch `main`. Nothing changed.'
UNHELD = ('REFUSED: no branch holds {sha}, which the main folder is on: name it first (git branch NAME {sha}). Nothing '
          'changed.')
TOUCHED = ('REFUSED: uncommitted changes in files that differ on main; their owner commits or moves them first. '
           'Nothing changed.\n{names}')
MOVED_ON = 'REFUSED: the main folder moved to another commit during the look: run it again. Nothing changed.'
FAILED = 'REFUSED: git switch failed: {why}. {main} is on {where}; no file changed.'
HALF_MOVED = ('HALF MOVED: git switch failed: {why}. {main} is on {where}, but the files below are not as {where} has '
              'them. Nothing is lost: main and {where} hold both versions. Commit nothing there. Take away the cause '
              '(a program with a file or folder open, a lock, a hook), then give each file the version of {where} back '
              '(git restore --source=HEAD --staged --worktree -- FILE; delete one that {where} does not have).\n{names}')
LEFT_BEHIND = ('NOT DONE: {main} is on main, but the files below still have the version of {where}: another program '
               'has them open. Nothing is lost: {where} holds them. Commit nothing there. Close that program, then '
               'give each file its version on main back (git restore -- FILE; delete one that main does not have).'
               '\n{names}')


def run_main_back(folder: Path, dry_run: bool, now: datetime) -> int:
    """`main-back [--dry-run]`: exit 0 on main (or there already), 1 refused, or the switch failed or left files
    behind, 2 no main folder here or a question git could not answer, 75 a landing is under way."""
    try:
        away = next((name for name in os.environ if name.upper() in git_start.LEADING_AWAY), None)
        if away is not None:
            raise LandError(1, LED_AWAY.format(name=away))
        main = _main(folder)
        coordinator = project_coordinator(main)
        if coordinator is None or not worktree.coordinator_here(coordinator):
            raise LandError(1, ONLY_COORDINATOR)
        common = common_dir(main)
        with land_lock(common, COMMAND, now):
            print(_put_back(main, common, dry_run))
    except LandError as error:
        print(str(error))
        return error.code
    return 0


def _main(folder: Path) -> Path:
    try:
        return main_tree(folder)
    except LandError as error:
        raise LandError(error.code, str(error).replace('Run land from', f'Run {COMMAND} from', 1)) from None


def _put_back(main: Path, common: Path, dry_run: bool) -> str:
    """The look, then the switch; the line to print. Under the landing lock."""
    name = next((each for each in UNDER_WAY if _is_there(main, each)), None)
    if name is not None:
        raise LandError(1, OPERATION.format(name=name, main=main))
    if read_record(common) is not None:
        raise LandError(1, BATCH_OPEN)
    where = _branch(main)
    if where == TARGET_REF:
        return 'The main folder is on main already.'
    if run_git(main, 'rev-parse', '-q', '--verify', f'{TARGET_REF}^{{commit}}').returncode != 0:
        raise LandError(1, NO_MAIN)
    left = _commit(main)
    holder = where if where.startswith('refs/heads/') else _text(_git(
        main, 'for-each-ref', '--count=1', '--format=%(refname)', f'--contains={left}', 'refs/heads/'))
    if not holder:
        raise LandError(1, UNHELD.format(sha=left))
    holder = sanitize(holder.removeprefix('refs/heads/'))
    moved = _names(main, 'HEAD', TARGET_REF)
    only_left, only_main = (_names(main, f'--diff-filter={kind}', 'HEAD', TARGET_REF) for kind in 'DA')
    touched = _touched(moved, _names(main, 'HEAD') | _names(main, '--cached', 'HEAD'))
    if touched:
        raise LandError(1, TOUCHED.format(names='\n'.join(_shown(touched))))
    nothing_in_the_way(main, TARGET_REF, COMMAND)
    said = f'{len(moved)} files differ; {holder} keeps the commits left behind (the folder was at {left[:SHORT]}).'
    if dry_run:
        return f'Dry run: would put {main} back on main. {said}'
    if (_branch(main), _commit(main)) != (where, left):  # a commit made meanwhile on no branch would be lost
        raise LandError(1, MOVED_ON)
    switched = run_git(main, *SWITCH, mutating=True)
    is_back = _branch(main) == TARGET_REF  # the exit code tells of a hook that ran after the switch too
    unlike = _unlike(main, moved, only_left if is_back else only_main)
    if is_back and not unlike:
        return f'{main} is on main again. {said}'
    why = ' '.join(sanitize(_text(switched.stderr)).split()) or 'no reason given'
    message = LEFT_BEHIND if is_back else HALF_MOVED if unlike else FAILED
    was_on = holder if where.startswith('refs/heads/') else f'commit {left[:SHORT]}'
    raise LandError(1, message.format(why=why, main=main, where=was_on, names='\n'.join(_shown(unlike))))


def _branch(main: Path) -> str:
    """The ref the main folder is on; '' = none."""
    return _text(run_git(main, 'symbolic-ref', '-q', 'HEAD').stdout)


def _commit(main: Path) -> str:
    return _git(main, 'rev-parse', '--verify', 'HEAD^{commit}').decode('ascii').strip()


def _touched(moved: set[str], changed: set[str]) -> list[str]:
    """The changed files the switch would replace: at a path that differs, or above or below one (a file only staged
    goes without a word where main has a file for its folder). Letter case aside: Windows and macOS."""
    ends = {name.lower() for name in moved}
    folders = {above for name in ends for above in _above(name)}
    return sorted(name for name in changed
                  if name.lower() in ends | folders or not ends.isdisjoint(_above(name.lower())))


def _above(name: str) -> list[str]:
    parts = name.split('/')
    return ['/'.join(parts[:count]) for count in range(1, len(parts))]


def _unlike(main: Path, moved: set[str], gone: set[str]) -> list[str]:
    """The files of `moved` that are not as HEAD has them; `gone`: those HEAD does not have. None was changed before
    the switch. A folder at such a path is HEAD's own, or a submodule's: git leaves submodules as they are."""
    there = {name.lower() for name in moved - gone}  # one renamed in letter case only is still found on the disk
    left = {name for name in gone if name.lower() not in there
            and (os.path.isfile(main / name) or os.path.islink(main / name))}
    files = '--ignore-submodules=all'  # after the option of _names: the last one counts
    return sorted(left | moved & (_names(main, files, 'HEAD') | _names(main, files, '--cached', 'HEAD')))


def _is_there(main: Path, name: str) -> bool:
    """A file of the main tree's own git folder (`rev-parse --git-path`: wherever git keeps it)."""
    return (main / _text(_git(main, 'rev-parse', '--git-path', name))).exists()


def _names(main: Path, *what: str) -> set[str]:
    listed = _git(main, *HONEST, 'diff', '--name-only', '-z', '--no-renames', '--no-ext-diff', '--ignore-submodules=none', *what,
                  '--').split(b'\0')
    return {name.decode('utf-8', errors='surrogateescape') for name in listed if name}


def _shown(names: list[str]) -> list[str]:
    more = [f'  and {len(names) - NAMES_SHOWN} more'] if len(names) > NAMES_SHOWN else []
    return [*(f'  {" ".join(sanitize(name).split())}' for name in names[:NAMES_SHOWN]), *more]


def _git(main: Path, *args: str) -> bytes:
    ran = run_git(main, *args)
    if ran.returncode != 0:
        raise LandError(2, f'git {" ".join(args[:3])} failed in {main}: {" ".join(sanitize(_text(ran.stderr)).split())}')
    return bytes(ran.stdout or b'')
