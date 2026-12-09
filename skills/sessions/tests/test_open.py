"""Tests for `sessions.py open` (j404 task 2, spec 2026-12-09 Design): the model rule, the child's environment, the
row written before the spawn, the routes' answers (VS Code stub, console, cannot, failed) and what open prints.
Nothing here starts a process: every runner is a fake, and the system runner gets a fake Popen."""
import os
import sqlite3
import sys

import pytest

import sessions
import sessions_launch as launching
import sessions_open
import sessions_opened_store as opened
from helpers import NOW, SID_A, SID_C, alive, cli, jsonl, live_record, me, project, put_file, title, write_record, \
    write_transcript
from sessions_pi_job import BREAKAWAY, BREAKAWAY_FROM_JOB, FREE, TRAPPED

BRIEF = 'You are the scout session for Acme. Read first: README.md.'


def env_of(root):
    """The opener's environment: Claude Code's markers, a Fable model variable, one that is not Fable."""
    return {'CLAUDE_CONFIG_DIR': str(root), 'PATH': 'C:/bin', 'CLAUDECODE': '1', 'CLAUDE_CODE_ENTRYPOINT': 'claude-vscode',
            'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100', 'CLAUDE_CODE_MESSAGING_SOCKET': 'pipe',
            'CLAUDE_CODE_MESSAGING_TOKEN': 'secret', 'ANTHROPIC_DEFAULT_OPUS_MODEL': 'claude-fable-x',
            'ANTHROPIC_DEFAULT_SONNET_MODEL': 'claude-sonnet-x'}


class Runner:
    """Starts nothing: answers each route as told and keeps what it was given; `during` runs inside the console
    call, while the spawn would be under way."""

    def __init__(self, vscode='unclaimed', console='started', during=None):
        self.answers = {'vscode': vscode, 'console': console}
        self.calls = []
        self.during = during

    def vscode(self, request):
        self.calls.append(('vscode', request))
        return self.answers['vscode']

    def console(self, argv, cwd, env):
        self.calls.append(('console', argv, cwd, env))
        if self.during is not None:
            self.during(argv)
        return self.answers['console']


def brief(root, text=BRIEF):
    path = root / 'scratch' / 'brief.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def opening(root, runner, name='scout', model='opus', brief_file=None, dry_run=False, caller_key=None, running=None,
            env=None):
    return sessions_open.open_session(project(root), name, brief_file or brief(root), model, caller_key, runner,
                                      dry_run, env=env or env_of(root), running=running or {}, now=NOW)


def opened_rows(root):
    with sessions._reading(project(root)) as conn:
        if conn is None:
            return []
        return [dict(found) for found in conn.execute(
            'SELECT * FROM sessions WHERE opened_state IS NOT NULL ORDER BY id')]


def uuid_of(runner):
    """The opened session's id, from the request route D was given."""
    return next(call[1]['uuid'] for call in runner.calls if call[0] == 'vscode')


def popen_spy(seen):
    def popen(argv, **options):
        seen.append((argv, options))
    return popen


@pytest.fixture
def no_system_runner(monkeypatch):
    """The command line's runner, faked: it starts nothing and says started."""
    runner = Runner()
    monkeypatch.setattr(sessions_open, 'SystemRunner', lambda: runner)
    return runner


def test_default_model_is_opus(tmp_path, no_system_runner):
    live_record(tmp_path)
    put_file(tmp_path, SID_A, 'Coordinator.')
    env = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': str(os.getpid())}
    at_spawn = []
    no_system_runner.during = lambda argv: at_spawn.append(len(opened_rows(tmp_path)))  # committed before the spawn
    assert cli(tmp_path, 'open', '--name', 'scout', '--brief-file', str(brief(tmp_path)), **env) == 0
    found, = opened_rows(tmp_path)
    assert at_spawn == [1]
    with sessions._reading(project(tmp_path)) as conn:
        caller = conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (SID_A,)).fetchone()['id']
    assert (found['name'], found['opened_model'], found['parent']) == ('scout', 'opus', caller)
    assert launching.DEFAULT_MODEL == 'opus'


def test_models_outside_the_g8_list_are_refused(tmp_path):
    for model in ('fable', 'default', 'best', 'gpt', 'claude-fable-5-2', 'Fable[1m]', ''):
        runner = Runner()
        code, text = opening(tmp_path, runner, model=model)
        assert code == 1 and 'model' in text, model
        assert runner.calls == [] and opened_rows(tmp_path) == [], model
    for model in ('opus', 'sonnet', 'haiku', 'opusplan', 'opus[1m]', 'claude-opus-4-7', 'claude-haiku-4-5-20251001'):
        assert launching.model_allowed(model), model


def test_env_delta_drops_markers_and_fable_vars(tmp_path):
    env = env_of(tmp_path)
    delta = launching.env_delta(env)
    assert all(key in delta and delta[key] is None for key in launching.OPEN_DROPPED_ENV)
    assert delta['ANTHROPIC_DEFAULT_OPUS_MODEL'] is None
    assert 'ANTHROPIC_DEFAULT_SONNET_MODEL' not in delta and 'PATH' not in delta
    assert delta['CLAUDE_CONFIG_DIR'] == str(tmp_path)
    child = launching.child_env(env)
    assert not set(launching.OPEN_DROPPED_ENV) & set(child) and 'ANTHROPIC_DEFAULT_OPUS_MODEL' not in child
    assert child['ANTHROPIC_DEFAULT_SONNET_MODEL'] == 'claude-sonnet-x' and child['CLAUDE_CONFIG_DIR'] == str(tmp_path)
    assert child['PATH'] == 'C:/bin'
    for value, dropped in (('claude-fable-x', True), ('Fable', True), ('sonnet', False)):  # G8: subagents' model too
        env = {**env_of(tmp_path), 'claude_code_subagent_model': value}
        assert (launching.env_delta(env).get('claude_code_subagent_model', '') is None) is dropped, value
        assert ('claude_code_subagent_model' not in launching.child_env(env)) is dropped, value


def test_console_runner_gets_the_child_env(tmp_path):
    seen = []
    runner = sessions_open.SystemRunner(stance=lambda: FREE, popen=popen_spy(seen), windows=True)
    code, text = opening(tmp_path, runner)
    assert code == 0
    (argv, options), = seen
    assert options['env'] == launching.child_env(env_of(tmp_path)) and 'CLAUDECODE' not in options['env']
    assert options['env']['CLAUDE_CONFIG_DIR'] == str(tmp_path)
    assert options['cwd'] == project(tmp_path) and options['creationflags'] == sessions_open.CREATE_NEW_CONSOLE
    found, = opened_rows(tmp_path)
    assert argv == launching.launch_argv(project(tmp_path), found['conversation_id'], sys.executable)
    assert argv[1:3] == [str(launching.SCRIPT), 'launch']


def test_a_job_that_allows_breakaway_starts_the_console_outside_it(tmp_path):
    seen = []
    runner = sessions_open.SystemRunner(stance=lambda: BREAKAWAY, popen=popen_spy(seen), windows=True)
    assert opening(tmp_path, runner)[0] == 0
    assert seen[0][1]['creationflags'] == sessions_open.CREATE_NEW_CONSOLE | BREAKAWAY_FROM_JOB


def test_trapped_job_is_cannot_spawn(tmp_path):
    for stance, windows in ((TRAPPED, True), (FREE, False)):
        seen = []
        runner = sessions_open.SystemRunner(stance=lambda: stance, popen=popen_spy(seen), windows=windows)
        code, text = opening(tmp_path, runner, name=f'scout-{windows}')
        assert code == 0 and text.splitlines()[0].startswith('manual:'), text
        assert seen == []
    assert [found['opened_state'] for found in opened_rows(tmp_path)] == ['opening', 'opening']  # launch still can


def test_row_is_written_before_the_spawn(tmp_path):
    seen = []

    def during(argv):
        with sessions._reading(project(tmp_path)) as conn:  # another connection: only what was committed
            found = opened.opened_row(conn, argv[-1])
        seen.append((found['name'], found['opened_state'], found['opened_model'], found['opened_route']))
        seen.append(launching.brief_copy(project(tmp_path), argv[-1]).read_text(encoding='utf-8'))

    assert opening(tmp_path, Runner(during=during), model='sonnet')[0] == 0
    assert seen == [('scout', 'opening', 'sonnet', 'console'), BRIEF]


def test_failed_spawn_deletes_the_row_and_prints_manual(tmp_path):
    runner = Runner(console='failed')
    code, text = opening(tmp_path, runner)
    assert code == 1 and text.splitlines()[0].startswith('manual:')
    assert opened_rows(tmp_path) == []
    assert 'scout' in text and 'Read ' in text  # today's steps: name it, send it its brief


def test_name_check_and_row_write_are_one_transaction(tmp_path, monkeypatch):
    real, locked, second = opened.record_opening, [], []

    def spy(conn, *args, **options):
        other = sqlite3.connect(project(tmp_path) / sessions.DATABASE, timeout=0)
        try:
            other.execute('BEGIN IMMEDIATE')  # the check runs under the write lock its write commits under
        except sqlite3.OperationalError as error:
            locked.append('locked' in str(error))
        else:
            other.rollback()
            locked.append(False)
        finally:
            other.close()
        return real(conn, *args, **options)

    monkeypatch.setattr(opened, 'record_opening', spy)
    first = opening(tmp_path, Runner(during=lambda argv: second.append(opening(tmp_path, Runner(), name=' SCOUT '))))
    assert first[0] == 0 and locked == [True, True]
    (code, text), = second
    assert code == 1 and 'taken' in text
    assert [found['name'] for found in opened_rows(tmp_path)] == ['scout']


def test_a_running_sessions_name_is_refused(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'Scout')))
    runner = Runner()
    code = sessions_open.run_open(tmp_path, me(tmp_path), NOW, 'scout', str(brief(tmp_path)), 'opus', 'claude', False,
                                  state_of=alive, runner=runner)
    assert code == 1 and runner.calls == [] and opened_rows(tmp_path) == []
    assert 'a running session is called scout' in capsys.readouterr().out


def test_empty_name_or_brief_is_refused(tmp_path):
    empty = tmp_path / 'empty.md'
    empty.write_text(' \n', encoding='utf-8')
    for name, brief_file in ((' ', None), ('scout', tmp_path / 'missing.md'), ('scout', empty)):
        runner = Runner()
        code, text = opening(tmp_path, runner, name=name, brief_file=brief_file)
        assert code == 1 and runner.calls == [] and opened_rows(tmp_path) == [], text


def test_dry_run_writes_nothing(tmp_path, capsys):
    runner = Runner()
    code, text = opening(tmp_path, runner, dry_run=True)
    assert code == 0 and runner.calls == []
    assert 'launch' in text and 'console' in text and 'scout' in text and 'opus' in text
    assert not (project(tmp_path) / sessions.DATABASE).exists()
    assert not (project(tmp_path) / sessions.FILES_DIR / opened.OPENED_DIR).exists()
    live_record(tmp_path)
    env = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': str(os.getpid())}
    assert cli(tmp_path, 'open', '--name', 'scout', '--brief-file', str(brief(tmp_path)), '--dry-run', **env) == 0
    assert 'dry run' in capsys.readouterr().out and opened_rows(tmp_path) == []


def test_success_prints_name_id_where_and_board_line(tmp_path):
    runner = Runner()
    code, text = opening(tmp_path, runner, caller_key=None)
    uuid = uuid_of(runner)
    assert code == 0 and not text.startswith('manual:')
    assert 'scout' in text and uuid in text and 'console window' in text
    assert any(line.startswith('Board: scout') for line in text.splitlines()), text


def test_the_vscode_route_is_tried_first_with_no_argv_and_no_full_env(tmp_path):
    runner = Runner()
    opening(tmp_path, runner)
    (route, request), (second, *_) = runner.calls
    assert (route, second) == ('vscode', 'console')
    assert set(request) == {'uuid', 'name', 'cwd', 'at', 'env'}
    assert request['env'] == launching.env_delta(env_of(tmp_path)) and request['name'] == 'scout'
    assert sessions_open.SystemRunner(stance=lambda: FREE, popen=popen_spy([]), windows=True).vscode(request) \
        == 'unclaimed'  # route D comes in task 7


def test_harness_other_than_claude_is_refused(tmp_path, no_system_runner):
    with pytest.raises(SystemExit):
        cli(tmp_path, 'open', '--name', 'scout', '--brief-file', str(brief(tmp_path)), '--harness', 'pi')
    assert no_system_runner.calls == [] and opened_rows(tmp_path) == []


def test_an_unreadable_record_keeps_an_opened_sessions_name(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'lead')))
    with sessions._writing(project(tmp_path)) as conn:  # scout: opened, registered, its conversation not listed
        opened.mark_running(conn, opened.record_opening(conn, SID_C, 'scout', None, 'console', 'opus',
                                                        sessions._stamp(NOW), ()))
    (tmp_path / 'sessions' / '999.json').write_text('{', encoding='utf-8')  # it might be scout's: unknown, held
    runner = Runner()
    code = sessions_open.run_open(tmp_path, me(tmp_path), NOW, 'scout', str(brief(tmp_path)), 'opus', 'claude', False,
                                  state_of=alive, runner=runner)
    assert code == 1 and runner.calls == [] and 'taken' in capsys.readouterr().out
    (tmp_path / 'sessions' / '999.json').unlink()  # every record read: scout is closed, its name free
    assert sessions_open.run_open(tmp_path, me(tmp_path), NOW, 'scout', str(brief(tmp_path)), 'opus', 'claude',
                                  False, state_of=alive, runner=runner) == 0
