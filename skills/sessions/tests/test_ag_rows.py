"""Antigravity rows as a third class on the board (spec D2): the chat state its hook writes, busy or quiet by an
injected clock, the listing's Antigravity block, out of the closed lists, resolved by name; the Claude verbs refuse
one. Every run on a temp project and a temp chat state folder; never ~/.gemini."""
import json
import os
from datetime import timedelta

import pytest

import sessions_ag
import sessions_ag_rows as ag_rows
import sessions_board
import sessions_day
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, crew, jsonl, live_record,
                     me, project, put_file, sessions, store, title, use_home, write_transcript)

STAMP = '2026-10-06T20:00:00Z'
ROLE = 'orchestrator'
NAME = 'antigravity:orchestrator'
OTHER = 'antigravity:builder'
CHAT_A = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
CHAT_B = '9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d'
ROW_A = 'ag-' + CHAT_A
ROW_B = 'ag-' + CHAT_B


def moment(at):
    return at.strftime('%Y-%m-%dT%H:%M:%S.000Z')


@pytest.fixture
def board(tmp_path, monkeypatch):
    """Acme: guns, ships, terrain running (terrain the coordinator), NAME and OTHER on the outside list, the user's
    home and the chat state folder temp ones, no install prefix file."""
    use_home(monkeypatch, tmp_path / 'home')
    crew(tmp_path)
    folder = project(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    with sessions._writing(folder) as conn:
        for name in (NAME, OTHER):
            store.add_external(conn, name, STAMP)
    monkeypatch.setattr(sessions_ag, 'PREFIX_FILE', tmp_path / 'missing' / 'ag-command.json')
    return folder


def state_dir(tmp_path):
    return tmp_path / 'ag-state'


def env_of(tmp_path, **more):
    return {**me(tmp_path), 'SINTER_AG_STATE': str(state_dir(tmp_path)), **more}


def join(tmp_path, role=ROLE, chat=CHAT_A, at=NOW):
    given = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'ANTIGRAVITY_CONVERSATION_ID': chat}
    assert sessions.main(['ag', 'join', '--role', role], given, at) == 0


def chat_file(tmp_path, row, folder, **data):
    path = state_dir(tmp_path) / 'chats' / f'{row}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'project': str(folder), **data}), encoding='utf-8')
    return path


def built(tmp_path, at=NOW):
    return sessions.build_directory(tmp_path, env_of(tmp_path), at, state_of=alive)


def block(text):
    """The listing's Antigravity block: its heading and rows, up to the next heading."""
    lines = text.splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith('Antigravity ('))
    rows = []
    for line in lines[start + 1:]:
        if not line.startswith(' '):
            break
        rows.append(line)
    return lines[start], rows


# -- chat state ------------------------------------------------------------------------------------------------------

def test_state_dir_from_env_else_home(tmp_path, monkeypatch):
    use_home(monkeypatch, tmp_path / 'home')
    assert ag_rows.ag_state_dir({'SINTER_AG_STATE': str(tmp_path / 's')}) == tmp_path / 's'
    assert ag_rows.ag_state_dir({}) == tmp_path / 'home' / '.gemini' / 'sinter' / 'antigravity'


def test_chat_state_reads_its_project_only(tmp_path):
    folder = project(tmp_path)
    chat_file(tmp_path, ROW_A, folder, seenAt=moment(NOW), busy=True)
    assert ag_rows.chat_state(state_dir(tmp_path), ROW_A, folder) == ag_rows.ChatState(str(folder), moment(NOW), True)
    chat_file(tmp_path, ROW_A, folder, seenAt=7, busy='yes')
    assert ag_rows.chat_state(state_dir(tmp_path), ROW_A, folder) == ag_rows.ChatState(str(folder), None, False)


def test_chat_file_other_project_never_seen(board, tmp_path):
    join(tmp_path)
    chat_file(tmp_path, ROW_A, tmp_path / 'work' / 'Other', seenAt=moment(NOW), busy=True)
    assert ag_rows.chat_state(state_dir(tmp_path), ROW_A, board) == ag_rows.ChatState(None, None, False)
    found = built(tmp_path)
    assert [(row.name, row.seen_at, row.busy) for row in found.antigravity] == [(NAME, None, False)]
    assert 'never seen' in block(sessions.format_directory(found))[1][0]


@pytest.mark.parametrize('text', ['{', '[]', '{"busy": true}', '{"project": 7}', ''])
def test_chat_state_damaged_never_seen(tmp_path, text):
    path = state_dir(tmp_path) / 'chats' / f'{ROW_A}.json'
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding='utf-8')
    assert ag_rows.chat_state(state_dir(tmp_path), ROW_A, project(tmp_path)) == ag_rows.ChatState(None, None, False)
    assert ag_rows.chat_state(state_dir(tmp_path), ROW_B, project(tmp_path)) == ag_rows.ChatState(None, None, False)


def test_project_compared_by_normcase(tmp_path):
    folder = project(tmp_path)
    chat_file(tmp_path, ROW_A, os.path.normcase(str(folder)).upper() if os.name == 'nt' else folder,
              seenAt=moment(NOW), busy=False)
    assert ag_rows.chat_state(state_dir(tmp_path), ROW_A, folder).seen_at == moment(NOW)


def test_busy_and_quiet_by_clock():
    stale = timedelta(seconds=ag_rows.AG_BUSY_STALE_S)
    assert ag_rows.AG_BUSY_STALE_S == 1800
    fresh = ag_rows.ChatState('p', moment(NOW - stale + timedelta(seconds=1)), True)
    old = ag_rows.ChatState('p', moment(NOW - stale - timedelta(seconds=1)), True)
    assert ag_rows.busy_now(fresh, NOW) and ag_rows.quiet_for(fresh, NOW) is None
    assert not ag_rows.busy_now(old, NOW) and ag_rows.quiet_for(old, NOW) == stale + timedelta(seconds=1)
    idle = ag_rows.ChatState('p', moment(NOW - timedelta(minutes=5)), False)
    assert not ag_rows.busy_now(idle, NOW) and ag_rows.quiet_for(idle, NOW) is None
    never = ag_rows.ChatState(None, None, False)
    assert not ag_rows.busy_now(never, NOW) and ag_rows.quiet_for(never, NOW) is None
    assert ag_rows.quiet_for(ag_rows.ChatState('p', 'not a moment', True), NOW) is None


def test_is_ag():
    assert ag_rows.is_ag(ROW_A) and not ag_rows.is_ag(SID_A)
    assert sessions_ag.AG_PREFIX is ag_rows.AG_PREFIX == 'ag-'


# -- the listing -----------------------------------------------------------------------------------------------------

def test_ag_row_lists(board, tmp_path):
    join(tmp_path)
    heading, rows = block(sessions.format_directory(built(tmp_path)))
    assert heading.startswith('Antigravity (1') and len(rows) == 1
    assert NAME in rows[0] and 'never seen' in rows[0] and 'busy' not in rows[0]

    chat_file(tmp_path, ROW_A, board, seenAt=moment(NOW - timedelta(minutes=5)), busy=True)
    found = built(tmp_path)
    assert [(row.name, row.session_id, row.busy, row.quiet) for row in found.antigravity] == [(NAME, ROW_A, True, None)]
    shown = block(sessions.format_directory(found))[1][0]
    assert 'busy, seen 2026-10-06T19:55:00Z' in shown and 'never seen' not in shown

    chat_file(tmp_path, ROW_A, board, seenAt=moment(NOW - timedelta(hours=2)), busy=True)
    found = built(tmp_path)
    assert not found.antigravity[0].busy and found.antigravity[0].quiet == timedelta(hours=2)
    shown = block(sessions.format_directory(found))[1][0]
    assert 'quiet 2 h' in shown and 'busy' not in shown
    assert [row.name for row in found.running] == ['guns', 'ships', 'terrain']


def test_ag_row_status_quoted_and_open_jobs(board, tmp_path):
    put_file(tmp_path, ROW_A, None, name=NAME, updatedAt=STAMP,
             status={'doing': 'Planning\nthe build', 'next': [], 'stuck': '', 'at': STAMP})
    with sessions._writing(board) as conn:
        owner = store.key_of(conn, ROW_A)
        for title in ('Fit the gun', 'Paint the hull'):
            store.new_job(conn, owner, title, 'intake', STAMP, 'command', False)
    found = built(tmp_path)
    assert [(row.status, row.open) for row in found.antigravity] == [('Planning the build', 2)]
    shown = block(sessions.format_directory(found))[1][0]
    assert '(outside, unverified) "Planning the build"' in shown and '(2 open)' in shown


def test_no_block_without_ag_rows(board, tmp_path):
    found = built(tmp_path)
    assert found.antigravity == []
    assert 'Antigravity (' not in sessions.format_directory(found)


def test_ag_rows_leave_dormant(board, tmp_path):
    """Review M1: a joined row is no closed Claude session with a lost transcript: not in the dormant or old lists,
    not in the listing's closed part, not on the board's closed list. A left row is in none of them, nor running."""
    join(tmp_path)
    join(tmp_path, role='builder', chat=CHAT_B, at=NOW - timedelta(days=30))
    found = built(tmp_path)
    closed = [entry.session_id for entry in (*found.dormant, *found.old)]
    assert ROW_A not in closed and ROW_B not in closed
    assert [entry.session_id for entry in sessions_board._closed_on_board(found)] == []
    assert sorted(row.name for row in found.antigravity) == [OTHER, NAME]
    text = sessions.format_directory(found)
    assert 'Registered, not running' not in text and 'Also registered' not in text
    assert 'transcript gone' not in text
    assert found.display[ROW_A] == NAME  # jobs it owns still show its name

    given = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'ANTIGRAVITY_CONVERSATION_ID': CHAT_B}
    assert sessions.main(['ag', 'leave'], given, NOW) == 0
    found = built(tmp_path)
    assert [row.name for row in found.antigravity] == [NAME]
    assert ROW_B not in [entry.session_id for entry in (*found.dormant, *found.old)]


def test_check_has_no_lost_transcript_line(board, tmp_path):
    """Review M1: `check` named a joined row a closed session whose transcript is gone; a Claude one still is."""
    join(tmp_path)
    put_file(tmp_path, SID_D, 'Fits guns', name='armour', updatedAt=STAMP)
    lines = sessions._transcripts_gone(tmp_path, env_of(tmp_path))
    assert [ok for ok, _ in lines] == [False]
    assert 'armour' in lines[0][1] and NAME not in lines[0][1]


# -- resolving -------------------------------------------------------------------------------------------------------

def test_resolve_by_name(board, tmp_path):
    join(tmp_path)
    join(tmp_path, role='builder', chat=CHAT_B)
    given = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'ANTIGRAVITY_CONVERSATION_ID': CHAT_B}
    assert sessions.main(['ag', 'leave'], given, NOW) == 0
    found = built(tmp_path)
    files = sessions.load_session_files(board)
    for pool in ({}, {'files': files}, {'include_closed': True}):
        assert sessions.resolve_session(found, NAME, antigravity=True, **pool) == sessions.Who(NAME, ROW_A)
        assert sessions.resolve_session(found, ROW_A[:11], antigravity=True, **pool) == sessions.Who(NAME, ROW_A)
        assert sessions.resolve_session(found, 'guns', **pool) == sessions.Who('guns', SID_A)
        with pytest.raises(sessions.Refusal) as refused:
            sessions.resolve_session(found, NAME, **pool)
        assert str(refused.value) == ag_rows.AG_TARGET.format(name=NAME)
    with pytest.raises(sessions.UnknownSession):  # a left row is no one's target
        sessions.resolve_session(found, ROW_B[:11], files=files, antigravity=True)


def test_ag_target_line():
    text = ag_rows.AG_TARGET.format(name=NAME)
    assert '\n' not in text and NAME in text
    for verb in ('grant', 'queue', 'send --to external:', 'external release'):
        assert verb in text


# -- a Claude verb refuses -------------------------------------------------------------------------------------------

@pytest.mark.parametrize('target', [NAME, ROW_A[:11]])
def test_adopt_refuses_ag_row(board, tmp_path, target):
    """Review M1: adopt absorbed the row (its _merge deletes it) and took its name. `_closed_target` falls back to
    the name among closed files on any refusal: that fallback skips AG rows too."""
    join(tmp_path)
    before = {payload['sessionId']: payload for payload in _payloads(board)}
    with pytest.raises(sessions.Refusal) as refused:
        sessions.run_adopt(tmp_path, env_of(tmp_path), NOW, target, state_of=alive)
    assert str(refused.value) == ag_rows.AG_TARGET.format(name=NAME)
    assert {payload['sessionId']: payload for payload in _payloads(board)} == before
    assert before[ROW_A]['name'] == NAME


def _payloads(folder):
    with sessions._reading(folder) as conn:
        return store.read_sessions(conn)


CLAUDE_VERBS = [
    ['adopt', NAME],
    ['forget', NAME],
    ['recover-prompt', NAME],
    ['park', NAME, '--reason', 'Waits for the gun'],
    ['plan', 'add', NAME, '--count', '1', '--tasks', 'j1'],
    # wait --on: accepted since j397 (test_wait_outside)
    ['key', NAME, 'on'],
    ['close-ask', NAME],  # final review: pinned (spec: the mod never closes an AG row)
]


@pytest.fixture
def live(tmp_path, monkeypatch):
    """terrain, the coordinator, is this test process: main's own liveness checks (no seam) find it running. NAME
    joined."""
    use_home(monkeypatch, tmp_path / 'home')
    live_record(tmp_path, SID_C)
    write_transcript(tmp_path, SID_C, jsonl(title(SID_C, 'terrain')))
    folder = project(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, os.getpid(), sessions.process_creation_time(os.getpid()))
    with sessions._writing(folder) as conn:
        store.add_external(conn, NAME, STAMP)
    monkeypatch.setattr(sessions_ag, 'PREFIX_FILE', tmp_path / 'missing' / 'ag-command.json')
    join(tmp_path)
    return folder


def _snapshot(folder):
    with sessions._reading(folder) as conn:
        return (store.read_sessions(conn), store.read_coordinator(conn),
                [tuple(row) for row in conn.execute('SELECT * FROM jobs ORDER BY id')])


@pytest.mark.parametrize('argv', CLAUDE_VERBS, ids=[' '.join(argv[:2 if argv[0] == 'plan' else 1])
                                                     for argv in CLAUDE_VERBS])
def test_claude_verbs_refuse_ag_target(live, tmp_path, capsys, argv):
    """Through main, its one write transaction (a refusal keeps what was written before it): AG_TARGET, exit 2,
    the database as it was."""
    before = _snapshot(live)
    capsys.readouterr()
    given = env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_C, CLAUDE_PID=str(os.getpid()))
    assert sessions.main(argv, given, NOW) == 2
    assert capsys.readouterr().out.strip() == ag_rows.AG_TARGET.format(name=NAME)
    assert _snapshot(live) == before


def test_status_stuck_on_ag_row(live, tmp_path, capsys):
    """B3a-M3: a Claude session blocked by a chat's work names it, as before plan B; the status keeps the row id."""
    given = env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_C, CLAUDE_PID=str(os.getpid()))
    argv = ['status', '--doing', 'Fit the gun', '--stuck', 'Waits for the chart', '--on', NAME]
    assert sessions.main(argv, given, NOW) == 0, capsys.readouterr().out
    with sessions._reading(live) as conn:
        row = conn.execute('SELECT stuck, stuck_on FROM statuses JOIN sessions ON sessions.id = statuses.session '
                           'WHERE sessions.conversation_id = ?', (SID_C,)).fetchone()
    assert (row['stuck'], row['stuck_on']) == ('Waits for the chart', ROW_A)


# -- grants, places, queue, board (part 2) ---------------------------------------------------------------------------

DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
FIXTURE = os.path.join(os.path.dirname(__file__), 'fixtures', 'ag_board_sessions.json')


def coordinator_env(tmp_path):
    return env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_C, CLAUDE_PID='102')


def opened(tmp_path, grants=None, **day):
    """The coordinator's record with DAY open (changed by `day`) and these grants."""
    coordinator_file(tmp_path, SID_C, 102, START + 102, day={**DAY, **day}, grants=grants or {})


def ag_grant(count=1, tasks='j1'):
    return {'name': NAME, 'count': count, 'tasks': tasks, 'granted': '2026-10-06T19:30:00Z', 'pid': None,
            'procStart': None}


def test_grant_reaches_ag_row(board, tmp_path, capsys):
    join(tmp_path)
    opened(tmp_path)
    capsys.readouterr()
    assert sessions.run_grant(tmp_path, coordinator_env(tmp_path), NOW, NAME, 1, 'j1', state_of=alive) == 0
    out = capsys.readouterr().out
    assert ag_rows.GRANT_AG_LINE.format(name=NAME, what='its next task', line='j1') in out
    assert 'it sees it at its next turn' in out and 'Send it the handover now' not in out
    grants = sessions.load_coordinator(board).data['grants']
    assert list(grants) == [ROW_A] and grants[ROW_A]['name'] == NAME and grants[ROW_A]['pid'] is None


def test_grant_helpers_see_ag_row(board, tmp_path, capsys):
    join(tmp_path)
    opened(tmp_path, total=2)
    env = coordinator_env(tmp_path)
    assert sessions.run_grant(tmp_path, env, NOW, NAME, 2, 'j1, j2', state_of=alive) == 0
    with pytest.raises(sessions.Refusal) as refused:  # the day total counts the AG row's clearance
        sessions.run_grant(tmp_path, env, NOW, 'guns', 1, 'j3', state_of=alive)
    assert "today's total of 2: 0 started, 2 cleared for other sessions" in str(refused.value)
    capsys.readouterr()
    assert sessions.run_grants(tmp_path, env, NOW, state_of=alive) == 0
    out = capsys.readouterr().out
    assert f'{NAME}: 2 of 2 left (j1, j2)' in out and 'not running' not in out
    assert sessions.run_grant(tmp_path, env, NOW, NAME, 0, state_of=alive) == 0
    assert f'{NAME} is no longer cleared' in capsys.readouterr().out
    assert ROW_A not in sessions.load_coordinator(board).data['grants']
    assert sessions.run_grants(tmp_path, env, NOW, state_of=alive) == 0
    assert f'taken back: {NAME} at' in capsys.readouterr().out
    assert sessions.run_grant(tmp_path, env, NOW, 'guns', 2, 'j3', state_of=alive) == 0  # its clearance freed


def test_day_roll_keeps_ag_grant_while_its_job_is_current(board, tmp_path):
    join(tmp_path)
    assert sessions_day._carried_grants(board, {ROW_A: ag_grant()}) == {}
    with sessions._writing(board) as conn:
        store.new_job(conn, store.key_of(conn, ROW_A), 'Fit the gun', 'intake', STAMP, 'command', True)
    assert sessions_day._carried_grants(board, {ROW_A: ag_grant()}) == {ROW_A: ag_grant()}


def test_queue_to_ag_row(board, tmp_path, capsys):
    join(tmp_path)
    assert sessions.run_queue(tmp_path, coordinator_env(tmp_path), NOW, NAME, job='Fit the gun',
                              state_of=alive, work=True) == 0
    assert sessions.run_queue(tmp_path, env_of(tmp_path), NOW, NAME, job='Paint the hull',
                              state_of=alive, work=True) == 0  # guns
    with sessions._reading(board) as conn:
        titles = sorted(row['title'] for row in store.open_jobs(conn, store.key_of(conn, ROW_A)))
    assert titles == ['Fit the gun', 'Paint the hull']
    assert built(tmp_path).antigravity[0].open == 2


def test_send_to_ag_row_files_for_its_row(board, tmp_path, monkeypatch, capsys):
    """Pi spec D3 [I7]: send --external files work for a bound Antigravity row as for a session, keyed by its row
    id, uncleared until the coordinator clears it (it was refused before)."""
    join(tmp_path)
    monkeypatch.chdir(board)
    given = {'CLAUDE_CONFIG_DIR': str(tmp_path), 'SINTER_AG_STATE': str(state_dir(tmp_path))}
    capsys.readouterr()
    assert sessions.run_send(tmp_path, given, NOW, OTHER, NAME, 'Fit the gun', None, state_of=alive) == 0
    assert f'for {NAME}: waits for the coordinator' in capsys.readouterr().out
    with sessions._reading(board) as conn:
        owners = [row['owner'] for row in conn.execute("SELECT owner FROM jobs WHERE origin = 'external'")]
        assert owners == [store.key_of(conn, ROW_A)]


@pytest.mark.parametrize('busy, age, granted, place', [
    (True, timedelta(minutes=5), False, 'busy'),
    (True, timedelta(hours=2), False, None),  # quiet: no place for busy
    (False, timedelta(minutes=5), True, 'cleared'),
    (True, timedelta(hours=2), True, 'cleared'),  # quiet, its clearance holds it
    (False, timedelta(minutes=5), False, None),
])
def test_places_count_ag(board, tmp_path, busy, age, granted, place):
    join(tmp_path)
    opened(tmp_path, grants={ROW_A: ag_grant()} if granted else None)
    chat_file(tmp_path, ROW_A, board, seenAt=moment(NOW - age), busy=busy)
    found = sessions.build_directory(tmp_path, coordinator_env(tmp_path), NOW, state_of=alive)
    coordinator = sessions.load_coordinator(board)
    working = [row for row in sessions_day._working(coordinator, found, None, NOW) if row.session_id == ROW_A]
    assert [sessions_day._place(coordinator, row, found, NOW) for row in working] == ([place] if place else [])


@pytest.mark.parametrize('age, held', [(timedelta(hours=3), 180), (timedelta(minutes=45), 45),
                                       (timedelta(minutes=10), None)])
def test_cleared_quiet_or_idle_ag_row_holding_the_place_is_named(board, tmp_path, capsys, age, held):
    """B3a-M4, N4: a chat cleared, idle or quiet HOLD_IDLE_MINUTES+ by its hook's last sight, holding the one place
    ships waits for: the board's j78 line names it and the release that frees it."""
    join(tmp_path)
    opened(tmp_path, grants={ROW_A: ag_grant()}, atOnce=1)
    chat_file(tmp_path, ROW_A, board, seenAt=moment(NOW - age), busy=age > timedelta(hours=1))
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': '', 'next': ['fit the guns'], 'stuck': '',
                                                'at': '2026-10-06T19:00:00Z'})
    capsys.readouterr()
    assert sessions_board.run_board(tmp_path, coordinator_env(tmp_path), NOW, state_of=alive, brief=True) == 0
    line = (f'{NAME} cleared and idle {held} min, holding a place: grant {NAME} --count 0 frees it')
    assert (line in capsys.readouterr().out.splitlines()) is (held is not None)


def test_busy_ag_row_fills_the_places(board, tmp_path):
    join(tmp_path)
    opened(tmp_path, atOnce=1)
    chat_file(tmp_path, ROW_A, board, seenAt=moment(NOW - timedelta(minutes=5)), busy=True)
    with pytest.raises(sessions.Refusal) as refused:
        sessions.run_grant(tmp_path, coordinator_env(tmp_path), NOW, 'guns', 1, 'j3', state_of=alive)
    assert f'1 sessions hold places ({NAME}: busy)' in str(refused.value)


def test_board_json_antigravity(tmp_path, monkeypatch):
    """The setup the fixture was taken with, before the AG row class (temp fixture maker): sessions[] unchanged."""
    crew(tmp_path, statuses=('busy', 'idle', 'idle'))
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={SID_A: {
        'name': 'guns', 'count': 2, 'tasks': 'j1, j2', 'granted': '2026-10-06T19:30:00Z', 'pid': 100,
        'procStart': str(START + 100)}})
    folder = project(tmp_path)
    with sessions._writing(folder) as conn:
        store.add_external(conn, NAME, STAMP)
    use_home(monkeypatch, tmp_path / 'home')
    monkeypatch.setattr(sessions_ag, 'PREFIX_FILE', tmp_path / 'no-prefix.json')
    assert sessions.main(['ag', 'join', '--role', ROLE],
                         {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'ANTIGRAVITY_CONVERSATION_ID': CHAT_A}, NOW) == 0
    with sessions._writing(folder) as conn:
        payload = next(item for item in store.read_sessions(conn) if item['sessionId'] == ROW_A)
        store.write_session(conn, {**payload, 'status': {'doing': 'Planning the build', 'next': [], 'stuck': '',
                                                         'at': STAMP}}, STAMP)
    env = {**me(tmp_path, sid=SID_C, pid=102), 'SINTER_AG_STATE': str(tmp_path / 'ag-state')}

    def board_of():
        caller = sessions.find_caller(tmp_path, env)
        found = sessions.build_directory(tmp_path, env, NOW, alive, caller=caller)
        files = sessions.load_session_files(caller.root)
        return (sessions.board_data(tmp_path, caller, found, files, NOW, alive, env),
                sessions.format_board(tmp_path, caller, found, files, NOW, alive, env=env))

    data, text = board_of()
    shown = json.dumps(data['sessions'], indent=1, ensure_ascii=False) + '\n'
    with open(FIXTURE, encoding='utf-8') as fixture:  # universal newlines: git stores it LF
        assert shown == fixture.read()
    assert 'ag-' not in shown
    assert data['antigravity'] == [{'name': NAME, 'id': ROW_A, 'status': '(outside, unverified) "Planning the build"',
                                    'seenAt': None, 'busy': False, 'quietSeconds': None, 'open': 0, 'place': None}]
    assert NAME in block(text)[1][0] and 'never seen' in block(text)[1][0]

    grants = sessions.load_coordinator(folder).data['grants']
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={**grants, ROW_A: ag_grant()})
    chat_file(tmp_path, ROW_A, folder, seenAt=moment(NOW - timedelta(hours=2)), busy=True)
    data, text = board_of()
    assert data['antigravity'][0] == {
        'name': NAME, 'id': ROW_A, 'status': '(outside, unverified) "Planning the build"',
        'seenAt': '2026-10-06T18:00:00Z', 'busy': False, 'quietSeconds': 7200, 'open': 0, 'place': 'cleared'}
    assert data['day']['working'] == 2  # guns cleared, the AG row cleared
    row = block(text)[1][0]
    assert 'quiet 2 h' in row and 'holds a place: cleared' in row


def test_future_or_out_of_range_seen_at_is_never_seen(board, tmp_path):
    """B3a-M2: a seenAt ahead of now (past the clock grace) or out of datetime's range reads as never seen: neither
    busy for good nor a crashed listing."""
    join(tmp_path)
    for seen in (moment(NOW + timedelta(days=1)), '0001-01-01T00:00:00+01:00', '9999-12-31T23:59:59-01:00'):
        chat_file(tmp_path, ROW_A, board, seenAt=seen, busy=True)
        found = built(tmp_path)
        assert [(row.seen_at, row.busy, row.quiet) for row in found.antigravity] == [(None, False, None)], seen
        assert 'never seen' in block(sessions.format_directory(found))[1][0]
    chat_file(tmp_path, ROW_A, board, seenAt=moment(NOW + timedelta(seconds=30)), busy=True)
    assert built(tmp_path).antigravity[0].busy  # within the grace: a clock a little ahead
