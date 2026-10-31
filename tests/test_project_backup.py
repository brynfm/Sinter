"""project_backup.py: what goes in, a real archive restored, what pruning may delete, a session refused."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import project_backup as backup  # noqa: E402


def world(tmp_path):
    project = tmp_path / 'CIDE'
    for name in ('docs/x.md', 'temp/y.txt', '.git/objects/a', '.git/HEAD', '__pycache__/z.pyc', 'skills/.ruff_cache/q'):
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(name, encoding='utf-8')
    (tmp_path / 'CIDE-history-1.bundle').write_text('b', encoding='utf-8')
    return project


def test_plan_keeps_ignored_work_git_and_the_bundle_drops_caches(tmp_path):
    project = world(tmp_path)
    names = [name for _, name in backup.plan(project, tmp_path / 'home')]
    assert {'project/docs/x.md', 'project/temp/y.txt', 'outside/CIDE-history-1.bundle'} <= set(names)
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
    assert backup.seven_zip('l', str(archive), '-pwrong').returncode != 0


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
        (destination / f'CIDE-backup_{day}.7z').write_bytes(b'x')
        (destination / f'CIDE-backup_{day}.7z.log').write_text('VERIFIED\n', encoding='utf-8')
    (destination / 'CIDE-backup_0.7z').write_bytes(b'not ours: no log')
    (destination / 'other.7z').write_bytes(b'x')
    new = tmp_path / 'CIDE-backup_4.7z'
    new.write_bytes(b'new')
    backup.deliver(new, destination, 2, 'log')
    assert sorted(path.name for path in destination.glob('*.7z')) == ['CIDE-backup_0.7z', 'CIDE-backup_3.7z',
                                                                       'CIDE-backup_4.7z', 'other.7z']


def test_a_session_is_refused_before_any_password():
    done = subprocess.run([sys.executable, str(ROOT / 'project_backup.py')], capture_output=True, text=True,
                          env={**__import__('os').environ, 'CLAUDECODE': '1'}, stdin=subprocess.DEVNULL)
    assert done.returncode == 2 and 'own terminal' in done.stdout


def test_record_lines_are_read_and_required():
    assert backup.read_record('Destination: G:\\x\nKeep: 3\n') == (Path('G:\\x'), 3)
    with pytest.raises(RuntimeError):
        backup.read_record('nothing')
