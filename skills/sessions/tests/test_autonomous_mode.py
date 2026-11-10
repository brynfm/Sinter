"""Tests for `mode` (j68 T1, spec 2026-11-10 D1, D2): autonomous project mode is switched from the user's own terminal
only; anyone may show it; attended (the default) changes nothing."""
import pytest

import sessions_files
import sessions_store as store
from helpers import cli, me, project

TERMINAL_ONLY = 'Run it in your own terminal; a session hands it over with sessions.py ask --run "<command>".\n'


@pytest.fixture
def here(tmp_path, monkeypatch):
    """A project set up for /sessions, the working folder, as the user's terminal sees it (no session id)."""
    folder = project(tmp_path)
    monkeypatch.chdir(folder)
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
    assert capsys.readouterr().out == 'mode: autonomous\n'
    assert (setting(folder, 'mode'), setting(folder, 'dayStart'), setting(folder, 'share')) == ('autonomous', '07:30', 40)
    assert cli(root, 'mode', **me(root)) == 0
    assert capsys.readouterr().out == 'mode: autonomous\n'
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
