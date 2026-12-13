"""Read the local schema-20 queue. Never combine it with published board rows.

The caller must keep an independently approved binding outside the checkout.
Schema 20 has no authenticated project identity. A cwd is only a consistency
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
_TABLES = {"sessions", "jobs", "job_after", "asks", "ask_answers", "relayed_answers"}
# Names, like titles and questions, are arbitrary text in the store. Emit
# only recognized role labels. A label confers no authority or connection.
_LABELS = ("Coordinator", "Project Manager", "PM", "Tests", "Security", "Backup",
           "Design", "Review", "Build", "Development", "Dev", "Docs", "Research",
           "Verification", "QA", "Export", "Pi", "Support")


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
    _require(len(rows) <= _LIMIT)
    return rows


def _flag(value):
    _require(type(value) is int and value in (0, 1))
    return bool(value)


def _project(db, root, pin, links, titles):
    # sessions_store.read_sessions excludes has_file=0 placeholders. Keep them
    # as job owners only, with no jump to a nonexistent session.
    sessions = {}
    matched = False
    for key, name, cwd, present in _rows(db, """
            SELECT id, CASE WHEN length(CAST(name AS BLOB)) <= 80 AND name <> conversation_id
                               AND name <> substr(conversation_id,1,8) THEN name END,
                   CASE WHEN length(CAST(cwd AS BLOB)) <= 4096 THEN cwd END, has_file
            FROM sessions ORDER BY id LIMIT ?"""):
        _require(type(key) is int and key > 0 and key not in sessions and type(cwd) is str)
        if cwd:
            _require(snapshot._local(cwd) == root)
            matched |= bool(present)
        label = name.casefold().replace("_", " ").replace("-", " ") if isinstance(name, str) else ""
        name = next((role for role in _LABELS if label == role.lower() or label.endswith(" " + role.lower())),
                    "Session")
        sessions[key] = dict(id=f"{pin}:{key}", name=name, asks=[], unverified=True, present=_flag(present))
    _require(matched)
    # The same visibility and open-dependency predicates as sessions_store
    # and sessions_projects. No job bodies, plan paths or ledger reads.
    jobs = []
    for number, owner, stage, current, aside, held, plan, done, total, title in _rows(db, """
            SELECT id,owner,stage,current,set_aside IS NOT NULL,
                   EXISTS (SELECT 1 FROM job_after e JOIN jobs t ON t.id=e.after
                           WHERE e.job=jobs.id AND t.closed_at IS NULL),
                   plan_file IS NOT NULL AND plan_file <> '',plan_done,plan_total,
                   CASE WHEN typeof(title)='text' AND length(CAST(title AS BLOB))<=2048 THEN title END
            FROM jobs WHERE closed_at IS NULL AND (origin <> 'external' OR cleared_at IS NOT NULL)
            ORDER BY id LIMIT ?"""):
        _require(type(owner) is int and stage in (*projection._STAGES, "done"))
        row = sessions[owner]
        # A linked local viewer can show the same short display title as a
        # published board. Never fall back to raw job text or plan paths.
        label = projection._line(title, 160) if titles and title else ""
        jobs.append(dict(id=number, owner=dict(id=row["id"], name=row["name"]), title=label or "Open job",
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
        row["source"] = "Recorded session"  # schema 20 does not guarantee a harness
    return data


def read(root: Path, *, links=False, expected=None, titles=False) -> dict:
    """Fresh read of one approved file. Missing pin, replacement or any uncertainty fails closed."""
    try:
        deadline = monotonic() + _SECONDS
        _require(isinstance(expected, str) and re.fullmatch("[0-9a-f]{64}", expected))
        target, pin, stamp = before = _inspect(root)
        _require(hmac.compare_digest(pin, expected))
        with closing(sqlite3.connect(":memory:", timeout=0)) as db:
            db.deserialize(_image(target, stamp))
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1024 * 1024)
            db.set_progress_handler(lambda: monotonic() >= deadline, 1000)
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("PRAGMA query_only=ON")
            _require(db.execute("PRAGMA user_version").fetchone() == (20,))
            tables = {name for schema, name, kind, *_ in db.execute("PRAGMA table_list")
                      if schema == "main" and kind == "table"}
            _require(_TABLES <= tables)
            for table in _TABLES:
                _require(all(row[6] == 0 for row in db.execute(f"PRAGMA table_xinfo({table})")))
            result = _project(db, root, pin, links, titles is True)
        _require(_inspect(root) == before and monotonic() < deadline)
        return result
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, OverflowError, sqlite3.Error, AttributeError):
        pass
    raise snapshot.Unavailable(_FAILURE)
