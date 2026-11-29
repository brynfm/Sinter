"""An Antigravity chat's row on the board (spec D2, D3): the caller check, the row id, `ag join`, `ag leave`; the
briefing join prints and the paste-once text `external add antigravity:<role>` prints. Runs sandboxed (D9): outside
the project it reads only this skill folder (ag-command.json) and writes nothing; never find_caller, Claude's records
or process states. Part of sessions.py, one module per area."""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Collection, Mapping
from datetime import datetime
from pathlib import Path

import sessions_directory  # its _markers_above read at call time: the seam tests replace
import sessions_store as store
from sessions_base import AGREEMENT, NOT_SET_UP, Refusal, _stamp
from sessions_coordination import project_coordinator
from sessions_external import NO_COORDINATOR, _one_line, valid_name
from sessions_files import _claim, _payload, project_root, _reading, _writing
from sessions_ag_rows import AG_PREFIX  # re-exported: its home is the module sessions_directory can import

HARNESS = 'antigravity:'  # an Antigravity name on the externals list: antigravity:<role>
CONVERSATION_MAX = 256  # ANTIGRAVITY_CONVERSATION_ID's cap (measured: a 36-character UUID)
ROW_ID_MAX = 61  # 'ag-' + 61 = 64, the longest id sessions_base.SESSION_ID takes
_ROW_ID_PART = re.compile(rf'[0-9A-Za-z-]{{1,{ROW_ID_MAX}}}')
PREFIX_FILE = Path(__file__).with_name('ag-command.json')  # the Antigravity install writes {"prefix": "<command>"}
BARE_PREFIX = 'sessions.py'  # the command lines' start when no prefix file says the real one
PROTECTED = ('.claude/', 'CLAUDE.md', '.agents/', '.git/', '.gemini/')  # spec D7: a bound chat never writes these

AG_ONLY = ('`ag` verbs are for an Antigravity chat; this runs under Claude Code (CLAUDE_CODE_SESSION_ID is set, or '
           'Claude Code runs above this process). A Claude session uses the other sessions.py verbs.')
NO_CONVERSATION = (f'`ag` verbs need ANTIGRAVITY_CONVERSATION_ID, the id Antigravity sets for its chat: 1-'
                   f'{CONVERSATION_MAX} characters, no spaces or control characters. Run them from the Antigravity chat.')
BAD_ROLE = '{role} is no role: lowercase letters, digits and hyphens, 1-32 of them.'
UNKNOWN_ROLE = ("{name} is not on this project's outside list: the coordinator adds it (external add {name}) on the "
                "user's word.")
OTHER_NAME = ('This chat is joined as {held}: one chat, one name. To take {name} instead, run `ag leave` first (refused '
              'while {held} owns open jobs).')
BOUND = ('{name} is bound to another Antigravity chat. It frees when that chat runs `ag leave`, or when the coordinator '
         'runs `external release {name}`.')
NOT_JOINED = 'This chat holds no name here: nothing to leave.'
LEAVE_OPEN = ('{name} still owns open jobs: {jobs}. Finish each (ag done j<id> --note-file F), or ask the user to have '
              'them moved (ag status --stuck T --on user); then ag leave.')
LEFT = "Left {name}: the name is free; this chat's row stays for its job history."
NOT_BUILT = 'This ag verb is not built yet: a later CIDE update brings it. ag join and ag leave work now.'
MAIN_THREAD_ONLY = 'Run board commands in this main chat only, never from a subagent.'
NO_PREFIX = ('No ag-command.json beside sessions.py: the Antigravity plugin install is missing, so the exact command '
             'line is unknown; ask the user to run that install.')
BRIEFING = """You joined this project's board as {name}.
Protected: never change {protected} (each a whole path part, at any depth). File-write tools are refused there;
run_command writes cannot be checked, so never write those paths from a command either.
{main_thread}
Board commands (T = one line of text, quoted; F = a file):
- every turn, first, before other work: {prefix} ag inbox
- what you are doing: {prefix} ag status --doing T
- a question for the user, or what blocks you: {prefix} ag status --stuck T --on user
- before you start a job: {prefix} ag go --entry j<id>
- a job finished, your report in F: {prefix} ag done j<id> --note-file F
- this chat stops working here: {prefix} ag leave"""
PASTE_LEAD = 'Paste this once into the Antigravity chat that takes the role:'
PASTE_TEXT = 'Run `{prefix} ag join --role {role}` in this main chat, then read the cide-inbox skill and follow it.'


def row_id(conversation: str) -> str:
    """The row's conversation_id: `ag-` + the chat's id when it is 1-61 of [0-9A-Za-z-], else `ag-` + the first 61
    hex digits of its sha256 (a path-like or long id never reaches a file name or the board as given)."""
    if _ROW_ID_PART.fullmatch(conversation):
        return AG_PREFIX + conversation
    return AG_PREFIX + hashlib.sha256(conversation.encode('utf-8', 'surrogatepass')).hexdigest()[:ROW_ID_MAX]


def valid_conversation(value: str) -> bool:
    """ANTIGRAVITY_CONVERSATION_ID as a route (never authentication): non-empty, at most CONVERSATION_MAX, no
    whitespace, no control or format characters."""
    return 0 < len(value) <= CONVERSATION_MAX and not any(
        char.isspace() or unicodedata.category(char).startswith('C') for char in value)


@dataclasses.dataclass(frozen=True)
class AgCaller:
    project: Path
    conversation: str
    row_id: str
    name: str | None  # the name the row holds now; None: not joined, or left


def ag_caller(env: Mapping[str, str], markers: Callable[[], Collection[str]] | None = None,
              cwd: Path | None = None) -> AgCaller:
    """The Antigravity chat running an `ag` verb: no Claude Code (its env key, or a claude process above), a valid
    chat id, a set-up project with a coordinator (project = cwd's, D9). Claims the project first, so the command's
    checks and writes sit in one write transaction (two joins of one name: one wins)."""
    if 'CLAUDE_CODE_SESSION_ID' in env or 'claude' in (markers or sessions_directory._markers_above)():
        raise Refusal(AG_ONLY)
    conversation = env.get('ANTIGRAVITY_CONVERSATION_ID')
    if conversation is None or not valid_conversation(conversation):
        raise Refusal(NO_CONVERSATION)
    project = project_root(Path.cwd() if cwd is None else cwd)
    if not (project / AGREEMENT).is_file():
        raise Refusal(NOT_SET_UP)
    _claim(project)  # before the first read
    if project_coordinator(project) is None:
        raise Refusal(NO_COORDINATOR)
    row = row_id(conversation)
    with _reading(project) as conn:
        own = _own_payload(store.read_sessions(conn) if conn is not None else [], row)
    name = own.get('name') if own is not None else None
    return AgCaller(project, conversation, row, name if isinstance(name, str) and name else None)


def _own_payload(payloads: list[dict], row: str) -> dict | None:
    return next((payload for payload in payloads if payload['sessionId'] == row), None)


def command_prefix(path: Path = PREFIX_FILE) -> str | None:
    """The exact start of a sessions.py command line in Antigravity, as the install wrote it; None when the file is
    missing or damaged (not an object, no one-line text under `prefix`)."""
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    prefix = data.get('prefix') if isinstance(data, dict) else None
    if not isinstance(prefix, str) or not prefix.strip() or any(
            unicodedata.category(char).startswith('C') for char in prefix):
        return None
    return prefix.strip()


def briefing(name: str, prefix: str | None) -> str:
    """What join prints: the name, the protected set, the run_command limit, the main-thread rule and the exact
    command lines; no prefix -> a bare sessions.py and NO_PREFIX."""
    text = BRIEFING.format(name=name, protected=', '.join(PROTECTED), main_thread=MAIN_THREAD_ONLY,
                           prefix=prefix or BARE_PREFIX)
    return text if prefix is not None else f'{text}\n{NO_PREFIX}'


def added_text(name: str) -> str:
    """What `external add antigravity:<role>` prints: the name added, then the paste-once text (no prefix file:
    NO_PREFIX instead, as no exact line can be given)."""
    prefix = command_prefix(PREFIX_FILE)
    lines = [f'Added {name}: an Antigravity chat joins the board as it (ag join); you clear each report it files.']
    lines += [NO_PREFIX] if prefix is None else [PASTE_LEAD, PASTE_TEXT.format(prefix=prefix, role=name[len(HARNESS):])]
    return '\n'.join(lines)


def run_ag(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """`ag <verb>`. `root` (Claude's config folder) stays unread: the sandbox shows only the skill folder there."""
    caller = ag_caller(env)
    if args.verb == 'join':
        return run_join(caller, args.role, now)
    if args.verb == 'leave':
        return run_leave(caller, now)
    raise Refusal(NOT_BUILT)


def run_join(caller: AgCaller, role: str, now: datetime) -> int:
    """Bind this chat's row to antigravity:<role> (a name on the externals list) and print the briefing. Same chat,
    same name: the briefing again, nothing written. Another name held here, or this name bound to another chat:
    refused (no takeover)."""
    name = HARNESS + role.strip()
    if not valid_name(name):
        raise Refusal(BAD_ROLE.format(role=_one_line(role)))
    stamp = _stamp(now)
    with _writing(caller.project) as conn:
        if name not in store.externals(conn):
            raise Refusal(UNKNOWN_ROLE.format(name=name))
        if caller.name == name:
            print(briefing(name, command_prefix(PREFIX_FILE)))
            return 0
        if caller.name is not None:
            raise Refusal(OTHER_NAME.format(held=_one_line(caller.name), name=name))
        payloads = store.read_sessions(conn)
        if any(payload.get('name') == name and payload['sessionId'] != caller.row_id for payload in payloads):
            raise Refusal(BOUND.format(name=name))
        own = _own_payload(payloads, caller.row_id) or _payload(None, caller.row_id)
        store.write_session(conn, {**own, 'name': name, 'pid': None, 'procStart': None, 'cwd': str(caller.project),
                                   'updatedAt': stamp}, stamp)
    print(briefing(name, command_prefix(PREFIX_FILE)))
    return 0


def run_leave(caller: AgCaller, now: datetime) -> int:
    """Give the name back: refused while the row owns open jobs (named); else the name cleared, the row kept for its
    jobs' history."""
    if caller.name is None:
        raise Refusal(NOT_JOINED)
    stamp = _stamp(now)
    with _writing(caller.project) as conn:
        key = store.key_of(conn, caller.row_id)
        jobs = store.open_jobs(conn, key) if key is not None else []
        if jobs:
            raise Refusal(LEAVE_OPEN.format(name=caller.name, jobs=', '.join(f"j{job['id']}" for job in jobs)))
        own = _own_payload(store.read_sessions(conn), caller.row_id) or _payload(None, caller.row_id)
        store.write_session(conn, {**own, 'name': None, 'updatedAt': stamp}, stamp)
    print(LEFT.format(name=caller.name))
    return 0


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
