"""The sandbox default for private Pi runs (j277 T19; decision d178, spec D22/D23): shipped before the Linux sandbox
probe (job j447), so the coded default is the probe's expected outcome: a sandboxed session cannot reach a private
run's folder, and `pi run --private` started from one is refused with the line for the user's own terminal."""
from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from collections.abc import Mapping
from pathlib import Path

import sessions_setup
from sessions_base import Refusal, config_root

PLATFORM = sys.platform  # the seam tests replace (refuse_sandboxed reads it per call)
SANDBOX_MARKER = 'SANDBOX_RUNTIME'  # set in Claude Code's sandboxed Bash (T1 spike (d); sessions_check reads it too)
SESSIONS_SCRIPT = Path(__file__).resolve().parent / 'sessions.py'
SANDBOXED = ('a private run started from a sandboxed session cannot reach its run folder: run it from your terminal: '
             '{line}')
RUN_FLAGS = (('--read-only', 'read_only'), ('--no-wait', 'no_wait'), ('--keep-up', 'keep_up'))


def _scope_files(env: Mapping[str, str], project: Path) -> list[Path]:
    """Every settings file that can set `sandbox.enabled`: managed (each folder's file and drop-ins), the user's,
    the server-managed cache beside it, the project's shared and local files."""
    files: list[Path] = []
    for folder in sessions_setup.managed_folders():
        files += sessions_setup.managed_files(folder)
    root = config_root(env)
    return [*files, root / 'settings.json', root / sessions_setup.REMOTE_SETTINGS,
            project / '.claude' / 'settings.json', project / '.claude' / 'settings.local.json']


def _enabled_in(path: Path) -> bool:
    """`sandbox.enabled` true in `path`; a file present but unreadable, not UTF-8 JSON or not an object counts as on
    (fail closed: the session may be sandboxed). Missing -> False."""
    if not os.path.lexists(path):
        return False
    try:
        data = json.loads(path.read_bytes().decode('utf-8'))
    except (OSError, ValueError):
        return True
    if not isinstance(data, dict):
        return True
    sandbox = data.get('sandbox')
    return isinstance(sandbox, dict) and sandbox.get('enabled') is True


def sandbox_on(env: Mapping[str, str], project: Path, platform: str = sys.platform) -> bool:
    """Whether a session here may run its Bash sandboxed. Windows: never (no sandbox there). Else T1's marker set,
    or `sandbox.enabled` true (or a scope file unreadable) in any scope."""
    if platform == 'win32':
        return False
    if env.get(SANDBOX_MARKER, '') not in ('', '0'):
        return True
    try:
        files = _scope_files(env, project)
    except OSError:  # a managed drop-in folder that cannot be listed
        return True
    return any(_enabled_in(path) for path in files)


def run_line(args: argparse.Namespace) -> str:
    """The `pi run --private` line the caller gave, rebuilt for a terminal (paths made absolute). --test and --resume
    never reach here: private runs refuse both first."""
    words = ['python3', str(SESSIONS_SCRIPT), 'pi', 'run', args.job, '--model', args.model, '--tier', args.tier,
             '--brief', os.path.abspath(args.brief), '--private', os.path.abspath(args.private), '--want', args.want]
    if args.out is not None:
        words += ['--out', os.path.abspath(args.out)]
    words += [flag for flag, name in RUN_FLAGS if getattr(args, name, False)]
    return shlex.join(words)


def refuse_sandboxed(env: Mapping[str, str], project: Path, args: argparse.Namespace) -> None:
    """`pi run --private`: sandbox on and the caller not the user's terminal (`_terminal_only` refuses) -> refused
    with SANDBOXED. From the terminal the check passes."""
    if not sandbox_on(env, project, PLATFORM):
        return
    import sessions_directory  # lazy: a large module; its process-list seam is read per call
    try:
        sessions_directory._terminal_only(env)
    except Refusal:
        raise Refusal(SANDBOXED.format(line=run_line(args))) from None
