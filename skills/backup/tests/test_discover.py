"""backup.py discover (spec docs/2026-10-21-backup-role-design.md D3): each OS's finder on fake trees, the git state,
and the report. Found, none and unreadable are three answers: unreadable is never printed as none."""
from pathlib import Path

import backup
from backup import Ask, Candidate, Unreadable


def candidates(found):
    return {(item.kind, Path(item.path)): item.evidence for item in found if isinstance(item, Candidate)}


# ---- Windows ---------------------------------------------------------------------------------------------------------

def test_windows_cloud_folders_and_drives(tmp_path):
    home = tmp_path / 'home'
    (home / 'iCloudDrive').mkdir(parents=True)
    (home / 'My Drive').mkdir()  # Google Drive for desktop, mirror mode
    stream = tmp_path / 'G'
    (stream / 'My Drive').mkdir(parents=True)  # Google Drive for desktop, streaming: its own drive letter
    usb, second, share = tmp_path / 'E', tmp_path / 'D', tmp_path / 'Z'
    for folder in (usb, second, share):
        folder.mkdir()
    one = tmp_path / 'OneDrive'
    one.mkdir()
    env = {'OneDrive': str(one), 'OneDriveConsumer': str(one)}
    drives = [(stream, backup.DRIVE_FIXED), (usb, backup.DRIVE_REMOVABLE), (second, backup.DRIVE_FIXED),
              (share, backup.DRIVE_REMOTE)]
    found = candidates(backup.windows_resources(env, home, drives, skip=()))
    assert 'Google Drive' in found[('cloud', stream / 'My Drive')]
    assert 'Google Drive' in found[('cloud', home / 'My Drive')]
    assert 'iCloud' in found[('cloud', home / 'iCloudDrive')]
    assert [key for key in found if key[1] == one] == [('cloud', one)]  # OneDrive once, under either variable
    assert 'same machine: unknown' in found[('removable', usb)]
    assert 'same machine: unknown' in found[('drive', second)]  # a USB disk can read as fixed
    assert 'same machine: unknown' in found[('share', share)]
    assert ('drive', stream) not in found  # the Google Drive letter is the cloud folder, not a disk


def test_windows_skips_the_system_and_project_drives_and_a_drive_with_no_media(tmp_path):
    system, empty = tmp_path / 'C', tmp_path / 'F'
    system.mkdir()
    found = backup.windows_resources({}, tmp_path / 'home', [(system, backup.DRIVE_FIXED),
                                                              (empty, backup.DRIVE_REMOVABLE)], skip=(system,))
    assert candidates(found) == {}


def test_windows_drive_list_unreadable_is_said(tmp_path):
    found = backup.windows_resources({}, tmp_path, None, skip=())
    assert any(isinstance(item, Unreadable) and item.what == 'drive letters' for item in found)


def test_windows_dropbox_elsewhere_and_unmapped_shares_are_asked(tmp_path):
    local = tmp_path / 'local'
    (local / 'Dropbox').mkdir(parents=True)  # the client is installed; its folder is not at ~/Dropbox
    asks = [item.text for item in backup.windows_resources({'LOCALAPPDATA': str(local)}, tmp_path / 'home', [],
                                                            skip=()) if isinstance(item, Ask)]
    assert any('Dropbox' in text for text in asks)
    assert any('\\\\server\\share' in text for text in asks)
    (tmp_path / 'home' / 'Dropbox').mkdir(parents=True)
    found = backup.windows_resources({'LOCALAPPDATA': str(local)}, tmp_path / 'home', [], skip=())
    assert ('cloud', tmp_path / 'home' / 'Dropbox') in candidates(found)
    assert not any(isinstance(item, Ask) and 'Dropbox' in item.text for item in found)


# ---- macOS -----------------------------------------------------------------------------------------------------------

TMUTIL = """====================================================
Name          : TM Disk
Kind          : Local
Mount Point   : /Volumes/TM Disk
ID            : 1A2B
"""


def test_macos_cloud_storage_icloud_volumes_and_time_machine(tmp_path):
    home, volumes = tmp_path / 'home', tmp_path / 'Volumes'
    (home / 'Library' / 'CloudStorage' / 'GoogleDrive-someone@example.com').mkdir(parents=True)
    (home / 'Library' / 'Mobile Documents' / 'com~apple~CloudDocs').mkdir(parents=True)
    (volumes / 'Macintosh HD').mkdir(parents=True)
    (volumes / 'Backup Disk').mkdir()
    boot = str(volumes / 'Macintosh HD')
    found = backup.macos_resources(home, volumes, TMUTIL, realpath=lambda p: '/' if str(p) == boot else str(p))
    listed = candidates(found)
    # The folder name carries the account: evidence of whose it is, printed as is.
    assert 'GoogleDrive-someone@example.com' in listed[('cloud', home / 'Library' / 'CloudStorage' /
                                                          'GoogleDrive-someone@example.com')]
    assert 'iCloud' in listed[('cloud', home / 'Library' / 'Mobile Documents' / 'com~apple~CloudDocs')]
    assert 'same machine: unknown' in listed[('drive', volumes / 'Backup Disk')]
    assert ('drive', volumes / 'Macintosh HD') not in listed  # the boot volume's alias
    assert 'Time Machine' in listed[('machine backup', Path('/Volumes/TM Disk'))]


def test_macos_time_machine_refused_is_unreadable_and_none_set_is_none(tmp_path):
    refused = backup.macos_resources(tmp_path, tmp_path / 'Volumes', None)
    assert any(isinstance(item, Unreadable) and item.what == 'Time Machine' for item in refused)
    unset = backup.macos_resources(tmp_path, tmp_path / 'Volumes', 'No destinations configured.\n')
    assert not any(isinstance(item, (Unreadable, Candidate)) for item in unset)


# ---- Linux -----------------------------------------------------------------------------------------------------------

MOUNTS = """/dev/sda1 / ext4 rw 0 0
server:/export /mnt/nas nfs4 rw 0 0
//files/team /mnt/team\\040share cifs rw 0 0
C:\\134 /mnt/c 9p rw 0 0
/dev/sdb1 /media/usb vfat rw 0 0
/dev/nvme0n1p2 /data ext4 rw 0 0
"""


def test_linux_network_host_disk_and_removable_mounts():
    found = candidates(backup.linux_resources(MOUNTS, {'sda': False, 'sdb': True, 'nvme0n1': False}, None))
    assert 'nfs4' in found[('share', Path('/mnt/nas'))]
    assert ('share', Path('/mnt/team share')) in found  # \040 in /proc/mounts is a space
    assert 'same machine' in found[('host disk', Path('/mnt/c'))] and 'unknown' not in found[('host disk',
                                                                                                Path('/mnt/c'))]
    assert 'same machine: unknown' in found[('removable', Path('/media/usb'))]
    assert ('drive', Path('/data')) not in found and ('drive', Path('/')) not in found


def test_linux_mounts_unreadable_is_said_and_asked():
    found = backup.linux_resources(None, {}, None)
    assert any(isinstance(item, Unreadable) and item.what == '/proc/mounts' for item in found)
    assert any(isinstance(item, Ask) and 'mounted' in item.text for item in found)


def test_linux_rclone_remotes_from_its_listing():
    found = candidates(backup.linux_resources('', {}, 'gdrive:\nbackblaze:\n'))
    assert ('cloud', Path('gdrive:')) in found and ('cloud', Path('backblaze:')) in found
    failed = backup.linux_resources('', {}, None, rclone_failed=True)
    assert any(isinstance(item, Unreadable) and item.what == 'rclone' for item in failed)


def test_a_project_inside_a_sync_folder_is_asked_about(tmp_path):
    drive = tmp_path / 'home' / 'My Drive'
    found = [Candidate('cloud', str(drive), 'Google Drive for desktop (mirrored); whose: ask')]
    asks = backup.sync_asks(drive / 'work' / 'project', found, tmp_path / 'home', 'Windows')
    assert len(asks) == 1 and str(drive) in asks[0].text and 'corrupted' in asks[0].text
    assert backup.sync_asks(tmp_path / 'dev' / 'project', found, tmp_path / 'home', 'Windows') == []
    documents = backup.sync_asks(tmp_path / 'home' / 'Documents' / 'p', [], tmp_path / 'home', 'Darwin')
    assert len(documents) == 1 and 'Desktop & Documents' in documents[0].text


# ---- git -------------------------------------------------------------------------------------------------------------

def fake_git(outputs):
    """run(args) -> (code, stdout): the output for the first key that is a word of the git command."""
    def run(args):
        for key, answer in outputs.items():
            if key in args:
                return answer
        return 0, ''
    return run


BRANCHES = 'main\torigin/main\t[ahead 3]\nwork\t\t\nold\torigin/old\t[gone]\nsame\torigin/same\t\n'


def test_git_state_remotes_unpushed_no_upstream_and_stashes(tmp_path):
    state = backup.git_state(tmp_path, fake_git({
        'remote': (0, 'origin\thttps://github.com/someone/repo.git (fetch)\n'
                      'origin\thttps://github.com/someone/repo.git (push)\n'),
        'for-each-ref': (0, BRANCHES), 'stash': (0, 'stash@{0}: WIP\nstash@{1}: WIP\n')}))
    assert state.remotes == [('origin', 'https://github.com/someone/repo.git')]
    assert state.ahead == [('main', 3)]
    assert state.no_upstream == ['work', 'old']  # an upstream that is gone counts as none
    assert state.stashes == 2 and state.error is None
    lines = backup.git_lines(state)
    assert Candidate('git remote', 'https://github.com/someone/repo.git', 'remote origin') in lines


def test_no_remote_is_asked_and_git_failing_is_unreadable(tmp_path):
    unread = backup.git_state(tmp_path, fake_git({'stash': (128, '')}))  # never "no stashes"
    assert backup.git_lines(unread) == [backup.Unreadable('git', 'git stash list failed (exit 128)')]
    lone = backup.git_state(tmp_path, fake_git({'for-each-ref': (0, 'main\t\t\n')}))
    assert any(isinstance(item, Ask) and 'no remote' in item.text for item in backup.git_lines(lone))
    broken = backup.git_state(tmp_path, fake_git({'remote': (128, '')}))
    assert broken.error is not None
    assert any(isinstance(item, Unreadable) and item.what == 'git' for item in backup.git_lines(broken))


# ---- the report ------------------------------------------------------------------------------------------------------

def test_report_first_line_counts_and_every_machine_is_asked_about_its_own_backup():
    found = [Candidate('cloud', 'G:/My Drive', 'Google Drive'), Unreadable('Time Machine', 'refused'),
             *backup.machine_asks()]
    report = backup.discover_report(found).splitlines()
    asks = sum(1 for item in found if isinstance(item, Ask))
    assert report[0] == f'backup discover: 1 candidates, {asks} to ask, 1 unreadable'
    assert 'cloud\tG:/My Drive\tGoogle Drive' in report
    assert any(line.startswith('ASK\t') and 'enterprise' in line for line in report)
    assert 'UNREADABLE\tTime Machine\trefused' in report


def test_the_machine_record_path_follows_the_environment(machine_record, tmp_path, monkeypatch):
    assert backup.machine_record_path() == machine_record
    monkeypatch.setattr(Path, 'home', lambda: tmp_path / 'home')  # fresh home: the real one may hold an old install's folder
    assert backup.machine_record_path({}) == Path.home() / '.claude' / 'sinter' / 'backup-machine.md'


def test_the_machine_record_follows_an_antigravity_install(tmp_path, monkeypatch):
    monkeypatch.delenv('SINTER_BACKUP_MACHINE', raising=False)
    here = tmp_path.joinpath('.gemini', 'config', 'plugins', 'sinter', 'skills', 'backup', 'backup.py')
    monkeypatch.setattr(backup, '__file__', str(here))
    assert backup.machine_record_path() == tmp_path / '.gemini' / 'sinter' / 'backup-machine.md'
