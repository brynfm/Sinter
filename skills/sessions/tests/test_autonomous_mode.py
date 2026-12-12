"""Tests for `mode` (j68 T1, spec 2026-11-10 D1, D2): autonomous project mode is switched from the user's own terminal
only; anyone may show it; attended (the default) changes nothing."""
import os

import pytest

import sessions_directory
import sessions_files
import sessions_store as store
from helpers import cli, git_project, me, project
from sessions_base import Refusal
from sessions_strays import Process

TERMINAL_ONLY = 'Run it in your own terminal; a session hands it over with sessions.py ask --run "<command>".\n'


@pytest.fixture
def here(tmp_path, monkeypatch):
    """A set-up project and git repo, the working folder, as the user's terminal sees it (no session id)."""
    folder = git_project(tmp_path, monkeypatch)
    return tmp_path, folder


def setting(folder, key):
    with sessions_files._reading(folder) as conn:
        return store.get_setting(conn, key) if conn is not None else None


def test_show_is_attended_on_a_fresh_project(here, capsys):
    root, folder = here
    assert cli(root, 'mode') == 0
    assert capsys.readouterr().out == 'mode: attended\n'
    assert setting(folder, 'mode') is None


def test_show_is_allowed_from_a_session(here, capsys):
    root, _ = here
    assert cli(root, 'mode', **me(root)) == 0
    assert capsys.readouterr().out == 'mode: attended\n'


def test_show_works_in_a_folder_not_set_up(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(project(tmp_path, 'Loose', set_up=False))
    assert cli(tmp_path, 'mode') == 0
    assert capsys.readouterr().out == 'mode: attended\n'


def test_switching_in_a_session_is_refused(here, capsys):
    root, folder = here
    assert cli(root, 'mode', 'autonomous', **me(root)) == 2
    assert capsys.readouterr().out == TERMINAL_ONLY
    assert setting(folder, 'mode') is None


def test_the_coordinator_tools_call_is_refused(here, capsys):
    root, folder = here  # the mod runs sessions.py with CLAUDE_CODE_SESSION_ID set and no terminal
    assert cli(root, 'mode', 'autonomous', CLAUDE_CODE_SESSION_ID='not-even-an-id') == 2
    assert capsys.readouterr().out == TERMINAL_ONLY
    assert cli(root, 'mode', 'attended', **me(root)) == 2
    assert capsys.readouterr().out == TERMINAL_ONLY
    assert setting(folder, 'mode') is None


def test_the_terminal_switches_and_shows(here, capsys):
    root, folder = here
    assert cli(root, 'mode', 'autonomous', '--start', '07:30', '--share', '40') == 0
    assert capsys.readouterr().out == 'mode: autonomous\nstart 07:30, share 40%\n'
    assert (setting(folder, 'mode'), setting(folder, 'dayStart'), setting(folder, 'share')) == ('autonomous', '07:30', 40)
    assert cli(root, 'mode', **me(root)) == 0
    assert capsys.readouterr().out == 'mode: autonomous\nstart 07:30, share 40%\n'
    assert cli(root, 'mode', 'attended') == 0
    assert capsys.readouterr().out == 'mode: attended\n'
    assert setting(folder, 'mode') == 'attended'
    assert cli(root, 'mode') == 0
    assert capsys.readouterr().out == 'mode: attended\n'


def test_autonomous_without_options_keeps_what_was_set(here, capsys):
    root, folder = here
    assert cli(root, 'mode', 'autonomous') == 0
    assert (setting(folder, 'dayStart'), setting(folder, 'share')) == (None, None)
    assert cli(root, 'mode', 'autonomous', '--start', '06:00', '--share', '25') == 0
    assert cli(root, 'mode', 'autonomous') == 0
    assert (setting(folder, 'dayStart'), setting(folder, 'share')) == ('06:00', 25)


@pytest.mark.parametrize('option, value', [('--start', '25:00'), ('--start', '8:00'), ('--start', '07:60'),
                                           ('--start', 'noon'), ('--share', '0'), ('--share', '101')])
def test_bad_options_are_refused_and_nothing_is_stored(here, capsys, option, value):
    root, folder = here
    assert cli(root, 'mode', 'autonomous', option, value) == 2
    assert option in capsys.readouterr().out
    assert setting(folder, 'mode') is None


def test_options_without_autonomous_are_refused(here, capsys):
    root, folder = here
    assert cli(root, 'mode', '--share', '30') == 2
    assert 'go with mode autonomous' in capsys.readouterr().out
    assert cli(root, 'mode', 'attended', '--start', '07:00') == 2
    assert 'mode attended takes no' in capsys.readouterr().out
    assert setting(folder, 'mode') is None


def test_switching_outside_a_set_up_project_is_refused(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(project(tmp_path, 'Loose', set_up=False))
    assert cli(tmp_path, 'mode', 'autonomous') == 2
    assert 'not set up for /sessions' in capsys.readouterr().out


def test_a_present_but_empty_session_id_is_still_a_session(here, capsys):
    root, folder = here
    assert cli(root, 'mode', 'autonomous', CLAUDE_CODE_SESSION_ID='') == 2
    assert capsys.readouterr().out == TERMINAL_ONLY
    assert setting(folder, 'mode') is None


# -- F2: a Claude Code process above the caller refuses, whatever the environment says -------------------------------


def chain(*names_commands):
    """Processes from the oldest down, each the next one's parent; the last is this script. (pid, rows)."""
    rows, parent = [], 1
    for number, (name, command) in enumerate(names_commands):
        pid = 10 * (number + 1)
        rows.append(Process(pid, parent, name, 1000.0 - number * 100, None, command))
        parent = pid
    return parent, rows


def gate(rows, pid, env=None):
    return sessions_directory._terminal_only(env or {}, processes=lambda: rows, pid=pid)


@pytest.mark.parametrize('above', [('claude.exe', 'claude.exe --output-format stream-json'),
                                   ('node', 'node /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js'),
                                   ('claude', '/home/u/.local/bin/claude')])
def test_a_claude_code_ancestor_is_refused_with_no_session_variable(above):
    pid, rows = chain(('Code.exe', 'Code.exe'), above, ('bash.exe', 'bash -c x'), ('python.exe', 'python -c x'))
    with pytest.raises(Refusal, match='own terminal'):
        gate(rows, pid)


def test_a_terminal_under_vs_code_or_pwsh_is_allowed():
    pid, rows = chain(('Code.exe', 'Code.exe'), ('pwsh.exe', 'pwsh'), ('python.exe', 'python sessions.py'))
    gate(rows, pid)
    pid, rows = chain(('explorer.exe', 'explorer'), ('WindowsTerminal.exe', 'wt'), ('pwsh.exe', 'pwsh'),
                      ('python.exe', 'python sessions.py'))
    gate(rows, pid)


def test_an_unreadable_process_list_leaves_the_variable_check_alone():
    gate(None, 40)
    with pytest.raises(Refusal, match='own terminal'):
        gate(None, 40, {'CLAUDE_CODE_SESSION_ID': ''})


def test_a_reused_parent_id_is_no_ancestor():
    pid, rows = chain(('pwsh.exe', 'pwsh'), ('python.exe', 'python sessions.py'))
    rows.append(Process(1, 0, 'claude.exe', 5.0, None, 'claude.exe'))  # id 1 now a younger Claude Code: not the parent
    gate(rows, pid)


def test_the_switch_reads_the_process_list(here, monkeypatch, capsys):
    root, folder = here
    rows = [Process(7, 1, 'claude.exe', 100.0, None, 'claude.exe'), Process(os.getpid(), 7, 'python.exe', 1.0, None, '')]
    monkeypatch.setattr(sessions_directory, '_process_rows', lambda: rows)
    assert cli(root, 'mode', 'autonomous') == 2
    assert capsys.readouterr().out == TERMINAL_ONLY
    assert setting(folder, 'mode') is None


@pytest.mark.parametrize('value', ['1', '100'])
def test_share_boundaries_are_accepted(here, capsys, value):
    root, folder = here
    assert cli(root, 'mode', 'autonomous', '--share', value) == 0
    assert setting(folder, 'share') == int(value)


@pytest.mark.parametrize('value', ['00:00', '23:59'])
def test_start_boundaries_are_accepted(here, capsys, value):
    root, folder = here
    assert cli(root, 'mode', 'autonomous', '--start', value) == 0
    assert setting(folder, 'dayStart') == value


@pytest.mark.parametrize('value', ['24:00', '7:5', '23:60'])
def test_start_just_outside_is_refused(here, capsys, value):
    root, folder = here
    assert cli(root, 'mode', 'autonomous', '--start', value) == 2
    assert '--start' in capsys.readouterr().out
    assert setting(folder, 'mode') is None


def test_rewrite_without_an_action_is_refused(here, capsys):
    root, folder = here
    assert cli(root, 'mode', '--rewrite') == 2
    assert 'go with mode autonomous' in capsys.readouterr().out
    assert setting(folder, 'mode') is None


# -- final review N1, N6 -------------------------------------------------------------------------------------------

import sqlite3  # noqa: E402

import sessions  # noqa: E402
import sessions_autonomous as auto  # noqa: E402
from helpers import NOW  # noqa: E402


def test_show_and_switch_print_the_start_hour_and_share(here, capsys):
    """N6: start hour and share visible; no share stored = no weekly gate, said so."""
    root, _ = here
    assert cli(root, 'mode', 'autonomous', '--start', '07:30', '--share', '40') == 0
    assert capsys.readouterr().out == 'mode: autonomous\nstart 07:30, share 40%\n'
    assert cli(root, 'mode', **me(root)) == 0
    assert capsys.readouterr().out == 'mode: autonomous\nstart 07:30, share 40%\n'


def test_no_share_says_the_week_is_not_gated(here, capsys):
    root, _ = here
    assert cli(root, 'mode', 'autonomous') == 0
    assert capsys.readouterr().out == 'mode: autonomous\nstart 08:00, no share: the week is not gated\n'


def boom(*args, **kwargs):
    raise sqlite3.OperationalError('database is locked')


def terminal(root):
    return {'CLAUDE_CONFIG_DIR': str(root)}


def test_a_failed_switch_on_undoes_the_section_and_the_hook(here, capsys, monkeypatch):
    """N1: the section and hook this run wrote go when the switch fails: CLAUDE.md never grants autonomy while
    the mode says attended."""
    root, folder = here
    original = b'# Acme\n'
    (folder / 'CLAUDE.md').write_bytes(original)
    monkeypatch.setattr(store, 'set_setting', boom)
    with pytest.raises(sqlite3.OperationalError):
        sessions.run_mode(root, terminal(root), NOW, 'autonomous', None, None, False)
    assert (folder / 'CLAUDE.md').read_bytes() == original
    assert auto.hook_state(folder) == 'absent'


def test_a_failed_hook_install_undoes_the_section(here, capsys, monkeypatch):
    root, folder = here
    def broken(project, scanner=auto.SCANNER_PATH, name=auto.HOOK_NAME):
        raise PermissionError('hooks folder read-only')
    monkeypatch.setattr(auto, 'install_hook', broken)
    with pytest.raises(PermissionError):
        sessions.run_mode(root, terminal(root), NOW, 'autonomous', None, None, False)
    assert not (folder / 'CLAUDE.md').exists() and setting(folder, 'mode') is None


def test_a_failed_switch_off_leaves_the_section_and_hook_with_the_mode(here, capsys, monkeypatch):
    """N1: off writes the mode first; a database failure leaves all three autonomous, consistent."""
    root, folder = here
    assert cli(root, 'mode', 'autonomous') == 0
    monkeypatch.setattr(store, 'set_setting', boom)
    with pytest.raises(sqlite3.OperationalError):
        sessions.run_mode(root, terminal(root), NOW, 'attended', None, None, False)
    assert auto.section_state(folder / 'CLAUDE.md', auto.template_text()) == 'same'
    assert auto.hook_state(folder) == 'ours' and setting(folder, 'mode') == 'autonomous'
