"""Tests for `asked` (j54, j444): the coordinator mod makes a turn's closing question to the user a turn's ask, so the
board's Needs you shows it whatever turns follow (another session's message, a go start, a new status line), until
the user's next prompt (`spoke`) or `--answered` (a question dialog answered)."""
import pytest

import sessions
from helpers import NOW, SID_A, cli, crew, me, no_record, project, put_file, read_file
from sessions_files import load_session_files

STATUS = {'doing': 'bots spec', 'next': ['bots plan'], 'stuck': '', 'at': '2026-10-08T21:30:00Z'}
STAMP = '2026-10-06T20:00:00Z'


def asked(root, question, answered=False):
    return sessions.run_asked(root, me(root), NOW, question, answered)


def asks(root):
    return read_file(root)['asks']


def test_a_question_becomes_a_turns_ask_and_leaves_the_status_line_alone(tmp_path, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status=STATUS)
    assert asked(tmp_path, '  Which of A, B or C\nshould the bots use? ') == 0
    assert asks(tmp_path) == [{'id': 1, 'run': '', 'why': 'Which of A, B or C should the bots use?', 'at': STAMP,
                               'turn': True, 'origin': 'own'}]
    assert read_file(tmp_path)['status']['stuck'] == ''
    assert capsys.readouterr().out == 'Asked the user, as a1: Which of A, B or C should the bots use?\n'


def test_a_stuck_line_the_session_set_itself_is_kept_beside_the_question(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status={**STATUS, 'stuck': 'the gates', 'stuckOn': 'blocked'})
    assert asked(tmp_path, 'Shall I go on?') == 0
    assert read_file(tmp_path)['status']['stuck'] == 'the gates'
    assert [item['why'] for item in asks(tmp_path)] == ['Shall I go on?']


def test_a_session_with_no_file_yet_gets_one_holding_the_question(tmp_path):
    crew(tmp_path)
    asked(tmp_path, 'Which map?')
    assert [item['why'] for item in asks(tmp_path)] == ['Which map?']


def test_a_later_question_keeps_the_earlier_one_open(tmp_path):
    # j444: the user's first question was lost when the next turn ended on another; only their prompt answers both.
    crew(tmp_path)
    asked(tmp_path, 'Which map?')
    asked(tmp_path, 'Which colour?')
    asked(tmp_path, 'Which map?')  # asked again: still one
    assert [item['why'] for item in asks(tmp_path)] == ['Which map?', 'Which colour?']


def test_a_long_question_is_cut_to_one_board_line_and_answered_by_the_same_text(tmp_path):
    crew(tmp_path)
    question = 'Which? ' + 'x' * 300 + '?'
    asked(tmp_path, question)
    why = asks(tmp_path)[0]['why']
    assert len(why) == sessions.LINE_MAX and why.endswith('…')
    asked(tmp_path, question, answered=True)
    assert asks(tmp_path) == []


def test_answered_closes_that_question_only(tmp_path, capsys):
    crew(tmp_path)
    asked(tmp_path, 'Which map?')
    asked(tmp_path, 'Which colour?')
    capsys.readouterr()
    assert asked(tmp_path, 'Which map?', answered=True) == 0
    assert [item['why'] for item in asks(tmp_path)] == ['Which colour?']
    assert capsys.readouterr().out == 'Answered.\n'
    assert asked(tmp_path, 'Which map?', answered=True) == 0
    assert capsys.readouterr().out == 'Nothing to clear.\n'


def test_answered_clears_a_stuck_line_an_older_mod_made_of_that_question(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status={**STATUS, 'stuck': 'Which map?', 'stuckOn': 'user'})
    assert asked(tmp_path, 'Which map?', answered=True) == 0
    assert read_file(tmp_path)['status']['stuck'] == ''


@pytest.mark.parametrize('stuck, on', [('Which colour?', 'user'), ('Which map?', 'blocked')])
def test_an_answer_leaves_any_other_stuck_line_alone(tmp_path, stuck, on):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status={**STATUS, 'stuck': stuck, 'stuckOn': on})
    asked(tmp_path, 'Which map?')
    assert asked(tmp_path, 'Which map?', answered=True) == 0
    assert read_file(tmp_path)['status']['stuck'] == stuck


def test_a_turns_question_past_five_asks_drops_nothing(tmp_path):
    """j385: no cap on waiting asks: a turn's question no longer drops the oldest turn's."""
    crew(tmp_path)
    assert sessions.run_ask(tmp_path, me(tmp_path), NOW, 'git push', 'push from outside the sandbox', None) == 0
    for number in range(1, 6):
        asked(tmp_path, f'Question {number}?')
    assert [item['why'] for item in asks(tmp_path)] == [
        'push from outside the sandbox', 'Question 1?', 'Question 2?', 'Question 3?', 'Question 4?', 'Question 5?']


@pytest.mark.parametrize('question, refusal', [
    ('  \n ', 'asked needs the question'),
    ('Shall I ask acme-57?', 'This one mentions acme-57'),
])
def test_asked_refuses_an_empty_question_or_one_naming_an_address(tmp_path, question, refusal):
    crew(tmp_path)
    with pytest.raises(sessions.Refusal, match=refusal):
        asked(tmp_path, question)
    assert no_record(tmp_path)


def test_the_command_line_takes_the_question_and_answered(tmp_path):
    crew(tmp_path)
    assert cli(tmp_path, 'asked', 'Which map?', **me(tmp_path)) == 0
    assert [item['why'] for item in asks(tmp_path)] == ['Which map?']
    assert cli(tmp_path, 'asked', '--answered', 'Which map?', **me(tmp_path)) == 0
    assert asks(tmp_path) == []


# -- one question, one ask: a session's own `ask` in a turn and that turn's closing question --------------------------

OWN_ASK = {'id': 1, 'run': '', 'why': 'Map A or B for the bots?', 'at': '2026-10-06T19:55:00Z'}


def test_a_closing_question_after_the_sessions_own_ask_files_nothing(tmp_path, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', spokenAt='2026-10-06T19:50:00Z', asks=[OWN_ASK])
    assert asked(tmp_path, 'Which map should the bots use, A or B?') == 0
    assert [item['id'] for item in asks(tmp_path)] == [1]
    assert capsys.readouterr().out == ('Already on the board as a1 ("Map A or B for the bots?"): the closing question '
                                       'is taken for that one and not filed again.\n')


@pytest.mark.parametrize('own, closing', [
    ('May I delete the old export folder?', 'Which of the two shop designs do you want?'),
    ('Map A or B for the bots?', 'Which colour should the bots have?'),
    ('Push version 4 to the public repository?', 'Push version 5 to the public repository?'),
    ('Publish the page?', 'Shall I publish the page and announce it to everyone?'),  # the ask and one more
    ('May I delete the old export folder?', 'May I keep the old export folder?'),
])
def test_a_closing_question_on_something_else_is_filed_beside_the_sessions_own_ask(tmp_path, own, closing):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', spokenAt='2026-10-06T19:50:00Z', asks=[{**OWN_ASK, 'why': own}])
    asked(tmp_path, closing)
    assert [item['why'] for item in asks(tmp_path)] == [own, closing]


@pytest.mark.parametrize('own, spoken', [
    (OWN_ASK, {'spokenAt': '2026-10-06T19:58:00Z'}),  # filed before the user's last prompt
    ({**OWN_ASK, 'at': '2026-10-06T19:30:00Z'}, {}),  # never spoken to, a turn long past
    ({**OWN_ASK, 'run': 'Scripts\\gates.ps1'}, {}),  # a command to run, not a question
])
def test_the_closing_question_is_filed_beside_an_own_ask_of_another_turn_or_a_command(tmp_path, own, spoken):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', asks=[own], **spoken)
    asked(tmp_path, 'Which colour?')
    assert [item['why'] for item in asks(tmp_path)] == ['Map A or B for the bots?', 'Which colour?']


# -- a question tool's open dialog (j152): marked, so a relay from the phone knows only the PC answers it ----------

def test_a_dialog_question_is_a_turns_ask_marked_dialog(tmp_path, capsys):
    crew(tmp_path)
    assert sessions.run_asked(tmp_path, me(tmp_path), NOW, 'Which map?', dialog=True) == 0
    assert asks(tmp_path) == [{'id': 1, 'run': '', 'why': 'Which map?', 'at': STAMP, 'turn': True, 'dialog': True,
                               'origin': 'own'}]
    assert capsys.readouterr().out == 'Asked the user, as a1: Which map?\n'
    assert load_session_files(project(tmp_path))[SID_A].asks[0].dialog is True


def test_a_plain_question_is_no_dialog(tmp_path):
    crew(tmp_path)
    asked(tmp_path, 'Which map?')
    assert 'dialog' not in asks(tmp_path)[0]
    assert load_session_files(project(tmp_path))[SID_A].asks[0].dialog is False


def test_a_turns_question_then_its_dialog_is_one_ask_marked_dialog(tmp_path):
    crew(tmp_path)
    asked(tmp_path, 'Which map?')
    sessions.run_asked(tmp_path, me(tmp_path), NOW, 'Which map?', dialog=True)
    assert [(item['why'], item.get('dialog')) for item in asks(tmp_path)] == [('Which map?', True)]


def test_answered_clears_a_dialog_question(tmp_path, capsys):
    crew(tmp_path)
    sessions.run_asked(tmp_path, me(tmp_path), NOW, 'Which map?', dialog=True)
    capsys.readouterr()
    assert asked(tmp_path, 'Which map?', answered=True) == 0
    assert asks(tmp_path) == []
    assert capsys.readouterr().out == 'Answered.\n'


def test_the_command_line_takes_dialog(tmp_path):
    crew(tmp_path)
    assert cli(tmp_path, 'asked', '--dialog', 'Which map?', **me(tmp_path)) == 0
    assert asks(tmp_path)[0].get('dialog') is True
    assert cli(tmp_path, 'asked', '--answered', 'Which map?', **me(tmp_path)) == 0
    assert asks(tmp_path) == []
