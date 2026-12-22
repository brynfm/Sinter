"""Code-shape gate on a job's own close: asks the installed `testing.py shape --job j<N>` in the repository and
refuses the close while it reports a FAIL. Asked from sessions.py's _main before the command's write transaction
opens (one command = one transaction, so a handler would hold the lock while it waits): read-only, no lock held.
A broken or missing checker never blocks: no map, no script, exit 2, a timeout or an error -> a `not checked` line.

Not asked: `--handed-to` closes (design-only; its build job is checked), drop, reopen, keep, --merge, folded jobs
closed with their parent, and automatic closes (queue and external marks, triage, owner changes): none is the job's
own close."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import sessions_store as store
from sessions_base import JOB_HANDLE, NO_WINDOW, Refusal, config_root
from sessions_directory import Caller, _mine, _session_caller
from sessions_files import SessionFile, _own_key, _reading, load_session_files, project_root
from sessions_work import _job_words

SHAPE_TIMEOUT_SECONDS = 30
MAP = Path('.claude') / 'tests.json'
STAYS_OPEN = "j{number} stays open: trim, move history to the commit message, or exempt with a reason (the map owner's OK)"


def refusal(job_number: int, cwd: Path, env: Mapping[str, str]) -> tuple[str | None, list[str]]:
    """(refusal text or None, lines to print) from `shape --job j<N>` in cwd's repository."""
    root = project_root(cwd)
    script = config_root(env) / 'skills' / 'testing' / 'testing.py'
    if not (root / MAP).is_file() or not script.is_file():
        return None, []
    try:
        proc = subprocess.run([sys.executable, str(script), 'shape', '--job', f'j{job_number}'], cwd=root,
                              env={**os.environ, **env, 'PYTHONIOENCODING': 'utf-8'}, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=SHAPE_TIMEOUT_SECONDS,
                              creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except subprocess.TimeoutExpired:
        return None, [f'code shape: not checked (no answer in {SHAPE_TIMEOUT_SECONDS} s)']
    except (OSError, ValueError) as error:
        return None, [f'code shape: not checked ({error})']
    lines = proc.stdout.splitlines()
    fails = [line for line in lines if line.startswith('FAIL ')]
    if proc.returncode == 1 and fails:  # exit 1 with no FAIL line = a crash (Python exits 1): not checked
        return '\n'.join(fails + [STAYS_OPEN.format(number=job_number)]), []
    if proc.returncode == 0:
        return None, [line for line in lines if line.startswith(('WARN ', 'not measured', 'code shape: not measured'))]
    why = (proc.stderr.strip().splitlines() or [f'exit {proc.returncode}'])[-1]
    return None, [f'code shape: not checked ({why})']


def check_own_close(caller: Caller, mine: SessionFile | None, number: int | None, env: Mapping[str, str]) -> None:
    """The caller's open job (`number`, else its current one) asks `refusal`; a refusal raises Refusal, WARN lines
    print. Not the caller's, no such job or closed: nothing asked, the handler's own checks answer."""
    try:
        with _reading(caller.root) as conn:  # outside a command's scope: its own read transaction, released here
            if conn is None:
                return
            key = _own_key(conn, caller, mine, make=False)
            found = (None if key is None else store.current_job(conn, key) if number is None
                     else store.job(conn, number))
    except Exception:  # noqa: BLE001 - an unreadable database is the handler's to report; the gate never blocks
        return
    if found is None or found['closed_at'] is not None or found['owner'] != key:
        return
    text, lines = refusal(found['id'], Path.cwd(), env)
    for line in lines:
        print(line)
    if text is not None:
        raise Refusal(text)


JOB_CHANGES = ('stage', 'title', 'merge', 'event_file', 'project', 'phase', 'after', 'agent_seen', 'why', 'replaces',
               'because', 'owner', 'handed_to')   # any given: not a plain close (refused or another change)
JOB_SWITCHES = ('not_repeat', 'unfold', 'keep_current', 'for_owner', 'to_triage', 'refold')


def _closing(args: argparse.Namespace) -> tuple[bool, int | None]:
    """(a job's own close, the job it names or None for the current one)."""
    if args.command == 'job':
        if any(getattr(args, name, None) is not None for name in JOB_CHANGES) or any(
                getattr(args, name, False) for name in JOB_SWITCHES):
            return False, None
        try:
            handle, action, _ = _job_words(list(args.words))
        except Refusal:
            return False, None
        return action == 'done', handle
    if args.command == 'status' and args.job_done and args.handed_to is None:
        if args.job_done is True:
            return True, None
        match = JOB_HANDLE.fullmatch(str(args.job_done).strip())
        return match is not None, int(match.group(1)) if match else None
    if args.command == 'backlog' and args.action == 'done' and getattr(args, 'handed_to', None) is None:
        match = JOB_HANDLE.fullmatch(str(args.number).strip())   # the handler's own spelling (j<id>)
        return match is not None, int(match.group(1)) if match else None
    return False, None


def before_close(args: argparse.Namespace, root: Path, env: Mapping[str, str]) -> None:
    """`job [j<N>] done`, `status --job-done [j<N>]`, `backlog done j<N>` without --handed-to: the gate. Any other
    command, or a caller that cannot be told: nothing (the handler answers as before)."""
    closing, number = _closing(args)
    script = config_root(env) / 'skills' / 'testing' / 'testing.py'
    if not closing or not (project_root(Path.cwd()) / MAP).is_file() or not script.is_file():
        return   # nothing to ask: no caller lookup either
    try:
        caller = _session_caller(root, env, writes=False)
        mine, _ = _mine(caller, load_session_files(caller.root))
    except Exception:  # noqa: BLE001 - the handler reports a caller it cannot tell; the gate never blocks
        return
    check_own_close(caller, mine, number, env)
