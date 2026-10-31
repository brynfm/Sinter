"""Stage 4 in the store (spec 2026-10-15 "Stage 4"): the jobs table at schema 4, a session's next list, the
invariant that a listed job is open and not current (R44), the upgrade from 3 (R51, R52)."""
import json
import sqlite3

import pytest

import sessions_next
import sessions_store as store
from helpers import SID_A, SID_B

STAMP = '2026-10-15T10:00:00Z'
LATER = '2026-10-15T11:00:00Z'


def made(tmp_path):
    conn = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(conn)
    store.create(conn)
    return conn


def version_3(tmp_path):
    """A database as stage 3 made it: SCHEMA is still the version-3 shape (create() rebuilds jobs after it)."""
    conn = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(conn)
    for statement in store.SCHEMA:
        conn.execute(statement)
    conn.execute('PRAGMA user_version = 3')
    return conn


def listed(conn, owner):
    return [(r['id'], r['title'], r['origin']) for r in
            conn.execute('SELECT * FROM jobs WHERE owner = ? AND next_rank IS NOT NULL ORDER BY next_rank', (owner,))]


def test_a_new_database_is_at_schema_4_and_takes_origin_next(tmp_path):
    conn = made(tmp_path)
    assert conn.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
    assert 'next_rank' in {c['name'] for c in conn.execute('PRAGMA table_info(jobs)')}
    owner = store.party(conn, SID_A, 'guns')
    assert store.set_next_list(conn, owner, [(None, 'Fit the gun')], STAMP, 'session') == ([1], [1], [], [])
    assert listed(conn, owner) == [(1, 'Fit the gun', 'next')]
    assert [(h['stage'], h['by'], h['note']) for h in store.history(conn, 1)] == [('intake', 'session', 'new')]


def test_a_listed_job_can_never_be_current_or_closed(tmp_path):
    conn = made(tmp_path)
    owner = store.party(conn, SID_A, 'guns')
    store.set_next_list(conn, owner, [(None, 'A')], STAMP, 'session')
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute('UPDATE jobs SET current = 1 WHERE id = 1')


def test_becoming_current_closing_moving_and_requeueing_take_a_job_off_the_list(tmp_path):
    conn = made(tmp_path)
    owner, other = store.party(conn, SID_A, 'guns'), store.party(conn, SID_B, 'ships')
    store.set_next_list(conn, owner, [(None, 'A'), (None, 'B'), (None, 'C')], STAMP, 'session')
    store.make_current(conn, 1, LATER)
    store.close_job(conn, 2, 'done', LATER, 'session')
    store.move_job(conn, 3, other, SID_A, 'guns', 'text', LATER)
    assert listed(conn, owner) == [] and listed(conn, other) == []


def test_closing_the_current_job_promotes_a_listed_set_aside_one_off_the_list(tmp_path):
    conn = made(tmp_path)
    owner = store.party(conn, SID_A, 'guns')
    aside = store.new_job(conn, owner, 'Aside', 'build', STAMP, 'session', current=True)
    now = store.new_job(conn, owner, 'Now', 'spec', LATER, 'session', current=True)  # Aside set aside
    store.set_next_list(conn, owner, [(aside, 'Aside')], LATER, 'session')
    store.close_job(conn, now, 'done', LATER, 'session')  # _promote makes Aside current: it must leave the list
    row = conn.execute('SELECT current, next_rank FROM jobs WHERE id = ?', (aside,)).fetchone()
    assert (row['current'], row['next_rank']) == (1, None)


def test_a_line_off_the_list_drops_a_never_started_next_job_and_keeps_the_rest(tmp_path):
    conn = made(tmp_path)
    owner = store.party(conn, SID_A, 'guns')
    handover = conn.execute("INSERT INTO jobs (owner, title, text, origin, created_at, stage_at) "
                            "VALUES (?, 'Handed', '', 'handover', ?, ?)", (owner, STAMP, STAMP)).lastrowid
    store.set_next_list(conn, owner, [(None, 'Drop me'), (handover, 'Handed')], STAMP, 'session')
    assert store.set_next_list(conn, owner, [], LATER, 'session') == ([], [], [2], [])
    drop = conn.execute('SELECT closed_how FROM jobs WHERE id = 2').fetchone()
    keep = conn.execute('SELECT closed_at FROM jobs WHERE id = ?', (handover,)).fetchone()
    assert drop['closed_how'] == 'dropped' and keep['closed_at'] is None
    assert store.history(conn, 2)[-1]['note'] == 'off the next list'


def test_a_set_aside_next_job_off_the_list_stays_open_and_requeue_or_merge_clear_the_rank(tmp_path):  # P11
    conn = made(tmp_path)
    owner, other = store.party(conn, SID_A, 'guns'), store.party(conn, SID_B, 'ships')
    store.set_next_list(conn, owner, [(None, 'Started once')], STAMP, 'session')  # j1
    store.make_current(conn, 1, STAMP)
    store.new_job(conn, owner, 'Other', 'spec', LATER, 'session', current=True)  # j2; j1 set aside
    store.set_next_list(conn, owner, [(1, 'Started once')], LATER, 'session')
    assert store.set_next_list(conn, owner, [], LATER, 'session') == ([], [], [], [])  # set aside once: kept open
    queue = {'holder': SID_B, 'queue': {SID_A: {'name': 'guns', 'items': [{'id': 7, 'job': 'Q', 'queued': STAMP}]}}}
    store.write_coordinator(conn, queue, STAMP)
    store.set_next_list(conn, owner, [(7, 'Q'), (None, 'M')], STAMP, 'session')  # M: j8
    store.write_coordinator(conn, {'holder': SID_B, 'queue': {SID_B: queue['queue'][SID_A]}}, LATER)
    store.close_job(conn, 8, 'merged', LATER, 'session')
    rows = {r['id']: (r['owner'], r['next_rank'], r['closed_at']) for r in conn.execute('SELECT * FROM jobs')}
    assert rows[1][1:] == (None, None) and rows[7][:2] == (other, None) and rows[8][1] is None


def test_a_merged_sessions_list_goes_after_the_adopters(tmp_path):
    conn = made(tmp_path)
    gone, into = store.party(conn, SID_B, 'ships'), store.party(conn, SID_A, 'guns')
    store.set_next_list(conn, into, [(None, 'Mine')], STAMP, 'session')
    store.set_next_list(conn, gone, [(None, 'Theirs 1'), (None, 'Theirs 2')], STAMP, 'session')
    store._merge(conn, gone, into, LATER)
    assert [title for _, title, _ in listed(conn, into)] == ['Mine', 'Theirs 1', 'Theirs 2']


def test_read_sessions_derives_next_from_the_list_and_builds_a_status_when_there_is_no_row(tmp_path):
    conn = made(tmp_path)
    store.write_session(conn, {'sessionId': SID_A, 'backlog': [], 'status': {'doing': 'x', 'next': ['ignored'],
                                                                           'stuck': '', 'at': STAMP}}, STAMP)
    store.write_session(conn, {'sessionId': SID_B, 'backlog': []}, STAMP)
    a, b = store.key_of(conn, SID_A), store.key_of(conn, SID_B)
    assert conn.execute('SELECT next FROM statuses WHERE session = ?', (a,)).fetchone()['next'] == '[]'
    store.set_next_list(conn, a, [(None, 'One'), (None, 'Two')], STAMP, 'session')
    store.set_next_list(conn, b, [(None, 'Three')], LATER, 'session')
    store.new_job(conn, a, 'Doing it', 'build', STAMP, 'session', current=True)
    payloads = {p['sessionId']: p for p in store.read_sessions(conn)}
    assert payloads[SID_A]['status']['next'] == ['One', 'Two'] and payloads[SID_A]['nextJobs'] == [1, 2]
    assert payloads[SID_A]['currentJob'] == 4
    assert payloads[SID_B]['status'] == {'doing': '', 'next': ['Three'], 'stuck': '', 'at': LATER}  # R59
    assert 'currentJob' not in payloads[SID_B]


def test_the_upgrade_from_3_keeps_ids_sequence_history_and_lists_the_status_lines(tmp_path, capsys):
    conn = version_3(tmp_path)
    owner = store.party(conn, SID_A, 'guns')
    conn.execute("INSERT INTO statuses (session, doing, next, stuck, at) VALUES (?, 'x', ?, '', ?)",
                 (owner, json.dumps(['Fit the gun', 'nothing else', 'Fit the gun', 'j7 old handle']), STAMP))
    for number, title in ((3, 'Three'), (5, 'Five')):
        conn.execute("INSERT INTO jobs (id, owner, title, text, origin, created_at, stage, stage_at) "
                     "VALUES (?, ?, ?, '', 'request', ?, 'intake', ?)", (number, owner, title, STAMP, STAMP))
        store._history(conn, number, 'intake', STAMP, 'command', 'new')
    conn.execute('DELETE FROM jobs WHERE id = 5')
    conn.execute('DELETE FROM job_history WHERE job = 5')  # no orphan: foreign_key_check stays quiet (P12)
    conn.execute("UPDATE sqlite_sequence SET seq = 40 WHERE name = 'jobs'")
    store.upgrade(conn, 3)
    assert conn.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
    assert store.last_job_id(conn) >= 40
    assert [(r['id'], r['title'], r['origin'], r['created_at'], r['stage_at']) for r in conn.execute(
        'SELECT * FROM jobs WHERE next_rank IS NOT NULL ORDER BY next_rank')] == [
        (41, 'Fit the gun', 'next', STAMP, STAMP), (42, 'j7 old handle', 'next', STAMP, STAMP)]
    assert [h['by'] for h in store.history(conn, 41)] == ['import'] and store.history(conn, 3)
    assert conn.execute('SELECT next FROM statuses').fetchone()['next'] == '[]'
    names = {r['name'] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert {'jobs_open', 'jobs_current'} <= names
    assert 'nothing else' in capsys.readouterr().err


@pytest.mark.parametrize('raw', ['not json', '{"a": 1}', '[1, null, "Real task"]'])
def test_a_damaged_status_line_upgrades_without_raising(tmp_path, raw):
    conn = version_3(tmp_path)
    owner = store.party(conn, SID_A, 'guns')
    conn.execute("INSERT INTO statuses (session, doing, next, stuck, at) VALUES (?, '', ?, '', ?)", (owner, raw, STAMP))
    store.upgrade(conn, 3)
    titles = [r['title'] for r in conn.execute('SELECT title FROM jobs')]
    assert titles == (['Real task'] if raw.startswith('[') else [])


def test_the_pre_upgrade_backup_is_kept_outside_the_daily_prune(tmp_path):
    conn = made(tmp_path)
    store.commit(conn)  # R43: never from a connection holding the write lock
    target = store.backup_before_upgrade(conn, tmp_path, '2026-10-15')
    assert target.name == f'pre-v{store.SCHEMA_VERSION}-2026-10-15.db' and target.is_file()
    assert not target.match('sessions-*.db')
    before = target.stat().st_mtime_ns
    assert store.backup_before_upgrade(conn, tmp_path, '2026-10-15') == target  # P6: kept, not overwritten
    assert target.stat().st_mtime_ns == before


def test_resolve_names_jobs_by_handle_then_folded_title_listed_first():
    jobs = [{'id': 4, 'title': 'Fix the compass', 'next_rank': None, 'current': 0},
            {'id': 9, 'title': 'fix the compass.', 'next_rank': 0, 'current': 0},
            {'id': 12, 'title': 'Handed over', 'next_rank': None, 'current': 1}]
    listing = sessions_next.resolve(['FIX  the Compass', 'j4: whatever', 'brand new', 'j12', 'nothing queued'], jobs)
    assert listing.ids == (9, 4, None) and listing.titles[2] == 'brand new' and listing.left_off == (12,)


@pytest.mark.parametrize('lines, said', [
    (['a', 'A.'], 'twice'), (['j99'], 'not an open job of yours'), (['j4', 'Fix the compass'], 'j4 twice')])
def test_resolve_refuses_strictly_and_skips_leniently(lines, said):
    jobs = [{'id': 4, 'title': 'Fix the compass', 'next_rank': None, 'current': 0}]
    with pytest.raises(sessions_next.NextRefused, match=said):
        sessions_next.resolve(lines, jobs)
    assert sessions_next.resolve(lines, jobs, strict=False).ids  # never raises


@pytest.mark.parametrize('line, note', [('nothing queued', True), ('None.', True), ('Nothing else', True),
                                        ('nothing queued yet', True), ('nothing to do', True),
                                        ('Nothing new', True), ('nothing pending', True),
                                        ('Nothing further.', True), ('none at the moment', True),
                                        ('nothing until Robin answers', True), ('None till the fix lands.', True),
                                        ('None of the guns fire', False), ('Nothing-burger bug', False),
                                        ('Nothing newer than the gun', False)])  # review F4
def test_a_note_is_a_whole_line_never_a_task_that_starts_with_none(line, note):  # D1
    assert bool(sessions_next.NOTE_LINE.fullmatch(line)) is note


def test_resolve_counts_the_job_being_closed_as_gone():
    jobs = [{'id': 4, 'title': 'Finished', 'next_rank': None, 'current': 1}]
    assert sessions_next.resolve(['Finished'], jobs, closing=4).ids == (None,)  # R49: a new job
    with pytest.raises(sessions_next.NextRefused):
        sessions_next.resolve(['j4'], jobs, closing=4)


def test_resolve_counts_the_job_the_close_promotes_as_current():  # review F1: _promote's pick (J12)
    jobs = [{'id': 1, 'title': 'Old', 'current': 0, 'set_aside': '2026-10-15T09:00:00Z', 'next_rank': None},
            {'id': 2, 'title': 'Aside', 'current': 0, 'set_aside': STAMP, 'next_rank': None},
            {'id': 3, 'title': 'Now', 'current': 1, 'set_aside': None, 'next_rank': None},
            {'id': 4, 'title': 'Later', 'current': 0, 'set_aside': None, 'next_rank': None}]
    listing = sessions_next.resolve(['Aside', 'j1', 'Later'], jobs, closing=3)
    assert listing.left_off == (2,) and listing.ids == (1, 4)


def test_set_next_list_leaves_a_current_or_closed_job_off_instead_of_raising(tmp_path):  # review F1
    conn = made(tmp_path)
    owner = store.party(conn, SID_A, 'guns')
    now = store.new_job(conn, owner, 'Now', 'spec', STAMP, 'session', current=True)
    gone = store.new_job(conn, owner, 'Gone', 'intake', STAMP, 'session', current=False)
    store.close_job(conn, gone, 'done', STAMP, 'session')
    assert store.set_next_list(conn, owner, [(now, 'Now'), (gone, 'Gone'), (None, 'B')], LATER, 'session')[0] == [3]
    assert listed(conn, owner) == [(3, 'B', 'next')]


def test_the_jobs_rebuild_refuses_to_run_with_foreign_keys_on(tmp_path):  # review F5
    conn = store.connect(tmp_path / store.DB_NAME)
    conn.execute('PRAGMA foreign_keys = ON')  # outside a transaction: the only place it takes effect
    store.begin_write(conn)
    for statement in store.SCHEMA:
        conn.execute(statement)
    conn.execute('PRAGMA user_version = 3')
    owner = store.party(conn, SID_A, 'guns')
    conn.execute("INSERT INTO jobs (owner, title, text, origin, created_at, stage, stage_at) "
                 "VALUES (?, 'One', '', 'request', ?, 'intake', ?)", (owner, STAMP, STAMP))
    store._history(conn, 1, 'intake', STAMP, 'command', 'new')
    with pytest.raises(RuntimeError, match='foreign keys'):
        store.upgrade(conn, 3)
