"""The old-home builder and the root-test confinement (plan j285 T1)."""
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from old_home import OldHome, TOKENS_DB, WAL_ONLY_ROW, build_old_home, store_file
from cidelib.old_names import NEW_STATE, OLD_MARKETPLACE, OLD_STATE

TEMP_AT_IMPORT = {name: os.environ.get(name) for name in ('TEMP', 'TMP', 'TMPDIR')}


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


def test_roots_redirected(confine_roots):
    assert set(confine_roots.env) == {'CLAUDE_CONFIG_DIR', 'USERPROFILE', 'HOME', 'LOCALAPPDATA', 'APPDATA'}
    for name, value in confine_roots.env.items():
        assert os.environ[name] == value
        assert Path(value).is_relative_to(confine_roots.base)
    assert Path.home() == confine_roots.home
    assert {name: os.environ.get(name) for name in TEMP_AT_IMPORT} == TEMP_AT_IMPORT


@pytest.mark.parametrize('command', [['claude', '--version'], ['Code.exe', '--version'],
                                     ['code-insiders.cmd', '--version'], ['agy', '--version'],
                                     ['C:/Tools/Antigravity.exe'], ['/usr/bin/schtasks', '/query'],
                                     'claude --version', ['cmd', '/c', 'claude --version']])
def test_subprocess_guard_refuses_listed_tools(command):
    with pytest.raises(RuntimeError, match='refused'):
        subprocess.run(command, capture_output=True, shell=isinstance(command, str), timeout=30)


def test_subprocess_guard_lets_others_run():
    assert subprocess.run([sys.executable, '-c', 'print(1)'], capture_output=True, timeout=60).stdout.strip() == b'1'


class FakeFonts:
    def __init__(self, values):
        self.data = dict(values)

    def values(self):
        return dict(self.data)

    def set(self, name, data):
        self.data[name] = data

    def delete(self, name):
        del self.data[name]


def test_font_registry_restored_exactly(fonts_kept):
    saved = {'Mono Regular (TrueType)': 'C:/fonts/a.ttf', 'Other (TrueType)': 'b.ttf'}
    fake = FakeFonts(saved)
    with fonts_kept(fake):
        fake.set('Mono Regular (TrueType)', 'C:/changed/a.ttf')
        fake.set('Added (TrueType)', 'c.ttf')
        fake.delete('Other (TrueType)')
    assert fake.values() == saved
