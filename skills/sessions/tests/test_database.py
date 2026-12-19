"""Tests for sessions.py on its database (spec 2026-10-15 stage 1a): the JSON files read until the first write
imports them; one transaction per command; busy, damaged and newer databases."""
import json
import sqlite3

import pytest

import sessions_store as store
from helpers import (SID_A, SID_B, SID_C, START, add, cli, crew, jsonl, message_file, project, put_file, put_json_file,
                     read_file, request, sessions, title, write_record, write_transcript)


def db(root):
    return project(root) / '.claude' / 'session-roles' / store.DB_NAME


def guns(root):
    write_record(root, 100, SID_A)
    write_transcript(root, SID_A, jsonl(title(SID_A, 'guns')))


def refuse(conn):
    raise store.StoreBusy(conn.path, 'database is locked')


def test_a_project_without_a_database_is_read_from_its_files(tmp_path):
    put_json_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships')])
    files = sessions.load_session_files(project(tmp_path))
    assert files[SID_A].note == 'Weapons.' and len(files[SID_A].backlog) == 1
    assert not db(tmp_path).exists()


def test_the_first_write_imports_every_record_and_moves_the_files_aside(tmp_path):
    guns(tmp_path)
    put_json_file(tmp_path, SID_A, 'Weapons.', pid=100, procStart=str(START + 100),
                  backlog=[request(SID_B, 'ships', job='one'), request(SID_B, 'ships', job='two')])
    put_json_file(tmp_path, SID_C, 'Terrain.', queueDone=[3])
    roles = project(tmp_path) / '.claude' / 'session-roles'
    (roles / '_coordinator.json').write_text(json.dumps({
        'holder': SID_C, 'holderPid': 102, 'holderProcStart': None, 'since': '2026-10-08T21:00:00Z', 'queueLast': 4,
        'queue': {SID_A: {'name': 'guns', 'items': [{'id': 3, 'job': 'done one', 'text': '', 'queued': 't'},
                                                    {'id': 4, 'job': 'open one', 'text': '', 'queued': 't'}]}}}),
        encoding='utf-8')
    assert cli(tmp_path, 'status', '--doing', 'Guns', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    assert [entry['job'] for entry in read_file(tmp_path)['backlog']] == ['one', 'two']
    assert read_file(tmp_path)['status']['doing'] == 'Guns'
    assert read_file(tmp_path, SID_C)['queueDone'] == [3]
    queue = sessions.load_coordinator(project(tmp_path)).data['queue']
    assert [entry['id'] for entry in queue[SID_A]['items']] == [4]
    moved = sorted(path.name for path in next(roles.glob('imported-*')).iterdir())
    assert moved == sorted(['_coordinator.json', f'{SID_A}.json', f'{SID_C}.json'])
    conn = store.connect(db(tmp_path), read_only=True)
    assert store.last_job_id(conn) >= 4  # backlog entries' ids come after every queue id ever given
    conn.close()


def test_a_file_that_is_not_a_record_is_skipped_and_named(tmp_path, capsys):
    guns(tmp_path)
    put_json_file(tmp_path, SID_A, 'Weapons.', pid=100, procStart=str(START + 100))
    roles = project(tmp_path) / '.claude' / 'session-roles'
    (roles / 'broken.json').write_text('{not json', encoding='utf-8')
    cli(tmp_path, 'status', '--doing', 'Guns', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
    assert 'broken.json' in capsys.readouterr().err
    conn = store.connect(db(tmp_path), read_only=True)
    assert store.get_setting(conn, 'import_skipped') == ['broken.json']
    conn.close()


def test_migrate_dry_run_counts_and_writes_nothing(tmp_path, capsys):
    guns(tmp_path)
    put_json_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships')])
    assert cli(tmp_path, 'migrate', '--dry-run', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    said = capsys.readouterr().out
    assert 'Would import: 1 session' in said and '1 backlog entry' in said
    assert not db(tmp_path).exists()


def test_migrate_imports_now(tmp_path, capsys):
    guns(tmp_path)
    put_json_file(tmp_path, SID_A, 'Weapons.')
    assert cli(tmp_path, 'migrate', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    assert db(tmp_path).exists() and read_file(tmp_path)['note'] == 'Weapons.'
    assert cli(tmp_path, 'migrate', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    assert 'nothing to import' in capsys.readouterr().out


def test_board_json_reads_without_importing(tmp_path, capsys):
    guns(tmp_path)
    put_json_file(tmp_path, SID_A, 'Weapons.')
    cli(tmp_path, 'board', '--json', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
    json.loads(capsys.readouterr().out)  # one JSON document
    assert not db(tmp_path).exists()


def test_a_busy_database_refuses_with_the_busy_line(tmp_path, capsys, monkeypatch):
    guns(tmp_path)
    put_json_file(tmp_path, SID_A, 'Weapons.', pid=100, procStart=str(START + 100))
    cli(tmp_path, 'status', '--doing', 'one', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
    capsys.readouterr()
    monkeypatch.setattr(store, 'BUSY_SECONDS', 0.1)
    holder = store.connect(db(tmp_path))
    store.begin_write(holder)
    try:
        assert cli(tmp_path, 'status', '--doing', 'two', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 2
    finally:
        store.rollback(holder)
        holder.close()
    assert capsys.readouterr().out.strip() == sessions.BUSY
    assert read_file(tmp_path)['status']['doing'] == 'one'


def test_a_damaged_database_says_tell_the_user_and_never_says_copy(tmp_path, capsys):
    guns(tmp_path)
    path = db(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'not a database at all, just bytes' * 8)
    (path.parent / 'backup').mkdir()
    (path.parent / 'backup' / 'sessions-2026-10-14.db').write_bytes(b'')
    assert cli(tmp_path, 'status', '--doing', 'x', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 1
    said = capsys.readouterr().out
    assert 'is damaged' in said and 'tell the user' in said and 'sessions-2026-10-14.db' in said
    assert 'copy' not in said.lower()


def test_a_newer_database_is_refused(tmp_path, capsys):
    guns(tmp_path)
    conn = store.connect(db(tmp_path))
    conn.execute(f'PRAGMA user_version = {store.SCHEMA_VERSION + 1}')
    conn.close()
    assert cli(tmp_path, 'status', '--doing', 'x', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 1
    assert 'newer than sessions.py' in capsys.readouterr().out


def test_refusal_keeps_what_was_written(tmp_path):
    folder = project(tmp_path)

    def run():
        sessions._claim(folder)
        sessions.write_session_file(folder, sessions._payload(None, SID_A) | {'note': 'kept'})
        raise sessions.Refusal('no')

    with pytest.raises(sessions.Refusal):
        sessions._in_scope(run)
    assert read_file(tmp_path)['note'] == 'kept'


def test_an_error_rolls_back_and_says_nothing_was_done(tmp_path, capsys):
    # Review I2: what the command printed before the error described a write the rollback undid.
    folder = project(tmp_path)
    sessions.write_session_file(folder, sessions._payload(None, SID_A) | {'note': 'before'})

    def run():
        sessions._claim(folder)
        sessions.write_session_file(folder, sessions._payload(None, SID_A) | {'note': 'after'})
        print('Saved.')
        raise RuntimeError('a bug')

    with pytest.raises(RuntimeError):
        sessions._in_scope(run)
    assert read_file(tmp_path)['note'] == 'before'
    assert 'Saved.' not in capsys.readouterr().out


def test_commit_failure_drops_the_output(tmp_path, capsys, monkeypatch):
    folder = project(tmp_path)

    def run():
        sessions._claim(folder)
        sessions.write_session_file(folder, sessions._payload(None, SID_A) | {'note': 'x'})
        print('Saved.')
        return 0

    monkeypatch.setattr(store, 'commit', refuse)
    with pytest.raises(store.StoreBusy):
        sessions._in_scope(run)
    assert 'Saved.' not in capsys.readouterr().out


def test_a_refused_commit_keeps_the_handover_message_file(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    path = message_file(tmp_path, 'The whole message.')
    monkeypatch.setattr(store, 'commit', refuse)
    assert cli(tmp_path, 'backlog', 'add', '--from', 'ships', '--job', 'Fit the gun', '--work',
               '--text-file', str(path),
               CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 2
    assert capsys.readouterr().out.strip() == sessions.BUSY
    assert path.exists()


def test_a_backlog_listing_never_waits_on_the_write_lock(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    add(tmp_path, SID_B)
    capsys.readouterr()
    monkeypatch.setattr(store, 'BUSY_SECONDS', 0.1)
    holder = store.connect(db(tmp_path))
    store.begin_write(holder)
    try:
        listed = cli(tmp_path, 'backlog', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
    finally:
        store.rollback(holder)
        holder.close()
    assert listed == 0 and 'Fit the gun' in capsys.readouterr().out


def test_a_command_reads_and_writes_its_project_through_one_transaction(tmp_path, monkeypatch):
    # Review M4: a read outside the command's transaction would open a connection of its own.
    crew(tmp_path)
    add(tmp_path, SID_B)  # direct call: its own short transaction
    opened, connect = [], store.connect
    monkeypatch.setattr(store, 'connect', lambda path, *args, **kwargs: opened.append(path) or connect(
        path, *args, **kwargs))
    assert cli(tmp_path, 'backlog', 'done', 'j1', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    assert opened == [db(tmp_path)]
    assert read_file(tmp_path)['backlog'] == []


def test_backup_copies_the_database_to_its_backup_folder(tmp_path, capsys):
    guns(tmp_path)
    assert cli(tmp_path, 'backup', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    assert capsys.readouterr().out == 'No sessions database yet: nothing to back up.\n'
    put_file(tmp_path, SID_A, 'Weapons.')
    assert cli(tmp_path, 'backup', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    [copy] = (db(tmp_path).parent / 'backup').iterdir()
    assert capsys.readouterr().out == f'Backed up to {copy.as_posix()}.\n'
    conn = store.connect(copy, read_only=True)
    assert [data['note'] for data in store.read_sessions(conn)] == ['Weapons.']
    conn.close()


def test_backup_of_a_database_never_filled_copies_nothing(tmp_path, capsys):
    # Review M5: an empty file (a first write that never committed) is no database to keep.
    guns(tmp_path)
    db(tmp_path).parent.mkdir(parents=True, exist_ok=True)
    db(tmp_path).write_bytes(b'')
    assert cli(tmp_path, 'backup', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    assert capsys.readouterr().out == 'No sessions database yet: nothing to back up.\n'
    assert not (db(tmp_path).parent / 'backup').exists()


ASK = {'id': 3, 'run': '', 'why': 'Which way?', 'at': '2026-10-06T20:00:00Z'}


def rewrite(root, payload):
    sessions.write_session_file(project(root), payload)


def test_schema_9_upgrade_keeps_asks_and_adds_remote_fields(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', asks=[ASK], askLast=3)
    with sessions._writing(project(tmp_path)) as conn:  # back to version 8: the asks table without the new columns
        conn.execute('DROP TABLE IF EXISTS ask_answers')
        conn.execute('DROP TABLE asks')
        conn.execute("CREATE TABLE asks (session INTEGER NOT NULL REFERENCES sessions(id), id INTEGER NOT NULL, "
                     "run TEXT NOT NULL, why TEXT NOT NULL, at TEXT NOT NULL, job INTEGER, "
                     "turn INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (session, id))")
        conn.execute("INSERT INTO asks (session, id, run, why, at) SELECT id, 3, '', 'Which way?', "
                     "'2026-10-06T20:00:00Z' FROM sessions WHERE conversation_id = ?", (SID_A,))
        conn.execute('ALTER TABLE projects DROP COLUMN rank')
        conn.execute('ALTER TABLE jobs DROP COLUMN model')
        conn.execute('ALTER TABLE jobs DROP COLUMN effort')
        conn.execute('PRAGMA user_version = 8')
    [item] = sessions.load_session_files(project(tmp_path))[SID_A].asks  # the read upgrades first
    assert (item.id, item.why, item.detail, item.at_pc) == (3, 'Which way?', '', False)
    with sessions._writing(project(tmp_path)) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
        assert conn.execute('SELECT COUNT(*) FROM ask_answers').fetchone()[0] == 0


def test_ask_detail_and_at_pc_survive_the_sessions_own_write(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', asks=[{**ASK, 'detail': 'A: x\nB: y', 'atPc': True}], askLast=3)
    first = read_file(tmp_path)['asks']
    assert first == [{**ASK, 'detail': 'A: x\nB: y', 'atPc': True}]
    rewrite(tmp_path, {**read_file(tmp_path), 'asks': first})
    assert read_file(tmp_path)['asks'] == first
    [item] = sessions.load_session_files(project(tmp_path))[SID_A].asks
    assert (item.detail, item.at_pc) == ('A: x\nB: y', True)


def test_an_answer_survives_a_payload_write_until_its_ask_goes(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', asks=[ASK], askLast=3)
    with sessions._writing(project(tmp_path)) as conn:
        store.put_answer(conn, SID_A, 3, 'Left.', '2026-10-06T20:05:00Z', SID_C)
    assert read_file(tmp_path)['asks'][0]['answer'] == 'Left.'
    assert read_file(tmp_path)['asks'][0]['answeredAt'] == '2026-10-06T20:05:00Z'
    rewrite(tmp_path, {**read_file(tmp_path), 'note': 'Weapons, again.'})  # the session's own write, ask still held
    assert read_file(tmp_path)['asks'][0]['answer'] == 'Left.'
    [item] = sessions.load_session_files(project(tmp_path))[SID_A].asks
    assert (item.answer, item.answered_at) == ('Left.', '2026-10-06T20:05:00Z')
    rewrite(tmp_path, {**read_file(tmp_path), 'asks': []})
    with sessions._writing(project(tmp_path)) as conn:
        assert conn.execute('SELECT COUNT(*) FROM ask_answers').fetchone()[0] == 0


def test_an_answer_can_be_replaced_and_dropped_and_a_forgotten_session_loses_it(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', asks=[ASK], askLast=3)
    with sessions._writing(project(tmp_path)) as conn:
        store.put_answer(conn, SID_A, 3, 'Left.', '2026-10-06T20:05:00Z', SID_C)
        store.put_answer(conn, SID_A, 3, 'Right.', '2026-10-06T20:06:00Z', SID_C)
        assert [tuple(row) for row in conn.execute('SELECT text, at FROM ask_answers')] == [
            ('Right.', '2026-10-06T20:06:00Z')]
        store.drop_answer(conn, SID_A, 3)
        assert conn.execute('SELECT COUNT(*) FROM ask_answers').fetchone()[0] == 0
        store.put_answer(conn, SID_A, 3, 'Left.', '2026-10-06T20:05:00Z', SID_C)
        store.forget_session(conn, SID_A, '2026-10-06T20:07:00Z')
        assert conn.execute('SELECT COUNT(*) FROM ask_answers').fetchone()[0] == 0


def test_at_pc_is_set_on_an_ask_and_says_when_there_is_none(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', asks=[ASK], askLast=3)
    with sessions._writing(project(tmp_path)) as conn:
        assert store.set_at_pc(conn, SID_A, 3) is True
        assert store.set_at_pc(conn, SID_A, 9) is False
        assert store.set_at_pc(conn, SID_B, 3) is False
    assert read_file(tmp_path)['asks'][0]['atPc'] is True


def test_add_ask_stores_detail_and_at_pc(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    with sessions._writing(project(tmp_path)) as conn:
        assert store.add_ask(conn, SID_A, {'why': 'Which?', 'at': '2026-10-06T20:00:00Z', 'detail': 'A: x',
                                           'atPc': True}) == 1
    assert read_file(tmp_path)['asks'] == [{'id': 1, 'run': '', 'why': 'Which?', 'at': '2026-10-06T20:00:00Z',
                                            'detail': 'A: x', 'atPc': True}]


def test_ask_ids_continue_past_every_id_the_project_holds_or_held(tmp_path):
    """d111: one past the highest id any session holds (an old duplicate pair too) or held (a dropped ask's, in
    ask_last): a bare a<N> then names one ask, and no number is given twice."""
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', asks=[ASK], askLast=3)
    put_file(tmp_path, SID_B, 'Ships.', asks=[ASK, {**ASK, 'id': 7, 'why': 'Hull?'}])  # a3 twice: kept as is
    put_file(tmp_path, SID_C, 'Terrain.', askLast=9)  # a9 dropped
    with sessions._writing(project(tmp_path)) as conn:
        assert store.last_ask_id(conn) == 9
        assert store.add_ask(conn, SID_A, {'why': 'Which?', 'at': '2026-10-06T20:00:00Z'}) == 10
        assert store.add_ask(conn, SID_B, {'why': 'Paint?', 'at': '2026-10-06T20:00:00Z'}) == 11
    assert [item['id'] for item in read_file(tmp_path, SID_A)['asks']] == [3, 10]
    assert [item['id'] for item in read_file(tmp_path, SID_B)['asks']] == [3, 7, 11]


def test_ask_id_allocation_and_insert_are_one_transaction(tmp_path, monkeypatch):
    """d111: the id is read and the ask written under one write lock, so a second writer waits and gets the next id;
    a write rolled back gives no id away."""
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    put_file(tmp_path, SID_B, 'Ships.')
    monkeypatch.setattr(store, 'BUSY_SECONDS', 0.1)
    second = store.connect(db(tmp_path))
    try:
        with sessions._writing(project(tmp_path)) as conn:
            assert store.add_ask(conn, SID_A, {'why': 'Which?', 'at': '2026-10-06T20:00:00Z'}) == 1
            with pytest.raises(store.StoreBusy):
                store.begin_write(second)
        store.begin_write(second)
        assert store.add_ask(second, SID_B, {'why': 'Paint?', 'at': '2026-10-06T20:00:00Z'}) == 2
        store.rollback(second)
        store.begin_write(second)
        assert store.add_ask(second, SID_B, {'why': 'Paint?', 'at': '2026-10-06T20:00:00Z'}) == 2
        store.commit(second)
    finally:
        second.close()


def test_free_text_is_stripped_and_refuses_empty_long_and_control_characters():
    from sessions_ask_items import free_text
    assert free_text('detail', '  A: x\nB: y  ') == 'A: x\nB: y'
    for bad in ('', '   ', 'x' * (sessions.RUN_MAX + 1), 'a\tb', 'a\rb', 'a\x00b'):
        with pytest.raises(sessions.Refusal) as raised:
            free_text('detail', bad)
        assert raised.value.args[0].startswith(f'detail must be 1-{sessions.RUN_MAX} characters')
    assert free_text('detail', 'x' * sessions.RUN_MAX) == 'x' * sessions.RUN_MAX


# Schema 17 (j58 T1): jobs rebuilt by its own columns, origin `external`, the clear columns, externals and outbox.
# Version 16's jobs by hand: today's create makes 17, and a dropped column cannot give the old origin CHECK back.
V16_JOBS = """CREATE TABLE jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner INTEGER NOT NULL REFERENCES sessions(id),
        title TEXT NOT NULL, text TEXT NOT NULL,
        origin TEXT NOT NULL CHECK (origin IN ('handover', 'queued', 'request', 'log', 'next')),
        origin_from INTEGER REFERENCES sessions(id), origin_id TEXT, origin_name TEXT NOT NULL DEFAULT '',
        owner_name TEXT,
        created_at TEXT NOT NULL, closed_at TEXT,
        closed_how TEXT CHECK (closed_how IN ('done', 'dropped', 'merged')),
        backlog_order INTEGER,
        stage TEXT NOT NULL DEFAULT 'intake' CHECK (stage IN
            ('intake', 'spec', 'plan', 'build', 'review', 'gates', 'done')),
        stage_at TEXT, current INTEGER NOT NULL DEFAULT 0, set_aside TEXT,
        plan_file TEXT, plan_task INTEGER, plan_done INTEGER, plan_total INTEGER,
        next_rank INTEGER,
        CHECK (next_rank IS NULL OR (current = 0 AND closed_at IS NULL)))"""
V16_JOB_STEPS = (  # the ALTERs of schemas 5 and 11, then the indexes, verbatim from the store
    *(statement for statement in (*store._PROJECTS, *store._JOB_AGENT_LEVEL)
      if statement.startswith('ALTER TABLE jobs')),
    *store._JOB_INDEXES,
    *(statement for statement in store._PROJECTS if statement.startswith('CREATE INDEX jobs_project')))
V16_ROWS = (  # listed next, current, closed: project, phase, model and effort set
    {'id': 5, 'title': 'Fit the gun', 'text': 'The whole message.', 'origin': 'next',
     'created_at': '2026-11-02T10:00:00Z', 'stage': 'plan', 'stage_at': '2026-11-03T10:00:00Z',
     'plan_file': 'docs/gun-plan.md', 'plan_task': 2, 'plan_done': 1, 'plan_total': 4, 'next_rank': 1, 'project': 3,
     'phase': 'build', 'model': 'opus', 'effort': 'xhigh'},
    {'id': 9, 'title': 'Paint the hull', 'text': 'Grey.', 'origin': 'handover', 'origin_id': 'm7',
     'origin_name': 'ships', 'owner_name': 'guns', 'created_at': '2026-11-04T10:00:00Z', 'backlog_order': 2,
     'stage': 'build', 'stage_at': '2026-11-05T10:00:00Z', 'current': 1, 'project': 3, 'phase': 'design',
     'model': 'sonnet', 'effort': 'high'},
    {'id': 12, 'title': 'Old map', 'text': 'Done.', 'origin': 'request', 'created_at': '2026-11-01T10:00:00Z',
     'closed_at': '2026-11-06T10:00:00Z', 'closed_how': 'done', 'stage': 'done', 'stage_at': '2026-11-06T10:00:00Z',
     'set_aside': '2026-11-05T09:00:00Z', 'model': 'haiku', 'effort': 'medium'})


def v16_database(root):
    """The project's database at version 16, three jobs in it, and rows in each table naming jobs(id)."""
    put_file(root, SID_A, 'Weapons.')
    with sessions._writing(project(root)) as conn:
        owner = store.key_of(conn, SID_A)
        conn.execute("INSERT INTO projects (id, name, start, created_at) VALUES (3, 'Fleet', '2026-11-01', "
                     "'2026-11-01T09:00:00Z')")
        for table in ('jobs', 'externals', 'outbox', 'merged_sessions', 'merges'):
            conn.execute(f'DROP TABLE IF EXISTS {table}')
        for statement in (V16_JOBS, *V16_JOB_STEPS):
            conn.execute(statement)
        for row in V16_ROWS:
            values = {'owner': owner, **row}
            conn.execute(f'INSERT INTO jobs ({", ".join(values)}) VALUES ({", ".join("?" * len(values))})',
                         tuple(values.values()))
        conn.execute('UPDATE jobs SET origin_from = owner WHERE id = 9')
        conn.execute("INSERT INTO job_history (job, stage, at, by, note) VALUES (5, 'plan', '2026-11-03T10:00:00Z', "
                     "'session', ''), (9, 'build', '2026-11-05T10:00:00Z', 'mod', 'picked up')")
        conn.execute('INSERT INTO job_after (job, after) VALUES (5, 9)')
        conn.execute("INSERT INTO job_facts (job, kind, value, at) VALUES (9, 'committed', 'abc1234', "
                     "'2026-11-05T11:00:00Z')")
        store.raise_job_sequence(conn, 40)
        conn.execute('PRAGMA user_version = 16')


AFTER_17 = ['cleared_at', 'cleared_by', 'prefer_harness', 'prefer_model']  # jobs columns a v16 store lacks: 17's, then 23's


def fresh_database(root):
    conn = store.connect(root / 'fresh' / store.DB_NAME)
    store.begin_write(conn)
    store.create(conn)
    store.commit(conn)
    return conn


def columns(conn, table='jobs'):
    return [row['name'] for row in conn.execute(f'PRAGMA table_info({table})')]


def jobs_of(conn):
    return [dict(row) for row in conn.execute('SELECT * FROM jobs ORDER BY id')]


def naming_jobs(conn):
    return {table: [tuple(row) for row in conn.execute(f'SELECT * FROM {table} ORDER BY rowid')]
            for table in ('job_history', 'job_after', 'job_facts')}


def schema_of(conn):
    return [tuple(row) for row in conn.execute(
        "SELECT type, name, sql FROM sqlite_master WHERE tbl_name IN ('jobs', 'externals', 'outbox') ORDER BY name")]


def test_upgrade_16_to_17_keeps_every_job_row_and_column(tmp_path):
    v16_database(tmp_path)
    old = store.connect(db(tmp_path), read_only=True)
    try:
        old_columns, old_jobs, old_naming = columns(old), jobs_of(old), naming_jobs(old)
    finally:
        old.close()
    assert old_columns[-4:] == ['project', 'phase', 'model', 'effort'] and len(old_jobs) == 3
    with sessions._writing(project(tmp_path)) as conn:  # current code: brought forward first
        assert conn.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
        assert columns(conn) == old_columns + AFTER_17
        assert [{name: job[name] for name in old_columns} for job in jobs_of(conn)] == old_jobs
        assert {tuple(job[name] for name in AFTER_17) for job in jobs_of(conn)} == {(None,) * len(AFTER_17)}
        assert naming_jobs(conn) == old_naming and store.last_job_id(conn) == 40  # ids and their sequence kept
        assert {'jobs_open', 'jobs_current', 'jobs_project'} <= {
            row['name'] for row in conn.execute('PRAGMA index_list(jobs)')}
        upgraded_columns, upgraded_schema = columns(conn), schema_of(conn)
    fresh = fresh_database(tmp_path)
    try:
        assert columns(fresh) == upgraded_columns
        assert schema_of(fresh) == upgraded_schema  # same table text, CHECKs and indexes either way
    finally:
        fresh.close()


def test_upgrade_16_to_17_refuses_a_column_it_has_no_place_for(tmp_path):
    # ledger T1-M1: the rebuild would lose a hand-added jobs column: refused before the drop, the upgrade rolled back
    v16_database(tmp_path)
    conn = store.connect(db(tmp_path))
    try:
        conn.execute('ALTER TABLE jobs ADD COLUMN hand_note TEXT')
        store.begin_write(conn)
        with pytest.raises(store.StoreDamaged, match='hand_note'):
            store.upgrade(conn, 16)
        store.rollback(conn)
        assert columns(conn)[-1] == 'hand_note' and len(jobs_of(conn)) == 3
        assert conn.execute('PRAGMA user_version').fetchone()[0] == 16
        assert 'jobs_v17' not in {row['name'] for row in conn.execute('SELECT name FROM sqlite_master')}
    finally:
        conn.close()


def test_upgrade_under_a_concurrent_reader(tmp_path):
    v16_database(tmp_path)
    other = store.connect(db(tmp_path), read_only=True)  # another reader, open across the upgrade between reads
    try:
        assert 'cleared_at' not in columns(other) and other.execute('SELECT COUNT(*) FROM jobs').fetchone()[0] == 3
        with sessions._reading(project(tmp_path)) as conn:  # a read meeting version 16 upgrades first
            assert conn.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
            assert [row['id'] for row in conn.execute('SELECT id FROM jobs ORDER BY id')] == [5, 9, 12]
            assert columns(conn)[-len(AFTER_17):] == AFTER_17
        assert columns(other)[-len(AFTER_17):] == AFTER_17  # its next read sees the new schema
        assert [row['id'] for row in other.execute('SELECT id FROM jobs ORDER BY id')] == [5, 9, 12]
    finally:
        other.close()


def add_job(conn, origin, cleared_by=None):
    conn.execute("INSERT INTO jobs (owner, title, text, origin, origin_name, created_at, cleared_by) VALUES "
                 "(1, 'Check the build', 'From another harness.', ?, 'codex', '2026-11-25T10:00:00Z', ?)",
                 (origin, cleared_by))


def test_external_origin_accepted_after_upgrade_and_on_create(tmp_path):
    v16_database(tmp_path)
    fresh = fresh_database(tmp_path)
    try:
        with sessions._writing(project(tmp_path)) as upgraded:
            for conn in (upgraded, fresh):
                add_job(conn, 'external')
                assert conn.execute('SELECT origin FROM jobs ORDER BY id DESC').fetchone()[0] == 'external'
                with pytest.raises(sqlite3.IntegrityError):
                    add_job(conn, 'elsewhere')  # the CHECK is kept, one word wider
    finally:
        fresh.close()


def test_cleared_by_takes_only_the_coordinator(tmp_path):
    fresh = fresh_database(tmp_path)
    try:
        add_job(fresh, 'external', 'coordinator')
        with pytest.raises(sqlite3.IntegrityError):
            add_job(fresh, 'external', 'session')
    finally:
        fresh.close()


def test_externals_and_outbox_tables_exist(tmp_path):
    v16_database(tmp_path)
    fresh = fresh_database(tmp_path)
    try:
        with sessions._reading(project(tmp_path)) as upgraded:
            for conn in (upgraded, fresh):
                assert columns(conn, 'externals') == ['name', 'added_at']
                assert columns(conn, 'outbox') == ['id', 'to_name', 'from_session', 'from_name', 'text', 'created_at',
                                                   'read_at']
        fresh.execute("INSERT INTO externals (name, added_at) VALUES ('codex', '2026-11-25T10:00:00Z')")
        with pytest.raises(sqlite3.IntegrityError):
            fresh.execute("INSERT INTO externals (name, added_at) VALUES ('codex', '2026-11-25T11:00:00Z')")
        fresh.execute("INSERT INTO outbox (to_name, from_session, from_name, text, created_at) VALUES "
                      "('codex', 'abc', 'guns', 'Done.', '2026-11-25T10:00:00Z')")
        assert tuple(fresh.execute('SELECT id, read_at FROM outbox').fetchone()) == (1, None)
    finally:
        fresh.close()
