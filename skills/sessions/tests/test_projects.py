"""Tests for finding a session's project, and for the files sessions keep there."""
import json
import os

import pytest

import sessions
from helpers import (SID_A, SID_B, SID_D, START, project, put_file, put_json_file, request, use_home,
                     write_record)


def test_a_folders_project_is_the_first_folder_up_with_an_agreement_or_a_repository(tmp_path):
    top = tmp_path / 'tree'
    (top / '.git').mkdir(parents=True)
    deep = top / 'src' / 'module'
    deep.mkdir(parents=True)
    assert sessions.project_root(deep) == top
    agreement = top / 'src' / '.claude' / 'rules' / 'sessions.md'
    agreement.parent.mkdir(parents=True)
    agreement.write_text('x', encoding='utf-8')
    assert sessions.project_root(deep) == top / 'src'
    loose = tmp_path / 'loose' / 'folder'
    loose.mkdir(parents=True)
    assert sessions.project_root(loose) == loose


def test_an_outer_agreement_does_not_capture_a_repository_inside_it(tmp_path):
    outer = project(tmp_path, 'Dev')  # set up by accident, one level too high
    repo = outer / 'Game'
    (repo / '.git').mkdir(parents=True)
    assert sessions.project_root(repo / 'src') == repo


def test_the_walk_stops_below_the_home_folder(tmp_path, monkeypatch):
    # A home folder kept in git (dotfiles), or holding a sessions.md in its .claude/rules/ (inside Claude Code's
    # own configuration folder), must not make every loose folder under it one project.
    home = tmp_path / 'home'
    (home / '.git').mkdir(parents=True)
    rules = home / '.claude' / 'rules'
    rules.mkdir(parents=True)
    (rules / 'sessions.md').write_text('x', encoding='utf-8')
    loose = home / 'notes' / 'drafts'
    loose.mkdir(parents=True)
    use_home(monkeypatch, home)
    assert sessions.project_root(loose) == loose
    assert sessions.project_root(home) == home
    (home / 'notes' / '.git').mkdir()
    assert sessions.project_root(loose) == home / 'notes'


def test_the_caller_works_where_its_own_record_says_not_where_the_shell_is(tmp_path):
    dash = project(tmp_path, 'Dash')
    write_record(tmp_path, 100, SID_A, cwd=str(dash))
    caller = sessions.find_caller(tmp_path, {'CLAUDE_PID': '100', 'CLAUDE_CODE_SESSION_ID': SID_A})
    assert (caller.root, caller.own.pid, caller.session_id, caller.set_up) == (dash, 100, SID_A, True)
    elsewhere = sessions.find_caller(tmp_path, {'CLAUDE_CODE_SESSION_ID': '../escape'})
    assert (elsewhere.root, elsewhere.own, elsewhere.session_id) == (project(tmp_path), None, '')


def test_a_note_moved_from_the_old_folder_loads_with_nothing_open(tmp_path):
    # The 2026-10-06 notes carried a transcript path and no backlog; moved into a project, they still load.
    folder = project(tmp_path) / '.claude' / 'session-roles'
    folder.mkdir(parents=True)
    (folder / f'{SID_A}.json').write_text(json.dumps({
        'sessionId': SID_A, 'note': 'Weapons.', 'name': 'guns', 'pid': 100, 'procStart': str(START + 100),
        'cwd': 'c:\\Dev\\Acme', 'transcript': 'c:/nowhere.jsonl', 'updatedAt': '2026-10-06T19:00:00Z'}),
        encoding='utf-8')
    [file] = sessions.load_session_files(project(tmp_path)).values()
    assert (file.note, file.name, file.pid, file.backlog, file.waiting) == ('Weapons.', 'guns', 100, (), None)


def test_damaged_requests_and_waits_are_dropped_and_the_rest_kept(tmp_path):
    put_json_file(tmp_path, SID_A, 'Weapons.', backlog=[
        request(SID_B, 'ships', job='fit\nthe gun', text='Line one.\nLine two.'),
        {'from': 'x', 'fromId': '../escape', 'job': 'j', 'text': 't'},
        'not a request'], waiting={'on': 'ships', 'onId': 7})
    [file] = sessions.load_session_files(project(tmp_path)).values()
    [entry] = file.backlog
    assert (entry.from_name, entry.from_id, entry.job, entry.text) == ('ships', SID_B, 'fit the gun',
                                                                       'Line one.\nLine two.')
    assert file.waiting is None


def test_a_damaged_file_is_skipped(tmp_path):
    folder = project(tmp_path) / '.claude' / 'session-roles'
    folder.mkdir(parents=True)
    (folder / f'{SID_A}.json').write_text('{"sessionId": "fe81', encoding='utf-8')
    put_json_file(tmp_path, SID_B, 'Craft.')
    assert list(sessions.load_session_files(project(tmp_path))) == [SID_B]


def test_the_replace_is_retried_while_a_reader_holds_the_old_file(tmp_path, monkeypatch):
    real_replace, calls = os.replace, []

    def flaky(source, target):
        calls.append(target)
        if len(calls) < 3:
            raise PermissionError(5, 'Access is denied')
        real_replace(source, target)

    monkeypatch.setattr(sessions.os, 'replace', flaky)
    monkeypatch.setattr(sessions.time, 'sleep', lambda seconds: None)
    target = tmp_path / 'agreement.md'
    sessions.write_atomic(target, 'Weapons.')
    assert len(calls) == 3
    assert target.read_text(encoding='utf-8') == 'Weapons.'


def test_a_replace_that_never_succeeds_fails_cleanly(tmp_path, monkeypatch):
    calls = []

    def refuse(source, target):
        calls.append(target)
        raise PermissionError(5, 'Access is denied')

    monkeypatch.setattr(sessions.os, 'replace', refuse)
    monkeypatch.setattr(sessions.time, 'sleep', lambda seconds: None)
    folder = tmp_path / 'folder'
    with pytest.raises(PermissionError):
        sessions.write_atomic(folder / 'agreement.md', 'Weapons.')
    assert len(calls) == sessions.REPLACE_TRIES
    assert list(folder.iterdir()) == []


def test_a_status_line_is_read_as_one_line_each_capped_and_carried_over_by_other_writes(tmp_path):
    # Stage 4 (R59): no read-side cap on the number of next tasks: the write caps them at five; a list from jobs
    # (an adopt, an import) may hold more.
    put_file(tmp_path, SID_A, 'Weapons.', status={
        'doing': 'attachments plan,\n task 5', 'next': ['task 6 [delivers]', 7, 'x' * 300, 'a', 'b', 'c', 'd'],
        'stuck': '', 'at': '2026-10-08T21:30:00Z'})
    [file] = sessions.load_session_files(project(tmp_path)).values()
    assert file.status == sessions.Status(doing='attachments plan, task 5',
                                          next=('task 6 [delivers]', 'x' * 200, 'a', 'b', 'c', 'd'),
                                          stuck='', at='2026-10-08T21:30:00Z')
    assert sessions._payload(file, SID_A)['status'] == {
        'doing': 'attachments plan, task 5', 'next': ['task 6 [delivers]', 'x' * 200, 'a', 'b', 'c', 'd'],
        'stuck': '', 'at': '2026-10-08T21:30:00Z'}


def test_an_empty_or_damaged_status_reads_as_none(tmp_path):
    for status in ({'doing': '', 'next': [], 'stuck': ''}, 'busy', ['x']):
        put_file(tmp_path, SID_A, 'Weapons.', status=status)
        [file] = sessions.load_session_files(project(tmp_path)).values()
        assert file.status is None
        assert sessions._payload(file, SID_A)['status'] is None


def test_the_coordinators_files_are_never_read_as_session_files(tmp_path):
    folder = project(tmp_path) / '.claude' / 'session-roles'
    folder.mkdir(parents=True)
    (folder / '_coordinator.json').write_text(json.dumps({'sessionId': SID_B, 'holder': SID_B}), encoding='utf-8')
    (folder / '_coordinator.md').write_text('The day: guns first.', encoding='utf-8')
    put_json_file(tmp_path, SID_A, 'Weapons.')
    assert list(sessions.load_session_files(project(tmp_path))) == [SID_A]


def test_a_sessions_starts_are_read_and_carried_over_by_other_writes(tmp_path):
    starts = [{'day': '2026-10-06T09:00:00Z', 'task': 'attachments task 5', 'at': '2026-10-06T13:01:00Z',
               'by': 'grant', 'grant': '2026-10-06T13:00:00Z'},
              {'day': '2026-10-06T09:00:00Z', 'task': 'fit the craft guns', 'at': '2026-10-06T14:10:00Z', 'by': 'wait'},
              {'day': '2026-10-06T09:00:00Z', 'task': 'a guess', 'by': 'guess'}, 'junk']
    put_file(tmp_path, SID_A, 'Weapons.', starts=starts)
    [file] = sessions.load_session_files(project(tmp_path)).values()
    assert file.starts == (
        sessions.Start(day='2026-10-06T09:00:00Z', task='attachments task 5', at='2026-10-06T13:01:00Z', by='grant',
                       grant='2026-10-06T13:00:00Z'),
        sessions.Start(day='2026-10-06T09:00:00Z', task='fit the craft guns', at='2026-10-06T14:10:00Z', by='wait',
                       grant=''))
    assert sessions._payload(file, SID_A)['starts'] == starts[:2]


def test_a_write_after_clear_remembers_the_ids_its_conversation_had_the_last_ten(tmp_path):
    former = [f'{n:08x}-0000-4000-8000-000000000000' for n in range(10)]
    put_file(tmp_path, SID_A, 'Weapons.', formerIds=['junk', 7] + former)
    [file] = sessions.load_session_files(project(tmp_path)).values()
    assert file.former_ids == tuple(former)
    assert sessions._payload(file, SID_D)['formerIds'] == former[1:] + [SID_A]
    assert sessions._payload(file, SID_A)['formerIds'] == former
    assert sessions._payload(None, SID_A)['formerIds'] == []
