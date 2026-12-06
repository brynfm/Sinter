"""Migrate's quiet check, CLI finders and account dirs (plan j285 T7; spec M1, M2b, account dirs). Processes come only
through fake Proc values: no test lists, starts or stops a real one. Old-side homes come from old_home; every other
name is neutral.

Step 0 (which `claude` spot hits on the build machine, Windows 11, 2026-12-06): the PATH lookup hits, at
`<home>\\.local\\bin\\claude.exe` (the native installer's place, found there with `where.exe claude`). No other spot was
checked; the per-OS lists in find_claude are doctor.py's (PATH, `~/.local/bin`, VS Code extension binaries) plus the
npm and package-manager places, and only the first two are seen on a real machine so far.
"""
import json
import os
import subprocess
from pathlib import Path

import pytest

from old_home import build_old_home
from sinterlib import migrate_quiet
from sinterlib.migrate_quiet import (
    Proc, _cwd_of, _cwds_lsof, _read_posix, account_dirs, claude_dirs, find_claude, find_editors, open_pi_runs, own_tree, quiet_blockers)

STATE = Path('/oldp/state')
LLAMA = Path('/oldp/local/llama')


def proc(pid, name, command='', parent=1, cwd=None):
    return Proc(pid=pid, parent=parent, name=name, command=command or name, cwd=cwd)


def blockers(procs, own=frozenset(), folders=(STATE, LLAMA), pi_runs=(), scope=None):
    return quiet_blockers(procs, set(own), list(folders), list(pi_runs), scope)


def test_blocks_claude_vscode_antigravity_pi(tmp_path):
    runs = tmp_path / 'local' / 'pi' / 'runs'
    runs.mkdir(parents=True)
    (runs / 'j1-1.json').write_text(json.dumps({'state': 'running'}))
    (runs / 'j1-2.json').write_text(json.dumps({'state': 'done'}))
    (runs / 'j1-3.json').write_text('{ torn')
    open_runs = open_pi_runs(tmp_path / 'local')
    assert sorted(open_runs) == ['j1-1', 'j1-3']
    procs = [proc(10, 'claude.exe'), proc(11, 'Code.exe'), proc(12, 'Antigravity.exe'), proc(13, 'agy'),
             proc(14, 'python.exe', 'python other.py'), proc(15, 'code-server'), proc(16, 'claude-helper')]
    found = blockers(procs, pi_runs=open_runs)
    for needle in ('pid 10', 'pid 11', 'pid 12', 'pid 13', 'j1-1', 'j1-3'):
        assert any(needle in line for line in found), needle
    assert not any(needle in line for line in found for needle in ('pid 14', 'pid 15', 'pid 16', 'j1-2'))
    assert blockers([proc(14, 'python.exe')]) == []


def test_open_pi_runs_without_a_folder(tmp_path):
    assert open_pi_runs(tmp_path / 'absent') == []


def test_blocks_command_naming_state_folder():
    procs = [proc(20, 'python', f'python "{STATE.as_posix()}/hook.py"'),
             proc(21, 'node', f'node {str(LLAMA).replace(chr(47), chr(92))}\\server', cwd=None),
             proc(22, 'bash', 'bash', cwd=str(STATE / 'work')),
             proc(23, 'python', f'python {STATE.as_posix()}-other/x.py'),
             proc(24, 'python', 'python /elsewhere/x.py', cwd='/elsewhere')]
    found = blockers(procs)
    for pid in (20, 21, 22):
        assert any(f'pid {pid}' in line for line in found), pid
    assert not any(f'pid {pid}' in line for line in found for pid in (23, 24))


def test_own_tree_exempt():
    procs = [proc(1, 'init', parent=0), proc(2, 'claude.exe', parent=1), proc(3, 'python', parent=2),
             proc(4, 'claude.exe', parent=3), proc(5, 'claude.exe', parent=1), proc(6, 'python', parent=3)]
    own = own_tree(procs, 3)
    assert own == {1, 2, 3, 4, 6}
    found = blockers(procs, own=own)
    assert len(found) == 1 and 'pid 5' in found[0]
    cycle = [proc(1, 'a', parent=2), proc(2, 'b', parent=1)]
    assert own_tree(cycle, 1) == {1, 2}


def test_unreadable_list_blocks():
    found = quiet_blockers(None, set(), [STATE], [])
    assert len(found) == 1 and 'cannot' in found[0].lower()


def test_unreadable_list_through_the_seam(monkeypatch):
    monkeypatch.setattr(migrate_quiet, 'LIST_PROCESSES', lambda: None)
    assert len(quiet_blockers(migrate_quiet.LIST_PROCESSES(), set(), [STATE], [])) == 1


def test_scope_counts_only_processes_naming_dir(tmp_path):
    scope = tmp_path / 'rehearsal'
    elsewhere = proc(30, 'claude.exe', 'claude.exe --resume')
    inside = proc(31, 'claude.exe', f'claude.exe --cwd {scope.as_posix()}')
    in_cwd = proc(32, 'Code.exe', 'Code.exe', cwd=str(scope / 'proj'))
    procs = [elsewhere, inside, in_cwd]
    unscoped = blockers(procs)
    assert all(any(f'pid {pid}' in line for line in unscoped) for pid in (30, 31, 32))
    scoped = blockers(procs, scope=scope)
    assert not any('pid 30' in line for line in scoped)
    assert any('pid 31' in line for line in scoped) and any('pid 32' in line for line in scoped)
    assert len(quiet_blockers(None, set(), [], [], scope)) == 1
    assert len(quiet_blockers(None, set(), [], [])) == 1


def test_scope_is_not_read_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv('OLDP_SCOPE', str(tmp_path))
    found = blockers([proc(40, 'claude.exe')])
    assert any('pid 40' in line for line in found)


def test_find_claude_path_then_spots(tmp_path):
    home = tmp_path / 'home'
    env = {'USERPROFILE': str(home), 'HOME': str(home), 'LOCALAPPDATA': str(tmp_path / 'local'),
           'APPDATA': str(tmp_path / 'roaming')}
    on_path = tmp_path / 'bin' / 'claude'
    assert find_claude(env, which=lambda name: str(on_path), windows=False) == on_path
    assert find_claude(env, which=lambda name: None, windows=False) is None
    spot = home / '.local' / 'bin' / 'claude'
    spot.parent.mkdir(parents=True)
    spot.write_text('')
    assert find_claude(env, which=lambda name: None, windows=False) == spot
    assert find_claude(env, which=lambda name: str(on_path), windows=False) == on_path
    old = home / '.vscode' / 'extensions' / 'anthropic.claude-code-2.0.9-win32-x64' / 'resources' / 'native-binary'
    new = home / '.vscode' / 'extensions' / 'anthropic.claude-code-2.0.30-win32-x64' / 'resources' / 'native-binary'
    spot.unlink()
    for folder in (old, new):
        folder.mkdir(parents=True)
        (folder / 'claude.exe').write_text('')
    assert find_claude(env, which=lambda name: None, windows=True) == new / 'claude.exe'


def test_find_editors(tmp_path):
    local = tmp_path / 'local'
    code = local / 'Programs' / 'Microsoft VS Code' / 'bin' / 'code.cmd'
    code.parent.mkdir(parents=True)
    code.write_text('')
    env = {'LOCALAPPDATA': str(local), 'ProgramFiles': str(tmp_path / 'pf')}
    assert find_editors(env, which=lambda name: None, windows=True) == [('vscode', code)]
    agy = tmp_path / 'bin' / 'agy'
    assert find_editors(env, which=lambda name: str(agy) if name == 'agy' else None, windows=True) == [
        ('vscode', code), ('antigravity', agy)]
    assert find_editors({}, which=lambda name: None, windows=False) == []


def test_account_dir_counted_only_with_old_things(tmp_path):
    built = build_old_home(tmp_path / 'machine', accounts=('work', 'two'))
    built.assert_old()
    bare = built.home / '.claude-bare'
    bare.mkdir()
    (built.home / '.claude-Bad_Name').mkdir()
    (built.home / '.claude-file').write_text('not a folder')
    (built.home / '.claude').joinpath('keep.txt').write_text('')
    assert sorted(account_dirs(built.env)) == sorted(built.account_dirs)
    assert claude_dirs(built.env) == [built.claude, *sorted(built.account_dirs)]
    single = build_old_home(tmp_path / 'alone')
    assert account_dirs(single.env) == []
    assert claude_dirs(single.env) == [single.claude]


def test_account_dir_equal_to_config_dir_listed_once(tmp_path):
    built = build_old_home(tmp_path / 'machine', accounts=('work',))
    env = {**built.env, 'CLAUDE_CONFIG_DIR': str(built.account_dirs[0])}
    assert claude_dirs(env) == [built.account_dirs[0]]


def test_list_processes_real_reader_is_a_seam():
    assert migrate_quiet.LIST_PROCESSES is migrate_quiet.read_processes


@pytest.mark.parametrize('name, command', [
    ('Code - Insiders.exe', 'Code - Insiders.exe'),
    ('Code - Insiders Helper (Renderer)', '/Applications/Code - Insiders.app/x'),
    ('Code Helper (Renderer)', '/Applications/Code.app/x'),
    ('Antigravity Helper (GPU)', '/Applications/Antigravity.app/x'),
    ('code-insiders', 'code-insiders --wait'),
    ('code.cmd', 'code.cmd'),
    ('Antigravity.exe', 'Antigravity.exe'),
])
def test_editor_names_with_spaces_helpers_and_insiders_block(name, command):
    assert any('pid 50' in line for line in blockers([proc(50, name, command)]))


@pytest.mark.parametrize('name, command', [
    ('node.exe', 'node C:/n/node_modules/@anthropic-ai/claude-code/cli.js --resume'),
    ('node', 'node /h/.vscode/extensions/anthropic.claude-code-2.0.30-linux-x64/resources/x.js'),
    ('2.0.5', '/home/u/.local/bin/claude --resume'),
    ('2.0.5', '"C:/Program Files/Claude/claude.exe" --flag'),
])
def test_claude_code_found_by_first_token_and_package_marker(name, command):
    assert any('pid 51' in line for line in blockers([proc(51, name, command)]))


def test_claude_code_node_run_in_own_tree_is_exempt():
    procs = [proc(1, 'python', parent=0), proc(2, 'node', 'node @anthropic-ai/claude-code/cli.js', parent=1)]
    assert blockers(procs, own=own_tree(procs, 1)) == []


def test_look_alike_names_do_not_block():
    procs = [proc(52, 'python', 'python code_review.py'), proc(53, 'bash', 'bash -c echo claudette'),
             proc(54, 'code-server', 'code-server --port 1'), proc(55, 'Electron', 'Electron')]
    assert blockers(procs) == []


def test_empty_process_list_is_unreadable():
    found = quiet_blockers([], set(), [STATE], [])
    assert len(found) == 1 and 'cannot' in found[0].lower()


def test_scope_must_be_absolute_and_not_a_root(tmp_path):
    for bad in (Path(''), Path('relative/dir'), Path(Path.cwd().anchor)):
        with pytest.raises(ValueError):
            blockers([proc(60, 'claude.exe')], scope=bad)
    with pytest.raises(ValueError):
        quiet_blockers(None, set(), [], [], Path('relative'))
    assert blockers([proc(60, 'claude.exe')], scope=tmp_path) == []


def test_pi_blocker_names_how_to_clear_a_run():
    found = quiet_blockers([proc(1, 'python')], set(), [], ['j9-1'])
    assert len(found) == 1 and 'j9-1' in found[0] and 'pi status' in found[0] and 'pi stop j9-1' in found[0]


def test_folder_named_by_its_resolved_spelling(tmp_path):
    (tmp_path / 'real').mkdir()
    spelled = tmp_path / 'real' / '..' / 'real'
    found = blockers([proc(70, 'python', f'python "{(tmp_path / "real").as_posix()}/x.py"')], folders=[spelled])
    assert any('pid 70' in line for line in found)


@pytest.mark.skipif(os.name != 'nt', reason='the /c/ spelling is a Windows shell form')
def test_folder_named_in_the_msys_spelling(tmp_path):
    posix = tmp_path.as_posix()
    msys = '/' + posix[0].lower() + posix[2:]
    found = blockers([proc(71, 'bash', f'bash {msys}/x.sh')], folders=[tmp_path])
    assert any('pid 71' in line for line in found)


def test_find_claude_old_local_install_spot(tmp_path):
    home = tmp_path / 'home'
    spot = home / '.claude' / 'local' / 'claude'
    spot.parent.mkdir(parents=True)
    spot.write_text('')
    assert find_claude({'HOME': str(home)}, which=lambda name: None, windows=False) == spot


def test_find_editors_reads_env_case_insensitively_on_windows(tmp_path):
    code = tmp_path / 'pf' / 'Microsoft VS Code' / 'bin' / 'code.cmd'
    code.parent.mkdir(parents=True)
    code.write_text('')
    env = {'LOCALAPPDATA': str(tmp_path / 'local'), 'PROGRAMFILES': str(tmp_path / 'pf')}
    assert find_editors(env, which=lambda name: None, windows=True) == [('vscode', code)]


class _Done:
    def __init__(self, stdout, returncode=0):
        self.stdout, self.returncode = stdout, returncode


def test_read_posix_joins_both_ps_calls_and_reads_cwds(monkeypatch):
    heads = ['  1     0 init', ' 20     1 Code Helper (Renderer)', ' 21    20 /usr/bin/bash', 'junk', ' x y z']
    commands = ['  1 /sbin/init', ' 20 /Applications/Code.app/Contents/Frameworks/Code Helper (Renderer) --type=r',
                ' 21 bash -c "echo hi"']
    monkeypatch.setattr(migrate_quiet, '_ps', lambda columns: heads if columns == 'pid=,ppid=,comm=' else commands)
    monkeypatch.setattr(migrate_quiet.os, 'readlink', lambda path: (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr(migrate_quiet, '_cwds_lsof', lambda: {20: '/mac/cwd'})
    found = {each.pid: each for each in _read_posix(macos=True)}
    assert sorted(found) == [1, 20, 21]
    assert found[20].name == 'Code Helper (Renderer)' and found[20].parent == 1
    assert found[20].cwd == '/mac/cwd' and found[21].cwd is None
    assert found[21].name == 'bash' and found[21].command == 'bash -c "echo hi"'
    monkeypatch.setattr(migrate_quiet, '_ps', lambda columns: None)
    assert _read_posix(macos=False) is None


def test_cwd_of_prefers_proc_then_lsof(monkeypatch):
    monkeypatch.setattr(migrate_quiet.os, 'readlink', lambda path: '/proc/says' if path == '/proc/5/cwd' else (
        _ for _ in ()).throw(OSError()))
    assert _cwd_of(5, {5: '/lsof'}) == '/proc/says'
    assert _cwd_of(6, {6: '/lsof'}) == '/lsof'
    assert _cwd_of(7, {}) is None


def test_cwds_lsof_parses_p_and_n_lines(monkeypatch):
    seen = {}

    def fake_run(argv, **kwargs):
        seen['argv'] = argv
        return _Done('p10\nn/one\np11\nn/two with space\nfjunk\n')

    monkeypatch.setattr(migrate_quiet.subprocess, 'run', fake_run)
    assert _cwds_lsof() == {10: '/one', 11: '/two with space'}
    assert seen['argv'][0] == 'lsof'
