"""Tests for sessions_store: the project's sessions database (spec 2026-10-15 stage 1a)."""
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'skill'))

import sessions_store as store  # noqa: E402


def db(tmp_path):
    return tmp_path / '.claude' / 'session-roles' / store.DB_NAME


def made(tmp_path):
    conn = store.connect(db(tmp_path))
    store.begin_write(conn)
    store.create(conn)
    store.commit(conn)
    return conn


def test_a_new_database_has_the_schema_version_and_the_delete_journal(tmp_path):
    conn = made(tmp_path)
    assert store.version(conn) == store.SCHEMA_VERSION
    assert conn.execute('PRAGMA journal_mode').fetchone()[0] == 'delete'
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {'sessions', 'former_ids', 'statuses', 'waits', 'starts', 'asks', 'jobs', 'coordinator',
            'settings', 'notes', 'job_links', 'refused'} <= tables  # notes...: schema 21 (j478)


def test_a_database_left_in_wal_is_put_back_to_delete_on_opening(tmp_path):
    made(tmp_path).close()
    conn = sqlite3.connect(db(tmp_path))
    conn.execute('PRAGMA journal_mode = WAL')
    conn.close()
    again = store.connect(db(tmp_path))
    assert again.execute('PRAGMA journal_mode').fetchone()[0] == 'delete'
    again.close()


def test_a_database_newer_than_the_script_is_refused(tmp_path):
    conn = made(tmp_path)
    conn.execute(f'PRAGMA user_version = {store.SCHEMA_VERSION + 1}')
    with pytest.raises(store.StoreNewer):
        store.version(conn)


def test_a_file_that_is_not_a_database_is_damaged_not_busy(tmp_path):
    path = db(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(b'this is not a database, it is sixteen bytes and more' * 4)
    with pytest.raises(store.StoreDamaged) as raised:
        store.version(store.connect(path))
    assert raised.value.path == path


def test_a_held_write_lock_makes_the_next_writer_busy(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'BUSY_SECONDS', 0.1)
    holder = made(tmp_path)
    store.begin_write(holder)
    other = store.connect(db(tmp_path))
    with pytest.raises(store.StoreBusy):
        store.begin_write(other)
    store.rollback(holder)


def test_an_integrity_error_is_neither_busy_nor_damaged(tmp_path):
    conn = made(tmp_path)
    with pytest.raises(sqlite3.IntegrityError):
        with store.classified(conn.path):
            conn.execute("INSERT INTO settings (key, value) VALUES ('a', NULL)")


def test_settings_keep_json_values(tmp_path):
    conn = made(tmp_path)
    store.begin_write(conn)
    store.set_setting(conn, 'import_skipped', ['x.json'])
    store.commit(conn)
    assert store.get_setting(conn, 'import_skipped') == ['x.json']
    assert store.get_setting(conn, 'missing') is None


def test_the_job_sequence_only_rises(tmp_path):
    conn = made(tmp_path)
    store.begin_write(conn)
    assert store.last_job_id(conn) == 0
    store.raise_job_sequence(conn, 9)
    store.raise_job_sequence(conn, 4)
    store.commit(conn)
    assert store.last_job_id(conn) == 9


def test_a_read_only_connection_cannot_write(tmp_path):
    made(tmp_path)
    reader = store.connect(db(tmp_path), read_only=True)
    with pytest.raises(store.StoreReadOnly):
        with store.classified(reader.path):
            reader.execute("INSERT INTO settings (key, value) VALUES ('a', '1')")


def test_a_read_only_connection_to_a_share_uses_the_empty_authority_uri(monkeypatch):
    """j570: `file://server/...` names server as the authority, which SQLite refuses; resolve() stubbed: no network."""
    opened = []

    class Refused(Exception):
        pass

    def connect(target, **_):
        opened.append(target)
        raise Refused

    monkeypatch.setattr(store.sqlite3, 'connect', connect)
    monkeypatch.setattr(store.Path, 'resolve', lambda self, strict=False: self)
    with pytest.raises(Refused):
        store.connect(store.Path('//server/share/work/sessions.db'), read_only=True)
    assert opened == ['file:////server/share/work/sessions.db?mode=ro']


def test_backups_keep_the_newest_seven(tmp_path):
    conn = made(tmp_path)
    folder = db(tmp_path).parent
    for day in range(1, 10):
        store.backup(conn, folder, f'2026-10-{day:02d}')
    kept = sorted(path.name for path in (folder / 'backup').iterdir())
    assert kept == [f'sessions-2026-10-{day:02d}.db' for day in range(3, 10)]
    assert store.newest_backup(folder) == folder / 'backup' / 'sessions-2026-10-09.db'
    copy = sqlite3.connect(folder / 'backup' / 'sessions-2026-10-09.db')
    assert copy.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
    copy.close()


def test_a_damaged_source_names_its_own_file_when_backing_up(tmp_path):
    path = db(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(b'not a database at all, just bytes' * 8)
    with pytest.raises(store.StoreDamaged) as raised:
        store.backup(store.connect(path, read_only=True), path.parent, '2026-10-15')
    assert raised.value.path == path


def test_no_backup_folder_means_no_newest_backup(tmp_path):
    assert store.newest_backup(tmp_path) is None


def test_a_copy_that_fails_part_way_leaves_no_backup_and_the_next_one_is_whole(tmp_path, monkeypatch):
    """Review B-F7: a copy goes to a side name and is renamed only once whole and checked."""
    conn = made(tmp_path)
    folder = db(tmp_path).parent

    def half(self, target, **_):
        target.execute('CREATE TABLE half (x)')  # a page or two written, then the disk fails
        raise sqlite3.OperationalError('disk I/O error')

    monkeypatch.setattr(store.Connection, 'backup', half, raising=False)
    with pytest.raises(store.StoreError):
        store.backup_before_upgrade(conn, folder, '2026-10-15')
    with pytest.raises(store.StoreError):
        store.backup(conn, folder, '2026-10-15')
    assert list((folder / 'backup').iterdir()) == []
    assert store.newest_backup(folder) is None
    monkeypatch.undo()
    for target in (store.backup_before_upgrade(conn, folder, '2026-10-15'), store.backup(conn, folder, '2026-10-15')):
        copy = sqlite3.connect(target)
        assert copy.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
        copy.close()
    assert sorted(path.name for path in (folder / 'backup').iterdir()) == [
        f'pre-v{store.SCHEMA_VERSION}-2026-10-15.db', 'sessions-2026-10-15.db']


def test_a_whole_copy_that_fails_the_check_is_never_kept_as_a_backup(tmp_path, monkeypatch):
    """Review M3: quick_check on the copy not 'ok' -> StoreDamaged, nothing in backup/. Intended: a source whose damage
    quick_check sees blocks backup_before_upgrade too (the damage path then shows the newest backup)."""
    conn = made(tmp_path)
    folder = db(tmp_path).parent
    real_connect = sqlite3.connect

    class Failing(sqlite3.Connection):
        def execute(self, sql, *args):
            return super().execute("SELECT 'row 3 missing from index'" if sql == 'PRAGMA quick_check' else sql, *args)

    monkeypatch.setattr(sqlite3, 'connect', lambda path, **kw: real_connect(path, factory=Failing, **kw)
                        if str(path).endswith('.partial') else real_connect(path, **kw))
    for make in (store.backup_before_upgrade, store.backup):
        with pytest.raises(store.StoreDamaged, match='its copy failed the check: row 3 missing'):
            make(conn, folder, '2026-10-15')
    assert list((folder / 'backup').iterdir()) == []


def test_a_backup_whose_target_is_held_open_is_renamed_after_a_short_wait(tmp_path, monkeypatch):
    """Review M6: Windows refuses os.replace onto a file a reader holds; write_atomic retries, so does the copy."""
    conn = made(tmp_path)
    folder = db(tmp_path).parent
    real_replace, calls = os.replace, []

    def flaky(source, target):
        calls.append(target)
        if len(calls) < 3:
            raise PermissionError(5, 'Access is denied')
        real_replace(source, target)

    monkeypatch.setattr(os, 'replace', flaky)
    monkeypatch.setattr('time.sleep', lambda seconds: None)
    target = store.backup(conn, folder, '2026-10-15')
    assert len(calls) == 3 and target.is_file()
    assert [path.name for path in (folder / 'backup').iterdir()] == ['sessions-2026-10-15.db']


def test_write_atomic_puts_the_file_on_disk_before_it_replaces_the_old_one(tmp_path, monkeypatch):
    """Review B-F9: a crash after the replace never leaves settings.json empty. POSIX also syncs the folder."""
    import sessions_files
    calls = []
    real_fsync, real_replace = os.fsync, os.replace
    monkeypatch.setattr(os, 'fsync', lambda fd: (calls.append('fsync'), real_fsync(fd))[1])
    monkeypatch.setattr(os, 'replace', lambda *a: (calls.append('replace'), real_replace(*a))[1])
    target = tmp_path / 'settings.json'
    target.write_text('old', encoding='utf-8')
    assert sessions_files.write_atomic(target, 'new') == target
    assert target.read_text(encoding='utf-8') == 'new'
    assert calls[:2] == ['fsync', 'replace']
    assert calls[2:] == ([] if os.name == 'nt' else ['fsync'])


# -- a session's record ----------------------------------------------------------------------------------------

SID_A = 'fe81d7a0-f69f-4560-9c4a-c374ba821894'
SID_B = '73239255-5541-4fe5-a139-c1bcc509206e'
SID_C = '2a9d8f32-98b6-4e76-ba4f-4ad78c78bccc'
CLOSED = '2026-10-06T21:00:00Z'


def entry(from_id=SID_B, name='ships', job='Fit the gun', text='The whole message.', received='2026-10-06T19:00:00Z'):
    return {'from': name, 'fromId': from_id, 'job': job, 'text': text, 'received': received}


def payload(sid=SID_A, **fields):
    data = {'sessionId': sid, 'note': 'Weapons.', 'name': 'guns', 'pid': 100, 'procStart': '134357832219800288',
            'cwd': 'C:/Dev/Acme', 'updatedAt': '2026-10-06T20:00:00Z', 'backlog': [], 'waiting': None,
            'status': None, 'starts': [], 'formerIds': [], 'queueDone': [], 'asks': [], 'askLast': 0}
    data.update(fields)
    return data


def write(conn, data, stamp=CLOSED, **options):
    store.begin_write(conn)
    store.write_session(conn, data, stamp, **options)
    store.commit(conn)


def stored(conn):
    return {data['sessionId']: data for data in store.read_sessions(conn)}


def test_a_full_payload_reads_back_exactly(tmp_path):
    conn = made(tmp_path)
    data = payload(
        backlog=[entry(), entry(SID_C, 'terrain', 'Grass', 'All of it.')],
        waiting={'on': 'ships', 'onId': SID_B, 'job': 'Fit the gun', 'then': 'Test it', 'since': '2026-10-06T19:00:00Z'},
        status={'doing': 'Guns', 'next': ['a', 'b'], 'stuck': 'which map?', 'stuckOn': 'user', 'at': '2026-10-06T19:30:00Z'},
        starts=[{'day': '2026-10-06T06:00:00Z', 'task': 'one', 'at': '2026-10-06T07:00:00Z', 'by': 'grant',
                 'grant': '2026-10-06T06:30:00Z'},
                {'day': '2026-10-06T06:00:00Z', 'task': 'two', 'at': '2026-10-06T08:00:00Z', 'by': 'wait'}],
        formerIds=[SID_C], queueDone=[3, 5],
        asks=[{'id': 2, 'run': 'git push', 'why': 'push it', 'at': '2026-10-06T19:40:00Z'}], askLast=2)
    write(conn, data)
    store.begin_write(conn)  # stage 4: next lines are jobs, listed as an import lists them
    store.import_next(conn, store.key_of(conn, SID_A), ['a', 'b'], '2026-10-06T19:30:00Z', '2026-10-06T19:30:00Z')
    store.commit(conn)
    assert stored(conn)[SID_A] == {**data, 'backlog': [{**item, 'id': number}
                                                      for number, item in enumerate(data['backlog'], 1)],
                                   'nextJobs': [3, 4]}  # after the two backlog jobs


def test_a_status_without_a_stuck_line_has_no_stuck_on_and_a_start_without_a_grant_has_no_grant(tmp_path):
    conn = made(tmp_path)
    data = payload(status={'doing': '', 'next': [], 'stuck': '', 'at': '2026-10-06T19:30:00Z'},
                   starts=[{'day': '', 'task': 't', 'at': '2026-10-06T07:00:00Z', 'by': 'adopted'}])
    write(conn, data)
    assert stored(conn)[SID_A] == data


def test_an_extra_key_is_kept(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(space='Game'))
    assert stored(conn)[SID_A]['space'] == 'Game'


def test_backlog_entries_are_jobs_that_keep_their_ids_while_listed(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(backlog=[entry(job='one'), entry(job='two')]))
    ids = [row['id'] for row in conn.execute("SELECT id FROM jobs WHERE origin = 'handover' ORDER BY id")]
    write(conn, payload(backlog=[entry(job='two')]), stamp='2026-10-07T09:00:00Z', closed=[ids[0]])  # backlog done
    rows = conn.execute('SELECT id, title, closed_at, closed_how FROM jobs ORDER BY id').fetchall()
    assert [(row['id'], row['title'], row['closed_how']) for row in rows] == [(ids[0], 'one', 'done'),
                                                                             (ids[1], 'two', None)]
    assert rows[0]['closed_at'] == '2026-10-07T09:00:00Z'
    assert [item['job'] for item in stored(conn)[SID_A]['backlog']] == ['two']


@pytest.mark.parametrize('by,at', [('coordinator', CLOSED), (None, CLOSED), ('coordinator', None)])
def test_inconsistent_handover_cannot_use_a_stale_backlog_or_current_job(tmp_path, by, at):
    conn = made(tmp_path)
    write(conn, payload(backlog=[entry(job='one'), entry(job='two')]))
    before = stored(conn)[SID_A]['backlog']
    assert [item['id'] for item in before] == [1, 2]
    store.begin_write(conn)
    conn.execute('UPDATE jobs SET current = 1, cleared_at = ?, cleared_by = ? WHERE id = 1', (at, by))
    store.commit(conn)
    assert store.job(conn, 1) is None
    record = stored(conn)[SID_A]
    assert 'currentJob' not in record
    assert record['backlog'] == before[1:]
    write(conn, payload(backlog=before[::-1]), closed=[1])
    assert stored(conn)[SID_A]['backlog'] == before[1:]
    hidden = conn.execute('SELECT closed_at, backlog_order FROM jobs WHERE id = 1').fetchone()
    assert tuple(hidden) == (None, 0)


def test_two_equal_entries_are_two_jobs(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(backlog=[entry(), entry()]))
    write(conn, payload(backlog=[entry()]), closed=[2])  # backlog done j2
    assert conn.execute('SELECT COUNT(*) FROM jobs WHERE closed_at IS NULL').fetchone()[0] == 1
    assert stored(conn)[SID_A]['backlog'] == [{**entry(), 'id': 1}]


def test_the_backlog_keeps_its_listed_order(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(backlog=[entry(job='mine')]))
    write(conn, payload(backlog=[entry(job='adopted'), entry(job='mine')]))
    assert [item['job'] for item in stored(conn)[SID_A]['backlog']] == ['adopted', 'mine']


def test_a_sender_with_no_record_becomes_a_party_row_that_never_lists(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(backlog=[entry(SID_C, 'terrain')]))
    party = conn.execute('SELECT has_file, name FROM sessions WHERE conversation_id = ?', (SID_C,)).fetchone()
    assert (party['has_file'], party['name']) == (0, 'terrain')
    assert set(stored(conn)) == {SID_A}
    write(conn, payload(SID_C, name='terrain', backlog=[]))
    assert set(stored(conn)) == {SID_A, SID_C}
    assert conn.execute('SELECT COUNT(*) FROM sessions').fetchone()[0] == 2


def test_after_a_clear_the_row_takes_the_new_id(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(SID_A, backlog=[entry()]))
    key = conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (SID_A,)).fetchone()['id']
    write(conn, payload(SID_C, backlog=[entry()], formerIds=[SID_A]), previous_id=SID_A)
    assert set(stored(conn)) == {SID_C}
    assert conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (SID_C,)).fetchone()['id'] == key
    assert conn.execute('SELECT session FROM former_ids WHERE conversation_id = ?', (SID_A,)).fetchone()[0] == key
    assert conn.execute('SELECT COUNT(*) FROM jobs').fetchone()[0] == 1


def test_a_party_row_under_the_new_id_folds_into_the_cleared_session(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(SID_A))
    write(conn, payload(SID_B, backlog=[entry(SID_C, 'guns, new')]))  # SID_C: a party, the new id of SID_A
    write(conn, payload(SID_C, formerIds=[SID_A]), previous_id=SID_A)
    row = conn.execute('SELECT has_file FROM sessions WHERE conversation_id = ?', (SID_C,)).fetchone()
    assert row['has_file'] == 1
    assert conn.execute('SELECT COUNT(*) FROM sessions').fetchone()[0] == 2
    assert stored(conn)[SID_B]['backlog'][0]['fromId'] == SID_C


def test_absorbing_an_adopted_session_moves_its_jobs_and_deletes_its_row(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(SID_B, backlog=[entry(SID_C, 'terrain', job='theirs')], queueDone=[4]))
    theirs = conn.execute('SELECT id FROM jobs').fetchone()['id']
    write(conn, payload(SID_A, backlog=[entry(SID_C, 'terrain', job='theirs')], formerIds=[SID_B], queueDone=[4]),
          absorbs=SID_B)
    assert set(stored(conn)) == {SID_A}
    assert conn.execute('SELECT id FROM jobs WHERE closed_at IS NULL').fetchone()['id'] == theirs
    assert conn.execute('SELECT COUNT(*) FROM sessions WHERE conversation_id = ?', (SID_B,)).fetchone()[0] == 0


def test_forgetting_closes_open_jobs_dropped_and_keeps_a_party_row(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(SID_B, backlog=[entry(SID_C)], status={'doing': 'x', 'next': [], 'stuck': '', 'at': 'now'}))
    store.begin_write(conn)
    store.forget_session(conn, SID_B, '2026-10-07T10:00:00Z')
    store.commit(conn)
    assert stored(conn) == {}
    job = conn.execute('SELECT closed_how, closed_at FROM jobs').fetchone()
    assert (job['closed_how'], job['closed_at']) == ('dropped', '2026-10-07T10:00:00Z')
    assert conn.execute('SELECT COUNT(*) FROM statuses').fetchone()[0] == 0
    assert conn.execute('SELECT has_file FROM sessions WHERE conversation_id = ?', (SID_B,)).fetchone()[0] == 0


def test_queue_done_closes_open_queued_jobs_and_ignores_junk(tmp_path):
    conn = made(tmp_path)
    store.begin_write(conn)
    owner = store.party(conn, SID_A, 'guns')
    for number in (1, 7):
        conn.execute("INSERT INTO jobs (id, owner, title, text, origin, created_at) "
                     "VALUES (?, ?, 'q', '', 'queued', 't')", (number, owner))
    store.commit(conn)
    write(conn, payload(queueDone=[7, True, 0, -1, 'x']))
    assert [tuple(row) for row in conn.execute('SELECT id, closed_how FROM jobs ORDER BY id')] == [(1, None),
                                                                                                    (7, 'done')]
    assert stored(conn)[SID_A]['queueDone'] == [7]


# -- the coordinator's record ------------------------------------------------------------------------------------

def coordinator(**fields):
    data = {'holder': SID_A, 'holderPid': 100, 'holderProcStart': '134357832219800288',
            'since': '2026-10-08T21:00:00Z', 'day': {'id': '2026-10-15T06:33:10Z', 'closed': None, 'mode': 'normal',
                                                     'atOnce': 3, 'total': 5},
            'grants': {}, 'released': {SID_B: '2026-10-15T07:31:44Z'}, 'queueLast': 4,
            'budget': {'weekDays': 5, 'date': '2026-10-15', 'used': 3.0, 'last': 47.0, 'resetsAt': None, 'at': None,
                       'waived': None}}
    data.update(fields)
    return data


def item(number, job='Grass', queued='2026-10-15T08:00:00Z'):
    return {'id': number, 'job': job, 'text': f'All of {job}.', 'queued': queued}


def save(conn, data, stamp='2026-10-15T09:00:00Z', changed=()):
    store.begin_write(conn)
    store.write_coordinator(conn, data, stamp, changed)
    store.commit(conn)


def test_the_coordinators_data_reads_back_exactly(tmp_path):
    conn = made(tmp_path)
    data = coordinator(queue={SID_B: {'name': 'ships', 'items': [item(3), item(4, 'Trees')]}})
    save(conn, data)
    assert store.read_coordinator(conn) == data


def test_no_coordinator_reads_none_and_a_deleted_one_is_gone_with_its_queue(tmp_path):
    conn = made(tmp_path)
    assert store.read_coordinator(conn) is None
    save(conn, coordinator(queue={SID_B: {'name': 'ships', 'items': [item(3)]}}))
    store.begin_write(conn)
    store.delete_coordinator(conn, '2026-10-15T10:00:00Z')
    store.commit(conn)
    assert store.read_coordinator(conn) is None
    job = conn.execute('SELECT closed_how, closed_at FROM jobs WHERE id = 3').fetchone()
    assert (job['closed_how'], job['closed_at']) == ('dropped', '2026-10-15T10:00:00Z')


def test_queued_items_are_jobs_with_their_queue_ids(tmp_path):
    conn = made(tmp_path)
    save(conn, coordinator(queue={SID_B: {'name': 'ships', 'items': [item(3)]}}))
    job = conn.execute('SELECT * FROM jobs').fetchone()
    assert (job['id'], job['origin'], job['owner_name'], job['closed_at']) == (3, 'queued', 'ships', None)
    assert store.last_job_id(conn) == 3


def test_an_item_left_out_of_the_queue_stays_open(tmp_path):  # spec W: only queue --drop closes one
    conn = made(tmp_path)
    save(conn, coordinator(queue={SID_B: {'name': 'ships', 'items': [item(3), item(4)]}}))
    save(conn, coordinator(queue={SID_B: {'name': 'ships', 'items': [item(4)]}}), stamp='2026-10-15T10:00:00Z')
    assert conn.execute('SELECT closed_at FROM jobs WHERE id = 3').fetchone()[0] is None
    assert [entry['id'] for entry in store.read_coordinator(conn)['queue'][SID_B]['items']] == [3, 4]


def test_a_queued_item_a_session_finished_stays_closed(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(SID_B, queueDone=[3]))  # finished before the coordinator's item is written (import order)
    save(conn, coordinator(queue={SID_B: {'name': 'ships', 'items': [item(3), item(4)]}}))
    assert conn.execute('SELECT closed_how FROM jobs WHERE id = 3').fetchone()[0] == 'done'
    assert [entry['id'] for entry in store.read_coordinator(conn)['queue'][SID_B]['items']] == [4]


def test_a_queue_key_moves_the_job_only_as_the_commands_own_edit(tmp_path):  # spec W: a stale key never moves it
    conn = made(tmp_path)
    save(conn, coordinator(queue={SID_B: {'name': 'ships', 'items': [item(3)]}}))
    save(conn, coordinator(queue={SID_C: {'name': 'ships, new', 'items': [item(3)]}}))
    assert list(store.read_coordinator(conn)['queue']) == [SID_B]
    save(conn, coordinator(queue={SID_C: {'name': 'ships, new', 'items': [item(3)]}}), changed=[3])
    assert list(store.read_coordinator(conn)['queue']) == [SID_C]
    assert conn.execute('SELECT COUNT(*) FROM jobs').fetchone()[0] == 1


def test_a_queued_job_follows_its_session_through_a_clear(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(SID_B))
    save(conn, coordinator(queue={SID_B: {'name': 'ships', 'items': [item(3)]}}))
    write(conn, payload(SID_C, formerIds=[SID_B]), previous_id=SID_B)
    assert list(store.read_coordinator(conn)['queue']) == [SID_C]


def test_a_queue_key_no_session_could_have_is_skipped(tmp_path):
    conn = made(tmp_path)
    save(conn, coordinator(queue={'not-an-id!': {'name': 'x', 'items': [item(4)]},
                                  SID_B: {'name': 'ships', 'items': [item(3)]}}))
    assert conn.execute("SELECT COUNT(*) FROM sessions WHERE conversation_id = 'not-an-id!'").fetchone()[0] == 0
    assert [row[0] for row in conn.execute('SELECT id FROM jobs')] == [3]


def test_a_queue_id_that_is_a_handover_job_says_how_to_fix_the_fixture(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(backlog=[entry()]))
    number = conn.execute('SELECT id FROM jobs').fetchone()[0]
    store.begin_write(conn)
    with pytest.raises(ValueError, match='write the coordinator before any backlog'):
        store.write_coordinator(conn, coordinator(queue={SID_B: {'name': 'ships', 'items': [item(number)]}}), 't')
    store.rollback(conn)


def test_a_holder_no_session_could_have_names_no_row(tmp_path):
    conn = made(tmp_path)
    save(conn, coordinator(holder='../escape', queue={SID_B: {'name': 'ships', 'items': [item(3)]}}))
    assert conn.execute("SELECT COUNT(*) FROM sessions WHERE conversation_id = '../escape'").fetchone()[0] == 0
    assert tuple(conn.execute('SELECT origin_from, origin_id FROM jobs WHERE id = 3').fetchone()) == (None, None)


# -- final review fixes ---------------------------------------------------------------------------------------------

def jobs(conn):
    return [tuple(row) for row in conn.execute('SELECT id, closed_how, origin_name FROM jobs ORDER BY id')]


def test_an_entry_from_an_unnamed_sender_is_stored_under_the_name_it_reads_back_with(tmp_path):
    # Review I1: sessions.py reads an empty sender name as the id's first 8 characters (_entry); a job stored under
    # '' never matched its own entry written back, so it closed done and came back under a new id.
    conn = made(tmp_path)
    write(conn, payload(backlog=[entry(name=None)]))
    write(conn, payload(backlog=[entry(name=SID_B[:8])]))
    assert jobs(conn) == [(1, None, SID_B[:8])]


def test_a_job_stored_with_no_sender_name_keeps_its_id_when_written_back(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(backlog=[entry(name=None)]))
    store.begin_write(conn)
    conn.execute("UPDATE jobs SET origin_name = ''")  # as stage 1a stored it
    store.commit(conn)
    write(conn, payload(backlog=[entry(name=SID_B[:8])]))
    assert [row[:2] for row in jobs(conn)] == [(1, None)]


def test_a_record_with_two_asks_under_one_id_keeps_the_first(tmp_path):
    # Review M3: a hand-edited record; an IntegrityError would fail its project's import for every command.
    conn = made(tmp_path)
    first, second = ({'id': 1, 'run': run, 'why': 'Why.', 'at': '2026-10-06T19:00:00Z'} for run in ('a', 'b'))
    write(conn, payload(asks=[first, second]))
    assert stored(conn)[SID_A]['asks'] == [first]


# -- stage 1b: usage, job ids in the backlog ---------------------------------------------------------------------

def reading(at='2026-10-15T09:00:00Z', seven=42.0, five=12.5):
    return {'at': at, 'sevenDay': {'percentUsed': seven, 'resetsAt': '2026-10-17T07:00:00Z'},
            'fiveHour': None if five is None else {'percentUsed': five, 'resetsAt': None}}


def save_usage(conn, sid, data):
    store.begin_write(conn)
    store.write_usage(conn, sid, data)
    store.commit(conn)


def test_a_version_one_database_is_upgraded_with_the_usage_table(tmp_path):
    conn = store.connect(db(tmp_path))
    store.begin_write(conn)
    for statement in store.SCHEMA[:-(len(store._JOB_STAGES) + 1)]:  # everything before usage and the job stages
        conn.execute(statement)
    conn.execute('PRAGMA user_version = 1')
    store.commit(conn)
    store.begin_write(conn)
    store.upgrade(conn, store.version(conn))
    store.commit(conn)
    assert store.version(conn) == store.SCHEMA_VERSION  # through every step to the ask answers
    assert store.newest_usage(conn) is None


def test_the_newest_reading_of_any_session_is_the_usage(tmp_path):
    conn = made(tmp_path)
    save_usage(conn, SID_A, reading(at='2026-10-15T09:00:00Z', seven=40.0))
    save_usage(conn, SID_B, reading(at='2026-10-15T09:05:00Z', seven=41.0, five=None))
    save_usage(conn, SID_A, reading(at='2026-10-15T09:01:00Z', seven=40.5))
    assert store.newest_usage(conn) == reading(at='2026-10-15T09:05:00Z', seven=41.0, five=None)
    assert conn.execute('SELECT COUNT(*) FROM usage').fetchone()[0] == 2  # one row per session: its latest


def test_a_merged_sessions_reading_moves_to_it_and_a_forgotten_ones_goes(tmp_path):
    conn = made(tmp_path)
    for sid in (SID_B, SID_C):
        write(conn, payload(sid))
        save_usage(conn, sid, reading())
    write(conn, payload(SID_A), absorbs=SID_B)
    store.begin_write(conn)
    store.forget_session(conn, SID_C, CLOSED)
    store.commit(conn)
    assert [row[0] for row in conn.execute('SELECT session FROM usage')] == [store._key_of(conn, SID_A)]


def test_read_back_entries_carry_their_job_ids(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(backlog=[entry(job='one'), entry(job='two')]))
    assert [(item['id'], item['job']) for item in stored(conn)[SID_A]['backlog']] == [(1, 'one'), (2, 'two')]


def test_of_two_equal_entries_the_one_named_by_id_is_the_one_kept(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(backlog=[entry(), entry()]))
    first, second = stored(conn)[SID_A]['backlog']
    write(conn, payload(backlog=[second]), closed=[first['id']])  # backlog done names the first
    assert [item['id'] for item in stored(conn)[SID_A]['backlog']] == [second['id']]
    assert conn.execute('SELECT closed_how FROM jobs WHERE id = ?', (first['id'],)).fetchone()[0] == 'done'


def test_adopted_entries_put_first_keep_their_ids(tmp_path):
    conn = made(tmp_path)
    write(conn, payload(SID_B, backlog=[entry(SID_C, 'terrain', 'Theirs')]))
    write(conn, payload(backlog=[entry(job='Mine')]))
    theirs, mine = stored(conn)[SID_B]['backlog'][0], stored(conn)[SID_A]['backlog'][0]
    write(conn, payload(backlog=[theirs, mine]), absorbs=SID_B)
    assert [(item['id'], item['job']) for item in stored(conn)[SID_A]['backlog']] == [
        (theirs['id'], 'Theirs'), (mine['id'], 'Mine')]


@pytest.mark.parametrize('kept_at, folded_at', [('2026-10-15T09:00:00Z', '2026-10-15T09:05:00Z'),
                                                 ('2026-10-15T09:05:00Z', '2026-10-15T09:00:00Z')])
def test_after_a_clear_the_newer_of_the_two_readings_stays(tmp_path, kept_at, folded_at):
    # Final review 1b M1: after /clear the mod saves a reading under the new id (a party row) before the session's
    # first write folds that row into its own; whichever reading is newer stays.
    conn = made(tmp_path)
    write(conn, payload(SID_A))
    save_usage(conn, SID_A, reading(at=kept_at))
    save_usage(conn, SID_B, reading(at=folded_at))
    write(conn, payload(SID_B), previous_id=SID_A)
    assert [row[0] for row in conn.execute('SELECT at FROM usage')] == ['2026-10-15T09:05:00Z']
