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
import outside_hook_process as process
import sessions_outside as outside
import sessions_pi_billing as billing
import sessions_pi_spend as spend
from helpers import NOW, sessions
from outside_cases import pi_env
from test_pi_session_extension import emit
from test_pi_session_hook import CORE_FILE, COST_FILE, HOOK_FILE, PATHS_FILE, PROCESS_FILE, hook
from test_pi_spend_go import (CHAT_A, ROW, LOCAL, _probe, _row_jobs, caps, paid_board, pi_root,
                             plan_row, row_spend, run_selected, selected_env)


def _path():
    return core.state_file(pi_root(), ROW)


def _file():
    return _path().with_suffix('.selection')


def _read(p):
    return json.loads(p.read_text(encoding='utf-8'))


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
    _hold(paid_board, env, capsys)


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
            assert cost.mark_plan_out(pi_root(), 'openai', None, NOW)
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

    monkeypatch.setattr(outside, '_claim', during)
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
        assert cost.mark_plan_out(pi_root(), 'openai', None, NOW)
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
    _file().unlink()
    assert 'already started' in run_selected(env, capsys)[1]
    _hold(paid_board, env, capsys, 2)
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
    """A start and a subsequent heartbeat may change the general extension mark, never revive an old shell."""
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
    _hold(paid_board, {**env, 'SINTER_PI_SELECTION': token}, capsys)
    if restart == 'same':
        code, newer = _observe(hook, env, LOCAL + '/free')
        assert code == 0 and token != newer
        assert run_selected({**env, 'SINTER_PI_SELECTION': newer}, capsys)[0] == 0
    else:
        assert _observe(hook, env, LOCAL + '/free') == (2, '')
    assert sessions.main(['pi', 'session', 'status', '--doing', 'Reading'], env, NOW) == 0


@pytest.mark.parametrize('elapsed', [60, 61, -1])
def test_age_includes_time_before_preflight(paid_board, hook, monkeypatch, capsys, elapsed):
    """The CLI captured NOW before project/caller lookups. A second clock covers those lookups as well."""
    env = {**pi_env(CHAT_A), 'SINTER_PI_STATE': str(pi_root())}
    clock = [100.0]
    monkeypatch.setattr(cost, 'selection_tick', lambda: clock[0])
    code, token = _observe(hook, env, LOCAL + '/free')
    assert code == 0 and token
    clock[0] += elapsed
    shell = {**env, 'SINTER_PI_SELECTION': token}
    if elapsed == 60:
        assert run_selected(shell, capsys)[0] == 0
    else:
        _hold(paid_board, shell, capsys)


def test_valid_model_cannot_be_substituted(paid_board, hook, capsys):
    env = {**pi_env(CHAT_A), 'SINTER_PI_STATE': str(pi_root())}
    code, token = _observe(hook, env, 'anthropic/claude-x')
    assert code == 0 and token
    selection = _read(_file())
    selection['model'] = LOCAL + '/free'
    assert core.write_atomic(_file(), selection)
    _hold(paid_board, {**env, 'SINTER_PI_SELECTION': token}, capsys)


@pytest.mark.parametrize('fault', ['missing', 'different-pid', 'unverified', 'reused', 'missing-start', 'view',
                                  'changed-after-claim', 'gone-after-claim', 'unreadable-after-claim'])
def test_only_the_live_owner_can_grant(paid_board, hook, capsys, monkeypatch, fault):
    env = {**pi_env(CHAT_A), 'SINTER_PI_STATE': str(pi_root())}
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

        monkeypatch.setattr(outside, '_claim', during)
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
    _hold(paid_board, env, capsys)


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

    monkeypatch.setattr(outside, '_claim', during)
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


@pytest.mark.parametrize('scenario', ['switch', 'parallel', 'denied-unlink', 'crash'])
def test_node_and_hook_switch_without_another_prompt(paid_board, tmp_path, monkeypatch, capsys, scenario):
    """Real extension, hook and go with fake Pi, no installed config, shell command, auth or provider."""
    import test_pi_session_extension as driver
    if driver.NODE is None:
        pytest.skip('Node is unavailable')
    root = tmp_path / 'example'
    fake = driver.FakePi(root)
    for source in (HOOK_FILE, CORE_FILE, PATHS_FILE, COST_FILE, PROCESS_FILE):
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
