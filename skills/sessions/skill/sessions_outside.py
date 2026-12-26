"""An outside harness's row on the board, harness-neutral (Pi spec I10): the caller check, the row id, join, leave, and
the working verbs status, inbox, go (Claude go's own go_decision), done, send; the briefing join prints and the
paste-once text `external add <harness>:<role>` prints. Each verb takes a Harness record (its id and name prefixes,
verb words, env id name, prefix file, protected set, texts); `AG` = Antigravity's, sessions_ag's `ag` verbs = thin
wrappers. Runs sandboxed (AG spec D9): outside the project it reads only this skill folder (the prefix file) and writes
nothing; never find_caller, Claude's records or process states. Except Pi's send (Pi spec D3 [I7]): j58's path, which
reads them as any outside agent's `send --external` does. Part of sessions.py, one module per area."""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import re
import sqlite3
import unicodedata
from collections.abc import Callable, Collection, Mapping
from datetime import datetime
from pathlib import Path

import outside_hook_core as core  # row_id read at call time: one rule with the hooks (Pi plan N4)
import sessions_bridge  # bridge_state read at call time: the seam tests replace
import sessions_directory  # its _markers_above read at call time: the seam tests replace
import sessions_fold  # an outside done unfolds what folded under the job (j478 S)
import sessions_go  # go_decision read at call time: one rule set with Claude go (spec D3)
import sessions_handover  # end_waits_on: a Claude session's wait on this row ends at its done (j397)
import sessions_outside_rows as outside_rows  # per-harness row constants: busy stale, state folder (Pi plan N6)
import sessions_sender_verbs as sender_verbs  # j325 R20: done --note's named check and title
import sessions_store as store
import sessions_wake_file as wake_file
from sessions_base import AG_PREFIX, AGREEMENT, config_root, LINE_MAX, NOT_SET_UP, process_state, Refusal, \
    _stamp, State, STUCK_ON_WORDS, TEXT_MAX, _unstuck
from sessions_coordination import Coordinator, Grant, grant_for, _pause_text
from sessions_seat import project_seat
from sessions_day import past_share
from sessions_external import (BLANK, file_sent, frame_outbox, _holds_private, NAME_FULL, NO_COORDINATOR, _one_line,
                               OPEN_PER_DB, OPEN_PER_NAME, PRIVATE, PROJECT_FULL, _shown_outside, TOO_LONG,
                               UNREGISTERED, valid_name)
from sessions_files import (_claim, _input_text, load_session_files, _payload, project_root, _reading, SessionFile,
                            Start, _writing)
from sessions_mode import SHARE_SPENT
from sessions_park import Park, park_of
from sessions_pi_caller import PI_NO_SESSION_ID, PI_SESSION_ENV, pi_mark, pi_project, require_extension
from sessions_store import Connection, sanitize, title_of
from sessions_when import when_text

CONVERSATION_MAX = 256  # an outside id's cap (ANTIGRAVITY_CONVERSATION_ID measured: a 36-character UUID)
BARE_PREFIX = 'sessions.py'  # the command lines' start when no prefix file says the real one

BAD_ROLE = '{role} is no role: lowercase letters, digits and hyphens, 1-32 of them.'
UNKNOWN_ROLE = ("{name} is not on this project's outside list: the coordinator adds it (external add {name}) on the "
                "user's word.")
WAITS = 'waits for a grant'
STATUS_NEEDS = 'Give --doing T, --stuck T, or both (T: one line of text).'
BLANK_LINE = '{label} is blank once cleaned: give one line of text.'
STATUS_SAVED = 'Status saved: the board shows it, marked as outside text.'
NO_NEWS = 'No messages and no open jobs for {name}.'
CLOSED = 'Closed j{id}: {title}.'
NOTE_FILED = "Your note is j{id}, for {owner}: it waits for the coordinator's clear."
BRIDGE_DUE = 'rules bridge {state}: a Claude session runs sessions.py bridge --apply in {project}'


@dataclasses.dataclass(frozen=True)
class Texts:
    """A harness's own words: its verb lines and what its sessions are called. Templates keep their fields."""
    only: str  # run under Claude Code: refused
    no_id: str  # the env id missing or invalid
    other_name: str  # {held}, {name}
    bound: str  # {name}
    not_joined: str
    leave_open: str  # {name}, {jobs}
    left: str  # {name}
    bad_job: str  # {given}
    not_yours: str  # {id}, {name}
    not_started: str  # {id}, {prefix}
    later: str  # a STOP's last sentence
    not_cleared: str  # no grant
    not_now: str  # {prefix}, {id}
    next_cleared: str  # {left}, {prefix}, {id}
    on_needs_stuck: str
    unknown_on: str  # {on}
    main_thread: str
    no_prefix: str
    briefing: str  # {name}, {protected}, {main_thread}, {prefix}
    added: str  # {name}: external add's first line
    paste_lead: str
    paste_text: str  # {prefix}, {role}


@dataclasses.dataclass(frozen=True)
class Harness:
    """One outside harness, as its verbs see it. Row constants (busy stale, state folder) are read from
    sessions_outside_rows by `key`, never copied here (Pi plan N6)."""
    key: str  # sessions_outside_rows' harness name (AG, PI)
    row_prefix: str  # a row id's start: outside_hook_core.ROW_PREFIXES
    name_prefix: str  # a name on the externals list: <name_prefix><role>
    verb: str  # the command words before a verb, as the texts write them: `ag`
    env_id: str  # the env key holding the harness's own session id
    prefix_file: Path  # {"prefix": "<command>"}: the install's exact command start
    protected: tuple[str, ...]  # spec D7: a bound row never writes these
    texts: Texts
    locate: Callable[[Mapping[str, str], Path], Path] | None = None  # (env, cwd) -> project, with its own set-up and
    # coordinator checks; None: cwd's project root
    own_tree: bool = False  # Pi spec D3 [I5]: join makes the row's worktree and writes state `bound` (R5)
    branch: str = ''  # an own-tree row's branch, {role} filled: the briefing's {branch}
    paid_spend: Callable[[OutsideCaller, datetime, Mapping[str, str] | None],
                         tuple[str | None, Callable[[contextlib.ExitStack], str | None]]] | None = None

    @property
    def busy_stale_s(self) -> int:
        return outside_rows.BUSY_STALE_S[self.key]

    def state_folder(self, env: Mapping[str, str]) -> Path:
        return outside_rows.state_folder(self.key, env)


AG = Harness(
    key=outside_rows.AG, row_prefix=AG_PREFIX, name_prefix='antigravity:', verb='ag',
    env_id='ANTIGRAVITY_CONVERSATION_ID',
    prefix_file=Path(__file__).with_name('ag-command.json'),  # the Claude install copies the plugin's
    protected=('.claude/', 'AGENTS.md', 'AGENTS.override.md', 'CLAUDE.md', 'CLAUDE.local.md', '.agents/', '.codex/',
               '.git/', '.gemini/', '.pi/'),  # every instruction file name
    texts=Texts(
        only=('`ag` verbs are for an Antigravity chat; this runs under Claude Code (CLAUDE_CODE_SESSION_ID is set, or '
              'Claude Code runs above this process). A Claude session uses the other sessions.py verbs.'),
        no_id=(f'`ag` verbs need ANTIGRAVITY_CONVERSATION_ID, the id Antigravity sets for its chat: 1-'
               f'{CONVERSATION_MAX} characters, no spaces or control characters. Run them from the Antigravity chat.'),
        other_name=('This chat is joined as {held}: one chat, one name. To take {name} instead, run `ag leave` first '
                    '(refused while {held} owns open jobs).'),
        bound=('{name} is bound to another Antigravity chat. It frees when that chat runs `ag leave`, or when the '
               'coordinator runs `external release {name}`.'),
        not_joined='This chat holds no name here: join first (ag join --role ROLE, a role the coordinator added).',
        leave_open=('{name} still owns open jobs: {jobs}. Finish each (ag done j<id> --note-file F), or ask the user '
                    'to have them moved (ag status --stuck T --on user); then ag leave.'),
        left="Left {name}: the name is free; this chat's row stays for its job history.",
        bad_job='{given} is no job handle: give j<id>, as ag inbox shows it.',
        not_yours='j{id} is no open job of {name}: ag inbox lists the jobs this chat may work on.',
        not_started='j{id} has not started here: {prefix} ag go --entry j{id} first.',
        later='Stop now: you see a change at a later turn (ag inbox).',
        not_cleared=('Not cleared yet: this job waits for the coordinator, who sees it on the board. Stop now: when it '
                     'grants the job, ag inbox shows its go line; you see it at a later turn.'),
        not_now='not now: {prefix} ag go --entry j{id} says why',
        next_cleared='Next, cleared ({left} left): {prefix} ag go --entry j{id}',
        on_needs_stuck='--on goes with --stuck: what blocks this chat, then on whom (user, blocked or a session).',
        unknown_on=('{on} is no one this chat can be stuck on: --on takes user, blocked, or one session name the '
                    'listing shows.'),
        main_thread='Run board commands in this main chat only, never from a subagent.',
        no_prefix=('No ag-command.json beside sessions.py, so the exact command line is unknown: ask the user to run '
                   'the Antigravity plugin install, then the Claude install, which copies the line here.'),
        briefing="""You joined this project's board as {name}.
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
- this chat stops working here: {prefix} ag leave""",
        added='Added {name}: an Antigravity chat joins the board as it (ag join); you clear each report it files.',
        paste_lead='Paste this once into the Antigravity chat that takes the role:',
        paste_text=('Run `{prefix} ag join --role {role}` in this main chat, then read the sinter-inbox skill and '
                    'follow it.')))

PI_TREE = 'pi-{role}'  # a joined Pi row's worktree folder, under .claude/worktrees (spec D3 [I5])
PI_BRANCH = 'pi/{role}'  # its branch
# The extension never ran for this session (no extensionSeenAt); PI_NO_EXTENSION (sessions_pi_caller) = it is not in this Pi process.
NO_EXTENSION = ("Sinter's Pi extension has not run in this Pi session (no extensionSeenAt in its state): install it "
                "(the user runs sinter.py install, with --harness pi where Pi has its own Sinter), start Pi again, then join.")

PI = Harness(
    key=outside_rows.PI, row_prefix=core.PI_PREFIX, name_prefix=outside_rows.PI_HARNESS, verb='pi session',
    env_id=PI_SESSION_ENV,
    prefix_file=Path(__file__).with_name('pi-command.json'),  # sinter.py install writes it (plan R6), never a verb
    protected=AG.protected,
    locate=pi_project, own_tree=True, branch=PI_BRANCH,
    texts=Texts(
        only=('`pi session` verbs are for a Pi session; this runs under Claude Code (CLAUDE_CODE_SESSION_ID is set, or '
              'Claude Code runs above this process). A Claude session uses the other sessions.py verbs.'),
        no_id=PI_NO_SESSION_ID,
        other_name=('This Pi session is joined as {held}: one session, one name. To take {name} instead, run `pi '
                    'session leave` first (refused while {held} owns open jobs).'),
        bound=('{name} is bound to another Pi session. It frees when that session runs `pi session leave`, or when '
               'the coordinator runs `external release {name}`, or when its Pi process has ended (a crash or a closed '
               'terminal): join again then.'),
        not_joined=('This Pi session holds no name here: join first (pi session join --role ROLE, a role the '
                    'coordinator added).'),
        leave_open=('{name} still owns open jobs: {jobs}. Finish each (pi session done j<id> --note-file F), or ask '
                    'the user to have them moved (pi session status --stuck T --on user); then pi session leave.'),
        left=("Left {name}: the name is free; this session's row stays for its job history, its tree and branch for "
              "their work."),
        bad_job='{given} is no job handle: give j<id>, as pi session inbox shows it.',
        not_yours='j{id} is no open job of {name}: pi session inbox lists the jobs this session may work on.',
        not_started='j{id} has not started here: {prefix} pi session go --entry j{id} first.',
        later='Stop now: you see a change at a later turn (pi session inbox).',
        not_cleared=('Not cleared yet: this job waits for the coordinator, who sees it on the board. Stop now: when it '
                     'grants the job, pi session inbox shows its go line; you see it at a later turn.'),
        not_now='not now: {prefix} pi session go --entry j{id} says why',
        next_cleared='Next, cleared ({left} left): {prefix} pi session go --entry j{id}',
        on_needs_stuck='--on goes with --stuck: what blocks this session, then on whom (user, blocked or a session).',
        unknown_on=('{on} is no one this session can be stuck on: --on takes user, blocked, or one session name the '
                    'listing shows.'),
        main_thread='Run board commands in this main session only, never from a subagent.',
        no_prefix=('No pi-command.json beside sessions.py, so the exact command line is unknown: ask the user to run '
                   'sinter.py install, which writes the line there.'),
        briefing="""You joined this project's board as {name} (project {project}).
Your own tree: {tree}, branch {branch}. Work in that folder: give write and edit paths inside it, start each bash
command with a cd into it; change and commit files only there (the board still resolves to the project). When you next
start work after a landing, rebase your tree onto main first.
Your scratch folder: {scratch}, for files that are not the work (a done report): never in the tree, never committed.
Protected: inside your tree, never change {protected} (each a whole path part, at any depth below the tree).
With Sinter's Pi extension, write and edit stay inside your own tree and your scratch folder, and bash, powershell,
find and grep meet the same command rules as a Claude session. On a turn the board started (a wake), commands run only
in your own tree or scratch folder. Other tools (MCP, other extensions' tools) are not checked: they can write anywhere,
so keep their writes inside those two folders yourself.
A Pi started without Sinter's extension (-ne) cannot use the board until it is restarted without -ne.
{main_thread}
Board commands (T = one line of text, quoted; F = a file):
- every turn, first, before other work: {prefix} pi session inbox
- what you are doing: {prefix} pi session status --doing T
- a question for the user, or what blocks you: {prefix} pi session status --stuck T --on user
- before you start a job: {prefix} pi session go --entry j<id>
- a job finished, report in F (scratch folder):
  {prefix} pi session done j<id> --note-file F
- work for another session, in F (the coordinator clears it): {prefix} pi session send --to <name> --text-file F
- a reply or note for the coordinator: {prefix} msg send --to role:coordinator --text T
- this session stops working here: {prefix} pi session leave""",
        added=("Added {name}: a Pi session with Sinter's Pi extension joins the board as it (pi session join); you "
               "clear each report it files."),
        paste_lead='Paste this once into the Pi session that takes the role:',
        paste_text=('Run `{prefix} pi session join --role {role}` in this main session, then follow the briefing it '
                    'prints.')))


def row_id(conversation: str, harness: Harness) -> str:
    """The row's conversation_id: outside_hook_core.row_id under the harness's prefix (the hooks' own rule)."""
    return core.row_id(conversation, harness.row_prefix)


def valid_conversation(value: str) -> bool:
    """A harness's own session id as a route (never authentication): non-empty, at most CONVERSATION_MAX, no
    whitespace, no control or format characters."""
    return 0 < len(value) <= CONVERSATION_MAX and not any(
        char.isspace() or unicodedata.category(char).startswith('C') for char in value)


@dataclasses.dataclass(frozen=True)
class OutsideCaller:
    project: Path
    conversation: str
    row_id: str
    name: str | None  # the name the row holds now; None: not joined, or left
    state: Path | None = None  # an own-tree harness's state folder (its rows' `bound`); None for AG
    mark: str = ''  # an own-tree harness's env mark from its extension (Pi spec D5); '' for AG, or absent


def outside_caller(env: Mapping[str, str], harness: Harness, markers: Callable[[], Collection[str]] | None = None,
                   cwd: Path | None = None, claim: bool = True) -> OutsideCaller:
    """The outside session running a verb: no Claude Code (its env key, or a claude process above), a valid id under
    the harness's env key, a set-up project with a coordinator (project = cwd's, D9; Pi: harness.locate's). Claims
    the project first, so the command's checks and writes sit in one write transaction (two joins of one name: one
    wins); `claim` False (Pi join, ruling T4b-b): its reads and writes take their own transactions, no git under one."""
    if 'CLAUDE_CODE_SESSION_ID' in env or 'claude' in (markers or sessions_directory._markers_above)():
        raise Refusal(harness.texts.only)
    conversation = env.get(harness.env_id)
    if conversation is None or not valid_conversation(conversation):
        raise Refusal(harness.texts.no_id)
    here = Path.cwd() if cwd is None else cwd
    if harness.locate is not None:
        project = harness.locate(env, here)  # its own set-up and coordinator refusals
        if claim:
            _claim(project)
    else:
        project = project_root(here)
        if not (project / AGREEMENT).is_file():
            raise Refusal(NOT_SET_UP)
        _claim(project)  # before the first read
        if project_seat(project) is None:
            raise Refusal(NO_COORDINATOR)
    row = row_id(conversation, harness)
    with _reading(project) as conn:
        own = _own_payload(store.read_sessions(conn) if conn is not None else [], row)
    name = own.get('name') if own is not None else None
    return OutsideCaller(project, conversation, row, name if isinstance(name, str) and name else None,
                         harness.state_folder(env) if harness.own_tree else None,
                         pi_mark(env) if harness.own_tree else '')


def _own_payload(payloads: list[dict], row: str) -> dict | None:
    return next((payload for payload in payloads if payload['sessionId'] == row), None)


def command_prefix(path: Path) -> str | None:
    """The exact start of a sessions.py command line in the harness, as the install wrote it; None when the file is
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


def briefing(name: str, prefix: str | None, harness: Harness, project: Path | None = None,
             tree: Path | None = None, scratch: Path | None = None) -> str:
    """What join prints: the name, the protected set, the main-thread rule and the exact command lines (an own-tree
    harness: its project, tree, branch and scratch folder too); no prefix -> a bare sessions.py and the harness's
    no_prefix line."""
    texts, role = harness.texts, name[len(harness.name_prefix):]
    text = texts.briefing.format(name=name, protected=', '.join(harness.protected), main_thread=texts.main_thread,
                                 prefix=prefix or BARE_PREFIX, project=project.as_posix() if project else '',
                                 tree=tree.as_posix() if tree else '', branch=harness.branch.format(role=role),
                                 scratch=scratch.as_posix() if scratch else '')
    return text if prefix is not None else f'{text}\n{texts.no_prefix}'


def added_text(name: str, harness: Harness) -> str:
    """What `external add <harness>:<role>` prints: the name added, then the paste-once text (no prefix file: the
    no_prefix line instead, as no exact line can be given)."""
    texts, prefix = harness.texts, command_prefix(harness.prefix_file)
    lines = [texts.added.format(name=name)]
    lines += [texts.no_prefix] if prefix is None else [
        texts.paste_lead, texts.paste_text.format(prefix=prefix, role=name[len(harness.name_prefix):])]
    return '\n'.join(lines)


def run_verb(env: Mapping[str, str], now: datetime, args: argparse.Namespace, harness: Harness) -> int:
    """One verb (args.verb: join, leave, status, inbox, go, done, send; Pi's read-only roles) for the caller the env
    names. An own-tree harness's bound row: the extension's mark first (Pi spec D5), every verb."""
    paid_go = args.verb == 'go' and harness.paid_spend is not None
    defer = harness.own_tree and (args.verb in ('join', 'roles') or paid_go)
    caller = outside_caller(env, harness, claim=not defer)
    if harness.own_tree:
        require_extension(caller.mark, _state_of(caller), caller.row_id, now, database_bound=caller.name is not None)
    if args.verb == 'join':
        return run_join(caller, args.role, now, harness, getattr(args, 'add', False), getattr(args, 'nonce', None),
                        env=env)
    if args.verb == 'leave':
        return run_leave(caller, now, harness)
    if args.verb == 'roles':
        import sessions_pi_pick as pick  # call time: it sits above this part
        return pick.run_roles(caller, env, args.previous)
    import sessions_outside_verbs as verbs  # call time: it imports this module
    if args.verb == 'status':
        return verbs.run_status(caller, now, args.doing, args.stuck, args.on, harness)
    if args.verb == 'inbox':
        return verbs.run_inbox(caller, now, args.peek, harness)
    if args.verb == 'go':
        return verbs.run_go(caller, now, args.entry, harness, env)
    if args.verb == 'send':
        return verbs.run_send(caller, env, now, args.to, args.text_file, harness)
    return verbs.run_done(caller, now, args.job, args.note_file, harness)


def run_join(caller: OutsideCaller, role: str, now: datetime, harness: Harness, add: bool = False,
             nonce: str | None = None, env: Mapping[str, str] | None = None) -> int:
    """Bind this session's row to <name_prefix><role> (a name on the externals list) and print the briefing. Same
    session, same name: the briefing again, nothing written. Another name held here, or this name bound to another
    session: refused (AG: no takeover; Pi: a successor's takeover, sessions_pi_session). `add`, `nonce`: Pi's
    `--add` (sessions_pi_join_intent)."""
    name = harness.name_prefix + role.strip()
    if not valid_name(name):
        raise Refusal(BAD_ROLE.format(role=_one_line(role)))
    if harness.own_tree:
        import sessions_pi_session as trees  # call time: it sits above this part
        _healed(caller, now, harness)  # review M7: a stale `bound` never outlives a join, refused or not
        return trees.join_own_tree(caller, name, now, harness, add, nonce, env)
    stamp = _stamp(now)
    with _writing(caller.project) as conn:
        if name not in store.externals(conn):
            raise Refusal(UNKNOWN_ROLE.format(name=name))
        if caller.name == name:
            _print_briefing(name, caller.project, harness)
            return 0
        if caller.name is not None:
            raise Refusal(harness.texts.other_name.format(held=_one_line(caller.name), name=name))
        payloads = store.read_sessions(conn)
        if any(payload.get('name') == name and payload['sessionId'] != caller.row_id for payload in payloads):
            raise Refusal(harness.texts.bound.format(name=name))
        own = _own_payload(payloads, caller.row_id) or _payload(None, caller.row_id)
        store.write_session(conn, {**own, 'name': name, 'pid': None, 'procStart': None, 'cwd': str(caller.project),
                                   'updatedAt': stamp}, stamp)
    _print_briefing(name, caller.project, harness)
    return 0


def _healed(caller: OutsideCaller, now: datetime, harness: Harness) -> str | None:
    """An own-tree caller's stale `bound` dropped (sessions_pi_session.drop_stale_bound): the name; else None."""
    if not harness.own_tree:
        return None
    import sessions_pi_session as trees  # call time: it sits above this part
    return trees.drop_stale_bound(caller, now)


def _state_of(caller: OutsideCaller) -> Path:
    if caller.state is None:  # outside_caller gives every own-tree harness's caller its state folder
        raise ValueError('an own-tree caller carries its state folder')
    return caller.state


def _print_briefing(name: str, project: Path, harness: Harness, tree: Path | None = None,
                    scratch: Path | None = None) -> None:
    """The briefing, then (AG: the bridge feeds Antigravity's rules) one line when the project's rules bridge is
    missing or stale (an outside session cannot run bridge: it names who does)."""
    print(briefing(name, command_prefix(harness.prefix_file), harness, project, tree, scratch))
    if harness.key != outside_rows.AG:
        return
    try:
        state = sessions_bridge.bridge_state(project)
    except Exception:  # noqa: BLE001 -- join never fails on the bridge: an unreadable file leaves the line out
        return
    if state is not None:
        print(BRIDGE_DUE.format(state=state, project=project.as_posix()))


def run_leave(caller: OutsideCaller, now: datetime, harness: Harness) -> int:
    """Give the name back: refused while the row owns open jobs (named); else the name cleared, the row kept for its
    jobs' history."""
    if caller.name is None:
        healed = _healed(caller, now, harness)  # review M7: a stale `bound` the upgrade could not drop
        if healed is None:
            raise Refusal(harness.texts.not_joined)
        wake_file.drop_later(_state_of(caller), caller.row_id)
        print(harness.texts.left.format(name=healed))
        return 0
    stamp = _stamp(now)
    with _writing(caller.project) as conn:
        key = store.key_of(conn, caller.row_id)
        jobs = store.open_jobs(conn, key) if key is not None else []
        if jobs:
            raise Refusal(harness.texts.leave_open.format(name=caller.name,
                                                          jobs=', '.join(f"j{job['id']}" for job in jobs)))
        own = _own_payload(store.read_sessions(conn), caller.row_id) or _payload(None, caller.row_id)
        import sessions_pi_session as trees  # call time: it sits above this part
        with trees.bound_cleared(_state_of(caller), caller.row_id, caller.project) if harness.own_tree \
                else contextlib.nullcontext():  # R5, T2b-M3, T4b-M1: `bound` cleared before the write, back if it fails
            store.write_session(conn, {**own, 'name': None, 'updatedAt': stamp}, stamp)
            if harness.own_tree:  # j614 S2b: the seat follows the name
                trees.release_seat(conn, caller.name[len(harness.name_prefix):], caller.row_id, stamp)
    if harness.own_tree:  # Pi spec D1 [m13]: its wake goes with the name, after the commit
        wake_file.drop_later(_state_of(caller), caller.row_id)
    print(harness.texts.left.format(name=caller.name))
    return 0


def __getattr__(name: str):
    """The working verbs moved to sessions_outside_verbs (file size): `outside.run_status` and the rest still resolve."""
    import sessions_outside_verbs as verbs  # call time: it imports this module
    if name in verbs.MOVED:
        return getattr(verbs, name)
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
