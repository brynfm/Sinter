"""One desktop notice from Python, by the three commands of the coordinator mod (mods/coordinator/hooks/toast.ts). The words go
in the environment or as arguments of their own, never into a command's text; the program by its full path, started outside the
project: one of its name laid there would run as the user. Part of sessions.py."""
from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from program_lookup import find_program, windows_system
from sessions_base import NO_WINDOW

SCRIPT = Path(__file__).with_name('toast.ps1')  # the mod's own file, installed beside this one (includes.json)
MAC = '/usr/bin/osascript'


def command(title: str, text: str, env: Mapping[str, str]) -> tuple[list[str], dict[str, str]] | None:
    """The program with its arguments, and what the environment gains; None: nothing here can show one."""
    if sys.platform == 'win32':
        shell = os.path.join(windows_system(), 'WindowsPowerShell', 'v1.0', 'powershell.exe')
        return ([shell, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-File', str(SCRIPT)],
                {'CLAUDE_TOAST_TITLE': title, 'CLAUDE_TOAST_TEXT': text}) if SCRIPT.is_file() else None
    if sys.platform == 'darwin':
        return [MAC, '-e', 'on run argv', '-e', 'display notification (item 2 of argv) with title (item 1 of argv)',
                '-e', 'end run', '--', title, text], {}
    program = find_program('notify-send') if env.get('DISPLAY') or env.get('WAYLAND_DISPLAY') else None
    return ([program, '--', title, text], {}) if program is not None else None


def show(title: str, text: str, env: Mapping[str, str]) -> bool:
    """Started and not waited for: whether a program took it (tests: a seam)."""
    found = command(title, text, env)
    if found is None:
        return False
    argv, more = found
    options: dict = {'creationflags': NO_WINDOW} if sys.platform == 'win32' else {'start_new_session': True}
    try:
        subprocess.Popen(argv, env={**env, **more}, cwd=os.path.dirname(argv[0]), stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, **options)
    except OSError:
        return False
    return True
