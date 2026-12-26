"""What starts a turn in an open Claude chat with nobody at it (sessions_claude_wake). A fault wakes a chat for what nobody
gave it, again and again, or over the user's stop."""
import json
import sqlite3
from datetime import timedelta
from types import SimpleNamespace

import pytest

import role_identity as identity
import sessions
import sessions_beat_ring as beat_ring
import sessions_claude_wake as claude_wake
import sessions_coordination
import sessions_go
import sessions_halt
import sessions_msg_members as members
import sessions_msg_send as msg_send
import sessions_msg_store as msg_store
import sessions_store as store
import test_seat
from helpers import CODEX_SEAT_CHAT, jsonl, me, move_seat, NOW, SID_A, SID_B, SID_D, START, title, write_record, write_transcript
from sessions_base import _stamp
from test_coordinator_gate import as_mate, fleet, HALTS, left_the_role, mate, seat_chat_is  # noqa: F401 -- the fixture
from test_role_codex import CODEX_ENV, CODEX_WALK, THREAD
from test_seat import AT, bind_claude
from test_seat_silent import at_limit

NOTHING = {'wake': None, 'again': None}
MESSAGE = {'wake': {'kind': 'message', 'jobs': []}, 'again': 600}
WAKES_IT = 'Its window wakes it when it is idle.'


def work(*jobs):
    return {'wake': {'kind': 'work', 'jobs': list(jobs)}, 'again': 600}


def later(seconds):
    return {'wake': None, 'again': seconds}


def asks(fleet, chat='ships', env=None, more=()):  # noqa: F811
    words = 'wake', '--json', *more
    said = fleet.run(env, *words) if env is not None else fleet.argv(chat, *words)
    assert said.startswith('exit 0\n'), said
    return json.loads(said.split('\n', 1)[1])


def kept(fleet):  # noqa: F811
    """The newest claim judged again, for a prompt the chat was not free for."""
    before = claimed(fleet)
    answer = asks(fleet, more=['--kept'])
    assert claimed(fleet) == before
    return answer


def clock(fleet, minutes):  # noqa: F811
    """Every command from here on runs that many minutes after NOW."""
    fleet.patch.setattr(test_seat, 'NOW', NOW + timedelta(minutes=minutes))


def write(fleet, change):  # noqa: F811
    with sessions._writing(fleet.folder) as conn:
        return change(conn)


def queued(fleet, title='Fit the mast'):  # noqa: F811
    assert 'queue: done' in fleet.codex('queue', 'ships', '--job', title, '--work')
    return fleet.job(title)


def grant(fleet, *jobs):  # noqa: F811
    said = fleet.codex('grant', 'ships', '--count', str(len(jobs)), '--tasks', ','.join(f'j{job}' for job in jobs))
    assert 'grant: done' in said, said
    return said


def row_of(fleet):  # noqa: F811
    with sessions._reading(fleet.folder) as conn:
        return str(store.key_of(conn, SID_B))


def tell(fleet, text='Oak, not pine.', *more):  # noqa: F811
    said = fleet.codex('msg', 'send', '--to', row_of(fleet), '--text', text, *more)
    assert said.startswith('exit 0\n'), said
    return said


def told(fleet):  # noqa: F811
    """The conversations a command told to look since the last call."""
    files = list((fleet.folder / sessions.DATABASE).with_name(claude_wake.FOLDER).iterdir())
    for path in files:
        path.unlink()
    return {path.name for path in files}


def claimed(fleet):  # noqa: F811
    with sessions._reading(fleet.folder) as conn:
        return conn.execute('SELECT count(*) FROM msg_log WHERE action = ?', (claude_wake.WOKEN,)).fetchone()[0]


def claim(fleet):  # noqa: F811
    """As if all that was given had been claimed just now."""
    def log(conn):
        grants = [f"granted {each['granted']}" for each in store.read_coordinator(conn)['grants'].values()]
        messages = [f'm{number}' for number, in conn.execute('SELECT max(id) FROM messages')]
        msg_store.log(conn, _stamp(test_seat.NOW), row_of(fleet), claude_wake.WOKEN, {'keys': grants + messages, 'kind': 'work'})
    write(fleet, log)


def test_a_grant_from_outside_claude_wakes_its_chat_once(fleet):  # noqa: F811
    """Faults: the grant wakes nobody, or another chat; it wakes again at once; a started or closed job, one taken back, or a
    Claude coordinator's grant wakes; a prompt that was kept goes in though its job was started or taken back."""
    fleet.codex('day', 'open', '--unlimited')
    number, other = queued(fleet), queued(fleet, 'Sew the sail')
    assert asks(fleet) == NOTHING  # queued alone
    assert WAKES_IT[:-1] in grant(fleet, number)
    assert told(fleet) == {SID_B}
    assert asks(fleet, 'guns') == NOTHING
    assert asks(fleet) == work(number)
    assert asks(fleet)['wake'] is None and kept(fleet) == work(number)
    assert fleet.argv('ships', 'go', '--entry', f'j{number}').startswith('exit 0\nGo')
    assert kept(fleet) == NOTHING
    comes_after(fleet, number, other)
    assert asks(fleet) == NOTHING  # used up: no look every five minutes for the job that is held now
    assert fleet.argv('ships', 'job', f'j{number}', '--after', 'none').startswith('exit 0')
    clock(fleet, 1)  # a grant of its own: the start counts under the one before
    assert f'ships has started j{number} already, so this wakes nothing.' in grant(fleet, number)
    assert asks(fleet) == NOTHING  # given again while it goes on
    fleet.codex('grant', 'ships', '--count', '0')
    assert asks(fleet) == NOTHING
    clock(fleet, 2)
    grant(fleet, number, other)
    assert asks(fleet) == kept(fleet) == work(other)
    fleet.codex('grant', 'ships', '--count', '0')
    assert kept(fleet) == NOTHING
    assert fleet.argv('ships', 'job', f'j{number}', 'done').startswith('exit 0')
    clock(fleet, 3)
    grant(fleet, number, other)
    assert asks(fleet) == work(other)
    clock(fleet, 4)
    last = queued(fleet, 'Paint the hull')
    grant(fleet, last)
    bind_claude(fleet.folder)
    said = fleet.argv('terrain', 'grant', 'ships', '--count', '1', '--tasks', f'j{last}')
    assert said.startswith('exit 0') and asks(fleet) == NOTHING, said


def test_messages_of_the_coordinator_wake_three_times_in_a_row(fleet):  # noqa: F811
    """Faults: a quiet message, one collected, one of a chat that was not proven to coordinate, or a Claude coordinator's
    wakes; two chats that thank each other go on all night, or never wake again; the user's stop holds no wake."""
    clock(fleet, -90)
    fleet.codex('day', 'open', '--unlimited')
    ships = row_of(fleet)
    assert 'Quiet: not rung.' in tell(fleet, 'For later.', '--quiet')
    mate(fleet)
    assert as_mate(fleet, 'msg', 'send', '--to', ships, '--text', 'Is the mast up?').startswith('exit 0\nStored')
    with fleet.patch.context() as patched:
        patched.setattr(identity, 'read_walk', lambda pid=None: CODEX_WALK)
        msg_send.run_send(fleet.root, {**CODEX_ENV}, NOW - timedelta(minutes=90), ships, 'note', None, 'By the tool.', None,
                          given=members.ChatHash(members._sha(THREAD), fleet.folder, fleet.folder))
    assert asks(fleet) == NOTHING
    said = tell(fleet, 'By the tool.')
    assert 'already stored' in said and WAKES_IT in said, said  # proven now
    assert fleet.argv('ships', 'msg', 'inbox').startswith('exit 0')
    assert asks(fleet) == NOTHING
    job = queued(fleet)
    for start, frees in ((-90, ('spoke',)), (-20, ('go', '--entry', f'j{job}'))):
        clock(fleet, start)
        for number in range(3):
            said = tell(fleet, f'Answer {number} at {start}.')
            assert WAKES_IT in said, said
            write(fleet, lambda conn: store.set_setting(conn, sessions_halt.SETTING, {'state': 'stop'}))  # unreadable: stands
            assert asks(fleet) == later(300)
            write(fleet, lambda conn: store.set_setting(conn, sessions_halt.SETTING, None))
            assert asks(fleet) == kept(fleet) == MESSAGE
        assert 'Its window' not in tell(fleet, f'Thanks at {start}.') and asks(fleet) == later(600)
        assert kept(fleet) == NOTHING  # another message than the claim's
        clock(fleet, start + 1)
        if frees[0] == 'go':
            grant(fleet, job)
        assert fleet.argv('ships', *frees).startswith('exit 0')
        assert asks(fleet) == MESSAGE
    for _ in range(3):  # an inbox shows a few at a time
        assert fleet.argv('ships', 'msg', 'inbox').startswith('exit 0')
    assert kept(fleet) == NOTHING
    bind_claude(fleet.folder)
    said = fleet.argv('terrain', 'queue', 'ships', '--job', 'From Claude', '--note')  # `msg send` it is refused
    assert said.startswith('exit 0'), said
    assert asks(fleet) == NOTHING


def has(**fields):
    """ships's own record with these fields."""
    def change(fleet, *jobs):  # noqa: F811
        file = sessions.load_session_files(fleet.folder)[SID_B]
        sessions.write_session_file(fleet.folder, {**sessions._payload(file, SID_B), **fields})
    return change


def open_ask(mode, on=None):
    """A question to the user in a project of that mode; `on`: which of the two jobs it is tied to."""
    def change(fleet, *jobs):  # noqa: F811
        write(fleet, lambda conn: store.set_setting(conn, 'mode', mode))
        blocks = {'blocks': jobs[on]} if on is not None else {}
        has(asks=[{'id': 1, 'run': '', 'why': 'Which wood?', 'at': AT, **blocks}])(fleet)
    return change


def full(in_use=None):
    def change(fleet, *jobs):  # noqa: F811
        there = type('There', (), {'write': lambda self, edit: write(fleet, edit)})()
        at_limit(there, in_use)
        write(fleet, lambda conn: store.write_usage(conn, SID_B, {'at': AT, 'fiveHour': {
            'percentUsed': 100, 'resetsAt': _stamp(NOW + timedelta(hours=2))}}))
    return change


def runs(status):
    return lambda fleet, *jobs: write_record(fleet.root, 101, SID_B, status=status)


def until(minutes, *words):
    def change(fleet, *jobs):  # noqa: F811
        said = fleet.codex(*words, '--until', _stamp(NOW + timedelta(minutes=minutes)))
        assert said.startswith('exit 0'), said
    return change


def never_triaged(fleet, *jobs):  # noqa: F811
    write(fleet, lambda conn: store.write_coordinator(conn, {**store.read_coordinator(conn), 'triage': {}}, AT))


def comes_after(fleet, job, other):  # noqa: F811
    assert fleet.argv('ships', 'job', f'j{job}', '--after', f'j{other}').startswith('exit 0')


HOLDS_BOTH = {  # what stands, and the seconds until the next look
    **{name: (lambda fleet, *jobs, halt=halt: halt(fleet), 300) for name, halt in HALTS.items()},
    'the day is paused': (until(4, 'day', 'pause', '--reason', 'wood'), 240),
    'its last turn asked the user': (has(asks=[{'id': 1, 'run': '', 'why': 'Which wood?', 'at': AT, 'turn': True}]), 300),
    'stuck on the user': (has(status={'doing': '', 'next': [], 'stuck': 'Which wood?', 'stuckOn': 'user', 'at': AT}), 300),
    'parked': (until(3, 'park', 'ships', '--reason', 'wood'), 180),
    'at its limit': (full(), 600),
    'a turn runs': (runs('busy'), 60),
    'a dialog is open': (runs('waiting'), 60)}
HOLDS_WORK = {
    'the share is spent': (lambda fleet, *jobs: fleet.patch.setattr(sessions_go, 'past_share', lambda project, now: 40), 300),
    'the job comes after another': (comes_after, 300),
    'an ask on this job': (open_ask('autonomous', 0), 300),
    'an ask tied to no job': (open_ask('autonomous'), 300),
    'an ask on another job, the user decides': (open_ask('attended', 1), 300),
    'the user typed there lately': (has(spokenAt=_stamp(NOW - timedelta(minutes=4))), 360)}
GRANT_SAYS = {'its last turn asked the user': 'the user has answered there', 'stuck on the user': 'the user has answered there',
              'at its limit': 'its limit ends'}
HOLDS_NOTHING = {
    'its triage was never done': (never_triaged, None),
    'an ask on another job': (open_ask('autonomous', 1), None),
    'a status of a later version': (runs('pondering'), None),
    'at the limit of another account': (full(20), None)}


@pytest.mark.parametrize('kind, case', [(kind, case) for kind, cases in (
    ('both', HOLDS_BOTH), ('work', HOLDS_WORK), ('nothing', HOLDS_NOTHING)) for case in cases])
def test_what_holds_a_wake(fleet, kind, case):  # noqa: F811
    """Faults: a chat starts over the user's stop, beside its own open question or a running turn, or for work `go` would
    stop; a held wake is claimed, so it never comes; work that is held keeps the coordinator's answer from the chat; a prompt
    that was kept goes in over what came since; the coordinator reads that the chat wakes when idle, or its question."""
    change, again = {**HOLDS_BOTH, **HOLDS_WORK, **HOLDS_NOTHING}[case]
    fleet.codex('day', 'open', '--unlimited')
    jobs = queued(fleet), queued(fleet, 'Sew the sail')
    grant(fleet, jobs[0])
    if kind == 'both':
        tell(fleet)
    change(fleet, *jobs)
    if kind == 'nothing':
        assert asks(fleet) == work(jobs[0])
        return
    assert asks(fleet) == later(again) and claimed(fleet) == 0
    claim(fleet)
    assert kept(fleet) == later(again)
    if kind == 'work':
        tell(fleet)
        assert asks(fleet) == {**MESSAGE, 'again': again}  # the work may start sooner than in ten minutes
        assert kept(fleet) == MESSAGE  # a claim of its own
        claim(fleet)
        assert kept(fleet) == later(again)  # one of both: its prompt is one
    if case in GRANT_SAYS:
        said = grant(fleet, jobs[0])
        assert f'It starts by itself once {GRANT_SAYS[case]};' in said and 'Which wood' not in said, said


def test_one_wake_for_one_thing_and_six_an_hour(fleet):  # noqa: F811
    """Faults: a prompt that was lost never comes again, or one that was heard does; a /clear, or a log line stamped ahead,
    changes the count; a planted row starts turn after turn; two looks at once both claim; work whose prompt was kept is lost
    once the chat did something, or comes in the middle of the user's talk."""
    clock(fleet, -55)
    fleet.codex('day', 'open', '--unlimited')
    number = queued(fleet)
    write(fleet, lambda conn: [msg_store.log(conn, _stamp(NOW + timedelta(days=2)), row_of(fleet), claude_wake.WOKEN,
                                             {'keys': [], 'kind': 'message'}) for _ in range(6)])
    grant(fleet, number)
    real, busy = claude_wake._mine, []

    def beside(*given):
        other = sqlite3.connect(fleet.folder / sessions.DATABASE, timeout=0)
        with pytest.raises(sqlite3.OperationalError, match='locked'):
            other.execute('BEGIN IMMEDIATE')
        other.close()
        busy.append(True)
        return real(*given)

    with fleet.patch.context() as patched:
        patched.setattr(claude_wake, '_mine', beside)
        assert asks(fleet) == work(number) and busy
    clock(fleet, -55 - 1 / 60)  # another window's command, started before, has the store after it
    assert asks(fleet)['wake'] is None
    has(pid=101, procStart=str(START + 101))(fleet)
    cleared = me(fleet.root, SID_D, 101)
    write_record(fleet.root, 101, SID_D)
    write_transcript(fleet.root, SID_D, jsonl(title(SID_D, 'ships')))
    clock(fleet, -46)
    assert asks(fleet, env=cleared) == later(60)
    clock(fleet, -45)
    assert asks(fleet, env=cleared) == work(number)
    clock(fleet, -25)
    assert asks(fleet, env=cleared) == NOTHING  # twice, no more
    grant(fleet, number)
    assert told(fleet) == {SID_B, SID_D}  # its mod knows the new one alone
    tell(fleet)
    assert told(fleet) == {SID_B, SID_D}
    HALTS['the user stopped it'](fleet)
    fleet.patch.setattr(identity, 'owner_at_console', lambda *given: True)  # the user's own terminal
    assert fleet.run({'CLAUDE_CONFIG_DIR': str(fleet.root)}, 'halt', 'resume', '--words', 'Go on.').startswith('exit 0')
    assert told(fleet) == {SID_B, SID_D}
    assert asks(fleet, env=cleared) == work(number)
    write_record(fleet.root, 101, SID_B)
    clock(fleet, -24)
    assert fleet.argv('ships', 'spoke').startswith('exit 0')
    assert fleet.argv('ships', 'status', '--doing', 'Looks for oak').startswith('exit 0')
    assert 'Its window' not in tell(fleet)  # the same words again: they were heard
    assert kept(fleet) == later(600)
    clock(fleet, -13)
    assert kept(fleet) == work(number)
    clock(fleet, -10)
    assert asks(fleet) == NOTHING  # it was heard
    fleet.patch.setattr(claude_wake, '_clean', lambda *given: (_ for _ in ()).throw(FileNotFoundError()))  # cleaned by another
    for minute in range(40, 46):
        clock(fleet, minute)
        assert WAKES_IT[:-1] in grant(fleet, number)
        assert asks(fleet) == work(number)
    clock(fleet, 74)
    assert kept(fleet) == work(number)  # the hour's sixth
    clock(fleet, 75)
    assert kept(fleet) == NOTHING
    clock(fleet, 95)
    grant(fleet, number)
    assert asks(fleet) == later(300)
    clock(fleet, 100)
    assert asks(fleet) == work(number)


NOT_ITS_OWN = {
    'a Codex chat': lambda fleet: fleet.codex('wake', '--json'),
    'an Antigravity chat': lambda fleet: fleet.outside('wake', '--json'),
    'a shell with no chat': lambda fleet: fleet.run({'CLAUDE_CONFIG_DIR': str(fleet.root)}, 'wake', '--json')}
NOTHING_FOR_IT = {
    'the chat that coordinates now': lambda fleet: write(fleet, lambda conn: move_seat(conn, row_of(fleet))),
    'a Claude another tool started': lambda fleet: fleet.patch.setattr(sessions_coordination, 'NESTED', lambda: True),
    'a merged tab': lambda fleet: write(fleet, lambda conn: store.record_merge(
        conn, store.key_of(conn, SID_A), 'guns', 'plan', 'backup.db', {}, [{'ids': [SID_B]}], ['ships'], AT))}


@pytest.mark.parametrize('who', [*NOT_ITS_OWN, *NOTHING_FOR_IT])
def test_only_an_open_claude_chat_asks_and_for_itself(fleet, who):  # noqa: F811
    """Faults: another tool's chat or a worker uses up a wake; the chat that has the seat now is sent to work by it; a chat with
    nothing to come is refused, and its mod asks on."""
    fleet.codex('day', 'open', '--unlimited')
    grant(fleet, queued(fleet))
    tell(fleet)
    if who in NOT_ITS_OWN:
        said = NOT_ITS_OWN[who](fleet)
        assert not said.startswith('exit 0') and '"wake"' not in said, said
    else:
        NOTHING_FOR_IT[who](fleet)
        assert asks(fleet) == kept(fleet) == NOTHING
    assert claimed(fleet) == 0


def other_id(ended_at, by):
    """The coordinator's chat left and had a second id under its thread, thrown out then; a Claude chat has the seat."""
    def change(fleet):  # noqa: F811
        def edit(conn):
            conn.execute("UPDATE chat_members SET state = 'left' WHERE member_id = ?", (CODEX_SEAT_CHAT,))
            msg_store.insert_pending(conn, msg_store.ChatMember('codex-9e8d7c6b', 'codex', 'Planner', members._sha(THREAD),
                                                                'pending', 'c' * 64, AT, AT, None, None, None, None))
            msg_store.set_state(conn, 'codex-9e8d7c6b', 'revoked', _stamp(NOW + timedelta(minutes=ended_at)), by)
        write(fleet, edit)
        bind_claude(fleet.folder)
    return change


def unknown(fleet):  # noqa: F811
    write(fleet, lambda conn: conn.execute('DELETE FROM chat_members WHERE member_id = ?', (CODEX_SEAT_CHAT,)))
    bind_claude(fleet.folder)


def shut_out(fleet):  # noqa: F811
    seat_chat_is('revoked')(fleet)
    bind_claude(fleet.folder)


GIVERS = {  # and what still wakes
    'shut out since': (shut_out, None),
    'shut out since, under a later id': (other_id(1, '1'), None),
    'a chat nobody knows': (unknown, None),
    'shut out before that': (other_id(-1, '1'), 'work'),
    'a later code ran out': (other_id(1, 'expired'), 'work'),
    'the seat moved on': (lambda fleet: bind_claude(fleet.folder), 'work'),
    'it left the role and the seat empty': (left_the_role, 'message')}  # nobody paces: `go` clears nothing then


@pytest.mark.parametrize('who', GIVERS)
def test_whose_word_still_wakes(fleet, who):  # noqa: F811
    """Faults: a chat the user threw out still starts others; work given before the seat moved is forgotten."""
    change, kind = GIVERS[who]
    fleet.codex('day', 'open', '--unlimited')
    number = queued(fleet)
    grant(fleet, number)
    tell(fleet)
    change(fleet)
    expected = {None: NOTHING, 'work': work(number), 'message': MESSAGE}[kind]
    assert asks(fleet) == expected
    claim(fleet)
    assert kept(fleet) == expected


STOPS = {  # what it did after its wake, for how many minutes it stands idle, what else its row says -> what is asked about
    'one act': ('acts', 10, {}, 'unstarted:{chat}:j{job}'), 'one act, too early': ('acts', 9, {}, None),
    'no act, it may be woken again': ('', 25, {}, None), 'no act, its window never asked again': ('', 31, {}, 'unstarted:{chat}:j{job}'),
    'a task with no job': ('acts', 10, {}, 'unstarted:{chat}:{granted}'), 'parked': ('acts', 10, {'park': {}}, None),
    'started': ('starts', 25, {}, 'idle:{chat}:j{job}'), 'two jobs': ('acts', 10, {}, 'unstarted:{chat}:j{job}')}


@pytest.mark.parametrize('case', STOPS)
def test_a_chat_that_was_woken_and_never_started_is_asked_about(fleet, case):  # noqa: F811
    """Faults: one small act after its wake ends the waking, and the coordinator never hears that its job stands; it is asked
    about while it may still be woken; one that starts later and stops half-way counts as told; of two jobs the one it could not
    start is named alone."""
    then, minutes, more, expected = STOPS[case]
    fleet.codex('day', 'open', '--unlimited')
    number = queued(fleet)
    if case == 'a task with no job':
        assert 'grant: done' in fleet.codex('grant', 'ships', '--count', '1', '--tasks', 'tidy the notes')
    else:
        grant(fleet, number, *(second := [queued(fleet, 'Stow the shot')] if case == 'two jobs' else []))
    assert asks(fleet)['wake'] is not None
    clock(fleet, 1)
    if then:
        words = ('go', '--entry', f'j{number}') if then == 'starts' else ('status', '--doing', 'Reading the notes')
        assert fleet.argv('ships', *words).startswith('exit 0')
    with sessions._reading(fleet.folder) as conn:
        record = sessions_coordination.record_from(store.read_coordinator(conn))
        row = {'name': 'ships', 'idleMinutes': minutes, **more}
        found = beat_ring._idle_states(conn, fleet.folder, SimpleNamespace(record=record), {SID_B: row}, NOW + timedelta(minutes=minutes))
    assert list(found) == ([expected.format(chat=SID_B, job=number, granted=record.grants[0].granted)] if expected else [])
    assert 'unstarted' not in (expected or '') or 'min and has not started' in found[list(found)[0]]
    assert case != 'two jobs' or f'has not started j{number} or j{second[0]}: ask' in found[list(found)[0]]
