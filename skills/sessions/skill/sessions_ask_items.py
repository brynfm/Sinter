"""An ask: its record and file form, its grouping into the user's items, the stuck line it stands for.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import dataclasses
import re
import sqlite3
import unicodedata
from collections.abc import Callable, Collection, Iterable
from typing import TYPE_CHECKING, TypeVar

from sessions_base import LINE_MAX, _number, Refusal, RUN_MAX, _stuck_kind, _text

if TYPE_CHECKING:  # annotations only: sessions_files imports this module
    from sessions_files import SessionFile, Status

_Item = TypeVar('_Item')


OWN, FROM_COORDINATOR = 'own', 'coordinator'  # Ask.origin, as the store keeps it
DECIDED = 'decided-for-user'  # Ask.by of an answer the coordinator decided for the user; no chat can be named so
DIALOG_MARK = 'dialog open: answer at the PC'  # j152: a dialog ask's mark on the phone list and board; a relay is no use


@dataclasses.dataclass(frozen=True)
class Ask:
    """What the user must do or answer, for the board's Needs you until it is marked done (`ask`): a command the
    sandbox refused (`run`), or with `run` empty a question or decision (j441)."""
    id: int
    run: str  # printable ASCII only: the side bar types it, unrun, into a terminal; '' for a question
    why: str
    at: str
    job: int | None = None  # the job it was asked in: a decision can outlive it
    turn: bool = False  # the mod made it from a turn that ended on a question: the user's next prompt answers it
    dialog: bool = False  # a turn's ask whose question tool's dialog is open (j152): only the PC answers it
    detail: str = ''  # the question's options in full, for a phone (remote mode, j631)
    at_pc: bool = False  # the question waits for the user at the PC: the phone list leaves it out
    answer: str = ''  # the user's words, relayed by the coordinator; read-only here, kept in `ask_answers`
    answered_at: str = ''
    by: str = ''  # who the answer is by: the relaying coordinator, or a name no chat can have; read-only here too
    blocks: int | None = None  # the job it holds (`--job`, autonomous mode); None: the whole session. Never a turn's
    later: bool = False  # j171 D1: `ask --later`, when you can: never buzzed to the phone. A turn's ask: never
    origin: str = ''  # who put it on the card: OWN, FROM_COORDINATOR; '' unknown (asked before it was kept)


def answer_verb(item: Ask) -> str:
    """How its chat reads the answer: the user's own words and the coordinator's choice never by the same verb."""
    return f'ask --{"decision" if item.by == DECIDED else "answer"} a{item.id}'


def asks_on_user(asks: Iterable[Ask]) -> list[Ask]:
    """The asks that wait on the user (j142): one with an answer recorded waits on its session, to read it; as the
    phone list, the roadmap count and the dashboard's Needs you count."""
    return [item for item in asks if not item.answer]


def asks_holding(asks: Iterable[Ask], jobs: Collection[int], per_job: bool) -> list[Ask]:
    """The asks on the user that hold work on `jobs`. `per_job` (autonomous): one tied to another job holds only that."""
    return [item for item in asks_on_user(asks)
            if not per_job or item.turn or item.blocks is None or item.blocks in jobs]


def _folded(text: str) -> str:
    return ' '.join(text.split()).casefold()


def key_of(run: str, why: str) -> str:
    """j171 D3: one ask's key from its fields: the command, spacing collapsed; a question, folded."""
    command = ' '.join((run or '').split())
    return f'run:{command}' if command else f'why:{_folded(why or "")}'


def ask_key(ask: Ask) -> str:
    """j171 D3: asks of different sessions with one key are one item for the user."""
    return key_of(ask.run, ask.why)


def _grouped(items: list[_Item], key: Callable[[_Item], str], owner: Callable[[_Item], str],
             order: Callable[[_Item], tuple]) -> list[list[_Item]]:
    """The one grouping rule (j171 D3): same key, different owners; each group oldest first; groups in the order of
    their first member in `items`. One owner's two asks with one key stay two groups."""
    groups: list[list[_Item]] = []
    for item in items:
        found = next((group for group in groups if key(group[0]) == key(item)
                      and all(owner(member) != owner(item) for member in group)), None)
        if found is None:
            groups.append([item])
        else:
            found.append(item)
    return [sorted(group, key=order) for group in groups]


def _shown_first(group: list[_Item], rank: Callable[[_Item], tuple[bool, ...]]) -> list[_Item]:
    """The group's shown ask first: its lowest `rank`, the oldest of equals; the rest oldest first. Guards: decide.ts
    toasts and wakes only a running chat's non-sameAs ask, so that chat's blocking member must be the shown one; the
    phone, the board and the digest name the same one."""
    shown = min(group, key=rank)
    return [shown, *(item for item in group if item is not shown)]


def group_asks(items: list[tuple[SessionFile, Ask]], running: Collection[str] = (),
               coordinator: Collection[str] = ()) -> list[list[tuple[SessionFile, Ask]]]:
    """Open asks as the user's items: phone list, buzz, board, digest; each group's shown ask first: a
    running chat's, a command the coordinator repeats last of those, then one neither later nor at-PC. `running`,
    `coordinator`: the session ids their files carry."""
    groups = _grouped(items, lambda item: ask_key(item[1]), lambda item: item[0].session_id,
                      lambda item: (item[1].at, item[1].id))
    return [_shown_first(group, lambda item: (
        item[0].session_id not in running, bool(item[1].run) and item[0].session_id in coordinator,
        item[1].later or item[1].at_pc)) for group in groups]


def group_rows(rows: list[sqlite3.Row]) -> list[list[sqlite3.Row]]:
    """`group_asks` for `store.open_asks` rows, where nobody can say who runs (digest, records unreadable)."""
    groups = _grouped(rows, lambda row: key_of(row['run'], row['why']), lambda row: row['owner_id'],
                      lambda row: (row['at'], row['id']))
    return [_shown_first(group, lambda row: (bool(row['later']) or bool(row['at_pc']),)) for group in groups]


# A stuck line names its ask. Freeing a line on an answer (j145) takes `(ask a3)` only: a bare `a4` ("paper a4") is text.
ASK_NAME = re.compile(r'\(ask a(\d+)\)')
# Looser, for `_names_ask` (duplicate-ask check only): any `a3` word. A false hit only files no second ask for an open one.
# Never for freeing a stuck line: a false hit there clears a real blocker (j147).
ASK_WORD = re.compile(r'(?<!\w)a(\d+)(?!\w)')


def ask_stands_for(status: Status, item: Ask) -> bool:
    """The ask a stuck line on the user stands for (j142): its question (`status --stuck --on user` made the ask with
    that `why`) or the ask the line names (`... (ask a3)`)."""
    return (not item.run and item.why == status.stuck) or item.id in set(map(int, ASK_NAME.findall(status.stuck)))


def answered_stuck(status: Status | None, asks: Iterable[Ask]) -> bool:
    """A stuck line on the user that an answered ask stands for: it waits on its session, as asks_on_user."""
    if status is None or _stuck_kind(status) != 'user':
        return False
    return any(item.answer and ask_stands_for(status, item) for item in asks)


def ask_repeats_stuck(status: Status | None, asks: Iterable[Ask]) -> bool:
    """An answered ask carries the stuck line's own words (`status --stuck --on user` made it): the text board shows
    the ask's line (it prints the question, `answered: <why>`), and drops the stuck line (j145)."""
    return status is not None and any(item.answer and not item.run and item.why == status.stuck for item in asks)


def stuck_holds(status: Status | None, asks: Iterable[Ask]) -> bool:
    """The stuck line holds its session: set, and no answered ask's question."""
    return status is not None and bool(status.stuck) and not answered_stuck(status, asks)


def stuck_on_user(status: Status | None, asks: Iterable[Ask]) -> bool:
    """The stuck line waits on the user: on the user, and no answered ask's question."""
    return _stuck_kind(status) == 'user' and not answered_stuck(status, asks)


def _unprintable(run: str) -> str | None:
    """What makes a command unfit to type into a terminal (S13), or None when it is fit."""
    if not run.strip(' '):
        return 'no characters'
    if len(run) > RUN_MAX:
        return f'{len(run)} characters'
    bad = next((character for character in run if not ' ' <= character <= '~'), None)
    if bad is None:
        return None
    names = {'\t': 'a tab', '\n': 'a line break', '\r': 'a line break'}
    return names.get(bad, f'the character U+{ord(bad):04X}')


def _lines(value: object) -> str:
    """A free-text field as a file holds it: line breaks kept, capped; '' when not text."""
    return value.strip()[:RUN_MAX] if isinstance(value, str) else ''


def free_text(label: str, text: str) -> str:
    """Free text (an ask's detail, a relayed answer): stripped, 1-RUN_MAX characters, no control character but a
    line break; `Refusal` otherwise."""
    text = text.strip()
    bad = next((character for character in text if character != '\n' and unicodedata.category(character) == 'Cc'), '')
    what = ('no characters' if not text else f'{len(text)} characters' if len(text) > RUN_MAX
            else f'the character U+{ord(bad):04X}' if bad else None)
    if what is not None:
        raise Refusal(f'{label} must be 1-{RUN_MAX} characters, with no control characters but a line break; '
                      f'this one has {what}.')
    return text


def ask_data(item: Ask) -> dict:
    """An ask as a payload holds it: job, turn, dialog, detail, atPc and origin only when set. Never the answer: the store
    keeps it."""
    return {'id': item.id, 'run': item.run, 'why': item.why, 'at': item.at,
            **({'job': item.job} if item.job is not None else {}), **({'turn': True} if item.turn else {}),
            **({'dialog': True} if item.dialog else {}), **({'detail': item.detail} if item.detail else {}), **({'atPc': True} if item.at_pc else {}),
            **({'blocks': item.blocks} if item.blocks is not None else {}), **({'later': True} if item.later else {}),
            **({'origin': item.origin} if item.origin else {})}


def _ask(item: object) -> Ask | None:
    """An ask as a file holds it; None when its command is not fit to type, though the file was edited by hand."""
    if not isinstance(item, dict) or _number(item.get('id')) is None or not isinstance(item.get('run'), str):
        return None
    why = _text(item.get('why'))[:LINE_MAX]
    if item['run'] and _unprintable(item['run']) is not None or not item['run'] and not why:
        return None
    return Ask(id=item['id'], run=item['run'], why=why, at=_text(item.get('at')), job=_number(item.get('job')),
               turn=item.get('turn') is True, dialog=item.get('dialog') is True, detail=_lines(item.get('detail')), at_pc=item.get('atPc') is True,
               answer=_lines(item.get('answer')), answered_at=_text(item.get('answeredAt')), by=_text(item.get('by')),
               blocks=_number(item.get('blocks')), later=item.get('later') is True,
               origin=item['origin'] if item.get('origin') in (OWN, FROM_COORDINATOR) else '')
