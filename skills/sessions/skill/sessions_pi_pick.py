"""`pi session roles` (j614 S2b T8): what `/sinter-join` typed with no role offers this Pi chat, as one JSON line
{retake, free, held}. retake: the role this row holds now, else the one the window held before /new, fork or resume
(`--previous`: Pi's previousSessionFile; that row's state marks this row its successor, takeover.succeeded_by, and it
holds the seat); else null. free: the project's roles a join would take (vacant, or its holder gone: pi_seat.read,
takeover.takeable), role powers left out; held: the rest. Read only. Part of sessions.py, one module per area."""
from __future__ import annotations

import functools
import json
from collections.abc import Mapping
from pathlib import Path

import outside_hook_core as core
import sessions_outside as outside
import sessions_outside_takeover as takeover
import sessions_pi_seat as pi_seat
import sessions_store as store
from role_fence import ROLE_POWERS
from sessions_files import _reading
from sessions_pi_caller import PI_HEADER_MAX


def run_roles(caller: outside.OutsideCaller, env: Mapping[str, str], previous: str | None) -> int:
    """Prints the line; exit 0. No database: nothing free, nothing held."""
    import sessions_pi_session as trees  # call time: it sits above this part
    folder, row = outside._state_of(caller), caller.row_id
    old = _row_of(previous)
    marked = old is not None and old != row and takeover.succeeded_by(folder, old, row, caller.project)
    records = functools.cache(lambda: pi_seat._records(env))  # Claude's records read once, for every role
    retake = caller.name[len(core.PI_HARNESS):] if caller.name and caller.name.startswith(core.PI_HARNESS) else None
    free: list[str] = []
    held: list[str] = []
    with _reading(caller.project) as conn:
        if conn is not None:
            payloads = store.read_sessions(conn)
            for name in trees.known_roles(conn, store.externals(conn)):
                role = name[len(core.PI_HARNESS):]
                if role in ROLE_POWERS or not core.ROLE_PATTERN.fullmatch(role):
                    continue
                seen = pi_seat.read(conn, role, row, env, records=records)
                if retake is None and marked and seen.seat is not None and seen.seat.holder == old:
                    retake = role
                (free if _takeable(role, name, seen, payloads, folder, caller) else held).append(role)
    print(json.dumps({'retake': retake, 'free': free, 'held': held}))
    return 0


def _takeable(role: str, name: str, seen: pi_seat.Seen, payloads: list[dict], folder: Path,
              caller: outside.OutsideCaller) -> bool:
    """sessions_pi_session._join_checks's verdict without raising: no seat refusal, and no other Pi row holding it
    unless this row may take it over."""
    if pi_seat.refusal(role, caller.row_id, seen, '') is not None:
        return False
    holder_id = seen.seat.holder if seen.seat is not None else None
    holder = next((payload for payload in payloads if payload['sessionId'] != caller.row_id
                   and (payload['sessionId'] == holder_id or payload.get('name') == name)), None)
    return holder is None or takeover.takeable(folder, holder['sessionId'], caller.row_id, caller.project)


def _row_of(session_file: str | None) -> str | None:
    """The Pi row of a session file: its header line's `id` (the file was written: the old session had messages)."""
    if not session_file:
        return None
    try:
        with open(session_file, 'rb') as stream:
            header = json.loads(stream.readline(PI_HEADER_MAX).decode('utf-8-sig'))
    except (OSError, ValueError):
        return None
    found = header.get('id') if isinstance(header, dict) else None
    return outside.row_id(found, outside.PI) if isinstance(found, str) and outside.valid_conversation(found) else None
