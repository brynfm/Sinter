"""What a manifest or lock file asks to be installed: each entry of the new text the old one did not hold.

A file no reader here understands, or one that does not parse, is one entry as a whole: any change of it is a flag.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from typing import Callable, Iterator, NamedTuple

from sinterlib.outside_rules import ENDING


class Entry(NamedTuple):
    line: int  # 1-based
    key: str  # equal in old and new = unchanged
    text: str
    rule: str = 'dependency'


GROUPS = re.compile(r'dependenc|overrides|resolutions|packageManager', re.IGNORECASE)
ENTRY_FILES = {'main', 'module', 'browser', 'bin', 'exports', 'imports'}  # what these name is loaded as a program
JSON_KEY = re.compile(r'\s{0,200}"((?:[^"\\]|\\.){1,300})"\s{0,9}:')
TOML_SECTION = re.compile(r'\s{0,99}\[{1,2}([^\]]{1,200})\]')
TOML_KEY = re.compile(r'''\s{0,99}["']?([\w.-]{1,100})["']?\s{0,9}=(?!=)''')
TOML_WANTED = re.compile(r'dependenc|requires|sources|scripts|entry-points|plugins|build-system|index|constraint|override',
                         re.IGNORECASE)
LOCK_FIELD = re.compile(r'\s{0,9}(name|version|source|checksum)\s{0,9}=\s{0,9}(.{0,500})')
SCRIPT_BLOCK = re.compile(r'#[ \t]{0,9}///[ \t]{0,9}([\w-]{1,40})?[ \t]{0,99}$')
HASH = re.compile(r'sha\d{3}[:-][\w+/=]{1,200}')
REQUIRES = re.compile(r'Requires[\w-]{0,30}:', re.IGNORECASE)


def _json_lines(lines: list[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    for number, line in enumerate(lines, 1):
        match = JSON_KEY.match(line)
        if match:
            found.setdefault(match.group(1), number)
    return found


def _walk(value: object) -> Iterator[tuple[tuple[str, ...], object]]:
    """Every value under its path, without recursion: upstream picks the depth."""
    waiting = [((), value)]
    while waiting:
        path, found = waiting.pop()
        yield path, found
        if isinstance(found, dict):
            waiting += [((*path, str(name)), item) for name, item in found.items()]
        elif isinstance(found, list):
            waiting += [(path, item) for item in found]


def _package_json(path: str, lines: list[str]) -> Iterator[Entry]:
    data, places = json.loads('\n'.join(lines)), _json_lines(lines)
    for names, value in _walk(data):
        if not names or isinstance(value, (dict, list)):
            continue
        text, line = f'{"/".join(names)}: {value}', places.get(names[-1], 1)
        if names[0] == 'bin' or any(map(GROUPS.search, names)):  # a `bin` name can stand before a system command's
            yield Entry(line, text, text)
        # Node takes a slash or a dot part behind a file's name away.
        if names[0] in ENTRY_FILES and ENDING.search(str(value).rstrip('./')):
            yield Entry(line, f'loads {text}', text, 'dynamic-import')
    if 'node_modules/' in path and isinstance(data, dict):  # a package carried inside: its own version is a dependency's
        text = f'{data.get("name")}: {data.get("version")}'
        yield Entry(places.get('version', 1), text, text)


def _json_lock(_path: str, lines: list[str]) -> Iterator[Entry]:
    places = _json_lines(lines)
    for names, value in _walk(json.loads('\n'.join(lines))):
        if names and names[-1] and isinstance(value, dict) and value.keys() & {'version', 'resolved', 'link'}:
            what = [value.get(name) for name in ('version', 'resolved', 'integrity', 'hasInstallScript', 'link')]
            yield Entry(places.get(names[-1], 1), repr((names, what)), f'{names[-1]}: {value.get("version")}')


def _toml_lock(_path: str, lines: list[str]) -> Iterator[Entry]:
    block: dict[str, str] = {}
    hashes, start = [], 1

    def entry() -> Entry:
        return Entry(start, repr((sorted(block.items()), sorted(hashes))), f'{block["name"]}: {block.get("version", "")}')
    for number, line in enumerate(lines, 1):
        if line.startswith('[['):
            if 'name' in block:
                yield entry()
            block, hashes, start = {}, [], number
        field = LOCK_FIELD.match(line)
        if field and field.group(1) not in block:
            block[field.group(1)] = field.group(2)
        hashes += HASH.findall(line)
    if 'name' in block:
        yield entry()


def _pyproject(_path: str, lines: list[str]) -> Iterator[Entry]:
    section = key = ''
    for number, line in enumerate(lines, 1):
        bare = line.strip()
        header, field = TOML_SECTION.match(line), TOML_KEY.match(line)
        if header and not field and bare.endswith(']') and not bare.startswith(('["', "['")):
            section, key = header.group(1), ''
            continue
        if field:
            key = field.group(1)
        if bare and not bare.startswith('#') and bare not in (']', '],', '}') \
                and TOML_WANTED.search(f'{section}.{key} {line[:500]}'):
            yield Entry(number, f'{section}.{key} {bare}', bare)


def _script_block(path: str, lines: list[str]) -> Iterator[Entry]:
    """What a script asks for in its own comments (`# /// script`), read as a pyproject.toml: `uv run` installs it. A block
    ends at the last mark of its run of comment lines."""
    inside, held, waiting = [''] * len(lines), False, []
    for number, line in enumerate([*lines, '']):
        mark = SCRIPT_BLOCK.match(line) if line.startswith('#') else None
        if held and line.startswith('#') and not (mark and not mark.group(1)):
            waiting.append(number)
        elif held:
            for one in waiting:
                inside[one] = lines[one][1:]
            waiting, held = [], line.startswith('#')
        elif mark and mark.group(1):
            held, waiting = True, []
    yield from _pyproject(path, inside)


def _requirements(_path: str, lines: list[str]) -> Iterator[Entry]:
    start, parts = 1, []
    for number, line in enumerate(lines, 1):
        bare = line.strip()
        if not parts:
            start = number
        if bare and not bare.startswith('#'):
            parts.append(bare.rstrip('\\').strip())
        if parts and not bare.endswith('\\'):
            yield Entry(start, ' '.join(parts), parts[0])
            parts = []
    if parts:
        yield Entry(start, ' '.join(parts), parts[0])


def _metadata(_path: str, lines: list[str]) -> Iterator[Entry]:
    for number, line in enumerate(lines, 1):
        if REQUIRES.match(line):
            yield Entry(number, line.strip(), line.strip())


def _entry_points(_path: str, lines: list[str]) -> Iterator[Entry]:
    section = ''
    for number, line in enumerate(lines, 1):
        bare = line.strip()
        if bare.startswith('['):
            section = bare
        elif bare:
            yield Entry(number, f'{section} {bare}', f'{section} {bare}')


def _whole(_path: str, lines: list[str]) -> Iterator[Entry]:
    text = '\n'.join(lines)
    yield Entry(1, hashlib.sha256(text.encode('utf-8', 'replace')).hexdigest(), 'changed, not read entry by entry')


Reader = Callable[[str, list[str]], Iterator[Entry]]
READERS: tuple[tuple[re.Pattern, Reader], ...] = tuple((re.compile(rf'(?:^|/)(?:{name})$', re.IGNORECASE), reader) for name, reader in (
    (r'package\.json', _package_json),
    (r'npm-shrinkwrap\.json|package-lock\.json|\.package-lock\.json', _json_lock),
    (r'uv\.lock|poetry\.lock|pdm\.lock|cargo\.lock', _toml_lock),
    (r'pyproject\.toml|cargo\.toml|pipfile|uv\.toml', _pyproject),
    (r'[^/]{0,100}(?:requirements|constraints)[^/]{0,100}\.(?:txt|in)|requirements/[^/]{1,100}\.(?:txt|in)|'
     r'[^/]{1,100}\.egg-info/requires\.txt', _requirements),
    (r'metadata|pkg-info', _metadata),
    (r'entry_points\.txt', _entry_points),
    (r'yarn\.lock|pnpm-lock\.yaml|pnpm-workspace\.yaml|bun\.lock|pipfile\.lock|composer\.(?:json|lock)|gemfile(?:\.lock)?|'
     r'go\.(?:mod|sum)|environment\.ya?ml|setup\.(?:py|cfg)|deno\.(?:json|jsonc|lock)|jsr\.json|\.gitmodules', _whole)))
LOCK_FILE = re.compile(r'(?:^|/)(?:[^/]{1,100}\.lock|npm-shrinkwrap\.json|\.?package-lock\.json|pnpm-lock\.yaml)$', re.IGNORECASE)
REGISTRY = re.compile(r'https://(?:registry\.npmjs\.org|files\.pythonhosted\.org|pypi\.org)/')


def reader_of(path: str) -> Reader | None:
    return next((reader for pattern, reader in READERS if pattern.search(path)), None)


def _entries(reader: Reader, path: str, lines: list[str]) -> list[Entry]:
    try:
        return list(reader(path, lines))
    except (ValueError, RecursionError):
        return list(_whole(path, lines))


def added(path: str, old: list[str], new: list[str]) -> list[Entry]:
    """Entries of the new text beyond the old one's; `old` empty for a new file. A program may be no manifest and still
    hold some."""
    reader = reader_of(path) or _script_block
    have, found = Counter(entry.key for entry in _entries(reader, path, old) if old), []
    for entry in _entries(reader, path, new):
        if have[entry.key] > 0:
            have[entry.key] -= 1
        else:
            found.append(entry)
    return found
