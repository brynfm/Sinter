#!/usr/bin/env python3
"""Test runner: picks the tests a change can affect from the project's `.claude/tests.json` path map and reuses a
passed run on identical content (a content id that is the same before and after a commit, and in any worktree).

    python testing.py run [--since REF | --files P... | --full] [--fresh] [--plan] [--no-record] [--json]
    python testing.py status [--json] [--all]
    python testing.py check-map [--tracked]
    python testing.py checked

Exit: 0 passed or reused; 1 failure or timeout; 2 config error; 3 could not start; 75 paused.
Stdlib only, Python 3.10+, Windows/Linux/macOS. Imports nothing from other skills.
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
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence
from xml.etree import ElementTree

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
                      'reuse_max_age_hours', 'tool_versions', 'env_keys'})
FULL_KEYS = frozenset({'command', 'covers', 'budget_minutes', 'junit', 'timeout_seconds'})
TARGET_KEYS = frozenset({'name', 'paths', 'command', 'inputs', 'budget_seconds', 'timeout_seconds', 'junit', 'one', 'tier', 'fallback'})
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
        for key in ('paths', 'command'):
            if key not in raw:
                raise _fail(where, f'{key} is required')
        paths = _strings(raw['paths'], f'{where}.paths', globs=True)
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
        targets.append(Target(name, paths, command, inputs, _optional_positive(raw, 'budget_seconds', where),
                              _optional_positive(raw, 'timeout_seconds', where), junit, one, tier == 'full',
                              _flag(raw, 'fallback', where)))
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
        if any('{junit}' in element for element in argv):
            raise _fail(f'tool_versions[{i}]', '{junit} has no file here')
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

def _run_git(cwd: Path, args: Sequence[str], stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes] | None:
    try:
        if stdin is None:
            return subprocess.run(['git', *args], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                                  timeout=GIT_TIMEOUT_SECONDS, creationflags=NO_WINDOW)
        return subprocess.run(['git', *args], cwd=cwd, input=stdin, capture_output=True,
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


def _env_get(env: Mapping[str, str], key: str) -> str | None:
    if key in env:
        return env[key]
    if WINDOWS:  # Windows names are case-insensitive; a plain dict may hold `Path`
        for name, value in env.items():
            if name.upper() == key.upper():
                return value
    return None


def antigravity_data_dir(here: Path | None = None) -> Path | None:
    """CIDE's data folder when this script runs inside an Antigravity plugin
    (<home>/.gemini/config/plugins/cide/skills/<skill>/<script>): <home>/.gemini/cide; else None (a Claude install).
    Absolute, never resolved: a linked skills folder must not hide the layout. Copied into every script that needs
    it (a script runs alone); tests/test_cide_data_dir.py keeps the copies equal."""
    here = Path(__file__).absolute() if here is None else here
    if len(here.parents) < 6:
        return None
    if tuple(here.parents[index].name for index in range(1, 6)) == ('skills', 'cide', 'plugins', 'config', '.gemini'):
        return here.parents[5] / 'cide'
    return None


def config_root(env: Mapping[str, str]) -> Path:
    value = _env_get(env, 'CLAUDE_CONFIG_DIR')
    return Path(value) if value else Path.home() / '.claude'


def record_base(env: Mapping[str, str]) -> Path:
    """Every project's record folders: env CIDE_TESTS_DIR, else <data folder>/tests: ~/.gemini/cide inside an
    Antigravity plugin, else <config root>/cide."""
    base = _env_get(env, 'CIDE_TESTS_DIR')
    return Path(base) if base else (antigravity_data_dir() or config_root(env) / 'cide') / 'tests'


def _sessions_script(env: Mapping[str, str]) -> Path:
    """sessions.py beside this skill (an installed copy, either harness), else the config dir's: a run from the CIDE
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
    selecting = config.full_on + tuple(p for t in config.targets for p in t.inputs)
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
    return _content_id(entries, lambda path: matches(chosen.inputs, path) or matches(config.full_on, path), extras)


def tree_popen_kwargs() -> dict[str, Any]:
    """Popen arguments kill_tree relies on: no console window on Windows; own process group on POSIX (killpg)."""
    return {'creationflags': NO_WINDOW} if WINDOWS else {'start_new_session': True}


NORMAL_PRIORITY_ENV = 'CIDE_TESTS_NORMAL_PRIORITY'  # =1: test processes keep normal priority (a CI box that is all theirs)
POSIX_NICE = 10


def test_popen_kwargs(env: Mapping[str, str]) -> dict[str, Any]:
    """tree_popen_kwargs for a test command, one step below normal priority (children inherit it): a run takes the
    CPU other sessions leave idle instead of competing with them equally. It runs longer, never fails."""
    kwargs = tree_popen_kwargs()
    if env.get(NORMAL_PRIORITY_ENV) == '1':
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


# --- commands: placeholders and programs ----------------------------------------------------------------------------

def _node_fallbacks() -> tuple[str, ...]:
    """VS Code's own runtime, run as node with ELECTRON_RUN_AS_NODE=1 (mods/README.md)."""
    if sys.platform == 'darwin':
        return ('/Applications/Visual Studio Code.app/Contents/MacOS/Electron',)
    if sys.platform.startswith('linux'):
        return ('/usr/share/code/code',)
    if WINDOWS:
        found = []
        for variable, parts in (('LOCALAPPDATA', ('Programs', 'Microsoft VS Code', 'Code.exe')),
                                ('ProgramFiles', ('Microsoft VS Code', 'Code.exe'))):
            base = os.environ.get(variable)
            if base:
                found.append(os.path.join(base, *parts))
        return tuple(found)
    return ()


NODE_FALLBACKS: tuple[str, ...] = _node_fallbacks()  # tests patch this to ()


def _resolve_node(env: Mapping[str, str]) -> tuple[str, dict[str, str]] | None:
    explicit = _env_get(env, 'CIDE_NODE')
    if explicit:
        return explicit, {}
    search = _env_get(env, 'PATH')
    node = shutil.which('node', path=search)
    if node:
        return node, {}
    candidates: list[str] = []
    if WINDOWS:
        code = shutil.which('code', path=search)  # <VS Code>/bin/code.cmd -> <VS Code>/Code.exe
        if code:
            candidates.append(os.path.join(os.path.dirname(os.path.dirname(code)), 'Code.exe'))
    candidates.extend(NODE_FALLBACKS)
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate, {'ELECTRON_RUN_AS_NODE': '1'}
    return None


def _find_bash(env: Mapping[str, str]) -> str | None:
    """Git's bash on Windows: CIDE_BASH, else next to git (…/Git/cmd/git.exe -> …/Git/bin/bash.exe), else a bash on
    PATH that is not the WSL launcher in System32 (it runs a Linux distribution, not this checkout)."""
    explicit = _env_get(env, 'CIDE_BASH')
    if explicit:
        return explicit if os.path.isfile(explicit) else None
    search = _env_get(env, 'PATH')
    git = shutil.which('git', path=search)
    if git:
        for relative in (('..', 'bin', 'bash.exe'), ('..', '..', 'bin', 'bash.exe')):
            candidate = os.path.normpath(os.path.join(os.path.dirname(git), *relative))
            if os.path.isfile(candidate):
                return candidate
    found = shutil.which('bash', path=search)
    if found and os.path.normcase(os.path.dirname(found)) != os.path.normcase(
            os.path.join(_env_get(env, 'SystemRoot') or r'C:\Windows', 'System32')):
        return found
    return None


def resolve_argv(argv: Sequence[str], env: Mapping[str, str], junit: Path | None,
                 root: Path | None = None) -> tuple[list[str], dict[str, str]] | None:
    """Placeholders expanded ({python}, {node}, {junit}), argv[0] found with shutil.which (Windows CreateProcess
    finds only .exe: npm.cmd), plus the extra env the program needs. None = cannot start. An argv[0] with a folder
    (`scripts/x.sh`) is the repo's own program: taken from root, never the cwd (run from a subfolder)."""
    resolved: list[str] = []
    extra_env: dict[str, str] = {}
    node: tuple[str, dict[str, str]] | None = None
    for element in argv:
        if '{python}' in element:
            element = element.replace('{python}', sys.executable)
        if '{junit}' in element:
            if junit is None:
                return None
            element = element.replace('{junit}', str(junit))
        if '{node}' in element:
            if node is None:
                node = _resolve_node(env)
                if node is None:
                    return None
                extra_env.update(node[1])
            element = element.replace('{node}', node[0])
        resolved.append(element)
    if not resolved or not resolved[0]:
        return None
    program = resolved[0]
    separators = ('/', '\\') if WINDOWS else ('/',)
    if root is not None and not os.path.isabs(program) and any(mark in program for mark in separators):
        program = os.path.join(root, program)
    if WINDOWS and program.lower().endswith('.sh') and os.path.isfile(program):
        bash = _find_bash(env)  # Windows cannot exec a shebang script
        if bash is None:
            return None
        return [bash, program.replace('\\', '/'), *resolved[1:]], extra_env
    found = shutil.which(program, path=_env_get(env, 'PATH'))
    if found is None:
        return None
    resolved[0] = found
    return resolved, extra_env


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
    names = tuple(t.name for t in config.targets if matches(t.inputs, path))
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
    if full:
        return Selection(True, tuple(t.name for t in config.targets), {}, tuple(forced))
    reason = 'no changed path matches its paths or inputs' if paths else 'nothing changed'
    return Selection(False, tuple(t.name for t in config.targets if t.name in hit),
                     {t.name: ('inputs changed: waits for the full tier (tier: full)' if t.full_only else reason)
                      for t in config.targets if t.name not in hit}, (), tuple(forced))


# --- record ---------------------------------------------------------------------------------------------------------
# Machine-local, never committed: runs.jsonl (a line per executed target, per executed full tier, per routine check),
# status.json rebuilt from it, logs/<name>-<pid>-<epoch ms>.log, junit/<name>-<pid>-<epoch ms>.xml.

RUNS_FILE = 'runs.jsonl'
STATUS_FILE = 'status.json'
TRIM_DAYS = 90
WINDOW_DAYS = 30                   # FELL BACK counts forced full runs this far back; CHECK DUE after this long
SLOWER_RATIO = 1.5                 # SLOWER: > 1.5 x the median of the last 10 earlier passed runs, at least 5
SLOWER_HISTORY = 10
SLOWER_MINIMUM = 5
SLOWER_FLOOR_SECONDS = 1.0         # and at least this past it: a ratio on milliseconds is noise
LOAD_CPU_PERCENT = 60              # a run started at this machine CPU or more: its time says nothing of the tests
CLOCK_SKEW = timedelta(minutes=5)  # a record further ahead than this (the clock went back) is never reused
FLAG_ACTION = '-> testing role, check mode'


def parse_time(value: Any) -> datetime | None:
    """An ISO stamp as an aware datetime (naive = UTC); None when it is not one."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.strip().replace('Z', '+00:00'))  # Python 3.10 cannot read `Z`
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)


def stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def now_utc() -> datetime:
    # CIDE_TESTS_NOW exists for tests only: an ISO stamp used instead of the clock (record times, ages, flags).
    injected = parse_time(os.environ.get('CIDE_TESTS_NOW'))
    return injected if injected is not None else datetime.now(timezone.utc)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _who() -> dict[str, str | None]:
    return {'session': os.environ.get('CLAUDE_CODE_SESSION_ID') or None, 'pid': os.environ.get('CLAUDE_PID') or None}


def read_records(folder: Path) -> list[dict[str, Any]]:
    """runs.jsonl's objects in file order. Torn lines (Windows O_APPEND seeks then writes: two writers can tear one),
    non-JSON lines and non-objects are skipped."""
    try:
        data = (Path(folder) / RUNS_FILE).read_bytes()
    except OSError:
        return []
    records: list[dict[str, Any]] = []
    for raw in data.split(b'\n'):
        raw = raw.rstrip(b'\r')
        if not raw.strip():
            continue
        try:
            record = json.loads(raw.decode('utf-8'))
        except ValueError:  # JSONDecodeError and UnicodeDecodeError
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def _append_lines(folder: Path, lines: Sequence[Mapping[str, Any]]) -> bool:
    """One os.write per line on an O_APPEND handle; False when the record cannot be written."""
    path = Path(folder) / RUNS_FILE
    try:
        Path(folder).mkdir(parents=True, exist_ok=True)
        lead = b''
        if path.exists():
            with open(path, 'rb') as existing:  # a torn last line has no newline: start a line of our own
                if existing.seek(0, os.SEEK_END) > 0:
                    existing.seek(-1, os.SEEK_END)
                    lead = b'' if existing.read(1) == b'\n' else b'\n'
        handle = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, 'O_BINARY', 0), 0o644)
        try:
            for line in lines:
                os.write(handle, lead + json.dumps(line).encode('ascii') + b'\n')
                lead = b''
        finally:
            os.close(handle)
    except OSError:
        return False
    return True


def _replace_file(path: Path, data: bytes) -> bool:
    """Temp file beside path, then os.replace; False on OSError (on Windows a reader holding the file blocks it)."""
    temp = path.with_name(f'{path.name}.{os.getpid()}.tmp')
    try:
        temp.write_bytes(data)
        os.replace(temp, path)
    except OSError:
        try:
            temp.unlink()
        except OSError:
            pass
        return False
    return True


def _by_time(records: Sequence[Mapping[str, Any]]) -> list[tuple[datetime, Mapping[str, Any]]]:
    timed = [(moment, record) for record in records if (moment := parse_time(record.get('time'))) is not None]
    timed.sort(key=lambda item: item[0])  # stable: file order breaks ties
    return timed


def _slower_at(passed: Sequence[tuple[datetime, Mapping[str, Any]]], index: int) -> tuple[float, float] | None:
    """(seconds, median) when passed[index] was SLOWER: its test seconds (JUnit sum, else wall) > 1.5 x the median
    of the last 10 earlier passed runs measured the same way, at least 5 of them."""
    run = passed[index][1]
    key = 'test_seconds' if _number(run.get('test_seconds')) is not None else 'seconds'
    value = _number(run.get(key))
    earlier: list[float] = []
    for back in range(index - 1, -1, -1):  # newest first, stop at 10: a long record stays cheap
        if (seconds := _number(passed[back][1].get(key))) is not None:
            earlier.append(seconds)
            if len(earlier) == SLOWER_HISTORY:
                break
    if value is None or len(earlier) < SLOWER_MINIMUM:
        return None
    median = statistics.median(earlier)
    return (value, median) if value > SLOWER_RATIO * median and value - median >= SLOWER_FLOOR_SECONDS else None


def _line_facts(record: Mapping[str, Any]) -> dict[str, Any]:
    """head, exit and who of a run line, for status.json: the rule quotes record lines by who."""
    head, code, who = record.get('head'), record.get('exit'), record.get('who')
    return {'head': head if isinstance(head, str) else None,
            'exit': code if isinstance(code, int) and not isinstance(code, bool) else None,
            'who': {key: value if isinstance(value, str) else None for key, value in who.items()}
            if isinstance(who, dict) else None}


def _loaded(record: Mapping[str, Any]) -> bool:
    """The run started on a loaded machine (the probe's reading): OVER BUDGET and SLOWER never judge it, and it is
    no baseline for another run. No reading: judged as before."""
    cpu = _number(record.get('cpu_percent'))
    return cpu is not None and cpu >= LOAD_CPU_PERCENT


def _status_from(records: Sequence[Mapping[str, Any]], config: Config | None, root: Path,
                 now: datetime) -> dict[str, Any]:
    timed = _by_time(records)
    runs = [(moment, record) for moment, record in timed if record.get('kind') == 'run'
            and isinstance(record.get('target'), str) and _number(record.get('seconds')) is not None]
    checks = [moment for moment, record in timed if record.get('kind') == 'checked']
    checked = checks[-1] if checks else None
    full_runs = [(moment, record) for moment, record in runs if record['target'] == 'full']
    window = now - timedelta(days=WINDOW_DAYS)

    def unseen(moment: datetime) -> bool:  # since the last check, within the window: it raises CHECK DUE
        return moment >= window and (checked is None or moment > checked)

    # OVER BUDGET and SLOWER describe the last run; every spike unseen by a check keeps CHECK DUE raised, named.
    over: list[str] = []
    spikes: list[dict[str, Any]] = []
    raised: list[datetime] = []  # when each raised flag was raised: CHECK DUE when one is after the last check

    def over_budget(name: str, own: Sequence[tuple[datetime, Mapping[str, Any]]], budget: float | None) -> None:
        own = [(moment, record) for moment, record in own if not _loaded(record)]
        if budget is None:
            return
        for moment, record in own:
            seconds = _number(record['seconds']) or 0.0
            if seconds > budget and unseen(moment):
                spikes.append({'target': name, 'flag': 'over budget', 'time': stamp(moment), 'seconds': seconds,
                               'limit_seconds': budget, 'cpu_percent': _number(record.get('cpu_percent'))})
                raised.append(moment)
        if own and (_number(own[-1][1]['seconds']) or 0.0) > budget:
            over.append(name)

    last_full = None
    if full_runs:
        moment, record = full_runs[-1]
        last_full = {'time': stamp(moment), 'seconds': _number(record['seconds']) or 0.0,
                     'passed': record.get('passed') is True, **_line_facts(record)}
    over_budget('full', full_runs, config.full.budget_minutes * 60 if config is not None else None)
    names = [t.name for t in config.targets] if config is not None else \
        sorted({record['target'] for _, record in runs if record['target'] != 'full'})
    targets: dict[str, Any] = {}
    slower: list[str] = []
    for name in names:
        own = [(moment, record) for moment, record in runs if record['target'] == name]
        passed = [(moment, record) for moment, record in own if record.get('passed') is True]
        calm = [(moment, record) for moment, record in passed if not _loaded(record)]
        budget = config.target(name).budget_seconds if config is not None else None
        last = None
        if own:
            moment, record = own[-1]
            last = {'time': stamp(moment), 'seconds': _number(record['seconds']) or 0.0,
                    'passed': record.get('passed') is True, **_line_facts(record)}
        over_budget(name, own, budget)
        recent = [_number(record['seconds']) or 0.0 for _, record in passed[-SLOWER_HISTORY:]]
        targets[name] = {'last': last, 'median_seconds': round(statistics.median(recent), 3) if recent else None,
                         'budget_seconds': budget}
        for index, (moment, _) in enumerate(calm):
            last_one = index == len(calm) - 1
            if not (last_one or unseen(moment)):
                continue
            found = _slower_at(calm, index)
            if found is None:
                continue
            if last_one:
                slower.append(name)
            if unseen(moment):
                spikes.append({'target': name, 'flag': 'slower', 'time': stamp(moment), 'seconds': found[0],
                               'limit_seconds': round(SLOWER_RATIO * found[1], 3), 'median_seconds': found[1],
                               'cpu_percent': _number(calm[index][1].get('cpu_percent'))})
                raised.append(moment)
    spikes.sort(key=lambda spike: spike['time'], reverse=True)  # stable: newest first
    forced = [(moment, [p for p in record['forced_full_by'] if isinstance(p, str)]) for moment, record in full_runs
              if moment >= window and isinstance(record.get('forced_full_by'), list) and record['forced_full_by']]
    counts = Counter(path for _, paths in forced for path in set(paths))
    top = [path for path, _ in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:3]]
    raised += [moment for moment, _ in forced]
    if checked is None:  # never checked: due 30 days after the first run, or once any flag is raised
        due = bool(raised) or (bool(runs) and now - runs[0][0] > timedelta(days=WINDOW_DAYS))
    else:
        due = now - checked > timedelta(days=WINDOW_DAYS) or any(moment > checked for moment in raised)
    return {'version': 1, 'root': Path(os.path.abspath(root)).as_posix(), 'updated': stamp(now),
            'budget_minutes': config.full.budget_minutes if config is not None else None, 'last_full': last_full,
            'checked': stamp(checked) if checked is not None else None, 'targets': targets,
            'flags': {'over_budget': over, 'slower': slower, 'fell_back': len(forced), 'fell_back_top': top,
                      'check_due': due, 'spikes': spikes}}


RUN_FILE_NAME = re.compile(r'.+-\d+-\d+\.(?:log|xml)\Z')  # run_command's <name>-<pid>-<epoch ms>
RUN_FILE_DAYS = 7


def _remove_old_files(folder: Path) -> None:
    """Best effort: the runner's own logs and JUnit files older than 7 days (by the file clock)."""
    cutoff = time.time() - RUN_FILE_DAYS * 86400
    for sub in ('logs', 'junit'):
        try:
            paths = list((folder / sub).iterdir())
        except OSError:
            continue
        for path in paths:
            try:  # one file held by a reader never stops the rest
                if RUN_FILE_NAME.match(path.name) and path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
            except OSError:
                continue


def rebuild_status(folder: Path, config: Config | None, root: Path, now: datetime) -> dict[str, Any]:
    """status.json from runs.jsonl and the config (root = the main repository root); lines older than 90 days
    trimmed. Written only into an existing record folder; a failed write says "status not rewritten" (the next
    rebuild fixes it; the exit code is unchanged)."""
    folder = Path(folder)
    runs_path = folder / RUNS_FILE
    try:
        size = runs_path.stat().st_size
    except OSError:
        size = -1
    records = read_records(folder)
    cutoff = now - timedelta(days=TRIM_DAYS)
    kept = [r for r in records if (moment := parse_time(r.get('time'))) is not None and moment >= cutoff]
    if len(kept) < len(records):
        try:
            unchanged = runs_path.stat().st_size == size  # a line appended meanwhile: trim at the next rebuild
        except OSError:
            unchanged = False
        if unchanged:
            _replace_file(runs_path, b''.join(json.dumps(r).encode('ascii') + b'\n' for r in kept))
    _remove_old_files(folder)
    status = _status_from(kept, config, root, now)
    if folder.is_dir() and not _replace_file(folder / STATUS_FILE, (json.dumps(status, indent=2) + '\n').encode()):
        print('status not rewritten (status.json is held; the next run rewrites it)', file=sys.stderr)
    return status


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


def _cannot_start_reason(argv: Sequence[str], env: Mapping[str, str]) -> str:
    if any('{node}' in element for element in argv) and _resolve_node(env) is None:
        return 'node not found: set CIDE_NODE or put node on PATH'
    if WINDOWS and argv[0].lower().endswith('.sh'):
        return 'bash not found: set CIDE_BASH to Git for Windows\'s bash.exe'
    return f'program not found: {argv[0]}'


def run_command(name: str, argv: Sequence[str], root: Path, work: Path, timeout: float, junit: bool) -> Outcome:
    """Runs one command from the root, output to work/logs/<name>-<pid>-<epoch ms>.log; past timeout it is killed
    with its children.
    PASS on exit 0, PAUSED on 75, else FAIL; CANNOT RUN when the program is missing or will not start."""
    started = now_utc()
    stem = f'{name}-{os.getpid()}-{int(time.time() * 1000)}'  # one file per run: parallel runs never share one
    junit_path = work / 'junit' / f'{stem}.xml' if junit else None
    resolved = resolve_argv(argv, os.environ, junit_path, root)
    if resolved is None:
        return Outcome(name, 'CANNOT RUN', None, 0.0, started, _cannot_start_reason(argv, os.environ))
    command, extra_env = resolved
    log_path = work / 'logs' / f'{stem}.log'
    try:
        log = open(log_path, 'wb')
    except OSError as err:
        return Outcome(name, 'CANNOT RUN', None, 0.0, started, f'cannot write its log: {err}')
    clock = time.monotonic()
    with log:  # closed before the log is read back
        try:
            proc = subprocess.Popen(command, cwd=root, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                    env={**os.environ, **extra_env}, **test_popen_kwargs(os.environ))
        except OSError as err:
            return Outcome(name, 'CANNOT RUN', None, 0.0, started, f'cannot start {command[0]}: {err}')
        try:
            code: int | None = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(proc)  # taskkill /T or killpg, then reaps it
            code = None
    seconds = round(time.monotonic() - clock, 3)
    test_seconds, slowest = junit_times(junit_path) if junit_path is not None else (None, [])
    if code is None:
        word, reason = 'FAIL', 'timeout'
    else:
        word, reason = ('PASS' if code == 0 else 'PAUSED' if code == PAUSED_EXIT else 'FAIL'), None
        if word == 'PASS' and junit_path is not None and junit_ran_nothing(junit_path):
            word, reason = 'FAIL', 'no tests'  # exit 0 with nothing run proves nothing, and is never reused
    return Outcome(name, word, code, seconds, started, reason, test_seconds, slowest, log_path,
                   timeout if code is None else None)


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


def _busy_reason(env: Mapping[str, str]) -> str | None:
    """`sessions.py busy` (when that skill is installed) exit 75: the machine is busy, its first output line. Any
    other answer, or a failure to ask, lets the full tier run."""
    script = _sessions_script(env)
    if not script.is_file():
        return None
    with tempfile.TemporaryFile() as output:
        try:
            proc = subprocess.Popen([sys.executable, str(script), 'busy'], stdin=subprocess.DEVNULL, stdout=output,
                                    stderr=subprocess.STDOUT, **tree_popen_kwargs())
        except OSError:
            return None
        try:
            code = proc.wait(timeout=BUSY_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            return None
        if code != PAUSED_EXIT:
            return None
        output.seek(0)
        lines = output.read().decode('utf-8', 'replace').strip().splitlines()
    return lines[0] if lines else 'sessions.py busy'


LOCK_GRACE_SECONDS = 60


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
    holds it. A lock whose holder pid has ended, or older than the target's timeout plus a grace, is a dead run's:
    replaced."""
    path = folder / 'locks' / f'{unit}.lock'
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    age = time.time() - path.stat().st_mtime
                    holder = path.read_text(encoding='utf-8', errors='replace').strip() or 'another run'
                except OSError:
                    continue  # released between the two calls
                if age <= timeout + LOCK_GRACE_SECONDS and not _lock_holder_ended(holder):
                    return holder
                try:
                    path.unlink()
                except OSError:
                    return holder
                continue
            with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
                handle.write(f'pid {os.getpid()}')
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


def _young_passes(config: Config, records: Sequence[Mapping[str, Any]], now: datetime) -> list[Mapping[str, Any]]:
    """Passed run lines younger than reuse_max_age_hours, latest first."""
    limit = timedelta(hours=config.reuse_max_age_hours)
    return [r for r in reversed(records) if r.get('kind') == 'run' and r.get('passed') is True
            and (moment := parse_time(r.get('time'))) is not None and -CLOCK_SKEW <= now - moment < limit]


def _cover(record: Mapping[str, Any], name: str) -> Mapping[str, Any] | None:
    covers = record.get('covers_ids')
    entry = covers.get(name) if isinstance(covers, dict) else None
    return entry if isinstance(entry, dict) else None


def _entry_young(config: Config, entry: Mapping[str, Any], now: datetime) -> bool:
    """A covers_ids entry that rests on an older pass (a full tier that reused the target) carries that pass's `time`:
    it must itself be inside the age cap. No `time`: the line's own, already checked."""
    if 'time' not in entry:
        return True
    moment = parse_time(entry.get('time'))
    return moment is not None and -CLOCK_SKEW <= now - moment < timedelta(hours=config.reuse_max_age_hours)


def pass_time(record: Mapping[str, Any], name: str) -> Any:
    """When the pass that `record` gives `name` happened: a full line's entry `time` if it reused the target, else
    the line's own time."""
    entry = _cover(record, name) if record.get('target') == 'full' else None
    return entry.get('time') if entry is not None and 'time' in entry else record.get('time')


def _failed_since(config: Config, records: Sequence[Mapping[str, Any]], name: str, tid: str, since: Any) -> bool:
    """A failed run of `name` on this very id and config after the pass at `since`: the pass is not trusted."""
    start = parse_time(since)
    for record in records:
        if record.get('kind') == 'run' and record.get('target') == name and record.get('passed') is False \
                and record.get('target_id') == tid and record.get('config') == config.hashes[name]:
            moment = parse_time(record.get('time'))
            if moment is not None and start is not None and moment > start:
                return True
    return False


def target_reuse(config: Config, records: Sequence[Mapping[str, Any]], name: str, tid: str | None,
                 now: datetime) -> Mapping[str, Any] | None:
    """The passed record a targeted run reuses for `name`: its own line (same command, config hash, target id) or a
    full line on the current full config whose covers_ids gives it that id and config hash."""
    if tid is None:
        return None
    command = list(config.target(name).command)
    for record in _young_passes(config, records, now):
        found = None
        if record.get('target') == name and record.get('target_id') == tid \
                and record.get('config') == config.hashes[name] and record.get('command') == command:
            found = record
        else:
            full_line = record.get('target') == 'full' and record.get('config') == config.hashes['full']
            entry = _cover(record, name) if full_line else None
            if entry is not None and entry.get('id') == tid and entry.get('config') == config.hashes[name] \
                    and _entry_young(config, entry, now):
                found = record
        if found is not None and not _failed_since(config, records, name, tid, pass_time(found, name)):
            return found
    return None


def full_reuse(config: Config, records: Sequence[Mapping[str, Any]], fid: str | None,
               tids: Mapping[str, str | None], now: datetime) -> Mapping[str, Any] | None:
    """The passed full line the full tier reuses whole: same full id and full config hash, and every target the tier
    runs itself (beside the command, or all without one) on its current config hash and id. Nothing inside the tier
    is reused by target id."""
    if fid is None:
        return None
    own = config.beside if config.full.command is not None else tuple(t.name for t in config.targets)
    for record in _young_passes(config, records, now):
        if record.get('target') != 'full' or record.get('full_id') != fid \
                or record.get('config') != config.hashes['full']:
            continue
        entries = [_cover(record, name) for name in own]
        if all(e is not None and e.get('config') == config.hashes[n] and e.get('id') == tids.get(n)
               and _entry_young(config, e, now) for n, e in zip(own, entries)):
            return record
    return None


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
    return RunPlan(full, scope, notes, units, reused, not_running, tuple(forced), entries, extras, fid, tids, uncovered, error, nothing_to_test, partial_reuse)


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


def _seconds_text(value: Any) -> str:
    seconds = _number(value)
    if seconds is None:
        return '?'
    return f'{seconds:.1f} s' if seconds < 120 else f'{seconds / 60:.1f} min'


def _reuse_text(record: Mapping[str, Any], now: datetime) -> str:
    moment = parse_time(record.get('time'))
    age = (now - moment).total_seconds() if moment is not None else None
    when = 'age unknown' if age is None else 'under a minute ago' if age < 60 else \
        f'{int(age // 60)} min ago' if age < 3600 else f'{age / 3600:.1f} h ago'
    head = record.get('head')
    return f'({when}, {_by_text(record.get("who"))}, head {head[:12] if isinstance(head, str) else "none"})'


def _by_text(who: Any) -> str:
    who = who if isinstance(who, dict) else {}
    session, pid = who.get('session'), who.get('pid')
    return f'session {session[:8]}' if isinstance(session, str) and session else \
        f'pid {pid}' if isinstance(pid, str) and pid else 'who unknown'


SHOWN_SPIKES = 3  # CHECK DUE names the newest three spikes; status.json keeps them all


def _spike_text(spike: Any) -> str:
    """`a over budget 2026-10-28 (40.5 s > 10 s, CPU 92%)`, `b slower 2026-10-27 (16.0 s > 1.5 x median 10.0 s)`."""
    spike = spike if isinstance(spike, dict) else {}
    limit, median = _number(spike.get('limit_seconds')), _number(spike.get('median_seconds'))
    if spike.get('flag') == 'slower' and median is not None:
        bound = f'{SLOWER_RATIO:g} x median {_seconds_text(median)}'
    elif spike.get('target') == 'full' and limit is not None:
        bound = f'{limit / 60:g} min'
    else:
        bound = f'{limit:g} s' if limit is not None else '?'
    cpu = _number(spike.get('cpu_percent'))
    load = f', CPU {cpu:.0f}%' if cpu is not None else ''
    return f'{spike.get("target")} {spike.get("flag")} {str(spike.get("time"))[:10]} ' \
           f'({_seconds_text(spike.get("seconds"))} > {bound}{load})'


def _flag_texts(flags: Any) -> list[str]:
    flags = flags if isinstance(flags, dict) else {}
    named = [(word, name) for word, key in (('OVER BUDGET', 'over_budget'), ('SLOWER', 'slower'))
             for name in (flags.get(key) if isinstance(flags.get(key), list) else [])]
    texts = [f'{word} {name}' for word, name in named]
    if flags.get('fell_back'):
        top = flags.get('fell_back_top') if isinstance(flags.get('fell_back_top'), list) else []
        texts.append(f'FELL BACK {flags["fell_back"]} full run(s) in {WINDOW_DAYS} days'
                     + (f' ({", ".join(map(str, top))})' if top else ''))
    if flags.get('check_due') is True:
        spikes = flags.get('spikes') if isinstance(flags.get('spikes'), list) else []  # absent: an older runner
        shown = [_spike_text(spike) for spike in spikes[:SHOWN_SPIKES]]
        more = f', +{len(spikes) - SHOWN_SPIKES} more' if len(spikes) > SHOWN_SPIKES else ''
        texts.append('CHECK DUE' + (f': {", ".join(shown)}{more}' if shown else ''))
    return [f'{text} {FLAG_ACTION}' for text in texts]


# --- CLI ------------------------------------------------------------------------------------------------------------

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
                 + ('' if outcome.word == 'PASS' else f'  {detail}'))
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
    report = _Report(args.json)
    root = repo_root(Path.cwd()) or Path.cwd()  # no git: the folder itself (full tier, no reuse)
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
    if plan.nothing_to_test:
        report.data.update(scope=plan.scope, full=False, selected=[], not_running=plan.not_running,
                           nothing_to_test=True)
        report.say(f'testing.py run: {plan.scope}')
        report.say('NOTHING TO TEST: no target reads the changed paths (nothing run, nothing proven)')
        for name, why in plan.not_running.items():
            if 'full tier' in why:
                report.say(f'  {name}  {why}')
        return report.finish(0)
    to_run = [unit for unit in plan.units if unit not in plan.reused]
    if plan.full and to_run and not args.plan:  # --full or a fallback: the same heavy run
        busy = _busy_reason(os.environ)
        if busy is not None:
            report.note(f'PAUSED: the machine is busy ({busy}): the full tier waits for a free machine')
            return report.finish(PAUSED_EXIT)
    cannot: dict[str, str] = {}
    for unit in to_run:
        argv, junit = _unit_command(config, unit)
        if resolve_argv(argv, os.environ, Path('junit.xml') if junit else None, root) is None:
            cannot[unit] = _cannot_start_reason(argv, os.environ)

    report.data.update(scope=plan.scope, full=plan.full, selected=plan.units, not_running=plan.not_running)
    report.say(f'testing.py run: {plan.scope}; {len(to_run)} to run, {len(plan.reused)} reused, '
               f'{len(plan.not_running)} not running')
    for text in plan.notes:
        report.note(text)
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
        report.say(f'plan: nothing run or recorded; expected {_seconds_text(total).replace("?", "unknown")}')
        return report.finish(0)

    recordable = not args.no_record
    with tempfile.TemporaryDirectory(prefix='cide-tests-') as temp:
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

        def paused(note: str) -> int:
            """Stop for a busy machine; a targeted run keeps the targets that already ran (the rerun reuses them)."""
            report.note(note)
            if recordable:
                done = [u for u in to_run if u in outcomes and outcomes[u].word in ('PASS', 'FAIL')]
                lines = _record_lines(config, root, plan, done, outcomes, report, tier_line=False)
                if lines and _append_lines(folder, lines):
                    rebuild_status(folder, config, main_root(root), now)
            return report.finish(PAUSED_EXIT)

        for index, unit in enumerate(to_run):
            if unit in cannot:
                outcome = Outcome(unit, 'CANNOT RUN', None, 0.0, now_utc(), cannot[unit])
            else:
                if _is_heavy(config, records, unit, plan.full) and not (plan.full and index == 0):  # full asked above
                    busy = _busy_reason(os.environ)
                    if busy is not None:
                        return paused(f'PAUSED: the machine is busy ({busy}): {unit} waits for a free machine')
                argv, junit = _unit_command(config, unit)
                locked = work == folder  # no record folder, no machine-wide lock
                holder = _take_lock(folder, unit, _timeout(config, unit)) if locked else None
                if holder is not None:
                    return paused(f'PAUSED: {unit} is already running ({holder}): rerun when that run ends')
                probe = _start_cpu_probe(os.environ) if recordable else None
                try:
                    outcome = run_command(unit, argv, root, work, _timeout(config, unit), junit)
                finally:
                    if locked:
                        _release_lock(folder, unit)
                outcome.cpu_percent = _read_cpu_probe(probe)
                if outcome.word == 'CANNOT RUN':
                    report.say(f'{"CANNOT RUN":<11}{unit}  ({outcome.reason})')
            outcomes[unit] = outcome
            report.result(outcome, keep_log=work == folder)
            if outcome.word == 'PAUSED':  # the machine asked to wait: stop at once
                return paused(f'PAUSED: {unit} exited {PAUSED_EXIT}; later targets not run')
            if outcome.word == 'FAIL' and outcome.reason == 'timeout':  # a hang or a starved machine: more runs add load
                skipped = [u for u in to_run[index + 1:] if u not in cannot]
                if skipped:
                    report.note(f'STOPPED: {unit} timed out; not run: {", ".join(skipped)}')
                    del to_run[index + 1:]
                break
        lines = _record_lines(config, root, plan, to_run, outcomes, report)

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
    with tempfile.TemporaryDirectory(prefix='cide-tests-') as temp:
        work = Path(temp)
        for sub in ('logs', 'junit'):
            (work / sub).mkdir(exist_ok=True)
        outcome = run_command(name, argv, root, work, _timeout(config, name), False)
        report.result(outcome, keep_log=False)
    return report.finish(1 if outcome.word == 'FAIL' else 3 if outcome.word == 'CANNOT RUN'
                         else PAUSED_EXIT if outcome.word == 'PAUSED' else 0)


def _record_lines(config: Config, root: Path, plan: RunPlan, to_run: Sequence[str],
                  outcomes: Mapping[str, Outcome], report: _Report, tier_line: bool = True) -> list[dict[str, Any]]:
    """A line per executed target, and a full line when the full tier executed a command. An id whose content
    changed while the tests ran (another session's edit) is recorded as None: that run is never reused."""
    executed = [outcomes[u] for u in to_run if outcomes[u].word in ('PASS', 'FAIL')]
    if not executed and not (tier_line and plan.full and plan.partial_reuse):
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
                'cpu_percent': outcome.cpu_percent}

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
                          first_bad.reason if first_bad is not None and first_bad.reason == 'timeout' else None,
                          round(sum(t or 0.0 for t in timed), 3) if None not in timed else None,
                          sorted((c for o in tier for c in o.slowest), key=lambda c: -c[1]),
                          cpu_percent=tier[0].cpu_percent if tier else None)
        covers = None if plan.entries is None else \
            {n: {'id': i, 'config': config.hashes[n]} for n, i in tids.items() if i is not None}
        if covers is not None and plan.partial_reuse:  # a reused target keeps the time of the pass it rests on
            for name, found in plan.reused.items():
                if name in covers:
                    covers[name]['time'] = pass_time(found, name)
        lines.append(line('full', config.full.command or (), config.hashes['full'], None, covers, summary, passed))
        if plan.partial_reuse:
            lines[-1]['reused'] = sorted(plan.reused)
    return lines


def _status_lines(status: Mapping[str, Any]) -> list[str]:
    lines = [f'status {status.get("root")}  (updated {status.get("updated")})']
    budget = _number(status.get('budget_minutes'))
    full = status.get('last_full')
    if isinstance(full, dict):
        lines.append(f'  full tier  last {full.get("time")} {"PASS" if full.get("passed") is True else "FAIL"} '
                     f'{_seconds_text(full.get("seconds"))}, {_by_text(full.get("who"))}, '
                     f'head {str(full.get("head") or "none")[:12]}'
                     + (f'; budget {budget:g} min' if budget is not None else ''))
    else:
        lines.append('  full tier  no full run recorded')
    targets = status.get('targets')
    targets = targets if isinstance(targets, dict) else {}
    for name, entry in targets.items():
        entry = entry if isinstance(entry, dict) else {}
        last = entry.get('last')
        text = f'last {last.get("time")} {"PASS" if last.get("passed") is True else "FAIL"} ' \
               f'{_seconds_text(last.get("seconds"))}, {_by_text(last.get("who"))}, ' \
               f'head {str(last.get("head") or "none")[:12]}' if isinstance(last, dict) else 'no run recorded'
        median, limit = _number(entry.get('median_seconds')), _number(entry.get('budget_seconds'))
        lines.append(f'  {name:<10} {text}' + (f'; median {_seconds_text(median)}' if median is not None else '')
                     + (f'; budget {limit:g} s' if limit is not None else ''))
    lines.append(f'  checked    {status.get("checked") or "never"}')
    flags = _flag_texts(status.get('flags'))
    lines.append('flags: ' + ('; '.join(flags) if flags else 'none'))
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
    return _checked()


if __name__ == '__main__':
    for _stream in (sys.stdout, sys.stderr):
        _reconfigure = getattr(_stream, 'reconfigure', None)
        if _reconfigure is not None:
            _reconfigure(errors='backslashreplace')  # a path the console code page cannot show never crashes output
    sys.exit(main())
