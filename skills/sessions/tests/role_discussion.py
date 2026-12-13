"""Offline discussion rules. Synthetic data only, with no provider API, wake or job-writing path.

The fixture stands in for one trusted, locked host transaction. Never accept grants,
caller identity, membership, assignment, privacy or time from a client. The host
must rotate revisions on every change and use a trusted, monotonic clock. This
module does not authenticate real processes or enable any permission by itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from sessions_role_choices import Member, Selection


@dataclass(frozen=True, repr=False)
class Job:
    number: int
    revision: int
    owner: int
    open: bool


@dataclass(frozen=True, repr=False)
class Project:
    key: str
    coordinator: int
    policy_revision: int
    mode: Literal['coordinator', 'team', 'project']
    roles: tuple[Selection, ...]
    jobs: tuple[Job, ...]
    trusted: bool = True
    stopped: bool = False


@dataclass(frozen=True, repr=False)
class Seat:
    role: int
    revision: int
    active: Member


@dataclass(frozen=True, repr=False)
class Pair:
    left: Seat
    right: Seat
    by: Seat
    policy_revision: int
    job: Job | None
    issued: int
    expires: int
    serial: int


@dataclass(frozen=True, repr=False)
class Route:
    sender: Seat
    recipient: Seat
    coordinator: Seat
    policy_revision: int
    mode: str
    job: Job | None
    grant: Pair | None
    reason: str


class Unavailable(Exception):
    """One public failure shape. No caller-controlled details or membership hints."""


def need(condition: bool) -> None:
    if condition is not True:
        raise Unavailable('Discussion unavailable')


def pos(n: object) -> bool:
    return type(n) is int and n > 0


def _resolve(view: Project, target: int) -> Seat:
    need(type(view) is Project and view.trusted is True and view.stopped is False)
    need(type(view.key) is str and bool(view.key.strip()) and pos(view.policy_revision))
    need(type(view.mode) is str and view.mode in ('coordinator', 'team', 'project'))
    need(pos(view.coordinator) and pos(target) and type(view.roles) is tuple)
    need(
        all(
            type(s) is Selection and pos(s.role) and s.project == view.key and type(s.eligible) is tuple
            for s in view.roles
        )
    )
    matches = [s for s in view.roles if s.role == target]
    need(len(matches) == 1)
    seat = matches[0]
    need(seat.certain is True and pos(seat.revision) and type(seat.eligible) is tuple)
    # A valid registration can be asleep. Never require another process to be running.
    m = seat.active
    if type(m) is not Member:
        raise Unavailable()
    need(m.project == view.key and pos(m.role) and m.role == target)
    need(pos(m.generation) and type(m.session) is str and bool(m.session.strip()))
    need(
        all(
            type(v) is Member
            and v.project == view.key
            and v.role == target
            and pos(v.role)
            and pos(v.generation)
            and type(v.session) is str
            and v.session.strip()
            for v in seat.eligible
        )
    )
    need(seat.eligible.count(m) == 1)
    need(sum(v.session == m.session for s in view.roles for v in s.eligible if type(v) is Member) == 1)
    # Opening a sleeping terminal does not change the assignment.
    return Seat(target, seat.revision, m)


def _caller(view: Project, member: Member) -> Seat:
    need(type(member) is Member and pos(member.role) and pos(member.generation))
    seat = _resolve(view, member.role)
    need(seat.active == member)
    return seat


def _job(view: Project, job: int | None) -> Job | None:
    if job is None:
        return None
    need(pos(job) and type(view.jobs) is tuple and all(type(j) is Job and pos(j.number) for j in view.jobs))
    matches = [j for j in view.jobs if j.number == job]
    need(len(matches) == 1)
    item = matches[0]
    need(item.open is True and pos(item.owner) and pos(item.revision))
    return item


def issue(
    view: Project, caller: Member, owner: int, peer: int, job: int | None, now: int, expires: int, serial: int
) -> Pair:
    """One coordinator-selected, symmetric pair. Called only on host authorization.
    A job grant must involve its owner. A broader grant still needs an end time.
    """
    coord = _caller(view, caller)
    need(coord.role == view.coordinator and view.mode == 'team')
    need(pos(now) and pos(expires) and expires > now and pos(serial))
    need(owner != peer and coord.role not in (owner, peer))
    first, second = _resolve(view, owner), _resolve(view, peer)
    task = _job(view, job)
    need(task is None or task.owner == first.role)
    return Pair(first, second, coord, view.policy_revision, task, now, expires, serial)


def route(
    view: Project,
    caller: Member,
    target: int,
    job: int | None,
    now: int,
    live_grants: tuple[Pair, ...],
    *,
    content_allowed: bool,
    prior: Route | None = None,
) -> Route:
    """Evaluate at enqueue AND at collection. Any binding or scope change holds old mail."""
    need(content_allowed is True and pos(now))
    sender, recipient = _caller(view, caller), _resolve(view, target)
    coord = _resolve(view, view.coordinator)
    need(sender.role != recipient.role)
    task = _job(view, job)
    grant = None
    if coord.role in (sender.role, recipient.role):
        reason = 'Coordinator'
    elif view.mode == 'project':
        reason = 'Project discussion'
    else:
        need(view.mode == 'team' and type(live_grants) is tuple)
        # An expired job grant never falls back to a different job or project grant at collection.
        eligible = []
        for pair in live_grants:
            need(type(pair) is Pair and pos(pair.serial) and pos(pair.issued) and pos(pair.expires))
            if (
                pair.by == coord
                and pair.policy_revision == view.policy_revision
                and (pair.left, pair.right) in ((sender, recipient), (recipient, sender))
                and pair.job == task
                and pair.issued <= now < pair.expires
            ):
                eligible.append(pair)
        need(len(eligible) == 1)
        grant = eligible[0]
        reason = 'Assigned pair' if task else 'Named project pair'
    result = Route(sender, recipient, coord, view.policy_revision, view.mode, task, grant, reason)
    if prior is not None:
        need(type(prior) is Route and result == prior)
    return result


@dataclass(frozen=True, repr=False)
class Request:
    """One outstanding request for a particular pair and job, with no message body."""

    requester: Seat
    peer: Seat
    coordinator: Seat
    policy_revision: int
    job: Job


def request(view: Project, caller: Member, peer: int, number: int) -> Request:
    """A verified job owner may ask their coordinator. A request conveys no rights."""
    actor = _caller(view, caller)
    recipient, coordinator = _resolve(view, peer), _resolve(view, view.coordinator)
    need(view.mode == 'team' and actor.role != peer and view.coordinator not in (actor.role, peer))
    job = _job(view, number)
    if job is None or job.owner != actor.role:
        raise Unavailable()
    return Request(actor, recipient, coordinator, view.policy_revision, job)


def decide(view: Project, caller: Member, pending: Request, now: int, expires: int, serial: int) -> Pair:
    """Recheck the precise request before granting. This models a trusted, atomic host operation."""
    need(type(pending) is Request)
    need(_caller(view, caller) == pending.coordinator)
    need(pending == request(view, pending.requester.active, pending.peer.role, pending.job.number))
    return issue(view, caller, pending.requester.role, pending.peer.role, pending.job.number, now, expires, serial)
