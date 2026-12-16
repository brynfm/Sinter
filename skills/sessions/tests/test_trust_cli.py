"""`sessions.py store setup`, `store setup --update-helper` (j325 S1 T10), `trust`, `trust set|remove`, `privacy rules
set` (T11); spec D1, D2; plan R19, m6, m18; F7, F15.

The conftest refuses every honour seam, GIT, ELEVATE and the owner's answer (ANSWER) unless a test sets it: no real
ACL, registry, git history, UAC or terminal input. Stores, kits, state, Pi files, the accounts registry and projects
live under the temp folder. ELEVATE stands in for the helper: it reads the one change file the batch wrote (and, as
applying_helper, applies it with helper.py's own prepare)."""
import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path

import pytest

import outside_hook_privacy as privacy
import outside_hook_store as store_reader
import sessions
import sessions_pi_private as private
import sessions_pi_state as pi_state
import sessions_trust as trust
import sessions_trust_change as trust_change
import sessions_trust_cli as cli
import sessions_trust_floor as floor
from sessions_pi_local import PI_MODELS_FILE, LocalProvider
from sessions_pi_state import ModelEntry, Models
from test_trust_floor import ROOT_COMMIT, git_history, machine_store, new_repo
from test_trust_store import PROJECT, _sddl, config, honoured

pytestmark = pytest.mark.usefixtures('privacy_git')

KIT_TEXT = 'param($SelfText)\r\n\t# the kit helper, its full text\r\nexit 0\r\n'
ANCHOR = 36000  # Thursday 10:00 UTC: account key thu-1000
HELPER_PY = Path(__file__).resolve().parent.parent / 'skill' / 'store' / 'helper.py'


def terminal():
    """The owner's terminal env, read at call time after the fixtures: never the shell's config root."""
    return {name: value for name, value in os.environ.items() if name != 'CLAUDE_CODE_SESSION_ID'}


@pytest.fixture(autouse=True)
def on_windows_seams(monkeypatch):
    """The honour stubs (test_trust_store.honoured) are the win32 ones: the verbs judge as on Windows."""
    monkeypatch.setattr(floor, 'PLATFORM', 'win32')
    monkeypatch.setattr(trust_change, 'SYSTEM_FOLDERS', lambda: ('C:\\Windows', 'C:\\Windows\\System32'))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def state_folder():
    return floor.core.state_dir(floor.config_root(terminal()))


def released(monkeypatch, tmp_path, text=KIT_TEXT, recorded=True):
    """A kit helper.ps1 holding `text`; installed.json records its sha256 as the release hash (F6 shape), or null."""
    kit = tmp_path / 'kit'
    kit.mkdir(exist_ok=True)
    (kit / 'helper.ps1').write_bytes(text.encode('utf-8'))
    monkeypatch.setattr(floor, 'KIT', kit)
    state = state_folder()
    state.mkdir(parents=True, exist_ok=True)
    hashes = {'helper.ps1': sha(text.encode('utf-8')) if recorded else None, 'helper.py': None}
    (state / 'installed.json').write_text(json.dumps({'storeHelper': hashes}), encoding='utf-8')
    return hashes['helper.ps1']


def helper(monkeypatch, code=0):
    """ELEVATE as a helper exiting `code`: each batch it is handed, from the one change file in the state folder."""
    batches = []

    def elevate(argv, env):
        found = list((state_folder() / floor.CHANGE_FOLDER).glob('store-change-*.json'))
        assert len(found) == 1
        batches.append(json.loads(found[0].read_text(encoding='ascii'))['changes'])
        return code
    monkeypatch.setattr(trust_change, 'ELEVATE', elevate)
    return batches


def answers(monkeypatch, *said):
    asked, pending = [], list(said)

    def answer(question):
        asked.append(question)
        assert pending, f'asked more than the test answers: {question}'
        return pending.pop(0)
    monkeypatch.setattr(floor, 'ANSWER', answer)
    return asked


def run(capsys, *words, env=None):
    code = sessions.main(['store', *words], env=terminal() if env is None else env)
    out, err = capsys.readouterr()
    return code, out + err


def pi_entry(base_url, local=False, private_ok=False):
    """Sinter's Pi entry `box` (provider `lab`, model m1), with `local` a j272 record for `lab`; Pi's models.json
    beside. Its identity by the gate's own resolve (no hand-built fields)."""
    record = LocalProvider(name='lab', mode='always-on', base_url=base_url, alias='m1', key_file='key', start=(),
                           health_seconds=5, stop_grace_seconds=1, vram_gb=None, ram_gb=None, vram_measurable=False,
                           private_ok=private_ok, checksum='c') if local else None
    entry = ModelEntry('box', 'lab/m1', 'off', ('mechanical',), 1, (), '')
    pi_state.save_models(pi_state.state_dir(terminal()), Models({'box': entry}, {}, {'lab': record} if record else {}))
    data = {'providers': {'lab': {'baseUrl': base_url, 'api': 'openai-completions', 'models': [{'id': 'm1'}]}}}
    agent = private.sessions_pi_local.PI_AGENT_DIR
    agent.mkdir(parents=True, exist_ok=True)
    (agent / PI_MODELS_FILE).write_text(json.dumps(data), encoding='utf-8')
    fields, _ = private.resolve_entry('box', 'lab', 'm1', data, record)
    return privacy.identity_of(fields)


def tracked_account(plan):
    """A tracked Claude account (usage registry) on `plan`; its destination identity (F15 account_fields)."""
    stamp = '2026-12-12T09:00:00Z'
    account = {'anchor': ANCHOR, 'state': 'tracked', 'plan': plan, 'firstSeen': stamp, 'lastSeen': stamp, 'at': stamp}
    Path(os.environ['SINTER_ACCOUNTS']).write_text(json.dumps({'version': 1, 'accounts': [account]}), encoding='utf-8')
    return privacy.identity_of(trust.account_fields('claude', 'thu-1000'))


def changes(batch, kind):
    return [change for change in batch if change['kind'] == kind]


def default_rules():
    return json.loads(trust.RULES_DEFAULT_FILE.read_text(encoding='utf-8'))['rules']


def clone(tmp_path, name, entries):
    """Another clone of the project: `.git` (GIT answers the same root commit there) and privacy.json `entries`."""
    folder = tmp_path / name
    (folder / '.git').mkdir(parents=True)
    return config(folder, entries)


def listed(*roots):
    """The guard-paths list naming `roots`, as an earlier mark wrote it: setup's known roots."""
    floor.write_guard_paths(terminal(), roots)


def helper_module():
    spec = importlib.util.spec_from_file_location('store_helper_for_setup', HELPER_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def helper_prepares(store, batch):
    """helper.py's own prepare on the batch: raises Stale (exit 3) or Refused (exit 2) where it would."""
    helper_module().prepare(store, None, batch, None)


def applying_helper(monkeypatch, store):
    """ELEVATE as helper.py applying each batch to `store`: its own prepare (Stale -> exit 3, Refused -> exit 2), the
    files it would write written; the batches it was handed."""
    module, batches = helper_module(), []

    def elevate(argv, env):
        [found] = list((state_folder() / floor.CHANGE_FOLDER).glob('store-change-*.json'))
        batch = json.loads(found.read_text(encoding='ascii'))['changes']
        batches.append(batch)
        try:
            out = module.prepare(store, None, batch, None)
        except module.Stale:
            return 3
        except module.Refused:
            return 2
        for name, data in out.items():
            if data is None:
                (store / name).unlink()
            else:
                (store / name).parent.mkdir(exist_ok=True)
                (store / name).write_bytes(data)
        return 0
    monkeypatch.setattr(trust_change, 'ELEVATE', elevate)
    return batches


def main(capsys, *words, env=None):
    code = sessions.main(list(words), env=terminal() if env is None else env)
    out, err = capsys.readouterr()
    return code, out + err


def stored(fields, level, label):
    """A trust.json entry as the helper writes it: keyed by identity_of(fields)."""
    return {privacy.identity_of(fields): {'level': level, 'label': label, 'confirmedAt': '2026-12-12T09:00Z',
                                          'fields': json.loads(privacy.identity_json(fields))}}


@pytest.mark.parametrize('provider, billing', [('openai', 'key'), ('openai', 'plan'), ('openai-codex', 'plan')])
def test_d7_trust_fields_match_gate(monkeypatch, provider, billing):
    model = ModelEntry('box', provider + '/m', 'off', ('mechanical',), 1, (), '', billing)
    models = Models({'box': model}, {})
    data = {'providers': {provider: {'baseUrl': 'https://fixture.invalid/v1', 'api': 'api',
                                     'models': [{'id': 'm'}]}}}
    monkeypatch.setattr(private, '_pi_models', lambda _: data)
    fields = cli._pi_fields('pi:box', models)
    judged, _ = private.resolve_entry('box', provider, 'm', data, None, billing=billing)
    assert fields == judged and fields.billing == billing and fields.account is None
    monkeypatch.setattr(private, '_pi_models', lambda _: {})  # native, no explicit model destination
    with pytest.raises(private.PrivateRefused):
        cli._pi_fields('pi:box', models)


@pytest.mark.parametrize('billing', ['unknown', 'teams-premium', None, False, []])
def test_d7_unresolved_billing_never_becomes_key(monkeypatch, billing):
    model = ModelEntry('box', 'lab/m', 'off', ('mechanical',), 1, (), '', billing)
    monkeypatch.setattr(private, '_pi_models', lambda _: {
        'providers': {'lab': {'baseUrl': 'https://fixture.invalid/v1', 'api': 'api', 'models': [{'id': 'm'}]}}})
    with pytest.raises(private.PrivateRefused):
        cli._pi_fields('pi:box', Models({'box': model}, {}))


def test_d7_plan_advice_asks_even_on_a_default_host(monkeypatch, tmp_path):
    key = privacy.DestinationFields('pi', 'openai', 'http://127.0.0.1:8080/v1', 'api', ())
    plan = key._replace(billing='plan')
    defaults = tmp_path / 'defaults.json'
    defaults.write_text(json.dumps({'loopback': 'machine', 'plans': {'teams-premium': 'org'}}), encoding='utf-8')
    monkeypatch.setattr(cli, 'TRUST_DEFAULTS_FILE', defaults)
    assert trust.default_trust(key, None, defaults) == 'machine'
    assert trust.default_trust(trust.account_fields('claude', 'fixture'), 'teams-premium', defaults) == 'org'
    for fields in (plan, plan._replace(account='teams-premium'), plan._replace(billing='unknown')):
        for account_plan in (None, 'teams-premium'):
            assert trust.default_trust(fields, account_plan, defaults) is None
    assert trust.default_trust(key, 'teams-premium', defaults) is None
    monkeypatch.setattr(cli, '_destinations', lambda _: ([('pi:key', key, None), ('pi:plan', plan, None)], []))
    docs = {store_reader.TRUST_JSON: {'destinations': stored(key, 'machine', 'pi:key')}}
    questions = []
    monkeypatch.setattr(floor, 'ANSWER', lambda prompt: questions.append(prompt) or '')
    assert cli._trusts({}, docs) == ([], 1, 1)
    assert len(questions) == 1 and 'billing plan' in questions[0]
    monkeypatch.setattr(floor, 'ANSWER', lambda _: 'org')
    batch, held, skipped = cli._trusts({}, docs)
    assert (held, skipped) == (1, 0)
    assert batch == [trust_change.trust_change(plan, 'pi:plan', None, 'org')]


def test_d7_list_and_remove_keep_plan_and_key_distinct(monkeypatch, capsys):
    key = privacy.DestinationFields('pi', 'openai', 'https://fixture.invalid/v1', 'api', ())
    plan = key._replace(billing='plan')
    label = 'pi:box'
    identity = privacy.identity_of(plan)
    docs = {store_reader.TRUST_JSON: {'schema': 1, 'destinations': stored(key, 'machine', label)}}
    view = store_reader.TrustedStore(Path('unused'), 'win32')
    monkeypatch.setattr(view, 'files', lambda: {name: json.dumps(data).encode() for name, data in docs.items()})
    monkeypatch.setattr(view, '_read', lambda path: docs.get(path.name))
    monkeypatch.setattr(privacy, 'current_store', lambda _: view)
    monkeypatch.setattr(cli, '_destinations', lambda _: ([(label, plan, None)], []))
    assert cli._list({}) == 0
    text = capsys.readouterr().out
    assert identity[:12] in text and 'open (no entry) (billing plan)' in text and 'changed' in text
    assert 'fixture.invalid' not in text
    assert cli._labelled(docs, label, identity) == [trust_change.trust_change(key, label, 'machine', None)]
    docs[store_reader.TRUST_JSON]['destinations'] = stored(plan, 'org', label)
    assert cli._labelled(docs, label, privacy.identity_of(key)) == [trust_change.trust_change(plan, label, 'org', None)]


def box_fields():
    """Pi entry box's fields as they resolve now: the gate's own resolve (no hand-built fields)."""
    data = json.loads((private.sessions_pi_local.PI_AGENT_DIR / PI_MODELS_FILE).read_text(encoding='utf-8'))
    return private.resolve_entry('box', 'lab', 'm1', data, None)[0]


def unwritable_marker(monkeypatch):
    """The marker write fails after the helper applied the batch (a locked folder)."""
    def refuse(path, text):
        raise PermissionError(13, 'denied')
    monkeypatch.setattr(floor, '_write', refuse)


def test_account_fields_fixed_per_harness():
    """F15: a Claude account's fields are fixed, the account key set; other harnesses take no entry in S1."""
    fields = trust.account_fields('claude', 'thu-1000')
    assert (fields.harness, fields.account, fields.headers) == ('claude', 'thu-1000', ())
    assert fields == trust.account_fields('claude', 'thu-1000')
    for harness in ('antigravity', 'codex'):
        with pytest.raises(ValueError):
            trust.account_fields(harness, 'label')


def test_setup_terminal_only(monkeypatch, tmp_path, capsys):
    released(monkeypatch, tmp_path)
    session = {**terminal(), 'CLAUDE_CODE_SESSION_ID': 'abc'}
    for words in (['setup'], ['setup', '--update-helper']):
        code, said = run(capsys, *words, env=session)
        assert code != 0 and 'your own terminal' in said
    assert not (state_folder() / floor.CHANGE_FOLDER).exists()  # no change file, no launch (ELEVATE refuses)


def test_setup_one_batch_all_kinds(monkeypatch, tmp_path, capsys):
    store = machine_store(monkeypatch, tmp_path, rules=None)
    (store / 'trust.json').write_bytes(b'{not json')
    pi = pi_entry('http://127.0.0.1:8080/v1')
    account = tracked_account('teams-standard')
    repo = new_repo(Path.cwd())
    config(repo, [('data', 'personal')])
    git_history(monkeypatch)
    batches = helper(monkeypatch)
    code, said = run(capsys, 'setup')
    assert code == 0, said
    assert len(batches) == 1  # one batch, one admin prompt
    batch = batches[0]
    assert sorted({change['kind'] for change in batch}) == ['floor', 'floor-root', 'reset', 'rule', 'trust']
    assert {change['identity']: (change['label'], change['old'], change['new']) for change in changes(batch, 'trust')} \
        == {pi: ('pi:box', None, 'machine'), account: ('claude:thu-1000', None, 'org')}
    assert {change['level']: (change['old'], change['new']) for change in changes(batch, 'rule')} == \
        {level: (None, value) for level, value in default_rules().items()}
    assert changes(batch, 'reset') == [{'kind': 'reset', 'file': 'trust.json', 'oldSha256': sha(b'{not json')}]
    assert [(change['project'], change['new']) for change in changes(batch, 'floor-root')] == \
        [('git:' + ROOT_COMMIT, [os.path.realpath(repo)])]
    assert [(change['old'], change['new']) for change in changes(batch, 'floor')] == [(None, 'personal')]
    assert floor.guard_paths_file(terminal()).is_file()  # after the helper applied it
    assert 'own -> org' in said  # O1: the rules shown for confirmation


def test_setup_asks_lan_default(monkeypatch, tmp_path, capsys):
    released(monkeypatch, tmp_path)  # no store yet: the kit helper at the release hash
    lan = pi_entry('http://192.168.1.20:8080/v1', local=True, private_ok=True)
    asked = answers(monkeypatch, 'machine')
    batches = helper(monkeypatch)
    code, said = run(capsys, 'setup')
    assert code == 0, said
    assert len(asked) == 1 and 'local:lab' in asked[0]  # entry box resolves to the same identity: asked once
    assert '192.168.1.20:8080' in asked[0] and '/v1' not in asked[0]  # host:port only (review M6)
    assert [(change['identity'], change['label'], change['new']) for change in changes(batches[0], 'trust')] == \
        [(lan, 'local:lab', 'machine')]


def test_setup_refuses_machine_for_claude_account(monkeypatch, tmp_path, capsys):
    released(monkeypatch, tmp_path)
    account = tracked_account('max')  # the plan's row has no default: asked
    asked = answers(monkeypatch, 'machine', 'org')
    batches = helper(monkeypatch)
    code, said = run(capsys, 'setup')
    assert code == 0, said
    assert len(asked) == 2 and 'machine is refused' in said
    assert [(change['identity'], change['new']) for change in changes(batches[0], 'trust')] == [(account, 'org')]


def test_setup_machine_answers_alone_add_no_account_entry(monkeypatch, tmp_path, capsys):
    released(monkeypatch, tmp_path)
    tracked_account('pro')
    answers(monkeypatch, 'machine', 'machine', 'machine')
    batches = helper(monkeypatch)
    code, said = run(capsys, 'setup')
    assert code == 0, said
    assert changes(batches[0], 'trust') == []  # no entry: the account counts open


def test_setup_refuses_without_release_hash(monkeypatch, tmp_path, capsys):
    released(monkeypatch, tmp_path, recorded=False)
    tracked_account('max')  # would be asked: the refusal comes before any question (ANSWER refuses)
    code, said = run(capsys, 'setup')
    assert code != 0 and 'publish, install, then store setup' in said
    assert not (state_folder() / floor.CHANGE_FOLDER).exists()


def test_setup_offers_reset_for_unparseable_file(monkeypatch, tmp_path, capsys):
    store = machine_store(monkeypatch, tmp_path)
    (store / 'privacy-rules.json').write_bytes(b'[1, 2]')  # not an object
    (store / 'trust.json').write_bytes(b'{"schema": 1, "destinations": []}')  # parses, not the helper's shape
    (store / 'privacy-floor').mkdir()
    twice = b'{"schema": 1, "schema": 1, "project": "git:x", "roots": [], "marks": {}}'
    (store / 'privacy-floor' / 'git-x.json').write_bytes(twice)
    batches = helper(monkeypatch)
    code, said = run(capsys, 'setup')
    assert code == 0, said
    assert sorted((change['file'], change['oldSha256']) for change in changes(batches[0], 'reset')) == [
        ('privacy-floor/git-x.json', sha(twice)), ('privacy-rules.json', sha(b'[1, 2]')),
        ('trust.json', sha(b'{"schema": 1, "destinations": []}'))]
    assert 'reset' in said and '3 store file(s)' in said
    assert len(changes(batches[0], 'rule')) == len(default_rules())  # an unparseable rules file holds none


def test_setup_olds_are_what_the_helper_reads(monkeypatch, tmp_path, capsys):
    """T8 note: a stored value outside its set reads as absent to the helper, so setup sends `old: null` for it (and
    fills it); the helper's own prepare finds nothing stale in the batch."""
    pi = pi_entry('http://127.0.0.1:8080/v1')
    entry = {pi: {'level': 'superb', 'label': 'x', 'confirmedAt': '2026-12-12T09:00Z',
                  'fields': json.loads(privacy.identity_json(private.resolve_entry(
                      'box', 'lab', 'm1', json.loads((private.sessions_pi_local.PI_AGENT_DIR / PI_MODELS_FILE)
                                                     .read_text(encoding='utf-8')), None)[0]))}}
    store = machine_store(monkeypatch, tmp_path, trust=[entry], rules={'schema': 1, 'rules': {'own': 'bogus',
                                                                                              'personal': 'org'}})
    batches = helper(monkeypatch)
    code, said = run(capsys, 'setup')
    assert code == 0, said
    batch = batches[0]
    assert [(change['identity'], change['old'], change['new']) for change in changes(batch, 'trust')] == \
        [(pi, None, 'machine')]
    assert {change['level']: change['old'] for change in changes(batch, 'rule')} == {'own': None, 'restricted': None}
    spec = importlib.util.spec_from_file_location('store_helper_for_setup', HELPER_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.prepare(store, None, batch, None)  # raises Stale (exit 3) or Refused (exit 2) on a wrong old or reset


def test_setup_keeps_values_the_store_holds(monkeypatch, tmp_path, capsys):
    """Setup adds what the store lacks; a held rule or entry stays (trust set, privacy rules set change those)."""
    pi = pi_entry('http://127.0.0.1:8080/v1')
    data = json.loads((private.sessions_pi_local.PI_AGENT_DIR / PI_MODELS_FILE).read_text(encoding='utf-8'))
    fields = private.resolve_entry('box', 'lab', 'm1', data, None)[0]
    entry = {pi: {'level': 'open', 'label': 'pi:box', 'confirmedAt': '2026-12-12T09:00Z',
                  'fields': json.loads(privacy.identity_json(fields))}}
    machine_store(monkeypatch, tmp_path, trust=[entry])
    code, said = run(capsys, 'setup')  # ELEVATE refuses: nothing to launch
    assert code == 0, said
    assert 'nothing to add' in said
    assert 'with marks found: each confirmed, or said above why not' in said  # T10 R1 N3: not all confirmed


def test_update_helper_change_carries_full_text(monkeypatch, tmp_path, capsys):
    release = released(monkeypatch, tmp_path)
    machine_store(monkeypatch, tmp_path)  # holds helper.ps1 `exit 0`, honoured and at its helper.sha256
    batches = helper(monkeypatch)
    code, said = run(capsys, 'setup', '--update-helper')
    assert code == 0, said
    assert batches == [[{'kind': 'helper-update', 'oldSha256': sha(b'exit 0\n'), 'newSha256': release,
                         'text': KIT_TEXT}]]


def test_update_helper_nothing_to_update(monkeypatch, tmp_path, capsys):
    """Review M6: the store's helper already the release's: nothing launched (ELEVATE refuses), nothing offered."""
    released(monkeypatch, tmp_path)
    store = machine_store(monkeypatch, tmp_path)
    (store / 'helper.ps1').write_bytes(KIT_TEXT.encode('utf-8'))
    config(new_repo(Path.cwd()), [('/data/', 'own')])  # an unconfirmed mark: still no question (ANSWER refuses)
    code, said = run(capsys, 'setup', '--update-helper')
    assert code == 0 and 'nothing to update' in said


def test_update_helper_without_store_helper_sends_old_null(monkeypatch, tmp_path, capsys):
    """Review M6: no store helper yet: `oldSha256` null, the kit helper at the release hash carries the prompt."""
    release = released(monkeypatch, tmp_path)
    batches = helper(monkeypatch)
    code, said = run(capsys, 'setup', '--update-helper')
    assert code == 0, said
    assert batches == [[{'kind': 'helper-update', 'oldSha256': None, 'newSha256': release, 'text': KIT_TEXT}]]
    assert '(none)' in said


def test_update_helper_offers_unconfirmed_marks(monkeypatch, tmp_path, capsys):
    """Spec D2 l.201-202 (review M1): the helper update is an elevated verb: it offers this repo's unconfirmed marks
    (Q-B, skippable); taken, they join its one admin prompt and the minted marker follows the helper's yes."""
    released(monkeypatch, tmp_path)
    store = machine_store(monkeypatch, tmp_path)
    repo = config(new_repo(Path.cwd()), [('/data/', 'own')])
    git_history(monkeypatch, commits=None)  # no commit yet: a marker id is minted for the floor
    batches = helper(monkeypatch)
    asked = answers(monkeypatch, 'n')
    code, said = run(capsys, 'setup', '--update-helper')
    assert code == 0, said
    assert len(asked) == 1 and [change['kind'] for change in batches[0]] == ['helper-update']
    assert not (repo / floor.MARKER).exists()
    asked = answers(monkeypatch, 'y')
    code, said = run(capsys, 'setup', '--update-helper')  # the stub applied nothing: the store helper is still old
    assert code == 0, said
    assert len(asked) == 1 and [change['kind'] for change in batches[1]] == ['helper-update', 'floor-root', 'floor']
    real = os.path.realpath(repo)
    assert changes(batches[1], 'floor')[0] | {'project': ''} == {'kind': 'floor', 'project': '', 'root': real,
                                                                 'path': '/data/', 'old': None, 'new': 'own'}
    minted = changes(batches[1], 'floor-root')[0]['project']
    assert (repo / floor.MARKER).read_text(encoding='utf-8').strip() == minted
    assert floor.guard_paths_file(terminal()).is_file()
    # T10 R1 N1: the mixed batch passes helper.py's own prepare; it checks oldSha256 against its own name, so the
    # store holds the same bytes as helper.py too
    (store / 'helper.py').write_bytes((store / 'helper.ps1').read_bytes())
    helper_prepares(store, batches[1])


def test_windows_helper_not_built_refusals(monkeypatch, tmp_path, capsys):
    """Kit without helper.ps1: setup, --update-helper and a change verb say the helper is not built yet, never the
    publish-install-setup loop; nothing written."""
    released(monkeypatch, tmp_path, recorded=False)
    (floor.KIT / 'helper.ps1').unlink()
    for words in (('setup',), ('setup', '--update-helper')):
        code, said = run(capsys, *words)
        assert code != 0 and 'Windows store helper is not built yet' in said and 'publish' not in said, said
    code, said = main(capsys, 'privacy', 'rules', 'set', 'own', 'machine')
    assert code != 0 and 'Windows store helper is not built yet' in said and 'store setup' not in said, said
    assert not (state_folder() / floor.CHANGE_FOLDER).exists()


def test_update_helper_refuses_unreleased_kit(monkeypatch, tmp_path, capsys):
    released(monkeypatch, tmp_path)
    (floor.KIT / 'helper.ps1').write_bytes(b'exit 0 # edited after the release\n')
    code, said = run(capsys, 'setup', '--update-helper')
    assert code != 0 and 'not the recorded release hash' in said
    released(monkeypatch, tmp_path, recorded=False)
    code, said = run(capsys, 'setup', '--update-helper')
    assert code != 0 and 'publish, install, then store setup' in said
    assert not (state_folder() / floor.CHANGE_FOLDER).exists()


def test_declined_prompt_writes_no_project_file(monkeypatch, tmp_path, capsys):
    released(monkeypatch, tmp_path)
    repo = new_repo(Path.cwd())
    config(repo, [('data', 'restricted')])
    git_history(monkeypatch, commits=None)  # no commit yet: a marker id is minted for the floor
    before = (repo / privacy.CONFIG).read_bytes()
    batches = helper(monkeypatch, code=1)
    code, said = run(capsys, 'setup')
    assert code == 1 and len(batches) == 1, said
    assert [change['project'][:len('marker:')] for change in changes(batches[0], 'floor-root')] == ['marker:']
    assert not (repo / floor.MARKER).exists()
    assert (repo / privacy.CONFIG).read_bytes() == before
    assert not floor.guard_paths_file(terminal()).exists()


def test_applied_setup_writes_the_minted_marker(monkeypatch, tmp_path, capsys):
    released(monkeypatch, tmp_path)
    repo = new_repo(Path.cwd())
    config(repo, [('data', 'restricted')])
    git_history(monkeypatch, commits=None)
    batches = helper(monkeypatch)
    code, said = run(capsys, 'setup')
    assert code == 0, said
    minted = changes(batches[0], 'floor-root')[0]['project']
    assert (repo / floor.MARKER).read_text(encoding='utf-8').strip() == minted


def test_store_files_by_change_file_name(monkeypatch, tmp_path):
    """T5's reader names each honoured store file as a change file does; `shaped` is the helper's parse."""
    root = machine_store(monkeypatch, tmp_path)
    (root / 'privacy-floor').mkdir()
    (root / 'privacy-floor' / 'p.json').write_bytes(b'{"schema": 1, "project": "git:x", "roots": [], "marks": {}}')
    found = store_reader.open_store(root, 'win32').files()
    assert sorted(found) == ['privacy-floor/p.json', 'privacy-rules.json']
    assert trust_change.shaped('privacy-floor/p.json', found['privacy-floor/p.json']) is not None
    assert trust_change.shaped('trust.json', b'{"schema": 1, "destinations": {}}') == {'schema': 1, 'destinations': {}}
    for name, data in (('trust.json', b'{"schema": 1}'), ('privacy-rules.json', b'{"schema": true, "rules": {}}'),
                       ('privacy-floor/p.json', b'{"schema": 1, "project": "x", "roots": [1], "marks": {}}')):
        assert trust_change.shaped(name, data) is None


@pytest.mark.parametrize('second', [[('/b/', 'restricted')], [('/a/', 'own')]], ids=['differing', 'identical'])
def test_setup_pins_two_clones_of_one_project(monkeypatch, tmp_path, capsys, second):
    """Review I1: two clones of one project, the store holding none of it: one floor-root pinning both, each mark
    confirmed at a root that floor-root pins; the batch passes the helper's own prepare."""
    store = machine_store(monkeypatch, tmp_path)
    repo = config(new_repo(Path.cwd()), [('/a/', 'own')])
    other = clone(tmp_path, 'clone-b', second)
    listed(other)
    git_history(monkeypatch)
    batches = helper(monkeypatch)
    code, said = run(capsys, 'setup')
    assert code == 0, said
    first, real = os.path.realpath(repo), os.path.realpath(other)
    assert changes(batches[0], 'floor-root') == [{'kind': 'floor-root', 'project': PROJECT, 'old': None,
                                                  'new': [first, real]}]
    expected = [(first, '/a/', 'own')] + ([(real, '/b/', 'restricted')] if second[0][0] == '/b/' else [])
    assert [(change['root'], change['path'], change['new']) for change in changes(batches[0], 'floor')] == expected
    helper_prepares(store, batches[0])


def test_setup_pins_new_clones_beside_a_recorded_root(monkeypatch, tmp_path, capsys):
    """Review I1 variant: the store holds the project at this repo; two new clones join one floor-root."""
    repo = config(new_repo(Path.cwd()), [('/a/', 'own')])
    first = os.path.realpath(repo)
    store = machine_store(monkeypatch, tmp_path, floors=[(PROJECT, [Path(first)], {'/a/': 'own'})])
    clones = [clone(tmp_path, 'clone-b', [('/b/', 'own')]), clone(tmp_path, 'clone-c', [('/c/', 'own')])]
    listed(*clones)
    git_history(monkeypatch)
    batches = helper(monkeypatch)
    code, said = run(capsys, 'setup')
    assert code == 0, said
    reals = [os.path.realpath(folder) for folder in clones]
    assert changes(batches[0], 'floor-root') == [{'kind': 'floor-root', 'project': PROJECT, 'old': [first],
                                                  'new': [first, *reals]}]
    assert [(change['root'], change['path']) for change in changes(batches[0], 'floor')] == \
        [(reals[0], '/b/'), (reals[1], '/c/')]
    helper_prepares(store, batches[0])


def test_setup_known_roots_once_by_real_path(monkeypatch, tmp_path, capsys):
    """Review M6: known roots = this repo, the guard-paths list, the store's floor roots; one project each, however
    often found. A project only the store names (a marker id, pinned there) is found too."""
    repo = config(new_repo(Path.cwd()), [('/data/', 'own'), ('/notes/', 'own')])
    first = os.path.realpath(repo)
    listed(repo)  # before the store exists: the list names this repo only
    elsewhere = config(tmp_path / 'elsewhere', [('/secret/', 'restricted')])
    marker = 'marker:' + 'd' * 32
    (elsewhere / floor.MARKER).write_text(marker + '\n', encoding='utf-8')
    second = os.path.realpath(elsewhere)
    machine_store(monkeypatch, tmp_path, floors=[(PROJECT, [Path(first)], {'/data/': 'own'}),
                                                 (marker, [Path(second)], {})])
    git_history(monkeypatch)
    batches = helper(monkeypatch)
    code, said = run(capsys, 'setup')
    assert code == 0, said
    assert said.count('join the admin prompt') == 2 and changes(batches[0], 'floor-root') == []
    assert [(change['project'], change['root'], change['path']) for change in changes(batches[0], 'floor')] == \
        [(PROJECT, first, '/notes/'), (marker, second, '/secret/')]


def test_setup_enter_adds_no_entry_and_says_skipped(monkeypatch, tmp_path, capsys):
    """Review M4, M6: Enter adds no trust entry; the nothing-to-add line counts it as skipped (never as held) and says
    how a project marked elsewhere is found."""
    machine_store(monkeypatch, tmp_path)  # holds a rule for every level
    tracked_account('max')  # the plan's row has no default: asked
    asked = answers(monkeypatch, '')
    code, said = run(capsys, 'setup')  # nothing to launch: ELEVATE refuses
    assert code == 0, said
    assert len(asked) == 1 and 'nothing to add' in said
    assert '0 held' in said and '1 skipped' in said and 'everything found' not in said
    assert '0 project(s)' in said and 'privacy confirm' in said and 'in its folder' in said


def test_setup_marker_unwritten_says_the_store_changed(monkeypatch, tmp_path, capsys):
    """Review M5: the helper applied the batch, the minted marker cannot be written: said as applied (never as
    nothing changed), the guard paths still written, exit 2."""
    released(monkeypatch, tmp_path)
    repo = config(new_repo(Path.cwd()), [('/data/', 'restricted')])
    git_history(monkeypatch, commits=None)
    batches = helper(monkeypatch)
    unwritable_marker(monkeypatch)
    code, said = run(capsys, 'setup')
    assert code == 2 and len(batches) == 1, said
    assert floor.MARKER_UNWRITTEN.split('{')[0] in said and 'PermissionError' in said and 'nothing changed' not in said
    assert not (repo / floor.MARKER).exists() and floor.guard_paths_file(terminal()).is_file()


def test_setup_uses_only_public_floor_functions():
    """Review M2: setup reuses sessions_trust_floor by its public names; no copy of its repo lookup."""
    tree = ast.parse(Path(cli.__file__).read_text(encoding='utf-8'))
    names = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
             and isinstance(node.value, ast.Name) and node.value.id == 'floor'}
    assert sorted(name for name in names if name.startswith('_')) == []
    assert 'repo_top' not in {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}


# -- trust, trust set|remove, privacy rules set (T11) -------------------------------------------------------------------


def test_trust_set_builds_one_change(monkeypatch, tmp_path, capsys):
    """`trust set DEST LEVEL`: one `trust` change (identity by the gate's resolve, label DEST, old = what the store
    holds) in one admin prompt; the store re-read after it; the same level again launches nothing."""
    pi = pi_entry('http://127.0.0.1:8080/v1')
    store = machine_store(monkeypatch, tmp_path)
    batches = applying_helper(monkeypatch, store)
    code, said = main(capsys, 'trust', 'set', 'pi:box', 'org')
    assert code == 0, said
    assert [[(change['kind'], change['identity'], change['label'], change['old'], change['new'])
             for change in batch] for batch in batches] == [[('trust', pi, 'pi:box', None, 'org')]]
    assert store_reader.open_store(store, 'win32').trust_for_identity(pi) == 'org'
    assert pi[:12] in said and '127.0.0.1' not in said
    code, said = main(capsys, 'trust', 'set', 'pi:box', 'machine')
    assert code == 0, said
    assert [(change['old'], change['new']) for change in batches[1]] == [('org', 'machine')]
    code, said = main(capsys, 'trust', 'set', 'pi:box', 'machine')
    assert code == 0 and 'nothing to change' in said and len(batches) == 2


def test_trust_set_identity_equals_gate_identity(monkeypatch, tmp_path, capsys, deny_settings):
    """I12, R7: `trust set pi:box` and the D23 gate resolve entry box one way (resolve_entry, the j272 record's start
    and keyless included): the entry the helper writes is the one the gate finds."""
    pi_entry('http://127.0.0.1:8080/v1', local=True)
    store = machine_store(monkeypatch, tmp_path)
    batches = applying_helper(monkeypatch, store)
    code, said = main(capsys, 'trust', 'set', 'pi:box', 'machine')
    assert code == 0, said
    source = tmp_path / 'outside' / 'people.csv'  # under no mark: restricted, its rule machine
    source.parent.mkdir()
    source.write_text('name\nA\n', encoding='utf-8')
    gated = private.gate(source, 'box', pi_state.state_dir(terminal()), privacy.current_store('win32'), deny_settings)
    assert privacy.identity_of(gated.fields) == batches[0][0]['identity']
    assert gated.trust == 'machine'


def test_trust_set_machine_refused_for_accounts(monkeypatch, tmp_path, capsys):
    """Spec D1 N-m7: `machine` refused for a Claude account before any prompt; `ag:` and `codex:` take no entry in S1
    (F15). T3 M2: refused by the account's harness, never by a name: a Pi entry may be `machine`."""
    pi = pi_entry('http://127.0.0.1:8080/v1')
    tracked_account('max')
    store = machine_store(monkeypatch, tmp_path)
    batches = applying_helper(monkeypatch, store)
    code, said = main(capsys, 'trust', 'set', 'claude:thu-1000', 'machine')
    assert code != 0 and 'machine is refused for a claude account' in said
    for destination in ('ag:work', 'codex:work'):
        code, said = main(capsys, 'trust', 'set', destination, 'org')
        assert code != 0 and 'only Claude accounts' in said, said
    assert batches == []
    code, said = main(capsys, 'trust', 'set', 'pi:box', 'machine')
    assert code == 0, said
    assert [(change['identity'], change['new']) for change in batches[0]] == [(pi, 'machine')]


def test_trust_set_claude_account_by_account_fields(monkeypatch, tmp_path, capsys):
    """F15: `claude:<account key>` = a tracked account's fixed fields (account_fields, as store setup); a key the
    registry does not track is refused."""
    account = tracked_account('max')
    store = machine_store(monkeypatch, tmp_path)
    batches = applying_helper(monkeypatch, store)
    code, said = main(capsys, 'trust', 'set', 'claude:thu-1000', 'org')
    assert code == 0, said
    assert [(change['identity'], change['label'], change['new']) for change in batches[0]] == \
        [(account, 'claude:thu-1000', 'org')]
    code, said = main(capsys, 'trust', 'set', 'claude:fri-0900', 'org')
    assert code != 0 and 'no tracked Claude account' in said and len(batches) == 1


def test_trust_set_from_session_refused(monkeypatch, tmp_path, capsys):
    """Terminal-only verbs: from a session every set, remove and rules change is refused before anything is read."""
    released(monkeypatch, tmp_path)
    pi_entry('http://127.0.0.1:8080/v1')
    machine_store(monkeypatch, tmp_path)
    session = {**terminal(), 'CLAUDE_CODE_SESSION_ID': 'abc'}
    for words in (['trust', 'set', 'pi:box', 'org'], ['trust', 'remove', 'pi:box'],
                  ['privacy', 'rules', 'set', 'own', 'org']):
        code, said = main(capsys, *words, env=session)
        assert code != 0 and 'your own terminal' in said, words
    assert not (state_folder() / floor.CHANGE_FOLDER).exists()  # no change file, no launch (ELEVATE refuses)


def test_trust_list_marks_changed_fields(monkeypatch, tmp_path, capsys):
    """`trust` (any caller): each destination's name, identity's first 12 hex, level; `changed` where the entry its
    name was confirmed under holds other fields than resolve now. No URL or path printed."""
    pi_entry('https://models.example.org/v1')
    before = box_fields()
    account = tracked_account('teams-standard')
    machine_store(monkeypatch, tmp_path, trust=[stored(before, 'org', 'pi:box'),
                                                stored(trust.account_fields('claude', 'thu-1000'), 'org',
                                                       'claude:thu-1000')])
    now = pi_entry('https://other.example.org/v1')
    session = {**terminal(), 'CLAUDE_CODE_SESSION_ID': 'abc'}  # a read: sessions may list
    code, said = main(capsys, 'trust', env=session)
    assert code == 0, said
    rows = {line.split()[0]: line for line in said.splitlines() if line.split()}
    assert now[:12] in rows['pi:box'] and 'changed' in rows['pi:box'] and ' open' in rows['pi:box']
    assert account[:12] in rows['claude:thu-1000'] and ' org' in rows['claude:thu-1000']
    assert 'changed' not in rows['claude:thu-1000']
    assert 'example.org' not in said and str(tmp_path) not in said and 'http' not in said


def test_trust_list_without_store(monkeypatch, tmp_path, capsys):
    pi = pi_entry('http://127.0.0.1:8080/v1')
    code, said = main(capsys, 'trust')
    assert code == 0, said
    assert 'no trusted machine store' in said and pi[:12] in said
    assert 'pi run --private' in said and 'PRIV S4' in said  # review M1: S4's local entries pass


def test_rules_set_lower_shown_first(monkeypatch, tmp_path, capsys):
    """`privacy rules set LEVEL TRUST` (F7): one `rule` change, old = the stored rule. A lowering is said before the
    prompt and shown first in the admin prompt, ahead of the offered marks; the store re-read after it."""
    store = machine_store(monkeypatch, tmp_path)  # restricted -> machine
    config(new_repo(Path.cwd()), [('/data/', 'own')])
    git_history(monkeypatch)
    answers(monkeypatch, 'y')
    batches = applying_helper(monkeypatch, store)
    code, said = main(capsys, 'privacy', 'rules', 'set', 'restricted', 'org')
    assert code == 0, said
    assert changes(batches[0], 'rule') == [{'kind': 'rule', 'level': 'restricted', 'old': 'machine', 'new': 'org'}]
    assert [change['kind'] for change in trust_change.display_order(batches[0])] == ['rule', 'floor-root', 'floor']
    console = trust_change.render_lines(batches[0])
    assert console[1].startswith('[1/3] lowers protection: rule for restricted data: machine -> org')
    assert said.index('lowers protection') < said.index('shown in the admin prompt')
    assert store_reader.open_store(store, 'win32').rule_for('restricted') == 'org'


def test_unconfirmed_marks_offered_in_batch(monkeypatch, tmp_path, capsys):
    """Spec D2 (Q-B): `trust set` is an elevated verb: it offers this repo's unconfirmed marks, skippable; taken, they
    join its one admin prompt."""
    pi_entry('http://127.0.0.1:8080/v1')
    store = machine_store(monkeypatch, tmp_path)
    config(new_repo(Path.cwd()), [('/data/', 'own')])
    git_history(monkeypatch)
    batches = applying_helper(monkeypatch, store)
    asked = answers(monkeypatch, 'n')
    code, said = main(capsys, 'trust', 'set', 'pi:box', 'org')
    assert code == 0, said
    assert len(asked) == 1 and [change['kind'] for change in batches[0]] == ['trust']
    asked = answers(monkeypatch, 'y')
    code, said = main(capsys, 'trust', 'set', 'pi:box', 'machine')
    assert code == 0, said
    assert len(asked) == 1 and [change['kind'] for change in batches[1]] == ['trust', 'floor-root', 'floor']
    assert floor.guard_paths_file(terminal()).is_file()


def test_change_olds_are_raw_stored_values(monkeypatch, tmp_path, capsys):
    """T8 note, T10 C1/M7: `old` = the stored value as the helper reads it, never a normalised one: outside its set ->
    null. helper.py's own prepare (the applying stub) finds nothing stale."""
    pi_entry('http://127.0.0.1:8080/v1')
    rules = {'schema': 1, 'rules': {'own': 'ORG', 'personal': 'org', 'restricted': 'machine'}}
    store = machine_store(monkeypatch, tmp_path, trust=[stored(box_fields(), 'Org', 'pi:box')], rules=rules)
    batches = applying_helper(monkeypatch, store)
    code, said = main(capsys, 'trust', 'set', 'pi:box', 'org')
    assert code == 0, said
    assert [change['old'] for change in batches[0]] == [None]
    code, said = main(capsys, 'privacy', 'rules', 'set', 'own', 'org')
    assert code == 0, said
    assert batches[1] == [{'kind': 'rule', 'level': 'own', 'old': None, 'new': 'org'}]


def test_trust_remove_builds_trust_remove(monkeypatch, tmp_path, capsys):
    """`trust remove DEST`: a `trust-remove` with the stored level as old; the destination counts open after it;
    nothing held -> nothing launched."""
    pi_entry('http://127.0.0.1:8080/v1')
    fields = box_fields()
    pi = privacy.identity_of(fields)
    store = machine_store(monkeypatch, tmp_path, trust=[stored(fields, 'org', 'pi:box')])
    batches = applying_helper(monkeypatch, store)
    code, said = main(capsys, 'trust', 'remove', 'pi:box')
    assert code == 0, said
    assert [(change['kind'], change['identity'], change['old'], 'new' in change) for change in batches[0]] == \
        [('trust-remove', pi, 'org', False)]
    assert store_reader.open_store(store, 'win32').trust_for_identity(pi) == 'open'
    code, said = main(capsys, 'trust', 'remove', 'pi:box')
    assert code == 0 and 'nothing to remove' in said and len(batches) == 1


def test_kit_chosen_over_mismatched_store_helper_adds_helper_update(monkeypatch, tmp_path, capsys):
    """T6 note: R19 picks the kit helper when the store's no longer matches its helper.sha256; a kit helper applies a
    batch only with a helper-update to itself, so the batch carries one (old = the store helper's bytes)."""
    release = released(monkeypatch, tmp_path)
    pi = pi_entry('http://127.0.0.1:8080/v1')
    store = machine_store(monkeypatch, tmp_path)
    (store / 'helper.ps1').write_bytes(b'exit 0 # changed\n')
    batches = helper(monkeypatch)  # applies nothing: the re-read finds the old level
    code, said = main(capsys, 'trust', 'set', 'pi:box', 'org')
    assert batches == [[{'kind': 'helper-update', 'oldSha256': sha(b'exit 0 # changed\n'), 'newSha256': release,
                         'text': KIT_TEXT}, changes(batches[0], 'trust')[0]]]
    assert changes(batches[0], 'trust')[0]['identity'] == pi
    assert code == 1 and f'the store reads pi:box {pi[:12]} as open' in said
    assert 'reads trust:' not in said  # review M5: no doubled prefix


def test_setup_and_floor_verbs_add_helper_update_when_kit_chosen(monkeypatch, tmp_path, capsys):
    """T11 C2: store setup and the floor verbs carry the kit's helper-update too, as the trust verbs do."""
    release = released(monkeypatch, tmp_path)
    store = machine_store(monkeypatch, tmp_path)
    (store / 'helper.ps1').write_bytes(b'exit 0 # changed\n')
    repo = new_repo(Path.cwd())
    config(repo, [('/data/', 'own')])
    git_history(monkeypatch)
    batches = helper(monkeypatch)  # applies nothing: the mark stays unconfirmed for the second verb
    run(capsys, 'setup')
    main(capsys, 'privacy', 'confirm')
    assert len(batches) == 2, batches
    for batch in batches:
        assert batch[0]['kind'] == 'helper-update' and batch[0]['newSha256'] == release
        assert [change['kind'] for change in batch].count('helper-update') == 1
        assert 'floor' in [change['kind'] for change in batch]


def test_trust_changes_need_a_trusted_store(monkeypatch, tmp_path, capsys):
    released(monkeypatch, tmp_path)
    pi_entry('http://127.0.0.1:8080/v1')
    for words in (['trust', 'set', 'pi:box', 'org'], ['trust', 'remove', 'pi:box'],
                  ['privacy', 'rules', 'set', 'own', 'org']):
        code, said = main(capsys, *words)
        assert code != 0 and 'store setup' in said, words
    assert not (state_folder() / floor.CHANGE_FOLDER).exists()


# -- T11 fix round 1 (review I1, C1 ruling b, M1-M6) -------------------------------------------------------------------

def rows_starting(said, start):
    return [line for line in said.splitlines() if line.startswith(start)]


def test_trust_set_clears_changed_mark(monkeypatch, tmp_path, capsys):
    """Review I1: the command a `changed` row prints clears it. `trust set DEST LEVEL` also removes the entry labelled
    DEST at the old identity in its one batch (each identity's 12 hex said before the prompt); helper.py's own
    prepare applies the batch (nothing stale, nothing refused)."""
    pi_entry('https://models.example.org/v1')
    before = box_fields()
    old = privacy.identity_of(before)
    store = machine_store(monkeypatch, tmp_path, trust=[stored(before, 'org', 'pi:box')])
    now = pi_entry('https://other.example.org/v1')
    code, said = main(capsys, 'trust')
    assert code == 0 and 'changed' in said and 'sessions.py trust set pi:box LEVEL' in said, said
    batches = applying_helper(monkeypatch, store)
    code, said = main(capsys, 'trust', 'set', 'pi:box', 'org')
    assert code == 0, said
    assert [(change['kind'], change['identity'], change['label'], change['old']) for change in batches[0]] == \
        [('trust', now, 'pi:box', None), ('trust-remove', old, 'pi:box', 'org')]
    assert now[:12] in said and old[:12] in said
    reader = store_reader.open_store(store, 'win32')
    assert (reader.trust_for_identity(now), reader.trust_for_identity(old)) == ('org', 'open')
    code, said = main(capsys, 'trust')
    assert code == 0 and 'changed' not in said and old[:12] not in said, said


def test_trust_list_changed_only_without_current_entry(monkeypatch, tmp_path, capsys):
    """Review I1: `changed` only when DEST's current identity has no entry and one labelled DEST sits at another. An
    entry labelled DEST beside a confirmed current one, and each older one past the first, is its own row: none
    silent."""
    pi_entry('https://a.example.org/v1')
    first = box_fields()
    pi_entry('https://b.example.org/v1')
    second = box_fields()
    now = pi_entry('https://c.example.org/v1')
    older = sorted([privacy.identity_of(first), privacy.identity_of(second)])
    machine_store(monkeypatch, tmp_path, trust=[stored(first, 'org', 'pi:box'), stored(second, 'org', 'pi:box')])
    code, said = main(capsys, 'trust')
    assert code == 0, said
    [row] = rows_starting(said, 'pi:box')
    [own] = rows_starting(said, '"pi:box"')
    assert 'changed' in row and now[:12] in row
    assert sorted([row.split('other fields (')[1][:12], own.split()[1]]) == [key[:12] for key in older]
    machine_store(monkeypatch, tmp_path, trust=[stored(first, 'org', 'pi:box'), stored(second, 'org', 'pi:box'),
                                                stored(box_fields(), 'machine', 'pi:box')])
    code, said = main(capsys, 'trust')
    assert code == 0, said
    [row] = rows_starting(said, 'pi:box')
    assert now[:12] in row and ' machine' in row and 'changed' not in row
    assert sorted(line.split()[1] for line in rows_starting(said, '"pi:box"')) == [key[:12] for key in older]


def test_trust_remove_removes_entries_labelled_dest(monkeypatch, tmp_path, capsys):
    """C1 ruling (b): `trust remove DEST` removes the entry at DEST's current identity and each one labelled DEST at
    another, in one batch (each identity's 12 hex said); helper.py's own prepare applies it."""
    pi_entry('https://a.example.org/v1')
    before = box_fields()
    old = privacy.identity_of(before)
    now = pi_entry('https://c.example.org/v1')
    store = machine_store(monkeypatch, tmp_path, trust=[stored(before, 'org', 'pi:box'),
                                                        stored(box_fields(), 'machine', 'pi:box')])
    batches = applying_helper(monkeypatch, store)
    code, said = main(capsys, 'trust', 'remove', 'pi:box')
    assert code == 0, said
    assert [(change['kind'], change['identity'], change['old']) for change in batches[0]] == \
        [('trust-remove', now, 'machine'), ('trust-remove', old, 'org')]
    assert json.loads((store / 'trust.json').read_text(encoding='utf-8'))['destinations'] == {}
    assert now[:12] in said and old[:12] in said


def test_trust_remove_by_label_keeps_other_labels(monkeypatch, tmp_path, capsys):
    """T11 R1 N1: a label-only removal (DEST gone) leaves an entry labelled otherwise in place."""
    pi_entry('http://127.0.0.1:8080/v1')
    gone = box_fields()._replace(base_url='http://127.0.0.1:9999/v1')
    kept = box_fields()._replace(base_url='http://127.0.0.1:9998/v1')
    store = machine_store(monkeypatch, tmp_path, trust=[stored(gone, 'org', 'pi:gone'), stored(kept, 'org', 'pi:other')])
    batches = applying_helper(monkeypatch, store)
    code, said = main(capsys, 'trust', 'remove', 'pi:gone')
    assert code == 0, said
    assert [change['identity'] for change in batches[0]] == [privacy.identity_of(gone)]
    held = json.loads((store / 'trust.json').read_text(encoding='utf-8'))['destinations']
    assert list(held) == [privacy.identity_of(kept)] and held[privacy.identity_of(kept)]['label'] == 'pi:other'


@pytest.mark.parametrize('destination', ['pi:gone', 'local:gone', 'claude:fri-0900'])
def test_trust_remove_unresolvable_destination_by_label(monkeypatch, tmp_path, capsys, destination):
    """Review M3: DEST that no longer resolves (Pi entry gone, local provider removed) -> its entries removed by label;
    `claude:` needs no tracked account (its fields are fixed: account_fields)."""
    pi_entry('http://127.0.0.1:8080/v1')
    tracked_account('max')  # thu-1000 tracked; fri-0900 not
    if destination.startswith('claude:'):
        fields = trust.account_fields('claude', 'fri-0900')
    else:
        fields = box_fields()._replace(base_url='http://127.0.0.1:9999/v1')
    gone = privacy.identity_of(fields)
    store = machine_store(monkeypatch, tmp_path, trust=[stored(fields, 'org', destination)])
    batches = applying_helper(monkeypatch, store)
    code, said = main(capsys, 'trust', 'remove', destination)
    assert code == 0, said
    assert [(change['kind'], change['identity'], change['label']) for change in batches[0]] == \
        [('trust-remove', gone, destination)]
    assert store_reader.open_store(store, 'win32').trust_for_identity(gone) == 'open'


def test_trust_changes_point_untrusted_store_to_check(monkeypatch, tmp_path, capsys):
    """Review M2: a store folder failing the honour check -> `sessions.py check` says why; store setup refuses to
    adopt such a folder (P-C1), so the line never sends the owner there."""
    pi_entry('http://127.0.0.1:8080/v1')
    root = machine_store(monkeypatch, tmp_path)
    honoured(monkeypatch, root, root_sddl=_sddl('user_created.txt'))
    for words in (['trust', 'set', 'pi:box', 'org'], ['trust', 'remove', 'pi:box'],
                  ['privacy', 'rules', 'set', 'own', 'org']):
        code, said = main(capsys, *words)
        assert code != 0 and 'sessions.py check' in said and 'store setup' not in said, (words, said)
    assert not (state_folder() / floor.CHANGE_FOLDER).exists()


def test_trust_list_says_unparseable_trust_json(monkeypatch, tmp_path, capsys):
    """Review M4: trust.json present but unparseable -> the list says so and points to store setup (its reset)."""
    pi = pi_entry('http://127.0.0.1:8080/v1')
    store = machine_store(monkeypatch, tmp_path)
    (store / 'trust.json').write_text('{"schema": 1', encoding='utf-8')
    code, said = main(capsys, 'trust')
    assert code == 0, said
    assert 'trust.json does not parse' in said and 'sessions.py store setup resets it' in said and pi[:12] in said


def test_trust_set_local_provider(monkeypatch, tmp_path, capsys):
    """Review M6: `local:<provider>` through resolve_destination: its j272 record's alias, the gate's resolve; the
    identity of a Pi entry on that provider."""
    pi = pi_entry('http://127.0.0.1:8080/v1', local=True)
    store = machine_store(monkeypatch, tmp_path)
    batches = applying_helper(monkeypatch, store)
    code, said = main(capsys, 'trust', 'set', 'local:lab', 'org')
    assert code == 0, said
    assert [(change['kind'], change['identity'], change['label']) for change in batches[0]] == \
        [('trust', pi, 'local:lab')]


def test_rules_set_same_value_changes_nothing(monkeypatch, tmp_path, capsys):
    """Review M6: `privacy rules set` to the rule the store holds and reads: nothing to change, nothing launched."""
    machine_store(monkeypatch, tmp_path)  # restricted -> machine
    batches = helper(monkeypatch)
    code, said = main(capsys, 'privacy', 'rules', 'set', 'restricted', 'machine')
    assert code == 0 and 'nothing to change' in said and batches == [], said


def test_trust_unknown_destination_form_refused(monkeypatch, tmp_path, capsys):
    """Review M6: a DEST in none of the forms -> refused with the forms, before any launch."""
    pi_entry('http://127.0.0.1:8080/v1')
    machine_store(monkeypatch, tmp_path)
    batches = helper(monkeypatch)
    for words in (['set', 'foo:x', 'org'], ['set', 'pi:', 'org'], ['set', 'box', 'org'], ['remove', 'foo:x']):
        code, said = main(capsys, 'trust', *words)
        assert code != 0 and 'names no destination' in said and 'pi:<entry>' in said, (words, said)
    assert batches == []


def test_trust_list_names_older_and_unread_entries(monkeypatch, tmp_path, capsys):
    """T11 R1 N3: an entry labelled DEST at older fields beside the confirmed current one says so and names the verb
    that clears it. T11 F2: an entry the store does not read (level out of its set, key not its fields' identity)
    says it is ignored and no verb removes it."""
    pi_entry('https://a.example.org/v1')
    first = box_fields()
    pi_entry('https://b.example.org/v1')
    older = privacy.identity_of(first)
    bad_level = stored(first._replace(base_url='https://c.example.org/v1'), 'everything', 'pi:box')
    bad_key = {'0' * 64: next(iter(stored(first, 'org', 'pi:gone').values()))}
    machine_store(monkeypatch, tmp_path, trust=[stored(first, 'org', 'pi:box'), stored(box_fields(), 'machine', 'pi:box'),
                                                bad_level, bad_key])
    code, said = main(capsys, 'trust')
    assert code == 0, said
    [stale] = [line for line in rows_starting(said, '"pi:box"') if older[:12] in line]
    assert 'older fields of pi:box' in stale and 'sessions.py trust set pi:box LEVEL' in stale, said
    [unread] = [line for line in rows_starting(said, '"pi:box"') if older[:12] not in line]
    [gone] = rows_starting(said, '"pi:gone"')
    for row in (unread, gone):
        assert 'ignored' in row and 'by hand' in row and 'trust remove' not in row, row


def test_trust_list_entry_no_destination_resolves_to(monkeypatch, tmp_path, capsys):
    """Review M6: a store entry no destination here resolves to is its own row, its label in shown() form (a format
    character escaped, never printed raw)."""
    pi_entry('http://127.0.0.1:8080/v1')
    other = box_fields()._replace(base_url='http://127.0.0.1:9999/v1')
    key = privacy.identity_of(other)
    label = 'pi:old' + chr(0x202E)
    machine_store(monkeypatch, tmp_path, trust=[stored(other, 'org', label)])
    code, said = main(capsys, 'trust')
    assert code == 0, said
    [row] = rows_starting(said, '"pi:old')
    assert row.split()[:3] == ['"pi:old' + chr(92) + 'u202e"', key[:12], 'org']
    assert 'no destination here resolves to it' in row and chr(0x202E) not in said
