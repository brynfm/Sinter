"""j291: a session parked on its own background work (Bash/PowerShell run_in_background, a background agent, a Monitor)
is working: busy on the board (so the mod's stall filter sends no Carry on), holding its place at once, never
closeable. Signal: Claude Code's Stop hook input `background_tasks` (2.1.332: taskRegistry entries running or pending
and backgrounded), saved by `sessions.py background --hook`; trusted only for the idle period that Stop began, and at
most BACKGROUND_BUSY_MINUTES. Black box: board JSON and advance only, so the store layout stays the builder's call."""
import io
import json
import os
import shutil
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

import sessions
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, crew, me,
                     project, put_file, write_record)
from test_board_json import board_json, session
from test_plan_advance import advance, plan, role, send, setting, status

NOW_MS = 1791316800000  # NOW in ms
SHELL = {'id': 'b1', 'type': 'shell', 'status': 'running', 'description': 'full test tier',
         'command': 'python -m pytest tests'}
AGENT = {'id': 'a9', 'type': 'subagent', 'status': 'running', 'description': 'task review',
         'agent_type': 'lean-worker'}


def idle_ships(root, minutes=40):
    """ships (101): its turn ended `minutes` ago (Claude Code's record says idle since then)."""
    write_record(root, 101, SID_B, statusUpdatedAt=NOW_MS - minutes * 60_000)


def stop_hook(root, monkeypatch, tasks, at, event='Stop'):
    """ships's Stop hook as Claude Code feeds it. The hook env holds no session id: the command reads stdin's."""
    hook = {'session_id': SID_B, 'transcript_path': '', 'cwd': str(project(root)), 'hook_event_name': event,
            'stop_hook_active': False, 'background_tasks': tasks, 'session_crons': []}
    if event == 'SubagentStop':
        hook.update(agent_id='a1', agent_type='general-purpose', agent_transcript_path='')
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(json.dumps(hook).encode('utf-8'))))
    return sessions.main(['background', '--hook'], {'CLAUDE_CONFIG_DIR': str(root)}, at)


def scene(root, minutes=40):
    """guns (100), ships (101), terrain (102) the coordinator; ships idle `minutes`, nothing queued."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102)
    idle_ships(root, minutes)


def ships(root):
    return session(board_json(root, sid=SID_C, pid=102), 'ships')


# -- control: today's reading, passes before and after the fix -----------------------------------------------------

def test_control_idle_with_nothing_saved_reads_idle(tmp_path):
    scene(tmp_path)
    row = ships(tmp_path)
    assert (row['isBusy'], row['idleMinutes']) == (False, 40)


def test_control_advance_gives_an_idle_sessions_place_away(tmp_path, capsys):
    setting(tmp_path, at_once=1)
    idle_ships(tmp_path)
    plan(tmp_path, 'add', 'guns', 2, 'j1, j2')
    assert advance(tmp_path, capsys) == [send('guns', 'j1, j2')]


# -- the bug: red until `background --hook` and its readers exist ----------------------------------------------------

def test_a_session_parked_on_its_background_run_is_busy_on_the_board(tmp_path, monkeypatch, capsys):
    scene(tmp_path)
    assert stop_hook(tmp_path, monkeypatch, [SHELL], NOW - timedelta(minutes=40)) == 0
    assert capsys.readouterr().out == ''  # a Stop hook's stdout is read by Claude Code: say nothing
    row = ships(tmp_path)
    assert (row['isBusy'], row['idleMinutes'], row['canClose']) == (True, None, False)


def test_a_background_agent_counts_too(tmp_path, monkeypatch):
    scene(tmp_path)
    stop_hook(tmp_path, monkeypatch, [AGENT], NOW - timedelta(minutes=40))
    assert ships(tmp_path)['isBusy'] is True


def test_advance_keeps_the_place_of_a_session_parked_on_its_background_run(tmp_path, capsys, monkeypatch):
    setting(tmp_path, at_once=1)
    idle_ships(tmp_path)
    plan(tmp_path, 'add', 'guns', 2, 'j1, j2')
    stop_hook(tmp_path, monkeypatch, [SHELL], NOW - timedelta(minutes=40))
    assert advance(tmp_path, capsys) == ['Nothing to advance.']


# -- the bounds: a stale list never holds a session busy -------------------------------------------------------------

def test_the_run_ended_and_its_notification_turn_saved_none_idle_again(tmp_path, monkeypatch):
    scene(tmp_path)
    stop_hook(tmp_path, monkeypatch, [SHELL], NOW - timedelta(minutes=90))
    stop_hook(tmp_path, monkeypatch, [], NOW - timedelta(minutes=40))
    assert ships(tmp_path)['isBusy'] is False


def test_a_list_from_an_earlier_idle_period_is_not_trusted(tmp_path, monkeypatch):
    # a later turn ended with no Stop hook (Esc, an API error): the saved list describes an older idle period
    scene(tmp_path)
    assert stop_hook(tmp_path, monkeypatch, [SHELL], NOW - timedelta(minutes=90)) == 0
    assert ships(tmp_path)['isBusy'] is False


def test_a_run_past_the_bound_no_longer_holds_the_session_busy(tmp_path, monkeypatch):
    from sessions_base import BACKGROUND_BUSY_MINUTES
    idle = BACKGROUND_BUSY_MINUTES + 5
    scene(tmp_path, minutes=idle)
    assert stop_hook(tmp_path, monkeypatch, [SHELL], NOW - timedelta(minutes=idle)) == 0
    row = ships(tmp_path)
    assert (row['isBusy'], row['idleMinutes']) == (False, idle)


def test_a_subagent_stop_saves_nothing(tmp_path, monkeypatch):
    scene(tmp_path)
    assert stop_hook(tmp_path, monkeypatch, [SHELL], NOW - timedelta(minutes=40), event='SubagentStop') == 0
    assert ships(tmp_path)['isBusy'] is False


@pytest.mark.parametrize('text', ['{not json', '[]', '', json.dumps({'session_id': '../x', 'hook_event_name': 'Stop'})])
def test_a_damaged_hook_input_saves_nothing_and_exits_zero(tmp_path, monkeypatch, text):
    scene(tmp_path)
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(text.encode('utf-8'))))
    assert sessions.main(['background', '--hook'], {'CLAUDE_CONFIG_DIR': str(tmp_path)}, NOW) == 0
    assert ships(tmp_path)['isBusy'] is False


# -- the hook in every setup (CLAUDE.md: mod first, never mod only) -------------------------------------------------

def test_shared_settings_run_the_hook_on_every_stop_each_stop_hook_inside_the_slack():
    from sessions_base import STOP_SLACK_SECONDS
    shared = json.loads((Path(__file__).resolve().parents[3] / 'settings' / 'shared.json').read_text(encoding='utf-8'))
    stops = [hook for group in shared['hooks']['Stop'] for hook in group['hooks']]
    assert any(hook['command'] == '{python} "{claude}/skills/sessions/sessions.py" background --hook' for hook in stops)
    assert all(hook['timeout'] < STOP_SLACK_SECONDS for hook in stops)  # a save lands inside the tie's slack


# -- review fixes: the project by the record, the file gone when none run, the guards ---------------------------------

def hook_at(root, monkeypatch, cwd, tasks, at, session=SID_B):
    hook = {'session_id': session, 'transcript_path': '', 'cwd': str(cwd), 'hook_event_name': 'Stop',
            'stop_hook_active': False, 'background_tasks': tasks, 'session_crons': []}
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(json.dumps(hook).encode('utf-8'))))
    return sessions.main(['background', '--hook'], {'CLAUDE_CONFIG_DIR': str(root)}, at)


def saved_file(root, session=SID_B):
    return project(root) / '.claude' / 'session-roles' / 'background' / f'{session}.json'


def test_a_session_cd_into_an_inner_repository_still_saves_under_its_board_project(tmp_path, monkeypatch):
    # review I1: the hook's cwd drifts with `cd`; the board reads the record's start folder
    scene(tmp_path)
    inner = project(tmp_path) / 'inner'
    (inner / '.git').mkdir(parents=True)
    assert hook_at(tmp_path, monkeypatch, inner, [SHELL], NOW - timedelta(minutes=40)) == 0
    assert ships(tmp_path)['isBusy'] is True


def test_a_stop_with_nothing_running_and_nothing_ended_removes_the_saved_file(tmp_path, monkeypatch):
    # review m3: no file per conversation kept forever; a missing file reads as none running. j475: a task that just
    # ended keeps the file BACKGROUND_ENDED_MINUTES (its board line); the next Stop past that removes it.
    from sessions_base import BACKGROUND_ENDED_MINUTES
    scene(tmp_path)
    stop_hook(tmp_path, monkeypatch, [SHELL], NOW - timedelta(minutes=90))
    assert saved_file(tmp_path).is_file()
    stop_hook(tmp_path, monkeypatch, [], NOW - timedelta(minutes=60))
    assert saved_file(tmp_path).is_file() and ships(tmp_path)['isBusy'] is False
    stop_hook(tmp_path, monkeypatch, [], NOW - timedelta(minutes=60 - BACKGROUND_ENDED_MINUTES))
    assert not saved_file(tmp_path).exists()


def test_a_bad_session_id_with_a_real_folder_and_list_writes_nothing(tmp_path, monkeypatch):
    scene(tmp_path)
    assert hook_at(tmp_path, monkeypatch, project(tmp_path), [SHELL], NOW, session='../x') == 0
    assert not (project(tmp_path) / '.claude' / 'session-roles' / 'background').exists()


def test_a_project_not_set_up_gets_no_file(tmp_path, monkeypatch):
    scene(tmp_path)
    loose = project(tmp_path, name='Loose', set_up=False)
    assert hook_at(tmp_path, monkeypatch, loose, [SHELL], NOW, session=SID_D) == 0
    assert not (loose / '.claude').exists()


@pytest.mark.parametrize('seconds, busy', [(30, True), (90, False)])
def test_a_stop_saved_just_before_the_idle_flip_counts_inside_the_slack(tmp_path, monkeypatch, seconds, busy):
    scene(tmp_path)
    stop_hook(tmp_path, monkeypatch, [SHELL], NOW - timedelta(minutes=40, seconds=seconds))
    assert ships(tmp_path)['isBusy'] is busy


# -- review m4: the two place-deciding readers, each red without its line ---------------------------------------------

def test_a_cleared_session_idle_on_its_background_run_is_not_flagged_as_holding_a_place(tmp_path, monkeypatch):
    from test_board import holding_setting, holds_place
    holding_setting(tmp_path, idle_since=NOW_MS - 40 * 60_000)  # guns cleared, idle 40 min, ships waits
    assert holds_place(tmp_path) is True  # control: idle past HOLD_IDLE_MINUTES with nothing running
    assert hook_at(tmp_path, monkeypatch, project(tmp_path), [SHELL], NOW - timedelta(minutes=40), session=SID_A) == 0
    assert not holds_place(tmp_path)


def test_a_session_released_this_run_while_its_background_run_works_keeps_its_place(tmp_path, capsys, monkeypatch):
    # its Done turn has ended; the run it left still works: the place stays held (as j395's agents)
    from test_plan_advance import close, states
    setting(tmp_path, at_once=1)
    plan(tmp_path, 'add', 'guns', 3, 'j1')
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    advance(tmp_path, capsys)
    write_record(tmp_path, 100, SID_A, statusUpdatedAt=NOW_MS - 5 * 60_000)
    assert hook_at(tmp_path, monkeypatch, project(tmp_path), [SHELL], NOW - timedelta(minutes=5), session=SID_A) == 0
    close(tmp_path, 1)
    assert advance(tmp_path, capsys)[0] == 'Released guns: j1 done.'
    assert states(tmp_path) == [('p1', 'done'), ('p2', 'pending')]


# -- review m6: the readers that prompt action on an idle session read a background run as working ---------------------

def test_a_session_on_its_background_run_has_no_finished_looking_job(tmp_path, capsys, monkeypatch):
    from test_jobs_stale import at, idle, repo, ships_job, stale
    crew(tmp_path)
    repo(tmp_path, monkeypatch)
    ships_job(tmp_path, 'build', at(18, 30))
    minutes = sessions.CLOSE_IDLE_MINUTES + 5
    idle(tmp_path, minutes)
    assert stale(tmp_path, capsys) == [f'j1 open, last commit none, idle {minutes}m (ships)']  # control
    hook_at(tmp_path, monkeypatch, project(tmp_path), [SHELL], NOW - timedelta(minutes=minutes))
    assert stale(tmp_path, capsys) == ['No job looks finished.']


def test_a_session_on_its_background_run_is_not_told_to_take_up_its_open_requests(tmp_path, monkeypatch):
    from helpers import listing, put_file, request
    crew(tmp_path)
    idle_ships(tmp_path, 10)
    put_file(tmp_path, SID_B, 'Craft.', backlog=[request(SID_A, 'guns')])
    nudge = 'ships is idle with 1 open'
    assert nudge in listing(tmp_path)  # control
    hook_at(tmp_path, monkeypatch, project(tmp_path), [SHELL], NOW - timedelta(minutes=10))
    assert nudge not in listing(tmp_path)


def test_a_session_on_its_background_run_has_not_finished_unseen(tmp_path, monkeypatch):
    from test_finished_unseen import IDLE_AT, guns_unseen, scene as unseen_scene, seen_file
    unseen_scene(tmp_path)
    seen_file(tmp_path, {SID_A: IDLE_AT - timedelta(minutes=5)})
    assert guns_unseen(tmp_path) is True  # control
    hook_at(tmp_path, monkeypatch, project(tmp_path), [SHELL], IDLE_AT, session=SID_A)
    assert guns_unseen(tmp_path) is False


def test_a_file_a_reader_holds_is_not_trusted_after_the_next_stop(tmp_path, monkeypatch):
    # re-review R-m1: on Windows a reader holding the file makes unlink fail; the idle-spell tie already drops it
    scene(tmp_path)
    stop_hook(tmp_path, monkeypatch, [SHELL], NOW - timedelta(minutes=90))
    unlink = Path.unlink

    def held(self, *args, **kwargs):
        if self.name == saved_file(tmp_path).name:
            raise PermissionError('a reader holds it')
        return unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', held)
    stop_hook(tmp_path, monkeypatch, [], NOW - timedelta(minutes=40))
    monkeypatch.setattr(Path, 'unlink', unlink)
    assert ships(tmp_path)['isBusy'] is False


def test_the_fast_path_stays_silent_when_its_part_cannot_load(tmp_path):
    # re-review R-m2: a half-updated kit (sessions.py without sessions_background.py) never fails a turn end
    kit = tmp_path / 'kit'
    kit.mkdir()
    shutil.copy(Path(sessions.__file__), kit / 'sessions.py')
    done = subprocess.run([sys.executable, '-I', str(kit / 'sessions.py'), 'background', '--hook'], input=b'{}',
                          capture_output=True, cwd=tmp_path, timeout=60,
                          env=dict(os.environ, CLAUDE_CONFIG_DIR=str(tmp_path / 'config')))
    assert (done.returncode, done.stdout, done.stderr) == (0, b'', b'')


# -- j791 T3: a job run alone frees the place, never earns new work (plan Review focus P3 forms) ----------------------

JOB_RUN = {'id': 'b2', 'type': 'shell', 'status': 'running', 'description': 'job run',
           'command': 'cd X && python .../testing.py run --since B --job j1 --queue > out.txt 2>&1'}
MONITOR = {'id': 'm3', 'type': 'monitor', 'status': 'running', 'description': 'watch the log',
           'command': 'tail -f x.log'}
GRANTED = '2026-10-06T19:00:00Z'


def job_run(command):
    return dict(JOB_RUN, command=command)


def job_run_scene(root, monkeypatch, tasks, grant_left=False, minutes=40):
    """One place; ships idle `minutes` on `tasks`, its grant spent (or not: `grant_left`), p1 ships j3 pending."""
    setting(root, at_once=1)
    idle_ships(root, minutes)
    sessions.write_coordinator(project(root), {**role(root).data, 'grants': {SID_B: {
        'name': 'ships', 'count': 1, 'tasks': 'hull spec', 'granted': GRANTED, 'pid': 101,
        'procStart': str(START + 101)}}}, GRANTED)
    starts = [] if grant_left else [{'day': role(root).day.id, 'task': 'hull spec', 'at': '2026-10-06T19:05:00Z',
                                     'by': 'grant', 'grant': GRANTED}]
    put_file(root, SID_B, 'Craft.', status=status('hull'), starts=starts)
    plan(root, 'add', 'ships', 1, 'j3')
    assert stop_hook(root, monkeypatch, tasks, NOW - timedelta(minutes=minutes)) == 0


def coordinator_view(root):
    return session(board_json(root, sid=SID_C, pid=102), 'ships')


def board_text(root):
    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, alive, caller=caller)
    return sessions.format_board(root, caller, directory, sessions.load_session_files(caller.root), NOW, alive)


@pytest.mark.parametrize('command', [  # the job-run forms the testing rule gives a session (plan T5)
    'cd /work/tree && python /home/me/.claude/skills/testing/testing.py run --since abc123 --job j1 --queue'
    ' > /work/run.txt 2>&1',
    'cd /work/tree && python /home/me/.claude/skills/testing/testing.py run --failed --queue > /work/run.txt 2>&1',
], ids=['since', 'failed'])
def test_a_session_idle_on_its_job_run_alone_frees_its_place_but_gets_no_new_work(tmp_path, monkeypatch, capsys,
                                                                                   command):
    job_run_scene(tmp_path, monkeypatch, [job_run(command)])
    row = coordinator_view(tmp_path)
    assert (row['countsAsWorking'], row['place'], row['notReady'], row['isBusy']) == (False, None, 'busy', True)
    assert 'testing in the background' in board_text(tmp_path)
    out = advance(tmp_path, capsys, as_json=True)
    assert out['sends'] == []
    assert '1 place free; ready: guns; p1 ships: testing in the background' in [need['text'] for need in out['needs']]


def test_hand_grant_to_a_session_on_its_job_run_is_refused_taking_back_is_not(tmp_path, monkeypatch, capsys):
    job_run_scene(tmp_path, monkeypatch, [JOB_RUN])
    with pytest.raises(sessions.Refusal, match='testing in the background'):
        sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'ships', 1, 'j3', state_of=alive)
    assert sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'ships', 0, None, state_of=alive) == 0


def test_clearance_left_still_holds_its_place_cleared(tmp_path, monkeypatch):
    job_run_scene(tmp_path, monkeypatch, [JOB_RUN], grant_left=True)
    row = coordinator_view(tmp_path)
    assert (row['countsAsWorking'], row['place']) == (True, 'cleared')
    assert 'place free' not in board_text(tmp_path)  # the label never contradicts the day line's holders


@pytest.mark.parametrize('tasks', [
    [JOB_RUN, MONITOR],  # any other task holds
    [dict(MONITOR, command=JOB_RUN['command'])],  # a job run's command, not a shell: holds
    [JOB_RUN, AGENT],  # `running` 2, one shown: a hidden subagent holds
    [job_run('python .../testing.py run --since B | tail -5')],
    [job_run('python -m pytest tests')],
    [job_run('python .../testing.py run --full > out.txt 2>&1')],
    [job_run('python .../testing.py behind')],
    [job_run('python .../testing.py run --since "`date`"')],  # review F1: a substitution inside quotes
    [job_run('python .../testing.py run --since B \\"; date; \\"')],  # review F1: bash splits at `;`
], ids=['monitor', 'monitor-job-command', 'subagent', 'pipe', 'pytest', 'full', 'behind', 'backtick-in-quotes',
        'escaped-quote'])
def test_anything_beside_or_instead_of_a_job_run_holds_the_place_as_today(tmp_path, monkeypatch, capsys, tasks):
    job_run_scene(tmp_path, monkeypatch, tasks)
    row = coordinator_view(tmp_path)
    assert (row['countsAsWorking'], row['place']) == (True, 'busy')
    assert 'testing in the background' not in json.dumps(advance(tmp_path, capsys, as_json=True))


def test_a_job_run_save_past_the_bound_neither_holds_nor_blocks(tmp_path, monkeypatch, capsys):
    from sessions_base import BACKGROUND_BUSY_MINUTES
    setting(tmp_path, at_once=1)
    idle_ships(tmp_path, BACKGROUND_BUSY_MINUTES + 5)
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    stop_hook(tmp_path, monkeypatch, [JOB_RUN], NOW - timedelta(minutes=BACKGROUND_BUSY_MINUTES + 5))
    assert coordinator_view(tmp_path)['countsAsWorking'] is False
    assert advance(tmp_path, capsys) == [send('ships', 'j3')]
