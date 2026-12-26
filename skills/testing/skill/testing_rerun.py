"""`run --failed`: what the job's one targeted run failed, plus what the fix newly touches: the `always` targets, and
what a changed file picks that no failed test reaches. The line it writes is the job's proof (`covered`). Left open: a
changed file that a failed test does reach may break others too; the first run's passes stand for those, except where
the map calls the file `risky`: then all it picks runs again. A map changed since that run: the targets it judges by
other rules, or picks only now, run again for the whole range (`map_changes`)."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Mapping, Sequence

import testing_covered
import testing_lanes
import testing_once
import testing_select
import testing_turn
from testing_config import MAP_PATH, ConfigError, parse_config
from testing_launch import PAUSED_EXIT, Outcome
from testing_records import _append_lines, _who, now_utc, rebuild_status, stamp

SHOWN_PATHS = 2


@dataclass
class Extra:
    """What the fix adds to the rerun."""
    plan: Any = None               # testing.RunPlan of the added targets; None: nothing
    unproven: str | None = None    # why the rerun cannot prove the fix, whatever passes
    outcomes: dict[str, Outcome] = field(default_factory=dict)
    lines: list[dict[str, Any]] = field(default_factory=list)  # their run lines
    mapped: tuple[str, ...] = ()   # added because the map changed
    map_known: bool = False        # the map was compared: what it changed is in the plan


def _names(text: bytes) -> list[str]:
    return [name for name in text.decode('utf-8', 'surrogateescape').split('\0') if name]


def _new_commits(root: Path, job: str, start: str, end: str, every: bool = False) -> list[str] | None:
    """The job's own commits on one side of start...end: not one the other side holds under another sha (a rebase; same
    patch id), not one whose subject names another job (`every`: that one too). None: git failed."""
    listed = testing_covered._git(root, 'log', '--format=%H%x09%s', f'{start}..{end}')
    if listed.returncode != 0:
        return None
    rows = [row.partition('\t') for row in listed.stdout.decode('utf-8', 'replace').splitlines()]
    if not rows:
        return []
    held = set(testing_covered._patch_ids(root, f'{end}..{start}').values())
    patches = testing_covered._patch_ids(root, f'{start}..{end}')
    own_only = testing_once.JOB_ID.fullmatch(job) is not None  # another kind of id: no subject names it

    def others(subject: str) -> bool:
        named = testing_once.covered_jobs(subject)
        return own_only and bool(named) and job not in named

    return [sha for sha, _, subject in rows if patches.get(sha, sha) not in held and (every or not others(subject))]


def fix_paths(root: Path, job: str, failed_head: str, hooks: Any) -> tuple[str, ...] | None:
    """The paths the job changed since the run on `failed_head`, by its new commits or by one a rebase dropped. None:
    git cannot tell."""
    try:
        changed = hooks._changed_since(root, failed_head)
        sides = [_new_commits(root, job, failed_head, 'HEAD'), _new_commits(root, job, 'HEAD', failed_head)]
        if changed is None or None in sides:
            return None
        touched: set[str] = set()
        for sha in [sha for side in sides for sha in side or ()]:
            # -c: of a merge, only what differs from every parent (its own resolution)
            shown = testing_covered._git(root, 'diff-tree', '-c', '-r', '--root', '--no-commit-id', '--name-only',
                                         '--no-renames', '--ignore-submodules=none', '-z', sha)
            if shown.returncode != 0:
                return None
            touched.update(_names(shown.stdout))
    except (OSError, subprocess.TimeoutExpired):
        return None
    return tuple(sorted(touched & set(changed)))


def _asks_every(root: Path, job: str, last: Mapping[str, Any]) -> bool:
    """Whether the job's range, rerun, still had every commit asked, so its line may speak for another job's commits:
    the run before did, and since then no commit of another job came in or went (fix_paths leaves those out)."""
    start = str(last.get('head'))
    sides = [(_new_commits(root, job, *side, every=True), _new_commits(root, job, *side))
             for side in ((start, 'HEAD'), ('HEAD', start))]
    return last.get('any_job') is True and all(every is not None and every == own for every, own in sides)


def map_changes(config: Any, root: Path, commit: str, base: str, hooks: Any) -> tuple[str, ...] | None:
    """The targets of base..HEAD whose pass under the map at `commit` says nothing under this one: their entry differs
    (a note, a budget or a raised time limit does not count), or only this map picks them. None: every target may be
    judged otherwise (another part of the map differs), or the old map cannot be read."""
    if hooks._same_map(root, commit):
        return ()
    text, changed = hooks._git(root, 'show', f'{commit}:{MAP_PATH}'), hooks._changed_since(root, base)
    try:
        before = parse_config(text or '')
    except ConfigError:
        return None
    def shared(which: Any) -> Any:  # the hashes and `covers` follow the entries, which are compared one by one
        return replace(which, targets=(), hashes={}, full=replace(which.full, covers=None))

    if changed is None or shared(before) != shared(config):
        return None
    picked, was = hooks.select(config, changed), hooks.select(before, changed)
    if picked.full or was.full or picked.uncovered:
        return None

    def judged_otherwise(name: str) -> bool:
        if name not in was.targets:
            return True
        rules = [replace(each.target(name), timeout_seconds=None, budget_seconds=None) for each in (before, config)]
        return rules[0] != rules[1] or hooks._timeout(config, name) < hooks._timeout(before, name)
    return tuple(name for name in picked.targets if judged_otherwise(name))


def merged(first: Any, last: Any) -> Any:
    """One plan of two on the same tree; a unit both chose runs as `last` has it."""
    first.units = [*(unit for unit in first.units if unit not in last.units), *last.units]
    for part in ('narrowed', 'picks', 'reused'):
        kept = {unit: said for unit, said in getattr(first, part).items() if unit not in last.units}
        setattr(first, part, kept | {unit: said for unit, said in getattr(last, part).items() if unit in last.units})
    return first


def _rerun_whole(config: Any, failed: Mapping[str, Sequence[str]]) -> set[str]:
    """The failed targets whose whole command runs again: no test named, or no `one` command to name it to."""
    return {name for name, tests in failed.items()
            if name != 'full' and (not tests or '{test}' not in (config.target(name).one or ()))}


def _unreached(config: Any, root: Path, paths: Sequence[str], failed: Mapping[str, Sequence[str]],
               hooks: Any) -> tuple[str, ...]:
    """The paths that pick a target and that nothing rerun reads: no failed test's file reaches them, no target they
    pick reruns whole (an `always` or outbid `fallback` target is not picked: it is no test of the path). The map's
    `risky` ones: until every target they pick reruns whole. The full command rerun: only what picks a target beside
    it."""
    picks = {path: set(hooks._category(config, path)[1]) for path in paths}
    if 'full' in failed:
        return tuple(path for path in paths if picks[path] & set(config.beside))
    whole = _rerun_whole(config, failed)
    risky = {path for path in paths if picks[path] - whole and hooks.matches(config.risky, path)}
    asked = [path for path in paths if path not in risky and picks[path] and not picks[path] & whole]
    tests = {test.split('::')[0] for ids in failed.values() for test in ids}
    return tuple(sorted(risky | (set(asked) - testing_select.reached(root, asked, tests) if asked else set())))


def extra_work(config: Any, root: Path, job: str, last: Mapping[str, Any], records: Sequence[Mapping[str, Any]],
               failed: Mapping[str, Sequence[str]], args: argparse.Namespace, hooks: Any) -> Extra:
    """What to run beside the failed tests. Nothing when no rerun can prove the job (its first run did not, uncommitted
    edits, a map that may judge every target otherwise): the --fix run its note names then selects the whole range."""
    if last.get('committed_tree') is not True or last.get('only_failed') is not True or last.get('gone') \
            or not last.get('base') or hooks._git(root, 'status', '--porcelain', '--untracked-files=no') != '':
        return Extra()
    if 'full' in failed and (not config.beside or not hooks._same_map(root, str(last.get('head')))):
        return Extra()  # the full command covers every target; under another map, others than it ran
    if not {name for name in failed if name != 'full'} <= {target.name for target in config.targets}:
        return Extra()
    paths = fix_paths(root, job, str(last['head']), hooks)
    if paths is None:
        return Extra(unproven=testing_once.FIX_UNKNOWN)
    mapped = map_changes(config, root, str(last['head']), str(last['base']), hooks)
    if mapped is None:
        return Extra(unproven=testing_once.OTHER_MAP)
    if not paths and not mapped:
        return Extra(map_known=True)
    if hits := [path for path in paths if hooks.matches(config.full_on, path)]:
        return Extra(unproven=f'the fix changed {hits[0]}, which selects every target')
    new_work = _unreached(config, root, paths, failed, hooks)

    def planned(**asked: Any) -> Any:
        return hooks.plan_run(config, root, records, argparse.Namespace(
            **{**vars(args), 'failed': False, 'full': False, 'since': None, 'fresh': False, **asked}), now_utc())

    plans = [*([planned(files=[str(root / path) for path in paths], new_work=new_work)] if paths else []),
             *([planned(since=last['base'], select_since=last['base'], only=list(mapped))] if mapped else [])]
    if any(plan.error is not None for plan in plans):
        return Extra(unproven=testing_once.FIX_UNKNOWN)
    plan = plans[-1]
    if len(plans) == 2:  # the whole range's pick of a target stands for the fix's
        plan = merged(plans[0], plan)
    for unit in mapped:  # the same content under the same command, but slower than this map allows
        if (plan.reused.get(unit, {}).get('seconds') or 0) > hooks._timeout(config, unit):
            del plan.reused[unit]
    plan.units = [unit for unit in plan.units if unit not in _rerun_whole(config, failed)]  # once is enough
    return Extra(plan if plan.units else None, mapped=mapped, map_known=True)


def added_text(config: Any, extra: Extra, hooks: Any) -> str:
    """The output's one line: what the rerun added, and why."""
    def why(unit: str) -> str:
        if unit in extra.mapped:
            return 'the map changed for it'
        if config.target(unit).always:
            return 'runs on any change'
        paths = extra.plan.picks.get(unit, [])
        more = f' and {len(paths) - SHOWN_PATHS} more' if len(paths) > SHOWN_PATHS else ''
        reason = 'risky in the map' if any(hooks.matches(config.risky, path) for path in paths) \
            else 'which no failed test reads'
        return f'the fix changed {", ".join(paths[:SHOWN_PATHS])}{more}, {reason}'
    return 'added for the fix: ' + '; '.join(f'{unit} ({why(unit)})' for unit in extra.plan.units)


def _take_turn(config: Any, root: Path, records: Sequence[Mapping[str, Any]], extra: Extra, report: Any,
               turn: testing_turn.Turn, hooks: Any) -> tuple[str, str] | None:
    """The machine's test slots, when an added target is heavy. (note, reason) to pause on; None: go."""
    holder = testing_lanes.turn_or_holder(turn, config, root, records, extra.plan, report, hooks)
    if holder is not None:
        return testing_turn.paused_note(holder), 'memory' if turn.memory_gated else f'test turn held ({holder})'
    held = hooks.own_hold(os.environ) if turn.descriptors and not turn.nested else None
    return None if held is None else (f'PAUSED: {held}', 'own load')


def _run_added(config: Any, root: Path, records: Sequence[Mapping[str, Any]], extra: Extra, report: Any,
               args: argparse.Namespace, folder: Path, work: Path, turn: testing_turn.Turn,
               hooks: Any) -> tuple[str, str, str] | None:
    """Runs the added targets as a targeted run would: slots, memory, narrowed files, run lines. The pause, if any."""
    plan, cannot = extra.plan, {}
    for unit, record in plan.reused.items():
        report.data['reused'].append({'name': unit, **{key: record.get(key) for key in ('time', 'head', 'who')}})
        report.say(f'{"REUSED":<11}{unit}  {hooks._reuse_text(record, now_utc())}')
    to_run = [unit for unit in plan.units if unit not in plan.reused]
    for unit in to_run:
        argv, junit = hooks._unit_command(config, unit, plan, root)
        if hooks.resolve_argv(argv, os.environ, Path('junit.xml') if junit else None, root,
                              Path('basetemp')) is None:
            cannot[unit] = hooks._cannot_start_reason(argv, os.environ)
            report.say(f'{"CANNOT RUN":<11}{unit}  ({cannot[unit]})')
    try:
        for sub in ('logs', 'junit'):
            (folder / sub).mkdir(parents=True, exist_ok=True)
        place = work if args.no_record else folder
    except OSError:
        place = work
    lanes = testing_lanes.run_lanes(config, False, len(to_run) - len(cannot), turn)
    context = testing_lanes.LaneContext(config, root, folder, place, records, plan, turn, report, args, cannot, {},
                                        place == folder, lanes, hooks)
    ran = testing_lanes.run_units(context, to_run)
    extra.outcomes = ran.outcomes
    if place == folder:
        done = [unit for unit in ran.started if ran.outcomes[unit].word in ('PASS', 'FAIL')]
        extra.lines = hooks._run_fields(hooks._record_lines(config, root, plan, done, ran.outcomes, report,
                                                            tier_line=False, ran=ran), turn)
    return ran.paused


def _still_failing(extra: Extra) -> dict[str, list[str]]:
    """The added targets the next rerun has to run: failed, or not run (a timeout before them, a tool missing)."""
    found: dict[str, list[str]] = {}
    for unit in extra.plan.units if extra.plan is not None else ():
        outcome = extra.outcomes.get(unit)
        if unit in extra.plan.reused or outcome is not None and outcome.word == 'PASS':
            continue
        named = testing_once.failed_tests(outcome.log) if outcome is not None and outcome.reason != 'timeout' else []
        narrowed = extra.plan.narrowed.get(unit)
        found[unit] = named or list(narrowed.files or () if narrowed is not None else ())
    return found


def run_failed(config: Any, root: Path, args: argparse.Namespace, report: Any, records: Sequence[Mapping[str, Any]],
               folder: Path, turn: testing_turn.Turn, hooks: Any) -> int:
    """Writes the job's next line with what still fails. `hooks`: the testing module, read at call time."""
    job = testing_once.job_id(root, args.job, None, os.environ)
    if job is None:  # no id to go by: this session's last targeted run
        mine = _who()['session']
        job = next((r.get('job') for r in reversed(records) if r.get('kind') == testing_once.JOB_KIND
                    and (r.get('who') or {}).get('session') == mine), None)
    last = None if job is None else testing_once.last_run(records, job)
    if last is None:
        print('--failed: no targeted run is recorded for this job (pass --job ID)', file=sys.stderr)
        return 2
    failed = dict(last.get('failed') or {})
    report.data.update(scope=f'failed tests of {job} (--failed)', full=False, selected=list(failed), not_running={})
    if not failed:
        report.say(f'testing.py run: {job}: nothing failed, nothing to rerun')
        return report.finish(0)
    report.say(f'testing.py run: {job}: what failed, in {", ".join(failed)}')
    started_on = testing_once._git(root, 'rev-parse', 'HEAD').strip()
    tested = hooks.tree_entries(root)
    extra = extra_work(config, root, job, last, records, failed, args, hooks)
    pause = None
    if extra.plan is not None:
        report.data.update(selected=list(dict.fromkeys([*failed, *extra.plan.units])), added=list(extra.plan.units))
        report.say(added_text(config, extra, hooks))
        pause = _take_turn(config, root, records, extra, report, turn, hooks)
    unit_paused = next((u for u in extra.plan.units if u not in extra.plan.reused), None) if pause else None
    if pause is None:
        with tempfile.TemporaryDirectory(prefix='sinter-tests-', ignore_cleanup_errors=True) as temp:  # a log still
            # held by a stopped test process never costs the result
            work = Path(temp)
            for sub in ('logs', 'junit'):
                (work / sub).mkdir(exist_ok=True)
            words, still, gone = _rerun(config, root, failed, last, report, work, turn, hooks)
            if extra.plan is not None:
                stopped = _run_added(config, root, records, extra, report, args, folder, work, turn, hooks)
                extra.lines = [{**line, 'job': job} for line in extra.lines]
                if stopped is not None:
                    pause, unit_paused = (stopped[0], stopped[2]), stopped[1]
            for unit, tests in _still_failing(extra).items():  # []: the whole target, wider than any list
                both = unit in still and not (still[unit] and tests)
                still[unit] = [] if both else list(dict.fromkeys([*still.get(unit, []), *tests]))
    if pause is not None:  # no job line: the same command again, the added targets' passes reused
        report.note(pause[0])
        if not args.no_record:
            _append_lines(folder, [*extra.lines, hooks._paused_line(unit_paused, pause[1])])
        return report.finish(PAUSED_EXIT)
    words += [outcome.word for outcome in extra.outcomes.values()]
    base = last.get('base') if isinstance(last.get('base'), str) and last.get('base') else None
    # the whole range: the fix may have brought a path without a target
    changed = None if base is None else hooks._changed_since(root, base)
    selected = hooks.select(config, changed or ())
    head, why = hooks._unproven(config, root, tested, base,
                                selected.uncovered or (() if 'full' in failed else selected.forced_full_by),
                                'full' in failed or selected.full and config.full.command is not None)
    why = why or extra.unproven
    if why is None and head != started_on and fix_paths(root, job, started_on, hooks) != ():
        why = testing_once.NOT_HEAD  # the fix was committed while the tests ran: nothing was added for it
    if why is None and (last.get('committed_tree') is not True or base is not None and changed is None):
        why = testing_once.FIRST_RUN  # its passes count too, however many reruns lie between
    if why is None and not extra.map_known and not hooks._same_map(root, str(last.get('head'))):
        why = testing_once.OTHER_MAP
    proven = why is None
    # `covered` trusts a fixed job (the failures all pass on this rerun) only when the first run had nothing but
    # PASS and FAIL units, a known base, HEAD's own content rerun and no vanished test; a `--target` run has no
    # base and never counts.
    # Beside the failed tests only what the fix newly touches runs: a fixed job is covered. The first run must itself
    # have run on committed work, else its passes prove nothing about the commits.
    fixed = (last.get('only_failed') is True and proven and base is not None
             and not still and not gone
             and bool(words) and all(word == 'PASS' for word in words))
    line = {'kind': testing_once.JOB_KIND, 'job': job, 'head': head,
            'time': stamp(now_utc()), 'failed': still, 'who': _who(), 'base': base, 'committed_tree': proven,
            'only_failed': last.get('only_failed') is True, 'clean': fixed,
            'any_job': _asks_every(root, job, last), **({'gone': gone} if gone else {}),
            **({'fix': True} if last.get('fix') is True else {})}  # the fix lineage stays marked
    if not args.no_record and not _append_lines(folder, [*extra.lines, line]):
        report.note(f'not recorded: the record folder cannot be written ({folder})')
    elif extra.lines:
        rebuild_status(folder, config, hooks.main_root(root), now_utc())
    if why is None and last.get('only_failed') is not True:
        why = testing_once.NOT_STARTED
    if base is not None and not still and gone:
        report.note(testing_once.gone_text(gone))
    if base is not None and not still and why:
        report.note(testing_once.unproven_note(why))
    hooks.say_repeated(config, records, list(still), report)
    return report.finish(1 if 'FAIL' in words else 3 if 'CANNOT RUN' in words
                         else PAUSED_EXIT if 'PAUSED' in words else 0)


def _rerun(config: Any, root: Path, failed: Mapping[str, Sequence[str]], last: Mapping[str, Any], report: Any,
           work: Path, turn: testing_turn.Turn,
           hooks: Any) -> tuple[list[str], dict[str, list[str]], dict[str, list[str]]]:
    """The failed tests again: the outcome words, what still fails, and what vanished."""
    words: list[str] = []
    still: dict[str, list[str]] = {}
    # kept: a vanished test is never a quiet pass
    gone: dict[str, list[str]] = {n: list(t) for n, t in (last.get('gone') or {}).items()}

    def vanished(name: str, ids: Sequence[str], why: str) -> None:
        gone[name] = list(dict.fromkeys([*gone.get(name, []), *ids]))
        report.say(f'{"GONE":<11}{name}  ({why}): {", ".join(ids)}')

    for name, tests in failed.items():
        command, junit = hooks._unit_command(config, name)
        if tests:
            lost = [t for t in tests if not testing_once.still_there(root, t)]
            if lost:
                vanished(name, lost, 'renamed or removed')
                tests = [t for t in tests if t not in lost]
                if not tests:
                    continue
        one = None if name == 'full' else config.target(name).one
        for attempt in range(2):  # a second pass runs the ids left after pytest named a removed one
            argv = testing_once.rerun_argv(command, one, tests)
            outcome = hooks.run_command(name, argv, root, work, hooks._timeout(config, name),
                                        junit and argv == list(command), turn.child_env())
            report.result(outcome, keep_log=False)
            first_failure = outcome.word == 'FAIL' and attempt == 0
            lost = testing_once.missing_tests(outcome.log, tests, root) if first_failure else []
            if not lost:
                break
            vanished(name, lost, 'not found: removed by the fix')
            tests = [t for t in tests if t not in lost]
            if not tests:
                outcome = None
                break
        if outcome is None:
            continue
        words.append(outcome.word)
        if outcome.word == 'FAIL':
            still[name] = testing_once.failed_tests(outcome.log) or tests
        elif outcome.word != 'PASS':
            still[name] = tests
    return words, still, gone
