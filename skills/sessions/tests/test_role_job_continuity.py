"""Offline handover exercise. Real store, fictional records. No production mapping or harness identity."""
from contextlib import closing
from dataclasses import dataclass, replace
import shutil
import sqlite3

import pytest

import sessions_notes_store as notes
import sessions_store as store
from role_service import Change, Refused, Role, Service, require
from test_role_service import Adapter, COVE, Fixture, RIDGE
from test_store import SID_A, SID_B, coordinator, item, made, payload

AT = '2026-10-15T09:00:00Z'


def snapshot(db, *, omit_evidence=False):
    """Compare every stored row, including ask history, earlier grants, notes and sequence numbers."""
    ignored = ('INSERT INTO "trial_log"', 'INSERT INTO "job_facts"') if omit_evidence else ()
    return tuple(line for line in db.iterdump() if not line.startswith(ignored))


def populate(db):
    store.begin_write(db)
    # Two identical display names. Neither the role number nor a matching name identifies its owner row.
    store.write_session(db, payload(SID_B, name='Build', note='Other'), AT)
    store.write_session(db, payload(SID_A, name='Build', note='See the build handoff', askLast=1,
                                    asks=[dict(id=1, why='Choose a layout', at=AT, run='')]), AT)
    owner, other = store.key_of(db, SID_A), store.key_of(db, SID_B)
    assert owner != 1 and other != owner
    parked = store.new_job(db, owner, 'Earlier', 'review', AT, 'session', True)
    current = store.new_job(db, owner, 'Now', 'build', AT, 'session', True)
    outside = store.new_job(db, other, 'Now', 'build', AT, 'session', True)
    notes.add_note(db, owner, 'Check', 'One open question', 'notice', 'notice', AT, job=current)
    store.add_job_fact(db, current, 'committed', 'before', AT)
    store.write_coordinator(db, coordinator(grants={SID_A: {'at': AT}},
                                            queue={SID_B: {'name': 'Build', 'items': [item(4, 'Later')]}}), AT)
    store.commit(db)
    assert store.job(db, parked)['set_aside'] and store.current_job(db, owner)['id'] == current
    assert notes.unread_count(db, [owner]) == 1 and store.unanswered_ask_sessions(db) == [SID_A]
    assert store.read_coordinator(db)['queue'][SID_B]['items'][0]['id'] == 4
    assert store.read_coordinator(db)['grants'] == {SID_A: {'at': AT}}
    return current, parked, outside


@dataclass(eq=False, frozen=True)
class Check:
    """Only the test supplies these exact objects. No permission comes from a message or a stored grant."""
    role: Role
    job: int
    result: str
    event: int


def prepare(db, project=RIDGE):
    # Two extra tables exist only in this test's disposable database.
    db.execute('CREATE TABLE trial_map(project TEXT, role INTEGER, owner INTEGER UNIQUE, original TEXT, '
               'PRIMARY KEY(project, role))')
    db.execute('INSERT INTO trial_map VALUES (?, 1, ?, ?)', (project, store.key_of(db, SID_A), SID_A))
    db.execute('CREATE TABLE trial_log(revision INTEGER, registration INTEGER, generation INTEGER, '
               'harness TEXT, job INTEGER, result TEXT, event INTEGER UNIQUE)')


def switch(f, incoming):
    change = Change(f.state.roles[1], incoming)
    f.state.approvals += (change,)
    f.state.stopped += (change.before,)
    Service(RIDGE, Adapter(f, incoming)).handover(change)
    return f.state.roles[1]


def record(db, f, caller, check, allowed):
    service = Service(RIDGE, Adapter(f, caller))
    with service.writer_scope(check.role):
        require(check in allowed)
        store.begin_write(db)
        try:
            binding = caller.binding
            mapped = db.execute('SELECT owner, original FROM trial_map WHERE project = ? AND role = ?',
                                (service.project, binding.logical_id)).fetchone()
            row = store.job(db, check.job)
            require(mapped is not None and row is not None and row['closed_at'] is None)
            require((row['owner'], row['owner_id']) == tuple(mapped))
            require(db.execute('SELECT 1 FROM trial_log WHERE event = ?', (check.event,)).fetchone() is None)
            store.add_job_fact(db, check.job, 'tested', check.result, AT)
            db.execute('INSERT INTO trial_log VALUES (?, ?, ?, ?, ?, ?, ?)',
                       (check.role.revision, binding.id, binding.generation, binding.harness,
                        check.job, check.result, check.event))
            store.commit(db)
        finally:
            store.rollback(db)


def test_return_keeps_owner_queue_and_actions_and_restores_the_original(tmp_path):
    f = Fixture()
    with closing(made(tmp_path)) as db:
        current, parked, _ = populate(db)
        original = snapshot(db)
        saved = store.backup(db, tmp_path, '2026-10-15')
        prepare(db)
        expected = snapshot(db, omit_evidence=True)
        first = Check(f.state.roles[1], current, 'passed: 3', 17)
        waiting = Check(f.state.roles[1], current, 'failed: 2', 16)
        record(db, f, f.first, first, [first])
        second = Check(switch(f, f.next), parked, 'failed: 1', 18)
        with pytest.raises(Refused):
            record(db, f, f.first, second, [second])
        record(db, f, f.next, second, [second])
        last = Check(switch(f, f.first), current, 'passed: 4', 19)
        # A never-delivered result from the first turn cannot be rejected just as a duplicate.
        for caller, stale in ((f.next, second), (f.first, waiting), (f.next, last)):
            with pytest.raises(Refused):
                record(db, f, caller, stale, [stale])
        record(db, f, f.first, last, [last])
        assert snapshot(db, omit_evidence=True) == expected
        assert [tuple(r) for r in db.execute('SELECT * FROM trial_log ORDER BY revision')] == [
            (1, 1, 1, 'claude', current, 'passed: 3', 17), (2, 2, 1, 'codex', parked, 'failed: 1', 18),
            (3, 1, 1, 'claude', current, 'passed: 4', 19)]
        assert [tuple(r) for r in db.execute('SELECT job, kind, value, at FROM job_facts ORDER BY rowid')] == [
            (current, 'committed', 'before', AT), (current, 'tested', 'passed: 3', AT),
            (parked, 'tested', 'failed: 1', AT), (current, 'tested', 'passed: 4', AT)]
        assert store.job_facts(db) == {
            current: {'committed': {'count': 1, 'last': 'before'}, 'tested': {'result': 'passed', 'counts': '4'}},
            parked: {'tested': {'result': 'failed', 'counts': '1'}}}
    restore = tmp_path / 'restored.db'
    shutil.copyfile(saved, restore)
    with closing(store.connect(restore, read_only=True)) as db:
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert store.version(db) == store.SCHEMA_VERSION and snapshot(db) == original


@pytest.mark.parametrize('case', ['other project', 'other owner', 'no grant', 'copy', 'closed', 'reassigned', 'late'])
def test_rejection_cannot_leave_a_fact_or_consume_a_request(tmp_path, case):
    f = Fixture()
    with closing(made(tmp_path)) as db:
        current, _, outside = populate(db)
        prepare(db, COVE if case == 'other project' else RIDGE)
        role = switch(f, f.next)
        check = Check(role, outside if case == 'other owner' else current, 'passed: 3', 11)
        allowed = [] if case == 'no grant' else [check]
        if case == 'copy':
            check = replace(check)
        if case == 'closed':
            store.begin_write(db)
            store.close_job(db, current, 'done', AT, 'session')
            store.commit(db)
        if case == 'reassigned':
            db.execute('UPDATE trial_map SET original = ?', (SID_B,))
        if case == 'late':
            db.execute("CREATE TRIGGER late BEFORE INSERT ON trial_log BEGIN SELECT RAISE(ABORT, 'audit'); END")
        before = snapshot(db)
        with pytest.raises(sqlite3.IntegrityError if case == 'late' else Refused):
            record(db, f, f.next, check, allowed)
        assert not db.in_transaction and snapshot(db) == before


def test_retry_cannot_duplicate_a_fact_or_prevent_another_check_on_the_same_job(tmp_path):
    f = Fixture()
    with closing(made(tmp_path)) as db:
        current, _, _ = populate(db)
        prepare(db)
        role = switch(f, f.next)
        first = Check(role, current, 'failed: 1', 20)
        next_check = Check(role, current, 'passed: 1', 21)
        allowed = [first, next_check]
        record(db, f, f.next, first, allowed)
        before = snapshot(db)
        with pytest.raises(Refused):
            record(db, f, f.next, first, allowed)
        assert snapshot(db) == before
        record(db, f, f.next, next_check, allowed)
        assert [row[0] for row in db.execute('SELECT event FROM trial_log ORDER BY event')] == [20, 21]
        assert store.job_facts(db)[current]['tested'] == {'result': 'passed', 'counts': '1'}
