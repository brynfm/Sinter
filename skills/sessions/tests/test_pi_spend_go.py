"""j402 D4 through Pi `go`: the CLI stops a new job at wind-down and fails closed, on a board without git (fake_tree;
final review T3-m1 moved these off the real-git board); the gate's other cases by direct go_gate calls. Temp roots
only: the project, {pi_state} (conftest: SINTER_PI_STATE), the user's home."""
import json
from datetime import timedelta
import os
from pathlib import Path

import pytest

import outside_hook_core as core
import outside_hook_cost as cost
import outside_hook_plan as plans
import sessions_outside
import sessions_outside_verbs  # go and done read _claim, _writing there
import sessions_pi_billing as billing
import sessions_pi_session
import sessions_pi_spend as pi_spend
import sessions_pi_state as pi_state
from helpers import NOW, SID_C, START, coordinated, coordinator_file, crew, project, sessions, store, use_home
from outside_cases import fake_tree, go_env, live_pi_owner, pi_env
from test_pi_server import provider

ROLE, NAME = 'mapper', 'pi:mapper'
CHAT_A = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
ROW = core.row_id(CHAT_A, core.PI_PREFIX)
STAMP = '2026-10-06T20:00:00Z'
PREFIX = 'python "C:/cfg/skills/sessions/sessions.py"'
NEWLINE = chr(10)
LOCAL = 'sinter-local'
PAID_DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
PAID_GRANT = {'name': NAME, 'count': 5, 'tasks': 'five jobs', 'granted': '2026-10-06T09:30:00Z', 'pid': None,
              'procStart': None}
STOP_TAIL = 'finish your current step, commit, then stop: no further step, no new job.'
GATE_FAILED = 'Pi paid spend could not be checked: no new paid work until it can (run sessions.py pi models).'
COUNTS = {'monthly_usd': None, 'max_run_usd': None, 'max_turns': 50, 'max_minutes': 10, 'idle_minutes': 5,
          'fix_rounds': 1}


def pi_root() -> Path:
    return Path(os.environ['SINTER_PI_STATE'])


def caps(**monthly):
    """{provider: monthly USD} as the only budgets; LOCAL configured as a local provider (count caps only)."""
    budgets = {name: pi_state.Budget(cap, None, None, None, None, 1) for name, cap in monthly.items()}
    pi_state.save_models(pi_root(), pi_state.Models({}, {**budgets, LOCAL: pi_state.Budget(**COUNTS)},
                                                    {LOCAL: provider(LOCAL)}))


def row_spend(usd, model='anthropic/claude-x', provider_name='anthropic'):
    """The row's state as the hook keeps it: its model and this month's cost by provider."""
    path = core.state_file(pi_root(), ROW)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    data[core.KEY_COST] = {core.COST_BY_MONTH_PROVIDER: {pi_spend.month_key(NOW): {provider_name: usd}}}
    data.pop(core.KEY_MODEL, None)
    if model is not None:
        data[core.KEY_MODEL] = model
    path.write_text(json.dumps(data), encoding='utf-8')


def gate():
    caller = sessions_outside.OutsideCaller(pi_root().parent, CHAT_A, ROW, NAME, state=pi_root())
    return pi_spend.go_gate(caller, NOW, {})


def pi(tmp_path, *argv):
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), **pi_env(CHAT_A)}
    return sessions.main(['pi', 'session', *argv], go_env(env, NOW) if argv[0] == 'go' else env, NOW)


@pytest.fixture
def paid_board(tmp_path, monkeypatch):
    """pi:mapper joined (no git), the day open, a grant for five jobs, two open jobs (j1, j2); anthropic capped at
    200 USD."""
    use_home(monkeypatch, tmp_path / 'home')
    crew(tmp_path)
    folder = project(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=PAID_DAY, grants={ROW: PAID_GRANT})
    with sessions._writing(folder) as conn:
        store.add_external(conn, NAME, STAMP)
    prefix = tmp_path / 'skill' / 'pi-command.json'
    prefix.parent.mkdir()
    prefix.write_text(json.dumps({'prefix': PREFIX}), encoding='utf-8')
    monkeypatch.setattr(sessions_pi_session, 'PREFIX_FILE', prefix)
    monkeypatch.setattr(sessions_pi_session, 'make_tree', fake_tree)
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    with sessions._writing(folder) as conn:
        key = store.key_of(conn, ROW)
        for title in ('Map the hull', 'Map the deck'):
            store.new_job(conn, key, title, 'intake', STAMP, 'command', False)
    caps(anthropic=200.0)
    live_pi_owner(core.state_file(pi_root(), ROW))
    return folder


def go_out(tmp_path, capsys, number):
    capsys.readouterr()
    code = pi(tmp_path, 'go', '--entry', f'j{number}')
    return code, capsys.readouterr().out


def test_go_wind_down_stops_new_job(paid_board, tmp_path, capsys):
    row_spend(100.0)
    code, out = go_out(tmp_path, capsys, 1)
    assert code == 0 and out.startswith('Go')
    row_spend(182.0)
    code, out = go_out(tmp_path, capsys, 1)  # the job started today goes on
    assert code == 0 and out.startswith('Go (already started: Map the hull).')
    code, out = go_out(tmp_path, capsys, 2)
    assert (code, out) == (sessions.STOP, "Pi paid spend at 91% of anthropic's cap: " + STOP_TAIL + NEWLINE)
    level = json.loads((pi_root() / core.SPEND_LEVEL_FILE).read_text(encoding='utf-8'))
    assert level['providers']['anthropic']['capUsd'] == 200.0  # go refreshed the level file


def test_go_gate_exception_fails_closed(paid_board, tmp_path, capsys, monkeypatch):
    row_spend(10.0)

    def broken(caller, now, env, evidence):
        raise RuntimeError('disk gone')
    monkeypatch.setattr(pi_spend, 'go_gate', broken)
    code, out = go_out(tmp_path, capsys, 1)
    assert (code, out) == (sessions.STOP, GATE_FAILED + NEWLINE)


def plan_row(kind):
    row_spend(95.0, model='openai/gpt-x', provider_name='openai')
    path = core.state_file(pi_root(), ROW)
    data = json.loads(path.read_text(encoding='utf-8'))
    data[core.KEY_BILLING] = {'openai': [[STAMP, kind]]}
    path.write_text(json.dumps(data), encoding='utf-8')


def _probe(monkeypatch, auth_type):
    answer = json.dumps({'status': 'ready', 'authType': auth_type})
    monkeypatch.setattr(billing, 'BILLING_PROBE', lambda _: (0, answer))


@pytest.mark.parametrize('age', [61, -1])
def test_go_plan_stale_or_future_billing_is_key(monkeypatch, age):
    caps(openai=100.0)
    plan_row('plan')
    _probe(monkeypatch, 'oauth')
    path = core.state_file(pi_root(), ROW)
    data = json.loads(path.read_text(encoding='utf-8'))
    data[core.KEY_BILLING] = {'openai': [[(NOW - timedelta(seconds=age)).isoformat(), 'plan']]}
    path.write_text(json.dumps(data), encoding='utf-8')
    assert '95%' in gate()


def test_go_plan_failed_key_refresh_cannot_inherit_exemption(paid_board, tmp_path, monkeypatch, capsys):
    caps(openai=100.0)
    plan_row('plan')
    _probe(monkeypatch, 'api_key')
    monkeypatch.setattr(billing, 'STATE_LOCK_WAIT_S', 0)
    path = core.state_file(pi_root(), ROW)
    capsys.readouterr()
    with core.locked(core.lock_file(path)):
        assert billing.run_billing(pi_env(CHAT_A), NOW, 'openai') == 0
    answer = json.loads(capsys.readouterr().out)
    assert answer['kind'] == 'key' and not answer['recorded']
    code, out = go_out(tmp_path, capsys, 1)
    assert code == sessions.STOP and '95%' in out
    with sessions._reading(paid_board) as conn:
        assert not store.job(conn, 1)['current']


def test_go_plan_contradictory_answer(paid_board, tmp_path, capsys, monkeypatch):
    caps(openai=100.0)
    plan_row('plan')
    answer = json.dumps({'status': 'ready', 'provider': 'openai-codex', 'authType': 'oauth'})
    monkeypatch.setattr(billing, 'BILLING_PROBE', lambda _: (0, answer))
    before = _row_jobs(paid_board)
    code, out = go_out(tmp_path, capsys, 1)
    assert code == sessions.STOP and '95%' in out
    assert _row_jobs(paid_board) == before


def test_go_plan_unconfirmed_probe_does_not_bypass_key_limit(monkeypatch):
    caps(openai=100.0)
    plan_row('plan')
    monkeypatch.setattr(billing, 'BILLING_PROBE', lambda _: (1, ''))
    assert '95%' in gate()
    plan_row('plan')
    _probe(monkeypatch, 'oauth')
    monkeypatch.setattr(billing, 'STATE_LOCK_WAIT_S', 0)
    with core.locked(core.lock_file(core.state_file(pi_root(), ROW))):
        assert '95%' in gate()


def test_go_plan_idle_does_not_forget_plan_limit():
    caps(openai=200.0)
    plan_row('plan')
    path = core.state_file(pi_root(), ROW)
    data = json.loads(path.read_text(encoding='utf-8'))
    data[core.KEY_BILLING] = {'openai': [[(NOW - timedelta(hours=2)).isoformat(), 'plan']]}
    path.write_text(json.dumps(data), encoding='utf-8')
    assert plans.mark_plan_out(pi_root(), 'openai', None, NOW)
    assert 'plan-clear' in gate()


@pytest.mark.parametrize('change', ['model', 'key', 'limit', 'write'])
def test_go_plan_changes_during_confirmation(monkeypatch, change):
    caps(openai=100.0)
    plan_row('plan')
    path = core.state_file(pi_root(), ROW)

    def checking(argv):
        assert argv == ['auth', 'check', '--provider', 'openai', '--json', '--no-refresh']
        if change == 'model':
            row_spend(95.0, model='openai/gpt-y', provider_name='openai')
        elif change == 'key':
            plan_row('key')
        elif change == 'limit':
            assert plans.mark_plan_out(pi_root(), 'openai', None, NOW)
        else:
            monkeypatch.setattr(core, 'write_atomic', lambda *args: False)
        return 0, json.dumps({'status': 'ready', 'authType': 'oauth'})

    monkeypatch.setattr(billing, 'BILLING_PROBE', checking)
    assert ('plan-clear' if change == 'limit' else '95%') in gate()
    data = json.loads(path.read_text(encoding='utf-8'))
    if change == 'model':
        assert data[core.KEY_MODEL] == 'openai/gpt-y'
    if change != 'limit':
        assert data[core.KEY_BILLING]['openai'] == [[STAMP, 'key' if change == 'key' else 'plan']]


def test_go_plan_env_key_overrides_previous_plan(monkeypatch):
    caps(openai=100.0)
    plan_row('plan')
    monkeypatch.setattr(billing, 'BILLING_PROBE', lambda _: pytest.fail('probed despite env key'))
    caller = sessions_outside.OutsideCaller(pi_root().parent, CHAT_A, ROW, NAME, state=pi_root())
    assert '95%' in pi_spend.go_gate(caller, NOW, {'OPENAI_API_KEY': 'synthetic'})


def _row_jobs(folder):
    with sessions._reading(folder) as conn:
        own = next(row for row in store.read_sessions(conn) if row['sessionId'] == ROW)
        jobs = store.open_jobs(conn, store.key_of(conn, ROW))
        return own['starts'], own['status'], [(job['id'], job['current'], job['set_aside']) for job in jobs]


def selected_env(model, now, *, ticket='cd' * 16):
    """A shell inherits a random revision. Only a matching observation beside this row identifies its route."""
    env = pi_env(CHAT_A)
    path = core.state_file(pi_root(), ROW)
    row = json.loads(path.read_text(encoding='utf-8'))
    generation = row['selectionOwner']['generation']
    observation = dict(row=ROW, project=row['project'], bound=row['bound'], mark=row['extensionMark'],
                       process=row['processes'][0],
                       generation=generation, revision=cost.selection_revision(ticket, model, generation),
                       tick=cost.selection_tick(), model=model, at=now.isoformat(timespec='milliseconds'))
    assert core.write_atomic(path.with_suffix('.selection'), observation)
    return {**env, 'SINTER_PI_SELECTION': ticket}


def run_selected(env, capsys, number=1):
    capsys.readouterr()
    code = sessions.main(['pi', 'session', 'go', '--entry', f'j{number}'], env, NOW)
    return code, capsys.readouterr().out


@pytest.mark.parametrize('old_cap', [None, 200, 100])
@pytest.mark.parametrize('closing_first', [False, True])
def test_first_job_after_plan_switch(paid_board, capsys, monkeypatch, old_cap, closing_first):
    """The transcript is still on A. Both probes have closed. Only B may decide this first job."""
    caps(anthropic=100, **({} if old_cap is None else {'openai': old_cap}))
    row_spend(95, model='openai/gpt-x')
    path = core.state_file(pi_root(), ROW)
    found = json.loads(path.read_text(encoding='utf-8'))
    found[core.KEY_COST][core.COST_BY_MONTH_PROVIDER][pi_spend.month_key(NOW)]['openai'] = 95
    assert core.write_atomic(path, found)
    env = selected_env('anthropic/claude-x', NOW)
    probes = [('openai', 'plan'), ('anthropic', 'key')]
    for provider_name, kind in probes if closing_first else reversed(probes):
        assert billing._save(path, provider_name, STAMP, kind)
    _probe(monkeypatch, 'oauth')
    before = _row_jobs(paid_board)
    code, text = run_selected(env, capsys)
    assert code == sessions.STOP and "95% of anthropic's cap" in text, text
    assert _row_jobs(paid_board) == before
    after = json.loads(path.read_text(encoding='utf-8'))
    assert after[core.KEY_MODEL] == 'openai/gpt-x' and after[core.KEY_COST] == found[core.KEY_COST]


@pytest.mark.parametrize('stage', ['refresh', 'claim', 'decision'])
def test_go_plan_late_mark_spends_nothing(paid_board, tmp_path, capsys, monkeypatch, stage):
    plan_row('plan')
    assert go_out(tmp_path, capsys, 1)[0] == 0
    before = _row_jobs(paid_board)
    owner, name = {'refresh': (pi_spend, 'refresh_levels'), 'claim': (sessions_outside_verbs, '_claim'),
                   'decision': (sessions_outside.sessions_go, 'go_decision')}[stage]
    original = getattr(owner, name)

    def marked(*args, **kwargs):
        result = original(*args, **kwargs)
        assert plans.mark_plan_out(pi_root(), 'openai', None, NOW)
        return result

    monkeypatch.setattr(owner, name, marked)
    code, out = go_out(tmp_path, capsys, 2)
    assert code == sessions.STOP and 'plan-clear openai' in out
    assert _row_jobs(paid_board) == before
    assert 'already started' in go_out(tmp_path, capsys, 1)[1]


@pytest.mark.parametrize('title', ['Map the hull', 'j1'])
@pytest.mark.parametrize('limit', ['plan', 'key'])
def test_go_plan_old_start_never_inherits_today(paid_board, tmp_path, capsys, monkeypatch, title, limit):
    with sessions._writing(paid_board) as conn:
        third = store.new_job(conn, store.key_of(conn, ROW), title, 'intake', STAMP, 'command', False)
    caps(openai=200.0)
    plan_row(limit)
    for number in (1, 2):
        assert go_out(tmp_path, capsys, number)[0] == 0
    monkeypatch.setitem(globals(), 'NOW', NOW + timedelta(days=1))
    monkeypatch.setitem(globals(), 'STAMP', '2026-10-07T20:00:00Z')
    coordinator_file(tmp_path, SID_C, 102, START + 102, day={**PAID_DAY, 'id': '2026-10-07T09:00:00Z'},
                     grants={ROW: {**PAID_GRANT, 'granted': '2026-10-07T09:30:00Z'}})
    plan_row(limit)
    assert go_out(tmp_path, capsys, third)[0] == 0
    if limit == 'plan':
        assert plans.mark_plan_out(pi_root(), 'openai', None, NOW)
    else:
        caps(openai=100.0)
    before = _row_jobs(paid_board)
    assert go_out(tmp_path, capsys, 1)[0] == sessions.STOP
    assert before == _row_jobs(paid_board)
    assert [start['piJob'] for start in before[0]] == [third] and before[1]['doing'] == title
    assert 'already started' in go_out(tmp_path, capsys, third)[1]


@pytest.mark.parametrize('title', ['Map the hull', 'j1'])
def test_go_plan_ambiguous_legacy_title(paid_board, tmp_path, capsys, title):
    with sessions._writing(paid_board) as conn:
        owner = store.key_of(conn, ROW)
        store.make_current(conn, 1, STAMP)
        third = store.new_job(conn, owner, title, 'intake', STAMP, 'command', True)
        own = next(row for row in store.read_sessions(conn) if row['sessionId'] == ROW)
        start = {'task': title, 'day': PAID_DAY['id'], 'by': 'grant', 'grant': PAID_GRANT['granted'], 'at': STAMP}
        store.write_session(conn, {**own, 'starts': [start]}, STAMP)
    plan_row('plan')
    assert plans.mark_plan_out(pi_root(), 'openai', None, NOW)
    assert go_out(tmp_path, capsys, 1)[0] == sessions.STOP
    assert _row_jobs(paid_board)[2][0][:2] == (third, 1)


@pytest.mark.parametrize('title', ['j1', 'J1', 'Map the hull'])
def test_go_plan_typed_start_only_closes_started_job(paid_board, tmp_path, capsys, title):
    with sessions._writing(paid_board) as conn:
        sibling = store.new_job(conn, store.key_of(conn, ROW), title, 'intake', STAMP, 'command', False)
    plan_row('plan')
    assert go_out(tmp_path, capsys, 1)[0] == 0
    before = _row_jobs(paid_board)
    assert pi(tmp_path, 'done', f'j{sibling}') == 2
    assert before == _row_jobs(paid_board)
    with sessions._reading(paid_board) as conn:
        keys = core.pending_in(conn, core.binding_in(conn, ROW, core.PI_HARNESS), ROW, NOW)
        assert (f'job:{sibling}', 'new') in keys
    assert 'already started' in go_out(tmp_path, capsys, 1)[1]
    assert len(_row_jobs(paid_board)[0]) == 1
    with sessions._writing(paid_board) as conn:
        store.close_job(conn, sibling, 'done', STAMP, 'session')
    assert plans.mark_plan_out(pi_root(), 'openai', None, NOW)
    assert 'already started' in go_out(tmp_path, capsys, 1)[1]
    assert pi(tmp_path, 'done', 'j1') == 0


@pytest.mark.parametrize('extra', ['{', '[]', '{"piStartJobs":null}', '{"piStartJobs":[true]}'])
def test_go_plan_damaged_identity_never_masks_pending(paid_board, tmp_path, capsys, extra):
    plan_row('plan')
    for number in (1, 2):
        assert go_out(tmp_path, capsys, number)[0] == 0
    with sessions._writing(paid_board) as conn:
        bound = core.binding_in(conn, ROW, core.PI_HARNESS)
        conn.execute('UPDATE sessions SET extra = ? WHERE id = ?', (extra, bound.row))
        keys = core.pending_in(conn, bound, ROW, NOW)
    assert ('job:1', 'new') in keys


@pytest.mark.parametrize('change', ['plan', 'key', 'unknown', 'same-key', 'switch', 'missing', 'control'])
def test_go_plan_claim_changes_billing(paid_board, tmp_path, capsys, monkeypatch, change):
    caps(openai=100.0, anthropic=100.0)
    row_spend(95.0, model='openai/gpt-x', provider_name='openai')
    path = core.state_file(pi_root(), ROW)
    assert billing._save(path, 'openai', (NOW - timedelta(seconds=5)).isoformat(timespec='milliseconds'), 'plan')
    _probe(monkeypatch, 'oauth')
    original = sessions_outside._claim
    before = _row_jobs(paid_board)

    def claimed(project):
        original(project)
        monkeypatch.setattr(billing, 'BILLING_PROBE', lambda _: pytest.fail('probe under project claim'))
        later = NOW + timedelta(milliseconds=0 if change == 'same-key' else 150)
        if change == 'switch':
            row_spend(95.0)
        elif change == 'missing':
            data = json.loads(path.read_text(encoding='utf-8'))
            del data[core.KEY_BILLING]
            assert core.write_atomic(path, data)
        elif change != 'control':
            assert billing._save(path, 'openai', later.isoformat(timespec='milliseconds'), change.split('-')[-1])
            if change == 'plan':
                assert plans.mark_plan_out(pi_root(), 'openai', None, later)

    monkeypatch.setattr(sessions_outside_verbs, '_claim', claimed)
    code, line = go_out(tmp_path, capsys, 1)
    if change == 'control':
        assert code == 0 and len(_row_jobs(paid_board)[0]) == 1
    else:
        assert code == sessions.STOP and _row_jobs(paid_board) == before, line


@pytest.mark.parametrize('extra', ['[3,3]', '[1,2],"piStartJobs":[3,3]', '[3,2]', '[3]', '[3,2,1]', '[true,2]'])
def test_pi_identity_damage_never_closes_sibling(paid_board, tmp_path, capsys, extra):
    with sessions._writing(paid_board) as conn:
        third = store.new_job(conn, store.key_of(conn, ROW), 'Never started', 'intake', STAMP, 'command', False)
    plan_row('plan')
    for number in (1, 2):
        assert go_out(tmp_path, capsys, number)[0] == 0
    with sessions._writing(paid_board) as conn:
        bound = core.binding_in(conn, ROW, core.PI_HARNESS)
        conn.execute('UPDATE sessions SET extra = ? WHERE id = ?', ('{"piStartJobs":' + extra + '}', bound.row))
        pending = core.pending_in(conn, bound, ROW, NOW)
    assert pi(tmp_path, 'done', f'j{third}') == 2
    assert (f'job:{third}', 'new') in pending
    assert len(_row_jobs(paid_board)[0]) == 2


@pytest.mark.parametrize('broken', ['[1,1]', '[1,2],"piStartJobs":[1,2]', '[1]', '[1,2,3]'])
def test_pi_damaged_same_day_ids_are_unverified(paid_board, tmp_path, capsys, broken):
    plan_row('plan')
    for number in (1, 2):
        assert go_out(tmp_path, capsys, number)[0] == 0
    with sessions._writing(paid_board) as conn:
        bound = core.binding_in(conn, ROW, core.PI_HARNESS)
        conn.execute('UPDATE sessions SET extra = ? WHERE id = ?', ('{"piStartJobs":' + broken + '}', bound.row))
        pending = core.pending_in(conn, bound, ROW, NOW)
    assert ('job:1', 'new') in pending
    assert plans.mark_plan_out(pi_root(), 'openai', None, NOW)
    before = _row_jobs(paid_board)
    assert go_out(tmp_path, capsys, 1)[0] == sessions.STOP
    assert _row_jobs(paid_board) == before and len(before[0]) == 2


@pytest.mark.parametrize('cap, spend, expected', [(100, 95, 3), (0, 95, 3), (200, 190, 3), (200, 179, 0)])
def test_pi_dollars_after_claim(paid_board, tmp_path, capsys, monkeypatch, cap, spend, expected):
    caps(openai=200.0)
    plan_row('key')
    original = sessions_outside._claim
    before = _row_jobs(paid_board)

    def claimed(project):
        original(project)
        monkeypatch.setattr(billing, 'BILLING_PROBE', lambda _: pytest.fail('probe under project claim'))
        caps(openai=float(cap))
        row_spend(spend, model='openai/gpt-x', provider_name='openai')

    monkeypatch.setattr(sessions_outside_verbs, '_claim', claimed)
    code, line = go_out(tmp_path, capsys, 1)
    assert code == expected
    if expected:
        assert 'paid spend' in line and _row_jobs(paid_board) == before


@pytest.mark.parametrize('source', ['worker', 'ledger', 'unknown', 'unreadable', 'below'])
def test_pi_dollars_recount_local_only(paid_board, tmp_path, capsys, monkeypatch, source):
    caps(openai=200.0)
    plan_row('key')
    original = sessions_outside._claim
    before = _row_jobs(paid_board)

    def claimed(project):
        original(project)
        monkeypatch.setattr(billing, 'BILLING_PROBE', lambda _: pytest.fail('auth under claim'))
        monkeypatch.setattr(pi_state, '_live', lambda _: pytest.fail('process probe under claim'))
        if source in ('worker', 'below'):
            pi_state.write_record(pi_root(), 'j5-1', {'provider': 'openai', 'costUsd': 95 if source == 'worker' else 1})
        elif source == 'ledger':
            pi_state.append_ledger(pi_root(), {'kind': 'end', 'run': 'j5-1', 'provider': 'openai',
                                               'costUsd': 95.0, 'at': STAMP})
        elif source == 'unreadable':
            (pi_root() / pi_state.MODELS_FILE).write_text('{', encoding='utf-8')
        else:
            row_spend(190.0, model='openai/gpt-x', provider_name='unknown')

    monkeypatch.setattr(sessions_outside_verbs, '_claim', claimed)
    code, _ = go_out(tmp_path, capsys, 1)
    assert code == (0 if source == 'below' else sessions.STOP)
    if code:
        assert _row_jobs(paid_board) == before


@pytest.mark.parametrize('delay, expected', [(60, 0), (61, sessions.STOP)])
def test_go_plan_elapsed_during_claim(paid_board, tmp_path, capsys, monkeypatch, delay, expected):
    caps(openai=100.0)
    plan_row('plan')
    _probe(monkeypatch, 'oauth')
    clock = [5.0]
    monkeypatch.setattr(pi_spend, 'monotonic', lambda: clock[0], raising=False)
    original = sessions_outside._claim

    def claimed(project):
        original(project)
        clock[0] += delay

    monkeypatch.setattr(sessions_outside_verbs, '_claim', claimed)
    before = _row_jobs(paid_board)
    assert go_out(tmp_path, capsys, 1)[0] == expected
    if expected:
        assert _row_jobs(paid_board) == before


def test_go_plan_unique_legacy_title_still_resumes(paid_board, tmp_path, capsys):
    with sessions._writing(paid_board) as conn:
        store.make_current(conn, 1, STAMP)
        own = next(row for row in store.read_sessions(conn) if row['sessionId'] == ROW)
        start = {'task': 'Map the hull', 'day': PAID_DAY['id'], 'by': 'grant',
                 'grant': PAID_GRANT['granted'], 'at': STAMP}
        store.write_session(conn, {**own, 'starts': [start]}, STAMP)
    plan_row('plan')
    assert plans.mark_plan_out(pi_root(), 'openai', None, NOW)
    assert 'already started: Map the hull' in go_out(tmp_path, capsys, 1)[1]
    assert _row_jobs(paid_board)[0] == [start]


def test_go_plan_same_day_two_starts(paid_board, tmp_path, capsys):
    with sessions._writing(paid_board) as conn:
        third = store.new_job(conn, store.key_of(conn, ROW), 'Map the hull', 'intake', STAMP, 'command', False)
    plan_row('plan')
    for number in (1, third):
        code, line = go_out(tmp_path, capsys, number)
        assert code == 0 and 'already started' not in line
    assert plans.mark_plan_out(pi_root(), 'openai', None, NOW)
    for number in (1, third):
        assert 'already started: Map the hull' in go_out(tmp_path, capsys, number)[1]
    starts, status, _ = _row_jobs(paid_board)
    assert [s['piJob'] for s in starts] == [1, third] and status['doing'] == 'Map the hull'
    assert [s['task'] for s in starts] == ['Map the hull', 'Map the hull']
    with sessions._reading(paid_board) as conn:
        keys = core.pending_in(conn, core.binding_in(conn, ROW, core.PI_HARNESS), ROW, NOW)
        assert [key for key, kind in keys if kind == 'new'] == ['job:2']


@pytest.mark.parametrize('stop', ['plan', 'key'])
def test_go_plan_same_title_requires_job_identity(paid_board, tmp_path, capsys, stop):
    with sessions._writing(paid_board) as conn:
        key = store.key_of(conn, ROW)
        third = store.new_job(conn, key, 'Map the hull', 'intake', STAMP, 'command', False)
    caps(openai=200.0)
    plan_row(stop)
    assert go_out(tmp_path, capsys, 1)[0] == 0
    assert go_out(tmp_path, capsys, 2)[0] == 0
    if stop == 'plan':
        assert plans.mark_plan_out(pi_root(), 'openai', None, NOW)
    else:
        caps(openai=100.0)
    assert go_out(tmp_path, capsys, third)[0] == sessions.STOP
    with sessions._reading(paid_board) as conn:
        assert store.job(conn, 2)['current'] and not store.job(conn, third)['current']
    for number in (1, 2):
        code, out = go_out(tmp_path, capsys, number)
        assert code == 0 and 'already started' in out
    assert plans.clear_plan_out(pi_root(), 'openai')
    caps(openai=200.0)
    code, out = go_out(tmp_path, capsys, third)
    assert code == 0 and 'already started' not in out
    assert 'already started' in go_out(tmp_path, capsys, third)[1]


def test_go_gate_plan_row_ignores_key_cap(monkeypatch):
    _probe(monkeypatch, 'oauth')
    caps(openai=100.0)
    plan_row('plan')
    assert gate() is None


@pytest.mark.parametrize('kind', ['unknown', 'key', 'broken', None])
def test_go_gate_unknown_billing_gated_as_key(kind):
    caps(openai=100.0)
    plan_row(kind)
    assert plans.mark_plan_out(pi_root(), 'openai', None, NOW)
    assert gate() == "Pi paid spend at 95% of openai's cap: " + STOP_TAIL


@pytest.mark.parametrize('model', ['openai/', 'openai/bad model'])
def test_plan_billing_invalid_model_still_protects_key_cap(model):
    caps(openai=100.0)
    plan_row('plan')
    row_spend(95.0, model=model, provider_name='openai')
    assert gate() == "Pi paid spend at 95% of openai's cap: " + STOP_TAIL


def test_go_gate_plan_row_out_stops(paid_board, tmp_path, capsys):
    plan_row('plan')
    assert plans.mark_plan_out(pi_root(), 'openai-codex', None, NOW)
    assert gate() is None
    assert plans.mark_plan_out(pi_root(), 'openai', None, NOW)
    code, out = go_out(tmp_path, capsys, 1)
    assert code == sessions.STOP and 'pi models plan-clear openai' in out
    assert 'until cleared' in out and 'paid spend' not in out
    assert plans.clear_plan_out(pi_root(), 'openai')
    assert go_out(tmp_path, capsys, 1)[0] == 0


def test_go_gate_damaged_plan_state_stops_plan_only():
    caps(openai=200.0)
    plan_row('plan')
    (pi_root() / core.PLAN_STATE_FILE).write_text('{', encoding='utf-8')
    assert 'plan-state.json' in gate()
    plan_row('key')
    assert gate() is None


def test_gate_local_row_goes():
    """T3-m4: the row on a configured local provider (count caps only) while anthropic is at wind-down."""
    caps(anthropic=200.0)
    row_spend(182.0, model=f'{LOCAL}/model-a')
    assert gate() is None
    row_spend(182.0)
    assert gate() == "Pi paid spend at 91% of anthropic's cap: " + STOP_TAIL


def test_gate_no_model_goes():
    caps(anthropic=200.0)
    row_spend(200.0, model=None)
    assert gate() is None


def test_gate_damaged_models_stops():
    caps(anthropic=200.0)
    row_spend(10.0)
    models = pi_root() / pi_state.MODELS_FILE
    models.write_text('{not json', encoding='utf-8')
    out = gate()
    assert out.startswith(f'{models} cannot be read (')
    assert out.endswith('): fix it, or move it aside to start an empty model list.') and NEWLINE not in out


def test_gate_spent_and_cap_zero():
    """T3-m5: spent at a cap above 0 shows its percent; cap 0 (the user's off switch) has none."""
    caps(anthropic=200.0)
    row_spend(250.0)
    assert gate() == "Pi paid spend at 125% of anthropic's cap: " + STOP_TAIL
    caps(anthropic=0.0)
    row_spend(0.0)
    assert gate() == "Pi paid spend has reached anthropic's cap: " + STOP_TAIL


def test_gate_uncapped_row_reads_no_spend():
    """M2: an uncapped or local row's gate reads no spend: an unreadable ledger cannot stop it."""
    caps(anthropic=200.0)
    (pi_root() / pi_state.LEDGER_FILE).mkdir(parents=True)  # read_bytes: an OSError, not FileNotFoundError
    for model in ('google/gemini-x', f'{LOCAL}/model-a'):
        row_spend(500.0, model=model, provider_name=model.split('/', 1)[0])
        assert gate() is None, model
    assert pi_spend.provider_level(pi_root(), 'google', NOW) == ('none', pi_spend.Spend(0.0, 0.0, 0.0), None)


def test_go_unreadable_row_state_at_wind_down_stops():
    """The row's state there but not a JSON object: the first capped provider at wind-down or spent answers. (The CLI
    refuses such a row earlier, at its extension check: go_gate is called directly.)"""
    caps(anthropic=200.0, openai=100.0)
    other = core.state_file(pi_root(), core.row_id('b' * 36, core.PI_PREFIX))
    other.parent.mkdir(parents=True, exist_ok=True)
    month = pi_spend.month_key(NOW)
    other.write_text(json.dumps({core.KEY_COST: {core.COST_BY_MONTH_PROVIDER: {month: {'openai': 95.0}}}}),
                     encoding='utf-8')
    assert gate() is None  # no state file: no model, no stop
    for text in ('[1, 2]', '{broken'):
        core.state_file(pi_root(), ROW).write_text(text, encoding='utf-8')
        assert gate() == "Pi paid spend at 95% of openai's cap: " + STOP_TAIL
    other.write_text(json.dumps({core.KEY_COST: {core.COST_BY_MONTH_PROVIDER: {month: {'openai': 50.0}}}}),
                     encoding='utf-8')
    assert gate() is None  # none at wind-down
