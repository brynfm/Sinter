"""Pi caller (j353 spec D2): who runs a command, after the worker mark. An `agy` above -> none here (the Antigravity
gate's caller); else a Pi env key -> the Pi context: Claude Code markers too, or no session id -> refused but bare
`external` and `busy`; else a Pi caller, `pi session <verb>` and bare `external` only. No Pi key and no Pi process
above -> none (ANTIGRAVITY_ keys, then Claude Code, as before). Env id = routing, never authentication: a model that
drops Pi's keys meets the Pi process above it (refused); one whose chain is cut (its parent gone) passes as whatever
else its env says (spec D2 residuals, Q4). Also the project a Pi caller belongs to (D2 [I6]): its session
file's header `cwd`, mapped to the main tree. Re-exported by sessions_directory beside `antigravity_decision`.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import argparse
import dataclasses
import hmac
import json
import os
import subprocess
import sys
from collections.abc import Callable, Collection, Mapping
from datetime import datetime
from pathlib import Path
from typing import Literal

import outside_hook_core as core
import sessions_outside_rows as outside_rows
from sessions_base import AGREEMENT, NO_WINDOW, NOT_SET_UP, Refusal, _stamp
from sessions_coordination import project_coordinator
from sessions_files import project_root

PI_AGENT_ENV = 'PI_CODING_AGENT'  # Pi sets it in the shells it starts; any value marks
PI_SESSION_ENV = 'PI_SESSION_ID'  # absent or blank: a `!` command, or Pi's exposeSessionEnvironment off
PI_SESSION_FILE_ENV = 'PI_SESSION_FILE'  # the session's JSONL; absent: an ephemeral session (--no-session)
PI_MARK_ENV = core.PI_MARK_ENV  # the sinter-session extension's mark in Pi's env
AI_AGENT_ENV = 'AI_AGENT'  # Pi sets `pi` in its shells; another value is another agent's
PI_ENV_MARKERS = (PI_AGENT_ENV, PI_SESSION_ENV)  # either one opens the Pi context: a shell keeping one is still Pi's
CLAUDE_ENV_MARKERS = ('CLAUDE_CODE_SESSION_ID', 'CLAUDE_PID')  # Claude Code's; present-but-empty counts
PI_HEADER_MAX = 65536  # bytes of the session file's first line read
PI_GIT_SECONDS = 10  # a git read here (toplevel, worktree list); past it -> refused

PI_ONLY = ('This runs in a Pi session: from here sessions.py runs only `pi session <verb>` (`pi session -h` lists '
           'them), `msg` and `external` (the list). `pi run`, `pi verdict`, `pi land`, `pi models`, `pi install-session` '
           'and every other verb belong to a Claude Code session or the user.')
PI_BOTH_MARKERS = ('This shell carries both Pi and Claude Code markers: start the editor or Pi from a plain terminal. '
                   'From here sessions.py runs only `external` (the list) and `busy`.')
PI_NO_SESSION_ID = ('This Pi shell carries no session id (a `!` command, or Pi set not to expose its session '
                    'environment): ask the model to run it. From here sessions.py runs only `external` (the list) '
                    'and `busy`.')
PI_EPHEMERAL = ('This Pi session keeps no session file (started with --no-session): its project cannot be told. '
                'Start Pi with a session in the project to work on its board.')
PI_FIRST_MESSAGE = ('This Pi session has no session file yet: send Pi one message first, then /sinter-join <role>.')
PI_NO_HEADER = ("The Pi session file {file} has no readable header line with the folder Pi started in (an absolute "
                "`cwd`): its project cannot be told.")
PI_OTHER_PROJECT = ('This Pi session belongs to {project} (where Pi started): run sessions.py there or in its '
                    'worktree, not in {here}.')
PI_NO_COORDINATOR = 'This project has no coordinator: a Pi session works on the board through one.'
PI_GIT_FAILED = 'Cannot tell the main tree of {folder}: git did not answer ({error}).'
PI_NO_EXTENSION = ("This Pi was started without Sinter's extension (or before it was installed): quit and start Pi "
                   'again without -ne, then run this again.')

PiKind = Literal['none', 'refused', 'caller']


@dataclasses.dataclass(frozen=True)
class PiContext:
    kind: PiKind
    reason: str  # the refusal for a verb outside the kind's set; '' for none
    session_id: str | None  # PI_SESSION_ID, stripped: a caller's only


NOT_PI = PiContext('none', '', None)


def _pi_key_in(env: Mapping[str, str], name: str) -> bool:
    """`name` among env's keys; Windows env keys match in any case (sessions_pi_identity._run_in)."""
    if sys.platform == 'win32':
        return any(key.upper() == name for key in env)
    return name in env


def pi_env_marked(env: Mapping[str, str]) -> bool:
    """Pi's env marks (spec D4): a PI_ENV_MARKERS key or the extension's PI_MARK_ENV, present-but-empty too; AI_AGENT
    only when `pi`. Never PI_CODING_AGENT_DIR: a variable Pi reads, the user may set it anywhere."""
    keys = any(_pi_key_in(env, name) for name in (*PI_ENV_MARKERS, PI_MARK_ENV))
    return keys or _pi_value(env, AI_AGENT_ENV).strip().lower() == 'pi'


def _pi_value(env: Mapping[str, str], name: str) -> str:
    if sys.platform == 'win32':
        return next((value for key, value in env.items() if key.upper() == name), '')
    return env.get(name, '')


def pi_context(env: Mapping[str, str], markers: Callable[[], Collection[str]]) -> PiContext:
    """The D2 order after the worker mark: agy above, Pi, ANTIGRAVITY_, Claude Code. `markers` = the ancestor walk
    ('agy', 'claude', 'pi' found above), every time: a shell that dropped every Pi key and the mark (`env -i`,
    `subprocess.run(env={})`) is still Pi's by the Pi process above it, refused PI_NO_EXTENSION (no session id: no
    row to record on)."""
    pi_keys = any(_pi_key_in(env, name) for name in PI_ENV_MARKERS)
    found = markers()
    if not pi_keys and 'pi' not in found:
        return NOT_PI
    if 'agy' in found:
        return NOT_PI
    if 'claude' in found or any(_pi_key_in(env, name) for name in CLAUDE_ENV_MARKERS):
        return PiContext('refused', PI_BOTH_MARKERS, None)  # covers Claude Code started from a Pi shell too
    if not pi_keys and not pi_mark(env):
        return PiContext('refused', PI_NO_EXTENSION, None)
    session = _pi_value(env, PI_SESSION_ENV).strip()
    if not session:
        return PiContext('refused', PI_NO_SESSION_ID, None)
    return PiContext('caller', PI_ONLY, session)


def pi_allowed(args: argparse.Namespace, context: PiContext) -> bool:
    """The forms the context may run: a caller `pi session <verb>`, `msg` (its verbs resolve the Pi member: S2.2) and
    bare `external`; refused bare `external` and `busy`; none everything (the other gates decide)."""
    command = getattr(args, 'command', None)
    bare_list = command == 'external' and getattr(args, 'action', None) is None
    if context.kind == 'caller':
        return bare_list or command == 'msg' or (command == 'pi' and getattr(args, 'pi_verb', None) == 'session')
    if context.kind == 'refused':
        return bare_list or command == 'busy'
    return True


def pi_mark(env: Mapping[str, str]) -> str:
    """The extension's mark in this Pi shell's env; '' when absent."""
    return _pi_value(env, PI_MARK_ENV)


def require_extension(mark: str, folder: Path, row: str, now: datetime, joining: bool = False,
                      database_bound: bool = False) -> None:
    """Spec D5: a bound row's caller (any caller when `joining`) carries the extension's mark, its sha256 the state's
    extensionMark (recorded by the extension's hook events). Else noExtensionAt recorded (best effort), then
    PI_NO_EXTENSION. Bound = the database names the caller (`database_bound`: a state file deleted, damaged or read
    from a moved {pi_state} never opens it), or the state file's `bound` whatever project it names, or a state file
    there but unreadable (mark_state). No digest to read -> no mark matches. Bare `external` reads no database (it
    runs before any project is told): a missing state file leaves it unbound, so an unbound caller's list stays as
    before (anyone may list from any terminal)."""
    bound, digest = outside_rows.mark_state(folder, row)
    if not (bound or database_bound or joining):
        return
    if mark and digest is not None and hmac.compare_digest(
            core.mark_digest(mark).encode('ascii'), digest.encode('utf-8', 'surrogatepass')):
        return
    outside_rows.record_no_extension(folder, row, _stamp(now))
    raise Refusal(PI_NO_EXTENSION)


def require_extension_listing(env: Mapping[str, str], session_id: str, now: datetime) -> None:
    """require_extension for a Pi caller's bare `external`: its row by the env's session id."""
    require_extension(pi_mark(env), core.pi_state_dir(env), core.row_id(session_id, core.PI_PREFIX), now)


def pi_project(env: Mapping[str, str], cwd: Path) -> Path:
    """A Pi caller's project: where Pi started (the session file's header `cwd`) mapped to the main tree, then its
    project root. The command's `cwd` maps the same way and must land in the same project; set up, coordinated.
    No session file -> refused (ephemeral)."""
    project = started_project(env)
    here = _pi_main_project(cwd)
    if os.path.normcase(project) != os.path.normcase(here):
        raise Refusal(PI_OTHER_PROJECT.format(project=project.as_posix(), here=here.as_posix()))
    if not (project / AGREEMENT).is_file():
        raise Refusal(NOT_SET_UP)
    if project_coordinator(project) is None:
        raise Refusal(PI_NO_COORDINATOR)
    return project


def started_project(env: Mapping[str, str]) -> Path:
    """Where the Pi caller's session started (its session file's header `cwd`), mapped to the main tree's project
    root; the refusals of _pi_started_in. pi_project and the msg speaker compare it with their own project."""
    return _pi_main_project(_pi_started_in(_pi_value(env, PI_SESSION_FILE_ENV).strip()))


def session_value(env: Mapping[str, str]) -> str:
    """PI_SESSION_ID, stripped; '' when absent (any case on Windows)."""
    return _pi_value(env, PI_SESSION_ENV).strip()


def _pi_started_in(session_file: str) -> Path:
    """The header line's `cwd`: absolute, else refused. Path empty: ephemeral; set but not yet on disk (Pi writes the
    file at its first message): PI_FIRST_MESSAGE, before anything is written."""
    if not session_file:
        raise Refusal(PI_EPHEMERAL)
    if not os.path.exists(session_file):
        raise Refusal(PI_FIRST_MESSAGE)
    try:
        with open(session_file, 'rb') as handle:
            first = handle.readline(PI_HEADER_MAX)
    except OSError:
        raise Refusal(PI_EPHEMERAL) from None
    try:
        header = json.loads(first.decode('utf-8-sig'))
    except ValueError:  # UnicodeDecodeError and JSONDecodeError both
        header = None
    started = header.get('cwd') if isinstance(header, dict) else None
    if not isinstance(started, str) or not started.strip() or not Path(started).is_absolute():
        raise Refusal(PI_NO_HEADER.format(file=Path(session_file).as_posix()))
    return Path(started)


def _pi_main_project(folder: Path) -> Path:
    return Path(os.path.realpath(project_root(project_main_tree(folder))))


def project_main_tree(folder: Path) -> Path:
    """`folder`'s place in its repository's main tree (plan R3: sessions_land_state.main_tree refuses a linked
    worktree; this maps one): the first block of `git worktree list --porcelain` joined with `folder`'s path below
    its own tree's top. Not a folder, not in a repository, or a bare main -> `folder` itself (absolute). git
    unreachable, or its `worktree list` failing -> refused."""
    from sessions_worktrees import _blocks, _unquote  # function level: sessions_worktrees sits above this part
    place = Path(os.path.abspath(folder))
    if not place.is_dir():
        return place
    top = _pi_git(place, 'rev-parse', '--show-toplevel')
    if top.returncode != 0 or not top.stdout.strip():
        return place
    listed = _pi_git(place, 'worktree', 'list', '--porcelain')
    if listed.returncode != 0:  # T4b-M10: unanswered, never read as "not a linked tree"
        raise Refusal(PI_GIT_FAILED.format(folder=place.as_posix(), error=listed.stderr.strip()))
    blocks = _blocks(listed.stdout)
    if not blocks or 'worktree' not in blocks[0] or 'bare' in blocks[0]:
        return place
    try:
        below = os.path.relpath(os.path.realpath(place), os.path.realpath(top.stdout.strip()))
    except ValueError:  # another drive
        return place
    if below == os.pardir or below.startswith(os.pardir + os.sep):
        return place
    return Path(os.path.realpath(Path(_unquote(blocks[0]['worktree'])) / below))


def _pi_git(folder: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """A git read in `folder`; stdin closed (Git for Windows asks y/n only when it can read an answer)."""
    try:
        return subprocess.run(['git', *args], cwd=folder, capture_output=True, text=True, encoding='utf-8',
                              errors='replace', stdin=subprocess.DEVNULL, timeout=PI_GIT_SECONDS,
                              creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Refusal(PI_GIT_FAILED.format(folder=folder.as_posix(), error=error)) from None
