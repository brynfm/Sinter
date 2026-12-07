"""Rehearsal seam (spec install-from-link, Rehearsal / Confinement host mode): a rehearsal stage fakes doctor's drive
list, nothing else. Honoured only when every condition holds: env stage `<S>` set; `<S>` directly under the fixed
parent; `<S>/.sinter-rehearsal` holds the env nonce; home == `<S>/home dir`. Any miss -> None (ignored). A seam only
fakes, never grants. No editor seam: the fake home has no editor list, so the extension step skips by itself.
"""
import os
import sys
from pathlib import Path
from typing import Mapping

MARKER = '.sinter-rehearsal'
PARENT_NAME = 'sinter-rehearsal'
HOME_NAME = 'home dir'
ENV_STAGE = 'SINTER_REHEARSAL'
ENV_NONCE = 'SINTER_REHEARSAL_NONCE'
DRIVES_NAME = 'drives'


def rehearsal_parent(platform: str = sys.platform) -> Path | None:
    """The system drive's fixed parent folder; never from env. None off Windows or when the system call fails: a
    doctor run must never crash on it."""
    if platform != 'win32':
        return None
    try:
        import ctypes
        buffer = ctypes.create_unicode_buffer(260)
        length = getattr(ctypes, 'windll').kernel32.GetSystemWindowsDirectoryW(buffer, len(buffer))
    except (ImportError, AttributeError, OSError, ValueError):
        return None
    if not 0 < length < len(buffer):
        return None
    drive = os.path.splitdrive(buffer.value)[0]
    return Path(drive + '\\') / PARENT_NAME if drive else None


def _same(first: Path, second: Path) -> bool:
    return os.path.normcase(str(first)) == os.path.normcase(str(second))


def _marker_text(stage: Path) -> str | None:
    try:
        return (stage / MARKER).read_text(encoding='utf-8').strip()
    except (OSError, UnicodeError, ValueError):  # ValueError: NUL in the env-given stage
        return None


def stage_root(env: Mapping[str, str], home: Path, parent: Path | None = None) -> Path | None:
    """`<S>` when the seam is honoured, else None. No stage in env -> None before any ctypes or filesystem call."""
    value = env.get(ENV_STAGE)
    if not value:
        return None
    if parent is None:
        parent = rehearsal_parent()
        if parent is None:
            return None
    stage = Path(value)
    if stage.name in ('', '.', '..') or not _same(stage.parent, parent):  # textual check: `<parent>/..` would pass
        return None
    nonce = env.get(ENV_NONCE)
    if not nonce or _marker_text(stage) != nonce:
        return None
    return stage if _same(home, stage / HOME_NAME) else None


def fake_drives(stage: Path) -> list[Path]:
    """The fake drive roots: sorted folders in `<S>/drives`."""
    try:
        return sorted(entry for entry in (stage / DRIVES_NAME).iterdir() if entry.is_dir())
    except OSError:
        return []
