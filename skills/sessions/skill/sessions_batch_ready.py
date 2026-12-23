"""batch --ready: `sessions.py batch <plan.md> --ready [--from <task id>]`: which neighbouring tasks of a plan are free of
each other, and what ties the rest. Reports only: the planner writes the `Batch:` mark, `batch` proves it. Read-only:
no database, no session id."""

from __future__ import annotations

import re
from itertools import combinations
from pathlib import Path

from sessions_batch import _plan_text, _rules, _Stop, _test_paths, _top, _tracked
from sessions_lanes import (BATCH_MOST, PlanTask, _fold, dependencies, glob_match, is_glob, parse_plan,
                            risky_lists, shared_paths, shared_targets, with_derived, without_lines)

READY_LEAST = 3  # a shorter stretch rarely pays
TIES_MOST = 5
USUAL_BUILDER = 'Opus 18 min, Sonnet 9 (2026-12-22)'  # medians: the fan-out design's evidence README, section 6
NOT_CHECKED = 'Not checked here: files an earlier task creates (`batch` and `land --open` judge them).'
NO_TEST_MAP = 'No test map: test targets not compared.'

Pair = frozenset[str]


def run_batch_ready(folder: Path, plan: Path, from_task: str | None) -> int:
    """Exit 0 = a stretch of READY_LEAST or more, 1 = none, 2 = not a repo, unreadable plan, map or lane rules, no task
    heading, a task headed twice, an unknown `--from`."""
    try:
        top = _top(folder)
        text = _plan_text(folder, plan)[1]
        planned, _marks, refused = parse_plan(text)
        first = _first(planned, refused, plan, from_task)
        rest, _batches, refusals = parse_plan(without_lines(text, 1, first.line - 1))
        named_risky, risky_lines = risky_lists(text, first.line)  # a list before `first` still counts with --from
        rules = _rules(top)
        tasks = [with_derived(task, rules) for task in rest]
        test_paths = _test_paths(top)
        astray = _astray(rest, planned, _tracked(top))
    except _Stop as stop:
        print(str(stop))
        return 2
    ties, blocked, unnamed = _ties(tasks, test_paths)
    alone = unnamed | named_risky | {task_id for task_id, _path in astray} | {
        task.id for task in tasks if task.risky or task.unread or not task.files}
    stretches = _stretches([task.id for task in tasks], blocked, alone)
    long_enough = any(len(stretch) >= READY_LEAST for stretch in stretches)
    lines = [f'Free together: {_named(stretch)}.' if len(stretch) >= READY_LEAST
             else f'Two only: {_named(stretch)} (rarely worth it).' for stretch in stretches]
    lines = [*(lines or ['No tasks free together.']), *ties]
    if long_enough:
        lines.append(f'Usual builder: {USUAL_BUILDER}. Worth it for three or more parts of ten minutes and up, of '
                     'similar length.')
    if test_paths is None:
        lines.append(NO_TEST_MAP)
    without = [task.id for task in tasks if not task.files]
    if without:
        lines.append(f'Left out, no Files list: {_named(without)}.')
    if astray:
        lines.append(f'Paths not from the repo root, so not compared: {len(astray)}. First: {astray[0][1]} '
                     f'(Task {astray[0][0]}).')
    if refusals:
        lines.append(f'Plan lines not read, so not compared: {len(refusals)}. First: {refusals[0]}')
    code_names = [task.id for task in tasks if task.code_names]
    if code_names:
        lines.append(f'Produced names in a code block, not compared: {_named(code_names)}.')
    if risky_lines:
        lines.append(f'Risky lines not read (`Risky: yes`, in the task\'s section): {len(risky_lines)}. First: '
                     f'{risky_lines[0]}')
    print('\n'.join([*lines, NOT_CHECKED]))
    return 0 if long_enough else 1


def _first(tasks: list[PlanTask], refusals: list[str], plan: Path, from_task: str | None) -> PlanTask:
    if not tasks:
        refused = next((f' First refused: {words}' for words in refusals if 'a task heading reads' in words), '')
        raise _Stop(f'No task headings read (### Task <number> or ### T<number>).{refused}')
    ids = [task.id for task in tasks]
    twice = next((task_id for task_id in ids if ids.count(task_id) > 1), None)
    if twice is not None:
        raise _Stop(f'Task {twice} has more than one heading in the plan {plan}.')
    if from_task is None:
        return tasks[0]
    from_task = re.sub(r'^T(?=\d)', '', from_task)
    if from_task not in ids:
        raise _Stop(f'Task {from_task} is not in the plan {plan}.')
    return tasks[ids.index(from_task)]


def _astray(tasks: list[PlanTask], planned: list[PlanTask], tracked: set[str]) -> list[tuple[str, str]]:
    """(task id, path) of each Files entry the checks cannot place: not tracked, created by no task of the plan, and
    bare or under a first folder the repository lacks. A path outside backticks counts too."""
    files = {_fold(path) for path in tracked}
    folders = {path.split('/')[0] for path in files if '/' in path}
    endings = {Path(path).suffix for path in files} - {''}
    created = {_fold(span.path) for task in planned for span in task.files if span.verb == 'Create'}

    def lost(path: str) -> bool:
        folded = _fold(path)
        if folded in files or folded in created or ('/' in folded and folded.split('/')[0] in folders):
            return False
        return not (is_glob(path) and any(glob_match(path, known) for known in tracked))

    def path_like(word: str) -> bool:
        return Path(word).suffix in endings or ('/' in word and word.split('/')[0] in folders)
    found: list[tuple[str, str]] = []
    for task in tasks:
        found += [(task.id, path) for path in dict.fromkeys(span.path for span in task.files) if lost(path)]
        listed = ['/' + _fold(span.path) for span in task.files]
        loose = [word for word in dict.fromkeys(task.loose) if path_like(_fold(word))
                 and not any(path.endswith('/' + _fold(word)) for path in listed)]  # else a listed file named again
        found += [(task.id, word + ', not in backticks') for word in loose]
    return found


def _ties(tasks: list[PlanTask], test_paths: list[list[str]] | None) -> tuple[list[str], set[Pair], set[str]]:
    """The tie lines (TIES_MOST, most tasks first), every pair B1, B2 or B5 blocks, and the tasks with a reference that
    names no id: `batch` refuses those beside any other. A mention lets the earlier task land first, a produced name its
    producer; a producer standing after its user gets no landing order."""
    place = {task.id: index for index, task in enumerate(tasks)}
    listed = [task for task in tasks if task.files]
    blocked: set[Pair] = set()
    files: dict[str, tuple[str, set[str]]] = {}
    for first, a, second, b in shared_paths(listed):
        path = b.path if is_glob(a.path) and not is_glob(b.path) else a.path  # the file itself over a glob naming it
        files.setdefault(_fold(path), (path, set()))[1].update((first.id, second.id))
        blocked.add(frozenset((first.id, second.id)))
    groups: dict[tuple[str, bool], set[str]] = {}  # (task, whether it lands first): the tasks it ties
    mentions: list[tuple[str, str]] = []
    unread: dict[str, str] = {}
    for user, other, produced, words in dependencies(listed):
        if other is None:
            unread.setdefault(user, words)
            continue
        blocked.add(frozenset((user, other)))
        if produced:
            groups.setdefault((other, place[other] < place[user]), set()).add(user)
        else:
            mentions.append((user, other) if place[user] < place[other] else (other, user))
    for earlier, later in mentions:
        if earlier not in groups.get((later, False), ()):  # the later one produces what the earlier uses
            groups.setdefault((earlier, True), set()).add(later)
    targets: dict[tuple[str, ...], set[str]] = {}
    under_one: set[Pair] = set()
    for patterns, first, _a, second, _b in shared_targets(listed, test_paths):
        pair = frozenset((first.id, second.id))
        if pair not in blocked:
            targets.setdefault(tuple(patterns), set()).update(pair)
            under_one.add(pair)

    def in_order(ids: set[str]) -> list[str]:
        return [task.id for task in tasks if task.id in ids]
    ties = [(len(ids), f'Tied by {path}: {_named(in_order(ids))}. Split it, or one owner.')
            for path, ids in files.values()]
    ties += [(len(ids) + 1, f'Task {task_id} ties {_named(in_order(ids))} (named or its output used).'
              + (' Land it first.' if lands_first else '')) for (task_id, lands_first), ids in groups.items()]
    ties += [(len(ids), f'One test target ({patterns[0]}): {_named(in_order(ids))}.')
             for patterns, ids in targets.items()]
    ties += [(1, words) for words in unread.values()]
    ties.sort(key=lambda tie: -tie[0])
    return [line for _count, line in ties[:TIES_MOST]], blocked | under_one, set(unread)


def _stretches(row: list[str], blocked: set[Pair], alone: set[str]) -> list[list[str]]:
    """Runs of neighbours in `row`, each free of all others in it: longest first, no task in two."""
    found: list[list[str]] = []
    taken = set(alone)
    for size in range(BATCH_MOST, 1, -1):
        for start in range(len(row) - size + 1):
            run = row[start:start + size]
            if taken.isdisjoint(run) and not any(frozenset(pair) in blocked for pair in combinations(run, 2)):
                found.append(run)
                taken.update(run)
    return found


def _named(ids: list[str]) -> str:
    return f'Task{"" if len(ids) == 1 else "s"} {", ".join(ids)}'
