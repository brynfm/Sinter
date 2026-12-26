"""Schema 21's store (j478 task 2, spec P1, S, "Unlabelled messages", Schema): notes, job_links and refused rows; the
20 -> 21 upgrade keeps every job and history row. One database in a temp folder per test."""
import ast
import re
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

import sessions
import sessions_merge_proof
import sessions_relayed as relay
import sessions_store as store
import sessions_notes_store as notes
from helpers import SID_A, SID_B, SID_C, project, put_file
from sessions_base import LINE_MAX, TEXT_MAX, _cut_text, _trim_job
from sessions_ask_items import Ask

STAMP = '2026-12-12T10:00:00Z'
LATER = '2026-12-12T11:00:00Z'
NEW_TABLES = ('notes', 'job_links', 'refused')


@pytest.fixture
def conn(tmp_path):
    connection = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(connection)
    store.create(connection)
    yield connection
    store.rollback(connection)
    connection.close()


def row_of(conn, sid, name):
    return store.party(conn, sid, name)


def job(conn, owner, title, closed=False):
    number = store.new_job(conn, owner, title, 'intake', STAMP, 'command', False, text=f'{title}, whole.')
    if closed:
        conn.execute("UPDATE jobs SET closed_at = ?, closed_how = 'done' WHERE id = ?", (STAMP, number))
    return number


def note(conn, owner, title='Heads up', **options):
    return notes.add_note(conn, owner, title, f'{title}: the text.', 'label', 'queued', STAMP, **options)


def schema_of(conn):
    return {found['name']: found['sql'] for found in conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE tbl_name IN ('notes', 'job_links', 'refused')")}


# -- schema 21 -------------------------------------------------------------------------------------------------------

def test_upgrade_20_to_21_keeps_every_job_and_history_row(tmp_path):
    put_file(tmp_path, SID_A, 'Guns.')
    database = project(tmp_path) / '.claude' / 'session-roles' / store.DB_NAME
    with sessions._writing(project(tmp_path)) as conn:
        owner = store.key_of(conn, SID_A)
        for title in ('Fit the gun', 'Paint the hull', 'Load the crates'):
            job(conn, owner, title, closed=title == 'Paint the hull')
        for table in NEW_TABLES:
            conn.execute(f'DROP TABLE IF EXISTS {table}')
        conn.execute('PRAGMA user_version = 20')
        jobs = [tuple(found) for found in conn.execute('SELECT * FROM jobs ORDER BY id')]
        history = [tuple(found) for found in conn.execute('SELECT rowid, * FROM job_history ORDER BY rowid')]
    old = sqlite3.connect(database)
    try:
        assert old.execute("SELECT COUNT(*) FROM sqlite_master WHERE name IN ('notes', 'job_links', 'refused')"
                           ).fetchone()[0] == 0
    finally:
        old.close()
    with sessions._writing(project(tmp_path)) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
        assert [tuple(found) for found in conn.execute('SELECT * FROM jobs ORDER BY id')] == jobs
        assert [tuple(found) for found in conn.execute('SELECT rowid, * FROM job_history ORDER BY rowid')] == history
        upgraded = schema_of(conn)
    assert len(jobs) == 3 and len(history) >= 3
    fresh = store.connect(tmp_path / 'fresh' / store.DB_NAME)
    try:
        store.begin_write(fresh)
        store.create(fresh)
        store.commit(fresh)
        assert schema_of(fresh) == upgraded  # one source for create and upgrade
    finally:
        fresh.close()
    assert set(NEW_TABLES) <= set(upgraded)


def test_upgrade_refuses_a_notes_table_of_another_shape(tmp_path):
    # Review F6: an interim build's `notes` at version 20 is refused before user_version moves; nothing else changes
    database = project(tmp_path) / '.claude' / 'session-roles' / store.DB_NAME
    with sessions._writing(project(tmp_path)) as conn:
        job(conn, row_of(conn, SID_A, 'guns'), 'Fit the gun')
        for table in NEW_TABLES:
            conn.execute(f'DROP TABLE {table}')
        conn.execute('CREATE TABLE notes (id INTEGER PRIMARY KEY, owner INTEGER, job INTEGER, body TEXT)')  # its indexes'
        conn.execute("INSERT INTO notes (owner, body) VALUES (1, 'interim')")  # columns there: only the shape check
        conn.execute('PRAGMA user_version = 20')

    def snapshot():
        old = sqlite3.connect(database)
        try:
            return (old.execute('PRAGMA user_version').fetchone()[0],
                    sorted(old.execute("SELECT type, name, COALESCE(sql, '') FROM sqlite_master")),
                    [tuple(found) for found in old.execute('SELECT * FROM notes')],
                    [tuple(found) for found in old.execute('SELECT * FROM jobs')])
        finally:
            old.close()
    before = snapshot()
    with pytest.raises(store.StoreError, match='notes') as refused:
        with sessions._writing(project(tmp_path)):
            pass
    assert snapshot() == before and before[0] == 20 and before[2] == [(1, 1, None, 'interim')]
    # fix-A A4: the message's way out (rename the table aside) lets the upgrade run and keeps the interim rows
    way_out = re.search(r'ALTER TABLE notes RENAME TO notes_interim', str(refused.value))
    assert way_out
    old = sqlite3.connect(database)
    try:
        old.execute(way_out.group(0))
        old.commit()
    finally:
        old.close()
    with sessions._writing(project(tmp_path)) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
        assert [tuple(found) for found in conn.execute('SELECT * FROM notes_interim')] == [(1, 1, None, 'interim')]


@pytest.mark.parametrize('version', [20, store.SCHEMA_VERSION], ids=['upgrade', 'fresh'])
def test_pending_answer_and_relay_history_survive_queue_writes(tmp_path, version):
    root = project(tmp_path)
    with sessions._writing(root) as conn:
        if version == 20:
            for table in NEW_TABLES:
                conn.execute(f'DROP TABLE {table}')
            conn.execute('PRAGMA user_version = 20')
        assert store.version(conn) == version
        owner = row_of(conn, SID_A, 'art')
        row_of(conn, SID_C, 'lead')
        blocked = job(conn, owner, 'Cover')
        pending = dict(id=7, run='', why='Which colour?', detail='Blue or green', at=STAMP, blocks=blocked)
        earlier = dict(id=6, run='', why='Which font?', at=STAMP)
        store.write_session(conn, dict(sessionId=SID_A, name='art', askLast=7, asks=[earlier, pending]), STAMP)
        assert relay.record_relayed(conn, SID_A, Ask(**earlier), 'Serif', STAMP, SID_C) == ('', False)
        store.drop_asks(conn, SID_A, [6])
        store.drop_answer(conn, SID_A, 6)  # already read, only the log should survive
        assert relay.record_relayed(conn, SID_A, Ask(**pending), 'Blue', LATER, SID_C) == ('', False)

    def check(conn):
        assert store.version(conn) == store.SCHEMA_VERSION
        [record] = store.read_sessions(conn)
        assert record['sessionId'] == SID_A and record['askLast'] == 7
        assert record['asks'] == [dict(pending, answer='Blue', answeredAt=LATER, by=SID_C)]
        [answer] = conn.execute('SELECT session, id, text, at, by FROM ask_answers')
        assert tuple(answer) == (owner, 7, 'Blue', LATER, SID_C)
        log = relay.relay_log(conn, datetime(2026, 12, 12, 12, tzinfo=timezone.utc))
        assert [(r.session_id, r.ask_id, r.question, r.words, r.recorder, r.at) for r in log] == [
            (SID_A, 6, earlier['why'], 'Serif', 'lead', STAMP), (SID_A, 7, pending['why'], 'Blue', 'lead', LATER)]

    with sessions._writing(root) as conn:
        check(conn)
        sender = row_of(conn, SID_B, 'layout')
        queued = store.queue_work(conn, SID_A, 'art', sender, SID_B, 'layout', 'Map', 'Draw map.', LATER)
        number = note(conn, owner, 'Reference', job=queued)
        notes.add_link(conn, queued, job(conn, owner, 'Atlas'), 'possible_repeat', LATER, sender)
        notes.add_refused(conn, owner, sender, 'layout', 'Index', 'Review index.', LATER)
    with sessions._writing(root) as conn:
        assert [n['id'] for n in notes.notes_on_job(conn, queued)] == [number]
        check(conn)


@pytest.mark.parametrize('module', ['sessions_notes_store', 'sessions_coordinator_store', 'sessions_external_store',
                                    'sessions_opened_store'])
def test_a_store_module_loads_before_sessions_store(module):
    # No import cycle at load (ledger M-T1-2): sessions_store reaches each lazily. A fresh process: no real store
    skill = Path(store.__file__).parent
    ran = subprocess.run([sys.executable, '-c', f'import {module}, sessions_store; '
                          'print(sessions_store.SCHEMA_VERSION, sessions_store.write_coordinator.__module__)'],
                         cwd=skill, capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.split() == [str(store.SCHEMA_VERSION), 'sessions_coordinator_store']


def test_lazy_reexports_match_the_typed_imports():
    # M-T1-2: sessions_store's runtime map and its TYPE_CHECKING imports (mypy's view) name the same names
    tree = ast.parse(Path(store.__file__).read_text(encoding='utf-8'))
    typed = {(alias.name, node.module) for block in tree.body if isinstance(block, ast.If)
             and isinstance(block.test, ast.Name) and block.test.id == 'TYPE_CHECKING'
             for node in block.body if isinstance(node, ast.ImportFrom) for alias in node.names}
    assert typed == set(store._REEXPORTS.items()) and len(typed) == 19
    assert all(getattr(store, name).__module__ == module for name, module in typed)
    with pytest.raises(AttributeError):
        store.no_such_name


def test_the_lazy_getattr_is_hidden_from_mypy():
    # Fix-A re-review A1: a module __getattr__ mypy can see makes every `store.<typo>` type-check; only the
    # runtime branch (else of TYPE_CHECKING) may define it
    tree = ast.parse(Path(store.__file__).read_text(encoding='utf-8'))
    top = [node.name for node in tree.body if isinstance(node, ast.FunctionDef)]
    hidden = [node.name for block in tree.body if isinstance(block, ast.If) and isinstance(block.test, ast.Name)
              and block.test.id == 'TYPE_CHECKING' for node in block.orelse if isinstance(node, ast.FunctionDef)]
    assert '__getattr__' not in top and hidden == ['__getattr__']


# -- notes -----------------------------------------------------------------------------------------------------------

def test_add_note_cuts_title_and_text_as_jobs(conn, capsys):
    owner = row_of(conn, SID_A, 'guns')
    title = 'Fit the gun ' + 'x' * LINE_MAX
    text = 'y' * TEXT_MAX
    number = notes.add_note(conn, owner, title, text, 'label', 'queued', STAMP)
    assert capsys.readouterr().out == ''  # the store says nothing (spec R)
    trimmed, whole = _trim_job(title, text)  # the queue's own cut, as a queued job's title and text
    stored = notes.note(conn, number)
    assert (stored['title'], stored['text']) == (trimmed, _cut_text(whole, notes.CUT_REST))
    assert len(stored['title']) == LINE_MAX and stored['text'].endswith(f'[cut at {TEXT_MAX} characters: '
                                                                       f'{notes.CUT_REST}]')
    short = notes.add_note(conn, owner, 'Fit' + chr(10) + ' the gun', 'Short.', 'label', 'queued', STAMP)
    assert (notes.note(conn, short)['title'], notes.note(conn, short)['text']) == ('Fit the gun', 'Short.')


def test_note_missing_is_none(conn):
    number = note(conn, row_of(conn, SID_A, 'guns'))
    assert notes.note(conn, number + 99) is None


def test_a_note_keeps_its_origin_sender_and_job(conn):
    owner, sender = row_of(conn, SID_A, 'guns'), row_of(conn, SID_B, 'ships')
    on = job(conn, owner, 'Fit the gun')
    number = notes.add_note(conn, owner, 'Calibre', 'Use the 40mm.', 'into j1', 'handover', STAMP,
                            origin_from=sender, origin_name='ships', job=on)
    stored = notes.note(conn, number)
    assert (stored['owner'], stored['origin'], stored['origin_from'], stored['origin_name'], stored['job'],
            stored['reason'], stored['created_at'], stored['read_at'], stored['promoted']) == (
        owner, 'handover', sender, 'ships', on, 'into j1', STAMP, None, None)
    with pytest.raises(sqlite3.IntegrityError):
        notes.add_note(conn, owner, 'Odd', 'Odd.', 'label', 'gossip', STAMP)


def test_mark_read_only_marks_named_unread(conn):
    owner, reader, other = row_of(conn, SID_A, 'guns'), row_of(conn, SID_B, 'ships'), row_of(conn, SID_C, 'terrain')
    first, second, third = (note(conn, owner, title) for title in ('One', 'Two', 'Three'))
    notes.mark_notes_read(conn, [second], STAMP, by=reader)
    notes.mark_notes_read(conn, [first, second], LATER, by=other)
    read = {number: (notes.note(conn, number)['read_at'], notes.note(conn, number)['read_by'])
            for number in (first, second, third)}
    assert read == {first: (LATER, other), second: (STAMP, reader), third: (None, None)}
    notes.mark_notes_read(conn, [], LATER)
    assert [found['id'] for found in notes.unread_notes(conn, [owner])] == [third]


def test_promote_once(conn):
    owner = row_of(conn, SID_A, 'guns')
    number = note(conn, owner)
    made, second = job(conn, owner, 'Heads up'), job(conn, owner, 'Again')
    notes.set_promoted(conn, number, made)
    with pytest.raises(ValueError, match=f'n{number}'):
        notes.set_promoted(conn, number, second)
    assert notes.note(conn, number)['promoted'] == made
    with pytest.raises(ValueError, match='no note'):
        notes.set_promoted(conn, number + 99, made)


def test_unread_count_over_several_owner_rows(conn):
    # a session's every key (its rows before a /clear or a merge) counts: spec P1 "Counts and listing"
    now_row, former_row, other = row_of(conn, SID_A, 'guns'), row_of(conn, SID_B, 'guns'), row_of(conn, SID_C, 'x')
    numbers = [note(conn, now_row, 'One'), note(conn, former_row, 'Two'), note(conn, now_row, 'Three'),
               note(conn, other, 'Elsewhere')]
    notes.mark_notes_read(conn, [numbers[2]], STAMP)
    assert notes.unread_count(conn, [now_row, former_row]) == 2
    assert notes.unread_count(conn, iter([now_row, now_row])) == 1
    assert notes.unread_count(conn, []) == 0


def test_unread_notes_oldest_first_notes_of_newest_first_limited(conn):
    now_row, former_row, other = row_of(conn, SID_A, 'guns'), row_of(conn, SID_B, 'guns'), row_of(conn, SID_C, 'x')
    numbers = [note(conn, now_row, 'One'), note(conn, former_row, 'Two'), note(conn, now_row, 'Three'),
               note(conn, other, 'Elsewhere')]
    notes.mark_notes_read(conn, [numbers[2]], STAMP)
    assert [found['id'] for found in notes.unread_notes(conn, [former_row, now_row])] == numbers[:2]  # oldest first
    assert notes.unread_notes(conn, []) == []
    assert [found['id'] for found in notes.notes_of(conn, [now_row, former_row])] == numbers[2::-1]  # newest first
    assert [found['id'] for found in notes.notes_of(conn, [now_row, former_row], limit=2)] == numbers[2:0:-1]
    assert notes.notes_of(conn, []) == []


def test_notes_on_a_job_follow_it(conn):
    owner, mover = row_of(conn, SID_A, 'guns'), row_of(conn, SID_B, 'ships')
    on, other = job(conn, owner, 'Fit the gun'), job(conn, owner, 'Paint')
    first, loose = note(conn, owner, 'One', job=on), note(conn, owner, 'Loose')
    notes.set_note_job(conn, loose, on)
    note(conn, owner, 'Other', job=other)
    assert [found['id'] for found in notes.notes_on_job(conn, on)] == [first, loose]
    assert notes.move_job_notes(conn, on, mover) == 2
    assert {found['owner'] for found in notes.notes_on_job(conn, on)} == {mover}
    assert {found['owner'] for found in notes.notes_on_job(conn, other)} == {owner}


def test_reown_open_jobs_moves_their_notes(conn):
    # Review F2: external release and takeover move a row's open jobs; their notes follow, as move_job's
    gone, into = row_of(conn, SID_A, 'scout'), row_of(conn, SID_B, 'lead')
    open_job, closed_job = job(conn, gone, 'Look'), job(conn, gone, 'Looked', closed=True)
    on_open, on_closed = note(conn, gone, 'More', job=open_job), note(conn, gone, 'Earlier', job=closed_job)
    loose = note(conn, gone, 'Loose')
    assert store.reown_open_jobs(conn, gone, into, LATER) == [open_job]
    assert [notes.note(conn, number)['owner'] for number in (on_open, on_closed, loose)] == [into, gone, gone]


def test_a_merge_repoints_every_notes_key(conn):
    # Review F5: _merge -> repoint_sessions; every sessions key the three tables hold names the target
    gone, into = row_of(conn, SID_A, 'guns'), row_of(conn, SID_B, 'ships')
    on = job(conn, gone, 'Fit the gun')
    number = note(conn, gone, 'Calibre', origin_from=gone, origin_name='guns')
    notes.mark_notes_read(conn, [number], STAMP, by=gone)
    notes.add_link(conn, on, job(conn, gone, 'Paint'), 'possible_repeat', STAMP, gone)
    notes.add_refused(conn, gone, gone, 'guns', 'Look', 'Look around.', STAMP)
    store._merge(conn, gone, into, LATER)
    stored = notes.note(conn, number)
    assert (stored['owner'], stored['origin_from'], stored['read_by']) == (into, into, into)
    assert [tuple(found) for found in conn.execute('SELECT by FROM job_links')] == [(into,)]
    assert [tuple(found) for found in conn.execute('SELECT target, sender FROM refused')] == [(into, into)]


def test_merge_keys_and_merge_proof_name_the_same_columns():
    # Ledger M-T2-6: the merge's repoints, the board's orphan check and the DDL's sessions keys stay one list
    repointed = {re.fullmatch(r'UPDATE (\w+) SET (\w+) = \? WHERE \2 = \?', statement).groups()
                 for statement in notes._SESSION_KEYS}
    proved = {(table, column) for table, column, _ in sessions_merge_proof._REFERENCES if table in NEW_TABLES}
    model = sqlite3.connect(':memory:')
    try:
        for statement in notes.NOTES_DDL:
            model.execute(statement)
        keyed = {(table, found[3]) for table in NEW_TABLES
                 for found in model.execute(f'PRAGMA foreign_key_list({table})') if found[2] == 'sessions'}
    finally:
        model.close()
    assert repointed == proved == keyed and len(keyed) == 6


# -- job links -------------------------------------------------------------------------------------------------------

def test_pair_state_is_the_newest_row(conn):
    owner = row_of(conn, SID_A, 'guns')
    old, new = job(conn, owner, 'Old'), job(conn, owner, 'New')
    assert notes.pair_state(conn, old, new) is None
    notes.add_link(conn, old, new, 'folds', STAMP, owner)
    assert (notes.pair_state(conn, old, new), notes.folds(conn)) == ('folds', {old: new})
    notes.add_link(conn, old, new, 'unfolds', LATER, None)
    assert (notes.pair_state(conn, old, new), notes.folds(conn)) == ('unfolds', {})
    assert notes.pair_state(conn, new, old) is None  # a pair is ordered: folds old -> new
    notes.add_link(conn, old, new, 'folds', LATER, owner)
    assert (notes.pair_state(conn, old, new), notes.folds(conn)) == ('folds', {old: new})
    assert conn.execute('SELECT COUNT(*) FROM job_links').fetchone()[0] == 3  # append-only


def test_link_kind_outside_the_four_refused(conn):
    owner = row_of(conn, SID_A, 'guns')
    old, new = job(conn, owner, 'Old'), job(conn, owner, 'New')
    with pytest.raises(ValueError, match='merges'):
        notes.add_link(conn, old, new, 'merges', STAMP, owner)
    with pytest.raises(sqlite3.IntegrityError):  # the table's own CHECK too
        conn.execute("INSERT INTO job_links (job, other, kind, at) VALUES (?, ?, 'merges', ?)", (old, new, STAMP))
    assert conn.execute('SELECT COUNT(*) FROM job_links').fetchone()[0] == 0
    for kind in notes.LINK_KINDS:
        notes.add_link(conn, old, new, kind, STAMP, None)
    assert notes.LINK_KINDS == ('folds', 'unfolds', 'possible_repeat', 'not_repeat')


def test_folds_skips_pairs_under_a_closed_job(conn):
    owner = row_of(conn, SID_A, 'guns')
    old, new = job(conn, owner, 'Old'), job(conn, owner, 'New')
    gone_old, gone_new = job(conn, owner, 'Old two'), job(conn, owner, 'New two', closed=True)
    notes.add_link(conn, old, new, 'folds', STAMP, owner)
    notes.add_link(conn, gone_old, gone_new, 'folds', STAMP, owner)
    assert notes.folds(conn) == {old: new}


def test_repeats_of_reads_each_pairs_newest_row(conn):
    owner = row_of(conn, SID_A, 'guns')
    first, second, new = job(conn, owner, 'Mix'), job(conn, owner, 'Mix it'), job(conn, owner, 'Mix the trailer')
    for earlier in (second, first):
        notes.add_link(conn, new, earlier, 'possible_repeat', STAMP, None)
    assert notes.repeats_of(conn, new) == [first, second]
    notes.add_link(conn, new, second, 'not_repeat', LATER, owner)
    assert notes.repeats_of(conn, new) == [first]
    assert notes.repeats_of(conn, first) == []


# -- refused ---------------------------------------------------------------------------------------------------------

def test_set_resent_marks_one_row(conn):
    target, sender = row_of(conn, SID_A, 'guns'), row_of(conn, SID_B, 'ships')
    first = notes.add_refused(conn, target, sender, 'ships', 'Fit the gun', 'Fit it.', STAMP)
    second = notes.add_refused(conn, target, sender, 'ships', 'Paint', 'Paint it.', LATER)
    filed = job(conn, target, 'Fit the gun')
    notes.set_resent(conn, first, filed, 'job')
    assert [found['id'] for found in notes.unmatched_refused(conn, target, sender)] == [second]
    assert [(found['id'], found['resent'], found['resent_kind']) for found in notes.refused_since(conn, STAMP)] == [
        (first, filed, 'job'), (second, None, None)]
    notes.set_resent(conn, first, filed + 1, 'note')  # the first match stands
    assert [found['resent'] for found in notes.refused_since(conn, LATER)] == [None]
    assert (notes.refused_since(conn, STAMP)[0]['resent'], notes.refused_since(conn, STAMP)[0]['resent_kind']) == (
        filed, 'job')


def test_set_resent_kind_is_job_or_note(conn):
    """R5: job and note ids overlap, so the kind is stored; anything else is refused by the table."""
    target, sender = row_of(conn, SID_A, 'guns'), row_of(conn, SID_B, 'ships')
    first = notes.add_refused(conn, target, sender, 'ships', 'Fit the gun', 'Fit it.', STAMP)
    with pytest.raises(sqlite3.IntegrityError):
        notes.set_resent(conn, first, 1, 'jobs')


def test_unmatched_refused_per_target_and_sender_newest_first(conn):
    target, sender, other = row_of(conn, SID_A, 'guns'), row_of(conn, SID_B, 'ships'), row_of(conn, SID_C, 'x')
    older = notes.add_refused(conn, target, None, 'pi:scout', 'Look', 'Look around.', STAMP)
    newer = notes.add_refused(conn, target, None, 'pi:scout', 'Look again', 'Look.', LATER)
    notes.add_refused(conn, target, sender, 'ships', 'Paint', 'Paint it.', LATER)
    notes.add_refused(conn, other, None, 'pi:scout', 'Elsewhere', 'No.', LATER)
    assert [found['id'] for found in notes.unmatched_refused(conn, target, None)] == [newer, older]
    long = notes.add_refused(conn, other, sender, 'ships', 'x' * (LINE_MAX + 1), 'y' * (TEXT_MAX + 1), LATER)
    stored = notes.unmatched_refused(conn, other, sender)[0]
    assert stored['id'] == long and len(stored['title']) == LINE_MAX
    assert stored['text'].endswith(f'[cut at {TEXT_MAX} characters: {notes.CUT_REST}]')
    assert (stored['sender_name'], stored['at']) == ('ships', LATER)
