"""Migrate's quiet check and tool finders (spec M1, M2b; plan j285 T7).

The check only lists what blocks a migration, it never kills or signals a process. Everything about processes goes
through LIST_PROCESSES (tests replace it with fake `Proc` values). Roots come from the `env` argument only. This
module names no old state: callers pass the folders and the Pi state folder.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from sinterlib.account_window import NAME as ACCOUNT_NAME
from sinterlib.config import config_dir, home_dir
from sinterlib.old_names import OLD_MARKETPLACE, OLD_STATE

LIST_TIMEOUT_SECONDS = 30
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
# Process names that block a migration (spec M1 "process names per OS"): compared case-folded, extension dropped,
# spaces and hyphens removed (`Code - Insiders.exe` -> `codeinsiders`). macOS names a helper `<App> Helper (<kind>)`.
CLAUDE_NAMES = frozenset({'claude'})
VSCODE_NAMES = frozenset({'code', 'codeinsiders'})
ANTIGRAVITY_NAMES = frozenset({'antigravity', 'agy'})
HELPER_PREFIXES = {'VS Code': ('codehelper', 'codeinsidershelper'), 'Antigravity': ('antigravityhelper',)}
CLAUDE_MARKERS = ('@anthropic-ai/claude-code', 'anthropic.claude-code')  # a node-run or extension-hosted Claude Code
# The window's F1 rules (scripts/sinter_window.py CLAUDE_NODE_MARKS, VSCODE_ELECTRON_MARK): M1 blocks all F1 does
NODE_CLAUDE_MARKS = ('claude-code', '@anthropic-ai')  # a `node` process naming either is Claude Code
ELECTRON_VSCODE_MARK = 'visual studio code'  # an `electron` process naming it is VS Code
PI_CLEAR_HINT = ('`sessions.py pi status` ends a run whose runner is gone; `sessions.py pi stop {run}` stops a live one')
PI_ENDED_STATES = ('done', 'failed', 'stopped', 'over-budget')  # sessions_pi_state.ENDED_STATES: kept in step by hand
PI_FOLDER = 'pi'
PI_RUNS_FOLDER = 'runs'
EXTENSION_GLOB = 'anthropic.claude-code-*'  # sinterlib.doctor.EXTENSION_GLOB
VSCODE_PLACES = {
    'win32': ('{LOCALAPPDATA}/Programs/Microsoft VS Code/bin/code.cmd', '{ProgramFiles}/Microsoft VS Code/bin/code.cmd'),
    'darwin': ('/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code',),
    'linux': ('/usr/share/code/bin/code', '/snap/bin/code'),
}  # the extension installer's CODE_PLACES
CLAUDE_PLACES_POSIX = ('/usr/local/bin/claude', '/opt/homebrew/bin/claude')

WINDOWS_LIST = (
    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-CimInstance Win32_Process | ForEach-Object "
    "{ @{ pid = $_.ProcessId; parent = $_.ParentProcessId; name = $_.Name; command = $_.CommandLine } } | "
    "ConvertTo-Json -Compress")  # sessions_strays.WINDOWS_LIST, without ages and handles


@dataclass(frozen=True)
class Proc:
    pid: int
    parent: int
    name: str
    command: str
    cwd: str | None


def _lister_env(path: str) -> dict[str, str]:
    """A fixed PATH and no USERPROFILE/HOME: a lister must not create folders under a confined home."""
    env = {key: value for key, value in os.environ.items() if key.upper() not in ('PATH', 'PSMODULEPATH', 'USERPROFILE',
                                                                                  'HOME')}
    env['PATH'] = path
    return env


def _read_windows() -> list[Proc] | None:
    system = os.path.join(os.environ.get('SystemRoot') or r'C:\Windows', 'System32')
    shell = os.path.join(system, 'WindowsPowerShell', 'v1.0', 'powershell.exe')
    ran = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-Command', WINDOWS_LIST], capture_output=True,
                         encoding='utf-8', errors='replace', timeout=LIST_TIMEOUT_SECONDS, creationflags=NO_WINDOW,
                         env=_lister_env(system))
    if ran.returncode != 0:
        return None
    rows = json.loads(ran.stdout)  # WMI holds no working folder: cwd stays None, the command line still counts
    return [Proc(int(row['pid']), int(row['parent']), row.get('name') or '', row.get('command') or '', None)
            for row in (rows if isinstance(rows, list) else [rows])]


def _ps(columns: str) -> list[str] | None:
    lister = next((path for path in ('/bin/ps', '/usr/bin/ps') if os.path.exists(path)), 'ps')
    ran = subprocess.run([lister, '-A', '-ww', '-o', columns], capture_output=True, encoding='utf-8', errors='replace',
                         timeout=LIST_TIMEOUT_SECONDS, env=_lister_env('/bin:/usr/bin'))
    return ran.stdout.splitlines() if ran.returncode == 0 else None


def _cwds_lsof() -> dict[int, str]:
    """macOS has no /proc: one lsof call lists every process's working folder."""
    ran = subprocess.run(['lsof', '-d', 'cwd', '-Fpn'], capture_output=True, encoding='utf-8', errors='replace',
                         timeout=LIST_TIMEOUT_SECONDS, env=_lister_env('/bin:/usr/bin:/usr/sbin'))
    found: dict[int, str] = {}
    pid = None
    for line in ran.stdout.splitlines():
        if line.startswith('p') and line[1:].isdigit():
            pid = int(line[1:])
        elif line.startswith('n') and pid is not None:
            found[pid] = line[1:]
    return found


def _cwd_of(pid: int, lsof: dict[int, str]) -> str | None:
    try:
        return os.readlink(f'/proc/{pid}/cwd')
    except OSError:
        return lsof.get(pid)


def _read_posix(macos: bool | None = None) -> list[Proc] | None:
    heads = _ps('pid=,ppid=,comm=')
    commands = _ps('pid=,args=')
    if heads is None or commands is None:
        return None
    command_of = {}
    for line in commands:
        pid, _, text = line.strip().partition(' ')
        if pid.isdigit():
            command_of[int(pid)] = text.strip()
    try:
        lsof = _cwds_lsof() if (sys.platform == 'darwin' if macos is None else macos) else {}
    except (OSError, subprocess.SubprocessError):
        lsof = {}
    found = []
    for line in heads:
        parts = line.split(None, 2)
        if len(parts) < 3 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        pid = int(parts[0])
        found.append(Proc(pid, int(parts[1]), PurePosixPath(parts[2].strip()).name, command_of.get(pid, ''),
                          _cwd_of(pid, lsof)))
    return found


def read_processes() -> list[Proc] | None:
    """Every process, or None when the list cannot be read (the check then blocks)."""
    try:
        return _read_windows() if sys.platform == 'win32' else _read_posix()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return None


LIST_PROCESSES: Callable[[], list[Proc] | None] = read_processes


def own_tree(procs: Iterable[Proc], pid: int) -> set[int]:
    """`pid`, its ancestors and every descendant: migrate's own processes (`claude plugin` children included)."""
    procs = list(procs)
    parent_of = {each.pid: each.parent for each in procs}
    children: dict[int, list[int]] = {}
    for each in procs:
        children.setdefault(each.parent, []).append(each.pid)
    found = {pid}
    step = pid
    while parent_of.get(step) in parent_of and parent_of[step] not in found:
        step = parent_of[step]
        found.add(step)
    pending = [pid]
    while pending:
        for child in children.get(pending.pop(), []):
            if child not in found:
                found.add(child)
                pending.append(child)
    return found


def _norm(text: str) -> str:
    return text.replace('\\', '/').casefold()


def _names_folder(text: str, folder: Path | str) -> bool:
    """`text` holds `folder` as a whole path part: `<folder>-other` does not name `<folder>`."""
    wanted = _norm(str(folder)).rstrip('/')
    return bool(wanted) and re.search(re.escape(wanted) + r'(?![\w.-])', _norm(text)) is not None


def _cwd_in(cwd: str | None, folder: Path | str) -> bool:
    if not cwd:
        return False
    here, wanted = _norm(cwd).rstrip('/'), _norm(str(folder)).rstrip('/')
    return here == wanted or here.startswith(wanted + '/')


def _spellings(folder: Path | str) -> list[str]:
    """The folder as given, resolved, and (Windows) in the MSYS `/c/...` form a bash command line uses."""
    found = [str(folder)]
    try:
        found.append(str(Path(folder).resolve()))
    except OSError:
        pass
    if os.name == 'nt':
        found += [f'/{each[0]}/{each[3:]}' for each in map(_norm, list(found)) if re.match(r'[a-z]:/', each)]
    return list(dict.fromkeys(_norm(each) for each in found))


def _names(each: Proc, folder: Path | str) -> bool:
    return any(_names_folder(each.command, spelling) or _cwd_in(each.cwd, spelling) for spelling in _spellings(folder))


def _stem(name: str) -> str:
    base = _norm(name).rsplit('/', 1)[-1]
    base = base.rsplit('.', 1)[0] if base.endswith(('.exe', '.cmd', '.bat')) else base
    return base.replace(' ', '').replace('-', '')


def _first_token(command: str) -> str:
    """argv[0] of a command line: quote-aware, else up to the first space."""
    text = command.strip()
    if text[:1] in ('"', "'"):
        end = text.find(text[0], 1)
        return text[1:end] if end > 0 else text[1:]
    return text.split(None, 1)[0] if text else ''


def _kind_of(stem: str) -> str | None:
    if stem in CLAUDE_NAMES:
        return 'Claude Code'
    if stem in VSCODE_NAMES:
        return 'VS Code'
    if stem in ANTIGRAVITY_NAMES:
        return 'Antigravity'
    for kind, prefixes in HELPER_PREFIXES.items():
        if stem.startswith(prefixes):
            return kind
    return None


def _kind(each: Proc) -> str | None:
    """Which blocking program a process is: by its name, by argv[0] (macOS `ps` shows a version-named binary), or a
    Claude Code package path in its command line (`node .../@anthropic-ai/claude-code/cli.js`)."""
    kind = _kind_of(_stem(each.name)) or _kind_of(_stem(_first_token(each.command)))
    if kind:
        return kind
    text, stem = _norm(each.command), _stem(each.name)
    if any(marker in text for marker in CLAUDE_MARKERS) or (stem == 'node' and any(
            mark in text for mark in NODE_CLAUDE_MARKS)):
        return 'Claude Code'
    return 'VS Code' if stem == 'electron' and ELECTRON_VSCODE_MARK in text else None


def quiet_blockers(procs: list[Proc] | None, own: set[int], folders: list[Path], pi_runs_open: list[str],
                   scope: Path | None = None) -> list[str]:
    """Every blocker as one line; empty = quiet. `procs` None (list unreadable) = one blocker. `scope` (a rehearsal's
    folder, passed by the caller, never read from the environment): only processes whose command or working folder
    names it count (it must be an absolute folder, not a filesystem root: ValueError). Pi runs count whatever the
    scope: the caller passes the runs of the state it checks. An empty list counts as unreadable (a real list holds at
    least the caller)."""
    if scope is not None and (not scope.is_absolute() or scope == Path(scope.anchor)):
        raise ValueError(f'scope must be an absolute folder, not a filesystem root: {scope}')
    runs = [f'a Pi run is open: {run} ({PI_CLEAR_HINT.format(run=run)})' for run in pi_runs_open]
    if not procs:
        return ['cannot read the process list: cannot tell whether Claude Code, VS Code, Antigravity or a state-folder '
                'process runs'] + runs
    found = []
    for each in sorted(procs, key=lambda item: item.pid):
        if each.pid in own or (scope is not None and not _names(each, scope)):
            continue
        kind = _kind(each)
        if kind:
            found.append(f'{kind} runs: pid {each.pid} {each.name}')
            continue
        named = next((folder for folder in folders if _names(each, folder)), None)
        if named is not None:
            found.append(f'a process uses {named}: pid {each.pid} {each.name}')
    return found + runs


def open_pi_runs(local_state: Path) -> list[str]:
    """The caller passes the resolved Pi state (sessions_pi_state.state_dir, which honours the Pi state override)
    as `local_state / 'pi'`: this reads `<local_state>/pi/runs/` and guesses no other place. Returns the run ids whose
    record is not in an ended state. A record is `<run>.json`; liveness there comes from pids, here any unended or
    unreadable record blocks: it may be live (the refusal line says how to clear a dead one)."""
    return open_runs_in(local_state / PI_FOLDER)


def open_runs_in(pi_state: Path) -> list[str]:
    """open_pi_runs for a Pi state folder given whole (an override need not be named `pi`): reads `<pi_state>/runs/`."""
    folder = pi_state / PI_RUNS_FOLDER
    if not folder.is_dir():
        return []
    open_runs = []
    for path in sorted(folder.glob('*.json')):
        try:
            record = json.loads(path.read_text(encoding='utf-8'))
            ended = isinstance(record, dict) and record.get('state') in PI_ENDED_STATES
        except (OSError, ValueError):
            ended = False
        if not ended:
            open_runs.append(path.stem)
    return open_runs


def _windows(windows: bool | None) -> bool:
    return os.name == 'nt' if windows is None else windows


def _env_get(env: Mapping[str, str], key: str, windows: bool) -> str | None:
    """One variable; on Windows the name is case-insensitive (`dict(os.environ)` upper-cases its keys)."""
    if not windows:
        return env.get(key)
    return next((value for name, value in env.items() if name.casefold() == key.casefold()), None)


def _number_key(folder: Path) -> tuple:
    found = re.search(r'claude-code-(\d+(?:\.\d+)*)', folder.name)
    return tuple(int(part) for part in found.group(1).split('.')) if found else ()


def find_claude(env: Mapping[str, str], which: Callable[[str], str | None] = shutil.which,
                windows: bool | None = None) -> Path | None:
    """The `claude` command line: PATH, then the install spots (`~/.local/bin`, the npm and package-manager places,
    VS Code's extension binary, newest first). None = not found."""
    on_path = which('claude')
    if on_path:
        return Path(on_path)
    is_windows = _windows(windows)
    home = home_dir(env)
    exe = 'claude.exe' if is_windows else 'claude'
    spots = [home / '.local' / 'bin' / exe, home / '.claude' / 'local' / exe]
    if is_windows:
        if _env_get(env, 'APPDATA', True):
            spots.append(Path(_env_get(env, 'APPDATA', True)) / 'npm' / 'claude.cmd')
    else:
        spots += [Path(place) for place in CLAUDE_PLACES_POSIX]
    for spot in spots:
        if spot.is_file():
            return spot
    binaries = [folder / 'resources' / 'native-binary' / exe
                for parent in sorted(home.glob('.vscode*')) for folder in sorted((parent / 'extensions').glob(EXTENSION_GLOB))
                if (folder / 'resources' / 'native-binary' / exe).is_file()]
    return max(binaries, key=lambda path: _number_key(path.parents[2])) if binaries else None


def find_editors(env: Mapping[str, str], which: Callable[[str], str | None] = shutil.which,
                 windows: bool | None = None) -> list[tuple[str, Path]]:
    """Editor command lines found: ('vscode', path) from PATH or its install places, ('antigravity', path) from PATH
    (`agy`; no install place is known)."""
    found: list[tuple[str, Path]] = []
    code = which('code')
    if not code:
        key = 'win32' if _windows(windows) else 'darwin' if sys.platform == 'darwin' else 'linux'
        for place in VSCODE_PLACES[key]:
            names = re.findall(r'\{(\w+)\}', place)
            values = {name: _env_get(env, name, _windows(windows)) for name in names}
            if not all(values.values()):
                continue
            path = Path(place.format(**values))
            if path.is_file():
                code = str(path)
                break
    if code:
        found.append(('vscode', Path(code)))
    agy = which('agy')
    if agy:
        found.append(('antigravity', Path(agy)))
    return found


def _json_object(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _holds_old_things(folder: Path) -> bool:
    """The old state folder, the old marketplace registered, or a plugin installed from it."""
    if (folder / OLD_STATE).exists():
        return True
    plugins = folder / 'plugins'
    suffix = '@' + OLD_MARKETPLACE
    if OLD_MARKETPLACE in _json_object(plugins / 'known_marketplaces.json'):
        return True
    installed = _json_object(plugins / 'installed_plugins.json').get('plugins')
    if isinstance(installed, dict) and any(str(key).endswith(suffix) for key in installed):
        return True
    settings = _json_object(folder / 'settings.json')
    enabled = settings.get('enabledPlugins')
    marketplaces = settings.get('extraKnownMarketplaces')
    return (isinstance(enabled, dict) and any(str(key).endswith(suffix) for key in enabled)) or (
        isinstance(marketplaces, dict) and OLD_MARKETPLACE in marketplaces)


def account_dirs(env: Mapping[str, str]) -> list[Path]:
    """`<home>/.claude-<name>` folders (sinterlib/account_window.py) that hold old things; others are not touched."""
    home = home_dir(env)
    if not home.is_dir():
        return []
    prefix = '.claude-'
    return sorted(path for path in home.iterdir() if path.name.startswith(prefix)
                  and ACCOUNT_NAME.fullmatch(path.name[len(prefix):]) and path.is_dir() and _holds_old_things(path))


def claude_dirs(env: Mapping[str, str]) -> list[Path]:
    """Each Claude config folder migrate handles: the main one (CLAUDE_CONFIG_DIR or `~/.claude`), then the accounts."""
    found: list[Path] = []
    seen: set[str] = set()
    for folder in (config_dir(env), *account_dirs(env)):
        key = os.path.normcase(os.path.abspath(folder))
        if key not in seen:
            seen.add(key)
            found.append(folder)
    return found
