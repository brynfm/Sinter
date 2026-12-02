"""Tests for merge's database fold (j219 task 8, spec 2026-11-30 M3): one test per reference-table row, on one
database in a temp folder inside one write transaction, rolled back. The fold runs as apply runs it: inside the
caller's transaction, then the merge recorded and proved (task 7's db_proof)."""
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import sessions_export
import sessions_merge as merge
import sessions_merge_fold as fold
import sessions_merge_proof as proof
import sessions_store as store
from sessions_base import QUEUE_DONE_MAX
from sessions_merge import _counts as planner_counts

STAMP = '2026-11-30T10:00:00Z'
EARLIER = '2026-11-29T09:00:00Z'
DAY = '2026-11-30T08:00:00Z'  # the coordinator's open day
TARGET_ID = 'aaaaaaaa-0000-4000-8000-000000000001'
SOURCE_ID = 'bbbbbbbb-0000-4000-8000-000000000002'
SOURCE_FORMER = 'cccccccc-0000-4000-8000-000000000003'
OTHER_ID = 'dddddddd-0000-4000-8000-000000000004'  # VFX: a session no party
SECOND_ID = 'eeeeeeee-0000-4000-8000-000000000005'  # a second source
TARGET_FORMER = 'ffffffff-0000-4000-8000-000000000006'
NEW = 'effects'


@pytest.fixture
def conn(tmp_path):
    connection = store.connect(tmp_path / 'effects-project' / '.claude' / 'session-roles' / store.DB_NAME)
    store.begin_write(connection)
    store.create(connection)
    yield connection
    store.rollback(connection)
    connection.close()


def session(conn, sid, name, **columns):
    names = ', '.join(['conversation_id', 'name', *columns])
    marks = ', '.join('?' * (2 + len(columns)))
    return conn.execute(f'INSERT INTO sessions ({names}) VALUES ({marks})', (sid, name, *columns.values())).lastrowid


def job(conn, owner, title, origin='request', owner_name=None, origin_from=None, closed=False, current=0,
        next_rank=None, origin_id=None, origin_name=''):
    return conn.execute('INSERT INTO jobs (owner, title, text, origin, origin_from, origin_id, origin_name, owner_name, '
                        'created_at, closed_at, closed_how, stage, current, next_rank) '
                        'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                        (owner, title, f'{title}.', origin, origin_from, origin_id, origin_name, owner_name, STAMP,
                         STAMP if closed else None, 'done' if closed else None, 'done' if closed else 'build',
                         current, next_rank)).lastrowid


def ask(conn, owner, number, why='Which mix?'):
    conn.execute('INSERT INTO asks (session, id, run, why, at) VALUES (?, ?, ?, ?, ?)', (owner, number, '', why, STAMP))


def wait(conn, waiter, on_row, on_id, on_name, job_text='the score'):
    conn.execute('INSERT INTO waits (session, on_session, on_id, on_name, job, then_text, since) '
                 'VALUES (?, ?, ?, ?, ?, ?, ?)', (waiter, on_row, on_id, on_name, job_text, 'mix it', EARLIER))


def status(conn, row, doing='', stuck='', stuck_on=None, stuck_job=None):
    conn.execute('INSERT INTO statuses (session, doing, next, stuck, stuck_on, stuck_job, at) '
                 "VALUES (?, ?, '[]', ?, ?, ?, ?)", (row, doing, stuck, stuck_on, stuck_job, EARLIER))


def record_of(source, name='SFX', ids=(SOURCE_ID, SOURCE_FORMER)):
    """The planner's `sources[*]` entry (sessions_merge._source_record), as apply passes it."""
    return {'ids': list(ids), 'old_id': source, 'name': name, 'registered': name, 'note': 'Sound effects.',
            'wait': None, 'doing': '', 'stuck': '', 'stuck_job': None, 'extra': None, 'ask_map': {}, 'handoff': None}


def parties(conn):
    target = session(conn, TARGET_ID, NEW)
    source = session(conn, SOURCE_ID, 'SFX')
    conn.execute('INSERT INTO former_ids (conversation_id, session, position) VALUES (?, ?, 0)', (SOURCE_FORMER, source))
    return target, source


def run_fold(conn, target, source, record=None, carried=None, parties=None, carry=False):
    """One fold as apply runs it: `parties` every party's row (default the pair), `carry` the planner's wait
    decision for this source (sessions_merge SourcePlan.carry_wait)."""
    record = record if record is not None else record_of(source)
    carried = carried if carried is not None else {}
    lines = fold.fold_source(conn, source, target, STAMP, NEW, TARGET_ID, record, carried,
                             party_ids=parties or {target, source}, carry_wait=carry)
    return lines, record, carried


def recorded(conn, target, sources, before, names=('SFX',)):
    number = store.record_merge(conn, target, NEW, 'plan01', 'backup/pre-merge.db', before, sources, list(names), STAMP)
    return next(item for item in store.merge_records(conn) if item.id == number)


def row(conn, sql, *args):
    return conn.execute(sql, args).fetchone()


# -- jobs ---------------------------------------------------------------------------------------------------------

def test_owners_repointed(conn):
    target, source = parties(conn)
    other = session(conn, OTHER_ID, 'VFX')
    open_job, closed_job = job(conn, source, 'Cut the explosions'), job(conn, source, 'Old cue', closed=True)
    sent = job(conn, other, 'Layer the rain', origin='handover', origin_from=source, origin_id=SOURCE_ID,
               origin_name='SFX')
    run_fold(conn, target, source)
    assert [r['owner'] for r in conn.execute('SELECT owner FROM jobs WHERE id IN (?, ?) ORDER BY id',
                                             (open_job, closed_job))] == [target, target]
    assert row(conn, 'SELECT origin_from FROM jobs WHERE id = ?', sent)['origin_from'] == target
    assert row(conn, 'SELECT 1 FROM sessions WHERE id = ?', source) is None


def test_owner_name_new_on_open_jobs_only(conn):
    target, source = parties(conn)
    named, unnamed = job(conn, source, 'Cut the explosions', owner_name='SFX'), job(conn, source, 'Foley')
    closed = job(conn, source, 'Old cue', owner_name='SFX', closed=True)
    run_fold(conn, target, source)
    names = {r['id']: r['owner_name'] for r in conn.execute('SELECT id, owner_name FROM jobs')}
    assert names == {named: NEW, unnamed: None, closed: 'SFX'}


def test_closed_jobs_text_unchanged(conn):
    target, source = parties(conn)
    closed = job(conn, source, 'Old cue', owner_name='SFX', closed=True, origin='handover', origin_id=OTHER_ID,
                 origin_name='VFX')
    before = dict(row(conn, 'SELECT * FROM jobs WHERE id = ?', closed))
    run_fold(conn, target, source)
    after = dict(row(conn, 'SELECT * FROM jobs WHERE id = ?', closed))
    assert after.pop('owner') == target and before.pop('owner') == source
    assert after == before


def test_history_row_per_open_job(conn):
    target, source = parties(conn)
    first, second = job(conn, source, 'Cut the explosions'), job(conn, source, 'Foley', origin='queued')
    closed = job(conn, source, 'Old cue', closed=True)
    run_fold(conn, target, source)
    rows = [tuple(r) for r in conn.execute('SELECT job, stage, at, by, note FROM job_history ORDER BY job')]
    assert rows == [(first, 'build', STAMP, 'command', 'moved from SFX (merge)'),
                    (second, 'build', STAMP, 'command', 'moved from SFX (merge)')]
    assert closed not in [r[0] for r in rows]


def test_source_current_job_set_aside(conn):
    target, source = parties(conn)
    current = job(conn, source, 'Cut the explosions', current=1)
    lines, _, _ = run_fold(conn, target, source)
    found = row(conn, 'SELECT owner, current, set_aside FROM jobs WHERE id = ?', current)
    assert tuple(found) == (target, 0, STAMP)  # the target had no current job: it still has none (R29)
    assert row(conn, 'SELECT 1 FROM jobs WHERE owner = ? AND current = 1', target) is None
    assert f'SFX: current job j{current} set aside' in lines


def test_handover_between_parties_kept(conn):
    target, source = parties(conn)
    to_source = job(conn, source, 'Layer the rain', origin='handover', origin_from=target, origin_id=TARGET_ID)
    to_target = job(conn, target, 'Mix the trailer', origin='handover', origin_from=source, origin_id=SOURCE_ID)
    lines, _, _ = run_fold(conn, target, source)
    for number in (to_source, to_target):
        found = row(conn, 'SELECT owner, origin_from, origin, closed_at FROM jobs WHERE id = ?', number)
        assert tuple(found) == (target, target, 'handover', None)  # origin_from = owner allowed (R14)
    assert f'j{to_source}: handover from {NEW} to SFX kept' in lines
    assert f'j{to_target}: handover from SFX to {NEW} kept' in lines


def test_queued_jobs_owned_by_target(conn):
    target, source = parties(conn)
    queued = job(conn, source, 'Render the stems', origin='queued', owner_name='SFX')
    run_fold(conn, target, source)
    found = row(conn, 'SELECT owner, owner_name, origin, closed_at FROM jobs WHERE id = ?', queued)
    assert tuple(found) == (target, NEW, 'queued', None)


def test_next_appended_in_order(conn):
    target, source = parties(conn)
    mine = [job(conn, target, title, next_rank=rank) for rank, title in enumerate(('Mix', 'Master'))]
    theirs = [job(conn, source, title, next_rank=rank) for rank, title in enumerate(('Cut', 'Layer', 'Foley'))]
    run_fold(conn, target, source)
    order = [r['id'] for r in conn.execute('SELECT id FROM jobs WHERE owner = ? AND next_rank IS NOT NULL '
                                           'ORDER BY next_rank', (target,))]
    assert order == mine + theirs


# -- waits and stuck lines ----------------------------------------------------------------------------------------

def test_non_party_wait_on_source_repointed(conn):
    target, source = parties(conn)
    other = session(conn, OTHER_ID, 'VFX')
    wait(conn, other, source, SOURCE_FORMER, 'SFX')
    lines, _, _ = run_fold(conn, target, source)
    found = row(conn, 'SELECT on_session, on_id, on_name, job FROM waits WHERE session = ?', other)
    assert tuple(found) == (target, TARGET_ID, NEW, 'the score')
    assert f"VFX's wait on SFX -> {NEW}" in lines


def test_target_wait_on_source_dissolved(conn):
    target, source = parties(conn)
    wait(conn, target, source, SOURCE_ID, 'SFX')
    lines, _, _ = run_fold(conn, target, source)
    assert row(conn, 'SELECT 1 FROM waits WHERE session = ?', target) is None
    assert 'wait on SFX dissolved: its work is yours' in lines


def test_source_wait_on_target_dissolved_not_carried(conn):
    target, source = parties(conn)
    wait(conn, source, target, TARGET_ID, NEW)
    lines, _, _ = run_fold(conn, target, source)
    assert conn.execute('SELECT COUNT(*) FROM waits').fetchone()[0] == 0
    assert f'wait on {NEW} dissolved: its work is yours' in lines


def test_stuck_lines_between_parties_dissolved(conn):
    target, source = parties(conn)
    status(conn, target, doing='Mixing', stuck='Needs the explosions', stuck_on=SOURCE_FORMER)
    status(conn, source, doing='Cutting', stuck='Needs the mix', stuck_on=TARGET_ID, stuck_job=None)
    lines, _, _ = run_fold(conn, target, source)
    found = row(conn, 'SELECT doing, stuck, stuck_on, stuck_job FROM statuses WHERE session = ?', target)
    assert tuple(found) == ('Mixing', '', None, None)
    assert lines.count('wait on SFX dissolved: its work is yours') == 1
    assert lines.count(f'wait on {NEW} dissolved: its work is yours') == 1


def test_source_wait_carried_when_target_has_none(conn):
    target, source = parties(conn)
    other = session(conn, OTHER_ID, 'VFX')
    wait(conn, source, other, OTHER_ID, 'VFX', job_text='the plates')
    lines, record, _ = run_fold(conn, target, source, carry=True)
    found = row(conn, 'SELECT on_session, on_id, on_name, job, then_text, since FROM waits WHERE session = ?', target)
    assert tuple(found) == (other, OTHER_ID, 'VFX', 'the plates', 'mix it', EARLIER)
    assert record['wait'] == {'on': 'VFX', 'onId': OTHER_ID, 'job': 'the plates', 'then': 'mix it', 'since': EARLIER}
    assert "SFX's wait on VFX: carried" in lines


def test_source_wait_stored_when_target_has_one(conn):
    target, source = parties(conn)
    other, second = session(conn, OTHER_ID, 'VFX'), session(conn, SECOND_ID, 'music')
    wait(conn, target, second, SECOND_ID, 'music', job_text='the cue')
    wait(conn, source, other, OTHER_ID, 'VFX', job_text='the plates')
    lines, record, _ = run_fold(conn, target, source)
    found = row(conn, 'SELECT on_session, job FROM waits WHERE session = ?', target)
    assert tuple(found) == (second, 'the cue')  # the target's own wait kept
    assert row(conn, 'SELECT 1 FROM waits WHERE session = ?', source) is None
    assert record['wait'] == {'on': 'VFX', 'onId': OTHER_ID, 'job': 'the plates', 'then': 'mix it', 'since': EARLIER}
    assert "SFX's wait on VFX: stored in the record" in lines


def test_other_sessions_stuck_on_source_to_target(conn):
    target, source = parties(conn)
    other = session(conn, OTHER_ID, 'VFX')
    status(conn, other, doing='Compositing', stuck='Needs the explosions', stuck_on=SOURCE_FORMER)
    lines, _, _ = run_fold(conn, target, source)
    found = row(conn, 'SELECT stuck, stuck_on FROM statuses WHERE session = ?', other)
    assert tuple(found) == ('Needs the explosions', TARGET_ID)
    assert f"VFX's stuck line on SFX -> {NEW}" in lines


# -- statuses -----------------------------------------------------------------------------------------------------

def test_doing_and_stuck_stored(conn):
    target, source = parties(conn)
    status(conn, target, doing='Mixing')
    status(conn, source, doing='Cutting', stuck='Waits for the user')
    lines, record, _ = run_fold(conn, target, source)
    assert tuple(row(conn, 'SELECT doing, stuck FROM statuses WHERE session = ?', target)) == ('Mixing', '')
    assert (record['doing'], record['stuck'], record['stuck_job']) == ('Cutting', 'Waits for the user', None)
    assert 'SFX: doing and stuck lines stored in the record' in lines


def test_stuck_job_carried_when_target_has_no_stuck_line(conn):
    target, source = parties(conn)
    held = job(conn, source, 'Cut the explosions')
    status(conn, target, doing='Mixing')
    status(conn, source, doing='Cutting', stuck='Which cut?', stuck_on='user', stuck_job=held)
    lines, record, _ = run_fold(conn, target, source)
    found = row(conn, 'SELECT doing, stuck, stuck_on, stuck_job FROM statuses WHERE session = ?', target)
    assert tuple(found) == ('Mixing', 'Which cut?', 'user', held)
    assert record['stuck_job'] == held
    assert f'SFX: its stuck hold on j{held} carried' in lines


def test_stuck_job_carried_to_a_target_with_no_status(conn):
    target, source = parties(conn)
    held = job(conn, source, 'Cut the explosions')
    status(conn, source, doing='Cutting', stuck='Which cut?', stuck_on='user', stuck_job=held)
    run_fold(conn, target, source)
    found = row(conn, 'SELECT doing, stuck, stuck_on, stuck_job FROM statuses WHERE session = ?', target)
    assert tuple(found) == ('', 'Which cut?', 'user', held)


def test_stuck_job_stored_when_target_has_a_stuck_line(conn):
    target, source = parties(conn)
    held = job(conn, source, 'Cut the explosions')
    status(conn, target, doing='Mixing', stuck='Which master?', stuck_on='user')
    status(conn, source, doing='Cutting', stuck='Which cut?', stuck_on='user', stuck_job=held)
    lines, record, _ = run_fold(conn, target, source)
    found = row(conn, 'SELECT stuck, stuck_job FROM statuses WHERE session = ?', target)
    assert tuple(found) == ('Which master?', None)
    assert (record['stuck'], record['stuck_job']) == ('Which cut?', held)
    assert f'SFX: its stuck hold on j{held} stored in the record' in lines


# -- asks ---------------------------------------------------------------------------------------------------------

def test_asks_carried_ids_kept(conn):
    target, source = parties(conn)
    ask(conn, target, 1)
    ask(conn, source, 2)
    ask(conn, source, 3)
    lines, record, carried = run_fold(conn, target, source)
    assert [r['id'] for r in conn.execute('SELECT id FROM asks WHERE session = ? ORDER BY id', (target,))] == [1, 2, 3]
    assert record['ask_map'] == {} and carried == {2: 2, 3: 3}
    assert 'SFX: asks 2 carried (2 open), ids kept: 2, 3' in lines


def test_asks_line_counts_the_open_ones(conn):
    """j238 fix 4: an ask with the user's answer recorded is carried but no longer open."""
    target, source = parties(conn)
    for number in (268, 269, 270):
        ask(conn, source, number)
    for number in (268, 270):
        conn.execute('INSERT INTO ask_answers (session, id, text, at, by) VALUES (?, ?, ?, ?, ?)',
                     (source, number, 'Yes.', STAMP, 'coordinator'))
    lines, _, _ = run_fold(conn, target, source)
    assert 'SFX: asks 3 carried (1 open), ids kept: 268, 269, 270' in lines


def test_ask_renumbered_only_on_clash(conn):
    target, source = parties(conn)
    conn.execute('UPDATE sessions SET ask_last = 7 WHERE id = ?', (source,))
    ask(conn, target, 2, why='Which master?')
    ask(conn, source, 2, why='Which cut?')
    ask(conn, source, 3)
    lines, record, carried = run_fold(conn, target, source)
    asks = {r['id']: r['why'] for r in conn.execute('SELECT id, why FROM asks WHERE session = ?', (target,))}
    assert asks == {2: 'Which master?', 3: 'Which mix?', 8: 'Which cut?'}  # past the project's last (d111)
    assert record['ask_map'] == {'2': 8} and carried == {2: 8, 3: 3}
    assert row(conn, 'SELECT ask_last FROM sessions WHERE id = ?', target)['ask_last'] == 8
    assert 'SFX: ask 2 renumbered 8 (the target holds an ask 2)' in lines


def test_ask_last_held_when_nothing_clashes(conn):
    target, source = parties(conn)
    conn.execute('UPDATE sessions SET ask_last = 9 WHERE id = ?', (source,))
    run_fold(conn, target, source)
    assert row(conn, 'SELECT ask_last FROM sessions WHERE id = ?', target)['ask_last'] == 9  # d111: never reused
    assert store.last_ask_id(conn) == 9


def test_ask_answers_carried(conn):
    target, source = parties(conn)
    ask(conn, target, 2)
    ask(conn, source, 2)
    ask(conn, source, 3)
    for number, text in ((2, 'the long cut'), (3, 'the dry mix')):
        conn.execute("INSERT INTO ask_answers (session, id, text, at, by) VALUES (?, ?, ?, ?, 'coordinator')",
                     (source, number, text, STAMP))
    run_fold(conn, target, source)
    answers = {r['id']: r['text'] for r in conn.execute('SELECT id, text FROM ask_answers WHERE session = ?', (target,))}
    assert answers == {4: 'the long cut', 3: 'the dry mix'}
    assert row(conn, 'SELECT 1 FROM ask_answers WHERE session = ?', source) is None


def test_ask_log_repointed(conn):
    target, source = parties(conn)
    ask(conn, target, 2)
    ask(conn, source, 2)
    ask(conn, source, 3)
    run_fold(conn, target, source)
    logged = [tuple(r) for r in conn.execute('SELECT session, id FROM ask_log ORDER BY session, id')]
    assert logged == [(target, 2), (target, 3), (target, 4)]  # the renumbered ask's row follows it: counted once


# -- the rest of the row ------------------------------------------------------------------------------------------

def test_starts_of_the_open_day_and_queue_done(conn):
    target, source = parties(conn)
    conn.execute("INSERT INTO coordinator (only, data) VALUES (1, ?)",
                 (json.dumps({'holder': OTHER_ID, 'day': {'id': DAY, 'closed': None, 'atOnce': 2, 'total': 4}}),))
    for owner, position, day, task in ((target, 0, DAY, 'j1'), (source, 0, EARLIER, 'j7'), (source, 1, DAY, 'j8')):
        conn.execute("INSERT INTO starts (session, position, day, task, at, started_by, grant_stamp) "
                     "VALUES (?, ?, ?, ?, ?, 'grant', ?)", (owner, position, day, task, STAMP, DAY))
    conn.execute("UPDATE sessions SET queue_done = '[3, 5]' WHERE id = ?", (target,))
    conn.execute("UPDATE sessions SET queue_done = '[4, 5, 9]' WHERE id = ?", (source,))
    coordinator = row(conn, 'SELECT data FROM coordinator')['data']
    lines, _, _ = run_fold(conn, target, source)
    starts = [tuple(r) for r in conn.execute('SELECT position, day, task, started_by, grant_stamp FROM starts '
                                             'WHERE session = ? ORDER BY position', (target,))]
    assert starts == [(0, DAY, 'j1', 'grant', DAY), (1, DAY, 'j8', 'adopted', None)]  # as adopt
    assert json.loads(row(conn, 'SELECT queue_done FROM sessions WHERE id = ?', target)['queue_done']) == [3, 4, 5, 9]
    assert row(conn, 'SELECT data FROM coordinator')['data'] == coordinator  # coordinator data: task 9's
    assert 'SFX: 1 start of the open day carried' in lines


def test_no_starts_carried_without_an_open_day(conn):
    target, source = parties(conn)
    conn.execute("INSERT INTO coordinator (only, data) VALUES (1, ?)",
                 (json.dumps({'holder': OTHER_ID, 'day': {'id': DAY, 'closed': STAMP}}),))
    conn.execute("INSERT INTO starts (session, position, day, task, at, started_by) VALUES (?, 0, ?, 'j8', ?, 'go')",
                 (source, DAY, STAMP))
    run_fold(conn, target, source)
    assert conn.execute('SELECT COUNT(*) FROM starts').fetchone()[0] == 0


def test_extra_stored(conn):
    target, source = parties(conn)
    conn.execute('UPDATE sessions SET extra = ? WHERE id = ?', (json.dumps({'pinned': 'mine'}), target))
    conn.execute('UPDATE sessions SET extra = ? WHERE id = ?', (json.dumps({'pinned': 'theirs'}), source))
    _, record, _ = run_fold(conn, target, source)
    assert json.loads(row(conn, 'SELECT extra FROM sessions WHERE id = ?', target)['extra']) == {'pinned': 'mine'}
    assert record['extra'] == {'pinned': 'theirs'}


@pytest.mark.parametrize('target_flag, expected', [(None, 1), (0, 1), (1, 1)])
def test_key_flag_carried_when_target_has_none(conn, target_flag, expected):
    target, source = parties(conn)
    conn.execute('UPDATE sessions SET key_flag = ? WHERE id = ?', (target_flag, target))
    conn.execute('UPDATE sessions SET key_flag = 1 WHERE id = ?', (source,))
    lines, _, _ = run_fold(conn, target, source)
    assert row(conn, 'SELECT key_flag FROM sessions WHERE id = ?', target)['key_flag'] == expected
    assert ('SFX: key flag carried' in lines) is (target_flag != 1)  # the dry run's rule (sessions_merge)


def test_key_flag_off_source_changes_nothing(conn):
    target, source = parties(conn)
    conn.execute('UPDATE sessions SET key_flag = 0 WHERE id = ?', (source,))
    run_fold(conn, target, source)
    assert row(conn, 'SELECT key_flag FROM sessions WHERE id = ?', target)['key_flag'] is None


def test_lead_and_project_history(conn):
    target, source = parties(conn)
    led = conn.execute("INSERT INTO projects (name, lead, start, created_at) VALUES ('Trailer', ?, ?, ?)",
                       (source, STAMP, STAMP)).lastrowid
    other = conn.execute("INSERT INTO projects (name, lead, start, created_at) VALUES ('Teaser', ?, ?, ?)",
                         (target, STAMP, STAMP)).lastrowid
    lines, _, _ = run_fold(conn, target, source)
    assert [r['lead'] for r in conn.execute('SELECT lead FROM projects ORDER BY id')] == [target, target]
    history = [tuple(r) for r in conn.execute('SELECT project, at, by, change FROM project_history')]
    assert history == [(led, STAMP, 'command', 'lead moved from SFX (merge)')]
    assert other not in [item[0] for item in history]
    assert f'project Trailer: lead SFX -> {NEW}' in lines


@pytest.mark.parametrize('target_at, source_at, kept', [(EARLIER, STAMP, 0.4), (STAMP, EARLIER, 0.2)])
def test_usage_newer_kept(conn, target_at, source_at, kept):
    target, source = parties(conn)
    for owner, at, used in ((target, target_at, 0.2), (source, source_at, 0.4)):
        conn.execute('INSERT INTO usage (session, at, five_hour) VALUES (?, ?, ?)', (owner, at, used))
    run_fold(conn, target, source)
    assert [tuple(r) for r in conn.execute('SELECT session, five_hour FROM usage')] == [(target, kept)]


def test_outbox_decisions_and_job_history_text_untouched(conn):
    target, source = parties(conn)
    moved = job(conn, source, 'Cut the explosions')
    store._history(conn, moved, 'build', EARLIER, 'session', 'started by SFX')
    conn.execute("INSERT INTO outbox (to_name, from_session, from_name, text, created_at) VALUES "
                 "('reviewer', ?, 'SFX', 'The stems are ready.', ?)", (SOURCE_ID, STAMP))
    conn.execute("INSERT INTO decisions (at, session, text, where_) VALUES (?, ?, 'Long cut', 'notes/cut.md')",
                 (STAMP, SOURCE_FORMER))
    before = {table: [tuple(r) for r in conn.execute(f'SELECT * FROM {table} ORDER BY rowid')]
              for table in ('outbox', 'decisions', 'job_history')}
    run_fold(conn, target, source)
    for table in ('outbox', 'decisions'):
        assert [tuple(r) for r in conn.execute(f'SELECT * FROM {table} ORDER BY rowid')] == before[table]
    history = [tuple(r) for r in conn.execute('SELECT * FROM job_history ORDER BY rowid')]
    assert history[:len(before['job_history'])] == before['job_history']  # the old rows; the fold adds its own


# -- the whole fold -----------------------------------------------------------------------------------------------

def test_fold_passes_the_proof(conn):
    """A source with everything the table names, folded and recorded as apply does: counts add up, no orphan."""
    target, source = parties(conn)
    other = session(conn, OTHER_ID, 'VFX')
    job(conn, target, 'Mix the trailer', owner_name=NEW, current=1)
    held = job(conn, source, 'Cut the explosions', owner_name='SFX', current=1)
    job(conn, source, 'Render the stems', origin='queued', owner_name='SFX')
    job(conn, source, 'Layer the rain', origin='handover', origin_from=target, owner_name='SFX')
    job(conn, other, 'Grade the plates', origin='handover', origin_from=source, owner_name='VFX')
    job(conn, source, 'Old cue', owner_name='SFX', closed=True)
    ask(conn, target, 1)
    ask(conn, source, 1)
    ask(conn, source, 2)
    wait(conn, other, source, SOURCE_ID, 'SFX')
    wait(conn, source, other, OTHER_ID, 'VFX')
    status(conn, source, doing='Cutting', stuck='Which cut?', stuck_on='user', stuck_job=held)
    conn.execute("INSERT INTO projects (name, lead, start, created_at) VALUES ('Trailer', ?, ?, ?)",
                 (source, STAMP, STAMP))
    before = planner_counts(conn, [target, source])
    _, record, _ = run_fold(conn, target, source, carry=True)
    found = recorded(conn, target, [record], before)
    assert proof.db_proof(conn, found, before) == []
    assert proof.db_proof(conn, found, None) == []


def test_two_sources_fold_one_after_another(conn):
    """SFX waits on music, music on SFX: both folds leave no wait, the record ids resolve, the proof passes."""
    target, source = parties(conn)
    second = session(conn, SECOND_ID, 'music')
    wait(conn, source, second, SECOND_ID, 'music')
    wait(conn, second, source, SOURCE_ID, 'SFX')
    job(conn, source, 'Cut the explosions', origin='handover', origin_from=second, owner_name='SFX')
    job(conn, second, 'Score the trailer', next_rank=0, owner_name='music')
    before = planner_counts(conn, [target, source, second])
    every = {target, source, second}
    _, first_record, _ = run_fold(conn, target, source, parties=every)
    _, second_record, _ = run_fold(conn, target, second, record=record_of(second, 'music', (SECOND_ID,)), parties=every)
    assert conn.execute('SELECT COUNT(*) FROM waits').fetchone()[0] == 0
    found = recorded(conn, target, [first_record, second_record], before, names=('SFX', 'music'))
    assert proof.db_proof(conn, found, before) == []


def test_fold_writes_no_record_and_opens_no_transaction(conn, monkeypatch):
    target, source = parties(conn)
    job(conn, source, 'Cut the explosions')

    def refuse(*args, **kwargs):
        raise AssertionError('fold_source never writes a session record')

    monkeypatch.setattr(store, 'write_session', refuse)
    run_fold(conn, target, source)
    assert conn.in_transaction
    store.rollback(conn)  # the caller's rollback undoes the whole fold: nothing was committed inside it
    store.begin_write(conn)
    assert row(conn, "SELECT 1 FROM sqlite_master WHERE name = 'sessions'") is None  # the schema too: one transaction


@pytest.mark.parametrize('gone, into', [(1, 1), (1, 99), (99, 1)])
def test_fold_refuses_a_bad_pair(conn, gone, into):
    session(conn, TARGET_ID, NEW)
    with pytest.raises(ValueError):
        fold.fold_source(conn, gone, into, STAMP, NEW, TARGET_ID, record_of(gone), {}, party_ids={gone, into},
                         carry_wait=False)


# -- carried ledger findings --------------------------------------------------------------------------------------

def test_forget_of_a_source_id_never_reaches_the_target(conn):
    """T1-M2: `_merge` alone (adopt) points the source's former ids at the target, so forget of one would empty the
    target; the fold drops them first: the record keeps them, forget of any source id is a no-op."""
    target, source = parties(conn)
    store._merge(conn, source, target, STAMP)  # adopt's path, unchanged: the former id now names the target
    assert store._key_of(conn, SOURCE_FORMER, follow_merged=False) == target
    store.rollback(conn)
    store.begin_write(conn)
    store.create(conn)
    target, source = parties(conn)
    open_job = job(conn, target, 'Mix the trailer', owner_name=NEW)
    _, record, _ = run_fold(conn, target, source)
    recorded(conn, target, [record], planner_counts(conn, [target]))
    assert row(conn, 'SELECT 1 FROM former_ids WHERE conversation_id IN (?, ?)', SOURCE_ID, SOURCE_FORMER) is None
    for sid in (SOURCE_FORMER, SOURCE_ID):
        assert store.forget_session(conn, sid, STAMP) == []
    assert row(conn, 'SELECT has_file FROM sessions WHERE id = ?', target)['has_file'] == 1
    assert row(conn, 'SELECT closed_at FROM jobs WHERE id = ?', open_job)['closed_at'] is None
    assert store._key_of(conn, SOURCE_FORMER) == target  # routing still follows the record


def test_target_former_ids_kept(conn):
    target, source = parties(conn)
    conn.execute('INSERT INTO former_ids (conversation_id, session, position) VALUES (?, ?, 0)', (TARGET_FORMER, target))
    run_fold(conn, target, source)
    assert [tuple(r) for r in conn.execute('SELECT conversation_id, session FROM former_ids')] == [(TARGET_FORMER,
                                                                                                   target)]


def test_id_prefix_name_never_stored_or_exported(conn):
    """T1-M5: an unnamed source's shown name is its id's start: stored '' in the record; the export names no id
    start, even where merged_sessions holds one."""
    target = session(conn, TARGET_ID, NEW)
    source = session(conn, SOURCE_ID, None)
    start = SOURCE_ID[:8]
    lines, record, _ = run_fold(conn, target, source, record=record_of(source, name=start, ids=(SOURCE_ID,)))
    assert (record['name'], record['registered']) == ('', '')
    assert lines[0].startswith(f'{start} -> {NEW}: ')  # the fold's own lines name it as the dry run showed it
    recorded(conn, target, [record], {str(target): {}, str(source): {'request': 1}}, names=(start,))
    data = sessions_export.export_data(conn, datetime(2026, 11, 30, 10, tzinfo=timezone.utc), None, None, True)
    assert start not in json.dumps(data['merges']) + json.dumps(data['merged_sessions'])
    assert data['merges'][0]['sources'][0]['name'] is None
    assert data['merges'][0]['names'] == [] and data['merged_sessions'] == []


def test_a_real_name_is_kept_and_exported(conn):
    target, source = parties(conn)
    _, record, _ = run_fold(conn, target, source)
    assert (record['name'], record['registered']) == ('SFX', 'SFX')
    recorded(conn, target, [record], {})
    data = sessions_export.export_data(conn, datetime(2026, 11, 30, 10, tzinfo=timezone.utc), None, None, False)
    assert data['merges'][0]['sources'][0]['name'] == 'SFX' and data['merges'][0]['names'] == ['SFX']
    assert data['merged_sessions'] == [{'name': 'SFX', 'target': NEW, 'merge_id': data['merges'][0]['id']}]


# -- several sources: the planner's decision, fold by fold (task 8 review I1, I2) ---------------------------------

def planned(conn, target, sources, names):
    """sessions_merge._wait_lines on these rows: the dry run's wait lines and the source whose wait it carries."""
    def party(number, waiting=None):
        ids = tuple(found['conversation_id'] for found in conn.execute(
            'SELECT conversation_id FROM sessions WHERE id = ? UNION ALL '
            'SELECT conversation_id FROM former_ids WHERE session = ?', (number, number)))
        return merge._Party(names[number], number, ids, SimpleNamespace(waiting=waiting), None)

    others = {found['id']: found['name'] for found in conn.execute('SELECT id, name FROM sessions')}
    waiting = row(conn, 'SELECT on_id FROM waits WHERE session = ?', target)
    return merge._wait_lines(conn, party(target, waiting), [party(number) for number in sources], NEW, others)


def waits_between_sources(conn, target, first, second, vfx):
    wait(conn, first, second, SECOND_ID, 'music', job_text='the cue')
    wait(conn, second, vfx, OTHER_ID, 'VFX', job_text='the plates')


def target_waits_on_a_source(conn, target, first, second, vfx):
    wait(conn, target, first, SOURCE_ID, 'SFX', job_text='the stems')
    wait(conn, second, vfx, OTHER_ID, 'VFX', job_text='the plates')


def both_wait_outside(conn, target, first, second, vfx):
    wait(conn, first, vfx, OTHER_ID, 'VFX', job_text='the plates')
    wait(conn, second, vfx, OTHER_ID, 'VFX', job_text='the grade')


@pytest.mark.parametrize('case', [waits_between_sources, target_waits_on_a_source, both_wait_outside])
@pytest.mark.parametrize('reverse', [False, True], ids=['row order', 'given order'])
def test_waits_of_several_sources_follow_the_planner(conn, case, reverse):
    """SFX and music folded in turn, either order, each told the planner's decision: every wait line the dry run
    printed, and the end state it names: the one carried wait on the target, every source's wait in its record."""
    target, first = parties(conn)
    second, vfx = session(conn, SECOND_ID, 'music'), session(conn, OTHER_ID, 'VFX')
    case(conn, target, first, second, vfx)
    held = {found['session']: found['job'] for found in conn.execute('SELECT session, job FROM waits')}
    lines_planned, carried_row = planned(conn, target, [first, second], {target: NEW, first: 'SFX', second: 'music'})
    records = {first: record_of(first), second: record_of(second, 'music', (SECOND_ID,))}
    lines: list[str] = []
    for gone in ([second, first] if reverse else [first, second]):
        lines += run_fold(conn, target, gone, record=records[gone], parties={target, first, second},
                          carry=gone == carried_row)[0]
    assert sorted(line for line in lines if 'wait' in line or 'stuck line on' in line) == sorted(lines_planned)
    left = {found['session']: found['job'] for found in conn.execute('SELECT session, job FROM waits')}
    assert left == ({target: held[carried_row]} if carried_row is not None else {})
    assert {gone: (record['wait'] or {}).get('job') for gone, record in records.items()} == {
        first: held.get(first), second: held.get(second)}


def test_source_stuck_hold_on_target_dissolved_not_carried(conn):
    """A stuck hold on the target is dissolved (spec M3), never carried: the target keeps no stuck line."""
    target, source = parties(conn)
    held = job(conn, source, 'Cut the explosions')
    status(conn, source, doing='Cutting', stuck='Needs the mix', stuck_on=TARGET_ID, stuck_job=held)
    lines, record, _ = run_fold(conn, target, source)
    assert row(conn, 'SELECT 1 FROM statuses WHERE session = ?', target) is None
    assert (record['stuck'], record['stuck_job']) == ('Needs the mix', held)
    assert f'wait on {NEW} dissolved: its work is yours' in lines
    assert not any('stuck hold' in line for line in lines)


@pytest.mark.parametrize('reverse', [False, True], ids=['row order', 'given order'])
def test_source_stuck_hold_on_another_source_dissolved_the_next_carried(conn, reverse):
    """SFX holds a job stuck on music, music one on the user: SFX's is dissolved and takes no carry slot, so music's
    is carried, either order. Folded after music, SFX's line names the target: music's ids went with its row."""
    target, first = parties(conn)
    second = session(conn, SECOND_ID, 'music')
    cut, score = job(conn, first, 'Cut the explosions'), job(conn, second, 'Score the trailer')
    status(conn, first, doing='Cutting', stuck='Needs the score', stuck_on=SECOND_ID, stuck_job=cut)
    status(conn, second, doing='Scoring', stuck='Which tempo?', stuck_on='user', stuck_job=score)
    records = {first: record_of(first), second: record_of(second, 'music', (SECOND_ID,))}
    lines: list[str] = []
    for gone in ([second, first] if reverse else [first, second]):
        lines += run_fold(conn, target, gone, record=records[gone], parties={target, first, second})[0]
    found = row(conn, 'SELECT stuck, stuck_on, stuck_job FROM statuses WHERE session = ?', target)
    assert tuple(found) == ('Which tempo?', 'user', score)
    assert f'music: its stuck hold on j{score} carried' in lines
    assert not any(line.startswith('SFX: its stuck hold') for line in lines)
    assert (records[first]['stuck'], records[first]['stuck_job']) == ('Needs the score', cut)
    assert f"wait on {NEW if reverse else 'music'} dissolved: its work is yours" in lines
    assert not any('stuck line on' in line for line in lines)  # a party's line: dissolved, never repointed


# -- the rest of the task 8 review --------------------------------------------------------------------------------

def test_record_ids_gain_every_former_id_the_rows_held(conn):
    """m3: the record names every id before the fold drops the source's former_ids rows, so routing follows it."""
    target, source = parties(conn)
    _, record, _ = run_fold(conn, target, source, record=record_of(source, ids=(SOURCE_ID,)))
    assert record['ids'] == [SOURCE_ID, SOURCE_FORMER]
    recorded(conn, target, [record], {})
    assert store._key_of(conn, SOURCE_FORMER) == target


def test_a_carried_map_shared_by_two_folds_moves_each_answer_once(conn):
    """m6: SFX's ask 2 is renumbered 3; music holds an answer to an ask 2 it dropped. One map shared by both folds
    never re-applies SFX's pair to music's answer."""
    target, first = parties(conn)
    second = session(conn, SECOND_ID, 'music')
    ask(conn, target, 2)
    ask(conn, first, 2)
    for owner, text in ((first, 'the long cut'), (second, 'an old answer')):
        conn.execute("INSERT INTO ask_answers (session, id, text, at, by) VALUES (?, 2, ?, ?, 'coordinator')",
                     (owner, text, STAMP))
    carried: dict[int, int] = {}
    every = {target, first, second}
    run_fold(conn, target, first, carried=carried, parties=every)
    run_fold(conn, target, second, record=record_of(second, 'music', (SECOND_ID,)), carried=carried, parties=every)
    answers = {r['id']: r['text'] for r in conn.execute('SELECT id, text FROM ask_answers WHERE session = ?', (target,))}
    assert answers == {3: 'the long cut'} and carried == {2: 3}


@pytest.mark.parametrize('registered, noted', [('sound', 'sound'), (None, 'an unnamed session')])
def test_history_notes_never_name_an_id_start(conn, registered, noted):
    """m8: an untitled source's history notes name it by its registered name, else as an unnamed session."""
    target = session(conn, TARGET_ID, NEW)
    source = session(conn, SOURCE_ID, registered)
    start = SOURCE_ID[:8]
    moved = job(conn, source, 'Cut the explosions')
    conn.execute("INSERT INTO projects (name, lead, start, created_at) VALUES ('Trailer', ?, ?, ?)",
                 (source, STAMP, STAMP))
    record = {**record_of(source, name=start, ids=(SOURCE_ID,)), 'registered': registered or start}
    lines, _, _ = run_fold(conn, target, source, record=record)
    assert [r['note'] for r in conn.execute('SELECT note FROM job_history WHERE job = ?', (moved,))] == [
        f'moved from {noted} (merge)']
    assert [r['change'] for r in conn.execute('SELECT change FROM project_history')] == [
        f'lead moved from {noted} (merge)']
    assert lines[0].startswith(f'{start} -> {NEW}: ')  # the fold's lines name it as the dry run showed it


def test_ask_log_rows_of_closed_asks_follow_the_source(conn):
    """m1, R19: a source's log rows for asks no longer open move to the target; one whose (target, id) the target's
    log holds stays where it was (UPDATE OR IGNORE)."""
    target, source = parties(conn)
    for owner, number in ((target, 4), (source, 4), (source, 5)):
        conn.execute("INSERT INTO ask_log (session, id, at, run, why) VALUES (?, ?, ?, '', 'Which mix?')",
                     (owner, number, STAMP))
    run_fold(conn, target, source)
    logged = [tuple(r) for r in conn.execute('SELECT session, id FROM ask_log ORDER BY session, id')]
    assert logged == [(target, 4), (target, 5), (source, 4)]


def test_queue_done_keeps_the_newest_past_the_cap(conn):
    """m2: the finished queue ids joined, the newest QUEUE_DONE_MAX kept (as adopt)."""
    target, source = parties(conn)
    conn.execute('UPDATE sessions SET queue_done = ? WHERE id = ?', (json.dumps(list(range(1, 31))), target))
    conn.execute('UPDATE sessions SET queue_done = ? WHERE id = ?', (json.dumps(list(range(31, 81))), source))
    run_fold(conn, target, source)
    done = json.loads(row(conn, 'SELECT queue_done FROM sessions WHERE id = ?', target)['queue_done'])
    assert done == list(range(81 - QUEUE_DONE_MAX, 81))
