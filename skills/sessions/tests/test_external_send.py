"""j58 T3 (store part): outside names, outside work rows, the visibility predicate, the reopen guard. The CLI verbs
(`external`, `send --external`) and the framing at print sites are not built yet."""
import pytest

from helpers import NOW, SID_A, project, sessions, store

STAMP = '2026-10-06T20:00:00Z'
NAME = 'antigravity:builder'


def _filed(root, name=NAME, title='Fix the gun', cleared=False):
    """One outside job for guns; its owner row and its id."""
    with sessions._writing(project(root)) as conn:
        owner = store.party(conn, SID_A, 'guns')
        number = store.file_external(conn, owner, name, title, 'the body', STAMP)
        if cleared:
            conn.execute("UPDATE jobs SET cleared_at = ?, cleared_by = 'coordinator' WHERE id = ?", (STAMP, number))
    return owner, number


def test_registry_adds_lists_and_removes_names(tmp_path):
    with sessions._writing(project(tmp_path)) as conn:
        store.add_external(conn, 'b-harness:role', STAMP)
        store.add_external(conn, NAME, STAMP)
        store.add_external(conn, NAME, STAMP)  # twice: one row
        assert store.externals(conn) == [NAME, 'b-harness:role']
        store.remove_external(conn, NAME)
        assert store.externals(conn) == ['b-harness:role']


def test_filed_row_is_external_uncleared_and_named(tmp_path):
    _, number = _filed(tmp_path)
    with sessions._reading(project(tmp_path)) as conn:
        row = conn.execute('SELECT * FROM jobs WHERE id = ?', (number,)).fetchone()
    assert (row['origin'], row['origin_name'], row['cleared_at'], row['cleared_by']) == ('external', NAME, None, None)
    assert (row['title'], row['text'], row['stage'], row['current'], row['closed_at']) == (
        'Fix the gun', 'the body', 'intake', 0, None)


def test_open_count_counts_open_uncleared_rows_per_name_and_in_all(tmp_path):
    _filed(tmp_path)
    _filed(tmp_path)
    _filed(tmp_path, name='other:role')
    _filed(tmp_path, cleared=True)
    _, closed = _filed(tmp_path)
    with sessions._writing(project(tmp_path)) as conn:
        store.close_job(conn, closed, 'dropped', STAMP, 'command')
        assert store.open_external_count(conn, NAME) == 2
        assert store.open_external_count(conn, None) == 3


def test_an_uncleared_row_is_in_no_session_or_board_listing(tmp_path):
    owner, number = _filed(tmp_path)
    with sessions._writing(project(tmp_path)) as conn:
        conn.execute('UPDATE jobs SET next_rank = 0 WHERE id = ?', (number,))
        listings = {'open_jobs': store.open_jobs(conn, owner), 'job_list': store.job_list(conn, owner, False),
                    'job_list all': store.job_list(conn, None, False), 'board_jobs': store.board_jobs(conn, STAMP)[0],
                    'jobs_not_dropped': store.jobs_not_dropped(conn), 'next_job_titles': store.next_job_titles(conn)}
    for name, rows in listings.items():
        assert rows == [], name


def test_a_cleared_row_is_listed(tmp_path):
    owner, number = _filed(tmp_path, cleared=True)
    with sessions._reading(project(tmp_path)) as conn:
        assert [row['id'] for row in store.open_jobs(conn, owner)] == [number]
        assert [row['id'] for row in store.board_jobs(conn, STAMP)[0]] == [number]


def test_reopen_refuses_an_uncleared_external_row(tmp_path):
    _, number = _filed(tmp_path)
    with sessions._writing(project(tmp_path)) as conn:
        store.close_job(conn, number, 'dropped', STAMP, 'command')
        with pytest.raises(ValueError, match='not cleared'):
            store.reopen_job(conn, number, STAMP, 'session')
        assert store.job(conn, number)['closed_at'] == STAMP


def test_job_reopen_by_the_target_is_refused(tmp_path):
    _, number = _filed(tmp_path)
    with sessions._writing(project(tmp_path)) as conn:
        store.close_job(conn, number, 'dropped', STAMP, 'command')
        owner = store.key_of(conn, SID_A)
        with pytest.raises(sessions.Refusal, match='not cleared'):
            sessions.sessions_work._reopen(conn, owner, number, STAMP)
    assert NOW  # the fixture clock: unused by the store calls
