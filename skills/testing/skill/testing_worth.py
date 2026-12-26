"""`testing.py worth`: which test files earn their minutes, and the next ones to judge. Minutes: the JUnit reports the
runner keeps (testing_records.RUN_FILE_DAYS). A catch: a job's run failed in the file and the job then changed
something other than tests; written down as a `caught` line, kept for good. A judged file (`--judged FILE... --verdict V
--why TEXT`, a `judged` line) comes back after JUDGED_DAYS, or once a run of it costs JUDGED_GROWTH times what it did.
Ranks and records only: what a verdict changes in the tests goes through a job of its own."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import testing_sandbox
import testing_sizes

VERDICTS = ('keep', 'shorten', 'merge', 'delete')
JUDGED_DAYS = 90
JUDGED_GROWTH = 2.0
GROWTH_FLOOR_SECONDS = 5.0  # and at least this much more a run: a ratio on moments is noise
SLICE = 10                  # files offered at a time
REPORT_NAME = re.compile(r'(.+)-\d+-(\d+)\.xml\Z')  # testing_launch: <unit>-<pid>-<epoch ms>
# A fix in these alone is no caught bug: tests, what they read, words, the test map.
NOT_CODE = (*testing_sizes.TEST_GLOBS, '**/*_test.*', '**/*Test.*', '**/*Tests.*', '**/*_spec.*', '**/conftest.py',
            '**/*.snap', 'docs/**', '**/*.md', '.claude/tests.json')


@dataclass
class Cost:
    seconds: float = 0.0
    reports: set[str] = field(default_factory=set)
    tests: set[str] = field(default_factory=set)

    @property
    def each(self) -> float:
        """Seconds a run."""
        return self.seconds / len(self.reports) if self.reports else 0.0


class Files:
    """What a report or a failed test id names -> the test file's path from the root; the name itself when no file
    fits (cargo, go, jest name no file)."""

    def __init__(self, root: Path) -> None:
        self.root, self.known = root, {}
        self.tracked = [path for path in _git(root, 'ls-files', '-z').split('\0') if path]

    def path(self, name: str) -> str:
        name = name.replace('\\', '/')
        if name not in self.known:
            self.known[name] = self._find(name)
        return self.known[name]

    def _find(self, name: str) -> str:
        parts = name.split('.')
        dotted = ['/'.join(parts[:end]) + '.py' for end in range(len(parts), 0, -1)] if '/' not in name else []
        for path in (name, *dotted):
            if (self.root / path).is_file():
                return path
        for path in (name, *dotted):  # the tests ran in a folder below the root
            below = [each for each in self.tracked if each.endswith('/' + path)] if '.' in path else []
            if len(below) == 1:
                return below[0]
        return name


def _git(root: Path, *args: str) -> str:
    from testing_once import _git as git  # noqa: PLC0415  testing_once imports this module
    return git(root, *args)


def _group(case: ElementTree.Element) -> str:
    return case.get('file') or case.get('classname') or '?'


def _cases(path: Path) -> list[ElementTree.Element]:
    try:
        return list(ElementTree.parse(path).getroot().iter('testcase'))
    except (OSError, ElementTree.ParseError):
        return []


def failing_groups(log: Path | None) -> list[str]:
    """What the JUnit report beside a unit's log says failed: for a tool whose output names no test ids."""
    if log is None:
        return []
    cases = _cases(Path(log).parent.parent / 'junit' / f'{Path(log).stem}.xml')
    return sorted({_group(case) for case in cases if case.find('failure') is not None or case.find('error') is not None})


def costs(root: Path, folder: Path, files: Files) -> dict[str, Cost]:
    """Test file -> what the kept reports say it cost, a behind runner's too. A name that is no file counts only while
    its unit's newest report has it: else it is a deleted file's."""
    from testing_records import BEHIND_RUNS  # noqa: PLC0415
    found: dict[str, Cost] = defaultdict(Cost)
    newest: dict[str, tuple[int, str]] = {}
    units: dict[str, set[str]] = defaultdict(set)
    paths = [*Path(folder).glob('junit/*.xml'), *Path(folder).glob(f'{BEHIND_RUNS}/*/junit/*.xml')]
    for path in paths:
        named = REPORT_NAME.match(path.name)
        if not named:
            continue
        unit, report = named[1], str(path)
        newest[unit] = max(newest.get(unit, (0, '')), (int(named[2]), report))
        for case in _cases(path):
            try:
                seconds = float(case.get('time') or 0)
            except ValueError:
                continue
            if math.isfinite(seconds) and seconds >= 0:
                name = files.path(_group(case))
                cost = found[name]
                cost.seconds += seconds
                cost.reports.add(report)
                cost.tests.add((case.get('name') or '?').split('[')[0])  # a table of cases is one test
                units[name].add(unit)
    return {name: cost for name, cost in found.items()
            if (root / name).is_file() or any(newest[unit][1] in cost.reports for unit in units[name])}


def catches(root: Path, records: Sequence[Mapping[str, Any]], files: Files, is_code: Callable[[str], bool]
            ) -> tuple[dict[str, set[str]], list[dict[str, str]], int]:
    """(test file -> the jobs it caught something in, the catches no `caught` line holds yet, the failed runs that name
    no test file)."""
    from testing_once import JOB_KIND  # noqa: PLC0415
    found: dict[str, set[str]] = defaultdict(set)
    by_job: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for record in records:
        if not isinstance(record.get('job'), str):
            continue
        if record.get('kind') == 'caught' and isinstance(record.get('file'), str):
            found[record['file']].add(record['job'])
        elif record.get('kind') == JOB_KIND and isinstance(record.get('head'), str):
            by_job[record['job']].append(record)
    new, unnamed = [], 0
    for job, runs in by_job.items():
        for index, run in enumerate(runs):
            if not isinstance(run.get('failed'), dict) or not run['failed']:
                continue
            names = {files.path(name) for name in _failed_names(run)}
            unnamed += not names
            later = next((r['head'] for r in runs[index + 1:] if r['head'] != run['head']), None)
            fresh = [name for name in sorted(names) if job not in found[name]]
            if later and fresh and any(map(is_code, _own_changes(root, run['head'], later))):
                for name in fresh:
                    found[name].add(job)
                    new.append({'file': name, 'job': job})
    return {name: jobs for name, jobs in found.items() if jobs}, new, unnamed


def _failed_names(run: Mapping[str, Any]) -> Iterable[str]:
    groups = run.get('failed_groups')
    for unit, tests in run['failed'].items():
        yield from (str(test).split('::')[0] for test in (tests if isinstance(tests, list) else ()))
        named = groups.get(unit) if isinstance(groups, dict) else None
        yield from (str(name) for name in (named if isinstance(named, list) else ()))


def _own_changes(root: Path, before: str, after: str) -> list[str]:
    """Paths of the commits between two runs, not what a merge brought in from others."""
    text = _git(root, 'log', '--first-parent', '--no-merges', '--format=', '--name-only', '-z', f'{before}..{after}')
    return [path.strip('\n') for path in text.split('\0') if path.strip('\n')]


def _judged(records: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {record['file']: record for record in records
            if record.get('kind') == 'judged' and isinstance(record.get('file'), str)}


def _settled(record: Mapping[str, Any], each: float, now: datetime) -> bool:
    from testing_records import parse_time  # noqa: PLC0415
    moment, before = parse_time(record.get('time')), record.get('seconds_each')
    grown = isinstance(before, (int, float)) and each >= max(JUDGED_GROWTH * before, before + GROWTH_FLOOR_SECONDS)
    return moment is not None and now - moment < timedelta(days=JUDGED_DAYS) and not grown


def report(root: Path, folder: Path, records: Sequence[Mapping[str, Any]], now: datetime, top: int = SLICE
           ) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """(what `worth` prints, the catches to write down)."""
    files, testing = Files(root), _testing()
    cost = costs(root, folder, files)
    caught, new, unnamed = catches(root, records, files, lambda path: not testing.matches(NOT_CODE, path))
    judged = _judged(records)
    rows = [{'file': name, 'minutes': round(each.seconds / 60, 1), 'tests': len(each.tests),
             'caught': len(caught.get(name, ()))} for name, each in cost.items()]
    rows.sort(key=lambda row: (-row['minutes'] / (1 + row['caught']), row['file']))
    waiting = [row for row in rows
               if row['file'] not in judged or not _settled(judged[row['file']], cost[row['file']].each, now)]
    waiting.sort(key=lambda row: row['file'] in judged)  # each file once before any a second time
    return {'files': len(rows), 'minutes': round(sum(row['minutes'] for row in rows), 1),
            'never_caught': sum(not row['caught'] for row in rows),
            'never_caught_minutes': round(sum(row['minutes'] for row in rows if not row['caught']), 1),
            'unnamed_failures': unnamed, 'waiting': len(waiting), 'next': waiting[:top]}, new


def _testing() -> Any:
    import testing  # noqa: PLC0415  testing.py imports this module: imported when called, never at load
    return testing


def add_parser(commands: Any) -> None:
    parser = commands.add_parser('worth', help='test files by the minutes they cost and what they caught, and the next '
                                               'ones to judge')
    parser.add_argument('--top', type=int, default=SLICE, metavar='N', help='files offered (default: %(default)s)')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--judged', nargs='+', metavar='FILE',
                        help='record a verdict on these test files (with --verdict and --why)')
    parser.add_argument('--verdict', choices=VERDICTS)
    parser.add_argument('--why', metavar='TEXT', help='the fault only it catches, or what goes and what stays')


def _record_verdict(args: argparse.Namespace, root: Path, folder: Path, now: datetime) -> int:
    from testing_records import _append_lines, _who, stamp  # noqa: PLC0415
    if not args.verdict or not (args.why or '').strip():
        print('worth: --judged needs --verdict and --why', file=sys.stderr)
        return 2
    cost, names = costs(root, folder, Files(root)), []
    for asked in args.judged:
        name = asked.replace('\\', '/')
        if name not in cost:  # another spelling of a file: ./x, a full path, the wrong case on Windows
            path = (root / asked).resolve()
            name = path.relative_to(root.resolve()).as_posix() if path.is_file() and path.is_relative_to(
                root.resolve()) else name
        if name not in cost and not (root / name).is_file():
            print(f'worth: {asked} is no file here and no report names it', file=sys.stderr)
            return 2
        names.append(name)
    kept = _append_lines(folder, [{'kind': 'judged', 'time': stamp(now), 'file': name, 'verdict': args.verdict,
                                   'why': args.why.strip(), 'seconds_each': round(cost[name].each, 1) if name in cost else None,
                                   'who': _who()} for name in names])
    print(f'worth: {", ".join(names)}: {args.verdict} recorded' if kept else f'worth: not recorded ({folder})')
    return 0 if kept else 1


def command(args: argparse.Namespace) -> int:
    from testing_records import RUN_FILE_DAYS, _append_lines, read_records, stamp  # noqa: PLC0415
    testing = _testing()
    root = testing.repo_root(Path.cwd()) or Path.cwd()
    folder, now = testing.record_dir(root, os.environ), testing.now_utc()
    if args.judged:
        return _record_verdict(args, root, folder, now)
    found, new = report(root, folder, read_records(folder), now, max(args.top, 1))
    if new and not testing_sandbox.inside(os.environ):  # while git has both commits and the run lines are not trimmed
        _append_lines(folder, [{'kind': 'caught', 'time': stamp(now), **line} for line in new])
    if args.json:
        print(json.dumps(found, indent=2))
        return 0
    if not found['files']:
        print(f'worth: no JUnit report of the last {RUN_FILE_DAYS} days (`junit: true` in the map writes them)')
        return 0
    print(f'worth: {found["files"]} test files, {found["minutes"]:g} test minutes in {RUN_FILE_DAYS} days; '
          f'{found["never_caught"]} caught nothing on record ({found["never_caught_minutes"]:g} min)')
    if found['unnamed_failures']:
        print(f'{found["unnamed_failures"]} failed job run(s) name no test file: what they caught is not counted')
    print(f'next to judge ({len(found["next"])} of {found["waiting"]}; never judged first, then most minutes for each job '
          'it caught something in):')
    for row in found['next']:
        print(f'  {row["minutes"]:7.1f} min  {row["tests"]:4} tests  caught in {row["caught"]} jobs  {row["file"]}')
    return 0
