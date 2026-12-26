"""export --json: the project's projects and jobs as one versioned object for outside readers (j199, spec
docs/2026-11-26-export-json-spec.md). Read-only on a current database; names from the database alone (D6).
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import tempfile
import time
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import IO

import sessions_projects  # beside this script: projects' counting, date check and holds (spec 2026-10-16)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
import snapshot_folders  # beside this script: which outside folders the user chose
from sessions_base import FILES_DIR, MERGE_NOTE_PATTERN, NOT_SET_UP, Refusal, _stamp, _stuck_kind
from sessions_board import _repeats_wait  # the board's rule: a stuck line `wait` wrote is that wait (D11)
from sessions_command_words import printed_word
from sessions_coordination import _today_start
from sessions_directory import find_caller
from sessions_files import _reading, _session_file, _writing, SessionFile
from sessions_ask_items import ask_stands_for, stuck_on_user
from sessions_merge_marks import NOT_PARTIES
from sessions_own_folder import refuse_linked
from sessions_project_commands import PROJECT_HANDLE, _project_row, _project_view
from sessions_sender_verbs import sender_line  # j325 I1: a sender title hides its body (R20)

EXPORT_VERSION = 2  # the contract's version (D14); unrelated to the database's SCHEMA_VERSION. 2: merge tables (j219)
# A stamp as stored and as --since takes it; [0-9], never the Unicode digit class: other scripts' digits are no stamp.
STAMP_TEXT = re.compile('[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z')
DATES_RULE = ("Sinter holds actual dates only: created, stage changes, closed, and a project's start and due; no "
              'planned task dates.')
EXPORT_USAGE = 'export prints data: sessions.py export --json [--project p<id>] [--since STAMP] [--with-text].'
SNAPSHOT_NAME = 'sinter-export.json'  # one file, the latest (design S1)
OLD_SNAPSHOT_NAME = 'cide-export.json'  # reader: outside readers know this name; the same bytes are written under it
# too until the removal job (remove_old_snapshot then takes the file away)
EXPORT_KEYS = ('schema_version', 'as_of', 'since', 'project', 'dates_rule', 'projects', 'jobs', 'merges',
               'merged_sessions', 'notes', 'job_links', 'refused')  # export_data's keys
SCHEMA_21_KEYS = ('notes', 'job_links', 'refused')  # j478: appended within version 2; an older snapshot lacks them
SNAPSHOT_DEFAULT = FILES_DIR / 'export'  # under session-roles: never tracked (S2)
SNAPSHOT_FOLDER_KEY = 'snapshot_folder'  # settings table: the folder as given, relative to the project root or absolute
SNAPSHOT_RESET = 'none'  # `--folder none`: back to SNAPSHOT_DEFAULT
_REPLACE_TRIES = 3 if sys.platform == 'win32' else 1  # Windows: a reader holding the file open blocks os.replace
_REPLACE_PAUSE = 0.2  # seconds between tries
_rename, _sleep = os.replace, time.sleep  # seams: a test holds the file or skips the wait

_JOBS = ('SELECT jobs.id, jobs.title, jobs.origin, jobs.stage, jobs.project, jobs.phase, jobs.owner, jobs.owner_name, '
         'jobs.closed_how, jobs.created_at, jobs.stage_at, jobs.closed_at, jobs.set_aside, jobs.text FROM jobs '
         f'WHERE {store._VISIBLE_JOB} ORDER BY jobs.id')  # origin with title: the store cleans outside titles
_AFTER = ('SELECT job_after.job, job_after.after FROM job_after JOIN jobs ON jobs.id = job_after.after '
          f'WHERE {store._VISIBLE_JOB} ORDER BY job_after.job, job_after.after')  # every target in the export
_JOB_HISTORY = 'SELECT job, stage, at, by, note FROM job_history ORDER BY rowid'


def run_export(root: Path, env: Mapping[str, str], now: datetime, as_json: bool, project: str | None,
               since: str | None, with_text: bool) -> int:
    """`export --json`: one line of JSON, ASCII only. Every check a Refusal before anything is read; inside or
    outside a Claude Code session (D2)."""
    if not as_json:
        raise Refusal(EXPORT_USAGE)
    match = PROJECT_HANDLE.fullmatch(project) if project is not None else None
    if project is not None and match is None:
        raise Refusal(f'--project is a project handle, p<id>, like p3: {project!r} is not one.')
    if since is not None and not STAMP_TEXT.fullmatch(since):
        raise Refusal(f"--since is a stamp, YYYY-MM-DDTHH:MM:SSZ, like a previous export's as_of: {since!r} is not "
                      'one.')
    caller = find_caller(root, env, need_records=False)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    with _reading(caller.root) as conn:
        data = export_data(conn, now, int(match.group(1)) if match is not None else None, since, with_text)
    print(json.dumps(data))
    return 0


def export_data(conn: store.Connection | None, now: datetime, project: int | None, since: str | None,
                with_text: bool) -> dict:
    """The export's object (D7), keys in their final order; `conn` None: no database yet, empty lists. `as_of` is
    the command's start, before its read."""
    if project is not None:
        _project_row(conn, project)  # unknown, or no database: the `project` command's refusal (D3)
    names, prefixes = _names(conn) if conn is not None else ({}, {})
    projects = _projects(conn, now, names, with_text) if conn is not None else []
    jobs = _jobs(conn, names, prefixes, with_text) if conn is not None else []
    starts: set[str] = _id_starts(conn, prefixes) if conn is not None else set()
    visible = {job['id'] for job in jobs}  # every job the export lists, before the filters
    return {'schema_version': EXPORT_VERSION, 'as_of': _stamp(now), 'since': since, 'project': project,
            'dates_rule': DATES_RULE,
            'projects': [shown for shown in projects if project is None or shown['id'] == project],
            'jobs': [job for job in jobs if _selected(job, project, since)],
            'merges': _merges(conn, names, with_text, starts) if conn is not None else [],
            'merged_sessions': _merged_sessions(conn, names, starts) if conn is not None else [],
            'notes': _notes(conn, names, starts, visible, with_text) if conn is not None else [],
            'job_links': _links(conn, names, visible) if conn is not None else [],
            'refused': _refused(conn, names, starts, with_text) if conn is not None else []}


# -- schema 21 (j478): whole whatever the filters; names, never ids; a hidden job is no id; title, text: --with-text --

def _who(names: Mapping[int, str], starts: set[str], row: int | None, kept: object) -> str | None:
    """A row's stored name, else the name kept on the record unless it is an id's start (D6); else None."""
    return (names.get(row) if row is not None else None) or _named(kept, starts)


def _texts(row: Mapping, with_text: bool) -> dict:
    return {'title': store.sanitize(row['title']), 'text': store.sanitize(row['text'])} if with_text else {}


def _notes(conn: store.Connection, names: Mapping[int, str], starts: set[str], visible: set[int], with_text: bool
           ) -> list[dict]:
    with store.classified(conn.path):
        rows = conn.execute('SELECT * FROM notes ORDER BY id').fetchall()
    return [{'id': row['id'], 'handle': f"n{row['id']}", 'owner': names.get(row['owner']),
             'job': row['job'] if row['job'] in visible else None, 'origin': row['origin'],
             'sender': _who(names, starts, row['origin_from'], row['origin_name']), 'reason': row['reason'],
             'created_at': _stamp_or_none(row['created_at']), 'read_at': _stamp_or_none(row['read_at']),
             'read_by': _who(names, starts, row['read_by'], None),
             'promoted': row['promoted'] if row['promoted'] in visible else None, **_texts(row, with_text)}
            for row in rows]


def _links(conn: store.Connection, names: Mapping[int, str], visible: set[int]) -> list[dict]:
    """Every link row, oldest first; one naming a job the export leaves out is left out."""
    with store.classified(conn.path):
        rows = conn.execute('SELECT job, other, kind, at, by FROM job_links ORDER BY rowid').fetchall()
    return [{'job': row['job'], 'other': row['other'], 'kind': row['kind'], 'at': _stamp_or_none(row['at']),
             'by': names.get(row['by']) if row['by'] is not None else None}
            for row in rows if row['job'] in visible and row['other'] in visible]


def _refused(conn: store.Connection, names: Mapping[int, str], starts: set[str], with_text: bool) -> list[dict]:
    with store.classified(conn.path):
        rows = conn.execute('SELECT * FROM refused ORDER BY id').fetchall()
    return [{'id': row['id'], 'target': names.get(row['target']),
             'sender': _who(names, starts, row['sender'], row['sender_name']), 'at': _stamp_or_none(row['at']),
             'resent': row['resent'], 'resent_kind': row['resent_kind'], **_texts(row, with_text)} for row in rows]


# -- merges (j219, R28): an allow-list of keys; names, never a session or conversation id; no paths ---------------

def _id_starts(conn: store.Connection, prefixes: Mapping[int, str]) -> set[str]:
    """Every conversation id's start a stored name may copy (an untitled session's shown name): each session row's
    and each merged source's. No such name is exported (D6, j219 T1-M5)."""
    return {*prefixes.values(), *(sid[:8] for record in store.merge_records(conn) for source in record.sources
                                  for sid in source['ids'])}


def _named(text: object, starts: set[str]) -> str | None:
    return text if isinstance(text, str) and text and text not in starts else None


def _merges(conn: store.Connection, names: Mapping[int, str], with_text: bool, starts: set[str]) -> list[dict]:
    """Each merge record, whole whatever the filters. A party (counts) is named by the source that had that row
    (`old_id`), else the row's stored name, else null. An id's start is no name (`starts`): null, or left out."""
    shown = []
    for record in store.merge_records(conn):
        by_old = {item.get('old_id'): _named(item.get('name'), starts) for item in record.sources}
        counts = []
        for key, value in record.counts.items():
            if key in NOT_PARTIES:
                continue
            row = int(key) if isinstance(key, str) and key.isascii() and key.isdigit() else None
            party = by_old.get(row) if row in by_old else names.get(row) if row is not None else None
            counts.append({'party': party if isinstance(party, str) else None,
                           'counts': {kind: number for kind, number in value.items()
                                      if isinstance(number, int) and not isinstance(number, bool)}
                           if isinstance(value, dict) else {}})
        shown.append({'id': record.id, 'at': _stamp_or_none(record.at), 'new_name': record.new_name,
                      'plan_id': record.plan_id, 'target': names.get(record.target),
                      'names': [name for name in record.names if _named(name, starts)],
                      'counts': counts, 'sources': [_source(item, with_text, starts) for item in record.sources]})
    return shown


def _source(item: Mapping, with_text: bool, starts: set[str]) -> dict:
    shown = {key: _named(item.get(key), starts) for key in ('name', 'registered')}
    if with_text:
        wait = item.get('wait')
        shown.update({key: _cleaned(item.get(key)) for key in ('note', 'doing', 'stuck')},
                     wait=_cleaned(wait.get('job') if isinstance(wait, Mapping) else wait))
    return shown


def _cleaned(text: object) -> str | None:
    return store.sanitize(text) if isinstance(text, str) else None


def _merged_sessions(conn: store.Connection, names: Mapping[int, str], starts: set[str]) -> list[dict]:
    """Each retired name: its target's stored name and the merge that retired it; an id's start left out, and a name
    whose merge `merges` does not hold (a damaged row every reader skips; merge --check lists it, T1-M7)."""
    readable = {record.id for record in store.merge_records(conn)}
    with store.classified(conn.path):
        rows = conn.execute('SELECT name, target, merge_id FROM merged_sessions ORDER BY rowid').fetchall()
    return [{'name': row['name'], 'target': names.get(row['target']), 'merge_id': row['merge_id']} for row in rows
            if _named(row['name'], starts) and row['merge_id'] in readable]


def _selected(job: Mapping, project: int | None, since: str | None) -> bool:
    """--project: its jobs (D13); --since: a job with a stamp at or after it (D12), compared as text once checked: a
    stored '' or malformed stamp is None by now, so never matches. Applied last, so `after` and `merged_into` resolve
    over every job, inside the filter or not."""
    if project is not None and job['project'] != project:
        return False
    stamps = [job['created_at'], job['stage_at'], job['closed_at'], job['set_aside'],
              *(step['at'] for step in job['history']), *(item['since'] for item in job['waiting_on'])]
    return since is None or any(stamp is not None and stamp >= since for stamp in stamps)


def _stamp_or_none(text: object) -> str | None:
    """A stored stamp as it is; '' or malformed -> None (D12)."""
    return text if isinstance(text, str) and STAMP_TEXT.fullmatch(text) else None


def _names(conn: store.Connection) -> tuple[dict[int, str], dict[int, str]]:
    """Each session row's stored name, and its conversation id's start. Left out: '', none, and a name that is that
    start (an untitled session's directory name): no id is exported (D6)."""
    with store.classified(conn.path):
        rows = conn.execute('SELECT id, name, conversation_id FROM sessions').fetchall()
    prefixes = {row['id']: row['conversation_id'][:8] for row in rows}
    return {row['id']: row['name'] for row in rows if row['name'] and row['name'] != prefixes[row['id']]}, prefixes


def _projects(conn: store.Connection, now: datetime, names: Mapping[int, str], with_text: bool) -> list[dict]:
    """Every project by id (D8); state as `project --json` reads it, by the local day at the command's start."""
    counts = sessions_projects.progress(store.project_counts(conn))
    day = _today_start(now).date()
    found = []
    for row in store.projects(conn, True, ''):
        whole, phases, check = _project_view(row, counts, day)
        history = [{'at': _stamp_or_none(item['at']), 'by': item['by'],
                    **({'change': store.sanitize(item['change'])} if with_text else {})}
                   for item in store.project_history(conn, row['id'])]
        shown = {
            'id': row['id'], 'handle': f"p{row['id']}", 'name': row['name'], 'lead': names.get(row['lead']),
            'start': row['start'], 'due': row['due'], 'state': check.state,
            'percent': sessions_projects.percent(whole), 'done': whole.done, 'counted': whole.counted,
            'phases': [{'phase': phase, 'done': phases[phase].done, 'counted': phases[phase].counted}
                       for phase in (*sessions_projects.PHASES, None) if phase in phases],
            'created_at': _stamp_or_none(row['created_at']), 'closed_at': _stamp_or_none(row['closed_at']),
            'closed_how': row['closed_how'], 'rank': row['rank'], 'history': history}
        if with_text:
            shown.update(due_why=store.sanitize(row['due_why']),
                         docs=store.sanitize(row['docs']) if row['docs'] is not None else None)
        found.append(shown)
    return found


def _jobs(conn: store.Connection, names: Mapping[int, str], prefixes: Mapping[int, str], with_text: bool
          ) -> list[dict]:
    """Every job the listings show, open or closed, any owner, by id (D9). The name kept on a job is no owner when
    it is the owner row's id start (D6)."""
    with store.classified(conn.path):
        rows = conn.execute(_JOBS).fetchall()
        edges = conn.execute(_AFTER).fetchall()
        steps = conn.execute(_JOB_HISTORY).fetchall()
    ids = {row['id'] for row in rows}
    waiting = _waiting(conn, names, {row['id'] for row in rows if row['closed_at'] is None})
    after: dict[int, list[int]] = {}
    for edge in edges:
        after.setdefault(edge['job'], []).append(edge['after'])
    history: dict[int, list[dict]] = {}
    merged: dict[int, int] = {}
    for step in steps:  # by rowid: a later merge note replaces an earlier one (D10)
        match = MERGE_NOTE_PATTERN.fullmatch(step['note']) if isinstance(step['note'], str) else None
        if match is not None and int(match.group(1)) in ids:  # its target in this export
            merged[step['job']] = int(match.group(1))
        history.setdefault(step['job'], []).append({
            'stage': step['stage'], 'at': _stamp_or_none(step['at']), 'by': step['by'],
            **({'note': store.sanitize(step['note'])} if with_text else {})})
    found = []
    for row in rows:
        kept = row['owner_name'] if row['owner_name'] != prefixes.get(row['owner']) else None
        shown = {
            'id': row['id'], 'handle': f"j{row['id']}", 'title': row['title'], 'origin': row['origin'],
            'stage': row['stage'], 'project': row['project'], 'phase': row['phase'],
            'owner': names.get(row['owner']) or kept or None,
            'counted': sessions_projects.is_counted(row['closed_how']),
            'created_at': _stamp_or_none(row['created_at']), 'stage_at': _stamp_or_none(row['stage_at']),
            'closed_at': _stamp_or_none(row['closed_at']), 'closed_how': row['closed_how'],
            'merged_into': merged.get(row['id']) if row['closed_how'] == 'merged' else None,  # reopened: none
            'after': after.get(row['id'], []), 'set_aside': _stamp_or_none(row['set_aside']),
            'waiting_on': waiting.get(row['id'], []),
            'history': history.get(row['id'], [])}
        if with_text:
            shown['text'] = store.sanitize(sender_line(row['title']) or row['text'])
        found.append(shown)
    return found


def _waiting(conn: store.Connection, names: Mapping[int, str], open_jobs: set[int]) -> dict[int, list[dict]]:
    """What each open job waits on (D11), from the session rows the board reads: each item on the job it names when
    that job is open, else on its owner's current job, else on none. By since, nulls first, then kind by name."""
    found: dict[int, list[dict]] = {}
    for data in store.read_sessions(conn):
        file = _session_file(data, conn.path.parent / f"{data['sessionId']}.json")
        if file is None:
            continue
        for job, item in _waits_of(conn, file, names):
            placed = job if job in open_jobs else file.current_job if file.current_job in open_jobs else None
            if placed is not None:
                found.setdefault(placed, []).append(item)
    return {job: sorted(items, key=lambda item: (item['since'] is not None, item['since'] or '', item['kind']))
            for job, items in found.items()}


def _waits_of(conn: store.Connection, file: SessionFile, names: Mapping[int, str]) -> list[tuple[int | None, dict]]:
    """One session's waits, each once, as (the job it names, its item); no ask, wait or stuck text (D11)."""
    asking = [ask for ask in file.asks if not ask.answer and not ask.later]  # answered: it waits on its session
    found: list[tuple[int | None, dict]] = [
        (ask.blocks if ask.blocks is not None else ask.job,
         {'kind': 'user', 'ask': ask.id, 'since': _stamp_or_none(ask.at)}) for ask in asking]
    if file.waiting is not None:  # named as a stuck line is, never by the wait's own on_name (D6 over D11)
        waited = store.key_of(conn, file.waiting.on_id)
        found.append((None, {'kind': 'session', 'name': names.get(waited) if waited is not None else None,
                             'since': _stamp_or_none(file.waiting.since)}))
    status = file.status
    if status is None or not status.stuck or _repeats_wait(status, file):
        return found
    kind, since = _stuck_kind(status), _stamp_or_none(status.at)
    if kind == 'session':
        key = store.key_of(conn, status.stuck_on)  # follows former ids (D6)
        item: dict = {'kind': 'session', 'name': names.get(key) if key is not None else None, 'since': since}
    elif kind == 'blocked':
        item = {'kind': 'blocked', 'since': since}
    elif stuck_on_user(status, file.asks) and not any(ask_stands_for(status, ask) for ask in asking):
        item = {'kind': 'user', 'ask': None, 'since': since}
    else:  # answered (answered_stuck), or an open ask's item says it
        return found
    return [*found, (status.stuck_job, item)]


# -- snapshot (j201, design docs/2026-11-27-export-snapshot-design.md) ---------------------------------------------

def run_snapshot(root: Path, env: Mapping[str, str], now: datetime, folder: str | None, where: bool) -> int:
    """`snapshot`: the default export written to <folder>/sinter-export.json, read back and checked before it replaces
    the previous file (S1, S3); `--folder` sets the folder first (S2), `--where` prints the path only. Exit 1 on a
    failed check, the previous file kept. Inside or outside a session, as export."""
    caller = find_caller(root, env, need_records=False)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    project = caller.root
    if folder is not None:
        chosen = None if folder == SNAPSHOT_RESET else _folder_given(project, folder)
        snapshot_folders.remember(env, project, chosen)  # first: a chat that may not write there sets nothing
        with _writing(project) as conn:
            store.set_setting(conn, SNAPSHOT_FOLDER_KEY, chosen)
    with _reading(project) as conn:
        stored = store.get_setting(conn, SNAPSHOT_FOLDER_KEY) if conn is not None else None
        target = _snapshot_folder(project, stored) / SNAPSHOT_NAME
        if where:
            print(target.as_posix())
            return 0
        data = export_data(conn, now, None, None, False)
    chosen_folder = isinstance(stored, str)
    if (problem := _unknown_folder(env, project, stored)) is not None:
        raise Refusal(problem)
    if chosen_folder and not target.parent.is_dir():
        raise Refusal(f'The snapshot folder {target.parent.as_posix()} is missing: make it, or set another with '
                      f'sessions.py snapshot --folder PATH (--folder {SNAPSHOT_RESET}: the default).')
    return _write_checked(target, data, make_folder=not chosen_folder)


def _unknown_folder(env: Mapping[str, str], project: Path, stored: object) -> str | None:
    """Why no snapshot is written: a folder outside that this machine's user never chose. The line to run comes early:
    the mod's note keeps 200 characters."""
    if not isinstance(stored, str) or snapshot_folders.may_hold(env, project, stored):
        return None
    return (f'No snapshot is written. If you chose its folder yourself, run: sessions.py snapshot --folder '
            f'{printed_word(stored, "PATH")}. It lies outside the project and this machine has no record of your choice. '
            f'To write inside the project again: sessions.py snapshot --folder {SNAPSHOT_RESET}.')


def snapshot_check(env: Mapping[str, str], project: Path) -> list[tuple[bool, str]]:
    """`check`'s line, only when no snapshot can be written."""
    with _reading(project) as conn:
        stored = store.get_setting(conn, SNAPSHOT_FOLDER_KEY) if conn is not None else None
    try:
        problem = _unknown_folder(env, project, stored)
    except Refusal as error:  # this machine's list cannot be read
        problem = str(error)
    return [] if problem is None else [(False, f'snapshot: {problem}')]


def _folder_given(project: Path, folder: str) -> str:
    """--folder's value to store: an existing folder, absolute or relative to the project root; else a Refusal."""
    if not folder.strip():
        raise Refusal(f'--folder is a folder path, or {SNAPSHOT_RESET} for the default.')
    given = Path(folder)
    if not _snapshot_folder(project, given.as_posix()).is_dir():
        raise Refusal(f'The folder {folder} is missing (a relative path is read from {project.as_posix()}): make it '
                      'first; nothing was changed.')
    return given.as_posix()


def _snapshot_folder(project: Path, stored: object) -> Path:
    if not isinstance(stored, str):
        return project / SNAPSHOT_DEFAULT
    given = Path(stored)
    return given if given.is_absolute() else project / given


def _write_checked(target: Path, data: dict, make_folder: bool) -> int:
    """Write to a temp file beside the target, read it back and check it (S3), then os.replace: a reader never sees
    half a file. Any failure: the temp file removed, the previous file left in place, exit 1. `make_folder`: the
    default folder, made when missing; a chosen one must exist."""
    head = f'Snapshot: {target.as_posix()}'
    temp: Path | None = None
    old_failed: str | None = None
    refuse_linked(target.parent)
    try:
        if make_folder:
            target.parent.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(dir=target.parent, prefix='.sinter-export-', suffix='.tmp')
        temp = Path(name)
        with os.fdopen(handle, 'wb') as file:
            _write_all(file, (json.dumps(data) + '\n').encode('ascii'))
            file.flush()
            os.fsync(file.fileno())
        try:
            reason = _check(_read_back(temp), data)
        except ValueError as error:  # not ASCII, not JSON
            reason = f'the file read back does not parse ({error})'
        if reason is None:
            os.chmod(temp, 0o666 & ~_umask())  # mkstemp's 0600 would make the file owner-only (POSIX)
            _replace(temp, target)
            temp = None
            old_failed = _write_old_name(target, (json.dumps(data) + '\n').encode('ascii'))
    except OSError as error:
        reason = f'could not write it ({error})'
    finally:
        if temp is not None:
            with contextlib.suppress(OSError):
                temp.unlink()
    if reason is not None:
        print(f'{head} Check: FAIL {reason}; not replaced, the previous file (if any) is kept.')  # reason first:
        # the mod's note keeps the line's first 200 characters
        return 1
    note = f' The old file name was not written: {old_failed}.' if old_failed else ''
    print(f"{head} (as_of {data['as_of']}, {len(data['projects'])} projects, {len(data['jobs'])} jobs). "
          f'Check: pass{note}')
    return 0


def _write_old_name(target: Path, payload: bytes) -> str | None:
    """The snapshot's bytes under OLD_SNAPSHOT_NAME beside `target` (temp file, then os.replace). None when written or
    when the names are equal; else why not: the snapshot itself already stands, so this never fails it."""
    old = target.with_name(OLD_SNAPSHOT_NAME)
    if old == target:
        return None
    temp = old.with_name(f'.{old.name}.tmp')
    try:
        temp.unlink(missing_ok=True)
        with open(temp, 'xb') as file:  # its name is fixed: a link waiting there is not followed
            file.write(payload)
        os.chmod(temp, 0o666 & ~_umask())
        os.replace(temp, old)
    except OSError as error:
        with contextlib.suppress(OSError):
            temp.unlink()
        return str(error)
    return None


def remove_old_snapshot(folder: Path) -> bool:
    """The removal job's step: delete OLD_SNAPSHOT_NAME in `folder` when it is ours (a JSON object holding every
    EXPORT_KEYS key but SCHEMA_21_KEYS: a snapshot written before them is ours too; ledger M-T2-4), else leave it (an
    outside reader's own file of that name). True when deleted."""
    old = folder / OLD_SNAPSHOT_NAME
    try:
        found = json.loads(old.read_text(encoding='utf-8'))
        if not isinstance(found, dict) or not all(key in found for key in EXPORT_KEYS if key not in SCHEMA_21_KEYS):
            return False
        old.unlink()
    except (OSError, ValueError):
        return False
    return True


def _umask() -> int:
    """The process's umask, unchanged: os.umask only reads it by setting it, so it is set straight back."""
    mask = os.umask(0)
    os.umask(mask)
    return mask


def _replace(temp: Path, target: Path) -> None:
    """os.replace, tried _REPLACE_TRIES times while a PermissionError says a reader holds the target open."""
    for attempt in range(1, _REPLACE_TRIES + 1):
        try:
            _rename(temp, target)
            return
        except PermissionError:
            if attempt == _REPLACE_TRIES:
                raise
            _sleep(_REPLACE_PAUSE)


def _write_all(file: IO[bytes], data: bytes) -> None:
    file.write(data)  # one seam, so a test can fail a write midway


def _read_back(path: Path) -> object:
    return json.loads(path.read_text(encoding='ascii'))


def _check(found: object, data: Mapping) -> str | None:
    """What the file read back gets wrong against what was built; None when it matches (S3)."""
    if not isinstance(found, dict):
        return 'the file read back is not a JSON object'
    version = found.get('schema_version')
    if type(version) is not int or version != EXPORT_VERSION:
        return f'schema_version is {version!r}, not {EXPORT_VERSION}'
    if found.get('as_of') != data['as_of']:
        return f"as_of is {found.get('as_of')!r}, not {data['as_of']}"
    for key in ('projects', 'jobs'):
        listed = found.get(key)
        if not isinstance(listed, list) or len(listed) != len(data[key]):
            return f'{key}: {len(listed) if isinstance(listed, list) else listed!r} read back, {len(data[key])} built'
    return None
