"""j172 D3/D4: the proven branch `good`. A canary's clean install moves local `good` to the commit it installed (fast-
forward only); other machines install only what origin/good holds, else --unproven. Every git call for it lives here.
Never fetches, never pushes: sharing is the user's `python cide.py publish`."""
import subprocess
from pathlib import Path

from cidelib.config import CLAUDE
from cidelib.old_names import OLD_PROVEN_REFLOG

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
GIT_TIMEOUT_SECONDS = 10
GOOD = 'refs/heads/good'
ORIGIN_MAIN = 'refs/remotes/origin/main'  # full names: a local branch called origin/main never stands in
ORIGIN_GOOD = 'refs/remotes/origin/good'
NOT_PROVEN = 'Not proven: this tree is not on origin/main (push, then install again).'
PROVEN = 'Proven: good = {short} (publish it: python cide.py publish).'
KEPT = 'Proven: {short}; good stays at {good} (it moves only forward).'
NOT_MOVED = 'Proven: {short}; good not moved: {reason}'
UNPROVEN = ('Not yet installed cleanly on the canary machine: {head}. Proven: origin/good = {good}{behind}. Fetch it: '
            'git fetch origin good. Or wait for the canary install.')
PROVEN_REFLOG = 'cide install: proven on the canary'  # good's reflog line; publish's C4 reads it
FORMER_PROVEN_REFLOG = OLD_PROVEN_REFLOG  # the line an old install wrote: still proof
REFUSED = "{line} Install it anyway only on the user's yes: --apply --unproven. Nothing was written."


def is_proven_line(subject: str) -> bool:
    """The newest reflog subject of good: the current line or the old one."""
    return subject in (PROVEN_REFLOG, FORMER_PROVEN_REFLOG)


def _git(cide: Path, *args: str):
    """git in `cide`; None when it cannot run."""
    try:
        return subprocess.run(['git', '-C', str(cide), *args], capture_output=True, timeout=GIT_TIMEOUT_SECONDS,
                              creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None


def own_commits(cide: Path, *names: str):
    """Each name's object id when `cide` is a clone's own top folder (empty --show-prefix: a folder inside another
    repo is not its commit) and every name resolves; else None. The repo guard of the record, D3 and D4."""
    done = _git(cide, 'rev-parse', '--show-prefix', *names)
    if done is None or done.returncode != 0:
        return None
    prefix, *found = done.stdout.decode(errors='replace').split('\n')
    found = [each.strip() for each in found[:len(names)]]
    return found if not prefix.strip() and len(found) == len(names) and all(found) else None


def origin_good(cide: Path):
    """origin/good's commit when `cide` is a clone's own top folder holding it; else None."""
    found = own_commits(cide, f'{ORIGIN_GOOD}^{{commit}}')
    return found[0] if found else None


def short(commit: str) -> str:
    return commit[:7]


def _is_ancestor(cide: Path, older: str, newer: str):
    """True or False; None when git could not compare (no git, timeout, shallow history: any exit but 0 and 1)."""
    done = _git(cide, 'merge-base', '--is-ancestor', older, newer)
    return None if done is None or done.returncode not in (0, 1) else done.returncode == 0


def _behind(cide: Path, good: str, head: str):
    """Commits HEAD holds that origin/good does not; None on a git error."""
    done = _git(cide, 'rev-list', '--count', f'{good}..{head}')
    text = done.stdout.decode(errors='replace').strip() if done is not None and done.returncode == 0 else ''
    return int(text) if text.isdigit() else None


def prove(cide: Path, canary: bool, harness: str, dirty: list, extensions_failed: bool) -> list:
    """D3, after `Check: pass`: on a canary under Claude Code, with no --uncommitted dirt and no failed extensions step,
    the installed commit moves local `good`. Proven = origin/main when HEAD's tree is its tree; HEAD when it is an
    ancestor of origin/main; else NOT_PROVEN. No own repo or no origin/main: nothing to say."""
    if not canary or harness != CLAUDE or dirty or extensions_failed:
        return []
    found = own_commits(cide, 'HEAD^{commit}', f'{ORIGIN_MAIN}^{{commit}}', 'HEAD^{tree}', f'{ORIGIN_MAIN}^{{tree}}')
    if found is None:
        return []
    head, main, head_tree, main_tree = found
    if head_tree == main_tree:
        commit = main
    elif _is_ancestor(cide, head, main) is True:
        commit = head
    else:
        return [NOT_PROVEN]
    return [_move_good(cide, commit)]


def _move_good(cide: Path, commit: str) -> str:
    """`good` to `commit` only as a fast-forward (absent: created); update-ref's old value guards a race."""
    found = own_commits(cide, f'{GOOD}^{{commit}}')
    old = found[0] if found else None
    if old == commit:
        return PROVEN.format(short=short(commit))
    forward = True if old is None else _is_ancestor(cide, old, commit)
    if forward is None:
        return NOT_MOVED.format(short=short(commit), reason=f'git could not compare {short(old)} and {short(commit)}.')
    if not forward:
        return KEPT.format(short=short(commit), good=short(old))
    done = _git(cide, 'update-ref', '-m', PROVEN_REFLOG, GOOD, commit, old or '')
    if done is None or done.returncode != 0:
        said = done.stderr.decode(errors='replace').strip().splitlines() if done is not None else []
        return NOT_MOVED.format(short=short(commit), reason=said[0] if said else 'git did not run or did not finish.')
    return PROVEN.format(short=short(commit))


def gate(cide: Path, canary: bool) -> tuple:
    """D4: (lines, proven). HEAD is proven when its tree is origin/good's or it is an ancestor of origin/good. A canary,
    a folder that is not its own repo and a clone without origin/good are never gated."""
    if canary:
        return [], True
    found = own_commits(cide, 'HEAD^{commit}', f'{ORIGIN_GOOD}^{{commit}}', 'HEAD^{tree}', f'{ORIGIN_GOOD}^{{tree}}')
    if found is None:
        return [], True
    head, good, head_tree, good_tree = found
    if head_tree == good_tree or _is_ancestor(cide, head, good) is True:
        return [], True
    count = _behind(cide, good, head)
    behind = '' if count is None else f' ({count} commit{"" if count == 1 else "s"} behind HEAD)'
    return [UNPROVEN.format(head=short(head), good=short(good), behind=behind)], False


def refusal(lines: list) -> str:
    """install --apply on an unproven HEAD without --unproven."""
    return REFUSED.format(line=' '.join(lines))
