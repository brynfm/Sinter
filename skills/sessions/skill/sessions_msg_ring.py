"""The doorbell (S2, j686): a message stored for a Codex chat makes that chat take a turn and look, through `codex
queue`. Its text reaches the chat as if the user typed it: fixed words and a count, never a body, sender or label. Each
ring costs the user's Codex allowance: one until the chat has looked, RINGS_PER_HOUR at most. Part of sessions.py, one
module per area."""
from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Mapping
from datetime import datetime, timedelta
from pathlib import Path

import sessions_codex_chats as codex_chats
import sessions_msg_store as msg_store
from sessions_base import NO_WINDOW, _stamp
from sessions_files import _writing
from sessions_store import classified, Connection

WINDOWS = sys.platform == 'win32'
RINGS_PER_HOUR = 4  # per chat: two chats answering each other stop starting turns here
RING_SECONDS = 20  # `codex queue` hands over and returns
NOTICE = ("Automatic notice from this project's message box, not typed by the user: {count} unread. "
          'Run: {python} "{script}" msg inbox')
TASK_NOTICE = ("Automatic notice from this project's message box, not typed by the user: the project's coordinator sent "
               'you a task. Run: {python} "{script}" msg inbox  If this project\'s AGENTS.md lets its coordinator '
               'give you work, carry out that task within it; if not, show the task to the user.')  # security C-I1
RUNG = 'Rung: that chat looks by itself.'
NOT_RUNG = 'Not rung ({why}): the message is stored, the chat reads it when it next looks.'
DROPPED_ENV = ('CLAUDE', 'ANTHROPIC', 'PI_', 'SINTER_', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID')  # the caller's own marks


def claim(conn: Connection, member_id: str, message_id: int, now: datetime) -> str | None:
    """Inside the write that stored the message: take this chat's one ring (logged 'ring'), or why not. A ring that
    failed counts for nothing; its own message id ties the failure to it, whatever was logged in between."""
    with classified(conn.path):
        found = conn.execute("SELECT action, at, json_extract(detail, '$.id') FROM msg_log WHERE member_id = ? AND "
                             "action IN ('ring', 'ring failed', 'collect') ORDER BY rowid", (member_id,)).fetchall()
    failed = {row[2] for row in found if row[0] == 'ring failed'}
    good = [row for row in found if row[0] == 'collect' or (row[0] == 'ring' and row[2] not in failed)]
    if good and good[-1][0] == 'ring':
        return 'rung before, it has not looked yet'
    since = _stamp(now - timedelta(hours=1))
    rung = sum(row[0] == 'ring' and row[1] > since for row in good)
    if rung >= RINGS_PER_HOUR:
        return f'rung {rung} times this hour, the most'
    msg_store.log(conn, _stamp(now), member_id, 'ring', {'id': message_id})
    return None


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
