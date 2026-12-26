"""The backup coordinator (sessions_seat_backup): who becomes it, and when it is due. A false yes moves the seat, and with it who may
push, from a coordinator that works, with nobody asked."""
import dataclasses
import json
import os
import stat
import types
from datetime import timedelta

import pytest

import sessions
import sessions_accounts as accounts
import sessions_msg_members as members
import sessions_msg_store as msg_store
import sessions_press
import sessions_role_store as roles
import sessions_seat_backup as backup
import sessions_seat_move as moves
import sessions_seat_silent as silent
import sessions_store as store
from helpers import CODEX_SEAT, CODEX_SEAT_CHAT, model_request, NOW, SID_A, SID_B, SID_C, START, use_home, write_record, write_transcript
from sessions_base import State
from sessions_transcript import TRANSCRIPT_TAIL
from test_coordinator_gate import Fleet
from test_role_codex import THREAD
from test_seat_move import builds, Harbour, seat_read
from test_seat_silent import acted, at, DAY, halted, last_did, shut_out, wrote


@pytest.fixture
def made(tmp_path, monkeypatch, capsys):
    """The project's Claude folder is the one of the home folder, as a look finds it."""
    use_home(monkeypatch, tmp_path / 'home')

    def make(state='bound running', pick=None):
        there = (Fleet if state == 'codex' else Harbour)(tmp_path / 'home' / '.claude', monkeypatch, capsys, state)
        there.write, there.row = types.MethodType(Harbour.write, there), types.MethodType(Harbour.row, there)
        there.rows, there.gone = {sid: there.row(sid) for sid in (SID_A, SID_B, SID_C)}, set()
        there.home = tmp_path / 'home'
        write_transcript(there.root, SID_C, b'{}\n')
        there.write(lambda conn: backup._write_pick(conn, pick_of(conn, there, pick or (SID_A if state == 'codex' else 'codex'))))
        return there
    return make


def pick_of(conn, there, who, **fields):
    tool, chat = ('codex', CODEX_SEAT_CHAT) if who == 'codex' else ('claude', there.rows[who])
    return dataclasses.replace(backup.Pick(backup._main(conn), tool, chat, backup._thread(conn, chat, tool), DAY), **fields)


def closed(there):
    last_did(there, -90)
    shut(there)


def shut(there):
    """Its tab was closed, and its process is gone."""
    (there.root / 'sessions' / '102.json').unlink()
    there.gone.add(102)
    there.write(lambda conn: conn.execute('UPDATE sessions SET pid = 102, proc_start = ? WHERE id = ?', (str(START + 102), int(there.rows[SID_C]))))


def limited(answer=-6, until=61, used=100, state='tracked', **record):
    """terrain at its limit by the reading of NOW, its last answer then; the account in use as full as `used`."""
    def change(there):
        there.write(lambda conn: store.write_usage(conn, SID_C, {'at': DAY, 'fiveHour': {'percentUsed': 100, 'resetsAt': at(until)}}))
        last_did(there, 0, **record)
        write_transcript(there.root, SID_C, json.dumps(model_request(NOW + timedelta(minutes=answer), sid=SID_C)).encode() + b'\n')
        path = there.root / 'sinter' / 'accounts.json'
        accounts.record_reading(path, {'percentUsed': used, 'resetsAt': at(3000)}, None, DAY, None)
        known = accounts.load(path)
        accounts._save(path, dataclasses.replace(known, accounts=tuple(dataclasses.replace(each, state=state) for each in known.accounts)))
    return change


def other_folder(there, sid=SID_C, body=None, number=103):
    """Another account's Claude folder of the same home, with a record of that chat that the caller's folder has not."""
    folder = there.home / '.claude-work'
    (folder / 'sinter').mkdir(parents=True)
    (folder / 'sinter' / 'installed.json').write_text('{}', encoding='utf-8')
    path = write_record(folder, number, sid)
    if body is not None:
        path.write_text(body, encoding='utf-8')


def left_behind(*others, **fields):
    """The record a crash left, `fields` its own; `others`: records of the same chat by processes the listing hides."""
    def change(there):
        write_record(there.root, 102, SID_C, **fields)
        for number in others:
            write_record(there.root, number, SID_C, spare=True)
    return change


def logged(action, count, **detail):
    return lambda there: [there.write(lambda conn: roles.log(conn, (NOW - timedelta(hours=1)).strftime(moves.STAMP), 'coordinator', 1, None, action, detail))
                          for _ in range(count)]


def case(**fields):
    """The settle row as a look before left it."""
    return lambda there: there.write(lambda conn: backup.write_case(conn, dataclasses.replace(
        backup.Case(1, there.rows[SID_C], 'closed', at(-16), at(-4), '', '', at(-16)), **fields)))


def repicked(who, **fields):
    return lambda there: there.write(lambda conn: backup._write_pick(conn, pick_of(conn, there, who, **fields)))


def offered(by):
    return lambda there: there.write(lambda conn: moves.offer(conn, NOW, to=CODEX_SEAT_CHAT, harness='codex', by=by, tip=None, facts={}, text=''))


def answers(minutes):
    """A model's answer of terrain then."""
    return lambda there: write_transcript(there.root, SID_C, json.dumps(model_request(NOW + timedelta(minutes=minutes), sid=SID_C)).encode() + b'\n')


def shown_a_picture(minutes):
    """A model's answer of terrain then, and a tool result behind it that alone is longer than a transcript's end."""
    def change(there):
        rows = (model_request(NOW + timedelta(minutes=minutes), sid=SID_C), {'type': 'user', 'message': {'role': 'user', 'content': [
            {'type': 'tool_result', 'content': 'x' * (TRANSCRIPT_TAIL + 1)}]}})
        path = write_transcript(there.root, SID_C, b''.join(json.dumps(row).encode() + b'\n' for row in rows))
        os.utime(path, ((NOW + timedelta(minutes=minutes)).timestamp(),) * 2)
    return change


def status_line(minutes):
    return lambda there: there.write(lambda conn: conn.execute(
        'INSERT OR REPLACE INTO statuses (session, doing, next, stuck, at) VALUES (?, ?, ?, ?, ?)', (int(there.rows[SID_C]), 'x', '[]', '', at(minutes))))


def quiet(there):
    last_did(there, -40, transcript=-40)


def day_open(there):
    acted(-9)(there)


def day_closed(there):
    there.write(lambda conn: store.write_coordinator(conn, {**store.read_coordinator(conn), 'day': {'id': at(-9), 'closed': DAY, 'atOnce': 3}}, DAY))


def gone_pid(there):
    there.write(lambda conn: conn.execute('UPDATE sessions SET pid = NULL WHERE id = ?', (int(there.rows[SID_C]),)))


def merged_away(there):
    there.write(lambda conn: conn.execute('UPDATE sessions SET has_file = 0 WHERE id = ?', (int(there.rows[SID_A]),)))


WAITS = wrote(SID_A, -9)
CAN, UNKNOWN = backup.CanAnswer(), backup.Unknown()


def due(kind):
    return ('due', kind)


def settling(kind, minutes, must_wake=False):
    return ('settling', kind, at(minutes), must_wake)


def seen(look):
    """What a look says, without the words of when."""
    if isinstance(look, backup.Due):
        return due(look.kind)
    if isinstance(look, backup.Settling):
        return ('settling', look.kind, look.at.strftime('%Y-%m-%dT%H:%M:%SZ'), look.must_wake)
    return look.why if isinstance(look, backup.Unable) else look


CASES = {  # name: (what happened, {minutes from now: what that look says}); each look's row is written, as its caller does
    'works': ((), {0: CAN}),
    'closed': ((closed, WAITS), {0: settling('closed', 15), 14: settling('closed', 15), 15: due('closed'), 29: due('closed')}),
    'closed, nobody waits': ((closed, day_open), {0: CAN, 20: CAN}),
    'closed, nobody looked for long': ((closed, WAITS), {0: settling('closed', 15), 16: settling('closed', 31)}),
    'closed, a look that cannot tell between': ((closed, WAITS, lambda there: setattr(there, 'blind', 7)), {
        0: settling('closed', 15), 7: UNKNOWN, 14: settling('closed', 15), 15: due('closed')}),
    'closed, no process known': ((closed, WAITS, gone_pid), {0: UNKNOWN}),
    'closed, its process may run': ((closed, WAITS, lambda there: there.gone.clear()), {0: UNKNOWN}),
    'closed, open in another Claude folder': ((closed, WAITS, other_folder), {0: CAN}),
    'closed, left in another folder by a crash': ((closed, WAITS, lambda there: other_folder(there, number=102)), {0: settling('closed', 15)}),
    'closed, its record left by a crash': ((closed, WAITS, left_behind()), {0: settling('closed', 15)}),
    'closed, left by a crash, and it runs': ((closed, WAITS, left_behind(103)), {0: UNKNOWN}),
    'closed, left without a start': ((closed, WAITS, left_behind(procStart=None)), {0: UNKNOWN}),
    'closed, left by another machine': ((closed, WAITS, left_behind(pidDomain='elsewhere')), {0: UNKNOWN}),
    'closed, left without its machine': ((closed, WAITS, left_behind(pidDomain=None)), {0: UNKNOWN}),
    'closed, another chat in another folder': ((closed, WAITS, lambda there: other_folder(there, SID_B)), {0: settling('closed', 15)}),
    'closed, another folder unreadable': ((closed, WAITS, lambda there: other_folder(there, body='{')), {0: UNKNOWN}),
    'closed, it ran on a folder of its own': ((closed, WAITS, lambda there: (there.root / 'projects' / 'C--Dev-Acme' / f'{SID_C}.jsonl').unlink()), {
        0: UNKNOWN}),
    'closed, halt': ((halted, WAITS), {0: CAN}),
    'closed, day closed': ((closed, WAITS, acted(-9), day_closed), {0: CAN}),
    'closed, a case before': ((closed, WAITS, case()), {0: due('closed')}),
    'closed, a case of days ago': ((closed, WAITS, case(kind='', first='', last='', held_from=at(-1441))), {0: settling('closed', 15)}),
    'closed, a case of today': ((closed, WAITS, case(kind='', first='', last='', held_from=at(-1440))), {0: settling('closed', 15)}),
    'closed, one case for days': ((closed, WAITS, case(first=at(-3000), held_from=at(-3000))), {0: due('closed')}),
    'closed, the case of another holder': ((closed, WAITS, case(holder='77')), {0: settling('closed', 15)}),
    'closed, the clock was set back': ((closed, WAITS, case(last=at(5))), {0: settling('closed', 15)}),
    'closed, moved twice today': ((closed, WAITS, logged('claim', 2, by='backup')), {0: backup.MOVED_ENOUGH.format(count=2)}),
    'closed, moved by others': ((closed, WAITS, logged('claim', 1, by='backup'), logged('claim', 6, by='press')), {0: settling('closed', 15)}),
    'closed, offered six times': ((closed, WAITS, logged('offer', 6, by='backup')), {0: backup.OFFERED_ENOUGH.format(count=6)}),
    'closed, an offer of the user is open': ((closed, WAITS, offered('press')), {0: backup.OTHER_OFFER}),
    'closed, its own offer is open': ((closed, WAITS, case(), offered('backup'), logged('offer', 6, by='backup')), {0: due('closed')}),
    'closed, the backup was shut out': ((closed, WAITS, shut_out('revoked', '1')), {0: backup.HAS_ENDED}),
    'closed, another thread': ((closed, WAITS, repicked('codex', thread='e' * 64)), {0: backup.OTHER_CHAT}),
    'closed, the backup is closed too': ((closed, WAITS, repicked(SID_B), lambda there: (there.root / 'sessions' / '101.json').unlink()), {
        0: backup.IS_SHUT}),
    'closed, the backup builds': ((closed, WAITS, lambda there: there.write(lambda conn: builds(conn, 'builder', CODEX_SEAT_CHAT, 'b0000000-codex'))), {
        0: moves.HOLDS_ROLE.format(role='builder')}),
    'closed, the backup was merged away': ((closed, wrote(SID_B, -9), repicked(SID_A), merged_away), {0: backup.HAS_ENDED}),
    'it is the holder': ((closed, WAITS, repicked(SID_C)), {0: backup.IT_HOLDS}),
    'limit, a day is open': ((limited(), day_open), {0: due('limit'), 1: due('limit'), 2: CAN}),
    'limit, a chat waits': ((limited(), WAITS), {0: due('limit')}),
    'limit, neither': ((limited(),), {0: CAN}),
    'limit, it ends within the hour': ((limited(until=59), day_open), {0: CAN}),
    'limit, it answered a moment ago': ((limited(answer=-4), day_open), {0: settling('limit', 1), 1: due('limit')}),
    'limit, no reading was saved after its last answer': ((limited(answer=2, until=120), day_open), {22: CAN, 33: due('limit')}),
    'limit, closed, nobody waits': ((limited(), shut, day_open), {0: due('limit')}),
    'limit, closed, it answered a moment ago': ((limited(answer=-4), shut, day_open), {0: settling('limit', 1)}),
    'limit, closed, it ends within the hour': ((limited(until=59), shut, day_open), {0: CAN}),
    'limit, closed, its process may run': ((limited(), shut, day_open, lambda there: there.gone.clear()), {0: UNKNOWN}),
    'limit, it answered since': ((limited(answer=1, until=90), day_open), {7: CAN}),
    'limit, it is at work': ((limited(status='busy'), day_open), {0: CAN}),
    'limit, its agents run': ((limited(), day_open, lambda there: there.write(lambda conn: store.write_agents(conn, SID_C, 1, at(1)))), {0: CAN}),
    'limit, the account is not known': ((limited(state='seen'), day_open), {0: CAN}),
    'limit, another account in use': ((limited(used=20), day_open), {0: CAN}),
    'limit, the accounts cannot be read': ((limited(), day_open, lambda there: (there.root / 'sinter' / 'accounts.json').write_text('{')), {0: UNKNOWN}),
    'limit, the backup at the same': ((limited(), day_open, repicked(SID_A)), {0: backup.TOOL_FULL.format(tool='Claude')}),
    'silent': ((quiet, WAITS), {0: settling('silent', 4, True), 3: settling('silent', 4), 4: due('silent'), 14: due('silent')}),
    'silent, its last answer behind a picture': ((quiet, shown_a_picture(-40), WAITS), {0: settling('silent', 4, True), 4: due('silent')}),
    'quiet for a moment, its last answer behind a picture': ((quiet, shown_a_picture(-29), WAITS), {0: CAN, 1: settling('silent', 5, True)}),
    'silent, it answered the wake and was shown a picture': ((WAITS, case(kind='silent', woken=at(-5), sign=at(-40)),
                                                             lambda there: last_did(there, -40), shown_a_picture(-3)), {0: CAN}),
    'limit, its last answer behind a picture': ((limited(), day_open, shown_a_picture(-6)), {0: due('limit')}),
    'limit, it goes on with paid use behind a picture': ((limited(answer=1, until=120), day_open, shown_a_picture(1)), {7: CAN, 30: CAN}),
    'silent, asleep after the wake': ((quiet, WAITS), {0: settling('silent', 4, True), 6: settling('silent', 10), 10: due('silent')}),
    'silent, its limit is over in 14 minutes': ((limited(until=14), quiet, WAITS), {0: CAN}),
    'silent, its limit is over in 40 minutes': ((limited(until=40), quiet, WAITS), {0: CAN}),
    'silent, woken shortly before its limit is over': ((limited(until=14), quiet, WAITS, case(kind='silent', woken=at(-5), sign=at(-40))), {0: CAN}),
    'silent, at a limit, and the user switched accounts': ((limited(until=40, used=20), quiet, WAITS), {0: settling('silent', 4, True)}),
    'silent, nobody waits': ((quiet, day_open), {0: CAN}),
    'silent, the wake is written down': ((quiet, WAITS, case(kind='silent', woken=at(-5), sign=at(-40)), lambda there: last_did(there, -5, transcript=-5)), {
        0: due('silent')}),
    'silent, it answered the wake': ((WAITS, case(kind='silent', woken=at(-5), sign=at(-40)), lambda there: last_did(there, -5), answers(-3)), {0: CAN}),
    'silent, a wake that never was': ((WAITS, case(kind='silent', woken=at(-5), sign=at(-40)), lambda there: last_did(there, -9), answers(-20)), {0: CAN}),
    'silent, it asks the user': ((WAITS, case(kind='silent', woken=at(-5), sign=at(-40)), lambda there: last_did(there, -5, transcript=-5, status='waiting')), {
        0: CAN}),
    'silent, the wake of the case before left its trace': ((lambda there: last_did(there, -31, transcript=-31), WAITS, case(
        kind='', first='', last='', woken=at(-31), sign=at(-70))), {0: settling('silent', 4, True), 4: due('silent')}),
    'silent, a moment after the wake of the case before': ((lambda there: last_did(there, -5, transcript=-5), WAITS, case(
        kind='', first='', last='', woken=at(-5), sign=at(-40))), {0: settling('silent', 4, True), 3: settling('silent', 4), 4: due('silent')}),
    'silent, nobody looked for long after the wake': ((lambda there: last_did(there, -21, transcript=-21), WAITS, case(
        kind='silent', first=at(-21), last=at(-20), woken=at(-21), sign=at(-50))), {0: settling('silent', 4, True), 4: due('silent')}),
    'silent, a moment after the last wake of the day': ((lambda there: last_did(there, -5, transcript=-5), WAITS, case(
        kind='', first='', last='', woken=at(-5), sign=at(-40)), logged(backup.WAKE_LOGGED, 6, by='backup')), {0: backup.WOKEN_ENOUGH.format(count=6)}),
    'silent, a message long after the wake of the case before': ((lambda there: last_did(there, -31, transcript=-31), WAITS, case(
        kind='', first='', last='', woken=at(-50), sign=at(-70))), {0: settling('silent', 4, True)}),
    'silent, it acted after the wake of the case before': ((lambda there: last_did(there, -31, transcript=-31), WAITS, status_line(-40), case(
        kind='', first='', last='', woken=at(-45), sign=at(-70))), {0: settling('silent', 4, True)}),
    'silent, woken often': ((quiet, WAITS, logged(backup.WAKE_LOGGED, 6, by='backup')), {0: backup.WOKEN_ENOUGH.format(count=6)}),
}
ROWS = {  # name: what each look's row holds
    'closed, a case of days ago': {'held_from': at(0)}, 'closed, a case of today': {'held_from': at(-1440)},
    'closed, one case for days': {'held_from': at(-3000)},
    'silent, it answered the wake': {'kind': '', 'woken': '', 'sign': ''},
    'silent, the wake of the case before left its trace': {'sign': at(-70)},
    'silent, a moment after the wake of the case before': {'sign': at(-40)},
    'silent, a message long after the wake of the case before': {'sign': at(-31)},
    'silent, it acted after the wake of the case before': {'sign': at(-31)},
    'silent, it asks the user': {'kind': '', 'woken': at(-5), 'sign': at(-40)},
}


@pytest.mark.parametrize('name', CASES)
def test_when_the_backup_is_due(made, name):
    """Faults: the seat leaves a coordinator that works, that another folder shows open, or on the store's word alone; it moves
    for nobody; a look that can tell nothing resets the count; a wake that was answered goes on explaining what comes later; a wake that
    nobody answered passes for the coordinator's last sign, or keeps the
    next case away while the user is told that the coordinator is silent; a case takes the wake before for its own."""
    steps, looks = CASES[name]
    there = made()
    for step in steps:
        step(there)
    for minutes, expected in looks.items():
        is_blind = getattr(there, 'blind', None) == minutes

        def state_of(pid, start):
            return State.UNVERIFIED if is_blind else State.GONE if pid in there.gone else State.RUNNING  # noqa: B023
        with sessions._reading(there.folder) as conn:
            look, row = backup.due(conn, there.folder, {}, NOW + timedelta(minutes=minutes), there.home, state_of)
        assert seen(look) == expected, minutes
        if name in ROWS:
            assert {field: getattr(row, field) for field in ROWS[name]} == ROWS[name], minutes
        if row is not None:
            assert not isinstance(look, backup.Unknown)
            there.write(lambda conn: backup.write_case(conn, row))  # noqa: B023


def test_a_codex_holder_is_due_for_silence_alone(made):
    """Faults: a coordinator that was shut out is replaced by the chat that did it; one outside Claude never is."""
    there = made('codex')
    look = lambda minutes: there.write(lambda conn: backup.due(  # noqa: E731
        conn, there.folder, {}, NOW + timedelta(minutes=minutes), there.home, lambda pid, start: State.RUNNING))
    wrote(SID_B, -9)(there)
    there.write(lambda conn: conn.execute('DELETE FROM role_log'))
    there.write(lambda conn: msg_store.log(conn, at(-31), CODEX_SEAT_CHAT, 'collect', {'ids': [1]}))
    found, row = look(0)
    assert seen(found) == settling('silent', 4, True) and row.sign == at(-31)
    there.write(lambda conn: backup.write_case(conn, row))
    assert seen(look(4)[0]) == due('silent')
    there.write(lambda conn: msg_store.log(conn, at(2), CODEX_SEAT_CHAT, 'collect', {'ids': [2]}))
    assert look(4)[0] == CAN and look(4)[1].kind == '' and look(4)[1].held_from == at(0)
    shut_out('revoked', '1')(there)
    assert look(40)[0] == backup.Unable(backup.SEAT_LEFT)


def test_who_is_picked_and_how_it_shows(made, monkeypatch):
    """Faults: a line of a chat picks who may push next; an old list's press counts; the holder, a chat that was shut out or
    one that builds is picked; a damaged file names a backup; a fault in it loses the other offers."""
    there = made()
    monkeypatch.setattr(sessions_press, 'PLATFORM', 'win32')
    guns, ship, terrain = (there.rows[sid] for sid in (SID_A, SID_B, SID_C))
    said, proven = [], []
    pick = lambda chat, key=None: there.run({'CLAUDE_CONFIG_DIR': str(there.root)}, 'role', 'backup', '--pick', chat, '--pressed',  # noqa: E731
                                            key or seat_read(there)['backup']['key'])
    lines = lambda chat='guns': [line for line in there.argv(chat, 'board').split('\n') if line.startswith('Backup')]  # noqa: E731
    file = lambda: there.write(lambda conn: backup._file(backup._main(conn)))  # noqa: E731
    mark = there.folder / sessions.DATABASE.parent / moves.MARK_FILE
    there.write(lambda conn: backup._write_pick(conn, None))
    assert lines() == [backup.LINE_NONE]
    refused = pick(CODEX_SEAT_CHAT)  # no press at all: this very test's process
    assert refused.startswith(f'exit {backup.UNPROVEN_EXIT}\n') and not file().exists() and not mark.exists()
    monkeypatch.setattr(sessions_press, 'why_not_pressed', lambda env, line: proven.append(line))
    assert backup.FORM in there.run({}, 'role', 'backup', '--pick', guns) and backup.FORM in there.run({}, 'role', 'backup', '--pressed', 'x')
    listed = seat_read(there)['backup']
    assert set(listed) == {'key', 'now', 'choices', 'last', 'back'} and listed['now'] is listed['last'] is listed['back'] is None
    assert [(each['to'], each['tool'], each['letIn']) for each in listed['choices']] == [
        (CODEX_SEAT_CHAT, 'codex', 'code'), (ship, 'claude', None), (guns, 'claude', None)]
    assert [each['state'] for each in listed['choices']] == ['never seen', 'open', 'open']
    key = listed['key']
    assert backup.NOT_LISTED in pick(terrain, key) and not file().exists()
    said = pick(CODEX_SEAT_CHAT, key)
    assert said.startswith('exit 0\n') and 'nobody does these' in said and proven[-1] == f'backup {key} {CODEX_SEAT_CHAT}'
    assert json.loads(file().read_text(encoding='utf-8'))['thread'] == members._sha(THREAD) and mark.exists()
    assert backup.LOOK_AGAIN in pick(guns, key)
    assert lines() == [f'Backup: {CODEX_SEAT_CHAT} (Planner, Codex), never seen.'] == there.argv('ships', 'role', 'backup').split('\n')[1:]
    assert lines()[0] in there.argv('ships') and seat_read(there)['backup']['now']['why'] is None
    assert backup.SAME_ACCOUNT in pick(guns) and lines()[0].endswith('Claude Code), open.')
    (there.root / 'sessions' / '100.json').unlink()
    assert backup.IS_SHUT in lines('ships')[0]
    pick(CODEX_SEAT_CHAT)
    shut_out('revoked', '1')(there)
    assert backup.HAS_ENDED in lines('ships')[0] and CODEX_SEAT_CHAT not in [each['to'] for each in seat_read(there)['backup']['choices']]
    whole = json.loads(file().read_text(encoding='utf-8'))
    for body in ('{', json.dumps({**whole, 'project': str(there.root)}), json.dumps({**whole, 'more': 'x'}), json.dumps({**whole, 'chat': 5})):
        file().write_text(body, encoding='utf-8')
        assert lines('ships') == [backup.LINE_UNREADABLE] and seat_read(there)['backup']['error'] == backup.LINE_UNREADABLE
    file().write_text(json.dumps(whole), encoding='utf-8')
    with monkeypatch.context() as patched:
        patched.setattr(backup, 'is_link', lambda found: stat.S_ISREG(found.st_mode))  # not every Windows user may make a link
        assert lines('ships') == [backup.LINE_UNREADABLE]
    silent.note_try(there.folder, NOW)
    assert backup.PICKED_NONE in pick(backup.NONE) and not file().exists() and not mark.exists() and silent.last_try(there.folder) is None
    monkeypatch.setattr(backup, '_choices', lambda *_: 1 / 0)
    broken = seat_read(there)
    assert broken['backup']['error'] and broken['seatPress']['key']
