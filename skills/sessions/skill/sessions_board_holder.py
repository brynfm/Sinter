"""The board a coordinator outside Claude reads: a page of its own, made of the parts named here, so that a line added to
the other page never reaches another company's tool by itself. No other project's name, no command it is refused, and no
one-time note taken. Part of sessions.py, one module per area."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import sessions_halt
from sessions_base import _cut, NOT_RUNNING_DAYS, NOT_SET_UP, Refusal
from sessions_board import _board_job_rows, _board_jobs_lines, _machine, _outside_waiting
from sessions_board_activity import finished_unseen, _stuck_job_view, _stuck_work
from sessions_board_outside import pi_block, pi_roles
from sessions_board_rows import board_rows, idle_place_lines, session_rows
from sessions_board_text import _day_line, _outside_lines, _stuck_lines
from sessions_claude_md import mode_label
from sessions_coordination import CoordinatorRecord, plan_line
from sessions_coordinator_gate import CoordinatorCaller
from sessions_coordinator_out import is_shown_whole, others_words
from sessions_day import machine_counts, outside_places
from sessions_directory import build_directory, Directory
from sessions_external import clear_from_terminal
from sessions_files import load_session_files, _reading, once_saved, SessionFile
from sessions_go import GPU_STUCK
from sessions_listing import _columns
from sessions_mode import ATTENDED
from sessions_outside_rows import ag_cells
from sessions_seat import Seated
from sessions_seat_lines import seat_words
from sessions_seat_move_lines import board_lines
from sessions_seen import read_seen
from sessions_workload import session_work

YOU_PACE = ('You are the coordinator: you pace this project (day, plan, advance, grant, grants, queue, park, external show | '
            "clear | drop). An approval, an answer in the user's name or the user's word you pass on does not count: the other "
            'chats ask the user. Hand the seat over only when the user says so in this chat: role release coordinator --to '
            'claude | codex | <chat>; you keep it until that chat has taken it.')
WAITS_FOR_GPU = 'waits for the GPU'
OUTSIDE_HEADING = '{tool} ({count}, outside Claude Code: grant, queue):'
OLD_CLOSED = '{count} closed, no chat record here, quiet over {days} days.'
STUCK_COUNT = 'Stuck work: {count}{overdue} (board)'
MIDDLE_LOST = 'The middle of this page may be missing where you read it{way}.'
SHORTER = ': board --brief is shorter'


def run_holder_board(root: Path, env: Mapping[str, str], now: datetime, pacer: CoordinatorCaller, brief: bool) -> int:
    """`board [--brief]` by the chat outside Claude that holds the seat: reads alone, but for this project's own record of
    how many chats work, as grant writes it."""
    if not pacer.caller.set_up:
        raise Refusal(NOT_SET_UP)
    print(others_words(holder_page(root, env, now, pacer, brief)))
    from sessions_beat_ring import note_read  # call time: it sits above this part
    once_saved(lambda: note_read(pacer.caller.root, now, pacer))
    return 0


def holder_page(root: Path, env: Mapping[str, str], now: datetime, pacer: CoordinatorCaller, brief: bool) -> str:
    """The page. `brief`: stuck work as a count, no jobs."""
    caller, project, state_of = pacer.caller, pacer.caller.root, pacer.state_of
    coordinator = pacer.record
    assert pacer.seat is not None  # a chat outside Claude; read again, the seat could be another's by now
    found = build_directory(root, env, now, state_of, caller=caller)
    directory = dataclasses.replace(found, files=_without_gpu_holder(found.files))
    files = _without_gpu_holder(load_session_files(project))
    seated = Seated(pacer.seat, coordinator)
    head = [f'{project.name or project}: coordinator {seat_words(root, project, seated, caller.records, state_of)}. '
            f'{now.astimezone().strftime("%Y-%m-%d %H:%M")}.']
    mode = mode_label(project)
    if mode != ATTENDED:
        day = coordinator.day
        head.append(f'mode: {mode} · day: {"auto" if day is not None and day.open and day.auto else "normal"}')
    head += [YOU_PACE, _day_line(coordinator, directory, None, files, now, project, env)]
    _machine(env, project, *machine_counts(coordinator, directory, None, now), now)  # written, its line not shown
    halt = sessions_halt.current(project)
    head += [sessions_halt.held_line(halt)] if halt is not None else []
    head += board_lines(project, now)
    plan = plan_line(coordinator.data)
    lines = [plan] if plan else []
    waiting = _outside_lines(*_outside_waiting(root, project, directory))
    whole = [] if not waiting or pacer.may('external clear') else [clear_from_terminal()]
    lines += ['', *whole, *waiting]
    rows, works = board_rows(directory, None), session_work(project, directory, coordinator, now, files)
    seen = read_seen(project)
    unseen = [row for row in rows if finished_unseen(row, directory.files.get(row.session_id), seen, now)]
    lines += session_rows(root, project, directory, files, coordinator, None, works, now, rows, unseen, with_steps=False)
    places = outside_places(coordinator, directory, now)
    if directory.antigravity:
        lines.append(OUTSIDE_HEADING.format(tool='Antigravity', count=len(directory.antigravity)))
        lines += _columns([ag_cells(row, places.get(row.session_id)) for row in directory.antigravity])
    if directory.pi_sessions:
        with _reading(project) as conn:
            role_of = pi_roles(conn)
        lines.append(OUTSIDE_HEADING.format(tool='Pi chats', count=len(directory.pi_sessions)))
        lines += pi_block(directory.pi_sessions, places, role_of)[1:]  # its own heading names a command closed here
    old = sum(1 for entry in directory.old if entry.transcript_gone and (entry.name or entry.note))
    lines += [OLD_CLOSED.format(count=old, days=NOT_RUNNING_DAYS)] if old else []
    lines += idle_place_lines(coordinator, directory, None, caller, now, env, files, works)
    lines += _work_lines(root, project, directory, files, coordinator, now, brief)
    page = [*head, *(line if line in whole else _cut(line) for line in lines)]
    if not is_shown_whole('\n'.join(page)):
        page.insert(1, MIDDLE_LOST.format(way='' if brief else SHORTER))
    return '\n'.join(page)


def _work_lines(root: Path, project: Path, directory: Directory, files: Mapping[str, SessionFile],
                coordinator: CoordinatorRecord, now: datetime, brief: bool) -> list[str]:
    """The stuck work and the jobs."""
    job_rows, _ = _board_job_rows(project, now, directory)
    stuck = _stuck_work(coordinator, directory, files, {row['id']: _stuck_job_view(row) for row in job_rows}, now)
    if not brief:
        return _stuck_lines(stuck, with_steps=False) + _board_jobs_lines(root, project, directory, files, now, job_rows,
                                                                         'the user')
    overdue = sum(item.overdue for item in stuck)
    return [STUCK_COUNT.format(count=len(stuck), overdue=f', {overdue} overdue' if overdue else '')] if stuck else []


def _without_gpu_holder(files: Mapping[str, SessionFile]) -> dict[str, SessionFile]:
    """The files, a stuck line that names who holds the GPU made to say only that: the holder may be another project's,
    whose folder name this project's list of private names does not know."""
    return {session_id: dataclasses.replace(file, status=dataclasses.replace(file.status, stuck=WAITS_FOR_GPU))
            if file.status is not None and file.status.stuck.startswith(GPU_STUCK) else file
            for session_id, file in files.items()}
