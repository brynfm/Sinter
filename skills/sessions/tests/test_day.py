"""Tests for `day` and `grant`: the coordinator's working day, and its clearance for each session's next tasks."""
import shlex
import shutil
import socket
import sys
from datetime import datetime, timedelta, timezone

import pytest

import sessions
import sessions_store as store
from job_helpers import made
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, crew, jsonl, me,
                     project, put_file, refuse_database, title, write_record, write_transcript)

RECENT = 1791316500000  # five minutes before NOW, in milliseconds, as a record's statusUpdatedAt
LATER = RECENT + 6 * 60_000  # a minute after NOW


def at(milliseconds):
    """A record's statusUpdatedAt as the grant refusal prints it: local time, hours and minutes."""
    return datetime.fromtimestamp(milliseconds / 1000, timezone.utc).astimezone().strftime('%H:%M')


def coordinated_crew(root, **fields):
    """guns, ships and terrain running here; terrain (process 102) is the coordinator."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, **fields)


def day(root, action, sid=SID_C, pid=102, **options):
    return sessions.run_day(root, me(root, sid=sid, pid=pid), NOW, action, state_of=alive, **options)


def role(root):
    return sessions.load_coordinator(project(root))


def grant(root, session, count, tasks='attachments tasks 5-7', now=NOW):
    return sessions.run_grant(root, me(root, sid=SID_C, pid=102), now, session, count, tasks, state_of=alive)


def ui(root, **fields):
    """A fourth session running here: UI (process 103)."""
    write_record(root, 103, SID_D, **fields)
    write_transcript(root, SID_D, jsonl(title(SID_D, 'UI')))


def test_the_coordinator_opens_a_day_with_three_at_once_unlimited_and_no_grants(tmp_path, capsys):
    coordinated_crew(tmp_path, grants={SID_A: {'name': 'guns', 'count': 2, 'tasks': 'old', 'granted': 'x'}})
    assert day(tmp_path, 'open', unlimited=True) == 0
    assert capsys.readouterr().out == 'Day open: normal day, 3 working at once, unlimited tasks.\n'
    assert role(tmp_path).day == sessions.Day(id='2026-10-06T20:00:00Z', closed='', auto=False, at_once=3,
                                              total=None)
    assert role(tmp_path).grants == () and role(tmp_path).holder == SID_C


def test_day_set_at_once_with_pace_on_says_pace_sets_places(tmp_path, capsys):
    coordinated_crew(tmp_path)
    assert sessions.run_usage(tmp_path, me(tmp_path, sid=SID_A, pid=100), NOW, seven_day=20,
                              seven_day_resets='2026-10-10T08:00:00Z') == 0  # far under even pace: 2 places scale to 3
    assert day(tmp_path, 'open', unlimited=True, pace=True) == 0
    capsys.readouterr()
    assert day(tmp_path, 'set', at_once=2) == 0
    assert capsys.readouterr().out.endswith('Pace sets places now (3); --at-once applies when pace is off.\n')
    assert day(tmp_path, 'set', total=5) == 0  # no --at-once: no note
    assert 'Pace sets places' not in capsys.readouterr().out
    assert day(tmp_path, 'set', at_once=2, pace=False) == 0  # pace off: --at-once applies, no note
    assert 'Pace sets places' not in capsys.readouterr().out


def test_a_day_opens_only_on_a_total_chosen_a_number_or_unlimited(tmp_path):
    """j364 (Robin 2026-10-20): the total is a number or unlimited on purpose, never left unset by accident."""
    coordinated_crew(tmp_path)
    with pytest.raises(sessions.Refusal, match=r"Choose today's total: --total N, .* or --unlimited"):
        day(tmp_path, 'open')
    with pytest.raises(sessions.Refusal, match='--total or --unlimited, not both'):
        day(tmp_path, 'open', total=5, unlimited=True)
    assert role(tmp_path).day is None


def test_day_is_the_running_coordinators_alone(tmp_path):
    coordinated_crew(tmp_path)
    with pytest.raises(sessions.Refusal, match='terrain is the coordinator, not this session'):
        day(tmp_path, 'open', unlimited=True, sid=SID_A, pid=100)
    (project(tmp_path) / '.claude' / 'rules' / 'sessions.md').write_text(
        sessions.render_agreement(sessions._template(), 'Robin', 'sessions.py', ''), encoding='utf-8')
    with pytest.raises(sessions.Refusal, match='This project has no coordinator'):
        day(tmp_path, 'open', unlimited=True)
    assert role(tmp_path).day is None


def test_the_coordinator_keeps_its_commands_after_its_own_clear(tmp_path):
    coordinated_crew(tmp_path)
    write_record(tmp_path, 102, SID_D)  # terrain (process 102) ran /clear: it is now conversation D
    assert day(tmp_path, 'open', unlimited=True, sid=SID_D) == 0


def test_day_without_the_records_says_to_tell_the_user(tmp_path):
    coordinated_crew(tmp_path)
    shutil.rmtree(tmp_path / 'sessions')  # Claude Code's records cannot be read
    with pytest.raises(sessions.Refusal, match='whether this session holds the coordinator role cannot be checked'):
        day(tmp_path, 'open', unlimited=True)


def test_one_day_at_a_time_and_autonomous_mode_needs_no_total(tmp_path):
    """j385: an autonomous day without --total opens unlimited."""
    coordinated_crew(tmp_path)
    day(tmp_path, 'open', unlimited=True)
    with pytest.raises(sessions.Refusal, match='A day is open since'):
        day(tmp_path, 'open', unlimited=True)
    day(tmp_path, 'close')
    assert day(tmp_path, 'open', auto=True) == 0
    assert (role(tmp_path).day.auto, role(tmp_path).day.total) == (True, None)
    day(tmp_path, 'close')
    assert day(tmp_path, 'open', auto=True, total=20, at_once=2) == 0
    assert (role(tmp_path).day.auto, role(tmp_path).day.at_once, role(tmp_path).day.total) == (True, 2, 20)


def test_day_set_changes_the_open_days_numbers_and_mode(tmp_path, capsys):
    coordinated_crew(tmp_path)
    with pytest.raises(sessions.Refusal, match='No day is open'):
        day(tmp_path, 'set', at_once=2)
    day(tmp_path, 'open', total=12)
    capsys.readouterr()
    assert day(tmp_path, 'set', at_once=2, auto=True) == 0
    assert capsys.readouterr().out == 'Day set: auto day, 2 working at once, at most 12 tasks.\n'
    assert day(tmp_path, 'set', unlimited=True) == 0
    assert (role(tmp_path).day.auto, role(tmp_path).day.total) == (True, None)
    capsys.readouterr()
    day(tmp_path, 'set', auto=False, unlimited=True)
    assert (role(tmp_path).day.auto, role(tmp_path).day.total) == (False, None)
    assert capsys.readouterr().out.endswith('Day set: normal day, 2 working at once, unlimited tasks.\n')
    with pytest.raises(sessions.Refusal, match='--total or --unlimited, not both'):
        day(tmp_path, 'set', total=5, unlimited=True)


def test_day_close_stops_go_and_clears_the_grants(tmp_path, capsys):
    coordinated_crew(tmp_path)
    with pytest.raises(sessions.Refusal, match='No day is open'):
        day(tmp_path, 'close')
    day(tmp_path, 'open', unlimited=True)
    sessions.write_coordinator(project(tmp_path), {**role(tmp_path).data, 'grants': {
        SID_A: {'name': 'guns', 'count': 2, 'tasks': 'tasks 1-2', 'granted': '2026-10-06T20:00:00Z'}}},
        '2026-10-06T20:00:00Z')
    capsys.readouterr()
    assert day(tmp_path, 'close') == 0
    assert capsys.readouterr().out == 'Day closed: go now stops every session; the grants are cleared.\n'
    assert role(tmp_path).day.closed == '2026-10-06T20:00:00Z' and role(tmp_path).grants == ()


def test_day_close_asks_for_a_notebook_prune(tmp_path, capsys):
    coordinated_crew(tmp_path)
    notebook = project(tmp_path) / '.claude' / 'session-roles' / '_coordinator.md'
    notebook.write_text('# Notebook\n' + 'word ' * 600, encoding='utf-8')
    day(tmp_path, 'open', unlimited=True)
    capsys.readouterr()
    assert day(tmp_path, 'close') == 0
    assert capsys.readouterr().out.splitlines()[1] == (
        'Notebook: 602 words (keep it under 1,500): prune it now (standing choices stay; dated entries over a week '
        'old, superseded and finished ones go).')


@pytest.mark.parametrize('options, refusal', [
    ({'at_once': 0}, '--at-once must be 1 or more'),
    ({'total': 0}, '--total must be 1 or more'),
])
def test_day_refuses_numbers_below_one(tmp_path, options, refusal):
    coordinated_crew(tmp_path)
    with pytest.raises(sessions.Refusal, match=refusal):
        day(tmp_path, 'open', **options)


def test_a_day_the_busy_database_refuses_changes_nothing(tmp_path, monkeypatch):
    coordinated_crew(tmp_path)
    refuse_database(monkeypatch)
    with pytest.raises(store.StoreBusy):
        day(tmp_path, 'open', unlimited=True)
    assert role(tmp_path).day is None


def test_grant_clears_a_session_for_its_next_tasks_and_replaces_or_takes_back_its_grant(tmp_path, capsys):
    coordinated_crew(tmp_path)
    day(tmp_path, 'open', unlimited=True)
    capsys.readouterr()
    assert grant(tmp_path, 'guns', 3) == 0
    assert capsys.readouterr().out == ('guns is cleared for its next 3 tasks: attachments tasks 5-7. Send it the '
                                       'handover now.\n')
    assert role(tmp_path).grants == (sessions.Grant(
        session_id=SID_A, name='guns', count=3, tasks='attachments tasks 5-7', granted='2026-10-06T20:00:00Z',
        pid=100, proc_start=START + 100),)
    grant(tmp_path, 'guns', 1, 'task 8')
    assert [(g.count, g.tasks) for g in role(tmp_path).grants] == [(1, 'task 8')]
    capsys.readouterr()
    assert grant(tmp_path, 'guns', 0, None) == 0
    assert capsys.readouterr().out == ('guns is no longer cleared; it holds a place only while busy or while the user '
                                       'talks to it.\n')
    assert role(tmp_path).grants == ()


def test_grant_refuses_with_no_day_a_bad_count_the_coordinator_itself_or_a_session_not_running(tmp_path):
    coordinated_crew(tmp_path)
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'UI')))
    put_file(tmp_path, SID_D, 'UI.', updatedAt='2026-10-06T19:00:00Z')  # registered, not running
    with pytest.raises(sessions.Refusal, match='No day is open'):
        grant(tmp_path, 'guns', 1)
    day(tmp_path, 'open', unlimited=True)
    for session, count, refusal in (('guns', 11, '--count must be 0 to 10'), ('terrain', 1, 'does no project work'),
                                    ('UI', 1, 'UI is not running'), ('nobody', 1, 'No session in this project')):
        with pytest.raises(sessions.Refusal, match=refusal):
            grant(tmp_path, session, count)
    with pytest.raises(sessions.Refusal, match='needed for a count above 0'):
        grant(tmp_path, 'guns', 2, None)
    assert role(tmp_path).grants == ()


def test_grant_refuses_past_the_days_total_counting_starts_and_other_sessions_clearance(tmp_path):
    coordinated_crew(tmp_path)
    ui(tmp_path)
    day(tmp_path, 'open', total=5)
    started = {'day': '2026-10-06T20:00:00Z', 'task': 'a task', 'at': '2026-10-06T20:00:00Z', 'by': 'wait'}
    put_file(tmp_path, SID_A, 'Weapons.', starts=[started, started])  # guns started two today
    grant(tmp_path, 'ships', 2)  # two cleared, none started
    with pytest.raises(sessions.Refusal, match="pass today's total of 5: 2 started, 2 cleared for other sessions, "
                                               'and 2 more'):
        grant(tmp_path, 'UI', 2)
    assert grant(tmp_path, 'UI', 1) == 0
    with pytest.raises(sessions.Refusal, match='2 started, 1 cleared for other sessions, and 3 more'):
        grant(tmp_path, 'ships', 3)  # its own old clearance does not count against it
    assert grant(tmp_path, 'ships', 2) == 0


def spoke(root, sid, pid, now=NOW - timedelta(minutes=5)):
    """The mod's `spoke` when the user prompts a session: five minutes before NOW unless a test says otherwise."""
    return sessions.run_spoke(root, me(root, sid=sid, pid=pid), now)


def test_grant_refuses_a_session_not_working_once_the_days_working_sessions_are_full(tmp_path):
    coordinated_crew(tmp_path)
    write_record(tmp_path, 100, SID_A, status='busy')  # guns: a turn is running
    spoke(tmp_path, SID_B, 101)  # ships: the user spoke to it five minutes ago
    ui(tmp_path)
    day(tmp_path, 'open', unlimited=True, at_once=2)
    with pytest.raises(sessions.Refusal, match=rf'2 sessions hold places \(guns: busy, ships: the user spoke at '
                                               rf'{at(RECENT)}, holds to {at(RECENT + 10 * 60_000)}\), '
                                               r'and the day allows 2 at once: wait for one to finish, take back '
                                               r'one that is cleared and idle \(grant SESSION --count 0\), or ask the user'):
        grant(tmp_path, 'UI', 1)
    assert grant(tmp_path, 'guns', 2) == 0  # already working: clearing it adds no one


def test_a_lowered_number_names_who_still_holds_a_place(tmp_path, capsys):
    coordinated_crew(tmp_path)
    write_record(tmp_path, 100, SID_A, status='busy')
    write_record(tmp_path, 101, SID_B, status='busy')
    day(tmp_path, 'open', unlimited=True, at_once=2)
    capsys.readouterr()
    day(tmp_path, 'set', at_once=2)
    assert 'hold places' not in capsys.readouterr().out
    day(tmp_path, 'set', at_once=1)
    assert '2 hold places now (guns: busy, ships: busy), 1 over: ' in capsys.readouterr().out


def test_a_refusal_names_when_the_users_prompt_stops_holding_the_place(tmp_path):
    """j191: `ships: you spoke at 23:48` was read by the coordinator as its own message, and it waited for a heartbeat.
    The refusal names the user, when the hold lapses (ACTIVE_MINUTES on), and, as the way to wait, a `plan add` that
    works: the open jobs of that session alone, none named without one."""
    coordinated_crew(tmp_path)
    write_record(tmp_path, 100, SID_A, status='busy')
    spoke(tmp_path, SID_B, 101)
    ui(tmp_path)
    day(tmp_path, 'open', unlimited=True, at_once=2)
    with pytest.raises(sessions.Refusal) as refused:
        grant(tmp_path, 'UI', 1)
    text = str(refused.value)
    assert f'ships: the user spoke at {at(RECENT)}, holds to {at(RECENT + 10 * 60_000)})' in text
    assert 'you spoke' not in text and 'plan add' not in text
    panel, menu, gun = made(tmp_path, SID_D, 'Panel'), made(tmp_path, SID_D, 'Menu'), made(tmp_path, SID_A, 'Gun')
    with pytest.raises(sessions.Refusal) as refused:
        grant(tmp_path, 'UI', 2, f'fix "it", j{panel}, j{gun}, j99, j{menu}')
    text = str(refused.value)
    command = f'sessions.py plan add UI --count 2 --tasks "j{panel}, j{menu}"'
    assert (f'at once: wait with `{command}`: it is granted and sent by itself once a place frees; do not repeat '
            'grant. Or take back one that') in text
    *_, name, _, count, _, tasks = shlex.split(command)
    assert sessions.run_plan(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'add', session=name, count=int(count),
                             tasks=tasks, item=None, before=None, state_of=alive) == 0


def test_a_sessions_own_turn_ending_holds_no_place(tmp_path):
    """j289: a session idle after its own turn (its Done sent, a request recorded) held a place ten more minutes,
    and every hand-over that followed was refused once. Only the user's prompt counts, never its own state."""
    coordinated_crew(tmp_path)
    write_record(tmp_path, 100, SID_A, status='busy')  # guns: a turn is running
    write_record(tmp_path, 101, SID_B, statusUpdatedAt=RECENT)  # ships went idle five minutes ago, on its own
    ui(tmp_path)
    day(tmp_path, 'open', unlimited=True, at_once=2)
    assert grant(tmp_path, 'UI', 1) == 0  # guns and UI: ships holds none


def test_the_users_prompt_holds_a_place_for_ten_minutes(tmp_path):
    coordinated_crew(tmp_path)
    write_record(tmp_path, 100, SID_A, status='busy')
    ui(tmp_path)
    day(tmp_path, 'open', unlimited=True, at_once=2)
    spoke(tmp_path, SID_B, 101, now=NOW - timedelta(minutes=9))
    with pytest.raises(sessions.Refusal, match=r'2 sessions hold places \(guns: busy, ships: the user spoke at'):
        grant(tmp_path, 'UI', 1)
    assert grant(tmp_path, 'UI', 1, now=NOW + timedelta(minutes=2)) == 0  # eleven minutes on: ships holds none


def test_a_session_whose_only_change_is_its_start_holds_no_place(tmp_path):
    """A window reload restarts every session, and each record's state then dates from its start: no sign that the
    user is talking to it (Robin, 2026-10-15: "working 4 of 3" after a reload, the grant refused for ten minutes)."""
    coordinated_crew(tmp_path)
    write_record(tmp_path, 100, SID_A, status='busy')  # guns: a turn is running
    write_record(tmp_path, 101, SID_B, startedAt=RECENT - 1_500, statusUpdatedAt=RECENT)  # ships: just restarted
    ui(tmp_path)
    day(tmp_path, 'open', unlimited=True, at_once=2)
    assert grant(tmp_path, 'UI', 1) == 0  # guns and UI: ships's start holds no place


def test_taking_back_a_grant_frees_an_idle_sessions_place_and_the_users_prompt_still_holds_one(tmp_path, capsys):
    coordinated_crew(tmp_path)
    write_record(tmp_path, 100, SID_A, status='busy')  # guns: a turn is running
    ui(tmp_path)
    day(tmp_path, 'open', unlimited=True, at_once=2)
    grant(tmp_path, 'ships', 2)
    with pytest.raises(sessions.Refusal, match=r'2 sessions hold places \(guns: busy, ships: cleared\)'):
        grant(tmp_path, 'UI', 1)
    capsys.readouterr()
    assert grant(tmp_path, 'ships', 0, None) == 0
    assert capsys.readouterr().out == ('ships is no longer cleared; it holds a place only while busy or while the user '
                                       'talks to it.\n')
    assert role(tmp_path).data['released'] == {SID_B: '2026-10-06T20:00:00Z'}
    spoke(tmp_path, SID_B, 101, now=NOW + timedelta(minutes=1))  # the user talks to ships after the release
    with pytest.raises(sessions.Refusal, match=r'2 sessions hold places \(guns: busy, ships: the user spoke at'):
        grant(tmp_path, 'UI', 1, now=NOW + timedelta(minutes=2))


def parked(root, sid):
    """A park written straight into the coordinator's record, its grant left standing (as `park` never leaves it):
    the place rule alone is tested."""
    data = role(root).data
    data['parks'] = {sid: {'by': 'coordinator', 'since': '2026-10-06T19:30:00Z', 'until': None, 'reason': 'review'}}
    sessions.write_coordinator(project(root), data, '2026-10-06T19:30:00Z')


def test_a_parked_idle_session_holds_no_place(tmp_path):
    coordinated_crew(tmp_path)
    write_record(tmp_path, 100, SID_A, status='busy')  # guns: a turn is running
    ui(tmp_path)
    day(tmp_path, 'open', unlimited=True, at_once=2)
    grant(tmp_path, 'ships', 2)
    parked(tmp_path, SID_B)  # ships: cleared, idle, parked
    assert grant(tmp_path, 'UI', 1) == 0  # guns and UI: ships holds none


def test_a_parked_session_the_user_talks_to_holds_a_place(tmp_path):
    coordinated_crew(tmp_path)
    write_record(tmp_path, 100, SID_A, status='busy')
    ui(tmp_path)
    day(tmp_path, 'open', unlimited=True, at_once=2)
    spoke(tmp_path, SID_B, 101)
    parked(tmp_path, SID_B)
    with pytest.raises(sessions.Refusal, match=r'2 sessions hold places \(guns: busy, ships: the user spoke at'):
        grant(tmp_path, 'UI', 1)


def test_a_parked_busy_session_holds_a_busy_place(tmp_path):
    coordinated_crew(tmp_path)
    write_record(tmp_path, 100, SID_A, status='busy')
    write_record(tmp_path, 101, SID_B, status='busy')
    ui(tmp_path)
    day(tmp_path, 'open', unlimited=True, at_once=2)
    parked(tmp_path, SID_B)
    with pytest.raises(sessions.Refusal, match=r'2 sessions hold places \(guns: busy, ships: busy\)'):
        grant(tmp_path, 'UI', 1)


def test_grant_refuses_a_busy_session_while_another_busy_one_holds_the_only_place(tmp_path):
    # j293: a session already holding a place is no exemption when the others fill every place
    coordinated_crew(tmp_path)
    write_record(tmp_path, 100, SID_A, status='busy')
    write_record(tmp_path, 101, SID_B, status='busy')
    day(tmp_path, 'open', unlimited=True, at_once=1)
    with pytest.raises(sessions.Refusal, match=r'2 sessions hold places \(guns: busy, ships: busy\)'):
        grant(tmp_path, 'ships', 1)


def test_a_release_of_a_session_with_no_grant_takes_nothing_back(tmp_path, capsys):
    coordinated_crew(tmp_path)
    day(tmp_path, 'open', unlimited=True)
    capsys.readouterr()
    assert grant(tmp_path, 'ships', 0, None) == 0
    assert capsys.readouterr().out == 'ships has no grant: nothing to take back.\n'
    assert role(tmp_path).data.get('released', {}) == {}


def test_a_new_grant_or_ten_minutes_passing_drops_a_release(tmp_path):
    coordinated_crew(tmp_path)
    ui(tmp_path)
    day(tmp_path, 'open', unlimited=True)
    grant(tmp_path, 'ships', 1)
    grant(tmp_path, 'ships', 0, None)
    grant(tmp_path, 'UI', 1, now=NOW + timedelta(minutes=1))
    grant(tmp_path, 'UI', 0, None, now=NOW + timedelta(minutes=1))
    grant(tmp_path, 'UI', 1, now=NOW + timedelta(minutes=2))  # a new grant replaces UI's release
    assert role(tmp_path).data['released'] == {SID_B: '2026-10-06T20:00:00Z'}
    grant(tmp_path, 'guns', 1, now=NOW + timedelta(minutes=11))  # ships's is past the window: dropped
    assert role(tmp_path).data['released'] == {}


def test_a_release_stamped_ahead_of_now_is_dropped_at_the_next_grant(tmp_path):
    # j191 review M2: another clock's stamp 30 min ahead was kept, and held its session from ready 40 min
    coordinated_crew(tmp_path, released={SID_B: '2026-10-06T20:30:00Z'})
    ui(tmp_path)
    day(tmp_path, 'open', unlimited=True)
    grant(tmp_path, 'UI', 1)
    assert role(tmp_path).data['released'] == {}


def test_a_release_the_file_holds_damaged_is_read_as_none(tmp_path):
    coordinated_crew(tmp_path, released={SID_B: 'not a time', 'not an id!': '2026-10-06T20:00:00Z'})
    write_record(tmp_path, 100, SID_A, status='busy')
    spoke(tmp_path, SID_B, 101)
    ui(tmp_path)
    day(tmp_path, 'open', unlimited=True, at_once=2)
    with pytest.raises(sessions.Refusal, match=r'2 sessions hold places \(guns: busy, ships: the user spoke at'):
        grant(tmp_path, 'UI', 1)
    coordinator_file(tmp_path, SID_C, 102, START + 102, released=['not', 'a', 'map'], day=role(tmp_path).data['day'])
    with pytest.raises(sessions.Refusal, match=r'2 sessions hold places \(guns: busy, ships: the user spoke at'):
        grant(tmp_path, 'UI', 1)


def test_a_closed_sessions_grant_counts_against_nothing_and_can_be_taken_back(tmp_path, capsys):
    coordinated_crew(tmp_path)
    ui(tmp_path)
    put_file(tmp_path, SID_D, 'UI.', updatedAt='2026-10-06T19:00:00Z')
    day(tmp_path, 'open', total=4)
    grant(tmp_path, 'UI', 3)
    (tmp_path / 'sessions' / '103.json').unlink()  # UI closes
    assert grant(tmp_path, 'guns', 4) == 0  # UI's three count against nothing while no running session holds them
    capsys.readouterr()
    assert grant(tmp_path, 'UI', 0, None) == 0
    assert grant(tmp_path, 'UI', 0, None) == 0
    assert capsys.readouterr().out == 'UI is no longer cleared.\nUI has no grant: nothing to take back.\n'
    assert [g.name for g in role(tmp_path).grants] == ['guns']


def test_a_grant_left_behind_by_a_clear_and_a_restart_is_replaced_by_the_sessions_name(tmp_path):
    coordinated_crew(tmp_path)
    day(tmp_path, 'open', total=6)
    grant(tmp_path, 'guns', 3)
    (tmp_path / 'sessions' / '100.json').unlink()  # guns ran /clear and was restarted:
    write_record(tmp_path, 200, SID_D)  # now conversation D in process 200, which the user named guns again
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'guns')))
    assert grant(tmp_path, 'guns', 3) == 0
    assert [(g.session_id, g.count) for g in role(tmp_path).grants] == [(SID_D, 3)]


def test_a_grant_the_busy_database_refuses_changes_nothing(tmp_path, monkeypatch):
    coordinated_crew(tmp_path)
    day(tmp_path, 'open', unlimited=True)
    refuse_database(monkeypatch)
    with pytest.raises(store.StoreBusy):
        grant(tmp_path, 'guns', 3)
    assert role(tmp_path).grants == ()


def test_a_resumed_coordinator_wins_over_its_old_record_that_cannot_be_checked(tmp_path, capsys):
    coordinated_crew(tmp_path)
    write_record(tmp_path, 200, SID_C)  # terrain resumed in process 200; process 102's record was left behind

    def reused(pid, start):  # Windows gave 102 to a process it will not let anyone open
        return sessions.State.UNVERIFIED if pid == 102 else sessions.State.RUNNING

    assert sessions.run_day(tmp_path, me(tmp_path, sid=SID_C, pid=200), NOW, 'open', unlimited=True, state_of=reused) == 0
    assert capsys.readouterr().out.startswith('Day open: ')
    records = sessions.load_records(tmp_path, sessions.machine_stamp(sys.platform, socket.gethostname()))[0]
    assert sessions.holder_record(role(tmp_path), records, reused).pid == 200
    assert sessions.holder_record(role(tmp_path), [r for r in records if r.pid != 200], reused).pid == 102
