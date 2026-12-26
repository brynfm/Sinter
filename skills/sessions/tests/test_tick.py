"""tick (j597): the coordinator mod's cycle in one process: the day roll, the board, advance and the coordinator's
here line, each part answered as its own command answers it, a failed part beside the others' answers."""
import importlib
import json
from datetime import datetime, timedelta, timezone

import pytest

import sessions
import sessions_day
import sessions_machine
import sessions_files
import sessions_store as store
from helpers import (SID_A, SID_B, SID_C, START, State, alive, cli, coordinated, coordinator_file, crew, me, move_seat,
                     project, put_file, seat_codex, write_record)

PLUS_TWO = timezone(timedelta(hours=2))
YESTERDAY = datetime(2026, 10, 6, 6, 0, tzinfo=timezone.utc)  # 08:00 local (+2)
ROLL = datetime(2026, 10, 7, 6, 30, tzinfo=timezone.utc)  # 08:30 local, past the start hour
AT = '2026-10-06T05:00:00Z'
PARTS = ('roll', 'board', 'advance', 'here', 'pane')


@pytest.fixture(autouse=True)
def zone(monkeypatch):
    monkeypatch.setattr(sessions_day, 'LOCAL_ZONE', PLUS_TWO)


def tick_module():
    return importlib.import_module('sessions_tick')


def coordinator(root):
    return me(root, sid=SID_C, pid=102)


def setting(root, mode='autonomous', close=True):
    """guns (100) j1, ships (101) j3, terrain (102) the coordinator; yesterday's auto day (3 at once, total 5), guns
    and ships granted, closed unless `close` is False; `mode` None: an attended project."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102)
    put_file(root, SID_A, 'Weapons.', status={'doing': '', 'next': ['recoil', 'spread'], 'stuck': '', 'at': AT})
    put_file(root, SID_B, 'Craft.', status={'doing': '', 'next': ['hull'], 'stuck': '', 'at': AT})
    if mode is not None:
        with sessions._writing(project(root)) as conn:
            store.set_setting(conn, 'mode', mode)
    env = coordinator(root)
    assert sessions.run_day(root, env, YESTERDAY, 'open', at_once=3, total=5, auto=True, state_of=alive) == 0
    for session, tasks in (('guns', 'j1'), ('ships', 'j3')):
        assert sessions.run_grant(root, env, YESTERDAY, session, 1, tasks, state_of=alive) == 0
    if close:
        assert sessions.run_day(root, env, YESTERDAY + timedelta(hours=10), 'close', state_of=alive) == 0


def tick(root, capsys, env=None, now=ROLL, pane=False, state_of=alive):
    capsys.readouterr()
    assert sessions.run_tick(root, env or coordinator(root), now, pane=pane, state_of=state_of) == 0
    out = capsys.readouterr().out
    assert out.count('\n') == 1, out  # one JSON line: the mod reads the last
    got = json.loads(out)
    rings = got.pop('rings')  # j772: every caller's tick has it; nothing due in these worlds (test_msg_ring covers it)
    assert rings == {'exit': 0, 'data': {'due': 0}} or rings == got['board'], rings  # T1 M4: a store error is the board's too
    own = got.pop('own', None)  # j497 T6: the coordinator's tick alone (j964); no process list in tests, so no verdict
    assert (own is None) is (env is not None), own
    assert own is None or own['exit'] == 0 and own['data'] in (None, {'over': None, 'threads': None}), own
    return got


def printed(capsys, run, *args, **options):
    capsys.readouterr()
    assert run(*args, **options) == 0
    return capsys.readouterr().out


def separately(root, capsys, env, now, parts):
    """The commands the mod ran before for `parts`, in its order, each as its command prints it."""
    commands = {
        'roll': lambda: json.loads(printed(capsys, sessions.run_day_roll, root, env, now, as_json=True,
                                           state_of=alive)),
        'board': lambda: json.loads(printed(capsys, sessions.run_board, root, env, now, as_json=True, state_of=alive)),
        'advance': lambda: json.loads(printed(capsys, sessions.run_advance, root, env, now, as_json=True,
                                              state_of=alive)),
        'here': lambda: printed(capsys, sessions.run_here, root, env, now, state_of=alive).rstrip('\n'),
        'pane': lambda: json.loads(printed(capsys, sessions.run_here, root, env, now, as_json=True, state_of=alive)),
    }
    return {part: commands[part]() for part in PARTS if part in parts}


def same_root(value, root, other):
    """`value` with the other fixture's folder spelled as this one's (the board names its project's path)."""
    return json.loads(json.dumps(value).replace(json.dumps(str(other))[1:-1], json.dumps(str(root))[1:-1]))


def test_each_part_is_what_its_own_command_prints_on_the_same_project(tmp_path, capsys, monkeypatch):
    alone, together = tmp_path / 'alone', tmp_path / 'together'

    def world(root):  # each world its own machine record folder: one's record never shows on the other's board
        monkeypatch.setattr(sessions_machine, 'places_dir', lambda env: root / 'places')  # me() env: no override
        return root

    for root in (alone, together):
        setting(world(root))
    # A tick that rolled runs the board alone after it (F1); the next runs every part.
    for now, parts in ((ROLL, ('roll', 'board')), (ROLL + timedelta(seconds=30), PARTS)):
        expected = separately(world(alone), capsys, coordinator(alone), now, parts)
        got = tick(world(together), capsys, now=now, pane=True)
        assert set(got) == set(expected) == set(parts)
        assert expected['roll']['rolled'] is (now == ROLL)  # the roll's write came before the board
        for part, data in expected.items():
            assert got[part] == {'exit': 0, 'data': same_root(data, together, alone)}, part


def test_the_line_and_the_pane_count_the_days_starts_from_the_ticks_own_board(tmp_path, capsys, monkeypatch):
    """Fault: a second directory for either part, or another count than `here` prints."""
    setting(tmp_path, mode=None, close=False)
    now, day = YESTERDAY + timedelta(hours=1), sessions.load_coordinator(project(tmp_path)).day.id
    write_record(tmp_path, 100, SID_A, status='busy')
    for sid, task in ((SID_A, 'j1'), (SID_B, 'j3')):
        put_file(tmp_path, sid, 'Work.', starts=[{'day': day, 'task': task, 'at': '2026-10-06T06:10:00Z', 'by': 'wait'}])
    expected = separately(tmp_path, capsys, coordinator(tmp_path), now, ('here', 'pane'))
    for name in ('_here_caller', 'load_session_files', 'build_directory'):
        monkeypatch.setattr(importlib.import_module('sessions_here'), name, fails)
    got = tick(tmp_path, capsys, now=now, pane=True)
    assert got['board']['data']['day']['started'] == 2
    assert {part: got[part] for part in expected} == {part: {'exit': 0, 'data': data} for part, data in expected.items()}


def test_the_board_follows_the_roll_and_the_next_ticks_line_follows_advance(tmp_path, capsys):
    setting(tmp_path)
    got = tick(tmp_path, capsys)
    assert got['board']['data']['day']['open'] is True and got['board']['data']['day']['since'] == got['roll']['data']['day']
    later = tick(tmp_path, capsys, now=ROLL + timedelta(seconds=30))  # a tick that rolled reads no line (F1)
    assert list(later) == ['roll', 'board', 'advance', 'here']
    assert later['here']['data'].startswith('coordinator') and 'no day open' not in later['here']['data']


def test_an_attended_project_rolls_nothing_and_a_closed_day_advances_nothing(tmp_path, capsys):
    setting(tmp_path, mode=None)
    got = tick(tmp_path, capsys)
    assert set(got) == {'board', 'here'}
    assert got['board']['exit'] == 0 and got['here']['data'].endswith('no day open')


def test_an_open_day_advances_even_when_nothing_rolls(tmp_path, capsys):
    setting(tmp_path, mode=None, close=False)
    got = tick(tmp_path, capsys, now=YESTERDAY + timedelta(hours=1))
    assert set(got) == {'board', 'advance', 'here'}


def test_a_paused_day_advances_nothing(tmp_path, capsys):
    setting(tmp_path, mode=None, close=False)
    assert sessions.run_day(tmp_path, coordinator(tmp_path), YESTERDAY, 'pause', until='tomorrow', reason='usage',
                            state_of=alive) == 0
    got = tick(tmp_path, capsys, now=YESTERDAY + timedelta(hours=1))
    assert set(got) == {'board', 'here'}


def test_a_session_not_the_coordinator_gets_the_board_alone_and_no_refusal(tmp_path, capsys):
    setting(tmp_path)
    before = sessions.load_coordinator(project(tmp_path)).data
    got = tick(tmp_path, capsys, env=me(tmp_path, sid=SID_A, pid=100), pane=True)
    assert set(got) == {'board'} and got['board']['exit'] == 0
    assert got['board']['data']['caller']['isCoordinator'] is False
    assert sessions.load_coordinator(project(tmp_path)).data == before  # no roll, no advance


PEER = {'sid': SID_A, 'pid': 100}


def as_its_mod_reads(board, sid):
    """A board cut to what the mod of a chat that is not the coordinator reads: the short board, field for field."""
    return {**{key: board[key] for key in ('project', 'projectName', 'gates', 'closeIdleMinutes')},
            'caller': {key: board['caller'][key] for key in ('id', 'isCoordinator')},
            'projectMode': {'mode': board['projectMode']['mode']},
            'sessions': [{'id': row['id'], 'status': row['status'] and {'doing': row['status']['doing']}}
                         for row in board['sessions'] if row['id'] == sid],
            'jobs': [{**{key: job[key] for key in ('id', 'current', 'closedAt', 'finishedAt')},
                      'owner': {'id': job['owner']['id']}} for job in board['jobs'] if job['closedAt'] is None]}


def test_a_chat_beside_a_running_claude_coordinator_gets_the_short_board(tmp_path, capsys):
    """Fault: a field its mod reads is missing or says something else than the full board's."""
    setting(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status={'doing': 'recoil', 'next': [], 'stuck': '', 'at': AT}, pid=100,
             procStart=str(START + 100))
    with sessions._writing(project(tmp_path)) as conn:
        store.set_setting(conn, 'gates', ['pytest'])
        store.make_current(conn, 1, '2026-10-06T06:50:00Z')
        assert store.set_stage(conn, 1, 'review', '2026-10-06T07:00:00Z', 'mod')
        store.close_job(conn, 2, 'done', '2026-10-06T06:30:00Z', 'command')
    cleared = f'{SID_A[:-4]}0c1e'  # the same process after a /clear: its file and jobs carry the id before
    for sid in (SID_A, cleared):
        write_record(tmp_path, 100, sid)
        env = me(tmp_path, sid=sid, pid=100)
        full = json.loads(printed(capsys, sessions.run_board, tmp_path, env, ROLL, as_json=True, state_of=alive))
        short = tick(tmp_path, capsys, env=env)['board']['data']
        assert short == as_its_mod_reads(full, sid)
        assert short['sessions'] == [{'id': sid, 'status': {'doing': 'recoil'}}] and short['gates'] == ['pytest']
        assert short['jobs'][0] == {'id': 1, 'owner': {'id': sid}, 'current': True, 'closedAt': None,
                                    'finishedAt': '2026-10-06T07:00:00Z'}
    write_record(tmp_path, 103, SID_A)  # the conversation before the /clear, resumed in a second window: the job is its
    full = json.loads(printed(capsys, sessions.run_board, tmp_path, env, ROLL, as_json=True, state_of=alive))
    short = tick(tmp_path, capsys, env=env)['board']['data']
    assert short['jobs'] == as_its_mod_reads(full, cleared)['jobs'] and short['jobs'][0]['owner'] == {'id': SID_A}


def gone(pid, start):
    return State.GONE if pid == 102 else State.RUNNING


def unseen(pid, start):
    return State.UNVERIFIED if pid == 102 else State.RUNNING


def fails(*_args, **_options):
    raise store.StoreBusy(None, 'locked')


FULL = {  # what the project is, what fails, how processes answer
    'nobody coordinates': (lambda root: vacate(root), None, alive),
    'the coordinator is closed': (None, None, gone),
    'it cannot be told whether it runs': (None, None, unseen),
    'the seat cannot be read': (None, 'project_seat', alive),
    'the short board fails': (None, 'peer_board', alive),
    'a Codex chat coordinates': (lambda root: seat_codex(project(root)), None, alive)}


def vacate(root):
    with sessions._writing(project(root)) as conn:
        move_seat(conn, None)


@pytest.mark.parametrize('case', FULL)
def test_any_other_chat_gets_the_whole_board(tmp_path, capsys, monkeypatch, case):
    """Fault: the short board where nobody else's tick does the full board's work."""
    change, broken, state_of = FULL[case]
    setting(tmp_path)
    if change is not None:
        change(tmp_path)
    if broken is not None:
        monkeypatch.setattr(tick_module(), broken, fails)
    board = tick(tmp_path, capsys, env=me(tmp_path, **PEER), state_of=state_of)['board']
    assert board['exit'] == 0 and 'generatedAt' in board['data'] and board['data']['caller']['isCoordinator'] is False
    assert bool((board['data']['coordinator'] or {}).get('harness')) is (case == 'a Codex chat coordinates')


@pytest.mark.parametrize('part, function', [('roll', 'day_roll_json'), ('advance', 'advance_json'),
                                            ('pane', 'here_json')])
def test_a_failed_part_stands_beside_the_others_answers(tmp_path, capsys, monkeypatch, part, function):
    setting(tmp_path, close=False)
    tick(tmp_path, capsys)  # the day rolled: that tick runs the board alone after it (F1)

    def refuse(*_args, **_options):
        raise sessions.Refusal(f'{part} refused')

    monkeypatch.setattr(tick_module(), function, refuse)
    got = tick(tmp_path, capsys, now=ROLL + timedelta(seconds=30), pane=True)
    assert got[part] == {'exit': 2, 'error': f'{part} refused'}
    assert [name for name in PARTS if name != part and got[name]['exit'] != 0] == []
    assert set(got) == set(PARTS)


def test_a_failed_board_leaves_advance_and_the_line_out(tmp_path, capsys, monkeypatch):
    setting(tmp_path)

    def busy(*_args, **_options):
        raise store.StoreBusy(None, 'locked')

    monkeypatch.setattr(tick_module(), 'board_json', busy)
    got = tick(tmp_path, capsys, pane=True)
    assert got['board'] == {'exit': 2, 'error': sessions.BUSY}
    assert set(got) == {'roll', 'board'} and got['roll']['exit'] == 0


def test_an_unexpected_failure_is_that_parts_alone(tmp_path, capsys, monkeypatch):
    setting(tmp_path)

    def broken(*_args, **_options):
        raise KeyError('day')

    tick(tmp_path, capsys)  # the day rolled: that tick reads no line (F1)
    monkeypatch.setattr(tick_module(), 'here_line', broken)
    got = tick(tmp_path, capsys, now=ROLL + timedelta(seconds=30))
    assert got['here'] == {'exit': 1, 'error': "KeyError: 'day'"}
    assert got['advance']['exit'] == 0


def test_each_part_keeps_its_own_transaction(tmp_path, capsys, monkeypatch):
    # A part that fails after its write rolls back alone: the roll before it stays saved. The board: the one part
    # after a roll that rolled (F1); it claims the project as a writing command does (sessions_directory._caller).
    setting(tmp_path)
    real = sessions.board_json

    def written_then_broken(root, env, now, state_of):
        real(root, env, now, state_of)
        sessions_files._claim(project(root))
        with sessions._writing(project(root)) as conn:
            store.set_setting(conn, 'mode', 'attended')
        raise RuntimeError('after the write')

    monkeypatch.setattr(tick_module(), 'board_json', written_then_broken)
    got = tick(tmp_path, capsys)
    assert got['board']['exit'] == 1 and got['roll']['data']['rolled'] is True
    assert sessions.read_mode(project(tmp_path)) == 'autonomous'  # the failed part's write rolled back
    assert sessions.load_coordinator(project(tmp_path)).day.id == got['roll']['data']['day']  # the roll's kept


def acting_advance(monkeypatch, **lists):
    """advance_json answering `lists` (each key one entry the mod acts on or reads), the rest empty."""
    entry = {'sessionId': SID_A, 'name': 'guns', 'address': None, 'text': 'Cleared.'}
    answer = {'released': [], 'sends': [], 'needs': [], 'cleared': [],
              **{key: [entry] for key, on in lists.items() if on}}
    monkeypatch.setattr(tick_module(), 'advance_json', lambda *_args, **_options: answer)


@pytest.mark.parametrize('acted', ['sends', 'released', 'lapsed'])
def test_an_advance_that_acted_leaves_the_line_out(tmp_path, capsys, monkeypatch, acted):
    # Review cut 1 F1: its grants saved, its answer must reach the mod at once (advanceSent sends them; nothing
    # resends a granted item); the mod's own `here` run draws the line.
    setting(tmp_path, mode=None, close=False)
    acting_advance(monkeypatch, **{acted: True})
    got = tick(tmp_path, capsys, now=YESTERDAY + timedelta(hours=1), pane=True)
    assert set(got) == {'board', 'advance'} and got['advance']['data'][acted]


def test_an_advance_that_only_reads_keeps_the_line(tmp_path, capsys, monkeypatch):
    setting(tmp_path, mode=None, close=False)
    acting_advance(monkeypatch, needs=True, cleared=True)
    got = tick(tmp_path, capsys, now=YESTERDAY + timedelta(hours=1), pane=True)
    assert set(got) == {'board', 'advance', 'here', 'pane'}


def test_a_real_release_leaves_the_line_out_and_stays_saved(tmp_path, capsys):
    setting(tmp_path, mode=None, close=False)
    with sessions._writing(project(tmp_path)) as conn:
        store.close_job(conn, 1, 'done', '2026-10-06T06:30:00Z', 'command')
    got = tick(tmp_path, capsys, now=YESTERDAY + timedelta(hours=1), pane=True)
    assert [r['name'] for r in got['advance']['data']['released']] == ['guns'] and set(got) == {'board', 'advance'}
    assert [g.name for g in sessions.load_coordinator(project(tmp_path)).grants] == ['ships']


def test_a_second_tick_with_nothing_changed_writes_nothing(tmp_path, capsys):
    setting(tmp_path)
    tick(tmp_path, capsys)
    database = project(tmp_path) / '.claude' / 'session-roles' / store.DB_NAME
    before = (database.read_bytes(), database.stat().st_mtime_ns)
    got = tick(tmp_path, capsys, now=ROLL + timedelta(seconds=30))
    assert got['roll']['data']['rolled'] is False
    assert (database.read_bytes(), database.stat().st_mtime_ns) == before


def test_the_command_line_answers_outside_a_set_up_project(tmp_path, capsys):
    capsys.readouterr()
    assert cli(tmp_path, 'tick', '--json', CLAUDE_CODE_SESSION_ID=SID_B, CLAUDE_PID='101') == 0
    got = json.loads(capsys.readouterr().out)
    assert set(got) == {'board', 'rings'} and got['board']['exit'] != 0 and got['board']['error']


def test_the_command_line_on_a_set_up_project_prints_one_line_and_keeps_each_parts_write(tmp_path, capsys,
                                                                                         monkeypatch):
    # Review cut 1 F6: through _main, each part's scope inside the command's own (_in_scope); only liveness faked.
    setting(tmp_path)
    real = tick_module().run_tick
    monkeypatch.setattr(tick_module(), 'run_tick',
                        lambda root, env, now, pane=False: real(root, env, now, pane=pane, state_of=alive))
    answers = []
    for now in (ROLL, ROLL + timedelta(seconds=30)):
        capsys.readouterr()
        assert sessions.main(['tick', '--json', '--pane'], coordinator(tmp_path), now) == 0
        out = capsys.readouterr().out
        assert out.count('\n') == 1, out
        answers.append(json.loads(out))
        assert sessions_files._WRITES is None
    rolled, next_one = answers
    assert set(rolled) == {'roll', 'board', 'rings', 'own'} and rolled['roll']['data']['rolled'] is True
    assert sessions.load_coordinator(project(tmp_path)).day.id == rolled['roll']['data']['day']  # the roll saved
    assert set(next_one) == {*PARTS, 'rings', 'own'}
    assert [part['exit'] for part in next_one.values()] == [0] * (len(PARTS) + 2)


def test_the_failures_say_what_the_command_line_says(tmp_path):
    failure = tick_module().failure_of
    assert failure(sessions.Refusal('no')) == ('no', 2)
    assert failure(store.StoreBusy(None, 'locked')) == (sessions.BUSY, 2)
    assert failure(sessions.RecordsUnavailable('x')) == (sessions.FALLBACK, 1)
    assert failure(ValueError('other')) is None
