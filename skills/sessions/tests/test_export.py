"""`export --json` (j199, spec docs/2026-11-26-export-json-spec.md): one versioned JSON object of the project's
projects and jobs for outside readers; its contract pinned here (D14): keys, their order and types, value sets."""
import ast
import importlib
import inspect
import json
import os
import re
from datetime import timedelta
from pathlib import Path

import pytest

import sessions
import sessions_base
import sessions_projects
import sessions_notes_store as notes_store
import sessions_store as store
import sessions_work
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, alive, answer, cli, crew, crewed,  # noqa: F401 (a fixture)
                     jsonl, live_record, me, message, project, write_transcript)
from test_delivery_projects import linked_setting, new_project, new_task, run, ships
from test_external_clear import NL, cleared, send
from test_project_json import setting as dropped_setting

TOP_KEYS = ['schema_version', 'as_of', 'since', 'project', 'dates_rule', 'projects', 'jobs', 'merges',
            'merged_sessions', 'notes', 'job_links', 'refused']
DATES_RULE = ("Sinter holds actual dates only: created, stage changes, closed, and a project's start and due; no "
              'planned task dates.')
PROJECT_KEYS = ['id', 'handle', 'name', 'lead', 'start', 'due', 'state', 'percent', 'done', 'counted', 'phases',
                'created_at', 'closed_at', 'closed_how', 'rank', 'history']
PROJECT_TEXT_KEYS = ['due_why', 'docs']
PHASE_KEYS = ['phase', 'done', 'counted']
PROJECT_HISTORY_KEYS = ['at', 'by']
JOB_KEYS = ['id', 'handle', 'title', 'origin', 'stage', 'project', 'phase', 'owner', 'counted', 'created_at',
            'stage_at', 'closed_at', 'closed_how', 'merged_into', 'after', 'set_aside', 'waiting_on', 'history']
JOB_TEXT_KEYS = ['text']
JOB_HISTORY_KEYS = ['stage', 'at', 'by']
MERGE_KEYS = ['id', 'at', 'new_name', 'plan_id', 'target', 'names', 'counts', 'sources']  # j219
MERGE_COUNT_KEYS = ['party', 'counts']
MERGE_SOURCE_KEYS = ['name', 'registered']
MERGE_SOURCE_TEXT_KEYS = ['note', 'doing', 'stuck', 'wait']
MERGED_SESSION_KEYS = ['name', 'target', 'merge_id']
NOTE_KEYS = ['id', 'handle', 'owner', 'job', 'origin', 'sender', 'reason', 'created_at', 'read_at', 'read_by',
             'promoted']  # j478 schema 21
LINK_KEYS = ['job', 'other', 'kind', 'at', 'by']
REFUSED_KEYS = ['id', 'target', 'sender', 'at', 'resent', 'resent_kind']  # resent_kind: ledger M-T5-2
TITLE_TEXT_KEYS = ['title', 'text']  # notes' and refused rows' text keys: as a job's text, --with-text only

NULL = type(None)
PROJECT_TYPES = {
    'id': (int,), 'handle': (str,), 'name': (str,), 'lead': (str, NULL), 'start': (str,), 'due': (str, NULL),
    'state': (str,), 'percent': (int, NULL), 'done': (int,), 'counted': (int,), 'phases': (list,),
    'created_at': (str, NULL), 'closed_at': (str, NULL), 'closed_how': (str, NULL), 'rank': (int, NULL),
    'history': (list,), 'due_why': (str,), 'docs': (str, NULL)}
PHASE_TYPES = {'phase': (str, NULL), 'done': (int,), 'counted': (int,)}
PROJECT_HISTORY_TYPES = {'at': (str, NULL), 'by': (str,), 'change': (str,)}
JOB_TYPES = {
    'id': (int,), 'handle': (str,), 'title': (str,), 'origin': (str,), 'stage': (str,), 'project': (int, NULL),
    'phase': (str, NULL), 'owner': (str, NULL), 'counted': (bool,), 'created_at': (str, NULL),
    'stage_at': (str, NULL), 'closed_at': (str, NULL), 'closed_how': (str, NULL), 'merged_into': (int, NULL),
    'after': (list,), 'set_aside': (str, NULL), 'waiting_on': (list,), 'history': (list,), 'text': (str,)}
JOB_HISTORY_TYPES = {'stage': (str,), 'at': (str, NULL), 'by': (str,), 'note': (str,)}
WAITING_KIND_KEYS = {'user': ['kind', 'ask', 'since'], 'session': ['kind', 'name', 'since'],
                     'blocked': ['kind', 'since']}
WAITING_TYPES = {'kind': (str,), 'ask': (int, NULL), 'name': (str, NULL), 'since': (str, NULL)}

# Value sets (D8, D9): a value only ever added within v1.
STAGES = ('intake', 'spec', 'plan', 'build', 'review', 'gates', 'done')
PHASES = ('analysis', 'design', 'build', 'rollout')
STATES = ('dropped', 'done', 'no tasks yet', 'no date', 'late', 'at risk', 'on track')
ORIGINS = ('handover', 'queued', 'request', 'log', 'external', 'next')
JOB_CLOSED = ('done', 'dropped', 'merged')
PROJECT_CLOSED = ('done', 'dropped')
JOB_HISTORY_BY = ('mod', 'session', 'command', 'import')
PROJECT_HISTORY_BY = ('session', 'command')


def export(root, capsys, *flags, env=None, code=0):
    return json.loads(run(root, capsys, 'export', '--json', *flags, env=env, code=code))


def database(root):
    return project(root) / sessions.DATABASE


def edit(root, *statements):
    """The temp project's database changed by hand: (sql, args) pairs, one write."""
    conn = store.connect(database(root))
    try:
        store.begin_write(conn)
        for sql, args in statements:
            conn.execute(sql, args)
        store.commit(conn)
    finally:
        conn.close()


def typed(item, types):
    for key, value in item.items():
        assert type(value) in types[key], (key, value)


# -- the command, its caller, its refusals -------------------------------------------------------------------------

def test_bare_export_refused(tmp_path, capsys):
    crew(tmp_path)
    out = run(tmp_path, capsys, 'export', code=2)
    assert 'export --json' in out
    assert not out.startswith('{')


@pytest.mark.parametrize('since', [
    '2026-10-06', 'garbage', '2026-10-06T20:00:00Z' + chr(10), '2026-10-06T20:00:00+00:00',
    ''.join(chr(0x0660 + int(character)) if character.isdigit() else character for character in '2026-10-06T20:00:00Z')])
def test_since_malformed_refused(tmp_path, capsys, since):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    found = export(tmp_path, capsys, '--since', since, code=2)
    assert list(found) == ['error']
    assert '--since' in found['error']


@pytest.mark.parametrize('handle', ['1', 'p0', 'P1', 'p1x', 'j1', ''])
def test_project_malformed_refused(tmp_path, capsys, handle):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    found = export(tmp_path, capsys, '--project', handle, code=2)
    assert list(found) == ['error']
    assert '--project' in found['error']


def test_project_unknown_refused(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    found = export(tmp_path, capsys, '--project', 'p9', code=2)
    assert found == json.loads(run(tmp_path, capsys, 'project', 'p9', '--json', code=2))


def test_no_db_with_project_refused(tmp_path, capsys):
    crew(tmp_path)
    found = export(tmp_path, capsys, '--project', 'p1', code=2)
    assert found == {'error': 'There is no p1 (sessions.py projects --all lists them).'}
    assert not database(tmp_path).exists()


def test_runs_without_session_id(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    capsys.readouterr()
    plain = {'CLAUDE_CONFIG_DIR': str(tmp_path)}  # a plain terminal: no session id, no Claude Code process id
    assert sessions.main(['export', '--json'], plain, NOW) == 0
    found = json.loads(capsys.readouterr().out)
    assert [job['handle'] for job in found['jobs']] == ['j1']


def test_not_set_up_refused(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    monkeypatch.chdir(project(tmp_path, 'Bare', set_up=False))
    assert cli(tmp_path, 'export', '--json') == 2
    assert json.loads(capsys.readouterr().out) == {'error': sessions.NOT_SET_UP}


# -- the object: keys, order, types, value sets (D7-D9, D14) -------------------------------------------------------

def test_top_level_keys_and_order(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    found = export(tmp_path, capsys)
    assert list(found) == TOP_KEYS
    assert (found['schema_version'], found['as_of'], found['since'], found['project']) == (
        2, '2026-10-06T20:00:00Z', None, None)
    assert type(found['schema_version']) is int and sessions.EXPORT_VERSION == 2
    assert found['dates_rule'] == DATES_RULE
    echoed = export(tmp_path, capsys, '--since', '2026-10-01T00:00:00Z', '--project', 'p1')
    assert (echoed['since'], echoed['project']) == ('2026-10-01T00:00:00Z', 1)
    assert type(echoed['project']) is int


def test_project_keys_pinned(tmp_path, capsys):
    linked_setting(tmp_path, capsys)
    [found] = export(tmp_path, capsys)['projects']
    assert list(found) == PROJECT_KEYS
    typed(found, PROJECT_TYPES)
    assert (found['id'], found['handle'], found['due']) == (1, 'p1', '2026-12-01')
    assert found['phases'] and all(list(phase) == PHASE_KEYS for phase in found['phases'])
    for phase in found['phases']:
        typed(phase, PHASE_TYPES)
    assert found['history'] and all(list(item) == PROJECT_HISTORY_KEYS for item in found['history'])
    for item in found['history']:
        typed(item, PROJECT_HISTORY_TYPES)


def test_project_numbers_equal_project_json(tmp_path, capsys):
    dropped_setting(tmp_path, capsys)  # p1 holds a dropped task: not counted
    [found] = export(tmp_path, capsys)['projects']
    shown = json.loads(run(tmp_path, capsys, 'project', 'p1', '--json'))
    for key in ('name', 'start', 'due', 'state', 'percent', 'done', 'counted', 'phases', 'closed_at', 'rank'):
        assert found[key] == shown[{'closed_at': 'closedAt'}.get(key, key)], key
    assert found['created_at'] == shown['createdAt']
    assert [item['at'] for item in found['history']] == [item['at'] for item in shown['history']]


def test_job_keys_pinned(tmp_path, capsys):
    linked_setting(tmp_path, capsys)
    jobs = export(tmp_path, capsys)['jobs']
    assert [job['id'] for job in jobs] == [1, 2, 3, 4]
    for job in jobs:
        assert list(job) == JOB_KEYS
        typed(job, JOB_TYPES)
        assert job['handle'] == f"j{job['id']}"
        assert (job['merged_into'], job['waiting_on']) == (None, [])
        assert job['history'] and all(list(item) == JOB_HISTORY_KEYS for item in job['history'])
        for item in job['history']:
            typed(item, JOB_HISTORY_TYPES)
    by_id = {job['id']: job for job in jobs}
    assert (by_id[3]['project'], by_id[3]['phase'], by_id[3]['after']) == (1, 'build', [2])
    assert (by_id[4]['project'], by_id[4]['phase'], by_id[4]['after']) == (None, None, [])
    assert (by_id[1]['closed_how'], by_id[1]['stage'], by_id[1]['counted']) == ('done', 'done', True)
    assert by_id[1]['closed_at'] and by_id[2]['closed_at'] is None


def test_with_text_keys_pinned(tmp_path, capsys):
    linked_setting(tmp_path, capsys)
    stored = 'Pick one' + chr(13) + chr(10) + 'then buy it' + chr(0x202e)  # a CRLF and a bidi override
    edit(tmp_path, ('UPDATE jobs SET text = ? WHERE id = 1', (stored,)))
    found = export(tmp_path, capsys, '--with-text')
    [shown] = found['projects']
    assert list(shown) == PROJECT_KEYS + PROJECT_TEXT_KEYS
    typed(shown, PROJECT_TYPES)
    assert shown['due_why'] == 'ISO audit'
    assert all(list(item) == [*PROJECT_HISTORY_KEYS, 'change'] for item in shown['history'])
    assert shown['history'][0]['change'] == 'new'
    for job in found['jobs']:
        assert list(job) == JOB_KEYS + JOB_TEXT_KEYS
        typed(job, JOB_TYPES)
        assert all(list(item) == [*JOB_HISTORY_KEYS, 'note'] for item in job['history'])
        for item in job['history']:
            typed(item, JOB_HISTORY_TYPES)
    assert found['jobs'][0]['text'] == 'Pick one' + chr(10) + 'then buy it'  # through the store's sanitize
    assert found['jobs'][0]['history'][0]['note'] == 'new'
    assert shown['docs'] is None
    plain = export(tmp_path, capsys)
    assert 'due_why' not in plain['projects'][0] and 'docs' not in plain['projects'][0]
    assert all('text' not in job and all('note' not in item for item in job['history']) for job in plain['jobs'])
    assert all('change' not in item for item in plain['projects'][0]['history'])


def test_with_text_every_free_text_cleaned(tmp_path, capsys):
    linked_setting(tmp_path, capsys)
    dirty = 'Line one' + chr(13) + chr(10) + 'line two' + chr(0x202e)  # a CRLF and a bidi override
    clean = 'Line one' + chr(10) + 'line two'
    edit(tmp_path, ('UPDATE projects SET due_why = ?, docs = ? WHERE id = 1', (dirty, 'docs/' + dirty)),
         ('UPDATE project_history SET change = ? WHERE rowid = (SELECT MIN(rowid) FROM project_history)', (dirty,)),
         ('UPDATE job_history SET note = ? WHERE rowid = (SELECT MIN(rowid) FROM job_history WHERE job = 1)',
          (dirty,)))
    found = export(tmp_path, capsys, '--with-text')
    [shown] = found['projects']
    assert (shown['due_why'], shown['docs'], shown['history'][0]['change']) == (clean, 'docs/' + clean, clean)
    assert found['jobs'][0]['history'][0]['note'] == clean


def test_blank_and_malformed_stamps_print_null(tmp_path, capsys):
    linked_setting(tmp_path, capsys)
    edit(tmp_path, ("UPDATE jobs SET created_at = '', stage_at = NULL WHERE id = 2", ()),
         ("UPDATE jobs SET created_at = '2026-10-06 20:00:00' WHERE id = 3", ()),
         ("UPDATE projects SET created_at = '' WHERE id = 1", ()),
         ("UPDATE job_history SET at = 'soon' WHERE job = 4", ()))
    found = export(tmp_path, capsys)
    jobs = {job['id']: job for job in found['jobs']}
    assert (jobs[2]['created_at'], jobs[2]['stage_at'], jobs[3]['created_at']) == (None, None, None)
    assert jobs[1]['created_at'] == '2026-10-06T20:00:00Z'
    assert found['projects'][0]['created_at'] is None
    assert [item['at'] for item in jobs[4]['history']] == [None] * len(jobs[4]['history'])


def _check_list(sql, column):
    """The values a CREATE TABLE's `<column> IN (...)` CHECK allows."""
    inside = ' '.join(sql.split()).split(f'{column} IN (', 1)[1].split(')', 1)[0]  # one space between words
    return tuple(part.strip().strip("'") for part in inside.split(','))


def test_value_sets(tmp_path, capsys):
    conn = store.connect(tmp_path / 'fresh' / store.DB_NAME)
    try:
        store.begin_write(conn)
        store.create(conn)
        store.commit(conn)
        tables = {row['name']: row['sql'] for row in conn.execute("SELECT name, sql FROM sqlite_master "
                                                                  "WHERE type = 'table'")}
    finally:
        conn.close()
    assert STAGES == store.STAGES
    assert set(_check_list(tables['jobs'], 'stage')) == set(STAGES)
    assert PHASES == sessions_projects.PHASES
    assert set(_check_list(tables['jobs'], 'phase')) == set(PHASES)
    assert set(_check_list(tables['jobs'], 'origin')) == set(ORIGINS)
    assert set(_check_list(tables['jobs'], 'closed_how')) == set(JOB_CLOSED)
    assert set(_check_list(tables['projects'], 'closed_how')) == set(PROJECT_CLOSED)
    assert set(_check_list(tables['job_history'], 'by')) == set(JOB_HISTORY_BY)
    assert set(_check_list(tables['project_history'], 'by')) == set(PROJECT_HISTORY_BY)
    rules = inspect.getsource(sessions_projects.date_check)
    assert all(f"'{state}'" in rules for state in STATES if state not in PROJECT_CLOSED)
    assert 'state = closed_how' in rules  # dropped and done: the project's own close
    # and an export's values fall inside them
    linked_setting(tmp_path, capsys)
    found = export(tmp_path, capsys)
    for shown in found['projects']:
        assert shown['state'] in STATES and shown['closed_how'] in (*PROJECT_CLOSED, None)
        assert all(phase['phase'] in (*PHASES, None) for phase in shown['phases'])
        assert all(item['by'] in PROJECT_HISTORY_BY for item in shown['history'])
    for job in found['jobs']:
        assert job['origin'] in ORIGINS and job['stage'] in STAGES and job['phase'] in (*PHASES, None)
        assert job['closed_how'] in (*JOB_CLOSED, None)
        assert all(item['by'] in JOB_HISTORY_BY and item['stage'] in STAGES for item in job['history'])


def test_output_one_ascii_line(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'caf' + chr(0xe9))
    assert cli(tmp_path, 'export', '--json', **me(tmp_path)) == 0
    out = capsys.readouterr().out
    assert out.endswith(chr(10)) and out.count(chr(10)) == 1
    line = out[:-1]
    assert line.isascii()
    assert json.loads(line)['jobs'][0]['title'] == 'caf' + chr(0xe9)


def test_names_from_db(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')  # j1, guns
    new_task(tmp_path, capsys, 'Paint the hull', env=ships(tmp_path))  # j2, ships
    new_task(tmp_path, capsys, 'Raise the hills', env=me(tmp_path, sid=SID_C, pid=102))  # j3, terrain
    new_project(tmp_path, capsys)  # p1, guns leads
    new_project(tmp_path, capsys, name='Fleet', env=ships(tmp_path))  # p2, ships leads
    new_project(tmp_path, capsys, name='Map')  # p3, then no lead
    edit(tmp_path,
         ("UPDATE sessions SET name = 'Gun crew' WHERE conversation_id = ?", (SID_A,)),
         ("UPDATE sessions SET name = '' WHERE conversation_id = ?", (SID_B,)),
         ("UPDATE jobs SET owner_name = 'Old ships' WHERE id = 2", ()),
         ("UPDATE sessions SET name = NULL WHERE conversation_id = ?", (SID_C,)),
         ("UPDATE jobs SET owner_name = '' WHERE id = 3", ()),
         ('UPDATE projects SET lead = NULL WHERE id = 3', ()))
    found = export(tmp_path, capsys)
    # the stored names, never the transcripts' titles (guns, ships, terrain)
    assert [job['owner'] for job in found['jobs']] == ['Gun crew', 'Old ships', None]
    assert [shown['lead'] for shown in found['projects']] == ['Gun crew', None, None]


def untitled_ships(root):
    """ships's transcript with no title: the directory names it by the start of its id."""
    write_transcript(root, SID_B, jsonl(message('Hull work.', sid=SID_B)))


def test_queue_to_untitled_session_owner_null(crewed, capsys):
    tmp_path = crewed  # queue needs a coordinator
    untitled_ships(tmp_path)
    run(tmp_path, capsys, 'status', '--doing', 'The hull', env=ships(tmp_path))  # a row, so queue finds it
    live_record(tmp_path, SID_D)  # the filer's own record runs: a peer's queue proves its sender (j260 D3)
    run(tmp_path, capsys, 'queue', SID_B[:8], '--job', 'Paint the hull', '--work',
        env=me(tmp_path, sid=SID_D, pid=os.getpid()))  # j1, stored under ships's id start
    conn = store.connect(database(tmp_path))
    try:
        assert conn.execute('SELECT owner_name FROM jobs WHERE id = 1').fetchone()['owner_name'] == SID_B[:8]
    finally:
        conn.close()
    assert [job['owner'] for job in export(tmp_path, capsys)['jobs']] == [None]  # an id's start is no name (D6)


# -- the read path (D3) --------------------------------------------------------------------------------------------

def test_no_db_gives_empty_lists(tmp_path, capsys):
    crew(tmp_path)
    found = export(tmp_path, capsys)
    assert (found['projects'], found['jobs']) == ([], [])
    assert not database(tmp_path).exists()


def test_newer_db_error_object(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    conn = store.connect(database(tmp_path))
    conn.execute(f'PRAGMA user_version = {store.SCHEMA_VERSION + 1}')
    conn.close()
    assert export(tmp_path, capsys, code=1) == {'error': sessions.NEWER}


def test_older_db_brought_forward_then_printed(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    edit(tmp_path, ('DROP TABLE outbox', ()), ('DROP TABLE externals', ()), ('PRAGMA user_version = 16', ()))
    found = export(tmp_path, capsys)
    assert [job['title'] for job in found['jobs']] == ['Fit the gun']
    conn = store.connect(database(tmp_path))
    try:
        assert store.version(conn) == store.SCHEMA_VERSION
    finally:
        conn.close()


def test_current_db_bytes_unchanged(tmp_path, capsys):
    linked_setting(tmp_path, capsys)
    before = database(tmp_path).read_bytes()
    folder = sorted(path.name for path in database(tmp_path).parent.iterdir())
    export(tmp_path, capsys, '--with-text')
    assert database(tmp_path).read_bytes() == before
    assert sorted(path.name for path in database(tmp_path).parent.iterdir()) == folder


# -- schema 21's tables (j478 task 2): appended keys, v2 kept ------------------------------------------------------

FILED_AT, READ_AT = '2026-12-12T10:00:00Z', '2026-12-12T11:00:00Z'


def schema_21_setting(root, capsys):
    """guns's j1 and j2; an uncleared outside job j3; a note on j1 from ships, read by guns, promoted to j2; a note
    on j3 whose sender name is an id's start; j2 folds under j1; j3 may repeat j1; refused: ships's (resent as j2)
    and an unnamed sender's."""
    crew(root)
    new_task(root, capsys, 'Fit the gun')
    new_task(root, capsys, 'Calibrate the sights')  # not like j1: no repeat flag (j478)
    dirty = 'Line one' + chr(13) + chr(10) + 'line two' + chr(0x202e)  # a CRLF and a bidi override
    with sessions._writing(project(root)) as conn:
        guns, ships = store.key_of(conn, SID_A), store.party(conn, SID_B, 'ships')
        outside = store.file_external(conn, guns, 'pi:scout', 'Scout', 'Scout it.', FILED_AT)
        read = notes_store.add_note(conn, guns, 'Calibre', dirty, 'into j1', 'handover', FILED_AT, origin_from=ships,
                                    origin_name='ships', job=1)
        notes_store.mark_notes_read(conn, [read], READ_AT, by=guns)
        notes_store.set_promoted(conn, read, 2)
        unread = notes_store.add_note(conn, guns, 'Scouted', 'x', 'label', 'queued', FILED_AT, origin_name=SID_B[:8],
                                      job=outside)
        notes_store.add_link(conn, 2, 1, 'folds', FILED_AT, guns)
        notes_store.add_link(conn, outside, 1, 'possible_repeat', FILED_AT, None)  # names a hidden job: left out
        resent = notes_store.add_refused(conn, guns, ships, 'ships', 'No label', dirty, READ_AT)
        notes_store.set_resent(conn, resent, 2, 'job')
        anonymous = notes_store.add_refused(conn, guns, None, SID_B[:8], 'Anon', 'y', READ_AT)
    edit(root, ("UPDATE sessions SET name = 'Gun crew' WHERE conversation_id = ?", (SID_A,)),
         ("UPDATE sessions SET name = 'Fleet' WHERE conversation_id = ?", (SID_B,)))
    return read, unread, resent, anonymous


def test_export_carries_notes_links_and_refused(tmp_path, capsys):
    read, unread, resent, anonymous = schema_21_setting(tmp_path, capsys)
    found = export(tmp_path, capsys)
    assert list(found) == TOP_KEYS and found['schema_version'] == 2  # keys appended: v2 kept (export.md)
    assert found['notes'] == [
        {'id': read, 'handle': f'n{read}', 'owner': 'Gun crew', 'job': 1, 'origin': 'handover', 'sender': 'Fleet',
         'reason': 'into j1', 'created_at': FILED_AT, 'read_at': READ_AT, 'read_by': 'Gun crew', 'promoted': 2},
        {'id': unread, 'handle': f'n{unread}', 'owner': 'Gun crew', 'job': None, 'origin': 'queued', 'sender': None,
         'reason': 'label', 'created_at': FILED_AT, 'read_at': None, 'read_by': None, 'promoted': None}]
    assert found['job_links'] == [{'job': 2, 'other': 1, 'kind': 'folds', 'at': FILED_AT, 'by': 'Gun crew'}]
    assert found['refused'] == [
        {'id': resent, 'target': 'Gun crew', 'sender': 'Fleet', 'at': READ_AT, 'resent': 2, 'resent_kind': 'job'},
        {'id': anonymous, 'target': 'Gun crew', 'sender': None, 'at': READ_AT, 'resent': None, 'resent_kind': None}]
    assert [list(item) for item in found['notes']] == [NOTE_KEYS] * 2
    assert [list(item) for item in found['refused']] == [REFUSED_KEYS] * 2
    assert [list(item) for item in found['job_links']] == [LINK_KEYS]
    assert SID_B[:8] not in json.dumps(found)
    texts = export(tmp_path, capsys, '--with-text')
    assert [list(item) for item in texts['notes']] == [NOTE_KEYS + TITLE_TEXT_KEYS] * 2
    assert [list(item) for item in texts['refused']] == [REFUSED_KEYS + TITLE_TEXT_KEYS] * 2
    clean = 'Line one' + chr(10) + 'line two'
    assert (texts['notes'][0]['title'], texts['notes'][0]['text']) == ('Calibre', clean)
    assert (texts['refused'][0]['title'], texts['refused'][0]['text']) == ('No label', clean)
    later = export(tmp_path, capsys, '--since', '2027-01-01T00:00:00Z')  # whole whatever the flags
    assert (len(later['notes']), len(later['job_links']), len(later['refused'])) == (2, 1, 2)


# -- which jobs; merged_into (D9, D10) -----------------------------------------------------------------------------

def by_id(found):
    return {job['id']: job for job in found['jobs']}


def merged_pair(root, capsys):
    """guns's j1 and j2; j2 merged into j1 through the CLI."""
    crew(root)
    new_task(root, capsys, 'Fit the gun')
    new_task(root, capsys, 'Load the gun')
    run(root, capsys, 'job', 'j2', '--merge', 'j1')


def merge_note(root, note):
    """j2's newest history note (its merge) rewritten by hand."""
    edit(root, ('UPDATE job_history SET note = ? WHERE rowid = (SELECT MAX(rowid) FROM job_history WHERE job = 2)',
                (note,)))


def later_note(root, note):
    """A newer history row for j2 holding `note`."""
    edit(root, ("INSERT INTO job_history (job, stage, at, by, note) VALUES (2, 'intake', '2026-10-06T21:00:00Z', "
                "'command', ?)", (note,)))


def test_job_without_project_listed(tmp_path, capsys):
    linked_setting(tmp_path, capsys)  # guns's j4 in no project; ships owns j3
    conn = store.connect(database(tmp_path))
    try:
        store.begin_write(conn)
        store.forget_session(conn, SID_B, '2026-10-06T21:00:00Z')  # ships forgotten: its open j3 closed dropped
        store.commit(conn)
    finally:
        conn.close()
    edit(tmp_path, ("UPDATE sessions SET name = 'guns' WHERE conversation_id = ?", (SID_A,)),
         ("UPDATE sessions SET name = 'ships' WHERE conversation_id = ?", (SID_B,)))  # names as the database holds
    jobs = by_id(export(tmp_path, capsys))
    assert sorted(jobs) == [1, 2, 3, 4]
    assert (jobs[4]['project'], jobs[4]['phase'], jobs[4]['closed_how'], jobs[4]['owner']) == (None, None, None, 'guns')
    assert (jobs[3]['project'], jobs[3]['closed_how'], jobs[3]['owner']) == (1, 'dropped', 'ships')


def test_dropped_and_merged_listed(tmp_path, capsys):
    merged_pair(tmp_path, capsys)
    new_task(tmp_path, capsys, 'Spare idea')
    run(tmp_path, capsys, 'job', 'j3', 'drop')
    jobs = by_id(export(tmp_path, capsys))
    assert sorted(jobs) == [1, 2, 3]
    assert (jobs[2]['closed_how'], jobs[2]['counted'], jobs[2]['merged_into']) == ('merged', False, 1)
    assert (jobs[3]['closed_how'], jobs[3]['counted'], jobs[3]['merged_into']) == ('dropped', False, None)
    assert jobs[2]['closed_at'] and jobs[3]['closed_at']
    assert (jobs[1]['closed_how'], jobs[1]['counted'], jobs[1]['merged_into']) == (None, True, None)


def test_merge_note_round_trips(tmp_path, capsys):
    merged_pair(tmp_path, capsys)
    found = export(tmp_path, capsys, '--with-text')
    written = by_id(found)[2]['history'][-1]['note']
    assert written == sessions_base.MERGE_NOTE.format(target=1) == 'merged into j1'
    assert sessions_base.MERGE_NOTE_PATTERN.pattern == 'merged into j([1-9][0-9]*)'
    match = sessions_base.MERGE_NOTE_PATTERN.fullmatch(written)
    assert match is not None and int(match.group(1)) == 1
    assert by_id(found)[2]['merged_into'] == 1


def test_merge_writer_formats_merge_note(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(sessions_work, 'MERGE_NOTE', 'folded into j{target}')  # the writer's own constant
    merged_pair(tmp_path, capsys)
    found = by_id(export(tmp_path, capsys, '--with-text'))
    assert found[2]['history'][-1]['note'] == 'folded into j1'  # written through MERGE_NOTE.format
    assert found[2]['merged_into'] is None  # the reader's pattern no longer matches it


def test_merge_with_why_refused(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    new_task(tmp_path, capsys, 'Load the gun')
    assert cli(tmp_path, 'job', 'j2', '--merge', 'j1', '--why', 'same work', **me(tmp_path)) == 2
    assert '--why is the reason for a drop' in capsys.readouterr().out
    assert [job['closed_how'] for job in export(tmp_path, capsys)['jobs']] == [None, None]


@pytest.mark.parametrize('note', ['Merged into j1', 'merged into j01', 'merged into j0', 'merged into j1 and j3',
                                  ' merged into j1', 'merged into j1' + NL, 'merged into ' + chr(0x0661), 'merged'])
def test_unparsable_merge_note_null(tmp_path, capsys, note):
    merged_pair(tmp_path, capsys)
    merge_note(tmp_path, note)
    assert by_id(export(tmp_path, capsys))[2]['merged_into'] is None


def test_newest_parsable_merge_note_wins(tmp_path, capsys):
    merged_pair(tmp_path, capsys)
    new_task(tmp_path, capsys, 'Spare idea')  # j3
    later_note(tmp_path, 'not a merge note')
    assert by_id(export(tmp_path, capsys))[2]['merged_into'] == 1  # the older note that parses
    later_note(tmp_path, 'merged into j3')
    assert by_id(export(tmp_path, capsys))[2]['merged_into'] == 3  # by rowid, newest


def test_missing_target_null(tmp_path, capsys):
    merged_pair(tmp_path, capsys)
    merge_note(tmp_path, 'merged into j99')
    assert by_id(export(tmp_path, capsys))[2]['merged_into'] is None
    merge_note(tmp_path, 'merged into j1')
    later_note(tmp_path, 'merged into j99')  # newer, but names no job: the older one stands
    assert by_id(export(tmp_path, capsys))[2]['merged_into'] == 1


def test_reopened_then_done_merged_into_null(tmp_path, capsys):
    merged_pair(tmp_path, capsys)
    run(tmp_path, capsys, 'job', 'j2', 'reopen')
    jobs = by_id(export(tmp_path, capsys))
    assert (jobs[2]['closed_how'], jobs[2]['merged_into']) == (None, None)
    run(tmp_path, capsys, 'job', 'j2', 'done')
    found = export(tmp_path, capsys, '--with-text')
    assert (by_id(found)[2]['closed_how'], by_id(found)[2]['merged_into']) == ('done', None)
    assert 'merged into j1' in [item['note'] for item in by_id(found)[2]['history']]  # the note kept, not read


def test_external_uncleared_excluded_cleared_included_clean_title(crewed, capsys):
    kept = cleared(crewed)
    hidden = send(crewed, 'Second outside' + NL + 'Its body.')
    edit(crewed, ('UPDATE jobs SET title = ? WHERE id = ?', (' ' + NL + 'Fix' + chr(0x202e) + ' the gun', kept)))
    capsys.readouterr()  # the filing and clearing lines
    jobs = export(crewed, capsys)['jobs']
    assert hidden not in [job['id'] for job in jobs]
    assert [(job['id'], job['origin'], job['title']) for job in jobs] == [(kept, 'external', 'Fix the gun')]


# -- the numbers project --json shows (D8) -------------------------------------------------------------------------

def same_as_project_json(root, capsys, found):
    for shown in found['projects']:
        alone = json.loads(run(root, capsys, 'project', shown['handle'], '--json'))
        for key in ('state', 'percent', 'done', 'counted', 'phases'):
            assert shown[key] == alone[key], (shown['handle'], key)


def test_percent_null_all_dropped_state_matches_project_json(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    for title, phase in (('Pick the product', 'design'), ('Fit the rule', 'build')):
        new_task(tmp_path, capsys, title)
        run(tmp_path, capsys, 'job', '--project', 'p1', '--phase', phase)
    run(tmp_path, capsys, 'job', 'j1', 'drop')
    run(tmp_path, capsys, 'job', 'j2', 'drop')
    found = export(tmp_path, capsys)
    [shown] = found['projects']
    assert (shown['percent'], shown['done'], shown['counted']) == (None, 0, 0)
    same_as_project_json(tmp_path, capsys, found)


def test_percent_phases_state_match_project_json(tmp_path, capsys):
    linked_setting(tmp_path, capsys)  # p1: on its dates, a task done
    new_project(tmp_path, capsys, name='Fleet')  # p2: no tasks yet
    new_project(tmp_path, capsys, name='Map', due='')  # p3: no date
    new_task(tmp_path, capsys, 'Raise the hills')  # j5
    run(tmp_path, capsys, 'job', '--project', 'p3', '--phase', 'analysis')
    new_project(tmp_path, capsys, name='Old', due='2026-02-01')  # p4: past its due, a task open
    new_task(tmp_path, capsys, 'Late task')  # j6
    run(tmp_path, capsys, 'job', '--project', 'p4', '--phase', 'rollout')
    found = export(tmp_path, capsys)
    assert len({shown['state'] for shown in found['projects']}) == 4  # four different states compared
    same_as_project_json(tmp_path, capsys, found)


# -- orders (D8, D9) -----------------------------------------------------------------------------------------------

def test_orders(tmp_path, capsys):
    linked_setting(tmp_path, capsys)  # p1: j1, j2 design, j3 build after j2; j4 in no project
    new_project(tmp_path, capsys, name='Fleet')  # p2
    new_task(tmp_path, capsys, 'Ship it')  # j5, p1 rollout
    run(tmp_path, capsys, 'job', '--project', 'p1', '--phase', 'rollout')
    new_task(tmp_path, capsys, 'Loose end')  # j6, in p1, no phase
    edit(tmp_path, ('UPDATE jobs SET project = 1, phase = NULL WHERE id = 6', ()))
    run(tmp_path, capsys, 'job', 'j3', '--after', 'j4,j2')
    run(tmp_path, capsys, 'project', 'p1', '--name', 'Secrets vault')  # p1's second history row
    late = '2026-12-31T00:00:00Z'  # the first history rows stamped last: rowid order differs from stamp order
    edit(tmp_path, ('UPDATE job_history SET at = ? WHERE rowid = (SELECT MIN(rowid) FROM job_history WHERE job = 1)',
                    (late,)),
         ('UPDATE project_history SET at = ? WHERE rowid = (SELECT MIN(rowid) FROM project_history WHERE project = 1)',
          (late,)))
    found = export(tmp_path, capsys)
    assert [shown['id'] for shown in found['projects']] == [1, 2]
    assert [job['id'] for job in found['jobs']] == [1, 2, 3, 4, 5, 6]
    shown = found['projects'][0]
    assert [phase['phase'] for phase in shown['phases']] == ['design', 'build', 'rollout', None]
    assert by_id(found)[3]['after'] == [2, 4]
    conn = store.connect(database(tmp_path))
    try:
        job_steps = [row['at'] for row in conn.execute('SELECT at FROM job_history WHERE job = 1 ORDER BY rowid')]
        project_steps = [row['at'] for row in conn.execute('SELECT at FROM project_history WHERE project = 1 '
                                                           'ORDER BY rowid')]
    finally:
        conn.close()
    assert len(job_steps) > 1 and job_steps[0] == late and len(project_steps) > 1 and project_steps[0] == late
    assert [item['at'] for item in by_id(found)[1]['history']] == job_steps
    assert [item['at'] for item in shown['history']] == project_steps


# -- the history promise (D14) -------------------------------------------------------------------------------------

KEPT_TABLES = ('jobs', 'job_history', 'projects', 'project_history', 'notes', 'job_links', 'refused')
# Any whitespace between words; a schema-qualified name (main.jobs) and quoted forms ("jobs", [jobs], `jobs`).
_QUOTED = '["`\\[]?'
_CLOSED = '["`\\]]?'
DELETE_KEPT = re.compile(f'DELETE\\s+FROM\\s+(?:{_QUOTED}\\w+{_CLOSED}\\s*\\.\\s*)?{_QUOTED}'
                         '(jobs|job_history|projects|project_history|notes|job_links|refused)(?![A-Za-z0-9_])', re.I)
_DELETE_HEAD = re.compile('DELETE\\s+FROM\\s*$', re.I)  # a built statement's text up to its table
_DELETE_FIELD = re.compile('DELETE\\s+FROM\\s*\\{(\\w*)', re.I)  # str.format: the field naming the table
_DELETE_PERCENT = re.compile('DELETE\\s+FROM\\s*%s', re.I)


def _name_of(node):
    return node.id if isinstance(node, ast.Name) else ''


def _text(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _formatted_delete(node):
    """A DELETE FROM whose table is built: an f-string `DELETE FROM {name}`, `'DELETE FROM ' + name`,
    `'DELETE FROM {}'.format(name)` or `'DELETE FROM %s' % name`; that name ('' when no plain name); else None.
    Limit: a statement built in steps (its head in a variable, then joined) is not seen."""
    if isinstance(node, ast.JoinedStr) and len(node.values) > 1 and _text(node.values[0]) is not None:
        if not _DELETE_HEAD.search(_text(node.values[0])):
            return None
        part = node.values[1]
        return _name_of(part.value) if isinstance(part, ast.FormattedValue) else ''
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add) and _text(node.left) is not None:
        return _name_of(node.right) if _DELETE_HEAD.search(_text(node.left)) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and _text(node.left) is not None:
        if not _DELETE_PERCENT.search(_text(node.left)):
            return None
        first = node.right.elts[0] if isinstance(node.right, ast.Tuple) and node.right.elts else node.right
        return _name_of(first)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'format'
            and _text(node.func.value) is not None):
        field = _DELETE_FIELD.search(_text(node.func.value))
        if field is None:
            return None
        if field.group(1) and not field.group(1).isdigit():
            return next((_name_of(item.value) for item in node.keywords if item.arg == field.group(1)), '')
        index = int(field.group(1) or 0)
        return _name_of(node.args[index]) if index < len(node.args) else ''
    return None


def _resolved(node, module):
    """The table names a loop's iterable holds: string literals, names and starred names read from `module`."""
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return [name for item in node.elts for name in _resolved(item, module)]
    if isinstance(node, ast.Starred):
        return _resolved(node.value, module)
    if isinstance(node, ast.Constant):
        return [node.value]
    if isinstance(node, (ast.Name, ast.Attribute)):
        value = module
        for part in ast.unparse(node).split('.'):
            value = getattr(value, part)
        return list(value) if isinstance(value, (tuple, list, frozenset, set)) else ['?']
    return ['?']


def deleted_tables(source, module_name):
    """Every table a built DELETE FROM in `source` can name, through the loop it formats; '?' for one not resolved
    (outside a loop over its name, or an iterable not read)."""
    tree = ast.parse(source)
    found, placed = [], set()
    for loop in ast.walk(tree):
        if isinstance(loop, ast.For) and isinstance(loop.target, ast.Name):
            for node in ast.walk(loop):
                if _formatted_delete(node) == loop.target.id and id(node) not in placed:
                    placed.add(id(node))
                    found.extend(_resolved(loop.iter, importlib.import_module(module_name)))
    found.extend('?' for node in ast.walk(tree) if _formatted_delete(node) is not None and id(node) not in placed)
    return found


def test_no_delete_from_kept_tables():
    # the scanner itself: a planted loop and a planted statement are both caught
    planted = ("for table in ('waits', 'jobs'):" + NL + "    conn.execute(f'DELETE FROM {table} WHERE session = ?')"
               + NL + "conn.execute(f'DELETE FROM {name}')" + NL)
    assert deleted_tables(planted, 'sessions_store') == ['waits', 'jobs', '?']
    built = ("for table in ('jobs',):" + NL + "    conn.execute('DELETE FROM ' + table)" + NL
             + "    conn.execute('DELETE FROM {} WHERE x'.format(table))" + NL
             + "    conn.execute('DELETE FROM {name}'.format(name=table))" + NL
             + "    conn.execute('DELETE FROM %s' % table)" + NL + "conn.execute('DELETE FROM ' + name)" + NL)
    assert deleted_tables(built, 'sessions_store') == ['jobs', 'jobs', 'jobs', 'jobs', '?']
    assert deleted_tables("conn.execute('DELETE FROM waits WHERE ' + where)" + NL, 'sessions_store') == []
    for text in ("'delete from  Job_History WHERE job = ?'", '"""DELETE' + NL + '   FROM jobs"""',
                 "'DELETE FROM main.jobs'", "'DELETE FROM [jobs]'", "'DELETE FROM `projects`'",
                 "'DELETE FROM \"main\".\"project_history\"'", "'DELETE FROM [main] . [jobs]'"):
        assert DELETE_KEPT.search(text), text
    assert not DELETE_KEPT.search("conn.execute('DELETE FROM jobs_old')")
    assert not DELETE_KEPT.search("conn.execute('DELETE FROM main.jobs_old')")
    folder = Path(sessions.__file__).resolve().parent
    every = {}
    for path in sorted(folder.glob('*.py')):
        source = path.read_text(encoding='utf-8')
        assert DELETE_KEPT.search(source) is None, path.name
        every[path.name] = deleted_tables(source, path.stem)
    assert {'statuses', 'ask_answers', 'former_ids'} <= set(every['sessions_store.py'])  # its two loops were read
    for name, tables in every.items():
        assert '?' not in tables and not set(tables) & set(KEPT_TABLES), (name, tables)


# -- commands at later minutes (helpers' cli always runs at NOW) ---------------------------------------------------

ASKED_AT = '2026-10-06T20:00:00Z'  # NOW: the stamp of every command run through cli


def stamp_at(minutes):
    return (NOW + timedelta(minutes=minutes)).strftime('%Y-%m-%dT%H:%M:%SZ')


def at(root, capsys, minutes, *argv, env=None, code=0):
    """A command `minutes` after NOW, so its stamps differ from the setting's."""
    found = sessions.main(list(argv), {'CLAUDE_CONFIG_DIR': str(root), **(env or me(root))},
                          NOW + timedelta(minutes=minutes))
    out = capsys.readouterr().out.strip()
    assert found == code, out
    return out


def export_at(root, capsys, minutes, *flags):
    return json.loads(at(root, capsys, minutes, 'export', '--json', *flags))


def wait_on_ships(root, capsys, job, then, on='ships'):
    """guns's `wait --on ships` (`on`: how it names ships) at NOW; ships's process taken as running (crew's are not
    real)."""
    assert sessions.run_wait(root, me(root), NOW, on, job, then, False, state_of=alive) == 0
    capsys.readouterr()


def stored_status(root, sid=SID_A):
    """The session's status row as stored: (stuck, stuck_on)."""
    conn = store.connect(database(root))
    try:
        row = conn.execute('SELECT stuck, stuck_on FROM statuses JOIN sessions ON sessions.id = statuses.session '
                           'WHERE sessions.conversation_id = ?', (sid,)).fetchone()
    finally:
        conn.close()
    return (row['stuck'], row['stuck_on']) if row is not None else None


# -- waiting_on (D11): the board's own wait rules ------------------------------------------------------------------

def waiting(found):
    return {job['id']: job['waiting_on'] for job in found['jobs']}


def user_item(number, since=ASKED_AT):
    return {'kind': 'user', 'ask': number, 'since': since}


def test_ask_on_blocks(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')  # j1
    new_task(tmp_path, capsys, 'Paint the gun')  # j2, guns's current job: the ask's own job
    run(tmp_path, capsys, 'ask', '--why', 'Which sight first?', '--job', 'j1')
    assert waiting(export(tmp_path, capsys)) == {1: [user_item(1)], 2: []}


def test_ask_on_job_when_no_blocks(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')  # j1, current: the ask's job
    run(tmp_path, capsys, 'status', '--doing', 'Fitting')  # guns's record: an ask takes its current job from it
    run(tmp_path, capsys, 'ask', '--why', 'Which sight first?')
    conn = store.connect(database(tmp_path))
    try:
        assert [tuple(row) for row in conn.execute('SELECT job, blocks FROM asks')] == [(1, None)]
    finally:
        conn.close()
    new_task(tmp_path, capsys, 'Paint the gun')  # j2, now current
    assert waiting(export(tmp_path, capsys)) == {1: [user_item(1)], 2: []}


def test_session_wide_ask_on_current_job(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Paint the hull', env=ships(tmp_path))  # j1, ships's
    run(tmp_path, capsys, 'ask', '--why', 'Which sight first?')  # guns has no job yet: the ask names none
    assert waiting(export(tmp_path, capsys)) == {1: []}  # no current job of guns's: no item, never on ships's
    new_task(tmp_path, capsys, 'Fit the gun')  # j2, guns's current job
    assert waiting(export(tmp_path, capsys)) == {1: [], 2: [user_item(1)]}


def test_later_ask_no_item(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    run(tmp_path, capsys, 'ask', '--why', 'Which sight first?', '--later')
    assert waiting(export(tmp_path, capsys)) == {1: []}


def test_answered_ask_no_item_and_stuck_line_no_item(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    run(tmp_path, capsys, 'status', '--stuck', 'Which sight first?', '--on', 'user')  # files a1 with its words
    assert waiting(export(tmp_path, capsys)) == {1: [user_item(1)]}
    answer(tmp_path)  # relayed, not yet read: the ask and its stuck line wait on guns, never the user
    assert stored_status(tmp_path) == ('Which sight first?', 'user')  # the line still stands
    assert waiting(export(tmp_path, capsys)) == {1: []}


def test_one_item_per_wait(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    wait_on_ships(tmp_path, capsys, 'The hull size', 'Fit the gun')
    assert stored_status(tmp_path) == ('The hull size', SID_B)  # wait wrote a stuck line too: one wait
    assert waiting(export(tmp_path, capsys)) == {1: [{'kind': 'session', 'name': 'ships', 'since': ASKED_AT}]}


def session_item(name):
    return {'kind': 'session', 'name': name, 'since': ASKED_AT}


def test_wait_on_untitled_session_name_null(tmp_path, capsys):
    crew(tmp_path)
    untitled_ships(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    wait_on_ships(tmp_path, capsys, 'The hull size', 'Fit the gun', on=SID_B[:8])
    conn = store.connect(database(tmp_path))
    try:
        assert conn.execute('SELECT on_name FROM waits').fetchone()['on_name'] == SID_B[:8]  # the id's start
    finally:
        conn.close()
    assert waiting(export(tmp_path, capsys)) == {1: [session_item(None)]}  # never an id as a name (D6)


def test_wait_name_is_the_session_rows_name_now(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    wait_on_ships(tmp_path, capsys, 'The hull size', 'Fit the gun')
    edit(tmp_path, ("UPDATE sessions SET name = 'Hull crew' WHERE conversation_id = ?", (SID_B,)))
    assert waiting(export(tmp_path, capsys)) == {1: [session_item('Hull crew')]}  # as a stuck line names it
    edit(tmp_path, ("UPDATE sessions SET name = '' WHERE conversation_id = ?", (SID_B,)))
    assert waiting(export(tmp_path, capsys)) == {1: [session_item(None)]}  # the wait's own on_name never read


def test_stuck_on_unknown_session_name_null(tmp_path, capsys):
    crew(tmp_path)
    run(tmp_path, capsys, 'status', '--doing', 'The hull', env=ships(tmp_path))
    new_task(tmp_path, capsys, 'Fit the gun')
    run(tmp_path, capsys, 'status', '--stuck', 'The hull size', '--on', 'ships')
    edit(tmp_path, ('UPDATE statuses SET stuck_on = ? WHERE stuck_on = ?', (SID_D, SID_B)))  # no row has SID_D
    assert stored_status(tmp_path) == ('The hull size', SID_D)
    assert waiting(export(tmp_path, capsys)) == {1: [session_item(None)]}


@pytest.mark.parametrize('flags', [(), ('--with-text',)])
def test_waiting_item_keys_pinned(tmp_path, capsys, flags):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    run(tmp_path, capsys, 'ask', '--why', 'Which sight first?')
    wait_on_ships(tmp_path, capsys, 'The hull size', 'Fit the gun')
    run(tmp_path, capsys, 'status', '--stuck', 'The tree is busy', '--on', 'blocked')
    items = export(tmp_path, capsys, *flags)['jobs'][0]['waiting_on']
    assert {item['kind']: list(item) for item in items} == WAITING_KIND_KEYS  # ask, name absent on other kinds
    for item in items:
        typed(item, WAITING_TYPES)


@pytest.mark.parametrize('line', ['Which sight first?', 'The sights wait (ask a1)'])
def test_one_item_per_stuck_on_user(tmp_path, capsys, line):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    if line != 'Which sight first?':
        run(tmp_path, capsys, 'ask', '--why', 'Which sight first?')  # a1; a line naming it files none
    run(tmp_path, capsys, 'status', '--stuck', line, '--on', 'user')
    assert waiting(export(tmp_path, capsys)) == {1: [user_item(1)]}


def test_stuck_on_user_with_no_ask_one_item(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    run(tmp_path, capsys, 'status', '--stuck', 'Which sight first?', '--on', 'user')
    edit(tmp_path, ('DELETE FROM asks', ()))  # no ask stands for the line: the line's own item
    assert waiting(export(tmp_path, capsys)) == {1: [user_item(None)]}


def test_stuck_on_session_named_via_former_id(tmp_path, capsys):
    crew(tmp_path)
    run(tmp_path, capsys, 'status', '--doing', 'The hull', env=ships(tmp_path))  # ships's row
    new_task(tmp_path, capsys, 'Fit the gun')
    run(tmp_path, capsys, 'status', '--stuck', 'The hull size', '--on', 'ships')
    edit(tmp_path, ("UPDATE sessions SET name = 'Hull crew', conversation_id = ? WHERE conversation_id = ?",
                    (SID_D, SID_B)),  # ships after a /clear: the line names its former id
         ('INSERT INTO former_ids (conversation_id, session, position) '
          'SELECT ?, id, 0 FROM sessions WHERE conversation_id = ?', (SID_B, SID_D)))
    assert waiting(export(tmp_path, capsys)) == {1: [{'kind': 'session', 'name': 'Hull crew', 'since': ASKED_AT}]}


def test_stuck_blocked_kind(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')  # j1
    new_task(tmp_path, capsys, 'Paint the gun')  # j2, current
    run(tmp_path, capsys, 'status', '--stuck', 'The tree is busy', '--on', 'blocked', '--job', 'j1')
    assert waiting(export(tmp_path, capsys)) == {1: [{'kind': 'blocked', 'since': ASKED_AT}], 2: []}


def test_closed_job_waits_on_nothing(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')  # j1
    new_task(tmp_path, capsys, 'Paint the gun')  # j2, current
    run(tmp_path, capsys, 'ask', '--why', 'Which sight first?', '--job', 'j1')
    run(tmp_path, capsys, 'job', 'j1', 'done')
    assert waiting(export(tmp_path, capsys)) == {1: [], 2: [user_item(1)]}  # its job closed: the current job
    run(tmp_path, capsys, 'job', 'j2', 'done')
    assert waiting(export(tmp_path, capsys)) == {1: [], 2: []}


def test_waiting_order_nulls_first(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')  # j1, current
    wait_on_ships(tmp_path, capsys, 'The hull size', 'Fit the gun')
    at(tmp_path, capsys, 1, 'ask', '--why', 'Which sight first?')  # a1
    at(tmp_path, capsys, 2, 'ask', '--why', 'Paint it red?')  # a2
    at(tmp_path, capsys, 1, 'status', '--stuck', 'The tree is busy', '--on', 'blocked')  # replaces the wait's line
    edit(tmp_path, ("UPDATE waits SET since = ''", ()))
    assert waiting(export(tmp_path, capsys))[1] == [
        {'kind': 'session', 'name': 'ships', 'since': None}, {'kind': 'blocked', 'since': stamp_at(1)},
        user_item(1, stamp_at(1)), user_item(2, stamp_at(2))]


@pytest.mark.parametrize('flags', [(), ('--with-text',)])
def test_ask_and_stuck_text_never_exported(tmp_path, capsys, flags):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    run(tmp_path, capsys, 'ask', '--why', 'Secret question', '--detail', 'Secret options')
    wait_on_ships(tmp_path, capsys, 'Secret wait', 'Secret then')
    run(tmp_path, capsys, 'status', '--stuck', 'Secret line', '--on', 'blocked')
    out = run(tmp_path, capsys, 'export', '--json', *flags)
    assert [item['kind'] for item in json.loads(out)['jobs'][0]['waiting_on']] == ['blocked', 'session', 'user']
    assert 'Secret' not in out


# -- --since (D12): an event filter ---------------------------------------------------------------------------------

def other_stamps(job):
    return [job['created_at'], job['stage_at'], job['closed_at'], job['set_aside'],
            *(step['at'] for step in job['history']), *(item['since'] for item in job['waiting_on'])]


def test_since_as_of_round_trip(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')  # j1
    new_task(tmp_path, capsys, 'Paint the gun')  # j2
    first = export_at(tmp_path, capsys, 1)
    at(tmp_path, capsys, 2, 'job', 'j1', '--stage', 'spec')
    found = export_at(tmp_path, capsys, 3, '--since', first['as_of'])
    assert (found['since'], [job['id'] for job in found['jobs']]) == (first['as_of'], [1])
    assert found['jobs'][0] == by_id(export_at(tmp_path, capsys, 3))[1]  # whole, as the full export shows it


def test_since_history_only_change(tmp_path, capsys):
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')  # j1
    new_task(tmp_path, capsys, 'Paint the gun')  # j2
    edit(tmp_path, ("INSERT INTO job_history (job, stage, at, by, note) VALUES (2, 'intake', ?, 'command', '')",
                    (stamp_at(2),)))
    found = export_at(tmp_path, capsys, 3, '--since', stamp_at(1))
    assert [job['id'] for job in found['jobs']] == [2]
    job = found['jobs'][0]
    assert [stamp for stamp in [job['created_at'], job['stage_at'], job['closed_at'], job['set_aside']]
            if stamp is not None and stamp >= stamp_at(1)] == []  # its history alone


def test_since_set_aside(tmp_path, capsys):
    crew(tmp_path)
    for title in ('Fit the gun', 'Paint the gun', 'Load the gun'):
        new_task(tmp_path, capsys, title)  # j1-j3; j3 current
    at(tmp_path, capsys, 2, 'job', 'j1', 'current')  # j3 set aside
    jobs = by_id(export_at(tmp_path, capsys, 3, '--since', stamp_at(1)))
    assert 2 not in jobs and jobs[3]['set_aside'] == stamp_at(2)
    assert [stamp for stamp in other_stamps(jobs[3]) if stamp is not None and stamp >= stamp_at(1)] == [stamp_at(2)]


def test_since_title_edit_included_by_its_history_entry(tmp_path, capsys):
    # j478 F3: a retitle writes history `retitled from "<old>"`, stamped: an event (D12), no longer a bare edit
    crew(tmp_path)
    new_task(tmp_path, capsys, 'Fit the gun')
    at(tmp_path, capsys, 2, 'job', 'j1', '--title', 'Fit the big gun')
    (job,) = export_at(tmp_path, capsys, 3, '--since', stamp_at(1))['jobs']
    assert job['title'] == 'Fit the big gun' and (job['history'][-1]['at'], job['history'][-1]['by']) == (stamp_at(2),
                                                                                                   'session')
    assert export_at(tmp_path, capsys, 3)['jobs'][0]['title'] == 'Fit the big gun'


def test_since_every_project_listed(tmp_path, capsys):
    linked_setting(tmp_path, capsys)
    new_project(tmp_path, capsys, name='Fleet')  # p2
    found = export_at(tmp_path, capsys, 3, '--since', stamp_at(1))
    assert found['jobs'] == []
    assert found['projects'] == export_at(tmp_path, capsys, 3)['projects']  # every project, whole
    assert [shown['id'] for shown in found['projects']] == [1, 2]
    only = export_at(tmp_path, capsys, 3, '--since', stamp_at(1), '--project', 'p2')
    assert [shown['id'] for shown in only['projects']] == [2]


def test_since_future_empty_jobs(tmp_path, capsys):
    linked_setting(tmp_path, capsys)
    found = export(tmp_path, capsys, '--since', '2099-01-01T00:00:00Z')
    assert (found['jobs'], [shown['id'] for shown in found['projects']]) == ([], [1])


def test_since_ignores_empty_and_malformed_stored_stamps(tmp_path, capsys):
    crew(tmp_path)
    for title in ('Fit the gun', 'Paint the gun', 'Load the gun'):
        new_task(tmp_path, capsys, title)  # j1-j3; j3 current
    wait_on_ships(tmp_path, capsys, 'The hull size', 'Load the gun')  # on j3
    late = '2099-01-01 00:00:00'  # after any --since as text, but no stamp
    edit(tmp_path, ("UPDATE jobs SET created_at = '', stage_at = NULL WHERE id = 1", ()),
         ("UPDATE job_history SET at = 'zzzz' WHERE job = 1", ()),
         ('UPDATE jobs SET set_aside = ? WHERE id = 2', (late,)),
         ("UPDATE job_history SET at = '2099-01-01T00:00:00z' WHERE job = 2", ()),
         ('UPDATE jobs SET created_at = ?, stage_at = ? WHERE id = 3', (late, late)),
         ('UPDATE job_history SET at = ? WHERE job = 3', (late,)),
         ("UPDATE waits SET since = 'zzzz'", ()))
    assert export_at(tmp_path, capsys, 3, '--since', stamp_at(1))['jobs'] == []
    assert [item['since'] for item in by_id(export_at(tmp_path, capsys, 3))[3]['waiting_on']] == [None]


# -- --project (D13) -----------------------------------------------------------------------------------------------

def test_project_filters_jobs(tmp_path, capsys):
    linked_setting(tmp_path, capsys)  # p1: j1-j3; j4 in no project
    new_project(tmp_path, capsys, name='Fleet')  # p2
    new_task(tmp_path, capsys, 'Ship it')  # j5
    run(tmp_path, capsys, 'job', '--project', 'p2', '--phase', 'build')
    found = export(tmp_path, capsys, '--project', 'p1')
    assert (found['project'], [shown['id'] for shown in found['projects']]) == (1, [1])
    assert [job['id'] for job in found['jobs']] == [1, 2, 3]
    assert found['projects'][0] == export(tmp_path, capsys)['projects'][0]


def test_filtered_export_keeps_targets_outside_it(tmp_path, capsys):
    linked_setting(tmp_path, capsys)  # guns's j4 in no project
    new_task(tmp_path, capsys, 'Fit the rule')  # j5
    run(tmp_path, capsys, 'job', '--project', 'p1', '--phase', 'build')
    run(tmp_path, capsys, 'job', 'j5', '--after', 'j4')
    new_task(tmp_path, capsys, 'Fit the rule twice')  # j6
    run(tmp_path, capsys, 'job', '--project', 'p1', '--phase', 'build')
    at(tmp_path, capsys, 2, 'job', 'j6', '--merge', 'j4')
    jobs = by_id(export(tmp_path, capsys, '--project', 'p1'))
    assert 4 not in jobs and (jobs[5]['after'], jobs[6]['merged_into']) == ([4], 4)
    only = by_id(export_at(tmp_path, capsys, 3, '--since', stamp_at(1), '--project', 'p1'))
    assert 4 not in only and only[6]['merged_into'] == 4  # (j5, set aside again by the merge, is listed too)


# -- export.md (D15): the schema page names every key and points back ---------------------------------------------

SKILL_DIR = Path(__file__).resolve().parent.parent / 'skill'
WAITING_KEYS = ['kind', 'ask', 'name', 'since']  # waiting_on items (D11): each kind has some of them


def test_export_md_names_every_key():
    page = (SKILL_DIR / 'export.md').read_text(encoding='utf-8')
    keys = [*TOP_KEYS, *PROJECT_KEYS, *PROJECT_TEXT_KEYS, *PHASE_KEYS, *PROJECT_HISTORY_KEYS, 'change', *JOB_KEYS,
            *JOB_TEXT_KEYS, *JOB_HISTORY_KEYS, 'note', *WAITING_KEYS, 'error']
    assert [key for key in keys if f'`{key}`' not in page] == []
    values = [*STAGES, *PHASES, *STATES, *ORIGINS, *JOB_CLOSED, *JOB_HISTORY_BY, *PROJECT_HISTORY_BY,
              'user', 'session', 'blocked']
    assert [value for value in values if value not in page] == []
    assert DATES_RULE in ' '.join(page.split())  # quoted exactly, whatever the wrapping


def test_export_md_tables_list_each_objects_keys_in_order():
    page = (SKILL_DIR / 'export.md').read_text(encoding='utf-8')
    tables, rows = [], []
    for line in [*page.split(NL), '']:
        key = re.match('[|] `([a-z_]+)` [|]', line)
        if key is not None:
            rows.append(key.group(1))
        elif rows:
            tables, rows = [*tables, rows], []
    assert tables == [TOP_KEYS, PROJECT_KEYS + PROJECT_TEXT_KEYS, PHASE_KEYS, PROJECT_HISTORY_KEYS + ['change'],
                      JOB_KEYS + JOB_TEXT_KEYS, JOB_HISTORY_KEYS + ['note'], WAITING_KEYS, MERGE_KEYS,
                      MERGE_COUNT_KEYS, MERGE_SOURCE_KEYS + MERGE_SOURCE_TEXT_KEYS, MERGED_SESSION_KEYS,
                      NOTE_KEYS + TITLE_TEXT_KEYS, LINK_KEYS, REFUSED_KEYS + TITLE_TEXT_KEYS]


def test_export_md_lf_endings_and_width():
    raw = (SKILL_DIR / 'export.md').read_bytes()
    assert b'\r' not in raw
    assert [line for line in raw.decode('utf-8').split(NL) if len(line) > 120 and not line.startswith('|')] == []


def test_projects_md_points_to_export():
    projects = (SKILL_DIR / 'projects.md').read_text(encoding='utf-8')
    assert 'Outside readers: `sessions.py export --json`; contract in export.md.' in projects
