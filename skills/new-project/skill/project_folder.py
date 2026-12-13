"""Create one empty project with its reviewed public brief, before the normal survey.

The host owns consent and supplies trusted bytes. A preview digest detects changes,
it grants no authority. Use a private local parent. Creating a directory and opening
it are separate operations, and another writer could replace it or add a Git marker
between checks. Never infer that a partial result is safe to launch or delete.
"""
from __future__ import annotations

from contextlib import ExitStack
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

_START = 'SINTER-START.md'
_CONFIG = ('CLAUDE_CONFIG_DIR', 'CODEX_HOME', 'PI_CODING_AGENT_DIR', 'GEMINI_CLI_HOME',
           'XDG_CONFIG_HOME', 'XDG_STATE_HOME', 'APPDATA', 'LOCALAPPDATA', 'SINTER_HOME', 'SINTER_ROOT',
           'SINTER_PI_STATE', 'SINTER_AG_STATE', 'CIDE_PI_STATE', 'CIDE_AG_STATE')
_BLOCKED = {'appdata', 'sinter', 'sinter-dev', 'sinterdev', 'windows', 'program files',
            'program files (x86)', 'programdata', 'system volume information'}
_RESERVED = re.compile(r'con|aux|prn|nul|(?:com|lpt)[1-9¹²³]', re.I)


class PartialCreation(OSError):
    """mkdir succeeded but the complete result could not be confirmed. Leave it alone."""

    def __init__(self, path: Path):
        self.path = path
        super().__init__(f'Creation incomplete or unverified. Inspect the destination before proceeding: {path}')


def _ancestors(path: Path) -> list[Path]:
    return [*reversed(path.parents), path]


def _configuration(path: Path, links: int = 0) -> Path:
    """Locate an exclusion by metadata only. Reject remote paths, loops and unknown redirects."""
    if (not path.is_absolute() or '..' in path.parts or path.anchor.startswith(('//', '\\\\')) or links > 12
            or (os.name == 'nt' and not _local(path, None))):
        raise ValueError('Unknown configuration boundary.')
    current = Path(path.anchor)
    for n, part in enumerate(path.parts[1:], 1):
        entry = current / part
        try:
            info = entry.lstat()
        except FileNotFoundError:
            # Respect an intended configuration root even before the tool creates it.
            return current.resolve(strict=True).joinpath(*path.parts[n:])
        if (stat.S_ISLNK(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            target = os.readlink(entry)
            if os.name == 'nt' and target.startswith('\\\\?\\'):
                target = target[4:]
                if not re.match(r'^[a-zA-Z]:\\', target):
                    raise ValueError('Unknown configuration redirect.')
            link = Path(target)
            if link.anchor and not link.is_absolute():
                raise ValueError('Ambiguous configuration redirect.')
            return _configuration((current / link).joinpath(*path.parts[n + 1:]), links + 1)
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError('Expected a configuration directory.')
        current = entry
    return current.resolve(strict=True)


def _outside_configuration(destination: Path) -> None:
    for key in _CONFIG:
        if value := os.environ.get(key):
            base = Path(value)
            if not base.is_absolute() or destination.is_relative_to(base) or destination.is_relative_to(_configuration(base)):
                raise ValueError('Configuration location or unknown configuration boundary.')


def _validate(parent: Path, name: str, brief: bytes) -> list[Path]:
    if (not isinstance(parent, Path) or not parent.is_absolute() or '..' in parent.parts
            or parent.anchor.startswith(('//', '\\\\'))):
        raise ValueError('Choose an absolute local parent without traversal.')
    if type(name) is not str or not re.fullmatch('[a-z][a-z0-9]{0,254}', name):
        raise ValueError('Use a short lowercase ASCII code name starting with a letter, then letters or digits.')
    if type(brief) is not bytes or not 0 < len(brief) <= 65536 or b'\0' in brief:
        raise ValueError('Supply a nonempty public UTF-8 brief up to 64 KiB.')
    try:
        brief.decode('utf-8')
    except UnicodeError:
        raise ValueError('The brief must be UTF-8.') from None
    chain = _ancestors(parent)
    for part in [p.name for p in chain if p.name] + [name]:
        if (part.startswith('.') or part.casefold() in _BLOCKED or part.endswith((' ', '.'))
                or re.search(r'[<>:"/\\|?*\x00-\x1f]', part) or _RESERVED.fullmatch(part.split('.')[0].rstrip())):
            raise ValueError('Reserved, hidden or unsafe folder.')
    _outside_configuration(parent / name)
    return chain


def _local(path: Path, fd: int | None) -> bool:
    if os.name == 'nt':
        return bool(re.fullmatch('[a-zA-Z]:', path.drive)) and ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 3
    if sys.platform.startswith('linux'):
        # fstatfs on this open directory only. ext, XFS, btrfs, tmpfs and overlay.
        buf = (ctypes.c_long * 64)()
        return (ctypes.CDLL(None).fstatfs(fd, buf) == 0
                and (buf[0] & 0xffffffff) in {0xef53, 0x58465342, 0x9123683e, 0x01021994, 0x794c7630})
    return False


def _pin(stack: ExitStack, path: Path, previous: int | None) -> int | None:
    """Pin each component against deletion on Windows or use openat on Linux."""
    fd = None
    if os.name == 'nt':
        if not _local(path, None):
            raise ValueError('Choose a fixed local drive.')
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        open_dir = kernel.CreateFileW
        open_dir.restype = ctypes.c_void_p
        # FILE_LIST_DIRECTORY, share read only, OPEN_EXISTING, BACKUP_SEMANTICS | OPEN_REPARSE_POINT.
        handle = open_dir(str(path), 1, 1, None, 3, 0x02200000, None)
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        stack.callback(kernel.CloseHandle, ctypes.c_void_p(handle))
        # Windows lstat can resolve reparse points other than name surrogates.
        if kernel.GetFileAttributesW(str(path)) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('Reparse point or unreadable attributes.')
    elif sys.platform.startswith('linux'):
        fd = os.open(path if previous is None else path.name,
                     os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=previous)
        stack.callback(os.close, fd)
        if not _local(path, fd):
            raise ValueError('Unknown or nonlocal filesystem.')
    else:
        raise ValueError('Unsupported filesystem.')
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not info.st_ino or (fd is not None and not os.path.samestat(info, os.fstat(fd)))
            or (os.name == 'nt' and path.resolve(strict=True) != path)):
        raise ValueError('Choose ordinary directories without links or aliases.')
    return fd


def _present(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _survey_marker(path: Path) -> bool:
    """Reject an existing Sinter project even before Git is set up. Do not follow links to look for markers."""
    for parts in (('.claude', 'session-roles'), ('.claude', 'rules', 'sessions.md'), ('docs', 'backup.md')):
        prefix = path
        for name in parts[:-1]:
            prefix = prefix / name
            try:
                info = prefix.lstat()
            except FileNotFoundError:
                break
            if (not stat.S_ISDIR(info.st_mode)
                    or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                return True
        else:
            if _present(prefix / parts[-1]):
                return True
    return False


def _check(chain: list[Path]) -> list[tuple[int, int]]:
    identities = []
    for path in chain:
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or any(_present(path / mark) for mark in ('.git', '.sinter', 'sinter.py', _START))
                or _survey_marker(path)
                or (_present(path / 'HEAD') and (_present(path / 'objects') or _present(path / 'refs')))):
            raise ValueError('Linked, repository or Sinter parent.')
        identities.append((info.st_dev, info.st_ino))
    return identities


def _prepare(stack: ExitStack, parent: Path, name: str, brief: bytes):
    chain = _validate(parent, name, brief)
    fd = None
    for path in chain:
        fd = _pin(stack, path, fd)
    identities = _check(chain)
    if _present(parent / name):
        raise FileExistsError('Destination already exists.')
    binding = ['project-folder-v1', str(parent), name, identities, parent.lstat().st_ctime_ns]
    digest = hashlib.sha256(json.dumps(binding).encode() + b'\0' + brief).hexdigest()
    return digest, fd, chain, identities


def preview(parent: Path, name: str, brief: bytes) -> str:
    """Return the content and destination digest without writing anything."""
    with ExitStack() as stack:
        return _prepare(stack, parent, name, brief)[0]


def _contents(child: Path, fd: int | None, expected: str | None) -> bool:
    with os.scandir(child if fd is None else fd) as entries:
        first = next(entries, None)
        if expected is None:
            return first is None
        return first is not None and first.name == expected and next(entries, None) is None


def _write(child: Path, fd: int | None, brief: bytes) -> os.stat_result:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    out = os.open(child / _START if fd is None else _START, flags, 0o600, dir_fd=fd)
    try:
        if os.write(out, brief) != len(brief):
            raise OSError('Incomplete brief.')
        os.fsync(out)
        saved = os.fstat(out)
        if saved.st_nlink != 1 or saved.st_size != len(brief):
            raise OSError('Brief changed.')
        return saved
    finally:
        os.close(out)


def create(parent: Path, name: str, brief: bytes, token: str) -> Path:
    """Return the fresh folder. ValueError or OSError refuses. Catch PartialCreation first."""
    with ExitStack() as stack:
        expected, fd, chain, identities = _prepare(stack, parent, name, brief)
        if type(token) is not str or token != expected:
            raise ValueError('Review the current destination and brief again.')
        child = parent / name
        _outside_configuration(child)
        os.mkdir(child if fd is None else name, 0o700, dir_fd=fd)
        try:
            initial = child.lstat() if fd is None else os.stat(name, dir_fd=fd, follow_symlinks=False)
            if _check(chain) != identities:
                raise ValueError('Parent changed.')
            opened = _pin(stack, child, fd)
            if not os.path.samestat(initial, child.lstat()) or not _contents(child, opened, None):
                raise ValueError('Destination changed.')
            _outside_configuration(child)
            saved = _write(child, opened, brief)
            if (_check(chain) != identities or not os.path.samestat(initial, child.lstat())
                    or not _contents(child, opened, _START)
                    or not os.path.samestat(saved, (child / _START).lstat())):
                raise ValueError('Destination changed.')
        except (OSError, ValueError) as error:
            raise PartialCreation(child) from error
        return child
