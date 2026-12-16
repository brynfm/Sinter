#!/usr/bin/env python3
"""Test runner: picks the tests a change can affect from the project's `.claude/tests.json` path map and reuses a
passed run on identical content (a content id that is the same before and after a commit, and in any worktree).

    python testing.py run [--since REF | --files P... | --full] [--fresh] [--plan] [--no-record] [--json]
    python testing.py status [--json] [--all]
    python testing.py check-map [--tracked]
    python testing.py checked
    python testing.py sizes [--since REF] [--json]
    python testing.py findings --review R... --ledger L...  |  done-when FILE  |  models [SESSION]

Exit: 0 passed or reused; 1 failure or timeout; 2 config error; 3 could not start; 75 paused.
Stdlib only, Python 3.10+, Windows/Linux/macOS. Imports nothing from other skills; its sibling modules beside it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence
from xml.etree import ElementTree

# Siblings import also when another skill loads this file by path; their `import testing` gets this module (run as a
# script or loaded by path), never a second copy with its own ConfigError.
if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.append(os.path.dirname(os.path.abspath(__file__)))
sys.modules.setdefault('testing', sys.modules[__name__])
import testing_done_when
import testing_escapes
import testing_findings
import testing_models
import testing_sizes
from testing_argv import NODE_FALLBACKS, _env_get, _find_bash, _resolve_node, env_value, resolve_argv
from testing_argv import cannot_start_reason as _cannot_start_reason
import testing_budget
import testing_job
import testing_turn
from testing_peak import wait_with_peak
from testing_records import (LOAD_CPU_PERCENT, SLOWER_HISTORY, STATUS_FILE, _append_lines, _cover, _flag_texts, _number,
                             _remove_old_files, _reuse_text, _seconds_text, _spike_text, _status_from, _status_lines,
                             _who, full_reuse, now_utc, pass_time, read_records, rebuild_status, stamp, target_reuse)

# Windows: a git.exe in the starting folder must not run in place of git; Claude Code sets this, a plain terminal does not.
os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')

MAP_PATH = '.claude/tests.json'
WINDOWS = os.name == 'nt'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)  # a console child never opens a window (full-screen programs)
GIT_TIMEOUT_SECONDS = 300
TOOL_TIMEOUT_SECONDS = 30
LFS_VERSION_LINE = b'version https://git-lfs.github.com/spec/v1\n'
LFS_POINTER_MAX_BYTES = 1024  # git-lfs spec: a pointer file is smaller than this


# --- config ---------------------------------------------------------------------------------------------------------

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


@dataclass(frozen=True)
class Full:
    command: tuple[str, ...] | None  # None: the full tier runs every target
    covers: tuple[str, ...] | None   # target names the command covers, map order; None without a command
    budget_minutes: float
    timeout_seconds: float | None
    junit: bool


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

    def target(self, name: str) -> Target:
        for target in self.targets:
            if target.name == name:
                return target
        raise KeyError(name)

    @property
    def beside(self) -> tuple[str, ...]:
        """Targets the full command does not cover: the full tier runs them beside it. None without a command."""
        if self.full.covers is None:
            return ()
        return tuple(t.name for t in self.targets if t.name not in self.full.covers)


TOP_KEYS = frozenset({'version', 'full', 'targets', 'no_tests', 'full_on', 'shared_inputs', 'slowest',
                      'reuse_max_age_hours', 'tool_versions', 'env_keys', 'fileLines'})
FULL_KEYS = frozenset({'command', 'covers', 'budget_minutes', 'junit', 'timeout_seconds'})
TARGET_KEYS = frozenset({'name', 'paths', 'command', 'inputs', 'budget_seconds', 'timeout_seconds', 'junit', 'one',
                         'tier', 'fallback', 'always', 'budget_processes', 'keys', 'batch_shared'})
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
                              fallback, always, count,
                              _strings(raw.get('keys', []), f'{where}.keys', globs=True)))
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
        if full_raw['covers'] == 'all':
            covers = tuple(t.name for t in targets)
        else:
            listed = _strings(full_raw['covers'], 'full.covers')
            missing = [name for name in listed if name not in hashes]
            if missing:
                raise _fail('full.covers', f'names no target: {", ".join(missing)}')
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
    env_keys = _strings(data.get('env_keys', []), 'env_keys')
    if not all(env_keys):
        raise _fail('env_keys', 'an empty name')

    return Config(
        full=Full(full_command, covers, budget_minutes, _optional_positive(full_raw, 'timeout_seconds', 'full'),
                  full_junit),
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
    )


# --- globs ----------------------------------------------------------------------------------------------------------
# Own translation (no fnmatch, no PurePath.match): whole repo-relative posix path; `**/` = zero or more folders,
# trailing `/**` = everything below; `*` and `?` stay within one segment; case-insensitive on Windows.

@lru_cache(maxsize=None)
def compile_glob(pattern: str) -> re.Pattern[str]:
    def bad(reason: str) -> ConfigError:
        return ConfigError(f'bad glob {pattern!r}: {reason}')

    if not pattern:
        raise bad('empty')
    if pattern.startswith('/'):
        raise bad('starts with /: globs are relative to the repository root')
    if '\\' in pattern:
        raise bad('use / between folders')
    if pattern.endswith('/'):
        raise bad(f'ends with /: write {pattern}**')
    segments = pattern.split('/')
    last = len(segments) - 1
    parts: list[str] = []
    for index, segment in enumerate(segments):
        if not segment:
            raise bad('empty folder name (//)')
        if segment == '**':
            parts.append('.+' if index == last else '(?:[^/]+/)*')
            continue
        if '**' in segment:
            raise bad("'**' must be a whole path segment")
        parts.append(''.join('[^/]*' if ch == '*' else '[^/]' if ch == '?' else re.escape(ch) for ch in segment))
        if index != last:
            parts.append('/')
    return re.compile(''.join(parts), _glob_flags())


def _glob_flags() -> re.RegexFlag:
    return re.DOTALL | re.IGNORECASE if WINDOWS else re.DOTALL


@lru_cache(maxsize=512)
def _any_glob(patterns: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile('(?:' + '|'.join(f'(?:{compile_glob(p).pattern})' for p in patterns) + ')', _glob_flags())


def matches(patterns: Sequence[str], path: str) -> bool:
    if not patterns:
        return False
    return _any_glob(tuple(patterns)).fullmatch(path) is not None


# --- git ------------------------------------------------------------------------------------------------------------
# Output decoded utf-8 with surrogateescape: any byte path round-trips. Any failure -> None (callers: full, no reuse).
# core.longpaths: Windows git reads a file past 260 characters (a landing tree lies deeper than main) as deleted.

def _run_git(cwd: Path, args: Sequence[str], stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes] | None:
    try:
        if stdin is None:
            return subprocess.run(['git', '-c', 'core.longpaths=true', *args], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                                  timeout=GIT_TIMEOUT_SECONDS, creationflags=NO_WINDOW)
        return subprocess.run(['git', '-c', 'core.longpaths=true', *args], cwd=cwd, input=stdin, capture_output=True,
                              timeout=GIT_TIMEOUT_SECONDS, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None


def _git(cwd: Path, *args: str, stdin: bytes | None = None) -> str | None:
    proc = _run_git(cwd, args, stdin)
    if proc is None or proc.returncode != 0:
        return None
    return proc.stdout.decode('utf-8', 'surrogateescape')


def _nul_split(text: str) -> list[str]:
    return [item for item in text.split('\0') if item]


def _encode(text: str) -> bytes:
    return text.encode('utf-8', 'surrogateescape')


def repo_root(start: Path) -> Path | None:
    """The work tree's top folder (a linked worktree's own), or None outside a repository."""
    folder = Path(start)
    if folder.is_file():
        folder = folder.parent
    if not folder.is_dir():
        return None
    out = _git(folder, 'rev-parse', '--show-toplevel')
    if out is None or not out.strip():
        return None
    return Path(out.rstrip('\r\n'))


def _one_line(out: str | None) -> str | None:
    if out is None:
        return None
    text = out.rstrip('\r\n')
    return text if text and '\n' not in text else None


def _common_dir(root: Path) -> str | None:
    value = _one_line(_git(root, 'rev-parse', '--path-format=absolute', '--git-common-dir'))  # git >= 2.31
    if value is not None and not value.startswith('-') and os.path.isabs(value) and os.path.isdir(value):
        return value
    # git < 2.31 echoes the unknown flag back (exit 0): the relative form, resolved against the root.
    value = _one_line(_git(root, 'rev-parse', '--git-common-dir'))
    if value is None or value.startswith('-'):
        return None
    value = value if os.path.isabs(value) else os.path.join(root, value)
    return value if os.path.isdir(value) else None


def main_root(root: Path) -> Path:
    """The main repository's root: a linked worktree resolves to its main repo. No git -> the folder itself."""
    value = _common_dir(root)
    if value is None:
        return Path(root)
    common = Path(value)
    # `<repo>/.git` -> the repo. A submodule's `.git/modules/<name>` or a bare repo keys on the git dir itself.
    return common.parent if common.name == '.git' else common


def record_key(main: Path) -> str:
    return re.sub(r'[^A-Za-z0-9]', '-', os.path.normcase(os.path.realpath(main)))


STATE_NAME = 'sinter'  # the product's state folder name under <claude>, ~/.gemini, %LOCALAPPDATA%, ~/.local/state
OLD_STATE_NAME = 'cide'  # reader: an old install's folder, used until its state is moved
MIGRATED_MARK = '.migrated'  # in the new folder: the state move finished, the old folder is no longer read


def state_dir(parent: Path, name: str = STATE_NAME, old: str = OLD_STATE_NAME) -> Path:
    """The state folder under `parent`: `name` once it holds installed.json or MIGRATED_MARK (an install or the state
    move wrote it), else an old install's `old` while that folder exists, else `name` (a fresh machine). Copied into
    every script that needs it (a script runs alone); tests/test_sinter_data_dir.py keeps the copies equal."""
    current = parent / name
    if (current / 'installed.json').is_file() or (current / MIGRATED_MARK).exists():
        return current
    previous = parent / old
    return previous if previous.is_dir() else current


def antigravity_data_dir(here: Path | None = None) -> Path | None:
    """Sinter's data folder when this script runs inside an Antigravity plugin
    (<home>/.gemini/config/plugins/sinter/skills/<skill>/<script>): <home>/.gemini/sinter; else None (a Claude install).
    Absolute, never resolved: a linked skills folder must not hide the layout. Copied into every script that needs
    it (a script runs alone); tests/test_sinter_data_dir.py keeps the copies equal."""
    here = Path(__file__).absolute() if here is None else here
    if len(here.parents) < 6:
        return None
    if tuple(here.parents[index].name for index in range(1, 6)) == ('skills', 'sinter', 'plugins', 'config', '.gemini'):
        return state_dir(here.parents[5])
    return None


def config_root(env: Mapping[str, str]) -> Path:
    value = _env_get(env, 'CLAUDE_CONFIG_DIR')
    return Path(value) if value else Path.home() / '.claude'


def record_base(env: Mapping[str, str]) -> Path:
    """Every project's record folders: env SINTER_TESTS_DIR, else <data folder>/tests: ~/.gemini/sinter inside an
    Antigravity plugin, else <config root>/sinter."""
    base = env_value(env, 'TESTS_DIR')
    return Path(base) if base else (antigravity_data_dir() or state_dir(config_root(env))) / 'tests'


def _sessions_script(env: Mapping[str, str]) -> Path:
    """sessions.py beside this skill (an installed copy, either harness), else the config dir's: a run from the Sinter
    repo (or a test with its own CLAUDE_CONFIG_DIR) still finds the busy gate."""
    sibling = Path(__file__).absolute().parent.parent / 'sessions' / 'sessions.py'
    return sibling if sibling.is_file() else config_root(env) / 'skills' / 'sessions' / 'sessions.py'


def record_dir(root: Path, env: Mapping[str, str]) -> Path:
    """Machine-local record folder: record_base, then the main repository's key."""
    return record_base(env) / record_key(main_root(root))


@dataclass(frozen=True)
class Changed:
    paths: tuple[str, ...]  # repo-relative posix, sorted
    source: str             # 'files', 'since REF', 'since the last full run (SHA)'


def _inside(path: str, base: str) -> str | None:
    try:
        relative = os.path.relpath(path, base)  # compares normcased parts, keeps the path's own case
    except ValueError:  # another drive
        return None
    if relative in ('.', '..') or relative.startswith('..' + os.sep) or os.path.isabs(relative):
        return None
    return relative.replace(os.sep, '/')


def _repo_relative(root: Path, raw: str, cwd: Path) -> str:
    """A --files path (absolute or relative to cwd, either slash) as the repo-relative posix path."""
    path = Path(raw.replace('\\', '/'))
    absolute = os.path.normpath(str(path if path.is_absolute() else cwd / path))
    # realpath first: on Windows it gives an existing file's true case (SUB/X.PY -> sub/x.py).
    for candidate, base in ((os.path.realpath(absolute), os.path.realpath(root)), (absolute, os.path.abspath(root))):
        relative = _inside(candidate, base)
        if relative is not None:
            return relative
    return absolute.replace(os.sep, '/')  # outside the repo: matches nothing, so it forces the full tier visibly


COMMIT_SHA = re.compile(r'[0-9a-f]{40}(?:[0-9a-f]{24})?\Z')
RANGE_SYNTAX = re.compile(r'\.\.|\^[-!@]')


def resolve_commit(root: Path, ref: str) -> str | None:
    """The one commit REF names, as a full sha. None for a range (it would diff two commits and drop dirty files),
    an unknown ref, or anything that is not one commit."""
    if not ref:
        return None
    out = _one_line(_git(root, 'rev-parse', '--verify', '--quiet', '--end-of-options', f'{ref}^{{commit}}'))
    if out is None and not ref.startswith('-'):  # git < 2.30: rev-parse has no --end-of-options
        out = _one_line(_git(root, 'rev-parse', '--verify', '--quiet', f'{ref}^{{commit}}'))
    return out if out is not None and COMMIT_SHA.match(out) else None


AGENT_WORKTREES = '.claude/worktrees/'


def _outside_agent_worktrees(paths: Iterable[str]) -> list[str]:
    """Agent worktrees (Agent isolation "worktree") are nested checkouts, untracked in the main tree: they matched no
    target, forced the full tier, and as a nested repository gave no content id, so nothing was reused."""
    return [path for path in paths if not path.replace('\\', '/').startswith(AGENT_WORKTREES)]


def _hidden_paths(root: Path) -> dict[str, bool] | None:
    """Index entries `git status` never looks at: assume-unchanged (lowercase tag) or skip-worktree (`S`). Value:
    True when skip-worktree (absent on disk = a sparse checkout, not a deletion)."""
    out = _git(root, 'ls-files', '-v', '-z')
    if out is None:
        return None
    hidden: dict[str, bool] = {}
    for record in _nul_split(out):
        tag, path = record[0], record[2:]
        if tag.islower() or tag == 'S':
            hidden[path] = tag in 'Ss'
    return hidden


def _possibly_edited(root: Path, hidden: Mapping[str, bool]) -> set[str]:
    return {path for path, skip in hidden.items() if not skip or os.path.lexists(os.path.join(root, path))}


def _changed_since(root: Path, ref: str) -> tuple[str, ...] | None:
    sha = resolve_commit(root, ref)
    if sha is None:
        return None
    diff = _git(root, 'diff', '--name-only', '-z', '--no-renames', sha, '--')  # includes dirty tracked files
    untracked = _git(root, 'ls-files', '-z', '--others', '--exclude-standard')
    hidden = _hidden_paths(root)
    edited = _hidden_edited(root, hidden) if hidden is not None else None
    if diff is None or untracked is None or edited is None:
        return None
    return tuple(sorted(set(_outside_agent_worktrees(set(_nul_split(diff)) | set(_nul_split(untracked)) | edited))))


def no_changes_reason(root: Path, since: str | None, files: Sequence[str] | None, last_full_head: str | None) -> str:
    """Why changed_paths gave None, for the output."""
    ref = since if since is not None else last_full_head
    if files is not None or ref is None:
        return 'no --since, --files or passed full run to compare with'
    label = f'--since {ref}' if since is not None else f'the last full run ({ref[:12]})'
    if RANGE_SYNTAX.search(ref):
        return f'{label} is a range: give one commit (a range would leave out uncommitted files)'
    if resolve_commit(root, ref) is None:
        return f'{label} is not one commit here (unknown ref, or a shallow clone without it)'
    return f'git could not list the changes since {ref}'


def _folder_files(root: Path, relative: str) -> set[str]:
    """A --files folder's files, tracked and untracked (not ignored); empty for a file, an empty folder or a git
    failure (the path itself stays: unmatched, it forces the full tier visibly)."""
    if not os.path.isdir(os.path.join(root, relative)):
        return set()
    out = _git(root, '--literal-pathspecs', 'ls-files', '-z', '--cached', '--others', '--exclude-standard', '--',
               relative)
    return set(_outside_agent_worktrees(_nul_split(out))) if out is not None else set()


def changed_paths(root: Path, since: str | None, files: Sequence[str] | None,
                  last_full_head: str | None) -> Changed | None:
    """The changed paths: --files, else --since REF (one commit), else since the last passed full run's head.
    None = cannot tell (no ref, a range, git failed) -> the full tier; no_changes_reason says why."""
    if files is not None:
        cwd = Path.cwd()
        listed: set[str] = set()
        for item in files:
            relative = _repo_relative(root, item, cwd)
            listed |= _folder_files(root, relative) or {relative}
        return Changed(tuple(sorted(listed)), 'files')
    if since is not None:
        paths = _changed_since(root, since)
        return None if paths is None else Changed(paths, f'since {since}')
    if last_full_head:
        paths = _changed_since(root, last_full_head)
        return None if paths is None else Changed(paths, f'since the last full run ({last_full_head[:12]})')
    return None


# --- content ids ----------------------------------------------------------------------------------------------------
# No writes to the repository: status without optional locks, hash-object without -w, LFS pointers computed here.

def _blob_id(data: bytes) -> str:
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


def lfs_pointer_blob(path: Path) -> str:
    """Blob id of the LFS pointer git-lfs clean would store for this file; never runs git-lfs."""
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        first = handle.read(1 << 20)
        if len(first) < LFS_POINTER_MAX_BYTES and first.startswith(LFS_VERSION_LINE) \
                and b'\noid sha256:' in first:
            return _blob_id(first)  # already a pointer (smudge never ran): git-lfs clean passes it through
        digest.update(first)
        size = len(first)
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
            size += len(chunk)
    text = f'version https://git-lfs.github.com/spec/v1\noid sha256:{digest.hexdigest()}\nsize {size}\n'
    return _blob_id(text.encode('ascii'))


def _status_paths(status: str) -> set[str]:
    fields = status.split('\0')
    paths: set[str] = set()
    index = 0
    while index < len(fields):
        record = fields[index]
        index += 1
        if len(record) < 4:
            continue
        paths.add(record[3:])
        if record[0] in 'RC':  # --no-renames should prevent it; the source path follows as its own field
            if index < len(fields) and fields[index]:
                paths.add(fields[index])
            index += 1
    return set(_outside_agent_worktrees(paths))


UNTRACKED_MARK = ':untracked'  # appended to an untracked file's blob id: committing it changes the content id


def _untracked_paths(status: str) -> set[str]:
    """Paths status shows as `??` (not in the index). A staged-new file is tracked: a tracked-only runner sees it."""
    return set(_outside_agent_worktrees({record[3:] for record in status.split('\0') if record.startswith('?? ')}))


def _lfs_paths(root: Path, paths: Sequence[str]) -> set[str] | None:
    out = _git(root, 'check-attr', '-z', '--stdin', 'filter', stdin=_encode(''.join(p + '\0' for p in paths)))
    if out is None:
        return None
    fields = out.split('\0')  # path, attribute, value triplets
    return {fields[i] for i in range(0, len(fields) - 2, 3) if fields[i + 2] == 'lfs'}


def _stdin_path(path: str) -> str:
    # hash-object --stdin-paths C-unquotes a line starting with '"' and drops a trailing '\r': quote those.
    if path.startswith('"') or path.endswith('\r'):
        return '"' + path.replace('\\', '\\\\').replace('"', '\\"').replace('\r', '\\r') + '"'
    return path


def _hash_objects(root: Path, paths: Sequence[str]) -> list[str] | None:
    """Blob ids as `git add` would store them (filters on: autocrlf, .gitattributes), in ONE git call."""
    if not paths:
        return []
    if any('\n' in path for path in paths):  # --stdin-paths is line-based
        return None
    out = _git(root, 'hash-object', '--stdin-paths', stdin=_encode(''.join(_stdin_path(p) + '\n' for p in paths)))
    if out is None:
        return None
    ids = out.split()
    return ids if len(ids) == len(paths) else None


def _link_blob(path: str) -> str:
    target = os.readlink(path)
    return _blob_id(_encode(target.replace('\\', '/') if WINDOWS else target))


def tree_entries(root: Path) -> dict[str, str] | None:
    """Path -> blob id of the content git would commit now: HEAD's tree, with dirty and untracked (non-ignored)
    files re-hashed as the index would hold them, deleted files dropped. None when git fails or a submodule (or
    nested repository) has changes: no id, no reuse."""
    status = _git(root, '--no-optional-locks', 'status', '--porcelain=v1', '-z', '--untracked-files=all',
                  '--no-renames', '--ignore-submodules=none')  # a submodule's `ignore = all` must not hide it
    hidden = _hidden_paths(root)
    if status is None or hidden is None:
        return None
    entries: dict[str, str] = {}
    gitlinks: set[str] = set()
    if _git(root, 'rev-parse', '-q', '--verify', 'HEAD^{commit}') is not None:  # else unborn: start empty
        listing = _git(root, 'ls-tree', '-r', '-z', '--full-tree', 'HEAD')
        if listing is None:
            return None
        for record in _nul_split(listing):
            meta, _, path = record.partition('\t')
            _mode, kind, object_id = meta.split(' ', 2)
            entries[path] = object_id
            if kind == 'commit':
                gitlinks.add(path)
    to_hash: list[str] = []
    try:
        # Hidden-index entries are re-hashed as if dirty: status does not report their edits.
        for path in sorted(_status_paths(status) | _possibly_edited(root, hidden)):
            on_disk = os.path.join(root, path)
            if path in gitlinks or path.rstrip('/') in gitlinks:
                return None
            if os.path.islink(on_disk):
                entries[path] = _link_blob(on_disk)
            elif os.path.isdir(on_disk):
                return None  # a new submodule or a nested repository: hash-object cannot key it
            elif os.path.isfile(on_disk):
                to_hash.append(path)
            elif hidden.get(path):
                continue  # skip-worktree and absent: a sparse checkout keeps HEAD's entry
            else:
                # Deleted: absent on disk. Never read from the status code (`git rm --cached` gives `D ` and `??`).
                entries.pop(path, None)
        blobs = _file_blobs(root, to_hash)
    except OSError:
        return None
    if blobs is None:
        return None
    entries.update(blobs)
    for path in _untracked_paths(status):  # a runner that lists tracked files only skips these
        if path in entries:
            entries[path] += UNTRACKED_MARK
    return entries


def _file_blobs(root: Path, paths: Sequence[str]) -> dict[str, str] | None:
    """Regular files' blob ids as the index would hold them (LFS pointers computed here); None when git fails.
    Raises OSError when a file cannot be read."""
    if not paths:
        return {}
    lfs = _lfs_paths(root, paths)
    if lfs is None:
        return None
    blobs = {path: lfs_pointer_blob(Path(root, path)) for path in paths if path in lfs}
    plain = [path for path in paths if path not in lfs]
    ids = _hash_objects(root, plain)
    if ids is None:
        return None
    blobs.update(zip(plain, ids))
    return blobs


def _hidden_edited(root: Path, hidden: Mapping[str, bool]) -> set[str] | None:
    """Hidden-index paths (status and diff read the index for them, not the disk) whose disk content is not HEAD's:
    edited or deleted. None when git fails."""
    present = sorted(_possibly_edited(root, hidden))
    if not present:
        return set()
    wanted = set(present)
    head: dict[str, str] = {}
    listing = _git(root, 'ls-tree', '-r', '-z', '--full-tree', 'HEAD')
    if listing is None:
        return None
    for record in _nul_split(listing):
        meta, _, path = record.partition('\t')
        if path in wanted:
            head[path] = meta.split(' ', 2)[2]
    edited: set[str] = set()
    files: list[str] = []
    try:
        for path in present:
            on_disk = os.path.join(root, path)
            if os.path.islink(on_disk):
                if _link_blob(on_disk) != head.get(path):
                    edited.add(path)
            elif os.path.isfile(on_disk):
                files.append(path)
            else:
                edited.add(path)  # deleted (assume-unchanged), or a folder in its place
        blobs = _file_blobs(root, files)
    except OSError:
        return None
    if blobs is None:
        return None
    return edited | {path for path, blob in blobs.items() if blob != head.get(path)}


def _counted(config: Config) -> Callable[[str], bool]:
    """False only for a path whose selection category is no_tests: matching no_tests, and neither full_on nor any
    target's input set (a file a test reads selects its target and keys the ids)."""
    selecting = config.full_on + tuple(p for t in config.targets if not t.always for p in t.inputs)
    return lambda path: not matches(config.no_tests, path) or matches(selecting, path)


def _content_id(entries: Mapping[str, str], keep: Callable[[str], bool], extras: str) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in entries if keep(p)):
        digest.update(_encode(f'{path}\0{entries[path]}\n'))
    digest.update(b'\0')
    digest.update(_encode(extras))
    return digest.hexdigest()


def full_id(config: Config, entries: Mapping[str, str], extras: str) -> str:
    return _content_id(entries, _counted(config), extras)


def target_id(config: Config, target: Target | str, entries: Mapping[str, str], extras: str) -> str:
    """The target's input set plus every full_on path (it changes everything: a lockfile bump outside a --since
    range must not leave a pass reusable). Neither is ever category no_tests, so nothing is filtered out."""
    chosen = config.target(target) if isinstance(target, str) else target
    patterns = chosen.inputs + chosen.keys
    return _content_id(entries, lambda path: matches(patterns, path) or matches(config.full_on, path), extras)


def tree_popen_kwargs() -> dict[str, Any]:
    """Popen arguments kill_tree relies on: no console window on Windows; own process group on POSIX (killpg)."""
    return {'creationflags': NO_WINDOW} if WINDOWS else {'start_new_session': True}


# TESTS_NORMAL_PRIORITY=1 (a setting, read through env_value): test processes keep normal priority (a CI box that is all theirs)
POSIX_NICE = 10


def test_popen_kwargs(env: Mapping[str, str]) -> dict[str, Any]:
    """tree_popen_kwargs for a test command, one step below normal priority (children inherit it): a run takes the
    CPU other sessions leave idle instead of competing with them equally. It runs longer, never fails."""
    kwargs = tree_popen_kwargs()
    if env_value(env, 'TESTS_NORMAL_PRIORITY') == '1':
        return kwargs
    if WINDOWS:
        kwargs['creationflags'] |= subprocess.BELOW_NORMAL_PRIORITY_CLASS
    else:
        kwargs['preexec_fn'] = lambda: os.nice(POSIX_NICE)
    return kwargs


def kill_tree(proc: subprocess.Popen[Any]) -> None:
    """Kills a process and everything it started (Popen made with tree_popen_kwargs), then reaps it."""
    if sys.platform == 'win32':
        try:
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(proc.pid)], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, creationflags=NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.kill()  # taskkill or killpg failed; harmless when it is gone
    except OSError:
        pass
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        pass


def _tool_output(argv: Sequence[str], root: Path) -> str:
    resolved = resolve_argv(argv, os.environ, None, root)
    if resolved is None:
        return '<error>'
    command, extra_env = resolved
    # Output to a file, not a pipe: a grandchild holding a pipe open would block the read past the timeout.
    with tempfile.TemporaryFile() as output:
        try:
            proc = subprocess.Popen(command, cwd=root, stdin=subprocess.DEVNULL, stdout=output,
                                    stderr=subprocess.STDOUT, env={**os.environ, **extra_env}, **tree_popen_kwargs())
        except OSError:
            return '<error>'
        try:
            code = proc.wait(timeout=TOOL_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            return '<error>'
        if code != 0:
            return '<error>'
        output.seek(0)
        return output.read().decode('utf-8', 'replace').strip()


def extras_text(config: Config, root: Path) -> str:
    """What joins every id beside file content: each tool_versions command's output, then each env_keys value."""
    lines = [f'tool {json.dumps(list(argv))} {_tool_output(argv, root)}' for argv in config.tool_versions]
    lines += [f'{key}={_env_get(os.environ, key) or ""}' for key in config.env_keys]
    return '\n'.join(lines)


# --- selection ------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Selection:
    full: bool                   # the full tier: every target (with a full command, `beside` run next to it)
    targets: tuple[str, ...]     # map order; every target when full
    not_running: dict[str, str]  # unselected target -> why (empty when full)
    forced_full_by: tuple[str, ...]  # unmatched paths seen beside a full_on path (the full tier covers them)
    uncovered: tuple[str, ...] = ()  # unmatched paths no target covers: reported, never a full tier


def _category(config: Config, path: str) -> tuple[str, tuple[str, ...]]:
    """Selection order: full_on, then every target whose input set matches, then no_tests, else unmatched."""
    if matches(config.full_on, path):
        return 'full_on', ()
    names = tuple(t.name for t in config.targets if matches(t.inputs, path) and not t.always)
    if any(not config.target(n).fallback for n in names):  # a fallback target takes only what no other claims
        names = tuple(n for n in names if not config.target(n).fallback)
    if names:  # a tier: full target is picked by its own paths only; its other inputs wait for the full tier
        return 'targets', tuple(n for n in names if not config.target(n).full_only
                                or matches(config.target(n).paths, path))
    if matches(config.no_tests, path):
        return 'no_tests', ()
    return 'unmatched', ()


def select(config: Config, paths: Sequence[str]) -> Selection:
    full = False
    forced: list[str] = []
    hit: set[str] = set()
    for path in paths:
        category, names = _category(config, path)
        if category == 'full_on':
            full = True
        elif category == 'unmatched':
            if path not in forced:
                forced.append(path)
        hit.update(names)
    hit.update(t.name for t in config.targets if t.always and any(matches(t.inputs, p) for p in paths))
    if full:
        return Selection(True, tuple(t.name for t in config.targets), {}, tuple(forced))
    reason = 'no changed path matches its paths or inputs' if paths else 'nothing changed'
    return Selection(False, tuple(t.name for t in config.targets if t.name in hit),
                     {t.name: ('inputs changed: waits for the full tier (tier: full)' if t.full_only else reason)
                      for t in config.targets if t.name not in hit}, (), tuple(forced))


# --- running --------------------------------------------------------------------------------------------------------

TAIL_LINES = 20        # a FAIL prints its log's last lines
FAIL_CONTEXT_LINES = 4  # and each failing test's name line (below) with the lines before it: its error block
FAIL_SHOWN_LINES = 40
FAIL_MARKS = re.compile(r'^\s*(\(fail\)|FAILED |FAIL |not ok |[✗×✘] )')  # bun, pytest, vitest/jest, TAP
SHOWN_SLOWEST = 5      # the output names the slowest five; the record keeps `slowest` (default 10)
BUSY_TIMEOUT_SECONDS = 60
HEAVY_SECONDS = 30                 # a target expected to take this long (median, else its budget) waits for a free machine
CPU_PROBE_TIMEOUT_SECONDS = 10
PAUSED_EXIT = 75
TIMEOUT_BUDGETS = 5                 # default target timeout: 5 x budget_seconds, at least the floor
TIMEOUT_FLOOR_SECONDS = 300
FULL_TIMEOUT_BUDGETS = 2            # default full tier timeout: 2 x budget_minutes, at least the floor
FULL_TIMEOUT_FLOOR_SECONDS = 600


@dataclass
class Outcome:
    name: str                    # a target, or 'full' (the full command)
    word: str                    # PASS, FAIL, CANNOT RUN, PAUSED
    exit: int | None             # None: killed at the timeout, or never started
    seconds: float
    started: datetime
    reason: str | None = None    # 'timeout' (recorded); CANNOT RUN: why (output only)
    test_seconds: float | None = None
    slowest: list[list[Any]] = field(default_factory=list)  # every JUnit testcase [[name, seconds]], slowest first
    log: Path | None = None
    timeout: float | None = None  # the limit it was killed at (output only)
    cpu_percent: float | None = None  # machine CPU as it started: a slow run under load explains itself
    peak_rss_bytes: int | None = None  # peak resident memory of the command (testing_peak): None when unknown
    processes: int | None = None  # processes it started, itself included (testing_job): None when not counted
    workers: dict[str, Any] | None = None  # fewer pytest workers than asked: {asked, used, why} (testing_budget)


def junit_times(path: Path) -> tuple[float | None, list[list[Any]]]:
    """A JUnit file's test seconds (the testcases' sum) and its testcases slowest first; (None, []) when missing,
    unreadable or empty."""
    try:
        tree = ElementTree.parse(path)
    except (OSError, ElementTree.ParseError):
        return None, []
    cases: list[list[Any]] = []
    for case in tree.getroot().iter('testcase'):
        try:
            seconds = float(case.get('time') or '')
        except ValueError:
            continue
        if math.isfinite(seconds) and seconds >= 0:
            name, group = case.get('name') or '?', case.get('classname')
            cases.append([f'{group}::{name}' if group else name, round(seconds, 3)])
    if not cases:
        return None, []
    cases.sort(key=lambda case: -case[1])  # stable: file order among equals
    return round(sum(case[1] for case in cases), 3), cases


def junit_ran_nothing(path: Path) -> bool:
    """A readable JUnit report holding no testcase at all: the runner collected nothing. A missing or unreadable
    report is not this (a target may fail before writing it)."""
    try:
        return next(ElementTree.parse(path).getroot().iter('testcase'), None) is None
    except (OSError, ElementTree.ParseError):
        return False


def junit_all_skipped(path: Path) -> bool:
    """A readable JUnit report whose every testcase (one at least) was skipped: an optional tool was missing."""
    try:
        cases = list(ElementTree.parse(path).getroot().iter('testcase'))
    except (OSError, ElementTree.ParseError):
        return False
    return bool(cases) and all(case.find('skipped') is not None for case in cases)


def run_command(name: str, argv: Sequence[str], root: Path, work: Path, timeout: float, junit: bool,
                env: Mapping[str, str] | None = None, workers: int | None = None) -> Outcome:
    """Runs one command from the root, output to work/logs/<name>-<pid>-<epoch ms>.log; past timeout it is killed
    with its children.
    PASS on exit 0, PAUSED on 75, else FAIL; CANNOT RUN when the program is missing or will not start."""
    started = now_utc()
    stem = f'{name}-{os.getpid()}-{int(time.time() * 1000)}'  # one file per run: parallel runs never share one
    junit_path = work / 'junit' / f'{stem}.xml' if junit else None
    # Per target, under the system temp folder: tests guarding real data accept only temp paths (sessions_files).
    basetemp = Path(tempfile.gettempdir()) / 'sinter-tests' / work.name / name
    if any('{basetemp}' in element for element in argv):
        basetemp.parent.mkdir(parents=True, exist_ok=True)  # pytest makes --basetemp without parents
    resolved = resolve_argv(argv, os.environ, junit_path, root, basetemp)
    if resolved is None:
        return Outcome(name, 'CANNOT RUN', None, 0.0, started, _cannot_start_reason(argv, os.environ))
    command, extra_env = testing_budget.with_workers(resolved[0], workers), resolved[1]  # -n: the launch only
    log_path = work / 'logs' / f'{stem}.log'
    try:
        log = open(log_path, 'wb')
    except OSError as err:
        return Outcome(name, 'CANNOT RUN', None, 0.0, started, f'cannot write its log: {err}')
    clock = time.monotonic()
    with log:  # closed before the log is read back
        try:
            proc, counter = testing_job.start(command, cwd=root, stdin=subprocess.DEVNULL, stdout=log,
                                              stderr=subprocess.STDOUT, env={**os.environ, **extra_env, **(env or {})},
                                              **test_popen_kwargs(os.environ))
        except OSError as err:
            return Outcome(name, 'CANNOT RUN', None, 0.0, started, f'cannot start {command[0]}: {err}')
        peak: int | None = None
        processes: int | None = None
        try:
            code: int | None
            code, peak = wait_with_peak(proc, timeout)
            processes = counter.total() if counter else None
        except subprocess.TimeoutExpired:
            kill_tree(proc)  # taskkill /T or killpg, then reaps it
            code = None
        finally:
            if counter:
                counter.close()
    seconds = round(time.monotonic() - clock, 3)
    test_seconds, slowest = junit_times(junit_path) if junit_path is not None else (None, [])
    if code is None:
        word, reason = 'FAIL', 'timeout'
    else:
        word, reason = ('PASS' if code == 0 else 'PAUSED' if code == PAUSED_EXIT else 'FAIL'), None
        if word == 'PASS' and junit_path is not None and junit_ran_nothing(junit_path):
            word, reason = 'FAIL', 'no tests'  # exit 0 with nothing run proves nothing, and is never reused
        elif word == 'PASS' and junit_path is not None and junit_all_skipped(junit_path):
            reason = 'all skipped'  # PASS: a machine without the tool still lands; never reused (testing_records)
    return Outcome(name, word, code, seconds, started, reason, test_seconds, slowest, log_path,
                   timeout if code is None else None, peak_rss_bytes=peak, processes=processes)


def _log_lines(path: Path | None) -> list[str]:
    try:
        return path.read_bytes().decode('utf-8', errors='replace').splitlines() if path else []
    except OSError:
        return []


def _log_tail(path: Path | None) -> list[str]:
    return _log_lines(path)[-TAIL_LINES:]


def _log_failures(path: Path | None) -> list[str]:
    """The failing tests' name lines above the tail, each with the lines before it (a runner prints the error
    first): a CI log shows the last lines only, and the failing name has often scrolled out of them."""
    lines = _log_lines(path)
    above = lines[:-TAIL_LINES] if len(lines) > TAIL_LINES else []
    shown: list[str] = []
    taken = -1  # last index already shown
    for index, line in enumerate(above):
        if FAIL_MARKS.match(line):
            start = max(taken + 1, index - FAIL_CONTEXT_LINES)
            shown.extend(above[start:index + 1])
            taken = index
        if len(shown) >= FAIL_SHOWN_LINES:
            shown.append('... more failing tests: see the log')
            break
    return shown


def _busy_gate(env: Mapping[str, str], argv: Sequence[str]) -> testing_budget.Gate:
    """Pause, fewer pytest workers, or go (testing_budget.gate): `sessions.py busy --json` plus free memory. No
    sessions skill, or no answer: go as asked."""
    resolved = resolve_argv(argv, env, Path('junit.xml'), None, Path('basetemp'))  # -n read as it will launch
    return testing_budget.gate(_busy_load(env), resolved[0] if resolved else argv)


def _busy_load(env: Mapping[str, str]) -> dict[str, Any]:
    """`sessions.py busy --json` now (the reading a pause rests on); {} when that skill is absent or does not answer."""
    script = _sessions_script(env)
    if not script.is_file():
        return {}
    try:
        done = subprocess.run([sys.executable, str(script), 'busy', '--json'], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=BUSY_TIMEOUT_SECONDS)
        found = json.loads(done.stdout.decode('utf-8', 'replace'))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}
    return found if isinstance(found, dict) else {}


def _paused_line(unit: str, reason: str) -> dict[str, Any]:
    """The run record's pause line: which unit waited, why (the busy text), and the load reading then."""
    return {'kind': 'paused', 'time': stamp(now_utc()), 'unit': unit, 'reason': reason, 'load': _busy_load(os.environ),
            'who': _who()}


LOCK_GRACE_SECONDS = 60
LOCK_PENDING_TRIES = 40      # a delete-pending lock (Windows): this many waits of LOCK_PENDING_SECONDS, then held
LOCK_PENDING_SECONDS = 0.05


def _pid_running(pid: int) -> bool:
    """Is this process alive? Unsure = True: the age rule then decides. A reused pid reads as alive: age again."""
    if pid <= 0:
        return True
    if os.name == 'nt':
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return kernel.GetLastError() == 5  # access denied: it exists; not found (87): ended
        try:
            code = ctypes.c_ulong()
            if not kernel.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code)):
                return True
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # PermissionError: it exists
    return True


def _lock_holder_ended(holder: str) -> bool:
    match = re.fullmatch(r'pid (\d+)', holder)
    return bool(match) and not _pid_running(int(match.group(1)))


def _take_lock(folder: Path, unit: str, timeout: float) -> str | None:
    """One run of a target at a time on this machine: locks/<unit>.lock, created exclusively. None = taken; else who
    holds it. A lock whose holder pid has ended, or older than the longer of this timeout and the holder's own (a run
    with fewer workers stretches it) plus a grace, is a dead run's: replaced."""
    path = folder / 'locks' / f'{unit}.lock'
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        attempts, pending = 2, 0
        while attempts > 0:
            try:
                descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except PermissionError:
                # Windows: the last holder's lock is delete-pending, so the create is refused though nobody holds it
                # The file still there: wait for it to go, bounded. No file: a real fault, run without a lock.
                if not os.path.lexists(path):
                    raise
                pending += 1
                if pending > LOCK_PENDING_TRIES:
                    return 'another run'
                time.sleep(LOCK_PENDING_SECONDS)
                continue
            except FileExistsError:
                attempts -= 1
                try:
                    age = time.time() - path.stat().st_mtime
                    text = path.read_text(encoding='utf-8', errors='replace').strip()
                except OSError:
                    continue  # released between the two calls
                holder = text.splitlines()[0] if text else 'another run'
                held_for = max([timeout, *(int(found) for found in re.findall(r'^timeout (\d+)$', text, re.M))])
                if age <= held_for + LOCK_GRACE_SECONDS and not _lock_holder_ended(holder):
                    return holder
                try:
                    path.unlink()
                except OSError:
                    return holder
                continue
            with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
                handle.write(f'pid {os.getpid()}\ntimeout {math.ceil(timeout)}')
            return None
    except OSError:
        return None  # a record folder that cannot take a lock: run without one, as without a record
    return 'another run'


def _release_lock(folder: Path, unit: str) -> None:
    try:
        (folder / 'locks' / f'{unit}.lock').unlink()
    except OSError:
        pass


def _start_cpu_probe(env: Mapping[str, str]) -> subprocess.Popen | None:
    """`sessions.py busy --json` alongside the run: asked in the background, so the tests never wait for its sample.
    None without that skill: the run records no load."""
    script = _sessions_script(env)
    if not script.is_file():
        return None
    try:
        return subprocess.Popen([sys.executable, str(script), 'busy', '--json'], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **tree_popen_kwargs())
    except OSError:
        return None


def _read_cpu_probe(probe: subprocess.Popen | None) -> float | None:
    """The probe's CPU percent; None for any failure: load is a note, never a reason to fail a run."""
    if probe is None:
        return None
    try:
        output = probe.communicate(timeout=CPU_PROBE_TIMEOUT_SECONDS)[0]
        found = json.loads(output.decode('utf-8', 'replace'))
    except subprocess.TimeoutExpired:
        kill_tree(probe)
        return None
    except ValueError:
        return None
    return _number(found.get('cpu')) if isinstance(found, dict) else None


@dataclass
class RunPlan:
    full: bool
    scope: str                          # what changed and what it selects (the head line)
    notes: list[str]
    units: list[str]                    # run order; 'full' = the full command
    reused: dict[str, Mapping[str, Any]]  # unit -> the passed record it reuses (a reused tier shares one)
    not_running: dict[str, str]
    forced: tuple[str, ...]
    entries: dict[str, str] | None
    extras: str
    full_id: str | None
    target_ids: dict[str, str | None]
    uncovered: tuple[str, ...] = ()     # unmatched changed paths no target covers: reported, exit 2
    error: str | None = None            # the changes cannot be listed: exit 2, never the full tier
    nothing_to_test: bool = False       # paths changed that no target reads: run nothing, exit 0
    partial_reuse: bool = False         # a full tier that reuses some targets one by one (no whole-tier pass)
    touched: tuple[str, ...] = ()       # the changed paths (--since, --files): their size flags print and record
    size_flags: list[dict[str, Any]] = field(default_factory=list)  # testing_sizes.flagged: {path, lines, status}


def plan_run(config: Config, root: Path, records: Sequence[Mapping[str, Any]], args: argparse.Namespace,
             now: datetime) -> RunPlan:
    """Selection, content ids and reuse; runs nothing."""
    notes: list[str] = []
    passed_full = [r for r in records if r.get('kind') == 'run' and r.get('target') == 'full'
                   and r.get('passed') is True and isinstance(r.get('head'), str)]
    last_head = passed_full[-1]['head'] if passed_full else None
    full, names, source = bool(args.full), [], ''
    forced: tuple[str, ...] = ()
    uncovered: tuple[str, ...] = ()
    error: str | None = None
    changed_count = 0
    touched: tuple[str, ...] = ()
    not_running: dict[str, str] = {}
    if args.full:
        scope = 'full tier (--full)'
    elif getattr(args, 'target', None):
        names = list(args.target)
        scope, source = f'target {", ".join(names)} (--target)', '--target'
        not_running = {t.name: 'not named by --target' for t in config.targets if t.name not in names}
    elif args.since is None and args.files is None:  # a bare `run` guessed a base: the last full run, whatever it was
        error = 'nothing picked'
        scope = 'nothing picked'
    else:
        changed = changed_paths(root, args.since, args.files, last_head)
        if changed is None:
            error = no_changes_reason(root, args.since, args.files, last_head)
            scope = f'cannot tell what changed: {error}'
        else:
            selection = select(config, changed.paths)
            source = 'from --files' if changed.source == 'files' else changed.source
            count = changed_count = len(changed.paths)
            touched = changed.paths
            scope = f'{count} changed path{"" if count == 1 else "s"} {source}'
            if selection.full:
                full, forced = True, selection.forced_full_by
                shown = ', '.join(forced[:3]) + (', ...' if len(forced) > 3 else '')
                scope += f'; full tier: {f"unmatched {shown}" if forced else "a full_on path changed"}'
            else:
                names, not_running = list(selection.targets), dict(selection.not_running)
                uncovered = selection.uncovered
                if uncovered:
                    scope += f'; {len(uncovered)} not covered by any target'
    entries = tree_entries(root)
    if args.plan and config.tool_versions:  # a dry run runs none of a project's commands; the id needs their output
        notes.append('tool_versions not checked: --plan runs no command, so no id and nothing shows as reused')
        identified = None
    else:
        identified = entries
    extras = extras_text(config, root) if identified is not None else ''
    fid = full_id(config, identified, extras) if identified is not None else None
    tids = {t.name: target_id(config, t, identified, extras) if identified is not None else None for t in config.targets}
    if entries is None:
        notes.append('no content id (git failed, or a submodule or nested repository changed): nothing is reused')
    reuse = not args.fresh
    nothing_to_test = False
    if not full and not names and not uncovered and error is None:  # only from --since / --files
        if changed_count == 0:  # no changed path: usually a wrong base, and green would hide untested code
            error = f'nothing changed {source}: nothing to test; if code changed, the base is wrong'
        else:  # paths changed that no target reads: nothing can be affected, nothing is proven
            nothing_to_test = True
            not_running = {t.name: ('inputs changed: waits for the full tier (tier: full)' if t.full_only
                                                        else 'no changed path reaches it')
                           for t in config.targets}
    reused: dict[str, Mapping[str, Any]] = {}
    partial_reuse = False
    if full:
        excepted = set(args.except_names or ())  # only with --full --no-record and no full command (except_problem)
        units = ['full', *config.beside] if config.full.command is not None \
            else [t.name for t in config.targets if t.name not in excepted]
        record = full_reuse(config, records, fid, tids, now) if reuse else None
        reused = dict.fromkeys(units, record) if record is not None else {}
        not_running = {t.name: 'left out (--except)' for t in config.targets if t.name in excepted}
        if record is None and reuse and config.full.command is None:  # a target with a pass on this code is not rerun
            for unit in units:
                found = target_reuse(config, records, unit, tids.get(unit), now)
                if found is not None:
                    reused[unit] = found
            partial_reuse = bool(reused)
    else:
        units = names
        for name in names:
            found = target_reuse(config, records, name, tids[name], now) if reuse else None
            if found is not None:
                reused[name] = found
    return RunPlan(full, scope, notes, units, reused, not_running, tuple(forced), entries, extras, fid, tids, uncovered, error, nothing_to_test, partial_reuse,
                   touched)


def except_problem(config: Config, args: argparse.Namespace) -> str | None:
    """Why --except cannot run, else None. CI only: never recorded, since the full line's covers_ids would mark the
    excepted targets covered; a full command runs as one unit, so nothing inside it can be left out."""
    names = args.except_names or ()
    if not names:
        return None
    if not args.full:
        return '--except needs --full: it leaves targets out of the full tier'
    if not args.no_record:
        return '--except needs --no-record: a recorded full line would mark the excepted targets covered'
    if config.full.command is not None:
        return '--except needs a full tier made of targets: this map has a full command'
    known = {t.name for t in config.targets}
    unknown = [name for name in names if name not in known]
    if unknown:
        return f'--except: no target named {", ".join(unknown)}'
    return None


def _unit_command(config: Config, unit: str) -> tuple[tuple[str, ...], bool]:
    if unit == 'full':
        return config.full.command or (), config.full.junit
    target = config.target(unit)
    return target.command, target.junit


def _timeout(config: Config, unit: str) -> float:
    """timeout_seconds, else a default that catches a hang, never load noise (a 15 s suite was killed at 40 s on a
    loaded machine): a target max(5 x budget, 300 s), the full tier max(2 x budget, 600 s); a target without a
    budget: the full tier's."""
    full_default = max(FULL_TIMEOUT_BUDGETS * config.full.budget_minutes * 60, FULL_TIMEOUT_FLOOR_SECONDS)
    if unit == 'full':
        return config.full.timeout_seconds or full_default
    target = config.target(unit)
    if target.timeout_seconds:
        return target.timeout_seconds
    if not target.budget_seconds:
        return full_default
    return max(TIMEOUT_BUDGETS * target.budget_seconds, TIMEOUT_FLOOR_SECONDS)


def _expected(records: Sequence[Mapping[str, Any]], unit: str) -> float | None:
    """Median wall seconds of the unit's last 10 passed runs ('full': the whole tier's); None without history."""
    seconds = [s for r in records if r.get('kind') == 'run' and r.get('target') == unit and r.get('passed') is True
               and not r.get('reused') and (s := _number(r.get('seconds'))) is not None][-SLOWER_HISTORY:]
    return round(statistics.median(seconds), 3) if seconds else None


def _is_heavy(config: Config, records: Sequence[Mapping[str, Any]], unit: str, full: bool) -> bool:
    """Worth asking the machine first: the full tier, or a target whose median (else budget) seconds reach HEAVY_SECONDS."""
    if full:
        return True
    expected = _expected(records, unit)
    if expected is None:
        expected = config.target(unit).budget_seconds
    return expected is not None and expected >= HEAVY_SECONDS


# --- CLI ------------------------------------------------------------------------------------------------------------

REVIEW_CHECKS = {'findings': testing_findings, 'done-when': testing_done_when, 'models': testing_models,
                 'escapes': testing_escapes}  # read-only
MODULE_COMMANDS = {'sizes': testing_sizes, 'turn': testing_turn, **REVIEW_CHECKS}  # each: add_parser, command


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='testing.py', description='Run the tests a change can affect; reuse a '
                                     'passed run on identical content.')
    commands = parser.add_subparsers(dest='command', required=True, metavar='command')
    run = commands.add_parser('run', help='run the selected tests (default: since the last passed full run)')
    pick = run.add_mutually_exclusive_group()
    pick.add_argument('--since', metavar='REF', help='paths changed since REF, dirty and untracked included')
    pick.add_argument('--files', nargs='+', metavar='P', help='these changed paths')
    pick.add_argument('--full', action='store_true', help='the full tier')
    pick.add_argument('--target', nargs='+', metavar='NAME', help='exactly these targets: no selection, no full-tier fallback')
    pick.add_argument('--one', nargs=2, metavar=('TARGET', 'TEST'),
                      help="one named test through the target's `one` command: never escalates, reuses and records nothing")
    run.add_argument('--fresh', action='store_true', help='reuse nothing')
    run.add_argument('--plan', action='store_true', help='print selection, reuse and expected time; run nothing')
    run.add_argument('--no-record', action='store_true', help='write no record (CI)')
    run.add_argument('--except', dest='except_names', nargs='+', metavar='NAME',
                     help='with --full --no-record: leave these targets out (CI: targets a runner cannot run)')
    run.add_argument('--json', action='store_true', help='one JSON object on stdout')
    status = commands.add_parser('status', help='last runs, timings and flags')
    status.add_argument('--json', action='store_true', help='one JSON object on stdout')
    status.add_argument('--all', action='store_true', help='every project recorded on this machine')
    check = commands.add_parser('check-map', help="every file's category; exit 1 when any is unmatched")
    check.add_argument('--tracked', action='store_true', help='tracked files only (ignore untracked)')
    commands.add_parser('checked', help='record a routine check')
    for module in MODULE_COMMANDS.values():
        module.add_parser(commands)
    return parser


def _listed_paths(root: Path, untracked: bool) -> list[str] | None:
    tracked = _git(root, 'ls-files', '-z')
    if tracked is None:
        return None
    paths = set(_nul_split(tracked))
    if untracked:
        others = _git(root, 'ls-files', '-z', '--others', '--exclude-standard')
        if others is None:
            return None
        paths.update(_nul_split(others))
    return sorted(_outside_agent_worktrees(paths))


def _folder_group(path: str) -> str:
    folders = path.split('/')[:-1][:2]
    return '/'.join(folders) + '/' if folders else './'


def _check_map(tracked_only: bool) -> int:
    root = repo_root(Path.cwd())
    if root is None:
        print('check-map: not inside a git repository', file=sys.stderr)
        return 2
    try:
        config = load_config(root)
    except ConfigError as err:
        print(err, file=sys.stderr)
        return 2
    paths = _listed_paths(root, untracked=not tracked_only)
    if paths is None:
        print('check-map: git could not list the files', file=sys.stderr)
        return 2
    counts = dict.fromkeys(('full_on', 'targets', 'no_tests', 'unmatched'), 0)
    per_target = dict.fromkeys((t.name for t in config.targets), 0)
    groups: dict[str, list[str]] = {}
    for path in paths:
        category, names = _category(config, path)
        counts[category] += 1
        for name in names:
            per_target[name] += 1
        if category == 'unmatched':
            groups.setdefault(_folder_group(path), []).append(path)

    print(f'check-map: {len(paths)} paths ({"tracked" if tracked_only else "tracked + untracked"})')
    print(f'  full_on   {counts["full_on"]}')
    detail = ', '.join(f'{name} {count}' for name, count in per_target.items())
    print(f'  targets   {counts["targets"]}' + (f' ({detail})' if detail else ''))
    print(f'  no_tests  {counts["no_tests"]}')
    print(f'  unmatched {counts["unmatched"]}')
    always = [t.name for t in config.targets if t.always]
    if always:
        print(f'  always    {", ".join(always)} (run on any change; map no path)')
    if groups:
        print("UNMATCHED (each forces the full tier: add it to a target's paths, full_on or no_tests):")
        for group, members in sorted(groups.items()):
            noun = 'path' if len(members) == 1 else 'paths'
            sample = ', '.join(members[:3]) + (', ...' if len(members) > 3 else '')
            print(f'  {group}  {len(members)} {noun}: {sample}')
    if config.full.command is None:
        print('no full command: the full tier runs every target')
    elif config.beside:
        print(f'beside the full command: {", ".join(config.beside)} (not in full.covers: the full tier runs them too)')
    else:
        print('beside the full command: none (full.covers covers every target)')
    return 1 if groups else 0


class _Report:
    """Quiet human lines as they happen, or one JSON object at the end (--json)."""

    def __init__(self, as_json: bool):
        self.as_json = as_json
        self.data: dict[str, Any] = {'scope': '', 'notes': [], 'full': False, 'selected': [], 'reused': [],
                                     'not_running': {}, 'results': [], 'flags': None, 'recorded': False, 'exit': 0}

    def say(self, text: str) -> None:
        if not self.as_json:
            print(text, flush=True)

    def note(self, text: str) -> None:
        self.data['notes'].append(text)
        self.say(text)

    def result(self, outcome: Outcome, keep_log: bool) -> None:
        self.data['results'].append({
            'name': outcome.name, 'outcome': outcome.word, 'seconds': outcome.seconds, 'exit': outcome.exit,
            'reason': outcome.reason, 'test_seconds': outcome.test_seconds, 'slowest': outcome.slowest[:SHOWN_SLOWEST],
            'log': str(outcome.log) if keep_log and outcome.log else None})
        if outcome.word == 'CANNOT RUN':
            return  # said before the runs
        # A timeout names its cause: on a loaded machine it is not a test failure.
        detail = f'timed out after {outcome.timeout or 0:g} s: raise timeout_seconds if the machine was busy' \
            if outcome.reason == 'timeout' else 'ran no tests: its JUnit report holds no testcase' \
            if outcome.reason == 'no tests' else f'exit {outcome.exit}'
        self.say(f'{outcome.word:<11}{outcome.name}  {_seconds_text(outcome.seconds)}'
                 + (f'  {detail}' if outcome.word != 'PASS' else '  (all skipped: nothing proven)'
                    if outcome.reason == 'all skipped' else ''))
        if outcome.slowest:
            self.say(' ' * 11 + 'slowest: ' + ', '.join(f'{n} {_seconds_text(s)}'
                                                         for n, s in outcome.slowest[:SHOWN_SLOWEST]))
        if outcome.word == 'FAIL':
            if keep_log and outcome.log:
                self.say(f'  log: {outcome.log}')
            failing = _log_failures(outcome.log)
            if failing:
                self.say('  failing tests (above the tail):')
                for line in failing:
                    self.say(f'  | {line}')
                self.say('  tail:')
            for line in _log_tail(outcome.log):
                self.say(f'  | {line}')

    def finish(self, code: int) -> int:
        self.data['exit'] = code
        if self.as_json:
            print(json.dumps(self.data, indent=2))
        return code


def _run(args: argparse.Namespace) -> int:
    turn = testing_turn.Turn()
    try:
        return _run_turn(args, turn)
    finally:
        turn.release()  # after the record lines and status: a waiting run reuses them


def _turn_or_holder(turn: testing_turn.Turn, config: Config, root: Path, records: Sequence[Mapping[str, Any]],
                    plan: RunPlan, report: _Report) -> str | None:
    """A heavy unit that can start: the machine's test turn, before anything runs. None: go ahead; else its holder."""
    heavy, expected = False, 0.0
    for unit in (unit for unit in plan.units if unit not in plan.reused):
        argv, junit = _unit_command(config, unit)
        if resolve_argv(argv, os.environ, Path('junit.xml') if junit else None, root, Path('basetemp')) is None:
            continue
        heavy = heavy or _is_heavy(config, records, unit, plan.full)
        if (seconds := _expected(records, unit)) is None:
            seconds = config.full.budget_minutes * 60 if unit == 'full' else config.target(unit).budget_seconds
        expected += seconds or 0.0  # unknown adds nothing: a lower bound
    return testing_turn.take_for(turn, main_root(root), expected, report.note, turn.key) if heavy else \
        turn.drop_reservation()  # light: now, not at release


def _run_turn(args: argparse.Namespace, turn: testing_turn.Turn) -> int:
    report = _Report(args.json)
    root = repo_root(Path.cwd()) or Path.cwd()  # no git: the folder itself (full tier, no reuse)
    keyed = not args.plan and not testing_turn.nested(os.environ)  # a nested run bypasses the queue
    turn.key = testing_turn.worktree_key(root) if keyed else ''  # per worktree: a retry adopts its reservation
    try:
        config = load_config(root)
    except ConfigError as err:
        print(err, file=sys.stderr)
        if args.json:
            print(json.dumps({'exit': 2, 'error': str(err)}))
        return 2
    unknown = [name for name in (getattr(args, 'target', None) or []) if name not in {t.name for t in config.targets}]
    problem = f'--target names no such target: {", ".join(unknown)}' if unknown else except_problem(config, args)
    if problem is not None:
        print(problem, file=sys.stderr)
        if args.json:
            print(json.dumps({'exit': 2, 'error': problem}))
        return 2
    if getattr(args, 'one', None):
        return _run_one(config, root, args, report)
    folder = record_dir(root, os.environ)
    records = read_records(folder)
    now = now_utc()
    plan = plan_run(config, root, records, args, now)
    if plan.error is not None:
        message = f'{plan.error}; pick --since REF, --files, --target NAME or --full'
        print(message, file=sys.stderr)
        if args.json:
            print(json.dumps({'exit': 2, 'error': message}))
        return 2
    plan.size_flags = testing_sizes.flagged(root, plan.touched, config.file_lines)
    sizes_said = [testing_sizes.flag_text(flag, config.file_lines) for flag in plan.size_flags]  # exit unchanged
    if plan.nothing_to_test:
        report.data.update(scope=plan.scope, full=False, selected=[], not_running=plan.not_running,
                           nothing_to_test=True, sizeFlags=plan.size_flags)
        for text in [f'testing.py run: {plan.scope}', *sizes_said]:
            report.say(text)
        report.say('NOTHING TO TEST: no target reads the changed paths (nothing run, nothing proven)')
        for name, why in plan.not_running.items():
            if 'full tier' in why:
                report.say(f'  {name}  {why}')
        return report.finish(0)
    if not args.plan:
        holder = _turn_or_holder(turn, config, root, records, plan, report)
        if holder is not None:
            report.note(testing_turn.paused_note(holder))
            if not args.no_record:
                unit = 'full' if plan.full else next((u for u in plan.units if u not in plan.reused), plan.units[0])
                _append_lines(folder, [_paused_line(unit, f'test turn held ({holder})')])
            return report.finish(PAUSED_EXIT)
        if turn.descriptor is not None:  # the run that held it may have passed the same content
            records = read_records(folder)
            now = now_utc()
            fresh = plan_run(config, root, records, args, now)
            if fresh.error is None and not fresh.nothing_to_test:  # else (base gone, committed meanwhile): as planned
                fresh.size_flags = plan.size_flags
                plan = fresh
    to_run = [unit for unit in plan.units if unit not in plan.reused]
    gates: dict[str, testing_budget.Gate] = {}  # unit -> the machine's answer, asked before it runs
    if plan.full and to_run and not args.plan and not turn.nested:  # --full or a fallback: the same heavy run
        gates[to_run[0]] = _busy_gate(os.environ, _unit_command(config, to_run[0])[0])
        busy = gates[to_run[0]].pause
        if busy is not None:
            report.note(f'PAUSED: the machine is busy ({busy}): the full tier waits for a free machine')
            if not args.no_record:
                _append_lines(folder, [_paused_line('full', busy)])
            return report.finish(PAUSED_EXIT)
    cannot: dict[str, str] = {}
    for unit in to_run:
        argv, junit = _unit_command(config, unit)
        if resolve_argv(argv, os.environ, Path('junit.xml') if junit else None, root, Path('basetemp')) is None:
            cannot[unit] = _cannot_start_reason(argv, os.environ)

    report.data.update(scope=plan.scope, full=plan.full, selected=plan.units, not_running=plan.not_running,
                       sizeFlags=plan.size_flags)
    report.say(f'testing.py run: {plan.scope}; {len(to_run)} to run, {len(plan.reused)} reused, '
               f'{len(plan.not_running)} not running')
    for text in plan.notes:
        report.note(text)
    for text in sizes_said:
        report.say(text)
    seen: set[int] = set()
    for unit in plan.units:
        record = plan.reused.get(unit)
        if record is not None:
            report.data['reused'].append({'name': unit, 'time': record.get('time'), 'head': record.get('head'),
                                          'who': record.get('who')})
            if plan.full and not plan.partial_reuse and id(record) not in seen:
                labels = ['full command' if u == 'full' else u for u in plan.units]
                report.say(f'{"REUSED":<11}full tier: {", ".join(labels)}  {_reuse_text(record, now)}')
            elif not plan.full or plan.partial_reuse:
                report.say(f'{"REUSED":<11}{unit}  {_reuse_text(record, now)}')
            seen.add(id(record))
        elif unit in cannot:
            report.say(f'{"CANNOT RUN":<11}{unit}  ({cannot[unit]})')
        else:
            expected = f'  expected {_seconds_text(_expected(records, unit))}' if args.plan else ''
            report.say(f'{"RUN":<11}{unit}{expected.replace("?", "unknown")}')
    if plan.uncovered:
        report.say('NOT COVERED (no target reads these; add them to the map, or run --full): '
                   + ', '.join(plan.uncovered[:8]) + (f', ... ({len(plan.uncovered)})' if len(plan.uncovered) > 8 else ''))
    report.say('NOT RUNNING:' + ('' if plan.not_running else ' none'))
    for name, why in plan.not_running.items():
        report.say(f'  {name}  {why}')
    if args.plan:
        if plan.full:
            total = _expected(records, 'full') if to_run else 0.0
        else:
            each = [_expected(records, unit) for unit in to_run if unit not in cannot]
            total = None if None in each else sum(e or 0.0 for e in each)
        for note in testing_turn.plan_notes(os.environ):
            report.say(note)
        report.say(f'plan: nothing run or recorded; expected {_seconds_text(total).replace("?", "unknown")}')
        return report.finish(0)

    recordable = not args.no_record
    with tempfile.TemporaryDirectory(prefix='sinter-tests-') as temp:
        work = folder
        try:
            if not recordable or not to_run:
                raise OSError('no record folder needed')
            for sub in ('logs', 'junit'):
                (folder / sub).mkdir(parents=True, exist_ok=True)
        except OSError:
            work = Path(temp)  # --no-record or an unwritable record: logs and JUnit go to a temp folder
            recordable = recordable and not to_run
            for sub in ('logs', 'junit'):
                (work / sub).mkdir(exist_ok=True)
        outcomes: dict[str, Outcome] = {}

        def paused(note: str, unit: str, reason: str) -> int:
            """Stop for a busy machine; a targeted run keeps the targets that already ran (the rerun reuses them)."""
            report.note(note)
            if recordable:
                done = [u for u in to_run if u in outcomes and outcomes[u].word in ('PASS', 'FAIL')]
                lines = [*_record_lines(config, root, plan, done, outcomes, report, tier_line=False, fresh=args.fresh),
                         _paused_line(unit, reason)]
                if _append_lines(folder, lines):
                    rebuild_status(folder, config, main_root(root), now)
            return report.finish(PAUSED_EXIT)

        for index, unit in enumerate(to_run):
            if unit in cannot:
                outcome = Outcome(unit, 'CANNOT RUN', None, 0.0, now_utc(), cannot[unit])
            else:
                argv, junit = _unit_command(config, unit)
                if unit not in gates and _is_heavy(config, records, unit, plan.full) and not turn.nested:
                    gates[unit] = _busy_gate(os.environ, argv)
                    if (busy := gates[unit].pause) is not None:
                        return paused(f'PAUSED: the machine is busy ({busy}): {unit} waits for a free machine', unit, busy)
                gate = gates.get(unit, testing_budget.GO)
                if (fewer := gate.note(unit)) is not None:
                    report.note(fewer)
                timeout = _timeout(config, unit) * gate.scale
                locked = work == folder  # no record folder, no machine-wide lock
                holder = _take_lock(folder, unit, timeout) if locked else None
                if holder is not None:
                    return paused(f'PAUSED: {unit} is already running ({holder}): rerun when that run ends', unit,
                                  f'already running ({holder})')
                probe = _start_cpu_probe(os.environ) if recordable else None
                try:
                    outcome = run_command(unit, argv, root, work, timeout, junit, turn.child_env(), gate.workers)
                finally:
                    if locked:
                        _release_lock(folder, unit)
                outcome.cpu_percent, outcome.workers = _read_cpu_probe(probe), gate.record
                if outcome.word == 'CANNOT RUN':
                    report.say(f'{"CANNOT RUN":<11}{unit}  ({outcome.reason})')
            outcomes[unit] = outcome
            report.result(outcome, keep_log=work == folder)
            if outcome.word == 'PAUSED':  # the machine asked to wait: stop at once
                return paused(f'PAUSED: {unit} exited {PAUSED_EXIT}; later targets not run', unit, f'exited {PAUSED_EXIT}')
            if outcome.word == 'FAIL' and outcome.reason == 'timeout':  # a hang or a starved machine: more runs add load
                skipped = [u for u in to_run[index + 1:] if u not in cannot]
                if skipped:
                    report.note(f'STOPPED: {unit} timed out; not run: {", ".join(skipped)}')
                    del to_run[index + 1:]
                break
        lines = _record_lines(config, root, plan, to_run, outcomes, report, fresh=args.fresh)

    main_folder = main_root(root)
    if recordable and (not lines or _append_lines(folder, lines)):
        status = rebuild_status(folder, config, main_folder, now)
        report.data['recorded'] = bool(lines)
    else:
        if not args.no_record:
            report.note(f'not recorded: the record folder cannot be written ({folder})')
        status = _status_from([*records, *lines], config, main_folder, now)
    report.data['flags'] = status['flags']

    words = [outcome.word for outcome in outcomes.values()]
    code = 1 if 'FAIL' in words else 3 if 'CANNOT RUN' in words else 0
    proved = bool(plan.units) and all(u in plan.reused or (u in outcomes and outcomes[u].word == 'PASS')
                                      for u in plan.units)
    if code == 0 and plan.uncovered:  # a path no target covers is never green
        code = 2
    elif code == 0 and not proved:  # never green with nothing run or reused
        report.note('nothing ran or was reused for this code')
        code = 1
    counts = ', '.join(f'{words.count(word)} {word.lower()}' for word in ('PASS', 'FAIL', 'CANNOT RUN')
                       if word in words)
    flags = _flag_texts(status['flags'])
    report.say(f'total {_seconds_text(sum(o.seconds for o in outcomes.values()))}: '
               f'{counts + ", " if counts else ""}{len(plan.reused)} reused; flags: '
               + ('; '.join(flags) if flags else 'none'))
    return report.finish(code)


def _run_one(config: Config, root: Path, args: argparse.Namespace, report: _Report) -> int:
    """`run --one TARGET TEST`: one test through the target's `one` command. No selection, no full-tier fallback, no
    reuse, no record (a one-test pass says nothing about the target's code)."""
    name, test = args.one
    target = next((t for t in config.targets if t.name == name), None)
    problem = (f'--one names no such target: {name}' if target is None
               else f'target {name} has no "one" command in the map' if target.one is None else None)
    if problem is not None:
        print(problem, file=sys.stderr)
        if args.json:
            print(json.dumps({'exit': 2, 'error': problem}))
        return 2
    argv = [element.replace('{test}', test) for element in target.one or ()]
    report.data.update(scope=f'one test {test} via target {name} (--one)', full=False, selected=[name], not_running={})
    report.say(f'testing.py run: one test {test} via target {name}; nothing reused or recorded')
    if resolve_argv(argv, os.environ, None, root) is None:
        outcome = Outcome(name, 'CANNOT RUN', None, 0.0, now_utc(), _cannot_start_reason(argv, os.environ))
        report.say(f'{"CANNOT RUN":<11}{name}  ({outcome.reason})')
        return report.finish(3)
    with tempfile.TemporaryDirectory(prefix='sinter-tests-') as temp:
        work = Path(temp)
        for sub in ('logs', 'junit'):
            (work / sub).mkdir(exist_ok=True)
        outcome = run_command(name, argv, root, work, _timeout(config, name), False)
        report.result(outcome, keep_log=False)
    return report.finish(1 if outcome.word == 'FAIL' else 3 if outcome.word == 'CANNOT RUN'
                         else PAUSED_EXIT if outcome.word == 'PAUSED' else 0)


def _record_lines(config: Config, root: Path, plan: RunPlan, to_run: Sequence[str],
                  outcomes: Mapping[str, Outcome], report: _Report, tier_line: bool = True,
                  fresh: bool = False) -> list[dict[str, Any]]:
    """A line per executed target, and a full line when the full tier executed a command. An id whose content
    changed while the tests ran (another session's edit) is recorded as None: that run is never reused."""
    executed = [outcomes[u] for u in to_run if outcomes[u].word in ('PASS', 'FAIL')]
    whole = next(iter(plan.reused.values())) if tier_line and plan.full and not plan.partial_reuse \
        and not to_run and plan.reused else None  # the passed full line a --full run reused whole
    if not executed and not (tier_line and plan.full and plan.partial_reuse) and whole is None:
        return []
    fid, tids = None, dict.fromkeys(plan.target_ids)
    if plan.entries is not None:
        after = tree_entries(root)
        if after is not None:
            fid = plan.full_id if full_id(config, after, plan.extras) == plan.full_id else None
            tids = {n: i if target_id(config, n, after, plan.extras) == i else None for n, i in plan.target_ids.items()}
        changed = sorted(n for n, i in plan.target_ids.items() if tids.get(n) != i)
        if changed:
            report.note(f'content changed while the tests ran ({", ".join(changed)}): recorded, never reused')
    head = _one_line(_git(root, 'rev-parse', '-q', '--verify', 'HEAD^{commit}'))
    who, forced = _who(), list(plan.forced)

    def line(target: str, command: Sequence[str], config_hash: str, target_id_: str | None,
             covers: dict[str, Any] | None, outcome: Outcome, passed: bool) -> dict[str, Any]:
        return {'kind': 'run', 'time': stamp(outcome.started), 'head': head, 'target': target,
                'command': list(command), 'config': config_hash, 'target_id': target_id_, 'full_id': fid,
                'covers_ids': covers, 'exit': outcome.exit, 'passed': passed, 'seconds': outcome.seconds,
                'test_seconds': outcome.test_seconds, 'slowest': outcome.slowest[:config.slowest],
                'forced_full_by': forced, 'reason': outcome.reason, 'who': who,
                'cpu_percent': outcome.cpu_percent, 'peak_rss_bytes': outcome.peak_rss_bytes,
                'sizeFlags': plan.size_flags, 'fresh': fresh,
                **({} if outcome.processes is None else {'processes': outcome.processes}),
                **({} if outcome.workers is None else {'workers': outcome.workers})}

    if whole is not None:  # push-main asks for a full line on its exact sha: a reuse on another head records one
        if whole.get('head') == head:
            return []
        covers = {name: {**entry, 'time': pass_time(whole, name)} for name in (whole.get('covers_ids') or {})
                  if (entry := _cover(whole, name)) is not None}  # the executed pass's time: the age cap stays
        reused = line('full', config.full.command or (), config.hashes['full'], None, covers,
                      Outcome('full', 'PASS', 0, 0.0, now_utc(), test_seconds=0.0), True)
        return [{**reused, 'reused': sorted(plan.reused), 'whole_reuse': True}]  # times nothing: status skips it
    lines = [line(o.name, config.target(o.name).command, config.hashes[o.name], tids.get(o.name), None, o,
                  o.word == 'PASS') for o in executed if o.name != 'full']
    if plan.full and tier_line:
        tier = [outcomes[u] for u in to_run]  # the targets run now; the others (partial_reuse) rest on their passes
        passed = all(o.word == 'PASS' for o in tier)
        first_bad = next((o for o in tier if o.word != 'PASS'), None)
        timed = [o.test_seconds for o in executed]
        started = tier[0].started if tier else now_utc()
        summary = Outcome('full', 'PASS' if passed else 'FAIL', 0 if first_bad is None else first_bad.exit,
                          round(sum(o.seconds for o in tier), 3), started,
                          first_bad.reason if first_bad is not None and first_bad.reason == 'timeout'
                          else 'all skipped' if 'full' in outcomes and outcomes['full'].reason == 'all skipped' else None,
                          round(sum(t or 0.0 for t in timed), 3) if None not in timed else None,
                          sorted((c for o in tier for c in o.slowest), key=lambda c: -c[1]),
                          cpu_percent=tier[0].cpu_percent if tier else None,
                          processes=outcomes['full'].processes if 'full' in outcomes else None,
                          workers=next((o.workers for o in tier if o.workers), None))
        skipped = {n for n, o in outcomes.items() if o.reason == 'all skipped'}  # left out: a partial reuse reruns it
        covers = None if plan.entries is None else \
            {n: {'id': i, 'config': config.hashes[n]} for n, i in tids.items() if i is not None and n not in skipped}
        if covers is not None and plan.partial_reuse:  # a reused target keeps the time of the pass it rests on
            for name, found in plan.reused.items():
                if name in covers:
                    covers[name]['time'] = pass_time(found, name)
        lines.append(line('full', config.full.command or (), config.hashes['full'], None, covers, summary, passed))
        if plan.partial_reuse:
            lines[-1]['reused'] = sorted(plan.reused)
    return lines


def _status(args: argparse.Namespace) -> int:
    if args.all:
        projects: list[Any] = []
        base = record_base(os.environ)
        for path in sorted(base.glob(f'*/{STATUS_FILE}')) if base.is_dir() else []:
            try:
                projects.append(json.loads(path.read_text(encoding='utf-8')))
            except (OSError, ValueError):
                continue
        projects = [p for p in projects if isinstance(p, dict)]
        if args.json:
            print(json.dumps({'projects': projects}, indent=2))
        elif not projects:
            print(f'status --all: no project recorded under {base}')
        for status in projects if not args.json else []:
            print('\n'.join(_status_lines(status)))
        return 0
    root = repo_root(Path.cwd()) or Path.cwd()
    try:
        config: Config | None = load_config(root)
    except ConfigError as err:
        print(f'{err} (budgets unknown)', file=sys.stderr)
        config = None
    status = rebuild_status(record_dir(root, os.environ), config, main_root(root), now_utc())
    print(json.dumps(status, indent=2) if args.json else '\n'.join(_status_lines(status)))
    return 0


def _checked() -> int:
    root = repo_root(Path.cwd()) or Path.cwd()
    folder, now = record_dir(root, os.environ), now_utc()
    if not _append_lines(folder, [{'kind': 'checked', 'time': stamp(now), 'who': _who()}]):
        print(f'checked: not recorded ({folder} cannot be written)', file=sys.stderr)
        return 1
    try:
        config: Config | None = load_config(root)
    except ConfigError:
        config = None
    flags = _flag_texts(rebuild_status(folder, config, main_root(root), now)['flags'])
    print(f'checked: recorded {stamp(now)}' + (f'; still raised: {"; ".join(flags)}' if flags else ''))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == 'check-map':
        return _check_map(args.tracked)
    if args.command == 'run':
        return _run(args)
    if args.command == 'status':
        return _status(args)
    if args.command in MODULE_COMMANDS:
        return MODULE_COMMANDS[args.command].command(args)
    return _checked()


if __name__ == '__main__':
    for _stream in (sys.stdout, sys.stderr):
        _reconfigure = getattr(_stream, 'reconfigure', None)
        if _reconfigure is not None:
            _reconfigure(errors='backslashreplace')  # a path the console code page cannot show never crashes output
    sys.exit(main())
