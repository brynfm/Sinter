"""The coordinator's relayed answers (j377, spec 2026-12-07 R3, G10): recording, open-checked in the same write; the
log the board shows until RELAY_LOG_HOURS after the user has seen it (a typed prompt in the coordinator window,
then a board)."""
from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import sessions_files  # beside this script: by module, so a test sees the board's write (G10 guard)
from sessions_ask_items import Ask
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import _parse_stamp, Refusal, RELAY_BOARD_LINES, RELAY_LOG_HOURS, _stamp


@dataclass(frozen=True)
class RelayedAnswer:
    """One log row (`id`): the asking session (conversation id, name), the ask, the words, who relayed them (None:
    unknown), when (stamp); `typed`: marked typed when read, so a board printing it may stamp it shown."""
    session_id: str
    session: str
    ask_id: int
    question: str
    words: str
    recorder: str | None
    at: str
    id: int
    typed: bool


def record_relayed(conn: store.Connection, conversation_id: str, observed: Ask, text: str, at: str,
                   by: str) -> tuple[str, bool] | None:
    """The user's words for a session's ask, relayed by coordinator `by`, in the caller's write, with its log row.
    None, nothing written, when the ask has gone (closed after the caller read it): no orphan answer. Else the ask's
    (command, at-PC flag) as this write reads them; written only when both are empty (T4-m1: a re-ask with --at-pc
    after the caller's read). A changed question or job refuses before either write."""
    ask_id = observed.id
    key = store.key_of(conn, conversation_id)
    if key is None:
        raise store.StoreError(conn.path, f'No session record for {conversation_id}: nothing to put the answer on.')
    with store.classified(conn.path):
        found = conn.execute('SELECT run, at_pc, why, job, detail, blocks FROM asks WHERE session = ? AND id = ?',
                             (key, ask_id)).fetchone()
    if found is None:
        return None
    if found['run'] or found['at_pc']:
        return found['run'] or '', bool(found['at_pc'])  # run NULL on an at-PC question (M4)
    if (found['why'], found['job'], found['detail'], found['blocks']) != (
            observed.why, observed.job, observed.detail, observed.blocks):
        raise Refusal(f'a{ask_id} changed. No answer recorded. Check the question, options and job again.')
    store.put_answer(conn, conversation_id, ask_id, text, at, by)
    with store.classified(conn.path):
        conn.execute('INSERT INTO relayed_answers (at, session, ask_id, question, words, recorder) '
                     'VALUES (?, ?, ?, ?, ?, ?)', (at, key, ask_id, found['why'], text, store.key_of(conn, by)))
    prune(conn, at)
    return '', False


def unread_answer(conn: store.Connection, conversation_id: str, ask_id: int) -> bool:
    """An answer waits on that ask, not yet read: a relay now replaces it (put_answer; final review M4)."""
    with store.classified(conn.path):
        return conn.execute('SELECT 1 FROM ask_answers WHERE session = ? AND id = ?',
                            (store.key_of(conn, conversation_id), ask_id)).fetchone() is not None


def _cutoff(moment: datetime) -> str:
    return _stamp(moment - timedelta(hours=RELAY_LOG_HOURS))


def prune(conn: store.Connection, at: str) -> None:
    """Rows shown more than RELAY_LOG_HOURS before `at` go; unshown rows stay, however old (I-1: the hours run from
    the showing, never the relay: an automatic board may show a line the moment the user is back)."""
    moment = _parse_stamp(at)
    if moment is None:
        return
    with store.classified(conn.path):
        conn.execute('DELETE FROM relayed_answers WHERE shown_at < ?', (_cutoff(moment),))


def mark_typed(conn: store.Connection, at: str) -> int:
    """The user typed in the coordinator window at `at`: every row not yet so marked is; the count."""
    with store.classified(conn.path):
        count = conn.execute('UPDATE relayed_answers SET typed_after = ? WHERE typed_after IS NULL', (at,)).rowcount
    prune(conn, at)
    return count


def mark_typed_quietly(project: Path, at: str) -> int:
    """For spoke: mark_typed in a write of its own, opened only when a row waits for it (read first); never an
    error: a locked database never fails spoke, whose own write has landed (final review M2)."""
    try:
        with sessions_files._reading(project) as conn:
            if conn is None:
                return 0
            with store.classified(conn.path):
                waiting = conn.execute('SELECT 1 FROM relayed_answers WHERE typed_after IS NULL LIMIT 1').fetchone()
        if waiting is None:
            return 0
        with sessions_files._writing(project) as conn:
            return mark_typed(conn, at)
    except store.StoreError:
        return 0


def mark_shown(conn: store.Connection, at: str, ids: Collection[int]) -> int:
    """A board shown at `at` printed rows `ids`: those marked typed and not yet shown are now; the count. Only the
    printed ones (M2): a row added after the board's read was never shown."""
    wanted = sorted(set(ids))
    if not wanted:
        return 0
    marks = ', '.join('?' * len(wanted))
    with store.classified(conn.path):
        count = conn.execute(f'UPDATE relayed_answers SET shown_at = ? WHERE id IN ({marks}) '
                             'AND typed_after IS NOT NULL AND shown_at IS NULL', (at, *wanted)).rowcount
    prune(conn, at)
    return count


def mark_shown_quietly(project: Path, at: str, shown: Iterable[RelayedAnswer]) -> int:
    """For the board: mark_shown for the rows it printed (`shown`) that were typed when read, in a write of its own,
    opened only when one is; never an error (a locked database never fails the board, as
    sessions_gh_closed.clear_closed_quietly)."""
    try:
        ids = [item.id for item in shown if item.typed]
        if not ids:
            return 0
        with sessions_files._writing(project) as conn:
            return mark_shown(conn, at, ids)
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
            'WHERE entry.shown_at IS NULL OR entry.shown_at >= ? ORDER BY entry.at, entry.id',
            (_cutoff(now),)).fetchall()
    return [RelayedAnswer(session_id=row['asker_id'] or '',
                          session=_name(names, row['asker_name'], row['asker_id']) or '?',
                          ask_id=row['ask_id'], question=row['question'], words=row['words'],
                          recorder=_name(names, row['recorder_name'], row['recorder_id']), at=row['at'],
                          id=row['id'], typed=row['typed_after'] is not None) for row in rows]


def _name(names: Mapping[str, str], name: str | None, conversation_id: str | None) -> str | None:
    """A session's name (the board's, else its row's); else the first 8 characters of its conversation id; None
    when no row names it."""
    return names.get(conversation_id or '') or name or (conversation_id[:8] if conversation_id else None)


def relayed_of(project: Path, now: datetime, names: Mapping[str, str] | None = None) -> list[RelayedAnswer]:
    """The board's read of the log: read only; none without a database, or when it cannot be read."""
    try:
        with sessions_files._reading(project) as conn:
            return [] if conn is None else relay_log(conn, now, names)
    except store.StoreError:
        return []


def newest(items: list[RelayedAnswer]) -> list[RelayedAnswer]:
    """The text board's rows, `items` oldest first: the newest RELAY_BOARD_LINES (final review M3: a no-mod
    coordinator's log never prunes). The board stamps only these."""
    return items[-RELAY_BOARD_LINES:]


def relay_line(item: RelayedAnswer, width: int) -> str:
    """`guns a1: "<words>" (terrain, Tue 21:00)`: words whitespace-collapsed onto one line, the time local; the words
    cut (`...`) so the line fits `width` with its recorder and time (M1)."""
    moment = _parse_stamp(item.at)
    when = moment.astimezone().strftime('%a %H:%M') if moment is not None else item.at
    words = ' '.join(item.words.split())
    head, tail = f'{item.session} a{item.ask_id}: "', f'" ({item.recorder or "recorder unknown"}, {when})'
    room = width - len(head) - len(tail)
    if len(words) > room:
        words = words[:max(room - 3, 0)] + '...'
    return head + words + tail


def relay_data(item: RelayedAnswer) -> dict:
    """A `board --json` `relayedAnswers` item: words raw, `recorder` null when unknown."""
    return {'session': item.session, 'sessionId': item.session_id, 'ask': item.ask_id, 'question': item.question,
            'words': item.words, 'recorder': item.recorder, 'at': item.at}
