"""j363 spec D1 + D3: the Pi extension's guard copies match the mod sources byte for byte, and envforge.ts's one list
of identity names holds the names sessions_pi_caller.py reads (a variable missing there could be forged unseen)."""
import re

import pytest

import pi_guard_copies as copies
import sessions_pi_caller as caller
import sessions_pi_session_install as install


def test_the_copies_are_the_mod_sources_byte_for_byte():
    assert copies.problems() == [], 'run: python skills/sessions/tests/pi_guard_copies.py'


def test_the_copy_list_is_command_ts_crash_ts_and_their_imports():
    """crash.ts joins as a second root (j363 D2: the Pi side counts check failures as the guard does)."""
    assert copies.ROOTS == ('command.ts', 'crash.ts')
    assert copies.copy_list() == ['ansic.ts', 'brackets.ts', 'claudefiles.ts', 'command.ts', 'crash.ts', 'dbwrite.ts', 'drivesearch.ts',
                                  'envforge.ts', 'folders.ts', 'requests.ts', 'rules.ts', 'sessionsmode.ts', 'shell.ts']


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
    monkeypatch.setattr(copies, 'SOURCE', tmp_path)
    with pytest.raises(ValueError, match="a.ts imports claude-code"):
        copies.copy_list()


def _identity_names() -> list[str]:
    text = (copies.SOURCE / 'envforge.ts').read_text(encoding='utf-8')
    block = re.search(r'export const IDENTITY_NAMES = \[(.*?)\]', text, re.DOTALL)
    assert block, 'envforge.ts exports IDENTITY_NAMES = [...]'
    return re.findall(r"'([A-Z_]+)'", block.group(1))


def test_envforge_lists_every_name_the_pi_caller_reads():
    names = _identity_names()
    for name in (caller.PI_AGENT_ENV, caller.PI_SESSION_ENV, caller.PI_SESSION_FILE_ENV, caller.PI_MARK_ENV,
                 *caller.CLAUDE_ENV_MARKERS):
        assert name in names
