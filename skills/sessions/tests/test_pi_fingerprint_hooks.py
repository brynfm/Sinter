"""Model fingerprint in worker runs (j248 S1 T18; spec D1 per mode, R10): the on-demand verify records the server's
fingerprint (a served id other than the alias still refuses, j272 D2 step 4); the always-on check follows a moved
alias (Sinter's record, Pi's models.json, the entries) and the run carries on; the runner observes each new reply model
once; the board shows each note once. Fakes: test_pi_server's Machine, test_pi_run's rig; temp roots only."""
import io
import json
import os
from dataclasses import replace
from pathlib import Path

import pytest

import sessions_pi_board as pi_board
import sessions_pi_fingerprint as fingerprint
import sessions_pi_local
import sessions_pi_local_cli as local_cli
import sessions_pi_run_local as run_local
import sessions_pi_runner as runner
import sessions_pi_state as pi_state
from helpers import NOW
from sessions_base import Refusal
from sessions_pi_state import Budget, ModelEntry, Models
from test_pi_run_local import LOCAL, end_runner, exits, install, local_provider, rig, run, server_record  # noqa: F401
from test_pi_server import machine, seam  # noqa: F401 - machine: the fake PC fixture rig needs

TWO_TIERS = ('mechanical', 'bounded')


def llama(monkeypatch, machine):
    """The fake server as llama.cpp: /v1/models items owned_by llamacpp, /props (keyed) names its model file."""
    plain, machine.model_path = machine.http, 'C:/models/a.gguf'

    def http(url, key, timeout):
        status, body = plain(url, key, timeout)
        if status == 200 and url.endswith('/v1/models'):
            data = json.loads(body)
            body = json.dumps({**data, 'data': [{**item, 'owned_by': 'llamacpp'} for item in data['data']]}).encode()
        elif status == 200 and url.endswith('/props'):
            body = json.dumps({'model_path': machine.model_path}).encode()
        return status, body

    seam(monkeypatch, 'HTTP_GET', http)


def two_tiers(state, entry='qwen'):
    models = pi_state.load_models(state)
    pi_state.save_models(state, replace(models, entries={
        **models.entries, entry: replace(models.entries[entry], tiers=TWO_TIERS)}))


def fingerprints(state):
    return json.loads((state / fingerprint.FINGERPRINTS_FILE).read_text(encoding='utf-8'))


def pi_models():
    return json.loads((sessions_pi_local.PI_AGENT_DIR / 'models.json').read_text(encoding='utf-8'))


# -- on-demand: the verify step ---------------------------------------------------------------------------------------


def test_on_demand_mismatch_refuses(rig, monkeypatch, capsys):
    """A verified start records the fingerprint (baseline: nothing lowered); a start serving another id than the
    alias is refused as before (j272 D2 step 4): alias, Pi's model id, entry and fingerprint record unchanged."""
    install(rig.state, local_provider())
    two_tiers(rig.state)
    llama(monkeypatch, rig.machine)
    assert run(rig) == 0
    end_runner(rig)  # its lease dropped: the run-started server stops
    before = fingerprints(rig.state)
    assert list(before['entries']['qwen']) == ['probe'] and len(before['entries']['qwen']['probe']['seen']) == 1
    rig.machine.alias = 'model-b'  # the next start serves another model
    capsys.readouterr()
    assert run(rig, job='j6') != 0
    assert 'serves model-b, not model-a' in capsys.readouterr().out
    models = pi_state.load_models(rig.state)
    assert models.local[LOCAL].alias == 'model-a' and models.entries['qwen'].model == f'{LOCAL}/model-a'
    assert models.entries['qwen'].tiers == TWO_TIERS
    assert pi_models()['providers'][LOCAL]['models'] == [{'id': 'model-a'}]
    assert fingerprints(rig.state) == before


def test_unreadable_fingerprints_refuse_the_run_and_drop_its_lease(rig, monkeypatch, capsys):
    install(rig.state, local_provider())
    llama(monkeypatch, rig.machine)
    (rig.state / fingerprint.FINGERPRINTS_FILE).write_text('{torn', encoding='utf-8')
    assert run(rig) != 0
    assert 'cannot be read' in capsys.readouterr().out
    assert server_record() is None and len(exits(rig.machine)) == 1
    assert pi_state.read_run(rig.state, 'j7-1') is None


def test_unwritable_fingerprints_refuse_the_run_and_drop_its_lease(rig, monkeypatch, capsys):
    """M1: the record cannot be written (a reader holds it past the retries): one refusal line, never a traceback, and
    the lease just taken goes with it (the server the run started stops)."""
    install(rig.state, local_provider())
    llama(monkeypatch, rig.machine)
    held = rig.state / fingerprint.FINGERPRINTS_FILE

    def write_atomic(*args, **kwargs):
        raise PermissionError(13, 'Permission denied', str(held))

    monkeypatch.setattr(fingerprint, '_write_atomic', write_atomic)
    assert run(rig) != 0
    assert 'fingerprint cannot be recorded' in capsys.readouterr().out
    assert server_record() is None and len(exits(rig.machine)) == 1
    assert pi_state.read_run(rig.state, 'j7-1') is None


def test_on_demand_model_file_swap_resets_and_runs(rig, monkeypatch):
    """Same alias, another model file behind it (llama.cpp /props): a new fingerprint lowers the tiers (one note) and
    the run goes on; the alias and Pi's model id stay."""
    install(rig.state, local_provider())
    two_tiers(rig.state)
    llama(monkeypatch, rig.machine)
    assert run(rig) == 0
    end_runner(rig)
    rig.machine.model_path = 'C:/models/b.gguf'
    assert run(rig, job='j6') == 0
    models = pi_state.load_models(rig.state)
    assert models.entries['qwen'].tiers == ('mechanical',) and models.local[LOCAL].alias == 'model-a'
    assert pi_models()['providers'][LOCAL]['models'] == [{'id': 'model-a'}]
    assert len(fingerprint.notes(rig.state, NOW)) == 1


# -- always-on: the endpoint check ------------------------------------------------------------------------------------


def test_always_on_mismatch_updates_alias_and_runs(rig, monkeypatch, capsys):
    """Spec D1 per mode: the fingerprint flow wins. The deployer's server, once serving model-a, now serves model-b:
    Sinter's alias, Pi's model id and the entry follow it, the tiers drop to the lowest (one note), the run goes on."""
    install(rig.state, local_provider('always-on'))
    two_tiers(rig.state)
    llama(monkeypatch, rig.machine)
    rig.machine.up = True
    assert run(rig) == 0
    end_runner(rig)
    assert pi_state.load_models(rig.state).entries['qwen'].tiers == TWO_TIERS  # the first run: a baseline
    rig.machine.alias, rig.machine.model_path = 'model-b', 'C:/models/b.gguf'
    capsys.readouterr()
    assert run(rig, job='j6') == 0
    assert 'now serves model-b, not model-a' in capsys.readouterr().out
    models = pi_state.load_models(rig.state)
    assert models.local[LOCAL].alias == 'model-b' and models.entries['qwen'].model == f'{LOCAL}/model-b'
    assert models.entries['qwen'].tiers == ('mechanical',)
    assert [model['id'] for model in pi_models()['providers'][LOCAL]['models']] == ['model-b']
    assert rig.record('j6-1')['piModel'] == f'{LOCAL}/model-b'
    assert len(fingerprint.notes(rig.state, NOW)) == 1


def test_always_on_moved_before_any_baseline_still_lowers(rig, capsys):
    """No fingerprint yet and a server telling nothing but its ids: the move itself is the change."""
    install(rig.state, local_provider('always-on'))
    two_tiers(rig.state)
    rig.machine.up, rig.machine.alias = True, 'model-b'
    assert run(rig) == 0
    assert 'now serves model-b, not model-a' in capsys.readouterr().out
    assert pi_state.load_models(rig.state).entries['qwen'].tiers == ('mechanical',)


def test_always_on_alias_gone_among_several_carries_on_unchanged(rig, capsys):
    install(rig.state, local_provider('always-on'))
    rig.machine.up, rig.machine.loaded = True, ['model-b', 'model-c']
    assert run(rig) == 0
    assert 'serves model-b, model-c, not model-a' in capsys.readouterr().out
    assert pi_state.load_models(rig.state).local[LOCAL].alias == 'model-a'
    assert pi_models()['providers'][LOCAL]['models'] == [{'id': 'model-a'}]


def test_always_on_check_reads_the_key_once(rig, monkeypatch):
    """M2: the endpoint check and its fingerprint share one read of the key file."""
    install(rig.state, local_provider('always-on'))
    llama(monkeypatch, rig.machine)
    rig.machine.up = True
    reads, real = [], run_local.read_key
    monkeypatch.setattr(run_local, 'read_key', lambda local, env: reads.append(local.name) or real(local, env))
    assert run(rig) == 0
    assert reads == [LOCAL]


# -- always-on: following a moved alias (Pi's models.json first, then Sinter's record) --------------------------------


def always_on_installed():
    state = Path(os.environ['SINTER_PI_STATE'])
    install(state, local_provider('always-on'))
    return state, pi_state.load_models(state).local[LOCAL]


def pi_models_say(ids):
    path = sessions_pi_local.PI_AGENT_DIR / 'models.json'
    data = pi_models()
    data['providers'][LOCAL]['models'] = [{'id': model} for model in ids]
    path.write_text(json.dumps(data), encoding='utf-8')
    return path.read_bytes()


def test_follow_after_a_crash_between_the_writes_finishes_sinters_record(capsys):
    """Pi's file already names the new id (the crash came before Sinter's record): kept as is, Sinter's record and the
    entries follow."""
    state, local = always_on_installed()
    written = pi_models_say(['model-b'])
    assert local_cli.follow_alias(state, local, 'model-b', NOW) is True
    assert (sessions_pi_local.PI_AGENT_DIR / 'models.json').read_bytes() == written
    models = pi_state.load_models(state)
    assert models.local[LOCAL].alias == 'model-b' and models.entries['qwen'].model == f'{LOCAL}/model-b'
    assert 'now serves model-b, not model-a' in capsys.readouterr().out


def test_follow_refuses_when_pi_names_neither_id():
    state, local = always_on_installed()
    written = pi_models_say(['model-z'])
    with pytest.raises(Refusal, match='changed outside setup'):
        local_cli.follow_alias(state, local, 'model-b', NOW)
    assert (sessions_pi_local.PI_AGENT_DIR / 'models.json').read_bytes() == written
    models = pi_state.load_models(state)
    assert models.local[LOCAL].alias == 'model-a' and models.entries['qwen'].model == f'{LOCAL}/model-a'


def test_follow_leaves_both_files_when_another_writer_moved_the_alias():
    state, local = always_on_installed()
    models = pi_state.load_models(state)
    pi_state.save_models(state, replace(models, local={**models.local, LOCAL: replace(local, alias='model-c')}))
    before = (sessions_pi_local.PI_AGENT_DIR / 'models.json').read_bytes()
    assert local_cli.follow_alias(state, local, 'model-b', NOW) is False
    assert (sessions_pi_local.PI_AGENT_DIR / 'models.json').read_bytes() == before
    models = pi_state.load_models(state)
    assert models.local[LOCAL].alias == 'model-c' and models.entries['qwen'].model == f'{LOCAL}/model-a'


# -- the runner: each reply's model -----------------------------------------------------------------------------------


class _Pi:
    """A finished Pi process: its JSON event lines on stdout."""

    def __init__(self, events):
        self.stdout = io.BytesIO(b''.join(json.dumps(event).encode() + b'\n' for event in events))
        self.returncode = 0

    def wait(self, timeout=None):
        return 0


def reply(model, served=None):
    """An assistant message_end as Pi 1.9 writes it: `model` the configured id, `responseModel` the server's when it
    differs (T18 probe)."""
    message = {'role': 'assistant', 'model': model, 'content': [], 'stopReason': 'stop'}
    return {'type': 'message_end', 'message': {**message, **({'responseModel': served} if served else {})}}


def haiku(state):
    pi_state.save_models(state, Models(
        {'haiku': ModelEntry('haiku', 'anthropic/claude-haiku-4-5', 'off', TWO_TIERS, 1, (), '')},
        {'anthropic': Budget(20.0, None, None, None, None, 0)}))


def failed(model, why='error'):
    """An assistant message_end from Pi's catch path (429, overload, reset, timeout, the runner's abort) before any
    chunk: the configured id, no responseModel (review I1: pi-agent-core agent-loop, pi-ai catch blocks)."""
    return {'type': 'message_end', 'message': {'role': 'assistant', 'model': model, 'content': [], 'stopReason': why,
                                               'errorMessage': 'Connection error.'}}


def observed_by_runner(monkeypatch, state, events):
    """The reply values the runner's hook observed while reading `events` (state's entry: haiku)."""
    seen, real = [], fingerprint.observe
    monkeypatch.setattr(fingerprint, 'observe', lambda *args: seen.append(args[2]) or real(*args))
    worker = runner._Runner(state, 'j7-1')
    worker.record = {'model': 'haiku'}
    for name in ('write_live', 'refresh_spend'):
        monkeypatch.setattr(worker, name, lambda: None)
    monkeypatch.setattr(worker, 'check', lambda now, idle=True: None)
    worker.read_events(_Pi(events))
    return seen


def test_runner_new_model_field_observed_once(monkeypatch):
    state = Path(os.environ['SINTER_PI_STATE'])
    haiku(state)
    seen = observed_by_runner(monkeypatch, state, [
        reply('claude-haiku-4-5'), reply('claude-haiku-4-5'), {'type': 'turn_end'},
        reply('claude-haiku-4-5', 'served-b'), reply('claude-haiku-4-5', 'served-b'), reply('claude-haiku-4-5')])
    assert seen == ['reply:claude-haiku-4-5', 'reply:served-b', 'reply:claude-haiku-4-5']
    assert pi_state.load_models(state).entries['haiku'].tiers == ('mechanical',)  # served-b: new, reset
    assert len(fingerprint.notes(state, NOW)) == 1  # back to the first: seen, no second reset


def test_runner_skips_error_and_aborted_replies(monkeypatch):
    """I1: an error or abort message_end is no server reply: between two served-b replies it observes nothing, so
    no reset, no flap count, no note. A server-answered `length` still counts."""
    state = Path(os.environ['SINTER_PI_STATE'])
    haiku(state)
    seen = observed_by_runner(monkeypatch, state, [
        reply('claude-haiku-4-5', 'served-b'), failed('claude-haiku-4-5'), failed('claude-haiku-4-5', 'aborted'),
        reply('claude-haiku-4-5', 'served-b')])
    assert seen == ['reply:served-b']
    assert pi_state.load_models(state).entries['haiku'].tiers == TWO_TIERS
    assert fingerprint.notes(state, NOW) == []
    cut = reply('claude-haiku-4-5', 'served-c')
    assert fingerprint.reply_model({**cut, 'message': {**cut['message'], 'stopReason': 'length'}}) == 'served-c'


def test_runner_goes_on_when_the_record_cannot_be_written(monkeypatch):
    state = Path(os.environ['SINTER_PI_STATE'])
    haiku(state)
    (state / fingerprint.FINGERPRINTS_FILE).write_text('{torn', encoding='utf-8')
    assert fingerprint.observe_reply(state, 'haiku', reply('a'), None, NOW) is None  # kept: the next reply tries again
    (state / fingerprint.FINGERPRINTS_FILE).unlink()
    assert fingerprint.observe_reply(state, 'haiku', reply('a'), None, NOW) == 'a'


# -- the board --------------------------------------------------------------------------------------------------------


def test_board_note_shown_once():
    state = Path(os.environ['SINTER_PI_STATE'])
    haiku(state)
    for value in ('reply:a', 'reply:b'):
        fingerprint.observe(state, 'haiku', value, NOW)
    [note] = pi_board.pi_summary(state, NOW)['notes']  # the board JSON: pending notes, left for the text board
    assert note.startswith('haiku: the model behind it changed') and pi_board.pi_summary(state, NOW)['notes'] == [note]
    assert note in pi_board.pi_snapshot(state=state).board_lines('', NOW)
    assert note not in pi_board.pi_snapshot(state=state).board_lines('', NOW)
    assert 'notes' not in pi_board.pi_summary(state, NOW)
