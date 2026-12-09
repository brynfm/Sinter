"""`ready [--json]` (j387 R5): is this project's full setup in place? Coordinator registered and running, each core
role registered (R12) or declined (R11), the board page present where the surface has a board. Project-scoped, runs
without a session; reads only. Exit 0 ready, 1 not."""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from pathlib import Path

import sessions_state_dir
from sessions_agreement import _coordinator_part, _project_part
from sessions_base import AGREEMENT, CORE_ROLES, core_role_of, FILES_DIR, process_state, State
from sessions_coordination import holder_running, load_coordinator
from sessions_directory import find_caller
from sessions_files import load_session_files

DECLINED_LINE = re.compile(r'^(?:- )?Declined roles:(?P<items>.*)$', re.MULTILINE)  # R11, written by `decline`
DECLINED_ITEM = re.compile(r'(\w+)\s*(?:\([^)]*\))?')
NOTE = '"<what it handles>"'
FIX_SETUP = 'sessions.py setup --user "<your name>"'
FIX_SECTION = 'sessions.py setup --coordinator'
FIX_COORDINATOR = f'sessions.py register --note {NOTE} --coordinator'
FIX_PAGE = 'sessions.py board --publish'
FIX_ROLE = 'sessions.py register --note ' + NOTE + ' --role {role}'


def board_page(project: Path) -> Path:
    """R6: the board page; `project` is the board root (workspace style: the folder's)."""
    return project / FILES_DIR / 'dashboard' / 'index.html'


def declined_roles(text: str) -> set[str]:
    """The core roles the agreement's project part lists on its `Declined roles:` line."""
    found = DECLINED_LINE.search(_project_part(text))
    if found is None:
        return set()
    return {name.lower() for name in DECLINED_ITEM.findall(found.group('items'))} & set(CORE_ROLES)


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


def readiness(root: Path, env: Mapping[str, str],
              state_of: Callable[[int, int | None], State] = process_state) -> dict:
    """The `ready --json` answer: coordinator, page, roles, fixes (fixed keys; the extension reads them, R15)."""
    caller = find_caller(root, env, need_records=False)
    project = caller.root
    try:
        text = (project / AGREEMENT).read_text(encoding='utf-8')
    except OSError:
        text = None
    declined = declined_roles(text) if text is not None else set()
    holder = load_coordinator(project) if text is not None and _coordinator_part(text) else None
    fixes: list[str] = []
    if 'coordinator' in declined:
        coordinator = 'declined'
    elif holder is None:
        coordinator = 'missing'
        fixes.append(FIX_SETUP if text is None else FIX_SECTION if not _coordinator_part(text) else FIX_COORDINATOR)
    elif holder_running(holder, caller.records, state_of):
        coordinator = 'running'
    else:
        coordinator = 'not running'
        fixes.append(FIX_COORDINATOR)
    page = _page(project, env)
    if page == 'missing':
        fixes.append(FIX_PAGE)
    files = load_session_files(project).values() if text is not None else ()
    held = ({core_role_of(file.name, file.role) for file in files} - {'coordinator'}  # the role record decides it
            | ({'coordinator'} if holder else set()))
    roles = {}
    for role in CORE_ROLES:
        roles[role] = 'declined' if role in declined else 'registered' if role in held else 'missing'
        if roles[role] == 'missing' and role != 'coordinator':  # the coordinator's fix is above
            fixes.append(FIX_ROLE.format(role=role))
    return {'coordinator': coordinator, 'page': page, 'roles': roles, 'fixes': fixes}


def run_ready(root: Path, env: Mapping[str, str], as_json: bool,
              state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`ready`: one line per item, its fix after a failed one; --json the readiness dict."""
    found = readiness(root, env, state_of)
    if as_json:
        print(json.dumps(found))
        return 0 if not found['fixes'] else 1
    coordinator_fix = next((fix for fix in found['fixes'] if fix.startswith(('sessions.py setup', FIX_COORDINATOR))),
                           None)
    project = find_caller(root, env, need_records=False).root
    lines = [(found['coordinator'] in ('running', 'declined'), f"coordinator: {found['coordinator']}", coordinator_fix),
             (found['page'] != 'missing', f"page: {found['page']} ({board_page(project).as_posix()})",
              FIX_PAGE if found['page'] == 'missing' else None)]
    for role, state in found['roles'].items():
        fix = FIX_ROLE.format(role=role) if state == 'missing' and role != 'coordinator' else None
        lines.append((state != 'missing', f'role {role}: {state}', fix))
    for ok, line, fix in lines:
        print(('ok    ' if ok else 'FAIL  ') + line + (f'; fix: {fix}' if fix else ''))
    count = len(found['fixes'])
    print('Ready: the full setup is in place.' if not count else
          f"Not ready: {count} item{'s' if count != 1 else ''} to fix.")
    return 0 if not count else 1
