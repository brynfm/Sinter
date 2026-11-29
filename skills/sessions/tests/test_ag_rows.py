"""Antigravity rows as a third class on the board (spec D2): the chat state its hook writes, busy or quiet by an
injected clock, the listing's Antigravity block, out of the closed lists, resolved by name; a Claude verb (adopt)
refuses one. Every run on a temp project and a temp chat state folder; never ~/.gemini."""
import json
import os
from datetime import timedelta

import pytest

import sessions_ag
import sessions_ag_rows as ag_rows
import sessions_board
from helpers import (NOW, SID_A, SID_C, SID_D, START, alive, coordinated, coordinator_file, crew, me, project,
                     put_file, sessions, store, use_home)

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
    return {**me(tmp_path), 'CIDE_AG_STATE': str(state_dir(tmp_path)), **more}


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
    assert ag_rows.ag_state_dir({'CIDE_AG_STATE': str(tmp_path / 's')}) == tmp_path / 's'
    assert ag_rows.ag_state_dir({}) == tmp_path / 'home' / '.gemini' / 'cide' / 'antigravity'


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
