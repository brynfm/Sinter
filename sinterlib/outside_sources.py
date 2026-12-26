"""docs/third-party/sources.json: every outside package Sinter carries, where its pin is written and what of it ships.

The pin itself is read from its page, never stored twice; a row holds one only when no page does. `updated` is the only
way to new file text: it changes what a batch learned (seen, verdict, turn, held) and nothing else.
"""
from __future__ import annotations

import dataclasses
import fnmatch
import json
import os
import re
import threading
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Iterable

from sinterlib.config import Refusal

CARRIED = ('copy', 'pinned', 'plugin')
CHANNELS = ('git', 'release', 'npm', 'pypi', 'plugin')
VERDICTS = ('', 'pass', 'limits', 'stop')
WHOLE = '.'  # a shipped entry: everything upstream holds
CHANGEABLE = ('seen', 'verdict', 'verdict_version', 'verdict_date', 'last_turn', 'held_since', 'held_count', 'files_seen', 'places')
WHOLE_HASH = re.compile(r'[0-9a-f]{64}')
SAFE_NAME = re.compile(r'[a-z0-9][a-z0-9-]*')  # it becomes a file name in the batch folder


@dataclass(frozen=True)
class Caps:
    packet_tokens: int
    batch_tokens: int
    large_tokens: int
    min_age_days: int


@dataclass(frozen=True)
class Seen:
    version: str
    hash: str
    date: str  # git, plugin: version = hash = commit


@dataclass(frozen=True)
class Row:
    """One source. Paths: git from the repository root; plugin from the plugin's own folder; release from the archive's
    root; npm from inside `package/`. A path entry is a file, a folder or a glob whose `*` also crosses `/`."""
    name: str
    carried: str
    channel: str
    upstream: str  # git, release, plugin: the repository's URL (plugin: the marketplace's); npm, pypi: the package
    asset: str  # release only: the file's name
    pin_file: str
    pin_pattern: str  # one group = the pin
    hash_pattern: str  # one group = the hash `pin_file` prints for the pinned download; '' = none printed
    pin: str  # only where pin_file is ''
    shipped: tuple[str, ...]
    not_carried: tuple[str, ...]  # shipped files the page never copies; case counts here
    red_flag_paths: tuple[str, ...]
    with_packages: tuple[str, ...]  # npm packages whose code ships with it
    move_steps: tuple[str, ...]
    smoke: str
    held_for: str  # why no batch may take it, '' = none
    seen: tuple[Seen, ...]  # oldest first
    verdict: str
    verdict_version: str
    verdict_date: str
    last_turn: str  # the day of the last batch a reader answered for it as a large source
    held_since: str
    held_count: int
    files_seen: dict[str, str]  # read by security: path in the escaped form of a batch -> sha256 of its content
    places: dict[str, str]  # a plugin of a repository of its own: version settled -> the repository and folder it was read in


def _is_day(value: object) -> bool:
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _record(kind: type, value: object, where: str) -> dict:
    """`value` when it holds exactly the fields of `kind`."""
    names = {field.name for field in dataclasses.fields(kind)}
    if not isinstance(value, dict):
        raise Refusal(f'{where}: not an object')
    for name in sorted(names ^ value.keys()):
        raise Refusal(f'{where}: field {name} is {"missing" if name in names else "unknown"}')
    return value


def _seen(value: object, where: str) -> tuple[Seen, ...]:
    if not isinstance(value, list):
        raise Refusal(f'{where}: not a list')
    entries = [Seen(**_record(Seen, item, where)) for item in value]
    for entry in entries:
        if not (isinstance(entry.version, str) and entry.version and isinstance(entry.hash, str) and entry.hash):
            raise Refusal(f'{where}: an entry without version or hash')
        if not _is_day(entry.date):
            raise Refusal(f'{where}: {entry.date!r} is no date')
    if [entry.date for entry in entries] != sorted(entry.date for entry in entries):
        raise Refusal(f'{where}: not oldest first')
    return tuple(entries)


def _files_seen(value: object, where: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise Refusal(f'{where}: not an object')
    if not all(path and isinstance(digest, str) and WHOLE_HASH.fullmatch(digest) for path, digest in value.items()):
        raise Refusal(f'{where}: an entry without path or sha256')
    return value


def _typed(value: dict, where: str) -> dict:
    fields = {}
    for field in dataclasses.fields(Row):
        found, place = value[field.name], f'{where}: {field.name}'
        if field.name == 'seen':
            found = _seen(found, place)
        elif field.name == 'files_seen':
            found = _files_seen(found, place)
        elif field.name == 'places':
            if not isinstance(found, dict) or not all(version and isinstance(folder, str) and folder for version, folder in found.items()):
                raise Refusal(f'{place}: not versions with their folders')
        elif field.type == 'int':
            if type(found) is not int or found < 0:
                raise Refusal(f'{place}: not a whole number')
        elif field.type == 'str':
            if not isinstance(found, str):
                raise Refusal(f'{place}: not text')
        elif not isinstance(found, list) or not all(isinstance(item, str) and item for item in found):
            raise Refusal(f'{place}: not a list of texts')
        else:
            found = tuple(found)
        fields[field.name] = found
    return fields


def _row(value: object, number: int) -> Row:
    label = value.get('name') if isinstance(value, dict) else None
    where = f'sources.json: {label}' if isinstance(label, str) and label else f'sources.json: row {number}'
    row = Row(**_typed(_record(Row, value, where), where))
    for name, allowed in (('carried', CARRIED), ('channel', CHANNELS), ('verdict', VERDICTS)):
        if getattr(row, name) not in allowed:
            raise Refusal(f'{where}: {name}: {getattr(row, name)!r} is none of {", ".join(filter(None, allowed))}')
    if not SAFE_NAME.fullmatch(row.name):
        raise Refusal(f'{where}: name: only small letters, digits and hyphens')
    if not row.upstream:
        raise Refusal(f'{where}: upstream: empty')
    if row.channel in ('git', 'release', 'plugin') and not row.upstream.startswith('https://'):
        raise Refusal(f'{where}: upstream: not an https address')
    if bool(row.asset) != (row.channel == 'release'):
        raise Refusal(f'{where}: asset: a file name for a release, empty for any other channel')
    if not row.shipped:
        raise Refusal(f'{where}: shipped: empty')
    _check_pin(row, where)
    for name in ('verdict_date', 'last_turn', 'held_since'):
        if getattr(row, name) and not _is_day(getattr(row, name)):
            raise Refusal(f'{where}: {name}: {getattr(row, name)!r} is no date')
    return row


def _check_pin(row: Row, where: str) -> None:
    if not row.pin_file:
        for name in ('pin_pattern', 'hash_pattern'):
            if getattr(row, name):
                raise Refusal(f'{where}: {name}: given without a pin_file')
        return
    if row.pin:
        raise Refusal(f'{where}: pin: given beside a pin_file')
    if Path(row.pin_file).is_absolute() or '..' in Path(row.pin_file).parts:
        raise Refusal(f'{where}: pin_file: outside the repository')
    for name in ('pin_pattern', 'hash_pattern') if row.hash_pattern else ('pin_pattern',):
        try:
            groups = re.compile(getattr(row, name)).groups
        except re.error as error:
            raise Refusal(f'{where}: {name}: {error}') from None
        if groups != 1:
            raise Refusal(f'{where}: {name}: {groups} groups, not one')


def _parsed(text: str) -> tuple[dict, Caps, list[Row]]:
    try:
        data = json.loads(text)
    except ValueError as error:
        raise Refusal(f'sources.json: not JSON: {error}') from None
    if not isinstance(data, dict) or data.keys() != {'caps', 'sources'} or not isinstance(data['sources'], list):
        raise Refusal('sources.json: not an object of exactly caps and sources')
    caps = _record(Caps, data['caps'], 'sources.json: caps')
    for name, value in caps.items():
        if type(value) is not int or value < 1:
            raise Refusal(f'sources.json: caps: {name}: not a whole number above 0')
    rows = [_row(value, number) for number, value in enumerate(data['sources'], 1)]
    names = [row.name for row in rows]
    for name in names:
        if names.count(name) > 1:
            raise Refusal(f'sources.json: {name}: name: given twice')
    return data, Caps(**caps), rows


def load(path: Path) -> tuple[Caps, list[Row]]:
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as error:
        raise Refusal(f'cannot read {path}: {error}') from None
    return _parsed(text)[1:]


def pin(row: Row, root: Path) -> str:
    """The version or commit Sinter stands on; Refusal when the page holds none or two different ones."""
    if not row.pin_file:
        if not row.pin:
            raise Refusal(f'{row.name}: pin: none in the row and no page named')
        return row.pin
    return _on_page(row, root, 'pin', row.pin_pattern)


def pin_hash(row: Row, root: Path) -> str:
    """The hash the page prints for the pinned download, '' where the row names none; Refusal as `pin`."""
    return _on_page(row, root, 'hash', row.hash_pattern) if row.hash_pattern else ''


def read_rows(text: str) -> list[Row]:
    return _parsed(text)[2]


def pin_in(row: Row, text: str) -> str:
    """As `pin`, of a page's text as it stood another time."""
    return _found(row, text, 'pin', row.pin_pattern)


def _on_page(row: Row, root: Path, what: str, pattern: str) -> str:
    try:
        text = (root / row.pin_file).read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as error:
        raise Refusal(f'{row.name}: pin_file: cannot read {row.pin_file}: {error}') from None
    return _found(row, text, what, pattern)


def _found(row: Row, text: str, what: str, pattern: str) -> str:
    found = sorted({match.group(1) for match in re.finditer(pattern, text, re.MULTILINE)} - {None, ''})
    if len(found) != 1:
        raise Refusal(f'{row.name}: {what}: {row.pin_file} holds '
                      f'{f"no {what}" if not found else f"different {what}s: " + ", ".join(found)}')
    return found[0]


def seen_day(row: Row, now: datetime) -> str:
    """Today; never before the last entry's day, as the list must stay oldest first under a clock set back."""
    return max(now.date().isoformat(), row.seen[-1].date if row.seen else '')


def seen_since(seen: tuple[Seen, ...], pinned: str) -> tuple[Seen, ...]:
    """`seen` without the entries older than the pin's; whole when the pin is not among them."""
    places = [place for place, entry in enumerate(seen) if entry.version == pinned]
    return seen[places[-1]:] if places else seen


def updated(text: str, changes: dict[str, dict]) -> str:
    """The whole new file text; Refusal, and no text, for an unknown row or a field a batch may not change."""
    data = _parsed(text)[0]
    rows = {row['name']: row for row in data['sources']}
    for name, fields in changes.items():
        if name not in rows:
            raise Refusal(f'sources.json: {name}: no such row')
        for field, value in fields.items():
            if field not in CHANGEABLE:
                raise Refusal(f'sources.json: {name}: {field}: not a batch\'s to change')
            if field == 'seen':
                value = [dataclasses.asdict(entry) if isinstance(entry, Seen) else entry for entry in value]
            rows[name][field] = value
    new = json.dumps(data, indent=2, ensure_ascii=False) + '\n'
    _parsed(new)
    return new


def save(path: Path, changes: dict[str, dict]) -> None:
    """`updated` over the list as it stands now: a file beside it, then replaced."""
    text = updated(path.read_text(encoding='utf-8'), changes)
    beside = path.with_name(f'{path.name}.{os.getpid()}-{threading.get_ident()}.tmp')
    try:
        with open(beside, 'xb') as handle:
            handle.write(text.encode('utf-8'))
        os.replace(beside, path)
    finally:
        beside.unlink(missing_ok=True)


def covers(patterns: tuple[str, ...], path: str) -> bool:
    """Is `path` one of these files, inside one of these folders or matched by one of these globs? Case ignored: on
    Windows a file under another case is the same file."""
    return _covers(map(str.lower, patterns), path.lower())


def _covers(patterns: Iterable[str], path: str) -> bool:
    return any(pattern == WHOLE or path == pattern.rstrip('/') or path.startswith(pattern.rstrip('/') + '/')
               or fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def is_carried(row: Row, path: str) -> bool:
    """Whether it can reach a machine: under another case a copy on Linux takes what `not_carried` names."""
    return covers(row.shipped, path) and not _covers(row.not_carried, path)
