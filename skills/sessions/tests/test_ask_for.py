"""Tests for `ask --for` (j533): the coordinator's question that is a session's goes on that session's card, not the
coordinator's. The user saw the coordinator ask on a session's behalf what the session's own card already asked."""
from pathlib import Path

import pytest

import sessions
from helpers import (NOW, SID_A, SID_B, SID_C, START, alive, cli, coordinated, coordinator_file, crew, jsonl, me,
                     put_file, read_file, title, write_transcript)

QUESTION = 'Approve the pad-l1 reference sheet?'


def ask(root, sid=SID_C, pid=102, why=None, done=None, run=None, ran=None, for_session='guns', also=False,
        state_of=alive):
    return sessions.run_ask(root, me(root, sid=sid, pid=pid), NOW, run, why, done, state_of=state_of, ran=ran,
                            for_session=for_session, also=also)


def own(root, sid, pid, why=None, run=None, done=None):
    return sessions.run_ask(root, me(root, sid=sid, pid=pid), NOW, run, why, done, state_of=alive)


def asks(root, sid):
    return [(item['id'], item['run'], item['why']) for item in read_file(root, sid=sid).get('asks', [])]


@pytest.fixture
def project(tmp_path):
    crew(tmp_path)  # guns (SID_A, 100), ships (SID_B, 101), terrain (SID_C, 102): terrain holds the role here
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    put_file(tmp_path, SID_B, 'Ships.')
    put_file(tmp_path, SID_C, 'Terrain.')
    own(tmp_path, SID_A, 100, why='Which sight first?')
    own(tmp_path, SID_A, 100, done='1')  # guns' record exists, holding no ask; its next id is 2
    return tmp_path


def test_the_coordinator_files_a_question_on_the_sessions_card_not_its_own(project, capsys):
    capsys.readouterr()
    assert ask(project, why=QUESTION) == 0
    assert asks(project, SID_A) == [(2, '', QUESTION)]
    assert asks(project, SID_C) == []
    assert capsys.readouterr().out == (
        f'Asked the user for guns, as guns a2: {QUESTION} It shows under guns in Needs you until answered; then pass '
        'the answer on and mark it done: sessions.py ask --for guns --done 2.\n')


def test_an_unpaired_double_quote_in_a_question_for_a_session_is_warned_about(project, capsys):
    # j500 T5: as the own ask: the text kept as given, a note naming this ask's done step.
    cut = 'Approve the "pad-l1 sheet?'
    capsys.readouterr()
    assert ask(project, why=cut) == 0
    assert asks(project, SID_A) == [(2, '', cut)]
    note = capsys.readouterr().out.splitlines()[-1]
    assert 'unpaired double quote' in note and '`ask --for guns --done 2`' in note


@pytest.mark.parametrize('name, written', [
    ('gates & perf', f'--for {SID_B[:8]} --done'),  # not one bare word: by the start of its id, never quoted
    ("Robin's ships", f'--for {SID_B[:8]} --done'),  # a quote inside: by the start of its id
    ('-ships', f'--for {SID_B[:8]} --done'),  # a leading dash would read as an option
])
def test_the_printed_command_names_the_session_so_it_pastes_into_either_shell(project, capsys, name, written):
    write_transcript(project, SID_B, jsonl(title(SID_B, name)))
    put_file(project, SID_B, 'Ships.', name=name)
    capsys.readouterr()
    ask(project, why=QUESTION, for_session=SID_B[:8])
    assert written in capsys.readouterr().out


def test_the_session_marks_it_done_itself_and_its_id_is_never_given_again(project):
    ask(project, why=QUESTION)
    assert own(project, SID_A, 100, done='a2') == 0
    own(project, SID_A, 100, why='Ship it?')
    assert asks(project, SID_A) == [(3, '', 'Ship it?')]


def test_an_id_the_coordinator_marked_done_is_never_given_again(project):
    ask(project, why=QUESTION)
    ask(project, done='a2')
    ask(project, why='Paint it red?')
    assert asks(project, SID_A) == [(3, '', 'Paint it red?')]


def test_the_ask_carries_the_sessions_current_job(project):
    cli(project, 'job', 'new', 'Sights', **me(project, sid=SID_A, pid=100))
    ask(project, why=QUESTION)
    found = read_file(project, sid=SID_A)['asks'][0]
    assert found['job'] == read_file(project, sid=SID_A)['currentJob']


def test_only_the_coordinator_files_on_another_sessions_card_or_reads_it(project):
    with pytest.raises(sessions.Refusal, match=r'Only the coordinator files an ask on another session\'s card'):
        ask(project, sid=SID_A, pid=100, why=QUESTION, for_session='ships')
    with pytest.raises(sessions.Refusal, match=r'Only the coordinator'):
        ask(project, sid=SID_A, pid=100, for_session='ships')


def test_for_takes_a_question_never_a_command(project):
    with pytest.raises(sessions.Refusal, match=r'ask --for files a question .*: a command it needs, guns asks itself'):
        ask(project, run='git push origin main', why='pushing needs the user')
    with pytest.raises(sessions.Refusal, match=r'ask --ran takes no --for'):
        ask(project, ran='git push origin main')
    assert asks(project, SID_A) == []


def test_for_names_another_session_never_the_coordinator_itself(project):
    with pytest.raises(sessions.Refusal, match=r'That is you: sessions\.py ask --why "<question>" files it on your own'):
        ask(project, why=QUESTION, for_session='terrain')


def test_a_closed_session_is_refused_as_the_board_shows_none_of_its_asks(project):
    def guns_closed(pid, start):
        return sessions.State.GONE if pid == 100 else sessions.State.RUNNING

    with pytest.raises(sessions.Refusal, match=r'guns is not running, and the board shows no asks of a closed session'):
        ask(project, why=QUESTION, state_of=guns_closed)
    assert asks(project, SID_A) == []


def test_a_session_with_no_record_is_refused(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    put_file(tmp_path, SID_C, 'Terrain.')
    with pytest.raises(sessions.Refusal, match=r'has no record yet, so no card to put the ask on'):
        ask(tmp_path, why=QUESTION, for_session=SID_B[:8])


def test_the_same_question_again_is_the_ask_already_there(project, capsys):
    own(project, SID_A, 100, why=QUESTION)
    capsys.readouterr()
    assert ask(project, why='  approve the PAD-L1   reference sheet? ') == 0
    assert asks(project, SID_A) == [(2, '', QUESTION)]
    assert capsys.readouterr().out == 'guns already asks the user this, as guns a2: nothing added.\n'


def test_a_stuck_line_that_names_its_open_ask_files_no_second_one(project, capsys):
    # c6 tests 2026-10-30: `ask` made a1; `status --stuck "draft awaits Robin (ask a1)"` made a2, then a5, for one question.
    session = me(project, sid=SID_A, pid=100)
    cli(project, 'ask', '--why', 'OK the draft?', **session)
    capsys.readouterr()
    cli(project, 'status', '--stuck', 'draft awaits the user (ask a2)', '--on', 'user', **session)
    cli(project, 'status', '--stuck', 'a2 draft (the user)', '--on', 'user', **session)
    capsys.readouterr()
    cli(project, 'ask', **session)
    listed = capsys.readouterr().out
    assert 'a2' in listed and 'a3' not in listed
    # A number that is no open ask, or a word holding one, is a question of its own.
    cli(project, 'status', '--stuck', 'needs a9 from the user', '--on', 'user', **session)
    cli(project, 'status', '--stuck', 'plan1 a1b2 unread', '--on', 'user', **session)
    capsys.readouterr()
    cli(project, 'ask', **session)
    listed = capsys.readouterr().out
    assert 'needs a9' in listed and 'plan1 a1b2 unread' in listed


def test_answering_the_ask_a_stuck_line_names_clears_the_line(project, capsys):
    session = me(project, sid=SID_A, pid=100)
    cli(project, 'ask', '--why', 'OK the draft?', **session)
    cli(project, 'status', '--stuck', 'draft awaits the user (ask a2)', '--on', 'user', **session)
    cli(project, 'ask', '--done', '2', **session)
    assert read_file(project, SID_A)['status']['stuck'] == ''


def test_marking_an_ask_done_keeps_a_stuck_line_that_only_has_its_number_as_a_word(project, capsys):
    """j147 M1: `paper a4 is late` is text, not a name for a4; only `(ask a4)` is. A stuck line on the user files its
    own ask (a1 here), so the asks marked done are others."""
    session = me(project, sid=SID_A, pid=100)
    cli(project, 'status', '--stuck', 'paper a4 is late', '--on', 'user', **session)
    for why in ('Second?', 'Third?', 'Fourth?'):
        cli(project, 'ask', '--why', why, **session)
    cli(project, 'ask', '--done', '4', **session)
    assert read_file(project, SID_A)['status']['stuck'] == 'paper a4 is late'
    cli(project, 'ask', '--why', 'Fifth?', **session)
    cli(project, 'status', '--stuck', 'draft awaits the user (ask a5)', '--on', 'user', **session)
    cli(project, 'ask', '--done', '5', **session)
    assert read_file(project, SID_A)['status']['stuck'] == ''


def test_its_stuck_line_on_the_user_is_the_same_question_and_done_clears_it_too(project, capsys):
    # j444: a stuck line on the user is an ask already; answered, the session waits on no one.
    cli(project, 'status', '--stuck', QUESTION, '--on', 'user', **me(project, sid=SID_A, pid=100))
    capsys.readouterr()
    assert ask(project, why=QUESTION.lower()) == 0
    assert capsys.readouterr().out == 'guns already asks the user this, as guns a2: nothing added.\n'
    assert ask(project, done='2') == 0
    status = read_file(project, sid=SID_A)['status']
    assert status['stuck'] == '' and 'stuckOn' not in status


def test_another_open_question_on_the_card_is_refused_unless_also(project):
    own(project, SID_A, 100, why='Which sight first?')
    with pytest.raises(sessions.Refusal, match=(
            r'guns already asks the user: a2 \(.*\) Which sight first\? One ask per thing: if this is that '
            r'decision, leave it there; if it is another, again with --also\.')):
        ask(project, why=QUESTION)
    assert asks(project, SID_A) == [(2, '', 'Which sight first?')]
    assert ask(project, why=QUESTION, also=True) == 0
    assert asks(project, SID_A) == [(2, '', 'Which sight first?'), (3, '', QUESTION)]


def test_a_command_on_the_card_is_no_other_question(project):
    own(project, SID_A, 100, run='git push origin main', why='pushing needs the user')
    ask(project, why=QUESTION)
    assert asks(project, SID_A) == [(2, 'git push origin main', 'pushing needs the user'), (3, '', QUESTION)]


def test_a_sixth_ask_on_a_card_is_stored_and_the_same_question_is_still_the_one_there(project, capsys):
    """j385: no cap on a card's asks."""
    own(project, SID_A, 100, why=QUESTION)
    for number in range(4):
        own(project, SID_A, 100, run=f'git push origin b{number}', why='pushing needs the user')
    assert ask(project, why='Paint it red?', also=True) == 0
    assert asks(project, SID_A)[-1] == (7, '', 'Paint it red?') and len(asks(project, SID_A)) == 6
    capsys.readouterr()
    assert ask(project, why=QUESTION) == 0
    assert capsys.readouterr().out == 'guns already asks the user this, as guns a2: nothing added.\n'


def test_the_coordinator_marks_one_done_on_the_card(project, capsys):
    ask(project, why=QUESTION)
    capsys.readouterr()
    assert ask(project, done='a2') == 0
    assert asks(project, SID_A) == []
    assert capsys.readouterr().out == 'Done: guns a2.\n'


def test_done_for_an_id_the_card_does_not_hold_or_a_command_is_refused(project):
    with pytest.raises(sessions.Refusal, match=r'guns has no a7: nothing waits on its card\.'):
        ask(project, done='7')
    own(project, SID_A, 100, run='git push origin main', why='pushing needs the user')
    with pytest.raises(sessions.Refusal, match=r'a2 is a command: once it ran, sessions\.py ask --ran'):
        ask(project, done='2')
    with pytest.raises(sessions.Refusal, match=r'--done takes an ask by its id'):
        ask(project, done='all')
    assert asks(project, SID_A) == [(2, 'git push origin main', 'pushing needs the user')]


def test_for_alone_lists_the_cards_asks(project, capsys):
    ask(project, why=QUESTION)
    capsys.readouterr()
    assert ask(project) == 0
    assert capsys.readouterr().out.startswith('a2 (')
    assert ask(project, for_session='ships') == 0
    assert capsys.readouterr().out == 'Nothing waits for the user from ships.\n'


@pytest.mark.parametrize('extra', [{'for_session': None, 'why': QUESTION}, {'done': '2'}, {}])
def test_also_goes_only_with_for_and_why(project, extra):
    with pytest.raises(sessions.Refusal, match=r'--also goes with --for and --why'):
        ask(project, also=True, **extra)


def test_the_command_line_takes_for_and_also(project, monkeypatch):
    seen = {}
    monkeypatch.setattr(sessions, 'run_ask', lambda *args, **kwargs: seen.update(kwargs) or 0)
    assert cli(project, 'ask', '--for', 'gates & perf', '--why', QUESTION, '--also',
               **me(project, sid=SID_C, pid=102)) == 0
    assert seen['for_session'] == 'gates & perf' and seen['also'] is True


def test_the_coordinators_instructions_file_a_sessions_question_on_its_card():
    text = ' '.join((Path(sessions.__file__).parent / 'coordinator.md').read_text(encoding='utf-8').split())
    assert '`sessions.py ask --for <session> --why "<decision>"`' in text
    assert 'ask --why "<session>: <decision>"' not in text
