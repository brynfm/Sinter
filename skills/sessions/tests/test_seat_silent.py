"""When Sinter says that the coordinator cannot answer, and who waits for it (sessions_seat_silent). A false yes puts a needless
question before the user; a false no leaves the chats waiting with nobody told."""
import dataclasses
import json
import os
import types
from datetime import timedelta

import pytest

import sessions
import sessions_accounts as accounts
import sessions_directory
import sessions_halt
import sessions_msg_store as msg_store
import sessions_role_store as roles
import sessions_seat_move as moves
import sessions_seat_silent as silent
import sessions_store as store
from helpers import (CODEX_SEAT, CODEX_SEAT_CHAT, model_request, move_seat, NOW, put_file, SID_A, SID_B, SID_C, SID_D, use_home,
                     write_record, write_transcript)
from sessions_base import AGREEMENT, STAMP_FORMAT
from sessions_transcript import TRANSCRIPT_TAIL
from test_coordinator_gate import Fleet
from test_seat_move import Harbour, seat_read

DAY = NOW.strftime(STAMP_FORMAT)
IDLE = {'doing': '', 'next': [], 'stuck': ''}


def at(minutes):
    return (NOW + timedelta(minutes=minutes)).strftime(STAMP_FORMAT)


def clock(minutes):
    return moves.clock(at(minutes))


def last_did(there, minutes, transcript=-90, **fields):
    """terrain's record and transcript, as last written then, a model's answer of 90 minutes ago in it; the fixtures' own stand in
    the future."""
    write_record(there.root, 102, SID_C, statusUpdatedAt=int((NOW + timedelta(minutes=minutes)).timestamp() * 1000), **fields)
    when = (NOW + timedelta(minutes=transcript)).timestamp()
    answer = json.dumps(model_request(NOW - timedelta(minutes=90), sid=SID_C)).encode() + b'\n'
    os.utime(write_transcript(there.root, SID_C, answer), (when, when))


def close(there):
    (there.root / 'sessions' / '102.json').unlink()


def paced(there, **day):
    close(there)
    record = there.write(store.read_coordinator)
    there.write(lambda conn: store.write_coordinator(conn, {**record, 'day': {'id': DAY, 'closed': None, 'atOnce': 3, **day}}, DAY))


def halted(there):
    close(there)
    there.write(lambda conn: store.set_setting(conn, sessions_halt.SETTING, {
        'state': 'pause', 'at': DAY, 'by': 'guns', 'relayed': False, 'words': 'Pause.'}))


def at_limit(there, in_use=None):
    """terrain's own reading is full until an hour from now. `in_use`: how full the newest reading of any account is."""
    there.write(lambda conn: store.write_usage(conn, SID_C, {'at': DAY, 'fiveHour': {'percentUsed': 100, 'resetsAt': at(60)}}))
    if in_use is not None:
        path = accounts.accounts_path()
        accounts.record_reading(path, {'percentUsed': in_use, 'resetsAt': at(3000)}, None, DAY, None)
        known = accounts.load(path)
        accounts._save(path, dataclasses.replace(known, accounts=tuple(
            dataclasses.replace(each, state='tracked') for each in known.accounts)))


def answered(minutes, more=b'', **row):
    """At its limit by the reading of NOW; terrain's transcript, written then, ends in a model request that began then."""
    def change(there):
        at_limit(there)
        last_did(there, 0)
        when = NOW + timedelta(minutes=minutes)
        path = write_transcript(there.root, SID_C, json.dumps(model_request(when, sid=SID_C, **row)).encode() + b'\n' + more)
        os.utime(path, (when.timestamp(), when.timestamp()))
    return change


def agent_runs(there):
    last_did(there, 0)
    there.write(lambda conn: store.write_agents(conn, SID_C, 1, at(1)))


def shut_out(state, by):
    return lambda there: there.write(lambda conn: msg_store.set_state(conn, CODEX_SEAT_CHAT, state, DAY, by))


def moved(holder, kept_for=None):
    def change(there):
        if kept_for is not None:
            there.write(lambda conn: moves._add(conn, CODEX_SEAT, None, 'codex', 'Planner', DAY, chat=CODEX_SEAT_CHAT))
        there.write(lambda conn: move_seat(conn, holder, kept_for or None))
    return change


def collected(there):
    """The Codex holder collected a message half an hour ago; since then others rang it, and the user pressed for another chat."""
    there.write(lambda conn: msg_store.log(conn, at(-30), CODEX_SEAT_CHAT, 'collect', {'ids': [1]}))
    there.write(lambda conn: msg_store.log(conn, at(-5), CODEX_SEAT_CHAT, 'ring', {'id': 2}))
    there.write(lambda conn: roles.log(conn, at(-5), 'coordinator', 1, CODEX_SEAT, 'offer', {'press': 'asked'}))


CASES = {  # name: (the store's state, what happened, {minutes from now: (kind, words, episode)})
    'it works': ('bound running', lambda there: None, {0: None}),
    'no sign': ('bound running', lambda there: last_did(there, 0),
                {29: None, 30: ('silent', f'no sign since {clock(0)}', at(0)), 31: ('silent', f'no sign since {clock(0)}', at(0))}),
    'its transcript alone': ('bound running', lambda there: last_did(there, 0, transcript=10), {39: None, 40: (
        'silent', f'no sign since {clock(10)}', at(10))}),
    'its status line alone': ('bound running', lambda there: (last_did(there, 0), put_file(
        there.root, SID_C, 'Paces.', status={**IDLE, 'doing': 'Paces', 'at': at(10)})), {39: None, 40: ('silent', f'no sign since {clock(10)}', at(10))}),
    'no sign, an agent of it runs': ('bound running', agent_runs, {60: None}),
    'waits for the user': ('bound running', lambda there: last_did(there, 0, status='waiting'), {60: None}),
    'closed': ('bound running', close, {0: ('closed', 'its chat is closed', None)}),
    'closed, by the record alone': ('unbound running', close, {0: ('closed', 'its chat is closed', None)}),
    'closed, day open': ('bound running', paced, {0: ('closed', 'its chat is closed', None)}),
    'closed, day closed': ('bound running', lambda there: paced(there, closed=DAY), {0: None}),
    'closed, day paused': ('bound running', lambda there: paced(there, pausedUntil=at(10)),
                           {9: None, 10: ('closed', 'its chat is closed', None)}),
    'closed, halt': ('bound running', halted, {0: None}),
    'no coordinator section': ('bound running', lambda there: (close(there), (there.folder / AGREEMENT).write_text('# None\n')),
                               {0: None}),
    'limit': ('bound running', at_limit, {44: ('limit', f'at its limit until {clock(60)}', at(60)), 45: None, 46: None}),
    'limit, the account in use too': ('bound running', lambda there: at_limit(there, 100),
                                      {44: ('limit', f'at its limit until {clock(60)}', at(60))}),
    'limit, another account in use': ('bound running', lambda there: at_limit(there, 20), {0: None, 44: None}),
    'limit, it answered since': ('bound running', answered(10), {
        10: None, 39: None, 40: ('limit', f'at its limit until {clock(60)}', at(60))}),
    'limit, it answered before alone': ('bound running', answered(-5), {0: ('limit', f'at its limit until {clock(60)}', at(60))}),
    'limit, only refused since': ('bound running', answered(10, isApiErrorMessage=True), {
        10: ('limit', f'at its limit until {clock(60)}', at(60))}),
    'limit, its last answer out of sight': ('bound running', answered(10, b'x' * TRANSCRIPT_TAIL), {10: None}),
    'never held': ('no coordinator', lambda there: None, {0: None}),
    'nobody': ('bound running', moved(None), {0: ('empty', 'nobody holds it', None)}),
    'kept': ('bound running', moved(None, CODEX_SEAT),
             {0: ('empty', f'it is kept for {CODEX_SEAT_CHAT} (Codex) by an older Sinter', None)}),
    'a record without a row': ('unbound running', lambda there: there.write(lambda conn: conn.execute(
        'UPDATE coordinator SET data = ?', (json.dumps({'holder': SID_D}),))),
                               {0: ('empty', 'nobody holds it', None)}),
    'codex, never a sign': ('codex', lambda there: there.write(lambda conn: conn.execute('DELETE FROM role_log')), {60: None}),
    'codex, no sign': ('codex', collected, {-1: None, 0: ('silent', f'no sign since {clock(-30)}', at(-30))}),
    'codex, left': ('codex', shut_out('left', CODEX_SEAT_CHAT), {0: ('left', 'its chat has left', None)}),
    'codex, its member left': ('codex', lambda there: there.write(
        lambda conn: roles.set_left(conn, 'coordinator', CODEX_SEAT, DAY)), {0: ('left', 'its chat has left', None)}),
    'codex, shut out by a chat': ('codex', shut_out('revoked', '1'), {0: ('left', 'chat 1 shut it out', None, '1')}),
    'codex, shut out by the user': ('codex', shut_out('revoked', 'user'), {0: ('left', 'the user shut it out', None, 'user')}),
    'codex, shut out by nobody known': ('codex', shut_out('revoked', 'expired'), {0: ('left', 'it was shut out', None)}),
}


def records_of(there):
    return sessions_directory.find_caller(there.root, {'CLAUDE_CONFIG_DIR': str(there.root)}, need_records=False).every_record


@pytest.fixture
def made(tmp_path, monkeypatch, capsys):
    use_home(monkeypatch, tmp_path / 'home')

    def make(state):
        there = (Fleet if state == 'codex' else Harbour)(tmp_path / 'store', monkeypatch, capsys, state)
        there.write = types.MethodType(Harbour.write, there)
        return there
    return make


@pytest.mark.parametrize('case', CASES)
def test_when_the_coordinator_cannot_answer(made, case):
    state, happened, answers = CASES[case]
    there = made(state)
    happened(there)
    for minutes, expected in answers.items():
        with sessions._reading(there.folder) as conn:
            found = silent.cannot_answer(conn, there.root, there.folder, records_of(there), {}, NOW + timedelta(minutes=minutes))
        assert found == (silent.Silent(*expected) if expected is not None else None), minutes


def wrote(sender, minutes, to=None, is_quiet=False):
    """A message of that chat to the role, or to chat `to`."""
    def change(there):
        def write(conn):
            number = msg_store.insert_message(conn, msg_store.Message(
                0, there.rows.get(sender, sender), 'claude' if sender in there.rows else 'codex', there.rows[to] if to else None, None if to else 'coordinator', 'note', None, 'x',
                'h', at(minutes), None, None, None))
            if is_quiet:
                silent.unread.mark_quiet(conn, at(minutes), there.rows[sender], number)
        there.write(write)
    return change


def stuck(sid, minutes, on=SID_C):
    return lambda there: put_file(there.root, sid, 'x', status={**IDLE, 'stuck': 'the plan', 'stuckOn': on, 'at': at(minutes)})


def stopped(sid, minutes):
    return lambda there: there.write(lambda conn: silent.note_stop(
        conn, int(there.rows[sid]), True, records_of(there), NOW + timedelta(minutes=minutes)))


def acted(minutes, **data):
    """The coordinator opened the day then, or gave SID_A places."""
    def change(there):
        def write(conn):
            grants = {SID_A: {'name': 'guns', 'count': 1, 'tasks': 'x', 'granted': at(minutes)}}
            day = {'id': at(minutes), 'closed': None, 'atOnce': 3}
            record = {**store.read_coordinator(conn), **({'grants': grants} if data.get('places') else {'day': day})}
            store.write_coordinator(conn, record, DAY)
        there.write(write)
    return change


def gone(there):
    (there.root / 'sessions' / '100.json').unlink()


@pytest.mark.parametrize('steps, count, since', [
    ((), 0, None),
    ((wrote(SID_A, -9),), 1, -9), ((wrote(SID_A, -9, to=SID_C),), 1, -9), ((wrote(SID_A, -9, to=SID_B),), 0, None),
    ((wrote(SID_A, -9, is_quiet=True),), 0, None), ((wrote(SID_C, -9),), 0, None),
    ((stuck(SID_A, -9),), 1, -9), ((stuck(SID_A, -9, on=SID_B),), 0, None), ((stuck(SID_A, -9, on='user'),), 0, None),
    ((stuck(SID_A, -9, on='role-coordinator'),), 1, -9),
    ((moved(CODEX_SEAT, ''), stuck(SID_A, -9, on=CODEX_SEAT_CHAT)), 1, -9),
    ((stopped(SID_A, -9),), 1, -9), ((stopped(SID_A, -9), stopped(SID_A, -3)), 1, -9),
    ((stopped(SID_A, -62), stopped(SID_A, -3)), 1, -62), ((stopped(SID_A, -63), stopped(SID_A, -3)), 1, -3),
    ((stopped(SID_A, -9), acted(-5)), 0, None), ((stopped(SID_A, -9), acted(-5, places=1)), 0, None),
    ((stopped(SID_B, -9), acted(-5, places=1)), 1, -9), ((acted(-9), acted(-9, places=1), stopped(SID_A, -5)), 1, -5),
    ((stopped(SID_A, -9), acted(-5), stopped(SID_A, -3)), 1, -3),
    ((stopped(SID_A, -9), acted(-5, places=1), stopped(SID_A, -3)), 1, -3),
    ((stuck(SID_A, -9), stopped(SID_A, -9), gone), 0, None),
    ((wrote(SID_A, -9), gone), 0, None), ((wrote(SID_A, -9), wrote(SID_B, -3), gone), 1, -3),
    ((wrote(CODEX_SEAT_CHAT, -9),), 1, -9),
    ((wrote(CODEX_SEAT_CHAT, -9), shut_out('left', CODEX_SEAT_CHAT)), 0, None),
    ((stopped(SID_A, -239),), 1, -239), ((stopped(SID_A, -241),), 0, None),
    ((wrote(SID_A, -9), stuck(SID_A, -7), stopped(SID_A, -12)), 1, -12),
    ((wrote(SID_A, -9), stopped(SID_B, -12), stuck(SID_B, -4)), 2, -12)])
def test_who_waits(made, steps, count, since):
    """Faults: a chat counted for each way it waits; a quiet message, a chat that is closed or has left, this morning's stop or
    the holder's own word taken for a wait;
    a chat that asks go again and again never waits, or one whose stop the coordinator lifted still does."""
    there = made('bound running')
    there.rows = {sid: there.row(sid) for sid in (SID_A, SID_B, SID_C)}
    for step in steps:
        step(there)
    with sessions._reading(there.folder) as conn:
        seat = silent.held_seat(conn).seat
        assert silent.waits(conn, seat, records_of(there), NOW) == (count, at(since) if since is not None else None)


def test_a_stopped_go_the_question_and_the_next_go(made, monkeypatch):
    """Faults: a chat go stopped is never counted, or still is after its next go; the user is asked at once, or for a quiet
    coordinator nobody needed until now; a stamp that cannot be written changes go's answer."""
    there = made('bound running')
    row = there.row(SID_A)
    waiting = lambda: there.write(lambda conn: store.get_setting(conn, silent.WAITS_KEY)) or {}  # noqa: E731
    since = lambda minutes: there.write(lambda conn: store.set_setting(conn, silent.WAITS_KEY, {row: at(minutes)}))  # noqa: E731
    asked = lambda: seat_read(there)['seatPress']['silent']  # noqa: E731
    go = ('go', '--task', 'Fit the mast')
    last_did(there, -40)
    said = there.argv('guns', *go)
    assert 'no day is open' in said and 'cannot answer' not in said and waiting() == {row: at(0)}
    since(-29)
    assert asked() is None and 'cannot answer' not in there.argv('guns', 'board')
    since(-30)
    assert ' Tell the user so in one line.' in there.argv('guns', *go) and waiting() == {row: at(-30)}
    assert asked() == {'kind': 'silent', 'words': f'no sign since {clock(-40)}', 'episode': at(-40), 'waiting': 1,
                       'since': at(-30), 'reopen': None, 'by': None, 'backupAt': None, 'why': None}
    assert 'cannot answer' not in there.argv('terrain', 'board')  # it reads its own page: it answers
    close(there)
    since(0)
    said = there.argv('guns', *go)
    why = f'The coordinator cannot answer: its chat is closed.{silent.WAY}'
    assert 0 < why.index('in VS Code') < why.index('role claim coordinator --takeover --to <chat, new-codex or new-claude>')
    assert said.split('\n')[-1] == why and said.startswith(f'exit {sessions.STOP}')
    assert why in there.argv('guns', 'board').split('\n') and asked() is None
    for minutes, is_asked in ((-4, False), (-5, True)):
        since(minutes)
        assert (asked() is not None) == is_asked
    assert asked()['reopen'] == SID_C and asked()['kind'] == 'closed'
    with monkeypatch.context() as patched:
        patched.setattr(silent, 'note_stop', lambda *_: 1 / 0)
        assert there.argv('guns', *go) == said
    last_did(there, 0)
    there.argv('terrain', 'day', 'open', '--unlimited')
    there.argv('terrain', 'park', 'guns', '--reason', 'waits for wood')
    assert 'parked since' in there.argv('guns', *go) and waiting() == {}
    there.argv('terrain', 'park', 'guns', '--off')
    assert 'waits for the coordinator' in there.argv('guns', *go) and list(waiting()) == [row]
    there.argv('terrain', 'grant', 'guns', '--count', '1', '--tasks', 'Fit the mast')
    assert there.argv('guns', *go).startswith('exit 0\nGo') and waiting() == {}
    moved(CODEX_SEAT)(there)
    shut_out('revoked', '1')(there)
    there.rows = {SID_A: row}
    wrote(SID_A, -5)(there)
    assert asked()['by'] == '1' and 'The coordinator cannot answer: chat 1 shut it out.' in there.argv('guns', 'board')
