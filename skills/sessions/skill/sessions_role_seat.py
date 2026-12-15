"""role claim and owner takeover: seat moves (j508 spec D3, D4, D6). State read before the write transaction (process
checks are slow); inside it the seat is read again, the rule applied, moved by revision, mirrored and logged. Release
joins here later (Task 7). Part of sessions.py, one module per area."""
from __future__ import annotations

import argparse
import secrets
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

import role_identity as identity
import sessions_role as role
import sessions_role_store as roles
import sessions_store as store
from sessions_agreement import _coordinator_part
from sessions_base import AGREEMENT, process_state, RecordsUnavailable, State
from sessions_coordination import Coordinator, holder_record
from sessions_directory import find_caller
from sessions_files import _reading, _writing

CHANGED = 'changed since you started: run again'
HELD = '{role} is held by {member} ({harness}); the user can move the role'
RESERVED = '{role} is reserved for {member}; the user can move the role'
ALREADY = 'you already hold {role} (revision {revision})'
NOT_CLAUDE_MEMBER = 'only a Claude member of {role} claims it (role join {role} first)'
SETUP_FIRST = "This project's agreement has no coordinator section: show the user `sessions.py setup --coordinator --dry-run` first."
TAKEOVER_TO = 'role claim --takeover needs --to <member>'
NOT_TARGET = '{member} is not a member of {role}'


def holder_gone(conn: store.Connection, held: roles.Binding, records: list | None,
                state_of: Callable[[int, int | None], State]) -> bool:
    """Spec D4: a Claude holder with no RUNNING or UNVERIFIED record, by its stored pid+start or by its conversation
    id or a former id. Records unreadable (None), a Codex, Pi or AG holder, an unknown row -> never gone."""
    if records is None or held.holder is None:
        return False
    found = roles.member(conn, held.role, held.holder)
    if found is None or found.harness != 'claude' or found.session_row is None:
        return False
    ids = [row[0] for row in conn.execute('SELECT conversation_id FROM sessions WHERE id = ? UNION ALL SELECT '
                                          'conversation_id FROM former_ids WHERE session = ?',
                                          (found.session_row, found.session_row)) if row[0]]
    start = identity.start_value(found.proc_start)
    for index, conversation in enumerate(ids or ['']):
        held_by = Coordinator(holder=conversation, pid=found.pid if index == 0 else None,
                              proc_start=start if index == 0 else None, since='', data={})
        if holder_record(held_by, records, state_of) is not None:
            return False
    return True


def _main_tip(project: Path) -> str | None:
    try:
        ran = subprocess.run(['git', 'rev-parse', '--verify', '--quiet', 'main'], cwd=project, capture_output=True,
                             text=True, timeout=5, stdin=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0)
    except (OSError, subprocess.SubprocessError):
        return None
    return ran.stdout.strip() or None if ran.returncode == 0 else None


def _records(root: Path, env: Mapping[str, str]) -> list | None:
    try:
        return list(find_caller(root, env).records)
    except RecordsUnavailable:
        return None


def _conversations(conn: store.Connection, rows: tuple[int, ...]) -> set[str]:
    """Every conversation id the caller's rows have had (a legacy holder that is the caller's own: spec D3)."""
    found: set[str] = set()
    for row in rows:
        found |= {value for (value,) in conn.execute('SELECT conversation_id FROM sessions WHERE id = ? UNION SELECT '
                                                      'conversation_id FROM former_ids WHERE session = ?', (row, row))
                  if value}
    return found


def _legacy(conn: store.Connection | None) -> Coordinator | None:
    """No binding yet: coordinator.data's holder counts as the seat's (spec D3)."""
    import sessions_coordination
    return sessions_coordination._coordinator_from(store.read_coordinator(conn)) if conn is not None else None


def _key(found: Coordinator | None) -> tuple | None:
    """A legacy holder as compared before and inside the write transaction."""
    return (found.holder, found.pid, found.proc_start) if found is not None else None


def _mirror(conn: store.Connection, name: str, stamp: str) -> None:
    """The coordinator record rewritten from what is stored (day, grants, queue kept), never rebuilt from None; the
    holder fields come from the binding (store.write_coordinator, spec D6)."""
    if name == roles.COORDINATOR:
        store.write_coordinator(conn, dict(store.read_coordinator(conn) or {}), stamp)


def claim(root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str], stamp: str,
          state_of: Callable[[int, int | None], State] = process_state) -> int:
    name = args.role
    if name == roles.COORDINATOR:
        try:
            text = (project / AGREEMENT).read_text(encoding='utf-8')
        except OSError:
            text = ''
        if not _coordinator_part(text):
            return role._say(SETUP_FIRST)
    walk = identity.read_walk()
    process = role._own_process(root, env)
    with _reading(project) as conn:
        caller = identity.resolve(env, project, walk, conn)
        seen = roles.binding(conn, name) if conn is not None else None
        legacy = _legacy(conn) if seen is None and name == roles.COORDINATOR else None
        own_ids = _conversations(conn, caller.session_rows) if conn is not None else set()
        mine = role._member_of(conn, name, caller, joined=True) if conn else None
        gone = (holder_gone(conn, seen, _records(root, env), state_of)
                if conn is not None and seen is not None and seen.holder not in (None, mine) else False)
    own_legacy = legacy is not None and (legacy.holder in own_ids
                                         or identity.runs_as(env, walk, legacy.pid, legacy.proc_start))
    if legacy is not None and not own_legacy:
        records = _records(root, env)
        gone = records is not None and holder_record(legacy, records, state_of) is None
    tip = _main_tip(project)
    with _writing(project) as conn:
        now = roles.binding(conn, name)
        mine = role._member_of(conn, name, caller, joined=True)
        refusal = _claim_refusal(conn, name, mine, seen, now, legacy, own_legacy, gone)
        if refusal is None and now is None and name == roles.COORDINATOR and _key(_legacy(conn)) != _key(legacy):
            refusal = CHANGED  # F-M5: a register --coordinator since the read; no revision guards a legacy holder
        if refusal is not None:
            role._log(conn, stamp, name, mine, 'claim refused', {'refusal': refusal, 'how': caller.how})
            return role._say(refusal)
        if now is not None and now.holder == mine:
            role._refresh(conn, process, caller)  # spec D1: a resumed holder's new process (F-M4)
            _mirror(conn, name, stamp)
            role._log(conn, stamp, name, mine, 'claim', {'kept': True})
            note = ALREADY.format(role=name, revision=now.revision)
        else:
            revision = roles.move_seat(conn, name, now.revision if now else None, holder=mine, reserved_for=None,
                                       fence_hash=None, claim_tip=tip, since=stamp)
            role._refresh(conn, process, caller)
            _mirror(conn, name, stamp)
            roles.log(conn, stamp, name, revision, mine, 'claim',
                      {'from': now.holder if now else (legacy.holder if legacy else None), 'to': mine,
                       'because': args.because or ''})
            note = f'you hold {name} now (revision {revision})'
    print(note)
    if not role.fence_installed(project):
        print(role.NO_HOOK)
    return 0


def _claim_refusal(conn: store.Connection, name: str, mine: str | None, seen: roles.Binding | None,
                   now: roles.Binding | None, legacy: Coordinator | None, own_legacy: bool, gone: bool) -> str | None:
    """Spec D3's rules on the seat as it stands inside the write transaction. `own_legacy`: the legacy holder is one
    of the caller's conversation ids or its own running process (same pid and start, proven by the walk)."""
    if mine is None:
        return NOT_CLAUDE_MEMBER.format(role=name)
    if now is not None and now.holder == mine:
        return None
    if now is not None and now.holder is not None and (seen is None or now.holder != seen.holder or not gone):
        found = roles.member(conn, name, now.holder)
        return HELD.format(role=name, member=now.holder, harness=found.harness if found else 'unknown')
    if (seen.revision if seen else None) != (now.revision if now else None):
        return CHANGED
    if now is not None and now.reserved_for not in (None, mine):
        return RESERVED.format(role=name, member=now.reserved_for)
    if now is None and legacy is not None and not own_legacy and not gone:
        return HELD.format(role=name, member=legacy.holder[:8], harness='claude')
    return None


def takeover(root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str], stamp: str) -> int:
    """Owner command (spec D3): the seat to --to in any state; a Codex member gets a new token, printed once."""
    name = args.role
    if not args.to:
        print(TAKEOVER_TO)
        return 2
    role._known_harnesses()  # damaged table: refused before the owner prompt and any write
    walk = identity.read_walk()
    if not identity.owner_at_console(env, walk, identity.open_console(), f'move {name} to {args.to}'):
        with _writing(project) as conn:
            role._log(conn, stamp, name, None, 'takeover refused', {'refusal': 'owner proof', 'to': args.to})
        return role._say(role.OWNER_ONLY)
    tip = _main_tip(project)
    with _writing(project) as conn:
        target = roles.member(conn, name, args.to)
        if target is None or target.left_at is not None:
            role._log(conn, stamp, name, None, 'takeover refused', {'refusal': 'not a member', 'to': args.to})
            return role._say(NOT_TARGET.format(member=args.to, role=name))
        role._checked_harness(target.harness)  # spec D5: a name out of the table is no target; nothing written
        now = roles.binding(conn, name)
        token = secrets.token_hex(24) if target.harness == 'codex' else None
        revision = roles.move_seat(conn, name, now.revision if now else None, holder=args.to, reserved_for=None,
                                   fence_hash=role.fence_hash(token) if token else None, claim_tip=tip, since=stamp)
        _mirror(conn, name, stamp)
        roles.log(conn, stamp, name, revision, args.to, 'takeover',
                  {'from': now.holder if now else None, 'to': args.to})
    print(f'{name} moved to {args.to} ({target.harness}), revision {revision}')
    if token:
        print('Give this token to that chat once; it is shown only now:')
        print(token)
    return 0
