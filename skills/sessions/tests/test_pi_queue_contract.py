"""Pi admission across selection, queue and worker boundaries. Synthetic project fixtures only."""
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import outside_hook_core as core
import sessions_advance as advance
import sessions_ask_items as ask_items
import sessions_files as files
import sessions_notes_store as notes
import sessions_outside as outside
import sessions_outside_verbs as outside_verbs  # go and done read _claim, _writing there
import sessions_pi as dispatch
import sessions_pi_models as models
import sessions_pi_runner as runner
import sessions_pi_spend as spend
import sessions_pi_state as state
import sessions_workload as workload
from helpers import NOW, sessions, store
from test_pi_runner import BUDGET, d3_worker  # noqa: F401
from test_pi_spend_go import (ROW, STAMP, _row_jobs, caps, paid_board, pi_root, plan_row,  # noqa: F401
                              run_selected, selected_env)


@pytest.mark.parametrize('change', ['generation', 'model', 'expiry'])
def test_receipt_change_holds_namesake_without_charging_resume(paid_board, capsys, monkeypatch, change):
    caps(openai=200)
    plan_row('key')
    with sessions._writing(paid_board) as conn:
        key = store.key_of(conn, ROW)
        third = store.new_job(conn, key, 'Map the hull', 'intake', STAMP, 'command', False)
    env = selected_env('openai/gpt-x', NOW)
    assert run_selected(env, capsys, 1)[0] == 0
    before = _row_jobs(paid_board)
    assert [s['piJob'] for s in before[0]] == [1]
    path = core.state_file(pi_root(), ROW)
    claim = outside._claim

    def changed(project):
        claim(project)
        if change == 'generation':
            row = json.loads(path.read_text(encoding='utf-8'))
            row['selectionOwner']['generation'] = '12' * 16
            assert core.write_atomic(path, row)
        else:
            selection = path.with_suffix('.selection')
            record = json.loads(selection.read_text(encoding='utf-8'))
            if change == 'model':
                record['model'] = 'openai/gpt-y'
            else:
                record['tick'] -= 61
            assert core.write_atomic(selection, record)

    with monkeypatch.context() as patch:
        patch.setattr(outside_verbs, '_claim', changed)
        code, text = run_selected(env, capsys, third)
    assert code == sessions.STOP and spend.SELECTION_CHANGED in text
    assert _row_jobs(paid_board) == before
    assert 'already started' in run_selected(env, capsys, 1)[1]
    assert _row_jobs(paid_board)[0] == before[0]
    renewed = selected_env('openai/gpt-x', NOW, ticket='34' * 16)
    assert run_selected(renewed, capsys, third)[0] == 0
    assert [s['piJob'] for s in _row_jobs(paid_board)[0]] == [1, third]


def test_namesake_dropped_between_preflight_and_claim(paid_board, capsys, monkeypatch):
    caps(openai=200)
    plan_row('key')
    with sessions._writing(paid_board) as conn:
        key = store.key_of(conn, ROW)
        third = store.new_job(conn, key, 'Map the hull', 'intake', STAMP, 'command', False)
    env = selected_env('openai/gpt-x', NOW)
    assert run_selected(env, capsys, 1)[0] == 0
    starts, status, jobs = _row_jobs(paid_board)
    claim = outside._claim

    def dropped(project):
        with sessions._writing(project) as conn:
            store.close_job(conn, third, 'dropped', STAMP, 'command', 'triage')
        return claim(project)

    with monkeypatch.context() as patch:
        patch.setattr(outside_verbs, '_claim', dropped)
        code, text = run_selected(env, capsys, third)
    assert code != 0 and f'j{third}' in text
    assert _row_jobs(paid_board) == (starts, status, [job for job in jobs if job[0] != third])
    assert 'already started' in run_selected(env, capsys, 1)[1]
    assert _row_jobs(paid_board)[0] == starts


def test_reopen_question_excludes_folded_and_triage_jobs(paid_board):
    with sessions._writing(paid_board) as conn:
        key = store.key_of(conn, ROW)
        notes.add_link(conn, 1, 2, 'folds', STAMP, key)
        old = store.new_job(conn, key, 'Map the hull', 'intake', '2026-01-01T00:00:00Z', 'command', False)
    before = _row_jobs(paid_board)
    directory = SimpleNamespace(running=(), dormant=(SimpleNamespace(session_id=ROW),),
                                old=(), aliases={}, files={})
    question = ask_items.Ask(1, '', 'Which deck?', STAMP)
    file = replace(files.load_session_files(paid_board)[ROW], asks=(question,))
    owners = {ROW: file}
    works = workload.session_work(paid_board, directory, None, NOW, owners)
    work = works[ROW]
    assert (work.folded, work.tagged, work.ready, work.user_wait_jobs) == (1, (old,), 0, (2,))
    for tasks, status, hold in [('j2', 'pending', 'user'), ('j2', 'granted', 'held'),
                                ('j1', 'pending', 'held'), (f'j{old}', 'pending', 'held'),
                                ('j2 j1', 'pending', 'held'), (f'j2 j{old}', 'pending', 'held')]:
        item = dict(id=7, sessionId=ROW, tasks=tasks, state=status)
        assert advance.plan_not_running([item], directory, owners, works) == []
        assert advance.plan_not_running([item], directory, owners, works, include_held=True) == [
            {'item': 7, 'id': ROW, 'hold': hold}]
    assert _row_jobs(paid_board) == before


@pytest.mark.parametrize('provider', ['openai', 'openai-codex'])
def test_dispatch_requires_unmodified_plan_provider(tmp_path, provider):
    path = Path.home() / '.pi' / 'agent' / 'models.json'
    assert path.is_relative_to(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    other = 'openai' if provider == 'openai-codex' else 'openai-codex'
    changed = {'baseUrl': 'https://example.invalid/v1'}
    path.write_text(json.dumps({'providers': {other: changed}}), encoding='utf-8')
    dispatch._plan_refusal(pi_root(), provider, NOW)
    path.write_text(json.dumps({'providers': {provider: changed}}), encoding='utf-8')
    with pytest.raises(models.Refusal, match='models.json') as stopped:
        dispatch._plan_refusal(pi_root(), provider, NOW)
    assert 'example.invalid' not in str(stopped.value)


@pytest.mark.parametrize('provider', ['openai', 'openai-codex'])
@pytest.mark.parametrize('rounds', [0, 1])
def test_override_during_login_stops_round_before_spawn(d3_worker, tmp_path, monkeypatch, provider, rounds):
    worker = d3_worker
    worker.record.update(provider=provider, piModel=provider + '/fixture', billing='plan', rounds=rounds)
    worker.billing, worker.billed = 'plan', False
    worker.budget = runner.run_budget(BUDGET, worker.billing)
    path = Path.home() / '.pi' / 'agent' / 'models.json'
    assert path.is_relative_to(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    worker.write_live()

    def login(argv):
        assert argv == ['auth', 'check', '--provider', provider, '--json', '--no-refresh']
        changed = {'modelOverrides': {'fixture': {'baseUrl': 'https://example.invalid/v1'}}}
        path.write_text(json.dumps({'providers': {provider: changed}}), encoding='utf-8')
        return 0, json.dumps(dict(provider=provider, status='ready', authType='oauth'))

    monkeypatch.setattr(worker, 'auth_probe', login)
    with pytest.raises(runner._Ended, match='models.json') as stopped:
        worker.pi_round(bool(rounds), Path(worker.record['brief']))
    assert stopped.value.status == 'stopped'
    assert worker.record['rounds'] == state.read_run(worker.state, worker.run).record['rounds'] == rounds
