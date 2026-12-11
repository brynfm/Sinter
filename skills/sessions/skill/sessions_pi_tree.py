"""Pi tree reads: what a joined Pi session's branch holds beyond the target branch, read-only.

Target = the branch the main tree has checked out; R = the commits on pi/<role> that are not on it. Every read is one
bounded git call; any failure answers False / None, never an error. sessions_outside imports this module at call
time only (it sits above it)."""
from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

from sessions_base import NO_WINDOW
from sessions_land_branch import _main_at, landed_through, read_branch_record
from sessions_land_state import LandError, common_dir
from sessions_outside import PI_TREE
from sessions_pi_session import TREE_GIT_SECONDS

REBASE_FIRST = ('First rebase your tree onto {target}: your landed commits are on it already (git -C {tree} rebase '
                '{branch}).')  # {tree}, {branch}: shell-quoted
TIP_RECORDED = 'Recorded pi/{role} at {short} on j{id}: the coordinator has it landed.'
TIP_KNOWN = 'pi/{role} at {short} is on j{id} already.'
TIP_NONE = 'pi/{role} has nothing new beyond {target}: nothing to land.'
HEADS = 'refs/heads/'
_FAILED = (LandError, OSError, subprocess.TimeoutExpired)


def _git(project: Path, *args: str) -> str | None:
    """git's stdout, stripped; a non-zero exit, a timeout or no git -> None."""
    try:
        ran = subprocess.run(['git', '-C', str(project), *args], capture_output=True, text=True, encoding='utf-8',
                             errors='replace', stdin=subprocess.DEVNULL, timeout=TREE_GIT_SECONDS,
                             env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'},
                             creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return ran.stdout.strip() if ran.returncode == 0 else None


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
    target = target_of(project)
    listed = None if target is None else _git(project, 'rev-list', HEADS + target + '..' + HEADS + 'pi/' + role)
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
    """pi/<role>'s tip, full sha, when it holds work beyond the target that is not landed through a landed sha; else
    None (branch missing, R empty, tip landed or below a landed sha, anything unreadable)."""
    if not _beyond(project, role):
        return None
    tip, landed = _git(project, 'rev-parse', '--verify', HEADS + 'pi/' + role), _landed(project, role)
    if not tip or landed is None:
        return None
    try:
        return None if landed_through(project, landed, tip) else tip
    except _FAILED:
        return None


def rebase_line(project: Path, role: str, tree: Path) -> str | None:
    """REBASE_FIRST when the tree still holds landed commits, else None. A model pastes its command into a shell: the
    path and the branch quoted, one literal word each whatever they hold (T4-N1: $, &, a backtick, parens)."""
    target = target_of(project)
    if target is None or not tree_holds_landed(project, role):
        return None
    return REBASE_FIRST.format(target=target, tree=shlex.quote(str(tree)), branch=shlex.quote(target))
