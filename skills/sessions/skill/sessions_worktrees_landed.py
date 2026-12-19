"""Landed worktrees removed (j548 design Part B): a worktree on a `j<N>[-slug]` branch whose work landed goes, its
branch kept. One judge, landed_tree_verdict, two callers: `land --branch` right after a job branch landed (that
landing's commit the proof, outside the land lock) and `worktrees --clean` (every such tree, proof from the landing
records). Removable only when nothing can be lost: HEAD's files are a landed commit's, every commit its reflogs hold is
reachable from HEAD or the main branch (or is a rebased copy of one HEAD holds), nothing uncommitted, untracked or
ignored that is not build output, no file git skips checking (skip-worktree, assume-unchanged), no lock, no worktree
inside it, no session there. `git worktree remove`, never --force; the branch stays. Unsure -> kept, the reason on its
line. Residuals: a rebased copy matches by `git patch-id --verbatim`, which ignores line numbers (the same hunk with the
same context elsewhere in a file matches); sessions no record shows (a shell cd'd there, another harness) are only
covered by git refusing modified or untracked files. Also routes the named pi-<role> and j<N> trees of `worktrees`.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from sessions_base import (NO_WINDOW, Record, Refusal, State, _out_of_view, _record_data,
                           _record_kind, config_root, load_records, parse_filetime, process_state, this_machine_stamp)
from sessions_worktrees import _amended, _blocks, _failed, _git, _is_build, _listed, _plural, _reflog, _short, _status

JOB_BRANCH = re.compile(r'(j[0-9]{1,9})(-[a-z0-9-]{1,32})?')  # sessions_land_worktree.NAME's job form; group 1 = stem
RECORD_FOLDER = 'sinter-land'  # sessions_land_branch.RECORD_FOLDER: landing records and landing trees, never judged
RECORD_NAME = 'wt-{branch}.json'  # sessions_land_branch.RECORD_FILE for kind wt
# git worktree remove checks cleanliness with a plain `git status`: this config, passed on to it, keeps a user's
# status.showUntrackedFiles=no from hiding untracked files from that check (review B-1).
HONEST_STATUS = ('-c', 'status.showUntrackedFiles=normal')
REMOVED = 'worktree {path} removed (branch {branch} kept)'
KEPT = 'worktree {path} kept: {reasons}; sessions.py worktrees --clean {branch} removes it once they clear'
REMOVABLE = 'worktree {path} removable (its work landed; branch {branch} stays): sessions.py worktrees --clean {branch}'
# Entry still listed: git refused before deleting, or its folder delete failed midway (git deletes the folder before its
# entry; its message is localised, so the two are never told apart): never "nothing deleted", never "delete it".
STOPPED = ("git worktree remove did not finish ({why}): git's entry still listed; some files may be gone if a program "
           'held one: check the folder before anything else')
UNSURE = ("cannot tell whether git's entry is gone after git worktree remove ({why}): check the folder and git "
          'worktree list')
# B6: git's entry gone, the folder still there: git deleted what it could; a program held the rest.
PARTLY = ("worktree {path} partly deleted: git's entry gone, branch {branch} kept (its work landed); a program held a "
          'file there: close it, then delete the folder')
CHECK_FAILED = ('worktree {path}: the check failed ({why}): look by hand; sessions.py worktrees --clean {branch} '
                'judges it again')
LANDING_CHECK_FAILED = ('worktree check after the landing failed ({why}): every tree kept; sessions.py worktrees '
                        '--clean {branch} removes a landed one')
NO_TREE = 'No worktree on branch {name} here: `worktrees` lists them.'


@dataclass(frozen=True)
class LandedTree:
    path: Path
    branch: str
    locked: bool


@dataclass(frozen=True)
class Context:
    """What every verdict of one run reads once: the main tree, the branch landed work is on, every listed worktree
    path (W12: one inside a tree keeps it), the session records, and reasons that keep every tree (records unreadable,
    main not on a branch)."""
    main: Path
    into: str
    listed: tuple[Path, ...]
    records: tuple[Record, ...]
    keep_all: tuple[str, ...]


@dataclass
class Verdict:
    tree: LandedTree
    reasons: list[str] = field(default_factory=list)  # empty = removable
    dirty: int = 0
    ignored: list[str] = field(default_factory=list)  # every ignored status entry: the re-read before removal compares


def is_job_name(name: str) -> bool:
    return JOB_BRANCH.fullmatch(name) is not None


def session_running(record: Record) -> bool:
    """Whether a session record's process still runs; anything short of a sure 'gone' counts as running. Tests replace
    it."""
    try:
        return process_state(record.pid, record.proc_start) is not State.GONE
    except Exception:  # ctypes or the OS could not answer: running
        return True


def _relation(path: Path | str, folder: Path) -> str | None:
    """'same', 'inside' or 'outside' of `folder`, by resolved, case-folded (Windows) paths; None: cannot tell (every
    caller then keeps the tree, review B-3)."""
    try:
        inner = os.path.normcase(os.path.realpath(path))
        outer = os.path.normcase(os.path.realpath(folder))
    except (OSError, ValueError):
        return None
    if inner == outer:
        return 'same'
    return 'inside' if inner.startswith(outer.rstrip(os.sep) + os.sep) else 'outside'


def _hidden_records(root: Path, stamp: str) -> list[Record]:
    """Spare processes and daemons, which load_records skips (HIDDEN_KINDS): their folder counts too (review B-7).
    Another machine's: none; this machine's from another PID namespace: out of view."""
    found = []
    for path in sorted((root / 'sessions').glob('*.json')):
        data = _record_data(path)
        if data is None or _record_kind(data, stamp) != 'hidden':
            continue
        domain = data.get('pidDomain')
        other = isinstance(domain, str) and domain.casefold() != stamp.casefold()
        if other and isinstance(domain, str) and not _out_of_view(domain, stamp):
            continue
        cwd = data.get('cwd')
        found.append(Record(pid=int(data['pid']), session_id=data['sessionId'], address=None, status='unknown',
                            waiting_for=None, cwd=cwd if isinstance(cwd, str) else '', kind='hidden',
                            proc_start=parse_filetime(data.get('procStart')), status_updated_at=None,
                            out_of_view=other))
    return found


def _sessions(env: Mapping[str, str]) -> tuple[tuple[Record, ...], list[str]]:
    """The session records, or the reason that keeps every tree (W4, fail closed): records unreadable, or one out of
    view (another PID namespace: its process cannot be checked)."""
    root = config_root(env)
    try:
        stamp = this_machine_stamp(root, env)[0]
        records, unreadable = load_records(root, stamp)
        records += _hidden_records(root, stamp)
    except Exception:  # RecordsUnavailable, OSError, anything a malformed record raises (review M-3): fail closed
        return (), ['session records unreadable: cannot tell whether a session works there']
    if unreadable:
        return (), [f"{_plural(unreadable, 'session record')} unreadable: cannot tell whether a session works there"]
    if any(record.out_of_view for record in records):
        return (), ['a session record out of view (another PID namespace): cannot tell whether it works there']
    return tuple(records), []


def gather_trees(main: Path, into: str | None, wanted: Callable[[str], bool],
                 env: Mapping[str, str]) -> tuple[Context, list[LandedTree]]:
    """B2: the listed worktrees on a branch `wanted` takes; never the main tree, a prunable one or a landing tree under
    <common>/sinter-land/ (one that may lie there is left alone). Refusal when git cannot list them."""
    listed = _git(main, 'worktree', 'list', '--porcelain')
    common = _git(main, 'rev-parse', '--git-common-dir')
    if listed.returncode != 0 or common.returncode != 0 or not common.stdout.strip():
        raise Refusal(_failed(listed if listed.returncode != 0 else common, 'git worktree list'))
    blocks = _blocks(listed.stdout)
    main_tree = Path(blocks[0]['worktree'])
    landing = Path(common.stdout.strip())
    landing = (landing if landing.is_absolute() else main / landing) / RECORD_FOLDER
    into = into or _short(blocks[0].get('branch'))
    keep_all = [] if into else ['the main tree is not on a branch: look by hand']
    trees = []
    for block in blocks[1:]:
        path, branch = Path(block['worktree']), _short(block.get('branch'))
        if 'prunable' in block or not branch or not wanted(branch) or _relation(path, landing) != 'outside' \
                or not path.is_dir():
            continue
        trees.append(LandedTree(path, branch, 'locked' in block))
    records, unsure = _sessions(env)
    return Context(main_tree, into or '', tuple(Path(block['worktree']) for block in blocks), records,
                   tuple(keep_all + unsure)), trees


def landed_tree_verdict(context: Context, tree: LandedTree, landed: Sequence[str]) -> Verdict:
    """B3 + B4: removable (no reasons) or every reason that keeps it. `landed`: branch-side commits that landed."""
    verdict = Verdict(tree, list(context.keep_all))
    if tree.locked:
        verdict.reasons.append('locked')
    nested, unsure = [], []
    for path in context.listed:
        relation = _relation(path, tree.path)
        if relation == 'inside':
            nested.append(path.as_posix())
        elif relation is None:
            unsure.append(path.as_posix())
    if nested:
        verdict.reasons.append(f'another worktree inside it: {_listed(nested)}')
    if unsure:
        verdict.reasons.append(f'cannot tell whether worktree {_listed(unsure)} lies inside it')
    try:
        here = _relation(Path.cwd(), tree.path)
    except OSError:
        here = None
    if here != 'outside':
        verdict.reasons.append('this command runs from inside it' if here else 'cannot tell where this command runs')
    for record in context.records:
        relation = _relation(record.cwd, tree.path) if record.cwd else None
        if relation != 'outside' and session_running(record):
            verdict.reasons.append(f'session pid {record.pid} works there' if relation else
                                   f'session pid {record.pid}: its folder unknown')
    verdict.dirty, verdict.ignored = _status(tree.path)
    if verdict.dirty < 0:
        verdict.reasons.append('git status failed: look by hand')
    elif verdict.dirty:
        verdict.reasons.append(_plural(verdict.dirty, 'uncommitted change'))  # modified or untracked
    loose = [path for path in verdict.ignored if not _is_build(path)]
    if loose:
        verdict.reasons.append(f'ignored files that are not build output: {_listed(loose)}')
    verdict.reasons += _unchecked(tree.path)
    if context.into:
        verdict.reasons += _proof(context.main, context.into, tree, landed)
    return verdict


def _unchecked(tree: Path) -> list[str]:
    """Review B-6: files marked skip-worktree (`S`) or assume-unchanged (a lowercase tag) hide local edits from git
    status and from git worktree remove's own check: any keeps the tree."""
    ran = _git(tree, 'ls-files', '-v')
    if ran.returncode != 0:
        return [_failed(ran, 'git ls-files')]
    flagged = [line[2:] for line in ran.stdout.splitlines() if line[:1] == 'S' or line[:1].islower()]
    return [f'files git skips checking (skip-worktree or assume-unchanged): {_listed(flagged)}'] if flagged else []


def _proof(main: Path, into: str, tree: LandedTree, landed: Sequence[str]) -> list[str]:
    """B3: HEAD's files are a landed commit's, and every commit the branch's and HEAD's reflogs hold (amends excepted)
    is reachable from HEAD or `into`, or a rebased copy of one HEAD holds (X2). Any git failure keeps it (X1)."""
    if not landed:
        return ['no landing on record for it']
    head = _git(tree.path, 'rev-parse', '--verify', '--quiet', 'HEAD^{tree}')
    if head.returncode != 0:
        return [_failed(head, 'git rev-parse HEAD')]
    trees = _git(main, 'rev-parse', *(f'{sha}^{{tree}}' for sha in landed))
    if trees.returncode != 0:
        return [_failed(trees, 'git rev-parse of the landed commits')]
    if head.stdout.strip() not in trees.stdout.split():
        return ['its files are not a landed commit\'s (work not landed)']
    branch_log = _reflog(main, f'refs/heads/{tree.branch}')
    if branch_log is None:
        return ['no branch history (reflog): look by hand']
    head_log = _reflog(tree.path, 'HEAD')
    if head_log is None:
        return ['no HEAD history (reflog) in it: look by hand']
    amended = _amended(branch_log) | _amended(head_log)
    shas = [sha for sha in dict.fromkeys(sha for sha, _, _ in branch_log + head_log) if sha not in amended]
    lost = _git(tree.path, 'rev-list', *shas, '--not', 'HEAD', f'refs/heads/{into}')
    if lost.returncode != 0:
        return [_failed(lost, 'git rev-list')]
    unreachable = lost.stdout.split()
    if not unreachable:
        return []
    copies = _rebased_copies(tree.path, into, unreachable)
    if copies is None:
        return ['git patch-id failed: look by hand']
    left = [sha for sha in unreachable if sha not in copies]
    if left:
        return [f"{_plural(len(left), 'commit')} only in its reflogs (reset away, made on a detached HEAD or another "
                'branch, or a rebase that changed them), not landed: look by hand']
    return []


def _rebased_copies(tree: Path, into: str, shas: Sequence[str]) -> set[str] | None:
    """The `shas` whose patch-id a commit of HEAD's own history (since its merge base with `into`) shares: rebased
    copies, their change in HEAD. None when git failed."""
    base = _git(tree, 'merge-base', 'HEAD', f'refs/heads/{into}')
    if base.returncode != 0:
        return None
    own = _patch_ids(tree, [f'{base.stdout.strip()}..HEAD'])
    theirs = _patch_ids(tree, ['--no-walk=unsorted', *shas])
    if own is None or theirs is None:
        return None
    held = set(own.values())
    return {sha for sha, patch in theirs.items() if patch in held}


def _patch_ids(cwd: Path, revs: Sequence[str]) -> dict[str, str] | None:
    """{commit: `git patch-id --verbatim`} of the commits `revs` name; a commit with no diff (a merge) has none.
    --verbatim: --stable alone strips whitespace, so a change of indentation (meaning, in Python) would match (review
    B-2); a git without it fails -> None -> kept. Bytes throughout: a text decode would let different content match."""
    flags = NO_WINDOW if sys.platform == 'win32' else 0
    try:
        shown = subprocess.run(['git', 'log', '-p', '--binary', '--no-color', '--no-ext-diff', '--no-textconv',
                                '--format=commit %H', *revs], cwd=cwd, capture_output=True, stdin=subprocess.DEVNULL,
                               creationflags=flags)
        if shown.returncode != 0:
            return None
        ids = subprocess.run(['git', 'patch-id', '--verbatim'], cwd=cwd, input=shown.stdout, capture_output=True,
                             creationflags=flags)
    except OSError:  # no git, or a command line too long
        return None
    if ids.returncode != 0:
        return None
    found = {}
    for line in ids.stdout.decode('ascii', errors='replace').splitlines():
        patch, _, sha = line.partition(' ')
        if sha:
            found[sha.strip()] = patch
    return found


def _reread(context: Context, tree: LandedTree, landed: Sequence[str], env: Mapping[str, str]) -> Verdict | None:
    """B5: this one tree judged again just before git removes it (W11): listing, lock, records, status, proof. None:
    no longer listed on its branch."""
    fresh, trees = gather_trees(context.main, context.into, lambda branch: branch == tree.branch, env)
    same = [each for each in trees if _relation(each.path, tree.path) == 'same']
    return landed_tree_verdict(fresh, same[0], landed) if same else None


def remove_landed(context: Context, verdict: Verdict, landed: Sequence[str], env: Mapping[str, str]) -> str:
    """B5 + B6: a removable tree's line: removed, kept (changed since the check, git refused: nothing deleted) or
    partly deleted (git's entry gone, the folder still there). The branch never deleted."""
    tree = verdict.tree
    path, branch = tree.path.as_posix(), tree.branch
    again = _reread(context, tree, landed, env)
    if again is None:
        return KEPT.format(path=path, reasons='no longer listed on its branch', branch=branch)
    changed = list(again.reasons)
    if not changed and (again.dirty != verdict.dirty or set(again.ignored) != set(verdict.ignored)):
        changed.append(f"ignored files: {_listed(sorted(set(again.ignored) ^ set(verdict.ignored)))}")
    if changed:
        return KEPT.format(path=path, reasons='changed since the check: ' + '; '.join(changed), branch=branch)
    removed = _git(context.main, *HONEST_STATUS, 'worktree', 'remove', str(tree.path))  # never --force
    listed = _git(context.main, 'worktree', 'list', '--porcelain')
    if listed.returncode != 0:
        return KEPT.format(path=path, reasons=_failed(listed, 'git worktree list after git worktree remove'),
                           branch=branch)
    relations = {_relation(Path(block['worktree']), tree.path) for block in _blocks(listed.stdout)}
    why = removed.stderr.strip()[:160] if removed.returncode != 0 else 'git exited 0'
    if 'same' in relations:
        return KEPT.format(path=path, reasons=STOPPED.format(why=why), branch=branch)
    if None in relations:  # review M-2: kept as unsure, and the line says unsure
        return KEPT.format(path=path, reasons=UNSURE.format(why=why), branch=branch)
    if tree.path.exists():
        return PARTLY.format(path=path, branch=branch)
    return REMOVED.format(path=path, branch=branch)


def _line(context: Context, verdict: Verdict, landed: Sequence[str], env: Mapping[str, str], clean: bool) -> str:
    tree = verdict.tree
    if verdict.reasons:
        return KEPT.format(path=tree.path.as_posix(), reasons='; '.join(verdict.reasons), branch=tree.branch)
    if not clean:
        return REMOVABLE.format(path=tree.path.as_posix(), branch=tree.branch)
    return remove_landed(context, verdict, landed, env)


def _judged(context: Context, trees: Sequence[LandedTree], proof: Callable[[LandedTree], tuple[list[str], str]],
            env: Mapping[str, str], clean: bool) -> Iterator[str]:
    """Each tree's line as it is made (review B-8): a failure on one tree is that tree's line, the others go on."""
    for tree in trees:
        try:
            landed, unreadable = proof(tree)
            verdict = landed_tree_verdict(context, tree, landed)
            if unreadable:
                verdict.reasons.append(unreadable)
            yield _line(context, verdict, landed, env, clean)
        except Exception as error:  # that tree's line; the landing's result and the other trees stand
            yield CHECK_FAILED.format(path=tree.path.as_posix(), why=str(error)[:160], branch=tree.branch)


def lines_after_landing(main: Path, branch: str, commit: str, env: Mapping[str, str]) -> Iterator[str]:
    """B1/B2, the land path: trees on the landed job branch or its stem (`j548-land` -> `j548` too), this landing's
    commit the proof. worktree-agent-<id> trees are clean_judged's (review B-5): none. Never raises."""
    found = JOB_BRANCH.fullmatch(branch)
    if not found:
        return iter(())
    names = {branch, found.group(1)}
    try:
        context, trees = gather_trees(main, None, lambda each: each in names, env)
    except Exception as error:  # the landing landed; this check is extra
        return iter([LANDING_CHECK_FAILED.format(why=str(error)[:160], branch=branch)])
    return _judged(context, trees, lambda tree: ([commit], ''), env, True)


def landed_shas(main: Path, branch: str) -> tuple[list[str], str]:
    """X4: the `landed` shas of records wt-<branch>.json and wt-<branch>-<slug>.json only (a `-` right after the whole
    name: `j54` never reads `wt-j548.json`); and a reason that keeps the tree when one cannot be read."""
    from sessions_land_branch import read_branch_record  # function level: it imports the land modules
    from sessions_land_state import LandError, common_dir
    try:
        common = common_dir(main)
        folder = common / RECORD_FOLDER
        stems = [branch] + sorted(path.name[len('wt-'):-len('.json')]
                                  for path in folder.glob(RECORD_NAME.format(branch=branch + '-*')))
        shas: list[str] = []
        for stem in stems:
            if JOB_BRANCH.fullmatch(stem):
                shas += read_branch_record(common, stem, 'wt')[0].landed
        return list(dict.fromkeys(shas)), ''
    except (LandError, OSError) as error:
        return [], f'landing record unreadable ({str(error)[:120]}): look by hand'


def clean_lines(main: Path, into: str, names: Sequence[str] | None, clean: bool,
                env: Mapping[str, str] | None = None) -> Iterator[str]:
    """`worktrees [--clean] [j<N>...]` (B1): the trees on the `j<N>[-slug]` branches `names` give (None: every such
    tree; empty: none), each judged against its landing records; with `clean` removed when nothing keeps it. Reads
    and refuses (a name no tree is on) now, before any removal; the lines come as they are made."""
    env = os.environ if env is None else env
    if names is not None and not names:
        return iter(())
    wanted = None if names is None else set(names)
    context, trees = gather_trees(main, into, lambda branch: is_job_name(branch) and (wanted is None or
                                                                                    branch in wanted), env)
    missing = sorted((wanted or set()) - {tree.branch for tree in trees})
    if missing:
        raise Refusal(NO_TREE.format(name=', '.join(missing)))
    return _judged(context, trees, lambda tree: landed_shas(context.main, tree.branch), env, clean)


def special_name(name: str) -> bool:
    """A `worktrees` name this module routes: pi-<role> (sessions_worktrees_pi) or j<N>[-slug]."""
    from sessions_worktrees_pi import is_pi_name  # function level: it imports the land modules
    return is_pi_name(name) or is_job_name(name)


def route_named(main: Path, into: str, names: Sequence[str], clean: bool, places: Sequence[Path]) -> list[str]:
    """Named pi-<role> trees (T4b-M8: run_named) and j<N>[-slug] trees (clean_lines) out of `names`: every refusal
    before any removal (review B-9: the j names read and refused before run_named removes), then each handled. The
    agent names left come back."""
    from sessions_worktrees_pi import is_pi_name, run_named
    pi_names = [name for name in names if is_pi_name(name)]
    job_names = [name for name in names if is_job_name(name) and not is_pi_name(name)]
    lines = clean_lines(main, into, job_names, clean)
    if pi_names:
        run_named(main, into, pi_names, clean, places)
    for line in lines:
        print(line)
    return [name for name in names if name not in pi_names and name not in job_names]
