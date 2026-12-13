"""Tests for `board`: one compact page on what every session in the project is doing, for the coordinator."""
import pytest

from datetime import datetime, timedelta

import sessions
import sessions_store as store
from sessions_base import _clock, _stamp, PASSED_OVER_HOURS
from sessions_files import project_agents
from sessions_when import when_text  # j478 F4: a park or pause stamp's date when not today
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, cli, coordinated, coordinator_file, crew, jsonl, me,
                     project, put_file, request, seen_all, title, triaged, wait_on, with_spaces, write_record,
                     write_transcript)
from sessions import Space, State


def board(root, sid=SID_A, pid=100, states=None, brief=False):
    states = states or {}

    def state_of(p, start):
        return states.get(p, State.RUNNING)

    env = me(root, sid=sid, pid=pid)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, state_of, caller=caller)
    return sessions.format_board(root, caller, directory, sessions.load_session_files(caller.root), NOW, state_of,
                                 brief=brief)


def test_the_board_shows_each_sessions_state_status_requests_and_wait_never_their_text(tmp_path):
    seen_all(tmp_path)  # j209: idle, not unseen
    crew(tmp_path, statuses=('busy', 'idle', 'idle'))
    put_file(tmp_path, SID_A, 'Weapons.', status={'doing': 'attachments plan, task 5',
                                                  'next': ['task 6 [delivers]', 'task 7'], 'stuck': '',
                                                  'at': '2026-10-06T19:48:00Z'},
             backlog=[request(SID_B, 'ships', job='fit the craft guns', text='SECRET whole message')])
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    text = board(tmp_path, sid=SID_C, pid=102)
    assert text.splitlines()[0].startswith('Acme: no coordinator. ')
    assert 'guns (busy; status 12 min old; 3 ready): attachments plan, task 5' in text  # final review I1
    assert '  next: j2 task 6 [delivers]; j3 task 7' in text  # stage 4: j1 is ships' request
    assert '  open: 1 from ships: fit the craft guns (' in text
    assert 'ships (idle; no status)' in text and '  waits on guns: fit the craft guns' in text
    assert 'SECRET' not in text


def test_board_row_shows_parked_line(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, parks={
        SID_A: {'by': 'coordinator', 'since': '2026-10-06T19:30:00Z', 'until': None, 'reason': 'waits for review'},
        SID_B: {'by': 'self', 'since': '2026-10-06T19:40:00Z', 'until': '2026-10-06T22:00:00Z', 'reason': 'usage'}})
    lines = board(tmp_path, sid=SID_C, pid=102).splitlines()
    since, later, until = (when_text(stamp, NOW) for stamp in (
        '2026-10-06T19:30:00Z', '2026-10-06T19:40:00Z', '2026-10-06T22:00:00Z'))
    guns, ships = (next(at for at, line in enumerate(lines) if line.startswith(f'{name} ('))
                   for name in ('guns', 'ships'))
    assert lines[guns + 1] == f'  parked: waits for review (by coordinator since {since})'
    assert lines[ships + 1] == f'  parked: usage (by self since {later}, until {until})'


def brief_setting(tmp_path):
    """Everything the full board shows: a day, a plan, the coordinator's own stuck line, rows with a park and a grant,
    stuck work (a grant nobody started), a closed session holding something, a project at risk, jobs, an empty tab."""
    crew(tmp_path, statuses=('busy', 'idle', 'idle'))
    coordinated(tmp_path)
    for pid, sid in ((100, SID_A), (101, SID_B)):  # last turns ended before the grant
        write_record(tmp_path, pid, sid, statusUpdatedAt=1791295200000)  # 14:00
    coordinator_file(
        tmp_path, SID_C, 102, START + 102,
        day={'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None},
        plan=[{'id': 'p1', 'name': 'guns', 'sessionId': SID_A, 'state': 'pending', 'tasks': 'j1'}],
        queue={SID_A: {'name': 'guns', 'items': [{'id': 1, 'job': 'Queued 1', 'text': '',
                                                  'queued': '2026-10-06T14:00:00Z'}]}},
        grants={SID_A: {'name': 'guns', 'count': 2, 'tasks': 'j1', 'granted': '2026-10-06T15:00:00Z', 'pid': 100,
                        'procStart': str(START + 100)}},
        parks={SID_B: {'by': 'coordinator', 'since': '2026-10-06T19:30:00Z', 'until': None, 'reason': 'waits'}})
    put_file(tmp_path, SID_C, 'Coordinator.', status={'doing': 'the day', 'next': [], 'stuck': 'waiting for Robin',
                                                      'at': '2026-10-06T19:50:00Z'})
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'UI')))
    put_file(tmp_path, SID_D, 'UI.', updatedAt='2026-10-06T19:00:00Z', backlog=[request(SID_A, 'guns', job='an icon')])
    cli(tmp_path, 'project', 'new', 'Vault', '--start', '2026-01-01', '--due', '2026-12-01', '--why', 'audit',
        **me(tmp_path))
    cli(tmp_path, 'job', 'new', 'Open task', **me(tmp_path))
    cli(tmp_path, 'job', '--project', 'p1', '--phase', 'design', **me(tmp_path))
    write_record(tmp_path, 103, 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee', statusUpdatedAt=1791313200000)


def test_brief_keeps_rows_gone_lines_and_counts(tmp_path):
    brief_setting(tmp_path)
    full = board(tmp_path, sid=SID_C, pid=102).splitlines()
    brief = board(tmp_path, sid=SID_C, pid=102, brief=True).splitlines()
    assert any(line.startswith('Stuck work: 1') for line in full) and 'Projects:' in full
    assert any(line.startswith('Jobs:') for line in full) and any('empty Claude tab' in line for line in full)
    assert brief[0].startswith('Acme: coordinator terrain (running). ')
    assert next(line for line in brief if line.startswith('Day: open since '))
    assert next(line for line in brief if line.startswith('Plan: p1 guns j1 pending'))
    assert '  stuck, needs Robin: waiting for Robin' in brief[:8]  # the coordinator's own, under the header
    assert any(line.startswith('guns (') for line in brief) and '  cleared: 2 of 2 left (j1)' in brief
    assert any(line.startswith('  parked: waits (by coordinator since ') for line in brief)
    assert any(line.startswith('open me: UI, 1 ready (top: j') and line.endswith(' an icon)') for line in brief)
    candidates = 'Session candidates: 4: ready'  # j387 R13: no pm, tests, security or backup session
    assert brief[-3:] == ['Stuck work: 1 (board)', 'Projects at risk: 1 (board)', candidates]
    assert not any(line.startswith(('Jobs:', 'Projects:', '  p1 ', '  j1 ', '  intake:')) or 'empty Claude tab' in line
                   for line in brief)
    assert set(brief) <= set(full) | {'Stuck work: 1 (board)', 'Projects at risk: 1 (board)', candidates}  # counts


def test_brief_leaves_out_a_count_of_nothing(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    text = board(tmp_path, sid=SID_C, pid=102, brief=True)
    assert 'Stuck work' not in text and 'Projects at risk' not in text


HOLDING = 'guns cleared and idle 360 min, holding a place: grant guns --count 0 frees it'


def holding_setting(tmp_path, at_once=1, ships_next=('fit the guns',), idle_since=1791295200000, total=None,
                    plan=(), day=None, roles=None, ships_asks=(), **guns):
    """One place, guns cleared and idle since 14:00 (360 min at NOW), ships ready for the place (next tasks of its own)."""
    crew(tmp_path)
    coordinated(tmp_path)
    write_record(tmp_path, 100, SID_A, statusUpdatedAt=idle_since)
    coordinator_file(tmp_path, SID_C, 102, START + 102,
                     day={'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': at_once,
                          'total': total, **(day or {})},
                     grants={SID_A: {'name': 'guns', 'count': 2, 'tasks': 'j9', 'granted': '2026-10-06T15:00:00Z',
                                     'pid': 100, 'procStart': str(START + 100)}},
                     plan=list(plan), **(roles or {}))
    put_file(tmp_path, SID_A, 'Weapons.', **guns)
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': '', 'next': list(ships_next), 'stuck': '',
                                                'at': '2026-10-06T19:00:00Z'}, asks=list(ships_asks))


def holds_place(tmp_path, states=None):
    def state_of(p, start):
        return (states or {}).get(p, State.RUNNING)

    env = me(tmp_path, sid=SID_C, pid=102)
    caller = sessions.find_caller(tmp_path, env)
    directory = sessions.build_directory(tmp_path, env, NOW, state_of, caller=caller)
    data = sessions.board_data(tmp_path, caller, directory, sessions.load_session_files(caller.root), NOW, state_of)
    return next(row for row in data['sessions'] if row['name'] == 'guns').get('holdsPlace')


def test_brief_flags_a_cleared_idle_session_holding_the_place_another_waits_for(tmp_path):
    holding_setting(tmp_path)
    assert HOLDING in board(tmp_path, sid=SID_C, pid=102, brief=True).splitlines()
    assert holds_place(tmp_path) is True


def test_a_board_read_by_the_waiting_session_flags_the_holder_too(tmp_path):
    # j191 review M4: place_holders excluded the board's reader from ready, not the coordinator, so ships's own board
    # missed that guns held the place ships waits for
    holding_setting(tmp_path)
    assert HOLDING in board(tmp_path, sid=SID_B, pid=101, brief=True).splitlines()


# j89 M1: the holders' places come from the same env as the day line's (a registry named only in env).
def test_the_place_holders_read_the_places_with_the_callers_env(tmp_path, monkeypatch):
    import sessions_advance
    holding_setting(tmp_path)
    seen = []
    real = sessions_advance.places_now

    def spy(day, coordinator, project, now, env=None):
        seen.append(env)
        return real(day, coordinator, project, now, env)

    monkeypatch.setattr(sessions_advance, 'places_now', spy)
    env = me(tmp_path, sid=SID_C, pid=102)
    caller = sessions.find_caller(tmp_path, env)
    directory = sessions.build_directory(tmp_path, env, NOW, lambda p, start: State.RUNNING, caller=caller)
    files = sessions.load_session_files(caller.root)
    state_of = lambda p, start: State.RUNNING  # noqa: E731
    sessions.format_board(tmp_path, caller, directory, files, NOW, state_of, brief=True, env=env)
    sessions.board_data(tmp_path, caller, directory, files, NOW, state_of, env=env)
    assert len(seen) >= 2 and all(item is env for item in seen)


SHIPS_ITEM = {'id': 'p1', 'sessionId': SID_B, 'name': 'ships', 'count': 1, 'tasks': 'j1 the hull', 'state': 'pending'}


def job_one(tmp_path, closed=False):
    """j1 in the project's database, owned by guns (so ships has no next job of its own): open, or done."""
    with sessions._writing(project(tmp_path)) as conn:
        number = store.new_job(conn, store.key_of(conn, SID_A), 'the hull', 'build', '2026-10-06T15:00:00Z', 'command',
                               False)
        assert number == 1
        if closed:
            store.close_job(conn, number, 'done', '2026-10-06T15:30:00Z', 'command')


def test_a_pending_plan_item_blocked_only_by_no_place_free_waits_for_the_place(tmp_path):
    # j78 I-3: step 3's own test (`_blocker`): ships has no next jobs of its own, only a plan item with an open job.
    holding_setting(tmp_path, ships_next=(), plan=[SHIPS_ITEM])
    job_one(tmp_path)
    assert HOLDING in board(tmp_path, sid=SID_C, pid=102, brief=True).splitlines()
    assert holds_place(tmp_path) is True


@pytest.mark.parametrize('case', ['all jobs closed', 'no job named'])
def test_a_pending_plan_item_advance_would_mark_done_never_makes_a_place_look_wanted(tmp_path, case):
    # j78 N-3: step 2's sync marks such an item done at once, so nothing will fill the place
    item = SHIPS_ITEM if case == 'all jobs closed' else {**SHIPS_ITEM, 'tasks': 'the hull'}
    holding_setting(tmp_path, ships_next=(), plan=[item])
    job_one(tmp_path, closed=True)
    assert not any('holding a place' in line
                   for line in board(tmp_path, sid=SID_C, pid=102, brief=True).splitlines())
    assert not holds_place(tmp_path)


@pytest.mark.parametrize('case', ['a place free', 'nobody ready', 'idle under 30 min', 'a wait', 'an ask', 'stuck',
                                  'parked', 'unverified', 'paused day', 'total spent', 'plan item held otherwise'])
def test_no_holding_flag_with_a_place_free_nobody_waiting_or_its_idle_explained(tmp_path, case):
    holding_setting(tmp_path, **{
        'a place free': {'at_once': 2}, 'nobody ready': {'ships_next': ()},
        'idle under 30 min': {'idle_since': 1791316800000 - 29 * 60_000},
        'a wait': {'waiting': wait_on(SID_B, 'ships', job='the craft')},
        'an ask': {'asks': [{'id': 1, 'run': 'git push', 'why': 'push', 'at': '2026-10-06T15:00:00Z'}]},
        'stuck': {'status': {'doing': 'guns', 'next': [], 'stuck': 'needs Robin', 'at': '2026-10-06T15:00:00Z'}},
        'parked': {'roles': {'parks': {SID_A: {'by': 'coordinator', 'since': '2026-10-06T15:00:00Z', 'until': None,
                                               'reason': 'waits for review'}}}},
        'unverified': {},
        'paused day': {'day': {'pausedUntil': '2026-10-07T09:00:00Z'}},
        # 3 of 3 started today: freeing guns's place starts nothing (guns's own 2 left aside)
        'total spent': {'total': 3, 'starts': [{'day': '2026-10-06T09:00:00Z', 'task': 'a task',
                                                'at': '2026-10-06T15:00:00Z', 'by': 'wait'}] * 3},
        # ships's plan item blocked by its own ask, not by the place
        'plan item held otherwise': {'ships_next': (), 'plan': [SHIPS_ITEM],
                                     'ships_asks': [{'id': 1, 'run': 'git push', 'why': 'push',
                                                     'at': '2026-10-06T15:00:00Z'}]},
    }[case])
    if case == 'plan item held otherwise':
        job_one(tmp_path)
    states = {100: State.UNVERIFIED} if case == 'unverified' else None
    assert not any('holding a place' in line
                   for line in board(tmp_path, sid=SID_C, pid=102, states=states, brief=True).splitlines())
    assert not holds_place(tmp_path, states)


def test_the_header_names_the_coordinator_and_only_it_is_pointed_to_its_instructions(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    text = board(tmp_path, sid=SID_C, pid=102)
    first, second, rest = text.split('\n', 2)
    assert first.startswith('Acme: coordinator terrain (running). ')
    assert second.startswith('You are the coordinator: your instructions are ') and second.endswith('coordinator.md')
    assert 'terrain (' not in rest  # its own row is the header
    other = board(tmp_path)
    assert 'You are the coordinator' not in other
    assert other.splitlines()[0].startswith('Acme: coordinator terrain (running). ')


def test_only_the_coordinator_is_told_when_its_notebook_is_over_its_size(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    notebook = project(tmp_path) / '.claude' / 'session-roles' / '_coordinator.md'
    notebook.write_text('# Notebook\n' + 'word ' * 1_400, encoding='utf-8')
    assert 'Notebook' not in board(tmp_path, sid=SID_C, pid=102)
    notebook.write_text('# Notebook\n' + 'word ' * 1_600, encoding='utf-8')
    third = board(tmp_path, sid=SID_C, pid=102).splitlines()[2]
    assert third == ('Notebook: 1,602 words, over 1,500: prune it now (standing choices stay; dated entries over a '
                     'week old, superseded and finished ones go).')
    assert 'Notebook' not in board(tmp_path)


def test_the_board_shows_three_next_tasks_at_most_and_cuts_every_line(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': 'd' * 200, 'next': ['n1', 'n2', 'n3', 'n4', 'n5'],
                                                'stuck': 's' * 200, 'at': '2026-10-06T19:00:00Z'})
    text = board(tmp_path)
    assert '  next: j1 n1; j2 n2; j3 n3' in text and 'n4' not in text
    assert max(len(line) for line in text.splitlines()) <= 120 and text.count('...') == 2


def test_a_session_idle_or_waiting_ten_minutes_or_more_shows_for_how_long(tmp_path):
    # The heartbeat's sign that a cleared session stopped without a Done or Stuck line (a usage limit, an error).
    seen_all(tmp_path)  # j209: idle, not unseen
    crew(tmp_path)
    now_ms = 1791316800000  # NOW, in milliseconds
    write_record(tmp_path, 100, SID_A, statusUpdatedAt=now_ms - 25 * 60_000)
    write_record(tmp_path, 101, SID_B, status='waiting', waitingFor='permission',
                 statusUpdatedAt=now_ms - 3 * 3_600_000)
    write_record(tmp_path, 102, SID_C, status='busy', statusUpdatedAt=now_ms - 3 * 3_600_000)
    write_record(tmp_path, 103, SID_D, statusUpdatedAt=now_ms - 5 * 60_000)
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'UI')))
    text = board(tmp_path)
    assert 'guns (idle for 25 min; no status)' in text
    assert 'ships (waiting (permission) for 3 h; no status)' in text
    assert 'terrain (busy; no status)' in text  # a running turn is never stopped
    assert 'UI (idle; no status)' in text  # under ten minutes: still between turns


def test_a_session_whose_process_could_not_be_checked_shows_unknown_never_a_guess(tmp_path):
    crew(tmp_path, statuses=('busy', 'idle', 'idle'))
    write_record(tmp_path, 101, SID_B, statusUpdatedAt=1791316800000 - 25 * 60_000)  # NOW less 25 min
    text = board(tmp_path, sid=SID_C, pid=102, states={100: State.UNVERIFIED, 101: State.UNVERIFIED})
    assert 'guns (unknown; no status)' in text  # its record said busy
    assert 'ships (unknown; no status)' in text  # idle for 25 min: the time goes with the state


def test_an_unchecked_session_whose_record_waits_says_it_may_and_counts_as_waiting(tmp_path):
    crew(tmp_path)
    write_record(tmp_path, 101, SID_B, status='waiting', waitingFor='permission')
    with_spaces(tmp_path, Space('Game', 'the play itself.', ('guns', 'ships')))
    text = board(tmp_path, sid=SID_C, pid=102, states={101: State.UNVERIFIED})
    assert 'ships (unknown (may be waiting: permission); no status)' in text
    assert '[Game] 2 running: 1 unknown, 1 waits on the user\n' in text  # coordinator.md §7's waiting rules still fire


def test_a_status_whose_time_cannot_be_read_says_so(tmp_path):
    seen_all(tmp_path)  # j209: idle, not unseen
    crew(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': 'fits', 'next': [], 'stuck': '', 'at': 'yesterday'})
    assert 'ships (idle; status ? old): fits' in board(tmp_path)


def test_sessions_not_running_appear_only_with_work(tmp_path):
    crew(tmp_path)
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'UI')))
    put_file(tmp_path, SID_D, 'UI.', updatedAt='2026-10-06T19:00:00Z',
             backlog=[request(SID_A, 'guns', job='draw the ammo counter')])
    assert 'open me: UI, 1 ready (top: j1 draw the ammo counter)' in board(tmp_path)  # j161: was `not running: ...`
    with sessions._writing(project(tmp_path)) as conn:  # UI finishes j1 (backlog done; spec W)
        store.close_job(conn, 1, 'done', '2026-10-06T19:30:00Z', 'command')
    assert 'UI' not in board(tmp_path)


def test_the_board_writes_nothing_and_clears_nothing_out(tmp_path):
    crew(tmp_path)
    old = put_file(tmp_path, SID_D, 'Long closed.')  # a file the listing would clear out
    folder = project(tmp_path) / '.claude' / 'session-roles'
    before = sorted(path.name for path in folder.iterdir())
    assert sessions.run_board(tmp_path, me(tmp_path), NOW, state_of=lambda p, s: State.RUNNING) == 0
    assert sorted(path.name for path in folder.iterdir()) == before and old.exists()


def test_the_board_refuses_in_a_project_not_set_up(tmp_path):
    plain = project(tmp_path, 'Input', set_up=False)
    write_record(tmp_path, 100, SID_A, cwd=str(plain))
    with pytest.raises(sessions.Refusal, match='not set up'):
        sessions.run_board(tmp_path, me(tmp_path), NOW)


def test_the_coordinators_own_requests_wait_and_stuck_line_sit_under_the_header(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    put_file(tmp_path, SID_C, 'Coordinator.', status={'doing': 'the day', 'next': [], 'stuck': 'waiting for Robin',
                                                      'at': '2026-10-06T19:50:00Z'},
             backlog=[request(SID_A, 'guns', job='place the turret bug')],
             waiting=wait_on(SID_B, 'ships', job='a decision'))
    head, _, rest = board(tmp_path, sid=SID_C, pid=102).partition('\n\n')
    assert '\n  stuck, needs Robin: waiting for Robin' in head and '\n  waits on ships: a decision' in head
    assert '\n  open: 1 from guns: place the turret bug (' in head and 'turret bug' not in rest


def test_a_status_written_this_minute_reads_under_a_minute_old(tmp_path):
    seen_all(tmp_path)  # j209: idle, not unseen
    crew(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': 'fits', 'next': [], 'stuck': '', 'at': '2026-10-06T19:59:31Z'})
    assert 'ships (idle; status under a minute old): fits' in board(tmp_path)


def test_twelve_sessions_writing_at_the_caps_fit_in_about_two_thousand_tokens(tmp_path):
    sids = [f'{n:08x}-0000-4000-8000-000000000000' for n in range(12)]
    long = 'x' * 200
    for n, sid in enumerate(sids):
        write_record(tmp_path, 200 + n, sid, status='busy')
        write_transcript(tmp_path, sid, jsonl(title(sid, f'session {n}')))
        put_file(tmp_path, sid, 'Part.', status={'doing': long, 'next': [long] * 5, 'stuck': long,
                                                 'at': '2026-10-06T19:00:00Z'},
                 backlog=[request(sids[n - 1], f'session {n - 1}', job=long)] * 3,
                 waiting=wait_on(sids[n - 1], f'session {n - 1}', job=long))
    text = board(tmp_path, sid=sids[0], pid=200)
    # about 2,000 tokens; a cleared: line on each (stage 2) adds about 700 characters (8,685 measured)
    # + the Jobs block: blank, summary, intake (stage 3)
    assert len(text.splitlines()) <= 12 * 5 + 6 and len(text) <= 8000


def test_the_board_shows_the_day_and_each_sessions_clearance_beside_what_it_is_doing(tmp_path):
    crew(tmp_path, statuses=('busy', 'idle', 'idle'))
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102,
                     day={'id': '2026-10-06T19:12:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': 20},
                     grants={SID_A: {'name': 'guns', 'count': 3, 'tasks': 'attachments tasks 5-7',
                                     'granted': '2026-10-06T19:30:00Z', 'pid': 100, 'procStart': str(START + 100)}})
    put_file(tmp_path, SID_A, 'Weapons.', status={'doing': 'attachments task 5', 'next': ['task 6'], 'stuck': '',
                                                  'at': '2026-10-06T19:48:00Z'},
             starts=[{'day': '2026-10-06T19:12:00Z', 'task': 'attachments task 5', 'at': '2026-10-06T19:31:00Z',
                      'by': 'grant', 'grant': '2026-10-06T19:30:00Z'}])
    text = board(tmp_path, sid=SID_C, pid=102)
    since = sessions._clock('2026-10-06T19:12:00Z')
    assert f'Day: open since {since}, normal day, 1 of 3 places held (guns: busy), 1 of 20 started.' in text
    assert '  next: j1 task 6\n  cleared: 2 of 3 left (attachments tasks 5-7)' in text


def test_the_board_says_when_no_day_is_open_or_when_it_closed(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    assert 'Day: none open.' in board(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day={'id': '2026-10-06T09:00:00Z',
                                                             'closed': '2026-10-06T19:00:00Z'})
    assert f'Day: closed at {sessions._clock("2026-10-06T19:00:00Z")}.' in board(tmp_path)


# -- spaces (spec 2026-10-14-spaces-design §3) ----------------------------------------------------

GATES_ASKED = '2026-10-06T19:50:00Z'  # mixed_crew's ask, 10 min before NOW
# j171 M3: 1 when the ask and NOW share a local day; 0 in a zone whose midnight falls between them (UTC+4)
GATES_NEW_TODAY = int(datetime.fromisoformat(GATES_ASKED.replace('Z', '+00:00')).astimezone().date()
                      == NOW.astimezone().date())


def mixed_crew(root):
    """guns busy with a command for the user; ships idle, stuck, waiting on guns; terrain the coordinator; UI
    closed, holding a request; each triaged (j478 T: these boards pin other lines)."""
    crew(root, statuses=('busy', 'idle', 'idle'))
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, triage=triaged())
    put_file(root, SID_A, 'Weapons.', status={'doing': 'attachments plan, task 5', 'next': ['task 6', 'task 7'],
                                              'stuck': '', 'at': '2026-10-06T19:48:00Z'},
             asks=[{'id': 1, 'run': 'Scripts/gates.ps1 -All', 'why': 'the gates need the GPU',
                    'at': GATES_ASKED}])
    put_file(root, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'),
             status={'doing': 'nothing', 'next': [], 'stuck': 'which hull?', 'at': '2026-10-06T19:30:00Z'})
    put_file(root, SID_D, 'UI.', backlog=[request(SID_A, 'guns', job='draw the ammo counter')])
    write_transcript(root, SID_D, jsonl(title(SID_D, 'UI')))


def test_the_board_without_spaces_is_unchanged(tmp_path):
    # Captured whole at 142fbca, before the board learned spaces (plan review R-M8); the first line carries the time.
    mixed_crew(tmp_path)
    assert board(tmp_path).split('\n', 1)[1] == (
        f'Day: none open.\n\nQuestions: 1 open ({GATES_NEW_TODAY} new today); oldest guns a1, 10 min.\n'  # j171 D4
        'guns (busy; status 12 min old): attachments plan, task 5\n  next: j1 task 6; j2 task 7\n'
        '  run: Scripts/gates.ps1 -All\nships (idle; status 30 min old): nothing\n  stuck, needs Robin: which hull?\n'
        '  waits on guns: fit the craft guns\nopen me: UI, 1 ready (top: j3 draw the ammo counter)'  # j161
        '\n\nJobs: 0 past intake, 3 at intake, 0 done today.\n  intake: 3 (guns 2, UI 1)')  # stage 3; stage 4: guns' next lines are jobs


def test_the_board_groups_sessions_by_space_with_counts(tmp_path):
    mixed_crew(tmp_path)
    with_spaces(tmp_path, Space('Game', 'the play itself.', ('guns', 'ships')), Space('World', 'maps.', ('terrain',)),
                Space('Interface', 'screens.', ('ui',)))
    assert board(tmp_path).split('\n', 1)[1] == (
        'Day: none open.\n\n'
        f'Questions: 1 open ({GATES_NEW_TODAY} new today); oldest guns a1, 10 min.\n'  # j171 D4
        '[Game] 2 running: 1 busy, 2 wait on the user\n'
        'guns (busy; status 12 min old): attachments plan, task 5\n  next: j1 task 6; j2 task 7\n'
        '  run: Scripts/gates.ps1 -All\nships (idle; status 30 min old): nothing\n  stuck, needs Robin: which hull?\n'
        '  waits on guns: fit the craft guns\n'
        '[Interface] 0 running\n'
        'open me: UI, 1 ready (top: j3 draw the ammo counter)'  # j161: was `not running: UI (1 open: ...)`
        '\n\nJobs: 0 past intake, 3 at intake, 0 done today.\n  intake: 3 (guns 2, UI 1)')  # stage 3; stage 4: guns' next lines are jobs


def test_a_space_counts_an_unchecked_session_unknown_never_busy(tmp_path):
    mixed_crew(tmp_path)
    with_spaces(tmp_path, Space('Game', 'the play itself.', ('guns', 'ships')))
    text = board(tmp_path, states={100: State.UNVERIFIED})  # guns: its record says busy
    assert '[Game] 2 running: 1 unknown, 2 wait on the user\n' in text


def test_the_board_puts_unplaced_and_renamed_sessions_under_no_space_last(tmp_path):
    crew(tmp_path)
    with_spaces(tmp_path, Space('World', 'maps.', ('terrain', 'rifles')))  # guns was called rifles once
    lines = board(tmp_path).splitlines()
    assert lines.index('[World] 1 running') < lines.index('[No space] 2 running')
    assert lines[lines.index('[No space] 2 running') + 1].startswith('guns (')
    assert sum(line.startswith('[') for line in lines) == 2


def test_a_stuck_line_says_who_can_unstick_it_and_a_wait_is_not_said_twice(tmp_path):
    # Board truth §3: needs the user, waiting on a session (its name now, its last name when closed, else its id's
    # start), or blocked. A line from before kinds is the user's.
    crew(tmp_path)
    put_file(tmp_path, SID_D, 'UI.')
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'UI')))  # closed: no record
    put_file(tmp_path, SID_A, 'Weapons.', status={'doing': 'd', 'next': [], 'stuck': 'the gates are red',
                                                  'stuckOn': 'blocked', 'at': '2026-10-06T19:50:00Z'})
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': 'd', 'next': [], 'stuck': 'the hull plates',
                                                'stuckOn': SID_D, 'at': '2026-10-06T19:50:00Z'})
    put_file(tmp_path, SID_C, 'Maps.', status={'doing': 'd', 'next': [], 'stuck': 'which map?',
                                               'at': '2026-10-06T19:50:00Z'})
    text = board(tmp_path)
    assert '\n  stuck, blocked: the gates are red' in text
    assert '\n  stuck, waiting on UI: the hull plates' in text
    assert '\n  stuck, needs Robin: which map?' in text
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': 'd', 'next': [], 'stuck': 'the hull plates',
                                                'stuckOn': 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee',
                                                'at': '2026-10-06T19:50:00Z'})
    assert '\n  stuck, waiting on aaaaaaaa: the hull plates' in board(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'),
             status={'doing': 'd', 'next': [], 'stuck': 'fit the craft guns', 'stuckOn': SID_A,
                     'at': '2026-10-06T19:50:00Z'})
    text = board(tmp_path)
    assert '\n  waits on guns: fit the craft guns' in text and 'stuck, waiting on guns' not in text


def test_the_board_flags_a_stale_line_and_counts_empty_tabs_on_one_line(tmp_path):
    crew(tmp_path, statuses=('busy', 'idle', 'idle'))
    put_file(tmp_path, SID_A, 'Weapons.', status={'doing': 'task 5', 'next': [], 'stuck': '',
                                                  'at': '2026-10-06T19:20:00Z'})
    write_record(tmp_path, 103, SID_D, statusUpdatedAt=1791313200000)
    text = board(tmp_path)
    assert '\nguns (busy; status 40 min old, may be out of date): task 5' in text
    assert text.endswith('\n1 empty Claude tab (nothing typed since opened or cleared): use or close it.') and SID_D[:8] not in text


def test_the_jobs_block_lists_work_past_intake_furthest_first_and_counts_intake(tmp_path):
    crew(tmp_path)
    guns = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
    ships = {'CLAUDE_CODE_SESSION_ID': SID_B, 'CLAUDE_PID': '101'}
    cli(tmp_path, 'job', 'new', 'Fit the gun', **guns)
    cli(tmp_path, 'job', '--stage', 'build', **guns)
    cli(tmp_path, 'job', 'new', 'Craft hull', **ships)
    cli(tmp_path, 'job', '--stage', 'review', **ships)
    put_file(tmp_path, SID_C, 'Terrain.', backlog=[request(SID_A, 'guns', job='a ridge', text='SECRET'),
                                                   request(SID_B, 'ships', job='a pier')])
    cli(tmp_path, 'job', 'new', 'Finished', **guns)
    cli(tmp_path, 'job', 'done', **guns)
    text = board(tmp_path)
    block = text[text.index('Jobs:'):].splitlines()
    assert block == [
        'Jobs: 2 past intake, 2 at intake, 1 done today.',
        '  j2  review  Craft hull  (ships; current; under a minute in review; your request)',
        '  j1  build  Fit the gun  (guns; current; under a minute in build; your request)',
        '  intake: 2 (terrain 2)',
    ]
    assert 'SECRET' not in text


def test_a_jobs_facts_lead_its_line_so_a_long_title_never_cuts_them(tmp_path):
    crew(tmp_path)
    guns = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
    cli(tmp_path, 'job', 'new', 'Fit the gun ' + 'x' * 128, **guns)  # 140 characters: the median title here
    cli(tmp_path, 'job', '--stage', 'build', **guns)
    conn = store.connect(project(tmp_path) / '.claude' / 'session-roles' / store.DB_NAME)
    try:
        store.add_job_fact(conn, 1, 'committed', '1a2b3c4', '2026-10-06T19:00:00Z')
    finally:
        conn.close()
    line = next(line for line in board(tmp_path).splitlines() if line.startswith('  j1 '))
    assert line.startswith('  j1  build  [committed 1a2b3c4]  Fit the gun x') and len(line) <= 120


def test_a_project_with_no_jobs_has_no_jobs_block(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.')
    assert 'Jobs:' not in board(tmp_path)


# -- j161: open me, held, can close on the text board (spec 2026-11-23 Part 1) ----------------------------------------

def _closed_lines(text, name='UI'):
    head = text.split('Jobs: ')[0]  # the Jobs block apart: its lines name owners too
    return [line for line in head.splitlines() if name in line]


def test_open_me_line(tmp_path):
    from test_board_json import closed_session, next_status
    crew(tmp_path)
    closed_session(tmp_path, status=next_status('panel', 'icons'))
    assert _closed_lines(board(tmp_path)) == ['open me: UI, 2 ready (top: j1 panel)']
    assert 'open me: UI, 2 ready (top: j1 panel)' in board(tmp_path, brief=True)  # M6: brief shows it too


def test_held_only_is_quiet(tmp_path):
    from test_board_json import closed_session, own_job
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Guns.')
    first = own_job(tmp_path, SID_A, 'the recoil')
    closed_session(tmp_path)
    own_job(tmp_path, SID_D, 'the panel', after=[first])
    own_job(tmp_path, SID_D, 'the icons', after=[first])
    assert _closed_lines(board(tmp_path)) == ['UI: closed, 2 held']


def test_closed_without_work_dropped(tmp_path):
    from test_board_json import closed_session
    crew(tmp_path)
    closed_session(tmp_path, status={'doing': 'the panel', 'next': [], 'stuck': '', 'at': '2026-10-06T19:00:00Z'})
    assert _closed_lines(board(tmp_path)) == []


def test_unanswered_ask_not_open_me(tmp_path):
    # spec [M7]: an unanswered ask waits on the user, not the session: shown as asks you, never open me
    from test_board_json import closed_session
    crew(tmp_path)
    closed_session(tmp_path, asks=[{'id': 1, 'run': '', 'why': 'Which icon set?', 'at': '2026-10-06T19:50:00Z'}],
                   askLast=1)
    text = board(tmp_path)
    lines = text.splitlines()
    assert 'open me' not in text and lines[lines.index('UI: closed') + 1] == '  asks you: Which icon set?'


def test_unanswered_ask_holds_only_the_job_it_blocks(tmp_path):
    # ruling R4: a job an unanswered ask blocks is not ready; the session's others are
    from test_board_json import closed_session, own_job
    crew(tmp_path)
    closed_session(tmp_path)
    blocked = own_job(tmp_path, SID_D, 'the panel')
    own_job(tmp_path, SID_D, 'the icons')
    put_file(tmp_path, SID_D, 'UI.', asks=[{'id': 1, 'run': '', 'why': 'Which panel?', 'at': '2026-10-06T19:50:00Z',
                                           'blocks': blocked}], askLast=1)
    assert _closed_lines(board(tmp_path))[0] == 'open me: UI, 1 ready (top: j2 the icons)'


def test_closed_coordinator_line_says_coordinator(tmp_path):
    from test_board_json import closed_session, next_status
    crew(tmp_path)
    coordinated(tmp_path)
    closed_session(tmp_path, status=next_status('the day'))
    coordinator_file(tmp_path, SID_D, 999, START + 999)
    assert 'open me: UI (coordinator), 1 ready (top: j1 the day)' in board(tmp_path).splitlines()


def test_can_close_line(tmp_path):
    idle_since = 1791316800000 - (sessions.CLOSE_IDLE_MINUTES + 5) * 60_000
    for pid, sid, name in ((100, SID_A, 'guns'), (101, SID_B, 'ships')):
        write_record(tmp_path, pid, sid, statusUpdatedAt=idle_since)
        write_transcript(tmp_path, sid, jsonl(title(sid, name)))
    line = f'can close: ships (nothing queued, idle {sessions.CLOSE_IDLE_MINUTES + 5} min)'
    assert line in board(tmp_path).splitlines() and line in board(tmp_path, brief=True).splitlines()
    assert sessions.CLOSE_IDLE_MINUTES == sessions.HOLD_IDLE_MINUTES
    import sessions_advance
    import sessions_base
    assert sessions_advance.HOLD_IDLE_MINUTES is sessions_base.HOLD_IDLE_MINUTES  # moved, importers kept (M3)


def _can_close(root, sid, pid=101, minutes=None, work=0, **record):
    """can_close for one running session, idle `minutes` (default CLOSE_IDLE_MINUTES + 5)."""
    minutes = sessions.CLOSE_IDLE_MINUTES + 5 if minutes is None else minutes
    write_record(root, pid, sid, statusUpdatedAt=1791316800000 - minutes * 60_000, **record)
    env = me(root, sid=SID_A, pid=100)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, lambda p, s: State.RUNNING, caller=caller)
    row = next(row for row in directory.running if row.session_id == sid)
    return sessions.can_close(row, sessions.project_coordinator(caller.root), directory,
                              sessions.load_session_files(caller.root), work, NOW, project_agents(caller.root))


def test_can_close_exclusions(tmp_path):
    crew(tmp_path)
    assert _can_close(tmp_path, SID_B) is True  # plain idle
    assert _can_close(tmp_path, SID_B, work=1) is False
    assert _can_close(tmp_path, SID_B, minutes=sessions.CLOSE_IDLE_MINUTES - 1) is False
    assert _can_close(tmp_path, SID_B, status='busy') is False
    put_file(tmp_path, SID_B, 'Craft.', asks=[{'id': 1, 'run': '', 'why': 'Hull colour?', 'at': '2026-10-06T19:50:00Z'}],
             askLast=1)
    assert _can_close(tmp_path, SID_B) is False  # an unanswered ask
    put_file(tmp_path, SID_B, 'Craft.')
    put_file(tmp_path, SID_A, 'Weapons.', waiting=wait_on(SID_B, 'ships'))
    assert _can_close(tmp_path, SID_B) is False  # waited on by another running session
    put_file(tmp_path, SID_A, 'Weapons.')
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102,
                     parks={SID_B: {'by': 'coordinator', 'since': '2026-10-06T19:00:00Z', 'until': None,
                                    'reason': 'review'}})
    assert _can_close(tmp_path, SID_B) is False  # parked
    coordinator_file(tmp_path, SID_C, 102, START + 102,
                     grants={SID_B: {'name': 'ships', 'count': 1, 'tasks': 'j9', 'granted': '2026-10-06T13:00:00Z',
                                     'pid': 101, 'procStart': str(START + 101)}})
    assert _can_close(tmp_path, SID_B) is False  # holds a grant
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    assert _can_close(tmp_path, SID_B) is True
    assert _can_close(tmp_path, SID_C, pid=102) is False  # the coordinator
    # final review I3: an idle main loop while its agents run is still working: closing the tab would lose their run
    sessions.run_agents(tmp_path, me(tmp_path, sid=SID_B, pid=101), NOW, 1)
    assert _can_close(tmp_path, SID_B) is False
    from test_board_json import board_json, session
    assert session(board_json(tmp_path), 'ships')['canClose'] is False
    assert not [line for line in board(tmp_path).splitlines() if line.startswith('can close: ships')]
    sessions.run_agents(tmp_path, me(tmp_path, sid=SID_B, pid=101), NOW, 0)
    assert _can_close(tmp_path, SID_B) is True


def test_can_close_is_false_on_an_unverified_row(tmp_path):
    # M4: R5 unverified rows never
    crew(tmp_path)
    write_record(tmp_path, 101, SID_B, statusUpdatedAt=1791316800000 - (sessions.CLOSE_IDLE_MINUTES + 5) * 60_000)
    env = me(tmp_path, sid=SID_A, pid=100)
    caller = sessions.find_caller(tmp_path, env)
    directory = sessions.build_directory(tmp_path, env, NOW, lambda p, s: State.UNVERIFIED if p == 101
                                         else State.RUNNING, caller=caller)
    row = next(row for row in directory.running if row.session_id == SID_B)
    assert row.status.endswith(', unverified')
    assert sessions.can_close(row, None, directory, sessions.load_session_files(caller.root), 0, NOW, {}) is False


def test_a_parked_closed_session_reads_closed_parked(tmp_path):
    # M5: parked, not held
    from test_board_json import closed_session, next_status
    crew(tmp_path)
    coordinated(tmp_path)
    closed_session(tmp_path, status=next_status('panel'))
    coordinator_file(tmp_path, SID_C, 102, START + 102,
                     parks={SID_D: {'by': 'coordinator', 'since': '2026-10-06T19:00:00Z', 'until': None,
                                    'reason': 'review'}})
    assert 'UI: closed, parked' in board(tmp_path).splitlines()


# -- j161 final review I1, I2: ready and passed over on the board's rows ----------------------------------------------

def _head(text, name):
    return next(line for line in text.splitlines() if line.startswith(f'{name} ('))


def test_a_running_row_shows_its_ready_count(tmp_path):
    # I1: the coordinator orders fewest ready first by the board's `N ready`: running rows carry it, brief too
    from test_board_json import next_status, own_job
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Guns.', status=next_status('recoil', 'spread'))
    own_job(tmp_path, SID_A, 'the hull', stage='spec')  # UNBUILT: work, never ready
    for brief in (False, True):
        text = board(tmp_path, sid=SID_B, pid=101, brief=brief)
        assert _head(text, 'guns').endswith('; 2 ready): nothing'), _head(text, 'guns')
        assert 'ready' not in _head(text, 'ships')  # none ready: no count


def test_a_row_with_ready_work_advance_will_not_offer_says_why(tmp_path):
    # j191: the board said `N ready` for sessions advance's _ready passed over (no next line, a release, an ask)
    from test_board_json import next_status, own_job
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, released={SID_B: '2026-10-06T19:58:00Z'})
    put_file(tmp_path, SID_A, 'Guns.', status=next_status('recoil', 'spread'))
    first = sessions.load_session_files(project(tmp_path))[SID_A].next_jobs[0]
    sessions.run_ask(tmp_path, me(tmp_path), NOW, None, 'Which colour?', None, job=f'j{first}')  # attended: whole
    put_file(tmp_path, SID_B, 'Craft.', status=next_status('hull'))
    write_record(tmp_path, 103, SID_D)
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'UI')))
    put_file(tmp_path, SID_D, 'UI.')
    own_job(tmp_path, SID_D, 'the panel')
    text = board(tmp_path, sid=SID_C, pid=102)
    assert _head(text, 'guns').endswith('; 1 ready, not offered: asks the user): nothing'), _head(text, 'guns')
    assert _head(text, 'ships').endswith(f'; 1 ready, not offered: released by hand at {_clock("2026-10-06T19:58:00Z")})'
                                         ': nothing'), _head(text, 'ships')
    assert _head(text, 'UI').endswith('; no status; 1 ready, not offered: no next line)'), _head(text, 'UI')
    coordinator_file(tmp_path, SID_C, 102, START + 102, released={SID_B: '2026-10-06T19:45:00Z'})  # lapsed
    assert _head(board(tmp_path, sid=SID_C, pid=102), 'ships').endswith('; 1 ready): nothing')


def test_a_busy_or_waiting_row_with_ready_work_adds_no_not_offered(tmp_path):
    # j191 review M1: busy on its last open job (no next line) read `not offered: no next line`; the row shows busy and
    # waiting already
    from test_board_json import next_status, own_job
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    write_record(tmp_path, 100, SID_A, status='busy')
    put_file(tmp_path, SID_A, 'Guns.')
    own_job(tmp_path, SID_A, 'the recoil')
    write_record(tmp_path, 101, SID_B, status='waiting', waitingFor='permission')
    put_file(tmp_path, SID_B, 'Craft.', status=next_status('hull'))
    text = board(tmp_path, sid=SID_C, pid=102)
    assert _head(text, 'guns').endswith('; no status; 1 ready)'), _head(text, 'guns')
    assert 'not offered' not in _head(text, 'ships'), _head(text, 'ships')


def _hours_ago(hours):
    return _stamp(NOW - timedelta(hours=hours))


def test_a_row_with_ready_work_waiting_past_passed_over_hours_is_marked(tmp_path):
    # I2: ready work since the oldest ready job's creation, no start since: passed over, text and JSON
    from test_board_json import board_json, closed_entry, closed_session, own_job, session
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Guns.')
    own_job(tmp_path, SID_A, 'the recoil', at=_hours_ago(PASSED_OVER_HOURS + 6))
    own_job(tmp_path, SID_A, 'the spread', at=_hours_ago(2))
    closed_session(tmp_path)
    own_job(tmp_path, SID_D, 'the panel', at=_hours_ago(PASSED_OVER_HOURS + 1))
    text = board(tmp_path, sid=SID_B, pid=101)
    assert f'; 2 ready, passed over {PASSED_OVER_HOURS + 6}h)' in _head(text, 'guns')
    assert f'open me: UI, 1 ready, passed over {PASSED_OVER_HOURS + 1}h (top: j3 the panel)' in text.splitlines()
    data = board_json(tmp_path, sid=SID_B, pid=101)
    assert session(data, 'guns')['passedOver'] == PASSED_OVER_HOURS + 6
    assert closed_entry(data, SID_D)['passedOver'] == PASSED_OVER_HOURS + 1
    assert 'passedOver' not in session(data, 'ships')


def test_ready_work_younger_than_passed_over_hours_is_not_marked(tmp_path):
    from test_board_json import board_json, own_job, session
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Guns.')
    own_job(tmp_path, SID_A, 'the recoil', at=_hours_ago(PASSED_OVER_HOURS - 1))
    assert _head(board(tmp_path, sid=SID_B, pid=101), 'guns').endswith('; no status; 1 ready)')
    assert 'passedOver' not in session(board_json(tmp_path, sid=SID_B, pid=101), 'guns')


def test_a_recent_start_resets_passed_over(tmp_path):
    # I2: since = the later of the latest start (a grant spent, a wait freed) and the oldest ready job's creation
    from test_board_json import board_json, own_job, session
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Guns.', starts=[{'day': '', 'task': 'j1', 'at': _hours_ago(PASSED_OVER_HOURS + 9),
                                                'by': 'grant', 'grant': ''},
                                               {'day': '', 'task': 'j1', 'at': _hours_ago(3), 'by': 'grant',
                                                'grant': ''}])
    own_job(tmp_path, SID_A, 'the recoil', at=_hours_ago(PASSED_OVER_HOURS + 30))
    assert 'passed over' not in _head(board(tmp_path, sid=SID_B, pid=101), 'guns')
    assert 'passedOver' not in session(board_json(tmp_path, sid=SID_B, pid=101), 'guns')


def test_a_cleared_idle_session_whose_agents_work_is_not_flagged_as_holding_the_place(tmp_path):
    # j395 review M2: idle only in its main loop; its agents work, so the place is in use
    holding_setting(tmp_path)
    assert sessions.run_agents(tmp_path, me(tmp_path, sid=SID_A, pid=100), NOW, 1) == 0
    assert not holds_place(tmp_path)
