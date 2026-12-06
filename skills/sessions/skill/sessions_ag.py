"""An Antigravity chat's row on the board (spec D2, D3): the `ag` verbs join, leave, status, inbox, go, done, and the
paste-once text `external add antigravity:<role>` prints, as thin wrappers over sessions_outside's harness-neutral
verbs under its `AG` Harness (Pi spec I10). Keeps every name it had (texts, row_id, ag_caller, run_*), so existing
imports and the PREFIX_FILE seam tests replace keep working. Part of sessions.py, one module per area."""

from __future__ import annotations

import argparse
import dataclasses
from collections.abc import Callable, Collection, Mapping
from datetime import datetime
from pathlib import Path

import sessions_outside as outside
from outside_hook_core import ROW_ID_MAX  # noqa: F401 -- re-exported: 'ag-' + 61 = 64, sessions_base.SESSION_ID's most
from sessions_base import Refusal  # noqa: F401 -- re-exported: the verbs' refusal
from sessions_outside import (BAD_ROLE, BARE_PREFIX, BLANK_LINE, BRIDGE_DUE, CLOSED, CONVERSATION_MAX,  # noqa: F401
                              JOB_HANDLE, NO_NEWS, NOTE_FILED, owner_name, STATUS_NEEDS, STATUS_SAVED, UNKNOWN_ROLE,
                              valid_conversation, WAITS)
from sessions_outside import OutsideCaller as AgCaller  # noqa: F401 -- the old name
from sessions_ag_rows import AG_PREFIX  # noqa: F401 -- re-exported: its home is a module sessions_directory imports

HARNESS = outside.AG.name_prefix  # an Antigravity name on the externals list: antigravity:<role>
PREFIX_FILE = outside.AG.prefix_file  # the seam tests replace: each verb reads it at call time (harness())
PROTECTED = outside.AG.protected  # spec D7: a bound chat never writes these

_TEXTS = outside.AG.texts
AG_ONLY = _TEXTS.only
NO_CONVERSATION = _TEXTS.no_id
OTHER_NAME = _TEXTS.other_name
BOUND = _TEXTS.bound
NOT_JOINED = _TEXTS.not_joined
LEAVE_OPEN = _TEXTS.leave_open
LEFT = _TEXTS.left
BAD_JOB = _TEXTS.bad_job
NOT_YOURS = _TEXTS.not_yours
NOT_STARTED = _TEXTS.not_started
LATER = _TEXTS.later
AG_NOT_CLEARED = _TEXTS.not_cleared
NOT_NOW = _TEXTS.not_now
NEXT_CLEARED = _TEXTS.next_cleared
ON_NEEDS_STUCK = _TEXTS.on_needs_stuck
UNKNOWN_ON = _TEXTS.unknown_on
MAIN_THREAD_ONLY = _TEXTS.main_thread
NO_PREFIX = _TEXTS.no_prefix
BRIEFING = _TEXTS.briefing
PASTE_LEAD = _TEXTS.paste_lead
PASTE_TEXT = _TEXTS.paste_text


def harness() -> outside.Harness:
    """AG's Harness with this module's PREFIX_FILE, read now: a test's replacement reaches every verb."""
    return dataclasses.replace(outside.AG, prefix_file=PREFIX_FILE)


def row_id(conversation: str) -> str:
    """The row's conversation_id: `ag-` + the chat's id when it is 1-61 of [0-9A-Za-z-], else `ag-` + the first 61
    hex digits of its sha256 (a path-like or long id never reaches a file name or the board as given)."""
    return outside.row_id(conversation, outside.AG)


def ag_caller(env: Mapping[str, str], markers: Callable[[], Collection[str]] | None = None,
              cwd: Path | None = None) -> AgCaller:
    return outside.outside_caller(env, harness(), markers, cwd)


def command_prefix(path: Path = PREFIX_FILE) -> str | None:
    return outside.command_prefix(path)


def briefing(name: str, prefix: str | None) -> str:
    return outside.briefing(name, prefix, harness())


def added_text(name: str) -> str:
    return outside.added_text(name, harness())


def run_ag(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """`ag <verb>`. `root` (Claude's config folder) stays unread: the sandbox shows only the skill folder there."""
    return outside.run_verb(env, now, args, harness())


def run_join(caller: AgCaller, role: str, now: datetime) -> int:
    return outside.run_join(caller, role, now, harness())


def run_leave(caller: AgCaller, now: datetime) -> int:
    return outside.run_leave(caller, now, harness())


def run_status(caller: AgCaller, now: datetime, doing: str | None, stuck: str | None, on: str | None) -> int:
    return outside.run_status(caller, now, doing, stuck, on, harness())


def run_inbox(caller: AgCaller, now: datetime, peek: bool) -> int:
    return outside.run_inbox(caller, now, peek, harness())


def run_go(caller: AgCaller, now: datetime, entry: str) -> int:
    return outside.run_go(caller, now, entry, harness())


def run_done(caller: AgCaller, now: datetime, job: str, note_file: str | None) -> int:
    return outside.run_done(caller, now, job, note_file, harness())


def add_ag_parser(commands: argparse._SubParsersAction) -> None:
    """`ag` and its verbs, on sessions.py's command parser."""
    ag = commands.add_parser('ag', help="from an Antigravity chat: its row on this project's board")
    verbs = ag.add_subparsers(dest='verb', required=True)
    joining = verbs.add_parser('join', help='take a role the coordinator added (external add antigravity:ROLE); '
                                            'prints the briefing')
    joining.add_argument('--role', required=True, help='the role: lowercase letters, digits and hyphens')
    verbs.add_parser('leave', help='give the name back; refused while the row owns open jobs')
    status = verbs.add_parser('status', help='what this chat is doing, or what it is stuck on')
    status.add_argument('--doing', help='what this chat is doing, one line')
    status.add_argument('--stuck', help='what blocks it, or its question, one line')
    status.add_argument('--on', help='with --stuck: user, blocked or a session')
    reading = verbs.add_parser('inbox', help="this chat's messages and jobs")
    reading.add_argument('--peek', action='store_true', help='leave the messages unread')
    going = verbs.add_parser('go', help='before a job: go or stop')
    going.add_argument('--entry', required=True, help='the job: j<id>')
    finishing = verbs.add_parser('done', help='close a job this chat started')
    finishing.add_argument('job', help='the job: j<id>')
    finishing.add_argument('--note-file', help='a file holding the report')
