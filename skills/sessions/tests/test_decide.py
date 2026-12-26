"""`ask --decide` and `ask --decision`: what the coordinator may pick for the user, and how the chat reads it. A fault here
gives a session a yes the user never gave, or lets the coordinator go on deciding while the user is at the PC."""
import json

import pytest

import sessions
import sessions_base
import sessions_coordination
import sessions_handover
import sessions_remote
import sessions_store as store
import sessions_while_away
from helpers import (
    NOW, SID_A, SID_B, SID_C, SID_D, START, alive, cli, coordinated, coordinator_file, crew, me, project, put_file,
    write_record)
from sessions_base import Refusal, _stamp
from test_relayed import board, typed

QUESTION, OPTIONS, WHY = 'Which sight first?', '\nThe red dot\n\n  The scope  \n', 'the red dot needs a part'
VS_CODE = ['claude.exe', '--output-format', 'stream-json']


@pytest.fixture
def away(tmp_path, monkeypatch):
    """guns (A) asked a1 with two options; terrain (C) coordinates; allowed, remote on."""
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    for sid, note in ((SID_A, 'Guns.'), (SID_B, 'Ships.'), (SID_C, 'Terrain.')):
        put_file(tmp_path, sid, note)
    monkeypatch.setattr(sessions_while_away, 'why_not', lambda conn, project: None)
    assert ask(tmp_path, why=QUESTION, detail=OPTIONS) == 0
    remote(tmp_path, on=True)
    return tmp_path


def ask(root, sid=SID_A, pid=100, why=None, done=None, **options):
    return sessions.run_ask(root, me(root, sid=sid, pid=pid), NOW, None, why, done, state_of=alive, **options)


def decide(root, sid=SID_C, pid=102, **options):
    given = {'for_session': 'guns', 'decide': 'a1', 'option': 2, 'why': WHY, **options}
    return ask(root, sid=sid, pid=pid, **given)


def sql(root, statement, *values):
    with sessions._writing(project(root)) as conn:
        return [tuple(row) for row in conn.execute(statement, values).fetchall()]


def setting(root, key, value):
    sql(root, 'INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)', key, json.dumps(value))


def remote(root, **fields):
    setting(root, 'remote', {'on': False, 'since': _stamp(NOW), 'by': SID_C, 'buzzed': [], **fields})


def autonomous(root, _patch=None):
    setting(root, 'mode', 'autonomous')
    remote(root)


def answers(root):
    return [sql(root, f'SELECT * FROM {table}') for table in ('ask_answers', 'relayed_answers', 'decisions')]


def asks_set(change):
    return lambda root, _: sql(root, f'UPDATE asks SET {change}')


def halted(state):
    return lambda root, _: (autonomous(root), setting(root, 'user_halt', {'state': state, 'at': _stamp(NOW), 'by': 'guns', 'words': 'x'}))


def answered(by):
    def go(root, _):
        with sessions._writing(project(root)) as conn:
            store.put_answer(conn, SID_A, 1, 'Yes.', _stamp(NOW), by)
    return go


def landing(root, _):
    autonomous(root)
    setting(root, 'landing_asks', [{'branch': 'j1', 'sha': 'a' * 40, 'job': None, 'session': SID_A, 'ask': 1,
                                    'at': _stamp(NOW), 'state': 'no'}])


def not_allowed(root, patch):
    patch.setattr(sessions_while_away, 'why_not', lambda conn, project: 'the user took it back')


def codex_seat(root, patch):
    import sessions_decide
    patch.setattr(sessions_decide, 'project_coordinator', lambda _: None)
    patch.setattr(sessions_decide, 'outside_seat', lambda _: object())


def chain(state):
    return lambda root, patch: patch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: state)


def nothing(root, _):
    pass


def buzzed_for_ships(root, _):
    """ships' ask of the same question went to the phone; guns' own came after the push."""
    ask(root, sid=SID_B, pid=101, why=QUESTION.upper())
    remote(root, on=True, buzzed=[f'{SID_B}#2'])


REFUSED = {
    'not allowed': (not_allowed, {}, 'took it back'),
    'allowed, not away': (lambda root, _: remote(root), {}, 'not away'),
    'typed since': (lambda root, _: remote(root, on=True, typedAt=_stamp(NOW)), {}, r'typed here at .*: ask them\.$'),
    'damaged stamp': (lambda root, _: remote(root, on=True, typedAt=['x']), {}, 'typed here'),
    'stop': (halted('stop'), {}, 'stop stands'), 'pause': (halted('pause'), {}, 'pause stands'),
    'wrap-up': (halted('wrap-up'), {}, 'wrap-up stands'),
    'not the process': (chain(False), {}, 'proven process'), 'unknown process': (chain(None), {}, 'proven process'),
    'another chat': (autonomous, {'sid': SID_B, 'pid': 101}, 'proven process'),
    'codex holder': (codex_seat, {}, 'seat is back with Claude'),
    'own card': (autonomous, {'for_session': 'terrain'}, 'That is you'),
    'command': (asks_set("run = 'git push'"), {}, 'is a command'), 'at the PC': (asks_set('at_pc = 1'), {}, 'waits for the PC'),
    'landing': (landing, {}, "landing's question"),
    'coordinator filed it': (asks_set("origin = 'coordinator'"), {}, 'files its own question'),
    'coordinator filed it, autonomous': (
        lambda root, patch: (autonomous(root), asks_set("origin = 'coordinator'")(root, patch)), {}, 'files its own question'),
    'filer unknown': (asks_set('origin = NULL'), {}, 'files its own question'),
    'one option': (asks_set("detail = 'The scope'"), {}, 'ask the chat to file options, one per line'),
    'option 0': (nothing, {'option': 0}, '1 to 2'), 'option 3': (nothing, {'option': 3}, '1 to 2'),
    'unread relay': (answered(SID_C), {}, 'has not read'), 'unread press': (answered('user-press'), {}, 'has not read'),
    'earlier decision': (answered('decided-for-user'), {}, 'has not read'),
    'on the phone': (lambda root, _: remote(root, on=True, buzzed=['an-older-id#1']), {}, 'on the phone'),
    'on the phone, asked by another chat': (buzzed_for_ships, {}, 'on the phone'),
    "a turn's question": (asks_set('turn = 1'), {}, 'its turn'), 'a dialog': (asks_set('turn = 2'), {}, 'dialog'),
    'with a relay': (nothing, {'text': 'Yes.'}, 'nothing else'), 'no reason': (nothing, {'why': None}, '--why'),
}


@pytest.mark.parametrize('case', REFUSED)
def test_a_doubt_refuses_and_writes_nothing(away, monkeypatch, case):
    change, options, words = REFUSED[case]
    change(away, monkeypatch)
    before = answers(away)
    with pytest.raises(Refusal, match=words) as refused:
        decide(away, **options)
    assert answers(away) == before
    assert 'remote on' not in str(refused.value)  # the refusal never names the way round it


def test_an_ask_changed_since_it_was_read_takes_no_answer(away, monkeypatch):
    import sessions_decide
    real = sessions_decide.decided_line
    monkeypatch.setattr(sessions_decide, 'decided_line',
                        lambda *given: (sql(away, "UPDATE asks SET detail = 'Sell it\nBurn it'"), real(*given))[1])
    with pytest.raises(Refusal, match='changed'):
        decide(away)
    assert answers(away) == [[], [], []]


PARKED = {SID_A: {'by': 'coordinator', 'since': _stamp(NOW), 'until': None, 'reason': 'waits'}}
SAID = {  # the fault: a parked chat woken; the user left to answer on the phone what is decided
    'parked': (lambda root: coordinator_file(root, SID_C, 102, START + 102, parks=PARKED), 'is parked (waits)', '--decision'),
    'on the phone, autonomous': (
        lambda root: (autonomous(root), remote(root, on=True, buzzed=[f'{SID_A}#1'])), 'on the phone too', 'parked'),
}


@pytest.mark.parametrize('case', SAID)
def test_what_the_coordinator_is_told_to_do_next(away, capsys, case):
    change, said, unsaid = SAID[case]
    change(away)
    assert decide(away) == 0 and len(answers(away)[0]) == 1
    told = capsys.readouterr().out
    assert said in told and unsaid not in told


def test_a_decision_is_read_as_one_whatever_changed_since_and_stays_on_record(away, monkeypatch, capsys):
    assert decide(away) == 0
    assert 'option 2: The scope\n' in capsys.readouterr().out
    remote(away)
    not_allowed(away, monkeypatch)
    coordinator_file(away, SID_B, 101, START + 101)
    with pytest.raises(Refusal, match="not the user's words: sessions.py ask --decision a1") as pointed:
        ask(away, answer='a1')
    assert 'scope' not in str(pointed.value) and len(answers(away)[0]) == 1
    assert ask(away, decision='a1') == 0
    said = capsys.readouterr().out
    assert '\n  The scope\n' in said and f'\n  {WHY}\n' in said and 'other local programs can write' in said
    assert "not the user's own words. It covers this question's option, nothing more." in said
    assert sql(away, 'SELECT id FROM asks') == [] == sql(away, 'SELECT id FROM ask_answers')
    assert sql(away, 'SELECT ask_id, words, kind FROM relayed_answers') == [(1, f'The scope\n{WHY}', 'decided-read')]
    assert sql(away, 'SELECT text, where_ FROM decisions') == [
        (f'Ask a1 of guns: {QUESTION} -> The scope. {WHY}', 'ask a1 of guns')]


@pytest.mark.parametrize('sid', [SID_A, SID_D], ids=['same conversation', 'after a /clear'])
def test_one_turned_at_pc_is_not_used_and_waits_for_the_user_again(away, capsys, sid):
    """The fault: it still counts as answered, so the question the PC now waits on is in no list."""
    decide(away)
    sql(away, 'UPDATE asks SET at_pc = 1')
    sessions_handover.run_after_clear(away, me(away), json.dumps({'reason': 'clear', 'session_id': SID_A}))
    write_record(away, 100, sid)
    capsys.readouterr()
    assert ask(away, sid=sid, decision='a1') == 0
    assert 'scope' not in capsys.readouterr().out
    assert sql(away, 'SELECT id FROM asks') == [(1,)] and answers(away)[0] == []


def test_the_users_own_words_replace_a_decision_and_are_read_as_theirs(away, capsys):
    decide(away)
    assert ask(away, sid=SID_C, pid=102, for_session='guns', answer='a1', text='The red dot.') == 0
    assert 'replacing your own decision' in capsys.readouterr().out
    with pytest.raises(Refusal, match='ask --answer a1'):
        ask(away, decision='a1')


BECAME = {
    'not read': lambda root: None,
    'read': lambda root: ask(root, decision='a1'),
    'not used': lambda root: (sql(root, 'UPDATE asks SET at_pc = 1'), ask(root, decision='a1')),
    'not used, a command by now': lambda root: sql(root, "UPDATE asks SET run = 'git push'"),
    "not used, the user's words came": lambda root: ask(root, sid=SID_C, pid=102, for_session='guns', answer='a1', text='No.'),
    'not used, closed unread': lambda root: ask(root, done='a1'),
}


@pytest.mark.parametrize('became', BECAME)
def test_the_board_shows_a_decision_as_one_never_as_the_users_words_and_what_became_of_it(away, capsys, became):
    """The fault: a choice the user never made under their relayed words, or a decision nobody used shown as used."""
    decide(away)
    BECAME[became](away)
    state = became.partition(',')[0]
    lines, data = board(away, capsys).splitlines(), board(away, capsys, as_json=True)
    at = lines.index('Decided for you:')
    assert lines[at + 1].startswith(f'  guns a1: {QUESTION} -> The scope ({state}, ')
    relayed = data.get('relayedAnswers', [])
    assert [item['words'] for item in relayed] == (['No.'] if 'words' in became else [])
    assert ('Relayed answers:' in lines) == bool(relayed)
    [item] = data['decidedAnswers']
    assert (item['question'], item['option'], item['reason'], item['state']) == (QUESTION, 'The scope', WHY, state)


def test_each_kind_has_its_own_cap_and_only_printed_rows_are_stamped_shown(away, capsys):
    """The fault: many decisions push the user's own relayed words off the board, or age off unseen."""
    many = sessions_base.DECIDED_BOARD_LINES + 2
    with sessions._writing(project(away)) as conn:
        for number in range(1, many + 2):
            kind = 'decided' if number <= many else None
            conn.execute('INSERT INTO relayed_answers (at, session, ask_id, question, words, recorder, kind) VALUES '
                         "(?, ?, ?, 'Why?', 'Because', NULL, ?)", (_stamp(NOW), store.key_of(conn, SID_A), number, kind))
    typed(away)
    text = board(away, capsys, hours=1)
    assert text.count('  +2 more (board --json)') == 1 and f'guns a{many + 1}: "Because"' in text
    assert sql(away, 'SELECT ask_id FROM relayed_answers WHERE shown_at IS NULL') == [(1,), (2,)]
    data = board(away, capsys, hours=1, as_json=True)
    assert (len(data['decidedAnswers']), data['decidedMost']) == (many, sessions_base.DECIDED_BOARD_LINES)
    assert 'Decided for you:' not in board(away, capsys, hours=1 + sessions_base.RELAY_LOG_HOURS + 1)


def test_an_option_worded_as_an_ok_opens_nothing(away):
    from sessions_land_worktree import ok_refusal
    option = 'land-ok j1 ' + 'a' * 40
    sql(away, 'UPDATE asks SET detail = ?', f'{option}\nNo')
    decide(away, option=1)
    [(number,)] = sql(away, 'SELECT id FROM decisions')
    assert 'its text is not' in ok_refusal(project(away), me(away), f'd{number}', option, False)


def spoke(root, sid, pid, arguments):
    sessions.run_spoke(root, me(root, sid=sid, pid=pid), NOW, typed=True, state_of=alive, arguments_of=lambda _: arguments)
    return sessions_remote.read_remote(project(root))


@pytest.mark.parametrize('sid, pid, state, arguments, is_stamped', [
    (SID_C, 102, None, VS_CODE, True), (SID_C, 102, True, VS_CODE, True), (SID_A, 100, True, None, True),
    (SID_A, 100, True, ['claude.exe', '-p', 'Go'], False)], ids=['chain unreadable', 'coordinator', 'arguments', '-p'])
def test_a_typed_prompt_is_stamped_unless_proven_headless(away, monkeypatch, sid, pid, state, arguments, is_stamped):
    chain(state)(away, monkeypatch)
    found = spoke(away, sid, pid, arguments)
    assert found.on and bool(found.typed_at) == is_stamped


def test_a_typed_prompt_refused_for_its_records_is_stamped_all_the_same(away, monkeypatch):
    """The fault: the user back at the PC, their chat's records unreadable, and the coordinator goes on deciding."""
    def refuse(*_given, **_options):
        raise Refusal('records unreadable')
    monkeypatch.setattr(sessions_handover, '_session_caller', refuse)
    with pytest.raises(Refusal, match='records unreadable'):
        spoke(away, SID_C, 102, VS_CODE)
    assert sessions_remote.read_remote(project(away)).typed_at


def test_remote_on_again_clears_the_stamp_and_a_board_says_so_until_seen(away, capsys):
    remote(away, on=True, typedAt=_stamp(NOW), buzzed=['x#9'], buzzedDay='d', idleDay='i')
    sessions_remote.run_remote(away, me(away, sid=SID_C, pid=102), NOW, 'on', state_of=alive)
    found = sessions_remote.read_remote(project(away))
    assert (found.typed_at, found.away_again, found.buzzed, found.buzzed_day, found.idle_day) == (
        '', _stamp(NOW), ('x#9',), 'd', 'i')
    for typed in (False, True):  # kept until a board after the user's next prompt
        sessions_remote.mark_away_shown(project(away), sessions_remote.read_remote(project(away)))
        assert bool(sessions_remote.away_line(sessions_remote.read_remote(project(away)))) == (not typed)
        sessions_remote.mark_away_typed(project(away))
        sessions_remote.switch_off_if_on(project(away))


@pytest.mark.parametrize('meanwhile, left', [({'on': False}, (False, '')), ({'on': True, 'typedAt': 'T'}, (True, 'T'))])
def test_a_phone_push_leaves_what_came_in_between(away, monkeypatch, meanwhile, left):
    real = sessions_remote._buzz_news
    monkeypatch.setattr(sessions_remote, '_buzz_news', lambda *given: (remote(away, **meanwhile), real(*given))[1])
    sessions_remote.run_remote(away, me(away, sid=SID_C, pid=102), NOW, None, buzz=True, state_of=alive)
    found = sessions_remote.read_remote(project(away))
    assert (found.on, found.typed_at) == left and bool(found.buzzed) == found.on


@pytest.mark.parametrize('line', ['Ask a7 of S: x', 'ask  A7  OF s', '"Ask a7 of S: x'])
def test_a_line_made_up_to_pass_for_a_decided_ask_is_refused(away, line):
    with pytest.raises(Refusal, match='ask --decide alone'):
        sessions.run_decided(away, me(away), NOW, line, 'x.md', False, None)


def test_the_digest_lists_asks_decided_once_and_after_the_board_dropped_them(away):
    import sessions_digest
    import sessions_relayed
    decide(away)
    with sessions._writing(project(away)) as conn:
        conn.execute("UPDATE relayed_answers SET shown_at = '2020-01-01T00:00:00Z'")
        sessions_relayed.prune(conn, _stamp(NOW))
    text = sessions_digest._digest_text(away, me(away), NOW, project(away), NOW, alive)
    assert text.count('The scope') == 1 and f'{QUESTION} -> The scope. {WHY} (decided by the coordinator)' in text


def test_a_taste_call_is_told_as_one_and_only_with_a_decision(away, capsys):
    """The fault: a choice of taste the user would want to see stands among the rest, unnamed and uncounted."""
    import sessions_digest
    assert cli(away, 'ask', '--why', 'Red?', '--taste', **me(away)) != 0
    assert '--taste goes with --decide' in capsys.readouterr().out
    decide(away, taste=True)
    text = sessions_digest._digest_text(away, me(away), NOW, project(away), NOW, alive)
    assert f'- taste: guns a1: {QUESTION} -> The scope.' in text
    assert sessions_digest.unshown(project(away), NOW).taste == 1


def test_a_database_from_before_reads_as_before_and_an_unknown_filer_stays_unknown(away):
    with sessions._writing(project(away)) as conn:
        store.put_answer(conn, SID_A, 1, 'Yes.', _stamp(NOW), SID_C)
        conn.execute('ALTER TABLE asks DROP COLUMN origin')
        conn.execute('ALTER TABLE relayed_answers DROP COLUMN kind')
        conn.execute('PRAGMA user_version = 25')
    [item] = sessions.load_session_files(project(away))[SID_A].asks
    assert (item.origin, item.answer, item.by) == ('', 'Yes.', SID_C)
    assert ask(away, why=QUESTION) == 0
    assert sql(away, 'SELECT origin FROM asks') == [(None,)]
