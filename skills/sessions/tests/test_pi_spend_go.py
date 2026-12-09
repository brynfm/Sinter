"""j402 D4 through Pi `go`: the CLI stops a new job at wind-down and fails closed, on a board without git (fake_tree;
final review T3-m1 moved these off the real-git board); the gate's other cases by direct go_gate calls. Temp roots
only: the project, {pi_state} (conftest: SINTER_PI_STATE), the user's home."""
import json
import os
from pathlib import Path

import pytest

import outside_hook_core as core
import sessions_outside
import sessions_pi_session
import sessions_pi_spend as pi_spend
import sessions_pi_state as pi_state
from helpers import NOW, SID_C, START, coordinated, coordinator_file, crew, project, sessions, store, use_home
from outside_cases import fake_tree, pi_env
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
    return pi_spend.go_gate(caller, NOW)


def pi(tmp_path, *argv):
    return sessions.main(['pi', 'session', *argv], {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), **pi_env(CHAT_A)},
                         NOW)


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

    def broken(caller, now):
        raise RuntimeError('disk gone')
    monkeypatch.setattr(pi_spend, 'go_gate', broken)
    code, out = go_out(tmp_path, capsys, 1)
    assert (code, out) == (sessions.STOP, GATE_FAILED + NEWLINE)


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
