"""The project's trust switch (S2, j686; owner 2026-12-17: one yes per project in place of a code per chat). On: a Codex
chat the user started in this project's main folder joins without a code. Off by default. Never for a worker, a
sub-agent, a chat an agent created or one revoked here: those still need a code. Part of sessions.py, one module per
area."""
from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

import sessions_codex_chats as codex_chats
import sessions_msg_store as msg_store
from sessions_base import Refusal
from sessions_files import _reading
from sessions_store import Connection, get_setting, set_setting, StoreError

SETTING = 'msg_trust'  # {'on': bool, 'at': stamp, 'by': a sessions row or 'user'}
BY_TRUST = 'trust'  # admitted_by of a chat the switch let in
BY_START = 'start'  # admitted_by of a chat the user's press started: for the coordinator's seat, or from an offer
BY_PRESS = 'press'  # admitted_by of a waiting chat the user let in by a press in VS Code
TRUSTED = 'Codex trust on since {at}, by {by}: a Codex chat the user opens in this folder joins messages without a code'
UNTRUSTED = "Codex trust off: a Codex chat needs a code the user hands over, unless the user's press let it in"
STAYS = 'Chats that joined stay members: msg members lists them, msg revoke <id> ends one.'


def since(conn: Connection) -> str | None:
    """When the switch went on; None = off, anything unclear included."""
    found = get_setting(conn, SETTING)
    at = found.get('at') if isinstance(found, dict) and found.get('on') is True else None
    return at if isinstance(at, str) else None


def switch(conn: Connection, on: bool, at: str, by: str) -> None:
    set_setting(conn, SETTING, {'on': on, 'at': at, 'by': by})
    msg_store.log(conn, at, None, 'trust on' if on else 'trust off', {'by': by})


def line(conn: Connection) -> str:
    at, found = since(conn), get_setting(conn, SETTING)
    by = str(found.get('by')) if isinstance(found, dict) else ''
    return (TRUSTED.format(at=at, by=f'session {by}' if by.isdigit() else 'the user') if at is not None
            else UNTRUSTED)


def lets_in(env: Mapping[str, str], project: Path, conn: Connection, thread_hash: str) -> bool:
    """The switch is on, this thread was never revoked here, and Codex's own file says the user opened it in exactly
    this project's main folder (never the shell's folder: any chat can cd)."""
    return since(conn) is not None and not msg_store.was_revoked(conn, thread_hash) and user_opened(env, project, thread_hash)


def user_opened(env: Mapping[str, str], project: Path, thread_hash: str) -> bool:
    """Codex's own file says the user opened this thread in exactly this project's main folder; anything unclear: False."""
    chat = codex_chats.find_chat(env, thread_hash)
    folder = codex_chats.user_folder(chat) if chat is not None else None
    return folder is not None and _same(folder, project)


def _same(first: Path, second: Path) -> bool:
    try:
        return os.path.normcase(first.resolve()) == os.path.normcase(second.resolve())
    except (OSError, ValueError):  # ValueError: a folder no path can be
        return False


def board_lines(caller_root: Path) -> list[str]:
    """The board's line while the switch is on, from the store the msg verbs open; the board goes on without it."""
    project = msg_store.readable_root(caller_root)
    if project is None:
        return []
    try:
        with _reading(project) as conn:
            return [line(conn)] if conn is not None and since(conn) is not None else []
    except (Refusal, StoreError):
        return []
