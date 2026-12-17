"""pi scan (j299 T4): readers, loopback probes, no key or auth.json leaves, scan.json."""
import importlib.util
import io
import json
import re
import socket
import sys
import urllib.request
from dataclasses import replace
from datetime import datetime, timezone

import pytest

import sessions_busy
import sessions_pi_local
import sessions_pi_local_estimate as estimate
import sessions_pi_models
import sessions_pi_scan as scan
import sessions_pi_server
import sessions_pi_server_os as server_os
from sessions_pi_local import LocalProvider, provider_checksum
from sessions_pi_state import Models, save_models

NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)


@pytest.fixture
def quiet(monkeypatch):
    """Every reader answers nothing; a test sets the one it proves."""
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: None)
    monkeypatch.setattr(estimate, 'CAPACITY', lambda: None)
    monkeypatch.setattr(estimate, 'DISKS', lambda: None)
    monkeypatch.setattr(scan, 'PI_COMMAND', lambda: None)
    monkeypatch.setattr(sessions_pi_server, 'HTTP_GET', lambda url, key, timeout: (_ for _ in ()).throw(OSError('none')))
    monkeypatch.setattr(scan, '_identities', lambda env: [])


def test_scan_reads_agent_dir_seam(tmp_path):
    assert str(sessions_pi_local.PI_AGENT_DIR).startswith(str(tmp_path))


def test_http_post_seam_refused_in_tests():
    with pytest.raises(AssertionError, match='sessions_pi_server_os.HTTP_POST'):
        server_os.HTTP_POST('http://127.0.0.1:1/', None, b'{}', 1.0)


def test_scan_each_reader_unknown(quiet, monkeypatch):
    def broken():
        raise OSError('gone')
    monkeypatch.setattr(scan, '_servers', lambda ports: broken())
    monkeypatch.setattr(scan, '_pi', lambda unknown: broken())
    data = scan.scan({}, NOW)
    for field in ('gpu', 'ram', 'disks', 'pi', 'servers'):
        assert data[field] is None and field in data['unknown'], field


def test_no_proxy_with_env_proxy(monkeypatch):
    monkeypatch.setenv('HTTP_PROXY', 'http://proxy.invalid:9')

    def proxied(opener):  # ProxyHandler({}) opens nothing, so the opener never registers it
        return [h.proxies for h in opener.handlers if isinstance(h, urllib.request.ProxyHandler) and h.proxies]
    assert proxied(urllib.request.build_opener())  # a default opener takes the env proxy
    assert proxied(server_os._opener()) == []


def test_redirect_refused():
    assert server_os._NoRedirect().redirect_request(None, None, 302, 'Found', {}, 'http://elsewhere/') is None
    assert not any(type(h) is urllib.request.HTTPRedirectHandler for h in server_os._opener().handlers)


class _FakeSocket:
    """The server end of one connection: answers `reply`, at most `per_read` bytes per receive; each send or receive
    moves the fake clock by `step`. No real socket."""

    def __init__(self, clock, reply, step, per_read):
        self.clock, self.reply, self.step, self.per_read = clock, reply, step, per_read
        self.at, self.sent, self.closed, self.io_refs = 0, b'', False, 0

    def settimeout(self, seconds):
        pass

    def setsockopt(self, *args):
        pass

    def sendall(self, data):
        self.clock[0] += self.step
        self.sent += bytes(data)

    def recv_into(self, buffer, nbytes=0):
        self.clock[0] += self.step
        part = self.reply[self.at:self.at + min(len(buffer), self.per_read)]
        buffer[:len(part)] = part
        self.at += len(part)
        return len(part)

    def makefile(self, mode='rb', *args, **kwargs):
        self.io_refs += 1
        return io.BufferedReader(socket.SocketIO(self, 'rb'))

    def _decref_socketios(self):
        self.io_refs -= 1

    def close(self):
        self.closed = True


def _serve(monkeypatch, reply, step=0.0, per_read=1 << 16, connect_step=0.0):
    """Every connect gets a _FakeSocket; the clock seam reads the fake clock. socket.create_connection too: no real
    connect whichever path asks."""
    clock, sockets = [0.0], []

    def connect(address, timeout=None, source_address=None, *args, **kwargs):
        clock[0] += connect_step
        sockets.append(_FakeSocket(clock, reply, step, per_read))
        return sockets[-1]
    monkeypatch.setattr(server_os, 'CONNECT', connect)
    monkeypatch.setattr(socket, 'create_connection', connect)
    monkeypatch.setattr(server_os, 'CLOCK', lambda: clock[0])
    return sockets


def _call(method, timeout, location='http://127.0.0.1:9/x'):
    if method == 'GET':
        return server_os.http_get(location, None, timeout)
    return server_os.http_post(location, None, b'{}', timeout)


HEADERS = b'HTTP/1.0 200 OK\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n'


def test_total_deadline_covers_headers(monkeypatch):
    for method in ('GET', 'POST'):  # one byte per 0.5 s: the 2 s total ends inside the header block
        sockets = _serve(monkeypatch, HEADERS + b'{}', step=0.5, per_read=1)
        with pytest.raises(OSError, match='deadline'):
            _call(method, 60.0)
        assert len(sockets) == 1 and 0 < sockets[0].at < len(HEADERS), method


def test_get_and_post_total_deadline(monkeypatch):
    for method in ('GET', 'POST'):
        for connect, sent in ((0.0, True), (2.0, False)):  # a dribbled body, a slow connect: one 2 s total covers both
            sockets = _serve(monkeypatch, b'HTTP/1.0 200 OK\r\n\r\n' + b'x' * 100_000, step=0.5, per_read=4096,
                             connect_step=connect)
            with pytest.raises(OSError, match='deadline'):
                _call(method, 60.0)
            assert (len(sockets), bool(sockets[0].sent)) == (1, sent), (method, connect)
            assert sockets[0].at < 100_000, (method, connect)


def test_read_cap(monkeypatch):
    for status in (b'200 OK', b'401 Unauthorized'):
        _serve(monkeypatch, b'HTTP/1.0 ' + status + b'\r\n\r\n' + b'x' * (server_os.BODY_MOST + 10))
        assert _call('GET', 1.0) == (int(status[:3]), b'x' * server_os.BODY_MOST), status


def test_redirect_answer_returned_not_followed(monkeypatch):
    sockets = _serve(monkeypatch, b'HTTP/1.0 302 Found\r\nLocation: http://elsewhere.invalid/x\r\n\r\nmoved')
    assert _call('GET', 1.0) == (302, b'moved')
    assert len(sockets) == 1  # one connection: the Location was never asked


class _DeadSocket:
    """One address's socket: each connect takes `cost` seconds of the fake clock, then fails (dead) or connects."""

    def __init__(self, clock, cost, dead, made):
        self.clock, self.cost, self.dead, self.timeouts, self.closed = clock, cost, dead, [], False
        made.append(self)

    def settimeout(self, seconds):
        self.timeouts.append(seconds)

    def connect(self, where):
        self.clock[0] += self.cost
        if self.dead:
            raise TimeoutError('timed out')

    def close(self):
        self.closed = True


@pytest.mark.parametrize('cost, reached', [(1.5, True), (2.0, False)])
def test_connect_addresses_share_one_deadline(monkeypatch, cost, reached):
    """N2: a dead first address spends its time out of the one deadline; the next gets only what is left, none once
    it passed. No real socket or name lookup."""
    clock, made = [0.0], []
    plan = iter([(cost, True), (0.1, False)])
    fake = type('FakeSocketModule', (), {
        'SOCK_STREAM': socket.SOCK_STREAM,
        'getaddrinfo': staticmethod(lambda host, port, family, kind: [(2, kind, 6, '', ('192.0.2.1', port)),
                                                                     (2, kind, 6, '', ('192.0.2.2', port))]),
        'socket': staticmethod(lambda family, kind, protocol: _DeadSocket(clock, *next(plan), made))})
    monkeypatch.setattr(server_os, 'socket', fake)
    monkeypatch.setattr(server_os, 'CLOCK', lambda: clock[0])
    if reached:
        assert server_os.deadline_connect(('dead.example', 80), 2.0) is made[1]
        assert [each.timeouts for each in made] == [[2.0], [0.5]] and made[0].closed
    else:
        with pytest.raises(TimeoutError, match='deadline'):
            server_os.deadline_connect(('dead.example', 80), 2.0)
        assert len(made) == 1 and made[0].closed


def test_https_handshake_bounded_then_wrapped(monkeypatch):
    """N3: the TLS connection's raw socket gets the time left before the handshake, the given context wraps it with
    the host name, and the result reads by the same deadline. Fake socket and context: no network, no TLS."""
    clock, connected = [0.0], []

    class Raw:
        def __init__(self):
            self.timeouts = []

        def settimeout(self, seconds):
            self.timeouts.append(seconds)

    class Context:
        def __init__(self):
            self.wrapped = []

        def wrap_socket(self, sock, server_hostname):
            self.wrapped.append((sock, server_hostname))
            clock[0] += 0.5
            return Raw()
    raw, context = Raw(), Context()
    monkeypatch.setattr(server_os, 'CLOCK', lambda: clock[0])
    monkeypatch.setattr(server_os, 'CONNECT', lambda address, deadline, source=None: connected.append(
        (address, deadline)) or raw)
    connection = server_os._DeadlineHTTPS('llm.example', 443, deadline=2.0, context=context)
    connection.connect()
    assert connected == [(('llm.example', 443), 2.0)] and raw.timeouts == [2.0]
    assert context.wrapped == [(raw, 'llm.example')] and isinstance(connection.sock, server_os._DeadlineSocket)
    clock[0] = 2.5
    with pytest.raises(TimeoutError, match='deadline'):
        connection.sock.sendall(b'GET / HTTP/1.1\r\n')


def test_own_provider_ports_not_probed(quiet, monkeypatch):
    provider = LocalProvider(name='sinter-local', mode='on-demand', base_url='http://127.0.0.1:8080/v1',
                             alias='model-a', key_file='keys/sinter-local', start=('llama-server', '--port', '8080'),
                             health_seconds=120, stop_grace_seconds=10, vram_gb=20.5, ram_gb=4.0,
                             vram_measurable=True, private_ok=False, checksum='')
    provider = replace(provider, checksum=provider_checksum(provider))
    save_models(scan.state_dir({}), Models({}, {}, {'sinter-local': provider}))
    seen = []
    monkeypatch.setattr(sessions_pi_server, 'HTTP_GET', lambda url, key, timeout: seen.append(url) or (404, b''))
    data = scan.scan({}, NOW)
    assert len(seen) == 3 and not any(':8080/' in url for url in seen)
    assert [row['name'] for row in data['sinter']['local']] == ['sinter-local']
    assert data['sinter']['local'][0]['server'] == {'recorded': False, 'startedBy': None}


def test_probe_urls_loopback_only(quiet, monkeypatch):
    seen = []
    monkeypatch.setattr(sessions_pi_server, 'HTTP_GET', lambda url, key, timeout: seen.append((url, key)) or (404, b''))
    scan.scan({}, NOW)
    assert len(seen) == 4 and all(url.startswith('http://127.0.0.1:') and key is None for url, key in seen)


def _probe(status, body):
    return lambda url, key, timeout: (status, json.dumps(body).encode() if not isinstance(body, bytes) else body)


def test_ollama_tags_keyless():
    found = scan.probe_server(11434, '/api/tags', 'ollama', _probe(200, {'models': [{'name': 'qwen3:8b'}]}))
    assert (found.keyless, found.models, found.recognised) == (True, ['qwen3:8b'], 'ollama')


def test_openai_models_200_keyless_unproven():
    found = scan.probe_server(8080, '/v1/models', 'llamacpp', _probe(200, {'data': [{'id': 'qwen'}]}))
    assert found.keyless is None and found.models == ['qwen'] and found.adoptable


def test_openai_models_401_needs_key():
    found = scan.probe_server(8080, '/v1/models', 'llamacpp', _probe(401, b'no'))
    assert found.keyless is False and found.models == []


def test_unrecognised_answer_listed_not_adoptable():
    found = scan.probe_server(8000, '/v1/models', 'vllm', _probe(200, b'<html>'))
    assert found is not None and found.recognised == scan.UNRECOGNISED and not found.adoptable


def test_model_ids_capped_printable():
    ids = [{'id': f'm{n}'} for n in range(100)] + [{'id': 'bad' + chr(27)}, {'id': 'x' * 201}]
    found = scan.probe_server(8000, '/v1/models', 'vllm', _probe(200, {'data': ids[-2:] + ids[:100]}))
    assert found.models == [f'm{n}' for n in range(64)]


def _pi_models_json(tmp_path, providers):
    folder = sessions_pi_local.PI_AGENT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'models.json').write_text(json.dumps({'providers': providers}), encoding='utf-8')
    return folder


def test_scan_drops_api_key_values(quiet, tmp_path):
    folder = _pi_models_json(tmp_path, {'myllm': {'baseUrl': 'http://u:pw-secret@127.0.0.1:9/v1?k=q-secret',
                                                  'apiKey': 'key-secret', 'headers': {'X': 'hdr-secret'},
                                                  'models': [{'id': 'm1'}]}})
    assert str(folder).startswith(str(tmp_path))
    scan.run_scan({}, NOW, as_json=False)
    text = (sessions_pi_models.Path(scan.state_dir({})) / 'scan.json').read_text(encoding='utf-8')
    assert 'secret' not in text and '"m1"' in text


def test_scan_never_opens_auth_json(quiet, tmp_path):
    folder = _pi_models_json(tmp_path, {})
    (folder / 'auth.json').write_text('{}', encoding='utf-8')
    opened, watching = [], [True]
    sys.addaudithook(lambda event, args: opened.append(str(args[0])) if watching and watching[0] and event == 'open'
                     and args and isinstance(args[0], str) and args[0].endswith('auth.json') else None)
    try:
        scan.scan({}, NOW)
    finally:
        watching[0] = False
    assert opened == []


def _pi_cli(tmp_path, version):
    cli = tmp_path / 'pkg' / 'dist' / 'cli.js'
    cli.parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / 'pkg' / 'package.json').write_text(
        json.dumps({'name': '@earendil-works/pi-coding-agent', **({'version': version} if version else {})}),
        encoding='utf-8')
    return cli


def test_auth_checked_only_for_provider_env(quiet, tmp_path, monkeypatch):
    _pi_models_json(tmp_path, {'myllm': {'models': []}})
    cli = _pi_cli(tmp_path, '1.10.0')
    monkeypatch.setattr(scan, 'PI_COMMAND', lambda: ['node', str(cli)])
    asked = []
    monkeypatch.setattr(sessions_pi_models, 'PI_PROBE', lambda argv: asked.append(argv) or (0, '{"status": "ready"}'))
    data = scan.scan({}, NOW)
    checked = [argv[3] for argv in asked if argv[:2] == ['auth', 'check']]
    assert checked == sorted(sessions_pi_models.PROVIDER_ENV) and data['pi']['found'] is True


def test_openrouter_row_present():
    assert sessions_pi_models.PROVIDER_ENV['openrouter'] == ('OPENROUTER_API_KEY',)


def test_disks_from_fixed_disks(quiet, monkeypatch):
    monkeypatch.setattr(estimate, 'DISKS', lambda: [('C:/', 2048, 1024)])
    assert scan.scan({}, NOW)['disks'] == [{'root': 'C:/', 'totalGib': 2.0, 'freeGib': 1.0}]


def _main_report(monkeypatch, hint):
    """The sample main's own rule (sinter_capacity.report) gives an amd 12 GiB card on 32 GiB RAM."""
    folder = estimate.reader_folder()
    spec = importlib.util.spec_from_file_location('sinter_capacity_for_scan_test', folder / 'sinter_capacity.py')
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)  # a dataclass resolves its module by name
    spec.loader.exec_module(module)
    return module.report(ram=32768, free=16384, unified_hint=hint,
                         gpus=[module.Gpu('amd', total=12288, free=12288)])


def test_memory_class_main_rules(quiet, monkeypatch):
    for hint, kind, gib in ((True, 'unknown', None), (False, 'dedicated', 12.0)):  # APU hint: a BIOS-sized card is no VRAM
        sample = _main_report(monkeypatch, hint)
        assert sample['memory'] == kind
        monkeypatch.setattr(estimate, 'CAPACITY', lambda sample=sample: sample)
        data = scan.scan({}, NOW)
        assert (data['gpu']['memory']['kind'], data['gpu']['memory']['gib']) == (kind, gib), hint
        assert data['ram']['totalGib'] == 32.0


def test_list_models_failure_named(quiet, tmp_path, monkeypatch):
    cli = _pi_cli(tmp_path, '1.10.0')
    monkeypatch.setattr(scan, 'PI_COMMAND', lambda: ['node', str(cli)])
    monkeypatch.setattr(sessions_pi_models, 'PI_PROBE',
                        lambda argv: (3, '') if argv[0] == '-ne' else (0, '{"status": "ready"}'))
    data = scan.scan({}, NOW)
    assert data['pi']['found'] and data['pi']['models'] is None and data['unknown']['pi.models'] == 'list-models exit 3'


def test_package_json_missing_not_said_as_not_on_path(quiet, tmp_path, monkeypatch):
    monkeypatch.setattr(scan, 'PI_COMMAND', lambda: ['node', str(tmp_path / 'elsewhere' / 'cli.js')])
    data = scan.scan({}, NOW)
    assert data['pi']['version'] is None and data['unknown']['pi.version'] == 'no Pi package.json found'
    text = '\n'.join(scan.summary_lines(data))
    assert 'not on PATH' not in text and 'version unknown' in text
    monkeypatch.setattr(scan, 'PI_COMMAND', lambda: None)
    assert 'not on PATH' in '\n'.join(scan.summary_lines(scan.scan({}, NOW)))


def test_unusable_summary_names_the_major(monkeypatch):
    monkeypatch.setattr(scan, 'PI_LEAST', (2, 3, 0))
    data = {'at': 'now', 'platform': 'x', 'pi': {'found': False, 'version': '1.0.0', 'least': '2.3.0'}}
    assert 'needs 2.3.0 or a later 2.x' in '\n'.join(scan.summary_lines(data))


def test_sinter_models_unreadable_probes_nothing(quiet, monkeypatch):
    seen = []
    monkeypatch.setattr(sessions_pi_server, 'HTTP_GET', lambda url, key, timeout: seen.append(url) or (401, b''))
    monkeypatch.setattr(scan, '_sinter_local', lambda env: (_ for _ in ()).throw(OSError('gone')))
    data = scan.scan({}, NOW)
    assert seen == [] and data['servers'] is None and data['unknown']['servers'] == 'own providers unreadable'


def test_identities_of_a_local_provider(tmp_path, monkeypatch):
    provider = LocalProvider(name='sinter-local', mode='on-demand', base_url='http://127.0.0.1:8080/v1',
                             alias='model-a', key_file='keys/sinter-local', start=('llama-server', '--port', '8080'),
                             health_seconds=120, stop_grace_seconds=10, vram_gb=20.5, ram_gb=4.0,
                             vram_measurable=True, private_ok=False, checksum='')
    save_models(scan.state_dir({}), Models({}, {}, {'sinter-local': replace(provider, checksum=provider_checksum(provider))}))
    _pi_models_json(tmp_path, {'sinter-local': {'baseUrl': 'http://127.0.0.1:8080/v1', 'api': 'openai-completions',
                                                'apiKey': 'unused', 'models': [{'id': 'model-a'}]}})
    rows = scan._identities({})
    assert len(rows) == 1 and rows[0]['name'] == 'local:sinter-local' and rows[0]['trust'] == 'open'
    assert re.fullmatch('[0-9a-f]{12}', rows[0]['identity'])


def test_scan_json_written_nothing_found(quiet):
    assert scan.run_scan({}, NOW, as_json=True) == 0
    data = json.loads((scan.state_dir({}) / 'scan.json').read_text(encoding='utf-8'))
    assert data['schema'] == 1 and data['servers'] == [] and data['pi']['found'] is False


def test_pi_package_version_shared_with_runner(tmp_path):
    cli = tmp_path / 'pkg' / 'dist' / 'cli.js'  # package.json beside dist/, not above the 'elsewhere' path
    cli.parent.mkdir(parents=True)
    (tmp_path / 'pkg' / 'package.json').write_text(
        json.dumps({'name': '@earendil-works/pi-coding-agent', 'version': '1.7.2'}), encoding='utf-8')
    assert sessions_pi_models.pi_package_version(cli) == '1.7.2'
    assert sessions_pi_models.pi_package_version(tmp_path / 'elsewhere' / 'x.js') is None


def test_pi_package_without_version_is_none(tmp_path):
    assert sessions_pi_models.pi_package_version(_pi_cli(tmp_path, None)) is None
