"""Clone-location rule (spec Location codes): codes, levels, default folder. Text by explicit platform; the
filesystem only through tmp_path."""
import os
import sys
import types
from pathlib import Path

import pytest

from helpers import confined_exists
from sinterlib import location
from sinterlib.location import (DEFAULT_FOLDER, LEVELS, POSIX_TEMP_ROOTS, REFUSE, WARN, codes, default_folder,
                                default_temp_roots, mount_type_of, report)


def probes(platform, network=lambda path: False, temp_roots=(), exists=lambda text: False, realpath=lambda text: text):
    """Fakes for every filesystem touch: a test reaches the real disk only through `confined_exists(tmp_path)`."""
    return types.SimpleNamespace(platform=platform, network=network, temp_roots=temp_roots, exists=exists,
                                 realpath=realpath)


def recorder(answer=lambda text: False):
    calls = []

    def exists(text):
        calls.append(text)
        return answer(text)
    exists.calls = calls
    return exists


def real_reached(*args):
    raise AssertionError(f'real filesystem reached: {args}')


def on_disk(tmp_path):
    """Host platform, the real disk below tmp_path only: no real parent's `.git` counts."""
    return probes(sys.platform, exists=confined_exists(tmp_path))


WIN = dict(home=r'C:\Users\a', claude_dir=r'C:\Users\a\.claude')
MAC = dict(home='/Users/a', claude_dir='/Users/a/.claude')
LIN = dict(home='/home/a', claude_dir='/home/a/.claude')


def test_default_folder_is_home_sinter(tmp_path):
    assert DEFAULT_FOLDER == 'sinter'
    assert default_folder(tmp_path) == tmp_path / 'sinter'


def test_levels_refuse_inside_repo_and_config_warn_the_rest():
    assert REFUSE == ('inside_repo', 'config')
    assert WARN == ('temporary', 'cleaned', 'synced', 'network')
    assert LEVELS == {**{code: 'refuse' for code in REFUSE}, **{code: 'warn' for code in WARN}}


def test_clean_default_has_no_codes(tmp_path):
    home = tmp_path / 'home'
    assert codes(default_folder(home), {}, home, home / '.claude', on_disk(tmp_path)) == []


@pytest.mark.parametrize('kind', ['dir', 'file'])
def test_inside_repo_when_a_parent_holds_git(tmp_path, kind):
    project = tmp_path / 'proj'
    (project / 'deep').mkdir(parents=True)
    if kind == 'dir':
        (project / '.git').mkdir()
    else:
        (project / '.git').write_text('gitdir: elsewhere')
    result = codes(project / 'deep' / 'sinter', {}, tmp_path / 'h', tmp_path / 'h' / '.claude', on_disk(tmp_path))
    assert result == ['inside_repo']


def test_own_git_folder_is_not_inside_repo(tmp_path):
    clone = tmp_path / 'sinter'
    (clone / '.git').mkdir(parents=True)
    assert codes(clone, {}, tmp_path / 'h', tmp_path / 'h' / '.claude', on_disk(tmp_path)) == []


def test_clone_directly_in_non_repo_projects_folder_is_clean(tmp_path):
    root = tmp_path / 'dev'
    (root / 'other' / '.git').mkdir(parents=True)
    assert codes(root / 'sinter', {}, tmp_path / 'h', tmp_path / 'h' / '.claude', on_disk(tmp_path)) == []


def test_clone_inside_repo_under_projects_folder_is_inside_repo(tmp_path):
    root = tmp_path / 'dev'
    (root / 'proj' / '.git').mkdir(parents=True)
    result = codes(root / 'proj' / 'sinter', {}, tmp_path / 'h', tmp_path / 'h' / '.claude', on_disk(tmp_path))
    assert result == ['inside_repo']


def test_config_under_claude_dir_and_gemini():
    assert codes(r'C:\Users\a\.claude\sinter', {}, probes=probes('win32'), **WIN) == ['config']
    assert codes('/home/a/.gemini/x/sinter', {}, probes=probes('linux'), **LIN) == ['config']
    assert codes('/home/a/.claudex/sinter', {}, probes=probes('linux'), **LIN) == []


def test_temporary_from_env_and_posix_roots():
    roots = probes('darwin', temp_roots=POSIX_TEMP_ROOTS)
    assert codes('/private/var/folders/x/sinter', {}, probes=roots, **MAC) == ['temporary']
    assert codes('/tmp/sinter', {}, probes=probes('linux', temp_roots=POSIX_TEMP_ROOTS), **LIN) == ['temporary']
    assert codes(r'C:\Users\a\AppData\Local\Temp\sinter', {'TEMP': r'C:\Users\a\AppData\Local\Temp'},
                 probes=probes('win32'), **WIN) == ['temporary']
    assert codes('/scratch/sinter', {'TMPDIR': '/scratch'}, probes=probes('linux'), **LIN) == ['temporary']


def test_default_temp_roots_when_probes_say_none():
    assert codes('/tmp/sinter', {}, probes=probes('linux', temp_roots=None), **LIN) == ['temporary']
    assert default_temp_roots('linux') == POSIX_TEMP_ROOTS


def test_win32_has_no_posix_temp_roots():
    assert default_temp_roots('win32') == ()
    assert codes(r'C:\tmp\sinter', {}, probes=probes('win32', temp_roots=None), **WIN) == []


def test_cleaned_downloads_and_desktop():
    assert codes('/home/a/Downloads/sinter', {}, probes=probes('linux'), **LIN) == ['cleaned']
    assert codes(r'C:\Users\a\Desktop\sinter', {}, probes=probes('win32'), **WIN) == ['cleaned']


def test_synced_onedrive_env_and_named_parts():
    env = {'OneDrive': r'C:\Users\a\OneDrive'}
    assert codes(r'C:\Users\a\OneDrive\Dev\sinter', env, probes=probes('win32'), **WIN) == ['synced']
    assert codes(r'C:\Users\a\onedrive\sinter', env, probes=probes('win32'), **WIN) == ['synced']
    assert codes('/home/a/dropbox/sinter', {}, probes=probes('linux'), **LIN) == ['synced']
    assert codes('/home/a/Google Drive/sinter', {}, probes=probes('linux'), **LIN) == ['synced']
    assert codes('/home/a/iCloudDrive/sinter', {}, probes=probes('linux'), **LIN) == ['synced']
    assert codes('/home/a/Documents/sinter', {}, probes=probes('linux'), **LIN) == []


def test_synced_macos_rows():
    mac = probes('darwin')
    assert codes('/Users/a/Desktop/sinter', {}, probes=mac, **MAC) == ['cleaned', 'synced']
    assert codes('/Users/a/Documents/sinter', {}, probes=mac, **MAC) == ['synced']
    assert codes('/Users/a/Library/CloudStorage/x/sinter', {}, probes=mac, **MAC) == ['synced']
    assert codes('/Users/a/Library/Mobile Documents/x/sinter', {}, probes=mac, **MAC) == ['synced']
    assert codes('/Users/a/documents/sinter', {}, probes=mac, **MAC) == ['synced']


def test_network_unc_and_wsl_bridge_on_windows():
    win = probes('win32')
    for path in (r'\\server\share\sinter', r'\\wsl$\Ubuntu\home\a\sinter', r'\\wsl.localhost\Ubuntu\a\sinter'):
        assert codes(path, {}, probes=win, **WIN) == ['network'], path


def test_repo_probe_goes_through_the_injected_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(os.path, 'lexists', real_reached)
    seen = recorder()
    target = tmp_path / 'proj' / 'sinter'
    assert codes(target, {}, tmp_path / 'h', tmp_path / 'h' / '.claude', probes(sys.platform, exists=seen)) == []
    assert seen.calls == [str(parent / '.git') for parent in target.parents]


def test_repo_probe_never_runs_for_unc_or_a_foreign_platform(monkeypatch):
    monkeypatch.setattr(os.path, 'lexists', real_reached)
    seen = recorder(answer=lambda text: True)
    assert codes(r'\\server\share\sinter', {}, probes=probes('win32', exists=seen), **WIN) == ['network']
    foreign, rows = ('linux', LIN) if sys.platform == 'win32' else ('win32', WIN)
    folder = rows['home'] + ('/sinter' if foreign == 'linux' else r'\sinter')
    assert codes(folder, {}, probes=probes(foreign, exists=seen), **rows) == []
    assert seen.calls == []


def test_network_probe_true_raises_none_does_not():
    assert codes('/home/a/sinter', {}, probes=probes('linux', network=lambda path: True), **LIN) == ['network']
    assert codes('/home/a/sinter', {}, probes=probes('linux', network=lambda path: None), **LIN) == []
    assert codes('/home/a/sinter', {}, probes=probes('linux', network=lambda path: False), **LIN) == []


def test_wsl_mnt_is_network():
    assert codes('/mnt/c/sinter', {'WSL_DISTRO_NAME': 'Ubuntu'}, probes=probes('linux'), **LIN) == ['network']
    assert codes('/mnt/c/sinter', {}, probes=probes('linux'), **LIN) == []


def test_mount_type_of_longest_prefix():
    mounts = [('/', 'ext4'), ('/mnt/share', 'cifs')]
    assert mount_type_of('/mnt/share/x/sinter', mounts) == 'cifs'
    assert mount_type_of('/mnt/sharex/sinter', mounts) == 'ext4'
    assert mount_type_of('/home/a', mounts) == 'ext4'
    assert mount_type_of('/home/a', [('/mnt', 'nfs')]) is None


def test_network_mount_reads_proc_mounts(monkeypatch):
    text = '/dev/sda1 / ext4 rw 0 0\nhost:/x /mnt/my\\040share nfs4 rw 0 0\n'
    monkeypatch.setattr(location, '_read_text', lambda path: text)
    assert location.network_mount(Path('/mnt/my share/sinter'), 'linux') is True
    assert location.network_mount(Path('/home/a/sinter'), 'linux') is False


def test_network_mount_reads_mount_output_on_macos(monkeypatch):
    out = '//u@h/share on /Volumes/share (smbfs, nodev)\n/dev/disk1s1 on / (apfs, local)\n'
    monkeypatch.setattr(location, 'run_bounded', lambda *args, **kwargs: location.Ran(0, out, ''))
    assert location.network_mount(Path('/Volumes/share/sinter'), 'darwin') is True
    assert location.network_mount(Path('/Users/a/sinter'), 'darwin') is False
    monkeypatch.setattr(location, 'run_bounded', lambda *args, **kwargs: None)
    assert location.network_mount(Path('/Users/a/sinter'), 'darwin') is None


def test_report_pairs_code_and_level():
    result = report('/home/a/Downloads/c/sinter', {}, home='/home/a', claude_dir='/home/a/Downloads/c',
                    probes=probes('linux'))
    assert result == [{'code': 'config', 'level': 'refuse'}, {'code': 'cleaned', 'level': 'warn'}]
