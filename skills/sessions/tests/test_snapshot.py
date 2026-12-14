"""`snapshot` (j201, design docs/2026-11-27-export-snapshot-design.md): the default export written to
<folder>/sinter-export.json, replaced atomically, read back and checked (S3); folder setting (S2)."""
import json
import os
import re
import sys

import pytest

import sessions
import sessions_export
from helpers import NOW, cli, crew, project
from test_delivery_projects import new_project, new_task, run

PASS = 'Snapshot: {path} (as_of 2026-10-06T20:00:00Z, {projects} projects, {jobs} jobs). Check: pass'


def default_file(root):
    return project(root) / '.claude' / 'session-roles' / 'export' / 'sinter-export.json'


def leftovers(folder):
    ours = (sessions_export.SNAPSHOT_NAME, sessions_export.OLD_SNAPSHOT_NAME)  # the old name too, once they differ
    return sorted(path.name for path in folder.iterdir() if path.name not in ours)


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
    target = project(tmp_path) / 'reports' / 'sinter-export.json'
    assert out == PASS.format(path=target.as_posix(), projects=0, jobs=1)
    assert json.loads(target.read_text(encoding='ascii'))['jobs'][0]['title'] == 'Fit the gun'
    assert run(tmp_path, capsys, 'snapshot', '--where') == target.as_posix()
    target.unlink()
    run(tmp_path, capsys, 'snapshot')
    assert target.is_file() and not default_file(tmp_path).exists()
    elsewhere = tmp_path / 'outside'
    elsewhere.mkdir()
    run(tmp_path, capsys, 'snapshot', '--folder', str(elsewhere))  # absolute
    assert (elsewhere / 'sinter-export.json').is_file()
    assert run(tmp_path, capsys, 'snapshot', '--where') == (elsewhere / 'sinter-export.json').as_posix()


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
    for name in {sessions_export.SNAPSHOT_NAME, sessions_export.OLD_SNAPSHOT_NAME}:  # the old name too, once they differ
        (reports / name).unlink()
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


FAIL_LINE = re.compile(r'Snapshot: (?P<path>\S+) Check: FAIL (?P<reason>.+); not replaced, the previous file \(if any\) is '
                       r'kept\.')


def test_failure_line_reason_first(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    real = sessions_export._read_back
    monkeypatch.setattr(sessions_export, '_read_back', lambda path: {**real(path), 'jobs': [{}]})
    out = run(tmp_path, capsys, 'snapshot', code=1)
    found = FAIL_LINE.fullmatch(out)
    assert found is not None, out
    assert found['path'] == default_file(tmp_path).as_posix() and found['reason'].startswith('jobs')


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX file modes')
def test_file_mode_follows_umask(tmp_path, capsys):
    crew(tmp_path)
    run(tmp_path, capsys, 'snapshot')
    mask = os.umask(0)
    os.umask(mask)
    mode = default_file(tmp_path).stat().st_mode & 0o777
    assert mode != 0o600 and mode == 0o666 & ~mask


def test_replace_retried_while_a_reader_holds_the_file(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    run(tmp_path, capsys, 'snapshot')
    new_task(tmp_path, capsys, 'Fit the gun')
    real, tries, pauses = os.replace, [], []

    def held_twice(source, target):
        tries.append(target)
        if len(tries) < 3:
            raise PermissionError(13, 'The process cannot access the file')
        real(source, target)

    monkeypatch.setattr(sessions_export, '_REPLACE_TRIES', 3)
    monkeypatch.setattr(sessions_export, '_rename', held_twice)
    monkeypatch.setattr(sessions_export, '_sleep', pauses.append)
    assert run(tmp_path, capsys, 'snapshot') == PASS.format(path=default_file(tmp_path).as_posix(), projects=0, jobs=1)
    assert (len(tries), pauses) == (3, [0.2, 0.2])


def test_replace_held_throughout_fails_old_file_kept(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    run(tmp_path, capsys, 'snapshot')
    target = default_file(tmp_path)
    before = target.read_bytes()
    new_task(tmp_path, capsys, 'Fit the gun')
    tries, pauses = [], []

    def held(source, destination):
        tries.append(destination)
        raise PermissionError(13, 'The process cannot access the file')

    monkeypatch.setattr(sessions_export, '_REPLACE_TRIES', 3)
    monkeypatch.setattr(sessions_export, '_rename', held)
    monkeypatch.setattr(sessions_export, '_sleep', pauses.append)
    out = run(tmp_path, capsys, 'snapshot', code=1)
    assert FAIL_LINE.fullmatch(out) is not None, out
    assert (len(tries), pauses) == (3, [0.2, 0.2])
    assert target.read_bytes() == before and leftovers(target.parent) == []


def test_windows_retries_replace_other_systems_once():
    assert sessions_export._REPLACE_TRIES == (3 if sys.platform == 'win32' else 1)


def test_blank_folder_refused(tmp_path, capsys):
    crew(tmp_path)
    for blank in ('', '  '):
        out = run(tmp_path, capsys, 'snapshot', '--folder', blank, code=2)
        assert '--folder' in out
    assert not (project(tmp_path) / sessions.DATABASE).exists()
    assert not default_file(tmp_path).parent.exists()


def test_where_without_db_makes_none(tmp_path, capsys):
    crew(tmp_path)
    assert run(tmp_path, capsys, 'snapshot', '--where') == default_file(tmp_path).as_posix()
    assert not (project(tmp_path) / sessions.DATABASE).exists()
    assert not default_file(tmp_path).parent.exists()


def test_temp_file_given_umask_mode_before_replace(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    real, given = os.chmod, []

    def recording(path, mode, *args, **kwargs):
        given.append((os.fspath(path), mode))
        real(path, mode, *args, **kwargs)

    monkeypatch.setattr(os, 'chmod', recording)
    run(tmp_path, capsys, 'snapshot')
    mask = os.umask(0)
    os.umask(mask)
    temps = [(path, mode) for path, mode in given if '.sinter-export-' in path]
    assert [mode for _, mode in temps] == [0o666 & ~mask]


def test_export_writes_both_names(tmp_path, capsys, monkeypatch):
    """Outside readers keep the old file name: the same bytes under both, until the removal job."""
    monkeypatch.setattr(sessions_export, 'SNAPSHOT_NAME', 'newname-export.json')
    monkeypatch.setattr(sessions_export, 'OLD_SNAPSHOT_NAME', 'oldname-export.json')
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    out = run(tmp_path, capsys, 'snapshot')
    folder = default_file(tmp_path).parent
    assert out == PASS.format(path=(folder / 'newname-export.json').as_posix(), projects=0, jobs=1)
    assert (folder / 'newname-export.json').read_bytes() == (folder / 'oldname-export.json').read_bytes()
    assert leftovers(folder) == []
    assert run(tmp_path, capsys, 'snapshot', '--where') == (folder / 'newname-export.json').as_posix()


def test_the_old_name_is_not_written_twice_when_the_names_are_equal(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(sessions_export, 'OLD_SNAPSHOT_NAME', sessions_export.SNAPSHOT_NAME)
    crew(tmp_path)
    run(tmp_path, capsys, 'snapshot')
    assert [path.name for path in default_file(tmp_path).parent.iterdir()] == [sessions_export.SNAPSHOT_NAME]


def test_a_failed_check_leaves_the_old_name_alone(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(sessions_export, 'SNAPSHOT_NAME', 'newname-export.json')
    monkeypatch.setattr(sessions_export, 'OLD_SNAPSHOT_NAME', 'oldname-export.json')
    crew(tmp_path)
    run(tmp_path, capsys, 'snapshot')
    folder = default_file(tmp_path).parent
    before = (folder / 'oldname-export.json').read_bytes()
    new_task(tmp_path, capsys, 'Fit the gun')
    monkeypatch.setattr(sessions_export, '_check', lambda found, data: 'forced')
    run(tmp_path, capsys, 'snapshot', code=1)
    assert (folder / 'oldname-export.json').read_bytes() == before and leftovers(folder) == []


def test_the_old_name_is_removed_only_when_it_holds_our_marker(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(sessions_export, 'OLD_SNAPSHOT_NAME', 'oldname-export.json')
    crew(tmp_path)
    folder = tmp_path / 'out'
    folder.mkdir()
    assert sessions_export.remove_old_snapshot(folder) is False  # nothing there
    for other in ('{"hello": 1}', 'not json', '[]'):
        (folder / 'oldname-export.json').write_text(other, encoding='utf-8')
        assert sessions_export.remove_old_snapshot(folder) is False and (folder / 'oldname-export.json').exists()
    data = sessions_export.export_data(None, NOW, None, None, False)
    assert set(data) == set(sessions_export.EXPORT_KEYS)
    (folder / 'oldname-export.json').write_text(json.dumps(data), encoding='utf-8')
    assert sessions_export.remove_old_snapshot(folder) is True and not (folder / 'oldname-export.json').exists()


def test_an_older_v2_snapshot_without_the_schema_21_keys_is_ours(tmp_path, monkeypatch):
    # Ledger M-T2-4: a snapshot written before notes, job_links and refused joined version 2 is still removed
    monkeypatch.setattr(sessions_export, 'OLD_SNAPSHOT_NAME', 'oldname-export.json')
    folder = tmp_path / 'out'
    folder.mkdir()
    data = sessions_export.export_data(None, NOW, None, None, False)
    older = {key: value for key, value in data.items() if key not in ('notes', 'job_links', 'refused')}
    for missing in ('jobs', 'schema_version'):  # an outside file lacking an older key stays
        (folder / 'oldname-export.json').write_text(json.dumps({key: value for key, value in older.items()
                                                                if key != missing}), encoding='utf-8')
        assert sessions_export.remove_old_snapshot(folder) is False
    (folder / 'oldname-export.json').write_text(json.dumps(older), encoding='utf-8')
    assert sessions_export.remove_old_snapshot(folder) is True and not (folder / 'oldname-export.json').exists()
