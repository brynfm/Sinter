"""A building role's work moving with its seat (sessions_role_work): planned, moved and proved on one database in a temp
folder, inside one write transaction, as the seat verbs run it."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import sessions_notes_store as notes_store
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
from sessions_base import Refusal
from sessions_files import _payload, _session_file

STAMP = '2026-12-23T10:00:00Z'
LATER = '2026-12-23T11:00:00Z'
EARLIER = '2026-12-22T09:00:00Z'
ROLE = 'terrain'
OLD_ID = 'aaaaaaaa-0000-4000-8000-000000000001'
OLD_FORMER = 'aaaaaaaa-0000-4000-8000-000000000009'
NEW_ID = 'bbbbbbbb-0000-4000-8000-000000000002'
OTHER_ID = 'cccccccc-0000-4000-8000-000000000003'
THIRD_ID = 'dddddddd-0000-4000-8000-000000000004'


@pytest.fixture
def conn(tmp_path):
    connection = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(connection)
    store.create(connection)
    yield connection
    store.rollback(connection)
    connection.close()


@pytest.fixture
def chats(conn):
    """The holder, the next holder and two chats beside them; the holder has the seat."""
    rows = SimpleNamespace(old=chat(conn, OLD_ID, 'Terrain', note='Terrain and roads.', pid=100, proc_start='5000'),
                           new=chat(conn, NEW_ID, 'Meadow', pid=200, proc_start='6000'),
                           other=chat(conn, OTHER_ID, 'Guns'), third=chat(conn, THIRD_ID, 'Water'))
    conn.execute('INSERT INTO former_ids (conversation_id, session, position) VALUES (?, ?, 0)', (OLD_FORMER, rows.old))
    roles.move_seat(conn, ROLE, None, holder=str(rows.old), reserved_for=None, fence_hash=None, claim_tip=None,
                    since=STAMP)
    return rows


def chat(conn, conversation, name, **columns):
    names = ', '.join(['conversation_id', 'name', *columns])
    return conn.execute(f"INSERT INTO sessions ({names}) VALUES ({', '.join('?' * (2 + len(columns)))})",
                        (conversation, name, *columns.values())).lastrowid


def job(conn, owner, title, origin='request', **columns):
    values = {'owner': owner, 'title': title, 'text': f'{title}, whole.', 'origin': origin, 'created_at': EARLIER,
              'stage': 'build', 'stage_at': EARLIER, **columns}
    return conn.execute(f"INSERT INTO jobs ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
                        tuple(values.values())).lastrowid


def note(conn, owner, title, on=None):
    return notes_store.add_note(conn, owner, title, 'Read this.', 'label', 'queued', EARLIER, job=on)


def ask(conn, owner, number, why, job=None):
    conn.execute("INSERT INTO asks (session, id, run, why, at, job) VALUES (?, ?, '', ?, ?, ?)",
                 (owner, number, why, EARLIER, job))


def wait(conn, waiter, on_row, on_id, text):
    conn.execute("INSERT INTO waits (session, on_session, on_id, on_name, job, then_text, since) "
                 "VALUES (?, ?, ?, 'someone', ?, 'go on', ?)", (waiter, on_row, on_id, text, EARLIER))


def stuck(conn, row, line, on):
    conn.execute("INSERT INTO statuses (session, doing, next, stuck, stuck_on, at) "
                 "VALUES (?, 'Working', '[]', ?, ?, ?)", (row, line, on, EARLIER))


def write_again(conn, conversation):
    """The chat's own next command: its row read as its session file, written back."""
    held = next(found for found in store.read_sessions(conn) if found['sessionId'] == conversation)
    store.write_session(conn, _payload(_session_file(held, Path('row')), conversation), STAMP)


def coordinator(conn, plan=(), grants=None):
    conn.execute('INSERT OR REPLACE INTO coordinator (only, data) VALUES (1, ?)',
                 (json.dumps({'holder': THIRD_ID, 'kept': 'as is', 'plan': list(plan), 'grants': grants or {}}),))


def item(number, conversation, tasks, state='granted'):
    return {'id': f'p{number}', 'sessionId': conversation, 'name': 'Terrain', 'count': 1, 'tasks': tasks,
            'state': state, 'at': EARLIER, 'pid': 100, 'procStart': '5000'}


def grant(tasks, pid=None, start=None):
    return {'name': 'Terrain', 'count': 1, 'tasks': tasks, 'granted': EARLIER, 'pid': pid, 'procStart': start}


def project(conn, name, lead):
    return store.new_project(conn, name, lead, '2026-12-01', None, '', EARLIER, 'command')


def open_of(conn, row):
    return {found['id'] for found in conn.execute('SELECT id FROM jobs WHERE owner = ? AND closed_at IS NULL', (row,))}


def next_of(conn, row):
    return [found['id'] for found in conn.execute('SELECT id FROM jobs WHERE owner = ? AND next_rank IS NOT NULL '
                                                  'ORDER BY next_rank', (row,))]


def current_of(conn, row):
    found = conn.execute('SELECT id FROM jobs WHERE owner = ? AND current = 1', (row,)).fetchone()
    return found['id'] if found is not None else None


def owner_of(conn, table, number, column='owner'):
    return conn.execute(f'SELECT {column} FROM {table} WHERE id = ?', (number,)).fetchone()[0]


def content_of(conn, jobs):
    return [tuple(conn.execute('SELECT title, text, stage, created_at, closed_at FROM jobs WHERE id = ?',
                               (number,)).fetchone()) for number in jobs]


def go(conn, source, target, stamp=STAMP):
    return work.move_work(conn, work.planned_move(conn, ROLE, source, target), stamp)


def test_every_kind_of_job_moves_to_the_shelf_and_on_and_none_is_dropped(conn, chats):
    old, new = chats.old, chats.new
    current = job(conn, old, 'Slope', current=1)
    aside = job(conn, old, 'Cliff', set_aside=EARLIER)
    queued = job(conn, old, 'River', 'queued', next_rank=1)
    listed = job(conn, old, 'Grass', 'next', next_rank=0)
    unlisted = job(conn, old, 'Moss', 'next')
    handed = job(conn, old, 'Road', 'handover', origin_from=chats.other, backlog_order=0)
    asked = job(conn, old, 'Snow')
    hidden = job(conn, old, 'Outside work', 'external')
    replaced, replacing = job(conn, old, 'Old rocks'), job(conn, old, 'Rocks')
    notes_store.add_link(conn, replaced, replacing, 'folds', EARLIER, old)
    closed = job(conn, old, 'Sand', closed_at=EARLIER, closed_how='done')
    everything = [current, aside, queued, listed, unlisted, handed, asked, hidden, replaced, replacing]
    read = note(conn, old, 'Read on Slope', current)
    notes_store.mark_notes_read(conn, [read], EARLIER, old)
    moving_notes = [read, note(conn, old, 'Into Sand, closed since', closed), note(conn, old, 'Loose')]
    history_note = note(conn, old, 'Read long ago')
    notes_store.mark_notes_read(conn, [history_note], EARLIER, old)
    ask(conn, old, 1, 'How steep?', current)
    stuck(conn, old, 'How steep?', 'user')
    before = content_of(conn, everything)

    assert not work.carries_work(conn, ROLE)
    released = go(conn, old, work.NO_SHELF_YET)
    shelf = work.shelf_row(conn, ROLE)
    assert work.carries_work(conn, ROLE) and released['target'] == shelf and released['jobs'] == sorted(everything)
    assert open_of(conn, shelf) == set(everything)
    assert open_of(conn, old) == set() and owner_of(conn, 'jobs', closed) == old
    assert current_of(conn, shelf) is None and next_of(conn, shelf) == [listed, queued]
    assert [owner_of(conn, 'notes', number) for number in moving_notes] == [shelf] * 3
    assert owner_of(conn, 'notes', history_note) == old
    assert released['questions'] == [1] and conn.execute('SELECT COUNT(*) FROM asks').fetchone()[0] == 0
    assert conn.execute('SELECT stuck FROM statuses WHERE session = ?', (old,)).fetchone()['stuck'] == ''
    assert store.history(conn, handed)[-1]['note'] == 'moved from Terrain to terrain (was handover)'

    go(conn, shelf, new, LATER)
    assert open_of(conn, new) == set(everything) and open_of(conn, shelf) == set()
    assert current_of(conn, new) == current and next_of(conn, new) == [listed, queued]
    assert [owner_of(conn, 'notes', number) for number in moving_notes] == [new] * 3
    assert store.get_setting(conn, roles.OWN_JOBS_KEY) is None
    assert conn.execute('SELECT note FROM sessions WHERE id = ?', (new,)).fetchone()['note'] == 'Terrain and roads.'

    _, _, dropped, _ = store.set_next_list(conn, new, [(asked, 'Snow')], LATER, 'session')
    assert dropped == [] and open_of(conn, new) == set(everything) and content_of(conn, everything) == before


def test_own_jobs_keep_what_hangs_on_them_both_ways(conn, chats):
    old, new = chats.old, chats.new
    mine = job(conn, old, 'Tool', current=1)
    mine_aside = job(conn, old, 'Tool docs', set_aside=EARLIER)
    folded = job(conn, old, 'Old tool')
    notes_store.add_link(conn, folded, mine, 'folds', EARLIER, old)
    ours = job(conn, old, 'Slope', set_aside=STAMP)
    done = job(conn, old, 'Done tool', closed_at=EARLIER, closed_how='done')
    work.set_own_jobs(conn, old, [mine, mine_aside, done])
    my_project, our_project = project(conn, 'Tools', old), project(conn, 'Island', old)
    done_project = project(conn, 'Tool docs', old)
    conn.execute('UPDATE jobs SET project = ? WHERE id = ?', (done_project, done))
    conn.execute('UPDATE jobs SET project = ? WHERE id = ?', (my_project, mine))
    conn.execute('UPDATE jobs SET project = ? WHERE id = ?', (our_project, ours))
    ask(conn, old, 1, 'Which tool?', mine)
    ask(conn, old, 2, 'How steep?', ours)
    ask(conn, old, 3, 'Which docs?', done)
    stuck(conn, old, 'the slope waits (ask a2)', 'user')
    wait(conn, old, chats.other, OTHER_ID, f'j{mine} needs the mix')
    wait(conn, chats.third, old, OLD_ID, f'the tool of j{mine}')
    my_note, our_note = note(conn, old, 'On the tool', mine), note(conn, old, 'On the slope', ours)
    done_note = note(conn, old, 'On the done tool', done)
    coordinator(conn, [item(1, OLD_ID, f'j{mine} and j{ours}')])
    with pytest.raises(Refusal, match=f'p1 names j{mine}, which Terrain keeps, and j{ours}'):
        work.planned_move(conn, ROLE, old, chats.new)
    coordinator(conn, [item(1, OLD_ID, f'j{mine}'), item(2, OLD_ID, f'j{ours}')], {OLD_ID: grant(f'j{mine}')})

    def assert_mine_stayed():
        assert open_of(conn, old) == {mine, mine_aside, folded} and current_of(conn, old) == mine
        assert owner_of(conn, 'projects', my_project, 'lead') == old and owner_of(conn, 'notes', my_note) == old
        assert owner_of(conn, 'projects', done_project, 'lead') == old and owner_of(conn, 'notes', done_note) == old
        assert [row['id'] for row in conn.execute('SELECT id FROM asks WHERE session = ? ORDER BY id',
                                                  (old,))] == [1, 3]
        assert {row['session']: row['on_id'] for row in conn.execute('SELECT * FROM waits')} == {
            old: OTHER_ID, chats.third: OLD_ID}
        data = store.read_coordinator(conn)
        assert (data['plan'][0]['sessionId'], data['plan'][0]['state']) == (OLD_ID, 'granted')
        assert list(data['grants']) == [OLD_ID]
        return data['plan'][1]

    released = go(conn, old, work.NO_SHELF_YET)
    shelf = work.shelf_row(conn, ROLE)
    assert conn.execute('SELECT stuck FROM statuses WHERE session = ?', (old,)).fetchone()['stuck'] == ''
    assert released['own'] == [mine, mine_aside, folded] and open_of(conn, shelf) == {ours}
    assert assert_mine_stayed()['sessionId'] == 'role-terrain'
    assert owner_of(conn, 'projects', our_project, 'lead') == shelf and owner_of(conn, 'notes', our_note) == shelf

    theirs = job(conn, new, 'Meadow tool', current=1)
    work.set_own_jobs(conn, new, [theirs, ours])  # once Meadow's own, handed to the role since
    go(conn, shelf, new, LATER)
    assert work.own_jobs(conn, new) == {theirs}
    assert open_of(conn, new) == {theirs, ours} and current_of(conn, new) == theirs
    go(conn, new, shelf, LATER)
    assert open_of(conn, new) == {theirs} and current_of(conn, new) == theirs
    go(conn, shelf, old, LATER)
    assert open_of(conn, old) == {mine, mine_aside, folded, ours} and current_of(conn, old) == mine
    assert work.planned_move(conn, ROLE, old, shelf).jobs == (ours,)

    store._merge(conn, new, old, LATER)
    assert work.own_jobs(conn, old) == {mine, mine_aside, done, theirs} and work.own_jobs(conn, new) == frozenset()


def test_a_swallowed_write_fails_the_proof_and_nothing_stays_moved(conn, chats):
    held = [job(conn, chats.old, 'Slope', current=1), job(conn, chats.old, 'Grass', 'next', next_rank=0)]
    loose = note(conn, chats.old, 'Loose')
    island = project(conn, 'Island', chats.old)
    wait(conn, chats.old, chats.other, OTHER_ID, 'the guns')
    coordinator(conn, [item(1, OLD_ID, f'j{held[0]}')])
    ask(conn, chats.old, 1, 'How steep?', held[0])
    store.commit(conn)

    def everything():
        return [[tuple(row) for row in conn.execute(f'SELECT * FROM {table} ORDER BY rowid')]
                for table in ('sessions', 'jobs', 'notes', 'job_history', 'projects', 'waits', 'coordinator', 'asks')]
    before = everything()
    for column, table, number, named in (
            ('owner', 'jobs', held[1], f'j{held[1]} is still with Terrain'),
            ('owner', 'notes', loose, f'n{loose} is still with Terrain'),
            ('lead', 'projects', island, f'the lead of p{island} is not with Meadow'),
            ('session', 'waits', chats.old, "Terrain's own wait is still there"),
            ('data', 'coordinator', 1, 'plan item p1 is not with Meadow')):
        store.begin_write(conn)
        conn.execute(f'CREATE TRIGGER swallow BEFORE UPDATE OF {column} ON {table} WHEN OLD.rowid = {number} '
                     'BEGIN SELECT RAISE(IGNORE); END')
        with pytest.raises(work.WorkNotMoved, match=named):
            go(conn, chats.old, chats.new)
        store.rollback(conn)
        assert everything() == before
    store.begin_write(conn)
    older = work.planned_move(conn, ROLE, chats.old, chats.new)
    store.put_answer(conn, OLD_ID, 1, 'Very.', STAMP, THIRD_ID)
    with pytest.raises(work.WorkNotMoved, match='a1 was answered since'):
        work.move_work(conn, older, STAMP)


def test_waits_stuck_lines_leads_plan_and_grants_follow_the_role_over_its_shelf(conn, chats):
    old, new, other, third = chats.old, chats.new, chats.other, chats.third
    conn.execute("UPDATE sessions SET pid = 100, proc_start = '5000' WHERE id = ?", (other,))  # resumed in one process
    slope = job(conn, old, 'Slope', current=1)
    island = project(conn, 'Island', old)
    ask(conn, old, 7, 'Which sand?', slope)
    store.put_answer(conn, OLD_ID, 7, 'The white one.', STAMP, THIRD_ID)
    wait(conn, new, old, OLD_ID, 'terrain to be released')
    stuck(conn, new, 'terrain to be released', OLD_ID)
    wait(conn, third, None, OLD_FORMER, 'the slope')
    stuck(conn, third, 'the slope', OLD_FORMER)
    wait(conn, old, other, OTHER_ID, 'the guns')
    stuck(conn, old, 'the guns', OTHER_ID)
    guns_item, guns_grant = item(2, OTHER_ID, 'j999'), grant('j999', 100, '5000')
    coordinator(conn, [item(1, OLD_FORMER, f'j{slope}'), guns_item],
                {OLD_FORMER: grant(f'j{slope}'), 'an-id-before-a-clear': grant('the slope', 100, '5000'),
                 OTHER_ID: guns_grant})

    def lines_on():
        return ({row['session']: (row['on_session'], row['on_id'], row['on_name'])
                 for row in conn.execute('SELECT * FROM waits')},
                {row['session']: (row['stuck'], row['stuck_on']) for row in conn.execute('SELECT * FROM statuses')})

    released = go(conn, old, work.NO_SHELF_YET)
    shelf = work.shelf_row(conn, ROLE)
    on_shelf = (shelf, 'role-terrain', 'terrain')
    assert lines_on() == ({new: on_shelf, third: on_shelf, shelf: (other, OTHER_ID, 'someone')},
                          {new: ('terrain to be released', 'role-terrain'), third: ('the slope', 'role-terrain'),
                           old: ('', None)})
    assert (released['waits'], released['stuck'], released['leads']) == ([new, third], [new, third], [island])
    assert released['answered'] == [7] and released['questions'] == [] and released['cleared_stuck'] is None
    assert conn.execute('SELECT session, text FROM ask_answers').fetchone()[:] == (old, 'The white one.')
    write_again(conn, THIRD_ID)

    claimed = go(conn, shelf, new)
    assert lines_on() == ({new: (other, OTHER_ID, 'someone'), third: (new, NEW_ID, 'Meadow')},
                          {new: ('', None), third: ('the slope', NEW_ID), old: ('', None)})
    assert claimed['said'] == ["Meadow's wait on terrain ended: Meadow takes terrain itself"]
    assert owner_of(conn, 'projects', island, 'lead') == new
    data = store.read_coordinator(conn)
    assert data['plan'] == [{**item(1, NEW_ID, f'j{slope}', 'pending'), 'name': 'Meadow', 'pid': 200,
                             'procStart': '6000'}, guns_item]
    assert data['grants'] == {OTHER_ID: guns_grant} and data['kept'] == 'as is'

    # Taken over by a chat with a wait of its own, from a holder stuck on the role's job
    conn.execute('UPDATE waits SET on_session = ?, on_id = ? WHERE session = ?', (other, OTHER_ID, third))
    conn.execute("UPDATE statuses SET stuck = 'no sand left', stuck_on = ?, stuck_job = ? WHERE session = ?",
                 (OTHER_ID, slope, new))
    taken = go(conn, new, third)
    assert taken['dropped_wait'] == {'on': 'someone', 'job': 'the guns', 'then': 'go on'}
    assert taken['cleared_stuck'] == {'job': slope, 'line': 'no sand left', 'on': 'Guns'}
    assert lines_on()[0] == {third: (other, OTHER_ID, 'Meadow')} and lines_on()[1][new] == ('', None)
    assert conn.execute('SELECT doing FROM statuses WHERE session = ?', (new,)).fetchone()['doing'] == 'Working'
    conn.execute("UPDATE sessions SET note = 'Terrain, sand too.' WHERE id = ?", (third,))
    go(conn, third, shelf)
    assert conn.execute('SELECT note FROM sessions WHERE id = ?', (shelf,)).fetchone()['note'] == 'Terrain, sand too.'


def test_a_target_with_work_of_its_own_keeps_it_first(conn, chats):
    old, new = chats.old, chats.new
    conn.execute("UPDATE sessions SET note = 'Meadows.' WHERE id = ?", (new,))
    slope, grass = job(conn, old, 'Slope', current=1), job(conn, old, 'Grass', 'next', next_rank=0)
    flowers = job(conn, new, 'Flowers', current=1)
    bees, trees = job(conn, new, 'Bees', 'next', next_rank=0), job(conn, new, 'Trees', 'next', next_rank=3)
    wait(conn, old, chats.other, OTHER_ID, 'the guns')
    wait(conn, new, chats.third, THIRD_ID, 'the water')

    detail = go(conn, old, new)
    assert detail['dropped_wait']['job'] == 'the guns'
    assert detail['make_current'] is None and current_of(conn, new) == flowers
    assert next_of(conn, new) == [bees, trees, grass]
    assert conn.execute('SELECT set_aside FROM jobs WHERE id = ?', (slope,)).fetchone()['set_aside'] == STAMP
    assert owner_of(conn, 'jobs', bees, 'origin') == 'next' and owner_of(conn, 'jobs', grass, 'origin') == 'queued'
    assert conn.execute('SELECT note FROM sessions WHERE id = ?', (new,)).fetchone()['note'] == 'Meadows.'
    assert conn.execute('SELECT on_id FROM waits WHERE session = ?', (new,)).fetchone()['on_id'] == THIRD_ID
