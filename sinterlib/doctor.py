"""sinter.py doctor --json (j786 D2): a read-only survey of this machine before any install, for the setup skill.

Runs before any install: never through sinter.py's `_context` (it refuses with no record); exit 0 on an empty or missing
config dir. A missing tool gives null, never a failure. Every outside call (programs, PATH, drives, clock) goes through
`Probes`, so tests start nothing and touch no network."""
import dataclasses
import json
import os
import platform as platform_module
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Mapping

from sinterlib import antigravity, config, doctor_graphify, doctor_memory, location, rehearsal_seam
from sinterlib.config import HOOK_SCRIPT_SUFFIXES, UNMANAGED_SKILLS, posix
from sinterlib import old_install
from sinterlib.old_install import old_record_file, reading, translated_record
from sinterlib.plan import record_path, sha
from sinterlib.git_start import QUIET
from sinterlib.process import GIT_OFF, NO_PROMPT_ENV, Ran, run_bounded, which_outside_start

TOOL_TIMEOUT_S = 10
LS_REMOTE_TIMEOUT_S = 10
# Refusals from the remote itself -> false; anything else (proxy, DNS, timeout) -> unknown.
REMOTE_REFUSED = re.compile(r'not found|authentication failed|could not read username|terminal prompts disabled|'
                            r'permission denied|access denied|returned error: 40[134]\b', re.IGNORECASE)
FOLDER_NAMES = ('dev', 'data', 'github', 'source', 'src', 'repos', 'projects', 'code', 'work')
LINUX_ROOTS = ('/data', '/srv', '/opt')
FOLDER_BUDGET_S = 3.0  # all folder listings together: a roaming home on a network share can be slow
ENTRY_CAP = 1000
REPO_NAME_CAP = 50
EXTENSION_GLOB = 'anthropic.claude-code-*'
SYSTEMS = {'win32': 'windows', 'linux': 'linux', 'darwin': 'macos'}
SURFACE_VARIABLE = 'CLAUDE_CODE_ENTRYPOINT'  # set by Claude Code in its sessions' environment
SURFACES = {'cli': 'CLI', 'vscode': 'VS Code', 'claude-vscode': 'VS Code', 'desktop': 'Desktop Code tab',
            'claude-desktop': 'Desktop Code tab'}
SDK_PREFIX = 'sdk-'  # sdk-ts, sdk-py, sdk-cli: the Agent SDK


def run_tool(args: list[str], env: Mapping[str, str] | None, timeout: float) -> Ran | None:
    """None when the program is missing or did not finish in time (its whole process tree killed)."""
    return run_bounded(args, timeout=timeout, env=env)


def fixed_drives() -> list[Path]:
    """Windows' fixed drives (DRIVE_FIXED = 3): no network share, no removable or optical drive."""
    if sys.platform != 'win32':
        return []
    import ctypes
    kernel = getattr(ctypes, 'windll').kernel32
    mask = kernel.GetLogicalDrives()
    roots = [f'{chr(ord("A") + index)}:\\' for index in range(26) if mask >> index & 1]
    return [Path(root) for root in roots if kernel.GetDriveTypeW(root) == 3]


@dataclasses.dataclass
class Probes:
    env: Mapping[str, str]
    home: Path
    platform: str = sys.platform
    run: Callable[[list[str], Mapping[str, str] | None, float], Ran | None] = run_tool
    which: Callable[[str], str | None] = which_outside_start
    drives: Callable[[], list[Path]] = fixed_drives
    clock: Callable[[], float] = time.monotonic
    python: tuple[str, str] = (platform_module.python_version(), posix(sys.executable))
    os_detail: str = platform_module.platform()
    linux_roots: tuple = tuple(Path(root) for root in LINUX_ROOTS)
    cwd: Callable[[], Path] = Path.cwd  # the working project, for the memory key
    network: Callable[[Path], bool | None] = location.network_mount  # Sinter folder on a network mount? (spec Clone location)
    temp_roots: tuple[str, ...] | None = None  # None = the platform's default temporary roots
    exists: Callable[[str], bool] = os.path.lexists  # location's `.git` probe
    realpath: Callable[[str], str] = os.path.realpath  # location's symlink resolve


def default_probes(env: Mapping[str, str]) -> Probes:
    home = config.home_dir(env)
    stage = rehearsal_seam.stage_root(env, home)
    if stage is None:
        return Probes(env=env, home=home)
    return Probes(env=env, home=home, drives=lambda: rehearsal_seam.fake_drives(stage))


def _first_line(text: str) -> str:
    return text.strip().splitlines()[0].strip() if text.strip() else ''


def _version(probes: Probes, args: list[str]) -> str | None:
    """First word of the first line: `2.0.30 (Claude Code)` -> 2.0.30."""
    ran = probes.run(args, None, TOOL_TIMEOUT_S)
    if ran is None or ran.code != 0 or not _first_line(ran.out):
        return None
    return _first_line(ran.out).split()[0]


def _git(probes: Probes) -> dict:
    ran = probes.run(['git', '--version'], None, TOOL_TIMEOUT_S)
    if ran is None or ran.code != 0:
        return {'present': False, 'version': None}
    words = _first_line(ran.out).split()  # git version 2.47.1.windows.1
    return {'present': True, 'version': words[2] if len(words) > 2 else _first_line(ran.out) or None}


def _number_key(folder: Path) -> tuple:
    """anthropic.claude-code-2.0.30-win32-x64 -> (2, 0, 30): numbers, so 2.0.30 is newer than 2.0.9."""
    found = re.search(r'claude-code-(\d+(?:\.\d+)*)', folder.name)
    return tuple(int(part) for part in found.group(1).split('.')) if found else ()


def _extension_binaries(probes: Probes) -> list[Path]:
    """VS Code extension binaries, newest first, under every ~/.vscode* (-server, -insiders); Windows too."""
    parents = [folder / 'extensions' for folder in sorted(probes.home.glob('.vscode*'))]
    binary = 'claude.exe' if probes.platform == 'win32' else 'claude'
    found = []
    for parent in parents:
        for folder in parent.glob(EXTENSION_GLOB) if parent.is_dir() else []:
            path = folder / 'resources' / 'native-binary' / binary
            if path.is_file():
                found.append(path)
    return sorted(found, key=lambda path: _number_key(path.parents[2]), reverse=True)


def _claude(probes: Probes) -> dict:
    on_path = probes.which('claude')
    if on_path:
        return {'present': True, 'path': posix(on_path), 'source': 'path',
                'version': _version(probes, [on_path, '--version'])}
    # The native install's place, often off a headless host's PATH (j48 spec 8).
    local_bin = probes.home / '.local' / 'bin' / ('claude.exe' if probes.platform == 'win32' else 'claude')
    if local_bin.is_file():
        return {'present': True, 'path': posix(local_bin), 'source': 'local-bin',
                'version': _version(probes, [str(local_bin), '--version'])}
    binaries = _extension_binaries(probes)
    if not binaries:
        return {'present': False, 'path': None, 'source': None, 'version': None}
    newest = binaries[0]
    folder_version = '.'.join(str(part) for part in _number_key(newest.parents[2])) or None
    return {'present': True, 'path': posix(newest), 'source': 'vscode-extension',
            'version': _version(probes, [str(newest), '--version']) or folder_version}


def _code(probes: Probes) -> dict:
    path = probes.which('code')
    return {'present': bool(path), 'path': posix(path) if path else None}


def _surface(probes: Probes) -> dict:
    """Which Claude surface runs doctor (j387 5b): the entrypoint as-is, plus a plain name."""
    value = probes.env.get(SURFACE_VARIABLE) or None
    if value is None:
        return {'entrypoint': None, 'name': 'not in a Claude session'}
    name = SURFACES.get(value) or ('Agent SDK' if value.startswith(SDK_PREFIX) else f'unknown ({value})')
    return {'entrypoint': value, 'name': name}


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None


def _marketplace_policy():
    """The managed `strictKnownMarketplaces`: managed-settings.json, then its drop-ins in order; the last wins."""
    found = None
    for folder in config.managed_folders():
        for path in config.managed_files(folder):
            data = _read_json(path)
            if isinstance(data, dict) and 'strictKnownMarketplaces' in data:
                found = data['strictKnownMarketplaces']
    return found


def _remote_reachable(probes: Probes, sinter: Path) -> bool | str:
    env = {**probes.env, **NO_PROMPT_ENV}
    ran = probes.run(['git', '-C', str(sinter), '-c', 'credential.interactive=false', 'ls-remote', 'origin', 'HEAD'],
                     env, LS_REMOTE_TIMEOUT_S)
    if ran is None:
        return 'unknown'
    if ran.code == 0:
        return True
    return False if REMOTE_REFUSED.search(ran.err) else 'unknown'


def _sinter(probes: Probes, sinter: Path, claude: Path) -> dict:
    """A clone (.git, a folder or a worktree's file): version `<sha> <date>` from git; a zip: VERSION's first line.
    Plus where it sits: `location` (codes with levels, one network probe) and the default folder to offer."""
    return {**_sinter_version(probes, sinter),
            'location': location.report(sinter, probes.env, probes.home, claude, probes),
            'default_folder': posix(location.default_folder(probes.home))}


def _sinter_version(probes: Probes, sinter: Path) -> dict:
    """A clone (.git, a folder or a worktree's file): version `<sha> <date>` from git; a zip: VERSION's first line."""
    if (sinter / '.git').exists():
        log = probes.run(['git', '-C', str(sinter), *GIT_OFF, 'log', '-1', '--format=%H %cs'],
                         {**probes.env, **QUIET}, TOOL_TIMEOUT_S)
        remote = probes.run(['git', '-C', str(sinter), 'remote', 'get-url', 'origin'], None, TOOL_TIMEOUT_S)
        version = _first_line(log.out) if log is not None and log.code == 0 else ''
        url = _first_line(remote.out) if remote is not None and remote.code == 0 else ''
        return {'folder': posix(sinter), 'kind': 'clone', 'version': version or None, 'remote': url or None,
                'remote_reachable': _remote_reachable(probes, sinter) if url else 'unknown'}
    try:
        version = _first_line((sinter / 'VERSION').read_text(encoding='utf-8-sig'))
    except OSError:
        version = ''
    return {'folder': posix(sinter), 'kind': 'zip', 'version': version or None, 'remote': None,
            'remote_reachable': 'unknown'}


def _record(claude: Path) -> dict:
    """The record, tolerantly; an unmigrated old install's translated (spec R4, I-6)."""
    old = old_record_file(claude)
    data = _read_json(old or record_path(claude))
    return (translated_record(data) if old else data) if isinstance(data, dict) else {}


def _plugin_names(claude: Path) -> list | None:
    data = _read_json(claude / 'plugins' / 'installed_plugins.json')
    plugins = data.get('plugins') if isinstance(data, dict) else None
    return sorted(plugins) if isinstance(plugins, dict) else None


def _unrecorded(claude: Path, record: dict) -> dict:
    """Skills, agents and hooks here with no file in the install record; keep-local ones left out, as status does."""
    raw = record.get('files')
    files: dict = raw if isinstance(raw, dict) else {}
    kept = [str(path).rstrip('/') for path in record.get('keep_local') or []]

    def known(rel: str) -> bool:
        return rel in files or any(path.startswith(rel + '/') for path in files) or \
            any(rel == path or rel.startswith(path + '/') for path in kept)

    def listed(folder: str) -> list[Path]:
        try:
            return sorted((claude / folder).iterdir())
        except OSError:
            return []

    return {'skills': sum(1 for path in listed('skills') if path.is_dir() and path.name not in UNMANAGED_SKILLS
                          and not known(f'skills/{path.name}')),
            'agents': sum(1 for path in listed('agents') if path.is_file() and path.suffix == '.md'
                          and not known(f'agents/{path.name}')),
            'hooks': sum(1 for path in listed('hooks') if path.is_file() and path.suffix in HOOK_SCRIPT_SUFFIXES
                         and not known(f'hooks/{path.name}'))}


def _config_problem(env) -> dict:
    """j462: a relative CLAUDE_CONFIG_DIR is a finding here; install refuses it."""
    try:
        config.require_absolute_config(env)
    except config.Refusal as error:
        return {'claude_config_problem': str(error)}
    return {}


def _claude_dir(claude: Path, record: dict) -> dict:
    return {'path': posix(claude), 'exists': claude.is_dir(), 'settings_json': (claude / 'settings.json').is_file(),
            'record_machine': record.get('machine') or None, 'plugins': _plugin_names(claude),
            'unrecorded': _unrecorded(claude, record)}


def _recorded_root(probes: Probes, sinter: Path, claude: Path, record: dict) -> Path | None:
    """The record's root (install --root); else the folder the last install used; else the recorded machine list's
    root (records from before j104); {home} and {claude} expanded."""
    root = record.get('root') or record.get('projects_folder')
    machine = record.get('machine')
    if not root and isinstance(machine, str) and machine:
        listed = (reading(claude / 'sinter' / 'machine.json') if machine == 'local'  # an old install's: its old folder
                  else sinter / 'machines' / f'{machine}.json')
        data = _read_json(listed)
        root = data.get('root') if isinstance(data, dict) else None
    if not isinstance(root, str) or not root:
        return None
    return Path(config.expand(root, {'home': posix(probes.home), 'claude': posix(claude)}))


class _Budget:
    def __init__(self, clock: Callable[[], float]):
        self.clock, self.start = clock, clock()

    def over(self) -> bool:
        return self.clock() - self.start > FOLDER_BUDGET_S

    def remaining(self) -> float:
        return max(0.0, FOLDER_BUDGET_S - (self.clock() - self.start))


def _named_children(folder: Path, budget: _Budget) -> list[Path]:
    """Lazy listing, budget checked per entry: a home on a slow share is never read whole."""
    found: list[Path] = []
    if budget.over():
        return found
    try:
        with os.scandir(folder) as listing:
            for child in listing:
                if budget.over():
                    break
                if child.name.lower() in FOLDER_NAMES and child.is_dir():
                    found.append(folder / child.name)
    except OSError:
        pass
    return sorted(found)


def _same_path(left: Path, right: Path) -> bool:
    return os.path.normcase(os.path.abspath(left)) == os.path.normcase(os.path.abspath(right))


def _is_candidate_parent(parent: Path, probes: Probes) -> bool:
    return parent != Path(parent.anchor) and not _same_path(parent, probes.home)


def _session_folder(probes: Probes, sinter: Path) -> Path | None:
    """The working folder when it is a repo other than the Sinter folder; None when unreadable."""
    try:
        cwd = probes.cwd()
        if _same_path(cwd, sinter) or not (cwd / '.git').exists():
            return None
    except (OSError, ValueError):
        return None
    return cwd


def _candidates(probes: Probes, sinter: Path, claude: Path, record: dict, budget: _Budget) -> list[tuple[Path, str]]:
    """Strongest first, so the budget reaches them: the recorded root, the Sinter folder's parent, the session
    folder's parent, then the names."""
    found: list[tuple[Path, str]] = []
    root = _recorded_root(probes, sinter, claude, record)
    if root is not None:
        found.append((root, 'the recorded root'))
    parent = sinter.parent
    if _is_candidate_parent(parent, probes):
        found.append((parent, "the Sinter folder's parent"))
    session = _session_folder(probes, sinter)
    if session is not None and _is_candidate_parent(session.parent, probes):
        found.append((session.parent, "the session folder's parent"))
    found += [(path, 'in home') for path in _named_children(probes.home, budget)]
    if probes.platform == 'win32':
        for drive in probes.drives():
            found += [(path, 'at a drive root') for path in _named_children(drive, budget)]
    elif probes.platform.startswith('linux'):
        found += [(Path(root), 'a shared Linux folder') for root in probes.linux_roots]
    return found


def _survey_folder(path: Path, why: str, budget: _Budget, sinter: Path) -> dict:
    """One listing; each child costs a stat for its `.git`. Past ENTRY_CAP entries: `1000+`, repos among those
    seen. The Sinter folder itself is no entry: it is not the user's project."""
    out: dict[str, Any] = {'path': posix(path), 'why': why, 'repos': None, 'entries': None, 'empty': None,
                           'partial': True, 'error': None}
    entries, repos, partial = 0, [], False
    try:
        with os.scandir(path) as listing:  # lazy: Path.iterdir reads every name first, a huge folder spent the budget
            for child in listing:
                if budget.over():
                    partial = True
                    break
                if _same_path(Path(child.path), sinter):
                    continue
                entries += 1
                if entries > ENTRY_CAP:
                    break
                if os.path.exists(os.path.join(child.path, '.git')):
                    repos.append(child.name)
    except OSError as error:
        out.update(partial=False, error=str(error))
        return out
    out.update(repos={'count': len(repos), 'names': sorted(repos)[:REPO_NAME_CAP]},
               entries=f'{ENTRY_CAP}+' if entries > ENTRY_CAP else entries, empty=entries == 0, partial=partial)
    return out


def _within(work: Callable[[], Any], seconds: float) -> tuple[bool, Any]:
    """work() in a daemon thread, waited on `seconds`: isdir and scandir on a dead NFS or autofs mount have no
    timeout of their own. (False, None) when it did not finish; the thread is left to end with the process."""
    outcome: list = []

    def run():
        try:
            outcome.append((True, work()))
        except BaseException as error:  # re-raised in the caller's thread, as a direct call would
            outcome.append((False, error))

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(seconds)
    if not outcome:
        return False, None
    finished, value = outcome[0]
    if not finished:
        raise value
    return True, value


def _folders(probes: Probes, sinter: Path, claude: Path, record: dict) -> list[dict]:
    budget = _Budget(probes.clock)
    merged: dict[str, tuple[Path, list[str]]] = {}
    for path, why in _candidates(probes, sinter, claude, record, budget):
        key = os.path.normcase(os.path.abspath(path))  # text only: no filesystem call outside the budget
        if key not in merged:
            merged[key] = (path, [why])
        elif why not in merged[key][1]:
            merged[key][1].append(why)
    out = []
    for path, whys in merged.values():
        why = '; '.join(whys)
        unreached = {'path': posix(path), 'why': why, 'repos': None, 'entries': None, 'empty': None,
                     'partial': True, 'error': None}
        if budget.over():  # not reached: even is_dir can hang on a dead share
            out.append(unreached)
            continue
        finished, surveyed = _within(
            lambda path=path, why=why: _survey_folder(path, why, budget, sinter) if os.path.isdir(path) else None,
            budget.remaining())
        if not finished:  # hung past the budget: the loop goes on
            out.append(unreached)
        elif surveyed is not None:
            out.append(surveyed)
    return out


def _antigravity(probes: Probes) -> dict:
    """The Antigravity install, read only. The record is read tolerantly (bad JSON -> None, never a Refusal)."""
    root, gemini = config.harness_dirs(probes.env, config.ANTIGRAVITY)
    root = old_install.plugin_root(root, gemini)  # an old install's plugin: under its old name
    record = _record(gemini)
    files = record.get('files') if isinstance(record.get('files'), dict) else {}

    def differs(rel: str, digest) -> bool:
        try:
            return sha((root / rel).read_bytes()) != digest
        except (OSError, ValueError):  # ValueError: a NUL in a recorded path
            return True

    try:
        rules_bytes = (root / antigravity.RULES).stat().st_size if (root / antigravity.RULES).is_file() else None
    except OSError:
        rules_bytes = None
    return {'config_dir': {'path': posix(gemini / 'config'), 'exists': (gemini / 'config').is_dir()},
            'agy': probes.which('agy') or None,
            'record': {'machine': record.get('machine'), 'commit': record.get('commit')} if record else None,
            'plugin': 'installed' if (root / antigravity.PLUGIN).is_file() else 'missing',
            'plugin_differing': sum(1 for rel, digest in files.items() if differs(rel, digest)),
            'rules_bytes': rules_bytes, 'rules_limit': antigravity.RULES_LIMIT_BYTES,
            'guard': 'configured, unverified live' if (root / antigravity.HOOKS).is_file() else None}


def survey(sinter: Path, probes: Probes) -> dict:
    claude = config.config_dir(probes.env)
    record = _record(claude)
    system = SYSTEMS.get(probes.platform, 'linux' if probes.platform.startswith('linux') else probes.platform)
    found = [old_install.find(probes.env, harness) for harness in config.SWEPT_HARNESSES]  # the one rule (I-6, rev 4.2 I-1)
    old = list(dict.fromkeys(line for each in found if each is not None for line in each.lines()))
    return {
        **({'old_install': '; '.join(old)} if old else {}),  # first key: JSON is the only output
        'os': {'system': system, 'detail': probes.os_detail},
        'python': {'version': probes.python[0], 'command': probes.python[1]},
        'git': _git(probes),
        'claude': _claude(probes),
        'code': _code(probes),
        'surface': _surface(probes),
        'sandbox': config.sandbox_source(probes.env),
        **_config_problem(probes.env),
        'marketplace_policy': _marketplace_policy(),
        'sinter': _sinter(probes, sinter, claude),
        'claude_dir': _claude_dir(claude, record),
        'folders': _folders(probes, sinter, claude, record),
        'memory': doctor_memory.memory_state(probes, claude),
        'graphify_footprint': doctor_graphify.footprint(claude, probes.cwd),
        'antigravity': _antigravity(probes),
    }
