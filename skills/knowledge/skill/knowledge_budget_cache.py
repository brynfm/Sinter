"""The budget cache (spec C3 "Cache"): what the last complete `budget` run on a tree priced, at its HEAD, for the
session-start line to show without pricing reads again. Part of knowledge.py.

File: `<cache_dir>/<project_key(top)>/<record_key(tree realpath)>.json`: one folder per repo, one file per tree, so a
worktree's run never overwrites the main tree's entry. JSON object:
`{"version": 1, "tree": <top realpath>, "head": <hex id>, "written": <UTC ISO time>, "items": [{"kind", "subject",
"size", "limit_name", "rule_files", "root"}, ...]}`: an Item without its `detail` (the line never shows it) and without
its `limit` (re-read from the current constant named by `limit_name`, spec: numbers at run time from constants).
Reads: only the worst of each group (reads loading the same rule-file set), all the start line uses.

Concurrency: a writer writes a temp file in the same folder (name unique per writer: pid + random, claimed by an
exclusive create) and `os.replace`s it over the entry, so a reader opens either the whole old file or the whole new
one; any failure removes the temp this writer created and leaves the entry as it was (last writer wins). A reader
treats anything it cannot trust (truncated, not JSON, wrong shape, control characters, a path leaving the tree,
another tree or HEAD, too old) as no entry; it never raises.
"""

from __future__ import annotations

import json
import os
import secrets
import stat
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

import knowledge_budget as budget
from knowledge_budget import Item, Limits, Verdict, read_group
from knowledge_links import leads_to_network
from knowledge_budget_place import Location, antigravity_data_dir, config_root, has_control, locate, project_key, \
    read_small, record_key, state_dir

VERSION = 1
ITEM_FIELDS = frozenset({'kind', 'subject', 'size', 'limit_name', 'rule_files', 'root'})
LIMIT_FIELDS = {'RULE_FILE_TOKENS': 'rule', 'READ_TOKENS': 'read', 'ALWAYS_TOKENS': 'always',
                'CLAUDE_INDEX_LINES': 'index'}  # an item's limit_name -> its Limits field
TEMP_SUFFIX = '.tmp'
# A write takes milliseconds (open, write, fsync, replace); a temp this old is a dead writer's, left when its unlink
# failed (a scanner holding the fresh file on Windows). Removing a live writer's temp only fails its replace: no harm.
TEMP_STALE_SECONDS = 3600


@dataclass(frozen=True)
class CacheEntry:
    written: datetime
    items: tuple[Item, ...]


def cache_dir(env: Mapping[str, str]) -> Path:
    """Sinter's data folder (as testing's run records: ~/.gemini/sinter in an Antigravity plugin, else
    <config root>/sinter) / CACHE_FOLDER."""
    return (antigravity_data_dir() or state_dir(config_root(env))).joinpath(*budget.CACHE_FOLDER)


def _real(top: Path) -> str:
    return os.path.realpath(top)


def _entry_path(top: Path, key: str | None, env: Mapping[str, str]) -> Path | None:
    return None if key is None else cache_dir(env) / key / f'{record_key(Path(_real(top)))}.json'


def entry_path(top: Path, env: Mapping[str, str]) -> Path | None:
    """The tree's cache file; None when the repo has no key (its `.git` unreadable or malformed)."""
    return _entry_path(top, project_key(top), env)


def _utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


def _storable(item: Item) -> bool:
    """The reader accepts it: every path in the tree, no control or unsafe character (a POSIX file name may hold
    `:`, `\\` or `\\r`). One the reader would reject would void the whole entry, so the writer leaves it out."""
    return _in_tree(item.subject) and _in_tree(item.root) and all(_in_tree(path) for path in item.rule_files)


def _kept(items: tuple[Item, ...]) -> list[Item]:
    """Every storable non-read item and the worst storable read of each group (size, then path): all the start line
    names or counts. A group whose worst member is not storable keeps its worst storable one.
    One entry per read would grow ~180 bytes per over read: past READ_BYTES_CAP at ~5,700 (rule-budget
    evidence, timings.md), and the reader would find no entry."""
    worst: dict[tuple[str, tuple[str, ...]], Item] = {}
    storable = [item for item in items if _storable(item)]
    for item in sorted((item for item in storable if item.kind == 'read'), key=lambda read: (-read.size, read.subject)):
        worst.setdefault(read_group(item), item)
    kept = set(worst.values())
    return [item for item in storable if item.kind != 'read' or item in kept]


def _encode(top: Path, head: str, items: tuple[Item, ...], now: datetime) -> bytes:
    record = {'version': VERSION, 'tree': _real(top), 'head': head, 'written': _utc(now).isoformat(),
              'items': [{'kind': item.kind, 'subject': item.subject, 'size': item.size,
                         'limit_name': item.limit_name, 'rule_files': list(item.rule_files), 'root': item.root}
                        for item in _kept(items)]}
    return json.dumps(record, ensure_ascii=True, separators=(',', ':')).encode('ascii')


def _clear_stale_temps(folder: Path, stem: str) -> None:
    """This tree's temps older than TEMP_STALE_SECONDS: a dead writer's leftovers. Other trees' files untouched."""
    cutoff = time.time() - TEMP_STALE_SECONDS
    prefix = f'.{stem}.'
    with os.scandir(folder) as entries:
        for entry in entries:
            if not (entry.name.startswith(prefix) and entry.name.endswith(TEMP_SUFFIX)):
                continue
            try:
                status = entry.stat(follow_symlinks=False)
                if stat.S_ISREG(status.st_mode) and status.st_mtime < cutoff:
                    os.unlink(entry.path)
            except OSError:
                continue


def write_entry(top: Path, verdict: Verdict, now: datetime, env: Mapping[str, str], *, location: Location) -> None:
    """The tree's entry from a complete run (`reads_complete`, nothing unpriced). `location` = locate(top) read before
    pricing: its HEAD is the one written, never re-read; HEAD or key unknown -> no write. Temp file + os.replace;
    any failure (a reader holding the file on Windows included) removes the temp this writer created and changes
    nothing else. Never raises."""
    temp: Path | None = None
    created = replaced = False
    try:
        if not verdict.reads_complete or verdict.unpriced or location.head is None:
            return
        target = _entry_path(top, location.key, env)
        if target is None:
            return
        data = _encode(top, location.head, verdict.items, now)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(f'.{target.stem}.{os.getpid()}.{secrets.token_hex(8)}{TEMP_SUFFIX}')
        descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)
        created = True  # from here the temp is this writer's own: only now may it be removed
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(descriptor, view):]
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.replace(temp, target)
        replaced = True
        _clear_stale_temps(target.parent, target.stem)
    except Exception:  # the cache is a convenience: the run's output and exit never depend on it
        return
    finally:
        if temp is not None and created and not replaced:
            try:
                os.unlink(temp)
            except OSError:
                pass


def _in_tree(value: object) -> bool:
    """A relative path that stays inside the tree: posix form, no drive, no `..`, no control characters."""
    if not isinstance(value, str) or not value or has_control(value) or '\\' in value or ':' in value:
        return False
    path = PurePosixPath(value)
    return not path.is_absolute() and '..' not in path.parts


def _number(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _item(raw: object, limit: Limits) -> Item | None:
    """The Item a cached record describes, its limit the current one for its limit_name; None when invalid."""
    if not isinstance(raw, dict) or set(raw) != ITEM_FIELDS:
        return None
    rule_files = raw['rule_files']
    if (raw['kind'] not in budget.KINDS or not _in_tree(raw['subject']) or not _number(raw['size'])
            or raw['limit_name'] not in LIMIT_FIELDS or not _in_tree(raw['root'])
            or not isinstance(rule_files, list) or not all(_in_tree(path) for path in rule_files)):
        return None
    return Item(raw['kind'], raw['subject'], raw['size'], getattr(limit, LIMIT_FIELDS[raw['limit_name']]),
                raw['limit_name'], tuple(rule_files), '', raw['root'])


def _parse(text: str, limit: Limits) -> tuple[str, str, datetime, list[Item]] | None:
    """(tree, head, written, items) of a well-formed entry; None for anything else."""
    try:
        record = json.loads(text)
    except ValueError:
        return None
    if not isinstance(record, dict) or record.get('version') != VERSION:
        return None
    tree, head, written, raw_items = (record.get(key) for key in ('tree', 'head', 'written', 'items'))
    if not isinstance(tree, str) or has_control(tree) or not isinstance(head, str) or not isinstance(written, str) \
            or not isinstance(raw_items, list):
        return None
    try:
        moment = datetime.fromisoformat(written)
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    items = [_item(raw, limit) for raw in raw_items]
    if any(item is None for item in items):
        return None
    return tree, head, moment, [item for item in items if item is not None]


def read_entry(top: Path, now: datetime, env: Mapping[str, str], *, max_days: int | None = None,
               limit: Limits | None = None) -> CacheEntry | None:
    """The tree's entry when usable (spec C3): parses whole; tree = this top's realpath; HEAD = tree_head(top) now
    (key and HEAD from one `locate`); 0 <= age < `max_days` (default CACHE_MAX_DAYS); every value valid. Each item's
    limit = `limit` (default: the constants now) for its limit_name. Items naming a rule file that no longer exists
    are dropped. Anything else -> None; never raises."""
    try:
        location = locate(top)
        target = _entry_path(top, location.key, env)
        if target is None or location.head is None:
            return None
        text = read_small(target)
        parsed = None if text is None else _parse(text, budget.limits() if limit is None else limit)
        if parsed is None:
            return None
        tree, head, written, items = parsed
        if os.path.normcase(tree) != os.path.normcase(_real(top)) or head != location.head:
            return None
        age = _utc(now) - written
        days = budget.CACHE_MAX_DAYS if max_days is None else max_days
        if age < timedelta(0) or age >= timedelta(days=days):
            return None
        named = {path: top.joinpath(*path.split('/')) for item in items for path in item.rule_files}
        gone = {path for path, place in named.items() if leads_to_network(place, top) or not os.path.lexists(place)}
        kept = tuple(item for item in items if gone.isdisjoint(item.rule_files))
        return CacheEntry(written.astimezone(timezone.utc), kept)
    except Exception:  # an entry is a convenience: any surprise reads as none
        return None
