"""Tests for kept roles: a closed session's file is never deleted by the listing, and `forget` deletes one on the
user's word (stage D, spec D1)."""
import os
from datetime import timedelta

import pytest

import sessions
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, directory, jsonl,
                     listing, me, project, put_file, title, write_record, write_transcript)

SID_E = '9c1f4e2a-7b3d-4c5e-8f6a-1b2c3d4e5f60'


def old_transcript(root, sid, name, days=20):
    path = write_transcript(root, sid, jsonl(title(sid, name)))
    stamp = (NOW - timedelta(days=days)).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def files_of(root):
    return sessions.load_session_files(project(root))


def forget(root, session, env=None):
    return sessions.run_forget(root, env or me(root), NOW, session, state_of=alive)


def test_a_session_closed_for_weeks_with_nothing_open_is_kept_and_named_in_one_line(tmp_path):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns')))
    old_transcript(tmp_path, SID_C, 'UI')
    file = put_file(tmp_path, SID_C, 'UI.')
    put_file(tmp_path, SID_D, 'Terrain.')  # no transcript, no name: its short id
    result = directory(tmp_path)
    assert result.stale == [] and result.dormant == []
    assert [(entry.name, entry.short_id) for entry in result.old] == [('UI', '2a9d8f32'), (None, '5061669f')]
    assert 'Also registered, not running for over 14 days: UI, 5061669f (transcript gone)' in listing(tmp_path).splitlines()
    assert file.exists()


def test_the_also_line_is_cut_like_a_board_line(tmp_path):
    write_record(tmp_path, 100, SID_A)
    for number, sid in enumerate((SID_B, SID_C, SID_D, SID_E)):
        old_transcript(tmp_path, sid, f'a closed session with a long name, number {number}')
        put_file(tmp_path, sid, 'Old.')
    [line] = [line for line in listing(tmp_path).splitlines() if line.startswith('Also registered')]
    assert len(line) == sessions.BOARD_LINE_MAX and line.endswith('...')


def test_an_old_file_named_like_a_running_session_stays_out_of_the_also_line(tmp_path):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'UI')))
    old_transcript(tmp_path, SID_C, 'UI')
    put_file(tmp_path, SID_C, 'UI: the old conversation.')
    assert directory(tmp_path).old == []
    assert 'Also registered' not in listing(tmp_path)


def test_an_old_closed_session_holding_an_ask_stays_in_view(tmp_path):
    write_record(tmp_path, 100, SID_A)
    old_transcript(tmp_path, SID_C, 'UI', days=40)
    put_file(tmp_path, SID_C, 'UI.', asks=[{'id': 1, 'run': 'git push', 'why': 'Push', 'at': '2026-09-01T00:00:00Z'}])
    result = directory(tmp_path)
    assert [entry.name for entry in result.dormant] == ['UI'] and result.old == []


def test_an_old_closed_session_is_found_by_name_and_by_id_prefix_with_the_files(tmp_path):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns')))
    old_transcript(tmp_path, SID_C, 'UI')
    put_file(tmp_path, SID_C, 'UI.')
    found = directory(tmp_path)
    assert sessions.resolve_session(found, 'ui', files=files_of(tmp_path)) == sessions.Who('UI', SID_C)
    assert sessions.resolve_session(found, SID_C[:8], files=files_of(tmp_path)) == sessions.Who('UI', SID_C)
    assert sessions.resolve_session(found, 'guns', files=files_of(tmp_path)) == sessions.Who('guns', SID_A)


def test_forget_deletes_a_closed_sessions_file_by_name_or_by_id(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns')))
    put_file(tmp_path, SID_A, 'Weapons.')
    old_transcript(tmp_path, SID_C, 'UI')
    ui = put_file(tmp_path, SID_C, 'UI.')
    terrain = put_file(tmp_path, SID_D, 'Terrain.')
    assert forget(tmp_path, 'UI') == 0
    assert capsys.readouterr().out == 'Forgot UI: its file is deleted.\n'
    assert forget(tmp_path, SID_D[:8]) == 0
    assert capsys.readouterr().out == 'Forgot 5061669f: its file is deleted.\n'
    assert not ui.exists() and not terrain.exists()
    assert 'Also registered' not in listing(tmp_path)


def test_forget_refuses_a_running_session_and_the_coordinators_holder(tmp_path):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns')))
    mine = put_file(tmp_path, SID_A, 'Weapons.')
    write_record(tmp_path, 101, SID_B)
    write_transcript(tmp_path, SID_B, jsonl(title(SID_B, 'ships')))
    with pytest.raises(sessions.Refusal, match=r'^ships is running: forget only a closed session\.$'):
        forget(tmp_path, 'ships')
    with pytest.raises(sessions.Refusal, match=r'^guns is running: forget only a closed session\.$'):
        forget(tmp_path, 'guns')
    old_transcript(tmp_path, SID_C, 'lead')
    lead = put_file(tmp_path, SID_C, 'Coordinator.')
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, None)
    with pytest.raises(sessions.Refusal, match=r"^lead holds this project's coordinator role"):
        forget(tmp_path, 'lead')
    old_transcript(tmp_path, SID_D, 'decks')
    put_file(tmp_path, SID_D, 'Decks.')
    with sessions._writing(project(tmp_path)) as conn:  # it holds a role whose work moves with the seat
        row = store.key_of(conn, SID_D)
        roles.add_member(conn, roles.Member('rivers', str(row), row, 'claude', None, None, 'x', '2026', 'session', None))
        roles.move_seat(conn, 'rivers', None, holder=str(row), reserved_for=None, fence_hash=None, claim_tip=None,
                        since='2026')
        store.new_job(conn, row, 'Slope', 'build', '2026-10-06T10:00:00Z', 'command', False)
        work.make_shelf(conn, 'rivers')
    with pytest.raises(sessions.Refusal, match=r'^decks has the work of rivers, 1 open job: first let another chat'):
        forget(tmp_path, 'decks')
    assert mine.exists() and lead.exists()


def test_forget_refuses_an_id_a_running_session_had_before_a_clear(tmp_path):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns')))
    put_file(tmp_path, SID_A, 'Weapons.', formerIds=[SID_C])
    write_record(tmp_path, 101, SID_B)
    old = put_file(tmp_path, SID_C, 'Weapons, before the clear.')
    with pytest.raises(sessions.Refusal, match=r'^2a9d8f32 is running \(as guns\): forget only a closed session\.$'):
        forget(tmp_path, SID_C[:8], env=me(tmp_path, sid=SID_B, pid=101))
    assert old.exists()
    # From guns itself it is a leftover copy (review D4): its role is in guns's own file already.
    assert forget(tmp_path, SID_C[:8]) == 0
    assert not old.exists()


def test_forget_of_no_such_session_is_refused(tmp_path):
    write_record(tmp_path, 100, SID_A)
    with pytest.raises(sessions.Refusal, match=r'^No session in this project is called nobody'):
        forget(tmp_path, 'nobody')


def test_the_command_line_takes_forget(tmp_path):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns')))
    old_transcript(tmp_path, SID_C, 'UI')
    ui = put_file(tmp_path, SID_C, 'UI.')
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path), 'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
    assert sessions.main(['forget', 'UI'], env, NOW) == 0
    assert not ui.exists()


# Review D3: a running session renamed to a closed one's name; forget means the closed one.
def test_forget_by_a_name_a_running_session_also_bears_deletes_the_closed_one(tmp_path):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'UI')))
    mine = put_file(tmp_path, SID_A, 'UI, new.')
    old_transcript(tmp_path, SID_C, 'UI')
    closed = put_file(tmp_path, SID_C, 'UI.')
    assert forget(tmp_path, 'UI') == 0
    assert not closed.exists() and mine.exists()


def test_forget_never_deletes_a_file_this_conversation_was_carried_over_from(tmp_path):
    # After a /clear the new conversation has no file of its own yet: the one it had is its role, not a leftover.
    write_record(tmp_path, 100, SID_D)
    carried = put_file(tmp_path, SID_C, 'UI.', pid=100, procStart=str(START + 100))
    with pytest.raises(sessions.Refusal):
        forget(tmp_path, SID_C[:8], env=me(tmp_path, sid=SID_D))
    assert carried.exists()
