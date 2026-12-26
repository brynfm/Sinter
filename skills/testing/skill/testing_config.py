"""The test map `.claude/tests.json`: its dataclasses, key sets and `load_config` with its checks. Split from testing.py
(its size limit); testing.py re-exports every name. Imports nothing from testing at load: `compile_glob` (testing.py)
is imported when a glob is checked."""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import testing_day
import testing_shape
import testing_sizes

MAP_PATH = '.claude/tests.json'


class ConfigError(Exception):
    """The map is missing or invalid: exit 2 with this reason."""


@dataclass(frozen=True)
class Target:
    name: str
    paths: tuple[str, ...]           # globs as configured
    command: tuple[str, ...]         # argv as configured (placeholders unexpanded)
    # Effective input set: paths + inputs as configured + shared_inputs, deduped. A changed path matching it selects
    # the target, and its entries key the target id: whatever a target reads selects it and keys it.
    inputs: tuple[str, ...]
    budget_seconds: float | None
    timeout_seconds: float | None
    junit: bool
    one: tuple[str, ...] | None = None  # argv for one named test, with {test}; run by `run --one`
    full_only: bool = False             # whole-tree target: never selected by a change, runs in the full tier only
    fallback: bool = False              # catch-all: selected only by paths no non-fallback target matches
    always: bool = False                # any changed input selects it; never maps a path (category, full id)
    budget_processes: int | None = None  # processes its command may start (Windows count); needs headroom
    keys: tuple[str, ...] = ()           # files that key its id and never select it: an old pass is not reused
    alone: bool = False                  # lanes: runs with no other unit, last; outside its config hash
    main: bool = False                   # in the main tier (`run --main`): the top seams a push checks; outside its hash
    beside: bool = False                 # runs beside the suite: never in full.covers, the full tier runs it


@dataclass(frozen=True)
class Full:
    command: tuple[str, ...] | None  # None: the full tier runs every target
    covers: tuple[str, ...] | None   # target names the command covers, map order; None without a command
    budget_minutes: float
    timeout_seconds: float | None
    junit: bool
    side_by_side: bool = False       # opt-in: the full tier runs its units in lanes (testing_lanes); outside the hash


@dataclass(frozen=True)
class Config:
    full: Full
    targets: tuple[Target, ...]
    no_tests: tuple[str, ...]
    full_on: tuple[str, ...]
    shared_inputs: tuple[str, ...]
    slowest: int
    reuse_max_age_hours: float
    tool_versions: tuple[tuple[str, ...], ...]
    env_keys: tuple[str, ...]
    hashes: dict[str, str]           # target name, or 'full' -> config hash of that entry
    file_lines: testing_sizes.FileLines = testing_sizes.FileLines()  # `sizes` limits: soft, hard, exempt globs
    code_shape: testing_shape.CodeShape = testing_shape.CodeShape()  # `shape` limits and exemptions
    day_budget: testing_day.DayBudget | None = None  # the day's wall minutes per kind of day (warning only)
    first_look: tuple[tuple[str, ...], ...] = ()  # cheap checks before a heavy run queues (testing_first.py)
    risky: tuple[str, ...] = ()      # a fix to one of these runs all its readers again (testing_rerun.py)

    def target(self, name: str) -> Target:
        for target in self.targets:
            if target.name == name:
                return target
        raise KeyError(name)

    @property
    def beside(self) -> tuple[str, ...]:
        """Targets the full command does not cover (every `beside: true` one among them): the full tier runs them
        beside it. Without a command: the `beside: true` ones (spec: always held; the full tier runs every target)."""
        if self.full.covers is None:
            return tuple(t.name for t in self.targets if t.beside)
        return tuple(t.name for t in self.targets if t.name not in self.full.covers)


TOP_KEYS = frozenset({'version', 'full', 'targets', 'no_tests', 'full_on', 'shared_inputs', 'slowest',
                      'reuse_max_age_hours', 'tool_versions', 'env_keys', 'fileLines', 'codeShape', 'day_budget',
                      'first_look', 'risky'})
FULL_KEYS = frozenset({'command', 'covers', 'budget_minutes', 'junit', 'timeout_seconds', 'side_by_side'})
TARGET_KEYS = frozenset({'name', 'paths', 'command', 'inputs', 'budget_seconds', 'timeout_seconds', 'junit', 'one',
                         'tier', 'fallback', 'always', 'budget_processes', 'keys', 'batch_shared', 'alone', 'main', 'note',
                         'beside'})
NAME_PATTERN = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*\Z')  # names start file names: logs/<name>-<pid>-<ms>.log


def _fail(where: str, reason: str) -> ConfigError:
    return ConfigError(f'{MAP_PATH}: {where}: {reason}')


def _check_keys(value: Any, allowed: frozenset[str], where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _fail(where, 'must be an object')
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise _fail(where, f'unknown key {", ".join(unknown)}')
    return value


def _strings(value: Any, where: str, globs: bool = False) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise _fail(where, 'must be a list of strings')
    if globs:
        from testing import compile_glob  # noqa: PLC0415  testing.py imports this module: imported when called
        for pattern in value:
            try:
                compile_glob(pattern)
            except ConfigError as err:
                raise _fail(where, str(err)) from None
    return tuple(value)


def _argv(value: Any, where: str) -> tuple[str, ...]:
    argv = _strings(value, where)
    if not argv or not argv[0]:
        raise _fail(where, 'must be a non-empty argv list')
    return argv


def _positive(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise _fail(where, 'must be a positive number')
    return float(value)


def _optional_positive(raw: dict[str, Any], key: str, where: str) -> float | None:
    return _positive(raw[key], f'{where}.{key}') if key in raw else None


def _flag(raw: dict[str, Any], key: str, where: str) -> bool:
    value = raw.get(key, False)
    if not isinstance(value, bool):
        raise _fail(f'{where}.{key}', 'must be true or false')
    return value


def _check_junit(command: tuple[str, ...], junit: bool, where: str) -> None:
    has_placeholder = any('{junit}' in element for element in command)
    if junit and not has_placeholder:
        raise _fail(where, 'junit is true but the command has no {junit}')
    if has_placeholder and not junit:
        raise _fail(where, '{junit} in the command needs junit: true')


def _config_hash(entry: Any) -> str:
    canonical = json.dumps(entry, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def load_config(root: Path) -> Config:
    """Reads and checks `<root>/.claude/tests.json`; raises ConfigError with the reason."""
    try:
        text = (Path(root) / MAP_PATH).read_text(encoding='utf-8')
    except FileNotFoundError:
        raise ConfigError(f'no map: {MAP_PATH}') from None
    except OSError as err:
        raise ConfigError(f'{MAP_PATH}: cannot read: {err}') from None
    return parse_config(text)


def parse_config(text: str) -> Config:
    """The map from its text (`proof` reads a commit's, not the disk's); raises ConfigError with the reason."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as err:
        raise ConfigError(f'{MAP_PATH}: not JSON: {err}') from None
    data = _check_keys(data, TOP_KEYS, 'top level')
    if data.get('version') != 1 or isinstance(data.get('version'), bool):
        raise _fail('version', 'must be 1')

    shared_inputs = _strings(data.get('shared_inputs', []), 'shared_inputs', globs=True)
    raw_targets = data.get('targets', [])
    if not isinstance(raw_targets, list):
        raise _fail('targets', 'must be a list')
    targets: list[Target] = []
    hashes: dict[str, str] = {}
    for index, raw in enumerate(raw_targets):
        raw = _check_keys(raw, TARGET_KEYS, f'targets[{index}]')
        name = raw.get('name')
        if not isinstance(name, str) or not NAME_PATTERN.match(name):
            raise _fail(f'targets[{index}].name', 'must be letters, digits, ".", "_" or "-", first a letter or digit')
        if name == 'full':
            raise _fail(f'targets[{index}].name', '"full" is the full tier\'s name')
        if name in hashes:
            raise _fail(f'targets[{index}].name', f'{name} is used twice')
        where = f'target {name}'
        always = _flag(raw, 'always', where)
        for key in ('command',) if always else ('paths', 'command'):
            if key not in raw:
                raise _fail(where, f'{key} is required')
        paths = _strings(raw['paths'], f'{where}.paths', globs=True) if 'paths' in raw else ('**',)
        command = _argv(raw['command'], f'{where}.command')
        given = _strings(raw['inputs'], f'{where}.inputs', globs=True) if 'inputs' in raw else ()
        inputs = tuple(dict.fromkeys(paths + given + shared_inputs))  # adds to paths, never replaces them
        if not inputs:  # a constant id: REUSED forever
            raise _fail(where, 'paths is empty')
        junit = _flag(raw, 'junit', where)
        _check_junit(command, junit, where)
        one = _argv(raw['one'], f'{where}.one') if 'one' in raw else None
        tier = raw.get('tier', 'targeted')
        if tier not in ('targeted', 'full'):
            raise _fail(f'{where}.tier', 'must be "targeted" or "full"')
        if one is not None and not any('{test}' in element for element in one):
            raise _fail(f'{where}.one', 'needs {test}')
        fallback = _flag(raw, 'fallback', where)
        _flag(raw, 'batch_shared', where)  # read by `sessions.py batch` alone (its B5 check); checked here
        if always and tier == 'full':
            raise _fail(where, 'always targets run on every change; tier full never does')
        if always and fallback:
            raise _fail(where, 'always and fallback: a fallback takes only unclaimed paths')
        count = raw.get('budget_processes')
        if count is not None and (type(count) is not int or count <= 0):
            raise _fail(f'{where}.budget_processes', 'must be a whole number above 0')
        targets.append(Target(name, paths, command, inputs, _optional_positive(raw, 'budget_seconds', where),
                              _optional_positive(raw, 'timeout_seconds', where), junit, one, tier == 'full',
                              fallback, always, count, _strings(raw.get('keys', []), f'{where}.keys', globs=True),
                              _flag(raw, 'alone', where), _flag(raw, 'main', where), _flag(raw, 'beside', where)))
        # Only what changes a result: budget and timeout edits keep reuse; paths and inputs change the id's entries.
        hashes[name] = _config_hash({'command': list(command), 'junit': junit})

    if 'full' not in data:
        raise _fail('full', 'is required (full.budget_minutes)')
    full_raw = _check_keys(data['full'], FULL_KEYS, 'full')
    if 'budget_minutes' not in full_raw:
        raise _fail('full', 'full.budget_minutes is required')
    budget_minutes = _positive(full_raw['budget_minutes'], 'full.budget_minutes')
    full_junit = _flag(full_raw, 'junit', 'full')
    full_command: tuple[str, ...] | None = None
    covers: tuple[str, ...] | None = None
    if 'command' not in full_raw:
        for key in ('covers', 'junit'):
            if key in full_raw:
                raise _fail(f'full.{key}', 'needs full.command')
        if not targets:
            raise ConfigError(f'{MAP_PATH}: no targets and no full command')
    else:
        full_command = _argv(full_raw['command'], 'full.command')
        _check_junit(full_command, full_junit, 'full')
        if 'covers' not in full_raw:
            raise _fail('full.command', "needs covers: 'all' or a list of target names")
        if full_raw['covers'] == 'all':  # every target but the `beside` ones: the full tier runs those next to it
            covers = tuple(t.name for t in targets if not t.beside)
        else:
            listed = _strings(full_raw['covers'], 'full.covers')
            missing = [name for name in listed if name not in hashes]
            if missing:
                raise _fail('full.covers', f'names no target: {", ".join(missing)}')
            named_beside = [t.name for t in targets if t.beside and t.name in listed]
            if named_beside:
                raise _fail('full.covers', f'names a beside target (it runs beside the full command): '
                                           f'{", ".join(named_beside)}')
            covers = tuple(t.name for t in targets if t.name in listed)
    # Without a command the full tier covers every target.
    covered = covers if covers is not None else tuple(t.name for t in targets)
    hashes['full'] = _config_hash({'command': list(full_command) if full_command is not None else None,
                                   'junit': full_junit, 'covers': sorted(covered)})

    slowest = data.get('slowest', 10)
    if isinstance(slowest, bool) or not isinstance(slowest, int) or slowest < 0:
        raise _fail('slowest', 'must be a whole number, 0 or more')
    max_age = data.get('reuse_max_age_hours', 24)
    if isinstance(max_age, bool) or not isinstance(max_age, (int, float)) or not math.isfinite(max_age) \
            or max_age < 0:
        raise _fail('reuse_max_age_hours', 'must be a number, 0 or more')
    raw_tools = data.get('tool_versions', [])
    if not isinstance(raw_tools, list):
        raise _fail('tool_versions', 'must be a list of argv lists')
    tool_versions = tuple(_argv(argv, f'tool_versions[{i}]') for i, argv in enumerate(raw_tools))
    for i, argv in enumerate(tool_versions):
        for placeholder in ('{junit}', '{basetemp}'):
            if any(placeholder in element for element in argv):
                raise _fail(f'tool_versions[{i}]', f'{placeholder} has no file here')
    raw_look = data.get('first_look', [])
    if not isinstance(raw_look, list):
        raise _fail('first_look', 'must be a list of argv lists')
    first_look = tuple(_argv(argv, f'first_look[{i}]') for i, argv in enumerate(raw_look))
    for i, argv in enumerate(first_look):
        _check_junit(argv, False, f'first_look[{i}]')
    env_keys = _strings(data.get('env_keys', []), 'env_keys')
    if not all(env_keys):
        raise _fail('env_keys', 'an empty name')

    return Config(
        full=Full(full_command, covers, budget_minutes, _optional_positive(full_raw, 'timeout_seconds', 'full'),
                  full_junit, _flag(full_raw, 'side_by_side', 'full')),
        targets=tuple(targets),
        no_tests=_strings(data.get('no_tests', []), 'no_tests', globs=True),
        full_on=_strings(data.get('full_on', []), 'full_on', globs=True),
        shared_inputs=shared_inputs,
        slowest=slowest,
        reuse_max_age_hours=float(max_age),
        tool_versions=tool_versions,
        env_keys=env_keys,
        hashes=hashes,
        file_lines=testing_sizes.parse_limits(data),
        code_shape=testing_shape.parse_shape(data),
        day_budget=testing_day.parse(data),
        first_look=first_look,
        risky=_strings(data.get('risky', []), 'risky', globs=True),
    )
