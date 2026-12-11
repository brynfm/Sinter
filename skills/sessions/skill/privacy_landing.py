"""Landing's privacy scan (j277 T8; spec D8(3), I2, I8; plan PF5): a clone or lane tree runs none of the project's
hooks, so a landing scans each incoming commit itself (lines, message, paths, author + committer) in a privacy-mode
project. Kept beside `git hook run` (commit-msg, every project), never instead of it.

privacy.json absent or `mode` false -> None, nothing else loaded: the privacy modules are imported only once a
privacy.json is there. Any failure in a mode-on (or unreadable-config) repo refuses (fail closed): an unreadable
privacy.json cannot say mode is off, so it refuses even where mode was off (as P8's hooks; T8 M4). Output holds no
list entry, run-time term, identity value or key (D20): masked path, line, kind, `U<n>`/`P<n>`."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from outside_hook_privacy import CONFIG  # the guard's module: already loaded by sessions (sessions_claude_md)

SCAN_FAILED = 'privacy scan could not run: '  # starts the detail of a scan that failed (no content refusal)


def incoming_refusal(main: Path, before: str, tip: str) -> tuple[str, str] | None:
    """(commit, one-line masked detail) for the first incoming commit in `before..tip` the scanner blocks; (tip,
    reason) when the scan cannot run; None when mode is off, there is no privacy.json, or nothing blocks."""
    top = _top(main)
    if not os.path.lexists(top / CONFIG):
        return None
    scope = None
    try:
        from outside_hook_privacy import read_config
        from privacy_commits import WARNING_KINDS, git, mode_of, scan_commits, scope_of
        from privacy_config import real_identity
        from privacy_scan import shown
        if not mode_of(read_config(top)):
            return None
        scope = scope_of(top, os.environ)
        commits = git(top, 'rev-list', '--reverse', f'{before}..{tip}').decode('ascii').split()
        found = scan_commits(top, commits, real_identity(top), scope=scope)
    except Exception as error:  # fail closed: a mode-on landing never passes unscanned
        text = ' '.join(str(error).split()) or type(error).__name__
        return tip, SCAN_FAILED + (scope.mask(text) if scope is not None else _unmasked(error))
    blocking = list(dict.fromkeys(finding for finding in found if finding.kind not in WARNING_KINDS))
    if not blocking:
        return None
    first = blocking[0]
    commit = next((sha for sha in commits if first.path.startswith(sha[:12])), tip)  # label = commit[:12]
    more = f' (and {len(blocking) - 1} more)' if len(blocking) > 1 else ''
    return commit, f'privacy scan: {shown(first)}{more}'


def _unmasked(error: Exception) -> str:
    """No scope to mask with (D20, final-d N1): a list problem as its path from home and its fix, else the type."""
    from privacy_scan import ListsProblem
    if isinstance(error, ListsProblem):
        from sessions_privacy_report import home_shown
        return f'{home_shown(error.path, os.environ)}: {error.fix}'
    return type(error).__name__


def _top(main: Path) -> Path:
    """The repo's top level (scan_commits reads paths and privacy.json there); `main` itself when git cannot say."""
    try:
        ran = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=main, capture_output=True)
    except OSError:
        return Path(main)
    answer = ran.stdout.decode('utf-8', 'replace').strip()
    return Path(answer) if ran.returncode == 0 and answer else Path(main)
