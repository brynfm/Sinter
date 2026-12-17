"""Migrate's plugin step (spec M2e, M2g, M4.5; plan j285 T8): the old marketplace switched to the new name through the
`claude plugin` CLI, then the plugin store and data copied to the new names.

Registry files are never edited here: every change goes through RUN_CLAUDE (tests replace it), one call per act, with
CLAUDE_CONFIG_DIR = the config folder it acts on. Every input (registry files, enabledPlugins, pluginConfigs options,
store files, data dirs) comes from the saved copies (M3), never the live files: the CLI's own remove prunes them. No
resume: a crash anywhere -> `migrate --rollback <stamp>`, then start over (M4.5, M7).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path

from sinterlib import migrate_store
from sinterlib.migrate_quiet import NO_WINDOW, find_claude
from sinterlib.migrate_store import CreatedList, SAVED_DIR, SavedSet, write_atomic
from sinterlib.old_names import NEW_MARKETPLACE, OLD_MARKETPLACE
from sinterlib.plan import same_setting

CLAUDE_TIMEOUT_SECONDS = 300  # one `claude plugin` call; install copies a plugin into the cache
USER_SCOPE = 'user'
OPTIONS_KEY = 'options'
# CRASH_POINT step names, each called 'before' and 'after' its act (T9/T10 parametrise over them):
CRASH_REMOVE = 'plugins:remove'  # (i)
CRASH_ADD = 'plugins:add'  # (ii)
CRASH_INSTALL = 'plugins:install'  # (iii), per plugin
CRASH_DISABLE = 'plugins:disable'  # (iii), a plugin saved disabled
CRASH_CONFIGURE = 'plugins:configure'  # (iv), a plugin with saved options
CRASH_STORE = 'plugins:store'  # (vi), per store file
CRASH_DATA = 'plugins:data'  # (vi), per data dir
CRASH_STEPS = (CRASH_REMOVE, CRASH_ADD, CRASH_INSTALL, CRASH_DISABLE, CRASH_CONFIGURE, CRASH_STORE, CRASH_DATA)
DRIVE_PATH = re.compile(r'^([A-Za-z]):(.*)$')
CLI_CONFIG_FILES = ('.claude.json', 'backups')  # the CLI makes these under CLAUDE_CONFIG_DIR when absent (probes)
CRASH_CHECKED = 'plugins:refusals'  # no crash point: the step name in the stop line of a saved-copy refusal


def run_claude(args: list[str], env: dict, stdin: str | None) -> tuple[int, str]:
    """`claude plugin <args[1:]>` (args[0] must be `plugin`: no other subcommand, none calls a model) with the command
    line found from `env` (migrate_quiet.find_claude), run with `env`; (exit code, output)."""
    if not args or args[0] != 'plugin':
        return 2, f'refused: only `claude plugin ...` runs here, not {args[:1]}'
    claude = find_claude(env)
    if claude is None:
        return 127, 'claude command line not found'
    try:
        done = subprocess.run([str(claude), 'plugin', *args[1:]], env=dict(env), input=stdin, capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=CLAUDE_TIMEOUT_SECONDS,
                              creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, str(error)
    return done.returncode, (done.stdout or '') + (done.stderr or '')


RUN_CLAUDE = run_claude  # (args after `claude`, env, stdin) -> (exit code, output); called through this module global


def _crash(step: str, when: str) -> None:
    migrate_store.CRASH_POINT(step, when)  # through the store's global: one seam for every migrate crash point


# --- names and reads ---

def store_name(plugin: str, marketplace: str) -> str:
    """Claude Code's plugin store file: `<plugin>_<marketplace>-<sha256 of plugin@marketplace, 12 hex>.json`."""
    digest = hashlib.sha256(f'{plugin}@{marketplace}'.encode('utf-8')).hexdigest()[:12]
    return f'{plugin}_{marketplace}-{digest}.json'


def _norm(path: Path | str) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _object(data) -> dict:
    return data if isinstance(data, dict) else {}


def _json_file(path: Path) -> dict:
    try:
        return _object(json.loads(path.read_text(encoding='utf-8')))
    except (OSError, ValueError):
        return {}


class _Saved:
    """The saved copies of one config folder's files, looked up by live path."""

    def __init__(self, saved: SavedSet) -> None:
        self.copies = saved.folder / SAVED_DIR
        self.entries = {_norm(key): entry for key, entry in saved.files.items()}

    def json(self, live: Path) -> dict:
        entry = self.entries.get(_norm(live))
        return _json_file(self.copies / entry.copy) if entry is not None and entry.present else {}

    def copy_of(self, live: Path) -> Path | None:
        entry = self.entries.get(_norm(live))
        return self.copies / entry.copy if entry is not None and entry.present else None

    def under(self, folder: Path) -> list[tuple[str, Path]]:
        """(path relative to `folder`, saved copy) for each present saved file under `folder`."""
        root = _norm(folder) + os.sep
        return sorted((key[len(root):], self.copies / entry.copy) for key, entry in self.entries.items()
                      if key.startswith(root) and entry.present)


def _old_plugins(installed: dict) -> list[str]:
    suffix = '@' + OLD_MARKETPLACE
    return [key[:-len(suffix)] for key in _object(installed.get('plugins')) if str(key).endswith(suffix)]


def _triggered(known: dict, installed: dict) -> bool:
    return OLD_MARKETPLACE in known or bool(_old_plugins(installed))


def moved_plugins(claude_dir: Path, saved: SavedSet | None = None) -> list[str]:
    """The old-marketplace plugins M4.5 moves to the new marketplace in this config folder ([] when it does not run).
    Read from `saved` when given (apply), else the live files (plan)."""
    plugins = claude_dir / 'plugins'
    read = _Saved(saved).json if saved is not None else _json_file
    installed = read(plugins / 'installed_plugins.json')
    return _old_plugins(installed) if _triggered(read(plugins / 'known_marketplaces.json'), installed) else []


def plugin_trigger(claude_dir: Path, saved: SavedSet | None = None) -> bool:
    """M4.5 runs: `known_marketplaces.json` holds the old marketplace or `installed_plugins.json` any plugin from it.
    Read from `saved` when given (apply, rollback), else the live files (plan)."""
    plugins = claude_dir / 'plugins'
    read = _Saved(saved).json if saved is not None else _json_file
    return _triggered(read(plugins / 'known_marketplaces.json'), read(plugins / 'installed_plugins.json'))


# --- refusals (M2e, M2g) ---

def scope_refusals(claude_dir: Path, installed_file: dict | None = None) -> list[str]:
    """Each old-marketplace install entry whose scope is not user (it lives in a project's settings: outside M3).
    `installed_file` = the saved `installed_plugins.json` (apply); None = the live file (plan)."""
    if installed_file is None:
        installed_file = _json_file(claude_dir / 'plugins' / 'installed_plugins.json')
    installed = _object(installed_file.get('plugins'))
    refusals = []
    for plugin in _old_plugins({'plugins': installed}):
        key = f'{plugin}@{OLD_MARKETPLACE}'
        entries = installed[key] if isinstance(installed[key], list) else [installed[key]]
        for entry in entries:
            scope = _object(entry).get('scope')
            if scope != USER_SCOPE:
                where = _object(entry).get('projectPath')
                refusals.append(f'{claude_dir}: {key} installed with scope {scope}'
                                + (f' ({where})' if where else '') + f'; only {USER_SCOPE} scope migrates')
    return refusals


def options_refusals(settings: dict) -> list[str]:
    """Each old-marketplace `pluginConfigs` entry holding any key besides `options` (configure carries options only)."""
    refusals = []
    suffix = '@' + OLD_MARKETPLACE
    for key, value in _object(settings.get('pluginConfigs')).items():
        if not str(key).endswith(suffix):
            continue
        others = sorted(set(value) - {OPTIONS_KEY}) if isinstance(value, dict) else ['(not an object)']
        if others:
            refusals.append(f'pluginConfigs {key} holds keys besides {OPTIONS_KEY}: {", ".join(others)}')
    return refusals


# --- store keys ---

def _split_drive(text: str) -> tuple[str, str]:
    match = DRIVE_PATH.match(text)
    return (match.group(1), match.group(2)) if match else ('', text)


def _path_text(path: Path | str) -> str:
    return str(path).replace('\\', '/').rstrip('/')


def rewrite_store_keys(data: dict, old: Path, new: Path) -> dict:
    """Keys `<k>:<path>` whose path is `old` (drive letter any case, either slash) -> `<k>:<new>` in the matched key's
    drive-letter case and slash form; the old key dropped, order kept, values untouched. A new key already there
    keeps its own value (written under the new folder: newer). Two old keys onto one new key (`C:/x/`, `C:/x`):
    equal values merge, different ones raise ValueError naming both."""
    old_drive, old_rest = _split_drive(_path_text(old))
    new_drive, new_rest = _split_drive(_path_text(new))
    renamed: dict[str, str] = {}
    for key in data:
        kind, colon, place = str(key).partition(':')
        if not colon:
            continue
        drive, rest = _split_drive(place.replace('\\', '/').rstrip('/'))
        if rest != old_rest or drive.lower() != old_drive.lower():
            continue
        drive_text = new_drive.upper() if drive.isupper() else new_drive.lower()
        text = (f'{drive_text}:' if new_drive else '') + new_rest
        if '\\' in place and '/' not in place:
            text = text.replace('/', '\\')
        renamed[key] = f'{kind}:{text}'
    result: dict = {}
    source: dict[str, str] = {}
    for key, value in data.items():
        target = renamed.get(key, key)
        if key in renamed and target in data and target not in renamed:
            continue  # the new-folder key wins
        if target in result:
            if result[target] != value:
                raise ValueError(f'store keys {source[target]} and {key} both become {target}, values differ')
            continue
        result[target] = value
        source[target] = key
    return result


# --- verify (v) ---

def _same(live, want) -> bool:
    if isinstance(want, dict):
        return isinstance(live, dict) and set(live) == set(want) and all(_same(live[key], want[key]) for key in want)
    return same_setting(live, want)


def expected_view(checkout: Path, enabled: dict[str, bool]) -> dict:
    """The settings the switch should leave when M2a's view is not given: the new marketplace at `<checkout>/mods`,
    each plugin's saved enabled state under the new name."""
    return {'extraKnownMarketplaces': {NEW_MARKETPLACE: {'source': {'source': 'directory',
                                                                    'path': (checkout / 'mods').as_posix()}}},
            'enabledPlugins': {f'{plugin}@{NEW_MARKETPLACE}': on for plugin, on in enabled.items()}}


def plugin_options(installed: dict, settings: dict) -> dict[str, dict | None]:
    """(iv), (v): each old-marketplace plugin of `installed` (installed_plugins.json) -> its `pluginConfigs` options in
    `settings` (None: no entry). A config of a plugin not installed is never configured, so never compared."""
    configs = _object(settings.get('pluginConfigs'))
    return {plugin: _object(configs[f'{plugin}@{OLD_MARKETPLACE}']).get(OPTIONS_KEY)
            if f'{plugin}@{OLD_MARKETPLACE}' in configs else None for plugin in _old_plugins(installed)}


def saved_options(saved: SavedSet, claude_dir: Path) -> dict[str, dict | None]:
    """plugin_options on `claude_dir`'s saved copies: what (v) compared, for `migrate --verify` (M5)."""
    reader = _Saved(saved)
    return plugin_options(reader.json(claude_dir / 'plugins' / 'installed_plugins.json'),
                          reader.json(claude_dir / 'settings.json'))


def verify_plugins(claude_dir: Path, options: dict[str, dict | None], view: dict) -> list[str]:
    """(v): live `pluginConfigs` options per plugin equal the saved ones (no entry on both sides = equal);
    `extraKnownMarketplaces.<new>` and each `enabledPlugins.<p>@<new>` equal `view` (same_setting)."""
    settings = _json_file(claude_dir / 'settings.json')
    configs = _object(settings.get('pluginConfigs'))
    problems = []
    for plugin, want in options.items():
        key = f'{plugin}@{NEW_MARKETPLACE}'
        live = _object(configs.get(key)).get(OPTIONS_KEY) if key in configs else None
        if live != want:
            problems.append(f'{claude_dir}: pluginConfigs {key} options {live!r}, saved {want!r}')
    for section in ('extraKnownMarketplaces', 'enabledPlugins'):
        live_section = _object(settings.get(section))
        for key, want in _object(view.get(section)).items():
            if not _same(live_section.get(key), want):
                problems.append(f'{claude_dir}: {section}.{key} = {live_section.get(key)!r}, wanted {want!r}')
    return problems


# --- the step ---

class _Stop(Exception):
    pass


def _call(claude_dir: Path, env: Mapping[str, str], step: str, args: list[str], stdin: str | None = None) -> None:
    _crash(step, 'before')
    code, output = RUN_CLAUDE(['plugin', *args], {**env, 'CLAUDE_CONFIG_DIR': str(claude_dir)}, stdin)
    _crash(step, 'after')
    if code != 0:
        raise _Stop(f'{claude_dir}: `claude plugin {" ".join(args)}` exit {code}: {output.strip()}')


def _listed(created: CreatedList, path: Path) -> None:
    try:
        created.add(path)
    except ValueError as error:
        raise _Stop(str(error)) from None


def _residue(claude_dir: Path) -> list[str]:
    """Old-marketplace entries left after (i): the registry and settings hold none once remove has run."""
    plugins = claude_dir / 'plugins'
    known, installed = _json_file(plugins / 'known_marketplaces.json'), _json_file(plugins / 'installed_plugins.json')
    settings = _json_file(claude_dir / 'settings.json')
    suffix = '@' + OLD_MARKETPLACE
    found = [f'known_marketplaces.json {OLD_MARKETPLACE}'] if OLD_MARKETPLACE in known else []
    found += [f'installed_plugins.json {plugin}@{OLD_MARKETPLACE}' for plugin in _old_plugins(installed)]
    if OLD_MARKETPLACE in _object(settings.get('extraKnownMarketplaces')):
        found.append(f'settings.json extraKnownMarketplaces.{OLD_MARKETPLACE}')
    for section in ('enabledPlugins', 'pluginConfigs'):
        found += [f'settings.json {section}.{key}' for key in _object(settings.get(section)) if str(key).endswith(suffix)]
    return [f'{claude_dir}: {item} left after remove' for item in found]


def _copy_store(claude_dir: Path, plugin: str, source: Path, created: CreatedList,
                moved_from: Path | None, moved_to: Path | None) -> None:
    target = claude_dir / 'plugins' / 'store' / store_name(plugin, NEW_MARKETPLACE)
    _listed(created, target)
    _crash(CRASH_STORE, 'before')
    data = _json_file(source)
    try:
        rewritten = rewrite_store_keys(data, moved_from, moved_to) if moved_from and moved_to else data
    except ValueError as error:
        raise _Stop(f'{target}: {error}') from None
    if rewritten != data:
        write_atomic(target, (json.dumps(rewritten, indent=2) + '\n').encode('utf-8'))
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    _crash(CRASH_STORE, 'after')


def _copy_data(target: Path, files: list[tuple[str, Path]], created: CreatedList) -> None:
    if _norm(target) not in {_norm(path) for path in created.paths()}:
        _listed(created, target)  # listed at (iii) normally (the CLI may have made it); present and unlisted = stop
    _crash(CRASH_DATA, 'before')
    for relative, copy in files:
        place = target / relative
        place.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(copy, place)
    _crash(CRASH_DATA, 'after')


def run_plugin_step(claude_dir: Path, checkout: Path, saved: SavedSet, created: CreatedList,
                    moved_from: Path | None, moved_to: Path | None, *, env: Mapping[str, str],
                    view: dict | None = None) -> list[str]:
    """M4.5 (i)-(vi) for one config folder; [] = done or not triggered, else the stop lines (last: the rollback
    command). `env` = the base environment of each `claude` call (required: migrate's validated env); `view` = M2a's
    view of the settings (`expected_view` when None)."""
    reader = _Saved(saved)
    plugins_dir = claude_dir / 'plugins'
    installed = reader.json(plugins_dir / 'installed_plugins.json')
    if not _triggered(reader.json(plugins_dir / 'known_marketplaces.json'), installed):
        return []
    settings = reader.json(claude_dir / 'settings.json')
    names = _old_plugins(installed)
    enabled = {plugin: _object(settings.get('enabledPlugins')).get(f'{plugin}@{OLD_MARKETPLACE}') is True
               for plugin in names}
    options = plugin_options(installed, settings)
    refusals = scope_refusals(claude_dir, installed) + options_refusals(settings)  # M2e, M2g again: the saved state
    if refusals:
        return [*refusals, _rollback_line(saved, CRASH_CHECKED)]
    try:
        for name in CLI_CONFIG_FILES:  # made by the first call when absent; a present one untouched, not saved
            if not (claude_dir / name).exists():
                _listed(created, claude_dir / name)
    except _Stop as stop:
        return [str(stop), _rollback_line(saved, CRASH_REMOVE)]
    try:
        _call(claude_dir, env, CRASH_REMOVE, ['marketplace', 'remove', OLD_MARKETPLACE])  # (i)
    except _Stop as stop:
        return [str(stop), *_residue(claude_dir), _rollback_line(saved, CRASH_REMOVE)]
    problems = _residue(claude_dir)
    if problems:
        return [*problems, _rollback_line(saved, CRASH_REMOVE)]
    step = CRASH_ADD
    try:
        _listed(created, plugins_dir / 'cache' / NEW_MARKETPLACE)
        _call(claude_dir, env, CRASH_ADD, ['marketplace', 'add', str(checkout / 'mods')])  # (ii)
        if NEW_MARKETPLACE not in _json_file(plugins_dir / 'known_marketplaces.json'):
            raise _Stop(f'{claude_dir}: {NEW_MARKETPLACE} not registered after `marketplace add {checkout / "mods"}`')
        for plugin in names:
            plugin_id = f'{plugin}@{NEW_MARKETPLACE}'
            step = CRASH_INSTALL
            data = plugins_dir / 'data' / f'{plugin}-{NEW_MARKETPLACE}'
            _listed(created, data)  # the CLI may make it at install; present already = stop (rev 5.1 I-2)
            _call(claude_dir, env, CRASH_INSTALL, ['install', plugin_id])  # (iii)
            if not enabled[plugin]:
                step = CRASH_DISABLE
                _call(claude_dir, env, CRASH_DISABLE, ['disable', plugin_id])
            if options[plugin] is not None:
                step = CRASH_CONFIGURE
                _call(claude_dir, env, CRASH_CONFIGURE, ['configure', plugin_id, '--values-stdin'],
                      json.dumps(options[plugin]))  # (iv)
        step = 'plugins:verify'
        problems = verify_plugins(claude_dir, options, view if view is not None else expected_view(checkout, enabled))
        if problems:
            return [*problems, _rollback_line(saved, step)]  # (v)
        for plugin in names:  # (vi)
            step = CRASH_STORE
            source = reader.copy_of(plugins_dir / 'store' / store_name(plugin, OLD_MARKETPLACE))
            if source is not None:
                _copy_store(claude_dir, plugin, source, created, moved_from, moved_to)
            step = CRASH_DATA
            files = reader.under(plugins_dir / 'data' / f'{plugin}-{OLD_MARKETPLACE}')
            if files:
                _copy_data(plugins_dir / 'data' / f'{plugin}-{NEW_MARKETPLACE}', files, created)
    except _Stop as stop:
        return [str(stop), _rollback_line(saved, step)]
    return []


def _rollback_line(saved: SavedSet, step: str) -> str:
    return f'stopped at {step}: run `migrate --rollback {saved.folder.name}`, then start over'
