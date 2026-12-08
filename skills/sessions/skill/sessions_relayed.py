"""The coordinator's relayed answers (j377, spec 2026-12-07 R3, G10): recording, open-checked in the same write; the
log the board shows until the user has seen it (a typed prompt in the coordinator window, then a board)."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import sessions_files  # beside this script: by module, so a test sees the board's write (G10 guard)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import _parse_stamp, RELAY_LOG_HOURS, _stamp


@dataclass(frozen=True)
class RelayedAnswer:
    """One log row: the asking session (conversation id, name), the ask, the words, who relayed them (None: unknown)
    and when (stamp)."""
    session_id: str
    session: str
    ask_id: int
    question: str
    words: str
    recorder: str | None
    at: str


def record_relayed(conn: store.Connection, conversation_id: str, ask_id: int, text: str, at: str,
                   by: str) -> tuple[str, bool] | None:
    """The user's words for a session's ask, relayed by coordinator `by`, in the caller's write, with its log row.
    None, nothing written, when the ask has gone (closed after the caller read it): no orphan answer. Else the ask's
    (command, at-PC flag) as this write reads them; written only when both are empty (T4-m1: a re-ask with --at-pc
    after the caller's read). Seeds call put_answer: no log row."""
    key = store.key_of(conn, conversation_id)
    if key is None:
        raise store.StoreError(conn.path, f'No session record for {conversation_id}: nothing to put the answer on.')
    with store.classified(conn.path):
        found = conn.execute('SELECT run, at_pc, why FROM asks WHERE session = ? AND id = ?', (key, ask_id)).fetchone()
    if found is None:
        return None
    if found['run'] or found['at_pc']:
        return found['run'], bool(found['at_pc'])
    store.put_answer(conn, conversation_id, ask_id, text, at, by)
    with store.classified(conn.path):
        conn.execute('INSERT INTO relayed_answers (at, session, ask_id, question, words, recorder) '
                     'VALUES (?, ?, ?, ?, ?, ?)', (at, key, ask_id, found['why'], text, store.key_of(conn, by)))
    prune(conn, at)
    return '', False


def _cutoff(moment: datetime) -> str:
    return _stamp(moment - timedelta(hours=RELAY_LOG_HOURS))


def prune(conn: store.Connection, at: str) -> None:
    """Rows seen once and older than RELAY_LOG_HOURS before `at` go; unseen rows stay, however old."""
    moment = _parse_stamp(at)
    if moment is None:
        return
    with store.classified(conn.path):
        conn.execute('DELETE FROM relayed_answers WHERE shown_at IS NOT NULL AND at < ?', (_cutoff(moment),))


def mark_typed(conn: store.Connection, at: str) -> int:
    """The user typed in the coordinator window at `at`: every row not yet so marked is; the count."""
    with store.classified(conn.path):
        count = conn.execute('UPDATE relayed_answers SET typed_after = ? WHERE typed_after IS NULL', (at,)).rowcount
    prune(conn, at)
    return count


def mark_shown(conn: store.Connection, at: str) -> int:
    """A board shown at `at`: rows marked typed and not yet shown are now; the count."""
    with store.classified(conn.path):
        count = conn.execute('UPDATE relayed_answers SET shown_at = ? WHERE typed_after IS NOT NULL '
                             'AND shown_at IS NULL', (at,)).rowcount
    prune(conn, at)
    return count


def mark_shown_quietly(project: Path, at: str) -> int:
    """For the board: mark_shown in a write of its own, opened only when a row needs it; never an error (a locked
    database never fails the board, as sessions_gh_closed.clear_closed_quietly)."""
    try:
        with sessions_files._reading(project) as conn:
            if conn is None or conn.execute('SELECT 1 FROM relayed_answers WHERE typed_after IS NOT NULL '
                                            'AND shown_at IS NULL LIMIT 1').fetchone() is None:
                return 0
        with sessions_files._writing(project) as conn:
            return mark_shown(conn, at)
    except Exception:  # noqa: BLE001 - by design: nothing here may fail the board
        return 0


def relay_log(conn: store.Connection, now: datetime, names: Mapping[str, str] | None = None) -> list[RelayedAnswer]:
    """The log, oldest first, without the rows prune would delete at `now`. `names`: conversation id -> the name the
    board shows (its records), before `sessions.name`."""
    names = names or {}
    with store.classified(conn.path):
        rows = conn.execute(
            'SELECT entry.*, asker.conversation_id AS asker_id, asker.name AS asker_name, '
            'recorder.conversation_id AS recorder_id, recorder.name AS recorder_name FROM relayed_answers entry '
            'LEFT JOIN sessions asker ON asker.id = entry.session '
            'LEFT JOIN sessions recorder ON recorder.id = entry.recorder '
            'WHERE entry.shown_at IS NULL OR entry.at >= ? ORDER BY entry.at, entry.id', (_cutoff(now),)).fetchall()
    return [RelayedAnswer(session_id=row['asker_id'] or '', session=_name(names, row['asker_name'], row['asker_id']) or '?',
                          ask_id=row['ask_id'], question=row['question'], words=row['words'],
                          recorder=_name(names, row['recorder_name'], row['recorder_id']), at=row['at']) for row in rows]


def _name(names: Mapping[str, str], name: str | None, conversation_id: str | None) -> str | None:
    """A session's name (the board's, else its row's); else the first 8 characters of its conversation id; None when no row names it."""
    return names.get(conversation_id or '') or name or (conversation_id[:8] if conversation_id else None)


def relayed_of(project: Path, now: datetime, names: Mapping[str, str] | None = None) -> list[RelayedAnswer]:
    """The board's read of the log: read only; none without a database, or when it cannot be read."""
    try:
        with sessions_files._reading(project) as conn:
            return [] if conn is None else relay_log(conn, now, names)
    except store.StoreError:
        return []


def relay_line(item: RelayedAnswer) -> str:
    """`guns a1: "<words>" (terrain, Tue 21:00)`: words whitespace-collapsed onto one line, the time local."""
    moment = _parse_stamp(item.at)
    when = moment.astimezone().strftime('%a %H:%M') if moment is not None else item.at
    words = ' '.join(item.words.split())
    return f'{item.session} a{item.ask_id}: "{words}" ({item.recorder or "recorder unknown"}, {when})'


def relay_data(item: RelayedAnswer) -> dict:
    """A `board --json` `relayedAnswers` item: words raw, `recorder` null when unknown."""
    return {'session': item.session, 'sessionId': item.session_id, 'ask': item.ask_id, 'question': item.question,
            'words': item.words, 'recorder': item.recorder, 'at': item.at}
