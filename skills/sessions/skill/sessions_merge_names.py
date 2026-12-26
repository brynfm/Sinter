"""Names a merge leaves unclear: chats of other tools called like one of its chats, and a name that was merged away and
is taken again. Reads only, and never a refusal: a name may be used again. Part of sessions.py, one module per area."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path

import outside_hook_core as core
import role_identity as identity
import role_note_text as note_text
import sessions_msg_store as msg_store
import sessions_store as store
from sessions_base import _age
from sessions_files import _reading
from sessions_outside_rows import HARNESS_PREFIX

CALLED_ALIKE = '{name}: the {tool} chat {chat} is called {label}; name that one by its id'
MERGED_AWAY = '{name} was merged into {into} {age} ago (merge {number}).'
UNNAMED_TARGET = 'another chat'


def _without_tool(name: str) -> str:
    """`pi:terrain` as `terrain`: such a chat's name is its role with the tool before it."""
    return next((name.removeprefix(tool) for tool in (core.AG_HARNESS, core.PI_HARNESS) if name.startswith(tool)), name)


def _other_tools_chats(conn: store.Connection) -> list[tuple[str, str, str]]:
    """(id, tool, name) for every name a chat of another tool goes by; none of a Codex chat that has left."""
    live = {chat.member_id: chat for chat in msg_store.live_members(conn)}
    found = [(chat.member_id, chat.harness, chat.label) for chat in live.values()]
    with store.classified(conn.path):
        rows = conn.execute('SELECT conversation_id, name FROM sessions WHERE name IS NOT NULL ORDER BY id').fetchall()
        joined = conn.execute('SELECT member_id, harness, label, chat_member FROM role_members WHERE left_at IS NULL '
                              'ORDER BY role, member_id').fetchall()
    for row in rows:
        chat = row['conversation_id']
        tool = live[chat].harness if chat in live else next(
            (tool for prefix, tool in HARNESS_PREFIX.items() if chat.startswith(prefix)), None)
        if tool is not None:
            found.append((chat, tool, str(row['name'])))
    found += [(member['chat_member'] or member['member_id'], member['harness'], member['label']) for member in joined
              if member['harness'] not in identity.CLAUDE_ENV_ROWS
              and (member['chat_member'] is None or member['chat_member'] in live)]
    return found


def same_name_lines(conn: store.Connection, names: Iterable[str]) -> list[str]:
    """One line for each chat of another tool called like one of `names`, the tool's prefix apart, case apart."""
    chats = _other_tools_chats(conn)
    lines: list[str] = []
    for name in {name.casefold(): name for name in names if name}.values():
        alike = {chat: (tool, label) for chat, tool, label in reversed(chats)
                 if _without_tool(label).casefold() == name.casefold()}
        lines += [CALLED_ALIKE.format(name=note_text.one_line(name), tool=tool.capitalize(), chat=chat,
                                      label=note_text.one_line(label)) for chat, (tool, label) in sorted(alike.items())]
    return lines


def merged_away_line(conn: store.Connection, name: str | None, now: datetime,
                     is_private: Callable[[str], bool] | None = None) -> str | None:
    """What became of the chat that had `name`; None: no merge took that name. `is_private`: the check of a reader
    outside this project's Claude chats; a target it may not read is left unnamed."""
    found = store.merged_from(conn, name) if name else None
    if found is None:
        return None
    number, at, into = found
    said = [MERGED_AWAY.format(name=note_text.one_line(name), into=target, age=_age(at, now), number=number)
            for target in (note_text.one_line(into), UNNAMED_TARGET)]
    return next((line for line in said if is_private is None or not is_private(line)), None)


def say_merged_away(project: Path, name: str | None, now: datetime) -> None:
    """merged_away_line said to a Claude chat or the user, who may read every name here."""
    with _reading(project) as conn:
        line = merged_away_line(conn, name, now) if conn is not None else None
    if line is not None:
        print(line)
