"""role claim, owner takeover and release: seat moves (j508 spec D3, D4, D5, D6). State read before the write
transaction, by sessions_role_plan (process checks and release facts are slow); inside it the seat is read again, the
rule applied, moved by revision, mirrored and logged. Part of sessions.py, one module per area."""
from __future__ import annotations

import argparse
import contextlib
import sys
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

import git_start
import role_facts as facts
import role_fence
import role_identity as identity
import role_note_text as note_text
import sessions_role as role
import sessions_role_codex as codex
import sessions_role_mentions as mentions
import sessions_role_plan as planning
import sessions_role_release as hand
import sessions_role_store as roles
import sessions_role_tasks as role_tasks
import sessions_role_work as work
import sessions_store as store
from sessions_agreement import _coordinator_part
from sessions_base import AGREEMENT, process_state, Record, RecordsUnavailable, Refusal, State
from sessions_coordination import Coordinator, holder_record
from sessions_directory import _terminal_only, find_caller
from sessions_files import _input_text, _reading, _writing
from sessions_role_codex import SeatCaller
from sessions_role_private import Numbered
from sessions_role_release import CHANGED, NOT_TARGET
from sessions_seat import CLAUDE
from sessions_seat_move import late

HELD = '{role} is held by {member} ({harness}); the user can move the role'
RESERVED = '{role} is reserved for {member}; the user can move the role'
RESERVED_MOVE = RESERVED + ', in their own terminal: sessions.py role claim {role} --takeover --to <chat>'
ALREADY = 'you already hold {role} (revision {revision})'
NOT_CLAUDE_MEMBER = 'only a Claude member of {role} claims it (role join {role} first)'
SETUP_FIRST = "This project's agreement has no coordinator section: show the user `sessions.py setup --coordinator --dry-run` first."
TAKEOVER_TO = 'role claim --takeover needs --to <member>'
CODEX_NO_CHAT = ("That Codex member has no chat in this project's messages that could take the seat. Name such a chat by its id "
                 '(codex-...), or new-codex for a new one. Nothing changed.')
NOT_HELD = 'nobody holds {role}: nothing to release'
TEXT_OVER = 'note text is {size} characters, over {limit}: refused, nothing written'
TEXT_UNREADABLE = 'cannot read the note file {path} ({reason}): refused, nothing written'
OWNER_COMPLETES = ('{member} has no session to claim with (a Codex chat): the user completes it with role claim '
                   '{role} --takeover --to {member_id}')
# j728 D1: a vacant power seat refuses every caller but grants, push roles and the owner: never by a bare release
RELEASE_TO = 'name the next holder with --to; or the owner switches the fence off first (role fence {role} off)'
NO_FENCE = '{role} has no fence: only {roles} have one'
READ_INBOX = 'Messages to this role may wait: read msg inbox.'
FENCE_SAME = '{role} fence already {state}: nothing changed'
FENCE_SET = '{role} fence {state}'
FENCE_ON_VACANT = ('{role} seat vacant: every push refused until a member claims it (role claim {role}) or the owner '
                   'moves it (role claim {role} --takeover --to <member>)')


def holder_gone(conn: store.Connection, held: roles.Binding, records: list | None,
                state_of: Callable[[int, int | None], State]) -> bool:
    """Spec D4: a Claude holder with no RUNNING or UNVERIFIED record, by its stored pid+start or by its conversation
    id or a former id. Records unreadable (None), a Codex, Pi or AG holder, an unknown row -> never gone."""
    if records is None or held.holder is None:
        return False
    found = roles.member(conn, held.role, held.holder)
    if found is None or found.harness != 'claude' or found.session_row is None:
        return False
    return live_record(conn, found, records, state_of) is None


def live_record(conn: store.Connection, found: roles.Member, records: list,
                state_of: Callable[[int, int | None], State]) -> Record | None:
    """`found`'s RUNNING or UNVERIFIED record, by its stored pid+start or by its row's conversation id or a former
    id; None when none. Reads the records directly: a session in a linked worktree counts (j529 I2)."""
    ids = [row[0] for row in conn.execute('SELECT conversation_id FROM sessions WHERE id = ? UNION ALL SELECT '
                                          'conversation_id FROM former_ids WHERE session = ?',
                                          (found.session_row, found.session_row)) if row[0]]
    start = identity.start_value(found.proc_start)
    for index, conversation in enumerate(ids or ['']):
        held_by = Coordinator(holder=conversation, pid=found.pid if index == 0 else None,
                              proc_start=start if index == 0 else None, since='', data={})
        record = holder_record(held_by, records, state_of)
        if record is not None:
            return record
    return None


def claude_chat_open(conn: store.Connection, chat: str, records: list | None,
                     state_of: Callable[[int, int | None], State] = process_state) -> bool | None:
    """Whether the Claude chat of row `chat` runs, by any record of it; `records`, and so the answer, None: cannot be told."""
    return claude_record(conn, chat, records, state_of) is not None if records is not None else None


def claude_record(conn: store.Connection, chat: str, records: list,
                  state_of: Callable[[int, int | None], State] = process_state) -> Record | None:
    """The record that chat runs under. By its process too: after a /clear its row holds the id of before until the chat
    writes again."""
    process = conn.execute('SELECT pid, proc_start FROM sessions WHERE id = ?', (int(chat),)).fetchone() or (None, None)
    found = roles.Member(roles.COORDINATOR, chat, int(chat), CLAUDE, process[0], process[1], '', '', '', None)
    return live_record(conn, found, records, state_of)


def setup_first(project: Path | None, name: str) -> bool:
    """`role claim` refuses with SETUP_FIRST: the coordinator role and an agreement without the coordinator section
    (unreadable, or no project, counts as without). Role lines offer `setup` by the same check (j529 I1)."""
    if name != roles.COORDINATOR:
        return False
    try:
        text = (project / AGREEMENT).read_text(encoding='utf-8') if project is not None else ''
    except OSError:
        text = ''
    return not _coordinator_part(text)


def _processes(root: Path, env: Mapping[str, str], state_of: Callable[[int, int | None], State],
               ) -> tuple[list | None, Callable[[int, int | None], State]]:
    """holder_gone's slow half, read before the write takes its lock: the session records and each process's state."""
    records = _records(root, env)
    states = {(record.pid, record.proc_start): state_of(record.pid, record.proc_start) for record in records or ()}
    return records, lambda pid, start: states.get((pid, start), State.UNVERIFIED)


def _main_tip(project: Path) -> str | None:
    return git_start.text(project, 'rev-parse', '--verify', '--quiet', 'main', seconds=5) or None


def _records(root: Path, env: Mapping[str, str]) -> list | None:
    try:
        return list(find_caller(root, env).records)
    except RecordsUnavailable:
        return None


def _conversations(conn: store.Connection, rows: tuple[int, ...]) -> set[str]:
    """Every conversation id the caller's rows have had (a legacy holder that is the caller's own: spec D3)."""
    found: set[str] = set()
    for row in rows:
        found |= {value for (value,) in conn.execute('SELECT conversation_id FROM sessions WHERE id = ? UNION SELECT '
                                                      'conversation_id FROM former_ids WHERE session = ?', (row, row))
                  if value}
    return found


def _legacy(conn: store.Connection | None) -> Coordinator | None:
    """No binding yet: coordinator.data's holder counts as the seat's (spec D3)."""
    import sessions_coordination
    return sessions_coordination._coordinator_from(store.read_coordinator(conn)) if conn is not None else None


def _key(found: Coordinator | None) -> tuple | None:
    """A legacy holder as compared before and inside the write transaction."""
    return (found.holder, found.pid, found.proc_start) if found is not None else None


def _mirror(conn: store.Connection, name: str, stamp: str) -> None:
    """The coordinator record rewritten from what is stored (day, grants, queue kept), never rebuilt from None; the
    holder fields come from the binding (store.write_coordinator, spec D6)."""
    if name == roles.COORDINATOR:
        store.write_coordinator(conn, dict(store.read_coordinator(conn) or {}), stamp)


@contextlib.contextmanager
def _table_refusal_row(project: Path, stamp: str, name: str, action: str, asker: SeatCaller,
                       joined: bool = False) -> Iterator[None]:
    """A harness-table refusal inside the write transaction rolls it back with its log row: the row is written after,
    in a small write of its own, and the refusal goes on (every role verb logs where a write transaction exists)."""
    try:
        yield
    except role.TableRefusal as refused:
        _table_refusal_logged(project, stamp, name, action, asker, refused, joined)
        raise


def _table_refusal_logged(project: Path, stamp: str, name: str, action: str, asker: SeatCaller,
                          refused: role.TableRefusal, joined: bool = False) -> None:
    caller = asker.identity
    with _writing(project) as conn:
        member = asker.member if asker.is_codex else role._member_of(conn, name, caller, joined=joined)
        role._log(conn, stamp, name, member, action, {'refusal': str(refused), 'how': caller.how, **asker.log_proof()})


def claim(root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str], stamp: str,
          state_of: Callable[[int, int | None], State] = process_state) -> int:
    if args.role == roles.COORDINATOR:
        from sessions_seat_handover import claim_offered  # call time: it imports this module
        if (code := claim_offered(root, project, args, env, stamp)) is not None:
            return code
    with codex.speaking(root, project, env, args.role) as speech:
        return _claim(speech, root, project, args, env, stamp, state_of)


def _claim(speech: codex.Speech, root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str],
           stamp: str, state_of: Callable[[int, int | None], State]) -> int:
    name = args.role
    bad = role.role_name_refusal(name)
    if bad is not None:
        return speech.refuse(bad)
    if setup_first(project, name):
        return speech.refuse(SETUP_FIRST)
    if (flags := hand.flags_refusal(args)) is not None:
        return speech.refuse(flags)
    now_at = hand.moment(stamp)
    plan = planning.plan_claim(speech, root, project, args, env, state_of)
    caller, seen, carry, gone = plan.caller.identity, plan.seen, plan.carry, plan.gone
    if plan.needs_because:
        speech.say(*plan.listed)
    if args.dry_run:
        if plan.early:
            return speech.refuse(plan.early)
        held = seen is not None and seen.holder is not None and seen.holder == plan.caller.member
        speech.say(*([ALREADY.format(role=name, revision=seen.revision)] if held and seen else plan.listed))
        return 0
    if work.is_building(name):
        hand.drop_old_snapshots(project, now_at)
    tip = _main_tip(project)
    written, writer, before, more = None, '', '', list[str]()
    with (_moved_whole(project, stamp, name, 'claim refused'),
          hand.snapshot(project, name, now_at, carry is not None and carry.first and plan.early is None,
                        speech.to_codex) as shot,
          _table_refusal_row(project, stamp, name, 'claim refused', plan.caller, joined=True),
          contextlib.nullcontext(_processes(root, env, state_of) if carry and gone else None) as processes,
          _writing(project) as conn):
        now = roles.binding(conn, name)
        asker = planning.asked_again(env, project, conn, plan.walk, name, plan.caller, joined=True)
        mine = asker.member
        if processes is not None and now is not None:  # its chat may have been opened again during the reads
            gone = holder_gone(conn, now, *processes)
        refusal = _may_claim(conn, name, asker, seen, now, plan.legacy, plan.own_legacy, gone)
        if refusal is None and now is None and name == roles.COORDINATOR and _key(_legacy(conn)) != _key(plan.legacy):
            refusal = CHANGED  # F-M5: a register --coordinator since the read; no revision guards a legacy holder
        if refusal is None and plan.unclaimed and asker.row is not None:
            refusal = hand.second_role(conn, name, asker.row)
        refusal, move = _still(conn, refusal or plan.early, carry)
        if refusal is not None and name == roles.COORDINATOR:
            refusal = late(conn, project, [str(row) for row in asker.identity.session_rows], now_at) or refusal
        if refusal is not None:
            role._log(conn, stamp, name, mine, 'claim refused',
                      {'refusal': refusal, 'how': caller.how, **asker.log_proof()})
            return speech.refuse(refusal)
        if now is None or now.holder != mine:  # spec D5: a gain needs the stored harness in the table (L7)
            role._checked_harness(roles.member(conn, name, mine).harness)  # type: ignore[arg-type, union-attr]
        if now is not None and now.holder == mine:
            role._refresh(conn, plan.process, caller)  # spec D1: a resumed holder's new process (F-M4)
            _mirror(conn, name, stamp)
            role._log(conn, stamp, name, mine, 'claim', {'kept': True, **asker.log_proof()})
            note = ALREADY.format(role=name, revision=now.revision)
        else:
            revision = roles.move_seat(conn, name, now.revision if now else None, holder=mine, reserved_for=None,
                                       fence_hash=None, claim_tip=tip, since=stamp)
            role._refresh(conn, plan.process, caller)
            _mirror(conn, name, stamp)
            roles.log(conn, stamp, name, revision, mine, 'claim',
                      {'from': now.holder if now else (plan.legacy.holder if plan.legacy else None), 'to': mine,
                       'because': args.because or '', **asker.log_proof()})
            note = f'you hold {name} now (revision {revision})'
            if carry is not None and move is not None:
                more, kept_slots = hand.hand_over(conn, carry, move, revision, mine, stamp)  # type: ignore[arg-type]
                more += carry.hidden
                _carried_note(conn, name, revision, stamp, plan.slots, kept_slots, gone, plan.handoff)
                if gone and move.jobs:
                    before = hand.taken_text(conn, move, args.because or '')
                shot.moved = True
            elif plan.unclaimed:
                more = hand.first_claim(conn, name, asker.row, args.mine, write=True)  # type: ignore[arg-type]
            if asker.is_codex:
                more.append(role_tasks.tell_of_claim(conn, project, name, asker, speech.private(conn), stamp))
            elif (holder := roles.member(conn, name, mine)) is not None and (  # type: ignore[arg-type]
                    told := role_tasks.tell_of_seat(conn, project, name, holder, stamp, before)):
                more.append(told)
            written, carries = roles.latest_note(conn, name), work.carries_work(conn, name)
            writer = (note_text.note_writer(conn, name, written.written_by, work.chat_name(conn, name, written.written_by))
                      if written is not None else '')
    speech.say(note, *more, *hand.snapshot_line(shot))
    if written is not None:  # spec D3: a claim shows the release note the seat was left with
        speech.say(*speech.framed(writer, written.facts, written.text, name if carries else None))
    if asker.is_codex:  # a ring for these went to the last holder
        speech.say(READ_INBOX)
    elif not role.fence_installed(project):  # a Codex chat does not install it
        speech.say(role.NO_HOOK)
    return 0


def _may_claim(conn: store.Connection, name: str, asker: SeatCaller, seen: roles.Binding | None,
               now: roles.Binding | None, legacy: Coordinator | None, own_legacy: bool, gone: bool) -> str | None:
    refusal = asker.refusal or _claim_refusal(conn, name, asker.member, seen, now, legacy, own_legacy, gone)
    if refusal is None and asker.is_codex and asker.member is not None:
        refusal = codex.claim_refusal(conn, name, asker.member, now)
    return refusal


def _claim_refusal(conn: store.Connection, name: str, mine: str | None, seen: roles.Binding | None,
                   now: roles.Binding | None, legacy: Coordinator | None, own_legacy: bool, gone: bool) -> str | None:
    """Spec D3's rules on the seat as it stands inside the write transaction. `own_legacy`: the legacy holder is one
    of the caller's conversation ids or its own running process (same pid and start, proven by the walk)."""
    if mine is None:
        return NOT_CLAUDE_MEMBER.format(role=name)
    if now is not None and now.holder == mine:
        return None
    if now is not None and now.holder is not None and (seen is None or now.holder != seen.holder or not gone):
        found = roles.member(conn, name, now.holder)
        return HELD.format(role=name, member=work.chat_name(conn, name, now.holder),
                           harness=found.harness if found else 'unknown')
    if (seen.revision if seen else None) != (now.revision if now else None):
        return CHANGED
    if (now is not None and now.reserved_for is not None and now.reserved_for != mine
            and not _released_it(conn, now, mine)):
        said = RESERVED_MOVE if work.carries_work(conn, name) else RESERVED
        return said.format(role=name, member=work.chat_shown(conn, name, now.reserved_for))
    if now is None and legacy is not None and not own_legacy and not gone:
        return HELD.format(role=name, member=legacy.holder[:8], harness='claude')
    return None


def _released_it(conn: store.Connection, now: roles.Binding, mine: str) -> bool:
    """The chat that released a building role takes it back while nobody has claimed it."""
    return work.is_building(now.role) and note_text.released_by(conn, now.role, mine, now.revision)


def _still(conn: store.Connection, refusal: str | None, carry: hand.Carry | None,
           releasing: bool = False) -> tuple[str | None, work.WorkMove | None]:
    """The refusal so far, else the listed move planned again in the write, or why it is no longer the same."""
    if refusal is not None or carry is None:
        return refusal, None
    try:
        return None, hand.again(conn, carry, releasing)
    except Refusal as refused:
        return str(refused), None


@contextlib.contextmanager
def _moved_whole(project: Path, stamp: str, name: str, action: str) -> Iterator[None]:
    """A move whose proof failed: said and logged here, once the seat verb's own write has rolled back with the move."""
    try:
        yield
    except work.WorkNotMoved as failed:
        said = hand.NOT_MOVED.format(role=name, reason=failed)
        with _writing(project) as conn:
            role._log(conn, stamp, name, None, action, {'refusal': said})
        raise Refusal(said) from failed


def _left_behind(root: Path, project: Path, env: Mapping[str, str], name: str, seen: roles.Binding | None,
                 carry: hand.Carry) -> dict[str, object]:
    """The note's facts of a chat that cannot write one: git and process reads, before the write."""
    with _reading(project) as conn:
        unfinished = hand.readiness(project, root, env, conn, carry.move)  # type: ignore[arg-type]
    branches = facts.branches_naming(project, carry.move.jobs)
    with _reading(project) as conn:
        scope = hand.scope_of(conn, carry, branches)  # type: ignore[arg-type]
    tip = seen.claim_tip if seen else None
    with _reading(project) as conn:
        found = facts.collect_facts(project, tip, conn, scope=scope)  # type: ignore[arg-type]
    return {**({'unfinished': '\n'.join(unfinished)} if unfinished else {}), **found}


def _carried_note(conn: store.Connection, name: str, revision: int, stamp: str, found: Mapping[str, object],
                  slots: Mapping[str, str], from_chat: bool, handoff: str | None = None) -> None:
    """A note where no chat wrote one; else, when the move left something nowhere but here (a wait, questions of a
    chat that released with an older copy), the release's note again, with it."""
    if from_chat:
        own = {note_text.HANDOFF_SLOT: handoff} if handoff else {}
        roles.write_note(conn, name, revision, hand.WRITER, stamp, {**own, **slots, **found}, note_text.COULD_NOT_WRITE)
    elif kept := {slot: said for slot, said in slots.items() if slot != 'moved'}:
        old = roles.latest_note(conn, name)
        roles.write_note(conn, name, revision, old.written_by if old else hand.WRITER, stamp,
                         {**(old.facts if old else {}), **kept}, old.text if old else '')


def takeover(root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str], stamp: str) -> int:
    """Owner command (spec D3): the seat to --to in any state. A building role's work goes to its chat's row. A Pi member on either
    side (j614 S2b T7): its row's name, state `bound` and wake file follow in this write (sessions_pi_seat); the seat
    only, never jobs, grant or starts."""
    import sessions_pi_seat as pi_seat  # call time: it reaches the Pi rows' plumbing
    name = args.role
    bad = role.role_name_refusal(name)
    if bad is not None:
        return role._say(bad)
    if not args.to:
        print(TAKEOVER_TO)
        return 2
    if (flags := hand.flags_refusal(args)) is not None:
        return role._say(flags)
    if work.is_building(name) and _outside_asked(root, project, name, env, stamp, args.dry_run):
        return 1
    role._known_harnesses()  # damaged table: refused before the owner prompt and any write
    if name == roles.COORDINATOR:
        from sessions_seat_press import run_typed  # call time: it imports this module
        if (code := run_typed(root, project, args, env, stamp)) is not None:
            return code
    plan = planning.plan_takeover(root, project, args, env)
    if plan.refusal is not None:
        if not args.dry_run:
            with _writing(project) as conn:
                role._log(conn, stamp, name, None, 'takeover refused', {'refusal': plan.refusal, 'to': plan.to})
        return role._say(plan.refusal)
    building, carry = work.is_building(name), plan.carry
    if args.dry_run:
        print('\n'.join(plan.listed))
        return 0
    walk, console = identity.read_walk(), identity.open_console()
    if carry is not None and console is not None:
        try:
            console.show(list(plan.listed))
        except Exception:  # a list the user could not see is not what they type the code for
            console = None
    if not identity.owner_at_console(env, walk, console, f'move {name} to {plan.asked or plan.shown}'):
        with _writing(project) as conn:
            role._log(conn, stamp, name, None, 'takeover refused', {'refusal': 'owner proof', 'to': plan.to})
        return role._say(role.OWNER_ONLY)
    tip, now_at, more = _main_tip(project), hand.moment(stamp), list[str]()
    if building:
        hand.drop_old_snapshots(project, now_at)
    with (_moved_whole(project, stamp, name, 'takeover refused'),
          hand.snapshot(project, name, now_at, carry is not None and carry.first) as shot,
          _writing(project) as conn, pi_seat.following(project, env) as follow):
        target = roles.member(conn, name, plan.to)
        if target is None or target.left_at is not None and not codex.is_gone_with_work(conn, target):
            role._log(conn, stamp, name, None, 'takeover refused', {'refusal': 'not a member', 'to': plan.to})
            return role._say(NOT_TARGET.format(member=plan.to, role=name))
        role._checked_harness(target.harness)  # spec D5: a name out of the table is no target; nothing written
        refused = cannot_coordinate(conn, name, target) or pi_seat.target_refusal(conn, name, target)
        if refused is None and building and carry is None:
            try:
                refused = CHANGED if hand.for_takeover(conn, name, plan.to, args.mine) is not None else None
            except Refusal as later:
                refused = str(later)
        refused, move = _still(conn, refused, carry)
        if refused is not None:
            role._log(conn, stamp, name, None, 'takeover refused', {'refusal': refused, 'to': plan.to})
            return role._say(refused)
        now = roles.binding(conn, name)
        revision = roles.move_seat(conn, name, now.revision if now else None, holder=plan.to, reserved_for=None,
                                   fence_hash=None, claim_tip=tip, since=stamp)
        if carry is not None and move is not None:
            more, kept_slots = hand.hand_over(conn, carry, move, revision, plan.to, stamp)
            more += carry.hidden
            _carried_note(conn, name, revision, stamp, plan.slots, kept_slots, plan.from_chat, plan.handoff)
            chat = work.name_of(conn, move.target)
            more.append(codex.OPEN_THERE.format(label=note_text.one_line(chat), role=name)
                        if codex.is_codex_row(conn, move.target)
                        else f"Next, in {chat}'s chat: sessions.py role show {name}")
            shot.moved = True
        more += hand.seat_left(conn, name, carry, now.holder if now else None, plan.to, stamp)
        follow(conn, name, now.holder if now else None, plan.to, target.label, stamp)
        _mirror(conn, name, stamp)
        roles.log(conn, stamp, name, revision, plan.to, 'takeover',
                  {'from': now.holder if now else None, 'to': plan.to})
        if (now is None or now.holder != plan.to) and (
                told := role_tasks.tell_of_seat(conn, project, name, target, stamp)):
            more.append(told)
    print('\n'.join([f'{name} moved to {plan.shown} ({target.harness}), revision {revision}', *more,
                     *hand.snapshot_line(shot)]))
    return 0


def _outside_asked(root: Path, project: Path, name: str, env: Mapping[str, str], stamp: str, dry_run: bool) -> bool:
    """A takeover an outside chat asked for, told no before its list is read to it: the user's alone."""
    with codex.speaking(root, project, env, name) as speech:
        walk = identity.read_walk()
        with _reading(project) as conn:
            asker = planning.seat_caller(env, project, conn, walk, name)
        speech.meets(asker.identity)
        if not speech.to_codex:
            return False
        refusal = Numbered(codex.USER_TAKES.format(role=name))
        if not dry_run:
            with _writing(project) as conn:
                role._log(conn, stamp, name, asker.member, 'takeover refused',
                          {'refusal': refusal, 'how': asker.identity.how, **asker.log_proof()})
        speech.refuse(refusal)
    return True


def _note_text(args: argparse.Namespace, speech: codex.Speech) -> tuple[str, str | None]:
    """The release note's free text from --text or --text-file, and the refusal when it cannot be used."""
    if args.text_file is not None:  # an empty path is refused, not a release without its note
        try:  # the project's one --text-file reader: `-` is standard input, UTF-16 by its mark
            text = speech.text_from_file(args.text_file) if speech.to_codex else _input_text(args.text_file, 'note')
        except Refusal as error:
            told = speech.to_codex and error.__cause__ is None  # which places it may name is in the words alone
            return '', TEXT_UNREADABLE.format(path=args.text_file or '""',
                                              reason=error if told else type(error.__cause__ or error).__name__)
    else:
        text = args.text or ''
    if len(text) > roles.ROLE_NOTE_TEXT_MAX:
        return '', Numbered(TEXT_OVER.format(size=len(text), limit=roles.ROLE_NOTE_TEXT_MAX))
    return text, None


def _release_refusal(conn: store.Connection, name: str, seat: roles.Binding | None, asker: SeatCaller) -> str | None:
    """Holder only (spec D3): the caller's own session row, or for a building role the Codex chat whose member
    holds it. A display form proves nothing; no owner route."""
    if seat is None or seat.holder is None:
        return NOT_HELD.format(role=name)
    if role_fence.holder_proof(asker.identity, seat.holder):
        return None
    if asker.is_codex and asker.member == seat.holder and work.is_building(name):
        return None
    if asker.refusal is not None:
        return asker.refusal
    found = roles.member(conn, name, seat.holder)
    return role.POWER_REFUSED.format(role=name, member=work.chat_name(conn, name, seat.holder),
                                     harness=found.harness if found else 'unknown', time=seat.since)


def cannot_coordinate(conn: store.Connection, name: str, target: roles.Member) -> str | None:
    """Why the user's takeover does not give `target` the coordinator's seat at once: a chat outside Claude takes it itself
    (sessions_seat_press.run_typed), so a member without one cannot. Asked before the user is, and again in the write."""
    if name != roles.COORDINATOR or target.harness == CLAUDE:
        return None
    from sessions_pi_seat import target_refusal  # call time: it reaches the Pi rows' plumbing
    return target_refusal(conn, name, target) or CODEX_NO_CHAT


def _target_refusal(conn: store.Connection, name: str, to: str | None) -> str | None:
    """--to names an active member whose harness is in the table (spec D3, D5; an unknown harness is no seat target
    -> Refusal)."""
    if to is None:
        return None
    target = roles.member(conn, name, to)
    if target is None or target.left_at is not None:
        return NOT_TARGET.format(member=work.chat_name(conn, name, to), role=name)
    role._checked_harness(target.harness)
    return None


def release(root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str], stamp: str) -> int:
    if args.role == roles.COORDINATOR and args.to is not None:
        from sessions_seat_handover import hand_over  # call time: it imports this module
        return hand_over(root, project, args, env, stamp)
    with codex.speaking(root, project, env, args.role) as speech:
        return _release(speech, root, project, args, env, stamp)


def _release(speech: codex.Speech, root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str],
             stamp: str) -> int:
    """Spec D3, D5: text, holder and target checked, then the facts (slow) before the write; inside it holder and
    revision read again, else CHANGED; the note at revision + 1, the seat vacant (reserved for --to), mirrored, logged
    {"from": holder, "to": null}."""
    name = args.role
    if name in role.ROLE_POWERS and not args.to and not _fence_off(project, name):
        return speech.refuse(RELEASE_TO.format(role=name))  # before any write, no row
    if (flags := hand.flags_refusal(args)) is not None:
        return speech.refuse(flags)
    text, refusal = _note_text(args, speech)
    if refusal is not None:
        return speech.refuse(refusal)
    plan = planning.plan_release(speech, root, project, args, env, text)
    if plan.table_refused is not None:
        _table_refusal_logged(project, stamp, name, 'release refused', plan.caller, plan.table_refused)
        raise plan.table_refused
    if plan.code is not None:
        if plan.refusal is not None:
            return speech.refuse(plan.refusal)
        speech.say(*plan.says)
        return plan.code
    seen, carry, refusal, found = plan.seen, plan.carry, plan.refusal, plan.found
    now_at, more = hand.moment(stamp), list[str]()
    if work.is_building(name):
        hand.drop_old_snapshots(project, now_at)
    with (_moved_whole(project, stamp, name, 'release refused'),
          hand.snapshot(project, name, now_at, carry is not None and carry.first and refusal is None,
                        speech.to_codex) as shot,
          _table_refusal_row(project, stamp, name, 'release refused', plan.caller), _writing(project) as conn):
        now = roles.binding(conn, name)
        asker = planning.asked_again(env, project, conn, plan.walk, name, plan.caller)
        if now is None or seen is None or (now.holder, now.revision) != (seen.holder, seen.revision):
            refusal = refusal or CHANGED
        refusal = (refusal or _release_refusal(conn, name, now, asker)
                   or _target_refusal(conn, name, plan.to))
        if refusal is None and name in role.ROLE_POWERS and not plan.to and name not in role_fence.fence_off(conn):
            refusal = RELEASE_TO.format(role=name)  # the owner switched the fence on since the first read
        refusal, move = _still(conn, refusal, carry, releasing=True)
        if refusal is not None or now is None or now.holder is None:
            refusal = refusal or CHANGED
            role._log(conn, stamp, name, asker.member, 'release refused',
                      {'refusal': refusal, 'how': asker.identity.how, **asker.log_proof()})
            return speech.refuse(refusal)
        holder, revision = now.holder, now.revision + 1
        roles.move_seat(conn, name, now.revision, holder=None, reserved_for=plan.to, fence_hash=None, claim_tip=None,
                        since=stamp)
        if carry is not None and move is not None:
            more, slots = hand.hand_over(conn, carry, move, revision, holder, stamp)
            more += carry.hidden
            found = {**slots, **found}
            shot.moved = True
        more += hand.seat_left(conn, name, carry, holder, None, stamp)
        roles.write_note(conn, name, revision, holder, stamp, found, text)
        role._refresh(conn, plan.process, asker.identity)
        _mirror(conn, name, stamp)
        roles.log(conn, stamp, name, revision, holder, 'release',
                  {'from': holder, 'to': None, 'reservedFor': plan.to, **asker.log_proof()})
        target = roles.member(conn, name, plan.to) if plan.to else None
        to = work.chat_name(conn, name, plan.to) if plan.to else ''
        if carry is not None:
            left = work.name_of(conn, carry.move.source)
            who = f"in {to}'s chat" if target is not None else 'in the chat that takes it'
            steps = [f'It waits with the role. Next, {who}: sessions.py role claim {name}. Until then this chat can '
                     'claim it back the same way.']
            if target is not None and codex.is_codex_row(conn, target.session_row or 0):
                steps = [f'It waits with the role. {codex.OPEN_THERE.format(label=to, role=name)}',
                         f'Until then this chat can claim it back: sessions.py role claim {name}']
            if codex.is_codex_row(conn, carry.move.source):
                more.append(f'{work.chat_name(conn, name, holder)}: {codex.HELPERS_UNCOUNTED}')
            more += [*(f'Unfinished, named in the note: {line}' for line in plan.unfinished),
                     *hand.main_tree_line(found.get('dirty')), *hand.lessons_line(text), *steps]
    speech.say(Numbered(f'released {name} (revision {revision})' + (f', reserved for {to}' if to else ''),
                        f'released (revision {revision})'), *more,
               *hand.snapshot_line(shot))
    if target is not None and target.session_row is None:  # claim proves a member by its session row (spec D3)
        speech.say(OWNER_COMPLETES.format(role=name, member=to, member_id=target.member_id))
    if carry is not None and carry.first and not speech.to_codex:  # after the commit: a slow walk through files
        sys.stdout.flush()  # cut short there, the release is still seen to be made
        if listed := mentions.lines(project, left, name):
            speech.say(*listed)
    return 0


def _fence_off(project: Path, name: str) -> bool:
    with _reading(project) as conn:
        return conn is not None and name in role_fence.fence_off(conn)  # type: ignore[arg-type]


def fence_switch(project: Path, args: argparse.Namespace, env: Mapping[str, str], stamp: str) -> int:
    """Owner command (j728 W2): `role fence <role> off|on` lists or unlists the role in role_fence.ROLE_FENCE_OFF_KEY;
    seat row, revision and notes untouched (on again = the same holder). The user's terminal only (_terminal_only:
    a session, Pi or a Bash sandbox refused first), then the code typed at the console; one role_log row naming the
    holder and revision at the time."""
    name, state = args.role, args.state
    if name not in role.ROLE_POWERS:
        return role._say(NO_FENCE.format(role=name, roles=', '.join(sorted(role.ROLE_POWERS))))
    _terminal_only(env, can_ask=False)  # asked below
    walk = identity.read_walk()
    if not identity.owner_at_console(env, walk, identity.open_console(), f'fence {name} {state}'):
        with _writing(project) as conn:
            role._log(conn, stamp, name, None, 'fence refused', {'refusal': 'owner proof', 'state': state})
        return role._say(role.OWNER_ONLY)
    off = state == 'off'
    with _writing(project) as conn:
        listed = role_fence.fence_off(conn)  # type: ignore[arg-type]
        if (name in listed) == off:
            said = FENCE_SAME.format(role=name, state=state)
        else:
            store.set_setting(conn, role_fence.ROLE_FENCE_OFF_KEY,
                              [*listed, name] if off else [item for item in listed if item != name])
            seat = roles.binding(conn, name)
            holder, revision = (seat.holder, seat.revision) if seat else (None, 0)
            roles.log(conn, stamp, name, revision, None, f'fence {state}', {'holder': holder, 'revision': revision})
            said = FENCE_SET.format(role=name, state=state)
            if not off and seat is not None and holder is None:  # j728 anti-goal: never a silent refuse-all
                said += '\n' + FENCE_ON_VACANT.format(role=name)
    print(said)
    return 0
