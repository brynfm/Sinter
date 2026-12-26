"""Pi tree reads: what a joined Pi session's branch holds beyond the target branch, read-only.

Target = the branch the main tree has checked out; R = the commits on pi/<role> that are not on it. Every read is one
bounded git call; a failure answers False / None, except in branch_tip, whose None closes a job with nothing recorded:
there it is Unread. sessions_outside imports this module at call time only (it sits above it)."""
from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path

import sessions_pi_git as pi_git
from sessions_land_branch import _main_at, landed_through, read_branch_record
from sessions_land_state import LandError, common_dir
from sessions_outside import PI_TREE
from sessions_pi_session import TREE_GIT_SECONDS

REBASE_FIRST = ('First rebase your tree onto {target}: your landed commits are on it already (git -C {tree} rebase '
                '{branch}).')  # {tree}, {branch}: shell-quoted
TIP_RECORDED = 'Recorded pi/{role} at {short} on j{id}: the coordinator has it landed.'
TIP_KNOWN = 'pi/{role} at {short} is on j{id} already.'
TIP_NONE = 'pi/{role} has nothing new beyond {target}: nothing to land.'
TIP_UNREAD = ('pi/{role} could not be read ({why}), so nothing was recorded for landing: tell the coordinator to look '
              'at pi/{role} before it is removed.')
GIT_FAILED = 'git failed or took too long'
NO_BRANCH = 'the main tree is on no branch'
NO_RECORD = 'its landing record cannot be read'
HEADS = 'refs/heads/'
_FAILED = (LandError, OSError, subprocess.TimeoutExpired)


class Unread(Exception):
    """pi/<role> could not be read; the text says why."""


def _ran(project: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    """git's run, whatever its exit; a timeout or no git -> None."""
    try:
        return pi_git.run(project, *args, seconds=TREE_GIT_SECONDS, env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'})
    except (OSError, ValueError, subprocess.TimeoutExpired):  # ValueError: a branch name git_start refuses
        return None


def _git(project: Path, *args: str) -> str | None:
    """git's stdout, stripped; a non-zero exit, a timeout or no git -> None."""
    ran = _ran(project, *args)
    return ran.stdout.strip() if ran is not None and ran.returncode == 0 else None


def target_of(project: Path) -> str | None:
    """The short name of the branch the main tree has checked out; detached, not a repo, git failing -> None."""
    try:
        full = _main_at(project)[0]
    except _FAILED:
        return None
    return full.removeprefix(HEADS)


def tree_of(project: Path, role: str) -> Path | None:
    """The row's tree folder, under the repository top as make_tree puts it; not a repo, git failing -> None."""
    top = _git(project, 'rev-parse', '--show-toplevel')
    return Path(top) / '.claude' / 'worktrees' / PI_TREE.format(role=role) if top else None


def _beyond(project: Path, role: str) -> set[str] | None:
    """R: the commits on pi/<role> not on the target (one rev-list); None when it cannot be read."""
    try:
        head = _main_at(project)[1]  # never the branch's name: git_start refuses some
    except _FAILED:
        return None
    listed = _git(project, 'rev-list', head + '..' + HEADS + 'pi/' + role)
    return None if listed is None else set(listed.split())


def _landed(project: Path, role: str) -> list[str] | None:
    try:
        return read_branch_record(common_dir(project), role)[0].landed
    except _FAILED:
        return None


def tree_holds_landed(project: Path, role: str) -> bool:
    """True while pi/<role> holds, off the target, a commit that was landed (a rebased landing put a copy on the
    target): some landed L whose merge-base with the branch is in R. A tree rebased onto the target, a no-op
    landing (the branch's own shas on the target) -> False. A merge-base that fails (L gone) skips that L."""
    beyond, landed = _beyond(project, role), _landed(project, role)
    if not beyond or not landed:
        return False
    for done in landed:
        if _git(project, 'merge-base', done, HEADS + 'pi/' + role) in beyond:
            return True
    return False


def branch_tip(project: Path, role: str) -> str | None:
    """pi/<role>'s tip, full sha, when it holds work beyond the target that is not landed through a landed sha; None:
    surely none (branch missing, R empty, tip landed or below a landed sha). Anything else: Unread. A main tree on no
    branch names no target: only what no other branch holds either is surely new; the rest may be landed or not."""
    found = _ran(project, 'rev-parse', '--verify', '--quiet', HEADS + 'pi/' + role)
    if found is not None and found.returncode == 1 and not found.stderr.strip():
        return None  # git's own no: there is no such branch
    tip = found.stdout.strip() if found is not None and found.returncode == 0 else ''
    on = _ran(project, 'symbolic-ref', '-q', 'HEAD')
    if not tip or on is None or on.returncode not in (0, 1) or on.stderr.strip():
        raise Unread(GIT_FAILED)
    is_detached = on.returncode == 1  # git's own no: HEAD names no branch
    others = ('--exclude=pi/*', '--branches') if is_detached else ()
    listed = _git(project, 'rev-list', '--max-count=1', tip, '--not', 'HEAD', *others)
    if listed is None:
        raise Unread(GIT_FAILED)
    if not listed and not is_detached:
        return None
    landed = _landed(project, role)
    if landed is None:
        raise Unread(NO_RECORD)
    try:
        if landed_through(project, landed, tip, strict=True):
            return None
    except _FAILED as error:
        raise Unread(GIT_FAILED) from error
    if not listed:
        raise Unread(NO_BRANCH)
    return tip


def tip_or_line(project: Path, role: str) -> tuple[str | None, str]:
    """For `done`: (branch_tip's sha, ''), or (None, the line saying why there is none)."""
    try:
        tip = branch_tip(project, role)
    except Unread as error:
        return None, TIP_UNREAD.format(role=role, why=error)
    if tip is not None:
        return tip, ''
    return None, TIP_NONE.format(role=role, target=target_of(project) or 'the target branch')


def rebase_line(project: Path, role: str, tree: Path) -> str | None:
    """REBASE_FIRST when the tree still holds landed commits, else None. A model pastes its command into a shell: the
    path and the branch quoted, one literal word each whatever they hold (T4-N1: $, &, a backtick, parens); a branch named like an option in full."""
    target = target_of(project)
    if target is None or not tree_holds_landed(project, role):
        return None
    branch = HEADS + target if target.startswith('-') else target
    return REBASE_FIRST.format(target=target, tree=shlex.quote(str(tree)), branch=shlex.quote(branch))
