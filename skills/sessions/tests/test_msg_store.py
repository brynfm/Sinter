"""Schema 23's message store (S2 task 2, spec docs/s2/2026-12-14-s2-messaging-spec.md D1): the 22 -> 23 upgrade, one
live chat row per thread, ids never reused, the recipient check, Codex ids, harness names, merges, retention, held
roles, the store opener. One database in a temp folder per test; clocks fixed."""
import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import role_identity
import sessions_msg_store as msg
import sessions_role_store as roles
import sessions_store as store
from helpers import SID_A, SID_B
from sessions_base import Refusal, _stamp

STAMP = '2026-12-14T10:00:00Z'
LATER = '2026-12-14T11:00:00Z'
NOW = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
MSG_TABLES = ('chat_members', 'messages', 'msg_log')
THREAD = 'a' * 64
CODEX = 'codex-1a2b3c4d'


@pytest.fixture
def conn(tmp_path):
    connection = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(connection)
    store.create(connection)
    yield connection
    store.rollback(connection)
    connection.close()


def schema(conn):
    return {found[0]: found[1] for found in conn.execute('SELECT name, sql FROM sqlite_master')}


def at_22(conn):
    """The database as schema 22 left it: no message tables, no prefer columns."""
    for table in MSG_TABLES:
        conn.execute(f'DROP TABLE IF EXISTS {table}')
    for column in msg.JOB_COLUMNS:
        conn.execute(f'ALTER TABLE jobs DROP COLUMN {column}')
    conn.execute('PRAGMA user_version = 22')


def session(conn, row, sid):
    conn.execute('INSERT INTO sessions (id, conversation_id, name, has_file) VALUES (?, ?, ?, 1)', (row, sid, sid[:4]))
    return row


def pending(member_id=CODEX, thread=THREAD, harness='codex'):
    return msg.ChatMember(member_id, harness, 'Reviewer', thread, 'pending', 'c' * 64, LATER, STAMP, None, None, None,
                          None)


def note(from_member='5', to_member=CODEX, to_role=None, body='Hello.', created=STAMP, harness='claude', kind='note',
         reply_to=None, body_hash='h' * 64):
    return msg.Message(0, from_member, harness, to_member, to_role, kind, reply_to, body, body_hash, created, None, None,
                       None)


def count(conn, table):
    return conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]


# -- schema 23 -------------------------------------------------------------------------------------------------------

def test_upgrade_22_to_23_keeps_rows_adds_empty_tables_and_null_job_columns(tmp_path):
    connection = store.connect(tmp_path / store.DB_NAME)
    try:
        store.begin_write(connection)
        store.create(connection)
        session(connection, 1, SID_A)
        store.new_job(connection, 1, 'Fit the gun', 'build', STAMP, 'session', True)
        at_22(connection)
        store.commit(connection)
        jobs = [tuple(found) for found in connection.execute('SELECT * FROM jobs ORDER BY id')]
        sessions = [tuple(found) for found in connection.execute('SELECT * FROM sessions ORDER BY id')]
        store.begin_write(connection)
        store.upgrade(connection, store.version(connection))
        store.commit(connection)
        assert store.version(connection) == store.SCHEMA_VERSION >= 23  # 24 (j614 S2b) adds no table
        assert [count(connection, table) for table in MSG_TABLES] == [0, 0, 0]
        assert [tuple(found) for found in connection.execute('SELECT * FROM sessions ORDER BY id')] == sessions
        upgraded = connection.execute('SELECT * FROM jobs ORDER BY id').fetchall()
        assert [tuple(found)[:-2] for found in upgraded] == jobs
        assert [(found['prefer_harness'], found['prefer_model']) for found in upgraded] == [(None, None)]
    finally:
        connection.close()


def test_fresh_create_equals_upgraded(tmp_path):
    made = []
    for name in ('fresh', 'old'):
        connection = store.connect(tmp_path / name / store.DB_NAME)
        try:
            store.begin_write(connection)
            store.create(connection)
            if name == 'old':
                at_22(connection)
                store.upgrade(connection, store.version(connection))
            store.commit(connection)
            made.append(schema(connection))
        finally:
            connection.close()
    assert made[0] == made[1] and set(MSG_TABLES) <= set(made[0])


def test_msg_tables_twice_change_nothing(conn):
    """Review T2-M3: UPGRADES[22] run again on a 23 store (a rerun after a failed commit) leaves the schema as it is."""
    before = schema(conn)
    store._msg_tables(conn)
    assert schema(conn) == before


def test_interim_message_table_refused_before_version_moves(tmp_path):
    """Review T2-M2: a messages table of another shape (an interim S2 build) is never kept as 23's: StoreError,
    user_version stays 22, the table and its rows as they were."""
    connection = store.connect(tmp_path / store.DB_NAME)
    try:
        store.begin_write(connection)
        store.create(connection)
        at_22(connection)
        connection.execute('CREATE TABLE messages (id INTEGER PRIMARY KEY, text TEXT)')
        connection.execute("INSERT INTO messages (text) VALUES ('interim')")
        store.commit(connection)
        store.begin_write(connection)
        with pytest.raises(store.StoreError, match='messages'):
            store.upgrade(connection, store.version(connection))
        store.rollback(connection)
        assert store.version(connection) == 22
        assert [tuple(found) for found in connection.execute('SELECT * FROM messages')] == [(1, 'interim')]
    finally:
        connection.close()


def test_one_live_row_per_thread_hash(conn):
    msg.insert_pending(conn, pending())
    with pytest.raises(sqlite3.IntegrityError):
        msg.insert_pending(conn, pending('codex-00000002'))
    assert msg.chat_member_by_thread(conn, THREAD).member_id == CODEX
    assert msg.set_state(conn, CODEX, 'member', STAMP, '5')
    assert msg.chat_member_by_thread(conn, THREAD).state == 'member'
    assert msg.set_state(conn, CODEX, 'left', LATER, CODEX)
    assert msg.chat_member_by_thread(conn, THREAD) is None
    msg.insert_pending(conn, pending('codex-00000002'))  # the thread joins again: a new row, the old one kept
    assert msg.chat_member_by_thread(conn, THREAD).member_id == 'codex-00000002'
    ended = msg.chat_member(conn, CODEX)
    assert (ended.state, ended.admitted_by, ended.ended_at, ended.ended_by, ended.code_hash) == (
        'left', '5', LATER, CODEX, None)
    assert not msg.set_state(conn, CODEX, 'revoked', LATER, '5')  # an ended row never moves again


def test_raw_thread_id_or_code_refused_at_write(conn):
    """Review T2-I1: the store keeps sha256 hex only; a raw thread id or code is refused, its value never echoed."""
    raw_thread, raw_code = '019a2b3c-thread-id', 'KRTWQZ'
    for field, row in (('thread_hash', pending(thread=raw_thread)), ('thread_hash', pending(thread='A' * 64)),
                       ('code_hash', msg.ChatMember(CODEX, 'codex', 'Reviewer', THREAD, 'pending', raw_code, LATER,
                                                    STAMP, None, None, None, None))):
        with pytest.raises(ValueError, match=field) as refused:
            msg.insert_pending(conn, row)
        assert raw_thread not in str(refused.value) and raw_code not in str(refused.value)
    assert count(conn, 'chat_members') == 0
    msg.insert_pending(conn, msg.ChatMember(CODEX, 'codex', 'Reviewer', THREAD, 'pending', None, None, STAMP, None,
                                            None, None, None))  # no code yet: allowed
    assert msg.chat_member(conn, CODEX).code_hash is None


def test_message_ids_never_reused_after_delete(conn):
    msg.insert_message(conn, note())
    second = msg.insert_message(conn, note(body='Again.'))
    conn.execute('DELETE FROM messages WHERE id = ?', (second,))  # rows never go; AUTOINCREMENT holds if one did
    assert msg.insert_message(conn, note(body='Third.')) > second


def test_to_member_xor_to_role_check(conn):
    columns = 'from_member, from_harness, to_member, to_role, kind, body_hash, created_at'
    for to_member, to_role in ((None, None), (CODEX, 'dev')):
        with pytest.raises(ValueError):
            msg.insert_message(conn, note(to_member=to_member, to_role=to_role))
        with pytest.raises(sqlite3.IntegrityError):  # the table's own CHECK, below the code's
            conn.execute(f'INSERT INTO messages ({columns}) VALUES (?, ?, ?, ?, ?, ?, ?)',
                         ('5', 'claude', to_member, to_role, 'note', 'h', STAMP))
    assert count(conn, 'messages') == 0
    assert msg.message(conn, msg.insert_message(conn, note(to_member=None, to_role='dev'))).to_role == 'dev'


def test_mint_codex_id_unique_across_tables(conn, monkeypatch):
    roles.add_member(conn, roles.Member('dev', 'codex-00000001', None, 'codex', None, None, 'One', STAMP, 'owner', None))
    msg.insert_pending(conn, pending('codex-00000002'))
    drawn = iter(['00000001', '00000002', '00000003'])
    monkeypatch.setattr(msg, 'secrets', SimpleNamespace(token_hex=lambda size: next(drawn)))
    assert msg.mint_codex_id(conn) == 'codex-00000003'


def test_unknown_harness_refused(conn):
    with pytest.raises(ValueError):
        msg.insert_pending(conn, pending(harness='gemini'))
    with pytest.raises(ValueError):
        msg.insert_message(conn, note(harness='Codex'))
    assert count(conn, 'chat_members') == count(conn, 'messages') == 0
    for harness in role_identity.HARNESSES:  # S1's names, the only ones written
        msg.insert_message(conn, note(harness=harness, body=harness))
    assert count(conn, 'messages') == len(role_identity.HARNESSES)


def test_merge_repoints_message_members(conn):
    session(conn, 5, SID_A)
    session(conn, 9, SID_B)
    msg.insert_pending(conn, pending())
    msg.set_state(conn, CODEX, 'member', STAMP, '5')
    msg.insert_pending(conn, pending('codex-00000002', thread='b' * 64))
    msg.set_state(conn, 'codex-00000002', 'revoked', STAMP, '5')  # review T2-M3: ended_by repointed too
    sent = msg.insert_message(conn, note(from_member='5', to_member=CODEX))
    got = msg.insert_message(conn, note(from_member=CODEX, to_member='5', harness='codex'))
    to_role = msg.insert_message(conn, note(from_member=CODEX, to_member=None, to_role='dev', harness='codex'))
    msg.collect(conn, [got, to_role], LATER, '5')
    msg.log(conn, STAMP, '5', 'admit', {'member': CODEX})
    store._merge(conn, 5, 9, LATER)
    assert [(found.from_member, found.to_member, found.collected_by) for found in (
        msg.message(conn, number) for number in (sent, got, to_role))] == [
        ('9', CODEX, None), (CODEX, '9', '9'), (CODEX, None, '9')]
    assert [found[0] for found in conn.execute('SELECT member_id FROM msg_log')] == ['9']
    assert msg.chat_member(conn, CODEX).admitted_by == '9'
    assert msg.chat_member(conn, 'codex-00000002').ended_by == '9'


def test_clear_old_bodies_after_msg_body_days(conn):
    old = msg.insert_message(conn, note(body='Old.'))
    msg.collect(conn, [old], _stamp(NOW - timedelta(days=msg.MSG_BODY_DAYS, seconds=1)), CODEX)
    recent = msg.insert_message(conn, note(body='Recent.'))
    msg.collect(conn, [recent], _stamp(NOW - timedelta(days=msg.MSG_BODY_DAYS - 1)), CODEX)
    waiting = msg.insert_message(conn, note(body='Waiting.', created=_stamp(NOW - timedelta(days=100))))
    assert msg.clear_old_bodies(conn, NOW) == 1
    cleared = msg.message(conn, old)
    assert (cleared.body, cleared.body_cleared_at, cleared.body_hash) == (None, _stamp(NOW), 'h' * 64)
    assert cleared.collected_at is not None and cleared.collected_by == CODEX  # row, hash and receipt kept
    assert [msg.message(conn, number).body for number in (recent, waiting)] == ['Recent.', 'Waiting.']
    assert msg.clear_old_bodies(conn, NOW) == 0


def test_log_drops_rows_older_than_msg_log_days(conn):
    msg.log(conn, _stamp(NOW - timedelta(days=msg.MSG_LOG_DAYS, seconds=1)), CODEX, 'join', {})
    msg.log(conn, _stamp(NOW - timedelta(days=msg.MSG_LOG_DAYS - 1)), CODEX, 'admit', {'by': '5'})
    msg.log(conn, _stamp(NOW), None, 'send refused', {'reason': 'cap'})
    assert [tuple(found) for found in conn.execute('SELECT action, detail FROM msg_log ORDER BY at')] == [
        ('admit', '{"by": "5"}'), ('send refused', '{"reason": "cap"}')]


def test_log_future_stamp_never_drops_rows_the_clock_keeps(conn, monkeypatch):
    """Review T2-M4: a stamp past the clock (skew, wrong argument) cuts off from the clock, never from that stamp."""
    monkeypatch.setattr(msg, '_utc_now', lambda: NOW)
    msg.log(conn, _stamp(NOW - timedelta(days=30)), CODEX, 'join', {})
    msg.log(conn, _stamp(NOW + timedelta(days=365)), CODEX, 'leave', {})
    assert [found[0] for found in conn.execute('SELECT action FROM msg_log ORDER BY at')] == ['join', 'leave']


def test_roles_held_by(conn):
    def seat(role, holder=None, reserved=None):
        roles.move_seat(conn, role, None, holder=holder, reserved_for=reserved, fence_hash=None, claim_tip=None,
                        since=STAMP)
    seat('dev', CODEX)
    seat('coordinator', CODEX)
    seat('review', reserved=CODEX)  # reserved, not held
    seat('tests', '5')
    assert msg.roles_held_by(conn, CODEX) == ('coordinator', 'dev')
    assert msg.roles_held_by(conn, '7') == ()


# -- reads behind send, inbox and sent -------------------------------------------------------------------------------

def test_find_duplicate_matches_the_whole_key_within_the_window(conn):
    first = msg.insert_message(conn, note(kind='question'))
    key = ('5', CODEX, None, 'question', None, 'h' * 64)
    assert msg.find_duplicate(conn, *key, STAMP) == first
    msg.collect(conn, [first], LATER, CODEX)
    assert msg.find_duplicate(conn, *key, STAMP) == first  # collected or not
    assert msg.find_duplicate(conn, *key, LATER) is None  # outside the window
    for changed in ((2, 'dev'), (3, 'note'), (4, first), (5, 'x' * 64)):
        other = list(key)
        other[changed[0]] = changed[1]
        assert msg.find_duplicate(conn, *other, STAMP) is None, changed
    reply = msg.insert_message(conn, note(kind='reply', reply_to=first))
    assert msg.find_duplicate(conn, '5', CODEX, None, 'reply', first, 'h' * 64, STAMP) == reply


def test_uncollected_oldest_first_collect_keeps_first_receipt_and_counts(conn):
    to_codex = msg.insert_message(conn, note())
    to_dev = msg.insert_message(conn, note(from_member='7', to_member=None, to_role='dev'))
    msg.insert_message(conn, note(to_member='other'))
    assert [found.id for found in msg.uncollected(conn, [CODEX], ['dev'], 10)] == [to_codex, to_dev]
    assert [found.id for found in msg.uncollected(conn, [CODEX], ['dev'], 1)] == [to_codex]
    assert msg.uncollected(conn, [], [], 10) == []
    assert (msg.count_uncollected(conn, to_member=CODEX), msg.count_uncollected(conn, to_role='dev'),
            msg.count_uncollected(conn, to_member=CODEX, from_member='7'), msg.count_uncollected(conn)) == (1, 1, 0, 3)
    msg.collect(conn, [to_codex], STAMP, CODEX)
    msg.collect(conn, [to_codex], LATER, 'someone')
    assert (msg.message(conn, to_codex).collected_at, msg.message(conn, to_codex).collected_by) == (STAMP, CODEX)
    assert msg.uncollected(conn, [CODEX], [], 10) == [] and msg.message(conn, 999) is None
    assert msg.sent_since(conn, '5', STAMP) == 2 and msg.sent_since(conn, '5', LATER) == 0
    assert [found.id for found in msg.sent_by(conn, '7', False)] == [to_dev]


def test_msg_root_main_tree_only_when_it_holds_the_agreement(tmp_path, monkeypatch):
    main, worktree = tmp_path / 'main', tmp_path / 'worktree'
    answer = SimpleNamespace(db=main / role_identity.PROJECT_DB)
    monkeypatch.setattr(role_identity, 'project_db', lambda cwd, timeout_s=5.0: answer.db)
    assert msg.msg_root(worktree) == worktree  # the main tree holds no agreement
    (main / '.claude' / 'rules').mkdir(parents=True)
    (main / '.claude' / 'rules' / 'sessions.md').write_text('agreement', encoding='utf-8')
    assert msg.msg_root(worktree) == main
    answer.db = None  # git: no repository
    assert msg.msg_root(worktree) == worktree


def test_msg_root_refuses_when_git_fails_in_a_repository(tmp_path, monkeypatch):
    """Controller ruling (review T2 note): git failing or timing out in a repository never falls back to the caller's
    own store (S1's fence refuses alike); the refusal names no path."""
    for detail in ('git rev-parse exit 128', 'git: Command timed out after 5 seconds'):
        def unknown(cwd, timeout_s=5.0, detail=detail):
            raise role_identity.ProjectUnknown(detail)
        monkeypatch.setattr(role_identity, 'project_db', unknown)
        with pytest.raises(Refusal) as refused:
            msg.msg_root(tmp_path / 'worktree')
        assert str(refused.value) == msg.GIT_FAILED == 'cannot tell which store this worktree uses: git failed'


# -- Task 3's reads and the re-issued code -----------------------------------------------------------------------------

def test_set_code_replaces_a_pending_rows_code_only(conn):
    msg.insert_pending(conn, pending())
    assert msg.set_code(conn, CODEX, 'd' * 64, '2026-12-14T11:10:00Z', LATER, 'Helper')
    again = msg.chat_member(conn, CODEX)
    assert (again.code_hash, again.code_expires, again.joined_at, again.label, again.state) == (
        'd' * 64, '2026-12-14T11:10:00Z', LATER, 'Helper', 'pending')
    msg.set_state(conn, CODEX, 'member', LATER, '5')
    assert not msg.set_code(conn, CODEX, 'e' * 64, LATER, LATER, 'Other')  # a member row carries no code again
    assert msg.chat_member(conn, CODEX).code_hash is None
    assert not msg.set_code(conn, 'codex-00000009', 'e' * 64, LATER, LATER, 'Other')


def test_live_members_oldest_first_ended_rows_left_out(conn):
    msg.insert_pending(conn, replace(pending('codex-00000002', 'b' * 64), joined_at=LATER))
    msg.insert_pending(conn, pending())
    msg.insert_pending(conn, pending('codex-00000003', 'c' * 64))
    msg.set_state(conn, 'codex-00000003', 'left', LATER, 'codex-00000003')
    assert [row.member_id for row in msg.live_members(conn)] == [CODEX, 'codex-00000002']


def test_log_times_match_member_action_and_detail_after_a_stamp(conn):
    wrong = {'reason': 'wrong code'}
    msg.log(conn, STAMP, '5', 'admit refused', wrong)
    msg.log(conn, LATER, '5', 'admit refused', wrong)
    msg.log(conn, LATER, '5', 'admit refused', {'reason': 'caller'})
    msg.log(conn, LATER, '6', 'admit refused', wrong)
    assert msg.log_times(conn, '5', 'admit refused', wrong, '2026-12-14T09:00:00Z') == [STAMP, LATER]
    assert msg.log_times(conn, '5', 'admit refused', wrong, STAMP) == [LATER]  # strictly after


def test_last_use_is_the_latest_send_or_collect(conn):
    assert msg.last_use(conn, CODEX) is None
    msg.insert_message(conn, note(from_member=CODEX, to_member='5', harness='codex', created=STAMP))
    assert msg.last_use(conn, CODEX) == STAMP
    received = msg.insert_message(conn, note(created=STAMP))
    msg.collect(conn, [received], LATER, CODEX)
    assert msg.last_use(conn, CODEX) == LATER
