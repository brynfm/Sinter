"""speed: delivery time per finished job, weekly trend. Compute on plain rows; gather from synthetic stores in
tmp_path."""
# testing-select: entry test
# (test_speed_json_with_nothing_recorded: loading the real testing.py prints nothing)

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

import sessions_speed as speed
import sessions_store as sstore
import sessions_tokens as tokens

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)  # a Wednesday: this week 2026-W51
MONDAY = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)
LAST_WEEK = MONDAY - timedelta(days=7)
MINUTE = 60


def at(base, minutes):
    return base + timedelta(minutes=minutes)


def job(number, title='a job', sessions=('conv-a',), closed=None):
    return {'id': number, 'title': title, 'closedAt': closed or at(MONDAY, 600), 'sessions': list(sessions)}


def start(number, minutes=0, base=MONDAY, owner=None):
    """The job became its owner's current one; by default each job has an owner of its own."""
    return {'job': number, 'owner': owner or number, 'at': at(base, minutes)}


def commit(subject, minutes, base=MONDAY, paths=('skills/a.py',)):
    return {'subject': subject, 'time': at(base, minutes), 'paths': list(paths)}


def span(minutes_from, minutes_to, base=MONDAY, session='conv-a'):
    return {'session': session, 'time': at(base, minutes_from), 'seconds': (minutes_to - minutes_from) * MINUTE}


def review(number, minutes_from, minutes_to, base=MONDAY, description='Review the task'):
    return {'job': f'j{number}', 'description': description, 'first': at(base, minutes_from),
            'last': at(base, minutes_to)}


def rows(jobs=(), starts=(), commits=(), runs=(), waits=(), reviews=(), **missing):
    given = {'jobs': jobs, 'currents': starts, 'commits': commits, 'runs': runs, 'waits': waits, 'reviews': reviews}
    return {**{name: None if value is None else list(value) for name, value in given.items()}, **missing}


def one_job(data):
    [entry] = data['jobs']
    return entry


# -- union

def test_union_merges_overlapping_and_touching_intervals():
    assert speed.union([(5, 8), (0, 2), (1, 3), (3, 4), (9, 9)]) == [(0, 4), (5, 8)]
    assert speed.covered([(0, 10), (5, 15), (20, 21)]) == 16


# -- parts

def test_one_minute_counts_once_turn_wait_then_tests_then_review():
    data = speed.compute(rows([job(12)], [start(12, 0)], [commit('j12: done', 100)],
                              runs=[span(10, 40), span(30, 50)], waits=[span(20, 35)], reviews=[review(12, 0, 60)]),
                         NOW, 4)
    entry = one_job(data)
    assert entry['wallSeconds'] == 100 * MINUTE
    assert entry['turnWaitSeconds'] == 15 * MINUTE
    assert entry['testsSeconds'] == 25 * MINUTE  # 10-50 less the wait
    assert entry['reviewSeconds'] == 20 * MINUTE  # 0-10 and 50-60
    assert entry['restSeconds'] == 40 * MINUTE


def test_parts_are_clipped_to_start_and_landing_and_other_sessions_ignored():
    data = speed.compute(rows([job(12)], [start(12, 10)], [commit('j12: done', 60)],
                              runs=[span(0, 20), span(50, 90), span(20, 30, session='conv-other')],
                              waits=[span(-5, 0)]), NOW, 4)
    entry = one_job(data)
    assert (entry['wallSeconds'], entry['testsSeconds'], entry['reviewSeconds']) == (50 * MINUTE, 20 * MINUTE, 0)


def test_turn_wait_is_null_for_a_job_landed_before_the_first_wait_record():
    early, late = job(12), job(13)
    data = speed.compute(rows([early, late], [start(12, 0), start(13, 200)],
                              [commit('j12: a', 100), commit('j13: b', 300)], waits=[span(150, 151, session='x')]),
                         NOW, 4)
    by_job = {entry['job']: entry for entry in data['jobs']}
    assert by_job['j12']['turnWaitSeconds'] is None and by_job['j13']['turnWaitSeconds'] == 0
    assert json.loads(json.dumps(speed.as_json(data)))['jobs'][1]['turnWaitSeconds'] is None
    assert speed.compute(rows([early], [start(12, 0)], [commit('j12: a', 100)], waits=None), NOW, 4)['jobs'][0][
        'turnWaitSeconds'] is None


def test_a_missing_source_is_null_never_zero():
    data = speed.compute(rows([job(12)], [start(12, 0)], [commit('j12: a', 100)], runs=None, reviews=None), NOW, 4)
    entry = one_job(data)
    assert entry['testsSeconds'] is None and entry['reviewSeconds'] is None and entry['restSeconds'] == 100 * MINUTE
    [week] = [row for row in data['weekRows'] if row['jobs']]
    assert week['testsShare'] is None and week['reviewShare'] is None and week['restShare'] == 1


def test_review_counts_only_agents_described_as_review():
    data = speed.compute(rows([job(12)], [start(12, 0)], [commit('j12: a', 100)],
                              reviews=[review(12, 0, 10, description='Build task 3'),
                                       review(12, 20, 30, description='RE-REVIEW of the fix'),
                                       review(12, 60, 70, description='Build the preview pane'),
                                       review(13, 40, 50)]), NOW, 4)
    assert one_job(data)['reviewSeconds'] == 10 * MINUTE


def test_a_moved_job_is_picked_up_when_its_new_session_starts_it_not_by_the_move():
    # (job, owner now, stamp, note) as written: session 2 works on 13 when 12 is moved to it
    def stamp(minutes):
        return at(MONDAY, minutes).strftime('%Y-%m-%dT%H:%M:%SZ')
    history = [(12, 2, stamp(0), 'current'), (13, 2, stamp(10), 'current'),
               (12, 2, stamp(30), 'current'), (12, 2, stamp(30), 'moved from guns to ships'),
               (12, 2, stamp(60), 'current')]
    currents = speed._current_rows(history)
    assert [(row['job'], row['owner'], row['at']) for row in currents] == [
        (12, None, at(MONDAY, 0)), (12, 2, at(MONDAY, 60)), (13, 2, at(MONDAY, 10))]
    data = speed.compute(rows([job(12), job(13)], currents, [commit('j13: a', 60), commit('j12: a', 90)],
                              runs=[span(40, 50)]), NOW, 4)
    by_job = {entry['job']: entry for entry in data['jobs']}
    assert (by_job['j13']['testsSeconds'], by_job['j13']['asideSeconds']) == (10 * MINUTE, 0)
    assert by_job['j12']['wallSeconds'] == 90 * MINUTE


# -- which jobs

def test_docs_only_commits_are_no_landing():
    data = speed.compute(rows([job(12)], [start(12, 0)],
                              [commit('j12: code', 50), commit('j12: review notes', 90, paths=['docs/r.md'])]), NOW, 4)
    assert one_job(data)['wallSeconds'] == 50 * MINUTE


def test_subject_forms_match_and_a_longer_id_does_not():
    data = speed.compute(rows([job(12)], [start(12, 0)],
                              [commit('j12: first', 10), commit('Fix the board (j12)', 20), commit('j123: other', 90),
                               commit('Other (j123)', 95)]), NOW, 4)
    assert one_job(data)['wallSeconds'] == 20 * MINUTE


def test_the_start_is_the_first_time_the_job_was_current():
    data = speed.compute(rows([job(12)], [start(12, 30), start(12, 5), start(123, 2)], [commit('j12: a', 65)]), NOW, 4)
    assert one_job(data)['wallSeconds'] == 60 * MINUTE


def test_time_on_the_owners_other_job_is_set_aside_and_its_tests_are_not_this_jobs():
    data = speed.compute(rows([job(12)], [start(12, 0, owner=1), start(13, 20, owner=1), start(12, 50, owner=1),
                                          start(14, 60, owner=2), start(15, 90, owner=1)], [commit('j12: a', 100)],
                              runs=[span(10, 30), span(60, 65)], reviews=[review(12, 40, 55)]), NOW, 4)
    entry = one_job(data)
    assert entry['testsSeconds'] == 15 * MINUTE  # 10-20 and 60-65; 20-30 was j13's
    assert entry['reviewSeconds'] == 15 * MINUTE  # an agent of this job counts while the session is elsewhere
    assert entry['asideSeconds'] == 30 * MINUTE  # 20-40 and 90-100
    assert entry['restSeconds'] == 40 * MINUTE


def test_no_start_and_no_landing_are_counted_in_the_last_line():
    data = speed.compute(rows([job(12), job(13), job(14), job(15)],
                              [start(13, 0), start(14, 50), start(15, 0)],
                              [commit('j12: a', 10), commit('j14: before its start', 10), commit('j15: a', 30)]),
                         NOW, 4)
    assert [entry['job'] for entry in data['jobs']] == ['j15']
    assert data['leftOut'] == {'noStart': 1, 'noLanding': 2}
    assert speed.format_speed(data)[-1] == 'Left out: 1 with no start recorded, 2 with no code landed.'


# -- weeks

def test_weeks_group_by_landing_with_medians_for_one_and_an_even_count():
    jobs = [job(number) for number in (1, 2, 3, 4, 5)]
    starts = [start(1, 0, LAST_WEEK), start(2, 0), start(3, 0), start(4, 0), start(5, 0)]
    commits = [commit('j1: a', 60, LAST_WEEK), commit('j2: a', 10), commit('j3: a', 20), commit('j4: a', 30),
               commit('j5: a', 100)]
    data = speed.compute(rows(jobs, starts, commits, runs=[span(0, 10)]), NOW, 3)
    assert data['weeks'] == ['2026-W51', '2026-W50', '2026-W49']
    this, last, before = data['weekRows']
    assert (this['jobs'], this['wallMedianSeconds']) == (4, 25 * MINUTE)  # 10, 20, 30, 100
    assert this['wallP80Seconds'] == pytest.approx(58 * MINUTE)  # 30 + 0.4 * 70
    assert this['testsShare'] == pytest.approx((0.5 + 1 / 3) / 2)  # shares 1, 0.5, 1/3, 0.1
    assert (last['jobs'], last['wallMedianSeconds'], last['wallP80Seconds']) == (1, 60 * MINUTE, 60 * MINUTE)
    assert (before['jobs'], before['wallMedianSeconds'], before['testsShare']) == (0, None, None)
    assert [entry['job'] for entry in data['jobs']] == ['j5', 'j4', 'j3', 'j2', 'j1']


# -- text

def test_text_shows_unknown_as_a_dash_and_lines_stay_short():
    data = speed.compute(rows([job(12, 'A title long enough to be cut short in the jobs table')], [start(12, 0)],
                              [commit('j12: a', 90)], runs=None, waits=None), NOW, 2)
    data['project'] = 'C:/work/demo'
    weekly, by_job = speed.format_speed(data), speed.format_speed(data, jobs=True)
    assert all(len(line) <= 120 for line in weekly + by_job)  # the jobs table is the widest
    row = next(line for line in weekly if line.lstrip().startswith('2026-W51'))
    assert row.split()[4:6] == ['-', '-'], row
    job_row = next(line for line in by_job if line.lstrip().startswith('j12'))
    assert job_row.split()[-5:] == ['-', '-', '0', '0', '90'], job_row


# -- gather

def test_record_lines_skip_broken_lines_other_kinds_and_missing_files(tmp_path):
    folder = tmp_path / 'records'
    assert speed.run_rows(folder) is None and speed.wait_rows(folder) is None
    folder.mkdir()
    (folder / 'runs.jsonl').write_text('\n'.join([
        json.dumps({'kind': 'run', 'time': '2026-12-14T09:00:00Z', 'seconds': 30, 'who': {'session': 's1'}}),
        '{"kind": "run", "time": "2026-12-14T09:0',
        json.dumps({'kind': 'paused', 'time': '2026-12-14T09:00:00Z', 'who': {'session': 's1'}}),
        json.dumps({'kind': 'run', 'time': 'never', 'seconds': 30, 'who': {'session': 's1'}}),
        json.dumps({'kind': 'run', 'time': '2026-12-14T09:00:00Z', 'seconds': 5, 'who': None}),
        '[1, 2]', '']), encoding='utf-8')
    (folder / 'waits.jsonl').write_text('{"time": "2026-12-14T10:00:00Z", "seconds": 12.5, "got": true, '
                                        '"who": {"session": "s2"}}\nnot json\n', encoding='utf-8')
    assert speed.run_rows(folder) == [{'session': 's1', 'time': at(MONDAY, 0), 'seconds': 30}]
    assert speed.wait_rows(folder) == [{'session': 's2', 'time': at(MONDAY, 60), 'seconds': 12.5}]


def test_review_rows_null_without_the_token_store(tmp_path):
    assert speed.review_rows(tmp_path / 'claude', tmp_path / 'demo') is None


def test_review_rows_from_agent_transcripts_and_their_meta(tmp_path):
    claude, project = tmp_path / 'claude', tmp_path / 'work' / 'demo'
    key = speed.project_key_of(project)
    connection = tokens.open_store(claude)
    try:
        for name, brief, first, last in (('agent-r', 'j12', 100.0, 400.0), ('agent-b', 'j12', 50.0, 60.0)):
            path = f'{key}/s1/subagents/{name}.jsonl'
            connection.execute("INSERT INTO agent_links VALUES (?, ?, 's1.jsonl', ?, ?, 1)", (path, key, name, brief))
            connection.execute("INSERT INTO job_tokens (path, project_key, job, day, first_at, last_at, "
                               f"{', '.join(tokens.JOB_COUNTS)}) VALUES (?, ?, ?, '2026-12-14', ?, ?, "
                               f"{', '.join('0' * len(tokens.JOB_COUNTS))})", (path, key, brief, first, last))
    finally:
        connection.close()
    meta = claude / 'projects' / key / 's1' / 'subagents'
    meta.mkdir(parents=True)
    (meta / 'agent-r.meta.json').write_text(json.dumps({'description': 'Review j12 task 2'}), encoding='utf-8')
    (meta / 'agent-b.meta.json').write_text('{broken', encoding='utf-8')
    found = sorted(speed.review_rows(claude, project), key=lambda row: row['description'])
    assert found == [{'job': 'j12', 'description': '', 'first': datetime.fromtimestamp(50, timezone.utc),
                      'last': datetime.fromtimestamp(60, timezone.utc)},
                     {'job': 'j12', 'description': 'Review j12 task 2',
                      'first': datetime.fromtimestamp(100, timezone.utc),
                      'last': datetime.fromtimestamp(400, timezone.utc)}]


def test_database_rows_jobs_their_owner_ids_and_pickups(tmp_path):
    project = tmp_path / 'work' / 'demo'
    (project / '.git').mkdir(parents=True)
    conn = sstore.connect(project / '.claude' / 'session-roles' / 'sessions.db')
    sstore.begin_write(conn)
    sstore.create(conn)
    conn.execute("INSERT INTO sessions (id, conversation_id) VALUES (1, 'conv-now')")
    conn.execute("INSERT INTO former_ids (conversation_id, session, position) VALUES ('conv-old', 1, 0)")
    for number, how in ((12, 'done'), (13, 'dropped')):
        conn.execute("INSERT INTO jobs (id, owner, title, text, origin, created_at, closed_at, closed_how) "
                     "VALUES (?, 1, 'Speed', '', 'request', '2026-12-01T00:00:00Z', '2026-12-14T12:00:00Z', ?)",
                     (number, how))
        for note in ('new', 'current'):
            conn.execute("INSERT INTO job_history (job, stage, at, by, note) "
                         "VALUES (?, 'intake', '2026-12-14T09:00:00Z', 'command', ?)", (number, note))
    sstore.commit(conn)
    conn.close()
    found = speed.database_rows(project)
    assert [(row['id'], row['title'], sorted(row['sessions'])) for row in found['jobs']] == \
        [(12, 'Speed', ['conv-now', 'conv-old'])]
    assert found['currents'] == [{'job': number, 'owner': 1, 'at': at(MONDAY, 0)} for number in (12, 13)]
    assert speed.database_rows(tmp_path / 'none') is None


def git(folder, *argv, when='2026-12-14T09:00:00+00:00'):
    env = {'GIT_COMMITTER_DATE': when, 'GIT_AUTHOR_DATE': when}
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@e', *argv], cwd=folder, check=True,
                   capture_output=True, env={**os.environ, **env})


def test_commit_rows_from_main_with_their_paths(tmp_path):
    folder = tmp_path / 'repo'
    folder.mkdir()
    git(folder, 'init', '-q', '-b', 'main')
    (folder / 'docs').mkdir()
    (folder / 'docs' / 'a.md').write_text('a', encoding='utf-8')
    (folder / 'b.py').write_text('b', encoding='utf-8')
    git(folder, 'add', '.')
    git(folder, 'commit', '-q', '-m', 'j12: both')
    assert speed.commit_rows(folder) == [{'subject': 'j12: both', 'time': at(MONDAY, 0),
                                          'paths': ['b.py', 'docs/a.md']}]
    assert speed.commit_rows(tmp_path / 'no-repo') is None


def test_speed_json_with_nothing_recorded(tmp_path, capsys, monkeypatch):
    for name in [n for n in sys.modules if n.split('_')[0] == 'testing']:  # loaded anew: what it prints then counts
        monkeypatch.delitem(sys.modules, name)
    project = tmp_path / 'work' / 'demo'
    project.mkdir(parents=True)
    code = speed.run_speed(tmp_path / 'claude', os.environ, NOW, argparse.Namespace(weeks=None, jobs=False, json=True),
                           project=project)
    data = json.loads(capsys.readouterr().out)
    assert code == 0 and data['sources']['database'] is False and data['jobs'] == []
    assert len(data['weeks']) == speed.REPORT_WEEKS
