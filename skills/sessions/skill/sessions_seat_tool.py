"""`take_seat` of Sinter's tool for Codex: the calling chat takes the coordinator's seat its holder offered to it, or to the
new chat the user's press started, and in no other way. Writes the store and the page's roles, and marks that start used; starts
nothing. Part of sessions.py, one module per area."""
from __future__ import annotations

import contextlib
import os
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

import role_identity as identity
import role_note_text as note_text
import sessions_msg_members as members
import sessions_msg_store as msg_store
import sessions_msg_trust as msg_trust
import sessions_role_work as work
import sessions_seat_move as moves
import sessions_seat_start as starts
import sessions_store as store
from codex_server import is_codex_above
from sessions_base import _stamp, Refusal
from sessions_coordinator_out import is_shown_whole
from sessions_files import _reading, _writing
from sessions_own_folder import own_folder
from sessions_role_store import COORDINATOR, log
from sessions_seat import CLAUDE
from sessions_seat_move_lines import to_taker

Asked = Callable[[store.Connection, moves.Move], 'str | None']  # moves.take's
NOT_CODEX = ('Refused: Sinter cannot see that Codex itself started this tool, so the seat stays where it is. Tell the user '
             'in one line.')
IN_WORKTREE = "Refused: open this chat in the project's main folder; the seat stays where it is until then."
WAS_REVOKED = 'Refused: this chat was thrown out of this project; the seat stays where it is. Tell the user in one line.'
NOT_SEEN = ("The user pressed Start for a new chat to take the coordinator's seat, and Sinter could not see that this chat was "
            'started by that press. The seat stayed where it was. Tell the user that first; a code can still let this chat in. ')
HOLD = "You hold the coordinator's seat of {project} (revision {revision})."
HOLD_UNNAMED = "You hold the coordinator's seat of this project (revision {revision})."
NOTE_CUT = '(cut here: `role show` with role coordinator has the note)'
NEXT = 'Read `msg inbox` with this tool, then run: {command} board'
PAGE_FAILED = 'page roles not written'  # role_log's action
SANDBOX = "If Codex asks the user before each such command, tell the user once: set up Codex's sandbox."


def run_take_seat(root: Path, env: Mapping[str, str], now: datetime, given: members.ChatHash) -> int:
    from sessions_role_codex import Speech  # call time, both: they load most of the skill
    from sessions_role_private import Numbered
    walk = identity.read_walk()
    if not is_codex_above(walk):  # before the write: macOS starts `ps` for it
        raise Refusal(NOT_CODEX)
    if (given.folder / '.git').is_file() or not os.path.samefile(given.folder, given.project):
        raise Refusal(IN_WORKTREE)
    speech = Speech(root, given.project, env, COORDINATOR, given)
    start, used = starts.started_above(walk, 'seat', given.project), list[starts.Start]()
    asked = _asked_again(given, now) if start is None else None  # the backup's offer starts no chat
    try:
        taken, writer = _take(root, given, now, start, used, asked)
    except store.StoreError:
        if start is None or not used:
            raise
        with _writing(given.project) as conn:  # nothing was saved, and the start is gone
            moves.end_started(conn, start.uuid, now)
            said = moves.used_up(conn, given.project)
        raise Refusal(said) from None  # after the write: raised inside, it would undo the end
    if not isinstance(taken, moves.Taken):
        return speech.refuse(taken)
    first = speech.shown(to_taker(given.project, now)) + '\n' if taken.move.by == moves.BACKUP else ''
    if taken.move.by in (*moves.BY_USER, moves.BACKUP):
        from sessions_seat_handover import tell_taken  # call time, as above
        tell_taken(given.project, _stamp(now))
    _page_names_it(root, env, now, given.project, taken)
    hold = speech.shown(Numbered(HOLD.format(project=given.project.name, revision=taken.revision),
                                 HOLD_UNNAMED.format(revision=taken.revision)))
    note = speech.shown(*speech.framed(writer, taken.move.facts, taken.move.text, None)).split('\n')
    print(_page(first + hold, note, members.script_command(root, for_chat=True)))
    return 0


def _page_names_it(root: Path, env: Mapping[str, str], now: datetime, project: Path, taken: moves.Taken) -> None:
    """The board page's roles, as after `role claim`: a VS Code window starts the beat by them alone, and with no Claude chat open
    nothing else would write them. The seat stands whatever becomes of this; what went wrong is one line in the log, by its kind
    alone."""
    from sessions_coordinator_gate import machine_view  # call time, all: they load the board
    from sessions_publish import patch_roles
    from sessions_user_view import shown_as_user
    try:
        with shown_as_user():
            own_folder(project, 'dashboard')  # raises for a linked one: this program is outside Codex's sandbox
            caller, state_of = machine_view(root, project)
            why = patch_roles(root, project, env, now, state_of, caller)
    except Exception as error:  # noqa: BLE001 - the seat is taken
        why = type(error).__name__
    if why is not None:
        with contextlib.suppress(Exception), _writing(project) as conn:
            log(conn, _stamp(now), COORDINATOR, taken.revision, taken.member, PAGE_FAILED, {'why': why})


def _asked_again(given: members.ChatHash, now: datetime) -> Asked | None:
    """For an offer to the user's backup: files and processes are read before the write."""
    from sessions_seat_look import asked_again  # call time, as above
    with _reading(given.project) as conn:
        move = moves.open_move(conn, now) if conn is not None else None
        row = msg_store.chat_member_by_thread(conn, given.value) if conn is not None else None
        if move is None or move.by != moves.BACKUP or row is None:
            return None
    return asked_again(given.project, now, row.member_id, given.value)


def _take(root: Path, given: members.ChatHash, now: datetime, start: starts.Start | None,
          used: list[starts.Start], asked: Asked | None = None) -> tuple[moves.Taken | str, str]:
    """One write; the second: who wrote the note. `used` gets the start the moment it is used up."""
    with _writing(given.project) as conn:
        row = msg_store.chat_member_by_thread(conn, given.value)
        if start is None or row is not None and row.state == 'member':
            try:
                chat = members.speaker({}, given.project, conn, None, now=now, given=given).member_id
            except Refusal as refusal:  # no member: the user who just pressed Start reads why no seat came
                move = moves.open_move(conn, now)
                if move is None or not move.started or move.harness == CLAUDE:
                    raise
                if row is None and starts.was_used(move.start_uuid):  # its first call was not saved, nor the offer's end
                    raise Refusal(moves.used_up(conn, given.project)) from None
                raise Refusal(f'{NOT_SEEN}{refusal}') from None
            taken = moves.take(conn, chat, moves.TOOL, now, project=given.project, asked=asked, root=root)
        else:
            taken = _take_started(root, conn, given, now, start, row, used)
        writer = note_text.note_writer(conn, COORDINATOR, taken.former, work.chat_name(
            conn, COORDINATOR, taken.former)) if isinstance(taken, moves.Taken) else ''
    return taken, writer


def _take_started(root: Path, conn: store.Connection, given: members.ChatHash, now: datetime, start: starts.Start,
                  row: msg_store.ChatMember | None, used: list[starts.Start]) -> moves.Taken | str:
    """The chat of the user's press, which nobody let in by a code: it becomes a member in the same write. Its label is
    ours, also where it waits for a code under one of its own choice."""
    if msg_store.was_revoked(conn, given.value):
        return WAS_REVOKED
    chat, stamp = row.member_id if row is not None else msg_store.mint_codex_id(conn), _stamp(now)
    for length in (4, 8):
        label = starts.chat_name(start.uuid, length)
        problem = members._label_refusal(conn, given.project, label, chat, stamp, given.folder)
        if problem is None:
            break
    else:
        return problem

    def begin() -> bool:
        if not starts.use(start):
            return False
        used.append(start)
        admit_started(conn, given, row, chat, label, stamp)
        return True
    return moves.take(conn, chat, moves.TOOL, now, project=given.project, start_uuid=start.uuid, begin=begin,
                      how=start.how, root=root)


def admit_started(conn: store.Connection, given: members.ChatHash, row: msg_store.ChatMember | None, chat: str, label: str,
                  stamp: str) -> None:
    """The member's row of a chat whose start the caller just used up. `row`: the chat waits for a code, which ends here."""
    if row is None:
        msg_store.insert_pending(conn, msg_store.ChatMember(chat, 'codex', label, given.value, 'pending', None, None, stamp,
                                                            None, None, None, None))
    else:
        assert row.code_hash is not None and row.code_expires is not None  # it waits for its code
        msg_store.set_code(conn, chat, row.code_hash, row.code_expires, stamp, label)
    msg_store.log(conn, stamp, chat, 'join', {'again': row is not None, 'proof': members.SERVER})
    msg_store.set_state(conn, chat, 'member', stamp, msg_trust.BY_START)
    msg_store.log(conn, stamp, chat, 'admit', {'by': msg_trust.BY_START})
    members._own_followed(conn, chat, stamp)


def _page(hold: str, note: list[str], command: str) -> str:
    """The answer, short enough for Codex to show whole: only the note gives way."""
    from sessions_board_holder import YOU_PACE  # call time: as above

    def page(kept: list[str]) -> str:
        return '\n'.join([hold, YOU_PACE, *kept, NEXT.format(command=command), SANDBOX])
    kept = note
    while not is_shown_whole(page(kept)) and note:
        note = note[:-1]
        kept = [*note, NOTE_CUT]
    return page(kept)
