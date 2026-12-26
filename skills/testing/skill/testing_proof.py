"""`testing.py proof BASE SHA`: has all that the commit SHA needs passed? Asked before a push's test run (what is left to
run) and after it (`--started`: may SHA go out?). Selection, ids and map come from the commits; the disk counts only for
`uncommitted_*`, for the test files a run would narrow to and for what must be checked out. Read only. `--plan`: runs no
command of the project either; asked before the user agreed to run its code."""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import testing_budget
import testing_covered
import testing_once
import testing_select
from testing_config import MAP_PATH, Config, ConfigError, parse_config
from testing_records import _ended, full_reuse, now_utc, parse_time, read_records, target_reuse

Records = Sequence[Mapping[str, Any]]
NO_BASE = '-'
ANY_AGE_HOURS = 24.0 * 365 * 100
LEFT = ('to_run', 'cannot_start')
SKIPPED = 'all its tests were skipped: nothing proven, nothing failed'
SKIPPED_AFTER_FAILURE = 'it failed on this content, and since then all its tests were skipped'
NOT_COMMITTED = 'The test map is not committed.'
ID_UNREAD = "its id needs the output of the map's tool_versions: --plan runs no command, so it counts as still to run"


@dataclass(frozen=True)
class Unit:
    name: str                              # a target, or 'full': the map's full command
    state: str                             # passed, to_run, skipped, cannot_start
    expected_seconds: float | None = None  # to_run only
    why: str | None = None
    id_unread: bool = False                # to_run only because --plan runs no command: it may have passed


@dataclass(frozen=True)
class Waiting:
    """A target left out though `paths`, changed, are in its inputs or keys: only a full run tests them."""
    name: str
    paths: tuple[str, ...]


@dataclass(frozen=True)
class Proof:
    base: str | None
    sha: str
    every_target: str | None = None  # why all of them (`run --full`); None: `run --since BASE`
    by: str = 'nothing'              # jobs, targets, nothing
    selected: tuple[Unit, ...] = ()
    waiting: tuple[Waiting, ...] = ()
    uncovered: tuple[str, ...] = ()
    how_tests_run_changed: tuple[str, ...] = ()
    uncommitted_read: tuple[str, ...] = ()  # a run would test these and SHA lacks them: the caller refuses, exit does not
    uncommitted_other: tuple[str, ...] = ()
    cannot_tell: str | None = None
    no_map: bool = False

    @property
    def exit(self) -> int:
        return 2 if self.cannot_tell is not None else int(any(unit.state in LEFT for unit in self.selected))


def proof(root: Path, records: Records, base: str, sha: str, started: datetime | None, now: datetime,
          plan: bool = False) -> Proof:
    import testing  # noqa: PLC0415  testing.py imports this module: imported when called, never at load
    head, start = testing.resolve_commit(root, sha), None if base == NO_BASE else testing.resolve_commit(root, base)
    found = Proof(start, head or sha)

    def unknown(why: str) -> Proof:
        return replace(found, cannot_tell=why)

    if head is None or start is None and base != NO_BASE:
        return unknown(f'{sha if head is None else base} is not one commit here')
    if testing.resolve_commit(root, 'HEAD') != head:
        return unknown('SHA is not HEAD: a run tests the folder, which holds HEAD')
    if start is not None and testing._git(root, 'merge-base', '--is-ancestor', start, head) is None:
        return unknown(testing_once.OUTSIDE)
    listing = testing._git(root, 'ls-tree', '-r', '-z', '--full-tree', head)
    diff = '' if start is None else testing._git(root, 'diff-tree', '-r', '-z', '--name-only', '--no-renames',
                                                 '--ignore-submodules=none', start, head, '--')
    if listing is None or diff is None:
        return unknown('git cannot list the commit')
    blobs = {path: meta.split(' ', 2) for meta, _, path in
             (row.partition('\t') for row in testing._nul_split(listing))}
    entries = {path: testing.entry_id(mode, blob) for path, (mode, _, blob) in blobs.items()}
    changed = sorted(entries if start is None else testing._nul_split(diff))
    config = None
    if MAP_PATH in entries:
        try:
            config = parse_config(testing._git(root, 'cat-file', 'blob', blobs[MAP_PATH][2]) or '')
        except ConfigError as error:
            return unknown(str(error))
    elif _stray_map(testing, root):
        return unknown(NOT_COMMITTED)
    # A map changed and changed back is not in the diff, but the jobs between ran by it.
    map_changed = MAP_PATH in changed or start is not None and testing._git(
        root, 'rev-list', '--full-history', '-n', '1', f'{start}..{head}', '--', MAP_PATH) != ''
    found = replace(found, no_map=config is None, how_tests_run_changed=tuple(sorted(
        {path for path in changed if path.rsplit('/', 1)[-1] == 'conftest.py'
         or config is not None and testing.matches(config.full_on, path)} | ({MAP_PATH} if map_changed else set()))))
    blind = False
    if config is not None:
        found, blind = _judged(testing, found, config, root, records, entries, changed, map_changed, started, now,
                               plan)
    differing = _uncommitted(testing, root, entries)  # last: an edit made while the above read the disk is seen
    if differing is None:
        return unknown(testing_once.NESTED)
    read = _read_by(testing, config, entries, any(
        unit.name == 'full' and unit.state == 'to_run' and not unit.id_unread for unit in found.selected))
    found = replace(found, uncommitted_read=tuple(path for path in differing if read(path)),
                    uncommitted_other=tuple(path for path in differing if not read(path)))
    if testing.resolve_commit(root, 'HEAD') != head:
        return unknown('HEAD moved meanwhile')
    return unknown(testing_once.NOT_HEAD) if blind else found


def _judged(testing: Any, found: Proof, config: Config, root: Path, records: Records, entries: Mapping[str, str],
            changed: Sequence[str], map_changed: bool, started: datetime | None, now: datetime,
            plan: bool) -> tuple[Proof, bool]:
    """`found` with what SHA needs and its state; True: a unit still to run reads a path that is not checked out."""
    paths = testing._outside_agent_worktrees(changed)  # as the run picks
    picked = testing.select(config, paths)
    every = ('there is no commit to compare with' if found.base is None else 'the test map changed' if map_changed
             else 'a path every target depends on changed' if picked.full
             else 'a full run failed on this commit' if _full_failed(records, found.sha) else None)
    whole = every is not None and config.full.command is not None  # it may read any path
    left_out = {target.name: tuple(path for path in paths if testing.matches(target.inputs + target.keys, path))
                for target in config.targets if every is None and target.name not in picked.targets}
    read = {MAP_PATH, *(path for path in paths for target in config.targets if testing.matches(target.keys, path))}
    found = replace(found, every_target=every, waiting=tuple(
        Waiting(name, hits) for name, hits in left_out.items() if hits), uncovered=() if whole else tuple(sorted(
            {*picked.uncovered, *picked.forced_full_by, *(set(changed) - set(paths))} - read)))
    narrowed: dict[str, testing_select.Narrowed] = {}
    if every is not None:
        names = ['full', *config.beside] if whole else [target.name for target in config.targets]
    elif not picked.targets:
        return found, False
    elif not testing_covered.untested(root, str(found.base), found.sha, records, testing_covered.counted_by(config)):
        return replace(found, by='jobs'), False
    else:  # on the disk, as the run does: both then name the same files
        targets = {name: config.target(name) for name in picked.targets}
        picks = {name: [p for p in paths if testing.matches(t.inputs, p)] for name, t in targets.items()}
        narrowed = testing_select.narrow(
            root, {name: (t.command, t.paths) for name, t in targets.items()}, picks,
            {name: [p for p in picks[name] if not testing.matches(t.paths, p)] for name, t in targets.items()})
        names = [name for name in picked.targets if narrowed[name].files != ()]
    if not names:
        return found, False

    def expected(name: str) -> float | None:
        seconds, share = testing._expected(records, name), narrowed[name].share if name in narrowed else 1.0
        return None if seconds is None else round(seconds * share, 3)

    if plan and config.tool_versions:  # every id holds their output
        return replace(found, by='targets', selected=tuple(
            Unit(name, 'to_run', expected(name), ID_UNREAD, id_unread=True) for name in names)), False

    extras, absent = testing.extras_text(config, root), testing._absent(root)
    ids = {target.name: testing.target_id(config, target, entries, extras) for target in config.targets}
    full_id = testing.full_id(config, entries, extras)

    def passed(name: str, rules: Config, lines: Records) -> bool:
        if name == 'full':
            return full_reuse(_command_alone(rules), lines, full_id, ids, now) is not None
        files = narrowed[name].files if name in narrowed else None
        return target_reuse(rules, lines, name, ids[name], now, files) is not None

    def failure(name: str, line: Mapping[str, Any]) -> bool:
        key, content = ('full_id', full_id) if name == 'full' else ('target_id', ids[name])
        return (line.get('kind') == 'run' and line.get('target') == name and line.get('passed') is False
                and line.get(key) == content and line.get('config') == config.hashes[name])

    def misses(name: str) -> bool:
        if absent is None or name == 'full':
            return absent != ()
        reads = config.target(name).inputs + config.target(name).keys + config.full_on
        return any(testing._may_read(reads, path) for path in absent)

    def unit(name: str) -> Unit:
        state, why = _state(lambda rules, lines: passed(name, rules, lines), lambda line: failure(name, line), config,
                            records, started)
        if state != 'to_run':
            return Unit(name, state, why=why)
        argv, junit = testing._unit_command(config, name)
        if testing.resolve_argv(argv, os.environ, Path('junit.xml') if junit else None, root, Path('temp')) is None:
            return Unit(name, 'cannot_start', why=testing._cannot_start_reason(argv, os.environ))
        return Unit(name, state, expected(name), why)

    units = tuple(map(unit, names))
    return replace(found, by='targets', selected=units), any(u.state in LEFT and misses(u.name) for u in units)


def _state(passed: Callable[[Config, Records], bool], failure: Callable[[Mapping[str, Any]], bool], config: Config,
           records: Records, started: datetime | None) -> tuple[str, str | None]:
    """(state, why): the reuse rules as they stand; else, on what was recorded since `started`, without age limit or
    older failures. A skip answers no failure: one that no pass came after still counts, however old."""
    if passed(config, records):
        return 'passed', None
    if started is None:
        return 'to_run', None
    begun = started.replace(microsecond=0)  # a record's stamp holds whole seconds
    any_age = replace(config, reuse_max_age_hours=ANY_AGE_HOURS)

    def counts(line: Mapping[str, Any]) -> bool:  # a pass by its start; a failure by its end, or on doubt
        if line.get('passed') is True:
            return (moment := parse_time(line.get('time'))) is not None and moment >= begun
        return (ended := _ended(line)) is None or ended >= begun

    since = [line for line in records if counts(line)]
    if passed(any_age, since):
        return 'passed', None
    ran = [{**line, 'reason': None} if line.get('reason') == 'all skipped' else line for line in since]
    if not passed(any_age, ran):
        return 'to_run', None
    ends = [_ended(line) for line in records if failure(line)]
    later = [line for line in records if line.get('passed') is True and all(
        end is not None and (moment := parse_time(line.get('time'))) is not None and moment > end for end in ends)]
    return ('to_run', SKIPPED_AFTER_FAILURE) if ends and not passed(any_age, later) else ('skipped', SKIPPED)


def _command_alone(config: Config) -> Config:
    """The map without the targets beside its full command: units of their own here, and one that skipped all its tests
    would keep the command's pass from ever counting."""
    kept = tuple(target for target in config.targets if target.name not in config.beside)
    return replace(config, targets=kept, full=replace(config.full, covers=tuple(target.name for target in kept)))


def _full_failed(records: Records, sha: str) -> bool:
    return any(line.get('kind') == 'run' and line.get('target') == 'full' and line.get('passed') is False
               and line.get('head') == sha for line in records)


def _stray_map(testing: Any, root: Path) -> bool:
    """A map on the disk; the main tree's too when git does not track it there: an ignored one reaches no worktree."""
    main = testing.main_root(root)
    return os.path.lexists(root / MAP_PATH) or (os.path.lexists(main / MAP_PATH)
                                                and testing._git(main, 'ls-files', '--', MAP_PATH) == '')


def _uncommitted(testing: Any, root: Path, entries: Mapping[str, str]) -> list[str] | None:
    """Paths whose content id (git's blob ids, so line endings as git stores them; file modes and index-hidden edits
    too) on the disk is not the commit's. None: git cannot tell."""
    disk = testing.tree_entries(root)
    if disk is None:
        return None
    return sorted(path for path in disk.keys() | entries.keys() if disk.get(path) != entries.get(path))


def _read_by(testing: Any, config: Config | None, entries: Mapping[str, str], command_runs: bool,
             ) -> Callable[[str], bool]:
    """Whether an uncommitted path keeps a run from proving SHA: it is the map, or a run may read it."""
    if config is None:
        return lambda path: False
    patterns = config.full_on + tuple(p for target in config.targets for p in target.inputs + target.keys)
    counted = testing._counted(config)
    commands = [*(target.command for target in config.targets), config.full.command or ()]
    # pytest loads these from the folders above its tests too, whatever the target's paths say.
    loaded = {'conftest.py', *(name for name, _ in testing_select.INI_FILES)} if any(
        testing_budget._pytest_start(command) is not None for command in commands) else set()
    return lambda path: (path == MAP_PATH or path.rsplit('/', 1)[-1] in loaded or testing.matches(patterns, path)
                         or (path in entries or command_runs) and counted(path))


def _stamp(text: str) -> datetime:
    if (moment := parse_time(text)) is None:
        raise argparse.ArgumentTypeError(f'{text} is not a time like 2026-01-31T12:00:00Z')
    return moment


def add_parser(commands: Any) -> None:
    parser = commands.add_parser(
        'proof', help='has all that commit SHA needs since BASE passed? exit 0 yes or nothing to run, 1 something is '
        'left to run, 2 cannot tell. Uncommitted files a test reads are listed and leave the exit as it is')
    parser.add_argument('base', help='the commit to compare with; - for none')
    parser.add_argument('sha', help='the commit to judge: the one checked out here')
    parser.add_argument('--started', type=_stamp, metavar='TIME', help='what passed since then (UTC, as in the '
                        'record) counts whatever its age and earlier failures')
    parser.add_argument('--plan', action='store_true', help="runs no command of the project (the map's tool_versions "
                        'included): a target whose id needs one counts as still to run')
    parser.add_argument('--json', action='store_true', help='one JSON object on stdout')


def command(args: argparse.Namespace) -> int:
    import testing  # noqa: PLC0415
    root = testing.repo_root(Path.cwd())
    found = Proof(None, args.sha, cannot_tell='no git repository here') if root is None else proof(
        root, read_records(testing.record_dir(root, os.environ)), args.base, args.sha, args.started, now_utc(),
        args.plan)
    if args.json:
        print(json.dumps(asdict(found)))
    else:
        print('\n'.join(_lines(found)), file=sys.stderr if found.exit == 2 else sys.stdout)
    return found.exit


def _lines(found: Proof) -> list[str]:
    if found.cannot_tell is not None:
        return [f'proof: cannot tell: {found.cannot_tell}']
    left = sum(unit.state in LEFT for unit in found.selected)
    said = ('no test map: nothing is tested' if found.no_map
            else 'every commit had a passed job run' if found.by == 'jobs' else 'nothing to test' if not found.selected
            else f'{left} of {len(found.selected)} left to run' if left else 'nothing left to run')
    waiting = tuple(f'{each.name} ({", ".join(each.paths)})' for each in found.waiting)
    lists = (('waits for a full run', waiting), ('no target reads', found.uncovered),
             ('how tests run changed', found.how_tests_run_changed),
             ('uncommitted, read by tests', found.uncommitted_read), ('uncommitted, not read', found.uncommitted_other))
    return [f'proof: {said}' + (f' (every target: {found.every_target})' if found.every_target else ''),
            *(f'  {unit.name}  {unit.state}' + (f'  {unit.why}' if unit.why else '') for unit in found.selected),
            *(f'  {label}: {", ".join(paths)}' for label, paths in lists if paths)]
