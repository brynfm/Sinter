"""`snapshot` (j201, design docs/2026-11-27-export-snapshot-design.md): the default export written to
<folder>/cide-export.json, replaced atomically, read back and checked (S3); folder setting (S2)."""
import json

import sessions
import sessions_export
from helpers import NOW, cli, crew, project
from test_delivery_projects import new_project, new_task, run

PASS = 'Snapshot: {path} (as_of 2026-10-06T20:00:00Z, {projects} projects, {jobs} jobs). Check: pass'


def default_file(root):
    return project(root) / '.claude' / 'session-roles' / 'export' / 'cide-export.json'


def leftovers(folder):
    return sorted(path.name for path in folder.iterdir() if path.name != 'cide-export.json')


def test_writes_default_path_with_check_line(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    new_task(tmp_path, capsys, 'Fit the gun')
    out = run(tmp_path, capsys, 'snapshot')
    target = default_file(tmp_path)
    assert out == PASS.format(path=target.as_posix(), projects=1, jobs=1)
    written = target.read_bytes()
    assert written.endswith(b'\n') and written.count(b'\n') == 1 and written.isascii()
    found = json.loads(written)
    assert found == json.loads(run(tmp_path, capsys, 'export', '--json'))  # the default shape: no --with-text
    assert leftovers(target.parent) == []


def test_where_prints_and_writes_nothing(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    assert run(tmp_path, capsys, 'snapshot', '--where') == default_file(tmp_path).as_posix()
    assert not default_file(tmp_path).parent.exists()


def test_folder_sets_persists_and_writes_there(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    (project(tmp_path) / 'reports').mkdir()
    out = run(tmp_path, capsys, 'snapshot', '--folder', 'reports')  # relative: to the project root
    target = project(tmp_path) / 'reports' / 'cide-export.json'
    assert out == PASS.format(path=target.as_posix(), projects=0, jobs=1)
    assert json.loads(target.read_text(encoding='ascii'))['jobs'][0]['title'] == 'Fit the gun'
    assert run(tmp_path, capsys, 'snapshot', '--where') == target.as_posix()
    target.unlink()
    run(tmp_path, capsys, 'snapshot')
    assert target.is_file() and not default_file(tmp_path).exists()
    elsewhere = tmp_path / 'outside'
    elsewhere.mkdir()
    run(tmp_path, capsys, 'snapshot', '--folder', str(elsewhere))  # absolute
    assert (elsewhere / 'cide-export.json').is_file()
    assert run(tmp_path, capsys, 'snapshot', '--where') == (elsewhere / 'cide-export.json').as_posix()


def test_folder_none_resets(tmp_path, capsys):
    crew(tmp_path)
    (project(tmp_path) / 'reports').mkdir()
    run(tmp_path, capsys, 'snapshot', '--folder', 'reports')
    out = run(tmp_path, capsys, 'snapshot', '--folder', 'none')
    assert out == PASS.format(path=default_file(tmp_path).as_posix(), projects=0, jobs=0)
    assert run(tmp_path, capsys, 'snapshot', '--where') == default_file(tmp_path).as_posix()


def test_missing_folder_refused(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    out = run(tmp_path, capsys, 'snapshot', '--folder', 'nowhere', code=2)
    assert 'nowhere' in out and 'missing' in out
    assert run(tmp_path, capsys, 'snapshot', '--where') == default_file(tmp_path).as_posix()  # nothing stored
    assert not (project(tmp_path) / 'nowhere').exists()


def test_stored_folder_gone_refused(tmp_path, capsys):
    crew(tmp_path)
    reports = project(tmp_path) / 'reports'
    reports.mkdir()
    run(tmp_path, capsys, 'snapshot', '--folder', 'reports')
    (reports / 'cide-export.json').unlink()
    reports.rmdir()
    out = run(tmp_path, capsys, 'snapshot', code=2)
    assert 'missing' in out and '--folder none' in out
    assert not reports.exists()


def test_check_mismatch_fails_keeps_old_file(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    run(tmp_path, capsys, 'snapshot')
    target = default_file(tmp_path)
    before = target.read_bytes()
    new_task(tmp_path, capsys, 'Fit the gun')
    real = sessions_export._read_back
    monkeypatch.setattr(sessions_export, '_read_back', lambda path: {**real(path), 'as_of': '2000-01-01T00:00:00Z'})
    out = run(tmp_path, capsys, 'snapshot', code=1)
    assert out.startswith(f'Snapshot: {target.as_posix()}') and 'Check: FAIL' in out and 'as_of' in out
    assert target.read_bytes() == before
    assert leftovers(target.parent) == []


def test_count_and_version_mismatch_fail(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    real = sessions_export._read_back
    for change, word in (({'jobs': []}, 'jobs'), ({'projects': [{}]}, 'projects'),
                         ({'schema_version': True}, 'schema_version')):
        monkeypatch.setattr(sessions_export, '_read_back', lambda path, change=change: {**real(path), **change})
        out = run(tmp_path, capsys, 'snapshot', code=1)
        assert f'Check: FAIL {word}' in out, out
        assert not default_file(tmp_path).exists()
        assert leftovers(default_file(tmp_path).parent) == []


def test_write_error_leaves_no_partial_file(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    run(tmp_path, capsys, 'snapshot')
    target = default_file(tmp_path)
    before = target.read_bytes()
    new_task(tmp_path, capsys, 'Fit the gun')

    def half_then_fail(file, data):
        file.write(data[:len(data) // 2])
        raise OSError(28, 'No space left on device')

    monkeypatch.setattr(sessions_export, '_write_all', half_then_fail)
    out = run(tmp_path, capsys, 'snapshot', code=1)
    assert 'Check: FAIL' in out and 'No space left' in out
    assert target.read_bytes() == before
    assert leftovers(target.parent) == []


def test_runs_without_session_id(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    capsys.readouterr()
    plain = {'CLAUDE_CONFIG_DIR': str(tmp_path)}  # a plain terminal: no session id, no Claude Code process id
    assert sessions.main(['snapshot'], plain, NOW) == 0
    assert capsys.readouterr().out.strip() == PASS.format(path=default_file(tmp_path).as_posix(), projects=0, jobs=1)


def test_no_db_snapshot_of_empty_export(tmp_path, capsys):
    crew(tmp_path)
    out = run(tmp_path, capsys, 'snapshot')
    assert out == PASS.format(path=default_file(tmp_path).as_posix(), projects=0, jobs=0)
    found = json.loads(default_file(tmp_path).read_text(encoding='ascii'))
    assert (found['schema_version'], found['projects'], found['jobs']) == (sessions.EXPORT_VERSION, [], [])
    assert not (project(tmp_path) / sessions.DATABASE).exists()


def test_not_set_up_refused(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    monkeypatch.chdir(project(tmp_path, 'Bare', set_up=False))
    assert cli(tmp_path, 'snapshot') == 2
    assert capsys.readouterr().out.strip() == sessions.NOT_SET_UP


def test_default_folder_unmakeable_fails_check(tmp_path, capsys):
    crew(tmp_path)
    blocker = default_file(tmp_path).parent
    blocker.parent.mkdir(parents=True, exist_ok=True)
    blocker.write_text('not a folder', encoding='utf-8')
    out = run(tmp_path, capsys, 'snapshot', code=1)
    assert out.startswith(f'Snapshot: {default_file(tmp_path).as_posix()}') and 'Check: FAIL' in out
    assert blocker.read_text(encoding='utf-8') == 'not a folder'


def test_stored_folder_not_text_gives_default(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    with sessions._writing(project(tmp_path)) as conn:
        sessions_export.store.set_setting(conn, sessions_export.SNAPSHOT_FOLDER_KEY, 5)
    assert run(tmp_path, capsys, 'snapshot') == PASS.format(path=default_file(tmp_path).as_posix(), projects=0, jobs=1)
