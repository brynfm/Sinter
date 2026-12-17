"""project_backup.py: what goes in, a real archive restored, what pruning may delete, a session refused."""
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import project_backup as backup  # noqa: E402


def world(tmp_path):
    project = tmp_path / 'Sinter'
    for name in ('docs/x.md', 'temp/y.txt', '.git/objects/a', '.git/HEAD', '__pycache__/z.pyc', 'skills/.ruff_cache/q'):
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(name, encoding='utf-8')
    (tmp_path / 'Sinter-history-1.bundle').write_text('b', encoding='utf-8')
    return project


def test_plan_keeps_ignored_work_git_and_the_bundle_drops_caches(tmp_path):
    project = world(tmp_path)
    names = [name for _, name in backup.plan(project, tmp_path / 'home')]
    assert {'project/docs/x.md', 'project/temp/y.txt', 'outside/Sinter-history-1.bundle'} <= set(names)
    assert not any('__pycache__' in name or '.ruff_cache' in name for name in names)
    assert names.index('project/.git/objects/a') < names.index('project/.git/HEAD')


def test_plan_takes_this_projects_memory(tmp_path):
    project = world(tmp_path)
    memory = backup.memory_folder(project, tmp_path / 'home')
    memory.mkdir(parents=True)
    (memory / 'MEMORY.md').write_text('m', encoding='utf-8')
    assert 'memory/MEMORY.md' in [name for _, name in backup.plan(project, tmp_path / 'home')]


@pytest.mark.skipif(not backup.SEVEN_ZIP.is_file(), reason='no 7-Zip here')
def test_a_real_archive_is_encrypted_and_restores_whole(tmp_path):
    staged = tmp_path / 'staged'
    (staged / 'project').mkdir(parents=True)
    (staged / 'project' / 'a.txt').write_text('hello', encoding='utf-8')
    archive = tmp_path / 'a.7z'
    backup.archive_and_prove(staged, archive, 'test-password', tmp_path)
    assert backup.seven_zip('l', str(archive), password='test-passwordx').returncode != 0
    assert backup.seven_zip('l', str(archive), password='test-password').returncode == 0


@pytest.mark.skipif(not backup.SEVEN_ZIP.is_file(), reason='no 7-Zip here')
def test_a_password_fed_on_stdin_writes_and_opens_an_archive_and_a_wrong_one_is_refused(tmp_path):
    # pins the 7-Zip behaviour the no-argv password relies on: bare -p on write, no -p on read, password on stdin
    (tmp_path / 'src').mkdir()
    (tmp_path / 'src' / 'a.txt').write_text('hello', encoding='utf-8')
    archive = tmp_path / 'a.7z'
    assert backup.seven_zip('a', '-t7z', '-mhe=on', str(archive), f'{tmp_path / "src"}{os.sep}*', password='dummy-pw').returncode == 0
    assert backup.seven_zip('l', str(archive), password='dummy-pw').returncode == 0
    assert backup.seven_zip('l', str(archive), password='dummy-pwx').returncode != 0
    assert backup.seven_zip('x', f'-o{tmp_path / "out"}', str(archive), password='dummy-pw').returncode == 0
    assert (tmp_path / 'out' / 'a.txt').read_text(encoding='utf-8') == 'hello'


def test_the_password_is_never_in_a_7_zip_command_line(tmp_path, monkeypatch):
    calls = []

    def fake_run(command, **options):
        calls.append((command, options))
        return subprocess.CompletedProcess(command, 2 if command[1] == 'l' else 0, b'', b'')

    monkeypatch.setattr(backup.subprocess, 'run', fake_run)
    staged = tmp_path / 'staged'
    staged.mkdir()
    (staged / 'a.txt').write_text('hello', encoding='utf-8')
    with pytest.raises(RuntimeError, match='differ'):  # the fake restores nothing; all four 7-Zip runs happened first
        backup.archive_and_prove(staged, tmp_path / 'a.7z', 'dummy-pw', tmp_path)
    assert [command[1] for command, _ in calls] == ['a', 't', 'l', 'x']
    for command, options in calls:
        assert not any('dummy-pw' in part for part in command)
        assert b'dummy-pw' in options['input']
    assert '-p' in calls[0][0] and not any(part.startswith('-p') for command, _ in calls[1:] for part in command)
    assert calls[2][1]['input'].startswith(b'dummy-pwx\n')


def test_a_non_ascii_password_is_refused_before_7_zip_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(backup.subprocess, 'run', lambda *a, **k: pytest.fail('7-Zip must not run'))
    with pytest.raises(RuntimeError, match='ASCII'):
        backup.archive_and_prove(tmp_path, tmp_path / 'a.7z', 'pässword', tmp_path)


def test_not_a_database_is_told_without_python_3_11s_names():
    """j101: Linux CI runs Python 3.10: no sqlite3.SQLITE_NOTADB, no sqlite_errorcode on the error."""
    assert backup.not_a_database(sqlite3.DatabaseError('file is not a database'))  # 3.10: no code, the message
    assert not backup.not_a_database(sqlite3.OperationalError('database is locked'))
    coded = sqlite3.DatabaseError('anything')
    coded.sqlite_errorcode = 26  # 3.11+: SQLITE_NOTADB's value, SQLite's own stable number
    assert backup.not_a_database(coded)


def test_a_db_that_is_not_sqlite_is_copied_as_bytes_and_the_backup_goes_on(tmp_path, capsys):
    source = tmp_path / 'src'
    source.mkdir()
    (source / 'x.db').write_bytes(b'not a database')
    good = source / 'good.db'
    with sqlite3.connect(good) as database:
        database.execute('create table t (a)')
        database.execute('insert into t values (1)')
    database.close()
    (source / 'z.txt').write_text('after', encoding='utf-8')
    target = tmp_path / 'staged'
    backup.stage([(source / name, f'project/{name}') for name in ('x.db', 'good.db', 'z.txt')], target)
    assert (target / 'project' / 'x.db').read_bytes() == b'not a database'
    assert (target / 'project' / 'z.txt').read_text(encoding='utf-8') == 'after'
    with closing(sqlite3.connect(target / 'project' / 'good.db')) as copy:
        assert copy.execute('select a from t').fetchall() == [(1,)]
    assert f'copied as bytes: {source / "x.db"}' in capsys.readouterr().out


def test_the_archive_is_hashed_in_chunks_never_read_whole(tmp_path, monkeypatch):
    destination = tmp_path / 'dest'
    archive = tmp_path / 'Sinter-backup_1.7z'
    archive.write_bytes(b'x' * (3 * backup.HASH_CHUNK_BYTES + 5))
    monkeypatch.setattr(Path, 'read_bytes', lambda self: pytest.fail('whole-file read'))
    backup.deliver(archive, destination, 2, 'log')
    assert (destination / archive.name).stat().st_size == archive.stat().st_size
    assert backup.file_digest(archive) == hashlib.sha256(b'x' * (3 * backup.HASH_CHUNK_BYTES + 5)).hexdigest()


def test_a_restore_that_differs_is_a_failure(tmp_path, monkeypatch):
    if not backup.SEVEN_ZIP.is_file():
        pytest.skip('no 7-Zip here')
    staged = tmp_path / 'staged'
    staged.mkdir()
    (staged / 'a.txt').write_text('hello', encoding='utf-8')
    real = backup.tree
    calls = []
    monkeypatch.setattr(backup, 'tree', lambda folder: calls.append(folder) or {**real(folder), 'extra': str(len(calls))})
    with pytest.raises(RuntimeError, match='differ'):
        backup.archive_and_prove(staged, tmp_path / 'a.7z', 'x', tmp_path)


def test_prune_deletes_only_its_own_verified_archives_and_keeps_keep(tmp_path):
    destination = tmp_path / 'dest'
    destination.mkdir()
    for day in ('1', '2', '3'):
        (destination / f'Sinter-backup_{day}.7z').write_bytes(b'x')
        (destination / f'Sinter-backup_{day}.7z.log').write_text('VERIFIED\n', encoding='utf-8')
    (destination / 'Sinter-backup_0.7z').write_bytes(b'not ours: no log')
    (destination / 'other.7z').write_bytes(b'x')
    new = tmp_path / 'Sinter-backup_4.7z'
    new.write_bytes(b'new')
    backup.deliver(new, destination, 2, 'log')
    assert sorted(path.name for path in destination.glob('*.7z')) == ['Sinter-backup_0.7z', 'Sinter-backup_3.7z',
                                                                       'Sinter-backup_4.7z', 'other.7z']


def test_a_session_is_refused_before_any_password():
    done = subprocess.run([sys.executable, str(ROOT / 'project_backup.py')], capture_output=True, text=True,
                          env={**__import__('os').environ, 'CLAUDECODE': '1'}, stdin=subprocess.DEVNULL)
    assert done.returncode == 2 and 'own terminal' in done.stdout


def test_record_lines_are_read_and_required():
    assert backup.read_record('Destination: G:\\x\nKeep: 3\n') == (Path('G:\\x'), 3)
    with pytest.raises(RuntimeError):
        backup.read_record('nothing')


def test_a_session_is_refused_before_the_project_is_read(monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['project_backup.py'])
    monkeypatch.setenv('CLAUDECODE', '1')
    monkeypatch.setattr(backup, 'plan', lambda *a, **k: pytest.fail('the project was walked'))
    monkeypatch.setattr(backup, 'RECORD', ROOT / 'no-such-folder' / 'backup.md')
    assert backup.main() == 2
    assert 'own terminal' in capsys.readouterr().out


def test_no_terminal_is_refused_before_the_project_is_read(monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['project_backup.py'])
    monkeypatch.delenv('CLAUDECODE', raising=False)
    monkeypatch.setattr(backup.sys.stdin, 'isatty', lambda: False, raising=False)
    monkeypatch.setattr(backup, 'plan', lambda *a, **k: pytest.fail('the project was walked'))
    assert backup.main() == 2


def test_a_non_ascii_password_is_refused_at_the_prompt_before_staging(monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['project_backup.py'])
    monkeypatch.delenv('CLAUDECODE', raising=False)
    monkeypatch.setattr(backup.sys.stdin, 'isatty', lambda: True, raising=False)
    monkeypatch.setattr(backup, 'plan', lambda *a, **k: [])
    monkeypatch.setattr(backup, 'read_record', lambda text: (Path('x'), 1))
    monkeypatch.setattr(backup, 'RECORD', ROOT / 'project_backup.py')
    monkeypatch.setattr(backup, 'SEVEN_ZIP', ROOT / 'project_backup.py')
    monkeypatch.setattr(backup.getpass, 'getpass', lambda prompt: 'pässword')
    monkeypatch.setattr(backup, 'stage', lambda *a, **k: pytest.fail('staging started'))
    assert backup.main() == 1
    assert 'ASCII' in capsys.readouterr().out


def test_a_password_with_a_line_break_is_refused(monkeypatch):
    assert backup.password_problem('ok-pw') is None
    assert backup.password_problem('a\nb') is not None
    assert backup.password_problem('') is not None
    assert backup.password_problem('pässword') is not None


def test_7_zip_returns_bytes_whether_or_not_a_password_is_given(monkeypatch):
    seen = []
    monkeypatch.setattr(backup.subprocess, 'run', lambda command, **options: seen.append(options) or None)
    backup.seven_zip('l', 'a.7z')
    backup.seven_zip('l', 'a.7z', password='pw')
    assert all('errors' not in options and not options.get('text') for options in seen)


def test_a_db_that_will_not_open_is_copied_and_warned_in_the_log_text(tmp_path, monkeypatch):
    source = tmp_path / 'src'
    source.mkdir()
    (source / 'locked.db').write_bytes(b'real db stand-in')

    def refuse(*args, **options):
        raise sqlite3.OperationalError('database is locked')

    monkeypatch.setattr(backup.sqlite3, 'connect', refuse)
    warnings = backup.stage([(source / 'locked.db', 'project/locked.db')], tmp_path / 'staged')
    assert (tmp_path / 'staged' / 'project' / 'locked.db').read_bytes() == b'real db stand-in'
    assert len(warnings) == 1 and warnings[0].startswith('WARNING') and str(source / 'locked.db') in warnings[0]


def test_a_db_that_is_not_sqlite_gives_no_warning(tmp_path):
    source = tmp_path / 'src'
    source.mkdir()
    (source / 'x.db').write_bytes(b'not a database')
    assert backup.stage([(source / 'x.db', 'project/x.db')], tmp_path / 'staged') == []


def test_a_db_another_program_holds_exclusively_is_warned_and_the_backup_goes_on(tmp_path, monkeypatch):
    source = tmp_path / 'src'
    source.mkdir()
    (source / 'held.db').write_bytes(b'held')
    (source / 'z.txt').write_text('after', encoding='utf-8')
    real_copy = shutil.copy2

    def copy(path, target, *args, **options):
        if Path(path).name == 'held.db':
            raise PermissionError(13, 'being used by another process')
        return real_copy(path, target, *args, **options)

    monkeypatch.setattr(backup.shutil, 'copy2', copy)
    monkeypatch.setattr(backup.sqlite3, 'connect', lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError('locked')))
    warnings = backup.stage([(source / 'held.db', 'project/held.db'), (source / 'z.txt', 'project/z.txt')], tmp_path / 'staged')
    assert (tmp_path / 'staged' / 'project' / 'z.txt').read_text(encoding='utf-8') == 'after'
    assert any('not in the backup' in line and str(source / 'held.db') in line for line in warnings)


def test_prune_sees_archives_an_old_install_made_under_the_old_prefix(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, 'ARCHIVE_PREFIX', 'newp_')
    monkeypatch.setattr(backup, 'OLD_ARCHIVE_PREFIX', 'oldp_')
    destination = tmp_path / 'dest'
    destination.mkdir()
    for name in ('oldp_1', 'oldp_2', 'newp_3'):
        (destination / f'{name}.7z').write_bytes(b'x')
        (destination / f'{name}.7z.log').write_text('VERIFIED\n', encoding='utf-8')
    new = tmp_path / 'newp_4.7z'
    new.write_bytes(b'new')
    backup.deliver(new, destination, 2, 'log')
    assert sorted(path.name for path in destination.glob('*.7z')) == ['newp_3.7z', 'newp_4.7z']  # oldest by stamp go first


def test_former_name_history_bundles_kept(tmp_path):
    """The history bundle an old folder name made stays in the backup, beside the one under the project's name."""
    project = tmp_path / 'NewName'
    project.mkdir()
    for name in ('NewName-history-1.bundle', 'OldName-history-2.bundle', 'Other-history-3.bundle', 'OldName-history.txt'):
        (tmp_path / name).write_text('b', encoding='utf-8')
    found = backup.history_bundles(project, former=('OldName',))
    assert [path.name for path in found] == ['NewName-history-1.bundle', 'OldName-history-2.bundle']
    assert backup.history_bundles(project, former=('NewName', 'OldName')) == found  # no bundle twice
    assert [path.name for path in backup.history_bundles(project, former=())] == ['NewName-history-1.bundle']


def test_plan_carries_the_former_name_bundle(tmp_path):
    project = tmp_path / 'NewName'
    (project / 'docs').mkdir(parents=True)
    (project / 'docs' / 'x.md').write_text('x', encoding='utf-8')
    bundle = f'{backup.FORMER_NAMES[0]}-history-9.bundle'
    (tmp_path / bundle).write_text('b', encoding='utf-8')
    assert f'outside/{bundle}' in [name for _, name in backup.plan(project, tmp_path / 'home')]


def test_a_db_in_a_folder_named_with_a_hash_is_backed_up_whole(tmp_path):
    """j661: `file:<path>` read '#' as a fragment's start (mode=ro lost, a stray empty database opened); the escaped
    URI opens the real file."""
    source = tmp_path / 'a#b'
    source.mkdir()
    good = source / 'good.db'
    with closing(sqlite3.connect(good)) as database:
        database.execute('create table t (a)')
        database.execute('insert into t values (1)')
        database.commit()
    target = tmp_path / 'staged'
    assert backup.stage([(good, 'project/good.db')], target) == []
    with closing(sqlite3.connect(target / 'project' / 'good.db')) as copy:
        assert copy.execute('select a from t').fetchall() == [(1,)]
