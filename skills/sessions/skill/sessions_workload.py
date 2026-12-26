"""Each session's work and ready counts (j161, spec 2026-11-23 Shared definitions, plan rulings R3 R4): open jobs
under every id a session has had plus answered asks; ready = the part `advance` could grant now.
Part of sessions.py, one module per area (j207). Low on purpose: sessions_day re-imports `_ids_of` from here."""

from __future__ import annotations

import dataclasses
import sqlite3
from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import sessions_fold  # beside this script: folded jobs leave the counts (j478 S)
import sessions_projects  # beside this script: projects' counting, date check and holds (spec 2026-10-16)
import sessions_role_standby as role_standby
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
import sessions_tagged  # beside this script: untouched jobs tagged to triage leave the counts (j478 B)
from sessions_base import _parse_stamp, PASSED_OVER_HOURS, TRIAGE_DUE_DAYS, UNBUILT
from sessions_files import load_session_files, _reading, SessionFile, Start
from sessions_ask_items import ask_stands_for, asks_on_user, stuck_holds
from sessions_park import park_of

if TYPE_CHECKING:
    from sessions_coordination import CoordinatorRecord
    from sessions_directory import Directory


@dataclasses.dataclass(frozen=True)
class Work:
    """A session's work: its open jobs (queued, backlog, next and own: all rows of `jobs`, each once) + answered asks.
    `ready`: of those, what `advance` could grant now. `top`: the first ready job, `title` its title (None, '': no
    ready job, or only answered asks); `jobs`: every ready job, for advance's need key. `open_jobs`: open jobs only,
    no asks (triage counts these). `passed_over`: hours its ready jobs have waited for a start, once past
    PASSED_OVER_HOURS (final review I2); None under it or none ready. `tagged_at`: the newest tag moment of its tagged
    jobs; `flagged`: its open jobs with a live coordinator flag (j478 T: both make triage due)."""
    work: int
    ready: int
    top: int | None
    title: str = ''
    jobs: tuple[int, ...] = ()
    parked: bool = False  # the board says `closed, parked`, not held
    open_jobs: int = 0
    passed_over: int | None = None
    folded: int = 0  # open jobs folded under another (spec S): out of every count above
    to_triage: int = 0  # open jobs tagged to triage (j478 B): out of work, ready, top, jobs; in open_jobs
    tagged: tuple[int, ...] = ()  # those jobs' ids (advance's needs leave them out)
    tagged_at: datetime | None = None
    flagged: int = 0
    user_wait_jobs: tuple[int, ...] = ()  # j501: a pending plan may reopen the question, never clear its work
    standby: bool = False  # another chat, or nobody, holds its role: never to be opened, for work or for a question

    @property
    def keeps_open(self) -> int:
        """What keeps a tab from closing (`can_close`): work and jobs tagged to triage, which wait for the owner."""
        return self.work + self.to_triage


NO_WORK = Work(0, 0, None)


def _ids_of(directory: Directory, session_id: str) -> set[str]:
    """Every conversation id a session has had (a /clear changes it), its own included."""
    current = directory.aliases.get(session_id, session_id)
    return {former for former, now in directory.aliases.items() if now == current} | {session_id, current}


def session_work(project: Path, directory: Directory, coordinator: CoordinatorRecord | None, now: datetime,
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
        folds = sessions_fold.open_folds(conn)
        named = sessions_tagged.held_jobs(conn, coordinator, {**files, **directory.files})
        running = {row.session_id for row in directory.running}
        for session_id, ids in targets.items():
            keys: list[int] = []
            for conversation in [session_id, *sorted(ids - {session_id})]:  # its own id's jobs first
                key = store.key_of(conn, conversation)
                if key is not None and key not in keys:
                    keys.append(key)
            every = {row['id']: row for key in keys for row in store.open_jobs(conn, key)}
            listed = {number for number, row in every.items() if row['next_rank'] is not None} \
                if session_id in running else set()  # a closed session's next list holds nothing
            tagged = sessions_tagged.tagged_jobs(conn, keys, now, named, listed)
            stamp = triage_stamp(coordinator.data, ids) if coordinator is not None else None
            flags = sessions_tagged.flags(conn, every, stamp[1] if stamp is not None else None)
            jobs = {number: row for number, row in every.items() if number not in folds and number not in tagged}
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
            # A single explicit question may be filed directly or by a matching stuck line. The grant stays held.
            user_wait_jobs: tuple[int, ...] = ()
            standby = role_standby.is_waiting(conn, keys)
            status = file.status if file is not None else None
            if not standby and not parked and file is not None and file.waiting is None and len(on_user) == 1:
                ask = on_user[0]
                matches = status is None or not status.stuck or (
                    status.stuck_on == 'user' and ask_stands_for(status, ask) and stuck_holds(status, asks))
                if matches and ask.why.strip() and not (ask.run or ask.turn or ask.dialog or ask.later):
                    stuck_job = status.stuck_job if status is not None and status.stuck else None
                    user_wait_jobs = tuple(n for n, row in jobs.items() if n not in held and row['stage'] not in UNBUILT
                                           and stuck_job in (None, n) and ask.blocks in (None, n))
            out[session_id] = Work(work=len(jobs) + answered, ready=0 if holds else len(ready) + answered,
                                   user_wait_jobs=user_wait_jobs, standby=standby,
                                   top=ready[0]['id'] if ready else None, title=ready[0]['title'] if ready else '',
                                   jobs=tuple(row['id'] for row in ready), parked=parked,
                                   open_jobs=len(jobs) + len(tagged),
                                   passed_over=_passed_over(ready, file.starts if file is not None else (), now),
                                   folded=len(set(every) & set(folds)), to_triage=len(tagged),
                                   tagged=tuple(sorted(tagged)), tagged_at=max(tagged.values(), default=None),
                                   flagged=len(flags))
    return out


def _passed_over(ready: Iterable[sqlite3.Row], starts: Iterable[Start], now: datetime) -> int | None:
    """Aging: whole hours since the later of the session's latest start (`go`: a grant
    spent, a wait freed, an adoption) and its oldest ready job's creation, once over PASSED_OVER_HOURS; None under it,
    or with no ready job (answered asks alone carry no creation). Unreadable stamps are skipped."""
    created = [moment for row in ready if (moment := _parse_stamp(row['created_at'])) is not None]
    if not created:
        return None
    since = max([min(created), *(moment for start in starts if (moment := _parse_stamp(start.at)) is not None)])
    waited = now - since
    return int(waited.total_seconds() // 3600) if waited > timedelta(hours=PASSED_OVER_HOURS) else None


def open_me(work: Work, transcript_gone: bool) -> bool:
    """A closed session to open: ready work, and a transcript to open (gone: `recover-prompt` is the way). Never
    a chat on standby: its role's work is elsewhere, and its own waits until a person opens it."""
    return work.ready > 0 and not transcript_gone and not work.standby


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


def triage_stamp(data: Mapping, ids: set[str]) -> tuple[str, datetime] | None:
    """A session's newest triage stamp (`triage done`) under any of its ids: (its local date, its moment); damaged ones
    skipped. A stamp written before j478 has no `at`: it counts to the end of its day."""
    stamps = data.get('triage')
    found = []
    for session_id in ids:
        item = stamps.get(session_id) if isinstance(stamps, dict) else None
        if not isinstance(item, dict) or not isinstance(item.get('date'), str):
            continue
        moment = _parse_stamp(item['at']) if isinstance(item.get('at'), str) else None
        if moment is None:
            try:
                moment = datetime.combine(date.fromisoformat(item['date']) + timedelta(days=1), time()).astimezone()
            except ValueError:
                continue
        found.append((item['date'], moment))
    return max(found, key=lambda stamp: stamp[1], default=None)


def triage_due(coordinator: CoordinatorRecord | None, ids: set[str], work: Work, now: datetime) -> bool:
    """j478 T: a session holding an open job (asks not counted) triages its own list when it has no stamp, its stamp
    is older than TRIAGE_DUE_DAYS, one of its jobs was tagged after it (B), or a coordinator flag is newer (F1). A job
    still tagged at `triage done` waits for the weekly rule. No coordinator: never (the stamp has no home); closed
    sessions: the callers never ask (no line, JSON false)."""
    if coordinator is None or work.open_jobs < 1:
        return False
    stamp = triage_stamp(coordinator.data, ids)
    if stamp is None or now - stamp[1] > timedelta(days=TRIAGE_DUE_DAYS):
        return True
    return (work.tagged_at is not None and work.tagged_at > stamp[1]) or work.flagged > 0


def triage_text(name: str, last: str | None) -> str:
    """The board's line for a running session due (j478 T): for the coordinator's eyes, it wakes no one."""
    return f'triage: {name} due (last {last or "never"})'
