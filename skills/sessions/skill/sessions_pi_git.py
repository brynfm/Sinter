"""Git for the Pi modules: git_start's way, the answer as text."""
from __future__ import annotations

import subprocess
from collections.abc import Mapping
from pathlib import Path

import git_start


def run(folder: Path | str, *args: str, seconds: float, env: Mapping[str, str] | None = None,
        own: bool = False) -> subprocess.CompletedProcess[str]:
    """git_start.git, UTF-8 with bad bytes replaced and line ends as \\n; what it raises passes through."""
    done = git_start.git(folder, *args, seconds=seconds, env=env, own=own)
    return subprocess.CompletedProcess(done.args, done.returncode, _text(done.stdout), _text(done.stderr))


def _text(raw: bytes) -> str:
    return raw.decode('utf-8', 'replace').replace('\r\n', '\n')
