"""One read model of every chat's state (j614 S6 T1, N28, plan P1): a `ChatView` for each Claude, Pi, Antigravity and
Codex chat of a project, whatever its tool. Read-only: no write, no process started here, no gh call. `board --json`
`chats[]` and `here --json` `chat` come from here; the role-first board (T3) reads these keys.

Row ids: Claude session id; Pi and AG state row (`pi-...`, `ag-...`); Codex `chat_members.member_id`. State: Claude's
live record; Pi's and AG's `state` files; Codex's `<main tree>/.claude/session-roles/state/codex/<thread_hash>.json`
(none written yet: absent = quality `process-only`). A state file's text is shown as state only: one line, capped,
never an ask, a job or a command (planted-file rule, plan Review Focus 3). Part of sessions.py, one module per area."""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from collections.abc import Callable, Collection, Mapping
from datetime import datetime
from pathlib import Path

import harness_table
import outside_hook_core as core
import sessions_directory
import sessions_store as store
from sessions_base import _one_line, _parse_moment, _stamp, FILES_DIR, process_state, Refusal, record_state, State
from sessions_board_outside import codex_members
from sessions_directory import antigravity_caller, build_directory, Directory, find_caller, Row
from sessions_files import _reading
from sessions_outside_rows import (AG, AG_BUSY_STALE_S, BUSY_STALE_S, busy_now, ChatState, _bounded, ours, PI, quiet_for,
                                   _state_from, _state_path, state_folder, UNSEEN)

CLAUDE = 'claude'
CODEX = 'codex'
PROCESS_ONLY = 'process-only'
CODEX_STATE = FILES_DIR / 'state' / CODEX  # under the main tree; P3
KEY_QUESTION = 'question'  # P5: written by the launcher / hook, never by the chat itself
KEY_ASKED_AT = 'askedAt'
QUESTION_MAX = 400  # a planted question shown so far
CODEX_ID_ENV = 'CODEX_THREAD_ID'  # sessions_msg_members.CODEX_THREAD_ENV (named here: that module imports late)
AG_ID_ENV = 'ANTIGRAVITY_CONVERSATION_ID'


@dataclasses.dataclass(frozen=True)
class ChatView:
    """One chat of one tool. `role`: the role it is a member of (None: no role, a Pi seat for Pi); `holder`: it holds
    that role's seat. `open`: False once its process is known gone, whatever its age (an unknown process stays open).
    `since`: when its state last changed (Claude) or it was last seen (state-file tools); `seen_at`: the hook's or the
    record's last stamp. `processes`: (pid, start) pairs; None: unknown. `quality`: how far its state can be trusted
    (harnesses.json `status`, lowered to `process-only` when its state is absent or stale). `question`/`asked_at`: the
    reply's open question as its hook wrote it, outside text (None: none)."""
    row: str
    tool: str
    role: str | None
    holder: bool
    open: bool
    busy: bool
    since: str | None
    seen_at: str | None
    processes: tuple[tuple[int, int | None], ...] | None
    quality: str
    question: str | None
    asked_at: str | None


def as_json(view: ChatView) -> dict:
    """`board --json` `chats[]` item, camelCase."""
    return {'row': view.row, 'tool': view.tool, 'role': view.role, 'holder': view.holder, 'open': view.open,
            'busy': view.busy, 'since': view.since, 'seenAt': view.seen_at,
            'processes': None if view.processes is None else [[pid, start] for pid, start in view.processes],
            'quality': view.quality, 'question': view.question, 'askedAt': view.asked_at}


def chat_views(root: Path, env: Mapping[str, str], now: datetime,
               state_of: Callable[[int, int | None], State] = process_state,
               directory: Directory | None = None) -> list[ChatView]:
    """Every chat of the caller's project: Claude (running, by record), Pi and AG (bound rows, by state file), Codex
    (live msg members, by state file). `directory`: built already, else built here."""
    directory = directory or build_directory(root, env, now, state_of, caller=find_caller(root, env))
    project = directory.root
    codex_folder = _main_tree(project) / CODEX_STATE
    views: list[ChatView] = []
    with _reading(project) as conn:
        seats = _seats(conn)
        views += [_claude_view(row, conn, seats, state_of) for row in directory.running if not row.empty]
        for tool, rows in ((PI, directory.pi_sessions), (AG, directory.antigravity)):
            folder = state_folder(tool, env)
            for outside in rows:
                state, raw = _read_chat(_state_path(folder, outside.session_id), project)
                views.append(_state_view(outside.session_id, tool, state, raw, project, now, state_of, seats))
        for chat in _codex_chats(conn):
            state, raw = _read_chat(codex_folder / f'{chat.thread_hash}.json', project)
            views.append(_state_view(chat.member_id, CODEX, state, raw, project, now, state_of, seats))
    return views


def caller_view(views: Collection[ChatView], env: Mapping[str, str], session_id: str = '', *,
                markers: Callable[[], Collection[str]] | None = None, project: Path | None = None,
                conn: store.Connection | None = None, walk: Callable[[], list] | None = None) -> ChatView | None:
    """The caller's own view, placed by today's resolvers: a proven Claude session id (find_caller), else Antigravity
    (antigravity_caller), Pi (pi_context), Codex (msg speaker, only with `conn` and `project`). None: unplaced."""
    row = caller_row(env, session_id, markers=markers, project=project, conn=conn, walk=walk)
    return next((view for view in views if view.row == row), None) if row is not None else None


def caller_row(env: Mapping[str, str], session_id: str = '', *, markers: Callable[[], Collection[str]] | None = None,
               project: Path | None = None, conn: store.Connection | None = None,
               walk: Callable[[], list] | None = None) -> str | None:
    """The row id of the chat that is calling; None: unplaced."""
    if session_id:
        return session_id
    row = _outside_row(env, markers)
    if row is None and conn is not None and project is not None and env.get(CODEX_ID_ENV):
        row = _codex_row(env, project, conn, walk)
    return row


def _outside_row(env: Mapping[str, str], markers: Callable[[], Collection[str]] | None) -> str | None:
    import sessions_pi_caller as pi_caller  # late: it imports most of the skill
    found = markers or sessions_directory._markers_above  # through the module: tests replace the walk there
    if antigravity_caller(env, found):
        given = (env.get(AG_ID_ENV) or '').strip()
        return core.row_id(given, core.AG_PREFIX) if given else None
    context = pi_caller.pi_context(env, found)
    if context.kind != 'caller' or not context.session_id:
        return None
    return core.row_id(context.session_id, core.PI_PREFIX)


def _codex_row(env: Mapping[str, str], project: Path, conn: store.Connection,
               walk: Callable[[], list] | None) -> str | None:
    import sessions_msg_members as members  # late: imports the identity and msg stores
    import sessions_user_view as user_view
    try:
        who = members.speaker(env, project, conn, (walk or user_view.process_walk)())
    except Refusal:
        return None
    return who.member_id if who.harness == CODEX else None


def _main_tree(project: Path) -> Path:
    """The main tree, read from `.git` files only (no git process): a Codex hook writes its state there."""
    import sessions_tokens_jobs as jobs
    return jobs.main_tree(project)


def _seats(conn: store.Connection | None) -> dict[str, tuple[str, bool]]:
    """Member id -> (role, holds its seat) over every role's live members; a seat held wins, else the first role. A
    Codex member also under its chat_members id (`chat_member`, schema 25): the Codex view's row."""
    found: dict[str, tuple[str, bool]] = {}
    try:
        members, holders = codex_members(conn)
    except sqlite3.Error:
        return found
    for member in members:
        held = holders.get(member.role) == member.member_id
        for key in (member.member_id, member.chat_member):
            if key and member.left_at is None and (key not in found or (held and not found[key][1])):
                found[key] = (member.role, held)
    return found


def _codex_chats(conn: store.Connection | None) -> list:
    """Live Codex chat members (msg store), read only; none without a database or a msg table."""
    if conn is None:
        return []
    import sessions_msg_store as msg_store
    try:
        return [chat for chat in msg_store.live_members(conn)  # admitted only: a pending request is no chat (FR3)
                if chat.harness == CODEX and chat.state == 'member']
    except sqlite3.Error:
        return []


def _claude_view(row: Row, conn: store.Connection | None, seats: Mapping[str, tuple[str, bool]],
                 state_of: Callable[[int, int | None], State]) -> ChatView:
    """A running Claude session, by its live record (the process check is the record's)."""
    record = row.record
    key = store.key_of(conn, row.session_id) if conn is not None else None
    role, holder = seats.get(str(key), (None, False)) if key is not None else (None, False)
    if record is None:
        return ChatView(row.session_id, CLAUDE, role, holder, True, False, None, None, None, PROCESS_ONLY, None, None)
    gone = record_state(record, state_of) == State.GONE
    moment = _stamp(record.status_updated_at) if record.status_updated_at is not None else None
    return ChatView(row.session_id, CLAUDE, role, holder, not gone, not gone and record.status == 'busy', moment, moment,
                    ((record.pid, record.proc_start),), harness_table.get(CLAUDE).status, None, None)


def _state_view(row: str, tool: str, state: ChatState, raw: dict, project: Path, now: datetime,
                state_of: Callable[[int, int | None], State], seats: Mapping[str, tuple[str, bool]]) -> ChatView:
    """A Pi, AG or Codex chat, by its state file (UNSEEN: absent, damaged or another project's)."""
    stale_s = BUSY_STALE_S.get(tool, AG_BUSY_STALE_S)
    state = _bounded(state, now)
    processes = tuple((pid, start) for pid, start, _ in state.processes) if state.processes else None
    gone = processes is not None and all(state_of(pid, start) == State.GONE for pid, start in processes)
    ended = state.ended_at is not None and _later_or_same(state.ended_at, state.seen_at)
    live = not gone and not ended
    status = harness_table.get(tool).status
    present = state.seen_at is not None and quiet_for(state, now, stale_s) is None
    role, holder = seats.get(row, (None, False))
    return ChatView(row, tool, role, holder, live, live and busy_now(state, now, stale_s), state.seen_at, state.seen_at,
                    processes, status if present else PROCESS_ONLY, _text(raw.get(KEY_QUESTION)),
                    _moment(raw.get(KEY_ASKED_AT)))


def _later_or_same(ended_at: str, seen_at: str | None) -> bool:
    """outside_rows.ended_since_seen's rule, on this module's inputs."""
    ended, seen = _parse_moment(ended_at), _parse_moment(seen_at)
    return ended is not None and (seen_at is None or (seen is not None and ended >= seen))


def _moment(value: object) -> str | None:
    """Outside text kept only as a moment with its offset (FR5); anything else: None."""
    text = _text(value, 40)
    return text if text is not None and _parse_moment(text) is not None else None


def _text(value: object, most: int = QUESTION_MAX) -> str | None:
    """Outside text as one sanitised, capped line; anything but non-empty text: None."""
    if not isinstance(value, str):
        return None
    line = _one_line(store.sanitize(value))
    return (line if len(line) <= most else line[:most - 3] + '...') or None


def _read_chat(path: Path | None, project: Path) -> tuple[ChatState, dict]:
    """A state file's reading and its parsed text; a file naming another project, missing or damaged: UNSEEN, {}."""
    try:
        data = json.loads(path.read_text(encoding='utf-8')) if path is not None else None
    except (OSError, ValueError):
        return UNSEEN, {}
    if not isinstance(data, dict) or not ours(data, project):
        return UNSEEN, {}
    return _state_from(data, project, None), data
