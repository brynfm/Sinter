"""j237: sessions.py run from a Sinter working tree never makes or upgrades a database outside the temp folder (2026-12-01
incident: a probe outside pytest upgraded Sinter's real db to a schema the installed copy refused)."""
import sqlite3

import pytest

import sessions
import sessions_files
import sessions_store as store
from helpers import SID_A, project, put_file


def db(root):
    return project(root) / '.claude' / 'session-roles' / store.DB_NAME


def older(root):
    """A project database at schema 17, as the installed copy would leave it."""
    put_file(root, SID_A, 'Effects.')
    with sessions._writing(project(root)) as conn:
        for table in ('merged_sessions', 'merges'):
            conn.execute(f'DROP TABLE IF EXISTS {table}')
        conn.execute('PRAGMA user_version = 17')


def schema(root):
    conn = sqlite3.connect(db(root))
    try:
        return conn.execute('PRAGMA user_version').fetchone()[0]
    finally:
        conn.close()


def outside_temp(monkeypatch, root):
    monkeypatch.setattr(sessions_files.tempfile, 'gettempdir', lambda: str(root / 'elsewhere'))


def test_a_working_tree_refuses_to_upgrade_a_real_database(tmp_path, monkeypatch):
    older(tmp_path)
    outside_temp(monkeypatch, tmp_path)
    with pytest.raises(store.StoreError, match='installed'):
        with sessions._writing(project(tmp_path)):
            pass
    assert schema(tmp_path) == 17
    assert not list((db(tmp_path).parent / 'backup').glob('pre-v*.db'))


def test_a_working_tree_refuses_to_make_a_real_database(tmp_path, monkeypatch):
    db(tmp_path).parent.mkdir(parents=True)
    outside_temp(monkeypatch, tmp_path)
    with pytest.raises(store.StoreError, match='installed'):
        with sessions._writing(project(tmp_path)):
            pass
    assert schema(tmp_path) == 0


def test_the_installed_copy_upgrades_a_real_database(tmp_path, monkeypatch):
    older(tmp_path)
    outside_temp(monkeypatch, tmp_path)
    monkeypatch.setattr(sessions_files, 'WORKING_TREE', False)
    with sessions._writing(project(tmp_path)):
        pass
    assert schema(tmp_path) == store.SCHEMA_VERSION


def test_a_current_real_database_opens_from_a_working_tree(tmp_path, monkeypatch):
    put_file(tmp_path, SID_A, 'Effects.')
    with sessions._writing(project(tmp_path)):
        pass
    outside_temp(monkeypatch, tmp_path)
    with sessions._writing(project(tmp_path)):
        pass
    assert schema(tmp_path) == store.SCHEMA_VERSION


def test_this_test_run_is_a_working_tree():
    assert sessions_files.WORKING_TREE
