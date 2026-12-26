"""Antigravity's board hook, pull-only (spec D5). PreInvocation (every model call): heartbeat (busy), then for a chat
joined to the project's board each line once per key: the briefing per name, "N new for you" (unread messages, open
unstarted jobs), "work cleared" (a grant's next job). Stop: heartbeat, busy false when fullyIdle, prints nothing.
PreToolUse (D7): a bound chat's file-write tool aimed at a protected name inside the project -> deny; writes nothing.
Other events: nothing.

Rule-budget start line (j550 spec C3, Antigravity row): once per chat, bound or not, sessions database or not. Before
the database check and the chat lock, an unlocked read of the chat file: a `budget:` notify key there, or a read that
fails (other than absent) -> no spawn; else the Claude install's knowledge.py child (pi_budget_start.start_budget,
beside this file; no Claude install -> nothing) is spawned first and collected before the lock. The line goes last in
the injected message; the chat file is marked `budget:<key>` (`budget:none` when the child gave nothing, timed out or
failed) after core.kept_keys, so it never ages out. Lock busy: the line alone, unmarked (the next PreInvocation tries
again).

Reads the project's sessions database read-only (own `mode=ro` connection, one read transaction), its own
`ag-command.json`; writes only `<ag state>/chats/<row id>.json` under its lock. Stdlib only, never imports sessions.py.
The rules it shares with the Pi hook (row id, state folder, env reader, database read, lock, atomic write, notify keys)
live in outside_hook_core.py, the look at links in outside_hook_paths.py: both beside this file (the plugin's
`scripts/`: the install ships them) or in the repo's skills/sessions/skill/ (only when this file runs from the repo's
harness/antigravity/, never from an installed plugin). Antigravity runs `<python> -I <plugin>/scripts/ag_hook.py`: this
folder is not on sys.path; the code below appends it, after the standard library. One of the two missing (a half
install): exits 0, prints nothing.
A hook that exits non-zero or prints non-JSON blocks the agent's tool (L1): main() always exits 0, prints '' or one
JSON object."""

from __future__ import annotations

import json
import ntpath
import os
import posixpath
import sqlite3
import subprocess
import sys
import time
import unicodedata
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

_HERE = os.path.dirname(os.path.abspath(__file__))
_FOLDERS = [_HERE]
if (os.path.basename(_HERE), os.path.basename(os.path.dirname(_HERE))) == ('antigravity', 'harness'):
    # the repo's own copy only (an installed plugin never looks outside itself): harness/antigravity/ -> skills/sessions/skill/
    _FOLDERS.append(os.path.join(os.path.dirname(os.path.dirname(_HERE)), 'skills', 'sessions', 'skill'))
    _FOLDERS.append(os.path.join(_FOLDERS[-1], 'pi'))  # pi_budget_start (j550 T11); a plugin has it beside
for _folder in _FOLDERS:
    if _folder not in sys.path:
        sys.path.append(_folder)  # appended: after the standard library
try:
    import outside_hook_core as core
    import outside_hook_paths as path_rules
except Exception:  # noqa: BLE001 -- half install (no core, a damaged one): as bad input, print nothing, exit 0
    if __name__ == '__main__':
        sys.exit(0)
    raise
try:  # j550 T11: the start line's spawn and parse, shared with the Pi hook (the install ships it beside this file)
    import pi_budget_start as budget_start
except Exception:  # noqa: BLE001 -- missing or damaged: no start line; the board works as before
    budget_start = None  # type: ignore[assignment]

PREFIX_FILE = Path(__file__).with_name('ag-command.json')  # the plugin's own copy (D1); the Claude tree's never read
PRE_INVOCATION, STOP, PRE_TOOL_USE = 'PreInvocation', 'Stop', 'PreToolUse'
# D7: L1 saw write_file, edit_file live; the docs name the rest (ruling B6-M2). hooks.json's PreToolUse matcher is
# built from this list at install (sinterlib/antigravity.board_matcher).
WRITE_TOOLS = ('write_file', 'edit_file', 'write_to_file', 'replace_file_content', 'multi_replace_file_content')
# Path: write_file, edit_file (L1); TargetFile: write_to_file (probe) and the replace tools. Rename, delete go through
# run_command (v1: unjudged).
PATH_KEYS = ('Path', 'TargetFile')
# j550 T11 rule-budget start line (spec C3 time rule; clock from main()'s entry)
EVENT_LIMIT_SECONDS = 5.0  # = hooks.json sinter-board PreInvocation `timeout` (a test pins it): AG kills past it
# Interpreter start and imports before the clock, plus what neither clock nor steps count (teardown, post-collect
# reads and emit, lock poll overshoot): ruling 0.8 (docs/evidence/j550/timings.md)
START_MARGIN_SECONDS = 0.8
BUDGET_PREFIX = 'budget:'  # = pi_budget_start.KEY_PREFIX (a test pins it); any notify key so starting: chat done
BUDGET_NONE = 'none'  # the mark's key when the child gave no line: no line, timeout, error

# Copies of the sessions skill's rules the core does not hold (tests/test_antigravity_hook.py test_copies_equal)
AGREEMENT = Path('.claude') / 'rules' / 'sessions.md'  # sessions_base.AGREEMENT
STATE_ENV = 'SINTER_AG_STATE'  # sessions_ag_rows.STATE_ENV
MAIN_THREAD_ONLY = 'Run board commands in this main chat only, never from a subagent.'  # sessions_ag's
PROTECTED = ('.claude/', 'AGENTS.md', 'AGENTS.override.md', 'CLAUDE.md', 'CLAUDE.local.md', '.agents/', '.codex/',
             '.git/', '.gemini/', '.pi/')  # sessions_ag.PROTECTED
_LONG_PREFIXES = tuple(ntpath.sep * 2 + mark + ntpath.sep for mark in '?.')  # long-path, device (`_plain`)
_LONG_UNC = 'UNC' + ntpath.sep  # after either prefix

BRIEFING = ("Sinter: this chat is on the project's board as {name}.\n"
            'Every turn, first, before other work: {prefix} ag inbox\n'
            '{main_thread}\n'
            'The sinter-inbox skill lists the other board commands.')
NEW_LINE = 'Sinter: {count} new for you: run `{prefix} ag inbox`'
WORK_LINE = 'Sinter: work cleared: run `{prefix} ag go --entry j{job}`'
REFUSAL = ('Sinter: protected path, not written: {path}. A chat on the board never writes {protected} '
           '(each a whole name, at any depth in the project).')


class _State(NamedTuple):  # a NamedTuple: loads by file path with no sys.modules entry
    busy: bool
    notified: tuple[str, ...]


_FRESH = _State(False, ())


class _Budget(NamedTuple):
    """One PreInvocation's start line: `line` to show ('' none), `mark` to add (None: no child ran, nothing to mark)."""
    line: str
    mark: str | None
    database: bool  # the project has a sessions database file


_NO_BUDGET_LINE = ('', '')  # (line, key): no child


def row_id(conversation: str) -> str:
    """The row's conversation_id: the core's row id under `ag-` (sessions_ag.row_id)."""
    return core.row_id(conversation, core.AG_PREFIX)


def ag_state_dir(env: Mapping[str, str], home: Path) -> Path:
    given = core.env_value(env, 'AG_STATE')  # STATE_ENV names it in full
    return Path(given) if given else core.state_dir(home / '.gemini') / 'antigravity'


def project_walk(folder: Path, home: Path | None) -> Path:
    """sessions_files.project_root: the first folder at or above `folder` holding the agreement or a .git; else the
    folder itself. Stops below home."""
    opened = folder = Path(os.path.abspath(folder))
    homes = {_key(home), os.path.normcase(os.path.realpath(home))} if home is not None else set()
    for candidate in (folder, *folder.parents):
        if _key(candidate) in homes:
            break
        if _has_agreement(candidate, opened) or os.path.lexists(candidate / '.git'):
            return candidate
    return folder


def _has_agreement(folder: Path, opened: Path) -> bool:
    """`opened`: where the chat works. A link to another host is never followed: Windows would send it the user's login."""
    return not path_rules.leads_to_network(folder / AGREEMENT, opened) and (folder / AGREEMENT).is_file()


def _key(folder: Path) -> str:
    return os.path.normcase(os.path.abspath(folder))


def project_of(payload: dict, home: Path) -> Path | None:
    """The project: the first `workspacePaths` entry, then `cwd`, whose walk ends at a folder holding the agreement
    and a database place on this host or the share the chat works on."""
    places = payload.get('workspacePaths')
    candidates = [place for place in places if isinstance(place, str) and place] if isinstance(places, list) else []
    cwd = payload.get('cwd')
    if isinstance(cwd, str) and cwd:
        candidates.append(cwd)
    for place in candidates:
        try:
            root = project_walk(Path(place), home)
            if _has_agreement(root, Path(place)) and not path_rules.database_leads_to_network(root / core.DATABASE, place):
                return root
        except (OSError, ValueError):
            continue
    return None


def command_prefix(path: Path) -> str | None:
    """sessions_ag.command_prefix: the install's one-line command start; None when missing or damaged."""
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    prefix = data.get('prefix') if isinstance(data, dict) else None
    if not isinstance(prefix, str) or not prefix.strip() or any(
            unicodedata.category(char).startswith('C') for char in prefix):
        return None
    return prefix.strip()


def _message(fresh: list[tuple[str, str]], name: str, prefix: str, budget_line: str = '') -> str:
    lines = [BRIEFING.format(name=name, prefix=prefix, main_thread=MAIN_THREAD_ONLY)] \
        if any(kind == 'briefing' for _, kind in fresh) else []
    count = sum(1 for _, kind in fresh if kind == 'new')
    if count:
        lines.append(NEW_LINE.format(count=count, prefix=prefix))
    work = next((key for key, kind in fresh if kind == 'work'), None)
    if work is not None:
        lines.append(WORK_LINE.format(prefix=prefix, job=work.rsplit(':j', 1)[1]))
    if budget_line:
        lines.append(budget_line)
    return json.dumps({'injectSteps': [{'systemMessage': {'systemMessage': '\n'.join(lines)}}]})


def reply(event: str, payload: dict, env: Mapping[str, str], home: Path, now: datetime,
          prefix_file: Path = PREFIX_FILE, *, emit=None, started: float | None = None,
          ticks: Callable[[], float] = time.monotonic) -> str:
    """The hook's stdout for one event ('' for none). `emit` (main's) writes and flushes it before the chat file
    marks its keys; without it the text is only returned. Order: start line child spawned (PreInvocation), collected;
    lock, read state, read database, emit, write state, unlock; a failure anywhere before emit -> '' and nothing
    written. `started`: main()'s entry on `ticks` (None: this call's)."""
    started = ticks() if started is None else started
    if event == PRE_TOOL_USE:
        text = _tool_reply(payload, env, home)
        if text and emit is not None:
            emit(text)
        return text
    if event not in (PRE_INVOCATION, STOP):
        return ''
    conversation = payload.get('conversationId') or env.get('ANTIGRAVITY_CONVERSATION_ID')
    project = project_of(payload, home) if isinstance(conversation, str) and conversation else None
    if project is None:
        return ''
    row = row_id(conversation)  # type: ignore[arg-type]
    chat = ag_state_dir(env, home) / 'chats' / f'{row}.json'
    child = _budget_child(event, payload, env, home, project, chat, started, ticks)
    database = (project / core.DATABASE).is_file()
    if child is None and not database:
        return ''
    line, key = budget_start.collect(child[0], child[1], ticks) if child is not None else _NO_BUDGET_LINE
    budget = _Budget(line, None if child is None else BUDGET_PREFIX + (key or BUDGET_NONE), database)
    lock = core.lock_file(chat)
    if not core.lock(lock):
        return _budget_only(budget, emit)  # busy: the line unmarked, the next PreInvocation spawns again
    try:
        return _locked_reply(event, payload, now, prefix_file, emit, project, row, chat, budget)
    finally:
        core.unlock(lock)


def budget_steps_worst() -> float:
    """PreInvocation's own waits after the collect, worst case (spec C3 AG list; a test pins it): the chat lock at
    LOCK_WAIT_S, the database read at DB_TIMEOUT_S, REPLACE_TRIES x REPLACE_PAUSE_S for the one chat write."""
    return core.LOCK_WAIT_S + core.DB_TIMEOUT_S + core.REPLACE_TRIES * core.REPLACE_PAUSE_S


def _budget_child(event: str, payload: dict, env: Mapping[str, str], home: Path, project: Path, chat: Path,
                  started: float, ticks: Callable[[], float]) -> tuple[subprocess.Popen, float] | None:
    """PreInvocation only, before the database check and the chat lock: (child, collect deadline), or None when the
    chat file (read unlocked) holds a `budget:` mark, cannot be read (absent reads fresh), no Claude install's
    knowledge.py, no time left, or any error."""
    if event != PRE_INVOCATION or budget_start is None:
        return None
    try:
        state = _read_state(chat, project)
        if state is None or any(key.startswith(BUDGET_PREFIX) for key in state.notified):
            return None
        deadline = started + EVENT_LIMIT_SECONDS - START_MARGIN_SECONDS - budget_steps_worst()
        process = budget_start.start_budget(_budget_cwd(payload, project), deadline, ticks, env,
                                            margin=START_MARGIN_SECONDS, home=home)
        return None if process is None else (process, deadline)
    except Exception:  # noqa: BLE001 -- the board's work goes on without a line
        return None


def _budget_cwd(payload: dict, project: Path) -> Path:
    """The child's `--cwd`: the payload's absolute `cwd` when it is a folder inside the project (realpaths); else the
    project: a cwd elsewhere would price another tree into this chat's mark."""
    cwd = payload.get('cwd')
    try:
        if isinstance(cwd, str) and os.path.isabs(cwd) and not path_rules.leads_to_network(cwd, project) \
                and os.path.isdir(cwd):
            real_cwd = os.path.normcase(os.path.realpath(cwd))
            real_project = os.path.normcase(os.path.realpath(project))
            if os.path.commonpath([real_cwd, real_project]) == real_project:
                return Path(cwd)
    except (OSError, ValueError):  # ValueError: another drive
        pass
    return project


def _budget_only(budget: _Budget, emit) -> str:
    """The line alone, unmarked ('' when none)."""
    if not budget.line:
        return ''
    text = _message([], '', '', budget.line)
    if emit is not None:
        emit(text)
    return text


def _kept_with_budget_mark(keys: list[str], pending: set[str], mark: str | None) -> list[str]:
    """core.kept_keys over the board's keys, then the chat's newest `budget:` key (`mark` when given) appended after:
    it never ages out, so the line stays once per chat."""
    budget = [key for key in keys if key.startswith(BUDGET_PREFIX)] + ([mark] if mark is not None else [])
    return core.kept_keys([key for key in keys if not key.startswith(BUDGET_PREFIX)], pending) + budget[-1:]


def _locked_reply(event: str, payload: dict, now: datetime, prefix_file: Path, emit, project: Path, row: str,
                  chat: Path, budget: _Budget) -> str:
    state = _read_state(chat, project)
    if state is None:
        return _budget_only(budget, emit)
    bound = None
    keys: list[tuple[str, str]] = []
    if budget.database:
        try:
            with core.snapshot(project / core.DATABASE) as conn:
                bound = core.binding_in(conn, row, core.AG_HARNESS)
                keys = core.pending_in(conn, bound, row, now) if bound is not None and event == PRE_INVOCATION \
                    else []
        except (sqlite3.Error, OSError, core.Unreadable):
            if budget.mark is None:
                return ''
            bound, keys = None, []  # the start line goes on as for an unbound chat
    if bound is None and budget.mark is None:
        return ''
    text, marked = '', list(state.notified)
    if event == PRE_INVOCATION:
        prefix = command_prefix(prefix_file) if bound is not None else None
        fresh = [(key, kind) for key, kind in keys if key not in state.notified] if prefix is not None else []
        if fresh or budget.line:
            text = _message(fresh, bound.name if bound is not None else '', prefix or '', budget.line)
            if emit is not None:
                emit(text)  # raises: nothing marked, nothing written
            marked += [key for key, _ in fresh]
        marked = _kept_with_budget_mark(marked, {key for key, _ in keys}, budget.mark)
        busy = True if bound is not None else state.busy  # an unbound chat (mark only): no heartbeat
    else:
        busy = False if payload.get('fullyIdle') is True else state.busy
    # False when every replace failed: the next call notifies again
    core.write_atomic(chat, {core.KEY_PROJECT: str(project),
                             core.KEY_SEEN_AT: now.astimezone(timezone.utc).strftime(core.STAMP_FORMAT),
                             core.KEY_BUSY: busy, core.KEY_NOTIFIED: marked})
    return text


def _tool_reply(payload: dict, env: Mapping[str, str], home: Path) -> str:
    """PreToolUse (D7): the deny when a bound chat's write tool lands on a protected name; '' otherwise. The path is
    judged first: an ordinary write never opens the database. No lock, nothing written; unreadable database -> ''."""
    call = payload.get('toolCall')
    conversation = payload.get('conversationId') or env.get('ANTIGRAVITY_CONVERSATION_ID')
    if not isinstance(call, dict) or not isinstance(conversation, str) or not conversation:
        return ''
    project = project_of(payload, home)
    cwd = payload.get('cwd')
    base = cwd if isinstance(cwd, str) else ''
    reason = protected_refusal(project, call.get('name'), call.get('args'), base=base) if project is not None else None
    if reason is None or core.binding(project / core.DATABASE, row_id(conversation), core.AG_HARNESS) is None:
        return ''
    return json.dumps({'decision': 'deny', 'reason': reason})


def protected_refusal(project: Path, tool: str, args: dict, *, platform: str = sys.platform,
                      base: str = '') -> str | None:
    """The deny reason when `tool` is a write tool whose path lands on a protected name (a whole component, any depth)
    below `project`; None otherwise, an unresolvable or outside path included (spec D7). A relative path joins `base`
    (the chat's cwd), itself joined to the project. Pure string work, no file system (links unresolved): ntpath on
    Windows, posixpath elsewhere; names folded on every platform (macOS folds case too; elsewhere fail closed)."""
    if tool not in WRITE_TOOLS or not isinstance(args, dict):
        return None
    target = next((args[key] for key in PATH_KEYS if isinstance(args.get(key), str) and args[key]), None)
    if target is None:
        return None
    below = _below(str(project), target, platform == 'win32', base)
    forms = core.protected_forms(PROTECTED)
    if below is None or not any(core.protected_component(name, *forms) for name in below):
        return None
    return REFUSAL.format(path=target, protected=', '.join(PROTECTED))


def _below(project: str, target: str, windows: bool, base: str = '') -> list[str] | None:
    """`target`'s names below `project`, as given; None when outside it. A relative target joins `base` (B6-M3: the
    chat's workspace may be a subfolder), a relative or empty base joins the project. Case folded on every platform: a
    case-only difference reads as inside, fail closed; dots and streams cut only where Windows opens the path."""
    flavour = ntpath if windows else posixpath
    full = _components(flavour, flavour.normpath(flavour.join(project, base, target)), windows)
    root = _components(flavour, flavour.normpath(project), windows)
    opened = core.opened_name if windows else str
    inside = [opened(name).casefold() for name in full[:len(root)]] == [opened(name).casefold() for name in root]
    return full[len(root):] if inside else None


def _components(flavour, path: str, windows: bool) -> list[str]:
    """Drive, then each name, unfolded. Windows: a long-path or device prefix dropped (`_plain`)."""
    drive, rest = flavour.splitdrive(_plain(path) if windows else path)
    return [drive, *(name for name in rest.split(flavour.sep) if name)]


def _plain(path: str) -> str:
    """B6-M1: the path without a long-path or device prefix, and by its drive letter where a drive's share names it, else
    its drive differs from the project's and a protected write reads as outside. Written with `/` here:
    `//?/UNC/srv/share/x` -> `//srv/share/x`; `//?/C:/x`, `//./C:/x`, `//localhost/C$/x` -> `C:/x` (normpath has made
    every separator `ntpath.sep`)."""
    prefix = next((prefix for prefix in _LONG_PREFIXES if path.startswith(prefix)), '')
    plain = path[len(prefix):]
    if prefix and plain.casefold().startswith(_LONG_UNC.casefold()):
        plain = ntpath.sep * 2 + plain[len(_LONG_UNC):]
    return path_rules.without_share(plain)


def _read_state(chat: Path, project: Path) -> _State | None:
    """The chat file: missing, damaged (not UTF-8, not JSON, too deep: B5-M1) or another project's -> fresh (spec m1:
    reset); unreadable -> None."""
    try:
        text = chat.read_text(encoding='utf-8')
    except (FileNotFoundError, UnicodeDecodeError):
        return _FRESH
    except OSError:
        return None
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return _FRESH
    if not isinstance(data, dict) or not isinstance(data.get(core.KEY_PROJECT), str) \
            or os.path.normcase(data[core.KEY_PROJECT]) != os.path.normcase(str(project)):
        return _FRESH
    notified = data.get(core.KEY_NOTIFIED)
    keys = tuple(key for key in notified if isinstance(key, str)) if isinstance(notified, list) else ()
    return _State(data.get(core.KEY_BUSY) is True, keys)


def _payload(raw: str) -> dict:
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def main(argv=None, stdin=None, env=None, out=None, home=None, clock=None) -> int:
    """The hook: event from argv[1] (else the payload's hookEventName), payload on stdin. Always 0."""
    started = time.monotonic()  # the start line's clock (spec C3)
    try:
        argv = sys.argv if argv is None else argv
        env = os.environ if env is None else env
        out = sys.stdout if out is None else out
        raw = sys.stdin.buffer.read().decode('utf-8', errors='replace') if stdin is None else stdin
        payload = _payload(raw)
        event = argv[1] if len(argv) > 1 else payload.get('hookEventName')
        if not isinstance(event, str):
            return 0
        now = clock() if clock is not None else datetime.now(timezone.utc)

        def emit(text: str) -> None:
            out.write(text)
            out.flush()

        reply(event, payload, env, Path.home() if home is None else home, now, PREFIX_FILE, emit=emit,
              started=started)
    except BaseException:  # noqa: BLE001 -- any failure: print nothing more, exit 0 (a failing hook blocks the tool)
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
