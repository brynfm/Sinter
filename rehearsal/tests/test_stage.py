"""stage.py: rehearsal stage layout, refusals, marker-gated removal (plan Task 10). Every root confined to tmp_path;
ACL and owner calls patched or faked; git (layout test only) runs with the stage's own config, never the real one."""
import json
import ntpath
import os
import stat
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

import acl
import stage

NOW = datetime(2026, 12, 7, 10, 15, 0)
STAMP = '20261207-101500'
SYSTEM_ROOT = r'C:\Windows'
SID = 'S-1-5-21-1111-2222-3333-1001'
WHOAMI = ntpath.join(SYSTEM_ROOT, 'System32', 'whoami.exe')
POWERSHELL = ntpath.join(SYSTEM_ROOT, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
ICACLS = ntpath.join(SYSTEM_ROOT, 'System32', 'icacls.exe')


class FakeRun:
    """Records argv; whoami and powershell answer canned text, every other command (git, icacls) exits `code`."""

    def __init__(self, owner=f'{SID.lower()}\r\n', owner_code=0, code=0):
        self.calls = []
        self.envs = []
        self.timeouts = []
        self.owner = owner
        self.owner_code = owner_code
        self.code = code

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        self.envs.append(kwargs.get('env'))
        self.timeouts.append(kwargs.get('timeout'))
        if argv[0] == WHOAMI:
            return subprocess.CompletedProcess(argv, 0, f'"example-pc\\someone","{SID}"\n', '')
        if argv[0] == POWERSHELL:
            return subprocess.CompletedProcess(argv, self.owner_code, self.owner, '')
        return subprocess.CompletedProcess(argv, self.code, '', 'failed' if self.code else '')


@pytest.fixture
def restricted(monkeypatch):
    """Patches the ACL seams: owner always the user; every restrict_to_user path recorded."""
    paths = []
    monkeypatch.setattr(stage, 'restrict_to_user', lambda path, run, env: paths.append(path))
    monkeypatch.setattr(stage, 'owner_is_user', lambda path, run, env: True)
    return paths


def make(parent, **kwargs):
    kwargs.setdefault('now', NOW)
    kwargs.setdefault('real_env', {})
    kwargs.setdefault('run', FakeRun())
    return stage.make_stage(parent, **kwargs)


def isolated_git_env(home):
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    return {**env, 'GIT_CONFIG_GLOBAL': str(home / '.gitconfig'), 'GIT_CONFIG_NOSYSTEM': '1'}


def git(args, home):
    result = subprocess.run(['git', *args], env=isolated_git_env(home), capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_make_stage_layout(tmp_path, restricted):
    parent = tmp_path / 'parent'
    made = make(parent, run=subprocess.run)
    root = parent / STAMP
    assert made.root == root
    assert made.guard == parent / f'{STAMP}.guard' and made.guard.is_dir()
    assert made.home == root / 'home dir' and made.home.is_dir()
    assert made.temp == root / 'temp' and made.temp.is_dir()
    assert made.project == made.home / 'dev' / 'some-project'
    assert made.remote == root / 'remote'
    assert made.drives == root / 'drives' and (made.drives / 'C' / 'dev').is_dir()
    assert len(made.nonce) == 32 and int(made.nonce, 16) >= 0
    assert (root / '.sinter-rehearsal').read_text(encoding='utf-8') == made.nonce
    config = str(made.home / '.gitconfig')
    for key, value in (('core.longpaths', 'true'), ('http.sslBackend', 'schannel'), ('core.autocrlf', 'true'),
                       ('credential.helper', '')):
        assert git(['config', '--file', config, '--get', key], made.home) == value
    assert git(['-C', str(made.project), 'rev-list', '--count', 'HEAD'], made.home) == '1'
    assert git(['-C', str(made.project), 'log', '-1', '--format=%an <%ae>'], made.home) == \
        'Sinter <sinter@example.invalid>'


def test_marker_name_matches_seam():
    from sinterlib import rehearsal_seam
    assert stage.MARKER == rehearsal_seam.MARKER and stage.HOME_NAME == rehearsal_seam.HOME_NAME
    assert stage.DRIVES_NAME == rehearsal_seam.DRIVES_NAME


def test_refuses_parent_with_space(tmp_path, restricted):
    parent = tmp_path / 'has space' / 'parent'
    with pytest.raises(stage.StageRefused, match='space'):
        make(parent)
    assert not (tmp_path / 'has space').exists()
    assert restricted == []


def test_refuses_parent_inside_git_repo(tmp_path, restricted):
    (tmp_path / 'repo' / '.git').mkdir(parents=True)
    parent = tmp_path / 'repo' / 'sub' / 'parent'
    with pytest.raises(stage.StageRefused, match='git'):
        make(parent)
    assert not (tmp_path / 'repo' / 'sub').exists()


@pytest.mark.parametrize('variable', ['USERPROFILE', 'HOME', 'TEMP', 'TMP'])
def test_refuses_parent_under_real_home_or_temp(tmp_path, restricted, variable):
    real = tmp_path / 'real'
    parent = real / 'deeper' / 'parent'
    with pytest.raises(stage.StageRefused, match=variable):
        make(parent, real_env={variable: str(real).upper() if sys.platform == 'win32' else str(real)})
    assert not real.exists()


def test_refuses_existing_stage(tmp_path, restricted):
    parent = tmp_path / 'parent'
    (parent / STAMP).mkdir(parents=True)
    with pytest.raises(stage.StageRefused, match='exists'):
        make(parent)
    assert sorted(path.name for path in parent.iterdir()) == [STAMP]


def test_refuses_parent_owned_by_another_account(tmp_path, monkeypatch, restricted):
    parent = tmp_path / 'parent'
    parent.mkdir()
    monkeypatch.setattr(stage, 'owner_is_user', lambda path, run, env: False)
    with pytest.raises(stage.StageRefused, match='owned'):
        make(parent)
    assert list(parent.iterdir()) == []


def test_make_stage_restricts_stage_and_guard(tmp_path, restricted):
    parent = tmp_path / 'parent'
    made = make(parent)
    assert restricted == [parent, made.root, made.guard]
    restricted.clear()
    second = make(parent, now=datetime(2026, 12, 7, 10, 16, 0))
    assert restricted == [second.root, second.guard]


def test_restrict_to_user_argv():
    assert stage.restrict_to_user is acl.restrict_to_user
    run = FakeRun()
    stage.restrict_to_user(Path('X:/parent'), run, {'SystemRoot': SYSTEM_ROOT}, platform='win32')
    assert run.calls == [[WHOAMI, '/user', '/fo', 'csv', '/nh'],
                         [ICACLS, str(Path('X:/parent')), '/inheritance:r', '/grant:r', f'*{SID}:(OI)(CI)F']]
    with pytest.raises(acl.AclError):
        stage.restrict_to_user(Path('X:/parent'), FakeRun(code=1), {'SystemRoot': SYSTEM_ROOT}, platform='win32')


def test_owner_is_user_win32_compares_owner_sid_with_whoami_sid():
    env = {'SystemRoot': SYSTEM_ROOT}
    run = FakeRun()
    path = Path("X:/it's \u2018odd\u201b")
    assert stage.owner_is_user(path, run, env, platform='win32') is True
    command = ('(Get-Acl -LiteralPath $env:SINTER_REHEARSAL_ACL_PATH)'
               '.GetOwner([Security.Principal.SecurityIdentifier]).Value')
    assert run.calls[0] == [POWERSHELL, '-NoProfile', '-Command', command]
    assert run.envs[0]['SINTER_REHEARSAL_ACL_PATH'] == str(path) and run.envs[0]['SystemRoot'] == SYSTEM_ROOT
    assert 'SINTER_REHEARSAL_ACL_PATH' not in env
    assert stage.owner_is_user(Path('X:/p'), FakeRun(owner='S-1-5-32-544'), env, platform='win32') is False
    assert stage.owner_is_user(Path('X:/p'), FakeRun(owner_code=1), env, platform='win32') is False
    assert stage.owner_is_user(Path('X:/p'), FakeRun(owner=''), env, platform='win32') is False


def test_owner_is_user_has_a_timeout_and_a_hang_refuses():
    """Ledger T10: the powershell owner read gets a timeout; it expiring -> False (refuse)."""
    env = {'SystemRoot': SYSTEM_ROOT}
    run = FakeRun()
    stage.owner_is_user(Path('X:/p'), run, env, platform='win32')
    assert run.timeouts and all(isinstance(value, (int, float)) and value > 0 for value in run.timeouts)

    def hung(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs.get('timeout') or 0)

    assert stage.owner_is_user(Path('X:/p'), hung, env, platform='win32') is False


def test_make_stage_refuses_python_before_3_12(tmp_path, monkeypatch, restricted):
    """Final fix 2 I4: rmtree before 3.12 walks into junctions: no stage made or removed there."""
    monkeypatch.setattr(stage, 'PYTHON_VERSION', (3, 11))
    parent = tmp_path / 'parent'
    with pytest.raises(stage.StageRefused, match='3.12'):
        make(parent)
    assert not parent.exists()


def test_remove_marked_refuses_python_before_3_12(tmp_path, monkeypatch, restricted):
    made = make(tmp_path / 'parent')
    monkeypatch.setattr(stage, 'PYTHON_VERSION', (3, 11))
    assert stage.remove_marked(made.root, made.nonce) is False
    assert made.root.is_dir()


def test_failed_make_stage_removes_its_guard_even_when_stage_removal_raises(tmp_path, monkeypatch, restricted):
    """Ledger T10: cleanup is try/finally: a raising remove_marked still lets the own guard folder go."""
    def failing_removal(root, nonce):
        raise OSError('removal failed')

    monkeypatch.setattr(stage, 'remove_marked', failing_removal)
    parent = tmp_path / 'parent'
    with pytest.raises(OSError):
        make(parent, run=FakeRun(code=1))
    assert not (parent / f'{STAMP}{stage.GUARD_SUFFIX}').exists()


@pytest.mark.skipif(not hasattr(os, 'getuid'), reason='POSIX owner check')
def test_owner_is_user_posix_uses_stat(tmp_path):
    assert stage.owner_is_user(tmp_path, FakeRun(), {}, platform='linux') is True


def test_fresh_parent_removed_when_its_restrict_fails(tmp_path, monkeypatch, restricted):
    parent = tmp_path / 'parent'

    def refuse_parent(path, run, env):
        if path == parent:
            raise acl.AclError('icacls exited 5')

    monkeypatch.setattr(stage, 'restrict_to_user', refuse_parent)
    with pytest.raises(acl.AclError):
        make(parent)
    assert not parent.exists()


def test_refuses_parent_that_is_a_file(tmp_path, restricted):
    parent = tmp_path / 'parent'
    parent.write_text('', encoding='utf-8')
    with pytest.raises(stage.StageRefused, match='not a folder'):
        make(parent)


def test_refuses_existing_guard_and_leaves_no_stage(tmp_path, restricted):
    parent = tmp_path / 'parent'
    (parent / f'{STAMP}.guard').mkdir(parents=True)
    with pytest.raises(stage.StageRefused, match='guard'):
        make(parent)
    assert sorted(path.name for path in parent.iterdir()) == [f'{STAMP}.guard']


def test_suffix_stage_removal_takes_its_own_guard(tmp_path, restricted):
    parent = tmp_path / 'parent'
    live = make(parent)
    solo = make(parent, suffix='-probe')
    assert solo.guard == parent / f'{STAMP}-probe.guard'
    assert stage.remove_stage(solo) is True
    assert not solo.root.exists() and not solo.guard.exists() and live.guard.is_dir()


@pytest.mark.skipif(sys.platform != 'win32', reason='junction made by mklink /J')
def test_remove_marked_refuses_a_junction_root(tmp_path):
    target = tmp_path / 'target'
    target.mkdir()
    (target / '.sinter-rehearsal').write_text('a' * 32, encoding='utf-8')
    (target / 'keep.txt').write_text('keep', encoding='utf-8')
    junction = tmp_path / 'stage-link'
    comspec = ntpath.join(os.environ.get('SystemRoot', SYSTEM_ROOT), 'System32', 'cmd.exe')
    made = subprocess.run([comspec, '/c', 'mklink', '/J', str(junction), str(target)], capture_output=True, text=True)
    assert made.returncode == 0, made.stderr
    assert stage.remove_marked(junction, 'a' * 32) is False
    assert (target / 'keep.txt').read_text(encoding='utf-8') == 'keep' and (target / '.sinter-rehearsal').exists()
    os.rmdir(junction)


def test_remove_needs_marker_nonce(tmp_path, restricted):
    made = make(tmp_path / 'parent')
    assert stage.remove_marked(made.root, 'f' * 32) is False
    assert stage.remove_marked(made.root, '') is False
    assert made.root.is_dir()
    decoy = stage.make_decoy(tmp_path / 'parent', NOW)
    assert decoy.nonce != made.nonce
    assert stage.remove_marked(decoy.root, made.nonce) is False and decoy.root.is_dir()
    read_only = made.project / 'locked.txt'
    read_only.write_text('x', encoding='utf-8')
    os.chmod(read_only, stat.S_IREAD)
    assert stage.remove_marked(made.root, made.nonce) is True
    assert not made.root.exists() and decoy.root.is_dir()
    assert stage.remove_marked(decoy.root, decoy.nonce) is True and not decoy.root.exists()


def test_probe_stage_removal_keeps_the_live_guard(tmp_path, restricted):
    parent = tmp_path / 'parent'
    live = make(parent)
    (live.guard / 'guard.log').write_text('{}\n', encoding='utf-8')
    probe = make(parent, suffix='-probe', guard=live.guard)
    assert probe.root == parent / f'{STAMP}-probe' and probe.guard == live.guard
    assert stage.remove_stage(probe) is True
    assert not probe.root.exists() and live.guard.is_dir() and live.root.is_dir()
    assert stage.remove_stage(live) is True
    assert not live.root.exists() and not live.guard.exists()


def test_settings_clean_finds_disable_all_hooks(tmp_path, restricted):
    made = make(tmp_path / 'parent')
    assert stage.settings_clean(made) == []
    flagged = [made.home / '.claude' / 'settings.json', made.project / '.claude' / 'settings.local.json']
    for path in flagged:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'disableAllHooks': True}), encoding='utf-8')
    (made.home / '.claude' / 'settings.local.json').write_text('{"model": "x"}', encoding='utf-8')
    assert sorted(stage.settings_clean(made)) == sorted(flagged)


def test_sinter_folders_skip_remote_and_temp(tmp_path, restricted):
    made = make(tmp_path / 'parent')
    clone = made.home / 'dev' / 'Sinter'
    depth_six = made.root.joinpath('d1', 'd2', 'd3', 'd4', 'd5', 'd6')
    for folder in (made.remote / 'copy', made.temp / 'copy', made.project / '.git' / 'copy', clone, depth_six,
                   depth_six / 'd7'):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'sinter.py').write_text('', encoding='utf-8')
    assert stage.sinter_folders(made) == sorted([clone, depth_six])
