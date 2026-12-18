"""`pi session <verb>` (j353 spec D3): sessions_outside's verbs under its `PI` Harness, the PREFIX_FILE seam, the
paste-once text `external add pi:<role>` prints, Pi's join (one lock per role, ruling T4b-d) with the row's own worktree
(make_tree: `.claude/worktrees/pi-<role>` on branch `pi/<role>`, through the WorktreeCreate hook's room check), a
successor's takeover under that lock (sessions_outside_takeover), and `bound` cleared for leave and release. Part of sessions.py, one module per area."""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import hashlib
import os
import shutil
import subprocess
import sys
from collections.abc import Collection, Iterator, Mapping
from datetime import datetime
from pathlib import Path

import outside_hook_core as core
import sessions_fold
import sessions_outside as outside
import sessions_outside_rows as outside_rows
import sessions_outside_takeover as takeover
import sessions_pi_join_intent as join_intent
import sessions_pi_spend
import sessions_pi_roles_migrate as pi_roles
import sessions_pi_seat as pi_seat
import sessions_role_store as roles
import sessions_room
import sessions_store as store
import sessions_wake_file as wake_file
from sessions_base import NO_WINDOW, Refusal, _stamp
from sessions_coordination import Coordinator, _coordinator_from
from sessions_external import NAMES_FULL, NAMES_MAX, PI_RUN_SHAPED, RUN_SHAPED
from sessions_files import _payload, _reading, _writing
from sessions_outside_takeover import NameBound  # the takeover raises it too (review M5)
from sessions_pi_clone import MAX_TREE_MB, MIN_FREE_GB, SKIP_LFS  # parity-tested copies of the hook's values
from sessions_pi_caller import PI_NO_COORDINATOR, require_extension
from sessions_pi_state import pid_lock
from sessions_worktrees import _blocks, _unquote

PREFIX_FILE = outside.PI.prefix_file  # the seam tests replace: each verb reads it at call time (harness())
TREE_GIT_SECONDS = 600  # a worktree add on a large repository; past it -> refused, what it made removed
TREE_FIX = 'free disk space, or ask the coordinator for another way; the role stays unjoined'
TREE_GIT_FAILED = 'Cannot make the tree {tree}: git {step} failed ({error}).'
TREE_TAKEN = '{tree} is there but is no worktree of branch {branch}: ask the user to move it, then join again.'
TREE_LOCKED = ('{tree} is locked ({reason}), maybe an add stopped part way: ask the user to look in it; if nothing there '
               'is wanted, git worktree unlock "{tree}", then git worktree remove "{tree}"; then join again.')
TREE_GONE = ('{tree} is a registered worktree with its folder gone: ask the user to run git worktree prune, then join '
             'again.')
BRANCH_ELSEWHERE = 'Branch {branch} is checked out in {where}: a joined Pi session needs it in {tree}.'
JOIN_WAIT_SECONDS = 2.0  # a join of the same role holding its lock: waited this long, then JOIN_BUSY
JOINS_FOLDER = 'joins'  # under the Pi state folder: the join locks
JOIN_BUSY = 'Another join of {name} is under way ({holder}): join again when it ends. Its lock: {path}.'
JOIN_NOT_LISTED_EXIT = 4  # role not on the externals list, no --add: the extension may offer the add (j403 spec D1)
PROJECT_LINE = 'project: {project}'  # printed after the not-listed refusal: the extension's confirm names it (I5)
ADD_REFUSED = 'This add needs /sinter-join typed in the Pi terminal.'
SEAT_CHANGED = 'The seat of {role} moved while this join ran: nothing changed; join again.'
JOINED_HOW = 'extension'  # role_members.joined_how of a Pi chat's own join
ADD_TITLE = '{name} added through /sinter-join'
ADD_NOTICE = ('{name} added through /sinter-join, confirmed in a Pi terminal, in {project}; external release {name}, '
              'then external remove {name}, undoes it.')  # remove alone is refused while bound (REMOVE_BOUND_PI)


class NotListed(Refusal):
    """The role is not on the project's externals list: exit JOIN_NOT_LISTED_EXIT when `--add` was not given."""


def harness() -> outside.Harness:
    """PI's Harness with this module's PREFIX_FILE, read now: a test's replacement reaches every verb."""
    return dataclasses.replace(outside.PI, prefix_file=PREFIX_FILE, paid_spend=sessions_pi_spend.prepare_go)


def added_text(name: str) -> str:
    return outside.added_text(name, harness())


def run_session(env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """`pi session <verb>`; `lease` (stage 2 D6) and `billing` (j484 D4) need no join or coordinator: own modules."""
    if args.verb == 'lease':
        import sessions_pi_lease as lease  # call time: it sits above this part
        return lease.run_lease(env, now, args.provider)
    if args.verb == 'billing':
        import sessions_pi_billing as billing  # call time: it sits above this part
        return billing.run_billing(env, now, args.provider)
    if args.verb == 'join' and args.add:
        args.nonce = join_intent.read_nonce(sys.stdin)  # review I1, I7: first, before the caller and any lock
    return outside.run_verb(env, now, args, harness())


# -- join: one lock per role, the checks, the tree, the row ------------------------------------------------------------


def _join_checks(row: str, name: str, kept: Collection[str], payloads: list[dict], harness: outside.Harness,
                 folder: Path, project: Path, seen: pi_seat.Seen | None = None) -> dict | None:
    """run_join's refusals, in its order: no such role, another name held by this row, the name bound elsewhere,
    unless this row may take that one over (takeover.takeable: its state marks this one its successor, spec D3, or
    every Pi process it listed is gone, stage 2 D5): then its payload, for the takeover. None: the name free, or this
    row's. The role's seat is the truth (j614 S2b): pi_seat.refusal (a role power; reserved for another; held by a live
    member of another tool: the owner's command named); held by another Pi row -> that row, as a bound name."""
    if name not in kept:
        raise NotListed(outside.UNKNOWN_ROLE.format(name=name))
    held = (outside._own_payload(payloads, row) or {}).get('name')
    if isinstance(held, str) and held and held != name:
        raise Refusal(harness.texts.other_name.format(held=outside._one_line(held), name=name))
    role, prefix = name[len(harness.name_prefix):], outside._prefix(harness)
    refused = pi_seat.refusal(role, row, seen, prefix)
    if refused is not None:
        raise Refusal(refused)
    holder_id = seen.seat.holder if seen is not None and seen.seat is not None else None
    holder = next((payload for payload in payloads if payload['sessionId'] != row
                   and (payload['sessionId'] == holder_id or payload.get('name') == name)), None)
    if holder is not None and not takeover.takeable(folder, holder['sessionId'], row, project):
        raise NameBound(harness.texts.bound.format(name=name) + ' ' + pi_seat.owner_moves(prefix, role, row))
    return holder


def join_lock_file(state: Path, project: Path, role: str) -> Path:
    """The role's join lock (ruling T4b-d, review I1): <pi state>/joins/<project key>-<role>.lock. Keyed by project
    and role, the pair two joins race on (each joining session has a row id of its own)."""
    key = hashlib.sha256(os.path.normcase(os.path.realpath(project)).encode('utf-8')).hexdigest()[:16]
    return state / JOINS_FOLDER / f'{key}-{role}.lock'


def join_own_tree(caller: outside.OutsideCaller, name: str, now: datetime, harness: outside.Harness,
                  add: bool = False, nonce: str | None = None, env: Mapping[str, str] | None = None) -> int:
    """Pi join (rulings T4b-b, T4b-d): the role's join lock held from the read checks to the commit or the drop (a
    second join meanwhile: refused, JOIN_BUSY, before any git); under it the checks on a read, the extension seen
    (R4), the tree (git under no DB write), then the row in its own write transaction, the checks again, `bound`
    written under the state lock before it commits (R5). Same session, same name: the tree kept or remade, `bound`
    rewritten, no row write. The name bound to a row whose state names this one its successor, or whose listed Pi
    processes are all gone: taken over (sessions_outside_takeover), under this same lock. `add` (j403): an unlisted
    role added in the same write, with the one-shot intent the extension wrote for this row (_add_checks); without
    `add`, an unlisted role an add could take -> its refusal, the project line, JOIN_NOT_LISTED_EXIT. `env`: whose
    Claude records judge a holder of another tool gone (pi_seat.read); None -> this process's."""
    folder, role = outside._state_of(caller), name[len(harness.name_prefix):]
    env = os.environ if env is None else env
    busy = JOIN_BUSY.replace('{name}', name)  # pid_lock fills {holder} and {path}
    try:
        with pid_lock(join_lock_file(folder, caller.project, role), now, JOIN_WAIT_SECONDS, busy):
            tree, picked = _join_locked(caller, name, now, harness, folder, role, env, add, nonce)
    except NotListed as refusal:
        if add:
            raise  # listed at the read, gone by the write: refused as any other refusal
        print(str(refusal))
        print(PROJECT_LINE.format(project=caller.project.name))
        return JOIN_NOT_LISTED_EXIT
    scratch = core.scratch_dir(caller.row_id)
    with contextlib.suppress(OSError):
        scratch.mkdir(parents=True, exist_ok=True)  # A-M4, T4b-N2: the second write root, made on bind only
    outside._print_briefing(name, caller.project, harness, tree, scratch)
    for line in picked:  # a takeover's current job: its pickup (ledger M-T9-4)
        print(line)
    return 0


def _join_locked(caller: outside.OutsideCaller, name: str, now: datetime, harness: outside.Harness, folder: Path,
                 role: str, env: Mapping[str, str], add: bool = False,
                 nonce: str | None = None) -> tuple[Path, list[str]]:
    """join_own_tree's work under its lock: the tree, and after a takeover its current job's pickup lines. A failure
    after the tree removes what this join made, unless another row won the name (its tree) or the row reads as
    committed (an error after the commit, T4b-M3). A takeover: the holder's `bound` put back too; after the commit its
    wake file deleted. `add`: the intent taken first (review M5),
    then the add's checks on the read (plan review I2), all before the tree."""
    taken = join_intent.take_intent(folder, caller.row_id, role, nonce, now) if add else False
    with _reading(caller.project) as conn:
        listed, payloads = (store.externals(conn), store.read_sessions(conn)) if conn is not None else ([], [])
        kept = known_roles(conn, listed)
        seen = pi_seat.read(conn, role, caller.row_id, env) if conn is not None else None
        present = add and conn is not None and _coordinator_from(store.read_coordinator(conn)) is not None
    adding = add and name not in kept  # a known role: a plain join, whatever the intent
    if adding:
        _add_checks(taken, name, listed, present)
    elif name not in kept:  # plain join, unknown: exit 4 only when an add could pass on this read (final review M1)
        _list_rules(name, listed)
        _join_checks(caller.row_id, name, [*kept, name], payloads, harness, folder, caller.project, seen)
        raise NotListed(outside.UNKNOWN_ROLE.format(name=name))
    _join_checks(caller.row_id, name, [*kept, name] if adding else kept, payloads, harness, folder, caller.project,
                 seen)
    if outside_rows.row_state(folder, caller.row_id, caller.project).extension_seen is None:
        raise Refusal(outside.NO_EXTENSION)
    require_extension(caller.mark, folder, caller.row_id, now, joining=True)  # D5: and the mark of that start
    made: list[str] = []
    tree = make_tree(caller.project, role, made)
    bound, written = outside_rows.Bound(name, str(tree)), False
    holder: dict | None = None
    cleared: outside_rows.Bound | None = None  # the holder's `bound` the takeover removed
    picked: list[str] = []
    try:
        if caller.name == name and not adding and seen is not None and seen.seat is not None \
                and seen.seat.holder == caller.row_id:
            with _writing(caller.project) as conn:  # review I1: serialized with an owner's takeover of the seat
                now_seat = roles.binding(conn, role)
                if now_seat is None or (now_seat.holder, now_seat.revision) != (caller.row_id, seen.seat.revision):
                    raise Refusal(SEAT_CHANGED.format(role=role))
                listed = store.externals(conn)  # the externals row follows the binding; the holder never refused here
                if name not in listed and len(listed) < NAMES_MAX:
                    store.add_external(conn, name, _stamp(now))
                outside_rows.write_bound(folder, caller.row_id, caller.project, bound)
                written = True
        else:
            stamp = _stamp(now)
            with _writing(caller.project) as conn:
                payloads, listed = store.read_sessions(conn), store.externals(conn)
                kept, seen = known_roles(conn, listed), pi_seat.read(conn, role, caller.row_id, env, judged=seen)
                coordinator = _add_external(conn, name, listed, stamp) if adding and name not in kept else None
                holder = _join_checks(caller.row_id, name, [*kept, name] if coordinator is not None else kept,
                                      payloads, harness, folder, caller.project, seen)
                own = outside._own_payload(payloads, caller.row_id) or _payload(None, caller.row_id)
                if holder is None:
                    store.write_session(conn, {**own, 'name': name, 'pid': None, 'procStart': None,
                                               'cwd': str(caller.project), 'updatedAt': stamp}, stamp)
                else:
                    old_key = store.key_of(conn, holder['sessionId'])  # its current job moves (re-review C4)
                    moving = store.current_job(conn, old_key) if old_key is not None else None
                    cleared = takeover.take_over(conn, folder, caller.project, holder, own, name, stamp,
                                                 harness.texts.bound.format(name=name))
                    picked = sessions_fold.pickup(conn, moving['id']) if moving is not None else []
                if coordinator is None and name not in listed:  # the externals row follows the binding
                    if len(listed) >= NAMES_MAX:  # external add's own cap (review M4)
                        raise Refusal(NAMES_FULL.format(most=NAMES_MAX))
                    store.add_external(conn, name, stamp)
                take_seat(conn, role, name, caller.row_id, seen.seat, stamp)
                if coordinator is not None:  # the last row write: the add, the row and the notice commit together
                    _queue_notice(conn, coordinator, payloads, caller, name, stamp)
                outside_rows.write_bound(folder, caller.row_id, caller.project, bound)
                written = True
    except BaseException as error:
        if written and _committed_name(caller.project, caller.row_id) == name:
            raise  # committed: the join stands
        if written:  # the commit failed after `bound`: take it back
            with contextlib.suppress(Refusal):
                outside_rows.write_bound(folder, caller.row_id, caller.project, None)
        if holder is not None and cleared is not None:  # the takeover undone: the holder's `bound` back
            with contextlib.suppress(Refusal):
                outside_rows.write_bound(folder, holder['sessionId'], caller.project, cleared)
        if not isinstance(error, NameBound):
            drop_tree(caller.project, role, made)
        raise
    if holder is not None:
        wake_file.drop_wake(folder, holder['sessionId'])  # after the takeover's commit, its runtime ended
    return tree, picked


def _add_checks(taken: bool, name: str, kept: Collection[str], coordinator_present: bool) -> None:
    """An unlisted role's add, on the read (plan review I2): the intent matched, then external add's own rules (not
    run-shaped, NAMES_MAX), then a coordinator to tell. Refused -> nothing written, no tree."""
    if not taken:
        raise Refusal(ADD_REFUSED)
    _list_rules(name, kept)
    if not coordinator_present:
        raise Refusal(PI_NO_COORDINATOR)


def _list_rules(name: str, kept: Collection[str]) -> None:
    """External add's own rules for a new name: not run-shaped, the list not full. Shared by the add and by a plain
    join of an unlisted role, which offers the add (exit 4) only when these pass."""
    if RUN_SHAPED.fullmatch(name[len(outside.PI.name_prefix):]):
        raise Refusal(PI_RUN_SHAPED.format(name=name))
    if len(kept) >= NAMES_MAX:
        raise Refusal(NAMES_FULL.format(most=NAMES_MAX))


def known_roles(conn: store.Connection | None, listed: Collection[str]) -> list[str]:
    """The `pi:<role>` names a Pi chat may join: the project's roles (role_bindings, role_members: the truth, j614 S2b)
    and the externals list (a name `external add` kept before its first join). No database: none."""
    if conn is None:
        return []
    with store.classified(conn.path):
        found = {row[0] for row in conn.execute('SELECT role FROM role_bindings UNION SELECT role FROM role_members')}
    named = {outside.PI.name_prefix + role for role in found if isinstance(role, str)
             and pi_roles.ROLE_PATTERN.fullmatch(role)}
    return sorted(named | {name for name in listed if name.startswith(outside.PI.name_prefix)})


def take_seat(conn: store.Connection, role: str, name: str, row: str, seat: roles.Binding | None, stamp: str) -> None:
    """In the join's write, after the row write (its sessions key exists): the Pi row a member of `role` and the seat
    its own, compare-and-set on `seat` (read in this transaction: SeatChanged rolls the join back). A Pi holder before
    it (a successor's takeover) marked left; another tool's (its process gone: pi_seat.read) stays a member, as after
    role claim. Already the holder: the member row refreshed, no move, no log line."""
    roles.add_member(conn, pi_roles.pi_member(role, row, store.key_of(conn, row), name, stamp, JOINED_HOW))
    before = seat.holder if seat is not None else None
    if before == row:
        return
    try:
        revision = roles.move_seat(conn, role, seat.revision if seat is not None else None, holder=row,
                                   reserved_for=None, fence_hash=None, claim_tip=None, since=stamp)
    except roles.SeatChanged:
        raise Refusal(SEAT_CHANGED.format(role=role)) from None
    if pi_seat.is_pi(before):
        roles.set_left(conn, role, before, stamp)
    roles.log(conn, stamp, role, revision, row, 'takeover' if before is not None else 'claim',
              {'from': before, 'to': row, 'how': 'pi session join',
               **({'holderGone': True} if before is not None and not pi_seat.is_pi(before) else {})})


def release_seat(conn: store.Connection, role: str, row: str, stamp: str, how: str = 'pi session leave') -> None:
    """Leave (sessions_outside.run_leave) and `external release` (sessions_external.run_release), in their write: the seat vacant when this Pi row holds it, the member left."""
    seat = roles.binding(conn, role)
    if seat is not None and seat.holder == row:
        revision = roles.move_seat(conn, role, seat.revision, holder=None, reserved_for=None, fence_hash=None,
                                   claim_tip=None, since=stamp)
        roles.log(conn, stamp, role, revision, row, 'release', {'from': row, 'to': None, 'how': how})
    if roles.member(conn, role, row) is not None:
        roles.set_left(conn, role, row, stamp)


def _add_external(conn: store.Connection, name: str, kept: Collection[str], stamp: str) -> Coordinator:
    """The add in the join's write transaction: NAMES_MAX and the coordinator checked again, then the name kept
    (external add's insert). Returns the coordinator, for the notice; a refusal rolls the whole join back."""
    if len(kept) >= NAMES_MAX:
        raise Refusal(NAMES_FULL.format(most=NAMES_MAX))
    data = store.read_coordinator(conn)
    coordinator = _coordinator_from(data) if data is not None else None
    if coordinator is None:
        raise Refusal(PI_NO_COORDINATOR)
    store.add_external(conn, name, stamp)
    return coordinator


def _queue_notice(conn: store.Connection, coordinator: Coordinator, payloads: list[dict], caller: outside.OutsideCaller,
                  name: str, stamp: str) -> None:
    """The coordinator's backlog item naming the add (spec: the detection control), from this row, keyed by the
    coordinator's conversation id as read_coordinator keys its queue (plan review I3)."""
    holder = outside._own_payload(payloads, coordinator.holder) or {}
    found = holder.get('name')
    owner_name = found if isinstance(found, str) and found else 'coordinator'
    store.queue_work(conn, coordinator.holder, owner_name, store.key_of(conn, caller.row_id), caller.row_id, name,
                     ADD_TITLE.format(name=name), ADD_NOTICE.format(name=name, project=caller.project.name), stamp)


def _committed_name(project: Path, row: str) -> str | None:
    """The row's name as the database holds it now; None when unnamed, or unreadable (a failed commit, likelier)."""
    try:
        with _reading(project) as conn:
            own = outside._own_payload(store.read_sessions(conn) if conn is not None else [], row) or {}
    except Exception:  # noqa: BLE001 -- unreadable now: the caller undoes, as for a failed commit
        return None
    name = own.get('name')
    return name if isinstance(name, str) else None


@contextlib.contextmanager
def bound_cleared(folder: Path, row: str, project: Path) -> Iterator[None]:
    """Leave and release (R5, T2b-M3, T4b-M1), inside their write transaction: the row's `bound` removed under the core
    lock (refused -> nothing changed), then the body (the row write and what follows it); the body failing -> `bound`
    put back, best effort. A commit failing at the command's end (sessions_files._finish) is not seen here: accepted,
    rare; the row stays named with `bound` gone until leave runs again."""
    before = outside_rows.row_state(folder, row, project).bound
    outside_rows.write_bound(folder, row, project, None)
    try:
        yield
    except BaseException:
        if before is not None:
            with contextlib.suppress(Refusal):
                outside_rows.write_bound(folder, row, project, before)
        raise


def drop_stale_bound(caller: outside.OutsideCaller, now: datetime) -> str | None:
    """Review M7: a row unnamed in the database whose state still holds a complete `bound` for a seat it does not hold
    (the 23 -> 24 upgrade's drop met a held state lock): `bound` dropped, under that role's join lock (a join under way
    holds it and writes `bound` before its commit: skipped then) and the state lock. Leave and join call it for an
    unnamed caller. The name dropped; None: nothing to heal, or skipped."""
    if caller.name is not None:
        return None
    folder = outside._state_of(caller)
    bound = outside_rows.row_state(folder, caller.row_id, caller.project).bound
    if bound is None or not bound.tree or not bound.name.startswith(pi_roles.PI_NAME_PREFIX):
        return None
    role = bound.name[len(pi_roles.PI_NAME_PREFIX):]
    try:
        with pid_lock(join_lock_file(folder, caller.project, role), now, JOIN_WAIT_SECONDS, JOIN_BUSY):
            with _reading(caller.project) as conn:
                if conn is None:
                    return None
                own = outside._own_payload(store.read_sessions(conn), caller.row_id) or {}
                seat = roles.binding(conn, role)
            if own.get('name') is not None or (seat is not None and seat.holder == caller.row_id):
                return None
            dropped = outside_rows.write_bound(folder, caller.row_id, caller.project, None,
                                               check=lambda state: state.bound == bound)
    except Refusal:
        return None  # a join under way, or the state lock held: left for the next leave or join
    return bound.name if dropped else None


# -- the row's own worktree ------------------------------------------------------------------------------------------


def _git(folder: Path, *args: str, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(['git', '-C', str(folder), *args], capture_output=True, text=True, encoding='utf-8',
                              errors='replace', stdin=subprocess.DEVNULL, timeout=TREE_GIT_SECONDS,
                              env={**os.environ, **(env or {}), 'GIT_TERMINAL_PROMPT': '0'},
                              creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except (OSError, subprocess.TimeoutExpired) as error:
        return subprocess.CompletedProcess(args, 1, '', str(error))


def _same(one: Path, other: str) -> bool:
    return os.path.normcase(os.path.realpath(one)) == os.path.normcase(os.path.realpath(other))


def make_tree(project: Path, role: str, made: list[str] | None = None) -> Path:
    """The row's own worktree (spec D3 [I5]): <repository top>/.claude/worktrees/pi-<role> on branch pi/<role>. One
    there on that branch, unlocked, its folder present: kept (locked or folder gone: refused, as the hook,
    hooks/worktree-create.py). A lone branch: attached. Else the branch made from the main tree's HEAD. A new tree
    passes sessions_room.check_room first (cap, floor: sessions_pi_clone's parity-tested copies of the hook's);
    LFS files stay pointers. `made` gains 'tree' and 'branch' for what this call created (drop_tree removes them)."""
    top_run = _git(project, 'rev-parse', '--show-toplevel')
    if top_run.returncode != 0 or not top_run.stdout.strip():
        raise Refusal(TREE_GIT_FAILED.format(tree=project.as_posix(), step='rev-parse', error=top_run.stderr.strip()))
    top = Path(top_run.stdout.strip())
    tree, branch = top / '.claude' / 'worktrees' / outside.PI_TREE.format(role=role), outside.PI_BRANCH.format(role=role)
    listed = _git(top, 'worktree', 'list', '--porcelain')
    blocks = _blocks(listed.stdout) if listed.returncode == 0 else []
    here = next((block for block in blocks if _same(tree, _unquote(block.get('worktree', '')))), None)
    if here is not None:
        if 'locked' in here:  # git locks `initializing` during add and leaves it when the add is killed
            raise Refusal(TREE_LOCKED.format(tree=tree.as_posix(), reason=here['locked'] or 'no reason'))
        if here.get('branch') != f'refs/heads/{branch}':
            raise Refusal(TREE_TAKEN.format(tree=tree.as_posix(), branch=branch))
        if not tree.is_dir():
            raise Refusal(TREE_GONE.format(tree=tree.as_posix()))
        return tree
    if tree.exists():
        raise Refusal(TREE_TAKEN.format(tree=tree.as_posix(), branch=branch))
    elsewhere = next((block for block in blocks if block.get('branch') == f'refs/heads/{branch}'), None)
    if elsewhere is not None:
        raise Refusal(BRANCH_ELSEWHERE.format(branch=branch, where=_unquote(elsewhere.get('worktree', '')),
                                              tree=tree.as_posix()))
    lone = _git(top, 'rev-parse', '--verify', '--quiet', f'refs/heads/{branch}').returncode == 0
    refused = sessions_room.check_room(str(top), f'refs/heads/{branch}' if lone else 'HEAD', MAX_TREE_MB, MIN_FREE_GB,
                                       TREE_FIX, shutil.disk_usage)
    if refused is not None:
        raise Refusal(refused)
    added = _git(top, 'worktree', 'add', *([str(tree), branch] if lone else ['-b', branch, str(tree), 'HEAD']),
                 env=SKIP_LFS)
    tried = ['tree'] + ([] if lone else ['branch'])
    if added.returncode != 0:
        drop_tree(project, role, tried)  # a half-made tree or branch
        raise Refusal(TREE_GIT_FAILED.format(tree=tree.as_posix(), step='worktree add', error=added.stderr.strip()))
    if made is not None:
        made += tried
    return tree


def drop_tree(project: Path, role: str, made: list[str]) -> None:
    """Remove what make_tree made ('tree', 'branch'), best effort: a join that failed after it leaves nothing. Called
    under the role's join lock only, so the tree is this join's: `--force` twice removes it even locked (an add
    stopped part way)."""
    if not made:
        return
    top_run = _git(project, 'rev-parse', '--show-toplevel')
    top = Path(top_run.stdout.strip()) if top_run.returncode == 0 and top_run.stdout.strip() else project
    tree = top / '.claude' / 'worktrees' / outside.PI_TREE.format(role=role)
    if 'tree' in made:
        _git(top, 'worktree', 'remove', '--force', '--force', str(tree))
        with contextlib.suppress(OSError):
            shutil.rmtree(tree)
        _git(top, 'worktree', 'prune')
    if 'branch' in made:
        _git(top, 'branch', '-D', outside.PI_BRANCH.format(role=role))


def add_session_parser(verbs: argparse._SubParsersAction) -> None:
    """`pi session` and its verbs, under `pi`."""
    session = verbs.add_parser('session', help="from a Pi session: its row on this project's board")
    words = session.add_subparsers(dest='verb', required=True)
    joining = words.add_parser('join', help='take a role the coordinator added (external add pi:ROLE); makes the '
                                            "session's own tree; prints the briefing")
    joining.add_argument('--role', required=True, help='the role: lowercase letters, digits and hyphens')
    joining.add_argument('--add', action='store_true', help="Sinter's extension, after /sinter-join is confirmed in the "
                                                            'Pi terminal: add the role when unlisted (nonce on stdin)')
    words.add_parser('leave', help='give the name back; refused while the row owns open jobs')
    listing = words.add_parser('roles', help="Sinter's extension, for /sinter-join with no role: one JSON line, the "
                                             'role to retake, the free roles, the held ones')
    listing.add_argument('--previous', help="Pi's previous session file after /new, fork or resume")
    status = words.add_parser('status', help='what this session is doing, or what it is stuck on')
    status.add_argument('--doing', help='what this session is doing, one line')
    status.add_argument('--stuck', help='what blocks it, or its question, one line')
    status.add_argument('--on', help='with --stuck: user, blocked or a session')
    reading = words.add_parser('inbox', help="this session's messages and jobs")
    reading.add_argument('--peek', action='store_true', help='leave the messages unread')
    going = words.add_parser('go', help='before a job: go or stop')
    going.add_argument('--entry', required=True, help='the job: j<id>')
    finishing = words.add_parser('done', help='close a job this session started')
    finishing.add_argument('job', help='the job: j<id>')
    finishing.add_argument('--note-file', help='a file holding the report')
    sending = words.add_parser('send', help="file work for another session; it waits for the coordinator's clear")
    sending.add_argument('--to', required=True, help='the session: its name (a Claude session or a joined row)')
    sending.add_argument('--text-file', required=True, help='a file holding the work')
    leasing = words.add_parser('lease', help="Sinter's extension: keep the on-demand local model server this Pi "
                                             'process uses up while it runs')
    leasing.add_argument('--provider', required=True, help="the provider of Pi's model now")
    billing = words.add_parser('billing', help="Sinter's extension: record how this Pi session's provider bills")
    billing.add_argument('--provider', required=True, help="the provider of Pi's model now")
