"""The rename window (spec F): one command, run from a terminal outside the checkout, every Claude Code window, VS
Code and Antigravity closed. Part 1: F0 (copy itself into the stamp folder, run the copy there, wait) and F1 (every
precondition checked, the full list refused, nothing changed; then the one question), plus the window record.

Stdlib only, never imports cidelib: the checkout moves under it. Old names (`cide`, `CIDE`) are literal by design.
Never kills, never pushes. Every git call carries GIT_ENV and GIT_FLAGS (no prompt, no background maintenance)."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GIT_ENV = {'GIT_ASK_YESNO': 'false', 'GIT_TERMINAL_PROMPT': '0'}
GIT_FLAGS = ('-c', 'gc.auto=0', '-c', 'maintenance.auto=false', '-c', 'credential.interactive=never')
STEPS = ('F0', 'F1', 'F2', 'F3', 'F4', 'F5', 'F6', 'F7', 'F8', 'F9')
PHASES = ('before', 'after')

TAG = 'pre-sinter'
BRANCH = 'sinter-rename'
MAIN = 'main'
NEW_FOLDER_NAME = 'Sinter'
SINTER_NAME = 'Sinter'
SINTER_EMAIL = 'sinter@example.invalid'
SELF_PATH = 'scripts/sinter_window.py'  # this script's path in the repo: the copy is checked against the tag's blob
MIGRATION_FOLDER = 'sinter-migration'
WINDOW_FILE = 'window.json'
OLD_STATE = 'cide'
NEW_STATE = 'sinter'
HELD_DONES_PREFIX = 'heldDones:'  # coordinator mod store key (mods/coordinator/hooks/routinedone.ts)
STORE_GLOB = 'coordinator_cide-mods-*.json'
PI_STATE_ENV = 'CIDE_PI_STATE'
TESTS_DIR_ENV = 'CIDE_TESTS_DIR'
PI_ENDED = ('done', 'failed', 'stopped', 'over-budget')
DISK_MARGIN_BYTES = 1 << 30  # free disk asked beyond the snapshot estimate (M3)
LISTED_MAX = 10  # a blocker names at most this many items, then a count
GIT_TIMEOUT = 60
REMOTE_TIMEOUT = 30

# Process kinds (plan: process names), case-folded, `.exe` dropped.
CLAUDE_NAMES = ('claude',)
CLAUDE_NODE_MARKS = ('claude-code', '@anthropic-ai')
VSCODE_NAMES = ('code', 'code - insiders', 'code-insiders')
VSCODE_ELECTRON_MARK = 'visual studio code'
ANTIGRAVITY_NAMES = ('antigravity', 'agy')


@dataclass(frozen=True)
class Proc:
    pid: int
    parent: int
    name: str
    command: str
    cwd: str | None
    created: float | None = None  # start, epoch seconds: a parent younger than its child = a reused pid


@dataclass(frozen=True)
class Blocker:
    text: str
    process: bool  # a running process: may clear by itself; the rest need a fix


@dataclass
class Roots:
    checkout: Path
    new_checkout: Path
    claude: Path
    home: Path
    local: Path | None  # %LOCALAPPDATA% on Windows, ~/.local/state elsewhere

    @classmethod
    def from_env(cls, env: Mapping[str, str], checkout: Path) -> Roots:
        order = ('USERPROFILE', 'HOME') if sys.platform == 'win32' else ('HOME', 'USERPROFILE')
        home_text = next((env[name] for name in order if env.get(name)), None)
        home = Path(home_text) if home_text else Path.home()
        claude_text = env.get('CLAUDE_CONFIG_DIR')
        claude = Path(claude_text) if claude_text else home / '.claude'
        if sys.platform == 'win32':
            local = Path(env['LOCALAPPDATA']) if env.get('LOCALAPPDATA') else None
        else:
            local = home / '.local' / 'state'
        checkout = Path(os.path.abspath(checkout))
        return cls(checkout, checkout.parent / NEW_FOLDER_NAME, claude, home, local)

    def state_folders(self) -> list[Path]:
        """The three old state folders (M3): <claude>/cide, ~/.gemini/cide, <local>/cide."""
        folders = [self.claude / OLD_STATE, self.home / '.gemini' / OLD_STATE]
        return folders + ([self.local / OLD_STATE] if self.local is not None else [])

    def pi_state(self, env: Mapping[str, str]) -> Path | None:
        if env.get(PI_STATE_ENV):
            return Path(env[PI_STATE_ENV])
        return self.local / OLD_STATE / 'pi' if self.local is not None else None

    def model_server(self, env: Mapping[str, str]) -> Path | None:
        """The local model server folder: beside the Pi state folder (sessions_pi_local.local_root)."""
        pi = self.pi_state(env)
        return pi.parent / 'llama' if pi is not None else None

    def stamp_folder(self, stamp: str) -> Path:
        return self.claude / MIGRATION_FOLDER / stamp


# -- seams (tests replace these) -------------------------------------------------------------------------------------


def _run(args: Sequence[str], *, cwd: Path | None = None, env: Mapping[str, str] | None = None,
         timeout: float = GIT_TIMEOUT) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(list(args), cwd=cwd, env=dict(env) if env is not None else None, capture_output=True,
                              encoding='utf-8', errors='replace', timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(list(args), 124, '', f'timed out after {timeout} s')
    except OSError as error:
        return subprocess.CompletedProcess(list(args), 127, '', str(error))


def _spawn(args: Sequence[str], *, cwd: Path, env: Mapping[str, str]) -> int:
    """The copy runs in the foreground: same console, so its one question reaches the person."""
    return subprocess.call(list(args), cwd=cwd, env=dict(env))


def _ask(prompt: str) -> str:
    try:
        return input(prompt)
    except EOFError:
        return ''


def _disk_free(path: Path) -> int:
    for candidate in (path, *path.parents):
        if candidate.exists():
            return shutil.disk_usage(candidate).free
    return 0


def _now() -> datetime:
    return datetime.now(timezone.utc)


RUN: Callable[..., subprocess.CompletedProcess[str]] = _run
SPAWN: Callable[..., int] = _spawn
ASK: Callable[[str], str] = _ask
DISK_FREE: Callable[[Path], int] = _disk_free
NOW: Callable[[], datetime] = _now


def _iso() -> str:
    return NOW().astimezone(timezone.utc).isoformat(timespec='seconds')


# -- process list ----------------------------------------------------------------------------------------------------

WINDOWS_LIST = (
    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-CimInstance Win32_Process | ForEach-Object "
    "{ @{ pid = $_.ProcessId; parent = $_.ParentProcessId; name = $_.Name; command = $_.CommandLine; created = "
    "if ($_.CreationDate) { ([DateTimeOffset]$_.CreationDate).ToUnixTimeMilliseconds() } else { $null } } } | "
    "ConvertTo-Json -Compress")


def _list_windows() -> list[Proc] | None:
    system = os.path.join(os.environ.get('SystemRoot') or r'C:\Windows', 'System32')
    shell = os.path.join(system, 'WindowsPowerShell', 'v1.0', 'powershell.exe')
    ran = _run([shell, '-NoProfile', '-NonInteractive', '-Command', WINDOWS_LIST], timeout=60)
    if ran.returncode != 0:
        return None
    try:
        rows = json.loads(ran.stdout)
    except ValueError:
        return None
    rows = rows if isinstance(rows, list) else [rows]
    return [Proc(int(row['pid']), int(row['parent'] or 0), row.get('name') or '', row.get('command') or '', None,
                 row['created'] / 1000 if isinstance(row.get('created'), (int, float)) else None)
            for row in rows if isinstance(row, dict) and row.get('pid') is not None]


def _list_proc() -> list[Proc] | None:
    """Linux /proc: name, parent, command line, cwd (unreadable cwd = None)."""
    procs: list[Proc] = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / 'stat').read_text(encoding='utf-8', errors='replace')
            command = (entry / 'cmdline').read_bytes().replace(b'\0', b' ').decode('utf-8', 'replace').strip()
        except OSError:
            continue
        name = stat[stat.find('(') + 1:stat.rfind(')')]
        parent = int(stat[stat.rfind(')') + 2:].split()[1])
        try:
            cwd: str | None = os.readlink(entry / 'cwd')
        except OSError:
            cwd = None
        procs.append(Proc(int(entry.name), parent, name, command, cwd))
    return procs


def _list_ps() -> list[Proc] | None:
    """macOS and other POSIX: ps; cwd not read (F2's rename failing on a held folder is the backstop)."""
    ran = _run(['ps', '-axo', 'pid=,ppid=,comm=,args='], timeout=30)
    if ran.returncode != 0:
        return None
    procs = []
    for line in ran.stdout.splitlines():
        parts = line.split(None, 3)
        if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit():
            procs.append(Proc(int(parts[0]), int(parts[1]), os.path.basename(parts[2]),
                              parts[3] if len(parts) > 3 else parts[2], None))
    return procs


def _list_processes() -> list[Proc] | None:
    try:
        if sys.platform == 'win32':
            return _list_windows()
        if Path('/proc/self/stat').exists():
            return _list_proc()
        return _list_ps()
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


LIST_PROCESSES: Callable[[], list[Proc] | None] = _list_processes


def _parent_of(by_pid: Mapping[int, Proc], proc: Proc) -> Proc | None:
    """The listed parent, unless it started after `proc`: then its pid was reused (Windows keeps dead parents' ids)."""
    parent = by_pid.get(proc.parent)
    if parent is None or parent.pid == proc.pid:
        return None
    if parent.created is not None and proc.created is not None and parent.created > proc.created:
        return None
    return parent


def own_pids(procs: Iterable[Proc], pid: int) -> set[int]:
    """This process, its ancestors and its descendants (M1: own tree exempt)."""
    by_pid = {proc.pid: proc for proc in procs}
    children: dict[int, list[int]] = {}
    for proc in by_pid.values():
        parent = _parent_of(by_pid, proc)
        if parent is not None:
            children.setdefault(parent.pid, []).append(proc.pid)
    own = {pid} | _ancestors(by_pid.values(), pid)
    queue = [pid]
    while queue:
        for child in children.get(queue.pop(), []):
            if child not in own:
                own.add(child)
                queue.append(child)
    return own


def _ancestors(procs: Iterable[Proc], pid: int) -> set[int]:
    by_pid = {proc.pid: proc for proc in procs}
    found: set[int] = set()
    current = by_pid.get(pid)
    while current is not None:
        current = _parent_of(by_pid, current)  # a parent gone, never listed or reused ends the chain
        if current is None or current.pid in found or current.pid == pid:
            break
        found.add(current.pid)
    return found


def _app_kind(proc: Proc) -> str | None:
    stem = proc.name.casefold()
    stem = stem[:-4] if stem.endswith('.exe') else stem
    command = proc.command.casefold()
    if stem in CLAUDE_NAMES or (stem == 'node' and any(mark in command for mark in CLAUDE_NODE_MARKS)):
        return 'Claude Code'
    if stem in VSCODE_NAMES or (stem == 'electron' and VSCODE_ELECTRON_MARK in command):
        return 'VS Code'
    if stem in ANTIGRAVITY_NAMES:
        return 'Antigravity'
    return None


def _folded(path: str | Path) -> str:
    return os.path.normpath(str(path)).replace('\\', '/').casefold().rstrip('/')


def _under(path: str | Path, folder: str | Path) -> bool:
    inner, outer = _folded(path), _folded(folder)
    return inner == outer or inner.startswith(outer + '/')


def _names(command: str, folder: Path) -> bool:
    """The command line names `folder` or a path under it: a boundary must follow (`C:/Dev/CIDE2` is not it)."""
    pattern = re.escape(_folded(folder)) + r'(?=$|[/"\'\s])'
    return re.search(pattern, command.replace('\\', '/').casefold()) is not None


def _label(proc: Proc) -> str:
    return f'pid {proc.pid} ({proc.name or "unnamed"})'


def quiet_blockers(roots: Roots, procs: Sequence[Proc], own_pids: set[int], *,
                   env: Mapping[str, str] | None = None) -> list[str]:
    """M1 plus F1's checkout rule: a process blocks when it is Claude Code, VS Code or Antigravity, or its command line
    or cwd names a state folder, the model server folder or the checkout. Own tree (`own_pids`) exempt; `env` (None =
    this process's) locates the Pi state, hence the model server."""
    model_server = roots.model_server(os.environ if env is None else env)
    folders = [*roots.state_folders(), *([model_server] if model_server is not None else [])]
    blockers: list[str] = []
    for proc in procs:
        if proc.pid in own_pids:
            continue
        kind = _app_kind(proc)
        if kind is not None:
            blockers.append(f'{kind} is running: {_label(proc)}')
            continue
        named = [folder for folder in folders
                 if _names(proc.command, folder) or (proc.cwd is not None and _under(proc.cwd, folder))]
        if named:
            blockers.append(f'{_label(proc)} uses a state folder: {named[0]}')
        elif _names(proc.command, roots.checkout) or (proc.cwd is not None and _under(proc.cwd, roots.checkout)):
            blockers.append(f'{_label(proc)} works in the checkout {roots.checkout}')
    return blockers


def ancestor_apps(procs: Sequence[Proc], pid: int) -> list[str]:
    """The own-tree exemption never covers the window running inside Claude Code, VS Code or Antigravity (spec F: a
    terminal, every one of them closed)."""
    above = _ancestors(procs, pid)
    return [f'this window runs inside {kind}: {_label(proc)}; close it and use a plain terminal'
            for proc in procs if proc.pid in above and (kind := _app_kind(proc)) is not None]


# -- git -------------------------------------------------------------------------------------------------------------


def _git(cwd: Path, *args: str, env: Mapping[str, str] | None = None,
         timeout: float = GIT_TIMEOUT) -> subprocess.CompletedProcess[str]:
    merged = {**(os.environ if env is None else env), **GIT_ENV}
    return RUN(['git', *GIT_FLAGS, '-C', str(cwd), *args], env=merged, timeout=timeout)


def _commit(checkout: Path, ref: str, env: Mapping[str, str] | None) -> str | None:
    ran = _git(checkout, 'rev-parse', '-q', '--verify', f'{ref}^{{commit}}', env=env)
    value = ran.stdout.strip()
    return value if ran.returncode == 0 and value else None


def _short(commit: str | None) -> str:
    return commit[:10] if commit else 'none'


def _listed(items: Sequence[str]) -> str:
    shown = ', '.join(items[:LISTED_MAX])
    return shown + (f' and {len(items) - LISTED_MAX} more' if len(items) > LISTED_MAX else '')


def copy_matches_tag(checkout: Path, copy: Path, env: Mapping[str, str] | None = None) -> bool:
    """The running copy == the tag's blob, hashed through the checkout's filters (`--path`: autocrlf, attributes), so
    a CRLF working copy still matches its LF blob (m1)."""
    want = _git(checkout, 'rev-parse', f'{TAG}:{SELF_PATH}', env=env)
    got = _git(checkout, 'hash-object', '--path', SELF_PATH, str(copy), env=env)
    wanted = want.stdout.strip()
    return want.returncode == 0 and got.returncode == 0 and bool(wanted) and wanted == got.stdout.strip()


def _git_blockers(roots: Roots, env: Mapping[str, str]) -> list[str]:
    checkout = roots.checkout
    blockers: list[str] = []
    listing = _git(checkout, 'worktree', 'list', '--porcelain', env=env)
    if listing.returncode != 0:
        blockers.append(f'cannot list worktrees: {listing.stderr.strip()[:200]}')
    else:
        trees = [line[len('worktree '):] for line in listing.stdout.splitlines() if line.startswith('worktree ')]
        if len(trees) > 1:
            blockers.append(f'linked worktrees remain (merge or remove each): {_listed(trees[1:])}')
    status = _git(checkout, '--no-optional-locks', 'status', '--porcelain', '--untracked-files=normal', env=env)
    if status.returncode != 0:
        blockers.append(f'cannot read the tree status: {status.stderr.strip()[:200]}')
    elif status.stdout.strip():
        changed = [line[3:] for line in status.stdout.splitlines() if line.strip()]
        blockers.append(f'the tree is not clean: {_listed(changed)}')

    tag = _commit(checkout, f'refs/tags/{TAG}', env)
    branch = _commit(checkout, f'refs/heads/{BRANCH}', env)
    if tag is None:
        blockers.append(f'tag {TAG} is missing')
    else:
        main = _commit(checkout, f'refs/heads/{MAIN}', env)
        remote = _git(checkout, 'ls-remote', 'origin', f'refs/heads/{MAIN}', env=env, timeout=REMOTE_TIMEOUT)
        origin = remote.stdout.split()[0] if remote.returncode == 0 and remote.stdout.split() else None
        if remote.returncode != 0:
            blockers.append(f'cannot read origin {MAIN}: {remote.stderr.strip()[:200]}')
        elif not (main == origin == tag):
            blockers.append(f'{MAIN} is not frozen at {TAG}: {MAIN} {_short(main)}, origin/{MAIN} {_short(origin)}, '
                            f'{TAG} {_short(tag)}')
        if not copy_matches_tag(checkout, Path(__file__), env):
            blockers.append(f'this script ({Path(__file__)}) differs from {TAG}:{SELF_PATH}')
    if branch is None:
        blockers.append(f'branch {BRANCH} is missing')
    elif tag is not None:
        ancestry = _git(checkout, 'merge-base', '--is-ancestor', tag, branch, env=env)
        if ancestry.returncode != 0:
            blockers.append(f'{BRANCH} does not descend from {TAG}')
        else:
            log = _git(checkout, 'log', '--format=%H%x09%an%x09%ae%x09%cn%x09%ce', f'{tag}..{branch}', env=env)
            wrong = [line.split('\t')[0][:10] for line in log.stdout.splitlines()
                     if line.split('\t')[1:] != [SINTER_NAME, SINTER_EMAIL, SINTER_NAME, SINTER_EMAIL]]
            if log.returncode != 0:
                blockers.append(f'cannot read {TAG}..{BRANCH}: {log.stderr.strip()[:200]}')
            elif wrong:
                blockers.append(f'commits in {TAG}..{BRANCH} whose author or committer is not {SINTER_NAME}: '
                                f'{_listed(wrong)}')
    if branch is not None and not full_tier_passed(roots.claude, branch, env):
        blockers.append(f'no passing full fresh test record (--full --fresh) on {BRANCH} head {_short(branch)}')
    return blockers


# -- records ---------------------------------------------------------------------------------------------------------


def _jsonl(path: Path) -> list[dict[str, Any]]:
    try:
        data = path.read_bytes()
    except OSError:
        return []
    lines = []
    for raw in data.split(b'\n'):
        try:
            value = json.loads(raw.decode('utf-8'))
        except ValueError:
            continue
        if isinstance(value, dict):
            lines.append(value)
    return lines


def full_tier_passed(claude: Path, head: str, env: Mapping[str, str] | None = None) -> bool:
    """A passing `run --full --fresh` record on `head`, in any slug dir of either state folder's tests/ (records key on
    the main repo; both state names read: m17), or of `CIDE_TESTS_DIR` when set (testing.py record_base). `fresh` must
    be exactly True."""
    tests_dir = (os.environ if env is None else env).get(TESTS_DIR_ENV)
    bases = [claude / OLD_STATE / 'tests', claude / NEW_STATE / 'tests', *([Path(tests_dir)] if tests_dir else [])]
    for base in bases:
        slugs = sorted(base.iterdir()) if base.is_dir() else []
        for slug in slugs:
            for line in _jsonl(slug / 'runs.jsonl'):
                if (line.get('kind') == 'run' and line.get('target') == 'full' and line.get('passed') is True
                        and line.get('head') == head and line.get('fresh') is True):
                    return True
    return False


def held_dones(claude: Path) -> list[str]:
    """Non-empty `heldDones:` keys in the coordinator mod's store (read-only): each = a blocker."""
    found: list[str] = []
    for path in sorted((claude / 'plugins' / 'store').glob(STORE_GLOB)):
        try:
            store = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            found.append(f'cannot read the coordinator store {path.name}: {error}')
            continue
        if not isinstance(store, dict):
            continue
        for key, value in store.items():
            if key.startswith(HELD_DONES_PREFIX) and value:
                count = len(value) if isinstance(value, (list, dict)) else 1
                found.append(f'{count} held Done(s) under {key} in {path.name}: deliver them first')
    return found


def _pi_blockers(roots: Roots, env: Mapping[str, str]) -> list[str]:
    """Every Pi run landed or rejected (run records + the ledger's latest verdict); a running one is open."""
    state = roots.pi_state(env)
    runs_folder = state / 'runs' if state is not None else None
    if runs_folder is None or not runs_folder.is_dir():
        return []
    verdicts: dict[str, str] = {}
    for line in _jsonl(state / 'ledger.jsonl'):  # type: ignore[operator]
        if line.get('kind') == 'verdict' and isinstance(line.get('run'), str):
            verdicts[line['run']] = str(line.get('verdict'))
    blockers = []
    for path in sorted(runs_folder.glob('*.json')):
        try:
            record = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            blockers.append(f'Pi run record {path.name} cannot be read')
            continue
        run = path.stem
        if not isinstance(record, dict):
            blockers.append(f'Pi run record {path.name} cannot be read')
        elif record.get('state') not in PI_ENDED:
            blockers.append(f'Pi run {run} is open ({record.get("state")})')
        elif not record.get('landed') and verdicts.get(run) != 'rejected':
            blockers.append(f'Pi run {run} is neither landed nor rejected')
    return blockers


def _tree_size(folder: Path, skip: Sequence[Path] = ()) -> int:
    total = 0
    for base, dirs, files in os.walk(folder):
        dirs[:] = [name for name in dirs if not any(_under(Path(base) / name, other) for other in skip)]
        for name in files:
            try:
                total += (Path(base) / name).stat().st_size
            except OSError:
                pass
    return total


def snapshot_estimate(roots: Roots, env: Mapping[str, str]) -> int:
    """Rough M3 size: the state folders minus bulk (tests, Pi clones, model files) plus <claude>/plugins."""
    pi = roots.pi_state(env)
    skip = [roots.claude / OLD_STATE / 'tests', *([pi / 'work'] if pi is not None else [])]
    server = roots.model_server(env)
    skip += [server] if server is not None else []
    return sum(_tree_size(folder, skip) for folder in [*roots.state_folders(), roots.claude / 'plugins'])


# -- F1 --------------------------------------------------------------------------------------------------------------


def preconditions(roots: Roots, env: Mapping[str, str]) -> list[Blocker]:
    """F1: every check runs, the full list comes back; reads only (git status without optional locks)."""
    blockers: list[Blocker] = []
    procs = LIST_PROCESSES()
    if procs is None:
        blockers.append(Blocker('cannot list running processes', True))
    else:
        own = own_pids(procs, os.getpid())
        blockers += [Blocker(text, True) for text in ancestor_apps(procs, os.getpid())]
        blockers += [Blocker(text, True) for text in quiet_blockers(roots, procs, own, env=env)]
    # the shell is an exempt ancestor and Windows lists no cwd: this is the only cwd check
    blockers += [Blocker(text, False) for text in cwd_blockers(roots)]
    python = Path(sys.executable).resolve()
    if _under(python, roots.checkout) or _under(python, roots.checkout.resolve()):  # a linked checkout too (W1-r3)
        blockers.append(Blocker(f'Python runs from inside the checkout ({sys.executable}): use one installed '
                                'outside it', False))
    blockers += [Blocker(text, False) for text in held_dones(roots.claude)]
    blockers += [Blocker(text, False) for text in _pi_blockers(roots, env)]
    blockers += [Blocker(text, False) for text in _git_blockers(roots, env)]
    if roots.new_checkout.exists():
        blockers.append(Blocker(f'{roots.new_checkout} already exists', False))
    new_state = roots.claude / NEW_STATE
    if new_state.is_dir():
        extra = sorted(entry.name for entry in new_state.iterdir() if entry.name != 'tests')
        if extra:
            blockers.append(Blocker(f'{new_state} holds more than tests/: {_listed(extra)}', False))
    elif new_state.exists():
        blockers.append(Blocker(f'{new_state} exists and is not a folder', False))
    need = snapshot_estimate(roots, env) + DISK_MARGIN_BYTES
    free = DISK_FREE(roots.claude)
    if free < need:
        blockers.append(Blocker(f'not enough free disk for the snapshot: {free >> 20} MB free, '
                                f'{need >> 20} MB needed', False))
    return blockers


def history_folder(roots: Roots) -> Path:
    """Claude Code's history folder for the checkout: every non-alphanumeric -> '-'; an existing folder's case wins."""
    slug = re.sub(r'[^A-Za-z0-9]', '-', str(roots.checkout))
    projects = roots.claude / 'projects'
    if projects.is_dir():
        for entry in projects.iterdir():
            if entry.name.casefold() == slug.casefold():
                return entry
    return projects / slug


def ask_history(roots: Roots) -> str | None:
    """F1's one question; y or n, else None (refused: nothing after F1 asks anyone)."""
    prompt = (f'At F8, move Claude Code history (transcripts + memory, {history_folder(roots)}) to the new folder '
              'name? [y/n] ')
    answer = ASK(prompt).strip().casefold()
    return {'y': 'y', 'yes': 'y', 'n': 'n', 'no': 'n'}.get(answer)


# -- window record ---------------------------------------------------------------------------------------------------


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    """temp + fsync + os.replace: on disk before the act it announces."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    with open(temporary, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(json.dumps(value, indent=2, sort_keys=True) + '\n')
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


RECORD_TEXTS = ('stamp', 'checkout', 'new_checkout')  # window.json fields that must be text
RECORD_OPTIONAL_TEXTS = ('answer', 'machine', 'rehearse')  # text or null


def _checked(record: Any, path: Path) -> dict[str, Any]:
    """Every field the window reads has its type, else ValueError: refused, never a traceback (W1-r1)."""
    if not isinstance(record, dict):
        raise ValueError(f'{path} holds no object')
    wrong = [key for key in RECORD_TEXTS if not isinstance(record.get(key), str)]
    wrong += [key for key in RECORD_OPTIONAL_TEXTS if not isinstance(record.get(key), (str, type(None)))]
    marks = record.get('marks')
    if not (isinstance(marks, dict) and all(isinstance(each, dict) and all(isinstance(time, str)
                                                                          for time in each.values())
                                            for each in marks.values())):
        wrong.append('marks')
    if not isinstance(record.get('data'), dict):
        wrong.append('data')
    if wrong:
        raise ValueError(f'{path}: wrong type in {", ".join(wrong)}')
    return record


class Window:
    """`<claude>/sinter-migration/<stamp>/window.json`: {stamp, checkout, new_checkout, answer, marks, data}."""

    def __init__(self, path: Path, record: dict[str, Any]) -> None:
        self.path = path
        self.record = record

    @classmethod
    def at(cls, roots: Roots, stamp: str) -> Window:
        """The stamp's record, read when present, else a new one (written at its first mark)."""
        path = roots.stamp_folder(stamp) / WINDOW_FILE
        if path.is_file():
            return cls(path, _checked(json.loads(path.read_text(encoding='utf-8')), path))
        return cls(path, {'stamp': stamp, 'checkout': str(roots.checkout), 'new_checkout': str(roots.new_checkout),
                          'answer': None, 'marks': {}, 'data': {}})

    def save(self) -> None:
        _write_json(self.path, self.record)

    def mark(self, step: str, phase: str, **data: Any) -> None:
        if step not in STEPS or phase not in PHASES:
            raise ValueError(f'not a step mark: {step} {phase}')
        marks = self.record.setdefault('marks', {}).setdefault(step, {})
        if phase == 'before' and 'before' in marks:
            return  # a rerun's second before keeps the first one's data (m6)
        marks[phase] = _iso()
        if data:
            self.record.setdefault('data', {}).setdefault(step, {}).update(data)
        self.save()

    def done(self, step: str) -> bool:
        return 'after' in self.record.get('marks', {}).get(step, {})

    def started(self, step: str) -> bool:
        return 'before' in self.record.get('marks', {}).get(step, {})

    def last_after_time(self) -> str | None:
        times = [marks['after'] for marks in self.record.get('marks', {}).values() if 'after' in marks]
        return max(times) if times else None

    def open(self) -> bool:
        return not self.done('F9')


# -- F0 and main -----------------------------------------------------------------------------------------------------


def copy_self(roots: Roots, stamp: str) -> Path:
    """F0: this script, byte for byte, into the stamp folder (temp + replace)."""
    folder = roots.stamp_folder(stamp)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / Path(SELF_PATH).name
    temporary = target.with_name(target.name + '.tmp')
    shutil.copyfile(Path(__file__), temporary)
    os.replace(temporary, target)
    return target


def _new_stamp(roots: Roots) -> str:
    base = NOW().astimezone(timezone.utc).strftime('%Y%m%d-%H%M%S')
    stamp, number = base, 1
    while roots.stamp_folder(stamp).exists():
        number += 1
        stamp = f'{base}-{number}'
    return stamp


def cwd_blockers(roots: Roots) -> list[str]:
    """This terminal's folder: gone (W1-r4), or inside the checkout or a state folder (Windows cannot move it then)."""
    try:
        here = Path.cwd()
    except OSError as error:
        return [f"this terminal's folder is gone ({error}): run from an existing folder outside the checkout"]
    held = next((folder for folder in (roots.checkout, *roots.state_folders()) if _under(here, folder)), None)
    return [] if held is None else [f'this terminal works in {held}: run from a folder outside the checkout and the '
                                    'state folders']


def _rerun_line(roots: Roots, stamp: str) -> str:
    copy = roots.stamp_folder(stamp) / Path(SELF_PATH).name
    return f'python "{copy}" --stamp {stamp} --checkout "{roots.checkout}"'


def _first_run(args: argparse.Namespace, env: Mapping[str, str]) -> int:
    checkout = Path(args.checkout) if args.checkout else Path(__file__).resolve().parent.parent
    roots = Roots.from_env(env, checkout)
    if not (roots.checkout / '.git').exists():
        print(f'Refused: {roots.checkout} is not a git checkout. Nothing changed.')
        return 1
    held = cwd_blockers(roots)
    if held:
        print(f'Refused: {held[0]}. Nothing changed.')
        return 1
    stamp = _new_stamp(roots)
    window = Window.at(roots, stamp)
    target = roots.stamp_folder(stamp) / Path(SELF_PATH).name
    window.mark('F0', 'before', copy=str(target))
    copy = copy_self(roots, stamp)
    window.mark('F0', 'after')
    print(f'Window copy: {copy}')
    print(f'Rerun or roll back from there: {_rerun_line(roots, stamp)} [--rollback]')
    return SPAWN([sys.executable, str(copy), '--stamp', stamp, '--checkout', str(roots.checkout)],
                 cwd=copy.parent, env=dict(env))


def _rollback(window: Window) -> int:
    later = [step for step in STEPS[2:] if window.started(step)]
    if not later:
        print('Nothing to roll back: the window changed nothing (F2 never started).')
        return 0
    print(f'Refused: steps {", ".join(later)} started; this copy of the script has no rollback for them.')
    return 2


def _stamp_run(args: argparse.Namespace, env: Mapping[str, str]) -> int:
    probe = Roots.from_env(env, Path(args.checkout or '.'))
    path = probe.stamp_folder(args.stamp) / WINDOW_FILE
    try:
        window = Window.at(probe, args.stamp)
    except (OSError, ValueError):
        print(f'Refused: window record unreadable: {path}. Nothing changed.')
        return 1
    recorded = window.record.get('checkout') if path.is_file() else None
    if not args.checkout and not recorded:
        print(f'Refused: no window record at {path} and no --checkout. Nothing changed.')
        return 1
    roots = Roots.from_env(env, Path(args.checkout or recorded))
    window = window if path.is_file() else Window.at(roots, args.stamp)  # read once: checked above
    if Path(__file__).resolve().parent != roots.stamp_folder(args.stamp).resolve():
        print(f'Refused: a rerun or rollback runs the copy in the stamp folder, not {Path(__file__)}. Nothing '
              'changed. Run:')
        print(f'  {_rerun_line(roots, args.stamp)}')
        return 1
    if args.rollback:
        return _rollback(window)
    if window.done('F1'):
        print('F1 already passed for this stamp; steps F2-F9 are not in this copy of the script.')
        return 0
    window.mark('F1', 'before')
    blockers = preconditions(roots, env)
    if blockers:
        print(f'Refused: {len(blockers)} problem(s). Nothing changed. Fix each, then run again:')
        for blocker in blockers:
            print(f'  - {blocker.text}')
        print(f'  {_rerun_line(roots, args.stamp)}')
        return 1
    answer = ask_history(roots)
    if answer is None:
        print('Refused: the question needs y or n. Nothing changed. Run again:')
        print(f'  {_rerun_line(roots, args.stamp)}')
        return 1
    window.record['answer'] = answer
    window.mark('F1', 'after', answer=answer)
    print('Preconditions met. Steps F2-F9 are not in this copy of the script.')
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='The rename window (spec F).')
    parser.add_argument('--stamp', help='the stamp folder to run in (F0 passes it to its copy)')
    parser.add_argument('--checkout', help='the checkout to move (default: the one holding this script)')
    parser.add_argument('--rollback', action='store_true', help="undo this stamp's window")
    parser.add_argument('--accept-loss', action='store_true', help='with --rollback: passed on to migrate (M6)')
    return parser


def main(argv: Sequence[str], env: Mapping[str, str]) -> int:
    args = _parser().parse_args(list(argv))
    if args.accept_loss and not args.rollback:
        print('--accept-loss goes with --rollback.')
        return 2
    if args.stamp is None:
        if args.rollback:
            print('--rollback needs --stamp: run it from the stamp folder copy.')
            return 2
        return _first_run(args, env)
    return _stamp_run(args, env)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:], os.environ))
