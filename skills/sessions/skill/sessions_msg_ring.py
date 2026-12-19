"""The doorbell (S2, j686): a message stored for a Codex chat makes that chat take a turn and look, through `codex
queue`. Its text reaches the chat as if the user typed it: fixed words and a count, never a body, sender or label. Each
ring costs the user's Codex allowance: one until the chat has looked, RINGS_PER_HOUR dues at most. j772 (d545, d547): with
a ticker (the mod's tick, ring-ticker mark) a ring waits SETTLE_SECONDS so messages ride one ring; a capped one waits
until the hour frees; sessions_msg_ring_due fires them. Part of sessions.py, one module per area."""
from __future__ import annotations

import dataclasses
import shutil
import subprocess
import sys
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sessions_codex_chats as codex_chats
import sessions_msg_store as msg_store
from sessions_base import NO_WINDOW, _parse_stamp, _stamp
from sessions_files import _writing
from sessions_store import classified, Connection

WINDOWS = sys.platform == 'win32'
RINGS_PER_HOUR = 8  # ring dues per chat per hour (d545): two chats answering each other stop here; fired <= 9
SETTLE_SECONDS = 60  # d547: with a ticker a ring waits this long, so a burst rides one ring (fires 1-3 min later)
RING_SECONDS = 20  # `codex queue` hands over and returns
NOTICE = ("Automatic notice from this project's message box, not typed by the user: {count} unread. "
          'Run: {python} "{script}" msg inbox')
TASK_NOTICE = ("Automatic notice from this project's message box, not typed by the user: the project's coordinator sent "
               'you a task. Run: {python} "{script}" msg inbox  If this project\'s AGENTS.md lets its coordinator '
               'give you work, carry out that task within it; if not, show the task to the user.')  # security C-I1
RUNG = 'Rung: that chat looks by itself.'
NOT_RUNG = 'Not rung ({why}): the message is stored, the chat reads it when it next looks.'
RING_DUE = 'Ring due {at} UTC: that chat looks then.'
RING_DUE_NO_TICKER = 'Ring due {at} UTC: at the next sessions.py msg ring after then, that chat looks.'
RIDES = 'Rides on the ring due {at} UTC.'
EARLIEST = datetime.min.replace(tzinfo=timezone.utc)  # an unreadable stamp: outside every window
LOOK_BACK = timedelta(hours=2)  # a due is at most an hour and a settle after its claim; past it: expired (T1 I1)
RELEASED = ('ring failed', 'ring dropped')  # a ring that counts for nothing: claim given back (j772 S1 I3)
DROPPED_ENV = ('CLAUDE', 'ANTHROPIC', 'PI_', 'SINTER_', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID')  # the caller's own marks


@dataclasses.dataclass(frozen=True)
class Claimed:
    """claim's answer: ring at once (after the write), or the line to print instead."""
    ring_now: bool
    line: str | None = None


@dataclasses.dataclass(frozen=True)
class RingRow:
    action: str  # 'ring' (claimed; `due` set: pending), 'rung' (pending fired), RELEASED, or 'collect'
    at: datetime
    message_id: int | None
    due: datetime | None


def ring_rows(conn: Connection, member_id: str) -> list[RingRow]:
    """The chat's ring and collect lines, oldest first."""
    with classified(conn.path):
        found = conn.execute("SELECT action, at, json_extract(detail, '$.id'), json_extract(detail, '$.due') FROM "
                             "msg_log WHERE member_id = ? AND action IN ('ring', 'rung', 'ring failed', 'ring dropped', "
                             "'collect') ORDER BY rowid", (member_id,)).fetchall()
    return [RingRow(action, _parse_stamp(at) or EARLIEST, number, _parse_stamp(due) if due else None)
            for action, at, number, due in found]


def pending_ids(rows: list[RingRow]) -> list[int]:
    """Claimed rings with a due, neither fired nor released."""
    closed = {row.message_id for row in rows if row.action in ('rung', *RELEASED)}
    return [row.message_id for row in rows if row.action == 'ring' and row.due is not None and row.message_id is not None
            and row.message_id not in closed]


def claim(conn: Connection, member_id: str, message_id: int, now: datetime, ticker: bool = False) -> Claimed:
    """Inside the write that stored the message: this chat's ring (logged 'ring'), at once or pending (`due`), or the
    ring it rides on. A released ring (RELEASED, matched by its message id) counts for nothing."""
    rows = ring_rows(conn, member_id)
    pending = set(pending_ids(rows))
    dead: list[tuple[RingRow, str]] = []
    for index, row in enumerate(rows):  # a dead pending ring: this claim replaces it
        if row.action != 'ring' or row.message_id not in pending:
            continue
        if row.at <= now - LOOK_BACK:  # T1 I1: no trigger fired it in time; fire_due no longer reads it
            dead.append((row, 'expired'))
        elif any(later.action == 'collect' for later in rows[index + 1:]):  # S1 I4: the chat looked past it
            dead.append((row, 'looked'))
    for row, why in dead:
        msg_store.log(conn, _stamp(now), member_id, 'ring dropped', {'id': row.message_id, 'why': why})
    rows += [RingRow('ring dropped', now, row.message_id, None) for row, _ in dead]
    released = {row.message_id for row in rows if row.action in RELEASED}
    good = [row for row in rows if row.action == 'collect' or (row.action == 'ring' and row.message_id not in released)]
    if good and good[-1].action == 'ring':
        last = good[-1]
        rides_pending = last.message_id in pending_ids(rows)
        return Claimed(False, RIDES.format(at=_clock(last.due)) if rides_pending and last.due is not None
                       else NOT_RUNG.format(why='rung before, it has not looked yet'))
    ref = now + timedelta(seconds=SETTLE_SECONDS) if ticker else now
    times = sorted(row.due or row.at for row in good if row.action == 'ring')
    window = [moment for moment in times if ref - timedelta(hours=1) < moment <= ref]
    due = ref if len(window) < RINGS_PER_HOUR else window[len(window) - RINGS_PER_HOUR] + timedelta(hours=1)
    if due <= now:
        msg_store.log(conn, _stamp(now), member_id, 'ring', {'id': message_id})
        return Claimed(True)
    msg_store.log(conn, _stamp(now), member_id, 'ring', {'id': message_id, 'due': _stamp(due)})
    return Claimed(False, (RING_DUE if ticker else RING_DUE_NO_TICKER).format(at=_clock(due)))


def _clock(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime('%H:%M')


def ring(env: Mapping[str, str], project: Path, chat: msg_store.ChatMember, message_id: int, count: int, now: datetime,
         is_task: bool = False) -> str:
    """After that write: ring the chat; the line to print. A failed ring gives the claim back (the next message may
    ring again)."""
    why = _ring(env, chat.thread_hash, count, is_task)
    if why is None:
        return RUNG
    with _writing(project) as conn:
        msg_store.log(conn, _stamp(now), chat.member_id, 'ring failed', {'id': message_id, 'why': why})
    return NOT_RUNG.format(why=why)


def _ring(env: Mapping[str, str], thread_hash: str, count: int, is_task: bool) -> str | None:
    program = codex_program()
    if program is None:
        return 'no codex command found'
    chat = codex_chats.find_chat(env, thread_hash)
    if chat is None:
        return 'its chat file was not found'
    notice = (TASK_NOTICE if is_task else NOTICE).format(
        count=count, python='python' if WINDOWS else 'python3', script=Path(__file__).with_name('sessions.py').as_posix())
    kept = {key: value for key, value in env.items() if not key.upper().startswith(DROPPED_ENV)}
    return run([*program, 'queue', '--thread', chat.thread, '--message', notice], kept)


def codex_program() -> list[str] | None:
    """The argv start of the Codex CLI. npm's Windows shim is a .cmd, which cmd.exe would parse: node and its script
    instead."""
    found = shutil.which('codex')
    if found is None or Path(found).suffix.lower() not in ('.cmd', '.bat'):
        return [found] if found is not None else None
    folder = Path(found).parent
    script = folder / 'node_modules' / '@openai' / 'codex' / 'bin' / 'codex.js'
    node = str(folder / 'node.exe') if (folder / 'node.exe').is_file() else shutil.which('node')
    return [node, str(script)] if node is not None and script.is_file() else None


def run(argv: list[str], env: Mapping[str, str]) -> str | None:
    """None: Codex took it; else why not. An argument list, no shell (tests: a seam)."""
    try:
        done = subprocess.run(argv, env=dict(env), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=RING_SECONDS,
                              creationflags=NO_WINDOW if WINDOWS else 0)
    except subprocess.TimeoutExpired:
        return f'codex did not answer in {RING_SECONDS} s'
    except OSError:
        return 'codex did not start'
    return None if done.returncode == 0 else f'codex ended with code {done.returncode}'
