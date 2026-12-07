"""User-only ACL (plan Task 10, ledger F3): one helper for stage folders and the token file. Windows tools by absolute
System32 path (never PATH); `run` and `env` injected, so tests fake both on any host. Off win32: no-op.
"""
from __future__ import annotations

import csv
import io
import ntpath
import subprocess
import sys
from pathlib import Path
from typing import Callable, Mapping

Run = Callable[..., subprocess.CompletedProcess]
TOOL_SECONDS = 60  # whoami, icacls, the owner read: seconds before a call counts as hung


class AclError(RuntimeError):
    """whoami or icacls failed: the caller must not go on with an unrestricted path."""


def system32_tool(env: Mapping[str, str], *parts: str) -> str:
    """`<SystemRoot>\\System32\\<parts>`; no SystemRoot -> AclError (never a bare name PATH could resolve)."""
    system_root = env.get('SystemRoot') or env.get('SYSTEMROOT')
    if not system_root:
        raise AclError('SystemRoot not set: cannot find System32 tools')
    return ntpath.join(system_root, 'System32', *parts)


def _run_tool(run: Run, argv: list[str]) -> subprocess.CompletedProcess:
    """Ledger T10: a hung tool cannot hold the rehearsal; its timeout -> AclError."""
    try:
        return run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=TOOL_SECONDS)
    except subprocess.TimeoutExpired:
        raise AclError(f'{ntpath.basename(argv[0])} timed out after {TOOL_SECONDS} s') from None


def _whoami_row(run: Run, env: Mapping[str, str]) -> tuple[str, str]:
    """(user name, SID) from `whoami /user /fo csv /nh`; any failure raises."""
    argv = [system32_tool(env, 'whoami.exe'), '/user', '/fo', 'csv', '/nh']
    result = _run_tool(run, argv)
    if result.returncode != 0:
        raise AclError(f'whoami exited {result.returncode}')
    rows = [row for row in csv.reader(io.StringIO(result.stdout or '')) if row]
    if not rows or len(rows[0]) < 2:
        raise AclError('whoami printed no user row')
    name, sid = rows[0][0].strip(), rows[0][-1].strip()
    if not name or not sid.startswith('S-1-'):
        raise AclError('whoami printed no SID')
    return name, sid


def user_sid(run: Run, env: Mapping[str, str]) -> str:
    return _whoami_row(run, env)[1]


def user_name(run: Run, env: Mapping[str, str]) -> str:
    """`DOMAIN\\user` as whoami prints it."""
    return _whoami_row(run, env)[0]


def restrict_to_user(path: Path, run: Run, env: Mapping[str, str], platform: str = sys.platform,
                     folder: bool = True) -> None:
    """Inherited ACEs dropped, full control for the current user only (folder: inherited by children)."""
    if platform != 'win32':
        return
    sid = user_sid(run, env)
    grant = f'*{sid}:(OI)(CI)F' if folder else f'*{sid}:F'
    argv = [system32_tool(env, 'icacls.exe'), str(path), '/inheritance:r', '/grant:r', grant]
    result = _run_tool(run, argv)
    if result.returncode != 0:
        raise AclError(f'icacls exited {result.returncode} on {path}: {(result.stderr or "").strip()}')
