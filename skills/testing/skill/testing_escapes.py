"""`testing.py escapes`: per calendar month, fixes to landed work by the earliest stage that should have caught them
(`Escape: <stage>` trailer, the commit message's last paragraph), over HEAD's history, merges left out. Read-only;
exit 0 always (a value outside the set -> `other`, an Escape line git does not parse as a trailer -> `unparsed`, both
with short shas); exit 3 outside a git repo or when a git call fails (never a zero table).
Edge: `--since` reads local time, the month comes from `%cs` (committer's zone): the oldest month can lose about a
day of commits."""
from __future__ import annotations

import argparse
import datetime
import subprocess
from pathlib import Path
from typing import Any

STAGES = ('spec-review', 'build', 'feature-review', 'task-review', 'final-review', 'full-tier', 'install', 'use')
COLUMNS = (*STAGES, 'other', 'escapes', 'commits')
DEFAULT_MONTHS = 3
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
FIELD, RECORD = '\x1f', '\x1e'


def add_parser(commands: Any) -> None:
    escapes = commands.add_parser('escapes', help='per month, fixes to landed work by the stage that should have caught '
                                  'them (`Escape:` trailers); read-only, exit 0')
    escapes.add_argument('--months', type=_months, default=DEFAULT_MONTHS, metavar='N',
                         help=f'calendar months ending with this one (default {DEFAULT_MONTHS})')
    escapes.add_argument('--today', type=datetime.date.fromisoformat, default=None, help=argparse.SUPPRESS)


def _months(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError('--months takes 1 or more')
    return value


def _git(cwd: Path, *args: str) -> str | None:
    try:
        proc = subprocess.run(['git', *args], cwd=cwd, capture_output=True, creationflags=NO_WINDOW)
    except OSError:
        return None
    return proc.stdout.decode('utf-8', 'replace') if proc.returncode == 0 else None


def window(today: datetime.date, months: int) -> list[str]:
    """`YYYY-MM` keys, oldest first, the last one today's month."""
    index = today.year * 12 + today.month - 1
    return [f'{number // 12:04d}-{number % 12 + 1:02d}' for number in range(index - months + 1, index + 1)]


class CannotRun(Exception):
    """No git repo, or a git call failed: no counts to show."""


def count(cwd: Path, today: datetime.date, months: int) -> tuple[dict[str, dict[str, int]], list, list]:
    """({month: {column: n}}, [(month, sha, value)] other, [(month, sha)] unparsed); CannotRun when git fails."""
    if _git(cwd, 'rev-parse', '--git-dir') is None:
        raise CannotRun('not a git repository (or git missing)')
    keys = window(today, months)
    rows = {key: dict.fromkeys(COLUMNS, 0) for key in keys}
    others: list[tuple[str, str, str]] = []
    unparsed: list[tuple[str, str]] = []
    if _git(cwd, 'rev-parse', '--verify', '-q', 'HEAD') is None:
        return rows, others, unparsed  # no commit yet
    since = f'--since={keys[0]}-01 00:00:00'
    log = _git(cwd, 'log', '--no-merges', since,
               '--format=%h%x1f%cs%x1f%(trailers:key=Escape,valueonly,separator=%x2C)%x1e')
    if log is None:
        raise CannotRun('git log failed')
    parsed: set[str] = set()
    for record in log.split(RECORD):
        parts = record.strip('\r\n').split(FIELD)  # never strip(): \x1e and \x1f count as whitespace
        if len(parts) != 3 or parts[1][:7] not in rows:
            continue  # --since runs on local time: the committer's own date decides the month
        sha, month = parts[0], parts[1][:7]
        row = rows[month]
        row['commits'] += 1
        values = {value.strip().lower() for value in parts[2].split(',')} - {''}
        if values:
            parsed.add(sha)
        for value in sorted(values):
            if value in STAGES:
                row[value] += 1
            else:
                row['other'] += 1
                others.append((month, sha, value))
            row['escapes'] += 1
    grep = _git(cwd, 'log', '--no-merges', '-i', '-E', '--grep=^escape:', since, '--format=%h%x1f%cs')
    if grep is None:
        raise CannotRun('git log --grep failed')
    for line in grep.split('\n'):
        sha, _, day = line.partition(FIELD)
        if day[:7] in rows and sha not in parsed:
            unparsed.append((day[:7], sha))
    return rows, others, unparsed


def command(args: argparse.Namespace, today: datetime.date | None = None) -> int:
    today = args.today or today or datetime.date.today()
    try:
        rows, others, unparsed = count(Path.cwd(), today, args.months)
    except CannotRun as reason:
        print(f'CANNOT RUN escapes: {reason}')
        return 3
    keys = list(rows)
    print(f'escapes: {keys[0]}..{keys[-1]} ({keys[-1]}* partial), HEAD\'s history, merges left out; '
          f'stage = earliest that should have caught the fix')
    widths = [max(len(column), 3) for column in COLUMNS]
    print('month    ' + '  '.join(column.rjust(width) for column, width in zip(COLUMNS, widths)))
    for key in keys:
        label = key + ('*' if key == keys[-1] else '')
        print(f'{label:<9}' + '  '.join(str(rows[key][column]).rjust(width) for column, width in zip(COLUMNS, widths)))
    if others:
        print('other: ' + ', '.join(f'{sha} ({month}: {value})' for month, sha, value in others))
    if unparsed:
        print('unparsed: ' + ', '.join(f'{sha} ({month})' for month, sha in unparsed) +
              ' -- an Escape line outside the message\'s last paragraph')
    return 0
