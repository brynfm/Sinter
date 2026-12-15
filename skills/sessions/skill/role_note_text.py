"""Role note text (j508 spec D5, D8): a release note rendered (fact slots first, then free text, capped) and the role
lines a Claude session sees at start. Stdlib only, no sessions import: hooks/compact-handoff.py loads it."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping

NOTE_LINES_MAX = 60  # whole rendered note, facts included


def render_note(facts: Mapping[str, object], text: str) -> str:
    """Each fact slot as `<slot>: <value>` (an error string shown as is), then the free text; capped at NOTE_LINES_MAX
    lines."""
    lines: list[str] = []
    for slot, value in facts.items():
        shown = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        lines.extend(f'{slot}: {shown}'.splitlines() or [f'{slot}:'])
    lines.extend(text.splitlines())
    return '\n'.join(lines[:NOTE_LINES_MAX])


def _member_roles(conn: sqlite3.Connection, session_id: str) -> list[tuple[str, str]]:
    """(role, member_id) of every active Claude member row this conversation id names (current or former id)."""
    found = conn.execute(
        'SELECT m.role, m.member_id FROM role_members AS m WHERE m.left_at IS NULL AND m.session_row IN '
        '(SELECT id FROM sessions WHERE conversation_id = ? UNION SELECT session FROM former_ids WHERE conversation_id = ?) '
        'ORDER BY m.role', (session_id, session_id))
    return [(str(role), str(member)) for role, member in found]


def _former(conn: sqlite3.Connection, role: str, member: str) -> tuple[str, int] | None:
    """(at, revision) of the latest seat change taking the seat from `member` to someone else, when it is the latest.
    A row with no `to` (a kept claim, logged at the same revision) moved no seat: passed over (F-M6)."""
    for at, revision, detail in conn.execute("SELECT at, revision, detail FROM role_log WHERE role = ? AND action IN "
                                             "('claim', 'release', 'takeover') ORDER BY revision DESC, rowid DESC",
                                             (role,)):
        try:
            moved = json.loads(detail)
        except ValueError:
            return None
        if not isinstance(moved, dict) or 'to' not in moved:
            continue
        if moved.get('from') == member and moved.get('to') != member:
            return str(at), int(revision)
        return None
    return None


def session_role_lines(conn: sqlite3.Connection, session_id: str) -> list[str]:
    """One line (holder: line + note) per role this session is a member of (spec D8)."""
    lines: list[str] = []
    for role, member in _member_roles(conn, session_id):
        seat = conn.execute('SELECT b.holder, b.since, b.revision, m.harness FROM role_bindings AS b LEFT JOIN '
                            'role_members AS m ON m.role = b.role AND m.member_id = b.holder WHERE b.role = ?',
                            (role,)).fetchone()
        holder, since, revision, harness = seat if seat is not None else (None, None, 0, None)
        if holder == member:
            lines.append(f'You hold {role} (revision {revision}, since {since}).')
            note = conn.execute('SELECT facts, text FROM role_notes WHERE role = ? ORDER BY revision DESC LIMIT 1',
                                (role,)).fetchone()
            if note is not None:
                facts = json.loads(note[0])
                lines.append(render_note(facts if isinstance(facts, dict) else {}, note[1]))
            continue
        former = _former(conn, role, member)
        if former is not None:
            lines.append(f'you no longer hold {role} since {former[0]} (revision {former[1]})')
        else:
            lines.append(f'member of {role}; held by {holder or "nobody"} ({harness or "vacant"}): read and discuss '
                         'only')
    return lines
