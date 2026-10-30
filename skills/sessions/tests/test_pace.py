"""Pace scaling (j440, the user 2026-10-21): with the day's pace on, the places at once follow the week's use against
its even pace, so a week running under pace catches up and one running over slows down."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import sessions
from helpers import NOW, SID_A, SID_B, SID_C, SID_D, START, alive, cli, coordinated, coordinator_file, crew, jsonl, \
    me, project, title, write_record, write_transcript
from sessions_accounts import Account, Registry
from sessions_base import PACE_EXTRA_MAX
from sessions_coordination import Coordinator, Day
from sessions_pace import forward_pace, ForwardPace, paced, places_now, weekday_seconds, week_pace, WeekPace, window_pace

CASES = json.loads((Path(__file__).parent / 'pace_cases.json').read_text(encoding='utf-8'))
NOW_MS = int(NOW.timestamp() * 1000)
RECENT = 1791316500000  # five minutes before NOW, in milliseconds, as a record's statusUpdatedAt


def moment(text):
    return datetime.fromisoformat(text.replace('Z', '+00:00'))


def account(anchor, size, seven_day, now):
    stamp = now.isoformat()
    return Account(anchor=anchor, state='tracked', name=None, plan=None, size=size, first_seen=stamp, last_seen=stamp,
                   history=(), seven_day=seven_day, five_hour=None, at=stamp, switched_in_at=None, snoozed_at=None)


@pytest.mark.parametrize('case', CASES['windows'], ids=lambda case: case['name'])
def test_a_windows_pace_matches_the_side_bars_table(case):
    assert window_pace(case['sevenDay'], moment(case['now']), case['weekDays']) == WeekPace(case['used'], case['gone'])


@pytest.mark.parametrize('case', CASES['combined'], ids=lambda case: case['name'])
def test_the_combined_week_matches_the_side_bars_table(case):
    now = moment(case['now'])
    registry = Registry(accounts=tuple(account(index, item['size'], item['sevenDay'], now)
                                       for index, item in enumerate(case['accounts'])))
    assert week_pace(registry, None, now, case['weekDays']) == WeekPace(case['used'], case['gone'])


def test_one_tracked_account_paces_on_its_own_week_not_the_newest_reading():
    mine = {'percentUsed': 38, 'resetsAt': '2026-10-10T08:00:00Z'}
    other = {'sevenDay': {'percentUsed': 90, 'resetsAt': '2026-10-10T08:00:00Z'}}
    registry = Registry(accounts=(account(1, 20, mine, NOW),))
    assert week_pace(registry, other, NOW, 7) == WeekPace(38, 50)
    assert week_pace(Registry(), other, NOW, 7) == WeekPace(90, 50)  # nothing tracked: the newest reading's


def test_weekday_time_skips_the_weekend_by_local_day():
    friday, monday = moment('2026-10-09T12:00:00Z'), moment('2026-10-12T12:00:00Z')
    assert weekday_seconds(friday, monday) == 24 * 3600


def forward_registry(case, now):
    accounts = tuple(account(index, item['size'], item['sevenDay'], now) for index, item in enumerate(case['accounts']))
    return Registry(accounts=accounts, newest_anchor=case['inUse'], newest_at=now.isoformat())


@pytest.mark.parametrize('case', CASES['forward'], ids=lambda case: case['name'])
def test_forward_pace_matches_the_table(case):
    now = moment(case['now'])
    pace = forward_pace(forward_registry(case, now), None, now, case['weekDays'])
    if case['rho'] >= 25:
        assert pace.rho >= 25
    else:
        assert pace.rho == pytest.approx(case['rho'], abs=0.005)
    for base, places in case['places'].items():
        assert paced(int(base), pace) == places


def test_left_is_clamped_to_the_window():
    window = {'percentUsed': 104, 'resetsAt': '2026-10-10T08:00:00Z'}
    registry = Registry(accounts=(account(1, 20, window, NOW),), newest_anchor=1, newest_at=NOW.isoformat())
    pace = forward_pace(registry, None, NOW, 7)
    assert pace.rho == 0.0
    assert paced(3, pace) == 1
    under = Registry(accounts=(account(1, 20, {**window, 'percentUsed': -3}, NOW),), newest_anchor=1,
                     newest_at=NOW.isoformat())
    zero = Registry(accounts=(account(1, 20, {**window, 'percentUsed': 0}, NOW),), newest_anchor=1,
                    newest_at=NOW.isoformat())
    assert forward_pace(under, None, NOW, 7).rho == forward_pace(zero, None, NOW, 7).rho


def test_no_reset_time_leaves_the_base():
    window = {'percentUsed': 10, 'resetsAt': None}
    other = {'percentUsed': 10, 'resetsAt': '2026-10-10T08:00:00Z'}
    one = Registry(accounts=(account(1, 20, window, NOW),), newest_anchor=1, newest_at=NOW.isoformat())
    two = Registry(accounts=(account(1, 20, window, NOW), account(2, 5, other, NOW)), newest_anchor=2,
                   newest_at=NOW.isoformat())
    assert forward_pace(one, None, NOW, 7) is None
    assert forward_pace(two, None, NOW, 7) is None
    assert paced(3, None) == 3


def test_tracking_a_fresh_account_never_lowers_rho_under_even():
    now = moment('2026-10-22T20:22:00Z')
    gmail = account(1, 20, {'percentUsed': 63, 'resetsAt': '2026-10-27T18:00:00Z'}, now)
    fresh = account(2, 5, {'percentUsed': 0, 'resetsAt': (now + timedelta(days=7)).isoformat()}, now)
    alone = forward_pace(Registry(accounts=(gmail,), newest_anchor=1, newest_at=now.isoformat()), None, now, 7)
    both = forward_pace(Registry(accounts=(gmail, fresh), newest_anchor=1, newest_at=now.isoformat()), None, now, 7)
    assert alone.rho == pytest.approx(0.528, abs=0.005)
    assert both.rho == pytest.approx(0.623, abs=0.005)
    assert alone.rho < both.rho <= 1


def test_untracked_mode_paces_the_newest_reading():
    newest = {'sevenDay': {'percentUsed': 70, 'resetsAt': (NOW + timedelta(hours=2)).isoformat()}}
    assert forward_pace(Registry(), newest, NOW, 7).rho >= 25


@pytest.mark.parametrize('pace, base, places', [
    (ForwardPace(1, 1), 2, 2),
    (ForwardPace(0.749, 1), 2, 1),  # round half up
    (ForwardPace(0.75, 1), 2, 2),
    (ForwardPace(10, 1), 2, 2 + PACE_EXTRA_MAX),  # at most PACE_EXTRA_MAX more
    (ForwardPace(0, 1), 2, 1),  # never under one
])
def test_the_places_follow_the_forward_rate_over_even(pace, base, places):
    assert paced(base, pace) == places


def test_no_week_reading_or_no_reset_time_leaves_the_days_number():
    assert paced(3, None) == 3


def test_places_now_names_the_pace_as_a_share_of_even(monkeypatch):
    import sessions_pace
    now = moment('2026-10-22T20:22:00Z')
    registry = forward_registry(CASES['forward'][0], now)
    monkeypatch.setattr(sessions_pace, 'load_accounts', lambda path: registry)
    monkeypatch.setattr(sessions_pace, 'project_usage', lambda path: None)
    open_day = Day(id='d', closed='', auto=False, at_once=2, total=None, pace=True)
    coordinator = Coordinator(holder='h', pid=None, proc_start=None, since='', data={'budget': {'weekDays': 7}}, day=open_day)
    assert places_now(open_day, coordinator, Path('.'), now) == (1, '2 - 1: pace 63% of even until the resets')
    # rho 1.0: one window gone exactly as the week is, a seven-day week
    even_now = moment('2026-10-22T20:00:00Z')
    window = {'percentUsed': 50, 'resetsAt': (even_now + timedelta(days=3.5)).isoformat()}
    registry = Registry(accounts=(account(1, 1, window, even_now),), newest_anchor=1, newest_at=even_now.isoformat())
    assert places_now(open_day, coordinator, Path('.'), even_now) == (2, '2: pace 100% of even until the resets')


# ---- the day, grant, the board and the side bar ----------------------------------------------------------------------

def coordinated_crew(root):
    """guns, ships and terrain running here; terrain (process 102) is the coordinator; UI (103) runs too."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, budget={'weekDays': 7})
    write_record(root, 103, SID_D)
    write_transcript(root, SID_D, jsonl(title(SID_D, 'UI')))


def day(root, action, **options):
    return sessions.run_day(root, me(root, sid=SID_C, pid=102), NOW, action, state_of=alive, **options)


def grant(root, session, count=1):
    return sessions.run_grant(root, me(root, sid=SID_C, pid=102), NOW, session, count, 'its next task', state_of=alive)


def reading(root, percent):
    """A seven-day reading half way through its window (seven-day week: even pace by now 50%)."""
    assert sessions.run_usage(root, me(root, sid=SID_A, pid=100), NOW, seven_day=percent,
                              seven_day_resets='2026-10-10T08:00:00Z') == 0


def two_working(root):
    write_record(root, 100, SID_A, status='busy')  # guns: a turn is running
    write_record(root, 101, SID_B, status='busy')  # ships too


def role(root):
    return sessions.load_coordinator(project(root))


def test_pace_is_a_setting_the_day_keeps_and_the_next_day_inherits(tmp_path, capsys):
    coordinated_crew(tmp_path)
    day(tmp_path, 'open', unlimited=True, pace=True)
    assert role(tmp_path).day.pace and "3 working at once (the week's pace moves it)" in capsys.readouterr().out
    day(tmp_path, 'set', at_once=2)
    assert role(tmp_path).day.pace  # a set that does not name it keeps it
    day(tmp_path, 'close')
    day(tmp_path, 'open', unlimited=True)
    assert role(tmp_path).day.pace  # the next day inherits it
    day(tmp_path, 'set', pace=False)
    assert not role(tmp_path).day.pace


@pytest.mark.parametrize('argv, pace', [(('--pace', 'on'), True), (('--pace', 'off'), False), ((), None)])
def test_day_open_and_set_take_pace_on_or_off(tmp_path, monkeypatch, argv, pace):
    seen = []
    monkeypatch.setattr(sessions, 'run_day', lambda *args, **options: seen.append(options['pace']) or 0)
    assert cli(tmp_path, 'day', 'set', *argv) == 0
    assert cli(tmp_path, 'day', 'open', '--unlimited', *argv) == 0
    assert seen == [pace, pace]


def test_under_even_pace_a_place_more_lets_grant_clear_another_session(tmp_path):
    coordinated_crew(tmp_path)
    two_working(tmp_path)
    reading(tmp_path, 20)  # far under even pace: rho 1.6, two places scale to three
    day(tmp_path, 'open', unlimited=True, at_once=2)
    with pytest.raises(sessions.Refusal, match=r'the day allows 2 at once: wait'):
        grant(tmp_path, 'UI')
    day(tmp_path, 'set', pace=True)
    assert grant(tmp_path, 'UI') == 0


def test_over_even_pace_a_place_fewer_refuses_and_says_why(tmp_path):
    coordinated_crew(tmp_path)
    write_record(tmp_path, 100, SID_A, status='busy')
    reading(tmp_path, 65)  # over even pace: rho 0.70
    day(tmp_path, 'open', unlimited=True, at_once=2, pace=True)
    with pytest.raises(sessions.Refusal, match=r'the day allows 1 at once \(2 - 1: pace 70% of even until the resets\): wait'):
        grant(tmp_path, 'UI')


def board_json(root):
    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, alive, caller=caller)
    return sessions.board_data(root, caller, directory, sessions.load_session_files(caller.root), NOW, alive)


def test_the_board_carries_the_places_now_and_why(tmp_path, capsys):
    coordinated_crew(tmp_path)
    reading(tmp_path, 38)
    day(tmp_path, 'open', unlimited=True, pace=True)
    data = board_json(tmp_path)['day']
    assert (data['pace'], data['atOnce'], data['atOnceNow'], data['paceNote']) == \
        (True, 3, 4, '3 + 1: pace 124% of even until the resets')
    capsys.readouterr()
    assert sessions.run_board(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, state_of=alive) == 0
    assert 'of 4 places held, 3 + 1: pace 124% of even until the resets' in capsys.readouterr().out


def test_with_the_pace_on_and_no_reading_the_board_says_so(tmp_path):
    coordinated_crew(tmp_path)
    day(tmp_path, 'open', unlimited=True, pace=True)
    data = board_json(tmp_path)['day']
    assert (data['atOnceNow'], data['paceNote']) == (3, 'pace on, no week reading yet')


def ask(root, body):
    path = project(root) / '.claude' / 'session-roles' / 'dashboard' / 'requests' / f'{NOW_MS}-a1b2.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'at': NOW_MS, **body}), encoding='utf-8')


def requests(root, capsys):
    capsys.readouterr()
    assert sessions.run_requests(root, me(root, sid=SID_C, pid=102), NOW, state_of=alive) == 0
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_the_side_bars_pace_switch_sets_the_day(tmp_path, capsys):
    coordinated_crew(tmp_path)
    day(tmp_path, 'open', unlimited=True)
    ask(tmp_path, {'pace': True})
    assert requests(tmp_path, capsys)[0] == {
        'id': f'{NOW_MS}-a1b2', 'ok': True,
        'said': "Day set: normal mode, 3 working at once (the week's pace moves it), unlimited tasks."}
    assert role(tmp_path).day.pace
    ask(tmp_path, {'pace': 'yes'})
    assert requests(tmp_path, capsys)[0]['said'] == 'refused: pace must be true or false'
    assert role(tmp_path).day.pace
