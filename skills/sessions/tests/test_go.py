"""Tests for `go`: whether a session may start other work now, answered in the design's order (spec §4.7)."""
import dataclasses
import json
import shutil
import threading
from datetime import timedelta

import pytest

import sessions
import sessions_coordination
import sessions_decisions
import sessions_files
import sessions_go
import sessions_gpu as gpu
import sessions_pi_server
import sessions_store as store
from helpers import (DECISION_HEADER, NOW, SID_A, SID_B, SID_C, SID_D, START, alive, cli, coordinated,
                     coordinator_file, crew, decision_note, drop_coordinator, jobs_of, me, no_record, project, put_file,
                     read_coordinator, read_file, refuse_database, request, triaged, wait_on, write_record)
from sessions import State
from sessions_base import WriteFailed
from sessions_busy import MACHINE_BUSY

DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
GRANT = {'name': 'guns', 'count': 3, 'tasks': 'attachments tasks 5-7', 'granted': '2026-10-06T13:00:00Z', 'pid': 100,
         'procStart': str(START + 100)}


def paced(root, day=DAY, grants=None, stamps=None):
    """guns, ships and terrain running here, terrain (process 102) the coordinator, with its day and grants. `stamps`:
    the record's triage stamps; None: each session triaged (j478 T: go's other rules, not triage first)."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, day=day, grants=grants or {},
                     triage=triaged() if stamps is None else stamps)


def go(root, task=None, entry=None, sid=SID_A, pid=100, states=None, needs=None):
    states = states or {}
    return sessions.run_go(root, me(root, sid=sid, pid=pid), NOW, task, entry,
                           state_of=lambda p, start: states.get(p, State.RUNNING), needs=needs)


def test_go_without_a_coordinator_says_go_and_writes_nothing(tmp_path, capsys):
    crew(tmp_path)
    assert go(tmp_path, 'attachments task 5') == 0
    coordinator_file(tmp_path, SID_C, 102, START + 102)  # a role file, but no section in the agreement
    assert go(tmp_path, 'attachments task 5') == 0
    drop_coordinator(tmp_path)
    coordinated(tmp_path)  # the section, but no session has taken the role
    assert go(tmp_path, 'attachments task 5') == 0
    assert capsys.readouterr().out == 'Go (no coordinator here).\n' * 3 and no_record(tmp_path)


def test_the_coordinator_itself_always_goes(tmp_path, capsys):
    paced(tmp_path, day=None)
    assert go(tmp_path, 'read the board', sid=SID_C, pid=102) == 0
    assert capsys.readouterr().out == 'Go (you are the coordinator).\n' and no_record(tmp_path, SID_C)


def test_a_handover_started_by_its_title_keeps_its_sender(tmp_path, capsys):  # stage 4 review: as --entry does
    paced(tmp_path, day={**DAY, 'closed': '2026-10-06T18:00:00Z'})
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')])
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    assert go(tmp_path, task='Fit the craft guns.') == 0
    assert capsys.readouterr().out == 'Go: ships is waiting on this. Think which of your skills fit it, then start.\n'


def test_work_its_running_sender_waits_on_goes_with_the_day_closed_and_is_recorded_as_a_wait(tmp_path, capsys):
    paced(tmp_path, day={**DAY, 'closed': '2026-10-06T18:00:00Z'})
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')],
             status={'doing': '', 'next': ['fit the craft guns', 'task 9'], 'stuck': '', 'at': '2026-10-06T19:00:00Z'},
             starts=[{'day': '2026-10-05T09:00:00Z', 'task': 'yesterday', 'at': '2026-10-05T10:00:00Z', 'by': 'wait'}])
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    assert go(tmp_path, entry='j1') == 0
    assert capsys.readouterr().out == 'Go: ships is waiting on this. Think which of your skills fit it, then start.\n'
    data = read_file(tmp_path)
    assert data['starts'] == [{'day': '2026-10-06T09:00:00Z', 'task': 'fit the craft guns',
                               'at': '2026-10-06T20:00:00Z', 'by': 'wait'}]
    assert data['status'] == {'doing': 'fit the craft guns', 'next': ['task 9'], 'stuck': '',
                              'at': '2026-10-06T20:00:00Z'}


def test_go_refuses_a_parked_session_before_the_wait_rule(tmp_path, capsys):
    paced(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, parks={SID_A: {
        'by': 'coordinator', 'since': '2026-10-06T19:30:00Z', 'until': None, 'reason': 'waits for review'}})
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')],
             status={'doing': '', 'next': ['fit the craft guns'], 'stuck': '', 'at': '2026-10-06T19:00:00Z'})
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    assert go(tmp_path, entry='j1') == sessions.STOP
    since = sessions._clock('2026-10-06T19:30:00Z')
    assert capsys.readouterr().out == (f"Not cleared: parked since {since} (waits for review), by coordinator. Your "
                                       "own user's requests go ahead.\n")
    assert read_file(tmp_path).get('starts') in (None, [])  # nothing started


def test_a_sender_waiting_through_another_session_counts_too(tmp_path, capsys):
    paced(tmp_path)
    write_record(tmp_path, 103, SID_D)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_D, 'UI', job='draw the ammo counter')])
    put_file(tmp_path, SID_D, 'UI.', waiting=wait_on(SID_B, 'ships', job='a panel'))
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='the guns'))
    assert go(tmp_path, entry='j1') == 0
    assert capsys.readouterr().out == f'Go: {SID_D[:8]} is waiting on this. Think which of your skills fit it, then start.\n'


def test_cleared_work_goes_until_its_grant_is_spent_then_the_batch_is_used_up(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT})
    assert [go(tmp_path, f'attachments task {n}') for n in (5, 6, 7, 8)] == [0, 0, 0, 3]
    assert capsys.readouterr().out == ('Go: 2 more cleared after this one. Think which of your skills fit it, then start.\nGo: 1 more cleared after this one. Think which of your skills fit it, then start.\n'
                                       'Go: this is the last one cleared. Think which of your skills fit it, then start.\n'
                                       'Batch used up: send terrain one line (done, next, more?) and stop.\n')
    data = read_file(tmp_path)
    assert [start['task'] for start in data['starts']] == [f'attachments task {n}' for n in (5, 6, 7)]
    assert {(start['day'], start['by'], start['grant']) for start in data['starts']} == {
        ('2026-10-06T09:00:00Z', 'grant', '2026-10-06T13:00:00Z')}
    assert data['status']['doing'] == 'attachments task 7'


@pytest.mark.parametrize('waited', [False, True])
def test_a_grant_a_day_roll_carried_is_not_filled_up_again(tmp_path, capsys, waited):
    """Fault: the first start of the new day, granted or waited for, drops what the grant paid for the day before."""
    paced(tmp_path, grants={SID_A: {**GRANT, 'granted': '2026-10-05T13:00:00Z'}})
    spent = [{'day': '2026-10-05T09:00:00Z', 'task': f'attachments task {n}', 'at': '2026-10-05T14:00:00Z', 'by': 'grant',
              'grant': stamp} for n, stamp in ((3, '2026-10-05T10:00:00Z'), (5, '2026-10-05T13:00:00Z'))]
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')], starts=spent)
    put_file(tmp_path, SID_B, 'Craft.', **({'waiting': wait_on(SID_A, 'guns', job='fit the craft guns')} if waited else {}))
    if waited:
        assert go(tmp_path, entry='j1') == 0
    assert [go(tmp_path, f'attachments task {n}') for n in (6, 7, 8)] == [0, 0, 3]
    assert [start['task'] for start in read_file(tmp_path)['starts']] == [
        'attachments task 5', *(['fit the craft guns'] if waited else []), 'attachments task 6', 'attachments task 7']


def test_cleared_work_goes_on_after_the_coordinator_closes_then_go_says_to_tell_the_user(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: {**GRANT, 'count': 1}})
    gone = {102: State.GONE}
    assert go(tmp_path, 'attachments task 5', states=gone) == 0
    assert go(tmp_path, 'attachments task 6', states=gone) == 3
    stopped, why = capsys.readouterr().out.splitlines()[-2:]
    assert stopped == 'The coordinator is not running: tell Robin in one line and stop.' and 'its chat is closed' in why


def test_with_no_day_open_or_the_day_closed_work_waits(tmp_path, capsys):
    paced(tmp_path, day=None, grants={SID_A: GRANT})
    assert go(tmp_path, 'attachments task 5') == 3
    paced(tmp_path, day={**DAY, 'closed': '2026-10-06T18:00:00Z'}, grants={SID_A: GRANT})
    assert go(tmp_path, 'attachments task 5') == 3
    assert capsys.readouterr().out == 'Not cleared: no day is open. Write your status line and stop.\n' * 2
    assert no_record(tmp_path)


def test_work_with_no_grant_waits_for_the_coordinator(tmp_path, capsys):
    paced(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='paint the hull')])
    assert go(tmp_path, entry='j1') == 3  # ships waits on no one
    assert capsys.readouterr().out == ('Not cleared: this waits for the coordinator, who sees it on the board. If it told '
                                       'you to go, no grant is on record, and this decides: send it one line. '
                                       'Write your status line and stop.\n')


def test_a_grant_is_found_after_clear_and_a_write_by_its_process(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT})
    write_record(tmp_path, 100, SID_D)  # guns (process 100) ran /clear: it is now conversation D
    sessions.run_status(tmp_path, me(tmp_path, sid=SID_D), NOW, 'reading the plan', None, None, state_of=alive)
    capsys.readouterr()
    assert go(tmp_path, 'attachments task 5', sid=SID_D) == 0
    assert capsys.readouterr().out == 'Go: 2 more cleared after this one. Think which of your skills fit it, then start.\n'


def test_a_sender_that_has_closed_no_longer_counts_as_waiting(tmp_path, capsys):
    paced(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')])
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    assert go(tmp_path, entry='j1', states={101: State.GONE}) == 3
    assert capsys.readouterr().out.startswith('Not cleared: this waits for the coordinator')


def test_go_run_again_for_the_task_already_started_spends_nothing(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT})
    assert go(tmp_path, 'attachments task 5') == 0
    assert go(tmp_path, 'attachments task 5') == 0  # run again, after a compaction say
    assert capsys.readouterr().out == ('Go: 2 more cleared after this one. Think which of your skills fit it, then start.\n'
                                       'Go (already started: attachments task 5).\n')
    assert len(read_file(tmp_path)['starts']) == 1


def test_go_without_the_records_says_to_tell_the_user_and_stop(tmp_path):
    paced(tmp_path, grants={SID_A: GRANT})
    shutil.rmtree(tmp_path / 'sessions')  # Claude Code's records cannot be read
    with pytest.raises(sessions.Refusal, match='go cannot say whether this task may start: tell the user'):
        go(tmp_path, 'attachments task 5')


def test_go_entry_must_name_an_entry_this_session_holds(tmp_path):
    paced(tmp_path)
    with pytest.raises(sessions.Refusal, match='You have no open j1'):
        go(tmp_path, entry='j1')


def test_a_start_the_busy_database_refuses_is_not_go(tmp_path, monkeypatch):
    paced(tmp_path, grants={SID_A: GRANT})
    refuse_database(monkeypatch)
    with pytest.raises(store.StoreBusy):
        go(tmp_path, 'attachments task 5')
    assert no_record(tmp_path)


def test_a_waiting_sender_that_ran_clear_still_lets_its_request_go(tmp_path, capsys):
    paced(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')])
    put_file(tmp_path, SID_B, 'Craft.', pid=101, procStart=str(START + 101),
             waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    write_record(tmp_path, 101, SID_D)  # ships (process 101) ran /clear: it is now conversation D, its file still B's
    assert go(tmp_path, entry='j1') == 0
    assert capsys.readouterr().out.endswith(' is waiting on this. Think which of your skills fit it, then start.\n')


def test_a_waiting_sender_that_ran_clear_and_wrote_still_lets_its_request_go(tmp_path, capsys):
    paced(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')])
    put_file(tmp_path, SID_B, 'Craft.', pid=101, procStart=str(START + 101),
             waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    write_record(tmp_path, 101, SID_D)  # ships ran /clear, then wrote its status line under its new id
    sessions.run_status(tmp_path, me(tmp_path, sid=SID_D, pid=101), NOW, 'waiting on guns', None, None,
                        state_of=alive)
    capsys.readouterr()
    assert go(tmp_path, entry='j1') == 0
    assert capsys.readouterr().out.endswith(' is waiting on this. Think which of your skills fit it, then start.\n')


def test_a_receiver_that_ran_clear_and_wrote_still_takes_the_request_its_sender_waits_on(tmp_path, capsys):
    paced(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', pid=100, procStart=str(START + 100),
             backlog=[request(SID_B, 'ships', job='fit the craft guns')])
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    write_record(tmp_path, 100, SID_D)  # guns (process 100) ran /clear: it is now conversation D
    sessions.run_status(tmp_path, me(tmp_path, sid=SID_D), NOW, 'reading the plan', None, None, state_of=alive)
    capsys.readouterr()
    assert go(tmp_path, entry='j1', sid=SID_D) == 0
    assert capsys.readouterr().out == 'Go: ships is waiting on this. Think which of your skills fit it, then start.\n'


def test_starts_made_with_no_day_on_file_keep_only_the_newest_five(tmp_path):
    paced(tmp_path, day=None)
    old = [{'day': '', 'task': f'task {n}', 'at': '2026-10-06T10:00:00Z', 'by': 'wait'} for n in range(5)]
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')], starts=old)
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    assert go(tmp_path, entry='j1') == 0
    assert [start['task'] for start in read_file(tmp_path)['starts']] == [
        'task 1', 'task 2', 'task 3', 'task 4', 'fit the craft guns']


def test_a_start_takes_its_task_off_next_wherever_it_stood_and_clears_a_stuck_line(tmp_path):
    # Board truth §2 (character's handover 1): the board showed a finished task as current and a cleared question
    # as stuck.
    paced(tmp_path, grants={SID_A: GRANT})
    put_file(tmp_path, SID_A, 'Weapons.', status={'doing': 'attachments task 4',
                                                  'next': ['task 9', 'attachments task 5', 'task 10'],
                                                  'stuck': 'which map?', 'stuckOn': 'user',
                                                  'at': '2026-10-06T19:00:00Z'})
    assert go(tmp_path, 'attachments task 5') == 0
    assert read_file(tmp_path)['status'] == {'doing': 'attachments task 5', 'next': ['task 9', 'task 10'],
                                             'stuck': '', 'at': '2026-10-06T20:00:00Z'}


def test_go_again_for_a_task_already_started_clears_its_stuck_line_and_spends_nothing(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT})
    go(tmp_path, 'attachments task 5')
    sessions.run_status(tmp_path, me(tmp_path), NOW, None, None, 'which map?', 'user', state_of=alive)
    assert go(tmp_path, 'attachments task 5') == 0
    data = read_file(tmp_path)
    assert (data['status']['stuck'], 'stuckOn' in data['status'], len(data['starts'])) == ('', False, 1)
    assert capsys.readouterr().out.endswith('Go (already started: attachments task 5).\n')


def test_go_again_after_the_status_line_was_reworded_spends_nothing(tmp_path, capsys):
    # j150 (bots j123, 10-16): a reload, a status line in the session's own words, then go --entry again: one task.
    paced(tmp_path, grants={SID_A: GRANT})
    sessions.run_status(tmp_path, me(tmp_path), NOW, None, ['Sights'], None, state_of=alive)
    assert go(tmp_path, entry='j1') == 0
    sessions.run_status(tmp_path, me(tmp_path), NOW, 'Sights: step 3 of 5, the reticle', None, None, state_of=alive)
    capsys.readouterr()
    assert go(tmp_path, entry='j1') == 0
    assert capsys.readouterr().out == 'Go (already started: Sights).\n'
    assert len(read_file(tmp_path)['starts']) == 1


def test_batch_used_up_names_the_open_job_started_today(tmp_path, capsys):
    # j168 (turrets j160 -> j165, 10-16): the rest of the current job listed as a next task became a job of its own,
    # and go for it after a pause said only "Batch used up".
    paced(tmp_path, grants={SID_A: {**GRANT, 'count': 1}})
    sessions.run_status(tmp_path, me(tmp_path), NOW, None, ['Part A final'], None, state_of=alive)
    assert go(tmp_path, entry='j1') == 0
    sessions.run_status(tmp_path, me(tmp_path), NOW, None, ['build + verify fixes'], None, state_of=alive)
    capsys.readouterr()
    assert go(tmp_path, entry='j2') == sessions.STOP
    assert capsys.readouterr().out == (
        'Batch used up. j1 (Part A final), your current job, started today and is still open: to carry on with it, '
        'go --entry j1 (spends nothing), and job j2 drop if j2 is part of it. Else send terrain one line (done, next, '
        'more?) and stop.\n')
    assert go(tmp_path, entry='j1') == 0
    assert capsys.readouterr().out == 'Go (already started: Part A final).\n'


def test_go_for_a_job_the_grant_does_not_name_stops_and_spends_nothing(tmp_path, capsys):
    # j199 (sound, 10-17): go --entry j169 answered Go under a grant for j187 and used up the batch before it.
    paced(tmp_path, grants={SID_A: {**GRANT, 'count': 1, 'tasks': 'j2 (Paint it), task 1'}})
    sessions.run_status(tmp_path, me(tmp_path), NOW, None, ['Fit the gun', 'Paint it'], None, state_of=alive)
    capsys.readouterr()
    assert go(tmp_path, entry='j1') == sessions.STOP
    assert capsys.readouterr().out == ('Not cleared: your grant is for j2, not j1: go --entry j2, or send terrain '
                                       'one line (j1 next?) and stop.\n')
    assert read_file(tmp_path).get('starts', []) == []
    assert go(tmp_path, entry='j2') == 0
    assert capsys.readouterr().out == 'Go: this is the last one cleared. Think which of your skills fit it, then start.\n'


@pytest.mark.parametrize('current, task', [(False, 'j1'), (True, 'j1'), (True, 'j1: first step')])
def test_go_task_cannot_spend_a_grant_after_clearance_is_lost(tmp_path, current, task):
    paced(tmp_path)
    put_file(tmp_path, SID_A, 'Guns.')
    boss = me(tmp_path, sid=SID_C, pid=102)
    stamp = sessions._stamp(NOW)
    with sessions._writing(project(tmp_path)) as conn:
        owner = store.party(conn, SID_A, 'guns')
        assert store.file_external(conn, owner, 'pi:scout', 'Survey', 'Details', stamp) == 1
        assert store.clear_external(conn, 1, stamp)
        if current:
            store.new_job(conn, owner, 'Current', 'intake', stamp, 'command', current=True)
    assert sessions.run_plan(tmp_path, boss, NOW, 'add', 'guns', 1, 'j1', state_of=alive) == 0
    assert sessions.run_advance(tmp_path, boss, NOW, state_of=alive) == 0
    assert read_coordinator(tmp_path)['grants'][SID_A]['tasks'] == 'j1'
    with sessions._writing(project(tmp_path)) as conn:
        conn.execute('UPDATE jobs SET cleared_by = NULL WHERE id = 1')
    before = read_file(tmp_path), jobs_of(tmp_path)
    with pytest.raises(sessions.Refusal, match='You have no open j1'):
        go(tmp_path, entry='j1')
    with pytest.raises(sessions.Refusal, match='You have no open j1'):
        go(tmp_path, task=task)
    assert (read_file(tmp_path), jobs_of(tmp_path)) == before


def test_go_task_preserves_words_and_resolves_a_leading_handle(tmp_path):
    named_grant(tmp_path, 'j1, j2', count=3)
    assert go(tmp_path, task='Check the notes about j99') == 0
    assert go(tmp_path, task='j2: first step') == 0
    assert [s['task'] for s in read_file(tmp_path)['starts']] == ['Check the notes about j99', 'Paint it']
    assert [job['id'] for job in jobs_of(tmp_path) if job['current']] == [2]


def test_go_for_a_task_the_grant_does_not_name_leaves_each_named_job_its_start(tmp_path, capsys):
    named_grant(tmp_path, 'j1, j2', count=3)
    assert go(tmp_path, task='Check the notes') == 0
    capsys.readouterr()
    assert go(tmp_path, task='Deploy the shop') == sessions.STOP
    assert capsys.readouterr().out.startswith('Not cleared: what is left of your grant is for j1, j2, and this names none.')
    assert go(tmp_path, entry='j1') == 0
    capsys.readouterr()
    assert go(tmp_path, task='Deploy the shop') == sessions.STOP
    assert 'for j2, and this' in capsys.readouterr().out
    assert go(tmp_path, entry='j2') == 0


def test_go_for_a_job_under_a_grant_naming_no_jobs_goes(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: {**GRANT, 'count': 1, 'tasks': 'one job (jobs list empty)'}})
    sessions.run_status(tmp_path, me(tmp_path), NOW, None, ['Fit the gun'], None, state_of=alive)
    capsys.readouterr()
    assert go(tmp_path, entry='j1') == 0
    assert capsys.readouterr().out == 'Go: this is the last one cleared. Think which of your skills fit it, then start.\n'


def named_grant(tmp_path, tasks, count=3, jobs=('Fit the gun', 'Paint it', 'Wire it')):
    paced(tmp_path, grants={SID_A: {**GRANT, 'count': count, 'tasks': tasks}})
    sessions.run_status(tmp_path, me(tmp_path), NOW, None, list(jobs), None, state_of=alive)


@pytest.mark.parametrize('tasks, starting, following', [('j1, j2', 'j1', 'j2'), ('j2, j1', 'j2', 'j1')])
def test_go_names_the_next_granted_job(tmp_path, capsys, tasks, starting, following):
    # j55 D6: the grant's order, first after the job starting. Both orders.
    named_grant(tmp_path, tasks, count=2)
    capsys.readouterr()
    assert go(tmp_path, entry=starting) == 0
    assert capsys.readouterr().out == (f'Go: 1 more cleared after this one (next: go --entry {following}). '
                                       'Think which of your skills fit it, then start.\n')


def test_go_skips_a_next_granted_job_that_is_closed_or_started(tmp_path, capsys):
    named_grant(tmp_path, 'j1, j2, j3, j4', count=4, jobs=('Fit the gun', 'Paint it', 'Wire it', 'Test it'))
    assert go(tmp_path, entry='j2') == 0  # j2 started
    capsys.readouterr()
    assert sessions.main(['job', 'j3', 'done'], me(tmp_path), NOW) == 0  # j3 closed
    capsys.readouterr()
    assert go(tmp_path, entry='j1') == 0
    assert capsys.readouterr().out == ('Go: 2 more cleared after this one (next: go --entry j4). '  # 4, less j2 and j1
                                       'Think which of your skills fit it, then start.\n')


def test_go_names_no_next_job_when_none_is_left_after_this_one(tmp_path, capsys):
    named_grant(tmp_path, 'j2, j1', count=2)
    capsys.readouterr()
    assert go(tmp_path, entry='j1') == 0  # j1 is last in the grant's order
    assert capsys.readouterr().out == 'Go: 1 more cleared after this one. Think which of your skills fit it, then start.\n'


def test_count_only_grant_text_unchanged(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: {**GRANT, 'count': 2, 'tasks': 'one job (jobs list empty)'}})
    sessions.run_status(tmp_path, me(tmp_path), NOW, None, ['Fit the gun', 'Paint it'], None, state_of=alive)
    capsys.readouterr()
    assert go(tmp_path, entry='j1') == 0
    assert capsys.readouterr().out == 'Go: 1 more cleared after this one. Think which of your skills fit it, then start.\n'


# -- projects: a held task (spec 2026-10-16 "After", P1) -----------------------------------------------------------------

def held_setting(root, coordinator=True):
    """ships's j1 VLAN; guns's j2 Vault VM, current, which comes after j1."""
    if coordinator:
        paced(root)
    else:
        crew(root)
    assert sessions.run_job(root, me(root, sid=SID_B, pid=101), NOW, ['new', 'VLAN']) == 0
    assert sessions.run_job(root, me(root), NOW, ['new', 'Vault VM']) == 0
    assert sessions.run_job(root, me(root), NOW, ['j2'], after=['j1']) == 0


HELD_STOP = ('STOP: j2 comes after j1 (ships, intake), still open. Start another task; to start it anyway, the user '
             'says so and you run job j2 current.\n')


def test_go_entry_refuses_a_held_task(tmp_path, capsys):
    held_setting(tmp_path)
    capsys.readouterr()
    assert go(tmp_path, entry='j2') == sessions.STOP
    assert capsys.readouterr().out == HELD_STOP


def test_go_task_by_title_refuses_a_held_task(tmp_path, capsys):
    held_setting(tmp_path)
    capsys.readouterr()
    assert go(tmp_path, 'Vault VM') == sessions.STOP
    assert capsys.readouterr().out == HELD_STOP


def test_a_held_task_is_refused_with_no_coordinator_too(tmp_path, capsys):
    held_setting(tmp_path, coordinator=False)
    capsys.readouterr()
    assert go(tmp_path, entry='j2') == sessions.STOP
    assert capsys.readouterr().out == HELD_STOP


def test_job_current_starts_a_held_task_with_a_note(tmp_path, capsys):
    held_setting(tmp_path, coordinator=False)
    assert sessions.run_job(tmp_path, me(tmp_path), NOW, ['new', 'Other']) == 0
    capsys.readouterr()
    assert sessions.run_job(tmp_path, me(tmp_path), NOW, ['j2', 'current']) == 0
    found = capsys.readouterr()
    assert found.out == 'j2 is your current job: Vault VM.\n'
    assert 'j2 comes after j1, still open' in found.err


@pytest.mark.parametrize('how', ['done', 'drop'])
def test_closing_the_target_releases_the_hold(tmp_path, capsys, how):
    held_setting(tmp_path, coordinator=False)
    assert sessions.run_job(tmp_path, me(tmp_path, sid=SID_B, pid=101), NOW, ['j1', how]) == 0
    capsys.readouterr()
    assert go(tmp_path, entry='j2') == 0
    assert capsys.readouterr().out == 'Go (no coordinator here).\n'


# -- a task of a dropped project (analysis and design spec, review I15) -------------------------------------------------

def dropped_setting(root, coordinator=True, how='drop'):
    """guns's p1 Vault and its j1 Vault VM, current; p1 then dropped (or done --anyway)."""
    if coordinator:
        paced(root)
    else:
        crew(root)
    running = lambda pid, start: State.RUNNING  # noqa: E731
    assert sessions.run_project(root, me(root), NOW, ['new', 'Vault'], state_of=running) == 0
    assert sessions.run_job(root, me(root), NOW, ['new', 'Vault VM']) == 0
    assert sessions.run_job(root, me(root), NOW, [], project='p1') == 0
    assert sessions.run_project(root, me(root), NOW, ['p1', how], anyway=how == 'done', state_of=running) == 0


DROPPED_STOP = 'STOP: j1 is in p1, dropped. Ask the user: drop it (job j1 drop) or unlink it (job j1 --project none).\n'


def test_go_entry_refuses_a_task_of_a_dropped_project(tmp_path, capsys):
    dropped_setting(tmp_path)
    capsys.readouterr()
    assert go(tmp_path, entry='j1') == sessions.STOP
    assert capsys.readouterr().out == DROPPED_STOP


def test_go_task_by_title_refuses_a_task_of_a_dropped_project(tmp_path, capsys):
    dropped_setting(tmp_path)
    capsys.readouterr()
    assert go(tmp_path, 'Vault VM') == sessions.STOP
    assert capsys.readouterr().out == DROPPED_STOP


def test_a_dropped_projects_task_is_refused_with_no_coordinator_too(tmp_path, capsys):
    dropped_setting(tmp_path, coordinator=False)
    capsys.readouterr()
    assert go(tmp_path, entry='j1') == sessions.STOP
    assert capsys.readouterr().out == DROPPED_STOP


def test_a_task_of_a_project_done_anyway_is_not_stopped(tmp_path, capsys):
    dropped_setting(tmp_path, coordinator=False, how='done')
    capsys.readouterr()
    assert go(tmp_path, entry='j1') == 0
    assert 'dropped' not in capsys.readouterr().out


def test_job_current_starts_a_dropped_projects_task(tmp_path, capsys):
    dropped_setting(tmp_path, coordinator=False)
    assert sessions.run_job(tmp_path, me(tmp_path), NOW, ['new', 'Other']) == 0
    capsys.readouterr()
    assert sessions.run_job(tmp_path, me(tmp_path), NOW, ['j1', 'current']) == 0
    assert capsys.readouterr().out == 'j1 is your current job: Vault VM.\n'


PARKED = {SID_A: {'by': 'coordinator', 'since': '2026-10-06T19:30:00Z', 'until': None, 'reason': 'waits for review'}}


def test_go_refuses_a_parked_session_before_the_pause_rule(tmp_path, capsys):
    # j55 final T2-M1: a parked session in a paused day hears it is parked, not paused.
    paced(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day={**DAY, 'pausedUntil': '2026-10-07T00:00:00Z',
                                                             'pauseReason': 'usage'}, parks=PARKED)
    assert go(tmp_path, 'attachments task 5') == sessions.STOP
    assert capsys.readouterr().out.startswith('Not cleared: parked since ')


def test_go_for_a_task_already_started_still_passes_while_parked(tmp_path, capsys):
    # j55 final T2-M1: a resume spends nothing; the park stops new work only.
    paced(tmp_path, grants={SID_A: GRANT})
    assert go(tmp_path, 'attachments task 5') == 0
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, parks=PARKED, triage=triaged())
    capsys.readouterr()
    assert go(tmp_path, 'attachments task 5') == 0
    assert capsys.readouterr().out == 'Go (already started: attachments task 5).\n'
    assert go(tmp_path, 'attachments task 6') == sessions.STOP


def test_go_for_a_task_already_started_stops_once_the_park_ends(tmp_path, capsys):
    # j300 m1 ruling: `park --off` drops the park and its release stamp, so nothing stored tells the park's take-back
    # from the coordinator's; the started task waits for a re-grant (`plan add`) like any taken-back grant.
    paced(tmp_path, grants={SID_A: GRANT})
    assert go(tmp_path, 'attachments task 5') == 0
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, parks=PARKED, triage=triaged())
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, triage=triaged())  # park lifted: grant taken back
    capsys.readouterr()
    assert go(tmp_path, 'attachments task 5') == sessions.STOP


# -- decisions (j194 D4): go prints the owner's matching decisions after the start, never changing its answer --------

GO_LINE = 'Go: 2 more cleared after this one. Think which of your skills fit it, then start.'


def test_go_prints_hits_after_the_start_is_written(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT})
    path = decision_note(project(tmp_path))
    assert go(tmp_path, 'Redraw the logo') == 0
    out = capsys.readouterr().out.splitlines()
    assert out[:2] == [GO_LINE, DECISION_HEADER] and len(out) == 3 and out[2].startswith(f'{path} -- ')
    assert [start['task'] for start in read_file(tmp_path)['starts']] == ['Redraw the logo']


def test_go_already_started_prints_hits(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT})
    path = decision_note(project(tmp_path))
    go(tmp_path, 'Redraw the logo')
    capsys.readouterr()
    assert go(tmp_path, 'Redraw the logo') == 0
    out = capsys.readouterr().out.splitlines()
    assert out[:2] == ['Go (already started: Redraw the logo).', DECISION_HEADER] and out[2].startswith(f'{path} -- ')


def test_go_result_unchanged_on_a_knowledge_error(tmp_path, capsys, monkeypatch):
    paced(tmp_path, grants={SID_A: GRANT})
    decision_note(project(tmp_path))
    broken = tmp_path / 'broken'
    broken.mkdir()
    (broken / 'knowledge.py').write_text('', encoding='utf-8')
    (broken / 'knowledge_search.py').write_text('def find_decisions(root, words):\n    raise OSError("disk")\n',
                                               encoding='utf-8')
    monkeypatch.setattr(sessions_decisions, 'KNOWLEDGE_CANDIDATES', [lambda env: broken / 'knowledge.py'])
    assert go(tmp_path, 'Redraw the logo') == 0
    assert capsys.readouterr().out == GO_LINE + '\n'
    assert [start['task'] for start in read_file(tmp_path)['starts']] == ['Redraw the logo']


def test_go_start_is_committed_when_the_lookup_raises(tmp_path, capsys, monkeypatch):
    # j194 final review M4: the lookup runs after the command's commit, outside its write transaction
    paced(tmp_path, grants={SID_A: GRANT})
    decision_note(project(tmp_path))
    held = []

    def lookup(project_folder, env, words):
        held.append(sessions_files._WRITES)
        raise RuntimeError('lookup broke')

    monkeypatch.setattr(sessions_decisions, 'decision_lines', lookup)
    assert sessions_files._in_scope(lambda: go(tmp_path, 'Redraw the logo')) == 0
    assert held == [None]  # no write transaction open while it ran
    assert capsys.readouterr().out == GO_LINE + '\n'
    assert [start['task'] for start in read_file(tmp_path)['starts']] == ['Redraw the logo']


def test_go_in_a_project_without_a_library_prints_as_before(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT})
    assert go(tmp_path, 'Redraw the logo') == 0
    assert capsys.readouterr().out == GO_LINE + '\n'
    assert not (project(tmp_path) / 'docs').exists()


# -- a workspace session is told its repository (j225) --------------------------------------------------------------

REPO_TAIL = ': cd there before git, testing.py, knowledge.py or backup.py; name it in agent briefs.'
NONE_NAMED = ('Repository: none named (sessions.py space change {} --folder ...): cd into the repository you work '
              'in before git, testing.py, knowledge.py or backup.py.')


def folder_of(root, *names):
    """The Repository line's folders: absolute, posix form (j225 review M4: a relative one fails from inside it)."""
    return ', '.join((project(root) / name).as_posix() for name in names)


def workspace(root, *spaces):
    """The project's agreement as it stands, made a workspace (`Style: workspace`), with these spaces."""
    from helpers import with_spaces
    path = project(root) / '.claude' / 'rules' / 'sessions.md'
    path.write_text(path.read_text(encoding='utf-8').replace('-->\n', '-->\nStyle: workspace\n', 1), encoding='utf-8')
    if spaces:
        with_spaces(root, *spaces)


def test_a_workspace_session_in_a_space_with_one_folder_is_told_its_repository(tmp_path, capsys):
    crew(tmp_path)
    workspace(tmp_path, sessions.Space('Game', 'the play.', ('guns',), ('alpha',)))
    assert go(tmp_path, 'attachments task 5') == 0
    assert capsys.readouterr().out == ('Go (no coordinator here).\nRepository: ' + folder_of(tmp_path, 'alpha')
                                       + REPO_TAIL + '\n')


def test_a_cleared_workspace_session_in_a_space_with_two_folders_is_told_both(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT})
    workspace(tmp_path, sessions.Space('Game', 'the play.', ('guns',), ('alpha', 'nested/beta')))
    assert go(tmp_path, 'attachments task 5') == 0
    assert capsys.readouterr().out == (GO_LINE + '\nRepository: ' + folder_of(tmp_path, 'alpha', 'nested/beta')
                                       + REPO_TAIL + '\n')


def test_a_workspace_session_in_no_space_or_a_space_without_folders_hears_none_named(tmp_path, capsys):
    crew(tmp_path)
    workspace(tmp_path, sessions.Space('Game', 'the play.', ('ships',), ('alpha',)))
    assert go(tmp_path, 'attachments task 5') == 0
    workspace(tmp_path, sessions.Space('Game', 'the play.', ('guns',)))
    assert go(tmp_path, 'attachments task 5') == 0
    workspace(tmp_path, sessions.Space('Big game', 'the play.', ('guns',)))
    assert go(tmp_path, 'attachments task 5') == 0
    assert capsys.readouterr().out == ''.join(f'Go (no coordinator here).\n{NONE_NAMED.format(name)}\n'
                                              for name in ('<space>', 'Game', '"Big game"'))


def test_a_space_name_holding_a_quote_mark_is_quoted_to_paste_whole(tmp_path, capsys):  # j226 review M2
    crew(tmp_path)
    for name in ('Say "hi"', "Bob's game", 'R&D;$(id)'):
        workspace(tmp_path, sessions.Space(name, 'the play.', ('guns',)))
        assert go(tmp_path, 'attachments task 5') == 0
    assert capsys.readouterr().out == ''.join(f'Go (no coordinator here).\n{NONE_NAMED.format(shown)}\n'
                                              for shown in ('<space>', '"Bob\'s game"', "'R&D;$(id)'"))


def test_the_workspace_coordinator_hears_no_repository_line(tmp_path, capsys):  # j225 review M1: noise per task
    paced(tmp_path, day=None)
    workspace(tmp_path, sessions.Space('Board', 'the board.', ('terrain',), ('alpha',)))
    assert go(tmp_path, 'read the board', sid=SID_C, pid=102) == 0
    assert capsys.readouterr().out == 'Go (you are the coordinator).\n'


def test_a_stop_answer_never_reads_the_repository(tmp_path, capsys, monkeypatch):  # j225 review M3
    import sessions_go
    paced(tmp_path, day=None, grants={SID_A: GRANT})
    workspace(tmp_path, sessions.Space('Game', 'the play.', ('guns',), ('alpha',)))
    asked = []
    monkeypatch.setattr(sessions_go, '_repository', lambda *args: asked.append(args))
    assert go(tmp_path, 'attachments task 5') == 3
    assert asked == []


def test_a_workspace_session_not_cleared_hears_no_repository(tmp_path, capsys):
    paced(tmp_path, day=None, grants={SID_A: GRANT})
    workspace(tmp_path, sessions.Space('Game', 'the play.', ('guns',), ('alpha',)))
    assert go(tmp_path, 'attachments task 5') == 3
    assert capsys.readouterr().out == 'Not cleared: no day is open. Write your status line and stop.\n'


def test_a_per_project_session_in_a_space_with_folders_hears_no_repository(tmp_path, capsys):
    from helpers import with_spaces
    crew(tmp_path)
    with_spaces(tmp_path, sessions.Space('Game', 'the play.', ('guns',), ('alpha',)))
    assert go(tmp_path, 'attachments task 5') == 0
    assert capsys.readouterr().out == 'Go (no coordinator here).\n'


# -- the GPU (j272 Task 7, spec D5b): a task needing it stops while the other kind holds it --------------------------

REMIND = 'Take the GPU with sessions.py gpu take --kind engine before each engine run; gpu release after.\n'


def gpu_holder(root, kind, job='j9'):
    """ships (SID_B) holds the GPU for `kind` in another project, render-farm; no process: it holds until released."""
    other = root / 'render-farm'
    other.mkdir(exist_ok=True)
    taken, _ = gpu.take({}, kind, other, SID_B, job, f'{kind} step', NOW, [], [], gpu.job_open, None)
    assert taken
    return other


def held_by(kind, job='j9'):
    return f'GPU held by {kind}: {SID_B[:8]} {job} (render-farm). Wait: you will be told when it is free.\n'


def gpu_record():
    return json.loads(gpu.gpu_path({}).read_text(encoding='utf-8'))


def gpu_stuck(kind, line, job='j9'):
    return f'GPU wait: GPU held by {kind}: {SID_B[:8]} {job} (render-farm); task: {line}'


def stuck(root, sid=SID_A):
    """The session's stuck line, what it is stuck on and its tied job."""
    try:
        status = read_file(root, sid)['status'] or {}
    except FileNotFoundError:  # no record: no stuck line
        status = {}
    return status.get('stuck', ''), status.get('stuckOn'), status.get('stuckJob')


def test_engine_task_stopped_while_local_holder(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT})
    gpu_holder(tmp_path, 'local')
    assert go(tmp_path, 'render the hangar', needs='engine') == sessions.STOP
    assert capsys.readouterr().out == held_by('local')
    assert read_file(tmp_path)['starts'] == []  # no start written, no clearance spent
    assert stuck(tmp_path) == (gpu_stuck('local', 'render the hangar'), 'blocked', None)  # spec D2b


def test_local_task_stopped_while_engine_holder(tmp_path, capsys):
    crew(tmp_path)
    assert sessions.run_job(tmp_path, me(tmp_path), NOW, ['new', 'Pi review']) == 0
    gpu.set_need({}, project(tmp_path), 'j1', 'local', NOW)  # the job's recorded need: no --needs
    gpu_holder(tmp_path, 'engine')
    capsys.readouterr()
    assert go(tmp_path, entry='j1') == sessions.STOP
    assert capsys.readouterr().out == held_by('engine')
    assert stuck(tmp_path) == (gpu_stuck('engine', 'Pi review'), 'blocked', 1)  # tied to its own open job


def test_untagged_task_unaffected(tmp_path, capsys):
    crew(tmp_path)
    assert sessions.run_job(tmp_path, me(tmp_path), NOW, ['new', 'Paint it']) == 0
    gpu_holder(tmp_path, 'local')
    before = gpu_record()
    capsys.readouterr()
    assert go(tmp_path, entry='j1') == 0
    assert go(tmp_path, 'attachments task 5') == 0
    assert capsys.readouterr().out == 'Go (no coordinator here).\n' * 2
    assert gpu_record() == before  # no waiter, no write


def test_gpu_check_before_no_coordinator(tmp_path, capsys):
    crew(tmp_path)
    gpu_holder(tmp_path, 'engine')
    assert go(tmp_path, 'run the Pi review', needs='local') == sessions.STOP
    assert capsys.readouterr().out == held_by('engine') and read_file(tmp_path)['starts'] == []
    assert stuck(tmp_path) == (gpu_stuck('engine', 'run the Pi review'), 'blocked', None)


def test_gpu_check_before_coordinator_answer(tmp_path, capsys):
    paced(tmp_path, day=None)
    gpu_holder(tmp_path, 'engine')
    assert go(tmp_path, 'run the Pi review', sid=SID_C, pid=102, needs='local') == sessions.STOP
    assert capsys.readouterr().out == held_by('engine')


def test_started_task_rechecked(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT})
    assert go(tmp_path, 'render the hangar', needs='engine') == 0
    gpu_holder(tmp_path, 'local')  # came after the start
    assert go(tmp_path, 'render the hangar', needs='engine') == sessions.STOP
    assert capsys.readouterr().out == ('Go: 2 more cleared after this one. Think which of your skills fit it, then '
                                       'start.\n' + REMIND + held_by('local'))
    assert len(read_file(tmp_path)['starts']) == 1


def test_gpu_stop_records_waiter(tmp_path, capsys):
    crew(tmp_path)
    other = gpu_holder(tmp_path, 'engine')
    assert go(tmp_path, 'run the Pi review', needs='local') == sessions.STOP
    assert go(tmp_path, 'run the Pi review', needs='local') == sessions.STOP  # recorded once
    mine = gpu.Waiter(gpu.root_key(project(tmp_path)), SID_A, '', 'local')
    assert gpu_record()['waiters'] == [{'root': mine.root, 'session': SID_A, 'job': '', 'kind': 'local'}]
    assert gpu.release({}, other, SID_B, None, NOW) == [mine]
    assert gpu.freed_waiters({}) == [mine]
    capsys.readouterr()
    assert go(tmp_path, 'run the Pi review', needs='local') == 0  # freed: its next go takes the entry off
    assert capsys.readouterr().out == 'Go (no coordinator here).\n'
    assert gpu.freed_waiters({}) == [] and gpu_record()['waiters'] == []


def test_engine_go_text_reminds_take(tmp_path, capsys):
    crew(tmp_path)
    assert cli(tmp_path, 'go', '--task', 'render the hangar', '--needs', 'gpu:engine',
               **{key: value for key, value in me(tmp_path).items() if key != 'CLAUDE_CONFIG_DIR'}) == 0
    assert capsys.readouterr().out == 'Go (no coordinator here).\n' + REMIND
    assert go(tmp_path, 'run the Pi review', needs='local') == 0  # a local run takes its own hold: no reminder
    assert capsys.readouterr().out == 'Go (no coordinator here).\n'


def test_unreachable_store_not_checked_line(tmp_path, capsys, monkeypatch):
    blocker = tmp_path / 'blocker'
    blocker.write_text('a file where the GPU record folder should be', encoding='utf-8')
    monkeypatch.setenv('SINTER_PI_STATE', str(blocker / 'pi-state'))
    crew(tmp_path)
    assert sessions.run_job(tmp_path, me(tmp_path), NOW, ['new', 'Paint it']) == 0
    capsys.readouterr()
    assert go(tmp_path, 'run the Pi review', needs='local') == 0
    assert go(tmp_path, entry='j1') == 0  # its need cannot be read either
    lines = capsys.readouterr().out.splitlines()
    assert lines[0::2] == ['Go (no coordinator here).'] * 2 and len(lines) == 4
    for line in lines[1::2]:  # review M5: one line naming the file and why, as `sessions.py gpu` says it
        assert line.startswith(f'GPU record unreachable: {gpu.gpu_path({})} (') and line.endswith('): not checked.')


# -- fix round 1 (review I1, M1-M3, M6) ---------------------------------------------------------------------------------


def release_holder(root):
    assert gpu.release({}, root / 'render-farm', SID_B, None, NOW)


def stopped_then_freed_no_coordinator(root):
    crew(root)
    gpu_holder(root, 'engine')
    assert go(root, 'run the Pi review', needs='local') == sessions.STOP
    release_holder(root)
    return lambda: go(root, 'run the Pi review', needs='local'), SID_A


def stopped_then_freed_coordinator(root):
    paced(root, day=None)
    gpu_holder(root, 'engine')
    assert go(root, 'run the Pi review', sid=SID_C, pid=102, needs='local') == sessions.STOP
    release_holder(root)
    return lambda: go(root, 'run the Pi review', sid=SID_C, pid=102, needs='local'), SID_C


def stopped_then_freed_started(root):
    paced(root, grants={SID_A: GRANT})
    assert go(root, 'render the hangar', needs='engine') == 0
    gpu_holder(root, 'local')
    assert go(root, 'render the hangar', needs='engine') == sessions.STOP
    release_holder(root)
    return lambda: go(root, 'render the hangar', needs='engine'), SID_A


def stopped_then_freed_new_start(root):
    paced(root, grants={SID_A: GRANT})
    gpu_holder(root, 'local')
    assert go(root, 'render the hangar', needs='engine') == sessions.STOP
    release_holder(root)
    return lambda: go(root, 'render the hangar', needs='engine'), SID_A


@pytest.mark.parametrize('setting', [stopped_then_freed_no_coordinator, stopped_then_freed_coordinator,
                                     stopped_then_freed_started, stopped_then_freed_new_start])
def test_gpu_stuck_line_cleared_by_the_next_go(tmp_path, setting):
    again, sid = setting(tmp_path)
    assert stuck(tmp_path, sid)[1] == 'blocked'
    assert again() == 0
    assert stuck(tmp_path, sid) == ('', None, None)


def test_gpu_stuck_line_written_once(tmp_path):
    crew(tmp_path)
    gpu_holder(tmp_path, 'engine')
    assert go(tmp_path, 'run the Pi review', needs='local') == sessions.STOP
    at = read_file(tmp_path)['status']['at']
    assert sessions.run_go(tmp_path, me(tmp_path), NOW + timedelta(minutes=5), 'run the Pi review', None,
                           state_of=alive, needs='local') == sessions.STOP
    assert read_file(tmp_path)['status']['at'] == at  # the same line: not rewritten, the board keeps its since


def test_go_keeps_a_stuck_line_that_is_not_its_gpu_one(tmp_path, capsys):
    crew(tmp_path)
    assert sessions.run_status(tmp_path, me(tmp_path), NOW, None, None, 'waits for the review', 'user',
                               state_of=alive) == 0
    assert go(tmp_path, 'attachments task 5') == 0
    assert go(tmp_path, 'run the Pi review', needs='local') == 0
    assert stuck(tmp_path) == ('waits for the review', 'user', None)


def test_gpu_lock_busy_is_a_wait(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    held, done = threading.Event(), threading.Event()

    def holder():
        with gpu.gpu_lock({}, NOW):
            held.set()
            done.wait(30)

    monkeypatch.setattr(gpu, 'LOCK_WAIT_SECONDS', 0.1)
    thread = threading.Thread(target=holder)
    thread.start()
    try:
        assert held.wait(30)
        assert go(tmp_path, 'run the Pi review', needs='local') == MACHINE_BUSY
        assert capsys.readouterr().out.startswith('Another command is changing the GPU record (')
        assert cli(tmp_path, 'gpu', 'take', '--kind', 'engine', **session_env()) == MACHINE_BUSY
        assert capsys.readouterr().out.startswith('Another command is changing the GPU record (')
    finally:
        done.set()
        thread.join(30)
    assert no_record(tmp_path)


def session_env(sid=SID_A, pid=100):
    return {key: value for key, value in me(None, sid=sid, pid=pid).items() if key != 'CLAUDE_CONFIG_DIR'}


def test_own_waiter_dropped_when_its_server_vanished(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    server = gpu.Holder('local', '', '', None, None, '', '', '', 'server sinter-local')
    monkeypatch.setattr(sessions_pi_server, 'live_servers', lambda env: [server])
    monkeypatch.setattr(sessions_pi_server, 'probe_endpoints', lambda env: [])
    assert go(tmp_path, 'render the hangar', needs='engine') == sessions.STOP
    assert capsys.readouterr().out == ('GPU held by local: server sinter-local. Wait: you will be told when it is '
                                       'free.\n')  # spec D5b: engine stopped while a server is up
    assert len(gpu_record()['waiters']) == 1
    monkeypatch.setattr(sessions_pi_server, 'live_servers', lambda env: [])  # it ended; no pi verb saw it
    assert go(tmp_path, 'render the hangar', needs='engine') == 0
    assert gpu_record()['waiters'] == [] and gpu.freed_waiters({}) == []


def test_own_waiter_not_freed_by_its_own_read(tmp_path, monkeypatch):
    crew(tmp_path)
    other = tmp_path / 'render-farm'
    other.mkdir()
    monkeypatch.setattr(gpu, '_alive', lambda pid, start, view: True)
    assert gpu.take({'CLAUDE_PID': '4242'}, 'local', other, SID_B, 'j9', 'local step', NOW, [], [], gpu.job_open,
                    None)[0]
    assert go(tmp_path, 'render the hangar', needs='engine') == sessions.STOP
    monkeypatch.setattr(gpu, '_alive', lambda pid, start, view: False)  # its session ended: go's read releases it
    assert go(tmp_path, 'render the hangar', needs='engine') == 0
    assert gpu_record()['waiters'] == [] and gpu.freed_waiters({}) == []


def test_own_engine_step_names_the_release(tmp_path, capsys):
    crew(tmp_path)
    assert gpu.take({}, 'engine', project(tmp_path), SID_A, 'j3', 'engine step', NOW, [], [], gpu.job_open, None)[0]
    own = 'GPU held by your own engine step (j3): run sessions.py gpu release --job j3, then run again.\n'
    assert go(tmp_path, 'run the Pi review', needs='local') == sessions.STOP
    assert capsys.readouterr().out == own
    assert cli(tmp_path, 'gpu', 'take', '--kind', 'local', **session_env()) == MACHINE_BUSY
    assert capsys.readouterr().out == own
    assert gpu_record()['waiters'] == [] and no_record(tmp_path)  # no waiter, no stuck line: only it can free it


def test_held_job_with_gpu_need_reads_no_gpu_record(tmp_path, capsys):
    held_setting(tmp_path, coordinator=False)
    gpu.set_need({}, project(tmp_path), 'j2', 'engine', NOW)
    gpu_holder(tmp_path, 'local')
    before = gpu_record()
    capsys.readouterr()
    assert go(tmp_path, entry='j2') == sessions.STOP
    assert capsys.readouterr().out == HELD_STOP
    assert gpu_record() == before and stuck(tmp_path)[0] == ''


def test_foreign_loaded_model_stops_engine_go_without_a_waiter(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    monkeypatch.setattr(sessions_pi_server, 'live_servers', lambda env: [])
    monkeypatch.setattr(sessions_pi_server, 'probe_endpoints', lambda env: ['http://127.0.0.1:9931'])
    assert go(tmp_path, 'render the hangar', needs='engine') == sessions.STOP
    assert capsys.readouterr().out == gpu.FOREIGN_MODEL.format(url='http://127.0.0.1:9931') + '\n'
    assert not gpu.gpu_path({}).exists()  # no waiter: no release event will come
    assert stuck(tmp_path) == ('GPU wait: GPU used by a local model loaded outside Sinter at http://127.0.0.1:9931; '
                               'task: render the hangar', 'blocked', None)


def test_local_go_gathers_no_servers(tmp_path, capsys, monkeypatch):
    crew(tmp_path)

    def gathered(env):
        raise AssertionError('a local task is blocked only by engine holds')

    monkeypatch.setattr(sessions_pi_server, 'live_servers', gathered)
    monkeypatch.setattr(sessions_pi_server, 'probe_endpoints', gathered)
    assert go(tmp_path, 'run the Pi review', needs='local') == 0


def test_engine_go_takes_no_hold(tmp_path):
    crew(tmp_path)
    assert go(tmp_path, 'render the hangar', needs='engine') == 0
    assert not gpu.gpu_path({}).exists()  # spec D5b: the hold is per GPU step (gpu take)


def test_a_holder_whose_job_closed_does_not_stop_go(tmp_path, capsys):
    crew(tmp_path)
    ships = me(tmp_path, sid=SID_B, pid=101)
    assert sessions.run_job(tmp_path, ships, NOW, ['new', 'Local run']) == 0
    assert gpu.take({}, 'local', project(tmp_path), SID_B, 'j1', 'local step', NOW, [], [], gpu.job_open, None)[0]
    assert sessions.run_job(tmp_path, ships, NOW, ['j1', 'done']) == 0
    assert go(tmp_path, 'render the hangar', needs='engine') == 0  # job_open read from the holder's project
    assert gpu_record()['holders'] == []


def test_same_kind_beside_same_kind_goes(tmp_path):
    crew(tmp_path)
    gpu_holder(tmp_path, 'local')
    assert go(tmp_path, 'run the Pi review', needs='local') == 0


# -- final fix pass (j352: final review I1, ledger T7-N1, T7-N3) -----------------------------------------------------


def test_gpu_take_stop_sets_the_stuck_line_the_next_go_clears(tmp_path, capsys):
    """Final review I1 (spec D2b): gpu take's exit 75 from a session sets the stuck line go's stop writes, tied to
    its job; the next Go clears it."""
    crew(tmp_path)
    assert sessions.run_job(tmp_path, me(tmp_path), NOW, ['new', 'Render']) == 0
    gpu_holder(tmp_path, 'local')
    assert cli(tmp_path, 'gpu', 'take', '--kind', 'engine', '--job', 'j1', **session_env()) == MACHINE_BUSY
    assert stuck(tmp_path) == (gpu_stuck('local', 'engine step j1'), 'blocked', 1)
    release_holder(tmp_path)
    assert go(tmp_path, 'render the hangar', needs='engine') == 0
    assert stuck(tmp_path) == ('', None, None)


def test_terminal_gpu_take_stop_sets_no_stuck_line(tmp_path, capsys):
    crew(tmp_path)
    gpu_holder(tmp_path, 'local')
    before = set(sessions.load_session_files(project(tmp_path)))
    assert cli(tmp_path, 'gpu', 'take', '--kind', 'engine') == MACHINE_BUSY
    assert set(sessions.load_session_files(project(tmp_path))) == before and no_record(tmp_path)


def test_gpu_stuck_write_failure_says_it_once(tmp_path, capsys, monkeypatch):
    """Ledger T7-N3: the failed write's own sentence, not wrapped in a second one saying the same."""
    crew(tmp_path)
    gpu_holder(tmp_path, 'engine')

    def refused(*args, **kwargs):
        raise WriteFailed('Could not set the stuck line (disk full). Nothing changed; try again in a moment.')

    monkeypatch.setattr(sessions_go, '_write_own', refused)
    assert go(tmp_path, 'run the Pi review', needs='local') == sessions.STOP
    assert capsys.readouterr().out == held_by('engine') + ('Could not set the stuck line (disk full). Nothing '
                                                           'changed; try again in a moment.\n')


def test_failed_stuck_clear_still_goes(tmp_path, capsys, monkeypatch):
    """Ledger T7-N1: a Go whose GPU stuck line cannot be cleared still goes, and says the line stayed."""
    crew(tmp_path)
    gpu_holder(tmp_path, 'engine')
    assert go(tmp_path, 'run the Pi review', needs='local') == sessions.STOP
    release_holder(tmp_path)

    def refused(caller, payload, previous, what, *args, **kwargs):
        raise WriteFailed(f'Could not {what} (disk full). Nothing changed; try again in a moment.')

    monkeypatch.setattr(sessions_go, '_write_own', refused)
    capsys.readouterr()
    assert go(tmp_path, 'run the Pi review', needs='local') == 0
    assert capsys.readouterr().out == ('Go (no coordinator here).\n'
                                       'Could not clear the stuck line (disk full). Nothing changed; try again in a '
                                       'moment.\n')


# -- j402 D4: a Pi session's paid spend at wind-down stops new work (go_decision on facts alone) ---------------------

PAID = 'Pi paid spend at 91% of anthropic\'s cap: stop.'
PAID_DAY = sessions_coordination.Day('2026-10-06T09:00:00Z', '', False, 3, None)
PAID_COORDINATOR = sessions_coordination.Coordinator(holder=SID_C, pid=102, proc_start=START + 102, since='2026-10-06T08:00:00Z',
                                                      data={}, day=PAID_DAY)


def paid_start(task):
    return sessions_files.Start(PAID_DAY.id, task, '2026-10-06T10:00:00Z', 'grant', '2026-10-06T09:30:00Z')


def test_paid_spend_stops_before_no_coordinator():
    for coordinator in (None, PAID_COORDINATOR):
        decision = sessions_go.go_decision(sessions_go.GoFacts(coordinator, paid_spend=PAID), 'Map the hull', NOW)
        assert (decision.kind, decision.code) == ('paid_spend', sessions_go.STOP)
    order = sessions_go.GO_KINDS
    assert order.index('gpu_held') + 1 == order.index('paid_spend') == order.index('no_coordinator') - 1


def test_paid_spend_exempts_started_line():
    # the grant it started under still stands (j292: a taken-back grant ends the free resume)
    grant = sessions_coordination.Grant(SID_D, 'pi', 1, '', '2026-10-06T09:30:00Z', None, None)
    facts = sessions_go.GoFacts(PAID_COORDINATOR, (paid_start('Map the hull'),), grant, paid_spend=PAID)
    assert sessions_go.go_decision(facts, 'Map the hull', NOW) == sessions_go.GoDecision('started', 0)


def test_paid_spend_next_task_stops():
    facts = sessions_go.GoFacts(PAID_COORDINATOR, (paid_start('Map the deck'),), paid_spend=PAID)
    assert sessions_go.go_decision(facts, 'Map the hull', NOW) == sessions_go.GoDecision('paid_spend', sessions_go.STOP)
    no_day = dataclasses.replace(PAID_COORDINATOR, day=None)  # no day: a start under day '' never exempts
    facts = sessions_go.GoFacts(no_day, (dataclasses.replace(paid_start('Map the hull'), day=''),), paid_spend=PAID)
    assert sessions_go.go_decision(facts, 'Map the hull', NOW).kind == 'paid_spend'


def test_dropped_held_gpu_before_paid_spend():
    base = sessions_go.GoFacts(PAID_COORDINATOR, number=5, paid_spend=PAID)
    for change, kind in (({'closed_how': 'dropped'}, 'dropped'), ({'holds': ((4, 'guns', 'build'),)}, 'held'),
                         ({'gpu_holder': 'GPU held'}, 'gpu_held')):
        assert sessions_go.go_decision(dataclasses.replace(base, **change), 'Map the hull', NOW).kind == kind


# -- j292 (2026-12-03): a take-back ends the free resume of work started under the grant ------------------------------

ONE_PLACE_DAY = {**DAY, 'atOnce': 1}
JOB_GRANT = {**GRANT, 'count': 1, 'tasks': 'j1'}


def started_then_taken_back(root, capsys):
    """guns (SID_A, process 100) cleared for j1 'Sights', goes, then terrain (the coordinator) takes it back at +5 min."""
    paced(root, day=ONE_PLACE_DAY, grants={SID_A: JOB_GRANT})
    sessions.run_status(root, me(root), NOW, None, ['Sights'], None, state_of=alive)
    assert sessions.run_go(root, me(root), NOW, None, 'j1', state_of=alive) == 0
    assert sessions.run_grant(root, me(root, sid=SID_C, pid=102), NOW + timedelta(minutes=5), 'guns', 0,
                              state_of=alive) == 0
    data = read_coordinator(root)
    assert SID_A not in data['grants'] and SID_A in data['released']  # what a take-back leaves
    capsys.readouterr()


def test_go_for_a_job_whose_grant_was_taken_back_stops(tmp_path, capsys):
    started_then_taken_back(tmp_path, capsys)
    code = sessions.run_go(tmp_path, me(tmp_path), NOW + timedelta(minutes=10), None, 'j1', state_of=alive)
    out = capsys.readouterr().out
    assert code == sessions.STOP, out
    at = sessions._clock('2026-10-06T20:05:00Z')
    assert out == (f'Not cleared: your grant was taken back at {at}; this waits for the coordinator, who sees it on '
                   'the board. Write your status line and stop.\n')
    assert len(read_file(tmp_path)['starts']) == 1  # nothing new started


def test_go_after_the_job_is_granted_again_goes(tmp_path, capsys):
    # guard: a take-back followed by a fresh grant for the same job (advance granting the re-added plan item) goes
    started_then_taken_back(tmp_path, capsys)
    assert sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW + timedelta(minutes=15), 'guns', 1,
                              'j1', state_of=alive) == 0
    capsys.readouterr()
    assert sessions.run_go(tmp_path, me(tmp_path), NOW + timedelta(minutes=20), None, 'j1', state_of=alive) == 0


def test_go_for_a_started_job_after_the_grant_was_replaced_goes(tmp_path, capsys):
    # guard: a re-grant with no take-back (the next job, while j1 runs) keeps j1 resumable: a reload never stops mid-task
    paced(tmp_path, day=ONE_PLACE_DAY, grants={SID_A: JOB_GRANT})
    sessions.run_status(tmp_path, me(tmp_path), NOW, None, ['Sights', 'Reticle'], None, state_of=alive)
    assert sessions.run_go(tmp_path, me(tmp_path), NOW, None, 'j1', state_of=alive) == 0
    assert sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW + timedelta(minutes=5), 'guns', 1,
                              'j2', state_of=alive) == 0
    capsys.readouterr()
    assert sessions.run_go(tmp_path, me(tmp_path), NOW + timedelta(minutes=10), None, 'j1', state_of=alive) == 0
    assert capsys.readouterr().out.startswith('Go (already started: Sights).')
