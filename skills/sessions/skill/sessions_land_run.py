"""`land <plan> <task>`, one lane landed (landing-gate spec G7, j208): step 1 the record and a pending landing's
recovery; steps 2-7 main checked against the batch record, the lane's tree checked, its branch rebased onto the batch
head, its commits checked against the lane's owned files and the project's private names; step 8 the lane's tests
(when on: sessions_land_tests); steps 9-10 the landing written ahead, main fast-forwarded, the landing recorded. Main
changes only by step 9's `merge --ff-only`. Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import git_start
from git_start import Tree
from sessions_base import NO_WINDOW, Refusal, config_root
from sessions_batch import _changed, _Stop, outside_paths, plan_word
from sessions_external import PRIVATE_NAMES, holds_private, private_names
from sessions_land_ignored import FAST_FORWARD, nothing_in_the_rebases_way, nothing_in_the_way
from sessions_land_state import (NL, NUL, BatchRecord, LandError, Landing, Lane, _excluded, _text, common_dir,
                                 ask_git, land_lock, landing_line, lane_branch, lane_tree, no_pending, on_batch_ref,
                                 own_tree, run_git, snapshot, this_batch, write_record)
from sessions_land_new_tests import new_tests_checked
from sessions_land_tests import TESTS_OFF, landing_tests_on, tests_shown
from sessions_lanes import FileSpan, LaneRules, PlanTask, _fold, load_lane_rules
from sessions_store import sanitize
from sessions_worktrees import AGENT_FOLDER, AGENT_PREFIX, _blocks

SKIP_NOTE = 'Commit messages not scanned: no private-names.local.txt in the main tree.'
IN_PROGRESS = ('rebase-merge', 'rebase-apply', 'MERGE_HEAD')  # in a worktree's git dir: an operation stopped mid-way
TAB = chr(9)  # ls-files -u: `<mode> <object> <stage>TAB<path>`
NOTHING_MARKER = 'NOTHING TO TEST'  # testing.py: line start when no target reads the changed paths
TOTAL_MARKER = 'total '  # testing.py: line start of the run's last summary line
Runner = Callable[[Path, str, Path, Mapping[str, str]], tuple[int, str]]  # (tree, since, output file, env) -> (exit, line)
NO_UPDATE_REFS = ('-c', 'rebase.updateRefs=false')  # land --branch's detached rebase: the Pi branch never moved
LANE_CHANGED = 'Task {task}: lane changed during the landing: resume its builder.'
HOLDS_ANOTHER = ('{who} holds a submodule with files in it, or its files cannot be read: work in there is not seen by '
                 "a landing. Commit and push it in the submodule, then empty that submodule's folder in {folder}, and "
                 'again. No `git submodule deinit`: it takes the submodule out of the main tree too.')
DIRTY_SHOWN = 10  # status entries a not-clean refusal lists; the rest counted
COMMIT_ID = re.compile('[0-9a-f]{40}|[0-9a-f]{64}')  # git log %H: a sha-1 or sha-256 object name


@dataclass(frozen=True)
class Prepared:
    """A lane ready for its tests: its branch rebased onto the batch head, every check before the tests passed."""
    head: str  # the batch head the branch was rebased onto
    old: str  # the branch before the rebase
    tip: str  # the branch after it
    tree: Path  # the lane's worktree, resolved
    notes: tuple[str, ...]  # lines for the landing's output: the skipped name scan
    main: Path  # whose worktree `tree` is

    @property
    def own(self) -> Tree:
        return Tree(self.main, self.tree)


@dataclass(frozen=True)
class Wording:
    """A refusal's subject and what it tells the caller to do; None in a call -> land_lane's (`Task <id>`, resume the
    builder). land --branch passes its own (dev change 1: a Pi session has no builder to resume)."""
    subject: str  # starts each refusal: `Task 3`, `pi/builder`
    conflict: str = 'resume the builder to repair in its tree.'  # after a rebase conflict
    changed: str = 'lane changed during the landing: resume its builder.'  # the tree moved around its tests
    reword: str = 'reword it in the lane (resume the builder).'  # a private name in a commit message
    tree_kept: bool = True  # the rebasing tree outlives a refusal (land --branch removes its landing tree)


def _worded(wording: Wording | None, task: str) -> Wording:
    return Wording(f'Task {task}') if wording is None else wording


@dataclass(frozen=True)
class Names:
    """The main tree's private-names list, read once per prepare_lane: step 4's git texts and step 7's scan."""
    entries: tuple[str, ...]  # the list's names, prefix kept (private_names)
    listed: bool  # the list holds a name: else step 7 skips with SKIP_NOTE
    unreadable: str | None  # the list there but unreadable: step 7 refuses with it (fails closed)


def read_names(main: Path) -> Names:
    try:
        listed = private_names(main)
    except Refusal as refusal:
        return Names((), True, str(refusal))
    return Names(tuple(listed), bool(listed), None)


def scrubbed(raw: bytes, names: Names) -> str:
    """git's words for a step 4 text, each line holding a listed name (holds_private: the list's rules) left out: git's
    `could not apply <sha>... <subject>` prints a subject step 7 has not scanned yet. Unreadable list -> withheld."""
    if names.unreadable is not None:
        return f'(git output withheld: {PRIVATE_NAMES} unreadable, its names not checked)'
    lines = _text(raw).splitlines()
    kept = [line for line in lines if not holds_private(names.entries, line)]
    dropped = len(lines) - len(kept)
    more = [f'({dropped} line{"" if dropped == 1 else "s"} holding a private name left out)'] if dropped else []
    return NL.join([*kept, *more])


def lane_rules(main: Path) -> LaneRules:
    try:
        return load_lane_rules(main)
    except ValueError as error:
        raise LandError(2, f'.claude/lane-rules.json: {error}') from None


def land_lane(main: Path, plan: Path, task: str, env: Mapping[str, str], now: datetime,
              runner: Runner | None = None, *, tests: str | None = None) -> list[str]:
    """`land <plan> <task>`: the lines to print (notes, then the landing line); each refusal one LandError (exit
    table). The landing lock is held for the whole call; the landing is written ahead as the lane's pending before
    the merge, so a run killed at any step reruns to the same line. runner None -> run_tests, looked up at call time.
    tests: the `--tests` word (sessions_land_tests); off -> no run, the landing's `tests` field TESTS_OFF."""
    common = common_dir(main)
    with land_lock(common, f'land {plan} {task}', now):
        record = this_batch(common, plan)
        lane = next((lane for lane in record.lanes if lane.task == task), None)
        if lane is None:
            raise LandError(1, f'Task {task} is not in Batch {record.number}.')
        if lane.agent is None:
            raise LandError(1, f'Task {task} has no agent: sessions.py land --agents {plan_word(plan, main)} '
                               f'{record.number} {task}=<agent id> first.')
        no_pending(main, plan, record, but=task)  # another lane's landing finishes first: else main moves past its base
        rules = lane_rules(main)
        if lane.pending is not None:
            pending = lane.pending
            on_batch_ref(main, record)  # another branch at the same sha is not the batch's: nothing written
            head = _git_line(main, 'rev-parse', '--verify', 'HEAD')
            if head == pending.head:  # killed after the merge: the landing happened
                return _finish(common, main, plan, record, lane, pending, rules, ())
            if head != pending.land_base:
                raise LandError(1, f'Task {task}: pending landing {pending.land_base}..{pending.head}, main at '
                                   f'{head}: stop for the owner (sessions.py land --status).')
            if snapshot(main, plan, record.number, rules) != record.snapshot:  # killed mid-checkout: half merged
                raise LandError(2, NL.join(['Main tree left changed by a killed landing: stop for the owner.',
                                            *_watched_status(main, plan, record.number, rules)]))
            lane.pending = None  # killed before the merge: it never happened
            write_record(common, record)
        branch = lane_branch(lane.agent)
        if lane.state == 'landed' and lane.landings and _tip(main, branch) == lane.landings[-1].head:
            return [landing_line(task, lane.landings[-1])]  # a rerun, or killed after step 10's write
        prepared = prepare_lane(main, plan, record, lane, rules)
        nothing_in_the_way(main, prepared.tip, f'Task {task}: merge')  # here too: a refusal costs no test run
        counted = new_tests_checked(prepared.own, prepared.head, prepared.tip, f'Task {task}', runner_path(env), env)
        on, reason = landing_tests_on(branch, tests)
        result = TESTS_OFF
        if on:
            result = tests_shown(_tested(main / 'temp' / f'batch{record.number}-task-{task}-land.txt', task, branch,
                                   prepared, env, run_tests if runner is None else runner), tests, reason)
        check_main(main, plan, record, rules)
        if _tip(main, branch) != prepared.tip:
            raise LandError(1, LANE_CHANGED.format(task=task))
        land_power(main, env)  # again before the pending write: a seat moved during the tests refuses, nothing written
        nothing_in_the_way(main, prepared.tip, f'Task {task}: merge')
        landing = Landing(prepared.head, prepared.tip, prepared.old, result, now.isoformat(timespec='seconds'))
        lane.pending = landing
        write_record(common, record)
        return _merged(common, main, plan, record, lane, landing, rules, [*prepared.notes, *counted])


def land_power(main: Path, env: Mapping[str, str], branch: str | None = None) -> None:
    """Spec D7: the land power for this caller in `main`'s project, at each land route's entry and again right
    before its pending landing or merge (lane, --branch, pi land); refused -> LandError 1. Not an entry fence: git
    silent refuses, and the owner is asked only when refused. Then `branch` (land --branch only: a lane names no job, a
    Pi run lands by its dispatcher alone), when it names a job: not one that moved on from this caller with its role.
    Call-time import: role code loads only on a landing."""
    import sessions_role
    import sessions_role_standby
    refusal = sessions_role.power_refusal(main, 'land', env)
    if refusal is None:
        refusal = sessions_role_standby.land_refusal(main, branch, env)
    if refusal is not None:
        raise LandError(1, refusal)


def _tested(output: Path, task: str, branch: str | None, prepared: Prepared, env: Mapping[str, str],
            runner: Runner, wording: Wording | None = None) -> str:
    """Step 8: the lane's tests on its tip, the lane unchanged before and after. The runner's exit decides; its line
    only feeds the landing. The runner gets the whole environment, built here once, env's keys winning: its process
    needs the machine's (PATH, SYSTEMROOT) beside a caller's own (a test's config dir); production's env is
    os.environ already. branch None: a detached tree (land --branch), its HEAD alone checked."""
    words = _worded(wording, task)
    _unchanged(prepared, branch, words)
    output = _free_name(output)
    code, result = runner(prepared.tree, prepared.head, output, {**os.environ, **env})
    _unchanged(prepared, branch, words)
    if code == 0:
        return result
    if code == 1:
        raise LandError(1, f'{words.subject}: tests failed: {result} (output {output}).')
    if code == 75:
        raise LandError(75, f'{words.subject}: tests paused: {result}; hold, tell the user once.')
    raise LandError(3, f'{words.subject}: tests could not prove it: {result} (output {output}).')


def _free_name(output: Path) -> Path:
    """`output`, the last run's file gone; another name beside it while a program that run left still holds it (Windows)."""
    try:
        output.unlink(missing_ok=True)
    except PermissionError:
        return output.with_name(f'{output.stem}-{secrets.token_hex(4)}{output.suffix}')
    except OSError:  # the runner says so as it opens it
        pass
    return output


def _unchanged(prepared: Prepared, branch: str | None, words: Wording) -> None:
    """land_lane's text = LANE_CHANGED."""
    tree, tip = own_tree(prepared.main, prepared.tree, words.subject), prepared.tip
    at = ask_git(tree, 'rev-parse', '--verify', 'HEAD')
    if (at.returncode != 0 or _text(at.stdout) != tip or (branch is not None and _tip(tree, branch) != tip)
            or not _clean(tree)):
        raise LandError(1, f'{words.subject}: {words.changed}')


def _tip(folder: Path | Tree, branch: str) -> str | None:
    """The sha `refs/heads/<branch>` points at; None when the branch is gone."""
    ran = ask_git(folder, 'rev-parse', '--verify', '--quiet', 'refs/heads/' + branch)
    tip = _text(ran.stdout)
    return tip if ran.returncode == 0 and tip else None


def _merged(common: Path, main: Path, plan: Path, record: BatchRecord, lane: Lane, landing: Landing,
            rules: LaneRules, notes: tuple[str, ...]) -> list[str]:
    """Step 9's merge, its pending landing already written. Main's HEAD afterwards decides, whatever git's exit; a
    failed merge is reported, never repaired. Main elsewhere keeps the pending: its rerun stops for the owner.
    merge.autoStash=false: a user's merge.autoStash would stash main's edits, reset its tree and re-apply them
    (markers); the config form, not --no-autostash (git 2.27+), works on every git."""
    merged = run_git(main, '-c', 'merge.autoStash=false', *FAST_FORWARD, landing.head, mutating=True)
    head = _git_line(main, 'rev-parse', '--verify', 'HEAD')
    if head == landing.head:
        return _finish(common, main, plan, record, lane, landing, rules, notes)
    if head != landing.land_base:
        raise LandError(2, f'Main moved during the merge to {head}: stop for the owner.')
    lane.pending = None
    write_record(common, record)
    if snapshot(main, plan, record.number, rules) == record.snapshot:
        raise LandError(1, f'Task {lane.task}: merge refused: '
                           f'{" ".join(sanitize(_text(merged.stderr)).split())}')
    raise LandError(2, NL.join(['Main tree left changed by a failed merge:',
                                *_watched_status(main, plan, record.number, rules)]))


def _watched_status(main: Path, plan: Path, number: int, rules: LaneRules) -> list[str]:
    """Main's status lines the snapshot watches (lane trees, the plan, this batch's files left out). A quoted or
    renamed entry is never matched as left out: shown."""
    ran = run_git(main, '--no-optional-locks', 'status', '--porcelain=v1', '--untracked-files=all')
    if ran.returncode != 0:
        raise LandError(2, f'git status failed in {main}: {_text(ran.stderr)}')
    excluded = _excluded(main, plan, number, rules)
    return [entry for entry in ran.stdout.decode('utf-8', errors='replace').splitlines()
            if entry and not excluded(entry[3:])]


def _finish(common: Path, main: Path, plan: Path, record: BatchRecord, lane: Lane, landing: Landing,
            rules: LaneRules, notes: tuple[str, ...]) -> list[str]:
    """Step 10, main at the landing's tip: the record takes it (head, snapshot, the landing, landed) in one write."""
    record.head = landing.head
    record.snapshot = snapshot(main, plan, record.number, rules)
    lane.landings.append(landing)
    lane.state = 'landed'
    lane.pending = None
    write_record(common, record)
    return [*notes, landing_line(lane.task, landing)]


def check_main(main: Path, plan: Path, record: BatchRecord, rules: LaneRules) -> None:
    """Step 2, again at step 9: main on the batch's ref, at the record's head, its tree as the record's snapshot."""
    on_batch_ref(main, record)
    head = _git_line(main, 'rev-parse', '--verify', 'HEAD')
    if head != record.head:
        raise LandError(1, f'Main moved outside landings: {record.head}..{head}: git log; sessions.py land --accept '
                           f'{plan_word(plan, main)} {record.number} once explained.')
    now = snapshot(main, plan, record.number, rules)
    if now != record.snapshot:
        raise LandError(1, f'Main tree changed outside landings (snapshot {record.snapshot} -> {now}): git status; '
                           f'sessions.py land --accept {plan_word(plan, main)} {record.number} once explained.')


def prepare_lane(main: Path, plan: Path, record: BatchRecord, lane: Lane, rules: LaneRules) -> Prepared:
    """Steps 2-7 for one lane, in order, each refusal one LandError (1 repairable or stop for the owner, 2 environment).
    The plan is never re-read: it may have changed since --open (the snapshot leaves it out); owned = the record's."""
    check_main(main, plan, record, rules)
    if lane.agent is None:  # step 1's check (the caller's); kept so no call rebases a lane without one
        raise LandError(1, f'Task {lane.task} has no agent: sessions.py land --agents {plan_word(plan, main)} '
                           f'{record.number} {lane.task}=<agent id> first.')
    branch = lane_branch(lane.agent)
    folder, git_dir = _checked_tree(main, lane.task, lane.agent, branch)
    tree = Tree(main, folder)
    old = _git_line(tree, 'rev-parse', '--verify', 'refs/heads/' + branch)
    names = read_names(main)
    nothing_in_the_rebases_way(tree, record.head, f'Task {lane.task}: rebase')
    _rebase(tree, git_dir, lane.task, branch, old, record.head, names)
    tip = _git_line(tree, 'rev-parse', '--verify', 'refs/heads/' + branch)
    at = _git_line(tree, 'rev-parse', '--verify', 'HEAD')
    if at != tip:
        raise LandError(1, f"Task {lane.task}'s lane tree is at {at}, its branch {branch} at {tip}: resume its "
                           'builder.')
    if _git_line(tree, 'rev-list', '--count', f'{record.head}..{tip}') == '0':
        raise LandError(1, f'Task {lane.task}: no commits to land ({record.head}..{tip} is empty).')
    _owned_only(main, lane, f'{record.head}..{tip}')
    return Prepared(record.head, old, tip, folder, _messages_checked(main, lane.task, f'{record.head}..{tip}', names),
                    main)


def _checked_tree(main: Path, task: str, agent: str, branch: str) -> tuple[Path, Path]:
    """Step 3: the lane's worktree and its git dir. Found by its branch, else at its folder when listed there (off the
    branch: a rebase detaches HEAD, so the in-progress check comes before the branch check); nothing stopped mid-way
    (never aborted here), on the branch, clean (its entries listed: a stat-only ` M` shows its path)."""
    who = f"Task {task}'s lane tree (agent {agent})"
    tree = lane_tree(main, agent) or _listed_at(main, main.joinpath(*AGENT_FOLDER, AGENT_PREFIX + agent))
    if tree is None or not tree.is_dir():  # a folder deleted by hand stays listed until pruned
        raise LandError(1, f'{who} is not listed: resume its builder, or --given-up at close.')
    own = own_tree(main, tree, who)
    git_dir = Path(_git_line(own, 'rev-parse', '--absolute-git-dir'))
    if _in_progress(git_dir):
        raise LandError(1, f'{who} has a rebase or merge in progress: resume its builder (never aborted here).')
    symbolic = ask_git(own, 'symbolic-ref', '-q', 'HEAD')
    if symbolic.returncode != 0 or _text(symbolic.stdout) != 'refs/heads/' + branch:
        raise LandError(1, f'{who} is not on {branch}: resume its builder.')
    if _holds_another(own):  # the status below is silent about it
        raise LandError(1, HOLDS_ANOTHER.format(who=who, folder=tree))
    dirty = _dirty(own)
    if dirty:
        more = [f'+{len(dirty) - DIRTY_SHOWN} more'] if len(dirty) > DIRTY_SHOWN else []
        raise LandError(1, NL.join([f'{who} is not clean: resume its builder.', *dirty[:DIRTY_SHOWN], *more]))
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


def _holds_another(tree: Tree) -> bool:
    try:
        return git_start.holds_another(tree)
    except (OSError, subprocess.SubprocessError) as error:
        raise LandError(2, f'git ls-files failed in {tree.folder}: {error}') from None


def _clean(tree: Path | Tree) -> bool:
    return not _dirty(tree)


def _dirty(tree: Path | Tree) -> list[str]:
    """The tree's status entries, `XY path` (a rename's or copy's source after ` <- `); empty = clean."""
    ran = ask_git(tree, 'status', '--porcelain=v1', '-z', '--untracked-files=all')
    if ran.returncode != 0:
        raise LandError(2, f'git status failed in {_folder(tree)}: {_text(ran.stderr)}')
    fields = [field.decode('utf-8', errors='replace') for field in ran.stdout.split(NUL)]
    entries: list[str] = []
    index = 0
    while index < len(fields):
        entry = fields[index]
        index += 1
        if entry and ('R' in entry[:2] or 'C' in entry[:2]) and index < len(fields):  # `XY new`, then its source
            entry += ' <- ' + fields[index]
            index += 1
        if entry:
            entries.append(entry)
    return entries


def _rebase(tree: Tree, git_dir: Path, task: str, branch: str | None, old: str, head: str, names: Names,
            upstream: str | None = None, wording: Wording | None = None) -> None:
    """Step 4: the lane branch rebased onto the batch head in its own tree (mutating: no timeout, auto gc off). A
    conflict is aborted (this run's own rebase only) and the branch proved back at `old`, the tree clean -> 1; any
    other failure, or an abort that fails or does not restore -> 2 with git's words, scrubbed of listed names.
    land --branch: branch None = a detached tree (HEAD proved back); upstream = only the commits after it replayed
    (`rebase --onto head upstream`); rebase.updateRefs off, else a user's true moves any branch checked out nowhere
    that points into the range (the Pi branch)."""
    detached = NO_UPDATE_REFS if branch is None else ()
    ran = ask_git(tree, *detached, 'rebase', *(('--onto', head, upstream) if upstream else (head,)), mutating=True)
    if ran.returncode == 0:
        return
    words = _worded(wording, task)
    unmerged = ask_git(tree, 'ls-files', '-u', '-z')
    if unmerged.returncode != 0 or not unmerged.stdout:
        left = f' A rebase is left in progress in {tree.folder}.' if words.tree_kept and _in_progress(git_dir) else ''
        raise LandError(2, f'{words.subject}: rebase failed: {scrubbed(ran.stderr, names)}{left}')
    paths = sorted({field.decode('utf-8', errors='replace').partition(TAB)[2]
                    for field in unmerged.stdout.split(NUL) if field})
    aborted = ask_git(tree, 'rebase', '--abort', mutating=True)
    if aborted.returncode != 0:
        raise LandError(2, f'{words.subject}: rebase --abort failed in {tree.folder}: '
                           f'{scrubbed(aborted.stderr, names)}')
    now = _git_line(tree, 'rev-parse', '--verify', 'HEAD' if branch is None else 'refs/heads/' + branch)
    if now != old or _in_progress(git_dir) or not _clean(tree):
        raise LandError(2, f'{words.subject}: rebase --abort left {branch or "HEAD"} at {now} (was {old}) or the tree '
                           f'not clean in {tree.folder}: '
                           f'{scrubbed(aborted.stderr, names) or scrubbed(ran.stderr, names)}')
    raise LandError(1, f'{words.subject}: conflict rebasing onto {head} ({", ".join(paths)}): {words.conflict}')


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


def _messages_checked(main: Path, task: str, range_text: str, names: Names,
                      wording: Wording | None = None) -> tuple[str, ...]:
    """Step 7: each commit message line (subject = 1) against the main tree's names list (gitignored: absent in a
    lane tree), by the list's rules (holds_private). A hit names sha and line, never the name. No list ->
    the skip note; an unreadable list -> 2 (fails closed). Each -z entry starts with its sha (40 or 64 hex), else 2:
    a NUL inside a message would split an entry and pass a message line off as a sha. A privacy-mode project: each
    commit also through the scanner (D8(3); lazy import: mode-off never loads the privacy modules): a block -> 1, a
    scan that cannot run -> 2."""
    if names.unreadable is not None:
        raise LandError(2, names.unreadable)
    from privacy_landing import SCAN_FAILED, incoming_refusal
    refused = incoming_refusal(main, *range_text.split('..', 1))
    if refused is not None and refused[1].startswith(SCAN_FAILED):  # T8 M3: no content refusal, fails closed
        raise LandError(2, f'{_worded(wording, task).subject}: commit {refused[0]}: {refused[1]}: stop for the owner.')
    if refused is not None:
        raise LandError(1, f'{_worded(wording, task).subject}: commit {refused[0]}: {refused[1]}: fix that commit, '
                           'land again.')
    if not names.listed:
        return (SKIP_NOTE,)
    ran = run_git(main, 'log', '-z', '--no-show-signature', '--encoding=UTF-8', '--format=%H%n%B', range_text)
    if ran.returncode != 0:
        raise LandError(2, f'git log {range_text} failed in {main}: {_text(ran.stderr)}')
    entries = ran.stdout.split(NUL)
    if entries and not entries[-1]:  # -z ends each entry with NUL: the empty piece after the last
        entries.pop()
    for entry in entries:
        sha, _, message = entry.decode('utf-8', errors='replace').partition(NL)
        if not COMMIT_ID.fullmatch(sha):
            raise LandError(2, f'git log {range_text} in {main}: an entry does not start with a commit id (a NUL in a '
                               'commit message?): stop for the owner.')
        for number, line in enumerate(message.split(NL), start=1):
            if holds_private(names.entries, line):
                raise LandError(1, f'{_worded(wording, task).subject}: commit {sha} line {number} holds a private '
                                   f'name: {_worded(wording, task).reword}')
    return ()


def _folder(where: Path | Tree) -> Path:
    return Path(where.folder) if isinstance(where, Tree) else where


def _git_line(where: Path | Tree, *args: str) -> str:
    ran = ask_git(where, *args)
    answer = _text(ran.stdout)
    if ran.returncode != 0 or not answer:
        raise LandError(2, f'git {" ".join(args)} failed in {_folder(where)}: {_text(ran.stderr)}')
    return answer


def runner_candidates(env: Mapping[str, str], here: Path | None = None) -> tuple[Path, Path]:
    """Step 8's testing.py, in lookup order: installed beside the sessions skill (`here` = its folder, unresolved:
    linked skills), then in the Claude config's skills. Never the Sinter repo's copy: tests never reach the real runner."""
    here = here or Path(os.path.abspath(__file__)).parent
    return here.parent / 'testing' / 'testing.py', config_root(env) / 'skills' / 'testing' / 'testing.py'


def runner_path(env: Mapping[str, str], here: Path | None = None) -> Path | None:
    return next((path for path in runner_candidates(env, here) if path.is_file()), None)


def run_tests(tree: Path, since: str, output: Path, env: Mapping[str, str]) -> tuple[int, str]:
    """`testing.py run --since <since>` in `tree`, stdout and stderr to `output`, a file not there yet, no timeout (a
    targeted run takes minutes). env: the whole environment for the run (land_lane builds it). Returns (exit code,
    result_text); no runner, or an output file or interpreter that fails (OSError) -> LandError 2."""
    runner = runner_path(env)
    if runner is None:
        raise LandError(2, f'testing.py not found: tried {", ".join(map(str, runner_candidates(env)))}.')
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open('xb') as sink:  # its name can be guessed: a link waiting there is not followed
            # j587: targets picked from real objects, as the protected check reads them (refs/replace ignored)
            ran = subprocess.run([sys.executable, str(runner), 'run', '--since', since], cwd=tree,
                                 env={**env, 'GIT_NO_REPLACE_OBJECTS': '1', 'SINTER_JOB': 'none'},  # the gate, not the job's run
                                 stdin=subprocess.DEVNULL, stdout=sink, stderr=subprocess.STDOUT,
                                 creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
        written = output.read_text(encoding='utf-8', errors='replace')
    except OSError as error:
        raise LandError(2, f'Cannot run the tests (output {output}): {" ".join(str(error).split())}') from None
    return ran.returncode, result_text(written, ran.returncode)


def result_text(text: str, code: int) -> str:
    """The run's one line: `nothing to test` when no target read the paths, else its last `total` line."""
    lines = text.splitlines()
    if any(line.startswith(NOTHING_MARKER) for line in lines):
        return 'nothing to test'
    totals = [line.strip() for line in lines if line.startswith(TOTAL_MARKER)]
    return totals[-1] if totals else f'exit {code}, no total line'
