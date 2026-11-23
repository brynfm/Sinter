"""`jobs --stale` and the board's count (j161 spec 4c): a running session's current job still open, the session idle
CLOSE_IDLE_MINUTES+, and either its last `(jN)` commit came after the job reached review or gates, or its status says
nothing it is doing. Git confined to a repository in the test's own folder."""
import os
import subprocess

import sessions_setup
from datetime import datetime, timedelta, timezone

import sessions
from helpers import NOW, SID_B, crew, me, project, put_file, write_record
from sessions import State
from test_board import board
from test_board_json import board_json

NOW_MS = 1791316800000  # NOW, in milliseconds
SHIPS = {'CLAUDE_CODE_SESSION_ID': SID_B, 'CLAUDE_PID': '101'}


def at(hour, minute=0):
    return datetime(2026, 10, 6, hour, minute, tzinfo=timezone.utc)


def repo(root, monkeypatch):
    """The project as a git repository; no machine or user git config reaches it."""
    empty = root / 'gitconfig'
    empty.write_text('', encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(empty))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    folder = project(root)
    subprocess.run(['git', '-C', str(folder), 'init', '-q'], check=True)
    return folder


def commit(folder, message, when, body=None):
    stamp = when.strftime('%Y-%m-%dT%H:%M:%S+00:00')
    subprocess.run(['git', '-C', str(folder), '-c', 'user.name=test', '-c', 'user.email=test@example.invalid',
                    'commit', '-q', '--allow-empty', '-m', message, *(['-m', body] if body else [])], check=True,
                   env={**os.environ, 'GIT_AUTHOR_DATE': stamp, 'GIT_COMMITTER_DATE': stamp})


def ships_job(root, stage, when):
    """ships' current job j1, made at 18:00 and moved to `stage` at `when`."""
    env = {'CLAUDE_CONFIG_DIR': str(root), **SHIPS}
    assert sessions.main(['job', 'new', 'Fit the guns'], env, at(18)) == 0
    assert sessions.main(['job', '--stage', stage], env, when) == 0


def move(root, stage, when):
    assert sessions.main(['job', '--stage', stage], {'CLAUDE_CONFIG_DIR': str(root), **SHIPS}, when) == 0


def idle(root, minutes):
    write_record(root, 101, SID_B, statusUpdatedAt=NOW_MS - minutes * 60_000)


def doing(root, text):
    put_file(root, SID_B, 'Craft.', status={'doing': text, 'next': [], 'stuck': '', 'at': '2026-10-06T19:00:00Z'})


def stale(root, capsys):
    capsys.readouterr()
    assert sessions.run_stale_jobs(root, me(root), NOW, state_of=lambda pid, start: State.RUNNING) == 0
    return capsys.readouterr().out.strip().splitlines()


def test_jobs_stale_lists_after_review_commit(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    folder = repo(tmp_path, monkeypatch)
    doing(tmp_path, 'the guns review')
    ships_job(tmp_path, 'review', at(18, 30))
    commit(folder, 'Notes', at(19), body='see (j1)')  # only the subject counts (review m3)
    idle(tmp_path, sessions.CLOSE_IDLE_MINUTES + 5)
    assert stale(tmp_path, capsys) == ['No job looks finished.']
    commit(folder, 'Review fixes (j1)', at(19))
    assert stale(tmp_path, capsys) == [f'j1 open, last commit 1h ago, idle {sessions.CLOSE_IDLE_MINUTES + 5}m (ships)']
    idle(tmp_path, sessions.CLOSE_IDLE_MINUTES - 1)
    assert stale(tmp_path, capsys) == ['No job looks finished.']  # not idle long enough
    idle(tmp_path, sessions.CLOSE_IDLE_MINUTES + 5)
    write_record(tmp_path, 101, SID_B, status='busy', statusUpdatedAt=NOW_MS - 60 * 60_000)
    assert stale(tmp_path, capsys) == ['No job looks finished.']  # busy, however long ago it started


def test_jobs_stale_ignores_mid_build_commit(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    folder = repo(tmp_path, monkeypatch)
    doing(tmp_path, 'the guns, task 3')
    ships_job(tmp_path, 'build', at(18, 30))
    commit(folder, 'Task 3 (j1)', at(19))
    idle(tmp_path, sessions.CLOSE_IDLE_MINUTES + 5)
    assert stale(tmp_path, capsys) == ['No job looks finished.']
    move(tmp_path, 'review', at(19, 15))  # the commit came before review: still not finished
    assert stale(tmp_path, capsys) == ['No job looks finished.']
    commit(folder, 'Review fixes (j1)', at(19, 20))  # a new commit after review re-arms
    commit(folder, 'Another job (j12)', at(19, 25))  # another job's commit is not j1's
    assert stale(tmp_path, capsys) == [
        f'j1 open, last commit 0h ago, idle {sessions.CLOSE_IDLE_MINUTES + 5}m (ships)']
    move(tmp_path, 'build', at(19, 30))  # back to build: the review commit no longer says finished
    assert stale(tmp_path, capsys) == ['No job looks finished.']


def test_jobs_stale_status_doing_empty(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    folder = repo(tmp_path, monkeypatch)
    ships_job(tmp_path, 'build', at(18, 30))
    idle(tmp_path, sessions.CLOSE_IDLE_MINUTES + 5)
    assert stale(tmp_path, capsys) == [f'j1 open, last commit none, idle {sessions.CLOSE_IDLE_MINUTES + 5}m (ships)']
    commit(folder, 'Task 3 (j1)', at(17))
    assert stale(tmp_path, capsys) == [f'j1 open, last commit 3h ago, idle {sessions.CLOSE_IDLE_MINUTES + 5}m (ships)']
    doing(tmp_path, 'the guns, task 3')
    assert stale(tmp_path, capsys) == ['No job looks finished.']
    assert sessions.main(['job', 'done'], {'CLAUDE_CONFIG_DIR': str(tmp_path), **SHIPS}, NOW) == 0
    put_file(tmp_path, SID_B, 'Craft.')
    assert stale(tmp_path, capsys) == ['No job looks finished.']  # closed: no current job


def test_jobs_stale_goes_alone(tmp_path, capsys):
    crew(tmp_path)
    assert sessions.main(['jobs', '--stale', '--closed'], {'CLAUDE_CONFIG_DIR': str(tmp_path), **SHIPS}, NOW) == 2
    assert '--stale' in capsys.readouterr().out


def test_board_counts_stale_jobs_in_text_brief_and_json(tmp_path, monkeypatch):
    crew(tmp_path)
    repo(tmp_path, monkeypatch)
    data = board_json(tmp_path)
    assert data['staleJobs'] == 0 and data['closeIdleMinutes'] == sessions.CLOSE_IDLE_MINUTES
    assert not any('look finished' in line for line in board(tmp_path).splitlines())
    ships_job(tmp_path, 'build', at(18, 30))
    idle(tmp_path, sessions.CLOSE_IDLE_MINUTES + 5)
    line = '1 job looks finished: jobs --stale'
    assert line in board(tmp_path).splitlines() and line in board(tmp_path, brief=True).splitlines()
    assert board_json(tmp_path)['staleJobs'] == 1  # the caller is guns: the count is the project's


def test_board_jobs_carry_finished_at(tmp_path):
    """Review I1: the mod reads when a job reached review or gates from the board, never a TS copy of the rule."""
    crew(tmp_path)
    ships_job(tmp_path, 'review', at(18, 30))
    move(tmp_path, 'gates', at(19))
    [job] = board_json(tmp_path)['jobs']
    assert job['finishedAt'] == '2026-10-06T18:30:00Z'
    move(tmp_path, 'build', at(19, 15))
    [job] = board_json(tmp_path)['jobs']
    assert job['finishedAt'] is None


def test_stale_git_lookup_is_bounded(tmp_path, monkeypatch):
    """Review I4: the lookup starts at the job's finish and gives up after STALE_GIT_SECONDS; a hung git leaves that
    job unnamed and the board still builds."""
    crew(tmp_path)
    repo(tmp_path, monkeypatch)
    doing(tmp_path, 'the guns review')
    ships_job(tmp_path, 'review', at(18, 30))
    idle(tmp_path, sessions.CLOSE_IDLE_MINUTES + 5)
    real = subprocess.run
    calls = []

    def hung(argv, *args, **options):
        if 'log' not in argv:
            return real(argv, *args, **options)
        calls.append((argv, options.get('timeout')))
        raise subprocess.TimeoutExpired(argv, options.get('timeout'))

    monkeypatch.setattr(sessions_setup.subprocess, 'run', hung)
    assert board_json(tmp_path)['staleJobs'] == 0
    assert calls and all(timeout == sessions.STALE_GIT_SECONDS <= 5 for _, timeout in calls)
    assert all('--since=2026-10-06T18:30:00Z' in argv for argv, _ in calls)
