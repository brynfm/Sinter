"""sinter.py account-window (j68 T10, spec D9): the shortcut line that opens a second VS Code instance on a second Claude
account (its own config folder, its own VS Code profile folder). Paths come from the injected env, never the machine."""
from pathlib import Path

import pytest

from helpers import installer
from sinterlib import account_window
from sinterlib.config import Refusal

sinter = installer()
HERE = Path(__file__).resolve().parent.parent
ENV = {'USERPROFILE': r'C:\Users\someone', 'APPDATA': r'C:\Users\someone\AppData\Roaming'}


def test_the_line_sets_the_config_folder_and_opens_its_own_vs_code_profile():
    line = account_window.shortcut_line('b', ENV, windows=True)
    assert line == (r'cmd /c "set CLAUDE_CONFIG_DIR=C:\Users\someone\.claude-b&& '
                    r'code --user-data-dir "C:\Users\someone\AppData\Roaming\Code-b""')


@pytest.mark.parametrize('name', ['', 'B', 'b c', 'b&calc', '../x', 'a' * 17])
def test_a_name_that_is_not_lowercase_letters_and_digits_is_refused(name):
    with pytest.raises(Refusal, match='--name'):
        account_window.shortcut_line(name, ENV, windows=True)


def test_a_missing_profile_folder_variable_is_refused():
    with pytest.raises(Refusal, match='APPDATA'):
        account_window.shortcut_line('b', {'USERPROFILE': r'C:\Users\someone'}, windows=True)


def test_other_systems_are_told_it_is_windows_only():
    with pytest.raises(Refusal, match='Windows only'):
        account_window.shortcut_line('b', ENV, windows=False)


def test_the_command_prints_the_line(capsys, monkeypatch):
    monkeypatch.setattr(account_window, 'WINDOWS', True)
    assert sinter.main(['account-window', '--name', 'b', '--print'], env=ENV) == 0
    assert capsys.readouterr().out.strip() == account_window.shortcut_line('b', ENV, windows=True)


def test_the_command_refuses_a_bad_name_in_one_line(capsys, monkeypatch):
    monkeypatch.setattr(account_window, 'WINDOWS', True)
    assert sinter.main(['account-window', '--name', 'B', '--print'], env=ENV) == 1
    assert '--name' in capsys.readouterr().out


def test_install_md_has_the_second_account_section():
    text = (HERE / 'INSTALL.md').read_text(encoding='utf-8')
    section = text.split('## Optional: a second Claude account on one PC', 1)[1].split('\n## ', 1)[0]
    for needed in ('CLAUDE_CONFIG_DIR', '--user-data-dir', 'account-window'):
        assert needed in section
    restore = text.split('## Optional: sessions back after a restart', 1)[1].split('\n## ', 1)[0]
    for needed in ('restore --task on', 'auto-logon', 'not PowerShell'):
        assert needed in restore  # sessions.py restore, D8: the how-to names auto-logon as the user's choice


def test_install_md_second_account_steps_name_root_minimized_and_the_project():
    # final T10-M1..M3: same --root as the first account; the shortcut runs minimized (no cmd window left); step 4
    # opens the project from the new window.
    text = (HERE / 'INSTALL.md').read_text(encoding='utf-8')
    section = text.split('## Optional: a second Claude account on one PC', 1)[1].split('\n## ', 1)[0]
    steps = section.split('\n2. ', 1)[1]
    shortcut, rest = steps.split('\n3. ', 1)
    install, opening = rest.split('\n4. ', 1)
    assert '**Run**' in shortcut and '**Minimized**' in shortcut
    assert '--root "<folder>"' in install and 'same `--root`' in install
    assert 'File > Open Folder' in opening and 'project' in opening
