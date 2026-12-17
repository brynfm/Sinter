"""The rename window (spec F): one command, run from a terminal outside the checkout, every Claude Code window, VS
Code and Antigravity closed. F0 (copy itself into the stamp folder, run the copy there, wait); F1 (every precondition
checked, the full list refused, nothing changed; then the one question); F2-F9 with the S abort table's undo, each
step and undo step marked in the window record before its act; a rerun resumes from the record. `--check`: F1's list
only, nothing written. `--rehearse DIR`: a rehearsal, every root, record path, plan path and child env under DIR.

Stdlib only, never imports cidelib: the checkout moves under it. Old names (`cide`, `CIDE`) are literal by design.
Never kills, never pushes. Every git call carries GIT_ENV and GIT_FLAGS (no prompt, no background maintenance)."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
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
ROLLBACK_FILE = 'rollback.json'  # migrate's own rollback record in the stamp folder (T10), before its first step
NOTHING_TO_UNDO = 'nothing to undo'  # migrate --rollback on a stamp apply never wrote to (T10): exit 0, maybe no LISTED
OLD_STATE = 'cide'
NEW_STATE = 'sinter'
HELD_DONES_PREFIX = 'heldDones:'  # coordinator mod store key (mods/coordinator/hooks/routinedone.ts)
STORE_GLOB = 'coordinator_cide-mods-*.json'
PI_STATE_ENV = 'CIDE_PI_STATE'
TESTS_DIR_ENV = 'CIDE_TESTS_DIR'
PI_ENDED = ('done', 'failed', 'stopped', 'over-budget')
PI_GUARD_SUFFIX = '.guard.json'  # sessions_pi_runner's per-run guard config, not a run record
DISK_MARGIN_BYTES = 1 << 30  # free disk asked beyond the snapshot estimate (M3)
LISTED_MAX = 10  # a blocker names at most this many items, then a count
GIT_TIMEOUT = 60
REMOTE_TIMEOUT = 30
CHILD_TIMEOUT = 3600  # one migrate or install run
PLAN_FILE = 'plan.txt'  # F4's plan output, in the stamp folder
OLD_EXTENSION = 'cide.cide'
NEW_EXTENSION = 'sinter.sinter'
SHARED_URL = ('cide.sharedUrl', 'sinter.sharedUrl')  # F3: old -> new, repo-local config
SHARED_REF = ('refs/cide/shared/main', 'refs/sinter/shared/main')
SESSION_TITLES = ('coordinator', 'dev', 'tests', 'backup', 'pm', 'pi', 'security')  # always printed; sessions.db adds
SESSIONS_DB = ('.claude', 'session-roles', 'sessions.db')  # the project's sessions database (sessions_store.py)
SESSION_PREFIX = 'cide '  # a session named `cide <title>` restarts as `/rename sinter <title>`
CLAUDE_START = ('claude', '--resume')  # F9 prints it for the person, never runs it; joined from words, as the
# model-call scan (tests/test_no_headless_model_call.py) reads a quoted claude with a flag as a start
UNDO_MARK = 'U:'  # window.json marks of undo steps: `U:<step>`
# A rehearsal's child env (R3 M-3): these names from the parent, the five roots set under DIR, every other name dropped.
REHEARSE_CHILD_ENV_KEEP = ('PATH', 'PATHEXT', 'SystemRoot', 'SYSTEMROOT', 'COMSPEC', 'TEMP', 'TMP', 'TMPDIR', 'LANG',
                           'LC_ALL', 'PYTHON_BASIC_REPL', 'PYTHONIOENCODING', 'GIT_ASK_YESNO', 'GIT_TERMINAL_PROMPT')
PROFILE_FOLDER_ID = '5E6C858F-0E22-4760-9AFE-EA3317B67173'  # Windows FOLDERID_Profile

# Argv templates (spec F4-F9, M). `{rehearse}` alone -> nothing, or `--rehearse DIR` in a rehearsal (`fill`).
BRANCH_COMMANDS: dict[str, tuple[str, ...]] = {
    'plan': ('sinter.py', 'migrate', '--stamp', '{stamp}', '{rehearse}'),
    'apply': ('sinter.py', 'migrate', '--stamp', '{stamp}', '--moved-from', '{old}', '--apply', '{rehearse}'),
    'rollback_check': ('sinter.py', 'migrate', '--rollback', '{stamp}', '--check', '{rehearse}'),  # the listing
    'rollback': ('sinter.py', 'migrate', '--rollback', '{stamp}', '{rehearse}'),
    'rollback_accept': ('sinter.py', 'migrate', '--rollback', '{stamp}', '--accept-loss', '{rehearse}'),
    'end_check': ('sinter.py', 'migrate', '--stamp', '{stamp}', '--end', '--check', '{rehearse}'),  # the listing
    'end': ('sinter.py', 'migrate', '--stamp', '{stamp}', '--end', '--accept-loss', '{rehearse}'),
    'verify': ('sinter.py', 'migrate', '--verify', '{rehearse}'),
    'install': ('sinter.py', 'install', '--machine', '{machine}', '--apply'),
    'install_ag': ('sinter.py', 'install', '--harness', 'antigravity', '--apply'),
    'rename_project': ('skills/sessions/skill/sessions.py', 'rename-project', '--from', '{old}', '--to', '{new}',
                       '--apply'),  # + --history on F1's y; run from the new checkout (m19)
}
OLD_COMMANDS: dict[str, tuple[str, ...]] = {  # the old installer, run from the old checkout at pre-sinter
    'old_plan': ('cide.py', 'install', '--machine', '{machine}'),
    'old_apply': ('cide.py', 'install', '--machine', '{machine}', '--apply'),
    'old_apply_remove': ('cide.py', 'install', '--machine', '{machine}', '--apply', '--remove-extension',
                         NEW_EXTENSION),
    'old_plan_ag': ('cide.py', 'install', '--harness', 'antigravity'),  # when the record lists Antigravity (I-4)
    'old_apply_ag': ('cide.py', 'install', '--harness', 'antigravity', '--apply'),
}
# Old installer plan lines (cidelib plan.py format_plan, extensions.py format_lines: editor label before the id).
OLD_PLAN_ITEM = re.compile(r'^  (add|replace|remove|edited|install|update|extra|retire)\s+(?:VS Code\s+|code-server\s+)?'
                           r'([^\s:(]+)')
OLD_ALLOWED = {('install', OLD_EXTENSION)}  # the last step's only acceptable item (`update` counts as install)
FORWARD = ('F2', 'F3', 'F4', 'F5', 'F6', 'F7', 'F8', 'F9')
# A declined typed yes (I-10): the commands printed to go forward by hand, for the steps not done (`end` without
# `--accept-loss`: it asks its own yes); `install_ag` only when the record lists Antigravity.
BY_HAND = (('F5', 'apply'), ('F6', 'install'), ('F6', 'install_ag'), ('F7', 'verify'), ('F8', 'rename_project'),
           ('F9', 'end'))
RERUN = {'F2': 'forward', 'F3': 'forward', 'F4': 'forward', 'F5': 'abort', 'F6': 'abort', 'F7': 'abort',
         'F8': 'forward', 'F9': 'forward'}  # a started step (before mark, no after) on a rerun (R2-I6)
_UNDO_GIT = ('reset', 'git_back', 'folder_back')
UNDO_ROWS: dict[str, tuple[str, ...]] = {  # S abort table + "Rollback order after F9"; `listing` writes nothing
    'F2': _UNDO_GIT, 'F3': _UNDO_GIT, 'F4': _UNDO_GIT,
    'F5': ('listing', 'migrate_rollback', *_UNDO_GIT),
    'F6': ('listing', 'migrate_rollback', *_UNDO_GIT, 'old_install'),
    'F7': ('listing', 'migrate_rollback', *_UNDO_GIT, 'old_install'),
    'F8': ('listing', 'f8_back', 'migrate_rollback', *_UNDO_GIT, 'old_install'),
    'F9': ('listing', 'f8_back', 'migrate_rollback', *_UNDO_GIT, 'old_install'),
    'after': ('listing', 'f8_back', 'migrate_rollback', 'folder_back', 'git_back', 'reset', 'old_install'),
}

# Process kinds (plan: process names), as migrate_quiet `_kind`: case-folded, `.exe` dropped, spaces and hyphens gone.
CLAUDE_NAMES = ('claude',)
CLAUDE_MARKERS = ('@anthropic-ai/claude-code', 'anthropic.claude-code')  # any process: node-run or extension-hosted
CLAUDE_NODE_MARKS = ('claude-code', '@anthropic-ai')
VSCODE_NAMES = ('code', 'codeinsiders')
VSCODE_ELECTRON_MARK = 'visual studio code'
ANTIGRAVITY_NAMES = ('antigravity', 'agy')
# Electron helpers (`Code Helper (Renderer).exe`), name compacted (no spaces, hyphens): migrate_quiet HELPER_PREFIXES
HELPER_PREFIXES = {'VS Code': ('codehelper', 'codeinsidershelper'), 'Antigravity': ('antigravityhelper',)}
REHEARSAL_MARK = 'REHEARSAL: '  # migrate's REHEARSAL_LINE start: never a refusal reason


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


def _tty() -> bool:
    """A person can answer a typed yes: stdin is a terminal."""
    return sys.stdin is not None and sys.stdin.isatty()


def _disk_free(path: Path) -> int:
    for candidate in (path, *path.parents):
        if candidate.exists():
            return shutil.disk_usage(candidate).free
    return 0


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _run_editor(*args: str, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """`code` found on, and run with, the child env (a rehearsal's: allowlist + five roots)."""
    # a given env without PATH finds nothing: shutil.which falls back to this process's PATH on None (W3-r1)
    exe = shutil.which('code', path=os.environ.get('PATH') if env is None else env.get('PATH', ''))
    return RUN([exe, *args], env=env) if exe else subprocess.CompletedProcess(['code', *args], 127, '', 'no code')


def _real_home() -> Path:
    """The account's home from the OS, never the env: a rehearsal's env points USERPROFILE and HOME under DIR, so
    `Path.home()` would name DIR's fake home (R3 M-2). Path.home() only when the OS cannot say."""
    try:
        if sys.platform == 'win32':
            import ctypes
            import uuid
            folder = ctypes.create_string_buffer(uuid.UUID(PROFILE_FOLDER_ID).bytes_le, 16)
            found = ctypes.c_wchar_p()
            try:  # the text is freed whether or not the call succeeds
                if ctypes.windll.shell32.SHGetKnownFolderPath(folder, 0, None, ctypes.byref(found)) == 0:
                    return Path(found.value) if found.value else Path.home()
            finally:
                ctypes.windll.ole32.CoTaskMemFree(found)
        else:
            import pwd
            return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (OSError, ImportError, KeyError, AttributeError, ValueError):
        pass
    return Path.home()


RUN: Callable[..., subprocess.CompletedProcess[str]] = _run
REAL_HOME: Callable[[], Path] = _real_home
SPAWN: Callable[..., int] = _spawn
ASK: Callable[[str], str] = _ask
TTY: Callable[[], bool] = _tty
DISK_FREE: Callable[[Path], int] = _disk_free
NOW: Callable[[], datetime] = _now
MOVE: Callable[[Path, Path], None] = os.rename  # folder moves: F2, F3's common-dir folder, their undo
RUN_EDITOR: Callable[..., subprocess.CompletedProcess[str]] = _run_editor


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
    """migrate_quiet `_kind` (WF-m2): by name first, then a Claude Code package marker in any command line."""
    stem = proc.name.replace('\\', '/').casefold().rsplit('/', 1)[-1]
    stem = stem.rsplit('.', 1)[0] if stem.endswith(('.exe', '.cmd', '.bat')) else stem
    stem = stem.replace(' ', '').replace('-', '')
    command = proc.command.replace('\\', '/').casefold()
    for kind, names in (('Claude Code', CLAUDE_NAMES), ('VS Code', VSCODE_NAMES), ('Antigravity', ANTIGRAVITY_NAMES)):
        if stem in names:
            return kind
    for kind, prefixes in HELPER_PREFIXES.items():
        if stem.startswith(prefixes):
            return kind
    if any(marker in command for marker in CLAUDE_MARKERS) or (stem == 'node' and any(
            mark in command for mark in CLAUDE_NODE_MARKS)):
        return 'Claude Code'
    return 'VS Code' if stem == 'electron' and VSCODE_ELECTRON_MARK in command else None


def _folded(path: str | Path) -> str:
    """Compare form: `\\\\?\\C:\\x` -> `c:/x`, `\\\\?\\UNC\\srv\\share` -> `//srv/share`; slashes, case folded."""
    text = re.sub(r'^[\\/]{2}[?.][\\/](UNC[\\/])?', lambda found: '//' if found[1] else '', str(path), flags=re.I)
    return os.path.normpath(text).replace('\\', '/').casefold().rstrip('/')


def _under(path: str | Path, folder: str | Path) -> bool:
    inner, outer = _folded(path), _folded(folder)
    return inner == outer or inner.startswith(outer + '/')


def _spellings(folder: str | Path) -> list[str]:
    """migrate_quiet `_spellings` (WF-m1): as given, resolved, and (Windows) the MSYS `/c/...` form bash writes."""
    found = [_folded(folder)]
    try:
        found.append(_folded(Path(folder).resolve()))
    except OSError:
        pass
    if os.name == 'nt':
        found += [f'/{each[0]}/{each[3:]}' for each in list(found) if re.match(r'[a-z]:/', each)]
    return [each for each in dict.fromkeys(found) if each]


def _names(command: str, folder: Path) -> bool:
    """The command line names `folder` or a path under it, in any spelling; migrate's boundary follows
    (`C:/Dev/CIDE2`, `-x`, `.x` are not it; `,x` is)."""
    text = command.replace('\\', '/').casefold()
    return any(re.search(re.escape(each) + r'(?![\w.-])', text) for each in _spellings(folder))


def _uses(proc: Proc, folder: Path) -> bool:
    """Its command line or cwd names `folder`, in any spelling."""
    return _names(proc.command, folder) or (
        proc.cwd is not None and any(_under(proc.cwd, each) for each in _spellings(folder)))


def _label(proc: Proc) -> str:
    return f'pid {proc.pid} ({proc.name or "unnamed"})'


def _in_scope(proc: Proc, scope: Path | None) -> bool:
    """A rehearsal counts only processes whose command line or cwd names DIR (live sessions elsewhere run on)."""
    return scope is None or _uses(proc, scope)


def quiet_blockers(roots: Roots, procs: Sequence[Proc], own_pids: set[int], *,
                   env: Mapping[str, str] | None = None, scope: Path | None = None) -> list[str]:
    """M1 plus F1's checkout rule: a process blocks when it is Claude Code, VS Code or Antigravity, or its command line
    or cwd names a state folder, the model server folder or the checkout. Own tree (`own_pids`) exempt; `env` (None =
    this process's) locates the Pi state, hence the model server; `scope` = a rehearsal's DIR (ruling P8)."""
    model_server = roots.model_server(os.environ if env is None else env)
    olds = roots.state_folders()  # and each one's new name: migrate's M1 blocks both
    folders = [*olds, *(old.with_name(NEW_STATE) for old in olds), *([model_server] if model_server else [])]
    blockers: list[str] = []
    for proc in procs:
        if proc.pid in own_pids or not _in_scope(proc, scope):
            continue
        kind = _app_kind(proc)
        if kind is not None:
            blockers.append(f'{kind} is running: {_label(proc)}')
            continue
        named = [folder for folder in folders if _uses(proc, folder)]
        if named:
            blockers.append(f'{_label(proc)} uses a state folder: {named[0]}')
        elif _uses(proc, roots.checkout):
            blockers.append(f'{_label(proc)} works in the checkout {roots.checkout}')
    return blockers


def ancestor_apps(procs: Sequence[Proc], pid: int, scope: Path | None = None) -> list[str]:
    """The own-tree exemption never covers the window running inside Claude Code, VS Code or Antigravity (spec F: a
    terminal, every one of them closed); a rehearsal only those naming DIR (`scope`)."""
    above = _ancestors(procs, pid)
    return [f'this window runs inside {kind}: {_label(proc)}; close it and use a plain terminal'
            for proc in procs if proc.pid in above and _in_scope(proc, scope) and (kind := _app_kind(proc)) is not None]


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
        if path.name.endswith(PI_GUARD_SUFFIX):  # the run's guard config beside its record (j342)
            continue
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


def copy_estimate(roots: Roots, env: Mapping[str, str]) -> int:
    """Rough disk need (S F1, M4.2): the state folders' copy minus bulk (tests, Pi clones, model files) and
    <claude>/cide/notice/, plus <claude>/plugins (the saved set's registry, store, data and the new cache)."""
    pi = roots.pi_state(env)
    skip = [roots.claude / OLD_STATE / 'tests', roots.claude / OLD_STATE / 'notice',
            *([pi / 'work'] if pi is not None else [])]
    server = roots.model_server(env)
    skip += [server] if server is not None else []
    return sum(_tree_size(folder, skip) for folder in [*roots.state_folders(), roots.claude / 'plugins'])


# -- F1 --------------------------------------------------------------------------------------------------------------


def preconditions(roots: Roots, env: Mapping[str, str], rehearse: Path | None = None) -> list[Blocker]:
    """F1: every check runs, the full list comes back; reads only (git status without optional locks). A rehearsal
    (`rehearse` = DIR): process checks scoped to DIR, the old record's roots under DIR."""
    blockers: list[Blocker] = []
    procs = LIST_PROCESSES()
    if procs is None:
        blockers.append(Blocker('cannot list running processes', True))
    else:
        own = own_pids(procs, os.getpid())
        blockers += [Blocker(text, True) for text in ancestor_apps(procs, os.getpid(), rehearse)]
        blockers += [Blocker(text, True) for text in quiet_blockers(roots, procs, own, env=env, scope=rehearse)]
    if rehearse is not None:
        blockers += [Blocker(text, False) for text in record_outside(roots.claude, rehearse)]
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
    if recorded_machine(roots.claude) is None:
        blockers.append(Blocker(f'no machine name in {roots.claude / OLD_STATE / "installed.json"}: F6 installs that '
                                'machine again; install once with --machine first', False))
    new_state = roots.claude / NEW_STATE
    if new_state.is_dir():
        extra = sorted(entry.name for entry in new_state.iterdir() if entry.name != 'tests')
        if extra:
            blockers.append(Blocker(f'{new_state} holds more than tests/: {_listed(extra)}', False))
    elif new_state.exists():
        blockers.append(Blocker(f'{new_state} exists and is not a folder', False))
    need = copy_estimate(roots, env) + DISK_MARGIN_BYTES
    free = DISK_FREE(roots.claude)
    if free < need:
        blockers.append(Blocker(f'not enough free disk for the copy + saved set: {free >> 20} MB free, '
                                f'{need >> 20} MB needed', False))
    return blockers


# -- rehearsal (`--rehearse DIR`) --------------------------------------------------------------------------------------


def _within(path: str | Path, folder: Path) -> bool:
    """`path` resolves under `folder` (or is it), symlinks followed on both sides."""
    return _under(Path(path).resolve(), folder.resolve())


def real_roots() -> list[tuple[str, Path]]:
    """The real home, config dir and projects root (`projects_folder` of the real record, either state name;
    unreadable = skipped): from the OS, never from the env a rehearsal redirects (R3 M-2)."""
    home = REAL_HOME()
    found = [('home', home), ('config dir', home / '.claude')]
    for state in (OLD_STATE, NEW_STATE):
        try:
            value = json.loads((home / '.claude' / state / 'installed.json').read_text(encoding='utf-8'))
            value = value.get('projects_folder')
        except (OSError, ValueError, AttributeError):
            continue
        found += [('projects root', Path(value))] if isinstance(value, str) and value else []
    return found


def dir_refusals(rehearse: Path) -> list[str]:
    """DIR itself, before anything is read: never a drive or filesystem root, never holding a real root."""
    if len(rehearse.parts) < 2:
        return [f'--rehearse {rehearse} is a drive or filesystem root: name a scratch folder']
    return [f'--rehearse {rehearse} holds the real {name} {path}: name a scratch folder outside it'
            for name, path in real_roots() if _within(path, rehearse)]


def roots_outside(roots: Roots, rehearse: Path) -> list[str]:
    named = {'checkout': roots.checkout, 'new checkout': roots.new_checkout, 'config dir': roots.claude,
             'home': roots.home, 'local folder': roots.local}
    return [f'the {name} {path or "(unset)"} is outside {rehearse}' for name, path in named.items()
            if path is None or not _within(path, rehearse)]


def record_outside(claude: Path, rehearse: Path) -> list[str]:
    """F1 in a rehearsal (R2-C1 b, R3 M-1): the old record `<claude>/cide/installed.json` read as JSON; its `root` and
    `projects_folder` under DIR; absent, or either unset, refused: never a fall back to the default folder."""
    path = claude / OLD_STATE / 'installed.json'
    try:
        record = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return [f'rehearsal: no readable old install record at {path}']
    if not isinstance(record, dict):
        return [f'rehearsal: {path} holds no object']
    wrong = [f'rehearsal: {path} names no {key}' for key in ('root', 'projects_folder') if not record.get(key)]
    return wrong + [f'rehearsal: {path} {key} {record[key]} is outside {rehearse}'
                    for key in ('root', 'projects_folder')
                    if record.get(key) and not (isinstance(record[key], str) and _within(record[key], rehearse))]


def rehearse_env(env: Mapping[str, str], roots: Roots, rehearse: Path) -> dict[str, str]:
    """Every child's env in a rehearsal (R3 M-3): REHEARSE_CHILD_ENV_KEEP from `env`, the five roots under DIR."""
    kept = {name: value for name, value in env.items() if name in REHEARSE_CHILD_ENV_KEEP}
    appdata = env.get('APPDATA')
    return {**kept, 'CLAUDE_CONFIG_DIR': str(roots.claude), 'HOME': str(roots.home), 'USERPROFILE': str(roots.home),
            'LOCALAPPDATA': str(roots.local),
            'APPDATA': appdata if appdata and _within(appdata, rehearse) else str(roots.home / 'AppData' / 'Roaming')}


def _rehearsal(roots: Roots, env: Mapping[str, str], rehearse: Path | None) -> Mapping[str, str] | None:
    """The env every child gets: as given in a real run; a rehearsal's (every root under DIR, else refused: None)."""
    if rehearse is None:
        return env
    outside = roots_outside(roots, rehearse)
    if outside:
        print(f'Refused: a rehearsal keeps every root under {rehearse}. Nothing changed. Outside it:')
        print(''.join(f'  - {text}\n' for text in outside), end='')
        return None
    return rehearse_env(env, roots, rehearse)


# Where an absolute path starts in plan text. Glued after a colon (`stamp:C:\x`, `key:/home/x`) still caught: fail
# closed; `https://` never (`//` after a colon, a `/` followed by `/`).
ABSOLUTE_PATHS = {'win32': r'(?<![\w/\\])[A-Za-z]:[\\/]|(?<![\w/\\:])[\\/]{2}(?=[^\s\\/])',
                  'posix': r'(?<![^\s"\'=(\[,:])/(?=[^\s/])'}
ABSOLUTE_PATH = re.compile(ABSOLUTE_PATHS['win32' if sys.platform == 'win32' else 'posix'])
CLIMBS = re.compile(r'/\.\.(?=$|[/\s,;)\]])')  # a `..` segment: may leave DIR whatever the prefix


def plan_outside(text: str, rehearse: Path, pattern: re.Pattern[str] = ABSOLUTE_PATH) -> list[str]:
    """The third line (after F4): absolute paths in the migrate plan outside DIR (T14 pins the plan naming each write
    path absolute), or climbing out through `..`. DIR matched as a prefix: a space under it never splits a path."""
    inside = [re.escape(_folded(folder)) + r'(?=$|[/"\'\s,;)\]])' for folder in (rehearse, rehearse.resolve())]
    outside: dict[str, None] = {}
    for match in pattern.finditer(text):
        rest = text[match.start():]
        folded = re.match(r'[^"\'\n]*', rest.replace('\\', '/').casefold()).group()
        if CLIMBS.search(folded) or not any(re.match(prefix, folded) for prefix in inside):
            outside[re.match(r'[^\s"\']+', rest).group()] = None
    return list(outside)


def recorded_machine(claude: Path) -> str | None:
    """The machine the old installer recorded (`<claude>/cide/installed.json` `machine`): F6 installs it again."""
    try:
        value = json.loads((claude / OLD_STATE / 'installed.json').read_text(encoding='utf-8')).get('machine')
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, str) and value else None


def session_titles(checkout: Path) -> list[str] | None:
    """F9's `/rename` titles, read at F1: the project's sessions named `cide <title>`, coordinator first; read-only
    (`mode=ro`), joined with SESSION_TITLES (a live session can be registered in another store); None when unreadable or
    none named so (F9 then prints SESSION_TITLES)."""
    uri = checkout.joinpath(*SESSIONS_DB).absolute().as_uri()
    if not uri.startswith('file:///'):  # a share: SQLite refuses file://server/... (outside_hook_core.read_only_uri;
        uri = 'file:////' + uri[len('file://'):]  # inlined: this copy runs outside the checkout)
    try:
        with contextlib.closing(sqlite3.connect(f'{uri}?mode=ro', uri=True)) as db:
            names = [row[0] for row in db.execute('SELECT name FROM sessions ORDER BY id')]
    except (sqlite3.Error, ValueError):
        return None
    titles = dict.fromkeys(name[len(SESSION_PREFIX):].strip() for name in names
                           if isinstance(name, str) and name.startswith(SESSION_PREFIX))
    if not any(titles):
        return None
    joined = dict.fromkeys([title for title in titles if title] + list(SESSION_TITLES))
    return sorted(joined, key=lambda title: title != 'coordinator')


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


def _write_text(path: Path, text: str) -> None:
    """temp + fsync + os.replace: on disk before the act it announces."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    with open(temporary, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    _write_text(path, json.dumps(value, indent=2, sort_keys=True) + '\n')


RECORD_TEXTS = ('stamp', 'checkout', 'new_checkout')  # window.json fields that must be text
RECORD_OPTIONAL_TEXTS = ('answer', 'machine', 'rehearse')  # text or null
_TEXT_OR_NONE = (str, type(None))
DATA_FIELDS: dict[str, dict[str, tuple[type, ...]]] = {  # data.<group>.<field> the window reads -> its types
    'F3': {'origin': _TEXT_OR_NONE, 'user_name': _TEXT_OR_NONE, 'user_email': _TEXT_OR_NONE,
           'shared_url': _TEXT_OR_NONE, 'shared_ref': _TEXT_OR_NONE, 'common_folder': (bool,),
           'origin_set': _TEXT_OR_NONE, 'origin_left': _TEXT_OR_NONE, 'merged': _TEXT_OR_NONE},
    'F8': {'moves': (list,), 'exit': (int,)},
    'undo': {'from': (str,), 'steps': (list,), 'finished': (bool,), 'asked': (bool,), 'accept': (bool,),
             'f8_moved': (list,)},
}
DATA_TEXT_LISTS = ('rerun_tree_edits',)  # data.<name>: lists of text


def _data_wrong(data: dict[str, Any]) -> list[str]:
    wrong: list[str] = []
    groups = {name: data.get(name, {}) for name in DATA_FIELDS}
    for name, group in groups.items():
        if not isinstance(group, dict):
            wrong.append(f'data.{name}')
            groups[name] = {}
            continue
        wrong += [f'data.{name}.{field}' for field, types in DATA_FIELDS[name].items()
                  if field in group and not isinstance(group[field], types)]
    texts = {f'data.{name}': data.get(name, []) for name in DATA_TEXT_LISTS}
    wrong += [name for name, items in texts.items()
              if not (isinstance(items, list) and all(isinstance(item, str) for item in items))]
    for name, moves in (('data.F8.moves', groups['F8'].get('moves', [])),
                        ('data.undo.f8_moved', groups['undo'].get('f8_moved', []))):
        if not (isinstance(moves, list) and all(isinstance(move, list) and len(move) == 2
                                                and all(isinstance(path, str) for path in move) for move in moves)):
            wrong.append(name)
    undo = groups['undo']
    row = UNDO_ROWS.get(undo['from']) if isinstance(undo.get('from'), str) else None
    steps = undo.get('steps')
    if undo and (row is None or not isinstance(steps, list) or not all(step in row for step in steps)):
        wrong.append('data.undo')
    return wrong


def _checked(record: Any, path: Path) -> dict[str, Any]:
    """Every field the window reads has its type, else ValueError: refused, never a traceback (W1-r1)."""
    if not isinstance(record, dict):
        raise ValueError(f'{path} holds no object')
    wrong = [key for key in RECORD_TEXTS if not isinstance(record.get(key), str)]
    wrong += [key for key in RECORD_OPTIONAL_TEXTS if not isinstance(record.get(key), (str, type(None)))]
    titles = record.get('sessions')  # F1's session_titles: a list of text or null
    if titles is not None and not (isinstance(titles, list) and all(isinstance(title, str) for title in titles)):
        wrong.append('sessions')
    marks = record.get('marks')
    if not (isinstance(marks, dict) and all(isinstance(each, dict) and all(isinstance(time, str)
                                                                          for time in each.values())
                                            for each in marks.values())):
        wrong.append('marks')
    if not isinstance(record.get('data'), dict):
        wrong.append('data')
    else:
        wrong += _data_wrong(record['data'])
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
        if not (step in STEPS or step.startswith(UNDO_MARK)) or phase not in PHASES:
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


# -- commands --------------------------------------------------------------------------------------------------------


class StepFailed(Exception):
    """A step or an undo step could not finish; the text says why."""


class Refused(Exception):
    """Nothing reversed: a typed yes declined or not askable, or migrate refused (exit 1: a listing, or its rollback
    before its record); the text says why."""


YES_WORD = 'yes'  # the one typed yes over a non-empty listing (I-10)


def typed_yes(listed: Sequence[str], header: str, no_tty: str) -> None:
    """`header`, the paths, then one typed yes naming the count; no terminal -> Refused(no_tty) (m3); any answer but
    `yes` -> Refused."""
    print(header + '\n' + ''.join(f'  {path}\n' for path in listed), end='')
    if not TTY():
        raise Refused(f'no terminal to answer the typed yes; {no_tty}')
    if ASK(f'Type {YES_WORD} to go on over these {len(listed)} file(s): ').strip() != YES_WORD:
        raise Refused(f'the typed yes over {len(listed)} file(s) was not given')


def fill(template: Sequence[str], values: Mapping[str, Any]) -> list[str]:
    """An argv from a template: an item exactly `{rehearse}` -> nothing in a real run, `--rehearse DIR` in a rehearsal
    (R2-I1); every other `{name}` -> its value (never expanded again)."""
    argv: list[str] = []
    for item in template:
        if item == '{rehearse}':
            argv += ['--rehearse', str(values['rehearse'])] if values.get('rehearse') else []
        else:
            argv.append(re.sub(r'\{(\w+)\}', lambda match: str(values[match.group(1)]), item))
    return argv


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


LISTED_LINE = re.compile(r'LISTED (\d+)')
LISTED_ITEM = '  - '


def parse_listed(stdout: str) -> list[str]:
    """M6 `--check` stdout (I-9): the first `LISTED <n>` line, then its `n` lines `  - <path>`; every other line
    ignored (REHEARSAL_LINE comes first in a rehearsal). No LISTED line, or fewer item lines -> StepFailed."""
    lines = stdout.splitlines()
    found = next(((at, match) for at, line in enumerate(lines) if (match := LISTED_LINE.fullmatch(line.strip()))),
                 None)
    if found is None:
        raise StepFailed('the listing holds no LISTED line')
    at, count = found[0], int(found[1][1])
    items = lines[at + 1:at + 1 + count]
    if len(items) < count or not all(line.startswith(LISTED_ITEM) for line in items):
        raise StepFailed(f'the listing names {count} path(s) but fewer lines follow')
    return [line[len(LISTED_ITEM):] for line in items]


def _child(base: Path, argv: Sequence[str], env: Mapping[str, str],
           echo: bool = True) -> subprocess.CompletedProcess[str]:
    """A checkout's program (argv[0] relative to `base`), run by this Python with cwd `base`; its output shown."""
    print(f'> {subprocess.list2cmdline(argv)}', flush=True)
    ran = RUN([sys.executable, str(base / argv[0]), *argv[1:]], cwd=base, env=env, timeout=CHILD_TIMEOUT)
    for line in _lines(ran.stdout + '\n' + ran.stderr) if echo else ():
        print(f'  | {line}')
    return ran


@dataclass
class Run:
    """One window run: its record, roots and env (every child inherits env)."""
    window: Window
    roots: Roots
    env: Mapping[str, str]
    f8_here: bool = False  # F8's act and after mark both in this process: F9's listing drops F8's own writes (I-3)
    lost: tuple[str, ...] = ()  # tracked edits given up on the typed word in this process (m5)

    @property
    def data(self) -> dict[str, Any]:
        return self.window.record['data']

    @property
    def stamp(self) -> str:
        return self.window.record['stamp']

    @property
    def rehearse(self) -> Path | None:
        recorded = self.window.record.get('rehearse')
        return Path(recorded) if recorded else None

    def here(self) -> Path:
        """The checkout where it is now: the new folder once F2 moved it."""
        return self.roots.new_checkout if self.roots.new_checkout.exists() else self.roots.checkout

    def argv(self, key: str) -> list[str]:
        record = self.window.record
        values = {'stamp': self.stamp, 'old': str(self.roots.checkout), 'new': str(self.roots.new_checkout),
                  'machine': record.get('machine') or '', 'rehearse': record.get('rehearse')}
        history = ('--history',) if key == 'rename_project' and record.get('answer') == 'y' else ()
        return fill((*BRANCH_COMMANDS[key], *history), values)

    def child(self, key: str, echo: bool = True) -> subprocess.CompletedProcess[str]:
        return _child(self.roots.new_checkout, self.argv(key), self.env, echo)

    def line(self, *extra: str) -> str:
        """The rerun line, `extra` flags added, `--rehearse` carried when recorded (m13)."""
        return _rerun_line(self.roots, self.stamp, *extra, rehearse=self.window.record.get('rehearse'))

    def require(self, key: str) -> None:
        ran = self.child(key)
        if ran.returncode != 0:
            raise StepFailed(f'{subprocess.list2cmdline(self.argv(key))} exited {ran.returncode}')


def _refused(ran: subprocess.CompletedProcess[str]) -> Refused:
    """Reason from stdout and stderr (`--check` refuses on stderr: I-9), rehearsal line dropped."""
    reasons = [line for line in _lines(ran.stdout + '\n' + ran.stderr) if not line.startswith(REHEARSAL_MARK)]
    return Refused(f'migrate refused: {"; ".join(reasons) or "no reason printed"}')


def _listing(run: Run, key: str) -> list[str]:
    """A migrate `--check` listing (writes nothing): exit 0 -> its paths (I-9; `rollback_check` printing "nothing to
    undo" and no LISTED -> none: I-2); exit 1 -> Refused, nothing reversed yet (m1); else its output shown,
    StepFailed."""
    ran = run.child(key, echo=False)
    if ran.returncode == 1:
        raise _refused(ran)
    if ran.returncode != 0:
        print(''.join(f'  | {line}\n' for line in _lines(ran.stdout + '\n' + ran.stderr)), end='')
        raise StepFailed(f'{subprocess.list2cmdline(run.argv(key))} exited {ran.returncode}')
    if key == 'rollback_check' and NOTHING_TO_UNDO in ran.stdout and not LISTED_LINE.search(ran.stdout):
        return []
    return parse_listed(ran.stdout)


def _antigravity_recorded(roots: Roots) -> bool:
    """The old installer record lists Antigravity: its install record exists (the old folder stays: copy, not move)."""
    return (roots.home / '.gemini' / OLD_STATE / 'installed.json').is_file()


def _git_ok(cwd: Path, *args: str, env: Mapping[str, str] | None = None) -> str:
    ran = _git(cwd, *args, env=env)
    if ran.returncode != 0:
        raise StepFailed(f'git {" ".join(args)}: {(ran.stderr or ran.stdout).strip()[:300]}')
    return ran.stdout


def _config_get(cwd: Path, key: str, env: Mapping[str, str]) -> str | None:
    ran = _git(cwd, 'config', '--local', '--get', key, env=env)
    return ran.stdout.strip() if ran.returncode == 0 else None


def _config_set(cwd: Path, key: str, value: str | None, env: Mapping[str, str]) -> None:
    """Repo-local `key` = value; None = unset (exit 5: it was not set)."""
    if value is not None:
        _git_ok(cwd, 'config', '--local', key, value, env=env)
    elif _git(cwd, 'config', '--local', '--unset-all', key, env=env).returncode not in (0, 5):
        raise StepFailed(f'git config --unset-all {key} failed')


def _ref(cwd: Path, name: str, env: Mapping[str, str]) -> str | None:
    ran = _git(cwd, 'rev-parse', '-q', '--verify', name, env=env)
    return (ran.stdout.strip() or None) if ran.returncode == 0 else None


def _ref_move(cwd: Path, source: str, target: str, value: str, env: Mapping[str, str]) -> None:
    """`target` = value, `source` gone; each checked first (a redo or a resumed undo finds it done)."""
    if _ref(cwd, target, env) != value:
        _git_ok(cwd, 'update-ref', target, value, env=env)
    if _ref(cwd, source, env) is not None:
        _git_ok(cwd, 'update-ref', '-d', source, env=env)


def _common_dir(cwd: Path, env: Mapping[str, str]) -> Path:
    return Path(_git_ok(cwd, 'rev-parse', '--path-format=absolute', '--git-common-dir', env=env).strip())


def _folder_move(source: Path, target: Path) -> None:
    if source.exists() and not target.exists():
        MOVE(source, target)


def _prune_empty(top: Path, folder: Path) -> None:
    """Empty folders from `folder` up to (not including) `top` go."""
    for each in (folder, *folder.parents):
        if each == top or top not in each.parents:
            return
        try:
            each.rmdir()
        except OSError:
            return


def quiet_now(run: Run, held_only: bool = False) -> list[str]:
    """M1 again on a rerun, so right before F2 on a resume too (W1 review): the apps, the state folders, the checkout
    where it is now, this terminal's folder. `held_only`: what holds the checkout or a state folder (a failed move)."""
    roots, procs = replace(run.roots, checkout=run.here()), LIST_PROCESSES()
    if procs is None:
        return [] if held_only else ['cannot list running processes']
    held = quiet_blockers(roots, procs, own_pids(procs, os.getpid()), env=run.env, scope=run.rehearse)
    return held if held_only else [*ancestor_apps(procs, os.getpid(), run.rehearse), *held, *cwd_blockers(roots)]


def _holders(run: Run) -> str:
    found = quiet_now(run, held_only=True)
    return f'; held by: {_listed(found)}' if found else ''


# -- F2-F9 -----------------------------------------------------------------------------------------------------------


def step_f2(run: Run) -> None:
    """The one folder move; forward on a rerun: already moved -> only the after mark."""
    old, new = run.roots.checkout, run.roots.new_checkout
    run.window.mark('F2', 'before')
    if old.exists() or not new.exists():
        try:
            MOVE(old, new)
        except OSError as error:
            raise StepFailed(f'cannot move {old} to {new} ({error}){_holders(run)}') from None
    run.window.mark('F2', 'after')


def _f3_state(checkout: Path, env: Mapping[str, str]) -> dict[str, Any]:
    """What F3 changes, read before it does (one config read); the undo puts it back (m6: a redo keeps the first)."""
    config: dict[str, str] = {}
    for entry in _git_ok(checkout, 'config', '--local', '--list', '-z', env=env).split('\0'):
        key, _, value = entry.partition('\n')
        if key:
            config.setdefault(key.lower(), value)
    return {'origin': config.get('remote.origin.url'), 'user_name': config.get('user.name'),
            'user_email': config.get('user.email'), 'shared_url': config.get(SHARED_URL[0].lower()),
            'shared_ref': _ref(checkout, SHARED_REF[0], env),
            'common_folder': (_common_dir(checkout, env) / OLD_STATE).is_dir()}


def _new_origin(url: str) -> str | None:
    """The renamed repo's URL: a last path segment `cide` (any case, `.git` kept) -> `Sinter`; else None."""
    match = re.search(r'(?i)(?<=[/\\:])cide(?=(?:\.git)?/?$)', url)
    return None if match is None else url[:match.start()] + NEW_FOLDER_NAME + url[match.end():]


def _switch_origin(checkout: Path, origin: str | None, env: Mapping[str, str]) -> tuple[str | None, str | None]:
    """`origin` -> the new URL only when it answers `pre-sinter`'s commit on main: (set, None); else (None, left)."""
    target = _new_origin(origin) if origin else None
    if target is None:
        return None, None
    if _config_get(checkout, 'remote.origin.url', env) == target:
        return target, None
    answer = _git(checkout, 'ls-remote', target, f'refs/heads/{MAIN}', env=env, timeout=REMOTE_TIMEOUT)
    if answer.returncode == 0 and answer.stdout.split()[:1] == [_commit(checkout, TAG, env)]:
        _git_ok(checkout, 'remote', 'set-url', 'origin', target, env=env)
        return target, None
    print(f'origin left at {origin}: {target} does not answer yet (the line to set it comes at the end).')
    return None, target


def step_f3(run: Run) -> None:
    new, env = run.roots.new_checkout, run.env
    run.window.mark('F3', 'before', **_f3_state(new, env))
    first = run.data['F3']
    for leftover in [new / 'cidelib' / '__pycache__', *(new / 'mods' / 'cide-extension').rglob('__pycache__')]:
        shutil.rmtree(leftover, ignore_errors=True)  # ignored files under renamed paths
    if _commit(new, 'HEAD', env) != _commit(new, BRANCH, env):
        _git_ok(new, 'merge', '-q', '--ff-only', BRANCH, env=env)
    _git_ok(new, 'worktree', 'prune', env=env)
    _config_set(new, 'user.name', SINTER_NAME, env)
    _config_set(new, 'user.email', SINTER_EMAIL, env)
    if first.get('shared_url') is not None:
        _config_set(new, SHARED_URL[1], first['shared_url'], env)
        _config_set(new, SHARED_URL[0], None, env)
    if first.get('shared_ref'):
        _ref_move(new, SHARED_REF[0], SHARED_REF[1], first['shared_ref'], env)
    if first.get('common_folder'):
        common = _common_dir(new, env)
        _folder_move(common / OLD_STATE, common / NEW_STATE)
    origin_set, origin_left = _switch_origin(new, first.get('origin'), env)
    # merged = the sinter-rename head main holds now: main past it after F9 = sessions ran (rollback refused)
    run.window.mark('F3', 'after', origin_set=origin_set, origin_left=origin_left, merged=_commit(new, 'HEAD', env))


def step_f4(run: Run) -> None:
    run.window.mark('F4', 'before')
    ran = run.child('plan')
    _write_text(run.roots.stamp_folder(run.stamp) / PLAN_FILE, ran.stdout)
    if ran.returncode != 0:
        raise StepFailed(f'the migrate plan refused (exit {ran.returncode})')
    outside = plan_outside(ran.stdout, run.rehearse) if run.rehearse is not None else []
    if outside:  # the third line; migrate's own refusals are the first two (T9, T10)
        raise StepFailed(f'the migrate plan names paths outside {run.rehearse}: {_listed(outside)}')
    run.window.mark('F4', 'after')


def _programs_step(run: Run, step: str, *keys: str) -> None:
    run.window.mark(step, 'before')
    for key in keys:
        run.require(key)
    run.window.mark(step, 'after')


def step_f5(run: Run) -> None:
    _programs_step(run, 'F5', 'apply')


def step_f6(run: Run) -> None:
    _programs_step(run, 'F6', 'install', 'install_ag')  # "Not proven" in its output = expected: exit code decides


def step_f7(run: Run) -> None:
    _programs_step(run, 'F7', 'verify')


def record_key(path: Path) -> str:
    """testing.py's record folder name for a checkout."""
    return re.sub(r'[^A-Za-z0-9]', '-', os.path.normcase(os.path.realpath(path)))


def f8_moves(roots: Roots, answer: str | None, env: Mapping[str, str]) -> list[list[str]]:
    """What F8 moves, recorded for the rollback after F9 (it moves them back itself): the test-record folder (base as
    testing.py record_base: its env var first); on y the history folder (new name keeps the drive-letter case)."""
    tests = Path(env[TESTS_DIR_ENV]) if env.get(TESTS_DIR_ENV) else roots.claude / NEW_STATE / 'tests'
    moves = [[str(tests / record_key(roots.checkout)), str(tests / record_key(roots.new_checkout))]]
    if answer == 'y':
        old = history_folder(roots)
        slug = re.sub(r'[^A-Za-z0-9]', '-', str(roots.new_checkout))
        moves.append([str(old), str(old.with_name(old.name[:1] + slug[1:]))])
    return moves


def step_f8(run: Run) -> None:
    """Non-fatal (spec F8): a failure is recorded and its rerun line printed at the end; on to F9. A redo after a kill
    exempts nothing at F9: the killed process wrote too (m2)."""
    first = not run.window.started('F8')
    run.window.mark('F8', 'before', moves=f8_moves(run.roots, run.window.record.get('answer'), run.env))
    ran = run.child('rename_project')
    if ran.returncode != 0:
        print(f'F8 did not finish (exit {ran.returncode}): recorded; its rerun line comes at the end. On to F9.')
    run.window.mark('F8', 'after', exit=ran.returncode)
    run.f8_here = first


# F8's rename-project writes (sessions_rename.py:243-246): these names in the state folder (sessions_tokens.db_path)
F8_OWN = re.compile(r'tokens\.db(\.bak-.+)?')
F9_TEXT = '\n'.join((
    'Rollback ends at the first Claude Code, VS Code or Antigravity window opened: every check you can see comes '
    'after it.',
    'Roll back (before opening any of them): {rollback}',
    'After that: fix forward. The old cide folders stay as a by-hand backup until `sinter.py migrate --clean` removes '
    'them.',
    "Start the sessions again, coordinator first; each one's first message is its /rename line:",
    '{starts}',
    'First session: run the checks, then git push origin {main} and git push origin {tag}; install again (the tree '
    'is on origin/{main} now): python sinter.py install --machine {machine} --apply; then git push origin good.',
    '{f8}By hand, any time after:',
    '  - GitHub: rename the repo to Sinter (the old URL redirects).{origin}',
    '  - claude.ai: upload the sinter chat plugin; remove the cide one.',
    '  - Every other machine: pull, migrate and install in one sitting, Claude Code and VS Code closed.',
    '  - Antigravity: open it; confirm the sinter plugin is enabled.',
    '  - Memory: one line "CIDE renamed Sinter on <date>; old name in history", on your yes; glossary: CIDE = the old '
    'name of Sinter.',
    '  - A logon task "CIDE restore <project>", if present: delete it, then run sessions.py restore --task on from '
    'the new folder.'))


def f9_text(run: Run) -> str:
    record, new = run.window.record, run.roots.new_checkout
    resume = ' '.join(CLAUDE_START if record.get('answer') == 'y' else CLAUDE_START[:1])
    starts = '\n'.join(f'  cd "{new}"; {resume}   first message: /rename sinter {title}'
                       for title in record.get('sessions') or SESSION_TITLES)
    f8 = (f'F8 did not finish: from {new} run: python {subprocess.list2cmdline(run.argv("rename_project"))}\n'
          if run.data.get('F8', {}).get('exit') else '')
    left = run.data.get('F3', {}).get('origin_left')
    return F9_TEXT.format(rollback=run.line('--rollback'), starts=starts, main=MAIN, tag=TAG,
                          machine=record.get('machine') or '', f8=f8,
                          origin=f' Then: git remote set-url origin {left}' if left else '')


def step_f9(run: Run) -> None:
    """`end.json` again, never silent (S F9, I-3): `end_check`'s listing, minus F8's own writes when F8 finished in
    this process (after a kill nothing is exempt); non-empty -> one typed yes (declined: Refused, F9 stays open);
    then `end`, the after mark, the closing text."""
    run.window.mark('F9', 'before')
    listed = _listing(run, 'end_check')
    if run.f8_here:
        store = _folded(run.roots.claude / NEW_STATE)
        listed = [path for path in listed
                  if not (F8_OWN.fullmatch(Path(path).name) and _folded(Path(path).parent) == store)]
    if listed:
        typed_yes(listed, f'These {len(listed)} file(s) changed outside this run; after the end mark a rollback '
                          'loses them unlisted:', 'run the end line below from a terminal')
    run.require('end')
    run.window.mark('F9', 'after')
    print(f9_text(run))


FORWARD_ACTS: dict[str, Callable[[Run], None]] = {'F2': step_f2, 'F3': step_f3, 'F4': step_f4, 'F5': step_f5,
                                                   'F6': step_f6, 'F7': step_f7, 'F8': step_f8, 'F9': step_f9}


# -- undo ------------------------------------------------------------------------------------------------------------


def _blobs(checkout: Path, ref: str, env: Mapping[str, str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for entry in _git_ok(checkout, 'ls-tree', '-r', '-z', '--full-tree', ref, env=env).split('\0'):
        meta, _, path = entry.partition('\t')
        if path and meta.split()[1:2] == ['blob']:
            found[path] = meta.split()[2]
    return found


def _hashes(checkout: Path, paths: Sequence[str], env: Mapping[str, str]) -> dict[str, str]:
    """Each present file's blob id through the checkout's filters, in batches (command-line length)."""
    present = [path for path in paths if (checkout / path).is_file()]
    found: dict[str, str] = {}
    for start in range(0, len(present), 100):
        batch = present[start:start + 100]
        found.update(zip(batch, _git_ok(checkout, 'hash-object', '--', *batch, env=env).split()))
    return found


def tree_edits(checkout: Path, env: Mapping[str, str] | None = None) -> list[str]:
    """What `git status` reports that this run did not write: a path whose content (filters applied) equals its blob
    at `pre-sinter` or at `sinter-rename` (absent here and at that ref = equal) is not listed; an untracked path only
    where one of them tracks it (R2-I7)."""
    env = os.environ if env is None else env
    status = _git_ok(checkout, '--no-optional-locks', 'status', '--porcelain=v1', '-z', '--untracked-files=all',
                     env=env).split('\0')
    paths: dict[str, bool] = {}  # path -> untracked
    entries = iter(status)
    for entry in entries:
        if len(entry) > 3:
            paths[entry[3:]] = entry[:2] == '??'
            if entry[0] in 'RC':
                paths[next(entries, '')] = False  # a rename's old path
    blobs = [_blobs(checkout, ref, env) for ref in (TAG, BRANCH)]
    candidates = [path for path, untracked in paths.items()
                  if path and (not untracked or any(path in each for each in blobs))]
    hashes = _hashes(checkout, candidates, env)
    return [path for path in candidates if not any(each.get(path) == hashes.get(path) for each in blobs)]


def _undo_listing(run: Run) -> None:
    """Before anything is reversed: `rollback_check` lists the files the rollback would lose (writes nothing); non-empty
    -> one typed yes, else Refused. Skipped under `--accept-loss` and a first run's own abort (the listing would be
    this run's own install writes)."""
    if run.data['undo'].get('accept'):
        return
    try:
        listed = _listing(run, 'rollback_check')
    except StepFailed as failure:  # no listing to read (I-2): `--accept-loss` goes on without one
        raise StepFailed(f'{failure}; to roll back without the listing: '
                         f'{run.line("--rollback", "--accept-loss")}') from None
    if listed:
        typed_yes(listed, f'The rollback loses these {len(listed)} file(s), changed outside this run:',
                  f'to roll back losing them: {run.line("--rollback", "--accept-loss")}')


def _undo_f8_back(run: Run) -> None:
    """F8's recorded moves back (rename-project cannot reverse while the folder is the new one): those it made, listed
    before the first move (a refusal later moves exactly them forward again: I3); each checked first."""
    undo = run.data['undo']
    if 'f8_moved' not in undo:
        undo['f8_moved'] = [move for move in run.data.get('F8', {}).get('moves', [])
                            if Path(move[1]).exists() and not Path(move[0]).exists()]
        run.window.save()
    for old, new in undo['f8_moved']:
        _folder_move(Path(new), Path(old))


def _undo_migrate(run: Run) -> None:
    """`rollback_accept` always (the listing step asked already; migrate never prompts under the window); exit 0
    printing "nothing to undo" = done (R2-I5); exit 1 before migrate's own record = refused, nothing undone (I3);
    any other failure, exit 1 with that record included (its rollback began: I-3) -> StepFailed, the undo stays open."""
    ran = run.child('rollback_accept')
    if ran.returncode == 1 and not (run.roots.stamp_folder(run.stamp) / ROLLBACK_FILE).exists():
        raise _refused(ran)
    if ran.returncode != 0:
        raise StepFailed(f'{subprocess.list2cmdline(run.argv("rollback_accept"))} exited {ran.returncode}')


LOSS_WORD = 'lose'  # typed to reset over files changed outside the run (`--rollback --accept-loss`)


def _loss_confirmed(paths: Sequence[str]) -> bool:
    """Asked under `--accept-loss` and a first run's own abort (W4-c); no terminal -> not confirmed."""
    print('The reset loses these files, changed outside this run:\n' + ''.join(f'  {path}\n' for path in paths), end='')
    if not TTY():
        print('No terminal to answer on: not reset.')
        return False
    return ASK(f'Type {LOSS_WORD} to reset over them: ').strip() == LOSS_WORD


def _reset_refusal(run: Run, accept: bool, fresh: bool = False) -> str | None:
    """Why a reset may not run, else None. A fresh row (I-1): `main` past F3's merged sinter-rename head = sessions
    ran (a resumed undo's own reset moved it: skipped). Then M-3: HEAD is `main`, `origin/main` still `pre-sinter`
    (nothing pushed). Then `tree_edits` (never over an unlisted edit), unless given up on the typed word under
    `accept`, once per process (m5)."""
    checkout, env = run.here(), run.env
    if fresh and _commit(checkout, f'refs/heads/{MAIN}', env) != run.data.get('F3', {}).get('merged'):
        return 'main moved past the merged sinter-rename head: sessions ran; fix forward'
    head = _git(checkout, 'symbolic-ref', '-q', 'HEAD', env=env).stdout.strip()
    if head != f'refs/heads/{MAIN}':
        return f'HEAD in {checkout} is {head or "detached"}, not {MAIN}'
    tag, pushed = _commit(checkout, TAG, env), _commit(checkout, f'refs/remotes/origin/{MAIN}', env)
    if tag is None or pushed != tag:
        return f'origin/{MAIN} is at {_short(pushed)}, not {TAG} ({_short(tag)}): pushed already; fix forward'
    edits = [path for path in tree_edits(checkout, env) if path not in run.lost]
    if edits and not (accept and _loss_confirmed(edits)):
        return (f'files changed in {checkout} outside this run: {_listed(edits)}; move them out, or lose them: '
                f'{run.line("--rollback", "--accept-loss")}')
    run.lost += tuple(edits)
    return None


def _undo_reset(run: Run) -> None:
    """`reset --hard pre-sinter` once `_reset_refusal` is None; a stale index.lock goes when no git process runs; then
    the merge's untracked files (R2-I7) and `__pycache__/` in folders only the branch has (its code ran: m7)."""
    why = _reset_refusal(run, run.data['undo'].get('accept', False))
    if why:
        raise StepFailed(why)
    checkout, env = run.here(), run.env
    lock = _common_dir(checkout, env) / 'index.lock'
    if lock.exists():
        procs = LIST_PROCESSES()
        if procs is None or any(proc.name.casefold().removesuffix('.exe') == 'git' for proc in procs):
            raise StepFailed(f'{lock} exists and a git process may hold it: let it end, then rerun')
        lock.unlink()
    _git_ok(checkout, 'reset', '-q', '--hard', TAG, env=env)
    blobs = _blobs(checkout, BRANCH, env)
    others = _git_ok(checkout, 'ls-files', '--others', '--exclude-standard', '-z', env=env).split('\0')
    for path, blob in _hashes(checkout, [path for path in others if path in blobs], env).items():
        if blob == blobs[path]:
            (checkout / path).unlink()
            _prune_empty(checkout, (checkout / path).parent)
    at_tag = {str(parent) for path in _blobs(checkout, TAG, env) for parent in PurePosixPath(path).parents}
    for folder in sorted({str(parent) for path in blobs for parent in PurePosixPath(path).parents} - at_tag,
                         key=len, reverse=True):
        shutil.rmtree(checkout / folder / '__pycache__', ignore_errors=True)
        _prune_empty(checkout, checkout / folder)


def _undo_git_back(run: Run) -> None:
    """F3's git changes back, from its first before data (m6); each checked first."""
    first, checkout, env = run.data.get('F3'), run.here(), run.env
    if not first:
        return
    _config_set(checkout, 'user.name', first.get('user_name'), env)
    _config_set(checkout, 'user.email', first.get('user_email'), env)
    if first.get('shared_url') is not None:
        _config_set(checkout, SHARED_URL[0], first['shared_url'], env)
        _config_set(checkout, SHARED_URL[1], None, env)
    if first.get('shared_ref'):
        _ref_move(checkout, SHARED_REF[1], SHARED_REF[0], first['shared_ref'], env)
    if first.get('common_folder'):
        common = _common_dir(checkout, env)
        _folder_move(common / NEW_STATE, common / OLD_STATE)
    origin = first.get('origin')
    if origin and _config_get(checkout, 'remote.origin.url', env) != origin:
        _git_ok(checkout, 'remote', 'set-url', 'origin', origin, env=env)


def _undo_folder_back(run: Run) -> None:
    old, new = run.roots.checkout, run.roots.new_checkout
    try:
        _folder_move(new, old)
    except OSError as error:
        raise StepFailed(f'cannot move {new} back to {old} ({error}){_holders(run)}') from None
    if new.exists():
        raise StepFailed(f'{old} and {new} both exist: move one aside, then rerun')
    if not old.is_dir():
        raise StepFailed(f'{old} is missing')


def old_install_last_step(roots: Roots, machine: str, env: Mapping[str, str] | None = None) -> int:
    """M6's last step, from the old checkout at `pre-sinter`: the old installer's plan may only install (or update)
    the old extension (reminder, policy, `same` and every `extra` line ignored), else stop and report; then apply,
    `--remove-extension` only when the editor lists the new extension. Then, when the record lists Antigravity, its
    plan must be empty (`extra` ignored), else stop and report; then its apply (I-4)."""
    env, values = (os.environ if env is None else env), {'machine': machine}
    plan = _child(roots.checkout, fill(OLD_COMMANDS['old_plan'], values), env)
    found = [OLD_PLAN_ITEM.match(line) for line in plan.stdout.splitlines()]
    items = [('install' if item[1] == 'update' else item[1], item[2]) for item in found if item and item[1] != 'extra']
    other = [f'{verb} {name}' for verb, name in items if (verb, name) not in OLD_ALLOWED]
    if plan.returncode != 0 or other:
        why = f'it plans more than the extension: {_listed(other)}' if other else f'its plan exited {plan.returncode}'
        print(f'Stopped at the old installer last step: {why}. Nothing applied; check, then run it by hand from '
              f'{roots.checkout}: python {subprocess.list2cmdline(fill(OLD_COMMANDS["old_apply"], values))}')
        return 1
    listed = RUN_EDITOR('--list-extensions', env=env)
    names = {line.strip().casefold() for line in listed.stdout.splitlines()} if listed.returncode == 0 else set()
    key = 'old_apply_remove' if NEW_EXTENSION in names else 'old_apply'
    if _child(roots.checkout, fill(OLD_COMMANDS[key], values), env).returncode != 0:
        return 1
    if not _antigravity_recorded(roots):
        return 0
    plan = _child(roots.checkout, fill(OLD_COMMANDS['old_plan_ag'], values), env)  # I-4: its plan must be empty
    other = [f'{match[1]} {match[2]}' for match in map(OLD_PLAN_ITEM.match, plan.stdout.splitlines())
             if match and match[1] != 'extra']
    if plan.returncode != 0 or other:
        why = f'it plans changes: {_listed(other)}' if other else f'its plan exited {plan.returncode}'
        by_hand = subprocess.list2cmdline(fill(OLD_COMMANDS['old_apply_ag'], values))
        print(f'Stopped at the old installer last step for Antigravity: {why}. Nothing applied there; check, then run '
              f'it by hand from {roots.checkout}: python {by_hand}')
        return 1
    return 0 if _child(roots.checkout, fill(OLD_COMMANDS['old_apply_ag'], values), env).returncode == 0 else 1


def _undo_old_install(run: Run) -> None:
    if old_install_last_step(run.roots, run.window.record.get('machine') or '', run.env) != 0:
        raise StepFailed('the old installer last step stopped (above)')


UNDO_ACTS: dict[str, Callable[[Run], None]] = {'listing': _undo_listing, 'f8_back': _undo_f8_back,
                                               'migrate_rollback': _undo_migrate, 'reset': _undo_reset,
                                               'git_back': _undo_git_back, 'folder_back': _undo_folder_back,
                                               'old_install': _undo_old_install}


def undo_steps(from_step: str) -> tuple[str, ...]:
    """The undo for a step that failed or was killed; 'after' = the rollback after F9 (UNDO_ROWS)."""
    return UNDO_ROWS[from_step]


def undo(run: Run, from_step: str, accept: bool = False, asked: bool = False) -> int:
    """`undo_steps(from_step)`, each write-ahead marked `U:<step>` and skipped once done (a rerun resumes); 0 = all
    undone. `accept` (`--accept-loss`, a first run's own abort) skips the listing's typed yes. A refusal (typed yes,
    migrate) drops the undo: nothing was reversed by it; a refusal of a migrate step begun in an earlier run keeps
    it (I2: nothing goes forward over a half-undone migrate). A fresh row that resets, F3 done: `_reset_refusal`
    first (I-1, m5): refused -> nothing reversed, no undo record."""
    if 'undo' not in run.data and 'reset' in undo_steps(from_step) and run.window.done('F3'):
        try:
            why = _reset_refusal(run, accept, fresh=True)
        except (StepFailed, OSError) as failure:
            why = str(failure)
        if why:
            print(f'Refused: {why}. Nothing changed.')
            commands = _by_hand(run) if run.window.done('F4') else []  # W4-n1: F5 on, the way forward by hand
            if commands:
                print('\n'.join([f'To go forward by hand, from {run.roots.new_checkout}:', *commands, f9_text(run)]))
            return 1
    record = run.data.setdefault('undo', {'from': from_step, 'steps': list(undo_steps(from_step)), 'finished': False,
                                          'asked': asked, 'accept': accept})
    for name in record['steps']:
        if run.window.done(UNDO_MARK + name):
            continue
        resumed = run.window.started(UNDO_MARK + name)
        run.window.mark(UNDO_MARK + name, 'before')
        try:
            UNDO_ACTS[name](run)
        except Refused as refusal:
            if resumed and name == 'migrate_rollback':
                print(f'Refused: {refusal}. Its rollback began in an earlier run: the undo stays open. Rerun: '
                      f'{run.line()}')
                return 1
            return _refuse(run, str(refusal))
        except (StepFailed, OSError) as failure:
            print(f'Stopped undoing at {name}: {failure}. Fix that, then rerun: {run.line()}')
            return 1
        run.window.mark(UNDO_MARK + name, 'after')
    record['finished'] = True
    run.window.save()
    print(f'Undone: {", ".join(record["steps"])}. {run.roots.checkout} is back at {TAG}.')
    return 0


def _drop_undo(run: Run) -> None:
    """The undo record and its `U:` marks go; the F8 moves it reversed go forward again first (I3: a refused undo
    leaves nothing reversed; F8 as it was). The f8_back and migrate marks go, saved, before the first move: a kill or
    a held folder mid-way leaves the undo open with both to redo, never f8_back done over moved folders (W2-r1)."""
    marks = run.window.record['marks']
    for name in (UNDO_MARK + 'f8_back', UNDO_MARK + 'migrate_rollback'):
        marks.pop(name, None)
    run.window.save()
    for old, new in run.data.get('undo', {}).get('f8_moved', []):
        _folder_move(Path(old), Path(new))
    for name in [name for name in marks if name.startswith(UNDO_MARK)]:
        del marks[name]
    run.data.pop('undo', None)


def _by_hand(run: Run) -> list[str]:
    """I-10: the commands to go forward by hand, for the BY_HAND steps not done; `end` without `--accept-loss` (its
    own typed yes asks: W4-b)."""
    agy = _antigravity_recorded(run.roots)
    return [f'  python {subprocess.list2cmdline([item for item in run.argv(key) if item != "--accept-loss"])}'
            for step, key in BY_HAND if not run.window.done(step) and (key != 'install_ag' or agy)]


def _refuse(run: Run, why: str) -> int:
    """A refusal (typed yes declined or not askable, migrate refused) reverses nothing (I-10): the undo record drops
    (F8's moves go forward again), then, in order: why, the by-hand forward commands and F9's closing text (m6), or
    "complete", the rollback line, which asks again; exit 1."""
    try:
        _drop_undo(run)
    except OSError as error:  # F8's moves held: the undo stays open, f8_back and the migrate step to redo
        print(f"Refused, and F8's moves cannot go forward again ({error}). Free them, then rerun: {run.line()}")
        return 1
    run.window.save()
    commands = _by_hand(run)
    print(f'Refused: {why}.')
    print('\n'.join([f'Nothing undone. To go forward by hand, from {run.roots.new_checkout}:', *commands, f9_text(run)])
          if commands else 'Nothing undone. The window is complete.')
    print(f'Or roll back later: {run.line("--rollback")} (asks again)')
    return 1


def resume(run: Run) -> int:
    """An open undo goes on from its first step not done. An abort's undo exits 1 even when complete; an asked
    rollback 0."""
    begun = run.data['undo']
    code = undo(run, begun['from'])
    return code if begun.get('asked') else 1


def _not_quiet(run: Run, *again: str) -> bool:
    """M1 now; refused (printed) -> True."""
    blockers = quiet_now(run)
    if blockers:
        print(f'Refused: {len(blockers)} problem(s). Nothing changed. Fix each, then run again:')
        print(''.join(f'  - {text}\n' for text in blockers) + f'  {run.line(*again)}')
    return bool(blockers)


# -- forward and rerun -----------------------------------------------------------------------------------------------


def forward(run: Run) -> int:
    """F2-F9 from the first step without an after mark. A failure stops; at F3-F7 the S abort table's undo runs, its
    listing skipped (`accept`: the listing would be this run's own writes). F9's typed yes declined: I-10 lines."""
    for step in FORWARD:
        if run.window.done(step):
            continue
        try:
            FORWARD_ACTS[step](run)
        except Refused as refusal:
            print(f'Stopped at {step}.')
            code = _refuse(run, str(refusal))
            if step == 'F9':  # W4-n2: a rerun asks again once the cause (an app open, a declined yes) is gone
                print(f'Or fix the cause, then rerun: {run.line()}')
            return code
        except (StepFailed, OSError) as failure:
            print(f'Stopped at {step}: {failure}')
            if step in ('F2', 'F8', 'F9'):  # F8 is never an abort (spec F8)
                kept = f'Steps F2-{FORWARD[FORWARD.index(step) - 1]} stay done' if step != 'F2' else 'Nothing changed'
                print(f'{kept}. Fix it, then rerun: {run.line()}')
                return 1
            undo(run, step, accept=True)
            return 1
    return 0


def _edits_stop(run: Run, abort: bool) -> bool:
    """Rerun step 3 (R2-I7, R3 M-8): files changed in the tree outside this run are listed; stop (True) while an abort
    or undo could come next (F5 not done, or an abort started), else recorded and kept (nothing resets)."""
    edits = tree_edits(run.here(), run.env)
    if not edits:
        return False
    listed = ''.join(f'  {path}\n' for path in edits)
    if abort or not run.window.done('F5'):
        print(f'Stopped: files in {run.here()} changed outside this run; an undo would reset over them:\n{listed}'
              f'Nothing changed. Move them out of the checkout, then rerun: {run.line()}')
        return True
    run.data['rerun_tree_edits'] = edits
    run.window.save()
    print(f'Files in {run.here()} changed outside this run (kept: nothing resets once F5 is done):\n{listed}', end='')
    return False


def rerun(window: Window, roots: Roots, env: Mapping[str, str]) -> int:
    """A stamp past F1, in order (R2-I6): M1; an open undo resumes; tree edits listed (step 3); a started F5-F7 aborts
    (its listing and typed yes first); else forward."""
    run = Run(window, roots, env)
    begun = run.data.get('undo')
    if (begun and begun.get('finished')) or (not begun and window.done('F9')):
        print(f'This window has ended ({"undone" if begun else "F9 done"}): nothing to rerun.'
              + ('' if begun else f' Its closing text again:\n{f9_text(run)}'))
        return 0
    if _not_quiet(run):
        return 1
    if begun:
        return resume(run)
    started = next((step for step in FORWARD if window.started(step) and not window.done(step)), None)
    abort = started is not None and RERUN[started] == 'abort'
    try:
        if _edits_stop(run, abort):
            return 1
    except StepFailed as failure:
        print(f'Stopped: {failure}. Nothing changed.')
        return 1
    if started is not None and abort:
        undo(run, started)
        return 1
    return forward(run)


def rollback(window: Window, roots: Roots, env: Mapping[str, str], accept: bool) -> int:
    """`--rollback [--accept-loss]`: M1 first; an open undo resumes; before F9 the last started step's undo row; after
    F9 the 'after' row. A fresh row is refused first when `main` moved on (`undo`). Each row lists first, one typed
    yes; `--accept-loss` skips it."""
    run = Run(window, roots, env)
    begun = run.data.get('undo')
    if not any(window.started(step) for step in FORWARD) or (begun and begun.get('finished')):
        print('Nothing to roll back: ' + ('this window is undone already.' if begun else
                                          'the window changed nothing (F2 never started).'))
        return 0
    if _not_quiet(run, '--rollback', *(('--accept-loss',) if accept else ())):
        return 1
    if begun:
        begun['asked'], begun['accept'] = True, accept or begun.get('accept', False)
        return resume(run)
    from_step = 'after' if window.done('F9') else [step for step in FORWARD if window.started(step)][-1]
    return undo(run, from_step, accept, asked=True)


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


def _rerun_line(roots: Roots, stamp: str, *extra: str, rehearse: str | None = None) -> str:
    copy = roots.stamp_folder(stamp) / Path(SELF_PATH).name
    tail = ''.join(f' {flag}' for flag in extra) + (f' --rehearse "{rehearse}"' if rehearse else '')
    return f'python "{copy}" --stamp {stamp} --checkout "{roots.checkout}"{tail}'


def _checkout_roots(args: argparse.Namespace, env: Mapping[str, str]) -> Roots | None:
    checkout = Path(args.checkout) if args.checkout else Path(__file__).resolve().parent.parent
    roots = Roots.from_env(env, checkout)
    if not (roots.checkout / '.git').exists():
        print(f'Refused: {roots.checkout} is not a git checkout. Nothing changed.')
        return None
    return roots


def check(args: argparse.Namespace, env: Mapping[str, str], rehearse: Path | None) -> int:
    """`--check`: F1's list only (no copy, no question, writes nothing); running processes apart, as they may end by
    themselves: exit 0 when only they block, 1 when anything else does."""
    roots = _checkout_roots(args, env)
    child_env = _rehearsal(roots, env, rehearse) if roots is not None else None
    if roots is None or child_env is None:
        return 1
    blockers = preconditions(roots, child_env, rehearse)
    fixes = [blocker.text for blocker in blockers if not blocker.process]
    running = [blocker.text for blocker in blockers if blocker.process]
    print(f'Check: {len(fixes)} problem(s) to fix, {len(running)} running process(es) to close. Nothing changed.')
    if fixes:
        print('To fix:\n' + ''.join(f'  - {text}\n' for text in fixes), end='')
    if running:
        print('Running (close each before the window; some end by themselves):\n'
              + ''.join(f'  - {text}\n' for text in running), end='')
    return 1 if fixes else 0


def _first_run(args: argparse.Namespace, env: Mapping[str, str], rehearse: Path | None) -> int:
    roots = _checkout_roots(args, env)
    child_env = _rehearsal(roots, env, rehearse) if roots is not None else None
    if roots is None or child_env is None:
        return 1
    held = cwd_blockers(roots)
    if held:
        print(f'Refused: {held[0]}. Nothing changed.')
        return 1
    stamp = _new_stamp(roots)
    window = Window.at(roots, stamp)
    window.record['rehearse'] = str(rehearse) if rehearse is not None else None
    target = roots.stamp_folder(stamp) / Path(SELF_PATH).name
    window.mark('F0', 'before', copy=str(target))
    copy = copy_self(roots, stamp)
    window.mark('F0', 'after')
    print(f'Window copy: {copy}')
    print(f'Rerun or roll back from there: {_rerun_line(roots, stamp, rehearse=window.record["rehearse"])} '
          '[--rollback]')
    flag = ['--rehearse', str(rehearse)] if rehearse is not None else []
    return SPAWN([sys.executable, str(copy), '--stamp', stamp, '--checkout', str(roots.checkout), *flag],
                 cwd=copy.parent, env=dict(child_env))


def _stamp_run(args: argparse.Namespace, env: Mapping[str, str], rehearse: Path | None) -> int:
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
    child_env = _rehearsal(roots, env, rehearse)
    if child_env is None:
        return 1
    env, given, ran = child_env, (str(rehearse) if rehearse is not None else None), window.record.get('rehearse')
    if path.is_file() and (_folded(given) if given else None) != (_folded(ran) if ran else None):
        print(f'Refused: this window ran {f"with --rehearse {ran}" if ran else "without --rehearse"}; run it the '
              'same way. Nothing changed:')
        print(f'  {_rerun_line(roots, args.stamp, rehearse=ran)}')
        return 1
    window.record['rehearse'] = given
    if Path(__file__).resolve().parent != roots.stamp_folder(args.stamp).resolve():
        print(f'Refused: a rerun or rollback runs the copy in the stamp folder, not {Path(__file__)}. Nothing '
              'changed. Run:')
        print(f'  {_rerun_line(roots, args.stamp, rehearse=window.record.get("rehearse"))}')
        return 1
    if args.rollback:
        return rollback(window, roots, env, args.accept_loss)
    if window.done('F1'):
        return rerun(window, roots, env)
    window.mark('F1', 'before')
    blockers = preconditions(roots, env, rehearse)
    if blockers:
        print(f'Refused: {len(blockers)} problem(s). Nothing changed. Fix each, then run again:')
        for blocker in blockers:
            print(f'  - {blocker.text}')
        print(f'  {_rerun_line(roots, args.stamp, rehearse=window.record.get("rehearse"))}')
        return 1
    answer = ask_history(roots)
    if answer is None:
        print('Refused: the question needs y or n. Nothing changed. Run again:')
        print(f'  {_rerun_line(roots, args.stamp, rehearse=window.record.get("rehearse"))}')
        return 1
    window.record['answer'] = answer
    window.record['machine'] = recorded_machine(roots.claude)
    window.record['sessions'] = session_titles(roots.checkout)
    window.mark('F1', 'after', answer=answer)
    return forward(Run(window, roots, env))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='The rename window (spec F).')
    parser.add_argument('--stamp', help='the stamp folder to run in (F0 passes it to its copy)')
    parser.add_argument('--checkout', help='the checkout to move (default: the one holding this script)')
    parser.add_argument('--rollback', action='store_true', help="undo this stamp's window")
    parser.add_argument('--accept-loss', action='store_true', help='with --rollback: passed on to migrate (M6)')
    parser.add_argument('--check', action='store_true', help="F1's list only: no copy, no question, writes nothing")
    parser.add_argument('--rehearse', metavar='DIR', help='a rehearsal: every root, record and path under DIR')
    return parser


def main(argv: Sequence[str], env: Mapping[str, str]) -> int:
    args = _parser().parse_args(list(argv))
    if args.accept_loss and not args.rollback:
        print('--accept-loss goes with --rollback.')
        return 2
    if args.check and (args.stamp or args.rollback):
        print('--check goes alone (with --checkout, --rehearse).')
        return 2
    rehearse = Path(os.path.abspath(args.rehearse)) if args.rehearse else None
    refused = dir_refusals(rehearse) if rehearse is not None else []
    if refused:
        print(f'Refused: {"; ".join(refused)}. Nothing changed.')
        return 1
    if args.check:
        return check(args, env, rehearse)
    if args.stamp is None:
        if args.rollback:
            print('--rollback needs --stamp: run it from the stamp folder copy.')
            return 2
        return _first_run(args, env, rehearse)
    return _stamp_run(args, env, rehearse)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:], os.environ))
