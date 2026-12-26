"""Landed worktrees removed (j548 design Part B): a worktree on a `j<N>[-slug]` branch whose work landed goes, its
branch kept. One judge, landed_tree_verdict, two callers: `land --branch` right after a job branch landed (that
landing's commit the proof, outside the land lock) and `worktrees --clean` (every such tree, proof from the landing
records). Removable only when nothing can be lost: every commit HEAD and its reflogs hold is on the main branch, itself
or as a rebased copy (or on HEAD, whose files are a landed commit's: a squash), nothing uncommitted, untracked or
ignored that is not build output (a Codex chat's handoff notes and test records go once a week old, the records copied
into the project's first), no file git skips checking (skip-worktree, assume-unchanged), no lock, no worktree inside it,
no session there. A tree whose files are no landed commit's, or whose branch never got a commit, goes only
when named: with every commit on main it may as well be new or just rebased, its work about to start. `git worktree remove --force` directly after a clean
status; the branch stays. Unsure -> kept, the reason on its line. Residuals: a rebased copy matches by `git patch-id
--verbatim`, which ignores line numbers (the same hunk with the same context elsewhere in a file, in any commit on main
since the fork, matches); a landed copy that main took back again still counts; sessions no record shows (a shell cd'd
there, another harness) are only covered by that status finding modified or untracked files. Also routes the named
pi-<role> and j<N> trees of `worktrees`. Part of sessions.py, one module per area."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import git_start
from sessions_base import (Record, Refusal, State, _out_of_view, _record_data,
                           _record_kind, config_root, load_records, parse_filetime, process_state, this_machine_stamp)
from sessions_worktrees import (_amended, _blocks, _failed, _git, _head_log, _listed, _plural, _reflog,
                                _short, _status, _taken, cannot_tell)
from sessions_worktrees_holds import (CHAT_IDLE_DAYS, CHAT_THERE, chat_entries, keep_chat_records, loose_entries,
                                      unseen_work)
from sessions_worktrees_remove import LINK_STAYS

JOB_BRANCH = re.compile(r'(j[0-9]{1,9})(-[a-z0-9-]{1,32})?')  # sessions_land_worktree.NAME's job form; group 1 = stem
RECORD_FOLDER = 'sinter-land'  # sessions_land_branch.RECORD_FOLDER: landing records and landing trees, never judged
RECORD_NAME = 'wt-{branch}.json'  # sessions_land_branch.RECORD_FILE for kind wt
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
NEW_WORK = ('every commit of it is on the main branch, but no landing was of its own work as it stands: new work may '
            'start there, so it goes only by name')
COMMITTED = ('commit', 'cherry-pick', 'revert', 'am')  # how git's reflog begins the line of a commit made on a branch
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
    named: bool = False  # the caller gave this tree's name: it may go though its files are no landed commit's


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
    if listed.returncode != 0:
        raise Refusal(_failed(listed, 'git worktree list'))
    if where := git_start.place(main):
        common = where.common
    else:  # no work tree: a bare repository
        asked = _git(main, 'rev-parse', '--git-common-dir')
        if asked.returncode != 0 or not asked.stdout.strip():
            raise Refusal(_failed(asked, 'git rev-parse --git-common-dir'))
        common = main / asked.stdout.strip()
    blocks = _blocks(listed.stdout)
    main_tree = Path(blocks[0]['worktree'])
    landing = common / RECORD_FOLDER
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
    verdict.dirty, verdict.ignored = _status(context.main, tree.path)
    if verdict.dirty < 0:
        verdict.reasons.append(f'{cannot_tell(context.main, tree.path)}: look by hand')
    elif verdict.dirty:
        verdict.reasons.append(_plural(verdict.dirty, 'uncommitted change'))  # modified or untracked
    loose = loose_entries(tree.path, verdict.ignored)
    chats, recent = chat_entries(context.main, tree.path, loose)
    if others := [entry for entry in loose if entry not in chats]:
        verdict.reasons.append(f'ignored files that are not build output: {_listed(others)}')
    if recent:
        verdict.reasons.append(CHAT_THERE.format(days=CHAT_IDLE_DAYS, files=_listed(recent)))
    verdict.reasons += unseen_work(context.main, tree.path)
    if context.into and verdict.dirty >= 0:  # else its history cannot be read either
        verdict.reasons += _proof(context, tree, landed)
    return verdict


def _proof(context: Context, tree: LandedTree, landed: Sequence[str]) -> list[str]:
    """B3: every commit the branch's and HEAD's reflogs hold (amends excepted) is on `into`, itself or as a rebased copy
    (another branch may have landed it) and the tree is named; where HEAD's files are a landed commit's (a squash) and the
    branch got a commit of its own, on HEAD is enough (X2). Any git failure keeps it (X1)."""
    main, into = context.main, context.into
    if not landed:
        return ['no landing on record for it']
    head = _git(tree.path, 'rev-parse', '--verify', '--quiet', 'HEAD^{tree}')
    if head.returncode != 0:
        return [_failed(head, 'git rev-parse HEAD')]
    trees = _git(main, 'rev-parse', *(f'{sha}^{{tree}}' for sha in landed))
    if trees.returncode != 0:
        return [_failed(trees, 'git rev-parse of the landed commits')]
    is_landed = head.stdout.strip() in trees.stdout.split()
    held = ('HEAD', f'refs/heads/{into}') if is_landed else (f'refs/heads/{into}',)
    branch_log = _reflog(main, f'refs/heads/{tree.branch}')
    if branch_log is None:
        return ['no branch history (reflog): look by hand']
    is_worked_in = any(subject.startswith(COMMITTED) for _, _, subject in branch_log)
    done = [] if context.named or is_landed and is_worked_in else [NEW_WORK]
    head_log = _head_log(main, tree.path)
    if head_log is None:
        return ['no HEAD history (reflog) in it: look by hand']
    amended = _amended(branch_log) | _amended(head_log)
    shas = [sha for sha in dict.fromkeys(sha for sha, _, _ in branch_log + head_log) if sha not in amended]
    own = _git(tree.path, 'rev-list', 'HEAD', '--not', *held)
    if own.returncode != 0:
        return [_failed(own, 'git rev-list')]
    lost = _git(tree.path, 'rev-list', 'HEAD', *shas, '--not', *held)
    if lost.returncode != 0:
        return [_failed(lost, 'git rev-list')]
    unreachable = lost.stdout.split()
    if not unreachable:
        return done
    copies = _rebased_copies(tree.path, held, unreachable)
    if copies is None:
        return ["its commits could not be compared with the main branch's (git patch-id): look by hand"]
    left = [sha for sha in unreachable if sha not in copies]
    if set(left) & set(own.stdout.split()):
        return ['its files are not a landed commit\'s (work not landed)']
    if left:
        return [f"{_plural(len(left), 'commit')} only in its reflogs (reset away, made on a detached HEAD or another "
                'branch, or a rebase that changed them), not landed: look by hand']
    return done


def _rebased_copies(tree: Path, places: Sequence[str], shas: Sequence[str]) -> set[str] | None:
    """The `shas` whose patch-id a commit of one of `places` shares, their change in it: looked for since the oldest of
    them left that place. None when git failed."""
    theirs = _patch_ids(tree, ['--no-walk=unsorted', *shas])
    if theirs is None:
        return None
    copies: set[str] = set()
    for place in places:
        left = [sha for sha in theirs if sha not in copies]
        if not left:
            break
        base = _git(tree, 'merge-base', '--octopus', place, *left)
        found = _patch_ids(tree, [f'{base.stdout.strip()}..{place}']) if base.returncode == 0 else None
        if found is None:
            return None
        held = set(found.values())
        copies |= {sha for sha in left if theirs[sha] in held}
    return copies


def _patch_ids(cwd: Path, revs: Sequence[str]) -> dict[str, str] | None:
    """{commit: `git patch-id --verbatim`} of the commits `revs` name; a commit with no diff (a merge) has none.
    --verbatim: --stable alone strips whitespace, so a change of indentation (meaning, in Python) would match (review
    B-2); a git without it fails -> None -> kept. Bytes throughout: a text decode would let different content match. The
    repository's config must hide nothing (submodules, context lines), and patch-id reads no further than a NUL on a
    line: one -> None."""
    try:
        shown = git_start.git(cwd, 'log', '-p', '-U3', '--ignore-submodules=none', '--binary', '--no-color', '--no-ext-diff', '--no-textconv',
                              '--format=commit %H', *revs, seconds=None)
        if shown.returncode != 0 or b'\0' in shown.stdout:
            return None
        ids = git_start.git(cwd, 'patch-id', '--verbatim', data=shown.stdout, seconds=None)
    except (OSError, subprocess.SubprocessError):  # no git, or a command line too long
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
    fresh = replace(fresh, named=context.named)
    same = [each for each in trees if _relation(each.path, tree.path) == 'same']
    return landed_tree_verdict(fresh, same[0], landed) if same else None


def remove_landed(context: Context, verdict: Verdict, landed: Sequence[str], env: Mapping[str, str]) -> str:
    """B5 + B6: a removable tree's line: removed, kept (changed since the check, git refused: nothing deleted) or
    partly deleted (git's entry gone, the folder still there). The branch never deleted."""
    tree = verdict.tree
    path, branch = tree.path.as_posix(), tree.branch
    if why := keep_chat_records(context.main, tree.path, env):  # before the last look: a chat may write meanwhile
        return KEPT.format(path=path, reasons=why, branch=branch)
    again = _reread(context, tree, landed, env)
    if again is None:
        return KEPT.format(path=path, reasons='no longer listed on its branch', branch=branch)
    changed = list(again.reasons)
    if not changed and (again.dirty != verdict.dirty or set(again.ignored) != set(verdict.ignored)):
        changed.append(f"ignored files: {_listed(sorted(set(again.ignored) ^ set(verdict.ignored)))}")
    if changed:
        return KEPT.format(path=path, reasons='changed since the check: ' + '; '.join(changed), branch=branch)
    removed = _taken(context.main, tree.path)
    if removed.returncode == LINK_STAYS:
        return KEPT.format(path=path, reasons=removed.stderr, branch=branch)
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
    context = replace(context, named=wanted is not None)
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
