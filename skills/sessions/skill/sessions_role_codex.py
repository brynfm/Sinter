"""A Codex chat and a building role's work: the chat's one `sessions` row, a role member's link to it, what may not
happen without that link, and what the chat itself may do with the seat: claim a role kept for it, release the one it
holds. An open job on such a row is its role's, but for the chat's own ones (sessions_role_own). Part of sessions.py, one
module per area."""
from __future__ import annotations

import argparse
import contextlib
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

import harness_table
import role_identity as identity
import role_note_text as note_text
import sessions_msg_store as msg_store
import sessions_role_own as own
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
from sessions_base import Refusal
from sessions_codex_gate import codex_caller
from sessions_role_work import is_codex_row  # the move asks it too

if TYPE_CHECKING:
    from sessions_msg_members import ChatHash
    from sessions_role_private import Numbered, Shown  # it sits above this part: loaded at call time

USER_MOVES = 'the user moves it, in their own terminal: sessions.py role claim {role} --takeover --to <chat>'
NOT_LINKED = ('{member} is not linked to its chat, so {role} cannot go to it. The user links it first, in their own '
              'terminal: sessions.py role join {role} --harness codex --label "<name>" --chat {chat}. Then name the '
              'member id that prints.')
CHAT_ID = '<its id in msg members>'
HOLDS_UNLINKED = ('{member} holds {role} and has no list of its own here, so it cannot hand over the work: '
                  + USER_MOVES)
MOVE_FIRST = '{member} holds {role}, and its work waits with the role. Before the chat is linked, ' + USER_MOVES
NO_OWN_LIST = "{chat}'s own jobs stay by themselves, the others go with {role}: leave --mine out."
LEFT = '{jobs} {are} still with {chat}, which does not hold {role}{gone}. '
RELEASE_THERE = ('Release {role} to that chat, let it claim and release again: sessions.py role release {role} --to '
                 '{member}')
THERE_AND_BACK = ('The user moves {role} to it and back, in their own terminal: sessions.py role claim {role} --takeover '
                  '--to {member}')
REJOIN = ('The user joins that chat to {role} again, in their own terminal: sessions.py role join {role} --harness codex '
          '--label "<name>" --chat {chat_id}. Then: ')
OTHERS_FIRST = '{role} does not go to {chat} yet, or it would take the work of {other}: '
NOT_RESERVED = ('{role} is not kept for this chat. Whoever holds it releases it to you first: sessions.py role release '
                '{role} --to {member}')
NOT_HELD = ('{role} is not kept for this chat, and nobody holds it: the user gives it to you, in their own terminal: '
            'sessions.py role claim {role} --takeover --to {member}')
NOT_JOINED = ('This chat is not a member of {role}. The user joins it, in their own terminal: sessions.py role join '
              '{role} --harness codex --label "<name>" --chat {chat}')
NO_BECAUSE = '--because is for the role of a closed chat; a Codex chat claims only what is kept for it: leave it out.'
USER_TAKES = ('Only the user takes a role over, in their own terminal. What is kept for this chat it claims itself: '
              'sessions.py role claim {role}')
# Of the two, for the chat itself where no list says which names are private: no role is named
UNLINKED_UNNAMED = ('This chat holds a role and is not linked to its work here: the user settles that, in their own '
                    'terminal.')
TWO_UNNAMED = ('This chat holds more than one role, and its jobs cannot be told apart here: the user settles that, in '
               'their own terminal.')
TWO_ROLES = '{chat} holds {role} and {others}, and its jobs cannot be told apart here: ' + USER_MOVES
IF_TWO_ROLES = ' A chat that holds two roles releases neither itself: ' + USER_MOVES
CANNOT_CLAIM = '{chat} {gone}. It cannot claim {role}: name another member.'
# A role kept for a chat that cannot claim it any more
KEPT_FOR_NONE = ('The user moves {role}, in their own terminal: sessions.py role claim {role} --takeover --to <chat>. Or the '
                 'chat that released it claims it back: sessions.py role claim {role}')
OPEN_THERE = 'Open the Codex chat {label} and say: take over {role}.'  # to the user: no line wakes that chat
# To whoever would put work on it as on a Claude chat: that chat has no list a command here can name
WITH_CODEX = ('{role} is with the Codex chat {label}: the coordinator gives it work as a task, sessions.py msg send --kind '
              'task --to role:{role} --text "<what>".')
HELPERS_UNCOUNTED = 'its running helpers cannot be counted'
REFUSED_UNSHOWN = 'Refused. Why is not shown.'
ONLY_NUMBERS = 'Only numbers are shown. '
GIVEN = identity.Caller(None, 'anonymous', (), False)  # of a ChatHash caller: its hash alone says who it is


# -- who asks, and what it is told -----------------------------------------------------------------------------------

_ROLE_COMMAND = re.compile(r'(?<=: )sessions\.py(?= role (?:claim|join|release) )')


def whole_commands(root: Path, text: str) -> str:
    """`text` with its role commands as they run from any folder: `sessions.py` alone is none outside a Claude chat."""
    from sessions_msg_members import script_command  # call time: it sits above this part
    return _ROLE_COMMAND.sub(lambda _: script_command(root, for_chat=True), text)


@dataclass(frozen=True)
class SeatCaller:
    """Who asks for the seat."""
    identity: identity.Caller
    member: str | None
    row: int | None  # the member's sessions row
    proof: str | None  # 'session', or a Codex chat's 'walk', 'env' or 'server'; None: no member
    refusal: str | None  # why it is none, where NOT_CLAUDE_MEMBER would say too little; never raised
    is_codex: bool = False  # asked as a Codex chat, member or not
    chat: str | None = None  # codex_worker alone: the chat's own id

    def log_proof(self) -> dict[str, object]:
        """What a Codex caller adds to its role_log rows."""
        return {'proof': self.proof} if self.is_codex else {}


class Speech:
    """The one way out of what a seat verb says, refusals too: an outside chat's lines go to another company's model,
    so what must not reach it is held back in `shown`, nowhere else."""

    def __init__(self, root: Path, project: Path, env: Mapping[str, str], role: str | None,
                 given: ChatHash | None = None) -> None:
        """`role` None: no role's work is told, so a missing list holds nothing back. `given`: spoken to that Codex chat,
        by the lists of its two trees; nothing asks who calls."""
        import sessions_directory  # call time, both: they sit above this part
        from sessions_role_outside import is_outside
        self._root, self._project, self._env = root, project, env
        self._folder = given.folder if given is not None else None
        self.to_codex = given is not None or is_outside(env)  # what the gates call an outside chat; `meets` adds one its process gives away
        # A list that is missing holds back everything from a Codex chat, where work is told; elsewhere, as in
        # `role show`, it names nobody
        self._tells_work = role is not None and work.is_building(role)
        self._needs_list = self._tells_work and self.to_codex and (
            given is not None or codex_caller(env, lambda: sessions_directory._markers_above()))
        self._private: Shown | None = None
        self._is_explained = False

    def meets(self, caller: identity.Caller) -> None:
        if asks(self._env, caller):
            self.to_codex, self._needs_list = True, self._needs_list or self._tells_work

    def private(self, conn: store.Connection | None = None, for_codex: bool = False) -> Shown:
        """The command's one loaded check. `for_codex`: what a Codex chat will read, whoever is told now."""
        from sessions_role_private import loaded
        if self._private is None:
            self._private = loaded(conn, self._root, self._project, self._env, needs_list=False, folder=self._folder)
        if for_codex or self._needs_list:
            self._private.require_list()
        return self._private if conn is None else self._private.on(conn)

    def shown(self, *texts: str, by: Shown | None = None) -> str:
        """The lines as an outside chat reads them; '': nothing is left to say. `by`: another check than the command's
        one, for a chat's own jobs."""
        from sessions_role_outside import HELD_BACK
        private = by or self.private()
        lines = private.lines(texts)
        if (why := private.unchecked) is None:
            return '\n'.join(lines)
        lines = [line for line in lines if line != HELD_BACK]
        if not self._is_explained and not any(why in line for line in lines):
            lines.append(ONLY_NUMBERS + why)
        self._is_explained = True
        return '\n'.join(lines)

    def say(self, *texts: str, by: Shown | None = None, is_refusal: bool = False) -> None:
        said = self.shown(*texts, by=by) if self.to_codex else '\n'.join(texts)
        if self.to_codex and is_refusal:  # after the check: the command names no chat, role or job
            said = whole_commands(self._root, said)
        if said or not self.to_codex:
            print(said)

    def refuse(self, text: str, by: Shown | None = None) -> int:
        self.say(self.refusal(text, by), by=by, is_refusal=True)
        return 1

    def refuse_alone(self, line: Numbered) -> int:
        """A refusal about no chat, role or job: nothing is said of the names list."""
        print(line.numbers if self.private().holds(line) else line)
        return 1

    def refusal(self, text: str, by: Shown | None = None) -> str:
        """`text` for shown or say: where nothing can be checked, that it is one is still said."""
        from sessions_role_private import Numbered
        if not self.to_codex or isinstance(text, Numbered) or (by or self.private()).unchecked is None:
            return text
        return Numbered(text, REFUSED_UNSHOWN)

    def text_from_file(self, text_file: str) -> str:
        """The note text an outside chat names a file for, by the reader `msg send` has for such a chat."""
        from sessions_directory import find_caller  # call time, both: they sit above this part
        from sessions_msg_send import text_from_file
        folder = find_caller(self._root, self._env, need_records=False).root
        return text_from_file(folder, self._project, self._env, text_file, 'note')

    def framed(self, writer: str, facts: Mapping, text: str, role: str | None) -> list[str]:
        """A role note's lines, for say."""
        if self.to_codex:
            writer, facts, text = self.private().note(writer, facts, text)
        return note_text.framed_note(writer, facts, text, role)


@contextlib.contextmanager
def speaking(root: Path, project: Path, env: Mapping[str, str], role: str | None,
             given: ChatHash | None = None) -> Iterator[Speech]:
    """A seat verb's Speech; a Refusal that leaves the verb passes it too."""
    speech = Speech(root, project, env, role, given)
    try:
        yield speech
    except Refusal as refused:
        if not speech.to_codex:
            raise
        raise Refusal(whole_commands(root, speech.shown(speech.refusal(
            refused.args[0] if refused.args else '')))) from refused


def is_store_unwritable(error: BaseException, project: Path) -> bool:
    from sessions_msg import is_unwritable  # call time: it sits above this part
    seen: BaseException | None = error
    while seen is not None and not is_unwritable(seen, str(project)):  # a copy that failed is a Refusal from it
        seen = seen.__cause__
    return seen is not None


def told_unwritable(root: Path, project: Path, env: Mapping[str, str], verb: Callable[[], int]) -> int:
    """`verb`, and what `msg` says when a Codex chat's sandbox keeps the main tree's store from it, exit 1. Any other
    caller, any other error: raised as before."""
    try:
        return verb()
    except (store.StoreReadOnly, PermissionError, Refusal) as error:
        import sessions_directory  # call time, all three: they sit above this part
        from sessions_msg import UNWRITABLE
        from sessions_role_private import Numbered
        if not is_store_unwritable(error, project) or not codex_caller(env, lambda: sessions_directory._markers_above()):
            raise
        said, unnamed = (UNWRITABLE.format(folder=folder) for folder in (project, 'the main tree'))
        return Speech(root, project, env, None).refuse_alone(Numbered(f'role: {said}', f'role: {unnamed}'))


def refused_without_store(root: Path, project: Path, env: Mapping[str, str]) -> int | None:
    """A Codex chat's verb where the project has no database yet: what the user does. None: another caller."""
    caller = identity.resolve(env, project, identity.read_walk(), None)
    if not asks(env, caller):
        return None
    from sessions_role_private import Numbered  # call time, as in Speech
    from sessions_setup_agents import setup_first
    with speaking(root, project, env, None) as speech:  # a project not set up has no list
        speech.meets(caller)
        return speech.refuse(Numbered(*(setup_first(root, project, folder) for folder in (
            note_text.one_line(project), "this project's folder"))))


def has_thread(env: Mapping[str, str]) -> bool:
    return bool((env.get(identity.CODEX_THREAD_ENV) or '').strip())


def asks(env: Mapping[str, str], caller: identity.Caller) -> bool:
    """Whether this may be a Codex chat, so that its own proof is asked; it proves nothing. Another tool while the
    harness table cannot be read: yes, and codex_member says what is wrong."""
    if caller.session_rows or caller.harness in identity.CLAUDE_ENV_ROWS:
        return False
    if caller.harness is None:
        return has_thread(env)
    try:
        return msg_store.membership(caller.harness) == msg_store.OWNER_JOIN
    except harness_table.HarnessTableError:
        return True


def _proven(env: Mapping[str, str], project: Path, conn: store.Connection,
            walk: list[identity.Proc] | None, given: ChatHash | None = None) -> tuple[SeatCaller, str | None]:
    """The Codex chat that asks, by the message box's own proof, taken as it is: no member yet, and its chat id. None:
    the caller's refusal says why. `given`: that chat, `env` and `walk` unread."""
    import sessions_msg_members as members  # call time: most seat verbs never ask it
    caller = identity.resolve(env, project, walk, conn) if given is None else GIVEN
    try:
        speaks = members.speaker(env, project, conn, walk, given=given)
    except harness_table.HarnessTableError as damaged:
        from sessions_harness import table_refusal  # on this path alone: it sits above this part
        return SeatCaller(caller, None, None, None, str(table_refusal(damaged)), is_codex=True), None
    except Refusal as refused:
        said = str(refused)
        if said == members.NOT_MEMBER:  # a chat of another folder reads which project answered
            said = f'{said}: {project.as_posix()}'
        return SeatCaller(caller, None, None, None, said, is_codex=True), None
    if speaks.proof not in ((members.WALK, members.ENV_ONLY) if given is None else (members.SERVER,)):  # another tool's chat: no claim or release this way
        return SeatCaller(caller, None, None, None, members.NOT_MEMBER, is_codex=True), None
    return SeatCaller(caller, None, None, speaks.proof, None, is_codex=True), speaks.member_id


def codex_member(env: Mapping[str, str], project: Path, conn: store.Connection, walk: list[identity.Proc] | None,
                 role: str) -> SeatCaller:
    """The building role's active member whose chat this is."""
    asker, chat = _proven(env, project, conn, walk)
    if chat is None:
        return asker
    found = next((member for member in roles.members(conn, role)
                  if member.chat_member == chat and member.left_at is None), None)
    if found is None:
        return replace(asker, proof=None, refusal=NOT_JOINED.format(role=role, chat=chat))
    return replace(asker, member=found.member_id, row=found.session_row)


def codex_worker(env: Mapping[str, str], project: Path, conn: store.Connection, walk: list[identity.Proc] | None,
                 given: ChatHash | None = None) -> tuple[str, SeatCaller]:
    """The one building role this chat holds, '' when none, and its proof, the same as for a claim; its row, None while
    it has none. A refusal in it: it reads and changes no job."""
    from sessions_role_private import Numbered  # call time, as in Speech
    asker, chat = _proven(env, project, conn, walk, given)
    if chat is None:
        return '', asker
    asker = replace(asker, chat=chat)
    with store.classified(conn.path):
        seats = conn.execute('SELECT role, holder FROM role_bindings WHERE holder IS NOT NULL ORDER BY role').fetchall()
    held = [found for seat in seats if work.is_building(seat['role'])
            and (found := roles.member(conn, seat['role'], seat['holder'])) is not None
            and found.chat_member == chat and found.left_at is None]
    if not held:
        return '', replace(asker, row=store.key_of(conn, chat))
    first, others = held[0], ' and '.join(member.role for member in held[1:])
    asker = replace(asker, member=first.member_id, row=first.session_row)
    if first.session_row is None:
        return first.role, replace(asker, refusal=Numbered(
            HOLDS_UNLINKED.format(member=first.member_id, role=first.role), UNLINKED_UNNAMED))
    if others:
        name = note_text.one_line(work.name_of(conn, first.session_row))
        return first.role, replace(asker, refusal=Numbered(
            TWO_ROLES.format(chat=name, role=first.role, others=others), TWO_UNNAMED))
    return first.role, asker


def claim_refusal(conn: store.Connection, role: str, member_id: str, seat: roles.Binding | None) -> str | None:
    """Why this Codex member does not claim the seat as it stands: only one kept for it, or its own release that nobody
    has claimed yet."""
    import sessions_role_shelf as shelf  # call time: it imports this module
    if seat is not None and seat.holder == member_id:
        return None
    if seat is None or seat.holder is not None or (
            seat.reserved_for != member_id and not note_text.released_by(conn, role, member_id, seat.revision)):
        return (NOT_RESERVED if seat is not None and seat.holder is not None else NOT_HELD).format(role=role, member=member_id)
    member = roles.member(conn, role, member_id)
    if member is None or member.session_row is None:
        return NOT_LINKED.format(member=member_id, role=role, chat=member.chat_member if member else CHAT_ID)
    return others_work(conn, role, member.session_row, shelf.count_text)


def claim_flags_refusal(conn: store.Connection, asker: SeatCaller, args: argparse.Namespace) -> str | None:
    if args.because:
        return NO_BECAUSE
    if args.mine is None or asker.row is None:
        return None
    return NO_OWN_LIST.format(chat=note_text.one_line(work.name_of(conn, asker.row)), role=args.role)


def release_refusal(conn: store.Connection, asker: SeatCaller, args: argparse.Namespace) -> str | None:
    """Why a Codex holder, proven, does not release: its work would not go along whole."""
    if asker.row is None:
        return HOLDS_UNLINKED.format(member=asker.member, role=args.role)
    chat = note_text.one_line(work.name_of(conn, asker.row))
    if args.mine is not None:
        return (NO_OWN_LIST + IF_TWO_ROLES).format(chat=chat, role=args.role)
    if others := [name for name in work.building_seats(conn, asker.row) if name != args.role]:
        return TWO_ROLES.format(chat=chat, role=args.role, others=' and '.join(others))
    return None


def target_refusal(conn: store.Connection, target: roles.Member) -> str | None:
    """Why the role is not released to this Codex member: its chat could not claim it."""
    if target.session_row is None:
        return not_linked(target)
    if msg_store.chat_gone(conn, target.chat_member):
        return CANNOT_CLAIM.format(chat=work.chat_name(conn, target.role, target.member_id), gone=msg_store.CHAT_GONE,
                                   role=target.role)
    return None


# -- its row, and the link to it -------------------------------------------------------------------------------------


def chat_row(conn: store.Connection, chat_id: str, stamp: str) -> int:
    """The chat's one row, named by its label; made when missing. Open own jobs it had under an ended id come to it.
    ValueError: no such chat."""
    chat = msg_store.chat_member(conn, chat_id)
    if chat is None:
        raise ValueError(f'no chat {chat_id}')
    row = store.party(conn, chat_id, chat.label)
    own.follow(conn, chat_id, row, stamp)
    return row


def link(conn: store.Connection, role: str, member_id: str, chat_id: str, stamp: str) -> int:
    """Member `member_id` works on its chat's row from now on. Ask link_refusal first."""
    row = chat_row(conn, chat_id, stamp)
    roles.set_row(conn, role, member_id, row)
    return row


def link_refusal(conn: store.Connection, role: str, chat_id: str | None) -> str | None:
    """Why the chat's member is not linked now: it holds the role while the work is on the shelf, where no move from
    its row would look."""
    seat = roles.binding(conn, role) if chat_id and work.carries_work(conn, role) else None
    held = roles.member(conn, role, seat.holder) if seat is not None and seat.holder else None
    if held is None or held.chat_member != chat_id or held.session_row is not None:
        return None
    return MOVE_FIRST.format(member=held.member_id, role=role)


def not_linked(member: roles.Member) -> str:
    return NOT_LINKED.format(member=member.member_id, role=member.role, chat=member.chat_member or CHAT_ID)


def left_lines(conn: store.Connection, role: str, count_text: Callable[[list[int]], str]) -> list[str]:
    """The role's open jobs on the row of a Codex chat that holds no role: an older copy of this program moved the seat
    alone. None while the role waits for that chat: its claim takes them."""
    seat = roles.binding(conn, role)
    vacant = seat is None or seat.holder is None  # nobody there to release it
    return [line for member in roles.members(conn, role) if seat is None or seat.reserved_for != member.member_id
            if (line := _left_line(conn, member, count_text, vacant)) is not None]


def left_here(conn: store.Connection, row: int) -> tuple[str, list[int], str | None] | None:
    """The one role whose jobs an older copy left on `row`, those jobs, and that chat's member id where its own claim
    takes them: the role is kept for it, or nobody has claimed it since this chat released it."""
    with store.classified(conn.path):
        joined = [found['role'] for found in conn.execute(
            'SELECT DISTINCT role FROM role_members WHERE session_row = ? ORDER BY role', (row,))]
    for role in joined:
        for member in roles.members(conn, role):
            seat = roles.binding(conn, role)
            if member.session_row == row and seat is not None and (jobs := _left_jobs(conn, member)):
                may_claim = (member.left_at is None and seat.reserved_for in (None, member.member_id)
                             and claim_refusal(conn, role, member.member_id, seat) is None)
                return role, jobs, member.member_id if may_claim else None
    return None


def _left_jobs(conn: store.Connection, member: roles.Member) -> list[int]:
    """The open jobs of the member's role on its Codex row, while that chat holds no role: not the chat's own."""
    row = member.session_row
    if (row is None or not is_codex_row(conn, row) or work.building_seats(conn, row)
            or _brought_by(conn, row) not in (None, member.role)):
        return []
    kept = work.own_jobs(conn, row)
    return [number for number in work.open_ids(conn, row) if number not in kept]


def _left_line(conn: store.Connection, member: roles.Member, count_text: Callable[[list[int]], str],
               by_user: bool) -> str | None:
    if not (jobs := _left_jobs(conn, member)):
        return None
    gone, role = msg_store.chat_gone(conn, member.chat_member), member.role
    first = REJOIN if member.left_at is not None and not gone else ''
    return (LEFT + first + (THERE_AND_BACK if by_user or gone else RELEASE_THERE)).format(
        jobs=count_text(jobs), are='is' if len(jobs) == 1 else 'are', role=role, member=member.member_id,
        chat=work.chat_shown(conn, role, member.member_id), chat_id=member.chat_member,
        gone=' and has left the message box' if gone else '')


def is_codex_member(member: roles.Member | None) -> bool:
    return member is not None and msg_store.membership(member.harness) == msg_store.OWNER_JOIN


def reads_as_codex(member: roles.Member | None) -> bool:
    """is_codex_member for a line that is only read: a damaged harness table takes no listing down."""
    try:
        return is_codex_member(member)
    except harness_table.HarnessTableError:
        return False


def held_by(conn: store.Connection, role: str) -> str | None:
    """WITH_CODEX for a role a Codex chat holds; None: any other holder, or nobody."""
    seat = roles.binding(conn, role)
    holder = roles.member(conn, role, seat.holder) if seat is not None and seat.holder else None
    if holder is None or not reads_as_codex(holder):
        return None
    return WITH_CODEX.format(role=role, label=work.chat_name(conn, role, holder.member_id))


def chat_labels(conn: store.Connection) -> dict[str, str]:
    """Every Codex chat with a row for work, by its conversation id, as people read it."""
    with store.classified(conn.path):
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'chat_members'").fetchone() is None:
            return {}  # another project's database, older than the message box
        found = conn.execute('SELECT sessions.id, member_id, harness FROM sessions JOIN chat_members ON member_id = '
                             'conversation_id ORDER BY sessions.id').fetchall()
    return {chat['member_id']: note_text.named_with_tool(work.name_of(conn, chat['id']), chat['harness'])
            for chat in found}


def is_gone_with_work(conn: store.Connection, member: roles.Member) -> bool:
    """A member that left the role, its chat gone too, the role's jobs still on its row: no join brings it back, so the
    user's takeover, and nothing else, may name it."""
    return (member.left_at is not None and msg_store.chat_gone(conn, member.chat_member)
            and bool(_left_jobs(conn, member)))


def others_work(conn: store.Connection, role: str, row: int, count_text: Callable[[list[int]], str]) -> str | None:
    """Why `role` does not go to Codex row `row` now: another role's jobs are still there and would become its own.
    None when no move says whose they are: two roles would then each wait for the other."""
    other = _brought_by(conn, row) if is_codex_row(conn, row) else None
    if other is None or other == role:
        return None
    member = next((found for found in roles.members(conn, other) if found.session_row == row), None)
    line = _left_line(conn, member, count_text, by_user=True) if member is not None else None
    return line and OTHERS_FIRST.format(role=role, chat=work.name_of(conn, row), other=other) + line


def _brought_by(conn: store.Connection, row: int) -> str | None:
    """The role whose move last put work on `row`: a chat may be a member of several."""
    with store.classified(conn.path):
        last = conn.execute("SELECT role FROM role_log WHERE action = ? AND json_extract(detail, '$.target') = ? "
                            'ORDER BY rowid DESC LIMIT 1', (work.WORK_MOVED, row)).fetchone()
    return last['role'] if last is not None else None
