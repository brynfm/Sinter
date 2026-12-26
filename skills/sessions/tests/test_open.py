"""Tests for `sessions.py open` (j404 tasks 2 and 7, spec 2026-12-09 Design): the model rule, the child's environment,
the row written before the spawn, the routes' answers (VS Code, console, cannot, failed) and what open prints. Route D
runs against a board folder in the temp folder, the extension's moves made by hand on a fake clock.
Nothing here starts a process: every runner is a fake, and the system runner gets a fake Popen."""
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

import sessions
import sessions_launch as launching
import sessions_offer
import sessions_open
import sessions_opened_store as opened
from helpers import NOW, SID_A, SID_C, SID_D, alive, cli, jsonl, live_record, me, project, put_file, title, write_record, \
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
    monkeypatch.setattr(sessions_open, 'SystemRunner', lambda **options: runner)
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


def test_env_delta_nulls_the_markers_and_the_child_env_drops_fable_vars(tmp_path):
    """The delta is what the extension takes (openrequests.ts acceptedEnv); launch's child_env drops the Fable vars
    before Claude Code starts, whatever the terminal's own environment holds."""
    env = env_of(tmp_path)
    delta = launching.env_delta(env)
    assert delta == {**dict.fromkeys(launching.OPEN_DROPPED_ENV), 'CLAUDE_CONFIG_DIR': str(tmp_path)}
    child = launching.child_env(env)
    assert not set(launching.OPEN_DROPPED_ENV) & set(child) and 'ANTHROPIC_DEFAULT_OPUS_MODEL' not in child
    assert child['ANTHROPIC_DEFAULT_SONNET_MODEL'] == 'claude-sonnet-x' and child['CLAUDE_CONFIG_DIR'] == str(tmp_path)
    assert child['PATH'] == 'C:/bin'
    for value, dropped in (('claude-fable-x', True), ('Fable', True), ('sonnet', False)):  # G8: subagents' model too
        env = {**env_of(tmp_path), 'claude_code_subagent_model': value}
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
        seen.append((found['name'], found['opened_state'], found['opened_model'], found['opened_route'],
                     found['cwd']))
        seen.append(launching.brief_copy(project(tmp_path), argv[-1]).read_text(encoding='utf-8'))

    assert opening(tmp_path, Runner(during=during), model='sonnet')[0] == 0
    assert seen == [('scout', 'opening', 'sonnet', 'console', str(project(tmp_path))), BRIEF]  # cwd: final I1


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


def closed_scout(root):
    """The caller running; Scout registered in its project and closed (its file and transcript, no record)."""
    write_record(root, 100, SID_A)
    write_transcript(root, SID_D, jsonl(title(SID_D, 'Scout')))
    put_file(root, SID_D, 'Scout.')


CLOSED_REFUSAL = ('open: refused: scout is a closed session: reopen it from the board, or free the name first:\n'
                  '  sessions.py forget scout')


@pytest.mark.parametrize('dry_run', [False, True])
def test_a_closed_sessions_name_is_refused_dry_run_too(tmp_path, capsys, dry_run):
    # j427 part 2: a second row of the same name would show beside the closed one
    closed_scout(tmp_path)
    runner = Runner()
    code = sessions_open.run_open(tmp_path, me(tmp_path), NOW, 'scout', str(brief(tmp_path)), 'opus', 'claude', dry_run,
                                  state_of=alive, runner=runner)
    assert code == 1 and runner.calls == [] and opened_rows(tmp_path) == []
    assert capsys.readouterr().out.strip() == CLOSED_REFUSAL
    assert not (project(tmp_path) / sessions.FILES_DIR / opened.OPENED_DIR).exists()


def test_a_forgotten_sessions_name_is_free(tmp_path, capsys):
    closed_scout(tmp_path)
    assert sessions.main(['forget', 'Scout'], me(tmp_path), NOW) == 0
    runner = Runner()
    code = sessions_open.run_open(tmp_path, me(tmp_path), NOW, 'scout', str(brief(tmp_path)), 'opus', 'claude', False,
                                  state_of=alive, runner=runner)
    assert code == 0 and [found['name'] for found in opened_rows(tmp_path)] == ['scout']
    assert 'closed session' not in capsys.readouterr().out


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
    assert sessions_open.SystemRunner(stance=lambda: FREE, popen=popen_spy([]), windows=True,
                                      env=env_of(tmp_path)).vscode(request) == 'unclaimed'  # no board held here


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


# ---- Route D (task 7): a request file in the board folder, the Sinter extension's answer by marker files ------------

WALL = 1_800_000_000.0  # the sweep's clock (seconds since the epoch): a marker's age is WALL - its mtime
EXTENSION = Path(launching.__file__).resolve().parents[3] / 'mods' / 'sinter-extension'


class FakeTime:
    """Route D's clock and sleep: each sleep moves the clock on, then runs the steps due by then (the extension's
    moves, `(when, action)` in order)."""

    def __init__(self, steps=()):
        self.now, self.slept, self.steps = 0.0, [], list(steps)

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds
        while self.steps and self.steps[0][0] <= self.now:
            self.steps.pop(0)[1]()


class Extension:
    """The Sinter extension's side (openrequests.ts take), by hand: claim by rename, answer by a marker written whole,
    then the claim file gone."""

    def __init__(self, folder):
        self.folder, self.uuid, self.request = folder, None, None

    def claim(self):
        asked, = self.folder.glob('open-*.json')
        self.request = json.loads(asked.read_text(encoding='utf-8'))
        self.uuid = re.fullmatch(r'open-(.+)\.json', asked.name).group(1)
        asked.rename(self.folder / f'open-{self.uuid}.claimed')

    def answer(self, ending, text):
        (self.folder / f'open-{self.uuid}.{ending}').write_text(text, encoding='utf-8')
        (self.folder / f'open-{self.uuid}.claimed').unlink()


def board_folder(root):
    """The board this project's VS Code window holds: its page in the project's dashboard folder."""
    folder = project(root) / sessions.FILES_DIR / 'dashboard'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'index.html').write_text('<html></html>', encoding='utf-8')
    return folder


def route_d(root, fake, consoles, env=None, rename=os.rename, wall=time.time):
    """The real runner on route D's fakes: time, and a console Popen that records instead of starting."""
    waits = sessions_open.Waits(clock=fake.clock, wall=wall, sleep=fake.sleep, rename=rename)
    return sessions_open.SystemRunner(stance=lambda: FREE, popen=popen_spy(consoles), windows=True,
                                      env=env_of(root) if env is None else env, waits=waits)


def left(folder):
    return sorted(path.name for path in folder.iterdir())


def renames_into(seen):
    def rename(source, target):
        seen.append((Path(source).name, Path(target).name))
        os.rename(source, target)
    return rename


def test_unclaimed_request_is_withdrawn_then_console(tmp_path):
    folder, fake, consoles, renamed = board_folder(tmp_path), FakeTime(), [], []
    code, text = opening(tmp_path, route_d(tmp_path, fake, consoles, rename=renames_into(renamed)))
    uuid = opened_rows(tmp_path)[0]['conversation_id']
    assert code == 0 and 'a new console window' in text and len(consoles) == 1
    assert renamed == [(f'open-{uuid}.json', f'open-{uuid}.withdrawn')]  # its own rename: no window takes it now
    assert sessions_open.OPEN_CLAIM_SECONDS <= fake.now < sessions_open.OPEN_CLAIM_SECONDS + 1
    assert left(folder) == ['index.html']  # .withdrawn deleted once won
    assert opened_rows(tmp_path)[0]['opened_route'] == 'console'


def test_claim_racing_withdraw_never_opens_a_console(tmp_path):
    folder, consoles, renamed = board_folder(tmp_path), [], []
    extension = Extension(folder)
    claim_at = sessions_open.OPEN_CLAIM_SECONDS  # in the sleep that ends the claim wait: the withdraw finds it gone
    fake = FakeTime([(claim_at, extension.claim), (claim_at + 2, lambda: extension.answer('started', '4242'))])
    code, text = opening(tmp_path, route_d(tmp_path, fake, consoles, rename=renames_into(renamed)))
    uuid = extension.uuid
    assert renamed == [(f'open-{uuid}.json', f'open-{uuid}.withdrawn')]  # tried, lost: the extension's rename won
    assert code == 0 and 'a VS Code terminal tab' in text and consoles == []
    assert opened_rows(tmp_path)[0]['opened_route'] == 'vscode'


def test_claimed_without_started_is_did_not_start_exit_1(tmp_path):
    folder, consoles = board_folder(tmp_path), []
    extension = Extension(folder)
    fake = FakeTime([(1, extension.claim)])
    code, text = opening(tmp_path, route_d(tmp_path, fake, consoles))
    assert code == 1 and 'did not start' in text and consoles == []  # never a console after a claim
    assert 1 + sessions_open.OPEN_WAIT_SECONDS <= fake.now < 2 + sessions_open.OPEN_WAIT_SECONDS
    found, = opened_rows(tmp_path)
    assert (found['opened_state'], found['opened_route']) == ('opening', 'vscode')  # a late start: restore skips it


def test_started_records_vscode_route(tmp_path):
    folder, consoles = board_folder(tmp_path), []
    extension = Extension(folder)
    fake = FakeTime([(1, extension.claim), (2, lambda: extension.answer('started', '4242'))])
    code, text = opening(tmp_path, route_d(tmp_path, fake, consoles))
    assert code == 0 and 'a VS Code terminal tab' in text and consoles == []
    found, = opened_rows(tmp_path)
    assert (found['conversation_id'], found['opened_route']) == (extension.uuid, 'vscode')
    assert fake.now < 3


def test_request_holds_no_argv_and_only_the_env_delta(tmp_path, monkeypatch):
    folder, consoles, written = board_folder(tmp_path), [], []
    real = sessions_open.write_atomic

    def spy(target, text):
        written.append(Path(target).name)
        return real(target, text)

    monkeypatch.setattr(sessions_open, 'write_atomic', spy)
    extension = Extension(folder)
    fake = FakeTime([(1, extension.claim), (2, lambda: extension.answer('started', '4242'))])
    env = {**env_of(tmp_path), 'ANTHROPIC_MODEL': 'claude-fable-x', 'SECRET_TOKEN': 'x'}
    assert opening(tmp_path, route_d(tmp_path, fake, consoles, env=env), env=env)[0] == 0
    request, uuid = extension.request, extension.uuid
    assert f'open-{uuid}.json' in written  # whole: a temp file, then the rename
    assert set(request) == {'uuid', 'name', 'cwd', 'at', 'env'} and request['uuid'] == uuid
    assert (request['name'], request['cwd']) == ('scout', str(project(tmp_path)))
    assert request['at'].endswith('Z') and datetime.strptime(request['at'], '%Y-%m-%dT%H:%M:%SZ')
    assert request['env'] == {**dict.fromkeys(launching.OPEN_DROPPED_ENV), 'CLAUDE_CONFIG_DIR': str(tmp_path)}
    default = {**env, 'CLAUDE_CONFIG_DIR': str(Path.home() / '.claude')}  # the default account: never passed
    assert 'CLAUDE_CONFIG_DIR' not in launching.env_delta(default)


def test_marker_files_are_deleted_after_reading(tmp_path):
    folder = board_folder(tmp_path)
    for name, answer, code in (('scout', 'started', 0), ('ranger', 'failed', 1)):
        extension, consoles = Extension(folder), []
        fake = FakeTime([(1, extension.claim), (2, lambda: extension.answer(answer, 'no terminal process'))])
        result, text = opening(tmp_path, route_d(tmp_path, fake, consoles), name=name)
        assert result == code and consoles == [], text
        assert left(folder) == ['index.html'], answer  # .started / .failed read, then deleted
    assert text.startswith('manual:') and [found['name'] for found in opened_rows(tmp_path)] == ['scout']


def test_a_withdraw_that_keeps_failing_waits_for_the_answer_never_a_second_open(tmp_path):
    folder, consoles, tries = board_folder(tmp_path), [], []

    def locked(source, target):  # the request held open (Windows: a reader's handle): never renamed
        tries.append(Path(target).name)
        raise PermissionError('in use')

    extension = Extension(folder)
    claim_at = sessions_open.OPEN_CLAIM_SECONDS + 1
    fake = FakeTime([(claim_at, extension.claim), (claim_at + 1, lambda: extension.answer('started', '4242'))])
    code, text = opening(tmp_path, route_d(tmp_path, fake, consoles, rename=locked))
    assert len(tries) == sessions_open.WITHDRAW_TRIES  # retried briefly, then counted lost
    assert code == 0 and 'a VS Code terminal tab' in text and consoles == []


def test_a_withdraw_that_fails_once_is_retried_and_wins(tmp_path):
    folder, consoles, tries = board_folder(tmp_path), [], []

    def once(source, target):
        tries.append(Path(target).name)
        if len(tries) == 1:
            raise PermissionError('in use')
        os.rename(source, target)

    code, text = opening(tmp_path, route_d(tmp_path, FakeTime(), consoles, rename=once))
    assert len(tries) == 2 and code == 0 and len(consoles) == 1 and left(folder) == ['index.html']


def test_route_d_needs_vs_code_and_a_board(tmp_path):
    outside = {key: value for key, value in env_of(tmp_path).items() if key != 'CLAUDE_CODE_ENTRYPOINT'}
    cases = ((env_of(tmp_path), False, False),  # the VS Code panel, no board: straight to the console
             (outside, True, False),  # a board, a session outside VS Code: the same
             ({**outside, 'TERM_PROGRAM': 'vscode'}, True, True))  # a CLI in VS Code's terminal, the board: D tried
    for env, board, tried in cases:
        if board:
            board_folder(tmp_path)
        fake, consoles = FakeTime(), []
        name = f'scout-{len(opened_rows(tmp_path))}'
        code, text = opening(tmp_path, route_d(tmp_path, fake, consoles, env=env), name=name, env=env)
        assert code == 0 and len(consoles) == 1 and (fake.now > 0) is tried, (env, board)


def test_old_markers_are_swept_and_fresh_ones_kept(tmp_path):
    folder = board_folder(tmp_path)
    old, fresh = SID_A, SID_C
    window = sessions_open.OPEN_MARKER_SECONDS
    endings = ('json', 'claimed', 'started', 'failed', 'withdrawn', 'started.4242.tmp')
    for uuid, age in ((old, window + 1), (fresh, window - 1)):
        for ending in endings:
            path = folder / f'open-{uuid}.{ending}'
            path.write_text('x', encoding='utf-8')
            os.utime(path, (WALL - age, WALL - age))
    for other in ('close.json', 'reopen.claimed.json', 'board-data.js'):  # never route D's
        (folder / other).write_text('x', encoding='utf-8')
        os.utime(folder / other, (WALL - window * 9, WALL - window * 9))
    outside = {key: value for key, value in env_of(tmp_path).items() if key != 'CLAUDE_CODE_ENTRYPOINT'}
    fake, consoles = FakeTime(), []
    assert opening(tmp_path, route_d(tmp_path, fake, consoles, env=outside, wall=lambda: WALL), env=outside)[0] == 0
    assert left(folder) == sorted(['board-data.js', 'close.json', 'index.html', 'reopen.claimed.json',
                                   *(f'open-{fresh}.{ending}' for ending in endings)])


def test_claim_and_wait_fit_the_mod_tool_limit():
    """register.ts runs a sessions.py tool call for at most 60 s; the claim wait outlasts the extension's poll."""
    worst = (sessions_open.OPEN_CLAIM_SECONDS + sessions_open.OPEN_WAIT_SECONDS
             + sessions_open.WITHDRAW_TRIES * sessions_open.WITHDRAW_RETRY_SECONDS)
    assert worst < 60
    asks = (EXTENSION / 'asks.ts').read_text(encoding='utf-8')  # POLL_MS: the board files' look
    poll_ms = int(re.search(r'const POLL_MS = ([\d_]+)', asks).group(1).replace('_', ''))
    assert sessions_open.OPEN_CLAIM_SECONDS * 1000 > poll_ms
    assert sessions_open.OPEN_MARKER_SECONDS > sessions_open.OPEN_CLAIM_SECONDS + sessions_open.OPEN_WAIT_SECONDS


def test_the_extension_copies_hold_the_python_values():
    """openrequests.ts copies OPEN_WAIT_SECONDS (source: sessions_open.py) and OPEN_DROPPED_ENV (sessions_launch.py)."""
    text = (EXTENSION / 'openrequests.ts').read_text(encoding='utf-8')
    wait = re.search(r'const OPEN_WAIT_SECONDS = ([\d_]+)', text)
    assert wait is not None and int(wait.group(1).replace('_', '')) == sessions_open.OPEN_WAIT_SECONDS
    dropped = re.search(r'const OPEN_DROPPED_ENV = \[(.*?)\] as const', text, re.DOTALL)
    assert dropped is not None
    assert tuple(re.findall(r"'([A-Z_]+)'", dropped.group(1))) == launching.OPEN_DROPPED_ENV
    nudge = re.search(r"const OFFERS_NUDGE = '([a-z.]+)'", (EXTENSION / 'asks.ts').read_text(encoding='utf-8'))
    assert nudge is not None and nudge.group(1) == sessions_offer.NUDGE_FILE  # else no Start question ever comes up
    asked = re.search(r"const ASKED_FILE = '([a-z.]+)'", (EXTENSION / 'offers.ts').read_text(encoding='utf-8'))
    assert asked is not None and asked.group(1) == sessions_offer.ASKED_FILE  # else every offer reads as never asked


def test_route_is_vscode_while_the_request_is_out(tmp_path):
    """Review I1: the opener may die, or give up, while VS Code still starts the terminal: the row says route D."""
    folder, consoles, seen = board_folder(tmp_path), [], []
    extension = Extension(folder)

    def claim():
        extension.claim()
        seen.append(opened_rows(tmp_path)[0]['opened_route'])

    code, _ = opening(tmp_path, route_d(tmp_path, FakeTime([(1, claim)]), consoles))
    assert seen == ['vscode'] and code == 1 and opened_rows(tmp_path)[0]['opened_route'] == 'vscode'


def test_a_request_never_written_goes_to_the_console(tmp_path, monkeypatch):
    """Review M1: the board folder not writable: no request out, so the console route, the row back to 'console'."""
    folder, fake, consoles = board_folder(tmp_path), FakeTime(), []

    real = sessions_open.write_atomic

    def refuse(target, text):  # the brief's copy is written; route D's request is not
        if Path(target).name.startswith('open-'):
            raise PermissionError('read-only')
        return real(target, text)

    monkeypatch.setattr(sessions_open, 'write_atomic', refuse)
    code, text = opening(tmp_path, route_d(tmp_path, fake, consoles))
    assert code == 0 and len(consoles) == 1 and fake.now == 0 and left(folder) == ['index.html']
    assert opened_rows(tmp_path)[0]['opened_route'] == 'console'


def test_a_request_out_despite_a_write_error_waits_for_its_claim(tmp_path, monkeypatch):
    """Review M1: written, then an error after (a folder sync): the request is out, so its claim is awaited."""
    folder, consoles = board_folder(tmp_path), []
    real = sessions_open.write_atomic

    def late(target, text):
        written = real(target, text)
        if Path(target).name.startswith('open-'):
            raise OSError('folder sync failed')
        return written

    monkeypatch.setattr(sessions_open, 'write_atomic', late)
    extension = Extension(folder)
    fake = FakeTime([(1, extension.claim), (2, lambda: extension.answer('started', '4242'))])
    code, text = opening(tmp_path, route_d(tmp_path, fake, consoles))
    assert code == 0 and consoles == [] and opened_rows(tmp_path)[0]['opened_route'] == 'vscode'


def test_open_help_names_each_route_in_order():
    """Final review M4: route D (a VS Code terminal tab) first, then a console window (Windows), then manual steps."""
    text = ' '.join(sessions.build_parser().format_help().split())
    assert 'a VS Code terminal tab, else a console window (Windows), else manual steps' in text
