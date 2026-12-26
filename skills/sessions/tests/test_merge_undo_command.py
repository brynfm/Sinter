"""Tests for merge --undo N through the command line: what the dry run says, who may, and the way back out of a failed
apply. Every path sits in the test's temp folder."""
import hashlib
import json
from pathlib import Path

import pytest

import helpers
import sessions
import sessions_merge_back as back
import sessions_merge_back_jobs as jobs_back
import sessions_merge_undo
import sessions_msg_store as msg_store
import sessions_notes_store as notes_store
import sessions_owner as owner
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
from helpers import SID_A, SID_B, SID_C, SID_D, cli, jsonl, project, title, write_record, write_transcript
from test_merge_apply import FROM, backups, files_of, in_role, query, row_of, two_files
from test_merge_plan import AT, SID_F, board
from test_merge_undo import LATER, job, jobs_of, merge_in, newest_record, write


def undo(root, capsys, number, *words, sid=SID_A, pid='100'):
    capsys.readouterr()
    code = cli(root, 'merge', '--undo', str(number), *words, CLAUDE_CODE_SESSION_ID=sid, CLAUDE_PID=pid)
    return code, capsys.readouterr().out.splitlines()


def plan_of(root, capsys, number, **who):
    code, lines = undo(root, capsys, number, **who)
    assert code == 0, lines
    return next(line.split()[1] for line in lines if line.startswith('plan ')), lines


def backups_folder(root, number):
    snapshot, = query(root, 'SELECT snapshot FROM merges WHERE id = ?', number)[0]
    return project(root) / '.claude' / 'session-roles' / snapshot.removesuffix('.db')


def under(lines, head):
    """The lines of the part whose head starts so."""
    start = next(at for at, line in enumerate(lines) if line.startswith(head)) + 1
    return [line for line in lines[start:next((at for at in range(start, len(lines)) if not lines[at].startswith(
        '  ')), len(lines))]]


def has(lines, *words):
    return any(all(word in line for word in words) for line in lines)


def test_the_dry_run_names_every_kind_and_only_its_own_plan_is_applied(tmp_path, monkeypatch, capsys):
    """A kind of row left with the target unsaid; a dry run that writes; an apply of what nobody was shown; an undone
    merge that still hides a chat or is undone twice."""
    board(tmp_path, monkeypatch, coordinator={}, asks={'effects': [1], 'SFX': [2, 1], 'VFX': [3]})
    claude, audio = two_files(tmp_path)
    target, sfx, vfx, terrain = (row_of(tmp_path, sid) for sid in (SID_A, SID_B, SID_C, SID_D))
    current = query(tmp_path, "SELECT id FROM jobs WHERE title = 'SFX request' ORDER BY id")[1][0]
    with write(tmp_path) as conn:
        loose, read = (notes_store.add_note(conn, sfx, 'Loose', 'Mix.', 'label', 'notice', AT) for _ in range(2))
        mine = store.new_project(conn, 'Mixing', sfx, '2026-10-01', None, '', AT, 'command')
        for role in ('visuals', 'sounds'):
            in_role(conn, role, *((vfx,) if role == 'visuals' else (sfx, terrain)), holder=vfx if role == 'visuals' else terrain)
            work.make_shelf(conn, role)
        in_role(conn, 'lights', sfx, holder=sfx)
        roles.move_seat(conn, 'lights', 1, holder=None, reserved_for=str(sfx), fence_hash=None, claim_tip=None, since=AT)
        kept = work.open_ids(conn, vfx)[0]
        store.make_current(conn, current, AT)
        shut, also = ([store.new_job(conn, chat, title, 'build', AT, 'command', False) for title in ('One', 'Two')]
                      for chat in (vfx, sfx))
        store.set_key_flag(conn, SID_B, True)
        msg_store.log(conn, AT, str(sfx), 'send', {})
    merge_in(tmp_path, capsys)
    number = newest_record(tmp_path).id
    given, stays, closed = job(tmp_path, 'SFX next'), kept, query(
        tmp_path, "SELECT id FROM jobs WHERE title = 'SFX request' ORDER BY id")[0][0]
    with write(tmp_path) as conn:
        owner.move_job(conn, given, terrain, LATER, 'terrain', 'effects')
        for each in (closed, *shut, *also):
            store.close_job(conn, each, 'dropped', LATER, 'command', 'off the next list')
        since = notes_store.add_note(conn, target, 'Since', 'Mix.', 'label', 'notice', LATER, job=closed)
        notes_store.mark_notes_read(conn, [read], LATER, target)
        conn.execute('INSERT INTO role_log (role, revision, member_id, at, action, detail) VALUES (?, 1, ?, ?, ?, ?)',
                     ('visuals', str(target), LATER, work.WORK_MOVED, json.dumps({'notes': [read]})))
    claude.write_bytes(claude.read_bytes() + b'More.\n')
    kept_files = {path: path.read_bytes() for path in (claude, audio)}
    then = files_of(tmp_path)
    plan, lines = plan_of(tmp_path, capsys, number)
    assert files_of(tmp_path) == then
    text = '\n'.join(lines)
    assert lines[1:3] == ['the undo changes no file: 2 files the merge changed are listed at the end, to be put back by hand '
                          '(1 of them changed again since)', 'back:']
    back, stay, told = under(lines, 'back:'), under(lines, 'stays with effects'), under(lines, 'only told')
    chat = 'sound'
    assert has(back, f'{chat}: ', 'open job', 'notes', 'question', 'project lead') and has(back, f'p{mine} Mixing')
    # one line for all whose reason and way out are the same, each number in it
    assert has(back, f'{chat}: j{closed}, j{also[0]}, j{also[1]} back closed, dropped', f'after the undo, in {chat}: sessions.py job j<N> reopen')
    assert has(stay, f'j{shut[0]}, j{shut[1]}: it is', 'in effects: sessions.py job j<N> reopen, then in effects: sessions.py role release visuals')
    assert has(back, 'written since', f'n{since}') and has(back, f'n{loose}') and has(back, 'before the merge)', 'a1')
    assert has(back, f'no current job; before the merge it was j{current}: after the undo, in {chat}: sessions.py job j{current} current')
    assert has(told, 'not brought back', 'triage stamp', 'sessions.py triage done') and has(told, f"{chat}'s key flag")
    assert has(under(lines, 'records that go on'), '1 message log line: ', 'name effects')
    assert has(back, 'place in role sounds') and has(back, 'VFX')
    assert has(stay, f'j{stays}', 'role release visuals', 'role claim visuals') and has(stay, 'keeps the seat of role visuals')
    assert has(stay, f'n{read}: ', 'read already, stays') and has(stay, 'keeps its note', 'Effects lead.')
    assert has(under(lines, 'neither:'), f'j{given}: with terrain now')
    assert has(told, "terrain's wait on sound names effects now", f'wait --on {chat}') and has(told, "VFX's wait on sound", f'wait --on {chat}')
    assert has(told, f'in {chat}: sessions.py role leave sounds (', f'wait --on {chat}')  # refused while it is on standby
    assert has(stay, 'role lights, kept for sound', f'the user, in their own terminal: sessions.py role claim lights --takeover --to {chat}')
    files = under(lines, 'files')
    assert has(files, 'CLAUDE.md: changed since the merge') and has(files, '-Owner: `effects`.') and has(files, '+Owner: `VFX`.')
    manifest = backups_folder(tmp_path, number) / 'manifest.json'
    good, secret = manifest.read_bytes(), tmp_path / 'secret.txt'
    secret.write_text('Kept apart.\n', encoding='utf-8')
    entries = json.loads(good)
    elsewhere = (secret.as_posix(), str(secret), '../secret.txt', 'docs/../../secret.txt', 'C:secret.txt', 'CLAUDE.md:stream')
    manifest.write_text(json.dumps([*entries, *({'path': path, 'pre': 'x', 'post': hashlib.sha256(
        secret.read_bytes()).hexdigest()} for path in elsewhere)]), encoding='utf-8')
    opened, read_bytes = [], Path.read_bytes
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'read_bytes', lambda path: opened.append(path) or read_bytes(path))
        named = under(undo(tmp_path, capsys, number)[1], 'files')
    assert [line.count('not opened') for line in named if 'secret' in line or 'stream' in line] == [1] * 6
    assert opened and not [path for path in opened if 'secret' in str(path) or 'stream' in str(path)]
    manifest.write_bytes(good)
    assert undo(tmp_path, capsys, number, '--apply', '--plan', '0' * 12) == (
        1, ['plan changed since the dry run: run the dry run again'])
    with write(tmp_path) as conn:  # work that goes on moves nothing: the same plan
        store.set_stage(conn, job(tmp_path, 'effects request'), 'review', LATER, 'session')
    assert plan_of(tmp_path, capsys, number)[0] == plan
    with write(tmp_path) as conn:
        owner.move_job(conn, given, target, LATER, 'effects', 'terrain')
    changed = files_of(tmp_path)
    assert undo(tmp_path, capsys, number, '--apply', '--plan', plan)[0] == 1 and files_of(tmp_path) == changed
    plan, lines = plan_of(tmp_path, capsys, number)
    assert has(under(lines, 'stays with'), f'j{given}', f'in effects: sessions.py job j{given} --owner ')
    code, applied = undo(tmp_path, capsys, number, '--apply', '--plan', plan)
    assert {path: path.read_bytes() for path in kept_files} == kept_files
    assert code == 0 and has(applied, f'resume {chat}') and applied[1:len(lines) - 3] == lines[1:-3], text
    assert closed in jobs_of(tmp_path, sfx) and [name for name in backups(tmp_path) if name.startswith(f'pre-undo-{number}-')]
    code, again = undo(tmp_path, capsys, number)
    assert code == 1 and has(again, f'merge {number} was undone 2026-')
    assert under(again, 'files') == under(applied, 'files')
    capsys.readouterr()
    assert cli(tmp_path, 'merge', '--check', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    checked = capsys.readouterr().out
    assert '  1 file still as the merge left it: sessions.py merge --undo ' in checked
    assert f'merge {number} at ' in checked and 'undone' in checked and 'open now' not in checked


def test_only_the_target_and_the_coordinator_undo_and_the_target_is_told(tmp_path, monkeypatch, capsys):
    """Any chat, or a merged chat's own open tab, takes a merge apart; a running target loses its current job, or a
    grant its jobs, to another chat; a later merge is skipped over."""
    board(tmp_path, monkeypatch, coordinator={})
    write_record(tmp_path, 104, SID_F)
    merge_in(tmp_path, capsys, '--from', 'SFX', '--note', 'Both.')
    number, target = newest_record(tmp_path).id, row_of(tmp_path, SID_A)
    assert undo(tmp_path, capsys, number)[1][1] == 'the undo changes no file'
    assert under(undo(tmp_path, capsys, number)[1], 'stays with effects:') and 'nothing' not in '\n'.join(
        undo(tmp_path, capsys, number)[1])
    write_record(tmp_path, 105, SID_B)
    for sid, pid in ((SID_F, '104'), (SID_B, '105')):
        with monkeypatch.context() as patch:
            patch.setattr(back, 'read_before', None)  # its copy is not opened
            for words in ((), ('--apply', '--plan', '0' * 12)):
                code, lines = undo(tmp_path, capsys, number, *words, sid=sid, pid=pid)
                assert code == 1 and [line.split(':')[0] for line in lines[1:]] == [
                    f'  only the chat merge {number} went into, or the coordinator, undoes it', 'plan id'], lines
    assert newest_record(tmp_path).id == number
    current = job(tmp_path, 'SFX next')
    with write(tmp_path) as conn:
        store.make_current(conn, current, LATER)
        data = store.read_coordinator(conn)
        grant = {'name': 'effects', 'count': 1, 'tasks': f'j{current}', 'granted': LATER, 'pid': 100, 'procStart': None}
        store.write_coordinator(conn, {**data, 'grants': {SID_A: grant}}, LATER)
        number_later = store.record_merge(conn, target, 'effects', 'plan01', 'backup/x.db', {}, [
            {'ids': ['8b6c2e04-3e5a-4c71-9d9f-a02b3c4d5e67'], 'name': 'old', 'registered': 'old'}], ['old'], LATER)
    code, lines = undo(tmp_path, capsys, number, sid=SID_D, pid='103')
    assert code == 1 and not has(lines, 'or the coordinator') and has(lines, f'undo merge {number_later} first') and lines[-1].startswith('plan id: none')
    with write(tmp_path) as conn:
        conn.execute('DELETE FROM merged_sessions WHERE merge_id = ?', (number_later,))
        conn.execute('DELETE FROM merges WHERE id = ?', (number_later,))
    code, lines = undo(tmp_path, capsys, number, sid=SID_D, pid='103')
    assert code == 1 and has(lines, f'j{current}', 'run it in effects') and has(lines, 'holds a grant', f'j{current}')
    with write(tmp_path) as conn:
        held = store.read_coordinator(conn)
    helpers.seat_codex(project(tmp_path))
    code, lines = undo(tmp_path, capsys, number)
    assert code == 1 and has(lines, 'holds a grant', f'j{current}')  # a grant outlives the seat's move out of Claude
    with write(tmp_path) as conn:
        conn.execute("DELETE FROM role_bindings WHERE role = 'coordinator'")
        store.write_coordinator(conn, {**held, 'grants': {}}, LATER)
    code, lines = undo(tmp_path, capsys, number)
    assert code == 0 and has(under(lines, 'stays with'), f'effects: its current job j{current} goes back; it has none then')
    with write(tmp_path) as conn:
        store.make_current(conn, job(tmp_path, 'effects request'), LATER)
    plan, _ = plan_of(tmp_path, capsys, number, sid=SID_D, pid='103')
    code, lines = undo(tmp_path, capsys, number, '--apply', '--plan', plan, sid=SID_D, pid='103')
    assert code == 0 and 'effects has a note about it' in lines, lines
    (title, text), = query(tmp_path, 'SELECT title, text FROM notes WHERE owner = ?', target)
    assert 'undone by terrain' in title and f'j{current}' in text and '; 1 closed job. ' in text
    assert f"j{job(tmp_path, 'SFX done')}" not in text


def test_an_undone_merges_new_name_leads_to_nobody(tmp_path, monkeypatch, capsys):
    """A wait meant for the chat that is back put on the one it had been merged into, which the merge had named so."""
    board(tmp_path, monkeypatch, registered='SFX')
    with write(tmp_path) as conn:
        conn.execute('DELETE FROM waits')
    merge_in(tmp_path, capsys, '--from', 'SFX', '--name', 'SFX', '--note', 'Both.')
    number = newest_record(tmp_path).id
    plan, _ = plan_of(tmp_path, capsys, number)
    assert undo(tmp_path, capsys, number, '--apply', '--plan', plan)[0] == 0
    with pytest.raises(sessions.Refusal, match='called SFX'):
        sessions.run_wait(tmp_path, helpers.me(tmp_path, SID_D, 103), helpers.NOW, 'SFX', 'the mix', 'go on', False,
                          state_of=helpers.alive)
    assert query(tmp_path, 'SELECT 1 FROM waits') == []


def test_two_chats_of_one_name_are_told_apart_in_every_line(tmp_path, monkeypatch, capsys):
    """A command sent to the wrong one of two chats, or a history that says a job came back from itself: the merge gave
    the target a merged chat's own name."""
    board(tmp_path, monkeypatch)
    target, sfx = row_of(tmp_path, SID_A), row_of(tmp_path, SID_B)
    with write(tmp_path) as conn:
        in_role(conn, 'visuals', sfx, holder=sfx)
        work.make_shelf(conn, 'visuals')
        work.set_own_jobs(conn, sfx, [job(tmp_path, 'SFX next')])
        led = store.new_project(conn, 'Mixing', sfx, '2026-10-01', None, '', AT, 'command')
    merge_in(tmp_path, capsys, '--from', 'sound', '--name', 'SOUND', '--note', 'Both.')
    number, goes, shown = newest_record(tmp_path).id, job(tmp_path, 'SFX next'), SID_A[:8]
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'SOUND')))  # as the merge's apply asks
    assert has(plan_of(tmp_path, capsys, number)[1], 'without its name sound', f'in {shown}, /rename')
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'effects')))
    plan, lines = plan_of(tmp_path, capsys, number)
    assert has(under(lines, f'stays with {shown}: '),
               f'in {shown}: sessions.py role release visuals, then in sound: sessions.py role claim visuals')
    assert has(lines, f'{shown} keeps the seat of role visuals, which sound held')
    assert has(lines, f"terrain's wait on sound names {shown} now")
    assert not [line for line in lines if 'SOUND' in line or 'in sound: sessions.py role release' in line]
    code, applied = undo(tmp_path, capsys, number, '--apply', '--plan', plan)
    assert code == 0 and not has(applied, 'SOUND')
    said = f'back from the chat it was merged into (merge {number} undone)'
    assert query(tmp_path, 'SELECT note FROM job_history WHERE job = ? ORDER BY rowid DESC LIMIT 1', goes) == [(said,)]
    assert query(tmp_path, 'SELECT change FROM project_history WHERE project = ? ORDER BY rowid DESC LIMIT 1', led) == [
        (f'lead {said}',)]


def test_what_an_undo_does_not_take_is_refused_by_name(tmp_path, monkeypatch, capsys):
    """A word of merge ignored beside --undo; a merge whose chat was forgotten, or a missing number, undone from nothing;
    a failed copy that lets the undo go on."""
    board(tmp_path, monkeypatch, coordinator={})
    merge_in(tmp_path, capsys)
    number, target = newest_record(tmp_path).id, row_of(tmp_path, SID_A)
    for words in (('--from', 'SFX'), ('--name', 'x'), ('--note', 'x'), ('--space', 'x'), ('--check',), ('--suggest',)):
        capsys.readouterr()
        with pytest.raises(SystemExit) as stopped:
            undo(tmp_path, capsys, number, *words)
        assert stopped.value.code == 2 and f'merge --undo takes only --apply and --plan, no {words[0]}' in capsys.readouterr().err
    assert has(undo(tmp_path, capsys, 90)[1], 'there is no merge 90')
    plan, _ = plan_of(tmp_path, capsys, number)
    then = files_of(tmp_path)

    def full(*_):
        raise OSError('disk full')

    with monkeypatch.context() as patch:
        patch.setattr(sessions_merge_undo, '_copy_store', full)
        assert undo(tmp_path, capsys, number, '--apply', '--plan', plan) == (
            1, ['snapshot failed, nothing written: disk full'])
    assert files_of(tmp_path) == then
    monkeypatch.setattr(store, 'conversation_of', lambda conn, row, kept=False, real=store.conversation_of: (
        None if row == target and kept else real(conn, row, kept=kept)))
    code, lines = undo(tmp_path, capsys, number, sid=SID_D, pid='103')
    assert code == 1 and lines[1:-1] == [f'  the chat merge {number} went into was forgotten: it cannot be undone']


def test_a_failed_proof_rolls_back_and_drops_its_copy(tmp_path, monkeypatch, capsys):
    """Half an undo committed, or a copy left behind that no undo belongs to."""
    board(tmp_path, monkeypatch)
    merge_in(tmp_path, capsys, *FROM)
    number = newest_record(tmp_path).id
    plan, _ = plan_of(tmp_path, capsys, number)
    then, real, seen = files_of(tmp_path), jobs_back._proof, []

    def fails_on_the_store(conn, *rest):
        seen.append(conn.execute('SELECT COUNT(*) FROM merges WHERE sources = ?', ('[]',)).fetchone()[0])
        in_memory = conn.execute('PRAGMA database_list').fetchone()[2] == ''
        return real(conn, *rest) if in_memory else ['j1: lost']

    monkeypatch.setattr(jobs_back, '_proof', fails_on_the_store)
    code, lines = undo(tmp_path, capsys, number, '--apply', '--plan', plan)
    assert (code, lines) == (1, ['undo rolled back, nothing written:', '  j1: lost'])
    assert seen == [1, 1] and files_of(tmp_path) == then
    monkeypatch.setattr(jobs_back, '_proof', lambda *_: ['j1: lost'])
    code, lines = undo(tmp_path, capsys, number)
    assert code == 1 and has(lines, 'the undo would not come out right: j1: lost') and has(lines, 'open job')  # with its body
