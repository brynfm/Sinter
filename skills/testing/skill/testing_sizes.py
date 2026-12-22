"""`testing.py sizes`: code files past the soft or hard line limit. Agents edit a long file badly (ranged reads, wrong
line numbers): past soft, split along a seam on the next touch; a file new or grown since a commit never passes hard.
Limits: SOFT_LINES / HARD_LINES below, a map's `fileLines` overrides them. Tests, generated and vendored code exempt.
`run` prints and records the flags of the files it was given (`sizeFlags`); they never change its exit code."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Sequence

SOFT_LINES = 800   # past it: a warning, split on the next touch
HARD_LINES = 2000  # past it: a new or grown file fails (exit 1); an unchanged one warns
CODE_SUFFIXES = frozenset({'.py', '.pyw', '.ts', '.tsx', '.mts', '.cts', '.js', '.jsx', '.mjs', '.cjs', '.rs', '.c',
                           '.cc', '.cpp', '.cxx', '.h', '.hpp', '.go', '.java', '.cs', '.kt', '.swift', '.rb', '.php',
                           '.ps1', '.psm1', '.sh', '.bash'})  # anything else is data or docs
TEST_GLOBS = ('tests/**', '**/tests/**', '**/test/**', '**/test_*.py', '**/*_test.py', '**/*.test.*', '**/*.spec.*')
VENDORED_GLOBS = ('third-party/**', '**/node_modules/**', '**/vendor/**')
DEFAULT_EXEMPT = (*TEST_GLOBS, '**/*.min.js', *VENDORED_GLOBS)  # a map's fileLines.exempt adds to these
GENERATED_ATTRIBUTE = 'linguist-generated'  # .gitattributes: set or =true marks a file generated
LIMIT_KEYS = frozenset({'soft', 'hard', 'exempt'})
SPLIT_HINT = 'split along a seam (one reason to change per file) before adding more; rules: writing.md Code'
STATUS_ORDER = {'HARD': 0, 'SOFT': 1}


def _testing() -> Any:
    """testing.py's module, imported when a function runs: no import cycle at load. Run as a script, testing.py
    registers itself under that name first, so this is the running module, never a second copy."""
    import testing  # noqa: PLC0415
    return testing


@dataclass(frozen=True)
class FileLines:
    soft: int = SOFT_LINES
    hard: int = HARD_LINES
    exempt: tuple[str, ...] = ()  # the map's globs, beside DEFAULT_EXEMPT


def parse_limits(data: dict[str, Any]) -> FileLines:
    """The map's `fileLines` (absent: the defaults); raises testing.ConfigError with the reason."""
    testing = _testing()
    raw = testing._check_keys(data.get('fileLines', {}), LIMIT_KEYS, 'fileLines')
    soft, hard = raw.get('soft', SOFT_LINES), raw.get('hard', HARD_LINES)
    for key, value in (('soft', soft), ('hard', hard)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise testing._fail(f'fileLines.{key}', 'must be a whole number, 1 or more')
    if soft >= hard:
        raise testing._fail('fileLines', f'soft ({soft}) must be below hard ({hard})')
    return FileLines(soft, hard, testing._strings(raw.get('exempt', []), 'fileLines.exempt', globs=True))


def is_code(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in CODE_SUFFIXES


def count_lines(data: bytes) -> int:
    return data.count(b'\n') + (1 if data and not data.endswith(b'\n') else 0)


def _file_lines(path: Path) -> int | None:
    """None for a deleted file, a link or one that cannot be read."""
    try:
        return None if path.is_symlink() or not path.is_file() else count_lines(path.read_bytes())
    except OSError:
        return None


def _generated(root: Path, paths: Sequence[str], source: str | None = None) -> set[str]:
    """Paths whose linguist-generated attribute is set or true, in ONE git call; git failing: none."""
    if not paths:
        return set()
    testing = _testing()
    out = testing._git(root, 'check-attr', *([f'--source={source}'] if source else []), '-z', '--stdin',
                       GENERATED_ATTRIBUTE,
                       stdin=b''.join(testing._encode(path) + b'\0' for path in paths))
    fields = out.split('\0') if out is not None else []
    return {fields[index] for index in range(0, len(fields) - 2, 3)  # path, attribute, value
            if fields[index + 2] == 'set' or fields[index + 2].lower() == 'true'}


def checked_paths(root: Path, paths: Sequence[str], limits: FileLines, source: str | None = None) -> list[str]:
    """The code files among `paths` the limits apply to: tests, generated, vendored and the map's exempt aside."""
    exempt, testing = DEFAULT_EXEMPT + limits.exempt, _testing()
    code = [path for path in paths if is_code(path) and not testing.matches(exempt, path)]
    generated = _generated(root, code, source)
    return [path for path in code if path not in generated]


def _over_soft(root: Path, checked: Sequence[str], limits: FileLines) -> list[dict[str, Any]]:
    flags = []
    for path in checked:
        lines = _file_lines(root / path)
        if lines is not None and lines > limits.soft:
            flags.append({'path': path, 'lines': lines, 'status': 'HARD' if lines > limits.hard else 'SOFT'})
    return flags


def flagged(root: Path, paths: Sequence[str], limits: FileLines) -> list[dict[str, Any]]:
    """{path, lines, status} for each checked file among `paths` past soft: status HARD past hard, else SOFT."""
    return _over_soft(root, checked_paths(root, paths, limits), limits)


def _grew(root: Path, base: str | None, path: str, lines: int) -> bool:
    """New since base (no base: an unborn branch, every file new), or more lines than base's blob."""
    if base is None:
        return True
    proc = _testing()._run_git(root, ['show', f'{base}:{path}'])
    if proc is None:  # git did not run: never fail a file on that
        return False
    return proc.returncode != 0 or lines > count_lines(proc.stdout)


def flag_text(flag: dict[str, Any], limits: FileLines) -> str:
    """`<STATUS> <lines> <path> (soft N, hard N)`; HARD+GREW adds how to fix it."""
    word = 'HARD+GREW' if flag.get('grew') else flag['status']
    text = f'{word} {flag["lines"]} {flag["path"]} (soft {limits.soft}, hard {limits.hard})'
    return f'{text}: {SPLIT_HINT}' if flag.get('grew') else text


def add_parser(commands: Any) -> None:
    sizes = commands.add_parser('sizes', help='code files past the soft or hard line limit; exit 1 when a file new '
                                'or grown since REF is past hard')
    sizes.add_argument('--since', metavar='REF', help="new or grown since REF (default HEAD: the working tree's changes)")
    sizes.add_argument('--json', action='store_true', help='a JSON list on stdout: {path, lines, status, grew}')


def command(args: argparse.Namespace) -> int:
    testing = _testing()
    root = testing.repo_root(Path.cwd())
    if root is None:
        print('sizes: not inside a git repository', file=sys.stderr)
        return 2
    try:  # no map: the defaults
        limits = testing.load_config(root).file_lines if (root / testing.MAP_PATH).is_file() else FileLines()
    except testing.ConfigError as err:
        print(err, file=sys.stderr)
        return 2
    since = args.since or 'HEAD'
    base = testing.resolve_commit(root, since)
    if base is None and args.since is not None:  # default HEAD unresolved: a repo with no commit yet
        print(f'sizes: --since {args.since} names no commit', file=sys.stderr)
        return 2
    paths = testing._listed_paths(root, untracked=True)
    if paths is None:
        print('sizes: git could not list the files', file=sys.stderr)
        return 2
    checked = checked_paths(root, paths, limits)
    flags = _over_soft(root, checked, limits)
    for flag in flags:
        flag['grew'] = flag['status'] == 'HARD' and _grew(root, base, flag['path'], flag['lines'])
    flags.sort(key=lambda flag: (not flag['grew'], STATUS_ORDER[flag['status']], -flag['lines'], flag['path']))
    grew = sum(flag['grew'] for flag in flags)
    if args.json:
        print(json.dumps(flags, indent=2))
    else:
        for flag in flags:
            print(flag_text(flag, limits))
        hard = sum(flag['status'] == 'HARD' for flag in flags) - grew
        soft = sum(flag['status'] == 'SOFT' for flag in flags)
        changed = testing.changed_paths(root, since, None, None) if base is not None else None
        count = len(set(checked) & set(changed.paths)) if changed is not None else len(checked)  # no commit: all new
        print(f'sizes: {len(checked)} code files checked, {count} changed since {since} '
              f'(soft {limits.soft}, hard {limits.hard}): '
              f'{grew} HARD+GREW, {hard} HARD, {soft} SOFT')
    return 1 if grew else 0
