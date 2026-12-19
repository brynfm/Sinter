"""role claim, owner takeover and release: seat moves (j508 spec D3, D4, D5, D6). State read before the write
transaction (process checks and release facts are slow); inside it the seat is read again, the rule applied, moved by
revision, mirrored and logged. Part of sessions.py, one module per area."""
from __future__ import annotations

import argparse
import contextlib
import secrets
import subprocess
import sys
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

import role_facts as facts
import role_fence
import role_identity as identity
import role_note_text as note_text
import sessions_role as role
import sessions_role_store as roles
import sessions_store as store
from role_fence import TOKEN_LINE  # the one token sentence; sessions_role never binds it
from sessions_agreement import _coordinator_part
from sessions_base import AGREEMENT, process_state, Record, RecordsUnavailable, Refusal, State
from sessions_coordination import Coordinator, holder_record
from sessions_directory import _terminal_only, find_caller
from sessions_files import _input_text, _reading, _writing

CHANGED = 'changed since you started: run again'
HELD = '{role} is held by {member} ({harness}); the user can move the role'
RESERVED = '{role} is reserved for {member}; the user can move the role'
ALREADY = 'you already hold {role} (revision {revision})'
NOT_CLAUDE_MEMBER = 'only a Claude member of {role} claims it (role join {role} first)'
SETUP_FIRST = "This project's agreement has no coordinator section: show the user `sessions.py setup --coordinator --dry-run` first."
TAKEOVER_TO = 'role claim --takeover needs --to <member>'
SEAT_MOVED = 'seat moved to {member}; move it back with takeover'  # a Codex holder of a role without powers
NOT_TARGET = '{member} is not a member of {role}'
NOT_HELD = 'nobody holds {role}: nothing to release'
TEXT_OVER = 'note text is {size} characters, over {limit}: refused, nothing written'
TEXT_UNREADABLE = 'cannot read the note file {path} ({reason}): refused, nothing written'
OWNER_COMPLETES = ('{member_id} has no session to claim with (a Codex chat): the user completes it with role claim '
                   '{role} --takeover --to {member_id}')
# j728 D1: a vacant power seat refuses every caller but grants, push roles and the owner: never by a bare release
RELEASE_TO = 'name the next holder with --to; or the owner switches the fence off first (role fence {role} off)'
NO_FENCE = '{role} has no fence: only {roles} have one'
FENCE_SAME = '{role} fence already {state}: nothing changed'
FENCE_SET = '{role} fence {state}'
FENCE_ON_VACANT = ('{role} seat vacant: every push refused until a member claims it (role claim {role}) or the owner '
                   'moves it (role claim {role} --takeover --to <member>)')


def holder_gone(conn: store.Connection, held: roles.Binding, records: list | None,
                state_of: Callable[[int, int | None], State]) -> bool:
    """Spec D4: a Claude holder with no RUNNING or UNVERIFIED record, by its stored pid+start or by its conversation
    id or a former id. Records unreadable (None), a Codex, Pi or AG holder, an unknown row -> never gone."""
    if records is None or held.holder is None:
        return False
    found = roles.member(conn, held.role, held.holder)
    if found is None or found.harness != 'claude' or found.session_row is None:
        return False
    return live_record(conn, found, records, state_of) is None


def live_record(conn: store.Connection, found: roles.Member, records: list,
                state_of: Callable[[int, int | None], State]) -> Record | None:
    """`found`'s RUNNING or UNVERIFIED record, by its stored pid+start or by its row's conversation id or a former
    id; None when none. Reads the records directly: a session in a linked worktree counts (j529 I2)."""
    ids = [row[0] for row in conn.execute('SELECT conversation_id FROM sessions WHERE id = ? UNION ALL SELECT '
                                          'conversation_id FROM former_ids WHERE session = ?',
                                          (found.session_row, found.session_row)) if row[0]]
    start = identity.start_value(found.proc_start)
    for index, conversation in enumerate(ids or ['']):
        held_by = Coordinator(holder=conversation, pid=found.pid if index == 0 else None,
                              proc_start=start if index == 0 else None, since='', data={})
        record = holder_record(held_by, records, state_of)
        if record is not None:
            return record
    return None


def setup_first(project: Path | None, name: str) -> bool:
    """`role claim` refuses with SETUP_FIRST: the coordinator role and an agreement without the coordinator section
    (unreadable, or no project, counts as without). Role lines offer `setup` by the same check (j529 I1)."""
    if name != roles.COORDINATOR:
        return False
    try:
        text = (project / AGREEMENT).read_text(encoding='utf-8') if project is not None else ''
    except OSError:
        text = ''
    return not _coordinator_part(text)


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


@contextlib.contextmanager
def _table_refusal_row(project: Path, stamp: str, name: str, action: str, caller: identity.Caller,
                       joined: bool = False) -> Iterator[None]:
    """A harness-table refusal inside the write transaction rolls it back with its log row: the row is written after,
    in a small write of its own, and the refusal goes on (every role verb logs where a write transaction exists)."""
    try:
        yield
    except role.TableRefusal as refused:
        _table_refusal_logged(project, stamp, name, action, caller, refused, joined)
        raise


def _table_refusal_logged(project: Path, stamp: str, name: str, action: str, caller: identity.Caller,
                          refused: role.TableRefusal, joined: bool = False) -> None:
    with _writing(project) as conn:
        role._log(conn, stamp, name, role._member_of(conn, name, caller, joined=joined), action,
                  {'refusal': str(refused), 'how': caller.how})


def claim(root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str], stamp: str,
          state_of: Callable[[int, int | None], State] = process_state) -> int:
    name = args.role
    bad = role.role_name_refusal(name)
    if bad is not None:
        return role._say(bad)
    if setup_first(project, name):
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
    written = None
    with _table_refusal_row(project, stamp, name, 'claim refused', caller, joined=True), _writing(project) as conn:
        now = roles.binding(conn, name)
        mine = role._member_of(conn, name, caller, joined=True)
        refusal = (role_fence.NESTED_REFUSED if identity.nested_claude(caller)
                   else _claim_refusal(conn, name, mine, seen, now, legacy, own_legacy, gone))
        if refusal is None and now is None and name == roles.COORDINATOR and _key(_legacy(conn)) != _key(legacy):
            refusal = CHANGED  # F-M5: a register --coordinator since the read; no revision guards a legacy holder
        if refusal is not None:
            role._log(conn, stamp, name, mine, 'claim refused', {'refusal': refusal, 'how': caller.how})
            return role._say(refusal)
        if now is None or now.holder != mine:  # spec D5: a gain needs the stored harness in the table (L7)
            role._checked_harness(roles.member(conn, name, mine).harness)  # type: ignore[arg-type, union-attr]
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
            written = roles.latest_note(conn, name)
    print(note)
    if written is not None:  # spec D3: a claim shows the release note the seat was left with
        print('\n'.join(note_text.framed_note(written.written_by, written.facts, written.text)))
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
    """Owner command (spec D3): the seat to --to in any state. A Codex member gets a new token: printed once for a
    role with powers (it pushes with it); else only its hash is kept, never shown (no leak path). A Pi member on either
    side (j614 S2b T7): its row's name, state `bound` and wake file follow in this write (sessions_pi_seat); the seat
    only, never jobs, grant or starts."""
    import sessions_pi_seat as pi_seat  # call time: it reaches the Pi rows' plumbing
    name = args.role
    bad = role.role_name_refusal(name)
    if bad is not None:
        return role._say(bad)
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
    with _writing(project) as conn, pi_seat.following(project, env) as follow:
        target = roles.member(conn, name, args.to)
        if target is None or target.left_at is not None:
            role._log(conn, stamp, name, None, 'takeover refused', {'refusal': 'not a member', 'to': args.to})
            return role._say(NOT_TARGET.format(member=args.to, role=name))
        role._checked_harness(target.harness)  # spec D5: a name out of the table is no target; nothing written
        refused = pi_seat.target_refusal(conn, name, target)
        if refused is not None:
            role._log(conn, stamp, name, None, 'takeover refused', {'refusal': refused, 'to': args.to})
            return role._say(refused)
        now = roles.binding(conn, name)
        token = secrets.token_hex(24) if target.harness == 'codex' else None
        revision = roles.move_seat(conn, name, now.revision if now else None, holder=args.to, reserved_for=None,
                                   fence_hash=role.fence_hash(token) if token else None, claim_tip=tip, since=stamp)
        follow(conn, name, now.holder if now else None, args.to, target.label, stamp)
        _mirror(conn, name, stamp)
        roles.log(conn, stamp, name, revision, args.to, 'takeover',
                  {'from': now.holder if now else None, 'to': args.to})
    if token and name not in role.ROLE_POWERS:
        print(SEAT_MOVED.format(member=args.to))
        return 0
    print(f'{name} moved to {args.to} ({target.harness}), revision {revision}')
    if token:
        print(token)
        print(TOKEN_LINE)
    return 0


def _note_text(args: argparse.Namespace) -> tuple[str, str | None]:
    """The release note's free text from --text or --text-file, and the refusal when it cannot be used."""
    if args.text_file:
        try:  # the project's one --text-file reader: `-` is standard input, UTF-16 by its mark
            text = _input_text(args.text_file, 'note')
        except Refusal as error:
            return '', TEXT_UNREADABLE.format(path=args.text_file, reason=type(error.__cause__ or error).__name__)
    else:
        text = args.text or ''
    if len(text) > roles.ROLE_NOTE_TEXT_MAX:
        return '', TEXT_OVER.format(size=len(text), limit=roles.ROLE_NOTE_TEXT_MAX)
    return text, None


def _release_refusal(conn: store.Connection, name: str, seat: roles.Binding | None, caller: identity.Caller,
                     fence: str | None) -> str | None:
    """Holder only (spec D3): the caller's own session row, or the seat's current token. A display form or a former
    token proves nothing; no owner route."""
    if seat is None or seat.holder is None:
        return NOT_HELD.format(role=name)
    if role_fence.holder_proof(caller, fence, seat.holder, seat.fence_hash):
        return None
    if identity.nested_claude(caller):
        return role_fence.NESTED_REFUSED
    found = roles.member(conn, name, seat.holder)
    return role.POWER_REFUSED.format(role=name, member=seat.holder, harness=found.harness if found else 'unknown',
                                     time=seat.since)


def _target_refusal(conn: store.Connection, name: str, to: str | None) -> str | None:
    """--to names an active member whose harness is in the table (spec D3, D5; an unknown harness is no seat target
    -> Refusal)."""
    if to is None:
        return None
    target = roles.member(conn, name, to)
    if target is None or target.left_at is not None:
        return NOT_TARGET.format(member=to, role=name)
    role._checked_harness(target.harness)
    return None


def release(root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str], stamp: str) -> int:
    """Spec D3, D5: text, holder and target checked, then the facts (slow) before the write; inside it holder and
    revision read again, else CHANGED; the note at revision + 1, the seat vacant (reserved for --to), mirrored, logged
    {"from": holder, "to": null}."""
    name = args.role
    if name in role.ROLE_POWERS and not args.to and not _fence_off(project, name):
        return role._say(RELEASE_TO.format(role=name))  # j728 D1: before any write, no row
    text, refusal = _note_text(args)
    if refusal is not None:
        return role._say(refusal)
    fence = args.fence or env.get(role.FENCE_ENV) or None
    walk = identity.read_walk()
    process = role._own_process(root, env)
    table_refused: role.TableRefusal | None = None
    with _reading(project) as conn:
        if conn is None:
            return role._say(NOT_HELD.format(role=name))
        caller = identity.resolve(env, project, walk, conn)
        seen = roles.binding(conn, name)
        try:
            refusal = _release_refusal(conn, name, seen, caller, fence) or _target_refusal(conn, name, args.to)
        except role.TableRefusal as refused:  # read-only here: its row is written once the read is closed
            table_refused = refused
            refusal = None
    if table_refused is not None:
        _table_refusal_logged(project, stamp, name, 'release refused', caller, table_refused)
        raise table_refused
    found: dict[str, object] = {}
    if refusal is None and seen is not None:
        with _reading(project) as conn:
            found = facts.collect_facts(project, seen.claim_tip, conn)  # type: ignore[arg-type]
    with _table_refusal_row(project, stamp, name, 'release refused', caller), _writing(project) as conn:
        now = roles.binding(conn, name)
        if now is None or seen is None or (now.holder, now.revision) != (seen.holder, seen.revision):
            refusal = refusal or CHANGED
        refusal = refusal or _release_refusal(conn, name, now, caller, fence) or _target_refusal(conn, name, args.to)
        if refusal is None and name in role.ROLE_POWERS and not args.to and name not in role_fence.fence_off(conn):
            refusal = RELEASE_TO.format(role=name)  # the owner switched the fence on since the first read
        if refusal is not None or now is None or now.holder is None:
            refusal = refusal or CHANGED
            role._log(conn, stamp, name, role._member_of(conn, name, caller), 'release refused',
                      {'refusal': refusal, 'how': caller.how})
            return role._say(refusal)
        holder, revision = now.holder, now.revision + 1
        roles.write_note(conn, name, revision, holder, stamp, found, text)
        roles.move_seat(conn, name, now.revision, holder=None, reserved_for=args.to, fence_hash=None, claim_tip=None,
                        since=stamp)
        role._refresh(conn, process, caller)
        _mirror(conn, name, stamp)
        roles.log(conn, stamp, name, revision, holder, 'release', {'from': holder, 'to': None, 'reservedFor': args.to})
        target = roles.member(conn, name, args.to) if args.to else None
    print(f'released {name} (revision {revision})' + (f', reserved for {args.to}' if args.to else ''))
    if target is not None and target.session_row is None:  # claim proves a member by its session row (spec D3)
        print(OWNER_COMPLETES.format(role=name, member_id=target.member_id))
    return 0


def _fence_off(project: Path, name: str) -> bool:
    with _reading(project) as conn:
        return conn is not None and name in role_fence.fence_off(conn)  # type: ignore[arg-type]


def fence_switch(project: Path, args: argparse.Namespace, env: Mapping[str, str], stamp: str) -> int:
    """Owner command (j728 W2): `role fence <role> off|on` lists or unlists the role in role_fence.ROLE_FENCE_OFF_KEY;
    seat row, revision and notes untouched (on again = the same holder). The user's terminal only (_terminal_only:
    a session, Pi or a Bash sandbox refused first), then the code typed at the console; one role_log row naming the
    holder and revision at the time."""
    name, state = args.role, args.state
    if name not in role.ROLE_POWERS:
        return role._say(NO_FENCE.format(role=name, roles=', '.join(sorted(role.ROLE_POWERS))))
    _terminal_only(env)
    walk = identity.read_walk()
    if not identity.owner_at_console(env, walk, identity.open_console(), f'fence {name} {state}'):
        with _writing(project) as conn:
            role._log(conn, stamp, name, None, 'fence refused', {'refusal': 'owner proof', 'state': state})
        return role._say(role.OWNER_ONLY)
    off = state == 'off'
    with _writing(project) as conn:
        listed = role_fence.fence_off(conn)  # type: ignore[arg-type]
        if (name in listed) == off:
            said = FENCE_SAME.format(role=name, state=state)
        else:
            store.set_setting(conn, role_fence.ROLE_FENCE_OFF_KEY,
                              [*listed, name] if off else [item for item in listed if item != name])
            seat = roles.binding(conn, name)
            holder, revision = (seat.holder, seat.revision) if seat else (None, 0)
            roles.log(conn, stamp, name, revision, None, f'fence {state}', {'holder': holder, 'revision': revision})
            said = FENCE_SET.format(role=name, state=state)
            if not off and seat is not None and holder is None:  # j728 anti-goal: never a silent refuse-all
                said += '\n' + FENCE_ON_VACANT.format(role=name)
    print(said)
    return 0
