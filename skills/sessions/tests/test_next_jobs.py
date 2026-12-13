"""Stage 4 through sessions.py (spec 2026-10-15 "Stage 4"): next lines as jobs in status, go, job and the board."""
import json
import sqlite3

import pytest

import sessions
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, START, add, alive, cli, coordinated, coordinator_file, crew,
                     event_file, jobs_of, me, project, put_file, put_json_file, read_file, triaged)

STATUS = {'doing': 'attachments plan, task 5', 'next': ['task 6 [delivers]', 'task 7'], 'stuck': '',
          'at': '2026-10-08T21:30:00Z'}


def status(root, doing=None, upcoming=None, stuck=None, on=None, job_done=False, env=None):
    return sessions.run_status(root, env or me(root), NOW, doing, upcoming, stuck, on, job_done=job_done,
                               state_of=alive)


def listed(root, sid=SID_A):
    with sessions._reading(project(root)) as conn:
        key = store.key_of(conn, sid)
        return [(r['id'], r['title']) for r in conn.execute(
            'SELECT * FROM jobs WHERE owner = ? AND next_rank IS NOT NULL ORDER BY next_rank', (key,))]


def test_a_record_with_next_lines_reads_them_back_from_its_jobs(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status=STATUS)
    assert read_file(tmp_path)['status']['next'] == ['task 6 [delivers]', 'task 7']
    assert read_file(tmp_path)['nextJobs'] == [1, 2]
    file = sessions.load_session_files(project(tmp_path))[SID_A]
    assert file.next_jobs == (1, 2) and file.current_job is None


def test_a_json_project_imports_its_next_lines_as_jobs(tmp_path, capsys):  # R50
    crew(tmp_path)
    put_json_file(tmp_path, SID_A, 'Weapons.', status={**STATUS, 'next': ['task 6', 'nothing else']})
    assert status(tmp_path, doing='x') == 0  # the first write imports
    assert listed(tmp_path) == [(1, 'task 6')]
    assert 'nothing else' in capsys.readouterr().err


def _version_3(tmp_path, lines):
    """A stage-3 database for the project, holding one status with `lines`."""
    folder = project(tmp_path)
    path = folder / '.claude' / 'session-roles' / store.DB_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = store.connect(path)
    store.begin_write(conn)
    for statement in store.SCHEMA:
        conn.execute(statement)
    conn.execute('PRAGMA user_version = 3')
    conn.execute("INSERT INTO sessions (conversation_id, cwd) VALUES (?, ?)", (SID_A, str(folder)))
    conn.execute("INSERT INTO statuses (session, doing, next, stuck, at) VALUES (1, 'x', ?, '', ?)",
                 (json.dumps(lines), STATUS['at']))
    store.commit(conn)
    conn.close()
    return path


def test_the_upgrade_backs_up_from_an_idle_reader_and_lists_the_lines(tmp_path, monkeypatch):
    crew(tmp_path)
    path = _version_3(tmp_path, ['task 6'])
    seen = []
    real = store.backup_before_upgrade

    def check_lock(conn, folder, today):
        seen.append(conn.in_transaction)
        rival = sqlite3.connect(path, timeout=0)
        try:
            with pytest.raises(sqlite3.OperationalError, match='locked'):
                rival.execute('BEGIN IMMEDIATE')
        finally:
            rival.close()
        return real(conn, folder, today)

    monkeypatch.setattr(store, 'backup_before_upgrade', check_lock)
    assert cli(tmp_path, 'board', '--json', **me(tmp_path)) == 0
    assert seen == [False]  # R43
    assert list((path.parent / 'backup').glob(f'pre-v{store.SCHEMA_VERSION}-*.db'))
    assert listed(tmp_path) == [(1, 'task 6')]


@pytest.mark.parametrize('invalid', [False, True])
def test_retry_preserves_earlier_copy_and_captures_latest_status(tmp_path, invalid):
    path = _version_3(tmp_path, ['first'])
    conn = store.connect(path)
    try:
        first = store.backup_before_upgrade(conn, path.parent, '2026-10-15')
        if invalid:
            first.write_bytes(b'bad copy')
        before = first.read_bytes()
        conn.execute("UPDATE statuses SET doing = 'revised'")
        latest = store.backup_before_upgrade(conn, path.parent, '2026-10-15')
    finally:
        conn.close()
    assert latest != first and first.read_bytes() == before
    restored = store.connect(latest, read_only=True)
    try:
        assert store.version(restored) == 3
        assert restored.execute('SELECT doing FROM statuses').fetchone()[0] == 'revised'
    finally:
        restored.close()


def test_an_upgrade_another_process_made_first_is_not_made_again(tmp_path, monkeypatch):  # Review Focus 3
    crew(tmp_path)
    path = _version_3(tmp_path, ['task 6'])

    begin = store.begin_write

    def racing(conn):  # another process upgrades just before this one's lock
        if conn.path != path or store.version(conn) != 3:
            return begin(conn)
        other = store.connect(path)
        try:
            begin(other)
            store.upgrade(other, 3)
            store.commit(other)
        finally:
            other.close()
        begin(conn)

    monkeypatch.setattr(store, 'begin_write', racing)
    assert cli(tmp_path, 'board', '--json', **me(tmp_path)) == 0
    assert not list((path.parent / 'backup').glob(f'pre-v{store.SCHEMA_VERSION}-*.db'))
    assert listed(tmp_path) == [(1, 'task 6')]  # once, not twice


def test_next_lines_become_jobs_kept_by_title_or_handle_and_one_off_the_list_drops(tmp_path, capsys):
    crew(tmp_path)
    status(tmp_path, upcoming=['Fit the gun', 'Paint it'])
    assert capsys.readouterr().out.startswith('Status saved. Next: j1 (new), j2 (new).')
    status(tmp_path, upcoming=['j2', 'fit the  gun.', 'Test it'])
    assert listed(tmp_path) == [(2, 'Paint it'), (1, 'Fit the gun'), (3, 'Test it')]
    capsys.readouterr()
    status(tmp_path, upcoming=['j3'])
    assert capsys.readouterr().out.splitlines()[1:] == ['Dropped j1 (Fit the gun): not in your new --next.',
                                                        'Dropped j2 (Paint it): not in your new --next.']
    assert [(j['id'], j['closed_how']) for j in jobs_of(tmp_path)][:2] == [(1, 'dropped'), (2, 'dropped')]


def test_a_cleared_job_off_a_new_next_list_stays_open_and_is_named(tmp_path, capsys):  # CIDE #10
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START, grants={
        SID_A: {'name': 'guns', 'count': 1, 'tasks': 'j1, then the paint', 'granted': '2026-10-08T21:00:00Z'}})
    status(tmp_path, upcoming=['Fit the gun', 'Paint it'])
    status(tmp_path, upcoming=['j2: paint it matt'])  # reworded after its handle: still j2
    assert listed(tmp_path) == [(2, 'Paint it')]
    capsys.readouterr()
    status(tmp_path, upcoming=['Test it'])
    assert capsys.readouterr().out.splitlines()[1:] == [
        'Dropped j2 (Paint it): not in your new --next.',
        'Kept j1 (cleared): not in your new --next; drop it with job j1 drop.']
    assert [(j['id'], j['closed_how']) for j in jobs_of(tmp_path)][:2] == [(1, None), (2, 'dropped')]
    status(tmp_path, upcoming=['Test it'])  # still cleared: kept again, said again
    assert 'Kept j1 (cleared)' in capsys.readouterr().out and jobs_of(tmp_path)[0]['closed_at'] is None


def test_a_status_write_without_next_leaves_the_list_alone(tmp_path):  # Review Focus 1
    crew(tmp_path)
    status(tmp_path, upcoming=['Fit the gun'])
    status(tmp_path, doing='something else', stuck='which hull?', on='user')
    status(tmp_path, job_done=True)
    assert listed(tmp_path) == [(1, 'Fit the gun')] and jobs_of(tmp_path)[0]['closed_at'] is None


def test_a_task_that_starts_with_none_is_a_job_and_a_note_is_not(tmp_path):  # Review Focus 2, D1
    crew(tmp_path)
    status(tmp_path, upcoming=['None of the guns fire', 'nothing queued'])
    assert listed(tmp_path) == [(1, 'None of the guns fire')]


@pytest.mark.parametrize('lines, said', [(['a', 'A'], 'twice'), (['j9'], 'not an open job of yours')])
def test_a_refused_next_writes_nothing(tmp_path, capsys, lines, said):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status={**STATUS, 'next': []})
    argv = ['status', '--doing', 'new doing'] + [part for line in lines for part in ('--next', line)]
    assert cli(tmp_path, *argv, **me(tmp_path)) == 2
    assert said in capsys.readouterr().out
    assert read_file(tmp_path)['status']['doing'] == STATUS['doing'] and jobs_of(tmp_path) == []


def test_job_done_with_next_naming_the_closing_job_refuses_before_closing(tmp_path, capsys):  # R45
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Fit the gun', **me(tmp_path))
    assert cli(tmp_path, 'status', '--job-done', '--next', 'j1', **me(tmp_path)) == 2
    assert jobs_of(tmp_path)[0]['closed_at'] is None


def test_the_current_job_is_left_off_and_a_finished_task_listed_again_is_new(tmp_path, capsys):  # R49
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Fit the gun', **me(tmp_path))
    capsys.readouterr()
    status(tmp_path, upcoming=['Fit the gun', 'Paint it'])
    out = capsys.readouterr().out
    assert 'j1 is your current job: left off.' in out and listed(tmp_path) == [(2, 'Paint it')]
    status(tmp_path, upcoming=['Fit the gun', 'Paint it'], job_done=True)
    assert listed(tmp_path) == [(3, 'Fit the gun'), (2, 'Paint it')]


def test_a_list_past_five_never_refuses_a_write_without_next(tmp_path):  # P1
    crew(tmp_path)
    status(tmp_path, upcoming=['a', 'b', 'c'])
    with sessions._writing(project(tmp_path)) as conn:  # as an adopt or an import can leave it
        store.set_next_list(conn, store.key_of(conn, SID_A), [(1, 'a'), (2, 'b'), (3, 'c')]
                            + [(None, title) for title in 'def'], '2026-10-06T20:00:00Z', 'session')
    assert status(tmp_path, doing='x') == 0 and len(listed(tmp_path)) == 6


def test_an_untitled_job_is_not_named_after_a_listed_task(tmp_path):  # R53
    crew(tmp_path)
    status(tmp_path, upcoming=['Fit the gun'])
    with sessions._writing(project(tmp_path)) as conn:
        store.new_job(conn, store.key_of(conn, SID_A), 'untitled (brainstorming)', 'spec', NOW.isoformat(), 'mod',
                      current=True)
    status(tmp_path, doing='Fit the gun')
    assert [j['title'] for j in jobs_of(tmp_path)] == ['Fit the gun', 'untitled (brainstorming)']


DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
GRANT = {'name': 'guns', 'count': 3, 'tasks': 'j1, j2', 'granted': '2026-10-06T13:00:00Z', 'pid': 100,
         'procStart': str(START + 100)}


def paced(root):
    """guns, ships and terrain running, terrain the coordinator with a day open and guns cleared (as test_go); each
    triaged (j478 T)."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, day=DAY, grants={SID_A: GRANT}, triage=triaged())


def go(root, task=None, entry=None):
    return sessions.run_go(root, me(root), NOW, task, entry, state_of=alive)


def test_go_entry_starts_a_listed_job_which_leaves_the_list(tmp_path):
    paced(tmp_path)
    status(tmp_path, upcoming=['Fit the gun', 'Paint it'])
    assert go(tmp_path, entry='j2') == 0
    assert [(j['id'], j['current']) for j in jobs_of(tmp_path)] == [(1, 0), (2, 1)]
    assert listed(tmp_path) == [(1, 'Fit the gun')] and read_file(tmp_path)['status']['doing'] == 'Paint it'


def test_go_task_by_handle_with_a_current_job_switches_and_records_its_title(tmp_path):  # R54
    paced(tmp_path)
    cli(tmp_path, 'job', 'new', 'Something current', **me(tmp_path))
    status(tmp_path, upcoming=['Fit the gun'])
    assert go(tmp_path, task='j2') == 0
    assert [(j['id'], j['current']) for j in jobs_of(tmp_path)] == [(1, 0), (2, 1)]
    assert read_file(tmp_path)['status']['doing'] == 'Fit the gun'


def test_a_handover_listed_by_handle_keeps_its_sender_when_started(tmp_path):  # Review Focus 4
    crew(tmp_path)
    add(tmp_path, 'ships', env=me(tmp_path))  # a handover from ships: j1
    status(tmp_path, upcoming=['j1'])
    found = sessions._job_ref('j1', list(sessions.load_session_files(project(tmp_path))[SID_A].backlog), [],
                              sessions._own_jobs(sessions._session_caller(tmp_path, me(tmp_path), writes=False),
                                                 None))
    assert isinstance(found, sessions.Entry)


def test_a_skill_and_job_new_take_a_listed_job_of_that_title_not_a_twin(tmp_path, capsys):  # R46
    crew(tmp_path)
    status(tmp_path, upcoming=['Fit the gun', 'Paint it'])
    path = event_file(tmp_path, {'kind': 'skill', 'skill': 'superpowers:brainstorming', 'args': 'fit the gun'})
    cli(tmp_path, 'job', '--event-file', str(path), **me(tmp_path))
    cli(tmp_path, 'job', 'new', 'Paint it.', **me(tmp_path))
    assert [(j['id'], j['stage'], j['current']) for j in jobs_of(tmp_path)] == [(1, 'spec', 0), (2, 'intake', 1)]
    assert listed(tmp_path) == []


def test_the_board_shows_handles_on_doing_and_next_and_jobs_shows_places(tmp_path, capsys):
    crew(tmp_path)
    status(tmp_path, upcoming=['Fit the gun', 'Paint it', 'Test it'])
    cli(tmp_path, 'go', '--entry', 'j2', **me(tmp_path))  # no coordinator: j2 current, no start recorded
    status(tmp_path, doing='Paint it')
    capsys.readouterr()
    env = me(tmp_path)  # the board as test_board reads it: every session running (cli would check real processes)
    caller = sessions.find_caller(tmp_path, env)
    directory = sessions.build_directory(tmp_path, env, NOW, alive, caller=caller)
    files = sessions.load_session_files(caller.root)
    out = sessions.format_board(tmp_path, caller, directory, files, NOW, alive)
    assert ': j2 Paint it' in out and 'next: j1 Fit the gun; j3 Test it' in out
    data = sessions.board_data(tmp_path, caller, directory, files, NOW, alive)
    row = next(s for s in data['sessions'] if s['id'] == SID_A)
    assert row['status']['nextJobs'] == [1, 3] and row['status']['currentJob'] == 2
    assert {j['handle']: j['origin'] for j in data['jobs']}['j1'] == 'next'
    cli(tmp_path, 'jobs', **me(tmp_path))
    lines = capsys.readouterr().out.splitlines()
    assert 'next 1' in next(line for line in lines if line.startswith('j1 ')) and 'next list' in lines[0]
    assert 'next 2' in next(line for line in lines if line.startswith('j3 '))


def test_job_done_with_next_naming_the_job_the_close_promotes_leaves_it_off(tmp_path, capsys):  # review F1
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Aside', **me(tmp_path))
    cli(tmp_path, 'job', 'new', 'Now', **me(tmp_path))  # Aside set aside: the close promotes it
    capsys.readouterr()
    assert cli(tmp_path, 'status', '--job-done', '--next', 'j1', '--next', 'Paint it', **me(tmp_path)) == 0
    assert 'j1 is your current job: left off.' in capsys.readouterr().out
    assert [(j['id'], j['current'], j['closed_how']) for j in jobs_of(tmp_path)] == [
        (1, 1, None), (2, 0, 'done'), (3, 0, None)]
    assert listed(tmp_path) == [(3, 'Paint it')]


def test_a_lower_stage_skill_titled_as_the_current_job_makes_no_twin(tmp_path):  # review F3, R46
    crew(tmp_path)
    for number, (skill, args) in enumerate((('brainstorming', 'Fit the gun'), ('executing-plans', 'docs/plan.md'),
                                            ('brainstorming', 'fit the gun'))):
        path = event_file(tmp_path, {'kind': 'skill', 'skill': f'superpowers:{skill}', 'args': args},
                          name=f'179131681000{number}-a1b2.json')
        cli(tmp_path, 'job', '--event-file', str(path), **me(tmp_path))
    assert [(j['id'], j['title'], j['stage'], j['current']) for j in jobs_of(tmp_path)] == [
        (1, 'Fit the gun', 'build', 1)]
