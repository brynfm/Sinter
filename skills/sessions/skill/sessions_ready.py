"""`ready [--json]` (j387 R5): is this project's setup in place? Coordinator registered and running, core roles
accounted for and the board page present where the surface has a board. Project-scoped, runs
without a session; reads only. Exit 0 ready, 1 not.

Values (5a/R15 read them): coordinator running|not running|missing|declined|unknown (records unreadable: liveness
cannot be told); page present|missing|n/a; each core role registered|declined|missing (also planned|optional
for specialists under staged-v1), then each declined stack role
the agreement names (sessions_decline.known_role) as declined. Each fix is a command, maybe prefixed `in <board>: `,
but a missing role's: a sentence (FIX_ROLE), for that role's own session, never the reader's (final review I1).
session_candidates: the brief's count of core roles still missing (R13).
Registered = any session record in the project's database holding the role, running or not (R5 asks registered; only
the coordinator must run). A long-closed `... tests` record keeps tests registered: accepted (review 3a M6).
A repository with no agreement inside a board (sessions_style.board_above): the answer is that board's, each fix
prefixed `in <board>: ` (setup there is refused, review 3a I1)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from collections.abc import Callable, Mapping
from pathlib import Path

import sessions_state_dir
from sessions_agreement import _coordinator_part, declined_items, staged_roles
from sessions_base import AGREEMENT, board_page, CORE_ROLES, core_role_of, FILES_DIR, process_state, State
from sessions_coordination import Coordinator, holder_running
from sessions_decline import known_role
from sessions_directory import find_caller
from sessions_files import load_session_files
from sessions_seat import project_seat, WAY_OUT
from sessions_seat_lines import CHAT_GONE, coordinator_view, seat_words

NOTE = '"<what it handles>"'
FIX_SETUP = 'sessions.py setup --user "<your name>"'
FIX_SECTION = 'sessions.py setup --coordinator'
FIX_COORDINATOR = f'sessions.py register --note {NOTE} --coordinator'
FIX_PAGE = 'sessions.py board --publish'
# A sentence, not a command (final review I1): the coordinator running it retagged itself; register refuses that now
FIX_ROLE = 'open the {role} session and register there with --role {role}, or run sessions.py decline {role}'


def declined_roles(text: str) -> set[str]:
    """The core roles the agreement's project part lists on its `Declined roles:` line (R11, `decline` writes it)."""
    return {role for role, _ in declined_items(text)} & set(CORE_ROLES)


def _page(project: Path, env: Mapping[str, str]) -> str:
    """present, missing, or n/a where the surface has no board: Claude Code on the web; a Bash sandbox where nothing
    can write the page (R5)."""
    if board_page(project).is_file():
        return 'present'
    if env.get('CLAUDE_CODE_REMOTE') == 'true':
        return 'n/a'
    state = project / FILES_DIR
    if env.get('SANDBOX_RUNTIME') == '1' and not sessions_state_dir._writable(state if state.exists() else project):
        return 'n/a'
    return 'missing'


FIX_RECORDS = 'sessions.py ready'  # a command (ledger R-m1); RECORDS_UNREAD says why in the text form
RECORDS_UNREAD = ' (the session records could not be read: run again in a moment)'
SESSION_CANDIDATES = 'Session candidates: {count}: ready'  # the coordinator's brief (R13)


def _core_states(project: Path, declined: set[str], coordinator_held: bool, staged: bool = False) -> dict[str, str]:
    """Existing registration and decline decisions take priority over the staged roster."""
    files = load_session_files(project).values()
    held = ({core_role_of(file.name, file.role) for file in files} - {'coordinator'}  # the role record decides it
            | ({'coordinator'} if coordinator_held else set()))
    plan = {'pm': 'optional', 'tests': 'planned', 'security': 'planned', 'backup': 'planned'} if staged else {}
    return {role: 'declined' if role in declined else 'registered' if role in held else plan.get(role, 'missing')
            for role in CORE_ROLES}


def session_candidates(project: Path) -> int:
    """R13: core roles still missing under the project's plan. Agreement and database only (no survey); 0 unreadable.
    `project/AGREEMENT` only, where `ready` follows sessions_style.board_above: a repository without an agreement
    counts 0 here; the board's own coordinator brief counts its candidates (review 4-m5)."""
    try:
        text = (project / AGREEMENT).read_text(encoding='utf-8')
    except OSError:
        return 0
    roles = _core_states(project, declined_roles(text), project_seat(project) is not None, staged_roles(text))
    return sum(state == 'missing' for state in roles.values())


def candidates_line(project: Path) -> str | None:
    """The brief's one line when any candidate exists, else None."""
    count = session_candidates(project)
    return SESSION_CANDIDATES.format(count=count) if count else None


@dataclass(frozen=True)
class _Found:
    """readiness's answer with what the text form needs beside the fixed keys."""
    project: Path
    board_parent: Path | None
    coordinator: str
    coordinator_words: str  # the same for a person: a holder outside Claude by its name
    coordinator_fix: str | None
    page: str
    page_fix: str | None
    roles: dict[str, str]
    role_fixes: dict[str, str]
    fixes: list[str]


def _assess(root: Path, env: Mapping[str, str], state_of: Callable[[int, int | None], State]) -> _Found:
    caller = find_caller(root, env, need_records=False)
    project, board_parent = caller.root, None
    if not (project / AGREEMENT).is_file():
        from sessions_style import board_above  # here, not at the top: sessions_style imports sessions_setup
        board_parent = board_above(project)
        project = board_parent or project
    try:
        text: str | None = (project / AGREEMENT).read_text(encoding='utf-8')
    except OSError:
        text = None

    def where(fix: str) -> str:
        return fix if board_parent is None else f'in {board_parent.as_posix()}: {fix}'

    declined = declined_roles(text) if text is not None else set()
    seated = project_seat(project)
    coordinator_fix: str | None = None
    words = ''
    if 'coordinator' in declined:
        coordinator = 'declined'
        if text is not None and staged_roles(text):
            coordinator_fix = where('Staged projects require a running Coordinator. Review the decline with the user.')
    elif seated is None:
        coordinator = 'missing'
        coordinator_fix = where(FIX_SETUP if text is None else FIX_SECTION if not _coordinator_part(text)
                                else FIX_COORDINATOR)
    elif not isinstance(seated.record, Coordinator):  # before the records: none of them tells of it
        view = coordinator_view(root, project, seated, None, ())
        if view['running']:
            coordinator, words = 'running', seat_words(root, project, seated, ())
        else:
            coordinator, coordinator_fix = 'not running', where(WAY_OUT)
            words = f"{coordinator}, {view['name']}, {CHAT_GONE}"
    elif not caller.records_read:
        coordinator, coordinator_fix = 'unknown', FIX_RECORDS  # review 3a M3: never claim not running unread
    elif holder_running(seated.record, caller.records, state_of):
        coordinator = 'running'
    else:
        coordinator, coordinator_fix = 'not running', where(FIX_COORDINATOR)
    page = _page(project, env)
    roles = _core_states(project, declined, seated is not None, staged_roles(text)) if text is not None else {
        role: 'missing' for role in CORE_ROLES}
    # declined stack roles, after the core ones (R11: ready shows them); a word naming no role (`none`) left out (R-m2)
    stack = [] if text is None else [role for role, _ in declined_items(text)
                                     if role not in roles and known_role(text, role)]
    roles.update({role: 'declined' for role in stack})
    role_fixes = {role: where(FIX_ROLE.format(role=role)) for role, state in roles.items()
                  if state == 'missing' and role != 'coordinator'}  # the coordinator's fix is coordinator_fix
    page_fix = where(FIX_PAGE) if page == 'missing' else None
    fixes = [fix for fix in (coordinator_fix, page_fix) if fix] + list(role_fixes.values())
    return _Found(project, board_parent, coordinator, words or coordinator, coordinator_fix, page, page_fix, roles,
                  role_fixes, fixes)


def _keys(found: _Found) -> dict:
    return {'coordinator': found.coordinator, 'page': found.page, 'roles': found.roles, 'fixes': found.fixes}


def readiness(root: Path, env: Mapping[str, str],
              state_of: Callable[[int, int | None], State] = process_state) -> dict:
    """The `ready --json` answer: coordinator, page, roles, fixes (fixed keys; the extension reads them, R15)."""
    return _keys(_assess(root, env, state_of))


def run_ready(root: Path, env: Mapping[str, str], as_json: bool,
              state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`ready`: one line per item, its fix after a failed one; --json the readiness dict."""
    found = _assess(root, env, state_of)
    if as_json:
        print(json.dumps(_keys(found)))
        return 0 if not found.fixes else 1
    lines: list[tuple[bool, str, str | None]] = []
    if found.board_parent is not None:
        lines.append((True, f'board: {found.board_parent.as_posix()}, the board this repository is inside; '
                            'run the fixes there', None))
    page_where = f' ({board_page(found.project).as_posix()})' if found.page != 'n/a' else ''
    unread = RECORDS_UNREAD if found.coordinator == 'unknown' else ''
    lines += [(found.coordinator_fix is None, f'coordinator: {found.coordinator_words}{unread}',
               found.coordinator_fix),
              (found.page != 'missing', f'page: {found.page}{page_where}', found.page_fix)]
    for role, state in found.roles.items():
        lines.append((state != 'missing', f'role {role}: {state}', found.role_fixes.get(role)))
    for ok, line, fix in lines:
        print(('ok    ' if ok else 'FAIL  ') + line + (f'; fix: {fix}' if fix else ''))
    count = len(found.fixes)
    setup = 'staged' if any(s in ('planned', 'optional') for s in found.roles.values()) else 'full'
    print(f'Ready: the {setup} setup is in place.' if not count else
          f"Not ready: {count} item{'s' if count != 1 else ''} to fix.")
    return 0 if not count else 1
