"""Tests for merge --apply (j219 task 9, spec 2026-11-30 M1 apply order, M5 writes, M9 snapshot and undo, M10 proof,
Rev 2.1 rulings): the snapshot first, one write transaction rolled back on any failure, the commit, then each file
compared with the plan before it is written, byte for byte. Driven through the command line (`helpers.cli`) so the
real transaction scope runs; every path sits in the test's temp folder."""
import hashlib
import json
import os
from pathlib import Path

import sessions
import sessions_merge
import sessions_merge_fold
import sessions_merge_proof
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, cli, jsonl, patch_all, project, title, with_spaces,
                     write_record, write_transcript)
from sessions import Space
from sessions_agreement import project_spaces
from test_merge_plan import AT, NOTE, board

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
    """Every file under the test's root, byte for byte: the database, the rules, the backups."""
    return {path: path.read_bytes() for path in root.rglob('*') if path.is_file()}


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
    assert len(records) == 1 and records[0].counts == before and records[0].target == target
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


def test_rerun_keeps_first_snapshot_and_preimages(tmp_path, monkeypatch, capsys):
    """Re-run (Rev 2.1): no new database snapshot; a pre-image saved by the first apply stands, even when the file
    changed since; the manifest gains the post hash of the file now written."""
    board(tmp_path, monkeypatch)
    claude, audio = two_files(tmp_path)
    target = row_of(tmp_path, SID_A)
    real = refuse_audio(monkeypatch, audio)
    assert apply(tmp_path, capsys, *FROM)[0] == 1
    monkeypatch.setattr(os, 'replace', real)
    first = backups(tmp_path)
    folder = f'pre-merge-{target}-{STAMP}'
    assert first == [f'{folder}.db', f'{folder}/.claude/rules/audio.md', f'{folder}/CLAUDE.md',
                     f'{folder}/manifest.json']
    audio.write_bytes(OWNER + b'More.\n')
    code, lines = apply(tmp_path, capsys, *AGAIN)
    assert code == 0, lines
    assert backups(tmp_path) == first
    assert (sessions_folder(tmp_path) / 'backup' / folder / '.claude' / 'rules' / 'audio.md').read_bytes() == OWNER
    entries = manifest(tmp_path, target)
    assert entries['.claude/rules/audio.md']['pre'] == sha(OWNER)
    assert entries['.claude/rules/audio.md']['post'] == sha(audio.read_bytes())
    assert entries['CLAUDE.md']['post'] == sha(claude.read_bytes())


def test_rerun_after_success_is_already_merged(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    two_files(tmp_path)
    assert apply(tmp_path, capsys, *FROM)[0] == 0
    before = files_of(tmp_path)
    code, lines = run(tmp_path, capsys, *AGAIN)
    assert code == 0 and '  already merged into this session: SFX, VFX (files only)' in lines
    code, lines = run(tmp_path, capsys, *AGAIN, '--apply', '--plan', lines[-2].split()[1])
    assert code == 0, lines
    assert files_of(tmp_path) == before


def test_manifest_and_undo_text(tmp_path, monkeypatch, capsys):
    board(tmp_path, monkeypatch)
    claude, audio = two_files(tmp_path)
    target = row_of(tmp_path, SID_A)
    code, lines = apply(tmp_path, capsys, *FROM)
    assert code == 0, lines
    entries = manifest(tmp_path, target)
    assert entries == {
        'CLAUDE.md': {'path': 'CLAUDE.md', 'pre': sha(MIXING), 'post': sha(claude.read_bytes())},
        '.claude/rules/audio.md': {'path': '.claude/rules/audio.md', 'pre': sha(OWNER), 'post': sha(audio.read_bytes())}}
    backup = (sessions_folder(tmp_path) / 'backup').as_posix()
    undo = lines[lines.index('undo, by hand:') + 1:]
    assert undo[0] == '  1. close every session of this project'
    assert undo[1].startswith(f'  2. copy {backup}/pre-merge-{target}-{STAMP}.db over ')
    assert 'database writes made after the merge are lost' in undo[1]
    assert undo[2].startswith(f'  3. copy each file in {backup}/pre-merge-{target}-{STAMP}/ back')
    assert 'manifest' in undo[2] and 'post' in undo[2]
    commit = lines[lines.index('commit the changed files (the merge commits none):') + 1]
    assert commit == f'  {project(tmp_path).as_posix()}: .claude/rules/audio.md, CLAUDE.md'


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
