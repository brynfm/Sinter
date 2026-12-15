"""`status` line: how far main has moved past the last passed full run (the full tier runs once per push batch)."""
from __future__ import annotations

import subprocess
from pathlib import Path

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
GIT_SECONDS = 20


def due_line(root: Path, head: str | None) -> str | None:
    """`full pass due: <n> commits on main since <sha>`; None without a head, an unknown sha, no main, or n == 0."""
    if not head:
        return None
    try:
        done = subprocess.run(['git', 'rev-list', '--count', f'{head}..main'], cwd=root, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=GIT_SECONDS, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    count = int(done.stdout) if done.returncode == 0 and done.stdout.strip().isdigit() else 0
    if count == 0:
        return None
    return f'full pass due: {count} commit{"" if count == 1 else "s"} on main since {head[:12]}'
