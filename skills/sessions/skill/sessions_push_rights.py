"""`push-rights` (j719, spec docs/2026-12-18-j719-push-rights-spec.md): the roles besides the coordinator whose seat
holder may push (settings `push_roles`) and the coordinator's one-sha push grants (settings `push_grants`), both read
by role_fence's power rule; the writer gate; revoke; push-main's mark of a grant used. Every read-modify-write of
those keys runs in one `_writing` scope. Part of sessions.py, one module per area."""

from __future__ import annotations

import argparse
import dataclasses
from collections.abc import Mapping
from datetime import datetime, timedelta
from pathlib import Path

import role_fence
import sessions_land_worktree as worktree
import sessions_role
import sessions_role_store as roles
import sessions_store as store
from outside_hook_core import ROLE_PATTERN  # one source for a role's shape
from role_fence import (GRANT_ID, GRANT_REF, PUSH_GRANT_MINUTES, PUSH_GRANTS_KEY, PUSH_ROLES_KEY, ROLE_PREFIX, Grant,
                        grant_live, utc_stamp)
from sessions_base import _stamp, DATABASE, Refusal
from sessions_files import _reading, _writing, refuse_gone
from sessions_msg_send import _session_row  # send --to's own session lookup: name, id start or row
from sessions_outside_rows import harness_of
from sessions_relayed import is_user_press, TAKEN_NAME
from sessions_store import Connection, sanitize

PRUNE_AFTER = timedelta(days=1)  # a used or expired grant kept this long, then dropped on the next write
GRANT_NEXT_KEY = 'push_grant_next'  # settings: the next grant number; never pruned, so an id is never given twice
WHERE = 'sessions.py push-rights'  # the decided log's where for every write
NO_STORE = 'this project has no sessions database yet: nothing written'
NOT_COORDINATOR = ("push-rights writes are the coordinator's: this project's coordinator seat is not bound and this "
                   "is not the coordinator's own process. Nothing written.")
REFUSED = '{refusal} Nothing written.'
COORDINATOR_ALWAYS = 'the coordinator always pushes: nothing to switch'
BAD_ROLE = 'role names are 1 to 32 of a-z, 0-9 and -: {name}'
BAD_STATE = '--role takes on or off, not {state}'
BAD_SHA = 'a grant names one full 40-hex commit sha, not {sha}'
BAD_GRANT_ID = '--revoke takes a grant id like g3, not {id}'
NO_GRANT = 'no grant {id} here (push-rights lists the live ones). Nothing written.'
ROLE_NAMED = "{to} is a role: use role:{to} as the grant's TO (it follows the seat). Nothing written."
NOT_CLAUDE = "{to} is not a Claude session of this project: use role:{role} as the grant's TO. Nothing written."
ROLE_GRANTS_END = 'Push grants to this role that end with the move: {grants}'
SHORT = 12  # a sha shown cut so
NOT_TIP = 'a grant names main\'s tip: {sha} is not it ({tip}).'
ON_ORIGIN = '{sha} is on origin already: nothing to grant.'


def add_parser(commands: argparse._SubParsersAction) -> None:
    rights = commands.add_parser('push-rights', help='who may push besides the coordinator: push roles and one-sha '
                                                     'grants (alone: list them)')
    which = rights.add_mutually_exclusive_group()
    which.add_argument('--role', nargs=2, metavar=('ROLE', 'on|off'),
                       help="the coordinator: let that role's seat holder push, or stop it")
    which.add_argument('--grant', nargs=2, metavar=('TO', 'SHA'),
                       help=f'the coordinator: TO (a Claude session of this project, or role:<name>) may push exactly '
                            f'SHA onto origin main for {PUSH_GRANT_MINUTES} minutes')
    which.add_argument('--revoke', metavar='g<N>', help='the coordinator: end that grant now')
    rights.add_argument('--protected-ok', dest='protected_ok', metavar='d<N>',
                        help='with --grant: push-main\'s OK for protected paths ("push-ok <full sha>")')
    rights.add_argument('--unproven-tests', dest='unproven_tests', metavar='d<N>',
                        help='with --grant: push-main\'s owner yes for no full pass')


def run_push_rights(folder: Path, env: Mapping[str, str], now: datetime, role: list[str] | None,
                    grant: list[str] | None, revoke: str | None = None, ok: str | None = None,
                    unproven: str | None = None) -> int:
    """`push-rights`: alone lists push roles and live grants (any session); --role, --grant or --revoke writes,
    coordinator only (spec D4), each write logged in the decided log."""
    project = sessions_role.main_tree(folder)
    if project is None:
        raise Refusal(sessions_role.NO_PROJECT)
    if role is None and grant is None and revoke is None:
        return _list(project, now)
    if not (project / DATABASE).is_file():
        refuse_gone(project / DATABASE)
        raise Refusal(NO_STORE)
    if role is not None:
        name, state = role
        if not ROLE_PATTERN.fullmatch(name):
            raise Refusal(BAD_ROLE.format(name=sanitize(name)))
        if name == role_fence.role_of(role_fence.PUSH):
            raise Refusal(COORDINATOR_ALWAYS)
        if state not in ('on', 'off'):
            raise Refusal(BAD_STATE.format(state=sanitize(state)))
    to, sha = grant if grant is not None else ('', '')
    sha = sha.strip().lower()
    if grant is not None and not role_fence.FULL_SHA.fullmatch(sha):
        raise Refusal(BAD_SHA.format(sha=sanitize(grant[1])))
    if revoke is not None and not GRANT_ID.fullmatch(revoke.strip()):
        raise Refusal(BAD_GRANT_ID.format(id=sanitize(revoke)))
    recorder = _writer(project, env)  # before any write: a Refusal still commits the command's writes
    if grant is not None:
        _grant_checks(folder, env, sha, ok, unproven)
    if is_user_press(recorder):
        raise Refusal(TAKEN_NAME.format(name=sanitize(recorder)))
    project = sessions_role._scope_spelling(project)
    with _writing(project) as conn:  # one scope: read, change, write, log
        if role is not None:
            what = _set_role(conn, role[0], role[1] == 'on')
        elif grant is not None:
            what = _add_grant(conn, project, to, sha, now)
        else:
            what = _revoke(conn, (revoke or '').strip(), now)
        if what is not None:
            store.add_decision(conn, _stamp(now), recorder, worktree.PUSH_RIGHTS_WORD + what, WHERE, False, None)
    print(f'Logged {worktree.PUSH_RIGHTS_WORD}{what}.' if what is not None else 'Unchanged.')
    return 0


def _writer(project: Path, env: Mapping[str, str]) -> str:
    """Spec D4: the session id the write is logged under, or Refusal. A bound coordinator seat: the grant power
    (seat holder, any harness, or the owner at the console). Not bound, or its fence off by the owner (j728 W2: read
    as unbound, so a write is never logged as the holder's): the sessions coordinator's own process."""
    with _reading(project) as conn:
        seat = roles.binding(conn, roles.COORDINATOR) if conn is not None else None
        if seat is not None and roles.COORDINATOR in role_fence.fence_off(conn):  # type: ignore[arg-type]
            seat = None
    coordinator = worktree.project_coordinator(project)
    if seat is not None:
        refusal = sessions_role.power_refusal(project, 'grant', env)
        if refusal is not None:
            raise Refusal(REFUSED.format(refusal=refusal))
        return seat.holder or (coordinator.holder if coordinator is not None else '')  # TR-F6: the proven holder
    if coordinator is None or not worktree.coordinator_here(coordinator):
        raise Refusal(NOT_COORDINATOR)
    return coordinator.holder


def _grant_checks(folder: Path, env: Mapping[str, str], sha: str, ok: str | None, unproven: str | None) -> None:
    """Spec D2 grant-time checks (TR-F1): push-main's own, on main's tip in the main tree; `sha` must be that tip.
    Any refusal -> Refusal, nothing written."""
    import sessions_push_main as push_main
    from sessions_land_state import LandError
    try:
        main = push_main._main(folder)
        tip, base = push_main._checked_range(main)
        if sha != tip:
            raise LandError(1, NOT_TIP.format(sha=sha[:SHORT], tip=tip[:SHORT]))
        if tip == base:
            raise LandError(1, ON_ORIGIN.format(sha=sha[:SHORT]))
        push_main._covered(main, env, ok, base, tip)
        push_main._tests_checked(main, env, unproven, tip, base)
    except LandError as error:
        raise Refusal(f'{error} Nothing written.') from None


def _set_role(conn: Connection, name: str, on: bool) -> str | None:
    """Add or drop `name` in push_roles; None when it already was so."""
    listed = role_fence.push_roles(conn)
    if (name in listed) == on:
        return None
    store.set_setting(conn, PUSH_ROLES_KEY, [*listed, name] if on else [item for item in listed if item != name])
    return f'role {name} {"on" if on else "off"}'


def _spent_long_ago(grant: Grant, now: datetime) -> bool:
    """Used or expired more than PRUNE_AFTER before `now`."""
    ends = [found for found in (role_fence.moment_of(grant.used), role_fence.moment_of(grant.expires)) if found]
    return not grant_live(grant, now) and (not ends or now - min(ends) > PRUNE_AFTER)


def _target(conn: Connection, project: Path, text: str) -> tuple[str, str, str]:
    """(to_kind, to, shown) for a grant's TO (spec D2): `role:<name>`, or a Claude session of this project's db; a bare
    role name or a non-Claude member refused naming its role:<name>."""
    if text[:len(ROLE_PREFIX)].casefold() == ROLE_PREFIX:
        name = text[len(ROLE_PREFIX):].strip()
        if not ROLE_PATTERN.fullmatch(name):
            raise Refusal(BAD_ROLE.format(name=sanitize(name)))
        return 'role', name, ROLE_PREFIX + name
    shown = sanitize(text)
    if conn.execute('SELECT 1 FROM role_bindings WHERE role = ? UNION SELECT 1 FROM role_members WHERE role = ?',
                    (text, text)).fetchone() is not None:
        raise Refusal(ROLE_NAMED.format(to=shown))
    member = conn.execute("SELECT role FROM role_members WHERE member_id = ? AND harness != 'claude'",
                          (text,)).fetchone()
    if member is not None:
        raise Refusal(NOT_CLAUDE.format(to=shown, role=member['role']))
    number, conversation, label = _session_row(conn, text, False, project)
    if harness_of(conversation) is not None:  # a Pi chat's row: no Claude session proof
        member = conn.execute('SELECT role FROM role_members WHERE member_id = ?', (conversation,)).fetchone()
        raise Refusal(NOT_CLAUDE.format(to=shown, role=member['role'] if member is not None else '<its role>'))
    return 'session', str(number), f'session {number}' + (f' ({sanitize(label)})' if label else '')


def _add_grant(conn: Connection, project: Path, to: str, sha: str, now: datetime) -> str:
    """One grant row (spec D2), its id from GRANT_NEXT_KEY; spent rows older than PRUNE_AFTER dropped, malformed
    ones too."""
    kind, target, shown = _target(conn, project, to.strip())
    stored = store.get_setting(conn, GRANT_NEXT_KEY)
    number = stored if isinstance(stored, int) and not isinstance(stored, bool) and stored > 0 else 1
    kept = [grant for grant in role_fence.push_grants(conn) if not _spent_long_ago(grant, now)]
    number = max([number, *(int(grant.id[1:]) + 1 for grant in kept)])  # a lost counter never gives an id again
    row = Grant(f'g{number}', kind, target, sha, GRANT_REF, utc_stamp(now),
                utc_stamp(now + timedelta(minutes=PUSH_GRANT_MINUTES)), None)
    store.set_setting(conn, PUSH_GRANTS_KEY, [dataclasses.asdict(grant) for grant in (*kept, row)])
    store.set_setting(conn, GRANT_NEXT_KEY, number + 1)
    return f'grant {row.id}: {shown} may push {sha} until {row.expires}'


def _mark(conn: Connection, grant_id: str, now: datetime) -> bool | None:
    """Grant `grant_id` marked used at `now`: True; already used: False; no such grant: None."""
    grants = [grant for grant in role_fence.push_grants(conn)
              if grant.id == grant_id or not _spent_long_ago(grant, now)]  # TR-F5: every write prunes
    found = next((grant for grant in grants if grant.id == grant_id), None)
    if found is None or found.used is not None:
        return None if found is None else False
    store.set_setting(conn, PUSH_GRANTS_KEY, [
        dataclasses.asdict(dataclasses.replace(grant, used=utc_stamp(now)) if grant.id == grant_id else grant)
        for grant in grants])
    return True


def role_grants_end(conn: Connection, role: str, now: datetime | None = None) -> list[str]:
    """The line naming the live grants to `role`, none without any; `now` None: the clock."""
    ids = [grant.id for grant in _role_grants(conn, role, now)]
    return [ROLE_GRANTS_END.format(grants=', '.join(ids))] if ids else []


def _role_grants(conn: Connection, role: str, now: datetime | None) -> list[Grant]:
    return [grant for grant in role_fence.push_grants(conn)
            if grant.to_kind == 'role' and grant.to == role and grant_live(grant, now)]


def drop_role_grants(conn: Connection, role: str, stamp: str) -> list[str]:
    """The role's work leaves its chat, in the open write: a grant given while that chat had it is not the next one's.
    The line to print."""
    now = datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%S%z')
    lines, live = role_grants_end(conn, role, now), _role_grants(conn, role, now)
    for grant in live:
        _mark(conn, grant.id, now)
    return lines


def _revoke(conn: Connection, grant_id: str, now: datetime) -> str | None:
    marked = _mark(conn, grant_id, now)
    if marked is None:
        raise Refusal(NO_GRANT.format(id=grant_id))
    return f'revoke {grant_id}' if marked else None


def mark_used(main: Path, grant_id: str, now: datetime) -> None:
    """push-main after its push (spec D2): exactly that grant marked used, in one write scope; RuntimeError when the
    grant is gone."""
    with _writing(sessions_role._scope_spelling(main)) as conn:
        if _mark(conn, grant_id, now) is None:
            raise RuntimeError(f'no grant {grant_id}')


def _list(project: Path, now: datetime) -> int:
    """Push roles and live grants, read only."""
    listed: list[str] = []
    live: list[Grant] = []
    names: dict[str, str] = {}
    with _reading(project) as conn:
        if conn is not None:
            listed = role_fence.push_roles(conn)
            live = [grant for grant in role_fence.push_grants(conn) if grant_live(grant, now)]
            names = {str(row['id']): row['name'] for row in conn.execute('SELECT id, name FROM sessions')}
    print('Push roles: ' + ', '.join([f'{role_fence.role_of(role_fence.PUSH)} (always)', *listed]))
    for grant in live:
        to = ROLE_PREFIX + grant.to if grant.to_kind == 'role' else (
            f'session {grant.to}' + (f' ({sanitize(names[grant.to])})' if names.get(grant.to) else ''))
        print(f'Grant {grant.id}: {to} may push {grant.sha[:SHORT]} until {grant.expires}')
    if not live:
        print('No live grants.')
    return 0
