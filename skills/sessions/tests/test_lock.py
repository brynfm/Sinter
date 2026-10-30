"""Tests for one write at a time on the sessions database (spec 2026-10-15 J8): BEGIN IMMEDIATE around every
read-modify-write, so no update is lost; a reader never makes a writer fail; the first writes import once."""
import os
import subprocess
import sys
import threading
import time

import sessions_store as store
from helpers import SID_A, SID_B, project, put_json_file, request, sessions

SKILL = os.path.join(os.path.dirname(__file__), '..', 'skill')

COUNTER = r'''
import sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
import sessions, sessions_store as store
for _ in range(50):
    with sessions._writing(Path(sys.argv[2])) as conn:
        store.set_setting(conn, 'counter', (store.get_setting(conn, 'counter') or 0) + 1)
'''

IMPORT = r'''
import sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
import sessions
with sessions._writing(Path(sys.argv[2])):
    pass
'''


def run_both(script, *args):
    processes = [subprocess.Popen([sys.executable, '-c', script, SKILL, *map(str, args)]) for _ in range(2)]
    assert [process.wait(timeout=120) for process in processes] == [0, 0]


def test_two_processes_read_modify_write_without_losing_an_update(tmp_path):
    folder = project(tmp_path)
    run_both(COUNTER, folder)
    with sessions._reading(folder) as conn:
        assert store.get_setting(conn, 'counter') == 100


def test_a_reader_makes_a_writer_wait_not_fail(tmp_path):
    folder = project(tmp_path)
    with sessions._writing(folder):
        pass
    holding = threading.Event()

    def hold_shared_then_let_go():
        reader = store.connect(folder / sessions.DATABASE)  # in its own thread: sqlite3's check_same_thread
        store.begin_read(reader)
        reader.execute('SELECT * FROM settings').fetchall()
        holding.set()
        time.sleep(0.5)
        store.commit(reader)
        reader.close()

    thread = threading.Thread(target=hold_shared_then_let_go)
    thread.start()
    assert holding.wait(5)
    started = time.monotonic()
    with sessions._writing(folder) as conn:
        store.set_setting(conn, 'x', 1)
    assert time.monotonic() - started >= 0.3
    thread.join()


def test_two_first_writes_import_once(tmp_path):
    put_json_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='one')])
    folder = project(tmp_path)
    run_both(IMPORT, folder)
    with sessions._reading(folder) as conn:
        assert conn.execute('SELECT COUNT(*) FROM jobs').fetchone()[0] == 1
