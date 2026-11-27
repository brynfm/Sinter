"""land's lane steps before the tests (landing-gate spec G7 steps 2-7, j208): main checked against the batch record, the
lane's tree checked, its branch rebased onto the batch head, its commits checked against the lane's owned files and the
project's private names. Writes only the lane branch and tree (the rebase, its abort): never main, never the record.
Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from sessions_base import NO_WINDOW, Refusal, config_root
from sessions_batch import _changed, _Stop, outside_paths
from sessions_external import _comparable, private_names
from sessions_land_state import (NL, NUL, BatchRecord, LandError, Lane, _text, lane_branch, lane_tree, on_batch_ref,
                                 run_git, snapshot)
from sessions_lanes import FileSpan, LaneRules, PlanTask, _fold
from sessions_worktrees import AGENT_FOLDER, AGENT_PREFIX, _blocks

SKIP_NOTE = 'Commit messages not scanned: no private-names.local.txt in the main tree.'
IN_PROGRESS = ('rebase-merge', 'rebase-apply', 'MERGE_HEAD')  # in a worktree's git dir: an operation stopped mid-way
TAB = chr(9)  # ls-files -u: `<mode> <object> <stage>TAB<path>`
NOTHING_MARKER = 'NOTHING TO TEST'  # testing.py: line start when no target reads the changed paths
TOTAL_MARKER = 'total '  # testing.py: line start of the run's last summary line
Runner = Callable[[Path, str, Path, Mapping[str, str]], tuple[int, str]]  # (tree, since, output file, env) -> (exit, line)


@dataclass(frozen=True)
class Prepared:
    """A lane ready for its tests: its branch rebased onto the batch head, every check before the tests passed."""
    head: str  # the batch head the branch was rebased onto
    old: str  # the branch before the rebase
    tip: str  # the branch after it
    tree: Path  # the lane's worktree, resolved
    notes: tuple[str, ...]  # lines for the landing's output: the skipped name scan


def check_main(main: Path, plan: Path, record: BatchRecord, rules: LaneRules) -> None:
    """Step 2, again at step 9: main on the batch's ref, at the record's head, its tree as the record's snapshot."""
    on_batch_ref(main, record)
    head = _git_line(main, 'rev-parse', '--verify', 'HEAD')
    if head != record.head:
        raise LandError(1, f'Main moved outside landings: {record.head}..{head}: git log; sessions.py land --accept '
                           f'{plan} {record.number} once explained.')
    now = snapshot(main, plan, record.number, rules)
    if now != record.snapshot:
        raise LandError(1, f'Main tree changed outside landings (snapshot {record.snapshot} -> {now}): git status; '
                           f'sessions.py land --accept {plan} {record.number} once explained.')


def prepare_lane(main: Path, plan: Path, record: BatchRecord, lane: Lane, rules: LaneRules) -> Prepared:
    """Steps 2-7 for one lane, in order, each refusal one LandError (1 repairable or stop for the owner, 2 environment).
    The plan is never re-read: it may have changed since --open (the snapshot leaves it out); owned = the record's."""
    check_main(main, plan, record, rules)
    if lane.agent is None:  # step 1's check (the caller's); kept so no call rebases a lane without one
        raise LandError(1, f'Task {lane.task} has no agent: sessions.py land --agents {plan} {record.number} '
                           f'{lane.task}=<agent id> first.')
    branch = lane_branch(lane.agent)
    tree, git_dir = _checked_tree(main, lane.task, lane.agent, branch)
    old = _git_line(tree, 'rev-parse', '--verify', 'refs/heads/' + branch)
    _rebase(tree, git_dir, lane.task, branch, old, record.head)
    tip = _git_line(tree, 'rev-parse', '--verify', 'refs/heads/' + branch)
    at = _git_line(tree, 'rev-parse', '--verify', 'HEAD')
    if at != tip:
        raise LandError(1, f"Task {lane.task}'s lane tree is at {at}, its branch {branch} at {tip}: resume its "
                           'builder.')
    if _git_line(tree, 'rev-list', '--count', f'{record.head}..{tip}') == '0':
        raise LandError(1, f'Task {lane.task}: no commits to land ({record.head}..{tip} is empty).')
    _owned_only(main, lane, f'{record.head}..{tip}')
    return Prepared(record.head, old, tip, tree, _messages_checked(main, lane.task, f'{record.head}..{tip}'))


def _checked_tree(main: Path, task: str, agent: str, branch: str) -> tuple[Path, Path]:
    """Step 3: the lane's worktree and its git dir. Found by its branch, else at its folder when listed there (off the
    branch: a rebase detaches HEAD, so the in-progress check comes before the branch check); nothing stopped mid-way
    (never aborted here), on the branch, clean."""
    who = f"Task {task}'s lane tree (agent {agent})"
    tree = lane_tree(main, agent) or _listed_at(main, main.joinpath(*AGENT_FOLDER, AGENT_PREFIX + agent))
    if tree is None or not tree.is_dir():  # a folder deleted by hand stays listed until pruned
        raise LandError(1, f'{who} is not listed: resume its builder, or --given-up at close.')
    git_dir = Path(_git_line(tree, 'rev-parse', '--absolute-git-dir'))
    if _in_progress(git_dir):
        raise LandError(1, f'{who} has a rebase or merge in progress: resume its builder (never aborted here).')
    symbolic = run_git(tree, 'symbolic-ref', '-q', 'HEAD')
    if symbolic.returncode != 0 or _text(symbolic.stdout) != 'refs/heads/' + branch:
        raise LandError(1, f'{who} is not on {branch}: resume its builder.')
    if not _clean(tree):
        raise LandError(1, f'{who} is not clean: resume its builder.')
    return tree, git_dir


def _listed_at(main: Path, folder: Path) -> Path | None:
    """The listed worktree at `folder`, resolved (compared folded); None when none is listed there."""
    ran = run_git(main, 'worktree', 'list', '--porcelain')
    if ran.returncode != 0:
        raise LandError(2, f'git worktree list failed in {main}: {_text(ran.stderr)}')
    wanted = _fold(str(folder.resolve()))
    for block in _blocks(_text(ran.stdout)):
        if 'worktree' in block and _fold(str(Path(block['worktree']).resolve())) == wanted:
            return Path(block['worktree']).resolve()
    return None


def _in_progress(git_dir: Path) -> bool:
    return any((git_dir / name).exists() for name in IN_PROGRESS)


def _clean(tree: Path) -> bool:
    ran = run_git(tree, 'status', '--porcelain=v1', '-z', '--untracked-files=all')
    if ran.returncode != 0:
        raise LandError(2, f'git status failed in {tree}: {_text(ran.stderr)}')
    return not ran.stdout


def _rebase(tree: Path, git_dir: Path, task: str, branch: str, old: str, head: str) -> None:
    """Step 4: the lane branch rebased onto the batch head in its own tree (mutating: no timeout, auto gc off). A
    conflict is aborted (this run's own rebase only) and the branch proved back at `old`, the tree clean -> 1; any
    other failure, or an abort that fails or does not restore -> 2 with git's words."""
    ran = run_git(tree, 'rebase', head, mutating=True)
    if ran.returncode == 0:
        return
    unmerged = run_git(tree, 'ls-files', '-u', '-z')
    if unmerged.returncode != 0 or not unmerged.stdout:
        left = f' A rebase is left in progress in {tree}.' if _in_progress(git_dir) else ''
        raise LandError(2, f'Task {task}: rebase failed: {_text(ran.stderr)}{left}')
    paths = sorted({field.decode('utf-8', errors='replace').partition(TAB)[2]
                    for field in unmerged.stdout.split(NUL) if field})
    aborted = run_git(tree, 'rebase', '--abort', mutating=True)
    if aborted.returncode != 0:
        raise LandError(2, f'Task {task}: rebase --abort failed in {tree}: {_text(aborted.stderr)}')
    now = _git_line(tree, 'rev-parse', '--verify', 'refs/heads/' + branch)
    if now != old or _in_progress(git_dir) or not _clean(tree):
        raise LandError(2, f'Task {task}: rebase --abort left {branch} at {now} (was {old}) or the tree not clean in '
                           f'{tree}: {_text(aborted.stderr) or _text(ran.stderr)}')
    raise LandError(1, f'Task {task}: conflict rebasing onto {head} ({", ".join(paths)}): resume the builder to repair '
                       'in its tree.')


def _owned_only(main: Path, lane: Lane, range_text: str) -> None:
    """Step 6: every path the range's commits touched lies in the lane's owned paths (globs kept)."""
    owned = PlanTask(lane.task, 0, '', tuple(FileSpan('Modify', path, 0) for path in lane.owned), ())
    try:
        changed = _changed(main, range_text)
    except _Stop as stop:
        raise LandError(2, str(stop)) from None
    outside = outside_paths(owned, changed)
    if outside:
        raise LandError(1, NL.join([f"Outside Task {lane.task}'s owned files:", *outside]))


def _messages_checked(main: Path, task: str, range_text: str) -> tuple[str, ...]:
    """Step 7: each commit message line (subject = 1) against the main tree's names list (gitignored: absent in a
    lane tree), read once, both folded by _comparable: substring, any case. A hit names sha and line, never the name.
    No list -> the skip note; an unreadable list -> 2 (fails closed)."""
    try:
        listed = private_names(main)
    except Refusal as refusal:
        raise LandError(2, str(refusal)) from None
    if not listed:
        return (SKIP_NOTE,)
    names = [name for name in map(_comparable, listed) if name]
    ran = run_git(main, 'log', '-z', '--no-show-signature', '--encoding=UTF-8', '--format=%H%n%B', range_text)
    if ran.returncode != 0:
        raise LandError(2, f'git log {range_text} failed in {main}: {_text(ran.stderr)}')
    for entry in ran.stdout.split(NUL):
        sha, _, message = entry.decode('utf-8', errors='replace').partition(NL)
        for number, line in enumerate(message.split(NL), start=1):
            folded = _comparable(line)
            if any(name in folded for name in names):
                raise LandError(1, f'Task {task}: commit {sha.strip()} line {number} holds a private name (substring '
                                   'match, any case): reword it in the lane (resume the builder).')
    return ()


def _git_line(folder: Path, *args: str) -> str:
    ran = run_git(folder, *args)
    answer = _text(ran.stdout)
    if ran.returncode != 0 or not answer:
        raise LandError(2, f'git {" ".join(args)} failed in {folder}: {_text(ran.stderr)}')
    return answer


def runner_path(env: Mapping[str, str], here: Path | None = None) -> Path | None:
    """Step 8's testing.py: installed beside the sessions skill (`here` = its folder, unresolved: linked skills), else
    in the Claude config's skills. Never the CIDE repo's copy: tests never reach the real runner."""
    here = here or Path(os.path.abspath(__file__)).parent
    for path in (here.parent / 'testing' / 'testing.py', config_root(env) / 'skills' / 'testing' / 'testing.py'):
        if path.is_file():
            return path
    return None


def run_tests(tree: Path, since: str, output: Path, env: Mapping[str, str]) -> tuple[int, str]:
    """`testing.py run --since <since>` in `tree`, stdout and stderr to `output`, no timeout (a targeted run takes
    minutes). Returns (exit code, result_text); no runner -> LandError 2."""
    runner = runner_path(env)
    if runner is None:
        here = Path(os.path.abspath(__file__)).parent
        raise LandError(2, f'testing.py not found: tried {here.parent / "testing" / "testing.py"}, '
                           f'{config_root(env) / "skills" / "testing" / "testing.py"}.')
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('wb') as sink:
        ran = subprocess.run([sys.executable, str(runner), 'run', '--since', since], cwd=tree, env={**os.environ, **env},
                             stdin=subprocess.DEVNULL, stdout=sink, stderr=subprocess.STDOUT,
                             creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    return ran.returncode, result_text(output.read_text(encoding='utf-8', errors='replace'), ran.returncode)


def result_text(text: str, code: int) -> str:
    """The run's one line: `nothing to test` when no target read the paths, else its last `total` line."""
    lines = text.splitlines()
    if any(line.startswith(NOTHING_MARKER) for line in lines):
        return 'nothing to test'
    totals = [line.strip() for line in lines if line.startswith(TOTAL_MARKER)]
    return totals[-1] if totals else f'exit {code}, no total line'
