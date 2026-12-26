"""A chat on standby: an active member of a building role whose work moves with its seat, while another chat, or nobody,
holds that seat. Work put on it by its old name would stay there unseen, so every place that puts work on a chat asks
here first, on the connection it writes with and before its first write (a Refusal commits what came before it). Its
own jobs stay possible. Imports sessions_role_work, never the reverse; what sits above it is imported at the call."""
from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import role_identity as identity
import sessions_fold
import sessions_role_codex as codex
import sessions_role_store as roles
import sessions_role_work as work
import sessions_seat
import sessions_store as store
from role_fence import ROLE_PREFIX
from role_note_text import released_by
from sessions_base import command_word, DATABASE, grant_job_ids, Refusal, SHELF_PREFIX, Who
from sessions_files import _reading, SessionFile
from sessions_park import park_key
from sessions_route import Label

if TYPE_CHECKING:
    from sessions_directory import Directory

LEAVE = ' If {name} is done with {role} for good: sessions.py role leave {role}, in its own chat.'
STANDBY = '{name} does not hold {role}: {holder} ({harness}) does. Name that chat.' + LEAVE
STANDBY_CODEX = '{name} does not hold {role}. {with_codex}' + LEAVE
HELD_BY_CODEX = '{name} does not hold {role}: the Codex chat {holder} does.' + LEAVE  # where no work is offered
# A chat about to become one with another, while a chat of another tool holds a role of it
OTHER_TOOL = ('{name} is a member of {role}, which the {harness} chat {holder} holds, and a role never ends up with two '
              'tools. Let a Claude chat hold {role} again first. Or, if {name} is done with {role}: sessions.py role '
              'leave {role}, in its own chat, started again if it is closed.')
STANDBY_ENDS = '{name}: on standby for {role}, {state}; that membership ends, {new_name} does not take it over'
STANDBY_ENDS_KEPT = ('{name}: on standby for {role}, which is kept for it; that membership ends, and {role} is kept for '
                     '{new_name}. To take it, there: sessions.py role join {role}, then sessions.py role claim {role}')
KEPT_MOVES = '{role} is kept for {name}: it is kept for {new_name} from now on. To take it, there: {steps}'
JOIN_THERE, CLAIM_IT = 'sessions.py role join {role}, then ', 'sessions.py role claim {role}'
HOLDER_MOVES = '{name} holds {role}: {new_name} holds it from now on'
MEMBER_MOVES = '{name} is a member of {role}: {new_name} takes that place'
STANDBY_LATER = ', and once it holds no role itself, it gets no new work until it leaves {role} or holds it'
STANDBY_VACANT = '{name} does not hold {role}, and nobody does yet{reserved}: wait for its claim{claim}.'
CLAIM_THERE = ' or, in {name}: sessions.py role claim {role}'
# To the standby chat itself, about work it was about to file under its own name
OWN_STANDBY = ('You do not hold {role}: {holder} ({harness}) does. Work for {role}: tell its sender to give it to '
               '{holder}. Your own work: sessions.py job new "<title>".')
OWN_VACANT = ('You do not hold {role}, and nobody does yet{reserved}. Work for {role}: tell its sender to wait for the '
              'next holder{claim}. Your own work: sessions.py job new "<title>".')
OWN_WITH_CODEX = ('You do not hold {role}. {with_codex} Work for {role}: tell its sender so. Your own work: sessions.py '
                  'job new "<title>".')
CLAIM_HERE = ', or take the role: sessions.py role claim {role}'
# After either, where the chat's own work was not told apart
NAME_THE_JOB = ' For {name}\'s own work, name its open job in --tasks: j<id>.'
NAME_INTO = ' For {name}\'s own work, name its open job: Into j<N>:.'
OWN_BY_ITSELF = ' For {name}\'s own work, {name} runs this itself.'
# To a reader outside the project: no role, which may be a private name
OUTSIDE = '{name} takes no new work: send it to {holder}.'
OUTSIDE_VACANT = '{name} takes no new work now: ask the coordinator.'
REOPENED = 'j{number} is open again with {name}, which does not hold {role}. To hand it over, from {name}: {steps}'
REOPENED_VACANT = ('j{number} is open again with {name}, which does not hold {role}. Once a chat has claimed {role}, '
                   'from {name}: {steps}')
REOPENED_STAYS = ('j{number} is open again with {name}, which does not hold {role}. It is outside work and stays with '
                  '{name}: tell {told}.')
REOPENED_CODEX = ('j{number} is open again with {name}, which does not hold {role}. It stays with {name} until {role} is '
                  'back there. {with_codex}')


@dataclass(frozen=True)
class Standby:
    role: str
    holder: str | None  # names as a person reads them, harness too
    harness: str | None
    reserved_for: str | None
    may_claim: bool  # not while the seat waits for another chat, but for the one that released it
    with_codex: str | None = None  # a Codex chat holds it: how work reaches that chat


# -- who is on standby -----------------------------------------------------------------------------------------------

def _coordinates(conn: store.Connection, row: int) -> bool:
    data = store.read_coordinator(conn) or {}
    if data.get('holder'):
        return store.key_of(conn, data['holder']) == row
    seat = sessions_seat.seat_of(conn)
    return seat is not None and seat.chat is not None and store.key_of(conn, seat.chat) == row


def _joined_roles(conn: store.Connection, row: int) -> list[str]:
    with store.classified(conn.path):
        return [each['role'] for each in conn.execute(
            'SELECT role FROM role_members WHERE session_row = ? AND left_at IS NULL ORDER BY role', (row,))]


def _waiting_roles(conn: store.Connection, row: int) -> list[str]:
    """The building roles row `row` is on standby for; none while it holds one or is the coordinator: what reaches it
    then is meant for that seat."""
    waiting = [role for role in _joined_roles(conn, row) if work.carries_work(conn, role)]
    return waiting if waiting and not work.building_seats(conn, row) and not _coordinates(conn, row) else []


def _holder(conn: store.Connection, role: str) -> roles.Member | None:
    seat = roles.binding(conn, role)
    return roles.member(conn, role, seat.holder) if seat is not None and seat.holder else None


def is_standby(conn: store.Connection, role: str, row: int | None) -> bool:
    return row is not None and role in _waiting_roles(conn, row)


def is_waiting(conn: store.Connection, rows: Collection[int]) -> bool:
    """Whether the chat with these rows (more than one after a /clear) is on standby. Unreadable: no, as for a chat
    that is no member."""
    try:
        return (any(_waiting_roles(conn, row) for row in rows)
                and not any(work.building_seats(conn, row) for row in rows))
    except Exception:
        return False


def roles_of_chats(conn: store.Connection) -> dict[str, list[str]]:
    """Every conversation id of a chat with roles, former ones too -> the roles it holds, then those it is on standby
    for."""
    with store.classified(conn.path):
        held = conn.execute(
            'SELECT m.session_row AS row, b.role FROM role_bindings AS b JOIN role_members AS m ON m.role = b.role AND '
            'm.member_id = b.holder WHERE m.session_row IS NOT NULL ORDER BY b.role').fetchall()
        joined = conn.execute('SELECT DISTINCT session_row AS row FROM role_members WHERE session_row IS NOT NULL AND '
                              'left_at IS NULL').fetchall()
    found: dict[int, list[str]] = {}
    for each in held:
        found.setdefault(each['row'], []).append(each['role'])
    for each in joined:
        found.setdefault(each['row'], []).extend(_waiting_roles(conn, each['row']))
    return {chat: names for row, names in found.items() if names for chat in work.ids_of(conn, row)}


def chat_roles(project: Path, files: Mapping[str, SessionFile]) -> Callable[[str], Sequence[str]]:
    """space_of's `role_names` for a chat by its conversation id, all read here once. `files`: the running chats', as a
    chat after a /clear is still stored under its former id. Unreadable: no roles, a space list then goes by names."""
    try:
        with _reading(project) as conn:
            found = roles_of_chats(conn) if conn is not None else {}
    except Exception:
        found = {}
    return lambda chat: found.get(park_key(chat, files.get(chat)), ())


def role_states(project: Path, names: Collection[str]) -> dict[str, str]:
    """Those of `names` that are building roles, casefolded -> `role`, or `role, held by <chat>`. Unreadable: none."""
    try:
        with _reading(project) as conn:
            if conn is None:
                return {}
            found = {name.casefold(): work.building_role(conn, name) for name in names}
            return {name: _role_state(conn, role) for name, role in found.items() if role is not None}
    except Exception:
        return {}


def _role_state(conn: store.Connection, role: str) -> str:
    seat = roles.binding(conn, role)
    return f'role, held by {work.chat_name(conn, role, seat.holder)}' if seat is not None and seat.holder else 'role'


def _standby(conn: store.Connection, role: str, row: int) -> Standby:
    seat, holder = roles.binding(conn, role), _holder(conn, role)
    waits_for = seat.reserved_for if seat is not None else None
    return Standby(role, work.chat_name(conn, role, holder.member_id) if holder is not None else None,
                   holder.harness.capitalize() if holder is not None else None,
                   work.chat_shown(conn, role, waits_for) if waits_for else None,
                   _may_claim(conn, role, row, seat), codex.held_by(conn, role))


def _may_claim(conn: store.Connection, role: str, row: int, seat: roles.Binding | None) -> bool:
    member = next((found for found in roles.members(conn, role) if found.session_row == row and found.left_at is None), None)
    if member is None:
        return False
    if codex.reads_as_codex(member):  # it claims only what is kept for it
        return codex.claim_refusal(conn, role, member.member_id, seat) is None
    return (seat is None or seat.reserved_for in (None, member.member_id)
            or released_by(conn, role, member.member_id, seat.revision))


def standby_of(conn: store.Connection, row: int | None) -> Standby | None:
    """The role row `row` is on standby for (the first by name); None: it is not."""
    waiting = _waiting_roles(conn, row) if row is not None else []
    return _standby(conn, waiting[0], row) if waiting and row is not None else None


def _words(standby: Standby, name: str, held: str = STANDBY, vacant: str = STANDBY_VACANT,
           claim: str = CLAIM_THERE, held_by_codex: str = STANDBY_CODEX) -> str:
    if standby.with_codex is not None:
        return held_by_codex.format(name=name, role=standby.role, holder=standby.holder, with_codex=standby.with_codex)
    if standby.holder is not None:
        return held.format(name=name, role=standby.role, holder=standby.holder, harness=standby.harness)
    reserved = f' (reserved for {standby.reserved_for})' if standby.reserved_for else ''
    return vacant.format(name=name, role=standby.role, reserved=reserved,
                         claim=claim.format(name=name, role=standby.role) if standby.may_claim else '')


# -- the guards ------------------------------------------------------------------------------------------------------

def refusal_for(conn: store.Connection, conversation_id: str, name: str) -> str | None:
    """Why work for the chat under `conversation_id` is refused; None: it is not on standby."""
    found = standby_of(conn, store.key_of(conn, conversation_id))
    if found is None:
        return None
    return _words(found, f'chat {name}' if name.casefold() == found.role else name)  # never "terrain does not hold terrain"


def refuse_standby(conn: store.Connection, conversation_id: str, name: str, own_work: str = '') -> None:
    """Refusal when the chat under `conversation_id` is on standby. `own_work`: the way on for its own work."""
    if (refusal := refusal_for(conn, conversation_id, name)) is not None:
        raise Refusal(refusal + own_work.format(name=name))


def _kept_under(directory: Directory, who: Who, files: Mapping[str, SessionFile] | None = None) -> str:
    """The id a named chat's work is kept under. `files`: every record read, where the chat may be one that does not
    run."""
    return park_key(who.session_id, directory.files.get(who.session_id) or (files or {}).get(who.session_id))


def refuse_named(conn: store.Connection, directory: Directory, who: Who,
                 files: Mapping[str, SessionFile] | None = None, own_work: str = '') -> None:
    """refuse_standby for the chat a command names."""
    refuse_standby(conn, _kept_under(directory, who, files), who.name, own_work)


def refuse_filing(conn: store.Connection, conversation_id: str, name: str, label: Label) -> None:
    """refuse_standby for a message `queue` files, but for a note into an open job the chat has: its own work."""
    if label.kind == 'into' and label.job is not None:
        found, row = store.job(conn, label.job), store.key_of(conn, conversation_id)
        if found is not None and found['closed_at'] is None and found['owner'] == row:
            return
    refuse_standby(conn, conversation_id, name, NAME_INTO)


def refuse_own_filing(conn: store.Connection, conversation_id: str, label: Label | None = None) -> None:
    """refuse_standby where the chat files work under itself: the words speak to it. A note is let through."""
    found = standby_of(conn, store.key_of(conn, conversation_id)) if label is None or label.kind == 'work' else None
    if found is not None:
        raise Refusal(_words(found, '', OWN_STANDBY, OWN_VACANT, CLAIM_HERE, OWN_WITH_CODEX))


def refuse_from_outside(conn: store.Connection, conversation_id: str, name: str, shown: Callable[[int], str]) -> None:
    """refuse_standby for a reader outside the project. `shown`: a sessions row's name as that reader may see it; a
    holder without a row, or a Codex chat, takes no outside work."""
    row = store.key_of(conn, conversation_id)
    waiting = _waiting_roles(conn, row) if row is not None else []
    if not waiting:
        return
    holder = _holder(conn, waiting[0])
    if holder is None or holder.session_row is None or codex.is_codex_row(conn, holder.session_row):
        raise Refusal(OUTSIDE_VACANT.format(name=name))
    raise Refusal(OUTSIDE.format(name=name, holder=shown(holder.session_row)))


def refuse_grant(conn: store.Connection, directory: Directory, who: Who, tasks: str) -> None:
    """A standby chat is cleared for its own open jobs only: refused when `tasks` names another's, or no open job at
    all (free text may be the role's work)."""
    conversation_id = _kept_under(directory, who)
    row = store.key_of(conn, conversation_id)
    with store.classified(conn.path):
        owners = [found['owner'] for number in grant_job_ids(tasks) if (found := conn.execute(
            'SELECT owner FROM jobs WHERE id = ? AND closed_at IS NULL', (number,)).fetchone()) is not None]
    if not owners or any(owner != row for owner in owners):
        refuse_standby(conn, conversation_id, who.name, '' if owners else NAME_THE_JOB)


def refuse_ask(conn: store.Connection, conversation_id: str, name: str) -> None:
    """A question for a standby chat's card hangs on its current job: refused when it has none of its own."""
    with store.classified(conn.path):
        current = conn.execute('SELECT 1 FROM jobs WHERE owner = ? AND current = 1 AND closed_at IS NULL',
                               (store.key_of(conn, conversation_id),)).fetchone()
    if current is None:
        refuse_standby(conn, conversation_id, name)


def join_refusal(conn: store.Connection, target: int | None, sources: Collection[int]) -> str | None:
    """Why these chats may not become `target`: it is on standby for a role that none of them holds."""
    waiting = _waiting_roles(conn, target) if target is not None else []
    held = {role for row in sources for role in work.building_seats(conn, row)}
    if target is None or not waiting or held & set(waiting):
        return None
    return _words(_standby(conn, waiting[0], target), work.name_of(conn, target), held_by_codex=HELD_BY_CODEX)


def _other_tools_holder(conn: store.Connection, role: str) -> roles.Member | None:
    holder = _holder(conn, role)
    return holder if holder is not None and holder.harness not in identity.CLAUDE_ENV_ROWS else None


def other_tool_refusal(conn: store.Connection, rows: Collection[int]) -> str | None:
    """Why the chats `rows` may not become one: a chat of another tool holds a role one of them is a member of, with a
    shelf or without. The first found."""
    for row in rows:
        for role in _joined_roles(conn, row):
            if (holder := _other_tools_holder(conn, role)) is not None:
                return OTHER_TOOL.format(name=work.name_beside(conn, row, role), role=role,
                                         harness=holder.harness.capitalize(),
                                         holder=work.chat_name(conn, role, holder.member_id))
    return None


def _ending_roles(conn: store.Connection, row: int, parties: Collection[int]) -> list[str]:
    """The roles row `row` is on standby for that no chat of its merge holds: taken along, they would stop the merged
    chat's new work. Never one another tool's chat holds: other_tool_refusal stands against that merge."""
    held = {role for party in parties for role in work.building_seats(conn, party)}
    return [role for role in _waiting_roles(conn, row) if role not in held and _other_tools_holder(conn, role) is None]


def membership_lines(conn: store.Connection, target: int, sources: Sequence[tuple[int, str]],
                     new_name: str) -> list[str]:
    """What end_memberships will say of each source (row, name), folded in this order, for the dry run."""
    parties, there = [target, *(row for row, _ in sources)], set(_joined_roles(conn, target))
    lines: list[str] = []
    for row, name in sources:
        lines += _source_lines(conn, row, parties, name, new_name, there)
        there |= set(_joined_roles(conn, row)) - set(_ending_roles(conn, row, parties))
    return lines


def _source_lines(conn: store.Connection, row: int, parties: Collection[int], name: str, new_name: str,
                  there: Collection[str]) -> list[str]:
    """A line for each role of row `row`: its membership ends or moves. `there`: the merged chat's roles already, where
    only a seat still changes something. The coordinator's seat never moves so: that merge is refused."""
    ending = _ending_roles(conn, row, parties)
    lines = [_ending_line(conn, role, row, name, new_name) for role in ending]
    for role in _joined_roles(conn, row):
        if role in ending or _other_tools_holder(conn, role) is not None:
            continue
        holder = _holder(conn, role)
        held_by = holder.session_row if holder is not None else None
        if held_by == row:
            lines += [HOLDER_MOVES.format(name=name, role=role, new_name=new_name)] if role != roles.COORDINATOR else []
        elif role not in there:
            later = STANDBY_LATER if held_by not in parties and work.carries_work(conn, role) else ''
            lines.append((MEMBER_MOVES + later).format(name=name, role=role, new_name=new_name))
    # the reservation follows the row, member or not; an ending membership's line says it already
    kept = [each['role'] for each in conn.execute(
        'SELECT role FROM role_bindings WHERE holder IS NULL AND reserved_for = ? ORDER BY role', (str(row),))]
    joined = {*there, *_joined_roles(conn, row)}
    return lines + [KEPT_MOVES.format(name=name, role=role, new_name=new_name, steps=(
        ('' if role in joined else JOIN_THERE) + CLAIM_IT).format(role=role)) for role in kept if role not in ending]


def _ending_line(conn: store.Connection, role: str, row: int, name: str, new_name: str) -> str:
    seat = roles.binding(conn, role)
    kept_for = roles.member(conn, role, seat.reserved_for) if seat is not None and seat.reserved_for else None
    if kept_for is not None and kept_for.session_row == row:  # the reservation follows the row
        return STANDBY_ENDS_KEPT.format(name=name, role=role, new_name=new_name)
    state = (f'which {work.chat_name(conn, role, seat.holder)} holds' if seat is not None and seat.holder else
             f'which is kept for {work.chat_shown(conn, role, kept_for.member_id)}' if kept_for is not None else
             'which nobody holds')
    return STANDBY_ENDS.format(name=name, role=role, state=state, new_name=new_name)


def end_memberships(conn: store.Connection, row: int, parties: Collection[int], into: int, stamp: str, name: str,
                    new_name: str) -> list[str]:
    """Before row `row` becomes row `into`: its standby memberships end, the others move with the row. The lines to say
    of both."""
    lines = _source_lines(conn, row, parties, name, new_name, _joined_roles(conn, into))
    for role in _ending_roles(conn, row, parties):
        seat = roles.binding(conn, role)
        for member in roles.members(conn, role):
            if member.session_row == row and member.left_at is None:
                roles.set_left(conn, role, member.member_id, stamp)
                roles.log(conn, stamp, role, seat.revision if seat is not None else 0, member.member_id, 'leave',
                          {'by': 'merge', 'from': member.member_id, 'to': str(into)})
    return lines


def receiver(conn: store.Connection, row: int) -> int:
    """Who gets what is meant for row `row`: on standby, where the role's work is, so the next move takes it along."""
    waiting = _waiting_roles(conn, row)
    found = work.work_row(conn, waiting[0]) if waiting else None
    return found if found is not None else row


def reopened_lines(conn: store.Connection, number: int) -> list[str]:
    """How job `number`, just reopened with a standby chat, gets to the role with what is folded under it: one line;
    none for a job the chat keeps as its own. `--owner` takes no job in a fold, and no outside work."""
    with store.classified(conn.path):
        found = conn.execute('SELECT owner, origin FROM jobs WHERE id = ?', (number,)).fetchone()
    owner = found['owner']
    waiting = _waiting_roles(conn, owner)
    held = sessions_fold.open_folds(conn) if waiting else {}
    moving = [number, *(job for job, new in held.items() if new == number)]
    if not waiting or work.own_jobs(conn, owner) & {*moving, held.get(number, number)}:
        return []
    holder = _holder(conn, waiting[0])
    row = holder.session_row if holder is not None else None
    said = {'number': number, 'name': work.name_beside(conn, owner, waiting[0]), 'role': waiting[0]}
    with_codex = codex.held_by(conn, waiting[0])
    if found['origin'] == 'external':
        told = ('the coordinator' if row is None or with_codex is not None else
                f'{work.name_beside(conn, row, waiting[0])} or the coordinator')
        return [REOPENED_STAYS.format(**said, told=told)]
    if with_codex is not None:
        return [REOPENED_CODEX.format(**said, with_codex=with_codex)]
    name = work.name_of(conn, row) if row is not None else ''
    word = ('<that chat>' if row is None else
            f'{ROLE_PREFIX}{waiting[0]}' if work.building_role(conn, name) not in (None, waiting[0]) else
            command_word(name, work.ids_of(conn, row)[0]))  # a holder called like another role: that role would answer
    steps = [*(f'sessions.py job j{job} --unfold' for job in moving if job in held),
             *(f'sessions.py job j{job} --owner {word}' for job in moving)]
    return [(REOPENED_VACANT if row is None else REOPENED).format(**said, steps=', then '.join(steps))]


# -- landing ---------------------------------------------------------------------------------------------------------

def _roles_owning(conn: store.Connection, number: int) -> set[str]:
    """The roles whose holder or shelf has the open job `number`."""
    with store.classified(conn.path):
        found = conn.execute('SELECT jobs.owner, sessions.conversation_id FROM jobs JOIN sessions ON sessions.id = '
                             'jobs.owner WHERE jobs.id = ? AND jobs.closed_at IS NULL', (number,)).fetchone()
    if found is None:
        return set()
    if found['conversation_id'].startswith(SHELF_PREFIX):
        return {found['conversation_id'].removeprefix(SHELF_PREFIX)}
    return {role for role in work.building_seats(conn, found['owner']) if work.carries_work(conn, role)}


def land_refusal(project: Path, branch: str | None, env: Mapping[str, str]) -> str | None:
    """Why this caller may not land `branch`: it names an open job a role has with its holder or on its shelf, and the
    caller is on standby for that role. The process walk is read only for such a job. No chat proven (the user's own
    terminal): None, land_power alone decides."""
    from sessions_worktrees_landed import JOB_BRANCH  # call time, as the rest: this code loads only on a landing
    named = JOB_BRANCH.fullmatch(branch or '')
    if named is None:
        return None
    import role_identity as identity
    from sessions_role import main_tree
    main, number = main_tree(project) or project, int(named.group(1)[1:])
    if not (main / DATABASE).is_file():
        return None
    with _reading(main) as conn:
        if conn is None or not _roles_owning(conn, number):
            return None
    walk = identity.read_walk()  # outside the read, as power_refusal does
    with _reading(main) as conn:
        if conn is None:
            return None
        rows = identity.resolve(env, main, walk, conn).session_rows
        if any(_coordinates(conn, row) for row in rows):  # one process, two rows: either proves the seat
            return None
        for row in rows:
            for role in _waiting_roles(conn, row):
                if role in _roles_owning(conn, number):
                    return _words(_standby(conn, role, row), work.name_of(conn, row), held_by_codex=HELD_BY_CODEX)
    return None
