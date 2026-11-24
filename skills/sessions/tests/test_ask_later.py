"""j171 D1, D5: `ask --later` (when you can) stored and listed; schema 16's asks.later column and ask_log, filled by
a trigger, backfilled on upgrade. Tmp roots only: never the real sessions database."""
import pytest

import sessions
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, me, project, put_file
from sessions_base import DATABASE
from sessions_files import load_session_files


@pytest.fixture
def crewed(tmp_path):
    crew(tmp_path)  # guns (SID_A, 100), ships (SID_B, 101), terrain (SID_C, 102): terrain holds the role
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    for sid, note in ((SID_A, 'Guns.'), (SID_B, 'Ships.'), (SID_C, 'Terrain.')):
        put_file(tmp_path, sid, note)
    return tmp_path


def say(root, sid, pid, why, **options):
    return sessions.run_ask(root, me(root, sid=sid, pid=pid), NOW, None, why, None, state_of=alive, **options)


def asks_of(root, sid):
    return load_session_files(project(root))[sid].asks


def test_a_later_ask_is_stored_and_listed_when_you_can(crewed, capsys):
    say(crewed, SID_A, 100, 'Rename the sights?', later=True)
    say(crewed, SID_A, 100, 'Which map?')
    found = asks_of(crewed, SID_A)
    assert [(item.why, item.later) for item in found] == [('Rename the sights?', True), ('Which map?', False)]
    capsys.readouterr()
    sessions.run_ask(crewed, me(crewed, sid=SID_A, pid=100), NOW, None, None, None, state_of=alive)
    out = capsys.readouterr().out.splitlines()
    assert out[0].endswith('Rename the sights? (when you can)') and not out[1].endswith('(when you can)')


def test_a_later_run_ask_and_a_coordinators_later_ask_are_stored(crewed):
    sessions.run_ask(crewed, me(crewed, sid=SID_A, pid=100), NOW, 'git push origin main', 'Push?', None,
                     state_of=alive, later=True)
    sessions.run_ask(crewed, me(crewed, sid=SID_C, pid=102), NOW, None, 'Paint it red?', None, state_of=alive,
                     for_session='ships', later=True)
    assert [item.later for item in asks_of(crewed, SID_A)] == [True]
    assert [item.later for item in asks_of(crewed, SID_B)] == [True]


def test_later_alone_is_refused(crewed):
    with pytest.raises(sessions.Refusal, match='--later goes with --why or --run'):
        sessions.run_ask(crewed, me(crewed, sid=SID_A, pid=100), NOW, None, None, None, state_of=alive, later=True)


def _db(tmp_path):
    return tmp_path / 'sessions.db'


def _made(tmp_path):
    conn = store.connect(_db(tmp_path))
    store.begin_write(conn)
    store.create(conn)
    store.commit(conn)
    return conn


def _session(conn, sid):
    conn.execute('INSERT INTO sessions (conversation_id) VALUES (?)', (sid,))
    return conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (sid,)).fetchone()[0]


def test_schema_16_logs_a_new_ask_once_and_a_reinsert_logs_nothing(tmp_path):
    conn = _made(tmp_path)
    assert store.SCHEMA_VERSION == 16
    store.begin_write(conn)
    key = _session(conn, SID_A)
    conn.execute("INSERT INTO asks (session, id, run, why, at) VALUES (?, 1, '', 'Which map?', 't1')", (key,))
    conn.execute('DELETE FROM asks WHERE session = ?', (key,))  # a record rewrite deletes and re-inserts
    conn.execute("INSERT INTO asks (session, id, run, why, at, later) VALUES (?, 1, '', 'Which map?', 't1', 1)",
                 (key,))
    store.commit(conn)
    rows = conn.execute('SELECT session, id, at, run, why FROM ask_log').fetchall()
    assert [tuple(row) for row in rows] == [(key, 1, 't1', '', 'Which map?')]
    assert conn.execute('SELECT later FROM asks').fetchone()[0] == 1


def test_a_schema_15_database_upgrades_with_asks_kept_and_the_log_backfilled(tmp_path):
    conn = _made(tmp_path)
    store.begin_write(conn)
    conn.execute('DROP TRIGGER ask_logged')
    conn.execute('DROP TABLE ask_log')
    conn.execute('ALTER TABLE asks DROP COLUMN later')
    conn.execute('PRAGMA user_version = 15')
    key = _session(conn, SID_A)
    conn.execute("INSERT INTO asks (session, id, run, why, at) VALUES (?, 4, 'git push', 'Push?', 't4')", (key,))
    store.commit(conn)
    store.begin_write(conn)
    store.upgrade(conn, store.version(conn))
    store.commit(conn)
    assert store.version(conn) == 16
    assert [tuple(row) for row in conn.execute('SELECT id, run, why, at, later FROM asks')] == [
        (4, 'git push', 'Push?', 't4', 0)]
    assert [tuple(row) for row in conn.execute('SELECT session, id, at, run, why FROM ask_log')] == [
        (key, 4, 't4', 'git push', 'Push?')]


def test_an_older_script_refuses_schema_16(tmp_path, monkeypatch):
    conn = _made(tmp_path)
    monkeypatch.setattr(store, 'SCHEMA_VERSION', 15)
    with pytest.raises(store.StoreNewer):
        store.version(conn)


def test_the_database_name_is_untouched_by_these_tests():
    assert DATABASE.name == store.DB_NAME
