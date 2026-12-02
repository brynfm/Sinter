"""Pi runs on the board and in agent counts (j240 Task 7b, spec D2 ownership, D7 board): the `pi` line, the board JSON's
`pi` key, a live run as an agent of its dispatcher (merge refuses it), the dispatcher's unreviewed runs. Temp state
only: CIDE_PI_STATE is the conftest's temp folder."""
import os
from datetime import timedelta
from pathlib import Path

import pytest

import sessions
import sessions_pi_board as pi_board
import sessions_pi_state as pi_state
from helpers import NOW, SID_A, SID_B, alive, crew
from sessions_base import process_creation_time
from sessions_pi_state import Budget, ModelEntry, Models, append_ledger, save_models, write_record
from test_board_json import board_json
from test_merge_plan import board as merge_board
from test_merge_plan import plan

MINUTE_AGO = (NOW - timedelta(minutes=1)).isoformat(timespec='seconds')
TWO_DAYS_AGO = (NOW - timedelta(days=2)).isoformat(timespec='seconds')


@pytest.fixture
def state():
    return Path(os.environ['CIDE_PI_STATE'])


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
                       'spend': [{'provider': 'anthropic', 'usd': 1.75, 'budget': 20.0}]}
    assert pi_board.pi_line(summary) == 'pi: 1 running (j7-1 haiku), 1 done, 1 failed today; anthropic $1.75 of $20.00'
    assert 'pi: 1 running (j7-1 haiku), 1 done, 1 failed today; anthropic $1.75 of $20.00' in text_board(tmp_path)
    assert board_json(tmp_path)['pi'] == summary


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
