"""Closed sessions of a folder: Claude Code conversations in its transcript folders that no running session holds.
Part of sessions.py, one module per area (j257). Read only; prints title, id, date, size, folder, never transcript text."""

from __future__ import annotations

import dataclasses
import json
import os
import re
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

import harness_table
from sessions_base import record_state, Refusal, State, SESSION_ID, SID_SHAPE
from sessions_transcript import read_title
from sessions_directory import find_caller
from sessions_files import load_session_files, project_root
from sessions_harness import default_shell, Item, render, table_refusal, UNWRITABLE_LINE

CLOSED_DAYS = 30  # fixed window, no flag
CWD_READ_BYTES = 262_144  # the first user line carries "cwd"; a line can be huge (pasted content), so bound the scan
CWD_NEEDLE = b'"cwd":"'
BYTES_PER_MB = 1_048_576
SECONDS_PER_DAY = 86_400
ID_NOT_USABLE = '(id not usable)'  # the table's id pattern refuses it: no resume line


@dataclasses.dataclass(frozen=True)
class ClosedSession:
    session_id: str
    title: str | None
    last_active: datetime
    size_bytes: int
    folder: str  # project_root(cwd) relative to the project, '/' separators; '' = the project itself
    run_in: str  # the cwd it started in, relative to the project: Claude Code resumes it only from there


def transcript_folder_name(folder: Path) -> str:
    """Claude Code's project-folder name: every character outside [A-Za-z0-9] -> '-'."""
    return re.sub(r'[^A-Za-z0-9]', '-', str(folder))


def transcript_cwd(path: Path) -> str | None:
    """The working folder a transcript recorded: first "cwd" string in the first CWD_READ_BYTES, None if absent there.
    Message text quoting "cwd" is JSON-escaped (\\"), so the needle never matches inside it."""
    with open(path, 'rb') as handle:
        window = handle.read(CWD_READ_BYTES)
    start = window.find(CWD_NEEDLE)
    if start < 0:
        return None
    start += len(CWD_NEEDLE)
    index = start
    while index < len(window):
        byte = window[index:index + 1]
        if byte == b'\\':
            index += 2
            continue
        if byte == b'"':
            try:
                value = json.loads(b'"' + window[start:index] + b'"')
            except ValueError:
                return None
            return value if isinstance(value, str) else None
        index += 1
    return None  # string cut by the window


def _parts(folder: Path | str) -> tuple[str, ...]:
    return tuple(os.path.normcase(part) for part in Path(os.path.realpath(folder)).parts)


def _within(folder: Path | str, project_parts: tuple[str, ...]) -> bool:
    parts = _parts(folder)
    return parts[:len(project_parts)] == project_parts


def _relative(root: Path, project: Path) -> str:
    """root below project as '/' text; '' when root is the project, or not inside it."""
    project_parts = _parts(project)
    if not _within(root, project_parts):
        return ''
    real = Path(os.path.realpath(root)).parts
    return '/'.join(real[len(project_parts):])


def _usable_cwd(cwd: str) -> bool:
    """Absolute and free of NUL: an empty or relative cwd would resolve against this process's folder."""
    return bool(cwd) and chr(0) not in cwd and os.path.isabs(cwd)


def _whole_id(text: str) -> bool:
    return SESSION_ID.fullmatch(text) is not None and len(text) == len(SID_SHAPE)


def closed_sessions(claude_root: Path, project: Path, skip_ids: frozenset[str], now: datetime) -> list[ClosedSession]:
    """Transcripts of this project (and the repositories inside it) last written within CLOSED_DAYS, not in
    skip_ids (the running sessions), newest first."""
    wanted = transcript_folder_name(project).casefold()
    project_parts = _parts(project)
    found: list[ClosedSession] = []
    try:
        folders = sorted((claude_root / 'projects').iterdir())
    except OSError:
        return []
    for folder in folders:
        name = folder.name.casefold()
        if not (name == wanted or name.startswith(wanted)):
            continue
        try:
            files = sorted(folder.glob('*.jsonl'))
        except OSError:
            continue
        for path in files:
            if not _whole_id(path.stem) or path.stem in skip_ids:
                continue
            try:
                if not path.is_file():
                    continue
                stat = path.stat()
                if (now.timestamp() - stat.st_mtime) / SECONDS_PER_DAY > CLOSED_DAYS:
                    continue
                cwd = transcript_cwd(path)
                if cwd is None or not _usable_cwd(cwd) or not _within(cwd, project_parts):
                    continue
                title = read_title(path, path.stem)
                folder_below = _relative(project_root(Path(cwd)), project)
                started_in = _relative(Path(cwd), project)
            except (OSError, ValueError):  # ValueError: a path op refused a malformed cwd
                continue
            found.append(ClosedSession(path.stem, title, datetime.fromtimestamp(stat.st_mtime, timezone.utc),
                                       stat.st_size, folder_below, started_in))
    found.sort(key=lambda session: session.last_active, reverse=True)
    return found


def _resume_line(session_id: str) -> str | None:
    """The table's Claude resume line for `session_id` (spec D4); None when the table refuses the id. No fallback.
    A damaged table, or a line render refuses (the table's items: the id passed the table's pattern): Refusal."""
    try:
        argv = harness_table.resume_argv('claude', session_id)
    except ValueError:
        return None
    except harness_table.HarnessTableError as damaged:
        raise table_refusal(damaged) from None
    if argv is None:
        return None
    items = [Item(argv[0], 'command')] + [Item(text, 'id' if text == session_id else 'flag') for text in argv[1:]]
    try:
        return render(items, default_shell())
    except ValueError as refused:
        raise Refusal(UNWRITABLE_LINE.format(reason=refused)) from None


def format_closed(project: Path, sessions: list[ClosedSession], running_known: bool) -> str:
    lines: list[str] = []
    if not sessions:
        lines.append(f'No closed sessions here in the last {CLOSED_DAYS} days.')
    else:
        lines.append(f'Closed here in the last {CLOSED_DAYS} days ({len(sessions)}):')
        for folder in sorted({session.folder for session in sessions}):  # '' sorts first: the project itself
            if folder:
                lines.append(f'[{folder}]')
            for session in (s for s in sessions if s.folder == folder):
                name = ' '.join((session.title or '').split()) or '(no title)'
                size = f'{session.size_bytes / BYTES_PER_MB:.1f} MB'
                lines.append(f'{name}  last {session.last_active:%Y-%m-%d}  {size}  {session.session_id}')
                command = _resume_line(session.session_id)
                lines.append(f'    resume: {command}  (run in {session.run_in or "this folder"})' if command
                             else f'    resume: {ID_NOT_USABLE}')
    if not running_known:
        lines.append('Running sessions could not be read: some listed may still be open.')
    return '\n'.join(lines)


def run_closed(root: Path, env: Mapping[str, str], now: datetime) -> int:
    """`closed`: this folder's closed conversations, printed. Reads only: no database is made, nothing is written.
    Skipped as running: every project's live record (an inner repository's session is another project's row) and
    every conversation this project's database holds. Records that cannot be read: listed anyway, with a warning."""
    caller = find_caller(root, env, need_records=False)
    skip_ids = {record.session_id for record in caller.records if record_state(record) is not State.GONE}
    skip_ids |= set(load_session_files(caller.root))
    if caller.session_id:
        skip_ids.add(caller.session_id)  # the asking session is open, whatever the records say
    running_known = caller.records_read and not caller.unreadable  # a record read mid-write may be a running session's
    print(format_closed(caller.root, closed_sessions(root, caller.root, frozenset(skip_ids), now), running_known))
    return 0
