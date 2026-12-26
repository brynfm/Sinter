"""Graph freshness: the main root, the stamp, what changed since it, and a worktree's branch changes."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import subprocess
import tempfile
import time
from pathlib import Path

import git_start
from graph_run import find_git

GRAPH_DIR = 'graphify-out'
GRAPH_FILE = 'graph.json'
STAMP_FILE = '.sinter_graph_stamp.json'
IGNORE_FILE = '.graphifyignore'
ROOTS_FILE = 'roots.json'  # <state>: {"roots": [absolute resolved main roots]}, written by setup
# Source languages a lookup answers about: a subset of upstream's detect.CODE_EXTENSIONS; data and markup formats left
# out (no definitions or calls), so their edits never mark the graph old.
CODE_SUFFIXES = frozenset({
    '.py', '.ts', '.tsx', '.mts', '.cts', '.js', '.jsx', '.mjs', '.cjs', '.go', '.rs', '.java', '.kt', '.kts', '.scala',
    '.groovy', '.c', '.h', '.cc', '.cpp', '.cxx', '.hpp', '.cu', '.cuh', '.m', '.mm', '.cs', '.vb', '.fs', '.swift',
    '.rb', '.php', '.lua', '.luau', '.zig', '.dart', '.ex', '.exs', '.erl', '.ml', '.mli', '.jl', '.r', '.sol', '.vue',
    '.svelte', '.astro', '.ps1', '.psm1', '.sh', '.bash',
})
WRITE_PROBE_PREFIX = '.sinter-write-probe-'
DAY_SECONDS = 86400
HASH = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')


def git(cwd: Path, *args: str) -> str | None:
    """Git's stdout, or None when git fails or is missing. Its own folder or the
    main tree: a chat reads the code it works on. find_git's folder goes first on PATH: git_start looks it up there."""
    try:
        program = find_git(os.environ.get('PATH', ''), os.getcwd())
        if program is None:
            return None
        path = os.pathsep.join([os.path.dirname(program), os.environ.get('PATH', '')])
        done = git_start.git(cwd, *args, seconds=60, env={**os.environ, 'PATH': path}, own=True)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return done.stdout.decode('utf-8', errors='replace') if done.returncode == 0 else None


def main_root(cwd: Path) -> Path | None:
    """The main tree's root, also from a worktree; None outside git."""
    common = git(cwd, 'rev-parse', '--path-format=absolute', '--git-common-dir')
    if common is None:
        return None
    common_dir = Path(common.strip())
    if common_dir.name == '.git':
        return common_dir.parent
    top = git(cwd, 'rev-parse', '--show-toplevel')  # submodule or unusual layout: its own top
    return Path(top.strip()) if top and top.strip() else None


def graph_dir(main: Path) -> Path:
    return main / GRAPH_DIR


def graph_path(main: Path) -> Path:
    return main / GRAPH_DIR / GRAPH_FILE


def recorded_roots(state: Path) -> list[str]:
    try:
        roots = json.loads((state / ROOTS_FILE).read_text(encoding='utf-8'))['roots']
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return [root for root in roots if isinstance(root, str)] if isinstance(roots, list) else []


def is_link(path: Path) -> bool:
    """A symlink, or a Windows junction (Path.is_junction needs 3.12)."""
    try:
        return _links(os.lstat(path))
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _links(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or (
        os.name == 'nt' and info.st_reparse_tag in (stat.IO_REPARSE_TAG_SYMLINK, stat.IO_REPARSE_TAG_MOUNT_POINT))


def graph_tracked(main: Path) -> bool:
    # icase: on a case-insensitive disk a tracked Graphify-Out/ is the same folder. Git failing counts as tracked.
    return git(main, 'ls-files', '-z', '--', f':(icase){GRAPH_DIR}') != ''


def graph_linked(main: Path) -> bool:
    """The folder, or anything in it: Graphify writes more files there than Sinter names."""
    folders = [graph_dir(main)]
    if is_link(folders[0]):
        return True
    for folder in folders:  # grows as it goes
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if _links(entry.stat(follow_symlinks=False)):
                        return True
                    if entry.is_dir(follow_symlinks=False):
                        folders.append(Path(entry.path))
        except FileNotFoundError:
            continue
        except OSError:
            return True
    return False


def set_up_here(main: Path, state: Path) -> bool:
    """Setup's record in <state> says so, never the repository: a clone may commit a graphify-out/ (planted answers) or
    link it elsewhere (writes outside the tree). Checked before anything in graphify-out is read."""
    try:
        here = os.path.normcase(main.resolve())
    except (OSError, RuntimeError):
        return False
    if here not in {os.path.normcase(root) for root in recorded_roots(state)}:
        return False
    return not (graph_tracked(main) or graph_linked(main))


def _graph_owned(path: str) -> bool:
    return path == IGNORE_FILE or path == GRAPH_DIR or path.startswith(GRAPH_DIR + '/')


def _is_code(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in CODE_SUFFIXES


def current_head(root: Path) -> str | None:
    head = git(root, 'rev-parse', '--verify', '--quiet', 'HEAD')
    return head.strip() if head else None


def porcelain(root: Path) -> tuple[list[str], str]:
    """(paths in `git status`, digest of those entries); graph-owned paths left out."""
    raw = git(root, 'status', '--porcelain=v1', '-z', '--untracked-files=all') or ''
    tokens = raw.split('\0')
    entries: list[str] = []
    paths: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if len(token) < 4:
            continue
        status, path = token[:2], token[3:]
        names = [path]
        if 'R' in status or 'C' in status:  # -z: the source path follows as its own token
            if index < len(tokens) and tokens[index]:
                names.append(tokens[index])
            index += 1
        names = [name for name in names if not _graph_owned(name)]
        if names:
            entries.append(status + ' ' + '\0'.join(names))
            paths.extend(names)
    return paths, hashlib.sha256('\n'.join(entries).encode('utf-8')).hexdigest()


def _name_list(raw: str | None) -> list[str]:
    return [name for name in (raw or '').split('\0') if name]


def make_stamp(main: Path, graphify_version: str | None) -> dict:
    """Taken before `update`; written only after it exits 0."""
    paths, digest = porcelain(main)
    return {'head': current_head(main), 'porcelain_digest': digest, 'porcelain_paths': paths, 'time': time.time(),
            'graphify_version': graphify_version}


def _valid_time(value: object) -> bool:
    try:
        return isinstance(value, (int, float)) and math.isfinite(value) and 0 <= value <= time.time() + DAY_SECONDS
    except OverflowError:  # an integer past float's range
        return False


def read_stamp(main: Path) -> dict | None:
    """The stamp, or None when missing or malformed. head checked as a hash: it reaches git's argv."""
    try:
        stamp = json.loads((graph_dir(main) / STAMP_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(stamp, dict) or not _valid_time(stamp.get('time')):
        return None
    paths = stamp.get('porcelain_paths')
    if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
        return None
    head = stamp.get('head')
    if head is not None and not (isinstance(head, str) and HASH.fullmatch(head)):
        return None
    return stamp


def write_stamp(main: Path, stamp: dict) -> None:
    """Temp file + replace: a reader never sees half a stamp. Raises OSError when the folder refuses writes."""
    folder = graph_dir(main)
    handle, temp = tempfile.mkstemp(dir=folder, prefix=STAMP_FILE + '.', suffix='.tmp')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as out:
            json.dump(stamp, out)
        os.replace(temp, folder / STAMP_FILE)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def writable(folder: Path) -> bool:
    try:
        handle, temp = tempfile.mkstemp(dir=folder, prefix=WRITE_PROBE_PREFIX)
    except OSError:
        return False
    os.close(handle)
    Path(temp).unlink(missing_ok=True)
    return True


def head_moved(main: Path, stamp: dict) -> bool:
    return current_head(main) != stamp.get('head')


def stale(main: Path, stamp: dict) -> list[str]:
    """Code files the graph may not reflect: HEAD diff since the stamp, `git status` paths when its digest moved,
    tracked code files modified after the stamp's time."""
    changed: set[str] = set()
    old_head, head = stamp.get('head'), current_head(main)
    if old_head != head:
        diff = git(main, 'diff', '--name-only', '-z', old_head, head, '--') if old_head and head else None
        changed.update(_name_list(diff if diff is not None else git(main, 'ls-files', '-z')))
    status_paths, digest = porcelain(main)
    if digest != stamp.get('porcelain_digest'):
        changed.update(status_paths)
    since = float(stamp['time'])
    for name in set(_name_list(git(main, 'ls-files', '-z'))) | set(status_paths):
        if name in changed or not _is_code(name):
            continue
        try:
            if (main / name).stat().st_mtime > since:
                changed.add(name)
        except OSError:
            continue
    return sorted(name for name in changed if _is_code(name) and not _graph_owned(name))


def _normal(path: str) -> str:
    path = path.replace('\\', '/')
    return path[2:] if path.startswith('./') else path


def _same_file(target: str, changed: str) -> bool:
    target, changed = _normal(target), _normal(changed)
    if changed == target or changed.endswith('/' + target):
        return True
    if '/' not in target and '.' in target:  # importers takes a module name too: a.b -> a/b.<suffix>
        module = target.replace('.', '/')
        stem = os.path.splitext(changed)[0]
        return stem == module or stem.endswith('/' + module)
    return False


def touches(main: Path, changed: list[str], file_lookup: bool, target: str) -> bool:
    """A changed file is the queried FILE, or holds the queried NAME (substring read of the changed files only)."""
    if file_lookup:
        return any(_same_file(target, name) for name in changed)
    needle = target.rsplit('.', 1)[-1].encode('utf-8')  # Foo.bar is defined as bar
    for name in changed:
        try:
            if needle in (main / name).read_bytes():
                return True
        except OSError:  # deleted: it may have held the definition
            return True
    return False


def refresh_needed(main: Path, stamp: dict, changed: list[str], file_lookup: bool, target: str) -> bool:
    """A change touching the query; or HEAD moved with no code change (rebase): cheap, keeps the stamp current."""
    if changed:
        return touches(main, changed, file_lookup, target)
    return head_moved(main, stamp)


def branch_changes(cwd: Path, stamp: dict) -> list[str]:
    """From a worktree: files differing from the graph's commit (stamp head), its `git status` paths, and main's
    uncommitted code the graph indexed (stamp porcelain_paths); [] in the main tree."""
    main = main_root(cwd)
    top = git(cwd, 'rev-parse', '--show-toplevel')
    if main is None or top is None or same_path(Path(top.strip()), main):
        return []
    worktree = Path(top.strip())
    names: set[str] = {path for path in stamp['porcelain_paths'] if _is_code(path)}
    if stamp.get('head'):
        names.update(_name_list(git(worktree, 'diff', '--name-only', '-z', stamp['head'], '--')))
    names.update(porcelain(worktree)[0])
    return sorted(name for name in names if not _graph_owned(name))


def same_path(first: Path, second: Path) -> bool:
    try:
        return first.resolve() == second.resolve()
    except OSError:
        return False


LOCATION = re.compile(r':L?\d+(?:[-,]\S*)?$')


def _answer_path(line: str, main: Path, affected: bool) -> str:
    """The repo-relative file an answer line points at. `affected`: `- <label> [<relation>] <file>:L<n>[,L<n>]`; the
    other lookups: `<file>:<n>  <text>`."""
    text = line.strip()
    place = text.rpartition('] ')[2] if affected else text.split('  ', 1)[0]
    path = os.path.normcase(LOCATION.sub('', place)).replace('\\', '/')
    for root in (main, main.resolve()):
        path = path.removeprefix(os.path.normcase(root).replace('\\', '/') + '/')
    return _normal(path)


def drop_branch_lines(lines: list[str], branch_files: list[str], main: Path, affected: bool) -> tuple[list[str], int]:
    """Answer lines pointing into a branch-changed file: dropped (the graph has main's copy)."""
    if not branch_files:
        return lines, 0
    changed = {os.path.normcase(name).replace('\\', '/') for name in branch_files}
    kept = [line for line in lines if _answer_path(line, main, affected) not in changed]
    return kept, len(lines) - len(kept)
