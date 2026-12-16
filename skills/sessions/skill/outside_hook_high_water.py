"""High-water records, the reader (j248 S1 R1, R17, R21): per session the highest privacy level it has read; S1 never
lowers one. Shared by the sessions script and outside hooks: stdlib + `outside_hook_*` only, never a sessions module
(sessions_high_water writes and re-exports these names).

Folder `<high_water>` (R1, rev 2.4 I1): OS-fixed per user, never env. win32: the process token's profile folder
(GetUserProfileDirectoryW: HKLM ProfileList; the LocalAppData known folder follows USERPROFILE, rev 2.6) +
AppData/Local/sinter/high-water; POSIX: the passwd home + .local/state/sinter/high-water. No old `cide` folder.
Record `<root>/<file id>.json` = {level, raisedAt, reasons: [code]}; marker `<root>/known/<file id>`, written first.
Reads fail closed: an unreadable record, a marker without one, an unreadable folder or `known/` (a file there, a
denied lookup), an id no file can be named after -> `restricted`; only a missing folder or no record and no marker
-> None (Q4). read_level looks names up, never lists a folder: its cost stays flat as ids pile up (review M3)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
from collections.abc import Callable
from pathlib import Path

import outside_hook_core as core
import outside_hook_privacy as privacy  # the level type and order only (R21)

NAME = 'high-water'
KNOWN = 'known'
RECORD = '.json'
EXTERNAL = 'external:'
EXTERNAL_FILE = 'external.'  # + first 32 hex of sha256(name): an external name never reaches a file name
_ID = re.compile(r'[A-Za-z0-9_.-]{1,128}')
_RESERVED = frozenset({'con', 'prn', 'aux', 'nul', *(f'{port}{n}' for port in ('com', 'lpt') for n in range(1, 10))})
_TOKEN_QUERY = 0x8


def file_id(session_id: str) -> str | None:
    """The id's file name (R1); None = refused: outside `[A-Za-z0-9_.-]{1,128}`, dots only, a trailing dot (Windows
    drops it), a Windows device name before any dot (any case), or a plain id shaped as an encoded external."""
    if session_id.startswith(EXTERNAL):
        digest = hashlib.sha256(session_id[len(EXTERNAL):].encode('utf-8', 'surrogatepass')).hexdigest()
        return EXTERNAL_FILE + digest[:32]
    if not _ID.fullmatch(session_id) or session_id.endswith('.') or \
            session_id.split('.', 1)[0].lower() in _RESERVED or session_id.lower().startswith(EXTERNAL_FILE):
        return None
    return session_id


if sys.platform == 'win32':
    import ctypes
    from ctypes import wintypes

    def user_profile_dir() -> Path:
        """The process token's profile folder (userenv GetUserProfileDirectoryW), never USERPROFILE (T1 step 5). The
        one real copy (T01 M4): a module needing it imports this one. argtypes set: HANDLE is pointer-sized."""
        advapi = ctypes.WinDLL('advapi32', use_last_error=True)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        userenv = ctypes.WinDLL('userenv', use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        userenv.GetUserProfileDirectoryW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        token = wintypes.HANDLE()
        if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            size = wintypes.DWORD(0)
            userenv.GetUserProfileDirectoryW(token, None, ctypes.byref(size))  # sizes the buffer
            buffer = ctypes.create_unicode_buffer(max(size.value, 1))
            if not userenv.GetUserProfileDirectoryW(token, buffer, ctypes.byref(size)) or not buffer.value:
                raise ctypes.WinError(ctypes.get_last_error())
            return Path(buffer.value)
        finally:
            kernel.CloseHandle(token)

    def passwd_home() -> Path:
        raise OSError('no passwd database on win32')
else:
    def user_profile_dir() -> Path:
        raise OSError(f'no Windows profile folder on {sys.platform}')

    def passwd_home() -> Path:
        """The passwd entry's home folder, never HOME; `pwd` imported here: it does not import on Windows."""
        import pwd
        try:
            return Path(pwd.getpwuid(os.getuid()).pw_dir)
        except KeyError as error:  # no entry for this uid (a container): no folder, fail closed
            raise OSError(f'no passwd entry for uid {os.getuid()}') from error


PROFILE_DIR: Callable[[], Path] = user_profile_dir  # seams, read by attribute at call time; raise OSError on failure
PASSWD_HOME: Callable[[], Path] = passwd_home
ROOT: Path | None = None  # seam and per-process cache: root() fills it on first use, never at import (N6, Q3)


def high_water_root(platform: str = sys.platform) -> Path:
    """`<high_water>` (R1), resolved afresh each call; ROOT (root()) caches it. Reads no env."""
    if platform == 'win32':
        return PROFILE_DIR() / 'AppData' / 'Local' / core.STATE_NAME / NAME
    return PASSWD_HOME() / '.local' / 'state' / core.STATE_NAME / NAME


def root() -> Path:
    """The folder every read and write uses: ROOT, resolved on first use; a failure raises OSError, never cached."""
    global ROOT
    if ROOT is None:
        ROOT = high_water_root()
    return ROOT


def read_level(session_id: str) -> privacy.Level | None:
    """The session's level (R1): its record's; no record -> `restricted` with a marker, None without one."""
    name = file_id(session_id)
    if name is None:
        return 'restricted'
    try:
        folder = root()
        try:
            return _record_level(folder / (name + RECORD))
        except FileNotFoundError:
            pass
        try:
            os.stat(folder / KNOWN / name)
            return 'restricted'  # a marker whose record is gone
        except FileNotFoundError:
            pass
        if not _missing(folder):
            _missing(folder / KNOWN)  # a file there, or a denied lookup, raises
    except OSError:
        return 'restricted'
    return None


def max_level_with_prefix(prefix: str) -> privacy.Level | None:
    """Max over every `<prefix>*.json` record and `known/<prefix>*` marker (rev 2.5 N1): a marker with no record or
    an unreadable record -> `restricted`; none -> None."""
    try:
        names = _names(root())
        if names is None:
            return None
        markers = _names(root() / KNOWN) or []
    except OSError:
        return 'restricted'
    records = {name[:-len(RECORD)] for name in names if name.startswith(prefix) and name.endswith(RECORD)}
    found: privacy.Level | None = None
    for name in sorted(records):
        try:
            level = _record_level(root() / (name + RECORD))
        except OSError:
            level = 'restricted'
        found = higher(found, level)
    if any(name.startswith(prefix) and name not in records for name in markers):
        return 'restricted'
    return found


def higher(first: privacy.Level | None, second: privacy.Level | None) -> privacy.Level | None:
    """The higher of two levels; None counts below `own`."""
    if first is None or second is None:
        return second if first is None else first
    return max(first, second, key=privacy.level_rank)


def _record_level(path: Path) -> privacy.Level:
    """A record's level; unparseable, not an object, or a level outside LEVELS -> `restricted`. A missing record
    raises FileNotFoundError, any other read failure OSError."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except ValueError:
        return 'restricted'
    return privacy.level_value(data.get('level') if isinstance(data, dict) else None)


def _missing(folder: Path) -> bool:
    """True when the folder is missing, False when it is one; anything else there, or a denied lookup, raises
    OSError."""
    try:
        mode = os.stat(folder).st_mode
    except FileNotFoundError:
        _no_file_above(folder)
        return True
    if not stat.S_ISDIR(mode):
        raise NotADirectoryError(f'not a folder: {folder}')
    return False


def _names(folder: Path) -> list[str] | None:
    """The folder's entry names; None when it is missing; unreadable (not a folder, denied) raises OSError."""
    try:
        with os.scandir(folder) as entries:
            return [entry.name for entry in entries]
    except FileNotFoundError:
        _no_file_above(folder)
        return None


def _no_file_above(folder: Path) -> None:
    """Raises NotADirectoryError when the nearest existing ancestor is no folder: Windows reports a path under a
    file as not found, which must not read as missing (Q4)."""
    for parent in folder.parents:
        try:
            mode = os.stat(parent).st_mode
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(mode):
            raise NotADirectoryError(f'not a folder: {parent}')
        return
