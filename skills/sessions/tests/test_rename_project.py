"""rename-project (j187): after a project folder rename, Sinter's stores follow. Every root is under tmp_path."""
# testing-select: entry test
# (keep one test here that goes through sessions.main and loads the real testing.py)
import sqlite3
import sys

import pytest

import sessions
import sessions_tokens as tokens
from helpers import NOW, SID_A, SID_B, SID_C, SID_D, live_record, put_file
from sessions_tokens_jobs import project_key_of
from test_tokens_store import agent_text, main_text, write


@pytest.fixture
def place(tmp_path):
    config = tmp_path / 'config'
    old, new = tmp_path / 'work' / 'Orchard', tmp_path / 'work' / 'Grove'
    new.mkdir(parents=True)
    return config, old, new


def run(place, *extra):
    config, old, new = place
    return sessions.main(['rename-project', '--from', str(old), '--to', str(new), *extra],
                         {'CLAUDE_CONFIG_DIR': str(config)}, NOW)


def snapshot(folder):
    # SQLite's -wal and -shm beside a store a read opened: its own (sessions_tokens.read_store)
    return {str(p): (p.read_bytes() if p.is_file() else None) for p in sorted(folder.rglob('*'))
            if not p.name.endswith(('-wal', '-shm'))}


def history(config, path):
    return config / 'projects' / project_key_of(path)


def seed_history(config, path):
    folder = history(config, path)
    write(folder / 's1.jsonl', main_text())
    write(folder / 's1' / 'subagents' / 'agent-a.jsonl', agent_text(), {'agentType': 'lean-worker', 'toolUseId': 't1'})
    tokens.update(config, NOW, 55)
    return folder


def paths(config):
    connection = sqlite3.connect(tokens.db_path(config))
    try:
        found = set()
        for table in ('transcripts', *tokens._PATH_TABLES):
            found |= {row[0].split('/')[0] for row in connection.execute(f'SELECT path FROM {table}')}
        found |= {row[0].split('/')[0] for row in connection.execute('SELECT parent_path FROM agent_links')}
        found |= {row[0] for row in connection.execute('SELECT project_key FROM job_tokens')}
        return found
    finally:
        connection.close()


def calls(config):
    connection = sqlite3.connect(tokens.db_path(config))
    try:
        return connection.execute('SELECT SUM(calls) FROM buckets').fetchone()[0]
    finally:
        connection.close()


def record(config, path):
    folder = config / 'sinter' / 'tests' / sessions_rename_key(path)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'runs.jsonl').write_text('{"run": 1}\n', encoding='utf-8')
    return folder


def sessions_rename_key(path):
    import sessions_rename
    return sessions_rename.testing_module({}).record_key(path)


def test_a_missing_new_folder_is_refused(place, capsys):
    place[2].rmdir()
    assert run(place, '--apply') == 2
    assert 'does not exist' in capsys.readouterr().out


def test_an_old_folder_still_there_is_refused(place, capsys):
    place[1].mkdir()
    assert run(place, '--apply') == 2
    assert 'still exists' in capsys.readouterr().out


def test_the_dry_run_changes_nothing_and_names_every_step(place, capsys, tmp_path):
    config, old, new = place
    record(config, old)
    seed_history(config, old)
    admin = new / '.git' / 'worktrees' / 'agent-x'
    admin.mkdir(parents=True)
    (admin / 'gitdir').write_text(f'{old.as_posix()}/.claude/worktrees/agent-x/.git\n', encoding='utf-8')
    (new / '.claude' / 'worktrees' / 'agent-x').mkdir(parents=True)
    (new / 'docs').mkdir()
    (new / 'docs' / 'backup.md').write_text(f'Command: copy {old.as_posix()} D:/\nKeep: 7\n', encoding='utf-8')
    before = snapshot(tmp_path)
    assert run(place, '--history') == 0
    said = capsys.readouterr().out
    assert snapshot(tmp_path) == before
    assert 'Testing record: would move' in said
    assert 'History: would move' in said
    assert 'Tokens: would rewrite 2 transcripts' in said
    assert f'worktree repair "{new / ".claude" / "worktrees" / "agent-x"}"' in said
    assert f'heldDones:{old.as_posix()}' in said and f'backup:{old.as_posix()}' in said
    assert 'line 1: Command: copy' in said
    assert said.index('rename the folder') < said.index('restart')


def test_apply_moves_the_testing_record(place, capsys):
    config, old, new = place
    source = record(config, old)
    assert run(place, '--apply') == 0
    assert not source.exists()
    assert (config / 'sinter' / 'tests' / sessions_rename_key(new) / 'runs.jsonl').is_file()


def test_a_testing_record_already_kept_for_the_new_folder_is_refused(place, capsys):
    config, old, new = place
    source = record(config, old)
    record(config, new)
    assert run(place, '--apply') == 2
    assert 'Testing record: refused' in capsys.readouterr().out
    assert (source / 'runs.jsonl').is_file()


def test_apply_with_history_moves_it_and_rewrites_the_tokens_keys_after_a_backup(place, capsys):
    config, old, new = place
    seed_history(config, old)
    counted = calls(config)
    assert run(place, '--apply', '--history') == 0
    assert not history(config, old).exists() and (history(config, new) / 's1.jsonl').is_file()
    assert paths(config) == {project_key_of(new)}
    backups = list((config / 'sinter').glob('tokens.db.bak-*'))
    assert len(backups) == 1
    kept = sqlite3.connect(backups[0])
    assert kept.execute('SELECT COUNT(*) FROM transcripts').fetchone()[0] == 2
    kept.close()
    assert tokens.update(config, NOW, 55).files_read == 0  # nothing read again: no double count
    assert calls(config) == counted


def test_a_scan_after_a_hand_move_keeps_the_new_rows_and_drops_the_old(place, capsys):
    config, old, new = place
    seed_history(config, old)
    counted = calls(config)
    history(config, old).rename(history(config, new))
    tokens.update(config, NOW, 55)
    assert calls(config) == 2 * counted
    assert run(place, '--apply') == 0
    assert '2 read again under the new name' in capsys.readouterr().out
    assert paths(config) == {project_key_of(new)}
    assert calls(config) == counted


def test_tokens_stay_while_the_history_stays_under_the_old_name(place, capsys):
    config, old, new = place
    seed_history(config, old)
    assert run(place, '--apply') == 0
    said = capsys.readouterr().out
    assert 'Tokens: not rewritten' in said and ('Move-Item' in said or 'mv ' in said)
    assert paths(config) == {project_key_of(old)}


def test_history_is_not_moved_while_a_live_session_works_in_the_old_folder(place, capsys):
    config, old, new = place
    seed_history(config, old)
    live_record(config, cwd=str(old))
    assert run(place, '--apply', '--history') == 2
    assert 'History: refused' in capsys.readouterr().out
    assert history(config, old).is_dir()


def test_history_is_not_merged_into_an_existing_folder_holding_the_same_name(place, capsys):
    config, old, new = place
    seed_history(config, old)
    history(config, new).mkdir()
    (history(config, new) / 's1.jsonl').write_text('', encoding='utf-8')
    assert run(place, '--apply', '--history') == 2
    said = capsys.readouterr().out
    assert 'History: refused' in said and 's1.jsonl' in said
    assert (history(config, old) / 's1.jsonl').is_file()


def test_history_merges_into_an_existing_folder_a_session_in_the_new_folder_made(place, capsys):
    config, old, new = place
    seed_history(config, old)
    history(config, new).mkdir()
    (history(config, new) / 'own.jsonl').write_text('', encoding='utf-8')
    assert run(place, '--apply', '--history') == 0
    assert 'History: merged' in capsys.readouterr().out
    assert not history(config, old).exists()
    assert {p.name for p in history(config, new).iterdir()} == {'own.jsonl', 's1.jsonl', 's1'}
    assert paths(config) == {project_key_of(new)}


@pytest.mark.skipif(sys.platform != 'win32', reason="a drive letter's case: Windows")
def test_the_history_folder_keeps_its_drive_letter_case(place, capsys):
    config, old, new = place
    folder = seed_history(config, old)
    lower = folder.with_name(folder.name[0].lower() + folder.name[1:])
    folder.rename(folder.with_name('x'))
    (folder.with_name('x')).rename(lower)
    tokens.update(config, NOW, 55)  # the store now keys the lower-case name too: forget the upper-case rows first
    connection = sqlite3.connect(tokens.db_path(config))
    for table in ('transcripts', *tokens._PATH_TABLES):
        connection.execute(f'DELETE FROM {table} WHERE path GLOB ?', (folder.name + '/*',))  # LIKE ignores case
    connection.execute('DELETE FROM job_tokens WHERE project_key = ?', (folder.name,))
    connection.commit()
    connection.close()
    assert run(place, '--apply', '--history') == 0
    moved = project_key_of(new)
    moved = moved[0].lower() + moved[1:]
    assert [p.name for p in (config / 'projects').iterdir()] == [moved]
    assert tokens.update(config, NOW, 55).files_read == 0


@pytest.mark.skipif(sys.platform != 'win32', reason="a drive letter's case: Windows")
def test_one_transcript_kept_under_two_spellings_moves_once(place, capsys):
    """Review M3: a case-only history folder change keys one file twice; both cannot take one new path."""
    config, old, new = place
    folder = seed_history(config, old)
    counted = calls(config)
    folder.rename(folder.with_name('x'))
    folder.with_name('x').rename(folder.with_name(folder.name[0].lower() + folder.name[1:]))
    tokens.update(config, NOW, 55)
    assert calls(config) == 2 * counted
    assert run(place, '--apply', '--history') == 0
    assert len(paths(config)) == 1
    assert calls(config) == counted


def test_a_scan_between_the_history_move_and_the_lock_is_not_a_collision(place, capsys, monkeypatch):
    """Review M2: the tokens plan is read under the scan lock, so rows a scan wrote just before it count."""
    config, old, new = place
    seed_history(config, old)
    counted = calls(config)
    take, scanned = tokens._take_lock, []

    def scan_first(root):
        if not scanned:  # the mod's scan, after the history move, before this command's lock
            scanned.append(True)
            monkeypatch.setattr(tokens, '_take_lock', take)
            tokens.update(config, NOW, 55)
        return take(root)
    monkeypatch.setattr(tokens, '_take_lock', scan_first)
    assert run(place, '--apply', '--history') == 0
    assert paths(config) == {project_key_of(new)}
    assert calls(config) == counted


def test_a_step_that_fails_is_reported_and_the_moves_before_it_still_show(place, capsys, monkeypatch):
    """Review M1: an error in one step: its own line, the lines before it kept, exit 2."""
    import sessions_rename
    config, old, new = place
    record(config, old)

    def broken(*_):
        raise sqlite3.OperationalError('database or disk is full')
    monkeypatch.setattr(sessions_rename, '_tokens_step', broken)
    assert run(place, '--apply') == 2
    said = capsys.readouterr().out
    assert 'Testing record: moved' in said
    assert 'Tokens: failed: database or disk is full' in said
    assert 'Worktrees:' in said


def test_a_dry_run_that_would_refuse_exits_2(place, capsys):
    config, old, new = place
    record(config, old)
    record(config, new)
    assert run(place) == 2
    assert 'Testing record: refused' in capsys.readouterr().out


def test_the_double_count_note_shows_only_when_tokens_are_rewritten(place, capsys):
    config, old, new = place
    record(config, old)
    assert run(place, '--apply') == 0
    assert 'A tokens scan after' not in capsys.readouterr().out
    seed_history(config, new.with_name('Orchard'))
    assert run(place, '--history') == 0
    assert 'A tokens scan after' in capsys.readouterr().out


def test_backup_md_lines_are_matched_on_the_old_path_only(place, capsys):
    config, old, new = place
    (new / 'docs').mkdir()
    (new / 'docs' / 'backup.md').write_text(f'Orchard notes\nCommand: copy {old} D:\\\n', encoding='utf-8')
    run(place)
    said = capsys.readouterr().out
    assert 'line 2: Command: copy' in said
    assert 'line 1:' not in said


def git(*words, cwd):
    import subprocess
    done = subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *words], cwd=cwd,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_apply_repairs_the_linked_worktrees_after_the_rename(place, capsys, tmp_path):
    """Review, unverified item: `git worktree repair` under --apply, on a repo under tmp_path only."""
    config, old, new = place
    new.rmdir()
    old.mkdir(parents=True)
    hooks = tmp_path / 'no-hooks'
    hooks.mkdir()
    git('init', '-q', cwd=old)
    git('config', 'core.hooksPath', str(hooks), cwd=old)  # this test repo runs no global hook
    git('commit', '-q', '--allow-empty', '-m', 'start', cwd=old)
    tree = old / '.claude' / 'worktrees' / 'agent-x'
    git('worktree', 'add', '-q', '-b', 'agent-x', str(tree), cwd=old)
    old.rename(new)
    assert run(place, '--apply') == 0
    assert 'Worktrees: ran git' in capsys.readouterr().out
    moved = new / '.claude' / 'worktrees' / 'agent-x'
    assert 'Grove' in (moved / '.git').read_text(encoding='utf-8')
    assert git('rev-parse', '--abbrev-ref', 'HEAD', cwd=moved).strip() == 'agent-x'


def test_rename_project_moves_cwd_rows(place, capsys, tmp_path):
    """sessions.cwd equal to the old folder (case and slash style aside) follows the move, in the project's own
    database; a row below it or elsewhere stays; the dry run only says so."""
    config, old, new = place
    put_file(tmp_path, SID_A, 'Plain.', folder=new, cwd=str(old))
    put_file(tmp_path, SID_B, 'Slashes.', folder=new, cwd=old.as_posix().upper().replace('/', '\\') + '\\')
    put_file(tmp_path, SID_C, 'Below.', folder=new, cwd=str(old / 'sub'))
    put_file(tmp_path, SID_D, 'Elsewhere.', folder=new, cwd=str(tmp_path / 'else'))

    def cwds():
        connection = sqlite3.connect(new / sessions.DATABASE)
        try:
            return dict(connection.execute('SELECT conversation_id, cwd FROM sessions'))
        finally:
            connection.close()

    before = cwds()
    assert run(place) == 0
    assert 'Session rows: would move cwd of 2 row(s)' in capsys.readouterr().out
    assert cwds() == before
    assert run(place, '--apply') == 0
    assert 'Session rows: moved cwd of 2 row(s)' in capsys.readouterr().out
    after = cwds()
    assert after[SID_A] == str(new)
    assert after[SID_B].replace('/', '\\').casefold() == str(new).replace('/', '\\').casefold()
    assert after[SID_C] == before[SID_C] and after[SID_D] == before[SID_D]
    assert run(place, '--apply') == 0  # idempotent
    assert 'Session rows: none with cwd' in capsys.readouterr().out
