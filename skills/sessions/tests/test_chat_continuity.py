"""Clearing a Claude conversation, starting another process, and adopting work on request."""
import json

import pytest

import sessions
from helpers import NOW, SID_A, SID_B, START, alive, cli, jobs_of, project, register_env, write_record
from sessions_files import load_session_files


@pytest.mark.parametrize('route', ['continued', 'fresh-tagged', 'fresh-direct-adopt', 'fresh-other-role'])
def test_empty_chat_with_same_role(tmp_path, monkeypatch, capsys, privacy_git, route):
    root = project(tmp_path)
    assert root.is_relative_to(tmp_path)
    assert sessions.config_root({'CLAUDE_CONFIG_DIR': str(tmp_path)}) == tmp_path
    monkeypatch.setattr(sessions.sessions_setup, 'keep_conversations', lambda *a, **kw: None)

    def run(env, *words, code=0):
        capsys.readouterr()
        result = cli(tmp_path, *words, **env)
        captured = capsys.readouterr()
        assert result == code, (words, captured.out, captured.err)
        return captured.out + captured.err

    def identity():
        with sessions._reading(root) as db:
            assert db.execute('PRAGMA user_version').fetchone()[0] == sessions.store.SCHEMA_VERSION
            return [(r['id'], r['conversation_id']) for r in db.execute(
                'SELECT id, conversation_id FROM sessions WHERE has_file=1 ORDER BY id')]

    def tests_label():
        capsys.readouterr()
        # No coordinator or page in this fixture. Check just the specialist label.
        assert sessions.run_ready(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)}, True, state_of=alive) == 1
        return json.loads(capsys.readouterr().out)['roles']['tests']

    # No transcript or handoff. Same displayed name, role, directory and even PID in both cases.
    write_record(tmp_path, 100, SID_A, name='River QA')
    old = register_env(tmp_path, SID_A, 100)
    assert sessions.run_register(tmp_path, old, NOW, 'Check the bridge.', role='tests', state_of=alive) == 0
    run(old, 'job', 'new', 'Check north span')
    run(old, 'status', '--doing', 'Waiting for the bridge sketch')
    initial = jobs_of(tmp_path)
    assert len(initial) == 1 and initial[0]['current']
    owner = initial[0]['owner']
    assert identity() == [(owner, SID_A)]
    same_process = route == 'continued'
    start = START + 100 + (0 if same_process else 30_000_000)
    write_record(tmp_path, 100, SID_B, procStart=str(start), name='River QA')
    new = register_env(tmp_path, SID_B, 100)
    # Read-only calls before the first write. Project visibility does not establish ownership.
    assert 'Check north span' in run(new, 'jobs', '--all')
    assert 'Check north span' in run(new, 'job', 'j1')
    own = run(new, 'jobs')
    current = run(new, 'job')
    assert ('Check north span' in own) is same_process
    assert ('Check north span' in current) is same_process
    assert identity() == [(owner, SID_A)] and jobs_of(tmp_path) == initial
    assert tests_label() == 'registered'
    if route != 'fresh-direct-adopt':
        tag = 'backup' if route == 'fresh-other-role' else 'tests'
        assert sessions.run_register(tmp_path, new, NOW, 'Check the bridge.', role=tag, state_of=alive) == 0
        records = load_session_files(root)
        assert records[SID_B].role == tag
    if same_process:
        assert identity() == [(owner, SID_B)] and records[SID_B].former_ids == (SID_A,)
        assert records[SID_B].status.doing == 'Waiting for the bridge sketch'
        assert 'Check north span' in run(new, 'jobs')
        run(new, 'job', 'j1', '--stage', 'plan')
        assert jobs_of(tmp_path)[0]['stage'] == 'plan'
        assert jobs_of(tmp_path)[0]['owner'] == owner
        return

    if route == 'fresh-tagged':
        assert set(records) == {SID_A, SID_B} and records[SID_A].role == 'tests'
        assert records[SID_B].status is None and not records[SID_B].former_ids
        assert 'No jobs.' in run(new, 'jobs')
        assert 'not an open job of yours' in run(new, 'job', 'j1', '--stage', 'plan', code=2)
        assert jobs_of(tmp_path) == initial
    snapshot = identity()
    capsys.readouterr()
    assert sessions.run_recover_prompt(tmp_path, new, NOW, SID_A[:8], state_of=alive) == 0
    prompt = capsys.readouterr().out
    assert 'Waiting for the bridge sketch' in prompt and 'adopt' in prompt and 'go says go' in prompt
    assert 'previous role tag was tests' in prompt and 'ready' in prompt
    assert jobs_of(tmp_path) == initial and identity() == snapshot
    # Separate simulated, explicit recovery. Nothing in the preceding reads requested it.
    assert sessions.run_adopt(tmp_path, new, NOW, SID_A[:8], state_of=alive) == 0
    result = capsys.readouterr().out
    assert ('previous role tag was tests' in result) == (route != 'fresh-tagged')
    assert 'go says go' in result
    [(new_owner, sid)] = identity()
    assert sid == SID_B and owner != new_owner
    assert load_session_files(root)[SID_B].status.doing == 'Waiting for the bridge sketch'
    assert 'Check north span' in run(new, 'jobs')
    [moved] = jobs_of(tmp_path)
    assert (moved['id'], moved['owner']) == (1, new_owner)
    if route == 'fresh-other-role':
        assert 'kept its backup tag' in result and 'ready' in result
        assert load_session_files(root)[SID_B].role == 'backup'
        assert tests_label() == 'missing'
        return
    if route == 'fresh-direct-adopt':
        assert 'no explicit tag' in result and 'ready' in result
        assert not load_session_files(root)[SID_B].role
        assert tests_label() == 'missing'
        assert sessions.run_register(tmp_path, new, NOW, 'Check the bridge.', role='tests', state_of=alive) == 0
    assert tests_label() == 'registered'
    run(new, 'job', 'j1', '--stage', 'plan')
    assert jobs_of(tmp_path)[0]['stage'] == 'plan'
