"""The plan of a coordinator outside Claude goes on with nobody at it (sessions_plan_run). A fault starts work nobody planned,
past the day or the user's word, twice, or never."""
import json
import os
import shutil
from datetime import timedelta
from types import SimpleNamespace

import pytest

import role_identity as identity
import sessions
import sessions_advance
import sessions_coordinator_store as marks
import sessions_day
import sessions_plan_run as plan_run
import sessions_seat_backup as backup
import sessions_seat_silent as silent
import sessions_store as store
import sessions_tick
import test_seat
from helpers import CODEX_SEAT, move_seat, NOW, SID_A, SID_B
from outside_cases import pi_env
from sessions_base import _stamp
from test_claude_wake import asks, clock, has, open_ask, told, work, write
from test_coordinator_gate import (  # noqa: F401 -- the fixture
    as_mate, claude_holds, CUT_WALK, fleet, HALTS, left_the_role, mate, mate_holds, MATE_THREAD)
from test_role_codex import CODEX_ENV, CODEX_WALK


def queued(fleet, chat, title):  # noqa: F811
    assert 'queue: done' in fleet.codex('queue', chat, '--job', title, '--work')
    return fleet.job(title)


def record(fleet):  # noqa: F811
    with sessions._reading(fleet.folder) as conn:
        return json.loads(conn.execute('SELECT data FROM coordinator').fetchone()['data'])


def states(fleet):  # noqa: F811
    return [item['state'] for item in record(fleet).get('plan', [])]


def runs(fleet):  # noqa: F811
    with sessions._reading(fleet.folder) as conn:
        return [json.loads(row['detail']) for row in conn.execute(
            'SELECT detail FROM role_log WHERE action = ? ORDER BY rowid', (plan_run.RAN,))]


def change(fleet, **fields):  # noqa: F811
    write(fleet, lambda conn: conn.execute('UPDATE coordinator SET data = ?', (json.dumps({**record_in(conn), **fields}),)))


def record_in(conn):
    return json.loads(conn.execute('SELECT data FROM coordinator').fetchone()['data'])


def planned(fleet, places=1):  # noqa: F811
    """One place: a job of guns is started, one of ships and a second of guns wait."""
    assert 'day: done' in fleet.codex('day', 'open', '--unlimited', '--at-once', str(places))
    jobs = [queued(fleet, *each) for each in (('guns', 'Oil the locks'), ('ships', 'Fit the mast'), ('guns', 'Stow the shot'))]
    said = [fleet.codex('plan', 'add', chat, '--count', '1', '--tasks', f'j{job}')
            for chat, job in zip(('guns', 'ships', 'guns'), jobs)]
    assert fleet.argv('guns', 'go', '--entry', f'j{jobs[0]}').startswith('exit 0\nGo')
    return jobs, said


def closes(fleet, job, chat='guns'):  # noqa: F811
    said = fleet.argv(chat, 'job', f'j{job}', 'done')
    assert said.startswith('exit 0\n'), said
    return said


def test_the_holder_plans_and_reads_why_an_item_waits(fleet):  # noqa: F811
    """Faults: a plan taken from another chat; "added" read as "it runs"; no word that no day is open."""
    job = queued(fleet, 'ships', 'Fit the mast')
    add = 'plan', 'add', 'ships', '--count', '1', '--tasks'
    said = fleet.codex(*add, f'j{job}')
    assert said.startswith('exit 0\nplan: done, p1\nAdded p1: ships') and 'p1 waits: no day is open: `' in said, said
    before = record(fleet)
    assert fleet.argv('guns', *add, f'j{job}').startswith('exit 2') and fleet.argv('guns', 'advance').startswith('exit 2')
    assert record(fleet) == before and before['plan'][0]['by'] and str(fleet.root) not in json.dumps(before)
    said = fleet.codex('day', 'open', '--unlimited', '--at-once', '1')
    assert 'day: done' in said and f'p1: ships is cleared for its next task: j{job}' in said, said
    assert states(fleet) == ['granted'] and told(fleet) == {SID_B}
    other, third = queued(fleet, 'guns', 'Oil the locks'), queued(fleet, 'guns', 'Stow the shot')
    said = fleet.codex('plan', 'add', 'guns', '--count', '1', '--tasks', f'j{other}, j{third}')
    assert 'p2 waits: every place is taken' in said and 'p2 clears 1 of its 2 jobs.' in said
    assert 'p2 waits: every place is taken' in fleet.codex('advance')
    assert 'p2 pending guns' in fleet.codex('plan') and 'Dropped p2' in fleet.codex('plan', 'drop', 'p2')
    said = fleet.codex('plan', 'add', 'pi:cook', '--count', '1', '--tasks', f'j{other}')
    assert said.startswith('exit 2') and 'grant pi:ROLE' in said
    places = []
    fleet.patch.setattr(plan_run, 'machine_over_line', lambda env, *held, **more: places.append(held))
    said = fleet.codex(*add[:2], 'guns', *add[3:], f'j{other}')
    assert 'p3 waits: every place is taken' in said and len(places) == 1  # this machine's other projects count them
    said = fleet.codex('plan', 'drop', 'p1')
    assert 'Dropped p1' in said and f'p3: guns is cleared for its next task: j{other}' in said, said
    clock(fleet, 11)  # ships was taken back by hand
    assert 'p4 waits: every place is taken' in fleet.codex(*add, f'j{job}')
    said = fleet.codex('grant', 'guns', '--count', '0')
    assert 'guns is no longer cleared' in said and f'p4: ships is cleared for its next task: j{job}' in said, said
    fleet.patch.setattr(plan_run, 'this_machine_stamp', lambda root, env: ('linux::pid:[1]', 'computed'))
    said = fleet.codex('plan', 'add', 'guns', '--count', '1', '--tasks', f'j{third}')
    assert 'p5 waits: this machine has no machine id, so the plan does not go on by itself here' in said


def last_act(fleet):  # noqa: F811
    """The coordinator's own; a wake it was given half a minute after NOW stays without an answer."""
    with sessions._reading(fleet.folder) as conn:
        seat = backup.held_seat(conn).seat
        assert not backup._has_answered(conn, seat, _stamp(NOW + timedelta(seconds=30)), test_seat.NOW, None)
        return silent.last_act(conn, seat)


def closed_by(env, walk):
    """The close of j`first` caused by a caller of another kind: its marks, handed to what runs after a command there."""
    def closed(fleet, first):  # noqa: F811
        with fleet.patch.context() as patched:
            patched.setattr(plan_run, 'after_command', lambda *given: None)
            said = closes(fleet, first)
        marks.MARKS.append((fleet.folder / sessions.DATABASE, f'close j{first}'))
        with fleet.patch.context() as patched:
            patched.setattr(identity, 'read_walk', lambda pid=None: walk)
            plan_run.after_command(fleet.root, {'CLAUDE_CONFIG_DIR': str(fleet.root), **env()}, test_seat.NOW, 'job')
        return said
    return closed


def closed_twice(fleet, first):  # noqa: F811
    """terrain closes a job of its own, on its own connection, while guns's run has looked and not yet written."""
    alone = sessions_tick._own_scope

    def between(run):
        fleet.patch.setattr(sessions_tick, '_own_scope', alone)
        assert states(fleet) == ['granted', 'pending', 'pending']
        clock(fleet, 2)  # a second grant of the same item would have another stamp
        assert fleet.argv('terrain', 'job', f"j{fleet.job('Trim the lamp')}", 'done').startswith('exit 0')
        assert states(fleet) == ['done', 'granted', 'pending']
        return alone(run)
    fleet.patch.setattr(sessions_tick, '_own_scope', between)
    said = fleet.argv('guns', 'job', f'j{first}', 'done')  # what it printed went with the other command's
    assert said.startswith('exit 0') and sessions_tick._own_scope is alone, said
    return said


CLOSED_BY = {  # who closes the first job, and whether the plan goes on by that; else at the next tick
    'its chat': (closes, True),
    'two at once': (closed_twice, True),
    "the user's terminal": (closed_by(dict, CUT_WALK), True),
    'another Codex chat': (closed_by(lambda: {**CODEX_ENV, 'CODEX_THREAD_ID': MATE_THREAD}, CODEX_WALK), False),
    'a Pi chat': (closed_by(lambda: pi_env('0c0c0c0c-scout'), CUT_WALK), False)}


@pytest.mark.parametrize('who', CLOSED_BY)
def test_a_close_starts_the_next_item_once(fleet, who):  # noqa: F811
    """Faults: the next item never starts, or starts twice, two closes at once too; a chat of another tool starts work; a chat
    with a job half done is woken for another; the closing command says or fails with what the run does; the run passes for
    something the coordinator did, so nobody asks about a silent one."""
    mate(fleet)
    queued(fleet, 'terrain', 'Trim the lamp')
    (first, second, third), said = planned(fleet)
    assert f'p1: guns is cleared for its next task: j{first}' in said[0] and 'p2 waits: ' in said[1]
    assert states(fleet) == ['granted', 'pending', 'pending']
    told(fleet)
    write(fleet, lambda conn: conn.execute('UPDATE role_log SET at = ?', (_stamp(NOW),)))  # some carry this machine's clock
    acted = last_act(fleet)
    clock(fleet, 1)
    close, goes_on = CLOSED_BY[who]
    said = close(fleet, first)
    assert 'ships' not in said and 'cleared' not in said
    if not goes_on:
        assert states(fleet)[1] == 'pending' and '"granted": ["p2"]' in fleet.argv('ships', 'tick', '--json')
    assert states(fleet) == ['done', 'granted', 'pending'] and SID_B in told(fleet)
    ran = [each for each in runs(fleet) if each['granted']]
    assert [each['granted'] for each in ran] == [['p1'], ['p2']]
    assert ran[-1]['cause'].startswith('close j' if goes_on else 'tick')
    assert next(iter(record(fleet)['grants'].values()))['giver'] and last_act(fleet) == acted
    assert asks(fleet) == work(second)
    count = len(runs(fleet))
    assert '"plan"' in fleet.argv('guns', 'tick', '--json') and len(runs(fleet)) == count  # nothing to write
    assert fleet.argv('ships', 'go', '--entry', f'j{second}').startswith('exit 0\nGo')
    clock(fleet, 3)  # a grant's stamp counts seconds
    closes(fleet, second, 'ships')
    assert states(fleet) == ['done', 'done', 'granted'] and asks(fleet, 'guns') == work(third)


def two_hosts(stamp):
    """The project's folder on both, the stamp alike: planned on one, a chat of the other closes the job."""
    def planned_on_the_other(fleet):  # noqa: F811
        on = lambda name: fleet.patch.setattr(plan_run, 'socket', SimpleNamespace(gethostname=lambda: name))  # noqa: E731
        fleet.patch.setattr(plan_run, 'this_machine_stamp', lambda root, env: (stamp, 'computed'))
        on('host-1')
        with sessions._reading(fleet.folder) as conn:
            seat = backup.held_seat(conn).seat
        change(fleet, runsFrom=plan_run.runs_from(fleet.root, seat))
        on('host-2')
    return planned_on_the_other


def stamped(kept, here):
    """Planned where the machine's stamp was `kept`; from here on it is `here`."""
    def change_stamp(fleet):  # noqa: F811
        change(fleet, runsFrom={**record(fleet)['runsFrom'], 'stamp': kept})
        fleet.patch.setattr(plan_run, 'this_machine_stamp', lambda root, env: (here, 'computed'))
    return change_stamp


def with_claude_between(fleet):  # noqa: F811
    """A Claude chat has the seat, plans one more, and the same Codex chat gets it back."""
    claude_holds(fleet)
    assert fleet.argv('terrain', 'queue', 'ships', '--job', 'Mind the tide', '--work').startswith('exit 0')
    said = fleet.argv('terrain', 'plan', 'add', 'ships', '--count', '1', '--tasks', f"j{fleet.job('Mind the tide')}")
    assert said.startswith('exit 0\nAdded p4'), said
    write(fleet, lambda conn: move_seat(conn, CODEX_SEAT))


HOLDS = {
    **HALTS,
    'pause': lambda fleet: change(fleet, day={**record(fleet)['day'], 'pausedUntil': _stamp(NOW + timedelta(hours=9))}),
    'closed day': lambda fleet: change(fleet, day={**record(fleet)['day'], 'closed': _stamp(NOW)}),
    'total': lambda fleet: change(fleet, day={**record(fleet)['day'], 'total': 1}),
    'another folder': lambda fleet: change(fleet, runsFrom={**record(fleet)['runsFrom'], 'folder': 'x'}),
    'another machine': lambda fleet: change(fleet, runsFrom={**record(fleet)['runsFrom'], 'stamp': 'x'}),
    'another Linux machine': stamped('linux:m1:pid:[1]', 'linux:m2:pid:[1]'),
    'a container that names no machine': stamped('linux::pid:[1]', 'linux::pid:[1]'),
    'another Mac': two_hosts('darwin'),
    'another container of one image': two_hosts('linux:m1:pid:[1]'),
    'none recorded': lambda fleet: change(fleet, runsFrom=None),
    'share': lambda fleet: fleet.patch.setattr(sessions_advance, 'past_share', lambda project, now: 40),
    'parked': lambda fleet: fleet.codex('park', 'ships', '--reason', 'wood'),
    'an ask': open_ask('attended'),
    'stuck': has(status={'doing': '', 'next': [], 'stuck': 'Which wood?', 'stuckOn': 'user', 'at': _stamp(NOW)}),
    'the user types there': has(spokenAt=_stamp(NOW + timedelta(minutes=9))),
    'seat with Claude': claude_holds,
    'seat given up': left_the_role,
    'seat with another Codex chat': lambda fleet: (mate(fleet), mate_holds(fleet)),
    'seat back from a Claude chat': with_claude_between,
    'thrown out': lambda fleet: write(fleet, lambda conn: conn.execute("UPDATE chat_members SET state = 'revoked'")),
    'planner thrown out': lambda fleet: change(fleet, plan=[{**item, 'by': 'gone'} for item in record(fleet)['plan']]),
    'owner changed': lambda fleet: write(fleet, lambda conn: conn.execute(
        'UPDATE jobs SET owner = ? WHERE title = ?', (store.key_of(conn, SID_A), 'Fit the mast'))),
}


WHY = {  # what the coordinator then reads of the item
    'total': "it would pass the day's total", 'share': "this project's share of the week's usage is used up",
    'parked': 'its chat is parked', 'an ask': 'its chat asks the user something', 'stuck': 'its chat is stuck',
    'the user types there': 'the user is talking to its chat', 'planner thrown out': plan_run.THROWN_OUT,
    'owner changed': 'is no longer its job'}


def resumed_at_the_terminal(fleet):  # noqa: F811
    with fleet.patch.context() as patched:
        patched.setattr(identity, 'read_walk', lambda pid=None: CUT_WALK)
        patched.setattr(identity, 'owner_at_console', lambda *given: True)
        patched.setattr(identity, 'open_console', lambda: None)
        said = fleet.run({'CLAUDE_CONFIG_DIR': str(fleet.root)}, 'halt', 'resume', '--words', 'Go on.')
    assert said.startswith('exit 0'), said
    return said


ENDS = {  # what ends a hold, and whether the coordinator typed it, who then reads what went on
    'the user stopped it': (resumed_at_the_terminal, False),
    'pause': (lambda fleet: fleet.codex('day', 'resume'), True),
    'total': (lambda fleet: fleet.codex('day', 'set', '--unlimited'), True)}


@pytest.mark.parametrize('case', HOLDS)
def test_what_holds_the_plan(fleet, case):  # noqa: F811
    """Faults: the plan waits on when a hold has ended, or goes on without a word to the coordinator that ended it; work past the user's word, the day, or for a chat that no longer coordinates or was thrown out; from a folder
    or a machine where the working chats are not seen; for a job that is another chat's by now."""
    (first, _, _), _ = planned(fleet)
    clock(fleet, 11)
    HOLDS[case](fleet)
    closes(fleet, first)
    fleet.argv('ships', 'tick', '--json')
    assert states(fleet)[1] == 'pending', record(fleet)
    if case in WHY:
        said = fleet.codex('advance')
        assert WHY[case] in next(line for line in said.splitlines() if line.startswith('p2 waits: ')), said
    if case in ENDS:
        end, reads = ENDS[case]
        said = end(fleet)
        assert states(fleet)[1] == 'granted' and ('p2: ships is cleared for its next task' in said) == reads, said
    if case == 'seat with another Codex chat':  # until its first command
        assert 'The plan holds 2 items from before (p2, p3): they go on now.' in as_mate(fleet, 'advance')
        assert states(fleet)[1] == 'granted'
    if case == 'seat back from a Claude chat':
        assert 'The plan holds 1 item from before (p4): it goes on now.' in fleet.codex('advance')
        assert states(fleet)[1] == 'granted' and 'from before' not in fleet.codex('advance')


def next_day(fleet, first, second):  # noqa: F811
    """The day is closed with a job half done and a granted one not begun; both go on the next day, the begun one first."""
    said = fleet.codex('day', 'close')
    assert f'Plan kept, pending: p1 guns j{first}; p2 ships j{second}; p3 guns ' in said, said
    clock(fleet, 24 * 60)
    assert 'day: done' in fleet.codex('day', 'open', '--unlimited', '--at-once', '2')
    assert asks(fleet, 'guns') == work(first) and asks(fleet) == work(second)
    assert fleet.argv('guns', 'go', '--entry', f'j{first}').startswith('exit 0')
    clock(fleet, 24 * 60 + 1)  # a grant's stamp counts seconds


def rolled(fleet, first, second):  # noqa: F811
    """One grant is carried over, the other is not: its chat has no job of its own in hand."""
    write(fleet, lambda conn: conn.execute('UPDATE jobs SET current = 0 WHERE id = ?', (second,)))
    fleet.patch.setattr(sessions_day, 'read_mode', lambda project: sessions_day.AUTONOMOUS)
    clock(fleet, 24 * 60)
    before = record(fleet)['plan']
    assert 'rolled: 1 ' in fleet.codex('day', 'roll')
    assert [{**item, 'state': ''} for item in record(fleet)['plan']] == [{**item, 'state': ''} for item in before]


@pytest.mark.parametrize('case', ('one day', 'a sandbox', 'the next day', 'a day roll'))
def test_a_chat_does_one_job_at_a_time(fleet, case):  # noqa: F811
    """Faults: a chat that ended its turn half-way through a job is cleared, and woken, for the next, by the end of a day too;
    nothing goes on where each command of the coordinator runs in a PID namespace of its own."""
    (first, second, third), _ = planned(fleet, places=2)
    clock(fleet, 11)
    if case in ('the next day', 'a day roll'):
        (next_day if case == 'the next day' else rolled)(fleet, first, second)
    if case == 'a sandbox':
        stamped('linux:m1:pid:[1]', 'linux:m1:pid:[2]')(fleet)
        change(fleet, plan=[{**item, 'by': None} for item in record(fleet)['plan']])
        assert 'from before' not in fleet.codex('day', 'set', '--at-once', '2')
    fleet.argv('ships', 'tick', '--json')
    assert states(fleet) == ['granted', 'granted', 'pending'] and asks(fleet, 'guns')['wake'] is None
    assert f'p3 waits: its job j{first} is still open.' in fleet.codex('advance')
    closes(fleet, first)
    assert states(fleet)[2] == 'granted' and asks(fleet, 'guns') == work(third)


@pytest.mark.parametrize('left', ('its job is dropped', 'its chat is closed', 'its chat is closed, a window there'))
def test_a_dropped_job_keeps_no_place_and_an_untold_chat_is_told(fleet, left):  # noqa: F811
    """Faults: an item whose job was dropped before its start, or whose chat was closed, holds its place for ever; a grant
    saved by a process that ended before it told the chat waits for ever."""
    (first, second, _), _ = planned(fleet)
    clock(fleet, 11)
    closes(fleet, first)
    folder = (fleet.folder / sessions.DATABASE).with_name('wakes')
    os.utime(folder / SID_B, (0, 0))
    fleet.argv('guns', 'tick', '--json')
    assert (folder / SID_B).stat().st_mtime > 0
    if left != 'its job is dropped':
        window = _stamp(NOW + timedelta(minutes=11)) if 'window' in left else None
        write(fleet, lambda conn: store.set_setting(conn, 'beat', {'at': _stamp(NOW + timedelta(minutes=11)), 'window': window}))
        (fleet.root / 'sessions' / '101.json').unlink()
    else:
        assert fleet.argv('ships', 'job', f'j{second}', 'drop').startswith('exit 0')
    fleet.argv('guns', 'tick', '--json')
    if 'window' in left:  # that window opens it: its place is kept, until no window has been there for 5 minutes
        assert states(fleet) == ['done', 'granted', 'pending'] and 'p3 waits: every place is taken' in fleet.codex('advance')
        clock(fleet, 17)
        fleet.argv('guns', 'tick', '--json')
    assert states(fleet) == ['done', 'done' if left == 'its job is dropped' else 'granted', 'granted']


def closed_elsewhere(fleet, monkeypatch, title):  # noqa: F811
    """A command of terrain here whose close is saved in a copy of the project's store alone; the copy's project."""
    copy, close = fleet.root.parent / 'Harbour', store.close_job
    shutil.copytree(fleet.folder / '.claude', copy / '.claude')

    def there(conn, *given, **more):
        with sessions._writing(copy) as other:
            close(other, *given, **more)
            assert other.pending  # its mark
    with monkeypatch.context() as patched:
        patched.setattr(store, 'close_job', there)
        assert fleet.argv('terrain', 'job', f'j{fleet.job(title)}', 'done').startswith('exit 0')
    return copy


@pytest.mark.parametrize('error, logged', ((OSError, ['OSError']), (store.StoreBusy, [])))
def test_a_run_that_fails_leaves_the_answer_alone(fleet, monkeypatch, error, logged):  # noqa: F811
    """Faults: a failure shown to, or failing, whoever closed a job; a wait of the same length again to log a busy store; the
    plan here goes on by a command that wrote another project's store, or the plan there does."""
    queued(fleet, 'terrain', 'Trim the lamp')
    (first, _, _), _ = planned(fleet)
    clock(fleet, 11)

    def fails(*args, **more):
        raise error(fleet.root, 'locked')
    with monkeypatch.context() as patched:
        patched.setattr(plan_run, 'machine_view', fails)
        said = closes(fleet, first)
    assert 'OSError' not in said and states(fleet)[1] == 'pending'
    with sessions._reading(fleet.folder) as conn:
        lines = [row['detail'] for row in conn.execute('SELECT detail FROM role_log WHERE action = ?', (plan_run.FAILED,))]
    assert [json.loads(line)['reason'] for line in lines] == logged
    with monkeypatch.context() as patched:
        patched.setattr(sessions_tick, 'find_caller', fails)
        assert '"board"' in fleet.argv('ships', 'tick', '--json') and states(fleet)[1] == 'pending'
    copy = closed_elsewhere(fleet, monkeypatch, 'Trim the lamp')
    with sessions._reading(copy) as conn:
        there = [item['state'] for item in record_in(conn)['plan']]
    assert states(fleet) == there == ['granted', 'pending', 'pending'] and not marks.MARKS
    fleet.argv('ships', 'tick', '--json')
    assert states(fleet)[1] == 'granted'  # nothing else held it


def given_by_claude(fleet, *words):  # noqa: F811
    """A Claude coordinator clears two jobs, ships starts the first, and the seat goes to the Codex chat."""
    claude_holds(fleet)
    assert fleet.argv('terrain', 'day', 'open', '--unlimited').startswith('exit 0')
    first, second = (int(fleet.argv('terrain', 'queue', 'ships', '--job', each, '--work') and fleet.job(each))
                     for each in ('Fit the mast', 'Mind the tide'))
    for each in words:
        said = fleet.argv('terrain', *(word.format(f'j{first}, j{second}') for word in each))
        assert said.startswith('exit 0'), said
    assert fleet.argv('ships', 'go', '--entry', f'j{first}').startswith('exit 0\nGo')
    write(fleet, lambda conn: move_seat(conn, CODEX_SEAT))
    before = record(fleet)['grants'][SID_B]
    assert 'giver' not in before and 'advance: done' in fleet.codex('advance')
    assert {**record(fleet)['grants'][SID_B], 'giver': ''} == {**before, 'giver': ''}  # a new stamp would clear it again
    return first, second


def given_by_codex(fleet, starts=None):  # noqa: F811
    assert 'day: done' in fleet.codex('day', 'open', '--unlimited')
    first, second = queued(fleet, 'ships', 'Fit the mast'), queued(fleet, 'ships', 'Mind the tide')
    assert 'grant: done' in fleet.codex('grant', 'ships', '--count', '2', '--tasks', f'j{first}, j{second}')
    assert asks(fleet) == work(first, second)
    if starts is not None:
        assert fleet.argv('ships', 'go', *(starts.format(first).split(' ', 1))).startswith('exit 0\nGo')
    return first, second


def numberless(fleet, jobs):  # noqa: F811
    """Its start knows its job by the title alone, which the job has no more by the time it is closed."""
    assert write(fleet, lambda conn: conn.execute(
        "UPDATE sessions SET extra = NULL WHERE extra LIKE '%startJobs%'").rowcount) == 1
    return jobs


def for_a_waiting_chat(fleet, jobs):  # noqa: F811
    """`go` let it start because another chat waits for that job: no clearance was spent."""
    assert write(fleet, lambda conn: conn.execute("UPDATE starts SET started_by = 'wait', grant_stamp = NULL").rowcount) == 1
    return jobs


BY_PLAN = ('plan', 'add', 'ships', '--count', '2', '--tasks', '{}'), ('advance',)
GIVEN = {  # who cleared two jobs, how the first was started, and whether the chat is woken for the second once it is closed
    'by Codex': (lambda fleet: given_by_codex(fleet, '--entry j{}'), True),
    'by Codex, the first never started': (given_by_codex, True),
    'by Codex, a step of the first': (lambda fleet: given_by_codex(fleet, '--task j{}: splice'), True),
    'by Codex, the first for a chat that waits': (
        lambda fleet: for_a_waiting_chat(fleet, given_by_codex(fleet, '--entry j{}')), True),
    'by Codex, a start of an older version': (lambda fleet: numberless(fleet, given_by_codex(fleet, '--entry j{}')), False),
    "by Claude's plan": (lambda fleet: given_by_claude(fleet, *BY_PLAN), True),
    'by Claude by hand': (lambda fleet: given_by_claude(fleet, ('grant', 'ships', '--count', '2', '--tasks', '{}')), False)}


@pytest.mark.parametrize('who', GIVEN)
def test_a_grant_of_two_goes_on_when_its_first_job_closes(fleet, who):  # noqa: F811
    """Faults: the second job waits for ever, a new title or a drop included, or the seat moved from a Claude chat since; it is
    given while the first is open, or for a grant no Codex chat gave; the first put right and closed again ends the waking."""
    give, goes_on = GIVEN[who]
    first, second = give(fleet)
    later = 1 if who == 'by Codex, the first never started' else 11  # past the time after which a wake is given once more
    clock(fleet, later)
    assert asks(fleet)['wake'] is None
    write(fleet, lambda conn: conn.execute("UPDATE jobs SET title = 'Fit both masts' WHERE id = ?", (first,)))
    if goes_on:
        told(fleet)
    if who == 'by Codex, the first never started':
        assert fleet.argv('ships', 'job', f'j{first}', 'drop').startswith('exit 0')
    else:
        closes(fleet, first, 'ships')
    if not goes_on:
        assert asks(fleet)['wake'] is None
        return
    assert told(fleet) == {SID_B} and asks(fleet) == work(second)
    clock(fleet, later + 1)
    assert asks(fleet)['wake'] is None
    if who != 'by Codex, the first never started':
        assert fleet.argv('ships', 'job', f'j{first}', 'reopen').startswith('exit 0')
        assert fleet.argv('ships', 'status', '--doing', 'The mast again').startswith('exit 0')
        clock(fleet, later + 2)
        closes(fleet, first, 'ships')
        assert asks(fleet) == work(second)
