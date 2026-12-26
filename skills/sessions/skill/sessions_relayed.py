"""The coordinator's relayed answers (j377, spec 2026-12-07 R3, G10): recording, open-checked in the same write; the
log the board shows until RELAY_LOG_HOURS after the user has seen it (a typed prompt in the coordinator window,
then a board)."""
from __future__ import annotations

import sqlite3
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import sessions_files  # beside this script: by module, so a test sees the board's write (G10 guard)
from sessions_ask_items import Ask, DECIDED
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import _parse_stamp, DECIDED_BOARD_LINES, Refusal, RELAY_BOARD_LINES, RELAY_LOG_HOURS, _stamp

USER_PRESS = 'user-press'  # who a decided line and an answer are by: written by the press in VS Code alone, never a chat
USER_SHOWN = 'the user, in VS Code'
TAKEN_NAME = "the name {name} is kept for the user's own press in VS Code: give this chat another"
PRESS_YES = 'Yes: it may land. Run the same land line again.'
PRESS_NO = 'No: it does not land.'


def is_user_press(name: str) -> bool:
    """A chat so named or numbered would read as the user's own press, or as an answer decided for them."""
    return '-'.join(name.casefold().replace('_', ' ').replace('-', ' ').split()) in (USER_PRESS, DECIDED)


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
    kind: str | None = None  # KIND_DECIDED: the coordinator's choice, `words` split by `choice_of`
    state: str = ''  # of a decided row: READ, NOT_READ or NOT_USED


KIND_DECIDED = 'decided'  # relayed_answers.kind; NULL: the user's own words or press
KIND_READ = 'decided-read'  # the same once its chat has read it; without it and with no answer waiting: never used
READ, NOT_READ, NOT_USED = 'read', 'not read', 'not used'


def choice_of(words: str) -> tuple[str, str]:
    """(option, reason) of a decided row's words: an option is one line."""
    option, _, reason = words.partition('\n')
    return option, reason


def record_relayed(conn: store.Connection, conversation_id: str, observed: Ask, text: str, at: str,
                   by: str, decided: tuple[str, str] | None = None) -> tuple[str, bool] | None:
    """The user's words for a session's ask, relayed by coordinator `by`, in the caller's write, with its log row.
    None, nothing written, when the ask has gone (closed after the caller read it): no orphan answer. Else the ask's
    (command, at-PC flag) as this write reads them; written only when both are empty (T4-m1: a re-ask with --at-pc
    after the caller's read). A changed question or job refuses before either write.
    `decided`: (the coordinator's conversation, its reason) for an answer it chose, `by` DECIDED: the row says so."""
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
        conn.execute('INSERT INTO relayed_answers (at, session, ask_id, question, words, recorder, kind) '
                     'VALUES (?, ?, ?, ?, ?, ?, ?)',
                     (at, key, ask_id, found['why'], text if decided is None else f'{text}\n{decided[1]}',
                      store.key_of(conn, by if decided is None else decided[0]), None if decided is None else KIND_DECIDED))
    prune(conn, at)
    return '', False


def is_by_press(conn: store.Connection, conversation_id: str, ask_id: int) -> bool:
    """The waiting answer is the user's own press in VS Code: nobody relayed it."""
    with store.classified(conn.path):
        row = conn.execute('SELECT by FROM ask_answers WHERE session = ? AND id = ?',
                           (store.key_of(conn, conversation_id), ask_id)).fetchone()
    return row is not None and row['by'] == USER_PRESS


def reason_of(conn: store.Connection, conversation_id: str, ask_id: int, at: str) -> str:
    """Why the coordinator chose the decided answer given at `at`; '' when no row says."""
    with store.classified(conn.path):
        row = conn.execute('SELECT words FROM relayed_answers WHERE session = ? AND ask_id = ? AND at = ? AND '
                           'kind IS NOT NULL ORDER BY id DESC', (store.key_of(conn, conversation_id), ask_id, at)).fetchone()
    return choice_of(row['words'])[1] if row is not None else ''


def mark_read(conn: store.Connection, conversation_id: str, ask_id: int, at: str) -> None:
    """Its chat read the decision given at `at`. Before the ask closes: a close that fails leaves the answer waiting, and
    a waiting answer reads as not read whatever this says."""
    with store.classified(conn.path):
        conn.execute('UPDATE relayed_answers SET kind = ? WHERE session = ? AND ask_id = ? AND at = ? AND kind = ?',
                     (KIND_READ, store.key_of(conn, conversation_id), ask_id, at, KIND_DECIDED))


def unread_answer(conn: store.Connection, conversation_id: str, ask_id: int) -> str:
    """Who gave the answer that waits, '' for none. An answer waits on that ask, not yet read: a relay now replaces it (put_answer; final review M4)."""
    with store.classified(conn.path):
        row = conn.execute('SELECT by FROM ask_answers WHERE session = ? AND id = ?',
                           (store.key_of(conn, conversation_id), ask_id)).fetchone()
    return row['by'] or 'unknown' if row is not None else ''


def _cutoff(moment: datetime) -> str:
    return _stamp(moment - timedelta(hours=RELAY_LOG_HOURS))


def prune(conn: store.Connection, at: str) -> None:
    """Rows shown more than RELAY_LOG_HOURS before `at` go; unshown rows stay, however old (I-1: the hours run from
    the showing, never the relay: an automatic board may show a line the moment the user is back). A decided row stays, as
    its line in the decided log does: a digest of any day lists the asks decided from these rows. The board drops it all
    the same (relay_log)."""
    moment = _parse_stamp(at)
    if moment is None:
        return
    with store.classified(conn.path):
        conn.execute('DELETE FROM relayed_answers WHERE shown_at < ? AND kind IS NULL', (_cutoff(moment),))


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
            'recorder.conversation_id AS recorder_id, recorder.name AS recorder_name, held.id AS held, '
            "asks.at_pc = 1 OR COALESCE(asks.run, '') <> '' AS turned FROM relayed_answers entry "
            'LEFT JOIN sessions asker ON asker.id = entry.session '
            'LEFT JOIN sessions recorder ON recorder.id = entry.recorder '
            'LEFT JOIN asks ON asks.session = entry.session AND asks.id = entry.ask_id '
            'LEFT JOIN ask_answers held ON held.session = entry.session AND held.id = entry.ask_id AND held.at = entry.at '
            'AND held.by = ? '
            'WHERE entry.shown_at IS NULL OR entry.shown_at >= ? ORDER BY entry.at, entry.id',
            (DECIDED, _cutoff(now))).fetchall()
    return [RelayedAnswer(session_id=row['asker_id'] or '',
                          session=_name(names, row['asker_name'], row['asker_id']) or '?',
                          ask_id=row['ask_id'], question=row['question'], words=row['words'],
                          recorder=_recorder(names, row), at=row['at'],
                          id=row['id'], typed=row['typed_after'] is not None,
                          kind=KIND_DECIDED if row['kind'] else None, state=_state_of(row)) for row in rows]


def _state_of(row: sqlite3.Row) -> str:
    """What became of a decided row. Its question a command or the PC's by now: its chat will not use what still waits."""
    if not row['kind']:
        return ''
    if row['held'] is not None:
        return NOT_USED if row['turned'] else NOT_READ
    return READ if row['kind'] == KIND_READ else NOT_USED


def _recorder(names: Mapping[str, str], row: sqlite3.Row) -> str | None:
    """The press has no session row, so its words tell it; a chat that relayed the same words has one."""
    if row['recorder'] is None and row['words'] in (PRESS_YES, PRESS_NO):
        return USER_SHOWN
    return _name(names, row['recorder_name'], row['recorder_id'])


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


def split(items: Iterable[RelayedAnswer]) -> tuple[list[RelayedAnswer], list[RelayedAnswer]]:
    """(decided for the user, the user's own relayed words): never under one head."""
    rows = list(items)
    return [item for item in rows if item.kind], [item for item in rows if not item.kind]


def newest(items: list[RelayedAnswer]) -> list[RelayedAnswer]:
    """The text board's rows, `items` oldest first: the newest of each kind up to its own cap (final review M3: a no-mod
    coordinator's log never prunes). The board stamps only these."""
    decided, own = split(items)
    return decided[-DECIDED_BOARD_LINES:] + own[-RELAY_BOARD_LINES:]


def board_lines(items: list[RelayedAnswer], width: int) -> list[str]:
    """The text board's two blocks: the `newest` rows, each block with a count of its rest."""
    lines = []
    for head, every, shown, line_of in zip(('Decided for you:', 'Relayed answers:'), split(items), split(newest(items)),
                                           (decided_row, relay_line)):
        if every:
            lines += [head, *(f'  {line_of(item, width - 2)}' for item in shown)]
            lines += [f'  +{len(every) - len(shown)} more (board --json)'] if len(shown) < len(every) else []
    return lines


def relay_line(item: RelayedAnswer, width: int) -> str:
    """`guns a1: "<words>" (terrain, Tue 21:00)`: words whitespace-collapsed onto one line, the time local; the words
    cut (`...`) so the line fits `width` with its recorder and time (M1)."""
    head, tail = f'{item.session} a{item.ask_id}: "', f'" ({item.recorder or "recorder unknown"}, {_when(item)})'
    return head + _cut(item.words, width - len(head) - len(tail)) + tail


def decided_row(item: RelayedAnswer, width: int) -> str:
    """`guns a1: Which sight first? -> The scope (read, Tue 21:00)`: with the question, which the user may never have
    seen. Too long: the question gives way first, to a third of the room, then the option."""
    head, tail = f'{item.session} a{item.ask_id}: ', f' ({item.state}, {_when(item)})'
    room = width - len(head) - len(tail) - len(' -> ')
    option = ' '.join(choice_of(item.words)[0].split())
    question = _cut(item.question, max(room - len(option), room // 3))
    return f'{head}{question} -> {_cut(option, room - len(question))}{tail}'


def _when(item: RelayedAnswer) -> str:
    moment = _parse_stamp(item.at)
    return moment.astimezone().strftime('%a %H:%M') if moment is not None else item.at


def _cut(text: str, room: int) -> str:
    line = ' '.join(text.split())
    return line if len(line) <= room else line[:max(room - 3, 0)] + '...'


def decided_data(item: RelayedAnswer) -> dict:
    """A `board --json` `decidedAnswers` item: raw; `state` READ, NOT_READ or NOT_USED."""
    option, reason = choice_of(item.words)
    return {'session': item.session, 'sessionId': item.session_id, 'ask': item.ask_id, 'question': item.question,
            'option': option, 'reason': reason, 'state': item.state, 'at': item.at}


def relay_data(item: RelayedAnswer) -> dict:
    """A `board --json` `relayedAnswers` item: words raw, `recorder` null when unknown."""
    return {'session': item.session, 'sessionId': item.session_id, 'ask': item.ask_id, 'question': item.question,
            'words': item.words, 'recorder': item.recorder, 'at': item.at}
