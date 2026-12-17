"""`after-clear` (Robin, 2026-10-18): Claude Code's SessionEnd hook, reason clear, stamps the ending conversation's file
with the process that goes on, so the conversation after the /clear carries it over (`_continued`). A file's process is
stamped at registration only, and a VS Code restart resumes every conversation in a new process: without this, a
session cleared after a restart lost its status line, its queue and its jobs (server auth, 2026-10-18)."""
import io
import json

import sessions
import sessions_caller_proof as caller_proof
from helpers import NOW, SID_A, SID_B, SID_D, START, crew, directory, me, project, put_file, read_file, write_record
from role_identity import Proc

OLD_PID = 77  # guns registered in process 77; a VS Code restart resumed it in process 100


def end(sid=SID_A, reason='clear'):
    return json.dumps({'session_id': sid, 'hook_event_name': 'SessionEnd', 'reason': reason})


def restarted_guns(root):
    crew(root)
    put_file(root, SID_A, 'Weapons.', pid=OLD_PID, procStart=str(START + OLD_PID))


def guns_after_clear(root):
    write_record(root, 100, SID_D)  # process 100 now holds conversation D
    return next(row for row in directory(root).running if row.session_id == SID_D)


def test_without_the_stamp_a_restarted_sessions_clear_loses_its_file(tmp_path):
    restarted_guns(tmp_path)
    guns = guns_after_clear(tmp_path)
    assert not guns.changed and guns.note is None


def test_a_clear_stamps_the_ending_conversations_file_with_the_process_that_goes_on(tmp_path, capsys):
    restarted_guns(tmp_path)
    assert sessions.run_after_clear(tmp_path, me(tmp_path), end()) == 0
    data = read_file(tmp_path)
    assert (data['pid'], data['procStart'], data['note']) == (100, str(START + 100), 'Weapons.')
    guns = guns_after_clear(tmp_path)
    assert guns.changed and guns.note == 'Weapons.'
    assert capsys.readouterr().out == ''  # a hook's output: nothing to say


def test_an_end_that_is_not_a_clear_stamps_nothing(tmp_path):
    # /resume in the process moves it to a conversation that has its own file
    restarted_guns(tmp_path)
    assert sessions.run_after_clear(tmp_path, me(tmp_path), end(reason='resume')) == 0
    assert read_file(tmp_path)['pid'] == OLD_PID


def test_a_conversation_with_no_file_or_a_project_not_set_up_is_left_alone(tmp_path):
    restarted_guns(tmp_path)
    assert sessions.run_after_clear(tmp_path, me(tmp_path), end(sid=SID_D)) == 0
    elsewhere = project(tmp_path, 'Elsewhere', set_up=False)
    write_record(tmp_path, 100, SID_A, cwd=str(elsewhere))
    assert sessions.run_after_clear(tmp_path, me(tmp_path), end()) == 0
    assert read_file(tmp_path)['pid'] == OLD_PID


def test_bad_input_is_left_alone(tmp_path):
    restarted_guns(tmp_path)
    for text in ('{not json', '[]', json.dumps({'session_id': '../x', 'reason': 'clear'}), ''):
        assert sessions.run_after_clear(tmp_path, me(tmp_path), text) == 0
    assert read_file(tmp_path)['pid'] == OLD_PID


def stdin(monkeypatch, text):
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(b'\xef\xbb\xbf' + text.encode('utf-8'))))


def test_the_cli_reads_the_hook_input_from_stdin(tmp_path, monkeypatch):
    restarted_guns(tmp_path)
    stdin(monkeypatch, end())
    assert sessions.main(['after-clear'], me(tmp_path), NOW) == 0
    assert read_file(tmp_path)['pid'] == 100


def real_proof(monkeypatch, claude_pid):
    """j676: the real sessions_caller_proof.prove, the walk python -> bash -> claude `claude_pid` (its record's start)."""
    monkeypatch.setattr(caller_proof, 'PROVE', caller_proof.prove)
    walk = [Proc(1, 2, 'python', 0, ''), Proc(2, claude_pid, 'bash', 0, ''),
            Proc(claude_pid, claude_pid + 1, 'claude', START + claude_pid, '')]
    monkeypatch.setattr(caller_proof, 'caller_walk', lambda: walk)


def test_a_session_cannot_stamp_another_sessions_file(tmp_path, monkeypatch):
    # j676 T1 C1 (review's shape): ships (101) runs after-clear from its own shell, stdin naming guns' conversation:
    # a stamp would link guns' id to ships' process, and ships could then act as guns
    restarted_guns(tmp_path)
    real_proof(monkeypatch, 101)
    stdin(monkeypatch, end(sid=SID_A))
    assert sessions.main(['after-clear'], me(tmp_path, SID_B, 101), NOW) == 0
    assert read_file(tmp_path)['pid'] == OLD_PID


def test_a_proven_session_stamps_its_own_ending_conversation(tmp_path, monkeypatch):
    restarted_guns(tmp_path)  # record 100 still holds A at SessionEnd: the proven id is the ending one
    real_proof(monkeypatch, 100)
    assert sessions.run_after_clear(tmp_path, me(tmp_path), end()) == 0
    assert read_file(tmp_path)['pid'] == 100
