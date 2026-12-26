"""What the seat verbs know before their write: claim, takeover and release each planned from reads alone. Nothing is
printed, logged or deleted here: a plan says what its verb must print, log or return. The verbs and the rules both
sides ask are sessions_role_seat's, which owns the write and asks them again inside it. Part of sessions.py, one module
per area."""
from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

import role_facts as facts
import role_fence
import role_identity as identity
import sessions_msg_store as msg_store
import sessions_role as role
import sessions_role_codex as codex
import sessions_role_private as private
import sessions_role_release as hand
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
from sessions_base import Refusal, State
from sessions_coordination import Coordinator, holder_record
from sessions_files import _reading
from sessions_role_codex import SeatCaller
from sessions_role_private import Numbered

NO_CHAT_READS = "linked to no chat: none will read the role's messages"

# sessions_role_seat is imported inside each function: it imports this module, and tests replace its helpers there


@dataclass(frozen=True)
class ClaimPlan:
    caller: SeatCaller
    walk: list[identity.Proc] | None
    process: tuple[int | None, str | None]
    seen: roles.Binding | None
    legacy: Coordinator | None  # a holder from before seats had rows
    own_legacy: bool
    gone: bool  # the holder's chat is closed
    carry: hand.Carry | None
    unclaimed: bool  # nobody has the role's work yet
    handoff: str | None  # the closed chat's own file
    early: str | None  # refused before the write; the write logs it
    listed: tuple[str, ...]
    needs_because: bool  # `early` asks for --because: `listed` is printed before it
    slots: Mapping[str, object]


@dataclass(frozen=True)
class TakeoverPlan:
    to: str  # a member id; as given when refused before it was known
    shown: str  # as the lines name it
    refusal: str | None = None
    carry: hand.Carry | None = None
    from_chat: bool = False
    handoff: str | None = None
    slots: Mapping[str, object] = field(default_factory=dict)
    listed: tuple[str, ...] = ()
    asked: str = ''  # as the typed code's question names it, when `shown` does not say enough


@dataclass(frozen=True)
class ReleasePlan:
    """`code` set: print `says`, return it, no write. `table_refused` set: log it, raise it."""
    caller: SeatCaller
    walk: list[identity.Proc] | None
    process: tuple[int | None, str | None]
    seen: roles.Binding | None
    to: str | None  # a member id; as given when refused before it was known
    carry: hand.Carry | None = None
    refusal: str | None = None  # the write logs it
    table_refused: role.TableRefusal | None = None
    found: Mapping[str, object] = field(default_factory=dict)
    unfinished: tuple[str, ...] = ()
    says: tuple[str, ...] = ()
    code: int | None = None


def seat_caller(env: Mapping[str, str], project: Path, conn: store.Connection | None,
                walk: list[identity.Proc] | None, name: str, joined: bool = False) -> SeatCaller:
    """`joined`: a member that left counts as none; a Codex chat's always does."""
    caller = identity.resolve(env, project, walk, conn)
    if conn is not None and work.is_building(name) and codex.asks(env, caller):
        return codex.codex_member(env, project, conn, walk, name)
    return _by_session(conn, name, caller, joined)


def asked_again(env: Mapping[str, str], project: Path, conn: store.Connection, walk: list[identity.Proc] | None,
                name: str, asker: SeatCaller, joined: bool = False) -> SeatCaller:
    """The plan's caller, its membership read again inside the write."""
    if asker.is_codex:
        return codex.codex_member(env, project, conn, walk, name)
    return _by_session(conn, name, asker.identity, joined)


def _by_session(conn: store.Connection | None, name: str, caller: identity.Caller, joined: bool) -> SeatCaller:
    member = role._member_of(conn, name, caller, joined=joined) if conn is not None else None
    found = roles.member(conn, name, member) if conn is not None and member is not None else None
    if found is not None:
        return SeatCaller(caller, member, found.session_row, 'session', None)
    return SeatCaller(caller, None, None, None, role_fence.NESTED_REFUSED if identity.nested_claude(caller) else None)


def plan_claim(speech: codex.Speech, root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str],
               state_of: Callable[[int, int | None], State]) -> ClaimPlan:
    """`speech` learns its caller before anything stored is put in words; so in plan_release."""
    import sessions_role_seat as seat
    name = args.role
    building, carry, early, unclaimed, handoff = work.is_building(name), None, None, False, None
    listed, needs_because = list[str](), False
    walk = identity.read_walk()
    process = role._own_process(root, env)
    with _reading(project) as conn:
        caller = seat_caller(env, project, conn, walk, name, joined=True)
        speech.meets(caller.identity)
        mine, row = caller.member, caller.row
        seen = roles.binding(conn, name) if conn is not None else None
        legacy = seat._legacy(conn) if seen is None and name == roles.COORDINATOR else None
        own_ids = seat._conversations(conn, caller.identity.session_rows) if conn is not None else set()
        gone = (seat.holder_gone(conn, seen, seat._records(root, env), state_of)
                if conn is not None and seen is not None and seen.holder not in (None, mine)
                and not caller.is_codex else False)  # a Codex chat takes no closed chat's role
        if caller.is_codex and conn is not None:
            early = (caller.refusal or speech.private(conn).list_refusal(name)
                     or codex.claim_flags_refusal(conn, caller, args))
        if building and conn is not None and (seen is None or seen.holder is None or seen.holder != mine):
            early = early or seat._may_claim(conn, name, caller, seen, seen, None, False, gone)
            if early is None:
                try:
                    carry = hand.for_claim(conn, name, row, args.mine,  # type: ignore[arg-type]
                                           speech.private(conn) if caller.is_codex else None)
                    unclaimed = carry is None
                    if carry and gone:
                        handoff = hand.handoff_file(root, work.ids_of(conn, carry.move.source))
                    listed = list(carry.lines) if carry else hand.first_claim(
                        conn, name, row, args.mine, write=False)  # type: ignore[arg-type]
                    if carry and gone and carry.move.jobs and not args.because and not args.dry_run:
                        needs_because = True
                        early = hand.BECAUSE.format(chat=work.name_of(conn, carry.move.source), role=name)
                except Refusal as refused:
                    early = str(refused)
    slots = (seat._left_behind(root, project, env, name, seen, carry)
             if carry and gone and early is None and not args.dry_run else {})
    own_legacy = legacy is not None and (legacy.holder in own_ids
                                         or identity.runs_as(env, walk, legacy.pid, legacy.proc_start))
    if legacy is not None and not own_legacy:
        records = seat._records(root, env)
        gone = records is not None and holder_record(legacy, records, state_of) is None
    return ClaimPlan(caller, walk, process, seen, legacy, own_legacy, gone, carry, unclaimed, handoff, early, tuple(listed),
                     needs_because, slots)


def plan_takeover(root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str]) -> TakeoverPlan:
    import sessions_role_seat as seat
    name, shown = args.role, args.to
    to: str = args.to
    carry, slots, from_chat, handoff = None, dict[str, object](), False, None
    ends = list[str]()
    gone = False
    if work.is_building(name):
        try:
            with _reading(project) as conn:
                if conn is None:
                    raise Refusal(hand.NOT_TARGET.format(member=to, role=name))
                to = hand.member_named(conn, name, to)  # type: ignore[assignment]  # None only when given None
                seen, shown = roles.binding(conn, name), work.chat_name(conn, name, to)
                target = roles.member(conn, name, to)
                there = private.loaded(conn, root, project, env) if codex.is_codex_member(target) else None
                carry = hand.for_takeover(conn, name, to, args.mine, there)
                ends = hand.seat_left(conn, name, carry, seen.holder if seen else None, to, None)
                if there is not None and (unlisted := there.list_refusal(name)) is not None:
                    raise Refusal(unlisted)
                gone = target is not None and msg_store.chat_gone(conn, target.chat_member)
                if carry is not None and (from_chat := work.is_chat(conn, carry.move.source)):
                    handoff = hand.handoff_file(root, work.ids_of(conn, carry.move.source))
        except Refusal as unplanned:
            return TakeoverPlan(to, shown, refusal=str(unplanned))
        if carry is not None and from_chat:
            slots = seat._left_behind(root, project, env, name, seen, carry)
    listed = [*(carry.lines if carry else [hand.SEAT_ONLY.format(role=name), *ends]),
              *([f'  {shown} {msg_store.CHAT_GONE}'] if gone else []),
              *(f'  unfinished there: {line}' for line in str(slots.get('unfinished') or '').splitlines()),
              *(f'  {line}' for line in hand.main_tree_line(slots.get('dirty')))]
    asked, refusal = '', None
    if not work.is_building(name):
        asked = _with_its_chat(project, name, to)
        with _reading(project) as conn:
            target = roles.member(conn, name, to) if conn is not None else None
            if conn is not None and target is not None:  # no such member: the write says so
                role._checked_harness(target.harness)
                refusal = seat.cannot_coordinate(conn, name, target)
    return TakeoverPlan(to, shown, refusal, carry, from_chat, handoff, slots, tuple(listed), asked)


def _with_its_chat(project: Path, role: str, to: str) -> str:
    """A Codex member with the chat linked to it, which reads and collects the role's messages from the takeover on: the
    typed code is the only proof of that. '' for any other member."""
    with _reading(project) as conn:
        target = roles.member(conn, role, to) if conn is not None else None
        if conn is None or not codex.is_codex_member(target):
            return ''
        chat = msg_store.holder_chat(conn, role, to)
    if chat is None:
        return f'{to}, {NO_CHAT_READS}'
    left = '' if chat.state == 'member' else f', which {msg_store.CHAT_GONE}'
    return f'{to}, the chat {msg_store.chat_named(chat)}{left}'


def plan_release(speech: codex.Speech, root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str],
                 text: str) -> ReleasePlan:
    """`text`: the note's, for the line that asks for its lessons."""
    import sessions_role_seat as seat
    name, to, refusal, carry, ends = args.role, args.to, None, None, list[str]()
    building = work.is_building(name)
    walk = identity.read_walk()
    process = role._own_process(root, env)
    table_refused: role.TableRefusal | None = None
    with _reading(project) as conn:
        caller = seat_caller(env, project, conn, walk, name)
        speech.meets(caller.identity)
        if conn is None:
            return ReleasePlan(caller, walk, process, None, to, says=(seat.NOT_HELD.format(role=name),), code=1)
        seen = roles.binding(conn, name)
        try:
            refusal = seat._release_refusal(conn, name, seen, caller)
            if refusal is None and caller.is_codex and caller.member is not None:
                refusal = codex.release_refusal(conn, caller, args)
            try:
                to = to if refusal is not None else hand.member_named(conn, name, to)
            except Refusal as unnamed:
                refusal = str(unnamed)
            refusal = refusal or seat._target_refusal(conn, name, to)
            reader = speech.private(conn) if speech.to_codex else None
            there = None
            if refusal is None and building and to and codex.is_codex_member(roles.member(conn, name, to)):
                there = speech.private(conn, for_codex=True)
                refusal = there.list_refusal(name)
            reads = there or (reader if building and caller.is_codex else None)
            if refusal is None and reads is not None and reads.unchecked is None and reads.holds(text):
                refusal = Numbered(private.NAME_IN_NOTE)
            if refusal is None and seen is not None:
                try:
                    carry = hand.for_release(conn, name, seen, to, args.mine, reader, there)
                    ends = hand.seat_left(conn, name, carry, seen.holder, None, None)
                except Refusal as refused_move:
                    refusal = str(refused_move)
        except role.TableRefusal as refused:  # read-only here: the verb writes its row once the read is closed
            table_refused = refused
            refusal = None
    plan = ReleasePlan(caller, walk, process, seen, to, carry, refusal, table_refused)
    if table_refused is not None:
        return plan
    if refusal is None and carry is not None:
        return _with_work(plan, carry, seat._left_behind(root, project, env, name, seen, carry), args, text)
    if args.dry_run:
        return replace(plan, says=(refusal,) if refusal else (hand.SEAT_ONLY.format(role=name), *ends), code=1 if refusal else 0)
    if refusal is None and seen is not None:
        with _reading(project) as conn:
            return replace(plan, found=facts.collect_facts(project, seen.claim_tip, conn))  # type: ignore[arg-type]
    return plan


def _with_work(plan: ReleasePlan, carry: hand.Carry, found: Mapping[str, object], args: argparse.Namespace,
               text: str) -> ReleasePlan:
    """A release that takes work along: refused while something is unfinished, else its list until it is confirmed."""
    unfinished = tuple(str(found.get('unfinished') or '').splitlines())
    plan = replace(plan, found=found, unfinished=unfinished)
    if unfinished and not args.unfinished and not args.dry_run:
        said = '\n'.join([hand.UNFINISHED.format(role=args.role), *(f'  {line}' for line in unfinished),
                          hand.UNFINISHED_WAY])
        return replace(plan, refusal=Numbered(said, hand.UNFINISHED_COUNT.format(count=len(unfinished))))
    if args.dry_run or args.confirm != carry.move.digest and (carry.first or args.confirm):
        digest = carry.move.digest
        again = [] if args.dry_run and not carry.first else [
            hand.CONFIRM, Numbered(hand.run_again(args, plan.to, digest), hand.CONFIRM_NUMBER.format(digest=digest))]
        says = (*([hand.CHANGED] if args.confirm and not args.dry_run else []), *carry.lines,
                *(f'  unfinished: {line}' for line in unfinished),
                *(f'  {line}' for line in hand.main_tree_line(found.get('dirty'))), *hand.lessons_line(text), *again)
        return replace(plan, says=says, code=0 if args.dry_run else 1)
    return plan
