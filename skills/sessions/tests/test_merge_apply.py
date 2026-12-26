"""Tests for merge --apply (j219 task 9, spec 2026-11-30 M1 apply order, M5 writes, M9 snapshot and undo, M10 proof,
Rev 2.1 rulings): the snapshot first, one write transaction rolled back on any failure, the commit, then each file
compared with the plan before it is written, byte for byte. Driven through the command line (`helpers.cli`) so the
real transaction scope runs; every path sits in the test's temp folder."""
import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

import sessions
import sessions_merge
import sessions_merge_apply
import sessions_merge_fold
import sessions_merge_proof
import sessions_msg_store as msg_store
import sessions_role_standby as standby
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, cli, jsonl, link_folder, patch_all, project, title, wait_on,
                     with_spaces, write_record, write_transcript)
from sessions import Space
from sessions_agreement import project_spaces
from test_merge_plan import AT, NOTE, SID_F, board, merged_before
import sessions_role_store as roles
import sessions_role_work as role_work

FROM = ('--from', 'SFX', '--from', 'VFX', '--note', NOTE)
AGAIN = ('--from', 'SFX', '--from', 'VFX')  # the re-run: names only
STAMP = '20261006T200000Z'  # NOW as the snapshot's stamp
CRLF = bytes([13, 10])
SID_X = '6f4b0d82-1c3e-4a5f-9b7d-8e0f1a2b3c45'  # the target's conversation after a /clear, not written under yet
PLAN_CHANGED = 'plan changed since the dry run: run the dry run again'
OLDER = 'the snapshot can be a moment older than the merged state'
MIXING = b'Mixing goes to the SFX session.\n'
OWNER = b'Owner: `VFX`.\n'


def run(root, capsys, *words, sid=SID_A):
    code = cli(root, 'merge', *words, CLAUDE_CODE_SESSION_ID=sid, CLAUDE_PID='100')
    return code, capsys.readouterr().out.splitlines()


def dry(root, capsys, *words, sid=SID_A):
    """The dry run's plan id (its last line but one)."""
    code, lines = run(root, capsys, *words, sid=sid)
    assert code == 0, lines
    return lines[-2].split()[1]


def apply(root, capsys, *words, sid=SID_A):
    plan = dry(root, capsys, *words, sid=sid)
    return run(root, capsys, *words, '--apply', '--plan', plan, sid=sid)


def files_of(root):
    """Every file under the test's root, byte for byte: the rules, the backups, the database less its change counters."""
    return {path: _uncounted(path.read_bytes()) if path.suffix == '.db' else path.read_bytes()
            for path in root.rglob('*') if path.is_file()}


def _uncounted(database):
    """SQLite's header counts commits at bytes 24 and 92, and an undone write ends in an empty one (sqlite_journal)."""
    return database[:24] + database[28:92] + database[96:]


def sessions_folder(root):
    return project(root) / '.claude' / 'session-roles'


def backups(root):
    folder = sessions_folder(root) / 'backup'
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob('*') if path.is_file()) \
        if folder.is_dir() else []


def query(root, sql, *args):
    with sessions._reading(project(root)) as conn:
        return [tuple(row) for row in conn.execute(sql, args)]


def row_of(root, sid):
    return query(root, 'SELECT id FROM sessions WHERE conversation_id = ?', sid)[0][0]


def two_files(root):
    """The board's CLAUDE.md routing to SFX and a rule naming `VFX`: both rewritten by the merge."""
    folder = project(root)
    claude, audio = folder / 'CLAUDE.md', folder / '.claude' / 'rules' / 'audio.md'
    claude.write_bytes(MIXING)
    audio.write_bytes(OWNER)
    return claude, audio


def sha(data):
    return hashlib.sha256(data).hexdigest()


def manifest(root, target):
    path = sessions_folder(root) / 'backup' / f'pre-merge-{target}-{STAMP}' / 'manifest.json'
    return {entry['path']: entry for entry in json.loads(path.read_text(encoding='utf-8'))}


def refuse_audio(monkeypatch, audio):
    """Replacing the rule `audio` fails as a full disk would; every other replace (its pre-image too) goes through."""
    real = os.replace

    def replace(source, target):
        if Path(target) == audio:
            raise OSError(28, 'No space left on device')
        return real(source, target)
    monkeypatch.setattr(os, 'replace', replace)
    return real


def first_apply_misses_audio(root, monkeypatch, capsys, audio):
    """The first apply writes CLAUDE.md, fails on audio.md (exit 1); the merge stands. Returns the backups then."""
    real = refuse_audio(monkeypatch, audio)
    assert apply(root, capsys, *FROM)[0] == 1
    monkeypatch.setattr(os, 'replace', real)
    return backups(root)


def undo_files(root, target):
    """Undo step 3 as its text says: each pre-image back only where the file's sha256 still equals the post or the
    planned hash (T9-m8)."""
    folder = sessions_folder(root) / 'backup' / f'pre-merge-{target}-{STAMP}'
    for path, entry in manifest(root, target).items():
        place = project(root) / path
        if sha(place.read_bytes()) in {entry['post'], entry.get('planned')} - {None}:
            place.write_bytes((folder / path).read_bytes())


class Crash(BaseException):
    """The process dies mid-write: nothing in apply catches it."""


# -- the whole apply ------------------------------------------------------------------------------------------------

def test_apply_end_to_end_counts_and_note(tmp_path, monkeypatch, capsys):
    folder = board(tmp_path, monkeypatch)
    claude = folder / 'CLAUDE.md'
    claude.write_bytes(MIXING)
    target, sources = row_of(tmp_path, SID_A), [row_of(tmp_path, SID_B), row_of(tmp_path, SID_C)]
    with sessions._reading(folder) as conn:
        before = sessions_merge._counts(conn, [target, *sources])
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 0, lines
    assert query(tmp_path, 'SELECT id FROM sessions WHERE id IN (?, ?)', *sources) == []
    wanted = {}
    for party in before.values():
        for key, number in party.items():
            wanted[key] = wanted.get(key, 0) + number
    with sessions._reading(folder) as conn:
        assert sessions_merge._counts(conn, [target])[str(target)] == wanted
        records = store.merge_records(conn)
    assert query(tmp_path, 'SELECT note FROM sessions WHERE id = ?', target) == [(f'{NOTE} (was SFX, VFX)',)]
    assert claude.read_bytes() == b'Mixing goes to the effects session.\n'
    assert len(records) == 1 and records[0].target == target
    marks = records[0].counts.pop('copy')
    assert records[0].counts == before and marks['jobs'] == [11, 11] and marks['job_history'][0] < marks['job_history'][1]
    assert records[0].snapshot == f'backup/pre-merge-{target}-{STAMP}.db'
    assert {'SFX', 'VFX'} <= set(records[0].names)
    shot = sessions_folder(tmp_path) / records[0].snapshot
    copy = store.connect(shot, read_only=True)
    try:
        assert copy.execute('SELECT COUNT(*) FROM sessions WHERE id IN (?, ?)', sources).fetchone()[0] == 2
    finally:
        copy.close()
    assert OLDER in lines
    assert 'You are effects, merged from SFX, VFX.' in lines
    assert not any(line.startswith('/rename') for line in lines)  # the title is NEW already


def test_dry_run_names_the_stamp_apply_uses(tmp_path, monkeypatch, capsys):
    """Carried decision 7: the dry run shows the snapshot's stamp as its UTC shape; apply's stamp has that shape."""
    board(tmp_path, monkeypatch)
    code, lines = run(tmp_path, capsys, *FROM)
    shot = next(line for line in lines if line.startswith('snapshot: '))
    shown = 'YYYYMMDDTHHMMSSZ'
    assert code == 0 and f'pre-merge-{row_of(tmp_path, SID_A)}-<{shown}>.db' in shot and 'UTC' in shot
    assert [char.isdigit() for char in STAMP] == [char not in 'TZ' for char in shown]


def test_crlf_file_keeps_its_line_ends(tmp_path, monkeypatch, capsys):
    """Carried decision 1: written as bytes, no newline translation; a CRLF file stays CRLF, its BOM kept."""
    folder = board(tmp_path, monkeypatch)
    claude = folder / 'CLAUDE.md'
    bom = bytes([0xEF, 0xBB, 0xBF])
    claude.write_bytes(bom + CRLF.join([b'# Rules', b'Mixing goes to the SFX session.', b'Keep the bus.', b'']))
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 0, lines
    assert claude.read_bytes() == bom + CRLF.join(
        [b'# Rules', b'Mixing goes to the effects session.', b'Keep the bus.', b''])


def test_plan_id_mismatch_writes_nothing(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    two_files(tmp_path)
    before = files_of(tmp_path)
    code, lines = run(tmp_path, capsys, *FROM, '--apply', '--plan', '000000000000')
    assert code == 1 and PLAN_CHANGED in lines
    assert files_of(tmp_path) == before


def test_job_queued_after_dry_run_refused(tmp_path, monkeypatch, capsys):
    folder = board(tmp_path, monkeypatch)
    two_files(tmp_path)
    plan = dry(tmp_path, capsys, *FROM)
    with sessions._writing(folder) as conn:
        store.new_job(conn, store.key_of(conn, SID_B), 'SFX late', 'build', AT, 'command', False, origin='queued')
    before = files_of(tmp_path)
    code, lines = run(tmp_path, capsys, *FROM, '--apply', '--plan', plan)
    assert code == 1 and PLAN_CHANGED in lines
    assert files_of(tmp_path) == before  # the database byte for byte, no snapshot taken


def test_source_reopened_during_snapshot_refused(tmp_path, monkeypatch, capsys):
    """SFX starts while the snapshot is taken: the plan read inside the transaction refuses it; the rolled-back apply
    leaves no snapshot behind."""
    board(tmp_path, monkeypatch)
    two_files(tmp_path)
    plan = dry(tmp_path, capsys, *FROM)
    real = store._copy

    def copy_then_reopen(conn, target):
        real(conn, target)
        write_record(tmp_path, 101, SID_B)
    monkeypatch.setattr(store, '_copy', copy_then_reopen)
    before = files_of(tmp_path)
    code, lines = run(tmp_path, capsys, *FROM, '--apply', '--plan', plan)
    assert code == 1 and any(line.strip() == 'close SFX first' for line in lines), lines
    after = files_of(tmp_path)
    after.pop(tmp_path / 'sessions' / '101.json')  # SFX's tab, opened by the patch
    assert after == before
    assert backups(tmp_path) == []


def test_job_queued_during_snapshot_changes_the_plan(tmp_path, monkeypatch, capsys):
    """A job queued to SFX while the snapshot is taken refuses nothing, yet changes the plan: the plan id checked again
    inside the write lock rolls the merge back; the database stays as the queue left it (review I1)."""
    folder = board(tmp_path, monkeypatch)
    two_files(tmp_path)
    plan = dry(tmp_path, capsys, *FROM)
    real, held = store._copy, {}

    def copy_then_queue(conn, target):
        real(conn, target)
        with sessions._writing(folder) as other:
            store.new_job(other, store.key_of(other, SID_B), 'SFX late', 'build', AT, 'command', False,
                          origin='queued')
        held.update(files_of(tmp_path))
    monkeypatch.setattr(store, '_copy', copy_then_queue)
    code, lines = run(tmp_path, capsys, *FROM, '--apply', '--plan', plan)
    after = files_of(tmp_path)
    assert code == 1 and any(line.strip() == PLAN_CHANGED for line in lines), lines
    backup = sessions_folder(tmp_path) / 'backup'
    assert after == {path: data for path, data in held.items() if backup not in path.parents}
    assert query(tmp_path, 'SELECT COUNT(*) FROM merges') == [(0,)]
    assert backups(tmp_path) == []


def test_refusal_raised_mid_fold_writes_nothing(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    two_files(tmp_path)
    plan = dry(tmp_path, capsys, *FROM)
    real, calls = sessions_merge_fold.fold_source, []

    def fold_then_refuse(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise sessions.Refusal('the second fold refused')
        return real(*args, **kwargs)
    patch_all(monkeypatch, 'fold_source', fold_then_refuse)
    before = files_of(tmp_path)
    code, lines = run(tmp_path, capsys, *FROM, '--apply', '--plan', plan)
    assert code == 1 and len(calls) == 2
    assert any('the second fold refused' in line for line in lines), lines
    assert files_of(tmp_path) == before


def test_proof_failure_rolls_back(tmp_path, monkeypatch, capsys):
    """The fold loses a job to a non-party: the count equation fails inside the transaction; nothing is written."""
    board(tmp_path, monkeypatch)
    two_files(tmp_path)
    plan = dry(tmp_path, capsys, *FROM)
    real = sessions_merge_fold.fold_source

    def fold_skipping_a_job(conn, gone, target, *args, **kwargs):
        lines = real(conn, gone, target, *args, **kwargs)
        conn.execute('UPDATE jobs SET owner = (SELECT id FROM sessions WHERE conversation_id = ?) WHERE id = '
                     '(SELECT MAX(id) FROM jobs WHERE owner = ? AND closed_at IS NULL)', (SID_D, target))
        return lines
    patch_all(monkeypatch, 'fold_source', fold_skipping_a_job)
    before = files_of(tmp_path)
    code, lines = run(tmp_path, capsys, *FROM, '--apply', '--plan', plan)
    assert code == 1
    assert any(line.strip().startswith('counts: target ') for line in lines), lines
    assert files_of(tmp_path) == before


def test_snapshot_failure_writes_nothing(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    two_files(tmp_path)
    plan = dry(tmp_path, capsys, *FROM)

    def broken(conn, target):
        raise store.StoreDamaged(conn.path, 'its copy failed the check: malformed')
    monkeypatch.setattr(store, '_copy', broken)
    before = files_of(tmp_path)
    code, lines = run(tmp_path, capsys, *FROM, '--apply', '--plan', plan)
    assert code == 1 and any(line.startswith('snapshot failed') for line in lines), lines
    assert files_of(tmp_path) == before


def test_preimage_failure_removes_the_snapshot(tmp_path, monkeypatch, capsys):
    """The pre-image folder cannot be made (a file stands at its path): the database copy just taken goes too; the
    file in the way is not this run's and stays."""
    board(tmp_path, monkeypatch)
    two_files(tmp_path)
    plan = dry(tmp_path, capsys, *FROM)
    blocker = sessions_folder(tmp_path) / 'backup' / f'pre-merge-{row_of(tmp_path, SID_A)}-{STAMP}'
    blocker.parent.mkdir(parents=True)
    blocker.write_bytes(b'in the way')
    before = files_of(tmp_path)
    code, lines = run(tmp_path, capsys, *FROM, '--apply', '--plan', plan)
    assert code == 1 and any(line.startswith('snapshot failed') for line in lines), lines
    assert files_of(tmp_path) == before


# -- the files after the commit -------------------------------------------------------------------------------------

def test_file_changed_after_plan_is_not_overwritten(tmp_path, monkeypatch, capsys):
    """Another session edits CLAUDE.md while the transaction runs: it is skipped and named, exit 1; the rest is
    written and the merge stands."""
    board(tmp_path, monkeypatch)
    claude, audio = two_files(tmp_path)
    plan = dry(tmp_path, capsys, *FROM)
    edited = MIXING + b'Another session added this.\n'
    real = sessions_merge_proof.db_proof

    def proof_then_edit(*args, **kwargs):
        claude.write_bytes(edited)
        return real(*args, **kwargs)
    patch_all(monkeypatch, 'db_proof', proof_then_edit)
    code, lines = run(tmp_path, capsys, *FROM, '--apply', '--plan', plan)
    assert code == 1
    assert claude.read_bytes() == edited
    assert audio.read_bytes() == b'Owner: `effects`.\n'
    assert any('changed since the plan' in line and 'CLAUDE.md' in line for line in lines), lines
    assert any('merge --from SFX --from VFX' in line for line in lines), lines
    assert query(tmp_path, 'SELECT id FROM sessions WHERE conversation_id = ?', SID_B) == []


def test_file_write_failure_then_rerun_writes_rest(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    claude, audio = two_files(tmp_path)
    real = refuse_audio(monkeypatch, audio)
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 1
    assert claude.read_bytes() == b'Mixing goes to the effects session.\n' and audio.read_bytes() == OWNER
    assert any('audio.md' in line and 'No space left' in line for line in lines), lines
    assert sorted(path.name for path in audio.parent.iterdir()) == ['audio.md', 'sessions.md']  # no temp file left
    monkeypatch.setattr(os, 'replace', real)
    code, lines = apply(tmp_path, capsys, *AGAIN)
    assert code == 0, lines
    assert audio.read_bytes() == b'Owner: `effects`.\n'


def test_rerun_keeps_first_snapshot_and_written_files_preimages(tmp_path, monkeypatch, capsys):
    """Re-run (Rev 2.1, review I2): no new database snapshot; a file the first apply never wrote takes the bytes read
    now; one it wrote and another session edited since takes them too, marked renames_kept (T9-m7 ruling); the
    manifest gains each post hash."""
    board(tmp_path, monkeypatch)
    claude, audio = two_files(tmp_path)
    target = row_of(tmp_path, SID_A)
    first = first_apply_misses_audio(tmp_path, monkeypatch, capsys, audio)
    folder = f'pre-merge-{target}-{STAMP}'
    assert first == [f'{folder}.db', f'{folder}/.claude/rules/audio.md', f'{folder}/CLAUDE.md',
                     f'{folder}/manifest.json']
    edited = OWNER + b'More.\n'
    audio.write_bytes(edited)
    foley = b'Mixing goes to the effects session.\nFoley goes to the SFX session.\n'
    claude.write_bytes(foley)
    code, lines = apply(tmp_path, capsys, *AGAIN)
    assert code == 0, lines
    assert claude.read_bytes() == b'Mixing goes to the effects session.\nFoley goes to the effects session.\n'
    assert backups(tmp_path) == first
    images = sessions_folder(tmp_path) / 'backup' / folder
    assert (images / '.claude' / 'rules' / 'audio.md').read_bytes() == edited
    assert (images / 'CLAUDE.md').read_bytes() == foley
    entries = manifest(tmp_path, target)
    assert entries['.claude/rules/audio.md'] == {'path': '.claude/rules/audio.md', 'pre': sha(edited),
                                                 'post': sha(audio.read_bytes()), 'planned': sha(audio.read_bytes())}
    assert entries['CLAUDE.md'] == {'path': 'CLAUDE.md', 'pre': sha(foley), 'post': sha(claude.read_bytes()),
                                    'planned': sha(claude.read_bytes()), 'renames_kept': True}


def test_rerun_keeps_the_preimage_of_a_file_the_first_apply_wrote_unchanged(tmp_path):
    """Re-run planning again a file the first apply wrote and no one changed since (its bytes hash to the post): the
    image and pre stay the text from before the merge (review I2)."""
    root, folder = tmp_path / 'board', tmp_path / 'images'
    folder.mkdir()
    (folder / 'CLAUDE.md').write_bytes(MIXING)
    first, second = 'Mixing goes to the effects session.\n', 'Mixing goes to the fx session.\n'
    sessions_merge_apply._write_manifest(folder, {'CLAUDE.md': {
        'path': 'CLAUDE.md', 'pre': sha(MIXING), 'post': sha(first.encode()), 'planned': sha(first.encode())}})
    sessions_merge_apply._save_preimages(root, [sessions_merge_apply.FileChange(root / 'CLAUDE.md', root, first,
                                                                                second)], folder)
    assert (folder / 'CLAUDE.md').read_bytes() == MIXING
    assert sessions_merge_apply._manifest(folder)['CLAUDE.md'] == {
        'path': 'CLAUDE.md', 'pre': sha(MIXING), 'post': sha(first.encode()), 'planned': sha(second.encode())}


def test_no_file_is_saved_outside_the_backup_folder_by_a_records_name_or_a_link(tmp_path, monkeypatch, capsys):
    """A project's files may have come from elsewhere: neither its merge record nor a link names where its files' text
    is saved. The first merge, the re-run, its dry run and the undo each say why and write nothing; beside a link the
    store does not even open."""
    board(tmp_path, monkeypatch)
    _, audio = two_files(tmp_path)
    backup, outside = sessions_folder(tmp_path) / 'backup', tmp_path / 'outside'
    (outside / '.claude' / 'rules').mkdir(parents=True)
    for private in ('CLAUDE.md', '.claude/rules/audio.md', 'manifest.json'):
        (outside / private).write_bytes(b'[]')

    def refused(said):
        before = files_of(tmp_path)
        code, lines = run(tmp_path, capsys, *names)
        assert code == 1 and lines[0] == 'readiness: refused' and said in lines[1], lines
        assert lines[1].startswith('  snapshot failed, nothing written: ') and 'plan id: none until' in lines[-1]
        code, lines = run(tmp_path, capsys, *names, '--apply', '--plan', again)
        assert code == 1 and any(said in line for line in lines), lines
        assert files_of(tmp_path) == before

    def linked(place):
        kept = place.with_name('kept') if place.exists() else None
        if kept is not None:
            place.rename(kept)
        link_folder(place, outside)
        before = files_of(tmp_path)
        for words in (names, (*names, '--apply', '--plan', again), ('--undo', '1')):
            code, lines = run(tmp_path, capsys, *words)
            assert code == 1 and f'{place} is a link' in lines[0], lines
        assert files_of(tmp_path) == before
        os.rmdir(place) if os.name == 'nt' else place.unlink()
        if kept is not None:
            kept.rename(place)

    names, again = FROM, dry(tmp_path, capsys, *FROM)
    linked(backup)
    first = first_apply_misses_audio(tmp_path, monkeypatch, capsys, audio)
    images, names = backup / Path(first[0]).stem, AGAIN
    again = dry(tmp_path, capsys, *names)
    for place in (backup, images, images / '.claude'):
        linked(place)
    for name in (f'{outside.as_posix()}.db', '../../../../outside.db', 'backup/../../../../outside.db'):
        with sessions._writing(project(tmp_path)) as conn:
            conn.execute('UPDATE merges SET snapshot = ?', (name,))
        refused('names a database copy that is no file of the backup folder')
    assert audio.read_bytes() == OWNER


def test_undo_after_a_rerun_keeps_another_sessions_edit(tmp_path, monkeypatch, capsys):
    """The first apply fails to write audio.md, another session edits it, the re-run writes it: undo step 3 puts back
    the edited text, never the text from before the edit (review I2)."""
    board(tmp_path, monkeypatch)
    claude, audio = two_files(tmp_path)
    target = row_of(tmp_path, SID_A)
    first_apply_misses_audio(tmp_path, monkeypatch, capsys, audio)
    edited = OWNER + b'Another session added this.\n'
    audio.write_bytes(edited)
    code, lines = apply(tmp_path, capsys, *AGAIN)
    assert code == 0, lines
    assert audio.read_bytes() == b'Owner: `effects`.\nAnother session added this.\n'
    undo_files(tmp_path, target)
    assert audio.read_bytes() == edited
    assert claude.read_bytes() == MIXING


def test_rerun_saves_the_preimage_of_a_file_it_plans_first(tmp_path, monkeypatch, capsys):
    """A rule naming SFX added after the first apply: the re-run saves its pre-image and manifest entry into the first
    apply's folder before writing it (review m2)."""
    board(tmp_path, monkeypatch)
    _, audio = two_files(tmp_path)
    target = row_of(tmp_path, SID_A)
    first_apply_misses_audio(tmp_path, monkeypatch, capsys, audio)
    stems = audio.parent / 'stems.md'
    text = b'Stems go to the SFX session.\n'
    stems.write_bytes(text)
    code, lines = apply(tmp_path, capsys, *AGAIN)
    assert code == 0, lines
    assert stems.read_bytes() == b'Stems go to the effects session.\n'
    folder = sessions_folder(tmp_path) / 'backup' / f'pre-merge-{target}-{STAMP}'
    assert (folder / '.claude' / 'rules' / 'stems.md').read_bytes() == text
    assert manifest(tmp_path, target)['.claude/rules/stems.md'] == {
        'path': '.claude/rules/stems.md', 'pre': sha(text), 'post': sha(stems.read_bytes()),
        'planned': sha(stems.read_bytes())}


def test_manifest_holds_each_post_once_its_file_is_written(tmp_path, monkeypatch, capsys):
    """The process dies after the first of two file writes: the manifest already names that file's post, so undo step 3
    restores it with the database (review m3)."""
    board(tmp_path, monkeypatch)
    claude, audio = two_files(tmp_path)
    target = row_of(tmp_path, SID_A)
    plan = dry(tmp_path, capsys, *FROM)
    real, done = os.replace, []

    def replace(source, destination):
        if Path(destination) in (claude, audio):
            if done:
                raise Crash()
            done.append(Path(destination))
        return real(source, destination)
    monkeypatch.setattr(os, 'replace', replace)
    with pytest.raises(Crash):
        run(tmp_path, capsys, *FROM, '--apply', '--plan', plan)
    monkeypatch.setattr(os, 'replace', real)
    written = done[0]
    missed = audio if written == claude else claude
    entries = manifest(tmp_path, target)
    assert entries[written.relative_to(project(tmp_path)).as_posix()]['post'] == sha(written.read_bytes())
    assert entries[missed.relative_to(project(tmp_path)).as_posix()]['post'] is None


def test_undo_restores_a_file_written_before_the_manifest_write_failed(tmp_path, monkeypatch, capsys):
    """T9-m8, final review Minor 2: the manifest never takes a written file's post (a full disk, a crash): the planned
    hash saved with its pre-image still lets undo step 3 restore it."""
    board(tmp_path, monkeypatch)
    claude, audio = two_files(tmp_path)
    target = row_of(tmp_path, SID_A)
    real, calls = sessions_merge_apply._write_manifest, []

    def write(folder, entries):
        calls.append(folder)
        if len(calls) > 1:  # the snapshot's own write goes through; every post's fails
            raise OSError(28, 'No space left on device')
        return real(folder, entries)
    monkeypatch.setattr(sessions_merge_apply, '_write_manifest', write)
    code, lines = apply(tmp_path, capsys, *FROM)
    assert any(line.startswith('manifest.json not updated') for line in lines), lines
    entries = manifest(tmp_path, target)
    assert [entry['post'] for entry in entries.values()] == [None, None]
    assert entries['CLAUDE.md']['planned'] == sha(claude.read_bytes())
    undo_files(tmp_path, target)
    assert (claude.read_bytes(), audio.read_bytes()) == (MIXING, OWNER)


def test_rerun_keeps_the_true_preimage_of_a_file_written_before_its_post_was_saved(tmp_path):
    """T9-m8: the first apply wrote CLAUDE.md, its post never reached the manifest; a re-run planning the file again
    finds the planned hash: the image stays the text from before the merge, the merged text becomes the post."""
    root, folder = tmp_path / 'board', tmp_path / 'images'
    folder.mkdir()
    (folder / 'CLAUDE.md').write_bytes(MIXING)
    first, second = 'Mixing goes to the effects session.\n', 'Mixing goes to the fx session.\n'
    sessions_merge_apply._write_manifest(folder, {'CLAUDE.md': {
        'path': 'CLAUDE.md', 'pre': sha(MIXING), 'post': None, 'planned': sha(first.encode())}})
    change = sessions_merge_apply.FileChange(root / 'CLAUDE.md', root, first, second)
    sessions_merge_apply._save_preimages(root, [change], folder)
    assert (folder / 'CLAUDE.md').read_bytes() == MIXING
    assert sessions_merge_apply._manifest(folder) == {'CLAUDE.md': {
        'path': 'CLAUDE.md', 'pre': sha(MIXING), 'post': sha(first.encode()), 'planned': sha(second.encode())}}


def test_undo_after_a_rerun_keeps_an_edit_to_a_file_the_first_apply_wrote(tmp_path, monkeypatch, capsys):
    """T9-m7 ruling: the first apply wrote CLAUDE.md, another session added a line naming SFX, the re-run rewrites
    it: the image becomes the edited text (the first apply's renames in it, said in the undo text), so undo keeps
    the edit."""
    board(tmp_path, monkeypatch)
    claude, _ = two_files(tmp_path)
    target = row_of(tmp_path, SID_A)
    assert apply(tmp_path, capsys, *FROM)[0] == 0
    edited = b'Mixing goes to the effects session.\nFoley goes to the SFX session.\n'
    claude.write_bytes(edited)
    code, lines = apply(tmp_path, capsys, *AGAIN)
    assert code == 0, lines
    assert claude.read_bytes() == b'Mixing goes to the effects session.\nFoley goes to the effects session.\n'
    assert manifest(tmp_path, target)['CLAUDE.md']['renames_kept'] is True
    assert any(line.strip().startswith('CLAUDE.md: taken after the first apply wrote it') for line in lines), lines
    undo_files(tmp_path, target)
    assert claude.read_bytes() == edited


def test_an_error_out_of_the_transaction_removes_the_snapshot(tmp_path, monkeypatch, capsys):
    """Final review Minor 1: an error the transaction does not turn into a failure (a full disk) rolls back and
    propagates; the snapshot of the merge that did not happen goes with it."""
    board(tmp_path, monkeypatch)
    two_files(tmp_path)
    plan = dry(tmp_path, capsys, *FROM)
    before = files_of(tmp_path)

    def full(*args, **kwargs):
        raise OSError(28, 'No space left on device')
    monkeypatch.setattr(sessions_merge_apply, '_fold', full)
    with pytest.raises(OSError):
        run(tmp_path, capsys, *FROM, '--apply', '--plan', plan)
    assert backups(tmp_path) == []
    assert files_of(tmp_path) == before


def test_a_linked_rule_file_stays_a_link(tmp_path, monkeypatch, capsys):
    """Final review Minor 3: CLAUDE.md a symbolic link to a shared rule file: the merge writes the file it points at,
    the link stays."""
    folder = board(tmp_path, monkeypatch)
    shared = folder / 'shared.md'
    shared.write_bytes(MIXING)
    claude = folder / 'CLAUDE.md'
    try:
        claude.symlink_to(shared)
    except (OSError, NotImplementedError):
        pytest.skip('this machine makes no symbolic links')
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 0, lines
    assert claude.is_symlink()
    assert shared.read_bytes() == b'Mixing goes to the effects session.\n'


def test_a_write_lands_on_the_file_a_link_names(tmp_path, monkeypatch):
    """Final review Minor 3 where a machine makes no symbolic links: the write goes to the path realpath gives."""
    link, shared = tmp_path / 'CLAUDE.md', tmp_path / 'shared.md'
    link.write_bytes(b'the link')
    shared.write_bytes(MIXING)
    resolve = os.path.realpath

    def realpath(path, *args, **kwargs):
        return str(shared) if Path(path) == link else resolve(path, *args, **kwargs)
    monkeypatch.setattr(os.path, 'realpath', realpath)
    sessions_merge_apply._write_bytes(link, b'merged')
    assert (link.read_bytes(), shared.read_bytes()) == (b'the link', b'merged')


def test_rerun_text_says_before_the_rename(tmp_path, monkeypatch, capsys):
    """Final review Minor 5: a re-run after /rename no longer counts the old title a party: the text says when."""
    board(tmp_path, monkeypatch)
    _, audio = two_files(tmp_path)
    refuse_audio(monkeypatch, audio)
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 1
    assert any(line.startswith('run the dry run again for the files left before /rename') for line in lines), lines


def test_a_rerun_drops_the_dashboard_entries_a_crash_left(tmp_path, monkeypatch, capsys):
    """Final review Minor 8: the first apply dies writing a file, after its commit, before the dashboard; the re-run
    drops the sources' entries, every id of the merge record."""
    folder = board(tmp_path, monkeypatch)
    claude, _ = two_files(tmp_path)
    dashboard = folder / '.claude' / 'session-roles' / 'dashboard'
    dashboard.mkdir(parents=True)
    stamp = '2026-10-06T19:00:00.000Z'
    (dashboard / 'seen.json').write_text(json.dumps({SID_A: stamp, SID_B: stamp, 'e' + SID_B[1:]: stamp}),
                                         encoding='utf-8')
    plan = dry(tmp_path, capsys, *FROM)
    real = os.replace

    def replace(source, destination):
        if Path(destination) == claude:
            raise Crash()
        return real(source, destination)
    monkeypatch.setattr(os, 'replace', replace)
    with pytest.raises(Crash):
        run(tmp_path, capsys, *FROM, '--apply', '--plan', plan)
    monkeypatch.setattr(os, 'replace', real)
    assert SID_B in json.loads((dashboard / 'seen.json').read_text(encoding='utf-8'))
    code, lines = apply(tmp_path, capsys, *AGAIN)
    assert code == 0, lines
    assert set(json.loads((dashboard / 'seen.json').read_text(encoding='utf-8'))) == {SID_A, 'e' + SID_B[1:]}


def test_rerun_with_no_file_left_still_names_the_preimages(tmp_path, monkeypatch, capsys):
    """Every file written by the first apply: the re-run writes none, yet its undo names the first apply's pre-images,
    as the database step names its snapshot (review m4)."""
    board(tmp_path, monkeypatch)
    two_files(tmp_path)
    target = row_of(tmp_path, SID_A)
    assert apply(tmp_path, capsys, *FROM)[0] == 0
    code, lines = apply(tmp_path, capsys, *AGAIN)
    assert code == 0 and 'no file left to write' in lines, lines
    backup = (sessions_folder(tmp_path) / 'backup').as_posix()
    assert any(f'{backup}/pre-merge-{target}-{STAMP}/ (manifest.json' in line
               for line in lines), lines


def test_rerun_by_id_starts_finds_its_own_merge_record(tmp_path, monkeypatch, capsys):
    """`--from` given as id starts, the target merged twice: the re-run takes the record holding those ids, never the
    newest; pre-images, manifest and undo stay with the first apply's snapshot (review m6)."""
    board(tmp_path, monkeypatch)
    _, audio = two_files(tmp_path)
    target = row_of(tmp_path, SID_A)
    first = first_apply_misses_audio(tmp_path, monkeypatch, capsys, audio)
    merged_before(tmp_path, SID_A, ['old'], [SID_F])  # a later merge into the same target: its snapshot backup/x.db
    code, lines = apply(tmp_path, capsys, '--from', SID_B[:8], '--from', SID_C[:8])
    assert code == 0, lines
    assert audio.read_bytes() == b'Owner: `effects`.\n'
    assert backups(tmp_path) == first
    assert manifest(tmp_path, target)['.claude/rules/audio.md']['post'] == sha(audio.read_bytes())
    number, = query(tmp_path, 'SELECT id FROM merges WHERE snapshot = ?', f'backup/pre-merge-{target}-{STAMP}.db')[0]
    assert any(line.startswith(f'undo: sessions.py merge --undo {number} ') for line in lines), lines


def test_agreement_held_by_another_write_is_not_written(tmp_path, monkeypatch, capsys):
    """Another write holds the agreement's lock after the commit: the agreement is named, not written, exit 1; the
    other file is written and the merge stands (review m2)."""
    folder = board(tmp_path, monkeypatch)
    with_spaces(tmp_path, Space('Game', 'the play.', ('effects',)), Space('Audio', 'sound.', ('SFX',), ('Audio',)),
                Space('Visual', 'effects on screen.', ('VFX', 'terrain')))
    claude = folder / 'CLAUDE.md'
    claude.write_bytes(MIXING)
    agreement = folder / '.claude' / 'rules' / 'sessions.md'
    held = agreement.read_bytes()
    lock = sessions_folder(tmp_path) / '_agreement.lock'
    plan = dry(tmp_path, capsys, *FROM, '--space', 'Game')
    patch_all(monkeypatch, 'LOCK_WAIT_SECONDS', 0.0)
    real = sessions_merge_proof.db_proof

    def proof_then_lock(*args, **kwargs):
        lock.write_bytes(b'4242')
        return real(*args, **kwargs)
    patch_all(monkeypatch, 'db_proof', proof_then_lock)
    code, lines = run(tmp_path, capsys, *FROM, '--space', 'Game', '--apply', '--plan', plan)
    assert code == 1
    assert agreement.read_bytes() == held
    assert any(line.startswith('not written: .claude/rules/sessions.md (') and 'busy' in line for line in lines), lines
    assert claude.read_bytes() == b'Mixing goes to the effects session.\n'
    assert query(tmp_path, 'SELECT COUNT(*) FROM merges') == [(1,)]


def test_rerun_after_success_is_already_merged(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    two_files(tmp_path)
    assert apply(tmp_path, capsys, *FROM)[0] == 0
    before = files_of(tmp_path)
    code, lines = run(tmp_path, capsys, *AGAIN)
    assert code == 0 and '  already merged into this session: SFX, VFX (files only)' in lines
    marks = query(tmp_path, "SELECT json_extract(counts, '$.copy.jobs') FROM merges")
    assert marks != [(None,)]
    code, lines = run(tmp_path, capsys, *AGAIN, '--apply', '--plan', lines[-2].split()[1])
    assert code == 0, lines
    assert files_of(tmp_path) == before and query(
        tmp_path, "SELECT json_extract(counts, '$.copy.jobs') FROM merges") == marks


def test_manifest_and_undo_text(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    claude, audio = two_files(tmp_path)
    target = row_of(tmp_path, SID_A)
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 0, lines
    entries = manifest(tmp_path, target)
    assert entries == {
        'CLAUDE.md': {'path': 'CLAUDE.md', 'pre': sha(MIXING), 'post': sha(claude.read_bytes()),
                      'planned': sha(claude.read_bytes())},
        '.claude/rules/audio.md': {'path': '.claude/rules/audio.md', 'pre': sha(OWNER), 'post': sha(audio.read_bytes()),
                                   'planned': sha(audio.read_bytes())}}
    backup = (sessions_folder(tmp_path) / 'backup').as_posix()
    at = next(at for at, line in enumerate(lines) if line.startswith('undo: '))
    assert 'sessions.py merge --undo 1 ' in lines[at]
    assert f'{backup}/pre-merge-{target}-{STAMP}/' in lines[at + 1] and 'manifest.json' in lines[at + 1]
    commit = lines[lines.index('commit the changed files (the merge commits none):') + 1]
    assert commit == f'  {project(tmp_path).as_posix()}: .claude/rules/audio.md, CLAUDE.md'  # no repository


def git_board(root):
    """The board a git repository: CLAUDE.md tracked (in the index), audio.md excluded by .git/info/exclude, the
    agreement untracked. Git runs in the test's temp root only."""
    folder = project(root)
    claude, audio = two_files(root)
    for words in (('init', '-q'), ('add', 'CLAUDE.md')):
        subprocess.run(['git', *words], cwd=folder, check=True, capture_output=True)
    (folder / '.git' / 'info' / 'exclude').write_bytes(b'.claude/rules/audio.md' + bytes([10]))
    return claude, audio


def test_commit_advice_names_only_tracked_files(tmp_path, monkeypatch, capsys):
    """j238 fix 2: a changed file git does not track (untracked or ignored) has nothing to commit."""
    board(tmp_path, monkeypatch)
    git_board(tmp_path)
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 0, lines
    at = lines.index('commit the changed files (the merge commits none):')
    assert lines[at + 1:] == [f'  {project(tmp_path).as_posix()}: CLAUDE.md',
                              '.claude/rules/audio.md: not tracked, nothing to commit']


def test_dry_run_names_files_with_nothing_to_commit(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    git_board(tmp_path)
    code, lines = run(tmp_path, capsys, *FROM)
    assert code == 0, lines
    assert '  .claude/rules/audio.md: not tracked, nothing to commit' in lines
    assert not any(line.endswith('CLAUDE.md: not tracked, nothing to commit') for line in lines)


def test_wrapped_bullet_applied_as_planned(tmp_path, monkeypatch, capsys):
    """j238 fix 1: apply writes the continuation lines' rename the dry run showed (the plan id covers it)."""
    folder = board(tmp_path, monkeypatch)
    claude = folder / 'CLAUDE.md'
    lf = bytes([10])
    claude.write_bytes(b'- Audible events -> SFX session:' + lf + b'  send SFX one line per event.' + lf)
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 0, lines
    assert claude.read_bytes() == (b'- Audible events -> effects session:' + lf
                                   + b'  send effects one line per event.' + lf)


# -- the coordinator, names, the dashboard --------------------------------------------------------------------------

def test_queued_job_source_folds_without_ghost_row(tmp_path, monkeypatch, capsys):
    """SFX's queued work goes through the queue rebuild under the target's id: no row without a file is made, no
    queued job dropped; NEW differs, so the target's own open jobs take it too (carried decision 4)."""
    folder = board(tmp_path, monkeypatch, coordinator={})
    with sessions._writing(folder) as conn:
        conn.execute("UPDATE jobs SET owner_name = 'effects' WHERE origin = 'queued'")
        queued = store.queue_work(conn, SID_B, 'SFX', store.key_of(conn, SID_D), SID_D, 'terrain', 'Mix it', '', AT)
    count = query(tmp_path, 'SELECT COUNT(*) FROM sessions')[0][0]
    target = row_of(tmp_path, SID_A)
    code, lines = apply(tmp_path, capsys, *FROM, '--name', 'audiovisual')
    assert code == 0, lines
    assert query(tmp_path, 'SELECT COUNT(*) FROM sessions')[0][0] == count - 2
    assert query(tmp_path, 'SELECT owner, owner_name, closed_at FROM jobs WHERE id = ?', queued) == [
        (target, 'audiovisual', None)]
    assert query(tmp_path, "SELECT DISTINCT owner_name FROM jobs WHERE owner = ? AND closed_at IS NULL AND "
                           "owner_name IS NOT NULL", target) == [('audiovisual',)]
    assert '/rename audiovisual' in lines


def test_coordinator_plan_items_triage_and_released(tmp_path, monkeypatch, capsys):
    """Plan items of a source -> the target's id and NEW; its triage and released entries dropped; others kept."""
    item = {'id': 'p1', 'sessionId': SID_B, 'name': 'SFX', 'state': 'pending', 'tasks': 'mix'}
    other = {'id': 'p2', 'sessionId': SID_D, 'name': 'terrain', 'state': 'pending', 'tasks': 'rocks'}
    triage = {SID_B: {'date': '2026-10-06', 'count': 1}, SID_D: {'date': '2026-10-06', 'count': 2}}
    released = {SID_C: '2026-10-06T10:00:00Z', SID_D: '2026-10-06T11:00:00Z'}
    folder = board(tmp_path, monkeypatch, coordinator={'plan': [item, other], 'triage': triage, 'released': released})
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 0, lines
    data = sessions.load_coordinator(folder).data
    assert data['plan'] == [{**item, 'sessionId': SID_A, 'name': 'effects'}, other]
    assert data['triage'] == {SID_D: triage[SID_D]} and data['released'] == {SID_D: released[SID_D]}


def test_plan_item_under_the_callers_fresh_id_passes_the_proof(tmp_path, monkeypatch, capsys):
    """Carried decision 3: after a /clear the target runs under an id it has not written under; a plan item named
    NEW under that id is the target's, never an orphan that rolls the merge back."""
    folder = board(tmp_path, monkeypatch, coordinator={'plan': [
        {'id': 'p1', 'sessionId': SID_X, 'name': 'effects', 'state': 'pending', 'tasks': 'mix'}]})
    with sessions._writing(folder) as conn:
        conn.execute('UPDATE sessions SET pid = 100, proc_start = ? WHERE conversation_id = ?', (str(START + 100), SID_A))
    write_record(tmp_path, 100, SID_X)
    write_transcript(tmp_path, SID_X, jsonl(title(SID_X, 'effects')))
    code, lines = apply(tmp_path, capsys, *FROM, sid=SID_X)
    assert code == 0, lines
    assert query(tmp_path, 'SELECT COUNT(*) FROM merges') == [(1,)]


def test_dashboard_entries_dropped(tmp_path, monkeypatch, capsys):
    folder = board(tmp_path, monkeypatch)
    dashboard = folder / '.claude' / 'session-roles' / 'dashboard'
    dashboard.mkdir(parents=True)
    seen = {SID_A: '2026-10-06T19:00:00.000Z', SID_B: '2026-10-06T19:00:00.000Z', SID_D: '2026-10-06T19:00:00.000Z'}
    (dashboard / 'seen.json').write_text(json.dumps(seen), encoding='utf-8')
    (dashboard / 'opened.json').write_text(json.dumps({SID_A: 1, SID_C: 2}), encoding='utf-8')
    (dashboard / 'reopen.json').write_text(json.dumps({'id': SID_C, 'at': '2026-10-06T19:59:00.000Z'}),
                                           encoding='utf-8')
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 0, lines
    assert json.loads((dashboard / 'seen.json').read_text(encoding='utf-8')) == {
        SID_A: seen[SID_A], SID_D: seen[SID_D]}
    assert json.loads((dashboard / 'opened.json').read_text(encoding='utf-8')) == {SID_A: 1}
    assert not (dashboard / 'reopen.json').exists()


def test_reopen_of_another_session_stays(tmp_path, monkeypatch, capsys):
    folder = board(tmp_path, monkeypatch)
    reopen = folder / '.claude' / 'session-roles' / 'dashboard' / 'reopen.json'
    reopen.parent.mkdir(parents=True)
    reopen.write_text(json.dumps({'id': SID_D, 'at': '2026-10-06T19:59:00.000Z'}), encoding='utf-8')
    held = reopen.read_bytes()
    assert apply(tmp_path, capsys, *FROM)[0] == 0
    assert reopen.read_bytes() == held


def test_dashboard_write_failure_never_fails_the_merge(tmp_path, monkeypatch, capsys):
    """seen.json cannot be written: the merge stands, exit 0, and the other dashboard files are still tidied
    (review m2: best effort after the commit)."""
    folder = board(tmp_path, monkeypatch)
    dashboard = folder / '.claude' / 'session-roles' / 'dashboard'
    dashboard.mkdir(parents=True)
    seen = dashboard / 'seen.json'
    seen.write_text(json.dumps({SID_A: '2026-10-06T19:00:00.000Z', SID_B: '2026-10-06T19:00:00.000Z'}),
                    encoding='utf-8')
    held = seen.read_bytes()
    (dashboard / 'opened.json').write_text(json.dumps({SID_A: 1, SID_C: 2}), encoding='utf-8')
    (dashboard / 'reopen.json').write_text(json.dumps({'id': SID_C, 'at': '2026-10-06T19:59:00.000Z'}),
                                           encoding='utf-8')
    real = sessions_merge_apply.write_atomic

    def write(path, *args, **kwargs):
        if Path(path) == seen:
            raise OSError(13, 'Permission denied', str(path))
        return real(path, *args, **kwargs)
    monkeypatch.setattr(sessions_merge_apply, 'write_atomic', write)
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 0, lines
    assert query(tmp_path, 'SELECT COUNT(*) FROM merges') == [(1,)]
    assert seen.read_bytes() == held
    assert json.loads((dashboard / 'opened.json').read_text(encoding='utf-8')) == {SID_A: 1}
    assert not (dashboard / 'reopen.json').exists()


def test_queue_rebuild_dropping_a_queued_job_rolls_back(tmp_path, monkeypatch, capsys):
    """The queue rebuild closes an open queued job: a failure line names it and the merge rolls back, nothing written
    (review m2, carried decision 6)."""
    folder = board(tmp_path, monkeypatch, coordinator={})
    with sessions._writing(folder) as conn:
        conn.execute("UPDATE jobs SET owner_name = 'effects' WHERE origin = 'queued'")
    queued = query(tmp_path, "SELECT id FROM jobs WHERE origin = 'queued' AND closed_at IS NULL")[0][0]
    plan = dry(tmp_path, capsys, *FROM)
    real = store.write_coordinator

    def write_then_drop(conn, *args, **kwargs):
        real(conn, *args, **kwargs)
        conn.execute('UPDATE jobs SET closed_at = ? WHERE id = ?', (AT, queued))
    monkeypatch.setattr(store, 'write_coordinator', write_then_drop)
    before = files_of(tmp_path)
    code, lines = run(tmp_path, capsys, *FROM, '--apply', '--plan', plan)
    assert code == 1
    assert f'  coordinator queue: rebuilding it would drop j{queued}' in lines, lines
    assert files_of(tmp_path) == before


# -- the planner's decisions, followed (review m1) -------------------------------------------------------------------

def test_the_planners_wait_decision_is_the_one_folded(tmp_path, monkeypatch, capsys):
    """SFX waits on terrain, a non-party: the target takes that wait, as the dry run said; VFX's on SFX dissolves."""
    board(tmp_path, monkeypatch, sfx_waiting=wait_on(SID_D, 'terrain'))
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 0, lines
    assert "  SFX's wait on terrain: carried" in lines, lines
    assert query(tmp_path, 'SELECT on_name FROM waits WHERE session = ?', row_of(tmp_path, SID_A)) == [('terrain',)]


def test_sources_fold_in_the_plans_order(tmp_path, monkeypatch, capsys):
    """`--from VFX --from SFX`, each holding an ask 2 the target lacks: VFX folds first and keeps its 2, SFX's is
    renumbered, as the dry run said; never the rows' order."""
    board(tmp_path, monkeypatch, asks={'effects': [1], 'SFX': [2], 'VFX': [2]})
    words = ('--from', 'VFX', '--from', 'SFX', '--note', NOTE)
    code, shown = run(tmp_path, capsys, *words)
    renumbered = [line.strip() for line in shown if 'renumbered' in line]
    assert code == 0 and renumbered == ['SFX: ask 2 renumbered 3 (the target holds an ask 2)'], shown
    code, lines = apply(tmp_path, capsys, *words)
    assert code == 0, lines
    assert [line.strip() for line in lines if 'renumbered' in line] == renumbered
    with sessions._reading(project(tmp_path)) as conn:
        sources = store.merge_records(conn)[0].sources
    assert [(source['name'], source['ask_map']) for source in sources] == [('VFX', {}), ('SFX', {'2': 3})]


def test_the_proofs_live_names_leave_out_a_running_merged_conversation(tmp_path, monkeypatch, capsys):
    """An earlier merge's source still runs in a tab: its id start is no live session's name in the proof."""
    board(tmp_path, monkeypatch)
    merged_before(tmp_path, SID_A, ['old'], [SID_F])
    write_record(tmp_path, 105, SID_F)
    real, live = sessions_merge_proof.db_proof, []

    def spy(*args, **kwargs):
        live.append(set(args[4]))
        return real(*args, **kwargs)
    patch_all(monkeypatch, 'db_proof', spy)
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 0, lines
    assert 'terrain' in live[-1] and SID_F[:8] not in live[-1], live


def test_workspace_merge_across_spaces_and_repos(tmp_path, monkeypatch, capsys):
    """A workspace: the agreement's Spaces take NEW and a former line, an inner repository's CLAUDE.md is rewritten,
    and the commit lines name each repository."""
    folder = board(tmp_path, monkeypatch)
    with_spaces(tmp_path, Space('Game', 'the play.', ('effects',)), Space('Audio', 'sound.', ('SFX',), ('Audio',)),
                Space('Visual', 'effects on screen.', ('VFX', 'terrain')))
    engine = folder / 'Engine'
    (engine / '.git').mkdir(parents=True)
    (engine / 'CLAUDE.md').write_bytes(b'Audio bugs go to the SFX session.\n')
    code, lines = apply(tmp_path, capsys, *FROM, '--space', 'Game')
    assert code == 0, lines
    assert (engine / 'CLAUDE.md').read_bytes() == b'Audio bugs go to the effects session.\n'
    spaces = {space.name: space for space in project_spaces(folder).spaces}
    assert 'effects' in spaces['Game'].sessions
    assert not any(name in space.sessions for space in spaces.values() for name in ('SFX', 'VFX'))
    commit = lines[lines.index('commit the changed files (the merge commits none):') + 1:]
    assert f'  {folder.as_posix()}: .claude/rules/sessions.md' in commit
    assert f'  {engine.as_posix()}: CLAUDE.md' in commit


@pytest.mark.parametrize('both', [False, True])
def test_a_merge_keeps_a_plain_chats_jobs_out_of_the_role_and_never_joins_two_roles(tmp_path, monkeypatch, capsys, both):
    board(tmp_path, monkeypatch)
    into, gone = row_of(tmp_path, SID_A), row_of(tmp_path, SID_B)
    with sessions._writing(project(tmp_path)) as conn:
        for role, row in (('sounds', gone), *((('visuals', into),) if both else ())):
            roles.add_member(conn, roles.Member(role, str(row), row, 'claude', None, None, 'x', AT, 'session', None))
            roles.move_seat(conn, role, None, holder=str(row), reserved_for=None, fence_hash=None, claim_tip=None,
                            since=AT)
        plain = {row: set(role_work.open_ids(conn, row)) for row in (into, row_of(tmp_path, SID_C))}
        theirs = set(role_work.open_ids(conn, gone))
    if both:
        code, lines = run(tmp_path, capsys, *FROM)
        assert code == 1 and any('visuals' in line and 'sounds' in line for line in lines)
        return
    assert apply(tmp_path, capsys, *FROM)[0] == 0
    with sessions._reading(project(tmp_path)) as conn:
        assert role_work.building_seats(conn, into) == ['sounds']
        assert role_work.own_jobs(conn, into) == set.union(*plain.values())
        assert set(role_work.open_ids(conn, into)) >= theirs


def in_role(conn, role, *rows, holder=None):
    """The chats `rows` join `role`; `holder`: one of them, or a Codex chat's member id; None: nobody holds it."""
    for row in rows:
        roles.add_member(conn, roles.Member(role, str(row), row, 'claude', None, None, 'x', AT, 'session', None))
    if isinstance(holder, str):
        roles.add_member(conn, roles.Member(role, holder, None, 'codex', None, None, 'Reviewer', AT, 'owner', None))
    roles.move_seat(conn, role, None, holder=None if holder is None else str(holder), reserved_for=None,
                    fence_hash=None, claim_tip=None, since=AT)


@pytest.mark.parametrize('party', [SID_A, SID_B])
def test_a_role_another_tools_chat_holds_stands_against_the_merge_of_any_member(tmp_path, monkeypatch, capsys, party):
    board(tmp_path, monkeypatch)
    row = row_of(tmp_path, party)
    with sessions._writing(project(tmp_path)) as conn:
        in_role(conn, 'sounds', row, holder='codex-0000aaaa')  # no shelf: no chat is on standby for it
    before = files_of(tmp_path)
    for words in ((), ('--apply', '--plan', '0' * 12)):
        code, lines = run(tmp_path, capsys, *FROM, *words)
        assert code == 1 and any('the Codex chat codex-0000aaaa' in line and 'role leave sounds' in line
                                 for line in lines), lines
    assert files_of(tmp_path) == before


@pytest.mark.parametrize('holder', [SID_D, None, SID_C])
def test_a_sources_standby_ends_with_a_line_unless_a_party_holds_the_role(tmp_path, monkeypatch, capsys, holder):
    board(tmp_path, monkeypatch)
    into, gone = row_of(tmp_path, SID_A), row_of(tmp_path, SID_B)
    held_by = row_of(tmp_path, holder) if holder else None
    with sessions._writing(project(tmp_path)) as conn:
        in_role(conn, 'sounds', *{gone, held_by} - {None}, holder=held_by)
        role_work.make_shelf(conn, 'sounds')
        if holder == SID_C:  # a holder that waits for another role too
            in_role(conn, 'visuals', held_by, row_of(tmp_path, SID_D), holder=row_of(tmp_path, SID_D))
            role_work.make_shelf(conn, 'visuals')
    before = files_of(tmp_path)
    code, planned = run(tmp_path, capsys, *FROM)
    assert code == 0 and files_of(tmp_path) == before
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 0, lines
    said = [[line.strip() for line in shown if 'on standby for sounds' in line] for shown in (planned, lines)]
    logged = query(tmp_path, "SELECT member_id, detail FROM role_log WHERE action = 'leave'")
    with sessions._reading(project(tmp_path)) as conn:
        assert standby.refusal_for(conn, SID_A, 'effects') is None  # it takes new work
        mine = roles.member(conn, 'sounds', str(into))
        if holder == SID_C:
            assert said == [[], []] and not logged and mine.left_at is None
            assert role_work.building_seats(conn, into) == ['sounds']
            assert [[line.strip() for line in shown if 'sounds:' in line or 'visuals:' in line]
                    for shown in (planned, lines)] == [[
                        'SFX is a member of sounds: effects takes that place',
                        'VFX holds sounds: effects holds it from now on',
                        'VFX is a member of visuals: effects takes that place, and once it holds no role itself, it '
                        'gets no new work until it leaves visuals or holds it']] * 2
            return
        assert mine.left_at is not None
    assert said[0] == said[1] and len(said[0]) == 1 and said[0][0].startswith('SFX: ')
    assert ('terrain' if holder else 'nobody') in said[0][0]
    assert [(member, json.loads(detail)['from']) for member, detail in logged] == [(str(into), str(gone))]


@pytest.mark.parametrize('case', ['holds another role', 'target is a member', 'left', 'on standby'])
def test_a_vacant_role_kept_for_a_source_is_said_to_be_kept_for_the_target(tmp_path, monkeypatch, capsys, case):
    """A reservation that changes hands unsaid."""
    board(tmp_path, monkeypatch)
    into, gone = row_of(tmp_path, SID_A), row_of(tmp_path, SID_B)
    with sessions._writing(project(tmp_path)) as conn:
        in_role(conn, 'sounds', gone, *([into] if case == 'target is a member' else []), holder=gone)
        if case != 'target is a member':  # without a shelf nobody is on standby
            role_work.make_shelf(conn, 'sounds')
        roles.move_seat(conn, 'sounds', 1, holder=None, reserved_for=str(gone), fence_hash=None, claim_tip=None, since=AT)
        if case == 'holds another role':
            in_role(conn, 'visuals', gone, holder=gone)
        if case == 'left':
            roles.set_left(conn, 'sounds', str(gone), AT)
    shown = [run(tmp_path, capsys, *FROM), apply(tmp_path, capsys, *FROM)]
    said = [[line.strip() for line in lines if 'kept for effects' in line] for code, lines in shown if code == 0]
    steps = 'sessions.py role claim sounds'
    if case in ('left', 'on standby'):
        steps = f'sessions.py role join sounds, then {steps}'
    assert said == [[
        f'SFX: on standby for sounds, which is kept for it; that membership ends, and sounds is kept for effects. To '
        f'take it, there: {steps}' if case == 'on standby' else
        f'sounds is kept for SFX: it is kept for effects from now on. To take it, there: {steps}']] * 2, shown
    assert query(tmp_path, "SELECT reserved_for FROM role_bindings WHERE role = 'sounds'") == [(str(into),)]


def test_another_tools_chat_of_the_same_name_is_shown_beside_the_plan_never_in_its_id(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    code, lines = run(tmp_path, capsys, *FROM)
    assert code == 0 and not any('another tool' in line for line in lines)
    with sessions._writing(project(tmp_path)) as conn:
        msg_store.insert_pending(conn, msg_store.ChatMember('codex-0a1b2c3d', 'codex', 'sfx', 'd' * 64, 'pending',
                                                            'c' * 64, AT, AT, None, None, None, None))
        store.party(conn, 'pi-0001', 'pi:VFX')
        store.party(conn, 'pi-0002', 'pi:marsh')
    code, again = run(tmp_path, capsys, *FROM)
    at = again.index('same name in another tool:')
    assert code == 0 and again[-2] == lines[-2]
    assert 'SFX' in again[at + 1] and 'codex-0a1b2c3d' in again[at + 1]
    assert 'VFX' in again[at + 2] and 'pi-0001' in again[at + 2]
    assert not any('pi-0002' in line for line in again)
