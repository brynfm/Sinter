"""Tests for `ask`: a command the sandbox refused, which the user must run, recorded for the board's Needs you."""
import json
from datetime import timedelta

import pytest

import sessions
import sessions_ask
import sessions_store as store
from helpers import NOW, SID_A, SID_C, alive, cli, crew, me, project, put_file, read_file

RUN = 'Scripts\\gates.ps1 -All'
WHY = 'The gates need the GPU, which the sandbox refuses'


def ask(root, run=None, why=None, done=None, now=NOW, env=None):
    return sessions.run_ask(root, env or me(root), now, run, why, done, state_of=alive)


def board_json(root):
    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, alive, caller=caller)
    return sessions.board_data(root, caller, directory, sessions.load_session_files(caller.root), NOW, alive)


def board_text(root):
    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, alive, caller=caller)
    return sessions.format_board(root, caller, directory, sessions.load_session_files(caller.root), NOW, alive)


def held(root):
    return [(item['id'], item['run']) for item in read_file(root)['asks']]


def test_an_ask_is_kept_in_the_sessions_own_file_and_says_what_to_do_next(tmp_path, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    assert ask(tmp_path, RUN, WHY) == 0
    data = read_file(tmp_path)
    assert data['asks'] == [{'id': 1, 'run': RUN, 'why': WHY, 'at': '2026-10-06T20:00:00Z', 'origin': 'own'}]
    assert data['askLast'] == 1
    assert capsys.readouterr().out == (f'Asked the user to run it, as a1: {RUN}\n'
                                       'In Needs you. On first delivery, give the user the exact command for their '
                                       'terminal in one factual line. For status updates, state what is pending '
                                       'without repeating the command. End the update with (ask a1). Stop here. '
                                       'Once they confirm it ran, use sessions.py ask --done 1.\n')


def test_ask_alone_lists_what_waits_or_says_nothing_does(tmp_path, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    assert ask(tmp_path) == 0
    assert capsys.readouterr().out == 'Nothing waits for the user.\n'
    ask(tmp_path, RUN, WHY)
    ask(tmp_path, 'git push', 'Pushing needs the user')
    capsys.readouterr()
    assert ask(tmp_path) == 0
    clock = NOW.astimezone().strftime('%H:%M')
    assert capsys.readouterr().out == (f'a1 ({clock}) {WHY}: {RUN}\n'
                                       f'a2 ({clock}) Pushing needs the user: git push\n')


def test_done_removes_one_ask_by_its_id_with_or_without_its_letter(tmp_path, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    for run in ('one', 'two', 'three'):
        ask(tmp_path, run, WHY)
    capsys.readouterr()
    assert ask(tmp_path, done='2') == 0
    assert capsys.readouterr().out == 'Done: a2.\n'
    assert ask(tmp_path, done='a3') == 0
    assert capsys.readouterr().out == 'Done: a3.\n'
    assert held(tmp_path) == [(1, 'one')]


def test_done_all_removes_every_ask_and_says_so_when_there_are_none(tmp_path, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    ask(tmp_path, 'one', WHY)
    ask(tmp_path, 'two', WHY)
    capsys.readouterr()
    assert ask(tmp_path, done='all') == 0
    assert capsys.readouterr().out == 'Done: all 2.\n'
    assert held(tmp_path) == []
    assert ask(tmp_path, done='all') == 0
    assert capsys.readouterr().out == 'Nothing waits for the user.\n'


def test_done_of_an_id_not_held_is_refused_naming_the_ids_held(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    ask(tmp_path, 'one', WHY)
    ask(tmp_path, 'two', WHY)
    with pytest.raises(sessions.Refusal, match=r'^There is no a7: you have a1, a2\.$'):
        ask(tmp_path, done='7')
    with pytest.raises(sessions.Refusal, match=r'^There is no a0: you have a1, a2\.$'):
        ask(tmp_path, done='0')
    ask(tmp_path, done='all')
    with pytest.raises(sessions.Refusal, match=r'^There is no a1: nothing waits for the user\.$'):
        ask(tmp_path, done='1')
    with pytest.raises(sessions.Refusal, match=r'^--done takes an ask'):
        ask(tmp_path, done='the gates')


def test_a_sixth_and_an_eleventh_ask_are_stored_and_shown(tmp_path):
    """j385: no cap on waiting asks; the board nudges a review instead."""
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    for number in range(1, 12):
        assert ask(tmp_path, f'run {number}', WHY) == 0
    assert held(tmp_path) == [(number, f'run {number}') for number in range(1, 12)]
    shown = next(row for row in board_json(tmp_path)['sessions'] if row['name'] == 'guns')['asks']
    assert [item['id'] for item in shown] == list(range(1, 12))



def test_an_id_is_never_used_twice_though_its_ask_is_done(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    ask(tmp_path, 'one', WHY)
    ask(tmp_path, 'two', WHY)
    ask(tmp_path, done='all')
    ask(tmp_path, 'three', WHY)
    assert held(tmp_path) == [(3, 'three')]
    ask(tmp_path, done='3')
    ask(tmp_path, 'four', WHY)
    assert held(tmp_path) == [(4, 'four')]


@pytest.mark.parametrize('run, what', [
    ('git\tpush', 'a tab'),
    ('git push\nrm -rf /', 'a line break'),
    ('git push\r', 'a line break'),
    ('echo \x1b[2J', 'the character U+001B'),
    ('echo \x7f', 'the character U+007F'),
    ('echo café', 'the character U+00E9'),
    ('echo ;', 'the character U+037E'),  # a Greek question mark, which looks like a semicolon
    ('', 'no characters'),
    ('   ', 'no characters'),
    ('x' * 1001, '1001 characters'),
])
def test_a_command_that_is_not_printable_ascii_is_refused_and_nothing_is_kept(tmp_path, run, what):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    before = read_file(tmp_path)
    with pytest.raises(sessions.Refusal) as refusal:
        ask(tmp_path, run, WHY)
    assert str(refusal.value) == ('--run must be 1-1000 printable ASCII characters (0x20-0x7E): no tabs, newlines '
                                  f'or other characters; this one has {what}.')
    assert read_file(tmp_path) == before


def test_a_thousand_printable_characters_are_kept_as_written(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    run = ''.join(chr(code) for code in range(0x20, 0x7F)) * 11
    run = run[:1000]
    assert ask(tmp_path, run, WHY) == 0
    assert held(tmp_path) == [(1, run)]


def test_the_why_is_one_line_and_is_required(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    with pytest.raises(sessions.Refusal, match=r'^--why must be 1-200 characters on one line; this one is 0\.$'):
        ask(tmp_path, RUN, None)
    ask(tmp_path, RUN, 'Needs\n  the user')
    assert read_file(tmp_path)['asks'][0]['why'] == 'Needs the user'


def test_done_with_a_command_or_a_why_is_refused(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    with pytest.raises(sessions.Refusal, match=r'^ask --done takes no --run or --why'):
        ask(tmp_path, RUN, None, done='1')
    with pytest.raises(sessions.Refusal, match=r'^ask --done takes no --run or --why'):
        ask(tmp_path, None, WHY, done='1')


QUESTION = 'Keep the Mocap clip or the Lyra one for the reload?'
EARLIER_TURN = NOW - timedelta(minutes=30)  # an own ask a turn before the closing question (j647)


def test_why_alone_is_a_question_for_the_user_kept_until_it_is_answered(tmp_path, capsys):
    # j441: a decision handed to the user (a Done line's "his decision") never reached Needs you.
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    assert cli(tmp_path, 'job', 'new', 'Mocap review', **me(tmp_path)) == 0  # j1, its current job
    capsys.readouterr()
    assert ask(tmp_path, None, QUESTION) == 0
    assert read_file(tmp_path)['asks'] == [{'id': 1, 'run': '', 'why': QUESTION, 'at': '2026-10-06T20:00:00Z',
                                            'job': 1, 'origin': 'own'}]
    assert capsys.readouterr().out == (f'Asked the user, as a1: {QUESTION}\n'
                                       'In Needs you. On first delivery, tell the user what they need to decide and '
                                       'the options in one factual line. For status updates, state what is pending '
                                       'without repeating the question. End the update with (ask a1). Stop here. '
                                       'Once they answer, use sessions.py ask --done 1.\n')
    assert ask(tmp_path, None, QUESTION) == 0 and len(read_file(tmp_path)['asks']) == 1  # the same question: one ask
    update = capsys.readouterr().out
    assert QUESTION not in update and '(ask a1).' in update
    ask(tmp_path, None, 'Push now')  # no stop of its own: one added
    assert capsys.readouterr().out.startswith('Asked the user, as a2: Push now.\nIn Needs you.')
    ask(tmp_path, done='2')
    ask(tmp_path)
    clock = NOW.astimezone().strftime('%H:%M')
    assert capsys.readouterr().out.splitlines()[-1] == f'a1 ({clock}) {QUESTION}'


@pytest.mark.parametrize('run', [None, RUN])
def test_later_feedback_uses_the_assigned_id_and_a_new_decision_gets_its_own(tmp_path, capsys, run):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Review.', askLast=11)
    assert sessions.run_ask(tmp_path, me(tmp_path), NOW, run, WHY, None, state_of=alive, later=True, at_pc='') == 0
    feedback = capsys.readouterr().out
    assert '(ask a12).' in feedback and 'Continue work that does not depend on it.' in feedback
    assert 'Stop here' not in feedback
    if run:
        assert feedback.splitlines()[0].endswith(run) and feedback.count(run) == 1
    assert feedback.endswith('use sessions.py ask --done 12.\n')
    [pending] = read_file(tmp_path)['asks']
    assert pending['id'] == 12 and pending['later'] and pending['atPc'] and pending['run'] == (run or '')
    assert ask(tmp_path, why='Which draft should I keep?') == 0
    assert '(ask a13).' in capsys.readouterr().out
    first, second = read_file(tmp_path)['asks']
    assert first == pending and second['id'] == 13 and second['why'] == 'Which draft should I keep?'
    # Explicitly asking again still resets later (j171), even with a newer ask on the same card.
    assert ask(tmp_path, run, WHY) == 0
    feedback = capsys.readouterr().out
    assert '(ask a12).' in feedback and 'Stop here.' in feedback and RUN not in feedback
    first, other = read_file(tmp_path)['asks']
    assert first == {k: v for k, v in pending.items() if k != 'later'} and other == second


@pytest.mark.parametrize('kind', ['question', 'already at PC', 'now at PC', 'command'])
def test_reused_ask_keeps_an_unread_answer_and_only_points_to_a_usable_relay(tmp_path, capsys, kind):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Review.', askLast=11)
    run = RUN if kind == 'command' else None

    def record(at_pc):
        return sessions.run_ask(tmp_path, me(tmp_path), NOW, run, QUESTION, None, state_of=alive,
                                at_pc='' if at_pc else None)

    assert record(kind == 'already at PC') == 0
    # Simulate an answer already in the store, even when the relay path itself would refuse it.
    with sessions._writing(project(tmp_path)) as conn:
        store.put_answer(conn, SID_A, 12, 'Private synthetic reply', sessions._stamp(NOW), SID_C)
    assert ask(tmp_path, why='Which date?') == 0
    capsys.readouterr()
    assert record(kind == 'now at PC') == 0
    feedback = capsys.readouterr().out
    if kind == 'question':
        assert feedback == ('a12 has an unread answer. Read it in your own session with '
                            'sessions.py ask --answer a12. Reading it closes the ask.\n')
    else:
        assert feedback == 'a12 waits for the user at the PC. No relayed answer counts.\n'
    pending, other = read_file(tmp_path)['asks']
    assert pending['id'] == 12 and pending['answer'] == 'Private synthetic reply'
    assert bool(pending.get('atPc')) == kind.endswith('at PC')
    assert other['id'] == 13 and 'answer' not in other


def draft_ask(root, why='Which draft?', **options):
    return sessions.run_ask(root, me(root), NOW, None, why, None, state_of=alive, **options)


@pytest.fixture
def answered_draft(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Review.', askLast=11)
    with sessions._writing(project(tmp_path)) as conn:
        owner = store.key_of(conn, SID_A)
        for title in ('First draft', 'Revision'):
            store.new_job(conn, owner, title, 'review', sessions._stamp(NOW), 'command', current=title == 'First draft')
    assert draft_ask(tmp_path, detail='A or B', job='j1') == 0
    with sessions._writing(project(tmp_path)) as conn:
        store.put_answer(conn, SID_A, 12, 'Private choice B', sessions._stamp(NOW), SID_C)
    return tmp_path


@pytest.mark.parametrize('change', [dict(detail='C or D'), dict(job='j2'), dict(detail='C or D', at_pc='', later=True)])
def test_unread_answer_cannot_move_to_changed_options_or_job(answered_draft, change, capsys, monkeypatch):
    root = answered_draft
    original = read_file(root)
    capsys.readouterr()
    with monkeypatch.context() as patch:
        patch.setattr(sessions_ask, '_write_own', lambda *args: pytest.fail('rewrote the original ask'))
        with pytest.raises(sessions.Refusal) as refused:
            draft_ask(root, **change)
    assert str(refused.value) == ('The unread answer belongs to the original a12. Nothing changed. '
                                  'Use a distinct --why for new options or a different job.')
    assert capsys.readouterr().out == ''
    assert read_file(root) == original
    assert draft_ask(root, 'Which revised draft?', detail='C or D', job='j2') == 0
    old, new = read_file(root)['asks']
    assert old == original['asks'][0] and old['answer'] == 'Private choice B'
    assert (new['id'], new['detail'], new['blocks']) == (13, 'C or D', 2) and 'answer' not in new
    assert 'Private choice B' not in capsys.readouterr().out


def test_unchanged_answer_stays_with_original_job_when_current_job_changes(answered_draft, capsys):
    root = answered_draft
    [original] = read_file(root)['asks']
    assert original['job'] == original['blocks'] == 1
    capsys.readouterr()
    for unchanged in ({}, dict(detail='A or B', job='1')):
        assert draft_ask(root, **unchanged) == 0
        assert 'sessions.py ask --answer a12' in capsys.readouterr().out
    with sessions._writing(project(root)) as conn:
        store.make_current(conn, 2, sessions._stamp(NOW))
    assert draft_ask(root) == 0
    assert capsys.readouterr().out == ('a12 has an unread answer for the original request. '
                                       'Use a distinct --why for a different job.\n')
    assert read_file(root)['asks'] == [original]


def test_a_turn_question_still_blocks_when_repeated_with_later(tmp_path, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Review.', askLast=3, asks=[
        {'id': 3, 'run': '', 'why': QUESTION, 'at': '2026-10-06T19:00:00Z', 'turn': True}])
    assert sessions.run_ask(tmp_path, me(tmp_path), NOW, None, QUESTION, None, state_of=alive, later=True) == 0
    feedback = capsys.readouterr().out
    assert '(ask a3).' in feedback and 'Stop here.' in feedback and 'Continue work' not in feedback
    [pending] = read_file(tmp_path)['asks']
    assert pending['turn'] and 'later' not in pending


def test_a_question_survives_a_go_start_a_new_status_line_and_the_job_closing(tmp_path):
    # j444: a stuck line on the user was cleared by the next go start; the ask it now makes stays until answered.
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    assert sessions.run_status(tmp_path, me(tmp_path), NOW, None, None, QUESTION, 'user') == 0
    assert [item['why'] for item in read_file(tmp_path)['asks']] == [QUESTION]
    sessions.run_status(tmp_path, me(tmp_path), NOW, 'another task', None, '')
    assert [item['why'] for item in read_file(tmp_path)['asks']] == [QUESTION]
    sessions.run_status(tmp_path, me(tmp_path), NOW, None, None, QUESTION, 'user')
    assert len(read_file(tmp_path)['asks']) == 1  # set again: still one


def test_done_on_a_question_clears_the_stuck_line_that_asked_it(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    sessions.run_status(tmp_path, me(tmp_path), NOW, 'j391 review', None, QUESTION, 'user')
    assert ask(tmp_path, done='1') == 0
    data = read_file(tmp_path)
    assert data['asks'] == [] and data['status']['stuck'] == '' and data['status']['doing'] == 'j391 review'


def test_the_users_prompt_answers_a_turns_question_but_not_one_the_session_asked(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    ask(tmp_path, None, QUESTION, now=EARLIER_TURN)
    sessions.run_asked(tmp_path, me(tmp_path), NOW, 'Shall I go on?')
    sessions.run_spoke(tmp_path, me(tmp_path), NOW)
    assert [item['why'] for item in read_file(tmp_path)['asks']] == [QUESTION]


def test_an_open_question_does_not_hold_the_job_but_a_command_does(tmp_path, capsys):
    # A decision handed to the user outlives its task (j441); a step of the task's own does not (CIDE #17).
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    ask(tmp_path, None, QUESTION)
    assert sessions.run_status(tmp_path, me(tmp_path), NOW, None, None, None, job_done=True) == 0
    ask(tmp_path, RUN, WHY)
    with pytest.raises(sessions.Refusal, match=r'^a2 waits on the user'):
        sessions.run_status(tmp_path, me(tmp_path), NOW, None, None, None, job_done=True)


def test_the_board_shows_each_ask_under_its_session(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    ask(tmp_path, RUN, WHY)
    ask(tmp_path, 'git push ' + 'x' * 200, 'Pushing needs the user')
    lines = board_text(tmp_path).splitlines()
    at = next(index for index, line in enumerate(lines) if line.startswith('guns ('))
    assert lines[at + 1] == f'  run: {RUN}'
    assert lines[at + 2] == sessions._cut('  run: git push ' + 'x' * 200)
    assert len(lines[at + 2]) == sessions.BOARD_LINE_MAX


def test_the_board_data_carries_each_ask_and_an_empty_list_without_one(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    ask(tmp_path, RUN, WHY)
    rows = {row['name']: row for row in board_json(tmp_path)['sessions']}
    assert rows['guns']['asks'] == [{'id': 1, 'run': RUN, 'why': WHY, 'at': '2026-10-06T20:00:00Z', 'job': None, 'blocks': None,
                                     'turn': False, 'dialog': False, 'now': False, 'detail': '', 'atPc': False,
                                     'answered': False}]
    assert rows['ships']['asks'] == []
    json.dumps(board_json(tmp_path), ensure_ascii=True)  # the mod reads it as ASCII


def test_a_file_from_before_asks_reads_as_none_and_keeps_its_other_fields(tmp_path, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status={'doing': 'task 5', 'next': [], 'stuck': '',
                                                    'at': '2026-10-06T19:00:00Z'})
    assert ask(tmp_path) == 0
    assert capsys.readouterr().out == 'Nothing waits for the user.\n'
    ask(tmp_path, RUN, WHY)
    data = read_file(tmp_path)
    assert data['status']['doing'] == 'task 5'
    assert data['asks'][0]['id'] == 1


def test_a_hand_edited_ask_that_is_not_printable_ascii_is_dropped_on_reading(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', askLast=3, asks=[
        {'id': 2, 'run': 'git push\nrm -rf /', 'why': 'Bad', 'at': '2026-10-06T19:00:00Z'},
        {'id': 3, 'run': RUN, 'why': WHY, 'at': '2026-10-06T19:00:00Z'},
        {'id': 'four', 'run': RUN, 'why': WHY, 'at': '2026-10-06T19:00:00Z'}])
    rows = {row['name']: row for row in board_json(tmp_path)['sessions']}
    assert [item['id'] for item in rows['guns']['asks']] == [3]
    ask(tmp_path, 'next', WHY)
    assert held(tmp_path) == [(3, RUN), (4, 'next')]


def test_quoted_question_and_options_survive_cli_and_database_round_trip(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Layout.')
    question = """Keep Robin's "North Star" label or "--later"?"""
    options = """A. Keep "North Star"\nB. Use Robin's draft"""
    fields = ('ask', '--why', question, '--detail', options)
    assert cli(tmp_path, *fields, **me(tmp_path)) == 0
    [item] = read_file(tmp_path)['asks']
    assert (item['why'], item['detail'], item['run']) == (question, options, '')
    assert 'later' not in item
    assert cli(tmp_path, *fields, **me(tmp_path)) == 0
    assert read_file(tmp_path)['asks'] == [item]


def test_an_unpaired_double_quote_is_kept_and_warned_about(tmp_path, capsys):
    # j500 B: the text arrives whole (the round trip above); a shell that cut it at a quote leaves one unpaired.
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Layout.')
    cut = 'The README arrived (opening, a fuller "Is it worth installing?'
    assert cli(tmp_path, 'ask', '--why', cut, **me(tmp_path)) == 0
    assert read_file(tmp_path)['asks'][0]['why'] == cut
    assert 'unpaired double quote' in capsys.readouterr().out
    assert cli(tmp_path, 'ask', '--why', 'Keep "North Star"?', **me(tmp_path)) == 0
    assert 'unpaired double quote' not in capsys.readouterr().out


def test_the_command_line_takes_run_why_and_done(tmp_path, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    env = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
    assert sessions.main(['ask', '--run', RUN, '--why', WHY], {'CLAUDE_CONFIG_DIR': str(tmp_path), **env},
                         NOW) == 0
    assert sessions.main(['ask', '--done', '1'], {'CLAUDE_CONFIG_DIR': str(tmp_path), **env}, NOW) == 0
    assert capsys.readouterr().out.splitlines()[-1] == 'Done: a1.'
    assert sessions.main(['ask', '--run', 'a\tb', '--why', WHY], {'CLAUDE_CONFIG_DIR': str(tmp_path), **env},
                         NOW) == 2


def test_the_coordinators_own_line_counts_a_session_with_an_open_ask_as_waiting_on_the_user(tmp_path, capsys):
    # CIDE #17: the board and the mod counted asks already; the line above the coordinator's chat box did not.
    from helpers import START, coordinated, coordinator_file
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    put_file(tmp_path, SID_A, 'Weapons.')
    ask(tmp_path, RUN, WHY)
    capsys.readouterr()
    assert sessions.run_here(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, state_of=alive) == 0
    assert capsys.readouterr().out == 'coordinator · 1 waiting on you · no day open\n'


def test_the_board_says_a_turns_question_waits_on_the_user_now_until_the_session_takes_another_turn(tmp_path):
    # j444: a prompt waiting on the user's reply now, told apart from something still owed.
    from helpers import write_record
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    ask(tmp_path, None, QUESTION, now=EARLIER_TURN)
    sessions.run_asked(tmp_path, me(tmp_path), NOW, 'Shall I go on?')
    now_ms = int(NOW.timestamp() * 1000)

    def flags(**record):
        write_record(tmp_path, 100, SID_A, **record)
        return [(item['why'], item['now']) for item in board_json(tmp_path)['sessions'][0]['asks']]

    assert flags(statusUpdatedAt=now_ms - 10_000) == [(QUESTION, False), ('Shall I go on?', True)]
    assert flags(statusUpdatedAt=now_ms + 5 * 60_000) == [(QUESTION, False), ('Shall I go on?', False)]  # a turn since
    assert flags(status='busy', statusUpdatedAt=now_ms - 10_000) == [(QUESTION, False), ('Shall I go on?', False)]


def test_a_version_6_database_keeps_its_asks_through_the_upgrade(tmp_path):
    import sessions_store as store
    from helpers import project
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    ask(tmp_path, RUN, WHY)
    conn = store.connect(project(tmp_path) / sessions.DATABASE)
    conn.execute('DROP TABLE asks')
    conn.execute(next(statement for statement in store.SCHEMA if statement.startswith('CREATE TABLE asks (')))
    conn.execute("INSERT INTO asks (session, id, run, why, at) SELECT id, 1, ?, ?, '2026-10-06T20:00:00Z' FROM "
                 'sessions WHERE conversation_id = ?', (RUN, WHY, SID_A))
    conn.execute('ALTER TABLE projects DROP COLUMN rank')
    conn.execute('ALTER TABLE jobs DROP COLUMN model')
    conn.execute('ALTER TABLE jobs DROP COLUMN effort')
    conn.execute('PRAGMA user_version = 6')
    store.commit(conn)
    conn.close()
    ask(tmp_path, None, QUESTION)  # a write: the upgrade, then the question with its new fields
    assert read_file(tmp_path)['asks'] == [{'id': 1, 'run': RUN, 'why': WHY, 'at': '2026-10-06T20:00:00Z'},
                                           {'id': 2, 'run': '', 'why': QUESTION, 'at': '2026-10-06T20:00:00Z', 'origin': 'own'}]
    conn = store.connect(project(tmp_path) / sessions.DATABASE)
    assert store.version(conn) == store.SCHEMA_VERSION
    conn.close()
