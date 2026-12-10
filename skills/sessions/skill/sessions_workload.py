"""Each session's work and ready counts (j161, spec 2026-11-23 Shared definitions, plan rulings R3 R4): open jobs
under every id a session has had plus answered asks; ready = the part `advance` could grant now.
Part of sessions.py, one module per area (j207). Low on purpose: sessions_day re-imports `_ids_of` from here."""

from __future__ import annotations

import dataclasses
import sqlite3
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import sessions_projects  # beside this script: projects' counting, date check and holds (spec 2026-10-16)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import _parse_stamp, PASSED_OVER_HOURS, TRIAGE_OVER, UNBUILT
from sessions_files import asks_on_user, load_session_files, _reading, SessionFile, Start, stuck_holds
from sessions_park import park_of

if TYPE_CHECKING:
    from sessions_coordination import Coordinator
    from sessions_directory import Directory


@dataclasses.dataclass(frozen=True)
class Work:
    """A session's work: its open jobs (queued, backlog, next and own: all rows of `jobs`, each once) + answered asks.
    `ready`: of those, what `advance` could grant now. `top`: the first ready job, `title` its title (None, '': no
    ready job, or only answered asks); `jobs`: every ready job, for advance's need key. `open_jobs`: open jobs only,
    no asks (triage counts these). `passed_over`: hours its ready jobs have waited for a start, once past
    PASSED_OVER_HOURS (final review I2); None under it or none ready."""
    work: int
    ready: int
    top: int | None
    title: str = ''
    jobs: tuple[int, ...] = ()
    parked: bool = False  # the board says `closed, parked`, not held
    open_jobs: int = 0
    passed_over: int | None = None


NO_WORK = Work(0, 0, None)


def _ids_of(directory: Directory, session_id: str) -> set[str]:
    """Every conversation id a session has had (a /clear changes it), its own included."""
    current = directory.aliases.get(session_id, session_id)
    return {former for former, now in directory.aliases.items() if now == current} | {session_id, current}


def session_work(project: Path, directory: Directory, coordinator: Coordinator | None, now: datetime,
                 files: Mapping[str, SessionFile] | None = None) -> dict[str, Work]:
    """Each session's Work, keyed by its current conversation id: the running ones (jobs under former ids folded in:
    Review Focus 1) and the closed ones that are no running session's former id. Own project only (`everything`
    changes nothing: other projects' jobs are in their own database). `files`: load_session_files(project), when
    the caller has it. One read.

    Ready job (R4): open; not held after an open job (job_after); not the job an unanswered ask blocks; stage not in
    UNBUILT. Answered asks are ready (they wait on the session). Ready 0 (R14, `_ready`'s holds): parked; a stuck
    line that holds; an unanswered turn ask or one naming no job; a wait on another session: reopening cannot help.
    Unanswered asks are no work (they wait on the user)."""
    files = load_session_files(project) if files is None else files
    targets = {row.session_id: _ids_of(directory, row.session_id) for row in directory.running}
    for entry in (*directory.dormant, *directory.old):
        if entry.session_id not in directory.aliases:
            targets.setdefault(entry.session_id, {entry.session_id})
    out: dict[str, Work] = {}
    with _reading(project) as conn:
        if conn is None:
            return out
        held = set(sessions_projects.held(store.after_edges(conn)))
        for session_id, ids in targets.items():
            keys: list[int] = []
            for conversation in [session_id, *sorted(ids - {session_id})]:  # its own id's jobs first
                key = store.key_of(conn, conversation)
                if key is not None and key not in keys:
                    keys.append(key)
            jobs = {row['id']: row for key in keys for row in store.open_jobs(conn, key)}
            file = directory.files.get(session_id) or files.get(session_id)
            asks = file.asks if file is not None else ()
            on_user = asks_on_user(asks)
            answered = len(asks) - len(on_user)
            blocked = {item.blocks for item in on_user if item.blocks is not None}
            parked = park_of(coordinator, session_id, file, now) is not None
            holds = parked or (file is not None and (
                file.waiting is not None or stuck_holds(file.status, file.asks)
                or any(item.turn or item.blocks is None for item in on_user)))
            ready = [] if holds else [row for number, row in jobs.items()
                                       if number not in held and number not in blocked and row['stage'] not in UNBUILT]
            out[session_id] = Work(work=len(jobs) + answered, ready=0 if holds else len(ready) + answered,
                                   top=ready[0]['id'] if ready else None, title=ready[0]['title'] if ready else '',
                                   jobs=tuple(row['id'] for row in ready), parked=parked, open_jobs=len(jobs),
                                   passed_over=_passed_over(ready, file.starts if file is not None else (), now))
    return out


def _passed_over(ready: Iterable[sqlite3.Row], starts: Iterable[Start], now: datetime) -> int | None:
    """j161 4a aging (final review I2): whole hours since the later of the session's latest start (`go`: a grant
    spent, a wait freed, an adoption) and its oldest ready job's creation, once over PASSED_OVER_HOURS; None under it,
    or with no ready job (answered asks alone carry no creation). Unreadable stamps are skipped."""
    created = [moment for row in ready if (moment := _parse_stamp(row['created_at'])) is not None]
    if not created:
        return None
    since = max([min(created), *(moment for start in starts if (moment := _parse_stamp(start.at)) is not None)])
    waited = now - since
    return int(waited.total_seconds() // 3600) if waited > timedelta(hours=PASSED_OVER_HOURS) else None


def open_me(work: Work, transcript_gone: bool) -> bool:
    """A closed session to open: ready work, and a transcript to open (gone: `recover-prompt` is the way, j157)."""
    return work.ready > 0 and not transcript_gone


def ready_text(work: Work) -> str:
    """`N ready`, with `, passed over Nh` once aged (final review I1, I2): a running row's head and the open-me line."""
    return f'{work.ready} ready' + (f', passed over {work.passed_over}h' if work.passed_over is not None else '')


def open_me_text(name: str, work: Work, coordinator: bool = False) -> str:
    """The board's and advance's line for a closed session to open (spec Part 1, ruling R9)."""
    top = f' (top: j{work.top} {work.title})' if work.top is not None else ''
    return f'open me: {name}{" (coordinator)" if coordinator else ""}, {ready_text(work)}{top}'


def reopen_failed_text(name: str, why: str | None = None) -> str:
    """In place of the open-me line once the coordinator mod's second reopen today did not start (j161 Part 2), or
    the extension said why one did not (j427, sessions_reopen.reopen_refused)."""
    return f'opened {name}, it did not start' + (f': {why}' if why else '')


def top_data(work: Work) -> dict:
    """`top` ("j12") and `topTitle` of a closed entry in the board JSON: only when a ready job is named (ledger m3)."""
    return {'top': f'j{work.top}', 'topTitle': work.title} if work.top is not None else {}


def _stamps_of(data: Mapping, ids: set[str]) -> list[tuple[str, int]]:
    """The triage stamps (date, count) a coordinator's data holds under any of a session's ids; damaged ones skipped."""
    stamps = data.get('triage')
    found = []
    for session_id in ids:
        item = stamps.get(session_id) if isinstance(stamps, dict) else None
        if (isinstance(item, dict) and isinstance(item.get('date'), str) and isinstance(item.get('count'), int)
                and not isinstance(item['count'], bool)):
            found.append((item['date'], item['count']))
    return found


def triage_due(coordinator: Coordinator | None, ids: set[str], work: Work, now: datetime) -> bool:
    """j161 4b: more than TRIAGE_OVER open jobs (asks not counted, M-c), and no triage stamped today (`triage done`)
    unless the count rose by TRIAGE_OVER // 2 since it (R7: the stamp lives in the coordinator's data,
    `triage: {conversationId: {date, count}}`). No coordinator: no triage (the stamp has no home)."""
    if coordinator is None or work.open_jobs <= TRIAGE_OVER:
        return False
    today = now.astimezone().date().isoformat()
    stamped = [count for date, count in _stamps_of(coordinator.data, ids) if date == today]
    return not stamped or work.open_jobs >= max(stamped) + TRIAGE_OVER // 2


def triage_text(name: str, work: Work) -> str:
    """Open jobs only (final review M-c): an answered ask is work, never a job to triage."""
    return f'triage: {name} holds {work.open_jobs} open jobs (over {TRIAGE_OVER})'
