"""Tests for `adopt`: a new conversation takes over a closed session's role (stage D, spec D2, ruling S19)."""
import os
from datetime import timedelta

import pytest

import sessions
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, jsonl, live_record,
                     me, project, put_file, read_file, refuse_database, request, title, wait_on, write_record,
                     write_transcript)

SID_E = '9c1f4e2a-7b3d-4c5e-8f6a-1b2c3d4e5f60'  # the lost session: closed, its file kept
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
GRANT = '2026-10-06T13:00:00Z'
STATUS = {'doing': 'attachments task 6', 'next': ['task 7'], 'stuck': '', 'at': '2026-10-06T15:00:00Z'}
ASK = {'id': 4, 'run': 'git push', 'why': 'Pushing needs you', 'at': '2026-10-06T15:00:00Z'}
STARTS = [{'day': DAY['id'], 'task': 'attachments task 5', 'at': '2026-10-06T13:05:00Z', 'by': 'grant', 'grant': GRANT},
          {'day': '2026-10-05T09:00:00Z', 'task': 'yesterday', 'at': '2026-10-05T13:05:00Z', 'by': 'wait'}]


def setting(root, mine=None, theirs=None, queue=None, registered=True, caller_name='guns'):
    """guns (process 100, the caller) and ships (101) running, terrain (102) the coordinator with an open day; the
    lost session 'weapons' closed, with a role worth adopting."""
    for pid, sid, name in ((100, SID_A, caller_name), (101, SID_B, 'ships'), (102, SID_C, 'terrain')):
        write_record(root, pid, sid)
        write_transcript(root, sid, jsonl(title(sid, name)))
    path = write_transcript(root, SID_E, jsonl(title(SID_E, 'weapons')))
    stamp = (NOW - timedelta(days=2)).timestamp()
    os.utime(path, (stamp, stamp))
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, day=DAY, queue=queue or {},
                     grants={SID_A: {'name': 'guns', 'count': 2, 'tasks': 'hud tasks 1-2', 'granted': GRANT,
                                     'pid': 100, 'procStart': str(START + 100)}})
    mine = dict(mine or {})
    if registered:
        put_file(root, SID_A, mine.pop('note', None), **mine)
    return put_file(root, SID_E, 'Weapons: guns, attachments.', **({
        'status': STATUS, 'backlog': [request(SID_B, 'ships', job='Fit the craft gun')],
        'waiting': wait_on(SID_B, 'ships'), 'queueDone': [2, 5], 'asks': [ASK], 'askLast': 4, 'starts': STARTS,
        'formerIds': [SID_D]} if theirs is None else theirs))


def adopt(root, session='weapons', env=None):
    return sessions.run_adopt(root, env or me(root), NOW, session, state_of=alive)


def board(root):
    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, alive, caller=caller)
    return sessions.board_data(root, caller, directory, sessions.load_session_files(caller.root), NOW, alive)


def test_adopt_takes_the_closed_sessions_role_and_deletes_its_file(tmp_path, capsys):
    lost = setting(tmp_path, mine={'backlog': [request(SID_C, 'terrain', job='Own job')], 'queueDone': [3],
                                   'asks': [{**ASK, 'id': 1, 'run': 'npm ci'}], 'askLast': 1})
    assert adopt(tmp_path) == 0
    data = read_file(tmp_path)
    assert data['note'] == 'Weapons: guns, attachments.'
    assert data['status'] == STATUS
    assert [entry['job'] for entry in data['backlog']] == ['Fit the craft gun', 'Own job']
    assert data['waiting']['onId'] == SID_B
    assert data['queueDone'] == [2, 3, 5]
    # d111: a carried ask's new id passes every id the project held, the adopted session's askLast 4 too
    assert [(item['id'], item['run']) for item in data['asks']] == [(1, 'npm ci'), (5, 'git push')]
    assert data['askLast'] == 5
    assert data['starts'] == [{'day': DAY['id'], 'task': 'attachments task 5', 'at': '2026-10-06T13:05:00Z',
                               'by': 'adopted'}]
    assert data['formerIds'] == [SID_D, SID_E]
    assert not lost.exists()
    assert capsys.readouterr().out.startswith(  # then the rebuild steps (test_transcript_gone.py)
        'Adopted weapons (9c1f4e2a): its note; its status line; 1 open request, before your own; its wait on ships; '
        "1 command for the user, now a5; 1 start today.\n"
        'Ask the user to rename this conversation "weapons" (/rename).\n')


def test_the_callers_own_note_status_and_wait_are_kept_and_its_note_said(tmp_path, capsys):
    mine = {'note': 'HUD.', 'status': {**STATUS, 'doing': 'hud task 1'}, 'waiting': wait_on(SID_C, 'terrain')}
    setting(tmp_path, mine=mine)
    adopt(tmp_path)
    data = read_file(tmp_path)
    assert (data['note'], data['status']['doing'], data['waiting']['onId']) == ('HUD.', 'hud task 1', SID_C)
    out = capsys.readouterr().out
    assert 'kept your note (its note: Weapons: guns, attachments.)' in out
    assert 'its status line' not in out and 'its wait' not in out


def test_adopting_keeps_the_days_started_count_and_the_callers_clearance(tmp_path):
    setting(tmp_path)
    before = board(tmp_path)
    adopt(tmp_path)
    after = board(tmp_path)
    assert after['day']['started'] == before['day']['started'] == 1
    guns = {row['name']: row for row in after['sessions']}['guns']
    assert guns['cleared']['left'] == {row['name']: row for row in before['sessions']}['guns']['cleared']['left'] == 2


def test_the_adopted_sessions_queued_work_follows_the_caller(tmp_path):
    queue = {SID_E: {'name': 'weapons', 'items': [{'id': 7, 'job': 'Wire the scope', 'text': '',
                                                   'queued': '2026-10-06T12:00:00Z'}]}}
    setting(tmp_path, queue=queue)
    adopt(tmp_path)
    guns = {row['name']: row for row in board(tmp_path)['sessions']}['guns']
    assert [item['job'] for item in guns['queued']] == ['Wire the scope']
    tidied = sessions._tidied_queue({'queue': queue}, sessions.load_session_files(project(tmp_path)), NOW)
    assert list(tidied) == [SID_A]


def test_adopt_refuses_a_running_session_itself_and_an_unknown_one(tmp_path):
    setting(tmp_path)
    with pytest.raises(sessions.Refusal, match=r'^ships is running: adopt only a closed session\.$'):
        adopt(tmp_path, 'ships')
    with pytest.raises(sessions.Refusal, match=r'^guns is this conversation already\.$'):
        adopt(tmp_path, 'guns')
    with pytest.raises(sessions.Refusal, match=r'^No session in this project is called nobody'):
        adopt(tmp_path, 'nobody')


def test_adopt_refuses_one_already_adopted(tmp_path):
    lost = setting(tmp_path, mine={'formerIds': [SID_E]})
    with pytest.raises(sessions.Refusal, match=r'^weapons is this conversation already'):
        adopt(tmp_path)
    assert lost.exists()


def test_every_command_is_carried_past_five(tmp_path, capsys):
    """j385: no cap on waiting asks: adopt carries them all."""
    mine = {'asks': [{**ASK, 'id': n, 'run': f'run {n}'} for n in range(1, 5)], 'askLast': 4}
    theirs = {'asks': [{**ASK, 'id': 1, 'run': 'theirs 1'}, {**ASK, 'id': 2, 'run': 'theirs 2'}], 'askLast': 2}
    setting(tmp_path, mine=mine, theirs=theirs)
    adopt(tmp_path)
    assert [item['run'] for item in read_file(tmp_path)['asks']] == ['run 1', 'run 2', 'run 3', 'run 4', 'theirs 1',
                                                                     'theirs 2']
    assert 'Not carried' not in capsys.readouterr().out


def test_a_failed_write_keeps_the_adopted_file(tmp_path, monkeypatch):
    lost = setting(tmp_path)
    refuse_database(monkeypatch)
    with pytest.raises(store.StoreBusy):
        adopt(tmp_path)
    assert lost.exists()


def test_a_lost_session_with_no_name_is_adopted_by_its_id_and_no_rename_is_asked(tmp_path, capsys):
    setting(tmp_path)
    put_file(tmp_path, SID_D, 'Terrain.')  # no transcript: no name
    assert adopt(tmp_path, SID_D[:8]) == 0
    out = capsys.readouterr().out
    assert out.startswith('Adopted 5061669f (5061669f): its note.') and '/rename' not in out


def test_the_command_line_takes_adopt(tmp_path):
    lost = setting(tmp_path)
    live_record(tmp_path, SID_A)  # main checks liveness for real: this test's own process is guns
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path), 'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': str(os.getpid())}
    assert sessions.main(['adopt', 'weapons'], env, NOW) == 0
    assert not lost.exists()
    assert read_file(tmp_path)['note'].startswith('Weapons')


# Review D1: a conversation that never registered wrote no pid or process start, so after its first /clear the
# adopted role could not be carried over (`_continued`) and was lost again.
def test_adopt_from_a_conversation_never_registered_writes_what_identifies_it(tmp_path):
    setting(tmp_path, registered=False)
    assert adopt(tmp_path) == 0
    data = read_file(tmp_path)
    assert (data['pid'], data['procStart'], data['cwd'], data['name'], data['updatedAt']) == (
        100, str(START + 100), str(project(tmp_path)), 'guns', '2026-10-06T20:00:00Z')
    record = sessions.Record(**{**{field.name: None for field in sessions.dataclasses.fields(sessions.Record)},
                                'session_id': SID_D, 'pid': 100, 'proc_start': START + 100})
    assert sessions._continued(sessions.load_session_files(project(tmp_path)), record).session_id == SID_A


# Review D3: the user renamed the new conversation to the lost one's name before adopting.
def test_adopt_by_a_name_this_conversation_already_bears_takes_the_closed_one(tmp_path):
    lost = setting(tmp_path, caller_name='weapons')
    assert adopt(tmp_path, 'weapons') == 0
    assert read_file(tmp_path)['note'] == 'Weapons: guns, attachments.' and not lost.exists()


def test_adopting_keeps_the_adopted_requests_job_ids(tmp_path):
    setting(tmp_path, mine={'backlog': [request(SID_C, 'terrain', job='Own job')]})
    query = "SELECT id FROM jobs WHERE origin = 'handover' ORDER BY id"
    with sessions._reading(project(tmp_path)) as conn:
        before = [row[0] for row in conn.execute(query)]
    assert adopt(tmp_path) == 0
    with sessions._reading(project(tmp_path)) as conn:
        after = [row[0] for row in conn.execute(query)]
        owners = {row[0] for row in conn.execute("SELECT owner FROM jobs WHERE origin = 'handover' "
                                                 'AND closed_at IS NULL')}
        mine = conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (SID_A,)).fetchone()[0]
    assert after == before and owners == {mine}


# Plan amendment P16: a record imported from before the database can still hold a copy adopt could not delete
# (review D4); the adopter, which lists its id, forgets it.
def test_a_leftover_record_of_an_adopted_session_is_forgotten_from_the_adopter(tmp_path):
    setting(tmp_path, mine={'formerIds': [SID_E]})
    assert sessions.run_forget(tmp_path, me(tmp_path), NOW, 'weapons', state_of=alive) == 0
    assert SID_E not in sessions.load_session_files(project(tmp_path))


# Review B-F8: a carried question keeps its job tie and the answer relayed for it; a dropped one is named by its why.
def test_a_carried_question_keeps_its_job_its_hold_and_its_answer(tmp_path):
    question = {'id': 3, 'run': '', 'why': 'Which scope?', 'at': '2026-10-06T15:00:00Z', 'job': 5, 'blocks': 5}
    setting(tmp_path, mine={'asks': [{**ASK, 'id': 1, 'run': 'npm ci'}], 'askLast': 1},
            theirs={'asks': [question], 'askLast': 3})
    with sessions._writing(project(tmp_path)) as conn:
        store.put_answer(conn, SID_E, 3, 'The long one.', '2026-10-06T16:00:00Z', SID_C)
    assert adopt(tmp_path) == 0
    carried = read_file(tmp_path)['asks'][1]
    assert (carried['id'], carried['job'], carried['blocks']) == (4, 5, 5)  # d111: past its own a3
    assert carried['answer'] == 'The long one.'


def test_a_question_is_carried_onto_a_card_already_holding_five(tmp_path, capsys):
    mine = {'asks': [{**ASK, 'id': n, 'run': f'run {n}'} for n in range(1, 6)], 'askLast': 5}
    theirs = {'asks': [{**ASK, 'id': 1, 'run': '', 'why': 'Which scope?'}], 'askLast': 1}
    setting(tmp_path, mine=mine, theirs=theirs)
    adopt(tmp_path)
    assert read_file(tmp_path)['asks'][-1]['why'] == 'Which scope?'
    assert 'Not carried' not in capsys.readouterr().out


# Review M1: an adopted session's askLast stays held with no ask to carry (d111): the next ask passes it.
def test_adopting_a_session_with_no_asks_keeps_its_last_ask_id(tmp_path):
    setting(tmp_path, mine={'asks': [], 'askLast': 0}, theirs={'asks': [], 'askLast': 9})
    assert adopt(tmp_path) == 0
    assert read_file(tmp_path)['askLast'] == 9
    assert sessions.run_ask(tmp_path, me(tmp_path), NOW, None, 'Which scope?', None, state_of=alive) == 0
    assert [item['id'] for item in read_file(tmp_path)['asks']] == [10]


def test_handoff_folders_name_the_new_state_folder_then_the_old_one(tmp_path, monkeypatch):
    """The state move copies: a note a session wrote after the copy sits only in the old folder."""
    import sessions_adopt
    monkeypatch.setattr(sessions_adopt, 'state_dir', lambda parent: parent / 'newname')
    monkeypatch.setattr(sessions_adopt, 'OLD_STATE_NAME', 'oldname')
    assert sessions_adopt.handoff_folders(tmp_path, SID_E) == [
        tmp_path / 'newname' / 'handoffs' / SID_E, tmp_path / 'oldname' / 'handoffs' / SID_E]
    monkeypatch.setattr(sessions_adopt, 'state_dir', lambda parent: parent / 'oldname')  # no move yet
    assert sessions_adopt.handoff_folders(tmp_path, SID_E) == [tmp_path / 'oldname' / 'handoffs' / SID_E]


def test_the_handoff_note_is_found_in_the_old_state_folder_when_the_new_has_none(tmp_path, monkeypatch):
    import sessions_adopt
    monkeypatch.setattr(sessions_adopt, 'state_dir', lambda parent: parent / 'newname')
    monkeypatch.setattr(sessions_adopt, 'OLD_STATE_NAME', 'oldname')
    setting(tmp_path)
    file = sessions.load_session_files(project(tmp_path))[SID_E]
    old = tmp_path / 'oldname' / 'handoffs' / SID_E / 'handoff.md'
    old.parent.mkdir(parents=True)
    old.write_text('old', encoding='utf-8')
    assert sessions_adopt.handoff_note(tmp_path, file) == old
    new = tmp_path / 'newname' / 'handoffs' / SID_E / 'handoff.md'
    new.parent.mkdir(parents=True)
    new.write_text('new', encoding='utf-8')
    assert sessions_adopt.handoff_note(tmp_path, file) == new
