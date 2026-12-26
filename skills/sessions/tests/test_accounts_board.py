"""Tests for the board JSON `accounts` (usage accounts, j276 task 4; spec docs/2026-10-20-usage-accounts-design.md
D3, D7, D8; j497 D5): tracked and prompted accounts, in-use and the switch advice, and the board contract."""
from datetime import timedelta

import pytest

import sessions
import sessions_accounts as accounts
from sessions_base import _parse_moment
from helpers import NOW, SID_C, START, alive, coordinated, coordinator_file, crew, me

BIG = '2026-10-09T15:00:00Z'  # the 20x account's week resets on Friday
SMALL = '2026-10-12T08:00:00Z'  # the 5x account's on Monday
SOON = '2026-10-07T10:00:00Z'  # an account resetting 14 hours after NOW
THIRD = '2026-10-10T03:00:00Z'  # an account nobody added
FIELDS = ['key', 'anchor', 'state', 'name', 'plan', 'size', 'sevenDay', 'fiveHour', 'fable', 'at', 'active', 'inUse',
          'advice', 'prompt', 'promptSince', 'level']


def stamp(moment):
    return sessions._stamp(moment)


def record(resets, percent, minutes_ago, five_hour=None):
    """One session's reading `minutes_ago` before NOW, as `usage` records it in the machine-wide registry."""
    five = None if five_hour is None else {'percentUsed': five_hour, 'resetsAt': '2026-10-06T23:00:00Z'}
    accounts.record_reading(accounts.accounts_path(), {'percentUsed': percent, 'resetsAt': resets}, five,
                            stamp(NOW - timedelta(minutes=minutes_ago)), None)


def request(resets, **body):
    applied, said = accounts.apply_request(accounts.accounts_path(), {'anchor': accounts.anchor_of(resets), **body}, NOW)
    assert applied, said


def board(root):
    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, alive, caller=caller)
    return sessions.board_data(root, caller, directory, sessions.load_session_files(caller.root), NOW, alive)


def by_anchor(data):
    return {item['anchor']: item for item in data['accounts']}


def test_no_accounts_board_is_todays_plus_an_empty_list(tmp_path):
    crew(tmp_path)
    data = board(tmp_path)
    assert data['accounts'] == []
    assert not accounts.accounts_path().exists()  # the board reads the registry, never makes one
    record(BIG, 40, 5)  # one untracked account reporting: nothing to offer yet (D3)
    assert board(tmp_path)['accounts'] == []
    assert {'budget', 'usage', 'jobs', 'projects', 'contextCap', 'today', 'gates', 'spaces',
            'roadmapAt'} <= set(data)


def test_corrupt_registry_shows_no_accounts(tmp_path):
    crew(tmp_path)
    accounts.accounts_path().write_text('{not json', encoding='utf-8')
    assert board(tmp_path)['accounts'] == []


def test_tracked_and_prompted_accounts_on_the_board(tmp_path):
    crew(tmp_path)
    record(BIG, 40, 30, five_hour=10)
    record(SMALL, 55, 20)
    record(THIRD, 5, 10)
    request(BIG, action='track', plan='ultra', name='Work')
    request(SMALL, action='track', plan='max')
    listed = board(tmp_path)['accounts']
    assert [item['key'] for item in listed] == [accounts.account_key(accounts.anchor_of(SMALL)),
                                                accounts.account_key(accounts.anchor_of(BIG)),
                                                accounts.account_key(accounts.anchor_of(THIRD))]
    assert all(list(item) == FIELDS for item in listed)  # the keys the mod's BoardAccount type names
    small, big, third = listed
    assert big == {
        'key': accounts.account_key(accounts.anchor_of(BIG)), 'anchor': accounts.anchor_of(BIG), 'state': 'tracked',
        'name': 'Work', 'plan': 'ultra', 'size': 20.0,
        'sevenDay': {'percentUsed': 40, 'resetsAt': BIG}, 'fiveHour': {'percentUsed': 10,
                                                                         'resetsAt': '2026-10-06T23:00:00Z'},
        'fable': None, 'at': stamp(NOW - timedelta(minutes=30)), 'active': True, 'inUse': False, 'advice': None,
        'prompt': False, 'promptSince': None, 'level': None}
    assert (small['name'], small['plan'], small['size'], small['fiveHour']) == ('Max', 'max', 5.0, None)
    assert (third['state'], third['name'], third['plan'], third['size']) == ('seen', None, None, None)
    assert third['prompt'] is True and third['promptSince'] == stamp(NOW - timedelta(minutes=10))
    assert (third['inUse'], third['advice']) == (False, None)


def test_retired_and_ignored_accounts_are_left_off(tmp_path):
    crew(tmp_path)
    record(BIG, 40, 30)
    record(SMALL, 55, 20)
    record(THIRD, 5, 10)
    request(BIG, action='track', plan='ultra')
    request(SMALL, action='track', plan='max')
    request(SMALL, action='retire')
    request(THIRD, action='never')
    assert [item['anchor'] for item in board(tmp_path)['accounts']] == [accounts.anchor_of(BIG)]


def test_an_account_unheard_from_for_weeks_is_inactive_and_not_prompted(tmp_path):
    crew(tmp_path)
    accounts.record_reading(accounts.accounts_path(), {'percentUsed': 40, 'resetsAt': BIG}, None,
                            stamp(NOW - timedelta(days=accounts.ACTIVE_ACCOUNT_DAYS + 1)), None)
    record(SMALL, 55, 20)
    request(BIG, action='track', plan='ultra')
    request(SMALL, action='track', plan='max')
    old = by_anchor(board(tmp_path))[accounts.anchor_of(BIG)]
    assert (old['active'], old['inUse']) == (False, False)
    # Idle, its window still read: a candidate, and worth a switch by its own allowance, pool or not (j497 D5, final
    # review: no pool once read as never worth it, and the idle week was lost).
    assert old['advice']['kind'] == 'switch'
    assert old['advice']['text'].startswith('switch to Ultra: it resets first (')
    assert old['advice']['text'].endswith(') with 60% left')


def test_advice_on_the_board(tmp_path):
    crew(tmp_path)
    record(SOON, 30, 40)  # resets in 14 h with 70% left, but the user has moved on
    record(BIG, 40, 5)  # the newest reading
    request(SOON, action='track', plan='max')
    request(BIG, action='track', plan='ultra')
    listed = by_anchor(board(tmp_path))
    soon, big = listed[accounts.anchor_of(SOON)], listed[accounts.anchor_of(BIG)]
    assert (big['inUse'], big['advice']) == (True, {'kind': 'next', 'text': 'next, once Max is used up'})
    assert soon['inUse'] is False
    resets = accounts._day_time(_parse_moment(SOON))
    assert soon['advice'] == {'kind': 'switch', 'text': f'switch to Max: it resets first ({resets}) with 70% left'}


def test_no_advice_with_one_tracked_account(tmp_path):
    crew(tmp_path)
    record(SOON, 30, 40)  # resets in 14 h with 70% unused
    record(BIG, 40, 5)  # the user is on an account the board does not track
    request(SOON, action='track', plan='max')
    request(BIG, action='notNow')
    soon = by_anchor(board(tmp_path))[accounts.anchor_of(SOON)]
    assert (soon['inUse'], soon['advice']) == (False, None)


def test_a_stray_reading_at_the_limit_does_not_take_in_use(tmp_path):
    crew(tmp_path)
    record(SOON, 99.5, 40)  # the exhausted account
    record(BIG, 40, 30)  # the user switched to it
    request(SOON, action='track', plan='max')
    request(BIG, action='track', plan='ultra')
    record(SOON, 99.5, 1)  # a session left on the exhausted account keeps writing
    listed = by_anchor(board(tmp_path))
    assert listed[accounts.anchor_of(BIG)]['inUse'] is True
    assert listed[accounts.anchor_of(SOON)]['inUse'] is False


def test_an_untracked_newest_account_leaves_none_in_use(tmp_path):
    crew(tmp_path)
    record(BIG, 40, 30)
    request(BIG, action='track', plan='ultra')
    record(THIRD, 5, 1)
    assert [item['inUse'] for item in board(tmp_path)['accounts']] == [False, False]


def test_accounts_reach_a_board_without_a_coordinator(tmp_path):
    crew(tmp_path)
    record(BIG, 40, 5)
    request(BIG, action='track', plan='ultra')
    assert board(tmp_path)['coordinator'] is None
    assert len(board(tmp_path)['accounts']) == 1


@pytest.mark.parametrize('left', ['2026-10-09T15:00:00Z', None])
def test_board_accounts_match_the_board_ts_contract(tmp_path, left):
    """board_data is wrapped by the contract fixture (conftest): a field either side lacks fails the build. The
    ledger's `left` (j202) is part of it too: BoardBudget accepts it."""
    crew(tmp_path)
    coordinated(tmp_path)
    ledger = {'weekDays': 5, 'date': '2026-10-06', 'used': 4.0, 'last': 14, 'resetsAt': SMALL, 'at': stamp(NOW)}
    if left:
        ledger['left'] = left
    coordinator_file(tmp_path, SID_C, 102, START + 102, budget=ledger)
    record(BIG, 40, 30, five_hour=10)
    record(SMALL, 55, 5)
    record(THIRD, 5, 1)
    request(BIG, action='track', plan='ultra')
    request(SMALL, action='track', plan='max')
    data = board(tmp_path)
    assert len(data['accounts']) == 3
    assert ('left' in data['budget']) is bool(left)
