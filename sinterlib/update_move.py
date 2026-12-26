"""`sinter.py update --apply`: after the plan's checks pass (update.survey), move this clone onto origin's line, then
reinstall from it. Steps as in the update spec's Move section; the tree was clean at the guard, so every failure stops
with an undo that loses nothing: a replaced history first gets a backup branch at the old HEAD."""
from __future__ import annotations

import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from sinterlib import config, main_tool, proven, update, update_check
from sinterlib.own_command import sinter_command
from sinterlib.process import pass_through_kwargs, Ran

ALREADY_RUNNING = 'An update is already running.'
NO_LOCK = ('Refused: the lock {path} could not be made ({error}), so an update running at the same time would go unseen. '
           'Check that you can write to that folder, then run this again. Nothing changed.')
STATUS_SHOWN = 10  # lines of git status --short in a failure report
GIT_SHOWN = 5  # lines of git's own message in a failure report (the files it names follow its first line)
NO_BRANCH_MOVED = ' No branch moved.'
REPLACED = 'History on origin was replaced; your old line is kept as branch {name}.'


class Stopped(Exception):
    """A move step failed or is still running: the update stops before the install. Message already printed when
    empty."""


def run_install(clone: Path, harness: str, env) -> int:
    """`sinter.py install --apply --harness <h>` from the updated clone, in a new process: this one holds the old
    modules. Same env the survey read the records under. Output passes through."""
    command = [sys.executable, str(clone / 'sinter.py'), 'install', '--apply', '--harness', harness]
    return subprocess.run(command, cwd=clone, env=dict(env), **pass_through_kwargs()).returncode


def apply(clone: Path, env, run_install=run_install, now=datetime.now) -> int:
    """One apply at a time (a lock beside the check's): survey, move, install. Exit: 1 when another apply runs, on a
    refusal or a failed move (no install then), or when a tool's install failed (the others still ran)."""
    try:
        lock = update_check.take_apply_lock(env, datetime.now(timezone.utc))
    except OSError as error:
        print(NO_LOCK.format(path=config.posix(update_check.apply_lock_path(env)), error=error.strerror or error))
        return 1
    if lock is None:
        print(ALREADY_RUNNING)
        return 1
    try:
        return _apply(clone, env, run_install, now)
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def _apply(clone: Path, env, run_install, now) -> int:
    try:
        situation, harnesses = update.survey(clone, env)
    except config.Refusal as refusal:
        print(refusal)
        return 1
    if situation.kind == 'ahead':
        print(update.AHEAD)
        return 0
    if situation.kind == 'current':
        print(update.UP_TO_DATE.format(short=situation.target[:7]))
        _finish_current(clone, env, situation)
    else:
        try:
            _fetch(clone, env, situation)
            _move(clone, env, situation, now)
        except config.Refusal as refusal:  # each before the first branch moves
            print(refusal)
            return 1
        except Stopped as stopped:
            if str(stopped):
                print(stopped, file=sys.stderr)
            return 1
    failed = []
    for harness in harnesses:
        if harness == config.PI and config.CLAUDE in failed:  # its extension runs Claude Code's sessions.py
            print(update.PI_WAITS)
        elif run_install(clone, harness, env) != 0:
            failed.append(harness)
    skipped = update.pi_skipped_line(clone, env)
    if skipped:
        print(skipped)
    for harness in failed:  # after the last install's own lines
        print(update.INSTALL_FAILED.format(name=config.TOOL_NAMES[harness],
                                           command=sinter_command(f'install --harness {harness} --apply')))
    return 1 if failed else 0


def _finish_current(clone: Path, env, situation: update.Situation) -> None:
    """Nothing moves, but an earlier update may have stopped after its move: set the upstream, drop the old good
    (update.current_steps). A failure is reported; the install goes on."""
    if situation.upstream_due:
        branch = situation.branch
        upstream = f'--set-upstream-to=origin/{branch}'
        ran = update.git(clone, 'branch', upstream, branch, env=env, kind='move')
        if ran is not None and ran.code != 0:
            print(f'Could not set the upstream of {branch}: {update.first_line(ran)}. Set it: git branch {upstream} '
                  f'{branch}', file=sys.stderr)
    if situation.old_good_due:
        _drop_old_good(clone, env)


def _fetch(clone: Path, env, situation: update.Situation) -> None:
    """The real fetch: origin/* follows origin. A single-branch clone first learns to fetch main (and a live good):
    after classing, so the plan never changes config. origin's branch must still be the target."""
    branch, target = situation.target_branch, situation.target
    steps = []  # the plan's lines come from the same predicates (update._git_steps)
    if situation.single_branch:
        steps.append(('remote', 'set-branches', 'origin', 'main'))
    if update.adds_good(situation):
        steps.append(('remote', 'set-branches', '--add', 'origin', 'good'))
    for step in steps:
        ran = update.git(clone, *step, env=env, kind='move')
        if ran is None:
            raise config.Refusal('Refused: the update stopped while git was changing the fetch settings.' +
                                 NO_BRANCH_MOVED)
        if ran.code != 0:
            raise config.Refusal(f'Refused: git could not change the fetch settings: {update.first_line(ran)}.' +
                                 NO_BRANCH_MOVED)
    fetched = update.git(clone, 'fetch', '--prune', 'origin', env=env, kind='fetch')
    if fetched is None or fetched.code != 0:
        raise config.Refusal(f'Refused: git could not reach origin: {update.first_line(fetched)}. Run git fetch '
                             'origin once by hand if it needs you to sign in.' + NO_BRANCH_MOVED)
    if not situation.good_live and update.commit_at(clone, env, proven.ORIGIN_GOOD, NO_BRANCH_MOVED):
        # prune skips unlisted refs
        ran = update.git(clone, 'update-ref', '-d', proven.ORIGIN_GOOD, env=env, kind='move')
        if ran is None or ran.code != 0:
            raise config.Refusal(f"Refused: git could not forget origin's old good: {update.first_line(ran)}." +
                                 NO_BRANCH_MOVED)
    if update.commit_at(clone, env, f'refs/remotes/origin/{branch}', NO_BRANCH_MOVED) != target:
        raise config.Refusal('Refused: origin moved during the update: run it again.' + NO_BRANCH_MOVED)


def _backup_name(clone: Path, env, now) -> str:
    base = update.BACKUP_PREFIX + now().strftime('%Y%m%d-%H%M%S')
    name, number = base, 1
    while update.commit_at(clone, env, f'refs/heads/{name}', NO_BRANCH_MOVED):
        number += 1
        name = f'{base}-{number}'
    return name


def _move(clone: Path, env, situation: update.Situation, now) -> None:
    """Spec Move: backup (replaced), the branch onto the target, upstream, the old good branch removed when good is
    not live (best effort). Raises Stopped with the report on a failure."""
    branch, target = situation.target_branch, situation.target
    undo_to = situation.branch
    if situation.kind == 'replaced':
        backup = _backup_name(clone, env, now)
        _step(clone, env, undo_to, 'branch', backup, situation.head)
        print(REPLACED.format(name=backup))  # now: a stop or a git still running later must not hide it
        undo_to = backup
    if situation.kind == 'forward' and situation.branch == branch:
        _step(clone, env, undo_to, 'merge', '--ff-only', '--no-overwrite-ignore', target)
    else:  # main -> live good, good -> main, or a replaced history: local <branch> holds nothing own (step 7)
        _step(clone, env, undo_to, 'switch', '-C', branch, target)
    upstream = f'--set-upstream-to=origin/{branch}'
    ran = update.git(clone, 'branch', upstream, branch, env=env, kind='move')
    if ran is None:
        raise Stopped('')
    if ran.code != 0:  # the move is done: an undo would only throw it away
        raise Stopped(f'The update moved {branch} to {target[:7]}; only setting its upstream failed: '
                      f'{update.first_line(ran)}. Nothing was installed. Set it: git branch {upstream} {branch}; '
                      'then python sinter.py update --apply installs.')
    print(f'Updated {branch} to {target[:7]}.')
    if not situation.good_live and branch != 'good' and situation.local_good:
        _drop_old_good(clone, env)


def _step(clone: Path, env, undo_to: str, *args: str) -> Ran:
    ran = update.git(clone, *args, env=env, kind='move')
    if ran is None:  # still running: the helper printed it; a status read now would race git
        raise Stopped('')
    if ran.code != 0:
        raise Stopped(_failure(clone, env, f'git {args[0]}', ran, undo_to))
    return ran


def _failure(clone: Path, env, what: str, ran: Ran, undo_to: str) -> str:
    """The stop report: git's message (first lines), the head of git status --short, whether index.lock remains, the
    undo; the undo warns when status lists changes, since git switch -f discards them."""
    said = [line.strip() for line in (ran.err + '\n' + ran.out).splitlines() if line.strip()][:GIT_SHOWN]
    lines = [f'Stopped: {what} failed: {update.first_line(ran)}. Nothing was installed.']
    lines += [f'  {line}' for line in said[1:]]
    status = update.git(clone, 'status', '--short', '--untracked-files=normal', '--ignore-submodules=none', env=env)
    rows = []
    if status is None or status.code != 0:
        lines.append(f'git status could not run: {update.first_line(status)}')
    else:
        rows = [row for row in status.out.splitlines() if row.strip()]
        lines.append('git status --short:')
        lines += [f'  {row}' for row in rows[:STATUS_SHOWN]] or ['  (clean)']
        if len(rows) > STATUS_SHOWN:
            lines.append(f'  and {len(rows) - STATUS_SHOWN} more')
    lock = (update.output(clone, env, 'rev-parse', '--git-path', 'index.lock') or '').strip()
    if lock and (clone / lock).exists():
        lines.append(f'index.lock remains ({config.posix(clone / lock)}): when no git is running, delete it.')
    else:
        lines.append('No index.lock remains.')
    warning = ' (it discards the changes listed above: copy any edit of yours first)' if rows else ''
    lines.append(f'To undo: git switch -f {undo_to}{warning}')
    return '\n'.join(lines)


def _drop_old_good(clone: Path, env) -> None:
    """Local good when origin's good is not live: delete it and its branch.good.* settings. A failure is reported;
    the update goes on."""
    ran = update.git(clone, 'branch', '-D', 'good', env=env, kind='move')
    if ran is None:
        print('While git runs, the old good branch may stay: once git is done, git branch -D good removes it.',
              file=sys.stderr)
        return
    if ran.code != 0:
        print(f'Could not remove the old good branch: {update.first_line(ran)}. Remove it by hand: git branch -D '
              'good', file=sys.stderr)
        return
    if update.output(clone, env, 'config', '--get-regexp', r'^branch\.good\.'):
        update.git(clone, 'config', '--remove-section', 'branch.good', env=env)
    print('Removed the old good branch.')
