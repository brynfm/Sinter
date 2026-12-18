"""j676: CLAUDE_CODE_SESSION_ID counts only when bound to the Claude Code process above (sessions_caller_proof):
the conftest's honest proof is put back to the real one; each test feeds its own walk."""
import pytest

import sessions_base
import sessions_caller_proof as proof
import sessions_check
import sessions_directory
import sessions_work
from helpers import SANDBOX, SID_A, SID_B, SID_D, START, cli, crew, me, put_file, viewed_from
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


# -- j726: the Linux Bash sandbox (bubblewrap): the walk is readable but ends at the namespace's own pid 1 ----------

SANDBOX_PID_ONE = Proc(1, 0, '3', START, '/proc/self/fd/3 /bin/bash -c')  # the runtime's fd exec: no host row above


def in_sandbox(root, monkeypatch, walk, nested=True, above=()):
    """crew's records carry the host's namespace; this command reads another one of the same machine."""
    crew(root)
    viewed_from(root, monkeypatch, SANDBOX, nested)
    walk([row(5, 'python'), row(4, 'bash'), *above, SANDBOX_PID_ONE])


def test_an_id_whose_own_record_is_out_of_view_in_the_sandbox_is_trusted(tmp_path, walk, monkeypatch, capsys):
    in_sandbox(tmp_path, monkeypatch, walk)
    found = caller(tmp_path)
    assert (found.session_id, found.session_unproven, found.own.pid) == (SID_A, False, 100)
    code = cli(tmp_path, 'status', '--doing', 'sandboxed', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
    captured = capsys.readouterr()
    assert code == 0, captured.out + captured.err


def test_in_the_sandbox_an_id_its_own_record_does_not_hold_is_refused(tmp_path, walk, monkeypatch, capsys):
    in_sandbox(tmp_path, monkeypatch, walk)
    assert caller(tmp_path, sid=SID_D).session_id == ''  # forged: no record holds it
    assert caller(tmp_path, sid=SID_B).session_id == ''  # ships' id under guns' pid
    code = cli(tmp_path, 'status', '--doing', 'forged', CLAUDE_CODE_SESSION_ID=SID_D, CLAUDE_PID='100')
    captured = capsys.readouterr()
    assert code != 0 and 'no Claude Code session runs above this process' in captured.out + captured.err


def test_an_out_of_view_record_without_the_kernels_nested_word_proves_nothing(tmp_path, walk, monkeypatch):
    in_sandbox(tmp_path, monkeypatch, walk, nested=False)  # pidDomain is writable by any same-user process
    assert caller(tmp_path).session_id == ''


def test_in_the_sandbox_a_codex_chat_holding_a_claude_shells_env_is_refused(tmp_path, walk, monkeypatch):
    in_sandbox(tmp_path, monkeypatch, walk, above=[row(3, 'codex')])  # review C1: Codex in its own bwrap
    assert caller(tmp_path).session_id == ''
    in_sandbox(tmp_path, monkeypatch, walk)
    found = sessions_directory.find_caller(tmp_path, {**me(tmp_path), 'CODEX_THREAD_ID': 't1'})
    assert found.session_id == ''


def test_in_the_sandbox_an_unreadable_walk_still_takes_the_rule(tmp_path, walk, monkeypatch):
    in_sandbox(tmp_path, monkeypatch, walk)  # a sandbox walk that cannot be read (a denied row)
    walk(None)
    found = caller(tmp_path)
    assert (found.session_id, found.session_unproven) == (SID_A, False)
    codex = {**me(tmp_path), 'CODEX_THREAD_ID': 't1'}
    monkeypatch.setattr(proof, 'COMMAND', 'status')
    with pytest.raises(sessions_directory.Refusal, match='needs a proven Claude Code session'):
        sessions_directory.find_caller(tmp_path, codex)  # no rule under Codex: identity-free verbs only


def test_in_the_sandbox_a_terminal_only_verb_is_refused_without_a_session_id(monkeypatch):
    # j729 review I1: `env -u CLAUDE_CODE_SESSION_ID` there; the process list is cut at the sandbox's pid 1
    monkeypatch.setattr(sessions_base, 'PID_NAMESPACE_NESTED', lambda: True)
    with pytest.raises(sessions_directory.Refusal, match='own terminal'):
        sessions_directory._terminal_only({}, processes=lambda: [])
    monkeypatch.setattr(sessions_base, 'PID_NAMESPACE_NESTED', lambda: False)
    sessions_directory._terminal_only({}, processes=lambda: [])  # the user's terminal


def test_check_proves_one_identity_verb_dry(tmp_path, walk, monkeypatch, capsys):
    in_sandbox(tmp_path, monkeypatch, walk)
    sessions_check.run_check(tmp_path, me(tmp_path))
    assert "ok    identity verbs (job, status, go) take this session's id" in capsys.readouterr().out
    sessions_check.run_check(tmp_path, me(tmp_path, sid=SID_D))
    assert 'FAIL  identity verbs (job, status, go) refuse this session' in capsys.readouterr().out
    assert proof.COMMAND is None  # the dry run puts the running verb back
