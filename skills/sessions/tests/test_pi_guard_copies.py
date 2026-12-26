"""j363 spec D1: the Pi extension's guard copies match the mod sources byte for byte."""
import pytest

import pi_guard_copies as copies
import sessions_pi_session_install as install


def test_the_copies_are_the_mod_sources_byte_for_byte():
    assert copies.problems() == [], 'run: python skills/sessions/tests/pi_guard_copies.py'


def test_the_copy_list_is_command_ts_crash_ts_and_their_imports():
    """crash.ts joins as a root (j363 D2: the Pi side counts check failures as the guard does); broadpytest.ts too
    (j699: a broad pytest sent to the runner, one rule for both) and toolfiles.ts (the file tools' paths)."""
    assert copies.ROOTS == ('broadpytest.ts', 'command.ts', 'crash.ts', 'toolfiles.ts')
    assert copies.copy_list() == ['ansic.ts', 'brackets.ts', 'broadpytest.ts', 'claudefiles.ts', 'command.ts', 'crash.ts', 'drivesearch.ts',
                                  'folders.ts', 'heredocs.ts', 'names.ts', 'refs.ts', 'rules.ts', 'shell.ts',
                                  'toolfiles.ts', 'typed.ts']


def test_pi_install_ships_exactly_the_copy_list():
    """Review M3: one list. `pi install-session` writes every copy into guard/ before index.ts goes live."""
    shipped = [name for name in install.INSTALLED if name.startswith(install.GUARD_FOLDER + '/')]
    assert shipped == [f'{install.GUARD_FOLDER}/{name}' for name in copies.copy_list()]
    assert install.INSTALLED.index('index.ts') > max(install.INSTALLED.index(name) for name in shipped)
    for name in shipped:
        assert install.SOURCES[name] == f'pi/sinter-session/{name}'


def test_an_import_from_outside_is_refused(tmp_path, monkeypatch):
    (tmp_path / 'command.ts').write_text("import { x } from './a.ts'\n", encoding='utf-8')
    (tmp_path / 'a.ts').write_text("import type { On } from 'claude-code'\n", encoding='utf-8')
    (tmp_path / 'crash.ts').write_text('export const CRASHES_BEFORE_OPEN = 3\n', encoding='utf-8')
    (tmp_path / 'broadpytest.ts').write_text('export const BROAD = 1\n', encoding='utf-8')
    (tmp_path / 'toolfiles.ts').write_text('export const TOOLS = []\n', encoding='utf-8')  # every root present
    monkeypatch.setattr(copies, 'SOURCE', tmp_path)
    with pytest.raises(ValueError, match="a.ts imports claude-code"):
        copies.copy_list()

