"""`pi models` (j240 Task 2, spec D1): the list with budgets, month spend and track record, TIER_UP; the admin verbs
add, set, remove, budget, apply from the user's terminal only; add's checks through the PI_PROBE seam (never real Pi)."""
import json
from datetime import datetime, timezone

import pytest

import outside_hook_core as core
import outside_hook_plan as plans
import sessions
import sessions_directory
import sessions_pi_models
from sessions_pi_state import (Budget, ModelEntry, Models, append_ledger, load_models, save_models, state_dir,
                               write_record)

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
TABLE = ('provider   model             context  max-out  thinking  images\n'
         'anthropic  claude-haiku-4-5  200K     64K      yes       yes\n'
         'anthropic  claude-sonnet-4-5 200K     64K      yes       yes\n'
         'google     gemini-flash      1M       64K      yes       yes\n')
HAIKU = ['add', 'haiku', '--model', 'anthropic/claude-haiku-4-5', '--thinking', 'off']


@pytest.fixture
def state():
    return state_dir({})


@pytest.fixture
def probe(monkeypatch):
    """A fake Pi: --list-models prints TABLE; auth check answers ready with an API key unless told otherwise."""
    fake = {'listed': TABLE, 'auth': {}, 'calls': []}

    def answer(argv):
        fake['calls'].append(list(argv))
        if argv[0] == '--list-models':
            return 0, fake['listed']
        provider = argv[argv.index('--provider') + 1]
        said = fake['auth'].get(provider, {'status': 'ready', 'provider': provider, 'authType': 'api_key'})
        return (0 if said['status'] == 'ready' else 1), json.dumps(said)

    monkeypatch.setattr(sessions_pi_models, 'PI_PROBE', answer)
    return fake


def pi(*argv, **env):
    return sessions.main(['pi', 'models', *argv], env, NOW)


def test_models_add_checks_listed_ready_apikey(state, probe, capsys):
    probe['listed'] = TABLE.replace('claude-haiku-4-5', 'claude-haiku-9')
    assert pi(*HAIKU) == 2
    assert 'is not in `pi --list-models claude-haiku-4-5`' in capsys.readouterr().out
    probe['listed'] = TABLE
    probe['auth'] = {'anthropic': {'status': 'not_ready', 'provider': 'anthropic',
                                   'reason': 'credentials_not_configured'}}
    assert pi(*HAIKU) == 2
    assert 'anthropic is not ready in Pi' in capsys.readouterr().out
    probe['auth'] = {'anthropic': {'status': 'ready', 'provider': 'anthropic', 'authType': 'oauth'}}
    assert pi(*HAIKU) == 2
    assert 'not an API key' in capsys.readouterr().out
    assert not (state / 'models.json').exists()
    probe['auth'], probe['calls'] = {}, []
    assert pi(*HAIKU, '--notes', 'cheap one') == 0
    assert 'sessions.py pi models set haiku --tiers TIER,...' in capsys.readouterr().out
    assert load_models(state).entries == {
        'haiku': ModelEntry('haiku', 'anthropic/claude-haiku-4-5', 'off', (), 1, (), 'cheap one')}  # new: no tiers
    assert probe['calls'] == [['--list-models', 'claude-haiku-4-5'],
                              ['auth', 'check', '--provider', 'anthropic', '--json', '--no-refresh']]
    assert pi(*HAIKU) == 2
    assert 'on the list already: change it with sessions.py pi models set haiku' in capsys.readouterr().out
    assert pi('add', 'Bad', '--model', 'anthropic/claude-haiku-4-5', '--thinking', 'off') == 2
    assert 'lowercase letters, digits and hyphens' in capsys.readouterr().out


def test_models_add_api_model_needs_thinking(state, probe, capsys):
    """j374 D3: only a local provider's model defaults to off; an API model without --thinking is refused."""
    assert pi('add', 'haiku', '--model', 'anthropic/claude-haiku-4-5') == 2
    assert '--thinking' in capsys.readouterr().out
    assert not (state / 'models.json').exists() and probe['calls'] == []


def test_models_add_refuses_env_key(state, probe, capsys):
    assert pi(*HAIKU, ANTHROPIC_API_KEY='sk-test') == 2
    assert 'ANTHROPIC_API_KEY' in capsys.readouterr().out
    flash = ['add', 'flash', '--model', 'google/gemini-flash', '--thinking', 'low']
    assert pi(*flash, '--project', 'C:/Dev/Acme', GOOGLE_API_KEY='g') == 2
    assert 'GOOGLE_API_KEY' in capsys.readouterr().out
    assert pi(*flash) == 2  # not anthropic: code leaves the machine, so the projects are named
    assert 'name each project' in capsys.readouterr().out
    assert probe['calls'] == [] and not (state / 'models.json').exists()
    assert pi(*flash, '--project', 'C:/Dev/Acme', ANTHROPIC_API_KEY='sk-test') == 0  # another provider's key
    assert load_models(state).entries['flash'].projects == (str(sessions_pi_models.project_path('C:/Dev/Acme')),)


def test_models_admin_verbs_terminal_only(state, probe, capsys, tmp_path):
    save_models(state, Models({'haiku': ModelEntry('haiku', 'anthropic/claude-haiku-4-5', 'off', (), 1, (), '')}, {}))
    before = (state / 'models.json').read_bytes()
    applied = tmp_path / 'apply.json'
    applied.write_text(json.dumps({'entries': [], 'budgets': {}}), encoding='utf-8')
    for argv in (HAIKU, ['set', 'haiku', '--notes', 'x'], ['remove', 'haiku'], ['budget', 'anthropic',
                 '--fix-rounds', '2'], ['apply', str(applied)]):
        assert pi(*argv, CLAUDE_CODE_SESSION_ID='a-session') == 2, argv
        assert capsys.readouterr().out.strip() == sessions_directory.TERMINAL_ONLY
    assert probe['calls'] == [] and (state / 'models.json').read_bytes() == before
    assert pi(CLAUDE_CODE_SESSION_ID='a-session') == 0  # the list reads only: a session may
    assert 'haiku' in capsys.readouterr().out


def test_plan_clear_verb(state, probe, capsys):
    assert plans.mark_plan_out(state, 'openai', None, NOW)
    assert plans.mark_plan_out(state, 'openai-codex', None, NOW)
    path = state / core.PLAN_STATE_FILE
    before = path.read_bytes()
    assert pi('plan-clear', 'openai', CLAUDE_CODE_SESSION_ID='a-session') == 2
    assert capsys.readouterr().out.strip() == sessions_directory.TERMINAL_ONLY
    assert pi('plan-clear', 'anthropic') == 2
    assert 'sessions.py pi models plan-clear PROVIDER' in capsys.readouterr().out
    assert path.read_bytes() == before
    assert pi('plan-clear', 'openai') == 0
    assert 'openai' in capsys.readouterr().out
    assert plans.plan_out(state, 'openai', NOW) is None
    assert plans.plan_out(state, 'openai-codex', NOW) and not probe['calls']
    assert not (state / 'models.json').exists()


def test_plan_clear_verb_lock_busy_refused(state, probe, capsys, monkeypatch):
    assert plans.mark_plan_out(state, 'openai', None, NOW)
    path = state / core.PLAN_STATE_FILE
    before = path.read_bytes()
    monkeypatch.setattr(core, 'LOCK_WAIT_S', 0)
    with core.locked(core.lock_file(path)):
        assert pi('plan-clear', 'openai') == 2
    out = capsys.readouterr().out
    assert 'plan-state.json' in out and 'busy' in out and 'again' in out
    assert 'sessions.py pi models plan-clear openai' in out and 'after access returns' in out
    assert path.read_bytes() == before and not probe['calls']


def test_plan_clear_verb_failed_write_refused(state, capsys, monkeypatch):
    assert plans.mark_plan_out(state, 'openai', None, NOW)
    monkeypatch.setattr(core, 'write_atomic', lambda *args: False)
    assert pi('plan-clear', 'openai') == 2 and 'sessions.py pi models plan-clear openai' in capsys.readouterr().out
    assert plans.plan_out(state, 'openai', NOW)


def test_models_set_remove_budget(state, probe, capsys):
    assert pi(*HAIKU) == 0
    assert pi('set', 'haiku', '--tiers', 'mechanical,bounded', '--at-once', '2') == 0
    assert load_models(state).entries['haiku'].tiers == ('mechanical', 'bounded')
    assert pi('set', 'haiku', '--tiers', 'easy') == 2
    assert pi('set', 'nobody', '--notes', 'x') == 2
    assert 'sessions.py pi models shows it' in capsys.readouterr().out
    assert pi('budget', 'anthropic', '--monthly-usd', '5') == 2  # a new budget names its fix rounds
    assert 'needs --fix-rounds' in capsys.readouterr().out
    assert pi('budget', 'anthropic', '--monthly-usd', '5', '--fix-rounds', '2') == 0
    assert pi('budget', 'anthropic', '--max-turns', '40', '--monthly-usd', 'none') == 0
    assert load_models(state).budgets == {'anthropic': Budget(None, None, 40, None, None, 2)}
    assert pi('budget', 'anthropic', '--max-turns', '-1') == 2
    assert pi('remove', 'haiku') == 0
    assert load_models(state).entries == {}


def _apply_file(tmp_path, entries, budgets):
    path = tmp_path / 'apply.json'
    path.write_text(json.dumps({'entries': entries, 'budgets': budgets}), encoding='utf-8')
    return path


def test_models_apply_file(state, probe, capsys, tmp_path):
    haiku = {'name': 'haiku', 'model': 'anthropic/claude-haiku-4-5', 'thinking': 'off', 'tiers': ['mechanical'],
             'atOnce': 1, 'projects': [], 'notes': 'L1'}
    flash = {'name': 'flash', 'model': 'google/gemini-flash', 'thinking': 'low', 'tiers': [], 'atOnce': 1,
             'projects': [], 'notes': ''}
    budget = {'monthlyUsd': 1, 'maxRunUsd': 0.5, 'maxTurns': 20, 'maxMinutes': 10, 'idleMinutes': 3, 'fixRounds': 1}
    bad = _apply_file(tmp_path, [haiku, flash], {'anthropic': budget})  # flash: google with no projects
    assert pi('apply', str(bad)) == 2
    assert 'name each project' in capsys.readouterr().out
    assert not (state / 'models.json').exists()  # all or nothing
    good = _apply_file(tmp_path, [haiku, {**flash, 'projects': ['C:/Dev/Acme']}], {'anthropic': budget})
    assert pi('apply', str(good)) == 0
    loaded = load_models(state)
    assert sorted(loaded.entries) == ['flash', 'haiku'] and loaded.entries['haiku'].tiers == ('mechanical',)
    assert loaded.budgets == {'anthropic': Budget(1.0, 0.5, 20, 10, 3, 1)}
    assert [call[0] for call in probe['calls']].count('--list-models') == 3  # each entry probed (2 + 1 refused run)
    (tmp_path / 'apply.json').write_text('{', encoding='utf-8')
    assert pi('apply', str(tmp_path / 'apply.json')) == 2
    assert 'cannot be applied' in capsys.readouterr().out


def test_models_list_spend_record_tier_up(state, capsys):
    save_models(state, Models(
        entries={'haiku': ModelEntry('haiku', 'anthropic/claude-haiku-4-5', 'off', ('mechanical',), 1, (), 'cheap'),
                 'sonnet': ModelEntry('sonnet', 'anthropic/claude-sonnet-4-5', 'medium', ('mechanical', 'bounded'),
                                      1, (), ''),
                 'flash': ModelEntry('flash', 'google/gemini-flash', 'low', (), 1, ('C:/Dev/Acme',), '')},
        budgets={'anthropic': Budget(5.0, 1.0, 40, 30, 5, 2)}))
    append_ledger(state, {'kind': 'end', 'run': 'j1-1', 'provider': 'anthropic', 'costUsd': 1.5, 'status': 'done',
                          'at': NOW.isoformat()})
    write_record(state, 'j9-1', {'provider': 'anthropic', 'costUsd': 0.5, 'state': 'running'})
    for number in range(1, 6):
        append_ledger(state, {'kind': 'verdict', 'run': f'j{number}-1', 'model': 'haiku', 'tier': 'mechanical',
                              'verdict': 'accepted'})
        append_ledger(state, {'kind': 'verdict', 'run': f'j{number}-2', 'model': 'sonnet', 'tier': 'bounded',
                              'verdict': 'accepted'})
    append_ledger(state, {'kind': 'verdict', 'run': 'j6-2', 'model': 'sonnet', 'tier': 'bounded',
                          'verdict': 'rejected'})
    append_ledger(state, {'kind': 'verdict', 'run': 'j7-2', 'model': 'sonnet', 'tier': 'mechanical',
                          'verdict': 'rejected'})
    append_ledger(state, {'kind': 'verdict', 'run': 'j7-2', 'model': 'sonnet', 'tier': 'mechanical',
                          'verdict': 'accepted'})  # a run's latest verdict counts, once
    assert pi() == 0
    out = capsys.readouterr().out
    assert 'TIER_UP haiku' in out and 'TIER_UP sonnet' not in out  # sonnet: one rejected at its top tier
    assert 'sessions.py pi models set haiku --tiers mechanical,bounded' in out
    assert 'haiku: mechanical 5 accepted, 0 rejected' in out
    assert 'sonnet: mechanical 1 accepted, 0 rejected; bounded 5 accepted, 1 rejected' in out
    assert 'anthropic: spent 2.00 USD this month of 5.00' in out
    assert 'google: spent 0.00 USD this month (workers 0.00, Pi sessions 0.00), no budget' in out


COLLISION = 'openai-codex'
LEGACY_WARNING = ('The local provider name openai-codex is now reserved. Resolve the name conflict before dispatch. '
                  'Only unrelated configured limits are shown.')
LEGACY_LIMITS = ['anthropic: monthly 25.00 USD, per run 2.00 USD, turns 40, minutes 30, idle minutes 5, fix rounds 1',
                 'google: monthly 0.00 USD, fix rounds 0']


def legacy_local_models():
    from sessions_pi_local import LocalProvider, local_data, provider_checksum
    local = LocalProvider(COLLISION, 'always-on', 'http://127.0.0.1:9931/v1', 'hidden-alias', 'hidden-key-path',
                          (), 120, 10, None, None, False, False, '')
    data = local_data({COLLISION: local})
    data[COLLISION]['checksum'] = provider_checksum(local)
    return {'local': data,
            'entries': [{'name': 'old', 'model': 'openai-codex/hidden', 'thinking': 'off', 'atOnce': 1,
                         'projects': ['hidden-project'], 'notes': 'hidden-notes'},
                        {'name': 'other', 'model': 'anthropic/demo', 'thinking': 'low', 'atOnce': 2}],
            'budgets': {COLLISION: {'maxTurns': 73, 'maxMinutes': 91, 'idleMinutes': 7, 'fixRounds': 8},
                        'google': {'monthlyUsd': 0, 'fixRounds': 0},
                        'anthropic': {'monthlyUsd': 25, 'maxRunUsd': 2, 'maxTurns': 40, 'maxMinutes': 30,
                                      'idleMinutes': 5, 'fixRounds': 1}}}


@pytest.mark.parametrize('listed', [True, False])
def test_legacy_local_listing(state, monkeypatch, capsys, listed):
    import sessions_pi_local as local
    import sessions_pi_state as store
    data = legacy_local_models()
    if not listed:
        data['entries'].pop(0)
    state.mkdir(parents=True, exist_ok=True)
    path = state / store.MODELS_FILE
    path.write_text(json.dumps(data), encoding='utf-8')
    before = path.read_bytes()

    def forbidden(*args, **kwargs):
        pytest.fail('diagnostics cannot access credentials, probes, usage or state writers')

    for name in ('PI_PROBE', 'refresh_levels', 'read_ledger', 'display_usage'):
        monkeypatch.setattr(sessions_pi_models, name, forbidden)
    monkeypatch.setattr(local, 'read_key', forbidden)
    monkeypatch.setattr(store, '_write_atomic', forbidden)
    with pytest.raises(ValueError):
        store.models_from(data)
    with pytest.raises(store.Refusal):
        load_models(state)
    with pytest.raises(store.Refusal):
        save_models(state, Models({}, {}, {COLLISION: local.provider_from(COLLISION, data['local'][COLLISION])}))
    assert pi() == 2
    assert capsys.readouterr().out.splitlines() == [LEGACY_WARNING, *LEGACY_LIMITS]
    assert path.read_bytes() == before and not (state / core.SPEND_LEVEL_FILE).exists()


def test_models_empty_list(capsys):
    assert pi() == 0
    out = capsys.readouterr().out
    assert 'No Pi models yet' in out and 'sessions.py pi models add NAME --model PROVIDER/ID --thinking LEVEL' in out
    assert '--project PATH' in out and 'outside Anthropic' in out
    assert '--billing plan' in out and 'openai-codex requires' in out and 'openai ' in out
    assert 'sessions.py pi models budget PROVIDER --max-turns N --max-minutes N --idle-minutes N' in out
    assert '--fix-rounds N' in out
    assert sessions.main(['pi', 'verdict', 'j7-1', 'accepted'], {}, NOW) == 2  # the dispatcher's: a session only
    assert 'not built yet' not in capsys.readouterr().out


def test_models_add_refuses_unknown_provider(state, probe, capsys):
    """M2.5: a provider outside PROVIDER_ENV: its key variables are unknown, so a key in the env could not be refused."""
    assert pi('add', 'big', '--model', 'mistral/large', '--thinking', 'off', '--project', 'C:/Dev/Acme') == 2
    assert 'mistral is not a provider Pi workers know' in capsys.readouterr().out
    assert probe['calls'] == [] and not (state / 'models.json').exists()


def test_models_set_projects_and_no_projects_exclusive(state, probe, capsys):
    """M2.6: --project with --no-projects is a contradiction, refused by the parser."""
    assert pi(*HAIKU) == 0
    try:
        code = pi('set', 'haiku', '--project', 'C:/Dev/Acme', '--no-projects')
    except SystemExit as raised:
        code = raised.code
    assert code == 2 and 'not allowed with' in capsys.readouterr().err


def test_models_budget_nan_refused(state, probe, capsys):
    """M2.2: `--monthly-usd nan` would never stop a run. j438: the parser refuses it."""
    with pytest.raises(SystemExit) as raised:
        pi('budget', 'anthropic', '--monthly-usd', 'nan', '--fix-rounds', '2')
    assert raised.value.code == 2
    assert not (state / 'models.json').exists() or load_models(state).budgets == {}


def test_usd_shows_small_values_exactly():
    usd = sessions_pi_models._usd
    assert usd(None) == 'none'
    assert usd(3) == '3.00'
    assert usd(0) == '0.00'
    assert usd(100) == '100.00'
    assert usd(0.001) == '0.001'
    assert usd(0.00194598) == '0.001946'


def test_models_apply_keeps_local_provider_records(state, probe, tmp_path):
    from sessions_pi_local import LocalProvider, provider_checksum
    provider = LocalProvider('sinter-local', 'on-demand', 'http://127.0.0.1:9931/v1', 'model-a', 'k', ('llama-server',),
                             120, 10, None, None, False, False, '')
    provider = LocalProvider(**{**provider.__dict__, 'checksum': provider_checksum(provider)})
    save_models(state, Models({}, {}, {'sinter-local': provider}))
    haiku = {'name': 'haiku', 'model': 'anthropic/claude-haiku-4-5', 'thinking': 'off', 'tiers': ['mechanical'],
             'atOnce': 1, 'projects': [], 'notes': ''}
    assert pi('apply', str(_apply_file(tmp_path, [haiku], {}))) == 0
    loaded = load_models(state)
    assert sorted(loaded.entries) == ['haiku'] and loaded.local == {'sinter-local': provider}


@pytest.mark.parametrize('budget', [
    {'maxRunUsd': 1, 'maxTurns': 9, 'maxMinutes': 9, 'idleMinutes': 9, 'fixRounds': 1},  # a USD cap: no spend
    {'maxTurns': 9, 'fixRounds': 1}])  # maxMinutes, idleMinutes missing
def test_models_apply_local_budget_checked_as_local(state, probe, tmp_path, capsys, budget):
    """I1: a budget the loader refuses for a local provider is never saved: models.json unchanged, still readable."""
    from sessions_pi_local import LocalProvider, provider_checksum
    provider = LocalProvider('sinter-local', 'on-demand', 'http://127.0.0.1:9931/v1', 'model-a', 'k', ('llama-server',),
                             120, 10, None, None, False, False, '')
    provider = LocalProvider(**{**provider.__dict__, 'checksum': provider_checksum(provider)})
    save_models(state, Models({}, {}, {'sinter-local': provider}))
    before = (state / 'models.json').read_bytes()
    assert pi('apply', str(_apply_file(tmp_path, [], {'sinter-local': budget}))) == 2
    assert 'is unchanged' in capsys.readouterr().out
    assert (state / 'models.json').read_bytes() == before and load_models(state).budgets == {}


def _session(state, row, spent):
    """A Pi session's state file with `spent` ({provider: USD}) booked this month (NOW's)."""
    path = core.state_file(state, row)
    path.parent.mkdir(parents=True, exist_ok=True)
    month = NOW.astimezone().strftime(core.COST_MONTH_FORMAT)
    path.write_text(json.dumps({core.KEY_COST: {core.COST_BY_MONTH_PROVIDER: {month: spent}}}), encoding='utf-8')


def _worker(state, provider, usd, run='j1-1'):
    append_ledger(state, {'kind': 'end', 'run': run, 'provider': provider, 'costUsd': usd, 'status': 'done',
                          'at': NOW.isoformat()})


def _capped(state, cap):
    save_models(state, Models({}, {'anthropic': Budget(cap, 1.0, 40, 30, 5, 2)}))


def _levels(state):
    return json.loads((state / core.SPEND_LEVEL_FILE).read_text(encoding='utf-8'))


def test_models_line_combined(state, capsys):
    _capped(state, 10.0)
    _worker(state, 'anthropic', 2.0)
    _session(state, 'pi-' + 'a' * 8, {'anthropic': 6.0})
    assert pi() == 0
    out = capsys.readouterr().out
    assert ('  anthropic: spent 8.00 USD this month of 10.00 (workers 2.00, Pi sessions 6.00; 80%, warn); '
            'monthly 10.00 USD, per run 1.00') in out
    assert 'Pi sessions this month, by provider' not in out  # no separate sessions block


def test_models_line_cap_zero(state, capsys):
    _capped(state, 0.0)
    assert pi() == 0
    out = capsys.readouterr().out
    assert '  anthropic: spent 0.00 USD this month of 0.00 (workers 0.00, Pi sessions 0.00; spent); monthly 0.00' in out
    assert 'None' not in out and '%' not in out


def test_models_line_no_monthly_cap(state, capsys):
    save_models(state, Models({}, {'anthropic': Budget(None, 1.0, 40, 30, 5, 2)}))
    _session(state, 'pi-' + 'a' * 8, {'anthropic': 1.5})
    assert pi() == 0
    assert ('  anthropic: spent 1.50 USD this month (workers 0.00, Pi sessions 1.50), no monthly cap; monthly none USD'
            in capsys.readouterr().out)


def test_models_unknown_line(state, capsys):
    _capped(state, 10.0)
    _session(state, 'pi-' + 'a' * 8, {'unknown': 1.25})
    assert pi() == 0
    out = capsys.readouterr().out
    assert '  unknown: Pi sessions 1.25 USD this month (no provider named; counts toward every cap)' in out
    assert 'Pi sessions 1.25; 12%, ok' in out  # counted in anthropic's sessions part


def test_models_session_only_provider_shown(state, capsys):
    save_models(state, Models({}, {}))
    _session(state, 'pi-' + 'a' * 8, {'openai': 0.5})
    (core.state_file(state, 'pi-' + 'b' * 8)).write_text('{', encoding='utf-8')  # damaged: skipped
    assert pi() == 0
    out = capsys.readouterr().out
    assert 'Spend this local calendar month, by provider:' in out
    assert '  openai: spent 0.50 USD this month (workers 0.00, Pi sessions 0.50), no budget' in out


def test_budget_and_apply_refresh_levels(state, probe, tmp_path):
    save_models(state, Models({}, {}))
    assert not (state / core.SPEND_LEVEL_FILE).exists()
    _worker(state, 'anthropic', 2.0)
    assert pi('budget', 'anthropic', '--monthly-usd', '5', '--fix-rounds', '2') == 0
    found = _levels(state)['providers']['anthropic']
    assert (found['workersUsd'], found['capUsd']) == (2.0, 5.0)
    budget = {'monthlyUsd': 1, 'maxRunUsd': 0.5, 'maxTurns': 20, 'maxMinutes': 10, 'idleMinutes': 3, 'fixRounds': 1}
    assert pi('apply', str(_apply_file(tmp_path, [], {'anthropic': budget}))) == 0
    assert _levels(state)['providers']['anthropic']['capUsd'] == 1.0
    assert pi('budget', 'anthropic', '--monthly-usd', 'none') == 0
    assert _levels(state)['providers'] == {}  # no cap: not in the file


def test_list_refreshes_levels(state):
    _capped(state, 10.0)
    assert pi() == 0
    assert _levels(state)['providers']['anthropic']['capUsd'] == 10.0


# -- j423: every writer reloads under models.lock; a probe runs outside it ---------------------------------------------

def _during_probe(monkeypatch, state, change):
    """check_entry as it is, then `change`: another writer's save while this verb probes Pi. The probe runs with
    models.lock free (review M3): a probe inside it would hold every other writer for seconds."""
    real = sessions_pi_models.check_entry

    def checked(entry, env, local=None, *, verb='set'):
        assert not (state / 'models.lock').exists()
        real(entry, env, local, verb=verb)
        change()

    monkeypatch.setattr(sessions_pi_models, 'check_entry', checked)


def _budget_meanwhile(state):
    return lambda: sessions_pi_models.set_budget(state, 'anthropic', {'fixRounds': 2}, NOW)


def _haiku(model='anthropic/claude-haiku-4-5'):
    return ModelEntry('haiku', model, 'off', (), 1, (), '')


def _sonnet_meanwhile(state):
    return lambda: save_models(state, Models({'haiku': _haiku('anthropic/claude-sonnet-4-5')}, {}))


def test_add_keeps_a_budget_written_during_its_probe(state, probe, monkeypatch):
    _during_probe(monkeypatch, state, _budget_meanwhile(state))
    assert pi(*HAIKU) == 0
    models = load_models(state)
    assert 'haiku' in models.entries and models.budgets['anthropic'].fix_rounds == 2


def test_add_refuses_a_name_added_during_its_probe(state, probe, monkeypatch, capsys):
    _during_probe(monkeypatch, state, _sonnet_meanwhile(state))
    assert pi(*HAIKU) == 2
    assert 'on the list already' in capsys.readouterr().out
    assert load_models(state).entries['haiku'].model == 'anthropic/claude-sonnet-4-5'


def test_set_keeps_a_budget_written_during_its_probe(state, probe, monkeypatch):
    save_models(state, Models({'haiku': _haiku()}, {}))
    _during_probe(monkeypatch, state, _budget_meanwhile(state))
    assert pi('set', 'haiku', '--notes', 'x') == 0
    models = load_models(state)
    assert models.entries['haiku'].notes == 'x' and models.budgets['anthropic'].fix_rounds == 2


def test_set_refuses_a_model_changed_during_its_probe(state, probe, monkeypatch, capsys):
    save_models(state, Models({'haiku': _haiku()}, {}))
    _during_probe(monkeypatch, state, _sonnet_meanwhile(state))
    assert pi('set', 'haiku', '--notes', 'x') == 2
    assert 'changed while checking' in capsys.readouterr().out
    assert load_models(state).entries['haiku'] == _haiku('anthropic/claude-sonnet-4-5')


def test_apply_keeps_an_entry_added_during_its_check(state, probe, monkeypatch, tmp_path):
    flash = ModelEntry('flash', 'google/gemini-flash', 'low', (), 1, ('C:/Dev/Acme',), '')
    _during_probe(monkeypatch, state, lambda: save_models(state, Models({'flash': flash}, {})))
    path = _apply_file(tmp_path, [{'name': 'haiku', 'model': 'anthropic/claude-haiku-4-5', 'thinking': 'off',
                                   'tiers': [], 'atOnce': 1, 'projects': [], 'notes': ''}], {})
    assert pi('apply', str(path)) == 0
    assert set(load_models(state).entries) == {'flash', 'haiku'}


def test_writer_refused_while_another_holds_the_models_lock(state, probe, monkeypatch, capsys):
    import threading

    import sessions_pi_state
    monkeypatch.setattr(sessions_pi_state, 'MODELS_WAIT_SECONDS', 0.2)
    held, done = threading.Event(), threading.Event()

    def holder():
        with sessions_pi_state.models_lock(state, NOW):
            held.set()
            done.wait(10)

    thread = threading.Thread(target=holder)
    thread.start()
    try:
        assert held.wait(10)
        assert pi('budget', 'anthropic', '--fix-rounds', '2') == 2
        assert 'Another pi command is changing models.json' in capsys.readouterr().out
    finally:
        done.set()
        thread.join()
    assert not (state / 'models.json').exists()


def test_level_file_ends_with_the_last_saved_cap(state, monkeypatch):
    """Review M1: a second cap writer during the first one's refresh: the level file ends with models.json's cap,
    never the older one (the refresh runs under models_lock)."""
    import threading

    import sessions_pi_spend
    real, second = sessions_pi_spend.load_models, []

    def reading(at):
        models = real(at)
        if not second:  # the first refresh has read cap 5: a second writer saves cap 7 now
            second.append(threading.Thread(target=sessions_pi_models.set_budget,
                                           args=(state, 'anthropic', {'monthlyUsd': 7}, NOW)))
            second[0].start()
            second[0].join(0.5)  # unlocked: done by now; under the lock: waits for this refresh to end
        return models

    monkeypatch.setattr(sessions_pi_spend, 'load_models', reading)
    sessions_pi_models.set_budget(state, 'anthropic', {'monthlyUsd': 5, 'fixRounds': 2}, NOW)
    second[0].join(10)
    assert load_models(state).budgets['anthropic'].monthly_usd == 7
    assert _levels(state)['providers']['anthropic']['capUsd'] == 7


OPENAI_TABLE = TABLE + 'openai     m                 400K     128K     yes       yes\n'
OPENAI_PLAN_LOGIN = {'openai': {'status': 'ready', 'provider': 'openai', 'authType': 'oauth'}}  # D2: plan = oauth
PLAN_ADD = ['add', 'a', '--model', 'openai/m', '--thinking', 'low', '--project', 'C:/Dev/Acme']


@pytest.mark.parametrize('verb', ['add', 'apply'])
@pytest.mark.parametrize('login', ['plan', 'key'])
def test_new_model_billing_mismatch(state, probe, capsys, tmp_path, verb, login):
    probe['listed'], probe['auth'] = OPENAI_TABLE, OPENAI_PLAN_LOGIN if login == 'plan' else {}
    _plan_budget(state)
    before = (state / 'models.json').read_bytes()
    billing = {} if login == 'plan' else {'billing': 'plan'}
    if verb == 'add':
        assert pi(*PLAN_ADD, *(['--billing', 'plan'] if billing else [])) == 2
    else:
        entry = dict(name='a', model='openai/m', thinking='low', atOnce=1, projects=['C:/Dev/Acme'], **billing)
        assert pi('apply', str(_apply_file(tmp_path, [entry], {}))) == 2
    text = capsys.readouterr().out
    assert 'pi models set' not in text and '/login openai' in text and ONE_LOGIN in text
    if verb == 'add':
        assert 'sessions.py pi models add a' in text and f'--billing {login}' in text
    else:
        assert 'sessions.py pi models apply FILE' in text and f'"billing": "{login}"' in text
    assert (state / 'models.json').read_bytes() == before


def test_add_billing_plan_flag(state, probe):
    """j484 D1: --billing plan saves a plan entry; written to models.json only when plan."""
    probe['listed'], probe['auth'] = OPENAI_TABLE, OPENAI_PLAN_LOGIN
    _plan_budget(state)  # R7: count caps first
    assert pi(*PLAN_ADD, '--billing', 'plan') == 0
    assert load_models(state).entries['a'].billing == 'plan'
    assert json.loads((state / 'models.json').read_text(encoding='utf-8'))['entries'][0]['billing'] == 'plan'
    probe['auth'] = {}  # signed in with a key now
    assert pi('add', 'b', '--model', 'openai/m', '--thinking', 'low', '--project', 'C:/Dev/Acme') == 0
    assert load_models(state).entries['b'].billing == 'key'


def test_set_billing_changes_and_reprobes(state, probe, capsys):
    probe['listed'], probe['auth'] = OPENAI_TABLE, OPENAI_PLAN_LOGIN
    _plan_budget(state)  # R7: count caps first
    assert pi(*PLAN_ADD, '--billing', 'plan') == 0
    probe['calls'] = []
    before = load_models(state).entries['a']
    assert pi('set', 'a', '--billing', 'key', '--project', 'C:/Dev/Only') == 2
    assert 'Retry sessions.py pi models set a --billing plan and keep your other options' in capsys.readouterr().out
    assert load_models(state).entries['a'] == before
    probe['auth'] = {}  # signed in with a key now
    assert pi('set', 'a', '--billing', 'key') == 0
    assert load_models(state).entries['a'].billing == 'key'
    assert ['auth', 'check', '--provider', 'openai', '--json', '--no-refresh'] in probe['calls']  # re-probed
    probe['auth'] = OPENAI_PLAN_LOGIN
    assert pi('set', 'a', '--billing', 'plan') == 0
    assert 'bills plan' in capsys.readouterr().out


def test_apply_checks_billing_rule(state, probe, capsys, tmp_path):
    codex = {'name': 'codex', 'model': 'openai-codex/gpt-5', 'thinking': 'low', 'tiers': [], 'atOnce': 1,
             'projects': ['C:/Dev/Acme'], 'notes': ''}
    assert pi('apply', str(_apply_file(tmp_path, [codex], {}))) == 2
    assert '--billing plan' in capsys.readouterr().out
    assert not (state / 'models.json').exists()


def test_set_codex_to_key_refused(state, probe, capsys):
    """T1-M3: `set` an openai-codex entry to key: refused through entry_from with the --billing plan fix; unsaved."""
    codex = ModelEntry('codex', 'openai-codex/gpt-5', 'low', (), 1, ('C:/Dev/Acme',), '', 'plan')
    save_models(state, Models({'codex': codex}, {'openai-codex': PLAN_BUDGET}))
    before = (state / 'models.json').read_bytes()
    assert pi('set', 'codex', '--billing', 'key') == 2
    assert '--billing plan' in capsys.readouterr().out
    assert (state / 'models.json').read_bytes() == before


def test_set_race_billing_changed_while_checking(state, probe, monkeypatch, capsys):
    probe['listed'], probe['auth'] = OPENAI_TABLE, OPENAI_PLAN_LOGIN
    plan = ModelEntry('a', 'openai/m', 'low', (), 1, ('C:/Dev/Acme',), '', 'plan')
    save_models(state, Models({'a': plan}, {'openai': PLAN_BUDGET}))
    _during_probe(monkeypatch, state, lambda: save_models(state, Models({'a': ModelEntry(
        'a', 'openai/m', 'low', (), 1, ('C:/Dev/Acme',), '')}, {})))
    assert pi('set', 'a', '--notes', 'x') == 2
    assert 'changed while checking' in capsys.readouterr().out
    assert load_models(state).entries['a'].billing == 'key'


def test_provider_env_has_openai_codex():
    """Pi signs openai-codex in by OAuth only: pi-ai's env-api-keys.js lists no env key for it."""
    assert sessions_pi_models.PROVIDER_ENV['openai-codex'] == ()


ONE_LOGIN = 'one login per provider at a time (a key and a plan sign-in replace each other)'
AUTH_PASSES = {('api_key', 'key', 'openai'), ('api_key', 'key', 'anthropic'), ('oauth', 'plan', 'openai'),
               ('oauth', 'plan', 'openai-codex')}


def _auth_probe(answer, calls=None):
    """`pi auth check` that answers `answer` (+ provider); records argv in `calls`."""
    def probe(argv):
        if calls is not None:
            calls.append(list(argv))
        said = {**answer, 'provider': argv[argv.index('--provider') + 1]}
        return (0 if said.get('status') == 'ready' else 1), json.dumps(said)
    return probe


@pytest.mark.parametrize('auth_type', ['oauth', 'api_key', None])
@pytest.mark.parametrize('billing', ['key', 'plan'])
@pytest.mark.parametrize('provider', ['openai', 'openai-codex', 'anthropic'])
def test_auth_check_matrix(auth_type, billing, provider):
    """j484 D2: Pi's authType must match the entry's billing (api_key = key, oauth = plan); fail closed."""
    answer = {'status': 'ready', **({'authType': auth_type} if auth_type else {})}

    def check():
        sessions_pi_models.auth_check(provider, billing=billing, name='w', probe=_auth_probe(answer))

    if (auth_type, billing, provider) in AUTH_PASSES:
        check()
        return
    with pytest.raises(sessions_pi_models.Refusal) as refused:
        check()
    text = str(refused.value)
    assert f'/login {provider}' in text, text  # D8: every refusal names its fix
    assert ('subscription' in text) == (auth_type == 'oauth' and provider == 'anthropic'), text
    if auth_type is None:  # no login kind named: the check gave no usable answer
        assert isinstance(refused.value, sessions_pi_models.LoginNotReady)
        assert 'no login kind' in text
        return
    assert isinstance(refused.value, sessions_pi_models.LoginMismatch)
    if auth_type == 'oauth' and provider == 'anthropic':
        assert text == sessions_pi_models.CLAUDE_LOGIN.format(provider='anthropic')
    elif auth_type == 'api_key' and provider == 'openai-codex':  # plan only: no --billing key fix to offer
        assert 'ChatGPT plan only' in text and ONE_LOGIN in text and '--billing key' not in text
    else:
        other = 'key' if billing == 'plan' else 'plan'
        assert f'sessions.py pi models set w --billing {other}' in text and ONE_LOGIN in text
        assert 'API key' in text and 'ChatGPT plan' in text  # names both kinds


def test_auth_check_oauth_outside_plan_providers():
    """Oauth on a provider that is neither a plan provider nor Claude: NOT_PLAN_PROVIDER names the plan ones."""
    for billing in ('key', 'plan'):
        with pytest.raises(sessions_pi_models.LoginMismatch) as refused:
            sessions_pi_models.auth_check('google', billing=billing, name='w',
                                          probe=_auth_probe({'status': 'ready', 'authType': 'oauth'}))
        text = str(refused.value)
        assert 'openai, openai-codex' in text and '/login google' in text and 'subscription' not in text


@pytest.mark.parametrize('billing', ['key', 'plan'])
def test_auth_check_named_unknown_kind_is_mismatch(billing):
    """T2-M2: Pi names a login kind Sinter does not know -> LoginMismatch naming it, never 'no login kind'."""
    with pytest.raises(sessions_pi_models.Refusal) as refused:
        sessions_pi_models.auth_check('openai', billing=billing, name='w',
                                      probe=_auth_probe({'status': 'ready', 'authType': 'bearer'}))
    text = str(refused.value)
    assert isinstance(refused.value, sessions_pi_models.LoginMismatch), text
    assert 'bearer' in text and 'cannot bill' in text and '/login openai' in text and 'no login kind' not in text


def test_auth_check_passes_no_refresh():
    calls = []
    sessions_pi_models.auth_check('openai', billing='plan', name='w',
                                  probe=_auth_probe({'status': 'ready', 'authType': 'oauth'}, calls))
    assert calls == [['auth', 'check', '--provider', 'openai', '--json', '--no-refresh']]


def test_not_ready_text_by_billing():
    not_ready = _auth_probe({'status': 'not_ready', 'reason': 'credentials_not_configured'})
    with pytest.raises(sessions_pi_models.LoginNotReady) as plan:
        sessions_pi_models.auth_check('openai', billing='plan', name='w', probe=not_ready)
    assert 'sign in' in str(plan.value) and 'pi, then /login openai' in str(plan.value)
    assert 'API key' not in str(plan.value)
    with pytest.raises(sessions_pi_models.LoginNotReady) as key:
        sessions_pi_models.auth_check('openai', billing='key', name='w', probe=not_ready)
    assert 'API key' in str(key.value) and 'pi, then /login openai' in str(key.value)
    with pytest.raises(sessions_pi_models.LoginNotReady):  # no JSON at all: no answer
        sessions_pi_models.auth_check('openai', probe=lambda argv: (1, 'boom'))


def test_no_text_says_subscription_but_claude_line():
    """D8: "subscription" only in the Claude policy line."""
    texts = {name: value for name, value in vars(sessions_pi_models).items()
             if name.isupper() and isinstance(value, str)}
    assert 'subscription' in texts.pop('CLAUDE_LOGIN')
    assert not [name for name, value in texts.items() if 'subscription' in value.lower()]
    assert 'NOT_API_KEY' not in texts


PLAN_BUDGET = Budget(None, None, 20, 10, 3, 1)  # j484 R7: a plan entry's provider budget holds every count cap
PLAN_CAPS_FIX = 'sessions.py pi models budget openai --max-turns N --max-minutes N --idle-minutes N'


def _plan_budget(state, budget=PLAN_BUDGET):
    models = load_models(state)
    save_models(state, Models(models.entries, {**models.budgets, 'openai': budget}, models.local))


def test_list_plan_and_key_separate(state, probe, capsys):
    entries = {kind: ModelEntry(kind, 'openai/a', 'off', (), 1, (), '', kind) for kind in ('key', 'plan')}
    save_models(state, Models(entries, {'openai': Budget(10, None, 20, 10, 3, 1)}))
    _session(state, 'pi-key', {'openai': 2.0, 'unknown': 0.5})
    _worker(state, 'openai', 6.5)
    append_ledger(state, {'kind': 'end', 'run': 'j49-1', 'provider': 'openai', 'billing': 'plan',
                          'costUsd': 5, 'at': NOW.isoformat()})
    assert pi() == 0 and not probe['calls']
    text = capsys.readouterr().out
    assert 'openai: spent 9.00 USD this month of 10.00 (workers 6.50, Pi sessions 2.50; 90%, wind-down)' in text
    assert 'ChatGPT plan (openai): 0 tokens 5 h, 0 7 d' in text
    assert _levels(state)['providers']['openai']['workersUsd'] == 6.5


def test_list_plan_historical_key_spend(state, probe, capsys):
    save_models(state, Models({}, {}))
    assert plans.mark_plan_out(state, 'openai', None, NOW)
    assert plans.mark_plan_out(state, 'openai-codex', None, NOW)
    _worker(state, 'openai', 2.0)
    _worker(state, 'made-up', 9.0, run='j2-1')
    assert pi() == 0 and not probe['calls']
    text = capsys.readouterr().out
    assert 'openai: spent 2.00 USD this month (workers 2.00, Pi sessions 0.00), no budget' in text
    assert 'made-up' not in text and 'openai-codex: spent' not in text
    assert text.count('ChatGPT plan (') == 2


def test_list_shows_plan_lines_no_dollars(state, probe, capsys):
    entry = ModelEntry('p', 'openai/a', 'off', (), 1, (), '', 'plan')
    save_models(state, Models({'p': entry}, {'openai': PLAN_BUDGET}))
    path = core.state_file(state, 'pi-abc')
    path.parent.mkdir(parents=True, exist_ok=True)
    buckets = {'2026-12-15T12': {'input': 1234, 'cacheRead': 5000}, '2026-12-15T07': {'output': 1, 'cacheRead': 1}}
    path.write_text(json.dumps({'cost': {'planByProvider': {'openai': buckets}}}), encoding='utf-8')
    assert plans.mark_plan_out(state, 'openai', None, NOW)
    assert pi() == 0 and not probe['calls']
    text = capsys.readouterr().out
    assert ('ChatGPT plan (openai): 1,234 tokens 5 h, 1,235 7 d (+ 5,000 / 5,001 cache reads), '
            '0 runs 7 d, out until cleared (after access returns, run sessions.py pi models plan-clear openai)') in text
    assert '$' not in text and 'USD' not in text and 'turns 20' in text


def test_add_plan_without_count_caps_refused(state, probe, capsys):
    probe['listed'], probe['auth'] = OPENAI_TABLE, OPENAI_PLAN_LOGIN
    _plan_budget(state, Budget(5.0, None, 20, 10, None, 1))  # no idleMinutes
    assert pi(*PLAN_ADD, '--billing', 'plan') == 2
    out = capsys.readouterr().out
    assert PLAN_CAPS_FIX in out and 'idleMinutes' in out and '--fix-rounds' not in out, out
    assert 'a' not in load_models(state).entries and probe['calls'] == []  # refused before the probe
    assert pi('budget', 'openai', '--idle-minutes', '3') == 0
    assert pi(*PLAN_ADD, '--billing', 'plan') == 0 and load_models(state).entries['a'].billing == 'plan'


def test_set_any_field_of_plan_entry_needs_count_caps(state, probe, capsys):
    """T3-M2 pin: once its provider budget lacks a count cap, every `set` of a plan entry (--notes too) is refused
    with the budget fix, as a run would be; nothing saved."""
    probe['listed'], probe['auth'] = OPENAI_TABLE, OPENAI_PLAN_LOGIN
    plan = ModelEntry('a', 'openai/m', 'low', (), 1, ('C:/Dev/Acme',), '', 'plan')
    save_models(state, Models({'a': plan}, {'openai': Budget(5.0, None, 20, 10, None, 1)}))  # no idleMinutes
    before = (state / 'models.json').read_bytes()
    assert pi('set', 'a', '--notes', 'x') == 2
    assert PLAN_CAPS_FIX in capsys.readouterr().out
    assert (state / 'models.json').read_bytes() == before


def test_add_plan_no_budget_refused(state, probe, capsys):
    probe['listed'], probe['auth'] = OPENAI_TABLE, OPENAI_PLAN_LOGIN
    assert pi(*PLAN_ADD, '--billing', 'plan') == 2
    out = capsys.readouterr().out
    assert PLAN_CAPS_FIX + ' --fix-rounds N' in out, out
    assert not (state / 'models.json').exists()


def test_set_plan_without_count_caps_refused(state, probe, capsys):
    probe['listed'] = OPENAI_TABLE
    assert pi(*PLAN_ADD) == 0  # a key entry: no count caps needed
    probe['auth'], probe['calls'] = OPENAI_PLAN_LOGIN, []
    assert pi('set', 'a', '--billing', 'plan') == 2
    assert PLAN_CAPS_FIX in capsys.readouterr().out
    assert load_models(state).entries['a'].billing == 'key' and probe['calls'] == []
    _plan_budget(state)
    assert pi('set', 'a', '--billing', 'plan') == 0 and load_models(state).entries['a'].billing == 'plan'


def test_apply_plan_without_count_caps_refused(state, probe, capsys, tmp_path):
    probe['listed'], probe['auth'] = OPENAI_TABLE, OPENAI_PLAN_LOGIN
    _plan_budget(state)  # the saved budget holds counts; the file's budget replaces it without them
    plan = {'name': 'a', 'model': 'openai/m', 'thinking': 'low', 'tiers': [], 'atOnce': 1,
            'projects': ['C:/Dev/Acme'], 'notes': '', 'billing': 'plan'}
    before = (state / 'models.json').read_bytes()
    no_counts = {'monthlyUsd': 5, 'fixRounds': 1}
    assert pi('apply', str(_apply_file(tmp_path, [plan], {'openai': no_counts}))) == 2
    assert PLAN_CAPS_FIX in capsys.readouterr().out
    assert (state / 'models.json').read_bytes() == before  # nothing saved
    assert pi('apply', str(_apply_file(tmp_path, [plan], {}))) == 0  # the saved budget's counts stand
    assert load_models(state).entries['a'].billing == 'plan'


def test_set_billing_has_help(capsys):
    """T1-M2: `set --billing` says what each kind is and that plan is openai-only, as `add --billing` does."""
    import argparse
    parser = argparse.ArgumentParser()
    sessions_pi_models.add_models_parser(parser.add_subparsers())
    with pytest.raises(SystemExit):
        parser.parse_args(['models', 'set', '--help'])
    out = ' '.join(capsys.readouterr().out.split())
    assert 'plan: a ChatGPT plan login, openai, openai-codex only' in out, out
