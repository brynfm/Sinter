"""j172 D3/D4: the proven branch `good`. A canary's clean install moves local `good` to the commit it installed (fast-
forward only); other machines install only what origin/good holds, else --unproven. Every git call for it lives here.
Never fetches, never pushes. j741 D2 (O8): a proof soaks SOAK_SECONDS (reflog time of the canary's proven entry, never
commit time) before it is shared: `sessions.py push-main` moves origin/good, `sinter.py publish` the public repo, each to
soaked_good. The installed skill cannot import this file: sessions_push_good.py holds twins (tests/test_proven.py)."""
import os
import re
import subprocess
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from sinterlib import git_start
from sinterlib.config import CLAUDE, NEVER_INSTALLED
from sinterlib.pack import shown_paths
from sinterlib.old_names import OLD_PROVEN_REFLOG, OLD_SHARED_URL_KEY

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
GIT_TIMEOUT_SECONDS = 10
GOOD = 'refs/heads/good'
ORIGIN_MAIN = 'refs/remotes/origin/main'  # full names: a local branch called origin/main never stands in
ORIGIN_GOOD = 'refs/remotes/origin/good'
NOT_PROVEN = 'Not proven: this tree is not on origin/main (push, then install again).'
MOVED = 'Not proven: a commit landed during the install (install again).'
EDITED = ('Not proven: shipped files changed during the install and are not committed ({paths}). Commit them or put them '
          'back, then install again.')
EDITS_UNKNOWN = 'Not proven: git could not say whether shipped files changed during the install (install again).'
PROVEN = 'Proven: good = {short}.'
PUBLISH_HINT = ' Publish it: python sinter.py publish.'  # only where the public URL is set (the maintainer)
SHARED_URL_KEY = 'sinter.sharedUrl'  # = prepush_scan.SHARED_URL_KEY (test_proven pins it): publish's URL key
KEPT = 'Proven: {short}; good stays at {good} (it moves only forward).'
NOT_MOVED = 'Proven: {short}; good not moved: {reason}'
UNPROVEN = ('Not yet installed cleanly on the canary machine: {head}. Proven: origin/good = {good}{behind}. Fetch it: '
            'git fetch origin good. Or wait for the canary install.')
PROVE_HERE_FIRST = ('This machine proves commits itself: run the Claude Code install first (it proves this commit), '
                    'then this install.')  # j778: the canary's other harness installs
STALE_GOOD = ('origin/good is left from a replaced history (no commit in common with HEAD): git fetch --prune origin, '
              'then install again.')
PROVEN_REFLOG = 'sinter install: proven on the canary'  # good's reflog line; publish's C4 reads it
FORMER_PROVEN_REFLOG = OLD_PROVEN_REFLOG  # the line an old install wrote: still proof
UNREAD = 'git could not read all of both commits here. In a partial clone: try again once its server answers.'
REFUSED = "{line} Install it anyway only on the user's yes: --apply --unproven. Nothing was written."
SOAK_SECONDS = 24 * 3600  # O8 (d500): a proof this old is shared; docs name proven.SOAK_SECONDS
REFLOG_TIME = re.compile(r'@\{([0-9]+)\}\Z')  # %gd under --date=unix: good@{<unix seconds>}
FULL_SHA = re.compile(r'[0-9a-f]{40}')


def is_proven_line(subject: str) -> bool:
    """The newest reflog subject of good: the current line or the old one."""
    return subject in (PROVEN_REFLOG, FORMER_PROVEN_REFLOG)


def _git(sinter: Path, *args: str):
    """git in `sinter`; None when it cannot run. `env`: own_commits takes GIT_DIR's word, git_start alone drops it."""
    try:
        # What reads a tree fetches one a partial clone lacks. git_start never does, and gate would take a missing
        # origin/good tree for no origin/good: open.
        if args[0] != 'diff-tree' and not any(word.endswith('^{tree}') for word in args):
            return git_start.git(sinter, *args, seconds=GIT_TIMEOUT_SECONDS, env=os.environ, own=True)
        return subprocess.run(['git', '-C', str(sinter), *args], capture_output=True, timeout=GIT_TIMEOUT_SECONDS,
                              creationflags=NO_WINDOW, env={**os.environ, 'GIT_NO_REPLACE_OBJECTS': '1',
                                                            'GIT_GRAFT_FILE': git_start.NOWHERE})
    except (OSError, subprocess.SubprocessError):
        return None


def own_commits(sinter: Path, *names: str):
    """Each name's object id when `sinter` is a clone's own top folder (empty --show-prefix: a folder inside another
    repo is not its commit) and every name resolves; else None. The repo guard of the record, D3 and D4."""
    if not os.environ.get('GIT_DIR') and not (sinter / '.git').exists():  # no clone's top folder: git not started
        return None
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
    """origin/good shares no commit with HEAD (left from a replaced history, until a fetch --prune). Only a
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


def docs_only(sinter: Path, one: str, other: str) -> bool:
    """The two commits' trees differ only under docs/ (or not at all). Any git error: False, so the caller refuses."""
    done = _git(sinter, 'diff-tree', '-r', '-z', '--name-only', '--no-renames', '--ignore-submodules=none', one, other)
    if done is None or done.returncode != 0:
        return False
    return all(name.startswith(NEVER_INSTALLED.encode()) for name in done.stdout.split(b'\0') if name)


def docs_after(sinter: Path, base: str, head: str) -> bool:
    """`head` is `base` plus commits that together change only docs/."""
    return _is_ancestor(sinter, base, head) is True and docs_only(sinter, base, head)


def _behind(sinter: Path, good: str, head: str):
    """Commits HEAD holds that origin/good does not; None on a git error."""
    done = _git(sinter, 'rev-list', '--count', f'{good}..{head}')
    text = done.stdout.decode(errors='replace').strip() if done is not None and done.returncode == 0 else ''
    return int(text) if text.isdigit() else None


def prove(sinter: Path, canary: bool, harness: str, dirty: list, extensions_failed: bool,
          started: str, edits: Callable[[], list[str] | None]) -> list:
    """D3, after `Check: pass`: on a canary under Claude Code, with no --uncommitted dirt and no failed extensions step,
    the installed commit moves local `good`. Proven = origin/main when HEAD's tree is its tree or HEAD only adds docs/
    to it (the proof names the pushed commit); HEAD when it is an ancestor of origin/main; else NOT_PROVEN. HEAD moved
    by more than docs/ since `started`, HEAD as the install began: MOVED. `edits`: shipped files changed since
    then (EDITED), None when git could not say (EDITS_UNKNOWN). No own repo or origin/main: nothing."""
    if not canary or harness != CLAUDE or dirty or extensions_failed:
        return []
    edited = edits()  # before HEAD is read: an edit committed in between shows as MOVED
    found = own_commits(sinter, 'HEAD^{commit}', f'{ORIGIN_MAIN}^{{commit}}', 'HEAD^{tree}', f'{ORIGIN_MAIN}^{{tree}}')
    if found is None:
        return []
    head, main, head_tree, main_tree = found
    if started != head and not docs_only(sinter, started, head):
        return [MOVED]
    if head_tree == main_tree:
        commit = main
    elif _is_ancestor(sinter, head, main) is True:
        commit = head
    elif docs_after(sinter, main, head):
        commit = main
    else:
        return [NOT_PROVEN]
    if edited is None:
        return [EDITS_UNKNOWN]
    if edited:
        return [EDITED.format(paths=shown_paths(edited))]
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
    """D4: (lines, proven). HEAD is proven when its tree is origin/good's, it is an ancestor of origin/good, or it only
    adds docs/ to origin/good. A canary, a folder that is not its own repo and a clone without origin/good are never
    gated. A stale origin/good
    fails closed with its own line. j778: HEAD this clone's own canary install proved (local good, newest reflog line
    the proven one) passes too: the canary's other harness installs (Antigravity) never wait for the soak."""
    here = _proof_here(sinter)
    if canary or _proven_here(sinter, here):
        return [], True
    found = own_commits(sinter, 'HEAD^{commit}', f'{ORIGIN_GOOD}^{{commit}}')
    if found is None:
        return [], True
    head, good = found
    trees = own_commits(sinter, 'HEAD^{tree}', f'{ORIGIN_GOOD}^{{tree}}')  # apart: none read is no clone without good
    if trees and trees[0] == trees[1] or _is_ancestor(sinter, head, good) is True or docs_after(sinter, good, head):
        return [], True
    if _stale(sinter, head, good):
        return [STALE_GOOD], False
    count = _behind(sinter, good, head)
    behind = '' if count is None else f' ({count} commit{"" if count == 1 else "s"} behind HEAD)'
    lines = [UNPROVEN.format(head=short(head), good=short(good), behind=behind)]
    return lines + ([PROVE_HERE_FIRST] if here else []) + ([] if trees else [UNREAD]), False


def _proof_here(sinter: Path):
    """Local good's commit when its newest reflog entry is the proven line and names good's tip (only prove() writes
    it: a good branch made or moved by hand opens nothing); else None."""
    tip = own_commits(sinter, f'{GOOD}^{{commit}}')
    if tip is None:
        return None
    done = _git(sinter, 'reflog', 'show', '-1', '--format=%H%x00%gs', GOOD, '--')
    if done is None or done.returncode != 0:
        return None
    parts = done.stdout.decode(errors='replace').strip().split('\0')
    return tip[0] if len(parts) == 2 and parts[0] == tip[0] and is_proven_line(parts[1]) else None


def _proven_here(sinter: Path, good) -> bool:
    """HEAD's tree is the proven local good's, HEAD is its ancestor, or HEAD only adds docs/ to it."""
    if good is None:
        return False
    found = own_commits(sinter, 'HEAD^{commit}', 'HEAD^{tree}', f'{good}^{{tree}}')
    return found is not None and (found[1] == found[2] or _is_ancestor(sinter, found[0], good) is True or
                                  docs_after(sinter, good, found[0]))


def proofs(sinter: Path) -> list:
    """good's proven reflog entries as (commit, first proof's unix time), newest entry first, each commit once at its
    oldest proof (a re-install of a commit writes no entry; first proof counts). No reflog or a git error: []."""
    done = _git(sinter, 'reflog', 'show', '--date=unix', '--format=%H%x00%gd%x00%gs', GOOD, '--')
    if done is None or done.returncode != 0:
        return []
    order: list = []
    first: dict = {}
    for line in done.stdout.decode(errors='replace').splitlines():
        parts = line.split('\0')
        found = REFLOG_TIME.search(parts[1]) if len(parts) == 3 else None
        if found is None or not FULL_SHA.fullmatch(parts[0]) or not is_proven_line(parts[2]):
            continue
        if parts[0] not in first:
            order.append(parts[0])
        first[parts[0]] = min(first.get(parts[0], int(found.group(1))), int(found.group(1)))
    return [(commit, first[commit]) for commit in order]


def _on_good(sinter: Path, commit: str) -> bool:
    found = own_commits(sinter, f'{GOOD}^{{commit}}')
    return found is not None and _is_ancestor(sinter, commit, found[0]) is True


def soaked_good(sinter: Path, now: datetime):
    """The newest proven commit whose first proof is at least SOAK_SECONDS old and still an ancestor of local good;
    else None (no reflog: fail-safe). A proof dated after `now` is not soaked."""
    moment = now.timestamp()
    for commit, proved in proofs(sinter):
        if proved <= moment and moment - proved >= SOAK_SECONDS and _on_good(sinter, commit):
            return commit
    return None


def next_due(sinter: Path, now: datetime):
    """When the next proven commit still on good soaks (UTC), the earliest such moment after `now`; None when none
    waits."""
    moment = now.timestamp()
    waiting = [proved + SOAK_SECONDS for commit, proved in proofs(sinter)
               if proved + SOAK_SECONDS > moment and _on_good(sinter, commit)]
    return datetime.fromtimestamp(min(waiting), timezone.utc) if waiting else None


def due_text(due) -> str:
    """'; next due <UTC time>' for a waiting proof, '' for none: the tail push-main and publish print."""
    return f'; next due {due:%Y-%m-%d %H:%M} UTC' if due is not None else ''


def refusal(lines: list) -> str:
    """install --apply on an unproven HEAD without --unproven."""
    return REFUSED.format(line=' '.join(lines))
