"""Role lines (j529 spec D1-D3): each role's seat state, each member's chat mode and how it continues the role, as
codes only (no command text, id of a conversation, folder, token, hash or pid); `text_lines` builds the lines `role show`
prints from fixed templates. Project = the main tree, always (the role store lives there). Read-only."""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

import harness_table
import sessions_harness
import sessions_msg_store as msg_store
import sessions_role
import sessions_role_codex as codex
import sessions_role_seat as seat
import sessions_role_shelf as shelf
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
from role_fence import fence_off, ROLE_POWERS
from role_identity import start_value
from role_note_text import released_by
from sessions_base import _parse_moment, is_this_machine, State, this_machine_stamp
from sessions_chat_view import chat_views, ChatView, CLAUDE
from sessions_coordination import holder_record
from sessions_directory import build_directory, Caller, Directory, find_caller
from sessions_files import _reading, load_session_files
from sessions_harness import BOTH, Item, render
from sessions_outside_rows import AG_BUSY_STALE_S, BUSY_STALE_S

ROLE_LINES_VERSION = 1
# The readers' caps (projection.py, workspaceRoles.ts: equal values): past one they drop every role, so board data
# stays within them.
ROLES_MAX = 64
ROLE_MEMBERS_MAX = 128
STATES = ('held', 'holder-gone', 'vacant', 'reserved')
HOWS = ('holds', 'claim', 'owner-takeover', 'setup', 'none')
CHAT_MODES = ('running', 'resume', 'recover', 'picker', 'none', 'unknown')
CHAT_STATES = ('busy', 'idle', 'quiet', 'closed')  # j614 S6 T3: a board member's chat, from its ChatView
CLOSED = 'closed'
UNKNOWN = 'unknown'
LEGACY_LABEL = 'coordinator (before roles)'  # a legacy holder with no session name: never its id
ID_FORM = re.compile(sessions_harness.ID_PATTERN)
LITERALS = ('role', 'claim', '--takeover', '--to', 'resume', 'setup', '--coordinator', '--dry-run')
IN_PROJECT = "# in a terminal in this project's folder:"
THEN_SAY = '# then say in that chat:'
TAKE_OVER = 'take over {role}'  # a Codex chat: its skill knows the command
OWNER_RUNS = '# the owner runs, in the same folder:'
SETUP_HEAD = "# in a terminal in this project's folder, set the coordinator up first:"
PI_TAG = 'pi'
CANNOT_HOLD = '# this harness cannot hold a role yet'
NO_LINES = '# no lines: the sessions script path holds characters a pasted command cannot carry'


class _Context(NamedTuple):
    root: Path
    directory: Directory | None
    files: Mapping
    records: list | None
    state_of: Callable[[int, int | None], State]
    chats: Mapping[str, ChatView] | None = None  # board only: member key -> its chat; None = no row/state keys
    now: datetime | None = None
    joins: dict[str, str] | None = None  # filled: chat row -> the member id it joins (board chats[] `member`)


def role_lines(root: Path, env: Mapping[str, str], now: datetime, conn, records: list | None,
               state_of: Callable[[int, int | None], State], directory: Directory | None = None,
               project: Path | None = None, chats: Collection[ChatView] | None = None,
               joins: dict[str, str] | None = None, caller: Caller | None = None) -> list[dict]:
    """One D2 entry per role (ROLE_POWERS names + any in the tables, sorted). `conn`: the main tree's store; `records`
    None = unreadable (holders not gone); `directory`: one built for the main tree, else built here once; `project`:
    the store's folder (the main tree), else resolved here; `chats` (board only): each member gains `row` and `state`
    from its chat (T3), `joins` gets each joined chat's member id; `caller`: as _main_directory.
    Main tree unknown (git cannot say) -> no directory (modes unknown), agreement read as without
    the coordinator section; never the caller's own root. Raises only on a store error (the caller's error scope)."""
    names = sorted({*ROLE_POWERS, *(name for (name,) in conn.execute(
        'SELECT role FROM role_bindings UNION SELECT role FROM role_members'))})
    main = directory.root if directory is not None else project or _main(root, env)
    if directory is None and main is not None:
        directory = _main_directory(root, env, now, state_of, main, caller)
    try:
        files = load_session_files(main) if directory is not None and main is not None else {}
    except Exception:
        directory, files = None, {}
    by_member = None if chats is None else _by_member(conn, chats)
    if by_member is not None and joins is not None:  # FR2: every chat names its member key, a role member or not
        joins.update({view.row: key for key, view in by_member.items()})
    context = _Context(root, directory, files, records, state_of, by_member, now, joins)
    return [_entry(conn, name, main, context) for name in names]


def _by_member(conn, views: Collection[ChatView]) -> dict[str, ChatView]:
    """Member key -> chat: a Claude chat under its store key (role_members.member_id), any other under its row (a Pi or
    AG member id; a Codex member's chat_member). A key the store cannot give: that chat matches no member."""
    found: dict[str, ChatView] = {}
    for view in views:
        key: str | None = view.row
        if view.tool == CLAUDE:
            try:
                row = store.key_of(conn, view.row)
            except Exception:
                row = None
            key = None if row is None else str(row)
        if key:
            found.setdefault(key, view)
    return found


def chat_state(view: ChatView | None, now: datetime) -> str:
    """T3: busy -> busy; open, not busy -> idle, or quiet once unseen past its tool's stale time (a Claude record
    has none: never quiet); not open, or no chat -> closed."""
    if view is None or not view.open:
        return CLOSED
    if view.busy:
        return 'busy'
    if view.tool == CLAUDE:
        return 'idle'
    seen = _parse_moment(view.since)
    stale = BUSY_STALE_S.get(view.tool, AG_BUSY_STALE_S)
    return 'quiet' if seen is None or (now - seen).total_seconds() >= stale else 'idle'


def _main(root: Path, env: Mapping[str, str]) -> Path | None:
    """The main tree for this process's caller; None when git cannot say or anything fails."""
    try:
        return sessions_role.main_tree(find_caller(root, env, need_records=False).root)
    except Exception:
        return None


def _main_directory(root: Path, env: Mapping[str, str], now: datetime,
                    state_of: Callable[[int, int | None], State], main: Path,
                    caller: Caller | None = None) -> Directory | None:
    """A directory whose caller root is the main tree (a linked worktree's caller re-rooted); None when it fails.
    `caller`: known already, so not asked for."""
    try:
        caller = caller or find_caller(root, env, need_records=False)
        if main != caller.root:
            caller = dataclasses.replace(caller, root=main)
        return build_directory(root, env, now, state_of, caller=caller)
    except Exception:
        return None


def member_live(conn, member: roles.Member, records: list | None,
                state_of: Callable[[int, int | None], State]) -> bool | None:
    """Whether `member`'s session runs, from the records directly (a linked worktree's session too): None when the
    records cannot be read or a stored pid has no start time, False with no session row. Role lines and `resume R:M` both ask this before planning:
    never a resume of a live or maybe-live conversation (j529 I2)."""
    if records is None:
        return None
    if member.session_row is None:
        return False
    if seat.live_record(conn, member, records, state_of) is not None:
        return True
    if member.pid is not None and start_value(member.proc_start) is None:
        return None  # a pid with no start time cannot be told from a reused one: maybe live (re-review N1)
    return False


def _table_label(harness: str | None) -> str | None:
    if harness is None:
        return None
    try:
        return harness_table.get(harness).label
    except Exception:
        return harness


def _membership(harness: str) -> str | None:
    try:
        return harness_table.get(harness).membership
    except Exception:
        return None


def _claude_name() -> str | None:
    """The table's harness whose rows hold the bare id (a legacy holder's); None when the table cannot be read."""
    try:
        return next(name for name in harness_table.names() if harness_table.get(name).row_prefix == '')
    except Exception:
        return None


def _legacy_label(files: Mapping, holder: str) -> str:
    named = files.get(holder)
    if named is None:
        named = next((file for file in files.values() if holder in file.former_ids), None)
    return named.name if named is not None and named.name else LEGACY_LABEL


def _entry(conn, name: str, main: Path | None, context: _Context) -> dict:
    records, state_of = context.records, context.state_of
    binding = roles.binding(conn, name)
    members = roles.members(conn, name)
    by_id = {member.member_id: member for member in members}
    legacy = seat._legacy(conn) if binding is None and name == roles.COORDINATOR else None
    holder: dict | None = None
    if binding is not None and binding.holder is not None:
        found = by_id.get(binding.holder)
        harness = found.harness if found is not None else None
        holder = {'member': binding.holder, 'harness': harness, 'harnessLabel': _table_label(harness),
                  'label': found.label if found is not None else binding.holder, 'legacy': False}
        gone = found is not None and seat.holder_gone(conn, binding, records, state_of)
        state = 'holder-gone' if gone else 'held'
    elif binding is not None:
        state = 'reserved' if binding.reserved_for else 'vacant'
    elif legacy is not None:
        harness = _claude_name()
        holder = {'member': None, 'harness': harness, 'harnessLabel': _table_label(harness),
                  'label': _legacy_label(context.files, legacy.holder), 'legacy': True}
        state = 'held' if records is None or holder_record(legacy, records, state_of) is not None else 'holder-gone'
    else:
        state = 'vacant'
    setup = seat.setup_first(main, name)  # role claim's own check: no line offers a claim it refuses
    seat_facts = (binding, legacy, state, setup, ID_FORM.fullmatch(name) is not None)
    of_role, of_chats = shelf.line_fields(conn, name, members)
    return {'role': name, 'revision': binding.revision if binding else 0, 'since': binding.since if binding else None,
            'reservedFor': binding.reserved_for if binding else None, 'state': state,
            'fenceOff': name in fence_off(conn),  # j728 W2: the owner's switch, from the setting itself
            'holder': holder, **of_role,
            'members': [{**_member(conn, member, seat_facts, context), **of_chats[member.member_id]}
                        for member in members]}


def _member(conn, member: roles.Member, seat_facts: tuple, context: _Context) -> dict:
    found = {'member': member.member_id, 'harness': member.harness, 'label': member.label,
             'joinedAt': member.joined_at, 'leftAt': member.left_at,
             'tag': PI_TAG if member.harness == PI_TAG else None,  # a Pi chat in a role's row
             'chat': {'harness': member.harness, 'label': _table_label(member.harness),
                      'mode': _mode(conn, member, context)},
             'continue': _continue(conn, member, seat_facts)}
    if context.chats is not None and context.now is not None:  # T3: the board joins its chats[] by `row`
        view = context.chats.get(member.chat_member or member.member_id)
        # A Claude row is its conversation id: never in roles[] (D2 codes only); its chat names the member instead.
        found['row'] = view.row if view is not None and view.tool != CLAUDE else None
        found['state'] = chat_state(view, context.now)
        if view is not None and context.joins is not None:
            context.joins[view.row] = member.member_id  # a Codex member's id, not its chat's
    return found


def _mode(conn, member: roles.Member, context: _Context) -> str:
    """Live by the records -> running; records unreadable -> unknown (never resume a maybe-live chat); else its
    plan's mode (row -> plan_for_row; no row, or one the user joined -> member_plan); any failure -> unknown, the rest
    stands."""
    try:
        if member.session_row is None or codex.reads_as_codex(member):
            return sessions_harness.member_plan(member.harness).mode
        live = member_live(conn, member, context.records, context.state_of)
        if live is None:
            return UNKNOWN
        if live:
            return sessions_harness.RUNNING
        row = conn.execute('SELECT conversation_id FROM sessions WHERE id = ?', (member.session_row,)).fetchone()
        if context.directory is None or row is None or not row[0]:
            return UNKNOWN
        return sessions_harness.plan_for_row(context.directory, context.files, row[0], context.root).mode
    except Exception:
        return UNKNOWN


def _continue(conn, member: roles.Member, seat_facts: tuple) -> str | None:
    """Spec D2's rules, first match; an id off the id rule, or a membership the table cannot give -> None."""
    binding, legacy, state, setup, role_ok = seat_facts
    if member.left_at or not role_ok or not ID_FORM.fullmatch(member.member_id):
        return None
    if binding is not None and binding.holder == member.member_id:
        return 'holds'
    if setup:  # before 2b: claim refuses SETUP_FIRST ahead of every other rule (j529 I1)
        return 'setup'
    if legacy is not None and member.session_row is not None and \
            legacy.holder in seat._conversations(conn, (member.session_row,)):
        return 'claim'  # claim allows its own legacy holder
    membership = _membership(member.harness)
    if membership == 'later':
        return 'none'
    if membership == 'owner-join':
        return 'claim' if _codex_claims(conn, member, binding) else 'owner-takeover'
    if membership == 'session':
        mine = binding is not None and (binding.reserved_for == member.member_id or (
            work.carries_work(conn, binding.role) and released_by(conn, binding.role, member.member_id, binding.revision)))
        return 'claim' if state in ('vacant', 'holder-gone') or (state == 'reserved' and mine) else 'owner-takeover'
    return None  # extension-join (a Pi non-holder): joins by its extension's /sinter-join, no pasted line


def _codex_claims(conn, member: roles.Member, binding: roles.Binding | None) -> bool:
    """Whether this Codex chat may take the role itself: kept for it, or its own release nobody has claimed."""
    return (work.is_building(member.role) and not msg_store.chat_gone(conn, member.chat_member)
            and codex.claim_refusal(conn, member.role, member.member_id, binding) is None)


def text_lines(entry: dict, member: dict, script: Path, python_name: str) -> list[str]:
    """Spec D3's lines for `member` of role `entry`: fixed phrases, ids, codes and the script path only."""
    how, role, member_id = member.get('continue'), entry.get('role'), member.get('member')
    if how is None or not isinstance(role, str) or not isinstance(member_id, str) \
            or not ID_FORM.fullmatch(role) or not ID_FORM.fullmatch(member_id):
        return []
    if how == 'none':
        return [CANNOT_HOLD]
    head = [Item(python_name, 'command'), Item(str(script), 'path')]
    try:
        render(head, BOTH)
    except ValueError:
        return [NO_LINES]

    def line(*words: tuple[str, str]) -> str:
        return render([*head, *(Item(text, kind) for text, kind in words)], BOTH, LITERALS)

    if how == 'setup':
        return [SETUP_HEAD, line(('setup', 'literal'), ('--coordinator', 'literal'), ('--dry-run', 'literal'))]
    resume = [IN_PROJECT, line(('resume', 'literal'), (f'{role}:{member_id}', 'target'))]
    if how == 'holds':
        return resume
    if how == 'claim' and _membership(str(member.get('harness'))) == 'owner-join':
        return [*resume, THEN_SAY, TAKE_OVER.format(role=role)]
    if how == 'claim':
        return [*resume, THEN_SAY, 'Run: ' + line(('role', 'literal'), ('claim', 'literal'), (role, 'id'))]
    if how == 'owner-takeover':
        return [*resume, OWNER_RUNS, line(('role', 'literal'), ('claim', 'literal'), (role, 'id'),
                                          ('--takeover', 'literal'), ('--to', 'literal'), (member_id, 'id'))]
    return []


def _within_cap(entry: dict) -> dict:
    """`entry` with at most ROLE_MEMBERS_MAX members: every current one first, then the newest left ones; order kept."""
    members = entry['members']
    if len(members) <= ROLE_MEMBERS_MAX:
        return entry
    left = sorted((member for member in members if member['leftAt']), key=lambda member: member['leftAt'], reverse=True)
    current = [member for member in members if not member['leftAt']]
    kept = {id(member) for member in [*current, *left][:ROLE_MEMBERS_MAX]}
    return {**entry, 'members': [member for member in members if id(member) in kept]}


def _main_by_files(folder: Path) -> Path | None:
    """`folder` itself, spelled as git would, when its `.git` is a folder: a main tree, known with no git started. Else
    None, so git is asked: a `.git` file may point into a tree of somebody else, which git refuses."""
    git = folder / '.git'
    return folder.resolve() if git.is_dir() and (git / 'HEAD').is_file() else None


def board_roles(root: Path, caller, directory: Directory | None, now: datetime,
                state_of: Callable[[int, int | None], State], env: Mapping[str, str],
                views: Collection[ChatView] | None = None, joins: dict[str, str] | None = None,
                main: Path | None = None) -> dict:
    """{'roles', 'rolesVersion'} for board data, or {} on any failure (own error scope). Main tree resolved here;
    the board's `directory` used only when built for the main tree. Members carry `row` and `state` from `views` (the
    board's chats[]), else from chat views read here; unreadable -> every member closed. `joins`: filled with each
    joined chat's row -> member id (chats[] `member`). `main`: the main tree where it is known: no git is started for it."""
    try:
        known = caller if main is not None else None  # else the main tree's own caller is looked for
        main = main or _main_by_files(caller.root) or sessions_role.main_tree(caller.root)
        if main is None:
            return {}
        usable = directory if directory is not None and directory.root == main else None
        records = list(caller.records) if caller.records_read else None
        if views is None:  # a role refresh: the main tree's chats, whichever worktree asks
            usable = usable or _main_directory(root, env, now, state_of, main, known)
        if views is not None:
            chats = list(views)
        else:  # without a directory the views would ask who calls: a caller handed in is there because nobody may
            chats = [] if known is not None and usable is None else _views(root, env, now, state_of, usable)
        with _reading(main, foreign=main != caller.root) as conn:
            if conn is None:
                return {}
            lines = role_lines(root, env, now, conn, records, state_of, usable, main, chats, joins, known)
        return {'roles': [_within_cap(entry) for entry in lines[:ROLES_MAX]], 'rolesVersion': ROLE_LINES_VERSION,
                **_no_machine_id(root, lines)}
    except Exception:
        return {}


def _no_machine_id(root: Path, lines: Sequence[dict]) -> dict:
    """The page's mark where a coordinator outside Claude has nothing that goes on by itself: this machine has no id."""
    holder = next((line.get('holder') for line in lines if line.get('role') == 'coordinator'), None)
    if not holder or holder.get('harness') in (None, 'claude'):
        return {}
    stamp = this_machine_stamp(root, {})[0]
    return {} if is_this_machine(stamp, stamp) else {'noMachineId': True}


def _views(root: Path, env: Mapping[str, str], now: datetime, state_of: Callable[[int, int | None], State],
           directory: Directory | None) -> list[ChatView]:
    """The chats a role refresh outside `board --json` reads (sessions_publish); none when they cannot be read."""
    try:
        return chat_views(root, env, now, state_of, directory)
    except Exception:
        return []
