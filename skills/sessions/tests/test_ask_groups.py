"""j171 D2, D3: one key per ask; different sessions' asks with one key are one item (phone list, buzz, digest); a later
ask is never buzzed and listed under When you can; creating a duplicate says it is shown once."""
from datetime import timedelta
from types import SimpleNamespace

import pytest

import sessions
import sessions_remote
from helpers import NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, me, project, put_file
from sessions_ask_items import Ask, ask_key, group_asks, key_of

SIGHT = 'Which sight first?'
SIGHT_AGAIN = '  which   SIGHT first? '  # the same question, spaced and cased otherwise
SIGHT_STORED = ' '.join(SIGHT_AGAIN.split())  # as `ask` stores it: one line, spacing collapsed


@pytest.fixture
def crewed(tmp_path):
    crew(tmp_path)  # guns (SID_A, 100), ships (SID_B, 101), terrain (SID_C, 102): terrain holds the role here
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    for sid, note in ((SID_A, 'Guns.'), (SID_B, 'Ships.'), (SID_C, 'Terrain.')):
        put_file(tmp_path, sid, note)
    return tmp_path


def remote(root, action=None, sid=SID_C, pid=102, **options):
    return sessions_remote.run_remote(root, me(root, sid=sid, pid=pid), NOW, action, state_of=alive, **options)


def say(root, sid, pid, why, minutes=0, run=None, **options):
    """A session files an ask, `minutes` after NOW."""
    return sessions.run_ask(root, me(root, sid=sid, pid=pid), NOW + timedelta(minutes=minutes), run, why, None,
                            state_of=alive, **options)


def listed(root, capsys):
    capsys.readouterr()
    assert remote(root) == 0
    return capsys.readouterr().out.splitlines()


def buzzed(root, capsys):
    capsys.readouterr()
    assert remote(root, buzz=True) == 0
    return capsys.readouterr().out.splitlines()


def ask(number, why='', run='', at='2026-10-06T14:00:00Z', **fields):
    return Ask(id=number, run=run, why=why, at=at, **fields)


def file(sid):
    return SimpleNamespace(session_id=sid)


# -- the key and the groups -----------------------------------------------------------------------------------------

def test_a_commands_key_collapses_its_spacing_and_keeps_its_case():
    assert ask_key(ask(1, 'Push?', run='  git   push  origin main ')) == 'run:git push origin main'
    assert ask_key(ask(1, 'Other words', run='git push origin main')) == ask_key(ask(2, run='git push origin main'))
    assert ask_key(ask(1, run='git push Origin')) != ask_key(ask(2, run='git push origin'))


def test_a_questions_key_folds_spacing_and_case():
    assert ask_key(ask(1, SIGHT)) == ask_key(ask(2, SIGHT_AGAIN)) == 'why:which sight first?'
    assert key_of('', SIGHT) != key_of(SIGHT, SIGHT)  # a command's key never meets a question's


def test_groups_merge_sessions_oldest_first_in_the_order_of_their_first_member():
    a, b, c = file(SID_A), file(SID_B), file(SID_C)
    late = (a, ask(1, SIGHT, at='2026-10-06T14:05:00Z'))
    early = (b, ask(2, SIGHT_AGAIN, at='2026-10-06T14:01:00Z'))
    zoom = (c, ask(3, 'Zoom?'))
    third = (c, ask(4, SIGHT, at='2026-10-06T14:09:00Z'))
    assert group_asks([zoom, late, early, third]) == [[zoom], [early, late, third]]


def test_a_groups_blocking_ask_is_shown_first_before_an_older_later_or_at_pc_one():
    # j171 re-review m1: phone, board and digest name the one ask decide.ts toasts
    a, b, c = file(SID_A), file(SID_B), file(SID_C)
    later = (a, ask(1, SIGHT, at='2026-10-06T14:01:00Z', later=True))
    at_pc = (b, ask(2, SIGHT, at='2026-10-06T14:02:00Z', at_pc=True))
    blocking = (c, ask(3, SIGHT_AGAIN, at='2026-10-06T14:03:00Z'))
    assert group_asks([later, at_pc, blocking]) == [[blocking, later, at_pc]]
    assert group_asks([later, at_pc]) == [[later, at_pc]]


def test_a_running_chats_ask_is_shown_before_a_closed_ones_older_one_and_a_chats_command_before_the_coordinators():
    a, b = file(SID_A), file(SID_B)
    closed, late = (a, ask(1, SIGHT)), (b, ask(2, SIGHT_AGAIN, later=True))
    assert group_asks([closed, late], running={SID_B}) == [[late, closed]]  # else the running one is a sameAs: told to nobody
    mine, twin = (a, ask(1, 'Push', run='git push')), (b, ask(2, 'Ship', run='git  push'))
    assert group_asks([mine, twin], {SID_A, SID_B}, {SID_A}) == [[twin, mine]]
    assert group_asks([mine, twin], {SID_A}, {SID_A}) == [[mine, twin]]


def test_one_sessions_two_asks_with_one_key_stay_two():
    a, b = file(SID_A), file(SID_B)
    one, two, other = (a, ask(1, SIGHT)), (a, ask(2, SIGHT_AGAIN)), (b, ask(3, SIGHT))
    assert group_asks([one, two, other]) == [[one, other], [two]]


# -- the phone list --------------------------------------------------------------------------------------------------

def test_phone_list_shows_a_group_once_blocking_first_then_when_you_can_then_the_pc(crewed, capsys):
    remote(crewed, 'on')
    say(crewed, SID_A, 100, SIGHT, later=True)
    say(crewed, SID_B, 101, SIGHT_AGAIN, minutes=1)  # blocking: the group blocks
    say(crewed, SID_B, 101, 'Zoom level?', minutes=2, later=True)
    say(crewed, SID_A, 100, 'Playtest the recoil?', minutes=3, at_pc='')
    assert listed(crewed, capsys)[2:] == [
        'Waiting on you: 3 (2 questions, 1 at the PC).', f'ships a2: {SIGHT_STORED} (also guns a1)', 'When you can:',
        'ships a3: Zoom level?', 'At the PC:', 'guns a4: Playtest the recoil?']


def test_grouped_options_identify_each_request_without_a_second_buzz(crewed, capsys):
    remote(crewed, 'on')
    say(crewed, SID_A, 100, 'Which draft?', detail='A or B')
    assert buzzed(crewed, capsys)[0] == '1 new for you:'
    say(crewed, SID_B, 101, 'Which draft?', minutes=1, detail='C or D')
    assert buzzed(crewed, capsys) == []
    assert listed(crewed, capsys)[2:] == [
        'Waiting on you: 1 (1 question, 0 at the PC).', 'Review each request separately.',
        'guns a1: Which draft?', '  A or B', 'ships a2: Which draft?', '  C or D']


def test_matching_options_still_show_once(crewed, capsys):
    remote(crewed, 'on')
    say(crewed, SID_A, 100, 'Which draft?', detail='A or B')
    say(crewed, SID_B, 101, 'Which draft?', minutes=1, detail='A or B')
    assert listed(crewed, capsys)[3:] == ['guns a1: Which draft? (also ships a2)', '  A or B']


@pytest.mark.parametrize('pc_first', [True, False])
def test_mixed_pc_and_later_requests_never_show_the_pc_options(crewed, capsys, pc_first):
    remote(crewed, 'on')
    entries = [(SID_A, 100, dict(at_pc='', detail='PC only')), (SID_B, 101, dict(later=True, detail='A or B'))]
    for minute, (sid, pid, options) in enumerate(entries if pc_first else reversed(entries)):
        say(crewed, sid, pid, 'Which draft?', minutes=minute, **options)
    result = listed(crewed, capsys)
    assert '  PC only' not in result
    assert '  A or B' in result
    assert f'guns a{1 if pc_first else 2} (at the PC)' in result
    assert f'ships a{2 if pc_first else 1} (when you can): Which draft?' in result
    assert all('A or B' not in line and 'PC only' not in line for line in buzzed(crewed, capsys))
    assert buzzed(crewed, capsys) == []


def test_distinct_blocks_do_not_make_one_answer_cover_both_requests(crewed, capsys):
    remote(crewed, 'on')
    for number, (sid, pid) in enumerate(((SID_A, 100), (SID_B, 101)), 1):
        env = {'CLAUDE_CONFIG_DIR': str(crewed), **me(crewed, sid=sid, pid=pid)}
        assert sessions.main(['job', 'new', f'Draft {number}'], env, NOW) == 0
        say(crewed, sid, pid, 'Ready?', minutes=number, job=f'j{number}')
    assert listed(crewed, capsys)[3:] == ['Review each request separately.', 'guns a1: Ready?', 'ships a2: Ready?']


def test_phone_list_has_no_when_you_can_header_without_a_later_ask(crewed, capsys):
    remote(crewed, 'on')
    say(crewed, SID_A, 100, SIGHT)
    assert 'When you can:' not in listed(crewed, capsys)


# -- the buzz --------------------------------------------------------------------------------------------------------

def test_a_later_ask_is_never_buzzed_nor_makes_idle_nor_marks_buzzed(crewed, capsys):
    remote(crewed, 'on')
    say(crewed, SID_A, 100, SIGHT, later=True)
    assert buzzed(crewed, capsys) == []
    assert sessions_remote.read_remote(project(crewed)).buzzed == ()


def test_a_blocking_ask_joining_a_buzzed_later_group_is_said_once(crewed, capsys):
    remote(crewed, 'on')
    say(crewed, SID_A, 100, SIGHT, later=True)
    assert buzzed(crewed, capsys) == []
    say(crewed, SID_B, 101, SIGHT_AGAIN, minutes=1)
    assert buzzed(crewed, capsys) == ['1 new for you:', f'ships: {SIGHT_STORED} (also guns)',
                                      'Idle: every session waits on you.']
    assert buzzed(crewed, capsys) == []


def test_a_group_with_a_member_buzzed_before_is_not_new(crewed, capsys):
    remote(crewed, 'on')
    say(crewed, SID_A, 100, SIGHT)
    assert buzzed(crewed, capsys) == ['1 new for you:', f'guns: {SIGHT}', 'Idle: every session waits on you.']
    say(crewed, SID_B, 101, SIGHT_AGAIN, minutes=1)
    assert buzzed(crewed, capsys) == []
    assert sorted(sessions_remote.read_remote(project(crewed)).buzzed) == sorted([f'{SID_A}#1', f'{SID_B}#2'])


def test_a_mixed_group_is_said_once_with_the_others_named(crewed, capsys):
    remote(crewed, 'on')
    say(crewed, SID_A, 100, SIGHT, later=True)
    say(crewed, SID_B, 101, SIGHT_AGAIN, minutes=1)
    assert buzzed(crewed, capsys) == ['1 new for you:', f'ships: {SIGHT_STORED} (also guns)',
                                      'Idle: every session waits on you.']


# -- the digest ------------------------------------------------------------------------------------------------------

def test_digest_waits_show_a_group_once_and_mark_a_later_one(crewed, capsys):
    say(crewed, SID_A, 100, SIGHT)
    say(crewed, SID_B, 101, SIGHT_AGAIN, minutes=1)
    say(crewed, SID_B, 101, 'Zoom level?', minutes=2, later=True)
    capsys.readouterr()
    assert sessions.run_digest(crewed, me(crewed), NOW + timedelta(minutes=5), None, state_of=alive) == 0
    lines = capsys.readouterr().out.splitlines()
    start = lines.index('## Waits on you') + 1
    end = lines.index('', start)
    assert lines[start:end] == ['Needs you: 2 (2 questions, 0 at the PC).', f'- guns asks: {SIGHT} (also ships a2)', '- ships asks: Zoom level? (when you can)']


# -- the note when an ask is created ----------------------------------------------------------------------------------

def test_an_own_ask_matching_another_sessions_says_it_is_shown_once(crewed, capsys):
    say(crewed, SID_A, 100, SIGHT)
    capsys.readouterr()
    say(crewed, SID_B, 101, SIGHT_AGAIN, minutes=1)
    assert capsys.readouterr().out.rstrip('\n').endswith(' Same as guns a1: shown once.')
    say(crewed, SID_B, 101, 'Zoom level?', minutes=2)
    assert 'Same as' not in capsys.readouterr().out


def test_an_own_command_ask_matching_another_sessions_says_it_is_shown_once(crewed, capsys):
    say(crewed, SID_A, 100, 'Push?', run='git push origin main')
    capsys.readouterr()
    say(crewed, SID_B, 101, 'Ship it?', minutes=1, run='git  push origin main')
    assert capsys.readouterr().out.rstrip('\n').endswith(' Same as guns a1: shown once.')


def test_an_ask_for_another_session_matching_a_third_says_it_is_shown_once(crewed, capsys):
    say(crewed, SID_A, 100, SIGHT)
    capsys.readouterr()
    assert sessions.run_ask(crewed, me(crewed, sid=SID_C, pid=102), NOW, None, SIGHT_AGAIN, None, state_of=alive,
                            for_session='ships') == 0
    assert capsys.readouterr().out.rstrip('\n').endswith(' Same as guns a1: shown once.')
