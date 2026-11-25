"""rename-project (j187): after a project folder rename, CIDE's stores follow. Every root is under tmp_path."""
import sqlite3
import sys

import pytest

import sessions
import sessions_tokens as tokens
from helpers import NOW, live_record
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
    folder = config / 'cide' / 'tests' / sessions_rename_key(path)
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
    assert (config / 'cide' / 'tests' / sessions_rename_key(new) / 'runs.jsonl').is_file()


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
    backups = list((config / 'cide').glob('tokens.db.bak-*'))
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


def test_history_is_not_moved_onto_an_existing_folder(place, capsys):
    config, old, new = place
    seed_history(config, old)
    history(config, new).mkdir()
    assert run(place, '--apply', '--history') == 2
    assert 'History: refused' in capsys.readouterr().out
    assert (history(config, old) / 's1.jsonl').is_file()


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
