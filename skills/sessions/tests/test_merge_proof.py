"""Tests for merge's proof (j219 task 7, spec 2026-11-30 M10): the count equation and the three orphan kinds, each
seeded and named by its line; a clean merge passes; a record whose target has no row is skipped. One database in a
temp folder, one write transaction, rolled back."""
import pytest

import sessions
import sessions_merge_proof as proof
import sessions_role_work as role_work
import sessions_store as store
from helpers import project, with_spaces
from sessions_agreement import _assemble, render_spaces, Space
from sessions_merge import _counts as planner_counts
from test_merge_apply import apply, FROM, in_role, run
from test_merge_plan import board

STAMP = '2026-11-30T10:00:00Z'
TARGET_ID = 'aaaaaaaa-0000-4000-8000-000000000001'
SOURCE_ID = 'bbbbbbbb-0000-4000-8000-000000000002'
SOURCE_FORMER = 'cccccccc-0000-4000-8000-000000000003'
OTHER_ID = 'dddddddd-0000-4000-8000-000000000004'
STRANGER = 'eeeeeeee-0000-4000-8000-000000000005'  # no session, former id or record holds it
SPARE_ID = 'ffffffff-0000-4000-8000-000000000006'
HEAD = '<!-- /sessions agreement for: Robin -->\n# Working with the other sessions\n'


@pytest.fixture
def root(tmp_path):
    return tmp_path / 'effects-project'


@pytest.fixture
def conn(root):
    connection = store.connect(root / '.claude' / 'session-roles' / store.DB_NAME)
    store.begin_write(connection)
    store.create(connection)
    yield connection
    store.rollback(connection)
    connection.close()


def session(conn, sid, name, has_file=1):
    return conn.execute('INSERT INTO sessions (conversation_id, name, has_file) VALUES (?, ?, ?)',
                        (sid, name, has_file)).lastrowid


def job(conn, owner, title, origin='request', owner_name=None, origin_from=None, closed=False):
    return conn.execute('INSERT INTO jobs (owner, title, text, origin, origin_from, owner_name, created_at, closed_at, '
                        'closed_how) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                        (owner, title, title, origin, origin_from, owner_name, STAMP, STAMP if closed else None,
                         'done' if closed else None)).lastrowid


def ask(conn, owner, number):
    return conn.execute('INSERT INTO asks (session, id, run, why, at) VALUES (?, ?, ?, ?, ?)',
                        (owner, number, '', 'Which mix?', STAMP)).lastrowid


def agreement(root, *spaces, newline='\n'):
    path = root / '.claude' / 'rules' / 'sessions.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_assemble(HEAD, render_spaces(spaces)).replace('\n', newline).encode('utf-8'))


def coordinator_data(**changes):
    """Every part the proof reads, each naming an id that resolves: through sessions, former_ids or the record."""
    data = {'holder': OTHER_ID, 'grants': {TARGET_ID: {'count': 1, 'name': 'effects'}},
            'parks': {SOURCE_FORMER: {'by': 'coordinator', 'since': STAMP, 'reason': 'Waits for the score.'}},
            'plan': [{'id': 'p1', 'sessionId': SOURCE_ID, 'name': 'effects', 'state': 'pending', 'tasks': 'j1'}],
            'triage': {TARGET_ID: {'date': '2026-11-30', 'count': 2}}}
    data.update(changes)
    return data


def record_of(conn, target, source, before, names=('SFX',)):
    sources = [{'ids': [SOURCE_ID, SOURCE_FORMER], 'old_id': source, 'name': 'SFX', 'registered': 'SFX',
                'note': 'Sound effects.', 'wait': None, 'doing': '', 'stuck': '', 'stuck_job': None, 'extra': None,
                'ask_map': {}, 'handoff': None}]
    number = store.record_merge(conn, target, 'effects', 'plan01', 'backup/pre-merge.db', before, sources,
                                list(names), STAMP)
    return next(record for record in store.merge_records(conn) if record.id == number)


def merged(conn, lose=None):
    """SFX folded into effects as the fold does (owner_name NEW on open jobs, asks carried, `_merge`); `lose`: what
    a faulty fold drops on the way."""
    target, source = session(conn, TARGET_ID, 'effects'), session(conn, SOURCE_ID, 'SFX')
    session(conn, OTHER_ID, 'VFX')
    conn.execute('INSERT INTO former_ids (conversation_id, session, position) VALUES (?, ?, 0)', (SOURCE_FORMER, source))
    job(conn, target, 'Mix the trailer', owner_name='effects')
    job(conn, source, 'Cut the explosions', owner_name='SFX')
    handover = job(conn, source, 'Layer the rain', origin='handover', owner_name='SFX', origin_from=target)
    job(conn, source, 'Old cue', owner_name='SFX', closed=True)
    ask(conn, target, 1)
    ask(conn, source, 2)
    store.write_coordinator(conn, coordinator_data(), STAMP)
    before = planner_counts(conn, [target, source])
    conn.execute('UPDATE jobs SET owner_name = ? WHERE owner = ? AND closed_at IS NULL', ('effects', source))
    if lose == 'job':
        conn.execute("UPDATE jobs SET closed_at = ?, closed_how = 'dropped' WHERE id = ?", (STAMP, handover))
    if lose != 'ask':
        conn.execute('UPDATE asks SET session = ? WHERE session = ?', (target, source))
    store._merge(conn, source, target, STAMP, set_aside_all=True)
    return target, source, before, record_of(conn, target, source, before)


def test_clean_record_passes(conn, root):
    agreement(root, Space('Sound', 'Audio work.', sessions=('effects',), former=('SFX',)))
    target, _, before, record = merged(conn)
    assert record.counts == before == {str(target): {'request': 1, 'asks': 1},
                                       str(record.sources[0]['old_id']): {'handover': 1, 'request': 1, 'asks': 1}}
    # SFX's open handover to VFX keeps its sender's name: origin_name is history, no retired-name orphan
    conn.execute('INSERT INTO jobs (owner, title, text, origin, origin_from, origin_id, origin_name, owner_name, '
                 "created_at) VALUES (?, 'Rain bed', 'Rain bed', 'handover', ?, ?, 'SFX', 'VFX', ?)",
                 (store.key_of(conn, OTHER_ID), target, SOURCE_ID, STAMP))
    assert proof.db_proof(conn, record, before) == []  # apply's call: the database's coordinator record read
    assert proof.db_proof(conn, record, before, coordinator_data()) == []
    assert proof.db_proof(conn, record, None) == []  # merge --check's call: Spaces read too
    assert proof.merge_orphan_count(conn) == 0


@pytest.mark.parametrize('lose, line', [
    ('job', 'counts: target {target} holds 0 open handover jobs, the parties held 1'),
    ('ask', 'counts: target {target} holds 1 open asks, the parties held 2'),
])
def test_counts_equation_detects_a_missing_job(conn, lose, line):
    target, _, before, record = merged(conn, lose=lose)
    assert proof.db_proof(conn, record, before) == [line.format(target=target)]
    assert proof.db_proof(conn, record, None) == []  # no before-counts: no equation


def test_counts_equation_detects_an_added_job(conn):
    target, _, before, record = merged(conn)
    job(conn, target, 'Made by the fold')
    job(conn, target, 'Logged by the fold', origin='log')  # an origin no party held: a key only after has
    assert proof.db_proof(conn, record, before) == [
        f'counts: target {target} holds 1 open log jobs, the parties held 0',
        f'counts: target {target} holds 3 open request jobs, the parties held 2']


def _waits(conn, owner, on):
    return conn.execute('INSERT INTO waits (session, on_session, on_id, on_name, job, then_text, since) '
                        'VALUES (?, ?, ?, ?, ?, ?, ?)', (owner, on, SOURCE_ID, 'SFX', 'Mix', 'Test it', STAMP)).lastrowid


def _note(conn, owner, origin_from=None, read_by=None):
    return conn.execute("INSERT INTO notes (owner, origin, origin_from, title, text, reason, created_at, read_at, "
                        "read_by) VALUES (?, 'queued', ?, 'Mix', 'Mix it.', 'label', ?, ?, ?)",
                        (owner, origin_from, STAMP, STAMP if read_by else None, read_by)).lastrowid


def _refused(conn, target, sender):
    return conn.execute("INSERT INTO refused (target, sender, sender_name, title, text, at) "
                        "VALUES (?, ?, 'SFX', 'Mix', 'Mix it.', ?)", (target, sender, STAMP)).lastrowid


SEEDS = {  # each leaves one integer reference to the folded source's old row: (table, column, the row's rowid)
    'jobs.owner': lambda conn, target, source: ('jobs', 'owner', job(conn, source, 'Left behind')),
    'jobs.origin_from': lambda conn, target, source: (  # owned by VFX: the target's counts stay as they were
        'jobs', 'origin_from', job(conn, store.key_of(conn, OTHER_ID), 'From SFX', origin='handover',
                                   origin_from=source)),
    'waits.session': lambda conn, target, source: ('waits', 'session', _waits(conn, source, target)),
    'waits.on_session': lambda conn, target, source: (
        'waits', 'on_session', _waits(conn, store.key_of(conn, OTHER_ID), source)),
    'asks.session': lambda conn, target, source: ('asks', 'session', ask(conn, source, 5)),
    'ask_answers.session': lambda conn, target, source: ('ask_answers', 'session', conn.execute(
        'INSERT INTO ask_answers (session, id, text, at, by) VALUES (?, 5, ?, ?, ?)',
        (source, 'Yes', STAMP, 'coordinator')).lastrowid),
    'projects.lead': lambda conn, target, source: ('projects', 'lead', conn.execute(
        'INSERT INTO projects (name, lead, start, created_at) VALUES (?, ?, ?, ?)',
        ('Trailer', source, '2026-11-30', STAMP)).lastrowid),
    'starts.session': lambda conn, target, source: ('starts', 'session', conn.execute(
        'INSERT INTO starts (session, position, day, task, at, started_by) VALUES (?, 0, ?, ?, ?, ?)',
        (source, '2026-11-30', 'Mix', STAMP, 'go')).lastrowid),
    'former_ids.session': lambda conn, target, source: ('former_ids', 'session', conn.execute(
        'INSERT INTO former_ids (conversation_id, session, position) VALUES (?, ?, 0)', (SPARE_ID, source)).lastrowid),
    'merged_sessions.target': lambda conn, target, source: ('merged_sessions', 'target', conn.execute(
        "INSERT INTO merged_sessions (name, name_key, target, merge_id) VALUES ('Foley', 'foley', ?, 1)",
        (source,)).lastrowid),
    'merges.target': lambda conn, target, source: ('merges', 'target', conn.execute(
        "INSERT INTO merges (target, counts, sources) VALUES (?, '{}', '[]')", (source,)).lastrowid),
    # j478 schema 21: every sessions key the three new tables hold (spec Merges)
    'notes.owner': lambda conn, target, source: ('notes', 'owner', _note(conn, source)),
    'notes.origin_from': lambda conn, target, source: ('notes', 'origin_from', _note(conn, target, origin_from=source)),
    'notes.read_by': lambda conn, target, source: ('notes', 'read_by', _note(conn, target, read_by=source)),
    'job_links.by': lambda conn, target, source: ('job_links', 'by', conn.execute(
        "INSERT INTO job_links (job, other, kind, at, by) VALUES (1, 2, 'folds', ?, ?)", (STAMP, source)).lastrowid),
    'refused.target': lambda conn, target, source: ('refused', 'target', _refused(conn, source, target)),
    'refused.sender': lambda conn, target, source: ('refused', 'sender', _refused(conn, target, source)),
}


@pytest.mark.parametrize('seed', SEEDS)
def test_integer_reference_without_a_session_row_is_named(conn, seed):
    target, source, before, record = merged(conn)
    table, column, row = SEEDS[seed](conn, target, source)
    line = f'{table} row {row}: {column} {source} has no sessions row'
    assert proof.db_proof(conn, record, before) == [line]
    assert proof.db_proof(conn, record, None) == [line]


def test_only_open_rows_and_the_records_own_rows_count(conn):
    target, source, before, record = merged(conn)
    job(conn, source, 'Closed long ago', closed=True)  # history: a closed row is no orphan
    conn.execute("INSERT INTO projects (name, lead, start, created_at, closed_at, closed_how) "
                 "VALUES ('Old trailer', ?, '2026-11-01', ?, ?, 'done')", (source, STAMP, STAMP))
    job(conn, 999, 'Owned by a row no merge names')  # not this merge's orphan (spec R5: merge records only)
    assert proof.db_proof(conn, record, before) == []


def plan_item(sid, name, number='p2'):
    return {'id': number, 'sessionId': sid, 'name': name, 'state': 'granted', 'tasks': 'j2'}


@pytest.mark.parametrize('name, lines', [
    ('effects', ['coordinator plan p2: sessionId {sid} resolves to no session']),
    ('sfx', ['coordinator plan p2: sessionId {sid} resolves to no session',
             'coordinator plan p2: name sfx is a retired name, merged into effects']),
])
def test_a_partys_plan_item_resolving_to_no_session_is_named(conn, name, lines):
    # Only an entry naming one of the record's parties counts (task 7 I1 ruling): a plan item by NEW or a retired name
    _, _, before, record = merged(conn)
    data = coordinator_data(plan=[*coordinator_data()['plan'], plan_item(STRANGER, name)])
    expected = [line.format(sid=STRANGER) for line in lines]
    assert proof.db_proof(conn, record, before, data) == expected
    store.write_coordinator(conn, data, STAMP)
    assert proof.db_proof(conn, record, None) == expected
    assert proof.merge_orphan_count(conn) == len(expected)


@pytest.mark.parametrize('sid, name', [
    (STRANGER, 'Foley'),  # a running session with no row yet (a grant keys Claude Code's id)
    (SPARE_ID, 'VFX'),  # VFX's entry under an id it has not written under
])
def test_an_unrelated_sessions_entries_give_no_line(conn, sid, name):
    # No merge made them, and a park stands until lifted: a line would block every merge and show on the board
    _, _, before, record = merged(conn)
    base = coordinator_data()
    data = coordinator_data(grants={**base['grants'], sid: {'count': 1, 'name': name}},
                            parks={**base['parks'], sid: {'by': 'self', 'since': STAMP, 'reason': 'Away.'}},
                            triage={**base['triage'], sid: {'date': '2026-11-30', 'count': 1}},
                            plan=[*base['plan'], plan_item(sid, name)])
    assert proof.db_proof(conn, record, before, data) == []
    assert proof.db_proof(conn, record, before, coordinator_data(holder=sid)) == []
    store.write_coordinator(conn, data, STAMP)
    assert proof.db_proof(conn, record, None) == []
    assert proof.merge_orphan_count(conn) == 0


@pytest.mark.parametrize('kind', ['job', 'plan', 'space'])
def test_retired_name_with_no_live_session_is_named(conn, root, kind):
    target, _, before, record = merged(conn)
    agreement(root, Space('Sound', 'Audio work.', sessions=('effects', 'SFX') if kind == 'space' else ('effects',)))
    data = coordinator_data()
    if kind == 'job':
        row = job(conn, target, 'Stray', owner_name='sfx')
        line = f'jobs row {row}: owner_name sfx is a retired name, merged into effects'
    elif kind == 'plan':
        data['plan'].append({'id': 'p3', 'sessionId': TARGET_ID, 'name': 'SFX', 'state': 'done', 'tasks': 'j1'})
        line = 'coordinator plan p3: name SFX is a retired name, merged into effects'
    else:
        line = 'Spaces Sound: sessions entry SFX is a retired name, merged into effects'
    assert proof.db_proof(conn, record, None, data) == [line]
    job(conn, target, 'Done long ago', owner_name='SFX', closed=True)  # history: a closed job keeps its name
    session(conn, SPARE_ID, 'SFX', has_file=0)  # a party row is no live session
    assert proof.db_proof(conn, record, None, data) == [line]
    conn.execute('UPDATE sessions SET has_file = 1 WHERE conversation_id = ?', (SPARE_ID,))
    assert proof.db_proof(conn, record, None, data) == []  # a live session goes by the name now: it is its


def test_spaces_wait_for_the_files_on_apply(conn, root):
    # Apply proves inside its transaction; the agreement is written after commit (spec M5): its Spaces still list
    # the sources then, so only the committed path (`before` None) reads them.
    agreement(root, Space('Sound', 'Audio work.', sessions=('effects', 'SFX')))
    _, _, before, record = merged(conn)
    assert proof.db_proof(conn, record, before) == []
    assert proof.db_proof(conn, record, None) == [
        'Spaces Sound: sessions entry SFX is a retired name, merged into effects']


def test_spaces_of_a_crlf_agreement(conn, root):
    agreement(root, Space('Sound', 'Audio work.', sessions=('effects', 'SFX')), newline='\r\n')
    assert b'\r\n' in (root / '.claude' / 'rules' / 'sessions.md').read_bytes()
    _, _, _, record = merged(conn)
    assert proof.db_proof(conn, record, None) == [
        'Spaces Sound: sessions entry SFX is a retired name, merged into effects']


def test_a_live_session_known_by_its_title_holds_the_name(conn, root):
    # The database holds a later session's row with no name; the directory knows its title: its holders pass it
    agreement(root, Space('Sound', 'Audio work.', sessions=('effects', 'SFX')))
    _, _, _, record = merged(conn)
    session(conn, SPARE_ID, None)
    assert proof.db_proof(conn, record, None) == [
        'Spaces Sound: sessions entry SFX is a retired name, merged into effects']
    assert proof.merge_orphan_count(conn) == 1
    assert proof.db_proof(conn, record, None, live={' sfx '}) == []
    assert proof.merge_orphan_count(conn, live={'SFX'}) == 0


def test_a_leftover_source_row_is_no_live_session(conn, root):
    # A faulty fold leaves SFX's row (has_file 1, named SFX): a merged conversation never holds a retired name
    agreement(root, Space('Sound', 'Audio work.', sessions=('effects', 'SFX')))
    target, _, _, record = merged(conn)
    session(conn, SOURCE_ID, 'SFX')
    row = job(conn, target, 'Stray', owner_name='SFX')
    assert proof.db_proof(conn, record, None) == [
        f'jobs row {row}: owner_name SFX is a retired name, merged into effects',
        'Spaces Sound: sessions entry SFX is a retired name, merged into effects']


def test_record_without_target_skipped(conn):
    target, source, before, record = merged(conn)
    job(conn, source, 'Left behind')  # this record's one orphan
    lost = session(conn, SPARE_ID, 'Foley')
    gone_source = session(conn, STRANGER, 'Ambience')
    other = store.record_merge(conn, lost, 'Foley', 'plan02', 'backup/pre-merge-2.db', {}, [
        {'ids': [STRANGER], 'old_id': gone_source}], [], STAMP)
    job(conn, gone_source, 'Left behind too')
    conn.execute('DELETE FROM sessions WHERE id IN (?, ?)', (lost, gone_source))
    skipped = next(found for found in store.merge_records(conn) if found.id == other)
    assert proof.db_proof(conn, skipped, None)  # it has orphans when proved by hand
    assert proof.merge_orphan_count(conn) == 1  # but the count skips a record whose target has no row


def test_count_names_a_shared_line_once(conn):
    target, source, before, record = merged(conn)
    store.record_merge(conn, target, 'effects', 'plan02', 'backup/pre-merge-2.db', {}, [
        {'ids': [SPARE_ID], 'old_id': 999}], [], STAMP)
    store.write_coordinator(conn, coordinator_data(plan=[plan_item(STRANGER, 'effects')]), STAMP)
    assert proof.merge_orphan_count(conn) == 1  # one plan item for NEW, a party of both records, seen from both


def test_count_reads_the_agreement_and_the_records_once(conn, root, monkeypatch):
    # The board counts on every render: one read each, never one per record
    agreement(root, Space('Sound', 'Audio work.', sessions=('effects',)))
    target, _, _, _ = merged(conn)
    for number in (2, 3):
        store.record_merge(conn, target, 'effects', f'plan0{number}', f'backup/pre-merge-{number}.db', {}, [
            {'ids': [f'ffffffff-0000-4000-8000-00000000001{number}'], 'old_id': 990 + number}], [], STAMP)
    reads = {'records': 0, 'spaces': 0}

    def counted(function, what):
        def wrapper(*args, **kwargs):
            reads[what] += 1
            return function(*args, **kwargs)
        return wrapper
    monkeypatch.setattr(store, 'merge_records', counted(store.merge_records, 'records'))
    monkeypatch.setattr(proof, 'project_spaces', counted(proof.project_spaces, 'spaces'))
    assert proof.merge_orphan_count(conn) == 0
    assert reads == {'records': 1, 'spaces': 1}


def test_merge_helpers_take_no_name_another_part_holds():
    """T3-m1, T7-m7: sessions.<name> answers with the first part holding the name (sessions._PARTS order), so a merge
    helper named as another part's would take its place there (sessions._orphans was the worktrees one)."""
    import sessions
    import sessions_worktrees
    for name in ('_orphans', '_read', '_merged_target'):
        holders = [part.__name__ for part in sessions._PARTS if name in vars(part)]
        assert len(holders) == 1, (name, holders)
    assert sessions._orphans is sessions_worktrees._orphans


def test_a_merged_name_that_is_a_roles_too_is_not_left_over(tmp_path, monkeypatch, capsys):
    """The role's entry in Spaces, its rule line and its shelf's jobs are no leftovers: reported, a person would clear
    them, and a shelf job would roll the merge back."""
    folder = board(tmp_path, monkeypatch)
    with_spaces(tmp_path, Space('Game', 'the play.', ('effects',)), Space('Audio', 'sound.', ('SFX', 'VFX')),
                Space('Street', 'steps.', ('foley',)))
    (folder / 'CLAUDE.md').write_bytes(b'- Mixing -> SFX\n')
    with sessions._writing(folder) as conn:
        in_role(conn, 'sfx')
        in_role(conn, 'foley')
        job(conn, role_work.make_shelf(conn, 'sfx'), 'Role work', owner_name='sfx')
    code, shown = run(tmp_path, capsys, *FROM)
    assert code == 0 and [line for line in shown if "it is a role's name" in line] == [
        "  SFX stays, it is a role's name: CLAUDE.md:1, space Audio, not a former name of space Game"], shown
    code, shown = run(tmp_path, capsys, *FROM, '--name', 'foley')  # a role's name no party has: its entry stays too
    assert code == 0 and {"  foley stays, it is a role's name: space Street",
                          '     - sessions: foley'} <= set(shown), shown  # the diff's unchanged line
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 0, lines
    code, lines = run(tmp_path, capsys, '--check')
    assert code == 0 and lines[-1] == 'check: clean', lines
    assert not any('mention' in line or 'SFX:' in line and 'plain-word' in line for line in lines), lines
    with sessions._reading(project(tmp_path)) as conn:
        assert proof.merge_orphan_count(conn) == 0
