"""Sender checks, the core (j248 S1 R2, R20, R23; spec D3 "Sender checks"): a session that read private data (its
high-water level) sends free text only to readers trusted at least its level's rule, and every title it makes is
code-made (I3). This module judges; T16's gate finds the sender and wires the verbs. The store opens only for a sender
with a level, once per process. Part of sessions.py, one module per area."""

from __future__ import annotations

import dataclasses
import functools
import re
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Protocol

import outside_hook_privacy as privacy
from outside_hook_privacy import LEVELS, Level, StoreView, Trust, trust_rank
from sessions_base import _one_line, Refusal
from sessions_high_water import EXTERNAL, EXTERNAL_HARNESS
from sessions_outside_rows import AG, harness_of, PI
from sessions_store import title_of

if TYPE_CHECKING:
    from sessions_accounts import Registry

CLAUDE_BELOW_EVERY_RULE = True  # R2 (Q-D): every Claude session and account counts below every rule until S6
SENDER_HARNESSES = (PI, AG, EXTERNAL_HARNESS)  # I3: the only harnesses a code-made title names
SENDER_TITLE = '{harness} work: sender read {level} data'
SENDER_TAINTED = ('This session read {level} data: free text goes only to readers trusted {rule} or higher; {name} is '
                  '{trust}. Send code-made output (counts, test results, job handles) instead.')
BELOW_EVERY_RULE = 'below every rule'  # a Claude reader's trust as SENDER_TAINTED names it (R2)
CLAUDE_UNNAMED = 'a Claude session'  # no row id: `done --note` without an owner reaches the coordinator
CLAUDE_EVERY = 'every Claude session'  # a broadcast's fixed Claude reader: Claude reads the board (I1, R12)
CLAUDE_ACCOUNT = 'Claude account {key}'  # code-made: the anchor's key, never the name a person gave the account
# One source (Q6): title_for picks from these; is_sender_title matches them and, fail-closed, their shape
SENDER_TITLES = {(harness, level): SENDER_TITLE.format(harness=harness, level=level)
                 for harness in SENDER_HARNESSES for level in LEVELS}
_TITLE_FIELD = re.compile(r'\{\w+\}')


@dataclasses.dataclass(frozen=True)
class Recipient:
    name: str
    trust: Trust
    below_every_rule: bool = False  # R2: a Claude reader, refused whatever the rule


@dataclasses.dataclass(frozen=True)
class Sender:
    harness: str  # one of SENDER_HARNESSES, or the Claude session's (no level in S1, R17)
    row_id: str | None
    level: Level | None


SENDER: Sender | None = None  # the caller, set once per process by T16's gate; None = no gate ran: no level


class SessionRow(Protocol):
    """A registered reader as the caller lists it (sessions_directory.Row fits)."""

    @property
    def session_id(self) -> str: ...

    @property
    def name(self) -> str | None: ...


@functools.cache
def process_store() -> StoreView:
    """check_free_text's `store_of` (R20): j277 current_store, opened once per process (its honour check reads ACLs,
    the registry, sudo); looked up at call time, so a test's store applies."""
    return privacy.current_store()


def recipient_for_session(row_id: str | None, store: StoreView, name: str | None = None) -> Recipient:
    """The reader `row_id` names, shown as `name` (else its id). An outside row (Pi, AG) or an `external:` name ->
    `open`, a constant: no Pi state file, AG label or store entry read (R23, I2: a Pi state's `identity` is
    user-writable and every trusted key public; `model` is never a trust source). A Claude id or None -> below every
    rule (R2). Codex: below every rule (S2 D4): a `codex-` member id has no HARNESS_PREFIX entry (adding one would
    make it `open`), and msg send judges a `role:` recipient as None, whoever holds it. `store` is S2's: it reads a
    Pi recipient's identity trust there, with its forgery answer."""
    if row_id is not None and (row_id.startswith(EXTERNAL) or harness_of(row_id) is not None):
        return Recipient(name or row_id, 'open')
    return _claude(name or row_id or CLAUDE_UNNAMED)


def broadcast_recipients(project_rows: Iterable[SessionRow], registry: Registry,
                         store: StoreView) -> list[Recipient]:
    """Spec D3: broadcast text (`status`, notes) reaches every registered reader, every Claude account, and always
    CLAUDE_EVERY: an empty, moved or unreadable registry or no rows never lets a tainted broadcast through (R12)."""
    from sessions_accounts import account_key  # here, not at the top: it imports sessions_coordination (F5)
    readers = [recipient_for_session(row.session_id, store, row.name) for row in project_rows]
    accounts = [_claude(CLAUDE_ACCOUNT.format(key=account_key(account.anchor))) for account in registry.accounts]
    return [*readers, *accounts, _claude(CLAUDE_EVERY)]


def _claude(name: str) -> Recipient:
    return Recipient(name, 'open', below_every_rule=CLAUDE_BELOW_EVERY_RULE)


def check_free_text(sender_level: Level | None, recipients: Callable[[StoreView], list[Recipient]],
                    store_of: Callable[[], StoreView]) -> None:
    """Free text from a sender at `sender_level` goes only when every recipient is trusted at least the level's rule
    (no trusted store: `machine`); else SENDER_TAINTED naming the first below. No level: nothing opened."""
    if sender_level is None:
        return
    store = store_of()
    rule = store.rule_for(sender_level)
    for recipient in recipients(store):
        if recipient.below_every_rule or trust_rank(recipient.trust) < trust_rank(rule):
            trust = BELOW_EVERY_RULE if recipient.below_every_rule else recipient.trust
            raise Refusal(SENDER_TAINTED.format(level=sender_level, rule=rule, name=_one_line(recipient.name),
                                                trust=trust))


def title_for(text: str) -> str:
    """I3: `title_of(text)` while SENDER has no level; else its SENDER_TITLE (harness + level, never its text). A
    harness outside SENDER_HARNESSES gets none (ValueError): a new one joins them first, so the matcher knows it."""
    if SENDER is None or SENDER.level is None:
        return title_of(text)
    title = SENDER_TITLES.get((SENDER.harness, SENDER.level))
    if title is None:
        raise ValueError(f'no code-made title for harness {SENDER.harness!r} at level {SENDER.level!r}')
    return title


def _shape(template: str) -> re.Pattern[str]:
    """`template`'s words in order, any case, any spacing between; each field one word (Q6)."""
    pieces = [r'\s+'.join(re.escape(word) for word in piece.split(' ')) for piece in _TITLE_FIELD.split(template)]
    return re.compile(r'\S+'.join(pieces), re.IGNORECASE)


_SENDER_TITLE_SHAPE = _shape(SENDER_TITLE)


def is_sender_title(title: str) -> bool:
    """N2, Q6, M2: a stored title title_for made, or one holding its shape anywhere (`<word> work: sender read <word>
    data`, a search), so a near-miss (a harness added without the matcher, an edit, a prefix tag, a trailing period)
    still hides its body. A person's title holding one hides its body too (fail-closed)."""
    return title in SENDER_TITLES.values() or _SENDER_TITLE_SHAPE.search(title) is not None
