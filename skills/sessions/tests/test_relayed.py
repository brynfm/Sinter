"""Tests for the relayed-answers log (j377 spec G10): schema 20's `relayed_answers`, its upgrade step, merge moving
its rows (session, recorder, carried ask ids), forget keeping them; the relay's log row, the typed and shown stamps,
the board's `Relayed answers:` block and `relayedAnswers` key."""
import json
import sqlite3
from datetime import timedelta

import sessions
import sessions_board
import sessions_files
import sessions_handover
import sessions_here
import sessions_merge_proof as proof
import sessions_base
import sessions_coordination
import sessions_relayed
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, alive, answer, me, project, put_file, refuse_database
from test_ask_remote import QUESTION, WORDS, ask, crewed, relay  # noqa: F401 - crewed: the fixture

STAMP = '2026-12-07T10:00:00Z'
LINE = 'guns a1: "B, the tube red dot. Then the holographic." (terrain, '


def db(root):
    return project(root) / '.claude' / 'session-roles' / store.DB_NAME


def at(hours):
    return NOW + timedelta(hours=hours)


def board(root, capsys, hours=0, as_json=False):
    """The coordinator's (terrain) board at NOW + `hours`: its text, or its data."""
    capsys.readouterr()
    assert sessions_board.run_board(root, me(root, sid=SID_C, pid=102), at(hours), state_of=alive,
                                    as_json=as_json) == 0
    out = capsys.readouterr().out
    return json.loads(out) if as_json else out


def typed(root, sid=SID_C, pid=102, hours=1, by_user=True):
    """A prompt the user typed in that session (the mod's `spoke --typed`; `by_user=False`: a turn no one typed, a
    remote-driven one); its arguments unreadable."""
    assert sessions_handover.run_spoke(root, me(root, sid=sid, pid=pid), at(hours), typed=by_user, state_of=alive,
                                       arguments_of=lambda pid: None) == 0


def logged(root):
    conn = store.connect(db(root), read_only=True)
    try:
        return [dict(row) for row in conn.execute('SELECT * FROM relayed_answers ORDER BY id')]
    finally:
        conn.close()


def relayed(root):
    """guns asks QUESTION; the coordinator relays WORDS for it at NOW."""
    ask(root, why=QUESTION)
    assert relay(root, 'a1') == 0


def table_sql(conn):
    return conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'relayed_answers'").fetchone()


def put_row(conn, session, recorder):
    return conn.execute('INSERT INTO relayed_answers (at, session, ask_id, question, words, recorder) '
                        'VALUES (?, ?, 1, ?, ?, ?)', (STAMP, session, 'Ship it?', 'Yes', recorder)).lastrowid


def keys_of(conn, row):
    found = conn.execute('SELECT session, recorder FROM relayed_answers WHERE id = ?', (row,)).fetchone()
    return None if found is None else (found['session'], found['recorder'])


def source(sid, old_id, name):
    return {'ids': [sid], 'old_id': old_id, 'name': name, 'registered': name, 'note': '', 'wait': None, 'doing': '',
            'stuck': '', 'stuck_job': None, 'extra': None, 'ask_map': {}, 'handoff': None}


def test_upgrade_19_to_20_adds_the_relayed_answers_table(tmp_path):
    put_file(tmp_path, SID_A, 'Guns.')
    with sessions._writing(project(tmp_path)) as conn:
        conn.execute('DROP TABLE IF EXISTS relayed_answers')
        conn.execute('PRAGMA user_version = 19')
    old = sqlite3.connect(db(tmp_path))
    try:
        assert old.execute("SELECT COUNT(*) FROM sqlite_master WHERE name = 'relayed_answers'").fetchone()[0] == 0
    finally:
        old.close()
    with sessions._writing(project(tmp_path)) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
        upgraded = table_sql(conn)
    assert upgraded is not None
    fresh = store.connect(tmp_path / 'fresh' / store.DB_NAME)
    try:
        store.begin_write(fresh)
        store.create(fresh)
        store.commit(fresh)
        assert tuple(table_sql(fresh)) == tuple(upgraded)
    finally:
        fresh.close()
    assert list((db(tmp_path).parent / 'backup').glob(f'pre-v{store.SCHEMA_VERSION}-*.db'))


OPENED_COLUMNS = ('parent', 'opened_state', 'opened_at', 'opened_route', 'opened_model')


def at_old_19(tmp_path, drop_table, drop_columns):
    """A database set back to a schema 19 of one side of the j377/j404 merge: main's (opened columns, no
    relayed_answers) or the j377 branch's own (relayed_answers, no opened columns); then opened by current code."""
    put_file(tmp_path, SID_A, 'Guns.')
    with sessions._writing(project(tmp_path)) as conn:
        if drop_table:
            conn.execute('DROP TABLE IF EXISTS relayed_answers')
        if drop_columns:
            for column in OPENED_COLUMNS:
                conn.execute(f'ALTER TABLE sessions DROP COLUMN {column}')
        conn.execute('PRAGMA user_version = 19')
    with sessions._writing(project(tmp_path)) as conn:
        version = conn.execute('PRAGMA user_version').fetchone()[0]
        has_table = table_sql(conn) is not None
        columns = {found['name'] for found in conn.execute('PRAGMA table_info(sessions)')}
    return version, has_table, columns


def test_a_main_schema_19_database_upgrades_with_both(tmp_path):
    version, has_table, columns = at_old_19(tmp_path, drop_table=True, drop_columns=False)
    assert version == store.SCHEMA_VERSION == 22
    assert has_table and set(OPENED_COLUMNS) <= columns


def test_a_j377_schema_19_database_upgrades_with_both(tmp_path):
    version, has_table, columns = at_old_19(tmp_path, drop_table=False, drop_columns=True)
    assert version == store.SCHEMA_VERSION == 22
    assert has_table and set(OPENED_COLUMNS) <= columns


def test_merge_moves_a_relayed_answer_row_to_the_target(tmp_path):
    for sid, note in ((SID_A, 'Guns.'), (SID_B, 'Ships.'), (SID_C, 'Terrain.')):
        put_file(tmp_path, sid, note)
    with sessions._writing(project(tmp_path)) as conn:
        guns, ships, terrain = (store.key_of(conn, sid) for sid in (SID_A, SID_B, SID_C))
        row = put_row(conn, guns, terrain)
        unrecorded = conn.execute('INSERT INTO relayed_answers (at, session, ask_id, question, words) '
                                  "VALUES (?, ?, 2, 'Why?', 'Because')", (STAMP, terrain)).lastrowid
        store._merge(conn, guns, ships, STAMP)
        assert keys_of(conn, row) == (ships, terrain)
        store._merge(conn, terrain, ships, STAMP)
        assert keys_of(conn, row) == (ships, ships)
        assert keys_of(conn, unrecorded) == (ships, None)  # a NULL recorder stays NULL
        number = store.record_merge(conn, ships, 'fleet', 'plan01', 'backup/merge-plan01.db', {},
                                    [source(SID_A, guns, 'guns'), source(SID_C, terrain, 'terrain')],
                                    ['guns', 'terrain'], STAMP)
        record = next(found for found in store.merge_records(conn) if found.id == number)
        assert not [line for line in proof.db_proof(conn, record, None) if 'relayed_answers' in line]
        left = put_row(conn, guns, terrain)  # a row a faulty merge left behind: both references named
        assert {line for line in proof.db_proof(conn, record, None) if 'relayed_answers' in line} == {
            f'relayed_answers row {left}: session {guns} has no sessions row',
            f'relayed_answers row {left}: recorder {terrain} has no sessions row'}


def test_forget_keeps_a_relayed_answer_row(tmp_path):
    for sid, note in ((SID_A, 'Guns.'), (SID_C, 'Terrain.')):
        put_file(tmp_path, sid, note)
    with sessions._writing(project(tmp_path)) as conn:
        guns, terrain = store.key_of(conn, SID_A), store.key_of(conn, SID_C)
        asked, recorded = put_row(conn, guns, terrain), put_row(conn, terrain, guns)
        store.forget_session(conn, SID_A, STAMP)
        assert keys_of(conn, asked) == (guns, terrain)  # an audit line outlives its session's record
        assert keys_of(conn, recorded) == (terrain, guns)


def test_merge_renumbers_a_carried_asks_relayed_row(tmp_path):
    """T5a-m1: a carried ask takes the adopter's new id; its relayed row follows (map applied once, never chained)."""
    for sid, note in ((SID_A, 'Guns.'), (SID_B, 'Ships.'), (SID_C, 'Terrain.')):
        put_file(tmp_path, sid, note)
    with sessions._writing(project(tmp_path)) as conn:
        guns, ships, terrain = (store.key_of(conn, sid) for sid in (SID_A, SID_B, SID_C))
        first = put_row(conn, guns, terrain)
        second = conn.execute('INSERT INTO relayed_answers (at, session, ask_id, question, words, recorder) '
                              "VALUES (?, ?, 2, 'Why?', 'Because', ?)", (STAMP, guns, terrain)).lastrowid
        kept = conn.execute('INSERT INTO relayed_answers (at, session, ask_id, question, words, recorder) '
                            "VALUES (?, ?, 1, 'Own?', 'Own', ?)", (STAMP, ships, terrain)).lastrowid
        store._merge(conn, guns, ships, STAMP, {1: 2, 2: 5})
        ask_of = {row['id']: (row['session'], row['ask_id'])
                  for row in conn.execute('SELECT id, session, ask_id FROM relayed_answers')}
    assert ask_of == {first: (ships, 2), second: (ships, 5), kept: (ships, 1)}


def test_a_read_answer_stays_on_the_board(crewed, capsys):
    relayed(crewed)
    assert ask(crewed, answer='a1') == 0
    out = board(crewed, capsys)
    assert 'Relayed answers:' in out and LINE in out
    item = board(crewed, capsys, as_json=True)['relayedAnswers'][0]
    assert (item['ask'], item['words'], item['question']) == (1, WORDS, QUESTION)
    assert (item['session'], item['sessionId'], item['recorder']) == ('guns', SID_A, 'terrain')


def test_multi_line_words_show_as_one_board_line(crewed, capsys):
    relayed(crewed)
    line = next(line for line in board(crewed, capsys).splitlines() if 'guns a1:' in line)
    assert line.startswith('  ' + LINE) and '\n' not in line
    assert board(crewed, capsys, as_json=True)['relayedAnswers'][0]['words'] == WORDS  # the data keeps them raw


def test_an_unseen_line_outlives_the_hours(crewed, capsys):
    relayed(crewed)
    assert LINE in board(crewed, capsys, hours=49)


def test_a_seen_line_goes_after_the_hours(crewed, capsys):
    """Shown at +1 h: gone 49 h after that showing."""
    relayed(crewed)
    typed(crewed)
    assert LINE in board(crewed, capsys, hours=1)
    assert 'Relayed answers:' not in board(crewed, capsys, hours=50)
    assert 'relayedAnswers' not in board(crewed, capsys, hours=50, as_json=True)
    assert sessions.run_ask(crewed, me(crewed), at(50), None, 'Which scope?', None, state_of=alive) == 0
    assert sessions.run_ask(crewed, me(crewed, sid=SID_C, pid=102), at(50), None, None, None, state_of=alive,
                            for_session='guns', answer='a2', text='The long one.') == 0
    assert [row['ask_id'] for row in logged(crewed)] == [2]  # the relay's own write pruned the seen one


def test_a_seen_line_under_the_hours_still_shows(crewed, capsys):
    """Relayed 60 h before, shown 20 h before: the hours run from the showing, not the relay."""
    relayed(crewed)
    typed(crewed, hours=40)
    board(crewed, capsys, hours=40)
    assert LINE in board(crewed, capsys, hours=60)


def test_a_line_seen_days_after_its_relay_stays_the_hours_after_the_showing(crewed, capsys):
    """I-1: the user away 4 days; his first prompt back and the mod's automatic board mark the line seen at once,
    so it must stay RELAY_LOG_HOURS from that showing, whatever its relay's age."""
    relayed(crewed)
    typed(crewed, hours=96)
    board(crewed, capsys, hours=96, as_json=True)  # the mod's tick: stamps shown_at
    assert [row['shown_at'] for row in logged(crewed)] == ['2026-10-10T20:00:00Z']
    typed(crewed, hours=143)  # a log write: prunes
    assert LINE in board(crewed, capsys, hours=143)
    assert 'Relayed answers:' not in board(crewed, capsys, hours=145)


def test_a_typed_prompt_marks_only_the_coordinator_holders_typed_turns(crewed):
    """M5: the holder's turn no one typed (`spoke` without --typed) leaves the line unmarked."""
    relayed(crewed)
    typed(crewed, by_user=False)
    assert [row['typed_after'] for row in logged(crewed)] == [None]


def test_long_words_never_push_out_the_recorder_and_time(crewed, capsys):
    """M1: the words are cut, never the `(recorder, time)` slot."""
    ask(crewed, why=QUESTION)
    long = 'word ' * 39 + 'word.'  # 200 characters
    assert relay(crewed, 'a1', text=long) == 0
    line = next(line for line in board(crewed, capsys).splitlines() if 'guns a1:' in line)
    assert len(line) <= sessions.BOARD_LINE_MAX and '..." (terrain, ' in line and line.endswith(')')
    assert board(crewed, capsys, as_json=True)['relayedAnswers'][0]['words'] == long


def test_a_board_stamps_only_the_lines_it_printed(crewed, capsys, monkeypatch):
    """M2: a relay and a typed prompt landing between the board's read and its stamp leave that new line unshown."""
    relayed(crewed)
    typed(crewed)
    real = sessions_relayed.mark_shown_quietly

    def late(*args, **kwargs):
        with sessions._writing(project(crewed)) as conn:
            guns, terrain = store.key_of(conn, SID_A), store.key_of(conn, SID_C)
            conn.execute('INSERT INTO relayed_answers (at, session, ask_id, question, words, recorder, typed_after) '
                         "VALUES (?, ?, 2, 'Why?', 'Because', ?, ?)", (STAMP, guns, terrain, STAMP))
        return real(*args, **kwargs)
    monkeypatch.setattr(sessions_relayed, 'mark_shown_quietly', late)
    board(crewed, capsys, hours=1)
    assert [(row['ask_id'], row['shown_at']) for row in logged(crewed)] == [(1, '2026-10-06T21:00:00Z'), (2, None)]


def test_a_busy_database_never_fails_spoke(crewed, monkeypatch):
    """Final review M2: the stamp's write locked after spoke's own write landed: spoke still succeeds, line unmarked."""
    relayed(crewed)
    real = sessions_handover._write_own

    def then_locked(*args, **kwargs):
        real(*args, **kwargs)
        refuse_database(monkeypatch)
    monkeypatch.setattr(sessions_handover, '_write_own', then_locked)
    typed(crewed)
    monkeypatch.undo()
    assert [row['typed_after'] for row in logged(crewed)] == [None]


def test_a_typed_prompt_with_no_line_to_mark_opens_one_write(crewed, monkeypatch):
    """Final review M2: read first: with every line already marked, spoke opens its own write and no second."""
    relayed(crewed)
    typed(crewed)
    real, opened = sessions_files._writing, []

    def spy(project_path):
        opened.append(project_path)
        return real(project_path)
    monkeypatch.setattr(sessions_files, '_writing', spy)
    monkeypatch.setattr(sessions_handover, '_writing', spy)
    typed(crewed, hours=2)
    assert len(opened) == 1
    assert [row['typed_after'] for row in logged(crewed)] == ['2026-10-06T21:00:00Z']


def test_the_text_board_shows_the_newest_lines_and_counts_the_rest(crewed, capsys):
    """Final review M3: text and --brief show the newest RELAY_BOARD_LINES and count the rest; JSON lists all; a text
    board stamps only the lines it printed."""
    relayed(crewed)
    count = sessions_base.RELAY_BOARD_LINES + 2
    with sessions._writing(project(crewed)) as conn:
        guns, terrain = store.key_of(conn, SID_A), store.key_of(conn, SID_C)
        for ask_id in range(2, count + 1):
            conn.execute('INSERT INTO relayed_answers (at, session, ask_id, question, words, recorder) '
                         "VALUES (?, ?, ?, 'Why?', 'Because', ?)",
                         (sessions_base._stamp(NOW + timedelta(minutes=ask_id)), guns, ask_id, terrain))
    typed(crewed)
    text = board(crewed, capsys, hours=1)
    assert '  +2 more (board --json)' in text.splitlines()
    assert 'guns a1:' not in text and 'guns a2:' not in text
    assert 'guns a3:' in text and f'guns a{count}:' in text
    assert [row['shown_at'] is None for row in logged(crewed)] == [True, True] + [False] * (count - 2)
    capsys.readouterr()
    assert sessions_board.run_board(crewed, me(crewed, sid=SID_C, pid=102), at(1), state_of=alive, brief=True) == 0
    brief = capsys.readouterr().out
    assert '  +2 more (board --json)' in brief.splitlines() and 'guns a2:' not in brief
    assert len(board(crewed, capsys, hours=1, as_json=True)['relayedAnswers']) == count


def test_a_relay_over_an_unread_answer_says_it_replaced_it(crewed, capsys):
    """Final review M4: put_answer replaces the unread first answer; the second relay's line says so, the first's
    does not."""
    ask(crewed, why=QUESTION)
    capsys.readouterr()
    assert relay(crewed, 'a1') == 0
    assert 'replacing' not in capsys.readouterr().out
    assert relay(crewed, 'a1', text='C, then.') == 0
    assert "Recorded the user's answer to guns a1, replacing an earlier one guns had not read. " in (
        capsys.readouterr().out)


def test_a_typed_prompt_elsewhere_marks_nothing(crewed):
    relayed(crewed)
    typed(crewed, sid=SID_A, pid=100)
    assert [row['typed_after'] for row in logged(crewed)] == [None]


def test_spoke_typed_forged_pid_marks_no_relayed_rows(crewed, monkeypatch):
    """j260 D1: `spoke --typed` under the holder's CLAUDE_PID from outside its process chain hides no relayed line."""
    relayed(crewed)
    monkeypatch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: False)
    typed(crewed)
    assert [row['typed_after'] for row in logged(crewed)] == [None]


def test_spoke_typed_chain_none_marks_no_relayed_rows(crewed, monkeypatch):
    """Chain unreadable: the stamp needs a proven holder (`is True`); the line stays (fail-safe)."""
    relayed(crewed)
    monkeypatch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: None)
    typed(crewed)
    assert [row['typed_after'] for row in logged(crewed)] == [None]


def test_spoke_typed_own_none_marks_nothing(crewed):
    """m2: no CLAUDE_PID yet (before the mod knows its pid): no own record, no stamp, where the conversation once
    sufficed."""
    relayed(crewed)
    env = {'CLAUDE_CONFIG_DIR': str(crewed), 'CLAUDE_CODE_SESSION_ID': SID_C}
    assert sessions_handover.run_spoke(crewed, env, at(1), typed=True, state_of=alive,
                                       arguments_of=lambda pid: None) == 0
    assert [row['typed_after'] for row in logged(crewed)] == [None]


def test_here_never_marks_lines_shown(crewed, capsys):
    relayed(crewed)
    typed(crewed)
    assert sessions_here.run_here(crewed, me(crewed, sid=SID_C, pid=102), at(1), state_of=alive, as_json=True) == 0
    assert [(row['typed_after'], row['shown_at']) for row in logged(crewed)] == [('2026-10-06T21:00:00Z', None)]


def test_forget_keeps_the_line(crewed, capsys):
    relayed(crewed)
    with sessions._writing(project(crewed)) as conn:
        store.forget_session(conn, SID_A, STAMP)
    assert 'guns a1' in board(crewed, capsys)


def test_a_busy_database_never_fails_the_board(crewed, capsys, monkeypatch):
    relayed(crewed)
    typed(crewed)
    refuse_database(monkeypatch)
    assert LINE in board(crewed, capsys, hours=1)
    assert board(crewed, capsys, hours=1, as_json=True)['relayedAnswers'][0]['ask'] == 1
    monkeypatch.undo()
    assert [row['shown_at'] for row in logged(crewed)] == [None]


def test_a_board_with_nothing_to_stamp_opens_no_write(crewed, capsys, monkeypatch):
    relayed(crewed)
    real, opened = sessions_files._writing, []

    def spy(project_path):
        opened.append(project_path)
        return real(project_path)
    monkeypatch.setattr(sessions_files, '_writing', spy)
    board(crewed, capsys)
    board(crewed, capsys, as_json=True)
    assert opened == []


def test_a_seeded_answer_adds_no_board_line(crewed, capsys):
    ask(crewed, why=QUESTION)
    answer(crewed)
    assert 'Relayed answers:' not in board(crewed, capsys)
    assert 'relayedAnswers' not in board(crewed, capsys, as_json=True)


def test_a_line_with_no_recorder_says_so(crewed, capsys):
    relayed(crewed)
    with sessions._writing(project(crewed)) as conn:
        conn.execute('UPDATE relayed_answers SET recorder = NULL')
    assert '(recorder unknown, ' in board(crewed, capsys)
    assert board(crewed, capsys, as_json=True)['relayedAnswers'][0]['recorder'] is None
