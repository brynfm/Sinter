"""Pending Codex rings (j772, d545 d547; spec docs/2026-12-18-codex-ring-deferred-spec.md): the ticker mark that lets a
ring wait, the read-only check for rings due and not held by the chat's open work (sessions_msg_done), the detached `sessions.py msg ring` child that fires them (tick and the
msg verbs never wait on `codex queue`: the mod gives a tick 20 s), and `fire_due`. Part of sessions.py."""
from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import sessions_msg_done as msg_done
import sessions_msg_ring as msg_ring
import sessions_msg_store as msg_store
import sessions_msg_task as msg_task
import sessions_msg_unread as msg_unread
from sessions_base import DATABASE, DETACHED_PROCESS, NO_WINDOW, _stamp
from sessions_directory import find_caller
from sessions_files import _reading, _writing, refuse_gone, write_atomic
from sessions_halt import standing_in
from sessions_store import Connection, StoreBusy

TICKER_FILE = 'ring-ticker'  # beside the store; the coordinator's beat watches the database only (S1 I1)
TICKER_FRESH_SECONDS = 300  # the mod ticks every 2 min: a mark this fresh = a ticker runs
TICKER_TOUCH_SECONDS = 60  # one touch a minute at most
NONE_DUE = 'No ring to send now.'
BY_ITSELF = ('msg', 'ring', '--by-itself')  # what the tick and the beat start
AT_WORK = 'That chat is at work on m{id}: rung when it is done, between {earliest} and {latest} UTC.'


def ticker_path(project: Path) -> Path:
    return (project / DATABASE).parent / TICKER_FILE


def ticker_present(project: Path, now: datetime) -> bool:
    try:
        touched = ticker_path(project).stat().st_mtime
    except OSError:
        return False
    return now.timestamp() - touched < TICKER_FRESH_SECONDS


def is_fired_here(conn: Connection, project: Path, now: datetime) -> bool:
    """Whether a ring that waits goes out by itself: a Claude chat ticks, or a VS Code window beats."""
    from sessions_beat import is_window_near  # call time: it sits above this part
    return ticker_present(project, now) or is_window_near(conn, now)


def touch_ticker(project: Path, now: datetime) -> None:
    mark = ticker_path(project)
    try:
        if now.timestamp() - mark.stat().st_mtime < TICKER_TOUCH_SECONDS:
            return
    except OSError:
        pass
    write_atomic(mark, '')  # a new file: a write into the old one would follow a link
    os.utime(mark, (now.timestamp(), now.timestamp()))


def due_rings(conn: Connection, now: datetime, is_fired: bool) -> dict[str, int]:
    """Pending rings due by now, one per chat (its newest), by member id: not held while the chat works on what it read.
    Held only where `is_fired_here`: nothing else fires a held ring later."""
    due: dict[str, tuple[int, datetime]] = {}
    for member, rows in msg_ring.rows_by_chat(conn, _stamp(now - msg_ring.READS_BACK)).items():
        for row in msg_ring.standing(rows):
            if row.pending is not None and row.pending <= now and row.message_id is not None:
                due[member] = (row.message_id, row.pending)
    return {member: number for member, (number, moment) in due.items()
            if not (is_fired and now < moment + msg_done.HELD_AT_MOST and msg_done.hold(conn, member, now))}


def at_work_line(conn: Connection, chat: str, claimed: msg_ring.Claimed, now: datetime, is_fired: bool) -> str | None:
    """Send's line when that chat's open work holds the pending ring; None: claimed's own line."""
    held = msg_done.hold(conn, chat, now) if is_fired and claimed.due is not None else None
    if held is None or held.message is None or claimed.due is None:
        return None
    return AT_WORK.format(id=held.message, earliest=msg_ring.clock(max(claimed.due, now)),
                          latest=msg_ring.clock(claimed.due + msg_done.HELD_AT_MOST))


def any_due(project: Path, now: datetime, by_itself: bool = False) -> bool:
    """`by_itself`: no person or chat asked just now, so the user's stop holds it; the rings stay due."""
    with _reading(project) as conn:
        return (conn is not None and not (by_itself and standing_in(conn) is not None)
                and bool(due_rings(conn, now, is_fired_here(conn, project, now))))


def spawn(folder: Path, env: Mapping[str, str], words: tuple[str, ...] = ('msg', 'ring')) -> bool:
    """`sessions.py <words>` in `folder`, detached: the caller never waits (tests: a seam)."""
    command = [sys.executable, str(Path(__file__).with_name('sessions.py')), *words]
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


def fire_due(project: Path, env: Mapping[str, str], now: datetime, by_itself: bool = False) -> list[str]:
    """In one write: each due ring taken ('rung'), or dropped when its chat left or has nothing unread it is rung for; after the
    commit, `codex queue` for each taken one (one that fails is due again, msg_ring.ring). One line per chat. `by_itself`: any_due's, asked
    again in this write, which may have waited for a stop to be saved."""
    fire: list[tuple[msg_store.ChatMember, int, int, bool]] = []
    lines: list[str] = []
    stamp = _stamp(now)
    with _writing(project) as conn:
        if by_itself and standing_in(conn) is not None:
            return []
        for member, number in due_rings(conn, now, is_fired_here(conn, project, now)).items():
            chat = msg_store.chat_member(conn, member)
            held = msg_store.roles_held_by(conn, member)
            count = msg_store.count_uncollected(conn, to_member=member) + sum(
                msg_store.count_uncollected(conn, to_role=role) for role in held)
            unread = msg_store.uncollected(conn, [member], held, count)
            why = ('chat gone' if chat is None or chat.state != 'member' else 'nothing unread' if count == 0 else
                   'only quiet ones unread' if all(msg_unread.is_quiet(conn, message) for message in unread) else None)
            for other in _older_pending(conn, member, number):  # one ring per chat: older ones ride on it
                msg_store.log(conn, stamp, member, 'ring dropped', {'id': other, 'why': 'superseded'})
            if why is not None:
                msg_store.log(conn, stamp, member, 'ring dropped', {'id': number, 'why': why})
                lines.append(f'{member}: ring dropped ({why}).')
                continue
            task = any(msg_task.is_task(conn, message) for message in unread)
            msg_store.log(conn, stamp, member, 'rung', {'id': number})
            fire.append((chat, number, count, task))  # type: ignore[arg-type]  # chat is a member here
    for chat, number, count, task in fire:
        try:
            said = msg_ring.ring(env, project, chat, number, count, now, task)
        except Exception as error:  # noqa: BLE001 - all are logged as rung: the others would never be
            said = msg_ring.NOT_RUNG.format(why='the store was busy' if isinstance(error, StoreBusy) else type(error).__name__)
        lines.append(f'{chat.member_id}: {said}')
    return lines


def _older_pending(conn: Connection, member: str, newest: int) -> list[int]:
    return [row.message_id for row in msg_ring.standing(msg_ring.ring_rows(conn, member))
            if row.pending is not None and row.message_id is not None and row.message_id != newest]


def store_project(root: Path, env: Mapping[str, str]) -> tuple[Path, Path] | None:
    """(the caller's folder, the msg store's folder), or None when there is no store."""
    folder = find_caller(root, env, need_records=False).root
    project = msg_store.msg_root(folder)
    if (project / DATABASE).is_file():
        return folder, project
    refuse_gone(project / DATABASE)
    return None


def run_ring(root: Path, env: Mapping[str, str], now: datetime, by_itself: bool = False) -> int:
    """`msg ring`: fire the rings due now, in the foreground (the no-mod path, and the detached child: BY_ITSELF)."""
    found = store_project(root, env)
    lines = fire_due(found[1], env, now, by_itself) if found is not None else []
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
        count = len(due_rings(conn, now, True)) if conn is not None and standing_in(conn) is None else 0
    if count:
        spawn(folder, env, BY_ITSELF)
    return {'due': count}
