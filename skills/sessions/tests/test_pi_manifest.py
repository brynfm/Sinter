"""sessions_pi_manifest (j299 T5, R19, d336): artefact manifests and entry uses, read and written; placement (R4, I3).
Confined (M9): every test runs under pi_confined (writes, deletes, renames and kills outside tmp_path refused) with
every drive root a temp folder (conftest DRIVE_ROOT). Never a real drive, home, Pi folder or process."""
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

import pytest

import sessions_pi_local_fetch as fetch
import sessions_pi_manifest as manifest
from sessions_base import Refusal
from sessions_pi_local import local_root
from sessions_pi_state import pi_file_lock

pytestmark = pytest.mark.usefixtures('pi_confined')

UNLIKELY_PID = 2 ** 31 - 3  # never signalled: the hook refuses first; no such process if it did not


# -- confinement (M9) -------------------------------------------------------------------------------------------------


def test_confinement_refuses_writes_outside_tmp(tmp_path, pi_confined):
    outside = tmp_path.parent / f'{tmp_path.name}-outside'  # a sibling in pytest's own temp folder: harmless
    inside = tmp_path / 'inside.txt'
    inside.write_text('kept', encoding='utf-8')
    with pytest.raises(PermissionError):
        (outside / 'x.txt').parent.mkdir()
    with pytest.raises(PermissionError):
        outside.with_suffix('.txt').write_text('no', encoding='utf-8')
    with pytest.raises(PermissionError):
        os.open(outside.with_suffix('.bin'), os.O_WRONLY | os.O_CREAT)
    with pytest.raises(PermissionError):
        os.replace(inside, outside.with_suffix('.moved'))
    with pytest.raises(PermissionError):
        os.unlink(outside.with_suffix('.gone'))
    with pytest.raises(PermissionError):
        shutil.rmtree(outside)
    with pytest.raises(PermissionError):
        os.kill(UNLIKELY_PID, signal.SIGTERM)
    with pytest.raises(PermissionError):  # FL-1: Sinter kills by taskkill on Windows; any launch refused
        subprocess.run(['taskkill', '/PID', str(UNLIKELY_PID)] if sys.platform == 'win32' else
                       ['kill', str(UNLIKELY_PID)], capture_output=True)
    assert not outside.exists() and not outside.with_suffix('.txt').exists() and inside.exists()
    assert len(pi_confined) == 8  # each refusal recorded: one swallowed by the code under test still fails the test
    pi_confined.clear()


def test_drive_root_redirected_to_tmp(tmp_path):
    assert fetch.DRIVE_ROOT('D') == tmp_path / 'drives' / 'D'
    assert fetch.to_folder('D:', platform='win32') == tmp_path / 'drives' / 'D' / 'sinter-models'
    assert Path(fetch.DRIVE_ROOT('e')).is_relative_to(tmp_path)


# -- manifests (R19, d336) --------------------------------------------------------------------------------------------

ENV = {}
DIGEST = 'a' * 64


def installed(path, kind='model', size=3, digest=DIGEST):
    return manifest.InstalledFile(str(path), size, digest, kind)


def models_folder(artefact):
    return local_root(ENV) / 'models' / artefact


def make_link(link, target):
    """A folder link: a symlink, else (Windows without the right) a junction; neither -> skip."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except OSError:
        pass
    if sys.platform != 'win32':
        pytest.skip('no folder link here')
    import _winapi
    _winapi.CreateJunction(str(target), str(link))


def test_manifest_atomic_round_trip(tmp_path):
    folder = local_root(ENV) / 'runners' / 'llama-b1'
    files = [installed(folder / 'llama-server.exe', 'runner'), installed(folder / 'lib' / 'ggml.dll', 'runner', 9,
                                                                         'b' * 64)]
    manifest.add_files(ENV, 'llama-b1', 'runner', files)
    assert manifest.read_artefact(ENV, 'llama-b1') == manifest.Manifest('llama-b1', 'runner', 'pending', False,
                                                                         tuple(files))
    assert [path.name for path in manifest.artefact_path(ENV, 'llama-b1').parent.iterdir()] == ['llama-b1.json']
    manifest.add_files(ENV, 'llama-b1', 'runner', [installed(folder / 'llama-server.exe', 'runner', 5, 'c' * 64)])
    assert [(item.size, item.sha256[0]) for item in manifest.read_artefact(ENV, 'llama-b1').files] == [(9, 'b'),
                                                                                                        (5, 'c')]
    assert manifest.all_artefacts(ENV) == ['llama-b1'] and manifest.read_artefact(ENV, 'other') is None
    with pytest.raises(Refusal):  # one artefact, one kind
        manifest.add_files(ENV, 'llama-b1', 'model', [installed(models_folder('llama-b1') / 'q.gguf')])
    sample = tmp_path / 'sample.bin'
    sample.write_bytes(b'abc')
    assert manifest.file_digest(sample) == hashlib.sha256(b'abc').hexdigest()


def test_manifest_lock_held_refuses_with_nothing_written(monkeypatch):
    """FL-10: another writer holds installed.lock: MANIFEST_BUSY after the wait, the manifest untouched."""
    lock = local_root(ENV) / manifest.INSTALLED_FOLDER / manifest.LOCK_FILE
    lock.parent.mkdir(parents=True)
    held, release = threading.Event(), threading.Event()

    def holder():
        with pi_file_lock(lock, datetime.now(timezone.utc), manifest.MANIFEST_BUSY, 0.0):
            held.set()
            release.wait(10)

    thread = threading.Thread(target=holder)
    thread.start()
    try:
        assert held.wait(10)
        monkeypatch.setattr(manifest, 'LOCK_WAIT_SECONDS', 0.0)
        with pytest.raises(Refusal, match='writing an artefact manifest'):
            manifest.add_files(ENV, 'qwen', 'model', [installed(models_folder('qwen') / 'q.gguf')])
    finally:
        release.set()
        thread.join(10)
    assert not manifest.artefact_path(ENV, 'qwen').exists()


def test_add_files_refuses_outside_placement(tmp_path):
    root = local_root(ENV)
    for path in (root / 'models' / 'q.gguf', root / 'models' / 'other' / 'q.gguf', root / 'runners' / 'qwen' / 'q.gguf',
                 tmp_path / 'elsewhere' / 'qwen' / 'q.gguf', root / 'models' / 'qwen' / '..' / '..' / 'keys' / 'k',
                 Path('relative') / 'sinter-models' / 'qwen' / 'q.gguf'):
        with pytest.raises(Refusal):
            manifest.add_files(ENV, 'qwen', 'model', [installed(path)])
        assert manifest.placement_refusal(ENV, 'qwen', path, 'model') is not None
    with pytest.raises(Refusal):  # a runner file under models/
        manifest.add_files(ENV, 'qwen', 'runner', [installed(models_folder('qwen') / 'x.exe', 'runner')])
    with pytest.raises(Refusal):  # a file of another kind than the artefact's
        manifest.write_pending(ENV, 'qwen', 'model', [installed(root / 'runners' / 'qwen' / 'x.exe', 'runner')])
    assert not manifest.artefact_path(ENV, 'qwen').exists()


def test_add_files_refuses_linked_folder(tmp_path):
    real = tmp_path / 'real-models'
    real.mkdir()
    models_folder('qwen').parent.mkdir(parents=True)
    make_link(models_folder('qwen'), real)
    with pytest.raises(Refusal, match='real path'):
        manifest.add_files(ENV, 'qwen', 'model', [installed(models_folder('qwen') / 'q.gguf')])
    assert not manifest.artefact_path(ENV, 'qwen').exists()


def test_placement_behind_a_linked_local_root(tmp_path, monkeypatch):
    """F-9: <localRoot> behind a link: fetch records real paths, so the real root's runners/<A> and models/<A> are
    its folders (as remove's derived paths read them); the linked spelling stays refused (not its real path)."""
    real = tmp_path / 'real-config'
    (real / 'llama').mkdir(parents=True)
    make_link(tmp_path / 'linked-config', real)
    monkeypatch.setattr(manifest, 'local_root', lambda env: tmp_path / 'linked-config' / 'llama')
    for kind, base in (('runner', 'runners'), ('model', 'models')):
        placed = Path(os.path.realpath(real / 'llama')) / base / 'qwen' / 'q.bin'
        assert manifest.placement_refusal(ENV, 'qwen', placed, kind) is None, kind
        assert manifest.artefact_folder(ENV, 'qwen', str(placed), kind) == placed.parent
        linked = tmp_path / 'linked-config' / 'llama' / base / 'qwen' / 'q.bin'
        assert manifest.placement_refusal(ENV, 'qwen', linked, kind) is not None, kind


def test_add_files_full_folder_sinter_models_placement(tmp_path):
    placed = [tmp_path / 'disk2' / 'sinter-models' / 'qwen' / 'q.gguf',
              fetch.DRIVE_ROOT('D') / 'sinter-models' / 'qwen' / 'q.gguf', models_folder('qwen') / 'q.gguf']
    if sys.platform == 'win32':  # R4: the folder name case-folded on Windows
        placed.append(tmp_path / 'disk3' / 'SINTER-MODELS' / 'qwen' / 'q.gguf')
    for path in placed:
        assert manifest.placement_refusal(ENV, 'qwen', path, 'model') is None, path
    manifest.add_files(ENV, 'qwen', 'model', [installed(path) for path in placed])
    assert [item.path for item in manifest.read_artefact(ENV, 'qwen').files] == [str(path) for path in placed]
    for path in (tmp_path / 'disk2' / 'qwen' / 'q.gguf', tmp_path / 'disk2' / 'sinter-models' / 'q.gguf',
                 tmp_path / 'disk2' / 'sinter-models' / 'other' / 'q.gguf'):
        assert manifest.placement_refusal(ENV, 'qwen', path, 'model') is not None, path


def test_artefact_name_refusal():
    for bad in ('..', 'c:', 'con', 'A', 'con.json', '', 'a/b', 'a' + os.sep + 'b', '.hidden'):
        assert manifest.artefact_name_refusal(bad) is not None, bad
        with pytest.raises(ValueError):
            manifest.artefact_path(ENV, bad)
        with pytest.raises(ValueError):
            manifest.entry_uses_path(ENV, bad)
    assert manifest.artefact_name_refusal('llama-b1') is None


def test_manifest_pending_then_installed_round_trip():
    files = (installed(models_folder('qwen') / 'q.gguf', size=17),)
    manifest.write_pending(ENV, 'qwen', 'model', files)
    assert manifest.read_artefact(ENV, 'qwen') == manifest.Manifest('qwen', 'model', 'pending', False, files)
    manifest.mark_installed(ENV, 'qwen', owned=True)
    assert manifest.read_artefact(ENV, 'qwen') == manifest.Manifest('qwen', 'model', 'installed', True, files)
    path = manifest.artefact_path(ENV, 'qwen')
    path.write_text(json.dumps({**json.loads(path.read_text(encoding='utf-8')), 'state': 'done'}), encoding='utf-8')
    assert manifest.read_artefact(ENV, 'qwen').state == 'pending'  # unknown state: never more than proven
    with pytest.raises(Refusal):
        manifest.mark_installed(ENV, 'absent', owned=True)
    path.write_text('{"kind": "model", "files": [{"path": "relative"}]}', encoding='utf-8')
    with pytest.raises(Refusal):
        manifest.read_artefact(ENV, 'qwen')


def test_manifest_owned_false_round_trip():
    files = (installed(models_folder('qwen') / 'q.gguf'),)
    manifest.add_files(ENV, 'qwen', 'model', files)
    manifest.mark_installed(ENV, 'qwen', owned=False)  # found in place: used, not owned (d336)
    assert manifest.read_artefact(ENV, 'qwen') == manifest.Manifest('qwen', 'model', 'installed', False, files)
    path = manifest.artefact_path(ENV, 'qwen')
    data = json.loads(path.read_text(encoding='utf-8'))
    assert data['owned'] is False
    path.write_text(json.dumps({key: value for key, value in data.items() if key != 'owned'}), encoding='utf-8')
    assert manifest.read_artefact(ENV, 'qwen').owned is False  # absent: not owned


def test_forged_uses_traversal_refused():
    manifest.write_uses(ENV, 'sinter-local', ('llama-b1', 'qwen'))
    assert manifest.read_uses(ENV, 'sinter-local') == ('llama-b1', 'qwen')
    assert manifest.users_of(ENV, 'qwen') == ['sinter-local'] and manifest.read_uses(ENV, 'other') == ()
    with pytest.raises(ValueError):
        manifest.write_uses(ENV, 'sinter-local', ('../keys',))
    path = manifest.entry_uses_path(ENV, 'sinter-local')
    path.write_text(json.dumps({'uses': ['..', 'qwen']}), encoding='utf-8')
    with pytest.raises(Refusal):
        manifest.read_uses(ENV, 'sinter-local')
    with pytest.raises(Refusal):
        manifest.users_of(ENV, 'qwen')
    path.write_text(json.dumps({'uses': ['qwen']}), encoding='utf-8')
    (path.parent / 'Bad Name.json').write_text('{"uses": ["qwen"]}', encoding='utf-8')
    with pytest.raises(Refusal):  # a uses file no entry can own: nothing is deleted on its say
        manifest.users_of(ENV, 'qwen')
