"""Encrypted backup of what exists only on this machine: the project with its ignored files and .git, Claude's memory
for it, the old-history bundle. Method and record: docs/backup.md (owner-only). A run stages, archives with 7-Zip,
verifies, restores into a temporary folder and compares, then copies to the record's Destination, checks SHA-256 and
prunes to Keep. The password is typed in the user's own terminal; a session is refused. --plan-only lists and writes
nothing."""
from __future__ import annotations

import argparse
import contextlib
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

from sinterlib import git_start

# Windows: an exe in the starting folder must not run in place of git; Claude Code sets this, a plain terminal does not.
os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')

ROOT = Path(__file__).resolve().parent
RECORD = ROOT / 'docs' / 'backup.md'
SEVEN_ZIP = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / '7-Zip' / '7z.exe'
DROP_FOLDERS = {'__pycache__', '.mypy_cache', '.pytest_cache', '.ruff_cache', 'node_modules'}
ARCHIVE_PREFIX = 'Sinter-backup_'
OLD_ARCHIVE_PREFIX = 'CIDE-backup_'  # reader: archives an old install made; the prune keeps counting them
FORMER_NAMES = ('CIDE',)  # reader: folder names the project had; their `<name>-history-*.bundle` stay in the backup
VERIFIED = 'VERIFIED'
HASH_CHUNK_BYTES = 1 << 20


def archive_stamp(path: Path) -> str:
    """The stamp after the archive's prefix (new or old): archives sort by when they were made."""
    for prefix in (ARCHIVE_PREFIX, OLD_ARCHIVE_PREFIX):
        if path.name.startswith(prefix):
            return path.name[len(prefix):]
    return path.name


def memory_folder(project: Path, home: Path) -> Path:
    slug = re.sub(r'[:\\/]', '-', str(project))
    return home / '.claude' / 'projects' / slug / 'memory'


def history_bundles(project: Path, former: tuple[str, ...] = FORMER_NAMES) -> list[Path]:
    """The old-history bundles beside the project: `<name>-history-*.bundle` for its name and each former name."""
    found = {path for name in (project.name, *former) for path in project.parent.glob(f'{name}-history-*.bundle')}
    return sorted(found)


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
    files += [(path, f'outside/{path.name}') for path in history_bundles(project)]
    return files


SQLITE_NOTADB = 26  # SQLite's own stable code; sqlite3 names it only from Python 3.11


def not_a_database(error: sqlite3.Error) -> bool:
    """A file that is not SQLite at all (no warning) vs a real db that would not open or lock. Python 3.10 (Linux CI)
    has no `sqlite_errorcode`: the message tells."""
    code = getattr(error, 'sqlite_errorcode', None)
    return code == SQLITE_NOTADB if code is not None else 'not a database' in str(error).lower()


def _read_only_uri(path: Path) -> str:
    """outside_hook_core.read_only_uri from this checkout's sessions skill: escaped ('#', '?', spaces) and a share's
    empty authority. sqlite3.Error: a WAL side name leads elsewhere, where a read-only open would write."""
    folder = str(ROOT / 'skills' / 'sessions' / 'skill')
    if folder not in sys.path:
        sys.path.append(folder)  # last: nothing already importable is shadowed
    from outside_hook_core import read_only_uri
    from sqlite_journal import places_of, refuse_linked
    refuse_linked(places_of(path))
    return read_only_uri(path)


def stage(files: list[tuple[Path, str]], target: Path) -> list[str]:
    """Copies into target. Returns WARNING lines for the delivered log: a real database copied as bytes, or left out."""
    warnings: list[str] = []
    for source, name in files:
        copy = target / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix == '.db':  # a live database: its own backup call, never a torn copy
            try:
                with contextlib.closing(sqlite3.connect(_read_only_uri(source), uri=True)) as database, \
                        contextlib.closing(sqlite3.connect(copy)) as out:
                    database.backup(out)
            except sqlite3.Error as error:  # one odd file never stops the backup
                try:
                    shutil.copy2(source, copy)
                except OSError as copy_error:  # held exclusively by another program
                    warnings.append(f'WARNING: {source} is not in the backup ({copy_error})')
                    print(f'not copied: {source}')
                    continue
                print(f'copied as bytes: {source}')
                if not not_a_database(error):  # a real db: the copy may be torn
                    warnings.append(f'WARNING: {source} would not open or lock ({error}); copied as bytes, possibly torn')
        else:
            shutil.copy2(source, copy)
    return warnings


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        while chunk := handle.read(HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def tree(folder: Path) -> dict[str, str]:
    return {path.relative_to(folder).as_posix(): file_digest(path) for path in folder.rglob('*') if path.is_file()}


def seven_zip(*args: str, password: str | None = None) -> subprocess.CompletedProcess[bytes]:
    """The password goes on stdin, never argv (a command line is readable by every process of the user). 7-Zip prompts
    for it: `a` needs a bare -p (asks twice: enter, verify), every other command prompts by itself and a bare -p there
    means an empty password. Proven on 7-Zip 26.01 (tests pin it)."""
    if password is None:
        return subprocess.run([str(SEVEN_ZIP), *args], capture_output=True, stdin=subprocess.DEVNULL)
    command = [str(SEVEN_ZIP), *args[:1], *(['-p'] if args[0] == 'a' else []), *args[1:]]
    return subprocess.run(command, capture_output=True, input=f'{password}\n{password}\n'.encode('ascii'))


def password_problem(password: str) -> str | None:
    """Why 7-Zip's stdin cannot carry this password, else None. Stdin has the console code page, a restore by hand types
    it in the GUI: ASCII keeps both the same key; a line break would split the two answers."""
    if not password:
        return 'The password is empty.'
    if not password.isascii():
        return 'The password must be ASCII.'
    if '\r' in password or '\n' in password:
        return 'The password must not hold a line break.'
    return None


def archive_and_prove(staged: Path, archive: Path, password: str, work: Path) -> None:
    """Raises on any failed check: wrong password accepted, or a restored file that differs. -mhe=on without -p writes
    plaintext, so a refused wrong password is the proof it applied."""
    if password_problem(password):  # main checks at the prompt; this guards a direct call
        raise RuntimeError('the password must be ASCII, with no line break')
    if seven_zip('a', '-t7z', '-mhe=on', str(archive), f'{staged}{os.sep}*', password=password).returncode != 0:
        raise RuntimeError('7-Zip could not write the archive')
    if seven_zip('t', str(archive), password=password).returncode != 0:
        raise RuntimeError('the integrity test failed')
    if seven_zip('l', str(archive), password=password + 'x').returncode == 0:
        raise RuntimeError('a wrong password listed the archive: it is not encrypted')
    restored = work / 'restored'
    if seven_zip('x', f'-o{restored}', str(archive), password=password).returncode != 0:
        raise RuntimeError('the restore failed')
    if tree(restored) != tree(staged):
        raise RuntimeError('the restored files differ from what was staged')
    git = restored / 'project'
    if (git / '.git').exists():
        off = [part for setting in git_start.OFF for part in ('-c', setting)]  # the archive holds the project's config
        done = git_start.git(git, '-c', f'safe.directory={git.as_posix()}', *off, 'fsck', '--no-dangling', seconds=None,
                             env={**os.environ, **git_start.QUIET}, own=True)
        if done.returncode != 0:
            raise RuntimeError(f'git fsck failed on the restore: {done.stderr[:300].decode("utf-8", "replace")}')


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
    if file_digest(copy) != file_digest(archive):
        copy.unlink()
        raise RuntimeError('the copy at the destination differs')
    copy.with_name(copy.name + '.log').write_text(f'{VERIFIED}\n{log_text}', encoding='utf-8')
    found = {path for prefix in (ARCHIVE_PREFIX, OLD_ARCHIVE_PREFIX) for path in destination.glob(f'{prefix}*.7z')}
    ours = [path for path in sorted(found, key=archive_stamp)
            if path.with_name(path.name + '.log').is_file()
            and path.with_name(path.name + '.log').read_text(encoding='utf-8').startswith(VERIFIED)]
    for old in ours[:-keep]:
        old.unlink()
        old.with_name(old.name + '.log').unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan-only', action='store_true')
    args = parser.parse_args()
    if not args.plan_only and (os.environ.get('CLAUDECODE') or not sys.stdin.isatty()):  # before the project is read
        print('Run this in your own terminal: the password is never typed in a session.')
        return 2
    files = plan(ROOT, Path.home())
    size = sum(source.stat().st_size for source, _ in files)
    print(f'{len(files)} files, {size / 1e6:.1f} MB')
    if args.plan_only:
        return 0
    destination, keep = read_record(RECORD.read_text(encoding='utf-8'))
    if not SEVEN_ZIP.is_file():
        print(f'No 7-Zip at {SEVEN_ZIP}.')
        return 1
    password = getpass.getpass('Backup password: ')
    problem = password_problem(password)
    if problem:
        print(problem)
        return 1
    if password != getpass.getpass('Again: '):
        print('The passwords differ.')
        return 1
    stamp = datetime.now().strftime('%Y-%m-%d_%H%M%S')
    with tempfile.TemporaryDirectory(prefix='sinter-backup-') as temporary:
        work = Path(temporary)
        staged = work / 'staged'
        warnings = stage(files, staged)
        archive = work / f'{ARCHIVE_PREFIX}{stamp}.7z'
        archive_and_prove(staged, archive, password, work)
        deliver(archive, destination, keep, f'{len(files)} files, restored and compared {stamp}\n'
                + ''.join(f'{line}\n' for line in warnings))
    for line in warnings:
        print(line)
    print(f'Verified and restored, then copied to {destination}. Tell the session: restore proof {stamp[:10]}.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
