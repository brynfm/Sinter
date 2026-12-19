"""Pending Codex rings (j772, d545 d547; spec docs/2026-12-18-codex-ring-deferred-spec.md): the ticker mark that lets a
ring wait, the read-only check for rings due, the detached `sessions.py msg ring` child that fires them (tick and the
msg verbs never wait on `codex queue`: the mod gives a tick 20 s), and `fire_due`. Part of sessions.py."""
from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import sessions_msg_ring as msg_ring
import sessions_msg_store as msg_store
import sessions_msg_task as msg_task
from sessions_base import DATABASE, DETACHED_PROCESS, NO_WINDOW, _parse_stamp, _stamp
from sessions_directory import find_caller
from sessions_files import _reading, _writing
from sessions_store import classified, Connection

TICKER_FILE = 'ring-ticker'  # beside the store; the coordinator's beat watches the database only (S1 I1)
TICKER_FRESH_SECONDS = 300  # the mod ticks every 2 min: a mark this fresh = a ticker runs
TICKER_TOUCH_SECONDS = 60  # one touch a minute at most
NONE_DUE = 'No ring due.'


def ticker_path(project: Path) -> Path:
    return (project / DATABASE).parent / TICKER_FILE


def ticker_present(project: Path, now: datetime) -> bool:
    try:
        touched = ticker_path(project).stat().st_mtime
    except OSError:
        return False
    return now.timestamp() - touched < TICKER_FRESH_SECONDS


def touch_ticker(project: Path, now: datetime) -> None:
    mark = ticker_path(project)
    try:
        if now.timestamp() - mark.stat().st_mtime < TICKER_TOUCH_SECONDS:
            return
    except OSError:
        pass
    mark.write_bytes(b'')
    os.utime(mark, (now.timestamp(), now.timestamp()))


def due_rings(conn: Connection, now: datetime) -> dict[str, int]:
    """Pending rings due by now, one per chat (its newest), by member id: neither fired nor released."""
    with classified(conn.path):
        found = conn.execute("SELECT member_id, action, json_extract(detail, '$.id'), json_extract(detail, '$.due') "
                             "FROM msg_log WHERE at > ? AND action IN ('ring', 'rung', 'ring failed', 'ring dropped') "
                             'ORDER BY rowid', (_stamp(now - msg_ring.LOOK_BACK),)).fetchall()
    closed = {(member, number) for member, action, number, _ in found if action != 'ring'}
    due: dict[str, int] = {}
    for member, action, number, when in found:
        moment = _parse_stamp(when) if when else None
        if action == 'ring' and moment is not None and moment <= now and (member, number) not in closed:
            due[member] = number
    return due


def any_due(project: Path, now: datetime) -> bool:
    with _reading(project) as conn:
        return conn is not None and bool(due_rings(conn, now))


def spawn(folder: Path, env: Mapping[str, str]) -> bool:
    """`sessions.py msg ring` in `folder`, detached: the caller never waits (tests: a seam)."""
    command = [sys.executable, str(Path(__file__).with_name('sessions.py')), 'msg', 'ring']
    options: dict = {'stdin': subprocess.DEVNULL, 'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL,
                     'close_fds': True, 'cwd': str(folder), 'env': dict(env)}
    if sys.platform == 'win32':
        options['creationflags'] = DETACHED_PROCESS | NO_WINDOW
    else:
        options['start_new_session'] = True
    try:
        subprocess.Popen(command, **options)
    except OSError:
        return False
    return True


def kick(folder: Path, project: Path, env: Mapping[str, str], now: datetime) -> bool:
    """After a msg verb's own write (S1 I2): a ring due -> the detached child fires it. True when one started. Best
    effort (T1 I2): never raises, so the verb's committed output (an inbox's collected messages) always prints."""
    try:
        return any_due(project, now) and spawn(folder, env)
    except Exception:  # noqa: BLE001 - the next tick or msg verb tries again
        return False


def fire_due(project: Path, env: Mapping[str, str], now: datetime) -> list[str]:
    """In one write: each due ring taken ('rung'), or dropped when its chat left or has nothing unread; after the
    commit, `codex queue` for each taken one (a failure gives the claim back, msg_ring.ring). One line per chat."""
    fire: list[tuple[msg_store.ChatMember, int, int, bool]] = []
    lines: list[str] = []
    stamp = _stamp(now)
    with _writing(project) as conn:
        for member, number in due_rings(conn, now).items():
            chat = msg_store.chat_member(conn, member)
            held = msg_store.roles_held_by(conn, member)
            count = msg_store.count_uncollected(conn, to_member=member) + sum(
                msg_store.count_uncollected(conn, to_role=role) for role in held)
            why = 'chat gone' if chat is None or chat.state != 'member' else 'nothing unread' if count == 0 else None
            for other in _older_pending(conn, member, number):  # one ring per chat: older ones ride on it
                msg_store.log(conn, stamp, member, 'ring dropped', {'id': other, 'why': 'superseded'})
            if why is not None:
                msg_store.log(conn, stamp, member, 'ring dropped', {'id': number, 'why': why})
                lines.append(f'{member}: ring dropped ({why}).')
                continue
            task = any(msg_task.is_task(conn, message) for message in msg_store.uncollected(conn, [member], held, count))
            msg_store.log(conn, stamp, member, 'rung', {'id': number})
            fire.append((chat, number, count, task))  # type: ignore[arg-type]  # chat is a member here
    for chat, number, count, task in fire:
        lines.append(f'{chat.member_id}: {msg_ring.ring(env, project, chat, number, count, now, task)}')
    return lines


def _older_pending(conn: Connection, member: str, newest: int) -> list[int]:
    rows = msg_ring.ring_rows(conn, member)
    return [number for number in msg_ring.pending_ids(rows) if number != newest]


def store_project(root: Path, env: Mapping[str, str]) -> tuple[Path, Path] | None:
    """(the caller's folder, the msg store's folder), or None when there is no store."""
    folder = find_caller(root, env, need_records=False).root
    project = msg_store.msg_root(folder)
    return (folder, project) if (project / DATABASE).is_file() else None


def run_ring(root: Path, env: Mapping[str, str], now: datetime) -> int:
    """`msg ring`: fire the rings due now, in the foreground (the no-mod path, and the detached child)."""
    found = store_project(root, env)
    lines = fire_due(found[1], env, now) if found is not None else []
    print('\n'.join(lines) if lines else NONE_DUE)
    return 0


def tick_part(root: Path, env: Mapping[str, str], now: datetime) -> dict[str, int]:
    """tick's `rings` part: touch the ticker mark; a ring due -> the detached child. Writes no database row."""
    found = store_project(root, env)
    if found is None:
        return {'due': 0}
    folder, project = found
    touch_ticker(project, now)
    with _reading(project) as conn:
        count = len(due_rings(conn, now)) if conn is not None else 0
    if count:
        spawn(folder, env)
    return {'due': count}
