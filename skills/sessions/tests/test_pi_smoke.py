"""pi smoke (j299 T10): one chat request, one add_numbers tool call; local loopback only; never spawns."""
import argparse
import json
import subprocess
import urllib.error
from dataclasses import replace

import pytest

import sessions_pi_server
import sessions_pi_smoke as smoke
from sessions_base import Refusal
import sessions_pi_server_os as server_os
from sessions_pi_onboard import add_onboard_verbs, run_onboard
from sessions_pi_local import LocalProvider, provider_checksum
from sessions_pi_local_fit import local_limit
from sessions_pi_models import track_record
from sessions_pi_state import ModelEntry, Models, read_ledger, save_models, state_dir

STATE_ENV: dict[str, str] = {}


def _provider(base_url: str) -> LocalProvider:
    provider = LocalProvider(name='sinter-local', mode='always-on', base_url=base_url, alias='model-a', key_file='keys/sinter-local',
                             start=(), health_seconds=120, stop_grace_seconds=10, vram_gb=None, ram_gb=None,
                             vram_measurable=False, private_ok=False, checksum='',
                             keyless=base_url.startswith('http://127.'))
    return replace(provider, checksum=provider_checksum(provider))


def _entry(model: str) -> ModelEntry:
    return ModelEntry('smoke-model', model, 'off', ('mechanical',), 1, (), '')


def _save(model: str, local: dict[str, LocalProvider]) -> None:
    save_models(state_dir(STATE_ENV), Models({'smoke-model': _entry(model)}, {}, local))


def _local(base_url: str = 'http://127.0.0.1:8080/v1') -> None:
    _save('sinter-local/model-a', {'sinter-local': _provider(base_url)})


def _answer(calls: list[dict] | None, text: str = '') -> tuple[int, bytes]:
    message: dict = {'role': 'assistant', 'content': text}
    if calls is not None:
        message['tool_calls'] = [{'id': 'c1', 'type': 'function', 'function': {'name': call['name'],
                                                                              'arguments': json.dumps(call['args'])}}
                                 for call in calls]
    return 200, json.dumps({'choices': [{'message': message}]}).encode()


def _poster(reply, seen: list):
    def post(url, key, body, timeout, most=None):
        seen.append((url, key, json.loads(body), timeout))
        assert most == timeout  # the smoke deadline is the one asked for, loopback only
        return reply
    return post


def test_smoke_pass():
    _local()
    seen: list = []
    result = smoke.smoke(STATE_ENV, 'smoke-model', _poster(_answer([{'name': 'add_numbers', 'args': {'a': 17, 'b': 25}}]), seen))
    assert result.passed
    (url, key, body, timeout), = seen
    assert url == 'http://127.0.0.1:8080/v1/chat/completions' and key is None
    assert timeout == local_limit('smokeSeconds') and body['max_tokens'] == local_limit('smokeMaxTokens')
    assert body['model'] == 'model-a' and body['tools'][0]['function']['name'] == 'add_numbers'
    assert '17' in body['messages'][0]['content'] and '25' in body['messages'][0]['content']
    line = read_ledger(state_dir(STATE_ENV))[-1]
    assert line['kind'] == 'smoke' and line['model'] == 'smoke-model' and line['passed'] is True and line['at']


def test_smoke_fail_text_answer():
    _local()
    result = smoke.smoke(STATE_ENV, 'smoke-model', _poster(_answer(None, 'It is 42.'), []))
    assert not result.passed and result.detail
    assert read_ledger(state_dir(STATE_ENV))[-1]['passed'] is False


def test_smoke_fail_wrong_args():
    _local()
    for calls in ([{'name': 'add_numbers', 'args': {'a': 17, 'b': 24}}],
                  [{'name': 'add_numbers', 'args': {'a': '17', 'b': 25}}],
                  [{'name': 'other', 'args': {'a': 17, 'b': 25}}],
                  [{'name': 'add_numbers', 'args': {'a': 17, 'b': 25}}] * 2):
        assert not smoke.smoke(STATE_ENV, 'smoke-model', _poster(_answer(calls), [])).passed


def test_smoke_refused_api_provider():
    _save('openai/gpt-x', {})
    seen: list = []
    with pytest.raises(Refusal):
        smoke.smoke(STATE_ENV, 'smoke-model', _poster(_answer(None), seen))
    assert seen == []


def test_smoke_refused_company_endpoint():
    _local('https://models.example.invalid/v1')
    seen: list = []
    with pytest.raises(Refusal):
        smoke.smoke(STATE_ENV, 'smoke-model', _poster(_answer(None), seen))
    assert seen == []


def test_smoke_down_never_spawns(monkeypatch):
    _local()

    def spawn(*args, **kwargs):
        raise AssertionError('spawned')
    monkeypatch.setattr(sessions_pi_server, 'SPAWN', spawn)

    monkeypatch.setattr(subprocess, 'Popen', spawn)

    def down(url, key, body, timeout, most=None):
        raise ConnectionRefusedError('refused')
    with pytest.raises(Refusal, match='pi local start'):
        smoke.smoke(STATE_ENV, 'smoke-model', down)
    assert not any(line.get('kind') == 'smoke' for line in read_ledger(state_dir(STATE_ENV)))


def test_smoke_connect_error_in_urlerror_is_down():
    _local()

    def down(url, key, body, timeout, most=None):
        raise urllib.error.URLError(ConnectionRefusedError('refused'))
    with pytest.raises(Refusal, match='pi local start'):
        smoke.smoke(STATE_ENV, 'smoke-model', down)


@pytest.mark.parametrize('error', [TimeoutError('late'), urllib.error.URLError(TimeoutError('late'))])
def test_smoke_deadline_is_a_fail_with_a_ledger_line(error):
    _local()

    def slow(url, key, body, timeout, most=None):
        raise error
    result = smoke.smoke(STATE_ENV, 'smoke-model', slow)
    assert not result.passed and 'no answer within' in result.detail and 'pi local start' not in result.detail
    line = read_ledger(state_dir(STATE_ENV))[-1]
    assert line['kind'] == 'smoke' and line['passed'] is False


def test_smoke_server_error_message_shown_bounded_and_clean():
    _local()
    body = json.dumps({'error': {'message': 'tools need --jinja\x1b[31m' + 'x' * 500}}).encode()
    result = smoke.smoke(STATE_ENV, 'smoke-model', _poster((500, body), []))
    assert not result.passed and 'HTTP 500: tools need --jinja' in result.detail
    assert '\x1b' not in result.detail and len(result.detail) < 200


def test_smoke_line_ignored_by_track_record():
    _local()
    smoke.smoke(STATE_ENV, 'smoke-model', _poster(_answer([{'name': 'add_numbers', 'args': {'a': 17, 'b': 25}}]), []))
    lines = read_ledger(state_dir(STATE_ENV))
    assert any(line['kind'] == 'smoke' for line in lines)
    assert not track_record(lines)
    verdict_shaped = {'kind': 'smoke', 'model': 'smoke-model', 'tier': 'mechanical', 'verdict': 'accepted', 'run': 'j1-1'}
    assert not track_record([verdict_shaped])  # the kind alone keeps it out
    assert track_record([{**verdict_shaped, 'kind': 'verdict'}])  # control: the same line as a verdict counts


def test_smoke_provider_name_accepted_when_one_entry_uses_it():
    _local()
    seen: list = []
    smoke.smoke(STATE_ENV, 'sinter-local', _poster(_answer(None), seen))
    assert len(seen) == 1 and read_ledger(state_dir(STATE_ENV))[-1]['model'] == 'smoke-model'
    with pytest.raises(Refusal, match='smoke-model'):  # the refusal lists the local entry names
        smoke.smoke(STATE_ENV, 'nothing', _poster(_answer(None), []))


def test_run_smoke_through_the_seam_and_parser(monkeypatch, capsys):
    _local()
    calls = []

    def fake(url, key, body, timeout, most=None):
        calls.append(url)
        return _answer([{'name': 'add_numbers', 'args': {'a': 17, 'b': 25}}])
    monkeypatch.setattr(server_os, 'HTTP_POST', fake)
    verbs = argparse.ArgumentParser().add_subparsers(dest='pi_verb')
    add_onboard_verbs(verbs)
    args = argparse.Namespace(pi_verb='smoke', name='smoke-model')
    assert verbs.choices['smoke'].parse_args(['smoke-model']).name == 'smoke-model'
    assert run_onboard(None, STATE_ENV, None, None, args) == 0 and len(calls) == 1
    assert 'PASS' in capsys.readouterr().out
    monkeypatch.setattr(server_os, 'HTTP_POST', lambda *a, **k: _answer(None, 'text'))
    assert run_onboard(None, STATE_ENV, None, None, args) == 1
    assert 'FAIL' in capsys.readouterr().out


class _FakeOpener:
    def __init__(self):
        self.timeouts = []

    def open(self, request, timeout):
        self.timeouts.append(timeout)
        raise TimeoutError('stop')


@pytest.mark.parametrize(('asked', 'most', 'used'), [(100.0, None, server_os.PROBE_SECONDS), (100.0, 120.0, 100.0),
                                                      (500.0, 120.0, 120.0)])
def test_http_post_deadline_clamp(monkeypatch, asked, most, used):
    opener = _FakeOpener()
    monkeypatch.setattr(server_os, 'CLOCK', lambda: 0.0)
    monkeypatch.setattr(server_os, '_opener', lambda deadline=None: opener)
    extra = {} if most is None else {'most': most}
    with pytest.raises(TimeoutError):
        server_os.http_post('http://127.0.0.1:1/', None, b'{}', asked, **extra)
    assert opener.timeouts == [used]


def test_http_post_longer_deadline_loopback_only_and_get_stays_clamped(monkeypatch):
    opener = _FakeOpener()
    monkeypatch.setattr(server_os, 'CLOCK', lambda: 0.0)
    monkeypatch.setattr(server_os, '_opener', lambda deadline=None: opener)
    for refused in ('http://192.0.2.1/', 'http://localhost:1/', 'http://127.0.0.1.nip.io/'):  # names: never loopback
        with pytest.raises(ValueError):
            server_os.http_post(refused, None, b'{}', 100.0, most=120.0)
    assert opener.timeouts == []
    with pytest.raises(TimeoutError):  # ::1 literal: the longer deadline stands
        server_os.http_post('http://[::1]:1/', None, b'{}', 100.0, most=120.0)
    with pytest.raises(TimeoutError):
        server_os.http_get('http://127.0.0.1:1/', None, 100.0)
    assert opener.timeouts == [100.0, server_os.PROBE_SECONDS]
