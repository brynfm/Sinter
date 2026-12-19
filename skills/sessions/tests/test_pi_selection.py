"""New Pi job admission follows a live selection, separate from the transcript's accounting cursor."""
import io
import json
import os
import re
import shutil
import subprocess
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import pytest

import outside_hook_core as core
import outside_hook_cost as cost
import outside_hook_plan as plans
import outside_hook_process as process
import sessions_outside as outside
import sessions_outside_verbs as outside_verbs  # go and done read _claim, _writing there
import sessions_pi_billing as billing
import sessions_pi_spend as spend
from helpers import NOW, sessions
from outside_cases import pi_env
from test_pi_session_extension import emit
from test_pi_session_hook import BUDGET_FILE, CORE_FILE, COST_FILE, HOOK_FILE, PATHS_FILE, PLAN_FILE, PROCESS_FILE, \
    SNAPSHOT_FILE, hook
from test_pi_spend_go import (CHAT_A, ROW, LOCAL, _probe, _row_jobs, caps, paid_board, pi_root,
                             plan_row, row_spend, run_selected, selected_env)


def _path():
    return core.state_file(pi_root(), ROW)


def _file():
    return _path().with_suffix('.selection')


def _read(p):
    return json.loads(p.read_text(encoding='utf-8'))


def _wind_down():
    """R-I2: a receipt fault refuses only while a capped provider is at a gate level: anthropic at 95% of 200."""
    row_spend(190)


def _hold(folder, env, capsys, n=1):
    before = _row_jobs(folder)
    code, line = run_selected(env, capsys, n)
    assert code == sessions.STOP, line
    assert _row_jobs(folder) == before
    return line


@pytest.mark.parametrize('fault', ['missing', 'expired', 'future', 'unreadable', 'hint-only', 'other-shell', 'revision',
                                   'row', 'project', 'mark', 'bound', 'role', 'tree', 'ended', 'extension', 'empty',
                                   'malformed', 'case', 'busy'])
def test_missing_or_changed_evidence(paid_board, capsys, monkeypatch, fault):
    plan_row('plan')
    caps(openai=100)  # R-I2: at wind-down only a verified plan route earns the probe
    env = selected_env('openai/gpt-x', NOW)
    obs = _read(_file())
    row = _read(_path())
    monkeypatch.setattr(billing, 'BILLING_PROBE', lambda _: pytest.fail('unverified selection ran a login check'))
    if fault == 'missing':
        env.pop('SINTER_PI_SELECTION')
    elif fault == 'hint-only':
        _file().unlink()
    elif fault == 'unreadable':
        _file().write_text('{', encoding='utf-8')
    elif fault == 'other-shell':
        env['SINTER_PI_SELECTION'] = 'aa' * 16
    elif fault in ('role', 'tree', 'ended', 'extension'):
        if fault == 'role':
            row['bound']['name'] = 'pi:other'
        elif fault == 'tree':
            row['bound']['tree'] += '-next'
        elif fault == 'ended':
            row['endedAt'] = NOW.isoformat()
        else:
            row['extensionMark'] = core.mark_digest('new')
            env[core.PI_MARK_ENV] = 'new'
        assert core.write_atomic(_path(), row)
    elif fault == 'busy':
        with core.locked(core.lock_file(_path())):
            _hold(paid_board, env, capsys)
        return
    else:
        if fault in ('future', 'expired'):
            obs['at'] = (NOW + timedelta(seconds=1 if fault == 'future' else -61)).isoformat()
        elif fault in ('empty', 'malformed', 'case'):
            obs['model'] = {'empty': '', 'malformed': 'openai/', 'case': 'OpenAI/gpt-x'}[fault]
        else:
            obs[fault] = 'different'
        assert core.write_atomic(_file(), obs)
    assert spend.SELECTION_CHANGED in _hold(paid_board, env, capsys)


@pytest.mark.parametrize('change', ['same-provider', 'aba', 'lost', 'instance', 'expired', 'plan-limit', 'cap',
                                    'lock', 'bound'])
def test_changed_after_preflight(paid_board, monkeypatch, capsys, change):
    plan_row('key')
    caps(openai=200)
    env = selected_env('openai/gpt-x', NOW)
    claim = outside._claim
    clock = [0]
    monkeypatch.setattr(spend, 'monotonic', lambda: clock[0])
    if change == 'plan-limit':
        plan_row('plan')

    def during(project):
        claim(project)
        if change == 'aba':
            selected_env('anthropic/claude-x', NOW, ticket='01' * 16)
            selected_env('openai/gpt-x', NOW, ticket='02' * 16)
        elif change == 'same-provider':
            selected_env('openai/gpt-y', NOW, ticket='03' * 16)
        elif change == 'lost':
            _file().unlink()
        elif change == 'expired':
            clock[0] += 61
        elif change == 'plan-limit':
            assert plans.mark_plan_out(pi_root(), 'openai', None, NOW)
        elif change == 'cap':
            caps(openai=100)
        elif change == 'lock':
            assert core.lock(core.lock_file(_path()), 0)
        else:
            row = _read(_path())
            if change == 'instance':
                row['extensionMark'] = core.mark_digest('other')
            else:
                row['bound']['name'] = 'pi:other'
            assert core.write_atomic(_path(), row)

    monkeypatch.setattr(outside_verbs, '_claim', during)
    try:
        _hold(paid_board, env, capsys)
    finally:
        if change == 'lock':
            core.unlock(core.lock_file(_path()))


@pytest.mark.parametrize('change', ['same-provider', 'aba', 'lost', 'unchanged'])
def test_change_during_confirmation(paid_board, monkeypatch, capsys, change):
    caps(openai=100)
    plan_row('plan')
    env = selected_env('openai/gpt-x', NOW)
    calls = []

    def checking(argv):
        calls.append(argv)
        if change == 'aba':
            selected_env('anthropic/claude-x', NOW, ticket='01' * 16)
            selected_env('openai/gpt-x', NOW, ticket='02' * 16)
        elif change == 'same-provider':
            selected_env('openai/gpt-y', NOW, ticket='03' * 16)
        elif change == 'lost':
            _file().unlink()
        return 0, json.dumps({'status': 'ready', 'authType': 'oauth'})

    monkeypatch.setattr(billing, 'BILLING_PROBE', checking)
    if change == 'unchanged':
        assert run_selected(env, capsys)[0] == 0
    else:
        _hold(paid_board, env, capsys)
    assert len(calls) == 1 and '@openai' not in _read(_path())['billing']


@pytest.mark.parametrize('route', ['plan', 'local', 'key', 'key-limit', 'plan-limit'])
def test_current_route_with_an_old_transcript(paid_board, capsys, monkeypatch, route):
    caps(openai=100, anthropic=100)
    row_spend(95, model='anthropic/claude-x')
    row = _read(_path())
    row['cost'][core.COST_BY_MONTH_PROVIDER][spend.month_key(NOW)]['openai'] = 40 if route == 'key' else 95
    row['billing'] = {'openai': [[NOW.isoformat(), route.partition('-')[0]]]}
    assert core.write_atomic(_path(), row)
    env = selected_env(LOCAL + '/m' if route == 'local' else 'openai/gpt-x', NOW)
    _probe(monkeypatch, 'oauth' if route.startswith('plan') else 'api_key')
    if route == 'plan-limit':
        assert plans.mark_plan_out(pi_root(), 'openai', None, NOW)
    if route.endswith('limit'):
        assert ('plan-clear' if route == 'plan-limit' else '95%') in _hold(paid_board, env, capsys)
    else:
        assert run_selected(env, capsys)[0] == 0
        assert len(_row_jobs(paid_board)[0]) == 1
    actual = _read(_path())
    assert actual['model'] == row['model'] and actual['cost'] == row['cost']


def test_missing_selection_only_stops_new_work(paid_board, capsys):
    row_spend(5)
    env = selected_env('anthropic/claude-x', NOW)
    assert run_selected(env, capsys)[0] == 0
    _wind_down()
    _file().unlink()
    assert 'already started' in run_selected(env, capsys)[1]
    assert spend.SELECTION_CHANGED in _hold(paid_board, env, capsys, 2)
    assert sessions.main(['pi', 'session', 'status', '--doing', 'Reading'], env, NOW) == 0


def _observe(hook, env, model, *, chat=CHAT_A):
    reply = io.StringIO()
    result = hook.main(['selection', chat, str(Path.cwd()), env['PI_SESSION_FILE'], '--', model],
                       env, reply, lambda: NOW)
    return result, reply.getvalue().strip()


def test_observation_is_separate_from_accounting(paid_board, hook, capsys):
    row_spend(95, model='openai/gpt-x')
    caps(anthropic=100)
    env = {**pi_env(CHAT_A), 'SINTER_PI_STATE': str(pi_root())}
    before = _path().read_bytes()
    code, token = _observe(hook, env, 'anthropic/claude-x')
    assert code == 0 and re.fullmatch('[a-f0-9]{32}', token)
    assert before == _path().read_bytes()
    assert _read(_file())['model'] == 'anthropic/claude-x'
    assert token not in _file().read_text(encoding='utf-8')
    assert "95% of anthropic" in _hold(paid_board, {**env, 'SINTER_PI_SELECTION': token}, capsys)
    code, renewed = _observe(hook, env, 'anthropic/claude-x')
    assert code == 0 and token != renewed
    assert spend.SELECTION_CHANGED in _hold(paid_board, {**env, 'SINTER_PI_SELECTION': token}, capsys)


@pytest.mark.parametrize('fault', ['write', 'lock', 'mark', 'other', 'malformed', 'wrong-project', 'no-file', 'ended',
                                   'unbound', 'no-id', 'case', 'bad-provider'])
def test_observation_without_current_binding(paid_board, hook, monkeypatch, fault):
    env = {**pi_env(CHAT_A), 'SINTER_PI_STATE': str(pi_root())}
    model = 'openai/gpt-x'
    row = _read(_path())
    if fault == 'lock':
        monkeypatch.setattr(core, 'LOCK_WAIT_S', 0)
        with core.locked(core.lock_file(_path())):
            assert _observe(hook, env, model) == (2, '')
    elif fault == 'other':
        assert _observe(hook, env, model, chat='different') == (2, '')
    else:
        if fault == 'write':
            monkeypatch.setattr(core, 'write_atomic', lambda *_: False)
        elif fault == 'mark':
            env[core.PI_MARK_ENV] = 'not-the-active-session'
        elif fault in ('malformed', 'case', 'bad-provider'):
            model = {'malformed': 'openai/', 'case': 'OpenAI/gpt-x', 'bad-provider': 'x:y/m'}[fault]
        elif fault == 'no-file':
            env['PI_SESSION_FILE'] = ''
        elif fault == 'no-id':
            Path(env['PI_SESSION_FILE']).write_text(json.dumps({'cwd': str(paid_board)}), encoding='utf-8')
        else:
            if fault == 'wrong-project':
                row['project'] += '-other'
            if fault == 'ended':
                row['endedAt'] = NOW.isoformat()
            if fault == 'unbound':
                del row['bound']
            assert core.write_atomic(_path(), row)
        assert _observe(hook, env, model) == (2, '')
    assert not _file().exists()


@pytest.mark.parametrize('restart', ['same', 'other', 'competing', 'old-state'])
def test_old_shell_cannot_be_revived(paid_board, tmp_path, hook, capsys, monkeypatch, restart):
    """A start and a subsequent heartbeat may change the general extension mark, never revive an old shell. R-I1: a
    lost owner or one on another mark heals at the next run start (`turn`, sent right after the extension revoked its
    receipt) with a new generation, while this process is the row's only one; the old shell stays dead."""
    import tempfile
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))
    env = {**pi_env(CHAT_A), 'SINTER_PI_STATE': str(pi_root())}

    def event(name, caller):
        hook.reply(name, CHAT_A, str(paid_board), env['PI_SESSION_FILE'], None, caller, NOW, prefix_files=())

    event('start', env)
    code, token = _observe(hook, env, LOCAL + '/free')
    assert code == 0 and token
    if restart in ('same', 'other'):
        other = {**env, core.PI_MARK_ENV: 'ef' * 32} if restart == 'other' else env
        event('start', other)
        event('heartbeat', env)
    else:
        data = _read(_path())
        if restart == 'competing':
            data['processes'] = [{'pid': p, 'start': 1, 'view': 'host'} for p in (100, 101)]
        else:
            data.pop('selectionOwner', None)
        assert core.write_atomic(_path(), data)
    assert _read(_path())['extensionMark'] == core.mark_digest(env[core.PI_MARK_ENV])
    _wind_down()  # after the heartbeat: its recount rebuilds cost from the transcript
    assert spend.SELECTION_CHANGED in _hold(paid_board, {**env, 'SINTER_PI_SELECTION': token}, capsys)
    if restart != 'same':
        assert _observe(hook, env, LOCAL + '/free') == (2, '')  # a heartbeat never repairs the owner
        event('turn', env)
        assert spend.SELECTION_CHANGED in _hold(paid_board, {**env, 'SINTER_PI_SELECTION': token}, capsys)
    if restart == 'competing':  # two processes listed: the turn heals nothing
        assert _observe(hook, env, LOCAL + '/free') == (2, '')
    else:
        code, newer = _observe(hook, env, LOCAL + '/free')
        assert code == 0 and token != newer
        assert run_selected({**env, 'SINTER_PI_SELECTION': newer}, capsys)[0] == 0
    assert sessions.main(['pi', 'session', 'status', '--doing', 'Reading'], env, NOW) == 0


@pytest.mark.parametrize('name', ['start', 'turn'])
@pytest.mark.parametrize('entry', ['start-unknown', 'view-less'])
def test_own_process_entry_measured_afresh(paid_board, tmp_path, hook, monkeypatch, entry, name):
    """R-M3: this process's entry without a start is measured again at start and turn; at start an older hook's
    view-less entry of this pid gives way to this process's (Linux never checks a view-less entry, so never drops it)."""
    import tempfile
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))
    monkeypatch.setattr(process, 'same_view', lambda view, here: view == here)  # Linux's rule: no view = unknown
    env = {**pi_env(CHAT_A), 'SINTER_PI_STATE': str(pi_root())}
    own = os.getpid()
    measured = {'pid': own, 'start': process.process_creation_time(own), 'view': process.pid_view()}
    old = {'pid': own, 'start': None, 'view': process.pid_view()} if entry == 'start-unknown' else \
        {'pid': own, 'start': measured['start']}
    data = _read(_path())
    data['processes'] = [old]
    assert core.write_atomic(_path(), data)
    hook.reply(name, CHAT_A, str(paid_board), env['PI_SESSION_FILE'], None, env, NOW, prefix_files=())
    kept = [old] if entry == 'view-less' and name == 'turn' else []  # only a start replaces a view-less entry
    assert _read(_path())['processes'] == kept + [measured]


@pytest.mark.parametrize('elapsed', [60, 61, -1])
def test_age_includes_time_before_preflight(paid_board, hook, monkeypatch, capsys, elapsed):
    """The CLI captured NOW before project/caller lookups. A second clock covers those lookups as well."""
    env = {**pi_env(CHAT_A), 'SINTER_PI_STATE': str(pi_root())}
    clock = [100.0]
    _wind_down()
    monkeypatch.setattr(cost, 'selection_tick', lambda: clock[0])
    code, token = _observe(hook, env, LOCAL + '/free')
    assert code == 0 and token
    clock[0] += elapsed
    shell = {**env, 'SINTER_PI_SELECTION': token}
    if elapsed == 60:
        assert run_selected(shell, capsys)[0] == 0
    else:
        assert spend.SELECTION_CHANGED in _hold(paid_board, shell, capsys)


def test_valid_model_cannot_be_substituted(paid_board, hook, capsys):
    env = {**pi_env(CHAT_A), 'SINTER_PI_STATE': str(pi_root())}
    _wind_down()
    code, token = _observe(hook, env, 'anthropic/claude-x')
    assert code == 0 and token
    selection = _read(_file())
    selection['model'] = LOCAL + '/free'
    assert core.write_atomic(_file(), selection)
    assert spend.SELECTION_CHANGED in _hold(paid_board, {**env, 'SINTER_PI_SELECTION': token}, capsys)


@pytest.mark.parametrize('fault', ['missing', 'different-pid', 'unverified', 'reused', 'missing-start', 'view',
                                  'changed-after-claim', 'gone-after-claim', 'unreadable-after-claim'])
def test_only_the_live_owner_can_grant(paid_board, hook, capsys, monkeypatch, fault):
    env = {**pi_env(CHAT_A), 'SINTER_PI_STATE': str(pi_root())}
    _wind_down()
    code, token = _observe(hook, env, LOCAL + '/free')
    assert code == 0 and token
    env['SINTER_PI_SELECTION'] = token
    row = _read(_path())

    def fail_liveness():
        if fault == 'unreadable-after-claim':
            def unreadable(*args):
                raise OSError('test access denied')
            monkeypatch.setattr(process, 'process_state', unreadable)
        elif fault == 'gone-after-claim':
            monkeypatch.setattr(process, 'process_state', lambda *_: process.State.GONE)
        else:
            monkeypatch.setattr(process, 'process_creation_time', lambda _: 1)

    if fault.endswith('-after-claim'):
        claim = outside._claim

        def during(project):
            claim(project)
            fail_liveness()

        monkeypatch.setattr(outside_verbs, '_claim', during)
    elif fault == 'missing':
        env.pop(core.PI_PID_ENV, None)
    elif fault == 'different-pid':
        env[core.PI_PID_ENV] = 'invalid'
    elif fault == 'unverified':
        monkeypatch.setattr(process, 'process_state', lambda *_: process.State.UNVERIFIED)
    elif fault == 'reused':
        fail_liveness()
    elif fault == 'missing-start':
        row['processes'] = [{'pid': os.getpid(), 'start': None, 'view': process.pid_view()}]
        assert core.write_atomic(_path(), row)
    elif fault == 'view':
        monkeypatch.setattr(process, 'pid_view', lambda: 'different')
    assert spend.SELECTION_CHANGED in _hold(paid_board, env, capsys)


def test_switch_during_final_process_check(paid_board, hook, monkeypatch, capsys):
    """A switch can revoke the open receipt even while go holds the row lock."""
    env = {**pi_env(CHAT_A), 'SINTER_PI_STATE': str(pi_root())}
    code, token = _observe(hook, env, LOCAL + '/free')
    assert code == 0 and token
    claim, stamp = outside._claim, process.process_creation_time
    seen = []

    def switch(pid):
        seen.append(pid)
        _file().write_bytes(b'')
        return stamp(pid)

    def during(project):
        claim(project)
        monkeypatch.setattr(process, 'process_creation_time', switch)

    monkeypatch.setattr(outside_verbs, '_claim', during)
    _hold(paid_board, {**env, 'SINTER_PI_SELECTION': token}, capsys)
    assert seen == [os.getpid()]


def _command(provider='openai', model='gpt-x'):
    return emit('tool_call', {'type': 'tool_call', 'toolName': 'bash', 'input': {'command': 'echo ok'}},
                ctx={'model': {'provider': provider, 'id': model}})


@contextmanager
def _live(fake, steps, child):
    """The fake extension blocks on a pipe after shell dispatch. Closing it simulates abrupt process exit."""
    cmd = fake.prepare(steps, {}, live=True)
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, encoding='utf-8', env=child) as proc:
        try:
            line = proc.stdout.readline()
            if not line:
                error = proc.stderr.read()
                if 'ERR_UNKNOWN_FILE_EXTENSION' in error:
                    pytest.skip('this node cannot strip TypeScript types')
                pytest.fail(error)
            out = json.loads(line)
            assert out['pid'] == proc.pid
            assert not [item for item in out['results'] if 'threw' in (item.get('result') or {})]
            yield out
        finally:
            proc.communicate('exit', timeout=30)
    assert proc.returncode == 0


def _live_board(paid_board, tmp_path, monkeypatch):
    """Fake Pi running the real extension and hook on paid_board's row: (driver, fake, child env, shell env)."""
    import test_pi_session_extension as driver
    if driver.NODE is None:
        pytest.skip('Node is unavailable')
    root = tmp_path / 'example'
    fake = driver.FakePi(root)
    for source in (HOOK_FILE, SNAPSHOT_FILE, BUDGET_FILE, CORE_FILE, PATHS_FILE, COST_FILE, PLAN_FILE, PROCESS_FILE):
        shutil.copyfile(source, fake.ext / source.name)
    # Use the hook's clock injection point. The child and fake board now agree without editing any receipt.
    child_hook = fake.ext / HOOK_FILE.name
    child_hook.write_text(child_hook.read_text(encoding='utf-8').replace(
        'sys.exit(main(sys.argv[1:]))',
        f"sys.exit(main(sys.argv[1:], clock=lambda: datetime.fromisoformat('{NOW.isoformat()}')))"), encoding='utf-8')
    env = pi_env(CHAT_A)
    row = _read(_path())
    del row['processes']  # the live child below takes the place of paid_board's in-process extension
    assert core.write_atomic(_path(), row)
    fake.session_file = env['PI_SESSION_FILE']
    fake.cwd = str(paid_board)
    monkeypatch.setattr(driver, 'SID', CHAT_A)
    # The child has only this synthetic home and the isolated test roots. It cannot invoke sessions.py.
    child = {k: os.environ[k] for k in ('SystemRoot', 'WINDIR', 'PATH') if k in os.environ}
    child.update(SINTER_PI_STATE=str(pi_root()), HOME=str(root), USERPROFILE=str(root), TEMP=str(root), TMP=str(root),
                 LOCALAPPDATA=str(root), APPDATA=str(root), CLAUDE_CONFIG_DIR=str(root / '.claude'))
    return driver, fake, child, env


@pytest.mark.parametrize('scenario', ['switch', 'parallel', 'denied-unlink', 'crash'])
def test_node_and_hook_switch_without_another_prompt(paid_board, tmp_path, monkeypatch, capsys, scenario):
    """Real extension, hook and go with fake Pi, no installed config, shell command, auth or provider."""
    driver, fake, child, env = _live_board(paid_board, tmp_path, monkeypatch)
    row_spend(95, model='openai/gpt-x')
    caps(anthropic=100)
    steps = [driver.start(), driver.turn()]
    if scenario == 'switch':
        steps += [_command(), driver.select('anthropic', 'openai'), _command('anthropic', 'gpt-x'),
                  driver.select('openai', 'anthropic'), _command(), _command('openai', 'other'),
                  driver.select('anthropic', 'openai'), _command('anthropic', 'gpt-x')]
    elif scenario == 'denied-unlink':
        lock = str(core.lock_file(_path()))
        steps += [_command(LOCAL, 'free'), driver.unlink_fail(*(['EPERM'] * 3)), driver.select('anthropic', LOCAL),
                  {'do': 'plant', 'path': lock, 'text': 'held'}, _command('anthropic', 'gpt-x'),
                  {'do': 'remove', 'path': lock}]
    else:
        steps.append({**_command(LOCAL, 'free'), 'parallel': scenario == 'parallel'})
    with _live(fake, steps, child) as out:
        keys = [step['revision'] for step in out['results']]
        assert keys[0] is keys[1] is None and keys[2]
        shell = {**env, core.PI_MARK_ENV: out['mark'], core.PI_PID_ENV: str(out['pid']),
                 'SINTER_PI_SELECTION': keys[2]}
        if scenario == 'parallel':
            assert run_selected(shell, capsys)[0] == 0
        elif scenario == 'denied-unlink':
            assert keys[-1] is None
            _hold(paid_board, shell, capsys)
        elif scenario == 'switch':
            assert keys[3] is keys[5] is keys[8] is None
            assert all(keys[i] for i in (4, 6, 7, 9)) and len({k for k in keys if k}) == 5
            assert _read(_path())['model'] == 'openai/gpt-x'
            assert _read(_file())['at'] == NOW.isoformat(timespec='milliseconds')
            _hold(paid_board, shell, capsys)
            assert "95% of anthropic" in _hold(paid_board, {**shell, 'SINTER_PI_SELECTION': keys[9]}, capsys)
    if scenario == 'crash':
        # No session_shutdown event. The receipt still exists and is fresh, but the process is gone.
        assert _read(_file())['model'] == LOCAL + '/free'
        _hold(paid_board, shell, capsys)
    elif scenario == 'parallel':
        assert 'already started' in run_selected(shell, capsys)[1]
        _hold(paid_board, shell, capsys, 2)


WAY_OUT = 'If it repeats: type /reload in Pi while it is idle, or restart Pi.'


def test_receipt_refusals_name_the_way_out():
    """R-C1: a lost owner, a quit twin's leftover entry or a pre-receipt extension clears only at a session start."""
    assert spend.SELECTION_CHANGED.endswith(' ' + WAY_OUT) and spend.BILLING_CHANGED.endswith(' ' + WAY_OUT)
    doc = (Path(spend.__file__).parent / 'pi-sessions.md').read_text(encoding='utf-8')
    line = next(each for each in doc.splitlines() if each.startswith('- Start a new job from a fresh Pi shell'))
    assert '/reload' in line and 'restart Pi' in line and 'not `!`' in line


@pytest.mark.parametrize('case', ['ok', 'other-provider', 'plan', 'after-claim'])
def test_missing_receipt_gates_every_capped_provider(paid_board, capsys, monkeypatch, case):
    """R-I2: no receipt -> the unknown route: every capped provider's level, no plan exemption; none near -> go."""
    monkeypatch.setattr(billing, 'BILLING_PROBE', lambda _: pytest.fail('no receipt ran a login check'))
    if case == 'ok':
        caps(openai=200, anthropic=100)
        plan_row('plan')  # openai 95 of 200 USD
    elif case == 'other-provider':
        caps(anthropic=100)
        row_spend(95, model='openai/gpt-x')  # anthropic's 95 USD booked, the transcript on openai
    elif case == 'plan':
        caps(openai=100)
        plan_row('plan')  # a receipt would earn the plan probe; none earns no exemption
    else:
        caps(anthropic=100)
        row_spend(50)
        claim = outside._claim

        def during(project):
            claim(project)
            row_spend(95)
        monkeypatch.setattr(outside_verbs, '_claim', during)
    env = selected_env('openai/gpt-x', NOW)
    env.pop('SINTER_PI_SELECTION')
    if case == 'ok':
        assert run_selected(env, capsys)[0] == 0
        assert len(_row_jobs(paid_board)[0]) == 1
    else:
        assert _hold(paid_board, env, capsys).strip() == spend.SELECTION_CHANGED


@pytest.mark.parametrize('stage', ['gate', 'recheck'])
def test_busy_row_lock_says_retry(paid_board, capsys, monkeypatch, stage):
    """R-M1: the hook or the billing verb holds the row lock for ms: go waits LOCK_WAIT_S, then says busy."""
    row_spend(5)
    env = selected_env('anthropic/claude-x', NOW)
    lock = core.lock_file(_path())
    waits = []
    locked = core.locked

    def spy(path, wait=None):
        if path == lock:
            waits.append(wait)
        return locked(path, wait)
    monkeypatch.setattr(core, 'locked', spy)
    monkeypatch.setattr(core, 'LOCK_WAIT_S', 0.05)
    if stage == 'gate':
        assert core.lock(lock, 0)
    else:
        claim = outside._claim

        def during(project):
            claim(project)
            assert core.lock(lock, 0)
        monkeypatch.setattr(outside_verbs, '_claim', during)
    try:
        assert _hold(paid_board, env, capsys).strip() == spend.ROW_BUSY
    finally:
        core.unlock(lock)
    assert waits == [core.LOCK_WAIT_S] * (1 if stage == 'gate' else 2)


def _shell_result(text=''):
    return emit('tool_result', {'type': 'tool_result', 'toolCallId': 'c2', 'toolName': 'bash', 'input': {},
                                'content': [{'type': 'text', 'text': text}], 'isError': False})


def test_refused_receipt_dropped_at_once(paid_board, tmp_path, monkeypatch):
    """R-M2: a shell whose go was refused for the receipt drops it: the retry observes afresh, never reuses it."""
    driver, fake, child, env = _live_board(paid_board, tmp_path, monkeypatch)
    steps = [driver.start(), driver.turn(), _command(LOCAL, 'free'), _shell_result('ok'), _command(LOCAL, 'free'),
             _shell_result('Go: refused' + chr(10) + spend.SELECTION_CHANGED + chr(10)), _command(LOCAL, 'free')]
    with _live(fake, steps, child) as out:
        keys = [step['revision'] for step in out['results']]
    assert keys[0] is keys[1] is None and keys[2]
    assert keys[3] == keys[4] == keys[2]  # an ordinary result keeps it; within the window it is reused
    assert keys[5] is None and keys[6] and keys[6] != keys[2]


def _extension_constant(name):
    source = (Path(HOOK_FILE).parent / 'sinter-session' / 'index.ts').read_text(encoding='utf-8')
    found = re.search('^const ' + name + ' = (.+?);', source, re.MULTILINE)
    assert found, name
    return found[1], source


def test_selection_reuse_window_below_billing_heartbeat():
    """R-M2: a reused receipt leaves go most of BILLING_HEARTBEAT_S; the window lives in one named constant."""
    value, source = _extension_constant('SELECTION_REUSE_MS')
    assert 0 < int(value.replace('_', '')) < cost.BILLING_HEARTBEAT_S * 1000 / 2
    assert 'now - observed.at < SELECTION_REUSE_MS' in source and source.count(value) == 1  # no other copy


def test_selection_refused_text_is_go_first_sentence():
    value, _ = _extension_constant('SELECTION_REFUSED')
    assert json.loads(value) == spend.SELECTION_CHANGED.split('. ')[0] + '.'
