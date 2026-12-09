"""Antigravity's board hook, pull-only (spec D5). PreInvocation (every model call): heartbeat (busy), then for a chat
joined to the project's board each line once per key: the briefing per name, "N new for you" (unread messages, open
unstarted jobs), "work cleared" (a grant's next job). Stop: heartbeat, busy false when fullyIdle, prints nothing.
PreToolUse (D7): a bound chat's file-write tool aimed at a protected name inside the project -> deny; writes nothing.
Other events: nothing.

Reads the project's sessions database read-only (own `mode=ro` connection, one read transaction), its own
`ag-command.json`; writes only `<ag state>/chats/<row id>.json` under its lock. Stdlib only, never imports sessions.py:
it ships alone in the Antigravity plugin (`scripts/ag_hook.py`); the rules it copies have equality tests.
A hook that exits non-zero or prints non-JSON blocks the agent's tool (L1): main() always exits 0, prints '' or one
JSON object."""

from __future__ import annotations

import contextlib
import hashlib
import json
import ntpath
import os
import posixpath
import re
import sqlite3
import sys
import time
import unicodedata
from collections.abc import Iterator, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

SCHEMA_EXPECTED = 19  # sessions_store.SCHEMA_VERSION: another schema -> no output
PREFIX_FILE = Path(__file__).with_name('ag-command.json')  # the plugin's own copy (D1); the Claude tree's never read
LOCK_WAIT_S = 0.2  # spec D5 proposals
LOCK_STALE_S = 10.0  # > the hooks.json timeout: a killed hook's lock clears soon
REPLACE_TRIES = 3  # a Claude-side reader holding the chat file open fails a replace on Windows
DB_TIMEOUT_S = 0.3
LOCK_POLL_S = 0.02
REPLACE_PAUSE_S = 0.05
NOTIFIED_MAX = 200  # keys a chat file keeps: every still-pending one, then the newest others
PRE_INVOCATION, STOP, PRE_TOOL_USE = 'PreInvocation', 'Stop', 'PreToolUse'
# D7: L1 saw write_file, edit_file live; the docs name the rest (ruling B6-M2). hooks.json's PreToolUse matcher is
# built from this list at install (sinterlib/antigravity.board_matcher).
WRITE_TOOLS = ('write_file', 'edit_file', 'write_to_file', 'replace_file_content', 'multi_replace_file_content')
# Path: write_file, edit_file (L1); TargetFile: write_to_file (probe) and the replace tools. Rename, delete go through
# run_command (v1: unjudged).
PATH_KEYS = ('Path', 'TargetFile')

# Copies of the sessions skill's rules (tests/test_antigravity_hook.py test_copies_equal)
AGREEMENT = Path('.claude') / 'rules' / 'sessions.md'  # sessions_base.AGREEMENT
DATABASE = Path('.claude') / 'session-roles' / 'sessions.db'  # sessions_base.DATABASE
AG_PREFIX = 'ag-'
ROW_ID_MAX = 61
_ROW_ID_PART = re.compile(rf'[0-9A-Za-z-]{{1,{ROW_ID_MAX}}}')  # sessions_ag.row_id
HARNESS = 'antigravity:'  # sessions_ag.HARNESS: a bound row's name starts so
STATE_ENV = 'SINTER_AG_STATE'  # sessions_ag_rows.STATE_ENV
SESSION_ID = re.compile(r'[0-9A-Za-z-]{1,64}')  # sessions_base.SESSION_ID: the coordinator's holder
STAMP_FORMAT = '%Y-%m-%dT%H:%M:%SZ'  # sessions_base.STAMP_FORMAT
GRANTED_JOB = re.compile(r'\bj([1-9][0-9]{0,8})\b')  # sessions_go.GRANTED_JOB: the jobs a grant names
MAIN_THREAD_ONLY = 'Run board commands in this main chat only, never from a subagent.'  # sessions_ag's
_VISIBLE_JOB = "(origin != 'external' OR cleared_at IS NOT NULL)"  # sessions_store._VISIBLE_JOB
PROTECTED = ('.claude/', 'CLAUDE.md', '.agents/', '.git/', '.gemini/')  # sessions_ag.PROTECTED
_PROTECTED_NAMES = frozenset(entry.rstrip('/') for entry in PROTECTED)
_PROTECTED_FOLDED = frozenset(name.casefold() for name in _PROTECTED_NAMES)
_LONG_PREFIXES = tuple(ntpath.sep * 2 + mark + ntpath.sep for mark in '?.')  # long-path, device (`_plain`)
_LONG_UNC = _LONG_PREFIXES[0] + 'UNC' + ntpath.sep

BRIEFING = ("Sinter: this chat is on the project's board as {name}.\n"
            'Every turn, first, before other work: {prefix} ag inbox\n'
            '{main_thread}\n'
            'The sinter-inbox skill lists the other board commands.')
NEW_LINE = 'Sinter: {count} new for you: run `{prefix} ag inbox`'
WORK_LINE = 'Sinter: work cleared: run `{prefix} ag go --entry j{job}`'
REFUSAL = ('Sinter: protected path, not written: {path}. A chat on the board never writes {protected} '
           '(each a whole name, at any depth in the project).')


class Unreadable(Exception):
    """The database is not the schema this hook reads."""


class Binding(NamedTuple):  # a NamedTuple: loads by file path with no sys.modules entry
    name: str  # antigravity:<role>
    row: int  # sessions.id


class _State(NamedTuple):
    busy: bool
    notified: tuple[str, ...]


_FRESH = _State(False, ())


def row_id(conversation: str) -> str:
    """The row's conversation_id: `ag-` + the chat's id when it is 1-61 of [0-9A-Za-z-], else `ag-` + the first 61 hex
    digits of its sha256 (a path-like or long id never reaches a file name)."""
    if _ROW_ID_PART.fullmatch(conversation):
        return AG_PREFIX + conversation
    return AG_PREFIX + hashlib.sha256(conversation.encode('utf-8', 'surrogatepass')).hexdigest()[:ROW_ID_MAX]


STATE_NAME = 'sinter'  # the product's state folder name under <claude>, ~/.gemini, %LOCALAPPDATA%, ~/.local/state
OLD_STATE_NAME = 'cide'  # reader: an old install's folder, used until its state is moved
MIGRATED_MARK = '.migrated'  # in the new folder: the state move finished, the old folder is no longer read
ENV_PREFIX = 'SINTER_'
OLD_ENV_PREFIX = 'CIDE_'  # reader: a setting an old install's user set by hand keeps working
_NOTED_OLD_ENV: set[str] = set()  # old names already reported on stderr in this process


def state_dir(parent: Path, name: str = STATE_NAME, old: str = OLD_STATE_NAME) -> Path:
    """The state folder under `parent`: `name` once it holds installed.json or MIGRATED_MARK (an install or the state
    move wrote it), else an old install's `old` while that folder exists, else `name` (a fresh machine). Copied into
    every script that needs it (a script runs alone); tests/test_sinter_data_dir.py keeps the copies equal."""
    current = parent / name
    if (current / 'installed.json').is_file() or (current / MIGRATED_MARK).exists():
        return current
    previous = parent / old
    return previous if previous.is_dir() else current


def env_value(env: Mapping[str, str], suffix: str, prefix: str = ENV_PREFIX, old: str = OLD_ENV_PREFIX) -> str | None:
    """A setting a person sets by hand: `prefix`+`suffix`, else an old install's `old`+`suffix` (one stderr line per
    process per name). Runner-internal and test-only names are read directly, never through here."""
    def find(name: str) -> str | None:
        if name in env:
            return env[name]
        if os.name == 'nt':  # Windows names are case-insensitive; a plain dict may hold `Path` for `PATH`
            for key, found in env.items():
                if key.upper() == name.upper():
                    return found
        return None

    value = find(prefix + suffix)
    if value is not None or old == prefix:
        return value
    value = find(old + suffix)
    if value is not None and old + suffix not in _NOTED_OLD_ENV:
        _NOTED_OLD_ENV.add(old + suffix)
        print(f'{old}{suffix} is the old name of {prefix}{suffix}: set {prefix}{suffix} instead.', file=sys.stderr)
    return value


def ag_state_dir(env: Mapping[str, str], home: Path) -> Path:
    given = env_value(env, 'AG_STATE')  # STATE_ENV names it in full
    return Path(given) if given else state_dir(home / '.gemini') / 'antigravity'


def project_walk(folder: Path, home: Path | None) -> Path:
    """sessions_files.project_root: the first folder at or above `folder` holding the agreement or a .git; else the
    folder itself. Stops below home."""
    folder = Path(os.path.abspath(folder))
    homes = {_key(home), os.path.normcase(os.path.realpath(home))} if home is not None else set()
    for candidate in (folder, *folder.parents):
        if _key(candidate) in homes:
            break
        if (candidate / AGREEMENT).is_file() or (candidate / '.git').exists():
            return candidate
    return folder


def _key(folder: Path) -> str:
    return os.path.normcase(os.path.abspath(folder))


def project_of(payload: dict, home: Path) -> Path | None:
    """The project: the first `workspacePaths` entry, then `cwd`, whose walk ends at a folder holding the agreement."""
    places = payload.get('workspacePaths')
    candidates = [place for place in places if isinstance(place, str) and place] if isinstance(places, list) else []
    cwd = payload.get('cwd')
    if isinstance(cwd, str) and cwd:
        candidates.append(cwd)
    for place in candidates:
        try:
            root = project_walk(Path(place), home)
            if (root / AGREEMENT).is_file():
                return root
        except (OSError, ValueError):
            continue
    return None


@contextlib.contextmanager
def _snapshot(db: Path, timeout_s: float) -> Iterator[sqlite3.Connection]:
    """One read transaction on a read-only connection; the schema checked first. A hot journal fails the open."""
    conn = sqlite3.connect(Path(os.path.abspath(db)).as_uri() + '?mode=ro', uri=True, timeout=timeout_s,
                           isolation_level=None)
    try:
        conn.execute('BEGIN')
        if conn.execute('PRAGMA user_version').fetchone()[0] != SCHEMA_EXPECTED:
            raise Unreadable(str(db))
        yield conn
        conn.execute('ROLLBACK')
    finally:
        conn.close()


def binding(db: Path, row_id: str, timeout_s: float) -> Binding | None:
    """The chat's binding: its row holding an `antigravity:` name; None when unbound or the database unreadable."""
    try:
        with _snapshot(db, timeout_s) as conn:
            return _binding_in(conn, row_id)
    except (sqlite3.Error, OSError, Unreadable):
        return None


def _binding_in(conn: sqlite3.Connection, row: str) -> Binding | None:
    found = conn.execute('SELECT id, name FROM sessions WHERE conversation_id = ?', (row,)).fetchone()
    if found is None or not isinstance(found[1], str) or not found[1].startswith(HARNESS):
        return None
    return Binding(found[1], found[0])


def _pending_in(conn: sqlite3.Connection, bound: Binding, row: str, now: datetime) -> list[tuple[str, str]]:
    """Keys: `briefing:<name>`; `message:<outbox id>` per unread message; `job:<id>` per open unstarted job; at most
    one `grant:<stamp>:j<id>`: the row's grant with clearance left on an open day not paused, for the first open
    unstarted job it clears (its named jobs in order, else the row's oldest). Started = a start today under the job's
    line, as go judges it, or the row's current job (ag go makes it so; B5-M3, as sessions_external._started)."""
    keys = [(f'briefing:{bound.name}', 'briefing')]
    keys += [(f'message:{found[0]}', 'new') for found in conn.execute(
        'SELECT id FROM outbox WHERE to_name = ? AND read_at IS NULL ORDER BY id', (bound.name,))]
    data = _coordinator_data(conn)
    day = data.get('day') if isinstance(data.get('day'), dict) else {}
    day_id = day.get('id') if _parse_stamp(day.get('id')) is not None else None
    started = {found[0] for found in conn.execute('SELECT task FROM starts WHERE session = ? AND day = ?',
                                                  (bound.row, day_id or ''))}
    jobs = {found[0]: (found[1] or f'j{found[0]}', found[2]) for found in conn.execute(
        f'SELECT id, title, current FROM jobs WHERE owner = ? AND closed_at IS NULL AND {_VISIBLE_JOB} ORDER BY id',
        (bound.row,))}
    unstarted = [number for number, (line, current) in jobs.items() if not current and line not in started]
    keys += [(f'job:{number}', 'new') for number in unstarted]
    if day_id is None or _text(day.get('closed')) or _paused(day, now):
        return keys
    grant = _grant_of(data, row)
    if grant is None:
        return keys
    count, tasks, granted = grant
    used = conn.execute("SELECT COUNT(*) FROM starts WHERE session = ? AND started_by = 'grant' AND grant_stamp = ?",
                        (bound.row, granted)).fetchone()[0]
    if count - used <= 0:
        return keys
    named = list(dict.fromkeys(int(found) for found in GRANTED_JOB.findall(tasks)))
    order = [number for number in named if number in jobs] if named else list(jobs)
    first = next((number for number in order if number in unstarted), None)
    return keys + [(f'grant:{granted}:j{first}', 'work')] if first is not None else keys


def _coordinator_data(conn: sqlite3.Connection) -> dict:
    """The coordinator's record ({} when none, damaged, or no valid holder: sessions_coordination._coordinator_from)."""
    found = conn.execute('SELECT data FROM coordinator WHERE only = 1').fetchone()
    try:
        data = json.loads(found[0]) if found is not None else None
    except (TypeError, ValueError):
        return {}
    holder = data.get('holder') if isinstance(data, dict) else None
    return data if isinstance(holder, str) and SESSION_ID.fullmatch(holder) else {}


def _grant_of(data: dict, row: str) -> tuple[int, str, str] | None:
    """The grant given to this row's id (count, tasks, granted stamp), as sessions_coordination._grant reads it."""
    grants = data.get('grants')
    item = grants.get(row) if isinstance(grants, dict) else None
    count = item.get('count') if isinstance(item, dict) else None
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        return None
    return count, _text(item.get('tasks')), _text(item.get('granted'))


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ''


def _parse_stamp(text: object) -> datetime | None:
    try:
        return datetime.strptime(text, STAMP_FORMAT).replace(tzinfo=timezone.utc)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _paused(day: dict, now: datetime) -> bool:
    """Ruling (task 5 report): go stops on a paused day, so the work line waits for the pause to lapse."""
    until = _parse_stamp(day.get('pausedUntil'))
    return until is not None and now < until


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


def _message(fresh: list[tuple[str, str]], name: str, prefix: str) -> str:
    lines = [BRIEFING.format(name=name, prefix=prefix, main_thread=MAIN_THREAD_ONLY)] \
        if any(kind == 'briefing' for _, kind in fresh) else []
    count = sum(1 for _, kind in fresh if kind == 'new')
    if count:
        lines.append(NEW_LINE.format(count=count, prefix=prefix))
    work = next((key for key, kind in fresh if kind == 'work'), None)
    if work is not None:
        lines.append(WORK_LINE.format(prefix=prefix, job=work.rsplit(':j', 1)[1]))
    return json.dumps({'injectSteps': [{'systemMessage': {'systemMessage': '\n'.join(lines)}}]})


def reply(event: str, payload: dict, env: Mapping[str, str], home: Path, now: datetime,
          prefix_file: Path = PREFIX_FILE, *, emit=None) -> str:
    """The hook's stdout for one event ('' for none). `emit` (main's) writes and flushes it before the chat file
    marks its keys; without it the text is only returned. Order: lock, read state, read database, emit, write
    state, unlock; a failure anywhere before emit -> '' and nothing written."""
    if event == PRE_TOOL_USE:
        text = _tool_reply(payload, env, home)
        if text and emit is not None:
            emit(text)
        return text
    if event not in (PRE_INVOCATION, STOP):
        return ''
    conversation = payload.get('conversationId') or env.get('ANTIGRAVITY_CONVERSATION_ID')
    project = project_of(payload, home) if isinstance(conversation, str) and conversation else None
    if project is None or not (project / DATABASE).is_file():
        return ''
    row = row_id(conversation)  # type: ignore[arg-type]
    chat = ag_state_dir(env, home) / 'chats' / f'{row}.json'
    lock = chat.with_name(chat.name + '.lock')
    if not _lock(lock):
        return ''
    try:
        return _locked_reply(event, payload, now, prefix_file, emit, project, row, chat)
    finally:
        with contextlib.suppress(OSError):
            lock.unlink()


def _locked_reply(event: str, payload: dict, now: datetime, prefix_file: Path, emit, project: Path, row: str,
                  chat: Path) -> str:
    state = _read_state(chat, project)
    if state is None:
        return ''
    try:
        with _snapshot(project / DATABASE, DB_TIMEOUT_S) as conn:
            bound = _binding_in(conn, row)
            keys = _pending_in(conn, bound, row, now) if bound is not None and event == PRE_INVOCATION else []
    except (sqlite3.Error, OSError, Unreadable):
        return ''
    if bound is None:
        return ''
    text, marked = '', list(state.notified)
    if event == PRE_INVOCATION:
        prefix = command_prefix(prefix_file)
        fresh = [(key, kind) for key, kind in keys if key not in state.notified]
        if prefix is not None and fresh:
            text = _message(fresh, bound.name, prefix)
            if emit is not None:
                emit(text)  # raises: nothing marked, nothing written
            marked += [key for key, _ in fresh]
        marked = _kept(marked, {key for key, _ in keys})
        busy = True
    else:
        busy = False if payload.get('fullyIdle') is True else state.busy
    _write_state(chat, {'project': str(project), 'seenAt': now.astimezone(timezone.utc).strftime(STAMP_FORMAT),
                        'busy': busy, 'notified': marked})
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
    if reason is None or binding(project / DATABASE, row_id(conversation), DB_TIMEOUT_S) is None:
        return ''
    return json.dumps({'decision': 'deny', 'reason': reason})


def protected_refusal(project: Path, tool: str, args: dict, *, platform: str = sys.platform,
                      base: str = '') -> str | None:
    """The deny reason when `tool` is a write tool whose path lands on a protected name (a whole component, any depth)
    below `project`; None otherwise, an unresolvable or outside path included (spec D7). A relative path joins `base`
    (the chat's cwd), itself joined to the project. Pure string work, no file system (links unresolved): ntpath and
    casefold on Windows, posixpath elsewhere."""
    if tool not in WRITE_TOOLS or not isinstance(args, dict):
        return None
    target = next((args[key] for key in PATH_KEYS if isinstance(args.get(key), str) and args[key]), None)
    if target is None:
        return None
    windows = platform == 'win32'
    names = _PROTECTED_FOLDED if windows else _PROTECTED_NAMES
    below = _below(str(project), target, windows, base)
    if below is None or names.isdisjoint(below):
        return None
    return REFUSAL.format(path=target, protected=', '.join(PROTECTED))


def _below(project: str, target: str, windows: bool, base: str = '') -> list[str] | None:
    """`target`'s components below `project`; None when outside it. A relative target joins `base` (B6-M3: the chat's
    workspace may be a subfolder), a relative or empty base joins the project."""
    flavour = ntpath if windows else posixpath
    full = _components(flavour, flavour.normpath(flavour.join(project, base, target)), windows)
    root = _components(flavour, flavour.normpath(project), windows)
    return full[len(root):] if full[:len(root)] == root else None


def _components(flavour, path: str, windows: bool) -> list[str]:
    """Drive, then each name. Windows: casefolded; a `:stream` suffix and trailing dots and spaces dropped (Windows
    writes `CLAUDE.md.`, `CLAUDE.md::$DATA` to CLAUDE.md) and a long-path or device prefix (`_plain`)."""
    drive, rest = flavour.splitdrive(_plain(path) if windows else path)
    names = [name for name in rest.split(flavour.sep) if name]
    if windows:
        return [drive.casefold(), *(name.split(':', 1)[0].rstrip(' .').casefold() for name in names)]
    return [drive, *names]


def _plain(path: str) -> str:
    """B6-M1: the path without a long-path or device prefix, else its drive differs from the project's and a protected
    write reads as outside. Written with `/` here: `//?/UNC/srv/share/x` -> `//srv/share/x`; `//?/C:/x`, `//./C:/x` ->
    `C:/x` (normpath has made every separator `ntpath.sep`)."""
    if path.casefold().startswith(_LONG_UNC.casefold()):
        return ntpath.sep * 2 + path[len(_LONG_UNC):]
    prefix = next((prefix for prefix in _LONG_PREFIXES if path.startswith(prefix)), '')
    return path[len(prefix):]


def _kept(keys: list[str], pending_keys: set[str]) -> list[str]:
    """At most NOTIFIED_MAX keys: every pending one, then the newest of the rest (a key gone stays a while: a job
    started on an earlier day must not come back as new)."""
    keys = list(dict.fromkeys(keys))
    others = [key for key in keys if key not in pending_keys]
    dropped = set(others[:max(0, len(keys) - NOTIFIED_MAX)])
    return [key for key in keys if key not in dropped]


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
    if not isinstance(data, dict) or not isinstance(data.get('project'), str) \
            or os.path.normcase(data['project']) != os.path.normcase(str(project)):
        return _FRESH
    notified = data.get('notified')
    keys = tuple(key for key in notified if isinstance(key, str)) if isinstance(notified, list) else ()
    return _State(data.get('busy') is True, keys)


def _write_state(chat: Path, data: dict) -> bool:
    """Temp file + os.replace, REPLACE_TRIES tries; False when every one failed (the next call notifies again)."""
    temp = chat.with_name(chat.name + '.tmp')
    try:
        temp.write_text(json.dumps(data, indent=1) + '\n', encoding='utf-8')
    except OSError:
        return False
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(temp, chat)
            return True
        except OSError:
            if attempt + 1 < REPLACE_TRIES:
                time.sleep(REPLACE_PAUSE_S)
    with contextlib.suppress(OSError):
        temp.unlink()
    return False


def _lock(path: Path) -> bool:
    """Create `path` (O_EXCL) within LOCK_WAIT_S; a lock older than LOCK_STALE_S was a killed hook's: removed."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    deadline = time.monotonic() + LOCK_WAIT_S
    while True:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return True
        except (FileExistsError, PermissionError):  # Windows: PermissionError while a delete is pending
            if _stale(path) and _removed(path):
                continue
        except OSError:
            return False
        if time.monotonic() >= deadline:
            return False
        time.sleep(LOCK_POLL_S)


def _stale(path: Path) -> bool:
    try:
        return time.time() - path.stat().st_mtime > LOCK_STALE_S
    except OSError:
        return False


def _removed(path: Path) -> bool:
    try:
        path.unlink()
        return True
    except OSError:
        return False


def _payload(raw: str) -> dict:
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def main(argv=None, stdin=None, env=None, out=None, home=None, clock=None) -> int:
    """The hook: event from argv[1] (else the payload's hookEventName), payload on stdin. Always 0."""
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

        reply(event, payload, env, Path.home() if home is None else home, now, PREFIX_FILE, emit=emit)
    except BaseException:  # noqa: BLE001 -- any failure: print nothing more, exit 0 (a failing hook blocks the tool)
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
