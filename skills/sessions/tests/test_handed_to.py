"""j567: a design-only job (stage spec or plan) closes done with --handed-to the job that builds it."""
import pytest
import sessions
from sessions_base import Refusal
from helpers import NOW, SID_A, SID_B, add, cli, crew, jobs_of, me, project

ME = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
UNBUILT_SENTENCE = 'Design delivered, build in another job: add --handed-to j<M>.'


def two_jobs(root, stage='spec'):
    """j1 'Build it' (open, intake) and j2 'Design it' (current, at `stage`), both guns'."""
    crew(root)
    cli(root, 'job', 'new', 'Build it', **ME)
    cli(root, 'job', 'new', 'Design it', **ME)
    cli(root, 'job', '--stage', stage, **ME)


def history_of(root, number):
    with sessions._reading(project(root)) as conn:
        return [(row['by'], row['note']) for row in sessions.store.history(conn, number)]


def rows(root):
    return {job['id']: job for job in jobs_of(root)}


def test_a_spec_job_closes_done_handed_to_an_open_job_and_both_record_it(tmp_path, capsys):
    two_jobs(tmp_path)
    capsys.readouterr()
    assert cli(tmp_path, 'job', 'j2', 'done', '--handed-to', 'j1', **ME) == 0
    assert capsys.readouterr().out.startswith('Closed j2 (done): Design it. Current: j1. Build: j1.')
    done = rows(tmp_path)[2]
    assert (done['closed_how'], done['stage']) == ('done', 'done')
    assert history_of(tmp_path, 2)[-1] == ('session', 'handed to j1')
    assert history_of(tmp_path, 1)[-1] == ('session', 'design from j2')
    assert rows(tmp_path)[1]['closed_at'] is None


def test_the_job_done_line_ends_with_the_build_job(tmp_path, capsys):
    two_jobs(tmp_path)
    capsys.readouterr()
    assert cli(tmp_path, 'job', 'done', '--handed-to', 'j1', **ME) == 0
    assert capsys.readouterr().out.splitlines()[0] == 'Closed j2 (done): Design it. Current: j1. Build: j1.'


def test_status_job_done_handed_to_closes_a_plan_job_and_records_it(tmp_path, capsys):
    two_jobs(tmp_path, 'plan')
    capsys.readouterr()
    assert cli(tmp_path, 'status', '--job-done', '--handed-to', 'j1', **ME) == 0
    assert ' Build: j1.' in capsys.readouterr().out
    assert rows(tmp_path)[2]['closed_how'] == 'done'
    assert history_of(tmp_path, 2)[-1] == ('session', 'handed to j1')
    assert history_of(tmp_path, 1)[-1] == ('session', 'design from j2')


def test_backlog_done_handed_to_closes_a_spec_job_and_records_it(tmp_path, capsys):
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Build it', **ME)
    add(tmp_path, SID_B, job='Design it')  # j2, a handover
    cli(tmp_path, 'job', 'j2', '--stage', 'spec', **ME)
    capsys.readouterr()
    assert cli(tmp_path, 'backlog', 'done', 'j2', '--handed-to', 'j1', **ME) == 0
    assert ' Build: j1.' in capsys.readouterr().out
    assert rows(tmp_path)[2]['closed_how'] == 'done'
    assert history_of(tmp_path, 2)[-1] == ('session', 'handed to j1')
    assert history_of(tmp_path, 1)[-1] == ('session', 'design from j2')


def test_handed_to_a_closed_job_is_refused_and_nothing_is_written(tmp_path, capsys):
    two_jobs(tmp_path)
    cli(tmp_path, 'job', 'j1', 'drop', **ME)
    before = history_of(tmp_path, 1)
    capsys.readouterr()
    assert cli(tmp_path, 'job', 'j2', 'done', '--handed-to', 'j1', **ME) == 2
    assert '--handed-to j1: is closed' in capsys.readouterr().out
    assert rows(tmp_path)[2]['closed_at'] is None
    assert history_of(tmp_path, 1) == before


def test_handed_to_a_missing_job_is_refused_and_nothing_is_written(tmp_path, capsys):
    two_jobs(tmp_path)
    capsys.readouterr()
    assert cli(tmp_path, 'job', 'j2', 'done', '--handed-to', 'j99', **ME) == 2
    assert '--handed-to j99: no such job' in capsys.readouterr().out
    assert rows(tmp_path)[2]['closed_at'] is None


def test_handed_to_itself_is_refused_and_nothing_is_written(tmp_path, capsys):
    two_jobs(tmp_path)
    capsys.readouterr()
    assert cli(tmp_path, 'job', 'j2', 'done', '--handed-to', 'j2', **ME) == 2
    assert '--handed-to j2: is this job' in capsys.readouterr().out
    assert rows(tmp_path)[2]['closed_at'] is None
    assert history_of(tmp_path, 2)[-1][1] != 'design from j2'


def test_the_unbuilt_refusal_without_the_flag_names_the_flag(tmp_path, capsys):
    two_jobs(tmp_path)
    capsys.readouterr()
    assert cli(tmp_path, 'job', 'j2', 'done', **ME) == 2
    out = capsys.readouterr().out
    assert 'j2 is at spec: designed, not built, so not done.' in out
    assert 'Given up: `job j2 drop`.' in out
    assert UNBUILT_SENTENCE in out
    assert rows(tmp_path)[2]['closed_at'] is None


def test_handed_to_on_a_build_stage_job_closes_it_and_records_the_note(tmp_path, capsys):
    two_jobs(tmp_path, 'build')
    capsys.readouterr()
    assert cli(tmp_path, 'job', 'j2', 'done', '--handed-to', 'j1', **ME) == 0
    assert rows(tmp_path)[2]['closed_how'] == 'done'
    assert history_of(tmp_path, 2)[-1] == ('session', 'handed to j1')


def test_handed_to_goes_with_done_only(tmp_path, capsys):
    two_jobs(tmp_path)
    capsys.readouterr()
    assert cli(tmp_path, 'job', 'j2', 'drop', '--handed-to', 'j1', **ME) == 2
    assert '--handed-to goes with' in capsys.readouterr().out
    assert rows(tmp_path)[2]['closed_at'] is None
    assert cli(tmp_path, 'status', '--doing', 'x', '--handed-to', 'j1', **ME) == 2
    assert '--handed-to goes with' in capsys.readouterr().out


def backlog_job(root):
    """j1 'Build it' (open) and j2 'Design it', a handover at spec."""
    crew(root)
    cli(root, 'job', 'new', 'Build it', **ME)
    add(root, SID_B, job='Design it')
    cli(root, 'job', 'j2', '--stage', 'spec', **ME)


@pytest.mark.parametrize('target, why', [('j99', 'no such job'), ('j2', 'is this job'), ('j1', 'is closed')])
def test_status_job_done_handed_to_a_bad_job_is_refused_and_nothing_is_written(tmp_path, capsys, target, why):
    two_jobs(tmp_path)
    cli(tmp_path, 'job', 'j1', 'drop', **ME)
    before = history_of(tmp_path, 1)
    capsys.readouterr()
    assert cli(tmp_path, 'status', '--job-done', '--handed-to', target, **ME) == 2
    assert f'--handed-to {target}: {why}' in capsys.readouterr().out
    assert rows(tmp_path)[2]['closed_at'] is None
    assert history_of(tmp_path, 1) == before


@pytest.mark.parametrize('target, why', [('j99', 'no such job'), ('j2', 'is this job'), ('j1', 'is closed')])
def test_backlog_done_handed_to_a_bad_job_is_refused_and_nothing_is_written(tmp_path, capsys, target, why):
    backlog_job(tmp_path)
    cli(tmp_path, 'job', 'j1', 'drop', **ME)
    before = history_of(tmp_path, 1)
    capsys.readouterr()
    assert cli(tmp_path, 'backlog', 'done', 'j2', '--handed-to', target, **ME) == 2
    assert f'--handed-to {target}: {why}' in capsys.readouterr().out
    assert rows(tmp_path)[2]['closed_at'] is None
    assert history_of(tmp_path, 1) == before


def test_handed_to_a_job_folded_under_this_one_is_refused_and_nothing_closes(tmp_path, capsys):
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Build it', **ME)
    cli(tmp_path, 'job', 'new', 'Design it', '--replaces', 'j1', **ME)  # j1 folds under j2
    cli(tmp_path, 'job', '--stage', 'spec', **ME)
    capsys.readouterr()
    assert cli(tmp_path, 'job', 'j2', 'done', '--handed-to', 'j1', **ME) == 2
    assert '--handed-to j1: is folded under this job' in capsys.readouterr().out
    assert (rows(tmp_path)[1]['closed_at'], rows(tmp_path)[2]['closed_at']) == (None, None)


def test_a_bad_handed_to_is_refused_when_the_named_job_is_already_closed(tmp_path, capsys):
    two_jobs(tmp_path, 'build')
    cli(tmp_path, 'job', 'j2', 'done', **ME)
    capsys.readouterr()
    assert cli(tmp_path, 'status', '--job-done', 'j2', '--handed-to', 'j999', **ME) == 2
    assert '--handed-to j999: no such job' in capsys.readouterr().out


def test_a_bad_handed_to_is_refused_when_there_is_no_current_job(tmp_path, capsys):
    crew(tmp_path)
    capsys.readouterr()
    assert cli(tmp_path, 'status', '--job-done', '--handed-to', 'j999', **ME) == 2
    assert '--handed-to j999: no such job' in capsys.readouterr().out
