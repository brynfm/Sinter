"""The project root, each session's own file, and the database scope one command writes in.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import os
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
import sessions_upgrade_log as upgrade_log
from outside_hook_core import ROW_ID as OUTSIDE_ROW_ID
from sessions_base import (
    AGREEMENT, COORDINATOR_FILE, CORE_ROLES, DATABASE, decode_text, FILES_DIR, FORMER_IDS_MAX, _home, IMPORTED_PREFIX,
    is_scratch_file, LIMIT_PERCENT, LINE_MAX, _number, parse_filetime, _parse_moment, _parse_stamp, QUEUE_DONE_MAX, _queue_items,
    read_text_file, _real, Record, Refusal, _same_start, SESSION_ID, SID_SHAPE, _stamp, STUCK_ON_WORDS,
    _text)
from sessions_ask_items import _ask, Ask, ask_data
from sessions_foreign_store import foreign_reading

if TYPE_CHECKING:  # annotations only: a run-time import here would be a cycle
    from sessions_directory import Caller

def project_root(folder: Path) -> Path:
    """The project a working folder belongs to: the first folder at or above it holding this project's agreement or
    a .git (a folder or a file); else the folder itself. One walk, so an agreement in an outer folder never captures
    a repository inside it. It stops below the home folder: a home folder kept in git (dotfiles) would otherwise make
    every loose folder under it one project, and the home folder's .claude/ is Claude Code's own."""
    folder = Path(os.path.abspath(folder))
    home = _home()
    homes = {_key(home), _real(home)} if home is not None else set()
    for candidate in (folder, *folder.parents):
        if _key(candidate) in homes:
            break
        if (candidate / AGREEMENT).is_file() or (candidate / '.git').exists():
            return candidate
    return folder


def _key(folder: Path) -> str:
    return os.path.normcase(os.path.abspath(folder))


@dataclasses.dataclass(frozen=True)
class Entry:
    """A request a session holds: a handover, or a hand-back it could not act on at once."""
    from_name: str
    from_id: str
    job: str
    text: str
    received: str
    id: int | None = None  # its job's id in the database (j<id>); None before import


@dataclasses.dataclass(frozen=True)
class Wait:
    """A session waiting for another session's result."""
    on_name: str
    on_id: str
    job: str
    then: str
    since: str


@dataclasses.dataclass(frozen=True)
class Status:
    """What a session says it is doing, for the coordinator's board. One line each; the session writes it."""
    doing: str
    next: tuple[str, ...]
    stuck: str
    at: str
    stuck_on: str = ''  # with a stuck line: 'user', 'blocked' or the conversation id it waits on (board truth §3)
    stuck_job: int | None = None  # with a stuck line: the job it holds (`--job`, autonomous mode); None: the session


@dataclasses.dataclass(frozen=True)
class Start:
    """A task a session started under the coordinator's pacing, kept in its own file by `go`."""
    day: str  # the day it started in (the day's id); '' when no day was open
    task: str
    at: str
    by: str  # 'grant': it spent clearance; 'wait': it unblocked a session waiting on this one; 'adopted': another
    # session's start today, taken over by `adopt` (counts for the day, never against a grant: S19)
    grant: str  # for 'grant', the stamp of the grant it spent; '' otherwise
    pi_job: int | None = None  # typed Pi start; None for title-only history and other harnesses


@dataclasses.dataclass(frozen=True)
class SessionFile:
    """What a session keeps about itself: its rows in the project's sessions database (its JSON file before
    the database). `path`: where its file stood, the record's name in messages."""
    session_id: str
    note: str | None
    name: str | None
    pid: int | None
    proc_start: int | None
    cwd: str
    updated_at: str
    backlog: tuple[Entry, ...]
    waiting: Wait | None
    path: Path
    status: Status | None = None
    starts: tuple[Start, ...] = ()
    former_ids: tuple[str, ...] = ()  # the ids its conversation had before a /clear, newest last
    queue_done: tuple[int, ...] = ()  # the coordinator's queue items it finished (their ids), newest last
    asks: tuple[Ask, ...] = ()
    ask_last: int = 0  # the last ask id given: ids are never used twice
    next_jobs: tuple[int, ...] = ()  # its next tasks' jobs, aligned with status.next (stage 4); () when not
    current_job: int | None = None  # its current job's id (stage 4: the board shows it on doing)
    spoken_at: str = ''  # when the user last prompted it (j289: the mod's `spoke`); '' never
    role: str = ''  # its core role, `register --role` (j387 R12); '' untagged


def _entry(item: object) -> Entry | None:
    if not isinstance(item, dict) or not isinstance(item.get('fromId'), str):
        return None
    if not SESSION_ID.fullmatch(item['fromId']) or not isinstance(item.get('text'), str):
        return None
    return Entry(from_name=_text(item.get('from')) or item['fromId'][:8], from_id=item['fromId'],
                 job=_text(item.get('job')), text=item['text'], received=_text(item.get('received')),
                 id=_number(item.get('id')))


def _wait(item: object) -> Wait | None:
    if not isinstance(item, dict) or not isinstance(item.get('onId'), str) or not SESSION_ID.fullmatch(item['onId']):
        return None
    return Wait(on_name=_text(item.get('on')) or item['onId'][:8], on_id=item['onId'], job=_text(item.get('job')),
                then=_text(item.get('then')), since=_text(item.get('since')))


def _status(item: object) -> Status | None:
    """A status line as a file holds it, each line one line and capped; None when it says nothing."""
    if not isinstance(item, dict):
        return None
    upcoming = item.get('next') if isinstance(item.get('next'), list) else []
    lines = tuple(line for line in (_text(entry)[:LINE_MAX] for entry in upcoming) if line)  # no cap: R59
    stuck = _text(item.get('stuck'))[:LINE_MAX]
    on = _text(item.get('stuckOn'))  # missing (an older file) or unknown: the user's
    status = Status(doing=_text(item.get('doing'))[:LINE_MAX], next=lines, stuck=stuck, at=_text(item.get('at')),
                    stuck_on=(on if on in STUCK_ON_WORDS or _whole_id(on) or _outside_row_id(on) else 'user')
                    if stuck else '',
                    stuck_job=_number(item.get('stuckJob')) if stuck else None)
    return status if status.doing or status.next or status.stuck else None


def _whole_id(text: str) -> bool:
    """A full conversation id: SESSION_ID alone matches any short word."""
    return SESSION_ID.fullmatch(text) is not None and len(text) == len(SID_SHAPE)


def _outside_row_id(text: str) -> bool:
    """An outside row's id (`ag status --on` another chat; `status --on` a Pi row): a harness prefix, then 1-61 of
    SESSION_ID's characters, as SESSION_ID's 64 allow (outside_hook_core.ROW_ID)."""
    return OUTSIDE_ROW_ID.fullmatch(text) is not None


def _start(item: object) -> Start | None:
    if not isinstance(item, dict) or item.get('by') not in ('grant', 'wait', 'adopted'):
        return None
    return Start(day=_text(item.get('day')), task=_text(item.get('task'))[:LINE_MAX], at=_text(item.get('at')),
                 by=item['by'], grant=_text(item.get('grant')) if item['by'] == 'grant' else '',
                 pi_job=(_number(item['piJob']) or 0) if 'piJob' in item else None)


def _session_file(data: object, path: Path) -> SessionFile | None:
    """A session's record as a payload holds it (its JSON file, or its database rows); None when it names no session.

    Text a session wrote is read as one line (see _one_line); a request's full text is kept as written."""
    if not isinstance(data, dict):
        return None
    session_id = data.get('sessionId')
    if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
        return None
    note, name, pid = data.get('note'), data.get('name'), data.get('pid')
    backlog = data.get('backlog') if isinstance(data.get('backlog'), list) else []
    starts = data.get('starts') if isinstance(data.get('starts'), list) else []
    former = data.get('formerIds') if isinstance(data.get('formerIds'), list) else []
    done = data.get('queueDone') if isinstance(data.get('queueDone'), list) else []
    asks = data.get('asks') if isinstance(data.get('asks'), list) else []
    status = _status(data.get('status'))
    raw = data.get('nextJobs') if isinstance(data.get('nextJobs'), list) else []
    ids = tuple(number for number in map(_number, raw) if number is not None)
    return SessionFile(
        session_id=session_id,
        note=_text(note) or None,
        name=_text(name) or None,
        pid=pid if isinstance(pid, int) and not isinstance(pid, bool) else None,
        proc_start=parse_filetime(data.get('procStart')),
        cwd=_text(data.get('cwd')),
        updated_at=_text(data.get('updatedAt')),
        backlog=tuple(entry for entry in map(_entry, backlog) if entry is not None),
        waiting=_wait(data.get('waiting')),
        status=status,
        starts=tuple(start for start in map(_start, starts) if start is not None),
        former_ids=tuple(item for item in former
                         if isinstance(item, str) and SESSION_ID.fullmatch(item))[-FORMER_IDS_MAX:],
        queue_done=tuple(number for number in map(_number, done) if number is not None)[-QUEUE_DONE_MAX:],
        asks=tuple(item for item in map(_ask, asks) if item is not None),
        ask_last=_number(data.get('askLast')) or 0,
        next_jobs=ids if status is not None and len(ids) == len(status.next) else (),
        current_job=_number(data.get('currentJob')),
        spoken_at=_text(data.get('spokenAt')),
        role=data['role'] if data.get('role') in CORE_ROLES else '',
        path=path,
    )


def _json_session_files(project: Path) -> dict[str, SessionFile]:
    """The session files of a project with no database yet (read as before until its first write imports them).
    A damaged file is skipped; its session writes it again."""
    files: dict[str, SessionFile] = {}
    folder = project / FILES_DIR
    if not folder.is_dir():
        return files
    for path in folder.glob('*.json'):
        if path.name.startswith('_'):
            continue  # the coordinator's own files (_coordinator.json, _usage.json), never a session's
        try:
            file = _session_file(json.loads(path.read_text(encoding='utf-8')), path)
        except (OSError, ValueError):
            continue
        if file is not None:
            files[file.session_id] = file
    return files


def load_session_files(project: Path, foreign: bool = False) -> dict[str, SessionFile]:
    """Every session's record in a project, by conversation id: its database's rows, else its JSON files.
    `foreign`: as _reading's."""
    with _reading(project, foreign) as conn:
        if conn is None:
            return _json_session_files(project)
        payloads = store.read_sessions(conn)
    folder = project / FILES_DIR
    files = (_session_file(data, folder / f"{data['sessionId']}.json") for data in payloads)
    return {file.session_id: file for file in files if file is not None}


@dataclasses.dataclass(frozen=True)
class MergeLookup:
    """A project's merge records as the resolver reads them (j219 M7), by conversation id: `names` retired name key
    (casefold) -> (target, name as recorded); `ids` every source conversation id -> target; `new_names` a merge's new
    name key -> target."""
    names: dict[str, tuple[str, str]] = dataclasses.field(default_factory=dict)
    ids: dict[str, str] = dataclasses.field(default_factory=dict)
    new_names: dict[str, str] = dataclasses.field(default_factory=dict)


def merge_lookup(project: Path, strict: bool = False) -> MergeLookup:
    """The project's MergeLookup; newest merge wins an id or a new name; a target with no sessions row skipped. No
    database, tables missing (old schema) or a store error -> empty (a listing works as before), unless `strict`: the
    write guard raises the error (review I2: fails closed). A name or new name not a non-empty text (NULL, blob: a
    hand edit or damage) -> that name skipped (store `_parsed`)."""
    try:
        with _reading(project) as conn:
            if conn is None:
                return MergeLookup()
            records = store.merge_records(conn)
            targets = {record.target: store.conversation_of(conn, record.target, kept=True) for record in records}
    except store.StoreError:
        if strict:
            raise
        return MergeLookup()
    names: dict[str, tuple[str, str]] = {}
    ids: dict[str, str] = {}
    new_names: dict[str, str] = {}
    for record in records:  # oldest first: a newer merge overwrites
        target = targets[record.target]
        if target is None:
            continue
        names.update((name.casefold(), (target, name)) for name in record.names if _is_name(name))
        ids.update((sid, target) for source in record.sources for sid in source['ids'])
        if _is_name(record.new_name):
            new_names[record.new_name.casefold()] = target
    return MergeLookup(names=names, ids=ids, new_names=new_names)


def _is_name(value: object) -> bool:
    return isinstance(value, str) and value != ''


_replace_with_retries = store.replace_with_retries


def data_script(name: str, data: dict) -> str:
    """The data file a `file://` page loads with a script tag, as `window.<name>`; `</` escaped so no text closes the
    script early. One copy for the board and roadmap pages (review C-F17)."""
    return f"window.{name} = {json.dumps(data, ensure_ascii=False).replace('</', '<' + chr(92) + '/')};\n"


def write_atomic(target: Path, text: str) -> Path:
    """Write a file whole: to a temporary file in the same folder, flushed to disk, then os.replace (review B-F9: a
    crash after the replace never leaves it empty); POSIX also syncs the folder, so the rename itself lasts.

    On Windows os.replace onto a file another process is reading at that instant raises PermissionError
    (Python opens files without FILE_SHARE_DELETE; measured 2026-10-06), so the replace is retried briefly.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp = tempfile.mkstemp(prefix=target.name + '.', suffix='.tmp', dir=target.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        _replace_with_retries(temp, target)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp)
    if os.name != 'nt':  # Windows opens no folder as a file: no folder sync there
        with contextlib.suppress(OSError):
            folder = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(folder)
            finally:
                os.close(folder)
    return target


def write_session_file(project: Path, payload: dict, previous: Path | None = None, absorbs: str | None = None,
                       stamp: str | None = None, carried_asks: Mapping[int, int] | None = None,
                       closed: Iterable[int] = ()) -> Path:
    """Write a session's own record: its rows in the project's database. `previous`: the record its conversation
    had before it changed (/clear, a fork), whose row takes the new id. `absorbs`: an adopted session's id, whose
    rows become this one's first (adopt); `carried_asks`: its ask ids -> their new ids, for answers; `closed`: the
    handover jobs `backlog done` closes (no other closes, spec W). `stamp`: now, for the jobs the write closes.
    Returns where its file stood, the record's name in messages."""
    if previous is not None:  # R17: the parent's high-water level first; a failed write stops the re-key
        from sessions_high_water import inherit  # here, not at the top: it imports this module (F5)
        inherit(previous.stem, payload['sessionId'], datetime.now(timezone.utc))
    with _writing(project) as conn:
        store.write_session(conn, payload, stamp or _stamp(datetime.now(timezone.utc)),
                            previous.stem if previous is not None else None, absorbs, carried_asks, closed)
    return project / FILES_DIR / f"{payload['sessionId']}.json"


def forget_session_file(project: Path, session_id: str, stamp: str) -> list[str]:
    """`forget` in the project's database; returns the retired names it freed (a merge target's)."""
    with _writing(project) as conn:
        return store.forget_session(conn, session_id, stamp)


def last_job_id(project: Path) -> int:
    """The highest job id the project's database ever gave (0 with no database): a queue id must pass it."""
    with _reading(project) as conn:
        return store.last_job_id(conn) if conn is not None else 0


def last_ask_id(project: Path) -> int:
    """The highest ask id the project holds or held (d111): a new ask's id passes it. Race-free only inside
    sessions.main (its claim, spec J8): read on the command's write transaction, the one its ask is stored on."""
    with _reading(project) as conn:
        if conn is not None:
            return store.last_ask_id(conn)
    return max([0, *(number for file in _json_session_files(project).values()
                     for number in (file.ask_last, *(item.id for item in file.asks)))])


@dataclasses.dataclass
class _Writes:
    """A command's one write transaction on its own project's database (spec J8): claimed by _session_caller,
    begun at the command's first read or write of that project, committed when the command ends. `after_commit`:
    input files the command consumed, deleted once what they said is saved. `later`: advice printed once the
    command's output is (once_saved), never holding the database's lock."""
    project: str | None = None
    folder: Path | None = None
    conn: store.Connection | None = None
    imported: list[Path] = dataclasses.field(default_factory=list)
    after_commit: list[Path] = dataclasses.field(default_factory=list)
    later: list[Callable[[], None]] = dataclasses.field(default_factory=list)


_WRITES: _Writes | None = None  # set by _in_scope for one command


def scope_folder() -> Path | None:
    """The project folder the running command's write scope claimed, as it spelled it; None outside a command or
    before its first write (j508: the role fence shares the scope's connection)."""
    return _WRITES.folder if _WRITES is not None else None


def once_saved(call: Callable[[], None]) -> None:
    """Run `call` after the running command's commit and its output, outside its write transaction (j194 M4: a
    library scan never holds the lock); now when no command runs. Its error never changes the command's result."""
    if _WRITES is None:
        _call_quietly(call)
    else:
        _WRITES.later.append(call)


def _call_quietly(call: Callable[[], None]) -> None:
    try:
        call()
    except Exception:  # noqa: BLE001 - advice after a saved command: the command's result stands
        pass


def _claim(project: Path) -> None:
    """The project the running command writes: its reads and writes of it from here on are one transaction."""
    if _WRITES is not None and _WRITES.project is None:
        _WRITES.project, _WRITES.folder = _key(project), project


def _scope_connection(project: Path) -> store.Connection | None:
    if _WRITES is None or _WRITES.project != _key(project):
        return None
    if _WRITES.conn is None:
        _WRITES.conn, _WRITES.imported = _open_write(project)
    return _WRITES.conn


STDIN_TEXT = '-'  # `--text-file -`: the text on standard input (the coordinator mod's sessions tool, j105)


def _input_text(text_file: str, what: str) -> str:
    """--text-file's text: the file's, or standard input's for `-`, read as UTF-8 (UTF-16 by its mark) whatever the
    console's code page; other bytes a refusal (decode_text)."""
    if text_file == STDIN_TEXT:
        return decode_text(sys.stdin.buffer.read(), 'standard input')
    try:
        return read_text_file(Path(text_file))
    except OSError as error:
        raise Refusal(f'Could not read the {what} from {text_file} ({error}).') from error


def _still_in(path: Path) -> str:
    """What a refused write says of the message it kept: where it still is; nothing for standard input."""
    return '' if str(path) == STDIN_TEXT else f', and the message is still in {path}'


def _unlink_once_saved(path: Path) -> None:
    """Delete an input file the command consumed (a handover's message, a side-bar request) once what it said is
    saved: after the command's commit while its write transaction is open, else now. One that cannot go stays.
    Standard input (`-`) is no file."""
    if str(path) == STDIN_TEXT:
        return
    if _WRITES is not None and _WRITES.conn is not None:
        _WRITES.after_commit.append(path)
        return
    with contextlib.suppress(OSError):
        path.unlink()


def _unlink_text_file_once_saved(path: Path) -> None:
    """--text-file's file once what it said is saved: deleted only when written for the call (is_scratch_file),
    else kept and said (review B-F1: a spec or plan named by mistake is the user's)."""
    if str(path) == STDIN_TEXT:
        return
    if not is_scratch_file(path):
        print(f'Kept {path}: not a scratch file.')
        return
    _unlink_once_saved(path)


@contextlib.contextmanager
def _reading(project: Path, foreign: bool = False) -> Iterator[store.Connection | None]:
    """The project's database to read: the command's write transaction when it is on this project; else its own
    read transaction (one moment's rows), on a read-write connection so a journal left by a killed writer is
    rolled back, not refused (plan P7); None (read its JSON files) when the project has no database yet, or one
    never filled. A read never makes the database; an older one is upgraded first. `foreign`: not the caller's
    project (`all`, the board): read only, as it is (foreign_reading, j552)."""
    if foreign:
        with foreign_reading(project / DATABASE) as reader:
            yield reader
        return
    conn = _scope_connection(project)
    if conn is not None:
        yield conn
        return
    path = project / DATABASE
    if not path.is_file():
        yield None
        return
    conn = store.connect(path)
    try:
        found = store.version(conn)
        if found == 0:
            yield None
            return
        if found < store.SCHEMA_VERSION:
            conn.close()
            with _writing(project):
                pass  # an older database is brought forward first: its read would meet a missing table (R12)
            conn = store.connect(path)
        store.begin_read(conn)
        yield conn
        store.commit(conn)
    finally:
        conn.close()


@contextlib.contextmanager
def _writing(project: Path) -> Iterator[store.Connection]:
    """The project's database to write: the command's transaction when it is on this project (committed when the
    command ends); else a transaction of its own, committed here."""
    conn = _scope_connection(project)
    if conn is not None:
        yield conn
        return
    conn, imported = _open_write(project)
    try:
        yield conn
        store.commit(conn)
    except BaseException:
        with contextlib.suppress(store.StoreError):
            store.rollback(conn)
        raise
    finally:
        conn.close()
    _move_imported(project, imported)


WORKING_TREE = (Path(__file__).resolve().parents[3] / 'sinter.py').is_file()  # Sinter repo, not the installed skill


def _refuse_working_tree_schema(conn: store.Connection, project: Path) -> None:
    """j237: code run from a Sinter working tree never makes or upgrades a database outside the temp folder; the
    installed copy would then refuse it (2026-12-01: a probe outside pytest upgraded Sinter's real db)."""
    if not WORKING_TREE or store.version(conn) >= store.SCHEMA_VERSION:
        return
    if project.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve()):
        return
    raise store.StoreError(conn.path, 'this sessions.py runs from a Sinter working tree and would change the '
                                      'database schema; use the installed sessions.py (install the change first)')


def _open_write(project: Path) -> tuple[store.Connection, list[Path]]:
    """A write transaction on the project's database (BEGIN IMMEDIATE): made and filled from the project's JSON
    files the first time (version 0), brought up to this script's schema when older. Returns the JSON files to
    move aside once it commits."""
    conn = store.connect(project / DATABASE)
    try:
        _refuse_working_tree_schema(conn, project)
        store.begin_write(conn)
        found = store.version(conn)  # read again inside: another process may have upgraded meanwhile
        imported: list[Path] = []
        if found == 0:
            upgrade_log.refuse_changed_code(conn)  # j727 D3: code rolled back under this process: no make
            store.create(conn)
            imported = _import_json(conn, project)
        elif found < store.SCHEMA_VERSION:  # its pre-upgrade copy (R43), j727 D3 check and D4 log: upgrade_log
            upgrade_log.upgrade(conn, found)
        return conn, imported
    except BaseException:
        with contextlib.suppress(store.StoreError):
            store.rollback(conn)
        conn.close()
        raise


def _json_records(project: Path) -> tuple[Path | None, dict | None, list[tuple[Path, SessionFile]], list[str]]:
    """What a project's JSON files hold: the coordinator's file and data, each session's file and record (file-name
    order), and the files that are no record (by name)."""
    folder, skipped = project / FILES_DIR, []
    path, data = folder / COORDINATOR_FILE, None
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = None
        if not isinstance(data, dict):
            skipped.append(path.name)
            data = None
    files = []
    for found in sorted(folder.glob('*.json')) if folder.is_dir() else []:
        if found.name.startswith('_'):
            continue
        try:
            file = _session_file(json.loads(found.read_text(encoding='utf-8')), found)
        except (OSError, ValueError):
            file = None
        if file is None:
            skipped.append(found.name)
        else:
            files.append((found, file))
    return (path if data is not None else None), data, files, skipped


def _import_json(conn: store.Connection, project: Path) -> list[Path]:
    """The project's JSON records into its new database, in the open transaction: the coordinator's (queued items
    keep their ids), then job ids past every queue id ever given, then each session's in file-name order. A file
    that is no record is skipped and named (stderr; setting import_skipped)."""
    coordinator_path, data, files, skipped = _json_records(project)
    stamp = _stamp(datetime.now(timezone.utc))
    moved: list[Path] = []
    if data is not None:
        store.write_coordinator(conn, data, stamp)
        moved.append(coordinator_path)
    held = [item.id for _, items in _queue_items(data or {}).values() for item in items]
    finished = [number for _, file in files for number in file.queue_done]
    store.raise_job_sequence(conn, max([_number((data or {}).get('queueLast')) or 0, *held, *finished]))
    for path, file in files:
        store.write_session(conn, {**_payload(file, file.session_id), 'formerIds': list(file.former_ids)}, stamp)
        if file.status is not None and file.status.next:  # R50: its next lines onto its list
            key = store.key_of(conn, file.session_id)
            for said in store.import_next(conn, key, file.status.next, file.status.at, stamp):
                print(f'{file.name or file.session_id[:8]}: {said}', file=sys.stderr)
        moved.append(path)
    if skipped:
        store.set_setting(conn, 'import_skipped', skipped)
        print(f'Not imported (not a session record): {", ".join(skipped)}', file=sys.stderr)
    return moved


def _move_imported(project: Path, paths: list[Path]) -> None:
    """The imported JSON files, moved to session-roles/imported-<date>/ once the import is committed: the fallback
    copy, never read again (the database's version says so). One that cannot move stays, unread."""
    if not paths:
        return
    target = project / FILES_DIR / f'{IMPORTED_PREFIX}{datetime.now().astimezone().date().isoformat()}'
    target.mkdir(parents=True, exist_ok=True)
    for path in paths:
        with contextlib.suppress(OSError):
            os.replace(path, target / path.name)


def _finish(writes: _Writes, commit: bool) -> None:
    conn, writes.conn = writes.conn, None
    if conn is None:
        return
    try:
        if commit:
            store.commit(conn)
        else:
            store.rollback(conn)
    finally:
        conn.close()
    if not commit:
        return
    if writes.folder is not None:
        _move_imported(writes.folder, writes.imported)
    for path in writes.after_commit:
        with contextlib.suppress(OSError):
            path.unlink()


def _in_scope(run: Callable[[], int]) -> int:
    """One command as one write transaction on its own project's database (spec J8), its output held until the
    commit so nothing says done that was not saved. A Refusal keeps what was written before it (as files did) and
    its output; any other exception rolls back and drops the output (final review I2), as a failed commit does."""
    global _WRITES
    writes, buffer, show, saved = _Writes(), io.StringIO(), False, False
    _WRITES = writes
    try:
        try:
            with contextlib.redirect_stdout(buffer):
                code = run()
        except Refusal:
            _finish(writes, commit=True)
            show = True
            raise
        except BaseException:
            _finish(writes, commit=False)
            raise
        _finish(writes, commit=True)
        show = saved = True
        return code
    finally:
        _WRITES = None
        if show:
            sys.stdout.write(buffer.getvalue())
        for call in writes.later if saved else ():
            _call_quietly(call)


def _former_ids(file: SessionFile, session_id: str) -> list[str]:
    """The ids a session's conversation had before, kept when it writes under a new one (after a /clear): the
    last FORMER_IDS_MAX, newest last, never the one it writes under."""
    kept: list[str] = []
    for sid in (*file.former_ids, file.session_id):
        if sid != session_id:
            if sid in kept:
                kept.remove(sid)
            kept.append(sid)
    return kept[-FORMER_IDS_MAX:]


def _payload(file: SessionFile | None, session_id: str) -> dict:
    """A session file as written: what it holds now, under this conversation's id."""
    if file is None:
        return {'sessionId': session_id, 'note': None, 'name': None, 'pid': None, 'procStart': None, 'cwd': '',
                'updatedAt': '', 'backlog': [], 'waiting': None, 'status': None, 'starts': [],
                'formerIds': [], 'queueDone': [], 'asks': [], 'askLast': 0}
    return {
        'sessionId': session_id, 'note': file.note, 'name': file.name, 'pid': file.pid,
        'procStart': str(file.proc_start) if file.proc_start is not None else None, 'cwd': file.cwd,
        'updatedAt': file.updated_at,
        'backlog': [{'from': e.from_name, 'fromId': e.from_id, 'job': e.job, 'text': e.text, 'received': e.received,
                     **({'id': e.id} if e.id is not None else {})} for e in file.backlog],
        'waiting': None if file.waiting is None else {
            'on': file.waiting.on_name, 'onId': file.waiting.on_id, 'job': file.waiting.job,
            'then': file.waiting.then, 'since': file.waiting.since},
        'status': None if file.status is None else {
            'doing': file.status.doing, 'next': list(file.status.next), 'stuck': file.status.stuck,
            **({'stuckOn': file.status.stuck_on} if file.status.stuck else {}),
            **({'stuckJob': file.status.stuck_job} if file.status.stuck and file.status.stuck_job is not None
               else {}), 'at': file.status.at},
        'starts': [{'day': s.day, 'task': s.task, 'at': s.at, 'by': s.by,
                    **({'grant': s.grant} if s.by == 'grant' else {}),
                    **({'piJob': s.pi_job} if s.pi_job is not None else {})} for s in file.starts],
        'formerIds': _former_ids(file, session_id),
        'queueDone': list(file.queue_done),
        'asks': [ask_data(item) for item in file.asks],
        'askLast': file.ask_last,
        **({'spokenAt': file.spoken_at} if file.spoken_at else {}),
        **({'role': file.role} if file.role else {}),
    }


def _continued(files: Mapping[str, SessionFile], record: Record) -> SessionFile | None:
    """A file this same process wrote before its conversation changed (/clear, an in-process /resume, a fork)."""
    if record.proc_start is None:
        return None
    matches = [file for file in files.values()
               if file.pid == record.pid and file.proc_start is not None
               and _same_start(file.proc_start, record.proc_start) and file.session_id != record.session_id]
    return max(matches, key=lambda file: file.updated_at, default=None)


def project_gates(project: Path) -> list[str]:
    """The project's gate patterns (`gates`): a command matching one moves its session's current job to gates."""
    with _reading(project) as conn:
        value = store.get_setting(conn, 'gates') if conn is not None else None
    return [pattern for pattern in value if isinstance(pattern, str)] if isinstance(value, list) else []


def project_usage(project: Path) -> dict | None:
    """The newest rate-limit reading any session here saved (`usage`), as board_data carries it; None before any."""
    with _reading(project) as conn:
        return store.newest_usage(conn) if conn is not None else None


def project_agents(project: Path) -> dict[str, tuple[int, str]]:
    """Each session's running agents as its mod last saved them (`agents`): (count, when), by conversation id."""
    with _reading(project) as conn:
        return store.agents_counts(conn) if conn is not None else {}


def agents_running(record: Record | None, saved: tuple[int, str] | None) -> int:
    """A running session's agents now, from its saved (count, when): none counted before its process started (they
    died with the old one), none without a record."""
    if record is None or saved is None:
        return 0
    count, at = saved
    counted = _parse_stamp(at)
    if counted is None or (record.started_at is not None and counted < record.started_at):
        return 0
    return count


def project_limits(project: Path) -> dict[str, str]:
    """Each session whose own newest reading has a window at LIMIT_PERCENT or more, resetting after that reading: the
    latest such reset, as saved, by conversation id. The coordinator mod sends it Carry on then (j279); a session on
    another account resets at its own time."""
    with _reading(project) as conn:
        rows = store.usage_readings(conn) if conn is not None else []
    limits = {}
    for row in rows:
        taken = _parse_moment(row['at'])
        resets = [(moment, text) for used, text in ((row['five_hour'], row['five_hour_resets']),
                                                    (row['seven_day'], row['seven_day_resets']))
                  if used is not None and used >= LIMIT_PERCENT and text
                  and (moment := _parse_moment(text)) is not None and taken is not None and moment > taken]
        if resets:
            limits[row['conversation_id']] = max(resets)[1]
    return limits


def _own_key(conn: store.Connection, caller: Caller, mine: SessionFile | None, make: bool = True) -> int | None:
    """The caller's row: its record's (carried over from before a /clear: Review Focus 1), else its conversation's,
    else a new party row (`make`; else None)."""
    for sid in (mine.session_id if mine is not None else '', caller.session_id):
        if sid:
            key = store.key_of(conn, sid)
            if key is not None:
                return key
    return store.party(conn, caller.session_id, None) if make else None
