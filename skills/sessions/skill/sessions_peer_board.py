"""The short board: what `tick` answers a chat that is not the coordinator while a Claude coordinator runs. Only what
that chat's mod reads (mods/coordinator/hooks: register.ts readTheBoard, steps.ts finishedCheck, seatmove.ts seatCheck),
each field as board_data has it, so a mod of any age reads both. Loads no board module. Part of sessions.py."""
from __future__ import annotations

import sessions_store as store
from sessions_base import CLOSE_IDLE_MINUTES, Refusal, _stamp
from sessions_directory import Caller
from sessions_files import _continued, load_session_files, project_gates, _reading
from sessions_jobs import _reached_finish
from sessions_mode import read_mode

NO_DAY = '9999'  # past every stamp: with no closed job kept, board_jobs answers the open ones alone


def peer_board(caller: Caller) -> dict:
    """`caller`: a chat with a session record of its own, known not to hold the seat."""
    own = caller.own
    if own is None:
        raise Refusal('No session record: no short board.')  # the tick then answers the full one
    files = load_session_files(caller.root)
    file = files.get(own.session_id) or _continued(files, own)
    status = file.status if file is not None else None
    former = {file.session_id, *file.former_ids} if file is not None else set()  # its ids before a /clear, less one
    ids = {own.session_id, *(former - {record.session_id for record in caller.records})}  # resumed in another window
    with _reading(caller.root) as conn:
        rows, histories = store.board_jobs(conn, NO_DAY, 0) if conn is not None else ([], {})
    jobs = []
    for row in rows:
        reached = _reached_finish(histories.get(row['id'], []), row['stage'])
        jobs.append({'id': row['id'], 'owner': {'id': own.session_id if row['owner_id'] in ids else row['owner_id']},
                     'current': bool(row['current']), 'closedAt': None,
                     'finishedAt': _stamp(reached) if reached is not None else None})
    return {'project': str(caller.root), 'projectName': caller.root.name or str(caller.root),
            'caller': {'id': caller.session_id or None, 'isCoordinator': False},
            'projectMode': {'mode': read_mode(caller.root)}, 'gates': project_gates(caller.root),
            'closeIdleMinutes': CLOSE_IDLE_MINUTES, 'jobs': jobs,
            'sessions': [{'id': own.session_id, 'status': None if status is None else {'doing': status.doing}}]}
