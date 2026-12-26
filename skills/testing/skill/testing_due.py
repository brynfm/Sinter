"""`status` line: how far main has moved past the last passed full run (the full tier runs once per push batch)."""
from __future__ import annotations

import subprocess
from pathlib import Path

import git_start

GIT_SECONDS = 20


def due_line(root: Path, head: str | None) -> str | None:
    """`full pass due: <n> commits on main since <sha>`; None without a head, an unknown sha, no main, or n == 0."""
    if not head:
        return None
    try:
        done = git_start.git(root, 'rev-list', '--count', f'{head}..main', seconds=GIT_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return None
    count = int(done.stdout) if done.returncode == 0 and done.stdout.strip().isdigit() else 0
    if count == 0:
        return None
    return f'full pass due: {count} commit{"" if count == 1 else "s"} on main since {head[:12]}'
