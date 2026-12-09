"""j171 D3, D4, D5: the board's `later` and `sameAs` per ask, its `askSummary` and Questions line; `asked-most` and the
digest's Asked most section."""
from datetime import timedelta, timezone

import pytest

import sessions
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, SID_D, crew, me, project, put_file
from sessions_base import State

SIGHT = 'Which sight first?'


def running(pid, start):
    return State.RUNNING


def board(root, now=NOW):
    env = me(root)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, now, running, caller=caller)
    return sessions.board_data(root, caller, directory, sessions.load_session_files(caller.root), now, running)


def text_board(root, capsys, now=NOW):
    capsys.readouterr()
    assert sessions.run_board(root, me(root), now, state_of=running) == 0
    return capsys.readouterr().out.splitlines()


def asked(number, why=SIGHT, run='', at='2026-10-06T19:00:00Z', **fields):
    return {'id': number, 'run': run, 'why': why, 'at': at, **fields}


def answer(root, sid, number):
    """The user's words for an ask, recorded by relay: the ask now waits on its session."""
    with sessions._writing(project(root)) as conn:
        store.put_answer(conn, sid, number, 'Front.', '2026-10-06T19:55:00Z', SID_C)


def stamp(moment):
    return moment.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def asks_of(data, name):
    return next(row for row in data['sessions'] if row['name'] == name)['asks']


@pytest.fixture
def three(tmp_path):
    crew(tmp_path)  # guns (SID_A), ships (SID_B), terrain (SID_C), all running
    return tmp_path


# -- later and sameAs ------------------------------------------------------------------------------------------------

def test_a_duplicate_of_another_running_sessions_ask_names_the_oldest_and_later_is_marked(three):
    put_file(three, SID_A, 'Guns.', asks=[asked(1, run='git push origin main', at='2026-10-06T19:10:00Z')], askLast=1)
    put_file(three, SID_B, 'Ships.', asks=[asked(1, run='git  push origin main', at='2026-10-06T19:00:00Z'),
                                           asked(2, why='Zoom?', later=True)], askLast=2)
    put_file(three, SID_D, 'Gone.', asks=[asked(1, run='git push origin main', at='2026-10-06T18:00:00Z')], askLast=1)
    data = board(three)
    guns, ships = asks_of(data, 'guns'), asks_of(data, 'ships')
    assert guns[0]['sameAs'] == 'ships a1'  # the closed session's older ask is not on the board
    assert 'sameAs' not in ships[0] and 'later' not in ships[0]
    assert ships[1]['later'] is True and 'sameAs' not in ships[1]


def test_a_blocking_ask_joining_an_older_later_one_is_the_shown_one(three):
    put_file(three, SID_A, 'Guns.', asks=[asked(1, at='2026-10-06T19:00:00Z', later=True)], askLast=1)
    put_file(three, SID_B, 'Ships.', asks=[asked(1, at='2026-10-06T19:10:00Z')], askLast=1)
    data = board(three)
    assert 'sameAs' not in asks_of(data, 'ships')[0]
    assert asks_of(data, 'guns')[0]['sameAs'] == 'ships a1'
    assert board(three)['askSummary']['oldest'] == {'name': 'ships', 'id': 1, 'at': '2026-10-06T19:10:00Z'}


def test_a_phone_answerable_ask_joining_an_older_at_pc_one_is_the_shown_one(three):
    put_file(three, SID_A, 'Guns.', asks=[asked(1, at='2026-10-06T19:00:00Z', atPc=True)], askLast=1)
    put_file(three, SID_B, 'Ships.', asks=[asked(1, at='2026-10-06T19:10:00Z')], askLast=1)
    data = board(three)
    assert 'sameAs' not in asks_of(data, 'ships')[0]
    assert asks_of(data, 'guns')[0]['sameAs'] == 'ships a1'


def test_a_group_all_later_shows_its_oldest(three):
    put_file(three, SID_A, 'Guns.', asks=[asked(1, at='2026-10-06T19:10:00Z', later=True)], askLast=1)
    put_file(three, SID_B, 'Ships.', asks=[asked(1, at='2026-10-06T19:00:00Z', later=True)], askLast=1)
    data = board(three)
    assert 'sameAs' not in asks_of(data, 'ships')[0]
    assert asks_of(data, 'guns')[0]['sameAs'] == 'ships a1'


def test_an_answered_ask_is_never_a_duplicate(three):
    put_file(three, SID_A, 'Guns.', asks=[asked(1, at='2026-10-06T19:10:00Z')], askLast=1)
    put_file(three, SID_B, 'Ships.', asks=[asked(1)], askLast=1)
    answer(three, SID_B, 1)
    data = board(three)
    assert 'sameAs' not in asks_of(data, 'guns')[0] and 'sameAs' not in asks_of(data, 'ships')[0]


# -- askSummary ------------------------------------------------------------------------------------------------------

def test_the_summary_counts_a_group_once_later_included_answered_and_closed_left_out(three):
    midnight = NOW.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    put_file(three, SID_A, 'Guns.', asks=[asked(1, at=stamp(midnight + timedelta(minutes=1))),
                                          asked(2, why='Zoom?', later=True, at=stamp(midnight + timedelta(minutes=2)))],
             askLast=2)
    put_file(three, SID_B, 'Ships.', asks=[asked(1, why=' which  SIGHT first?', at=stamp(midnight - timedelta(minutes=1))),
                                           asked(2, why='Hull?', at=stamp(midnight - timedelta(hours=5)))],
             askLast=2)
    answer(three, SID_B, 2)
    put_file(three, SID_D, 'Gone.', asks=[asked(1, why='Old?', at=stamp(midnight - timedelta(days=3)))], askLast=1)
    summary = board(three)['askSummary']
    # sight (oldest: ships, yesterday) + zoom (today); the answered and the closed session's asks not counted
    assert summary == {'open': 2, 'newToday': 1,
                       'oldest': {'name': 'ships', 'id': 1, 'at': stamp(midnight - timedelta(minutes=1))},
                       'nudge': None}


def test_the_summary_without_asks_is_empty(three):
    assert board(three)['askSummary'] == {'open': 0, 'newToday': 0, 'oldest': None, 'nudge': None}


# -- the text board's line -------------------------------------------------------------------------------------------

def test_the_text_board_says_the_questions_open_when_there_are_some(three, capsys):
    put_file(three, SID_A, 'Guns.', asks=[asked(1, at='2026-10-06T17:00:00Z')], askLast=1)
    put_file(three, SID_B, 'Ships.', asks=[asked(1, at='2026-10-06T18:00:00Z')], askLast=1)
    new_today = int(NOW.astimezone().date() == NOW.replace(hour=17).astimezone().date())
    assert f'Questions: 1 open ({new_today} new today); oldest guns a1, 3 h.' in text_board(three, capsys)


def questions_lines(root, count, capsys):
    """The Questions line and the line after it."""
    put_file(root, SID_A, 'Guns.', asks=[asked(number, why=f'Which sight {number}?', at='2026-10-06T17:00:00Z')
                                         for number in range(1, count + 1)], askLast=count)
    lines = text_board(root, capsys)
    at = next(index for index, line in enumerate(lines) if line.startswith('Questions:'))
    return lines[at], lines[at + 1]


REVIEW = 'Review them: ask --done the answered ones.'


def test_the_questions_line_nudges_a_review_from_five_open(three, capsys):
    """j385: no cap on asks; from ASKS_NUDGE open the board nudges a review."""
    assert questions_lines(three, 4, capsys)[1] != REVIEW
    first, second = questions_lines(three, 5, capsys)
    assert first.startswith('Questions: 5 open') and first.endswith('oldest guns a1, 3 h.') and second == REVIEW


def test_the_questions_line_offers_a_walk_through_past_ten_open(three, capsys):
    assert questions_lines(three, 10, capsys)[1] == REVIEW
    first, second = questions_lines(three, 11, capsys)
    assert first.startswith('Questions: 11 open') and first.endswith('oldest guns a1, 3 h.')
    assert second == 'Past 10: the coordinator offers the user a chat walk-through (all at once, or the 5 oldest first).'


def test_the_board_data_carries_the_text_boards_nudge_line(three, capsys):
    """j385 review I2: the page copies the nudge, never rebuilds the thresholds."""
    put_file(three, SID_A, 'Guns.', asks=[asked(number, why=f'Which sight {number}?') for number in range(1, 5)],
             askLast=4)
    assert board(three)['askSummary']['nudge'] is None
    for count in (5, 11):
        first, second = questions_lines(three, count, capsys)
        assert board(three)['askSummary']['nudge'] == second


def test_the_text_board_has_no_questions_line_without_asks(three, capsys):
    assert not any(line.startswith('Questions:') for line in text_board(three, capsys))
