"""Tests for the one-line answer when a write meets a read-only .claude (CIDE #6: the Linux Bash sandbox mounts every
.claude read-only), and for a state link whose folder is missing."""
import errno
import json
import os
import sqlite3
import stat

import pytest

import sessions
import sessions_store as store
from helpers import (FOLDER_MODES, NOT_ROOT, SID_A, START, SYMLINKS, cli, jsonl, patch_all, project, put_json_file,
                     title, write_record, write_transcript)


def line(path):
    return sessions.READ_ONLY.format(path=path)


def raising(monkeypatch, error):
    """Every command raises `error`, as one meeting it would: main's answer is all these tests read."""
    def dispatch(*args):
        raise error

    monkeypatch.setattr(sessions, '_dispatch', dispatch)


def operational(text, code=None):
    error = sqlite3.OperationalError(text)
    if code is not None:
        error.sqlite_errorcode = code
    return error


def a_session(root, capsys):
    """A session with a status written, so the database exists."""
    write_record(root, 100, SID_A)
    write_transcript(root, SID_A, jsonl(title(SID_A, 'guns')))
    put_json_file(root, SID_A, 'Weapons.', pid=100, procStart=str(START + 100))
    assert doing(root, 'one') == 0
    capsys.readouterr()


def doing(root, text):
    return cli(root, 'status', '--doing', text, CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')


def roles(root):
    return project(root) / '.claude' / 'session-roles'


@pytest.mark.parametrize('error, kind', [
    (operational('attempt to write a readonly database', 1544), store.StoreReadOnly),  # READONLY_DIRECTORY
    (operational('some other words', 8), store.StoreReadOnly),
    (operational('attempt to write a readonly database'), store.StoreReadOnly),  # Python 3.10: no code
    (operational('database is locked', 5), store.StoreBusy),
])
def test_sqlite_readonly_is_its_own_error_not_busy(tmp_path, error, kind):
    path = tmp_path / 'sessions.db'
    with pytest.raises(kind) as caught:
        with store.classified(path):
            raise error
    assert caught.value.path == path


@NOT_ROOT
def test_a_read_only_database_file_says_so_not_busy(tmp_path, capsys):
    a_session(tmp_path, capsys)
    database = roles(tmp_path) / store.DB_NAME
    os.chmod(database, stat.S_IREAD)
    try:
        assert doing(tmp_path, 'two') == 1
    finally:
        os.chmod(database, stat.S_IREAD | stat.S_IWRITE)
    assert capsys.readouterr().out == line(database.as_posix()) + '\n'


def test_erofs_anywhere_names_its_path(tmp_path, monkeypatch, capsys):
    raising(monkeypatch, OSError(errno.EROFS, 'Read-only file system', '/data/p/notes.md'))
    assert cli(tmp_path, 'all') == 1
    assert capsys.readouterr().out == line('/data/p/notes.md') + '\n'


def test_erofs_without_a_filename_names_the_state_folder(tmp_path, monkeypatch, capsys):
    raising(monkeypatch, OSError(errno.EROFS, 'Read-only file system'))
    assert cli(tmp_path, 'all') == 1
    assert capsys.readouterr().out == line('.claude/session-roles') + '\n'


@pytest.mark.parametrize('number', [errno.EACCES, errno.EPERM])
def test_eacces_or_eperm_under_claude_is_the_line(tmp_path, monkeypatch, capsys, number):
    patch_all(monkeypatch, '_posix', lambda: True)
    name = (roles(tmp_path) / 'a').as_posix()
    raising(monkeypatch, PermissionError(number, 'Permission denied', name))
    assert cli(tmp_path, 'all') == 1
    assert capsys.readouterr().out == line(name) + '\n'


def test_a_file_in_use_on_windows_keeps_its_own_words(tmp_path, monkeypatch, capsys):
    # Windows reports a file another process holds (WinError 32) as EACCES: retry advice, not the sandbox's line.
    patch_all(monkeypatch, '_posix', lambda: False)
    failure = sessions.WriteFailed('Could not write _coordinator.md: try again in a moment.')
    failure.__cause__ = PermissionError(errno.EACCES, 'The process cannot access the file',
                                        (roles(tmp_path) / '_coordinator.md').as_posix())
    raising(monkeypatch, failure)
    assert cli(tmp_path, 'all') == 1
    assert capsys.readouterr().out == 'Could not write _coordinator.md: try again in a moment.\n'


def test_eacces_outside_claude_is_raised_as_before(tmp_path, monkeypatch):
    raising(monkeypatch, PermissionError(errno.EACCES, 'Permission denied', (project(tmp_path) / 'src').as_posix()))
    with pytest.raises(PermissionError):
        cli(tmp_path, 'all')


def test_store_read_only_without_a_path_names_the_database(tmp_path, monkeypatch, capsys):
    raising(monkeypatch, store.StoreReadOnly(None, 'attempt to write a readonly database'))
    assert cli(tmp_path, 'all') == 1
    assert capsys.readouterr().out == line('.claude/session-roles/sessions.db') + '\n'


def test_write_failed_from_erofs_is_the_line_and_otherwise_its_own_words(tmp_path, monkeypatch, capsys):
    failure = sessions.WriteFailed('Could not set up x.')
    failure.__cause__ = OSError(errno.EROFS, 'Read-only file system', '/p/.claude/rules/sessions.md')
    raising(monkeypatch, failure)
    assert cli(tmp_path, 'all') == 1
    assert capsys.readouterr().out == line('/p/.claude/rules/sessions.md') + '\n'
    failure.__cause__ = PermissionError(errno.EACCES, 'Permission denied', '/p/src/a')
    assert cli(tmp_path, 'all') == 1
    assert capsys.readouterr().out == 'Could not set up x.\n'


def test_board_json_gets_the_line_as_json(tmp_path, monkeypatch, capsys):
    raising(monkeypatch, OSError(errno.EROFS, 'Read-only file system', '/p/x'))
    assert cli(tmp_path, 'board', '--json') == 1
    assert json.loads(capsys.readouterr().out) == {'error': line('/p/x')}


def test_file_exists_on_a_real_folder_is_raised(tmp_path, monkeypatch):
    raising(monkeypatch, FileExistsError(errno.EEXIST, 'File exists', str(tmp_path)))
    with pytest.raises(FileExistsError):
        cli(tmp_path, 'all')


@SYMLINKS
def test_a_dangling_state_link_says_so(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns')))
    os.symlink('../.sinter/session-roles', roles(tmp_path), target_is_directory=True)
    assert doing(tmp_path, 'one') == 1
    assert capsys.readouterr().out == sessions.DANGLING.format(target='../.sinter/session-roles') + '\n'


def read_only_answer(out):
    """The read-only line naming something under .claude: which file a write meets first is the code's business."""
    named, said, _ = out.partition(' is read-only here (the Bash sandbox')
    return out.count('\n') == 1 and bool(said) and '.claude' in named


@FOLDER_MODES
def test_a_read_only_claude_folder_is_the_line_end_to_end(tmp_path, capsys):
    a_session(tmp_path, capsys)
    folders = (project(tmp_path) / '.claude', roles(tmp_path))
    for folder in folders:
        os.chmod(folder, 0o555)
    try:
        assert doing(tmp_path, 'two') == 1
    finally:
        for folder in folders:
            os.chmod(folder, 0o755)
    assert read_only_answer(capsys.readouterr().out)


@FOLDER_MODES
def test_a_read_only_state_folder_without_a_database_is_the_line(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns')))
    roles(tmp_path).mkdir(parents=True)
    os.chmod(roles(tmp_path), 0o555)
    try:
        assert doing(tmp_path, 'one') == 1
    finally:
        os.chmod(roles(tmp_path), 0o755)
    out = capsys.readouterr().out
    assert read_only_answer(out) and out.strip() != sessions.BUSY
