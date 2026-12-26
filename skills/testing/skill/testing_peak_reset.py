"""`testing.py forget-peaks TARGET --above GB --why TEXT`: a cause of high memory was fixed, so the target's recorded
peaks above GB from before now stop counting for what its runs set aside. One line in the record, nothing removed; the
target's last such line decides, so a high `--above` takes one back. Later runs count whatever they take."""
from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import testing_budget
import testing_slots

KIND = 'peak-reset'


def counting(records: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The records, each run line a reset took out without its peak: its pass and its time stay."""
    last = {record.get('target'): (at, record['above_bytes']) for at, record in enumerate(records)
            if record.get('kind') == KIND and isinstance(record.get('above_bytes'), int)}
    if not last:
        return list(records)

    def forgotten(at: int, record: Mapping[str, Any]) -> bool:
        reset, above = last.get(record.get('target'), (0, 0))
        return at < reset and record.get('kind') == 'run' and (record.get('peak_rss_bytes') or 0) > above

    return [{**record, 'peak_rss_bytes': None} if forgotten(at, record) else record
            for at, record in enumerate(records)]


def add_parser(commands: Any) -> None:
    forget = commands.add_parser('forget-peaks', help="a memory fault was fixed: the target's peaks above GB so far no "
                                 'longer count for what it sets aside')
    forget.add_argument('target', metavar='TARGET')
    forget.add_argument('--above', type=_gigabytes, required=True, metavar='GB', help='peaks up to GB keep counting')
    forget.add_argument('--why', type=_reason, required=True, metavar='TEXT', help='the fix: its commit and the proof')


def _gigabytes(text: str) -> float:
    value = float(text)
    if not 0 < value < float('inf'):
        raise argparse.ArgumentTypeError('--above takes a size in GB above 0')
    return value


def _reason(text: str) -> str:
    if not text.strip():
        raise argparse.ArgumentTypeError('--why needs the fix')
    return text.strip()


def command(args: argparse.Namespace) -> int:
    import testing  # noqa: PLC0415  testing.py imports this module: imported when called, never at load
    import testing_lanes  # noqa: PLC0415  as above
    root = testing.repo_root(Path.cwd()) or Path.cwd()
    try:
        config = testing.load_config(root)
        argv = config.full.command if args.target == 'full' else config.target(args.target).command
    except (testing.ConfigError, KeyError, StopIteration):
        argv = None
    if argv is None:
        print(f'forget-peaks: no target {args.target} in the map', file=sys.stderr)
        return 2
    folder = testing.record_dir(root, os.environ)

    def aside(*more: Mapping[str, Any]) -> tuple[str, int]:
        records = testing_lanes.own_peaks(config, [*testing.read_records(folder), *more])
        return (f'{testing_slots.unit_reserve(records, args.target, argv) / testing_budget.GIB:.2f} GB',
                testing_slots.whole_runs(records, args.target))

    before, _ = aside()
    line = {'kind': KIND, 'time': testing.stamp(testing.now_utc()), 'who': testing._who(), 'target': args.target,
            'above_bytes': int(args.above * testing_budget.GIB), 'why': args.why}
    after, left = aside(line)
    if left < testing_slots.KNOWN_PEAKS:  # below it a failed or narrowed run's high peak would not count
        print(f'forget-peaks: not recorded: {left} whole runs of {args.target} would be left to count, '
              f'{testing_slots.KNOWN_PEAKS} are needed', file=sys.stderr)
        return 2
    if not testing._append_lines(folder, [line]):
        print(f'forget-peaks: not recorded ({folder} cannot be written)', file=sys.stderr)
        return 1
    same = ' (the same: what still counts asks as much)' if after == before else ''
    print(f'{args.target}: peaks above {args.above:g} GB from before now no longer count; '
          f'sets aside {before} -> {after}{same}')
    return 0
