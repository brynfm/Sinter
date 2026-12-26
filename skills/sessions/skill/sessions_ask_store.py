"""Schema 26's columns, and rows about asks: who put one on a session's card (`asks.origin`), which answers the
coordinator decided for the user (`relayed_answers.kind`), the ask log's read. Store only: no refusals, no output.
sessions_store reaches this module lazily, so either loads first."""
from __future__ import annotations

import sqlite3

from sessions_store import Connection, classified

COLUMNS = (('asks', 'origin'), ('relayed_answers', 'kind'))


def add_columns(conn: sqlite3.Connection) -> None:
    """Each only where missing: a test's database made by current code and set back holds them already."""
    for table, column in COLUMNS:
        if column not in {found[1] for found in conn.execute(f'PRAGMA table_info({table})')}:
            conn.execute(f'ALTER TABLE {table} ADD COLUMN {column} TEXT')


def decided_since(conn: Connection, since: str) -> list[sqlite3.Row]:
    """The asks decided for the user at or after `since`, newest first; `session` = the asker's conversation id."""
    with classified(conn.path):
        return conn.execute("SELECT entry.at, entry.ask_id, entry.question, entry.words, sessions.conversation_id AS session "
                            "FROM relayed_answers entry LEFT JOIN sessions ON sessions.id = entry.session "
                            "WHERE entry.kind IS NOT NULL AND entry.at >= ? ORDER BY entry.at DESC, entry.id DESC",
                            (since,)).fetchall()


def asks_logged_since(conn: Connection, since: str) -> list[sqlite3.Row]:
    """j171 D5: every ask the log holds asked at or after `since` (a stamp), oldest first; `session` = the asking
    session's conversation id. Answered, done or dropped since: still there."""
    with classified(conn.path):
        return conn.execute('SELECT sessions.conversation_id AS session, ask_log.id, ask_log.at, ask_log.run, '
                            'ask_log.why FROM ask_log JOIN sessions ON sessions.id = ask_log.session '
                            'WHERE ask_log.at >= ? ORDER BY ask_log.at, ask_log.session, ask_log.id',
                            (since,)).fetchall()
