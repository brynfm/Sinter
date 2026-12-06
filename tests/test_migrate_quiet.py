"""Migrate's quiet check, CLI finders and account dirs (plan j285 T7; spec M1, M2b, account dirs). Processes come only
through fake Proc values: no test lists, starts or stops a real one. Old-side homes come from old_home; every other
name is neutral.

Step 0 (which `claude` spot hits on the build machine, Windows 11, 2026-12-06): the PATH lookup hits, at
`<home>\\.local\\bin\\claude.exe` (the native installer's place, found there with `where.exe claude`). No other spot was
checked; the per-OS lists in find_claude are doctor.py's (PATH, `~/.local/bin`, VS Code extension binaries) plus the
npm and package-manager places, and only the first two are seen on a real machine so far.
"""
import json
from pathlib import Path

import pytest

from old_home import build_old_home
from cidelib import migrate_quiet
from cidelib.migrate_quiet import (
    Proc, account_dirs, claude_dirs, find_claude, find_editors, open_pi_runs, own_tree, quiet_blockers)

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
