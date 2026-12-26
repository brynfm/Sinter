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

# Siblings import also when another skill loads this file by path; their `import testing` gets this module (run as a
# script or loaded by path), never a second copy with its own ConfigError.
if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.append(os.path.dirname(os.path.abspath(__file__)))
sys.modules.setdefault('testing', sys.modules[__name__])
import git_start
import testing_behind
import testing_covered
import testing_day
import testing_done_when
import testing_escapes
import testing_findings
import testing_first
import testing_hold
import testing_models
import testing_moment
import testing_once
import testing_select
import testing_shape_command
import testing_sizes
from testing_argv import NODE_FALLBACKS, _env_get, _find_bash, _resolve_node, env_value, resolve_argv
from testing_argv import cannot_start_reason as _cannot_start_reason
import testing_budget
import testing_lanes
import testing_peak
import testing_peak_reset
import testing_proof
import testing_rerun
import testing_sandbox
import testing_turn
import testing_turn_wait
import testing_where
import testing_worth
from testing_launch import (FAIL_CONTEXT_LINES, FAIL_MARKS, FAIL_SHOWN_LINES, NO_WINDOW, PAUSED_EXIT, POSIX_NICE,
                            TAIL_LINES, WINDOWS, Outcome, _log_failures, _log_lines, _log_tail, junit_all_skipped,
                            junit_ran_nothing, junit_times, kill_tree, run_command, start_command, test_popen_kwargs,
                            tree_popen_kwargs)
from testing_records import (LOAD_CPU_PERCENT, SLOWER_HISTORY, STATUS_FILE, _append_lines, _cover, _flag_texts, _number,
                             _remove_old_files, _reuse_text, _seconds_text, _spike_text, _status_from, _status_lines,
                             _who, full_reuse, now_utc, pass_time, read_records, rebuild_status, stamp, target_reuse,
                             committed_tree, entry_id, proven_heads, with_shared)
from testing_config import (FULL_KEYS, MAP_PATH, NAME_PATTERN, TARGET_KEYS, TOP_KEYS, Config, ConfigError, Full,
                            Target, _argv, _check_junit, _check_keys, _config_hash, _fail, _flag,
                            _optional_positive, _positive, _strings, load_config)

# Windows: a git.exe in the starting folder must not run in place of git; Claude Code sets this, a plain terminal does not.
os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')

GIT_TIMEOUT_SECONDS = 300
TOOL_TIMEOUT_SECONDS = 30
LFS_VERSION_LINE = b'version https://git-lfs.github.com/spec/v1\n'
LFS_POINTER_MAX_BYTES = 1024  # git-lfs spec: a pointer file is smaller than this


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
    try:  # own: a run starts this folder's own code anyway; a plan only what `git add` there does (_hash_objects)
        return git_start.git(cwd, '-c', 'core.longpaths=true', *args, data=stdin, seconds=GIT_TIMEOUT_SECONDS, own=True)
    except (OSError, subprocess.SubprocessError):
        return None


def _git(cwd: Path, *args: str, stdin: bytes | None = None) -> str | None:
    return testing_moment.once((str(cwd), args, stdin), lambda: _ask_git(cwd, args, stdin))


def _ask_git(cwd: Path, args: Sequence[str], stdin: bytes | None) -> str | None:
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


_COMMON_DIRS: dict[str, str] = {}  # a work tree's common git dir never changes while this process runs


def _common_dir(root: Path) -> str | None:
    key = os.path.abspath(root)
    if key not in _COMMON_DIRS:
        found = _ask_common_dir(root)
        if found is None:
            return None
        _COMMON_DIRS[key] = found
    return _COMMON_DIRS[key]


def _ask_common_dir(root: Path) -> str | None:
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


def has_record(folder: Path) -> bool:
    """Whether config folder `folder` holds an install record: `sinter`'s, or an old install's in `cide` until the state
    move marked it left. Unreadable, or a link whose target is away -> OSError: never read as "no record", which would
    move the root."""
    def there(*parts: str) -> bool:
        try:
            os.stat(folder.joinpath(*parts))
        except (FileNotFoundError, NotADirectoryError):
            return False
        return True

    if there('sinter', 'installed.json') or (there('cide', 'installed.json') and not there('sinter', '.migrated')):
        return True
    if os.path.lexists(folder) and not os.path.exists(folder):
        raise OSError(f'{folder} is a link whose target cannot be reached')
    return False


def account_folders(home: Path) -> list[Path]:
    """Each account's `.claude-<name>` in the home folder with a record, by name. Lists it; unreadable -> OSError."""
    names = sorted(name for name in os.listdir(home) if os.path.normcase(name).startswith('.claude-'))
    return [home / name for name in names if has_record(home / name)]


def own_root(home: Path) -> Path | None:
    """Home's `.sinter` when Sinter is recorded there and in no Claude folder, else None."""
    own = home / '.sinter'
    return own if config_root({}, home) == own else None


def config_root(env: Mapping[str, str], home: Path | None = None) -> Path:
    """The folder Sinter works from: CLAUDE_CONFIG_DIR; home's `.sinter` when only it has a record; else home's
    `.claude`, also when an account's `.claude-<name>` has a record (it may be a hand copy: never picked here) or a
    folder is unreadable. Copied into every script that runs alone (source: sinterlib/roots.py);
    tests/test_sinter_data_dir.py keeps the copies equal."""
    value = env.get('CLAUDE_CONFIG_DIR')
    if value is None and os.name == 'nt' and env is not os.environ:  # a plain dict may hold the name in another case
        value = next((found for name, found in env.items() if name.upper() == 'CLAUDE_CONFIG_DIR'), None)
    if value:
        return Path(value)
    home = Path.home() if home is None else home
    claude, own = home / '.claude', home / '.sinter'
    try:  # the home folder is listed last: only a machine with an own record pays for it
        alone = not has_record(claude) and has_record(own) and not account_folders(home)
    except OSError:
        return claude
    return own if alone else claude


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
    if not ref or ref.startswith('-'):  # an option: no commit is named so, and git_start raises on some
        return None
    out = _one_line(_git(root, 'rev-parse', '--verify', '--quiet', '--end-of-options', f'{ref}^{{commit}}'))
    if out is None:  # git < 2.30: rev-parse has no --end-of-options
        out = _one_line(_git(root, 'rev-parse', '--verify', '--quiet', f'{ref}^{{commit}}'))
    return out if out is not None and COMMIT_SHA.match(out) else None


AGENT_WORKTREES = '.claude/worktrees/'


def _outside_agent_worktrees(paths: Iterable[str]) -> list[str]:
    """Agent worktrees (Agent isolation "worktree") are nested checkouts, untracked in the main tree: they matched no
    target, forced the full tier, and as a nested repository gave no content id, so nothing was reused."""
    return [path for path in paths if not path.replace('\\', '/').startswith(AGENT_WORKTREES)]


INDEX_LISTING = ('ls-files', '-v', '-s', '-z')  # `<tag> <mode> <blob> <stage>\t<path>`


def _index(root: Path) -> list[tuple[str, str]] | None:
    """(`<tag> <mode> <blob> <stage>`, path) of each index entry."""
    out = _git(root, *INDEX_LISTING)
    return None if out is None else [(meta, path) for meta, _, path in
                                     (record.partition('\t') for record in _nul_split(out))]


def _hidden_paths(root: Path) -> dict[str, bool] | None:
    """Index entries `git status` never looks at: assume-unchanged (lowercase tag) or skip-worktree (`S`). Value:
    True when skip-worktree (absent on disk = a sparse checkout, not a deletion)."""
    index = _index(root)
    return None if index is None else _hidden((meta[0], path) for meta, path in index)


def _hidden(tagged: Iterable[tuple[str, str]]) -> dict[str, bool]:
    return {path: tag in 'Ss' for tag, path in tagged if tag.islower() or tag == 'S'}


def _absent(root: Path) -> tuple[str, ...] | None:
    """What HEAD holds and the disk does not, by choice: a sparse checkout's files, a submodule with no checkout
    (`path/`). None: git cannot say."""
    index = _index(root)
    if index is None:
        return None
    hidden = _hidden((meta[0], path) for meta, path in index)
    modules = [path for meta, path in index if meta[2:].startswith('160000 ')]
    return (*(path for path, skip in hidden.items() if skip and not os.path.lexists(os.path.join(root, path))),
            *(f'{path}/' for path in modules if not os.path.lexists(os.path.join(root, path, '.git'))))


def _possibly_edited(root: Path, hidden: Mapping[str, bool]) -> set[str]:
    return {path for path, skip in hidden.items() if not skip or os.path.lexists(os.path.join(root, path))}


def _changed_since(root: Path, ref: str) -> tuple[str, ...] | None:
    sha = resolve_commit(root, ref)
    if sha is None:
        return None
    diff = _git(root, 'diff', '--name-only', '-z', '--no-renames', '--ignore-submodules=none', sha, '--')  # dirty tracked files too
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
    """Blob ids as `git add` would store them (filters on: autocrlf, .gitattributes), in ONE git call. So a plan too
    starts a clean filter the person's config names: without it a file by LFS or git-crypt never counts as tested."""
    if not paths:
        return []
    if any('\n' in path for path in paths):  # --stdin-paths is line-based
        return None
    out = _git(root, 'hash-object', '--stdin-paths', stdin=_encode(''.join(_stdin_path(p) + '\n' for p in paths)))
    if out is None:
        return None
    ids = out.split()
    return ids if len(ids) == len(paths) else None


def _file_modes(root: Path, paths: Sequence[str], held: Mapping[str, str]) -> dict[str, str]:
    """The mode `git add` would store for each regular file: the index's (`held`) where the disk shows none (the bit:
    Windows, core.fileMode false; a link kept as a file: core.symlinks false). Raises OSError for a file
    that cannot be read."""
    def is_on(setting: str) -> bool:
        return (_git(root, 'config', '--get', '--type=bool', setting) or 'true').strip() == 'true'

    links = {path for path in paths if held.get(path) == '120000'}
    if links and is_on('core.symlinks'):
        links = set()
    from_disk = bool(paths) and not WINDOWS and is_on('core.fileMode')

    def executable(path: str) -> bool:
        return bool(os.stat(os.path.join(root, path)).st_mode & 0o100) if from_disk else held.get(path) == '100755'

    return {path: '120000' if path in links else '100755' if executable(path) else '100644' for path in paths}


def _link_blob(path: str) -> str:
    target = os.readlink(path)
    return _blob_id(_encode(target.replace('\\', '/') if WINDOWS else target))


STATUS = ('--no-optional-locks', 'status', '--porcelain=v1', '-z', '--untracked-files=all', '--no-renames',
          '--ignore-submodules=none')  # a submodule's `ignore = all` must not hide it


def tree_entries(root: Path) -> dict[str, str] | None:
    """Path -> entry_id of the content git would commit now: HEAD's tree, with dirty and untracked (non-ignored)
    files re-hashed as the index would hold them, deleted files dropped. None when git fails or a submodule (or
    nested repository) has changes: no id, no reuse."""
    status = _git(root, *STATUS)
    index = _index(root)
    if status is None or index is None:
        return None
    hidden = _hidden((meta[0], path) for meta, path in index)
    # A conflict's path is there once per stage: git add takes the mode of stage 2, else 1, else 3.
    held = {path: meta.split(' ')[1] for meta, path in sorted(index, key=lambda e: {'3': 0, '1': 1}.get(e[0][-1], 2))}
    entries: dict[str, str] = {}
    gitlinks: set[str] = set()
    listing = _git(root, 'ls-tree', '-r', '-z', '--full-tree', 'HEAD')
    if listing is None and _git(root, 'rev-parse', '-q', '--verify', 'HEAD^{commit}') is not None:
        return None  # else unborn: start empty
    for record in _nul_split(listing or ''):
        meta, _, path = record.partition('\t')
        mode, kind, object_id = meta.split(' ', 2)
        entries[path] = entry_id(mode, object_id)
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
                entries[path] = entry_id('120000', _link_blob(on_disk))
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
        modes = _file_modes(root, to_hash, held)
    except OSError:
        return None
    if blobs is None:
        return None
    entries.update({path: entry_id(modes[path], blob) for path, blob in blobs.items()})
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

SHOWN_SLOWEST = 5      # the output names the slowest five; the record keeps `slowest` (default 10)
BUSY_TIMEOUT_SECONDS = 60
HEAVY_SECONDS = 30                 # a target expected to take this long (median, else its budget) waits for a free machine
CPU_PROBE_TIMEOUT_SECONDS = 10
TIMEOUT_BUDGETS = 5                 # default target timeout: 5 x budget_seconds, at least the floor
TIMEOUT_FLOOR_SECONDS = 300
FULL_TIMEOUT_BUDGETS = 2            # default full tier timeout: 2 x budget_minutes, at least the floor
FULL_TIMEOUT_FLOOR_SECONDS = 600


def _busy_gate(env: Mapping[str, str], argv: Sequence[str], ignore_cpu: bool = False,
               share: testing_budget.Share = testing_budget.Share()) -> testing_budget.Gate:
    """Pause, fewer pytest workers, or go (testing_budget.gate): `sessions.py busy --json` plus free memory. No
    sessions skill, or no answer: go as asked. `ignore_cpu`: another run's CPU never pauses or throttles this one."""
    resolved = resolve_argv(argv, env, Path('junit.xml'), None, Path('basetemp'))  # -n read as it will launch
    return testing_budget.gate(_busy_load(env), resolved[0] if resolved else argv, ignore_cpu=ignore_cpu,
                               share=share)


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


OWN_TIMEOUT_SECONDS = 10


def own_hold(env: Mapping[str, str]) -> str | None:
    """`sessions.py busy --own --json` before a turn: its held line while the calling session's own processes are over
    their limit; None otherwise. No sessions skill, no answer, an error or no session record: None (fail open: CI and
    plain terminals go on). Never the mid-run probe: a run's own workers never pause it."""
    script = _sessions_script(env)
    if not script.is_file():
        return None
    try:
        done = subprocess.run([sys.executable, str(script), 'busy', '--own', '--json'], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=OWN_TIMEOUT_SECONDS, env=dict(env))
        found = json.loads(done.stdout.decode('utf-8', 'replace'))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    if not isinstance(found, dict) or found.get('over') is not True:
        return None
    line = found.get('line')
    return line if isinstance(line, str) and line else "Held: this session's own processes are over their limit."


def _paused_line(unit: str, reason: str) -> dict[str, Any]:
    """The run record's pause line: which unit waited, why (the busy text), and the load reading then."""
    return {'kind': 'paused', 'time': stamp(now_utc()), 'unit': unit, 'reason': reason, 'load': _busy_load(os.environ),
            'who': _who()}


LOCK_GRACE_SECONDS = 60
LOCK_PENDING_TRIES = 40      # a delete-pending lock (Windows): this many waits of LOCK_PENDING_SECONDS, then held
LOCK_PENDING_SECONDS = 0.05
LOCK_GONE_TRIES = 5          # refusals, no lock there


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


def _live_holder(path: Path, timeout: float) -> tuple[str | None, str]:
    """(who holds this lock now, its text). None: a dead run's: its pid has ended, or it is older than the longer of
    `timeout` and the holder's own (fewer workers stretch it) plus a grace. OSError: no lock there."""
    age = time.time() - path.stat().st_mtime
    text = path.read_text(encoding='utf-8', errors='replace').strip()
    holder = text.splitlines()[0] if text else 'another run'
    held_for = max([timeout, *(int(found) for found in re.findall(r'^timeout (\d+)$', text, re.M))])
    return (None if age > held_for + LOCK_GRACE_SECONDS or _lock_holder_ended(holder) else holder), text


def _held_by_tree(folder: Path, name: str, timeout: float, tree: str) -> str | None:
    """Who holds the lock when it is a live run of the same worktree, or of a runner that names none (an older one, or
    one between its create and its write); else None."""
    try:
        holder, text = _live_holder(folder / 'locks' / f'{name}.lock', timeout)
    except OSError:
        return None
    named = re.search(r'^tree (.*)$', text, re.M)
    return holder if named is None or named[1] == tree else None


def _take_lock(folder: Path, unit: str, timeout: float, tree: str = '') -> str | None:
    """One run at a time of what the lock names (a target, or one of its copies: testing_copies) on this machine:
    locks/<unit>.lock, created exclusively. None = taken; else who holds it. A dead run's lock is replaced (_live_holder)."""
    path = folder / 'locks' / f'{unit}.lock'
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        attempts, pending, gone = 2, 0, 0
        while attempts > 0:
            try:
                descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except PermissionError:
                # Windows: a holder's lock is being deleted. None there each time: a real fault, run without a lock.
                gone = 0 if os.path.lexists(path) else gone + 1
                if gone > LOCK_GONE_TRIES:
                    raise
                pending += 1
                if pending > LOCK_PENDING_TRIES:
                    return 'another run'
                time.sleep(LOCK_PENDING_SECONDS)
                continue
            except FileExistsError:
                attempts, gone = attempts - 1, 0
                try:
                    holder, text = _live_holder(path, timeout)
                except OSError:
                    continue  # released between the two calls
                if holder is not None:
                    return holder
                try:
                    path.unlink()
                except OSError:
                    return text.splitlines()[0] if text else 'another run'
                continue
            with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
                handle.write(f'pid {os.getpid()}\ntimeout {math.ceil(timeout)}' + (f'\ntree {tree}' if tree else ''))
            return None
    except OSError:
        return None  # a record folder that cannot take a lock: run without one, as without a record
    return 'another run'


def _release_lock(folder: Path, unit: str) -> None:
    """Only this process's own: one held past its age limit may be another run's by now."""
    path = folder / 'locks' / f'{unit}.lock'
    for _ in range(LOCK_PENDING_TRIES):
        try:
            if path.read_text(encoding='utf-8', errors='replace').splitlines()[:1] != [f'pid {os.getpid()}']:
                return
            path.unlink()
        except PermissionError:  # Windows: another run reads it this instant; left behind it would hold the target
            time.sleep(LOCK_PENDING_SECONDS)
            continue
        except OSError:
            pass
        return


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
    shape_flags: list[dict[str, Any]] = field(default_factory=list)  # testing_shape flags of the --since change
    shape_exempt: list[dict[str, Any]] = field(default_factory=list)  # codeShape.exempt entries the change added
    narrowed: dict[str, testing_select.Narrowed] = field(default_factory=dict)  # targeted: test files per target
    picks: dict[str, list[str]] = field(default_factory=dict)  # target -> the changed paths that selected it
    proven: frozenset[str] = frozenset()  # heads already proven by a clean full pass: a whole reuse adds no line
    asked_full: bool = False            # --full said so (a fallback to the full tier is not)


def _shape_data(plan: RunPlan) -> dict[str, Any]:
    """shapeFlags and shapeExempt for the --json output and the record line, each only when non-empty."""
    return {**({'shapeFlags': plan.shape_flags} if plan.shape_flags else {}),
            **({'shapeExempt': plan.shape_exempt} if plan.shape_exempt else {})}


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
    narrowed: dict[str, testing_select.Narrowed] = {}
    picks: dict[str, list[str]] = {}
    entries = tree_entries(root)  # before the changed paths: a commit landing between is then unproven, never missed
    if args.full:
        scope = 'full tier (--full)'
    elif getattr(args, 'main', False) or getattr(args, 'target', None):
        main_names = [t.name for t in config.targets if t.main]
        if getattr(args, 'main', False) and not main_names:
            error = 'the map has no main tier (set main: true on its top seam targets)'
        names = main_names if getattr(args, 'main', False) else list(dict.fromkeys(args.target))
        flag = '--main' if getattr(args, 'main', False) else '--target'
        scope, source = f'target {", ".join(names)} ({flag})', flag
        not_running = {t.name: 'not named by --target' for t in config.targets if t.name not in names}
    elif args.since is None and args.files is None:  # a bare `run` guessed a base: the last full run, whatever it was
        error = 'nothing picked'
        scope = 'nothing picked'
    else:
        select_since = getattr(args, 'select_since', None) or args.since
        changed = changed_paths(root, select_since, args.files, last_head)
        if changed is None:
            error = no_changes_reason(root, select_since, args.files, last_head)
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
                if getattr(args, 'only', None):  # one target of the selection, narrowed as in the whole run
                    not_running.update({n: 'not named by --only' for n in names if n not in args.only})
                    names = [n for n in names if n in args.only]
                if (new_work := getattr(args, 'new_work', None)) is not None:  # --failed: only these paths pick targets
                    wanted = set(select(config, new_work).targets)
                    names = [n for n in names if n in wanted or config.target(n).always]
                uncovered = selection.uncovered
                if uncovered:
                    scope += f'; {len(uncovered)} not covered by any target'
                picks = {n: [p for p in touched if matches(config.target(n).inputs, p)
                             and (new_work is None or p in new_work or config.target(n).always)] for n in names}
                narrowed = testing_select.narrow(root, {n: (config.target(n).command, config.target(n).paths)
                                                        for n in names}, picks,
                                                 {n: [p for p in picks[n] if not matches(config.target(n).paths, p)]
                                                  for n in names})
                not_running.update({n: testing_select.NO_TEST_READS for n in names if narrowed[n].files == ()})
                names = [n for n in names if narrowed[n].files != ()]
    if args.plan and config.tool_versions:  # a dry run runs none of a project's commands; the id needs their output
        notes.append('tool_versions not checked: --plan runs no command, so no id and nothing shows as reused')
        identified = None
    else:
        identified = entries
    extras = extras_text(config, root) if identified is not None else ''
    fid = full_id(config, identified, extras) if identified is not None else None
    tids = {t.name: target_id(config, t, identified, extras) if identified is not None else None for t in config.targets}
    if identified is not None and (absent := _absent(root)) != ():  # their ids look the same with the path there
        blind = [t.name for t in config.targets
                 if absent is None or any(_may_read(t.inputs + t.keys + config.full_on, path) for path in absent)]
        tids.update(dict.fromkeys(blind))
        fid = None if blind or config.full.command is not None else fid
    if entries is None:
        notes.append('no content id (git failed, or a submodule or nested repository changed): nothing is reused')
    reuse = not args.fresh
    nothing_to_test = False
    if not full and not names and not uncovered and error is None:  # only from --since / --files
        if changed_count == 0:  # no changed path: usually a wrong base, and green would hide untested code
            error = f'nothing changed {source}: nothing to test; if code changed, the base is wrong'
        else:  # paths changed that no target reads: nothing can be affected, nothing is proven
            nothing_to_test = True
            not_running = {**{t.name: ('inputs changed: waits for the full tier (tier: full)' if t.full_only
                                                           else 'no changed path reaches it')
                              for t in config.targets},
                           **{n: why for n, why in not_running.items() if why == testing_select.NO_TEST_READS}}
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
                if (found := target_reuse(config, records, unit, tids.get(unit), now)) is not None:
                    reused[unit] = found
            partial_reuse = bool(reused)
    else:
        units = names
        for name in names:
            files = narrowed[name].files if name in narrowed else None
            if reuse and (found := target_reuse(config, records, name, tids[name], now, files)) is not None:
                reused[name] = found
    return RunPlan(full, scope, notes, units, reused, not_running, tuple(forced), entries, extras, fid, tids, uncovered, error, nothing_to_test, partial_reuse,
                   touched, narrowed=narrowed, picks=picks, proven=proven_heads(records), asked_full=bool(args.full))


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


def _unit_command(config: Config, unit: str, plan: RunPlan | None = None,
                  root: Path | None = None) -> tuple[tuple[str, ...], bool]:
    """The unit's argv; a narrowed target's (plan and root given): only its chosen test files."""
    if unit == 'full':
        return config.full.command or (), config.full.junit
    target = config.target(unit)
    files = plan.narrowed[unit].files if plan is not None and unit in plan.narrowed else None
    if files and root is not None:
        return testing_select.narrow_argv(target.command, files, root), target.junit
    return target.command, target.junit


def _unit_expected(records: Sequence[Mapping[str, Any]], plan: RunPlan, unit: str) -> float | None:
    """Expected seconds; a narrowed target's: the whole target's median times its share of the test files."""
    seconds = _expected(records, unit)
    narrowed = plan.narrowed.get(unit)
    return None if seconds is None else round(seconds * (narrowed.share if narrowed else 1.0), 3)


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
    """Median wall seconds of the unit's last 10 passed runs ('full': the whole tier's, on all the slots it asked for
    when any was); None without history."""
    timed = [r for r in records if r.get('kind') == 'run' and r.get('target') == unit and r.get('passed') is True
             and not r.get('reused') and not r.get('files')  # a narrowed run times part of the target
             and not (r.get('lane') and r.get('workers'))  # short lane's capped -n: slower than the map's
             and _number(r.get('seconds')) is not None]
    if unit == 'full':
        timed = [r for r in timed if not r.get('settled')] or timed
    seconds = [_number(r.get('seconds')) for r in timed[-SLOWER_HISTORY:]]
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
MODULE_COMMANDS = {'sizes': testing_sizes, 'shape': testing_shape_command, 'turn': testing_turn_wait, 'hold': testing_hold, 'behind': testing_behind, 'covered': testing_covered,
                   'forget-peaks': testing_peak_reset, 'worth': testing_worth, 'where': testing_where, 'proof': testing_proof, **REVIEW_CHECKS}  # each: add_parser, command


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='testing.py', description='Run the tests a change can affect; reuse a '
                                     'passed run on identical content.')
    commands = parser.add_subparsers(dest='command', required=True, metavar='command')
    run = commands.add_parser('run', help='run the selected tests (default: since the last passed full run)')
    pick = run.add_mutually_exclusive_group()
    pick.add_argument('--since', metavar='REF', help='paths changed since REF, dirty and untracked included')
    pick.add_argument('--files', nargs='+', metavar='P', help='these changed paths')
    pick.add_argument('--full', action='store_true', help='the full tier')
    pick.add_argument('--target', nargs='+', action='extend', metavar='NAME',
                      help='exactly these targets (repeatable, each flag adds): no selection, no full-tier fallback')
    pick.add_argument('--main', action='store_true', help="the main tier: the map's targets with main: true (a push's top seams)")
    pick.add_argument('--one', nargs=2, metavar=('TARGET', 'TEST'),
                      help="one named test through the target's `one` command: never escalates, reuses and records nothing")
    pick.add_argument('--failed', action='store_true', help="what the job's one targeted run failed, plus what the fix newly touches")
    run.add_argument('--job', metavar='ID', help='the job this targeted run is for (else SINTER_JOB, the branch, '
                     'the commits since REF); "none": not a job\'s run')
    run.add_argument('--fresh', action='store_true', help='reuse nothing')
    run.add_argument('--fix', action='store_true',
                     help='with --job: a run for the new head after review fixes changed a passed job; reuses what is unchanged')
    run.add_argument('--only', nargs='+', metavar='NAME',
                     help='with --since or --files: only these of the selected targets (behind runs one at a time)')
    run.add_argument('--plan', action='store_true', help='print selection, reuse and expected time; run nothing')
    run.add_argument('--no-record', action='store_true', help='write no record (CI)')
    run.add_argument('--except', dest='except_names', nargs='+', metavar='NAME',
                     help='with --full --no-record: leave these targets out (CI: targets a runner cannot run)')
    run.add_argument('--json', action='store_true', help='one JSON object on stdout')
    run.add_argument('--no-first-look', action='store_true', help=testing_first.HELP)
    run.add_argument('--queue', action='store_true', help='wait up to QUEUE_MINUTES for the test turn (a background job run)')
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
    testing_moment.begin()
    try:
        return _run_turn(args, turn)
    finally:
        testing_moment.end()
        turn.release()  # after the record lines and status: a waiting run reuses them


def _run_turn(args: argparse.Namespace, turn: testing_turn.Turn) -> int:
    report = _Report(args.json)
    root = repo_root(Path.cwd()) or Path.cwd()  # no git: the folder itself (full tier, no reuse)
    keyed = not args.plan and not testing_turn.nested(os.environ)  # a nested run bypasses the queue
    turn.key = testing_turn.worktree_key(root) if keyed else ''  # per worktree: a retry adopts its reservation
    # hard-limited callers (Pi, Codex) keep today's limit: a 30 min wait would outlive their call
    turn.queue_limit = testing_turn.QUEUE_MINUTES * 60.0 if args.queue and not testing_turn.hard_limited() else None
    try:
        config = load_config(root)
    except ConfigError as err:
        print(err, file=sys.stderr)
        if args.json:
            print(json.dumps({'exit': 2, 'error': str(err)}))
        return 2
    unknown = [name for name in dict.fromkeys(getattr(args, 'target', None) or []) if name not in {t.name for t in config.targets}]
    problem = f'--target names no such target: {", ".join(unknown)}' if unknown else except_problem(config, args)
    if problem is None and getattr(args, 'only', None) and (args.full or args.main or args.target or args.failed
                                                          or not (args.since or args.files)):
        problem = '--only narrows a --since or --files run'
    if problem is None and args.main and args.job:
        problem = '--job does not apply to --main: a main run is a push check, never a job\'s one run'
    if problem is not None:
        print(problem, file=sys.stderr)
        if args.json:
            print(json.dumps({'exit': 2, 'error': problem}))
        return 2
    if getattr(args, 'one', None):
        testing_moment.end()
        return _run_one(config, root, args, report)
    folder = record_dir(root, os.environ)
    proof = args.plan or testing_once.unlimited(args.job, os.environ)  # push-main reads the plan, land the gate's run
    project_folder = folder

    def recorded() -> list[dict[str, Any]]:
        return with_shared(testing_sandbox.run_records(project_folder, root, os.environ, proof), os.environ)

    if not (args.no_record or args.plan):
        folder, unwritten = testing_sandbox.run_folder(folder, root, os.environ)
        if unwritten:
            args.no_record = True
            report.note(f'run not recorded: {unwritten}')
        elif said := testing_sandbox.run_note(os.environ):
            report.note(said)
    turn.records = None if args.no_record else folder  # its wait for the turn: waits.jsonl beside runs.jsonl
    records = recorded()
    now = now_utc()
    if getattr(args, 'failed', False):
        testing_moment.end()
        return testing_rerun.run_failed(config, root, args, report, records, folder, turn, sys.modules[__name__])
    if args.fix and (args.target or args.files or args.main or args.full or not args.since):
        message = 'REFUSED: --fix needs --since BASE and no --target, --files, --main or --full'
        print(message, file=sys.stderr)
        if args.json:
            print(json.dumps({'exit': 2, 'error': message}))
        return 2
    # One reading of the ref: it may move while this run waits or its tests run, and the job's line names this base.
    base = args.select_since = resolve_commit(root, args.since) if args.since else None
    any_job = True
    if args.fix:  # selects from the change since the job's last run
        fixed_job = testing_once.job_id(root, args.job, args.since, os.environ)
        last = None if fixed_job is None else testing_once.last_run(records, fixed_job)
        if (start := testing_once.fix_start(last, base)) and _same_map(root, start):  # else the whole range again
            args.select_since, any_job = start, last is not None and last.get('any_job') is True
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
        plan.shape_flags, plan.shape_exempt, shape_said = testing_shape_command.run_lines(root, args.since, plan.touched,
                                                                                          config)
        report.data.update(scope=plan.scope, full=False, selected=[], not_running=plan.not_running,
                           nothing_to_test=True, sizeFlags=plan.size_flags, **_shape_data(plan))
        for text in [f'testing.py run: {plan.scope}', *sizes_said, *shape_said]:
            report.say(text)
        report.say('NOTHING TO TEST: no target reads the changed paths (nothing run, nothing proven)')
        for name, why in plan.not_running.items():
            if 'full tier' in why or why == testing_select.NO_TEST_READS:
                report.say(f'  {name}  {why}')
        return report.finish(0)
    job = None
    if not (args.full or args.main or args.no_record or args.plan or turn.nested):  # one targeted run per job
        job = testing_once.job_id(root, args.job, args.since, os.environ)
        done = None if job is None else testing_once.last_run(records, job)
        head_now = testing_once._git(root, 'rev-parse', 'HEAD').strip()
        state = _git(root, *STATUS)
        dirty = state is None or any(not record.startswith('?? ') for record in _nul_split(state))
        why = _plan_unproven(config, root, plan, base)[1] if job is not None and base and not args.only else None
        if why:  # known before the tests: they would only have to run again
            report.note(f"will not be the job's proof: {why}")
        fixing = bool(args.fix and done is not None and not dirty and testing_once.fix_allowed(done, head_now, base))
        blocked = None
        if fixing and done.get('head') == head_now:  # the same head again: only a run that can prove it, once
            blocked = why or (testing_once.FRESH if args.fresh else None)
            fixing = blocked is None
        if args.fix and done is not None and not fixing:
            message = testing_once.fix_refusal(job, done, head_now, blocked)
            print(message, file=sys.stderr)
            if args.json:
                print(json.dumps({'exit': 2, 'error': message}))
            return 2
        if done is not None and not fixing and any(unit not in plan.reused for unit in plan.units):
            message = testing_once.refusal(job, done, base)
            print(message, file=sys.stderr)
            if args.json:
                print(json.dumps({'exit': 2, 'error': message}))
            return 2
    plan.shape_flags, plan.shape_exempt, shape_said = testing_shape_command.run_lines(root, args.since, plan.touched,
                                                                                      config)  # exit unchanged
    testing_moment.end()
    if not args.plan:
        if not args.no_first_look and testing_first.failed(config, root, records, plan, report, sys.modules[__name__]):
            return report.finish(1)
        holder = testing_lanes.turn_or_holder(turn, config, root, records, plan, report, sys.modules[__name__])
        if holder is not None:
            report.note(testing_turn.paused_note(holder))
            if not args.no_record:
                unit = 'full' if plan.full else next((u for u in plan.units if u not in plan.reused), plan.units[0])
                reason = 'memory' if turn.memory_gated else f'test turn held ({holder})'
                _append_lines(folder, [_paused_line(unit, reason)])
            return report.finish(PAUSED_EXIT)
        # Own-load check once a turn is taken (review F2): light or reused runs take none; a turn held by another run
        # (this session's own included) queues above first. A nested run is its holder's own work: never held by it.
        if turn.descriptors and not turn.nested and (held := own_hold(os.environ)) is not None:
            report.note(f'PAUSED: {held}')
            if not args.no_record:
                unit = 'full' if plan.full else next((u for u in plan.units if u not in plan.reused), plan.units[0])
                _append_lines(folder, [_paused_line(unit, 'own load')])
            return report.finish(PAUSED_EXIT)  # the turn goes at release, after the record line
        if turn.descriptors:  # the run that held it may have passed the same content
            records = recorded()
            now = now_utc()
            testing_moment.begin()
            fresh = plan_run(config, root, records, args, now)
            testing_moment.end()
            widened = fresh.full and not plan.full  # its slots were taken for a targeted run: never the full tier
            # nor a unit the slot info does not name: another worktree checks the info before running it
            planned = {u for u in plan.units if u not in plan.reused}
            grown = not {u for u in fresh.units if u not in fresh.reused} <= planned
            if fresh.error is None and not fresh.nothing_to_test and not widened and not grown:  # else as planned
                fresh.size_flags = plan.size_flags
                fresh.shape_flags, fresh.shape_exempt = plan.shape_flags, plan.shape_exempt
                plan = fresh
    to_run = [unit for unit in plan.units if unit not in plan.reused]
    cannot: dict[str, str] = {}
    for unit in to_run:
        argv, junit = _unit_command(config, unit, plan, root)
        if resolve_argv(argv, os.environ, Path('junit.xml') if junit else None, root, Path('basetemp')) is None:
            cannot[unit] = _cannot_start_reason(argv, os.environ)
    gates: dict[str, testing_budget.Gate] = {}  # unit -> the machine's answer, asked before it runs
    startable = len([unit for unit in to_run if unit not in cannot])  # the count turn_or_holder packs by
    lanes = testing_lanes.run_lanes(config, plan.full, startable, turn)
    ctx = testing_lanes.LaneContext(config, root, folder, folder, records, plan, turn, report, args, cannot, gates,
                                    not args.no_record, lanes, sys.modules[__name__])
    first = testing_lanes.first_unit(ctx, to_run)
    if plan.full and first is not None and not args.plan and not turn.nested:  # --full or a fallback: one heavy run
        first_argv = _unit_command(config, first, plan, root)[0]
        gates[first] = testing_turn.wait_for_memory(lambda: _busy_gate(
            os.environ, first_argv, share=testing_lanes.worker_share(ctx, first, first_argv, not turn.others_held())),
            report.note)
        if (busy := gates[first].pause) is not None:
            report.note(f'PAUSED: the machine is busy ({busy}): the full tier waits for a free machine'
                        + _place_kept(turn))
            if not args.no_record:
                _append_lines(folder, [_paused_line('full', busy)])
            return report.finish(PAUSED_EXIT)

    report.data.update(scope=plan.scope, full=plan.full, selected=plan.units, not_running=plan.not_running,
                       sizeFlags=plan.size_flags, files={u: list(n.files) for u, n in plan.narrowed.items() if n.files},
                       **_shape_data(plan))
    report.say(f'testing.py run: {plan.scope}; {len(to_run)} to run, {len(plan.reused)} reused, '
               f'{len(plan.not_running)} not running')
    for text in plan.notes:
        report.note(text)
    for text in [*sizes_said, *shape_said]:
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
            expected = f'  expected {_seconds_text(_unit_expected(records, plan, unit))}' if args.plan else ''
            report.say(f'{"RUN":<11}{unit}{expected.replace("?", "unknown")}')
            if (narrowed := plan.narrowed.get(unit)) is not None and (narrowed.files or args.plan):
                shown = 'files: ' + ', '.join(narrowed.files) if narrowed.files else 'whole: ' + narrowed.why_whole
                report.say(' ' * 11 + shown)
    if not plan.full and to_run:
        each = [_unit_expected(records, plan, unit) for unit in to_run]
        for text in testing_select.warning(plan.narrowed, plan.picks, to_run, None if None in each else sum(e or 0.0 for e in each)):
            report.say(text)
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
            each = [_unit_expected(records, plan, unit) for unit in to_run if unit not in cannot]
            total = None if None in each else sum(e or 0.0 for e in each)
        for note in testing_turn.plan_notes(os.environ):
            report.say(note)
        report.say(f'plan: nothing run or recorded; expected {_seconds_text(total).replace("?", "unknown")}')
        return report.finish(0)

    recordable = not args.no_record
    with tempfile.TemporaryDirectory(prefix='sinter-tests-', ignore_cleanup_errors=True) as temp:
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
        ctx.work, ctx.recordable = work, recordable
        ran = testing_lanes.run_units(ctx, to_run)
        outcomes = ran.outcomes
        if ran.paused is not None:  # a busy machine: a targeted run keeps the targets that ran (the rerun reuses them)
            note, unit, reason = ran.paused
            report.note(note)
            if recordable:
                done = [u for u in ran.started if outcomes[u].word in ('PASS', 'FAIL')]
                lines = [*_run_fields(_record_lines(config, root, plan, done, outcomes, report, tier_line=False,
                                                    fresh=args.fresh, ran=ran), turn, job),
                         _paused_line(unit, reason)]
                if _append_lines(folder, lines):
                    rebuild_status(folder, config, main_root(root), now)
            return report.finish(PAUSED_EXIT)
        lines = _run_fields(_record_lines(config, root, plan, ran.started, outcomes, report, fresh=args.fresh,
                                          ran=ran), turn, job)
        if job is not None and not args.only:  # --only: a part, the job's run is still to come
            head, why = _plan_unproven(config, root, plan, base)
            line = testing_once.job_line(job, head, outcomes, stamp(now_utc()), _who(), base, why is None,
                                         fix=fixing, not_run=[unit for unit in to_run if unit not in outcomes],
                                         any_job=any_job)
            # all reused: never a line that would hide an earlier failure or vanished test, or repeat a proof
            news = done is None or not (done.get('failed') or done.get('gone')) \
                and testing_once.fix_start(done, base) != head
            if line and (outcomes or why is None and base and (fixing or news)):
                lines = [*lines, line]
            if line and line.get('not_run'):
                report.note(testing_once.not_run_text(line['not_run']))
            elif base and why:
                report.note(testing_once.unproven_note(why, bool(line and line['failed'])))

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
    if job is not None and not args.only:
        say_repeated(config, records, [unit for unit, outcome in outcomes.items() if outcome.word == 'FAIL'], report)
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
    wall = f' (wall {_seconds_text(ran.wall_seconds)})' if lanes > 1 else ''
    report.say(f'total {_seconds_text(sum(o.seconds for o in outcomes.values()))}{wall}: '
               f'{counts + ", " if counts else ""}{len(plan.reused)} reused; flags: '
               + ('; '.join(flags) if flags else 'none'))
    return report.finish(code)


def say_repeated(config: Config, records: Sequence[Mapping[str, Any]], failed: Sequence[str], report: _Report) -> None:
    heavy = [unit for unit in failed if _is_heavy(config, records, unit, unit == 'full')]
    for text in testing_once.repeated(records, heavy, _who()['session'], now_utc().timestamp()):
        report.note(text)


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
    with tempfile.TemporaryDirectory(prefix='sinter-tests-', ignore_cleanup_errors=True) as temp:
        work = Path(temp)
        for sub in ('logs', 'junit'):
            (work / sub).mkdir(exist_ok=True)
        outcome = run_command(name, argv, root, work, _timeout(config, name), False)
        report.result(outcome, keep_log=False)
    return report.finish(1 if outcome.word == 'FAIL' else 3 if outcome.word == 'CANNOT RUN'
                         else PAUSED_EXIT if outcome.word == 'PAUSED' else 0)


def _same_map(root: Path, commit: str) -> bool:
    """Whether the test map is as `commit` holds it: another map may give an earlier change of the job another target.
    False too for a commit git no longer knows."""
    return _git(root, 'diff', '--name-only', commit, '--', MAP_PATH) == ''


def _may_read(patterns: Sequence[str], path: str) -> bool:
    """Whether a pattern matches `path`; for a submodule (`a/b/`), whether one matches it or could match a path in it."""
    if not path.endswith('/'):
        return matches(patterns, path)
    folder = path[:-1].split('/')

    def reaches(pattern: str) -> bool:
        parts = pattern.split('/')
        for part, name in zip(parts, folder):
            if part == '**':
                return True
            if not matches((part,), name):
                return False
        return len(parts) >= len(folder)

    return any(map(reaches, patterns))


def _unproven(config: Config, root: Path, tested: Mapping[str, str] | None, base: str | None,
              untargeted: Sequence[str], whole: bool) -> tuple[str | None, str | None]:
    """HEAD now, and why a run that started on the content `tested` does not prove base..HEAD (None: it does). It does
    when `base` is in HEAD's history (else a commit of the range may hold what `base` had already, and was never
    selected), every path that needs a test is the same in HEAD's tree (an untracked file, or a commit landed
    meanwhile, differs there), no tracked file has an uncommitted edit now (made while the tests ran, they may have
    read it; one undone before their end is not seen), and no changed path is `untargeted`. `whole`: the full command
    ran, which may read any path."""
    counted = _counted(config)
    patterns = config.full_on + tuple(p for target in config.targets for p in target.inputs + target.keys)

    def read(path: str) -> bool:
        return whole or _may_read(patterns, path)

    def content(entries: Mapping[str, str]) -> str:
        return _content_id(entries, lambda path: counted(path) or read(path), '')

    ran_on = None if tested is None else content(tested)
    head, same = committed_tree(_git, root, ran_on, _hidden_paths, content, read)
    if tested is None:
        return head, testing_once.NESTED
    if head is not None and base is not None and _git(root, 'merge-base', '--is-ancestor', base, head) is None:
        return head, testing_once.OUTSIDE
    if not same or _git(root, 'status', '--porcelain', '--untracked-files=no') != '':
        return head, testing_once.NOT_HEAD
    edited = _hidden_edited(root, _hidden_paths(root) or {})  # assume-unchanged files: status is silent about them
    if edited is None or any(counted(path) or read(path) for path in edited):
        return head, testing_once.NOT_HEAD
    try:
        same_map = load_config(root) == config  # read at the start, before any wait for a turn
    except ConfigError:
        same_map = False
    return head, testing_once.no_target(untargeted) if same_map else testing_once.OTHER_MAP


def _plan_unproven(config: Config, root: Path, plan: RunPlan, base: str | None) -> tuple[str | None, str | None]:
    return _unproven(config, root, plan.entries, base, _untargeted(config, plan.uncovered, plan.forced),
                     'full' in plan.units)


def _untargeted(config: Config, uncovered: Sequence[str], forced: Sequence[str]) -> Sequence[str]:
    """The changed paths nothing tests: beside a full_on path too, unless a full command (it may read them) ran."""
    return uncovered or (() if config.full.command is not None else forced)


def _place_kept(turn: testing_turn.Turn) -> str:
    """A busy or already-running pause before the first heavy unit: the run's queue place stands again, ahead of
    newcomers (said on the PAUSED line, whose prefix keeps the callers' hold). '' when there is none to keep."""
    return f'; {testing_turn.reserved_note()}' if turn.reserve_place() else ''


def _run_fields(lines: list[dict[str, Any]], turn: testing_turn.Turn, job: str | None = None) -> list[dict[str, Any]]:
    """Run lines gain their job, the slots this run held, what each overlapped and how long it waited; a measured peak
    names how it was measured (a reserve reads only peaks measured this machine's way)."""
    for line in lines:
        if line.get('kind') == 'run':
            line.update(turn.run_fields(line.get('target')), **({'job': job} if job else {}))
            if line.get('peak_rss_bytes') is not None:
                line['peak_scope'] = testing_peak.PEAK_SCOPE
    return lines


def _record_lines(config: Config, root: Path, plan: RunPlan, to_run: Sequence[str],
                  outcomes: Mapping[str, Outcome], report: _Report, tier_line: bool = True,
                  fresh: bool = False, ran: testing_lanes.Ran | None = None) -> list[dict[str, Any]]:
    """A line per executed target, and a full line when the full tier executed a command (`ran`: side by side). An
    id whose content changed while the tests ran (another session's edit) is recorded None: never reused."""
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
    head, clean = committed_tree(_git, root, fid if plan.full else None, _hidden_paths,
                                 lambda tree: full_id(config, tree, plan.extras))
    who, forced = _who(), list(plan.forced)

    def line(target: str, command: Sequence[str], config_hash: str, target_id_: str | None,
             covers: dict[str, Any] | None, outcome: Outcome, passed: bool) -> dict[str, Any]:
        return {'kind': 'run', 'time': stamp(outcome.started), 'head': head, 'target': target,
                'command': list(command), 'config': config_hash, 'target_id': target_id_, 'full_id': fid,
                'covers_ids': covers, 'exit': outcome.exit, 'passed': passed, 'seconds': outcome.seconds,
                'test_seconds': outcome.test_seconds, 'slowest': outcome.slowest[:config.slowest],
                'forced_full_by': forced, 'reason': outcome.reason, 'who': who,
                'cpu_percent': outcome.cpu_percent, 'peak_rss_bytes': outcome.peak_rss_bytes,
                'sizeFlags': plan.size_flags, **_shape_data(plan), 'fresh': fresh,
                **({'committed_tree': clean} if target == 'full' else {}),
                **({} if outcome.processes is None else {'processes': outcome.processes}),
                **({} if outcome.workers is None else {'workers': outcome.workers})}

    if whole is not None:  # push-main asks for a full line on its exact sha: a reuse records one unless proven
        if head in plan.proven or (whole.get('head') == head and not clean):  # a dirty one there adds nothing
            return []
        covers = {name: {**entry, 'time': pass_time(whole, name)} for name in (whole.get('covers_ids') or {})
                  if (entry := _cover(whole, name)) is not None}  # the executed pass's time: the age cap stays
        reused = line('full', config.full.command or (), config.hashes['full'], None, covers,
                      Outcome('full', 'PASS', 0, 0.0, now_utc(), test_seconds=0.0), True)
        return [{**reused, 'reused': sorted(plan.reused), 'whole_reuse': True}]  # times nothing: status skips it
    lines = [{**line(o.name, _unit_command(config, o.name, plan, root)[0], config.hashes[o.name], tids.get(o.name),
                     None, o, o.word == 'PASS'), **testing_lanes.side_fields(ran, o.name)}
             for o in executed if o.name != 'full']
    for record in lines:  # `files`: a narrowed run, reused for those files only (target_reuse)
        if (narrowed := plan.narrowed.get(record['target'])) is not None and narrowed.files:
            record['files'] = list(narrowed.files)
    if plan.full and tier_line:
        tier = [outcomes[u] for u in to_run]  # the targets run now; the others (partial_reuse) rest on their passes
        passed = all(o.word == 'PASS' for o in tier)
        first_bad = min((o for o in tier if o.word != 'PASS'), key=lambda o: o.reason == 'timeout', default=None)
        timed = [o.test_seconds for o in executed]
        seconds, started, cpu = testing_lanes.tier_timing(ran, tier)  # side by side: wall, earliest, first reading
        summary = Outcome('full', 'PASS' if passed else 'FAIL', 0 if first_bad is None else first_bad.exit,
                          seconds, started,
                          first_bad.reason if first_bad is not None and first_bad.reason == 'timeout'
                          else 'all skipped' if 'full' in outcomes and outcomes['full'].reason == 'all skipped' else None,
                          round(sum(t or 0.0 for t in timed), 3) if None not in timed else None,
                          sorted((c for o in tier for c in o.slowest), key=lambda c: -c[1]),
                          cpu_percent=cpu,
                          processes=outcomes['full'].processes if 'full' in outcomes else None,
                          peak_rss_bytes=outcomes['full'].peak_rss_bytes if 'full' in outcomes else None,
                          workers=next((o.workers for o in tier if o.workers), None))
        skipped = {n for n, o in outcomes.items() if o.reason == 'all skipped'}  # left out: a partial reuse reruns it
        covers = None if plan.entries is None else \
            {n: {'id': i, 'config': config.hashes[n]} for n, i in tids.items() if i is not None and n not in skipped}
        if covers is not None and plan.partial_reuse:  # a reused target keeps the time of the pass it rests on
            for name in covers.keys() & plan.reused.keys():
                covers[name]['time'] = pass_time(plan.reused[name], name)
        partial = {'reused': sorted(plan.reused)} if plan.partial_reuse else {}
        lines.append({**line('full', config.full.command or (), config.hashes['full'], None, covers, summary, passed),
                      **testing_lanes.side_fields(ran, 'full'), **partial})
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
    folder = record_dir(root, os.environ)
    status = rebuild_status(folder, config, main_root(root), now_utc())
    status['behind'] = testing_behind.open_failures(folder)  # landed work's open failures (behind passes)
    if sandboxed := testing_sandbox.last_runs(folder, root):  # shown apart: no field a reader takes as proof
        status['sandbox_runs'] = sandboxed
    lines = [*_status_lines(status), *testing_sandbox.status_lines(sandboxed), *testing_behind.status_lines(folder)]
    print(json.dumps(status, indent=2) if args.json else '\n'.join(lines))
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
    if (refused := testing_sandbox.refusal(args, os.environ)) is not None:
        print(refused, file=sys.stderr)
        return 2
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
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print('\nStopped (Ctrl+C): the tests it started have ended.', file=sys.stderr)
        sys.exit(130)
