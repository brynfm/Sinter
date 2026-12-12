"""j172 D3/D4: the proven branch `good`. A canary's clean install moves local `good` to the commit it installed (fast-
forward only); other machines install only what origin/good holds, else --unproven. Every git call for it lives here.
Never fetches, never pushes: sharing is the maintainer's `python sinter.py publish`."""
import subprocess
from pathlib import Path

from sinterlib.config import CLAUDE
from sinterlib.old_names import OLD_PROVEN_REFLOG, OLD_SHARED_URL_KEY

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
GIT_TIMEOUT_SECONDS = 10
GOOD = 'refs/heads/good'
ORIGIN_MAIN = 'refs/remotes/origin/main'  # full names: a local branch called origin/main never stands in
ORIGIN_GOOD = 'refs/remotes/origin/good'
NOT_PROVEN = 'Not proven: this tree is not on origin/main (push, then install again).'
PROVEN = 'Proven: good = {short}.'
PUBLISH_HINT = ' Publish it: python sinter.py publish.'  # j214 M8: only where the public URL is set (the maintainer)
SHARED_URL_KEY = 'sinter.sharedUrl'  # = prepush_scan.SHARED_URL_KEY (test_proven pins it): publish's URL key
KEPT = 'Proven: {short}; good stays at {good} (it moves only forward).'
NOT_MOVED = 'Proven: {short}; good not moved: {reason}'
UNPROVEN = ('Not yet installed cleanly on the canary machine: {head}. Proven: origin/good = {good}{behind}. Fetch it: '
            'git fetch origin good. Or wait for the canary install.')
STALE_GOOD = ('origin/good is left from a replaced history (no commit in common with HEAD): git fetch --prune origin, '
              'then install again.')
PROVEN_REFLOG = 'sinter install: proven on the canary'  # good's reflog line; publish's C4 reads it
FORMER_PROVEN_REFLOG = OLD_PROVEN_REFLOG  # the line an old install wrote: still proof
REFUSED = "{line} Install it anyway only on the user's yes: --apply --unproven. Nothing was written."


def is_proven_line(subject: str) -> bool:
    """The newest reflog subject of good: the current line or the old one."""
    return subject in (PROVEN_REFLOG, FORMER_PROVEN_REFLOG)


def _git(sinter: Path, *args: str):
    """git in `sinter`; None when it cannot run."""
    try:
        return subprocess.run(['git', '-C', str(sinter), *args], capture_output=True, timeout=GIT_TIMEOUT_SECONDS,
                              creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None


def own_commits(sinter: Path, *names: str):
    """Each name's object id when `sinter` is a clone's own top folder (empty --show-prefix: a folder inside another
    repo is not its commit) and every name resolves; else None. The repo guard of the record, D3 and D4."""
    done = _git(sinter, 'rev-parse', '--show-prefix', *names)
    if done is None or done.returncode != 0:
        return None
    prefix, *found = done.stdout.decode(errors='replace').split('\n')
    found = [each.strip() for each in found[:len(names)]]
    return found if not prefix.strip() and len(found) == len(names) and all(found) else None


def origin_good(sinter: Path):
    """origin/good's commit when `sinter` is a clone's own top folder holding it and it is not stale; else None."""
    found = own_commits(sinter, f'{ORIGIN_GOOD}^{{commit}}')
    if not found:
        return None
    head = own_commits(sinter, 'HEAD^{commit}')
    return None if head and _stale(sinter, head[0], found[0]) else found[0]


def _stale(sinter: Path, head: str, good: str) -> bool:
    """j214 D5: origin/good shares no commit with HEAD (left from a replaced history, until a fetch --prune). Only a
    full clone can tell: in a shallow one a cut history looks the same, so never stale there."""
    done = _git(sinter, 'merge-base', head, good)
    if done is None or done.returncode != 1:
        return False
    shallow = _git(sinter, 'rev-parse', '--is-shallow-repository')
    return shallow is not None and shallow.returncode == 0 and shallow.stdout.strip() == b'false'


def short(commit: str) -> str:
    return commit[:7]


def _is_ancestor(sinter: Path, older: str, newer: str):
    """True or False; None when git could not compare (no git, timeout, shallow history: any exit but 0 and 1)."""
    done = _git(sinter, 'merge-base', '--is-ancestor', older, newer)
    return None if done is None or done.returncode not in (0, 1) else done.returncode == 0


def _behind(sinter: Path, good: str, head: str):
    """Commits HEAD holds that origin/good does not; None on a git error."""
    done = _git(sinter, 'rev-list', '--count', f'{good}..{head}')
    text = done.stdout.decode(errors='replace').strip() if done is not None and done.returncode == 0 else ''
    return int(text) if text.isdigit() else None


def prove(sinter: Path, canary: bool, harness: str, dirty: list, extensions_failed: bool) -> list:
    """D3, after `Check: pass`: on a canary under Claude Code, with no --uncommitted dirt and no failed extensions step,
    the installed commit moves local `good`. Proven = origin/main when HEAD's tree is its tree; HEAD when it is an
    ancestor of origin/main; else NOT_PROVEN. No own repo or no origin/main: nothing to say."""
    if not canary or harness != CLAUDE or dirty or extensions_failed:
        return []
    found = own_commits(sinter, 'HEAD^{commit}', f'{ORIGIN_MAIN}^{{commit}}', 'HEAD^{tree}', f'{ORIGIN_MAIN}^{{tree}}')
    if found is None:
        return []
    head, main, head_tree, main_tree = found
    if head_tree == main_tree:
        commit = main
    elif _is_ancestor(sinter, head, main) is True:
        commit = head
    else:
        return [NOT_PROVEN]
    return [_move_good(sinter, commit)]


def _move_good(sinter: Path, commit: str) -> str:
    """`good` to `commit` only as a fast-forward (absent: created); update-ref's old value guards a race."""
    found = own_commits(sinter, f'{GOOD}^{{commit}}')
    old = found[0] if found else None
    if old == commit:
        return _proven_line(sinter, commit)
    forward = True if old is None else _is_ancestor(sinter, old, commit)
    if forward is None:
        return NOT_MOVED.format(short=short(commit), reason=f'git could not compare {short(old)} and {short(commit)}.')
    if not forward:
        return KEPT.format(short=short(commit), good=short(old))
    done = _git(sinter, 'update-ref', '-m', PROVEN_REFLOG, GOOD, commit, old or '')
    if done is None or done.returncode != 0:
        said = done.stderr.decode(errors='replace').strip().splitlines() if done is not None else []
        return NOT_MOVED.format(short=short(commit), reason=said[0] if said else 'git did not run or did not finish.')
    return _proven_line(sinter, commit)


def _proven_line(sinter: Path, commit: str) -> str:
    """PROVEN, plus the publish hint where publish has a URL (read as publish.shared_url reads it: the first key that
    is set decides, blank = none). A stranger's canary has none: publish authors as the maintainer."""
    for key in (SHARED_URL_KEY, OLD_SHARED_URL_KEY):
        done = _git(sinter, 'config', '--local', '--get-all', key)
        if done is not None and done.returncode == 0 and done.stdout:
            return PROVEN.format(short=short(commit)) + (PUBLISH_HINT if done.stdout.strip() else '')
    return PROVEN.format(short=short(commit))


def gate(sinter: Path, canary: bool) -> tuple:
    """D4: (lines, proven). HEAD is proven when its tree is origin/good's or it is an ancestor of origin/good. A canary,
    a folder that is not its own repo and a clone without origin/good are never gated. A stale origin/good (j214 D5)
    fails closed with its own line."""
    if canary:
        return [], True
    found = own_commits(sinter, 'HEAD^{commit}', f'{ORIGIN_GOOD}^{{commit}}', 'HEAD^{tree}', f'{ORIGIN_GOOD}^{{tree}}')
    if found is None:
        return [], True
    head, good, head_tree, good_tree = found
    if head_tree == good_tree or _is_ancestor(sinter, head, good) is True:
        return [], True
    if _stale(sinter, head, good):
        return [STALE_GOOD], False
    count = _behind(sinter, good, head)
    behind = '' if count is None else f' ({count} commit{"" if count == 1 else "s"} behind HEAD)'
    return [UNPROVEN.format(head=short(head), good=short(good), behind=behind)], False


def refusal(lines: list) -> str:
    """install --apply on an unproven HEAD without --unproven."""
    return REFUSED.format(line=' '.join(lines))
