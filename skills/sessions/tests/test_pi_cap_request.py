"""j417: the board's Set cap control -> a `pi-cap` side-bar request -> `sessions.py requests` sets a provider's
monthly paid-spend cap, through the same writer as `pi models budget`. Pi state: conftest's temp folder only."""
import json
import os
from pathlib import Path

import pytest

import sessions_pi_state as pi_state
from test_budget import NOW_MS, ask, paced, requests, role
from test_pi_server import provider

LOCAL = 'sinter-local'
COUNTS = {'monthly_usd': None, 'max_run_usd': None, 'max_turns': 50, 'max_minutes': 10, 'idle_minutes': 5,
          'fix_rounds': 1}
NAME = f'{NOW_MS}-cap0'


def pi_root() -> Path:
    return Path(os.environ['SINTER_PI_STATE'])  # conftest: a temp folder, never the machine's


def models_file() -> Path:
    return pi_root() / pi_state.MODELS_FILE


def capped():
    """anthropic capped at 20 USD a month (per-run cap 2, 3 fix rounds); LOCAL a local provider (count caps only)."""
    pi_root().mkdir(parents=True, exist_ok=True)
    pi_state.save_models(pi_root(), pi_state.Models(
        {}, {'anthropic': pi_state.Budget(20.0, 2.0, None, None, None, 3), LOCAL: pi_state.Budget(**COUNTS)},
        {LOCAL: provider(LOCAL)}))


def cap_request(**fields):
    return {'at': NOW_MS, 'kind': 'pi-cap', **fields}


def test_a_pi_cap_request_sets_the_monthly_cap_and_keeps_the_rest(tmp_path, capsys):
    paced(tmp_path)
    capped()
    before = role(tmp_path).data
    path = ask(tmp_path, NAME, cap_request(provider='anthropic', usd=35.5))
    assert requests(tmp_path, capsys) == [{'id': NAME, 'ok': True, 'said': 'Pi cap anthropic: 35.50 USD a month.'}]
    budget = pi_state.load_models(pi_root()).budgets['anthropic']
    assert (budget.monthly_usd, budget.max_run_usd, budget.fix_rounds) == (35.5, 2.0, 3)
    assert role(tmp_path).data == before and not path.exists()  # the coordinator's record untouched


@pytest.mark.parametrize('usd', [0, 10000])
def test_a_pi_cap_takes_zero_and_the_upper_bound(tmp_path, capsys, usd):
    paced(tmp_path)
    capped()
    ask(tmp_path, NAME, cap_request(provider='anthropic', usd=usd))
    assert requests(tmp_path, capsys)[0]['ok']
    assert pi_state.load_models(pi_root()).budgets['anthropic'].monthly_usd == usd


@pytest.mark.parametrize('fields, said', [
    ({'provider': 'openai', 'usd': 10}, 'refused: openai has no Pi budget: set one first (sessions.py pi models '
                                        'budget openai --monthly-usd N --fix-rounds N)'),
    ({'provider': LOCAL, 'usd': 10}, f'refused: {LOCAL} is a local provider: no spend, so no USD cap'),
    ({'provider': 'anthropic', 'usd': -1}, 'refused: usd must be a number of USD, 0 to 10000, at most 2 decimals'),
    ({'provider': 'anthropic', 'usd': '20'}, 'refused: usd must be a number of USD, 0 to 10000, at most 2 decimals'),
    ({'provider': 'anthropic', 'usd': True}, 'refused: usd must be a number of USD, 0 to 10000, at most 2 decimals'),
    ({'provider': 'anthropic', 'usd': None}, 'refused: usd must be a number of USD, 0 to 10000, at most 2 decimals'),
    ({'provider': 'anthropic', 'usd': 10000.01},
     'refused: usd must be a number of USD, 0 to 10000, at most 2 decimals'),
    ({'provider': 'anthropic', 'usd': 12.345}, 'refused: usd must be a number of USD, 0 to 10000, at most 2 decimals'),
    ({'provider': 'anthropic'}, 'refused: usd must be a number of USD, 0 to 10000, at most 2 decimals'),
    ({'usd': 10}, 'refused: provider must be a provider name'),
    ({'provider': 7, 'usd': 10}, 'refused: provider must be a provider name'),
    ({'provider': 'anthropic', 'usd': 10, 'atOnce': 4}, 'refused: a pi-cap request changes nothing else'),
])
def test_a_bad_pi_cap_request_is_refused_and_writes_nothing(tmp_path, capsys, fields, said):
    paced(tmp_path)
    capped()
    before, data = models_file().read_bytes(), role(tmp_path).data
    path = ask(tmp_path, NAME, cap_request(**fields))
    assert requests(tmp_path, capsys) == [{'id': NAME, 'ok': False, 'said': said}]
    assert models_file().read_bytes() == before and role(tmp_path).data == data and not path.exists()


# Review I2: a huge JSON integer overflows math.isfinite; review M1: a fraction of a cent is no cap.
@pytest.mark.parametrize('usd', ['1' + '0' * 400, '-' + '1' + '0' * 400, '0.000000005', '12.3400001'])
def test_a_huge_or_sub_cent_pi_cap_is_refused_and_the_file_consumed(tmp_path, capsys, usd):
    paced(tmp_path)
    capped()
    before = models_file().read_bytes()
    path = ask(tmp_path, NAME, '{"at": %d, "kind": "pi-cap", "provider": "anthropic", "usd": %s}' % (NOW_MS, usd))
    assert requests(tmp_path, capsys) == [{'id': NAME, 'ok': False, 'said': 'refused: usd must be a number of USD, 0 '
                                                                          'to 10000, at most 2 decimals'}]
    assert models_file().read_bytes() == before and not path.exists()


def test_a_pi_cap_within_float_noise_of_cents_is_stored_rounded(tmp_path, capsys):
    paced(tmp_path)
    capped()
    ask(tmp_path, NAME, cap_request(provider='anthropic', usd=0.1 + 0.2))
    assert requests(tmp_path, capsys)[0]['ok']
    assert pi_state.load_models(pi_root()).budgets['anthropic'].monthly_usd == 0.3


def test_a_nan_pi_cap_is_refused(tmp_path, capsys):
    paced(tmp_path)
    capped()
    before = models_file().read_bytes()
    ask(tmp_path, NAME, '{"at": %d, "kind": "pi-cap", "provider": "anthropic", "usd": NaN}' % NOW_MS)
    assert requests(tmp_path, capsys)[0] == {'id': NAME, 'ok': False, 'said': 'refused: usd must be a number of USD, 0 to '
                                                                       '10000, at most 2 decimals'}
    assert models_file().read_bytes() == before


def test_a_pi_cap_with_no_models_file_is_refused_and_creates_none(tmp_path, capsys):
    paced(tmp_path)
    ask(tmp_path, NAME, cap_request(provider='anthropic', usd=10))
    reply = requests(tmp_path, capsys)[0]
    assert reply['ok'] is False and reply['said'].startswith('refused: anthropic has no Pi budget')
    assert not models_file().exists()


def test_a_pi_cap_request_refreshes_the_level_file(tmp_path, capsys, monkeypatch):
    """The Pi hook reads the cap from the level file (j402 D2): the board path refreshes it as the CLI does."""
    import sessions_pi_models
    calls = []
    monkeypatch.setattr(sessions_pi_models, 'refresh_levels', lambda state, now: calls.append(state))
    paced(tmp_path)
    capped()
    ask(tmp_path, NAME, cap_request(provider='anthropic', usd=30))
    assert requests(tmp_path, capsys)[0]['ok']
    assert calls == [pi_root()]


def test_an_unknown_request_kind_is_refused(tmp_path, capsys):
    paced(tmp_path)
    ask(tmp_path, NAME, {'at': NOW_MS, 'kind': 'other'})
    assert requests(tmp_path, capsys) == [{'id': NAME, 'ok': False, 'said': 'refused: unknown kind other'}]


def test_the_models_file_is_json_the_cli_reads(tmp_path, capsys):
    paced(tmp_path)
    capped()
    ask(tmp_path, NAME, cap_request(provider='anthropic', usd=12.5))
    requests(tmp_path, capsys)
    assert json.loads(models_file().read_text(encoding='utf-8'))['budgets']['anthropic']['monthlyUsd'] == 12.5
