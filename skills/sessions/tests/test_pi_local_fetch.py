"""sessions_pi_local_fetch (j272 Task 5, rulings T5-a, T5-b): pi local fetch, one file per call: busy first, https
only, size shown and a yes, the disk floor from pi/local-limits.json, resume by HTTP Range re-hashed whole, sha256
checked (a mismatch deletes), zip-slip refused, --to for model files only. A fake network and disk (the URL_SIZE,
URL_OPEN and FREE_BYTES seams); temp roots only. Never a real download."""
import hashlib
import http.client
import io
import json
import os
import ssl
import sys
import threading
import urllib.error
import urllib.request
import zipfile
import zlib
from pathlib import Path

import pytest

import sessions
import sessions_busy
import sessions_pi_local_fetch as fetch
import sessions_pi_local_fit
from helpers import NOW
from sessions_base import Refusal, process_creation_time
from sessions_land_state import pid_view
from sessions_pi_local import local_root

pytestmark = pytest.mark.usefixtures('pi_confined')  # j299 M9: writes, deletes and renames inside tmp_path only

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
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: [(24.0, 0.0)])  # j299 T6: model files memory-checked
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
    assert fetch.drive_root('D') == Path('D:/')  # the seam's own value: conftest points DRIVE_ROOT at tmp (M9)
    assert fetch.to_folder('D:') == fetch.DRIVE_ROOT('D') / 'sinter-models'
    assert fetch.to_folder('d:\\') == fetch.DRIVE_ROOT('d') / 'sinter-models'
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


@pytest.mark.parametrize('folder', ['../up', 'keys', 'servers', 'templates', 'C:/abs', '/abs', 'a/../b', 'con', ''])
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
    """j374 D1: one shared reader of pi/local-limits.json (sessions_pi_local_fit) gives fetch its diskFloorGb."""
    assert not hasattr(fetch, 'LIMITS_FILE')
    data = json.loads(sessions_pi_local_fit.LIMITS_FILE.read_text(encoding='utf-8'))
    assert data['schema'] == 1 and fetch.disk_floor_gb() == data['diskFloorGb'] > 0


@pytest.mark.parametrize('text', [None, '{not json', '{"schema": 1}', '{"schema": 2, "diskFloorGb": 20}',
                                  '{"schema": 1, "diskFloorGb": -1}', '{"schema": 1, "diskFloorGb": true}',
                                  '{"schema": 1, "diskFloorGb": "20"}', '[]'])
def test_fetch_refuses_without_a_usable_disk_floor(net, tmp_path, monkeypatch, capsys, text):
    limits = tmp_path / 'local-limits.json'
    if text is not None:
        limits.write_text(text, encoding='utf-8')
    monkeypatch.setattr(sessions_pi_local_fit, 'LIMITS_FILE', limits)
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 2
    assert 'diskFloorGb' in capsys.readouterr().out and net.opened() == []


# -- fix round 1: network failures (I3), the real HTTP helpers, the https-only redirect -------------------------------

RUNNER_URL = 'https://github.com/org/llama/releases/download/b1/llama-bin.zip'


def test_redirect_to_http_is_refused():
    """T5-b: https only, redirects too: the redirect handler refuses any other scheme, follows https."""
    handler, request = fetch._HttpsOnly(), urllib.request.Request('https://a.example/f.gguf')
    for target in ('http://b.example/f.gguf', 'ftp://b.example/f.gguf'):
        with pytest.raises(urllib.error.URLError, match='not https'):
            handler.redirect_request(request, None, 302, 'Found', {}, target)
    assert handler.redirect_request(request, None, 302, 'Found', {}, 'https://b.example/f.gguf').full_url == \
        'https://b.example/f.gguf'


class Answer:
    """A response as urllib's opener returns it: status, headers, body, a context manager."""

    def __init__(self, status, headers=None, body=b''):
        self.status, self.headers, self.body = status, dict(headers or {}), io.BytesIO(body)

    def read(self, size=-1):
        return self.body.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *failure):
        return False


@pytest.fixture
def web(monkeypatch):
    """urllib's build_opener replaced: each open takes the next answer (an Answer, or an exception it raises)."""
    rig = {'answers': [], 'requests': [], 'handlers': []}

    class Opener:
        def open(self, request, timeout):
            rig['requests'].append(request)
            answer = rig['answers'].pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return answer

    def build(*handlers):
        rig['handlers'].append(handlers)
        return Opener()

    monkeypatch.setattr(urllib.request, 'build_opener', build)
    return rig


def http_error(code, reason='Refused'):
    return urllib.error.HTTPError(MODEL_URL, code, reason, {}, None)


def test_url_size_reads_head_through_the_https_only_opener(web):
    web['answers'] = [Answer(200, {'Content-Length': '1024'})]
    assert fetch._url_size(MODEL_URL) == 1024
    assert web['handlers'] == [(fetch._HttpsOnly,)] and web['requests'][0].get_method() == 'HEAD'


@pytest.mark.parametrize('head', [http_error(405, 'Method Not Allowed'), Answer(200, {}),
                                  Answer(200, {'Content-Length': '\u00b2'}), Answer(200, {'Content-Length': '-1'})])
def test_url_size_falls_back_to_a_one_byte_range(web, head):
    """I3, M8: HEAD refused, lengthless or with no plain number -> one GET of byte 0, the size from Content-Range."""
    web['answers'] = [head, Answer(206, {'Content-Range': 'bytes 0-0/4096'}, b'G')]
    assert fetch._url_size(MODEL_URL) == 4096
    assert web['requests'][1].get_method() == 'GET' and web['requests'][1].get_header('Range') == 'bytes=0-0'


@pytest.mark.parametrize('answer, size', [(Answer(200, {'Content-Length': '4096'}), 4096),
                                          (Answer(206, {'Content-Range': 'bytes 0-0/*'}), None),
                                          (Answer(206, {'Content-Range': 'bytes 0-0/\u00b2'}), None),
                                          (Answer(200, {}), None)])
def test_url_size_range_answers(web, answer, size):
    """Range ignored (200): its Content-Length; unknown total or no number: None (the fetch refuses NO_SIZE)."""
    web['answers'] = [Answer(200, {}), answer]
    assert fetch._url_size(MODEL_URL) == size


def test_url_size_never_falls_back_on_a_refused_redirect(web):
    web['answers'] = [urllib.error.URLError(fetch.REDIRECT_NOT_HTTPS)]
    with pytest.raises(urllib.error.URLError):
        fetch._url_size(MODEL_URL)
    assert len(web['requests']) == 1


@pytest.mark.parametrize('answer, start', [(Answer(206, {'Content-Range': 'bytes 512-1023/1024'}), 512),
                                           (Answer(200, {'Content-Length': '1024'}), 0),
                                           (Answer(206, {}), 0),
                                           (Answer(206, {'Content-Range': 'bytes \u0665\u0661\u0662-1023/1024'}), 0)])
def test_url_open_reads_where_the_body_starts(web, answer, start):
    web['answers'] = [answer]
    status, found, chunks = fetch._url_open(MODEL_URL, 512)
    assert (status, found) == (answer.status, start)
    assert web['requests'][0].get_header('Range') == 'bytes=512-' and web['handlers'] == [(fetch._HttpsOnly,)]
    assert b''.join(chunks) == b''


NETWORK_FAILURES = [http_error(404, 'Not Found'), urllib.error.URLError(fetch.REDIRECT_NOT_HTTPS),
                    urllib.error.URLError('no host'), TimeoutError('timed out'), ssl.SSLError('certificate failed'),
                    ConnectionResetError('reset'), http.client.RemoteDisconnected('closed'), ValueError('bad URL')]


@pytest.mark.parametrize('failure', NETWORK_FAILURES)
def test_fetch_size_failure_is_a_one_line_refusal(net, monkeypatch, capsys, failure):
    """I3: every network failure reading the size refuses with one line (exit 2), never a traceback; .part kept."""
    models_dir().mkdir(parents=True)
    part = models_dir() / 'Model-Q4.gguf.part'
    part.write_bytes(MODEL[:512])

    def failing(url):
        raise failure

    monkeypatch.setattr(fetch, 'URL_SIZE', failing)
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 2
    out = capsys.readouterr().out
    assert len(out.strip().splitlines()) == 1 and 'Model-Q4.gguf' in out
    assert ('not https' in out) == (failure is NETWORK_FAILURES[1])
    assert part.read_bytes() == MODEL[:512]


@pytest.mark.parametrize('failure', NETWORK_FAILURES)
def test_fetch_open_failure_is_a_one_line_refusal(net, monkeypatch, capsys, failure):
    """I3: the same for the download request itself: one line, exit 2, the .part kept for the next resume."""
    net.fail_at = 512
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 2
    capsys.readouterr()

    def failing(url, offset):
        raise failure

    monkeypatch.setattr(fetch, 'URL_OPEN', failing)
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 2
    out = capsys.readouterr().out
    assert len(out.strip().splitlines()) == 1 and 'Model-Q4.gguf' in out
    assert ('not https' in out) == (failure is NETWORK_FAILURES[1])
    assert (models_dir() / 'Model-Q4.gguf.part').stat().st_size == 512


def test_fetch_stream_failure_of_http_is_stopped(net, monkeypatch, capsys):
    """I3: an http.client failure while reading the body (a short read) stops the download, .part kept."""
    def open_short(url, offset):
        def chunks():
            yield MODEL[:64]
            raise http.client.IncompleteRead(b'', 10)
        return 200, 0, chunks()

    monkeypatch.setattr(fetch, 'URL_OPEN', open_short)
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 2
    assert 'run the same' in capsys.readouterr().out
    assert (models_dir() / 'Model-Q4.gguf.part').stat().st_size == 64


def test_fetch_of_a_file_another_fetch_holds_is_a_wait(net, capsys):
    """M3, plan: every wait exits 75: another pi local fetch of the same file holds its lock."""
    lock = local_root({}) / 'downloads' / 'Model-Q4.gguf.lock'
    lock.parent.mkdir(parents=True)
    done = threading.Event()
    parked = threading.Thread(target=done.wait, args=(10,))  # a live thread of this process, not the caller
    parked.start()
    try:
        lock.write_text(json.dumps({'pid': os.getpid(), 'start': process_creation_time(os.getpid()),
                                    'view': pid_view(), 'thread': parked.ident, 'time': 'now'}), encoding='utf-8')
        assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == sessions_busy.MACHINE_BUSY
    finally:
        done.set()
        parked.join()
    assert 'Another pi local fetch' in capsys.readouterr().out and net.calls == []


# -- fix round 1: unzip (M4, M6), names (M5), --to (M6, M7) ------------------------------------------------------------


@pytest.mark.parametrize('failure', [OSError('disk full'), RuntimeError('encrypted'),
                                     NotImplementedError('compression method'), ValueError('NUL in a name'),
                                     zlib.error('bad stream'), EOFError('ended early')])
def test_unzip_failure_leaves_no_half_runner(net, monkeypatch, capsys, failure):
    """M4: a failure mid-unzip leaves neither a part-filled runner folder nor its temp folder; one line, exit 2."""
    net.files[RUNNER_URL] = zipped({'llama-server.exe': b'MZ', 'lib/ggml.dll': b'DLL'})
    real, copied = fetch.shutil.copyfileobj, []

    def copy(source, sink, size):
        if copied:
            raise failure
        copied.append(1)
        real(source, sink, size)

    monkeypatch.setattr(fetch.shutil, 'copyfileobj', copy)
    assert pi_fetch('--url', RUNNER_URL, '--sha256', sha(net.files[RUNNER_URL]), '--unzip-to', 'b1', '--yes') == 2
    assert len(capsys.readouterr().out.strip().splitlines()) == 1
    assert [path.name for path in local_root({}).iterdir() if path.name not in ('downloads',)] == []


def test_unzip_without_room_keeps_the_zip_for_the_next_call(net, monkeypatch, capsys):
    """M4: no room to unzip keeps the verified zip and says so; the next call unzips it without fetching again."""
    net.files[RUNNER_URL] = zipped({'llama-server.exe': b'M' * 4096})
    floor = int(fetch.disk_floor_gb() * GB)
    free = iter([floor + len(net.files[RUNNER_URL]), floor + 100])
    monkeypatch.setattr(fetch, 'FREE_BYTES', lambda path: next(free))
    assert pi_fetch('--url', RUNNER_URL, '--sha256', sha(net.files[RUNNER_URL]), '--unzip-to', 'b1', '--yes') == 2
    out = capsys.readouterr().out
    assert 'diskFloorGb' in out and 'stays' in out
    assert files_under(local_root({})) == ['downloads/llama-bin.zip']
    monkeypatch.setattr(fetch, 'FREE_BYTES', lambda path: 100 * GB)
    assert pi_fetch('--url', RUNNER_URL, '--sha256', sha(net.files[RUNNER_URL]), '--unzip-to', 'b1', '--yes') == 0
    assert files_under(local_root({})) == ['b1/llama-server.exe'] and len(net.opened()) == 1


def test_unzip_refuses_a_folder_that_holds_files(net, capsys):
    """M6: each runner build its own folder: an existing folder with files is never unzipped over (before fetching)."""
    net.files[RUNNER_URL] = zipped({'llama-server.exe': b'MZ'})
    folder = local_root({}) / 'b1'
    folder.mkdir(parents=True)
    (folder / 'llama-server.exe').write_bytes(b'approved')
    assert pi_fetch('--url', RUNNER_URL, '--sha256', sha(net.files[RUNNER_URL]), '--unzip-to', 'b1', '--yes') == 2
    assert 'b1' in capsys.readouterr().out and net.calls == []
    assert (folder / 'llama-server.exe').read_bytes() == b'approved'


def test_unzip_into_an_empty_folder(net):
    net.files[RUNNER_URL] = zipped({'llama-server.exe': b'MZ'})
    (local_root({}) / 'b1').mkdir(parents=True)
    assert pi_fetch('--url', RUNNER_URL, '--sha256', sha(net.files[RUNNER_URL]), '--unzip-to', 'b1', '--yes') == 0
    assert files_under(local_root({})) == ['b1/llama-server.exe']


@pytest.mark.parametrize('folder', ['keys.', 'Servers.', 'b1.', 'models..', 'logs/x'])
def test_fetch_refuses_a_reserved_folder_with_a_trailing_dot(net, folder):
    """M5: Windows drops a trailing dot: `keys.` would be <localRoot>/keys."""
    net.files[RUNNER_URL] = zipped({'llama-server.exe': b'MZ'})
    assert pi_fetch('--url', RUNNER_URL, '--sha256', sha(net.files[RUNNER_URL]), '--unzip-to', folder, '--yes') == 2
    assert net.calls == []


def test_fetch_refuses_a_file_name_with_a_trailing_dot(net):
    url = 'https://models.example.com/org/Model-Q4.gguf.'
    net.files[url] = MODEL
    assert pi_fetch('--url', url, '--sha256', sha(MODEL), '--yes') == 2
    assert net.calls == []


@pytest.mark.parametrize('name', ['run.exe', 'run.bat', 'run.ps1', 'notes.lnk', 'Model-Q4'])
def test_fetch_to_takes_model_files_only(net, tmp_path, capsys, name):
    """M6: --to places model files only (.gguf, .safetensors, .bin): no program lands in a folder of a session's
    choosing."""
    url = f'https://models.example.com/org/{name}'
    net.files[url] = MODEL
    disk = tmp_path / 'data-disk'
    disk.mkdir()
    assert pi_fetch('--url', url, '--sha256', sha(MODEL), '--to', str(disk), '--yes') == 2
    assert '--to' in capsys.readouterr().out and net.calls == [] and files_under(disk) == []


def test_fetch_to_a_drive_is_windows_only():
    """M7: `D:` is a drive on Windows only; elsewhere it is a relative folder: refused."""
    with pytest.raises(Refusal):
        fetch.to_folder('D:', platform='linux')
    assert fetch.to_folder('D:', platform='win32') == fetch.DRIVE_ROOT('D') / 'sinter-models'


def test_fetch_on_a_missing_drive_refuses(net, monkeypatch, capsys):
    """M7: the free space of a drive that is not there: a one-line refusal, never a traceback."""
    def missing(path):
        raise FileNotFoundError(2, 'The system cannot find the path specified', str(path))

    monkeypatch.setattr(fetch, 'FREE_BYTES', missing)
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 2
    assert len(capsys.readouterr().out.strip().splitlines()) == 1 and net.opened() == []


# -- final fix pass (j352: ledger T5-N1, T5-N2) -----------------------------------------------------------------------


def test_unzip_stopped_by_a_local_error_keeps_the_zip(net, monkeypatch, capsys):
    """Ledger T5-N1: an OSError mid-unzip (disk full) is local, the zip whole: it stays for the next call, which
    unzips it without fetching again."""
    net.files[RUNNER_URL] = zipped({'llama-server.exe': b'MZ', 'lib/ggml.dll': b'DLL'})
    real = fetch.shutil.copyfileobj

    def full(source, sink, size):
        raise OSError(28, 'No space left on device')

    monkeypatch.setattr(fetch.shutil, 'copyfileobj', full)
    assert pi_fetch('--url', RUNNER_URL, '--sha256', sha(net.files[RUNNER_URL]), '--unzip-to', 'b1', '--yes') == 2
    out = capsys.readouterr().out
    assert 'stays' in out and len(out.strip().splitlines()) == 1
    assert files_under(local_root({})) == ['downloads/llama-bin.zip']
    monkeypatch.setattr(fetch.shutil, 'copyfileobj', real)
    assert pi_fetch('--url', RUNNER_URL, '--sha256', sha(net.files[RUNNER_URL]), '--unzip-to', 'b1', '--yes') == 0
    assert files_under(local_root({})) == ['b1/lib/ggml.dll', 'b1/llama-server.exe'] and len(net.opened()) == 1


def test_fetch_stream_value_error_keeps_the_part(net, monkeypatch, capsys):
    """Ledger T5-N2: a ValueError from the body read (a closed file) is a stopped download with its .part kept for
    the resume; only a body longer than announced is TOO_LONG."""
    def open_broken(url, offset):
        def chunks():
            yield MODEL[:64]
            raise ValueError('read of closed file')
        return 200, 0, chunks()

    monkeypatch.setattr(fetch, 'URL_OPEN', open_broken)
    assert pi_fetch('--url', MODEL_URL, '--sha256', sha(MODEL), '--yes') == 2
    out = capsys.readouterr().out
    assert 'run the same' in out and 'more than' not in out
    assert (models_dir() / 'Model-Q4.gguf.part').stat().st_size == 64
