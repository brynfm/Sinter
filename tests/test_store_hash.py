"""T19 (R19, F6): install records each store helper's release hash, read from the shared ref, never the working tree."""
import hashlib
import importlib.util
import json
import subprocess
import sys
from datetime import datetime

import pytest

from helpers import ROOT, World
from sinterlib import publish, store_hash

NOW = datetime(2026, 12, 12, 9, 0, 0)
PS1 = 'skills/sessions/skill/store/helper.ps1'
PY = 'skills/sessions/skill/store/helper.py'
NULLS = {'helper.ps1': None, 'helper.py': None}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def git_env(monkeypatch, tmp_path):
    """git reads only a temp config: fixed author, no autocrlf, no system or user file."""
    config_file = tmp_path / 'gitconfig'
    config_file.write_text('[user]\n\tname = Fixture Author\n\temail = fixture@example.invalid\n'
                           '[core]\n\tautocrlf = false\n', encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(config_file))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE'):
        monkeypatch.delenv(name, raising=False)


def git(repo, *args):
    done = subprocess.run(['git', *args], cwd=repo, capture_output=True)
    if done.returncode != 0:
        raise AssertionError(f'git {args}: {done.stderr.decode(errors="replace")}')
    return done.stdout.decode('utf-8').strip()


def commit(repo, files: dict) -> None:
    for rel, data in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    git(repo, 'add', '--', *files)
    git(repo, 'commit', '-q', '-m', 'fixture')


def new_repo(tmp_path):
    repo = tmp_path / 'Sinter'
    repo.mkdir()
    git(repo, 'init', '-q', '-b', 'main')
    return repo


def test_release_hash_from_shared_ref_not_tree(tmp_path, git_env):
    repo = new_repo(tmp_path)
    commit(repo, {PS1: b'released ps1\n', PY: b'released py\n'})
    git(repo, 'update-ref', publish.SHARED_REF, 'HEAD')
    commit(repo, {PS1: b'later ps1\n', PY: b'later py\n'})  # main moved on, not published
    (repo / PY).write_bytes(b'edited in the tree\n')
    assert store_hash.release_helper_hashes(repo) == {'helper.ps1': sha(b'released ps1\n'),
                                                     'helper.py': sha(b'released py\n')}


def test_release_lookup_ignores_a_different_git_directory(tmp_path, git_env, monkeypatch):
    repo = new_repo(tmp_path)
    commit(repo, {PY: b'released\n'})
    git(repo, 'update-ref', publish.SHARED_REF, 'HEAD')
    sibling = tmp_path / 'other'
    sibling.mkdir()
    other = new_repo(sibling)
    commit(other, {PY: b'separate release\n'})
    git(other, 'update-ref', publish.SHARED_REF, 'HEAD')
    monkeypatch.setenv('GIT_DIR', str(other / '.git'))
    monkeypatch.setenv('GIT_WORK_TREE', str(other))
    assert store_hash.release_helper_hashes(repo) == {'helper.ps1': None, 'helper.py': sha(b'released\n')}
    assert store_hash.release_helper_hashes(repo / 'skills') == NULLS


def test_release_hash_none_when_unpublished(tmp_path, git_env):
    repo = new_repo(tmp_path)
    commit(repo, {PY: b'py only\n'})
    assert store_hash.release_helper_hashes(repo) == NULLS  # no shared ref: nothing published
    git(repo, 'update-ref', publish.SHARED_REF, 'HEAD')
    assert store_hash.release_helper_hashes(repo) == {'helper.ps1': None, 'helper.py': sha(b'py only\n')}
    plain = tmp_path / 'plain'
    plain.mkdir()
    assert store_hash.release_helper_hashes(plain) == NULLS  # no clone (a zip): no release hash


def test_release_hash_from_the_old_shared_ref_until_the_new_exists(tmp_path, git_env):
    """An earlier product name's shared ref answers while the new one is absent; the new one wins once made."""
    repo = new_repo(tmp_path)
    commit(repo, {PY: b'old name release\n'})
    git(repo, 'update-ref', publish.OLD_SHARED_REF, 'HEAD')
    assert store_hash.release_helper_hashes(repo) == {'helper.ps1': None, 'helper.py': sha(b'old name release\n')}
    commit(repo, {PY: b'new name release\n'})
    git(repo, 'update-ref', publish.SHARED_REF, 'HEAD')
    assert store_hash.release_helper_hashes(repo) == {'helper.ps1': None, 'helper.py': sha(b'new name release\n')}


def test_release_hash_none_when_the_helper_path_is_a_folder(tmp_path, git_env):
    """The shared ref holds a tree where a helper file belongs: no blob, no release hash (never a tree's bytes)."""
    repo = new_repo(tmp_path)
    commit(repo, {PS1 + '/inner.txt': b'a folder named helper.ps1\n', PY: b'py\n'})
    git(repo, 'update-ref', publish.SHARED_REF, 'HEAD')
    assert store_hash.release_helper_hashes(repo) == {'helper.ps1': None, 'helper.py': sha(b'py\n')}


def installed(world) -> dict:
    return json.loads((world.claude / 'sinter' / 'installed.json').read_text(encoding='utf-8'))


def test_install_records_store_helper(tmp_path):
    # F6: always an object, one key per helper; a World checkout is no clone -> both null (R19 refuses the kit helper)
    world = World(tmp_path)
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    assert installed(world)['storeHelper'] == NULLS


def load_trust_change():
    skill = ROOT / 'skills/sessions/skill'
    spec = importlib.util.spec_from_file_location('sessions_trust_change_t19', skill / 'sessions_trust_change.py')
    before = set(sys.modules)
    sys.path.insert(0, str(skill))
    try:
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(skill))
        for name in set(sys.modules) - before:  # sibling modules imported under bare names
            if name.startswith(('sessions_', 'store_', 'outside_hook')):
                del sys.modules[name]
    return module


def test_recorded_store_helper_reads_back_for_both_platforms(tmp_path, monkeypatch):
    hashes = {'helper.ps1': sha(b'ps1'), 'helper.py': sha(b'py')}
    monkeypatch.setattr(store_hash, 'release_helper_hashes', lambda repo: hashes)
    world = World(tmp_path)
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0, out
    record = world.claude / 'sinter' / 'installed.json'
    trust_change = load_trust_change()
    assert trust_change.recorded_helper_hash(record, 'win32') == hashes['helper.ps1']
    assert trust_change.recorded_helper_hash(record, 'linux') == hashes['helper.py']
    monkeypatch.setattr(store_hash, 'release_helper_hashes', lambda repo: {**hashes, 'helper.py': None})
    code, out = world.run('install', '--apply', now=NOW)  # a later install keeps the object, null for the gap
    assert code == 0, out
    assert trust_change.recorded_helper_hash(record, 'linux') is None
    assert trust_change.recorded_helper_hash(record, 'win32') == hashes['helper.ps1']
