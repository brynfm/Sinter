"""Machine store reader (j325 S1 T5; spec D1, D2; plan R8, R21, R23): may the store be trusted, and what it holds.

`store_state` judges the folder: absent, untrusted (honour check or elevation fails: PRIV S4) or trusted.
`open_store` reads a trusted store; each file is honour-checked when first read, the root as `store` before any file
(T4 review M1: role `file` lets its parents, the root among them, grant create rights). Fail-closed table (D1, PRIV
m3): a file failing its check, unreadable, unparseable (a key twice included) or missing a key -> destination `open`,
rule `machine`, no floor (its marks count `restricted`).

Files: trust.json `{schema: 1, destinations: {identity: {level, label, fields, confirmedAt}}}` (`fields` =
`json.loads(identity_json(fields))`); privacy-rules.json `{schema: 1, rules: {level: trust}}`; privacy-floor/*.json
`{schema: 1, project, roots: [real path], marks: {pattern: level}}`, matched by `project` and `roots`, never by
file name (a project id holds `:`, which Windows file names refuse); POSIX store.json `{sudoTimestamp}` (R5).

Stdlib + `outside_hook_*` only (R21), imported as modules so seams patched on them apply. Seam: GIT."""

from __future__ import annotations

import json
import os
import subprocess
from collections import Counter
from collections.abc import Callable, Mapping
from functools import cached_property
from pathlib import Path
from typing import Any, Literal, NamedTuple

import outside_hook_honour as honour
import outside_hook_privacy as privacy

StoreState = Literal['trusted', 'absent', 'untrusted']

SCHEMA = 1
STORE_JSON = 'store.json'
TRUST_JSON = 'trust.json'
RULES_JSON = 'privacy-rules.json'
FLOOR_DIR = 'privacy-floor'
GIT_TIMEOUT_SECONDS = 5
IDENTITY_KEYS = ('harness', 'provider', 'baseUrl', 'api', 'headers', 'proxy', 'start', 'keyless', 'account')

_LEVEL: dict[str, privacy.Level] = {level: level for level in privacy.LEVELS}
_TRUST: dict[str, privacy.Trust] = {trust: trust for trust in privacy.TRUSTS}
_GIT_ERRORS = (OSError, ValueError, subprocess.SubprocessError)
# T4 review M4: elevation verdict once per process per (store root, platform): a POSIX guard call spawns no sudo each
# time. Files stay uncached: every open reads them again.
_ELEVATION: dict[tuple[str, str], str | None] = {}


class FloorRecord(NamedTuple):
    """One privacy-floor file: the project id, the real roots confirmed through the helper (R8), the pinned marks."""
    project: str
    roots: tuple[str, ...]
    marks: Mapping[str, privacy.Level]


def _git(argv: list[str]) -> str:
    """`git <argv>` output; raises on failure. No GIT_* variable passes: none may point git at another repository."""
    os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')  # Windows: a git.exe in the project never runs
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith('GIT_')}
    return subprocess.run(['git', *argv], stdin=subprocess.DEVNULL, capture_output=True, encoding='utf-8',
                          errors='replace', env=env, timeout=GIT_TIMEOUT_SECONDS, check=True).stdout


GIT: Callable[[list[str]], str] = _git


def honour_verdict(path: Path, role: Literal['store', 'file'], platform: str) -> str | None:
    """None = honoured; text = why not (outside_hook_honour, by platform)."""
    if platform == 'win32':
        return honour.windows_verdict(path, role)
    return honour.posix_verdict(path)


def store_state(root: Path, platform: str) -> tuple[StoreState, str | None]:
    """`absent` (folder not there), `untrusted` + why (folder honour or elevation fails), else `trusted`."""
    if not privacy.is_present(root):
        return 'absent', None
    why = honour_verdict(root, 'store', platform)
    if why is None:
        why = _elevation(root, platform)
    return ('trusted', None) if why is None else ('untrusted', why)


def _elevation(root: Path, platform: str) -> str | None:
    key = (os.path.normcase(str(root)), platform)
    if key not in _ELEVATION:
        store_json = None
        if platform != 'win32' and honour_verdict(root / STORE_JSON, 'file', platform) is None:
            store_json = _parsed(root / STORE_JSON)
        _ELEVATION[key] = honour.elevation_verdict(platform, store_json)
    return _ELEVATION[key]


def open_store(root: Path, platform: str) -> TrustedStore:
    return TrustedStore(root, platform)


def _parsed(path: Path) -> dict[str, Any] | None:
    """The file's JSON object; None = unparseable, as the store helper reads it (T8 review M5: a key twice at any
    depth, too deep, not UTF-8): one definition, so a file the helper resets is the one this reads fail-closed."""
    try:
        data = json.loads(path.read_bytes().decode('utf-8'), object_pairs_hook=_unique_keys)
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for key, value in pairs:
        if key in found:
            raise ValueError(f'duplicate key `{key}`')
        found[key] = value
    return found


def _schema_object(path: Path) -> dict[str, Any] | None:
    data = _parsed(path)
    schema = data.get('schema') if data is not None else None
    return data if type(schema) is int and schema == SCHEMA else None  # `true` and 1.0 are not schema 1


def fields_from_record(raw: object) -> privacy.DestinationFields | None:
    """trust.json `fields` back to DestinationFields; None when a key is missing or of the wrong type."""
    if not isinstance(raw, dict) or set(raw) not in (set(IDENTITY_KEYS), {*IDENTITY_KEYS, 'billing'}):
        return None
    billing = raw.get('billing', 'key')  # absent only: explicit null is malformed
    if not privacy.valid_billing(billing):
        return None
    text = [raw[key] for key in ('harness', 'provider', 'baseUrl', 'api')]
    headers, proxy, start, keyless, account = (raw[key] for key in IDENTITY_KEYS[4:])
    if not all(isinstance(value, str) for value in text) or not _pairs(headers) or not _pairs(proxy) or \
            not isinstance(start, list) or not all(isinstance(item, str) for item in start) or \
            not isinstance(keyless, bool) or not (account is None or isinstance(account, str)):
        return None
    return privacy.DestinationFields(
        harness=text[0], provider=text[1], base_url=text[2], api=text[3],
        headers=tuple((a, b) for a, b in headers), account=account,
        proxy=tuple((a, b) for a, b in proxy), start=tuple(start), keyless=keyless, billing=billing)


def _pairs(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, list) and len(item) == 2 and
                                           all(isinstance(part, str) for part in item) for item in value)


def _entry_trust(key: str, entry: object) -> privacy.Trust | None:
    """An entry's trust when its key is identity_of(its stored fields) (C2: a copied key counts nothing)."""
    if not isinstance(entry, dict) or set(entry) - {'level', 'label', 'fields', 'confirmedAt'}:
        return None
    level = entry.get('level')
    trust = _TRUST.get(level) if isinstance(level, str) else None
    fields = fields_from_record(entry.get('fields'))
    if trust is None or fields is None:
        return None
    try:
        return trust if privacy.identity_of(fields) == key else None
    except privacy.ResolveRefused:
        return None


def _floor_record(data: dict[str, Any] | None) -> FloorRecord | None:
    if data is None:
        return None
    project, roots, marks = data.get('project'), data.get('roots'), data.get('marks')
    if not isinstance(project, str) or not isinstance(roots, list) or not isinstance(marks, dict) or \
            not all(isinstance(root, str) for root in roots):
        return None
    pinned = tuple(root for root in roots if os.path.isabs(root))  # a relative root would resolve against the cwd
    return FloorRecord(project, pinned, {str(pattern): privacy.level_value(level) for pattern, level in marks.items()})


class TrustedStore:
    """j277 StoreView, trusted branch: each file read once per view, on first use."""

    def __init__(self, root: Path, platform: str) -> None:
        self.trusted = True
        self.reason: privacy.StoreReason | None = None
        self.root, self.platform = root, platform
        self._worktrees: dict[str, frozenset[str]] = {}

    def trust_for_fields(self, fields: privacy.DestinationFields) -> privacy.Trust:
        try:
            identity = privacy.identity_of(fields)
        except privacy.ResolveRefused:  # an unreadable URL is no confirmed destination
            return 'open'
        return self.trust_for_identity(identity)

    def trust_for_identity(self, identity: str) -> privacy.Trust:
        return self._destinations.get(identity, 'open')

    def rule_for(self, level: privacy.Level) -> privacy.Trust:
        return self._rules.get(level, 'machine')

    def floor_for_root(self, root: Path) -> privacy.Floor | None:
        """R8: the floor whose recorded roots hold `root`'s real path, or (`root` holding a `.git` file) whose
        recorded root's `git worktree list` names that path; several -> highest level per pattern. Recorded and
        listed paths are compared as written, never resolved: a link planted at one borrows nothing. A listed
        worktree raises only (Ruling T5 I1, interim): git's list rests on user-writable `.git/worktrees/*/gitdir`."""
        if not self._floors:
            return None
        real = self._key(os.path.realpath(root))
        matched = [record for record in self._floors if real in {self._key(path) for path in record.roots}]
        listed = not matched and os.path.isfile(os.path.join(root, '.git'))
        if listed:
            matched = [record for record in self._floors if any(real in self._worktrees_of(path)
                                                                for path in record.roots)]
        if not matched:
            return None
        marks: dict[str, privacy.Level] = {}
        for record in matched:
            for pattern, level in record.marks.items():
                marks[pattern] = max(marks.get(pattern, level), level, key=privacy.level_rank)
        if listed:  # the patterns still cover the worktree's files; none lowers them
            marks = {pattern: 'restricted' for pattern in marks}
        return privacy.Floor(marks)

    def floor_by_identity(self, project_id: str) -> FloorRecord | None:
        """The floor recorded for `project_id`: for the re-point offer only, never a level (R8)."""
        return next((record for record in self._floors if record.project == project_id), None)

    def floor_records(self) -> list[FloorRecord]:
        """Every floor record (j325 T9: guard paths, the pinned-root lookup of the floor verbs); never a level."""
        return list(self._floors)

    def files(self) -> dict[str, bytes]:
        """Store files the helper reads, present, honoured and readable, by their change-file name (`trust.json`,
        `privacy-floor/<name>.json`) -> bytes (j325 T10: `old` values, resets); never a level."""
        if self._root_verdict is not None:
            return {}
        names = [TRUST_JSON, RULES_JSON]
        folder = self.root / FLOOR_DIR
        if privacy.is_present(folder) and honour_verdict(folder, 'file', self.platform) is None:
            try:
                names += sorted(f'{FLOOR_DIR}/{entry.name}' for entry in os.scandir(folder)
                                if entry.name.endswith('.json'))
            except OSError:
                pass
        found: dict[str, bytes] = {}
        for name in names:
            path = self.root / name
            if privacy.is_present(path) and honour_verdict(path, 'file', self.platform) is None:
                try:
                    found[name] = path.read_bytes()
                except OSError:
                    continue
        return found

    def _key(self, path: str) -> str:
        normal = os.path.normpath(path)
        return normal.casefold() if self.platform == 'win32' else normal

    def _worktrees_of(self, pinned: str) -> frozenset[str]:
        if pinned not in self._worktrees:
            try:
                listing = GIT(['-C', pinned, 'worktree', 'list', '--porcelain'])
            except _GIT_ERRORS:
                listing = ''
            self._worktrees[pinned] = frozenset(self._key(line[len('worktree '):]) for line in listing.splitlines()
                                                if line.startswith('worktree '))
        return self._worktrees[pinned]

    @cached_property
    def _root_verdict(self) -> str | None:
        return honour_verdict(self.root, 'store', self.platform)

    def _read(self, path: Path) -> dict[str, Any] | None:
        """A store file's object: root honoured (`store`), the file honoured (`file`), parsed, schema 1."""
        if self._root_verdict is not None or honour_verdict(path, 'file', self.platform) is not None:
            return None
        return _schema_object(path)

    @cached_property
    def _destinations(self) -> dict[str, privacy.Trust]:
        data = self._read(self.root / TRUST_JSON)
        entries = data.get('destinations') if data is not None else None
        if not isinstance(entries, dict):
            return {}
        found = {key: _entry_trust(key, entry) for key, entry in entries.items()}
        return {key: trust for key, trust in found.items() if trust is not None}

    @cached_property
    def _rules(self) -> dict[privacy.Level, privacy.Trust]:
        data = self._read(self.root / RULES_JSON)
        rules = data.get('rules') if data is not None else None
        found: dict[privacy.Level, privacy.Trust] = {}
        for name, value in (rules.items() if isinstance(rules, dict) else ()):
            level, trust = _LEVEL.get(name), _TRUST.get(value) if isinstance(value, str) else None
            if level is not None and trust is not None:
                found[level] = trust
        return found

    @cached_property
    def _floors(self) -> list[FloorRecord]:
        folder = self.root / FLOOR_DIR
        if self._root_verdict is not None or honour_verdict(folder, 'file', self.platform) is not None:
            return []
        try:
            names = sorted(entry.name for entry in os.scandir(folder) if entry.name.endswith('.json'))
        except OSError:
            return []
        records = [record for record in (_floor_record(self._read(folder / name)) for name in names)
                   if record is not None]
        counts = Counter(record.project for record in records)  # T8 writes one per project; two: none counts (review M4)
        return [record for record in records if counts[record.project] == 1]
