"""A fake machine as an install under the old product name left it, built only from OLD_* names (plan naming rule:
old-side homes come from here, never World defaults). Each migrate test builds one, calls assert_old() first, then
acts. Everything sits under the given root; the sessions database is made by the sessions store's own code."""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from helpers import ROOT
from sinterlib import config
from sinterlib.old_names import (
    NEW_MARKETPLACE, NEW_STATE, OLD_AG_PLUGIN, OLD_BEFORE_FIELD, OLD_ENV_PREFIX, OLD_EXTENSION, OLD_FIRST_BACKUP_MARK,
    OLD_HANDOFF_ALLOW, OLD_MACHINE_TOKENS, OLD_MARKETPLACE, OLD_NOTICE_HOOK, OLD_PLACEHOLDER, OLD_PRODUCT,
    OLD_RECORD_KEY, OLD_RETIRED_EXTENSIONS, OLD_SESSION_PREFIX, OLD_STATE, OLD_THEMES)

SESSIONS_SKILL = ROOT / 'skills' / 'sessions' / 'skill'
DEFAULT_PLUGINS = {'coordinator': True}  # never changed: build_old_home copies it
PLUGIN_VERSION = '0.1.0'
PLUGIN_OPTIONS = {'coordinator': {'subagentDays': 7}, 'guard': {'agentContextCap': 80000},
                  'screen-share': {'screenShareWords': 'share'}}
BACKUP_STAMP = '2026-11-01_100000'
HANDOFF_ID = '0b1d2c3e-0000-4000-8000-000000000001'
SESSION_ID = '0b1d2c3e-0000-4000-8000-000000000002'
TEST_SLUG = 'c--dev-oldname'
TEST_SLUG_EXTRA = 'c--dev-othername'
PI_RUN = 'run1'
LLAMA_MODEL = 'm.gguf'
LLAMA_BUILD = 'build-x'  # spec BULK_PATHS: every folder under llama/, not only models/
LLAMA_BYTES = b'GGUF' + bytes(range(64))  # a stand-in: any bytes, small
PROJECT = 'proj'
SESSION_ROLE = 'dev'
FABLE_SHARE = '50'
TOKENS_DB = 'tokens.db'
WAL_ONLY_ROW = ('wal_only', 'kept only in the write-ahead log')


@dataclass
class OldHome:
    root: Path
    home: Path
    claude: Path
    gemini: Path
    local: Path
    appdata: Path
    projects: Path
    env: dict[str, str]
    checkout: Path = Path()  # the record's checkout path (moved_from when given)
    plugins: dict[str, bool] = field(default_factory=dict)
    marketplace: bool = True
    account_dirs: tuple[Path, ...] = ()
    antigravity: bool = True

    @property
    def project(self) -> Path:
        return self.projects / PROJECT

    def missing(self) -> list[str]:
        """Each old thing absent, and any new state beyond tests/: empty = a whole old home."""
        state = self.claude / OLD_STATE
        gaps = [str(path) for path in (
            state / 'installed.json', state / 'machine.json', state / 'handoffs' / HANDOFF_ID / 'handoff.md',
            state / TOKENS_DB, state / 'notice', state / 'tests' / TEST_SLUG,
            state / 'backup' / BACKUP_STAMP / OLD_FIRST_BACKUP_MARK, self.claude / 'hooks' / OLD_NOTICE_HOOK,
            self.local / OLD_STATE / 'pi', self.local / OLD_STATE / 'pi' / 'work' / PI_RUN / 'out.txt',
            self.local / OLD_STATE / 'llama' / 'models' / LLAMA_MODEL, self.local / OLD_STATE / 'llama' / 'key',
            self.local / OLD_STATE / 'llama' / LLAMA_BUILD / 'tool.txt',
            state / 'tests' / TEST_SLUG_EXTRA / 'record.jsonl', self.appdata / 'Code' / 'User' / 'settings.json',
            self.project / '.claude' / 'session-roles' / 'sessions.db') if not path.exists()]
        gaps += _wal_row_gaps(state)
        record = _json(state / 'installed.json')
        gaps += [f'installed.json: {key}' for key in (OLD_RECORD_KEY, OLD_BEFORE_FIELD) if key not in record]
        values = _strings(_json(state / 'machine.json'))
        gaps += [f'machine.json: {token}' for token in OLD_MACHINE_TOKENS
                 if not any(_names_token(value, token) for value in values)]
        settings = _json(self.claude / 'settings.json')
        hook = f'python "{(self.claude / "hooks" / OLD_NOTICE_HOOK).as_posix()}"'
        commands = [entry.get('command') for group in settings.get('hooks', {}).get('SessionStart', [])
                    for entry in group.get('hooks', [])]
        if hook not in commands:
            gaps.append('settings.json: SessionStart hook ' + hook)
        if OLD_ENV_PREFIX + 'FABLE_SHARE' not in settings.get('env', {}):
            gaps.append('settings.json: env ' + OLD_ENV_PREFIX + 'FABLE_SHARE')
        if OLD_HANDOFF_ALLOW not in settings.get('permissions', {}).get('allow', []):
            gaps.append('settings.json: ' + OLD_HANDOFF_ALLOW)
        gaps += _plugin_gaps(self.claude, self)
        for account in self.account_dirs:
            gaps += _plugin_gaps(account, self)
        if self.antigravity:
            gaps += [str(path) for path in (self.gemini / 'config' / 'plugins' / OLD_AG_PLUGIN / 'plugin.json',
                                            self.gemini / 'antigravity' / 'plugin_data' / OLD_AG_PLUGIN,
                                            self.gemini / OLD_STATE / 'installed.json') if not path.exists()]
        code = _json(self.appdata / 'Code' / 'User' / 'settings.json')
        if code.get('workbench.colorTheme') != OLD_THEMES[0]:
            gaps.append('VS Code settings.json: workbench.colorTheme')
        if not _session_named(self.project, OLD_SESSION_PREFIX + SESSION_ROLE):
            gaps.append('sessions.db: a session named ' + OLD_SESSION_PREFIX + SESSION_ROLE)
        new = self.claude / NEW_STATE
        if new.exists():
            gaps += [f'new state: {child}' for child in sorted(new.iterdir()) if child.name != 'tests']
        gaps += [f'new state: {path}' for path in (self.gemini / NEW_STATE, self.local / NEW_STATE) if path.exists()]
        return gaps

    def assert_old(self) -> None:
        gaps = self.missing()
        assert not gaps, 'not an old home:\n' + '\n'.join(gaps)


def build_old_home(root: Path, *, plugins: dict[str, bool] = DEFAULT_PLUGINS, marketplace: bool = True,
                   scope: str = 'user', accounts: tuple[str, ...] = (), antigravity: bool = True,
                   moved_from: Path | None = None, record_root: bool = True) -> OldHome:
    """An old home under `root`: `plugins` name -> enabled, registered under OLD_MARKETPLACE (`scope` in
    installed_plugins.json); `marketplace` False leaves the marketplace unregistered; `accounts` adds
    <home>/.claude-<name> config folders holding the same plugin state; `moved_from` = the old checkout folder (the
    record's checkout, the marketplace source, the plugin store keys), else <root>/checkout; `record_root` False
    leaves `root` out of the records (an install never given --root)."""
    home = root / 'home'
    built = OldHome(root=root, home=home, claude=home / '.claude', gemini=home / '.gemini', local=root / 'local',
                    appdata=root / 'appdata', projects=root / 'projects', env={},
                    checkout=moved_from if moved_from is not None else root / 'checkout', plugins=dict(plugins),
                    marketplace=marketplace, account_dirs=tuple(home / f'.claude-{name}' for name in accounts),
                    antigravity=antigravity)
    built.env = {'USERPROFILE': str(home), 'HOME': str(home), 'CLAUDE_CONFIG_DIR': str(built.claude),
                 'LOCALAPPDATA': str(built.local), 'APPDATA': str(built.appdata)}
    _state(built, record_root)
    _settings(built.claude, built, hook=True)
    _plugins(built.claude, built, scope)
    for account in built.account_dirs:
        _settings(account, built, hook=False)
        _plugins(account, built, scope)
    if antigravity:
        _antigravity(built, record_root)
    _write(built.local / OLD_STATE / 'pi' / 'models.json', json.dumps({'models': []}))
    _write(built.local / OLD_STATE / 'pi' / 'ledger.jsonl', json.dumps({'run': 'r1', 'state': 'done'}) + '\n')
    _write(built.local / OLD_STATE / 'pi' / 'work' / PI_RUN / 'out.txt', 'a run folder file\n')
    models = built.local / OLD_STATE / 'llama' / 'models'
    models.mkdir(parents=True)
    (models / LLAMA_MODEL).write_bytes(LLAMA_BYTES)
    _write(built.local / OLD_STATE / 'llama' / 'key', 'a stand-in server key\n')
    _write(built.local / OLD_STATE / 'llama' / LLAMA_BUILD / 'tool.txt', 'a stand-in build file\n')
    _write(built.appdata / 'Code' / 'User' / 'settings.json',
           json.dumps({'workbench.colorTheme': OLD_THEMES[0]}, indent=2))
    _sessions_db(built.project)
    return built


def store_file(plugin: str, marketplace: str) -> str:
    """Claude Code's plugin store file name: <plugin>_<marketplace>-<sha256 of plugin@marketplace, 12 hex>.json."""
    digest = hashlib.sha256(f'{plugin}@{marketplace}'.encode('utf-8')).hexdigest()[:12]
    return f'{plugin}_{marketplace}-{digest}.json'


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    return path


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding='utf-8')
    except OSError:
        return ''


def _record(built: OldHome, harness: str = '', record_root: bool = True, machine: str = 'home') -> str:
    record = {'machine': machine, OLD_RECORD_KEY: built.checkout.as_posix(), 'commit': '0' * 40, 'files': {},
              'settings': {}, 'keep_local': [], OLD_BEFORE_FIELD: BACKUP_STAMP,
              'projects_folder': built.projects.as_posix()}
    if record_root:
        record['root'] = built.projects.as_posix()
    if harness:
        record['harness'] = harness
    return json.dumps(record, indent=2) + '\n'


def _state(built: OldHome, record_root: bool = True) -> None:
    state = built.claude / OLD_STATE
    _write(state / 'installed.json', _record(built, record_root=record_root))
    plugin_ids = [f'{name}@{OLD_MARKETPLACE}' for name in built.plugins] or [f'guard@{OLD_MARKETPLACE}']
    machine = {'system': 'windows', 'extensions': [OLD_EXTENSION, *OLD_RETIRED_EXTENSIONS], 'plugins': plugin_ids,
               'settings': {'mods': {'path': '{' + OLD_PLACEHOLDER + '}/mods'}}}
    _write(state / 'machine.json', json.dumps(machine, indent=2))
    _write(state / 'handoffs' / HANDOFF_ID / 'handoff.md', '# Handoff\n\nNext: the old home.\n')
    _write(state / 'backup' / BACKUP_STAMP / OLD_FIRST_BACKUP_MARK, 'first apply\n')
    _write(state / 'notice' / 'notice.py', '# the notice hook library copy\n')
    for slug in (TEST_SLUG, TEST_SLUG_EXTRA):
        _write(state / 'tests' / slug / 'record.jsonl', json.dumps({'target': 'root', 'result': 'PASS'}) + '\n')
    _tokens_db(state / TOKENS_DB)
    _write(built.claude / 'hooks' / OLD_NOTICE_HOOK, '# the notice hook\n')


def _tokens_db(path: Path) -> None:
    """A token store whose last row lives only in its -wal file: a copy of the .db alone loses it."""
    sys.path.insert(0, str(SESSIONS_SKILL))
    import sessions_tokens
    connection = sqlite3.connect(path, isolation_level=None)
    try:
        connection.execute('PRAGMA journal_mode = WAL')
        for statement in sessions_tokens.SCHEMA.split(';'):
            if statement.strip():
                connection.execute(statement)
        connection.execute(f'PRAGMA user_version = {sessions_tokens.STORE_LAYOUT}')
        connection.execute("INSERT INTO meta (name, value) VALUES ('checkpointed', 'in the main file')")
        connection.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        connection.execute('PRAGMA wal_autocheckpoint = 0')
        connection.execute('INSERT INTO meta (name, value) VALUES (?, ?)', WAL_ONLY_ROW)
        main_bytes = path.read_bytes()
        wal_bytes = path.with_name(path.name + '-wal').read_bytes()
    finally:
        connection.close()  # the last close checkpoints and removes the -wal: both put back as they were
    path.write_bytes(main_bytes)
    path.with_name(path.name + '-wal').write_bytes(wal_bytes)
    shm = path.with_name(path.name + '-shm')
    if shm.exists():
        shm.unlink()


def _settings(claude: Path, built: OldHome, hook: bool) -> None:
    settings: dict = {'env': {OLD_ENV_PREFIX + 'FABLE_SHARE': FABLE_SHARE},
                      'permissions': {'allow': [OLD_HANDOFF_ALLOW]},
                      'enabledPlugins': {f'{name}@{OLD_MARKETPLACE}': on for name, on in built.plugins.items()}}
    if hook:
        command = f'python "{(claude / "hooks" / OLD_NOTICE_HOOK).as_posix()}"'
        settings['hooks'] = {'SessionStart': [{'hooks': [{'type': 'command', 'command': command}]}]}
    if built.marketplace:
        settings['extraKnownMarketplaces'] = {
            OLD_MARKETPLACE: {'source': {'source': 'directory', 'path': (built.checkout / 'mods').as_posix()}}}
    settings['pluginConfigs'] = {f'{name}@{OLD_MARKETPLACE}': {'options': PLUGIN_OPTIONS.get(name, {'option': 1})}
                                 for name in built.plugins}
    _write(claude / 'settings.json', json.dumps(settings, indent=2))


def _plugins(claude: Path, built: OldHome, scope: str) -> None:
    folder = claude / 'plugins'
    known = {}
    if built.marketplace:
        source = (built.checkout / 'mods').as_posix()
        known[OLD_MARKETPLACE] = {'source': {'source': 'directory', 'path': source}, 'installLocation': source,
                                  'lastUpdated': '2026-11-01T10:00:00.000Z'}
    _write(folder / 'known_marketplaces.json', json.dumps(known, indent=2))
    installed: dict = {'version': 2, 'plugins': {}}
    for name in built.plugins:
        cache = folder / 'cache' / OLD_MARKETPLACE / name / PLUGIN_VERSION
        entry = {'scope': scope, 'installPath': cache.as_posix(), 'version': PLUGIN_VERSION,
                 'installedAt': '2026-11-01T10:00:00.000Z', 'lastUpdated': '2026-11-01T10:00:00.000Z'}
        if scope != 'user':
            entry['projectPath'] = built.project.as_posix()
        installed['plugins'][f'{name}@{OLD_MARKETPLACE}'] = [entry]
        _write(cache / '.claude-plugin' / 'plugin.json', json.dumps({'name': name, 'version': PLUGIN_VERSION}))
        place = built.checkout.as_posix()
        _write(folder / 'store' / store_file(name, OLD_MARKETPLACE),
               json.dumps({f'notices:{place}': {'seen': ['n1']}, f'backup:{place}': {'at': BACKUP_STAMP}}, indent=2))
        _write(folder / 'data' / f'{name}-{OLD_MARKETPLACE}' / 'state.json', json.dumps({'kept': True}))
    _write(folder / 'installed_plugins.json', json.dumps(installed, indent=2))


def _antigravity(built: OldHome, record_root: bool = True) -> None:
    plugin = built.gemini / 'config' / 'plugins' / OLD_AG_PLUGIN
    _write(plugin / 'plugin.json', json.dumps({'name': OLD_AG_PLUGIN, 'displayName': OLD_PRODUCT,
                                               'version': '1.0.0'}, indent=2))
    _write(plugin / 'hooks.json', json.dumps({'hooks': {}}))
    _write(built.gemini / 'antigravity' / 'plugin_data' / OLD_AG_PLUGIN / 'state.json', json.dumps({'kept': True}))
    # its install takes the list made for it (--machine-file): the record names config.LOCAL and the list's copy sits
    # beside it, as a real install leaves them (that copy cut to the keys a migrate reads)
    _write(built.gemini / OLD_STATE / 'installed.json',
           _record(built, harness='antigravity', record_root=record_root, machine=config.LOCAL))
    _write(built.gemini / OLD_STATE / 'machine.json', json.dumps({'harness': 'antigravity', 'python': 'python'}))
    _write(built.gemini / OLD_STATE / 'backup' / BACKUP_STAMP / OLD_FIRST_BACKUP_MARK, 'first apply\n')


def _sessions_db(project: Path) -> None:
    """One session named <old prefix>dev, written through the sessions store's own open (schema and all)."""
    sys.path.insert(0, str(SESSIONS_SKILL))
    import sessions_files
    project.mkdir(parents=True, exist_ok=True)
    sessions_files.write_session_file(project, {
        'sessionId': SESSION_ID, 'name': OLD_SESSION_PREFIX + SESSION_ROLE, 'note': SESSION_ROLE,
        'cwd': str(project), 'updatedAt': '2026-11-01T10:00:00Z'})


def _plugin_gaps(claude: Path, built: OldHome) -> list[str]:
    """The old marketplace's plugin state in one config folder: settings keys and options, registry files, cache,
    store (its notices:/backup: keys for the checkout), data; and no new marketplace key beside them (T1-N3)."""
    settings, folder = _json(claude / 'settings.json'), claude / 'plugins'
    installed = _json(folder / 'installed_plugins.json').get('plugins', {})
    known = _json(folder / 'known_marketplaces.json')
    new_keys = [*(key for key in (*settings.get('enabledPlugins', {}), *settings.get('pluginConfigs', {}), *installed)
                  if key.endswith('@' + NEW_MARKETPLACE)),
                *(key for key in (*settings.get('extraKnownMarketplaces', {}), *known) if key == NEW_MARKETPLACE)]
    gaps = [f'{claude}: new marketplace key {key}' for key in new_keys]
    if built.marketplace and (OLD_MARKETPLACE not in settings.get('extraKnownMarketplaces', {})
                              or OLD_MARKETPLACE not in _json(folder / 'known_marketplaces.json')):
        gaps.append(f'{claude}: marketplace {OLD_MARKETPLACE}')
    place = built.checkout.as_posix()
    for name, enabled in built.plugins.items():
        key = f'{name}@{OLD_MARKETPLACE}'
        if settings.get('enabledPlugins', {}).get(key) is not enabled or key not in installed:
            gaps.append(f'{claude}: plugin {key}')
        if settings.get('pluginConfigs', {}).get(key, {}).get('options') != PLUGIN_OPTIONS.get(name, {'option': 1}):
            gaps.append(f'{claude}: pluginConfigs {key} options')
        store = folder / 'store' / store_file(name, OLD_MARKETPLACE)
        gaps += [f'{store}: key {kind}:{place}' for kind in ('notices', 'backup')
                 if f'{kind}:{place}' not in _json(store)]
        gaps += [str(path) for path in (folder / 'cache' / OLD_MARKETPLACE / name, store,
                                        folder / 'data' / f'{name}-{OLD_MARKETPLACE}') if not path.exists()]
    return gaps


def _strings(data) -> list[str]:
    """Every string value in a JSON document, at any depth."""
    if isinstance(data, str):
        return [data]
    if isinstance(data, dict):
        return [text for value in data.values() for text in _strings(value)]
    if isinstance(data, list):
        return [text for value in data for text in _strings(value)]
    return []


def _names_token(value: str, token: str) -> bool:
    """A machine-list value holds `token` as a whole: an id equal to it, a plugin id ending in it (an `@` token), or a
    placeholder path starting with it."""
    return value == token or (token.startswith('@') and value.endswith(token)) or value.startswith(token + '/')


def _meta_names(database: Path) -> list[str]:
    connection = sqlite3.connect(database)
    try:
        return [row[0] for row in connection.execute('SELECT name FROM meta')]
    except sqlite3.Error:
        return []
    finally:
        connection.close()


def _wal_row_gaps(state: Path) -> list[str]:
    """The token store's WAL-only row: absent from a copy of the main file alone, present with its -wal. Copies in a
    scratch folder: opening the real files would checkpoint them."""
    database, wal = state / TOKENS_DB, state / (TOKENS_DB + '-wal')
    if not (database.is_file() and wal.is_file()):
        return [f'{database}: the main file and its write-ahead log']
    gaps = []
    with tempfile.TemporaryDirectory() as scratch:
        alone, both = Path(scratch) / 'alone', Path(scratch) / 'both'
        for folder, names in ((alone, (database,)), (both, (database, wal))):
            folder.mkdir()
            for path in names:
                shutil.copy2(path, folder / path.name)
        if WAL_ONLY_ROW[0] in _meta_names(alone / TOKENS_DB):
            gaps.append(f'{TOKENS_DB}: the main file alone holds {WAL_ONLY_ROW[0]}: not only in the write-ahead log')
        if WAL_ONLY_ROW[0] not in _meta_names(both / TOKENS_DB):
            gaps.append(f'{TOKENS_DB}: the write-ahead log does not hold {WAL_ONLY_ROW[0]}')
    return gaps


def _session_named(project: Path, name: str) -> bool:
    path = project / '.claude' / 'session-roles' / 'sessions.db'
    if not path.is_file():
        return False
    connection = sqlite3.connect(f'{path.resolve().as_uri()}?mode=ro', uri=True)
    try:
        return connection.execute('SELECT COUNT(*) FROM sessions WHERE name = ?', (name,)).fetchone()[0] > 0
    except sqlite3.Error:
        return False
    finally:
        connection.close()

