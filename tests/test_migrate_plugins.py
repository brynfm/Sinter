"""Migrate's plugin step (plan j285 T8; spec M2g, M2e, M4.5): marketplace switch through the `claude plugin` CLI and the
store copy. RUN_CLAUDE is a fake modelling the registry files per the plugin probes (remove prunes installed,
known, enabledPlugins, extraKnownMarketplaces, pluginConfigs and the data dir; keeps the cache with `.orphaned_at` and
the store; re-adding a registered path registers nothing). Old-side state comes from old_home."""
import json
import os
from pathlib import Path

import pytest

from old_home import PLUGIN_OPTIONS, build_old_home, store_file
from sinterlib import migrate_plugins, migrate_store
from sinterlib.migrate_plugins import (
    options_refusals, plugin_trigger, rewrite_store_keys, run_plugin_step, scope_refusals, store_name)
from sinterlib.migrate_quiet import claude_dirs
from sinterlib.migrate_store import CreatedList, SavedSources, save_copies
from sinterlib.old_names import MIGRATION_DIR, NEW_MARKETPLACE, OLD_MARKETPLACE

STAMP = '2026-12-06_120000'
OLD_FOLDER = Path('C:/Dev/OldName')
NEW_FOLDER = Path('C:/Dev/NewName')


def _norm(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except OSError:
        return {}


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding='utf-8')


class FakeClaude:
    """`claude plugin ...` on the registry files under the call's CLAUDE_CONFIG_DIR. `log` holds each call and each
    CRASH_POINT event in order; `created` (a CreatedList) = each create checked against it first."""

    def __init__(self) -> None:
        self.log: list[tuple] = []
        self.calls: list[tuple[list[str], dict, str | None]] = []
        self.created: CreatedList | None = None
        self.keep_residue = False
        self.add_registers_nothing = False  # PROBE2 B.2: a same-path re-add answers 0, registers nothing
        self.configure_options: dict | None = None  # set: configure writes these, not stdin's
        self.first_listed: list[str] | None = None  # created.json at the first call

    def __call__(self, args, env, stdin):
        self.calls.append((list(args), dict(env), stdin))
        self.log.append(('call', *args[1:3]))
        claude = Path(env['CLAUDE_CONFIG_DIR'])
        assert args[0] == 'plugin'
        if self.first_listed is None and self.created is not None:
            self.first_listed = [_norm(item) for item in self.created.paths()]
        for made in (claude / '.claude.json', claude / 'backups'):  # the CLI's own config under CLAUDE_CONFIG_DIR
            if not made.exists():
                self._check_listed(made)
                made.write_text('{}', encoding='utf-8') if made.suffix else made.mkdir(parents=True)
        if args[1] == 'marketplace':
            return getattr(self, '_' + args[2])(claude, args[3])
        return getattr(self, '_' + args[1])(claude, args[2], stdin)

    def _check_listed(self, path: Path) -> None:
        if self.created is not None:
            listed = [_norm(item) for item in self.created.paths()]
            assert any(_norm(path) == item or _norm(path).startswith(item + os.sep) for item in listed), path

    def _files(self, claude: Path):
        plugins = claude / 'plugins'
        return (plugins / 'known_marketplaces.json', plugins / 'installed_plugins.json', claude / 'settings.json')

    def _remove(self, claude: Path, name: str):
        known_path, installed_path, settings_path = self._files(claude)
        known, installed, settings = _read(known_path), _read(installed_path), _read(settings_path)
        if name not in known:
            return 1, f'Marketplace "{name}" not found'
        del known[name]
        settings.get('extraKnownMarketplaces', {}).pop(name, None)
        for key in [key for key in installed.get('plugins', {}) if key.endswith('@' + name)]:
            plugin = key.rsplit('@', 1)[0]
            for entry in installed['plugins'][key]:
                Path(entry['installPath'], '.orphaned_at').write_text('1', encoding='utf-8')
            if not self.keep_residue:
                del installed['plugins'][key]
            settings.get('enabledPlugins', {}).pop(key, None)
            settings.get('pluginConfigs', {}).pop(key, None)
            data = claude / 'plugins' / 'data' / f'{plugin}-{name}'
            if data.is_dir():
                for path in sorted(data.rglob('*'), reverse=True):
                    path.rmdir() if path.is_dir() else path.unlink()
                data.rmdir()
        _write(known_path, known), _write(installed_path, installed), _write(settings_path, settings)
        return 0, f'Successfully removed marketplace: {name}'

    def _add(self, claude: Path, source: str):
        known_path, _, settings_path = self._files(claude)
        known, settings = _read(known_path), _read(settings_path)
        if self.add_registers_nothing or any(_norm(entry['source']['path']) == _norm(source)
                                             for entry in known.values()):
            return 0, 'already on disk: registered nothing'
        name = _read(Path(source) / '.claude-plugin' / 'marketplace.json')['name']
        known[name] = {'source': {'source': 'directory', 'path': source}, 'installLocation': source}
        settings.setdefault('extraKnownMarketplaces', {})[name] = {'source': {'source': 'directory', 'path': source}}
        _write(known_path, known), _write(settings_path, settings)
        return 0, f'Successfully added marketplace: {name}'

    def _install(self, claude: Path, plugin_id: str, stdin):
        known_path, installed_path, settings_path = self._files(claude)
        plugin, name = plugin_id.rsplit('@', 1)
        known = _read(known_path)
        if name not in known:
            return 1, f'marketplace "{name}" not found'
        listed = _read(Path(known[name]['source']['path']) / '.claude-plugin' / 'marketplace.json')
        if plugin not in [entry['name'] for entry in listed.get('plugins', [])]:
            return 1, f'Plugin "{plugin}" not found in marketplace "{name}"'
        cache = claude / 'plugins' / 'cache' / name / plugin / '0.1.0'
        self._check_listed(cache)
        cache.mkdir(parents=True, exist_ok=True)
        installed, settings = _read(installed_path), _read(settings_path)
        installed.setdefault('plugins', {})[plugin_id] = [{'scope': 'user', 'installPath': cache.as_posix()}]
        settings.setdefault('enabledPlugins', {})[plugin_id] = True
        _write(installed_path, installed), _write(settings_path, settings)
        return 0, 'installed'

    def _installed(self, claude: Path, plugin_id: str) -> bool:
        return plugin_id in _read(self._files(claude)[1]).get('plugins', {})

    def _disable(self, claude: Path, plugin_id: str, stdin):
        if not self._installed(claude, plugin_id):
            return 1, 'not installed'
        settings = _read(claude / 'settings.json')
        settings.setdefault('enabledPlugins', {})[plugin_id] = False
        _write(claude / 'settings.json', settings)
        return 0, 'disabled'

    def _configure(self, claude: Path, plugin_id: str, stdin):
        if not self._installed(claude, plugin_id):
            return 1, f'No installed plugin has the id {plugin_id}'
        settings = _read(claude / 'settings.json')
        options = self.configure_options if self.configure_options is not None else json.loads(stdin)
        settings.setdefault('pluginConfigs', {})[plugin_id] = {'options': options}
        _write(claude / 'settings.json', settings)
        return 0, 'configured'


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(migrate_plugins, 'RUN_CLAUDE', fake)
    monkeypatch.setattr(migrate_store, 'CRASH_POINT', lambda step, when: fake.log.append(('crash', step, when)))
    return fake


def _checkout(folder: Path, plugins) -> Path:
    """`folder/mods` serving the new marketplace name with `plugins`."""
    _write(folder / 'mods' / '.claude-plugin' / 'marketplace.json',
           {'name': NEW_MARKETPLACE, 'plugins': [{'name': name, 'source': f'./{name}'} for name in plugins]})
    return folder


def _save(claude: Path) -> tuple[migrate_store.SavedSet, CreatedList]:
    plugins = claude / 'plugins'
    sources = SavedSources(
        files=[claude / 'settings.json', claude / 'settings.local.json', *sorted(plugins.glob('*.json')),
               *sorted((plugins / 'store').glob(f'*_{OLD_MARKETPLACE}-*'))],
        dirs=sorted((plugins / 'data').glob(f'*-{OLD_MARKETPLACE}')))
    stamp_dir = claude / MIGRATION_DIR / STAMP
    return save_copies(stamp_dir, sources), CreatedList(stamp_dir)


def _home(root: Path, **options):
    built = build_old_home(root, **options)
    built.assert_old()
    checkout = _checkout(built.checkout, built.plugins)  # one folder serving both names (PROBE2 B.4)
    return built, checkout


def _run(built, checkout, fake=None, claude=None, moved=(None, None)):
    claude = claude or built.claude
    saved, created = _save(claude)
    if fake is not None:
        fake.created = created
    return run_plugin_step(claude, checkout, saved, created, *moved, env=built.env), saved, created


def test_order_remove_add_install_configure_copy(tmp_path, fake):
    built, checkout = _home(tmp_path)
    problems, saved, created = _run(built, checkout, fake)
    assert problems == []
    calls = [entry for entry in fake.log if entry[0] == 'call']
    assert calls == [('call', 'marketplace', 'remove'), ('call', 'marketplace', 'add'),
                     ('call', 'install', f'coordinator@{NEW_MARKETPLACE}'),
                     ('call', 'configure', f'coordinator@{NEW_MARKETPLACE}')]
    assert fake.calls[0][0][3] == OLD_MARKETPLACE and fake.calls[1][0][3] == str(checkout / 'mods')
    configured = fake.log.index(('call', 'configure', f'coordinator@{NEW_MARKETPLACE}'))
    assert fake.log.index(('crash', 'plugins:store', 'before')) > configured
    plugins = built.claude / 'plugins'
    assert (plugins / 'store' / store_file('coordinator', NEW_MARKETPLACE)).is_file()
    assert (plugins / 'data' / f'coordinator-{NEW_MARKETPLACE}' / 'state.json').is_file()
    assert (plugins / 'store' / store_file('coordinator', OLD_MARKETPLACE)).is_file()  # store kept by remove
    known = _read(plugins / 'known_marketplaces.json')
    assert OLD_MARKETPLACE not in known and NEW_MARKETPLACE in known
    settings = _read(built.claude / 'settings.json')
    assert settings['pluginConfigs'] == {f'coordinator@{NEW_MARKETPLACE}': {'options': PLUGIN_OPTIONS['coordinator']}}


def test_zero_plugin_marketplace_removed(tmp_path, fake):
    built, checkout = _home(tmp_path, plugins={})
    problems, _, _ = _run(built, checkout, fake)
    assert problems == []
    assert [entry[1:] for entry in fake.log if entry[0] == 'call'] == [('marketplace', 'remove'), ('marketplace', 'add')]
    known = _read(built.claude / 'plugins' / 'known_marketplaces.json')
    assert OLD_MARKETPLACE not in known and NEW_MARKETPLACE in known


def test_disabled_plugin_stays_disabled(tmp_path, fake):
    built, checkout = _home(tmp_path, plugins={'alpha': True, 'beta': False})
    problems, _, _ = _run(built, checkout, fake)
    assert problems == []
    enabled = _read(built.claude / 'settings.json')['enabledPlugins']
    assert enabled == {f'alpha@{NEW_MARKETPLACE}': True, f'beta@{NEW_MARKETPLACE}': False}
    calls = [entry[1:] for entry in fake.log if entry[0] == 'call']
    assert calls.index(('disable', f'beta@{NEW_MARKETPLACE}')) == calls.index(('install', f'beta@{NEW_MARKETPLACE}')) + 1
    assert ('disable', f'alpha@{NEW_MARKETPLACE}') not in calls


@pytest.mark.parametrize('variant', ['no_key', 'remove_leaves_plugins'])
def test_remove_residue_without_key_stops_for_rollback(tmp_path, fake, variant):
    built, checkout = _home(tmp_path, marketplace=variant != 'no_key')
    fake.keep_residue = variant == 'remove_leaves_plugins'
    problems, saved, _ = _run(built, checkout, fake)
    assert problems and f'--rollback {saved.folder.name}' in problems[-1]
    assert any(f'coordinator@{OLD_MARKETPLACE}' in line for line in problems)
    assert [entry[1:] for entry in fake.log if entry[0] == 'call'] == [('marketplace', 'remove')]
    assert not (built.claude / 'plugins' / 'cache' / NEW_MARKETPLACE).exists()


def test_inputs_read_from_saved_copies(tmp_path, fake):
    built, checkout = _home(tmp_path, plugins={'alpha': True, 'beta': False})
    saved, created = _save(built.claude)
    settings = _read(built.claude / 'settings.json')
    settings['pluginConfigs'][f'alpha@{OLD_MARKETPLACE}'] = {'options': {'option': 'changed after save'}}
    settings['enabledPlugins'][f'beta@{OLD_MARKETPLACE}'] = True
    _write(built.claude / 'settings.json', settings)
    store = built.claude / 'plugins' / 'store' / store_file('alpha', OLD_MARKETPLACE)
    _write(store, {'changed': 'after save'})
    assert run_plugin_step(built.claude, checkout, saved, created, None, None, env=built.env) == []
    after = _read(built.claude / 'settings.json')
    assert after['pluginConfigs'][f'alpha@{NEW_MARKETPLACE}'] == {'options': {'option': 1}}
    assert after['enabledPlugins'][f'beta@{NEW_MARKETPLACE}'] is False
    new_store = _read(built.claude / 'plugins' / 'store' / store_file('alpha', NEW_MARKETPLACE))
    assert 'changed' not in new_store and any(key.startswith('notices:') for key in new_store)


def _tree(root: Path) -> set[str]:
    return {_norm(path) for path in root.rglob('*')}


def test_created_listed_before_each_create(tmp_path, fake):
    built, checkout = _home(tmp_path / 'probe', plugins={'alpha': True, 'beta': False})
    assert _run(built, checkout, fake)[0] == []
    points = [entry[1:] for entry in fake.log if entry[0] == 'crash']
    assert ('plugins:remove', 'before') in points and ('plugins:data', 'after') in points
    for index in range(len(points)):
        root = tmp_path / f'crash{index}'
        built, checkout = _home(root, plugins={'alpha': True, 'beta': False})
        saved, created = _save(built.claude)
        before = _tree(root)
        crash = FakeClaude()
        crash.created = created
        seen = []

        def crash_point(step, when, index=index, seen=seen):
            seen.append((step, when))
            if len(seen) - 1 == index:
                raise SystemExit(f'crash at {step} {when}')

        migrate_plugins.RUN_CLAUDE, migrate_store.CRASH_POINT = crash, crash_point
        with pytest.raises(SystemExit):
            run_plugin_step(built.claude, checkout, saved, created, None, None, env=built.env)
        listed = [_norm(path) for path in created.paths()]
        saved_paths = {_norm(key) for key in saved.files}
        stamp = _norm(saved.folder)
        for path in sorted(_tree(root) - before):
            assert (path in saved_paths or path.startswith(stamp + os.sep) or path.endswith('.orphaned_at')
                    or any(path == item or path.startswith(item + os.sep) for item in listed)), (points[index], path)


def test_run_claude_runs_only_plugin_subcommands(tmp_path):
    code, output = migrate_plugins.run_claude(['-p', 'hi'], {'HOME': str(tmp_path)}, None)
    assert code == 2 and 'refused' in output


def test_store_name_rule_pins():
    assert store_name('coordinator', NEW_MARKETPLACE).endswith('-b5f75e20ebad.json')
    assert store_name('coordinator', OLD_MARKETPLACE).endswith('-95f2be3e0b94.json')
    assert store_name('alpha', 'oldname') == store_file('alpha', 'oldname')


def test_store_keys_follow_moved_from(tmp_path, fake):
    built = build_old_home(tmp_path, moved_from=OLD_FOLDER)
    built.assert_old()
    checkout = _checkout(tmp_path / 'newname', built.plugins)
    problems, _, _ = _run(built, checkout, fake, moved=(OLD_FOLDER, NEW_FOLDER))
    assert problems == []
    store = _read(built.claude / 'plugins' / 'store' / store_file('coordinator', NEW_MARKETPLACE))
    assert 'notices:C:/Dev/NewName' in store and 'backup:C:/Dev/NewName' in store
    assert not any('OldName' in key for key in store)


def test_backup_drive_spellings_stay_two_keys():
    data = {'backup:c:/Dev/OldName': 1, 'backup:C:/Dev/OldName': 2, 'memory:C:\\Dev\\OldName': 3,
            'notices:C:/Dev/OldNameOther': 4, 'paneOpened': 'C:/Dev/OldName'}
    assert rewrite_store_keys(data, OLD_FOLDER, NEW_FOLDER) == {
        'backup:c:/Dev/NewName': 1, 'backup:C:/Dev/NewName': 2, 'memory:C:\\Dev\\NewName': 3,
        'notices:C:/Dev/OldNameOther': 4, 'paneOpened': 'C:/Dev/OldName'}


def test_no_moved_from_no_key_rewrite(tmp_path, fake):
    built, checkout = _home(tmp_path)
    problems, _, _ = _run(built, checkout, fake)
    assert problems == []
    store = built.claude / 'plugins' / 'store'
    old = store / store_file('coordinator', OLD_MARKETPLACE)
    assert (store / store_file('coordinator', NEW_MARKETPLACE)).read_bytes() == old.read_bytes()


def test_every_call_carries_config_dir_per_account(tmp_path, fake):
    built, checkout = _home(tmp_path, accounts=('work',))
    folders = claude_dirs(built.env)
    assert len(folders) == 2
    for claude in folders:
        before = len(fake.calls)
        problems, _, _ = _run(built, checkout, fake, claude=claude)
        assert problems == []
        mine = fake.calls[before:]
        assert mine and all(env['CLAUDE_CONFIG_DIR'] == str(claude) for _, env, _ in mine)


def test_non_user_scope_refused_listed(tmp_path):
    built = build_old_home(tmp_path, plugins={'alpha': True, 'beta': False}, scope='project')
    built.assert_old()
    refusals = scope_refusals(built.claude)
    assert len(refusals) == 2
    assert any(f'alpha@{OLD_MARKETPLACE}' in line for line in refusals)
    assert any(f'beta@{OLD_MARKETPLACE}' in line and 'project' in line for line in refusals)
    user = build_old_home(tmp_path / 'user')
    assert scope_refusals(user.claude) == []


def test_options_other_keys_refused():
    settings = {'pluginConfigs': {f'alpha@{OLD_MARKETPLACE}': {'options': {}, 'secret': 1},
                                  f'beta@{OLD_MARKETPLACE}': {'options': {'option': 1}},
                                  'gamma@othermarket': {'extra': 1}}}
    refusals = options_refusals(settings)
    assert len(refusals) == 1 and f'alpha@{OLD_MARKETPLACE}' in refusals[0] and 'secret' in refusals[0]
    assert options_refusals({}) == []


def test_neither_key_nor_plugins_skips(tmp_path, fake):
    built, checkout = _home(tmp_path, marketplace=False, plugins={})
    assert not plugin_trigger(built.claude)
    problems, saved, created = _run(built, checkout, fake)
    assert problems == [] and fake.calls == [] and created.paths() == []
    assert not plugin_trigger(built.claude, saved)
    registered = build_old_home(tmp_path / 'registered', plugins={})
    assert plugin_trigger(registered.claude)
    installed_only = build_old_home(tmp_path / 'installed', marketplace=False)
    assert plugin_trigger(installed_only.claude)


def test_present_new_data_dir_stops_before_install(tmp_path, fake):
    built, checkout = _home(tmp_path)
    data = built.claude / 'plugins' / 'data' / f'coordinator-{NEW_MARKETPLACE}'
    data.mkdir(parents=True)
    problems, saved, created = _run(built, checkout, fake)
    assert problems and str(data) in problems[0] and f'--rollback {saved.folder.name}' in problems[-1]
    assert ('call', 'install', f'coordinator@{NEW_MARKETPLACE}') not in fake.log
    assert list(data.iterdir()) == [] and _norm(data) not in [_norm(path) for path in created.paths()]


@pytest.mark.parametrize('present', [False, True])
def test_cli_config_files_listed_before_first_call(tmp_path, fake, present):
    built, checkout = _home(tmp_path)
    config, backups = built.claude / '.claude.json', built.claude / 'backups'
    if present:
        config.write_text('{"kept": true}', encoding='utf-8')
    problems, _, created = _run(built, checkout, fake)
    assert problems == []
    listed = [_norm(path) for path in created.paths()]
    assert _norm(backups) in fake.first_listed and _norm(backups) in listed
    assert (_norm(config) in fake.first_listed) is not present and (_norm(config) in listed) is not present
    if present:
        assert config.read_text(encoding='utf-8') == '{"kept": true}'


@pytest.mark.parametrize('refusal', ['scope', 'options'])
def test_saved_refusals_stop_before_any_call(tmp_path, fake, refusal):
    built, checkout = _home(tmp_path, scope='project' if refusal == 'scope' else 'user')
    settings_path = built.claude / 'settings.json'
    if refusal == 'options':
        settings = _read(settings_path)
        settings['pluginConfigs'][f'coordinator@{OLD_MARKETPLACE}']['secret'] = 1
        _write(settings_path, settings)
    saved, created = _save(built.claude)
    if refusal == 'scope':  # live fixed after save: the saved copy still refuses
        installed_path = built.claude / 'plugins' / 'installed_plugins.json'
        installed = _read(installed_path)
        for entries in installed['plugins'].values():
            for entry in entries:
                entry['scope'] = 'user'
        _write(installed_path, installed)
    else:
        settings = _read(settings_path)
        del settings['pluginConfigs'][f'coordinator@{OLD_MARKETPLACE}']['secret']
        _write(settings_path, settings)
    problems = run_plugin_step(built.claude, checkout, saved, created, None, None, env=built.env)
    assert fake.calls == [] and created.paths() == []
    assert any(('project' if refusal == 'scope' else 'secret') in line for line in problems)
    assert f'--rollback {saved.folder.name}' in problems[-1]


def test_env_required(tmp_path):
    built, checkout = _home(tmp_path)
    saved, created = _save(built.claude)
    with pytest.raises(TypeError):
        run_plugin_step(built.claude, checkout, saved, created, None, None)


def test_two_old_keys_onto_one_new_key(tmp_path, fake):
    clash = {'notices:C:/Dev/OldName/': 'A', 'notices:C:/Dev/OldName': 'B'}
    with pytest.raises(ValueError) as error:
        rewrite_store_keys(clash, OLD_FOLDER, NEW_FOLDER)
    assert 'notices:C:/Dev/OldName/' in str(error.value) and 'notices:C:/Dev/OldName' in str(error.value)
    same = {'notices:C:/Dev/OldName/': 'A', 'notices:C:/Dev/OldName': 'A', 'other': 1}
    assert rewrite_store_keys(same, OLD_FOLDER, NEW_FOLDER) == {'notices:C:/Dev/NewName': 'A', 'other': 1}
    built = build_old_home(tmp_path, moved_from=OLD_FOLDER)
    built.assert_old()
    checkout = _checkout(tmp_path / 'newname', built.plugins)
    store = built.claude / 'plugins' / 'store' / store_file('coordinator', OLD_MARKETPLACE)
    data = _read(store)
    data['notices:C:/Dev/OldName/'] = {'seen': ['other']}
    _write(store, data)
    problems, _, _ = _run(built, checkout, fake, moved=(OLD_FOLDER, NEW_FOLDER))
    assert 'notices:C:/Dev/OldName/' in problems[0] and 'plugins:store' in problems[-1]
    assert not (built.claude / 'plugins' / 'store' / store_file('coordinator', NEW_MARKETPLACE)).exists()


def test_add_registering_nothing_stops(tmp_path, fake):
    built, checkout = _home(tmp_path)
    fake.add_registers_nothing = True
    problems, saved, _ = _run(built, checkout, fake)
    assert problems and 'plugins:add' in problems[-1] and f'--rollback {saved.folder.name}' in problems[-1]
    assert [entry[1:] for entry in fake.log if entry[0] == 'call'] == [('marketplace', 'remove'), ('marketplace', 'add')]


def test_verify_mismatch_stops_before_copy(tmp_path, fake):
    built, checkout = _home(tmp_path)
    fake.configure_options = {'other': 2}
    problems, saved, _ = _run(built, checkout, fake)
    assert problems and 'plugins:verify' in problems[-1] and f'--rollback {saved.folder.name}' in problems[-1]
    assert any('pluginConfigs' in line for line in problems)
    assert ('crash', 'plugins:store', 'before') not in fake.log
    assert not (built.claude / 'plugins' / 'store' / store_file('coordinator', NEW_MARKETPLACE)).exists()
