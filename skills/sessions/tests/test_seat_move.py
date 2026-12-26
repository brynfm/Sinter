"""The coordinator's seat offered to another chat that is there, and taken (sessions_seat_move, sessions_seat_handover): the
holder keeps it until then, and an offer that is over moves nothing."""
import dataclasses
import json
import os
import re
import sys
import types
from datetime import timedelta
from pathlib import Path

import pytest

import role_facts
import role_fence
import role_identity as identity
import sessions
import sessions_launch as launching
import sessions_msg_members as members
import sessions_msg_ring as ring
import sessions_msg_store as msg_store
import sessions_offer
import sessions_role_private as private
import sessions_role_store as roles
import sessions_press
import sessions_seat_handover as handover
import sessions_seat_move as moves
import sessions_seat_move_lines as lines
import sessions_seat_press as seat_press
import sessions_seat_silent as silent
import sessions_seat_start as starts
import sessions_seat_tool as tool
import sessions_store as store
import sessions_usage_probe
import sessions_user_view
from helpers import CODEX_SEAT, CODEX_SEAT_CHAT, NOW, put_file, seat_codex, SID_A, SID_B, SID_C, SID_D, use_home, WINDOWS, write_transcript
from sessions_base import board_page
from sessions_role_release import WRITER
from test_coordinator_gate import ACCOUNT, CUT_WALK, Fleet
from test_role_codex import CODEX_WALK, THREAD
from test_role_commands import SHELL_WALK
from test_seat import AT

TELL = moves.tell_target
GIVE = ('role', 'release', 'coordinator', '--to')
CLAIM = ('role', 'claim', 'coordinator')


class Harbour(Fleet):
    """A Claude coordinator, and a Codex chat that never held the seat."""

    def __init__(self, root, monkeypatch, capsys, state='bound running'):
        super().__init__(root, monkeypatch, capsys, state)
        monkeypatch.setattr(role_facts, 'collect_facts', lambda *_, **__: {'dirty': 2})  # no git, no test runner
        self.told = []
        monkeypatch.setattr(moves, 'tell_target', lambda root, project, env, move: self.told.append(self.now()) or True)
        seat_codex(self.folder, thread_hash=members._sha(THREAD), seated=False)

    def now(self):
        """(the binding, the newest offer), as a connection of its own reads them."""
        conn = store.connect(self.folder / sessions.DATABASE)
        try:
            return roles.binding(conn, 'coordinator'), moves.newest(conn)
        finally:
            conn.close()

    def write(self, change):
        with sessions._writing(self.folder) as conn:
            return change(conn)

    def take(self, at=NOW, chat=CODEX_SEAT_CHAT):
        return self.write(lambda conn: moves.take(conn, chat, moves.TOOL, at))

    def row(self, sid):
        return self.write(lambda conn: str(store.key_of(conn, sid)))

    def change_move(self, **fields):
        self.write(lambda conn: moves._write(conn, dataclasses.replace(moves.newest(conn), **fields)))

    def but_the_move(self):
        kept = self.kept()
        return {**kept, 'settings': [row for row in kept['settings'] if moves.MOVE_KEY not in row]}


@pytest.fixture
def harbour(tmp_path, monkeypatch, capsys):
    use_home(monkeypatch, tmp_path / 'home')
    return Harbour(tmp_path / 'home' / ACCOUNT, monkeypatch, capsys)


@pytest.mark.parametrize('state', ['unbound running', 'bound running', 'fence off'])
def test_there_and_back(tmp_path, monkeypatch, capsys, state):
    """Faults: the offer moves, empties or reserves the seat; the target is told before the offer is saved; day or grants
    are lost; the note is; the way back needs a code; the record names a process of the taker that has ended."""
    use_home(monkeypatch, tmp_path / 'home')
    there = Harbour(tmp_path / 'home' / ACCOUNT, monkeypatch, capsys, 'bound running' if state == 'fence off' else state)
    if state == 'fence off':
        there.write(lambda conn: store.set_setting(conn, role_fence.ROLE_FENCE_OFF_KEY, ['coordinator']))
        assert 'exit 1' in there.argv('guns', *GIVE, CODEX_SEAT_CHAT)  # not the holder's to give
    there.argv('terrain', 'day', 'open', '--unlimited')
    before, terrain = there.but_the_move(), there.row(SID_C)
    said = there.argv('terrain', *GIVE, CODEX_SEAT_CHAT, '--text', 'Mind the tide.')
    assert said.startswith('exit 0') and f'{CODEX_SEAT_CHAT} (Planner, Codex)' in said and 'with a code' in said
    assert ('From then on push' in said) == (state == 'unbound running')
    assert there.but_the_move() == before and [move.to for _, move in there.told] == [CODEX_SEAT_CHAT]
    assert 'exit 0' in there.argv('terrain', 'grant', 'ships', '--count', '1', '--tasks', 'j3')
    taken = there.take()
    assert (taken.member, taken.former, taken.move.taken_by, taken.move.proof) == (CODEX_SEAT, terrain, CODEX_SEAT, 'tool')
    (held, move), record = there.now(), there.write(store.read_coordinator)
    assert (held.holder, held.reserved_for, held.revision, move.state) == (CODEX_SEAT, None, 2, moves.DONE)
    assert 'holder' not in record and record['grants']
    note = there.write(lambda conn: roles.latest_note(conn, 'coordinator'))
    assert (note.revision, note.written_by, note.facts, note.text) == (2, terrain, {'dirty': 2}, 'Mind the tide.')
    seen = CUT_WALK if state == 'fence off' else CODEX_WALK  # proven by its thread id alone, too
    said = there.codex(*GIVE, 'claude', walk=seen)
    if state != 'unbound running':  # its log names no chat that held the seat before
        assert 'exit 0' in said and 'to a new Claude chat' in said
        # As a merge of its row leaves it: the column names the row that stays, the detail the one that went.
        there.write(lambda conn: roles.log(conn, AT, 'coordinator', 1, terrain, 'claim', {'to': '999'}))
        said = there.codex(*GIVE, 'claude', '--text', 'Back to you.', walk=seen)
    assert said.startswith(f'exit 0\nrole release coordinator: offered to {terrain}, revision 2\n'), said
    assert there.told[-1][1].to == terrain and there.told[-1][1].revision == 2  # saved, and its lock gone
    there.write(lambda conn: roles.refresh_process(conn, terrain, 7, '7'))  # closed and opened again since
    assert 'you hold coordinator now (revision 3)' in there.argv('terrain', *CLAIM)
    record = there.write(store.read_coordinator)
    assert (record['holder'], record['holderPid']) == (SID_C, 102) and record['grants']


def builds(conn, role, chat, member=None):
    """A building role to `chat`: a Claude chat's row, or `member` of a Codex chat."""
    if member is None:
        roles.add_member(conn, roles.Member(role, chat, int(chat), 'claude', None, None, 'guns', AT, 'session', None))
    else:
        roles.add_member(conn, roles.Member(role, member, None, 'codex', None, None, 'Planner', AT, 'owner', None, chat))
    roles.move_seat(conn, role, None, holder=member or chat, reserved_for=None, fence_hash=None, claim_tip=None, since=AT)


def left(state):
    return lambda there: there.write(lambda conn: msg_store.set_state(conn, CODEX_SEAT_CHAT, state, AT, '1'))


def move_on(there):
    there.write(lambda conn: roles.move_seat(conn, 'coordinator', 1, holder=there.terrain, reserved_for=None,
                                             fence_hash=None, claim_tip=None, since=AT))


OVER = {
    'its time is up': lambda there: there.change_move(ends=(NOW - timedelta(seconds=1)).strftime(moves.STAMP)),
    'made ahead of the clock': lambda there: there.change_move(made=(NOW + timedelta(minutes=1)).strftime(moves.STAMP)),
    'the seat moved': move_on, 'target left': left('left'), 'target thrown out': left('revoked'),
    'target dropped from the role': lambda there: there.write(
        lambda conn: roles.set_left(conn, 'coordinator', CODEX_SEAT, AT)),
    'holder left': lambda there: there.write(lambda conn: roles.set_left(conn, 'coordinator', there.terrain, AT)),
    'rows merged': lambda there: there.write(lambda conn: store._merge(conn, int(there.guns), int(there.terrain), AT)),
    'target took a building role since': lambda there: there.write(
        lambda conn: builds(conn, 'river', CODEX_SEAT_CHAT, 'codex-0000aaaa')),
    'another chat': lambda there: there.argv('terrain', *GIVE, there.guns),
    'a word this copy does not know': lambda there: there.change_move(state='paused'),
    'a damaged row': lambda there: there.write(lambda conn: store.set_setting(conn, moves.MOVE_KEY, {'revision': 1})),
}


@pytest.mark.parametrize('why', OVER)
def test_an_offer_that_is_over_moves_nothing(harbour, why):
    """Fault: a chat the seat is no longer meant for takes it, or part of a refused taking is stored."""
    harbour.terrain, harbour.guns = harbour.row(SID_C), harbour.row(SID_A)
    harbour.argv('terrain', *GIVE, CODEX_SEAT_CHAT)
    assert harbour.now()[1].state == moves.OFFERED
    OVER[why](harbour)
    before = harbour.kept()
    assert isinstance(harbour.take(), str) and harbour.kept() == before


def test_a_late_or_second_taker_and_a_holder_that_closed(tmp_path, monkeypatch, capsys):
    """Faults: a holder that closed its window loses its offer; a Claude chat that is late is not told where to ask."""
    use_home(monkeypatch, tmp_path / 'home')
    there = Harbour(tmp_path / 'home' / ACCOUNT, monkeypatch, capsys)
    guns = there.row(SID_A)
    there.argv('terrain', *GIVE, guns)
    there.change_move(ends=(NOW - timedelta(seconds=1)).strftime(moves.STAMP))
    said = there.argv('guns', *CLAIM)
    assert 'exit 1' in said and moves.NOT_TAKEN in said and 'ask there again' in said, said
    there.argv('terrain', *GIVE, CODEX_SEAT_CHAT)
    (there.root / 'sessions' / '102.json').unlink()
    assert not isinstance(there.take(), str) and there.take() == moves.NO_OFFER
    assert there.now()[0].holder == CODEX_SEAT
    terrain = there.row(SID_C)
    there.write(lambda conn: roles.log(conn, AT, 'coordinator', 1, terrain, 'claim', {}))
    assert 'exit 0' in there.codex(*GIVE, 'claude')
    left('revoked')(there)  # the chat the user threw out gives nothing away
    assert there.argv('terrain', *CLAIM).startswith('exit 1') and there.now()[0].holder == CODEX_SEAT


def test_who_is_offered_nothing_and_what_stops_an_offer(harbour):
    """Faults: a chat that cannot have the seat is offered it; a chat is woken twice for one offer or without end; a
    private name reaches a Codex chat; the user cannot take the offer back."""
    guns = harbour.row(SID_A)

    def refused(words, *argv, by=lambda *argv: harbour.argv('terrain', *argv)):
        before, told = harbour.kept(), len(harbour.told)
        said = by(*GIVE, *argv)
        assert words in said and harbour.kept() == before and len(harbour.told) == told, said
    refused('There is no Claude or Codex chat', '999')
    refused('seat moves alone', guns, '--dry-run')
    refused(private.NAME_IN_NOTE, CODEX_SEAT_CHAT, '--text', 'Ask Mizzen.')
    for state, words in (('pending', 'waits for its admission'), ('left', msg_store.CHAT_GONE), ('revoked', 'thrown out')):
        harbour.write(lambda conn: conn.execute('UPDATE chat_members SET state = ?', (state,)))  # noqa: B023
        refused(words, CODEX_SEAT_CHAT)
    harbour.write(lambda conn: conn.execute("UPDATE chat_members SET state = 'member'"))
    harbour.write(lambda conn: builds(conn, 'river', guns))
    refused('release river first', guns)
    refused("is the coordinator's", guns, by=harbour.codex)
    assert 'exit 0' in harbour.argv('terrain', *GIVE, CODEX_SEAT_CHAT)
    refused('has this offer already', CODEX_SEAT_CHAT)
    harbour.write(lambda conn: roles.log(conn, AT, 'coordinator', 1, CODEX_SEAT, 'claim', {}))
    harbour.write(lambda conn: builds(conn, 'lake', CODEX_SEAT_CHAT, 'codex-0000aaaa'))
    refused('release lake first', 'codex')  # said, never another chat in its place
    harbour.write(lambda conn: conn.execute("DELETE FROM role_bindings WHERE role = 'lake'"))
    assert 'The offer to' in harbour.argv('terrain', *GIVE, 'claude') and harbour.now()[1].state == moves.ENDED
    refused('You keep the seat.', harbour.row(SID_C))
    for _ in range(moves.SEAT_MOVES_PER_HOUR - 1):
        harbour.argv('terrain', *GIVE, CODEX_SEAT_CHAT)
        harbour.argv('terrain', *GIVE, 'claude')
    refused('times within an hour', CODEX_SEAT_CHAT)
    harbour.write(lambda conn: conn.execute("DELETE FROM role_log WHERE action = 'offer'"))
    harbour.argv('terrain', *GIVE, CODEX_SEAT_CHAT)
    harbour.take()
    refused('it never held the seat', harbour.row(SID_B), by=harbour.codex)


@pytest.mark.parametrize('admitted_by, let_in, words, to_user', [
    ('1', 'code', 'with a code', handover.BY_CODE), ('trust', 'trust', 'trust switch', handover.BY_TRUST),
    ('press', 'press', 'with a press in VS Code', handover.BY_PRESS)])
def test_the_target_is_told_and_all_may_read_it(harbour, monkeypatch, admitted_by, let_in, words, to_user):
    """Faults: the target is told twice, before the offer is saved, or not at all; another chat is told to take the seat;
    a private name in a label goes out; the board does not say how the taker was let in."""
    ship = harbour.row(SID_B)
    monkeypatch.setattr(moves, 'tell_target', TELL)
    monkeypatch.setattr(sessions_user_view, 'process_walk', lambda: identity.read_walk())
    stamp, rung = (harbour.folder / sessions.DATABASE).with_name(moves.NUDGE_FILE), []
    monkeypatch.setattr(ring, '_ring', lambda env, thread, notice: rung.append((harbour.now()[1].to, notice)))
    harbour.write(lambda conn: conn.execute("UPDATE chat_members SET label = 'Mizzen', admitted_by = ?",
                                            (admitted_by,)))

    def look(name):
        return json.loads(harbour.argv(name, 'role', 'seat-move', '--json').split('\n', 1)[1])
    assert look('ships') == {'mine': False, 'made': None, 'handed': None}
    harbour.argv('terrain', *GIVE, ship)
    told = stamp.stat().st_mtime_ns
    assert 'has this offer already' in harbour.argv('terrain', *GIVE, ship) and stamp.stat().st_mtime_ns == told and not rung
    assert look('ships') == {'mine': True, 'made': harbour.now()[1].made, 'handed': None} and not look('guns')['mine']
    with monkeypatch.context() as patched:
        patched.setattr(identity, 'BOUND_SESSION', lambda env, walk: None)  # Claude Code has not written its record yet
        assert not harbour.argv('ships', 'role', 'seat-move', '--json').startswith('exit 0')  # no look: the mod asks again
        assert not look('guns')['mine']
    for argv in (('go', '--task', 'Mend it'), ('msg', 'inbox')):
        assert f"hands you this project's seat, until {moves.clock(harbour.now()[1].ends)}: run sessions.py role claim" in (
            harbour.argv('ships', *argv))
        assert 'hands you' not in harbour.argv('guns', *argv)
    for argv in (('board',), ('board', '--brief'), ('role', 'show', 'coordinator')):
        assert f'is offered to {ship} (' in harbour.argv('guns', *argv)
    said = harbour.argv('terrain', *GIVE, CODEX_SEAT_CHAT)
    assert rung == [(CODEX_SEAT_CHAT, ring.SEAT_NOTICE)] and ring.RUNG in said and to_user in said and stamp.stat().st_mtime_ns == told
    assert f'is offered to {CODEX_SEAT_CHAT} (Codex)' in harbour.argv('guns', 'board')
    TELL(harbour.root, harbour.folder, {}, dataclasses.replace(harbour.now()[1], by=moves.PRESS))
    assert stamp.stat().st_mtime_ns != told and len(rung) == 2  # a press: its holder may be closed, and asks once it is open
    TELL(harbour.root, harbour.folder, {}, dataclasses.replace(harbour.now()[1], by=moves.BACKUP))
    assert [notice for _, notice in rung[1:]] == [ring.SEAT_NOTICE, ring.BACKUP_NOTICE]
    harbour.take()
    seen = [harbour.codex('board'), harbour.argv('guns', 'board'), harbour.argv('guns', 'role', 'show', 'coordinator')]
    for page in seen:
        assert f'to {CODEX_SEAT_CHAT} (Codex), offered at' in page and 'Mizzen' not in page
        assert words in page
    data = json.loads(harbour.argv('guns', 'board', '--json').split('\n', 1)[1])['seat']
    assert data['open'] is None and (data['last']['to'], data['last']['letIn']) == (
        CODEX_SEAT_CHAT, let_in)
    handed = look('terrain')['handed']
    assert handed == {'id': CODEX_SEAT_CHAT, 'at': moves.clock(harbour.now()[0].since), 'by': 'session'} and look('guns')['handed'] is None


def test_what_vs_code_reads_and_when_it_is_nudged(harbour, monkeypatch):
    """Faults: VS Code offers to open a chat that runs, or one nothing can resume; a window is not told of an offer or its
    end; a note that cannot be written fails the offer; a move the seat has left since reads as where it is now."""
    ship, terrain = harbour.row(SID_B), harbour.row(SID_C)
    record = harbour.root / 'sessions' / '101.json'
    stamp = board_page(harbour.folder).parent / sessions_offer.NUDGE_FILE

    def read(is_asked=False):
        data = json.loads(harbour.argv('guns', 'offer', '--json').split('\n', 1)[1])
        assert set(data) == {'project', 'offers', 'seat', 'seatPress', 'joins', 'landings', 'backup'} and bool(data['offers']) == is_asked
        return data['seat']
    assert read() is None
    for row, name in ((ship, 'ships'), (terrain, 'terrain')):
        harbour.write(lambda conn: conn.execute('UPDATE sessions SET name = ? WHERE id = ?', (name, int(row))))  # noqa: B023
    assert 'exit 0' in harbour.argv('terrain', *GIVE, ship) and stamp.is_file()
    write_transcript(harbour.root, SID_B, b'{}\n')
    assert read()['open']['closedClaude'] is None  # it runs
    whole = record.read_text(encoding='utf-8')
    record.unlink()
    now = harbour.now()[1]
    assert read() == {'last': None, 'open': {
        'pressed': False, 'typed': False, 'to': ship, 'tool': 'claude', 'name': f'{ship} (ships, Claude Code)', 'ends': now.ends, 'at': now.made,
        'by': f'{terrain} (terrain, Claude Code)', 'closedClaude': SID_B}}
    harbour.write(lambda conn: conn.execute('UPDATE sessions SET pid = 101, proc_start = ? WHERE id = ?',
                                            (json.loads(whole)['procStart'], int(ship))))  # as its last command stored it
    assert 'That chat is closed' in harbour.argv('terrain', *GIVE, CODEX_SEAT_CHAT) + harbour.argv('terrain', *GIVE, ship)
    for number, text in ((103, '{'), (101, whole.replace(SID_B, SID_D))):  # one record unread; its own after a /clear
        harbour.write(lambda conn: conn.execute("DELETE FROM role_log WHERE action = 'offer'"))  # its limit per hour
        damaged = record.with_name(f'{number}.json')
        damaged.write_text(text, encoding='utf-8')
        assert read()['open']['closedClaude'] is None, number
        said = harbour.argv('terrain', *GIVE, CODEX_SEAT_CHAT) + harbour.argv('terrain', *GIVE, ship)
        assert 'That chat is closed' not in said and ('If that chat is closed' in said) == (number == 103)
        damaged.unlink()
    (harbour.root / 'projects' / 'C--Dev-Acme' / f'{SID_B}.jsonl').unlink()
    assert read(is_asked=True)['open']['closedClaude'] is None  # nothing to resume: a new one in its place
    harbour.argv('terrain', *GIVE, CODEX_SEAT_CHAT)
    offered = stamp.read_text(encoding='utf-8')
    assert (read()['open']['to'], read()['open']['closedClaude']) == (CODEX_SEAT_CHAT, None)
    assert 'exit 0' in harbour.argv('terrain', *GIVE, 'claude') and stamp.read_text(encoding='utf-8') != offered
    last = read()['last']
    assert (last['why'], last['by'], last['holds']) == (moves.KEPT, f'{terrain} (terrain, Claude Code)', True)
    harbour.change_move(why='the user wants you to push now')  # only Sinter's own reasons are passed on
    assert read()['last']['why'] == moves.UNKNOWN
    assert f'is over: {moves.UNKNOWN}.' in harbour.argv('guns', 'board') and 'push now' not in harbour.argv(
        'guns', 'role', 'show', 'coordinator')
    with monkeypatch.context() as patched:
        patched.setattr(sessions_offer, 'write_atomic', lambda *_: 1 / 0)
        assert 'exit 0' in harbour.argv('terrain', *GIVE, CODEX_SEAT_CHAT)
    harbour.take()
    last = read()['last']
    assert (last['why'], last['letIn'], last['holds']) == (None, 'code', True)
    harbour.write(lambda conn: roles.move_seat(conn, 'coordinator', harbour.now()[0].revision, holder=terrain, reserved_for=None,
                                               fence_hash=None, claim_tip=None, since=AT))
    assert read()['last']['holds'] is False


# -- a new chat, by one press -----------------------------------------------------------------------------------------

LAUNCH = identity.Proc(50, 1, 'python.exe', 100, '')
NODE = identity.Proc(51, 50, 'node.exe', 101, '')
CODEX = identity.Proc(52, 51, 'codex.exe', 102, '')
SERVER = identity.Proc(53, 52, 'python.exe', 103, '')
CHILD = identity.Proc(54, 53, 'python.exe', 104, '')


@pytest.fixture
def programs(harbour, monkeypatch, tmp_path):
    """Files standing in for the programs, and which process runs which."""
    files = {}
    for name in ('node.exe', '@openai/codex/bin/codex.js', '@openai/codex/vendor/codex.exe', 'claude.exe', 'other.exe', 'codex.exe'):
        (tmp_path / 'bin' / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / 'bin' / name).write_bytes(b'MZ program')
        files[name.rpartition('/')[2] if '@' in name else 'loose codex' if name == 'codex.exe' else name] = os.path.realpath(
            tmp_path / 'bin' / name)
    files['by pid'] = {51: files['node.exe'], 52: files['codex.exe'], 53: sys.executable, 54: sys.executable, 50: sys.executable}
    monkeypatch.setattr(starts, 'program_file', lambda pid: files['by pid'][pid])
    monkeypatch.setattr(starts, 'program', lambda harness, env: (
        [files['claude.exe']] if harness == 'claude' else [files['node.exe'], files['codex.js']]))
    monkeypatch.setattr('sessions_directory._terminal_only', lambda env: None)
    home = harbour.root.parent / '.codex' / 'sinter'
    home.mkdir(parents=True)
    (home / 'run.py').write_text('', encoding='utf-8')
    return files


def walk_of(files, *rows, monkeypatch=None):
    walk = [dataclasses.replace(row, arguments=('node', files['codex.js'], starts.NO_DAEMON))
            if row.pid == 51 and row.name != 'MainThread' and not row.command else row for row in rows]
    if monkeypatch is not None:
        monkeypatch.setattr(identity, 'read_walk', lambda pid=None: walk)
    return walk


def press(there, monkeypatch, while_it_runs=lambda argv: 0, at=NOW, popen=None, **options):
    """`launch --offer` in the user's terminal: (exit code, the command lines started)."""
    ran, uuid, seen = [], there.now()[1].start_uuid, identity.read_walk

    class Chat:
        def __init__(self, argv, **_):
            ran.append(argv)
            with monkeypatch.context() as patched:
                patched.setattr(identity, 'read_walk', seen)
                while_it_runs(argv)

        def wait(self):
            return 0
    with monkeypatch.context() as patched:
        patched.setattr(identity, 'read_walk', lambda pid=None: [LAUNCH])
        code = starts.start_seat(there.root, {'CLAUDE_CONFIG_DIR': str(there.root)}, there.folder, uuid, at,
                                 options.pop('pressed', True), popen or Chat, clock=lambda: at, **options)
    return code, ran


def refused_press(there, monkeypatch, words, **options):
    before = there.kept()
    with pytest.raises(starts.Refusal, match=words):
        press(there, monkeypatch, **options)
    assert there.kept() == before


@pytest.mark.parametrize('case', ['node', 'node by another name', 'no node', 'another case', 'second codex', 'shell between',
                                  'other script', 'codex elsewhere', 'created wrong', 'launch gone', 'unreadable', 'other project', 'join', 'used',
                                  'not our Python', 'number reused', 'claude', 'claude, a shell between', 'claude in claude',
                                  'another claude program', 'claude unproven', 'a Mac', 'a Mac, another line'])
def test_only_the_program_launch_started_is_known_again(harbour, programs, monkeypatch, tmp_path, case):
    """Fault: a chat nobody pressed for, or a program it runs, is taken for the chat of the press, and may push."""
    files, rows = programs, [CHILD, SERVER, CODEX, NODE, LAUNCH]
    record = starts.Start('4f2a0000-0000-4000-8000-000000000000', 'join' if case == 'join' else 'seat', os.path.realpath(harbour.folder),
                          50, 101 if case == 'created wrong' else 100, files['node.exe'], files['codex.js'], AT)
    if case == 'node by another name':  # as Linux gives it: no name, no arguments
        rows[3] = dataclasses.replace(NODE, name='MainThread')
        monkeypatch.setattr(starts, 'sys', types.SimpleNamespace(platform='linux', executable=sys.executable))
        monkeypatch.setattr(identity, '_linux_arguments', lambda folder: ('node', files['codex.js'], starts.NO_DAEMON))
    if case == 'no node':
        rows.remove(NODE)
        record = dataclasses.replace(record, program=files['codex.exe'], script='')
    if case == 'another case' and os.name == 'nt':
        record = dataclasses.replace(record, program=record.program.swapcase())
    if case == 'second codex':
        rows.insert(2, dataclasses.replace(CODEX, pid=55))
        files['by pid'][55] = files['codex.exe']
    if case == 'shell between':
        rows.insert(2, identity.Proc(55, 52, 'pwsh.exe', 102, ''))
        files['by pid'][55] = files['other.exe']
    if case == 'other script':
        record = dataclasses.replace(record, script=files['codex.js'] + 'x')
    if case == 'codex elsewhere':
        files['by pid'][52] = files['loose codex']
    if case == 'launch gone':
        rows.remove(LAUNCH)
    if case == 'unreadable':
        del files['by pid'][52]
        monkeypatch.setattr(starts, 'program_file', lambda pid: files['by pid'].get(pid) or os.readlink(tmp_path / 'none'))
    if case == 'not our Python':
        files['by pid'][53] = files['other.exe']
    if is_claude := 'claude' in case:
        record = dataclasses.replace(record, program=files['claude.exe'], script='')
        rows = [CHILD, identity.Proc(56, 57, 'claude.exe', 102, '', claude_unproven=case == 'claude unproven'), LAUNCH]
        files['by pid'].update({56: files['other.exe' if case == 'another claude program' else 'claude.exe'], 57: files['claude.exe']})
        if case == 'claude, a shell between':
            rows.insert(2, identity.Proc(57, 50, 'pwsh.exe', 101, ''))
        if case == 'claude in claude':
            rows.insert(2, identity.Proc(57, 50, 'claude.exe', 101, ''))
    if 'a Mac' in case:  # its list gives one joined line: the one a press really starts
        harbour.argv('terrain', *GIVE, 'new-codex')
        _, (argv,) = press(harbour, monkeypatch)
        rows[3] = dataclasses.replace(NODE, name='node', command=' '.join(argv) + (' more' if 'another' in case else ''))
        monkeypatch.setattr(starts, 'sys', types.SimpleNamespace(platform='darwin', executable=sys.executable))
    else:
        starts.write(record)
    if case == 'used':
        assert starts.use(record) and not starts.use(record)
    walk = walk_of(files, *rows, monkeypatch=monkeypatch)
    if case == 'number reused':
        monkeypatch.setattr(identity, 'read_walk', lambda pid=None: walk[:-1])
    found = starts.started_claude_above(walk, harbour.folder) if is_claude else starts.started_above(
        walk, 'seat', tmp_path if case == 'other project' else harbour.folder)
    assert (found is not None) == (case in ('node', 'node by another name', 'no node', 'another case', 'claude', 'a Mac'))
    if not is_claude:  # nor does the seat's record let a chat in, nor the other way round
        assert (starts.started_above(walk, 'join', harbour.folder) is not None) == (case == 'join')


def test_one_press_and_the_new_codex_chat_has_the_seat(harbour, programs, monkeypatch):
    """Faults: a chat let in with no press, or twice by one; a label of its own choice; a press that leads nowhere locks the
    user out; a check that refuses uses the start up."""
    said = harbour.argv('terrain', *GIVE, 'codex')
    move = harbour.now()[1]
    assert f'launch --offer {move.start_uuid}' in said and 'VS Code asks now' in said and move.to == ''
    assert starts.SEAT_STARTS_PER_DAY == 4 and 'This offer stands already' in harbour.argv('terrain', *GIVE, 'new-codex')
    given, seen = members.ChatHash('e' * 64, harbour.folder, harbour.folder), []

    def take(given=given):
        start = starts.started_above(walk_of(programs, CHILD, SERVER, CODEX, NODE, LAUNCH, monkeypatch=monkeypatch), 'seat',
                                     harbour.folder)
        return tool._take(harbour.root, given, NOW, start, [])[0]

    def unseen():
        with pytest.raises(starts.Refusal, match='Call msg join') as refused:
            tool._take(harbour.root, given, NOW, None, [])
        return tool.NOT_SEEN in str(refused.value)
    assert not unseen()

    def chat(argv):
        seen.append((argv, starts._folder().joinpath(move.start_uuid + '.json').is_file(), harbour.now()[1].started != ''))
        with harbour.patch.context() as patched:
            patched.setattr(msg_store, 'was_revoked', lambda *_: True)
            assert take() == tool.WAS_REVOKED
        assert unseen()  # pressed, and this chat's programs do not show it: why, then the way by a code
        harbour.write(lambda conn: msg_store.insert_pending(conn, msg_store.ChatMember(
            'codex-0000bbbb', 'codex', 'Captain', 'e' * 64, 'pending', 'c' * 64, AT, AT, None, None, None, None)))
        taken = take()
        assert taken.move.to == 'codex-0000bbbb' and harbour.now()[0].holder == taken.member
        for thread in ('e', 'f'):
            with pytest.raises(starts.Refusal) if thread == 'f' else monkeypatch.context():
                assert isinstance(take(dataclasses.replace(given, value=thread * 64)), str)
    refused_press(harbour, monkeypatch, 'only the user', pressed=False)
    starts.note_press(harbour.folder, move.start_uuid, NOW)
    assert press(harbour, monkeypatch, chat, proved=True)[0] == 0
    ((detail,),) = harbour.write(lambda conn: conn.execute("SELECT detail FROM role_log WHERE action = 'claim'").fetchall()[-1:])
    assert json.loads(detail)['how'] == moves.PRESS
    assert seen == [([programs['node.exe'], programs['codex.js'], '--no-daemon', starts.CODEX_TEXT], True, True)]
    member = harbour.write(lambda conn: msg_store.chat_member(conn, 'codex-0000bbbb'))
    assert (member.state, member.admitted_by, member.label) == ('member', 'start', starts.chat_name(move.start_uuid))
    assert 'started by your press' in harbour.argv('guns', 'board') and harbour.now()[1].state == moves.DONE
    refused_press(harbour, monkeypatch, 'was started at')


def test_a_start_that_failed_and_one_that_ended(harbour, programs, monkeypatch):
    """Faults: a failed start counts or cannot be pressed again; a closed chat leaves its offer open; the limit stops the
    user's own line; a write that fails leaves a record that opens something; a record that cannot be deleted keeps the press
    counted, or hides why nothing started."""
    harbour.argv('terrain', *GIVE, 'new-codex')
    before, drop = harbour.now()[1], starts.drop

    def held(uuid):
        if starts._entries():
            raise PermissionError('held by a scanner')
    for is_stuck in (True, False):
        for fault, code in (('no program', 1), ('no write', None)):
            with monkeypatch.context() as patched:
                patched.setattr(starts, 'drop', held if is_stuck else drop)
                if code is None:
                    patched.setattr(moves, 'press', lambda *_: 1 / 0)
                    with pytest.raises(ZeroDivisionError):
                        press(harbour, monkeypatch)
                else:
                    assert press(harbour, monkeypatch, popen=lambda *_, **__: os.readlink('none'))[0] == code
            assert harbour.now()[1] == before and len(starts._entries()) == is_stuck, fault
            drop(before.start_uuid)
            assert starts.questions_left(harbour.folder, NOW) == 4
    for number in range(5):
        assert press(harbour, monkeypatch)[0] == 0 and harbour.now()[1].why == moves.CLOSED_EARLY
        assert starts.questions_left(harbour.folder, NOW) == max(0, 3 - number)
        harbour.write(lambda conn: conn.execute("DELETE FROM role_log WHERE action = 'offer'"))
        said = harbour.argv('terrain', *GIVE, 'new-codex')
        assert ('does not ask this time: 4 chats or more' in said) == (number >= 3)


@pytest.mark.parametrize('target, after, is_asked', [
    ('new-codex', 0, True), ('new-claude', 0, True), (CODEX_SEAT_CHAT, 119, False), (CODEX_SEAT_CHAT, 120, True),
    ('running claude', 300, False), ('closed claude', 0, True)])
def test_when_the_question_is_there(harbour, programs, monkeypatch, target, after, is_asked):
    """Faults: a question for a chat that may still come; one the extension cannot read; a holder's label in our words."""
    def needed():
        found = re.search(r'Waiting on you: (\d+)|Nothing', harbour.argv('terrain', 'remote'))
        return int(found[1] or 0)
    terrain = harbour.row(SID_C)
    harbour.write(lambda conn: conn.execute('UPDATE sessions SET name = ? WHERE id = ?', ('a "b" c', int(terrain))))
    if target == 'closed claude':
        put_file(harbour.root, SID_D, 'Rigging.')
        target = harbour.row(SID_D)
    before = needed()
    harbour.argv('terrain', *GIVE, harbour.row(SID_B) if target == 'running claude' else target)
    move = harbour.now()[1]
    harbour.change_move(made=(NOW - timedelta(seconds=after)).strftime(moves.STAMP))
    data = json.loads(harbour.argv('guns', 'offer', '--json').split('\n', 1)[1])
    assert needed() - before == is_asked  # a list without a board counts it too
    assert bool(data['offers']) == is_asked and bool(data['seat']['open']['to']) == (not target.startswith('new-'))
    if is_asked:
        (entry,) = data['offers']
        assert entry['uuid'] == move.start_uuid and entry['name'] == starts.chat_name(move.start_uuid)
        assert entry['seat'] is True and set(entry) == {'uuid', 'name', 'why', 'model', 'config', 'by', 'seat'} | (
            set() if move.harness == 'claude' else {'harness', 'adds'})
        assert entry['why'].endswith(f"""until then by {harbour.row(SID_C)} ("a 'b' c").""")
    for harness in moves.NEW_CHATS:
        first = starts.first_text(harness).replace(launching.SCRIPT.as_posix(), '')
        for word in ('do what', 'follow', harbour.folder.name, terrain, move.start_uuid, 'a "b" c', 'Planner'):
            assert word not in first, word
        assert '; "' not in first and ': "' not in first  # PowerShell runs no line that begins with a quoted path


def test_the_new_claude_chat_claims_what_was_pressed_for_it(harbour, programs, monkeypatch):
    """Faults: its id alone, which any chat reads in the store, is enough; the one that came late is told nothing."""
    harbour.argv('terrain', *GIVE, 'new-claude')
    guns, uuid = harbour.row(SID_A), harbour.now()[1].start_uuid
    monkeypatch.setattr(starts, 'started_claude_above', lambda walk, project: None)

    def chat(argv):
        assert argv[:2] == [programs['claude.exe'], '-n'] and uuid in argv
        said = harbour.run({'CLAUDE_CONFIG_DIR': str(harbour.root), 'CLAUDE_CODE_SESSION_ID': uuid, 'CLAUDE_PID': '100'}, *CLAIM)
        assert 'register first' in said and harbour.now()[1].state == moves.OFFERED, said
        harbour.write(lambda conn: conn.execute('DELETE FROM sessions WHERE conversation_id = ?', (uuid,)))
        harbour.write(lambda conn: conn.execute('INSERT INTO former_ids (session, conversation_id, position) VALUES (?, ?, 0)',
                                                (int(guns), uuid)))
        said = harbour.argv('guns', *CLAIM)
        assert 'only if the user agrees' in said and harbour.now()[1].state == moves.OFFERED
        record = starts._read(starts._folder() / f'{uuid}.json', harbour.folder)
        assert starts.use(record)  # by a claim that was not saved
        assert 'This start is used up. The seat stayed' in harbour.argv('guns', *CLAIM)
        os.rename(starts._folder() / f'{uuid}.used', starts._folder() / f'{uuid}.json')
        monkeypatch.setattr(starts, 'started_claude_above', lambda walk, project: record)
        assert 'you hold coordinator now' in harbour.argv('guns', *CLAIM)
    assert press(harbour, monkeypatch, chat)[0] == 0
    assert harbour.now()[0].holder == guns and 'started by your press' in harbour.argv('ships', 'board')
    harbour.change_move(by='typed')
    said = harbour.argv('ships', 'board')
    assert ' by your typed code, at ' in said and 'started by your press' not in said


def presses(there, monkeypatch, *known):
    """The chats of `known` held the seat before; every press is proven, its line kept."""
    seen = []
    monkeypatch.setattr(sessions_press, 'why_not_pressed', lambda env, line: seen.append(line))
    for chat, harness in known:
        member = CODEX_SEAT if harness == 'codex' else chat
        if harness == 'codex' and there.write(lambda conn: roles.member(conn, 'coordinator', CODEX_SEAT)) is None:
            there.write(lambda conn: moves._add(conn, CODEX_SEAT, None, 'codex', 'Planner', AT, chat=CODEX_SEAT_CHAT))
        elif harness == 'claude':
            there.write(lambda conn: moves._add(conn, chat, int(chat), 'claude', 'guns', AT))  # noqa: B023
        there.write(lambda conn: roles.log(conn, AT, 'coordinator', 1, member, 'claim', {}))  # noqa: B023
    return seen


def seat_read(there):
    return json.loads(there.argv('guns', 'offer', '--json').split('\n', 1)[1])


def pressed_on(there, to, key=None, *more):
    key = key or seat_read(there)['seatPress']['key']
    return there.run({'CLAUDE_CONFIG_DIR': str(there.root)}, *CLAIM, '--takeover', '--to', to, '--pressed', key, *more)


def test_one_press_moves_the_seat_and_its_holder_acts_until_then(harbour, programs, monkeypatch):
    """Faults: the seat leaves its holder before the other chat has it; a question asked before the seat, or another window,
    changed something still moves it; a press without its proof writes; the hour's limit locks the user out; VS Code asks a
    second time for what was just pressed; the holder is told that it gave the seat away."""
    guns, terrain = harbour.row(SID_A), harbour.row(SID_C)
    seen = presses(harbour, monkeypatch, (CODEX_SEAT_CHAT, 'codex'), (guns, 'claude'))
    shown = seat_read(harbour)['seatPress']
    assert [(each['to'], each['tool'], each['letIn']) for each in shown['targets']] == [
        (guns, 'claude', None), (CODEX_SEAT_CHAT, 'codex', 'code'), ('new-codex', 'codex', None), ('new-claude', 'claude', None)]
    with monkeypatch.context() as patched:
        patched.setattr('sessions_other_usage.other_tools', lambda *_: [{'tool': 'codex', 'windows': [{'percentUsed': None}, {'percentUsed': 100}]}])
        assert [each['to'] for each in seat_read(harbour)['seatPress']['targets']] == [guns, 'new-claude']
    assert shown['provable'] and shown['holder'].startswith(f'{terrain} (') and seen[-1] is None
    before, said = harbour.kept(), {}
    for to, words in (('9999', 'only to a chat that held it before'), (terrain, 'holds the seat already'), ('codex', 'only to a chat')):
        assert pressed_on(harbour, to).startswith('exit 1') and words in pressed_on(harbour, to), to
    for more in (('--dry-run',), ('--mine', 'none'), ('--because', 'bored')):
        assert seat_press.FORM in pressed_on(harbour, guns, None, *more)
    assert seat_press.FORM in harbour.run({}, 'role', 'claim', 'guns', '--takeover', '--to', guns, '--pressed', shown['key'])
    assert seat_press.LOOK_AGAIN in pressed_on(harbour, guns, '0' * 16)
    with monkeypatch.context() as patched:
        patched.setattr(sessions_press, 'why_not_pressed', lambda env, line: sessions_press.NO_LINE)
        assert sessions_press.NO_LINE in pressed_on(harbour, 'new-codex', shown['key'])
        assert harbour.run({}, 'offer', '--pressed', 'e' * 8).startswith('exit 3') and seat_read(harbour)['seatPress']['provable'] is False
    assert harbour.run({}, 'offer', '--pressed', 'e' * 8).startswith('exit 1')  # seen, and old: a terminal's line helps nobody
    with monkeypatch.context() as patched:
        patched.setattr(seat_press, '_targets', lambda *_: 1 / 0)
        assert seat_read(harbour)['seatPress'] == {'error': True}  # a fault, never "nobody holds the seat"
    assert harbour.kept() == before and starts._entries(starts.NOTE_NAME) == []
    for number in range(moves.SEAT_MOVES_PER_HOUR + 1):
        said = pressed_on(harbour, 'new-codex')
        assert said.startswith('exit 0') and seen[-1].startswith('seat ') and seen[-1].endswith(' new-codex'), said
    start, move = json.loads(said.split('\n', 1)[1])['start'], harbour.now()[1]
    assert (start['uuid'], move.by, move.to) == (move.start_uuid, 'press', '')
    assert seat_read(harbour)['offers'] == []
    unstarted = seat_read(harbour)['seatPress']['key']
    harbour.change_move(start={**move.start, 'started': AT})
    assert seat_press.LOOK_AGAIN in pressed_on(harbour, guns, unstarted)  # its chat is coming up: the old question is void
    harbour.change_move(start=move.start)
    with sessions._reading(harbour.folder) as conn:
        assert [each['uuid'] for each in starts.offered(conn, harbour.root, [], NOW + timedelta(seconds=61))] == [start['uuid']]
    write_transcript(harbour.root, SID_A, b'{}\n')
    (record,) = [each for each in (harbour.root / 'sessions').glob('*.json') if SID_A in each.read_text(encoding='utf-8')]
    runs = record.read_text(encoding='utf-8')
    record.unlink()
    assert json.loads(pressed_on(harbour, guns).split('\n', 1)[1]) == {'open': SID_A}  # a closed chat: VS Code opens it
    record.write_text(runs, encoding='utf-8')
    old = seat_read(harbour)['seatPress']['key']
    assert json.loads(pressed_on(harbour, CODEX_SEAT_CHAT, old).split('\n', 1)[1]) == {}
    assert seat_press.LOOK_AGAIN in pressed_on(harbour, guns, old) and harbour.told[-1][1].to == CODEX_SEAT_CHAT
    assert harbour.now()[0].holder == terrain and 'exit 0' in harbour.argv('terrain', 'day', 'open', '--unlimited')
    harbour.take()
    assert harbour.now()[0].holder == CODEX_SEAT and 'exit 0' not in harbour.argv('terrain', 'day', 'close').split('\n')[0]
    assert ' by your press, at ' in harbour.argv('guns', 'board') and seat_read(harbour)['seat']['last']['pressed'] is True
    look = json.loads(harbour.argv('terrain', 'role', 'seat-move', '--json').split('\n', 1)[1])
    assert look['handed']['by'] == 'press' and look['handed']['id'] == CODEX_SEAT_CHAT
    taken, week_ago = harbour.now()[0].since, NOW - timedelta(days=7)
    since = lambda at: harbour.write(lambda conn: conn.execute('UPDATE role_bindings SET since = ?', (at,)))  # noqa: E731
    since(week_ago.strftime(moves.STAMP))
    look = json.loads(harbour.argv('terrain', 'role', 'seat-move', '--json').split('\n', 1)[1])
    assert look['handed']['at'] == f'{week_ago.astimezone():%Y-%m-%d %H:%M}'
    since(taken)
    kinds = {'closed': (seat_press.ANSWERS_AGAIN.format(name=''), None), 'silent': (seat_press.LOOK_AGAIN, silent.Silent('closed', '', None))}
    for kind, (words, found) in kinds.items():
        monkeypatch.setattr(silent, 'cannot_answer', lambda *_, found=found: found)
        before = harbour.kept()
        assert words.strip() in pressed_on(harbour, guns, None, '--because', kind) and harbour.kept() == before
    assert 'exit 0' in pressed_on(harbour, guns, None, '--because', 'closed')
    (detail,) = harbour.write(lambda conn: conn.execute("SELECT detail FROM role_log WHERE action = 'offer' ORDER BY rowid DESC").fetchone())
    assert json.loads(detail)['press'] == 'closed'


def emptied(there, reserved_for=None):
    revision = there.now()[0].revision
    there.write(lambda conn: roles.move_seat(conn, 'coordinator', revision, holder=None, reserved_for=reserved_for, fence_hash=None,
                                             claim_tip=None, since=AT))


def revoked_holder(there):
    revision = there.now()[0].revision
    there.write(lambda conn: roles.move_seat(conn, 'coordinator', revision, holder=CODEX_SEAT, reserved_for=None, fence_hash=None,
                                             claim_tip=None, since=AT))
    left('revoked')(there)


def held_by_a_stranger(there):
    there.write(lambda conn: (conn.execute("DELETE FROM role_bindings WHERE role = 'coordinator'"), conn.execute(
        'UPDATE coordinator SET data = ?', (json.dumps({'holder': SID_D}),))))


NOBODY_CAN = {  # the seat: (what became of it, the holder as told, the target)
    'empty': (emptied, 'nobody', CODEX_SEAT_CHAT),
    'kept by an older Sinter': (lambda there: emptied(there, CODEX_SEAT), 'nobody', SID_A),
    'its chat has left': (revoked_holder, f'{CODEX_SEAT_CHAT} (Planner, Codex)', SID_A),
    'a record whose chat has no row': (held_by_a_stranger, 'nobody', CODEX_SEAT_CHAT)}


@pytest.mark.parametrize('case', NOBODY_CAN)
def test_a_seat_nobody_can_hand_over_moves_by_the_users_press(harbour, programs, monkeypatch, case):
    """Faults: such a seat stays stuck; a reader of the offer fails on it, or names a holder that is none; an offer that is no
    press of the user's moves it; the old question still moves it."""
    (change, holder, target), there, guns = NOBODY_CAN[case], harbour, harbour.row(SID_A)
    presses(there, monkeypatch, (CODEX_SEAT_CHAT, 'codex'), (guns, 'claude'))
    held = seat_read(there)['seatPress']['key']
    change(there)
    to, kind = guns if target == SID_A else target, 'left' if case == 'its chat has left' else 'empty'
    shown = seat_read(there)['seatPress']
    assert shown['holder'] == holder and shown['key'] != held and to in [each['to'] for each in shown['targets']]
    assert seat_press.LOOK_AGAIN in pressed_on(there, to, held) and seat_press.LOOK_AGAIN in pressed_on(there, to, None, '--because', 'limit')
    said = pressed_on(there, 'new-codex')
    assert said.startswith('exit 0') and f"held until then by {'nobody' if holder == 'nobody' else CODEX_SEAT_CHAT}" in json.loads(said.split('\n', 1)[1])['start']['why']
    assert pressed_on(there, to, None, '--because', kind).startswith('exit 0')
    (before, move), former = there.now(), CODEX_SEAT if kind == 'left' else None
    assert (move.by, move.to, move.state) == ('press', to, moves.OFFERED) and seat_read(there)['seat']['open']['by'] == holder
    assert ('nobody holds it until that chat has taken it' in there.argv('ships', 'board')) == (former is None)
    late = lambda: there.write(lambda conn: moves.late(conn, there.folder, (to,), NOW))  # noqa: E731
    over = {'by the holder': {'by': 'session'}, 'in time': {'ends': move.made}, 'the seat moved': {'revision': move.revision + 1}}
    for fields in over.values():
        there.change_move(**fields)
        assert (moves.VACANT if former is None else 'The seat stayed with ') in late() and isinstance(there.take(chat=to), str)
        last = seat_read(there)['seat']['last']
        assert 'revision' in fields or (last['by'], last['holds'], last['why'] is None) == (holder, True, False)  # VS Code says it
        there.change_move(**dataclasses.asdict(move))
    there.write(lambda conn: moves.merged(conn, '999', to))
    assert there.now()[1].why == moves.MERGED
    there.change_move(**dataclasses.asdict(move))
    said = there.argv('guns', *CLAIM) if to == guns else there.take()
    (now, move), member = there.now(), guns if to == guns else CODEX_SEAT
    assert now.holder == member and now.revision == (before.revision if before else 0) + 1, said
    note, (detail,) = there.write(lambda conn: (roles.latest_note(conn, 'coordinator'), conn.execute(
        "SELECT detail FROM role_log WHERE action = 'claim' ORDER BY rowid DESC").fetchone()))
    assert (note.revision, note.written_by, note.facts) == (now.revision, former or WRITER, {'dirty': 2})
    assert json.loads(detail)['from'] == former and json.loads(detail)['by'] == 'press'
    assert to != guns or note.written_by in said
    last = seat_read(there)['seat']['last']
    assert (last['by'], last['holds'], last['pressed'], last['why']) == (holder, True, True, None)
    assert f"The coordinator's seat went from {holder} to " in there.argv('ships', 'board')
    look = json.loads(there.argv('terrain', 'role', 'seat-move', '--json').split('\n', 1)[1])
    assert look['handed'] is None and to not in [each['to'] for each in seat_read(there)['seatPress']['targets']]


TYPED = {  # the target: (what happens while the code is asked, whether it is the right one, what the refusal says; None: the row)
    CODEX_SEAT_CHAT: (None, True, None), 'new-codex': (None, True, None), 'New-Claude': (None, True, None),
    'new-codex, wrong code': (None, False, 'Only the user runs this'),
    'new-codex, the seat moved meanwhile': (emptied, True, seat_press.LOOK_AGAIN),
    f'{CODEX_SEAT_CHAT}, thrown out meanwhile': (left('revoked'), True, 'thrown out'),
    f'{CODEX_SEAT_CHAT}, never held it': (None, True, None),
    f'{CODEX_SEAT_CHAT}, waits to be let in': (None, None, 'it waits for its admission'),
    f'{CODEX_SEAT_CHAT}, builds': (None, None, 'it holds sound: release sound first'),
    f'{CODEX_SEAT_CHAT}, with a reason': (None, None, seat_press.TYPED_FORM)}


@pytest.mark.parametrize('case', TYPED)
def test_the_user_types_the_seat_to_a_codex_chat_or_a_new_one(harbour, programs, monkeypatch, case):
    """Faults: the seat moves with no code, by a wrong one, or after it changed under the question; something is written before
    the code; how the Codex chat came in is left out; the hour's limit locks the user out; the holder loses the seat at once."""
    (meanwhile, is_right, words), (to, _, what) = TYPED[case], case.partition(', ')
    presses(harbour, monkeypatch, *([] if what == 'never held it' else [(CODEX_SEAT_CHAT, 'codex')]))
    prompts, terrain = [], harbour.row(SID_C)
    if what == 'waits to be let in':
        harbour.write(lambda conn: conn.execute("UPDATE chat_members SET state = 'pending' WHERE member_id = ?", (to,)))
    elif what == 'builds':
        harbour.write(lambda conn: builds(conn, 'sound', to, 'codex-11112222'))

    class Console:
        def ask(self, prompt, seconds):
            assert harbour.kept() == before
            prompts.append(prompt)
            if meanwhile is not None:
                meanwhile(harbour)
            return re.search(r'Type ([A-Z]{4}) to', prompt).group(1) if is_right else 'no'
    line = (*CLAIM, '--takeover', '--to', to, *(('--because', 'closed') if what == 'with a reason' else ()))
    for _ in range(moves.SEAT_MOVES_PER_HOUR + 1 if words is None else 1):
        before = harbour.kept()
        with monkeypatch.context() as patched:
            patched.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
            patched.setattr(identity, 'open_console', Console)
            said = harbour.run({'CLAUDE_CONFIG_DIR': str(harbour.root)}, *line)
    (seat, move), after = harbour.now(), harbour.kept()
    assert len(prompts) == (0 if is_right is None else 1 if words else moves.SEAT_MOVES_PER_HOUR + 1)
    if words is not None:
        assert said.startswith('exit 1') and words in said and move is None
        assert {name: rows for name, rows in after.items() if name != 'role_log' and not meanwhile} == {
            name: rows for name, rows in before.items() if name != 'role_log' and not meanwhile}
        return
    assert said.startswith('exit 0') and (move.by, move.to) == ('typed', to if to == CODEX_SEAT_CHAT else '') and seat.holder == terrain
    assert 'times within an hour' in harbour.argv('terrain', *GIVE, harbour.row(SID_A)) and 'keeps it until that chat has taken it' in said
    if move.to:
        assert 'You let that chat in with a code.' in said and 'you let that chat in with a code' in prompts[0]
        assert 'by a code typed in a terminal' in harbour.write(lambda conn: lines.to_chat(conn, to, NOW))[0]
        harbour.take()
        look = json.loads(harbour.argv('terrain', 'role', 'seat-move', '--json').split('\n', 1)[1])
        last = seat_read(harbour)['seat']['last']
        assert look['handed']['by'] == 'typed' and (last['pressed'], last['typed']) == (True, True)
        assert ' by your typed code, at ' in harbour.argv('ships', 'board')
        return
    assert f'launch --offer {move.start_uuid}`' in said and '--pressed' not in said
    assert press(harbour, monkeypatch)[0] == 0


@pytest.mark.parametrize('case', ['one press', 'none', 'old', 'another project', 'used twice', 'damaged', 'no word'])
def test_a_line_that_says_pressed_needs_the_press_of_now(harbour, programs, monkeypatch, case):
    """Faults: a chat that opens a terminal with the word starts one; one press starts two; a press of before, or of another
    project, counts; a note counts as a start; the user's own line stops working."""
    presses(harbour, monkeypatch)
    harbour.argv('terrain', *GIVE, 'new-codex')
    uuid, folder = harbour.now()[1].start_uuid, starts._folder()
    note = lambda: harbour.run({'CLAUDE_CONFIG_DIR': str(harbour.root)}, 'offer', '--pressed', uuid)  # noqa: E731
    assert seat_press.NOT_OPEN in harbour.run({}, 'offer', '--pressed', '00000000-0000-0000-0000-000000000000')
    if case not in ('none', 'no word'):
        assert note().split('\n', 1)[1].strip() == '{}'
        assert starts._entries() == [] and starts.questions_left(harbour.folder, NOW) == 4
        path = folder / f'{uuid}.pressed'
        if case == 'another project':
            path.write_text(path.read_text(encoding='utf-8').replace(harbour.folder.name, 'Harbour'), encoding='utf-8')
        if case == 'damaged':
            path.write_text('[]', encoding='utf-8')
    late = {'at': NOW + timedelta(seconds=61)} if case == 'old' else {}
    if case in ('one press', 'no word', 'used twice'):
        said, proved = [], case != 'no word'
        assert press(harbour, monkeypatch, lambda argv: said.append(starts._read(folder / f'{uuid}.json', harbour.folder).how),
                     proved=proved)[0] == 0
        assert said == ['press' if proved else 'terminal']
        refused_press(harbour, monkeypatch, 'was started at', proved=True)  # a revived terminal: said before the note is asked for
        if case != 'used twice':
            return
        with pytest.raises(starts.Refusal, match='press Start again'):
            starts.take_note(harbour.folder, uuid, NOW)
        return
    refused_press(harbour, monkeypatch, 'press Start again', proved=True, **late)
    assert starts._entries() == []


CODEX_PROGRAM = ring.codex_program  # as written: conftest hides it in every test
NPM = 'node_modules/@openai/codex/bin/codex.js'
PROGRAMS = {  # case: (tool, the file found, what its --help says, the command line or the refusal's words)
    "npm's .cmd": ('codex', 'codex.cmd', starts.NO_DAEMON, ['node.exe', NPM]),
    "npm's link": ('codex', 'codex', starts.NO_DAEMON, ['node.exe', NPM]),
    'its own program': ('codex', 'codex.exe', starts.NO_DAEMON, ['codex.exe']),
    'a wrapper': ('codex', 'wrapper/codex', starts.NO_DAEMON, 'is a script around the program'),
    'a release file': ('codex', 'codex-x86_64-pc-windows-msvc.exe', starts.NO_DAEMON, 'only when that file is called codex'),
    'a script by another name': ('codex', 'wrapper/other', starts.NO_DAEMON, 'is a script around the program'),
    "another package's script": ('codex', 'elsewhere/codex.js', starts.NO_DAEMON, 'is a script around the program'),
    'a .cmd without the package': ('codex', 'elsewhere/codex.cmd', starts.NO_DAEMON, 'Codex was not found'),
    'an old one': ('codex', 'codex.exe', 'Usage: codex', 'update Codex'),
    'no answer': ('codex', 'codex.exe', None, 'did not answer'),
    'none': ('codex', None, starts.NO_DAEMON, 'Codex was not found'),
    'claude': ('claude', 'claude.exe', None, ['claude.exe']),
    'claude by version': ('claude', 'claude/versions/2.1.3', None, 'around the program' if WINDOWS else ['claude/versions/2.1.3']),
    "claude's .cmd": ('claude', 'claude.cmd', None, 'is a script around the program'),
    'no claude': ('claude', None, None, 'Claude Code was not found'),
}


@pytest.mark.parametrize('case', PROGRAMS)
def test_which_program_a_press_starts(tmp_path, monkeypatch, case):
    """Fault: a chat is started that Sinter cannot know again, or through a script that reads the words again."""
    harness, name, help_text, expected = PROGRAMS[case]
    for each in ('node.exe', NPM, 'codex.exe', 'claude.exe', 'claude/versions/2.1.3', 'codex.cmd', 'claude.cmd', 'wrapper/codex',
                 'wrapper/other', 'codex-x86_64-pc-windows-msvc.exe', 'elsewhere/codex.js', 'elsewhere/codex.cmd'):
        (tmp_path / each).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / each).write_bytes(b'#!/bin/sh' if each.startswith('wrapper/') else b'MZ program')
    if case == "npm's link":
        try:
            (tmp_path / name).symlink_to(tmp_path / NPM)
        except OSError:  # Windows, without the right to make one
            name = NPM
    found = {'codex': name, 'node': 'node.exe'}
    monkeypatch.setattr(ring, 'codex_program', CODEX_PROGRAM)
    monkeypatch.setattr(ring, 'find_program', lambda name: str(tmp_path / found[name]) if found.get(name) else None)
    monkeypatch.setattr(sessions_usage_probe, 'claude_program', lambda env: tmp_path / name if name else None)

    def ask():
        return starts.program(harness, {}, lambda argv, env: help_text)
    if isinstance(expected, str):
        with pytest.raises(starts.Refusal, match=expected):
            ask()
    else:
        assert ask() == [os.path.realpath(tmp_path / each) for each in expected]


@pytest.mark.parametrize('case', [
    'a transcript', 'a row', 'plain', 'plain, started', 'revived', 'revived, with its chat', 'no folder', 'plain, started, a transcript',
    'claude, plain', 'claude, plain, a transcript', 'claude, plain, started', 'claude, plain, started, with its chat',
    'claude, plain, started, with its chat, no row', 'a record unread', 'claude, a record unread', 'replaced'])
def test_a_press_that_starts_no_chat(harbour, programs, monkeypatch, case):
    """Faults: a chat that was there before gets the first text, or a second start; a revived terminal starts a second chat;
    an answer that blames the wrong thing; something is left behind."""
    harbour.argv('terrain', *GIVE, 'new-claude' if case.startswith(('revived', 'claude')) else 'new-codex')
    uuid, folder = harbour.now()[1].start_uuid, starts._folder()
    if case == 'a row':
        harbour.write(lambda conn: store.party(conn, uuid, 'other'))
    if case == 'no folder':
        folder.write_text('in its place', encoding='utf-8')
        assert starts.questions_left(harbour.folder, NOW) is None
        for target, outcome in (('new-codex', 'exit 0'), ('new-claude', 'exit 1')):  # the offer that stands; another
            said = harbour.argv('terrain', *GIVE, target)
            assert said.startswith(outcome) and 'cannot read the folder' in said and 'chats or more' not in said, said
        assert harbour.now()[1].start_uuid == uuid
        with monkeypatch.context() as patched:  # an account without a home folder
            patched.setattr(starts, '_folder', lambda: os.readlink('none'))
            said = harbour.argv('terrain', *GIVE, 'new-claude')
            assert 'which chats it started. Until' in said and not starts.was_used(uuid), said
    if 'unread' in case:
        (harbour.root / 'sessions' / '999.json').write_text('{', encoding='utf-8')
        if case.startswith('a record'):  # Codex starts no conversation of that id
            assert press(harbour, monkeypatch)[1][0][-1] == starts.CODEX_TEXT
            return

    def launch(pressed):
        with monkeypatch.context() as patched:
            patched.setattr(launching.subprocess, 'Popen', lambda *_, **__: pytest.fail('started a program'))
            return launching._start_here(harbour.root, {'CLAUDE_CONFIG_DIR': str(harbour.root)}, uuid, pressed)
    if case == 'replaced':
        harbour.argv('terrain', *GIVE, 'new-claude')
        with pytest.raises(starts.Refusal, match='^This question is old: '):
            launch(True)
        assert launch(False) == 1 and starts._entries() == []
        return
    if 'started' in case or 'revived' in case:
        assert press(harbour, monkeypatch)[0] == 0
    if 'a transcript' in case or 'with its chat' in case:
        write_transcript(harbour.root, uuid, b'{}\n')
    if 'with its chat' not in case:
        words = 'only the user' if 'plain' in case else {
            'revived': 'was started at', 'no folder': 'could not write its record',
            'claude, a record unread': 'cannot tell which Claude chats run'}.get(case, 'belongs to a chat that is there already')
        records = list(folder.iterdir()) if folder.is_dir() else []
        refused_press(harbour, monkeypatch, words, pressed='plain' not in case)
        assert (list(folder.iterdir()) if folder.is_dir() else []) == records
        return
    if 'no row' in case:
        harbour.write(lambda conn: conn.execute('DELETE FROM sessions WHERE conversation_id = ?', (uuid,)))
        assert launch(False) == 1
        return
    assert press(harbour, monkeypatch, pressed='plain' not in case) == (None, [])
    ran = []
    assert launching.launch(harbour.folder, uuid, lambda argv, cwd, env: ran.append(argv) or 0, lambda _: launching.NOT_RUNNING,
                            find_program=lambda env: Path(programs['claude.exe']), env={'CLAUDE_CONFIG_DIR': str(harbour.root)}) == 0
    assert ran[0][1:3] == ['--resume', uuid]


@pytest.mark.parametrize('first', ['the new chat', 'the known chat', 'a row of before', 'merged', 'a newer offer', 'not started'])
def test_who_comes_second_reads_where_the_seat_is(harbour, programs, monkeypatch, first):
    """Faults: the seat given twice; the chat first named is told that no offer names it; the chat that lost is let in; a
    merge leaves an offer that names a row that is gone."""
    guns, ships = harbour.row(SID_A), harbour.row(SID_B)
    harbour.argv('terrain', *GIVE, guns if first == 'merged' else CODEX_SEAT_CHAT)
    move = harbour.now()[1]
    if first == 'a row of before':
        harbour.change_move(start={})
        assert harbour.take().move.to == CODEX_SEAT_CHAT
        return
    harbour.change_move(start={**move.start, 'started': AT}, **({'to': ''} if first == 'merged' else {}))
    if first == 'merged':
        harbour.write(lambda conn: store._merge(conn, int(guns), int(ships), AT))
        assert (harbour.now()[1].asked, harbour.now()[1].why) == (ships, moves.MERGED)
        return
    start = starts.Start(move.start_uuid, 'seat', os.path.realpath(harbour.folder), 50, 100, programs['codex.exe'], '', AT)
    starts.write(start)
    harbour.write(lambda conn: msg_store.insert_pending(conn, msg_store.ChatMember(
        'codex-0000cccc', 'codex', starts.chat_name(move.start_uuid), 'f' * 64, 'pending', 'c' * 64, '2099-01-01T00:00:00Z', AT,
        None, None, None, None)))

    def new_chat():
        return tool._take(harbour.root, members.ChatHash('e' * 64, harbour.folder, harbour.folder), NOW, start, [])[0]
    said = {'a newer offer': moves.REPLACED, 'not started': moves.NO_OFFER,
            'the known chat': moves.ELSEWHERE.format(name=f'{CODEX_SEAT_CHAT} (Planner, Codex)')}
    if first == 'the known chat':
        harbour.take()
    if first == 'a newer offer':
        harbour.argv('terrain', *GIVE, 'new-codex')
        newer = harbour.now()[1]
        assert newer.start_uuid != move.start_uuid
        harbour.change_move(start={**newer.start, 'started': AT})
    if first == 'not started':
        harbour.change_move(start={**move.start, 'started': ''})
    if first in said:
        before = harbour.kept()
        assert new_chat() == said[first]
        assert harbour.kept() == before and starts._read(starts._folder() / f'{start.uuid}.json', harbour.folder) == start
        return
    taken = new_chat()
    member = harbour.write(lambda conn: msg_store.chat_member(conn, taken.move.to))
    assert member.label == starts.chat_name(start.uuid, 8)  # four are another chat's
    said = harbour.take()
    assert said.startswith('The seat is with codex-') and member.label in said and harbour.now()[0].holder == taken.member
