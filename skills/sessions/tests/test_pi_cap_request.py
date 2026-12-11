"""j438: the side bar no longer sets a Pi cap. A `pi-cap` request file (an old extension, or anything that writes one)
is refused and consumed; Set cap types `pi models budget` into a terminal, unrun, and that verb checks the USD value
(0 to CAP_USD_MOST, whole cents). Pi state: conftest's temp folder only."""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

import sessions
import sessions_pi_models
import sessions_pi_state as pi_state
from test_budget import DAY, NOW_MS, ask, paced, requests, role
from test_pi_server import provider

LOCAL = 'sinter-local'
COUNTS = {'monthly_usd': None, 'max_run_usd': None, 'max_turns': 50, 'max_minutes': 10, 'idle_minutes': 5,
          'fix_rounds': 1}
NAME = f'{NOW_MS}-cap0'
NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
REFUSED = ('refused: the side bar no longer applies a cap; reload the window (Set cap types the command for you) or '
           'run sessions.py pi models budget <provider> --monthly-usd <usd>')
BOARD_TS = Path(sessions_pi_models.__file__).resolve().parents[3] / 'mods' / 'sinter-extension' / 'board.ts'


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


def budget(*argv: str) -> int:
    """`pi models budget ...` as the user's terminal runs it; a parser refusal is its exit code."""
    try:
        return sessions.main(['pi', 'models', 'budget', *argv], {}, NOW)
    except SystemExit as raised:
        return int(raised.code or 0)


# -- the request file: refused, consumed, nothing written -------------------------------------------------------------


@pytest.mark.parametrize('body', [
    {'at': NOW_MS, 'kind': 'pi-cap', 'provider': 'anthropic', 'usd': 35.5},
    {'at': NOW_MS, 'kind': 'pi-cap', 'provider': 'anthropic', 'usd': 35.5, 'atOnce': 4},
    {'at': NOW_MS, 'kind': 'pi-cap'},
])
def test_a_pi_cap_request_is_refused_and_consumed(tmp_path, capsys, body):
    paced(tmp_path)
    capped()
    before, data = models_file().read_bytes(), role(tmp_path).data
    path = ask(tmp_path, NAME, body)
    assert requests(tmp_path, capsys) == [{'id': NAME, 'ok': False, 'said': REFUSED}]
    assert models_file().read_bytes() == before and role(tmp_path).data == data and not path.exists()


def test_a_pi_cap_request_names_no_value_from_the_file(tmp_path, capsys):
    """The file is model-writable: the reply holds the command's shape, never its provider or usd."""
    paced(tmp_path)
    capped()
    ask(tmp_path, NAME, {'at': NOW_MS, 'kind': 'pi-cap', 'provider': 'x; rm -rf ~', 'usd': 1})
    assert requests(tmp_path, capsys)[0]['said'] == REFUSED


def test_a_day_request_beside_a_pi_cap_request_still_applies(tmp_path, capsys):
    paced(tmp_path)
    capped()
    ask(tmp_path, f'{NOW_MS - 5000}-a1b2', {'at': NOW_MS - 5000, 'atOnce': 4})
    ask(tmp_path, NAME, {'at': NOW_MS, 'kind': 'pi-cap', 'provider': 'anthropic', 'usd': 30})
    replies = requests(tmp_path, capsys)
    assert [reply['ok'] for reply in replies] == [True, False]
    assert role(tmp_path).day.at_once == 4 and role(tmp_path).day.id == DAY['id']
    assert pi_state.load_models(pi_root()).budgets['anthropic'].monthly_usd == 20.0


def test_an_unknown_request_kind_is_refused(tmp_path, capsys):
    paced(tmp_path)
    ask(tmp_path, NAME, {'at': NOW_MS, 'kind': 'other'})
    assert requests(tmp_path, capsys) == [{'id': NAME, 'ok': False, 'said': 'refused: unknown kind other'}]


def test_cap_request_is_gone():
    assert not hasattr(sessions_pi_models, 'cap_request')


# -- `pi models budget`: the USD checks the request path had ----------------------------------------------------------


@pytest.mark.parametrize('usd', ['nan', 'NaN', 'inf', '-inf', '1e400', '-1', '10000.01', '0.001', '12.345'])
def test_budget_refuses_a_usd_out_of_range_or_finer_than_cents(capsys, usd):
    capped()
    before = models_file().read_bytes()
    assert budget('anthropic', f'--monthly-usd={usd}') == 2  # `=`: argparse reads a bare -inf as an option
    assert 'at most 2 decimals' in capsys.readouterr().err
    assert models_file().read_bytes() == before


def test_budget_refuses_a_max_run_usd_finer_than_cents(capsys):
    capped()
    before = models_file().read_bytes()
    assert budget('anthropic', '--max-run-usd', '0.005') == 2
    assert models_file().read_bytes() == before


@pytest.mark.parametrize('usd, stored', [('0', 0.0), ('10000', 10000.0), ('35.5', 35.5), ('12.30', 12.3)])
def test_budget_takes_zero_to_the_most_in_cents(usd, stored):
    capped()
    assert budget('anthropic', '--monthly-usd', usd) == 0
    held = pi_state.load_models(pi_root()).budgets['anthropic']
    assert (held.monthly_usd, held.max_run_usd, held.fix_rounds) == (stored, 2.0, 3)


@pytest.mark.parametrize('usd', ['-0', '-0.00'])
def test_budget_stores_a_negative_zero_as_zero(usd):
    """Fix M3: -0 parses to -0.0, which json writes as -0.0."""
    capped()
    assert budget('anthropic', f'--monthly-usd={usd}') == 0
    held = pi_state.load_models(pi_root()).budgets['anthropic'].monthly_usd
    assert held == 0 and str(held) == '0.0'
    assert '-0' not in models_file().read_text(encoding='utf-8')


def test_budget_none_still_clears_the_cap():
    capped()
    assert budget('anthropic', '--monthly-usd', 'none') == 0
    assert pi_state.load_models(pi_root()).budgets['anthropic'].monthly_usd is None


def test_budget_refuses_a_usd_cap_on_a_local_provider(capsys):
    capped()
    before = models_file().read_bytes()
    assert budget(LOCAL, '--monthly-usd', '10') == 2
    assert f'{LOCAL} is a local provider: no spend, so no USD cap' in capsys.readouterr().out
    assert models_file().read_bytes() == before


def test_the_extension_copy_of_cap_usd_most_matches():
    """board.ts's capCommand copies CAP_USD_MOST (source: sessions_pi_models.py)."""
    found = re.search(r'const CAP_USD_MOST = ([\d_]+)', BOARD_TS.read_text(encoding='utf-8'))
    assert found is not None and int(found.group(1).replace('_', '')) == sessions_pi_models.CAP_USD_MOST


def test_the_models_file_stays_json_the_cli_reads():
    capped()
    assert budget('anthropic', '--monthly-usd', '12.5') == 0
    assert json.loads(models_file().read_text(encoding='utf-8'))['budgets']['anthropic']['monthlyUsd'] == 12.5
