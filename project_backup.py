"""Encrypted backup of what exists only on this machine: the project with its ignored files and .git, Claude's memory
for it, the old-history bundle. Method and record: docs/backup.md (owner-only). A run stages, archives with 7-Zip,
verifies, restores into a temporary folder and compares, then copies to the record's Destination, checks SHA-256 and
prunes to Keep. The password is typed in the user's own terminal; a session is refused. --plan-only lists and writes
nothing."""
from __future__ import annotations

import argparse
import getpass
import hashlib
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RECORD = ROOT / 'docs' / 'backup.md'
SEVEN_ZIP = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / '7-Zip' / '7z.exe'
DROP_FOLDERS = {'__pycache__', '.mypy_cache', '.pytest_cache', '.ruff_cache', 'node_modules'}
ARCHIVE_PREFIX = 'CIDE-backup_'
VERIFIED = 'VERIFIED'


def memory_folder(project: Path, home: Path) -> Path:
    slug = re.sub(r'[:\\/]', '-', str(project))
    return home / '.claude' / 'projects' / slug / 'memory'


def plan(project: Path, home: Path) -> list[tuple[Path, str]]:
    """(source, path in the archive). .git's objects first, its refs after: a commit mid-copy leaves a pointer whose
    object is missing, and fsck on the copy says so."""
    files: list[tuple[Path, str]] = []
    for folder, names, found in os.walk(project):
        names[:] = sorted(name for name in names if name not in DROP_FOLDERS)
        for name in sorted(found):
            source = Path(folder) / name
            files.append((source, f'project/{source.relative_to(project).as_posix()}'))
    files.sort(key=lambda row: 0 if row[1].startswith('project/.git/objects/') else 1)
    memory = memory_folder(project, home)
    if memory.is_dir():
        files += [(path, f'memory/{path.relative_to(memory).as_posix()}') for path in sorted(memory.rglob('*')) if path.is_file()]
    files += [(path, f'outside/{path.name}') for path in sorted(project.parent.glob(f'{project.name}-history-*.bundle'))]
    return files


def stage(files: list[tuple[Path, str]], target: Path) -> None:
    for source, name in files:
        copy = target / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix == '.db':  # a live database: its own backup call, never a torn copy
            with sqlite3.connect(f'file:{source}?mode=ro', uri=True) as database, sqlite3.connect(copy) as out:
                database.backup(out)
            out.close()
        else:
            shutil.copy2(source, copy)


def tree(folder: Path) -> dict[str, str]:
    return {path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in folder.rglob('*') if path.is_file()}


def seven_zip(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(SEVEN_ZIP), *args], capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL)


def archive_and_prove(staged: Path, archive: Path, password: str, work: Path) -> None:
    """Raises on any failed check: wrong password accepted, or a restored file that differs. -mhe=on without -p writes
    plaintext, so a refused wrong password is the proof it applied."""
    if seven_zip('a', '-t7z', '-mhe=on', f'-p{password}', str(archive), f'{staged}{os.sep}*').returncode != 0:
        raise RuntimeError('7-Zip could not write the archive')
    if seven_zip('t', f'-p{password}', str(archive)).returncode != 0:
        raise RuntimeError('the integrity test failed')
    if seven_zip('l', f'-p{password}x', str(archive)).returncode == 0:
        raise RuntimeError('a wrong password listed the archive: it is not encrypted')
    restored = work / 'restored'
    if seven_zip('x', f'-p{password}', f'-o{restored}', str(archive)).returncode != 0:
        raise RuntimeError('the restore failed')
    if tree(restored) != tree(staged):
        raise RuntimeError('the restored files differ from what was staged')
    git = restored / 'project'
    if (git / '.git').exists():
        done = subprocess.run(['git', '-c', f'safe.directory={git.as_posix()}', '-C', str(git), 'fsck', '--no-dangling'],
                              capture_output=True, text=True, errors='replace')
        if done.returncode != 0:
            raise RuntimeError(f'git fsck failed on the restore: {done.stderr[:300]}')


def read_record(text: str) -> tuple[Path, int]:
    destination = re.search(r'^Destination: (.+)$', text, re.M)
    keep = re.search(r'^Keep: (\d+)', text, re.M)
    if not destination or not keep:
        raise RuntimeError('docs/backup.md has no Destination or Keep line')
    return Path(destination.group(1).strip()), max(1, int(keep.group(1)))


def deliver(archive: Path, destination: Path, keep: int, log_text: str) -> None:
    """Copy, check, then the log marking it verified; only archives with such a log are ever pruned."""
    destination.mkdir(parents=True, exist_ok=True)
    copy = destination / archive.name
    shutil.copyfile(archive, copy)
    if hashlib.sha256(copy.read_bytes()).hexdigest() != hashlib.sha256(archive.read_bytes()).hexdigest():
        copy.unlink()
        raise RuntimeError('the copy at the destination differs')
    copy.with_name(copy.name + '.log').write_text(f'{VERIFIED}\n{log_text}', encoding='utf-8')
    ours = [path for path in sorted(destination.glob(f'{ARCHIVE_PREFIX}*.7z'))
            if path.with_name(path.name + '.log').is_file()
            and path.with_name(path.name + '.log').read_text(encoding='utf-8').startswith(VERIFIED)]
    for old in ours[:-keep]:
        old.unlink()
        old.with_name(old.name + '.log').unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan-only', action='store_true')
    args = parser.parse_args()
    files = plan(ROOT, Path.home())
    size = sum(source.stat().st_size for source, _ in files)
    print(f'{len(files)} files, {size / 1e6:.1f} MB')
    if args.plan_only:
        return 0
    if os.environ.get('CLAUDECODE') or not sys.stdin.isatty():
        print('Run this in your own terminal: the password is never typed in a session.')
        return 2
    destination, keep = read_record(RECORD.read_text(encoding='utf-8'))
    if not SEVEN_ZIP.is_file():
        print(f'No 7-Zip at {SEVEN_ZIP}.')
        return 1
    password = getpass.getpass('Backup password: ')
    if not password or password != getpass.getpass('Again: '):
        print('The passwords differ or are empty.')
        return 1
    stamp = datetime.now().strftime('%Y-%m-%d_%H%M%S')
    with tempfile.TemporaryDirectory(prefix='cide-backup-') as temporary:
        work = Path(temporary)
        staged = work / 'staged'
        stage(files, staged)
        archive = work / f'{ARCHIVE_PREFIX}{stamp}.7z'
        archive_and_prove(staged, archive, password, work)
        deliver(archive, destination, keep, f'{len(files)} files, restored and compared {stamp}\n')
    print(f'Verified and restored, then copied to {destination}. Tell the session: restore proof {stamp[:10]}.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
