"""Tests for the day's pause (`day pause`, `day resume`) and the daily usage budget (`budget`): stage B of the
planned-work design (docs/2026-10-14-planned-work-and-board-controls-design.md §B3, §B4)."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

import sessions
from helpers import patch_all  # noqa: E402
from helpers import (NOW, SID_A, SID_C, START, alive, coordinated, coordinator_file, crew, drop_coordinator, me,
                     no_record, project, read_coordinator)
from sessions import State

DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
GRANT = {'name': 'guns', 'count': 3, 'tasks': 'attachments tasks 5-7', 'granted': '2026-10-06T13:00:00Z', 'pid': 100,
         'procStart': str(START + 100)}
UNTIL = '2026-10-06T23:00:00Z'  # three hours after NOW
PAUSED = {**DAY, 'pausedUntil': UNTIL, 'pauseReason': 'Robin is playing'}
SPENT = "today's usage share is spent (1.1 days' worth): a warning, the day runs on; usage never pauses work"


def paced(root, day=DAY, grants=None):
    """guns, ships and terrain running here, terrain (process 102) the coordinator, with its day and grants."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, day=day, grants=grants or {})


def role(root):
    return sessions.load_coordinator(project(root))


def day(root, action, now=NOW, **options):
    return sessions.run_day(root, me(root, sid=SID_C, pid=102), now, action, state_of=alive, **options)


def go(root, task, now=NOW):
    return sessions.run_go(root, me(root), now, task, None, state_of=lambda p, start: State.RUNNING)


def grant(root, count, tasks='attachments tasks 5-7', now=NOW):
    return sessions.run_grant(root, me(root, sid=SID_C, pid=102), now, 'guns', count, tasks, state_of=alive)


def board_json(root, now=NOW):
    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, now, alive, caller=caller)
    return sessions.board_data(root, caller, directory, sessions.load_session_files(caller.root), now, alive)


def board_text(root, now=NOW):
    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, now, alive, caller=caller)
    return sessions.format_board(root, caller, directory, sessions.load_session_files(caller.root), now, alive)


def local(year, month, day_of_month, hour=0, minute=0, second=0):
    """A local wall-clock moment, as an aware datetime."""
    return datetime(year, month, day_of_month, hour, minute, second).astimezone()


# -- tomorrow --------------------------------------------------------------------------------------

@pytest.mark.parametrize('now', [NOW, local(2026, 10, 6, 23, 59, 59), local(2026, 10, 7, 0, 0, 0),
                                 local(2026, 3, 28, 12), local(2026, 10, 24, 12)])
def test_tomorrow_is_the_next_local_midnight(now):
    midnight = sessions._tomorrow(now)
    wall = midnight.astimezone()
    assert (wall.hour, wall.minute, wall.second) == (0, 0, 0)
    assert wall.date() == now.astimezone().date() + timedelta(days=1)
    assert now < midnight <= now + timedelta(hours=25)


# -- pause and resume ------------------------------------------------------------------------------

def test_the_coordinator_pauses_the_day_until_tomorrow_keeping_its_grants_then_resumes_it(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT})
    assert day(tmp_path, 'pause', until='tomorrow', reason='Robin is playing') == 0
    midnight = sessions._stamp(sessions._tomorrow(NOW))
    assert capsys.readouterr().out == (f'Day paused until {sessions._clock(midnight)}: Robin is playing. go and grant '
                                       'start nothing new until then; day resume lifts it.\n')
    current = role(tmp_path)
    assert (current.day.paused_until, current.day.pause_reason) == (midnight, 'Robin is playing')
    assert current.day.paused_at(NOW) and [g.session_id for g in current.grants] == [SID_A]
    assert current.data['day']['pausedUntil'] == midnight
    assert day(tmp_path, 'resume') == 0
    assert capsys.readouterr().out == 'Day resumed.\n'
    current = role(tmp_path)
    assert not current.day.paused_at(NOW) and current.day.paused_until == ''
    assert 'pausedUntil' not in current.data['day'] and [g.session_id for g in current.grants] == [SID_A]
    assert day(tmp_path, 'resume') == 0
    assert capsys.readouterr().out == 'The day is not paused.\n'


def test_pause_takes_a_stamp_and_a_later_pause_replaces_the_first(tmp_path):
    paced(tmp_path)
    day(tmp_path, 'pause', until=UNTIL, reason='first')
    day(tmp_path, 'pause', until='2026-10-06T21:00:00Z', reason='second')
    assert (role(tmp_path).day.paused_until, role(tmp_path).day.pause_reason) == ('2026-10-06T21:00:00Z', 'second')


@pytest.mark.parametrize('options, refusal', [
    ({'until': 'later', 'reason': 'x'}, '--until takes tomorrow or a stamp'),
    ({'until': '2026-10-06T20:00:00Z', 'reason': 'x'}, '--until must be later than now'),
    ({'until': 'tomorrow', 'reason': ''}, '--reason must be 1-200 characters'),
    ({'until': None, 'reason': 'x'}, '--until takes tomorrow or a stamp'),
])
def test_pause_refuses_a_bad_until_or_no_reason(tmp_path, options, refusal):
    paced(tmp_path)
    with pytest.raises(sessions.Refusal, match=refusal):
        day(tmp_path, 'pause', **options)
    assert role(tmp_path).day.paused_until == ''


def test_pause_and_resume_need_an_open_day(tmp_path):
    paced(tmp_path, day=None)
    for action, options in (('pause', {'until': 'tomorrow', 'reason': 'x'}), ('resume', {})):
        with pytest.raises(sessions.Refusal, match='No day is open'):
            day(tmp_path, action, **options)


def test_a_new_day_starts_unpaused_and_day_set_keeps_the_pause(tmp_path):
    paced(tmp_path, day=PAUSED)
    day(tmp_path, 'set', at_once=4)
    assert role(tmp_path).day.paused_until == UNTIL and role(tmp_path).day.at_once == 4
    day(tmp_path, 'close')
    assert not role(tmp_path).day.paused_at(NOW)  # a closed day is never paused
    day(tmp_path, 'open', unlimited=True)
    assert role(tmp_path).day.paused_until == '' and 'pausedUntil' not in role(tmp_path).data['day']


# -- go and grant while paused ---------------------------------------------------------------------

def test_go_while_paused_stops_even_with_clearance_left(tmp_path, capsys):
    paced(tmp_path, day=PAUSED, grants={SID_A: GRANT})
    assert go(tmp_path, 'attachments task 5') == sessions.STOP
    assert capsys.readouterr().out == (f'Paused until {sessions._clock(UNTIL)} (Robin is playing): start nothing new; '
                                       'write your status line and stop.\n')
    assert no_record(tmp_path)  # no start written


def test_go_for_the_task_already_started_still_goes_while_paused(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT})
    assert go(tmp_path, 'attachments task 5') == 0
    paced(tmp_path, day=PAUSED, grants={SID_A: GRANT})
    capsys.readouterr()
    assert go(tmp_path, 'attachments task 5') == 0
    assert capsys.readouterr().out == 'Go (already started: attachments task 5).\n'
    assert go(tmp_path, 'attachments task 6') == sessions.STOP


def test_the_pause_lapses_at_its_stamp_with_no_write(tmp_path, capsys):
    paced(tmp_path, day=PAUSED, grants={SID_A: GRANT})
    before = read_coordinator(tmp_path)
    lapse = datetime(2026, 10, 6, 23, 0, tzinfo=timezone.utc)
    assert role(tmp_path).day.paused_at(lapse - timedelta(seconds=1))
    assert not role(tmp_path).day.paused_at(lapse)
    assert go(tmp_path, 'attachments task 5', now=lapse) == 0
    assert capsys.readouterr().out == 'Go: 2 more cleared after this one. Think which of your skills fit it, then start.\n'
    assert grant(tmp_path, 2, now=lapse) == 0
    assert board_json(tmp_path, now=lapse)['day']['pausedUntil'] is None
    assert read_coordinator(tmp_path) != before  # the grant wrote; the pause itself needed nothing
    assert role(tmp_path).data['day']['pausedUntil'] == UNTIL


def test_grant_refuses_while_paused_but_still_takes_a_grant_back(tmp_path, capsys):
    paced(tmp_path, day=PAUSED, grants={SID_A: GRANT})
    with pytest.raises(sessions.Refusal, match=r'Paused until \d\d:\d\d \(Robin is playing\): no grants until then, or '
                                               r'the user lifts it \(day resume\)'):
        grant(tmp_path, 1)
    assert [g.count for g in role(tmp_path).grants] == [3]
    assert grant(tmp_path, 0, None) == 0
    assert role(tmp_path).grants == ()


# -- the board -------------------------------------------------------------------------------------

def test_the_board_shows_the_pause_and_today(tmp_path):
    paced(tmp_path, day=PAUSED)
    text = board_text(tmp_path)
    assert (f'Day: open since {sessions._clock(DAY["id"])}, normal day, 0 of 3 places held, tasks unlimited, paused '
            f'until {sessions._clock(UNTIL)} (Robin is playing).') in text
    data = board_json(tmp_path)
    assert (data['day']['pausedUntil'], data['day']['pauseReason']) == (UNTIL, 'Robin is playing')
    midnight = sessions._tomorrow(NOW)
    assert data['today'] == {'date': (midnight.astimezone().date() - timedelta(days=1)).isoformat(),
                             'endsAt': sessions._stamp(midnight)}
    paced(tmp_path)
    assert 'paused' not in board_text(tmp_path)
    data = board_json(tmp_path)
    assert (data['day']['pausedUntil'], data['day']['pauseReason']) == (None, None)


def test_the_board_warns_when_todays_share_is_spent(tmp_path):
    paced(tmp_path)
    assert 'share' not in board_text(tmp_path, now=local(2026, 10, 6, 10))
    spent_today(tmp_path)
    assert board_text(tmp_path, now=local(2026, 10, 6, 10)).splitlines()[2].endswith(f', tasks unlimited; {SPENT}.')
    assert 'share' not in board_text(tmp_path, now=local(2026, 10, 7, 10))  # a new date: its own share


def test_today_is_on_the_board_without_a_coordinator(tmp_path):
    crew(tmp_path)
    data = board_json(tmp_path)
    assert data['day'] is None and data['today']['date'] == NOW.astimezone().date().isoformat()
    assert isinstance(date.fromisoformat(data['today']['date']), date)


# -- the budget ledger -----------------------------------------------------------------------------

RESETS = '2026-10-10T07:00:00.000Z'  # the seven-day window's end, as the engine reports it


def stamp(moment):
    return sessions._stamp(moment)


def budget(root, percent, at, resets_at=RESETS, now=None, capsys=None):
    """One reading, as the coordinator mod reports it; the JSON line it printed when capsys is given."""
    moment = sessions._parse_moment(at)
    code = sessions.run_budget(root, me(root, sid=SID_C, pid=102), now or moment, percent, resets_at, at,
                               state_of=alive)
    assert code == 0
    if capsys is not None:
        return json.loads(capsys.readouterr().out.splitlines()[-1])  # earlier readings printed lines of their own
    return None


def ledger(root):
    return role(root).data['budget']


def test_the_first_reading_starts_the_day_at_zero(tmp_path, capsys):
    paced(tmp_path)
    at = stamp(local(2026, 10, 6, 21))
    assert budget(tmp_path, 10, at, capsys=capsys) == {
        'used': 0.0, 'budget': 20, 'weekDays': 5, 'date': '2026-10-06', 'paused': False, 'pausedUntil': None,
        'spent': False, 'justSpent': False}
    assert ledger(tmp_path) == {'weekDays': 5, 'date': '2026-10-06', 'used': 0.0, 'last': 10, 'resetsAt': RESETS,
                                'at': at}


def test_readings_on_the_same_day_add_what_each_window_moved(tmp_path, capsys):
    paced(tmp_path)
    budget(tmp_path, 10, stamp(local(2026, 10, 6, 9)))
    budget(tmp_path, 13, stamp(local(2026, 10, 6, 10)))
    assert budget(tmp_path, 15.5, stamp(local(2026, 10, 6, 11)), capsys=capsys)['used'] == 5.5
    budget(tmp_path, 15, stamp(local(2026, 10, 6, 12)))  # a drop in the same window counts nothing
    assert ledger(tmp_path)['used'] == 5.5 and ledger(tmp_path)['last'] == 15


def test_a_new_local_date_starts_from_its_first_reading_never_crediting_the_night(tmp_path):
    paced(tmp_path)
    budget(tmp_path, 10, stamp(local(2026, 10, 6, 21)))
    budget(tmp_path, 14, stamp(local(2026, 10, 6, 22)))
    budget(tmp_path, 30, stamp(local(2026, 10, 7, 8)))
    assert (ledger(tmp_path)['date'], ledger(tmp_path)['used']) == ('2026-10-07', 0.0)
    budget(tmp_path, 33, stamp(local(2026, 10, 7, 9)))
    assert ledger(tmp_path)['used'] == 3.0


def test_a_new_seven_day_window_counts_its_whole_percent_and_jitter_is_the_same_window(tmp_path):
    paced(tmp_path)
    ends, after = stamp(local(2026, 10, 6, 10, 30)), stamp(local(2026, 10, 13, 10, 30))
    budget(tmp_path, 60, stamp(local(2026, 10, 6, 9)), resets_at=ends)
    budget(tmp_path, 65, stamp(local(2026, 10, 6, 10)), resets_at=stamp(local(2026, 10, 6, 10, 31)))  # recomputed
    assert ledger(tmp_path)['used'] == 5.0
    budget(tmp_path, 2, stamp(local(2026, 10, 6, 11)), resets_at=after)  # the window ended at 10:30: a new week
    assert (ledger(tmp_path)['used'], ledger(tmp_path)['resetsAt']) == (7.0, after)
    budget(tmp_path, 4, stamp(local(2026, 10, 6, 12)), resets_at=None)  # no reset time: the same window
    assert (ledger(tmp_path)['used'], ledger(tmp_path)['resetsAt']) == (9.0, after)


OTHER_ACCOUNT = '2026-10-12T15:00:00.000Z'  # another account's window, ending days before or after RESETS


def test_another_accounts_meter_counts_today_from_its_first_reading(tmp_path):
    # j202 (10-17): an account switch mid-window added the new account's 7% to the old one's 14% of the day.
    paced(tmp_path)
    budget(tmp_path, 85, stamp(local(2026, 10, 6, 9)))
    budget(tmp_path, 99, stamp(local(2026, 10, 6, 10)))
    assert ledger(tmp_path)['used'] == 14.0
    budget(tmp_path, 7, stamp(local(2026, 10, 6, 11)), resets_at=OTHER_ACCOUNT)  # RESETS has not come: a switch
    assert (ledger(tmp_path)['used'], ledger(tmp_path)['last'], ledger(tmp_path)['resetsAt']) == (0.0, 7, OTHER_ACCOUNT)
    budget(tmp_path, 9, stamp(local(2026, 10, 6, 12)), resets_at=OTHER_ACCOUNT)
    assert ledger(tmp_path)['used'] == 2.0


def test_a_reading_from_the_account_left_today_counts_nothing(tmp_path, capsys):
    paced(tmp_path)
    budget(tmp_path, 85, stamp(local(2026, 10, 6, 9)))
    budget(tmp_path, 7, stamp(local(2026, 10, 6, 11)), resets_at=OTHER_ACCOUNT)
    before = read_coordinator(tmp_path)
    capsys.readouterr()
    assert budget(tmp_path, 99.5, stamp(local(2026, 10, 6, 12)), capsys=capsys)['used'] == 0.0  # a session not moved
    assert read_coordinator(tmp_path) == before
    budget(tmp_path, 30, stamp(local(2026, 10, 7, 9)))  # a new date: whichever meter reports first
    assert (ledger(tmp_path)['used'], ledger(tmp_path)['resetsAt'], 'left' in ledger(tmp_path)) == (0.0, RESETS, False)


def test_an_account_switch_counts_today_afresh_so_its_share_is_unspent(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT})
    budget(tmp_path, 10, stamp(local(2026, 10, 6, 9)))
    assert budget(tmp_path, 31, stamp(local(2026, 10, 6, 10)), capsys=capsys)['spent'] is True
    reply = budget(tmp_path, 7, stamp(local(2026, 10, 6, 11)), resets_at=OTHER_ACCOUNT, capsys=capsys)
    assert (reply['used'], reply['spent'], reply['justSpent']) == (0.0, False, False)


def test_a_reading_not_newer_than_the_last_changes_nothing_and_writes_nothing(tmp_path, capsys):
    paced(tmp_path)
    at = stamp(local(2026, 10, 6, 10))
    budget(tmp_path, 10, stamp(local(2026, 10, 6, 9)))
    budget(tmp_path, 12, at)
    before = read_coordinator(tmp_path)
    capsys.readouterr()
    assert budget(tmp_path, 40, at, capsys=capsys)['used'] == 2.0
    budget(tmp_path, 40, stamp(local(2026, 10, 6, 9, 30)))
    assert read_coordinator(tmp_path) == before


# j275 (the user, 2026-10-18): the share is a warning, never a pause; the user or the coordinator pauses on purpose.
def test_spending_todays_share_warns_once_and_never_pauses(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT})
    budget(tmp_path, 10, stamp(local(2026, 10, 6, 9)))
    reply = budget(tmp_path, 31, stamp(local(2026, 10, 6, 10)), capsys=capsys)
    assert reply == {'used': 21.0, 'budget': 20, 'weekDays': 5, 'date': '2026-10-06', 'paused': False,
                     'pausedUntil': None, 'spent': True, 'justSpent': True}
    assert not role(tmp_path).day.paused_at(local(2026, 10, 6, 10))
    assert [g.session_id for g in role(tmp_path).grants] == [SID_A]
    reply = budget(tmp_path, 33, stamp(local(2026, 10, 6, 11)), capsys=capsys)
    assert (reply['spent'], reply['justSpent'], reply['used']) == (True, False, 23.0)
    budget(tmp_path, 3, stamp(local(2026, 10, 7, 9)))
    reply = budget(tmp_path, 24, stamp(local(2026, 10, 7, 10)), capsys=capsys)
    assert (reply['spent'], reply['justSpent']) == (True, True)  # the next day has its own share


def spent_today(root, hour=10):
    """Today's share spent at `hour` local: 21% of a 20% share, the day still running."""
    budget(root, 10, stamp(local(2026, 10, 6, hour - 1)))
    budget(root, 31, stamp(local(2026, 10, 6, hour)))
    assert not role(root).day.paused_at(local(2026, 10, 6, hour))


def test_a_new_day_opened_while_todays_share_is_spent_runs_with_a_warning(tmp_path, capsys):
    paced(tmp_path)
    spent_today(tmp_path)
    at = local(2026, 10, 6, 10, 30)
    day(tmp_path, 'close', now=at)
    capsys.readouterr()
    day(tmp_path, 'open', unlimited=True, now=at)
    assert capsys.readouterr().out == (f'Day open: normal day, 3 working at once, unlimited tasks. {SPENT[0].upper()}'
                                       f'{SPENT[1:]}.\n')
    assert not role(tmp_path).day.paused_at(at)


def test_a_shorter_week_that_spends_todays_share_warns(tmp_path, capsys):
    paced(tmp_path)
    budget(tmp_path, 10, stamp(local(2026, 10, 6, 9)))
    budget(tmp_path, 26, stamp(local(2026, 10, 6, 10)))  # 16: under a fifth, over a seventh
    at = local(2026, 10, 6, 10, 30)
    capsys.readouterr()  # the readings' own lines
    ask(tmp_path, '1791316800000-0000', {'at': int(at.timestamp() * 1000), 'weekDays': 7})
    assert requests(tmp_path, capsys, now=at)[0]['said'] == (
        "Usage budget: a 7-day week, 14.3% a day; today's usage share is spent (1.1 days' worth): a warning, the day "
        'runs on; usage never pauses work.')
    assert not role(tmp_path).day.paused_at(at)


def test_a_seven_day_week_gives_a_smaller_share_and_one_decimal_readings_add_exactly(tmp_path, capsys):
    paced(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={}, budget={'weekDays': 7})
    budget(tmp_path, 10.5, stamp(local(2026, 10, 6, 9)))
    for hour, percent in enumerate((10.6, 10.7, 10.8, 24.7), start=10):
        budget(tmp_path, percent, stamp(local(2026, 10, 6, hour)))
    assert ledger(tmp_path)['used'] == 14.2
    reply = budget(tmp_path, 24.8, stamp(local(2026, 10, 6, 14)), capsys=capsys)
    assert (reply['used'], reply['budget'], reply['justSpent']) == (14.3, 14.3, True)


def test_off_never_spends_and_no_open_day_still_counts(tmp_path, capsys):
    paced(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={}, budget={'weekDays': 0})
    budget(tmp_path, 0, stamp(local(2026, 10, 6, 9)))
    reply = budget(tmp_path, 50, stamp(local(2026, 10, 6, 10)), capsys=capsys)
    assert (reply['used'], reply['budget'], reply['spent']) == (50.0, None, False)
    paced(tmp_path, day=None)
    budget(tmp_path, 0, stamp(local(2026, 10, 6, 9)))
    reply = budget(tmp_path, 50, stamp(local(2026, 10, 6, 10)), capsys=capsys)
    assert (reply['used'], reply['paused'], reply['spent']) == (50.0, False, True) and role(tmp_path).day is None


def test_a_reading_taken_yesterday_never_spends_today(tmp_path, capsys):
    paced(tmp_path)
    budget(tmp_path, 10, stamp(local(2026, 10, 5, 22)), now=local(2026, 10, 6, 9))
    reply = budget(tmp_path, 35, stamp(local(2026, 10, 5, 23)), now=local(2026, 10, 6, 9), capsys=capsys)
    assert (reply['date'], reply['used'], reply['spent']) == ('2026-10-05', 25.0, False)


@pytest.mark.parametrize('percent, at, resets_at, refusal', [
    (-1, '2026-10-06T20:00:00Z', None, '--percent must be 0-100'),
    (float('nan'), '2026-10-06T20:00:00Z', None, '--percent must be 0-100'),
    (101, '2026-10-06T20:00:00Z', None, '--percent must be 0-100'),
    (10, 'yesterday', None, '--at must be'),
    (10, '2026-10-06T20:00:00', None, '--at must be'),
    (10, '2026-10-06T20:00:00Z', 'soon', '--resets-at must be'),
])
def test_budget_refuses_a_bad_reading(tmp_path, percent, at, resets_at, refusal):
    paced(tmp_path)
    with pytest.raises(sessions.Refusal, match=refusal):
        sessions.run_budget(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, percent, resets_at, at, state_of=alive)
    assert 'budget' not in role(tmp_path).data


def test_budget_is_the_running_coordinators_alone(tmp_path):
    paced(tmp_path)
    with pytest.raises(sessions.Refusal, match='terrain is the coordinator, not this session'):
        sessions.run_budget(tmp_path, me(tmp_path), NOW, 10, None, '2026-10-06T20:00:00.250Z', state_of=alive)


def test_the_board_carries_the_budget_with_defaults_before_any_reading(tmp_path):
    paced(tmp_path)
    assert board_json(tmp_path)['budget'] == {'weekDays': 5, 'date': None, 'used': 0.0, 'last': None,
                                              'resetsAt': None, 'at': None, 'budget': 20, 'usedToday': 0.0}
    budget(tmp_path, 10, stamp(local(2026, 10, 5, 9)))
    budget(tmp_path, 14, stamp(local(2026, 10, 5, 10)))
    assert board_json(tmp_path, now=local(2026, 10, 5, 11))['budget']['usedToday'] == 4.0
    assert board_json(tmp_path, now=local(2026, 10, 6, 11))['budget']['usedToday'] == 0.0
    crew(tmp_path)
    drop_coordinator(tmp_path)
    assert board_json(tmp_path)['budget'] is None


# -- requests from the side bar --------------------------------------------------------------------

NOW_MS = 1791316800000  # NOW, in milliseconds


def folder(root):
    return project(root) / '.claude' / 'session-roles' / 'dashboard' / 'requests'


def ask(root, name, body):
    """A request file as the side bar writes it; body a dict (written as JSON) or raw text."""
    path = folder(root) / f'{name}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body if isinstance(body, str) else json.dumps(body), encoding='utf-8')
    return path


def requests(root, capsys, now=NOW):
    assert sessions.run_requests(root, me(root, sid=SID_C, pid=102), now, state_of=alive) == 0
    out = capsys.readouterr().out
    return [json.loads(line) for line in out.splitlines()]


def test_a_request_sets_the_open_days_limit_and_total(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT})
    ask(tmp_path, f'{NOW_MS - 5000}-a1b2', {'at': NOW_MS - 5000, 'atOnce': 4})
    ask(tmp_path, f'{NOW_MS - 4000}-c3d4', {'at': NOW_MS - 4000, 'total': 12})
    assert requests(tmp_path, capsys) == [
        {'id': f'{NOW_MS - 5000}-a1b2', 'ok': True, 'said': 'Day set: normal day, 4 working at once, unlimited tasks.'},
        {'id': f'{NOW_MS - 4000}-c3d4', 'ok': True, 'said': 'Day set: normal day, 4 working at once, at most 12 '
                                                           'tasks.'}]
    current = role(tmp_path)
    assert (current.day.at_once, current.day.total, current.day.id) == (4, 12, DAY['id'])
    assert [g.session_id for g in current.grants] == [SID_A]  # a set keeps the grants
    assert list(folder(tmp_path).iterdir()) == []


def test_a_null_total_means_unlimited(tmp_path, capsys):
    paced(tmp_path, day={**DAY, 'total': 20})
    ask(tmp_path, f'{NOW_MS}-0000', {'at': NOW_MS, 'total': None})
    assert requests(tmp_path, capsys)[0]['ok'] and role(tmp_path).day.total is None


# Review B7: the side bar shows the day's controls only while a day is open, so a click that arrives after a
# `day close` is refused rather than opening a day nobody asked for.
def test_a_request_for_the_days_numbers_with_no_day_open_is_refused(tmp_path, capsys):
    paced(tmp_path, day={**DAY, 'closed': '2026-10-06T18:00:00Z'})
    ask(tmp_path, f'{NOW_MS}-0000', {'at': NOW_MS, 'total': 8})
    assert requests(tmp_path, capsys) == [{'id': f'{NOW_MS}-0000', 'ok': False,
                                           'said': 'refused: no day is open'}]
    assert not role(tmp_path).day.open


def test_week_days_set_the_budget_and_say_when_today_is_spent(tmp_path, capsys):
    paced(tmp_path)
    data = {**role(tmp_path).data, 'budget': {'weekDays': 5, 'date': NOW.astimezone().date().isoformat(),
                                              'used': 21.0, 'last': 40, 'resetsAt': RESETS, 'at': stamp(NOW)}}
    sessions.write_coordinator(project(tmp_path), data, stamp(NOW))
    ask(tmp_path, f'{NOW_MS - 2}-0000', {'at': NOW_MS - 2, 'weekDays': 7})
    ask(tmp_path, f'{NOW_MS - 1}-0000', {'at': NOW_MS - 1, 'weekDays': 0})
    replies = requests(tmp_path, capsys)
    assert [reply['said'] for reply in replies] == [
        "Usage budget: a 7-day week, 14.3% a day; today's usage share is spent (1.5 days' worth): a warning, the day "
        'runs on; usage never pauses work.', 'Usage budget off.']
    assert ledger(tmp_path)['weekDays'] == 0 and not role(tmp_path).day.paused_at(NOW)


def test_off_leaves_a_pause_the_user_set(tmp_path, capsys):
    paced(tmp_path, day=PAUSED | {'pauseReason': 'Robin is playing'})
    ask(tmp_path, f'{NOW_MS}-0000', {'at': NOW_MS, 'weekDays': 0})
    assert requests(tmp_path, capsys)[0]['said'] == 'Usage budget off.'
    assert role(tmp_path).day.paused_at(NOW)


@pytest.mark.parametrize('body, said', [
    ('{"at": 17913', 'unreadable'),
    ('[1, 2]', 'unreadable'),
    ({'atOnce': 4}, 'unreadable'),
    ({'at': 'now', 'atOnce': 4}, 'unreadable'),
    ({'at': NOW_MS - 11 * 60_000, 'atOnce': 4}, 'expired'),
    ({'at': NOW_MS + 5 * 60_000, 'atOnce': 4}, 'refused: its time is in the future'),
    ({'at': NOW_MS, 'atOnce': 0}, 'refused: atOnce must be 1-20'),
    ({'at': NOW_MS, 'atOnce': 21}, 'refused: atOnce must be 1-20'),
    ({'at': NOW_MS, 'atOnce': True}, 'refused: atOnce must be 1-20'),
    ({'at': NOW_MS, 'atOnce': 2.5}, 'refused: atOnce must be 1-20'),
    ({'at': NOW_MS, 'total': 0}, 'refused: total must be 1 or more, or null'),
    ({'at': NOW_MS, 'total': '5'}, 'refused: total must be 1 or more, or null'),
    ({'at': NOW_MS, 'weekDays': 6}, 'refused: weekDays must be 0, 5 or 7'),
    ({'at': NOW_MS}, 'refused: nothing to change'),
    ({'at': NOW_MS, 'mode': 'fast'}, 'refused: mode must be auto or normal'),
    ({'at': NOW_MS, 'mode': True}, 'refused: mode must be auto or normal'),
])
def test_a_bad_request_changes_nothing_is_reported_and_is_deleted(tmp_path, capsys, body, said):
    paced(tmp_path)
    before = role(tmp_path).data
    path = ask(tmp_path, f'{NOW_MS}-bad0', body)
    assert requests(tmp_path, capsys) == [{'id': f'{NOW_MS}-bad0', 'ok': False, 'said': said}]
    assert role(tmp_path).data == before and not path.exists()


def test_a_request_raises_a_total_past_two_hundred(tmp_path, capsys):
    # j159: the CLI set 245; the side bar's + asks for 246 and must not be refused by a ceiling the CLI lacks.
    paced(tmp_path, day={**DAY, 'total': 245})
    ask(tmp_path, f'{NOW_MS}-0000', {'at': NOW_MS, 'total': 246})
    assert requests(tmp_path, capsys)[0]['ok'] is True
    assert role(tmp_path).day.total == 246


def test_a_request_sets_the_days_mode_with_a_total_and_back(tmp_path, capsys):
    # j104 (Robin 2026-10-15): the board's mode picker. Autonomous needs a total: the page sends one with it.
    paced(tmp_path, grants={SID_A: GRANT})
    ask(tmp_path, f'{NOW_MS - 2}-0000', {'at': NOW_MS - 2, 'mode': 'auto', 'total': 8})
    ask(tmp_path, f'{NOW_MS - 1}-0000', {'at': NOW_MS - 1, 'mode': 'normal'})
    assert [reply['said'] for reply in requests(tmp_path, capsys)] == [
        'Day set: auto day, 3 working at once, at most 8 tasks.',
        'Day set: normal day, 3 working at once, at most 8 tasks.']
    current = role(tmp_path)
    assert (current.day.auto, current.day.total) == (False, 8) and [g.session_id for g in current.grants] == [SID_A]


def test_autonomous_mode_with_no_total_is_refused(tmp_path, capsys):
    paced(tmp_path)
    ask(tmp_path, f'{NOW_MS}-0000', {'at': NOW_MS, 'mode': 'auto'})
    assert requests(tmp_path, capsys)[0]['said'] == ('refused: Autonomous mode needs --total: the most tasks the day '
                                                     'may start.')
    assert not role(tmp_path).day.auto


def test_autonomous_mode_refuses_a_request_for_no_total(tmp_path, capsys):
    paced(tmp_path, day={**DAY, 'mode': 'auto', 'total': 10})
    ask(tmp_path, f'{NOW_MS}-0000', {'at': NOW_MS, 'total': None})
    assert requests(tmp_path, capsys)[0] == {'id': f'{NOW_MS}-0000', 'ok': False,
                                             'said': 'refused: Autonomous mode needs --total: the most tasks the day '
                                                     'may start.'}
    assert role(tmp_path).day.total == 10


def test_no_requests_print_nothing_and_a_temporary_file_is_left_alone(tmp_path, capsys):
    paced(tmp_path)
    assert requests(tmp_path, capsys) == []
    folder(tmp_path).mkdir(parents=True)
    partial = folder(tmp_path) / f'{NOW_MS}-0000.json.tmp'
    partial.write_text('{"at": 1', encoding='utf-8')
    assert requests(tmp_path, capsys) == [] and partial.exists()


def test_requests_are_the_running_coordinators_alone_and_wait_for_it(tmp_path):
    paced(tmp_path)
    path = ask(tmp_path, f'{NOW_MS}-0000', {'at': NOW_MS, 'atOnce': 4})
    with pytest.raises(sessions.Refusal, match='terrain is the coordinator, not this session'):
        sessions.run_requests(tmp_path, me(tmp_path), NOW, state_of=alive)
    assert path.exists()


def test_a_request_file_that_cannot_be_written_back_is_kept_for_the_next_run(tmp_path, capsys, monkeypatch):
    paced(tmp_path)
    path = ask(tmp_path, f'{NOW_MS}-0000', {'at': NOW_MS, 'atOnce': 4})
    patch_all(monkeypatch, 'write_coordinator',
                        lambda project, data, stamp: (_ for _ in ()).throw(OSError('busy')))
    with pytest.raises(sessions.WriteFailed, match='Could not apply the requests'):
        sessions.run_requests(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, state_of=alive)
    assert path.exists() and role(tmp_path).day.at_once == 3


def test_spent_days_round_a_half_up_as_the_side_bar_does():
    """Final review j497: 25 of a five-day week's 20% share is 1.25 days; Python's format rounded that tie to even
    (1.2) while the mod and side bar print 1.3."""
    from sessions_coordination import _spent_text, Budget
    now = datetime.now(timezone.utc)
    ledger = Budget(week_days=5, date=now.astimezone().date().isoformat(), used=25.0)
    assert "(1.3 days' worth)" in _spent_text(ledger, now)
