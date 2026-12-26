"""j277 T12: the Pi private run, CLI side (spec D23; plan P1, P6, P11-P13): the model gate, the run-folder deny, the
per-run model file, the run folder, the refusals. Fakes only: Pi's models.json under the conftest's temp PI_AGENT_DIR,
a fake StoreView, temp settings; the runner never starts (launch replaced)."""
import argparse
import dataclasses
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import outside_hook_honour as honour
import outside_hook_privacy as privacy
import sessions_pi
import sessions_pi_local
import sessions_pi_private as private
import sessions_pi_runner as runner
import sessions_pi_state as pi_state
import sessions_setup
from helpers import cli
from outside_hook_privacy import Floor, NoTrustedStore
from sessions_base import Refusal
from sessions_pi_state import Budget, ModelEntry, Models
from test_pi_run import ME, Pi, no_launch, stand_in
from test_pi_run_local import COUNTS, LOCAL, install, local_provider
from test_pi_runner import git
from test_pi_server import machine  # noqa: F401 - machine: the fake PC fixture

ABSENT = NoTrustedStore('absent')
MODEL_ID = 'model-a'
REMOTE = 'https://models.example.org/v1'
ORG = 'orgcloud'


class TrustedStore:
    """A fake trusted machine store (j325 shape): one trust for every destination, a rule per level, floors by root."""
    trusted = True
    reason = None

    def __init__(self, trust='org', floors=None):
        self.trust, self.floors = trust, floors or {}
        self.rules = {'own': 'org', 'personal': 'machine', 'restricted': 'machine'}

    def trust_for_fields(self, fields):
        return self.trust

    def rule_for(self, level):
        return self.rules[level]

    def floor_for_root(self, root):
        found = self.floors.get(os.path.normcase(str(root)))
        return Floor(found) if found is not None else None


def state():
    return Path(os.environ['SINTER_PI_STATE'])


def pi_models(providers):
    agent = sessions_pi_local.PI_AGENT_DIR
    agent.mkdir(parents=True, exist_ok=True)
    (agent / 'models.json').write_text(json.dumps({'providers': providers}), encoding='utf-8')


def local_setup(record=None, entry=None):
    """`record` (setup's checksum) as entry `qwen`, a cloud entry `haiku`, an org entry `orgm`; Pi's models.json holds
    `entry` for the local provider (default: what setup wrote) and a second model the run file must leave out."""
    record = record or local_provider('always-on')
    pi_state.save_models(state(), Models(
        {'qwen': ModelEntry('qwen', f'{LOCAL}/{MODEL_ID}', 'off', ('mechanical',), 1, (), ''),
         'haiku': ModelEntry('haiku', 'anthropic/claude-haiku-5-5', 'off', ('mechanical',), 1, (), ''),
         'orgm': ModelEntry('orgm', f'{ORG}/{MODEL_ID}', 'off', ('mechanical',), 1, (), '')}, {}, {LOCAL: record}))
    pi_models({LOCAL: entry or {'baseUrl': record.base_url, 'apiKey': '$KEY', 'models': [{'id': MODEL_ID},
                                                                                         {'id': 'model-b'}]},
               ORG: {'baseUrl': 'https://org.example.org/v1', 'api': 'openai-completions', 'models': [{'id': MODEL_ID}]}})
    return record


def settings_with(tmp_path, *deny, name='machine-settings.json'):
    path = tmp_path / name
    path.write_text(json.dumps({'permissions': {'deny': list(deny)}}), encoding='utf-8')
    return path


def outside_file(tmp_path, name='people.csv'):
    """A file outside every project (private-data rule 5): under no mark, so `restricted` (S3)."""
    folder = tmp_path / 'private-data'
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_text('name,age\nA,1\n', encoding='utf-8')
    return path


def marked(tmp_path, *marks):
    """tmp/proj with privacy.json holding `marks` ((pattern, level), ...); data/people.csv and data/sub/x.csv."""
    root = tmp_path / 'proj'
    (root / '.claude').mkdir(parents=True, exist_ok=True)
    (root / '.claude' / 'privacy.json').write_text(json.dumps(
        {'private': [{'path': pattern, 'level': level} for pattern, level in marks]}), encoding='utf-8')
    (root / 'data' / 'sub').mkdir(parents=True, exist_ok=True)
    for name in ('people.csv', 'sub/x.csv'):
        (root / 'data' / name).write_text('name\nA\n', encoding='utf-8')
    return root


def refused(reason, *call):
    with pytest.raises(Refusal) as caught:
        call[0](*call[1:])
    assert caught.value.reason == reason, str(caught.value)
    return str(caught.value)


def gate_on(source, model, store=ABSENT, settings=None):
    return private.gate(source, model, state(), store, settings)


# -- the run-folder deny --------------------------------------------------------------------------------------------


def test_run_folder_deny_absent_refused(tmp_path):
    local_setup()
    source, line = outside_file(tmp_path), private.deny_line(state())
    folder = tmp_path / 'folder.json'
    folder.mkdir()
    (tmp_path / 'bad.json').write_text('{not json', encoding='utf-8')
    for settings in (tmp_path / 'none.json', settings_with(tmp_path, 'Read(~/.ssh/**)'), tmp_path / 'bad.json', folder):
        assert not private.run_folder_denied(settings, state())
        text = refused('refused-no-deny', gate_on, source, 'qwen', ABSENT, settings)
        assert text == private.NO_DENY.format(line=line, settings=settings) and line in text
    assert refused('refused-no-deny', gate_on, source, 'nope', ABSENT, tmp_path / 'none.json')  # the first check


def test_run_folder_deny_present_allowed(tmp_path, deny_settings):
    local_setup()
    assert private.run_folder_denied(deny_settings, state())
    assert gate_on(outside_file(tmp_path), 'qwen', ABSENT, deny_settings).trust == 'machine'
    home_form, root_form = private.rule_forms(state())
    assert home_form == '~/pi-state' and root_form.startswith('//')  # the temp folder is home (conftest)
    assert private.deny_line(state()) == private.RUN_FOLDER_DENY.format(pi_state_rule=home_form)
    if sys.platform == 'win32':
        assert root_form.startswith('//' + str(state())[0].lower() + '/') and ':' not in root_form
    good = [f'Read({home_form}/private/**)', f'Read({root_form}/private/**)', f'Read({home_form}/**)', 'Read(~/**)',
            f'Read({root_form}/**)', 'Read(//**)']
    if sys.platform == 'win32':
        good += [f'Read({root_form.upper()}/private/**)', f'Read({home_form.upper()}/PRIVATE/**)']
    for deny in good:
        assert private.run_folder_denied(settings_with(tmp_path, deny), state()), deny
    for deny in (f'Read({home_form}/private/j7-1/**)', f'Read({home_form}/privatex/**)', f'Edit({home_form}/private/**)',
                 f'Read({home_form}/private)', 'Read(/pi-state/private/**)', 'Read(/**)', f'Read({home_form}/*/**)'):
        assert not private.run_folder_denied(settings_with(tmp_path, deny), state()), deny


# -- the gate: no trusted store (S4, P12) ---------------------------------------------------------------------------


# -- the deny under allowManagedPermissionRulesOnly (T18 review I1): Claude Code then ignores the user's deny rules


def managed_policy(tmp_path, monkeypatch, files):
    """One managed folder under tmp_path holding `files` ({relative name: JSON data, or text for a broken file})."""
    folder = tmp_path / 'managed'
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding='utf-8')
    monkeypatch.setattr(sessions_setup, 'managed_folders', lambda: [folder])
    return folder


POLICY = {private.MANAGED_ONLY: True}


def test_managed_only_policy_refuses_a_deny_in_user_settings_alone(tmp_path, monkeypatch, deny_settings):
    local_setup()
    folder = managed_policy(tmp_path, monkeypatch, {'managed-settings.json': POLICY})
    text = refused('refused-no-deny', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)
    assert private.deny_line(state()) in text and str(folder / 'managed-settings.json') in text
    assert private.MANAGED_ONLY in text


def test_managed_only_policy_passes_with_the_deny_in_a_managed_file(tmp_path, monkeypatch, deny_settings):
    local_setup()
    managed_policy(tmp_path, monkeypatch, {'managed-settings.json': POLICY, 'managed-settings.d/20-sinter.json': {
        'permissions': {'deny': [private.deny_line(state())]}}})
    assert gate_on(outside_file(tmp_path), 'qwen', ABSENT, deny_settings).trust == 'machine'


@pytest.mark.parametrize('broken', ['{not json', '[1]'], ids=['not-json', 'not-an-object'])
def test_an_unreadable_managed_file_counts_as_the_policy(tmp_path, monkeypatch, deny_settings, broken):
    local_setup()
    managed_policy(tmp_path, monkeypatch, {'managed-settings.d/10-team.json': broken})
    refused('refused-no-deny', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)


def test_the_policy_in_server_managed_settings_counts(tmp_path, monkeypatch, deny_settings):
    local_setup()
    (deny_settings.parent / sessions_setup.REMOTE_SETTINGS).write_text(json.dumps(POLICY), encoding='utf-8')
    refused('refused-no-deny', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)


def test_server_managed_source_wins_alone_over_the_file_tier(tmp_path, monkeypatch, deny_settings):
    """E1 N3 (Claude Code docs, managed-settings: first-wins by default): the server-managed cache holds the policy and
    delivers a key. The lower tier cannot opt into the server's policy. The higher tier can select a merge."""
    local_setup()
    deny = {'permissions': {'deny': [private.deny_line(state())]}}
    folder = managed_policy(tmp_path, monkeypatch, {'managed-settings.json': POLICY,
                                                    'managed-settings.d/20-sinter.json': deny})
    remote = deny_settings.parent / sessions_setup.REMOTE_SETTINGS
    remote.write_text(json.dumps(POLICY), encoding='utf-8')
    text = refused('refused-no-deny', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)
    assert str(remote) in text and str(folder / 'managed-settings.json') not in text
    merged = {**deny, 'managedSourcesBehavior': 'merge'}
    (folder / 'managed-settings.d' / '20-sinter.json').write_text(json.dumps(merged), encoding='utf-8')
    refused('refused-no-deny', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)
    remote.write_text(json.dumps({**POLICY, 'managedSourcesBehavior': 'merge'}), encoding='utf-8')
    assert gate_on(outside_file(tmp_path), 'qwen', ABSENT, deny_settings).trust == 'machine'


def test_server_cache_cannot_hide_a_local_lock(tmp_path, monkeypatch, deny_settings):
    """The cached and uncached policy must each protect the private folder. The cache can expire."""
    local_setup()
    managed_policy(tmp_path, monkeypatch, {'managed-settings.json': POLICY})
    remote = deny_settings.parent / sessions_setup.REMOTE_SETTINGS
    remote.write_text(json.dumps({'cleanupPeriodDays': 30}), encoding='utf-8')
    refused('refused-no-deny', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)
    remote.write_text('{}', encoding='utf-8')
    refused('refused-no-deny', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)
    remote.write_text('{not json', encoding='utf-8')  # cannot be read: it may hold anything (fail closed)
    refused('refused-no-deny', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)


def test_managed_settings_without_the_policy_leave_the_user_deny_deciding(tmp_path, monkeypatch, deny_settings):
    local_setup()
    managed_policy(tmp_path, monkeypatch, {'managed-settings.json': {private.MANAGED_ONLY: False}})
    assert gate_on(outside_file(tmp_path), 'qwen', ABSENT, deny_settings).trust == 'machine'


def test_no_store_cloud_entry_refused(tmp_path, deny_settings):
    local_setup()
    for store in (ABSENT, NoTrustedStore('untrusted')):
        text = refused('refused-local-only', gate_on, outside_file(tmp_path), 'haiku', store, deny_settings)
        assert 'private data goes only to a local model' in text


def test_s4_refuses_entry_whose_url_left_loopback(tmp_path, deny_settings):
    record = local_setup()
    pi_models({LOCAL: {'baseUrl': 'http://10.1.2.3:9931/v1', 'models': [{'id': MODEL_ID}]}})  # edited outside setup
    text = refused('model-changed', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)
    assert f'provider {LOCAL} changed outside setup' in text
    local_setup(dataclasses.replace(record, base_url='http://10.1.2.3:9931/v1'))  # hand-edited: checksum kept
    refused('model-changed', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)
    (sessions_pi_local.PI_AGENT_DIR / 'models.json').write_text('{not json', encoding='utf-8')
    refused('model-changed', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)


def test_s4_refuses_other_loopback_port(tmp_path, deny_settings):
    record = local_setup()
    local_setup(record, {'baseUrl': record.base_url, 'models': [{'id': MODEL_ID, 'baseUrl': 'http://127.0.0.1:9999/v1'}]})
    assert 'private data goes only to a local model' in refused(
        'refused-local-only', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)


def test_s4_refuses_other_private_address(tmp_path, deny_settings):
    record = local_setup(local_provider('always-on', base_url='http://192.168.1.5:9931/v1', private_ok=True))
    assert gate_on(outside_file(tmp_path), 'qwen', ABSENT, deny_settings).trust == 'machine'  # the confirmed address
    local_setup(record, {'baseUrl': record.base_url,
                         'models': [{'id': MODEL_ID, 'baseUrl': 'http://192.168.1.6:9931/v1'}]})
    refused('refused-local-only', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)
    local_setup(local_provider('always-on', base_url='http://192.168.1.5:9931/v1'))  # never confirmed
    refused('refused-local-only', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)


def test_s4_refuses_recorded_https_host(tmp_path, deny_settings):
    local_setup(local_provider('always-on', base_url=REMOTE))
    refused('refused-local-only', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)


def test_s4_refuses_model_level_baseurl_off_loopback(tmp_path, deny_settings):
    record = local_setup()
    local_setup(record, {'baseUrl': record.base_url, 'models': [{'id': MODEL_ID, 'baseUrl': 'https://api.example.com/v1'}]})
    refused('refused-local-only', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)


def test_s4_query_or_fragment_only_difference_passes_path_refused(tmp_path, deny_settings):
    """T3 M1: a model URL differing only by query or fragment is the same local endpoint; another path is not."""
    record = local_setup()
    for url in (record.base_url + '?trace=1', record.base_url + '#models'):
        local_setup(record, {'baseUrl': record.base_url, 'models': [{'id': MODEL_ID, 'baseUrl': url}]})
        assert gate_on(outside_file(tmp_path), 'qwen', ABSENT, deny_settings).trust == 'machine', url
    other_path = record.base_url.rsplit('/', 1)[0] + '/other'
    local_setup(record, {'baseUrl': record.base_url, 'models': [{'id': MODEL_ID, 'baseUrl': other_path}]})
    refused('refused-local-only', gate_on, outside_file(tmp_path), 'qwen', ABSENT, deny_settings)


def test_s4_pass_trust_is_machine(tmp_path, deny_settings):
    record = local_setup()
    local_setup(record, {'baseUrl': record.base_url, 'apiKey': '$KEY',
                         'models': [{'id': MODEL_ID, 'baseUrl': record.base_url + '/'}, {'id': 'model-b'}]})
    passed = gate_on(outside_file(tmp_path), 'qwen', NoTrustedStore('untrusted'), deny_settings)
    assert (passed.level, passed.trust) == ('restricted', 'machine')  # S3: under no mark
    assert passed.fields.provider == LOCAL and passed.fields.base_url == record.base_url + '/'
    assert list(passed.provider_object['providers']) == [LOCAL]
    assert [model['id'] for model in passed.provider_object['providers'][LOCAL]['models']] == [MODEL_ID]


def test_unjudged_store_refuses_untrusted_takes_s4(tmp_path, monkeypatch, deny_settings):
    local_setup()
    refused('refused-store', gate_on, outside_file(tmp_path), 'qwen', NoTrustedStore('unjudged'), deny_settings)
    folder = tmp_path / 'machine-store'
    folder.mkdir()
    monkeypatch.setattr(privacy, 'STORE_ROOT_OF', lambda platform: folder)

    def unreadable(path):
        raise OSError(5, 'Access is denied')
    monkeypatch.setattr(honour, 'ATTRIBUTES_OF', unreadable)
    store = privacy.current_store('win32')  # j325 T5: present, not honoured -> `untrusted`
    assert store.reason == 'untrusted'
    passed = gate_on(outside_file(tmp_path), 'qwen', store, deny_settings)  # S4: the local entry passes
    assert (passed.level, passed.trust) == ('restricted', 'machine')


# -- the gate: a trusted store (j325 shape) -------------------------------------------------------------------------


def billing_setup(billing):
    entry = ModelEntry('demo', f'openai/{MODEL_ID}', 'off', (), 1, (), '', billing)
    pi_state.save_models(state(), Models({'demo': entry}, {}))
    pi_models({'openai': {'baseUrl': REMOTE, 'api': 'openai-completions', 'models': [{'id': MODEL_ID}]}})


@pytest.mark.parametrize('billing', ['key', 'plan'])
def test_gate_fields_carry_entry_billing(tmp_path, deny_settings, monkeypatch, billing):
    billing_setup(billing)
    store, seen = TrustedStore(), []
    monkeypatch.setattr(store, 'trust_for_fields', lambda fields: seen.append(fields) or 'machine')
    passed = gate_on(outside_file(tmp_path), 'demo', store, deny_settings)
    assert seen == [passed.fields] and seen[0].billing == billing


@pytest.mark.parametrize('before, after', [('key', 'plan'), ('plan', 'key')])
def test_gate_needs_same_billing_as_store(tmp_path, deny_settings, monkeypatch, before, after):
    from test_trust_store import entry, trusted_store

    source = outside_file(tmp_path)
    billing_setup(before)
    fields, _ = private.resolve_entry('demo', 'openai', MODEL_ID, private._pi_models('openai'), None,
                                      billing=before)
    view = trusted_store(monkeypatch, tmp_path, trust=[entry(fields, 'machine')])
    passed = gate_on(source, 'demo', view, deny_settings)
    assert passed.fields == fields and fields.billing == before
    billing_setup(after)
    refused('refused-level', gate_on, source, 'demo', view, deny_settings)


def test_resolve_entry_requires_explicit_plan_route_billing():
    for provider in ('openai', 'openai-codex'):
        data = {'providers': {provider: {'baseUrl': REMOTE, 'api': 'api', 'models': [{'id': MODEL_ID}]}}}
        args = ('demo', provider, MODEL_ID, data, None)
        for kwargs in ({}, {'billing': 'unknown'}, {'billing': None}):
            with pytest.raises(private.PrivateRefused, match='unsupported billing'):
                private.resolve_entry(*args, **kwargs)
        assert private.resolve_entry(*args, billing='plan')[0].billing == 'plan'


def test_local_only_cannot_grant_machine_to_plan(tmp_path, deny_settings, monkeypatch):
    local_setup()
    models = private.load_models(state())
    models.entries['qwen'] = dataclasses.replace(models.entries['qwen'], billing='plan')
    monkeypatch.setattr(private, 'load_models', lambda _: models)
    for view in (ABSENT, TrustedStore('machine')):
        refused('model-changed', gate_on, outside_file(tmp_path), 'qwen', view, deny_settings)


def test_local_gate_uses_entry_billing_and_keeps_account(tmp_path, deny_settings, monkeypatch):
    local_setup()
    original = private._local_only

    def local(*args):
        fields, obj = original(*args)
        return fields._replace(account='local-account', billing='unknown'), obj

    monkeypatch.setattr(private, '_local_only', local)
    passed = gate_on(outside_file(tmp_path), 'qwen', ABSENT, deny_settings)
    assert (passed.fields.billing, passed.fields.account) == ('key', 'local-account')


@pytest.mark.parametrize('billing', ['unknown', 'other', None, []])
def test_bad_entry_billing_refused_before_trust(tmp_path, deny_settings, monkeypatch, billing):
    entry = ModelEntry('demo', f'openai/{MODEL_ID}', 'off', (), 1, (), '', billing)
    monkeypatch.setattr(private, 'load_models', lambda _: Models({'demo': entry}, {}))
    store = TrustedStore()
    monkeypatch.setattr(store, 'trust_for_fields', lambda _: pytest.fail('invalid billing reached trust lookup'))
    billing_setup('key')
    refused('model-changed', gate_on, outside_file(tmp_path), 'demo', store, deny_settings)


@pytest.mark.parametrize('before, after', [('key', 'plan'), ('plan', 'key')])
def test_billing_swapped_before_claim_refused(tmp_path, deny_settings, monkeypatch, before, after):
    source = outside_file(tmp_path)
    billing_setup(before)
    store = TrustedStore('machine')
    passed = gate_on(source, 'demo', store, deny_settings)
    prep = private.PrivateRunPrep(passed, argparse.Namespace(private=source, out=None, model='demo'), store)
    monkeypatch.setattr(private, 'CONTEXT_FILES', ())  # no walk outside the fixture
    prep.check(state(), None)
    billing_setup(after)
    refused('model-changed', prep.check, state(), None)


def test_folder_own_with_restricted_below_org_model_refused(tmp_path, deny_settings):
    local_setup()
    root = marked(tmp_path, ('/data/', 'own'), ('/data/sub/', 'restricted'))
    store = TrustedStore('org', {os.path.normcase(str(root)): {'/data/': 'own', '/data/sub/': 'restricted'}})
    text = refused('refused-level', gate_on, root / 'data', 'orgm', store, deny_settings)
    assert 'restricted' in text and 'org' in text
    passed = gate_on(root / 'data' / 'people.csv', 'orgm', store, deny_settings)
    assert (passed.level, passed.trust) == ('own', 'org')


# -- the model file, the run folder ---------------------------------------------------------------------------------


def private_args(source, want='headers', out=None, test=None):
    return argparse.Namespace(private=str(source), want=want, out=out, test=test, resume=None, model='qwen')


def test_model_file_outside_run_folder_and_hashed(tmp_path, deny_settings):
    local_setup()
    source = outside_file(tmp_path)
    gated = gate_on(source, 'qwen', ABSENT, deny_settings)
    path, digest = private.write_model_file(tmp_path / 'agent', gated)
    assert path == tmp_path / 'agent' / 'models.json' and digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert json.loads(path.read_text(encoding='utf-8')) == gated.provider_object
    prep = private.PrivateRunPrep(gated, private_args(source, out=str(tmp_path / 'out')), ABSENT)
    prep.check(state(), None)
    run_folder, agent = state() / 'private' / 'j7-1', state() / 'private' / 'j7-1.agent'
    assert prep.prepare(state(), 'j7-1') == {'agentDir': str(agent)}  # PF11: pi_argv reads it from the record
    assert run_folder.is_dir() and list(run_folder.iterdir()) == []
    assert run_folder not in (agent / 'models.json').parents and (agent / 'models.json').is_file()
    config = json.loads((state() / 'runs' / 'j7-1.private.json').read_text(encoding='utf-8'))
    assert config == {'runFolder': str(run_folder), 'source': str(source), 'trust': 'machine', 'agentDir': str(agent),
                      'modelSha256': hashlib.sha256((agent / 'models.json').read_bytes()).hexdigest(),
                      'want': 'headers', 'out': str(tmp_path / 'out'), 'resultDir': None}


def test_result_refused_for_file_mark_only(tmp_path):
    for marks in ((('/data/people.csv', 'restricted'),), (('*.csv', 'own'),)):
        root = marked(tmp_path, *marks)
        text = refused('refused-out', private.result_dir, root / 'data' / 'people.csv', 'j7-1', ABSENT)
        assert 'mark its folder first' in text
    root = marked(tmp_path, ('/data/', 'own'), ('/data/sub/', 'restricted'))
    assert private.result_dir(root / 'data' / 'people.csv', 'j7-1', ABSENT) == root / 'data' / 'pi-out' / 'j7-1'
    assert private.result_dir(root / 'data' / 'sub' / 'x.csv', 'j7-1', ABSENT) == root / 'data' / 'sub' / 'pi-out' / 'j7-1'
    root = marked(tmp_path, ('/data/**', 'own'))
    assert private.result_dir(root / 'data' / 'people.csv', 'j7-1', ABSENT) == root / 'data' / 'pi-out' / 'j7-1'
    source = outside_file(tmp_path)  # outside every project: F = its folder (P6)
    assert private.result_dir(source, 'j7-2', ABSENT) == source.parent / 'pi-out' / 'j7-2'


# -- through pi run -------------------------------------------------------------------------------------------------


@pytest.fixture
def rig(tmp_path, monkeypatch, machine, deny_settings):  # noqa: F811 - machine: the fake PC fixture
    pi = Pi(tmp_path, monkeypatch)
    monkeypatch.setattr(runner, 'launch', stand_in)
    install(pi.state, local_provider())
    pi.source, pi.out = outside_file(tmp_path), tmp_path / 'handed'
    yield pi
    pi.finish()


def private_run(rig, *extra, want='headers', source=None, model='qwen', out=True):
    argv = ['pi', 'run', 'j7', '--model', model, '--tier', 'mechanical', '--brief', str(rig.brief),
            '--private', str(source or rig.source), '--want', want, '--no-wait', *extra]
    return cli(rig.root, *argv, *(('--out', str(rig.out)) if out else ()), **ME)


def test_no_clone_created(rig, capsys):
    assert private_run(rig) == 0
    assert 'j7-1: Pi private run started (qwen, mechanical' in capsys.readouterr().out
    record = rig.record()
    assert record['private'] is True and not {'clone', 'branch', 'repo', 'base', 'sessionDir'} & set(record)
    assert not (rig.state / 'work' / 'j7-1').exists() and git(rig.project, 'branch', '--list', 'pi/*') == ''
    assert (rig.state / 'private' / 'j7-1').is_dir() and (rig.state / 'private' / 'j7-1.agent' / 'models.json').is_file()
    config = json.loads((rig.state / 'runs' / 'j7-1.private.json').read_text(encoding='utf-8'))
    assert (config['source'], config['out'], config['want']) == (str(rig.source), str(rig.out), 'headers')


def test_report_diff_verdict_land_refused(rig, monkeypatch, capsys):
    monkeypatch.setattr(runner, 'launch', lambda state, run: no_launch(rig, state, run))
    assert private_run(rig) == 0
    assert 'Branch' not in capsys.readouterr().out  # its summary: no clone, no branch
    for argv in (('report', 'j7-1'), ('diff', 'j7-1'), ('verdict', 'j7-1', 'accepted'), ('land', 'j7-1')):
        assert cli(rig.root, 'pi', *argv, **ME) != 0, argv
        assert f'pi {argv[0]} refuses j7-1: a private run' in capsys.readouterr().out, argv
    assert not [line for line in pi_state.read_ledger(rig.state) if line.get('kind') == 'verdict']


def test_clean_removes_private_folders(rig, monkeypatch, capsys):
    monkeypatch.setattr(runner, 'launch', lambda state, run: no_launch(rig, state, run))
    assert private_run(rig) == 0
    paths = [rig.state / 'private' / 'j7-1', rig.state / 'private' / 'j7-1.agent', rig.state / 'runs' / 'j7-1.private.json']
    (paths[0] / 'schema.json').write_text('{}', encoding='utf-8')  # what a worker leaves
    assert all(path.exists() for path in paths)
    assert cli(rig.root, 'pi', 'clean', 'j7-1', **ME) == 0
    assert 'private run folder j7-1' in capsys.readouterr().out
    assert not any(os.path.lexists(path) for path in paths) and rig.record()['cleaned']
    assert private.clean_private(rig.state, 'j7-2') == [] and private.clean_private(rig.state, '../x') == []


def test_out_matching_private_entry_refused(rig, tmp_path, capsys):
    root = marked(tmp_path, ('/data/', 'restricted'))
    rig.out = root / 'data' / 'handed'
    assert private_run(rig) != 0
    assert '--out' in capsys.readouterr().out and pi_state.read_run(rig.state, 'j7-1') is None
    refused('refused-out', private.check_out, root / 'data' / 'handed', ABSENT)
    private.check_out(root / 'handed', ABSENT)  # unmarked: fine


def test_org_run_refusal_and_record_hold_enums_only(rig, tmp_path, monkeypatch, capsys):
    models = pi_state.load_models(rig.state)
    pi_state.save_models(rig.state, Models(
        {**models.entries, 'orgm': ModelEntry('orgm', f'{ORG}/{MODEL_ID}', 'off', ('mechanical',), 1,
                                              (str(rig.project),), '')},
        {**models.budgets, ORG: Budget(**{**COUNTS, 'monthly_usd': 10.0, 'max_run_usd': 1.0})}, models.local))
    pi_models({ORG: {'baseUrl': 'https://org.example.org/v1', 'models': [{'id': MODEL_ID}]}})
    root = marked(tmp_path, ('/data/', 'own'), ('/data/sub/', 'restricted'))
    store = TrustedStore('org', {os.path.normcase(str(root)): {'/data/': 'own', '/data/sub/': 'restricted'}})
    monkeypatch.setattr(privacy, 'current_store', lambda platform=sys.platform: store)
    assert private_run(rig, source=root / 'data' / 'sub' / 'x.csv', model='orgm') != 0
    text = capsys.readouterr().out
    assert 'restricted' in text and 'org' in text and pi_state.read_run(rig.state, 'j7-1') is None
    reason = refused('refused-level', gate_on, root / 'data' / 'sub' / 'x.csv', 'orgm', store, rig.root / 'settings.json')
    assert reason and 'refused-level' in private.REASONS
    assert private_run(rig, source=root / 'data' / 'people.csv', model='orgm') == 0
    record = rig.record()
    assert (record['private'], record['level'], record['trust'], record['want']) == (True, 'own', 'org', 'headers')
    flat = json.dumps(record)
    assert json.dumps(str(root))[1:-1] not in flat and 'people.csv' not in flat


def test_test_flag_refused_for_private_runs(rig, capsys):
    """j277 T15 M2: a test would run files the worker wrote outside the Pi guard: refused for every --want."""
    for want in ('headers', 'stand-in', 'result'):
        assert private_run(rig, '--test', 'python check.py', want=want, out=want != 'result') != 0
        assert '--private runs take no --test' in capsys.readouterr().out
    assert cli(rig.root, 'pi', 'run', 'j7', '--model', 'haiku', '--tier', 'mechanical', '--brief', str(rig.brief),
               '--no-wait', **ME) != 0
    assert 'needs --test' in capsys.readouterr().out
    assert cli(rig.root, *rig.argv(extra=('--want', 'headers')), **ME) != 0
    assert '--want and --out go with --private only' in capsys.readouterr().out
    assert pi_state.read_run(rig.state, 'j7-1') is None
    assert private_run(rig, want='result', out=False) == 0


def test_stand_in_on_non_tabular_refused(rig, tmp_path, capsys):
    notes = outside_file(tmp_path, 'notes.txt')
    for want in ('stand-in', 'headers'):
        assert private_run(rig, want=want, source=notes) != 0
        assert 'reads a .csv or .xlsx file' in capsys.readouterr().out
    assert private_run(rig, want='headers', out=False) != 0
    assert '--out' in capsys.readouterr().out
    assert private_run(rig, want='stand-in', source=outside_file(tmp_path, 'Book.XLSX')) == 0


def test_resume_with_private_refused(rig, capsys):
    assert private_run(rig, '--resume', 'j7-1') != 0
    assert '--private runs never resume' in capsys.readouterr().out
    assert pi_state.read_run(rig.state, 'j7-1') is None


def test_model_swapped_between_gate_and_claim_refused(rig, monkeypatch, capsys):
    """Review I1: the run binds to the model the gate judged: a list swapped after the gate -> model-changed under
    start.lock, nothing claimed, launched or made; the record's provider and piModel come from the gate."""
    original, preps = sessions_pi.prepare_private, []

    def gate_then_swap(*args):
        preps.append(original(*args))
        models = pi_state.load_models(rig.state)
        swapped = ModelEntry('qwen', 'anthropic/claude-haiku-5-5', 'off', ('mechanical',), 1, (), '')
        pi_state.save_models(rig.state, dataclasses.replace(models, entries={**models.entries, 'qwen': swapped}))
        return preps[-1]

    monkeypatch.setattr(sessions_pi, 'prepare_private', gate_then_swap)
    monkeypatch.setattr(runner, 'launch', lambda state, run: pytest.fail('launched'))
    assert private_run(rig) != 0
    assert 'changed on the Pi model list' in capsys.readouterr().out
    assert pi_state.read_run(rig.state, 'j7-1') is None and not (rig.state / 'private').exists()
    assert not (rig.state / 'work').exists() and git(rig.project, 'branch', '--list', 'pi/*') == ''
    refused('model-changed', preps[0].check, rig.state, None)
    fields = preps[0].fields()
    assert (fields['provider'], fields['piModel']) == (LOCAL, f'{LOCAL}/{MODEL_ID}')


def test_result_refused_inside_project_under_no_mark(tmp_path):
    """Review M1: inside a project (privacy.json or .git above), a path under no mark is refused (mark a folder
    first); outside every project its own folder holds the result (plan P6 rule 5)."""
    root = marked(tmp_path, ('/data/sub/', 'own'))
    text = refused('refused-out', private.result_dir, root / 'data' / 'people.csv', 'j7-1', ABSENT)
    assert 'mark its folder first' in text
    repo = tmp_path / 'repo'
    (repo / '.git').mkdir(parents=True)
    (repo / 'x.csv').write_text('a\n1\n', encoding='utf-8')
    refused('refused-out', private.result_dir, repo / 'x.csv', 'j7-1', ABSENT)
    source = outside_file(tmp_path)
    assert private.result_dir(source, 'j7-2', ABSENT) == source.parent / 'pi-out' / 'j7-2'


@pytest.mark.parametrize('marker', ['CLAUDE.md', 'AGENTS.md', '.claude/settings.json', '.claude/rules/sessions.md'])
def test_result_refused_in_a_claude_project_without_git(tmp_path, marker):
    """K1 N1: plan P9's markers make a project too: no .git, no privacy.json, under no mark -> refused (an unmarked
    pi-out/ there would be readable)."""
    folder = tmp_path / 'notes'
    (folder / marker).parent.mkdir(parents=True, exist_ok=True)
    (folder / marker).write_text('x\n', encoding='utf-8')
    (folder / 'data').mkdir()
    (folder / 'data' / 'x.csv').write_text('a\n1\n', encoding='utf-8')
    text = refused('refused-out', private.result_dir, folder / 'data' / 'x.csv', 'j7-1', ABSENT)
    assert 'mark its folder first' in text


def link_folder(link, target):
    """A folder link at `link` to `target` (inside tmp_path): a symlink where allowed, else (win32) a junction."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass
    if sys.platform == 'win32':
        made = subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)], capture_output=True, check=False)
        if made.returncode == 0:
            return
    pytest.skip('this machine makes no folder links (symlink and junction both refused)')


def test_out_through_link_into_mark_refused(tmp_path):
    """Review M3: --out through a link from an unmarked folder into a marked one is judged by its real path."""
    root = marked(tmp_path, ('/data/', 'restricted'))
    loose = tmp_path / 'loose'
    loose.mkdir()
    link_folder(loose / 'into', root / 'data')
    refused('refused-out', private.check_out, loose / 'into', ABSENT)  # the link itself
    refused('refused-out', private.check_out, loose / 'into' / 'handed', ABSENT)  # a folder to make under it
    (tmp_path / 'away').mkdir()
    link_folder(root / 'data' / 'away', tmp_path / 'away')  # the reverse: a marked path, real path unmarked
    refused('refused-out', private.check_out, root / 'data' / 'away', ABSENT)
    private.check_out(loose, ABSENT)


def test_result_through_link_judged_by_real_path(tmp_path):
    """Review M3: a source reached through a link lands its result beside its real marked folder; through a link into
    a project's unmarked folder it is refused (M1 on the real path)."""
    root = marked(tmp_path, ('/data/', 'own'))
    loose = tmp_path / 'loose'
    loose.mkdir()
    link_folder(loose / 'into', root / 'data')
    real = Path(os.path.realpath(root / 'data'))
    assert private.result_dir(loose / 'into' / 'people.csv', 'j7-1', ABSENT) == real / 'pi-out' / 'j7-1'
    (root / 'notes').mkdir()
    (root / 'notes' / 'a.csv').write_text('a\n1\n', encoding='utf-8')
    link_folder(loose / 'notes', root / 'notes')
    refused('refused-out', private.result_dir, loose / 'notes' / 'a.csv', 'j7-2', ABSENT)
    (tmp_path / 'away').mkdir()
    (tmp_path / 'away' / 'b.csv').write_text('a\n1\n', encoding='utf-8')
    link_folder(root / 'data' / 'away', tmp_path / 'away')  # the reverse: lexically marked wins
    assert private.result_dir(root / 'data' / 'away' / 'b.csv', 'j7-3', ABSENT) == root / 'data' / 'pi-out' / 'j7-3'
