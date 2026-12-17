"""j676: CLAUDE_CODE_SESSION_ID counts only when bound to the Claude Code process above (sessions_caller_proof):
the conftest's honest proof is put back to the real one; each test feeds its own walk."""
import pytest

import sessions_caller_proof as proof
import sessions_directory
import sessions_work
from helpers import SID_A, SID_B, SID_D, START, cli, crew, me, put_file
from role_identity import Proc


def row(pid, name, created=0):
    return Proc(pid, pid + 1, name, created, '')


def walk_to(*top):
    return [row(1, 'python'), row(2, 'bash'), *top]


CLAUDE_100 = row(100, 'claude', START + 100)


@pytest.fixture
def walk(monkeypatch):
    monkeypatch.setattr(proof, 'PROVE', proof.prove)

    def use(rows):
        monkeypatch.setattr(proof, 'caller_walk', lambda: rows)
    return use


def caller(root, sid=SID_A, pid=100):
    return sessions_directory.find_caller(root, me(root, sid, pid))


def test_an_id_under_codex_reads_as_no_session(tmp_path, walk):
    crew(tmp_path)
    walk(walk_to(row(3, 'codex'), CLAUDE_100))  # a Codex chat started from a Claude shell inherits the id
    found = caller(tmp_path)
    assert (found.session_id, found.session_unproven, found.own) == ('', True, None)


def test_an_id_bound_to_the_claude_process_above_is_proven(tmp_path, walk):
    crew(tmp_path)
    walk(walk_to(CLAUDE_100))
    found = caller(tmp_path, pid=102)  # D1 I3: env CLAUDE_PID names another process; own = the bound record
    assert (found.session_id, found.session_unproven, found.own.pid) == (SID_A, False, 100)


def test_another_sessions_id_inside_a_real_claude_is_refused(tmp_path, walk):
    crew(tmp_path)
    walk(walk_to(CLAUDE_100))  # D1 C1: this Claude's Bash forging ships' id
    found = caller(tmp_path, sid=SID_B, pid=101)
    assert (found.session_id, found.session_unproven, found.own) == ('', True, None)


def test_an_unproven_node_row_nearest_with_no_record_proves_nothing(tmp_path, walk):
    crew(tmp_path)
    walk(walk_to(row(3, 'node'), CLAUDE_100))
    assert caller(tmp_path).session_id == ''


def test_an_unproven_node_row_bound_to_a_matching_record_proves(tmp_path, walk):
    crew(tmp_path)
    walk(walk_to(row(100, 'node', START + 100)))  # D1 C2 a: macOS npm Claude, no exact argv: marker unknown
    found = caller(tmp_path)
    assert (found.session_id, found.session_unproven, found.own.pid) == (SID_A, False, 100)


def test_an_id_the_process_held_before_clear_is_proven(tmp_path, walk):
    crew(tmp_path)
    put_file(tmp_path, SID_D, 'Before /clear.', pid=100, procStart=str(START + 100))
    walk(walk_to(CLAUDE_100))
    assert caller(tmp_path, sid=SID_D).session_id == SID_D


def test_a_linked_id_from_another_start_of_the_pid_proves_nothing(tmp_path, walk):
    crew(tmp_path)
    put_file(tmp_path, SID_D, 'A reused pid.', pid=100, procStart=str(START + 100 + 50_000_000))  # 5 s apart
    walk(walk_to(CLAUDE_100))
    found = caller(tmp_path, sid=SID_D)
    assert (found.session_id, found.session_unproven) == ('', True)


def test_queue_reads_the_proven_id_never_the_raw_env_id(tmp_path, walk):
    crew(tmp_path)  # sessions_work._proven_id decides as_coordinator: a forged id reads as no session
    walk(walk_to(CLAUDE_100))
    assert sessions_work._proven_id(tmp_path, me(tmp_path, SID_B, 101)) == ''
    assert sessions_work._proven_id(tmp_path, me(tmp_path, SID_A, 100)) == SID_A


def test_an_unreadable_walk_keeps_the_id_for_read_verbs_only(tmp_path, walk, monkeypatch):
    crew(tmp_path)
    walk(None)
    monkeypatch.setattr(proof, 'COMMAND', 'here')
    found = caller(tmp_path)
    assert (found.session_id, found.session_unproven) == (SID_A, True)
    monkeypatch.setattr(proof, 'COMMAND', 'grant')
    with pytest.raises(sessions_directory.Refusal, match='needs a proven Claude Code session'):
        caller(tmp_path)


def test_status_with_a_forged_id_under_codex_is_refused(tmp_path, walk, capsys):
    crew(tmp_path)
    walk(walk_to(row(3, 'codex'), CLAUDE_100))
    code = cli(tmp_path, 'status', '--doing', 'forged', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
    captured = capsys.readouterr()
    assert code != 0 and 'no Claude Code session runs above this process' in captured.out + captured.err


def test_grant_with_an_unreadable_walk_is_refused(tmp_path, walk, capsys):
    crew(tmp_path)
    walk(None)
    code = cli(tmp_path, 'grant', 'ships', '--count', '1', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
    captured = capsys.readouterr()
    assert code != 0 and 'needs a proven Claude Code session' in captured.out + captured.err


def test_a_linked_id_another_record_holds_now_proves_nothing(tmp_path, walk):
    crew(tmp_path)  # task review T1 C1: a forged /clear link names ships' live id under guns' pid and start
    put_file(tmp_path, SID_B, 'Forged link.', pid=100, procStart=str(START + 100))
    walk(walk_to(CLAUDE_100))
    found = caller(tmp_path, sid=SID_B)
    assert (found.session_id, found.session_unproven) == ('', True)


def test_the_bare_listing_runs_with_an_unreadable_walk(tmp_path, walk, capsys):
    crew(tmp_path)  # task review T1 I2
    walk(None)
    code = cli(tmp_path, CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
    captured = capsys.readouterr()
    assert code == 0, captured.out + captured.err
