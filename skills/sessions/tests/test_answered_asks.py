"""j142: an ask the coordinator recorded the user's answer for waits on its session (to read it), not on the user, as
the phone list and the roadmap count it: the text board, its space and `here` counts, the jobs list's Needs you and
advance's blocker and ready say so too."""
import sessions
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, START, alive, cli, coordinated, coordinator_file, crew, me, project, \
    put_file, with_spaces
from sessions import Space
from test_advance_autonomous import advance, ask, free_setting, needs_of, setting, stuck
from test_board import board
from test_board_json import board_json
from test_here import paced

QUESTION = 'Which sight first?'
ASKED = {'id': 1, 'run': '', 'why': QUESTION, 'at': '2026-10-06T19:50:00Z'}


def answer(root, sid=SID_A, number=1):
    """The user's words for an ask, as the coordinator (terrain) records them by relay."""
    with sessions._writing(project(root)) as conn:
        store.put_answer(conn, sid, number, 'B.', '2026-10-06T19:55:00Z', SID_C)


def test_the_text_board_shows_an_answered_ask_as_answered_never_asks_you(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', asks=[ASKED, {**ASKED, 'id': 2, 'why': 'Paint it red?'}], askLast=2)
    answer(tmp_path)
    text = board(tmp_path)
    assert f'  answered: {QUESTION}\n' in text and f'asks you: {QUESTION}' not in text
    assert '  asks you: Paint it red?' in text


def test_a_space_counts_no_wait_on_the_user_for_an_answered_ask(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    put_file(tmp_path, SID_A, 'Weapons.', asks=[ASKED], askLast=1)
    put_file(tmp_path, SID_B, 'Craft.', asks=[{**ASKED, 'id': 2, 'why': 'Which hull?'}], askLast=2)
    with_spaces(tmp_path, Space('Game', 'the play itself.', ('guns', 'ships')))
    answer(tmp_path)
    assert '[Game] 2 running: 1 waits on the user\n' in board(tmp_path)


def test_the_coordinators_here_counts_no_wait_for_an_answered_ask(tmp_path, capsys):
    paced(tmp_path)  # ships stuck on the user: swapped for an answered ask alone
    put_file(tmp_path, SID_B, 'Craft.', asks=[ASKED], askLast=1,
             starts=[{'day': '2026-10-06T19:12:00Z', 'task': 'hull spec', 'at': '2026-10-06T19:20:00Z', 'by': 'wait'}])
    answer(tmp_path, SID_B)
    assert sessions.run_here(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, state_of=alive) == 0
    assert capsys.readouterr().out == 'coordinator · 1 done, 1 running of 20\n'


def test_the_jobs_list_shows_no_wait_on_you_for_an_answered_ask(tmp_path, capsys):
    crew(tmp_path)
    env = me(tmp_path)
    cli(tmp_path, 'job', 'new', 'Fit the gun', **env)
    cli(tmp_path, 'ask', '--why', QUESTION, **env)
    cli(tmp_path, 'jobs', **env)
    assert capsys.readouterr().out.rstrip().endswith('waiting on you)')  # unanswered: the user's
    answer(tmp_path)
    cli(tmp_path, 'jobs', **env)
    assert 'waiting on you' not in capsys.readouterr().out


def test_advance_grants_past_an_answered_ask(tmp_path, capsys):
    setting(tmp_path)
    ask(tmp_path)
    answer(tmp_path)
    assert ('p1', 'granted') in advance(tmp_path, capsys)


def test_an_answered_ask_keeps_no_session_from_ready(tmp_path, capsys):
    free_setting(tmp_path)
    ask(tmp_path)
    answer(tmp_path)
    assert any('ready: guns' in text for text in needs_of(tmp_path, capsys))


# Review I1: a stuck line on the user that is an answered ask's question waits on its session too, everywhere.
STUCK = {'doing': 'd', 'next': [], 'stuck': QUESTION, 'stuckOn': 'user', 'at': '2026-10-06T19:50:00Z'}


def test_the_text_board_shows_an_answered_stuck_line_as_answered_never_needs(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status=STUCK, asks=[ASKED], askLast=1)
    answer(tmp_path)
    text = board(tmp_path)
    assert f'  answered: {QUESTION}\n' in text and 'stuck,' not in text  # j145: the ask's line alone


def test_a_space_counts_no_wait_on_the_user_for_an_answered_stuck_line(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    put_file(tmp_path, SID_A, 'Weapons.', status=STUCK, asks=[ASKED], askLast=1)
    put_file(tmp_path, SID_B, 'Craft.', status={**STUCK, 'stuck': 'Which hull?'})
    with_spaces(tmp_path, Space('Game', 'the play itself.', ('guns', 'ships')))
    answer(tmp_path)
    assert '[Game] 2 running: 1 waits on the user\n' in board(tmp_path)


def test_the_coordinators_here_counts_no_wait_for_an_answered_stuck_line(tmp_path, capsys):
    paced(tmp_path)  # ships stuck on the user 'Which hull?': that line made ask a1, answered
    put_file(tmp_path, SID_B, 'Craft.', status={**STUCK, 'stuck': 'Which hull?'},
             asks=[{**ASKED, 'why': 'Which hull?'}], askLast=1,
             starts=[{'day': '2026-10-06T19:12:00Z', 'task': 'hull spec', 'at': '2026-10-06T19:20:00Z', 'by': 'wait'}])
    answer(tmp_path, SID_B)
    assert sessions.run_here(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, state_of=alive) == 0
    assert capsys.readouterr().out == 'coordinator · 1 done, 1 running of 20\n'


def test_the_jobs_list_shows_no_wait_on_you_for_an_answered_stuck_line(tmp_path, capsys):
    crew(tmp_path)
    env = me(tmp_path)
    cli(tmp_path, 'job', 'new', 'Fit the gun', **env)
    cli(tmp_path, 'status', '--stuck', QUESTION, '--on', 'user', **env)
    cli(tmp_path, 'jobs', **env)
    assert capsys.readouterr().out.rstrip().endswith('waiting on you)')  # unanswered: the user's
    answer(tmp_path)
    cli(tmp_path, 'jobs', **env)
    assert 'waiting on you' not in capsys.readouterr().out


def test_advance_grants_past_an_answered_stuck_line(tmp_path, capsys):
    setting(tmp_path)
    assert stuck(tmp_path, QUESTION, 'user') == 0
    answer(tmp_path)
    assert ('p1', 'granted') in advance(tmp_path, capsys)


def test_an_answered_stuck_line_keeps_no_session_from_ready(tmp_path, capsys):
    free_setting(tmp_path)
    assert stuck(tmp_path, QUESTION, 'user') == 0
    answer(tmp_path)
    assert any('ready: guns' in text for text in needs_of(tmp_path, capsys))


# Review M4: a stuck line that names its ask (`(ask a1)`, no new ask made) is freed by that ask's answer too.
def test_advance_grants_past_a_stuck_line_naming_an_answered_ask(tmp_path, capsys):
    setting(tmp_path)
    ask(tmp_path)
    assert stuck(tmp_path, 'draft awaits the user (ask a1)', 'user') == 0
    assert ('p1', 'granted') not in advance(tmp_path, capsys)  # unanswered: still the user's
    answer(tmp_path)
    assert ('p1', 'granted') in advance(tmp_path, capsys)


def test_the_board_json_marks_an_answered_stuck_line(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status=STUCK, asks=[ASKED], askLast=1)
    put_file(tmp_path, SID_B, 'Craft.', status={**STUCK, 'stuck': 'Which hull?'})
    answer(tmp_path)
    flags = {row['name']: (row['status']['stuckKind'], row['status']['stuckAnswered'])
             for row in board_json(tmp_path)['sessions'] if row['status'] is not None}
    assert flags['guns'] == ('user', True) and flags['ships'] == ('user', False)


# j145: the last places.
def test_here_does_not_say_waiting_on_you_for_its_own_answered_stuck_line(tmp_path, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status=STUCK, asks=[ASKED], askLast=1)
    assert sessions.run_here(tmp_path, me(tmp_path), NOW, state_of=alive) == 0
    assert capsys.readouterr().out.startswith('waiting on you: ')  # unanswered: the user's
    answer(tmp_path)
    assert sessions.run_here(tmp_path, me(tmp_path), NOW, state_of=alive) == 0
    line = capsys.readouterr().out
    assert 'waiting on you' not in line and 'waits:' not in line and f'answered: {QUESTION}' in line


def test_the_coordinators_own_board_json_marks_its_answered_stuck_line(tmp_path):
    paced(tmp_path)
    put_file(tmp_path, SID_C, 'Terrain.', status=STUCK, asks=[ASKED], askLast=1)
    assert board_json(tmp_path, sid=SID_C, pid=102)['coordinator']['stuckAnswered'] is False
    answer(tmp_path, SID_C)
    assert board_json(tmp_path, sid=SID_C, pid=102)['coordinator']['stuckAnswered'] is True


def test_the_text_board_shows_an_answered_stuck_line_and_its_ask_once(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status=STUCK, asks=[ASKED], askLast=1)
    answer(tmp_path)
    text = board(tmp_path)
    assert text.count(QUESTION) == 1 and f'  answered: {QUESTION}\n' in text  # the ask's line: it holds the answer


def test_the_text_board_keeps_a_stuck_line_that_only_names_its_answered_ask(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status={**STUCK, 'stuck': 'draft awaits the user (ask a1)'}, asks=[ASKED],
             askLast=1)
    answer(tmp_path)
    text = board(tmp_path)
    assert '  stuck, answered: draft awaits the user (ask a1)\n' in text and f'  answered: {QUESTION}\n' in text


def test_a_stuck_line_with_a_stray_ask_id_is_not_freed_by_that_asks_answer(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status={**STUCK, 'stuck': 'paper a1 is late'}, asks=[ASKED], askLast=1)
    answer(tmp_path)
    flags = {row['name']: row['status']['stuckAnswered'] for row in board_json(tmp_path)['sessions']
             if row['status'] is not None}
    assert flags['guns'] is False
    put_file(tmp_path, SID_A, 'Weapons.', status={**STUCK, 'stuck': 'draft awaits the user (ask a1)'},
             asks=[ASKED], askLast=1)
    flags = {row['name']: row['status']['stuckAnswered'] for row in board_json(tmp_path)['sessions']
             if row['status'] is not None}
    assert flags['guns'] is True
