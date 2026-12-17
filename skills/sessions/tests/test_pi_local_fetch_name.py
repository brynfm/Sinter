"""pi local fetch --name A (j299 T6; R4, R4a, R19, R27, lead d336): placement under the artefact's folder, the runner +
companion zip pair, the artefact manifest (pending before any download, installed once sha256 checked and in place,
owned only when fetch placed the file), the memory check before the yes, terminal-only. Confined (pi_confined, every
drive a temp folder through DRIVE_ROOT); a fake network, disk and graphics card. Never a real download."""
import hashlib
import io
import json
import os
import sys
import threading
import zipfile
from pathlib import Path

import pytest

import sessions
import sessions_busy
import sessions_pi_local_estimate
import sessions_pi_local_fetch as fetch
import sessions_pi_manifest as manifests
from helpers import NOW
from sessions_base import process_creation_time
from sessions_land_state import pid_view
from sessions_pi_local import local_root

pytestmark = pytest.mark.usefixtures('pi_confined')  # M9: confined before the first failing run

GB = 1 << 30
MODEL = b'GGUF' + bytes(range(256)) * 4
MODEL_URL = 'https://models.example.com/org/repo/resolve/main/Model-Q4.gguf'
RUNNER_URL = 'https://github.com/org/llama/releases/download/b1/llama-bin.zip'
CUDART_URL = 'https://github.com/org/llama/releases/download/b1/cudart.zip'
RECIPE_BYTES = 17_659_407_264  # d331's worked example: Sinter's recipe file
ARTEFACT = 'qwen-q4'
RUNNER = 'llama-b1'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def zipped(members):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


class Net:
    """A fake web server (whole files by URL, Range honoured; `sizes` overrides the announced size) and disk."""

    def __init__(self):
        self.files, self.sizes, self.calls = {}, {}, []
        self.fail_at = None
        self.free = 100 * GB
        self.on_open = None

    def size(self, url):
        self.calls.append(('size', url))
        return self.sizes.get(url, len(self.files[url]))

    def open(self, url, offset):
        self.calls.append(('open', url, offset))
        if self.on_open is not None:
            self.on_open(url)
        data = self.files[url]

        def chunks():
            for at in range(offset, len(data), 64):
                if self.fail_at is not None and at >= self.fail_at:
                    self.fail_at = None
                    raise OSError('connection reset')
                yield data[at:at + 64]

        return (206 if offset else 200), offset, chunks()

    def opened(self):
        return [call for call in self.calls if call[0] == 'open']


@pytest.fixture
def net(monkeypatch):
    fake = Net()
    fake.files[MODEL_URL] = MODEL
    fake.files[RUNNER_URL] = zipped({'llama-server.exe': b'MZ', 'lib/ggml.dll': b'DLL'})
    fake.files[CUDART_URL] = zipped({'cudart64_12.dll': b'CUDA'})
    monkeypatch.setattr(fetch, 'URL_SIZE', fake.size)
    monkeypatch.setattr(fetch, 'URL_OPEN', fake.open)
    monkeypatch.setattr(fetch, 'FREE_BYTES', lambda path: fake.free)
    monkeypatch.setattr(fetch, 'IS_TERMINAL', lambda: False)
    monkeypatch.setattr(sessions_busy, 'busy_reasons', lambda env: [])
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: [(24.0, 0.0)])  # one card: --fit measures after
    return fake


def pi_fetch(*argv, **env):
    return sessions.main(['pi', 'local', 'fetch', *argv], env, NOW)


def model_fetch(*argv):
    return pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes', *argv)


def runner_fetch(net, *argv, name=RUNNER):
    return pi_fetch('--name', name, '--url', RUNNER_URL, '--sha256', sha(net.files[RUNNER_URL]), '--yes', *argv)


def with_cudart(net, digest=None):
    return ('--companion-url', CUDART_URL, '--companion-sha256', digest or sha(net.files[CUDART_URL]))


def root():
    return local_root({})


def files_under(folder):
    return sorted(str(path.relative_to(folder)).replace('\\', '/') for path in Path(folder).rglob('*')
                  if path.is_file())


def manifest(name=ARTEFACT):
    return manifests.read_artefact({}, name)


def real(path):
    return os.path.normcase(os.path.realpath(path))


def recorded(name=ARTEFACT):
    return sorted(os.path.normcase(item.path) for item in manifest(name).files)


# -- terminal-only, names ----------------------------------------------------------------------------------------------


def test_fetch_terminal_only(net, tmp_path, capsys):
    assert pi_fetch('--name', ARTEFACT, '--url', MODEL_URL, '--sha256', sha(MODEL), '--yes',
                    CLAUDE_CODE_SESSION_ID='s1') == 2
    assert 'own terminal' in capsys.readouterr().out
    assert net.calls == [] and not root().exists()


@pytest.mark.parametrize('name', ['..', 'c:', 'con', 'Qwen', '../x', 'qwen.'])
def test_fetch_bad_name_refused(net, capsys, name):
    assert pi_fetch('--name', name, '--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 2
    assert 'not an artefact name' in capsys.readouterr().out
    assert net.calls == [] and not root().exists()


# -- model placement (R4, Q2) ------------------------------------------------------------------------------------------


def test_name_places_model_under_artefact_folder(net, capsys):
    assert model_fetch('--name', ARTEFACT) == 0, capsys.readouterr().out
    placed = root() / 'models' / ARTEFACT / 'Model-Q4.gguf'
    assert placed.read_bytes() == MODEL and files_under(root() / 'models') == [f'{ARTEFACT}/Model-Q4.gguf']
    assert recorded() == [real(placed)]


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows drive letters')
def test_name_drive_to_under_sinter_models(net, capsys):
    assert model_fetch('--name', ARTEFACT, '--to', 'D:') == 0, capsys.readouterr().out
    placed = fetch.DRIVE_ROOT('D') / 'sinter-models' / ARTEFACT / 'Model-Q4.gguf'
    assert placed.read_bytes() == MODEL and recorded() == [real(placed)]


def test_name_full_folder_to_under_sinter_models(net, tmp_path, capsys):
    disk = tmp_path / 'data-disk'
    disk.mkdir()
    assert model_fetch('--name', ARTEFACT, '--to', str(disk)) == 0, capsys.readouterr().out
    placed = disk / 'sinter-models' / ARTEFACT / 'Model-Q4.gguf'
    assert files_under(disk) == [f'sinter-models/{ARTEFACT}/Model-Q4.gguf'] and recorded() == [real(placed)]


def test_name_full_folder_named_sinter_models_no_second_level(net, tmp_path, capsys):
    folder = tmp_path / 'data-disk' / ('SINTER-MODELS' if sys.platform == 'win32' else 'sinter-models')
    folder.mkdir(parents=True)
    assert model_fetch('--name', ARTEFACT, '--to', str(folder)) == 0, capsys.readouterr().out
    assert files_under(folder) == [f'{ARTEFACT}/Model-Q4.gguf']


def _link(link, target):
    if sys.platform == 'win32':
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def test_name_full_folder_link_records_real_path(net, tmp_path, capsys):
    target, link = tmp_path / 'real-disk', tmp_path / 'linked-disk'
    target.mkdir()
    _link(link, target)
    assert model_fetch('--name', ARTEFACT, '--to', str(link)) == 0, capsys.readouterr().out
    placed = target / 'sinter-models' / ARTEFACT / 'Model-Q4.gguf'
    assert placed.read_bytes() == MODEL and recorded() == [real(placed)]
    assert manifests.placement_refusal({}, ARTEFACT, manifest().files[0].path, 'model') is None


def test_full_folder_without_name_unchanged(net, tmp_path, capsys):
    disk = tmp_path / 'data-disk'
    disk.mkdir()
    assert model_fetch('--to', str(disk)) == 0, capsys.readouterr().out
    assert files_under(disk) == ['Model-Q4.gguf'] and not (root() / 'installed').exists()


# -- runner zips (R4a, Q1) ---------------------------------------------------------------------------------------------


def test_name_zip_unzips_to_runners_artefact(net, capsys):
    assert runner_fetch(net) == 0, capsys.readouterr().out
    folder = root() / 'runners' / RUNNER
    assert files_under(folder) == ['lib/ggml.dll', 'llama-server.exe']
    found = manifest(RUNNER)
    assert (found.kind, found.state, found.owned) == ('runner', 'installed', True)
    assert recorded(RUNNER) == sorted(real(folder / part) for part in ('lib/ggml.dll', 'llama-server.exe'))
    assert {item.sha256 for item in found.files} == {sha(b'MZ'), sha(b'DLL')}
    assert files_under(root() / 'downloads') == []  # the zip went once unzipped


def test_name_zip_other_unzip_to_refused(net, capsys):
    for folder in ('b1', f'runners/{RUNNER}x', 'runners'):
        assert runner_fetch(net, '--unzip-to', folder) == 2, folder
        assert '--unzip-to' in capsys.readouterr().out
    assert net.calls == [] and not root().exists()
    assert runner_fetch(net, '--unzip-to', f'runners\\{RUNNER}') == 0, capsys.readouterr().out
    assert (root() / 'runners' / RUNNER / 'llama-server.exe').is_file()


def test_name_two_zips_one_folder_one_manifest(net, capsys):
    assert runner_fetch(net, *with_cudart(net)) == 0, capsys.readouterr().out
    folder = root() / 'runners' / RUNNER
    assert files_under(folder) == ['cudart64_12.dll', 'lib/ggml.dll', 'llama-server.exe']
    assert manifests.all_artefacts({}) == [RUNNER] and len(manifest(RUNNER).files) == 3
    assert files_under(root() / 'downloads') == [] and files_under(root() / 'runners') == [
        f'{RUNNER}/cudart64_12.dll', f'{RUNNER}/lib/ggml.dll', f'{RUNNER}/llama-server.exe']


def test_two_zips_same_file_name_refused(net, capsys):
    net.files[CUDART_URL] = zipped({'bin/GGML.dll': b'other'})
    assert runner_fetch(net, *with_cudart(net)) == 2
    assert 'ggml.dll' in capsys.readouterr().out.lower()
    assert not (root() / 'runners' / RUNNER).exists() and files_under(root() / 'runners') == []
    assert manifest(RUNNER).state == 'pending'


def test_second_sha_mismatch_keeps_nothing(net, capsys):
    assert runner_fetch(net, *with_cudart(net, digest=sha(b'not it'))) == 2
    assert 'sha256' in capsys.readouterr().out
    assert not (root() / 'runners').exists() or files_under(root() / 'runners') == []
    assert not (root() / 'runners' / RUNNER).exists()
    assert 'cudart.zip' not in files_under(root() / 'downloads')  # the mismatch deleted, nothing unzipped
    assert 'cudart.zip.part' not in files_under(root() / 'downloads')
    assert manifest(RUNNER).state == 'pending'


def test_companion_without_name_or_zip_refused(net, capsys):
    digest = sha(net.files[CUDART_URL])
    assert pi_fetch('--url', RUNNER_URL, '--sha256', sha(net.files[RUNNER_URL]), '--unzip-to', 'b1',
                    '--companion-url', CUDART_URL, '--companion-sha256', digest, '--yes') == 2
    assert model_fetch('--name', ARTEFACT, '--companion-url', CUDART_URL, '--companion-sha256', digest) == 2
    assert runner_fetch(net, '--companion-url', CUDART_URL) == 2  # its sha256 too
    assert runner_fetch(net, '--companion-sha256', digest) == 2
    assert capsys.readouterr().out.count('--companion') >= 4
    assert net.calls == [] and not root().exists()


# -- manifest and ownership (R19, d336) --------------------------------------------------------------------------------


def test_manifest_written_after_sha_ok(net, capsys):
    assert model_fetch('--name', ARTEFACT) == 0, capsys.readouterr().out
    found = manifest()
    assert (found.kind, found.state, found.owned) == ('model', 'installed', True)
    assert [(item.size, item.sha256, item.kind) for item in found.files] == [(len(MODEL), sha(MODEL), 'model')]


def test_sha_mismatch_never_installed(net, capsys):
    assert pi_fetch('--name', ARTEFACT, '--url', MODEL_URL, '--sha256', sha(b'other'), '--yes') == 2
    assert 'sha256' in capsys.readouterr().out
    assert files_under(root() / 'models') == []
    found = manifest()
    assert found.state == 'pending' and found.owned is False  # ruling 2: pending stays (d336), never installed


def test_pending_manifest_other_sha_not_completed_owned(net, capsys):
    """T6-1: a pending manifest pins one file; a file in place with another sha256 is not this fetch's output."""
    assert pi_fetch('--name', ARTEFACT, '--url', MODEL_URL, '--sha256', sha(b'other'), '--yes') == 2
    placed = root() / 'models' / ARTEFACT / 'Model-Q4.gguf'
    placed.write_bytes(MODEL)  # the owner's own copy, dropped in by hand
    assert model_fetch('--name', ARTEFACT) == 2
    assert ARTEFACT in capsys.readouterr().out
    assert (manifest().state, manifest().owned) == ('pending', False) and placed.read_bytes() == MODEL
    assert {item.sha256 for item in manifest().files} == {sha(b'other')}


def test_one_artefact_one_fetch_at_a_time(net, capsys):
    """T6-2: another fetch of the same --name (any file) holds the artefact's lock: a wait, nothing touched."""
    lock = root() / 'downloads' / 'artefacts' / f'{ARTEFACT}.lock'
    lock.parent.mkdir(parents=True)
    done = threading.Event()
    parked = threading.Thread(target=done.wait, args=(10,))  # a live thread of this process, not the caller
    parked.start()
    try:
        lock.write_text(json.dumps({'pid': os.getpid(), 'start': process_creation_time(os.getpid()),
                                    'view': pid_view(), 'thread': parked.ident, 'time': 'now'}), encoding='utf-8')
        assert model_fetch('--name', ARTEFACT) == sessions_busy.MACHINE_BUSY
    finally:
        done.set()
        parked.join()
    assert ARTEFACT in capsys.readouterr().out and net.calls == [] and manifest() is None


def test_artefact_folder_with_other_files_refused(net, capsys):
    folder = root() / 'models' / ARTEFACT
    folder.mkdir(parents=True)
    (folder / 'mine.gguf').write_bytes(b'mine')
    assert model_fetch('--name', ARTEFACT) == 2
    assert 'mine.gguf' in capsys.readouterr().out
    assert net.opened() == [] and files_under(folder) == ['mine.gguf'] and manifest() is None


def test_stray_part_never_resumed_nor_deleted(net, capsys):
    """T6-3 / RR-3: a .part no pending fetch with this --sha256 made: refused before any download, its bytes kept."""
    folder = root() / 'models' / ARTEFACT
    folder.mkdir(parents=True)
    part = folder / 'Model-Q4.gguf.part'
    part.write_bytes(b'not ours')
    assert model_fetch('--name', ARTEFACT) == 2
    assert 'another --sha256' in capsys.readouterr().out
    assert net.opened() == [] and part.read_bytes() == b'not ours' and manifest() is None


def test_pending_manifest_written_before_download(net, capsys):
    seen = []
    net.on_open = lambda url: seen.append(manifest())
    assert model_fetch('--name', ARTEFACT) == 0, capsys.readouterr().out
    assert [(item.state, item.owned) for item in seen] == [('pending', False)]
    assert recorded() == [real(root() / 'models' / ARTEFACT / 'Model-Q4.gguf')]
    assert seen[0].files[0].sha256 == sha(MODEL)


class Crash(Exception):
    """The process ending between the file landing and its manifest's last write."""


def test_crash_between_file_landing_and_manifest_write_rerun_completes_owned(net, monkeypatch, capsys):
    def crash(env, artefact, owned):
        raise Crash()

    original = manifests.mark_installed
    monkeypatch.setattr(manifests, 'mark_installed', crash)
    with pytest.raises(Crash):
        model_fetch('--name', ARTEFACT)
    assert (root() / 'models' / ARTEFACT / 'Model-Q4.gguf').read_bytes() == MODEL
    assert manifest().state == 'pending'
    monkeypatch.setattr(manifests, 'mark_installed', original)  # never undo(): it would lift conftest's seams too
    opened = len(net.opened())
    assert model_fetch('--name', ARTEFACT) == 0, capsys.readouterr().out
    assert len(net.opened()) == opened  # completed, not fetched again
    assert (manifest().state, manifest().owned) == ('installed', True)


def test_found_file_without_manifest_recorded_owned_false(net, capsys):
    folder = root() / 'models' / ARTEFACT
    folder.mkdir(parents=True)
    (folder / 'Model-Q4.gguf').write_bytes(MODEL)
    assert model_fetch('--name', ARTEFACT) == 0
    assert 'not owned' in capsys.readouterr().out
    assert net.opened() == [] and (manifest().state, manifest().owned) == ('installed', False)
    assert model_fetch('--name', ARTEFACT) == 0  # a rerun never turns it into Sinter's own
    assert manifest().owned is False


def test_runner_folder_without_manifest_never_taken_over(net, capsys):
    folder = root() / 'runners' / RUNNER
    folder.mkdir(parents=True)
    assert runner_fetch(net) == 2  # even empty
    assert RUNNER in capsys.readouterr().out
    (folder / 'llama-server.exe').write_bytes(b'theirs')
    assert runner_fetch(net) == 2
    assert net.calls == [] and files_under(folder) == ['llama-server.exe'] and manifest(RUNNER) is None
    assert (folder / 'llama-server.exe').read_bytes() == b'theirs'


@pytest.mark.parametrize('folder', ['installed', 'installed/artefacts', 'Installed/x'])
def test_unzip_to_installed_refused(net, capsys, folder):
    assert pi_fetch('--url', RUNNER_URL, '--sha256', sha(net.files[RUNNER_URL]), '--unzip-to', folder, '--yes') == 2
    assert 'installed' in capsys.readouterr().out and net.calls == []


# -- memory before the yes (R7, R27) -----------------------------------------------------------------------------------


def test_memory_pre_check_recipe_passes_one_card(net, monkeypatch, capsys):
    net.sizes[MODEL_URL] = RECIPE_BYTES
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: [(23.99, 1.0)])
    monkeypatch.setattr(fetch, 'IS_TERMINAL', lambda: True)
    asked = []
    monkeypatch.setattr(fetch, 'ASK', lambda text: asked.append(text) or 'n')
    assert pi_fetch('--name', ARTEFACT, '--url', MODEL_URL, '--sha256', sha(MODEL)) == 1
    assert f'{RECIPE_BYTES:,} bytes' in asked[0] and net.opened() == []  # passed the check, then the owner said no


def test_memory_pre_check_refused_with_numbers(net, monkeypatch, capsys):
    net.sizes[MODEL_URL] = RECIPE_BYTES
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: [(16.0, 0.0)])
    assert model_fetch('--name', ARTEFACT) == 2
    out = capsys.readouterr().out
    assert 'Does not fit' in out and 'card 16.00 GiB' in out and 'GiB at' in out
    assert net.opened() == [] and manifest() is None


def test_memory_unknown_needs_memory_gb(net, monkeypatch, capsys):
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: [])
    monkeypatch.setattr(sessions_pi_local_estimate, 'CAPACITY', lambda: None)
    assert model_fetch('--name', ARTEFACT) == 2
    assert '--memory-gb' in capsys.readouterr().out and net.opened() == []
    assert model_fetch('--name', ARTEFACT, '--memory-gb', '32') == 0
    assert 'given, not measured' in capsys.readouterr().out


def test_memory_gb_refused_when_measured(net, capsys):
    assert model_fetch('--name', ARTEFACT, '--memory-gb', '32') == 2
    assert 'only for unknown memory' in capsys.readouterr().out and net.opened() == []


def test_size_changed_since_proposal_refused(net, capsys):
    assert model_fetch('--name', ARTEFACT, '--size', str(len(MODEL) + 1)) == 2
    assert f'{len(MODEL):,}' in capsys.readouterr().out and net.opened() == []
    assert runner_fetch(net, *with_cudart(net), '--companion-size', '7') == 2
    assert net.opened() == []
    assert model_fetch('--name', ARTEFACT, '--size', str(len(MODEL))) == 0


def test_rerun_resumes_from_part_with_name(net, capsys):
    net.fail_at = 512
    assert model_fetch('--name', ARTEFACT) == 2
    part = root() / 'models' / ARTEFACT / 'Model-Q4.gguf.part'
    assert part.stat().st_size == 512 and manifest().state == 'pending'
    assert model_fetch('--name', ARTEFACT) == 0, capsys.readouterr().out
    assert net.opened()[-1] == ('open', MODEL_URL, 512) and not part.exists()
    assert (manifest().state, manifest().owned) == ('installed', True)
