"""`land --branch` for a worktree session's own branch, j<N>[-slug] or worktree-agent-<id> (j562): the name rules, the
refusal of merge commits, and the recorded OK a protected path needs, since here the author lands its own work; that
OK's check push-main shares (j554).
Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import sessions_process_chain
import sessions_store as store
from sessions_base import config_root, process_state, State
from sessions_coordination import Coordinator, project_coordinator
from sessions_seat import outside_seat, seat_name
from sessions_directory import find_caller
from sessions_files import _reading, load_session_files
from sessions_land_state import LandError, _text, run_git
from sessions_relayed import USER_PRESS
from sessions_store import sanitize

# Lower case and bounded: a name is a ref, a record file and a folder (j562 review I3).
NAME = re.compile(r'j[0-9]{1,9}(-[a-z0-9-]{1,32})?|worktree-agent-[a-z0-9]{1,32}')
OK_ID = re.compile(r'd([0-9]{1,9})')
OK_WORD = 'land-ok '  # `decided` writes a line starting so only for the coordinator's own process
OK_TEXT = OK_WORD + '{branch} {commit}'  # the whole line, so a refusal or a remark never reads as an OK
PUSH_OK_WORD = 'push-ok '  # push-main's OK (j554): `push-ok <full sha>`, the coordinator's own line too
PUSH_RIGHTS_WORD = 'push-rights '  # push-rights' log lines (j719 D4): only its writer gate or the coordinator
OK_WORDS = (OK_WORD, PUSH_OK_WORD, PUSH_RIGHTS_WORD)  # every line `decided` logs only for the coordinator's own process

MERGES = ('{branch}: {base}..{commit} holds merge commits, and a rebase would drop what was fixed in one: rebase '
          '{branch} onto {target} in its own tree and land again.')
NEEDS_OK = ('A branch you land yourself needs the recorded OK too: --protected-ok --ok d<N>, the decision the '
            'coordinator logged: sessions.py decided "{text}" --where <file>.')
NO_OK = '--ok {ok}: {why}. Nothing landed.'
WAITS_FOR_CLAUDE = ('an OK needs a Claude coordinator, and {name} coordinates now: the landing waits until the seat is '
                    'back with Claude')


def coordinator_here(coordinator: Coordinator) -> bool:
    """This process runs under the role holder's process, by the pid and start time the project's database holds:
    never by records, ids or folders the environment names (j562 re-review). Ancestry unreadable -> no. A coordinator
    restarted since it took the role registers again first."""
    pid, start = coordinator.pid, coordinator.proc_start
    return (pid is not None and start is not None and process_state(pid, start) is State.RUNNING
            and sessions_process_chain.chain_state(pid) is True)


def waits_for_claude(project: Path) -> str | None:
    """Why nobody can record an OK while a chat outside Claude coordinates; None when a Claude chat does, or nobody."""
    seated = outside_seat(project)
    return WAITS_FOR_CLAUDE.format(name=seat_name(project, seated.seat)) if seated is not None else None


def merges_refused(main: Path, branch: str, commit: str, base: str, target: str) -> None:
    found = run_git(main, 'rev-list', '--merges', '--max-count=1', f'{base}..{commit}')
    if found.returncode != 0 or _text(found.stdout):
        raise LandError(1, MERGES.format(branch=branch, base=base, commit=commit,
                                         target=target.removeprefix('refs/heads/')))


def checked_ok(main: Path, env: Mapping[str, str], ok: str | None, branch: str, commit: str, paths: list[str],
               rebased: tuple[str, str], now: datetime) -> tuple[str, list[str]]:
    """The id and the paths it covers, when the decided log holds it, the coordinator recorded it, the landing session is not the
    coordinator, and its text is exactly this branch and commit's OK. No id: the user's own yes in VS Code counts, whoever
    coordinates; without one they are asked there while a chat outside Claude does. `paths`: the guarded ones this landing
    changes; `rebased`: main's head and the rebased branch's."""
    import sessions_land_press as land_press  # call time: it imports this module
    wanted = OK_TEXT.format(branch=branch, commit=commit)
    if ok is None and (ok := land_press.allowed_id(main, branch, commit)) is None:
        if land_press.asks_user(main):
            caller = find_caller(config_root(env), env, need_records=False).session_id
            raise land_press.asked(main, caller, branch, commit, {*paths, *land_press.guarded_between(main, *rebased)}, now)
        raise LandError(1, NEEDS_OK.format(text=wanted))
    why = ok_refusal(main, env, ok, wanted, own_refused=True)
    if why is not None:
        raise LandError(1, NO_OK.format(ok=sanitize(ok), why=why))
    return land_press.covered(main, ok, branch, commit, paths, rebased)


def ok_refusal(main: Path, env: Mapping[str, str], ok: str, wanted: str, own_refused: bool) -> str | None:
    """Why the decided id `ok` is no OK for `wanted`, else None: it must be in the log, recorded by the coordinator
    (its earlier ids too), text exactly `wanted`. `own_refused`: the caller may not be the coordinator (land, where the
    author lands its own work); push-main passes False, the coordinator being the pusher. The user's press in VS Code
    needs no coordinator, and is an OK for a landing alone."""
    found = OK_ID.fullmatch(ok)
    with _reading(main) as conn:
        rows = [] if conn is None or found is None else store.decisions_since(conn, '')
    row = next((row for row in rows if found is not None and row['id'] == int(found.group(1))), None)
    if row is not None and row['session'] == USER_PRESS:
        from sessions_land_press import press_refusal  # call time: it imports this module
        return press_refusal(main, row, wanted)
    coordinator = project_coordinator(main)
    why = None
    if row is None:
        why = 'no such decision in the decided log'
    elif coordinator is None:
        why = waits_for_claude(main) or 'this project has no coordinator to record an OK'
    else:
        ids = {coordinator.holder}  # the holder's earlier ids too: a /clear changes the id, not the role
        for file in load_session_files(main).values():
            if coordinator.holder == file.session_id or coordinator.holder in file.former_ids:
                ids |= {file.session_id, *file.former_ids}
        if own_refused and (find_caller(config_root(env), env, need_records=False).session_id in ids
                            or coordinator_here(coordinator)):
            why = 'the coordinator cannot OK its own landing'
        elif row['session'] not in ids:
            why = 'it was not recorded by the coordinator'
        elif row['text'] != wanted:
            why = f'its text is not "{wanted}"'
    return why
