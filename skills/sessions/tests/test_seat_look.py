"""The backup coordinator takes over by itself (sessions_seat_look): the look, its offer, the claim. A fault moves the seat, and with
it who may push, away from a coordinator that answers, or over the user's own press."""
import dataclasses
import json
import os
import types
from datetime import timedelta

import pytest

import outside_hook_high_water
import outside_hook_process
import sessions
import sessions_accounts as accounts
import sessions_halt
import sessions_msg_members as members
import sessions_msg_ring as ring
import sessions_msg_ring_due as ring_due
import sessions_msg_store as msg_store
import sessions_role_private as private
import sessions_role_store as roles
import sessions_seat_backup as backup
import sessions_seat_look as looks
import sessions_seat_move as moves
import sessions_seat_move_lines as lines
import sessions_seat_press as seat_press
import sessions_seat_silent as silent
import sessions_seat_tool as tool
import sessions_store as store
import sessions_transcript
from helpers import CODEX_SEAT, CODEX_SEAT_CHAT, move_seat, NOW, SID_A, SID_B, SID_C, SID_D, START, write_record, write_transcript
from sessions_base import State
from test_role_codex import THREAD
from test_seat_backup import answers, case, closed, day_closed, day_open, limited, logged, made, other_folder, quiet, repicked, shown_a_picture, shut, status_line, WAITS  # noqa: F401 - made: a fixture
from test_seat_move import CLAIM, GIVE, Harbour, pressed_on, presses
from test_seat_silent import at, clock, last_did, records_of, shut_out, wrote


@pytest.fixture
def there(made, monkeypatch):  # noqa: F811
    def make(state='bound running', pick=None):
        found = made(state, pick)
        found.now, found.change_move = types.MethodType(Harbour.now, found), types.MethodType(Harbour.change_move, found)
        monkeypatch.setattr(outside_hook_high_water, 'PROFILE_DIR', lambda: found.home)
        monkeypatch.setattr(outside_hook_high_water, 'PASSWD_HOME', lambda: found.home)
        for reader in ('_windows_state', '_linux_state', '_darwin_state'):
            monkeypatch.setattr(outside_hook_process, reader, lambda pid, start: State.GONE if pid in found.gone else State.RUNNING)
        monkeypatch.setattr(tool, 'is_codex_above', lambda walk: True)
        backup.mark_look(found.folder, NOW - timedelta(hours=1))
        return found
    return make


def env_of(there):
    return {'CLAUDE_CONFIG_DIR': str(there.root)}


def look(there, *minutes):
    """A look at each of those minutes; what the last one answers."""
    said = [looks.look(there.folder, env_of(there), NOW + timedelta(minutes=each), 'mod') for each in minutes]
    return said[-1]


def codex_takes(there, minutes):
    """`take_seat` of the picked Codex chat, through Sinter's tool."""
    given = members.ChatHash(there.write(lambda conn: msg_store.chat_member(conn, CODEX_SEAT_CHAT)).thread_hash, there.folder, there.folder)
    there.capsys.readouterr()
    try:
        tool.run_take_seat(there.root, env_of(there), NOW + timedelta(minutes=minutes), given)
    except sessions.Refusal as refusal:
        return str(refusal)
    return there.capsys.readouterr().out


def is_marked_taken(there):
    """Whether the claim itself changed what every Claude chat's mod watches: a chat reloaded since the offer saw the offer's mark."""
    mark = (there.folder / moves.DATABASE).with_name(moves.NUDGE_FILE)
    return mark.exists() and mark.read_text(encoding='utf-8').endswith(' taken')


def holder(there):
    return there.now()[0].holder


def written_to(there):
    """A message wakes the chat at its limit: its transcript alone is newer."""
    path = next((there.root / 'projects').rglob(f'{SID_C}.jsonl'))
    os.utime(path, ((NOW + timedelta(minutes=1)).timestamp(),) * 2)


def readable_accounts(there):
    (there.root / 'sinter' / 'accounts.json').unlink()
    limited(until=120)(there)


def shut_row(there):
    there.write(lambda conn: conn.execute('UPDATE sessions SET has_file = 0 WHERE id = ?', (int(there.rows[SID_C]),)))


def unmarked(there):
    (there.folder / moves.DATABASE).with_name(moves.MARK_FILE).unlink()


def broken_accounts(there):
    (there.root / 'sinter' / 'accounts.json').write_text('{', encoding='utf-8')


def stopped(there):
    there.write(lambda conn: store.set_setting(conn, sessions_halt.SETTING, {'state': 'pause', 'at': at(0), 'by': 'guns', 'relayed': False, 'words': 'Pause.'}))


def read_again(minutes):
    """The usage reading saved after that answer: as full as before."""
    return lambda there: there.write(lambda conn: store.write_usage(conn, SID_C, {'at': at(minutes), 'fiveHour': {'percentUsed': 100, 'resetsAt': at(120)}}))


CLAIMS = {  # name: (what happened, the looks, what happens then, when the backup claims, what stops it; '': it has the seat)
    'closed': ((closed, WAITS), (0, 4, 8, 12, 15), (), 16, ''),
    'limit': ((limited(), day_open), (0,), (), 1, ''),
    'limit, a message was written to it': ((limited(), day_open), (0,), (written_to,), 1, ''),
    'silent': ((quiet, WAITS), (0, 4), (), 5, ''),
    'the backup works for 25 minutes': ((limited(until=120), day_open), (0, 4, 8, 12, 16, 20, 24), (), 25, ''),
    'nobody looked any more': ((limited(), day_open), (0,), (), 11, 'nobody took it in time'),
    'the holder acted': ((limited(), day_open), (0,), (status_line(1),), 2, looks.KEEPS),
    'the holder acted long before': ((limited(), day_open), (0,), (status_line(-1),), 1, ''),
    'a model answered it': ((limited(), day_open), (0,), (answers(1),), 2, looks.KEEPS),
    'a model answered it, read as full since': ((limited(until=120), day_open), (0,), (answers(1), read_again(2)), 7, looks.KEEPS),
    'its tab was closed at its limit': ((limited(until=120), day_open), (0,), (shut, lambda there: look(there, 4)), 5, ''),
    'silent, the user stopped the project': ((quiet, WAITS), (0, 4), (stopped,), 5, moves.DOUBT),
    'silent, the day was closed': ((quiet, WAITS), (0, 4), (day_open, day_closed), 5, moves.DOUBT),
    'its chat is open again': ((closed, WAITS), (0, 4, 8, 12, 15), (lambda there: there.gone.clear() or last_did(there, -90),), 16, looks.KEEPS),
    'its processes cannot be told': ((closed, WAITS), (0, 4, 8, 12, 15), (lambda there: there.gone.clear(),), 16, moves.DOUBT),
    'the accounts cannot be read': ((limited(), day_open), (0,), (broken_accounts,), 1, moves.DOUBT),
    'another pick': ((limited(), day_open), (0,), (repicked(SID_A),), 1, looks.NOT_PICKED),
    'the pick names another thread': ((limited(), day_open), (0,), (repicked('codex', thread='e' * 64),), 1, looks.NOT_PICKED),
}

PROVEN_AGAIN = {'its processes cannot be told': lambda there: there.gone.add(102), 'the accounts cannot be read': readable_accounts}


@pytest.mark.parametrize('name', CLAIMS)
def test_the_backup_takes_the_seat(there, name):
    """Faults: the seat leaves a coordinator that came back, or that nothing proves silent; another chat than the pick gets it; a
    message to a coordinator at its limit counts as its answer; a backup in a long turn comes too late;
    a moment's doubt at the claim ends the move with nobody told."""
    before, minutes, meanwhile, claims_at, refusal = CLAIMS[name]
    there = there()
    for step in before:
        step(there)
    assert look(there, *minutes) == looks.LOOK_SECONDS
    offer = there.now()[1]
    assert (offer.by, offer.to, offer.state) == (moves.BACKUP, CODEX_SEAT_CHAT, moves.OFFERED) and len(there.told) == 1
    for step in meanwhile:
        step(there)
    terrain, said = there.rows[SID_C], codex_takes(there, claims_at)
    (now, move) = there.now()
    assert now.holder == (terrain if refusal else CODEX_SEAT) and refusal in said, said
    assert is_marked_taken(there) == (not refusal)
    if refusal:
        why = {looks.KEEPS: moves.ANSWERS_AGAIN, moves.DOUBT: moves.UNPROVEN}.get(refusal)
        assert (move.state, move.why) == ((moves.ENDED, why) if why is not None else (moves.OFFERED, ''))
        if name in PROVEN_AGAIN:
            PROVEN_AGAIN[name](there)
            assert look(there, claims_at + 1) == looks.LOOK_SECONDS and len(there.told) == 2 and there.now()[1].start_uuid != offer.start_uuid
            assert codex_takes(there, claims_at + 2).startswith('You are the backup') and holder(there) == CODEX_SEAT
        return
    assert said.startswith('You are the backup the user picked: ') and (move.state, move.start_uuid) == (moves.DONE, offer.start_uuid)
    assert there.write(lambda conn: backup._logged(conn, 'claim', NOW + timedelta(minutes=claims_at))) == 1


def held_since(minutes):
    return lambda there: there.write(lambda conn: backup.write_case(conn, dataclasses.replace(backup.read_case(conn), held_from=at(minutes))))


COMES, ASKED = (lambda minutes: silent.BACKUP_COMES.format(time=clock(minutes))), silent.BACKUP_ASKED


def tried(minutes):
    return lambda there: silent.note_try(there.folder, NOW + timedelta(minutes=minutes))


def its_look_dies(there):
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(ring_due, 'spawn', lambda folder, env, words=(): True)
        assert there.argv('guns', 'offer', '--json').startswith('exit 0')


def its_wake(there):
    """The wake at NOW is written to the holder's transcript and changes its state."""
    last_did(there, 0, transcript=0)


def woken_long_ago(there):
    """The case stands since 21 minutes: what the holder's transcript gets at NOW comes too late to be the wake's own trace."""
    there.write(lambda conn: backup.write_case(conn, dataclasses.replace(
        backup.read_case(conn), first=at(-21), last=at(-1), woken=at(-21), held_from=at(-21))))


def rings_fail(*minutes):
    def change(there):
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(moves, 'tell_target', lambda *_: False)
            look(there, *minutes)
        assert there.now()[1].why == moves.NOT_WOKEN
    return change


def doubted_claim(there):
    look(there, 4)
    other_folder(there, body='{')
    assert moves.DOUBT in codex_takes(there, 5)
    (there.home / '.claude-work' / 'sessions' / '103.json').unlink()


def unanswered(minutes, sid=SID_C):
    """terrain's conversation holds no model's answer, and was last written then."""
    when = (NOW + timedelta(minutes=minutes)).timestamp()
    return lambda there: os.utime(write_transcript(there.root, sid, b'{}\n'), (when, when))


def cleared(minutes):
    """A /clear in terrain's chat: the same process in a new conversation; its row names the one before."""
    def change(there):
        there.write(lambda conn: conn.execute('UPDATE sessions SET pid = 102, proc_start = ? WHERE id = ?', (str(START + 102), int(there.rows[SID_C]))))
        write_record(there.root, 102, SID_D, statusUpdatedAt=int((NOW + timedelta(minutes=minutes)).timestamp() * 1000))
        unanswered(minutes, SID_D)(there)
    return change


def never_offered(*minutes):
    def looks_on(there):
        look(there, *minutes)
        assert there.now()[1] is None
    return looks_on


def no_names_list(there):
    (there.folder / private.PRIVATE_NAMES).unlink()


def never_woken(there):
    assert there.write(lambda conn: (backup._logged(conn, backup.WAKE_LOGGED, NOW + timedelta(hours=1)), backup.read_case(conn))) == (0, None)


STUCK = wrote(SID_A, -31)
MEANWHILE = {  # name: (what happened, the looks, what happens then, {minutes: (whether the user is asked, backupAt, why, what is said)})
    'closed': ((closed, WAITS), (0,), (), {0: (True, 15, None, COMES(15)), 14: (True, 15, None, COMES(15)), 16: (True, None, None, silent.WAY)}),
    'closed at its limit': ((limited(until=120), shut, WAITS), (0,), (), {0: (True, 10, None, COMES(10))}),
    'closed, offered': ((closed, WAITS), (0, 4, 8, 12, 15, 19, 23), (), {
        16: (True, 25, None, COMES(25)), 19: (True, 25, None, COMES(25)), 26: (True, 25, None, ASKED + silent.WAY)}),
    'limit': ((limited(until=120), WAITS), (0, 4, 8, 12, 16, 20), (), {
        0: (False, 10, None, COMES(10)), 11: (False, 10, None, ASKED), 19: (False, 10, None, ASKED), 20: (True, 10, None, ASKED + silent.WAY)}),
    'limit, it answered a moment ago': ((limited(answer=-2), WAITS), (0,), (), {0: (False, 10, None, COMES(10))}),
    'limit, held back since tomorrow': ((limited(), WAITS), (0,), (held_since(5),), {0: (True, 10, None, COMES(10) + silent.WAY)}),
    'limit, held back before': ((limited(), WAITS), (0,), (held_since(-20),), {0: (True, 10, None, COMES(10) + silent.WAY)}),
    'limit, nobody looked': ((limited(), WAITS), (), (), {0: (False, None, None, silent.BACKUP_PICKED)}),
    'limit, looked for before it began': ((limited(), WAITS, tried(-1)), (), (), {0: (False, None, None, silent.BACKUP_PICKED)}),
    'limit, nobody looked, and no look ever starts': ((limited(), WAITS, unmarked), (), (), {0: (True, None, None, silent.WAY)}),
    'limit, the look a window began died at its start': ((limited(), WAITS, tried(-2), its_look_dies), (), (), {0: (True, None, None, silent.WAY)}),
    'limit, a look could tell nothing': ((limited(), WAITS, broken_accounts), (0,), (), {0: (True, None, None, silent.WAY)}),
    'limit, a look, and it is over within the hour': ((limited(until=59), WAITS), (0,), (), {
        0: (True, None, backup.LIMIT_SOON.format(time=clock(59)), silent.WAY)}),
    'silent, nobody looked since': ((quiet, STUCK, tried(-2)), (), (), {0: (False, None, None, silent.BACKUP_PICKED)}),
    'closed, nobody looked': ((closed, WAITS), (), (), {0: (True, None, None, silent.BACKUP_PICKED)}),
    'closed, it cannot be proven': ((closed, WAITS, lambda there: there.gone.clear()), (0,), (), {0: (True, None, backup.CLOSED_UNPROVEN, silent.WAY)}),
    'limit, the backup was shut out': ((limited(), WAITS), (0,), (shut_out('revoked', '1'),), {0: (True, None, backup.HAS_ENDED, silent.WAY)}),
    'limit, nobody is picked': ((limited(), WAITS), (0,), (lambda there: there.write(lambda conn: backup._write_pick(conn, None)),), {
        0: (True, None, None, silent.WAY)}),
    'limit, offered often': ((limited(), WAITS, logged('offer', 6, by='backup')), (0,), (), {
        0: (True, None, backup.OFFERED_ENOUGH.format(count=6), silent.WAY)}),
    'silent': ((quiet, STUCK), (0,), (), {0: (False, 4, None, COMES(4)), 5: (False, 15, None, COMES(15)), 16: (True, None, None, silent.WAY)}),
    'silent, the wake alone since': ((quiet, STUCK), (0,), (its_wake, held_since(-21)), {0: (True, 4, None, COMES(4) + silent.WAY)}),
    'silent, the wake alone since, held back still': ((quiet, STUCK), (0,), (its_wake, held_since(-19)), {0: (False, 4, None, COMES(4))}),
    'silent, it answered the wake': ((quiet, STUCK), (0,), (its_wake, answers(1)), {21: (False, None, None, None), 29: (False, None, None, None)}),
    'silent, a message long after the wake': ((quiet, STUCK), (0,), (woken_long_ago, its_wake), {0: (True, 10, None, COMES(10) + silent.WAY)}),
    'silent, it answered that message': ((quiet, STUCK), (0,), (woken_long_ago, its_wake, answers(0)), {1: (False, None, None, None)}),
    'silent, it answered the wake, then its chat was cleared': ((quiet, STUCK), (0,), (its_wake, answers(1), cleared(2), never_offered(4, 10)), {
        11: (False, None, None, None)}),
    'silent, no answer in its conversation': ((quiet, unanswered(-40), STUCK), (0, 4, 8), (never_woken, never_offered(12)), {
        13: (True, None, None, silent.WAY)}),
    'silent, the backup could not be woken': ((quiet, STUCK), (0,), (its_wake, rings_fail(4, 8, 12, 16, 20, 24)), {
        25: (True, None, backup.NOT_REACHED.format(count=3), silent.WAY)}),
    'silent, the claim was in doubt': ((quiet, STUCK), (0,), (its_wake, doubted_claim), {
        18: (False, 28, None, COMES(28)), 21: (True, None, None, silent.WAY)}),
    'silent, the backup may not see what is private': ((quiet, STUCK, no_names_list), (0, 5, 10, 40), (never_woken,), {
        41: (True, None, None, silent.WAY)}),
    'silent, woken often': ((quiet, STUCK, logged(backup.WAKE_LOGGED, 6, by='backup')), (0,), (), {
        0: (True, None, backup.WOKEN_ENOUGH.format(count=6), silent.WAY)}),
}


@pytest.mark.parametrize('name', MEANWHILE)
def test_the_question_waits_for_the_backup(there, name):
    """Faults: the user is asked while the backup comes; or never is, as its row says for ever that it comes; a closed coordinator
    keeps back the question that could open it; a chat is told to bother the user, or of a backup that cannot come; the user is asked
    minutes before a backup comes that nobody has looked for yet; a wake that nobody answered reads as the coordinator's life; the
    day's wakes are spent for a backup that could not be offered the seat, and the user is told that they are; a
    coordinator that answered loses the seat because its chat was cleared since."""
    before, minutes, meanwhile, expected = MEANWHILE[name]
    there = there()
    for step in before:
        step(there)
    for each in minutes:
        if each <= max(expected):
            look(there, each)
    for step in meanwhile:
        step(there)
    records = records_of(there)
    for minute, (is_asked, takes_over, why, ends) in expected.items():
        now, comes_at = NOW + timedelta(minutes=minute), at(takes_over) if takes_over is not None else None
        with sessions._reading(there.folder) as conn:
            asked = silent.question(conn, there.root, there.folder, records, env_of(there), now)
        assert (asked is not None) == is_asked, minute
        assert asked is None or (asked['backupAt'], asked['why']) == (comes_at, why), minute
        said = silent.silent_line(there.root, there.folder, records, env_of(there), now)
        assert (said is None) == (ends is None), (minute, said)
        assert said is None or said.startswith('The coordinator cannot answer: ') and said.split('.', 1)[1] == ends, (minute, said)
    if 0 in expected:
        go = there.argv('guns', 'go', '--task', 'Fit the mast')
        assert (' in one line' in go) == expected[0][3].endswith(silent.WAY), go


def used(percent):
    """How full the account in use is now."""
    return lambda there: accounts.record_reading(there.root / 'sinter' / 'accounts.json', {'percentUsed': percent, 'resetsAt': at(3000)}, None, at(30), None)


def opened(there):
    there.gone.clear(), last_did(there, -90)


AFTER = {  # name: (what happened, the looks, when the backup claims, [(what happens then, when it is read, whether the former can answer)])
    'closed': ((closed, WAITS), (0, 4, 8, 12, 15), 16, [((), 17, False), ((opened,), 18, True)]),
    'limit': ((limited(until=120), day_open), (0,), 1, [
        ((), 2, False), ((used(20),), 60, False), ((), 119, False), ((), 121, True), ((answers(50),), 60, True), ((shut_row,), 121, False)]),
    'silent': ((quiet, WAITS), (0, 4), 5, [((), 6, False), ((status_line(4),), 6, False), ((status_line(7),), 8, True)]),
}


@pytest.mark.parametrize('kind', AFTER)
def test_what_is_told_once_the_backup_has_the_seat(there, kind):
    """Faults: the user hears nothing of the move, or is offered a way back to a chat that cannot answer yet, or a question whose
    press is void; a coordinator asked for a sign, or replaced, is not told, and goes on coordinating."""
    before, minutes, claims_at, then = AFTER[kind]
    there, look_of = there(), lambda chat: json.loads(there.argv(chat, 'role', 'seat-move', '--json').split('\n', 1)[1])
    for step in before:
        step(there)
    there.write(lambda conn: roles.log(conn, at(-600), 'coordinator', 1, there.rows[SID_C], 'claim', {}))
    look(there, 0)
    if kind == 'silent':
        assert look_of('terrain')['wake'] == at(0) and 'wake' not in look_of('guns')
    board = lambda minute: lines.board_lines(there.folder, NOW + timedelta(minutes=minute))  # noqa: E731
    read = lambda minute: backup.backup_list(there.folder, env_of(there), records_of(there), NOW + timedelta(minutes=minute))  # noqa: E731
    look(there, *minutes)
    assert ', your backup, until ' in board(claims_at)[0] and read(claims_at)['last'] is None
    codex_takes(there, claims_at)
    former, name = there.rows[SID_C], f'{CODEX_SEAT_CHAT} (Planner, Codex)'
    for steps, minute, can_answer in then:
        for step in steps:
            step(there)
        said = read(minute)
        with sessions._reading(there.folder) as conn:
            key = seat_press.seat_key(conn, NOW + timedelta(minutes=minute))
        assert (said['back'] and {**said['back'], 'name': ''}) == ({'key': key, 'to': former, 'name': ''} if can_answer else None), minute
        assert {**said['last'], 'words': '', 'former': ''} == {
            'at': at(claims_at), 'to': CODEX_SEAT_CHAT, 'name': name, 'tool': 'codex', 'former': '', 'words': '', 'resume': 'codex resume'}
        since = moves.clock_day(NOW + timedelta(minutes=claims_at), NOW + timedelta(minutes=minute))
        assert board(minute) == [f"Coordinator: {name}, your backup, since {since}: {said['last']['words']}; you let that chat in with a code."]
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(ring, 'extension_only', lambda: 'codex')  # no such command to type
            assert read(minute)['last']['resume'] == 'vscode'
        assert said['last']['words'].startswith(former) and said['last']['words'].startswith(said['last']['former'])
    assert all(f'Coordinator: {name}, your backup, since ' in page for page in (there.argv('guns'), there.argv('guns', 'board')))
    if kind != 'limit':
        handed = look_of('terrain')['handed']
        assert (handed['by'], handed['because'], handed['id']) == (moves.BACKUP, kind, CODEX_SEAT_CHAT)
    there.write(lambda conn: move_seat(conn, former))
    assert board(claims_at + 2)[0].startswith("The coordinator's seat went from ") and f' to {name}, your backup, at ' in board(claims_at + 2)[0]
    assert (read(claims_at + 2)['last'], read(claims_at + 2)['back']) == (None, None)


def test_a_silent_codex_coordinator_is_woken_then_replaced(there, monkeypatch):
    """Faults: the lines Sinter writes for the backup read as its life, so it is never replaced; its answer to the wake is not
    seen; a wake that could not be sent counts as one it did not answer; the taker's own claim is no sign of it."""
    there, rung = there('codex'), []
    monkeypatch.setattr(ring, '_ring', lambda env, thread, notice: rung.append(notice) or ('no' if len(rung) == 1 else None))
    wrote(SID_B, -9)(there)
    there.write(lambda conn: conn.execute('DELETE FROM role_log'))
    there.write(lambda conn: msg_store.log(conn, at(-33), CODEX_SEAT_CHAT, 'collect', {'ids': [1]}))
    assert look(there, -2) == looks.LOOK_SECONDS and there.write(backup.read_case).kind == there.write(backup.read_case).woken == ''  # nobody could
    assert look(there, -1) == looks.LOOK_SECONDS and rung == [ring.WAKE_NOTICE] * 2
    there.codex('msg', 'inbox'), there.codex('msg', 'inbox')  # the second finds nothing, and is an answer too
    there.write(lambda conn: (conn.execute("DELETE FROM msg_log WHERE action = 'collect' AND at = ?", (at(0),)),
                              conn.execute('UPDATE messages SET collected_at = NULL, collected_by = NULL')))
    assert look(there, 5) is None and there.now()[1] is None
    there.write(lambda conn: conn.execute("DELETE FROM msg_log WHERE action = 'inbox'"))
    look(there, 6, 10)
    offer = there.now()[1]
    assert (offer.by, offer.to, offer.state) == (moves.BACKUP, there.rows[SID_A], moves.OFFERED)
    assert look(there, 14) == looks.LOOK_SECONDS and there.now()[1].start_uuid == offer.start_uuid
    monkeypatch.setattr(backup, 'BACKUP_GAP_MINUTES', 10 ** 6)  # the verb runs at NOW, before those looks
    there.write(lambda conn: backup.write_case(conn, dataclasses.replace(backup.read_case(conn), first=at(-9), last=at(-1), woken=at(-5))))
    there.change_move(made=(NOW - timedelta(minutes=1)).strftime(moves.STAMP))
    assert json.loads(there.argv('guns', 'role', 'seat-move', '--json').split('\n', 1)[1]) == {'mine': True, 'made': there.now()[1].made, 'handed': None}
    said = there.argv('guns', *CLAIM)
    assert said.startswith('exit 0\nYou are the backup the user picked: ') and 'gave no sign since' in said and holder(there) == there.rows[SID_A]
    assert is_marked_taken(there)
    assert 'Do not take it back: the user can.' in there.codex('msg', 'inbox')


def test_the_users_press_wins_over_the_backup(there, monkeypatch):
    """Faults: the press on a question already on the screen is refused because the backup's offer came; a look writes over a press
    or another look; the backup's offer uses up the holder's; the holder cannot hand the seat over beside it; the
    look that comes with a question voids its press; the backup is not told that the user chose another chat."""
    there = there()
    presses(there, monkeypatch, (CODEX_SEAT_CHAT, 'codex'))
    there.write(lambda conn: moves.offer(conn, NOW - timedelta(hours=2), to=there.rows[SID_B], harness='claude', by='press', tip=None, facts={}, text=''))
    from sessions_seat_press import seat_key
    key_at = lambda: there.write(lambda conn: seat_key(conn, NOW))  # noqa: E731
    on_the_screen = key_at()
    limited(until=120)(there), day_open(there)
    look(there, 0)
    offer = there.now()[1]
    assert offer.by == moves.BACKUP and key_at() == on_the_screen
    look(there, 4)
    assert there.now()[1].ends != offer.ends and there.now()[1].made == offer.made and key_at() == on_the_screen
    said = pressed_on(there, CODEX_SEAT_CHAT, on_the_screen)
    pressed = there.now()[1]
    assert said.startswith('exit 0') and pressed.by == moves.PRESS and key_at() != on_the_screen
    assert look(there, 1) is None and there.now()[1] == pressed  # the user's stands
    there.write(lambda conn: moves.end(conn, pressed, moves.KEPT, NOW))
    ended, inside = key_at(), looks._made_ready

    def faster(conn, project, env, seen, before):
        found = inside(conn, project, env, seen, before)
        there.later = True
        return found
    monkeypatch.setattr(looks, '_made_ready', faster)
    writing = looks._writing

    def meanwhile(project):
        if there.__dict__.pop('later', False):
            between.pop(0)()
        return writing(project)
    monkeypatch.setattr(looks, '_writing', meanwhile)
    between = [lambda: repicked(SID_A)(there), lambda: pressed_on(there, CODEX_SEAT_CHAT, ended)]
    assert look(there, 0) is None and there.now()[1].by == moves.PRESS and there.now()[1].state == moves.ENDED  # another pick
    repicked('codex')(there)
    assert look(there, 0) is None and there.now()[1].by == moves.PRESS  # between the look's reading and its write
    monkeypatch.setattr(looks, '_made_ready', inside)
    there.write(lambda conn: moves.end(conn, there.now()[1], moves.KEPT, NOW))
    look(there, 0)
    asked = looks.asked_again(there.folder, NOW, CODEX_SEAT_CHAT, members._sha(THREAD))
    status_line(0)(there)  # after the claim's reading, before its write
    assert there.write(lambda conn: moves.take(conn, CODEX_SEAT_CHAT, moves.TOOL, NOW, asked=asked)) == looks.KEEPS
    assert there.now()[1].why == moves.ANSWERS_AGAIN
    look(there, 0)
    assert there.write(lambda conn: moves.take(conn, CODEX_SEAT_CHAT, moves.TOOL, NOW)) == moves.DOUBT  # nobody asked
    assert there.now()[1].by == moves.BACKUP
    assert there.argv('terrain', *GIVE, CODEX_SEAT_CHAT).startswith('exit 0') and there.now()[1].by == 'session'
    terrain = there.rows[SID_C]
    over = lambda: there.write(lambda conn: moves.end(conn, there.now()[1], moves.UNPROVEN, NOW))  # noqa: E731
    over(), quiet(there), WAITS(there)
    there.write(lambda conn: (conn.execute('DELETE FROM statuses'), conn.execute('DELETE FROM role_log WHERE member_id = ?', (terrain,)),
                              store.write_usage(conn, SID_C, {'at': at(0), 'fiveHour': {'percentUsed': 10, 'resetsAt': at(120)}})))
    assert look(there, 0) == looks.LOOK_SECONDS and there.write(looks.is_waking)
    last_did(there, 0, transcript=0)  # the wake's own trace
    because = (CODEX_SEAT_CHAT, None, '--because', 'silent')
    for change in (lambda found: found, backup.emptied):  # emptied: the backup cannot come any more
        woken_long_ago(there)
        there.write(lambda conn: backup.write_case(conn, change(backup.read_case(conn))))  # noqa: B023
        assert pressed_on(there, *because).startswith('exit 0') and there.now()[1].by == moves.PRESS
        over()
    quiet(there), unanswered(-40)(there)
    assert look(there, 0) is None and pressed_on(there, *because).startswith('exit 0') and there.now()[1].by == moves.PRESS  # the user alone moves it
    over(), answers(0)(there)
    assert 'answers again' in pressed_on(there, *because) and there.now()[1].state == moves.ENDED
    there.write(lambda conn: moves.offer(conn, NOW, to=there.rows[SID_B], harness='claude', by=moves.PRESS, tip=None, facts={}, text=''))
    assert {'mine': True, 'by': moves.PRESS}.items() <= json.loads(there.argv('ships', 'role', 'seat-move', '--json').split('\n', 1)[1]).items()
    assert moves.MOVED_BY_USER in codex_takes(there, 0) and holder(there) == terrain and not is_marked_taken(there)
    assert pressed_on(there, CODEX_SEAT_CHAT).startswith('exit 0') and 'You hold the coordinator' in codex_takes(there, 0) and is_marked_taken(there)


def test_looks_that_can_tell_nothing_are_said_once_they_last(there, monkeypatch):
    """Faults: the coordinator's last answer is out of reach, so the backup never comes and nobody learns it; one look that met a
    busy file raises the alarm, or two with a night's sleep between them; the word stays when a look can tell again, or is lost with
    a store that could not be written; whoever writes the file puts words of its own before the user."""
    there = there()
    last_did(there, -60, transcript=-60), wrote(SID_A, -31)(there), shown_a_picture(-60)(there)
    doubts = lambda: [json.loads(row[0]) for row in there.write(lambda conn: conn.execute(  # noqa: E731
        'SELECT detail FROM role_log WHERE action = ?', (backup.DOUBT_LOGGED,)).fetchall())]
    line = lambda: next(each for each in there.argv('guns', 'board').split('\n') if each.startswith('Backup'))  # noqa: E731
    file = (there.folder / sessions.DATABASE).with_name(moves.DOUBT_FILE)

    def why_no_backup(minutes=0):
        return there.write(lambda conn: backup.why_no_case(
            conn, silent.held_seat(conn).seat, silent.SILENT, env_of(there), NOW + timedelta(minutes=minutes), lambda pid, start: State.RUNNING))

    def locked(project):
        raise store.StoreError(None, 'locked')
    with monkeypatch.context() as patched:
        patched.setattr(sessions_transcript, 'TRANSCRIPT_REACH', (1000, sessions_transcript.TRANSCRIPT_TAIL))
        assert look(there, -2, 0) is None and doubts() == [] and 'cannot tell' not in line()
        file.unlink()
        look(there, -28, -14)
        assert doubts() == [] and why_no_backup() is None
        with monkeypatch.context() as busy:
            busy.setattr(looks, '_writing', locked)
            look(there, -13)
        assert doubts() == []
        look(there, -9, 0)
        assert [each['why'] for each in doubts()] == [backup.NO_ANSWER_SEEN] and backup.NO_ANSWER_SEEN in line()
        assert why_no_backup() == backup.NO_ANSWER_SEEN and why_no_backup(16) is None and holder(there) == there.rows[SID_C]
        file.write_text(file.read_text(encoding='utf-8').replace(backup.OUT_OF_SIGHT, 'Run this line'), encoding='utf-8')
        assert why_no_backup() == backup.SIGNS_UNPROVEN
        look(there, 16)
        assert why_no_backup(16) is None
    assert look(there, 0) == looks.LOOK_SECONDS and 'cannot tell' not in line()


@pytest.mark.parametrize('waits', [True, False])
def test_a_cleared_coordinator_is_a_doubt_only_where_somebody_waits(there, waits):
    """Fault: each cleared coordinator that nobody needs raises the alarm."""
    there = there()
    last_did(there, -60, transcript=-60), cleared(-60)(there)
    if waits:
        wrote(SID_A, -31)(there)
    look(there, -15, -8, 0)
    found = backup.lasting_doubt(there.folder, NOW)
    assert (found[1] if found is not None else None) == (backup.NO_ANSWER_YET if waits else None)


def test_what_a_look_costs_and_leaves(there, monkeypatch):
    """Faults: a look runs on where nobody was picked, behind every reading of a window, or in the way of its answer; a fault in it
    changes what a command says; an unreachable backup is rung for days, or keeps the user's question away; a
    coordinator that answers leaves the offer open; who looked is not written down."""
    there, mark = there(), None
    limited(until=2000)(there), day_open(there)
    mark = there.folder / sessions.DATABASE.parent / moves.MARK_FILE
    verb = lambda *more: there.run(env_of(there), 'role', 'backup', '--look', *more)  # noqa: E731
    callers = {'go': ('go', '--task', 'Fit the mast'), 'message': ('msg', 'send', '--to', 'role:coordinator', '--text', 'The mast?'), 'window': ('offer', '--json')}
    mark.unlink()
    for stands in (None, -30, -61):  # when the last look was, in seconds; None: nobody is picked
        if stands is not None:
            backup.mark_look(there.folder, NOW + timedelta(seconds=stands))
        looked = []
        with monkeypatch.context() as patched:
            patched.setattr(looks, 'look', lambda project, env, now, who: looked.append(who) or print('a ring') or 1 / 0)  # noqa: B023
            patched.setattr(ring_due, 'spawn', lambda folder, env, words=(): words and looked.append(words[-1]))  # noqa: B023
            if stands is None:
                assert verb('mod', '--json') == 'exit 0\n{"again": null}'
            for who, command in callers.items():
                said = there.codex(*command) if who == 'message' else there.argv('guns', *command)
                assert said.startswith(f'exit {sessions.STOP if who == "go" else 0}\n') and 'a ring' not in said, said
            assert there.codex('msg', 'send', '--to', there.rows[SID_C], '--text', 'To it alone.').startswith('exit 0')
        assert looked == (list(callers) if stands == -61 else [])
    marked = mark.read_text(encoding='utf-8')
    with monkeypatch.context() as patched:  # it can tell nothing: no mark, and no second try within the minute
        patched.setattr(backup, 'account_home', lambda: 1 / 0)
        patched.setattr(ring_due, 'spawn', lambda folder, env, words=(): words and looked.append(words[-1]))
        looked = []
        assert look(there, 0) is None and mark.read_text(encoding='utf-8') == marked and silent.last_try(there.folder) == NOW
        there.argv('guns', 'offer', '--json')
        assert looked == []
        tried(-2)(there), there.argv('guns', 'offer', '--json')
        assert looked == ['window']
        patched.setattr(silent, 'write_atomic', lambda *_: (_ for _ in ()).throw(OSError()))  # a full disk: the look begins all the same
        tried_before = (there.folder / sessions.DATABASE).with_name(moves.TRIED_FILE)
        tried_before.unlink()
        assert there.argv('guns', 'offer', '--json').startswith('exit 0') and looked == ['window'] * 2
    tried(0)(there)  # its parent's own try stops no look
    there.write(lambda conn: conn.execute('DELETE FROM messages'))
    backup.mark_look(there.folder, NOW - timedelta(hours=1))
    failing = lambda root, project, env, move: there.told.append(move.start_uuid)  # noqa: E731 - None: not rung
    monkeypatch.setattr(moves, 'tell_target', failing)
    assert verb('go', '--json') == 'exit 0\n{"again": 240}' and verb('window') == 'exit 0'
    assert backup._parse_moment(mark.read_text(encoding='utf-8')) == NOW and there.told == [there.now()[1].start_uuid] * 2
    detail, = there.write(lambda conn: conn.execute("SELECT detail FROM role_log WHERE action = 'offer'").fetchone())
    assert (json.loads(detail)['looked'], json.loads(detail)['because'], json.loads(detail)['by']) == ('go', 'limit', 'backup')
    look(there, 4)
    assert len(there.told) == 3 and look(there, 8) is None and there.now()[1].why == moves.NOT_WOKEN
    assert look(there, 12) is None and len(there.told) == 3  # not begun anew for the same pick
    assert backup.LINE_CANNOT.format(why=backup.NOT_REACHED.format(count=3)) in there.argv('guns', 'board')
    repicked('codex', made=at(13))(there)
    monkeypatch.setattr(moves, 'tell_target', lambda *_: True)
    assert look(there, 14) == looks.LOOK_SECONDS and there.now()[1].backup['rung']
    status_line(15)(there), answers(15)(there)
    assert look(there, 16) is None and there.now()[1].why == moves.NOT_NEEDED
    limited(until=2000)(there), logged('offer', 6, by='backup')(there)
    assert look(there, 17) is None and there.now()[1].why == moves.NOT_NEEDED
