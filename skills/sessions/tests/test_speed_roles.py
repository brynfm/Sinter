"""speed --roles: test cost per session role. Compute on plain rows; gather from synthetic runs.jsonl and sessions.db
in tmp_path (never the real records or database)."""

import argparse
import json
from datetime import datetime, timedelta, timezone

import sessions_speed as speed
import sessions_speed_roles as roles
import sessions_store as sstore

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
START = NOW - timedelta(days=1)
NOT_MEASURED = {'minutes': None, 'since': None}


def at(minutes):
    return (START + timedelta(minutes=minutes)).strftime('%Y-%m-%dT%H:%M:%SZ')


def run_line(minutes, seconds, session='conv-a', head='h1', target='unit', wait=None):
    line = {'kind': 'run', 'time': at(minutes), 'head': head, 'target': target, 'seconds': seconds,
            'who': {'session': session, 'pid': None}}
    return line if wait is None else {**line, 'turn_wait_s': wait}


def job_line(minutes, job, failed=None, session='conv-a'):
    return {'kind': 'job-run', 'job': job, 'head': 'h1', 'time': at(minutes), 'failed': failed or {},
            'who': {'session': session}}


def report(lines, names=None, place_full=NOT_MEASURED, days=7):
    rows = roles.record_rows(lines)
    return roles.compute_roles(rows['runs'], rows['jobRuns'], rows['pauses'], names, place_full, NOW, days)


def test_units_a_minute_apart_are_one_invocation_five_minutes_two():
    lines = [run_line(0, 60, target='a'), run_line(2, 60, target='b'),  # starts 1 min after a's end: same run
             run_line(8, 120, target='a')]  # starts 5 min after b's end: a new run
    found = report(lines)['totals']
    assert found['testRuns'] == 2
    assert found['testMinutes'] == 5.0  # 0..3 min, then 8..10 min
    assert (found['testMinutesP50'], found['testMinutesP90']) == (2.5, 2.9)
    other_head = report([run_line(0, 60), run_line(2, 60, head='h2')])['totals']
    assert other_head['testRuns'] == 2  # another head is another invocation


def test_a_turn_wait_on_every_target_line_counts_once():
    lines = [run_line(0, 60, target=name, wait=600) for name in ('a', 'b', 'c')]
    found = report(lines)['totals']
    assert found['testRuns'] == 1
    assert found['turnWaitMinutes'] == 10.0
    assert found['testMinutes'] == 11.0  # 1 min wall + the 10 min wait once


def test_a_former_id_maps_to_its_role(tmp_path):
    project = tmp_path / 'work' / 'demo'
    conn = sstore.connect(project / '.claude' / 'session-roles' / 'sessions.db')
    sstore.begin_write(conn)
    sstore.create(conn)
    conn.execute("INSERT INTO sessions (id, conversation_id, name) VALUES (1, 'conv-now', 'dev')")
    conn.execute("INSERT INTO sessions (id, conversation_id) VALUES (2, 'conv-nameless')")
    conn.execute("INSERT INTO former_ids (conversation_id, session, position) VALUES ('conv-old', 1, 0)")
    sstore.commit(conn)
    conn.close()
    names = roles.role_names(project)
    assert names == {'conv-now': 'dev', 'conv-old': 'dev'}
    found = report([run_line(0, 60, session='conv-old'), run_line(30, 60, session='conv-now'),
                    run_line(60, 60, session='conv-nameless'), run_line(90, 60, session='conv-stranger')], names)
    assert [(row['role'], row['testRuns']) for row in found['roles']] == [('dev', 2), ('unregistered', 2)]
    assert roles.role_names(tmp_path / 'none') is None


def test_first_job_run_failure_share_and_pauses_by_reason():
    lines = [job_line(-3 * 24 * 60, 'j1', failed={'unit': ['t']}),  # j1's first run: before the window
             job_line(10, 'j1'),
             job_line(20, 'j2', failed={'unit': ['t']}), job_line(30, 'j2'),
             job_line(40, 'j3'),
             {'kind': 'paused', 'time': at(50), 'unit': 'unit', 'reason': 'test turn held (conv-b)', 'who': {}},
             {'kind': 'paused', 'time': at(55), 'unit': 'unit', 'reason': 'test turn held (conv-c)', 'who': {}},
             {'kind': 'paused', 'time': at(56), 'unit': 'unit', 'reason': 'memory', 'who': {}},
             {'kind': 'paused', 'time': at(57), 'unit': 'unit', 'reason': 'memory: 2.71 GiB free, one worker', 'who': {}},
             {'kind': 'paused', 'time': at(58), 'unit': 'unit', 'reason': 'Busy: CPU at 97.7%. Hold costly work', 'who': {}},
             {'kind': 'paused', 'time': at(59), 'unit': 'unit', 'reason': 'Busy: CPU at 90%. Hold costly work', 'who': {}}]
    found = report(lines, days=2)
    totals = found['totals']
    assert (totals['jobRuns'], totals['jobs']) == (4, 3)
    assert totals['firstRunFailedShare'] == 0.5  # j2 failed first, j3 passed; j1's first run lies outside
    assert totals['pauses'] == {'test turn held': 2, 'memory': 2, 'Busy: CPU': 2}  # readings never split a kind
    assert [row['role'] for row in found['roles']] == ['unregistered']


def test_place_full_not_measured_or_measured_only_while_advance_ran():
    assert report([])['placeFullNote'] == 'not measured'
    young = report([], place_full={'minutes': 12.0, 'since': NOW - timedelta(hours=3)})
    assert (young['placeFullMinutes'], young['placeFullNote']) == (12.0, 'measured only while advance ran')
    week = report([], place_full={'minutes': 30.0, 'since': NOW - timedelta(days=8)})
    assert (week['placeFullMinutes'], week['placeFullNote']) == (30.0, None)
    assert any(line.startswith('Places full: 30 min in 7 days') for line in roles.format_roles(week))


def test_no_record_folder_means_tests_unknown_and_exit_0(tmp_path, monkeypatch, capsys):
    project = tmp_path / 'work' / 'demo'
    project.mkdir(parents=True)
    monkeypatch.setattr(roles, 'record_folder', lambda project, env: None)
    args = argparse.Namespace(weeks=None, jobs=False, json=True, roles=True, days=None)
    assert speed.run_speed(tmp_path / 'claude', {}, NOW, args, project=project) == 0
    data = json.loads(capsys.readouterr().out)
    assert data['sources'] == {'runs': False, 'database': False} and data['roles'] == []
    assert data['totals']['testMinutes'] is None and data['placeFullNote'] == 'not measured'
    assert data['days'] == roles.ROLES_DAYS
    assert roles.run_speed_roles(project, {}, NOW, 3, False) == 0
    assert 'Tests unknown: no test record of this project.' in capsys.readouterr().out
