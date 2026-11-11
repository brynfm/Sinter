"""Day roll (j68 T7, spec D6): in an autonomous project `day roll` closes yesterday's day and opens today's at the
project's start hour, with the last day's settings; grants of sessions still on a current job carry, the rest drop;
the pending plan items dropped are reported. Local time = sessions_autonomous.LOCAL_ZONE (no tzset on Windows)."""
import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

import sessions
import sessions_autonomous
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, START, alive, cli, coordinated, coordinator_file, crew, me, project,
                     put_file)

AT = '2026-10-06T05:00:00Z'
PLUS_TWO = timezone(timedelta(hours=2))
MINUS_FIVE = timezone(timedelta(hours=-5))
YESTERDAY = datetime(2026, 10, 6, 6, 0, tzinfo=timezone.utc)  # 08:00 local (+2), 6 October
ROLL = datetime(2026, 10, 7, 6, 30, tzinfo=timezone.utc)  # 08:30 local (+2), 7 October
BEFORE_START = datetime(2026, 10, 7, 5, 0, tzinfo=timezone.utc)  # 07:00 local (+2)
NO_FIRST_DAY = 'no roll: no earlier day to carry; open the first day with day open'


@pytest.fixture(autouse=True)
def zone(monkeypatch):
    monkeypatch.setattr(sessions_autonomous, 'LOCAL_ZONE', PLUS_TWO)


def status(*next_lines):
    return {'doing': '', 'next': list(next_lines), 'stuck': '', 'at': AT}


def coordinator(root):
    return me(root, sid=SID_C, pid=102)


def setting(root, mode='autonomous', opened=YESTERDAY, close=True, plan=True):
    """guns (100) j1 recoil, j2 spread; ships (101) j3 hull; terrain (102) the coordinator. A day opened at `opened`
    (auto, 3 at once, total 5, pace on), guns and ships granted, a plan p1 guns j1, p2 ships j3, p3 guns j2; closed
    when `close`. `opened` None: no day ever opened."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102)
    put_file(root, SID_A, 'Weapons.', status=status('recoil', 'spread'))
    put_file(root, SID_B, 'Craft.', status=status('hull'))
    if mode is not None:
        with sessions._writing(project(root)) as conn:
            store.set_setting(conn, 'mode', mode)
    env = coordinator(root)
    if opened is None:
        return
    assert sessions.run_day(root, env, opened, 'open', at_once=3, total=5, auto=True, pace=True,
                            state_of=alive) == 0
    if plan:
        for session, tasks in (('guns', 'j1'), ('ships', 'j3'), ('guns', 'j2')):
            assert sessions.run_plan(root, env, opened, 'add', session=session, count=1, tasks=tasks,
                                     state_of=alive) == 0
    for session, tasks in (('guns', 'j1'), ('ships', 'j3')):
        assert sessions.run_grant(root, env, opened, session, 1, tasks, state_of=alive) == 0
    if close:
        assert sessions.run_day(root, env, opened + timedelta(hours=10), 'close', state_of=alive) == 0


def roll(root, capsys, now=ROLL, as_json=True):
    capsys.readouterr()
    assert sessions.run_day_roll(root, coordinator(root), now, as_json=as_json, state_of=alive) == 0
    out = capsys.readouterr().out
    return json.loads(out) if as_json else out.strip()


def data(root):
    return sessions.load_coordinator(project(root)).data


def test_a_closed_yesterday_rolls_at_the_start_hour(tmp_path, capsys):
    setting(tmp_path)
    got = roll(tmp_path, capsys)
    assert got['rolled'] is True and got['day'] == sessions._stamp(ROLL)


def test_a_roll_writes_todays_open_day(tmp_path, capsys):
    setting(tmp_path)
    roll(tmp_path, capsys)
    day = data(tmp_path)['day']
    assert day['id'] == sessions._stamp(ROLL) and day['closed'] is None


def test_a_roll_exactly_at_the_start_hour_rolls(tmp_path, capsys):
    setting(tmp_path)
    assert roll(tmp_path, capsys, now=datetime(2026, 10, 7, 6, 0, tzinfo=timezone.utc))['rolled'] is True


def test_an_open_day_from_yesterday_is_closed_and_today_opened(tmp_path, capsys):
    setting(tmp_path, close=False)
    got = roll(tmp_path, capsys)
    assert got['rolled'] is True
    day = data(tmp_path)['day']
    assert day['id'] == sessions._stamp(ROLL) and day['closed'] is None


def test_twice_the_same_day_rolls_once(tmp_path, capsys):
    setting(tmp_path)
    assert roll(tmp_path, capsys)['rolled'] is True
    again = roll(tmp_path, capsys, now=ROLL + timedelta(hours=3))
    assert again == {'rolled': False, 'day': None, 'dropped': []}
    assert data(tmp_path)['day']['id'] == sessions._stamp(ROLL)


def test_before_the_start_hour_nothing_rolls(tmp_path, capsys):
    setting(tmp_path)
    before = data(tmp_path)
    assert roll(tmp_path, capsys, now=BEFORE_START) == {'rolled': False, 'day': None, 'dropped': []}
    assert data(tmp_path) == before


def test_the_start_hour_comes_from_the_project_setting(tmp_path, capsys):
    setting(tmp_path)
    with sessions._writing(project(tmp_path)) as conn:
        store.set_setting(conn, 'dayStart', '09:00')
    assert roll(tmp_path, capsys)['rolled'] is False  # 08:30 local
    assert roll(tmp_path, capsys, now=ROLL + timedelta(minutes=30))['rolled'] is True


def test_an_attended_project_never_rolls(tmp_path, capsys):
    setting(tmp_path, mode=None)
    before = data(tmp_path)
    assert roll(tmp_path, capsys, as_json=False) == 'no roll'
    assert data(tmp_path) == before


def test_a_day_closed_by_hand_today_is_not_reopened(tmp_path, capsys):
    setting(tmp_path, opened=ROLL - timedelta(minutes=20))  # opened 08:10 local today, then closed
    before = data(tmp_path)
    assert roll(tmp_path, capsys, now=ROLL + timedelta(hours=11))['rolled'] is False
    assert data(tmp_path) == before


def test_today_keeps_the_last_days_settings(tmp_path, capsys):
    setting(tmp_path)
    roll(tmp_path, capsys)
    day = data(tmp_path)['day']
    assert (day['atOnce'], day['total'], day.get('pace')) == (3, 5, True)


def test_a_normal_last_day_rolls_to_an_auto_day(tmp_path, capsys):
    setting(tmp_path, close=False)
    assert sessions.run_day(tmp_path, coordinator(tmp_path), YESTERDAY, 'set', auto=False, state_of=alive) == 0
    roll(tmp_path, capsys)
    assert data(tmp_path)['day']['mode'] == 'auto'


def test_no_earlier_day_opens_nothing(tmp_path, capsys):
    setting(tmp_path, opened=None)
    before = data(tmp_path)
    assert roll(tmp_path, capsys, as_json=False) == NO_FIRST_DAY
    assert data(tmp_path) == before


def test_an_unreadable_day_record_opens_nothing(tmp_path, capsys):
    setting(tmp_path, close=False)
    record = data(tmp_path)
    record['day'] = {**record['day'], 'id': 'not a stamp'}
    sessions.write_coordinator(project(tmp_path), record, sessions._stamp(YESTERDAY))
    assert roll(tmp_path, capsys) == {'rolled': False, 'day': None, 'dropped': []}
    assert data(tmp_path)['day']['id'] == 'not a stamp'


def test_a_session_not_the_coordinator_is_refused_after_start(tmp_path):
    setting(tmp_path)
    with pytest.raises(sessions.Refusal, match="the coordinator's"):
        sessions.run_day_roll(tmp_path, me(tmp_path), ROLL, as_json=True, state_of=alive)


def test_a_start_hour_the_clock_change_skips_rolls_at_the_first_moment_after(tmp_path, capsys, monkeypatch):
    # Europe/London, 29 March 2026: 01:00 GMT jumps to 02:00 BST, so a 01:30 start never shows on the clock.
    monkeypatch.setattr(sessions_autonomous, 'LOCAL_ZONE', ZoneInfo('Europe/London'))
    setting(tmp_path, opened=datetime(2026, 3, 28, 8, 0, tzinfo=timezone.utc))
    with sessions._writing(project(tmp_path)) as conn:
        store.set_setting(conn, 'dayStart', '01:30')
    assert roll(tmp_path, capsys, now=datetime(2026, 3, 29, 1, 0, tzinfo=timezone.utc))['rolled'] is True


def test_an_unlimited_auto_day_rolls_unlimited(tmp_path, capsys):
    setting(tmp_path, close=False)
    record = data(tmp_path)  # an unlimited auto day (`day open --auto` refuses one; roll must not)
    record['day'] = {**record['day'], 'total': None}
    sessions.write_coordinator(project(tmp_path), record, sessions._stamp(YESTERDAY))
    assert roll(tmp_path, capsys)['rolled'] is True
    assert data(tmp_path)['day']['total'] is None


def test_the_dropped_list_names_jobs_and_the_plan_id_of_an_item_naming_none(tmp_path, capsys):
    setting(tmp_path, close=False)
    record = data(tmp_path)  # plan add refuses an item naming no job; an older record may hold one
    record['plan'][2]['tasks'] = 'tidy up'
    sessions.write_coordinator(project(tmp_path), record, sessions._stamp(YESTERDAY))
    got = roll(tmp_path, capsys)
    assert got['dropped'] == ['j1', 'j3', 'p3']


def test_a_roll_drops_the_plan_and_its_last_id(tmp_path, capsys):
    setting(tmp_path, close=False)
    record = data(tmp_path)
    record['planLast'] = 3
    sessions.write_coordinator(project(tmp_path), record, sessions._stamp(YESTERDAY))
    roll(tmp_path, capsys)
    assert not {'plan', 'planLast'} & set(data(tmp_path))


def test_the_text_says_what_carried_and_what_dropped(tmp_path, capsys):
    setting(tmp_path, close=False)
    assert roll(tmp_path, capsys, as_json=False) == 'rolled: 0 dropped: j1 j3 j2'


def notebook(root):
    path = project(root) / sessions.NOTEBOOK
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('Notes on the crew.', encoding='utf-8')


def test_the_text_roll_ends_with_the_notebook_prune_hint(tmp_path, capsys):
    setting(tmp_path, plan=False)
    notebook(tmp_path)
    assert roll(tmp_path, capsys, as_json=False).splitlines() == [
        'rolled: 0 dropped: none', sessions.notebook_line(project(tmp_path), at_close=True)]


def test_the_json_roll_stays_one_line_beside_a_notebook(tmp_path, capsys):
    setting(tmp_path)
    notebook(tmp_path)
    capsys.readouterr()
    sessions.run_day_roll(tmp_path, coordinator(tmp_path), ROLL, as_json=True, state_of=alive)
    assert len(capsys.readouterr().out.splitlines()) == 1


def test_nothing_dropped_says_none(tmp_path, capsys):
    setting(tmp_path, plan=False)
    assert roll(tmp_path, capsys, as_json=False) == 'rolled: 0 dropped: none'


def test_a_utc_stamp_late_on_the_previous_local_day_still_rolls(tmp_path, capsys, monkeypatch):
    # 04:30Z on 7 October = 23:30 on 6 October at -5: by UTC date it is today's, by local date yesterday's.
    monkeypatch.setattr(sessions_autonomous, 'LOCAL_ZONE', MINUS_FIVE)
    setting(tmp_path, opened=datetime(2026, 10, 7, 4, 30, tzinfo=timezone.utc))
    now = datetime(2026, 10, 7, 13, 30, tzinfo=timezone.utc)  # 08:30 local, 7 October
    assert roll(tmp_path, capsys, now=now)['rolled'] is True


def test_a_utc_stamp_early_on_the_local_day_counts_as_today(tmp_path, capsys):
    # 22:30Z on 6 October = 00:30 on 7 October at +2: by UTC date yesterday's, by local date today's.
    setting(tmp_path, opened=datetime(2026, 10, 6, 22, 30, tzinfo=timezone.utc))
    assert roll(tmp_path, capsys)['rolled'] is False


def test_a_busy_sessions_grant_carries_and_an_idle_ones_drops(tmp_path, capsys):
    setting(tmp_path, close=False)
    with sessions._writing(project(tmp_path)) as conn:
        store.make_current(conn, 1, AT)  # guns works on j1; ships has no current job
    assert roll(tmp_path, capsys, as_json=False).startswith('rolled: 1 ')
    assert set(data(tmp_path)['grants']) == {SID_A}


def test_a_closed_current_job_does_not_keep_its_grant(tmp_path, capsys):
    setting(tmp_path, close=False)
    with sessions._writing(project(tmp_path)) as conn:
        store.make_current(conn, 1, AT)
        conn.execute("UPDATE jobs SET closed_at = ? WHERE id = 1", (AT,))
    roll(tmp_path, capsys)
    assert data(tmp_path)['grants'] == {}


def test_the_json_shape(tmp_path, capsys):
    setting(tmp_path)
    got = roll(tmp_path, capsys)
    assert set(got) == {'rolled', 'day', 'dropped'}


def test_the_command_line_roll_in_an_attended_project(tmp_path, capsys):
    setting(tmp_path, mode=None)
    capsys.readouterr()
    assert cli(tmp_path, 'day', 'roll', '--json', CLAUDE_CODE_SESSION_ID=SID_C, CLAUDE_PID='102') == 0
    assert json.loads(capsys.readouterr().out) == {'rolled': False, 'day': None, 'dropped': []}


@pytest.mark.parametrize('mode, label', [('autonomous', 'autonomous'), (None, 'attended')])
def test_the_board_carries_the_project_mode(tmp_path, capsys, mode, label):
    setting(tmp_path, mode=mode)
    capsys.readouterr()
    assert sessions.run_board(tmp_path, coordinator(tmp_path), NOW, state_of=alive, as_json=True) == 0
    found = json.loads(capsys.readouterr().out)['projectMode']
    assert found['mode'] == (mode or 'attended') and found['dayStart'] == '08:00'
    assert found['label'].startswith(label)


def paused(root, until):
    """setting() with yesterday's day left open and paused until `until` (a UTC stamp), then rolled."""
    setting(root, close=False)
    assert sessions.run_day(root, coordinator(root), YESTERDAY, 'pause', until=until, reason='away till Monday',
                            state_of=alive) == 0


def test_a_pause_past_the_start_hour_carries_to_the_rolled_day(tmp_path, capsys):
    """Final review I3: the user paused until Monday; Saturday's roll keeps the day paused."""
    paused(tmp_path, '2026-10-09T06:00:00Z')
    assert roll(tmp_path, capsys)['rolled'] is True
    day = data(tmp_path)['day']
    assert (day.get('pausedUntil'), day.get('pauseReason')) == ('2026-10-09T06:00:00Z', 'away till Monday')


def test_a_pause_ended_before_the_roll_is_not_carried(tmp_path, capsys):
    paused(tmp_path, '2026-10-07T06:00:00Z')  # ended 30 minutes before ROLL
    assert roll(tmp_path, capsys)['rolled'] is True
    day = data(tmp_path)['day']
    assert 'pausedUntil' not in day and 'pauseReason' not in day
