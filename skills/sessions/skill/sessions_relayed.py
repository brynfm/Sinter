"""The coordinator's relayed answers (j377, spec 2026-12-07 R3): recording, open-checked in the same write."""
from __future__ import annotations

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)


def record_relayed(conn: store.Connection, conversation_id: str, ask_id: int, text: str, at: str, by: str) -> bool:
    """The user's words for a session's ask, relayed by coordinator `by`, in the caller's write. False, nothing
    written, when the ask has gone (closed after the caller read it): no orphan answer. Seeds call put_answer."""
    key = store.key_of(conn, conversation_id)
    if key is None:
        raise store.StoreError(conn.path, f'No session record for {conversation_id}: nothing to put the answer on.')
    with store.classified(conn.path):
        if conn.execute('SELECT 1 FROM asks WHERE session = ? AND id = ?', (key, ask_id)).fetchone() is None:
            return False
    store.put_answer(conn, conversation_id, ask_id, text, at, by)
    return True
