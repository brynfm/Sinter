"""Store helper, POSIX (j325 S1 T8; spec D1; plan R5, R6, R19): the only code that runs as root. Applies one change
file to the machine store once a person confirms it; writes the store only.

Run: `sudo -k python3 -I helper.py CHANGE --change-sha256 H` (the store's helper), or through the kit bootstrap's
in-process exec (sessions_trust_change.kit_bootstrap), which sets module global SELF_TEXT = the verified kit bytes.
Unelevated (tests only): `--store-root R --test-code C`; the euid stands in for root as trusted owner and the code is
read from stdin; every other check unchanged. As root both are refused, stdin must be a terminal, the change lines,
code and prompt all go to /dev/tty (stdout may be redirected), and typed-ahead input is dropped before each prompt.

Stdlib only, nothing imported from beside this file (runs as root from the store or the kit); refuses to start
without `-I`; reads no environment variable (R6). Python 3.8+ (macOS CLT python3 is 3.9). Change rules, console text
and refusal texts are copies of sessions_trust_change (its docstring is the rule set); tests/test_store_helper_py.py
runs every vector and edge case through both, so the copies cannot drift.

Exit: 0 applied, 1 declined (empty answer, end of input, 3 wrong codes), 2 refused or crashed, 3 stale (an `old` is
not what the store holds; read before the prompt and again under the lock after it; nothing written).

Acceptance (R19, N3): SELF_TEXT set -> the store holds no helper.py (first run: SELF_TEXT written as helper.py and
its sha256 as helper.sha256), or the batch's helper-update has newSha256 == sha256(SELF_TEXT); else exit 2.
helper-update: current = sha256 of helper.py's bytes now (never helper.sha256); != oldSha256 -> exit 3.

Store (fixed path per OS, S7): absent -> mkdir 0755 root:root; present -> the folder and every entry (privacy-floor/
and its files too): no symlink, owned by root, no group or other write, else exit 2 naming it. Files opened
O_NOFOLLOW; each written to a temp file in its folder, then os.replace; 0644 root:root. Store files as
outside_hook_store reads them; a value outside its enum reads as absent. A file the batch reads that lacks that shape
-> exit 2 unless the batch resets it; a reset of a file that parses -> exit 2. Reset: trust.json and
privacy-rules.json emptied, a floor file deleted. Floor records found by `project`, one file per project (two -> exit
2, T5 counts neither); a new record is `privacy-floor/<project, ':' -> '-'>.json`. Root runs record sudo's ticket
scope (R5) as store.json sudoTimestamp: tty, ppid or kernel; `global` when any sudoers Defaults line sets global or
!tty_tickets, or `sudo -V` reports global; `unknown` when neither tells or a sudoers file went unread."""

from __future__ import annotations

import sys

if __name__ == '__main__' and not sys.flags.isolated:  # before any other import: nothing beside this file loads
    sys.stderr.write('helper.py runs only as `python3 -I helper.py ...`: nothing done\n')
    sys.exit(2)

import hashlib  # noqa: E402 (after the isolation check on purpose)
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import secrets  # noqa: E402
import stat  # noqa: E402
import subprocess  # noqa: E402
import unicodedata  # noqa: E402
from datetime import datetime, timezone  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, TextIO, Tuple  # noqa: E402

if os.name == 'posix':
    import fcntl

Change = Dict[str, Any]

# --- copied from sessions_trust_change, outside_hook_privacy, outside_hook_store (parity test) ------------------------

SCHEMA = 'sinter-store-change/1'
KEYS: Dict[str, Tuple[str, ...]] = {
    'trust': ('identity', 'label', 'fields', 'canonical', 'old', 'new'),
    'trust-remove': ('identity', 'label', 'fields', 'canonical', 'old'),
    'rule': ('level', 'old', 'new'),
    'floor': ('project', 'root', 'path', 'old', 'new'),
    'floor-root': ('project', 'old', 'new'),
    'reset': ('file', 'oldSha256'),
    'helper-update': ('oldSha256', 'newSha256', 'text'),
}
LEVELS = ('own', 'personal', 'restricted')
TRUSTS = ('open', 'org', 'machine')
IDENTITY_KEYS = ('harness', 'provider', 'baseUrl', 'api', 'headers', 'proxy', 'start', 'keyless', 'account')
REFUSED_CATEGORIES = frozenset({'Cc', 'Cf', 'Zl', 'Zp', 'Co', 'Cs'})
LABEL_MOST = 60  # UTF-16 units, as PowerShell counts them
PATH_MOST = 260
ROOT_MOST = 4096
FIELD_MOST = 2048
HEX64 = re.compile(r'[0-9a-f]{64}')
PROJECT_ID = re.compile(r'git:(?:[0-9a-f]{40}|[0-9a-f]{64})|marker:[0-9a-f]{32}')
ABSOLUTE = re.compile(r'/|[A-Za-z]:[\\/]|\\\\')
DRIVE = re.compile(r'[A-Za-z]:')
STORE_FILE = re.compile(r'trust\.json|privacy-rules\.json|privacy-floor/[A-Za-z0-9_-][A-Za-z0-9._-]*\.json')
LOWERS, RAISES, SAME, RESET, HELPER = 'lowers protection', 'raises protection', 'no level change', 'reset', \
    'helper update'

# --- this helper's own ------------------------------------------------------------------------------------------------

EXIT_APPLIED, EXIT_DECLINED, EXIT_INVALID, EXIT_STALE = 0, 1, 2, 3
STORE_SCHEMA = 1
TRUST_JSON, RULES_JSON, FLOOR_DIR, STORE_JSON = 'trust.json', 'privacy-rules.json', 'privacy-floor', 'store.json'
HELPER_PY, HELPER_SHA = 'helper.py', 'helper.sha256'
CHANGE_MOST = 8 * 1024 * 1024  # bytes; a change file holds at most one helper text
FILE_MOST = 64 * 1024 * 1024
TRIES = 3
CODE_ALPHABET = 'abcdefghjkmnpqrstuvwxyz23456789'  # no look-alikes (0 o 1 l i)
CODE_LENGTH = 8
TTY = '/dev/tty'
SUDO = '/usr/bin/sudo'
SUDOERS = '/etc/sudoers'
SUDO_SAFE = ('tty', 'ppid', 'kernel')  # = outside_hook_honour.SUDO_TIMESTAMP_SAFE
REPARSE_POINT = 0x400  # Windows test runs: a junction counts as a symlink
NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)
READ_FLAGS = os.O_RDONLY | NOFOLLOW | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0)


class Refused(Exception):
    """Exit 2: nothing written."""


class Stale(Exception):
    """Exit 3: an `old` is not what the store holds; nothing written."""


# --- validation (copy of sessions_trust_change) -----------------------------------------------------------------------

def load_json(text: str) -> object:
    """JSON with each key once per object; a key twice -> ValueError naming it (PS 5.1 refuses it too)."""
    return json.loads(text, object_pairs_hook=_unique_keys)


def _unique_keys(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    found: Dict[str, Any] = {}
    for key, value in pairs:
        if key in found:
            raise ValueError(f'duplicate key `{key}`')
        found[key] = value
    return found


def validate_change(data: object) -> List[Change]:
    """The changes of a change file, labels normalized; ValueError names the field (`changes[2].label`)."""
    if not isinstance(data, dict) or set(data) != {'schema', 'changes'}:
        raise ValueError('change file: an object with exactly `schema` and `changes`')
    if data['schema'] != SCHEMA:
        raise ValueError(f'schema: not {SCHEMA}')
    changes = data['changes']
    if not isinstance(changes, list) or not changes:
        raise ValueError('changes: a non-empty list')
    checked = [_change(raw, f'changes[{index}]') for index, raw in enumerate(changes)]
    seen = set()
    repointed = {change['project']: change['new'] for change in checked if change['kind'] == 'floor-root'}
    pinned: Dict[str, str] = {}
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
        change['old'] = _enum(raw['old'], TRUSTS, f'{where}.old', none=kind == 'trust')
        if kind == 'trust':
            change['new'] = _enum(raw['new'], TRUSTS, f'{where}.new')
    elif kind == 'rule':
        change['level'] = _enum(raw['level'], LEVELS, f'{where}.level')
        change['old'] = _enum(raw['old'], TRUSTS, f'{where}.old', none=True)
        change['new'] = _enum(raw['new'], TRUSTS, f'{where}.new')
    elif kind == 'floor':
        change.update(project=_project(raw['project'], f'{where}.project'), root=_root(raw['root'], f'{where}.root'),
                      path=_path(raw['path'], f'{where}.path'),
                      old=_enum(raw['old'], LEVELS, f'{where}.old', none=True),
                      new=_enum(raw['new'], LEVELS, f'{where}.new', none=True))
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


def _destination(raw: Dict[str, Any], where: str) -> Change:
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


def _fields(raw: object, where: str) -> Dict[str, Any]:
    required = set(IDENTITY_KEYS)
    if not isinstance(raw, dict) or set(raw) not in (required, required | {'billing'}):
        raise ValueError(f'{where}: an object with exactly {", ".join(IDENTITY_KEYS)}')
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


def _text(value: object, where: str, empty: bool = True, most: Optional[int] = None) -> str:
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


def _roots(value: object, where: str, empty: bool) -> List[str]:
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


def _enum(value: object, allowed: Sequence[str], where: str, none: bool = False) -> Optional[str]:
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


def _target(change: Change) -> Tuple[str, ...]:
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


# --- order and console (copy of sessions_trust_change) ----------------------------------------------------------------

def _level_rank(level: object) -> int:
    return LEVELS.index(level) if level in LEVELS else len(LEVELS) - 1  # type: ignore[arg-type]


def _trust_rank(trust: object) -> int:
    return TRUSTS.index(trust) if trust in TRUSTS else 0  # type: ignore[arg-type]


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
        step = _level_rank(change['old'] or 'restricted') - _level_rank(change['new'])
    elif kind == 'rule':
        step = _trust_rank(change['old'] or 'machine') - _trust_rank(change['new'])
    else:  # a trust raise lets more go out; `trust-remove` = new `open`
        step = _trust_rank(change.get('new', 'open')) - _trust_rank(change['old'] or 'open')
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


def display_order(changes: Iterable[Change]) -> List[Change]:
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


def _plain(units: List[int], index: int) -> bool:
    """Printed as is: 0x21-0x7E, but a `\\` before `u` (so every `\\u` on the console starts an escape)."""
    unit = units[index]
    return 0x21 <= unit <= 0x7E and not (unit == 0x5C and units[index + 1:index + 2] == [0x75])


def _utf16(text: str) -> List[int]:
    data = text.encode('utf-16-le', 'surrogatepass')
    return [int.from_bytes(data[index:index + 2], 'little') for index in range(0, len(data), 2)]


def render_lines(changes: Sequence[Change]) -> List[str]:
    """The console text both helpers print before the confirmation: a summary, then every change in display order."""
    ordered = display_order(changes)
    effects = [effect(change) for change in ordered]
    lines = [f'Store changes: {len(ordered)}. Lower protection: {effects.count(LOWERS)}. '
             f'Raise protection: {effects.count(RAISES)}. Resets: {effects.count(RESET)}.']
    for number, (change, kind_effect) in enumerate(zip(ordered, effects), start=1):
        head, details = _describe(change)
        lines.append(f'[{number}/{len(ordered)}] {kind_effect}: {head}')
        lines.extend(f'    {detail}' for detail in details)
    return lines


def _describe(change: Change) -> Tuple[str, List[str]]:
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
            [f'| {_code(_removesuffix(line, chr(13)))}' if _removesuffix(line, chr(13)) else '|'
             for line in text_lines])


def _removesuffix(text: str, suffix: str) -> str:
    """str.removesuffix (3.9+) for Python 3.8; the structure test maps T6's calls onto it."""
    return text[:-len(suffix)] if suffix and text.endswith(suffix) else text


def _identity_lines(change: Change) -> List[str]:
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


def _listed(name: str, values: Sequence[str], escaped: bool = False) -> List[str]:
    if not values:
        return [f'{name}: (none)']
    return [f'{name}: {value if escaped else shown(value)}' for value in values]


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- store folder and files -------------------------------------------------------------------------------------------

def entry_verdict(st: os.stat_result, owner: Optional[int], folder: bool) -> Optional[str]:
    """Why a store entry fails (None = passes): a symlink (or reparse point), the wrong type, not owned by `owner`
    (root; the euid in test runs), group or others may write. Owner None (no POSIX ids: Windows test runs only, never
    launched there, R19 picks helper.ps1): type checks only."""
    if stat.S_ISLNK(st.st_mode) or (getattr(st, 'st_file_attributes', 0) or 0) & REPARSE_POINT:
        return 'a symlink'
    if folder != stat.S_ISDIR(st.st_mode) or (not folder and not stat.S_ISREG(st.st_mode)):
        return 'not a folder' if folder else 'not a regular file'
    if owner is not None and st.st_uid != owner:
        return f'owned by uid {st.st_uid}, not {owner}'
    if owner is not None and st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        return 'group or others may write'
    return None


def _judge(path: Path, st: os.stat_result, owner: Optional[int], folder: bool) -> None:
    why = entry_verdict(st, owner, folder)
    if why is not None:
        raise Refused(f'store {"folder" if folder else "file"} {path}: {why}; nothing is adopted: an administrator '
                      f'removes or fixes it, then `sessions.py store setup`')


def check_store(store: Path, owner: Optional[int]) -> bool:
    """False when the folder is absent; Refused when it, an entry or a privacy-floor/ entry fails entry_verdict."""
    try:
        _judge(store, os.lstat(store), owner, True)
    except FileNotFoundError:
        return False
    for name in _names(store):
        path = store / name
        _judge(path, os.lstat(path), owner, name == FLOOR_DIR)
        if name == FLOOR_DIR:
            for inner in _names(path):
                _judge(path / inner, os.lstat(path / inner), owner, False)
    return True


def _names(folder: Path) -> List[str]:
    try:
        return sorted(os.listdir(folder))
    except OSError as error:
        raise Refused(f'store folder {folder}: unreadable ({error.strerror or type(error).__name__})') from None


def _read_all(fd: int, most: int, what: str) -> bytes:
    parts: List[bytes] = []
    total = 0
    while True:
        part = os.read(fd, 1024 * 1024)
        if not part:
            return b''.join(parts)
        total += len(part)
        if total > most:
            raise Refused(f'{what}: larger than {most} bytes')
        parts.append(part)


def read_store_file(path: Path, owner: Optional[int]) -> Optional[bytes]:
    """A store file's bytes (None = absent); opened O_NOFOLLOW, judged on the open file."""
    try:
        fd = os.open(path, READ_FLAGS)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise Refused(f'store file {path}: unreadable or a symlink ({error.strerror or type(error).__name__})') \
            from None
    try:
        _judge(path, os.fstat(fd), owner, False)
        return _read_all(fd, FILE_MOST, f'store file {path}')
    finally:
        os.close(fd)


def read_change(path: Path) -> bytes:
    """The change file's bytes, read once (a regular file, not followed if a symlink)."""
    try:
        fd = os.open(path, READ_FLAGS)
    except OSError as error:
        raise Refused(f'change file {path}: unreadable ({error.strerror or type(error).__name__})') from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Refused(f'change file {path}: not a regular file')
        return _read_all(fd, CHANGE_MOST, f'change file {path}')
    finally:
        os.close(fd)


def _parse_store(name: str, raw: bytes) -> Optional[Dict[str, Any]]:
    """The file's object when it has the shape this helper edits; None = unparseable (a reset replaces it)."""
    try:
        data = load_json(raw.decode('utf-8'))
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or type(data.get('schema')) is not int or data['schema'] != STORE_SCHEMA:
        return None
    if name == TRUST_JSON:
        good = isinstance(data.get('destinations'), dict)
    elif name == RULES_JSON:
        good = isinstance(data.get('rules'), dict)
    else:
        roots = data.get('roots')
        good = isinstance(data.get('project'), str) and isinstance(data.get('marks'), dict) and \
            isinstance(roots, list) and all(isinstance(root, str) for root in roots)
    return data if good else None


def _empty(name: str) -> Optional[Dict[str, Any]]:
    if name == TRUST_JSON:
        return {'schema': STORE_SCHEMA, 'destinations': {}}
    return {'schema': STORE_SCHEMA, 'rules': {}} if name == RULES_JSON else None


def _dump(data: object) -> bytes:
    return (json.dumps(data, ensure_ascii=True, indent=2) + '\n').encode('ascii')


def _known(value: object, allowed: Sequence[str]) -> Optional[str]:
    """A stored enum value; anything else reads as absent (outside_hook_store reads it fail-closed too)."""
    return value if isinstance(value, str) and value in allowed else None


# --- the batch against the store --------------------------------------------------------------------------------------

def prepare(store: Path, owner: Optional[int], changes: Sequence[Change],
            self_text: Optional[bytes]) -> Dict[str, Optional[bytes]]:
    """The store files the batch writes (name under the store -> new bytes; None = delete), from what the store
    holds now. Every check runs before a verdict: Refused (exit 2) wins over Stale (exit 3)."""
    present = check_store(store, owner)
    resets = {change['file']: change for change in changes if change['kind'] == 'reset'}
    stale: List[str] = []
    state: Dict[str, Optional[Dict[str, Any]]] = {}
    out: Dict[str, Optional[bytes]] = {}

    def current(name: str) -> Optional[Dict[str, Any]]:
        if name not in state:
            raw = read_store_file(store / name, owner) if present else None
            parsed = _parse_store(name, raw) if raw is not None else None
            if name in resets:
                if raw is None or _sha256(raw) != resets[name]['oldSha256']:
                    stale.append(f'{name} is not the file the reset names')
                elif parsed is not None:
                    raise Refused(f'{name} parses: a reset replaces only an unparseable file')
                parsed = _empty(name)
            elif raw is not None and parsed is None:
                raise Refused(f'store file {store / name}: unparseable; the change needs a reset of it')
            state[name] = parsed
        return state[name]

    def document(name: str) -> Dict[str, Any]:
        data = current(name) or _empty(name)
        state[name] = data
        return data  # type: ignore[return-value]

    for name in resets:
        current(name)
        out[name] = None if name.startswith(FLOOR_DIR + '/') else _dump(document(name))
    _helper_files(store if present else None, owner, changes, self_text, stale, out)
    _floors(store if present else None, changes, current, stale, out)
    stamp = CLOCK()
    for change in changes:
        kind = change['kind']
        if kind in ('trust', 'trust-remove'):
            destinations = document(TRUST_JSON)['destinations']
            entry = destinations.get(change['identity'])
            if _known(entry.get('level') if isinstance(entry, dict) else None, TRUSTS) != change['old']:
                stale.append(f'trust {change["identity"]} is not {change["old"] or "absent"}')
            if kind == 'trust':
                destinations[change['identity']] = {'level': change['new'], 'label': change['label'],
                                                    'fields': load_json(change['canonical']), 'confirmedAt': stamp}
            else:
                destinations.pop(change['identity'], None)
            out[TRUST_JSON] = _dump(state[TRUST_JSON])
        elif kind == 'rule':
            rules = document(RULES_JSON)['rules']
            if _known(rules.get(change['level']), TRUSTS) != change['old']:
                stale.append(f'rule for {change["level"]} is not {change["old"] or "absent"}')
            rules[change['level']] = change['new']
            out[RULES_JSON] = _dump(state[RULES_JSON])
    if stale:
        raise Stale('; '.join(stale))
    return out


def _helper_files(store: Optional[Path], owner: Optional[int], changes: Sequence[Change],
                  self_text: Optional[bytes], stale: List[str], out: Dict[str, Optional[bytes]]) -> None:
    """R19, N3: a kit run (self_text) is a first run or a helper-update to itself; an update's old = actual bytes."""
    held = read_store_file(store / HELPER_PY, owner) if store is not None else None
    update = next((change for change in changes if change['kind'] == 'helper-update'), None)
    if self_text is not None:
        if not isinstance(self_text, bytes):
            raise Refused('SELF_TEXT: not the bootstrap buffer')
        if update is not None and update['newSha256'] != _sha256(self_text):
            raise Refused('the helper-update text is not the running helper: run `sessions.py store setup '
                          '--update-helper`')
        if update is None and held is not None:
            raise Refused('the store holds a helper: a kit helper applies only a first run or a helper-update to '
                          'itself; run `sessions.py store setup --update-helper`')
        if update is None:
            out[HELPER_PY], out[HELPER_SHA] = self_text, (_sha256(self_text) + '\n').encode('ascii')
    if update is not None:
        if (None if held is None else _sha256(held)) != update['oldSha256']:
            stale.append(f'{HELPER_PY} is not sha256 {update["oldSha256"] or "absent"}')
        text = update['text'].encode('utf-8')
        out[HELPER_PY], out[HELPER_SHA] = text, (_sha256(text) + '\n').encode('ascii')


def _floors(store: Optional[Path], changes: Sequence[Change], current: Callable[[str], Optional[Dict[str, Any]]],
            stale: List[str], out: Dict[str, Optional[bytes]]) -> None:
    """floor-root then floor changes against the one record per project (found by `project`, never file name)."""
    if not any(change['kind'] in ('floor', 'floor-root') for change in changes):
        return
    records: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    names = _names(store / FLOOR_DIR) if store is not None and (store / FLOOR_DIR).exists() else []
    for name in (f'{FLOOR_DIR}/{name}' for name in names if name.endswith('.json')):
        record = current(name)
        if record is None:
            continue  # reset: deleted
        if record['project'] in records:
            raise Refused(f'{records[record["project"]][0]} and {name} both hold project {record["project"]}: '
                          f'readers count neither; an administrator removes one')
        records[record['project']] = (name, record)
    touched: List[str] = []
    for change in sorted(changes, key=lambda item: item['kind'] != 'floor-root'):
        project = change['project'] if change['kind'] in ('floor', 'floor-root') else None
        if project is None:
            continue
        found = records.get(project)
        if change['kind'] == 'floor-root':
            if (found[1]['roots'] if found else None) != change['old']:
                stale.append(f'floor roots of {project} are not {change["old"]}')
            if found is None:
                name = f'{FLOOR_DIR}/{project.replace(":", "-")}.json'
                if current(name) is not None:
                    raise Refused(f'{name} holds another project: a new record for {project} cannot take its name')
                found = records[project] = (name, {'schema': STORE_SCHEMA, 'project': project, 'roots': [],
                                                   'marks': {}})
            found[1]['roots'] = list(change['new'])
        else:
            marks = found[1]['marks'] if found else {}
            if _known(marks.get(change['path']), LEVELS) != change['old']:
                stale.append(f'floor {change["path"]} of {project} is not {change["old"] or "unconfirmed"}')
            if found is None or change['root'] not in found[1]['roots']:
                stale.append(f'{change["root"]} is not a recorded root of {project}')
                continue
            if change['new'] is None:
                marks.pop(change['path'], None)
            else:
                marks[change['path']] = change['new']
        touched.append(project)
    for project in touched:
        name, record = records[project]
        out[name] = _dump(record)


def make_folder(path: Path, root: bool) -> None:
    """mkdir 0755 (root: root:root); present -> left to check_store."""
    try:
        os.mkdir(path, 0o755)
    except FileExistsError:
        return
    if os.name == 'posix':
        os.chmod(path, 0o755)  # past the umask
        if root:
            os.chown(path, 0, 0)  # type: ignore[attr-defined,unused-ignore]


def _replace(folder: Path, name: str, data: bytes, root: bool) -> None:
    temp = folder / f'.{name}.{secrets.token_hex(8)}.tmp'
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW | getattr(os, 'O_BINARY', 0), 0o644)
    try:
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
            if os.name == 'posix':
                os.fchmod(fd, 0o644)  # past the umask
                if root:
                    os.fchown(fd, 0, 0)  # type: ignore[attr-defined,unused-ignore]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temp, folder / name)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def write_store(store: Path, out: Dict[str, Optional[bytes]], root: bool) -> None:
    for name, data in out.items():
        folder, _, leaf = name.rpartition('/')
        where = store / folder if folder else store
        if data is None:
            try:
                os.unlink(where / leaf)
            except FileNotFoundError:
                pass
            continue
        if folder:
            make_folder(where, root)
        _replace(where, leaf, data, root)


def apply(store: Path, owner: Optional[int], changes: Sequence[Change], self_text: Optional[bytes],
          sudo: Optional[str], root: bool) -> None:
    """After the confirmation: folder made if absent, the store locked, read again (Stale), written."""
    if not check_store(store, owner):
        make_folder(store, root)
    lock = None
    if os.name == 'posix':
        lock = os.open(store, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | NOFOLLOW)
        fcntl.flock(lock, fcntl.LOCK_EX)  # type: ignore[attr-defined,unused-ignore]  # two terminals: the second re-reads after the first wrote
    try:
        out = prepare(store, owner, changes, self_text)
        if sudo is not None:
            out[STORE_JSON] = _dump({'schema': STORE_SCHEMA, 'sudoTimestamp': sudo})
        write_store(store, out, root)
    finally:
        if lock is not None:
            os.close(lock)


# --- sudo ticket scope (R5; root runs only) ---------------------------------------------------------------------------

TIMESTAMP_RECORD = re.compile(r'Type of authentication timestamp record:\s*(\S+)')
TTY_TICKETS_SET = 'Use a separate timestamp for each user/tty combo'  # older sudo prints it when tty_tickets is on
INCLUDE = re.compile(r'[#@]include(dir)?\s+(\S.*?)\s*$')


def sudo_timestamp(version: Optional[str], sudoers: Optional[Sequence[str]]) -> str:
    """`global` when any sudoers Defaults line (any scope) sets !tty_tickets or timestamp_type global, or `sudo -V`
    reports global; else the reported tty, ppid or kernel; else `unknown` (sudoers None: a file went unread).
    Readers trust only SUDO_SAFE."""
    if sudoers is None:
        return 'unknown'
    scopes = set()
    for text in sudoers:
        for line in re.sub(r'\\\r?\n', ' ', text).splitlines():
            line = line.strip()
            if not re.match(r'Defaults\b', line):
                continue
            if re.search(r'!\s*(?:tty_tickets|timestamp_type)\b', line):
                scopes.add('global')
            for value in re.findall(r'\btimestamp_type\s*[-+]?=\s*"?([^\s",]*)', line):
                scopes.add(value if value in SUDO_SAFE or value == 'global' else 'unknown')
    found = TIMESTAMP_RECORD.search(version or '')
    reported = found.group(1) if found else 'tty' if version and TTY_TICKETS_SET in version else None
    if 'global' in scopes or reported == 'global':
        return 'global'
    if 'unknown' in scopes or reported not in SUDO_SAFE:
        return 'unknown'
    return reported  # type: ignore[return-value]


class _Unread(Exception):
    """A sudoers file or folder the scan could not read or resolve: its Defaults are unseen."""


def sudoers_texts(path: Path) -> Optional[List[str]]:
    """The sudoers file and every file it includes (`#include`, `@include`, `#includedir`, `@includedir`; relative
    to the including file; an included folder's regular files named without `.` or a trailing `~`, as sudo reads
    them). None when any could not be read: missing, unreadable, a `%` escape in its path (sudo expands it), or
    nested past the depth (T8 review M1: an unseen `!tty_tickets` must not leave `tty`)."""
    try:
        return _sudoers_texts(path, 0, set())
    except _Unread:
        return None


def _sudoers_texts(path: Path, depth: int, seen: set) -> List[str]:
    if str(path) in seen:
        return []
    if depth > 8 or '%' in str(path):
        raise _Unread(str(path))
    seen.add(str(path))
    try:
        text = path.read_bytes().decode('utf-8', 'replace')
    except OSError:
        raise _Unread(str(path)) from None
    texts = [text]
    for line in text.splitlines():
        found = INCLUDE.match(line.strip())
        if not found:
            continue
        target = Path(found.group(2).strip('"'))
        target = target if target.is_absolute() else path.parent / target
        if not found.group(1):
            texts += _sudoers_texts(target, depth + 1, seen)
            continue
        if '%' in str(target):
            raise _Unread(str(target))
        try:
            names = sorted(os.listdir(target))
        except FileNotFoundError:
            continue  # sudo skips a missing #includedir folder
        except OSError:
            raise _Unread(str(target)) from None
        files = []
        for name in names:
            if '.' in name or name.endswith('~'):
                continue
            try:
                mode = os.stat(target / name).st_mode
            except FileNotFoundError:
                continue  # gone since listed, or a dangling symlink: sudo skips it too
            except OSError:
                raise _Unread(str(target / name)) from None
            if stat.S_ISREG(mode):
                files.append(name)
        for name in files:
            texts += _sudoers_texts(target / name, depth + 1, seen)
    return texts


def _sudo_settings() -> Tuple[Optional[str], Optional[List[str]]]:
    """`sudo -V` as root (effective defaults) and the sudoers texts (every Defaults scope; None: one went unread)."""
    try:
        ran = subprocess.run([SUDO, '-V'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, env={'PATH': '/usr/bin:/bin'}, timeout=10, check=False)
        version = ran.stdout.decode('utf-8', 'replace') if ran.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        version = None
    return version, sudoers_texts(Path(SUDOERS))


# --- confirmation (R5) ------------------------------------------------------------------------------------------------

def confirmation_code(rng: Any = secrets) -> str:
    """A fresh code from the CSPRNG (default `secrets`): CODE_LENGTH letters and digits without look-alikes."""
    return ''.join(rng.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def confirm(tty_in: TextIO, tty_out: TextIO, code: str, flush: Optional[Callable[[], None]] = None) -> bool:
    """The person types `code`, shown on tty_out only (never stdout or stderr). An empty answer or end of input
    declines at once; TRIES wrong answers decline. `flush` (root runs) drops typed-ahead input before each prompt."""
    for left in range(TRIES, 0, -1):
        if flush is not None:
            flush()
        tty_out.write(f'To apply, type {code} and press Enter (empty: decline; {left} '
                      f'{"try" if left == 1 else "tries"} left): ')
        tty_out.flush()
        try:
            answer = tty_in.readline().strip()
        except KeyboardInterrupt:
            return False
        if answer == code:
            return True
        if not answer:
            return False
    return False


def _open_tty() -> Tuple[TextIO, TextIO]:
    flags = getattr(os, 'O_NOCTTY', 0)
    reader = open(os.open(TTY, os.O_RDONLY | flags), 'r', encoding='utf-8', errors='replace')
    return reader, open(os.open(TTY, os.O_WRONLY | flags), 'w', encoding='utf-8')


def _flush_input(tty_in: TextIO) -> None:
    """Drop input typed ahead (a stray Enter after the sudo password) so it cannot answer the prompt. POSIX root runs
    only (termios: no Windows module)."""
    import termios
    termios.tcflush(tty_in.fileno(), termios.TCIFLUSH)  # type: ignore[attr-defined,unused-ignore]


def _euid() -> Optional[int]:
    geteuid = getattr(os, 'geteuid', None)
    return geteuid() if geteuid is not None else None


def store_root(platform: str) -> Path:
    """Fixed per OS (S7), never from the environment."""
    return Path('/Library/Application Support/sinter' if platform == 'darwin' else '/etc/sinter')


def _now() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


EUID: Callable[[], Optional[int]] = _euid
STDIN_IS_TTY: Callable[[], bool] = lambda: os.isatty(0)  # noqa: E731
OPEN_TTY: Callable[[], Tuple[TextIO, TextIO]] = _open_tty
FLUSH_INPUT: Callable[[TextIO], None] = _flush_input
STORE_ROOT_OF: Callable[[str], Path] = store_root
SUDO_SETTINGS: Callable[[], Tuple[Optional[str], Optional[List[str]]]] = _sudo_settings
CLOCK: Callable[[], str] = _now


# --- run --------------------------------------------------------------------------------------------------------------

def parse_args(argv: Sequence[str]) -> Dict[str, Optional[str]]:
    options: Dict[str, Optional[str]] = {'--change-sha256': None, '--store-root': None, '--test-code': None}
    positional: List[str] = []
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg in options and options[arg] is None and index + 1 < len(argv):
            options[arg] = argv[index + 1]
            index += 2
            continue
        if arg.startswith('-'):
            raise Refused(f'argument {arg}: unknown, repeated or without a value')
        positional.append(arg)
        index += 1
    if len(positional) != 1 or options['--change-sha256'] is None:
        raise Refused('usage: python3 -I helper.py CHANGE --change-sha256 H')
    _hex_or_refuse(options['--change-sha256'], '--change-sha256')
    return {'change': positional[0], 'sha': options['--change-sha256'], 'store_root': options['--store-root'],
            'test_code': options['--test-code']}


def _hex_or_refuse(value: Optional[str], where: str) -> None:
    try:
        _hex(value, where)
    except ValueError as error:
        raise Refused(str(error)) from None


def _say(text: str) -> None:
    sys.stderr.write(_code(text) + '\n')  # file text in a message cannot move the cursor
    sys.stderr.flush()


def _run(argv: Sequence[str]) -> int:
    args = parse_args(argv)
    euid = EUID()
    root = euid == 0
    owner: Optional[int] = euid
    if root:
        if args['store_root'] is not None or args['test_code'] is not None:
            raise Refused('--store-root and --test-code are for unelevated test runs: refused as root')
        if not STDIN_IS_TTY():
            raise Refused('stdin is not a terminal: a person confirms at the terminal')
        try:
            tty_in, tty_out = OPEN_TTY()
        except OSError:
            raise Refused(f'no terminal ({TTY}): a person confirms at the terminal') from None
        store = STORE_ROOT_OF(sys.platform)
    else:
        if args['store_root'] is None:
            raise Refused('not root: run through sudo (--store-root is for test runs)')
        if not args['test_code']:
            raise Refused('not root: --test-code is required with --store-root')
        tty_in, tty_out = sys.stdin, sys.stderr
        store = Path(args['store_root'])
    data = read_change(Path(args['change'] or ''))
    if _sha256(data) != args['sha']:
        raise Refused('change file: sha256 is not --change-sha256 (changed since written)')
    try:
        changes = validate_change(load_json(data.decode('utf-8')))
    except (ValueError, RecursionError) as error:
        raise Refused(str(error)) from None
    self_text = globals().get('SELF_TEXT')
    console = tty_out if root else sys.stdout  # root: the lines on the prompt's terminal; stdout may be redirected
    console.write('\n'.join([f'Store folder: {shown(str(store))}', *render_lines(changes)]) + '\n')
    console.flush()
    prepare(store, owner, changes, self_text)  # refused or stale now: no prompt
    flush = (lambda: FLUSH_INPUT(tty_in)) if root else None
    if not confirm(tty_in, tty_out, confirmation_code() if root else args['test_code'] or '', flush):
        _say('declined: nothing written')
        return EXIT_DECLINED
    apply(store, owner, changes, self_text, sudo_timestamp(*SUDO_SETTINGS()) if root else None, root)
    console.write(f'Applied: {len(changes)} store changes.\n')
    console.flush()
    return EXIT_APPLIED


def main(argv: Sequence[str]) -> int:
    try:
        return _run(argv)
    except Refused as error:
        _say(f'refused: {error}')
    except Stale as error:
        _say(f'stale: {error}. Nothing written; build the change again.')
        return EXIT_STALE
    except Exception as error:  # a crash is exit 2, never 1 (= declined)
        _say(f'helper failed: {type(error).__name__}: {error}')
    except KeyboardInterrupt:  # at the prompt it is a decline (confirm); elsewhere a write may be cut short
        _say('interrupted')
    return EXIT_INVALID


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
