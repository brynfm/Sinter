"""j727 D3, D4: a process whose code changed on disk (a rollback) never makes or upgrades a database; an upgrade
leaves one line in the owning install's store-upgrades.jsonl."""
import json
import sqlite3

import pytest

import sessions
import sessions_store as store
import sessions_upgrade_log as upgrade_log
from helpers import SID_A, project, put_file


def db(root):
    return project(root) / '.claude' / 'session-roles' / store.DB_NAME


def older(root):
    """A project database at schema 17, as an older install would leave it."""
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


def test_code_rolled_back_under_the_process_refuses_to_upgrade(tmp_path, monkeypatch):
    older(tmp_path)
    source = tmp_path / 'rolled-back' / 'sessions_store.py'
    source.parent.mkdir()
    source.write_bytes(upgrade_log.STORE_SOURCE.read_bytes().replace(
        f'SCHEMA_VERSION = {store.SCHEMA_VERSION}'.encode(), f'SCHEMA_VERSION = {store.SCHEMA_VERSION - 1}'.encode()))
    assert upgrade_log.disk_schema(source) == store.SCHEMA_VERSION - 1
    monkeypatch.setattr(upgrade_log, 'STORE_SOURCE', source)
    with pytest.raises(store.StoreError, match='changed under this process'):
        with sessions._writing(project(tmp_path)):
            pass
    assert schema(tmp_path) == 17
    assert not list((db(tmp_path).parent / 'backup').glob('pre-v*.db'))


def test_an_upgrade_is_logged_in_the_owning_install(tmp_path, monkeypatch):
    older(tmp_path)
    install = tmp_path / 'install'
    (install / 'sinter').mkdir(parents=True)
    (install / 'sinter' / 'installed.json').write_text('{}', encoding='utf-8')
    monkeypatch.setattr(upgrade_log, 'SKILL_DIR', install / 'skills' / 'sessions')
    with sessions._writing(project(tmp_path)):
        pass
    assert schema(tmp_path) == store.SCHEMA_VERSION
    lines = (install / 'sinter' / upgrade_log.LOG_NAME).read_text(encoding='utf-8').splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert (entry['from'], entry['to']) == (17, store.SCHEMA_VERSION)
    assert entry['store'] == db(tmp_path).resolve().as_posix()
    assert entry['machine'] and entry['at']
    kept = sqlite3.connect(entry['backup'])
    try:
        assert kept.execute('PRAGMA user_version').fetchone()[0] == 17
    finally:
        kept.close()
