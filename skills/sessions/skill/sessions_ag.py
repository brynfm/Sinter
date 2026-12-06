"""An Antigravity chat's row on the board (spec D2, D3): the caller check, the row id, `ag join`, `ag leave`, and the
working verbs `ag status`, `ag inbox`, `ag go`, `ag done` (go by Claude go's own go_decision); the briefing join
prints and the paste-once text `external add antigravity:<role>` prints. Runs sandboxed (D9): outside
the project it reads only this skill folder (ag-command.json) and writes nothing; never find_caller, Claude's records
or process states. Part of sessions.py, one module per area."""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import re
import sqlite3
import unicodedata
from collections.abc import Callable, Collection, Mapping
from datetime import datetime
from pathlib import Path

import sessions_bridge  # bridge_state read at call time: the seam tests replace
import sessions_directory  # its _markers_above read at call time: the seam tests replace
import sessions_go  # go_decision read at call time: one rule set with Claude go (spec D3)
import sessions_store as store
from sessions_base import AGREEMENT, _clock, LINE_MAX, NOT_SET_UP, Refusal, _stamp, STUCK_ON_WORDS, TEXT_MAX, _unstuck
from sessions_coordination import Coordinator, Grant, grant_for, _pause_text, project_coordinator
from sessions_day import past_share
from sessions_external import (BLANK, frame_outbox, _holds_private, NAME_FULL, NO_COORDINATOR, _one_line, OPEN_PER_DB,
                               OPEN_PER_NAME, PRIVATE, PROJECT_FULL, _shown_outside, TOO_LONG, UNREGISTERED,
                               valid_name)
from sessions_files import (_claim, _input_text, load_session_files, _payload, project_root, _reading, SessionFile,
                            Start, _writing)
from sessions_mode import SHARE_SPENT
from sessions_park import Park, park_of
from sessions_store import Connection, sanitize, title_of
from sessions_ag_rows import AG_PREFIX  # re-exported: its home is the module sessions_directory can import

HARNESS = 'antigravity:'  # an Antigravity name on the externals list: antigravity:<role>
CONVERSATION_MAX = 256  # ANTIGRAVITY_CONVERSATION_ID's cap (measured: a 36-character UUID)
ROW_ID_MAX = 61  # 'ag-' + 61 = 64, the longest id sessions_base.SESSION_ID takes
_ROW_ID_PART = re.compile(rf'[0-9A-Za-z-]{{1,{ROW_ID_MAX}}}')
PREFIX_FILE = Path(__file__).with_name('ag-command.json')  # {"prefix": "<command>"}: the Claude install copies the plugin's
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
NOT_JOINED = 'This chat holds no name here: join first (ag join --role ROLE, a role the coordinator added).'
LEAVE_OPEN = ('{name} still owns open jobs: {jobs}. Finish each (ag done j<id> --note-file F), or ask the user to have '
              'them moved (ag status --stuck T --on user); then ag leave.')
LEFT = "Left {name}: the name is free; this chat's row stays for its job history."
BAD_JOB = '{given} is no job handle: give j<id>, as ag inbox shows it.'
NOT_YOURS = 'j{id} is no open job of {name}: ag inbox lists the jobs this chat may work on.'
NOT_STARTED = 'j{id} has not started here: {prefix} ag go --entry j{id} first.'
LATER = 'Stop now: you see a change at a later turn (ag inbox).'
AG_NOT_CLEARED = ('Not cleared yet: this job waits for the coordinator, who sees it on the board. Stop now: when it '
                  'grants the job, ag inbox shows its go line; you see it at a later turn.')
WAITS = 'waits for a grant'
NOT_NOW = 'not now: {prefix} ag go --entry j{id} says why'
STATUS_NEEDS = 'Give --doing T, --stuck T, or both (T: one line of text).'
ON_NEEDS_STUCK = '--on goes with --stuck: what blocks this chat, then on whom (user, blocked or a session).'
UNKNOWN_ON = '{on} is no one this chat can be stuck on: --on takes user, blocked, or one session name the listing shows.'
BLANK_LINE = '{label} is blank once cleaned: give one line of text.'
STATUS_SAVED = 'Status saved: the board shows it, marked as outside text.'
NO_NEWS = 'No messages and no open jobs for {name}.'
CLOSED = 'Closed j{id}: {title}.'
NOTE_FILED = "Your note is j{id}, for {owner}: it waits for the coordinator's clear."
NEXT_CLEARED = 'Next, cleared ({left} left): {prefix} ag go --entry j{id}'
MAIN_THREAD_ONLY = 'Run board commands in this main chat only, never from a subagent.'
NO_PREFIX = ('No ag-command.json beside sessions.py, so the exact command line is unknown: ask the user to run the '
             'Antigravity plugin install, then the Claude install, which copies the line here.')
BRIEFING = """You joined this project's board as {name}.
Protected: never change {protected} (each a whole path part, at any depth). File-write tools are refused there;
run_command writes cannot be checked, so never write those paths from a command either; a subagent's writes are not
checked either: never have one write those paths.
{main_thread}
Board commands (T = one line of text, quoted; F = a file):
- every turn, first, before other work: {prefix} ag inbox
- what you are doing: {prefix} ag status --doing T
- a question for the user, or what blocks you: {prefix} ag status --stuck T --on user
- before you start a job: {prefix} ag go --entry j<id>
- a job finished, your report in F: {prefix} ag done j<id> --note-file F
- this chat stops working here: {prefix} ag leave"""
BRIDGE_DUE = 'rules bridge {state}: a Claude session runs sessions.py bridge --apply in {project}'
PASTE_LEAD = 'Paste this once into the Antigravity chat that takes the role:'
PASTE_TEXT = 'Run `{prefix} ag join --role {role}` in this main chat, then read the sinter-inbox skill and follow it.'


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
    if args.verb == 'status':
        return run_status(caller, now, args.doing, args.stuck, args.on)
    if args.verb == 'inbox':
        return run_inbox(caller, now, args.peek)
    if args.verb == 'go':
        return run_go(caller, now, args.entry)
    return run_done(caller, now, args.job, args.note_file)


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
            _print_briefing(name, caller.project)
            return 0
        if caller.name is not None:
            raise Refusal(OTHER_NAME.format(held=_one_line(caller.name), name=name))
        payloads = store.read_sessions(conn)
        if any(payload.get('name') == name and payload['sessionId'] != caller.row_id for payload in payloads):
            raise Refusal(BOUND.format(name=name))
        own = _own_payload(payloads, caller.row_id) or _payload(None, caller.row_id)
        store.write_session(conn, {**own, 'name': name, 'pid': None, 'procStart': None, 'cwd': str(caller.project),
                                   'updatedAt': stamp}, stamp)
    _print_briefing(name, caller.project)
    return 0


def _print_briefing(name: str, project: Path) -> None:
    """The briefing, then one line when the project's rules bridge is missing or stale (an Antigravity chat cannot
    run bridge: it names who does)."""
    print(briefing(name, command_prefix(PREFIX_FILE)))
    try:
        state = sessions_bridge.bridge_state(project)
    except Exception:  # noqa: BLE001 -- join never fails on the bridge: an unreadable file leaves the line out
        return
    if state is not None:
        print(BRIDGE_DUE.format(state=state, project=project.as_posix()))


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


# -- the working verbs: each needs the name join gave; facts from the project database only (D9) ---------------------

JOB_HANDLE = re.compile(r'j?([1-9][0-9]{0,8})')


@dataclasses.dataclass(frozen=True)
class _Pacing:
    """What go's rules read once per command for this row, besides each job's own facts."""
    project: Path
    coordinator: Coordinator | None
    file: SessionFile | None
    grant: Grant | None
    share_spent: int | None
    park: Park | None

    @property
    def starts(self) -> tuple[Start, ...]:
        return tuple(self.file.starts) if self.file is not None else ()


def _pacing(caller: AgCaller, now: datetime) -> _Pacing:
    coordinator = project_coordinator(caller.project)
    file = load_session_files(caller.project).get(caller.row_id)
    grant = grant_for(coordinator, caller.row_id, None) if coordinator is not None else None  # no record: by id only
    return _Pacing(caller.project, coordinator, file, grant,
                   past_share(caller.project, now) if grant is not None else None,
                   park_of(coordinator, caller.row_id, file, now))


def _facts(conn: Connection, pacing: _Pacing, number: int, key: int | None) -> sessions_go.GoFacts:
    """go_facts with record facts at their defaults: no waiting sender, the coordinator taken as running."""
    def name_of(conversation: str) -> str:
        owner = store.key_of(conn, conversation)
        return owner_name(conn, pacing.project, owner) if owner is not None else conversation[:8]

    return sessions_go.go_facts(conn, pacing.coordinator, pacing.starts, pacing.grant, number, key,
                                pacing.share_spent, pacing.park, name_of)


def owner_name(conn: Connection, project: Path, owner_id: int) -> str:
    """A sessions row's name as the outside chat may see it (R32, _shown_outside): its id's first 8 characters
    when blank or holding a private name. The database only: no directory."""
    with store.classified(conn.path):
        found = conn.execute('SELECT name, conversation_id FROM sessions WHERE id = ?', (owner_id,)).fetchone()
    if found is None:
        return f'#{owner_id}'
    return _shown_outside(project, _one_line(found['name'] or ''), found['conversation_id'])


def _joined(caller: AgCaller) -> str:
    if caller.name is None:
        raise Refusal(NOT_JOINED)
    return caller.name


def _prefix() -> str:
    return command_prefix(PREFIX_FILE) or BARE_PREFIX


def _job_number(given: str) -> int:
    found = JOB_HANDLE.fullmatch(given.strip())
    if found is None:
        raise Refusal(BAD_JOB.format(given=_one_line(given) or 'Nothing'))
    return int(found.group(1))


def _own_job(conn: Connection, key: int | None, number: int, name: str) -> sqlite3.Row:
    """Job `number`, open and this row's; else NOT_YOURS."""
    found = store.job(conn, number) if key is not None else None
    if found is None or found['closed_at'] is not None or found['owner'] != key:
        raise Refusal(NOT_YOURS.format(id=number, name=name))
    return found


def run_status(caller: AgCaller, now: datetime, doing: str | None, stuck: str | None, on: str | None) -> int:
    """`ag status`: this chat's status line, each text cleaned to one line of at most LINE_MAX. --doing alone clears
    the stuck line; --stuck alone keeps doing; --on (only with --stuck; default user): user, blocked, or one session
    the database names."""
    _joined(caller)
    if doing is None and stuck is None:
        raise Refusal(STATUS_NEEDS)
    if on is not None and stuck is None:
        raise Refusal(ON_NEEDS_STUCK)
    doing_line = _status_line('--doing', doing) if doing is not None else None
    stuck_line = _status_line('--stuck', stuck) if stuck is not None else None
    stamp = _stamp(now)
    with _writing(caller.project) as conn:
        payloads = store.read_sessions(conn)  # read back whole: a payload without its backlog closes handover jobs
        own = _own_payload(payloads, caller.row_id) or _payload(None, caller.row_id)
        status = own.get('status') or {'doing': '', 'next': [], 'stuck': '', 'at': ''}
        if stuck_line is None:
            status = _unstuck(status)
        else:
            status = {**{key: value for key, value in status.items() if key != 'stuckJob'}, 'stuck': stuck_line,
                      'stuckOn': _stuck_on(payloads, caller.row_id, on)}
        if doing_line is not None:
            status = {**status, 'doing': doing_line}
        store.write_session(conn, {**own, 'status': {**status, 'at': stamp}, 'updatedAt': stamp}, stamp)
    print(STATUS_SAVED)
    return 0


def _status_line(label: str, text: str) -> str:
    line = _one_line(text)[:LINE_MAX].rstrip()
    if not line:
        raise Refusal(BLANK_LINE.format(label=label))
    return line


def _stuck_on(payloads: list[dict], own: str, on: str | None) -> str:
    """--on as the status keeps it: user or blocked, else the one other row of that name's conversation id."""
    word = (on or 'user').strip()
    if word.casefold() in STUCK_ON_WORDS:
        return word.casefold()
    found = [payload['sessionId'] for payload in payloads if payload['sessionId'] != own
             and isinstance(payload.get('name'), str) and payload['name'].casefold() == word.casefold()]
    if len(found) != 1:
        raise Refusal(UNKNOWN_ON.format(on=_one_line(word) or 'Nothing'))
    return found[0]


def run_inbox(caller: AgCaller, now: datetime, peek: bool) -> int:
    """`ag inbox`: replies sent to this chat's name (read once; --peek leaves them unread), then its open jobs, each
    with go's answer on it (cleared: its go line) and its title and text framed under its sender (else the
    coordinator)."""
    name = _joined(caller)
    prefix, pacing = _prefix(), _pacing(caller, now)
    lines: list[str] = []
    with (_reading(caller.project) if peek else _writing(caller.project)) as conn:
        if conn is None:
            raise Refusal(NOT_JOINED)
        messages = store.unread_outbox(conn, name)
        lines += [frame_outbox(message['from_name'], message['text']) for message in messages]
        key = store.key_of(conn, caller.row_id)
        boss = store.key_of(conn, pacing.coordinator.holder) if pacing.coordinator is not None else None
        for job in store.open_jobs(conn, key) if key is not None else []:
            line = job['title'] or f"j{job['id']}"
            decision = sessions_go.go_decision(_facts(conn, pacing, job['id'], key), line, now)
            sender = job['origin_from'] if job['origin_from'] is not None else boss
            lines += [f"j{job['id']}: {_job_state(decision, job['id'], prefix)}",
                      frame_outbox(owner_name(conn, pacing.project, sender) if sender is not None
                                   else 'the coordinator', line + (f"\n{job['text']}" if job['text'] else ''))]
        if not peek:  # last: a refusal above marks nothing read
            store.mark_read(conn, [message['id'] for message in messages], _stamp(now))
    print('\n'.join(lines) if lines else NO_NEWS.format(name=name))
    return 0


def _job_state(decision: sessions_go.GoDecision, number: int, prefix: str) -> str:
    if decision.kind == 'started':
        return 'started today: carry on'
    if decision.code == 0:
        return f'cleared: {prefix} ag go --entry j{number}'
    return NOT_NOW.format(prefix=prefix, id=number) if decision.kind in ('dropped', 'held') else WAITS


def run_go(caller: AgCaller, now: datetime, entry: str) -> int:
    """`ag go --entry j<id>`: may this chat start its job now? Claude go's rules (sessions_go.go_decision) on the
    database's facts; the record-only ones (a waiting sender, the coordinator's process) never apply. A Go (0) makes
    the job current; a new start under the grant is written with the job's title as its task. A STOP writes nothing."""
    name = _joined(caller)
    number, prefix, pacing = _job_number(entry), _prefix(), _pacing(caller, now)
    with _reading(caller.project) as conn:
        if conn is None:
            raise Refusal(NOT_JOINED)
        key = store.key_of(conn, caller.row_id)
        line = _own_job(conn, key, number, name)['title'] or f'j{number}'
        facts = _facts(conn, pacing, number, key)
    decision = sessions_go.go_decision(facts, line, now)
    if decision.code != 0:
        print(_stop_text(decision, facts, prefix))
        return decision.code
    stamp = _stamp(now)
    day = facts.coordinator.day if facts.coordinator is not None else None
    with _writing(caller.project) as conn:
        own = _own_payload(store.read_sessions(conn), caller.row_id) or _payload(None, caller.row_id)
        status = own.get('status') or {'doing': '', 'next': [], 'stuck': '', 'at': ''}
        if decision.kind == 'cleared' and facts.grant is not None and day is not None:
            start = {'day': day.id, 'task': line, 'at': stamp, 'by': 'grant', 'grant': facts.grant.granted}
            starts = [kept for kept in own.get('starts') or [] if kept.get('day') == day.id] + [start]
            store.write_session(conn, {**own, 'starts': starts, 'status': {**_unstuck(status), 'doing': line,
                                                                          'at': stamp}, 'updatedAt': stamp}, stamp)
        elif status.get('stuck'):  # resumed: no longer stuck
            store.write_session(conn, {**own, 'status': {**_unstuck(status), 'at': stamp}, 'updatedAt': stamp}, stamp)
        found = store.job(conn, number)
        if found is not None and found['closed_at'] is None and found['owner'] == key:
            store.make_current(conn, number, stamp)
    print(_go_text(decision, _one_line(line), prefix))
    return 0


def _go_text(decision: sessions_go.GoDecision, line: str, prefix: str) -> str:
    if decision.kind == 'cleared':
        template = prefix.replace('{', '{{').replace('}', '}}')  # cleared_text formats its next line
        return 'Go: ' + sessions_go.cleared_text(decision, template + ' ag go --entry j{}')
    if decision.kind == 'started':
        return f'Go (already started: {line}).'
    return sessions_go.PLAIN.get(decision.kind, 'Go.')


def _stop_text(decision: sessions_go.GoDecision, facts: sessions_go.GoFacts, prefix: str) -> str:
    """A STOP in this chat's words: its own command lines, no Claude verb."""
    kind, number = decision.kind, facts.number
    day = facts.coordinator.day if facts.coordinator is not None else None
    if kind == 'dropped':
        return (f'STOP: j{number} is in p{facts.project}, dropped. Ask the user what becomes of it ({prefix} ag status '
                '--stuck T --on user); start nothing on it.')
    if kind == 'held':
        targets = ', '.join(f'j{after} ({_one_line(owner)}, {stage})' for after, owner, stage in facts.holds)
        return f'STOP: j{number} comes after {targets}, still open. Start another job; only the user can say otherwise.'
    if kind == 'parked' and facts.park is not None:
        park = facts.park
        return (f'Not cleared: parked since {_clock(_stamp(park.since))} ({_one_line(park.reason)}), by {park.by}. '
                f'{LATER}')
    if kind == 'paused' and day is not None:
        return f'{_pause_text(day)}: start nothing new. {LATER}'
    if kind == 'share_spent':
        return SHARE_SPENT.format(share=facts.share_spent)
    if kind == 'other_job' and decision.named:
        handles = ', '.join(f'j{job}' for job in decision.named)
        return f'Not cleared: your grant is for {handles}, not j{number}: {prefix} ag go --entry j{decision.named[0]}.'
    if kind == 'used_up_current' and facts.current is not None:
        started, title = facts.current
        return (f'Batch used up. j{started} ({_one_line(title)}), your current job, started today and is still open: '
                f'carry on with it ({prefix} ag go --entry j{started} spends nothing). Else {LATER[0].lower()}'
                f'{LATER[1:]}')
    if kind == 'used_up':
        return f'Batch used up: the coordinator sees it on the board. {LATER}'
    if kind == 'day_not_open':
        return f'Not cleared: no day is open. {LATER}'
    return AG_NOT_CLEARED  # no_grant (coordinator_gone is a record-only rule: never here)


def run_done(caller: AgCaller, now: datetime, job: str, note_file: str | None) -> int:
    """`ag done j<id> [--note-file F]`: close this chat's own job once started (a start under its title or handle).
    The note, checked before any write (cleaned, not blank, at most TEXT_MAX, no private name, the outside caps),
    goes to the job's sender (else the coordinator) as outside work, uncleared. Clearance left: the next cleared
    job's go line."""
    name = _joined(caller)
    number, prefix, pacing = _job_number(job), _prefix(), _pacing(caller, now)
    note = _note_text(caller.project, note_file) if note_file is not None else None
    stamp = _stamp(now)
    with _writing(caller.project) as conn:
        key = store.key_of(conn, caller.row_id)
        found = _own_job(conn, key, number, name)
        tasks = {start.task.strip().casefold() for start in pacing.starts}
        title = (found['title'] or '').strip()
        if not (title and title.casefold() in tasks) and f'j{number}' not in tasks and not found['current'] \
                and found['set_aside'] is None:  # a cleared go keeps its day's starts only: on this row only
            raise Refusal(NOT_STARTED.format(id=number, prefix=prefix))  # ag go sets a job current or aside
        lines = [CLOSED.format(id=number, title=_one_line(title) or f'j{number}')]
        if note is not None:
            owner = _note_owner(conn, pacing.coordinator, name, found['origin_from'])
            shown = owner_name(conn, caller.project, owner)
            filed = store.file_external(conn, owner, name, title_of(note), note, stamp)
            lines.append(NOTE_FILED.format(id=filed, owner=shown))
        _clear_doing(conn, caller.row_id, title or f'j{number}', stamp)  # B3b-N2: go's doing line, a handle when blank
        store.close_job(conn, number, 'done', stamp, 'session')
        following = _next_cleared(conn, pacing, key, now) if key is not None else None
    if following is not None:
        lines.append(NEXT_CLEARED.format(left=following[0], prefix=prefix, id=following[1]))
    print('\n'.join(lines))
    return 0


def _clear_doing(conn: Connection, row: str, title: str, stamp: str) -> None:
    """The doing line cleared when it names the job closing (before the close; the payload read back whole)."""
    own = _own_payload(store.read_sessions(conn), row)
    status = own.get('status') if own is not None else None
    if own is None or not status or not title or (status.get('doing') or '').strip().casefold() != title.casefold():
        return
    store.write_session(conn, {**own, 'status': {**status, 'doing': '', 'at': stamp}, 'updatedAt': stamp}, stamp)


def _note_text(project: Path, note_file: str) -> str:
    note = sanitize(_input_text(note_file, 'note'))
    if not note.strip():
        raise Refusal(BLANK)
    if len(note) > TEXT_MAX:
        raise Refusal(TOO_LONG.format(length=len(note), most=TEXT_MAX))
    if _holds_private(project, note):
        raise Refusal(PRIVATE)
    return note


def _note_owner(conn: Connection, coordinator: Coordinator | None, name: str, sender: int | None) -> int:
    """Who the note is filed for: the job's sender, else the coordinator; refused (before any write) past send's
    caps, or once the name is off the outside list."""
    if name not in store.externals(conn):
        raise Refusal(UNREGISTERED.format(name=name))
    if store.open_external_count(conn, name) >= OPEN_PER_NAME:
        raise Refusal(NAME_FULL.format(name=name, most=OPEN_PER_NAME))
    if store.open_external_count(conn, None) >= OPEN_PER_DB:
        raise Refusal(PROJECT_FULL.format(most=OPEN_PER_DB))
    if sender is not None:
        return sender
    if coordinator is None:
        raise Refusal(NO_COORDINATOR)
    return store.party(conn, coordinator.holder, None)


def _next_cleared(conn: Connection, pacing: _Pacing, key: int, now: datetime) -> tuple[int, int] | None:
    """After a done: the clearance left and the first job go would clear now, this row's and open, in the grant's
    order (else the row's open jobs'); None when none."""
    named = sessions_go._granted_jobs(pacing.grant) if pacing.grant is not None else []
    jobs = [store.job(conn, number) for number in named] if named else list(store.open_jobs(conn, key))
    for found in jobs:
        if found is None or found['closed_at'] is not None or found['owner'] != key:
            continue
        decision = sessions_go.go_decision(_facts(conn, pacing, found['id'], key), found['title'] or f"j{found['id']}",
                                           now)
        if decision.kind == 'cleared':
            return decision.left, found['id']
    return None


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
