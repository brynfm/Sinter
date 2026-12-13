"""Offline discussion and single-writer rules. No production store, login or host adapter."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import ContextManager, Iterator, Literal, Protocol

from sessions_placement import Binding, CONVERSATION, PROJECT_ID
from sessions_role_choices import Member, Selection

Kind = Literal['finding', 'question', 'reply']


class Refused(Exception):
    """No caller text or identity in refusals."""


def require(ok: bool) -> None:
    if not ok:
        raise Refused('Unavailable')


@dataclass(frozen=True, eq=False, repr=False)
class Chat:
    """One owner registration. A fork or re-registration gets a new object."""
    project: str
    harness: str
    conversation: str


@dataclass(frozen=True, eq=False, repr=False)
class Run:
    """A verified attachment. Reconnect replaces this object, even with the same chat."""
    chat: Chat
    binding: Binding
    may_control: bool = False


@dataclass(frozen=True, repr=False)
class Role:
    logical_id: int
    revision: int
    writer: Run | None
    uncertain: bool = False


@dataclass(frozen=True, eq=False, repr=False)
class Change:
    """Owner-approved exact before/after pair. Only trusted setup can supply it."""
    before: Role
    incoming: Run
    recovery: bool = False


@dataclass(frozen=True)
class Delivery:
    number: int
    sender_role: int
    sender_harness: str
    kind: Kind
    reply_to: int | None
    text: str = field(repr=False)


@dataclass(frozen=True, repr=False)
class Message:
    sender: Run
    target: Run
    operation: str
    delivery: Delivery
    collected: bool = False


@dataclass
class State:
    """Project-local transaction. Only current, independently verified runs belong in members."""
    project: str
    members: tuple[Run, ...]
    roles: dict[int, Role]
    approvals: tuple[Change, ...] = ()
    stopped: tuple[Role, ...] = ()  # trusted stop confirmation for the exact outgoing revision
    changes: list[Change] = field(default_factory=list, repr=False)
    messages: list[Message] = field(default_factory=list, repr=False)


class Store(Protocol):
    """Trusted adapter. Serialize checks and writes together, roll back on refusal.

    Revalidate checkout, host, registration and current run at entry. The caller comes
    from this adapter alone. Privacy and stop policy must allow both posting and reading.
    """
    def transaction(self) -> ContextManager[tuple[State, Run]]: ...
    def permits(self, sender: Run, target: Run, text: str) -> bool: ...


@dataclass(frozen=True, repr=False)
class Seat:
    """Internal selection input. Only active controls the role, across all its jobs."""
    role: Role
    members: tuple[Run, ...]
    eligible: tuple[Run, ...]
    active: Run | None
    uncertain: bool


class RoleControl(Protocol):
    """Trusted host boundary. Keep policy, grants and scheduling outside this protocol."""
    @property
    def project(self) -> str: ...

    def seats(self) -> tuple[Seat, ...]: ...
    def handover(self, change: Change) -> int: ...
    def writer_scope(self, expected: Role) -> ContextManager[None]: ...


@dataclass(frozen=True)
class ChatView:
    harness: str
    here: bool
    controls: bool


@dataclass(frozen=True)
class RoleView:
    logical_id: int
    revision: int
    uncertain: bool
    chats: tuple[ChatView, ...]


@dataclass(frozen=True)
class View:
    roles: tuple[RoleView, ...]
    unread: int


def _positive(value: int) -> bool:
    return type(value) is int and value > 0


def continued(before: Run, now: Run) -> bool:
    """A verified resume belongs to this registration and role. Moving a row cannot move its mail."""
    return before is now or (before.chat is now.chat and before.binding.logical_id == now.binding.logical_id
                             and before.binding.id == now.binding.id and before.binding.generation < now.binding.generation)


def member_key(run: Run) -> Member:
    """Use the registration row and generation, never a title or conversation label."""
    b = run.binding
    return Member(b.project_id, b.logical_id, str(b.id), b.generation)


def selection(seat: Seat, required: frozenset[str], *, safe: bool, opened: bool) -> Selection:
    require(seat.active is not None and not seat.uncertain)
    active = member_key(seat.active)
    return Selection(active.project, active.role, seat.role.revision, active, tuple(map(member_key, seat.eligible)),
                     required, True, opened, safe)


def _seat(state: State, role: Role) -> Seat:
    members = tuple(r for r in state.members if r.binding.logical_id == role.logical_id)
    eligible = tuple(r for r in members if r.may_control is True)
    uncertain = role.uncertain or (role.writer is not None and role.writer not in eligible)
    return Seat(role, members, eligible, None if uncertain else role.writer, uncertain)


@dataclass(frozen=True, repr=False)
class Service:
    """One pinned project. Neither argument is supplied by a UI."""
    project: str
    store: Store

    def _check(self, state: State, caller: Run) -> None:
        require(type(self.project) is str and bool(PROJECT_ID.fullmatch(self.project)))
        require(type(state) is State and state.project == self.project and type(state.members) is tuple)
        require(type(caller) is Run and any(r is caller for r in state.members))
        for key, role in state.roles.items():
            require(type(role) is Role and _positive(key) and _positive(role.logical_id) and role.logical_id == key)
            require(_positive(role.revision))
            require(type(role.uncertain) is bool)
            if role.writer is not None:
                require(type(role.writer) is Run and type(role.writer.binding) is Binding and type(role.writer.chat) is Chat)
                require(role.writer.binding.logical_id == key and role.writer.chat.project == self.project)
        seen: set[tuple[str, str]] = set()
        rows: set[int] = set()
        for run in state.members:
            require(type(run) is Run and type(run.chat) is Chat and type(run.binding) is Binding)
            chat, b = run.chat, run.binding
            identity = (chat.harness, chat.conversation)
            require(chat.project == b.project_id == self.project and identity == (b.harness, b.conversation_id))
            require(chat.harness in ('claude', 'codex') and type(chat.conversation) is str
                    and bool(CONVERSATION.fullmatch(chat.conversation)))
            require(not chat.conversation.startswith(('pi-', 'ag-')) and identity not in seen)
            require(_positive(b.logical_id) and b.logical_id in state.roles and _positive(b.id) and b.id not in rows)
            require(_positive(b.generation) and type(b.host) is str and bool(b.host.strip())
                    and type(b.checkout) is str and bool(b.checkout.strip()))
            seen.add(identity)
            rows.add(b.id)

    def _pending(self, state: State, caller: Run) -> Iterator[tuple[int, Message]]:
        current = {run.chat: run for run in state.members}
        for i, message in enumerate(state.messages):
            if continued(message.target, caller) and not message.collected:
                sender = current.get(message.sender.chat)
                if sender is not None and continued(message.sender, sender) and (
                        self.store.permits(sender, caller, message.delivery.text) is True):
                    yield i, message

    def seats(self) -> tuple[Seat, ...]:
        with self.store.transaction() as (state, caller):
            self._check(state, caller)
            return tuple(_seat(state, role) for role in state.roles.values())

    @contextmanager
    def writer_scope(self, expected: Role) -> Iterator[None]:
        """Hold only the role check in the transaction. Job scope, evidence and grants remain separate."""
        with self.store.transaction() as (state, caller):
            self._check(state, caller)
            current = state.roles[caller.binding.logical_id]
            require(current is expected and _seat(state, current).active is caller)
            yield

    def view(self) -> View:
        """Read-only, body-free display. A public role number or view cannot authorize writes."""
        with self.store.transaction() as (state, caller):
            self._check(state, caller)
            rows = []
            for key, role in state.roles.items():
                seat = _seat(state, role)
                chats = tuple(ChatView(r.chat.harness, r is caller, seat.active is r) for r in seat.members)
                rows.append(RoleView(key, role.revision, seat.uncertain, chats))
            return View(tuple(rows), sum(1 for _ in self._pending(state, caller)))

    def handover(self, change: Change) -> int:
        """Consume a trusted owner decision. A stale run can only be replaced by explicit recovery."""
        with self.store.transaction() as (state, caller):
            self._check(state, caller)
            require(type(change) is Change and change.incoming is caller)
            key = caller.binding.logical_id
            before = state.roles[key]
            seat = _seat(state, before)
            require(caller in seat.eligible)
            if change in state.changes:
                require(seat.active is caller and before.revision == change.before.revision + 1)
                return before.revision
            require(change in state.approvals and (before.writer is None or any(r is before for r in state.stopped)))
            require(change.before is before and change.recovery is seat.uncertain)
            require(before.writer is not caller)
            state.changes.append(change)
            state.roles[key] = Role(key, before.revision + 1, caller)
            return before.revision + 1

    def post(self, target: Run, operation: str, kind: Kind, text: str, reply_to: Delivery | None = None) -> int:
        """Messages are inert discussion. No commands, grants, job transitions or owner answers."""
        with self.store.transaction() as (state, sender):
            self._check(state, sender)
            require(type(target) is Run and target in state.members and target is not sender)
            require(type(kind) is str and kind in ('finding', 'question', 'reply'))
            require(type(operation) is str and bool(CONVERSATION.fullmatch(operation)))
            require(type(text) is str and 0 < len(text) <= 2000 and text.isprintable() and bool(text.strip()))
            require(self.store.permits(sender, target, text) is True)
            require((kind == 'reply') == (reply_to is not None))
            if reply_to is not None:
                require(any(m.delivery is reply_to and m.collected and continued(m.target, sender)
                            and continued(m.sender, target) for m in state.messages))
            parent = reply_to.number if reply_to else None
            for old in state.messages:
                if old.sender.chat is sender.chat and old.operation == operation:
                    number = old.delivery.number
                    require(continued(old.sender, sender) and continued(old.target, target) and old.delivery.kind == kind
                            and old.delivery.reply_to == parent and old.delivery.text == text)
                    return number
            require(len(state.messages) < 128)
            number = len(state.messages) + 1
            delivery = Delivery(number, sender.binding.logical_id, sender.chat.harness, kind, parent, text)
            state.messages.append(Message(sender, target, operation, delivery))
            return number

    def collected(self, operation: str) -> bool:
        with self.store.transaction() as (state, caller):
            self._check(state, caller)
            require(type(operation) is str)
            for message in state.messages:
                if continued(message.sender, caller) and message.operation == operation:
                    return message.collected
            raise Refused('Unavailable')

    def collect(self) -> Delivery | None:
        """Collect the oldest pending message. A receipt only means collected."""
        with self.store.transaction() as (state, caller):
            self._check(state, caller)
            for i, message in self._pending(state, caller):
                state.messages[i] = replace(message, collected=True)
                return message.delivery
            return None
