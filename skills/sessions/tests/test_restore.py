"""`restore` (j68 T8, spec 2026-11-10 D8): after a restart the user's terminal (or the logon task) reopens an
autonomous project's sessions from the coordinator mod's `.claude/session-roles/live.json`, by the extension's URI,
coordinator last, 3 s apart. Attended: the list only. A stale list: dry run only. The opener and sleeper are
injected: no test runs `code` or `schtasks`."""
import json
from datetime import timedelta
from pathlib import Path

import pytest

import sessions
import sessions_autonomous
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, alive, cli, me, project, write_record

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
        self.fail = fail

    def opener(self, command):
        self.seen.append(command)
        for sid in self.fail:
            if command[-1].endswith(sid):
                raise OSError('code is not on PATH')
        return 0

    def sleeper(self, seconds):
        self.seen.append(('sleep', seconds))


def restore(root, calls, env=None, dry_run=False, task=None):
    return sessions.run_restore(root, env or terminal(root), NOW, dry_run, task, opener=calls.opener,
                                sleeper=calls.sleeper, state_of=alive)


def test_a_session_is_refused(here, capsys):
    root, folder = here
    put_list(folder)
    assert cli(root, 'restore', **me(root)) == 2
    assert capsys.readouterr().out == TERMINAL_ONLY


def test_no_live_list_opens_nothing(here, capsys):
    root, _ = here
    calls = Calls()
    assert restore(root, calls) == 0
    assert capsys.readouterr().out == ('restore: no live list (.claude/session-roles/live.json): nothing to open\n')
    assert calls.seen == []


def test_an_unreadable_live_list_opens_nothing(here, capsys):
    root, folder = here
    put_list(folder)
    (folder / '.claude' / 'session-roles' / 'live.json').write_text('{not json', encoding='utf-8')
    calls = Calls()
    assert restore(root, calls) == 0
    assert 'restore: no live list' in capsys.readouterr().out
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
    assert sessions.run_restore(root, terminal(root), NOW, False, None, opener=lambda command: 4,
                                sleeper=lambda seconds: None, state_of=alive) == 1
    assert capsys.readouterr().out == 'guns (fe81d7a0) did not open: code exited 4\n'


def test_task_on_prints_the_windows_logon_task(here, capsys, monkeypatch):
    root, folder = here
    monkeypatch.setattr(sessions_autonomous, '_is_windows', lambda: True)
    calls = Calls()
    assert restore(root, calls, task='on') == 0
    script = Path(sessions_autonomous.__file__).with_name('sessions.py').resolve()
    out = capsys.readouterr().out.splitlines()
    assert out[0] == (f'schtasks /Create /TN "CIDE restore Acme" /SC ONLOGON /RL LIMITED /F /TR "cmd /c cd /d '
                      f'\\"{folder}\\" && code . && timeout /t 60 /nobreak && python \\"{script}\\" restore"')
    assert 'auto-logon' in out[-1] and 'your own security choice' in out[-1]
    assert calls.seen == []


def test_task_off_prints_the_delete(here, capsys, monkeypatch):
    root, _ = here
    monkeypatch.setattr(sessions_autonomous, '_is_windows', lambda: True)
    assert cli(root, 'restore', '--task', 'off') == 0
    assert capsys.readouterr().out.splitlines()[0] == 'schtasks /Delete /TN "CIDE restore Acme" /F'


def test_task_elsewhere_is_not_built(here, capsys, monkeypatch):
    root, _ = here
    monkeypatch.setattr(sessions_autonomous, '_is_windows', lambda: False)
    assert restore(root, Calls(), task='on') == 1
    assert capsys.readouterr().out == 'restore --task: not built on this system\n'


def test_cli_dry_run_reads_the_list(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2])
    assert cli(root, 'restore', '--dry-run') == 0
    assert capsys.readouterr().out == f'would open guns (fe81d7a0): code --open-url {URI}{SID_A}\n'


def test_the_list_is_fresh_just_under_a_day(here, capsys):
    root, folder = here
    set_mode(folder, 'autonomous')
    put_list(folder, rows=LIST[1:2], at=(NOW - timedelta(hours=23, minutes=59)).strftime('%Y-%m-%dT%H:%M:%SZ'))
    calls = Calls()
    assert restore(root, calls) == 0
    assert calls.seen == [['code', '--open-url', URI + SID_A]]


def test_freshness_is_the_newest_rows_stamp(here, capsys):
    """Review I1: rows not yet back after a reboot keep their old `at`; the coordinator's fresh one decides."""
    root, folder = here
    set_mode(folder, 'autonomous')
    path = folder / '.claude' / 'session-roles' / 'live.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([{**LIST[1], 'at': '2026-10-04T00:00:00Z'}, {**LIST[0], 'at': FRESH}]), encoding='utf-8')
    calls = Calls()
    assert restore(root, calls) == 0
    assert calls.seen == [['code', '--open-url', URI + SID_A], ('sleep', 3), ['code', '--open-url', URI + SID_C]]
