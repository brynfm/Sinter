"""background (j291): a session parked on its own background work (a run_in_background shell, a background agent, a
Monitor) is working. Claude Code's Stop hook input lists the tasks still running (`background_tasks`, 2.1.332);
`background --hook` saves its count per conversation; `background_running` trusts it only for the idle period that
Stop began, and BACKGROUND_BUSY_MINUTES at most. Claude Code's record stays as read: a background run keeps no cache
warm. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from sessions_base import (AGREEMENT, BACKGROUND_BUSY_MINUTES, config_root, FILES_DIR, load_records, _parse_moment,
                           Record, RecordsUnavailable, SESSION_ID, _stamp, STOP_SLACK_SECONDS, this_machine_stamp)
from sessions_files import project_root, write_atomic

if TYPE_CHECKING:  # annotations only: sessions_directory imports this module
    from sessions_directory import Row

BACKGROUND_DIR = FILES_DIR / 'background'  # `<session id>.json` = {running, at}; a stale one is harmless (the tie)


def hook_main(env: Mapping[str, str] | None = None, now: datetime | None = None) -> int:
    """`background --hook` from sessions.py before its other parts load (review m8: Stop runs at every turn end, in
    every project). Exit 0 and silent whatever fails: a Stop hook's non-zero exit or stdout reaches Claude Code."""
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            env = os.environ if env is None else env
            run_background_hook(config_root(env), env, sys.stdin.buffer.read().decode('utf-8-sig', 'replace'),
                                now or datetime.now(timezone.utc))
    except BaseException:  # noqa: B036 - a broken save never blocks a turn end
        pass
    return 0


def run_background_hook(root: Path, env: Mapping[str, str], text: str, now: datetime) -> int:
    """`background --hook`, Claude Code's Stop hook: saves how many background tasks the ending turn left running, 0
    included (the list it replaces is over). Session and project from the hook input (its env may lack the session
    id). Silent: Claude Code reads a Stop hook's stdout. Another event, a bad id, a project not set up, no list or bad
    input: saves nothing. None running: its file goes (missing reads as 0). A write failure is the hook runner's
    (sessions.py `_hook_main`: exit 0, nothing said)."""
    try:
        hook = json.loads(text)
    except ValueError:
        return 0
    if not isinstance(hook, dict) or hook.get('hook_event_name') != 'Stop':
        return 0
    session_id, cwd, tasks = hook.get('session_id'), hook.get('cwd'), hook.get('background_tasks')
    if not (isinstance(session_id, str) and SESSION_ID.fullmatch(session_id) and isinstance(cwd, str) and cwd
            and isinstance(tasks, list)):
        return 0
    project = _project(root, env, session_id, cwd)
    if not (project / AGREEMENT).is_file():
        return 0
    path = project / BACKGROUND_DIR / f'{session_id}.json'
    if tasks:
        write_atomic(path, json.dumps({'running': len(tasks), 'at': _stamp(now)}))
    else:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
    return 0


def _project(root: Path, env: Mapping[str, str], session_id: str, cwd: str) -> Path:
    """The project the board reads this session under (review I1): its record's start folder, as build_directory
    reads it (a `cd` never moves it), found by the hook's session id, else by the process env names; else
    CLAUDE_PROJECT_DIR; else the hook's cwd."""
    try:
        records = load_records(root, this_machine_stamp(root, env)[0])[0]
    except RecordsUnavailable:
        records = []
    pid = env.get('CLAUDE_PID', '')
    record = (next((each for each in records if each.session_id == session_id), None)
              or next((each for each in records if str(each.pid) == pid), None))
    if record is not None and record.cwd:
        return project_root(Path(record.cwd))
    return project_root(Path(env.get('CLAUDE_PROJECT_DIR') or cwd))


def background_running(record: Record, project: Path, now: datetime) -> int:
    """The background tasks a session's last Stop left running, while that list describes its idle period now: its
    record idle since a moment the save came at or after (STOP_SLACK_SECONDS either way: which Claude Code writes
    first is not known), under BACKGROUND_BUSY_MINUTES ago; else 0. Its file is read only then."""
    since = record.status_updated_at
    if record.status != 'idle' or since is None or now - since >= timedelta(minutes=BACKGROUND_BUSY_MINUTES):
        return 0
    try:
        saved = json.loads((project / BACKGROUND_DIR / f'{record.session_id}.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return 0
    running = saved.get('running') if isinstance(saved, dict) else None
    at = _parse_moment(saved.get('at')) if isinstance(saved, dict) else None
    if not isinstance(running, int) or isinstance(running, bool) or at is None:
        return 0
    return max(running, 0) if at >= since - timedelta(seconds=STOP_SLACK_SECONDS) else 0


def is_working(row: Row) -> bool:
    """A turn running, or idle on its own background work (j291). Agents at work: `Directory.agents`, read apart."""
    return row.background > 0 or (row.record is not None and row.record.status == 'busy')
