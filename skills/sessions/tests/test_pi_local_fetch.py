"""sessions_pi_local_fetch (j272 Task 5, rulings T5-a, T5-b): pi local fetch, one file per call: busy first, https
only, size shown and a yes, the disk floor from pi/local-limits.json, resume by HTTP Range re-hashed whole, sha256
checked (a mismatch deletes), zip-slip refused, --to for model files only. A fake network and disk (the URL_SIZE,
URL_OPEN and FREE_BYTES seams); temp roots only. Never a real download."""
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

import sessions
import sessions_busy
import sessions_pi_local_fetch as fetch
from helpers import NOW
from sessions_pi_local import local_root

GB = 1 << 30
MODEL = b'GGUF' + bytes(range(256)) * 4
MODEL_URL = 'https://models.example.com/org/repo/resolve/main/Model-Q4.gguf'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def zipped(members):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


class Net:
    """A fake web server (whole files by URL, Range honoured unless told otherwise) and disk (free bytes)."""

    def __init__(self):
        self.files, self.calls = {}, []
        self.fail_at = None  # the stream breaks once when it reaches this byte
        self.ignore_range = False
        self.free = 100 * GB

    def size(self, url):
        self.calls.append(('size', url))
        return len(self.files[url])

    def open(self, url, offset):
        self.calls.append(('open', url, offset))
        data = self.files[url]
        start = offset if offset and not self.ignore_range else 0
        status = 206 if start else 200

        def chunks():
            for at in range(start, len(data), 64):
                if self.fail_at is not None and at >= self.fail_at:
                    self.fail_at = None
                    raise OSError('connection reset')
                yield data[at:at + 64]

        return status, start, chunks()

    def opened(self):
        return [call for call in self.calls if call[0] == 'open']


@pytest.fixture
def net(monkeypatch):
    fake = Net()
    fake.files[MODEL_URL] = MODEL
    monkeypatch.setattr(fetch, 'URL_SIZE', fake.size)
    monkeypatch.setattr(fetch, 'URL_OPEN', fake.open)
    monkeypatch.setattr(fetch, 'FREE_BYTES', lambda path: fake.free)
    monkeypatch.setattr(fetch, 'IS_TERMINAL', lambda: False)
    monkeypatch.setattr(sessions_busy, 'busy_reasons', lambda env: [])
    return fake


def pi_fetch(*argv, **env):
    return sessions.main(['pi', 'local', 'fetch', *argv], env, NOW)


def models_dir():
    return local_root({}) / 'models'


def files_under(folder):
    return sorted(str(path.relative_to(folder)).replace('\\', '/') for path in Path(folder).rglob('*') if path.is_file())


def test_conftest_seams_refuse():
    for name, call in (('sessions_pi_local_fetch.URL_SIZE', lambda: fetch.URL_SIZE(MODEL_URL)),
                       ('sessions_pi_local_fetch.URL_OPEN', lambda: fetch.URL_OPEN(MODEL_URL, 0))):
        with pytest.raises(AssertionError, match=f'test touched the real {name}'):
            call()


def test_fetch_places_a_model_after_its_checksum(net, capsys):
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 0, capsys.readouterr().out
    assert (models_dir() / 'Model-Q4.gguf').read_bytes() == MODEL
    assert files_under(models_dir()) == ['Model-Q4.gguf']  # no .part left
    assert str(models_dir() / 'Model-Q4.gguf') in capsys.readouterr().out


def test_fetch_refuses_http(net, capsys):
    for url in ('http://models.example.com/Model-Q4.gguf', 'ftp://models.example.com/Model-Q4.gguf',
                'https://user:hunter2@models.example.com/Model-Q4.gguf', 'https://models.example.com/'):
        net.files[url] = MODEL
        assert pi_fetch('--url', url, '--sha256', sha(MODEL), '--yes') == 2, url
        assert 'hunter2' not in capsys.readouterr().out
    assert net.calls == [] and not models_dir().exists()


def test_fetch_refuses_a_bad_digest(net, capsys):
    assert pi_fetch('--url', MODEL_URL, '--sha256', 'abc', '--yes') == 2
    assert 'sha256' in capsys.readouterr().out and net.calls == []


def test_fetch_checksum_mismatch_deletes(net, capsys):
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(b'other'), '--yes') == 2
    assert 'sha256' in capsys.readouterr().out
    assert files_under(local_root({})) == []  # neither the file nor its .part


def test_fetch_holds_when_busy(net, monkeypatch, capsys):
    monkeypatch.setattr(sessions_busy, 'busy_reasons', lambda env: ['CPU at 97%'])
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == sessions_busy.MACHINE_BUSY
    assert 'CPU at 97%' in capsys.readouterr().out and net.calls == []


def test_fetch_shows_size_needs_yes(net, monkeypatch, capsys):
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL)) == 2  # no terminal to ask, no --yes
    out = capsys.readouterr().out
    assert f'{len(MODEL):,} bytes' in out and '--yes' in out and net.opened() == []
    monkeypatch.setattr(fetch, 'IS_TERMINAL', lambda: True)
    asked = []
    monkeypatch.setattr(fetch, 'ASK', lambda text: asked.append(text) or 'n')
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL)) == 1
    assert f'{len(MODEL):,} bytes' in asked[0] and str(models_dir()) in asked[0] and net.opened() == []
    monkeypatch.setattr(fetch, 'ASK', lambda text: 'y')
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL)) == 0
    assert (models_dir() / 'Model-Q4.gguf').read_bytes() == MODEL


def test_fetch_refuses_below_disk_floor(net, capsys):
    floor = fetch.disk_floor_gb()
    net.free = int(floor * GB) + len(MODEL) - 1
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 2
    assert 'diskFloorGb' in capsys.readouterr().out and net.opened() == []
    net.free += 1
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 0


def test_fetch_to_places_model_only(net, tmp_path, capsys):
    disk = tmp_path / 'data-disk'
    disk.mkdir()
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--to', str(disk), '--yes') == 0
    assert (disk / 'Model-Q4.gguf').read_bytes() == MODEL and not models_dir().exists()
    runner = 'https://github.com/org/llama/releases/download/b1/llama-bin.zip'
    net.files[runner] = zipped({'llama-server.exe': b'MZ'})
    assert pi_fetch('--url', runner, '--sha256', sha(net.files[runner]), '--unzip-to', 'b1', '--to', str(disk),
                    '--yes') == 2
    assert '--to' in capsys.readouterr().out and files_under(disk) == ['Model-Q4.gguf']
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--to', 'relative/folder', '--yes') == 2


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows drive letters')
def test_fetch_to_a_drive_uses_a_sinter_folder():
    assert fetch.to_folder('D:') == Path('D:/sinter-models')
    assert fetch.to_folder('d:\\') == Path('d:/sinter-models')
    assert fetch.to_folder('D:\\models') == Path('D:/models')


def test_fetch_resumes_partial_and_rehashes_whole(net, capsys):
    net.fail_at = 512
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 2
    assert 'run the same' in capsys.readouterr().out
    part = models_dir() / 'Model-Q4.gguf.part'
    assert part.stat().st_size == 512
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 0
    assert net.opened()[-1] == ('open', MODEL_URL, 512) and not part.exists()
    assert (models_dir() / 'Model-Q4.gguf').read_bytes() == MODEL


def test_fetch_restarts_when_the_server_ignores_range(net):
    net.fail_at = 512
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 2
    net.ignore_range = True
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 0
    assert (models_dir() / 'Model-Q4.gguf').read_bytes() == MODEL


def test_fetch_keeps_a_different_file_of_that_name(net, capsys):
    models_dir().mkdir(parents=True)
    (models_dir() / 'Model-Q4.gguf').write_bytes(b'mine')
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 2
    assert (models_dir() / 'Model-Q4.gguf').read_bytes() == b'mine' and net.opened() == []
    (models_dir() / 'Model-Q4.gguf').write_bytes(MODEL)
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 0  # already here
    assert net.opened() == []


def test_fetch_unzips_a_runner_under_local_root(net, capsys):
    runner = 'https://github.com/org/llama/releases/download/b1/llama-bin.zip'
    net.files[runner] = zipped({'llama-server.exe': b'MZ', 'lib/ggml.dll': b'DLL'})
    assert pi_fetch('--url', runner, '--sha256', sha(net.files[runner]), '--unzip-to', 'b1', '--yes') == 0
    assert files_under(local_root({})) == ['b1/lib/ggml.dll', 'b1/llama-server.exe']  # the zip went
    assert str(local_root({}) / 'b1') in capsys.readouterr().out


@pytest.mark.parametrize('member', ['../evil.txt', 'a/../../evil.txt', '/evil.txt', '\\evil.txt', 'C:/evil.txt',
                                    'a\\..\\..\\evil.txt', 'data.txt:stream', 'bin/con.txt'])
def test_fetch_refuses_zip_slip(net, tmp_path, capsys, member):
    runner = 'https://github.com/org/llama/releases/download/b1/llama-bin.zip'
    net.files[runner] = zipped({'llama-server.exe': b'MZ', member: b'owned'})
    assert pi_fetch('--url', runner, '--sha256', sha(net.files[runner]), '--unzip-to', 'b1', '--yes') == 2
    assert 'outside' in capsys.readouterr().out
    assert not (local_root({}) / 'b1').exists() and files_under(local_root({})) == []
    assert not any(path.name.startswith('evil') for path in tmp_path.rglob('*'))


@pytest.mark.parametrize('folder', ['../up', 'keys', 'servers', 'C:/abs', '/abs', 'a/../b', 'con', ''])
def test_fetch_refuses_a_bad_unzip_folder(net, capsys, folder):
    runner = 'https://github.com/org/llama/releases/download/b1/llama-bin.zip'
    net.files[runner] = zipped({'llama-server.exe': b'MZ'})
    assert pi_fetch('--url', runner, '--sha256', sha(net.files[runner]), '--unzip-to', folder, '--yes') == 2
    assert net.calls == []


def test_fetch_checks_room_for_the_unzipped_files(net, monkeypatch, capsys):
    runner = 'https://github.com/org/llama/releases/download/b1/llama-bin.zip'
    net.files[runner] = zipped({'llama-server.exe': b'M' * 4096})
    floor = int(fetch.disk_floor_gb() * GB)
    free = iter([floor + len(net.files[runner]), floor + 100])  # room for the zip, not for what it holds
    monkeypatch.setattr(fetch, 'FREE_BYTES', lambda path: next(free))
    assert pi_fetch('--url', runner, '--sha256', sha(net.files[runner]), '--unzip-to', 'b1', '--yes') == 2
    assert 'diskFloorGb' in capsys.readouterr().out and not (local_root({}) / 'b1').exists()


def test_limits_file_is_shipped_and_read():
    data = json.loads(fetch.LIMITS_FILE.read_text(encoding='utf-8'))
    assert data['schema'] == 1 and fetch.disk_floor_gb() == data['diskFloorGb'] > 0


@pytest.mark.parametrize('text', [None, '{not json', '{"schema": 1}', '{"schema": 2, "diskFloorGb": 20}',
                                  '{"schema": 1, "diskFloorGb": -1}', '{"schema": 1, "diskFloorGb": true}',
                                  '{"schema": 1, "diskFloorGb": "20"}', '[]'])
def test_fetch_refuses_without_a_usable_disk_floor(net, tmp_path, monkeypatch, capsys, text):
    limits = tmp_path / 'local-limits.json'
    if text is not None:
        limits.write_text(text, encoding='utf-8')
    monkeypatch.setattr(fetch, 'LIMITS_FILE', limits)
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 2
    assert 'diskFloorGb' in capsys.readouterr().out and net.opened() == []
