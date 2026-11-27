"""batch: the command `sessions.py batch <plan.md>` and `batch --lane-paths`: reads the plan, git's file lists and the
test map, runs sessions_lanes' parser and checks B1-B5, prints each batch's pass line and the run-and-land procedure
(the only copy of its text); `--lane-paths` refuses a lane's changed paths outside its task's Files. Read-only: no
database, no session id. Spec of record: the plan-batches plan, D2-D3 (j207).
Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from sessions_base import NO_WINDOW
from sessions_lanes import (Batch, LaneRules, PlanTask, _fold, batch_problems, glob_match, has_mark, is_glob,
                            load_lane_rules, parse_plan, with_derived)

GIT_SECONDS = 60
NO_BATCH = 'No batch: every task runs in order.'
NO_MAP = ' Component independence not checked.'


class _Stop(Exception):
    """A usage or environment fault: printed, exit 2."""


@dataclass(frozen=True)
class PlanCheck:
    """What `check_plan` read and proved: tasks already expanded by the lane rules' derived files."""
    top: Path
    plan_path: Path
    text: str
    tasks: list[PlanTask]
    batches: list[Batch]
    parse_refusals: list[str]
    problems: dict[int, list[str]]
    test_paths: list[list[str]] | None
    rules: LaneRules


def check_plan(folder: Path, plan: Path) -> PlanCheck:
    """Read the plan and git's file lists and the test map, expand each task by the lane rules, check B1-B5.
    Raises _Stop: not a repo, unreadable plan, bad `.claude/tests.json` or `.claude/lane-rules.json`."""
    top = _top(folder)
    plan_path = plan if plan.is_absolute() else folder / plan
    try:
        text = plan_path.read_bytes().decode('utf-8')
    except (OSError, UnicodeDecodeError) as error:
        raise _Stop(f'Cannot read the plan {plan}: {error}') from None
    rules = _rules(top)
    parsed, batches, parse_refusals = parse_plan(text)
    tasks = [with_derived(task, rules) for task in parsed]
    members = [task for batch in batches for member in batch.members for task in tasks if task.id == member]
    tracked = _tracked(top)
    ignored = _ignored(top, [span.path for task in members for span in task.files])
    test_paths = _test_paths(top)
    problems = batch_problems(tasks, batches, tracked, ignored, test_paths)
    return PlanCheck(top, plan_path, text, tasks, batches, parse_refusals, problems, test_paths, rules)


def _rules(top: Path) -> LaneRules:
    try:
        return load_lane_rules(top)
    except ValueError as error:
        raise _Stop(f'.claude/lane-rules.json: {error}') from None


def run_batch(folder: Path, plan: Path) -> int:
    """`batch <plan>`: parse the plan, prove each Batch mark against git's files and the test map, print. Exit 0 = every
    mark safe (each pass line, then its run-and-land steps; no mark = `No batch`); 1 = refusals (all listed, each good
    batch's pass line, no steps); 2 = usage: not a repo, unreadable plan, malformed `.claude/tests.json`."""
    try:
        checked = check_plan(folder, plan)
    except _Stop as stop:
        print(str(stop))
        return 2
    tasks, problems, test_paths = checked.tasks, checked.problems, checked.test_paths
    if not has_mark(checked.text):
        print(NO_BATCH)
        return 0
    refused = bool(checked.parse_refusals) or any(problems.values())
    lines: list[str] = list(checked.parse_refusals)
    for batch in checked.batches:
        if problems[batch.number]:
            lines.extend(problems[batch.number])
            continue
        lines.append(_pass_line(batch, tasks, test_paths))
        if not refused:
            lines.extend(procedure(_plan_order(batch, tasks), checked.plan_path, checked.top))
    print('\n'.join(lines))
    return 1 if refused else 0


LANE_USAGE = 'Usage: sessions.py batch --lane-paths <plan.md> <task id> <base>..<head> [--repo <path>]'


def run_batch_command(folder: Path, plan: Path, lane_paths: bool, task_id: str | None, range_text: str | None,
                      repo: str | None) -> int:
    """The `batch` dispatch: `--lane-paths` -> run_lane_paths, else run_batch; extra words or `--repo` without it = 2."""
    if lane_paths:
        return run_lane_paths(folder, plan, task_id or '', range_text or '', Path(repo) if repo else None)
    if task_id or range_text or repo:
        print(LANE_USAGE)
        return 2
    return run_batch(folder, plan)


def outside_paths(task: PlanTask, changed: Iterable[str]) -> list[str]:
    """The changed paths no Files span of the task names (a plain span = that path, a glob span = glob_match), sorted."""
    def inside(path: str) -> bool:
        return any(glob_match(span.path, path) if is_glob(span.path) else _fold(span.path) == _fold(path)
                   for span in task.files)
    return sorted({path for path in changed if not inside(path)})


def run_lane_paths(folder: Path, plan: Path, task_id: str, range_text: str, repo: Path | None) -> int:
    """`batch --lane-paths`: every path any commit of `<base>..<head>` touched (git log, so a file added then deleted
    still counts; plus the two-dot diff) must lie within the task's Files. Exit 0 = `Within Task <id>'s files: <k>
    paths.`; 1 = `Outside Task <id>'s files:` and each path a line; 2 = usage, unknown or twice-headed task, bad or three-dot range, not a repo."""
    if not task_id or not range_text or range_text.startswith('-') or '..' not in range_text or '...' in range_text:
        print(LANE_USAGE)
        return 2
    try:
        plan_path = plan if plan.is_absolute() else folder / plan
        try:
            text = plan_path.read_bytes().decode('utf-8')
        except (OSError, UnicodeDecodeError) as error:
            raise _Stop(f'Cannot read the plan {plan}: {error}') from None
        found = [task for task in parse_plan(text)[0] if task.id == task_id]
        if not found:
            raise _Stop(f'Task {task_id} is not in the plan {plan}.')
        if len(found) > 1:
            lines = ' and '.join(str(task.line) for task in found)
            raise _Stop(f'Task {task_id} has two headings in the plan {plan} (lines {lines}): which Files list?')
        top = _top(folder if repo is None else (repo if repo.is_absolute() else folder / repo))
        expanded = with_derived(found[0], _rules(top))
        changed = _changed(top, range_text)
    except _Stop as stop:
        print(str(stop))
        return 2
    outside = outside_paths(expanded, changed)
    if outside:
        print(chr(10).join([f"Outside Task {task_id}'s files:", *outside]))
        return 1
    print(f"Within Task {task_id}'s files: {len(changed)} paths.")
    return 0


def _changed(top: Path, range_text: str) -> set[str]:
    """Paths touched in the range: the union of its commits' names and the two-dot diff, renames as delete + add."""
    changed: set[str] = set()
    for args in (('log', '-z', '--name-only', '--no-renames', '--format=', range_text, '--'),
                 ('diff', '-z', '--name-only', '--no-renames', range_text, '--')):
        ran = _git(top, *args)
        if ran.returncode != 0:
            raise _Stop(f'Bad range {range_text}: {_text(ran.stderr)}')
        changed |= _nul_list(ran.stdout)
    return changed


def _pass_line(batch: Batch, tasks: list[PlanTask], test_paths: list[list[str]] | None) -> str:
    names = ', '.join(f'Task {member}' for member in batch.members)
    paths = {span.path for task in tasks if task.id in batch.members for span in task.files}
    return (f'Batch {batch.number}: {names}: disjoint ({len(paths)} paths), no dependency.'
            + (NO_MAP if test_paths is None else ''))


def procedure(batch: Batch, plan: Path, main_tree: Path | None = None) -> list[str]:
    """Spec D3 steps 1-6 for one batch, with its real task ids (in landing order: the caller passes plan order) and the
    plan's path; the only copy of this text. main_tree = the repo's top (report and output files go under its temp/);
    omitted -> `<main tree>`. Review I4: the status snapshot's excludes name real files, never a placeholder."""
    names = ', '.join(f'Task {member}' for member in batch.members)
    tree = main_tree.as_posix() if main_tree is not None else '<main tree>'
    inside = _relative(plan, main_tree)
    shown = inside if inside is not None else plan.as_posix()
    plan_argument = f'"{shown}"' if ' ' in shown else shown
    ledger = f'.superpowers/sdd/{plan.stem}/progress.md'
    excludes = ' '.join(f'":(exclude){item}"' for item in (*([inside] if inside is not None else []), ledger,
                                                              f'temp/batch{batch.number}-task-*'))
    prefix = f'Batch {batch.number}'
    arrows = '; '.join(f'Task {member} -> agent <agent id>' for member in batch.members)
    files = '; '.join(f'Task {member}: {tree}/temp/batch{batch.number}-task-{member}-report.md and '
                      f'{tree}/temp/batch{batch.number}-task-{member}-run.txt' for member in batch.members)
    order = ', then '.join(f'Task {member}' for member in batch.members)
    return [
        f'Run and land {prefix} ({names}):',
        f"1. Ledger = this plan's SDD progress.md, `{ledger}` in the main tree (kept elsewhere: that path, the same "
        f'every time; outside the main tree: drop its exclude). Its line before dispatch: `{prefix}: BASE <main HEAD '
        f'sha>; status <status hash>; {arrows}` (agent id added once dispatched). Status hash, in the main tree, the '
        f'same shell every time: `git status --porcelain -- . {excludes} | git hash-object --stdin`; a `fatal:` line '
        f'means no snapshot. handoff.md names the open batch.',
        f'2. Every task before Task {batch.members[0]} closed first. Dispatch {names} in one message: `lean-worker`, '
        f'`isolation: "worktree"`; a member whose worktree is refused (size cap, disk floor) runs in order after the '
        f"batch. Briefs: the task brief; a builder edits only inside its own tree; the main tree's path is for its two "
        f'temp/ files, report and output at absolute paths, the task id in each name ({files}); tests via '
        f'`testing.py run --one ...` only (never the tiered run: its locks and busy gate would pause the lanes); '
        f'commits with `git -c gc.auto=0`; no sessions.py state commands.',
        f'3. Land one at a time, plan order ({order}), controller only. `<tree>` = `{tree}/.claude/worktrees/'
        f'agent-<agent id>`, `<branch>` = `worktree-agent-<agent id>` (`git worktree list` shows both). Lane tree '
        f'clean (`git -C <tree> status --porcelain` empty, else resume its builder); main status hash = the '
        f"ledger's snapshot (else stop: `git status` in the main tree; nothing lands until the ledger explains the "
        f'difference); `git -C <tree> rebase <main HEAD>` (conflict: abort, resume the builder to repair in its tree, '
        f'land it last); then in the main tree `sessions.py batch --lane-paths {plan_argument} <task id> '
        f'<main HEAD>..<branch>`; in the lane tree `testing.py run --since <main HEAD>`. Each check: only exit 0 goes '
        f'on; 1 = not landed, resume the builder; 2 or 3 = not landed, reported; 75 = hold, ledger line, the user '
        f'told once. Both 0: `LAND_BASE` = main HEAD, then `git merge --ff-only <branch>` in the main tree; ledger '
        f'line `Task <id>: landed <LAND_BASE>..<head>` (shas).',
        "4. Task review on the ledger line's `<LAND_BASE>..<head>` (shas: HEAD moves once a later lane lands); the "
        "review brief quotes the landing run's record line (`testing.py status --json`). Fix rounds resume the lane's "
        'builder in its tree; each round lands again by step 3.',
        '5. Task closed: `sessions.py worktrees --clean agent-<agent id>`. The next task or batch starts once every '
        'member is closed; never two batches at once (B2 reads one batch). A lane given up: its task is rebuilt in '
        'order after the batch; then `git worktree unlock` and `remove`, and `git branch -D worktree-agent-<agent id>` '
        'after `git log main..<branch>` shows only the given-up commits (ledger line). Builder gone without a report: '
        'resume it (usage-limit rule); else a fresh builder in the same tree.',
        '6. After a controller compaction an open Batch line in the ledger means: inspect each lane (`git -C <tree> '
        'status`, `git log BASE..<branch>`), never re-dispatch. During a batch the controller commits nothing to main '
        'but landings.',
    ]


def _relative(plan: Path, main_tree: Path | None) -> str | None:
    """The plan's path relative to the main tree (the commands run there); None = outside it, or no tree given."""
    if main_tree is None:
        return None if plan.is_absolute() else plan.as_posix()
    try:
        return plan.resolve().relative_to(main_tree.resolve()).as_posix()
    except (ValueError, OSError):
        return None


def _plan_order(batch: Batch, tasks: list[PlanTask]) -> Batch:
    """The batch with its members in plan order, the order they land (review N3 e); ids B3 passed are each once."""
    position = {task.id: index for index, task in enumerate(tasks)}
    return Batch(batch.number, batch.line, tuple(sorted(batch.members, key=lambda member: position[member])))


def _git(folder: Path, *args: str, data: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(['git', *args], cwd=folder, capture_output=True, input=data, timeout=GIT_SECONDS,
                              stdin=None if data is not None else subprocess.DEVNULL,
                              creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise _Stop(f'git {args[0]} failed: {error}') from None


def _text(raw: bytes) -> str:
    return raw.decode('utf-8', errors='replace').strip()


def _top(folder: Path) -> Path:
    ran = _git(folder, 'rev-parse', '--show-toplevel')
    if ran.returncode != 0 or not _text(ran.stdout):
        raise _Stop(f'Not a git repository: {folder}')
    return Path(_text(ran.stdout))


def _nul_list(raw: bytes) -> set[str]:
    return {path for path in raw.decode('utf-8', errors='replace').split(chr(0)) if path}


def _tracked(top: Path) -> set[str]:
    ran = _git(top, 'ls-files', '-z')
    if ran.returncode != 0:
        raise _Stop(f'git ls-files failed: {_text(ran.stderr)}')
    return _nul_list(ran.stdout)


def _inside_repo(path: str) -> bool:
    """Whether git check-ignore can take it: a relative path that stays under the top (else it exits 128)."""
    return bool(path) and not path.startswith(('/', '..')) and not re.match(r'[A-Za-z]:', path)


def _ignored(top: Path, paths: list[str]) -> set[str]:
    """The given spans (exact strings) git ignores: `git check-ignore --stdin -z`."""
    asked = sorted({path for path in paths if _inside_repo(path)})
    if not asked:
        return set()
    ran = _git(top, 'check-ignore', '--stdin', '-z', data=(chr(0).join(asked) + chr(0)).encode('utf-8'))
    if ran.returncode not in (0, 1):
        raise _Stop(f'git check-ignore failed: {_text(ran.stderr)}')
    return _nul_list(ran.stdout)


def _test_paths(top: Path) -> list[list[str]] | None:
    """Each test target's `paths` from `.claude/tests.json`; None = the file is absent (no map)."""
    path = top / '.claude' / 'tests.json'
    try:
        data = json.loads(path.read_bytes().decode('utf-8-sig'))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise _Stop(f'.claude/tests.json cannot be read: {error}') from None
    targets = data.get('targets', []) if isinstance(data, dict) else None
    if not isinstance(targets, list):
        raise _Stop('.claude/tests.json: targets must be a list.')
    found: list[list[str]] = []
    for index, target in enumerate(targets):
        paths = target.get('paths') if isinstance(target, dict) else None
        if not isinstance(paths, list) or not all(isinstance(item, str) for item in paths):
            raise _Stop(f'.claude/tests.json: targets[{index}].paths must be a list of strings.')
        found.append(list(paths))
    return found
