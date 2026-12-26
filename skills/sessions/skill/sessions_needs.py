"""What waits on the user, as one list: every surface prints its count and draws from its items, none counts for itself.
Part of sessions.py, one module per area."""
from __future__ import annotations

import dataclasses
from collections.abc import Collection, Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path

import sessions_store as store
from sessions_ask_items import Ask, ask_stands_for, asks_on_user, group_asks, stuck_on_user
from sessions_base import ASK_NOW_SLACK, _parse_moment, _plural, Record
from sessions_directory import Directory, Dormant, Row
from sessions_files import _reading, SessionFile
from sessions_outside_rows import outside_words
from sessions_seat import project_seat
from sessions_workload import NO_WORK, open_me, open_me_text, session_work, Work

Asked = tuple[SessionFile, Ask]
CANNOT_REOPEN = 'its chat cannot be reopened'  # an ask outlives its chat's transcript


@dataclasses.dataclass(frozen=True)
class Reports:
    """What waits on the coordinator, on the user only where nobody coordinates. Numbers and one title: the same for
    every reader, so a message's names never leave with them."""
    raised: int = 0
    undelivered: int = 0
    oldest: Mapping[str, str] | None = None  # the oldest raised one: title, at

    def data(self) -> dict:
        return {'raised': self.raised, 'undelivered': self.undelivered,
                **({'oldest': dict(self.oldest)} if self.oldest is not None else {})}

    def words(self) -> str:
        parts = ([f'{_plural(self.raised, "report")} about Sinter'] if self.raised else []) + (
            [f'{_plural(self.undelivered, "undelivered message")} between chats'] if self.undelivered else [])
        them = 'it' if self.raised + self.undelivered == 1 else 'them'
        return f'{" and ".join(parts)}: ask any chat to go through {them}.'


@dataclasses.dataclass(frozen=True)
class Item:
    """One thing for the user. `group`: an ask and its repeats in other chats, the shown one first."""
    kind: str  # ask, stuck, prompt, open, offer or reports
    at_pc: bool
    session: str = ''  # its chat's conversation id; '' for an offer and the reports
    name: str = ''
    text: str = ''  # its words where no ask holds them
    group: tuple[Asked, ...] = ()
    also: tuple[str, ...] = ()  # the other chats that ask the same
    offer: str = ''
    now: bool = False  # it waits on the user's reply this moment
    unverified: bool = False  # its process could not be checked
    own: Mapping[str, object] | None = None  # a closed or outside chat's fields: the page has no row to draw from
    is_gone: bool = False  # its chat's transcript is gone: nothing to reopen
    has_row: bool = True  # the text board shows it in a row of its own; else its line stands under the number

    def line(self) -> str:
        """An item no ask holds, as one line."""
        return self.text if self.kind in ('open', 'reports') else f'{self.name}: {self.text}'

    def data(self) -> dict:
        return {'kind': self.kind, 'atPc': self.at_pc,
                **({'session': self.session} if self.session else {}),
                **({'ask': self.group[0][1].id} if self.group else {}),
                **({'offer': self.offer} if self.offer else {}), **({'also': list(self.also)} if self.also else {}),
                **({'now': True} if self.now else {}), **({'unverified': True} if self.unverified else {}),
                **({'text': self.text} if self.kind == 'reports' else {}),
                **({'own': dict(self.own)} if self.own is not None else {})}


@dataclasses.dataclass(frozen=True)
class Needs:
    count: int
    questions: int
    at_pc: int
    items: tuple[Item, ...]  # in drawing order

    @property
    def groups(self) -> list[list[Asked]]:
        return [list(item.group) for item in self.items if item.group]

    def words(self) -> str:
        """The number as every text prints it."""
        return f'{self.count} ({_plural(self.questions, "question")}, {self.at_pc} at the PC)'

    def data(self) -> dict:
        return {'count': self.count, 'questions': self.questions, 'atPc': self.at_pc,
                'items': [item.data() for item in self.items]}


@dataclasses.dataclass(frozen=True)
class _Chat:
    session: str
    name: str
    file: SessionFile | None
    is_coordinator: bool
    row: Row | None = None  # running
    entry: Dormant | None = None  # closed


def needs(directory: Directory, files: Mapping[str, SessionFile], works: Mapping[str, Work],
          offers: Sequence[Mapping[str, str]], reports: Reports, seated: bool) -> Needs:
    """`works`: session_work; `offers`: board_offers; `seated`: somebody, in any tool, holds the coordinator's seat."""
    chats = _chats(directory, files)
    asked = _ask_items(directory, chats)
    found: list[Item] = []
    for chat in chats:
        found += _own_words(chat) + [item for item in asked if item.session == chat.session] + _to_open(chat, works)
    found += _outside_stuck(directory, {chat.session for chat in chats})
    found += [Item('offer', True, name=offer['name'], text=f'new session, start it: {offer["why"]}',
                   offer=offer['uuid'], has_row=False) for offer in offers]
    if not seated and (reports.raised or reports.undelivered):
        found.append(Item('reports', False, text=reports.words(), has_row=False))
    at_pc = sum(item.at_pc for item in found)
    return Needs(len(found), len(found) - at_pc, at_pc, _drawn(found))


def _chats(directory: Directory, files: Mapping[str, SessionFile]) -> list[_Chat]:
    """The coordinator first, then the running chats, then the closed ones."""
    def named(session: str, file: SessionFile | None) -> str:
        return directory.display.get(session) or (file.name if file is not None else None) or session[:8]
    open_in: dict[str, list[Row]] = {}  # a conversation open in two windows has two rows: still one chat
    for row in directory.running:
        if not row.empty:
            open_in.setdefault(row.session_id, []).append(row)
    running = [_Chat(session, named(session, file), file, any(row.coordinator for row in rows),
                     row=next(filter(_is_waiting, rows), rows[0]))
               for session, rows in open_in.items() for file in [directory.files.get(session)]]
    closed = [_Chat(entry.session_id, named(entry.session_id, file), file, entry.coordinator, entry=entry)
              for entry in directory.dormant for file in [files.get(entry.session_id)]]
    return sorted([*running, *closed], key=lambda chat: not chat.is_coordinator)


def grouped(directory: Directory, asks: list[Asked]) -> list[list[Asked]]:
    """`group_asks`, told which files are running chats' and which the coordinator's. A chat's file may still carry the
    id it had before a /clear."""
    running = {file.session_id for row in directory.running for file in [directory.files.get(row.session_id)]
               if file is not None}
    coordinator = {file.session_id for row in directory.running if row.coordinator
                   for file in [directory.files.get(row.session_id)] if file is not None}
    return group_asks(asks, running, coordinator)


def _ask_items(directory: Directory, chats: Sequence[_Chat]) -> list[Item]:
    chat_of = {chat.file.session_id: chat for chat in chats if chat.file is not None}
    asks = [(chat.file, ask) for chat in chats if chat.file is not None for ask in asks_on_user(chat.file.asks)]
    items = []
    for group in grouped(directory, asks):
        shown = chat_of[group[0][0].session_id]
        items.append(Item(
            'ask', all(ask.run or ask.at_pc or ask.dialog for _, ask in group), shown.session, shown.name,
            is_gone=shown.entry is not None and shown.entry.transcript_gone,
            group=tuple(group), also=tuple(chat_of[file.session_id].name for file, _ in group[1:]),
            now=any(_ask_waits(chat_of[file.session_id], ask) for file, ask in group),
            own=_own(shown, group[0][1])))
    return items


def _own(chat: _Chat, ask: Ask | None = None, text: str = '') -> dict | None:
    """None for a running chat and for the coordinator, running or closed: the board has its row."""
    if chat.entry is None or chat.is_coordinator:
        return None
    return {'name': chat.name, 'id': chat.session, 'why': ask.why if ask is not None else text,
            'run': ask.run if ask is not None else '', 'at': ask.at if ask is not None else '',
            'later': ask is not None and ask.later, 'gone': chat.entry.transcript_gone}


def ask_waits_now(ask: Ask, record: Record | None) -> bool:
    """A turn's question whose chat took no turn since: its prompt waits on the user's reply, no debt from earlier."""
    changed = record.status_updated_at if record is not None and record.status != 'busy' else None
    at = _parse_moment(ask.at)
    return ask.turn and changed is not None and at is not None and at >= changed - ASK_NOW_SLACK


def _ask_waits(chat: _Chat, ask: Ask) -> bool:
    if chat.row is None:
        return False
    return ask_waits_now(ask, chat.row.record) or (ask.dialog and _is_waiting(chat.row) and not _unverified(chat.row))


def _is_waiting(row: Row) -> bool:
    return row.record.status == 'waiting' if row.record is not None else row.status.startswith('waiting')


def _unverified(row: Row) -> bool:
    return row.status.endswith(', unverified')


def _own_words(chat: _Chat) -> list[Item]:
    """A running chat's stuck line on the user, and the prompt open in its window."""
    if chat.row is None:
        return []
    asks = asks_on_user(chat.file.asks) if chat.file is not None else []
    status = chat.file.status if chat.file is not None else None
    items = []
    if chat.file is not None and status is not None and stuck_on_user(status, chat.file.asks) and not any(
            ask_stands_for(status, ask) for ask in asks):
        items.append(Item('stuck', False, chat.session, chat.name, status.stuck))
    if _is_waiting(chat.row) and not any(ask.dialog for ask in asks):  # that ask is the prompt's item
        waited = chat.row.record.waiting_for if chat.row.record is not None else None
        what = f'waiting for {waited or "your answer in its window"}'
        unverified = _unverified(chat.row)
        items.append(Item('prompt', True, chat.session, chat.name,
                          f'may be {what} (its process could not be checked).' if unverified else f'{what}.',
                          now=not unverified, unverified=unverified, has_row=not chat.is_coordinator))
    return items


def _outside_stuck(directory: Directory, known: Collection[str]) -> list[Item]:
    """A chat outside Claude Code files no ask: a stuck line is how it puts a question to the user."""
    items = []
    for row in (*directory.antigravity, *directory.pi_sessions):
        if row.session_id in known or not row.stuck or row.stuck_on != 'user':
            continue
        file = directory.files.get(row.session_id)
        words = outside_words(row.stuck)
        at = file.status.at if file is not None and file.status is not None else ''
        items.append(Item('stuck', False, row.session_id, row.name, words, has_row=False, own={
            'name': row.name, 'id': row.session_id, 'why': words, 'run': '', 'at': at, 'later': False, 'gone': False,
            'outside': True}))
    return items


def _to_open(chat: _Chat, works: Mapping[str, Work]) -> list[Item]:
    """Never the coordinator: starting it is the day's step, no debt of the user's."""
    work = works.get(chat.session, NO_WORK)
    if chat.entry is None or chat.is_coordinator or not open_me(work, chat.entry.transcript_gone):
        return []
    text = open_me_text(chat.name, work)
    return [Item('open', True, chat.session, chat.name, text, own=_own(chat, text=text))]


def _drawn(items: Sequence[Item]) -> tuple[Item, ...]:
    """Questions, then what only the PC can do, or that part first while something there waits this moment. A part keeps
    a chat's items together: the chats that wait this moment first, and in a chat what waits."""
    parts = [[item for item in items if item.at_pc is at_pc] for at_pc in (False, True)]
    if any(item.now for item in parts[1]):
        parts.reverse()
    out: list[Item] = []
    for part in parts:
        waits = {item.session for item in part if item.now}
        place = {session: number for number, session in enumerate(dict.fromkeys(item.session for item in part))}
        out += sorted(part, key=lambda item: (item.session not in waits, not item.session, place[item.session],
                                              not item.now))
    return tuple(out)


def reports_of(raised: Sequence[Mapping], refused: Iterable[Mapping]) -> Reports:
    """`raised`: raised_data; `refused`: refused_rows, whoever reads the board. A message sent again was delivered."""
    dated = [row for row in raised if row['at']]  # a GitHub issue may come without its date
    oldest = min(dated, key=lambda row: row['at'], default=raised[0] if raised else None)
    return Reports(len(raised), sum(not row['resent'] for row in refused),
                   {'title': oldest['title'], 'at': oldest['at']} if oldest is not None else None)


def read_reports(root: Path, directory: Directory, now: datetime) -> Reports:
    import sessions_notes  # these parts stand above this one
    from sessions_raised import raised_data
    return reports_of(raised_data(root, directory.root, _open_jobs(directory.root)),
                      sessions_notes.refused_rows(root, directory.root, directory, now))


def _open_jobs(project: Path) -> Iterable[Mapping]:
    """Read only once asked for: only Sinter's own project has an issue a job's title can take."""
    with _reading(project) as conn:
        rows = store.jobs_not_dropped(conn) if conn is not None else []
    for row in rows:
        if row['closed_at'] is None:
            yield {'title': row['title']}


def read_needs(root: Path, directory: Directory, files: Mapping[str, SessionFile], now: datetime,
               records: list[Record] | None = None) -> Needs:
    """`needs` for a caller without a board: it reads the rest. `records`: as board_offers'; the digest has none, so it misses
    the new chat for the seat that was offered to a Claude chat now closed."""
    from sessions_offer_start import board_offers  # stands above this part
    seated = project_seat(directory.root)
    works = session_work(directory.root, directory, seated.record if seated is not None else None, now, files)
    return needs(directory, files, works, board_offers(root, directory.root, now, records),
                 read_reports(root, directory, now), seated is not None)
