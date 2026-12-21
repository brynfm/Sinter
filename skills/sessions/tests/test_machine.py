"""Machine record and total (j497): seam tests, every file in tmp_path."""

import json
import os
from datetime import datetime, timedelta, timezone

import sessions
import sessions_machine as machine
from helpers import NOW as BOARD_NOW, SID_A, SID_C, START, alive, coordinated, coordinator_file, crew, me, project

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)


def _env(tmp_path):
    return {machine.ENV_PLACES_DIR: str(tmp_path / 'places')}


def _project(tmp_path, name):
    folder = tmp_path / name
    folder.mkdir()
    return folder


def test_total(tmp_path, capsys):
    env = _env(tmp_path)
    assert machine.machine_total(env, 16) == 4
    assert machine.machine_total(env, 2) == 1
    assert machine.run_machine(env, NOW, 6) == 0
    assert machine.machine_total(env, 16) == 6
    assert machine.run_machine(env, NOW, 0) == 0
    assert machine.machine_total(env, 16) is None
    machine.write_record(env, _project(tmp_path, 'a'), at_once=9, held=0, now=NOW)
    capsys.readouterr()
    assert machine.run_machine(env, NOW, None) == 0
    assert capsys.readouterr().out.strip() == 'Machine: this project only.'  # total off
    machine.run_machine(env, NOW, 6)
    machine.write_record(env, _project(tmp_path, 'b'), at_once=9, held=2, now=NOW)
    capsys.readouterr()
    assert machine.run_machine(env, NOW, None) == 0
    assert capsys.readouterr().out.strip() == 'Machine: 2 chats working (a 0, b 2); recommended at most 6'


def test_two_projects_line(tmp_path):
    env = _env(tmp_path)
    machine.write_record(env, _project(tmp_path, 'Sinter'), at_once=3, held=1, now=NOW)
    machine.write_record(env, _project(tmp_path, 'game'), at_once=3, held=6, now=NOW)
    view = machine.machine_view(env, NOW, threads=16)
    assert machine.machine_line(view, True) == ('Machine: 7 chats working (Sinter 1, game 6) - past the recommended 4'
                                                ' (sessions.py machine --places N sets the total)')


def test_stale_and_unreadable_skipped(tmp_path):
    env = _env(tmp_path)
    machine.write_record(env, _project(tmp_path, 'fresh'), at_once=3, held=1, now=NOW)
    machine.write_record(env, _project(tmp_path, 'old'), at_once=3, held=5,
                         now=NOW - timedelta(seconds=machine.STALE_SECONDS + 1))
    (tmp_path / 'places' / 'broken.json').write_text('{"schema": 1, "na', encoding='utf-8')
    (tmp_path / 'places' / 'other.json').write_text(json.dumps({'schema': 2, 'name': 'x'}), encoding='utf-8')
    view = machine.machine_view(env, NOW, threads=16)
    assert view.rows == [('fresh', 1)]
    assert machine.machine_line(view, True) is None


def test_readonly_folder(tmp_path):
    blocker = tmp_path / 'places'
    blocker.write_text('a file where the folder should be', encoding='utf-8')
    env = _env(tmp_path)
    assert machine.write_record(env, _project(tmp_path, 'a'), at_once=1, held=0, now=NOW) is False
    view = machine.MachineView(total=1, working=3, rows=[('a', 3)], over=True)
    assert machine.machine_line(view, False) == ('Machine: 3 chats working (a 3) - past the recommended 1 (sessions.py machine '
                                                 '--places N sets the total); machine record not written here')


def test_record_holds_no_path(tmp_path):
    env = _env(tmp_path)
    project = _project(tmp_path, 'myproj')
    assert machine.write_record(env, project, at_once=2, held=1, now=NOW)
    files = [p for p in (tmp_path / 'places').iterdir() if p.suffix == '.json']
    assert len(files) == 1
    text = files[0].read_text(encoding='utf-8')
    data = json.loads(text)
    assert data['name'] == 'myproj' and data['schema'] == 1 and data['at_once'] == 2 and data['held'] == 1
    assert str(tmp_path) not in text and os.sep not in data['name']
    assert not [p for p in (tmp_path / 'places').iterdir() if p.suffix == '.tmp']


def _record_of(env, folder):
    return json.loads((machine.places_dir(env) / f'{machine.project_key(folder)}.json').read_text(encoding='utf-8'))


def test_board_writes_record_and_line(tmp_path):
    """Two projects: Acme (no coordinator, three running) by its board, game by its own record; total 4 -> over."""
    env = dict(os.environ)  # board_data reads os.environ: the autouse temp places folder
    crew(tmp_path)
    assert machine.write_total(env, 4)
    assert machine.write_record(env, _project(tmp_path, 'game'), at_once=3, held=2, now=BOARD_NOW)
    caller = sessions.find_caller(tmp_path, me(tmp_path))
    directory = sessions.build_directory(tmp_path, me(tmp_path), BOARD_NOW, alive, caller=caller)
    files = sessions.load_session_files(caller.root)
    data = sessions.board_data(tmp_path, caller, directory, files, BOARD_NOW, alive)
    line = 'Machine: 5 chats working (Acme 3, game 2) - past the recommended 4' + machine.TOTAL_HINT
    assert data['machine'] == {'line': line, 'over': True}
    record = _record_of(env, project(tmp_path))
    assert record['held'] == 3 and record['at_once'] is None and record['name'] == 'Acme'
    text = sessions.format_board(tmp_path, caller, directory, files, BOARD_NOW, alive, env=env).splitlines()
    assert line in text


def test_grant_over_still_grants(tmp_path, capsys):
    """Over the machine total: the grant stands, its output adds the line; text only."""
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    env = {**me(tmp_path, sid=SID_C, pid=102), machine.ENV_PLACES_DIR: os.environ[machine.ENV_PLACES_DIR]}
    assert machine.write_total(env, 1)
    assert machine.write_record(env, _project(tmp_path, 'game'), at_once=3, held=2, now=BOARD_NOW)
    assert sessions.run_day(tmp_path, env, BOARD_NOW, 'open', state_of=alive, unlimited=True) == 0
    capsys.readouterr()
    assert sessions.run_grant(tmp_path, env, BOARD_NOW, 'guns', 1, 'j1', state_of=alive) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith('guns is cleared for its next task')
    assert 'Machine: 3 chats working (Acme 1, game 2) - past the recommended 1' + machine.TOTAL_HINT in out
    assert [grant.session_id for grant in sessions.load_coordinator(project(tmp_path)).grants] == [SID_A]
    (machine.places_dir(env) / f'{machine.project_key(project(tmp_path))}.json').unlink()
    assert sessions.run_advance(tmp_path, env, BOARD_NOW, state_of=alive) == 0  # advance writes it too
    assert _record_of(env, project(tmp_path))['held'] == 1
    assert machine.TOTAL_HINT in capsys.readouterr().out


def test_unwritable_folder_counts_this_project_once(tmp_path, monkeypatch):
    """A failed write (after the retries) leaves this project's earlier fresh record out: its row comes from memory."""
    env = _env(tmp_path)
    mine, other = _project(tmp_path, 'a'), _project(tmp_path, 'b')
    assert machine.write_record(env, mine, at_once=3, held=5, now=NOW)
    assert machine.write_record(env, other, at_once=3, held=1, now=NOW)
    tries = []

    def refuse(source, target):
        tries.append(target)
        raise PermissionError(5, 'Access is denied')

    monkeypatch.setattr(machine.os, 'replace', refuse)
    monkeypatch.setattr(machine.time, 'sleep', lambda seconds: None)
    seen = machine.refresh(env, mine, at_once=3, held=3, now=NOW)
    assert seen is not None and len(tries) == machine.REPLACE_TRIES
    view, line = seen
    assert view.rows == [('a', 3), ('b', 1)] and view.working == 4
    assert line == 'Machine: 4 chats working (a 3, b 1); machine record not written here'
    assert not [p for p in machine.places_dir(env).iterdir() if p.suffix == '.tmp']
