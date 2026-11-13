"""How the existing commands keep jobs (spec 2026-10-15 "Stage 2": current job rules, J11, J23, J32; R23, R24,
R27)."""
import pytest
import sessions
from sessions_base import Refusal
from helpers import NOW, SID_A, SID_B, SID_C, START, add, alive, cli, coordinated, coordinator_file, crew, \
    event_file, jobs_of, me, message_file, project, read_file

ME = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
SHIPS = {'CLAUDE_CODE_SESSION_ID': SID_B, 'CLAUDE_PID': '101'}


def go(root, task=None, entry=None):
    return sessions.run_go(root, me(root), NOW, task, entry, state_of=alive)


def test_go_with_no_current_job_starts_one_for_the_task_and_with_one_keeps_it(tmp_path):
    crew(tmp_path)
    assert go(tmp_path, task='Fit the gun') == 0
    assert go(tmp_path, task='Something else') == 0
    assert [(j['title'], j['stage'], j['current']) for j in jobs_of(tmp_path)] == [('Fit the gun', 'intake', 1)]


def test_go_with_no_current_job_brings_back_a_set_aside_job_of_that_title(tmp_path):
    crew(tmp_path)
    go(tmp_path, task='First')
    with sessions._writing(project(tmp_path)) as conn:
        conn.execute("UPDATE jobs SET current = 0, set_aside = '2026-10-06T19:00:00Z'")  # none current, as after a fold
    go(tmp_path, task='First')
    assert [(j['title'], j['current']) for j in jobs_of(tmp_path)] == [('First', 1)]


def test_go_for_a_backlog_job_makes_it_current_and_sets_the_old_one_aside(tmp_path):
    crew(tmp_path)
    go(tmp_path, task='Mine')  # j1
    add(tmp_path, SID_B, job='Theirs')  # j2, a handover at intake
    assert go(tmp_path, entry='j2') == 0
    rows = {j['id']: j for j in jobs_of(tmp_path)}
    assert (rows[2]['current'], rows[1]['current'], rows[1]['set_aside']) == (1, 0, '2026-10-06T20:00:00Z')


def test_go_that_says_stop_changes_no_job(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)  # running; no day open
    assert go(tmp_path, task='Fit the gun') == sessions.STOP
    assert jobs_of(tmp_path) == []


def test_status_job_done_closes_the_current_job_with_the_status_write_or_alone(tmp_path, capsys):
    crew(tmp_path)
    go(tmp_path, task='First')
    cli(tmp_path, 'job', 'new', 'Second', **ME)
    capsys.readouterr()
    assert cli(tmp_path, 'status', '--doing', 'Next thing', '--job-done', **ME) == 0
    assert capsys.readouterr().out.strip() == 'Status saved. Closed j2: Second. Current: j1.'
    assert cli(tmp_path, 'status', '--job-done', **ME) == 0
    assert capsys.readouterr().out.strip() == 'Closed j1: First.'
    assert cli(tmp_path, 'status', '--job-done', **ME) == 0
    assert capsys.readouterr().out.strip() == 'No current job to close.'
    assert read_file(tmp_path)['status']['doing'] == 'Next thing'


def test_the_first_doing_line_names_an_untitled_job(tmp_path):
    crew(tmp_path)
    cli(tmp_path, 'job', '--event-file', str(event_file(tmp_path, {'kind': 'skill', 'skill': 'brainstorming'})), **ME)
    cli(tmp_path, 'status', '--doing', 'Design the jobs board', **ME)
    assert jobs_of(tmp_path)[0]['title'] == 'Design the jobs board'
    cli(tmp_path, 'status', '--doing', 'Something later', **ME)
    assert jobs_of(tmp_path)[0]['title'] == 'Design the jobs board'


def test_a_part_of_a_job_is_a_new_job_for_the_receiver_and_the_senders_job_stays_theirs(tmp_path, capsys):
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Waiting', **SHIPS)
    cli(tmp_path, 'job', 'new', 'Fit the gun', **SHIPS)  # j2: ships' current job
    capsys.readouterr()
    before = {key: value for key, value in jobs_of(tmp_path)[1].items()}
    assert add(tmp_path, SID_B, job='j2', text='Do the barrel part.') == 0
    assert capsys.readouterr().out.startswith('Recorded as j3: Fit the gun (part of j2) (from ships). 1 open.')
    rows = {j['id']: j for j in jobs_of(tmp_path)}
    assert rows[2] == before  # owner, stage, current, text: untouched
    assert (rows[2]['current'], rows[1]['current']) == (1, 0)
    assert (rows[3]['origin'], rows[3]['stage'], rows[3]['title'], rows[3]['text']) == (
        'handover', 'intake', 'Fit the gun (part of j2)', 'Do the barrel part.')
    assert rows[3]['owner'] != rows[2]['owner']
    assert [entry['id'] for entry in read_file(tmp_path)['backlog']] == [3]


def test_a_part_of_an_untitled_job_is_titled_part_of(tmp_path, capsys):
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Fit the gun', **SHIPS)
    with sessions._writing(project(tmp_path)) as conn:
        conn.execute("UPDATE jobs SET title = '' WHERE id = 1")
    capsys.readouterr()
    assert add(tmp_path, SID_B, job='j1') == 0
    assert capsys.readouterr().out.startswith('Recorded as j2: part of j1 (from ships). 1 open.')
    assert jobs_of(tmp_path)[1]['title'] == 'part of j1'


def test_done_on_a_part_closes_only_the_receivers_job_and_the_senders_stays_open(tmp_path, capsys):
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Fit the gun', **SHIPS)  # j1
    assert add(tmp_path, SID_B, job='j1', text='A part.') == 0  # j2 for guns
    capsys.readouterr()
    assert cli(tmp_path, 'backlog', 'done', 'j2', **ME) == 0
    assert read_file(tmp_path)['backlog'] == []
    rows = {j['id']: j for j in jobs_of(tmp_path)}
    assert rows[1]['closed_at'] is None and rows[1]['current'] == 1
    assert rows[2]['closed_at'] is not None
    capsys.readouterr()
    assert cli(tmp_path, 'jobs', '--closed', **ME) == 0
    assert 'j2' in capsys.readouterr().out
    assert cli(tmp_path, 'backlog', 'done', 'j1', **ME) == 2  # not in guns' backlog
    assert {j['id']: j for j in jobs_of(tmp_path)}[1]['closed_at'] is None


def test_a_part_of_the_callers_own_job_is_refused(tmp_path):
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Mine', **ME)  # j1: guns' own
    with pytest.raises(Refusal, match='j1 is already yours'):
        add(tmp_path, SID_B, job='j1', text='Take it.')
    assert [(j['id'], j['closed_at']) for j in jobs_of(tmp_path)] == [(1, None)]


def test_a_part_of_a_closed_or_unknown_job_is_refused(tmp_path):
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Done soon', **SHIPS)
    cli(tmp_path, 'status', '--job-done', **SHIPS)
    for handle in ('j1', 'j9'):
        with pytest.raises(Refusal, match=f'{handle} is not an open job'):
            add(tmp_path, SID_B, job=handle, text='Take it.')
    assert len(jobs_of(tmp_path)) == 1


def test_a_job_that_is_not_the_senders_open_job_is_refused_and_nothing_recorded(tmp_path):
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Theirs', **{'CLAUDE_CODE_SESSION_ID': SID_C, 'CLAUDE_PID': '102'})  # terrain's j1
    with pytest.raises(Refusal, match='j1 is not an open job of ships'):
        add(tmp_path, SID_B, job='j1', text='Take it.')
    assert [(j['id'], j['origin'], j['closed_at']) for j in jobs_of(tmp_path)] == [(1, 'request', None)]


def test_status_job_done_on_a_job_at_plan_is_refused_before_anything_is_written(tmp_path, capsys):
    crew(tmp_path)
    go(tmp_path, task='First')
    cli(tmp_path, 'status', '--doing', 'First', **ME)
    cli(tmp_path, 'job', '--stage', 'plan', **ME)
    capsys.readouterr()
    assert cli(tmp_path, 'status', '--doing', 'Next thing', '--job-done', **ME) == 2
    assert capsys.readouterr().out.startswith('Nothing saved: j1 is at plan: designed, not built')
    assert cli(tmp_path, 'status', '--job-done', **ME) == 2
    assert capsys.readouterr().out.startswith('j1 is at plan: designed, not built')
    assert read_file(tmp_path)['status']['doing'] == 'First'
    assert jobs_of(tmp_path)[0]['closed_at'] is None


def test_status_job_done_with_an_open_ask_is_refused_until_the_user_has_done_their_step(tmp_path, capsys):
    # CIDE #17: a task whose delivery waits on the user's step (push, MR, merge) stays current, so the step stays on
    # the board; closing it first would hide the step with the job.
    crew(tmp_path)
    go(tmp_path, task='Ship the fix')
    cli(tmp_path, 'status', '--doing', 'Ship the fix', **ME)
    cli(tmp_path, 'ask', '--run', 'git push', '--why', 'the user pushes from their own terminal', **ME)
    capsys.readouterr()
    assert cli(tmp_path, 'status', '--doing', 'Next thing', '--job-done', **ME) == 2
    assert capsys.readouterr().out.startswith('Nothing saved: a1 waits on the user (git push)')
    assert cli(tmp_path, 'status', '--job-done', **ME) == 2
    assert 'sessions.py ask --done 1' in capsys.readouterr().out
    assert (read_file(tmp_path)['status']['doing'], jobs_of(tmp_path)[0]['closed_at']) == ('Ship the fix', None)
    cli(tmp_path, 'ask', '--done', '1', **ME)
    capsys.readouterr()
    assert cli(tmp_path, 'status', '--job-done', **ME) == 0
    assert capsys.readouterr().out.strip() == 'Closed j1: Ship the fix.'


def test_status_job_done_takes_the_job_it_means_and_closes_nothing_else_for_one_already_closed(tmp_path, capsys):
    # CIDE #19: B finished and closed (backlog done), A current again; a bare --job-done meant for B closed A.
    crew(tmp_path)
    go(tmp_path, task='A')  # j1
    cli(tmp_path, 'job', 'new', 'B', **ME)  # j2, current; j1 aside
    cli(tmp_path, 'job', 'j2', 'done', **ME)  # j1 current again
    cli(tmp_path, 'job', 'new', 'Theirs', **SHIPS)  # j3, ships'
    capsys.readouterr()
    assert cli(tmp_path, 'status', '--doing', 'B done', '--job-done', 'j2', **ME) == 0
    said = capsys.readouterr().out  # c6 tests j167: `backlog done`, then this: the line's other fields were lost
    assert 'Status saved.' in said and 'j2 was already closed (done): B; your current job is j1' in said
    assert read_file(tmp_path, SID_A)['status']['doing'] == 'B done'
    assert cli(tmp_path, 'status', '--job-done', 'j2', **ME) == 0
    assert 'j2 was already closed (done)' in capsys.readouterr().out
    assert cli(tmp_path, 'status', '--job-done', 'j3', **ME) == 2
    assert 'j3 is not a job of yours' in capsys.readouterr().out
    assert [(j['id'], j['closed_at'] is None, j['current']) for j in jobs_of(tmp_path) if j['id'] != 3] == [
        (1, True, 1), (2, False, 0)]
    cli(tmp_path, 'job', 'new', 'C', **ME)  # j4, current; j1 aside
    capsys.readouterr()
    assert cli(tmp_path, 'status', '--job-done', 'j1', **ME) == 0  # a set-aside job, by its handle
    assert capsys.readouterr().out.strip() == 'Closed j1: A. Current: j4.'


def test_job_reopen_undoes_a_wrong_close(tmp_path, capsys):
    # CIDE #19: a job closed by mistake had no way back; its work went on under a new handle.
    crew(tmp_path)
    go(tmp_path, task='A')  # j1
    cli(tmp_path, 'job', '--stage', 'build', **ME)
    cli(tmp_path, 'job', 'new', 'B', **ME)  # j2, current
    cli(tmp_path, 'status', '--job-done', **ME)  # meant B: closes j2, j1 current
    cli(tmp_path, 'status', '--job-done', **ME)  # the wrong close: j1
    capsys.readouterr()
    assert cli(tmp_path, 'job', 'j1', 'reopen', **ME) == 0
    assert capsys.readouterr().out.strip() == 'Reopened j1 at build, your current job: A.'
    row = next(j for j in jobs_of(tmp_path) if j['id'] == 1)
    assert (row['closed_at'], row['stage'], row['current']) == (None, 'build', 1)
    assert cli(tmp_path, 'job', 'j1', 'reopen', **ME) == 2
    assert 'j1 is open' in capsys.readouterr().out
    cli(tmp_path, 'job', 'new', 'Theirs', **SHIPS)  # j3
    cli(tmp_path, 'job', 'j3', 'drop', **SHIPS)
    capsys.readouterr()
    assert cli(tmp_path, 'job', 'j3', 'reopen', **ME) == 2
    assert 'j3 is not a job of yours' in capsys.readouterr().out
