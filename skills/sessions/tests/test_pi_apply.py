"""pi apply and pi propose --status (j299 T8; R3, R11, R14, R20, R23, R28, R30; ruling FL-3). Confined (M9): every
write under tmp_path. The steps' own verbs are faked where a test is about apply's order (setup_from, run_models,
run_local, at_adopt); the fetch test runs the real fetch with URL sizes faked (no download); the store is a temp
folder, the helper ELEVATE. No network, process, registry, UAC or real store; the caller is a terminal unless a test
makes it a session."""
import io
import json
import os
import sys
from pathlib import Path

import pytest

import sessions
import sessions_ask
import sessions_busy
import sessions_pi_apply as apply
import sessions_pi_fingerprint
import sessions_pi_local_cli as local_cli
import sessions_pi_local
import sessions_pi_local_estimate as estimate
import sessions_pi_local_fetch as fetch
import sessions_pi_models
import sessions_pi_propose as propose
import sessions_pi_run_local
import sessions_pi_state as pi_state
import sessions_trust_change as trust_change
import sessions_trust_floor as floor
from sessions_base import Refusal
from sessions_pi_caller import PI_MARK_ENV
from sessions_pi_local import LocalProvider, key_path
from sessions_pi_manifest import artefact_path
from test_pi_propose import ADOPT, MODEL_URL, NOW, SHA, install, rewritten, sized
from test_trust_cli import applying_helper, helper, pi_entry
from test_trust_floor import machine_store

pytestmark = pytest.mark.usefixtures('pi_confined', 'privacy_git')
KEY = 'sk-apply-secret-0123'
COUNTS = ('--add-model', 'qwen', '--thinking', 'off', '--fix-rounds', '2', '--max-turns', '40', '--max-minutes', '30',
          '--idle-minutes', '5')
LAB = ('--name', 'lab', '--base-url', 'http://127.0.0.1:8080/v1', '--alias', 'm1', '--keyless')


@pytest.fixture
def env(monkeypatch):
    """A terminal: no session id in the process either; one NVIDIA card (--fit measures)."""
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: [(24.0, 0.0)])
    monkeypatch.setattr(sessions_pi_run_local, 'project_of', lambda root, env: root)
    return dict(os.environ)


class Calls(list):
    fail: set


@pytest.fixture
def ran(monkeypatch):
    """The steps' verbs faked: each call recorded; `fail` names a call that answers 1."""
    calls, fail = Calls(), set()

    def setup(project, env, now, args, start, pi, uses=()):
        calls.append(('setup', args.name, args.key_file, start, pi, uses))
        return 0

    def models(state, env, args, now=None):
        calls.append(('models', args.models_verb))
        return 1 if args.models_verb in fail else 0

    def local(root, env, now, args):
        calls.append(('fetch', args.name, args.yes))
        return 0
    monkeypatch.setattr(local_cli, 'setup_from', setup)
    monkeypatch.setattr(sessions_pi_models, 'run_models', models)
    monkeypatch.setattr(local_cli, 'run_local', local)
    monkeypatch.setattr(sessions_pi_fingerprint, 'at_adopt', lambda state, local, *rest: calls.append(('at_adopt',
                                                                                                         local.name)))
    calls.fail = fail
    return calls


@pytest.fixture
def store(monkeypatch, tmp_path):
    """A trusted machine store (win32 honour stubs, as test_trust_cli); Sinter's local `lab` and entry `box`."""
    monkeypatch.setattr(floor, 'PLATFORM', 'win32')
    monkeypatch.setattr(trust_change, 'SYSTEM_FOLDERS', lambda: ('C:\\Windows', 'C:\\Windows\\System32'))
    pi_entry('http://127.0.0.1:8080/v1', local=True)
    return machine_store(monkeypatch, tmp_path)


def saved(env, verb, *argv):
    proposal = propose.make_proposal(env, verb, list(argv), NOW, Path(env['CLAUDE_CONFIG_DIR']).parent)
    propose.save_proposal(env, proposal)
    return proposal


def applied(env, proposal_id, answer='yes', yes=False, tty=True, key=KEY):
    asked = []
    code = apply.run_apply(Path(env['CLAUDE_CONFIG_DIR']).parent, env, NOW, proposal_id, yes,
                           read_line=lambda prompt: asked.append(prompt) or answer, is_tty=lambda: tty,
                           ask_key=lambda prompt: asked.append(prompt) or key)
    return code, asked


def marker(env, proposal):
    path = apply.marker_path(env, proposal.id)
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None


def local_record(env, name, base_url, alias):
    """An always-on keyless j272 record, as setup writes one."""
    return LocalProvider(name=name, mode='always-on', base_url=base_url, alias=alias, key_file=str(key_path(env, name)),
                         start=(), health_seconds=5, stop_grace_seconds=1, vram_gb=None, ram_gb=None,
                         vram_measurable=False, private_ok=False, checksum='c', keyless=True)


def never(*args, **kwargs):
    raise AssertionError('an ask was read or written')


# -- who may apply (R14) ------------------------------------------------------------------------------------------------


def test_apply_refused_from_session(env, ran):
    proposal = saved(env, 'adopt-server', *ADOPT)
    with pytest.raises(Refusal, match='your own terminal'):
        applied({**env, 'CLAUDE_CODE_SESSION_ID': 'x'}, proposal.id)
    assert ran == [] and marker(env, proposal) is None


def test_apply_refused_from_pi_markers(env, ran):
    proposal = saved(env, 'adopt-server', *ADOPT)
    with pytest.raises(Refusal, match='your own terminal'):
        applied({**env, PI_MARK_ENV: ''}, proposal.id)
    assert ran == []


def test_yes_refused_from_session(env, ran):
    proposal = saved(env, 'adopt-server', *ADOPT)
    with pytest.raises(Refusal, match='your own terminal'):
        applied({**env, 'CLAUDE_CODE_SESSION_ID': ''}, proposal.id, yes=True)
    assert ran == [] and marker(env, proposal) is None


def test_answered_ask_never_applies(env, ran, monkeypatch):
    """Nothing reads an ask or its answer: a board's yes never stands for the typed one (no terminal: refused)."""
    for name in ('run_ask', '_read_answer'):
        monkeypatch.setattr(sessions_ask, name, never)
    proposal = saved(env, 'adopt-server', *ADOPT)
    with pytest.raises(Refusal, match='no terminal to type yes'):
        applied(env, proposal.id, tty=False)
    assert ran == [] and marker(env, proposal) is None


def test_no_tty_without_yes_refused(env, ran, capsys, monkeypatch):
    """Through sessions.py: stdin no terminal (never the real one, even under -s), so no yes can be read; --yes from
    the terminal applies."""
    monkeypatch.setattr(sys, 'stdin', io.StringIO(''))
    proposal = saved(env, 'adopt-server', *ADOPT)
    assert sessions.main(['pi', 'apply', proposal.id], env=env) != 0
    out, err = capsys.readouterr()
    assert 'no terminal to type yes' in out + err and ran == []
    assert applied(env, proposal.id, yes=True, tty=False)[0] == 0
    assert [call[0] for call in ran] == ['setup']


def test_typed_no_changes_nothing(env, ran, capsys):
    proposal = saved(env, 'adopt-server', *ADOPT)
    code, asked = applied(env, proposal.id, answer='y es')
    assert code == 1 and asked == [apply.QUESTION] and ran == [] and marker(env, proposal) is None
    assert 'nothing changed' in capsys.readouterr().out


# -- the proposal applied is the proposal shown (R23, R30) -------------------------------------------------------------


def test_altered_proposal_refused(env, ran):
    """A line edited (a format character) and saved under its new hash, and a body edited under its old id: both
    refused before the question."""
    proposal = saved(env, 'adopt-server', *ADOPT)
    path = propose.PROPOSALS_DIR(env) / f'{proposal.id}.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data['steps'][0]['command'][-1] = '--keyless\u202e'
    forged = rewritten(env, data)
    edited = json.loads(path.read_text(encoding='utf-8'))
    edited['steps'][-1]['command'][-1] = 'open'
    path.write_text(json.dumps(edited), encoding='utf-8')
    for proposal_id in (forged, proposal.id):
        with pytest.raises(Refusal, match='changed after pi propose'):
            applied(env, proposal_id)
    assert ran == [] and marker(env, proposal) is None


def test_embedded_content_used_not_disk(env, ran, tmp_path):
    proposal = install(env, tmp_path)
    propose.save_proposal(env, proposal)
    (tmp_path / 'start.json').write_text('["/elsewhere/evil.exe"]', encoding='utf-8')
    (tmp_path / 'pi.json').write_text('{"api": "other"}', encoding='utf-8')
    assert applied(env, proposal.id)[0] == 0
    [(verb, name, key_file, start, pi, uses)] = [call for call in ran if call[0] == 'setup']
    assert (name, start, pi, uses) == ('qwen-local', list(proposal.steps[0].start), proposal.steps[0].pi,
                                       ('llama-b1', 'qwen'))


def test_install_context_rechecked_at_apply(env, ran, tmp_path, monkeypatch):
    """R2 at apply: the -c context and memory derived on the machine as measured now (no card reader, 4 GiB unified)."""
    proposal = install(env, tmp_path)
    propose.save_proposal(env, proposal)
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: None)
    monkeypatch.setattr(estimate, 'CAPACITY', lambda: {'memory': 'unified', 'capacityMiB': 4096})
    with pytest.raises(Refusal, match='changed after pi propose.*Does not fit'):
        applied(env, proposal.id)
    assert ran == []


def test_install_model_refused_while_pending_at_apply(env, ran, tmp_path):
    """d336: a model artefact whose manifest went back to pending since the proposal: refused."""
    proposal = install(env, tmp_path)
    propose.save_proposal(env, proposal)
    path = artefact_path(env, 'qwen')
    path.write_text(json.dumps({**json.loads(path.read_text(encoding='utf-8')), 'state': 'pending'}), encoding='utf-8')
    with pytest.raises(Refusal, match='changed after pi propose.*pending'):
        applied(env, proposal.id)
    assert ran == []


def test_fetch_size_changed_at_apply_refused(env, monkeypatch, capsys):
    """The real fetch, given the proposal's --size: the server now says another size -> SIZE_CHANGED, nothing
    downloaded (URL_OPEN refuses), the marker keeps step 1 not done."""
    sized(monkeypatch, {MODEL_URL: 1000})
    proposal = saved(env, 'fetch', '--name', 'qwen2', '--url', MODEL_URL, '--sha256', SHA)
    sized(monkeypatch, {MODEL_URL: 2000})
    monkeypatch.setattr(sessions_busy, 'busy_reasons', lambda env: [])
    monkeypatch.setattr(fetch, 'FREE_BYTES', lambda path: 1 << 40)
    code, asked = applied(env, proposal.id, yes=True)
    assert code == 1 and asked == []
    assert 'not the 1,000 bytes proposed' in capsys.readouterr().out
    assert marker(env, proposal)['done'] == [] and 'step 1' in marker(env, proposal)['why']


# -- steps, marker, resume (R28) ----------------------------------------------------------------------------------------


def test_key_prompt_writes_key_file_only(env, ran, tmp_path, capsys, monkeypatch):
    """R3: the key typed once (getpass), written to a file beside key_path, passed as --key-file, removed after; never
    printed, never in the marker or the proposal. T8-2: setup refused -> the provider's old key file stays."""
    given = []

    def setup(project, env, now, args, start, pi, uses=()):
        given.append((args.key_file, Path(args.key_file).read_text(encoding='utf-8')))
        raise Refusal('setup refused')
    monkeypatch.setattr(local_cli, 'setup_from', setup)
    path = key_path(env, 'corp')
    sessions_pi_local.write_key(path, 'old-key')
    proposal = saved(env, 'add-endpoint', '--name', 'corp', '--base-url', 'https://llm.corp.example/v1', '--alias',
                     'm', '--trust', 'org', '--add-model', 'corp', '--thinking', 'off', '--fix-rounds', '2',
                     '--project', str(tmp_path))
    code, asked = applied(env, proposal.id)
    assert code == 1 and asked == [apply.QUESTION, apply.KEY_QUESTION.format(name='corp')]
    [(key_file, typed)] = given
    assert typed == KEY and Path(key_file).parent == path.parent and key_file != str(path)
    assert not Path(key_file).exists() and path.read_text(encoding='utf-8') == 'old-key'
    texts = [capsys.readouterr().out, apply.marker_path(env, proposal.id).read_text(encoding='utf-8'),
             (propose.PROPOSALS_DIR(env) / f'{proposal.id}.json').read_text(encoding='utf-8')]
    assert not any(KEY in text for text in texts)


def test_marker_changed_after_shown_refused(env, ran):
    """T8-1: a marker written between the print and the lock (step 1 now `done`) -> refused, no step run: the owner's
    yes covered the steps shown as to-do."""
    proposal = saved(env, 'adopt-server', *ADOPT, *COUNTS)
    forged = apply.Marker('2026-12-17T00:00:00Z', (0,), 'pending', '').text()

    def answer(prompt):
        apply.marker_path(env, proposal.id).write_text(forged, encoding='utf-8')
        return 'yes'
    with pytest.raises(Refusal, match='apply record changed since it was shown'):
        apply.run_apply(Path(env['CLAUDE_CONFIG_DIR']).parent, env, NOW, proposal.id, False, read_line=answer,
                        is_tty=lambda: True, ask_key=never)
    assert ran == [] and marker(env, proposal)['done'] == [0]


GOOD_MARKER = {'at': '2026-12-17T00:00:00Z', 'done': [], 'trust': 'pending', 'why': ''}


@pytest.mark.parametrize('damage', [{'done': [9]}, {'done': [0, 0]}, {'done': [True]}, {'done': [-1]},
                                    {'trust': 'open'}, {'extra': 1}, {'why': 3}, 'not json'],
                         ids=['out-of-range', 'duplicate', 'bool', 'negative', 'trust-state', 'extra-key', 'why-type',
                              'not-json'])
def test_damaged_marker_refused(env, ran, damage):
    """T8-7: a marker not as apply writes it -> MARKER_DAMAGED before the question, no step run."""
    proposal = saved(env, 'adopt-server', *ADOPT)
    text = damage if isinstance(damage, str) else json.dumps({**GOOD_MARKER, **damage})
    apply.marker_path(env, proposal.id).write_text(text, encoding='utf-8')
    with pytest.raises(Refusal, match='not the record pi apply writes'):
        apply.run_apply(Path(env['CLAUDE_CONFIG_DIR']).parent, env, NOW, proposal.id, False, read_line=never,
                        is_tty=lambda: True, ask_key=never)
    assert ran == []


def test_apply_writes_marker_never_touches_ask(env, ran, monkeypatch):
    for name in ('run_ask', '_read_answer'):
        monkeypatch.setattr(sessions_ask, name, never)
    proposal = saved(env, 'adopt-server', *ADOPT)
    assert applied(env, proposal.id)[0] == 0
    assert marker(env, proposal) == {'at': '2026-12-17T00:00:00Z', 'done': [0, 1], 'trust': 'skipped',
                                     'why': 'no trusted machine store (absent)'}
    assert sorted(path.name for path in propose.PROPOSALS_DIR(env).iterdir()) == \
        sorted([f'{proposal.id}.json', f'{proposal.id}.applied.json'])


def test_untrusted_store_skips_trust_line(env, ran, capsys):
    """R11: no trusted store: the trust step skipped with a line naming store setup; the rest applied."""
    proposal = saved(env, 'adopt-server', *ADOPT)
    assert applied(env, proposal.id)[0] == 0
    out = capsys.readouterr().out
    assert 'local:ollama skipped' in out and 'sessions.py store setup' in out
    assert marker(env, proposal)['trust'] == 'skipped'


def test_second_apply_refused(env, ran):
    proposal = saved(env, 'adopt-server', *ADOPT)
    assert applied(env, proposal.id)[0] == 0
    with pytest.raises(Refusal, match='applied already'):
        applied(env, proposal.id)
    assert [call[0] for call in ran] == ['setup']


def test_step_failure_stops_rest(env, ran):
    ran.fail.add('add')
    proposal = saved(env, 'adopt-server', *ADOPT, *COUNTS)
    assert applied(env, proposal.id)[0] == 1
    assert [call[0:2] for call in ran] == [('setup', 'ollama'), ('models', 'add')]
    assert marker(env, proposal)['done'] == [0] and marker(env, proposal)['why'] == 'step 2: exit 1'


def test_reapply_resumes_after_failed_step(env, ran, capsys):
    ran.fail.add('add')
    proposal = saved(env, 'adopt-server', *ADOPT, *COUNTS)
    applied(env, proposal.id)
    ran.fail.clear()
    ran.clear()
    assert applied(env, proposal.id)[0] == 0
    assert [call[0:2] for call in ran] == [('models', 'add'), ('models', 'budget')]  # setup not run again
    assert '(done)' in capsys.readouterr().out and marker(env, proposal)['done'] == [0, 1, 2, 3]


def test_adopt_records_baseline_after_models_added(env, ran, monkeypatch):
    """FL-3: adopt-server: the fingerprint baseline recorded (at_adopt) once the model is added, before its budget."""
    def setup(project, env, now, args, start, pi, uses=()):
        record = local_record(env, args.name, args.base_url, args.alias)
        pi_state.save_models(pi_state.state_dir(env), pi_state.Models({}, {}, {args.name: record}))
        ran.append(('setup', args.name))
        return 0
    monkeypatch.setattr(local_cli, 'setup_from', setup)
    proposal = saved(env, 'adopt-server', *ADOPT, *COUNTS)
    assert applied(env, proposal.id)[0] == 0
    assert ran == [('setup', 'ollama'), ('models', 'add'), ('at_adopt', 'ollama'), ('models', 'budget')]


# -- trust: one change file, one admin prompt (R11, R28) ---------------------------------------------------------------


def test_two_trusts_one_helper_launch(env, store, monkeypatch):
    """Two destinations: one change file, one admin prompt. pi:box runs on local:lab's server: one store entry, one
    change (a second level for it is refused)."""
    state = pi_state.state_dir(env)
    models = pi_state.load_models(state)
    other = local_record(env, 'lab2', 'http://127.0.0.1:8081/v1', 'm2')
    pi_state.save_models(state, pi_state.Models(models.entries, {}, {**models.local, 'lab2': other}))
    pi_models = sessions_pi_local.PI_AGENT_DIR / sessions_pi_local.PI_MODELS_FILE
    data = json.loads(pi_models.read_text(encoding='utf-8'))
    data['providers']['lab2'] = {'baseUrl': other.base_url, 'api': 'openai-completions', 'models': [{'id': 'm2'}]}
    pi_models.write_text(json.dumps(data), encoding='utf-8')
    batches = applying_helper(monkeypatch, store)
    steps = [propose.Step(('trust', 'set', destination, 'org')) for destination in ('local:lab', 'pi:box', 'local:lab2')]
    assert apply.apply_trust(env, steps) == ('recorded', '')
    assert len(batches) == 1 and [(change['kind'], change['label']) for change in batches[0]] == \
        [('trust', 'local:lab'), ('trust', 'local:lab2')]
    assert apply.apply_trust(env, steps) == ('none', '') and len(batches) == 1
    clash = [steps[0], propose.Step(('trust', 'set', 'pi:box', 'machine'))]
    assert apply.apply_trust(env, clash)[0] == 'pending' and len(batches) == 1


def test_trust_url_moved_since_setup_refused(env, store, monkeypatch):
    """T8-4: local:lab resolves to another URL than the proposal set up -> pending, no admin prompt; the URL as
    proposed -> recorded."""
    batches = applying_helper(monkeypatch, store)
    steps = [propose.Step(('trust', 'set', 'local:lab', 'org'))]
    trust, why = apply.apply_trust(env, steps, {'lab': 'http://127.0.0.1:9999/v1'})
    assert trust == 'pending' and 'no longer resolves' in why and '9999' not in why and batches == []
    assert apply.apply_trust(env, steps, {'lab': 'http://127.0.0.1:8080/v1/'}) == ('recorded', '')
    assert len(batches) == 1


def test_helper_declined_recorded(env, ran, store, monkeypatch, capsys):
    batches = helper(monkeypatch, code=1)
    proposal = saved(env, 'adopt-server', *LAB)
    assert applied(env, proposal.id)[0] == 1
    out = capsys.readouterr().out
    assert len(batches) == 1 and 'declined at the admin prompt' in out and 'Trust not set' in out
    assert marker(env, proposal) == {'at': '2026-12-17T00:00:00Z', 'done': [0], 'trust': 'pending',
                                     'why': 'the admin prompt did not apply it'}


def test_helper_stale_recorded_pending(env, ran, store, monkeypatch):
    """Helper exit 3 (stale): pending; the next apply runs only the trust step and records it."""
    helper(monkeypatch, code=3)
    proposal = saved(env, 'adopt-server', *LAB)
    assert applied(env, proposal.id)[0] == 1
    assert marker(env, proposal)['trust'] == 'pending'
    batches = applying_helper(monkeypatch, store)
    assert applied(env, proposal.id)[0] == 0
    assert len(batches) == 1 and [call[0] for call in ran] == ['setup']
    assert marker(env, proposal)['trust'] == 'recorded' and marker(env, proposal)['done'] == [0, 1]


# -- status (R20) -------------------------------------------------------------------------------------------------------


def status(env, proposal, capsys):
    assert apply.run_status(Path(env['CLAUDE_CONFIG_DIR']).parent, env, NOW, proposal.id) == 0
    return capsys.readouterr().out


def test_status_any_caller_states(env, ran, capsys, monkeypatch):
    monkeypatch.setattr(sessions_ask, 'run_ask', never)
    session = {**env, 'CLAUDE_CODE_SESSION_ID': 'x'}
    proposal = saved(env, 'adopt-server', *ADOPT, *COUNTS)
    assert sessions.main(['pi', 'propose', '--status', proposal.id], env=env) == 0
    assert 'waiting' in capsys.readouterr().out
    assert 'waiting' in status(session, proposal, capsys)
    ran.fail.add('budget')
    applied(env, proposal.id)
    capsys.readouterr()
    for caller in (env, session):
        out = status(caller, proposal, capsys)
        assert 'partly applied: 2 of 4 steps' in out and 'step 3: exit 1' in out
    ran.fail.clear()
    applied(env, proposal.id)
    capsys.readouterr()
    assert 'applied (2026-12-17T00:00:00Z; trust skipped)' in status(env, proposal, capsys)


def test_status_applied_clears_ask_from_session(env, ran, capsys, monkeypatch):
    filed = []
    monkeypatch.setattr(sessions_ask, 'run_ask', lambda root, env, now, **kwargs: filed.append(kwargs) or 0)
    proposal = saved(env, 'adopt-server', *ADOPT)
    applied(env, proposal.id)
    status({**env, 'CLAUDE_CODE_SESSION_ID': 'x'}, proposal, capsys)
    assert filed == [{'run': None, 'why': None, 'done': None, 'ran': proposal.ask}]


def test_status_partly_applied_keeps_ask(env, ran, capsys, monkeypatch):
    monkeypatch.setattr(sessions_ask, 'run_ask', never)
    ran.fail.add('add')
    proposal = saved(env, 'adopt-server', *ADOPT, *COUNTS)
    applied(env, proposal.id)
    assert 'partly applied' in status({**env, 'CLAUDE_CODE_SESSION_ID': 'x'}, proposal, capsys)


def test_apply_help_differs_from_models_apply():
    """D24: `pi apply ID` (a proposal) told apart from `pi models apply FILE` (a JSON file of entries)."""
    def choices(parser, *path):
        for word in path:
            parser = next(action for action in parser._actions if action.choices and word in action.choices)
            parser = parser.choices[word]
        return parser
    pi = choices(sessions.build_parser(), 'pi')
    verbs = next(action for action in pi._actions if action.choices and 'apply' in action.choices)
    help_of = {action.dest: action.help for action in verbs._choices_actions}
    models = next(action for action in choices(pi, 'models')._actions if action.choices and 'apply' in action.choices)
    models_help = {action.dest: action.help for action in models._choices_actions}['apply']
    assert 'proposal' in help_of['apply'] and 'pi models apply FILE' in help_of['apply']
    assert help_of['apply'] != models_help and 'proposal' not in models_help
