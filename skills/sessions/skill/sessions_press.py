"""Whether Sinter's own VS Code extension started this very process after the user's press. Whoever takes the coordinator's
seat may push, so every doubt is a reason. Windows alone: nowhere else was the chain of programs measured.
Not stopped: a program with the user's own rights that sets out to forge it (an extension in the user's folder, a development
window opened in a VS Code that runs, a chosen parent, code of the project inside the proven Python by PYTHONPATH of a workspace
MCP entry); a project file whose task runs VS Code's commands, the seat's and the one that accepts a list or a notification:
whoever can have a task run can run any program with the user's rights anyway. Not checked: a VS Code set to draw its own dialogs
(`window.dialogStyle` custom), whose question before the seat moves a command might answer. Part of sessions.py, one module per
area."""
from __future__ import annotations

import os
import stat
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

import outside_hook_privacy as privacy
import role_identity as identity
import sessions_seat_start as starts
from sessions_base import Refusal

PLATFORM = sys.platform
SCRIPT = Path(__file__).resolve().with_name('sessions.py')
PRESS_LINE_SECONDS = 5
LINE_MAX = 200  # characters: longer than any line a press writes
OTHER_PLACES = ('VSCODE_EXTENSIONS', 'VSCODE_PORTABLE', 'VSCODE_APPDATA')  # each names another folder with no argument
ROAMING = '{3EB685DB-65F9-4CF6-A03A-E3EF65729F3D}'
# By place: a script run by VS Code's program as plain node can carry the marks, never the first two arguments
HOST_PLACE = ('--type=utility', '--utility-sub-type=node.mojom.NodeService')
HOST_MARKS = ('--dns-result-order=ipv4first', '--experimental-network-inspection')
HOST_PORT = '--inspect-port=0'  # a debug port of the user's stands in its place
DATA_FOLDER = '--user-data-dir='
MAIN_REFUSED = ('type=', 'extensiondevelopmentpath', 'extensiontestspath', 'extensions-dir', 'builtin-extensions-dir', 'user-data-dir',
                'remote-debugging-port', 'remote-debugging-pipe', 'inspect')
SHELLS = ('cmd', 'powershell', 'pwsh', 'bash', 'sh', 'zsh', 'fish', 'nu', 'wsl')
PIPE_ENDED = (109, 233)  # ERROR_BROKEN_PIPE, ERROR_PIPE_NOT_CONNECTED: the writer is gone and all is read

NOT_HERE_YET = 'this works on Windows only for now'
A_CHAT = 'a chat, or a program a chat started, runs it'
OTHER_VS_CODE = 'VS Code runs with settings or extensions from another folder'
OTHER_COMMAND = "it was not started the way Sinter's extension starts it"
NOT_VS_CODE = "Sinter's extension in VS Code did not start it"
OWN_OPTIONS = 'VS Code was started with options that change its extensions or settings, or let another program work it'
FROM_A_SHELL = 'VS Code was started from a chat or a command line that is still open'
CANNOT_SEE = 'Sinter cannot see which programs run here'
CANNOT_SPLIT = 'Sinter cannot read how VS Code was started (close it and open it from the Start menu)'
UNKNOWN_ABOVE = 'Sinter cannot see what started VS Code (sign out of Windows and in again)'
CHANGED = 'the programs around it changed while Sinter looked'
NO_LINE = 'no press came with it'


def why_not_pressed(env: Mapping[str, str], line: str | None) -> str | None:
    """None: proven. `line`: what the extension writes to standard input for this one press, as a project file can name a
    program but not what is written to it; None: all but that is asked, which shows whether a press could be proven."""
    if PLATFORM != 'win32':
        return NOT_HERE_YET
    from sessions_directory import _terminal_only  # call time: it loads the listing
    try:
        # No process list: the parents alone decide, and the program that lists them would read the press's line first
        _terminal_only(env, lambda: None, can_ask=False)
    except Refusal:
        return A_CHAT if identity.read_walk() else CANNOT_SEE
    if any(name.upper() in OTHER_PLACES for name in env):
        return OTHER_VS_CODE
    why = why_not_by_extension(os.getpid(), sys.orig_argv[1:], SCRIPT)
    if why is not None or line is None:
        return why
    try:
        return None if written(0, PRESS_LINE_SECONDS) == f'{line}\n'.encode() else NO_LINE
    except (OSError, ValueError):
        return NO_LINE


def why_not_by_extension(pid: int, words: Sequence[str], script: Path = SCRIPT) -> str | None:
    """Whether VS Code's extension host started process `pid`, whose arguments after its program are `words`."""
    try:
        return _judged(pid, tuple(words), script)
    except Exception:  # noqa: BLE001 - what cannot be read proves nothing
        return CANNOT_SEE


def _judged(pid: int, words: tuple[str, ...], script: Path) -> str | None:
    if not words or not _is_file(words[0], script):
        return OTHER_COMMAND
    table = identity._windows_table()  # before the walk: a parent that ends meanwhile still counts as listed
    walk = identity.read_walk(pid)
    if not walk:
        return CANNOT_SEE
    above = walk[1:]
    if above and starts._runs(above[0], *starts.own_pythons(pid)):  # one launcher, of this very command
        if _arguments(above[0])[1:] != words:
            return OTHER_COMMAND
        above = above[1:]
    if len(above) < 2:
        return NOT_VS_CODE
    host, main = above[:2]
    if (why := _why_no_extension_host(host)) is not None:
        return why
    if not starts._runs(main, starts._real(starts.program_file(host.pid))):
        return NOT_VS_CODE
    given = identity._windows_arguments(_command(main))
    if given is None:  # `Code.exe "D:\"`: Explorer's own way to open a drive
        return CANNOT_SPLIT
    if any(_option(each).startswith(MAIN_REFUSED) for each in given[1:]):
        return OWN_OPTIONS
    if any(identity.marker(row) is not None or identity._short_name(row.name) in SHELLS for row in above[2:]):
        return FROM_A_SHELL
    if not _is_top(walk[-1], table):
        return UNKNOWN_ABOVE
    return None if identity.read_walk(pid) == walk else CHANGED


def _is_file(given: str, file: Path) -> bool:
    try:
        return starts._same(starts._real(given), starts._real(str(file)))
    except (OSError, ValueError):
        return False


def _command(row: identity.Proc) -> str:
    found = identity._windows_process(row.pid, True)
    if found is None or found[0] != row.created:
        raise OSError(f'process {row.pid} cannot be read')
    return found[1]


def _arguments(row: identity.Proc) -> tuple[str, ...]:
    arguments = identity._windows_arguments(_command(row))
    if arguments is None:
        raise ValueError(f'the arguments of process {row.pid} read two ways')
    return arguments


def _option(argument: str) -> str:
    """The option's name as loosely as any reader of it takes it; '' for no option."""
    return argument.lstrip('-/').casefold().replace('_', '-') if argument.startswith(('-', '/')) else ''


def _why_no_extension_host(row: identity.Proc) -> str | None:
    arguments, raw = _arguments(row), identity._raw_tokens(_command(row), 3)
    if raw is None or raw[0] != list(arguments[:3]) or arguments[1:3] != HOST_PLACE:
        return NOT_VS_CODE
    rest = arguments[3:]
    options = [_option(each) for each in rest]
    folders = [each for each, option in zip(rest, options) if option.startswith('user-data-dir')]
    if not all(mark in rest for mark in HOST_MARKS):
        return NOT_VS_CODE
    if any(option.startswith(('inspect', 'expose-gc')) for each, option in zip(rest, options) if each != HOST_PORT):
        return OWN_OPTIONS
    if HOST_PORT not in rest or len(folders) != 1 or not folders[0].startswith(DATA_FOLDER):
        return NOT_VS_CODE
    holds_data = os.path.dirname(starts._real(folders[0].removeprefix(DATA_FOLDER)))
    return None if starts._same(holds_data, starts._real(str(privacy.KNOWN_FOLDER(ROAMING)))) else OTHER_VS_CODE


def _is_top(last: identity.Proc, table: Mapping[int, tuple[int, str]]) -> bool:
    """The walk ends alike at a parent that is gone and at one it may not open. A listed one younger than its child has only
    taken the number of the one that is gone."""
    if last.parent not in table:
        return True
    found = identity._windows_process(last.parent, False)
    return found is not None and found[0] > last.created


def written(source: int, seconds: float) -> bytes | None:
    """All that was written to pipe `source` until its end; None: no pipe, too long, or not ended in time. It never waits in a
    read, which nothing could stop."""
    if not stat.S_ISFIFO(os.fstat(source).st_mode):
        return None
    until, given = time.monotonic() + seconds, b''
    while len(given) <= LINE_MAX and time.monotonic() < until:
        ready = _ready(source)
        if ready is None:
            return given
        if ready:
            given += os.read(source, min(ready, LINE_MAX + 1))
        else:
            time.sleep(0.01)
    return None


def _ready(source: int) -> int | None:
    """How many bytes wait in the pipe; None: it has ended."""
    import ctypes
    import msvcrt
    from ctypes import wintypes
    kernel = identity._kernel32()
    kernel.PeekNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                     ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    waiting = wintypes.DWORD()
    handle = msvcrt.get_osfhandle(source)  # type: ignore[attr-defined,unused-ignore]
    if kernel.PeekNamedPipe(handle, None, 0, None, ctypes.byref(waiting), None):
        return int(waiting.value)
    if ctypes.get_last_error() in PIPE_ENDED:  # type: ignore[attr-defined,unused-ignore]
        return None
    raise OSError('standard input cannot be read')
