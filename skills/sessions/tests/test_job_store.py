"""The store's jobs at stage 2 (spec 2026-10-15 "Stage 2"): stage, the current job, history, closing, moving."""
import sqlite3

import pytest

import sessions_store as store
from helpers import SID_A, SID_B

STAMP = '2026-10-15T10:00:00Z'
LATER = '2026-10-15T11:00:00Z'


def made(tmp_path):
    conn = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(conn)
    store.create(conn)
    return conn


def row(conn, number):
    return conn.execute('SELECT * FROM jobs WHERE id = ?', (number,)).fetchone()


def history(conn, number):
    return [(h['stage'], h['by'], h['note']) for h in store.history(conn, number)]


def payload(sid, backlog=(), **over):
    return {'sessionId': sid, 'backlog': list(backlog), **over}


def entry(job='Fit the gun'):
    return {'from': 'ships', 'fromId': SID_B, 'job': job, 'text': 'The message.', 'received': STAMP}


def test_a_new_database_is_at_schema_4_with_job_stages_and_history(tmp_path):
    conn = made(tmp_path)
    columns = {c['name'] for c in conn.execute('PRAGMA table_info(jobs)')}
    assert {'stage', 'stage_at', 'current', 'set_aside', 'plan_file', 'plan_task', 'plan_done',
            'plan_total'} <= columns
    assert conn.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'job_history'").fetchone() is not None


def test_a_version_2_database_comes_forward_with_each_job_at_its_stage_and_one_history_row(tmp_path):
    conn = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(conn)
    for statement in store.SCHEMA[:-len(store._JOB_STAGES)]:
        conn.execute(statement)
    conn.execute('PRAGMA user_version = 2')
    owner = store.party(conn, SID_A, 'guns')
    for title, closed_at, how in (('open', None, None), ('finished', STAMP, 'done'), ('withdrawn', STAMP, 'dropped')):
        conn.execute("INSERT INTO jobs (owner, title, text, origin, created_at, closed_at, closed_how) "
                     "VALUES (?, ?, '', 'handover', '2026-10-15T09:00:00Z', ?, ?)", (owner, title, closed_at, how))
    store.upgrade(conn, 2)
    assert [(r['title'], r['stage'], r['stage_at']) for r in conn.execute('SELECT * FROM jobs ORDER BY id')] == [
        ('open', 'intake', '2026-10-15T09:00:00Z'), ('finished', 'done', STAMP), ('withdrawn', 'intake', STAMP)]
    assert [history(conn, number) for number in (1, 2, 3)] == [
        [('intake', 'import', 'stage 2')], [('done', 'import', 'stage 2')], [('intake', 'import', 'stage 2')]]


def test_a_session_has_at_most_one_current_job_and_a_new_one_sets_the_old_aside(tmp_path):
    conn = made(tmp_path)
    owner = store.party(conn, SID_A, 'guns')
    first = store.new_job(conn, owner, 'First', 'spec', STAMP, 'mod', current=True)
    second = store.new_job(conn, owner, 'Second', 'plan', LATER, 'mod', current=True)
    assert (row(conn, first)['current'], row(conn, first)['set_aside']) == (0, LATER)
    assert (row(conn, second)['current'], row(conn, second)['set_aside']) == (1, None)
    assert store.current_job(conn, owner)['id'] == second
    assert store.current_job(conn, owner)['owner_id'] == SID_A
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute('UPDATE jobs SET current = 1 WHERE id = ?', (first,))


def test_closing_the_current_job_brings_back_the_newest_set_aside_one(tmp_path):
    conn = made(tmp_path)
    owner = store.party(conn, SID_A, 'guns')
    oldest = store.new_job(conn, owner, 'Oldest', 'spec', STAMP, 'mod', current=True)
    middle = store.new_job(conn, owner, 'Middle', 'spec', STAMP, 'mod', current=True)  # oldest set aside at STAMP
    newest = store.new_job(conn, owner, 'Newest', 'spec', LATER, 'mod', current=True)  # middle set aside at LATER
    store.close_job(conn, newest, 'done', LATER, 'session')
    assert store.current_job(conn, owner)['id'] == middle
    store.close_job(conn, middle, 'dropped', LATER, 'session')
    assert store.current_job(conn, owner)['id'] == oldest
    store.close_job(conn, oldest, 'done', LATER, 'session')
    assert store.current_job(conn, owner) is None


def test_closing_never_promotes_an_inconsistent_job_or_records_a_start(tmp_path):
    conn = made(tmp_path)
    owner = store.party(conn, SID_A, 'team')
    first, hidden, last = [store.new_job(conn, owner, name, 'spec', at, 'mod', current=True)
                           for name, at in [('first', STAMP), ('hidden', STAMP), ('last', LATER)]]
    conn.execute('UPDATE jobs SET cleared_at = ? WHERE id = ?', (STAMP, hidden))
    old = dict(row(conn, hidden)), history(conn, hidden)
    store.close_job(conn, last, 'done', LATER, 'session')
    assert store.current_job(conn, owner)['id'] == first
    store.make_current(conn, hidden, LATER)
    assert store.current_job(conn, owner)['id'] == first
    store.close_job(conn, first, 'done', LATER, 'session')
    assert store.current_job(conn, owner) is None
    assert (dict(row(conn, hidden)), history(conn, hidden)) == old


def test_a_valid_start_releases_a_hidden_current_without_scheduling_it_for_resume(tmp_path):
    conn = made(tmp_path)
    owner = store.party(conn, SID_A, 'team')
    hidden = store.new_job(conn, owner, 'hidden', 'spec', STAMP, 'mod', current=True)
    conn.execute("UPDATE jobs SET cleared_by = 'coordinator' WHERE id = ?", (hidden,))
    assert store.current_job(conn, owner) is None
    before = dict(row(conn, hidden))
    valid = store.new_job(conn, owner, 'valid', 'spec', LATER, 'mod', current=True)
    assert store.current_job(conn, owner)['id'] == valid
    assert dict(row(conn, hidden)) == {**before, 'current': 0}
    store.close_job(conn, valid, 'done', LATER, 'session')
    assert store.current_job(conn, owner) is None


def test_replacing_next_skips_inconsistent_and_uncleared_rows_entirely(tmp_path):
    conn = made(tmp_path)
    owner = store.party(conn, SID_A, 'team')
    ids = [(None, name) for name in ['visible', 'bad', 'outside', 'drop']]
    (valid, bad, outside, drop), *_ = store.set_next_list(conn, owner, ids, STAMP, 'session')
    conn.execute('UPDATE jobs SET cleared_at = ? WHERE id = ?', (STAMP, bad))
    conn.execute("UPDATE jobs SET origin = 'external' WHERE id = ?", (outside,))
    def snapshot():
        return [(dict(row(conn, i)), history(conn, i)) for i in (bad, outside)]
    before = snapshot()
    assert store.set_next_list(conn, owner, [(valid, '')], LATER, 'session') == ([valid], [], [drop], [])
    assert snapshot() == before
    assert store.set_next_list(conn, owner, [(bad, ''), (outside, ''), (valid, '')], LATER, 'session')[0] == [valid]
    assert snapshot() == before


def test_done_moves_a_job_to_done_while_dropped_and_merged_keep_their_stage(tmp_path):
    conn = made(tmp_path)
    owner = store.party(conn, SID_A, 'guns')
    jobs = [store.new_job(conn, owner, title, 'build', STAMP, 'mod', current=False) for title in 'ABC']
    for number, how in zip(jobs, ('done', 'dropped', 'merged')):
        store.close_job(conn, number, how, LATER, 'session')
    assert [(row(conn, n)['stage'], row(conn, n)['closed_how']) for n in jobs] == [
        ('done', 'done'), ('build', 'dropped'), ('build', 'merged')]
    assert history(conn, jobs[0]) == [('build', 'mod', 'new'), ('done', 'session', 'done')]


def test_a_stage_change_writes_one_history_row_and_no_change_writes_none(tmp_path):
    conn = made(tmp_path)
    number = store.new_job(conn, store.party(conn, SID_A, 'guns'), 'A', 'spec', STAMP, 'mod', current=True)
    assert store.set_stage(conn, number, 'plan', LATER, 'mod', 'writing-plans') is True
    assert store.set_stage(conn, number, 'plan', LATER, 'mod', 'writing-plans') is False
    assert history(conn, number) == [('spec', 'mod', 'new'), ('spec', 'command', 'current'),  # j478 B: started
                                     ('plan', 'mod', 'writing-plans')]
    assert row(conn, number)['stage_at'] == LATER


def test_plan_fields_and_the_title_change_only_as_given(tmp_path):
    conn = made(tmp_path)
    number = store.new_job(conn, store.party(conn, SID_A, 'guns'), 'A', 'build', STAMP, 'mod', current=True)
    store.set_fields(conn, number, plan_file='docs/plan.md', plan_task=3)
    store.set_fields(conn, number, title='B')
    found = row(conn, number)
    assert (found['title'], found['plan_file'], found['plan_task'], found['plan_total']) == ('B', 'docs/plan.md', 3,
                                                                                            None)
    with pytest.raises(ValueError):
        store.set_fields(conn, number, owner=2)


def test_a_handover_is_a_job_at_intake_and_backlog_done_closes_it_at_done(tmp_path):
    conn = made(tmp_path)
    store.write_session(conn, payload(SID_A, [entry()]), STAMP)
    number = conn.execute('SELECT id FROM jobs').fetchone()[0]
    assert (row(conn, number)['stage'], row(conn, number)['current']) == ('intake', 0)
    store.write_session(conn, payload(SID_A), LATER, closed=[number])  # backlog done names it (spec W)
    assert (row(conn, number)['stage'], row(conn, number)['closed_how']) == ('done', 'done')
    assert history(conn, number) == [('intake', 'command', 'new'), ('done', 'command', 'done')]


def test_a_queued_job_the_coordinator_drops_closes_dropped_and_the_set_aside_job_comes_back(tmp_path):
    conn = made(tmp_path)
    store.write_session(conn, payload(SID_A), STAMP)
    owner = store.key_of(conn, SID_A)
    mine = store.new_job(conn, owner, 'Mine', 'build', STAMP, 'mod', current=True)
    item = {'id': 50, 'job': 'Queued', 'text': '', 'queued': STAMP}
    store.write_coordinator(conn, {'holder': SID_B, 'queue': {SID_A: {'name': 'guns', 'items': [item]}}}, STAMP)
    assert (row(conn, 50)['stage'], history(conn, 50)) == ('intake', [('intake', 'command', 'new')])
    store.make_current(conn, 50, LATER)
    store.close_job(conn, 50, 'dropped', LATER, 'command', 'dropped from the queue')  # queue --drop, then its save
    store.write_coordinator(conn, {'holder': SID_B, 'queue': {}}, LATER)
    assert (row(conn, 50)['closed_how'], row(conn, 50)['stage']) == ('dropped', 'intake')
    assert store.current_job(conn, owner)['id'] == mine


def test_a_finished_queued_job_closes_at_done(tmp_path):
    conn = made(tmp_path)
    item = {'id': 7, 'job': 'Q', 'text': '', 'queued': STAMP}
    store.write_coordinator(conn, {'holder': SID_B, 'queue': {SID_A: {'name': 'guns', 'items': [item]}}}, STAMP)
    store.write_session(conn, payload(SID_A, queueDone=[7]), LATER)
    assert (row(conn, 7)['stage'], row(conn, 7)['closed_how']) == ('done', 'done')


def test_a_clear_folds_a_party_row_holding_a_current_job_into_the_sessions_row_without_a_second_current(tmp_path):
    conn = made(tmp_path)
    store.write_session(conn, payload(SID_A), STAMP)
    kept = store.new_job(conn, store.key_of(conn, SID_A), 'Kept', 'build', STAMP, 'mod', current=True)
    other = store.new_job(conn, store.party(conn, SID_B, None), 'Other', 'spec', STAMP, 'mod', current=True)
    store.write_session(conn, payload(SID_B), LATER, previous_id=SID_A)
    owner = store.key_of(conn, SID_B)
    assert store.current_job(conn, owner)['id'] == kept
    assert (row(conn, other)['owner'], row(conn, other)['current'], row(conn, other)['set_aside']) == (owner, 0,
                                                                                                        LATER)


def test_forgetting_a_session_closes_every_open_job_dropped(tmp_path):
    conn = made(tmp_path)
    store.write_session(conn, payload(SID_A), STAMP)
    owner = store.key_of(conn, SID_A)
    jobs = [store.new_job(conn, owner, title, 'spec', STAMP, 'mod', current=True) for title in 'AB']
    store.forget_session(conn, SID_A, LATER)
    assert [row(conn, n)['closed_how'] for n in jobs] == ['dropped', 'dropped']
    assert store.current_job(conn, owner) is None


def test_the_job_list_gives_open_jobs_by_owner_or_the_newest_closed_since_a_time(tmp_path):
    conn = made(tmp_path)
    mine, theirs = store.party(conn, SID_A, 'guns'), store.party(conn, SID_B, 'ships')
    first = store.new_job(conn, mine, 'First', 'spec', STAMP, 'mod', current=True)
    second = store.new_job(conn, theirs, 'Second', 'spec', STAMP, 'mod', current=True)
    done = store.new_job(conn, mine, 'Done', 'spec', STAMP, 'mod', current=False)
    store.close_job(conn, done, 'done', LATER, 'session')
    assert [r['id'] for r in store.job_list(conn, mine, closed=False)] == [first]
    assert {r['id'] for r in store.job_list(conn, None, closed=False)} == {first, second}
    assert [r['id'] for r in store.job_list(conn, None, closed=True, since=STAMP)] == [done]
    assert store.job_list(conn, None, closed=True, since='2026-10-16T00:00:00Z') == []


def test_a_queued_job_listed_under_another_session_leaves_both_current_jobs_whole(tmp_path):
    # Final review M1: the owner change never trips the one-current-job index; the old owner's set-aside job returns.
    conn = made(tmp_path)
    item = {'id': 50, 'job': 'Queued', 'text': '', 'queued': STAMP}
    store.write_coordinator(conn, {'holder': SID_B, 'queue': {SID_A: {'name': 'guns', 'items': [item]}}}, STAMP)
    guns = store.key_of(conn, SID_A)
    mine = store.new_job(conn, guns, 'Mine', 'build', STAMP, 'mod', current=True)
    store.make_current(conn, 50, LATER)  # Mine set aside
    ships = store.party(conn, SID_B, 'ships')
    theirs = store.new_job(conn, ships, 'Theirs', 'spec', STAMP, 'mod', current=True)
    store.write_coordinator(conn, {'holder': SID_B, 'queue': {SID_B: {'name': 'ships', 'items': [item]}}}, LATER,
                            changed=[50])  # the command's own move (spec W)
    assert (row(conn, 50)['owner'], row(conn, 50)['current'], row(conn, 50)['set_aside']) == (ships, 0, None)
    assert store.current_job(conn, ships)['id'] == theirs
    assert store.current_job(conn, guns)['id'] == mine
    assert history(conn, 50)[-1] == ('intake', 'command', 'queued to ships')


def test_a_queued_job_retitled_by_its_command_writes_the_retitle_row(tmp_path):
    # Ledger M-T13-3: the command's own edit of a queued job's title leaves the row `job --title` writes; same title
    # again: no row.
    conn = made(tmp_path)
    item = {'id': 50, 'job': 'Queued', 'text': '', 'queued': STAMP}
    store.write_coordinator(conn, {'holder': SID_B, 'queue': {SID_A: {'name': 'guns', 'items': [item]}}}, STAMP)
    renamed = {'holder': SID_B, 'queue': {SID_A: {'name': 'guns', 'items': [{**item, 'job': 'Queued work'}]}}}
    store.write_coordinator(conn, renamed, LATER, changed=[50])
    assert row(conn, 50)['title'] == 'Queued work'
    assert history(conn, 50)[-1] == ('intake', 'command', 'retitled from "Queued"')
    rows = len(history(conn, 50))
    store.write_coordinator(conn, renamed, LATER, changed=[50])
    assert len(history(conn, 50)) == rows
