"""S2 D5 (j535 T1): a Codex chat, or any caller a non-Claude harness started, never gets the user's board view. The
user = no session id AND a readable process walk with no harness marker (UNPROVEN counts). A walk whose nearest marked
row is not Claude: no outside work and no relayed answers (none stamped shown), whatever session id its env carries."""
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

import role_identity
import sessions_board
import sessions_caller_proof
import sessions_external as external
import sessions_publish as publish
import sessions_user_view as user_view
from helpers import NOW, SID_A, SID_C, alive, me, project, sessions, store
from sessions_base import FILES_DIR
from test_ask_remote import crewed  # noqa: F401 - the fixture
from test_relayed import LINE, logged, relayed, typed

REAL_PROCESS_WALK = user_view.process_walk  # bound at import, before the conftest fixture swaps it per test
REAL_READ_WALK = role_identity.read_walk  # likewise: conftest makes the real one raise
NAME = 'antigravity:builder'
STAMP = '2026-10-06T20:00:00Z'
LATER = NOW + timedelta(hours=1)


def proc(pid, name, arguments=None):
    return role_identity.Proc(pid=pid, parent=pid - 1, name=name, created=pid, command='', arguments=arguments)


PYTHON = proc(9, 'python.exe')
TERMINAL = [PYTHON, proc(8, 'pwsh.exe'), proc(7, 'WindowsTerminal.exe')]
CODEX = [PYTHON, proc(8, 'pwsh.exe'), proc(7, 'codex.exe')]
CLAUDE = [PYTHON, proc(8, 'bash.exe'), proc(7, 'claude.exe')]
UNPROVEN_NODE = [PYTHON, proc(8, 'node.exe'), proc(7, 'claude.exe')]  # node with no exact argv: UNPROVEN


@pytest.fixture
def room(crewed, monkeypatch):  # noqa: F811 - the imported fixture
    """test_ask_remote's crew (terrain, SID_C, the coordinator); one uncleared outside job from NAME; guns's ask
    answered by a relay, the user's prompt typed after it, so a board showing the row stamps it shown."""
    monkeypatch.chdir(project(crewed))
    with sessions._writing(project(crewed)) as conn:
        store.add_external(conn, NAME, STAMP)
    assert external.run_send(crewed, {'CLAUDE_CONFIG_DIR': str(crewed)}, NOW, NAME, 'guns', 'Fix the gun', None,
                             state_of=alive) == 0
    relayed(crewed)
    typed(crewed)  # NOW + 1 h
    return crewed


def walking(monkeypatch, walk):
    monkeypatch.setattr(user_view, 'process_walk', lambda: walk)


def user(root):
    return {'CLAUDE_CONFIG_DIR': str(root)}  # no session in the env


def coordinator(root):
    return me(root, sid=SID_C, pid=102)


def board(root, env, capsys, as_json=False):
    capsys.readouterr()
    assert sessions_board.run_board(root, env, LATER, state_of=alive, as_json=as_json) == 0
    out = capsys.readouterr().out
    return json.loads(out) if as_json else out


def shown_at(root):
    return [row['shown_at'] for row in logged(root)]


def hidden(root, env, capsys):
    """Neither board shows outside work nor a relayed answer."""
    data = board(root, env, capsys, as_json=True)
    text = board(root, env, capsys)
    return (data['outside'] == [] and data['outsideMore'] == 0 and 'relayedAnswers' not in data
            and 'from outside' not in text and 'Relayed answers:' not in text)


def test_codex_walk_board_json_has_no_outside_and_no_relayed(room, capsys, monkeypatch):
    walking(monkeypatch, CODEX)
    data = board(room, user(room), capsys, as_json=True)
    assert data['outside'] == [] and data['outsideMore'] == 0 and 'relayedAnswers' not in data
    assert hidden(room, user(room), capsys)


def test_codex_walk_board_stamps_no_relayed_answer(room, capsys, monkeypatch):
    walking(monkeypatch, CODEX)
    board(room, user(room), capsys, as_json=True)
    board(room, user(room), capsys)
    assert shown_at(room) == [None]
    walking(monkeypatch, TERMINAL)  # control: the user's own board stamps it
    board(room, user(room), capsys, as_json=True)
    assert shown_at(room) != [None]


def test_unreadable_walk_is_not_user_view(room, capsys, monkeypatch):
    assert not user_view.is_user_view('', None) and not user_view.non_claude_walk(None)
    walking(monkeypatch, None)
    assert hidden(room, user(room), capsys)
    assert shown_at(room) == [None]


def test_a_clean_walk_in_a_bash_sandbox_is_not_user_view(monkeypatch):
    # j729: a Claude command there with no session id would read as the user: its walk is cut at the sandbox's pid 1
    monkeypatch.setattr(role_identity, 'BASH_SANDBOX', lambda: True)
    assert not user_view.is_user_view('', TERMINAL) and not user_view.is_user_view(None, TERMINAL)


def test_terminal_walk_without_harness_is_user_view(room, capsys, monkeypatch):
    assert user_view.is_user_view('', TERMINAL) and user_view.is_user_view(None, TERMINAL)
    assert not user_view.is_user_view(SID_C, TERMINAL) and not user_view.non_claude_walk(TERMINAL)
    walking(monkeypatch, TERMINAL)
    text = board(room, user(room), capsys)
    assert any(line.startswith('from outside') for line in text.splitlines()) and LINE in text


def test_claude_session_view_unchanged(room, capsys, monkeypatch):
    assert not user_view.non_claude_walk(CLAUDE) and not user_view.is_user_view('', CLAUDE)
    walking(monkeypatch, CLAUDE)
    data = board(room, coordinator(room), capsys, as_json=True)
    assert len(data['outside']) == 1 and data['relayedAnswers'][0]['sessionId'] == SID_A
    guns = board(room, me(room, sid=SID_A, pid=100), capsys, as_json=True)
    assert guns['outside'] == [] and len(guns['relayedAnswers']) == 1  # an ordinary session: no outside, as before


def test_process_walk_shares_the_one_walk_per_process(monkeypatch):
    """T4-M2: the board's and msg verbs' walk is role_identity's per-process one, find_caller's proof read included."""
    reads = []
    monkeypatch.setattr(role_identity, 'read_walk', REAL_READ_WALK)  # conftest makes it raise; WALKS starts empty
    monkeypatch.setattr(role_identity, '_walk_here', lambda pid: reads.append(pid))  # unreadable: None, cached too
    assert REAL_PROCESS_WALK() is None and REAL_PROCESS_WALK() is None
    assert sessions_caller_proof.caller_walk() is None
    assert len(reads) == 1
    monkeypatch.setattr(role_identity, 'os', SimpleNamespace(getpid=lambda: -7))  # another process reads its own
    REAL_PROCESS_WALK()
    assert len(reads) == 2


def test_unproven_node_row_is_not_user_view(room, capsys, monkeypatch):
    assert role_identity.nearest_harness(UNPROVEN_NODE) is None  # j670: why the check never reads nearest_harness
    assert not user_view.is_user_view('', UNPROVEN_NODE) and user_view.non_claude_walk(UNPROVEN_NODE)
    walking(monkeypatch, UNPROVEN_NODE)
    assert hidden(room, user(room), capsys)


def test_codex_walk_with_forged_coordinator_session_id_sees_no_outside_no_relayed(room, capsys, monkeypatch):
    walking(monkeypatch, CODEX)
    assert hidden(room, coordinator(room), capsys)
    assert shown_at(room) == [None]
    walking(monkeypatch, CLAUDE)  # control: the same env from the coordinator's own Claude Code
    assert len(board(room, coordinator(room), capsys, as_json=True)['outside']) == 1


def test_codex_walk_with_forged_ordinary_session_id_sees_no_outside_no_relayed(room, capsys, monkeypatch):
    """Review T1-M2: guns's own id (the relayed answer is for guns) from a Codex chat."""
    walking(monkeypatch, CODEX)
    assert hidden(room, me(room, sid=SID_A, pid=100), capsys)
    assert shown_at(room) == [None]


def published(root, env, capsys, monkeypatch):
    """`board --publish` once (page files from a temp folder): board-data.js's board."""
    folder = root / 'page'
    folder.mkdir(exist_ok=True)
    for name in publish.PAGE_FILES:
        (folder / name).write_text('x', encoding='utf-8')
    monkeypatch.setattr(publish, 'page_folder', lambda: folder)
    monkeypatch.setattr(publish, 'start_detached_update', lambda root, minutes: True)
    assert publish.run_publish(root, env, LATER, state_of=alive) == 0
    capsys.readouterr()
    text = (project(root) / FILES_DIR / 'dashboard' / 'board-data.js').read_text(encoding='utf-8')
    return publish._parse_board_data(text)['board']


def test_codex_walk_publish_writes_no_relayed_answers(room, capsys, monkeypatch):
    """Review T1-I1: the publish path passes no relayed list; the board's own read is guarded the same."""
    walking(monkeypatch, CODEX)
    data = published(room, user(room), capsys, monkeypatch)
    assert 'relayedAnswers' not in data and data['outside'] == []
    assert 'relayedAnswers' not in published(room, coordinator(room), capsys, monkeypatch)
    walking(monkeypatch, TERMINAL)  # control: the user's own publish carries it
    assert len(published(room, user(room), capsys, monkeypatch)['relayedAnswers']) == 1


def test_unproven_session_id_is_neither_user_nor_session(room, capsys, monkeypatch):
    """j676 seam: an env id not bound to the process above (forged, or another harness's) reads as no id, yet the
    caller is not the user: no outside work, no relayed answer, none stamped shown."""
    walking(monkeypatch, TERMINAL)
    monkeypatch.setattr(sessions_caller_proof, 'PROVE', lambda *args, **kwargs: sessions_caller_proof.Proof('', True, None))
    assert hidden(room, coordinator(room), capsys)
    assert shown_at(room) == [None]


def test_cut_walk_with_codex_thread_id_is_not_user_view(monkeypatch):
    """Ruling d410 / S2 D5: the sandboxed desktop's cut walk (T0 183843) with a Codex thread id is a chat, never the
    user; the same walk without it is the user's terminal. Default env = this process's."""
    cut = [PYTHON, proc(8, 'pwsh.exe')]
    assert user_view.is_user_view('', cut, {}) and user_view.is_user_view('', cut)
    assert not user_view.is_user_view('', cut, {'CODEX_THREAD_ID': 'thread-0001-fixture'})
    monkeypatch.setenv('CODEX_THREAD_ID', 'thread-0001-fixture')
    assert not user_view.is_user_view('', cut)
