"""`land --branch <name> --commit <sha>` (Pi sessions spec D3 Landing, j353 T6; worktree branches j562): a joined Pi
session's branch, or a worktree session's own, up to one commit landed on main from a temporary landing tree, under the
batch landing lock; the branch and its live tree never touched. Per-branch record
<git common dir>/sinter-land/<pi-role|wt-name>.json: `landed` branch-side shas, `pending`
landing written ahead of the merge. land_lane's steps reused (sessions_land_run): rebase, private-name scan, tests
(when on); batch snapshot and owned files skipped (no batch: refused while one is open). Part of sessions.py, one
module per area (j203)."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any

import sessions_land_worktree as worktree
import sessions_room
import sessions_store as store
from sessions_external import valid_name
from sessions_files import _reading
from sessions_land_escape import escape_note
from sessions_land_hooks import tree_folders
from sessions_land_ignored import FAST_FORWARD, nothing_in_the_way
from sessions_land_new_tests import new_tests_checked
from sessions_land_run import (Prepared, Runner, Wording, _dirty, _git_line, _listed_at, _messages_checked, _rebase,
                               _tested, _tip, land_power, read_names, run_tests, runner_path)
from sessions_land_state import (NL, LandError, _discard, _retried, _text, common_dir, land_lock, read_record, run_git,
                                 own_tree, write_whole)
from sessions_land_tests import TESTS_OFF_TEXT, landing_tests_on, tests_shown
from sessions_outside import PI_BRANCH
from sessions_own_folder import LINKED, is_linked
from sessions_outside_rows import PI_HARNESS
from sessions_pi_clone import MAX_TREE_MB, MIN_FREE_GB  # join's tree's values (sessions_pi_session)
from sessions_pi_land import HEX_COMMIT, NO_AUTOSTASH, PROTECTED_BRANCH, _changed, _name, protected_paths
from sessions_store import sanitize
from sessions_worktrees_remove import LINK_STAYS, delete_folder, remove_worktree

RECORD_FOLDER = 'sinter-land'  # under the git common dir: every worktree of the repo sees one record per Pi role
RECORD_FILE = '{kind}-{role}.json'
TREE_FOLDER = 'tree-{kind}-{role}'  # the landing tree, beside the records: outside main's status (ruling 8)
PENDING_KEYS = ('sha', 'head', 'base', 'at')
OUTPUT = 'land-{kind}-{role}.txt'  # the tests' output, beside the records: never a file in main's tree (review M9)

NOT_PI_BRANCH = ('{branch} is not a branch land takes: pi/<role> of a Pi role on the externals list (sessions.py '
                 'external), j<N>[-slug] or worktree-agent-<id>.')
BAD_COMMIT = '--commit takes a full commit id (40 or 64 hex digits), not {commit}.'
NO_BRANCH = '{branch} does not exist in {main}.'
NOT_ON_BRANCH = 'Commit {commit} is not on {branch}.'
BATCH_OPEN = ('Batch {number} of {plan} is open: land --branch waits for its close (sessions.py land --status); a '
              'landing now would refuse its next lane.')
DETACHED = 'Main has no branch checked out (detached HEAD): stop for the owner.'
CLEAR = ('Once judged, edit {path}: landed -> add its sha to "landed" and set "pending" to null; not landed -> set '
         '"pending" to null (and drop that sha\'s "allowed" entry, if any).')  # review M4: the way out of a record the owner judged
PENDING_ELSEWHERE = ('{branch}: pending landing of {sha} ({base}..{head}) in {path}, main at {now}: neither landed nor '
                     'at its base: stop for the owner (git log; never guessed). ' + CLEAR)
HALF_WRITTEN = ("{branch}: pending landing of {sha} in {path} never reached main, but main has uncommitted changes to "
                "paths that landing changes: they may be a killed landing's half-written files (or the owner's edits). "
                'Nothing restored: check each (git diff); restore it by hand, or commit or stash an edit to keep, then '
                'land again. ' + CLEAR + ' Paths:')  # T6-N3: own edits left uncommitted refuse every rerun
ALREADY = '{commit} from {branch} is landed already ({path}): land a later commit.'
ON_MAIN = '{commit} is on {target} already: nothing to land.'
NO_COMMON = '{commit} and {target} share no history: nothing to rebase onto.'
PROTECTED = ('{branch} up to {commit} changes protected paths: land again with --protected-ok only after the owner '
             'says yes to each of these (autonomous project: or the coordinator\'s recorded OK, where its decision allows):')
NOTHING_LEFT = '{commit} rebased onto {head} leaves nothing to land: its changes are on {target} already.'
MAIN_MOVED = 'Main moved during the landing ({head} -> {now}): land again.'
MAIN_CHANGED = 'Main tree changed while the tests ran (git status): land again once it is as wanted.'
MERGE_MOVED = 'Main moved during the merge to {head}, its tree changed or git said merged: stop for the owner. ' + CLEAR
MERGE_REFUSED = '{branch}: merge into {target} refused: {why}'
MERGE_LEFT = 'Main tree left changed by a failed merge: stop for the owner.'
TREE_LEFT = 'Landing tree {tree} from an earlier run could not be removed: {why}. Once it is gone, land again.'
# sessions_room.check_room's refusal ends so; two causes (N-M3): the disk short of free space, or LFS files too large
ROOM_FIX = ('nothing landed. Either free disk space, then land again, or, with LFS files too large for this disk (or '
            'over the cap), land from a machine with room or split the change.')
TREE_KEPT = 'Landing tree {tree} could not be removed after this landing: {why}. The next landing tries again.'
LANDED = '{branch}: landed {commit} on {target} as {base}..{head}; tests: {tests}'
REBASE_AGAIN = 'rebase {branch} onto {target} in its own tree and land again.'  # dev change 1: no builder to resume
TREE_CHANGED = 'the landing tree changed while its tests ran (a commit, or a file they left): stop for the owner.'
REWORD = 'reword it on {branch} in its own tree and land again.'
FINISHED = '{branch}: landed {commit} on {target} as {base}..{head} (a killed run finished from {path})'


@dataclass
class Pending:
    sha: str  # the branch-side commit
    head: str  # the rebased tip the merge moves main to
    base: str  # main's head when written (ruling 2)
    at: str  # now.isoformat(timespec='seconds')


@dataclass
class BranchRecord:
    landed: list[str]  # branch-side shas, oldest first (dev note 1)
    pending: Pending | None
    allowed: list[dict[str, Any]] | None = None  # {sha, ok, paths}: protected paths a worktree branch was let land


def _land_folder(common: Path) -> Path:
    folder = common / RECORD_FOLDER
    if is_linked(folder):
        raise LandError(2, LINKED.format(path=folder.as_posix()))
    return folder


def branch_record_path(common: Path, role: str, kind: str = 'pi') -> Path:
    """The branch's landing record: {`landed`: [sha], `pending`: {sha, head, base, at} | null[, `allowed`]}. kind:
    'pi' (role = the Pi role) or 'wt' (role = the worktree branch's name)."""
    return _land_folder(common) / RECORD_FILE.format(kind=kind, role=role)


def landing_tree_path(common: Path, role: str, kind: str = 'pi') -> Path:
    return _land_folder(common) / TREE_FOLDER.format(kind=kind, role=role)


def land_branch(main: Path, branch: str, commit: str, env: Mapping[str, str], now: datetime, protected_ok: bool,
                runner: Runner | None = None, ok: str | None = None, tests: str | None = None) -> list[str]:
    """The lines to print; each refusal one LandError (sessions_land's exit table), and a refusal changes nothing (dev
    note 4). The lock held for the whole landing; the landing written ahead as `pending` before the merge, so a rerun
    after a kill finishes it once. runner None -> run_tests (patch_all reaches this module's name). tests: the
    `--tests` word (sessions_land_tests)."""
    if not HEX_COMMIT.fullmatch(commit):
        raise LandError(2, BAD_COMMIT.format(commit=sanitize(commit)))
    kind, role = _slot(main, branch)
    if _tip(main, branch) is None:
        raise LandError(1, NO_BRANCH.format(branch=branch, main=main))
    if not _is_ancestor(main, commit, 'refs/heads/' + branch):
        raise LandError(1, NOT_ON_BRANCH.format(commit=commit, branch=branch))
    common = common_dir(main)
    with land_lock(common, f'land --branch {branch} {commit}', now):
        batch = read_record(common)
        if batch is not None:
            raise LandError(1, BATCH_OPEN.format(number=batch.number, plan=batch.plan))
        for each in ('pi', 'wt'):
            for stray in _land_folder(common).glob(RECORD_FILE.format(kind=each, role='*') + '.*.tmp'):
                _discard(stray)  # a killed writer's (ruling 1): every writer runs under this lock
        record, existed = read_branch_record(common, role, kind)
        target, head = _main_at(main)
        finished = None
        if record.pending is not None:
            asked = record.pending.sha == commit
            finished = _recovered(main, common, (kind, role), (branch, target), record, record.pending, head)
            if finished is not None and asked:
                return _tree_removed_after(main, landing_tree_path(common, role, kind), lambda: [finished])
            existed = True
        try:
            lines = _landed(main, common, (kind, role), branch, commit, (target, head), record, existed, env, now,
                            (protected_ok, ok), (run_tests if runner is None else runner, tests))
        except LandError as error:  # review M5: the finished landing's line never lost
            if finished is None:
                raise
            raise LandError(error.code, NL.join([finished, str(error)])) from None
        return lines if finished is None else [finished, *lines]


def worktree_lines(main: Path, branch: str, commit: str, env: Mapping[str, str]) -> Iterable[str]:
    """j548 B5: called once land_branch returned (the lock released): a job branch's landed tree removed, or the line
    why it stays, each as it is made. pi/<role> trees are their sessions' (B2), worktree-agent-<id> trees
    clean_judged's (review B-5): none. Never raises, never changes the landing's result."""
    from sessions_worktrees_landed import is_job_name, lines_after_landing  # call time: beside the worktrees code
    return lines_after_landing(main, branch, commit, env) if is_job_name(branch) else ()


def _landed(main: Path, common: Path, slot: tuple[str, str], branch: str, commit: str, at: tuple[str, str],
            record: BranchRecord, existed: bool, env: Mapping[str, str], now: datetime,
            allow: tuple[bool, str | None], testing: tuple[Runner, str | None]) -> list[str]:
    """The checks before any tree (landed already, on main, protected paths, private names), then the landing tree:
    rebase, tests (when the setting is on), pending written, merge. The tree removed after, whatever happened."""
    target, head = at
    kind, role = slot
    protected_ok, ok = allow
    runner, choice = testing
    on, reason = landing_tests_on(branch, choice)
    path = branch_record_path(common, role, kind)
    if landed_through(main, record.landed, commit):
        raise LandError(1, ALREADY.format(commit=commit, branch=branch, path=path))  # ruling 3
    if _is_ancestor(main, commit, head):
        raise LandError(1, ON_MAIN.format(commit=commit, target=target))
    since = _last_landed(main, record.landed, commit)  # ruling 4: only the commits after it replayed
    if since is not None and _is_ancestor(main, since, head):  # j799: main holds it; replaying from it re-applies
        since = None  # the work landed on main since (a conflict): main's merge-base is the later start
    base = since or _merge_base(main, head, commit, target)
    if kind == 'wt':
        worktree.merges_refused(main, branch, commit, base, target)
    touched = _protected_checked(main, branch, commit, (base, commit), protected_ok)
    names = read_names(main)
    wording = _wording(branch, target)
    notes = _messages_checked(main, branch, f'{since or head}..{commit}', names, wording)
    tree = landing_tree_path(common, role, kind)
    if why := _drop_tree(main, tree):  # a killed run's (ruling 8)
        raise LandError(2, TREE_LEFT.format(tree=tree, why=why))
    before = _dirty(main)  # ruling 5, as land_lane's snapshot: compared again after the tests (review M8)
    _add_tree(main, tree, commit)

    def in_tree() -> list[str]:
        own = own_tree(main, tree, branch)
        _rebase(own, Path(_git_line(own, 'rev-parse', '--absolute-git-dir')), branch, None, commit, head, names, since,
                wording)
        tip = _git_line(own, 'rev-parse', '--verify', 'HEAD')
        if tip == head:
            raise LandError(1, NOTHING_LEFT.format(commit=commit, head=head, target=target))
        landing = _protected_checked(main, branch, commit, (head, tip), protected_ok)  # I1: rebase follows renames
        paths = sorted({*touched, *landing})
        counted = new_tests_checked(own, head, tip, branch, runner_path(env), env)  # before the OK: the way out is a
        allowed = None  # new sha, and an OK names one sha
        if kind == 'wt' and paths:
            by, paths = worktree.checked_ok(main, env, ok, branch, commit, paths, (head, tip), now)
            allowed = {'sha': commit, 'ok': by, 'paths': paths}
        nothing_in_the_way(main, tip, f'{branch}: merge into {target}')  # here too: a refusal costs no test run
        prepared = Prepared(head, commit, tip, tree.resolve(), notes, main)
        tests = TESTS_OFF_TEXT  # off: TREE_CHANGED's checks skipped with the run
        if on:
            output = _land_folder(common) / OUTPUT.format(kind=kind, role=role)
            tests = tests_shown(_tested(output, branch, None, prepared, env, runner, wording), choice, reason)
        moved = _main_at(main)
        if moved != at:
            raise LandError(1, MAIN_MOVED.format(head=head, now=moved[1]))
        if _dirty(main) != before:  # read before the pending write: its failure leaves no record (review M3)
            raise LandError(1, MAIN_CHANGED)
        land_power(main, env, branch)  # spec D7: again before the pending write; a seat moved during the tests refuses
        nothing_in_the_way(main, tip, f'{branch}: merge into {target}')
        pending = record.pending = Pending(commit, tip, head, now.isoformat(timespec='seconds'))
        if allowed is not None:
            record.allowed = [*(record.allowed or []), allowed]
        write_branch_record(common, role, record, kind)
        line = _merged(main, common, (kind, role, branch, target), record, pending, existed, before)
        landed = LANDED.format(branch=branch, commit=commit, target=target, base=head, head=tip, tests=tests)
        if allowed is not None:
            landed += f'; protected paths under {allowed["ok"]}: {", ".join(sanitize(item) for item in paths)}'
        return [*notes, *counted, landed if line is None else line, *escape_note(main, head, tip)]
    return _tree_removed_after(main, tree, in_tree)


def _tree_removed_after(main: Path, tree: Path, landing: Callable[[], list[str]]) -> list[str]:
    """`landing`'s lines or refusal, the landing tree removed after whatever happened. A tree that cannot be removed
    adds one line naming it, never a refusal of its own: the landing's result stands (review M6)."""
    try:
        lines = landing()
    except LandError as error:
        kept = _kept(main, tree)
        if kept is None:
            raise
        raise LandError(error.code, NL.join([str(error), kept])) from None
    except BaseException:
        _kept(main, tree)
        raise
    kept = _kept(main, tree)
    return lines if kept is None else [*lines, kept]


def _kept(main: Path, tree: Path) -> str | None:
    try:
        why = _drop_tree(main, tree)
    except LandError as error:  # git worktree list failed
        why = str(error)
    return TREE_KEPT.format(tree=tree, why=why) if why else None


def _merged(main: Path, common: Path, who: tuple[str, str, str, str], record: BranchRecord, pending: Pending,
            existed: bool, before: list[str]) -> str | None:
    """The merge, its pending written; `before` = main's status read ahead of that write. Main's HEAD afterwards
    decides, whatever git's exit: holding the tip -> landed (None: the caller's line); at the base, or moved by
    another hand with git's merge refused and the tree as before -> nothing landed: refused, the record as before
    (review M4: no stuck pending); else -> pending kept, stop for the owner."""
    kind, role, branch, target = who
    path = branch_record_path(common, role, kind)
    merged = run_git(main, *NO_AUTOSTASH, *FAST_FORWARD, pending.head, mutating=True)
    head = _git_line(main, 'rev-parse', '--verify', 'HEAD')
    if head == pending.head or _is_ancestor(main, pending.head, head):
        record.landed = _pruned(main, branch, [*record.landed, pending.sha])
        record.pending = None
        write_branch_record(common, role, record, kind)
        return None
    after = _dirty(main)
    if head != pending.base and (merged.returncode == 0 or after != before):
        raise LandError(2, MERGE_MOVED.format(head=head, path=path))
    record.pending = None
    _forget_allowed(record, pending.sha)
    if existed:
        write_branch_record(common, role, record, kind)
    else:  # no record before this run: none after its refusal
        _retried(lambda: path.unlink(missing_ok=True), path, 'remove')
    if head != pending.base:
        raise LandError(1, MAIN_MOVED.format(head=pending.base, now=head))
    if after != before:
        raise LandError(2, NL.join([MERGE_LEFT, *after]))
    why = ' '.join(sanitize(_text(merged.stderr)).split()) or 'no reason given'
    raise LandError(1, MERGE_REFUSED.format(branch=branch, target=target, why=why))


def _forget_allowed(record: BranchRecord, sha: str) -> None:
    """A landing that did not happen leaves no OK on record."""
    record.allowed = [entry for entry in record.allowed or [] if entry.get('sha') != sha] or None


def _recovered(main: Path, common: Path, slot: tuple[str, str], names: tuple[str, str], record: BranchRecord, pending: Pending,
               head: str) -> str | None:
    """Ruling 2, dev note 3: a killed run's pending landing settled before anything else. Main holds its result ->
    landed, the line; main at its base -> it never merged: cleared, None, unless main's tree holds changes to paths
    it changes (dev change 2: a merge killed mid-checkout) -> 2, nothing restored; else refused naming the record."""
    branch, target = names
    kind, role = slot
    path = branch_record_path(common, role, kind)
    if head == pending.head or _is_ancestor(main, pending.head, head):
        record.landed = _pruned(main, branch, [*record.landed, pending.sha])
        record.pending = None
        write_branch_record(common, role, record, kind)
        return FINISHED.format(branch=branch, commit=pending.sha, target=target, base=pending.base, head=pending.head,
                               path=path)
    if head != pending.base:
        raise LandError(1, PENDING_ELSEWHERE.format(branch=branch, sha=pending.sha, base=pending.base,
                                                    head=pending.head, path=path, now=head))
    half = _half_written(main, pending)
    if half:
        raise LandError(2, NL.join([HALF_WRITTEN.format(branch=branch, sha=pending.sha, path=path),
                                    *('  ' + sanitize(item) for item in half)]))
    record.pending = None
    _forget_allowed(record, pending.sha)
    write_branch_record(common, role, record, kind)
    return None


def _half_written(main: Path, pending: Pending) -> list[str]:
    """Main's uncommitted paths (a rename's both) that the pending landing changes (base..head)."""
    landing = {_name(changed) for changed in _changed(main, pending.base, pending.head)}
    return sorted({item for entry in _dirty(main) for item in entry[3:].split(' <- ') if item in landing})


def _wording(branch: str, target: str) -> Wording:
    """land_lane's reused refusals as the branch caller says them: `pi/<role>: ...`, the Pi session repairs in its own
    tree (B2-M5); the landing tree is removed after any refusal."""
    short = target.removeprefix('refs/heads/')
    return Wording(branch, REBASE_AGAIN.format(branch=branch, target=short), TREE_CHANGED,
                   REWORD.format(branch=branch), tree_kept=False)


def _protected_checked(main: Path, branch: str, commit: str, span: tuple[str, str], protected_ok: bool) -> list[str]:
    """Dev note 2: the protected paths `span` (base, tip) changes refused unless --protected-ok. Run twice: on the
    branch side before any tree (cheap early refusal), then on the landed range after the rebase (main's rename of a
    file the branch edits moves the edit into the new path)."""
    touched = protected_paths((_name(changed) for changed in _changed(main, *span)),
                              (*PROTECTED_BRANCH, *tree_folders(main)))
    if touched and not protected_ok:
        raise LandError(1, NL.join([PROTECTED.format(branch=branch, commit=commit), *('  ' + sanitize(item)
                                                                                     for item in touched)]))
    return touched


def _slot(main: Path, branch: str) -> tuple[str, str]:
    """('wt', name) for a worktree branch's name; ('pi', role) for pi/<role> with pi:<role> on the externals list;
    anything else (main, another harness's, a ref) -> 1."""
    if worktree.NAME.fullmatch(branch):
        return 'wt', branch
    prefix = PI_BRANCH.format(role='')
    role = branch[len(prefix):] if branch.startswith(prefix) else ''
    with _reading(main) as conn:
        listed = store.externals(conn) if conn is not None else []
    if not role or not valid_name(PI_HARNESS + role) or PI_HARNESS + role not in listed:
        raise LandError(1, NOT_PI_BRANCH.format(branch=sanitize(branch)))
    return 'pi', role


def _main_at(main: Path) -> tuple[str, str]:
    """(the branch main has checked out: the target, as land_lane's batch ref; its head)."""
    symbolic = run_git(main, 'symbolic-ref', '-q', 'HEAD')
    target = _text(symbolic.stdout)
    if symbolic.returncode != 0 or not target:
        raise LandError(1, DETACHED)
    return target, _git_line(main, 'rev-parse', '--verify', 'HEAD')


def _is_ancestor(main: Path, older: str, newer: str) -> bool:
    """git's yes; a missing object (a landed sha gc'd away) is a no."""
    return run_git(main, 'merge-base', '--is-ancestor', older, newer).returncode == 0


def _surely_ancestor(main: Path, older: str, newer: str) -> bool:
    """_is_ancestor, but a git failure raises LandError; `newer` gone from the repository stays a no."""
    code = run_git(main, 'merge-base', '--is-ancestor', older, newer).returncode
    if code in (0, 1):
        return code == 0
    if run_git(main, 'cat-file', '-e', newer).returncode == 1:  # git's own code for no such object
        return False
    raise LandError(2, f'git merge-base failed (exit {code}) in {main}.')


def landed_through(main: Path, landed: list[str], commit: str, strict: bool = False) -> bool:
    """The land rule: `commit` is landed, or an ancestor of a landed sha (the ALREADY check). `strict`: a git failure
    raises LandError, never a no."""
    judge = _surely_ancestor if strict else _is_ancestor
    return commit in landed or any(judge(main, commit, done) for done in landed)


def _last_landed(main: Path, landed: list[str], commit: str) -> str | None:
    """The newest landed sha that is an ancestor of `commit`: the rebase replays only what follows it."""
    best = None
    for done in reversed(landed):
        if _is_ancestor(main, done, commit) and (best is None or _is_ancestor(main, best, done)):
            best = done
    return best


def _pruned(main: Path, branch: str, landed: list[str]) -> list[str]:
    """Review M11: `landed` cut to what a later landing needs, so its checks stay a few git calls: the shas still on
    the Pi branch (one it rebased away never matches a commit on it again), of those only the newest of each line of
    work (an ancestor of another counts as landed through it, ruling 3). git failing -> kept as they are: only exit 1
    (git's no) drops a sha (B-M7), so a transient error never weakens ALREADY."""
    kept = [sha for sha in landed
            if run_git(main, 'merge-base', '--is-ancestor', sha, 'refs/heads/' + branch).returncode != 1]
    if len(kept) < 2:
        return kept
    found = run_git(main, 'merge-base', '--independent', *kept)
    newest = set(_text(found.stdout).split()) if found.returncode == 0 else set(kept)
    return [sha for sha in kept if sha in newest]


def _merge_base(main: Path, head: str, commit: str, target: str) -> str:
    found = run_git(main, 'merge-base', head, commit)
    if found.returncode != 0 or not _text(found.stdout):
        raise LandError(1, NO_COMMON.format(commit=commit, target=target))
    return _text(found.stdout)


def _add_tree(main: Path, tree: Path, commit: str) -> None:
    """The landing tree, detached at the branch-side commit: the Pi branch never checked out, never moved. As join's
    tree (B2-M1): sessions_room.check_room first (the hook's cap and floor). LFS smudged, unlike join's tree: tests
    here may read LFS content (ruling T11-f); so the estimate counts each LFS file at its full size (N-M3)."""
    refused = sessions_room.check_room(str(main), commit, MAX_TREE_MB, MIN_FREE_GB, ROOM_FIX, shutil.disk_usage,
                                       lfs=True)
    if refused is not None:
        raise LandError(2, refused)
    try:
        tree.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise LandError(2, f'Cannot create {tree.parent}: {error}') from None
    added = run_git(main, 'worktree', 'add', '--detach', str(tree), commit, mutating=True)
    if added.returncode != 0:
        _drop_tree(main, tree)
        raise LandError(2, f'git worktree add {tree} failed: {_text(added.stderr)}')


def _drop_tree(main: Path, tree: Path) -> str:
    """The landing tree gone, its folder and git's entry (its folder gone too: remove --force twice drops the entry);
    '' when neither is left, else why. Never `worktree prune`: other trees' entries stay as they are."""
    if _listed_at(main, tree) is not None:
        removed = remove_worktree(partial(run_git, main, mutating=True), tree, '--force', '--force')
        if removed.returncode == LINK_STAYS:
            return removed.stderr
    if tree.exists() and (why := delete_folder(tree)):
        return why
    return '' if _listed_at(main, tree) is None else "git's entry for it stays, its folder gone: sessions.py worktrees --remove it"


def read_branch_record(common: Path, role: str, kind: str = 'pi') -> tuple[BranchRecord, bool]:
    """(the branch's record, whether its file exists); none yet -> empty. Unreadable or malformed -> 2."""
    path = branch_record_path(common, role, kind)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return BranchRecord([], None), False
    except OSError as error:
        raise LandError(2, f'Cannot read {path}: {error}') from None
    try:
        return _parsed(json.loads(raw.decode('utf-8-sig'))), True
    except ValueError as error:  # UnicodeDecodeError and JSONDecodeError are ValueErrors
        raise LandError(2, f'{path} is not a landing record: {error}') from None


def _parsed(data: Any) -> BranchRecord:
    """Every sha a full commit id: they go to git as arguments, never an option."""
    if not isinstance(data, dict):
        raise ValueError('not a JSON object')
    landed, pending = data.get('landed'), data.get('pending')
    if not isinstance(landed, list) or not all(isinstance(sha, str) and HEX_COMMIT.fullmatch(sha) for sha in landed):
        raise ValueError('"landed" is not a list of commit ids')
    allowed = data.get('allowed')
    if allowed is not None and not (isinstance(allowed, list) and all(isinstance(entry, dict) for entry in allowed)):
        raise ValueError('"allowed" is not a list of entries')
    if pending is None:
        return BranchRecord(landed, None, allowed)
    if not isinstance(pending, dict) or not all(isinstance(pending.get(key), str) for key in PENDING_KEYS):
        raise ValueError('"pending" is not {' + ', '.join(PENDING_KEYS) + '} or null')
    if not all(HEX_COMMIT.fullmatch(pending[key]) for key in PENDING_KEYS[:3]):
        raise ValueError('"pending" holds a sha that is not a commit id')
    return BranchRecord(landed, Pending(*(pending[key] for key in PENDING_KEYS)), allowed)


def write_branch_record(common: Path, role: str, record: BranchRecord, kind: str = 'pi') -> None:
    """Under land_lock only (its holder removes a killed writer's temps), whole or not at all."""
    path = branch_record_path(common, role, kind)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise LandError(2, f'Cannot create {path.parent}: {error}') from None
    data = asdict(record)
    if not data['allowed']:
        del data['allowed']  # a record without one stays as earlier versions wrote it
    write_whole(path, json.dumps(data, indent=2) + NL)
