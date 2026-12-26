"""backup.py check (spec docs/2026-10-21-backup-role-design.md D5): the project's record block against what exists.
A report, never a gate: exit 0, a counted first line, one line per finding."""
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone

import pytest

import backup

NOW = datetime(2026, 10, 21, 12, 0, tzinfo=timezone.utc)
PUSHED = {'for-each-ref': (0, 'main\torigin/main\t\n'), 'remote': (0, 'origin\tgit@host:me/p.git (fetch)\n')}


def git(outputs=None):
    answers = PUSHED if outputs is None else outputs

    def run(args):
        for key, answer in answers.items():
            if key in args:
                return answer
        return 0, ''
    return run


def day(days_ago):
    return (NOW - timedelta(days=days_ago)).date().isoformat()


def project_with(tmp_path, record):
    (tmp_path / 'docs').mkdir(exist_ok=True)
    (tmp_path / 'docs' / 'backup.md').write_text('# Backing up\n\nThe method.\n\n## Record\n\n' + record +
                                                 '\n', encoding='utf-8')
    return tmp_path


def archive(folder, name, days_ago):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b'x')
    moment = (NOW - timedelta(days=days_ago)).timestamp()
    os.utime(path, (moment, moment))
    return path


def findings(project, run=None, **options):
    return backup.check(project, NOW, run or git(), **options)


def test_no_method_or_no_record_block_is_a_finding(tmp_path):
    assert findings(tmp_path) == ['no docs/backup.md: run the backup skill (project, then plan)']
    (tmp_path / 'docs').mkdir()
    (tmp_path / 'docs' / 'backup.md').write_text('# Backing up\n', encoding='utf-8')
    assert findings(tmp_path) == ['docs/backup.md has no ## Record block: plan mode writes it']


def test_a_healthy_record_has_no_findings(tmp_path):
    drive = tmp_path / 'drive'
    archive(drive, 'P-backup_old.7z', 9)
    archive(drive, 'P-backup_new.7z', 2)
    project = project_with(tmp_path, f'Destination: {drive}\nDestination: by hand: iCloud\nArchive: P-backup_*.7z\n'
                                     f'Interval: 7\nKeep: 3\nLast restore proof: {day(30)}\nLast copy: iCloud {day(1)}')
    assert findings(project) == []


def test_stale_and_missing_copies(tmp_path):
    drive = tmp_path / 'drive'
    archive(drive, 'P-backup_a.7z', 12)
    archive(drive, 'other.zip', 0)  # not the command's archive
    empty = tmp_path / 'empty'
    empty.mkdir()
    project = project_with(tmp_path, f'Destination: {drive}\nDestination: {empty}\nDestination: by hand: iCloud\n'
                                     f'Destination: by hand: Google Drive\nArchive: P-backup_*.7z\nInterval: 7\n'
                                     f'Keep: 3\nLast restore proof: {day(5)}\nLast copy: iCloud {day(10)}')
    assert findings(project) == [
        f'{drive}: newest archive P-backup_a.7z is 12 days old, over the 7-day interval',
        f'{empty}: no archive matching P-backup_*.7z',
        f'iCloud: last copy {day(10)} is 10 days old, over the 7-day interval',
        'Google Drive: no Last copy line (by-hand destinations record their date)',
    ]


def test_an_unreachable_destination_is_said_never_waited_on(tmp_path):
    project = project_with(tmp_path, f'Destination: {tmp_path / "share"}\nArchive: *.7z\nInterval: 7\nKeep: 3\n'
                                     f'Last restore proof: {day(1)}')

    def hangs(folder):
        time.sleep(2)
        return []

    started = time.monotonic()
    assert findings(project, list_dir=hangs, timeout=0.1) == [f'{tmp_path / "share"}: unreachable (no listing within '
                                                              '0.1 s)']
    assert time.monotonic() - started < 1.5

    def refuses(folder):
        raise PermissionError('denied')

    assert findings(project, list_dir=refuses) == [f'{tmp_path / "share"}: unreachable (denied)']


@pytest.mark.parametrize('record, finding', [
    ('Archive: *.7z\nInterval: 7\nLast restore proof: 2026-10-01', 'Record: no Destination line'),
    ('Destination: by hand: X\nInterval: 7\nLast restore proof: 2026-10-01\nLast copy: X 2026-10-20',
     'Record: Archive is missing'),
    ('Destination: by hand: X\nArchive: *.7z\nInterval: weekly\nLast restore proof: 2026-10-01\n'
     'Last copy: X 2026-10-20', "Record: Interval must be a whole number of days, not 'weekly'"),
    ('Destination: by hand: X\nArchive: *.7z\nInterval: 7\nLast restore proof: soon\nLast copy: X 2026-10-20',
     "Record: Last restore proof must be a date like 2026-10-21, not 'soon'"),
])
def test_a_malformed_record_says_which_key(tmp_path, record, finding):
    assert finding in findings(project_with(tmp_path, record))


def test_a_mounted_destination_needs_keep(tmp_path):
    drive = tmp_path / 'drive'
    archive(drive, 'a.7z', 1)
    project = project_with(tmp_path, f'Destination: {drive}\nArchive: *.7z\nInterval: 7\nLast restore proof: {day(1)}')
    assert findings(project) == ['Record: Keep is missing (archives kept in a mounted destination)']


def test_restore_proof_missing_or_old(tmp_path):
    base = 'Destination: by hand: X\nArchive: *.7z\nInterval: 7\n' + f'Last copy: X {day(1)}'
    assert findings(project_with(tmp_path, base)) == ['no Last restore proof: prove the backup by a restore (plan mode)']
    old = backup.RESTORE_PROOF_DAYS + 5
    assert findings(project_with(tmp_path, base + f'\nLast restore proof: {day(old)}')) == [
        f'last restore proof {day(old)} is {old} days old, over {backup.RESTORE_PROOF_DAYS}: restore it again']


def test_git_findings(tmp_path):
    project = project_with(tmp_path, f'Destination: by hand: X\nArchive: *.7z\nInterval: 7\n'
                                     f'Last restore proof: {day(1)}\nLast copy: X {day(1)}')
    run = git({'for-each-ref': (0, 'main\torigin/main\t[ahead 2]\nwip\t\t\n'), 'stash': (0, 'stash@{0}: x\n')})
    assert findings(project, run) == [
        'no git remote: commits exist only on this machine',
        'branch main: 2 commits not pushed',
        'branch wip: no upstream (never pushed)',
        '1 stash: in no remote',
    ]


def test_report_first_line_and_exit_zero(tmp_path, capsys):
    assert backup.main(['check', '--project', str(tmp_path)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == 'backup check: 1 finding'
    assert out[1].startswith('no docs/backup.md')


def test_reading_the_stash_starts_no_signature_check(tmp_path):
    """Fault: `check` runs the program the project's config names for signatures."""
    project, mark, program = tmp_path / 'project', tmp_path / 'started', tmp_path / 'gpg.sh'

    def asked(*args, given=None):
        return subprocess.run(['git', *args], cwd=project, input=given, capture_output=True, check=True).stdout.strip()

    program.write_text(f'#!/bin/sh\necho x >> {mark.as_posix()}\n', newline='\n')
    program.chmod(0o755)
    project.mkdir()
    asked('init', '-q')
    who = b't <t@example.invalid> 1700000000 +0000'
    signed = asked('hash-object', '-t', 'commit', '-w', '--stdin', given=b'tree %b\nauthor %b\ncommitter %b\n'
                   b'gpgsig -----BEGIN PGP SIGNATURE-----\n \n x\n -----END PGP SIGNATURE-----\n\nkept\n'
                   % (asked('write-tree'), who, who)).decode()
    asked('update-ref', '--create-reflog', '-m', 'kept', 'refs/stash', signed)
    asked('config', 'gpg.program', program.as_posix())
    asked('config', 'log.showSignature', 'true')
    asked('stash', 'list')
    assert mark.exists(), 'the trap itself does not work here'
    mark.unlink()
    assert backup.git_runner(project)(['stash', 'list']) == (0, 'stash@{0}: kept\n') and not mark.exists()
