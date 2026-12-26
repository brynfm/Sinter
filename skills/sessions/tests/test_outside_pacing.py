"""Pi rows under the coordinator's pacing (Pi sessions spec D1, D7): grant, take back, places, the day's working count,
release, the board's waiting count, as for an Antigravity chat; every Claude-only verb refuses one. The coordinator mod
acts on no Pi row: board --json `sessions[]` never holds one, and the mod's source reads no `piSessions`. Every run on a
temp project, a temp {pi_state} (conftest) and temp AG state; never ~/.pi, ~/.gemini or the real board."""
# testing-select: reads mods/coordinator/**/*
import json
import os
from datetime import timedelta
from pathlib import Path

import pytest

import outside_hook_core as core
import sessions
import sessions_board
import sessions_day
import sessions_external as external
import sessions_files
import sessions_outside_rows as outside
from job_helpers import made
from helpers import (NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, jsonl, live_record, me, project,
                     put_file, store, title, use_home, write_transcript)

STAMP = '2026-10-06T20:00:00Z'
NAME = 'pi:builder'
PI_ID = '0b9e2a51-3c7d-4f18-9e2a-6d5c4b3a2f10'
PI_ROW = 'pi-' + PI_ID
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
MOD = Path(__file__).resolve().parents[3] / 'mods' / 'coordinator'
MOD_SOURCE = ('dashboard', 'hooks', 'roadmap', 'scripts', 'types')  # the mod's code: the sessions target's inputs


def moment(at):
    return at.strftime('%Y-%m-%dT%H:%M:%S.000Z')


@pytest.fixture
def board(tmp_path, monkeypatch):
    """Acme: guns, ships, terrain running (terrain the coordinator), NAME on the outside list and bound to PI_ROW; the
    user's home a temp one."""
    use_home(monkeypatch, tmp_path / 'home')
    crew(tmp_path)
    folder = project(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    with sessions._writing(folder) as conn:
        store.add_external(conn, NAME, STAMP)
    bind(tmp_path)
    return folder


def env_of(tmp_path, **more):
    """The coordinator's (terrain's) env; the outside state folders temp ones."""
    return {**me(tmp_path, sid=SID_C, pid=102), 'SINTER_AG_STATE': str(tmp_path / 'ag-state'),
            'SINTER_PI_STATE': str(tmp_path / 'pi-state'), 'PI_CODING_AGENT_DIR': str(tmp_path / 'pi-agent'), **more}


def bind(tmp_path, stuck='', on='user'):
    """A bound Pi row as join will write it (T4b): a session record with the row id and its name, no pid."""
    status = {'status': {'doing': 'Fitting the guns', 'next': [], 'stuck': stuck, 'stuckOn': on, 'at': STAMP}} \
        if stuck else {}
    put_file(tmp_path, PI_ROW, None, name=NAME, updatedAt=STAMP, **status)


def state_file(tmp_path, folder, **data):
    path = core.state_file(tmp_path / 'pi-state', PI_ROW)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({core.KEY_PROJECT: str(folder), **data}), encoding='utf-8')


def opened(tmp_path, grants=None, **day):
    """The coordinator's record with DAY open (changed by `day`) and these grants."""
    coordinator_file(tmp_path, SID_C, 102, START + 102, day={**DAY, **day}, grants=grants or {})


def pi_grant(count=1, tasks='j1'):
    return {'name': NAME, 'count': count, 'tasks': tasks, 'granted': '2026-10-06T19:30:00Z', 'pid': None,
            'procStart': None}


def board_json(tmp_path):
    env = env_of(tmp_path)
    caller = sessions.find_caller(tmp_path, env)
    found = sessions.build_directory(tmp_path, env, NOW, alive, caller=caller)
    return sessions.board_data(tmp_path, caller, found, sessions.load_session_files(caller.root), NOW, alive, env)


def payloads(folder):
    with sessions._reading(folder) as conn:
        return {payload['sessionId']: payload for payload in store.read_sessions(conn)}


# -- grant, take back, release ----------------------------------------------------------------------------------------

def test_grant_reaches_pi_row(board, tmp_path, capsys):
    opened(tmp_path)
    capsys.readouterr()
    assert sessions.run_grant(tmp_path, env_of(tmp_path), NOW, NAME, 1, 'j1', state_of=alive) == 0
    out = capsys.readouterr().out
    assert outside.GRANT_PI_LINE.format(name=NAME, what='its next task', line='j1') in out  # never seen: no wake
    assert 'Pi session is not running' in out and 'Send it the handover now' not in out
    grants = sessions.load_coordinator(board).data['grants']
    assert list(grants) == [PI_ROW] and grants[PI_ROW]['name'] == NAME and grants[PI_ROW]['pid'] is None


def test_take_back_pi_row(board, tmp_path, capsys):
    opened(tmp_path, total=2)
    env = env_of(tmp_path)
    assert sessions.run_grant(tmp_path, env, NOW, NAME, 2, 'j1, j2', state_of=alive) == 0
    with pytest.raises(sessions.Refusal) as refused:  # the day total counts the Pi row's clearance
        sessions.run_grant(tmp_path, env, NOW, 'guns', 1, 'j3', state_of=alive)
    assert "today's total of 2: 0 started, 2 cleared for other sessions" in str(refused.value)
    capsys.readouterr()
    assert sessions.run_grants(tmp_path, env, NOW, state_of=alive) == 0
    out = capsys.readouterr().out
    assert f'{NAME}: 2 of 2 left (j1, j2)' in out and 'not running' not in out
    assert sessions.run_grant(tmp_path, env, NOW, NAME, 0, state_of=alive) == 0
    assert f'{NAME} is no longer cleared' in capsys.readouterr().out
    assert PI_ROW not in sessions.load_coordinator(board).data['grants']
    assert sessions.run_grants(tmp_path, env, NOW, state_of=alive) == 0
    assert f'taken back: {NAME} at' in capsys.readouterr().out
    assert sessions.run_grant(tmp_path, env, NOW, 'guns', 2, 'j3', state_of=alive) == 0  # its clearance freed


def release(tmp_path, name=NAME):
    """run_release as main runs it: one write transaction."""
    return sessions_files._in_scope(lambda: external.run_release(
        tmp_path, env_of(tmp_path), NOW, name, False, state_of=alive, in_chain=lambda pid: pid == 102))


def test_release_pi_row(board, tmp_path, capsys):
    """D7: `external release pi:<role>` as AG's: the name freed, the row kept, its grant taken back, its open jobs to
    the coordinator's backlog. `external remove` refuses while the name is bound; a name bound nowhere is refused."""
    opened(tmp_path)
    env = env_of(tmp_path)
    assert sessions.run_queue(tmp_path, env, NOW, NAME, job='Fit the gun', state_of=alive, work=True) == 0
    assert sessions.run_grant(tmp_path, env, NOW, NAME, 1, 'j1', state_of=alive) == 0
    with pytest.raises(sessions.Refusal) as refused:
        sessions_files._in_scope(lambda: external.run_external(tmp_path, env, NOW, 'remove', NAME, state_of=alive,
                                                               in_chain=lambda pid: pid == 102))
    assert str(refused.value) == external.REMOVE_BOUND_PI.format(name=NAME)
    capsys.readouterr()
    assert release(tmp_path) == 0
    assert capsys.readouterr().out.splitlines()[0] == external.RELEASED_PI.format(
        name=NAME, role='builder', jobs=external.RELEASE_JOBS.format(ids='j1'), grant=external.RELEASE_GRANT)
    assert payloads(board)[PI_ROW]['name'] is None
    assert PI_ROW not in sessions.load_coordinator(board).data['grants']
    with pytest.raises(sessions.Refusal) as refused:
        release(tmp_path)
    assert str(refused.value) == external.NOT_BOUND_PI.format(name=NAME)


# -- places and the day -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize('busy, age, granted, place', [
    (True, timedelta(minutes=5), False, 'busy'),
    (True, timedelta(hours=2), False, None),  # quiet: no place for busy
    (False, timedelta(minutes=5), True, 'cleared'),
    (True, timedelta(hours=2), True, 'cleared'),  # quiet, its clearance holds it
    (False, timedelta(minutes=5), False, None),
])
def test_places_count_pi_busy(board, tmp_path, busy, age, granted, place):
    opened(tmp_path, grants={PI_ROW: pi_grant()} if granted else None)
    state_file(tmp_path, board, seenAt=moment(NOW - age), busy=busy)
    found = sessions.build_directory(tmp_path, env_of(tmp_path), NOW, state_of=alive)
    coordinator = sessions.load_coordinator(board)
    working = [row for row in sessions_day._working(coordinator, found, None, NOW) if row.session_id == PI_ROW]
    assert [sessions_day._place(coordinator, row, found, NOW) for row in working] == ([place] if place else [])
    assert [item['place'] for item in board_json(tmp_path)['piSessions']] == [place]


def test_day_working_counts_pi(board, tmp_path):
    """Fault: the way out named for a Pi chat is the day's plan, which takes Claude chats alone."""
    opened(tmp_path, atOnce=1)
    state_file(tmp_path, board, seenAt=moment(NOW - timedelta(minutes=5)), busy=True)
    assert board_json(tmp_path)['day']['working'] == 1
    gun = made(tmp_path, SID_A, 'Fit the gun')
    with pytest.raises(sessions.Refusal) as refused:
        sessions.run_grant(tmp_path, env_of(tmp_path), NOW, 'guns', 1, f'j{gun}', state_of=alive)
    assert f'1 sessions hold places ({NAME}: busy)' in str(refused.value)
    assert f'plan add guns --count 1 --tasks "j{gun}"' in str(refused.value)
    state_file(tmp_path, board, seenAt=moment(NOW - timedelta(minutes=5)), busy=False)
    crew(tmp_path, ('busy', 'idle', 'idle'))
    with pytest.raises(sessions.Refusal, match=r'1 sessions hold places \(guns: busy\).*: wait for one to finish, take back'):
        sessions.run_grant(tmp_path, env_of(tmp_path), NOW, NAME, 1, 'j3', state_of=alive)


@pytest.mark.parametrize('age, held', [(timedelta(hours=3), 180), (timedelta(minutes=45), 45),
                                       (timedelta(minutes=10), None)])
def test_cleared_idle_pi_row_holding_the_place_is_named(board, tmp_path, capsys, age, held):
    """B3a-M4 for a Pi row: cleared, idle or quiet HOLD_IDLE_MINUTES+ by its hook's last sight, holding the one place
    ships waits for: the board's j78 line names it and the release that frees it."""
    opened(tmp_path, grants={PI_ROW: pi_grant()}, atOnce=1)
    state_file(tmp_path, board, seenAt=moment(NOW - age), busy=age > timedelta(hours=1))
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': '', 'next': ['fit the guns'], 'stuck': '',
                                                'at': '2026-10-06T19:00:00Z'})
    capsys.readouterr()
    assert sessions_board.run_board(tmp_path, env_of(tmp_path), NOW, state_of=alive, brief=True) == 0
    lines = f'{NAME} cleared and idle {held} min, holding a place; this frees it:\n  grant {NAME} --count 0'
    assert (lines in capsys.readouterr().out) is (held is not None)


# -- Claude-only verbs refuse a Pi row --------------------------------------------------------------------------------

CLAUDE_VERBS = [
    ['adopt', NAME],
    ['forget', NAME],
    ['recover-prompt', NAME],
    ['park', NAME, '--reason', 'Waits for the gun'],
    ['plan', 'add', NAME, '--count', '1', '--tasks', 'j1'],
    # wait --on: accepted since j397 (test_wait_outside)
    ['key', NAME, 'on'],
    ['close-ask', NAME],  # D7: the mod never closes a Pi row
]


@pytest.fixture
def live(tmp_path, monkeypatch):
    """terrain, the coordinator, is this test process: main's own liveness checks find it running. NAME bound."""
    use_home(monkeypatch, tmp_path / 'home')
    live_record(tmp_path, SID_C)
    write_transcript(tmp_path, SID_C, jsonl(title(SID_C, 'terrain')))
    folder = project(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, os.getpid(), sessions.process_creation_time(os.getpid()))
    with sessions._writing(folder) as conn:
        store.add_external(conn, NAME, STAMP)
    bind(tmp_path)
    return folder


def _snapshot(folder):
    with sessions._reading(folder) as conn:
        return (store.read_sessions(conn), store.read_coordinator(conn),
                [tuple(row) for row in conn.execute('SELECT * FROM jobs ORDER BY id')])


def live_env(tmp_path):
    return env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_C, CLAUDE_PID=str(os.getpid()))


@pytest.mark.parametrize('argv', CLAUDE_VERBS, ids=[' '.join(argv[:2 if argv[0] == 'plan' else 1])
                                                     for argv in CLAUDE_VERBS])
def test_claude_verbs_refuse_pi_row(live, tmp_path, capsys, argv):
    """Through main, its one write transaction: PI_TARGET, exit 2, the database as it was; by name and id start."""
    for target in (NAME, PI_ROW[:11]):
        before = _snapshot(live)
        capsys.readouterr()
        assert sessions.main([target if word == NAME else word for word in argv], live_env(tmp_path), NOW) == 2
        assert capsys.readouterr().out.strip() == outside.PI_TARGET.format(name=NAME)
        assert _snapshot(live) == before


def test_pi_target_line():
    text = outside.PI_TARGET.format(name=NAME)
    assert '\n' not in text and NAME in text and 'Pi session' in text
    for verb in ('grant', 'queue', 'send --to external:', 'external release'):
        assert verb in text
    assert outside.AG_TARGET.startswith('{name} is an Antigravity chat')  # AG's line unchanged


def test_status_on_pi_row(live, tmp_path, capsys):
    """A Claude session blocked by a Pi session's work names it; the status keeps the row id, read back as kept."""
    argv = ['status', '--doing', 'Fit the gun', '--stuck', 'Waits for the build', '--on', NAME]
    assert sessions.main(argv, live_env(tmp_path), NOW) == 0, capsys.readouterr().out
    with sessions._reading(live) as conn:
        row = conn.execute('SELECT stuck, stuck_on FROM statuses JOIN sessions ON sessions.id = statuses.session '
                           'WHERE sessions.conversation_id = ?', (SID_C,)).fetchone()
    assert (row['stuck'], row['stuck_on']) == ('Waits for the build', PI_ROW)
    assert sessions.load_session_files(live)[SID_C].status.stuck_on == PI_ROW  # not read back as the user's


# -- the board --------------------------------------------------------------------------------------------------------

def test_board_waiting_counts_pi_stuck_on_user(board, tmp_path, capsys):
    bind(tmp_path, stuck='Which hull?', on='user')
    capsys.readouterr()
    assert sessions.run_here(tmp_path, env_of(tmp_path), NOW, state_of=alive) == 0
    assert '1 waiting on you' in capsys.readouterr().out
    bind(tmp_path, stuck='Waits for the yard', on='blocked')  # stuck, not on the user: not counted
    assert sessions.run_here(tmp_path, env_of(tmp_path), NOW, state_of=alive) == 0
    assert 'waiting on you' not in capsys.readouterr().out


def test_board_sessions_never_hold_pi_id(board, tmp_path):
    """D7 [m12]: the mod's send, nudge, restore and close act on `sessions[]`, the empty tabs and the closed lists:
    none holds a Pi row, busy, cleared, stuck and with work; `piSessions[]` does. The mod's source reads
    `piSessions` only to type it (board.ts) and draw it (dashboard sessions.ts, built app.js): no hook acts on it (j381)."""
    bind(tmp_path, stuck='Which hull?', on='user')
    opened(tmp_path, grants={PI_ROW: pi_grant()})
    state_file(tmp_path, board, seenAt=moment(NOW - timedelta(minutes=5)), busy=True)
    assert sessions.run_queue(tmp_path, env_of(tmp_path), NOW, NAME, job='Fit the gun', state_of=alive, work=True) == 0
    data = board_json(tmp_path)
    for key in ('sessions', 'emptyTabs', 'notRunning', 'closedBars'):
        assert PI_ROW not in json.dumps(data[key]) and NAME not in json.dumps(data[key]), key
    assert [(item['id'], item['place']) for item in data['piSessions']] == [(PI_ROW, 'busy')]
    scanned = [path for folder in MOD_SOURCE for path in (MOD / folder).rglob('*')
               if path.is_file() and path.suffix in ('.ts', '.js', '.mjs', '.json') and 'node_modules' not in path.parts]
    assert {path.relative_to(MOD).parts[0] for path in scanned} >= {'dashboard', 'hooks'}
    reads = {path.name for path in scanned if 'piSessions' in path.read_text(encoding='utf-8', errors='replace')}
    # roles.ts (j614 S6 T3): joins the rows to their roles to draw them, and drops them from No role; no action
    assert reads == {'board.ts', 'sessions.ts', 'roles.ts', 'app.js'}


def test_mod_reads_codex_sessions_only_to_type_and_draw():
    """j636 S1d: Codex rows are shown, never acted on: the mod's source reads `codexSessions` only in board.ts (type),
    dashboard sessions.ts and its built app.js (draw)."""
    scanned = [path for folder in MOD_SOURCE for path in (MOD / folder).rglob('*')
               if path.is_file() and path.suffix in ('.ts', '.js', '.mjs', '.json') and 'node_modules' not in path.parts]
    reads = {path.name for path in scanned if 'codexSessions' in path.read_text(encoding='utf-8', errors='replace')}
    # roles.ts (j614 S6 T3): joins the rows to their roles to draw them, and drops them from No role; no action
    assert reads == {'board.ts', 'sessions.ts', 'roles.ts', 'app.js'}
