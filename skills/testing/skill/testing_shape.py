"""Code shape: how much comment, history and function growth a change adds to code files. Limits: the constants
below, a map's `codeShape` overrides them. Command and `run` step: testing_shape_command. `run` records the flags
(`shapeFlags`), never changing its exit code; the job-close verbs refuse on a FAIL the job's own commits caused."""
from __future__ import annotations

import ast
import codecs
import io
import re
import tokenize
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Iterator, Mapping, Sequence

import testing_sizes

FAIL_SHARE = 0.5          # comment characters / (comment + code); above = more comment than code
WARN_SHARE = 0.4
FILE_FLOOR_LINES = 40     # non-blank lines at the tip; shorter files skip `added` and `file`
ADDED_FLOOR_LINES = 20    # added lines (one file, or the whole job) before an added share is judged
FUNCTION_WARN_LINES = 60
NEW_TESTS_PER_MODULE = 5   # net new tests a job brings per new code file (at least once): above = WARN, land refuses
HISTORY_PATTERNS = (r'\bj\d{2,5}\b', r'\b20\d\d-\d\d-\d\d\b')   # job id, date
FAILING_SUFFIXES = frozenset({'.py', '.pyw'})   # others: WARN at most (scanner accuracy unmeasured)
JOB_LOOKBACK_COMMITS = 3000
MEASURES = ('added', 'file', 'function', 'history', 'duplicate', 'tests')
DUPLICATE_WINDOW_LINES = 6   # non-blank lines in a window
DUPLICATE_MIN_CHARS = 120    # a shorter window (closing brackets, imports) is never a duplicate
C_LIKE_SUFFIXES = frozenset({'.ts', '.tsx', '.mts', '.cts', '.js', '.jsx', '.mjs', '.cjs', '.rs', '.c', '.cc', '.cpp',
                             '.cxx', '.h', '.hpp', '.go', '.java', '.cs', '.kt', '.swift'})
SHAPE_KEYS = frozenset({'failShare', 'warnShare', 'fileFloor', 'addedFloor', 'functionWarn', 'newTests', 'history',
                        'exempt'})
EXEMPT_KEYS = frozenset({'glob', 'measure', 'reason'})
WAY_OUT = ("trim, move history to the commit message, or add a codeShape.exempt entry with a reason "
           "(the map owner's OK)")
STATUS_ORDER = {'FAIL': 0, 'WARN': 1, 'STANDING': 2}
TEXT_SHOWN = 120          # characters of a history line kept in its flag
RUST_CHAR = re.compile(r"'(?:\\.[^']{0,8}|[^'\\])'")  # a char literal; any other ' in Rust is a lifetime


# test file name -> what one test looks like in it; `.each(table)('name'` and `.each`table`('name'` are one test
TEST_FILES = ((re.compile(r'^(test_.*|.*_test)\.pyw?$'),
               re.compile(r'^[ \t]*(?:async +)?def +(?P<name>test\w*)', re.M)),
              (re.compile(r'\.(?:test|spec)\.[cm]?[jt]sx?$'),
               re.compile(r'''^[ \t]*(?:test|it)(?:\.\w+)*(?:(?<=\.each)(?:`[^`]*`|\((?:[^()]|\([^()]*\))*\)))?'''
                          r'''\(\s*(?P<name>(?P<quote>['"`])(?:\\.|(?!(?P=quote)).)*(?P=quote))''', re.M)))


def _testing() -> Any:
    """testing.py's module, imported when a function runs: no import cycle at load (as testing_sizes)."""
    import testing  # noqa: PLC0415
    return testing


@dataclass(frozen=True)
class Exempt:
    glob: str
    measure: str   # in MEASURES or 'all'
    reason: str


@dataclass(frozen=True)
class CodeShape:
    fail_share: float = FAIL_SHARE
    warn_share: float = WARN_SHARE
    file_floor: int = FILE_FLOOR_LINES
    added_floor: int = ADDED_FLOOR_LINES
    function_warn: int = FUNCTION_WARN_LINES
    new_tests: int = NEW_TESTS_PER_MODULE
    history: tuple[str, ...] = HISTORY_PATTERNS
    exempt: tuple[Exempt, ...] = ()


@dataclass(frozen=True)
class Change:
    """One file as the job changed it."""
    path: str
    text: str                    # text at the tip
    added: frozenset[int]        # tip line numbers the job added, moved lines already removed
    base_text: str | None        # the file (or its rename/copy source) before the job; None = new


# --- map ------------------------------------------------------------------------------------------------------------

def _share_value(raw: dict[str, Any], key: str, default: float) -> float:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 1:
        raise _testing()._fail(f'codeShape.{key}', 'must be a number above 0, at most 1')
    return float(value)


def _whole_value(raw: dict[str, Any], key: str, default: int) -> int:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _testing()._fail(f'codeShape.{key}', 'must be a whole number, 1 or more')
    return value


def _exempt(value: Any) -> tuple[Exempt, ...]:
    testing = _testing()
    if not isinstance(value, list):
        raise testing._fail('codeShape.exempt', 'must be a list of {glob, measure, reason}')
    entries = []
    for index, item in enumerate(value):
        where = f'codeShape.exempt[{index}]'
        raw = testing._check_keys(item, EXEMPT_KEYS, where)
        glob, measure, reason = raw.get('glob'), raw.get('measure'), raw.get('reason')
        if not isinstance(glob, str) or not glob:
            raise testing._fail(where, 'glob must be a non-empty string')
        testing._strings([glob], f'{where}.glob', globs=True)
        if measure not in (*MEASURES, 'all'):
            raise testing._fail(where, f'measure must be one of {", ".join((*MEASURES, "all"))}')
        if not isinstance(reason, str) or not reason.strip():
            raise testing._fail(where, 'reason must say why (the map owner\'s OK)')
        entries.append(Exempt(glob, measure, reason.strip()))
    return tuple(entries)


def parse_shape(data: dict[str, Any]) -> CodeShape:
    """The map's `codeShape` (absent: the defaults); raises testing.ConfigError with the reason."""
    testing = _testing()
    raw = testing._check_keys(data.get('codeShape', {}), SHAPE_KEYS, 'codeShape')
    fail, warn = _share_value(raw, 'failShare', FAIL_SHARE), _share_value(raw, 'warnShare', WARN_SHARE)
    if warn > fail:
        raise testing._fail('codeShape', f'warnShare ({warn}) must not be above failShare ({fail})')
    history = testing._strings(raw.get('history', list(HISTORY_PATTERNS)), 'codeShape.history')
    for pattern in history:
        try:
            re.compile(pattern)
        except re.error as err:
            raise testing._fail('codeShape.history', f'{pattern!r}: {err}') from None
    return CodeShape(fail, warn, _whole_value(raw, 'fileFloor', FILE_FLOOR_LINES),
                     _whole_value(raw, 'addedFloor', ADDED_FLOOR_LINES),
                     _whole_value(raw, 'functionWarn', FUNCTION_WARN_LINES),
                     _whole_value(raw, 'newTests', NEW_TESTS_PER_MODULE), history, _exempt(raw.get('exempt', [])))


# --- per-line counting ----------------------------------------------------------------------------------------------

@dataclass
class _Parsed:
    lines: list[str]
    said: dict[int, list[str]] = field(default_factory=dict)   # line -> its comment or docstring parts
    tree: ast.Module | None = None


def _normal(text: str) -> str:
    """CR dropped so line numbers match git's; a leading BOM dropped (ast refuses it)."""
    return text.replace('\r\n', '\n').replace('\r', '').removeprefix('\ufeff')


def _column(line: str, byte_offset: int) -> int:
    """ast columns count utf-8 bytes; the line's character index."""
    return len(line.encode('utf-8')[:byte_offset].decode('utf-8', 'replace'))


def _python(text: str) -> _Parsed | None:
    lines = text.split('\n')
    parsed = _Parsed(lines)
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                parsed.said.setdefault(token.start[0], []).append(token.string)
        parsed.tree = ast.parse(text)
    except (SyntaxError, ValueError, tokenize.TokenError, RecursionError, MemoryError):
        return None
    for node in ast.walk(parsed.tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) or not node.body:
            continue
        first = node.body[0]
        if not (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)):
            continue
        last_line = first.end_lineno or first.lineno
        for number in range(first.lineno, last_line + 1):
            line = lines[number - 1]
            start = _column(line, first.col_offset) if number == first.lineno else 0
            end = _column(line, first.end_col_offset or 0) if number == last_line else len(line)
            parsed.said.setdefault(number, []).append(line[start:end])
    return parsed


def _c_like(text: str, rust: bool) -> _Parsed:
    """Rough scanner: `//` and `/* */` outside quotes; quotes close at line end (template text aside)."""
    parsed = _Parsed(text.split('\n'))
    block, template = False, False
    for number, line in enumerate(parsed.lines, 1):
        quote, index, parts = '`' if template else None, 0, []
        while index < len(line):
            if block:
                end = line.find('*/', index)
                stop = len(line) if end < 0 else end + 2
                parts.append(line[index:stop])
                index, block = stop, end < 0
                continue
            char = line[index]
            if quote:
                if char == '\\':
                    index += 2
                    continue
                if char == quote:
                    quote = None
            elif char in '"`' or (char == "'" and (not rust or RUST_CHAR.match(line, index))):
                quote = char
            elif line.startswith('//', index):
                parts.append(line[index:])
                break
            elif line.startswith('/*', index):
                end = line.find('*/', index + 2)
                stop = len(line) if end < 0 else end + 2
                parts.append(line[index:stop])
                index, block = stop, end < 0
                continue
            index += 1
        template = quote == '`'
        if parts:
            parsed.said[number] = parts
    return parsed


def _parse(path: str, text: str) -> _Parsed | None:
    suffix = PurePosixPath(path).suffix.lower()
    text = _normal(text)
    if suffix in FAILING_SUFFIXES:
        return _python(text)
    if suffix in C_LIKE_SUFFIXES:
        return _c_like(text, suffix == '.rs')
    return None


def _counts(parsed: _Parsed) -> dict[int, tuple[int, int]]:
    """Non-blank line -> (comment chars, code chars); width = the stripped line."""
    counts = {}
    for number, line in enumerate(parsed.lines, 1):
        width = len(line.strip())
        if width:
            said = min(width, sum(len(part.strip()) for part in parsed.said.get(number, ())))
            counts[number] = (said, width - said)
    return counts


def line_shape(path: str, text: str) -> dict[int, tuple[int, int]] | None:
    """Line -> (comment chars, code chars); None = not a measured language or unreadable."""
    parsed = _parse(path, text)
    return None if parsed is None else _counts(parsed)


# --- git: building changes ------------------------------------------------------------------------------------------

def _unquote(name: str) -> str:
    if name.startswith('"') and name.endswith('"'):
        return codecs.escape_decode(name[1:-1].encode('utf-8'))[0].decode('utf-8', 'replace')
    return name


def _decode(data: bytes) -> str:
    return data.decode('utf-8', 'replace')


def _blobs(root: Path, names: Sequence[str]) -> dict[str, str]:
    """`<rev>:<path>` -> text, in ONE `git cat-file --batch`; missing or failing names left out."""
    testing = _testing()
    names = [name for name in dict.fromkeys(names) if '\n' not in name]
    if not names:
        return {}
    proc = testing._run_git(root, ['cat-file', '--batch'], stdin=b''.join(testing._encode(n) + b'\n' for n in names))
    if proc is None or proc.returncode != 0:
        return {}
    out, at, texts = proc.stdout, 0, {}
    for name in names:
        end = out.find(b'\n', at)
        if end < 0:
            break
        header = out[at:end].split()
        at = end + 1
        if len(header) != 3 or not header[2].isdigit():
            continue  # missing or ambiguous: no content follows
        size = int(header[2])
        if header[1] == b'blob':
            texts[name] = _decode(out[at:at + size])
        at += size + 1
    return texts


def _read(root: Path, path: str) -> str | None:
    target = root / path
    try:
        return None if target.is_symlink() or not target.is_file() else _decode(target.read_bytes())
    except OSError:
        return None


def _nonblank(text: str, numbers: Sequence[int] | range) -> set[int]:
    lines = _normal(text).split('\n')
    return {n for n in numbers if 0 < n <= len(lines) and lines[n - 1].strip()}


@dataclass
class _Diffed:
    added: list[int] = field(default_factory=list)
    source: str | None = None    # rename/copy source
    new: bool = False


def _parse_diff(out: str) -> tuple[dict[str, _Diffed], Counter[str]]:
    """-U0 patch -> per destination path its added line numbers, plus every removed line's stripped text."""
    files: dict[str, _Diffed] = {}
    removed: Counter[str] = Counter()
    entry, in_hunk, source, new = None, False, None, False
    for line in out.split('\n'):
        if line.startswith('diff --git '):
            entry, in_hunk, source, new = None, False, None, False
        elif in_hunk and line[:1] == '-':
            if line[1:].strip():
                removed[line[1:].strip()] += 1
        elif in_hunk and line[:1] in ('+', '\\', ' '):
            continue
        elif line.startswith(('rename from ', 'copy from ')):
            source = _unquote(line.split(' ', 2)[2])
        elif line.startswith(('rename to ', 'copy to ')):
            entry = files.setdefault(_unquote(line.split(' ', 2)[2]), _Diffed(source=source))
        elif line.startswith('--- '):
            new = line[4:] == '/dev/null'
        elif line.startswith('+++ '):
            name = _unquote(line[4:].rstrip('\t'))   # git ends a name holding a space with a TAB
            entry = None if name == '/dev/null' else files.setdefault(name[2:], _Diffed(source=source, new=new))
        elif line.startswith('@@') and (match := re.search(r'\+(\d+)(?:,(\d+))?', line)):
            in_hunk = True
            start, count = int(match.group(1)), int(match.group(2) or 1)
            if entry is not None:
                entry.added += range(start, start + count)
    return files, removed


def worktree_changes(root: Path, base: str, paths: Sequence[str]) -> list[Change]:
    """`run`: base vs the working tree. Untracked = every line added; a line whose text the diff removed anywhere
    (each removed line once) is moved, not added."""
    testing = _testing()
    pathspec = list(paths) if sum(len(p) for p in paths) < 20000 else []   # Windows command-line limit
    out = testing._git(root, '--literal-pathspecs', '-c', 'core.quotePath=false', 'diff', '-U0', '-M', '-C',
                       '--no-color', '--no-ext-diff', '--no-textconv', '--src-prefix=a/', '--dst-prefix=b/', base,
                       '--', *pathspec)
    if out is None:
        return []
    files, removed = _parse_diff(out)
    wanted = {p for p in paths if testing_sizes.is_code(p)}
    untracked = testing._git(root, 'ls-files', '-z', '--others', '--exclude-standard')  # `wanted` narrows it
    for path in testing._nul_split(untracked or ''):
        if path in wanted and path not in files:
            files[path] = _Diffed(new=True)
    found = {path: entry for path, entry in sorted(files.items()) if path in wanted}
    bases = _blobs(root, [f'{base}:{entry.source or path}' for path, entry in found.items() if not entry.new
                          or entry.source])
    changes = []
    for path, entry in found.items():
        text = _read(root, path)
        if text is None:
            continue
        numbers = range(1, len(_normal(text).split('\n')) + 1) if entry.new and not entry.source else entry.added
        lines = _normal(text).split('\n')
        added = set()
        for number in sorted(_nonblank(text, numbers)):
            stripped = lines[number - 1].strip()
            if removed[stripped] > 0:
                removed[stripped] -= 1
            else:
                added.add(number)
        changes.append(Change(path, text, frozenset(added), bases.get(f'{base}:{entry.source or path}')))
    return changes


def _job_commits(root: Path, job: str) -> list[tuple[str, str | None]]:
    """(sha, first parent) of the commits among the last JOB_LOOKBACK_COMMITS whose subject names the job, newest
    first."""
    import testing_once  # noqa: PLC0415
    out = _testing()._git(root, 'log', f'-n{JOB_LOOKBACK_COMMITS}', '--format=%H%x00%P%x00%s', 'HEAD')
    commits = []
    for line in (out or '').split('\n'):
        sha, parents, subject = (line.split('\0') + ['', ''])[:3]
        if sha and job in testing_once.covered_jobs(subject):
            commits.append((sha, parents.split()[0] if parents.split() else None))
    return commits


def _touched(root: Path, shas: Sequence[str]) -> dict[str, tuple[str, str]]:
    """Path -> (oldest job commit touching it, its rename/copy source or itself), from ONE `git show`."""
    out = _testing()._git(root, '-c', 'core.quotePath=false', 'show', '-z', '--name-status', '-M', '-C',
                          '--format=%x01%H', *shas)
    touched: dict[str, tuple[str, str]] = {}
    for chunk in (out or '').split('\x01')[1:]:   # newest first: the last write per path is the oldest commit
        sha, _, rest = chunk.partition('\0')
        fields = rest.lstrip('\n').split('\0')
        index = 0
        while index < len(fields):
            status = fields[index].strip()
            if not status:
                index += 1
                continue
            if status[0] in 'RC' and index + 2 < len(fields):
                touched[fields[index + 2]] = (sha, fields[index + 1])
                index += 3
            else:
                if index + 1 < len(fields):
                    touched[fields[index + 1]] = (sha, fields[index + 1])
                index += 2
    return touched


def _first_name(path: str, touched: dict[str, tuple[str, str]]) -> tuple[str, str]:
    """(oldest job commit, name before it), back through the job's own renames: edits before one stay its own."""
    sha, source = touched[path]
    seen = {path}
    while source != path and source in touched and source not in seen:
        seen.add(source)
        path, (sha, source) = source, touched[source]
    return sha, source


def _blamed(root: Path, path: str, boundary: str | None, shas: set[str]) -> set[int] | None:
    """HEAD line numbers `git blame -M -C` gives to one of `shas`; lines from before the boundary go to it."""
    span = [f'{boundary}..HEAD'] if boundary else ['HEAD']
    out = _testing()._git(root, 'blame', '-M', '-C', '--porcelain', *span, '--', path)
    if out is None:
        return None
    added = set()
    for line in out.split('\n'):
        if line[:1] != '\t' and (match := re.match(r'([0-9a-f]{40,64}) \d+ (\d+)', line)) and match.group(1) in shas:
            added.add(int(match.group(2)))
    return added


def _before(sha: str, parents: dict[str, str | None], shas: set[str]) -> str | None:
    """The newest non-job first-parent ancestor of `sha`: blame's boundary. A job commit there would take every
    older line as the job's own (the job never wrote them). None = the history starts inside the job."""
    boundary = parents.get(sha)
    while boundary in shas:
        boundary = parents.get(boundary)
    return boundary


def job_changes(root: Path, job: str) -> list[Change] | None:
    """Close: the job's commits only (subject names it); the working tree is never read. None = no such commit."""
    commits = _job_commits(root, job)
    if not commits:
        return None
    parents, shas = dict(commits), {sha for sha, _ in commits}
    every = _touched(root, [sha for sha, _ in commits])
    touched = {path: _first_name(path, every) for path in every if testing_sizes.is_code(path)}
    before = {path: _before(sha, parents, shas) for path, (sha, _) in touched.items()}
    names = [f'HEAD:{path}' for path in touched]
    names += [f'{before[path]}:{source}' for path, (_, source) in touched.items() if before[path]]
    texts = _blobs(root, names)
    changes = []
    for path, (_, source) in sorted(touched.items()):
        text = texts.get(f'HEAD:{path}')
        if text is None:
            continue   # deleted at HEAD
        blamed = _blamed(root, path, before[path], shas)
        if blamed is None:
            continue
        base = texts.get(f'{before[path]}:{source}') if before[path] else None
        changes.append(Change(path, text, frozenset(_nonblank(text, sorted(blamed))), base))
    return changes


# --- flags ----------------------------------------------------------------------------------------------------------

def _share(comment: int, code: int) -> float:
    return comment / (comment + code) if comment + code else 0.0


def _status(share: float, shape: CodeShape) -> str | None:
    return 'FAIL' if share > shape.fail_share else 'WARN' if share >= shape.warn_share else None


def _functions(tree: ast.Module) -> dict[str, tuple[int, int]]:
    """Qualified name -> (first line with decorators, last line); a repeated name gets `#2`, `#3`."""
    found: dict[str, tuple[int, int]] = {}
    stack: list[tuple[ast.AST, str]] = [(tree, '')]
    while stack:
        node, prefix = stack.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = prefix + child.name
                if not isinstance(child, ast.ClassDef):
                    key, count = name, 1
                    while key in found:
                        count += 1
                        key = f'{name}#{count}'
                    start = min([child.lineno, *(d.lineno for d in child.decorator_list)])
                    found[key] = (start, child.end_lineno or child.lineno)
                stack.append((child, name + '.'))
            elif isinstance(child, (ast.stmt, ast.excepthandler)) or type(child).__name__ == 'match_case':
                stack.append((child, prefix))
    return found


def _function_flags(change: Change, parsed: _Parsed, shape: CodeShape) -> list[dict[str, Any]]:
    if parsed.tree is None or not change.added:
        return []
    base = _parse(change.path, change.base_text) if change.base_text is not None else None
    before = _functions(base.tree) if base is not None and base.tree is not None else {}
    flags = []
    for name, (start, end) in sorted(_functions(parsed.tree).items(), key=lambda item: item[1]):
        lines = end - start + 1
        was = before[name][1] - before[name][0] + 1 if name in before else 0
        own = sum(start <= n <= end for n in change.added)   # other jobs' growth since the base is not this job's
        if own and was + own > shape.function_warn and lines > was:
            flags.append({'path': change.path, 'measure': 'function', 'status': 'WARN', 'name': name,
                          'lines': lines, 'basis': was})
    return flags


@dataclass
class _Tally:
    comment: int = 0
    code: int = 0
    lines: int = 0
    comment_lines: int = 0

    def add(self, counts: dict[int, tuple[int, int]], numbers: Sequence[int] | set[int]) -> None:
        for number in numbers:
            said, code = counts[number]
            self.comment, self.code, self.lines = self.comment + said, self.code + code, self.lines + 1
            self.comment_lines += code == 0

    @property
    def share(self) -> float:
        return _share(self.comment, self.code)

    @property
    def lines_share(self) -> float:
        return self.comment_lines / self.lines if self.lines else 0.0


def _rounded(value: float) -> float:
    return round(value, 4)


def _file_flags(change: Change, counts: dict[int, tuple[int, int]], added: set[int], shape: CodeShape,
                skip: set[str]) -> list[dict[str, Any]]:
    flags = []
    if len(counts) < shape.file_floor:
        return flags
    if 'added' not in skip and len(added) >= shape.added_floor:
        tally = _Tally()
        tally.add(counts, added)
        if status := _status(tally.share, shape):
            flags.append({'path': change.path, 'measure': 'added', 'status': status,
                          'share': _rounded(tally.share), 'lines_share': _rounded(tally.lines_share)})
    if 'file' not in skip:
        tip, rest = _Tally(), _Tally()
        tip.add(counts, counts.keys())
        rest.add(counts, [n for n in counts if n not in added])
        status = _status(tip.share, shape)
        # growth alone never blames the job for a file already past that line: its added lines are `added`'s
        grew = rest.lines == 0 or (tip.share > rest.share and _status(rest.share, shape) != status)
        if status:
            flags.append({'path': change.path, 'measure': 'file', 'status': status if grew else 'STANDING',
                          'share': _rounded(tip.share), 'lines_share': _rounded(tip.lines_share), 'grew': grew,
                          'basis': _rounded(rest.share)})
    return flags


def _history_flags(change: Change, parsed: _Parsed, added: set[int], patterns: list[re.Pattern[str]]
                   ) -> list[dict[str, Any]]:
    flags = []
    for number in sorted(added):
        said = ' '.join(parsed.said.get(number, ()))
        if said and any(pattern.search(said) for pattern in patterns):
            flags.append({'path': change.path, 'measure': 'history', 'status': 'FAIL', 'line': number,
                          'text': parsed.lines[number - 1].strip()[:TEXT_SHOWN]})
    return flags


def _skipped(path: str, shape: CodeShape) -> set[str]:
    testing = _testing()
    skip = {entry.measure for entry in shape.exempt if testing.matches([entry.glob], path)}
    return set(MEASURES) if 'all' in skip else skip


def measure(changes: Sequence[Change], shape: CodeShape, checked: Sequence[str]) -> tuple[list[dict[str, Any]], int]:
    """(flags, files measured): the checked changes in a measured language."""
    wanted, patterns = set(checked), [re.compile(p) for p in shape.history]
    flags: list[dict[str, Any]] = []
    job, judged, measured = _Tally(), _Tally(), 0   # judged: Python lines only, the rough scanner never FAILs
    for change in changes:
        if change.path not in wanted or (parsed := _parse(change.path, change.text)) is None:
            continue
        measured += 1
        skip, counts = _skipped(change.path, shape), _counts(parsed)
        added = {n for n in change.added if n in counts}
        if 'added' not in skip and added:
            job.add(counts, added)
            if PurePosixPath(change.path).suffix.lower() in FAILING_SUFFIXES:
                judged.add(counts, added)
        flags += _file_flags(change, counts, added, shape, skip)
        if 'history' not in skip:
            flags += _history_flags(change, parsed, added, patterns)
        if 'function' not in skip:
            flags += _function_flags(change, parsed, shape)
    if judged.lines >= shape.added_floor and _status(judged.share, shape) == 'FAIL':
        flags.append({'path': '*', 'measure': 'added', 'status': 'FAIL', 'share': _rounded(judged.share),
                      'lines_share': _rounded(judged.lines_share)})
    elif job.lines >= shape.added_floor and _status(job.share, shape):
        flags.append({'path': '*', 'measure': 'added', 'status': 'WARN', 'share': _rounded(job.share),
                      'lines_share': _rounded(job.lines_share)})
    for flag in flags:   # rough scanner: never a FAIL
        if flag['status'] == 'FAIL' and flag['path'] != '*' \
                and PurePosixPath(flag['path']).suffix.lower() not in FAILING_SUFFIXES:
            flag['status'] = 'WARN'
    return sort_flags(flags), measured


def _tests(path: str, text: str | None) -> list[tuple[str, int]]:
    """(name, line) of the tests a test file defines: a table of cases is one. []: no test file, or a language not read
    here."""
    kind = next((pattern for name, pattern in TEST_FILES if name.search(PurePosixPath(path).name)), None)
    if kind is None or not text:
        return []
    text = _normal(text)
    return [(match['name'], text.count('\n', 0, match.start('name')) + 1) for match in kind.finditer(text)]


def new_test_flags(changes: Sequence[Change], shape: CodeShape, checked: Sequence[str]) -> list[dict[str, Any]]:
    """One WARN when the job brings more new tests than its new code files allow. New = its line is the job's own (a
    moved line is not) and its name was not in the file before; a name another changed file lost is moved; a file that
    lost as many gained none."""
    modules, files, gained = 0, [], set()
    for change in changes:
        if 'tests' in _skipped(change.path, shape):
            continue
        modules += change.base_text is None and change.path in checked and bool(change.text.strip())
        before = {name for name, _ in _tests(change.path, change.base_text)}
        found = _tests(change.path, change.text)
        own = [name for name, line in found if line in change.added and name not in before]
        names = {name for name, _ in found}
        files.append((own, before - names))
        gained |= names - before
    lost, new = Counter(name for _, gone in files for name in gone), 0
    for own, gone in files:
        fresh = 0
        for name in own:
            fresh += lost[name] == 0
            lost[name] -= lost[name] > 0  # one lost test moves to one place
        new += max(fresh - len(gone - gained), 0)
    limit = shape.new_tests * max(modules, 1)
    return [{'path': '*', 'measure': 'tests', 'status': 'WARN', 'tests': new, 'modules': modules, 'limit': limit}] \
        if new > limit else []


def flags(changes: Sequence[Change], shape: CodeShape, checked: Sequence[str]) -> list[dict[str, Any]]:
    return measure(changes, shape, checked)[0]


def _windows(text: str) -> Iterator[tuple[int, int, tuple[int, ...], str]]:
    """(first line, last line, line numbers, stripped text) of each DUPLICATE_WINDOW_LINES non-blank lines."""
    rows = [(number, line.strip()) for number, line in enumerate(_normal(text).split('\n'), 1) if line.strip()]
    for index in range(len(rows) - DUPLICATE_WINDOW_LINES + 1):
        chunk = rows[index:index + DUPLICATE_WINDOW_LINES]
        joined = '\n'.join(line for _, line in chunk)
        if len(joined) >= DUPLICATE_MIN_CHARS:
            yield chunk[0][0], chunk[-1][0], tuple(number for number, _ in chunk), joined


def duplicate_flags(changes: Sequence[Change], shape: CodeShape, checked: Sequence[str],
                    tree: Mapping[str, str]) -> list[dict[str, Any]]:
    """WARN once per run of added lines repeating a window found elsewhere in `tree` (path -> text) or the changes."""
    wanted: dict[str, list[tuple[str, int, int]]] = {}
    checked_set = set(checked)
    for change in changes:
        if change.path in checked_set and 'duplicate' not in _skipped(change.path, shape):
            for first, last, numbers, joined in _windows(change.text):
                if all(number in change.added for number in numbers):
                    wanted.setdefault(joined, []).append((change.path, first, last))
    if not wanted:
        return []
    hits: dict[tuple[str, int], tuple[int, str]] = {}   # (path, first) -> (last, other path:line)
    for path, text in {**tree, **{change.path: change.text for change in changes}}.items():
        for first, _, _, joined in _windows(text):
            for own, own_first, own_last in wanted.get(joined, ()):
                if (own, own_first) != (path, first):
                    hits.setdefault((own, own_first), (own_last, f'{path}:{first}'))
    found, reach = [], {}
    for (path, first), (last, other) in sorted(hits.items()):
        if first > reach.get(path, 0):   # a window overlapping the previous one is the same block
            found.append({'path': path, 'measure': 'duplicate', 'status': 'WARN', 'line': first, 'other': other})
        reach[path] = max(reach.get(path, 0), last)
    return found


def sort_flags(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(found, key=lambda f: (STATUS_ORDER[f['status']], f['path'] != '*', f['path'],
                                        MEASURES.index(f['measure']), f.get('line', 0)))
