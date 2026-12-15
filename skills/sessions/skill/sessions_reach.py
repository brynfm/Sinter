"""reach: may a model's message to a session go now (spec 2026-10-17 D5); a merged source's tab or retired name
answers with its target (j219). Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

from sessions_base import process_state, State
from sessions_transcript import Warmth
from sessions_coordination import Coordinator, holder_record, project_coordinator, _queued_of
from sessions_directory import build_directory, Caller, Directory, Row, send_address, _session_caller, _waits_on
from sessions_resolve import _retired


BY_NAME = 'a session name, not an address'


def _reach_row(directory: Directory, text: str) -> tuple[Row | None, str]:
    """The one running session `text` addresses, as a message addresses it: its address (case does not matter),
    `uds:` and its messaging pipe, or the start of its id (eight or more characters); last, its session name (j313:
    the coordinator asks for an address by name), and then BY_NAME. Not resolve_session, which refuses addresses.
    None and why when it addresses no running session, or several (a shared address: the engine refuses a bare send
    to it, and judges the pipe)."""
    key = text.strip()
    low = key.casefold()
    by_name = False
    if low.startswith('uds:'):
        found = [row for row in directory.running
                 if row.record is not None and row.record.pipe and row.record.pipe.casefold() == low[4:]]
    else:
        found = [row for row in directory.running if row.address and row.address.casefold() == low]
        if not found and len(key) >= 8:
            found = [row for row in directory.running if row.session_id.casefold().startswith(low)]
        if not found and low:
            found = [row for row in directory.running if row.name and row.name.casefold() == low]
            by_name = True
    if len(found) > 1:
        return None, 'ambiguous'
    if not found:
        return None, 'not a running session'
    return found[0], BY_NAME if by_name else ''


def _hands_back(caller: Caller, directory: Directory, coordinator: Coordinator | None, row: Row | None) -> bool:
    """Whether the caller holds open work from the running session `row`: a request in its backlog, or an item `row`
    queued for it (a /clear on either side changes nothing). A message to `row` then answers that work, and the hook
    files it in a cold `row`'s queue as a follow-up, not a new request (review M5)."""
    if row is None:
        return False
    mine = directory.files.get(caller.session_id)
    senders = [entry.from_id for entry in (mine.backlog if mine is not None else ())]
    senders += [item.sender.session_id for item in _queued_of(coordinator, caller.session_id, mine)
                if item.sender is not None]
    return any(directory.aliases.get(sender, sender) == row.session_id for sender in senders)


def _reach_answer(allow: bool, why: str, receiver: tuple[str, str] | None, warm: Warmth, hand_back: bool,
                  send_to: str | None) -> dict:
    """reach's verdict, one shape whatever answered (the mod's send hook reads every key): `receiver` (name, id)."""
    return {'allow': allow, 'id': receiver[1] if receiver is not None else None,
            'name': receiver[0] if receiver is not None else None, 'cold': warm.cold,
            'idleMinutes': warm.idle_minutes, 'context': warm.context, 'why': why, 'handBack': hand_back,
            'sendTo': send_to}


def _merge_target_of(directory: Directory, row: Row | None, to: str) -> tuple[str, Row | None] | None:
    """(the target's id now, its running row) when `to` addresses a merged source: its running tab (address, pipe,
    id) or a retired name or id no session with a file goes by (precedence R12). None otherwise."""
    if row is not None:
        target = row.merged_into
    else:
        retired = _retired(directory, to.strip(), None)
        target = retired[1] if retired is not None else None
    if target is None:
        return None
    current = directory.aliases.get(target, target)
    return current, next((running for running in directory.running if running.session_id == current), None)


def _merged_reach(caller: Caller, directory: Directory, coordinator: Coordinator | None, current: str,
                  receiver: Row | None) -> dict:
    """No, naming the merge target `current` (`receiver`: its running row): the mod files the message in the
    target's queue (spec 2026-11-30 M7 R23)."""
    name = (receiver.name or receiver.short_id) if receiver is not None else directory.display.get(current, current[:8])
    return _reach_answer(False, f'merged into {name}', (name, current),
                         receiver.warmth if receiver is not None else Warmth(),
                         _hands_back(caller, directory, coordinator, receiver),
                         send_address(receiver, directory.sharing(receiver)) if receiver is not None else None)


def _reach_verdict(caller: Caller, directory: Directory, to: str,
                   state_of: Callable[[int, int | None], State]) -> dict:
    """Whether a model's message to `to` may go (spec 2026-10-17 D5), the first rule that applies answering: `to` is
    a merged source (`_merged_reach`: no, the target named), unless it is the caller's own tab or the caller is its
    target (then the rules below, a message to oneself: review M2); no coordinator in the project; `to` is no running
    session (an agent, a closed session, a name nobody has: the engine judges); a caller the records do not show
    (the coordinator could not be told from a peer, and its Go and grants would be filed, not sent); a message to
    oneself; the caller or the receiver is the coordinator; the receiver is
    warm; nothing would wake the receiver to take filed work (the coordinator's process has ended, or no day is open:
    only the coordinator's day schedules filed work); the receiver waits on the caller (this message may
    be the answer, or the answer's way). Otherwise the receiver is cold and the message is not to go: the mod's hook
    files it in the receiver's queue. `handBack`: the caller holds open work from the receiver, so the message answers
    it (the hook files it as a follow-up)."""
    row, missing = _reach_row(directory, to)
    coordinator = project_coordinator(caller.root)
    merged = None if row is not None and row.is_you else _merge_target_of(directory, row, to)
    if merged is not None:
        current, target_row = merged
        if target_row is None or not target_row.is_you:
            return _merged_reach(caller, directory, coordinator, current, target_row)
        row, missing = target_row, ''  # the caller's own retired name or merged tab: a message to oneself
    warm = row.warmth if row is not None else Warmth()
    hand_back = _hands_back(caller, directory, coordinator, row)
    # j312: addresses change at every restart; this is the one to send to now.
    send_to = None if row is None else send_address(row, directory.sharing(row))
    receiver = (row.name or row.short_id, row.session_id) if row is not None else None

    def verdict(allow: bool, why: str) -> dict:
        return _reach_answer(allow, why, receiver, warm, hand_back, send_to)

    if coordinator is None:
        return verdict(True, 'no coordinator')
    if row is None:
        return verdict(True, missing)
    if missing == BY_NAME:
        # A SendMessage to a name may mean an in-process agent of that name, which the engine prefers: it judges.
        return verdict(True, BY_NAME)
    if caller.own is None:
        return verdict(True, 'caller not found')
    if row.is_you:
        return verdict(True, 'yourself')
    holder = holder_record(coordinator, caller.records, state_of)
    if row.coordinator or (holder is not None and holder.pid == caller.own.pid):
        return verdict(True, 'coordinator')
    if not warm.cold:
        return verdict(True, 'warm')
    if holder is None:
        return verdict(True, 'coordinator not running')
    if coordinator.day is None or not coordinator.day.open:
        return verdict(True, 'no day open')
    if _waits_on(directory, row.session_id, {caller.session_id}):
        return verdict(True, 'waits on you')
    return verdict(False, 'cold')


def run_reach(root: Path, env: Mapping[str, str], now: datetime, to: str, as_json: bool = False,
              state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`reach`: may a model's message to `to` go now? Read-only, for the coordinator mod's session.send hook, which
    asks it before every send and files the message in the receiver's queue (`queue`) when the answer is no. Both
    answers exit 0; `--json` prints {allow, id, name, cold, idleMinutes, context, why, handBack, sendTo} (ASCII),
    else one line. `sendTo`: the address a SendMessage takes now (see send_address). The hook reads anything else, an
    error included, as yes."""
    caller = _session_caller(root, env, writes=False)
    verdict = _reach_verdict(caller, build_directory(root, env, now, state_of, caller=caller), to, state_of)
    if as_json:
        print(json.dumps(verdict))
        return 0
    detail = ''
    if verdict['id'] is not None:
        facts = [verdict['name']]
        if verdict['idleMinutes'] is not None:
            facts.append(f"idle {verdict['idleMinutes']} min")
        if verdict['context'] is not None:
            facts.append(f"{round(verdict['context'] / 1000)}k context")
        if verdict['sendTo'] is not None:
            facts.append(f"send to {verdict['sendTo']}")
        detail = f" ({', '.join(facts)})"
    print(f"{'allow' if verdict['allow'] else 'deny'}: {verdict['why']}{detail}")
    return 0
