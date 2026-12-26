"""Read the local schema-20 to 26 queue. Never combine it with published board rows.

The caller must keep an independently approved binding outside the checkout.
Neither schema has authenticated project identity. A cwd is only a consistency
check, and taking a fresh binding on every read would accept replacement.
"""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from time import monotonic

from . import projection, snapshot
from .snapshot import _require


_MAX_BYTES = 64 * 1024 * 1024
_LIMIT = 2048
_SECONDS = 1.0
_FAILURE = "Cannot verify this project's local session data."
# Fixed codes for the checks a healthy store can still trip. Never a path or row data.
_REASONS = frozenset({"row-bound", "no-session-here"})
_TABLES = {"sessions", "jobs", "job_after", "asks", "ask_answers", "relayed_answers"}
# Schema 21 adds these three ordinary tables together (sessions_notes_store.NOTES_DDL).
_QUEUE = {
    "notes": ("id INTEGER, owner INTEGER, job INTEGER, origin TEXT, origin_from INTEGER, origin_name TEXT, "
              "title TEXT, text TEXT, reason TEXT, created_at TEXT, read_at TEXT, read_by INTEGER, promoted INTEGER"),
    "job_links": "job INTEGER, other INTEGER, kind TEXT, at TEXT, by INTEGER",
    "refused": ("id INTEGER, target INTEGER, sender INTEGER, sender_name TEXT, title TEXT, text TEXT, at TEXT, "
                "resent INTEGER, resent_kind TEXT"),
}
# Names, like titles and questions, are arbitrary text in the store. Emit
# only recognized role labels. A label confers no authority or connection.
_LABELS = ("Coordinator", "Project Manager", "PM", "Tests", "Security", "Backup",
           "Design", "Review", "Build", "Development", "Dev", "Docs", "Research",
           "Verification", "QA", "Export", "Pi", "Support")
_COLUMNS = """
    SELECT id, CASE WHEN length(CAST(name AS BLOB)) <= 80 AND name <> conversation_id
                       AND name <> substr(conversation_id,1,8) THEN name END,
           CASE WHEN length(CAST(cwd AS BLOB)) <= 4096 THEN cwd END, has_file
    FROM sessions"""
# Needed rows: owners of open jobs, senders of unanswered asks and (schema 21 on) owners of
# unread notes. Kept whatever their folder (a moved project keeps its old cwd); more than
# the bound refuses. has_file=1 means a record exists, not that the session runs.
_NEEDED = _COLUMNS + """ WHERE id IN (SELECT owner FROM jobs WHERE closed_at IS NULL)
        OR id IN (SELECT session FROM asks a WHERE NOT EXISTS
                  (SELECT 1 FROM ask_answers r WHERE r.session=a.session AND r.id=a.id))"""
_SESSIONS = {20: _NEEDED + " ORDER BY id LIMIT ?",
             21: _NEEDED + " OR id IN (SELECT owner FROM notes WHERE read_at IS NULL) ORDER BY id LIMIT ?"}
# Other recorded rows, newest first. The folder test is Python path equality (case,
# separators), which SQL cannot match, so the cursor is filtered and stopped early.
_RECORDED = _COLUMNS + " WHERE has_file=1 ORDER BY id DESC"
# Every row, also those the read never reaches, holds has_file 0 or 1.
_MALFORMED = "SELECT EXISTS(SELECT 1 FROM sessions WHERE typeof(has_file)<>'integer' OR has_file NOT IN (0,1))"


class _Refused(ValueError):
    """A failed check whose only argument is a code from _REASONS."""


def _check(ok, reason):
    if not ok:
        raise _Refused(reason)


def _file(meta):
    _require(stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1 and 100 <= meta.st_size <= _MAX_BYTES)
    return (snapshot._identity(meta), meta.st_size, meta.st_mtime_ns,
            None if os.name == "nt" else meta.st_ctime_ns)


def _inspect(root):
    _require(isinstance(root, Path) and root.is_absolute() and root.parent != root)
    target = snapshot._local(str(root)).joinpath(*snapshot.PARTS[:2], "sessions.db")
    chain = tuple(snapshot._walk(target.parent))
    meta = target.lstat()
    stamp = _file(meta)
    _require(all(ino for _, ino in (*chain, stamp[0])) and target.resolve(strict=True) == target)
    for suffix in ("-journal", "-wal", "-shm"):
        try:
            target.with_name(target.name + suffix).lstat()
        except FileNotFoundError:
            continue
        raise ValueError
    identity = [os.path.normcase(str(target)), chain, stamp[0], getattr(meta, "st_birthtime_ns", None)]
    pin = hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode("ascii")).hexdigest()
    return target, pin, stamp


def binding(root: Path) -> str:
    """Metadata only, for trusted setup. No implicit enrollment or storage."""
    try:
        return _inspect(root)[1]
    except (OSError, ValueError, TypeError, RuntimeError):
        pass
    raise snapshot.Unavailable(_FAILURE)


def _image(target, stamp):
    # Only this handle ever sees the source. SQLite cannot reopen a substituted
    # path, create sidecars, recover a journal or change a byte in the project.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(target, flags), "rb") as stream:
        _require(_file(os.fstat(stream.fileno())) == stamp)
        raw = stream.read(stamp[1] + 1)
        _require(len(raw) == stamp[1] and _file(os.fstat(stream.fileno())) == stamp)
    _require(raw.startswith(b"SQLite format 3\0") and raw[18:20] == b"\x01\x01")
    return raw


def _rows(db, query):
    rows = db.execute(query, (_LIMIT + 1,)).fetchall()
    _check(len(rows) <= _LIMIT, "row-bound")
    return rows


def _flag(value):
    _require(type(value) is int and value in (0, 1))
    return bool(value)


def _here(cwd, root):
    # A cwd no path check accepts counts as another folder, never a refusal.
    try:
        return snapshot._local(cwd) == root
    except ValueError:
        return False


def _select(db, root, version):
    """Needed rows, then recorded rows here or with no folder in the room left, in id order.

    A recorded row elsewhere that nothing needs is skipped. One recorded row here is required.
    """
    _require(db.execute(_MALFORMED).fetchone() == (0,))
    needed = _rows(db, _SESSIONS[21 if version >= 21 else 20])
    taken = {row[0] for row in needed}
    matched = any(present == 1 and type(cwd) is str and cwd and _here(cwd, root)
                  for _, _, cwd, present in needed)
    room, kept = _LIMIT - len(needed), []
    if not (matched and room <= 0):
        with closing(db.execute(_RECORDED)) as cursor:
            for row in cursor:
                key, _, cwd, _ = row
                if key not in taken and type(cwd) is str:
                    here = bool(cwd) and _here(cwd, root)
                    matched = matched or here
                    if (here or not cwd) and len(kept) < room:
                        kept.append(row)
                if matched and len(kept) >= room:
                    break
    _check(matched, "no-session-here")
    return sorted(needed + kept, key=lambda row: row[0])


SCHEMAS = (20, 21, 22, 23, 24, 25, 26)  # store versions read; board_schema_test.py holds it to the skill's


def _schema(db):
    version, = db.execute("PRAGMA user_version").fetchone()
    _require(version in SCHEMAS)
    tables = {name: kind for schema, name, kind, *_ in db.execute("PRAGMA table_list") if schema == "main"}
    if version == 20:
        _require(not any(name.lower() in _QUEUE for name in tables))
    if version >= 23:  # sessions_msg_store.MSG_DDL: read for a count only
        _require(tables.get("messages") == "table")
    for table in _TABLES.union(_QUEUE if version >= 21 else ()):
        _require(tables.get(table) == "table")
        columns = db.execute(f"PRAGMA table_xinfo({table})").fetchall()
        _require(columns and all(row[6] == 0 for row in columns))
        if table in _QUEUE:
            _require([row[1:3] for row in columns] == [tuple(c.split()) for c in _QUEUE[table].split(", ")])
    return version


def _project(db, root, pin, links, titles, version):
    # sessions_store.read_sessions excludes has_file=0 placeholders. Keep them
    # as job owners only, with no jump to a nonexistent session.
    sessions = {}
    for key, name, cwd, present in _select(db, root, version):
        _require(type(key) is int and key > 0 and key not in sessions and type(cwd) is str)
        label = name.casefold().replace("_", " ").replace("-", " ") if isinstance(name, str) else ""
        name = next((role for role in _LABELS if label == role.lower() or label.endswith(" " + role.lower())),
                    "Session")
        sessions[key] = dict(id=f"{pin}:{key}", name=name, asks=[], unverified=True, present=_flag(present))
    if version >= 21:
        # sessions_notes_store.unread_count, grouped by the durable session key.
        # Unread notes are neither work nor requests. Triage needs live coordinator state.
        for owner, count in _rows(db, """
                SELECT owner, COUNT(*) FROM notes WHERE read_at IS NULL GROUP BY owner LIMIT ?"""):
            _require(type(owner) is int and owner in sessions)
            sessions[owner]["status"] = {"doing": f"{count} unread note" + ("s" if count != 1 else "")}
    # The store writes both clearance fields together. Project only recognised
    # origins and complete external clearances, even on a partial schema.
    jobs = []
    for (number, owner, stage, current, aside, held, plan, done, total,
         origin, cleared_at, cleared_by, title) in _rows(db, """
            SELECT id,owner,stage,current,set_aside IS NOT NULL,
                   EXISTS (SELECT 1 FROM job_after e JOIN jobs t ON t.id=e.after
                           WHERE e.job=jobs.id AND t.closed_at IS NULL),
                   plan_file IS NOT NULL AND plan_file <> '',plan_done,plan_total,
                   origin,cleared_at,cleared_by,
                   CASE WHEN typeof(title)='text' AND length(CAST(title AS BLOB))<=2048 THEN title END
            FROM jobs WHERE closed_at IS NULL AND typeof(origin)='text' AND (
                (origin COLLATE BINARY IN ('handover','queued','request','log','next')
                 AND cleared_at IS NULL AND cleared_by IS NULL)
                OR (origin COLLATE BINARY='external' AND cleared_by COLLATE BINARY='coordinator'
                    AND typeof(cleared_at)='text' AND length(cleared_at)=20
                    AND cleared_at NOT GLOB '0000-*'
                    AND cleared_at COLLATE BINARY=strftime('%Y-%m-%dT%H:%M:%SZ',cleared_at,'+0 seconds')))
            ORDER BY id LIMIT ?"""):
        _require(type(owner) is int and stage in (*projection._STAGES, "done"))
        row = sessions[owner]
        # A linked local viewer can show the same short display title as a
        # published board. Never fall back to raw job text or plan paths.
        label = projection._line(title, 160) if titles and title else ""
        jobs.append(dict(id=number, owner=dict(id=row["id"], name=row["name"]), title=label or "Open job",
                         origin=origin, clearedAt=cleared_at, clearedBy=cleared_by,
                         stage=stage, current=_flag(current), held=_flag(held), closedAt=None,
                         setAside="yes" if aside else None, plan=dict(done=done, total=total) if plan else None))

    # Never expose why/detail/commands or answer text. Dialog turns use
    # sessions_store.TURN_DIALOG. Only the running mod can establish "Now".
    asks = _rows(db, """
            SELECT session,id,CASE WHEN typeof(run)='text' THEN run <> '' END,turn,at_pc,later,blocks
            FROM asks a WHERE NOT EXISTS
                (SELECT 1 FROM ask_answers r WHERE r.session=a.session AND r.id=a.id)
            ORDER BY session,id LIMIT ?""")
    for sender, number, command, turn, pc, later, blocks in asks:
        _require(type(sender) is int and sessions[sender]["present"] and type(turn) is int and turn in (0, 1, 2))
        sessions[sender]["asks"].append(dict(id=number, run="command" if _flag(command) else "",
                                              why="Question", dialog=turn == 2, atPc=_flag(pc),
                                              later=_flag(later), blocks=blocks))
    board = dict(projectName="Local jobs", generatedAt=datetime.now(timezone.utc).isoformat(),
                 sessions=[s for s in sessions.values() if s["present"]], jobs=jobs, askSummary={"open": len(asks)})
    data = projection.project(board, links=links)
    for row in data["sessions"]:
        row["source"] = "Recorded session"  # neither schema guarantees a harness
    if version >= 23:
        # Uncollected messages in the project: a count, never a body, sender or label (S2 D6).
        unread, = db.execute("SELECT COUNT(*) FROM messages WHERE collected_at IS NULL").fetchone()
        _require(type(unread) is int and unread >= 0)
        data["messagesUnread"] = unread
    return data


def read(root: Path, *, links=False, expected=None, titles=False) -> dict:
    """Fresh read of one approved file. Missing pin, replacement or any uncertainty fails closed."""
    reason = None
    try:
        _require(isinstance(expected, str) and re.fullmatch("[0-9a-f]{64}", expected))
        target, pin, stamp = before = _inspect(root)
        _require(hmac.compare_digest(pin, expected))
        with closing(sqlite3.connect(":memory:", timeout=0)) as db:
            db.deserialize(_image(target, stamp))
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1024 * 1024)
            # The time budget covers the queries only. File checks and the read keep their
            # size bounds, so a slow disk or a scan on open never looks like tampering.
            deadline = monotonic() + _SECONDS
            db.set_progress_handler(lambda: monotonic() >= deadline, 1000)
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("PRAGMA query_only=ON")
            result = _project(db, root, pin, links, titles is True, _schema(db))
            _require(monotonic() < deadline)
        _require(_inspect(root) == before)
        return result
    except _Refused as refused:
        reason = refused.args[0] if refused.args and refused.args[0] in _REASONS else None
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, OverflowError, sqlite3.Error, AttributeError):
        pass
    raise snapshot.Unavailable(_FAILURE + (f" Reason: {reason}." if reason else ""), reason)
