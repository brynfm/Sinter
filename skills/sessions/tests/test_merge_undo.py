"""Tests for merge --undo on the store: a real merge through the command line, work after it, then put_back in a write
transaction. Every path sits in the test's temp folder."""
import dataclasses
import json
import shutil
import sqlite3
from contextlib import closing
from datetime import timedelta

import pytest

import helpers
import sessions
import sessions_fold
import sessions_merge_apply as merge_apply
import sessions_merge_back as back
import sessions_merge_back_jobs as jobs_back
import sessions_msg_store as msg_store
import sessions_notes_store as notes_store
import sessions_owner as owner
import sessions_role_standby as standby
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
from helpers import SID_A, SID_B, SID_C, SID_D, project, write_record
from test_merge_apply import FROM, apply, in_role, query, row_of
from test_merge_plan import AT, NOTE, SID_E, SID_F, board, merged_before

LATER, UNDONE_AT = '2026-10-06T20:30:00Z', '2026-10-06T21:00:00Z'


def write(root):
    return sessions._writing(project(root))


def merge_in(root, capsys, *words, sid=SID_A):
    code, lines = apply(root, capsys, *(words or FROM), sid=sid)
    assert code == 0, lines


def newest_record(root):
    with sessions._reading(project(root)) as conn:
        return next(record for record in reversed(store.merge_records(conn)) if record.sources)


def without_marks(root):
    """The newest merge's record as merges wrote it before they kept row numbers."""
    with write(root) as conn:
        conn.execute("UPDATE merges SET counts = json_remove(counts, '$.copy')")
    return newest_record(root)


def dry_undo(root, capsys, record):
    capsys.readouterr()
    code = helpers.cli(root, 'merge', '--undo', str(record.id), CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
    return code, capsys.readouterr().out


def undo(root, record=None, taken=()):
    """The merge undone and proved: (what was decided, what put_back returned)."""
    record = record or newest_record(root)
    before = back.read_before(back.snapshot_path(project(root), record), record)
    with write(root) as conn:
        record = next(each for each in store.merge_records(conn) if each.id == record.id)
        decided = jobs_back.decide(conn, before, record.target, taken)
        done = jobs_back.put_back(conn, before, decided, record, record.target, UNDONE_AT, 'effects', 'backup/x.db', taken)
        assert done.failures == ()
    return decided, done


def dump(root):
    """Each table's rows by primary key."""
    found = {}
    with sessions._reading(project(root)) as conn:
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"):
            key = [row[1] for row in sorted(conn.execute(f'PRAGMA table_info({table})'), key=lambda row: row[5]) if row[5]]
            rows = conn.execute(f'SELECT rowid AS rowid_, * FROM {table}').fetchall()
            found[table] = {tuple(row[part] for part in key or ['rowid_']): dict(row) for row in rows}
    return found


def changed(then, now):
    """(table, key, column) of each difference; column '-': the row is gone, '+': new."""
    found = set()
    for table, rows in now.items():
        old = then[table]
        found |= {(table, key, '-') for key in old.keys() - rows.keys()} | {
            (table, key, '+') for key in rows.keys() - old.keys()}
        found |= {(table, key, column) for key in old.keys() & rows.keys() for column, value in rows[key].items()
                  if value != old[key][column] and column != 'rowid_'}
    return found


def changed_copy(path, *statements):
    conn = store.connect(path)
    for statement in statements:
        conn.execute(statement)
    conn.close()


def ids(root, title):
    return query(root, 'SELECT id FROM jobs WHERE title = ? ORDER BY id', title)


def job(root, title):
    return ids(root, title)[0][0]


def jobs_of(root, row):
    return {found[0] for found in query(root, 'SELECT id FROM jobs WHERE owner = ?', row)}


@pytest.mark.parametrize('forgotten', [None, 'messages', 'refused', 'jobs'])
def test_at_once_every_table_is_as_before_but_for_named_columns(tmp_path, monkeypatch, capsys, forgotten):
    """A column a merge turns that nothing puts back; an undone record that still hides a chat; a note given to the
    chat of its job, which never had it."""
    board(tmp_path, monkeypatch)
    target, sfx, vfx = (row_of(tmp_path, sid) for sid in (SID_A, SID_B, SID_C))
    merged_before(tmp_path, SID_B, ['lights'], [SID_F], new_name='SFX')
    with write(tmp_path) as conn:
        mine = conn.execute('SELECT id FROM jobs WHERE owner = ? AND closed_at IS NULL ORDER BY id', (sfx,)).fetchall()
        store.make_current(conn, mine[0]['id'], AT)
        for source in (sfx, vfx):
            notes_store.add_note(conn, target, 'Mixed', 'Mixed.', 'label', 'notice', AT, origin_from=source)
            for to, sender in ((target, source), (source, target)):
                msg_store.insert_message(conn, msg_store.Message(
                    id=0, from_member=str(sender), from_harness='claude', to_member=str(to), to_role=None, kind='note',
                    reply_to=None, body='Mixed.', body_hash='0' * 64, created_at=AT, collected_at=AT,
                    collected_by=str(to), body_cleared_at=None))
            notes_store.add_refused(conn, source, target, 'effects', 'Mix', 'Mix it.', AT)
        loose = notes_store.add_note(conn, sfx, 'Read me', 'Mix.', 'label', 'notice', AT, origin_from=target)
        notes_store.add_note(conn, sfx, 'On it', 'Mix.', 'label', 'notice', AT, job=mine[1]['id'])
        notes_store.mark_notes_read(conn, [loose], AT, sfx)
        for reader in (target, vfx):  # apart from its job, as a role's release leaves it
            notes_store.add_note(conn, reader, 'Apart', 'Mix.', 'label', 'notice', AT, job=job(tmp_path, 'SFX done'))
        conn.execute('UPDATE jobs SET origin_from = ? WHERE id = ?', (sfx, job(tmp_path, 'effects request')))
        notes_store.set_promoted(conn, loose, job(tmp_path, 'effects request'))  # its job another chat's already
        store.new_project(conn, 'Mixing', vfx, '2026-10-01', None, '', AT, 'command')
        store.put_answer(conn, SID_B, 2, 'Yes.', AT, SID_A)
        conn.execute("INSERT INTO relayed_answers (at, session, ask_id, question, words, recorder) VALUES "
                     "(?, ?, 2, 'Question 2?', 'Yes.', ?)", (AT, sfx, vfx))
        in_role(conn, 'mixing', sfx, vfx, row_of(tmp_path, SID_D), holder=row_of(tmp_path, SID_D))
        roles.set_left(conn, 'mixing', str(vfx), AT)
        roles.write_note(conn, 'mixing', 1, str(vfx), AT, {}, 'Mixed.')
        roles.log(conn, AT, 'mixing', 1, str(sfx), 'join', {})
        work.set_own_jobs(conn, vfx, [job(tmp_path, 'VFX log')])
        conn.execute("UPDATE sessions SET queue_done = '[900]' WHERE id = ?", (target,))
        conn.execute("UPDATE jobs SET owner_name = 'mix' WHERE owner = ?", (target,))
    then = dump(tmp_path)
    if forgotten:
        monkeypatch.setattr(back, 'REFERENCES', tuple(each for each in back.REFERENCES if each.table != forgotten))
    merge_in(tmp_path, capsys)
    decided, done = undo(tmp_path)
    now = dump(tmp_path)
    record, open_jobs = max(now['merges'])[0], [found['id'] for found in mine]
    left_to = {'waits', 'statuses', 'usage', 'starts', 'agents', 'coordinator', 'msg_log', 'job_links', 'chat_members'}
    assert left_to <= {each.table for each in back.NOT_TURNED_BACK}
    unexpected = {(table, key, column) for table, key, column in changed(then, now) if table not in left_to and (
        table, key, column) not in {
            ('merges', (record,), '+'), ('jobs', (open_jobs[0],), 'current'), ('jobs', (open_jobs[0],), 'set_aside'),
            ('sessions', (target,), 'note'), ('sessions', (target,), 'ask_last'), ('role_members', ('mixing', str(target)), '+'),  # it left with the merge
            *(('sessions', (source,), column) for source in (sfx, vfx) for column in ('updated_at', 'ask_last'))}
        and not (column == '+' and table in ('job_history', 'project_history', 'role_log'))}
    if forgotten:
        assert {table for table, _, _ in unexpected} == {forgotten}
        return
    assert unexpected == set()
    assert roles_of(now, target) == {'mixing': 'left'}
    assert (done.rows.names, decided.jobs.stays, decided.closed_since) == ({sfx: 'sound', vfx: 'VFX'}, {}, {})
    assert (decided.later_notes, decided.made_jobs) == ({}, {})
    assert done.turned.left == done.left == () and 'SFX' in done.records.freed
    with sessions._reading(project(tmp_path)) as conn:
        assert store.merged_conversation(conn, SID_B) is None
        assert [each.id for each in back.open_records(conn)] == [record - 1]


def roles_of(tables, row):
    return {role: 'left' if found['left_at'] else 'member' for (role, member), found in tables['role_members'].items()
            if member == str(row)}


def test_work_since_the_merge_goes_along_and_what_was_moved_stays(tmp_path, monkeypatch, capsys):
    """A job given to the target on purpose taken away again; a fold closed across two chats; a job lost unsaid; a
    question kept back for its like, closed since."""
    board(tmp_path, monkeypatch, asks={'effects': [1], 'SFX': [2, 4, 5], 'VFX': [3]})
    target, sfx, vfx, terrain = (row_of(tmp_path, sid) for sid in (SID_A, SID_B, SID_C, SID_D))
    given, listed = job(tmp_path, 'SFX request'), job(tmp_path, 'SFX next')
    folded, looks = ids(tmp_path, 'SFX request')[1][0], job(tmp_path, 'VFX log')
    with write(tmp_path) as conn:
        staged = store.new_job(conn, sfx, 'SFX staged', 'build', AT, 'command', False)
        extra = [store.new_job(conn, sfx, f'SFX chain {each}', 'build', AT, 'command', False) for each in range(2)]
        notes_store.add_link(conn, extra[0], folded, 'folds', AT, sfx)
        notes_store.add_link(conn, extra[1], extra[0], 'folds', AT, sfx)
        conn.execute('UPDATE asks SET job = CASE id WHEN 2 THEN ? ELSE ? END WHERE session = ?', (given, staged, sfx))
        conn.execute("UPDATE asks SET why = 'Question 4?' WHERE id = 5")
        note = notes_store.add_note(conn, sfx, 'Given', 'Mix.', 'label', 'notice', AT, job=given)
        relabelled = notes_store.add_note(conn, sfx, 'Do it', 'Mix.', 'label', 'notice', AT)
        project_id = store.new_project(conn, 'Mixing', sfx, '2026-10-01', None, '', AT, 'command')
        store.link_job(conn, given, project_id, None)
        conn.execute('UPDATE sessions SET parent = ?, opened_at = ? WHERE id = ?', (sfx, AT, terrain))
        for number in (2, 4, 5):
            conn.execute("INSERT INTO relayed_answers (id, at, session, ask_id, question, words) VALUES (?, ?, ?, ?, ?, "
                         "'Yes.')", (number, AT, sfx, number, f'Question {number}?'))
    merge_in(tmp_path, capsys)
    with write(tmp_path) as conn:
        store.set_stage(conn, staged, 'review', LATER, 'session')
        store.make_current(conn, staged, LATER)
        since = notes_store.add_note(conn, target, 'Since', 'Mix.', 'label', 'notice', LATER, job=staged)
        owner.move_job(conn, given, terrain, LATER, 'terrain', 'effects')
        owner.move_job(conn, given, target, LATER, 'effects', 'terrain')
        notes_store.add_link(conn, folded, job(tmp_path, 'effects request'), 'folds', LATER, target)
        store.set_next_list(conn, target, [], LATER, 'command')
        conn.execute('DELETE FROM asks WHERE id = 5')
        made = store.new_job(conn, target, 'Do it', 'build', LATER, 'command', False)
        notes_store.set_promoted(conn, relabelled, made)
        # finished once and opened again since: on the target's list it would close at the target's next write
        conn.execute('UPDATE sessions SET queue_done = ? WHERE id = ?', (json.dumps([staged, 900]), target))
        # the pruned newest answer's number is another answer's now; terrain was opened anew by the target
        conn.execute("UPDATE relayed_answers SET at = ?, question = 'Mine?' WHERE id = 5", (LATER,))
        conn.execute('UPDATE sessions SET opened_at = ? WHERE id = ?', (LATER, terrain))
    decided, done = undo(tmp_path)
    assert {number: stay.kind for number, stay in decided.jobs.stays.items()} == {
        given: jobs_back.GIVEN, **dict.fromkeys((folded, *extra), jobs_back.FOLDED)}
    assert f'in effects: sessions.py job j{given} --owner sound' == decided.jobs.stays[given].way_out
    assert f'job j{folded} --unfold' in decided.jobs.stays[folded].way_out
    assert jobs_of(tmp_path, sfx) == {staged, listed, job(tmp_path, 'SFX done')}
    assert jobs_of(tmp_path, vfx) == {looks}
    assert query(tmp_path, 'SELECT stage, current, set_aside FROM jobs WHERE id = ?', staged) == [('review', 0, UNDONE_AT)]
    assert query(tmp_path, 'SELECT 1 FROM jobs WHERE owner = ? AND current = 1', target) == []  # nothing promoted
    assert decided.current == staged and 'effects' in decided.run_it_there
    assert (decided.closed_since[listed].how, decided.closed_since[listed].way_out) == (
        'dropped', f'sessions.py job j{listed} reopen')
    assert query(tmp_path, 'SELECT id, owner FROM notes ORDER BY id') == [
        (note, target), (relabelled, sfx), (since, sfx)]
    assert decided.later_notes == {since: sfx} and decided.made_jobs == {relabelled: jobs_back.MadeJob(made, 'effects')}
    assert query(tmp_path, 'SELECT queue_done FROM sessions WHERE id = ?', target) == [('[900]',)]
    assert decided.questions.gone == ((sfx, 5),) and set(decided.questions.stays) == {(sfx, 2)}
    assert (dict(decided.notes.stays)[note].kind, dict(decided.leads.stays)[project_id].kind) == ('with its job',) * 2
    assert query(tmp_path, 'SELECT id, session FROM asks WHERE id IN (2, 4) ORDER BY id') == [(2, target), (4, sfx)]
    assert query(tmp_path, 'SELECT id, session FROM relayed_answers ORDER BY id') == [(2, target), (4, sfx), (5, target)]
    assert query(tmp_path, 'SELECT parent FROM sessions WHERE id = ?', terrain) == [(target,)]
    assert {(each.table, each.reason) for each in done.turned.left} >= {
        ('relayed_answers', jobs_back.ANSWER_STAYS), ('relayed_answers', back.CHANGED), ('sessions', back.CHANGED)}
    with sessions._reading(project(tmp_path)) as conn:
        assert store.open_jobs(conn, sfx)[0]['id'] == staged and sessions_fold.open_folds(conn)[extra[0]] == folded


def test_a_roles_work_and_seat_stay_and_both_places_are_right(tmp_path, monkeypatch, capsys):
    """A role's work put on a chat without the seat, or jobs it had closed taken for such work; a target the undo leaves
    waiting for a role it never joined; a way out that a second role still blocks."""
    board(tmp_path, monkeypatch)
    target, sfx, vfx = (row_of(tmp_path, sid) for sid in (SID_A, SID_B, SID_C))
    terrain, own = row_of(tmp_path, SID_D), job(tmp_path, 'SFX next')
    with write(tmp_path) as conn:
        in_role(conn, 'sounds', sfx, target, holder=sfx)
        conn.execute("UPDATE role_members SET joined_at = '2026-10-07T00:00:00Z', joined_how = 'owner', label = 'mine' "
                     'WHERE member_id = ?', (str(target),))
        for role in ('visuals', 'lights'):
            in_role(conn, role, vfx, terrain, holder=terrain)
        for role in ('sounds', 'visuals', 'lights'):
            work.make_shelf(conn, role)
        led = store.new_project(conn, 'Mixing', vfx, '2026-10-01', None, '', AT, 'command')
        work.set_own_jobs(conn, sfx, [own])
        theirs = set(work.open_ids(conn, sfx)) - {own}
        again, closed = store.new_job(conn, sfx, 'SFX again', 'build', AT, 'command', False), job(tmp_path, 'SFX done')
        store.close_job(conn, again, 'done', AT, 'command')
        noted = notes_store.add_note(conn, sfx, 'Done', 'Mix.', 'label', 'notice', AT, job=closed)
    then = dump(tmp_path)
    merge_in(tmp_path, capsys)
    with write(tmp_path) as conn:
        in_role(conn, 'foley', target, holder=target)
        store.reopen_job(conn, again, LATER, 'command')
        store.close_job(conn, min(theirs), 'done', LATER, 'command')
        store.change_project(conn, led, LATER, 'command', 'lead terrain -> effects', lead=target)
    decided, done = undo(tmp_path, taken=['Sound'])
    assert decided.leads.stays[led].way_out == (
        'in VFX: sessions.py role leave lights, then sessions.py role leave visuals (it takes no work while it waits '
        f'for a role), then in effects: sessions.py project p{led} --lead VFX')
    assert set(decided.jobs.stays) == theirs | {again}
    assert {decided.jobs.back[closed], decided.notes.back[noted]} == {sfx} and closed not in decided.closed_since
    assert query(tmp_path, 'SELECT owner, closed_how FROM jobs WHERE id = ?', closed) == [(sfx, 'done')]
    assert decided.jobs.stays[again].way_out == (
        f'in effects: sessions.py role release sounds, then in {SID_B}: sessions.py role claim sounds')
    now = dump(tmp_path)
    assert now['role_bindings'][('sounds',)] == {**then['role_bindings'][('sounds',)], 'holder': str(target)}
    for role, row in (('sounds', sfx), ('sounds', target), ('visuals', vfx)):
        assert {**now['role_members'][(role, str(row))], 'rowid_': 0} == {
            **then['role_members'][(role, str(row))], 'rowid_': 0}
    assert roles_of(now, target)['visuals'] == 'left'
    assert decided.role_jobs == {}  # its own list keeps them out of the role it took since
    with sessions._reading(project(tmp_path)) as conn:
        assert (work.own_jobs(conn, sfx), work.own_jobs(conn, vfx)) == ({own}, {job(tmp_path, 'VFX log')})
        assert work.own_jobs(conn, target) == set(work.open_ids(conn, target)) - theirs - {again}
        assert standby.refusal_for(conn, SID_A, 'effects') is None
        assert standby.standby_of(conn, sfx).role == 'sounds'
    assert done.rows.names == {sfx: None, vfx: 'VFX'}  # `sound` is a running chat's name


def test_a_decision_read_since_the_merge_goes_back_to_its_chat(tmp_path, monkeypatch, capsys):
    """The fault: reading turns its mark, and the undo takes that for another row and leaves it with the target."""
    board(tmp_path, monkeypatch, asks={'effects': [1], 'SFX': [2], 'VFX': [3]})
    sfx = row_of(tmp_path, SID_B)
    with write(tmp_path) as conn:
        conn.execute("INSERT INTO relayed_answers (at, session, ask_id, question, words, kind) VALUES (?, ?, 2, "
                     "'Question 2?', 'Loud', 'decided')", (AT, sfx))
    merge_in(tmp_path, capsys)
    with write(tmp_path) as conn:
        conn.execute("UPDATE relayed_answers SET kind = 'decided-read'")
        conn.execute('DELETE FROM asks WHERE id = 2')
    undo(tmp_path)
    assert query(tmp_path, 'SELECT session, kind FROM relayed_answers') == [(sfx, 'decided-read')]


def test_two_merges_and_an_adoption_are_undone_in_order(tmp_path, monkeypatch, capsys):
    """An older merge undone first and wrongly; a question lost, or a like one taken, once an adoption renumbered it; a
    chat no longer listed under the target."""
    board(tmp_path, monkeypatch, asks={'effects': [1], 'SFX': [2, 4], 'VFX': [3]})
    sfx, vfx = row_of(tmp_path, SID_B), row_of(tmp_path, SID_C)
    with write(tmp_path) as conn:  # SFX and effects asked the same: no text tells them apart
        conn.execute("UPDATE asks SET why = 'Question 1?' WHERE id = 4")
        conn.execute('UPDATE sessions SET parent = ? WHERE id = ?', (row_of(tmp_path, SID_A), vfx))
        conn.execute("INSERT INTO relayed_answers (at, session, ask_id, question, words) VALUES (?, ?, 4, 'Question 1?', "
                     "'Yes.')", (AT, sfx))
    merged_before(tmp_path, SID_C, ['SFX'], [SID_F], new_name='VFX')  # SFX's merge takes this name over
    merge_in(tmp_path, capsys, '--from', 'SFX', '--note', NOTE)
    first = newest_record(tmp_path)
    monkeypatch.setattr(helpers, 'NOW', helpers.NOW + timedelta(minutes=5))
    merge_in(tmp_path, capsys, '--from', 'VFX', '--note', NOTE)
    second = newest_record(tmp_path)
    new_sid = '7a5b1d93-2d4f-4b60-8c8e-9f1a2b3c4d56'
    write_record(tmp_path, 100, new_sid)  # another chat in the target's window: the target is closed
    assert sessions.run_adopt(tmp_path, helpers.me(tmp_path, new_sid, 100), helpers.NOW, SID_A, state_of=helpers.alive) == 0
    into = row_of(tmp_path, new_sid)
    with pytest.raises(back.UndoRefused, match=f'undo merge {second.id} first'):
        undo(tmp_path, first)
    decided, done = undo(tmp_path, second)
    live = decided.question_numbers[(vfx, 3)]
    assert live != 3 and query(tmp_path, 'SELECT id, why FROM asks WHERE session = ?', vfx) == [(live, 'Question 3?')]
    assert query(tmp_path, 'SELECT ask_last >= ? FROM sessions WHERE id = ?', live, vfx) == [(1,)]
    assert done.rows.names == {vfx: 'VFX'} and done.rows.left == ()
    assert query(tmp_path, 'SELECT parent FROM sessions WHERE id = ?', vfx) == [(into,)]
    assert ('SFX', into) in query(tmp_path, 'SELECT name, target FROM merged_sessions')
    with write(tmp_path) as conn:  # one of the two is closed: which one, nothing says
        conn.execute("DELETE FROM asks WHERE why = 'Question 1?' AND id NOT IN (SELECT ask_id FROM relayed_answers)")
    decided, done = undo(tmp_path, first)
    assert (done.rows.names, set(decided.questions.back), decided.questions.stays[(sfx, 4)].kind) == (
        {sfx: 'sound'}, {(sfx, 2)}, jobs_back.NOT_TOLD_APART)
    assert query(tmp_path, 'SELECT session FROM relayed_answers') == [(into,)]
    assert done.records.names == ('SFX',) and query(tmp_path, 'SELECT name, target FROM merged_sessions') == [('SFX', vfx)]
    with sessions._reading(project(tmp_path)) as conn:
        assert [store.merged_conversation(conn, sid) for sid in (SID_B, SID_E, SID_C)] == [None] * 3


def test_an_old_copy_brings_back_what_it_has_and_another_file_is_refused(tmp_path, monkeypatch, capsys):
    """A copy without the newer tables read as if a table were empty of a chat's rows, or as if no role work moved
    since; a wrong file undone from."""
    board(tmp_path, monkeypatch)
    target, sfx = row_of(tmp_path, SID_A), row_of(tmp_path, SID_B)
    with write(tmp_path) as conn:
        moved = [notes_store.add_note(conn, sfx, 'Read me', 'Mix.', 'label', 'notice', AT, job=each)
                 for each in (None, job(tmp_path, 'SFX done'))]
    merge_in(tmp_path, capsys)
    record = without_marks(tmp_path)
    path = back.snapshot_path(project(tmp_path), record)
    for name in ('//server/share/x.db', path.as_posix(), str(path), '../x.db', 'backup/../../x.db', 'backup\\x.db',
                 'backup//server/x.db', 'backup/C:x.db', 'backup/x.db:stream', 'backup/x.db:y.db', 'x.db', 'backup/x.db\n'):
        with pytest.raises(back.UndoRefused, match='it is not opened'):
            back.snapshot_path(project(tmp_path), dataclasses.replace(record, snapshot=name))
    good = path.read_bytes()
    shutil.copyfile(project(tmp_path) / sessions.DATABASE, path)  # the store after the merge, under the copy's name
    with pytest.raises(back.UndoRefused, match=f'not the one merge {record.id} made'):
        undo(tmp_path, record)
    path.write_bytes(good)
    changed_copy(path, "UPDATE sessions SET conversation_id = 'ffffffff-' || id", 'DELETE FROM former_ids')
    with pytest.raises(back.UndoRefused, match=f'no row {sfx} with the id of a chat it merged'):
        back.read_before(path, record)
    path.write_bytes(good)
    changed_copy(path, f"DELETE FROM jobs WHERE title = 'SFX next' AND owner = {sfx}")  # as made after an older copy
    with pytest.raises(back.UndoRefused, match=f'open jobs or questions of row {sfx} '):
        back.read_before(path, record)
    path.write_bytes(good)
    changed_copy(path, *(f'DROP TABLE {table}' for table in ('role_members', 'role_bindings', 'role_notes', 'role_log')),
                 'DELETE FROM former_ids')
    before = back.read_before(path, record)
    assert 'role_log' in before.absent
    assert next(each for each in before.sources if each.row == sfx).former_ids == (SID_E,)  # the record has it
    with write(tmp_path) as conn:  # the notes to a role's shelf and back, all of it taken back once judged
        since = notes_store.add_note(conn, target, 'Since', 'Mix.', 'label', 'notice', LATER, job=job(tmp_path, 'SFX done'))
        in_role(conn, 'foley', target, holder=target)
        shelf = work.make_shelf(conn, 'foley')
        for places in ((target, shelf), (shelf, target)):
            detail = work.move_work(conn, work.planned_move(conn, 'foley', *places), LATER)
            roles.log(conn, LATER, 'foley', 1, str(target), work.WORK_MOVED, detail)
        decided = jobs_back.decide(conn, before, target)
        assert job(tmp_path, 'SFX done') in decided.jobs.back and decided.later_notes == {}
        assert {number: stay.kind for number, stay in {**decided.notes.stays, **decided.later_stays}.items()} == (
            dict.fromkeys((*moved, since), jobs_back.ROLE_WORK))
        assert decided.notes.stays[moved[1]].way_out == (
            'in effects: sessions.py role release foley, then in sound: sessions.py role claim foley')
        done = jobs_back.put_back(conn, before, decided, record, target, UNDONE_AT, 'effects', 'backup/x.db')
        assert done.failures == ()
        store.rollback(conn)
    changed_copy(path, *(f'DROP TABLE IF EXISTS {table}' for table in (
        'job_links', 'notes', 'refused', 'messages', 'msg_log', 'relayed_answers')), 'PRAGMA user_version = 18')
    before = back.read_before(path, record)
    assert before.schema == 18 and {'notes', 'role_members', 'relayed_answers'} <= set(before.absent)
    decided, _ = undo(tmp_path, record)
    assert set(decided.jobs.back) == set(before.jobs) and jobs_of(tmp_path, sfx) == {
        number for number, was in before.jobs.items() if was.owner == sfx}


def test_rows_the_copy_does_not_tell_are_listed_and_a_good_copy_is_never_refused(tmp_path, monkeypatch, capsys):
    """By time, for a record without row numbers: an older copy's undo that leaves a merged chat's rows with the target
    unsaid; a good copy refused for a row dated before it came; the target's own work since listed as somebody's. With
    them, an older copy with the same open work taken for the merge's own."""
    board(tmp_path, monkeypatch)
    target, sfx, terrain = (row_of(tmp_path, sid) for sid in (SID_A, SID_B, SID_D))
    with write(tmp_path) as conn:
        theirs, mine, late = (store.new_job(conn, row, title, 'build', AT, 'command', False) for row, title in (
            (terrain, 'Theirs'), (target, 'Mine'), (terrain, 'Late')))
        for number in (theirs, mine):
            store.close_job(conn, number, 'done', AT, 'command')
        unread = notes_store.add_note(conn, sfx, 'Unread', 'Mix.', 'label', 'notice', AT)
        led = store.new_project(conn, 'Mixing', None, '2026-10-01', None, '', AT, 'command')
    folder, before_gap = project(tmp_path), tmp_path / 'before_gap.db'
    merge_apply._copy_store(folder, before_gap)
    gap = '2026-10-06T19:30:00Z'
    with write(tmp_path) as conn:
        made = store.new_job(conn, sfx, 'Made', 'build', gap, 'command', False)
        store.close_job(conn, made, 'done', gap, 'command')
        for number, source in ((theirs, 'terrain'), (mine, 'effects')):  # as a role's work moves a closed job
            conn.execute('UPDATE jobs SET owner = ? WHERE id = ?', (sfx, number))
            store._history(conn, number, 'done', gap, 'command', f'moved from {source} to SFX')
        noted = notes_store.add_note(conn, sfx, 'Gap', 'Mix.', 'label', 'notice', gap, origin_from=terrain)
        notes_store.mark_notes_read(conn, [unread], gap, sfx)
        store.change_project(conn, led, gap, 'command', 'lead none -> SFX', lead=sfx)
        message = msg_store.insert_message(conn, msg_store.Message(
            id=0, from_member='codex-1', from_harness='codex', to_member=str(sfx), to_role=None, kind='note',
            reply_to=None, body='Mixed.', body_hash='0' * 64, created_at=gap, collected_at=None, collected_by=None,
            body_cleared_at=None))
    merge_in(tmp_path, capsys)
    record = newest_record(tmp_path)
    path = back.snapshot_path(folder, record)
    good = path.read_bytes()
    with write(tmp_path) as conn:
        owner.move_job(conn, late, target, LATER, 'effects', 'terrain')
        notes_store.add_note(conn, target, 'Since', 'Mix.', 'label', 'notice', LATER)
        carried = notes_store.add_note(conn, target, 'Carried in', 'Mix.', 'label', 'notice', gap)
        running = store.new_job(conn, target, 'While it ran', 'build', record.at, 'command', False)
    path.write_bytes(before_gap.read_bytes())
    code, said = dry_undo(tmp_path, capsys, record)
    assert code == 1 and f'is not the one merge {record.id} made' in said and '(its last row numbers are not those' in said
    path.write_bytes(good)
    with closing(sqlite3.connect(path)) as copy, copy:  # every row number the same: only that the note was read is not yet in it
        copy.execute('UPDATE notes SET read_by = NULL, read_at = NULL WHERE id = ?', (unread,))
    code, said = dry_undo(tmp_path, capsys, record)
    assert code == 1 and '(which of its rows were read is not what the merge took down: notes)' in said
    path.write_bytes(before_gap.read_bytes())
    record = without_marks(tmp_path)
    with write(tmp_path) as conn:
        decided = jobs_back.decide(conn, back.read_before(path, record), target)
    assert decided.unknown == jobs_back.Unknown({
        ('jobs', 'owner'): (theirs, mine, made, running), ('notes', 'owner'): (noted, carried),
        ('notes', 'read_by'): (unread,), ('projects', 'lead'): (led,), ('messages', 'to_member'): (message,)}, True, False)
    code, said = dry_undo(tmp_path, capsys, record)
    assert code == 0 and said.count('  this merge kept no row numbers: ') == 1 and f'  job j{theirs}, j{mine}, j{made}, j{running} (4)\n' in said and f'  the reader of note n{unread} (1)\n' in said
    assert '  the copy may be older than the merge: ' in said and ': 9 rows' not in said and '  9 rows of the merge' in said
    path.write_bytes(good)
    decided, _ = undo(tmp_path, record)
    assert decided.unknown == jobs_back.Unknown({('jobs', 'owner'): (running,), ('notes', 'owner'): (carried,)}, False,
                                                False)
    assert {theirs, mine, made} <= decided.jobs.back.keys() and {noted, unread} <= decided.notes.back.keys()


@pytest.mark.parametrize('at', ['2026-09-01T00:00:00Z', '2026-11-01T00:00:00Z'])
def test_the_rows_between_the_copy_and_the_write_are_told_by_number_at_any_clock(tmp_path, monkeypatch, capsys, at):
    """A good copy refused, a row written while the merge ran left unsaid, or the target's work since listed, because a
    clock was set back or ahead; rows unsaid when the numbers no longer hold."""
    board(tmp_path, monkeypatch)
    target, sfx, terrain = (row_of(tmp_path, sid) for sid in (SID_A, SID_B, SID_D))
    with write(tmp_path) as conn:
        theirs, given, back_again = (store.new_job(conn, terrain, title, 'build', AT, 'command', False)
                                     for title in ('Theirs', 'Given', 'Back again'))
        for number in (theirs, back_again):
            store.close_job(conn, number, 'done', AT, 'command')
        read = notes_store.add_note(conn, target, 'Read', 'Mix.', 'label', 'notice', AT)
        notes_store.mark_notes_read(conn, [read], AT, target)
        unread, late_read = (notes_store.add_note(conn, sfx, 'Unread', 'Mix.', 'label', 'notice', AT) for _ in range(2))
        led = store.new_project(conn, 'Mixing', None, '2026-10-01', None, '', AT, 'command')
    real, rows = store._copy, {}

    def moved(conn, number, source, into, words):
        conn.execute('UPDATE jobs SET owner = ? WHERE id = ?', (into, number))
        store._history(conn, number, 'done', at, 'command', f'moved from {words}')

    def message(conn, to):
        return msg_store.insert_message(conn, msg_store.Message(
            id=0, from_member='codex-1', from_harness='codex', to_member=str(to), to_role=None, kind='note', reply_to=None,
            body='Mixed.', body_hash='0' * 64, created_at=at, collected_at=None, collected_by=None, body_cleared_at=None))

    def copy_then_write(conn, path):
        real(conn, path)
        with write(tmp_path) as other:
            moved(other, theirs, terrain, target, 'terrain to effects')
            moved(other, back_again, terrain, sfx, 'terrain to VIS')
            other.execute('UPDATE jobs SET owner = ? WHERE id = ?', (terrain, back_again))
            rows['note'] = notes_store.add_note(other, sfx, 'Gap', 'Mix.', 'label', 'notice', at)
            rows['theirs'] = notes_store.add_note(other, terrain, 'Asked', 'Mix.', 'label', 'notice', at, origin_from=sfx)
            notes_store.mark_notes_read(other, [unread], at, sfx)
            store.change_project(other, led, at, 'command', 'lead none -> effects', lead=target)
            rows['message'] = message(other, sfx)
    monkeypatch.setattr(store, '_copy', copy_then_write)
    merge_in(tmp_path, capsys)
    monkeypatch.setattr(store, '_copy', real)
    record = newest_record(tmp_path)
    kept = record.counts['copy']
    assert kept['notes'] == [late_read, rows['theirs']] and kept['read'] == {'notes': [unread], 'messages': []}
    assert kept['jobs'] == [back_again] * 2 and kept['job_history'][0] < kept['job_history'][1]
    with write(tmp_path) as conn:
        owner.move_job(conn, given, target, at, 'effects', 'terrain')
        owner.move_job(conn, back_again, target, at, 'effects', 'terrain')
        store.new_job(conn, target, 'Since', 'build', at, 'command', False)
        store.record_merge(conn, terrain, 'terrain', '', '', {}, [], [], '2026-12-01T00:00:00Z')  # undone since
        store._history(conn, theirs, 'done', '2026-12-01T00:00:00Z', 'command', 'moved from effects (merge)')
        notes_store.add_note(conn, target, 'Carried in', 'Mix.', 'label', 'notice', at)
        notes_store.mark_notes_read(conn, [late_read], at, target)
        message(conn, target)
    expected = {('jobs', 'owner'): (theirs,), ('notes', 'owner'): (rows['note'],), ('notes', 'origin_from'): (rows['theirs'],),
                ('notes', 'read_by'): (unread,), ('projects', 'lead'): (led,), ('messages', 'to_member'): (rows['message'],)}
    code, said = dry_undo(tmp_path, capsys, record)
    assert code == 0 and '  6 rows written or given on while the merge ran (' in said
    assert 'cannot be told for sure' not in said and 'may be older' not in said
    path = back.snapshot_path(project(tmp_path), record)
    with write(tmp_path) as conn:
        assert jobs_back.decide(conn, back.read_before(path, record), target).unknown == jobs_back.Unknown(expected, False)
        numbers = query(tmp_path, 'SELECT MAX(id) FROM notes')[0][0]
        conn.execute("UPDATE merges SET counts = json_set(counts, '$.copy.notes[1]', ?)", (numbers + 1,))
    record = newest_record(tmp_path)
    code, said = dry_undo(tmp_path, capsys, record)
    assert code == 0 and said.count('counts fewer rows now than this merge left') == 1 and ': which notes were ' in said
    decided, _ = undo(tmp_path, record)
    assert decided.unknown.by_time == ('notes',) and decided.unknown.rows[('jobs', 'owner')] == (theirs,)
    assert (rows['note'] in decided.unknown.rows.get(('notes', 'owner'), ())) == (at < AT)


def test_a_job_that_stays_gives_the_merges_name_up(tmp_path, monkeypatch, capsys):
    """The target's own queue called by the name of the chat that is back; a chat really called so renamed."""
    board(tmp_path, monkeypatch, titled=False)
    target, own = row_of(tmp_path, SID_A), job(tmp_path, 'effects request')
    with write(tmp_path) as conn:
        conn.execute("UPDATE jobs SET owner_name = 'mix' WHERE owner = ?", (target,))
    merge_in(tmp_path, capsys, '--from', 'SFX', '--name', 'SFX', '--note', NOTE)
    with write(tmp_path) as conn:
        since = store.new_job(conn, target, 'Since', 'build', LATER, 'command', False)
        conn.execute('UPDATE jobs SET owner_name = ? WHERE id = ?', ('SFX', since))
    record = newest_record(tmp_path)
    mine = [number for number, in query(tmp_path, "SELECT id FROM jobs WHERE owner_name = 'SFX' AND title LIKE 'effects%'")]
    code, said = dry_undo(tmp_path, capsys, record)
    assert code == 0 and f"  {len(mine) + 1} open jobs had the merge's new name as queue name: " in said
    before = back.read_before(back.snapshot_path(project(tmp_path), record), record)
    with write(tmp_path) as conn:
        assert jobs_back.decide(conn, before, target, called='sfx').queue_names == {}
        assert jobs_back.decide(conn, before, target, called='effects').queue_names[since] == 'effects'
        decided = jobs_back.decide(conn, before, target)
        put_records_back = back.put_records_back
        with monkeypatch.context() as patch:
            patch.setattr(back, 'put_records_back', lambda conn, *rest: conn.execute(
                "UPDATE jobs SET owner_name = 'x' WHERE id = ?", (own,)) and put_records_back(conn, *rest))
            assert jobs_back.put_back(conn, before, decided, record, target, UNDONE_AT, 'effects', 'x.db').failures == (
                f'job {own}: queue name x, planned mix',)
        store.rollback(conn)
    undo(tmp_path, record)
    assert own in mine and query(tmp_path, 'SELECT id, owner_name FROM jobs WHERE owner = ? AND closed_at IS NULL ORDER BY id',
                                 target) == [*((number, 'mix') for number in mine), (since, SID_A[:8])]


def test_a_note_apart_from_its_job_is_told_for_what_it_is(tmp_path, monkeypatch, capsys):
    """The target's note left unsaid on a job another chat gets back, or it and a note since called rows of the merge's
    own run, whose chat nobody knows."""
    board(tmp_path, monkeypatch)
    target, sfx = row_of(tmp_path, SID_A), row_of(tmp_path, SID_B)
    goes = job(tmp_path, 'SFX next')
    with write(tmp_path) as conn:
        in_role(conn, 'sounds', sfx, holder=sfx)
        work.set_own_jobs(conn, sfx, [goes])
        before_it, since_it, made = (notes_store.add_note(conn, target, 'Mine', 'Mix.', 'label', 'notice', AT, job=on)
                                     for on in (goes, None, goes))
        notes_store.set_promoted(conn, made, job(tmp_path, 'effects request'))
    merge_in(tmp_path, capsys)
    stays = job(tmp_path, 'SFX request')
    with write(tmp_path) as conn:
        notes_store.set_note_job(conn, since_it, goes)
        notes_store.add_note(conn, target, 'Since', 'Mix.', 'label', 'notice', LATER, job=stays)
    record = newest_record(tmp_path)
    code, said = dry_undo(tmp_path, capsys, record)
    own = f"effects's own from before the merge, on j{goes}, which goes back to sound: "
    assert code == 0 and 'while the merge ran' not in said and f'  n{made}: {own}no command moves it\n' in said
    assert f'  n{before_it}, n{since_it}: {own}in effects: sessions.py relabel n<N> --into j<M> puts it on ' in said
    before = back.read_before(back.snapshot_path(project(tmp_path), record), record)
    with write(tmp_path) as conn:
        decided = dataclasses.replace(jobs_back.decide(conn, before, target), own_notes={})
        failures = jobs_back.put_back(conn, before, decided, record, target, UNDONE_AT, 'effects', 'x.db').failures
        store.rollback(conn)
    assert len(failures) == 3 and failures[0] == (
        f'note {before_it}: with row {target} on j{goes}, which goes back, and in no list')
    decided, _ = undo(tmp_path, record)
    assert set(decided.jobs.stays) == {found for found, in ids(tmp_path, 'SFX request')}
    assert query(tmp_path, 'SELECT DISTINCT owner FROM notes') == [(target,)]
    assert helpers.cli(tmp_path, 'relabel', f'n{since_it}', '--into', f"j{job(tmp_path, 'effects request')}",
                       CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0


def test_one_text_asked_twice_never_costs_the_target_its_own_question(tmp_path, monkeypatch, capsys):
    """The target's own open question given to a merged chat, or closed by the printed way out; two merged chats' claim on
    one question that ends the undo."""
    board(tmp_path, monkeypatch, asks={'effects': [2], 'SFX': [2], 'VFX': [2]})
    target, sfx, vfx = (row_of(tmp_path, sid) for sid in (SID_A, SID_B, SID_C))
    merge_in(tmp_path, capsys)
    record = newest_record(tmp_path)
    before = back.read_before(back.snapshot_path(project(tmp_path), record), record)

    def left(asked, *gone, **changes):
        """The questions once those numbers were withdrawn, put back and rolled back."""
        with write(tmp_path) as conn:
            for number in gone:
                conn.execute('DELETE FROM asks WHERE session = ? AND id = ?', (target, number))
            seen = dataclasses.replace(before, **{'questions': tuple(
                each for each in before.questions if each.owner in asked), **changes})
            decided = jobs_back.decide(conn, seen, target)
            jobs_back.put_back(conn, seen, decided, record, target, UNDONE_AT, 'effects', 'x.db')
            store.rollback(conn)
        return decided.questions
    first, second = before.ask_maps[sfx][2], before.ask_maps[vfx][2]
    withdrawn = left((sfx,), first, second)
    assert withdrawn.gone == ((sfx, 2),) and not withdrawn.back and not withdrawn.stays
    unmapped = left((sfx,), first, second, ask_maps={})
    assert not unmapped.back and not unmapped.stays
    twice = left((sfx, vfx), second, ask_maps={sfx: {2: first}, vfx: {2: first}})
    assert not twice.back and {key: stay.kind for key, stay in twice.stays.items()} == dict.fromkeys(
        ((sfx, 2), (vfx, 2)), jobs_back.NOT_TOLD_APART)
    assert all('ask --done' not in stay.way_out for stay in twice.stays.values())


def test_two_sources_each_get_their_own_and_a_fold_across_them_stays(tmp_path, monkeypatch, capsys):
    """One source's row given to the other; a fold left with two owners; questions of one number mixed up."""
    board(tmp_path, monkeypatch, asks={'effects': [1], 'SFX': [2], 'VFX': [2]})
    target, sfx, vfx = (row_of(tmp_path, sid) for sid in (SID_A, SID_B, SID_C))
    merge_in(tmp_path, capsys)
    old, new = job(tmp_path, 'SFX request'), job(tmp_path, 'VFX log')
    with write(tmp_path) as conn:
        conn.execute("UPDATE asks SET why = why || '' WHERE session = ?", (target,))
        notes_store.add_link(conn, old, new, 'folds', LATER, target)
        in_role(conn, 'foley', target, holder=target)
    decided, _ = undo(tmp_path)
    assert set(decided.jobs.stays) == {old, new} and jobs_of(tmp_path, vfx) == set()
    returned = jobs_of(tmp_path, sfx)
    assert old not in returned and set(decided.role_jobs['foley']) < returned
    numbers = decided.question_numbers
    assert numbers[(sfx, 2)] == 2 and numbers[(vfx, 2)] > 2
    assert query(tmp_path, 'SELECT session, id FROM asks WHERE session != ? ORDER BY session', target) == sorted(
        [(sfx, 2), (vfx, numbers[(vfx, 2)])])
    assert [json.loads(row[0]) for row in query(tmp_path, 'SELECT sources FROM merges')] == [[]]


def test_a_row_outside_the_plan_that_changed_fails_the_proof(tmp_path, monkeypatch, capsys):
    """A stray write between the undo's writers and its proof committed unseen."""
    board(tmp_path, monkeypatch)
    target, sfx = row_of(tmp_path, SID_A), row_of(tmp_path, SID_B)
    own = job(tmp_path, 'effects request')
    with write(tmp_path) as conn:
        for to in (target, sfx):
            message = msg_store.insert_message(conn, msg_store.Message(
                id=0, from_member='codex-1', from_harness='codex', to_member=str(to), to_role=None, kind='note',
                reply_to=None, body='Mixed.', body_hash='0' * 64, created_at=AT, collected_at=None, collected_by=None,
                body_cleared_at=None))
        kept = notes_store.add_note(conn, target, 'Mine', 'Mine.', 'label', 'notice', AT)
        led = store.new_project(conn, 'Mine', target, '2026-10-01', None, '', AT, 'command')
    merge_in(tmp_path, capsys)
    record = newest_record(tmp_path)
    before = back.read_before(back.snapshot_path(project(tmp_path), record), record)
    put_records_back = back.put_records_back
    seen = {}
    for spoil in ('SELECT 1', f'UPDATE jobs SET owner = {sfx} WHERE id = {own}', f'DELETE FROM jobs WHERE id = {own}',
                  f'UPDATE asks SET session = {sfx} WHERE session = {target}', "UPDATE messages SET to_member = '900'",
                  f'UPDATE notes SET owner = {sfx} WHERE id = {kept}', f'UPDATE projects SET lead = NULL WHERE id = {led}',
                  f'INSERT INTO asks (session, id, run, why, at) VALUES ({target}, 90, "", "", "")'):
        def spoiled(conn, *rest, statement=spoil):
            conn.execute(statement)
            return put_records_back(conn, *rest)

        monkeypatch.setattr(back, 'put_records_back', spoiled)
        with write(tmp_path) as conn:
            decided = jobs_back.decide(conn, before, target)
            seen[spoil] = jobs_back.put_back(conn, before, decided, record, target, UNDONE_AT, 'effects', 'x.db').failures
            store.rollback(conn)
    clean, given, deleted, asked, sent, noted, lead, added = seen.values()
    assert clean == ()
    assert given == (f'job {own}: with row {sfx}, planned for row {target}',)
    assert deleted == (f'job {own}: no longer in the database',)
    assert asked == (f'question ({target}, 1): no longer in the database',
                     f'question ({sfx}, 1): there now with row {sfx}, in no plan')
    assert len(sent) == 2 and sent[1] == f'message to_member {message}: with row 900, planned for row {sfx}'
    assert noted == (f'note {kept}: with row {sfx}, planned for row {target}',)
    assert lead == (f'project {led}: with row None, planned for row {target}',)
    assert added == (f'question ({target}, 90): there now with row {target}, in no plan',)
