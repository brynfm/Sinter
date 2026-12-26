"""role: show, join, leave, check, hook (j508 spec D3, D7, D8); the power rule `role_check` and `power_refusal`, the
entry check grant, queue, day, land and publish call. claim, takeover and release live in sessions_role_seat. Part of
sessions.py, one module per area."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import harness_table
from outside_hook_core import ROLE_PATTERN  # one source for a role's shape
import role_fence
import role_identity as identity
import role_note_text as note_text
import sessions_directory  # its walk read at call time (the test seam)
import sessions_msg_store as msg_store
import sessions_role_store as roles
from role_fence import POWER_REFUSED, ROLE_POWERS  # one source: the push fence's stdlib module
from role_identity import Caller
from sessions_agreement import _script_path
from sessions_base import DATABASE, process_state, Refusal, State, config_root
from sessions_codex_gate import codex_caller
from sessions_directory import Caller as DirectoryCaller, find_caller, unnamed_caller
from sessions_files import _reading, _writing, refuse_gone
import sessions_store as store
from sessions_store import Connection, classified

if TYPE_CHECKING:
    from sessions_msg_members import ChatHash

AGENTS_LINE = ('Before acting for a project role run `python "$HOME/.claude/skills/sessions/sessions.py" role show '
               '<role>` (`$CLAUDE_CONFIG_DIR/skills/...` when set). Act for it only while it names you as holder. '
               'Otherwise read and discuss only. A worker sent for one job holds no role.')
OWNER_ONLY = 'Only the user runs this, never in a Herdr window; it asks them to type a code. Tell the user.'
S1_LIMIT = 'grant, queue, day, Pi/AG board work and the external inbox need a Claude holder in S1-min'
WORKER_REFUSED = 'workers carry no role; report to the holder'
LATER_JOIN = 'membership for this harness is a later job'  # harnesses.json membership `later` (Antigravity)
EXTENSION_JOIN_ONLY = ('a Pi chat joins a role only through `pi session join --role <role>` (the person types '
                       '/sinter-join <role> in Pi)')  # membership `extension-join`: never `role join`
NOT_SESSION = 'Only a Claude session registered in this project joins itself; the user joins a Codex chat.'
NOT_MEMBER = 'not a member of {role}'
HOLDER_LEAVES = 'you hold {role}: release it first (role release {role})'
ALREADY_LEFT = 'already left {role} at {at}: nothing changed'
NO_PROJECT = ('cannot tell which project this is (git did not answer here): refused, nothing changed; check that git '
              'runs in this folder, then run it again')
NO_STORE = ('this project has no sessions database yet: refused, nothing written, and no other check ran, so this '
            'may hide the verb\'s own refusal (a Claude session registered here makes the database)')
HOOK_MEMBERS = 'only a Claude member of a role installs the push fence (role join <role> first)'
HOOK_ALREADY = 'push fence already installed'
UNKNOWN_POWER = 'unknown power {power}: one of {powers}'
NO_HOOK = 'push fence not installed: run `role hook`'
CODEX_HOLDER = ('holder pushes main with push-main alone; the user pushes protected files, or a Claude chat once it has '
                'the seat (`role release coordinator --to claude`, run by the holder)')
PYTHON_NAME = 'python' if sys.platform == 'win32' else 'python3'  # the role lines' command (spec D3)
SEAT_CHANGES = ('claim', 'release', 'takeover')
UNKNOWN_HARNESS = 'Unknown harness {name}: known are {names}.'
TABLE_UNREADABLE = ('The harness table {path} cannot be read ({reason}): refused, nothing changed; '
                    'reinstall Sinter to restore it.')  # join, claim and takeover
BAD_ROLE = 'role names are 1 to 32 of a-z, 0-9 and -: {name}'
NEW_ROLE = 'new role {name}'
NO_SUCH_ROLE = 'no role {name} here yet: check the spelling, or pass --new to start it'
NO_CHAT = 'no admitted Codex chat member {chat} here: `msg members` lists them'
CHAT_NEEDS_CODEX = '--chat names a Codex chat member: pass it with --harness codex'
CHAT_UNKNOWN = 'chat unknown'  # a Codex member joined before schema 25 (or without --chat)
CHAT_RELINK = ('the owner rejoins the chat with --chat <its msg member id>, then drops this row: '
               '`role leave {role} --member {member}`')
REGISTER_NO_SUCH_ROLE = ('no role {name} here yet: check the spelling, or run `sessions.py role join {name} --new` to '
                         'start it')  # register has no --new (review T2R3)
REGISTER_POWER = ('register --join takes no power role ({role}): run `sessions.py role join {role}`, or register '
                  '--coordinator')  # review T2R4
NOT_MEMBER_ID = 'no live member {member} in {role}'
HOLDER_DROPPED = '{member} holds {role}: the seat moves first (role release, or role claim --takeover)'
ADOPT_NONE = 'no registered session name gives a role'
GIVEN_SHOWS_ONLY = "Sinter's tool for Codex shows roles; it changes none"


def add_role_parser(commands: argparse._SubParsersAction) -> None:
    role = commands.add_parser('role', help='project roles: holder, members, powers (j508)')
    verbs = role.add_subparsers(dest='role_verb', required=True)
    show = verbs.add_parser('show')
    show.add_argument('role', nargs='?')
    show.add_argument('--json', action='store_true')
    show.add_argument('--agents-line', action='store_true')
    join = verbs.add_parser('join')
    join.add_argument('role')  # any ROLE_PATTERN name: checked by role_name_refusal
    join.add_argument('--new', action='store_true')
    join.add_argument('--harness', choices=('codex',))
    join.add_argument('--label')
    join.add_argument('--chat', help='a Codex join: the chat\'s `msg members` id (codex-...)')
    verbs.add_parser('adopt-names', help='propose a role join line per registered session, from its name\'s last '
                                         'word; writes nothing')
    claim = verbs.add_parser('claim')
    claim.add_argument('role')
    claim.add_argument('--because')
    claim.add_argument('--takeover', action='store_true')
    claim.add_argument('--to', metavar='CHAT', help='with --takeover, who gets the role: a member; for coordinator also a Codex '
                                                      'chat of this project, new-codex or new-claude')
    claim.add_argument('--pressed', metavar='KEY', help="Sinter's VS Code extension alone: the user pressed to move the seat")
    claim.add_argument('--dry-run', action='store_true', help='what would move; writes nothing')
    claim.add_argument('--mine', metavar='j1,j2', help='a first claim: your open jobs that stay your own; from a chat '
                                                      'holding two roles: the jobs that stay for the other (or none)')
    release = verbs.add_parser('release', help='hand a role on, with its open work',
                               epilog="The role's open jobs, notes and waits go along; the new chat takes it with "
                                      '`role claim <role>`. Role coordinator: --to codex or claude offers the seat to that '
                                      "tool's chat that held it last; with none there, or with new-codex or new-claude, VS "
                                      'Code asks the user to start a new chat for it. The holder keeps the seat until that '
                                      'chat has taken it.')
    release.add_argument('role')
    release.add_argument('--to', metavar='CHAT', help='who gets the role: a member, by its id or name; for coordinator any '
                                                      'Claude or Codex chat, or codex, claude, new-codex, new-claude')
    texts = release.add_mutually_exclusive_group()
    texts.add_argument('--text-file')
    texts.add_argument('--text')
    release.add_argument('--dry-run', action='store_true', help='what would move; writes nothing')
    release.add_argument('--confirm', metavar='LIST', help="a role's first move: the list id the first run printed")
    release.add_argument('--unfinished', action='store_true', help='hand over with work unfinished, named in the note')
    release.add_argument('--mine', metavar='j1,j2', help='open jobs that stay with this chat, or none')
    job = verbs.add_parser('work', help='a Codex chat: its own open jobs and those of the role it holds, one job whole, or one change')
    job.add_argument('job', nargs='?', metavar='jN')
    change = job.add_mutually_exclusive_group()
    change.add_argument('--new', metavar='TITLE', help='a new job, of the role it holds, else its own')
    change.add_argument('--stage', choices=store.STAGES[:-1])
    for flag in ('--current', '--done'):
        change.add_argument(flag, action='store_true')
    job.add_argument('--note', help='one line into the history, with a change')
    switch = verbs.add_parser('fence', help='owner only, at the console: switch a role\'s fence off or on (j728 W2)')
    switch.add_argument('role')
    switch.add_argument('state', choices=('off', 'on'))
    leave = verbs.add_parser('leave')
    leave.add_argument('role')
    leave.add_argument('--member', help='owner only: drop that member (an unlinked Codex row), never the holder')
    check = verbs.add_parser('check')
    check.add_argument('power')
    check.add_argument('--project')
    verbs.add_parser('hook')
    backup = verbs.add_parser('backup', help='the backup coordinator the user picked, and whether it can come')
    backup.add_argument('--pick', metavar='CHAT', help="Sinter's VS Code extension alone, with --pressed: the user picked it, or none")
    backup.add_argument('--pressed', metavar='KEY', help="the list's key, with --pick")
    backup.add_argument('--look', nargs='?', const='', choices=('', 'mod', 'go', 'message', 'window'), metavar='WHO',
                        help="Sinter's own look: whether the backup takes the seat now; says nothing")
    backup.add_argument('--json', action='store_true', help='with --look: in how many seconds to look again, or null')
    move = verbs.add_parser('seat-move', help="the coordinator mod's look: whether the seat is offered to this chat")
    move.add_argument('--json', action='store_true', required=True)


def role_of(power: str) -> str:
    """The role holding `power` (role_fence's table); an unknown power -> Refusal naming the known ones."""
    try:
        return role_fence.role_of(power)
    except KeyError:
        raise Refusal(UNKNOWN_POWER.format(power=power, powers=', '.join(sorted(
            {known for held in ROLE_POWERS.values() for known in held})))) from None


def role_check(power: str, caller: Caller, conn: Connection,
               owner: Callable[[], bool], push: role_fence.Push | None = None,
               basis: list[str] | None = None, seat_proof: str | None = None) -> str | None:
    """Spec D7: None = allowed, else the refusal line. One rule for every power: role_fence.fence_rule (the push
    fence's own), its sqlite errors as the store's. Owner proof asked last (it waits on the console). `push`, `basis`,
    `seat_proof`: fence_rule's."""
    role_of(power)  # an unknown power refused before any read
    with classified(conn.path):
        return role_fence.fence_rule(power, caller, conn, owner, push, basis, seat_proof)


def _member_of(conn: sqlite3.Connection, role: str, caller: Caller, joined: bool = False) -> str | None:
    """The caller's member id in `role`, left rows too unless `joined`."""
    rows = [str(row) for row in caller.session_rows] if caller.how in ('env', 'bridge') else []
    return next((row for row in rows if (found := roles.member(conn, role, row)) is not None  # type: ignore[arg-type]
                 and not (joined and found.left_at)), None)


def main_tree(folder: Path) -> Path | None:
    """The project holding the role db for `folder` (spec D7): the main tree through git's common dir, so a worktree
    reads and writes its main tree's db; `folder` itself outside git; None when git cannot say (callers refuse)."""
    try:
        db = identity.project_db(folder)
    except Exception:  # git failed or timed out: never read as 'no db, not adopted'
        return None
    if db is None:
        return folder
    return identity.project_main(db) if isinstance(db, Path) else None


def linked_worktree(folder: Path) -> bool:
    """`folder` is a linked worktree (or a separate git dir): `.git` a file naming the git dir elsewhere."""
    return (folder / '.git').is_file()


def power_refusal(project: Path, power: str, env: Mapping[str, str], entry: bool = False,
                  push: role_fence.Push | None = None,
                  basis: list[str] | None = None) -> str | None:
    """`role_check` for this process's caller in `project`'s main tree; when bound logs 'power allowed' / 'power
    refused' and refreshes a Claude member's process (spec D1). git cannot name the main tree -> refused; an `entry`
    fence (grant, queue, day) reads `project`'s own db instead: no binding there -> no-op (T4-I1). Never in a linked
    worktree (R1-M1): its own db never holds the main tree's binding, so git silent there, or saying 'no repo', is
    refused. `push`: what is pushed, for a push grant; `basis`: gets the allowed basis (none appended: no seat, no
    check), logged with the role log's detail."""
    role = role_of(power)
    said = basis if basis is not None else []
    main = main_tree(project)
    if main is None and not entry or main in (None, project) and linked_worktree(project):
        return NO_PROJECT
    project = main if main is not None else project
    if not (project / DATABASE).is_file():
        return None
    project = _scope_spelling(project)
    with _reading(project) as conn:  # no binding: no walk read, nothing logged (a project not adopted)
        if conn is None or roles.binding(conn, role) is None:  # type: ignore[arg-type]
            return None
    walk = identity.read_walk()
    asked: list[bool] = []

    def deferred() -> bool:  # owner proof waits on the console: asked after the read, never inside it
        asked.append(True)
        return False
    with _reading(project) as conn:
        if conn is None:
            return None
        caller = identity.resolve(env, project, walk, conn)  # type: ignore[arg-type]
        proof = None
        if entry and codex_caller(env, lambda: sessions_directory._markers_above()):
            from sessions_coordinator_gate import seat_proof  # call time: it calls this module
            proof = seat_proof(env, project, conn, walk)
        refusal = role_check(power, caller, conn, deferred, push, said, proof)  # type: ignore[arg-type]
        seat = roles.binding(conn, role)
    if seat is None:
        return None
    if refusal is not None and asked and not entry and identity.owner_at_console(env, walk, identity.open_console(),
                                                                                 f'use {power}'):  # T4-I2: never at entry
        refusal = None
        said.append(role_fence.OWNER_BASIS)
    process = _own_process(config_root(env), env)
    with _writing(project) as conn:
        _refresh(conn, process, caller)
        roles.log(conn, _stamp(), role, seat.revision, _member_of(conn, role, caller), 'power allowed' if refusal is None
                  else 'power refused', {'power': power, 'how': caller.how, 'harness': caller.harness,
                                         'basis': said[-1] if said and refusal is None else None})
    return refusal


def _scope_spelling(main: Path) -> Path:
    """`main` as the running command's write scope spells it when both name one database (junction, short name):
    reads and writes share the scope's connection, never a second write waiting on its lock (run_queue's fence)."""
    import sessions_files
    folder = sessions_files.scope_folder()
    try:
        return folder if folder is not None and os.path.samefile(folder / DATABASE, main / DATABASE) else main
    except OSError:
        return main


def fence(root: Path, power: str, env: Mapping[str, str]) -> None:
    """Spec D7 (P-I5): the role check at grant, coordinator queue and day entry, before the command's own write scope
    (the mirror check stays; this adds the walk-based identity). `root`: the config root; refused -> Refusal."""
    refusal = power_refusal(find_caller(root, env, need_records=False).root, power, env, entry=True)
    if refusal is not None:
        raise Refusal(refusal)


def fence_installed(project: Path) -> bool:
    import sessions_claude_md as claude_md  # at call time: every start loads this module
    return claude_md.hook_state(project) == 'ours'


def _stamp(now: datetime | None = None) -> str:
    return (now or datetime.now().astimezone()).strftime('%Y-%m-%dT%H:%M:%S%z')


def _own_process(root: Path, env: Mapping[str, str]) -> tuple[int | None, str | None]:
    own = find_caller(root, env, need_records=False).own
    if own is None:
        return None, None
    return own.pid, str(own.proc_start) if own.proc_start is not None else None


def _refresh(conn: sqlite3.Connection, process: tuple[int | None, str | None], caller: Caller) -> None:
    pid, start = process
    if pid is not None and start is not None and caller.how in ('env', 'bridge'):
        for row in caller.session_rows:
            roles.refresh_process(conn, str(row), pid, start)  # type: ignore[arg-type]


def _mirror_holder(conn: sqlite3.Connection, caller: Caller, stamp: str) -> None:
    """The coordinator mirror rewritten when the caller holds that seat: its refreshed process lives there too
    (spec D1, D6; F-M4)."""
    seat = roles.binding(conn, roles.COORDINATOR)  # type: ignore[arg-type]
    if seat is not None and seat.holder is not None and seat.holder == _member_of(conn, roles.COORDINATOR, caller,
                                                                                joined=True):
        store.write_coordinator(conn, dict(store.read_coordinator(conn) or {}), stamp)  # type: ignore[arg-type]


def _show(root: Path, project: Path, role: str | None, as_json: bool, env: Mapping[str, str], now: datetime,
          records: list | None, state_of: Callable[[int, int | None], State] = process_state,
          folder: Path | None = None, given: ChatHash | None = None, caller: DirectoryCaller | None = None) -> int:
    """Seat views; with the role lines (spec D2/D3) merged in when they can be read. A store error building the lines
    -> the seat views alone, exit 0. A chat of another tool reads them checked (sessions_role_outside). Writes no role data.
    `given`: the outside view for that chat; `caller` then goes to the role lines, which would ask who calls."""
    import sessions_role_lines as role_lines  # it imports this module
    import sessions_role_outside as outside_view
    import sessions_role_shelf as shelf
    from sessions_plan_run import last_failure
    from sessions_seat_move_lines import seat_lines
    with _reading(project) as conn:
        names = [role] if role else sorted({*ROLE_POWERS, *(r for (r,) in conn.execute(
            'SELECT role FROM role_bindings UNION SELECT role FROM role_members'))}) if conn else [role or 'coordinator']
        shown = [_seat_view(conn, name) for name in names]
        for view in shown if conn else ():
            if (moves := shelf.seat_work(conn, view['role'])) is not None:  # type: ignore[arg-type]
                view['work'] = moves
        try:
            entries = {entry['role']: entry for entry in role_lines.role_lines(
                root, env, now, conn, records, state_of, project=project, caller=caller)} if conn else {}
        except Exception:  # spec D1: role show never fails because of a line
            entries = {}
        outside, left_out = given is not None or outside_view.is_outside(env), 0
        if outside:
            own = outside_view.own_roles(env, project, conn, given) if conn else frozenset()  # type: ignore[arg-type]
            lists = {project, folder or project}
            shown, entries, left_out = outside_view.checked(lists, shown, entries, own)
        for view in shown if conn else ():
            if view['role'] == roles.COORDINATOR and (failed := last_failure(conn, now)) is not None:  # type: ignore[arg-type]
                view['failed'] = failed
        offered = seat_lines(conn, project, now) if conn and role == roles.COORDINATOR else []
        if outside:
            offered = [line if outside_view.is_shown(lists, line) else outside_view.HELD_BACK for line in offered]
    hook = fence_installed(project)
    if as_json:
        views = [{**entries[view['role']], **{key: view[key] for key in ('note', 'work', 'noteNotShown', 'failed') if key in view}}
                 if view['role'] in entries else view for view in shown]
        print(json.dumps({'roles': views, 'fenceInstalled': hook, 'linesVersion': role_lines.ROLE_LINES_VERSION,
                          **({'notShown': left_out} if left_out else {})},
                         ensure_ascii=False))
        return 0
    clean = note_text.one_line  # stored text is same-user writable: each field one clean line (F-M3)
    script = Path(_script_path(root))
    script_shown = not outside or outside_view.is_shown(lists, str(script))
    for view in shown:
        holder = view['holder']
        entry, moves = entries.get(view['role']), view.get('work')
        if moves:
            print('\n'.join(shelf.seat_lines(view)))
        else:
            print(f"{clean(view['role'])}: " + (f"held by {clean(holder['member'])} ({clean(holder['harness'])}) since "
                                               f"{clean(view['since'])}, revision {view['revision']}" if holder else
                                               f"{'reserved' if view['reservedFor'] else 'vacant'}, revision "
                                               f"{view['revision']}"))
        if entry:
            print(f"  state: {entry['state']}")
        if 'failed' in view:
            print('  its {step} step failed at {at}: {reason}'.format(**{key: clean(text) for key, text in view['failed'].items()}))
        if view['fenceOff']:  # j728 W2: from the setting itself (a raw write logs no row)
            print('  fence: off')
        if view['reservedFor'] and not moves:
            print(f"  reserved for {clean(view['reservedFor'])}")
        lined = {member['member']: member for member in entry['members']} if entry else {}
        for member in view['members']:
            found = lined.get(member['member'])
            print(_member_line(view, member, found))
            if role and entry and found:  # lines only when one role is named: the bare `role show` every agent runs stays short
                for line in (role_lines.text_lines(entry, found, script, PYTHON_NAME) if script_shown else ()):
                    print(f'    {line}')
                if moves and holder and member['member'] in moves['standby']:
                    print(f"    # its holder hands it over: sessions.py role release {role} --to {member['member']}")
        for line in offered:
            print(f'  {line}')
        if holder and holder['harness'] == 'codex' and view['role'] in ROLE_POWERS:
            print(f'  {CODEX_HOLDER}')
        if not outside and (not holder or holder['harness'] != 'claude') and view['role'] in ROLE_POWERS:
            print(f'  {S1_LIMIT}')
        note = view['note']
        for line in note_text.framed_note(
                note_text.named_with_tool((moves['names'] if moves else {}).get(note['writtenBy'], note['writtenBy']), next(
                    (each['harness'] for each in view['members'] if each['member'] == note['writtenBy']), None)),
                note['facts'], note['text'], view['role'] if moves else None) if note else []:
            print('\n'.join(f'  {part}' for part in line.splitlines()))
        if view.get('noteNotShown'):
            print(f'  {outside_view.NOTE_NOT_YOURS}')
    if left_out:
        print(outside_view.ROLES_LEFT_OUT.format(count=left_out))
    if hook or not outside:  # an outside chat cannot run `role hook`
        print('push fence installed' if hook else NO_HOOK)
    return 0


def _member_line(view: Mapping, member: Mapping, found: Mapping | None) -> str:
    clean, moves = note_text.one_line, view.get('work')
    said = f"  member {clean(member['member'])} ({clean(member['harness'])}) {clean(member['label'])}"
    if moves:
        if moves['names'][member['member']] != member['member']:
            said = f"  member {moves['names'][member['member']]} ({clean(member['harness'])}, {clean(member['member'])})"
        said += ', standby' if member['member'] in moves['standby'] else ''
    if member['harness'] == 'codex' and not member['chatMember'] and not member['leftAt']:
        said += f', {CHAT_UNKNOWN}: ' + CHAT_RELINK.format(role=clean(view['role']), member=clean(member['member']))
    said += f', {msg_store.CHAT_GONE}' if member['chatGone'] and not member['leftAt'] else ''
    return said + (f", left {clean(member['leftAt'])}" if member['leftAt'] else '') + (
        f" -- {found['chat']['mode']}" if found else '')


def _seat_view(conn: sqlite3.Connection | None, role: str) -> dict:
    seat = roles.binding(conn, role) if conn else None  # type: ignore[arg-type]
    members = roles.members(conn, role) if conn else []  # type: ignore[arg-type]
    by_id = {member.member_id: member for member in members}
    holder = by_id.get(seat.holder) if seat and seat.holder else None
    note = roles.latest_note(conn, role) if conn else None  # type: ignore[arg-type]
    return {'role': role, 'revision': seat.revision if seat else 0, 'since': seat.since if seat else None,
            'reservedFor': seat.reserved_for if seat else None,
            'fenceOff': role in role_fence.fence_off(conn) if conn else False,  # type: ignore[arg-type]
            'holder': {'member': holder.member_id, 'harness': holder.harness, 'label': holder.label} if holder else None,
            'members': [{'member': m.member_id, 'harness': m.harness, 'label': m.label, 'joinedAt': m.joined_at,
                         'leftAt': m.left_at, 'chatMember': m.chat_member,
                         'chatGone': role not in ROLE_POWERS and msg_store.chat_gone(conn, m.chat_member)}  # type: ignore[arg-type]
                        for m in members],
            'note': {'revision': note.revision, 'writtenBy': note.written_by, 'at': note.at, 'facts': note.facts,
                     'text': note.text} if note else None}


class TableRefusal(Refusal):
    """The harness table refused a name or could not be read: claim and release log it after their rollback."""


def _known_harnesses() -> tuple[str, ...]:
    """harnesses.json names; table unreadable -> Refusal with its reason (no fallback list). Read here and in
    sessions_role_seat only, never on the fence or identity path."""
    try:
        return harness_table.names()
    except harness_table.HarnessTableError as damaged:
        raise TableRefusal(TABLE_UNREADABLE.format(path=harness_table.TABLE_FILE, reason=damaged.reason)) from None


def _checked_harness(name: str) -> None:
    """Spec D3, D5: a member written or a takeover target must have a table name (no CHECK in the db)."""
    known = _known_harnesses()
    if name not in known:
        raise TableRefusal(UNKNOWN_HARNESS.format(name=name, names=', '.join(known)))


def role_name_refusal(name: str) -> str | None:
    """Any ROLE_PATTERN name is a role; join, claim and takeover ask before any write or owner prompt."""
    return None if ROLE_PATTERN.fullmatch(name) else BAD_ROLE.format(name=note_text.one_line(name))  # no forged line


def _join_refusal(caller: Caller, harness: str | None) -> str | None:
    if identity.nested_claude(caller):
        return role_fence.NESTED_REFUSED
    if caller.how == 'worker':
        return WORKER_REFUSED
    membership = msg_store.membership(caller.harness)  # the table's word, never a harness name (j676)
    if membership == msg_store.EXTENSION_JOIN:
        return EXTENSION_JOIN_ONLY
    if membership == msg_store.LATER:
        return LATER_JOIN
    if harness != 'codex' and (caller.how not in ('env', 'bridge') or not caller.session_rows):
        return NOT_SESSION
    return None


def _join(root: Path, project: Path, env: Mapping[str, str], now: datetime, role_name: str, *, new: bool = False,
          codex: bool = False, label: str | None = None, chat: str | None = None, unseen: str = NO_SUCH_ROLE) -> int:
    """`role join`: a Claude session joins itself; `codex`: the owner joins a Codex chat (`chat`: its msg member, linked
    to the row a building role's work moves to).
    `unseen`: the refusal for a role with no seat and no member, without `new`."""
    import sessions_role_codex  # call time: only a join needs the work's modules here
    bad = role_name_refusal(role_name)
    if bad is not None:
        return _say(bad)
    if codex and not label:
        raise Refusal('role join --harness codex needs --label "<chat>"')
    if chat and not codex:
        raise Refusal(CHAT_NEEDS_CODEX)
    harness = 'codex' if codex else 'claude'  # the name both add_member calls write
    stamp = _stamp(now)
    _checked_harness(harness)  # before any write or owner prompt
    walk = identity.read_walk()
    process = _own_process(root, env) if not codex else (None, None)
    with _writing(project) as conn:
        caller = identity.resolve(env, project, walk, conn)  # type: ignore[arg-type]
        refusal = _join_refusal(caller, 'codex' if codex else None)
        if refusal is not None:
            _log(conn, stamp, role_name, None, 'join refused', {'refusal': refusal, 'how': caller.how,
                                                                'harness': caller.harness})
            return _say(refusal)
        unseen_role = (role_name not in ROLE_POWERS and roles.binding(conn, role_name) is None  # type: ignore[arg-type]
                       and not roles.members(conn, role_name))  # type: ignore[arg-type]  # no seat, no member: typo guard
        refusal = unseen.format(name=role_name) if unseen_role and not new else _chat_refusal(conn, chat, role_name)
        if refusal is not None:
            _log(conn, stamp, role_name, None, 'join refused', {'refusal': refusal, 'how': caller.how,
                                                                'harness': caller.harness})
            return _say(refusal)
        linking = msg_store.chat_member(conn, chat) if chat else None  # type: ignore[arg-type]
        named = msg_store.chat_named(linking) if linking is not None else ''
        if not codex:
            row = caller.session_rows[-1]
            name = conn.execute('SELECT name FROM sessions WHERE id = ?', (row,)).fetchone()
            roles.add_member(conn, roles.Member(role_name, str(row), row, harness, *process,
                                                str(name[0]) if name and name[0] else str(row), stamp, 'session', None))
            _refresh(conn, process, caller)
            _log(conn, stamp, role_name, str(row), 'join', {'harness': harness, 'how': caller.how})
    if not codex:
        if unseen_role:
            print(NEW_ROLE.format(name=role_name))
        print(f'joined {role_name} as member {row}')
        return 0
    joining = f'the Codex chat {named}' if named else 'a Codex chat'
    proven = identity.owner_at_console(env, walk, identity.open_console(), f'join {joining} to {role_name}')
    with _writing(project) as conn:
        refusal = _chat_refusal(conn, chat, role_name)  # again in the write: the chat row may have gone meanwhile
        if refusal is not None:
            return _say(refusal)
        linked = next((member.member_id for member in roles.members(conn, role_name)  # type: ignore[arg-type]
                       if chat and member.chat_member == chat), None)  # a rejoin keeps its member id
        member_id = linked or msg_store.mint_codex_id(conn)  # S2 D1: free in chat_members and role_members alike
        if proven:
            roles.add_member(conn, roles.Member(role_name, member_id, None, harness, None, None, str(label), stamp,
                                                'owner', None, chat or None))
            if chat and role_name not in ROLE_POWERS:
                sessions_role_codex.link(conn, role_name, member_id, chat, stamp)  # type: ignore[arg-type]
        _log(conn, stamp, role_name, member_id if proven else None, 'join' if proven else 'join refused',
             {'harness': harness} if proven else {'refusal': 'owner proof', 'harness': harness})
    if not proven:
        return _say(OWNER_ONLY)
    if unseen_role:
        print(NEW_ROLE.format(name=role_name))
    from sessions_merge_names import say_merged_away  # call time, as above
    say_merged_away(project, label, now)  # whole: the reader is the user, proven in their own terminal
    print(member_id)  # last: read from there
    return 0


def _chat_refusal(conn: sqlite3.Connection, chat: str | None, role: str) -> str | None:
    """j614 S6 P8: `--chat` must name an admitted (state member) Codex chat_members row, never a pending, left or
    revoked one (review T2R5), whose member may be linked; None when no --chat or it does."""
    import sessions_role_codex  # call time, as _join
    if not chat:
        return None
    found = msg_store.chat_member(conn, chat)  # type: ignore[arg-type]
    admitted = found is not None and found.harness == 'codex' and found.state == 'member'
    if not admitted:
        return NO_CHAT.format(chat=note_text.one_line(chat))
    return sessions_role_codex.link_refusal(conn, role, chat)  # type: ignore[arg-type]


def join_self(root: Path, env: Mapping[str, str], now: datetime, role_name: str) -> int:
    """`register --join ROLE` (j614 S6 P2): the caller's own `role join ROLE`, lines as the verb prints them. Never a
    ROLE_POWERS role; an unseen role names `role join --new`. Every refusal one line."""
    if role_name in ROLE_POWERS:
        return _say(REGISTER_POWER.format(role=role_name))
    try:
        project = main_tree(find_caller(root, env, need_records=False).root)
        if project is None:
            return _say(NO_PROJECT)
        if not (project / DATABASE).is_file():
            refuse_gone(project / DATABASE)
            return _say(NO_STORE)
        return _changing(root, project, env, now, lambda: _join(root, project, env, now, role_name,
                                                                 unseen=REGISTER_NO_SUCH_ROLE))
    except (Refusal, store.StoreError) as refused:
        return _say(note_text.one_line(str(refused)))


def _member_drop_refusal(conn: sqlite3.Connection, role: str, member_id: str) -> str | None:
    found = roles.member(conn, role, member_id)  # type: ignore[arg-type]
    if found is None or found.left_at:
        return NOT_MEMBER_ID.format(member=note_text.one_line(member_id), role=role)
    seat = roles.binding(conn, role)  # type: ignore[arg-type]
    return HOLDER_DROPPED.format(member=member_id, role=role) if seat is not None and seat.holder == member_id else None


def _drop_member(project: Path, role: str, member_id: str, env: Mapping[str, str], stamp: str) -> int:
    """`role leave ROLE --member ID` (review T2R2): the owner drops another member (an unlinked Codex row); owner proof
    as owner-join; never the holder. Checked before the prompt and again in the write."""
    walk = identity.read_walk()
    with _writing(project) as conn:
        refusal = _member_drop_refusal(conn, role, member_id)
        if refusal is not None:
            _log(conn, stamp, role, None, 'leave refused', {'refusal': refusal, 'member': member_id})
            return _say(refusal)
    proven = identity.owner_at_console(env, walk, identity.open_console(), f'drop member {member_id} from {role}')
    with _writing(project) as conn:
        refusal = _member_drop_refusal(conn, role, member_id) if proven else OWNER_ONLY
        if refusal is not None:
            _log(conn, stamp, role, None, 'leave refused', {'refusal': refusal, 'member': member_id})
            return _say(refusal)
        roles.set_left(conn, role, member_id, stamp)  # type: ignore[arg-type]
        _log(conn, stamp, role, member_id, 'leave', {'by': 'owner'})
    print(f'dropped {member_id} from {role}')
    return 0


def _adopt_names(project: Path) -> int:
    """j614 S6 P2: one proposed join line per registered Claude session (a note, no Pi or AG row id), its role its
    name's last word. Never a ROLE_POWERS name, a name role_name_refusal refuses, a one-word name, nor a role the
    session is a live member of already. An unseen role: the line carries --new (join's typo guard). Read only."""
    from sessions_outside_rows import is_outside  # a Pi or AG row: never a Claude session
    lines: list[str] = []
    with _reading(project) as conn:
        found = conn.execute("SELECT id, conversation_id, name FROM sessions WHERE has_file = 1 AND name IS NOT NULL "
                             "AND COALESCE(note, '') != '' ORDER BY name, id").fetchall() if conn else []
        known = {name for (name,) in conn.execute(
            'SELECT role FROM role_bindings UNION SELECT role FROM role_members')} if conn else set()
        for row, conversation, name in found:
            words = str(name).split()
            proposed = words[-1] if len(words) > 1 else ''
            if (is_outside(str(conversation)) or not proposed or proposed in ROLE_POWERS
                    or role_name_refusal(proposed) is not None
                    or (joined := roles.member(conn, proposed, str(row))) is not None  # type: ignore[arg-type]
                    and joined.left_at is None):
                continue
            line = f'{note_text.one_line(" ".join(words))}: sessions.py role join {proposed}'  # role_name_refusal passed
            lines.append(line if proposed in known else line + ' --new')
    print('\n'.join(lines) if lines else ADOPT_NONE)
    return 0


def _leave(root: Path, project: Path, role: str, env: Mapping[str, str], stamp: str) -> int:
    walk = identity.read_walk()
    process = _own_process(root, env)
    with _writing(project) as conn:
        caller = identity.resolve(env, project, walk, conn)  # type: ignore[arg-type]
        member = _member_of(conn, role, caller, joined=True)
        if member is None:
            former = _member_of(conn, role, caller)
            if former is not None:  # left already: a no-op, left_at kept
                print(ALREADY_LEFT.format(role=role, at=roles.member(conn, role, former).left_at))  # type: ignore
                return 0
            _log(conn, stamp, role, None, 'leave refused', {'refusal': 'not a member', 'how': caller.how})
            return _say(role_fence.NESTED_REFUSED if identity.nested_claude(caller) else NOT_MEMBER.format(role=role))
        _refresh(conn, process, caller)
        seat = roles.binding(conn, role)  # type: ignore[arg-type]
        if seat is not None and seat.holder == member:
            _log(conn, stamp, role, member, 'leave refused', {'refusal': 'holder'})
            return _say(HOLDER_LEAVES.format(role=role))
        roles.set_left(conn, role, member, stamp)  # type: ignore[arg-type]
        _log(conn, stamp, role, member, 'leave', {})
    print(f'left {role}')
    return 0


def _log(conn: sqlite3.Connection, stamp: str, role: str, member: str | None, action: str, detail: dict) -> None:
    seat = roles.binding(conn, role)  # type: ignore[arg-type]
    roles.log(conn, stamp, role, seat.revision if seat else 0, member, action, detail)  # type: ignore[arg-type]


def _say(line: str) -> int:
    print(line)
    return 1


def _hook(root: Path, project: Path, env: Mapping[str, str], stamp: str) -> int:
    """Spec D3: any Claude member (a joined row in any role); logged under push's role (the hook fences push). Our
    shim already run (as the hook or chained) -> already installed; an existing file is never rewritten here."""
    import sessions_claude_md as claude_md
    role = role_of('push')
    walk = identity.read_walk()
    process = _own_process(root, env)
    with _writing(project) as conn:
        caller = identity.resolve(env, project, walk, conn)  # type: ignore[arg-type]
        names = [name for (name,) in conn.execute('SELECT DISTINCT role FROM role_members ORDER BY role')]
        member = next((found for name in names if (found := _member_of(conn, name, caller, joined=True))), None)
        if member is None:
            _log(conn, stamp, role, None, 'hook refused', {'refusal': 'not a member', 'how': caller.how})
            return _say(role_fence.NESTED_REFUSED if identity.nested_claude(caller) else HOOK_MEMBERS)
        _refresh(conn, process, caller)  # spec D1: every role command (F-M4)
        _mirror_holder(conn, caller, stamp)
    before = claude_md.hook_state(project)
    said = claude_md.install_hook(project)
    with _writing(project) as conn:
        _log(conn, stamp, role, member, 'hook', {'said': said, 'before': before})
    if said == 'installed' or before == 'ours':
        print(('push fence installed' if before != 'ours' else HOOK_ALREADY) + (
            '' if said == 'installed' else f': {claude_md.hook_file(project).as_posix()} runs it; kept as it is'))
        return 0
    print(f'{claude_md.hook_file(project).as_posix()} is not ours: kept. Put these lines in it right after its shebang '
          f'line, then run role hook again:\n{claude_md.chain_line(project)}')
    return 1


def run_role(root: Path, args: argparse.Namespace, env: Mapping[str, str], now: datetime, *,
             given: ChatHash | None = None) -> int:
    if given is not None:
        return _show_given(root, args, env, now, given)
    verb = args.role_verb
    if verb == 'show' and args.agents_line:
        print(AGENTS_LINE)
        return 0
    if verb == 'claim' and args.pressed is not None:  # the press is proven before anything is read
        from sessions_seat_press import run_press  # call time: it imports this module
        return run_press(root, args, env, now)
    if verb == 'backup':  # as above
        from sessions_seat_backup import run_backup
        return run_backup(root, args, env, now)
    caller = None if verb == 'check' and args.project else find_caller(root, env, need_records=False)
    folder = caller.root if caller is not None else Path(args.project)
    if verb == 'check':  # --project: the repo a caller acts on (publish); beats the record's and the process folder
        refusal = power_refusal(folder, args.power, env)
        return _say(refusal) if refusal else 0
    project = main_tree(folder)
    if project is None:
        return _say(NO_PROJECT)
    if verb == 'seat-move':
        from sessions_seat_move_lines import run_seat_move  # call time: it reads the seat's parts, above this module
        return run_seat_move(project, env, now)
    if verb not in ('show', 'adopt-names') and not (project / DATABASE).is_file():  # F-M7: a refused verb never makes a db
        refuse_gone(project / DATABASE)
        from sessions_role_codex import refused_without_store  # call time, as _join
        told = refused_without_store(root, project, env)
        return _say(NO_STORE) if told is None else told
    if verb == 'adopt-names':
        return _adopt_names(project)
    if verb == 'show':
        records = list(caller.records) if caller is not None and caller.records_read else None
        return _show(root, project, args.role, args.json, env, now, records, folder=folder)
    if verb == 'hook':
        return _hook(root, project, env, _stamp(now))
    if verb == 'work':
        from sessions_role_codex import told_unwritable  # both import this module's callers
        from sessions_role_job import run_work
        return told_unwritable(root, project, env, lambda: run_work(
            root, project, args, env, now, is_linked=linked_worktree(folder)))
    stamp = _stamp(now)
    if verb == 'join':
        return _changing(root, project, env, now, lambda: _join(
            root, project, env, now, args.role, new=args.new, codex=args.harness == 'codex', label=args.label,
            chat=args.chat))
    if verb == 'fence':
        import sessions_role_seat as seat  # it imports this module
        return seat.fence_switch(project, args, env, stamp)
    if verb in ('claim', 'release'):
        import sessions_role_seat as seat  # it imports this module
        from sessions_role_codex import told_unwritable
        verb_call = seat.release if verb == 'release' else seat.takeover if args.takeover else seat.claim
        return told_unwritable(root, project, env, lambda: _changing(
            root, project, env, now, lambda: verb_call(root, project, args, env, stamp)))
    if args.member:
        return _changing(root, project, env, now, lambda: _drop_member(project, args.role, args.member, env, stamp))
    return _changing(root, project, env, now, lambda: _leave(root, project, args.role, env, stamp))


def _show_given(root: Path, args: argparse.Namespace, env: Mapping[str, str], now: datetime, given: ChatHash) -> int:
    """`role show` for the chat Sinter's server for Codex names. Every other action is refused."""
    if args.role_verb != 'show':
        raise Refusal(GIVEN_SHOWS_ONLY)
    caller = unnamed_caller(root, given.project)
    records = list(caller.records) if caller.records_read else None
    return _show(root, given.project, args.role, args.json, env, now, records, folder=given.folder, given=given,
                 caller=caller)


def _changing(root: Path, project: Path, env: Mapping[str, str], now: datetime, change: Callable[[], int]) -> int:
    """A seat or member verb: when it changed a seat or member, the published board follows (j529 D4)."""
    before = _seat_facts(project, foreign=True)  # committed state, read apart from the command's write scope
    code = change()
    if code == 0 and _seat_facts(_scope_spelling(project)) != before:
        _register_patch(root, project, env, now)
    return code


def _seat_facts(project: Path, foreign: bool = False) -> tuple | None:
    """Each binding's revision, each member's harness, label and left stamp: what a role write changes (a process
    refresh is not one). After the verb: read in its own write transaction (its writes not yet committed)."""
    try:
        with _reading(project, foreign=foreign) as conn:
            if conn is None:
                return None
            return (tuple(conn.execute('SELECT role, revision FROM role_bindings ORDER BY role')),
                    tuple(conn.execute('SELECT role, member_id, harness, label, left_at FROM role_members '
                                       'ORDER BY role, member_id')))
    except Exception:  # unreadable: None, unequal to a readable state
        return None


def _register_patch(root: Path, project: Path, env: Mapping[str, str], now: datetime) -> None:
    """j529 D4: patch_roles after the command's commit and output (once_saved); its note, if any, printed then."""
    import sessions_files
    import sessions_publish  # it imports the board, which imports the role lines, which import this module

    def patch() -> None:
        note = sessions_publish.patch_roles(root, project, env, now, process_state)
        if note:
            print(note)
    sessions_files.once_saved(patch)
