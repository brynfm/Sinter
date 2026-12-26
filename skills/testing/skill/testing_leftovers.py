"""The temp folder a target's last run left. pytest empties --basetemp before its first test: half a minute for a large
one. It is renamed aside instead, and deleted once the target has run: by a program of its own, at idle priority, one at
a time on this machine. Until then the disk holds a target's old folder and its new one. Only names made here, each by
its exact path, never through a link."""
from __future__ import annotations

import contextlib
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Sequence

from testing_fold import one_at_a_time

ASIDE = re.compile(r'(.+)\.old-[0-9]+-[0-9]+')
LOCK = 'deleting.lock'  # in the folder that holds every project's test folders
WAIT_SECONDS = 1800.0   # behind other deletions; then the target's next run takes the folder along
ASK_SECONDS = 0.5       # between two tries for the lock
MOST_ASIDE = 3          # of one target: more = deletions do not get done here, and pytest empties the folder as before
# CREATE_NO_WINDOW, CREATE_NEW_PROCESS_GROUP, IDLE_PRIORITY_CLASS. Not DETACHED_PROCESS: the python.exe of a virtual
# environment starts the real one, which would then open a console window.
BEHIND = 0x08000000 | 0x00000200 | 0x00000040
BACKGROUND = 0x00100000  # PROCESS_MODE_BACKGROUND_BEGIN: disk and memory step back too, not the processor alone
NICE = 19


def _is_link(info: os.stat_result) -> bool:
    """A symlink, or on Windows any reparse point (junctions too): Python 3.10 and 3.11 have no is_junction."""
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & 0x400)


def _real_folder(path: str) -> bool:
    """A folder, and neither it nor the two above (project, all test folders) a link: a path inside leads nowhere else."""
    try:
        return all(stat.S_ISDIR(info.st_mode) and not _is_link(info) for info in map(
            os.lstat, (path, os.path.dirname(path), os.path.dirname(os.path.dirname(path)))))
    except OSError:
        return False


def set_aside(folder: Path) -> list[Path]:
    """`folder` renamed, and what a stopped deletion of it left: to delete once the target has run. The caller holds the
    target's lock. A link, or a folder a program still uses, stays: pytest empties it as before. Never in a Pi run,
    whose runner would wait for the deletion."""
    if os.environ.get('SINTER_PI_RUN'):
        return []
    try:
        names = os.listdir(folder.parent)
    except OSError:
        return []
    aside = [folder.parent / name for name in names if (found := ASIDE.fullmatch(name)) and found[1] == folder.name]
    if len(aside) < MOST_ASIDE and _real_folder(str(folder)):
        with contextlib.suppress(OSError):
            aside.append(folder.rename(folder.with_name(f'{folder.name}.old-{os.getpid()}-{time.time_ns()}')))
    return aside[:MOST_ASIDE]


def delete_behind(folders: Sequence[Path]) -> None:
    """Starts their deletion and returns. Not started: the target's next run takes them along."""
    if not folders:
        return
    top = folders[0].parent.parent
    how: dict[str, Any] = {'creationflags': BEHIND} if os.name == 'nt' else {'start_new_session': True}
    with contextlib.suppress(OSError):  # cwd: a worktree must stay removable meanwhile
        subprocess.Popen([sys.executable, '-B', __file__, str(top), *map(str, folders)], cwd=top, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **how)


def _remove_one(path: str, remove: Callable[[str], None], link: bool = False) -> None:
    try:
        remove(path)
    except PermissionError:
        if os.name == 'nt' and not link:  # git's objects are read-only; chmod could follow a link
            with contextlib.suppress(OSError):
                os.chmod(path, stat.S_IWRITE)
                remove(path)
    except OSError:
        pass


def _long(folder: str) -> str:
    """The form Windows takes past 260 characters, which test folders pass."""
    path = os.path.abspath(folder)
    if os.name != 'nt' or path.startswith('\\\\?\\'):
        return path
    return '\\\\?\\UNC\\' + path[2:] if path.startswith('\\\\') else '\\\\?\\' + path


def delete(folder: str) -> None:
    """The folder and all in it; a link goes itself, what it points to stays. What cannot go stays for the next time."""
    if not ASIDE.fullmatch(os.path.basename(folder)) or not _real_folder(folder):
        return
    waiting, folders = [_long(folder)], []
    while waiting:
        folders.append(waiting.pop())
        try:
            if os.name != 'nt':  # what is in a read-only folder cannot go; a real folder, seen just before
                os.chmod(folders[-1], stat.S_IRWXU)
            with os.scandir(folders[-1]) as entries:
                for entry in entries:
                    info = entry.stat(follow_symlinks=False)
                    link = _is_link(info)
                    if stat.S_ISDIR(info.st_mode) and not link:
                        waiting.append(entry.path)
                    else:
                        _remove_one(entry.path, os.unlink, link)  # Windows: takes a junction or a folder link away too
        except OSError:
            continue
    for path in reversed(folders):
        _remove_one(path, os.rmdir)


def main(argv: Sequence[str]) -> int:
    if sys.platform == 'win32':
        import ctypes
        kernel = ctypes.WinDLL('kernel32')
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.SetPriorityClass(ctypes.c_void_p(kernel.GetCurrentProcess()), BACKGROUND)
    else:
        os.nice(NICE)
    with one_at_a_time(Path(argv[0]) / LOCK, WAIT_SECONDS, ASK_SECONDS) as mine:
        if mine is not False:
            for folder in argv[1:]:
                delete(folder)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
