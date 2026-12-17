"""Migrate's plan side (spec M1, M2, M3 sources, M7 refusals; rehearsal guards R2-C1, R3 M-1..M-4): what
`migrate --apply` would do and every refusal it meets before its first write. Writes only `<stamp>/plan.txt`.

Roots come from the `env` argument only; the rehearsal guard's real roots come from the OS (REAL_HOME), never `env`
nor Path.home() (a rehearsal points USERPROFILE and HOME under DIR). Outside calls go through module seams
(RUN_SESSIONS, REAL_HOME, FREE_DISK, FIND_CLAUDE, INSTALL_PREDICTED, INSTALL_REFUSALS, PLATFORM): tests replace them."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from sinterlib import config, migrate_plugins, migrate_quiet
from sinterlib.config import config_dir, home_dir
from sinterlib.old_install import old_record_file
from sinterlib.migrate_store import (
    CLI_VOLATILE, COPY_SKIPPED, END_FILE, INSTALLED_FILE, RECORD_FILE, SAVED_DIR, SAVED_FILE, Record, SavedSources,
    bulk_in, not_copied_in, stamp_folders, write_atomic)
from sinterlib.old_names import (
    MIGRATED_MARK, MIGRATION_DIR, NEW_AG_PLUGIN, NEW_BEFORE_FIELD, NEW_ENV_PREFIX, NEW_HANDOFF_ALLOW, NEW_INSTALLER,
    NEW_MARKETPLACE, NEW_RECORD_KEY, NEW_SESSION_PREFIX, NEW_STATE, OLD_AG_PLUGIN, OLD_BEFORE_FIELD, OLD_ENV_PREFIX,
    OLD_HANDOFF_ALLOW, OLD_MARKETPLACE, OLD_RECORD_KEY, OLD_SESSION_PREFIX, OLD_STATE)

STEPS = ('state', 'record', 'settings', 'plugins', 'antigravity', 'names', 'end')  # M4.2-M4.8 in order; no notice step
DISK_MARGIN = 512 * 1024 * 1024  # M2f: free disk must cover copy + saved set + this
REHEARSAL_LINE = 'REHEARSAL: every root under {dir}'  # printed first by every verb run with --rehearse
NOTHING_OLD = 'nothing old: no old install and no unfinished migration here; nothing to do'  # M7 no-op
PLAN_FILE = 'plan.txt'
ROLLBACK_FILE = 'rollback.json'  # T10 writes it; a truthy `finished` closes its stamp (no half run any more)
USED_STAMP_FILES = (RECORD_FILE, SAVED_FILE, ROLLBACK_FILE)  # any present = a used stamp: a new one needed (I-8)
STAMP_FORMAT = '%Y%m%d-%H%M%S'  # the window's stamp, UTC
STAMP_TEXT = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')  # a folder name: letter or digit first, no separator
DEVICE_NAMES = re.compile(r'(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(\..*)?', re.IGNORECASE)  # Windows devices, any ext
ROOT_VARIABLES = ('CLAUDE_CONFIG_DIR', 'HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'VSCODE_APPDATA')  # under DIR
XDG_CONFIG = 'XDG_CONFIG_HOME'  # Linux: VS Code's folder when set (a rehearsal root then)
REHEARSE_EMPTY = 'migrate: --rehearse needs a folder; nothing done'  # given empty (unset shell variable): every mode
PI_STATE_SETTING = 'PI_STATE'  # <prefix>PI_STATE: the Pi state override (sessions_pi_state.state_dir)
PI_FOLDER = 'pi'
NEW_TESTS_ALLOWED = ('tests',)  # <claude>/<new state>/ may already hold these (test records written since the pull)
SESSIONS_SCRIPT = ('skills', 'sessions', 'skill', 'sessions.py')
NAMES_VERB = 'rename-names'
NAMES_TIMEOUT_SECONDS = 600
NAMES_EXITS = {2: 'refused before any write', 3: 'failed during apply'}  # the verb's exit codes (T4)
VSCODE_FLAVOURS = ('Code', 'Code - Insiders')
PROFILE_FOLDER_ID = '5E6C858F-0E22-4760-9AFE-EA3317B67173'  # Windows FOLDERID_Profile


# --- seams ---

def _run_sessions(args: list[str], env: Mapping[str, str]) -> tuple[int, str]:
    """The sessions skill's script under this Python. The child gets exactly `env`, never os.environ (R3 M-3)."""
    try:
        ran = subprocess.run([sys.executable, *args], env=dict(env), capture_output=True, text=True, encoding='utf-8',
                             errors='replace', timeout=NAMES_TIMEOUT_SECONDS, creationflags=migrate_quiet.NO_WINDOW)
    except subprocess.TimeoutExpired:
        return -1, f'no answer within {NAMES_TIMEOUT_SECONDS} seconds'
    return ran.returncode, ran.stdout if ran.stdout.strip() else ran.stderr


def _real_home() -> Path:
    """The account's home from the OS, never the env (copy of the window's): Path.home() only when the OS cannot say."""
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


def _free_disk(path: Path) -> tuple[str, int]:
    """(volume, free bytes) of the volume that holds `path`: its nearest existing parent's (st_dev names it)."""
    while not path.exists() and path.parent != path:
        path = path.parent
    return str(path.stat().st_dev), shutil.disk_usage(path).free


def _install_predicted(env: Mapping[str, str], checkout: Path) -> list[Path]:
    from sinterlib import migrate_view  # imports migrate, which imports this module: loaded when called
    return migrate_view.predicted_writes(env, checkout)


def _install_refusals(env: Mapping[str, str], checkout: Path) -> list[str]:
    from sinterlib import migrate_view  # T13b: install's view, refusals (M2a)
    return migrate_view.install_refusals(env, checkout)


RUN_SESSIONS: Callable[[list[str], Mapping[str, str]], tuple[int, str]] = _run_sessions
REAL_HOME: Callable[[], Path] = _real_home
FREE_DISK: Callable[[Path], tuple[str, int]] = _free_disk
PLATFORM = sys.platform  # vscode_base and _under follow it; tests name another OS
FIND_CLAUDE: Callable[[Mapping[str, str]], Path | None] = migrate_quiet.find_claude
INSTALL_PREDICTED: Callable[[Mapping[str, str], Path], list[Path]] = _install_predicted  # M3 I-11
INSTALL_REFUSALS: Callable[[Mapping[str, str], Path], list[str]] = _install_refusals  # M2a


# --- data ---

@dataclass(frozen=True)
class StateFolder:
    kind: str  # migrate_store.BULK_PATHS key: claude, gemini, local
    old: Path
    new: Path


@dataclass(frozen=True)
class RecordRoots:
    root: str  # "" when missing
    projects_folder: str  # "" when missing: refused, never the verb's default folder (R3 M-1)


@dataclass
class NamesResult:
    """One database from `rename-names --json` (migrate's own copy: the skill module is never imported)."""
    db: Path
    counts: dict[str, int]
    renamed: list[tuple[str, str]]
    skipped: list[str]
    error: str | None = None

    @property
    def matches(self) -> bool:
        return any(self.counts.values())


class Refused(Exception):
    def __init__(self, lines: list[str]) -> None:
        super().__init__('; '.join(lines))
        self.lines = list(lines)


@dataclass
class Plan:
    lines: list[str]
    refusals: list[str]
    stamp_dir: Path
    states: list[StateFolder] = field(default_factory=list)
    names: list[NamesResult] = field(default_factory=list)
    sources: SavedSources = field(default_factory=SavedSources)
    harnesses: list[str] = field(default_factory=list)
    early: bool = False  # refused before the plan was built (rehearsal, half run, stamp): no plan.txt
    nothing_old: bool = False  # no-op: no plan.txt, no stamp folder
    outside_dir: bool = False  # a rehearsal write-set refusal: nothing written, plan.txt included


# --- roots ---

def _key(path: Path | str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _dedupe(paths: Iterable[Path]) -> list[Path]:
    found: dict[str, Path] = {}
    for path in paths:
        found.setdefault(_key(path), path)
    return list(found.values())


def _env_value(env: Mapping[str, str], name: str) -> str | None:
    """One variable; Windows names are case-insensitive (a plain dict may hold another case)."""
    if name in env:
        return env[name] or None
    if os.name == 'nt':
        return next((value for key, value in env.items() if key.upper() == name.upper() and value), None)
    return None


def local_root(env: Mapping[str, str]) -> Path:
    value = env.get('LOCALAPPDATA') if os.name == 'nt' else None
    return Path(value) if value else home_dir(env) / '.local' / 'state'


def gemini_root(env: Mapping[str, str]) -> Path:
    return home_dir(env) / '.gemini'


def antigravity_pairs(env: Mapping[str, str]) -> list[tuple[Path, Path]]:
    """(old, new): the Antigravity plugin folder, then its plugin_data folder (M4.6)."""
    gemini = gemini_root(env)
    return [(gemini / 'config' / 'plugins' / OLD_AG_PLUGIN, gemini / 'config' / 'plugins' / NEW_AG_PLUGIN),
            (gemini / 'antigravity' / 'plugin_data' / OLD_AG_PLUGIN,
             gemini / 'antigravity' / 'plugin_data' / NEW_AG_PLUGIN)]


def claude_parents(env: Mapping[str, str]) -> list[Path]:
    """Every <claude> parent the state resolver is called with (carry 3): the config folder, `~/.claude` even when
    CLAUDE_CONFIG_DIR points elsewhere, each account folder holding old things."""
    return _dedupe([config_dir(env), home_dir(env) / '.claude', *migrate_quiet.account_dirs(env)])


def _record_parents(env: Mapping[str, str]) -> list[tuple[str, Path]]:
    return [*(('claude', parent) for parent in claude_parents(env)), ('gemini', gemini_root(env))]


def state_folders(env: Mapping[str, str]) -> list[StateFolder]:
    """Each old state folder present, with its new place: claude parents, then ~/.gemini, then the local root."""
    parents = [*_record_parents(env), ('local', local_root(env))]
    return [StateFolder(kind, parent / OLD_STATE, parent / NEW_STATE) for kind, parent in parents
            if (parent / OLD_STATE).is_dir()]


def _resolved_state(parent: Path) -> Path:
    """sessions_state.state_dir: the new folder once it holds the record or the marker, else the old while it exists."""
    new = parent / NEW_STATE
    if (new / INSTALLED_FILE).is_file() or (new / MIGRATED_MARK).exists():
        return new
    return parent / OLD_STATE if (parent / OLD_STATE).is_dir() else new


def pi_state(env: Mapping[str, str]) -> Path:
    """The Pi state folder (carry 6): the override under either prefix, else the resolved local state's pi folder."""
    for prefix in (NEW_ENV_PREFIX, OLD_ENV_PREFIX):
        value = _env_value(env, prefix + PI_STATE_SETTING)
        if value:
            return Path(value)
    return _resolved_state(local_root(env)) / PI_FOLDER


def _json_object(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _text(value) -> str:
    return value if isinstance(value, str) else ''


def old_record_roots(claude: Path, gemini: Path | None = None) -> RecordRoots | None:
    """`root` and `projects_folder` of the first record present: the old folder's, else the new one's (R3 I-1: after
    a clean removed the old folder); `<claude>` first, then `gemini` (an Antigravity-only machine). None = none."""
    for parent in (claude, *([gemini] if gemini is not None else [])):
        for state in (OLD_STATE, NEW_STATE):
            path = parent / state / INSTALLED_FILE
            if path.is_file():
                data = _json_object(path) or {}
                return RecordRoots(_text(data.get('root')), _text(data.get('projects_folder')))
    return None


def record_roots(env: Mapping[str, str]) -> RecordRoots | None:
    """The record bounding the names step: one helper for the rehearsal guard and the verb (they see one folder)."""
    return old_record_roots(config_dir(env), gemini_root(env))


def _record_places(env: Mapping[str, str]) -> str:
    return f'{config_dir(env)} or {gemini_root(env)}'


# --- old install, half runs, stamps (M7, I-6, I-8) ---

def _rolled_back(stamp_dir: Path) -> bool:
    return bool((_json_object(stamp_dir / ROLLBACK_FILE) or {}).get('finished'))


def half_runs(env: Mapping[str, str]) -> list[Path]:
    """Stamp folders whose record lacks the end mark or whose rollback is open (R2-I5); rollback not finished."""
    return [stamp for stamp in stamp_folders(config_dir(env) / MIGRATION_DIR) if not _rolled_back(stamp)
            and (Record(stamp).half_run() or (stamp / ROLLBACK_FILE).exists())]


def half_run_line(stamp_dir: Path) -> str:
    what = 'a rollback' if (stamp_dir / ROLLBACK_FILE).exists() else 'a migration'
    return f'{stamp_dir}: {what} stopped half way: run `migrate --rollback {stamp_dir.name}`, then start over'


def old_install(env: Mapping[str, str]) -> list[str]:
    """One line per old install (an old record with no translated record and no marker in its new folder) and per
    half run. Empty = nothing old. The installer reads the same two parts through old_install.find (I-6)."""
    lines = []
    for _, parent in _record_parents(env):
        record = old_record_file(parent)  # the one rule (rev 4.2 I-1): the installer reads through it too
        if record is not None:
            lines.append(f'{record}: an old install, not migrated')
    return lines + [half_run_line(stamp) for stamp in half_runs(env)]


def recorded_harnesses(env: Mapping[str, str]) -> list[str]:
    found: list[str] = []
    for kind, parent in _record_parents(env):
        data = _json_object(parent / OLD_STATE / INSTALLED_FILE)
        if data is not None:
            harness = _text(data.get('harness')) or (config.ANTIGRAVITY if kind == 'gemini' else config.CLAUDE)
            if harness not in found:
                found.append(harness)
    return found


def new_stamp() -> str:
    return datetime.now(timezone.utc).strftime(STAMP_FORMAT)


def stamp_refusals(stamp: str, stamp_dir: Path) -> list[str]:
    """Text Windows keeps as typed (a trailing dot is dropped: `x.` = `x`; device names are no folders), then unused."""
    if not STAMP_TEXT.fullmatch(stamp) or stamp.endswith('.') or DEVICE_NAMES.fullmatch(stamp):
        return [f'stamp {stamp!r}: a letter or digit first, then letters, digits, dot, dash and underscore; '
                f'no dot last, no device name (CON, NUL, COM1...): run again with --stamp {new_stamp()}']
    used = [name for name in USED_STAMP_FILES if (stamp_dir / name).exists()]
    if used:
        return [f'stamp {stamp} is used ({", ".join(used)} in {stamp_dir}): run again with a new stamp, '
                f'--stamp {new_stamp()}']
    return []


# --- rehearsal guards (R2-C1, R3 M-1, M-2) ---

def _case_key(text: str) -> str:
    """Windows and macOS volumes ignore case by default (NTFS; APFS, HFS+); Linux keeps it."""
    if PLATFORM == 'darwin':
        return text.casefold()
    return os.path.normcase(text) if PLATFORM == 'win32' else text


def _within(path: Path | str, folder: Path | str) -> bool:
    """`path` is `folder` or below it, as written (no link followed)."""
    inner, outer = _case_key(os.path.abspath(path)), _case_key(os.path.abspath(folder))
    return inner == outer or inner.startswith(outer.rstrip('\\/') + os.sep)


def _under(path: Path | str, folder: Path) -> bool:
    return _within(Path(path).resolve(), folder)


def real_roots() -> list[Path]:
    """The real home, its `.claude`, and its record's projects folder when readable: from the process, never env."""
    home = REAL_HOME()
    roots = [home, home / '.claude']
    record = old_record_roots(home / '.claude', home / '.gemini')
    if record is not None and record.projects_folder:
        roots.append(Path(record.projects_folder))
    return roots


def rehearse_refusals(env: Mapping[str, str], checkout: Path, record: RecordRoots | None, rehearse: Path,
                      real_roots: list[Path]) -> list[str]:
    """Every root migrate reads or writes must sit under DIR, and DIR must hold no real root. Runs before M1 and
    before the names verb (the only database opener)."""
    folder = rehearse.resolve()
    refusals = []
    if len(folder.parts) < 2:
        refusals.append(f'rehearsal: {folder} is a filesystem root: name a folder made for the rehearsal')
    refusals += [f'rehearsal: {folder} holds the real {real}: name a folder made for the rehearsal'
                 for real in real_roots if _under(real, folder)]
    roots = [(name, Path(env[name])) for name in ROOT_VARIABLES if env.get(name)]
    if PLATFORM.startswith('linux') and env.get(XDG_CONFIG):
        roots.append((XDG_CONFIG, Path(env[XDG_CONFIG])))
    roots += [('config folder', config_dir(env)), ('home', home_dir(env)), ('local state root', local_root(env))]
    roots += [('account folder', path) for path in migrate_quiet.account_dirs(env)]
    roots.append(('checkout', checkout))
    for prefix in (OLD_ENV_PREFIX, NEW_ENV_PREFIX):
        value = _env_value(env, prefix + PI_STATE_SETTING)
        if value:
            roots.append((prefix + PI_STATE_SETTING, Path(value)))
    if record is None:
        refusals.append(f'rehearsal: no install record under {_record_places(env)}: its projects_folder bounds the '
                        'names step')
    else:
        if record.root:
            roots.append(('record root', Path(record.root)))
        if record.projects_folder:
            roots.append(('record projects_folder', Path(record.projects_folder)))
        else:
            refusals.append('rehearsal: the install record names no projects_folder: the names step would fall back '
                            'to a default folder')
    refusals += [f'rehearsal: {name} {Path(path).resolve()} is not under {folder}' for name, path in roots
                 if not _under(path, folder)]
    return refusals


def write_set_refusals(sources: SavedSources, names: list[NamesResult], stamp_dir: Path, state_dirs: list[Path],
                       rehearse: Path) -> list[str]:
    """Every path apply would write: saved set, each names database, the stamp folder, each state folder: new and old
    (the bulk moves take files out of it) and each bulk path's parent (T9a I3), resolved: a link at one to outside DIR
    is refused (T9a I1)."""
    folder = rehearse.resolve()
    paths = [*sources.files, *sources.dirs, *sources.sqlite, *(result.db for result in names), stamp_dir, *state_dirs]
    refusals, refused = [], []
    for path in _dedupe(paths):
        if not _under(path, folder) and not any(_within(path, done) for done in refused):  # one line per link
            refused.append(path)
            resolved = Path(path).resolve()
            linked = f', resolves to {resolved}' if _key(resolved) != _key(path) else ''
            refusals.append(f'rehearsal: {path} (written by apply{linked}) is not under {folder}')
    return refusals


# --- refusals (M1, M2) ---

def quiet_refusals(env: Mapping[str, str], states: list[StateFolder], rehearse: Path | None) -> list[str]:
    procs = migrate_quiet.LIST_PROCESSES()
    own = migrate_quiet.own_tree(procs or [], os.getpid())
    folders = [path for state in states for path in (state.old, state.new)]
    return migrate_quiet.quiet_blockers(procs, own, folders, migrate_quiet.open_runs_in(pi_state(env)),
                                        scope=rehearse.resolve() if rehearse is not None else None)


def new_name_refusals(env: Mapping[str, str]) -> list[str]:
    """M2d (I-2): every new name apply would create, already present. `<claude>/<new state>/tests/` alone allowed."""
    refusals = []
    for parent in claude_parents(env):
        new = parent / NEW_STATE
        if new.is_dir():
            extra = sorted(child.name for child in new.iterdir() if child.name not in NEW_TESTS_ALLOWED)
            if extra:
                refusals.append(f'{new} holds more than tests/: {", ".join(extra)}')
        elif new.exists():
            refusals.append(f'{new} is already present')
    gemini = gemini_root(env)
    present = [gemini / NEW_STATE, local_root(env) / NEW_STATE]
    for claude in migrate_quiet.claude_dirs(env):
        plugins = claude / 'plugins'
        present += [plugins / 'cache' / NEW_MARKETPLACE, *sorted((plugins / 'data').glob(f'*-{NEW_MARKETPLACE}')),
                    *sorted((plugins / 'store').glob(f'*_{NEW_MARKETPLACE}-*'))]
    present += [new for _, new in antigravity_pairs(env)]
    return refusals + [f'{path} is already present: apply would create it (rollback deletes what apply created)'
                       for path in present if path.exists()]


def _names_old_marketplace(data) -> bool:
    if isinstance(data, dict):
        return any(_names_old_marketplace(key) or _names_old_marketplace(value) for key, value in data.items())
    if isinstance(data, list):
        return any(_names_old_marketplace(item) for item in data)
    return isinstance(data, str) and OLD_MARKETPLACE in data


def managed_refusals() -> list[str]:
    """M2c (a265): a managed settings file or drop-in naming the old marketplace."""
    refusals = []
    for folder in config.managed_folders():
        for path in config.managed_files(folder):
            data = _json_object(path)
            if data is not None and _names_old_marketplace(data):
                refusals.append(f'{path}: managed settings name {OLD_MARKETPLACE}: an admin must change them first')
    return refusals


def plugin_refusals(env: Mapping[str, str], checkout: Path) -> list[str]:
    """M2b (claude found, only when the plugin step runs), its marketplace folder, M2e options, M2g scope."""
    claude_dirs = migrate_quiet.claude_dirs(env)
    refusals = []
    if any(migrate_plugins.plugin_trigger(claude) for claude in claude_dirs):
        if FIND_CLAUDE(env) is None:
            refusals.append('the plugin step runs and no `claude` command line was found (PATH, then its install '
                            'places): install Claude Code or put it on PATH')
        if not (checkout / 'mods').is_dir():
            refusals.append(f'{checkout / "mods"} is missing: the plugin step adds the marketplace from it')
    for claude in claude_dirs:
        settings = _json_object(claude / 'settings.json') or {}
        refusals += [f'{claude}: {line}' for line in migrate_plugins.options_refusals(settings)]
        refusals += migrate_plugins.scope_refusals(claude)
    return refusals


# --- the names verb (T4; carry 4) ---

def _names_failure(code: int, text: str) -> list[str]:
    meaning = NAMES_EXITS.get(code, f'exit {code}')
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, dict):
        details = [_text(data.get('error')) or text.strip()]
    elif isinstance(data, list):
        details = [f'{item.get("db")}: {item.get("error")}' for item in data
                   if isinstance(item, dict) and item.get('error')] or [text.strip()]
    else:
        details = [text.strip()]
    return [f'names: {NAMES_VERB} {meaning}: {detail}' for detail in details]


def run_names(env: Mapping[str, str], checkout: Path, apply: bool) -> list[NamesResult]:
    """The sessions skill's verb on every project database in the record's projects_folder (always passed, never the
    verb's default: R3 M-1). Raises Refused on an empty or missing folder (before the call), any non-zero exit, or any
    result's `error` (a dry run exits 0 with a collision there)."""
    record = record_roots(env)
    if record is None or not record.projects_folder:
        raise Refused([f'names: the install record under {_record_places(env)} names no projects_folder: the names '
                       'step takes it, never a default folder'])
    args = [str(checkout.joinpath(*SESSIONS_SCRIPT)), NAMES_VERB, '--from-prefix', OLD_SESSION_PREFIX, '--to-prefix',
            NEW_SESSION_PREFIX, *(['--apply'] if apply else []), '--json', '--projects-folder', record.projects_folder]
    code, text = RUN_SESSIONS(args, env)
    if code != 0:
        raise Refused(_names_failure(code, text))
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        raise Refused([f'names: {NAMES_VERB} printed no result list: {text.strip()[:200]}'])
    results = [NamesResult(Path(_text(item.get('db'))), dict(item.get('counts') or {}),
                           [tuple(pair) for pair in item.get('renamed') or []], list(item.get('skipped') or []),
                           item.get('error')) for item in data]
    errors = [f'names: {result.db}: {result.error}' for result in results if result.error]
    if errors:
        raise Refused(errors)
    return results


def names_plan(env: Mapping[str, str], checkout: Path) -> list[NamesResult]:
    return run_names(env, checkout, apply=False)


# --- saved set and sizes (M3, M2f) ---

def vscode_base(env: Mapping[str, str]) -> Path:
    """Where VS Code keeps `<flavour>/User/`, in its own order: VSCODE_APPDATA, then %APPDATA% (Windows),
    ~/Library/Application Support (macOS), XDG_CONFIG_HOME then ~/.config (Linux)."""
    value = _env_value(env, 'VSCODE_APPDATA')
    if value:
        return Path(value)
    if PLATFORM == 'win32':
        value = env.get('APPDATA')
        return Path(value) if value else home_dir(env) / 'AppData' / 'Roaming'
    if PLATFORM == 'darwin':
        return home_dir(env) / 'Library' / 'Application Support'
    value = env.get(XDG_CONFIG) if PLATFORM.startswith('linux') else None
    return Path(value) if value else home_dir(env) / '.config'


def _vscode_settings(env: Mapping[str, str]) -> list[Path]:
    found = []
    for flavour in VSCODE_FLAVOURS:
        user = vscode_base(env) / flavour / 'User'
        if user.is_dir():
            found += [user / 'settings.json', *sorted((user / 'profiles').glob('*/settings.json'))]
    return found


def saved_sources(env: Mapping[str, str], checkout: Path, names: list[NamesResult]) -> SavedSources:
    """M3: what apply saves before its first change. Not saved: state folders (copied, old untouched), the old
    marketplace's plugin cache."""
    files: list[Path] = []
    dirs: list[Path] = []
    for claude in migrate_quiet.claude_dirs(env):
        plugins = claude / 'plugins'
        files += [claude / 'settings.json', claude / 'settings.local.json', plugins / 'known_marketplaces.json',
                  plugins / 'installed_plugins.json', *(plugins / name for name in CLI_VOLATILE),
                  *sorted(path for path in plugins.glob('*.json') if path.is_file()),
                  *sorted(path for path in (plugins / 'store').glob(f'*_{OLD_MARKETPLACE}-*') if path.is_file())]
        dirs += sorted(path for path in (plugins / 'data').glob(f'*-{OLD_MARKETPLACE}') if path.is_dir())
    dirs += [old for old, _ in antigravity_pairs(env) if old.is_dir()]
    files += [*_vscode_settings(env), *INSTALL_PREDICTED(env, checkout)]
    roots = [root for harness in config.SWEPT_HARNESSES for root in config.harness_dirs(env, harness)]  # install writes there
    return SavedSources(files=_dedupe(files), dirs=_dedupe(dirs),
                        sqlite=_dedupe(result.db for result in names if result.matches), roots=roots)


def _size(path: Path, skip: Iterable[Path] = (), skip_endings: tuple[str, ...] = ()) -> int:
    """A file's size, or every file's under a folder minus `skip` paths and names ending in `skip_endings`."""
    if path.is_file():
        return path.stat().st_size
    skipped = {_key(each) for each in skip}
    total = 0
    for directory, folders, names in os.walk(path):
        folders[:] = [name for name in folders if _key(Path(directory) / name) not in skipped]
        for name in names:
            file = Path(directory) / name
            if _key(file) not in skipped and not name.endswith(skip_endings):
                try:
                    total += file.stat().st_size
                except OSError:
                    pass
    return total


def _copy_size(state: StateFolder) -> int:
    """One state folder minus its bulk and its not-copied parts."""
    return _size(state.old, [*bulk_in(state.kind, state.old), *not_copied_in(state.kind, state.old)])


def _saved_size(sources: SavedSources) -> int:
    """The saved set as save_copies takes it."""
    return sum(_size(path, skip_endings=COPY_SKIPPED) if path.is_dir() else _size(path)
               for path in _dedupe([*sources.files, *sources.dirs, *sources.sqlite]) if path.exists())


def copy_sizes(env: Mapping[str, str], sources: SavedSources) -> tuple[int, int]:
    """(copy, saved): every state copy, the saved set."""
    return sum(_copy_size(state) for state in state_folders(env)), _saved_size(sources)


def disk_checks(plan: Plan) -> tuple[list[str], list[str]]:
    """M2f per volume (lines, refusals): the saved set lands in the stamp folder, each state copy in its new folder;
    each volume must hold its share + DISK_MARGIN."""
    volumes: dict[str, tuple[Path, int, int, int]] = {}  # volume -> (first path on it, copy, saved, free)
    for path, copy, saved in [(plan.stamp_dir, 0, _saved_size(plan.sources)),
                              *((state.new, _copy_size(state), 0) for state in plan.states)]:
        volume, free = FREE_DISK(path)
        first, had_copy, had_saved, free = volumes.get(volume, (path, 0, 0, free))
        volumes[volume] = (first, had_copy + copy, had_saved + saved, free)
    lines, refusals = [], []
    for path, copy, saved, free in volumes.values():
        lines.append(f'sizes on the volume of {path}: copy {copy} bytes, saved set {saved} bytes, '
                     f'free disk {free} bytes')
        if free < copy + saved + DISK_MARGIN:
            refusals.append(f'free disk {free} bytes on the volume of {path} is below copy + saved set + margin '
                            f'({copy + saved + DISK_MARGIN} bytes): free some space first')
    return lines, refusals


# --- the plan ---

def _state_lines(states: list[StateFolder], checkout: Path) -> list[str]:
    lines = []
    for state in states:
        lines.append(f'state: copy {state.old} -> {state.new} (the old folder is left as it is)')
        lines += [f'state: move {path} -> {state.new / path.relative_to(state.old)}'
                  for path in bulk_in(state.kind, state.old)]
        lines += [f'state: not copied, the old folder keeps it: {path}' for path in not_copied_in(state.kind, state.old)]
        if state.kind == 'claude' and (state.new / 'tests').is_dir():
            lines.append(f'state: merge test records into {state.new / "tests"} (the newer file kept)')
        lines.append(f'state: mark {state.new / MIGRATED_MARK}')
    lines += [f'record: translate {state.new / INSTALLED_FILE}: {OLD_RECORD_KEY} -> {NEW_RECORD_KEY} = '
              f'{checkout.as_posix()}, {OLD_BEFORE_FIELD} -> {NEW_BEFORE_FIELD}'
              for state in states if (state.old / INSTALLED_FILE).is_file()]
    return lines


def _settings_lines(env: Mapping[str, str]) -> list[str]:
    lines = []
    for claude in migrate_quiet.claude_dirs(env):
        for path in (claude / 'settings.json', claude / 'settings.local.json'):
            data = _json_object(path) or {}
            variables = data.get('env') if isinstance(data.get('env'), dict) else {}
            allow = (data.get('permissions') or {}).get('allow') if isinstance(data.get('permissions'), dict) else []
            changes = [f'env {name} -> {NEW_ENV_PREFIX}{name[len(OLD_ENV_PREFIX):]}' for name in sorted(variables)
                       if name.startswith(OLD_ENV_PREFIX)]
            if isinstance(allow, list) and OLD_HANDOFF_ALLOW in allow:
                changes.append(f'allow {OLD_HANDOFF_ALLOW} -> {NEW_HANDOFF_ALLOW}')
            if changes:
                lines.append(f'settings: {path}: {", ".join(changes)} (values kept; the record ids too)')
    return lines or ['settings: nothing to rename']


def _plugin_lines(env: Mapping[str, str], checkout: Path) -> list[str]:
    lines = []
    suffix = '@' + OLD_MARKETPLACE
    for claude in migrate_quiet.claude_dirs(env):
        if not migrate_plugins.plugin_trigger(claude):
            lines.append(f'plugins: {claude}: skipped (no {OLD_MARKETPLACE} marketplace or plugin)')
            continue
        plugins = claude / 'plugins'
        installed = ((_json_object(plugins / 'installed_plugins.json') or {}).get('plugins'))
        names = [key[:-len(suffix)] for key in (installed if isinstance(installed, dict) else {}) if key.endswith(suffix)]
        lines.append(f'plugins: {claude}: remove marketplace {OLD_MARKETPLACE}, add {checkout / "mods"} as '
                     f'{NEW_MARKETPLACE}, install {", ".join(f"{name}@{NEW_MARKETPLACE}" for name in names) or "none"}'
                     ' (enabled state and options carried)')
        for store in sorted((plugins / 'store').glob(f'*_{OLD_MARKETPLACE}-*')):
            name = store.name.split(f'_{OLD_MARKETPLACE}-')[0]
            lines.append(f'plugins: copy {store} -> {store.parent / migrate_plugins.store_name(name, NEW_MARKETPLACE)}')
        for data in sorted((plugins / 'data').glob(f'*-{OLD_MARKETPLACE}')):
            lines.append(f'plugins: copy {data} -> {data.parent / (data.name[:-len(OLD_MARKETPLACE)] + NEW_MARKETPLACE)}')
    return lines


def _antigravity_lines(env: Mapping[str, str]) -> list[str]:
    pairs = antigravity_pairs(env)
    lines = [f'antigravity: copy {old} -> {new}, then remove {old} (saved first)' for old, new in pairs if old.is_dir()]
    if pairs[0][0].is_dir():
        lines.append(f'antigravity: manifest name {OLD_AG_PLUGIN} -> {NEW_AG_PLUGIN} in {pairs[0][1] / "plugin.json"}')
    return lines or ['antigravity: skipped (no plugin folder)']


def _end_lines(plan: Plan, checkout: Path) -> list[str]:
    installer = checkout / NEW_INSTALLER
    lines = [f'end: write {plan.stamp_dir / END_FILE}; install pending: {", ".join(plan.harnesses) or "none"}']
    for harness in plan.harnesses:
        flag = f' --harness {harness}' if harness != config.CLAUDE else ''
        lines.append(f'end: then run: python "{installer}" install{flag} --apply')
    return lines


def _step_lines(env: Mapping[str, str], checkout: Path, plan: Plan) -> list[str]:
    names = [f'names: {result.db}: ' + ', '.join(f'{column} {count}' for column, count in result.counts.items() if count)
             for result in plan.names if result.matches] or ['names: no session name to rename']
    saved = len(plan.sources.files) + len(plan.sources.dirs) + len(plan.sources.sqlite)
    return [f'saved: {saved} paths copied first to {plan.stamp_dir / SAVED_DIR}',
            *_state_lines(plan.states, checkout), *_settings_lines(env), *_plugin_lines(env, checkout),
            *_antigravity_lines(env), *names, *_end_lines(plan, checkout)]


def build_plan(env: Mapping[str, str], checkout: Path, stamp: str | None, rehearse: Path | None = None) -> Plan:
    """Every refusal before a write, in order: rehearsal guards, half runs, the stamp; then nothing old = no-op; then
    M1, M2a-g, the names dry run, the saved set, the rehearsal write set, free disk per volume."""
    stamp_dir = config_dir(env) / MIGRATION_DIR / (stamp if stamp else new_stamp())
    plan = Plan([], [], stamp_dir)
    if rehearse is not None:
        plan.lines.append(REHEARSAL_LINE.format(dir=rehearse.resolve()))
        plan.refusals += rehearse_refusals(env, checkout, record_roots(env), rehearse, real_roots())
    if not plan.refusals:
        plan.refusals += [half_run_line(half) for half in half_runs(env)]
        if stamp is not None:
            plan.refusals += stamp_refusals(stamp, stamp_dir)
    if plan.refusals:
        plan.early = True
        return plan
    if not old_install(env):
        plan.lines.append(NOTHING_OLD)
        plan.nothing_old = True
        return plan
    plan.states, plan.harnesses = state_folders(env), recorded_harnesses(env)
    plan.refusals += quiet_refusals(env, plan.states, rehearse)
    plan.refusals += INSTALL_REFUSALS(env, checkout)
    plan.refusals += plugin_refusals(env, checkout) + managed_refusals() + new_name_refusals(env)
    try:
        plan.names = names_plan(env, checkout)
    except Refused as refused:
        plan.refusals += refused.lines
    plan.sources = saved_sources(env, checkout, plan.names)
    if rehearse is not None:
        state_dirs = [path for state in plan.states for path in (state.old, state.new)]
        state_dirs += [path.parent for state in plan.states for path in bulk_in(state.kind, state.old)]  # T9a I3
        outside = write_set_refusals(plan.sources, plan.names, stamp_dir, state_dirs, rehearse)
        plan.refusals += outside
        plan.outside_dir = bool(outside)
    sizes, low = disk_checks(plan)
    plan.lines += _step_lines(env, checkout, plan) + sizes
    plan.refusals += low
    return plan


def plan_text(plan: Plan) -> str:
    return ''.join(f'{line}\n' for line in [*plan.lines, *(f'REFUSED: {line}' for line in plan.refusals)])


def migrate_plan(env: Mapping[str, str], checkout: Path, stamp: str | None,
                 rehearse: Path | None = None) -> tuple[list[str], list[str]]:
    """(lines, refusals). Writes `<stamp>/plan.txt` only with a stamp, no early refusal, something old and a rehearsal
    write set inside DIR (T9a M1); nothing else."""
    plan = build_plan(env, checkout, stamp, rehearse)
    if stamp is not None and not (plan.early or plan.nothing_old or plan.outside_dir):
        plan.stamp_dir.mkdir(parents=True, exist_ok=True)
        write_atomic(plan.stamp_dir / PLAN_FILE, plan_text(plan).encode('utf-8'))
    return plan.lines, plan.refusals


def _plan_only(args) -> bool:
    return not (args.apply or args.rollback is not None or args.end or args.clean or args.verify or args.check
                or args.accept_loss or args.moved_from)


def run_cli(args, env: Mapping[str, str], checkout: Path, now) -> int:
    """`migrate` from the installer. The plan here (exit 1 = refused); every other mode in sinterlib.migrate, imported
    when called (T9b: --apply; T10: --rollback, --end, --clean, --verify)."""
    env = dict(env)  # the env migrate validates is the env every child gets
    if args.rehearse is not None and not args.rehearse.strip():
        print(REHEARSE_EMPTY)  # given, not absent: never a real run (T9a I2)
        return 1
    if not _plan_only(args):
        from sinterlib import migrate
        return migrate.run_cli(args, env, checkout, now)
    lines, refusals = migrate_plan(env, checkout, args.stamp, None if args.rehearse is None else Path(args.rehearse))
    for line in lines:
        print(line)
    if refusals:
        print('Refused: apply would stop here, before any change:')
        for line in refusals:
            print(f'  - {line}')
        return 1
    return 0
