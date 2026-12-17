"""Local record amendments (j299 T5): keyless always-on servers (R26), read_key's None and its callers (M3),
setup_from (M2) with its uses list (R19), the fingerprint baseline at adopt, --memory-gb (R27), company endpoint caps
(R21). Temp roots only: HTTP_GET, the card reader and the capacity reader faked; no real server, key or Pi folder."""
import json

import pytest

import sessions
import sessions_busy
import sessions_pi_fingerprint as fingerprint
import sessions_pi_local
import sessions_pi_local_cli as local_cli
import sessions_pi_local_estimate as estimate
import sessions_pi_manifest as manifest
import sessions_pi_run_local as run_local
import sessions_pi_server as server
import sessions_pi_state as pi_state
from helpers import NOW
from sessions_base import Refusal
from sessions_pi_local import key_path, local_data, local_from, read_key, write_key
from sessions_pi_state import ModelEntry, Models, load_models, save_models, state_dir
from test_pi_local_cli import PI_FIELDS, URL, machine, pi_local, pi_models_path, program  # noqa: F401 (fixture)
from test_pi_local_fit import card, files_now, fit_setup  # noqa: F401 (fixture)
from test_pi_server import ENV, KEY, lease, provider

LOOPBACK = 'http://127.0.0.1:11434/v1'
NAME = 'sinter-local'


class Server:
    """A fake always-on server: /models serves `served` (llama.cpp), /props its model path; `keyed`: /props 401
    without a key. Records every (url, key)."""

    def __init__(self, served=('model-b',), keyed=False):
        self.served, self.keyed, self.calls = served, keyed, []

    def __call__(self, url, key, timeout):
        self.calls.append((url, key))
        if url.endswith('/props'):
            return (401, b'{}') if self.keyed and key is None else (200, b'{"model_path": "/m/q.gguf"}')
        if url.endswith('/models'):
            return 200, json.dumps({'data': [{'id': each, 'owned_by': 'llamacpp'} for each in self.served]}).encode()
        return 404, b''


def keyless_args(*extra, base_url=LOOPBACK):
    return ('setup', 'ollama', '--mode', 'always-on', '--alias', 'model-b', '--base-url', base_url, '--keyless', *extra)


def keyless_record():
    p = provider('ollama', mode='always-on', start=(), alias='model-b', base_url=LOOPBACK, keyless=True)
    save_models(state_dir(ENV), Models({}, {}, {'ollama': p}))
    return p


def nothing_written(name):
    return (not (state_dir(ENV) / 'models.json').exists() and not pi_models_path().exists()
            and not key_path(ENV, name).exists())


def setup_namespace(*extra):
    return sessions.build_parser().parse_args(['pi', 'local', 'setup', NAME, '--mode', 'on-demand', '--alias',
                                               'model-a', '--base-url', URL, *extra])


def given_start():
    return [str(program()), '--api-key-file', '{keyFile}', '--port', '9931']


# -- keyless (R26) ----------------------------------------------------------------------------------------------------


def test_keyless_round_trip(monkeypatch, capsys):
    fake = Server()
    monkeypatch.setattr(server, 'HTTP_GET', fake)
    write_key(key_path(ENV, 'ollama'), 'an-earlier-keyed-setup')  # FL-9: its secret goes
    assert pi_local(*keyless_args()) == 0, capsys.readouterr().out
    p = load_models(state_dir(ENV)).local['ollama']
    assert p.keyless and p.mode == 'always-on' and not key_path(ENV, 'ollama').exists()
    assert local_from(local_data({'ollama': p}))['ollama'] == p
    entry = json.loads(pi_models_path().read_text(encoding='utf-8'))['providers']['ollama']
    assert entry['apiKey'] == local_cli.KEYLESS_API_KEY == 'sinter-keyless'
    assert fake.calls and all(key is None for _url, key in fake.calls)


def test_keyless_save_failing_keeps_the_old_key(monkeypatch, capsys):
    """RR-2: the Pi file write fails on a keyless re-setup -> the earlier keyed setup's key file stays (it is
    unlinked only after both records are written)."""
    monkeypatch.setattr(server, 'HTTP_GET', Server())
    write_key(key_path(ENV, 'ollama'), 'an-earlier-keyed-setup')

    def failing(*args, **kwargs):
        raise OSError('disk full')
    monkeypatch.setattr(local_cli, '_write_atomic', failing)
    with pytest.raises(OSError, match='disk full'):
        pi_local(*keyless_args())
    assert key_path(ENV, 'ollama').read_text(encoding='utf-8') == 'an-earlier-keyed-setup'


def test_old_record_loads_defaults():
    data = local_data({NAME: provider()})[NAME]
    assert 'keyless' not in data  # written only when true: a record from before reads the same
    assert local_from({NAME: data})[NAME].keyless is False


@pytest.mark.parametrize('base_url, extra', [('https://llm.example.com/v1', ()),
                                             ('http://192.168.1.5:11434/v1', ('--private-ok',))])
def test_keyless_refused_off_loopback(capsys, base_url, extra):
    assert pi_local(*keyless_args(*extra, base_url=base_url)) == 2  # refused before any probe (HTTP_GET raises)
    assert local_cli.KEYLESS_NOT_LOOPBACK.format(url=base_url) in capsys.readouterr().out
    assert nothing_written('ollama')
    forged = local_data({'ollama': provider('ollama', mode='always-on', start=(), base_url=base_url)})
    forged['ollama']['keyless'] = True
    with pytest.raises(ValueError):
        local_from(forged)


def test_keyless_refused_on_demand(tmp_path, capsys):
    start = tmp_path / 'start.json'
    start.write_text(json.dumps(given_start()), encoding='utf-8')
    assert pi_local('setup', NAME, '--mode', 'on-demand', '--alias', 'model-a', '--base-url', URL, '--start-file',
                    str(start), '--keyless') == 2
    assert local_cli.KEYLESS_ON_DEMAND in capsys.readouterr().out and nothing_written(NAME)
    forged = local_data({NAME: provider()})
    forged[NAME]['keyless'] = True
    with pytest.raises(ValueError):
        local_from(forged)


def test_keyless_but_keyed_refused(monkeypatch, capsys):
    fake = Server(keyed=True)
    monkeypatch.setattr(server, 'HTTP_GET', fake)
    assert pi_local(*keyless_args()) == 2
    assert local_cli.KEYLESS_BUT_KEYED.format(url=LOOPBACK) in capsys.readouterr().out
    assert nothing_written('ollama') and [key for _url, key in fake.calls] == [None]


def test_keyless_health_sends_no_key(tmp_path, monkeypatch):
    p = keyless_record()
    fake = Server()
    monkeypatch.setattr(server, 'HTTP_GET', fake)
    assert run_local._endpoint(ENV, NOW, p, lease(tmp_path)) is None
    assert fake.calls and all(key is None for _url, key in fake.calls)
    fingerprint.at_verify(state_dir(ENV), p, None, fake, NOW)  # a None key goes through as no key
    assert all(key is None for _url, key in fake.calls)


def test_keyless_served_id_still_compared(tmp_path, monkeypatch, capsys):
    p = keyless_record()
    monkeypatch.setattr(server, 'HTTP_GET', Server(served=('model-x', 'model-y')))
    assert run_local._endpoint(ENV, NOW, p, lease(tmp_path)) is None
    assert fingerprint.ALIAS_UNSURE.format(provider='ollama', served='model-x, model-y', alias='model-b') in \
        capsys.readouterr().out


def test_keyless_run_starts_pi():
    keyless = provider('ollama', mode='always-on', start=(), alias='model-b', base_url=LOOPBACK, keyless=True)
    keyed = provider('rack', mode='always-on', start=(), alias='model-b')
    save_models(state_dir(ENV), Models({}, {}, {'ollama': keyless, 'rack': keyed}))
    write_key(key_path(ENV, 'rack'), KEY)
    worker = {'PATH': 'bin'}
    assert run_local.pi_env(worker, {'local': {'provider': 'ollama', 'mode': 'always-on'}}, ENV) == worker
    assert run_local.pi_env(worker, {'local': {'provider': 'rack', 'mode': 'always-on'}}, ENV) == {
        **worker, 'PI_LOCAL_KEY_RACK': KEY}


def test_read_key_none_callers():
    p = keyless_record()
    assert read_key(p, ENV) is None
    with pytest.raises(Refusal):
        sessions_pi_local.required_key(p, ENV)
    forged = provider('forged', keyless=True)  # on-demand + keyless: never set up, refused before any spawn
    with pytest.raises(Refusal, match='always-on'):
        server.acquire(ENV, forged, None, 'hand', NOW, lambda root, job: True)


# -- setup: --memory-gb, setup_from, uses, baseline -------------------------------------------------------------------


def test_memory_gb_refused_when_measured(tmp_path, machine, card, capsys, monkeypatch):
    assert fit_setup(tmp_path, ('-c', '131072'), '--memory-gb', '16') == 2  # one card: measured
    assert 'is only for unknown memory' in capsys.readouterr().out
    assert files_now() == (None, None, None) and card.sizes == []
    assert fit_setup(tmp_path, ('-c', '131072'), '--memory-gb', 'lots') == 2
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: None)
    monkeypatch.setattr(estimate, 'CAPACITY', lambda: None)
    assert fit_setup(tmp_path, ('-c', '131072'), '--memory-gb', '16') == 0
    assert 'memory 16 GB: given, not measured' in capsys.readouterr().out


def test_setup_no_reader_estimate_only_line(tmp_path, machine, card, capsys, monkeypatch):
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: None)
    monkeypatch.setattr(estimate, 'CAPACITY', lambda: {'memory': 'unified', 'capacityMiB': 32768})
    assert fit_setup(tmp_path) == 0
    out = capsys.readouterr().out
    assert local_cli.ESTIMATE_ONLY in out and 'memory 32.0 GiB: unified, measured (capacity reader)' in out
    assert load_models(state_dir(ENV)).local[NAME].start[1:3] == ('-c', '131072')


def test_setup_from_uses_given_content(tmp_path, capsys):
    args = setup_namespace('--start-file', str(tmp_path / 'absent.json'), '--pi-file', str(tmp_path / 'absent.json'))
    assert local_cli.setup_from(tmp_path, ENV, NOW, args, given_start(), PI_FIELDS) == 0, capsys.readouterr().out
    p = load_models(state_dir(ENV)).local[NAME]
    assert p.start == (str(program()), '--api-key-file', str(key_path(ENV, NAME)), '--port', '9931')
    entry = json.loads(pi_models_path().read_text(encoding='utf-8'))['providers'][NAME]
    assert entry['models'][0]['name'] == PI_FIELDS['models'][0]['name'] and entry['baseUrl'] == URL


def test_setup_writes_uses(tmp_path, capsys):
    args = setup_namespace()
    with pytest.raises(Refusal):
        local_cli.setup_from(tmp_path, ENV, NOW, args, given_start(), None, ('..',))
    assert nothing_written(NAME)
    assert local_cli.setup_from(tmp_path, ENV, NOW, args, given_start(), None, ('llama-b1', 'qwen')) == 0, \
        capsys.readouterr().out
    assert manifest.read_uses(ENV, NAME) == ('llama-b1', 'qwen') and manifest.users_of(ENV, 'qwen') == [NAME]
    assert local_cli.setup_from(tmp_path, ENV, NOW, args, given_start(), None) == 0  # by hand: the list kept
    assert manifest.read_uses(ENV, NAME) == ('llama-b1', 'qwen')


def test_adopt_records_fingerprint_no_reset(tmp_path, monkeypatch, capsys):
    key_file = tmp_path / 'key'
    key_file.write_text(KEY, encoding='utf-8')
    tiers = ('mechanical', 'bounded')
    save_models(state_dir(ENV), Models({'rack-b': ModelEntry('rack-b', 'rack/model-b', 'off', tiers, 1, (), '')}, {},
                                       {}))
    fake = Server()
    monkeypatch.setattr(server, 'HTTP_GET', fake)
    assert pi_local('setup', 'rack', '--mode', 'always-on', '--alias', 'model-b', '--base-url', LOOPBACK, '--key-file',
                    str(key_file)) == 0, capsys.readouterr().out
    record = json.loads((state_dir(ENV) / fingerprint.FINGERPRINTS_FILE).read_text(encoding='utf-8'))
    assert record['entries']['rack-b']['probe']['current'].startswith('probe:')
    assert load_models(state_dir(ENV)).entries['rack-b'].tiers == tiers
    assert fingerprint.notes(state_dir(ENV), NOW) == [] and fake.calls and all(key == KEY for _url, key in fake.calls)


# -- company endpoint caps (R21) --------------------------------------------------------------------------------------


def test_company_endpoint_budget_count_caps_optional():
    budget = pi_state.budget_from('corp', {'fixRounds': 1}, local=True, loopback=False)
    assert budget.max_turns is None and budget.fix_rounds == 1
    with pytest.raises(ValueError, match='USD'):
        pi_state.budget_from('corp', {'fixRounds': 1, 'monthlyUsd': 5}, local=True, loopback=False)
    corp = provider('corp', mode='always-on', start=(), base_url='https://llm.example.com/v1')
    data = {'entries': [], 'budgets': {'corp': {'fixRounds': 1}}, 'local': local_data({'corp': corp})}
    assert pi_state.models_from(data).budgets['corp'].max_turns is None


def test_loopback_budget_still_needs_count_caps():
    with pytest.raises(ValueError, match='needs it'):
        pi_state.budget_from('rack', {'fixRounds': 1}, local=True)
    rack = provider('rack', mode='always-on', start=())
    data = {'entries': [], 'budgets': {'rack': {'fixRounds': 1}}, 'local': local_data({'rack': rack})}
    with pytest.raises(ValueError, match='needs it'):
        pi_state.models_from(data)
