"""Tests for finding a session's project, and for the files sessions keep there."""
import json
import os

import pytest

import sessions
import board_contract
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, cli, coordinated, coordinator_file, crew, me,
                     project, put_file, put_json_file, request, use_home, write_record)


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


def test_no_test_walk_climbs_above_its_own_temp_folder(tmp_path):
    # GitHub #40: a "not set up" test under a basetemp inside a real project found that project and wrote its
    # sessions.db. The conftest makes the temp folder the home folder, which the walk never passes.
    outer = tmp_path.parent / '.git'
    outer.mkdir(exist_ok=True)  # an empty marker: a repository above the temp folder
    try:
        loose = tmp_path / 'loose' / 'deeper'
        loose.mkdir(parents=True)
        assert sessions.project_root(loose) == loose
    finally:
        outer.rmdir()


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


# -- roadmap: projects.rank, and who may link an open job ---------------------------------------------------------------

def _ships(root):
    return me(root, sid=SID_B, pid=101)


def _terrain(root):
    return me(root, sid=SID_C, pid=102)


def _run(root, capsys, *argv, env=None, code=0):
    found = cli(root, *argv, **(env or me(root)))
    out = capsys.readouterr().out.strip()
    assert found == code, out
    return out


def _crew_with_project(root, capsys):
    """Guns leads p1; ships owns j1; terrain neither."""
    crew(root)
    _run(root, capsys, 'project', 'new', 'Secrets')
    _run(root, capsys, 'job', 'new', 'Firewall rule', env=_ships(root))


def _stored(root):
    conn = store.connect(project(root) / sessions.DATABASE)
    store.begin_read(conn)
    return conn


def test_rank_upgrade_from_nine(tmp_path):
    conn = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(conn)
    store.create(conn)
    store.new_project(conn, 'Secrets', None, '2026-10-01', None, '', '2026-10-01T09:00:00Z', 'session')
    conn.execute('ALTER TABLE projects DROP COLUMN rank')
    conn.execute('ALTER TABLE jobs DROP COLUMN model')
    conn.execute('ALTER TABLE jobs DROP COLUMN effort')
    conn.execute('PRAGMA user_version = 9')
    store.upgrade(conn, 9)
    assert conn.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
    assert store.project(conn, 1)['rank'] is None


def test_any_session_sets_rank(tmp_path, capsys):
    _crew_with_project(tmp_path, capsys)
    assert 'rank 2' in _run(tmp_path, capsys, 'project', 'p1', '--rank', '2', env=_ships(tmp_path))
    conn = _stored(tmp_path)
    assert store.project(conn, 1)['rank'] == 2
    change = store.project_history(conn, 1)[-1]['change']
    conn.close()
    assert 'rank 2' in change and 'ships' in change
    assert 'rank 2' in _run(tmp_path, capsys, 'project', 'p1').splitlines()[0]
    assert _run(tmp_path, capsys, 'project', 'p1', '--rank', '2', env=_terrain(tmp_path)) == 'p1: no change.'
    _run(tmp_path, capsys, 'project', 'p1', '--rank', 'none', env=_terrain(tmp_path))
    conn = _stored(tmp_path)
    assert store.project(conn, 1)['rank'] is None
    change = store.project_history(conn, 1)[-1]['change']
    conn.close()
    assert 'rank none' in change and 'terrain' in change
    assert 'rank' not in _run(tmp_path, capsys, 'project', 'p1').splitlines()[0]


def test_rank_with_other_flag_needs_lead(tmp_path, capsys):
    _crew_with_project(tmp_path, capsys)
    for other in (('--name', 'x'), ('--note', 'why')):
        assert 'guns' in _run(tmp_path, capsys, 'project', 'p1', '--rank', '2', *other, env=_ships(tmp_path), code=2)
    conn = _stored(tmp_path)
    assert store.project(conn, 1)['rank'] is None
    conn.close()
    assert 'p1: rank 2' in _run(tmp_path, capsys, 'project', 'p1', '--rank', '2', '--name', 'x')


@pytest.mark.parametrize('argv', [('p1', '--rank', 'high'), ('p1', '--rank', '1.5'), ('p1', '--rank', ''),
                                  ('p1', '--rank', '1_000'), ('p1', '--rank', '٣'),
                                  ('p1', '--rank', '9' * 30)])
def test_rank_not_integer_refused(tmp_path, capsys, argv):
    _crew_with_project(tmp_path, capsys)
    assert '--rank' in _run(tmp_path, capsys, 'project', *argv, code=2)


@pytest.mark.parametrize('argv', [('new', 'Other', '--rank', '2'), ('p1', 'done', '--rank', '2'),
                                  ('p1', '--json', '--rank', '2')])
def test_rank_is_refused_beside_a_new_a_close_or_json(tmp_path, capsys, argv):
    _crew_with_project(tmp_path, capsys)
    _run(tmp_path, capsys, 'project', *argv, code=2)


@pytest.mark.parametrize('given, stored', [(' 2', 2), ('2 ', 2), (' none', None), ('none ', None), ('-3', -3)])
def test_rank_spaces_stripped_and_negative_taken(tmp_path, capsys, given, stored):
    _crew_with_project(tmp_path, capsys)
    _run(tmp_path, capsys, 'project', 'p1', '--rank', '7')
    _run(tmp_path, capsys, 'project', 'p1', f'--rank={given}')
    conn = _stored(tmp_path)
    assert store.project(conn, 1)['rank'] == stored
    conn.close()


def test_rank_negative_as_its_own_word(tmp_path, capsys):
    _crew_with_project(tmp_path, capsys)
    _run(tmp_path, capsys, 'project', 'p1', '--rank', '-3')
    conn = _stored(tmp_path)
    assert store.project(conn, 1)['rank'] == -3
    conn.close()


def test_projects_shows_and_sorts_by_rank(tmp_path, capsys):
    _crew_with_project(tmp_path, capsys)  # p1 Secrets, no rank
    for name in ('Alpha', 'Beta', 'Gamma'):
        _run(tmp_path, capsys, 'project', 'new', name)
    _run(tmp_path, capsys, 'project', 'p3', '--rank', '2')
    _run(tmp_path, capsys, 'project', 'p4', '--rank', '-1')
    lines = _run(tmp_path, capsys, 'projects').splitlines()
    assert [line.split('  ')[0] for line in lines] == ['p4', 'p3', 'p2', 'p1']  # nulls last, then by name
    assert lines[0].startswith('p4  Gamma  rank -1  ') and 'rank' not in lines[2]
    found = json.loads(_run(tmp_path, capsys, 'projects', '--json'))
    assert [(item['handle'], item['rank']) for item in found] == [('p4', -1), ('p3', 2), ('p2', None), ('p1', None)]


def test_board_json_project_carries_rank(tmp_path, capsys):
    _crew_with_project(tmp_path, capsys)
    _run(tmp_path, capsys, 'project', 'p1', '--rank', '2')
    board = json.loads(_run(tmp_path, capsys, 'board', '--json'))
    assert board['projects'][0]['rank'] == 2 and not board_contract.board_problems(board)
    del board['projects'][0]['rank']  # required in board.ts: the contract notices it missing
    assert any('.rank' in problem for problem in board_contract.board_problems(board))


def test_a_note_never_reads_as_a_rank_change(tmp_path, capsys):
    _crew_with_project(tmp_path, capsys)
    assert 'reads as a change' in _run(tmp_path, capsys, 'project', 'p1', '--note', 'rank 2 by ships', code=2)


def test_any_session_links_open_job(tmp_path, capsys):
    _crew_with_project(tmp_path, capsys)
    _run(tmp_path, capsys, 'project', 'new', 'Other')
    third = _terrain(tmp_path)
    assert _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', env=third).startswith('j1 is in p1')
    assert _run(tmp_path, capsys, 'job', 'j1', '--project', 'p2', env=third).startswith('j1 is in p2')
    assert _run(tmp_path, capsys, 'job', 'j1', '--project', 'none', env=third) == 'j1 is in no project.'
    conn = _stored(tmp_path)
    rows = store.history(conn, 1)
    found = store.job(conn, 1)
    conn.close()
    assert (found['project'], found['phase']) == (None, None)
    notes = [row['note'] for row in rows if 'project' in row['note']]
    assert notes == ['project none -> p1 by terrain', 'project p1 -> p2 by terrain', 'project p2 -> none by terrain']
    assert {row['stage'] for row in rows} == {found['stage']} and rows[-1]['by'] == 'session'


def test_linking_a_job_again_as_it_stands_writes_no_history(tmp_path, capsys):
    _crew_with_project(tmp_path, capsys)
    _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', env=_terrain(tmp_path))
    conn = _stored(tmp_path)
    before = len(store.history(conn, 1))
    conn.close()
    _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', env=_terrain(tmp_path))
    conn = _stored(tmp_path)
    assert len(store.history(conn, 1)) == before
    conn.close()


def _phase_of(root):
    conn = _stored(root)
    found = store.job(conn, 1)['phase'], store.history(conn, 1)[-1]['note']
    conn.close()
    return found


def test_same_project_without_phase_keeps_it_and_writes_no_history(tmp_path, capsys):
    _crew_with_project(tmp_path, capsys)
    _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', '--phase', 'design', env=_ships(tmp_path))
    before = _phase_of(tmp_path)
    assert _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1',
                env=_terrain(tmp_path)).endswith('phase design.')
    assert _phase_of(tmp_path) == before == ('design', 'project none -> p1, phase design by ships')


def test_history_names_the_old_phase(tmp_path, capsys):
    _crew_with_project(tmp_path, capsys)
    _run(tmp_path, capsys, 'project', 'new', 'Other')
    owner = _ships(tmp_path)
    _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', '--phase', 'design', env=owner)
    _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', '--phase', 'build', env=owner)
    assert _phase_of(tmp_path) == ('build', 'phase design -> build by ships')
    _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', '--phase', 'none', env=owner)
    assert _phase_of(tmp_path) == (None, 'phase build -> none by ships')
    _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', '--phase', 'build', env=owner)
    _run(tmp_path, capsys, 'job', 'j1', '--project', 'p2', env=_terrain(tmp_path))
    assert _phase_of(tmp_path) == (None, 'project p1 -> p2, phase build -> none by terrain')


@pytest.mark.parametrize('phase', ['build', 'none'])
def test_non_owner_phase_with_project_refused(tmp_path, capsys, phase):
    _crew_with_project(tmp_path, capsys)
    out = _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', '--phase', phase, env=_terrain(tmp_path), code=2)
    assert out == "j1 is ships's: only ships, p1's lead (guns) or the coordinator sets its phase."  # named once
    conn = _stored(tmp_path)
    assert store.job(conn, 1)['project'] is None
    conn.close()


def test_owner_lead_and_coordinator_keep_phase_with_project(tmp_path, capsys):
    _crew_with_project(tmp_path, capsys)
    assert _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', '--phase', 'design',
                env=_ships(tmp_path)).endswith('phase design.')
    assert _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', '--phase', 'build').endswith('phase build.')  # lead
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    assert sessions.run_job(tmp_path, _terrain(tmp_path), NOW, ['j1'], project='p1', phase='rollout', state_of=alive) == 0
    assert capsys.readouterr().out.strip().endswith('phase rollout.')


def test_any_session_clears_a_dropped_project_stop(tmp_path, capsys):
    _crew_with_project(tmp_path, capsys)
    _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', env=_ships(tmp_path))
    _run(tmp_path, capsys, 'project', 'p1', 'drop')
    assert _run(tmp_path, capsys, 'job', 'j1', '--project', 'none', env=_terrain(tmp_path)) == 'j1 is in no project.'


def test_closed_job_link_rule_unchanged(tmp_path, capsys):
    _crew_with_project(tmp_path, capsys)
    _run(tmp_path, capsys, 'job', 'j1', 'done', env=_ships(tmp_path))
    out = _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', env=_terrain(tmp_path), code=2)
    assert 'ships' in out and 'guns' in out and 'coordinator' in out
    assert _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', env=_ships(tmp_path)).startswith('j1 is in p1')
    conn = _stored(tmp_path)
    assert store.history(conn, 1)[-1]['note'] == 'project none -> p1 by ships'
    conn.close()


def test_after_and_phase_rule_unchanged(tmp_path, capsys):
    _crew_with_project(tmp_path, capsys)
    _run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', env=_ships(tmp_path))
    _run(tmp_path, capsys, 'job', 'new', 'Other', env=_ships(tmp_path))
    third = _terrain(tmp_path)
    assert 'only ships' in _run(tmp_path, capsys, 'job', 'j1', '--phase', 'build', env=third, code=2)
    assert 'only ships' in _run(tmp_path, capsys, 'job', 'j1', '--after', 'j2', env=third, code=2)
    assert _run(tmp_path, capsys, 'job', 'j1', '--phase', 'build', env=_ships(tmp_path)).startswith('j1 is in p1')
