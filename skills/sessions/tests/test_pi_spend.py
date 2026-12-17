"""Pi spend core (j402 spec D1, D2): one month total per provider (workers + Pi sessions), levels, the level file."""

import json
from datetime import datetime, timedelta, timezone

import pytest

import outside_hook_core as core
import outside_hook_cost as cost
import outside_hook_plan as plans
import sessions_pi_spend as spend
import sessions_pi_state as pi_state
from sessions_base import Refusal
from sessions_pi_spend import Spend
from sessions_pi_state import Budget, Models, append_ledger, save_models

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
MONTH = '2026-12'
STOP = 'finish your current step, commit, then stop: no further step, no new job.'


@pytest.fixture
def state(tmp_path):
    return tmp_path / 'pi-state'


def _end_line(run, provider, usd, at=NOW):
    return {'kind': 'end', 'run': run, 'provider': provider, 'costUsd': usd, 'status': 'done', 'at': at.isoformat()}


def _session(state, row, by_month):
    """A Pi session's state file keeping `by_month` as its cost.byMonthProvider."""
    path = core.state_file(state, row)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({core.KEY_COST: {core.COST_BY_MONTH_PROVIDER: by_month}}), encoding='utf-8')
    return path


def _budget(cap):
    return Budget(cap, None, None, None, None, 1)


def _caps(state, **caps):
    save_models(state, Models({}, {provider: _budget(cap) for provider, cap in caps.items()}))


def _level_file(state):
    return json.loads((state / core.SPEND_LEVEL_FILE).read_text(encoding='utf-8'))


def test_level_edges():
    assert [spend.level(total, 100) for total in (79.99, 80, 89.99, 90, 100, 150)] == [
        'ok', 'warn', 'warn', 'wind-down', 'spent', 'spent']
    assert spend.level(0, 0) == 'spent'
    assert spend.level(5, None) == 'none'
    assert cost.usd_level(10, 20, 5, 8) == 'wind-down'


def test_percent_floor_and_threshold():
    assert cost.percent(89.6, 100) == 89
    assert cost.percent(spend.WIND_DOWN_AT * 7, 7) == 90
    assert cost.percent(1, 0) is None


def test_month_spend_sums(state):
    append_ledger(state, _end_line('j1-1', 'anthropic', 10.0))
    _session(state, 'pi-' + 'a' * 8, {MONTH: {'anthropic': 5.0}})
    _session(state, 'pi-' + 'b' * 8, {MONTH: {'unknown': 2.0}})
    assert spend.sessions_by_provider(state, NOW) == {'anthropic': 5.0, 'unknown': 2.0}
    assert spend.month_spend(state, 'anthropic', NOW) == Spend(10.0, 7.0, 17.0)
    assert spend.month_spend(state, 'anthropic', NOW, sessions={'anthropic': 1.0}) == Spend(10.0, 1.0, 11.0)


def test_month_spend_unknown_not_doubled(state):
    _session(state, 'pi-' + 'b' * 8, {MONTH: {'unknown': 2.0}})
    assert spend.month_spend(state, 'unknown', NOW) == Spend(0.0, 2.0, 2.0)


def test_month_spend_skips_other_month_and_damaged(state):
    append_ledger(state, _end_line('j1-1', 'anthropic', 4.0, NOW - timedelta(days=31)))
    _session(state, 'pi-' + 'a' * 8, {'2026-11': {'anthropic': 99.0}, MONTH: {'anthropic': 1.5}})
    damaged = core.state_file(state, 'pi-' + 'c' * 8)
    damaged.write_text('{', encoding='utf-8')
    (state / core.SESSIONS_FOLDER / 'ag-x.json').write_text(json.dumps(
        {core.KEY_COST: {core.COST_BY_MONTH_PROVIDER: {MONTH: {'anthropic': 50.0}}}}), encoding='utf-8')
    assert spend.month_spend(state, 'anthropic', NOW) == Spend(0.0, 1.5, 1.5)


def test_month_rollover_fixed_zone(state, monkeypatch, tmp_path):
    west = timezone(timedelta(hours=-5))
    monkeypatch.setattr(pi_state, '_local_zone', lambda: west)
    append_ledger(state, _end_line('j1-1', 'anthropic', 4.0, datetime(2026, 11, 30, 23, 59, tzinfo=west)))
    pi_file = tmp_path / 'session.jsonl'
    entries = [{'type': 'session', 'timestamp': '2026-11-01T00:00:00Z'},
               {'type': 'message', 'timestamp': datetime(2026, 12, 1, 0, 1, tzinfo=west).isoformat(),
                'message': {'role': 'assistant', 'provider': 'anthropic', 'model': 'm',
                            'usage': {'cost': {'total': 3.0}}}}]
    pi_file.write_text(''.join(json.dumps(entry) + '\n' for entry in entries), encoding='utf-8')
    counted = cost.cost_update(None, pi_file, zone=west)
    _session(state, 'pi-' + 'a' * 8, counted[core.COST_BY_MONTH_PROVIDER])
    now = datetime(2026, 12, 1, 12, 0, tzinfo=west)
    assert spend.month_key(now) == MONTH
    assert spend.month_spend(state, 'anthropic', now) == Spend(0.0, 3.0, 3.0)


def test_refresh_levels_predicate(state, monkeypatch):
    writes = []
    real = spend._write_atomic

    def spy(path, text, *rest):
        writes.append(path)
        real(path, text, *rest)

    monkeypatch.setattr(spend, '_write_atomic', spy)
    _caps(state, anthropic=100.0, openai=50.0, google=None)
    append_ledger(state, _end_line('j1-1', 'anthropic', 10.0))
    spend.refresh_levels(state, NOW)
    assert writes == [state / core.SPEND_LEVEL_FILE]
    assert _level_file(state) == {'month': MONTH, 'providers': {
        'anthropic': {'workersUsd': 10.0, 'capUsd': 100.0, 'warnUsd': 80.0, 'windDownUsd': 90.0},
        'openai': {'workersUsd': 0.0, 'capUsd': 50.0, 'warnUsd': 40.0, 'windDownUsd': 45.0}}}
    spend.refresh_levels(state, NOW)  # same: no write
    assert len(writes) == 1
    lower = {'anthropic': (Spend(5.0, 0.0, 5.0), 100.0), 'openai': (Spend(0.0, 0.0, 0.0), 50.0)}
    spend.refresh_levels(state, NOW, lower)  # a slower writer never regresses workersUsd
    assert len(writes) == 1 and _level_file(state)['providers']['anthropic']['workersUsd'] == 10.0
    _caps(state, anthropic=200.0, openai=50.0)
    spend.refresh_levels(state, NOW)  # cap change
    assert len(writes) == 2 and _level_file(state)['providers']['anthropic'] == {
        'workersUsd': 10.0, 'capUsd': 200.0, 'warnUsd': 160.0, 'windDownUsd': 180.0}
    spend.refresh_levels(state, NOW + timedelta(days=31))  # new month
    assert len(writes) == 3 and _level_file(state)['month'] == '2027-01'
    assert _level_file(state)['providers']['anthropic']['workersUsd'] == 0.0
    _caps(state, anthropic=200.0, openai=None)
    spend.refresh_levels(state, NOW + timedelta(days=31))  # openai no longer capped: dropped
    assert len(writes) == 4 and list(_level_file(state)['providers']) == ['anthropic']


def test_refresh_levels_never_raises(state, monkeypatch):
    state.mkdir()
    (state / pi_state.MODELS_FILE).write_text('{', encoding='utf-8')
    spend.refresh_levels(state, NOW)
    assert not (state / core.SPEND_LEVEL_FILE).exists()
    _caps(state, anthropic=100.0)

    def refused(*_):
        raise OSError('locked')

    monkeypatch.setattr(spend, '_write_atomic', refused)
    spend.refresh_levels(state, NOW)
    assert not (state / core.SPEND_LEVEL_FILE).exists()


def test_provider_level(state):
    _caps(state, anthropic=10.0)
    append_ledger(state, _end_line('j1-1', 'anthropic', 8.0))
    assert spend.provider_level(state, 'anthropic', NOW) == ('warn', Spend(8.0, 0.0, 8.0), 10.0)
    assert spend.provider_level(state, 'google', NOW) == ('none', Spend(0.0, 0.0, 0.0), None)
    (state / pi_state.MODELS_FILE).write_text('{', encoding='utf-8')
    with pytest.raises(Refusal):
        spend.provider_level(state, 'anthropic', NOW)


def test_texts_exact():
    assert cost.WIND_DOWN_TEXT == "Pi paid spend at {pct}% of {provider}'s cap: " + STOP
    assert cost.SPENT_ZERO_TEXT == "Pi paid spend has reached {provider}'s cap: " + STOP
    assert cost.WARN_TEXT == "Sinter: Pi paid spend {pct}% of {provider}'s cap this month (workers + sessions)."
    assert cost.wind_down_text('anthropic', 90.0, 100.0) == "Pi paid spend at 90% of anthropic's cap: " + STOP
    assert cost.wind_down_text('anthropic', 120.0, 100.0) == "Pi paid spend at 120% of anthropic's cap: " + STOP
    assert cost.wind_down_text('anthropic', 0.0, 0.0) == "Pi paid spend has reached anthropic's cap: " + STOP
    assert cost.warn_text('anthropic', 80.5, 100.0) == \
        "Sinter: Pi paid spend 80% of anthropic's cap this month (workers + sessions)."
    assert cost.warn_text('anthropic', 0.0, 0.0) == "Pi paid spend has reached anthropic's cap: " + STOP  # T1-m3
    tail = ': no new paid work. The cap resets on '
    action = '. Only the user can raise it with sessions.py pi models budget {provider} --monthly-usd N.'
    assert spend.refusal_text('anthropic', Spend(60.0, 30.5, 90.5), 100.0, NOW) == (
        'anthropic paid spend 90.50 of 100.00 USD this month (workers 60.00, Pi sessions 30.50; 90%)' + tail
        + '2027-01-01' + action.format(provider='anthropic'))
    november = datetime(2026, 11, 20, 12, tzinfo=timezone.utc)
    assert spend.refusal_text('openai', Spend(0.0, 0.0, 0.0), 0.0, november) == (
        'openai paid spend 0.00 of 0.00 USD this month (workers 0.00, Pi sessions 0.00)' + tail
        + '2026-12-01' + action.format(provider='openai'))


def test_plan_windows_5h_7d(state):
    now = NOW + timedelta(minutes=55)
    hours = {(now - timedelta(hours=age)).strftime(core.PLAN_HOUR_FORMAT):
             {'input': n, 'output': 2, 'cacheWrite': 3, 'cacheRead': n * 10, 'cost': 12}
             for age, n in [(0, 1), (4, 2), (5, 4), (100, 8), (167, 16), (168, 32), (-1, 64)]}
    path = _session(state, 'pi-a', {})
    path.write_text(json.dumps({'cost': {'planByProvider': {'openai': hours}}}), encoding='utf-8')
    other = _session(state, 'pi-b', {})
    other.write_text(json.dumps({'cost': {'planByProvider': {
        'openai': {'2026-12-15T12': {'input': 100, 'cost': 0}},
        'openai-codex': {'2026-12-15T09': {'cacheRead': 99}}}}}), encoding='utf-8')
    assert cost.plan_windows(path.parent, now.astimezone(timezone(timedelta(hours=-7)))) == {
        'openai': {'tokens5h': 113, 'tokens7d': 156, 'cacheRead5h': 30, 'cacheRead7d': 310},
        'openai-codex': {'tokens5h': 0, 'tokens7d': 0, 'cacheRead5h': 99, 'cacheRead7d': 99}}


def test_plan_windows_damage_is_local(state):
    path = _session(state, 'pi-a', {})
    hour = NOW.strftime(core.PLAN_HOUR_FORMAT)
    bucket = {'input': 7, 'output': -1, 'cacheWrite': True, 'cacheRead': float('inf')}
    plan = {'openai': {hour: bucket, hour + ':00': bucket, '2026-12-14T25': bucket, '2026-12-15T11': []},
            'anthropic': {hour: bucket}, 'openai-codex': [bucket]}
    text = json.dumps({'cost': {'planByProvider': plan}})
    path.write_text(text, encoding='utf-8')
    for name, value in [('ag-b', text), ('pi-b.bak', text), ('pi-c', '{'), ('pi-d', '[' * 1500),
                        ('pi-e', '{"cost":{"planByProvider":[]}}')]:
        (path.parent / (name + '.json')).write_text(value, encoding='utf-8')
    assert cost.plan_windows(path.parent, NOW) == {
        'openai': {'tokens5h': 7, 'tokens7d': 7, 'cacheRead5h': 0, 'cacheRead7d': 0}}
    assert cost.plan_windows(state / 'missing', NOW) == {}


def test_plan_usage_worker_runs_7d(state):
    start = {'kind': 'start', 'provider': 'openai', 'billing': 'plan', 'run': 'j1-1',
             'at': (NOW - timedelta(days=1)).isoformat()}
    lines = [start, dict(start), dict(start, run='j2-1', at=(NOW - timedelta(days=8)).isoformat()),
             dict(start, billing='key', run='j3-1'), dict(start, kind='end', costUsd=5),
             dict(start, run='j4-1', at='bad'), dict(start, run='j5-1', at='2026-12-15T12:00:01Z'),
             dict(start, run='j6-1', provider='anthropic'), dict(start, run='j7-1', at='2026-12-14'),
             dict(start, run='j8-1', provider='openai-codex', at='2026-12-08T13:00:00+01:00')]
    assert spend.plan_usage(state, NOW, Models({}, {}), lines) == [
        {'provider': p, 'tokens5h': 0, 'tokens7d': 0, 'cacheRead5h': 0, 'cacheRead7d': 0,
         'workerRuns7d': 1, 'out': None} for p in ('openai', 'openai-codex')]


def test_plan_usage_only_valid_run_ids(state):
    lines = [{'kind': 'start', 'provider': 'openai', 'billing': 'plan', 'at': NOW.isoformat(), 'run': run}
             for run in ('j12-3', 'j12-3', 'j0-1', 'j12-0', 'j12-3 extra', '', None, 7)]
    usage = spend.plan_usage(state, NOW, Models({}, {}), lines)
    assert [(item['provider'], item['workerRuns7d']) for item in usage] == [('openai', 1)]
    assert spend.plan_usage(state, NOW, Models({}, {}), lines[2:]) == []


def test_plan_usage_includes_only_active_marks_and_configured_plans(state):
    entry = pi_state.ModelEntry('p', 'openai-codex/model', 'off', (), 1, (), '', 'plan')
    models = Models({'p': entry}, {})
    assert plans.mark_plan_out(state, 'openai', NOW + timedelta(seconds=1), NOW)
    usage = spend.plan_usage(state, NOW, models, [])
    assert [item['provider'] for item in usage] == ['openai', 'openai-codex']
    assert usage[0]['out'] == {'since': '2026-12-15T12:00:00Z', 'until': '2026-12-15T12:00:01Z'}
    assert spend.plan_usage(state, NOW + timedelta(seconds=1), models, []) == usage[1:]
    assert spend.plan_usage(state, NOW + timedelta(seconds=1), Models({}, {}), []) == []


def test_sessions_month_sanitises(tmp_path):
    folder = tmp_path / core.SESSIONS_FOLDER
    folder.mkdir()
    spent = {'anthropic': 1.0, 'bad provider': 5.0, 'x' * 90: 1.0, 'google': -1.0, 'openai': float('nan'),
             'mistral': True, 'deepseek': '3', 'xai': float('inf')}
    (folder / ('pi-' + 'a' * 8 + '.json')).write_text(json.dumps(
        {core.KEY_COST: {core.COST_BY_MONTH_PROVIDER: {MONTH: spent}}}), encoding='utf-8')
    (folder / ('pi-' + 'b' * 8 + '.json')).write_text(json.dumps(
        {core.KEY_COST: {core.COST_BY_MONTH_PROVIDER: {MONTH: ['anthropic']}}}), encoding='utf-8')
    (folder / ('pi-' + 'c' * 8 + '.json')).write_text('[1]', encoding='utf-8')
    (folder / ('pi-' + 'd' * 8 + '.json')).write_text('[' * 100_000 + ']' * 100_000, encoding='utf-8')  # M6
    assert cost.sessions_month(folder, MONTH) == {'anthropic': 1.0}
    assert cost.sessions_month(tmp_path / 'missing', MONTH) == {}
