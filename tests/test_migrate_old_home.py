"""The old-home builder and the root-test confinement (plan j285 T1)."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import env_prefixes
from old_home import (LLAMA_BUILD, LLAMA_MODEL, OldHome, PI_RUN, TEST_SLUG_EXTRA, TOKENS_DB, WAL_ONLY_ROW, build_old_home,
                      store_file)
from sinterlib.old_names import NEW_MARKETPLACE, NEW_STATE, OLD_EXTENSION, OLD_MARKETPLACE, OLD_STATE

TEMP_AT_IMPORT = {name: os.environ.get(name) for name in ('TEMP', 'TMP', 'TMPDIR')}
ROOT_MOVERS = ('ACCOUNTS', 'AG_STATE', 'BACKUP_MACHINE', 'DESIGN_SYSTEMS_SHIPPED', 'PI_GUARD_CONFIG', 'PI_STATE',
               'TESTS_DIR')  # after a product prefix: each names a state file or folder in the shipped code
XDG_NAMES = ('XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME', 'XDG_CACHE_HOME')
FONTS_SAVED = {'Mono Regular (TrueType)': 'C:/fonts/a.ttf', 'Other (TrueType)': 'b.ttf'}


def _rows(folder: Path) -> list[str]:
    connection = sqlite3.connect(folder / TOKENS_DB)
    try:
        return [row[0] for row in connection.execute('SELECT name FROM meta ORDER BY name')]
    finally:
        connection.close()


def test_old_home_holds_every_old_thing(tmp_path):
    moved_from = tmp_path / 'OldName'
    built = build_old_home(tmp_path / 'machine', plugins={'coordinator': True, 'guard': False},
                           accounts=('work',), moved_from=moved_from)
    assert isinstance(built, OldHome)
    built.assert_old()
    state = built.claude / OLD_STATE
    bulk = [built.local / OLD_STATE / 'pi' / 'work' / PI_RUN, built.local / OLD_STATE / 'llama' / 'models' / LLAMA_MODEL,
            built.local / OLD_STATE / 'llama' / 'key', state / 'tests' / TEST_SLUG_EXTRA,
            built.local / OLD_STATE / 'llama' / LLAMA_BUILD]
    assert all(path.exists() for path in bulk)
    assert any(path.is_file() for path in bulk[0].iterdir())
    assert (built.local / OLD_STATE / 'llama' / 'models' / LLAMA_MODEL).stat().st_size > 0
    assert any(path.is_file() for path in bulk[3].iterdir())
    alone, both = tmp_path / 'alone', tmp_path / 'both'
    for folder, names in ((alone, (TOKENS_DB,)), (both, (TOKENS_DB, TOKENS_DB + '-wal'))):
        folder.mkdir()
        for name in names:
            shutil.copy2(state / name, folder / name)
    assert WAL_ONLY_ROW[0] not in _rows(alone)
    assert WAL_ONLY_ROW[0] in _rows(both)
    store = built.claude / 'plugins' / 'store' / store_file('guard', OLD_MARKETPLACE)
    assert f'notices:{moved_from.as_posix()}' in store.read_text(encoding='utf-8')
    assert (built.home / '.claude-work' / 'plugins' / 'store' / store_file('coordinator', OLD_MARKETPLACE)).is_file()
    for value in built.env.values():
        assert Path(value).is_relative_to(built.root)


def test_assert_old_fails_on_new_home(tmp_path):
    built = build_old_home(tmp_path, antigravity=False)
    (built.claude / NEW_STATE / 'tests').mkdir(parents=True)
    built.assert_old()  # tests/ alone may exist under the new name
    (built.claude / NEW_STATE / 'installed.json').write_text('{}', encoding='utf-8')
    with pytest.raises(AssertionError, match='new state'):
        built.assert_old()
    (built.claude / NEW_STATE / 'installed.json').unlink()
    (built.claude / OLD_STATE / 'machine.json').unlink()
    with pytest.raises(AssertionError, match='machine.json'):
        built.assert_old()


def _edit_json(path: Path, change) -> None:
    data = json.loads(path.read_text(encoding='utf-8'))
    path.write_text(json.dumps(change(data), indent=2), encoding='utf-8')


def _drop_old_extension(built):
    _edit_json(built.claude / OLD_STATE / 'machine.json',
               lambda machine: {**machine, 'extensions': [name for name in machine['extensions']
                                                          if name != OLD_EXTENSION]})


def _drop_settings_key(key):
    def change(built):
        _edit_json(built.claude / 'settings.json', lambda settings: {k: v for k, v in settings.items() if k != key})
    return change


def _drop_store_backup_key(built):
    _edit_json(built.claude / 'plugins' / 'store' / store_file('coordinator', OLD_MARKETPLACE),
               lambda store: {key: value for key, value in store.items() if not key.startswith('backup:')})


def _blank_log(built):
    wal = built.claude / OLD_STATE / (TOKENS_DB + '-wal')
    wal.write_bytes(b'\0' * wal.stat().st_size)


def _row_into_main_file(built):
    state, scratch = built.claude / OLD_STATE, built.root / 'scratch'
    scratch.mkdir()
    for name in (TOKENS_DB, TOKENS_DB + '-wal'):
        shutil.copy2(state / name, scratch / name)
    connection = sqlite3.connect(scratch / TOKENS_DB)
    try:
        connection.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    finally:
        connection.close()
    shutil.copy2(scratch / TOKENS_DB, state / TOKENS_DB)  # the -wal stays: still not empty


def _drop_path(*parts):
    def change(built):
        path = built.local.joinpath(OLD_STATE, *parts)
        shutil.rmtree(path) if path.is_dir() else path.unlink()
    return change


def _drop_test_records(built):
    shutil.rmtree(built.claude / OLD_STATE / 'tests' / TEST_SLUG_EXTRA)


def _new_local_state(built):
    (built.local / NEW_STATE).mkdir(parents=True)


def _new_marketplace_key(file, *keys):
    """T1-N3: a new-marketplace entry added beside the old ones, at `keys` in the config file `file`."""
    def change(built):
        def add(data):
            inner = data
            for key in keys[:-1]:
                inner = inner.setdefault(key, {})
            name = keys[-1]
            inner[name if name == NEW_MARKETPLACE else f'{name}@{NEW_MARKETPLACE}'] = True
            return data
        _edit_json(built.claude.joinpath(*file), add)
    return change


@pytest.mark.parametrize('change, gap', [
    (_drop_old_extension, f'(?m)^machine\\.json: {re.escape(OLD_EXTENSION)}$'),
    (_drop_settings_key('pluginConfigs'), 'pluginConfigs'),
    (_drop_store_backup_key, 'backup:'),
    (_drop_settings_key('hooks'), 'SessionStart'),
    (_blank_log, 'write-ahead log'),
    (_row_into_main_file, 'write-ahead log'),
    (_new_local_state, 'new state'),
    (_drop_path('pi', 'work', PI_RUN), 'work'),
    (_drop_path('llama', 'models', LLAMA_MODEL), 'models'),
    (_drop_path('llama', 'key'), 'key'),
    (_drop_path('llama', LLAMA_BUILD), LLAMA_BUILD),
    (_drop_test_records, TEST_SLUG_EXTRA),
    (_new_marketplace_key(('settings.json',), 'enabledPlugins', 'coordinator'), 'new marketplace key'),
    (_new_marketplace_key(('settings.json',), 'extraKnownMarketplaces', NEW_MARKETPLACE), 'new marketplace key'),
    (_new_marketplace_key(('plugins', 'installed_plugins.json'), 'plugins', 'coordinator'), 'new marketplace key'),
    (_new_marketplace_key(('plugins', 'known_marketplaces.json'), NEW_MARKETPLACE), 'new marketplace key'),
], ids=['extension', 'plugin-options', 'store-key', 'hook-entry', 'log-blank', 'row-in-main', 'new-local-state', 'pi-work', 'llama-model', 'llama-key', 'llama-build',
                                                   'test-records', 'new-enabled-plugin', 'new-known-in-settings',
                                                   'new-installed-plugin', 'new-known-marketplace'])
def test_assert_old_checks_each_thing_exactly(tmp_path, change, gap):
    built = build_old_home(tmp_path / 'machine')
    built.assert_old()
    change(built)
    with pytest.raises(AssertionError, match=gap):
        built.assert_old()


def test_roots_redirected(confine_roots):
    assert set(confine_roots.env) == {'CLAUDE_CONFIG_DIR', 'USERPROFILE', 'HOME', 'LOCALAPPDATA', 'APPDATA'}
    for name, value in confine_roots.env.items():
        assert os.environ[name] == value
        assert Path(value).is_relative_to(confine_roots.base)
    assert Path.home() == confine_roots.home
    assert {name: os.environ.get(name) for name in TEMP_AT_IMPORT} == TEMP_AT_IMPORT
    movers = {prefix + name for prefix in env_prefixes() for name in ROOT_MOVERS}
    assert movers <= set(confine_roots.cleared)
    assert not movers & set(os.environ)


@pytest.mark.parametrize('platform', ['linux', 'win32'])
def test_root_moving_variables_removed(confinement, tmp_path, platform):
    prefixes = env_prefixes()
    movers = [prefix + name for prefix in prefixes for name in ROOT_MOVERS]
    with pytest.MonkeyPatch.context() as patch:
        for name in movers + list(XDG_NAMES):
            patch.setenv(name, str(tmp_path / 'real-place'))
        with confinement(patch, tmp_path / 'base', FakeFonts({}), prefixes, platform=platform):
            assert [name for name in movers if name in os.environ] == []
            kept = [name for name in XDG_NAMES if name in os.environ]
            assert kept == (list(XDG_NAMES) if platform == 'win32' else [])


@pytest.mark.parametrize('command', [['claude', '--version'], ['Code.exe', '--version'],
                                     ['code-insiders.cmd', '--version'], ['agy', '--version'],
                                     ['C:/Tools/Antigravity.exe'], ['/usr/bin/schtasks', '/query'],
                                     'claude --version', ['cmd', '/c', 'claude --version']])
def test_subprocess_guard_refuses_listed_tools(command):
    with pytest.raises(RuntimeError, match='refused'):
        subprocess.run(command, capture_output=True, shell=isinstance(command, str), timeout=30)


@pytest.mark.parametrize('command', [['bash', '-lc', 'claude --version'], ['sh', '-ec', 'code .'],
                                     ['cmd', '/c', 'start', '', 'code', '.'],
                                     ['powershell', '-NoProfile', '-Command', "& 'C:/Tools/Code.exe' --version"],
                                     'start "" code .'])
def test_subprocess_guard_reads_shell_commands(command, tmp_path):
    missing = tmp_path / 'missing.exe'  # a guard miss fails on this missing program: the tool never starts
    with pytest.raises(RuntimeError, match='refused'):
        subprocess.run(command, executable=str(missing), shell=isinstance(command, str), capture_output=True,
                       timeout=30)


@pytest.mark.parametrize('command', [['env', 'claude', '--version'], ['env', 'X=1', 'code', '.'],
                                     ['npx', 'code', '.'], ['/usr/bin/env', 'agy']])
def test_subprocess_guard_reads_launcher_arguments(command, tmp_path):
    """Review T1-N2: a launcher (env, npx) runs its argument: that program is refused too."""
    missing = tmp_path / 'missing.exe'  # a guard miss fails on this missing program: the tool never starts
    with pytest.raises(RuntimeError, match='refused'):
        subprocess.run(command, executable=str(missing), capture_output=True, timeout=30)


@pytest.mark.parametrize('name', ['spawnv', 'spawnl', 'execv', 'execl'])
def test_os_spawn_and_exec_refuse_listed_tools(name, tmp_path):
    """Review T1-N2: os.spawn* and os.exec* start programs without Popen: the guard covers them too."""
    missing = str(tmp_path / 'claude.exe')  # missing: a guard miss fails on the file, nothing starts or is replaced
    launch = getattr(os, name)
    with pytest.raises(RuntimeError, match='refused'):
        if name.startswith('spawn'):
            launch(os.P_WAIT, missing, *((['claude', '--version'],) if name == 'spawnv' else ('claude', '--version')))
        else:
            launch(missing, *((['claude', '--version'],) if name == 'execv' else ('claude', '--version')))


def test_subprocess_guard_lets_others_run():
    assert subprocess.run([sys.executable, '-c', 'print(1)'], capture_output=True, timeout=60).stdout.strip() == b'1'


def test_os_system_refuses_listed_tools():
    with pytest.raises(RuntimeError, match='refused'):
        os.system('echo claude')


def test_os_system_lets_config_paths_run(tmp_path):
    folder = tmp_path / '.claude' / 'claude-notes' / 'code'  # folder names, never a program: no refusal
    assert os.system(f'echo {folder.as_posix()}/x') == 0


@pytest.mark.skipif(not hasattr(os, 'startfile'), reason='os.startfile is Windows only')
def test_os_startfile_refuses_listed_tools(tmp_path):
    with pytest.raises(RuntimeError, match='refused'):
        os.startfile(str(tmp_path / 'claude.exe'))  # missing: a guard miss fails on the file, nothing starts


class FakeFonts:
    def __init__(self, values):
        self.data = dict(values)

    def values(self):
        return dict(self.data)

    def set(self, name, data):
        self.data[name] = data

    def delete(self, name):
        del self.data[name]


@pytest.fixture
def font_registry(request, font_registry):
    """confine_roots's registry: conftest's, or a fake for a test that parametrizes this fixture indirectly, checked
    after confine_roots ends (confine_roots depends on this fixture, so it tears down first)."""
    saved = getattr(request, 'param', None)
    if saved is None:
        yield font_registry
        return
    fake = FakeFonts(saved)
    yield fake
    assert fake.values() == saved, 'confine_roots left the font registry changed'


@pytest.mark.parametrize('font_registry', [FONTS_SAVED], indirect=True)
def test_font_registry_restored_exactly(font_registry, confine_roots):
    assert confine_roots is not None
    font_registry.set('Mono Regular (TrueType)', 'C:/changed/a.ttf')
    font_registry.set('Added (TrueType)', 'c.ttf')
    font_registry.delete('Other (TrueType)')
