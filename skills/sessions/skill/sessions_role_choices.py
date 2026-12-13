"""Select a possible successor to a project role using verified host observations.

This module cannot register, authorize, stop or start a session. The host supplies
opaque registration keys, canonical allowance pools and immutable snapshots. It
must repeat selection with fresh observations under the handover lock and check
job revisions and caller authority separately. No input comes from a page label.
"""
from dataclasses import dataclass, field
from typing import Literal


MAX_AGE_SECONDS = 60
Mode = Literal['manual', 'suggest', 'automatic']
Action = Literal['keep', 'manual', 'hold', 'suggest', 'confirm', 'request']


@dataclass(frozen=True, repr=False)
class Member:
    project: str
    role: int
    session: str  # opaque per-registration key across harnesses, never a bare conversation id
    generation: int


@dataclass(frozen=True, repr=False)
class Policy:
    project: str
    role: int
    revision: int
    mode: Mode
    allowed: tuple[Member, ...]  # ordered owner preference for unattended requests


@dataclass(frozen=True, repr=False)
class Selection:
    project: str
    role: int
    revision: int
    active: Member | None
    eligible: tuple[Member, ...]  # independently verified role members, excluding helpers
    required: frozenset[str]
    certain: bool
    open: bool
    safe: bool  # outgoing work released and handoff ready, including Git


@dataclass(frozen=True, repr=False)
class Evidence:
    member: Member
    observed: int  # timestamp in seconds from the host's clock
    capabilities: frozenset[str]
    capacity: bool | None
    budget: bool | None
    permitted: bool | None
    allowance: Literal['ok', 'low', 'empty', 'unmetered', 'unknown']
    pool: str  # canonical across providers sharing one allowance, empty only for unmetered


@dataclass(frozen=True)
class Choice:
    action: Action
    reason: str
    target: Member | None = field(default=None, repr=False)
    _selection: Selection | None = field(default=None, repr=False)
    _policy: Policy | None = field(default=None, repr=False)
    _pools: tuple[str, str] | None = field(default=None, repr=False)

    def matches(self, state: Selection, policy: Policy) -> bool:
        """Detect changed bindings or policy. A match grants no authority."""
        return self.target is not None and _valid(state, policy) and state == self._selection and policy == self._policy

    def current(self, state: Selection, policy: Policy, observations: tuple[Evidence, ...], now: int) -> bool:
        """Repeat the check with fresh host data. A different result requires a new review."""
        if not self.matches(state, policy):
            return False
        manual = self.target if self.action == 'confirm' else None
        return self == choose(state, policy, observations, now, requested=manual)


def _key(value: object) -> bool:
    return type(value) is str and 0 < len(value) <= 256 and value.isascii() and value.isprintable() \
        and not any(c.isspace() for c in value)


def _positive(value: object) -> bool:
    return type(value) is int and value > 0


def _skills(value: object) -> bool:
    return type(value) is frozenset and all(_key(k) for k in value)


def _member(item: Member | None, state: Selection) -> bool:
    return (type(item) is Member and _key(item.project) and item.project == state.project and
            _positive(item.role) and item.role == state.role and _positive(item.generation) and _key(item.session))


def _members(items: tuple[Member, ...], state: Selection) -> bool:
    return (type(items) is tuple and all(_member(item, state) for item in items) and
            len({item.session for item in items}) == len(items))


def _valid(state: Selection, policy: Policy) -> bool:
    return (type(state) is Selection and type(policy) is Policy and state.certain is True and state.open is True
            and type(state.safe) is bool and _key(state.project) and _positive(state.role)
            and _key(policy.project) and policy.project == state.project and _positive(policy.role)
            and policy.role == state.role and _positive(state.revision) and _positive(policy.revision)
            and _skills(state.required) and _member(state.active, state) and _members(state.eligible, state)
            and state.active in state.eligible and type(policy.mode) is str
            and policy.mode in ('manual', 'suggest', 'automatic') and _members(policy.allowed, state)
            and all(member in state.eligible for member in policy.allowed))


def _fresh(row: Evidence, now: int) -> bool:
    return type(row.observed) is int and 0 <= row.observed <= now <= row.observed + MAX_AGE_SECONDS


def _known(row: Evidence, now: int) -> bool:
    return (_fresh(row, now)
            and type(row.capacity) is bool and row.permitted is True and row.budget is True
            and _skills(row.capabilities) and type(row.allowance) is str and type(row.pool) is str
            and ((row.allowance == 'unmetered' and row.pool == '') or
                 (row.allowance in ('ok', 'low', 'empty') and _key(row.pool))))


def _reason(row: Evidence, state: Selection) -> str:
    if row.allowance in ('low', 'empty'):
        return 'allowance'
    if not state.required.issubset(row.capabilities):
        return 'capability'
    if not row.capacity:
        return 'capacity'
    return ''


def choose(state: Selection, policy: Policy, observations: tuple[Evidence, ...], now: int,
           *, requested: Member | None = None) -> Choice:
    """Return a recommendation or an exact request for review. No implicit recovery."""
    if not _valid(state, policy) or not _positive(now):
        return Choice('hold', 'binding')
    if not state.safe:
        return Choice('hold', 'handoff')
    if type(observations) is not tuple:
        return Choice('hold', 'evidence')
    seen: dict[Member, Evidence] = {}
    for row in observations:
        if (type(row) is not Evidence or not _member(row.member, state) or row.member not in state.eligible
                or row.member in seen):
            return Choice('hold', 'evidence')
        seen[row.member] = row
    active = seen.get(state.active) if state.active is not None else None
    if active is None or not _known(active, now):
        return Choice('hold', 'evidence')
    # A low reading still applies to another route on the same account when the
    # reporting route has no budget or permission to accept this particular job.
    depleted = {r.pool for r in seen.values() if _fresh(r, now) and _key(r.pool)
                and type(r.allowance) is str and r.allowance in ('low', 'empty')}
    if active.pool in depleted and active.allowance == 'ok':
        return Choice('hold', 'allowance')
    reason = _reason(active, state)
    if requested is not None:
        if not _member(requested, state) or requested not in state.eligible:
            return Choice('hold', 'binding')
        if requested == state.active:
            return Choice('keep', 'selected')
        candidates = (requested,)  # never substitute for an explicit selection
    else:
        if not reason:
            return Choice('keep', 'ready')
        if policy.mode == 'manual':
            return Choice('manual', reason)
        if policy.mode == 'automatic' and state.active not in policy.allowed:
            return Choice('hold', 'policy')
        candidates = policy.allowed if policy.mode == 'automatic' else (
            policy.allowed + tuple(m for m in state.eligible if m not in policy.allowed))
    for member in candidates:
        candidate = seen.get(member)
        if member == state.active or candidate is None or not _known(candidate, now):
            continue
        if _reason(candidate, state) or candidate.pool in depleted:
            continue
        pools = active.pool, candidate.pool
        if requested is not None:
            return Choice('confirm', 'selected', member, state, policy, pools)
        action = 'request' if policy.mode == 'automatic' else 'suggest'
        return Choice(action, reason, member, state, policy, pools)
    return Choice('hold', 'unavailable')
