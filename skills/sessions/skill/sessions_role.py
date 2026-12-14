"""role: show, join, leave, check, hook (j508 spec D3, D7, D8); the power rule `role_check` and `power_refusal`, the
entry check grant, queue, day, land and publish call. claim and release live in sessions_role_seat (Tasks 4, 7). Part
of sessions.py, one module per area."""
from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import sqlite3
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

import role_identity as identity
import sessions_claude_md as claude_md
import sessions_role_store as roles
from role_identity import Caller
from sessions_base import DATABASE, Refusal
from sessions_directory import find_caller
from sessions_files import _reading, _writing

ROLE_POWERS = {'coordinator': ('push', 'grant', 'queue', 'land', 'publish')}  # one place; docs name it
AGENTS_LINE = ('Before acting for a project role run `python \\"$HOME/.claude/skills/sessions/sessions.py\\" role show '
               '<role>` (`$CLAUDE_CONFIG_DIR/skills/...` when set). Act for it only while it names you as holder. '
               'Otherwise read and discuss only. A worker sent for one job holds no role.')
OWNER_ONLY = 'Only the user runs this; it asks them to type a code. Tell the user.'
POWER_REFUSED = ('{role} is held by {member} ({harness}) since {time}. You may read and discuss only (role show {role}). '
                 'Ask the user if you think you should hold it.')
S1_LIMIT = 'grant, queue, day, Pi/AG board work and the external inbox need a Claude holder in S1-min'
WORKER_REFUSED = 'workers carry no role; report to the holder'
PI_AG_JOIN = 'Pi/Antigravity membership is a later job'
NOT_SESSION = 'Only a Claude session registered in this project joins itself; the user joins a Codex chat.'
NOT_MEMBER = 'not a member of {role}'
HOLDER_LEAVES = 'you hold {role}: release it first (role release {role})'
NOT_BUILT = 'role {verb} is not built yet'
UNKNOWN_POWER = 'unknown power {power}: one of {powers}'
NO_HOOK = 'push fence not installed: run `role hook`'
CODEX_HOLDER = 'holder pushes with its token'
FENCE_ENV = 'SINTER_ROLE_FENCE'  # a Codex holder's token by env (spec D2); never printed
SEAT_CHANGES = ('claim', 'release', 'takeover')


def add_role_parser(commands: argparse._SubParsersAction) -> None:
    role = commands.add_parser('role', help='project roles: holder, members, powers (j508)')
    verbs = role.add_subparsers(dest='role_verb', required=True)
    show = verbs.add_parser('show')
    show.add_argument('role', nargs='?')
    show.add_argument('--json', action='store_true')
    show.add_argument('--agents-line', action='store_true')
    join = verbs.add_parser('join')
    join.add_argument('role')
    join.add_argument('--harness', choices=('codex',))
    join.add_argument('--label')
    claim = verbs.add_parser('claim')
    claim.add_argument('role')
    claim.add_argument('--because')
    claim.add_argument('--takeover', action='store_true')
    claim.add_argument('--to')
    release = verbs.add_parser('release')
    release.add_argument('role')
    release.add_argument('--to')
    texts = release.add_mutually_exclusive_group()
    texts.add_argument('--text-file')
    texts.add_argument('--text')
    release.add_argument('--fence')
    verbs.add_parser('leave').add_argument('role')
    check = verbs.add_parser('check')
    check.add_argument('power')
    check.add_argument('--fence')
    verbs.add_parser('hook')


def fence_hash(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def role_of(power: str) -> str:
    found = [role for role, powers in ROLE_POWERS.items() if power in powers]
    if not found:
        raise Refusal(UNKNOWN_POWER.format(power=power, powers=', '.join(sorted({p for ps in ROLE_POWERS.values()
                                                                                for p in ps}))))
    return found[0]


def _refused(role: str, seat: roles.Binding, conn: sqlite3.Connection) -> str:
    holder = roles.member(conn, role, seat.holder) if seat.holder else None  # type: ignore[arg-type]
    return POWER_REFUSED.format(role=role, member=seat.holder or 'nobody',
                                harness=holder.harness if holder else 'vacant', time=seat.since)


def role_check(power: str, caller: Caller, fence: str | None, conn: sqlite3.Connection,
               owner: Callable[[], bool]) -> str | None:
    """Spec D7: None = allowed, else the refusal line. Owner proof asked last (it waits on the console)."""
    role = role_of(power)
    seat = roles.binding(conn, role)  # type: ignore[arg-type]
    if seat is None:
        return None
    rows = {str(row) for row in caller.session_rows} if caller.how in ('env', 'bridge') else set()
    if seat.holder is not None and seat.holder in rows:
        return None
    if fence and seat.fence_hash and secrets.compare_digest(fence_hash(fence), seat.fence_hash):
        return None
    if power == 'land' and rows and not any(roles.member(conn, role, row) for row in rows):  # type: ignore[arg-type]
        return None
    return None if owner() else _refused(role, seat, conn)


def _member_of(conn: sqlite3.Connection, role: str, caller: Caller) -> str | None:
    rows = [str(row) for row in caller.session_rows] if caller.how in ('env', 'bridge') else []
    return next((row for row in rows if roles.member(conn, role, row) is not None), None)  # type: ignore[arg-type]


def power_refusal(project: Path, power: str, env: Mapping[str, str], fence: str | None = None) -> str | None:
    """`role_check` for this process's caller in `project`; logs 'power allowed' / 'power refused' when bound."""
    role = role_of(power)
    fence = fence if fence is not None else (env.get(FENCE_ENV) or None)
    if not (project / DATABASE).is_file():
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
        refusal = role_check(power, caller, fence, conn, deferred)  # type: ignore[arg-type]
        seat = roles.binding(conn, role)
    if seat is None:
        return None
    if refusal is not None and asked and identity.owner_at_console(env, walk, identity.open_console(), f'use {power}'):
        refusal = None
    with _writing(project) as conn:
        roles.log(conn, _stamp(), role, seat.revision, _member_of(conn, role, caller), 'power allowed' if refusal is None
                  else 'power refused', {'power': power, 'how': caller.how, 'harness': caller.harness})
    return refusal


def fence_installed(project: Path) -> bool:
    return claude_md.hook_state(project) == 'ours'


def _stamp(now: datetime | None = None) -> str:
    return (now or datetime.now().astimezone()).strftime('%Y-%m-%dT%H:%M:%S%z')


def _own_process(root: Path, env: Mapping[str, str]) -> tuple[int | None, str | None]:
    own = find_caller(root, env, need_records=False).own
    if own is None:
        return None, None
    return own.pid, str(own.proc_start) if own.proc_start is not None else None


def _refresh(conn: sqlite3.Connection, root: Path, env: Mapping[str, str], caller: Caller) -> None:
    pid, start = _own_process(root, env)
    if pid is not None and start is not None and caller.how in ('env', 'bridge'):
        for row in caller.session_rows:
            roles.refresh_process(conn, str(row), pid, start)  # type: ignore[arg-type]


def _show(project: Path, role: str | None, as_json: bool) -> int:
    with _reading(project) as conn:
        names = [role] if role else sorted({*ROLE_POWERS, *(r for (r,) in conn.execute(
            'SELECT role FROM role_bindings UNION SELECT role FROM role_members'))}) if conn else [role or 'coordinator']
        shown = [_seat_view(conn, name) for name in names]
    hook = fence_installed(project)
    if as_json:
        print(json.dumps({'roles': shown, 'fenceInstalled': hook}, ensure_ascii=False))
        return 0
    for view in shown:
        holder = view['holder']
        print(f"{view['role']}: " + (f"held by {holder['member']} ({holder['harness']}) since {view['since']}, "
                                     f"revision {view['revision']}" if holder else
                                     f"vacant, revision {view['revision']}"))
        if view['reservedFor']:
            print(f"  reserved for {view['reservedFor']}")
        for member in view['members']:
            print(f"  member {member['member']} ({member['harness']}) {member['label']}"
                  + (f", left {member['leftAt']}" if member['leftAt'] else ''))
        if holder and holder['harness'] == 'codex':
            print(f'  {CODEX_HOLDER}')
        if not holder or holder['harness'] != 'claude':
            print(f'  {S1_LIMIT}')
    print('push fence installed' if hook else NO_HOOK)
    return 0


def _seat_view(conn: sqlite3.Connection | None, role: str) -> dict:
    seat = roles.binding(conn, role) if conn else None  # type: ignore[arg-type]
    members = roles.members(conn, role) if conn else []  # type: ignore[arg-type]
    by_id = {member.member_id: member for member in members}
    holder = by_id.get(seat.holder) if seat and seat.holder else None
    return {'role': role, 'revision': seat.revision if seat else 0, 'since': seat.since if seat else None,
            'reservedFor': seat.reserved_for if seat else None,
            'holder': {'member': holder.member_id, 'harness': holder.harness, 'label': holder.label} if holder else None,
            'members': [{'member': m.member_id, 'harness': m.harness, 'label': m.label, 'joinedAt': m.joined_at,
                         'leftAt': m.left_at} for m in members]}


def _join(root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str], stamp: str) -> int:
    walk = identity.read_walk()
    with _writing(project) as conn:
        caller = identity.resolve(env, project, walk, conn)  # type: ignore[arg-type]
    if caller.how == 'worker':
        return _say(WORKER_REFUSED)
    if caller.harness in ('pi', 'antigravity'):
        return _say(PI_AG_JOIN)
    if args.harness == 'codex':
        if not args.label:
            raise Refusal('role join --harness codex needs --label "<chat>"')
        if not identity.owner_at_console(env, walk, identity.open_console(), f'join a Codex chat to {args.role}'):
            return _say(OWNER_ONLY)
        member_id = f'codex-{secrets.token_hex(4)}'
        with _writing(project) as conn:
            roles.add_member(conn, roles.Member(args.role, member_id, None, 'codex', None, None, args.label, stamp,
                                                'owner', None))
            _log(conn, stamp, args.role, member_id, 'join', {'harness': 'codex'})
        print(member_id)
        return 0
    if caller.how not in ('env', 'bridge') or not caller.session_rows:
        return _say(NOT_SESSION)
    pid, start = _own_process(root, env)
    with _writing(project) as conn:
        row = caller.session_rows[-1]
        name = conn.execute('SELECT name FROM sessions WHERE id = ?', (row,)).fetchone()
        roles.add_member(conn, roles.Member(args.role, str(row), row, 'claude', pid, start,
                                            str(name[0]) if name and name[0] else str(row), stamp, 'session', None))
        _refresh(conn, root, env, caller)
        _log(conn, stamp, args.role, str(row), 'join', {'harness': 'claude', 'how': caller.how})
    print(f'joined {args.role} as member {row}')
    return 0


def _leave(root: Path, project: Path, role: str, env: Mapping[str, str], stamp: str) -> int:
    walk = identity.read_walk()
    with _writing(project) as conn:
        caller = identity.resolve(env, project, walk, conn)  # type: ignore[arg-type]
        member = _member_of(conn, role, caller)
        if member is None:
            return _say(NOT_MEMBER.format(role=role))
        _refresh(conn, root, env, caller)
        seat = roles.binding(conn, role)  # type: ignore[arg-type]
        if seat is not None and seat.holder == member:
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


def _hook(project: Path) -> int:
    said = claude_md.install_hook(project)
    if said == 'installed':
        print('push fence installed')
        return 0
    print(f'{claude_md.hook_file(project).as_posix()} is not ours: kept. Put these lines in it right after its shebang '
          f'line, then run role hook again:\n{claude_md.chain_line(project)}')
    return 1


def run_role(root: Path, args: argparse.Namespace, env: Mapping[str, str], now: datetime) -> int:
    verb = args.role_verb
    if verb == 'show' and args.agents_line:
        print(AGENTS_LINE)
        return 0
    project = find_caller(root, env, need_records=False).root
    if verb == 'show':
        return _show(project, args.role, args.json)
    if verb == 'check':
        refusal = power_refusal(project, args.power, env, args.fence)
        return _say(refusal) if refusal else 0
    if verb == 'hook':
        return _hook(project)
    if verb == 'join':
        return _join(root, project, args, env, _stamp(now))
    if verb == 'leave':
        return _leave(root, project, args.role, env, _stamp(now))
    print(NOT_BUILT.format(verb=verb))
    return 2
