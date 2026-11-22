"""Tests for one ask per action (j443): the user was asked for the same command (a push) on a session's card and the
coordinator's, and doing it in one left the other asking. A session's ask comes first; the coordinator is refused a
copy; done in either place, every ask for that command clears."""
import pytest

import sessions
from helpers import NOW, SID_A, SID_B, SID_C, START, cli, coordinated, coordinator_file, crew, me, read_file

PUSH = 'git push origin main'
WHY = 'pushing needs the user'


def ask(root, sid, pid, run=None, why=WHY, done=None, ran=None):
    return sessions.run_ask(root, me(root, sid=sid, pid=pid), NOW, run, why if done is None and ran is None else None,
                            done, ran=ran)


def asks(root, sid):
    return [(item['id'], item['run']) for item in read_file(root, sid=sid).get('asks', [])]


@pytest.fixture
def project(tmp_path):
    crew(tmp_path)  # guns (SID_A, 100), ships (SID_B, 101), terrain (SID_C, 102): terrain holds the role here
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    return tmp_path


def test_the_coordinator_is_refused_a_command_a_session_already_asks_the_user_for(project, capsys):
    ask(project, SID_A, 100, run=PUSH)
    with pytest.raises(sessions.Refusal, match=r'guns already asks the user to run this, as a1: one ask per action'):
        ask(project, SID_C, 102, run='  git  push origin main ')
    assert asks(project, SID_A) == [(1, PUSH)]
    assert sessions.run_ask(project, me(project, sid=SID_C, pid=102), NOW, None, None, None) == 0
    assert capsys.readouterr().out.splitlines()[-1] == 'Nothing waits for the user.'


def test_a_session_asking_for_a_command_the_coordinator_asked_for_takes_it_over(project, capsys):
    ask(project, SID_C, 102, run=PUSH)
    capsys.readouterr()
    ask(project, SID_A, 100, run=PUSH)
    assert asks(project, SID_A) == [(2, PUSH)] and asks(project, SID_C) == []  # d111: ids count across the project
    assert 'The coordinator asked for it too (a1); that ask is dropped: one ask per action.' in capsys.readouterr().out


def test_another_command_or_a_question_is_no_copy(project):
    ask(project, SID_A, 100, run=PUSH)
    ask(project, SID_C, 102, run='git push origin dev')
    ask(project, SID_C, 102, why='Push now?')
    assert asks(project, SID_C) == [(2, 'git push origin dev'), (3, '')]  # d111: guns holds a1


def test_done_on_a_command_clears_every_ask_for_it(project, capsys):
    # Two sessions may each ask for one push; once it ran, neither still asks.
    ask(project, SID_A, 100, run=PUSH)
    ask(project, SID_B, 101, run=PUSH)
    ask(project, SID_B, 101, run='git push origin dev')
    capsys.readouterr()
    assert ask(project, SID_A, 100, done='a1') == 0
    assert asks(project, SID_A) == [] and asks(project, SID_B) == [(3, 'git push origin dev')]  # d111
    assert capsys.readouterr().out == 'Done: a1. Cleared with it: ships a2.\n'


def test_ran_clears_every_ask_for_that_command_from_any_session(project, capsys):
    # The user may still do it from the coordinator's window: the coordinator then clears it everywhere.
    ask(project, SID_A, 100, run=PUSH)
    ask(project, SID_B, 101, run='git push origin dev')
    capsys.readouterr()
    assert ask(project, SID_C, 102, ran='git push  origin main') == 0
    assert asks(project, SID_A) == [] and asks(project, SID_B) == [(2, 'git push origin dev')]  # d111
    assert capsys.readouterr().out == 'Cleared: guns a1.\n'
    assert ask(project, SID_C, 102, ran=PUSH) == 0
    assert capsys.readouterr().out == 'No ask waits for that command.\n'


def test_ran_takes_a_printable_command_alone(project):
    with pytest.raises(sessions.Refusal, match='--ran must be 1-'):
        ask(project, SID_C, 102, ran='git\tpush')
    assert cli(project, 'ask', '--ran', PUSH, '--why', 'x', **me(project, sid=SID_C, pid=102)) == 2


def test_the_command_line_takes_ran(project):
    ask(project, SID_A, 100, run=PUSH)
    assert cli(project, 'ask', '--ran', PUSH, **me(project, sid=SID_C, pid=102)) == 0
    assert asks(project, SID_A) == []


def test_the_coordinators_instructions_say_one_ask_per_thing_and_how_to_clear_one_done_from_its_window():
    from pathlib import Path
    text = ' '.join((Path(sessions.__file__).parent / 'coordinator.md').read_text(encoding='utf-8').split())
    assert "Never ask the user what a session's card asks: one ask per thing, the session's" in text
    assert 'Done from your window anyway: `sessions.py ask --ran "<command>"` clears it everywhere' in text
