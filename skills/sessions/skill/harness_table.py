"""What Sinter can do with each harness (j530 spec D1, D2): reads and validates `harnesses.json` beside this file.

Stdlib only; imports no sessions module. Nothing on an identity or owner-proof path imports it (role_identity,
role_fence, privacy_hooks, hooks/compact-handoff.py; test-enforced). A table that cannot be read or validated is an
error to every caller (HarnessTableError): no fallback copy anywhere. No load at import.

Value meanings:
- wake: `send` = Sinter delivers text into the running chat; `file` = a wake file the harness's extension picks up;
  `next-turn` = seen when the chat next runs; `none`.
- approvals: `live-deny` = Sinter answers a permission request while it waits, nothing stored; `guard-block` = Sinter
  can refuse a tool call, cannot approve one; `none`.
- status: `live-record` = the harness writes a per-process record Sinter reads; `state-file` = Sinter's own hook
  writes state; `process-only` = only a process walk shows it.
- membership: how a chat becomes a role member; `extension-join` = the harness's own join verb (Pi: `pi session
  join`, through its extension); `later` = no route yet.
- process_names: executables' short names; display and pin data, not the detection rule (prefix and node-hosted forms
  stay in the process-walk code).
- row_prefix: `""` = bare id in sessions.conversation_id; null = no session row.
- hooks: Sinter's event names; each harness's own event names are mapped where they are used.
- resume.argv / picker: argument lists, first item a command name (never a path); `{id}` the only placeholder, a whole
  item, exactly once in argv.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

TABLE_FILE = Path(__file__).with_name('harnesses.json')
SCHEMA_VERSION = 1
WAKE_VALUES = ('send', 'file', 'next-turn', 'none')
APPROVAL_VALUES = ('live-deny', 'guard-block', 'none')
STATUS_VALUES = ('live-record', 'state-file', 'process-only')
MEMBERSHIP_VALUES = ('session', 'owner-join', 'extension-join', 'later')
HOOK_NAMES = ('session_start', 'session_end', 'turn_start', 'turn_end', 'tool_call', 'permission_request', 'compact')
CAPABILITIES = ('wake', 'resume_by_id', 'stores_status', 'has_row')
HOOK_CAPABILITY = 'has_hook:'
ID_PLACEHOLDER = '{id}'
TOP_KEYS = ('schema_version', 'harnesses')
HARNESS_KEYS = ('label', 'row_prefix', 'process_names', 'wake', 'resume', 'hooks', 'approvals', 'status',
                'membership')
RESUME_KEYS = ('by_id', 'argv', 'picker', 'id_pattern')
NAME_FORM = '[a-z][a-z0-9-]*'
# Any id entering a command line, whatever the table's pattern: some callers pass argv through a shell
SAFE_ID_FORM = '[A-Za-z0-9][A-Za-z0-9._-]*'

_cache: tuple[Path, Table] | None = None  # keyed by TABLE_FILE so a patched path reloads


class HarnessTableError(Exception):
    """The table cannot be read or fails validation; `reason` names the harness and key."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Resume:
    by_id: bool
    argv: tuple[str, ...] | None
    picker: tuple[str, ...] | None
    id_pattern: str | None


@dataclass(frozen=True)
class Harness:
    name: str
    label: str
    row_prefix: str | None
    process_names: tuple[str, ...]
    wake: str
    resume: Resume
    hooks: tuple[str, ...]
    approvals: str
    status: str
    membership: str


@dataclass(frozen=True)
class Table:
    schema_version: int
    harnesses: MappingProxyType  # name -> Harness, file order


def load() -> Table:
    """The validated table, cached per TABLE_FILE. Raises HarnessTableError."""
    global _cache
    path = TABLE_FILE
    if _cache is not None and _cache[0] == path:
        return _cache[1]
    table = _parse(_read(path))
    _cache = (path, table)
    return table


def names() -> tuple[str, ...]:
    return tuple(load().harnesses)


def get(name: str) -> Harness:
    """Unknown name -> KeyError."""
    return load().harnesses[name]


def can(name: str, capability: str) -> bool:
    """`wake`, `resume_by_id`, `stores_status`, `has_row`, `has_hook:<event>`. Unknown name -> False; unknown
    capability -> ValueError."""
    event = capability[len(HOOK_CAPABILITY):] if capability.startswith(HOOK_CAPABILITY) else None
    if capability not in CAPABILITIES and event not in HOOK_NAMES:
        raise ValueError(f'unknown harness capability {capability!r}')
    harness = load().harnesses.get(name)
    if harness is None:
        return False
    if event is not None:
        return event in harness.hooks
    return {'wake': harness.wake != 'none', 'resume_by_id': harness.resume.by_id,
            'stores_status': harness.status in ('live-record', 'state-file'),
            'has_row': harness.row_prefix is not None}[capability]


def resume_argv(name: str, harness_session_id: str) -> list[str] | None:
    """The command line resuming `harness_session_id`, a new list; None when the harness cannot resume by id. The id
    must fullmatch the harness's id_pattern and SAFE_ID_FORM (no leading `-`, no shell characters), else ValueError.
    Unknown name -> KeyError (from `get`). New code builds resume command lines here; sessions_launch still builds
    its own Claude resume line (audit it apart)."""
    resume = get(name).resume
    if not resume.by_id:
        return None
    assert resume.argv is not None and resume.id_pattern is not None  # _resume: set when by_id
    if not isinstance(harness_session_id, str) or re.fullmatch(SAFE_ID_FORM, harness_session_id) is None:
        raise ValueError(f'{name}: unsafe session id {harness_session_id!r}')
    if re.fullmatch(resume.id_pattern, harness_session_id) is None:
        raise ValueError(f'{name}: session id {harness_session_id!r} does not match {resume.id_pattern!r}')
    return [harness_session_id if item == ID_PLACEHOLDER else item for item in resume.argv]


def _read(path: Path) -> dict:
    try:
        text = path.read_text(encoding='utf-8')
    except OSError as error:
        raise HarnessTableError(f'{path.name}: cannot read ({error.strerror or error})') from error
    except UnicodeDecodeError as error:  # a ValueError, not an OSError
        raise HarnessTableError(f'{path.name}: not UTF-8 text (byte {error.start})') from error
    try:
        data = json.loads(text, object_pairs_hook=_unique_keys)
    except ValueError as error:
        raise HarnessTableError(f'{path.name}: not valid JSON ({error})') from error
    if not isinstance(data, dict):
        raise HarnessTableError(f'{path.name}: top level is not an object')
    return data


def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
    found = {}
    for key, value in pairs:
        if key in found:
            raise ValueError(f'duplicate key {key!r}')
        found[key] = value
    return found


def _keys(where: str, value: object, expected: tuple[str, ...]) -> dict:
    if not isinstance(value, dict):
        raise HarnessTableError(f'{where}: not an object')
    extra = [key for key in value if key not in expected]
    if extra:
        raise HarnessTableError(f'{where}: unknown key {extra[0]!r}')
    missing = [key for key in expected if key not in value]
    if missing:
        raise HarnessTableError(f'{where}: missing key {missing[0]!r}')
    return value


def _choice(where: str, value: object, allowed: tuple[str, ...]) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise HarnessTableError(f'{where}: unknown value {value!r} (allowed: {", ".join(allowed)})')
    return value


def _words(where: str, value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise HarnessTableError(f'{where}: not a list of non-empty strings')
    return tuple(value)


def _parse(data: dict) -> Table:
    _keys('table', data, TOP_KEYS)
    version = data['schema_version']
    if type(version) is not int or version != SCHEMA_VERSION:
        raise HarnessTableError(f'table.schema_version: {version!r}, reader knows {SCHEMA_VERSION}')
    entries = data['harnesses']
    if not isinstance(entries, dict) or not entries:
        raise HarnessTableError('table.harnesses: not a non-empty object')
    harnesses: dict[str, Harness] = {}
    process_owner: dict[str, str] = {}
    prefix_owner: dict[str, str] = {}
    for name, entry in entries.items():
        if re.fullmatch(NAME_FORM, name) is None:
            raise HarnessTableError(f'harness name {name!r}: not of the form {NAME_FORM}')
        harness = _harness(name, entry)
        for process in harness.process_names:
            if process in process_owner:
                raise HarnessTableError(f'{name}.process_names: {process!r} also in {process_owner[process]}')
            process_owner[process] = name
        if harness.row_prefix is not None:
            if harness.row_prefix in prefix_owner:
                raise HarnessTableError(f'{name}.row_prefix: {harness.row_prefix!r} also in '
                                        f'{prefix_owner[harness.row_prefix]}')
            prefix_owner[harness.row_prefix] = name
        harnesses[name] = harness
    return Table(schema_version=version, harnesses=MappingProxyType(harnesses))


def _harness(name: str, entry: object) -> Harness:
    entry = _keys(name, entry, HARNESS_KEYS)
    label = entry['label']
    if not isinstance(label, str) or not label:
        raise HarnessTableError(f'{name}.label: not a non-empty string')
    row_prefix = entry['row_prefix']
    if row_prefix is not None and not isinstance(row_prefix, str):
        raise HarnessTableError(f'{name}.row_prefix: not a string or null')
    process_names = _words(f'{name}.process_names', entry['process_names'])
    if not process_names:
        raise HarnessTableError(f'{name}.process_names: empty')
    if len(set(process_names)) != len(process_names):
        raise HarnessTableError(f'{name}.process_names: a name twice')
    hooks = _words(f'{name}.hooks', entry['hooks'])
    for hook in hooks:
        _choice(f'{name}.hooks', hook, HOOK_NAMES)
    if len(set(hooks)) != len(hooks):
        raise HarnessTableError(f'{name}.hooks: an event twice')
    return Harness(name=name, label=label, row_prefix=row_prefix, process_names=process_names,
                   wake=_choice(f'{name}.wake', entry['wake'], WAKE_VALUES), resume=_resume(name, entry['resume']),
                   hooks=hooks, approvals=_choice(f'{name}.approvals', entry['approvals'], APPROVAL_VALUES),
                   status=_choice(f'{name}.status', entry['status'], STATUS_VALUES),
                   membership=_choice(f'{name}.membership', entry['membership'], MEMBERSHIP_VALUES))


def _resume(name: str, value: object) -> Resume:
    where = f'{name}.resume'
    value = _keys(where, value, RESUME_KEYS)
    by_id = value['by_id']
    if not isinstance(by_id, bool):
        raise HarnessTableError(f'{where}.by_id: not true or false')
    picker = None if value['picker'] is None else _command(f'{where}.picker', value['picker'], placeholders=0)
    if not by_id:
        if value['argv'] is not None or value['id_pattern'] is not None:
            raise HarnessTableError(f'{where}: argv and id_pattern must be null when by_id is false')
        return Resume(by_id=False, argv=None, picker=picker, id_pattern=None)
    argv = _command(f'{where}.argv', value['argv'], placeholders=1)
    return Resume(by_id=True, argv=argv, picker=picker, id_pattern=_pattern(f'{where}.id_pattern', value['id_pattern']))


def _command(where: str, value: object, placeholders: int) -> tuple[str, ...]:
    """An argument list: first item a bare command name; `{id}` only as a whole item, `placeholders` times."""
    items = _words(where, value)
    if not items:
        raise HarnessTableError(f'{where}: empty')
    command = items[0]
    if command == ID_PLACEHOLDER or any(separator in command for separator in ('/', chr(92))):
        raise HarnessTableError(f'{where}: first item {command!r} is not a command name')
    if any(item != ID_PLACEHOLDER and ('{' in item or '}' in item) for item in items):
        raise HarnessTableError(f'{where}: {ID_PLACEHOLDER} is the only placeholder, a whole item')
    count = items.count(ID_PLACEHOLDER)
    if count != placeholders:
        raise HarnessTableError(f'{where}: {ID_PLACEHOLDER} {count} times, needs {placeholders}')
    return items


def _pattern(where: str, value: object) -> str:
    # Final `$` is an anchor only after an even run of backslashes: odd = an escaped, literal `$`
    escapes = len(value[:-1]) - len(value[:-1].rstrip(chr(92))) if isinstance(value, str) else 0
    if not isinstance(value, str) or not value.startswith('^') or not value.endswith('$') or escapes % 2:
        raise HarnessTableError(f'{where}: not an anchored pattern (^...$)')
    try:
        re.compile(value)
    except re.error as error:
        raise HarnessTableError(f'{where}: does not compile ({error})') from error
    return value
