"""Push fence (j508 spec D7): the push power's check the git pre-push hook runs before any scan, read-only. Home of
the role table, the power refusal text and the power rule fence_rule (sessions_role imports
them; its role_check runs fence_rule: one source), and the push rights beyond the seat (j719: push roles, grants)
with their settings readers. Stdlib plus git_start, role_identity and push_range only, no sessions import: the hook loads it
through privacy_hooks.py or prepush_scan.py."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeVar

import git_start
import role_identity as identity
from push_range import AS_SENT

ROLE_POWERS = {'coordinator': ('push', 'grant', 'queue', 'land', 'publish')}  # one place; docs name it
NOT_YOURS = 'You may read and discuss only (role show {role}). Ask the user if you think you should hold it.'
POWER_REFUSED = '{role} is held by {member} ({harness}) since {time}. ' + NOT_YOURS
# NOT_YOURS from the hook to any Codex chat while a Codex chat holds the seat: true for the holder and for the others
MAYBE_YOURS = ('If that is this chat, the seat is still yours: this push is not one a Codex chat makes, '
               '`sessions.py push-main` is. If it is another chat, you may read and discuss only (role show {role}).')
NESTED_REFUSED = ('This Claude Code counts as a worker and holds no role: it was started from a Codex or Pi chat, or by a '
                  'node program Sinter cannot identify. The holder acts from a Claude Code window started outside those.')
ROLE_FENCE_DB_SECONDS = 5  # a writer's lock waited for, per read
HOT_JOURNAL_LINE = 'The role store has an unfinished write: run any sessions.py command, then push again.'
UNREADABLE_LINE = 'Push refused: cannot read role holder.'
UNREADABLE_CAUSE = 'Cause: {kind}.'  # the error's class only: its message may hold a path or identity value (D20)
PUSH = 'push'
SEAT_PROOF_POWERS = frozenset({'grant', 'queue'})  # never push, land or publish: those ask the holder's own proof
# Push rights beyond the coordinator seat (j719 D1, D2): settings rows the hook reads by plain SQL; bad value = none.
PUSH_ROLES_KEY = 'push_roles'  # JSON list of role names whose seat holder may push
PUSH_GRANTS_KEY = 'push_grants'  # JSON list of grant rows (Grant's fields)
PUSH_GRANT_MINUTES = 60  # a grant's life from its making
# j728 W2: the owner's way back. JSON list of roles whose fence is off (`role fence <role> off`, console proof): each
# reads as unbound (no check); row, revision and notes kept. Bad value = none off (fail closed).
ROLE_FENCE_OFF_KEY = 'role_fence_off'
ROLE_PREFIX = 'role:'  # a grant to a seat's holder at push time
GRANT_REF = 'refs/heads/main'  # the one ref a grant lets through
GRANT_REMOTE = 'origin'  # the one remote a grant lets through
GRANT_BASIS = 'on grant {id}'
CHAT_REFS = (GRANT_REF, 'refs/heads/good')  # what the seat's Codex chat may push, to GRANT_REMOTE
CHAT_BASIS = 'as {role} holder (a Codex chat, its own process seen)'
OWNER_BASIS = "on the owner's proof"
GRANT_ID = re.compile(r'g[0-9]+')
GRANT_BASIS_ID = re.compile(r'on grant (g[0-9]+)')
FULL_SHA = re.compile(r'[0-9a-f]{40}')
ZERO_SHA = '0' * 40  # a pre-push line's sha for a deleted (local) or new (remote) ref
ANCESTRY_SECONDS = 10  # git merge-base waited for, per pushed ref
# j727 D5b: a store newer than this code (a rollback left it) may hold rows this code would ignore, so powers fail
# closed. The known schema = sessions_store.SCHEMA_VERSION, read from the sibling file's bytes (no sessions import).
STORE_SOURCE = 'sessions_store.py'
SCHEMA_LINE = re.compile(rb'^SCHEMA_VERSION = ([0-9]+)', re.M)
STORE_NEWER = ('Refused: this project\'s session store is newer than this Sinter (schema {found}, it knows {known}); '
               'a rollback left it so. Install Sinter again, or restore the store: python sinter.py restore-stores.')
SCHEMA_UNKNOWN = ('Refused: cannot read the store schema this Sinter knows ({source} beside role_fence.py). '
                  'Install Sinter again.')

# j728 D2: git under VS Code (Source Control) has no console for the owner's code: refused at once with this line.
EDITOR_GIT_LINE = 'Push from a plain PowerShell window: it asks your 4-letter code.'
EDITOR_EXES = ('code', 'code - insiders')  # VS Code's exe names, lower case, no .exe

Walk = list[identity.Proc] | None
Read = TypeVar('Read')


@dataclass(frozen=True)
class Grant:
    """One push grant (j719 D2): `to_kind` 'session' (`to` = a sessions.id row) or 'role' (`to` = a role name)."""
    id: str
    to_kind: str
    to: str
    sha: str
    ref: str
    at: str
    expires: str
    used: str | None


@dataclass(frozen=True)
class PushUpdate:
    """One ref a push updates: the sha sent, the remote ref, its sha there now (ZERO_SHA: new)."""
    local_sha: str
    remote_ref: str
    remote_sha: str


@dataclass(frozen=True)
class Push:
    """What a push sends, for a grant or a Codex chat's proof: the remote's name, every ref update (no deletes) and
    `verified`, asked only of an update whose ref and remote already fit (a grant's sha too): the target URL is
    origin's and the update a fast-forward."""
    remote: str
    updates: tuple[PushUpdate, ...]
    verified: Callable[[PushUpdate], bool]


def role_of(power: str) -> str:
    """The role holding `power`; KeyError when none does (sessions_role.role_of words it for the user)."""
    found = [role for role, powers in ROLE_POWERS.items() if power in powers]
    if not found:
        raise KeyError(power)
    return found[0]


def _harness(conn: sqlite3.Connection, role: str, member: str) -> str | None:
    found = conn.execute('SELECT harness FROM role_members WHERE role = ? AND member_id = ?', (role, member)).fetchone()
    return found[0] if found is not None else None


def _joined(conn: sqlite3.Connection, role: str, member: str) -> bool:
    """`member` is in `role` and has not left (j728 D1: a member who left lands as a non-member)."""
    return conn.execute('SELECT 1 FROM role_members WHERE role = ? AND member_id = ? AND left_at IS NULL',
                        (role, member)).fetchone() is not None


def _session_rows(caller: identity.Caller) -> set[str]:
    return {str(row) for row in caller.session_rows} if caller.how in ('env', 'bridge') else set()


def holder_proof(caller: identity.Caller, holder: str | None) -> bool:
    """The one holder proof (power rule and release): the caller's own session row is the seat's holder. A display form
    or no seat proves nothing; nor does a stored fence_hash, whose token no version hands out any more."""
    return not identity.nested_claude(caller) and holder is not None and holder in _session_rows(caller)


def chat_proof(conn: sqlite3.Connection, env: Mapping[str, str], walk: Walk, role: str) -> bool:
    """The calling Codex chat holds `role`'s seat now: its own process above (identity.codex_how WALK, no weaker proof),
    its thread's member row, that chat's active member of the role, the binding's holder. Plain SQL, reads only. An
    older store without those tables, a busy one, any error: no."""
    try:
        thread = env.get(identity.CODEX_THREAD_ENV) or ''
        if not thread.strip() or identity.codex_how(env, walk, identity.resolve(env, Path(), walk, None)) != identity.WALK:
            return False
        return conn.execute(
            'SELECT 1 FROM chat_members AS chat '
            'JOIN role_members AS member ON member.chat_member = chat.member_id AND member.harness = chat.harness '
            'JOIN role_bindings AS seat ON seat.role = member.role AND seat.holder = member.member_id '
            "WHERE chat.thread_hash = ? AND chat.state = 'member' AND chat.harness = 'codex' "
            'AND member.role = ? AND member.left_at IS NULL',
            (hashlib.sha256(thread.encode('utf-8')).hexdigest(), role)).fetchone() is not None
    except Exception:  # noqa: BLE001 - whatever failed proves nothing
        return False


def unbound_basis(role: str) -> str:
    """The allowed basis when `role` has no seat yet: no check runs (j719 D2, coordinator's wording)."""
    return f'{role} seat vacant (role show {role}): role check off'


def fence_off_basis(role: str) -> str:
    """The allowed basis when the owner switched `role`'s fence off (j728 W2)."""
    return f'{role} fence off by the owner (role show {role}): role check off'


def known_schema() -> int | None:
    """SCHEMA_VERSION of the sessions_store.py beside this file; None when missing or unreadable."""
    try:
        found = SCHEMA_LINE.search(Path(__file__).with_name(STORE_SOURCE).read_bytes())
    except OSError:
        return None
    return int(found.group(1)) if found else None


def store_newer(conn: sqlite3.Connection) -> str | None:
    """The refusal when the store's user_version is above the schema this code knows (or that is unreadable)."""
    known = known_schema()
    if known is None:
        return SCHEMA_UNKNOWN.format(source=STORE_SOURCE)
    found = conn.execute('PRAGMA user_version').fetchone()[0]
    return STORE_NEWER.format(found=found, known=known) if found > known else None


def fence_rule(power: str, caller: identity.Caller, conn: sqlite3.Connection,
               owner: Callable[[], bool], push: Push | None = None,
               basis: list[str] | None = None, seat_proof: str | None = None) -> str | None:
    """The power rule (spec D7), every power: None = allowed, else the refusal line. Plain sqlite3 errors (the
    pre-push hook reads them; sessions_role.role_check wraps it for the store's). Owner proof asked last (it waits on
    the console). Push only (j719): a push role's holder, then a live grant matching `push` (None: grants never
    apply), before owner proof and the nested line. `basis`: gets the allowed basis appended (push-main prints it).
    `seat_proof`: how a Codex chat was proven the seat's own; it opens SEAT_PROOF_POWERS alone."""
    said = basis if basis is not None else []
    role = role_of(power)
    newer = store_newer(conn)
    if newer is not None:
        if owner():
            said.append(OWNER_BASIS)
            return None
        return newer
    seat = conn.execute('SELECT holder, since FROM role_bindings WHERE role = ?', (role,)).fetchone()
    if seat is None:
        said.append(unbound_basis(role))
        return None
    if role in fence_off(conn):  # j728 W2: below the store-newer refusal, which an off fence never lifts
        said.append(fence_off_basis(role))
        return None
    holder, since = seat
    if holder_proof(caller, holder):
        said.append(f'as {role} holder')
        return None
    if seat_proof is not None and power in SEAT_PROOF_POWERS and not identity.nested_claude(caller):
        said.append(f'as {role} holder ({seat_proof})')
        return None
    extra = push_basis(caller, conn, push) if power == PUSH else None
    if extra is not None:
        said.append(extra)
        return None
    rows = _session_rows(caller)
    if power == 'land' and rows and not any(_joined(conn, role, row) for row in rows):
        said.append(f'not a {role} member')
        return None
    if owner():
        said.append(OWNER_BASIS)
        return None
    if identity.nested_claude(caller):
        return NESTED_REFUSED
    harness = _harness(conn, role, holder) if holder else None
    return POWER_REFUSED.format(role=role, member=holder or 'nobody', harness=harness or 'vacant', time=since)


def utc_stamp(moment: datetime) -> str:
    """A grant's `at` / `expires` / `used` as stored: ISO, UTC, seconds (j719 D2)."""
    return moment.astimezone(timezone.utc).isoformat(timespec='seconds')


def moment_of(text: object) -> datetime | None:
    """A stored stamp with its offset as an aware datetime; anything else None."""
    try:
        found = datetime.fromisoformat(text) if isinstance(text, str) else None
    except ValueError:
        return None
    return found if found is not None and found.tzinfo is not None else None


def grant_live(grant: Grant, now: datetime | None = None) -> bool:
    """The one expiry compare hook, push-main and push-rights share: unused, and `now` (UTC clock) before its expiry.
    An expiry that will not parse is never live."""
    expires = moment_of(grant.expires)
    moment = now if now is not None else datetime.now(timezone.utc)
    return grant.used is None and expires is not None and moment < expires


def setting_value(conn: sqlite3.Connection, key: str) -> object:
    """settings[key] parsed from JSON; no table, no row or bad JSON -> None. Plain SQL: the hook's read-only
    connection and the store's alike."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'settings'").fetchone() is None:
        return None
    row = conn.execute('SELECT value FROM settings WHERE key = ?', (key,)).fetchone()
    try:
        return json.loads(row[0]) if row is not None else None
    except (TypeError, ValueError, RecursionError):
        return None


def push_roles(conn: sqlite3.Connection) -> list[str]:
    """The roles listed as push roles (j719 D1), in order, each once; a malformed value lists none."""
    value = setting_value(conn, PUSH_ROLES_KEY)
    found: list[str] = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, str) and item and item not in found:
            found.append(item)
    return found


def fence_off(conn: sqlite3.Connection) -> list[str]:
    """The roles whose fence the owner switched off (j728 W2), in order, each once; a malformed value (not a list,
    or any item not a non-empty string) lists none: the fence stays on."""
    value = setting_value(conn, ROLE_FENCE_OFF_KEY)
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        return []
    return list(dict.fromkeys(value))


def push_grants(conn: sqlite3.Connection) -> list[Grant]:
    """Every well-formed grant row (j719 D2), in stored order; a malformed row or value is skipped (grants nothing)."""
    value = setting_value(conn, PUSH_GRANTS_KEY)
    found = []
    for row in value if isinstance(value, list) else []:
        if not isinstance(row, dict):
            continue
        texts = [row.get(name) for name in ('id', 'to_kind', 'to', 'sha', 'ref', 'at', 'expires')]
        used = row.get('used')
        if not all(isinstance(item, str) for item in texts) or not (used is None or isinstance(used, str)):
            continue
        grant_id, to_kind, to, sha, ref, at, expires = (str(item) for item in texts)
        grant = Grant(grant_id, to_kind, to, sha, ref, at, expires, used)
        if (GRANT_ID.fullmatch(grant.id) and grant.to_kind in ('session', 'role') and FULL_SHA.fullmatch(grant.sha)
                and grant.ref == GRANT_REF and moment_of(grant.expires) is not None):
            found.append(grant)
    return found


def file_config_env() -> dict[str, str]:
    """This process's env without command-line git config (RR-F1): `git -c remote.origin.pushurl=X push` hands the
    hook GIT_CONFIG_PARAMETERS / GIT_CONFIG_COUNT, which would make the asked URL agree with git's. Files only."""
    return {key: value for key, value in os.environ.items()
            if not key.upper().startswith(('GIT_CONFIG_PARAMETERS', 'GIT_CONFIG_COUNT', 'GIT_CONFIG_KEY_',
                                           'GIT_CONFIG_VALUE_'))}


def is_ancestor(root: Path, older: str, newer: str) -> bool:
    """`older` is an ancestor of `newer` in `root`'s repository (read-only `git merge-base --is-ancestor`); any error
    or a hang past ANCESTRY_SECONDS -> False (no grant)."""
    try:
        ran = git_start.git(root, 'merge-base', '--is-ancestor', older, newer, seconds=ANCESTRY_SECONDS,
                            env={**file_config_env(), **AS_SENT})
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return ran.returncode == 0


def origin_push_url(root: Path) -> str | None:
    """`git remote get-url --push origin` in `root` (read-only, `own`: the folder being pushed); any error or hang ->
    None."""
    try:
        ran = git_start.git(root, 'remote', 'get-url', '--push', GRANT_REMOTE, seconds=ANCESTRY_SECONDS,
                            env=file_config_env(), own=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return ran.stdout.decode('utf-8', 'surrogateescape').strip() or None if ran.returncode == 0 else None


def _hook_verified(root: Path, url: str | None) -> Callable[[PushUpdate], bool]:
    """The hook's Push.verified: git's URL is origin's push URL (asked once), the update a fast-forward."""
    known: list[bool] = []

    def verified(update: PushUpdate) -> bool:
        if not known:
            known.append(url is not None and url == origin_push_url(root))
        return known[0] and (update.remote_sha == ZERO_SHA or is_ancestor(root, update.remote_sha, update.local_sha))
    return verified


def push_of(lines: list[str] | None, remote: str | None, root: Path, url: str | None = None) -> Push | None:
    """git's pre-push input (`<local ref> <local sha> <remote ref> <remote sha>` lines) as a Push, git asked only
    later (Push.verified); None (grants never apply) when no lines or remote were passed, none is left, one is
    malformed, or any line deletes a ref."""
    if lines is None or remote is None:
        return None
    updates = []
    for line in lines:
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 4:
            return None
        local, remote_ref, remote_sha = parts[1].lower(), parts[2], parts[3].lower()
        if not (FULL_SHA.fullmatch(local) and FULL_SHA.fullmatch(remote_sha)) or local == ZERO_SHA:
            return None
        updates.append(PushUpdate(local, remote_ref, remote_sha))
    return Push(remote, tuple(updates), _hook_verified(root, url)) if updates else None


def _seat_proven(caller: identity.Caller, conn: sqlite3.Connection, role: str) -> bool:
    seat = conn.execute('SELECT holder FROM role_bindings WHERE role = ?', (role,)).fetchone()
    return seat is not None and holder_proof(caller, seat[0])


def _matches(grant: Grant, push: Push) -> bool:
    """j719 D2's apply rule: origin, at least one update, each the grant's sha onto the grant's ref; then (git asked
    only now) origin's URL and a fast-forward."""
    return (push.remote == GRANT_REMOTE and bool(push.updates)
            and all(update.local_sha == grant.sha and update.remote_ref == grant.ref for update in push.updates)
            and all(push.verified(update) for update in push.updates))


def proven_grant(caller: identity.Caller, conn: sqlite3.Connection, push: Push | None,
                 now: datetime | None = None) -> Grant | None:
    """The first live grant the caller proves its `to` for (its own session row, or holder_proof on the `role:`
    seat) that matches `push`; None when `push` is unknown or nothing matches."""
    if push is None or identity.nested_claude(caller):
        return None
    rows = _session_rows(caller)
    for grant in push_grants(conn):
        if not grant_live(grant, now) or not _matches(grant, push):
            continue
        if grant.to_kind == 'session' and grant.to in rows or (
                grant.to_kind == 'role' and _seat_proven(caller, conn, grant.to)):
            return grant
    return None


def push_basis(caller: identity.Caller, conn: sqlite3.Connection,
               push: Push | None) -> str | None:
    """Push power beyond the coordinator seat (j719 D1, D2): 'as <role> holder' for a push role's seat holder,
    GRANT_BASIS for a proven live grant matching `push`; None: neither."""
    coordinator = role_of(PUSH)
    for role in push_roles(conn):
        if role != coordinator and _seat_proven(caller, conn, role):
            return f'as {role} holder'
    grant = proven_grant(caller, conn, push)
    return GRANT_BASIS.format(id=grant.id) if grant is not None else None


def _fits_a_chat(push: Push | None) -> bool:
    """The one shape a Codex chat's proof lets through, each line of the push: main or good, there already, onto origin;
    then (git asked only now) origin's URL and a fast-forward. No lines, one unreadable or a deletion: no Push, no."""
    return (push is not None and push.remote == GRANT_REMOTE and bool(push.updates)
            and all(update.remote_ref in CHAT_REFS and update.remote_sha != ZERO_SHA for update in push.updates)
            and all(push.verified(update) for update in push.updates))


def _chat_pushes(db: Path, env: Mapping[str, str], walk: Walk, push: Push | None) -> bool:
    """The seat's own Codex chat, in the one shape open to it. The seat alone counts, never a push role or a grant.
    git answers before the read, outside the db's lock; the seat is asked last."""
    if walk is None or not any(identity.marker(proc) == 'codex' for proc in walk) or not _fits_a_chat(push):
        return False
    role = role_of(PUSH)
    return _read(db, lambda conn: store_newer(conn) is None and _bound(conn, role) and chat_proof(conn, env, walk, role))


class _LazyConsole:
    """The console opened only when owner_at_console asks the code (never for a chat or a holder's push)."""

    def __init__(self, factory: Callable[[], identity.Console | None]) -> None:
        self.factory = factory

    def ask(self, prompt: str, seconds: int) -> str | None:
        console = self.factory()
        return None if console is None else console.ask(prompt, seconds)


def _read(db: Path, read: Callable[[sqlite3.Connection], Read]) -> Read:
    """`read` in one read transaction on identity.open_read_only's connection, closed after."""
    conn = identity.open_read_only(db, ROLE_FENCE_DB_SECONDS)
    try:
        conn.execute('BEGIN')
        return read(conn)
    finally:
        conn.close()


def unreadable(error: BaseException) -> str:
    """UNREADABLE_LINE, then the cause's class on its own line (diagnosis without the message)."""
    return f'{UNREADABLE_LINE}\n{UNREADABLE_CAUSE.format(kind=type(error).__name__)}'


def _hot_journal(error: sqlite3.Error, db: Path) -> bool:
    """A killed writer's journal a read-only open cannot roll back (probe 2026-12-14: SQLITE_READONLY_ROLLBACK). By
    the error's text and the journal file, never sqlite_errorcode: Python 3.10, the floor, has none."""
    return 'readonly' in str(error).lower() and Path(f'{os.path.abspath(db)}-journal').is_file()


def _bound(conn: sqlite3.Connection, role: str) -> bool:
    """The role's binding row is there and its fence is on (role tables absent: an older schema, not adopted; fence
    off by the owner, j728 W2: read as unbound)."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'role_bindings'").fetchone() is None:
        return False
    if conn.execute('SELECT 1 FROM role_bindings WHERE role = ?', (role,)).fetchone() is None:
        return False
    return role not in fence_off(conn)


def editor_git(env: Mapping[str, str], walk: Walk) -> bool:
    """j728 D2: a person's git run by VS Code itself (Source Control): a git row whose parent row is VS Code's exe,
    no harness marker in the walk and no harness env. Such a git has no console the owner can type into; that cannot
    be told without opening one, so this keys on the parent's name (an integrated terminal's git has the shell as
    parent: not matched). Read only to word a refusal and skip the wait; never allows anything."""
    if walk is None or any(identity.marker(proc) is not None for proc in walk) or identity._harness_env(env):
        return False
    return any(identity._short_name(proc.name) == 'git' and identity._short_name(parent.name) in EDITOR_EXES
               for proc, parent in zip(walk, walk[1:]))


def _worded_for_codex(refusal: str | None, walk: Walk) -> str | None:
    """The same refusal, MAYBE_YOURS in it for a Codex chat under a Codex holder. The proof is not asked again, so the
    words hold for each such chat."""
    others = NOT_YOURS.format(role=role_of(PUSH))
    if (refusal is None or ' (codex) since ' not in refusal or not refusal.endswith(others)
            or not any(identity.marker(proc) == 'codex' for proc in walk or ())):
        return refusal
    return refusal.removesuffix(others) + MAYBE_YOURS.format(role=role_of(PUSH))


def _editor_refusal(refusal: str) -> str:
    return f'{refusal}\n{EDITOR_GIT_LINE}'


def _refusal(cwd: Path, env: Mapping[str, str], walk_of: Callable[[], Walk],
             console: Callable[[], identity.Console | None],
             push_reader: Callable[[], Push | None] = lambda: None) -> str | None:
    """push_refusal with the walk and the push (git's ancestry asks) read only once the db holds a binding: a project
    not adopted never reads the process chain. Each read holds the db's shared lock only for itself (never across the
    walk, git or the console)."""
    try:
        db = identity.project_db(cwd)
    except identity.ProjectUnknown:
        return UNREADABLE_LINE
    if db is None or not db.is_file():
        return None
    role = role_of(PUSH)
    asked: list[bool] = []

    def deferred() -> bool:
        asked.append(True)
        return False

    def ruled(conn: sqlite3.Connection) -> str | None:
        if not _bound(conn, role):  # first read takes the shared lock: resolve's reads never wait alone
            return None
        return fence_rule(PUSH, identity.resolve(env, identity.project_main(db), walk, conn), conn, deferred,
                          push)
    try:
        newer, bound = _read(db, lambda conn: (store_newer(conn), _bound(conn, role)))
        if newer is not None:  # j727 D5b: bound or not, a store newer than this code refuses (owner proof only)
            walk = walk_of()
            if editor_git(env, walk):  # j728 D2: no console to ask: refused at once, never opened
                return _editor_refusal(newer)
            return None if identity.owner_at_console(env, walk, _LazyConsole(console), f'use {PUSH}') else newer
        if not bound:
            return None
        walk = walk_of()
        push = push_reader()
        refusal = _read(db, ruled)
        if refusal is not None and _chat_pushes(db, env, walk, push):  # computed here, never taken from the caller
            return None
    except sqlite3.Error as error:
        return HOT_JOURNAL_LINE if _hot_journal(error, db) else unreadable(error)
    if refusal is not None and asked:
        if editor_git(env, walk):  # j728 D2: the same walk; no console to ask: refused at once, never opened
            return _editor_refusal(refusal)
        if identity.owner_at_console(env, walk, _LazyConsole(console), f'use {PUSH}'):
            return None
    return _worded_for_codex(refusal, walk)


def push_refusal(cwd: Path, env: Mapping[str, str], walk: Walk,
                 console: Callable[[], identity.Console | None], push: Push | None = None) -> str | None:
    """The push power for the caller `env` and `walk` describe, in `cwd`'s main tree db. None = allowed: db absent,
    role tables absent, no binding, the holder or the owner's proof; a vacant seat is refused; else POWER_REFUSED
    (MAYBE_YOURS in it to a Codex chat); STORE_NEWER when the store's schema is above the one this code knows,
    SCHEMA_UNKNOWN when that schema cannot be read; HOT_JOURNAL_LINE when a killed writer's journal blocks the read;
    UNREADABLE_LINE when git cannot name the project, plus the error's class (`unreadable`) when sqlite cannot read the
    db. `console`: a factory, called only to ask the owner's code; never for git run by VS Code itself (editor_git: the
    refusal plus EDITOR_GIT_LINE at once). A fence the owner switched off (fence_off) reads as no binding. `push`: what
    is pushed, for a grant or the Codex chat that holds the seat (_chat_pushes); None: neither applies."""
    return _refusal(cwd, env, lambda: walk, console, lambda: push)


def push_gate(root: Path, env: Mapping[str, str], lines: list[str] | None = None, remote: str | None = None,
              url: str | None = None) -> int:
    """The one entry both pre-push routes call, once per push: refused -> the line on stderr, 1; else 0. Any failure
    refuses (a gate never lets an error through), naming the error's class. `lines`, `remote`, `url`: git's pre-push
    input, remote name and URL, which a grant and a Codex chat's push must match (push_of); read-only: a grant is never
    marked used here."""
    try:
        refusal = _refusal(root, env, lambda: identity.read_walk(), lambda: identity.open_console(),
                           lambda: push_of(lines, remote, root, url))
    except Exception as error:
        refusal = unreadable(error)
    if refusal is None:
        return 0
    print(refusal, file=sys.stderr)
    return 1
