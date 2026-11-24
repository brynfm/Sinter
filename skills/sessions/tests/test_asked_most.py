"""j171 D5: `asked-most` counts the week's asks by their key from the ask log; the digest's Asked most section."""
from datetime import timedelta

import pytest

import sessions
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, me, project, put_file
from sessions_base import Refusal, _stamp

SIGHT = 'Which sight first?'
SIGHT_AGAIN = '  which   SIGHT first? '


@pytest.fixture
def three(tmp_path):
    crew(tmp_path)  # guns (SID_A), ships (SID_B), terrain (SID_C), all running
    for sid, note in ((SID_A, 'Guns.'), (SID_B, 'Ships.'), (SID_C, 'Terrain.')):
        put_file(tmp_path, sid, note)
    return tmp_path


def logged(root, sid, number, at, why='', run=''):
    """An ask as the log holds it, `at` a moment; the asks table itself untouched."""
    with sessions._writing(project(root)) as conn:
        conn.execute('INSERT INTO ask_log (session, id, at, run, why) VALUES (?, ?, ?, ?, ?)',
                     (store.key_of(conn, sid), number, _stamp(at), run, why))


def most(root, capsys, days=7, now=NOW):
    capsys.readouterr()
    assert sessions.run_asked_most(root, me(root), now, days, state_of=alive) == 0
    return capsys.readouterr().out.splitlines()


def test_an_ask_two_sessions_made_is_counted_and_a_lone_one_is_not(three, capsys):
    logged(three, SID_B, 1, NOW - timedelta(hours=3), why=SIGHT)
    logged(three, SID_A, 1, NOW - timedelta(hours=2), why=SIGHT_AGAIN)
    logged(three, SID_A, 2, NOW - timedelta(hours=1), run='git push origin main')
    assert most(three, capsys) == [f'2 x: {SIGHT} (ships, guns)']


def test_one_session_asking_twice_by_two_asks_counts_twice(three, capsys):
    logged(three, SID_A, 1, NOW - timedelta(hours=3), run='git  push origin main')
    logged(three, SID_A, 2, NOW - timedelta(hours=1), run='git push origin main')
    assert most(three, capsys) == ['2 x: git  push origin main (guns)']


def test_the_window_starts_its_days_back_from_now(three, capsys):
    logged(three, SID_A, 1, NOW - timedelta(days=1, seconds=1), why=SIGHT)
    logged(three, SID_B, 1, NOW - timedelta(days=1), why=SIGHT)
    logged(three, SID_C, 1, NOW - timedelta(hours=1), why=SIGHT)
    assert most(three, capsys, days=1) == [f'2 x: {SIGHT} (ships, terrain)']


def test_the_ten_asked_most_by_count_then_latest(three, capsys):
    for number in range(11):  # eleven questions asked twice; question 0 the earliest, so the one cut
        logged(three, SID_A, 2 * number + 1, NOW - timedelta(hours=40 - number), why=f'Question {number}?')
        logged(three, SID_B, 2 * number + 1, NOW - timedelta(hours=30 - number), why=f'Question {number}?')
    logged(three, SID_C, 1, NOW - timedelta(hours=50), why='Question 0?')  # three asks: first however old
    lines = most(three, capsys)
    assert lines[0] == '3 x: Question 0? (terrain, guns, ships)'
    assert lines[1:] == [f'2 x: Question {number}? (guns, ships)' for number in range(10, 1, -1)]


def test_no_repeat_says_so(three, capsys):
    logged(three, SID_A, 1, NOW - timedelta(hours=1), why=SIGHT)
    assert most(three, capsys, days=3) == ['Nothing asked twice in 3 days.']


def test_the_command_line_takes_days_and_refuses_under_one(three, capsys):
    capsys.readouterr()
    assert sessions.main(['asked-most'], me(three), NOW) == 0
    assert capsys.readouterr().out.splitlines() == ['Nothing asked twice in 7 days.']
    with pytest.raises(Refusal):
        sessions.run_asked_most(three, me(three), NOW, 0, state_of=alive)


def test_a_coordinators_ask_taken_over_by_a_sessions_own_counts_once(tmp_path, capsys):
    crew(tmp_path)  # terrain (SID_C, 102) holds the role
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    push = 'git push origin main'
    assert sessions.run_ask(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, push, 'pushing needs the user', None) == 0
    assert sessions.run_ask(tmp_path, me(tmp_path, sid=SID_A, pid=100), NOW, push, 'pushing needs the user', None) == 0
    assert most(tmp_path, capsys) == ['Nothing asked twice in 7 days.']

# -- the digest ------------------------------------------------------------------------------------------------------

def asked_most_section(root, capsys):
    capsys.readouterr()
    assert sessions.run_digest(root, me(root), NOW, None, state_of=alive) == 0
    lines = capsys.readouterr().out.splitlines()
    start = lines.index('## Waits on you')
    heading = lines.index('## Asked most (7 days)')
    assert heading > start
    return lines[heading + 1:lines.index('', heading)]


def test_the_digest_lists_the_weeks_repeats(three, capsys):
    logged(three, SID_B, 1, NOW - timedelta(days=6), why=SIGHT)
    logged(three, SID_A, 1, NOW - timedelta(hours=2), why=SIGHT_AGAIN)
    assert asked_most_section(three, capsys) == [f'- 2 x: {SIGHT} (ships, guns)']


def test_the_digest_says_none_repeated(three, capsys):
    logged(three, SID_B, 1, NOW - timedelta(days=8), why=SIGHT)
    logged(three, SID_A, 1, NOW - timedelta(hours=2), why=SIGHT)
    assert asked_most_section(three, capsys) == ['- none repeated']
