"""`restore` (j68 T8, spec 2026-11-10 D8): after a restart the user's terminal (or the logon task) reopens an
autonomous project's sessions from the coordinator mod's `.claude/session-roles/live.json`, by the extension's URI,
coordinator last, 3 s apart. Attended: the list only. A stale list: dry run only. The opener and sleeper are
injected: no test runs `code` or `schtasks`."""
import json
import os
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest

import sessions
import sessions_directory
import sessions_opened_store as opened
import sessions_restore
import sessions_routes
from sessions_strays import Process
import sessions_store as store
from sessions_base import Refusal, State
from helpers import NOW, SID_A, SID_B, SID_C, SID_D, alive, cli, me, project, put_file, write_record

TERMINAL_ONLY = 'Run it in your own terminal; a session hands it over with sessions.py ask --run "<command>".\n'
URI = 'vscode://anthropic.claude-code/open?session='
FRESH = '2026-10-06T19:50:00.300Z'  # ten minutes before NOW, as JavaScript stamps it
LIST = [{'id': SID_C, 'name': 'terrain', 'coordinator': True},
        {'id': SID_A, 'name': 'guns', 'coordinator': False},
        {'id': SID_B, 'name': None, 'coordinator': False}]


@pytest.fixture
def here(tmp_path, monkeypatch):
    """A set-up project, the working folder, as the user's terminal sees it (no session id)."""
    folder = project(tmp_path)
    monkeypatch.chdir(folder)
    return tmp_path, folder


def terminal(root, **more):
    return {'CLAUDE_CONFIG_DIR': str(root), **more}


def set_mode(folder, mode):
    with sessions._writing(folder) as conn:
        store.set_setting(conn, 'mode', mode)


def put_list(folder, rows=None, at=FRESH):
    path = folder / '.claude' / 'session-roles' / 'live.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([{**row, 'at': at} for row in (LIST if rows is None else rows)]), encoding='utf-8')


class Calls:
    """The injected opener and sleeper, recording in one list so their order shows."""

    def __init__(self, fail=()):
        self.seen: list[object] = []
        self.cwds: list[object] = []
        self.fail = fail

    def opener(self, command, cwd):
        self.seen.append(command)
        self.cwds.append(cwd)
        for sid in self.fail:
            if command[-1].endswith(sid):
                raise OSError('code is not on PATH')
        return 0

    def sleeper(self, seconds):
        self.seen.append(('sleep', seconds))

    def resumer(self, command, cwd):
        self.seen.append(('resume', command))
        self.cwds.append(cwd)
        for sid in self.fail:
            if command[-1] == sid:
                raise OSError('claude is not on PATH')
        return 0


def routes_check(editor_open=True, open_link=True, version='2.1.337'):
    """j347: the route check as sessions_routes.current answers it; None both: no extension found."""
    folder = Path('/home/.vscode/extensions')
    if editor_open is None:
        return lambda: sessions_routes.Check(folder, None, None)
    found = sessions_routes.Routes(version, editor_open, open_link, '2026-10-06T19:00:00Z')
    return lambda: sessions_routes.Check(folder, found, None)


def restore(root, calls, env=None, dry_run=False, task=None, at_logon=False, state_of=alive, routes=None):
    return sessions.run_restore(root, env or terminal(root), NOW, dry_run, task, opener=calls.opener,
                                sleeper=calls.sleeper, state_of=state_of, at_logon=at_logon,
                                routes_of=routes or routes_check(), resumer=calls.resumer)


def test_a_session_is_refused(here, capsys):
    root, folder = here
    put_list(folder)
    assert cli(root, 'restore', **me(root)) == 2
    assert capsys.readouterr().out == TERMINAL_ONLY


def test_a_claude_code_ancestor_is_refused_with_no_session_variable(here, monkeypatch, capsys):
    """F2: a session that drops CLAUDE_CODE_SESSION_ID is still under its Claude Code process."""
    root, folder = here
    put_list(folder)
    set_mode(folder, 'autonomous')
    rows = [Process(7, 1, 'claude.exe', 100.0, None, 'claude.exe'), Process(os.getpid(), 7, 'python.exe', 1.0, None, '')]
    monkeypatch.setattr(sessions_directory, '_process_rows', lambda: rows)
    calls = Calls()
    with pytest.raises(Refusal, match='own terminal'):
        restore(root, calls)
    assert calls.seen == []


def test_no_live_list_opens_nothing(here, capsys):
    root, _ = here
    calls = Calls()
    assert restore(root, calls) == 0
    assert capsys.readouterr().out == ('restore: no live list (.claude/session-roles/live.json): nothing to open\n')
    assert calls.seen == []


@pytest.mark.parametrize('content', [b'{not json', b'\0' * 64, b'{}', b''])
def test_a_damaged_live_list_is_never_told_as_none(here, capsys, content):
    root, folder = here
    put_list(folder)
    (folder / '.claude' / 'session-roles' / 'live.json').write_bytes(content)
    calls = Calls()
    assert restore(root, calls) == 1
    out = capsys.readouterr().out
    assert 'cannot be read' in out and 'chats yourself' in out and 'no live list' not in out
    assert calls.seen == []


def test_attended_prints_the_list_and_opens_nothing(here, capsys):
    root, folder = here
    put_list(folder)
    calls = Calls()
    assert restore(root, calls) == 0
    assert capsys.readouterr().out == (
        'guns (fe81d7a0)\n'
        '73239255\n'
        'terrain (2a9d8f32), coordinator\n'
        'attended: opens nothing; open them from the list or switch the project to autonomous\n')
    assert calls.seen == []


def test_autonomous_opens_each_by_uri_coordinator_last_three_seconds_apart(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder)
    calls = Calls()
    assert restore(root, calls) == 0
    assert calls.seen == [['code', '--open-url', URI + SID_A], ('sleep', 3),
                          ['code', '--open-url', URI + SID_B], ('sleep', 3),
                          ['code', '--open-url', URI + SID_C]]
    assert capsys.readouterr().out == ('opened guns (fe81d7a0)\nopened 73239255\n'
                                       'opened terrain (2a9d8f32), coordinator\n')


def test_a_list_older_than_a_day_is_a_dry_run_only(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, at='2026-10-05T19:59:00Z')  # 24 h and a minute before NOW
    calls = Calls()
    assert restore(root, calls) == 0
    out = capsys.readouterr().out
    assert out.startswith('list older than 24 h: dry run only\n')
    assert f'would open guns (fe81d7a0): code --open-url {URI}{SID_A}\n' in out
    assert calls.seen == []


def test_a_list_with_no_stamp_is_a_dry_run_only(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, at=None)
    calls = Calls()
    assert restore(root, calls) == 0
    assert capsys.readouterr().out.startswith('list older than 24 h: dry run only\n')
    assert calls.seen == []


def test_dry_run_prints_each_command_coordinator_last(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder)
    calls = Calls()
    assert restore(root, calls, dry_run=True) == 0
    assert capsys.readouterr().out == (
        f'would open guns (fe81d7a0): code --open-url {URI}{SID_A}\n'
        f'would open 73239255: code --open-url {URI}{SID_B}\n'
        f'would open terrain (2a9d8f32), coordinator: code --open-url {URI}{SID_C}\n')
    assert calls.seen == []


def test_sessions_running_now_are_skipped(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder)
    write_record(root, 100, SID_A)  # guns runs already
    calls = Calls()
    assert restore(root, calls) == 0
    assert calls.seen == [['code', '--open-url', URI + SID_B], ('sleep', 3), ['code', '--open-url', URI + SID_C]]
    assert capsys.readouterr().out.startswith('guns (fe81d7a0): running already, skipped\n')


def test_restore_opens_a_plain_row_a_vscode_child_merged_into(here, capsys):
    """Final review I3: a merge never stamps its target as opened in a terminal tab: restore opens it."""
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder)
    put_file(root, SID_A, 'Guns.')  # guns: a plain row, never opened
    with sessions._writing(folder) as conn:
        child = opened.record_opening(conn, SID_D, 'scout', None, 'console', 'sonnet', sessions._stamp(NOW), ())
        opened.set_route(conn, child, 'vscode')
        store._merge(conn, child, store.key_of(conn, SID_A), sessions._stamp(NOW))  # `merge scout guns`
    calls = Calls()
    assert restore(root, calls) == 0
    assert ['code', '--open-url', URI + SID_A] in calls.seen
    assert 'terminal tab' not in capsys.readouterr().out


def test_restore_skips_vscode_route_rows(here, capsys):
    """j404: a session `open` started in a VS Code terminal tab comes back with that tab (VS Code revives it): a
    second copy would split it. One opened in a console window is restored as any other."""
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder)
    with sessions._writing(folder) as conn:
        guns = opened.record_opening(conn, SID_A, 'guns', None, 'console', 'opus', sessions._stamp(NOW), ())
        opened.set_route(conn, guns, 'vscode')
        opened.record_opening(conn, SID_B, 'scout', None, 'console', 'opus', sessions._stamp(NOW), ())
    calls = Calls()
    assert restore(root, calls) == 0
    assert calls.seen == [['code', '--open-url', URI + SID_B], ('sleep', 3), ['code', '--open-url', URI + SID_C]]
    assert capsys.readouterr().out.startswith('guns (fe81d7a0): opened in a VS Code terminal tab, which brings it '
                                              'back: skipped\n')


def test_every_session_running_opens_nothing(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    write_record(root, 100, SID_A)
    calls = Calls()
    assert restore(root, calls) == 0
    assert capsys.readouterr().out == ('guns (fe81d7a0): running already, skipped\n'
                                       'restore: nothing to open\n')
    assert calls.seen == []


def test_a_second_accounts_config_dir_opens_its_own_vs_code_window(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    calls = Calls()
    env = terminal(root, CLAUDE_CONFIG_DIR='C:\\Users\\Robin\\.claude-b', APPDATA='C:\\Users\\Robin\\AppData\\Roaming')
    assert restore(root, calls, env=env) == 0
    assert calls.seen == [['code', '--user-data-dir', 'C:\\Users\\Robin\\AppData\\Roaming\\Code-b',
                           '--open-url', URI + SID_A]]


def test_an_opener_failure_is_reported_the_rest_open_and_it_exits_1(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder)
    calls = Calls(fail=(SID_A,))
    assert restore(root, calls) == 1
    assert calls.seen[-1] == ['code', '--open-url', URI + SID_C]
    out = capsys.readouterr().out
    assert 'guns (fe81d7a0) did not open: code is not on PATH\n' in out
    assert 'opened terrain (2a9d8f32), coordinator\n' in out


def test_an_opener_exit_code_counts_as_a_failure(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    assert sessions.run_restore(root, terminal(root), NOW, False, None, opener=lambda command, cwd: 4,
                                sleeper=lambda seconds: None, state_of=alive, routes_of=routes_check()) == 1
    assert capsys.readouterr().out == 'guns (fe81d7a0) did not open: code exited 4\n'


SCRIPT = 'C:\\Sinter\\sessions.py'
PYTHON_EXE = 'C:\\Py\\python.exe'


@pytest.fixture
def windows(monkeypatch):
    """`--task` as on Windows, with short python and sessions.py paths (the /TR text has a 261-character cap)."""
    monkeypatch.setattr(sessions_restore, '_is_windows', lambda: True)
    monkeypatch.setattr(sessions_restore, 'RESTORE_SCRIPT', SCRIPT)
    monkeypatch.setattr(sessions_restore, 'RESTORE_PYTHON', PYTHON_EXE)


def test_task_on_prints_the_windows_logon_task(here, capsys, windows):
    """Review I3: the task runs `restore --at-logon` (it opens VS Code, waits, restores); cmd.exe only, said so."""
    root, folder = here
    calls = Calls()
    assert restore(root, calls, task='on') == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == 'Run in cmd.exe (not PowerShell):'
    assert out[1] == (f'schtasks /Create /TN "Sinter restore Acme" /SC ONLOGON /RL LIMITED /F /TR "cmd /c cd /d '
                      f'\\"{folder}\\" && \\"{PYTHON_EXE}\\" \\"{SCRIPT}\\" restore --at-logon"')
    assert 'auto-logon' in out[-1] and 'your own security choice' in out[-1]
    assert calls.seen == []


def test_task_on_for_a_second_account_sets_its_config_dir_and_names_it(here, capsys, windows):
    """Review I2: the task's process has no CLAUDE_CONFIG_DIR; the account's own is set inside the cmd /c."""
    root, folder = here
    env = terminal(root, CLAUDE_CONFIG_DIR='C:\\U\\.claude-b', APPDATA='C:\\U\\AppData\\Roaming')
    assert restore(root, Calls(), env=env, task='on') == 0
    out = capsys.readouterr().out.splitlines()
    assert out[1] == (f'schtasks /Create /TN "Sinter restore Acme (b)" /SC ONLOGON /RL LIMITED /F /TR "cmd /c '
                      f'set CLAUDE_CONFIG_DIR=C:\\U\\.claude-b&& cd /d \\"{folder}\\" && \\"{PYTHON_EXE}\\" '
                      f'\\"{SCRIPT}\\" restore --at-logon"')


def test_task_off_for_a_second_account_deletes_its_own_task(here, capsys, windows):
    root, _ = here
    assert restore(root, Calls(), env=terminal(root, CLAUDE_CONFIG_DIR='C:\\U\\.claude-b'), task='off') == 0
    assert capsys.readouterr().out.splitlines()[0] == 'schtasks /Delete /TN "Sinter restore Acme (b)" /F'


def test_task_on_of_exactly_261_characters_is_taken_and_262_refused(here, capsys, monkeypatch, windows):
    """Re-review N4: the boundary."""
    root, folder = here
    fixed = len(f'cmd /c cd /d "{folder}" && "{PYTHON_EXE}" "C:\\\\s.py" restore --at-logon')  # the script, x-less
    monkeypatch.setattr(sessions_restore, 'RESTORE_SCRIPT', 'C:\\' + 'x' * (261 - fixed) + '\\s.py')
    assert restore(root, Calls(), task='on') == 0
    assert capsys.readouterr().out.startswith('Run in cmd.exe (not PowerShell):\n')
    monkeypatch.setattr(sessions_restore, 'RESTORE_SCRIPT', 'C:\\' + 'x' * (262 - fixed) + '\\s.py')
    assert restore(root, Calls(), task='on') == 1
    assert 'is 262 characters, over the 261' in capsys.readouterr().out


def test_task_on_over_261_characters_is_refused(here, capsys, monkeypatch, windows):
    """Review M1: schtasks caps /TR at 261 characters."""
    root, _ = here
    monkeypatch.setattr(sessions_restore, 'RESTORE_SCRIPT', 'C:\\' + 'x' * 250 + '\\sessions.py')
    assert restore(root, Calls(), task='on') == 1
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1 and 'over the 261 schtasks allows' in out[0]


@pytest.mark.parametrize('char', ['&', '^', '%', '"'])
def test_task_on_with_a_path_cmd_would_break_is_refused(here, capsys, monkeypatch, windows, char):
    """Review M1: cmd.exe reads & ^ % " in a path as its own."""
    root, _ = here
    monkeypatch.setattr(sessions_restore, 'RESTORE_SCRIPT', f'C:\\A{char}B\\sessions.py')
    assert restore(root, Calls(), task='on') == 1
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1 and f'C:\\A{char}B\\sessions.py' in out[0] and 'cmd.exe' in out[0]


def test_at_logon_opens_vs_code_on_the_project_waits_then_restores(here, capsys):
    """Review I3: the logon task's one step: `code .` in the project, 60 s for the extension, then restore."""
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[:2])
    calls = Calls()
    assert restore(root, calls, at_logon=True) == 0
    assert calls.seen == [['code', '.'], ('sleep', 60), ['code', '--open-url', URI + SID_A], ('sleep', 3),
                          ['code', '--open-url', URI + SID_C]]
    assert calls.cwds[0] == folder


def test_at_logon_for_a_second_account_opens_its_own_window(here, capsys):
    root, folder = here
    put_list(folder, rows=LIST[1:2])
    calls = Calls()
    env = terminal(root, CLAUDE_CONFIG_DIR='C:\\U\\.claude-b', APPDATA='C:\\U\\AppData\\Roaming')
    assert restore(root, calls, env=env, at_logon=True) == 0
    assert calls.seen[0] == ['code', '--user-data-dir', 'C:\\U\\AppData\\Roaming\\Code-b', '.']


def test_an_opener_timeout_is_a_failure_and_the_rest_open(here, capsys, monkeypatch):
    """Review M2: a `code` that blocks is stopped after 30 s, reported, and restore carries on."""
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[:2])
    ran = []

    def blocking(command, check, timeout, cwd):
        ran.append((command[1:], timeout))
        if command[-1].endswith(SID_A):
            raise subprocess.TimeoutExpired(command, timeout)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(sessions_restore, 'find_program', lambda name: 'C:\\VS\\code.cmd')
    monkeypatch.setattr(sessions_restore.subprocess, 'run', blocking)
    assert sessions.run_restore(root, terminal(root), NOW, False, None, sleeper=lambda seconds: None,
                                state_of=alive, routes_of=routes_check()) == 1
    assert [timeout for _, timeout in ran] == [30, 30]
    assert capsys.readouterr().out == ('guns (fe81d7a0) did not open: timed out after 30 s\n'
                                       'opened terrain (2a9d8f32), coordinator\n')


def test_a_second_account_with_no_appdata_is_refused(here, capsys):
    """Review M4: its VS Code window cannot be named."""
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    calls = Calls()
    with pytest.raises(Refusal, match='APPDATA is not set'):
        restore(root, calls, env=terminal(root, CLAUDE_CONFIG_DIR='C:\\U\\.claude-b', APPDATA=''))
    assert calls.seen == []


def test_an_unverified_session_counts_as_running(here, capsys):
    """Review M4: a process whose start could not be checked may be that session: never opened twice."""
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    write_record(root, 100, SID_A)
    calls = Calls()
    assert restore(root, calls, state_of=lambda pid, start: State.UNVERIFIED) == 0
    assert calls.seen == []
    assert capsys.readouterr().out.startswith('guns (fe81d7a0): running already, skipped\n')


def test_task_off_elsewhere_is_not_built(here, capsys, monkeypatch):
    """Review M4."""
    root, _ = here
    monkeypatch.setattr(sessions_restore, '_is_windows', lambda: False)
    assert restore(root, Calls(), task='off') == 1
    assert capsys.readouterr().out == 'restore --task: not built on this system\n'


def test_task_off_prints_the_delete(here, capsys, monkeypatch):
    root, _ = here
    monkeypatch.setattr(sessions_restore, '_is_windows', lambda: True)
    assert cli(root, 'restore', '--task', 'off') == 0
    assert capsys.readouterr().out.splitlines()[0] == 'schtasks /Delete /TN "Sinter restore Acme" /F'


def test_task_elsewhere_is_not_built(here, capsys, monkeypatch):
    root, _ = here
    monkeypatch.setattr(sessions_restore, '_is_windows', lambda: False)
    assert restore(root, Calls(), task='on') == 1
    assert capsys.readouterr().out == 'restore --task: not built on this system\n'


def test_cli_dry_run_reads_the_list(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    assert cli(root, 'restore', '--dry-run') == 0
    assert capsys.readouterr().out == (f'{NOT_FOUND}{root.as_posix()}/.vscode/extensions: opening by link as before\n'
                                       f'would open guns (fe81d7a0): code --open-url {URI}{SID_A}\n')


def test_the_list_is_fresh_just_under_a_day(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2], at=(NOW - timedelta(hours=23, minutes=59)).strftime('%Y-%m-%dT%H:%M:%SZ'))
    calls = Calls()
    assert restore(root, calls) == 0
    assert calls.seen == [['code', '--open-url', URI + SID_A]]


def test_a_row_over_a_day_old_is_not_opened_beside_a_fresh_coordinator(here, capsys):
    """Re-review N1: each row's own `at` decides; a weekend-old row is listed, not opened, though the coordinator's
    row is fresh."""
    root, folder = here
    set_mode(folder, 'autonomous')
    path = folder / '.claude' / 'session-roles' / 'live.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([{**LIST[1], 'at': '2026-10-03T20:00:00Z'}, {**LIST[0], 'at': FRESH}]), encoding='utf-8')
    calls = Calls()
    assert restore(root, calls) == 0
    assert calls.seen == [['code', '--open-url', URI + SID_C]]
    assert capsys.readouterr().out == ('older than 24 h: not opened: guns fe81d7a0\n'
                                       'opened terrain (2a9d8f32), coordinator\n')


def test_a_failed_vs_code_window_at_logon_is_reported_and_restore_still_runs(here, capsys):
    """Re-review N4."""
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    calls = Calls(fail=('.',))
    assert restore(root, calls, at_logon=True) == 1
    assert calls.seen == [['code', '.'], ('sleep', 60), ['code', '--open-url', URI + SID_A]]
    assert capsys.readouterr().out == ('VS Code did not open: code is not on PATH\n'
                                       'opened guns (fe81d7a0)\n')


def test_the_logon_window_waits_120_s_and_each_session_30(here, capsys, monkeypatch):
    """Re-review N2: a cold `code .` at logon may take more than 30 s."""
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    timeouts = []

    def slow(command, check, timeout, cwd):
        timeouts.append(timeout)
        raise subprocess.TimeoutExpired(command, timeout)

    monkeypatch.setattr(sessions_restore, 'find_program', lambda name: 'C:\\VS\\code.cmd')
    monkeypatch.setattr(sessions_restore.subprocess, 'run', slow)
    assert sessions.run_restore(root, terminal(root), NOW, False, None, sleeper=lambda seconds: None,
                                state_of=alive, at_logon=True, routes_of=routes_check()) == 1
    assert timeouts == [120, 30]
    assert capsys.readouterr().out == ('VS Code did not open: timed out after 120 s\n'
                                       'guns (fe81d7a0) did not open: timed out after 30 s\n')


def test_cli_at_logon_dry_run_names_the_window_then_the_sessions(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    assert cli(root, 'restore', '--at-logon', '--dry-run') == 0
    assert capsys.readouterr().out == ('would open VS Code: code .\n'
                                       f'{NOT_FOUND}{root.as_posix()}/.vscode/extensions: opening by link as before\n'
                                       f'would open guns (fe81d7a0): code --open-url {URI}{SID_A}\n')


def test_an_id_that_is_not_a_session_id_never_reaches_the_opener(here, capsys):
    """Final review I2: `code` is a .cmd shim run through cmd.exe, so `&` in an id would run a command."""
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=[{'id': 'x&calc', 'name': 'evil', 'coordinator': False}, LIST[1]])
    calls = Calls()
    assert restore(root, calls) == 0
    assert calls.seen == [['code', '--open-url', URI + SID_A]]
    out = capsys.readouterr().out
    assert out == 'not a session id: skipped\nopened guns (fe81d7a0)\n'


def test_a_row_stamped_in_the_future_is_not_opened(here, capsys):
    """Final review I2: a future `at` never keeps a row fresh; five minutes' clock skew still counts."""
    root, folder = here
    set_mode(folder, 'autonomous')
    path = folder / '.claude' / 'session-roles' / 'live.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([{**LIST[1], 'at': '2026-10-06T20:06:00Z'},
                                {**LIST[0], 'at': '2026-10-06T20:05:00Z'}]), encoding='utf-8')
    calls = Calls()
    assert restore(root, calls) == 0
    assert calls.seen == [['code', '--open-url', URI + SID_C]]
    assert capsys.readouterr().out == ('older than 24 h: not opened: guns fe81d7a0\n'
                                       'opened terrain (2a9d8f32), coordinator\n')


# ---- j347 D2: the open link gone from the installed Claude Code: each session by `claude --resume` in a terminal ----

NOT_FOUND = 'Claude Code extension not found in '
LINK_GONE = 'Claude Code 2.1.400 has no open link: each session opens by claude --resume in a terminal\n'


def gone(version='2.1.400'):
    return routes_check(open_link=False, version=version)


def test_link_gone_on_windows_opens_each_by_resume_in_a_console_in_the_project(here, capsys, monkeypatch):
    root, folder = here
    monkeypatch.setattr(sessions_restore, '_is_windows', lambda: True)
    set_mode(folder, 'autonomous')
    put_list(folder)
    calls = Calls()
    assert restore(root, calls, routes=gone()) == 0
    assert calls.seen == [('resume', ['claude', '--resume', SID_A]), ('sleep', 3),
                          ('resume', ['claude', '--resume', SID_B]), ('sleep', 3),
                          ('resume', ['claude', '--resume', SID_C])]
    assert calls.cwds == [folder] * 3
    assert capsys.readouterr().out == (LINK_GONE + 'opened guns (fe81d7a0) in a terminal\n'
                                       'opened 73239255 in a terminal\n'
                                       'opened terrain (2a9d8f32), coordinator in a terminal\n')


def test_link_gone_elsewhere_prints_each_command_and_launches_nothing(here, capsys, monkeypatch):
    root, folder = here
    monkeypatch.setattr(sessions_restore, '_is_windows', lambda: False)
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    calls = Calls()
    assert restore(root, calls, routes=gone()) == 0
    assert calls.seen == []
    assert capsys.readouterr().out == (LINK_GONE + f'guns (fe81d7a0): in {folder}, run: claude --resume {SID_A}\n')


def test_link_gone_dry_run_names_the_terminal_route(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    calls = Calls()
    assert restore(root, calls, dry_run=True, routes=gone()) == 0
    assert calls.seen == []
    assert capsys.readouterr().out == (LINK_GONE + f'would open guns (fe81d7a0) in a terminal: claude --resume {SID_A}\n')


def test_link_gone_still_skips_a_running_session_first(here, capsys, monkeypatch):
    """A resume of a running session starts a copy: the not-running filter stays first."""
    root, folder = here
    monkeypatch.setattr(sessions_restore, '_is_windows', lambda: True)
    set_mode(folder, 'autonomous')
    put_list(folder)
    write_record(root, 100, SID_A)
    calls = Calls()
    assert restore(root, calls, routes=gone()) == 0
    assert ('resume', ['claude', '--resume', SID_A]) not in calls.seen
    assert capsys.readouterr().out.startswith('guns (fe81d7a0): running already, skipped\n')


def test_a_failed_resume_is_reported_the_rest_open_and_it_exits_1(here, capsys, monkeypatch):
    root, folder = here
    monkeypatch.setattr(sessions_restore, '_is_windows', lambda: True)
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:3])
    calls = Calls(fail=(SID_A,))
    assert restore(root, calls, routes=gone()) == 1
    assert capsys.readouterr().out == (LINK_GONE + 'guns (fe81d7a0) did not open: claude is not on PATH\n'
                                       'opened 73239255 in a terminal\n')


def test_only_the_open_command_gone_still_opens_by_link(here, capsys):
    """Restore uses the link alone: the command is the extension's route."""
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    calls = Calls()
    assert restore(root, calls, routes=routes_check(editor_open=False)) == 0
    assert calls.seen == [['code', '--open-url', URI + SID_A]]
    assert capsys.readouterr().out == 'opened guns (fe81d7a0)\n'


def test_no_extension_found_opens_by_link_as_before_and_says_so(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    calls = Calls()
    assert restore(root, calls, routes=routes_check(editor_open=None)) == 0
    assert calls.seen == [['code', '--open-url', URI + SID_A]]
    assert capsys.readouterr().out == (NOT_FOUND + '/home/.vscode/extensions: opening by link as before\n'
                                       'opened guns (fe81d7a0)\n')


def test_nothing_to_open_checks_no_route(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    write_record(root, 100, SID_A)

    def refuse():
        raise AssertionError('route checked with nothing to open')

    assert restore(root, Calls(), routes=refuse) == 0


def test_cli_reads_the_installed_extension_and_falls_back(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    place = root / '.vscode' / 'extensions' / 'anthropic.claude-code-2.1.400-win32-x64'
    place.mkdir(parents=True)
    (place / 'package.json').write_text('{"contributes": {"commands": []}}', encoding='utf-8')
    assert cli(root, 'restore', '--dry-run') == 0
    assert capsys.readouterr().out == (LINK_GONE + f'would open guns (fe81d7a0) in a terminal: claude --resume {SID_A}\n')
    assert not (root / 'sinter' / 'claude-routes.json').exists()  # j347 M4: a dry run checks, never records


def test_the_console_opener_starts_claude_in_a_new_console_and_waits_for_nothing(tmp_path, monkeypatch):
    started = []

    class Started:
        def __init__(self, command, cwd, creationflags):
            started.append((command, cwd, creationflags))

    monkeypatch.setattr(sessions_restore, 'find_program', lambda name: f'C:/bin/{name}.exe')
    monkeypatch.setattr(sessions_restore.subprocess, 'Popen', Started)
    assert sessions_restore._resume_in_console(['claude', '--resume', SID_A], tmp_path) == 0
    assert started == [(['C:/bin/claude.exe', '--resume', SID_A], tmp_path, 0x00000010)]


def test_the_console_opener_with_no_claude_on_path_is_an_os_error(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions_restore, 'find_program', lambda name: None)
    with pytest.raises(OSError, match='claude is not on PATH'):
        sessions_restore._resume_in_console(['claude', '--resume', SID_A], tmp_path)
