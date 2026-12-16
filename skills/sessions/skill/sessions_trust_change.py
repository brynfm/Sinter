"""Store change file, console text, helper choice, elevated launch (j325 S1 T6; spec D1 helper; plan R7, R8, R19, S8).

The unelevated side of every store change: builds the change file the elevated helper applies, renders the lines its
console prints, picks the helper (R19) and launches it elevated (seam ELEVATE). The helpers (store/helper.ps1 T7,
store/helper.py T8) import nothing from here: each mirrors the rules below; tests/data/store_changes holds the vectors
(valid/: exit 0, files match expected/ by matches_expected; stale/: exit 3, expected/ == before/; bad/: exit 2,
reason.txt = text the ValueError holds).

Change file `{schema: 'sinter-store-change/1', changes: [...]}`, UTF-8 JSON; a key twice in one object -> refused
(load_json; PS 5.1 ConvertFrom-Json refuses it, json.loads keeps the last). Each change `{kind, ...}`, keys exact:
- trust {identity, label, fields, canonical, old, new}: canonical = identity_json text; sha256(canonical) == identity,
  fields == parsed canonical (spec D1 key check; type-exact; a key twice refused); old trust | null, new trust.
  Pi key billing keeps its original fields. Only Pi plan billing adds the literal billing member "plan".
- trust-remove {identity, label, fields, canonical, old}: same checks; old trust.
- rule {level, old, new}: old trust | null, new trust.
- floor {project, root, path, old, new}: level | null each, not both null (old null = unconfirmed, new null = unmark).
  `root` = one of the project's roots after this batch (exact text): the batch's `floor-root` new when it holds one
  (else ValueError `changes[i].root`), else the floor record's `roots` (no record, or root not listed -> exit 3).
- floor-root {project, old, new}: old [root] | null, new [root] non-empty (R8 re-point); a root (exact text) in
  two floor-roots' new -> refused (one folder, one project).
- reset {file, oldSha256}: an unparseable store file replaced, its entries lost.
- helper-update {oldSha256, newSha256, text}: oldSha256 hex | null (no helper); newSha256 == sha256(text as UTF-8).
`old` = what the store holds now (null = absent); any other value at apply -> exit 3. One change per target.
Floor files: `privacy-floor/<project, ':' -> '-'>.json` when new. expected/ trust.json `confirmedAt` "*" = a present
UTC ISO-8601 time string (CONFIRMED_AT); absent, null or another type never matches.

Rules: text (label, path, root, every string in fields) = Unicode minus categories Cc, Cf, Zl, Zp, Co, Cs. Label:
runs of Zs collapsed to one space, ends stripped, 1-60 UTF-16 units. Path: a mark pattern, 1-260 UTF-16 units, `/`
only, no empty, `.` or `..` name, no drive (`X:`). Root: absolute (`/`, `X:\\`, `X:/`, `\\\\`), no `..` name, 1-4096
UTF-16 units. Every string in fields: at most 2048 UTF-16 units. Project: `git:` + 40 or 64 hex, or `marker:` + 32
hex. Hashes: 64 lowercase hex. Helper text: the text rule plus LF, TAB, CR before LF. Over a cap -> refused, never cut.

Console (render_lines): summary, then each change in display_order as `[n/N] <effect>: <subject>` plus indented detail
lines. Free text (label, path, root, every string in fields) in double quotes: a UTF-16 unit outside 0x21-0x7E, `"`,
or `\\` before `u` printed `\\uXXXX` (lowercase hex), but a space between two non-space units kept; so `""` = empty and
a bare `(none)`, `(unconfirmed)`, `(unmarked)`, `(no record)` = absent. Enums, hashes, project ids, store file names
bare. Helper text lines (`    | `) unquoted, spaces kept, the same escapes otherwise."""

from __future__ import annotations

import base64
import hashlib
import json
import ntpath
import os
import re
import subprocess
import sys
import unicodedata
import uuid
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any, Literal

import outside_hook_honour as honour
import outside_hook_privacy as privacy
import outside_hook_store as store_reader

Change = dict[str, Any]
HelperChoice = tuple[Literal['store', 'kit'], Path]

SCHEMA = 'sinter-store-change/1'
KEYS: dict[str, tuple[str, ...]] = {
    'trust': ('identity', 'label', 'fields', 'canonical', 'old', 'new'),
    'trust-remove': ('identity', 'label', 'fields', 'canonical', 'old'),
    'rule': ('level', 'old', 'new'),
    'floor': ('project', 'root', 'path', 'old', 'new'),
    'floor-root': ('project', 'old', 'new'),
    'reset': ('file', 'oldSha256'),
    'helper-update': ('oldSha256', 'newSha256', 'text'),
}
REFUSED_CATEGORIES = frozenset({'Cc', 'Cf', 'Zl', 'Zp', 'Co', 'Cs'})
LABEL_MOST = 60  # UTF-16 units, as PowerShell counts them
PATH_MOST = 260
ROOT_MOST = 4096
FIELD_MOST = 2048
CONFIRMED_AT = re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?(?:Z|\+00:00)')
HEX64 = re.compile(r'[0-9a-f]{64}')
PROJECT_ID = re.compile(r'git:(?:[0-9a-f]{40}|[0-9a-f]{64})|marker:[0-9a-f]{32}')
ABSOLUTE = re.compile(r'/|[A-Za-z]:[\\/]|\\\\')
DRIVE = re.compile(r'[A-Za-z]:')
STORE_SCHEMA = store_reader.SCHEMA  # the store files' own (helper.py STORE_SCHEMA)
STORE_FILE = re.compile(r'trust\.json|privacy-rules\.json|privacy-floor/[A-Za-z0-9_-][A-Za-z0-9._-]*\.json')
PS_PARAMETER = re.compile(r'-[A-Za-z][A-Za-z0-9]*')
PS_QUOTES = ("'", '\u2018', '\u2019', '\u201a', '\u201b')  # PowerShell ends a single-quoted string at any of them

LOWERS, RAISES, SAME, RESET, HELPER = 'lowers protection', 'raises protection', 'no level change', 'reset', \
    'helper update'
SUDO = honour.SUDO
INTERPRETERS = {'linux': '/usr/bin/python3',  # macOS: the CLT one; its /usr/bin/python3 shim is never used
                'darwin': '/Library/Developer/CommandLineTools/usr/bin/python3'}
PATHEXT = '.COM;.EXE;.BAT;.CMD;.VBS;.VBE;.JS;.JSE;.WSF;.WSH;.MSC'  # the Windows default; never the caller's
POSIX_PATH = '/usr/bin:/bin'
EXIT_APPLIED, EXIT_DECLINED, EXIT_INVALID, EXIT_STALE = 0, 1, 2, 3


# --- validation -------------------------------------------------------------------------------------------------------

def load_json(text: str) -> object:
    """JSON with each key once per object; a key twice -> ValueError naming it (PS 5.1 refuses it too)."""
    return json.loads(text, object_pairs_hook=_unique_keys)


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for key, value in pairs:
        if key in found:
            raise ValueError(f'duplicate key `{key}`')
        found[key] = value
    return found


def shaped(name: str, raw: bytes) -> dict[str, Any] | None:
    """A store file's object in the shape the helper edits (= helper.py `_parse_store`, AST parity test, T10 review
    M3); None = unparseable: `store setup` resets it (m18)."""
    try:
        data = load_json(raw.decode('utf-8'))
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or type(data.get('schema')) is not int or data['schema'] != STORE_SCHEMA:
        return None
    if name == store_reader.TRUST_JSON:
        good = isinstance(data.get('destinations'), dict)
    elif name == store_reader.RULES_JSON:
        good = isinstance(data.get('rules'), dict)
    else:
        roots = data.get('roots')
        good = isinstance(data.get('project'), str) and isinstance(data.get('marks'), dict) and \
            isinstance(roots, list) and all(isinstance(root, str) for root in roots)
    return data if good else None


def validate_change(data: object) -> list[Change]:
    """The changes of a change file, labels normalized; ValueError names the field (`changes[2].label`)."""
    if not isinstance(data, dict) or set(data) != {'schema', 'changes'}:
        raise ValueError('change file: an object with exactly `schema` and `changes`')
    if data['schema'] != SCHEMA:
        raise ValueError(f'schema: not {SCHEMA}')
    changes = data['changes']
    if not isinstance(changes, list) or not changes:
        raise ValueError('changes: a non-empty list')
    checked = [_change(raw, f'changes[{index}]') for index, raw in enumerate(changes)]
    seen: set[tuple[str, ...]] = set()
    repointed = {change['project']: change['new'] for change in checked if change['kind'] == 'floor-root'}
    pinned: dict[str, str] = {}
    for index, change in enumerate(checked):
        target = _target(change)
        if target in seen:
            raise ValueError(f'changes[{index}]: a second change to the same entry')
        seen.add(target)
        if change['kind'] == 'floor-root' and any(pinned.setdefault(root, change['project']) != change['project']
                                                  for root in change['new']):
            raise ValueError(f'changes[{index}].new: a root another floor-root in this batch pins')
        if change['kind'] == 'floor' and change['root'] not in repointed.get(change['project'], [change['root']]):
            raise ValueError(f"changes[{index}].root: not one of the project's roots after this batch's floor-root")
    return checked


def _change(raw: object, where: str) -> Change:
    if not isinstance(raw, dict) or raw.get('kind') not in KEYS:
        raise ValueError(f'{where}.kind: one of {", ".join(KEYS)}')
    kind = raw['kind']
    wrong = sorted(set(raw) ^ {'kind', *KEYS[kind]})
    if wrong:
        raise ValueError(f'{where}.{wrong[0]}: {"unknown" if wrong[0] in raw else "missing"} key for {kind}')
    change: Change = {'kind': kind}
    if kind in ('trust', 'trust-remove'):
        change.update(_destination(raw, where))
        change['old'] = _enum(raw['old'], privacy.TRUSTS, f'{where}.old', none=kind == 'trust')
        if kind == 'trust':
            change['new'] = _enum(raw['new'], privacy.TRUSTS, f'{where}.new')
    elif kind == 'rule':
        change['level'] = _enum(raw['level'], privacy.LEVELS, f'{where}.level')
        change['old'] = _enum(raw['old'], privacy.TRUSTS, f'{where}.old', none=True)
        change['new'] = _enum(raw['new'], privacy.TRUSTS, f'{where}.new')
    elif kind == 'floor':
        change.update(project=_project(raw['project'], f'{where}.project'), root=_root(raw['root'], f'{where}.root'),
                      path=_path(raw['path'], f'{where}.path'),
                      old=_enum(raw['old'], privacy.LEVELS, f'{where}.old', none=True),
                      new=_enum(raw['new'], privacy.LEVELS, f'{where}.new', none=True))
        if change['old'] is None and change['new'] is None:
            raise ValueError(f'{where}.new: old and new both null change nothing')
    elif kind == 'floor-root':
        change['project'] = _project(raw['project'], f'{where}.project')
        change['old'] = None if raw['old'] is None else _roots(raw['old'], f'{where}.old', empty=True)
        change['new'] = _roots(raw['new'], f'{where}.new', empty=False)
    elif kind == 'reset':
        change['file'] = _store_file(raw['file'], f'{where}.file')
        change['oldSha256'] = _hex(raw['oldSha256'], f'{where}.oldSha256')
    else:
        change['oldSha256'] = None if raw['oldSha256'] is None else _hex(raw['oldSha256'], f'{where}.oldSha256')
        change['newSha256'] = _hex(raw['newSha256'], f'{where}.newSha256')
        change['text'] = _helper_text(raw['text'], f'{where}.text')
        if _sha256(change['text'].encode('utf-8')) != change['newSha256']:
            raise ValueError(f'{where}.newSha256: not the sha256 of text')
    return change


def _destination(raw: dict[str, Any], where: str) -> Change:
    identity = _hex(raw['identity'], f'{where}.identity')
    canonical = raw['canonical']
    if not isinstance(canonical, str):
        raise ValueError(f'{where}.canonical: text')
    if _sha256(canonical.encode('utf-8')) != identity:
        raise ValueError(f'{where}.identity: not the sha256 of canonical')
    try:
        parsed = load_json(canonical)
    except ValueError:
        raise ValueError(f'{where}.canonical: not JSON with each key once') from None
    fields = _fields(raw['fields'], f'{where}.fields')
    if _exact(parsed) != _exact(fields):
        raise ValueError(f'{where}.fields: not the parsed canonical')
    if canonical != json.dumps(fields, sort_keys=True, separators=(',', ':'), ensure_ascii=True):
        raise ValueError(f'{where}.canonical: not the canonical encoding of fields')
    return {'identity': identity, 'label': _label(raw['label'], f'{where}.label'), 'fields': fields,
            'canonical': canonical}


def _fields(raw: object, where: str) -> dict[str, Any]:
    required = set(store_reader.IDENTITY_KEYS)
    if not isinstance(raw, dict) or set(raw) not in (required, required | {'billing'}):
        raise ValueError(f'{where}: an object with exactly {", ".join(store_reader.IDENTITY_KEYS)}')
    for key in ('harness', 'provider', 'baseUrl', 'api'):
        _text(raw[key], f'{where}.{key}', most=FIELD_MOST)
    if 'billing' in raw:
        # This schema is copied into the standalone store helper. It cannot import the Pi client.
        if raw['harness'] != 'pi' or raw['provider'] not in ('openai', 'openai-codex') or raw['billing'] != 'plan':
            raise ValueError(f'{where}.billing: only a Pi plan uses the explicit value plan')
    for key in ('headers', 'proxy'):
        pairs = raw[key]
        if not isinstance(pairs, list) or not all(isinstance(pair, list) and len(pair) == 2 for pair in pairs):
            raise ValueError(f'{where}.{key}: a list of [name, value] pairs')
        for index, pair in enumerate(pairs):
            for part in pair:
                _text(part, f'{where}.{key}[{index}]', most=FIELD_MOST)
    if not isinstance(raw['start'], list):
        raise ValueError(f'{where}.start: a list of arguments')
    for index, argument in enumerate(raw['start']):
        _text(argument, f'{where}.start[{index}]', most=FIELD_MOST)
    if not isinstance(raw['keyless'], bool):
        raise ValueError(f'{where}.keyless: true or false')
    if raw['account'] is not None:
        _text(raw['account'], f'{where}.account', most=FIELD_MOST)
    return raw


def _exact(value: object) -> str:
    """Type-exact JSON form: `1` and `true` differ, as they do in the hashed text."""
    return json.dumps(value, sort_keys=True, ensure_ascii=True)


def _text(value: object, where: str, empty: bool = True, most: int | None = None) -> str:
    if not isinstance(value, str):
        raise ValueError(f'{where}: text')
    if not empty and not value:
        raise ValueError(f'{where}: empty')
    if most is not None and _units(value) > most:
        raise ValueError(f'{where}: longer than {most} characters')
    for character in value:
        category = unicodedata.category(character)
        if category in REFUSED_CATEGORIES:
            raise ValueError(f'{where}: character U+{ord(character):04X} ({category}) is not allowed')
    return value


def _units(text: str) -> int:
    return len(text.encode('utf-16-le', 'surrogatepass')) // 2


def _label(value: object, where: str) -> str:
    text = _text(value, where)
    collapsed = re.sub(' +', ' ', ''.join(' ' if unicodedata.category(c) == 'Zs' else c for c in text)).strip(' ')
    if not collapsed:
        raise ValueError(f'{where}: empty')
    if _units(collapsed) > LABEL_MOST:
        raise ValueError(f'{where}: longer than {LABEL_MOST} characters')
    return collapsed


def _path(value: object, where: str) -> str:
    text = _text(value, where, empty=False)
    names = text.strip('/').split('/')
    if _units(text) > PATH_MOST:
        raise ValueError(f'{where}: longer than {PATH_MOST} characters')
    if '\\' in text or DRIVE.match(text) or any(name in ('', '.', '..') for name in names):
        raise ValueError(f'{where}: a root-relative mark pattern (`/` only, no empty, `.` or `..` name, no drive)')
    return text


def _root(value: object, where: str) -> str:
    text = _text(value, where, empty=False, most=ROOT_MOST)
    if not ABSOLUTE.match(text) or '..' in re.split(r'[\\/]', text):
        raise ValueError(f'{where}: an absolute path without a `..` name')
    return text


def _roots(value: object, where: str, empty: bool) -> list[str]:
    if not isinstance(value, list) or (not value and not empty):
        raise ValueError(f'{where}: a {"" if empty else "non-empty "}list of roots')
    roots = [_root(item, f'{where}[{index}]') for index, item in enumerate(value)]
    if len(set(roots)) != len(roots):
        raise ValueError(f'{where}: a root twice')
    return roots


def _project(value: object, where: str) -> str:
    if not isinstance(value, str) or not PROJECT_ID.fullmatch(value):
        raise ValueError(f'{where}: `git:` + 40 or 64 hex, or `marker:` + 32 hex')
    return value


def _store_file(value: object, where: str) -> str:
    if not isinstance(value, str) or not STORE_FILE.fullmatch(value):
        raise ValueError(f'{where}: trust.json, privacy-rules.json or privacy-floor/<name>.json')
    return value


def _hex(value: object, where: str) -> str:
    if not isinstance(value, str) or not HEX64.fullmatch(value):
        raise ValueError(f'{where}: 64 lowercase hex')
    return value


def _enum(value: object, allowed: Sequence[str], where: str, none: bool = False) -> str | None:
    if value is None and none:
        return None
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f'{where}: one of {", ".join(allowed)}{" or null" if none else ""}')
    return value


def _helper_text(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f'{where}: text')
    for line in value.split('\n'):
        body = line[:-1] if line.endswith('\r') else line
        _text(body.replace('\t', ' '), where)
    return value


def _target(change: Change) -> tuple[str, ...]:
    kind = change['kind']
    if kind in ('trust', 'trust-remove'):
        return 'destination', change['identity']
    if kind == 'rule':
        return 'rule', change['level']
    if kind == 'floor':
        return 'floor', change['project'], change['path']
    if kind == 'floor-root':
        return 'floor-root', change['project']
    return (kind, change['file']) if kind == 'reset' else (kind,)


def trust_change(fields: privacy.DestinationFields, label: str, old: privacy.Trust | None,
                 new: privacy.Trust | None) -> Change:
    """A `trust` change (new None -> `trust-remove`) carrying the canonical text identity_of hashes and its parse."""
    canonical = privacy.identity_json(fields)
    change: Change = {'kind': 'trust' if new is not None else 'trust-remove', 'identity': _sha256(canonical.encode()),
                      'label': label, 'fields': json.loads(canonical), 'canonical': canonical, 'old': old}
    if new is not None:
        change['new'] = new
    return change


# --- order and console ------------------------------------------------------------------------------------------------

def effect(change: Change) -> str:
    """What the change does to protection: LOWERS, RAISES, SAME, RESET or HELPER. Absent = the fail-closed value:
    trust `open`, rule `machine`, floor `restricted` (an unconfirmed mark counts `restricted`)."""
    kind = change['kind']
    if kind == 'reset':
        return RESET
    if kind == 'helper-update':
        return HELPER
    if kind == 'floor-root' or (kind == 'floor' and change['new'] is None):
        return LOWERS
    if kind == 'floor':
        step = privacy.level_rank(change['old'] or 'restricted') - privacy.level_rank(change['new'])
    elif kind == 'rule':
        step = privacy.trust_rank(change['old'] or 'machine') - privacy.trust_rank(change['new'])
    else:  # a trust raise lets more go out; `trust-remove` = new `open`
        step = privacy.trust_rank(change.get('new', 'open')) - privacy.trust_rank(change['old'] or 'open')
    return LOWERS if step > 0 else RAISES if step < 0 else SAME


def _group(change: Change) -> int:
    kind, lowers = change['kind'], effect(change) == LOWERS
    if kind == 'helper-update':
        return 0
    if lowers and kind in ('trust', 'rule'):
        return 1 if kind == 'trust' else 2
    if kind == 'floor-root':
        return 4
    if kind == 'floor' and lowers:
        if change['new'] is None:
            return 5
        return 3 if change['old'] is not None else 6
    return 7


def display_order(changes: Iterable[Change]) -> list[Change]:
    """S8: helper update; trust raises, rule lowers, floor lowers, `floor-root`, unmarks, confirmations below
    `restricted`; then the rest. Stable: file order within a group."""
    return sorted(changes, key=_group)


def shown(text: str) -> str:
    """Free text on the console, in double quotes, one-to-one: `"`, `\\` before `u` and every UTF-16 unit outside
    0x21-0x7E as `\\uXXXX`, but a space between two non-spaces kept (padding cannot fake a line)."""
    units = _utf16(text)
    out = []
    for index, unit in enumerate(units):
        if unit == 0x20:
            keep = 0 < index < len(units) - 1 and units[index - 1] != 0x20 and units[index + 1] != 0x20
        else:
            keep = unit != 0x22 and _plain(units, index)
        out.append(chr(unit) if keep else f'\\u{unit:04x}')
    return '"' + ''.join(out) + '"'


def _code(line: str) -> str:
    units = _utf16(line)
    return ''.join(chr(unit) if unit == 0x20 or _plain(units, index) else f'\\u{unit:04x}'
                   for index, unit in enumerate(units))


def _plain(units: list[int], index: int) -> bool:
    """Printed as is: 0x21-0x7E, but a `\\` before `u` (so every `\\u` on the console starts an escape)."""
    unit = units[index]
    return 0x21 <= unit <= 0x7E and not (unit == 0x5C and units[index + 1:index + 2] == [0x75])


def _utf16(text: str) -> list[int]:
    data = text.encode('utf-16-le', 'surrogatepass')
    return [int.from_bytes(data[index:index + 2], 'little') for index in range(0, len(data), 2)]


def render_lines(changes: Sequence[Change]) -> list[str]:
    """The console text both helpers print before typed `yes`: a summary, then every change in display order."""
    ordered = display_order(changes)
    effects = [effect(change) for change in ordered]
    lines = [f'Store changes: {len(ordered)}. Lower protection: {effects.count(LOWERS)}. '
             f'Raise protection: {effects.count(RAISES)}. Resets: {effects.count(RESET)}.']
    for number, (change, kind_effect) in enumerate(zip(ordered, effects), start=1):
        head, details = _describe(change)
        lines.append(f'[{number}/{len(ordered)}] {kind_effect}: {head}')
        lines.extend(f'    {detail}' for detail in details)
    return lines


def _describe(change: Change) -> tuple[str, list[str]]:
    kind = change['kind']
    if kind == 'trust':
        return (f'trust {shown(change["label"])}: {change["old"] or "(none)"} -> {change["new"]}',
                _identity_lines(change))
    if kind == 'trust-remove':
        return f'trust removed {shown(change["label"])}: {change["old"]} -> (none)', _identity_lines(change)
    if kind == 'rule':
        return f'rule for {change["level"]} data: {change["old"] or "(none)"} -> {change["new"]}', []
    if kind == 'floor':
        return (f'floor {shown(change["path"])}: {change["old"] or "(unconfirmed)"} -> '
                f'{change["new"] or "(unmarked)"}',
                [f'project: {change["project"]}', f'root: {shown(change["root"])}'])
    if kind == 'floor-root':
        old = ['old root: (no record)'] if change['old'] is None else _listed('old root', change['old'])
        return 'floor roots', [f'project: {change["project"]}', *old, *_listed('new root', change['new'])]
    if kind == 'reset':
        return (f'{change["file"]} is unparseable; replaced, its entries are lost',
                [f'old sha256: {change["oldSha256"]}'])
    text_lines = change['text'].split('\n')
    if text_lines[-1] == '':
        text_lines.pop()
    return (f'sha256 {change["oldSha256"] or "(none)"} -> {change["newSha256"]}',
            [f'| {_code(line.removesuffix(chr(13)))}' if line.removesuffix(chr(13)) else '|' for line in text_lines])


def _identity_lines(change: Change) -> list[str]:
    fields = change['fields']
    account = '(none)' if fields['account'] is None else shown(fields['account'])
    billing = [f'billing: {shown(fields.get("billing", "key"))}'] if fields['harness'] == 'pi' else []
    return [f'identity: {change["identity"]}', f'harness: {shown(fields["harness"])}',
            f'provider: {shown(fields["provider"])}', f'URL: {shown(fields["baseUrl"])}',
            f'API kind: {shown(fields["api"])}',
            *_listed('header', [f'{shown(name)}={shown(value)}' for name, value in fields['headers']], escaped=True),
            *_listed('proxy', [f'{shown(scheme)}={shown(url)}' for scheme, url in fields['proxy']], escaped=True),
            *_listed('start argv', fields['start']),
            f'keyless: {"yes" if fields["keyless"] else "no"}', f'account: {account}', *billing]


def _listed(name: str, values: Sequence[str], escaped: bool = False) -> list[str]:
    if not values:
        return [f'{name}: (none)']
    return [f'{name}: {value if escaped else shown(value)}' for value in values]


# --- change file ------------------------------------------------------------------------------------------------------

def write_change_file(changes: Sequence[Change], folder: Path) -> tuple[Path, str]:
    """Validated changes, in display order, to a new file in `folder` (ASCII JSON); its path and the sha256 of the
    bytes written (the elevated command line carries it: C2)."""
    ordered = display_order(validate_change({'schema': SCHEMA, 'changes': list(changes)}))
    data = (json.dumps({'schema': SCHEMA, 'changes': ordered}, ensure_ascii=True, indent=1) + '\n').encode('ascii')
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'store-change-{uuid.uuid4().hex}.json'
    with open(path, 'xb') as handle:  # a new name: never another batch's file
        handle.write(data)
    return path, _sha256(data)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def matches_expected(expected: object, actual: object) -> bool:
    """A parsed store file against its vector's expected/ form (T7/T8 tests): equal and type-exact, but `confirmedAt`
    "*" matches only a present CONFIRMED_AT string (absent, null or another type fails)."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and set(expected) == set(actual) and all(
            isinstance(actual[key], str) and CONFIRMED_AT.fullmatch(actual[key]) is not None
            if key == 'confirmedAt' and expected[key] == '*' else matches_expected(expected[key], actual[key])
            for key in expected)
    if isinstance(expected, list):
        return isinstance(actual, list) and len(expected) == len(actual) and all(map(matches_expected, expected,
                                                                                     actual))
    return _exact(expected) == _exact(actual)


# --- helper choice (R19) ----------------------------------------------------------------------------------------------

def helper_name(platform: str) -> str:
    return 'helper.ps1' if platform == 'win32' else 'helper.py'


# Kit without helper.ps1: install records a null hash, so "publish, install, then store setup" would loop.
HELPER_ABSENT = 'the Windows store helper is not built yet'
HELPER_NOT_BUILT = f'{HELPER_ABSENT}: marks stay restricted meanwhile; nothing to run'


def helper_not_built(kit_helper: Path, platform: str, release_hash: str | None = None) -> bool:
    """Windows and the kit ships no helper.ps1: no verb can make or change a store there. A recorded release hash
    means install saw one: a missing file then is an unreadable kit, not an unbuilt helper."""
    return platform == 'win32' and release_hash is None and not kit_helper.exists()


def recorded_helper_hash(installed: Path, platform: str) -> str | None:
    """installed.json `storeHelper` {"helper.ps1": hex | null, "helper.py": hex | null} (F6), this platform's entry;
    None when null, missing or unreadable (R19 then refuses the kit helper)."""
    try:
        data = json.loads(installed.read_bytes().decode('utf-8'))
    except (OSError, ValueError):
        return None
    hashes = data.get('storeHelper') if isinstance(data, dict) else None
    value = hashes.get(helper_name(platform)) if isinstance(hashes, dict) else None
    return value if isinstance(value, str) and HEX64.fullmatch(value) else None


def choose_helper(store: Path, kit_helper: Path, release_hash: str | None, platform: str) -> HelperChoice:
    """R19: the store's helper when the folder and helper pass the honour check and `helper.sha256` matches its
    bytes; else (no folder, helper missing, failing or mismatched) the kit helper, only at the release hash. A
    present folder failing the honour check is refused, never adopted."""
    name = helper_name(platform)
    if privacy.is_present(store):
        why = store_reader.honour_verdict(store, 'store', platform)
        if why is not None:
            raise ValueError(f'store folder {store} fails the honour check ({why}): nothing is adopted; an '
                             f'administrator removes the folder, then `sessions.py store setup`')
        if _store_helper_matches(store, name, platform):
            return 'store', store / name
    if helper_not_built(kit_helper, platform, release_hash):
        raise ValueError(HELPER_NOT_BUILT)
    return 'kit', _released_kit(kit_helper, release_hash, name)


def _store_helper_matches(store: Path, name: str, platform: str) -> bool:
    helper, recorded = store / name, store / 'helper.sha256'
    for path in (helper, recorded):
        if not privacy.is_present(path) or store_reader.honour_verdict(path, 'file', platform) is not None:
            return False
    try:
        return _sha256(helper.read_bytes()) == recorded.read_text(encoding='ascii').strip()
    except (OSError, ValueError):
        return False


def _released_kit(kit_helper: Path, release_hash: str | None, name: str) -> Path:
    if release_hash is None:
        raise ValueError(f'no release hash recorded for {name}: publish, install, then store setup')
    try:
        actual = _sha256(kit_helper.read_bytes())
    except OSError as error:
        raise ValueError(f'kit helper {kit_helper} unreadable ({type(error).__name__})') from None
    if actual != release_hash:
        raise ValueError(f'kit helper {kit_helper}: sha256 is not the recorded release hash; install the release')
    return kit_helper


# --- kit bootstrap (R19; N1, N2) --------------------------------------------------------------------------------------

def kit_bootstrap(kit_helper: Path, release_hash: str, platform: str, helper_args: Sequence[str] = ()) -> str:
    """The elevated process's first code: reads the kit file once into one buffer; its sha256 != release hash -> exit
    2, nothing run; else runs that buffer in this process, handing it over as the helper's self text. Windows
    (`-EncodedCommand` payload): `helper_args` written in (PowerShell 5.1 takes no argument after -EncodedCommand:
    probe 2026-12-12), parameter names bare, values quoted; a helper ending without `exit` -> 2. POSIX (`python3 -I -c`
    source): the helper's arguments follow on the command line; SELF_TEXT = the buffer's bytes."""
    release = _hex(release_hash, 'release hash')
    if platform == 'win32':
        passed = ' '.join(arg if PS_PARAMETER.fullmatch(arg) else _ps_quoted(arg) for arg in helper_args)
        return '\n'.join((
            f'try {{ $b = [IO.File]::ReadAllBytes({_ps_quoted(str(kit_helper))}) }}'
            " catch { [Console]::Error.WriteLine('kit helper unreadable: nothing run'); exit 2 }",
            "$h = [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($b))"
            ".Replace('-', '').ToLowerInvariant()",
            f"if ($h -cne '{release}') {{ [Console]::Error.WriteLine('kit helper sha256 is not the release hash: "
            "nothing run'); exit 2 }",
            '$t = [Text.Encoding]::UTF8.GetString($b)',
            f'try {{ & ([scriptblock]::Create($t)) -SelfText $t {passed} }}'
            ' catch { [Console]::Error.WriteLine("helper failed: $_"); exit 2 }',
            'exit 2'))
    return '\n'.join((
        'import hashlib, sys',
        f'KIT = {ascii(str(kit_helper))}',
        'try:',
        "    with open(KIT, 'rb') as handle:",
        '        buffer = handle.read()',
        'except OSError:',
        "    sys.stderr.write('kit helper unreadable: nothing run\\n')",
        '    sys.exit(2)',
        f"if hashlib.sha256(buffer).hexdigest() != '{release}':",
        "    sys.stderr.write('kit helper sha256 is not the release hash: nothing run\\n')",
        '    sys.exit(2)',
        'sys.argv[:] = [KIT, *sys.argv[2:]]',
        'try:',
        "    exec(compile(buffer, 'helper.py', 'exec'), {'__name__': '__main__', 'SELF_TEXT': buffer})",
        'except Exception as error:',  # a crash is exit 2, never 1 (= declined); SystemExit passes through
        "    sys.stderr.write(f'helper failed: {type(error).__name__}: {error}\\n')",
        '    sys.exit(2)',
        'sys.exit(2)'))


def _ps_quoted(text: str) -> str:
    for quote in PS_QUOTES:
        text = text.replace(quote, quote * 2)
    return f"'{text}'"


# --- launch -----------------------------------------------------------------------------------------------------------

def _system_folders() -> tuple[str, str]:
    """(Windows folder, system folder) from GetWindowsDirectoryW / GetSystemDirectoryW: never from env (I2)."""
    if sys.platform != 'win32':
        raise OSError('the Windows folders exist only on Windows')
    import ctypes
    kernel32: Any = getattr(ctypes, 'windll').kernel32
    found = []
    for call in (kernel32.GetWindowsDirectoryW, kernel32.GetSystemDirectoryW):
        buffer = ctypes.create_unicode_buffer(32768)
        if not call(buffer, len(buffer)):
            raise OSError('Windows folder unreadable')
        found.append(buffer.value)
    return found[0], found[1]


SYSTEM_FOLDERS: Callable[[], tuple[str, str]] = _system_folders


def elevation_env(platform: str = sys.platform) -> dict[str, str]:
    """The elevated helper's whole environment (I2; R3-I1, P-I2): an allowlist from the OS, nothing of the caller's."""
    if platform != 'win32':
        return {'PATH': POSIX_PATH}  # sudo resets the rest itself
    windows, system = SYSTEM_FOLDERS()
    return {'SystemRoot': windows, 'windir': windows, 'ComSpec': ntpath.join(system, 'cmd.exe'), 'PATHEXT': PATHEXT,
            'PATH': system}


# A child with the clean env asks for elevation (ShellExecuteExW `runas`), so the helper inherits that env, not ours.
_RUNAS_SOURCE = '''import ctypes, subprocess, sys
from ctypes import wintypes
class Info(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('fMask', ctypes.c_ulong), ('hwnd', wintypes.HWND),
                ('lpVerb', wintypes.LPCWSTR), ('lpFile', wintypes.LPCWSTR), ('lpParameters', wintypes.LPCWSTR),
                ('lpDirectory', wintypes.LPCWSTR), ('nShow', ctypes.c_int), ('hInstApp', wintypes.HINSTANCE),
                ('lpIDList', ctypes.c_void_p), ('lpClass', wintypes.LPCWSTR), ('hkeyClass', wintypes.HKEY),
                ('dwHotKey', wintypes.DWORD), ('hIcon', wintypes.HANDLE), ('hProcess', wintypes.HANDLE)]
shell32, kernel32 = ctypes.WinDLL('shell32', use_last_error=True), ctypes.WinDLL('kernel32', use_last_error=True)
shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(Info)]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
info = Info(cbSize=ctypes.sizeof(Info), fMask=0x40 | 0x100, lpVerb='runas', lpFile=sys.argv[1],
            lpParameters=subprocess.list2cmdline(sys.argv[2:]), nShow=1)
if not shell32.ShellExecuteExW(ctypes.byref(info)) or not info.hProcess:
    error = ctypes.get_last_error()
    sys.stderr.write('elevation declined\\n' if error == 1223 else f'elevation failed (error {error})\\n')
    sys.exit(1 if error == 1223 else 2)
kernel32.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
code = wintypes.DWORD(2)
kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
sys.exit(code.value)
'''


def _elevate(argv: list[str], env: dict[str, str]) -> int:
    """Run `argv` elevated with exactly `env`; wait; its exit code. Windows: a child started with `env` calls
    ShellExecuteExW `runas` (UAC; cancel -> 1); POSIX: argv starts with `sudo -k`, run as is."""
    command = [sys.executable, '-I', '-c', _RUNAS_SOURCE, *argv] if sys.platform == 'win32' else argv
    return subprocess.run(command, env=env, check=False).returncode


ELEVATE: Callable[[list[str], dict[str, str]], int] = _elevate


def launch_helper(change: Path, change_sha256: str, choice: tuple[str, Path], release_hash: str | None,
                  platform: str) -> int:
    """Runs the chosen helper elevated on `change`; its exit: 0 applied, 1 declined, 2 invalid, 3 stale. ValueError
    before any launch: change file not at `change_sha256`, kit without release hash, interpreter absent or failing
    the honour check (itself, its folder, each symlink hop's folder). Change and helper paths made absolute: the
    elevated process starts in another folder."""
    sha = _hex(change_sha256, 'change sha256')
    change = Path(os.path.abspath(change))
    try:
        if _sha256(change.read_bytes()) != sha:
            raise ValueError(f'change file {change}: changed since written (sha256 differs)')
    except OSError as error:
        raise ValueError(f'change file {change} unreadable ({type(error).__name__})') from None
    kind, helper = choice[0], Path(os.path.abspath(choice[1]))
    if kind not in ('store', 'kit'):
        raise ValueError(f'helper choice {kind!r}: store or kit')
    if kind == 'kit' and helper_not_built(helper, platform, release_hash):
        raise ValueError(HELPER_NOT_BUILT)
    if kind == 'kit' and release_hash is None:
        raise ValueError(f'no release hash recorded for {helper_name(platform)}: publish, install, then store setup')
    env = elevation_env(platform)
    if platform == 'win32':
        argv = _windows_argv(change, sha, kind, helper, release_hash)
    else:
        argv = _posix_argv(change, sha, kind, helper, release_hash, platform)
    return ELEVATE(argv, env)


def _windows_argv(change: Path, sha: str, kind: str, helper: Path, release_hash: str | None) -> list[str]:
    powershell = ntpath.join(SYSTEM_FOLDERS()[1], 'WindowsPowerShell', 'v1.0', 'powershell.exe')
    argv = [powershell, '-NoProfile', '-ExecutionPolicy', 'Bypass']
    helper_args = ['-ChangeFile', str(change), '-ChangeSha256', sha]
    if kind == 'store':
        return [*argv, '-File', str(helper), *helper_args]
    text = kit_bootstrap(helper, release_hash or '', 'win32', helper_args)
    return [*argv, '-EncodedCommand', base64.b64encode(text.encode('utf-16-le')).decode('ascii')]


def _posix_argv(change: Path, sha: str, kind: str, helper: Path, release_hash: str | None,
                platform: str) -> list[str]:
    interpreter = INTERPRETERS.get(platform, INTERPRETERS['linux'])
    if not privacy.is_present(interpreter):
        hint = 'install the Command Line Tools: xcode-select --install' if platform == 'darwin' else 'install python3'
        raise ValueError(f'{interpreter} is absent: {hint}')
    folders, real = _symlink_walk(interpreter)
    for path in (Path(os.path.dirname(interpreter)), *folders, real):
        why = store_reader.honour_verdict(path, 'file', platform)
        if why is not None:
            raise ValueError(f'{interpreter} fails the honour check ({why})')
    head = [SUDO, '-k', interpreter, '-I']
    if kind == 'kit':
        head += ['-c', kit_bootstrap(helper, release_hash or '', platform)]
    return [*head, str(helper), str(change), '--change-sha256', sha]


def _symlink_walk(path: str) -> tuple[list[Path], Path]:
    """`path` resolved one name at a time: (the real folder holding each symlink passed, file or folder link; the real
    path). Whoever may write one of those folders could re-point the chain (Debian /etc/alternatives)."""
    pending = list(Path(path).parts)
    resolved, folders = Path(pending.pop(0)), list[Path]()
    while pending:
        name = pending.pop(0)
        if name == '..':
            resolved = resolved.parent
            continue
        target = _link_of(resolved / name)
        if target is None:
            resolved = resolved / name
            continue
        if len(folders) == 40:
            raise ValueError(f'{path}: more than 40 symlinks (a loop)')
        folders.append(resolved)
        hop = Path(target)
        if hop.anchor:
            resolved = Path(hop.anchor)
        pending[:0] = hop.parts[1:] if hop.anchor else hop.parts
    return folders, resolved


def _link_of(path: Path) -> str | None:
    """A symlink's target text; None otherwise (absent too: the honour check then names it)."""
    try:
        return os.readlink(path) if path.is_symlink() else None
    except OSError:
        return None
