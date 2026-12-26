"""`testing.py where`: what a project's own record says its tests cost a day, the largest cause, and what ending it
could save. Reads only, runs nothing; lines a Codex chat wrote count too, as time and never as proof. `--answer` keeps
what the project's owner said to the offer, so that it is made once and comes back only when due."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import testing_fold
import testing_worth

DAYS = 14
ENOUGH_MINUTES = 30.0   # a day with tests below this has nothing to gain
CAUSE_MINUTES = 5.0     # nor has a cause that could save less a day
SLOW_FILES = 10
SLOW_SAVING = 0.5       # of a slow file's time, at most: what fewer program starts and a shared set-up can take off
LONGEST_SECONDS = 30 * 86400  # past it a line is damaged or made up (testing_fold keeps none)
FILES_NAMED = 0.5       # of the reports' time: below it the reports name no files to speak of
LATER_DAYS = 30
NO_GROWTH = 2.0
ANSWER_KIND = 'speed-answer'  # testing_records.KEPT_KINDS: outlives the trim
ANSWERS = ('yes', 'later', 'no')
NOT_HELD = ('not in this record: tests run again by name (--failed, --one), and runs behind landings (testing.py '
            'behind keeps its own)')
UNSAFE = re.compile(r'[^\w ,.:;()/+=-]')  # in a line to paste into a terminal: what no shell reads as its own


@dataclass
class Run:
    start: datetime
    target: str
    seconds: float
    passed: bool
    files: tuple[str, ...] | None  # a narrowed run's; None: the whole target
    job: str | None
    line: Mapping[str, Any]

    @property
    def end(self) -> datetime:
        return self.start + timedelta(seconds=self.seconds)


@dataclass
class Found:
    days: int                  # with a test run
    minutes: float             # a day with tests
    targets: list[tuple[str, float]] = field(default_factory=list)  # share, largest first
    again: float = 0.0         # share: green before in the same job
    no_job: float = 0.0        # share no job is known for
    full: float = 0.0
    full_runs: int = 0
    reports: bool = False      # any per-test report, one that names no file too
    reported: float = 0.0      # share of the time in targets with per-test reports
    unreported: list[str] = field(default_factory=list)
    files: list[tuple[str, float]] = field(default_factory=list)  # share of the reports' time
    starts: dict[str, float] = field(default_factory=dict)        # target -> programs started, a run
    chat: float = 0.0          # share from lines a Codex chat wrote


def runs_of(records: Sequence[Mapping[str, Any]], since: datetime, now: datetime) -> list[Run]:
    """The runs of the time asked for, oldest first, each once: a chat's line stands in its tree and, folded, in the
    record."""
    from testing_records import CLOCK_SKEW, _by_time, _number  # noqa: PLC0415
    timed = _by_time(records)
    jobs: dict[str, list[tuple[datetime, Mapping[str, Any]]]] = defaultdict(list)
    for moment, line in timed:
        if _kind(line) == 'job-run' and _text(line.get('head')) and _text(line.get('job')):
            jobs[line['head']].append((moment, line))
    found: dict[tuple[Any, ...], Run] = {}
    for moment, line in timed:
        seconds, target, files = _number(line.get('seconds')), line.get('target'), line.get('files')
        if _kind(line) != 'run' or not _text(target) or seconds is None or not 0 <= seconds <= LONGEST_SECONDS \
                or line.get('whole_reuse') \
                or not since <= moment <= now + CLOCK_SKEW:
            continue
        named = tuple(files) if isinstance(files, list) and all(map(_text, files)) else None
        head = line.get('head') if _text(line.get('head')) else None
        job = line.get('job') if _text(line.get('job')) else next((  # an older line: by its job's line, written after
            done['job'] for at, done in jobs.get(head, ())
            if at >= moment and done.get('who') == line.get('who')), None)
        key = (moment, target, head) if testing_fold.is_marked(line) else (len(found),)
        found[key] = Run(moment, target, seconds, line.get('passed') is True, named, job, line)
    return list(found.values())


def _kind(line: Mapping[str, Any]) -> str | None:
    return testing_fold.plain_kind(line['kind']) if _text(line.get('kind')) else None


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def _again(runs: Sequence[Run]) -> float:
    """Seconds of what had passed before in the same job: a whole target, or a narrowed run's files (each an equal
    part of its time)."""
    whole: set[tuple[str, str]] = set()
    files: dict[tuple[str, str], set[str]] = defaultdict(set)
    seconds = 0.0
    for run in runs:
        if run.job is None:
            continue
        key = (run.job, run.target)
        if key in whole:
            seconds += run.seconds
        elif run.files:
            seconds += run.seconds * len(files[key].intersection(run.files)) / len(run.files)
        if run.passed and run.files is None:
            whole.add(key)
        elif run.passed:
            files[key].update(run.files or ())
    return seconds


def measure(root: Path, folder: Path, records: Sequence[Mapping[str, Any]], config: Any, now: datetime,
            days: float = DAYS) -> Found:
    runs = runs_of(records, now - timedelta(days=days), now)
    tiers = [run for run in runs if run.target == 'full']
    for run in runs:  # its job's run is still to come, or was before
        if run.target == 'full' or not _text(run.line.get('job')) and any(_part_of(run, tier) for tier in tiers):
            run.job = None
    if config is not None and config.full.command:  # its line holds the targets it ran beside itself
        counted = [run for run in runs if run.target not in config.beside
                   or not any(_part_of(run, tier) for tier in tiers)]
    else:  # its line only sums theirs
        counted = [run for run in runs if run.target != 'full']
    total = sum(run.seconds for run in counted)
    active = len({run.start.astimezone().date() for run in runs})
    if not total:
        return Found(active, 0.0)
    each: Counter[str] = Counter()
    for run in counted:
        each[run.target] += run.seconds

    def share(part: float) -> float:
        return part / total

    found = Found(active, total / 60 / active, [(name, share(seconds)) for name, seconds in each.most_common()],
                  again=share(_again(counted)), no_job=share(sum(run.seconds for run in counted if run.job is None)),
                  full=share(sum(run.seconds for run in counted if any(_part_of(run, tier) for tier in tiers))),
                  full_runs=len(tiers),
                  chat=share(sum(run.seconds for run in counted if testing_fold.is_marked(run.line))),
                  starts=_starts(counted))
    _add_files(found, root, folder, each, total)
    return found


def _part_of(run: Run, tier: Run) -> bool:
    """A target's line of a full run: the full line's `time` is its first target's."""
    return run is tier or (run.line.get('head'), run.line.get('who')) == (tier.line.get('head'), tier.line.get('who')) \
        and tier.start <= run.start <= tier.end + timedelta(seconds=1)


def _starts(runs: Sequence[Run]) -> dict[str, float]:
    from testing_records import _number  # noqa: PLC0415
    counts: dict[str, list[float]] = defaultdict(list)
    for run in runs:
        if (count := _number(run.line.get('processes'))) is not None:
            counts[run.target].append(count)
    return {name: sum(each) / len(each) for name, each in counts.items()}


def _add_files(found: Found, root: Path, folder: Path, targets: Mapping[str, float], total: float) -> None:
    costs = testing_worth.costs(root, folder, testing_worth.Files(root))
    reported = {named[1] for cost in costs.values() for report in cost.reports
                if (named := testing_worth.REPORT_NAME.match(Path(report).name))}
    seconds = sum(cost.seconds for cost in costs.values())
    files = {name: cost.seconds for name, cost in costs.items() if (root / name).is_file()}
    found.reports = bool(costs)
    if not seconds or sum(files.values()) < FILES_NAMED * seconds:
        reported = set()
    found.reported = sum(spent for name, spent in targets.items() if name in reported) / total
    found.unreported = [name for name in targets if name not in reported]
    if reported:
        found.files = [(name, files[name] / seconds) for name in sorted(files, key=lambda name: (-files[name], name))]


def causes(found: Found) -> list[tuple[float, str, str]]:
    """(minutes a day it could save at most, what it is, what ends it), largest first."""
    slow = found.minutes * found.reported * sum(share for _, share in found.files[:SLOW_FILES])
    again, full = found.minutes * found.again, found.minutes * found.full
    spared = full * (1 - 1 / found.full_runs) if found.full_runs else 0.0  # one of them is the release's
    count = min(SLOW_FILES, len(found.files))
    slowest = 'one test file takes' if count == 1 else f'the {count} slowest test files take'
    rows = [(slow * SLOW_SAVING, f'{slowest} {slow:.0f} of those minutes',
             'starting fewer programs there and sharing the set-up'),
            (again, f'{again:.0f} of those minutes test again what had already passed for the same piece of work',
             'testing a piece of work once, when it is finished,'),
            (spared, f'{full:.0f} of those minutes are runs of every test',
             'running every test only before a release')]
    return sorted((row for row in rows if row[0] >= CAUSE_MINUTES), key=lambda row: -row[0])


def verdict(found: Found) -> tuple[bool, str]:
    """(is there an offer to make, the line for a person: no word of the map or the record in it)."""
    a_day = f'Tests take about {found.minutes:.0f} minutes a day here, counting only days with tests'
    if not found.days:
        return False, 'No test run is on record here yet: nothing to say.'
    if found.minutes < ENOUGH_MINUTES:
        return False, f'{a_day}: nothing to gain.'
    rows = causes(found)
    if not rows and not found.reports:
        return True, (f'{a_day}. Which test files take them is not known yet: the first step is to have the tests '
                      'report their times, one by one.')
    if not rows:
        return False, f'{a_day}, spread over many small things: nothing to gain.'
    saved, what, how = rows[0]
    how = how[0].upper() + how[1:]
    return True, f'{a_day}. The most to gain: {what}. {how} could save up to about {saved:.0f} minutes a day.'


def offer(records: Sequence[Mapping[str, Any]], minutes: float, now: datetime) -> tuple[bool, str]:
    """(may it be offered now, why not). No answer yet = later without a date: nothing waits for one."""
    from testing_records import CLOCK_SKEW, _number, parse_time  # noqa: PLC0415
    last = next((line for line in reversed(records) if line.get('kind') == ANSWER_KIND and line.get('answer') in ANSWERS
                 and (at := parse_time(line.get('time'))) is not None and at <= now + CLOCK_SKEW), None)
    if last is None:
        return True, ''
    asked, before = parse_time(last['time']), _number(last.get('minutes'))
    said = f'answered "{last["answer"]}" on {asked:%Y-%m-%d}'
    if last['answer'] == 'yes':
        return False, f'{said}: under way (speed.md)'
    if last['answer'] == 'later':
        due = asked + timedelta(days=LATER_DAYS)
        return now >= due, f'{said}: not before {due:%Y-%m-%d}'
    limit = NO_GROWTH * (before or 0.0)
    return minutes >= limit > 0, f'{said}: not before the tests take {limit:.0f} minutes a day'


def lines_of(found: Found, days: float) -> list[str]:
    from testing_records import RUN_FILE_DAYS  # noqa: PLC0415
    lines = [f'where: the last {days:g} days on this machine, {found.days} of them with tests, '
             f'{found.minutes:.0f} test minutes each',
             'targets: ' + (', '.join(f'{name} {share:.0%}' for name, share in found.targets[:5]) or 'none'),
             f'passed before in the same job: {found.again:.0%} (no job known for {found.no_job:.0%} of the time)',
             f'full runs: {found.full_runs}, {found.full:.0%}']
    if found.files:
        lines.append(f'slowest test files (reports of the last {RUN_FILE_DAYS} days, for {found.reported:.0%} of the '
                     'time):')
        lines += [f'  {share:5.1%}  {name}' for name, share in found.files[:SLOW_FILES]]
    if found.unreported:
        lines.append(f'no per-test report that names files: {", ".join(found.unreported[:5])} (`junit: true` where the '
                     'tool can write one)')
    started = sorted(found.starts.items(), key=lambda row: -row[1])[:5]
    lines.append('programs started a run: ' + (', '.join(f'{name} {count:.0f}' for name, count in started)
                                               or 'not counted (Windows only)'))
    if found.chat:
        lines.append(f'{found.chat:.0%} of the time is from runs in a Codex chat: measured, no proof')
    return [*lines, NOT_HELD]


def ready_line(args: argparse.Namespace, folder: Path) -> str:
    """The `--answer` to paste into the user's own terminal, any shell. The words are a chat's: nothing a shell reads
    stays."""
    why = ' '.join(UNSAFE.sub(' ', args.why or '').split()) or 'no reason given'
    script = Path(__file__).with_name('testing.py').as_posix()
    line, python = f'where --answer {args.answer} --why "{why}"', 'python' if os.name == 'nt' else 'python3'
    if any(UNSAFE.search(path.as_posix()) for path in (folder, Path(script))):
        return f'(in the project folder)\n{python} testing.py {line}'
    return f'cd "{folder.as_posix()}"\n{python} "{script}" {line}'


def add_parser(commands: Any) -> None:
    parser = commands.add_parser('where', help='where the test time goes, the largest cause, what ending it could save')
    parser.add_argument('--days', type=float, default=DAYS, metavar='N', help='days looked back (default: %(default)s)')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--answer', choices=ANSWERS, help="keep what the project's owner said to the offer (--why)")
    parser.add_argument('--why', metavar='TEXT')


def _record_answer(args: argparse.Namespace, folder: Path, found: Found, now: datetime) -> int:
    from testing_records import _append_lines, _who, stamp  # noqa: PLC0415
    if not (args.why or '').strip():
        print('where: --answer needs --why', file=sys.stderr)
        return 2
    kept = _append_lines(folder, [{'kind': ANSWER_KIND, 'time': stamp(now), 'answer': args.answer,
                                   'why': args.why.strip(), 'minutes': round(found.minutes, 1), 'who': _who()}])
    print(f'where: {args.answer} recorded' if kept else f'where: not recorded ({folder})')
    return 0 if kept else 1


def command(args: argparse.Namespace) -> int:
    import testing  # noqa: PLC0415  testing.py imports this module: imported when called, never at load
    from testing_records import RUNS_FILE, joined, read_records  # noqa: PLC0415
    root = testing.repo_root(Path.cwd()) or Path.cwd()
    folder, now = testing.record_dir(root, os.environ), testing.now_utc()
    try:
        if (folder / RUNS_FILE).exists():
            (folder / RUNS_FILE).open('rb').close()
    except OSError as err:
        print(f'where: the record cannot be read ({err.strerror})', file=sys.stderr)
        return 2
    try:
        config = testing.load_config(root)
    except (testing.ConfigError, ValueError):  # ValueError: not UTF-8
        config = None
    if not 0 < args.days <= testing_fold.TRIM_DAYS:
        print(f'where: --days is 1 to {testing_fold.TRIM_DAYS}, what the record keeps', file=sys.stderr)
        return 2
    found = measure(root, folder, joined(folder, root), config, now, args.days)
    if args.answer:
        return _record_answer(args, folder, found, now)
    gain, line = verdict(found)
    due, why = offer(read_records(folder), found.minutes, now)
    if args.json:
        print(json.dumps({**vars(found), 'verdict': line, 'offer': gain and due, 'answered': why or None}, indent=2))
        return 0
    print('\n'.join(lines_of(found, args.days) if found.days else [NOT_HELD]))
    if gain:
        print(f'offer: {why}' if not due else 'offer: once, then `where --answer yes|later|no --why "<their words>"`')
    print(line)
    return 0
