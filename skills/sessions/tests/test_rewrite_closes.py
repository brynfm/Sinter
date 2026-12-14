"""Whole-state rewrites close only named ids (j478 spec W): a session's backlog payload and the coordinator's queue are
written whole from a read made earlier; a job missing from the saved list stays open, and a peer's change made
between the read and the save stands."""
import dataclasses

import pytest

import sessions
import sessions_handover
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, add, alive, coordinated, coordinator_file, crew, jobs_of,
                     me, project, put_file, request)

LATER = '2026-10-06T20:30:00Z'


def row(root, number):
    return next(found for found in jobs_of(root) if found['id'] == number)


def guns_payload(root):
    """guns's record as a command reads it, its backlog entries carrying their job ids."""
    return sessions._payload(sessions.load_session_files(project(root))[SID_A], SID_A)


def guns_with(root, *jobs):
    """guns (process 100) holding a handover from ships for each title: j1, j2, ..."""
    crew(root)
    put_file(root, SID_A, 'Guns.', backlog=[request(SID_B, 'ships', job=job) for job in jobs], pid=100,
             procStart=str(START + 100))


# -- a session's backlog payload ----------------------------------------------------------------------------------

def test_backlog_entry_with_an_id_never_reinserts(tmp_path, capsys):
    guns_with(tmp_path, 'Fit the gun')
    stale = guns_payload(tmp_path)
    assert [entry['id'] for entry in stale['backlog']] == [1]
    with sessions._writing(project(tmp_path)) as conn:  # a peer closes j1 between the read and the save
        store.close_job(conn, 1, 'done', LATER, 'command')
    sessions.write_session_file(project(tmp_path), stale)
    assert [(found['id'], found['closed_how']) for found in jobs_of(tmp_path)] == [(1, 'done')]
    assert 'j1 skipped' in capsys.readouterr().err


def test_open_handover_missing_from_payload_stays_open(tmp_path):
    guns_with(tmp_path, 'Fit the gun')
    stale = guns_payload(tmp_path)  # a command of guns reads its record: j1 only
    assert add(tmp_path, 'ships', job='Barrels', text='Barrel details.') == 0  # j2 recorded meanwhile
    sessions.write_session_file(project(tmp_path), stale)
    assert row(tmp_path, 1)['closed_at'] is None
    assert row(tmp_path, 2)['closed_at'] is None


def test_backlog_done_closes_the_named_job(tmp_path, capsys):
    guns_with(tmp_path, 'Fit the gun', 'Barrels')
    assert sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'done', number='j1', state_of=alive) == 0
    assert capsys.readouterr().out == 'Done: Fit the gun (from ships). 1 open.\n'
    assert row(tmp_path, 1)['closed_how'] == 'done'
    assert row(tmp_path, 2)['closed_at'] is None


# -- the coordinator's queue --------------------------------------------------------------------------------------

def coordinated_crew(root, **fields):
    """guns, ships and terrain running here; terrain (process 102) is the coordinator."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, **fields)


def queue(root, session, job=None, drop=None, sid=SID_C, pid=102):
    return sessions.run_queue(root, me(root, sid=sid, pid=pid), NOW, session, job=job, drop=drop,
                              state_of=alive, work=job is not None)


def held(root):
    return sessions.load_coordinator(project(root)).data


def test_peer_queue_between_coordinator_read_and_save_stays_open(tmp_path):
    coordinated_crew(tmp_path)
    assert queue(tmp_path, 'guns', 'Sights') == 0  # j1, the coordinator's
    stale = held(tmp_path)  # a coordinator command reads its record
    assert queue(tmp_path, 'ships', 'Hull', sid=SID_A, pid=100) == 0  # guns files j2 for ships meanwhile
    sessions.write_coordinator(project(tmp_path), stale, LATER)  # the coordinator saves the queue it read
    assert row(tmp_path, 2)['closed_at'] is None
    assert [entry['id'] for entry in held(tmp_path)['queue'][SID_B]['items']] == [2]


def test_queue_drop_still_closes(tmp_path, capsys):
    coordinated_crew(tmp_path)
    assert queue(tmp_path, 'guns', 'Sights') == 0
    capsys.readouterr()
    assert queue(tmp_path, 'guns', drop='j1') == 0
    assert capsys.readouterr().out == 'Dropped j1 for guns: Sights.\n'
    assert row(tmp_path, 1)['closed_how'] == 'dropped'
    assert 'queue' not in held(tmp_path)


def test_peer_move_between_coordinator_read_and_save_stays_moved(tmp_path):
    coordinated_crew(tmp_path)
    assert queue(tmp_path, 'guns', 'Sights') == 0  # j1 for guns
    stale = held(tmp_path)
    with sessions._writing(project(tmp_path)) as conn:  # a peer's command moves guns's open work to ships meanwhile
        ships = store.party(conn, SID_B, 'ships')
        assert store.reown_open_jobs(conn, store.key_of(conn, SID_A), ships, LATER, owner_name='ships') == [1]
    sessions.write_coordinator(project(tmp_path), stale, LATER)
    assert (row(tmp_path, 1)['owner'], row(tmp_path, 1)['owner_name']) == (ships, 'ships')
    assert list(held(tmp_path)['queue']) == [SID_B]


def test_peer_retitle_between_coordinator_read_and_save_stays(tmp_path):
    coordinated_crew(tmp_path)
    assert queue(tmp_path, 'guns', 'Sights') == 0
    stale = held(tmp_path)
    with sessions._writing(project(tmp_path)) as conn:  # guns retitles its queued job meanwhile
        store.set_fields(conn, 1, title='Sights: holo')
    sessions.write_coordinator(project(tmp_path), stale, LATER)
    assert row(tmp_path, 1)['title'] == 'Sights: holo'


def test_orphan_key_queued_job_stays_open(tmp_path):
    orphan = {SID_D: {'name': 'gone', 'items': [{'id': 7, 'job': 'Old', 'text': '', 'queued': '2026-09-01T00:00:00Z'}]}}
    coordinated_crew(tmp_path, queue=orphan)  # a key naming no session, its newest item past QUEUE_ORPHAN_DAYS
    assert queue(tmp_path, 'ships', 'Hull') == 0  # a coordinator save: _tidied_queue leaves the orphan key out
    assert row(tmp_path, 7)['closed_at'] is None


# -- fix round 1 ----------------------------------------------------------------------------------------------------

def test_status_job_done_on_a_current_handover_job_closes_it_without_a_skip_line(tmp_path, capsys):
    guns_with(tmp_path, 'Fit the gun')
    with sessions._writing(project(tmp_path)) as conn:  # as go --entry j1 makes it
        store.make_current(conn, 1, LATER)
    assert sessions.run_status(tmp_path, me(tmp_path), NOW, 'Fitting', None, None, job_done=True, state_of=alive) == 0
    assert [(found['id'], found['closed_how']) for found in jobs_of(tmp_path)] == [(1, 'done')]
    assert 'skipped' not in capsys.readouterr().err


def test_a_coordinator_save_refuses_an_added_id_a_job_already_has(tmp_path):
    coordinated_crew(tmp_path)
    assert queue(tmp_path, 'ships', 'Hull', sid=SID_A, pid=100) == 0  # guns files j1 for ships
    before, data = jobs_of(tmp_path), held(tmp_path)
    mine = {SID_A: {'name': 'guns', 'items': [{'id': 1, 'job': 'Sights', 'text': '', 'queued': LATER}]}}
    with pytest.raises(ValueError, match='j1'):
        sessions.write_coordinator(project(tmp_path), {**data, 'queue': mine, 'queueLast': 1}, LATER, added=[1])
    assert jobs_of(tmp_path) == before and held(tmp_path) == data


def test_backlog_done_on_an_entry_with_no_id_refuses(tmp_path, monkeypatch):
    guns_with(tmp_path, 'Fit the gun')
    unnumbered = sessions.Entry(from_name='ships', from_id=SID_B, job='Fit the gun', text='', received='', id=None)
    monkeypatch.setattr(sessions_handover, '_job_ref', lambda *args, **kwargs: unnumbered)
    monkeypatch.setattr(sessions_handover, '_mine', lambda caller, files: (
        dataclasses.replace(files[SID_A], backlog=(unnumbered,)), None))
    with pytest.raises(sessions.Refusal, match='no job number'):
        sessions.run_backlog(tmp_path, me(tmp_path), NOW, 'done', number='j1', state_of=alive)
    assert row(tmp_path, 1)['closed_at'] is None


def test_a_queue_key_takes_its_newest_jobs_name(tmp_path):
    coordinated_crew(tmp_path)
    assert queue(tmp_path, 'guns', 'Sights') == 0  # j1 under guns
    data = held(tmp_path)
    renamed = {SID_A: {'name': 'gunsmith', 'items': [*data['queue'][SID_A]['items'],
                                                      {'id': 2, 'job': 'Barrels', 'text': '', 'queued': LATER}]}}
    sessions.write_coordinator(project(tmp_path), {**data, 'queue': renamed, 'queueLast': 2}, LATER, added=[2])
    assert held(tmp_path)['queue'][SID_A]['name'] == 'gunsmith'
