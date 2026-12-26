"""`setup --state-dir` (CIDE #6): the sessions state moved to a writable folder inside the project and
.claude/session-roles linked there, for a Linux Bash sandbox that mounts every .claude read-only.

Refusals and the dry run run everywhere (the platform patched to linux). Tests that make a symbolic link skip where
os.symlink fails (Windows without Developer Mode): the Linux suite runs them."""
import os
import sqlite3
from pathlib import Path

import pytest

import sessions
import sessions_store as store
from helpers import (FOLDER_MODES, SID_A, START, SYMLINKS, cli, crew, fresh_repo, git, me, patch_all, project,
                     put_file, read_file, write_record)
from sessions import State

TARGET = '.sinter/session-roles'
LINK = os.path.join('..', '.sinter', 'session-roles')  # the platform's separator: '/' where links are made


@pytest.fixture(autouse=True)
def on_linux(monkeypatch):
    patch_all(monkeypatch, '_platform', lambda: 'linux')


def records(root):
    """Claude Code's session records folder, empty: the records can be read and no session runs."""
    (root / 'sessions').mkdir(exist_ok=True)


def roles(folder):
    return folder / '.claude' / 'session-roles'


def everything(folder):
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob('*'))


def state_dir(root, path=TARGET, *more, **env):
    return cli(root, 'setup', '--state-dir', path, *more, **env)


def refused(root, capsys, path=TARGET, *more):
    """The command refuses, and the project is as it was."""
    folder = project(root)
    before = everything(folder)
    assert state_dir(root, path, *more) == 2
    assert everything(folder) == before
    return capsys.readouterr().out


def state_states(monkeypatch, state):
    patch_all(monkeypatch, 'process_state', lambda pid, start: state)


# -- refused, nothing written -----------------------------------------------------------------------------------------

def test_windows_is_refused_even_as_a_dry_run(tmp_path, monkeypatch, capsys):
    records(tmp_path)
    patch_all(monkeypatch, '_platform', lambda: 'win32')
    assert 'Windows needs none' in refused(tmp_path, capsys, TARGET, '--dry-run')


@pytest.mark.parametrize('path', ['../elsewhere', 'ABSOLUTE', '.'])
def test_a_folder_outside_the_project_is_refused(tmp_path, capsys, path):
    records(tmp_path)
    path = str(tmp_path / 'other') if path == 'ABSOLUTE' else path
    assert 'name a folder inside the project' in refused(tmp_path, capsys, path)


@SYMLINKS
def test_a_claude_folder_linked_out_of_the_project_is_refused(tmp_path, capsys):
    # Fault: the project it leads to loses its sessions state to this one.
    records(tmp_path)
    other = (project(tmp_path) / '.claude').rename(tmp_path / 'other')
    (other / 'session-roles').mkdir(exist_ok=True)
    (project(tmp_path, set_up=False) / '.claude').symlink_to(other, target_is_directory=True)
    assert 'outside this project' in refused(tmp_path, capsys)
    assert (other / 'session-roles').is_dir()


def test_a_folder_inside_claude_is_refused(tmp_path, capsys):
    records(tmp_path)
    assert 'outside its .claude folder' in refused(tmp_path, capsys, '.claude/state')


def test_a_file_is_refused(tmp_path, capsys):
    records(tmp_path)
    (project(tmp_path) / '.sinter').mkdir()
    (project(tmp_path) / TARGET).write_text('x', encoding='utf-8')
    assert 'is a file' in refused(tmp_path, capsys)


def test_a_non_empty_folder_beside_a_real_state_folder_is_refused(tmp_path, capsys):
    records(tmp_path)
    roles(project(tmp_path)).mkdir()
    (roles(project(tmp_path)) / 'sessions.db').write_text('', encoding='utf-8')
    (project(tmp_path) / TARGET).mkdir(parents=True)
    (project(tmp_path) / TARGET / 'notes.md').write_text('x', encoding='utf-8')
    assert 'is not empty' in refused(tmp_path, capsys)


def test_a_non_empty_folder_without_a_database_is_refused(tmp_path, capsys):
    records(tmp_path)
    (project(tmp_path) / TARGET).mkdir(parents=True)
    (project(tmp_path) / TARGET / 'notes.md').write_text('x', encoding='utf-8')
    out = refused(tmp_path, capsys)
    assert 'holds no sessions.db' in out and 'interrupted move, move it back to .claude/session-roles' in out


def test_a_leftover_folder_at_the_temporary_name_is_refused_even_as_a_dry_run(tmp_path, capsys):
    records(tmp_path)
    Path(str(roles(project(tmp_path))) + '.new').mkdir()
    assert 'is not a link' in refused(tmp_path, capsys, TARGET, '--dry-run')
    assert 'is not a link' in refused(tmp_path, capsys)


def test_a_failed_link_leaves_no_folders_behind(tmp_path, monkeypatch, capsys):
    records(tmp_path)

    def refuse(*args, **kwargs):
        raise PermissionError(13, 'Permission denied')

    monkeypatch.setattr(os, 'symlink', refuse)
    assert 'nothing changed' in refused(tmp_path, capsys, '.sinter/deep/state')


def test_unreadable_records_are_refused(tmp_path, capsys):
    assert 'set CLAUDE_CONFIG_DIR as Claude Code has it' in refused(tmp_path, capsys)


@pytest.mark.parametrize('state', [State.RUNNING, State.UNVERIFIED])
def test_a_running_or_unverified_session_is_refused_and_named(tmp_path, monkeypatch, capsys, state):
    write_record(tmp_path, 100, SID_A)
    state_states(monkeypatch, state)
    out = refused(tmp_path, capsys)
    assert out.startswith('Sessions still run in this project (acme-64)')


def test_a_session_in_a_subfolder_blocks(tmp_path, monkeypatch, capsys):
    write_record(tmp_path, 100, SID_A, cwd=str(project(tmp_path) / 'sub'))
    state_states(monkeypatch, State.RUNNING)
    assert 'Sessions still run' in refused(tmp_path, capsys)


def test_a_session_elsewhere_or_gone_does_not_block(tmp_path, monkeypatch, capsys):
    write_record(tmp_path, 100, SID_A, cwd=str(tmp_path / 'work' / 'AcmeTwo'))
    write_record(tmp_path, 101, SID_A)
    patch_all(monkeypatch, 'process_state', lambda pid, start: State.RUNNING if pid == 100 else State.GONE)
    assert state_dir(tmp_path, TARGET, '--dry-run') == 0
    assert capsys.readouterr().out.startswith('Would make ')


def test_another_disk_is_refused(tmp_path, monkeypatch, capsys):
    records(tmp_path)
    patch_all(monkeypatch, '_device', lambda path: 2 if Path(path).name == '.claude' else 1)
    assert 'on another disk' in refused(tmp_path, capsys)


@pytest.mark.parametrize('name, quote', [('deep', ''), ('deep;id', '"')])
def test_an_unwritable_parent_gives_the_sudo_line(tmp_path, monkeypatch, capsys, name, quote):
    records(tmp_path)
    patch_all(monkeypatch, '_writable', lambda folder: False)
    out = refused(tmp_path, capsys, f'.sinter/{name}/state')
    folder = (project(tmp_path) / '.sinter' / name).resolve().as_posix()
    assert f'sudo install -d -o "$USER" {quote}{folder}{quote}, then' in out


@pytest.mark.parametrize('more', [('--refresh',), ('--coordinator',), ('--no-coordinator',)])
def test_state_dir_with_refresh_or_coordinator_is_refused(tmp_path, capsys, more):
    records(tmp_path)
    assert 'goes alone, or with the first setup' in refused(tmp_path, capsys, TARGET, *more)


def test_state_dir_with_user_on_a_set_up_project_is_refused(tmp_path, capsys):
    records(tmp_path)
    assert 'exists already' in refused(tmp_path, capsys, TARGET, '--user', 'Robin')


# -- the plan ---------------------------------------------------------------------------------------------------------

def test_spellings_inside_the_project_are_one_target(tmp_path):
    records(tmp_path)
    folder = project(tmp_path)
    caller = sessions.find_caller(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)}, need_records=False)
    targets = {sessions.plan_state_dir(tmp_path, caller, folder, spelling).target
               for spelling in ('./.sinter/session-roles/', str(folder / '.sinter' / 'session-roles'),
                                '.claude/../.sinter/session-roles')}
    assert targets == {Path(os.path.realpath(folder / '.sinter' / 'session-roles'))}


def test_a_dry_run_says_what_it_would_do_and_writes_nothing(tmp_path, capsys):
    records(tmp_path)
    folder = project(tmp_path)
    before = everything(folder)
    assert state_dir(tmp_path, TARGET, '--dry-run') == 0
    assert capsys.readouterr().out == f'Would make {TARGET} and link .claude/session-roles there ({LINK}).\n'
    roles(folder).mkdir()
    before = everything(folder)
    assert state_dir(tmp_path, TARGET, '--dry-run') == 0
    assert capsys.readouterr().out == (f"Would move this project's sessions state to {TARGET} and link "
                                       f'.claude/session-roles there ({LINK}).\n')
    roles(folder).rmdir()
    (folder / TARGET).mkdir(parents=True)
    (folder / TARGET / store.DB_NAME).write_text('', encoding='utf-8')
    before = everything(folder)
    assert state_dir(tmp_path, TARGET, '--dry-run') == 0
    assert capsys.readouterr().out == (f'Would finish an interrupted move: link .claude/session-roles to {TARGET} '
                                       f'({LINK}).\n')
    assert everything(folder) == before


def test_a_first_setup_dry_run_shows_the_agreement_and_the_link(tmp_path, monkeypatch, capsys):
    fresh_repo(tmp_path, monkeypatch)
    records(tmp_path)
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--state-dir', TARGET, '--dry-run') == 0
    out = capsys.readouterr().out
    assert out.startswith('Would set up ') and f'\nWould make {TARGET} and link .claude/session-roles there' in out


def test_exclude_extra_entries_are_added_once(tmp_path, monkeypatch):
    repo = fresh_repo(tmp_path, monkeypatch)
    extra = ('/.claude/session-roles', f'/{TARGET}/')
    assert sessions.exclude_from_git(repo, extra) == [*sessions.EXCLUDES, *extra]
    assert sessions.exclude_from_git(repo, extra) == []
    assert sessions.exclude_from_git(repo) == []


# -- the move (symbolic links) ----------------------------------------------------------------------------------------

def moved(root, monkeypatch, capsys, path=TARGET):
    """The state moved, every session judged gone while it moves."""
    with monkeypatch.context() as patched:
        patch_all(patched, 'process_state', lambda pid, start: State.GONE)
        patch_all(patched, '_platform', lambda: 'linux')
        result = state_dir(root, path)
    return result, capsys.readouterr().out


def with_state(root, capsys):
    """A session whose status is written: the database exists under .claude/session-roles."""
    put_file(root, SID_A, 'Weapons.', pid=100, procStart=str(START + 100))
    write_record(root, 100, SID_A)
    assert cli(root, 'status', '--doing', 'one', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    capsys.readouterr()


@SYMLINKS
def test_the_move_links_relative_and_the_database_opens_through_it(tmp_path, monkeypatch, capsys):
    with_state(tmp_path, capsys)
    folder = project(tmp_path)
    result, out = moved(tmp_path, monkeypatch, capsys)
    assert result == 0 and out.startswith(f"Moved this project's sessions state to {TARGET}:\n")
    assert os.readlink(roles(folder)) == LINK
    assert (folder / TARGET / store.DB_NAME).is_file()
    assert not os.path.lexists(str(roles(folder)) + '.new')
    assert cli(tmp_path, 'status', '--doing', 'two', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    assert read_file(tmp_path)['status']['doing'] == 'two'


@SYMLINKS
@FOLDER_MODES
def test_after_the_move_commands_write_only_under_the_target(tmp_path, monkeypatch, capsys):
    with_state(tmp_path, capsys)
    folder = project(tmp_path)
    assert moved(tmp_path, monkeypatch, capsys)[0] == 0
    os.chmod(folder / '.claude', 0o555)
    try:
        assert cli(tmp_path, 'status', '--doing', 'two', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
        assert cli(tmp_path, 'register', '--note', 'Guns.', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    finally:
        os.chmod(folder / '.claude', 0o755)
    assert sorted(os.listdir(folder / '.claude')) == ['rules', 'session-roles']


@SYMLINKS
def test_after_clear_after_the_move_writes_under_the_target(tmp_path, monkeypatch, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', pid=77, procStart=str(START + 77))
    assert moved(tmp_path, monkeypatch, capsys)[0] == 0
    end = '{"session_id": "%s", "hook_event_name": "SessionEnd", "reason": "clear"}' % SID_A
    assert sessions.run_after_clear(tmp_path, me(tmp_path), end) == 0
    assert read_file(tmp_path)['pid'] == 100
    assert os.path.islink(roles(project(tmp_path)))


def renames(monkeypatch, before_each):
    """os.rename, with `before_each(call number, source, target)` run first."""
    real, calls = os.rename, []

    def spy(source, target):
        calls.append((source, target))
        before_each(len(calls), source, target)
        real(source, target)

    monkeypatch.setattr(os, 'rename', spy)
    return calls


@SYMLINKS
def test_the_temporary_link_exists_before_the_state_moves(tmp_path, monkeypatch, capsys):
    with_state(tmp_path, capsys)
    temporary = str(roles(project(tmp_path))) + '.new'
    seen = []
    renames(monkeypatch, lambda number, source, target: seen.append(os.path.islink(temporary)))
    assert moved(tmp_path, monkeypatch, capsys)[0] == 0
    assert seen == [True, True]


@SYMLINKS
def test_a_failed_move_removes_the_temporary_link_and_changes_nothing(tmp_path, monkeypatch, capsys):
    with_state(tmp_path, capsys)
    folder = project(tmp_path)

    def refuse(number, source, target):
        raise PermissionError(13, 'Permission denied')

    renames(monkeypatch, refuse)
    result, out = moved(tmp_path, monkeypatch, capsys)
    assert result == 2 and 'nothing changed' in out
    assert not os.path.lexists(str(roles(folder)) + '.new')
    assert (roles(folder) / store.DB_NAME).is_file() and not os.path.islink(roles(folder))


@SYMLINKS
def test_a_recreated_state_folder_keeps_both_and_says_how_to_merge(tmp_path, monkeypatch, capsys):
    with_state(tmp_path, capsys)
    folder = project(tmp_path)

    def hook(number, source, target):
        if number == 2:  # between the state's rename and the link's: a hook writes the old path
            (roles(folder) / 'events').mkdir(parents=True)

    renames(monkeypatch, hook)
    result, out = moved(tmp_path, monkeypatch, capsys)
    assert result == 1 and out.startswith('A hook made .claude/session-roles again while the state moved')
    assert '[Errno' in out  # the real error, in case it was not a hook
    assert (folder / TARGET / store.DB_NAME).is_file() and (roles(folder) / 'events').is_dir()
    assert not os.path.lexists(str(roles(folder)) + '.new')


@SYMLINKS
def test_a_leftover_temporary_link_is_replaced_and_anything_else_refused(tmp_path, monkeypatch, capsys):
    folder = project(tmp_path)
    records(tmp_path)
    temporary = Path(str(roles(folder)) + '.new')
    temporary.mkdir(parents=True)
    result, out = moved(tmp_path, monkeypatch, capsys)
    assert result == 2 and 'is not a link' in out
    temporary.rmdir()
    os.symlink('nowhere', temporary, target_is_directory=True)
    assert moved(tmp_path, monkeypatch, capsys)[0] == 0
    assert os.readlink(roles(folder)) == LINK and not os.path.lexists(temporary)


@SYMLINKS
def test_an_interrupted_move_is_finished(tmp_path, monkeypatch, capsys):
    records(tmp_path)
    folder = project(tmp_path)
    (folder / TARGET).mkdir(parents=True)
    sqlite3.connect(folder / TARGET / store.DB_NAME).close()
    result, out = moved(tmp_path, monkeypatch, capsys)
    assert result == 0 and out.startswith(f'Finished an interrupted move to {TARGET}:\n')
    assert os.readlink(roles(folder)) == LINK


@SYMLINKS
def test_a_first_setup_with_state_dir_links_then_writes_the_agreement(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    records(tmp_path)
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--state-dir', TARGET) == 0
    assert os.readlink(roles(repo)) == LINK and (repo / TARGET).is_dir()
    assert (repo / '.claude' / 'rules' / 'sessions.md').is_file()
    assert git(repo, 'status', '--porcelain').stdout == ''


@SYMLINKS
def test_already_linked_says_so_and_writes_nothing(tmp_path, monkeypatch, capsys):
    records(tmp_path)
    assert moved(tmp_path, monkeypatch, capsys)[0] == 0
    before = everything(project(tmp_path))
    result, out = moved(tmp_path, monkeypatch, capsys, './.sinter/session-roles/')
    assert result == 0 and out == f'.claude/session-roles links to {TARGET} already: nothing to do.\n'
    assert everything(project(tmp_path)) == before


@SYMLINKS
def test_linked_elsewhere_or_dangling_is_refused(tmp_path, capsys):
    records(tmp_path)
    folder = project(tmp_path)
    (folder / 'other').mkdir()
    os.symlink('../other', roles(folder), target_is_directory=True)
    assert 'links to ../other already' in refused(tmp_path, capsys)
    os.unlink(roles(folder))
    os.symlink('../missing', roles(folder), target_is_directory=True)
    assert refused(tmp_path, capsys).strip() == sessions.DANGLING.format(target='../missing')


@SYMLINKS
def test_the_move_excludes_the_link_and_the_folder_once(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    records(tmp_path)
    assert cli(tmp_path, 'setup', '--user', 'Robin') == 0
    capsys.readouterr()
    result, out = moved(tmp_path, monkeypatch, capsys)
    assert result == 0 and f'  kept out of git: /.claude/session-roles, /{TARGET}/' in out
    assert git(repo, 'status', '--porcelain').stdout == ''
    exclude = (repo / '.git' / 'info' / 'exclude').read_text(encoding='utf-8').splitlines()
    assert exclude.count('/.claude/session-roles') == 1 and exclude.count(f'/{TARGET}/') == 1


def test_no_coordinator_with_state_dir_on_a_first_setup_is_taken(tmp_path, monkeypatch, capsys):
    fresh_repo(tmp_path, monkeypatch)  # review 3b M4: the opt-out of j387's default works with --state-dir too
    records(tmp_path)
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--state-dir', TARGET, '--no-coordinator', '--dry-run') == 0
    out = capsys.readouterr().out
    assert out.startswith('Would set up ') and '## With a coordinator' not in out
