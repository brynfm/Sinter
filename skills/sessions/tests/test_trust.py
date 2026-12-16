"""j325 T3 (plan R7; rev 2.4 M6, M10; rev 2.5 N10; ruling F14): destination identity, level and trust ranks, the
shipped trust defaults. Fakes only: Pi's models.json under the conftest's temp PI_AGENT_DIR, temp Pi state, a fake
trusted store; no real store, no real network."""
import dataclasses
import json
import os
import types
import urllib.parse

import pytest

import outside_hook_privacy as privacy
import sessions_pi_identity
import sessions_pi_private as private
import sessions_trust as trust
from outside_hook_privacy import DestinationFields
from sessions_pi_local import is_loopback
from test_pi_private import ABSENT, MODEL_ID, TrustedStore, gate_on, local_setup, outside_file, refused, state
from test_pi_run_local import LOCAL, local_provider

pytestmark = pytest.mark.usefixtures('privacy_git')

BASE = DestinationFields('pi', 'lab', 'https://api.example.com/v1', 'openai-completions', ())
CREDENTIAL_NAMES = ('Authorization', 'X-Api-Key', 'my-token', 'X-Session', 'db-pass', 'Bearer-Id')


def lab_models(base_url='https://api.example.com/v1', headers=None):
    entry = {'baseUrl': base_url, 'api': 'openai-completions', 'apiKey': '$KEY', 'models': [{'id': 'm1'}, {'id': 'm2'}]}
    if headers is not None:
        entry['headers'] = headers
    return {'providers': {'lab': entry}}


def with_url(url):
    return BASE._replace(base_url=url)


def defaults(fields, plan=None):
    return trust.default_trust(fields, plan, trust.TRUST_DEFAULTS_FILE)


# -- identity ---------------------------------------------------------------------------------------------------------


def test_alias_change_keeps_identity():
    first, _ = private.resolve_entry('alias-a', 'lab', 'm1', lab_models(), None)
    second, _ = private.resolve_entry('alias-b', 'lab', 'm1', lab_models(), None)
    other_model, _ = private.resolve_entry('alias-a', 'lab', 'm2', lab_models(), None)
    assert trust.identity_of(first) == trust.identity_of(second) == trust.identity_of(other_model)  # never alias or id
    assert len(trust.identity_of(first)) == 64 and int(trust.identity_of(first), 16) >= 0  # sha256 hex


def test_url_change_changes_identity():
    assert privacy.identity_of(BASE) != privacy.identity_of(with_url('https://api.example.com/v2'))
    assert privacy.identity_of(BASE) != privacy.identity_of(with_url('https://other.example.com/v1'))
    assert privacy.identity_of(BASE) == privacy.identity_of(with_url('HTTPS://API.example.com:443/v1/'))  # one form


def test_header_order_irrelevant():
    one = BASE._replace(headers=(('openai-project', 'p'), ('openai-organization', 'o')))
    two = BASE._replace(headers=(('OpenAI-Organization', 'o'), ('OpenAI-Project', 'p')))
    assert privacy.identity_of(one) == privacy.identity_of(two)


@pytest.mark.parametrize('patched', [False, True])
def test_credential_headers_excluded(monkeypatch, patched):
    if patched:
        monkeypatch.setattr(privacy, 'ROUTING_HEADERS', frozenset(name.casefold() for name in CREDENTIAL_NAMES))
    for name in CREDENTIAL_NAMES:
        carrying = BASE._replace(headers=((name, 'secret-value'),))
        assert privacy.identity_of(carrying) == privacy.identity_of(BASE), name
        assert 'secret-value' not in privacy.identity_json(carrying), name
        fields, _ = private.resolve_entry('alias', 'lab', 'm1', lab_models(headers={name: 'secret-value'}), None)
        assert fields.headers == () and privacy.identity_of(fields) == privacy.identity_of(BASE), name


def test_non_routing_header_ignored():
    a = BASE._replace(headers=(('X-Custom', 'a'),))
    b = BASE._replace(headers=(('X-Custom', 'b'),))
    assert privacy.identity_of(a) == privacy.identity_of(b) == privacy.identity_of(BASE)


def test_routing_header_changes_identity():
    one = BASE._replace(headers=(('openai-project', 'p1'),))
    two = BASE._replace(headers=(('openai-project', 'p2'),))
    assert len({privacy.identity_of(BASE), privacy.identity_of(one), privacy.identity_of(two)}) == 3
    fields, _ = private.resolve_entry('alias', 'lab', 'm1', lab_models(headers={'OpenAI-Project': 'p1'}), None)
    assert fields.headers == (('openai-project', 'p1'),) and privacy.identity_of(fields) == privacy.identity_of(one)


def test_routing_list_holds_no_credential_name():
    assert privacy.ROUTING_HEADERS == frozenset({'openai-organization', 'openai-project'})
    assert not [name for name in privacy.ROUTING_HEADERS if privacy.is_credential_header(name)]


def test_proxy_changes_identity():
    proxied = BASE._replace(proxy=(('https', 'http://proxy.example.org:3128'),))
    assert privacy.identity_of(proxied) != privacy.identity_of(BASE)
    assert BASE.proxy == () and BASE.start == () and BASE.keyless is False  # defaults: j277 call sites unchanged


def test_proxy_empty_every_side(tmp_path, monkeypatch, deny_settings):
    for name in ('HTTPS_PROXY', 'HTTP_PROXY', 'https_proxy', 'ALL_PROXY'):
        monkeypatch.setenv(name, 'http://proxy.example.org:3128')
    record = local_setup()
    passed = gate_on(outside_file(tmp_path), 'qwen', TrustedStore('machine'), deny_settings)
    assert passed.fields.proxy == ()
    pi_models_data = json.loads((private.sessions_pi_local.PI_AGENT_DIR / 'models.json').read_text(encoding='utf-8'))
    fields, _ = private.resolve_entry('qwen', LOCAL, MODEL_ID, pi_models_data, record)
    assert fields.proxy == ()
    worker = sessions_pi_identity.worker_env(dict(os.environ), 'r1', state())
    assert not [name for name in worker if 'proxy' in name.casefold()]  # the worker run: no terminal proxy either


def test_local_record_sets_start_and_keyless(tmp_path, deny_settings):
    record = local_setup(local_provider('on-demand'))
    assert record.start
    passed = gate_on(outside_file(tmp_path), 'qwen', TrustedStore('machine'), deny_settings)
    assert (passed.fields.start, passed.fields.keyless) == (record.start, False)
    data = json.loads((private.sessions_pi_local.PI_AGENT_DIR / 'models.json').read_text(encoding='utf-8'))
    keyed, _ = private.resolve_entry('qwen', LOCAL, MODEL_ID, data, record)
    keyless_record = types.SimpleNamespace(start=(), keyless=True)  # j299's adopted server (the field it adds)
    keyless, _ = private.resolve_entry('qwen', LOCAL, MODEL_ID, data, keyless_record)
    bare, _ = private.resolve_entry('qwen', LOCAL, MODEL_ID, data, None)
    assert (keyed.start, keyed.keyless) == (record.start, False)
    assert (keyless.start, keyless.keyless) == ((), True)
    assert (bare.start, bare.keyless) == ((), False)
    other_start, _ = private.resolve_entry('qwen', LOCAL, MODEL_ID, data,
                                           dataclasses.replace(record, start=(*record.start, '--threads', '4')))
    identities = {privacy.identity_of(fields) for fields in (keyed, keyless, bare, other_start)}
    assert len(identities) == 4


def test_canonical_url_port_and_slash():
    assert trust.canonical_url('HTTP://Host:80/v1/') == trust.canonical_url('http://host:80/v1') == 'http://host:80/v1'


def test_query_credential_never_stored():
    assert trust.canonical_url('https://h/v1?key=SECRET') == 'https://h:443/v1'
    assert trust.canonical_url('https://h/v1/?key=SECRET#part') == 'https://h:443/v1'
    assert 'SECRET' not in trust.canonical_url('h/v1?key=SECRET#f')  # the no-netloc branch too
    fields, _ = private.resolve_entry('alias', 'lab', 'm1', lab_models('https://h/v1?key=SECRET'), None)
    assert 'SECRET' not in privacy.identity_json(fields)  # F14: fields keep the raw URL; identity holds no query
    a, _ = private.resolve_entry('alias', 'lab', 'm1', lab_models('https://h/v1?key=a'), None)
    b, _ = private.resolve_entry('alias', 'lab', 'm1', lab_models('https://h/v1?key=b'), None)
    assert privacy.identity_of(a) == privacy.identity_of(b)
    for broken, part in (('https://u:PW@h:bad/v1?key=SECRET#f', 'port'), ('http://u:PW@[::1/v1?key=SECRET', 'host')):
        for call in (trust.canonical_url, lambda url: privacy.identity_of(with_url(url))):
            with pytest.raises(privacy.ResolveRefused) as caught:
                call(broken)
            text = str(caught.value)
            assert part in text, text
            assert not [word for word in ('SECRET', 'PW', 'u:') if word in text], text
            assert caught.value.__cause__ is None and caught.value.__suppress_context__  # no urllib text either


def test_start_credential_flag_values_redacted():
    """T3 review M4: trust.json is world-readable, so no credential-looking flag value in the start argv reaches
    identity text; another value of it keeps the identity (as a credential header does)."""
    start = ('llama-server', '--api-key', 'SECRET1', '--hf-token=SECRET2', '--port', '8080', '-auth', 'SECRET3',
             '--Password=SECRET4', '--client-secret', 'SECRET5', 'OPENAI_API_KEY=SECRET6', '--model', 'm.gguf')
    fields = BASE._replace(start=start)
    text = privacy.identity_json(fields)
    assert 'SECRET' not in text
    assert json.loads(text)['start'] == [
        'llama-server', '--api-key', '<redacted>', '--hf-token=<redacted>', '--port', '8080', '-auth', '<redacted>',
        '--Password=<redacted>', '--client-secret', '<redacted>', 'OPENAI_API_KEY=<redacted>', '--model', 'm.gguf']
    other = BASE._replace(start=tuple(argument.replace('SECRET', 'OTHER') for argument in start))
    assert privacy.identity_of(other) == privacy.identity_of(fields)
    ports = {privacy.identity_of(BASE._replace(start=('llama-server', '--port', port))) for port in ('8080', '8081')}
    assert len(ports) == 2  # every other argument still keys the identity
    bare = BASE._replace(start=('llama-server', '--no-auth', '--port', '8080', '--api-key'))
    assert json.loads(privacy.identity_json(bare))['start'] == list(bare.start)  # a flag next: nothing to hide


def test_hidden_url_keys_identity_by_canonical_form():
    """T5 review M1: an http(s) URL hidden behind a credential-named switch (`--no-auth URL`, `--oauth-url=URL`,
    `NAME=URL`) keys identity by its canonical form: another upstream is another destination; user info and query
    (where keys sit) drop; a URL canonical_url cannot read stays redacted."""
    def start(*argv):
        return BASE._replace(start=('proxy', *argv))
    first = privacy.identity_of(start('--no-auth', 'https://a.example/v1'))
    assert first != privacy.identity_of(start('--no-auth', 'https://b.example/v1'))
    assert first == privacy.identity_of(start('--no-auth', 'https://u:SECRET1@a.example/v1?key=SECRET2'))
    text = privacy.identity_json(start('--no-auth', 'https://u:SECRET1@a.example/v1?key=SECRET2',
                                       '--oauth-url=https://login.example/v1?client_secret=SECRET3',
                                       'OPENAI_AUTH_URL=http://u:SECRET4@127.0.0.1:9000/x#SECRET5',
                                       '--api-key', 'https://a.example:99999/v1', '--api-key', 'SECRET6'))
    assert 'SECRET' not in text
    assert json.loads(text)['start'] == [
        'proxy', '--no-auth', 'https://a.example:443/v1', '--oauth-url=https://login.example:443/v1',
        'OPENAI_AUTH_URL=http://127.0.0.1:9000/x', '--api-key', '<redacted>', '--api-key', '<redacted>']


def test_start_url_user_info_never_in_identity():
    """T5 re-review Important: start argv lands in world-readable trust.json, so no URL there keeps its user info
    (positional, `--flag value`, `--flag=value`, `NAME=value`, inside a value); host, port and path still key it."""
    def start(password):
        return BASE._replace(start=(
            'proxy', f'http://u:{password}@h.example:3128/p', '--proxy', f'socks5://u:{password}@h.example:1080',
            f'--upstream=https://u:{password}@up.example/v1', f'HTTPS_PROXY=http://u:{password}@h.example:3128',
            f'--env=ALL_PROXY=http://{password}@h.example:3128'))
    text = privacy.identity_json(start('PW1'))
    assert 'PW1' not in text
    assert json.loads(text)['start'] == [
        'proxy', 'http://h.example:3128/p', '--proxy', 'socks5://h.example:1080', '--upstream=https://up.example/v1',
        'HTTPS_PROXY=http://h.example:3128', '--env=ALL_PROXY=http://h.example:3128']
    assert privacy.identity_of(start('PW1')) == privacy.identity_of(start('P@W2'))
    assert 'W2' not in privacy.identity_json(start('P@W2'))  # an unencoded `@` in the password: the last one ends it
    ports = {privacy.identity_of(BASE._replace(start=('proxy', f'http://u:p@h.example:{port}/v1')))
             for port in (3128, 3129)}
    assert len(ports) == 2


def test_host_port_argument_is_no_header():
    """T5 re-review Minor: `host:port` (1 to 5 digits after the colon, nothing else) is no header, so a port change
    re-keys identity; a credential header with a numeric value stays redacted."""
    for host in ('auth.example.com', 'keycloak'):
        ids = {privacy.identity_of(BASE._replace(start=('proxy', f'{host}:{port}'))) for port in ('443', '8443')}
        assert len(ids) == 2, host
    start = ('proxy', 'keycloak:8080', '-H', 'X-Api-Key: 123456', '-H', 'X-Api-Key:1234567')
    assert json.loads(privacy.identity_json(BASE._replace(start=start)))['start'] == [
        'proxy', 'keycloak:8080', '-H', 'X-Api-Key: <redacted>', '-H', 'X-Api-Key: <redacted>']


def test_port_shaped_credential_header_and_schemeless_user_info_redacted():
    """T5 round 2 M1: an exact credential header name keeps no digit-only value (`Authorization:123`); a scheme-less
    `user:pw@host` loses its user info; a plain host:port stays."""
    start = ('proxy', '-H', 'Authorization:123', 'user:pw@h.example:8080', 'keycloak:8080', 'git@h.example:repo')
    assert json.loads(privacy.identity_json(BASE._replace(start=start)))['start'] == [
        'proxy', '-H', 'Authorization: <redacted>', 'h.example:8080', 'keycloak:8080', 'git@h.example:repo']


def test_header_form_credentials_redacted():
    """T5 review M2: a header-shaped argument (`-H 'Authorization: Bearer X'`, `--header=X-Api-Key: S`) keeps the
    header name, never a credential header's value; a URL (`http://...`: name `http`) and a routing header stay."""
    start = ('proxy', '-H', 'Authorization: Bearer SECRET1==', '--header=X-Api-Key: SECRET2', '-H', 'X-Upstream: lab',
             '-H', 'x-session-id:SECRET3', '--upstream', 'http://127.0.0.1:9000/v1')
    text = privacy.identity_json(BASE._replace(start=start))
    assert 'SECRET' not in text
    assert json.loads(text)['start'] == [
        'proxy', '-H', 'Authorization: <redacted>', '--header=X-Api-Key: <redacted>', '-H', 'X-Upstream: lab',
        '-H', 'x-session-id: <redacted>', '--upstream', 'http://127.0.0.1:9000/v1']


def test_s4_local_only_ignores_query_and_fragment_only(tmp_path, deny_settings):
    """T3 review M1, pinning j277's S4 compare (sessions_pi_private._local_only): the canonical URL drops a query and
    a fragment only; another host, port or path is another address."""
    record = local_setup()
    parts = urllib.parse.urlsplit(record.base_url)
    for same in (record.base_url + '?trace=1', record.base_url + '#part', record.base_url + '/?trace=1#part'):
        local_setup(record, {'baseUrl': record.base_url, 'models': [{'id': MODEL_ID, 'baseUrl': same}]})
        assert gate_on(outside_file(tmp_path), 'qwen', ABSENT, deny_settings).trust == 'machine', same
    for other in (record.base_url.replace(parts.hostname, '127.0.0.2'),
                  record.base_url.replace(f':{parts.port}', f':{parts.port + 1}'), record.base_url + '/other'):
        local_setup(record, {'baseUrl': record.base_url, 'models': [{'id': MODEL_ID, 'baseUrl': other}]})
        refused('refused-local-only', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)


def test_unreadable_port_refused_inside_resolve(tmp_path, deny_settings):
    """T3 review M3: canonical_url runs inside resolve_entry's try, so an unreadable port is the gate's own refusal
    (`model-changed`), never a ResolveRefused escaping the gate from trust_for_fields."""
    text = refused('model-changed', private.resolve_entry, 'alias', 'lab', 'm1',
                   lab_models('https://api.example.com:99999/v1'), None)
    assert 'port' in text
    local_setup()
    models = json.loads((private.sessions_pi_local.PI_AGENT_DIR / 'models.json').read_text(encoding='utf-8'))
    models['providers']['orgcloud']['baseUrl'] = 'https://org.example.org:99999/v1'
    (private.sessions_pi_local.PI_AGENT_DIR / 'models.json').write_text(json.dumps(models), encoding='utf-8')
    refused('model-changed', gate_on, outside_file(tmp_path), 'orgm', TrustedStore('machine'), deny_settings)


# -- ranks ------------------------------------------------------------------------------------------------------------


def test_unknown_level_ranks_restricted():
    assert trust.level_rank('own') < trust.level_rank('personal') < trust.level_rank('restricted')
    for unknown in ('public', 'Own', '', None):
        assert trust.level_rank(unknown) == trust.level_rank('restricted'), unknown
    assert trust.trust_rank('open') < trust.trust_rank('org') < trust.trust_rank('machine')
    for unknown in ('Machine', 'local', None):
        assert trust.trust_rank(unknown) == trust.trust_rank('open'), unknown
    assert (trust.LEVELS, trust.TRUSTS) == (privacy.LEVELS, privacy.TRUSTS)


# -- shipped defaults -------------------------------------------------------------------------------------------------


def test_defaults_table(tmp_path):
    assert defaults(with_url('http://127.0.0.1:8080/v1')) == 'machine'
    assert defaults(with_url('http://localhost:8080/v1')) == 'machine'  # a proposal the person confirms (M6)
    assert defaults(with_url('http://LocalHost:8080/v1')) == 'machine'
    assert is_loopback('http://localhost') is False  # localhost is a name: j272's check stays literal
    for spoof in ('http://localhost.evil.com/v1', 'http://localhost./v1', 'http://u@localhost/v1'):
        assert defaults(with_url(spoof)) in (None, 'open'), spoof
    for lan in ('http://10.0.0.2:8080/v1', 'http://192.168.1.5/v1', 'http://172.16.0.9/v1', 'http://[fd00::1]:80/v1'):
        assert defaults(with_url(lan)) is None, lan
    assert defaults(with_url('https://openrouter.ai/api/v1')) == 'open'
    assert defaults(with_url('https://API.OpenRouter.ai/api/v1')) == 'open'
    assert defaults(with_url('https://api.example.com/v1')) is None
    account = DestinationFields('claude', 'anthropic', '', '', (), account='acct-1')
    assert defaults(account, 'teams-premium') == defaults(account, 'teams-standard') == 'org'
    for personal in ('max', 'pro', 'ultra', 'unknown-plan'):
        assert defaults(account, personal) is None, personal
    assert trust.MACHINE_REFUSED_HARNESSES == ('claude', 'antigravity', 'codex')
    for harness in trust.MACHINE_REFUSED_HARNESSES:
        assert defaults(with_url('http://127.0.0.1:8080/v1')._replace(harness=harness)) is None, harness
    broken = tmp_path / 'trust-defaults.json'
    broken.write_text('{not json', encoding='utf-8')
    assert trust.default_trust(with_url('http://127.0.0.1:8080/v1'), None, broken) is None  # unreadable: ask


def test_rules_defaults_file():
    data = json.loads(trust.RULES_DEFAULT_FILE.read_text(encoding='utf-8'))
    assert data == {'schema': 1, 'rules': {'own': 'org', 'personal': 'org', 'restricted': 'machine'}}  # spec O1
