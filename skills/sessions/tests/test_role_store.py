"""Schema 22's role store (j508 task 1, spec D1, D6): the 21 -> 22 upgrade, the seat's compare-and-set revision, merges,
the coordinator mirror's one writer rule, the outside reader. One database in a temp folder per test."""
import re
import sqlite3
from pathlib import Path

import pytest

import outside_hook_core as core
import sessions
import sessions_merge_proof as proof
import sessions_role_store as roles
import sessions_store as store
from helpers import SID_A, SID_B, SID_C, project, put_file

STAMP = '2026-12-14T10:00:00Z'
LATER = '2026-12-14T11:00:00Z'
ROLE_TABLES = ('role_members', 'role_bindings', 'role_notes', 'role_log')
CODEX = 'codex-1a2b3c4d'


@pytest.fixture
def conn(tmp_path):
    connection = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(connection)
    store.create(connection)
    yield connection
    store.rollback(connection)
    connection.close()


def session(conn, row, sid):
    conn.execute('INSERT INTO sessions (id, conversation_id, name, has_file) VALUES (?, ?, ?, 1)', (row, sid, sid[:4]))
    return row


def join(conn, member_id, role='coordinator', harness='claude', row=None, joined=STAMP, pid=None, start=None):
    roles.add_member(conn, roles.Member(role, member_id, row, harness, pid, start, member_id, joined, 'join', None))


def claim(conn, holder, seen=None, role='coordinator', reserved=None):
    return roles.move_seat(conn, role, seen, holder=holder, reserved_for=reserved, fence_hash=None, claim_tip=None,
                           since=STAMP)


def schema(conn):
    return {found[0]: found[1] for found in conn.execute('SELECT name, sql FROM sqlite_master')}


def at_21(conn):
    for table in ROLE_TABLES:
        conn.execute(f'DROP TABLE IF EXISTS {table}')
    conn.execute('PRAGMA user_version = 21')


# -- schema 22 -------------------------------------------------------------------------------------------------------

def test_upgrade_21_to_22_keeps_rows_adds_empty_role_tables(tmp_path):
    put_file(tmp_path, SID_A, 'Guns.')
    with sessions._writing(project(tmp_path)) as conn:
        at_21(conn)
        rows = [tuple(found) for found in conn.execute('SELECT * FROM sessions ORDER BY id')]
    assert len(rows) == 1
    with sessions._writing(project(tmp_path)) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
        assert [tuple(found) for found in conn.execute('SELECT * FROM sessions ORDER BY id')] == rows
        assert [conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in ROLE_TABLES] == [0] * 4


def test_upgrade_20_through_the_notes_shape_check_to_22(tmp_path):
    """F-I2 (main merged): a v20 store, neither the notes nor the role tables, takes UPGRADES[20] (j478's F6 shape
    check, then the notes tables) and UPGRADES[21] (the role tables) in one open: 22, rows kept, role tables empty,
    schema as a fresh create's."""
    put_file(tmp_path, SID_A, 'Guns.')
    with sessions._writing(project(tmp_path)) as conn:
        for table in (*ROLE_TABLES, 'notes', 'job_links', 'refused'):
            conn.execute(f'DROP TABLE IF EXISTS {table}')
        conn.execute('PRAGMA user_version = 20')
        rows = [tuple(found) for found in conn.execute('SELECT * FROM sessions ORDER BY id')]
    with sessions._writing(project(tmp_path)) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
        assert [tuple(found) for found in conn.execute('SELECT * FROM sessions ORDER BY id')] == rows
        assert [conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in ROLE_TABLES] == [0] * 4
        upgraded = schema(conn)
    fresh = store.connect(tmp_path / 'fresh' / store.DB_NAME)
    try:
        store.begin_write(fresh)
        store.create(fresh)
        store.commit(fresh)
        assert schema(fresh) == upgraded
    finally:
        fresh.close()


def test_fresh_create_equals_upgraded_schema(tmp_path):
    made = []
    for name in ('fresh', 'old'):
        connection = store.connect(tmp_path / name / store.DB_NAME)
        try:
            store.begin_write(connection)
            store.create(connection)
            if name == 'old':
                at_21(connection)
                store.upgrade(connection, store.version(connection))
            store.commit(connection)
            made.append(schema(connection))
        finally:
            connection.close()
    assert made[0] == made[1] and set(ROLE_TABLES) <= set(made[0])


def test_no_delete_of_role_bindings():
    skill = Path(store.__file__).parent
    for path in (skill / 'sessions_role_store.py', skill / 'sessions_store.py', *sorted(skill.glob('*.py'))):
        assert not re.search(r'DELETE\s+FROM\s+role_bindings', path.read_text(encoding='utf-8'), re.I), path.name


# -- the seat --------------------------------------------------------------------------------------------------------

def test_move_seat_revision_monotonic_aba(conn):
    count = 'SELECT COUNT(*) FROM role_bindings'
    assert claim(conn, 'A') == 1 and conn.execute(count).fetchone()[0] == 1
    assert claim(conn, None, seen=1) == 2 and conn.execute(count).fetchone()[0] == 1
    assert claim(conn, 'A', seen=2) == 3 and conn.execute(count).fetchone()[0] == 1
    assert roles.binding(conn, 'coordinator') == roles.Binding('coordinator', 'A', None, STAMP, 3, None, None)


def test_move_seat_stale_revision_raises_seat_changed(conn):
    claim(conn, 'A')
    assert claim(conn, None, seen=1, reserved='B') == 2
    with pytest.raises(roles.SeatChanged):
        claim(conn, 'C', seen=1)
    assert roles.binding(conn, 'coordinator') == roles.Binding('coordinator', None, 'B', STAMP, 2, None, None)
    with pytest.raises(ValueError):
        claim(conn, 'C', seen=2, reserved='B')


def test_insert_twice_raises_seat_changed(conn):
    claim(conn, 'A')
    with pytest.raises(roles.SeatChanged):
        claim(conn, 'B')
    assert roles.binding(conn, 'coordinator').holder == 'A' and roles.binding(conn, 'dev') is None


def test_first_insert_failure_without_a_seat_reraises(conn):
    with pytest.raises(sqlite3.IntegrityError):
        roles.move_seat(conn, 'coordinator', None, holder='A', reserved_for=None, fence_hash=None, claim_tip=None,
                        since=None)  # NOT NULL: a caller bug, not a lost race
    assert roles.binding(conn, 'coordinator') is None
    claim(conn, 'A')
    with pytest.raises(roles.SeatChanged):
        claim(conn, 'B')


def test_members_rejoin_and_refresh_process(conn):
    join(conn, '5', row=5, pid=10, start='100')
    join(conn, '5', role='dev', row=5, pid=10, start='100')
    roles.set_left(conn, 'coordinator', '5', LATER)
    assert roles.member(conn, 'coordinator', '5').left_at == LATER
    join(conn, '5', row=5, joined=LATER, pid=11, start='111')  # rejoin: same row, re-activated
    again = roles.member(conn, 'coordinator', '5')
    assert (again.left_at, again.joined_at, again.pid) == (None, STAMP, 11)
    roles.refresh_process(conn, '5', 12, '122')
    assert {(row.role, row.pid, row.proc_start) for row in (roles.member(conn, 'coordinator', '5'),
                                                             roles.member(conn, 'dev', '5'))} == {
        ('coordinator', 12, '122'), ('dev', 12, '122')}
    assert [row.member_id for row in roles.members(conn, 'coordinator')] == ['5']


def test_note_text_over_cap_raises(conn):
    with pytest.raises(ValueError):
        roles.write_note(conn, 'coordinator', 2, '5', STAMP, {}, 'x' * (roles.ROLE_NOTE_TEXT_MAX + 1))
    assert roles.latest_note(conn, 'coordinator') is None
    roles.write_note(conn, 'coordinator', 2, '5', STAMP, {'tip': 'abc'}, 'x' * roles.ROLE_NOTE_TEXT_MAX)
    roles.write_note(conn, 'coordinator', 4, '5', LATER, {}, 'later')
    assert roles.latest_note(conn, 'coordinator') == roles.Note('coordinator', 4, '5', LATER, {}, 'later')


# -- merges ----------------------------------------------------------------------------------------------------------

def test_merge_repoints_role_rows(conn):
    session(conn, 5, SID_A)
    session(conn, 9, SID_B)
    join(conn, '5', row=5)
    join(conn, CODEX, harness='codex')
    claim(conn, '5')
    claim(conn, None, role='dev', reserved='5')
    roles.write_note(conn, 'dev', 1, '5', STAMP, {}, 'notes')
    roles.log(conn, STAMP, 'coordinator', 1, '5', 'claim', {'from': None, 'to': '5'})
    store._merge(conn, 5, 9, LATER)
    assert roles.binding(conn, 'coordinator').holder == '9' and roles.binding(conn, 'coordinator').revision == 1
    assert roles.binding(conn, 'dev').reserved_for == '9'
    assert [(row.member_id, row.session_row) for row in roles.members(conn, 'coordinator')] == [('9', 9), (CODEX, None)]
    assert roles.latest_note(conn, 'dev').written_by == '9'
    assert [found[0] for found in conn.execute('SELECT member_id FROM role_log')] == ['9']
    assert ('role_members', 'session_row', '1') in proof._REFERENCES
    sources = [{'ids': [SID_A], 'old_id': 5, 'name': 'SFX', 'registered': 'SFX', 'note': '', 'wait': None,
                'doing': '', 'stuck': '', 'stuck_job': None, 'extra': None, 'ask_map': {}, 'handoff': None}]
    number = store.record_merge(conn, 9, 'effects', 'plan01', 'backup/x.db', {}, sources, ['SFX'], LATER)
    record = next(each for each in store.merge_records(conn) if each.id == number)
    assert proof.db_proof(conn, record, None) == []
    join(conn, 'left-behind', row=5)  # a row the merge missed: the proof names it
    row = conn.execute("SELECT rowid FROM role_members WHERE member_id = 'left-behind'").fetchone()[0]
    assert proof.db_proof(conn, record, None) == [f'role_members row {row}: session_row 5 has no sessions row']


def test_merge_two_member_rows_keeps_earliest_joined(conn):
    session(conn, 5, SID_A)
    session(conn, 9, SID_B)
    join(conn, '5', row=5, joined='2026-12-01T00:00:00Z')  # gone's row earlier, left; into's active
    roles.set_left(conn, 'coordinator', '5', STAMP)
    join(conn, '9', row=9, joined='2026-12-10T00:00:00Z')
    join(conn, '9', role='dev', row=9, joined='2026-12-02T00:00:00Z')  # into's row earlier
    join(conn, '5', role='dev', row=5, joined='2026-12-03T00:00:00Z')
    claim(conn, '9')
    store._merge(conn, 5, 9, LATER)
    [coordinator] = roles.members(conn, 'coordinator')
    [dev] = roles.members(conn, 'dev')
    assert (coordinator.member_id, coordinator.session_row, coordinator.joined_at, coordinator.left_at) == (
        '9', 9, '2026-12-01T00:00:00Z', None)
    assert (dev.member_id, dev.joined_at) == ('9', '2026-12-02T00:00:00Z')
    assert [tuple(found) for found in conn.execute(
        "SELECT role, revision, member_id, at FROM role_log WHERE action = 'merge' ORDER BY role")] == [
        ('coordinator', 1, '9', LATER), ('dev', 0, '9', LATER)]


def test_merge_two_member_rows_takes_process_from_into(conn):
    session(conn, 5, SID_A)
    session(conn, 9, SID_B)
    join(conn, '5', row=5, joined='2026-12-01T00:00:00Z', pid=100, start='old')  # gone's row earlier, stale process
    join(conn, '9', row=9, joined='2026-12-10T00:00:00Z', pid=200, start='new')
    claim(conn, '9')
    store._merge(conn, 5, 9, LATER)
    [kept] = roles.members(conn, 'coordinator')
    assert (kept.member_id, kept.joined_at, kept.pid, kept.proc_start) == ('9', '2026-12-01T00:00:00Z', 200, 'new')
    assert roles.mirror_fields(conn) == {'holder': SID_B, 'holderPid': 200, 'holderProcStart': 'new'}


# -- the coordinator mirror (D6) -------------------------------------------------------------------------------------

def test_write_coordinator_takes_holder_from_binding(conn):
    session(conn, 5, SID_A)
    session(conn, 9, SID_B)
    stale = {'holder': SID_B, 'holderPid': 7, 'holderProcStart': '99', 'since': STAMP, 'grants': {}}
    store.write_coordinator(conn, stale, STAMP)
    assert store.read_coordinator(conn) == stale  # no binding: the dict as given
    join(conn, '5', row=5, pid=4242, start='134357832219800188')
    join(conn, CODEX, harness='codex')
    claim(conn, '5')
    store.write_coordinator(conn, stale, STAMP)
    assert store.read_coordinator(conn) == {**stale, 'holder': SID_A, 'holderPid': 4242,
                                            'holderProcStart': '134357832219800188'}
    for seen, holder, reserved in ((1, None, None), (2, None, '5'), (3, CODEX, None)):  # vacant, reserved, Codex
        claim(conn, holder, seen=seen, reserved=reserved)
        store.write_coordinator(conn, stale, STAMP)
        assert store.read_coordinator(conn) == {'since': STAMP, 'grants': {}}, (holder, reserved)


# -- outside readers (T2) --------------------------------------------------------------------------------------------

def test_outside_hook_core_reads_schema_22(tmp_path):
    assert core.SCHEMA_EXPECTED == store.SCHEMA_VERSION
    for version in (store.SCHEMA_VERSION, 22, 21, 20):
        path = tmp_path / str(version) / store.DB_NAME
        connection = store.connect(path)
        try:
            store.begin_write(connection)
            store.create(connection)
            if version < 22:
                at_21(connection)
            connection.execute(f'PRAGMA user_version = {version}')
            session(connection, 1, SID_C)
            store.commit(connection)
            assert connection.execute('PRAGMA user_version').fetchone()[0] == version
        finally:
            connection.close()
        if version == 20:
            with pytest.raises(core.Unreadable):
                with core.snapshot(path):
                    pass
            continue
        with core.snapshot(path) as reader:
            assert reader.execute('SELECT conversation_id FROM sessions').fetchall() == [(SID_C,)]
