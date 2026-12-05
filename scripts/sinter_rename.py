"""CIDE -> Sinter repo rename (spec R1, plan j285 T1): one token map, scripts/sinter_rename_map.json, for every
tracked file's text and path. Stdlib only; deleted after landing, with its map.

    python scripts/sinter_rename.py --plan    counts per token and file, path moves, violations, unreadable files
    python scripts/sinter_rename.py --apply   refuses a dirty tree or a violation; rewrites text, then git mv;
                                              stopped part-way (exit 2) -> prints the reset that puts it back
    python scripts/sinter_rename.py --gate    what is left: content hits and tracked path names; none = clean

A hit = MATCH (word-start `cide`, any case, or one right after a \\n, \\r or \\t escape). Each hit takes the first
map token whose case-sensitive pattern matches at it (context `name`: only inside a Python identifier). Never
rewritten: excluded paths (as listed or mapped), exclude_patterns, `frozen` literals, `readers` definition lines.
Python 3.12+ (MIN_PYTHON): tokenize places names inside f-strings only from 3.12.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize
from collections import Counter
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

MATCH = re.compile(r'(?:(?<![A-Za-z])|(?<=\\[nrt]))cide', re.IGNORECASE)
ANY_HIT = re.compile(r'cide', re.IGNORECASE)  # the gate's wider net: mid-word hits not in `noise` count too
ESCAPE_BEFORE = re.compile(r'\\[nrt]$')
IMPORT_ONLY_TOKEN = 'cidelib'  # the one token an import_only file may change
UNMAPPED = '?'  # Counter label: a hit no token matched (an unlisted case such as cIDE)
NAME_CONTEXT = 'name'
REQUIRED_KEYS = ('tokens', 'paths', 'exclude_paths', 'exclude_patterns', 'frozen', 'readers', 'noise', 'import_only',
                 'env_convenience', 'state_sites')
OPTIONAL_KEYS = ('about', 'include_paths')
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MAP = 'scripts/sinter_rename_map.json'
MIN_PYTHON = (3, 12)  # tokenize gives names inside f-strings from 3.12: the `name` token's context
OPEN_BRACKETS, CLOSE_BRACKETS = ('(', '[', '{'), (')', ']', '}')
REGEX_AFTER = frozenset('(,=:[!&|?{};+-*%<>~^')  # C-family: a `/` after one of these opens a regex literal
REGEX_AFTER_WORDS = frozenset({'return', 'typeof', 'case', 'do', 'else', 'in', 'of', 'void', 'yield', 'await',
                               'delete', 'throw', 'new'})


class MapError(ValueError):
    """The map file is malformed or inconsistent."""


class UnreadableFile(ValueError):
    """A file whose hits cannot be placed safely: Python that does not tokenize where a `name` token or a reader
    needs it, or a reader definition that never closes (it would shield the rest of the file)."""


@dataclass(frozen=True)
class Token:
    pattern: str
    replacement: str
    context: str = ''  # NAME_CONTEXT: only inside a Python identifier (bare `CIDE = 1`)
    regex: re.Pattern = field(default=None, compare=False, repr=False)

    @property
    def label(self) -> str:
        return f'{self.pattern} [{self.context}]' if self.context else self.pattern


@dataclass
class RenameMap:
    tokens: list[Token]
    paths: dict[str, str]
    exclude_paths: list[str]
    include_paths: list[str]
    exclude_patterns: list[re.Pattern]
    frozen: list[tuple[str, str]]
    readers: list[tuple[str, str, str | None]]
    noise: list[str]
    import_only: list[str]
    env_convenience: list
    state_sites: list
    folders: dict[str, str] = field(default_factory=dict)  # old folder -> new, from `paths`

    def map_path(self, path: str) -> str:
        """`path` after the rename: a listed path, else the deepest renamed folder above it; globs pass through."""
        if path in self.paths:
            return self.paths[path]
        trail = '/' if path.endswith('/') else ''
        parts = path.rstrip('/').split('/')
        for size in range(len(parts), 0, -1):
            head = '/'.join(parts[:size])
            if head in self.folders:
                return '/'.join([self.folders[head], *parts[size:]]) + trail
        return path

    def listed(self, entry_path: str, file_path: str) -> bool:
        """`file_path` is `entry_path` (exact, `folder/` prefix or glob) as listed or as mapped (plan I8)."""
        return _entry_matches(entry_path, file_path) or _entry_matches(self.map_path(entry_path), file_path)

    def excluded(self, file_path: str) -> bool:
        if any(self.listed(entry, file_path) for entry in self.include_paths):
            return False
        return any(self.listed(entry, file_path) for entry in self.exclude_paths)

    def import_only_file(self, file_path: str) -> bool:
        return any(self.listed(entry, file_path) for entry in self.import_only)


@dataclass
class PlanResult:
    tokens: Counter = field(default_factory=Counter)  # token label -> hits rewritten, all files
    files: dict[str, Counter] = field(default_factory=dict)  # file -> token label -> hits (files that change)
    moves: list[tuple[str, str]] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)  # import_only files a non-cidelib token changes; collisions
    unmapped: list[str] = field(default_factory=list)  # file: hits no token matched
    unreadable: list[str] = field(default_factory=list)  # UnreadableFile messages
    texts: dict[str, str] = field(default_factory=dict, repr=False)  # file -> its new text

    @property
    def clean(self) -> bool:
        return not self.violations and not self.unmapped and not self.unreadable


def _entry_matches(entry: str, path: str) -> bool:
    if entry.endswith('/'):
        return path.startswith(entry) or fnmatchcase(path, entry + '*')
    if any(mark in entry for mark in '*?['):
        return fnmatchcase(path, entry)
    return path == entry


def _folders(paths: dict[str, str]) -> dict[str, str]:
    folders: dict[str, str] = {}
    for old, new in paths.items():
        old_parts, new_parts = old.split('/'), new.split('/')
        if len(old_parts) != len(new_parts):
            raise MapError(f'paths: {old} -> {new} changes the folder depth')
        for size in range(1, len(old_parts)):
            old_head, new_head = '/'.join(old_parts[:size]), '/'.join(new_parts[:size])
            if old_head != new_head and folders.setdefault(old_head, new_head) != new_head:
                raise MapError(f'paths: folder {old_head} maps to both {folders[old_head]} and {new_head}')
    return folders


def load_map(path: Path | str) -> RenameMap:
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    missing = [key for key in REQUIRED_KEYS if key not in data]
    unknown = [key for key in data if key not in REQUIRED_KEYS + OPTIONAL_KEYS]
    if missing or unknown:
        raise MapError(f'map keys: missing {missing}, unknown {unknown}')
    tokens = []
    for entry in data['tokens']:
        if not (2 <= len(entry) <= 3) or (len(entry) == 3 and entry[2] != NAME_CONTEXT):
            raise MapError(f'tokens: {entry!r} is not [pattern, replacement] or [pattern, replacement, "name"]')
        tokens.append(Token(entry[0], entry[1], entry[2] if len(entry) == 3 else '', re.compile(entry[0])))
    paths: dict[str, str] = {}
    for old, new in data['paths']:
        if old in paths:
            raise MapError(f'paths: {old} listed twice')
        paths[old] = new
    readers = [(entry[0], entry[1], entry[2] if len(entry) > 2 else None) for entry in data['readers']]
    return RenameMap(tokens=tokens, paths=paths, exclude_paths=list(data['exclude_paths']),
                     include_paths=list(data.get('include_paths', [])),
                     exclude_patterns=[re.compile(pattern) for pattern in data['exclude_patterns']],
                     frozen=[(glob, literal) for glob, literal in data['frozen']], readers=readers,
                     noise=list(data['noise']), import_only=list(data['import_only']),
                     env_convenience=list(data['env_convenience']), state_sites=list(data['state_sites']),
                     folders=_folders(paths))


def _definition_pattern(constant: str) -> re.Pattern:
    """A line defining `constant`: a Python/TS assignment or a quoted key."""
    name = re.escape(constant)
    return re.compile(r'^[ \t]*(?:(?:export|const|let|var|readonly|static|public|private)\s+)*' + name
                      + r'(?![\w$])[ \t]*(?::[^=\n]*)?=(?!=)|^[ \t]*["\']' + name + r'["\'][ \t]*:', re.MULTILINE)


def _python_tokens(text: str, path: str) -> list[tuple[int, tokenize.TokenInfo]]:
    """Each token with its offset in `text`. UnreadableFile when the text does not tokenize: never a silent guess."""
    starts = [0] + [found.end() for found in re.finditer('\n', text)]
    found = []
    try:
        for item in tokenize.generate_tokens(io.StringIO(text).readline):
            row, column = item.start
            found.append((starts[row - 1] + column if row <= len(starts) else len(text), item))
    except (tokenize.TokenError, SyntaxError) as error:
        raise UnreadableFile(f'{path}: Python that does not tokenize ({error})') from error
    return found


def _python_definition_end(tokens: list[tuple[int, tokenize.TokenInfo]], start: int, size: int) -> int | None:
    """The first line end after `start` with the bracket depth back to zero or below (strings and comments are
    tokens of their own, so their brackets never count); None = never closes."""
    depth = 0
    for offset, item in tokens:
        if offset < start:
            continue
        if item.type == tokenize.OP and item.string in OPEN_BRACKETS:
            depth += 1
        elif item.type == tokenize.OP and item.string in CLOSE_BRACKETS:
            depth -= 1
        elif item.type in (tokenize.NL, tokenize.NEWLINE) and depth <= 0:
            return min(offset, size)
        elif item.type == tokenize.ENDMARKER:
            return size if depth <= 0 else None
    return None


def _quoted_end(text: str, index: int) -> int:
    """Past the '...' or "..." string opening at `index`; a line end closes it too (C-family strings never span
    lines unescaped)."""
    quote, index = text[index], index + 1
    while index < len(text):
        char = text[index]
        if char == '\\':
            index += 2
        elif char == quote:
            return index + 1
        elif char == '\n':
            return index
        else:
            index += 1
    return len(text)


def _template_text_end(text: str, index: int) -> int:
    """Inside a template literal: the index of its closing backtick or of its next `${`; -1 = never closes."""
    while index < len(text):
        if text[index] == '\\':
            index += 2
        elif text[index] == '`' or text.startswith('${', index):
            return index
        else:
            index += 1
    return -1


def _regex_may_start(text: str, start: int, index: int) -> bool:
    """A `/` at `index` opens a regex literal (else it divides): nothing before it on the definition, an operator or
    opening mark, or a keyword such as `return`."""
    before = text[start:index].rstrip()
    if not before or before[-1] in REGEX_AFTER:
        return True
    word = re.search(r'[A-Za-z_$][\w$]*$', before)
    return bool(word) and word.group() in REGEX_AFTER_WORDS


def _regex_end(text: str, index: int) -> int:
    """Past the regex literal opening at `index` and its flags; a line end closes it too."""
    index, in_class = index + 1, False
    while index < len(text):
        char = text[index]
        if char == '\\':
            index += 2
            continue
        if char == '\n':
            return index
        if in_class:
            in_class = char != ']'
        elif char == '[':
            in_class = True
        elif char == '/':
            index += 1
            while index < len(text) and text[index].isalnum():
                index += 1
            return index
        index += 1
    return len(text)


def _code_definition_end(text: str, start: int) -> int | None:
    """C-family text (TS, JS, JSON): the first line end after `start` with the bracket depth back to zero or below;
    brackets inside strings, template text, comments and regex literals never count. None = never closes."""
    depth, templates, index = 0, [], start  # templates: the depth at each open `${`
    while index < len(text):
        char = text[index]
        if char == '`' or (char == '}' and templates and depth == templates[-1]):
            if char == '}':
                templates.pop()
            index = _template_text_end(text, index + 1)
            if index < 0:
                return None
            if text.startswith('${', index):
                templates.append(depth)
                index += 2
            else:
                index += 1
            continue
        if char == '\n' and depth <= 0 and not templates:
            return index
        if char in '\'"':
            index = _quoted_end(text, index)
            continue
        if text.startswith('//', index):
            newline = text.find('\n', index)
            index = len(text) if newline < 0 else newline
            continue
        if text.startswith('/*', index):
            close = text.find('*/', index + 2)
            if close < 0:
                return None
            index = close + 2
            continue
        if char == '/' and _regex_may_start(text, start, index):
            index = _regex_end(text, index)
            continue
        if char in OPEN_BRACKETS:
            depth += 1
        elif char in CLOSE_BRACKETS:
            depth -= 1
        index += 1
    return len(text) if depth <= 0 and not templates else None


def _reader_spans(text: str, constants: list[str], path: str) -> list[tuple[int, int]]:
    """The lines defining each reader constant, through the line where its brackets close (Python: by tokenize;
    else a C-family scan). UnreadableFile for a definition that never closes: it would shield the rest of the file
    from rewrite and gate."""
    starts = [(constant, found.start()) for constant in constants
              for found in _definition_pattern(constant).finditer(text)]
    if not starts:
        return []
    tokens = _python_tokens(text, path) if path.endswith('.py') else None
    spans = []
    for constant, start in starts:
        if tokens is None:
            end = _code_definition_end(text, start)
        else:
            end = _python_definition_end(tokens, start, len(text))
        if end is None:
            line = text.count('\n', 0, start) + 1
            raise UnreadableFile(f'{path}:{line}: reader {constant}: its definition never closes (it would shield '
                                 'the rest of the file)')
        spans.append((start, end))
    return spans


def protected_spans(text: str, rename_map: RenameMap, path: str) -> list[tuple[int, int]]:
    """Spans never rewritten nor reported: exclude_patterns, frozen literals, reader definition lines."""
    spans = [found.span() for pattern in rename_map.exclude_patterns for found in pattern.finditer(text)]
    for glob, literal in rename_map.frozen:
        if rename_map.listed(glob, path):
            spans += [(found.start(), found.end()) for found in re.finditer(re.escape(literal), text)]
    constants = [constant for file_entry, constant, _current in rename_map.readers
                 if rename_map.listed(file_entry, path)]
    if constants:
        spans += _reader_spans(text, constants, path)
    return sorted(spans)


def _inside(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(span_start < end and start < span_end for span_start, span_end in spans)


def _name_spans(text: str, rename_map: RenameMap, path: str,
                protected: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Python identifier spans holding a hit, where some unprotected hit could take a `name` token. UnreadableFile
    when such a file does not tokenize: never a silent fall back to the prose token."""
    name_tokens = [token for token in rename_map.tokens if token.context == NAME_CONTEXT]
    if not path.endswith('.py') or not name_tokens:
        return []
    if not any(token.regex.match(text, hit.start()) for hit in MATCH.finditer(text)
               if not _inside(hit.start(), hit.start() + 1, protected) for token in name_tokens):
        return []
    spans = []
    for offset, item in _python_tokens(text, path):
        if item.type == tokenize.NAME and MATCH.search(item.string):
            if text[offset:offset + len(item.string)] != item.string:
                raise UnreadableFile(f'{path}: tokenize positions do not match the text (line endings?)')
            spans.append((offset, offset + len(item.string)))
    return spans


def rewrite_text(text: str, rename_map: RenameMap, path: str) -> tuple[str, Counter]:
    """`text` with every hit outside protected spans replaced by its token; counts per token label. Raises
    UnreadableFile (see there)."""
    counts: Counter = Counter()
    if not MATCH.search(text):
        return text, counts
    protected = protected_spans(text, rename_map, path)
    names = _name_spans(text, rename_map, path, protected)
    pieces, at = [], 0
    for hit in MATCH.finditer(text):
        start = hit.start()
        if start < at or _inside(start, start + 1, protected):
            continue
        chosen = None
        for token in rename_map.tokens:
            if token.context == NAME_CONTEXT and not _inside(start, start + 1, names):
                continue
            found = token.regex.match(text, start)
            if found and found.end() > start:
                chosen = (token, found.end())
                break
        if chosen is None:
            counts[UNMAPPED] += 1
            continue
        token, end = chosen
        if _inside(start, end, protected):
            continue
        pieces += [text[at:start], token.replacement]
        at = end
        counts[token.label] += 1
    pieces.append(text[at:])
    return ''.join(pieces), counts


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, encoding='utf-8')
    if done.returncode:
        raise RuntimeError(f'git {" ".join(args)}: {done.stderr.strip()}')
    return done.stdout


def tracked(root: Path) -> list[str]:
    return [name for name in _git(root, 'ls-files', '-z').split('\0') if name]


def read_text(root: Path, name: str) -> str | None:
    """A tracked file's text, or None: missing, a link, binary (NUL) or not UTF-8. Newlines kept as they are."""
    path = root / name
    if path.is_symlink() or not path.is_file():
        return None
    data = path.read_bytes()
    if b'\0' in data:
        return None
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return None


def plan(root: Path, rename_map: RenameMap) -> PlanResult:
    result = PlanResult()
    files = tracked(root)
    present = set(files)
    for name in files:
        target = rename_map.map_path(name)
        if target != name:
            result.moves.append((name, target))
            if target in present or (root / target).exists():
                result.violations.append(f'{name}: its new path {target} exists')
        if rename_map.excluded(name):
            continue
        text = read_text(root, name)
        if text is None:
            continue
        try:
            new, counts = rewrite_text(text, rename_map, name)
        except UnreadableFile as error:
            result.unreadable.append(str(error))
            continue
        if counts.get(UNMAPPED):
            result.unmapped.append(f'{name}: {counts.pop(UNMAPPED)} hit(s) no token matches')
        if new == text:
            continue
        result.files[name], result.texts[name] = counts, new
        result.tokens.update(counts)
        if rename_map.import_only_file(name):
            other = {label: count for label, count in counts.items() if label != IMPORT_ONLY_TOKEN}
            if other:
                listing = ', '.join(f'{label} x{count}' for label, count in sorted(other.items()))
                result.violations.append(f'{name}: import_only, would change {listing}')
    return result


def _write_whole(path: Path, text: str) -> None:
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.', suffix='.tmp')
    try:
        with os.fdopen(handle, 'wb') as out:
            out.write(text.encode('utf-8'))
        shutil.copymode(path, temporary)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def apply(root: Path, rename_map: RenameMap) -> int:
    """0 = rewritten and moved; 1 = refused, nothing written (a dirty tree, a violation, an unmapped hit, an
    unreadable file); 2 = stopped part-way: stderr says what was done and names the reset that puts it back."""
    dirty = _git(root, 'status', '--porcelain', '--untracked-files=no')
    if dirty.strip():
        print(f'Refused: the tree has uncommitted changes:\n{dirty.rstrip()}', file=sys.stderr)
        return 1
    result = plan(root, rename_map)
    if not result.clean:
        print('Refused:\n' + '\n'.join(result.violations + result.unmapped + result.unreadable), file=sys.stderr)
        return 1
    head = _git(root, 'rev-parse', 'HEAD').strip()  # the tree is clean: HEAD is the state to go back to
    written = moved = 0
    try:
        for name, text in result.texts.items():
            _write_whole(root / name, text)
            written += 1
        for old, new in result.moves:
            (root / new).parent.mkdir(parents=True, exist_ok=True)
            _git(root, 'mv', '--', old, new)
            moved += 1
    except Exception as error:  # a file in use, a git mv error: a half-rewritten tree must say how to undo it
        print(f'Stopped part-way: {error}\n'
              f'Done: {written} of {len(result.texts)} file(s) rewritten, {moved} of {len(result.moves)} path(s) moved.\n'
              f'Put the tree back (not run): git -C "{root.as_posix()}" reset --hard {head}', file=sys.stderr)
        return 2
    left = _clear_old_folders(root, rename_map, result.moves)
    print(f'Rewrote {len(result.texts)} file(s), {sum(result.tokens.values())} hit(s); moved {len(result.moves)}.')
    if left:
        print('Old folders still there (untracked files in them): ' + ', '.join(left))
    return 0


def _clear_old_folders(root: Path, rename_map: RenameMap, moves: list[tuple[str, str]]) -> list[str]:
    """After the moves: drops ignored __pycache__ folders under each renamed folder (a folder left holding only those
    still imports, as an empty namespace package), then every emptied folder. Returns renamed folders still there."""
    kept = tracked(root)
    for folder in rename_map.folders:
        path = root / folder
        if not path.is_dir():
            continue
        for cache in list(path.rglob('__pycache__')):
            inside = cache.relative_to(root).as_posix() + '/'
            if cache.is_dir() and not any(name.startswith(inside) for name in kept):
                shutil.rmtree(cache, ignore_errors=True)
        for current, _folders, _files in os.walk(path, topdown=False):
            with contextlib.suppress(OSError):  # not empty: kept
                Path(current).rmdir()
    for old, _new in moves:  # git mv leaves emptied folders behind on Windows
        folder = (root / old).parent
        while folder != root and folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
            folder = folder.parent
    return sorted(folder for folder in rename_map.folders if (root / folder).exists())


def _noise(text: str, start: int, patterns: list[str]) -> bool:
    """The letters around a mid-word hit (an escape's letter not counted) match a `noise` pattern."""
    left = start
    while left > 0 and text[left - 1].isascii() and text[left - 1].isalpha():
        if ESCAPE_BEFORE.search(text[max(0, left - 2):left]):
            break
        left -= 1
    right = start + 4
    while right < len(text) and text[right].isascii() and text[right].isalpha():
        right += 1
    word = text[left:right].lower()
    return any(fnmatchcase(word, pattern.lower()) for pattern in patterns)


def _leftovers(text: str, rename_map: RenameMap, protected: list[tuple[int, int]]) -> list[int]:
    found = []
    for hit in ANY_HIT.finditer(text):
        if _inside(hit.start(), hit.end(), protected):
            continue
        if not MATCH.match(text, hit.start()) and _noise(text, hit.start(), rename_map.noise):
            continue
        found.append(hit.start())
    return found


def gate(root: Path, rename_map: RenameMap) -> list[str]:
    """What is left outside exclusions, noise, frozen literals and reader lines: `path: <name>` for a tracked path
    name, `<file>:<line>: <text>` for content. Empty = clean."""
    findings = []
    for name in tracked(root):
        if rename_map.excluded(name):
            continue
        if _leftovers(name, rename_map, []):
            findings.append(f'path: {name}')
        text = read_text(root, name)
        if text is None:
            continue
        try:
            protected = protected_spans(text, rename_map, name)
        except UnreadableFile as error:
            findings.append(str(error))
            continue
        lines_seen, lines = set(), text.split('\n')
        for start in _leftovers(text, rename_map, protected):
            line = text.count('\n', 0, start) + 1
            if line not in lines_seen:
                lines_seen.add(line)
                findings.append(f'{name}:{line}: {lines[line - 1].strip()[:160]}')
    return findings


def _print_plan(result: PlanResult, verbose: bool) -> None:
    hits = sum(result.tokens.values())
    print(f'Files to rewrite: {len(result.files)}; hits: {hits}; path moves: {len(result.moves)}.')
    for label, count in result.tokens.most_common():
        print(f'  {label}: {count}')
    if verbose:
        for name, counts in sorted(result.files.items()):
            print(f'  {name}: ' + ', '.join(f'{label} x{count}' for label, count in counts.most_common()))
        for old, new in result.moves:
            print(f'  move {old} -> {new}')
    print('import_only violations: ' + ('none' if not result.violations else ''))
    for line in result.violations:
        print(f'  {line}')
    print('unmapped hits: ' + ('none' if not result.unmapped else ''))
    for line in result.unmapped:
        print(f'  {line}')
    print('unreadable files: ' + ('none' if not result.unreadable else ''))
    for line in result.unreadable:
        print(f'  {line}')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='CIDE -> Sinter rename by one token map.')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--plan', action='store_true')
    mode.add_argument('--apply', action='store_true')
    mode.add_argument('--gate', action='store_true')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--map', type=Path, default=None, help=f'default: <root>/{DEFAULT_MAP}')
    parser.add_argument('--verbose', action='store_true', help='--plan: every file and move')
    args = parser.parse_args(argv)
    if sys.version_info < MIN_PYTHON:
        print(f'Needs Python {".".join(map(str, MIN_PYTHON))} or later (tokenize places names inside f-strings from '
              f'3.12); this is {sys.version.split()[0]}.', file=sys.stderr)
        return 2
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='backslashreplace')
    rename_map = load_map(args.map or args.root / DEFAULT_MAP)
    if args.apply:
        return apply(args.root, rename_map)
    if args.gate:
        findings = gate(args.root, rename_map)
        print('\n'.join(findings) if findings else 'Gate: clean.')
        return 1 if findings else 0
    result = plan(args.root, rename_map)
    _print_plan(result, args.verbose)
    return 0 if result.clean else 1


if __name__ == '__main__':
    sys.exit(main())
