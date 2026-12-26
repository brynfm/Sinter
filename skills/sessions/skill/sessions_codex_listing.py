"""The listing's block "Codex chats": each admitted chat with an open job or a role. Part of sessions.py, one module per
area."""
from __future__ import annotations

import textwrap
from pathlib import Path

import role_note_text as note_text
import sessions_msg_store as msg_store
import sessions_role_work as work
import sessions_store as store
from sessions_base import DATABASE, Refusal
from sessions_files import _reading
from sessions_outside_rows import OUTSIDE
from sessions_seat_lines import listing_seat_lines

HEADING = 'Codex chats ({count}):'
NO_CLAUDE = 'No Claude chat is listed: {folder} is not there.'
TITLE_SHOWN = 60


def chat_cells(project: Path) -> list[tuple[str, ...]]:
    """Label, id, last use, role, current job and open jobs of each; [] where no store is read."""
    try:
        folder = msg_store.task_root(project)
        if not (folder / DATABASE).is_file():
            return []
        with _reading(folder) as conn:
            return [] if conn is None else [cells for chat in msg_store.live_members(conn)
                                            if (cells := _cells(conn, chat)) is not None]
    except (Refusal, store.StoreError):  # a listing goes on without the block
        return []


def _cells(conn: store.Connection, chat: msg_store.ChatMember) -> tuple[str, ...] | None:
    if chat.state != 'member':
        return None
    row, held = store.key_of(conn, chat.member_id), msg_store.roles_held_by(conn, chat.member_id)
    jobs = store.open_jobs(conn, row) if row is not None else []
    if row is not None and not work.building_seats(conn, row):  # the rest is a role's, left there
        listed = work.own_jobs(conn, row)
        jobs = [job for job in jobs if job['id'] in listed]
    if not jobs and not held:
        return None
    current = next((job for job in jobs if job['current']), None)
    title = 'no current job'
    if current is not None:  # the chat may have written it
        said = textwrap.shorten(note_text.one_line(current['title']), TITLE_SHOWN, placeholder=' ...')
        title = f'j{current["id"]} {OUTSIDE} "{said}"'
    last = msg_store.last_use(conn, chat.member_id)
    return (note_text.one_line(chat.label), note_text.one_line(chat.member_id),
            f'last message {note_text.short_moment(last)}' if last else 'no message yet',
            ', '.join(map(note_text.one_line, held)) or 'no role', f'{title} ({len(jobs)} open)')


def no_claude_lines(root: Path, project: Path, block: list[str]) -> str:
    return '\n'.join([*block, *listing_seat_lines(project), NO_CLAUDE.format(folder=(root / 'sessions').as_posix())])
