"""`testing.py shape` and `run`'s code-shape step: picks the changes (working tree, a job's commits, the whole tree),
measures them with testing_shape and prints, records or refuses."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

import testing_sizes
from testing_shape import (WAY_OUT, Change, CodeShape, _blobs, _read, _testing, duplicate_flags, job_changes, measure,
                           new_test_flags, parse_shape, sort_flags, worktree_changes)


def _exempt_entries(data: Any) -> list[tuple[Any, Any, Any]]:
    shape = data.get('codeShape') if isinstance(data, dict) else None
    entries = shape.get('exempt') if isinstance(shape, dict) else None
    return [(e.get('glob'), e.get('measure'), e.get('reason')) for e in entries or [] if isinstance(e, dict)]


def exempt_added(root: Path, base: str | None) -> list[dict[str, Any]]:
    """codeShape.exempt entries in the tip's map (the working tree) that base's map lacks."""
    testing = _testing()
    try:
        tip = _exempt_entries(json.loads((root / testing.MAP_PATH).read_text(encoding='utf-8')))
    except (OSError, ValueError):
        return []
    before: list[tuple[Any, Any, Any]] = []
    if base is not None:
        try:
            before = _exempt_entries(json.loads(_git_text(root, f'{base}:{testing.MAP_PATH}') or 'null'))
        except ValueError:
            before = []
    return [{'glob': g, 'measure': m, 'reason': r} for g, m, r in tip if (g, m, r) not in before]


def _git_text(root: Path, name: str) -> str | None:
    return _blobs(root, [name]).get(name)


def flag_text(flag: dict[str, Any]) -> str:
    """One printed line per flag; a FAIL ends with the way out."""
    status, measure_name, path = flag['status'], flag['measure'], flag['path']
    if measure_name in ('added', 'file'):
        where = 'all checked files' if path == '*' else path
        text = (f'{status} shape {measure_name} {where}: comment {flag["share"]:.0%} of characters '
                f'({flag.get("lines_share", 0):.0%} of lines)')
        if measure_name == 'file':
            text += f', {flag["basis"]:.0%} without this change' if flag.get('grew') else ''
            text += ': standing, not this change' if status == 'STANDING' else ''
    elif measure_name == 'function':
        text = f'{status} shape function {path} {flag["name"]}: {flag["lines"]} lines (was {flag["basis"]})'
    elif measure_name == 'tests':
        text = (f'{status} shape tests: {flag["tests"]} new tests for {flag["modules"]} new code files (limit '
                f'{flag["limit"]}): keep those that name a fault nothing else catches; more only for risky work: '
                f'`land` refuses them without a line `New-tests: <why>` in a commit message')
    elif measure_name == 'history':
        text = f'{status} shape history {path}:{flag["line"]}: {flag["text"]}'
    else:
        text = f'{status} shape {measure_name} {path}:{flag.get("line", "")}: repeats {flag.get("other", "")}'
    return f'{text}: {WAY_OUT}' if status == 'FAIL' else text


def summary_text(flags_found: Sequence[dict[str, Any]], measured: int) -> str:
    if not measured:
        return 'code shape: comments and functions not measured (no checked code file in a measured language)'
    counts = Counter(flag['status'] for flag in flags_found)
    return (f'code shape: {measured} files measured: {counts["FAIL"]} FAIL, {counts["WARN"]} WARN, '
            f'{counts["STANDING"]} STANDING')


def exempt_text(entry: dict[str, Any]) -> str:
    return f'code shape: exempt added: {entry["glob"]} {entry["measure"]} ({entry["reason"]})'


def _tree(root: Path, limits: testing_sizes.FileLines, at_head: bool) -> dict[str, str]:
    """Checked code files -> text: at HEAD from blobs (a close never reads the working tree), else from disk."""
    testing = _testing()
    if at_head:
        listed = testing._nul_split(testing._git(root, 'ls-tree', '-r', '-z', '--name-only', 'HEAD') or '')
        paths = testing_sizes.checked_paths(root, listed, limits)
        return {name[5:]: text for name, text in _blobs(root, [f'HEAD:{path}' for path in paths]).items()}
    paths = testing_sizes.checked_paths(root, testing._listed_paths(root, untracked=False) or [], limits)
    return {path: text for path in paths if (text := _read(root, path)) is not None}


def judge(root: Path, changes: Sequence[Change], shape: CodeShape, limits: testing_sizes.FileLines, at_head: bool,
          only_tests: bool = False) -> tuple[list[dict[str, Any]], int]:
    """(flags, files measured) with duplicates against the tree; the tree is read only when lines were added."""
    checked = testing_sizes.checked_paths(root, [change.path for change in changes], limits,
                                          source='HEAD' if at_head else None)
    if only_tests:
        return new_test_flags(changes, shape, checked), 0
    found, measured = measure(changes, shape, checked)
    found = sort_flags(found + new_test_flags(changes, shape, checked))
    if any(change.added for change in changes if change.path in checked):
        found = sort_flags(found + duplicate_flags(changes, shape, checked, _tree(root, limits, at_head)))
    return found, measured


def run_lines(root: Path, since: str | None, touched: Sequence[str], config: Any
              ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """`run`'s step: (flags, exemptions the change added, lines to print). Never raises: the run goes on."""
    testing = _testing()
    try:
        base = testing.resolve_commit(root, since) if since else None
        if base is None:
            return [], [], ['code shape: not measured (no --since)']
        found, measured = judge(root, worktree_changes(root, base, touched), config.code_shape, config.file_lines,
                                at_head=False)
        exempt = exempt_added(root, base)
        return found, exempt, [*map(flag_text, found), *map(exempt_text, exempt), summary_text(found, measured)]
    except Exception as err:  # noqa: BLE001 - a shape bug never breaks a test run
        return [], [], [f'code shape: not measured ({type(err).__name__}: {err})']


# --- command --------------------------------------------------------------------------------------------------------

LIMITS_HELP = ('Known limits: a job whose commits do not name it is not measured at close; uncommitted work is not '
               'judged at close; a docstring that documents a date format trips history (exempt it with a reason).')


def add_parser(commands: Any) -> None:
    shape = commands.add_parser('shape', help='comment share, history and function growth a change adds; exit 1 on '
                                'a FAIL', description=LIMITS_HELP)
    pick = shape.add_mutually_exclusive_group()
    pick.add_argument('--since', metavar='REF', help='the working tree against REF (default HEAD)')
    pick.add_argument('--job', metavar='ID', help="the job's own commits (subject names it); the working tree unread")
    pick.add_argument('--all', action='store_true', help='every code file: standing figures only, exit 0')
    shape.add_argument('--only', choices=['tests'], help='the count of new tests alone (land asks it)')
    shape.add_argument('--json', action='store_true', help='a JSON object on stdout: {flags, measured, exempt}')


def _whole_tree(root: Path, paths: Sequence[str]) -> list[Change]:
    changes = []
    for path in paths:
        text = _read(root, path)
        if text is not None:
            changes.append(Change(path, text, frozenset(), None))
    return changes


def _limits(root: Path) -> tuple[testing_sizes.FileLines, CodeShape]:
    """The working tree's map (no map: the defaults)."""
    testing = _testing()
    config = testing.load_config(root) if (root / testing.MAP_PATH).is_file() else None
    return (config.file_lines, config.code_shape) if config else (testing_sizes.FileLines(), CodeShape())


def _committed_limits(root: Path) -> tuple[testing_sizes.FileLines, CodeShape]:
    """HEAD's map, for a close: an uncommitted exemption never loosens the gate, a dirty map never breaks it."""
    text = _blobs(root, [f'HEAD:{_testing().MAP_PATH}']).get(f'HEAD:{_testing().MAP_PATH}')
    try:
        data = json.loads(text) if text is not None else {}
    except ValueError as err:
        raise _testing().ConfigError(f'HEAD:{_testing().MAP_PATH}: not JSON ({err})') from None
    data = data if isinstance(data, dict) else {}
    return testing_sizes.parse_limits(data), parse_shape(data)


def command(args: argparse.Namespace) -> int:
    testing = _testing()
    root = testing.repo_root(Path.cwd())
    if root is None:
        print('shape: not inside a git repository', file=sys.stderr)
        return 2
    try:
        limits, shape = _committed_limits(root) if args.job else _limits(root)
    except testing.ConfigError as err:
        print(err, file=sys.stderr)
        return 2
    exempt: list[dict[str, Any]] = []
    if args.job:
        job = args.job if args.job.startswith('j') else f'j{args.job}'
        changes = job_changes(root, job)
        if changes is None:
            print(f'not measured: no commit names {job} first in its subject (`{job}: ...`): its code shape is unchecked; '
                  '`testing.py shape --since BASE` measures it')
            return 0
    elif args.all:
        paths = testing._listed_paths(root, untracked=True) or []
        changes = _whole_tree(root, testing_sizes.checked_paths(root, paths, limits))
    else:
        since = args.since or 'HEAD'
        base = testing.resolve_commit(root, since)
        changed = testing.changed_paths(root, since, None, None) if base else None
        if base is None or changed is None:
            print(f'shape: --since {since} names no commit', file=sys.stderr)
            return 2
        changes = worktree_changes(root, base, changed.paths)
        exempt = exempt_added(root, base)
    found, measured = judge(root, changes, shape, limits, bool(args.job), args.only == 'tests')
    if args.all:
        found = [flag for flag in found if flag['status'] == 'STANDING']
    if args.json:
        print(json.dumps({'flags': found, 'measured': measured, 'exempt': exempt}, indent=2))
    else:
        for line in [*map(flag_text, found), *map(exempt_text, exempt), summary_text(found, measured)]:
            print(line)
    return 1 if any(flag['status'] == 'FAIL' for flag in found) else 0
