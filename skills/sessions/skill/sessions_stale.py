"""jobs --stale: open jobs that look finished.
Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_background import is_working
from sessions_base import CLOSE_IDLE_MINUTES, process_state, _parse_stamp, _stamp, State
from sessions_files import load_session_files, _reading, SessionFile
from sessions_directory import build_directory, Directory, _session_caller
from sessions_setup import _git
from sessions_workload import _ids_of as conversation_ids


FINISHED_STAGES = ('review', 'gates')  # j161 4c: a `(jN)` commit after the job reached one says its work is done
STALE_GIT_SECONDS = 5  # review I4: the board's git lookup gives up so; a hung git leaves that job unnamed
STALE_GIT_CANDIDATES = 20  # commits whose message has a line ending `(jN)`: the newest whose subject does wins
JOB_SUBJECT = re.compile(r'\(j([0-9]+)\)[ \t]*$')


@dataclasses.dataclass(frozen=True)
class Stale:
    """A job that looks finished but is still open (j161 spec 4c): its session's name, idle minutes and last commit."""
    job: int
    name: str
    idle_minutes: int
    commit_at: datetime | None


def _reached_finish(history: Sequence, stage: str) -> datetime | None:
    """When the job last reached review or gates and stayed there (the first of its trailing rows in those stages);
    None while its stage is neither: a job sent back to build is not finished."""
    if stage not in FINISHED_STAGES:
        return None
    reached = None
    for row in reversed(history):
        if row['stage'] not in FINISHED_STAGES:
            break
        reached = _parse_stamp(row['at'])
    return reached


def _last_job_commit(repo: Path, number: int, since: datetime | None = None) -> datetime | None:
    """When the newest commit on any branch whose subject ends `(jN)` was made, from `since` on when given (the walk
    stops there); None with none, no git, or git past STALE_GIT_SECONDS. Any author: git cannot tell which session
    made a commit; the job's number stands for its owner (review m3). A timeout reads as no commit: `jobs --stale`
    then says `last commit none` (N4)."""
    said = _git(repo, 'log', '--all', f'--max-count={STALE_GIT_CANDIDATES}', '--format=%ct%x09%s', '-E',
                f'--grep=\\(j{number}\\)$', *([f'--since={_stamp(since)}'] if since is not None else []),
                timeout=STALE_GIT_SECONDS)
    for line in (said or '').splitlines():
        stamp, _, subject = line.partition('\t')
        named = JOB_SUBJECT.search(subject)
        if named is not None and named.group(1) == str(number) and stamp.isdigit():
            return datetime.fromtimestamp(int(stamp), timezone.utc)
    return None


def stale_jobs(project: Path, directory: Directory, files: Mapping[str, SessionFile], now: datetime,
               commits: bool = True) -> list[Stale]:
    """Running sessions whose current job looks finished (j161 4c): the job open, the session idle CLOSE_IDLE_MINUTES+
    (as can_close reads idle: never busy, nor on its own background run: j291), and its last `(jN)` commit after the
    job reached review or gates, or its status `doing` empty. Git runs only for those idle with an open current job;
    `commits=False` skips it where `doing` alone decides (the board's count). Unverified and empty rows: never."""
    found: list[tuple[str, int, bool, datetime | None, int]] = []
    with _reading(project) as conn:
        if conn is None:
            return []
        for row in directory.running:
            record = row.record
            if (record is None or row.empty or row.status.endswith(', unverified') or record.status != 'idle'
                    or is_working(row) or record.status_updated_at is None
                    or now - record.status_updated_at < timedelta(minutes=CLOSE_IDLE_MINUTES)):
                continue
            job = None
            former = sorted(conversation_ids(directory, row.session_id) - {row.session_id})
            for conversation in [row.session_id, *former]:
                key = store.key_of(conn, conversation)
                job = store.current_job(conn, key) if key is not None else None
                if job is not None:
                    break
            if job is None or job['closed_at'] is not None:
                continue
            file = directory.files.get(row.session_id) or files.get(row.session_id)
            empty = file is None or file.status is None or not file.status.doing
            found.append((row.name or row.short_id, job['id'], empty,
                          _reached_finish(store.history(conn, job['id']), job['stage']),
                          int((now - record.status_updated_at).total_seconds() // 60)))
    out = []
    for name, number, empty, reached, idle in found:
        # Doing set: only a commit after the finish counts, so the walk stops there; empty: any, for the line's age.
        commit_at = (_last_job_commit(project, number, None if empty else reached)
                     if commits or (not empty and reached is not None) else None)
        if empty or (commit_at is not None and reached is not None and commit_at >= reached):
            out.append(Stale(number, name, idle, commit_at))
    return out


def stale_line(item: Stale, now: datetime) -> str:
    """`jobs --stale`'s line: `jN open, last commit Nh ago, idle Nm (NAME)`; `last commit none` with none found."""
    commit = ('none' if item.commit_at is None
              else f'{max(0, int((now - item.commit_at).total_seconds() // 3600))}h ago')
    return f'j{item.job} open, last commit {commit}, idle {item.idle_minutes}m ({item.name})'


def run_stale_jobs(root: Path, env: Mapping[str, str], now: datetime,
                   state_of: Callable[[int, int | None], State] | None = None) -> int:
    """`jobs --stale` (j161 4c, the no-mod path): every running session's job that looks finished, one line each."""
    caller = _session_caller(root, env, writes=False)
    directory = build_directory(root, env, now, state_of or process_state, caller=caller)
    found = stale_jobs(caller.root, directory, load_session_files(caller.root), now)
    print('\n'.join(stale_line(item, now) for item in found) or 'No job looks finished.')
    return 0
