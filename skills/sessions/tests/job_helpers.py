"""Scenes and readers the j478 tests share (job queue bloat: tagged, triage, friction, for-owner): one home, so no
j478 test module imports another's. Temp project only: every root is a pytest tmp_path."""
import sqlite3
from datetime import timedelta

import pytest

import sessions
import sessions_store as store
import sessions_tagged as tagged
import sessions_workload
from helpers import NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, me, project, put_file
from sessions_base import UNTOUCHED_DAYS, _stamp

OLD = NOW - timedelta(days=UNTOUCHED_DAYS + 1)  # untouched past the window
NEXT_AT = '2026-10-06T19:00:00Z'  # as test_board_json's


@pytest.fixture
def crewed(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    return tmp_path


def made(root, sid, title, when=OLD, stage='intake'):
    """A job of the session's own, not current, made at `when` (one `new` history row then)."""
    with sessions._writing(project(root)) as conn:
        return store.new_job(conn, store.party(conn, sid, None), title, stage, _stamp(when), 'command', False)


def own_job(root, sid, job_title, stage='build', at=NEXT_AT):
    """An open job of a session already in the database, at `stage`, made at `at`."""
    with sessions._writing(project(root)) as conn:
        return store.new_job(conn, store.key_of(conn, sid), job_title, stage, at, 'command', False)


def tags(root, sid=SID_B, now=NOW, held=(), next_listed=()):
    with sessions._reading(project(root)) as conn:
        return tagged.tagged_jobs(conn, [store.key_of(conn, sid)], now, set(held), set(next_listed))


def history(root, number):
    with sessions._reading(project(root)) as conn:
        return [(row['stage'], row['by'], row['note']) for row in store.history(conn, number)]


def database(root):
    """Every table's rows: a refused command leaves the whole database as it was (a Refusal commits earlier writes)."""
    with sessions._reading(project(root)) as conn:
        names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        return {name: sorted((tuple(row) for row in conn.execute(f'SELECT * FROM "{name}"')), key=repr)
                for name in names}


def snapshot(root):
    """Every row of the project's database, and the files beside it: a reading path changes neither."""
    folder = project(root) / '.claude' / 'session-roles'
    with sqlite3.connect(folder / store.DB_NAME) as conn:
        rows = list(conn.iterdump())
    return rows, sorted(path.name for path in folder.rglob('*') if not path.name.startswith(store.DB_NAME))


def stamped(days=0.0, sid=SID_A, count=1):
    """A triage stamp `days` before NOW, as `triage done` writes it."""
    moment = NOW - timedelta(days=days)
    return {sid: {'date': moment.astimezone().date().isoformat(), 'at': _stamp(moment), 'count': count}}


def setup_project(root, stamps=None, jobs=1):
    """Three running sessions, SID_C the coordinator; guns (SID_A) holds `jobs` open jobs of its own."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, **({'triage': stamps} if stamps is not None else {}))
    put_file(root, SID_A, 'Guns.')
    for number in range(jobs):
        own_job(root, SID_A, f'job {number}')


def due(root, now=NOW, sid=SID_A, pid=100):
    """triage_due for a session, as the board reads it at `now`."""
    env = me(root, sid=sid, pid=pid)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, now, alive, caller=caller)
    coordinator = sessions.project_coordinator(caller.root)
    work = sessions_workload.session_work(caller.root, directory, coordinator, now)[sid]
    return sessions_workload.triage_due(coordinator, sessions_workload._ids_of(directory, sid), work, now)
