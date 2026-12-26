"""Narrow a targeted run (--since, --files) to the test files the change feeds (owner 2026-12-16).

Static scan, no coverage: edges = Python imports (bare module names resolve to the closest file of that name, so a
skill folder's own module wins) + mentions (a file's text names another file's basename: tests run scripts and read
files by name). Per selected pytest target, from each changed path that selected it: the target's test files that
import or mention it + the one named after it; none -> one level up (their importers), on until a level holds tests; a
conftest.py met on the way (or changed) -> its folder's tests; for a Python file outside the target's own `paths` only
the near and the entry tests (ENTRY_TEST), when it has both. A changed test file selects itself. A non-Python file
also picks the tests that glob its folder for its suffix, a Python file those that glob it by part of its name. A
test file whose READS line names the path is added to whatever else is picked.
Doubt runs more, never nothing (owner rule). Runs whole: a non-pytest command, a command or pytest ini this cannot
read, -k/-m filters, a path glob of `**` (reads every file), a changed path that no longer exists, a non-Python file
no test reaches, a repo whose files cannot be listed, an empty test set, an argv past Windows' length.
A narrowed run's pass is reused for the files it ran (record line holds `files`), never as the whole target's."""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Collection, Mapping, Sequence

import git_start

WARN_TEST_FILES = 40   # a targeted run choosing more test files than this prints a WARNING naming what picked them
WARN_SECONDS = 120     # same for an expected time above this; warn only, never blocks
NO_TEST_READS = 'no test reads the change'
DATA_SUFFIXES = ('.json', '.toml', '.yaml', '.yml', '.ini', '.cfg', '.txt', '.csv')  # scanned for mentions too
SCAN_MAX_BYTES = 1_000_000
NOT_SCANNED = frozenset({'.claude/tests.json'})  # the map names files to pick tests, it does not read them
TEST_NAME = re.compile(r'(test_.*|.*_test)\.py\Z')
DEFAULT_PYTHON_FILES = ('test_*.py', '*_test.py')
NO_RECURSE = ('*.egg', '.*', '_darcs', 'build', 'CVS', 'dist', 'node_modules', 'venv', '{arch}', '__pycache__')
VALUE_OPTIONS = frozenset({'-p', '-n', '--numprocesses', '-o', '--override-ini', '-k', '-m', '-c', '--basetemp',
                           '--ignore', '--ignore-glob', '--deselect', '--rootdir', '--confcutdir', '-W',
                           '--pythonwarnings', '--maxfail', '--tb', '-r', '--junitxml', '--junit-xml', '--durations',
                           '--dist', '--maxprocesses', '--timeout', '--log-level', '--import-mode', '--capture'})
FLAG_OPTIONS = frozenset({'-q', '-qq', '-v', '-vv', '-vvv', '-x', '-s', '-l', '--quiet', '--verbose', '--exitfirst',
                          '--strict-markers', '--strict-config', '--lf', '--last-failed', '--ff', '--failed-first',
                          '--nf', '--sw', '--stepwise', '--no-header', '--no-summary', '--disable-warnings',
                          '--showlocals', '--full-trace', '--runxfail', '--setup-show', '--collect-only', '--co'})
FILTERS = frozenset({'-k', '-m'})  # narrowed files may collect nothing under a filter: exit 5 where whole passed
INI_FILES = (('pytest.ini', ''), ('pyproject.toml', '[tool.pytest'), ('tox.ini', '[pytest]'),
             ('setup.cfg', '[tool:pytest]'))  # pytest config this does not read: whole target
ARGV_ROOM = 24_000  # Windows' command line ends near 32k (testing_once.ARGV_ROOM)
WORD = re.compile(r'[A-Za-z0-9_.-]+')
IMPORT_STATEMENT = re.compile(r'^[ \t]*(?:from[ \t]+(?P<dots>\.*)(?P<module>[\w.]*)[ \t]+import[ \t]+'
                              r'(?P<names>\([^)]*\)|[^\n#;]+)|import[ \t]+(?P<plain>[\w., \t]+))', re.MULTILINE)
GLOB_CALL = re.compile(r'\b(?:r?glob|iterdir|walk|listdir|scandir)\(')
NAMED_GLOB = re.compile(r'[\'"](?:[^\'"\n]*/)?([^\'"\n*/]+\*[^\'"\n/]*\.py)[\'"]')  # 'part*.py', never a bare '*.py'
# Marks a test file that goes through the program's own main, or reads every file: any Python input may break it.
ENTRY_TEST = re.compile(r'^# testing-select: entry test$', re.MULTILINE)
# `# testing-select: reads <globs>` (the map's globs, commas between): a test file that reads a whole folder unnamed.
READS = re.compile(r'^# testing-select: reads (.+)$', re.MULTILINE)
DYNAMIC_IMPORT = re.compile(r'(?:import_module|__import__)\(\s*[\'"]([\w.]+)[\'"]')


@dataclass
class Narrowed:
    files: tuple[str, ...] | None          # None: runs whole; () : nothing reads the change, not run
    universe: int = 0                      # test files the whole command runs (0: unknown)
    why_whole: str = ''
    picked_by: dict[str, list[str]] = field(default_factory=dict)  # changed path -> test files it picked

    @property
    def share(self) -> float:
        """Part of the whole target this run takes: scales its expected time."""
        if self.files is None or not self.universe:
            return 1.0
        return len(self.files) / self.universe


@dataclass
class _Pytest:
    start: int                    # index of the first argument after `-m pytest`
    positionals: list[int]        # indexes of test path arguments
    ignores: list[str]
    ignore_globs: list[str]
    python_files: tuple[str, ...]


def _read_pytest(argv: Sequence[str], root: Path) -> _Pytest | str:
    """The pytest command's test paths and filters; a reason string when it cannot be trusted."""
    start = next((i + 2 for i in range(len(argv) - 1) if argv[i] == '-m' and argv[i + 1] == 'pytest'), None)
    if start is None:
        return 'not a `python -m pytest` command'
    found = _Pytest(start, [], [], [], DEFAULT_PYTHON_FILES)
    index = start
    while index < len(argv):
        word = argv[index]
        if word.startswith('-'):
            name, has_value, value = word.partition('=')
            if name in VALUE_OPTIONS and not has_value:
                if index + 1 >= len(argv):
                    return f'option {word} without a value'
                value, index = argv[index + 1], index + 1
            elif not has_value and name not in FLAG_OPTIONS and (name.startswith('--') or len(name) == 2):
                return f'option {word} not known: its value could read as a test path'
            if name in ('--rootdir', '-c', '--confcutdir') or name in FILTERS or name[:2] in FILTERS:
                return f'{name} given'
            if name == '--ignore':
                found.ignores.append(value)
            elif name == '--ignore-glob':
                found.ignore_globs.append(value)
            elif name in ('-o', '--override-ini') and value.startswith('python_files='):
                found.python_files = tuple(value.partition('=')[2].split())
        else:
            if '{' in word or '::' in word or os.path.isabs(word) or '..' in PurePosixPath(word.replace('\\', '/')).parts:
                return f'test path {word} is not a plain repo path'
            if not (root / word).exists():
                return f'test path {word} does not exist'
            found.positionals.append(index)
        index += 1
    if not found.positionals:
        return 'no test path given'
    for index in found.positionals:  # pytest finds its ini from the test paths upwards
        folder = root / _plain(argv[index])
        for place in [folder, *folder.parents]:
            for name, section in INI_FILES:
                if _holds(place / name, section):
                    return f'pytest config {(place / name).relative_to(root).as_posix()} not read'
            if place == root:
                break
    return found


def _plain(path: str) -> str:
    """A command's path as the scan writes it: forward slashes, no `./`, no trailing slash; '.' for the root."""
    return PurePosixPath(path.replace('\\', '/')).as_posix()


def _holds(path: Path, section: str) -> bool:
    try:
        return path.is_file() and section in path.read_text(encoding='utf-8-sig', errors='replace')
    except OSError:
        return True  # cannot read it: doubt -> whole


def _ignored(root: Path, rel: str, spec: _Pytest) -> bool:
    for ignore in spec.ignores:
        norm = _plain(ignore)
        if norm == '.' or rel == norm or rel.startswith(norm + '/'):
            return True
    full = str(root / rel)
    return any(fnmatch.fnmatch(full, pattern) or fnmatch.fnmatch(rel, pattern) for pattern in spec.ignore_globs)


def _universe(root: Path, argv: Sequence[str], spec: _Pytest) -> list[str]:
    """The test files the whole command collects (pytest's default rules: python_files, norecursedirs, --ignore)."""
    found: list[str] = []
    for index in spec.positionals:
        rel = _plain(argv[index])
        if (root / rel).is_file():
            if not _ignored(root, rel, spec):
                found.append(rel)
            continue
        for folder, dirs, files in os.walk(root / rel):
            dirs[:] = sorted(d for d in dirs if not any(fnmatch.fnmatch(d, p) for p in NO_RECURSE))
            base = Path(folder).relative_to(root).as_posix()
            for name in sorted(files):
                path = name if base == '.' else f'{base}/{name}'
                if any(fnmatch.fnmatch(name, p) for p in spec.python_files) and not _ignored(root, path, spec):
                    found.append(path)
    return list(dict.fromkeys(found))


def narrow_argv(argv: Sequence[str], files: Sequence[str], root: Path) -> tuple[str, ...]:
    """The command with its test paths replaced by `files`, nothing else: with no ini (else whole) pytest 8 takes
    the invocation folder as rootdir for both, so node ids and conftest reach match the whole run's."""
    spec = _read_pytest(argv, root)
    if isinstance(spec, str):
        return tuple(argv)
    first = spec.positionals[0]
    kept = [word for i, word in enumerate(argv) if i not in spec.positionals]
    return tuple([*kept[:first], *files, *kept[first:]])


# --- the scan ------------------------------------------------------------------------------------------------------

def _repo_files(root: Path) -> list[str] | None:
    """Tracked and untracked (not ignored) files; None when git cannot list them (no repo, error, timeout)."""
    try:
        done = git_start.git(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard')
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    return [p for p in done.stdout.decode('utf-8', 'surrogateescape').split('\0') if p]


def _module_names(path: str) -> list[str]:
    """Every dotted suffix a file can be imported by: a/b/c.py -> c, b.c, a.b.c; a/b/__init__.py -> b, a.b."""
    parts = list(PurePosixPath(path).with_suffix('').parts)
    if parts and parts[-1] == '__init__':
        parts = parts[:-1]
    return ['.'.join(parts[i:]) for i in range(len(parts) - 1, -1, -1) if parts[i:]]


def _imports(path: str, text: str) -> set[str]:
    """Dotted names a file imports, each prefix too. A line scan, not ast: ast.walk over the repo took 12 s; an
    `import` word inside a string only adds a dependent (more tests, never fewer)."""
    names: set[str] = set()
    package = list(PurePosixPath(path).parent.parts)
    for match in IMPORT_STATEMENT.finditer(text):
        if match['plain']:
            names.update(part.split()[0] for part in match['plain'].split(',') if part.split())
            continue
        dots, module = len(match['dots']), match['module'] or ''
        if dots:  # relative: from the importer's own package, written as a repo path
            module = '.'.join([*package[:len(package) - dots + 1], *([module] if module else [])])
        if module:
            names.add(module)
            names.update(f'{module}.{part.split()[0]}' for part in match['names'].strip('()').split(',')
                         if part.split() and part.split()[0] != '*')
    names.update(DYNAMIC_IMPORT.findall(text))
    return _with_prefixes(names)


def _with_prefixes(names: set[str]) -> set[str]:
    return {'.'.join(name.split('.')[:i + 1]) for name in names for i in range(name.count('.') + 1)}


def _closest(importer: str, candidates: Sequence[str]) -> list[str]:
    """Of several files with the imported name, those sharing the longest folder prefix with the importer."""
    own = PurePosixPath(importer).parent.parts

    def shared(path: str) -> int:
        count = 0
        for a, b in zip(own, PurePosixPath(path).parent.parts):
            if a != b:
                break
            count += 1
        return count
    best = max(shared(c) for c in candidates)
    return [c for c in candidates if shared(c) == best]


class Graph:
    """dependents[path] = files that import or mention it."""

    def __init__(self, root: Path, files: Sequence[str]):
        self.files = set(files)
        by_module: dict[str, list[str]] = {}
        by_basename: dict[str, list[str]] = {}
        for path in files:
            by_basename.setdefault(PurePosixPath(path).name, []).append(path)
            if path.endswith('.py'):
                for name in _module_names(path):
                    by_module.setdefault(name, []).append(path)
        self.dependents: dict[str, set[str]] = {}
        self.words: dict[str, set[str]] = {}  # test files: their words and text, for glob readers
        self.texts: dict[str, str] = {}
        for path in files:
            if not path.endswith(('.py', *DATA_SUFFIXES)) or path in NOT_SCANNED:
                continue
            try:
                data = (root / path).read_bytes()
            except OSError:
                continue
            if len(data) > SCAN_MAX_BYTES:
                continue
            text = data.decode('utf-8-sig', 'replace')  # -sig: a BOM would hide a line-1 import
            used: set[str] = set()
            if path.endswith('.py'):
                for name in _imports(path, text):
                    if name in by_module:
                        used.update(_closest(path, by_module[name]))
            words = {cut for w in set(WORD.findall(text)) for cut in (w.rstrip('.-'), w.strip('.-'))}  # `.gitignore`
            for word in words & by_basename.keys():
                used.update(by_basename[word])
            for other in used - {path}:
                self.dependents.setdefault(other, set()).add(path)
            if TEST_NAME.match(PurePosixPath(path).name):
                self.words[path], self.texts[path] = words, text

    def _glob_readers(self, path: str, tests: set[str]) -> set[str]:
        """Tests that name the file's folder, call a glob or walk, and hold `*<its suffix>`: they read it unnamed."""
        posix = PurePosixPath(path)
        folder, suffix = posix.parent.name, posix.suffix
        if not folder or not suffix:
            return set()
        return {t for t in tests if folder in self.words.get(t, ()) and f'*{suffix}' in self.texts[t]
                and GLOB_CALL.search(self.texts[t])}

    def _named_glob_readers(self, path: str, tests: set[str]) -> set[str]:
        """Tests that name the Python file's folder and glob it by part of its name ('part*.py'): a bare '*.py' would
        pick a dozen tests for every module."""
        posix = PurePosixPath(path)
        return {t for t in tests if posix.parent.name and posix.parent.name in self.words.get(t, ()) and GLOB_CALL.search(self.texts[t])
                and any(fnmatch.fnmatchcase(posix.name, glob) for glob in NAMED_GLOB.findall(self.texts[t]))}

    def _entry_tests(self, tests: set[str]) -> set[str]:
        return {test for test in tests if ENTRY_TEST.search(self.texts.get(test, ''))}

    def _marked_readers(self, path: str, tests: set[str]) -> set[str]:
        import testing  # noqa: PLC0415  testing.py imports this module: imported when called, never at load
        return {test for test in tests for globs in READS.findall(self.texts.get(test, ''))
                if testing.matches([glob.strip() for glob in globs.split(',') if glob.strip()], path)}

    def _conftest_tests(self, conftest: str, tests: set[str], near: set[str]) -> set[str]:
        folder = _folder_tests(conftest, tests)
        return near & folder and self._entry_tests(folder) or folder

    def tests_for(self, path: str, tests: set[str], outside: bool = False, named: bool = True) -> set[str] | None:
        """The tests (of `tests`) nearest to `path`: itself, its folder's (conftest), the first level of
        importers or mentioners holding any (a conftest on that level: its folder's), and those whose READS line names
        it. `outside`: not in the target's paths; `named`: by a like name or a READS line too. None: a non-Python file
        no test reaches by itself, so the whole target runs."""
        found = self._nearest(path, tests, outside, named)
        return found if found is None or not named else found | self._marked_readers(path, tests)

    def _nearest(self, path: str, tests: set[str], outside: bool, named: bool) -> set[str] | None:
        if path in tests:
            return {path}
        if PurePosixPath(path).name == 'conftest.py':
            return _folder_tests(path, tests)
        python = path.endswith('.py')
        hits = self._named_glob_readers(path, tests) if python else self._glob_readers(path, tests)
        if python and named and not outside:
            hits |= _named_after(path, tests)
        frontier, seen = {path}, {path}
        while frontier:
            level = set().union(*(self.dependents.get(f, set()) for f in frontier)) - seen
            near = level & tests
            found = near.union(*(self._conftest_tests(f, tests, near if python and outside else set())
                                 for f in level if PurePosixPath(f).name == 'conftest.py'))
            if found:
                beside = {PurePosixPath(t).parent for t in near} if python and outside else set()
                return hits | found | self._entry_tests({t for t in tests if PurePosixPath(t).parent in beside})
            seen |= level
            frontier = {f for f in level if not TEST_NAME.match(PurePosixPath(f).name)}
        return hits if hits or python else None


def _named_after(path: str, tests: set[str]) -> set[str]:
    """test_x.py, beside or above, for x.py or app_x.py: it may reach the module through the program alone."""
    module = PurePosixPath(path)
    names = {f'test_{module.stem}.py', f'test_{module.stem.partition("_")[2]}.py'}
    return {test for test in tests
            if (own := PurePosixPath(test)).name in names and own.parent.parent in module.parents}


def _folder_tests(conftest: str, tests: set[str]) -> set[str]:
    folder = PurePosixPath(conftest).parent.as_posix()
    return {t for t in tests if folder in ('', '.') or t.startswith(folder + '/')}


def narrow(root: Path, targets: Mapping[str, tuple[Sequence[str], Sequence[str]]],
           picks: Mapping[str, Sequence[str]], outside: Mapping[str, Collection[str]] | None = None,
           ) -> dict[str, Narrowed]:
    """targets: name -> (command, path globs) of each selected target; picks: name -> the changed paths that
    selected it; outside: those only its inputs match. Result per target: the test files to run, or None (whole)
    with why."""
    result: dict[str, Narrowed] = {}
    specs: dict[str, tuple[_Pytest, list[str]]] = {}
    for name, (command, globs) in targets.items():
        spec = _read_pytest(command, root)
        if isinstance(spec, str):
            result[name] = Narrowed(None, why_whole=spec)
        elif '**' in globs:
            result[name] = Narrowed(None, why_whole='paths `**`: it reads every file')
        elif missing := [p for p in picks.get(name, ()) if not (root / p).is_file()]:
            result[name] = Narrowed(None, why_whole=f'{missing[0]} cannot be scanned (deleted or not a file)')
        elif not (universe := _universe(root, command, spec)):
            result[name] = Narrowed(None, why_whole='its test files cannot be told')
        else:
            specs[name] = (spec, universe)
    if not specs:
        return result
    files = _repo_files(root)
    if files is None:
        result.update({n: Narrowed(None, why_whole='git cannot list the files') for n in specs})
        return result
    graph = Graph(root, files)
    for name, (spec, universe) in specs.items():
        tests = set(universe)
        picked: dict[str, list[str]] = {}
        unreached = None
        for path in picks.get(name, ()):
            hits = graph.tests_for(path, tests, path in (outside or {}).get(name, ()))
            if hits is None:
                unreached = path
                break
            if hits:
                picked[path] = sorted(hits)
        chosen = tuple(t for t in universe if any(t in hits for hits in picked.values()))
        if unreached is not None:
            result[name] = Narrowed(None, len(universe), f'{unreached}: no test of it names it', picked)
        elif sum(len(t) + 3 for t in chosen) > ARGV_ROOM:
            result[name] = Narrowed(None, len(universe), 'too many files for one command line', picked)
        else:
            result[name] = Narrowed(chosen, len(universe), '', picked)
    return result


def reached(root: Path, paths: Sequence[str], tests: Collection[str]) -> set[str]:
    """Those of `paths` that a test file of `tests` is, imports or mentions, at any depth (never by name alone)."""
    files = _repo_files(root)
    if files is None or not tests:
        return set()
    graph = Graph(root, list(dict.fromkeys([*files, *paths])))  # a deleted path too: its name still has readers
    return {path for path in paths if graph.tests_for(path, set(tests), named=False)}


def warning(narrowed: Mapping[str, Narrowed], picks: Mapping[str, Sequence[str]], units: Sequence[str],
            expected: float | None) -> list[str]:
    """One WARNING block when the run takes more than WARN_TEST_FILES test files or WARN_SECONDS; [] otherwise."""
    counts = {u: (len(n.files) if n.files is not None else n.universe) if (n := narrowed.get(u)) else 0 for u in units}
    total = sum(counts.values())
    if total <= WARN_TEST_FILES and (expected is None or expected <= WARN_SECONDS):
        return []
    lines = [f'WARNING: large targeted run: {total} test files, expected '
             f'{"unknown" if expected is None else f"{expected:.0f}s"} (warn only; nothing blocked)']
    for unit in units:
        n = narrowed.get(unit)
        by = sorted(n.picked_by) if n is not None and n.files is not None else list(picks.get(unit, ()))
        shown = ', '.join(by[:5]) + (f', ... ({len(by)})' if len(by) > 5 else '')
        size = f'{counts[unit]} test files' if counts[unit] else 'whole'
        lines.append(f'  {unit}: {size}, picked by {shown or "the map"}')
    return lines
