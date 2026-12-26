"""Links inside a project: a project can bring one along, and a chat in a sandbox can make one, and Sinter's writes and
deletes would then land outside the project. session-roles itself may link to another place inside it (setup
--state-dir).
Leaf module: sessions_store loads it."""
from __future__ import annotations

import os
import stat
import sys
from collections.abc import Collection
from pathlib import Path

ROLES_PARTS = ('.claude', 'session-roles')  # sessions_base.FILES_DIR
STANDS_FOR_ANOTHER = 0x20000000  # a Windows reparse tag's name-surrogate bit: symlink, junction; not a cloud folder
REPARSE_POINT = 0x400  # st_file_attributes
GENERIC_READ, SHARE_ALL, OPEN_EXISTING, OPEN_REPARSE_POINT = 0x80000000, 7, 3, 0x00200000  # CreateFileW
DEEPEST = 4  # dashboard/reopening/<id>/<file>
ENTRIES_MOST = 5000  # every opening of the database pays for the look
OWN_BYTES_MOST = 1 << 20  # read_own: a chat lays a huge sparse file in no time, and the reader may hold the store
LEADS_OUT = ("This project's {name} leads to {place}, outside the project. Sinter keeps its state only inside the "
             'project, so sessions is off here: tell the user, and stop. To use it, the user puts a real {name} folder in '
             "the link's place, with the contents of {place} copied into it. Nothing there needs deleting.")


def is_link(info: os.stat_result) -> bool:
    """A symlink, or on Windows a junction or its like (Python 3.10 and 3.11 have no is_junction). A folder kept by
    OneDrive is a reparse point too, and no link."""
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_reparse_tag', 0) & STANDS_FOR_ANOTHER)


def is_linked(path: Path) -> bool:
    try:
        return is_link(os.lstat(path))
    except OSError:
        return False


def away_words(link: Path) -> str | None:
    """What to say of `link`, where it is the project's `.claude` or session-roles itself; None: a place further down,
    or no link."""
    names = tuple(map(os.path.normcase, link.parts))
    is_below = ROLES_PARTS in zip(names[:-2], names[1:-1])  # a merge's backup holds a `.claude` too
    name = next((name for name in (ROLES_PARTS[:1], ROLES_PARTS) if names[-len(name):] == name), None)
    if name is None or is_below or not is_linked(link):
        return None
    return LEADS_OUT.format(name='/'.join(name), place=Path(os.path.realpath(link)).as_posix())


def read_own(path: Path) -> bytes:
    """The file at `path` where a chat may have put anything: a regular file with this one name, no link followed, no
    pipe waited on. FileNotFoundError: nothing is there; another OSError: it is not such a file, or cannot be read."""
    with open(_opened(str(path)), 'rb') as file:
        info = os.fstat(file.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, 'st_file_attributes', 0) & REPARSE_POINT):
            raise OSError(f'{path.name} is no plain file of its own')
        content = file.read(OWN_BYTES_MOST + 1)  # not by st_size: it may grow after the look
        if len(content) > OWN_BYTES_MOST:
            raise OSError(f'{path.name} is too large')
        return content


def _opened(path: str) -> int:
    if sys.platform != 'win32':
        return os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    import ctypes  # os.open follows a link here, a network path with the user's name too
    import msvcrt
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    create = kernel32.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                       wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    handle = create(path, GENERIC_READ, SHARE_ALL, None, OPEN_EXISTING, OPEN_REPARSE_POINT, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    return msvcrt.open_osfhandle(handle, os.O_RDONLY)


def leads_out(top: Path, path: Path) -> Path | None:
    """The first part of `path`, which lies below `top`, that links out of `top` or cannot be looked at."""
    part = top
    for name in path.relative_to(top).parts:
        part = part / name
        try:
            if not is_link(os.lstat(part)):
                continue
        except FileNotFoundError:
            return None
        except OSError:
            return part
        real_top, real = (Path(os.path.normcase(os.path.realpath(place))) for place in (top, part))
        if real_top not in real.parents:
            return part
    return None


def leaves_project(folder: Path) -> Path | None:
    """`.claude` or `folder` right below it, where it links out of the project or cannot be looked at."""
    return leads_out(folder.parent.parent, folder)


def linked_folder(folder: Path) -> Path | None:
    """The first folder below session-roles, down to `folder` itself, that is a link or cannot be looked at; before
    them leaves_project's. None: each is Sinter's own or not there yet, or `folder` lies elsewhere. It can change after
    this look: a caller that deletes also takes only names Sinter gives."""
    parts = folder.parts
    names = [os.path.normcase(part) for part in parts]
    start = next((at for at in range(len(names) - 1, 0, -1) if (names[at - 1], names[at]) == ROLES_PARTS), None)
    if start is None:
        return None
    if (link := leaves_project(Path(*parts[:start + 1]))) is not None:
        return link
    for end in range(start + 2, len(parts) + 1):
        part = Path(*parts[:end])
        try:
            if is_link(os.lstat(part)):
                return part
        except FileNotFoundError:
            continue
        except OSError:
            return part
    return None


def linked_entry(roles: Path, passed: Collection[str]) -> Path | None:
    """leaves_project's, else a link among session-roles' files and folders, `passed` the names at its top left to
    others. Shallow entries first; past ENTRIES_MOST it stops looking: linked_folder still guards each write."""
    if (link := leaves_project(roles)) is not None:
        return link
    folders, looked = [(roles, 1)], 0
    for folder, depth in folders:  # grows as it goes
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if depth == 1 and entry.name in passed:
                        continue
                    looked += 1
                    if looked > ENTRIES_MOST:
                        return None
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:  # a temporary file, gone meanwhile
                        continue
                    if is_link(info):
                        return Path(entry.path)
                    if depth < DEEPEST and stat.S_ISDIR(info.st_mode):
                        folders.append((Path(entry.path), depth + 1))
        except OSError:  # gone, or not ours to read: whoever opens a file in it says so
            continue
    return None
