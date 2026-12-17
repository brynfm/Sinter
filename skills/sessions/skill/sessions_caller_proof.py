"""j676: CLAUDE_CODE_SESSION_ID counts only when bound to the Claude Code process above this one (design note
docs/security/2026-12-17-j676-env-session-proof-design.md, review D1 rulings). Bound = role_identity.harness_row
(nearest marked row: claude, or an unknown node row) has a Claude Code record with a matching start, and the env id is
that record's session or one its process held before (/clear). Readable walk, not bound -> reads as no id. Unreadable walk or
records -> id kept, but only for UNPROVEN_ALLOWED verbs (every-surface; residual: `unshare -Urpf` forces it)."""
from __future__ import annotations

import dataclasses
from collections.abc import Callable, Collection, Mapping

import role_identity
from sessions_base import _int_or_none, Record, Refusal, SESSION_ID

Walk = list[role_identity.Proc] | None

FORGED = ('CLAUDE_CODE_SESSION_ID is set but no Claude Code session runs above this process: it cannot act as that '
          'session.')
UNREADABLE = ('`{command}` needs a proven Claude Code session: the process chain or Claude Code\'s records cannot be '
              'read here, so CLAUDE_CODE_SESSION_ID is not trusted. Identity-free commands still run: {allowed}.')

LISTING = '(listing)'  # COMMAND for the bare `sessions.py` listing (no verb)

# D1 I2: verbs an unproven caller with its id kept may run: reads, or writes tied to no session's identity. Allowlist:
# a verb not named here (a new one too) refuses.
UNPROVEN_ALLOWED = frozenset({
    LISTING, 'all', 'board', 'busy', 'check', 'closed', 'grants', 'here', 'jobs', 'projects', 'raised', 'routes',
    'speed', 'state', 'tokens', 'updates'})

COMMAND: str | None = None  # the running verb, set by sessions._dispatch; None (no command) = nothing allowed


@dataclasses.dataclass(frozen=True)
class Proof:
    session_id: str  # '' = not a proven session (reads as no id)
    unproven: bool  # True: an env id was given and not bound to the process above
    own: Record | None  # the caller's record: the bound one; env CLAUDE_PID only with no id or an unreadable walk


def caller_walk() -> Walk:
    """This process's walk (role_identity caches it per process): the test seam."""
    return role_identity.read_walk()


def _env_own(env: Mapping[str, str], records: Collection[Record]) -> Record | None:
    own_pid = _int_or_none(env.get('CLAUDE_PID'))
    return next((record for record in records if record.pid == own_pid), None)


def allowed_unproven(command: str | None) -> None:
    """Refuses every verb but UNPROVEN_ALLOWED for a caller whose env id is kept unproven."""
    if command not in UNPROVEN_ALLOWED:
        raise Refusal(UNREADABLE.format(command=command or 'this', allowed=', '.join(sorted(UNPROVEN_ALLOWED))))


def _linked(session_id: str, record: Record, records: Collection[Record],
            linked_ids: Callable[[Record], Collection[str]]) -> bool:
    """Former id of the bound process (/clear), and no other record holds it now (task review T1 C1: else a
    process could claim a live session's id through a forged link)."""
    return (session_id in linked_ids(record)
            and not any(other.session_id == session_id for other in records))


def prove(env: Mapping[str, str], records: Collection[Record], records_read: bool,
          linked_ids: Callable[[Record], Collection[str]], walk_reader: Callable[[], Walk] | None = None) -> Proof:
    """Who the env says, checked against the process walk (rule above). `linked_ids(record)`: ids the record's process
    held before (read only on a mismatch). Raises Refusal for a kept unproven id outside UNPROVEN_ALLOWED."""
    session_id = env.get(role_identity.SESSION_ENV, '')
    if not SESSION_ID.fullmatch(session_id):
        return Proof('', False, _env_own(env, records))  # no session, as before: no walk read
    walk = (walk_reader or caller_walk)()
    if walk is None or not records_read:
        allowed_unproven(COMMAND)
        return Proof(session_id, True, _env_own(env, records))
    if role_identity._pi_env(env):  # j670 belt: never Claude's proof under Pi's env marks
        return Proof('', True, None)
    row = role_identity.harness_row(walk)  # one binding row for find_caller and resolve (role verbs)
    record = None if row is None else next(
        (record for record in records if record.pid == row.pid and record.proc_start is not None
         and role_identity._same_start(record.proc_start, row.created)), None)
    if record is None or (session_id != record.session_id and not _linked(session_id, record, records, linked_ids)):
        return Proof('', True, None)
    return Proof(session_id, False, record)


PROVE = prove  # the one test seam: read as sessions_caller_proof.PROVE (conftest: an honest caller)
