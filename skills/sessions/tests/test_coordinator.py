"""Tests for the coordinator's file and role: who holds it, judged by process, and how a session takes it."""
import sessions
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, STAMP, alive, coordinated, coordinator_file, crew,
                     directory, jsonl, listing, me, no_record, project, put_file, read_file, register_env, request,
                     title, write_record, write_transcript)
from sessions import State

LATER = 5 * sessions.FILETIME_PER_SECOND  # past the start-time tolerance: another process on a reused pid


def records(root):
    return sessions.load_records(root, STAMP)[0]


def judged(state):
    return lambda pid, start: state


def test_no_record_or_a_damaged_one_means_no_coordinator(tmp_path):
    assert sessions.load_coordinator(project(tmp_path)) is None
    coordinator_file(tmp_path, '../escape', 100, START + 100)
    assert sessions.load_coordinator(project(tmp_path)) is None


def test_the_holder_is_found_by_its_process_after_its_conversation_changed(tmp_path):
    write_record(tmp_path, 100, SID_B)  # process 100 ran /clear: it now holds conversation B
    coordinator_file(tmp_path, SID_A, 100, START + 100, day={'id': 'kept'})
    coordinator = sessions.load_coordinator(project(tmp_path))
    assert (coordinator.holder, coordinator.pid, coordinator.data['day']) == (SID_A, 100, {'id': 'kept'})
    assert sessions.holder_record(coordinator, records(tmp_path)).session_id == SID_B
    assert sessions.holder_running(coordinator, records(tmp_path), judged(State.RUNNING))


def test_a_holder_whose_process_ended_or_whose_pid_was_reused_is_not_running(tmp_path):
    write_record(tmp_path, 100, SID_B)  # pid 100 now runs another conversation
    coordinator_file(tmp_path, SID_A, 100, START + 100 + LATER)  # and belongs to another process
    assert sessions.holder_record(sessions.load_coordinator(project(tmp_path)), records(tmp_path)) is None
    coordinator_file(tmp_path, SID_A, 100, START + 100)
    assert not sessions.holder_running(sessions.load_coordinator(project(tmp_path)), records(tmp_path),
                                       judged(State.GONE))


def test_an_unverified_holder_counts_as_running(tmp_path):
    write_record(tmp_path, 100, SID_A)
    coordinator_file(tmp_path, SID_A, 100, START + 100)
    assert sessions.holder_running(sessions.load_coordinator(project(tmp_path)), records(tmp_path),
                                   judged(State.UNVERIFIED))


def test_the_coordinators_record_is_written_whole(tmp_path):
    sessions.write_coordinator(project(tmp_path), {'holder': SID_A, 'holderPid': 100,
                                                   'holderProcStart': str(START + 100), 'since': 'x'},
                               '2026-10-08T21:00:00Z')
    assert sessions.load_coordinator(project(tmp_path)).proc_start == START + 100
    assert [path.name for path in (project(tmp_path) / '.claude' / 'session-roles').iterdir()] == ['sessions.db']


def register(root, sid=SID_A, pid=100, states=None):
    states = states or {}
    return sessions.run_register(root, register_env(root, sid=sid, pid=pid), NOW, 'Coordinator: paces the others.',
                                 True, state_of=lambda p, start: states.get(p, State.RUNNING))


def test_register_coordinator_needs_the_agreements_section(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A)
    assert register(tmp_path) == 2
    assert 'agreement has no coordinator section' in capsys.readouterr().out
    assert sessions.load_coordinator(project(tmp_path)) is None
    assert no_record(tmp_path)


def test_register_coordinator_takes_the_role_by_process_and_points_to_its_instructions(tmp_path, capsys):
    coordinated(tmp_path)
    write_record(tmp_path, 100, SID_A)
    assert register(tmp_path) == 0
    coordinator = sessions.load_coordinator(project(tmp_path))
    assert (coordinator.holder, coordinator.pid, coordinator.proc_start, coordinator.since) == (
        SID_A, 100, START + 100, '2026-10-06T20:00:00Z')
    out = capsys.readouterr().out
    assert "You are this project's coordinator: read " in out and out.rstrip().endswith('coordinator.md now.')
    assert read_file(tmp_path)['note'] == 'Coordinator: paces the others.'


def test_register_coordinator_refuses_while_another_running_process_holds_it(tmp_path, capsys):
    coordinated(tmp_path)
    write_record(tmp_path, 100, SID_A)
    write_record(tmp_path, 101, SID_B)
    write_transcript(tmp_path, SID_B, jsonl(title(SID_B, 'XO')))
    coordinator_file(tmp_path, SID_B, 101, START + 101)
    assert register(tmp_path) == 2
    assert "XO is this project's coordinator and is running: only one at a time." in capsys.readouterr().out
    assert sessions.load_coordinator(project(tmp_path)).holder == SID_B


def test_a_closed_holders_role_is_taken_over_keeping_the_rest_of_its_file(tmp_path):
    coordinated(tmp_path)
    write_record(tmp_path, 100, SID_A)
    write_record(tmp_path, 101, SID_B)
    coordinator_file(tmp_path, SID_B, 101, START + 101, day={'id': '2026-10-06T09:00:00Z'})
    assert register(tmp_path, states={101: State.GONE}) == 0
    coordinator = sessions.load_coordinator(project(tmp_path))
    assert (coordinator.holder, coordinator.pid, coordinator.data['day']) == (
        SID_A, 100, {'id': '2026-10-06T09:00:00Z'})
    # pid 101 now runs another process, on another conversation: not the holder, so taken over the same way
    write_record(tmp_path, 101, SID_C)
    coordinator_file(tmp_path, SID_B, 101, START + 101 + LATER, day={'id': 'kept'})
    assert register(tmp_path) == 0
    assert sessions.load_coordinator(project(tmp_path)).data['day'] == {'id': 'kept'}


def test_after_clear_the_same_process_takes_the_role_back(tmp_path):
    coordinated(tmp_path)
    write_record(tmp_path, 100, SID_B)  # process 100 held the role as conversation A, then ran /clear
    coordinator_file(tmp_path, SID_A, 100, START + 100)
    assert register(tmp_path, sid=SID_B) == 0
    assert sessions.load_coordinator(project(tmp_path)).holder == SID_B


def test_register_coordinator_needs_its_own_record_and_writes_nothing_without_it(tmp_path, capsys):
    coordinated(tmp_path)
    assert sessions.run_register(tmp_path, register_env(tmp_path), NOW, 'Coordinator.', True) == 2
    assert "needs this session's own record" in capsys.readouterr().out
    assert sessions.load_coordinator(project(tmp_path)) is None
    assert no_record(tmp_path)


def test_the_listing_tags_the_coordinator_running_or_not(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_B, 101, START + 101)
    assert [row.name for row in directory(tmp_path).running if row.coordinator] == ['ships']
    assert '(coordinator) No note.' in listing(tmp_path)
    put_file(tmp_path, SID_D, 'Coordinator.', updatedAt='2026-10-06T19:00:00Z')  # closed, written today
    coordinator_file(tmp_path, SID_D, 999, START + 999)
    assert '(coordinator) (transcript gone) Coordinator.' in listing(tmp_path)


def test_a_restart_keeps_the_role_with_the_conversation_in_its_new_process(tmp_path):
    coordinated(tmp_path)
    write_record(tmp_path, 100, SID_A)
    write_record(tmp_path, 202, SID_C)  # conversation C took the role as process 102; a restart resumed it as 202
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    coordinator = sessions.load_coordinator(project(tmp_path))
    assert sessions.holder_running(coordinator, records(tmp_path), judged(State.RUNNING))
    write_record(tmp_path, 102, SID_C)  # the old process's record, left behind by the restart
    states = {102: State.GONE}
    assert sessions.holder_record(coordinator, records(tmp_path),
                                  lambda pid, start: states.get(pid, State.RUNNING)).pid == 202
    assert [row.short_id for row in directory(tmp_path, states=states).running if row.coordinator] == [SID_C[:8]]
    assert register(tmp_path, states=states) == 2  # another session cannot take it while it runs
    assert register(tmp_path, sid=SID_C, pid=202, states=states) == 0  # it takes itself back, in its new process
    assert sessions.load_coordinator(project(tmp_path)).pid == 202


def test_register_coordinator_names_a_section_placed_inside_the_project_part(tmp_path, capsys):
    agreement = project(tmp_path) / '.claude' / 'rules' / 'sessions.md'
    agreement.write_text(sessions.render_agreement(
        sessions._template(), 'Robin', 'sessions.py',
        'Notes.\n\n' + sessions.render_coordinator_part('Robin', 'sessions.py')), encoding='utf-8')
    write_record(tmp_path, 100, SID_A)
    assert register(tmp_path) == 2
    assert 'inside "## This project"' in capsys.readouterr().out


def test_without_the_agreements_section_the_role_no_longer_counts(tmp_path, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_B, 101, START + 101)
    assert '(coordinator)' in listing(tmp_path)
    agreement = project(tmp_path) / '.claude' / 'rules' / 'sessions.md'
    agreement.write_text(sessions.render_agreement(sessions._template(), 'Robin', 'sessions.py', ''),
                         encoding='utf-8')  # as setup --no-coordinator leaves it
    assert '(coordinator)' not in listing(tmp_path)
    assert sessions.project_coordinator(project(tmp_path)) is None
    sessions.run_status(tmp_path, me(tmp_path), NOW, 'task 5', None, None, state_of=alive)
    assert capsys.readouterr().out == 'Status saved.\n'


def test_the_listing_tags_the_holders_process_under_its_new_conversation_after_clear(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    write_record(tmp_path, 101, SID_D)  # process 101 took the role as ships (B), then ran /clear
    coordinator_file(tmp_path, SID_B, 101, START + 101)
    assert [row.session_id for row in directory(tmp_path).running if row.coordinator] == [SID_D]


def test_the_day_and_the_grants_are_read_from_the_coordinators_file(tmp_path):
    coordinator_file(tmp_path, SID_A, 100, START + 100,
                     day={'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'auto', 'atOnce': 2, 'total': 20},
                     grants={SID_B: {'name': 'ships', 'count': 3, 'tasks': 'Dolly guns tasks 1-3',
                                     'granted': '2026-10-06T13:00:00Z', 'pid': 101, 'procStart': str(START + 101)},
                             SID_C: {'name': 'terrain', 'count': 0}, '../x': {'count': 1}})
    coordinator = sessions.load_coordinator(project(tmp_path))
    assert coordinator.day == sessions.Day(id='2026-10-06T09:00:00Z', closed='', auto=True, at_once=2, total=20)
    assert coordinator.day.open
    assert coordinator.grants == (sessions.Grant(session_id=SID_B, name='ships', count=3, tasks='Dolly guns tasks 1-3',
                                                 granted='2026-10-06T13:00:00Z', pid=101, proc_start=START + 101),)


def test_a_damaged_day_or_grants_read_as_none(tmp_path):
    coordinator_file(tmp_path, SID_A, 100, START + 100, day='tomorrow', grants=['guns'])
    coordinator = sessions.load_coordinator(project(tmp_path))
    assert (coordinator.holder, coordinator.day, coordinator.grants) == (SID_A, None, ())


def test_a_grant_is_found_by_conversation_or_after_clear_by_process_and_spent_by_its_own_starts(tmp_path):
    write_record(tmp_path, 101, SID_D)  # ships (B) was granted, then ran /clear: process 101 now holds D
    coordinator_file(tmp_path, SID_A, 100, START + 100, grants={SID_B: {
        'name': 'ships', 'count': 3, 'tasks': 'tasks 1-3', 'granted': '2026-10-06T13:00:00Z', 'pid': 101,
        'procStart': str(START + 101)}})
    coordinator = sessions.load_coordinator(project(tmp_path))
    [record] = records(tmp_path)
    grant = sessions.grant_for(coordinator, SID_D, record)
    assert grant.session_id == SID_B and sessions.grant_for(coordinator, SID_B, None) == grant
    assert sessions.grant_for(coordinator, SID_C, None) is None
    starts = [sessions.Start('d', 'task 1', 'a', 'grant', '2026-10-06T13:00:00Z'),
              sessions.Start('d', 'an unblock', 'a', 'wait', ''),
              sessions.Start('d', 'an older grant', 'a', 'grant', '2026-10-06T10:00:00Z')]
    assert (sessions.clearance(grant, starts), sessions.clearance(None, starts)) == (2, 0)


def test_with_a_coordinator_a_session_holding_requests_until_cleared_draws_no_warning(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships')])
    assert 'guns is idle with 1 open and waits on no one' in listing(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    assert 'idle with 1 open' not in listing(tmp_path)


def test_the_coordinator_never_holds_a_session_for_the_users_spec_or_plan_approval():
    # Review A-F16: the working-with-the-user rule never asks the user to review a spec or plan; independent review passes them.
    from pathlib import Path
    text = ' '.join((Path(sessions.__file__).parent / 'coordinator.md').read_text(encoding='utf-8').split())
    assert 'approves its specs and plans' not in text
    assert 'a handover names the work, never a design choice' in text  # j377 spec 3 C: the review clause cut for the cap
