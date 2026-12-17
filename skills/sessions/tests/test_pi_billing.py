"""`pi session billing --provider P` (j484 D4): how an interactive Pi session's provider bills (plan, key or unknown),
appended to the row's state file under its lock. Temp state only (conftest); the probe is the BILLING_PROBE seam,
never real Pi (conftest I3)."""
import json
import random
import subprocess
from datetime import timedelta, timezone

import pytest

import outside_hook_core as core
import outside_hook_cost as cost
import outside_hook_plan as plans
import sessions
import sessions_outside
import sessions_pi_billing as billing
import sessions_pi_models
from helpers import NOW
from outside_cases import pi_env, pi_session_file
from sessions_base import Refusal

CHAT = 'c0ffee00-1111-2222-3333-444455556666'
ARGV = ['auth', 'check', '--provider', 'openai', '--json', '--no-refresh']


def state_path():
    return core.state_file(core.pi_state_dir({}), core.row_id(CHAT, core.PI_PREFIX))


def ready(auth_type, provider='openai'):
    return json.dumps({'status': 'ready', 'provider': provider, 'authType': auth_type})


def fake_probe(monkeypatch, code=0, out='', raised=None):
    """BILLING_PROBE answering (code, out), or raising `raised`; returns the argv list of each call."""
    calls = []

    def probe(argv):
        calls.append(list(argv))
        if raised is not None:
            raise raised
        return code, out
    monkeypatch.setattr(billing, 'BILLING_PROBE', probe)
    return calls


def ask(capsys, provider, now=NOW, shell=None, **env):
    """run_billing from a Pi shell (pi_env: writes the state file when absent, unless `shell` is given)."""
    shell = {**(shell or pi_env(CHAT)), **env}
    assert billing.run_billing(shell, now, provider) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1, out
    return json.loads(out[0])


def history(provider):
    return json.loads(state_path().read_text(encoding='utf-8'))[core.KEY_BILLING][provider]


def stamp(moment):
    return moment.astimezone(timezone.utc).isoformat(timespec='milliseconds')


def output(provider, kind, recorded=True, line=None, key=None):
    return {'provider': provider, 'kind': kind, 'recorded': recorded, 'line': line,
            'key': key or f'billing:{provider}:{kind}'}


@pytest.mark.parametrize('provider, auth_type, kind, line, key, probed', [
    ('openai', 'oauth', 'plan', None, None, True),
    ('openai-codex', 'oauth', 'plan', None, None, True),
    ('openai', 'api_key', 'key', None, None, True),
    ('anthropic', 'oauth', 'key', billing.CLAUDE_POLICY_LINE, 'billing:anthropic:oauth', True),
    ('anthropic', 'api_key', 'key', None, None, True),
    ('google', 'oauth', 'key', None, None, False),
])
def test_billing_kinds(monkeypatch, capsys, provider, auth_type, kind, line, key, probed):
    """oauth on a plan provider = plan; api_key = key; Claude's oauth = key plus the policy line; R14: a provider
    outside the plan providers and anthropic records key without starting Pi."""
    calls = fake_probe(monkeypatch, out=ready(auth_type, provider))
    assert ask(capsys, provider) == output(provider, kind, line=line, key=key)
    assert history(provider) == [[stamp(NOW), kind]]
    assert calls == ([[*ARGV[:3], provider, *ARGV[4:]]] if probed else [])


def test_billing_policy_line_text():
    """D8: the Claude policy line names the fix; it alone may say subscription."""
    assert '/login anthropic' in billing.CLAUDE_POLICY_LINE and 'API key' in billing.CLAUDE_POLICY_LINE
    assert 'subscription' not in billing.BAD_PROVIDER


@pytest.mark.parametrize('provider, variable', [('openai', 'OPENAI_API_KEY'), ('anthropic', 'ANTHROPIC_API_KEY')])
def test_billing_env_key_wins(monkeypatch, capsys, provider, variable):
    """A PROVIDER_ENV variable set in the verb's env: Pi bills that key whatever its login says; Pi not started."""
    calls = fake_probe(monkeypatch, out=ready('oauth', provider))
    assert ask(capsys, provider, **{variable: 'sk-test'}) == output(provider, 'key')
    assert history(provider) == [[stamp(NOW), 'key']] and calls == []
    empty = ask(capsys, provider, now=NOW + timedelta(seconds=1), **{variable: ''})  # empty counts as unset: probed
    assert (empty['kind'], len(calls)) == ('plan' if provider == 'openai' else 'key', 1)


@pytest.mark.parametrize('more', [{}, {'ANTHROPIC_API_KEY': 'sk-test'}])
def test_billing_env_claude_oauth_token_policy_line(monkeypatch, capsys, more):
    """T5-M2: ANTHROPIC_OAUTH_TOKEN in the env is a Claude subscription login: kind key, the Claude policy line and
    its own key, as a Pi oauth login on anthropic; Pi not started."""
    calls = fake_probe(monkeypatch, out=ready('api_key', 'anthropic'))
    token = 'sk-' + 'ant-oat-test'  # split: no tracked token-shaped literal (rehearsal test_redact)
    assert ask(capsys, 'anthropic', ANTHROPIC_OAUTH_TOKEN=token, **more) == output(
        'anthropic', 'key', line=billing.CLAUDE_POLICY_LINE, key='billing:anthropic:oauth')
    assert history('anthropic') == [[stamp(NOW), 'key']] and calls == []


@pytest.mark.parametrize('code, out, raised', [
    (0, '{"status": "missing"}', None),
    (1, ready('oauth'), None),
    (0, 'garbage', None),
    (0, ready('none'), None),
    (0, '', subprocess.TimeoutExpired('pi', billing.BILLING_PROBE_SECONDS)),
    (0, '', OSError('pi gone')),
])
def test_billing_failure_records_unknown(monkeypatch, capsys, code, out, raised):
    """Not ready, exit != 0, no JSON, no login kind, a timeout or OSError: `unknown` recorded, never plan."""
    fake_probe(monkeypatch, code=code, out=out, raised=raised)
    assert ask(capsys, 'openai') == output('openai', 'unknown')
    assert history('openai') == [[stamp(NOW), 'unknown']]


@pytest.mark.parametrize('code, out', [
    (0, ready('oauth', 'openai-codex')), (0, ready('oauth', None)), (0, ready('oauth', ['openai'])),
    (False, ready('oauth')), (0.0, ready('oauth')), (0, ready(['oauth'])),
    (0, '{"status":"ready","authType":"oauth","reason":"credentials_not_configured"}'),
    (0, '{"status":"ready","authType":"api_key","authType":"oauth"}'),
    (0, ready('api_key') + chr(10) + ready('oauth')),
    (0, '[' + chr(10) + ready('oauth') + chr(10)),
    (0, '{"status":"failed","nested":' + chr(10) + ready('oauth')),
])
def test_billing_contradictory_answer(monkeypatch, capsys, code, out):
    fake_probe(monkeypatch, code=code, out=out)
    assert ask(capsys, 'openai') == output('openai', 'unknown')
    assert history('openai') == [[stamp(NOW), 'unknown']]
    with pytest.raises(sessions_pi_models.LoginNotReady):
        sessions_pi_models.auth_check('openai', billing='plan', probe=lambda argv: (code, out))


@pytest.mark.parametrize('out', [
    'Pi diagnostic' + chr(10) + ready('oauth'),
    json.dumps({'status': 'ready', 'authType': 'oauth'}, indent=2),
])
def test_billing_supported_answer(monkeypatch, capsys, out):
    fake_probe(monkeypatch, out=out)
    assert ask(capsys, 'openai') == output('openai', 'plan')
    sessions_pi_models.auth_check('openai', billing='plan', probe=lambda argv: (0, out))


def test_billing_default_probe_times_out_to_unknown(monkeypatch, capsys):
    """R4: the default seam runs Pi through _probe_pi with BILLING_PROBE_SECONDS; a hung Pi maps to unknown."""
    seen = []

    def hung(argv, **options):
        seen.append(options.get('timeout'))
        raise subprocess.TimeoutExpired(argv, options.get('timeout'))
    monkeypatch.setattr(sessions_pi_models, 'pi_command', lambda: ['pi'])
    monkeypatch.setattr(subprocess, 'run', hung)
    monkeypatch.setattr(billing, 'BILLING_PROBE', billing.default_probe)
    assert ask(capsys, 'openai')['kind'] == 'unknown'
    assert seen == [billing.BILLING_PROBE_SECONDS] == [30]


@pytest.mark.parametrize('late_writer', ['session', 'go'])
@pytest.mark.parametrize('second, kind', [(15, 'key'), (20, 'unknown')])
def test_billing_overlapping_writers(tmp_path, monkeypatch, capsys, late_writer, second, kind):
    """One writer is still probing when the other completes. No thread or real Pi."""
    shell = pi_env(CHAT, tmp_path)
    path, file = state_path(), pi_session_file(CHAT)
    model = 'openai/gpt-5'
    entry = {'type': 'message', 'timestamp': stamp(NOW + timedelta(seconds=10)),
             'message': {'role': 'assistant', 'provider': 'openai', 'model': 'gpt-5',
                         'timestamp': int((NOW + timedelta(seconds=1)).timestamp() * 1000),
                         'usage': {'input': 40, 'cost': {'total': 4}}}}
    with file.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(entry) + '\n')
    row = billing._save(path, 'openai', stamp(NOW), 'plan')
    row[core.KEY_MODEL] = model
    held = cost.cost_update(None, file, billing=row[core.KEY_BILLING], now=NOW + timedelta(seconds=12))
    assert held[core.COST_HELD] and core.write_atomic(path, {**row, core.KEY_COST: held})
    early, closing = NOW + timedelta(seconds=second), NOW + timedelta(seconds=20)

    def delayed(argv):
        with monkeypatch.context() as patch:
            fake_probe(patch, out=ready('oauth'))
            if late_writer == 'session':
                billing.confirm_plan(path, 'openai', model, closing, shell)
            else:
                ask(capsys, 'openai', now=closing, shell=shell)
        # Hook replay between completions must see the other writer's reservation.
        middle = json.loads(path.read_text(encoding='utf-8'))
        middle[core.KEY_COST] = cost.cost_update(middle[core.KEY_COST], file, billing=middle[core.KEY_BILLING],
                                                 now=closing + timedelta(seconds=1))
        assert middle[core.KEY_COST][core.COST_HELD] == held[core.COST_HELD]
        assert core.write_atomic(path, middle)
        return (0, ready('api_key')) if kind == 'key' else (1, '')

    monkeypatch.setattr(billing, 'BILLING_PROBE', delayed)
    if late_writer == 'session':
        ask(capsys, 'openai', now=early, shell=shell)
    else:
        assert billing.confirm_plan(path, 'openai', model, early, shell) is None
    latest = json.loads(path.read_text(encoding='utf-8'))
    assert latest[core.KEY_COST][core.COST_HELD] == held[core.COST_HELD]
    accounted = cost.cost_update(latest[core.KEY_COST], file, billing=latest[core.KEY_BILLING],
                                 now=closing + timedelta(seconds=2))
    assert accounted[core.COST_OFFSET] == held[core.COST_OFFSET]
    assert accounted[core.COST_BY_MONTH_PROVIDER] == {'2026-10': {'openai': 4}}
    assert core.COST_PLAN_BY_PROVIDER not in accounted
    assert cost.cost_update(accounted, file, billing=latest[core.KEY_BILLING],
                            now=closing + timedelta(seconds=2)) == accounted


@pytest.mark.parametrize('ending', ['shutdown', 'expiry'])
def test_billing_abandoned_probe(tmp_path, monkeypatch, capsys, ending):
    shell = pi_env(CHAT, tmp_path)
    path, file = state_path(), pi_session_file(CHAT)
    row = billing._save(path, 'openai', stamp(NOW), 'plan')
    with file.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'type': 'message', 'timestamp': stamp(NOW + timedelta(seconds=1)), 'message': {
            'role': 'assistant', 'provider': 'openai', 'model': 'm', 'usage': {'cost': 2}}}) + '\n')
    row[core.KEY_COST] = cost.cost_update(None, file, billing=row[core.KEY_BILLING], now=NOW + timedelta(seconds=2))
    row[core.KEY_SUCCESSOR] = 'pi-next'
    assert core.write_atomic(path, row)

    def abandoned(argv):
        patch.setattr(core, 'write_atomic', lambda *args: False)
        return 0, ready('api_key')

    with monkeypatch.context() as patch:
        patch.setattr(billing, 'BILLING_PROBE', abandoned)
        assert not ask(capsys, 'openai', now=NOW + timedelta(seconds=3), shell=shell)['recorded']
    saved = billing._save(path, 'openai', stamp(NOW + timedelta(seconds=4)), 'plan')
    assert saved[core.KEY_SUCCESSOR] == 'pi-next'
    held = cost.cost_update(saved[core.KEY_COST], file, billing=saved[core.KEY_BILLING], now=NOW + timedelta(seconds=5))
    assert held[core.COST_HELD]
    now = NOW + timedelta(seconds=6 if ending == 'shutdown' else 2 + cost.HOLD_MIN_S)  # held since NOW + 2 s
    paid = cost.cost_update(held, file, billing=saved[core.KEY_BILLING], now=now, final=ending == 'shutdown')
    assert paid[core.COST_BY_MONTH_PROVIDER] == {'2026-10': {'openai': 2}}
    assert cost.cost_update(paid, file, billing=saved[core.KEY_BILLING], now=now) == paid


def test_billing_reservations_are_independent_and_bounded(tmp_path, monkeypatch):
    pi_env(CHAT, tmp_path)
    path, when = state_path(), stamp(NOW)
    row = billing._save(path, 'openai', when, 'plan')
    row[core.KEY_MODEL] = 'openai/demo'
    assert core.write_atomic(path, row)
    tokens = [billing._reserve(path, 'openai', when) for _ in range(cost.PENDING_MOST)]
    assert None not in tokens and len(set(tokens)) == len(tokens)
    assert billing._reserve(path, 'openai', when) is None
    monkeypatch.setattr(billing, 'BILLING_PROBE', lambda _: pytest.fail('no slot for confirmation'))
    assert billing.confirm_plan(path, 'openai', 'openai/demo', NOW, {}) is None
    first = billing._save(path, 'openai', when, 'plan', token=tokens[0])
    assert set(cost.pending_probes(first[core.KEY_BILLING], 'openai')) == set(tokens[1:])
    assert plans.plan_provider(first, NOW) is None
    assert plans.plan_provider(first, NOW, include_idle=True) == 'openai'
    moment = NOW + timedelta(seconds=cost.HOLD_MIN_S)  # the full reservations expire to unknown
    later = stamp(moment)
    fresh = billing._reserve(path, 'openai', later)
    assert fresh and fresh not in tokens
    before = path.read_bytes()
    assert billing._save(path, 'openai', when, 'plan', token=tokens[-1]) is None
    assert path.read_bytes() == before
    last = billing._save(path, 'openai', later, 'plan', token=fresh)
    assert cost.pending_probes(last[core.KEY_BILLING], 'openai') == {}
    assert plans.plan_provider(last, moment) == 'openai'


def test_billing_confirmation_requires_registration(tmp_path, monkeypatch):
    pi_env(CHAT, tmp_path)
    path = state_path()
    row = billing._save(path, 'openai', stamp(NOW), 'plan')
    row[core.KEY_MODEL] = 'openai/demo'
    assert core.write_atomic(path, row)
    monkeypatch.setattr(core, 'write_atomic', lambda *args: False)
    monkeypatch.setattr(billing, 'BILLING_PROBE', lambda _: pytest.fail('no confirmation without registration'))
    assert billing.confirm_plan(path, 'openai', 'openai/demo', NOW, {}) is None
    assert json.loads(path.read_text(encoding='utf-8')) == row


def interval_row(tmp_path):
    shell = pi_env(CHAT, tmp_path)
    path, file = state_path(), pi_session_file(CHAT)
    with file.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'type': 'message', 'timestamp': stamp(NOW + timedelta(seconds=10)), 'message': {
            'role': 'assistant', 'provider': 'openai', 'model': 'gpt-5',
            'timestamp': int((NOW + timedelta(seconds=1)).timestamp() * 1000),
            'usage': {'input': 40, 'cost': 4}}}) + '\n')
    row = billing._save(path, 'openai', stamp(NOW), 'plan')
    row[core.KEY_MODEL] = 'openai/gpt-5'
    row[core.KEY_COST] = cost.cost_update(None, file, billing=row[core.KEY_BILLING], now=NOW + timedelta(seconds=12))
    assert row[core.KEY_COST][core.COST_HELD] and core.write_atomic(path, row)
    return shell, path, file


@pytest.mark.parametrize('go_first', [True, False])
def test_billing_order_earlier_plan(tmp_path, go_first):
    _, path, file = interval_row(tmp_path)
    plan, key = NOW + timedelta(seconds=15), NOW + timedelta(seconds=20)
    go = billing._reserve(path, 'openai', stamp(plan))
    session = billing._reserve(path, 'openai', stamp(key))
    assert go and session
    writes = [(stamp(plan), 'plan', ('openai/gpt-5', plan), go), (stamp(key), 'key', None, session)]
    for when, kind, expected, token in writes if go_first else reversed(writes):
        saved = billing._save(path, 'openai', when, kind, expected, token)
        if expected:
            assert saved is None
    row = json.loads(path.read_text(encoding='utf-8'))
    assert plans.plan_provider(row, key) is None
    booked = cost.cost_update(row[core.KEY_COST], file, billing=row[core.KEY_BILLING], now=key)
    assert booked[core.COST_BY_DAY] == {}
    assert booked[core.COST_PLAN_BY_PROVIDER]['openai'][NOW.strftime(core.PLAN_HOUR_FORMAT)]['input'] == 40
    assert cost.cost_update(None, file, billing=row[core.KEY_BILLING], now=key) == booked


@pytest.mark.parametrize('writer', ['go', 'session'])
@pytest.mark.parametrize('stale', [15, 15.1])
def test_billing_order_published_after_replay(tmp_path, monkeypatch, capsys, writer, stale):
    shell, path, file = interval_row(tmp_path)
    now = NOW + timedelta(seconds=16)
    row = billing._save(path, 'openai', stamp(NOW + timedelta(seconds=15.1)), 'plan')
    booked = cost.cost_update(row[core.KEY_COST], file, billing=row[core.KEY_BILLING], now=now)
    assert booked[core.COST_PLAN_BY_PROVIDER]['openai'][NOW.strftime(core.PLAN_HOUR_FORMAT)]['input'] == 40
    assert core.write_atomic(path, {**row, core.KEY_COST: booked})
    fake_probe(monkeypatch, out=ready('api_key'))
    requested = NOW + timedelta(seconds=stale)
    if writer == 'go':
        assert billing.confirm_plan(path, 'openai', 'openai/gpt-5', requested, shell) is None
    else:
        assert ask(capsys, 'openai', now=requested, shell=shell) == output('openai', 'key')
    saved = json.loads(path.read_text(encoding='utf-8'))
    assert saved[core.KEY_COST] == booked
    assert cost.cost_update(None, file, billing=saved[core.KEY_BILLING], now=now) == booked
    assert plans.plan_provider(saved, now) is None


def test_billing_order_backdated_plan_cannot_restore_exemption(tmp_path, monkeypatch, capsys):
    shell, path, file = interval_row(tmp_path)
    now = NOW + timedelta(seconds=20)
    row = billing._save(path, 'openai', stamp(now), 'key')
    paid = cost.cost_update(row[core.KEY_COST], file, billing=row[core.KEY_BILLING], now=now)
    assert paid[core.COST_BY_DAY] == {'2026-10-06': 4}
    assert core.write_atomic(path, {**row, core.KEY_COST: paid})
    fake_probe(monkeypatch, out=ready('oauth'))
    ask(capsys, 'openai', now=NOW + timedelta(seconds=15), shell=shell)
    saved = json.loads(path.read_text(encoding='utf-8'))
    assert plans.plan_provider(saved, now + timedelta(seconds=1)) is None
    assert cost.cost_update(None, file, billing=saved[core.KEY_BILLING], now=now) == paid


@pytest.mark.parametrize('writer', ['go', 'session'])
def test_billing_order_backdated_plan_keeps_limit_evidence(tmp_path, monkeypatch, capsys, writer):
    shell, path, file = interval_row(tmp_path)
    now = NOW + timedelta(seconds=16)
    row = billing._save(path, 'openai', stamp(now), 'plan')
    row[core.KEY_COST] = cost.cost_update(row[core.KEY_COST], file, billing=row[core.KEY_BILLING], now=now)
    assert core.write_atomic(path, row)
    fake_probe(monkeypatch, out=ready('oauth'))
    requested = NOW + timedelta(seconds=15)
    if writer == 'go':
        assert billing.confirm_plan(path, 'openai', 'openai/gpt-5', requested, shell) is None
    else:
        assert ask(capsys, 'openai', now=requested, shell=shell) == output('openai', 'plan', recorded=False)
    saved = json.loads(path.read_text(encoding='utf-8'))
    assert plans.plan_provider(saved, requested) is None
    assert plans.plan_provider(saved, now + timedelta(seconds=90), include_idle=True) == 'openai'
    assert saved == row


def test_billing_first_opening_in_flight(tmp_path):
    pi_env(CHAT, tmp_path)
    path, file = state_path(), pi_session_file(CHAT)
    token = billing._reserve(path, 'openai', stamp(NOW))
    with file.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'type': 'message', 'timestamp': stamp(NOW + timedelta(seconds=5)), 'message': {
            'role': 'assistant', 'provider': 'openai', 'model': 'm', 'usage': {'input': 7, 'cost': 2}}}) + '\n')
    row = json.loads(path.read_text(encoding='utf-8'))
    held = cost.cost_update(None, file, billing=row[core.KEY_BILLING], now=NOW + timedelta(seconds=7))
    assert held[core.COST_HELD] and held[core.COST_BY_DAY] == {}
    assert core.write_atomic(path, {**row, core.KEY_COST: held})
    assert billing._save(path, 'openai', stamp(NOW), 'plan', token=token)
    closed = billing._save(path, 'openai', stamp(NOW + timedelta(seconds=10)), 'plan')
    booked = cost.cost_update(closed[core.KEY_COST], file, billing=closed[core.KEY_BILLING],
                              now=NOW + timedelta(seconds=11))
    assert booked[core.COST_BY_DAY] == {}
    assert booked[core.COST_PLAN_BY_PROVIDER]['openai'][NOW.strftime(core.PLAN_HOUR_FORMAT)]['input'] == 7


def test_billing_order_replacement_lost_reservation(tmp_path):
    _, path, _ = interval_row(tmp_path)
    plan = NOW + timedelta(seconds=15)
    token = billing._reserve(path, 'openai', stamp(plan))
    assert token
    replacement = {core.KEY_MODEL: 'openai/other', core.KEY_BILLING: {
        'openai': [[stamp(NOW + timedelta(seconds=20)), 'key']]}}
    assert core.write_atomic(path, replacement)
    before = path.read_bytes()
    assert billing._save(path, 'openai', stamp(plan), 'plan', ('openai/gpt-5', plan), token) is None
    assert path.read_bytes() == before


@pytest.mark.parametrize('first', ['key', 'unknown', 'plan'])
@pytest.mark.parametrize('count', [15, 16, 17])
@pytest.mark.parametrize('suffix', ['+00:00', 'Z'])
def test_billing_order_tie_rollover(first, count, suffix):
    row = {core.KEY_MODEL: 'openai/demo', core.KEY_BILLING: {}}
    billing._append(row, 'openai', stamp(NOW), first)
    for _ in range(count):
        billing._append(row, 'openai', stamp(NOW).replace('+00:00', suffix), 'plan')
    assert len(row[core.KEY_BILLING]['openai']) == billing.BILLING_KEPT
    eligible = plans.plan_provider(row, NOW)
    later = NOW + timedelta(seconds=4)
    billing._append(row, 'openai', stamp(later), 'plan')
    probes = row[core.KEY_BILLING]['openai']
    assert len(probes) == billing.BILLING_KEPT and probes[-1] == [stamp(later), 'plan']
    assert plans.plan_provider(row, later) == 'openai'
    kind = cost.entry_kind(probes, NOW + timedelta(seconds=3), NOW + timedelta(seconds=1))
    assert (eligible, kind) == (('openai', 'plan') if first == 'plan' else (None, 'key'))


def test_billing_history_sorted_last_16(monkeypatch, capsys):
    """20 calls with shuffled times: the last BILLING_KEPT kept, sorted by stamp (sub-second order, R5)."""
    fake_probe(monkeypatch, out=ready('oauth'))
    steps = list(range(20))
    random.Random(7).shuffle(steps)
    for step in steps:
        ask(capsys, 'openai', now=NOW + timedelta(milliseconds=250 * step))
    assert billing.BILLING_KEPT == 16
    assert history('openai') == [[stamp(NOW + timedelta(milliseconds=250 * step)), 'plan'] for step in range(4, 20)]


def test_billing_lock_busy_not_recorded(monkeypatch, capsys):
    """The state file's lock held past the wait: nothing written, recorded false, exit 0."""
    fake_probe(monkeypatch, out=ready('oauth'))
    monkeypatch.setattr(billing, 'STATE_LOCK_WAIT_S', 0.05)
    pi_env(CHAT)
    path = state_path()
    before = path.read_bytes()
    core.lock_file(path).write_text('', encoding='utf-8')
    assert ask(capsys, 'openai') == output('openai', 'plan', recorded=False)
    assert path.read_bytes() == before


def test_billing_creates_missing_file(monkeypatch, capsys):
    """No state file yet (the hook's first start not run): created holding billing alone."""
    fake_probe(monkeypatch, out=ready('oauth'))
    shell = pi_env(CHAT)
    state_path().unlink()
    assert ask(capsys, 'openai', shell=shell)['recorded'] is True
    assert json.loads(state_path().read_text(encoding='utf-8')) == {core.KEY_BILLING: {'openai': [[stamp(NOW), 'plan']]}}


@pytest.mark.parametrize('damaged', ['{not json', '[1, 2]', '"text"'])
def test_billing_damaged_file_untouched(monkeypatch, capsys, damaged):
    """JSON damaged or not an object: left as it is, recorded false, exit 0."""
    fake_probe(monkeypatch, out=ready('oauth'))
    pi_env(CHAT)
    state_path().write_text(damaged, encoding='utf-8')
    assert ask(capsys, 'openai') == output('openai', 'plan', recorded=False)
    assert state_path().read_text(encoding='utf-8') == damaged


def test_billing_keeps_other_keys_and_providers(monkeypatch, capsys):
    """The write adds to billing[P] only: other keys and providers stay; damaged entries of P dropped."""
    fake_probe(monkeypatch, out=ready('api_key'))
    pi_env(CHAT)
    data = json.loads(state_path().read_text(encoding='utf-8'))
    old = {'google': [['2026-10-06T19:00:00.000+00:00', 'key']], 'openai': [['x'], 7, ['2026-10-06T19:00:00.000+00:00',
                                                                                     'plan']]}
    state_path().write_text(json.dumps({**data, core.KEY_BILLING: old}), encoding='utf-8')
    ask(capsys, 'openai')
    after = json.loads(state_path().read_text(encoding='utf-8'))
    assert after == {**data, core.KEY_BILLING: {'google': old['google'], 'openai': [
        ['2026-10-06T19:00:00.000+00:00', 'plan'], [stamp(NOW), 'key']]}}


def test_billing_unparseable_stamps_dropped_per_item(monkeypatch, capsys):
    """T5-M1: a stamp that does not parse is dropped per item on write (the file heals); on read it voids the whole
    history (ruling T5-M1 read side, plan M9: key)."""
    fake_probe(monkeypatch, out=ready('api_key'))
    pi_env(CHAT)
    data = json.loads(state_path().read_text(encoding='utf-8'))
    good = '2026-10-06T19:00:00.000+00:00'
    old = {'openai': [['zzz', 'plan'], [good, 'plan'], ['2026-13-40T99:00:00.000+00:00', 'key']]}
    state_path().write_text(json.dumps({**data, core.KEY_BILLING: old}), encoding='utf-8')
    ask(capsys, 'openai')
    assert history('openai') == [[good, 'plan'], [stamp(NOW), 'key']]
    assert cost._probes([[good, 'plan'], ['zzz', 'key'], [stamp(NOW), 'key']]) == []
    assert [kind for _, kind in cost._probes(history('openai'))] == ['plan', 'key']


def test_billing_probe_argv(monkeypatch, capsys):
    calls = fake_probe(monkeypatch, out=ready('oauth'))
    ask(capsys, 'openai')
    assert calls == [ARGV]


@pytest.mark.parametrize('provider', ['google', 'local-a'])
def test_billing_other_provider_no_probe(monkeypatch, capsys, provider):
    """R14: only the plan providers and anthropic are probed; others record key without starting Pi."""
    calls = fake_probe(monkeypatch, out=ready('oauth'))
    assert ask(capsys, provider) == output(provider, 'key')
    assert calls == []


def test_conftest_replaces_billing_probe(capsys):
    """I3: inside a test the seam is never the module default (which starts real Pi); its answer = not ready."""
    assert billing.BILLING_PROBE is not billing.default_probe
    assert ask(capsys, 'openai')['kind'] == 'unknown'


def test_billing_refuses_without_writing(tmp_path, monkeypatch, capsys):
    """Refused before any probe or write, as the lease verb: no Pi caller (Claude Code's text, a plain terminal's), a
    provider name Pi would not print."""
    calls = fake_probe(monkeypatch, out=ready('oauth'))
    pi_env(CHAT)
    before = state_path().read_bytes()
    texts = sessions_outside.PI.texts
    for env, said in (({'CLAUDE_CODE_SESSION_ID': CHAT}, texts.only), ({}, texts.no_id)):
        with pytest.raises(Refusal) as refusal:
            billing.run_billing(env, NOW, 'openai')
        assert str(refusal.value) == said
    for name in ('Open AI', '', '-x', '../x'):
        with pytest.raises(Refusal) as refusal:
            billing.run_billing(pi_env(CHAT), NOW, name)
        assert str(refusal.value) == billing.BAD_PROVIDER.format(provider=name)
    assert calls == [] and state_path().read_bytes() == before


def test_billing_route_and_parser(tmp_path, monkeypatch, capsys):
    """`pi session billing --provider P` reaches run_billing (call-time import)."""
    fake_probe(monkeypatch, out=ready('oauth'))
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), **pi_env(CHAT)}
    assert sessions.main(['pi', 'session', 'billing', '--provider', 'openai'], env, NOW) == 0
    assert json.loads(capsys.readouterr().out) == output('openai', 'plan')
    assert history('openai') == [[stamp(NOW), 'plan']]
