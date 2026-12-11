"""`pi models` (j240 Task 2, spec D1): the list with budgets, month spend and track record, TIER_UP; the admin verbs
add, set, remove, budget, apply from the user's terminal only; add's checks through the PI_PROBE seam (never real Pi)."""
import json
from datetime import datetime, timezone

import pytest

import outside_hook_core as core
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
    assert load_models(state).entries == {
        'haiku': ModelEntry('haiku', 'anthropic/claude-haiku-4-5', 'off', (), 1, (), 'cheap one')}  # new: no tiers
    assert probe['calls'] == [['--list-models', 'claude-haiku-4-5'],
                              ['auth', 'check', '--provider', 'anthropic', '--json']]
    assert pi(*HAIKU) == 2
    assert 'on the list already' in capsys.readouterr().out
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


def test_models_set_remove_budget(state, probe, capsys):
    assert pi(*HAIKU) == 0
    assert pi('set', 'haiku', '--tiers', 'mechanical,bounded', '--at-once', '2') == 0
    assert load_models(state).entries['haiku'].tiers == ('mechanical', 'bounded')
    assert pi('set', 'haiku', '--tiers', 'easy') == 2
    assert pi('set', 'nobody', '--notes', 'x') == 2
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
    assert 'haiku: mechanical 5 accepted, 0 rejected' in out
    assert 'sonnet: mechanical 1 accepted, 0 rejected; bounded 5 accepted, 1 rejected' in out
    assert 'anthropic: spent 2.00 USD this month of 5.00' in out
    assert 'google: spent 0.00 USD this month (workers 0.00, Pi sessions 0.00), no budget' in out


def test_models_empty_list(capsys):
    assert pi() == 0
    assert 'No Pi models yet' in capsys.readouterr().out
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

    def checked(entry, env, local=None):
        assert not (state / 'models.lock').exists()
        real(entry, env, local)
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
