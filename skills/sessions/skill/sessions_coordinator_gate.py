"""The way in to the coordinator's commands for a Codex chat that holds the seat: the chat itself is the proof, asked
again on the write connection of each command. No token, no code. Part of sessions.py, one module per area."""
from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import role_identity as identity
import sessions_directory
import sessions_msg_store as msg_store
import sessions_role_store as roles
import sessions_store as store
from sessions_base import DATABASE, process_state, Record, Refusal, State, Who
from sessions_codex_gate import codex_caller, CODEX_VERBS, COORDINATOR_VERBS
from sessions_coordination import CoordinatorRecord
from sessions_directory import Caller, unnamed_caller
from sessions_files import _claim, project_root, _reading, refuse_gone, SessionFile, _writing
from sessions_msg_unread import held_roles
from sessions_seat import CHAT_GONE, CLAUDE, project_seat, ROLE_ADDRESS, Seat, seat_name, seat_of, Seated, WAY_OUT

if TYPE_CHECKING:  # annotations only: it loads most of the skill
    import sessions_msg_members as members

StateOf = Callable[[int, 'int | None'], State]

IN_WORKTREE = "{verb}: not from a linked worktree: open the coordinator's chat in the project's main folder."
NO_COORDINATOR = "This project has no coordinator: {verb} is the coordinator's (/sessions, §8)."
NOT_THE_SEAT = "{verb} is the coordinator's: {name}. Write to it: " + ROLE_ADDRESS + ' --text "<message>".'
SEAT_LEFT = f"{{verb}} is the coordinator's, and {CHAT_GONE}: {WAY_OUT}."
RECORDS_UNREADABLE = ("Could not read Claude Code's session records, so which Claude chats run here cannot be told: "
                      'nothing changed. Tell the user in one line.')
ONLY_FROM_ITS_PROCESS = ("{verb}: only where Sinter sees this chat's own process: in {terminal} in the project folder, "
                         '`{resume}` lists this chat; open it there.')
TASK_FORM = 'msg send --kind task'  # COORDINATOR_VERBS' key
OFFER_FORM, NEW_ROLE_FORM = 'offer', 'offer adding a role'  # two more
UNDER_HALT = {TASK_FORM: 'Nothing is sent. ', 'grant': 'Nothing is granted. ', 'external clear': 'Nothing is cleared. '}  # by form
USED = 'coordinator verb'  # role_log's action, with the verb, the proof and the job it names
CLEARED = '{name} is cleared for {what}: {line}. '
TELL_IT = CLEARED + ('Its window wakes it when it is idle; `board` shows whether it started. More to say: '
                     '{address} --text "<it>".')
TELL_LATER = CLEARED + ('It starts by itself once {end}; `board` shows whether it started. More to say: '
                        '{address} --text "<it>".')
TELL_STARTED = '{name} has started {jobs} already, so this wakes nothing. To say go on: {address} --text "<it>".'
TELL_USER = CLEARED + 'Its window could not be told: ask the user to open that chat and tell it to go on.'
MEMBER_ADDRESS = 'sessions.py msg send --to {member_id}'


@dataclass(frozen=True)
class CoordinatorCaller:
    """Who runs a coordinator's command, proven, and the project's record. `chat`: the seat's own chat outside Claude, and
    how it is proven (`proof`), and `seat`, as that proof read it; None, all three: a Claude holder."""
    caller: Caller
    record: CoordinatorRecord
    state_of: StateOf
    chat: str | None = None
    proof: str | None = None
    seat: Seat | None = None

    def may(self, form: str) -> bool:
        """Whether this caller's proof opens another form of COORDINATOR_VERBS."""
        return self.chat is None or self.proof in COORDINATOR_VERBS[form]


@dataclass(frozen=True)
class TaskGiver:
    """Whether the sender of a task coordinates the project. `seat`, `proof`: of a coordinator outside Claude alone."""
    is_coordinator: bool
    seat: Seat | None = None
    proof: str | None = None


def task_giver(env: Mapping[str, str], project: Path, conn: store.Connection, walk: list[identity.Proc] | None,
               who: members.Speaker, *, is_given: bool) -> TaskGiver:
    """Asked on each transaction of a task's send. `is_given`: Sinter's server for Codex calls, which is never the
    coordinator, whatever the environment it was started in holds. The proven holder outside Claude is refused from a
    linked worktree, and while the user's stop stands: it never runs `go`, and each answer would ring it to go on."""
    if msg_store.membership(who.harness) == msg_store.SESSION:
        return TaskGiver(who.session_row is not None and roles.COORDINATOR in held_roles(conn, who.member_id, who.session_row))
    seat, proof = _seat_of_sender(env, project, conn, walk, who, is_given)
    if seat is None or proof not in COORDINATOR_VERBS[TASK_FORM]:
        return TaskGiver(False)
    main_folder(TASK_FORM)
    _refuse_halted(project, conn, TASK_FORM)
    return TaskGiver(True, seat, proof)


def sends_from_seat(env: Mapping[str, str], project: Path, conn: store.Connection, walk: list[identity.Proc] | None,
                    who: members.Speaker, *, is_given: bool) -> bool:
    """Whether the sender is the coordinator outside Claude, proven now as `grant` proves it. `is_given`: task_giver's."""
    return (msg_store.membership(who.harness) != msg_store.SESSION
            and _seat_of_sender(env, project, conn, walk, who, is_given)[1] in COORDINATOR_VERBS['grant'])


def _seat_of_sender(env: Mapping[str, str], project: Path, conn: store.Connection, walk: list[identity.Proc] | None,
                    who: members.Speaker, is_given: bool) -> tuple[Seat | None, str | None]:
    seat = None if is_given or roles.COORDINATOR not in held_roles(conn, who.member_id, who.session_row) else seat_of(conn)
    return seat, seat_proof(env, project, conn, walk) if seat is not None else None


def _refuse_halted(project: Path, conn: store.Connection, form: str) -> None:
    from sessions_halt import outside_line, standing_in  # call time: it loads most of the skill
    halt = standing_in(conn)
    if halt is not None:
        raise Refusal(UNDER_HALT[form] + outside_line(project, halt))


def only_from_its_process(verb: str) -> str:
    import sessions_msg_ring as ring  # call time, both: they load what finds and starts programs
    from sessions_harness import default_shell
    resume = ring.resume_typed(default_shell())
    return ONLY_FROM_ITS_PROCESS.format(verb=verb, resume=resume, terminal='PowerShell' if resume.startswith('&') else 'a terminal')


def main_folder(verb: str) -> Path:
    """The folder this chat is in; a linked worktree is refused."""
    folder = project_root(Path(os.getcwd()))
    if (folder / '.git').is_file():
        raise Refusal(IN_WORKTREE.format(verb=verb))
    return folder


def outside_caller(root: Path, env: Mapping[str, str], form: str, *, writes: bool, power: str | None = None,
                   said: str | None = None, job: int | None = None, gives_work: bool = False) -> CoordinatorCaller | None:
    """The Codex chat that holds the seat, or a Refusal for any other Codex chat; None: no Codex chat asks, the command's
    own rules answer. A Claude identity in a Codex chat's environment is never asked. `form`: COORDINATOR_VERBS' key, and
    `said` the words its texts and the log give it. `writes`: proof, reads and writes are one transaction, so the seat
    cannot move between them; the use is logged in it, with `job`, a number. `power`: the role check first.
    `gives_work`: refused while the user's stop stands, as a task is: a Pi chat it wakes would start."""
    if not codex_caller(env, lambda: sessions_directory._markers_above()):
        return None
    if form not in COORDINATOR_VERBS:
        raise Refusal(CODEX_VERBS)
    verb = said or form
    project = msg_store.msg_root(main_folder(verb))
    if not (project / DATABASE).is_file():  # a refused command makes no store
        refuse_gone(project / DATABASE)
        raise Refusal(NO_COORDINATOR.format(verb=verb))
    if power is not None:
        _fence(project, env, verb, power)
    if writes:
        _claim(project)
    with _reading(project) as conn:
        assert conn is not None  # its file is there
        seated, chat, proof = _holder(env, project, conn, verb)
        if proof not in COORDINATOR_VERBS[form]:
            raise Refusal(only_from_its_process(verb))
        if gives_work:
            _refuse_halted(project, conn, form)
    caller, state_of = machine_view(root, project)
    found = CoordinatorCaller(caller, seated.record, state_of, chat, proof, seated.seat)
    if writes:
        log_use(project, found, verb, **({'job': job} if job is not None else {}))
    return found


def outside_pacer(root: Path, env: Mapping[str, str], now: datetime, form: str, verb: str,
                  gives_work: bool = False) -> CoordinatorCaller | None:
    """The Codex chat with the seat, proven, for a command that paces: the plan goes on from where that ran."""
    outside = outside_caller(root, env, form, writes=True, power='grant', said=verb, gives_work=gives_work)
    if outside is None:
        return None
    from sessions_plan_run import paced_from  # call time: it sits above this part
    return paced_from(root, now, outside)


def log_use(project: Path, caller: CoordinatorCaller, verb: str, **more: object) -> None:
    """The use of a coordinator's command by the seat's own chat: in the command's transaction where it claimed one, else
    a write of its own, done here."""
    assert caller.seat is not None  # a Claude holder's use is logged by the role check
    with _writing(project) as conn:
        log_use_in(conn, caller.seat, verb, caller.proof, **more)


def log_use_in(conn: store.Connection, seat: Seat, verb: str, proof: str | None, **more: object) -> None:
    """log_use's line, in a write that is open."""
    import sessions_role  # call time: it imports the directory's readers
    roles.log(conn, sessions_role._stamp(), roles.COORDINATOR, seat.revision, seat.member, USED,
              {'verb': verb, 'proof': proof, 'chat': seat.chat, **more})


def seat_proof(env: Mapping[str, str], project: Path, conn: store.Connection,
               walk: list[identity.Proc] | None) -> str | None:
    """How the calling Codex chat is proven the seat's own ('walk' or 'env'); None: it is not, or is no Codex chat."""
    seat = seat_of(conn)
    return _proof(env, project, conn, walk, seat)[1] if seat is not None and _is_joined(conn, seat) else None


def _proof(env: Mapping[str, str], project: Path, conn: store.Connection, walk: list[identity.Proc] | None,
           seat: Seat) -> tuple[str | None, str | None, str | None]:
    """(the proven chat, its proof where it is the seat's, why no chat is proven)."""
    from sessions_role_codex import _proven  # call time: it sits above this part
    asker, chat = _proven(env, project, conn, walk)
    return chat, asker.proof if chat is not None and chat == seat.chat and seat.harness != CLAUDE else None, asker.refusal


def _holder(env: Mapping[str, str], project: Path, conn: store.Connection, verb: str) -> tuple[Seated, str, str]:
    seated = project_seat(project, conn)
    if seated is None:
        raise Refusal(NO_COORDINATOR.format(verb=verb))
    chat, proof, refusal = _proof(env, project, conn, identity.read_walk(), seated.seat)
    if chat is None:
        raise Refusal(refusal or NO_COORDINATOR.format(verb=verb))
    if proof is None:
        raise Refusal(NOT_THE_SEAT.format(verb=verb, name=seat_name(project, seated.seat, conn)))
    if not _is_joined(conn, seated.seat):
        raise Refusal(SEAT_LEFT.format(verb=verb))
    return seated, chat, proof


def _is_joined(conn: sqlite3.Connection, seat: Seat) -> bool:
    member = roles.member(conn, roles.COORDINATOR, seat.member)  # type: ignore[arg-type]
    return member is not None and member.left_at is None


def _fence(project: Path, env: Mapping[str, str], verb: str, power: str) -> None:
    import sessions_role  # call time, as above
    refusal = sessions_role.power_refusal(project, power, env, entry=True)
    if refusal is None:
        return
    with _reading(project) as conn:
        if conn is not None:
            _holder(env, project, conn, verb)  # says who coordinates, or why this chat is not known
    raise Refusal(refusal)


def machine_view(root: Path, project: Path) -> tuple[Caller, StateOf]:
    """This machine's Claude chats as a caller outside Claude reads them, and which of them run."""
    caller = _with_records(root, project)
    return caller, _state_of(caller.records)


def _with_records(root: Path, project: Path) -> Caller:
    """The caller with this machine's Claude chats. None at all is an answer only where the config folder can be listed
    and holds no such folder: read as nobody, unreadable records would free every place."""
    caller = unnamed_caller(root, project)
    if not caller.records_read:
        try:
            is_unreadable = 'sessions' in os.listdir(root)
        except OSError:
            is_unreadable = True
        if is_unreadable:
            raise Refusal(RECORDS_UNREADABLE)
    return caller


def _state_of(records: tuple[Record, ...]) -> StateOf:
    """process_state, but a Claude chat out of this sandbox's view is not judged ended: pid 1 in Codex's Linux sandbox is
    codex itself, which sessions_base.process_out_of_view does not count as a sandbox. A chat closed a moment ago then
    still reads as there."""
    hidden = {(record.pid, record.proc_start) for record in records if record.out_of_view}

    def state(pid: int, proc_start: int | None) -> State:
        found = process_state(pid, proc_start)
        return State.UNVERIFIED if found is State.GONE and (pid, proc_start) in hidden else found
    return state


def tell_granted(root: Path, env: Mapping[str, str], now: datetime, project: Path, who: Who, file: SessionFile | None,
                 what: str, line: str) -> None:
    """grant's line on a Claude chat, for a coordinator outside Claude, after the commit: its window is told, what comes of
    it, and where more can be said, by member id. `file`: that chat's record."""
    from sessions_claude_wake import grant_told  # call time: it sits above this part
    told = grant_told(root, env, project, who.session_id, file, now)
    text = TELL_STARTED if told.started else TELL_USER if not told.is_told else TELL_LATER if told.end else TELL_IT
    member_id = who.session_id if told.row is None else str(told.row)
    print(text.format(name=who.shown, what=what, line=line, jobs=', '.join(f'j{job}' for job in told.started), end=told.end,
                      address=MEMBER_ADDRESS.format(member_id=member_id)))
