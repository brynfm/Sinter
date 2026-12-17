"""Pi runs on the board and in agent counts (j240 Task 7b, spec D2 ownership, D7 board): the `pi` line, the board JSON's
`pi` key, a live run as an agent of its dispatcher (merge refuses it), the dispatcher's unreviewed runs. Temp state
only: SINTER_PI_STATE is the conftest's temp folder."""
import json
import os
from datetime import timedelta
from pathlib import Path

import pytest

import outside_hook_core as core
import outside_hook_plan as plans
import sessions
import sessions_gpu as gpu
import sessions_pi_board as pi_board
import sessions_pi_state as pi_state
from helpers import NOW, SID_A, SID_B, alive, crew, project
from sessions_base import process_creation_time
from sessions_land_state import pid_view
from sessions_pi_local import local_root
from sessions_pi_state import Budget, ModelEntry, Models, append_ledger, save_models, write_record
from test_board_json import board_json
from test_merge_plan import board as merge_board
from test_merge_plan import plan

MINUTE_AGO = (NOW - timedelta(minutes=1)).isoformat(timespec='seconds')
TWO_DAYS_AGO = (NOW - timedelta(days=2)).isoformat(timespec='seconds')


@pytest.fixture
def state():
    return Path(os.environ['SINTER_PI_STATE'])


def models(state):
    save_models(state, Models(
        {'haiku': ModelEntry('haiku', 'anthropic/claude-haiku-4-5', 'off', (), 1, (), '')},
        {'anthropic': Budget(20.0, None, None, None, None, 0)}))


def record(state, run, status, dispatcher=SID_A, cost=0.0, ended=None, live=False, **fields):
    data = {'run': run, 'job': run.split('-')[0], 'model': 'haiku', 'provider': 'anthropic', 'tier': 'mechanical',
            'state': status, 'costUsd': cost, 'dispatcher': dispatcher, **fields}
    if ended:
        data['ended'] = ended
    if live:
        data.update(runnerPid=os.getpid(), runnerStart=process_creation_time(os.getpid()))
    write_record(state, run, data)


def text_board(root):
    env = {'CLAUDE_CONFIG_DIR': str(root), 'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, alive, caller=caller)
    return sessions.format_board(root, caller, directory, sessions.load_session_files(caller.root), NOW, alive)


def fill(state):
    models(state)
    record(state, 'j7-1', 'running', cost=0.5, live=True)
    record(state, 'j8-1', 'done', cost=1.0, ended=MINUTE_AGO)
    record(state, 'j9-1', 'failed', cost=0.25, ended=MINUTE_AGO)
    record(state, 'j10-1', 'done', ended=TWO_DAYS_AGO)
    append_ledger(state, {'kind': 'verdict', 'run': 'j10-1', 'verdict': 'accepted', 'at': TWO_DAYS_AGO})


def test_board_line_and_json_key(tmp_path, state):
    crew(tmp_path)
    fill(state)
    summary = pi_board.pi_summary(state, NOW)
    assert summary == {'running': [{'run': 'j7-1', 'model': 'haiku', 'job': 'j7'}], 'doneToday': 1, 'failedToday': 1,
                       'plan': [],
                       'spend': [{'provider': 'anthropic', 'usd': 1.75, 'budget': 20.0, 'workersUsd': 1.75,
                                  'sessionsUsd': 0.0, 'level': 'ok'}]}
    assert pi_board.pi_line(summary) == 'pi: 1 running (j7-1 haiku), 1 done, 1 failed today; anthropic $1.75 of $20.00'
    assert 'pi: 1 running (j7-1 haiku), 1 done, 1 failed today; anthropic $1.75 of $20.00' in text_board(tmp_path)
    assert board_json(tmp_path)['pi'] == summary


def test_legacy_local_board(state, monkeypatch):
    from test_pi_models import LEGACY_LIMITS, LEGACY_WARNING, legacy_local_models
    state.mkdir(parents=True, exist_ok=True)
    path = state / pi_state.MODELS_FILE
    path.write_text(json.dumps(legacy_local_models()), encoding='utf-8')
    before = path.read_bytes()
    record(state, 'j7-1', 'running', live=True, cost=1.25)
    record(state, 'j8-1', 'done', ended=MINUTE_AGO)
    record(state, 'j9-1', 'failed', ended=MINUTE_AGO)
    record(state, 'j10-1', 'done', ended=TWO_DAYS_AGO)

    def forbidden(*args, **kwargs):
        pytest.fail('no totals, advisory writes, ledger or server details in a diagnostic')

    for name in ('read_ledger', 'display_usage', 'refresh_levels'):
        monkeypatch.setattr(pi_board, name, forbidden)
    snapshot = pi_board.PiSnapshot(state)
    monkeypatch.setattr(snapshot, 'machine_lines', forbidden)
    summary = snapshot.summary(NOW)
    assert summary == {'running': [{'run': 'j7-1', 'model': 'haiku', 'job': 'j7'}],
                       'doneToday': 1, 'failedToday': 1, 'spend': [],
                       'diagnostic': {'warning': LEGACY_WARNING, 'budgets': LEGACY_LIMITS}}
    line = pi_board.pi_line(summary)
    assert '1 running' in line and '1 done, 1 failed today' in line
    assert LEGACY_WARNING in line and all(text in line for text in LEGACY_LIMITS)
    assert snapshot.board_lines(SID_A, NOW) == [line]
    assert path.read_bytes() == before and not (state / core.SPEND_LEVEL_FILE).exists()


def test_legacy_local_empty_limits(state, capsys):
    from test_pi_models import LEGACY_WARNING, legacy_local_models, pi
    data = legacy_local_models()
    del data['budgets']
    state.mkdir(parents=True, exist_ok=True)
    (state / pi_state.MODELS_FILE).write_text(json.dumps(data), encoding='utf-8')
    record(state, 'j7-1', 'running', live=True, model='hidden/path', job='hidden-job')
    assert pi() == 2
    assert capsys.readouterr().out.splitlines() == [LEGACY_WARNING]
    summary = pi_board.pi_summary(state, NOW)
    assert summary == {'running': [{'run': 'j7-1', 'model': None, 'job': 'j7'}],
                       'doneToday': 0, 'failedToday': 0, 'spend': [],
                       'diagnostic': {'warning': LEGACY_WARNING, 'budgets': []}}
    assert pi_board.pi_line(summary) == 'pi: 1 running, 0 done, 0 failed today. ' + LEGACY_WARNING


@pytest.mark.parametrize('bad', ['mode', 'flag', 'key-clash', 'other-local', 'billing-key', 'billing-plan',
                                 'billing-null', 'duplicate', 'entry', 'other-entry', 'local-cap', 'other-cap',
                                 'local-count', 'duplicate-json', 'nonlocal', 'other-billing',
                                 'local-billing', 'budget-billing', 'missing-checksum', 'empty-key'])
def test_legacy_local_malformed(state, capsys, bad):
    from test_pi_models import COLLISION, LEGACY_LIMITS, LEGACY_WARNING, legacy_local_models, pi
    data = legacy_local_models()
    local = data['local'][COLLISION]
    if bad == 'mode':
        local['mode'] = 'invalid'
    elif bad == 'flag':
        local['privateOk'] = 1
    elif bad in ('key-clash', 'other-local'):
        data['local']['openai_codex' if bad == 'key-clash' else 'google'] = local
    elif bad.startswith('billing-'):
        data['entries'][0]['billing'] = None if bad == 'billing-null' else bad.split('-')[1]
    elif bad == 'duplicate':
        data['entries'][1]['name'] = 'old'
    elif bad in ('entry', 'other-entry'):
        data['entries'][int(bad == 'other-entry')]['atOnce'] = False
    elif bad == 'local-cap':
        data['budgets'][COLLISION]['monthlyUsd'] = 10
    elif bad == 'local-count':
        del data['budgets'][COLLISION]['maxTurns']
    elif bad == 'other-cap':
        data['budgets']['anthropic']['monthlyUsd'] = -1
    elif bad == 'other-billing':
        data['entries'][1]['billing'] = 'plan'
    elif bad == 'local-billing':
        local['billing'] = 'key'
    elif bad == 'budget-billing':
        data['budgets'][COLLISION]['billing'] = 'key'
    elif bad == 'missing-checksum':
        del local['checksum']
    elif bad == 'empty-key':
        local['keyFile'] = ''
    elif bad == 'nonlocal':
        del data['local']
    text = json.dumps(data)
    if bad == 'duplicate-json':
        text = text.replace('"monthlyUsd": 25', '"monthlyUsd": 10, "monthlyUsd": 25')
    state.mkdir(parents=True, exist_ok=True)
    (state / 'models.json').write_text(text, encoding='utf-8')
    assert pi() == 2
    out = capsys.readouterr().out
    assert 'cannot be read' in out and LEGACY_WARNING not in out and not any(line in out for line in LEGACY_LIMITS)
    assert pi_board.pi_summary(state, NOW) is None


def test_board_absent_without_models(tmp_path, state):
    crew(tmp_path)
    record(state, 'j7-1', 'running', live=True)
    assert 'pi:' not in text_board(tmp_path)
    assert board_json(tmp_path)['pi'] is None


def test_board_survives_damaged_state(tmp_path, state):
    crew(tmp_path)
    state.mkdir(parents=True, exist_ok=True)
    (state / 'models.json').write_text('{not json', encoding='utf-8')
    assert 'pi:' not in text_board(tmp_path)
    assert board_json(tmp_path)['pi'] is None


def test_live_run_counts_as_agent(tmp_path, monkeypatch, state):
    merge_board(tmp_path, monkeypatch)
    assert plan(tmp_path).refusals == []
    record(state, 'j7-1', 'running', live=True)  # effects (SID_A) dispatched it
    assert plan(tmp_path).refusals == ['effects has agents running']
    assert pi_board.live_for(SID_A) == 1 and pi_board.live_for(SID_B) == 0
    record(state, 'j7-1', 'done', ended=MINUTE_AGO)  # runner gone: no longer an agent
    assert pi_board.live_for(SID_A) == 0
    assert plan(tmp_path).refusals == []


def test_board_row_agents_include_live_runs(tmp_path, state):
    crew(tmp_path)
    record(state, 'j7-1', 'running', dispatcher=SID_B, live=True)
    ships = next(row for row in board_json(tmp_path)['sessions'] if row['id'] == SID_B)
    assert ships['agents'] == 1


def test_unreviewed_line_for_dispatcher(tmp_path, state):
    crew(tmp_path)
    fill(state)
    assert pi_board.unreviewed_for(SID_A) == ['j8-1']  # j10-1 judged, j9-1 failed, j7-1 live
    assert pi_board.unreviewed_for(SID_B) == []
    assert 'pi: j8-1 done, not reviewed: pi verdict RUN accepted|rejected, then pi land RUN or pi clean RUN.' \
        in text_board(tmp_path).splitlines()


# -- review round 1 (j240 Task 7b) ---------------------------------------------------------------------------------


def many(state, count=200, dispatcher=SID_B):
    models(state)
    for number in range(1, count + 1):
        record(state, f'j{number}-1', 'done', dispatcher=dispatcher, ended=TWO_DAYS_AGO)
        append_ledger(state, {'kind': 'verdict', 'run': f'j{number}-1', 'verdict': 'accepted', 'at': TWO_DAYS_AGO})


def count_reads(monkeypatch):
    """Every record read, by either module's name for pi_state.read_run."""
    calls = []
    real = pi_state.read_run

    def counted(state, run):
        calls.append(run)
        return real(state, run)

    monkeypatch.setattr(pi_state, 'read_run', counted)
    monkeypatch.setattr(pi_board, 'read_run', counted, raising=False)
    return calls


def test_one_read_of_the_runs_per_text_board(tmp_path, monkeypatch, state):
    crew(tmp_path)
    many(state)
    calls = count_reads(monkeypatch)
    text_board(tmp_path)
    assert len(calls) == 200


def test_one_read_of_the_runs_per_board_json(tmp_path, monkeypatch, state):
    crew(tmp_path)
    many(state)
    calls = count_reads(monkeypatch)
    board_json(tmp_path)
    assert len(calls) == 200


def test_one_read_of_the_runs_per_merge_plan(tmp_path, monkeypatch, state):
    merge_board(tmp_path, monkeypatch)
    many(state)
    calls = count_reads(monkeypatch)
    plan(tmp_path)
    assert len(calls) == 200


def unreadable_record(monkeypatch, bad):
    real = pi_state.read_run

    def read(state, run):
        if run == bad:
            raise PermissionError('locked')
        return real(state, run)

    monkeypatch.setattr(pi_state, 'read_run', read)
    monkeypatch.setattr(pi_board, 'read_run', read, raising=False)


def test_one_unreadable_record_is_skipped_on_the_board(tmp_path, monkeypatch, state):
    crew(tmp_path)
    models(state)
    record(state, 'j7-1', 'running', dispatcher=SID_B, live=True)
    record(state, 'j8-1', 'running', dispatcher=SID_B, live=True)
    unreadable_record(monkeypatch, 'j8-1')
    ships = next(row for row in board_json(tmp_path)['sessions'] if row['id'] == SID_B)
    assert ships['agents'] == 1  # j7-1 counted, j8-1 skipped: never the whole count zeroed
    assert 'pi: 1 running (j7-1 haiku)' in text_board(tmp_path)


def test_merge_refuses_when_pi_state_is_unreadable(tmp_path, monkeypatch, state):
    merge_board(tmp_path, monkeypatch)
    record(state, 'j7-1', 'done', dispatcher=SID_B, ended=MINUTE_AGO)
    unreadable_record(monkeypatch, 'j7-1')
    assert plan(tmp_path).refusals == ['effects has agents running', 'SFX has agents running',
                                        'VFX has agents running']  # fails closed, not open


def test_merge_refuses_when_the_state_folder_cannot_be_named(tmp_path, monkeypatch):
    merge_board(tmp_path, monkeypatch)

    def broken(env):
        raise RuntimeError('no home')

    monkeypatch.setattr(pi_board, 'state_dir', broken)
    assert plan(tmp_path).refusals == ['effects has agents running', 'SFX has agents running',
                                       'VFX has agents running']
    assert 'pi:' not in text_board(tmp_path)  # the board display stays soft


def test_board_uses_the_env_it_is_given(tmp_path, state):
    crew(tmp_path)
    other = tmp_path / 'other-pi'
    models(other)
    record(other, 'j7-1', 'running', dispatcher=SID_B, live=True)
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path), 'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100',
           'SINTER_PI_STATE': str(other)}
    caller = sessions.find_caller(tmp_path, env)
    directory = sessions.build_directory(tmp_path, env, NOW, alive, caller=caller)
    files = sessions.load_session_files(caller.root)
    data = sessions.board_data(tmp_path, caller, directory, files, NOW, alive, env=env)
    assert next(row for row in data['sessions'] if row['id'] == SID_B)['agents'] == 1
    assert data['pi']['running'] == [{'run': 'j7-1', 'model': 'haiku', 'job': 'j7'}]
    text = sessions.format_board(tmp_path, caller, directory, files, NOW, alive, env=env)
    assert 'pi: 1 running (j7-1 haiku)' in text


def test_a_run_without_a_model_prints_a_question_mark():
    line = pi_board.pi_line({'running': [{'run': 'j7-1', 'model': None, 'job': 'j7'}], 'doneToday': 0,
                             'failedToday': 0, 'spend': []})
    assert line == 'pi: 1 running (j7-1 ?), 0 done, 0 failed today'


def test_an_unreadable_runs_folder_leaves_the_board_standing(tmp_path, monkeypatch, state):
    crew(tmp_path)
    models(state)

    def denied(folder):
        raise PermissionError('denied')

    monkeypatch.setattr(pi_board, '_run_names', denied, raising=False)
    monkeypatch.setattr(pi_state, 'runs', denied)
    text = text_board(tmp_path)
    assert 'Traceback' not in text and 'guns' in text
    assert board_json(tmp_path)['pi'] == {'running': [], 'doneToday': 0, 'failedToday': 0, 'plan': [],
                                          'spend': [{'provider': 'anthropic', 'usd': 0.0, 'budget': 20.0,
                                                     'workersUsd': 0.0, 'sessionsUsd': 0.0, 'level': 'ok'}]}


def _done_run(state, run, **extra):
    pi_state.write_record(state, run, {'run': run, 'job': run.split('-')[0], 'state': 'done', 'dispatcher': SID_A,
                                       'provider': 'anthropic', 'costUsd': 0.1, **extra})


def test_unreviewed_skips_a_cleaned_run(tmp_path):
    """N3: a done run cleaned without a verdict has nothing left to review."""
    state = tmp_path / 'pi'
    _done_run(state, 'j7-1', cleaned='2026-12-02T00:00:00+00:00')
    _done_run(state, 'j8-1')
    assert pi_board.PiSnapshot(state).unreviewed(SID_A) == ['j8-1']


def test_ledger_unreadable_shows_no_unreviewed_and_no_summary(tmp_path, monkeypatch):
    """M7b.1: a ledger that cannot be read is never read as empty (every done run unreviewed, spend understated)."""
    state = tmp_path / 'pi'
    pi_state.save_models(state, pi_state.Models({}, {}))
    _done_run(state, 'j7-1')

    def locked(state):
        raise PermissionError('locked')
    monkeypatch.setattr(pi_board, 'read_ledger', locked)
    snapshot = pi_board.PiSnapshot(state)
    assert snapshot.unreviewed(SID_A) == [] and snapshot.summary(NOW) is None


# -- the GPU and the local model server (j272 Task 8) ----------------------------------------------------------------


def lines_of(state, session=SID_A, root=None):
    models(state)  # idempotent: written before a test's snapshot of the files
    return pi_board.pi_snapshot(state=state).board_lines(session, NOW, root)


def files_under(state):
    """Every file beside the state folder; the spend level file is left out: the board refreshes it (j402 D2), the
    GPU and server records stay read only."""
    return {path: path.read_bytes() for path in state.parent.rglob('*')
            if path.is_file() and path.name != core.SPEND_LEVEL_FILE}


def short_name(root):
    return Path(gpu.root_key(root)).name  # Windows folds case: the text shows the stored spelling


def test_board_gpu_line_free(tmp_path, state):
    crew(tmp_path)
    assert lines_of(state)[1] == 'GPU: free'
    assert 'GPU: free' in text_board(tmp_path)
    assert not gpu.gpu_path({}).exists()  # a read never creates the record


def test_board_gpu_line_holder_and_waiters(tmp_path, state):
    alpha, beta = project(tmp_path, 'alpha'), project(tmp_path, 'beta')
    assert gpu.take({}, 'engine', alpha, SID_A, 'j7', 'engine step', NOW, [], [], lambda root, job: True, None)[0]
    waiter = gpu.Waiter(gpu.root_key(beta), SID_B, 'j9', 'local')
    assert not gpu.take({}, 'local', beta, SID_B, 'j9', 'local step', NOW, [], [], lambda root, job: True, waiter)[0]
    models(state)
    before = files_under(state)
    line = lines_of(state)[1]
    assert line == (f'GPU: engine, {SID_A[:8]} j7 ({short_name(alpha)}); waiting: '
                    f'{SID_B[:8]} j9 ({short_name(beta)}) for local')
    assert files_under(state) == before  # the board only reads: nothing written, no lock file made


def test_board_local_server_line(tmp_path, state):
    own = os.getpid()
    servers = local_root({}) / 'servers'
    servers.mkdir(parents=True)
    (servers / 'sinter-local.json').write_text(json.dumps({
        'pid': own, 'start': process_creation_time(own), 'view': pid_view(), 'startedBy': 'hand',
        'leases': [{'root': 'x', 'job': 'j7', 'run': '', 'keepUp': True, 'session': SID_A, 'sessionPid': None}]}),
        encoding='utf-8')
    models(state)
    before = files_under(state)
    assert lines_of(state)[2] == f'Local model: sinter-local up, started by hand, kept up by {SID_A[:8]} j7'
    assert files_under(state) == before


def test_board_shows_stale_notes_once(tmp_path, state):
    alpha = project(tmp_path, 'alpha')
    note = {'kind': 'engine', 'root': gpu.root_key(alpha), 'session': SID_A, 'job': 'j7', 'what': 'engine step',
            'since': '2026-10-06T17:00:00Z', 'at': '2026-10-06T19:30:00Z'}
    gpu.gpu_path({}).write_text(json.dumps({'holders': [], 'stale': [note, note]}), encoding='utf-8')
    lines = lines_of(state)
    expected = gpu.STALE_NOTE.format(kind='engine', holder=f'{SID_A[:8]} j7 ({short_name(alpha)})',
                                     since='2026-10-06T17:00:00Z')
    assert lines[1] == 'GPU: free' and lines.count(expected) == 1  # once, whatever the repeats and lines
    assert gpu.gpu_lines({}, NOW) == lines[1:2] + [expected]  # the same text sessions.py gpu prints


def test_board_gpu_record_unreachable_is_one_short_line(tmp_path, state):
    gpu.gpu_path({}).write_text('{not json', encoding='utf-8')
    lines = lines_of(state)
    assert lines[1] == gpu.BOARD_UNREACHABLE and len(lines) == 2 and 'Traceback' not in ' '.join(lines)


def freed_record(*entries):
    """gpu.json holding freed waiters: (project root, session, job, at)."""
    freed = [{'root': gpu.root_key(root), 'session': session, 'job': job, 'kind': 'local', 'at': at}
             for root, session, job, at in entries]
    gpu.gpu_path({}).write_text(json.dumps({'holders': [], 'freed': freed}), encoding='utf-8')


def test_board_shows_freed_waiter_of_this_project_with_send_line(tmp_path, state):
    """R2: a waiter a release freed shows on the board; one of the board's own project asks for one line."""
    alpha = project(tmp_path, 'alpha')
    freed_record((alpha, SID_B, 'j9', gpu._stamp(NOW)))
    models(state)
    before = files_under(state)
    lines = lines_of(state, root=alpha)
    assert lines[2] == f'GPU free: {SID_B[:8]} j9 ({short_name(alpha)}) waits - send it one line'
    assert files_under(state) == before  # read only: gpu.json untouched, no lock file


def test_board_shows_freed_waiter_of_another_project_without_send_line(tmp_path, state):
    alpha, beta = project(tmp_path, 'alpha'), project(tmp_path, 'beta')
    freed_record((beta, SID_B, 'j9', gpu._stamp(NOW)))
    lines = lines_of(state, root=alpha)
    assert lines[2] == f'GPU free: {SID_B[:8]} j9 ({short_name(beta)}) waits'


def test_board_freed_lines_follow_gpu_line_and_precede_servers(tmp_path, state):
    alpha = project(tmp_path, 'alpha')
    freed_record((alpha, SID_B, 'j9', gpu._stamp(NOW)))
    own = os.getpid()
    servers = local_root({}) / 'servers'
    servers.mkdir(parents=True)
    (servers / 'sinter-local.json').write_text(json.dumps({
        'pid': own, 'start': process_creation_time(own), 'view': pid_view(), 'startedBy': 'hand',
        'leases': [{'root': 'x', 'job': 'j7', 'run': '', 'keepUp': True, 'session': SID_A, 'sessionPid': None}]}),
        encoding='utf-8')
    lines = lines_of(state, root=alpha)
    assert lines[1] == 'GPU: local, server sinter-local, started by hand'  # final review M2: never `GPU: free` here
    assert lines[2].startswith('GPU free: ') and lines[3].startswith('Local model: ')


def test_board_no_freed_waiter_adds_no_line(tmp_path, state):
    alpha = project(tmp_path, 'alpha')
    freed_record()
    assert lines_of(state, root=alpha) == lines_of(state)[:2] and len(lines_of(state, root=alpha)) == 2


def test_board_ignores_freed_waiter_past_keep_hours(tmp_path, state):
    alpha = project(tmp_path, 'alpha')
    old = gpu._stamp(NOW - timedelta(hours=gpu.KEEP_HOURS + 1))
    freed_record((alpha, SID_B, 'j9', old))
    assert not any(line.startswith('GPU free') for line in lines_of(state, root=alpha))


def test_board_text_shows_freed_waiter(tmp_path, state):
    crew(tmp_path)
    freed_record((tmp_path, SID_B, 'j9', gpu._stamp(NOW)))
    models(state)
    assert f'GPU free: {SID_B[:8]} j9 ({short_name(tmp_path)}) waits' in text_board(tmp_path)  # the whole board path


def test_board_local_model_lines_unreadable_say_so(tmp_path, state, monkeypatch):
    """Ledger T8-M2: the server lines failing leave one short line, never a silence that reads as no server."""
    import sessions_pi_server

    def broken(env, now):
        raise OSError('a scanner holds it')

    monkeypatch.setattr(sessions_pi_server, 'status_lines', broken)
    assert lines_of(state)[-1] == 'Local model: record unreadable.'


def _session_spend(state, row, spent):
    """A Pi session's state file with `spent` ({provider: USD}) booked in NOW's month."""
    path = core.state_file(state, row)
    path.parent.mkdir(parents=True, exist_ok=True)
    month = NOW.astimezone().strftime(core.COST_MONTH_FORMAT)
    path.write_text(json.dumps({core.KEY_COST: {core.COST_BY_MONTH_PROVIDER: {month: spent}}}), encoding='utf-8')


def _plan_state(state):
    entry = ModelEntry('p', 'openai/a', 'off', (), 1, (), '', 'plan')
    save_models(state, Models({'p': entry}, {'openai': Budget(None, None, 20, 10, 3, 1)}))
    path = core.state_file(state, 'pi-abc')
    path.parent.mkdir(parents=True, exist_ok=True)
    bucket = {'input': 1200, 'output': 30, 'cacheWrite': 4, 'cacheRead': 5600, 'cost': 8.0}
    path.write_text(json.dumps({'cost': {'planByProvider': {'openai': {'2026-10-06T20': bucket}}}}), encoding='utf-8')
    for kind in ('start', 'end'):
        append_ledger(state, {'kind': kind, 'run': 'j1-1', 'provider': 'openai', 'billing': 'plan',
                              'costUsd': 5, 'at': MINUTE_AGO})


def test_summary_plan_list_shape(state):
    _plan_state(state)
    assert plans.mark_plan_out(state, 'openai', None, NOW)
    summary = pi_board.pi_summary(state, NOW)
    assert summary['plan'] == [{'provider': 'openai', 'tokens5h': 1234, 'tokens7d': 1234,
                                'cacheRead5h': 5600, 'cacheRead7d': 5600, 'workerRuns7d': 1,
                                'out': {'since': '2026-10-06T20:00:00Z', 'until': None}}]
    assert summary['spend'] == []


def test_summary_plan_without_worker_models(state):
    path = core.state_file(state, 'pi-abc')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'cost': {'planByProvider': {
        'openai': {'2026-10-06T20': {'cacheRead': 1000}}}}}), encoding='utf-8')
    assert plans.mark_plan_out(state, 'openai-codex', None, NOW)
    summary = pi_board.pi_summary(state, NOW)
    assert [item['provider'] for item in summary['plan']] == ['openai', 'openai-codex']
    assert summary['plan'][0]['cacheRead5h'] == 1000
    assert summary['plan'][1]['out']['until'] is None
    assert summary['spend'] == [] and not (state / core.SPEND_LEVEL_FILE).exists()


def test_summary_plan_unknown_does_not_create_uncapped_key_row(state):
    _plan_state(state)
    _session_spend(state, 'pi-key', {'unknown': 2.5})
    summary = pi_board.pi_summary(state, NOW)
    assert [(row['provider'], row['usd']) for row in summary['spend']] == [('unknown', 2.5)]
    saved = pi_state.load_models(state)
    save_models(state, Models(saved.entries, {'openai': Budget(10, None, 20, 10, 3, 1)}))
    summary = pi_board.pi_summary(state, NOW)
    assert [(row['provider'], row['usd']) for row in summary['spend']] == [('openai', 2.5), ('unknown', 2.5)]
    assert summary['plan'][0]['workerRuns7d'] == 1


def test_summary_plan_historical_key_spend(state):
    """A plan run can outlast its model list. Keep the provider's real key dollars visible once."""
    append_ledger(state, {'kind': 'start', 'provider': 'openai', 'run': 'j1-1', 'billing': 'plan', 'at': MINUTE_AGO})
    append_ledger(state, {'kind': 'end', 'provider': 'openai', 'run': 'j1-1', 'billing': 'plan',
                          'costUsd': 5, 'at': MINUTE_AGO})
    for _ in range(2):
        append_ledger(state, {'kind': 'end', 'provider': 'openai', 'run': 'j2-1', 'costUsd': 2, 'at': MINUTE_AGO})
    append_ledger(state, {'kind': 'end', 'provider': 'unknown-vendor', 'run': 'j3-1', 'costUsd': 8, 'at': MINUTE_AGO})
    summary = pi_board.pi_summary(state, NOW)
    assert summary['spend'] == [{'provider': 'openai', 'usd': 2, 'workersUsd': 2, 'sessionsUsd': 0,
                                 'budget': None, 'level': 'none'}]
    assert summary['plan'][0]['workerRuns7d'] == 1
    assert 'openai $2.00' in pi_board.pi_line(summary)


def test_summary_no_plan_dollar_row(state):
    _plan_state(state)
    _session_spend(state, 'pi-key', {'openai': 1.25, 'unknown': 0.25})
    append_ledger(state, {'kind': 'end', 'run': 'j2-1', 'provider': 'openai', 'costUsd': 2, 'at': MINUTE_AGO})
    summary = pi_board.pi_summary(state, NOW)
    assert [item['provider'] for item in summary['spend']] == ['openai', 'unknown']
    assert summary['spend'][0]['usd'] == 3.5
    assert summary['plan'][0]['tokens7d'] == 1234


def test_pi_line_plan_part(state):
    _plan_state(state)
    assert plans.mark_plan_out(state, 'openai', NOW + timedelta(hours=2), NOW)
    text = pi_board.pi_line(pi_board.pi_summary(state, NOW))
    assert text.endswith('ChatGPT plan (openai): 1,234 tokens 5 h, 1,234 7 d (+ 5,600 / 5,600 cache reads), '
                         '1 runs 7 d, out until 2026-10-06 22:00:00 UTC')
    assert '$' not in text and 'USD' not in text


def test_board_summary_spend_fields(state):
    """D5: one total per provider (workers + sessions, `unknown` counted toward each), its parts and level; a provider
    only a session used shows too; `unknown` its own item, never capped. The level file is refreshed."""
    fill(state)
    _session_spend(state, 'pi-' + 'a' * 8, {'anthropic': 3.0, 'openai': 0.5, 'unknown': 0.25})
    spend = pi_board.pi_summary(state, NOW)['spend']
    assert spend == [
        {'provider': 'anthropic', 'usd': 5.0, 'budget': 20.0, 'workersUsd': 1.75, 'sessionsUsd': 3.25, 'level': 'ok'},
        {'provider': 'openai', 'usd': 0.75, 'budget': None, 'workersUsd': 0.0, 'sessionsUsd': 0.75, 'level': 'none'},
        {'provider': 'unknown', 'usd': 0.25, 'budget': None, 'workersUsd': 0.0, 'sessionsUsd': 0.25,
         'level': 'none'}]
    levels = json.loads((state / core.SPEND_LEVEL_FILE).read_text(encoding='utf-8'))
    assert levels['providers']['anthropic']['workersUsd'] == 1.75


def test_board_keeps_every_capped_provider_in_the_level_file(state):
    """T5-m2: the board, refresh_levels' one `spends=` caller, passes every capped provider: one no entry or session
    uses keeps its line in the level file."""
    fill(state)
    models = pi_state.load_models(state)
    save_models(state, Models(models.entries, {**models.budgets, 'google': Budget(50.0, None, None, None, None, 1)},
                              models.local))
    pi_board.pi_summary(state, NOW)
    levels = json.loads((state / core.SPEND_LEVEL_FILE).read_text(encoding='utf-8'))['providers']
    assert sorted(levels) == ['anthropic', 'google'] and levels['google']['capUsd'] == 50.0


def test_board_text_shows_level_at_warn():
    def line(usd, budget, level):
        return pi_board.pi_line({'running': [], 'doneToday': 0, 'failedToday': 0, 'spend': [
            {'provider': 'anthropic', 'usd': usd, 'budget': budget, 'level': level}]})

    assert line(100.0, 200.0, 'ok').endswith('; anthropic $100.00 of $200.00')
    assert line(160.0, 200.0, 'warn').endswith('; anthropic $160.00 of $200.00 (warn)')
    assert line(185.0, 200.0, 'wind-down').endswith('; anthropic $185.00 of $200.00 (wind-down)')
    assert line(200.0, 200.0, 'spent').endswith('; anthropic $200.00 of $200.00 (spent)')
    assert line(5.0, None, 'none').endswith('; anthropic $5.00')


def test_board_summary_survives_refresh_failure(state, monkeypatch):
    fill(state)
    expected = pi_board.pi_summary(state, NOW)

    def broken(*_):
        raise RuntimeError('level file')

    monkeypatch.setattr(pi_board, 'refresh_levels', broken)
    assert pi_board.pi_summary(state, NOW) == expected
