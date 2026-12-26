"""What people and chats read about a building role whose work moves with its seat: its shelf's name, its open jobs,
the fields a role line has of them, and the coordinator's lines about one nobody holds. Read-only. Imports
sessions_role_standby, never the reverse."""
from __future__ import annotations

import dataclasses
import sys
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import role_note_text as note_text
from role_fence import ROLE_PREFIX
import sessions_fold
import sessions_msg_store as msg_store
import sessions_role_codex as codex
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
from sessions_base import _parse_moment, Refusal, SHELF_PREFIX, Who
from sessions_command_words import SHORT_ID
from sessions_park import park_key
from sessions_role_standby import is_standby

if TYPE_CHECKING:
    from sessions_directory import Directory
    from sessions_files import SessionFile

LONG_RESERVED = timedelta(days=1)
RESERVED_LONG = '{role} has waited for {chat} since {since}{jobs}: {way}'
CLAIMS_IT = 'have {chat} claim it, or the user moves it'
USER_OPENS = 'the user opens that chat and says: take over {role}, or the user moves it'  # Codex: no message wakes it
HAS_LEFT = f'that chat has left the message box. {codex.KEPT_FOR_NONE}'
LEFT = ('{jobs} {are} left on its shelf though {chat} holds it. In {chat}: sessions.py role release {role}, then '
        'sessions.py role claim {role}.')
OWN_GO_TOO = ' Its own jobs go along unless the release names them: --mine j1,j2.'
LEFT_UNLINKED = '{jobs} {are} on its shelf. '
NOT_A_CHAT = '{label} is a role, not a chat: wait for its claim.'
NOT_RUNNING = '{chat}, which holds {role}, is not running.'
NEVER_HELD = ('{role} is a role nobody holds, and it has no list for work yet: claim it first (sessions.py role claim '
              '{role}), or name a chat.')
OUT_OF_REACH = '{role} is held by {member}, which has no list for work here: name a chat.'
NEXT_CLAIM = 'The next chat that claims it gets it.'  # said of work put on a shelf
NO_ROLE = 'No role that takes work is called {name} here.'
BOTH = '{role} is a role, and {chats}. For the role: role:{role}. For the chat, the start of its id: {ids}.'
SAME_NAME = '{role} is the role, {state}. {chats}: name {it} by its id, {ids}.'
NOBODY = 'nobody holds it'
WAITS_FOR = 'waiting for {chat}'
NAMELESS = 'a chat with no name'
NOT_HELD = '{label}, {jobs}: choose a chat to claim it'
LINES_UNREAD = 'Roles that wait for a chat: they could not be read.'


def shelf_label(conn: store.Connection, role: str) -> str:
    """How the role's shelf reads wherever an owner's or a waited-on chat's name stands; a held role's own name."""
    seat = roles.binding(conn, role)
    return role if seat is not None and seat.holder is not None else f'{role} ({_vacancy(conn, role)})'


def _vacancy(conn: store.Connection, role: str) -> str:
    seat = roles.binding(conn, role)
    return (WAITS_FOR.format(chat=work.chat_shown(conn, role, seat.reserved_for)) if seat is not None and
            seat.reserved_for else NOBODY)


def shelf_labels(conn: store.Connection) -> dict[str, str]:
    """Every shelf's conversation id -> its label."""
    with store.classified(conn.path):
        found = [row['conversation_id'] for row in conn.execute(
            'SELECT conversation_id FROM sessions WHERE conversation_id GLOB ? ORDER BY id', (SHELF_PREFIX + '*',))]
    return {shelf: shelf_label(conn, shelf.removeprefix(SHELF_PREFIX)) for shelf in found}


def unlisted_labels(conn: store.Connection) -> dict[str, str]:
    """The rows with work that no listing shows, by conversation id, as people read them: shelves and Codex chats."""
    return {**shelf_labels(conn), **codex.chat_labels(conn)}


# -- a role's name where a chat's is asked for ------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class _NamedRole:
    role: str
    is_held: bool
    holder: int | None  # the row of the chat that holds it; None: nobody, or a holder without a list for work
    has_shelf: bool
    chats: dict[str, int | None]  # every chat that goes by the role's name now: its id -> its row
    answers: bool  # the role before those chats: none, or a member of it, as the chat that handed it on

    @property
    def others(self) -> list[str]:
        return [chat for chat, row in self.chats.items() if row is None or row != self.holder]


def named_chat(directory: Directory, name: str, *, shelf: bool = False, **how) -> Who:
    """resolve_session (`how`: its flags) where work or a wait is put on a chat. A building role's name, or
    `role:<name>`, gives its holder; nobody holds it: its shelf with `shelf`, else a Refusal. Only an id start comes
    before the role. A chat chooses its own name: one that is no member never gets the work of a role with a holder or
    a shelf, by a name of now, a former or a merged one. Called once the command has claimed its project: the seat
    read here is then the one its write meets."""
    from sessions_files import _reading, load_session_files  # call time, all: they sit above this module
    from sessions_harness import _pool_ids
    from sessions_resolve import resolve_session, UnknownSession
    typed = name.strip()
    as_role = typed[:len(ROLE_PREFIX)].casefold() == ROLE_PREFIX
    called = typed[len(ROLE_PREFIX):].strip() if as_role else typed
    with _reading(directory.root) as conn:
        if conn is None or work.building_role(conn, called) is None:
            if as_role:
                raise Refusal(NO_ROLE.format(name=note_text.one_line(called)))
            return resolve_session(directory, name, **how)
        files = how.get('files') or load_session_files(directory.root)
        if not as_role and len(typed) >= SHORT_ID and any(chat.casefold().startswith(typed.casefold())
                                                          for chat in _pool_ids(directory, files)):
            return resolve_session(directory, name, **how)
        found = _named_role(conn, directory, called, files)
        assert found is not None  # building_role found it above
        if as_role or found.answers:
            return _role_answer(conn, directory, found, shelf, as_role, files, how)
        if found.holder is not None or found.has_shelf:
            raise Refusal(_both(directory, found, files))
        if (refused := _out_of_reach(conn, found)) is not None:
            raise Refusal(_with_others(conn, directory, found, files, refused))
        try:  # nobody holds it and nothing waits for it: the name is the chat's
            return resolve_session(directory, name, **how)
        except UnknownSession:  # kept as one: `grant` then says of a closed chat that it is not running
            raise UnknownSession(_with_others(conn, directory, found, files,
                                              NEVER_HELD.format(role=found.role))) from None


def _named_role(conn: store.Connection, directory: Directory, name: str,
                files: Mapping[str, SessionFile]) -> _NamedRole | None:
    role = work.building_role(conn, name)
    if role is None:
        return None
    seat, has_shelf = roles.binding(conn, role), work.shelf_row(conn, role) is not None
    holder = _holder_row(roles.member(conn, role, seat.holder)) if seat is not None and seat.holder else None
    chats = {chat: _row(conn, directory, chat, files) for chat in _chats_called(directory, role, files)}
    members = {member.session_row for member in roles.members(conn, role) if member.left_at is None} - {None}
    is_held = seat is not None and seat.holder is not None
    return _NamedRole(role, is_held, holder, has_shelf, chats, (holder is not None or has_shelf) and (
        not chats or any(row in members for row in chats.values())))


def _holder_row(holder: roles.Member | None) -> int | None:
    """work.row_of, a Pi chat's own row too: it takes work, though no role's work moves to it."""
    row = work.row_of(holder)
    if row is None and holder is not None and holder.session_row is not None and (  # a row: row_of has read the table
            msg_store.membership(holder.harness) == msg_store.EXTENSION_JOIN):
        return holder.session_row
    return row


def _row(conn: store.Connection, directory: Directory, chat: str, files: Mapping[str, SessionFile]) -> int | None:
    return store.key_of(conn, park_key(chat, directory.files.get(chat) or files.get(chat)))


def _chats_called(directory: Directory, name: str, files: Mapping[str, SessionFile]) -> list[str]:
    """The ids of the chats that go by `name` now, closed ones and long closed ones too, whatever a command reaches:
    the same name then means the same in each."""
    listed = [(row.session_id, row.name) for row in (*directory.running, *directory.antigravity, *directory.pi_sessions,
                                                     *directory.dormant, *directory.old)]
    known = {chat for chat, _ in listed} | set(directory.aliases)
    listed += [(chat, file.name) for chat, file in files.items() if chat not in known]
    return [chat for chat, now in dict(listed).items()
            if chat not in directory.merged.ids and (now or '').casefold() == name.casefold()]


def _role_answer(conn: store.Connection, directory: Directory, found: _NamedRole, shelf: bool, as_role: bool,
                 files: Mapping[str, SessionFile], how: Mapping) -> Who:
    """The role's holder or its shelf; either way, a Refusal too, the other chats of its name are told by their ids."""
    try:
        who = _role_chat(conn, directory, found, shelf, how)
    except Refusal as refused:
        raise Refusal(_with_others(conn, directory, found, files, str(refused))) from None
    if found.holder is None:
        state = _vacancy(conn, found.role)
    elif not as_role and not found.has_shelf and found.chats and not found.others:
        return who  # the one chat of that name holds a role that never moved: its own name says as much
    else:
        who, state = dataclasses.replace(who, role=f'{found.role} ({who.name} holds it)'), f'held by {who.name}'
    if found.others:  # beside the output, as the resolver says a changed name
        print(_same_name(directory, found, files, state), file=sys.stderr)
    return who


def _role_chat(conn: store.Connection, directory: Directory, found: _NamedRole, shelf: bool, how: Mapping) -> Who:
    """The role's holder, looked up by id in the pool the command reaches, or its shelf. Refusal: neither takes this."""
    from sessions_resolve import resolve_session, UnknownSession
    role = found.role
    if (refused := _out_of_reach(conn, found)) is not None:
        raise Refusal(refused)
    if found.holder is None:
        if not found.has_shelf:  # never made here: a shelf changes what the first claim does
            raise Refusal(NEVER_HELD.format(role=role))
        if not shelf:
            raise Refusal(NOT_A_CHAT.format(label=shelf_label(conn, role)))
        return Who(role, SHELF_PREFIX + role, shelf_label(conn, role))
    chat = store.conversation_of(conn, found.holder) or ''
    try:
        return resolve_session(directory, directory.aliases.get(chat, chat), **how)
    except UnknownSession:
        raise Refusal(NOT_RUNNING.format(chat=note_text.one_line(work.name_of(conn, found.holder)),
                                         role=role)) from None


def _with_others(conn: store.Connection, directory: Directory, found: _NamedRole, files: Mapping[str, SessionFile],
                 refusal: str) -> str:
    if not found.others:
        return refusal
    seat = roles.binding(conn, found.role)
    state = (_vacancy(conn, found.role) if seat is None or seat.holder is None else
             f'held by {work.chat_name(conn, found.role, seat.holder)}')
    return f'{refusal}\n{_same_name(directory, found, files, state)}'


def _same_name(directory: Directory, found: _NamedRole, files: Mapping[str, SessionFile], state: str) -> str:
    is_one = len(found.others) == 1
    return SAME_NAME.format(role=found.role, state=state, chats=f"The chat{'' if is_one else 's'} called {found.role}",
                            it='it' if is_one else 'each', ids=_ids_text(directory, found, files))


def _out_of_reach(conn: store.Connection, found: _NamedRole) -> str | None:
    """Why the role's holder takes no work by a command that names a chat: a Codex chat, or no row; None: it does, or
    nobody holds the role."""
    if (with_codex := codex.held_by(conn, found.role)) is not None:
        return with_codex
    seat = roles.binding(conn, found.role)
    if found.holder is None and seat is not None and seat.holder is not None:
        return OUT_OF_REACH.format(role=found.role, member=seat.holder)
    return None


def _both(directory: Directory, found: _NamedRole, files: Mapping[str, SessionFile]) -> str:
    chats = (f'{len(found.others)} chats that are no members of it are called so too' if len(found.others) > 1 else
             'a chat that is no member of it is called so too')
    return BOTH.format(role=found.role, chats=chats, ids=_ids_text(directory, found, files))


def _ids_text(directory: Directory, found: _NamedRole, files: Mapping[str, SessionFile]) -> str:
    from sessions_harness import session_word  # call time, as named_chat's
    return ', '.join(session_word(None, chat, directory, files) for chat in found.others)


def is_name_shared(directory: Directory, who: Who) -> bool:
    """Another chat than `who` goes by its name now."""
    from sessions_files import load_session_files
    files = load_session_files(directory.root)
    return any(chat != who.session_id for chat in _chats_called(directory, who.name, files))


def typed_name(directory: Directory, name: str | None, session_id: str, files: Mapping[str, SessionFile]) -> str | None:
    """What a printed command may say for the chat under `session_id`: its name; `role:<name>` for a shelf; None where
    a role answers to that name and leads elsewhere, so the id must stand there."""
    from sessions_files import _reading
    if session_id.startswith(SHELF_PREFIX):
        return ROLE_PREFIX + session_id.removeprefix(SHELF_PREFIX)
    if not name:
        return name
    with _reading(directory.root) as conn:
        try:
            found = _named_role(conn, directory, name, files) if conn is not None else None
        except Refusal:  # a damaged harness table: the id is right whatever it says
            return None
        if found is None or conn is None or not (found.has_shelf or found.is_held):
            return name
        is_holder = found.holder is not None and _row(conn, directory, session_id, files) == found.holder
        return name if found.answers and is_holder else None


def role_jobs(conn: store.Connection, role: str) -> tuple[list[int], list[str]]:
    """The role's open jobs, wherever its work is, and the other building roles they may belong to: a
    holder of two has one list."""
    row = work.work_row(conn, role)
    if row is None:
        return [], []
    own = work.own_jobs(conn, row)
    return ([number for number in work.open_ids(conn, row) if number not in own],
            [name for name in work.building_seats(conn, row) if name != role])


def count_text(numbers: list[int]) -> str:
    return f"{len(numbers)} open job{'' if len(numbers) == 1 else 's'}"


def left_line(conn: store.Connection, role: str) -> str | None:
    """The role's jobs that did not follow its seat, on the shelf of a held role or with a Codex chat, and what brings
    them back; None: it has none."""
    seat, jobs, lines = roles.binding(conn, role), work.left_on_shelf(conn, role), codex.left_lines(conn, role, count_text)
    if seat is not None and seat.holder is not None and jobs:
        holder = roles.member(conn, role, seat.holder)
        is_codex = codex.reads_as_codex(holder)
        way = LEFT + ('' if is_codex else OWN_GO_TOO)
        if is_codex and holder is not None and holder.session_row is None:  # its release would be refused
            way = LEFT_UNLINKED + codex.HOLDS_UNLINKED
        lines.insert(0, way.format(jobs=count_text(jobs), are='is' if len(jobs) == 1 else 'are', role=role,
                                   chat=work.chat_shown(conn, role, seat.holder), member=seat.holder))
    return ' '.join(lines) or None


def seat_work(conn: store.Connection, role: str) -> dict | None:
    """What `role show` adds for a role whose work moves with its seat: its open jobs, its members' chats by name and
    which of them are on standby. None: a role that never moved, shown as before."""
    if not work.carries_work(conn, role):
        return None
    jobs, others = role_jobs(conn, role)
    current = [member for member in roles.members(conn, role) if not member.left_at]
    return {'openJobs': jobs, 'jobsSharedWith': others, 'leftOnShelf': left_line(conn, role),
            'names': {member.member_id: work.chat_name(conn, role, member.member_id) for member in roles.members(conn, role)},
            'standby': [member.member_id for member in current if is_standby(conn, role, member.session_row)]}


def seat_lines(view: Mapping) -> list[str]:
    """`role show`'s first lines for such a role."""
    holder, waits_for, since, moves = view['holder'], view['reservedFor'], view['since'], view['work']
    if holder:
        held = f"held by {moves['names'].get(holder['member'], holder['member'])} ({holder['harness']})"
    else:
        tools = {member['member']: member['harness'] for member in view['members']}
        named = note_text.named_with_tool(moves['names'].get(waits_for, waits_for), tools.get(waits_for))
        held = WAITS_FOR.format(chat=named) if waits_for else NOBODY
    said = note_text.one_line(f"{view['role']}: {held} since {note_text.short_moment(since)}, revision {view['revision']}")
    others = moves['jobsSharedWith']
    shared = f", {' and '.join(others)}'s among them" if others and moves['openJobs'] else ''
    handles = f" ({work.handles(moves['openJobs'])})" if moves['openJobs'] else ''
    left = [f"  {moves['leftOnShelf']}"] if moves['leftOnShelf'] else []
    return [said, f"  {count_text(moves['openJobs'])}{handles}{shared}", *left]


# -- the fields of a role line -----------------------------------------------------------------------------------------

def line_fields(conn: store.Connection, role: str, members: Sequence[roles.Member]) -> tuple[dict, dict[str, dict]]:
    """What a role line says of the role's work, and of each member's chat by member id: numbers, names and marks, never
    a job's title or a part of a conversation id. A role with powers, or one of which any of it cannot be read: all
    empty, the line itself stands."""
    of_role: dict = {'openJobs': None, 'sharedWith': [], 'shownAs': None}
    of_chats: dict[str, dict] = {member.member_id: {'chatName': None, 'standby': False, 'ownJobs': 0}
                                 for member in members}
    if not work.is_building(role):
        return of_role, of_chats
    try:
        return _role_fields(conn, role), {member.member_id: _chat_fields(conn, member) for member in members}
    except Exception:
        return of_role, of_chats


def _shown_count(conn: store.Connection, jobs: Collection[int]) -> int:
    """The jobs a board lists: a folded one is seen in the job it folds under. `role show` names it all the same, as a
    move takes it along."""
    return len(set(jobs) - set(sessions_fold.open_folds(conn)))


def _role_fields(conn: store.Connection, role: str) -> dict:
    jobs, others = role_jobs(conn, role)
    seat = roles.binding(conn, role)
    waits_for = seat.reserved_for if seat is not None else None
    vacancy = WAITS_FOR.format(chat=_named_without_id(conn, role, waits_for)) if waits_for else NOBODY
    return {'openJobs': _shown_count(conn, jobs) if work.work_row(conn, role) is not None else None,
            'sharedWith': others, 'shownAs': vacancy if seat is None or seat.holder is None else None}


def _chat_fields(conn: store.Connection, member: roles.Member) -> dict:
    row = member.session_row
    waits = member.left_at is None and is_standby(conn, member.role, row)
    return {'chatName': _real_name(conn, _holder_row(member)), 'standby': waits,
            'ownJobs': _own_count(conn, member.role, row) if waits and row is not None else 0}


def _own_count(conn: store.Connection, role: str, row: int) -> int:
    """A standby chat's open jobs. All are its own, listed so or not, unless an older copy of this program released the
    role and left its jobs there."""
    jobs = set(work.open_ids(conn, row))
    return _shown_count(conn, jobs & work.own_jobs(conn, row) if work.work_row(conn, role) == row else jobs)


def _real_name(conn: store.Connection, row: int | None) -> str | None:
    """The row's name now; None: it has none, or one made of its conversation id."""
    if row is None:
        return None
    with store.classified(conn.path):
        found = conn.execute('SELECT name FROM sessions WHERE id = ?', (row,)).fetchone()
    name = note_text.one_line(found['name'] or '') if found is not None else ''
    has_id = any(chat[:SHORT_ID].casefold() in name.casefold() for chat in work.ids_of(conn, row))
    return None if has_id or not name else name


def _named_without_id(conn: store.Connection, role: str, member_id: str) -> str:
    member = roles.member(conn, role, member_id)
    label = member.label if member is not None and member.label != member_id else None  # a chat with no name joins so
    name = _real_name(conn, _holder_row(member)) or label or NAMELESS
    return note_text.note_writer(conn, role, member_id, name)


def waiting_lines(project: Path, now: datetime) -> list[str]:
    """coordinator_lines for the text board, which never fails for them."""
    from sessions_files import _reading  # call time, as named_chat's
    try:
        with _reading(project) as conn:
            return coordinator_lines(conn, now) if conn is not None else []
    except Exception:
        return [LINES_UNREAD]


def coordinator_lines(conn: store.Connection, now: datetime) -> list[str]:
    """One line for each seat reserved for over a day, each role nobody holds with open jobs, each held one with jobs
    left on its shelf. A shorter reservation is the usual move under way: no line."""
    lines = []
    for role in (shelf.removeprefix(SHELF_PREFIX) for shelf in shelf_labels(conn)):
        seat = roles.binding(conn, role)
        if (left := left_line(conn, role)) is not None:
            lines.append(f'{role}: {left}')
        if seat is None or seat.holder is not None:
            continue
        jobs, _ = role_jobs(conn, role)
        since = _parse_moment(seat.since)
        if seat.reserved_for is None and jobs:
            lines.append(NOT_HELD.format(label=shelf_label(conn, role), jobs=count_text(jobs)))
        elif seat.reserved_for is not None and since is not None and now - since > LONG_RESERVED:
            chat = work.chat_shown(conn, role, seat.reserved_for)
            kept_for = roles.member(conn, role, seat.reserved_for)
            way = (HAS_LEFT if kept_for is not None and msg_store.chat_gone(conn, kept_for.chat_member) else
                   USER_OPENS if codex.reads_as_codex(kept_for) else CLAIMS_IT)
            lines.append(RESERVED_LONG.format(
                role=role, chat=chat, jobs=f', {count_text(jobs)}' if jobs else '', way=way.format(chat=chat, role=role),
                since=note_text.short_moment(seat.since)))
    return lines
