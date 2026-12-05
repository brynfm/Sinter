"""CIDE -> Sinter repo rename (spec R1, plan j285 T1): one token map, scripts/sinter_rename_map.json, for every
tracked file's text and path. Stdlib only; deleted after landing, with its map.

    python scripts/sinter_rename.py --plan    counts per token and file, path moves, import_only violations
    python scripts/sinter_rename.py --apply   refuses a dirty tree or a violation; rewrites text, then git mv
    python scripts/sinter_rename.py --gate    what is left: content hits and tracked path names; none = clean

A hit = MATCH (word-start `cide`, any case, or one right after a \\n, \\r or \\t escape). Each hit takes the first
map token whose case-sensitive pattern matches at it (context `name`: only inside a Python identifier). Never
rewritten: excluded paths (as listed or mapped), exclude_patterns, `frozen` literals, `readers` definition lines.
"""
from __future__ import annotations

import argparse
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


class MapError(ValueError):
    """The map file is malformed or inconsistent."""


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
    texts: dict[str, str] = field(default_factory=dict, repr=False)  # file -> its new text

    @property
    def clean(self) -> bool:
        return not self.violations and not self.unmapped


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


def _definition_spans(text: str, constant: str) -> list[tuple[int, int]]:
    """The lines defining `constant` (Python/TS assignment or a quoted key), through its closing bracket."""
    name = re.escape(constant)
    pattern = re.compile(r'^[ \t]*(?:(?:export|const|let|var|readonly|static|public|private)\s+)*' + name
                         + r'(?![\w$])[ \t]*(?::[^=\n]*)?=(?!=)|^[ \t]*["\']' + name + r'["\'][ \t]*:', re.MULTILINE)
    spans = []
    for found in pattern.finditer(text):
        start = found.start()
        end = text.find('\n', start)
        end = len(text) if end < 0 else end
        while _depth(text[start:end]) > 0 and end < len(text):
            following = text.find('\n', end + 1)
            end = len(text) if following < 0 else following
        spans.append((start, end))
    return spans


def _depth(chunk: str) -> int:
    return sum(chunk.count(mark) for mark in '([{') - sum(chunk.count(mark) for mark in ')]}')


def protected_spans(text: str, rename_map: RenameMap, path: str) -> list[tuple[int, int]]:
    """Spans never rewritten nor reported: exclude_patterns, frozen literals, reader definition lines."""
    spans = [found.span() for pattern in rename_map.exclude_patterns for found in pattern.finditer(text)]
    for glob, literal in rename_map.frozen:
        if rename_map.listed(glob, path):
            spans += [(found.start(), found.end()) for found in re.finditer(re.escape(literal), text)]
    for file_entry, constant, _current in rename_map.readers:
        if rename_map.listed(file_entry, path):
            spans += _definition_spans(text, constant)
    return sorted(spans)


def _inside(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(span_start < end and start < span_end for span_start, span_end in spans)


def _name_spans(text: str) -> list[tuple[int, int]] | None:
    """Python identifier spans holding a hit; None when the text does not tokenize (no `name` tokens then)."""
    starts = [0] + [index + 1 for index, char in enumerate(text) if char == '\n']
    spans = []
    try:
        for item in tokenize.generate_tokens(io.StringIO(text).readline):
            if item.type == tokenize.NAME and MATCH.search(item.string):
                offset = starts[item.start[0] - 1] + item.start[1]
                if text[offset:offset + len(item.string)] != item.string:
                    return None
                spans.append((offset, offset + len(item.string)))
    except (tokenize.TokenError, SyntaxError, IndexError):
        return None
    return spans


def rewrite_text(text: str, rename_map: RenameMap, path: str) -> tuple[str, Counter]:
    """`text` with every hit outside protected spans replaced by its token; counts per token label."""
    counts: Counter = Counter()
    if not MATCH.search(text):
        return text, counts
    protected = protected_spans(text, rename_map, path)
    names = None
    if path.endswith('.py') and any(token.context == NAME_CONTEXT for token in rename_map.tokens):
        names = _name_spans(text)
    pieces, at = [], 0
    for hit in MATCH.finditer(text):
        start = hit.start()
        if start < at or _inside(start, start + 1, protected):
            continue
        chosen = None
        for token in rename_map.tokens:
            if token.context == NAME_CONTEXT and not (names and _inside(start, start + 1, names)):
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
        new, counts = rewrite_text(text, rename_map, name)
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
    """0 = rewritten and moved; 1 = refused, nothing written (a dirty tree, a violation, an unmapped hit)."""
    dirty = _git(root, 'status', '--porcelain', '--untracked-files=no')
    if dirty.strip():
        print(f'Refused: the tree has uncommitted changes:\n{dirty.rstrip()}', file=sys.stderr)
        return 1
    result = plan(root, rename_map)
    if not result.clean:
        print('Refused:\n' + '\n'.join(result.violations + result.unmapped), file=sys.stderr)
        return 1
    for name, text in result.texts.items():
        _write_whole(root / name, text)
    for old, new in result.moves:
        (root / new).parent.mkdir(parents=True, exist_ok=True)
        _git(root, 'mv', '--', old, new)
    for old, _new in result.moves:  # git mv leaves emptied folders behind on Windows
        folder = (root / old).parent
        while folder != root and folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
            folder = folder.parent
    print(f'Rewrote {len(result.texts)} file(s), {sum(result.tokens.values())} hit(s); moved {len(result.moves)}.')
    return 0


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
        lines_seen, lines = set(), text.split('\n')
        for start in _leftovers(text, rename_map, protected_spans(text, rename_map, name)):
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
