"""`sinter.py packs --moved FOLDER --only NAME`: after a move's edits, before its commit: is it the version that was settled,
and is every ban or limit of ours still there, or taken away by security by its line?"""
from __future__ import annotations

import os
from pathlib import Path

from sinterlib import outside_settle, process
from sinterlib.config import Refusal
from sinterlib.outside_batch import NOT_HERE
from sinterlib.outside_folder import Folder, printed
from sinterlib.outside_names import shown
from sinterlib.outside_ours import bans, is_ours, names_source
from sinterlib.outside_sources import Row, load, pin, pin_in, read_rows
from sinterlib.packs import REPORTS, SOURCES, report_days

GIT_SECONDS = 60


def _git(root: Path, *args: str) -> str:
    ran = process.run_git(root, *args, timeout=GIT_SECONDS, env={**os.environ, **process.NO_PROMPT_ENV})
    if ran is None or ran.code != 0:
        raise Refusal(f'git {args[0]} did not answer in the Sinter folder')
    return ran.out


def _pin_before(row: Row, root: Path) -> str:
    if row.pin_file:
        return pin_in(row, _git(root, 'show', f'HEAD:{row.pin_file}'))
    return next((before.pin for before in read_rows(_git(root, 'show', f'HEAD:{SOURCES}')) if before.name == row.name), '')


def _removed(root: Path, path: str) -> list[int]:
    """Numbers, in HEAD's file, of the lines the working tree no longer has as they were."""
    found, number = [], 0
    for line in _git(root, 'diff', '--no-color', '--no-ext-diff', '--no-textconv', '--no-renames', '--text', '-U0', 'HEAD', '--',
                     f':(top,literal){path}').split('\n'):
        if line.startswith('@@ '):
            number = int(line.split()[1][1:].partition(',')[0])
        elif number and line.startswith('-'):
            found.append(number)
            number += 1
    return found


def dropped(root: Path, row: Row) -> dict[tuple[str, int], str]:
    """Each ban or limit of ours about this source that the working tree took away or changed since HEAD."""
    pages, found = {row.pin_file, f'third-party/{row.name}/SOURCE.md'}, {}
    for path in filter(None, _git(root, 'diff', '--name-only', '--no-renames', '--diff-filter=MDT', '-z', 'HEAD').split('\0')):
        if path not in pages and not is_ours(path):
            continue
        text = _git(root, 'show', f'HEAD:{path}')
        if path in pages or names_source(text, row.name):
            lines, held = text.split('\n'), bans(path, text)
            found |= {(path, number): lines[number - 1].strip() for number in _removed(root, path) if number in held}
    return found


def _refuse_first(root: Path, day: str) -> None:
    """The first batch only reports, and its report is committed before a later one moves anything."""
    reported = report_days(_git(root, 'ls-tree', '--name-only', '-z', 'HEAD', f'{REPORTS}/').split('\0'))
    if not reported or min(reported).isoformat() >= day:
        raise Refusal('the first batch only reports: a later one may move, once its report is committed')


def _refuse_others(only: str, rows: dict[str, Row], root: Path) -> None:
    """One page can hold two pins: another that moved along needs a verdict of its own."""
    for row in rows.values():
        now = shown(pin(row, root))
        if row.name != only and now != shown(_pin_before(row, root)) and (
                row.held_for or row.verdict not in ('pass', 'limits') or row.verdict_version != now):
            raise Refusal(f'{only}: the pin of {row.name} moved too, to {printed(now)}, which has no verdict')


def run(sinter_dir: Path, folder: str, only: str | None) -> int:
    """The command: 0 = this move may be committed. 2 where there is no list of sources."""
    if not (sinter_dir / SOURCES).is_file():
        print(NOT_HERE)
        return 2
    if not outside_settle.MOVES:
        raise Refusal(outside_settle.MOVES_OFF)
    if not only:
        raise Refusal('--moved FOLDER goes with --only NAME.')
    batch, rows = Folder(Path(folder)), {row.name: row for row in load(sinter_dir / SOURCES)[1]}
    _refuse_first(sinter_dir, batch.day)
    if only not in batch.entries or only not in rows:
        raise Refusal(f'--only {only}: nothing of that name in this batch')
    row, source, ruling = rows[only], batch.source(only), batch.ruling(only)
    verdict, new = outside_settle.settle(source, batch.replies(only), ruling).verdict, source.result.new
    now, before = shown(pin(row, sinter_dir)), shown(_pin_before(row, sinter_dir))
    if row.held_for:
        raise Refusal(f'{only}: held: {row.held_for}')
    if verdict not in ('pass', 'limits') or (row.verdict, row.verdict_version) != (verdict, new):
        raise Refusal(f'{only}: no verdict pass or limits recorded for {printed(new)} as this batch settles it')
    if now != new:
        raise Refusal(f'{only}: its pin says {printed(now)}, the verdict is for {printed(new)}')
    if before != source.result.old or before == now:
        raise Refusal(f'{only}: HEAD does not stand on {printed(source.result.old)}: this check comes before the commit')
    _refuse_others(only, rows, sinter_dir)
    named = {(entry['path'], entry['line']) for entry in (ruling or {}).get('our_lines', ())}
    left = {place: text for place, text in dropped(sinter_dir, row).items() if place not in named}
    for (path, number), text in left.items():
        print(f'  our line {printed(path)}:{number} is gone or changed: {printed(text)}')
    print(f'{only}: {f"{len(left)} lines of ours that forbid or limit: put back, or in our_lines of the ruling by security" if left else f"at {printed(new)}, may be committed"}')
    return 1 if left else 0
