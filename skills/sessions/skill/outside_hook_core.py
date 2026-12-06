"""Outside sessions' hook core (Pi sessions spec D1, D5; plan R1, R2, R5): what sessions.py code and the Pi hook share
about a bound outside row's state file. Part 1 (j362 T1b): row id, the {pi_state} and Pi agent folders, the state
file's path and keys, its lock and atomic write, the notify keys it keeps. Part 2 (T7a): the database read (ag_hook's,
copied), the path resolver (moved from pi/guard_pi.py, which imports it), the write fence (spec D6). T7b: the cost
parser (spec D8).

Stdlib only, never imports a sessions module: the Pi hook loads this file alone from Pi's agent folder
(`python -I`); not a sessions.py part (`sessions._PARTS`), sessions modules import it like any module beside them.
Copied rules, each kept equal by a test: state_dir, env_value and their constants (sessions_state;
tests/test_sinter_data_dir.py); pi_state_dir (sessions_pi_state.state_dir), row_id (sessions_ag.row_id), the lock,
write and notify-key code and constants (harness/antigravity/ag_hook.py keeps its own copy until j361):
tests/test_outside_hook_core.py."""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import ntpath
import os
import re
import sqlite3
import string
import sys
import tempfile
import time
import unicodedata
import urllib.parse
from collections.abc import Iterable, Iterator, Mapping
from datetime import datetime, timezone, tzinfo
from pathlib import Path
from typing import Any, Callable, NamedTuple

# -- the state file: <pi state>/sessions/<row id>.json, one per bound row (spec D1) -----------------------------------
KEY_PROJECT = 'project'  # project root the row is on the board of; a file naming another project reads as fresh
KEY_SEEN_AT = 'seenAt'  # STAMP_FORMAT: the hook's last call
KEY_BUSY = 'busy'
KEY_MODEL = 'model'  # Pi's provider/id
KEY_COST = 'cost'  # {COST_OFFSET, COST_BY_DAY, COST_BY_MONTH_PROVIDER} (D8)
KEY_NOTIFIED = 'notified'  # notify keys already shown: kept_keys trims them
KEY_SUCCESSOR = 'successor'  # row id of the session file that took this one over (D3)
KEY_ENDED_AT = 'endedAt'  # STAMP_FORMAT: the session shut down (D3)
KEY_BOUND = 'bound'  # {BOUND_NAME, BOUND_TREE}: sessions.py writes it under the lock (R5)
KEY_WAKES = 'wakes'  # {WAKES_DATE, WAKES_COUNT}: wake files made that day (D4)
KEY_EXTENSION_SEEN_AT = 'extensionSeenAt'  # STAMP_FORMAT: the hook only; join refuses without it (R4)
STATE_KEYS = (KEY_PROJECT, KEY_SEEN_AT, KEY_BUSY, KEY_MODEL, KEY_COST, KEY_NOTIFIED, KEY_SUCCESSOR, KEY_ENDED_AT,
              KEY_BOUND, KEY_WAKES, KEY_EXTENSION_SEEN_AT)
BOUND_NAME = 'name'  # pi:<role>
BOUND_TREE = 'tree'  # the row's own worktree
WAKES_DATE = 'date'  # local calendar day
WAKES_COUNT = 'count'
COST_OFFSET = 'offset'  # bytes of the session file already parsed
COST_BY_DAY = 'byDay'  # {date: usd}
COST_BY_MONTH_PROVIDER = 'byMonthProvider'  # {month: {provider: usd}}
COST_DAY_FORMAT = '%Y-%m-%d'  # COST_BY_DAY keys: local calendar day
COST_MONTH_FORMAT = '%Y-%m'  # COST_BY_MONTH_PROVIDER keys: local calendar month
STAMP_FORMAT = '%Y-%m-%dT%H:%M:%SZ'  # sessions_base.STAMP_FORMAT
SESSIONS_FOLDER = 'sessions'
WAKE_SUFFIX = '.wake'  # <pi state>/sessions/<row id>.wake, empty: the row's wake (spec D4; ruling T4c-a)
SCRATCH_FOLDER = 'sinter-pi'  # under the OS temp folder: a bound Pi row's second write root (Pi spec D6)

# -- lock and write: ag_hook's values (spec D5 proposals), copied; ag_hook keeps its own until j361 -------------------
LOCK_WAIT_S = 0.2
LOCK_STALE_S = 10.0  # > either hook's timeout: a killed hook's lock clears soon
REPLACE_TRIES = 3  # a reader holding the state file open fails a replace on Windows
LOCK_POLL_S = 0.02
REPLACE_PAUSE_S = 0.05
NOTIFIED_MAX = 200  # keys a state file keeps: every still-pending one, then the newest others
BREAK_SUFFIX = '.break'  # <lock>.break: held while one contender removes a stale lock (T1b-M1)

# -- row ids: an outside row's conversation_id is its harness prefix + the harness's id (spec D1) ---------------------
AG_PREFIX = 'ag-'  # sessions_base.AG_PREFIX
PI_PREFIX = 'pi-'
ROW_PREFIXES = (AG_PREFIX, PI_PREFIX)
ROW_ID_MAX = 61  # a 3-character prefix + 61 = 64, the longest id sessions_base.SESSION_ID takes
_ROW_ID_PART = re.compile(rf'[0-9A-Za-z-]{{1,{ROW_ID_MAX}}}')  # sessions_ag.row_id
ROW_ID = re.compile('(?:' + '|'.join(map(re.escape, ROW_PREFIXES)) + rf')[0-9A-Za-z-]{{1,{ROW_ID_MAX}}}')

BACKSLASH = chr(92)  # built, never typed in source
_URL_DRIVE = re.compile('/[A-Za-z]:')  # a Windows file URL's path: /C:...
AGENT_DIR_ENV = 'PI_CODING_AGENT_DIR'  # Pi's own setting: moves all of Pi's state (Pi's getAgentDir)
_SHELL_DRIVE_PATH = re.compile(r'/(?:mnt/|cygdrive/)?([a-z])(?:/(.*))?', re.IGNORECASE | re.ASCII)  # JS /i: ASCII only  # Pi's normalizeWindowsShellPath


def row_id(conversation: str, prefix: str) -> str:
    """The row's conversation_id: `prefix` + the harness's id when it is 1-61 of [0-9A-Za-z-], else `prefix` + the
    first 61 hex digits of its sha256 (a path-like or long id never reaches a file name or the board as given).
    sessions_ag.row_id for AG_PREFIX."""
    if prefix not in ROW_PREFIXES:
        raise ValueError(f'row id prefix {prefix!r}: one of {ROW_PREFIXES}')
    if _ROW_ID_PART.fullmatch(conversation):
        return prefix + conversation
    return prefix + hashlib.sha256(conversation.encode('utf-8', 'surrogatepass')).hexdigest()[:ROW_ID_MAX]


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


def pi_state_dir(env: Mapping[str, str], platform: str = sys.platform) -> Path:
    """{pi_state} (sessions_pi_state.state_dir, copied): env's SINTER_PI_STATE, else this process's, else
    %LOCALAPPDATA%/sinter/pi on Windows, else ~/.local/state/sinter/pi. An empty value counts as unset."""
    for source in (env, os.environ):
        value = env_value(source, 'PI_STATE')  # sessions_pi_state.STATE_ENV names it in full
        if value:
            return Path(value)
    local = env.get('LOCALAPPDATA') or os.environ.get('LOCALAPPDATA')
    if platform == 'win32' and local:
        return state_dir(Path(local)) / 'pi'
    return state_dir(Path.home() / '.local' / 'state') / 'pi'


def pi_agent_dir(env: Mapping[str, str], platform: str = sys.platform, cwd: Path | None = None) -> Path:
    """Pi's agent folder, as Pi's getAgentDir finds it (plan R2): PI_CODING_AGENT_DIR (a shell drive path such as
    /c/x made a Windows path on Windows, then a leading `~` expanded), else <home>/.pi/agent. An empty value counts as
    unset. A file:// value: its path (_file_url_path, Node's fileURLToPath). A relative value is Pi's working folder's:
    joined to `cwd`, ValueError without one (T1b-M3: never this process's folder)."""
    home = _home(env, platform)
    given = env.get(AGENT_DIR_ENV)
    if not given:
        return home / '.pi' / 'agent'
    if given[:7].casefold() == 'file://':
        given = _file_url_path(given, platform)
    elif platform == 'win32':
        given = _windows_shell_path(given)
    if given == '~':
        return home
    if given.startswith('~/') or (platform == 'win32' and given.startswith('~\\')):
        return home / given[2:]
    return _absolute(given, platform, cwd, AGENT_DIR_ENV)


def _absolute(given: str, platform: str, cwd: Path | None, name: str) -> Path:
    """`given` rooted (a drive or a leading separator on Windows, a leading / elsewhere): as is; else joined to `cwd`,
    the folder the setting was read in; no `cwd` -> ValueError."""
    rooted = (ntpath.isabs(given) or given[:1] in ('/', BACKSLASH)) if platform == 'win32' else given.startswith('/')
    if rooted:
        return Path(given)
    if cwd is None:
        raise ValueError(f'{name} is relative ({given!r}) and no working folder is known: give a full path')
    return Path(cwd) / given


def _file_url_path(url: str, platform: str) -> str:
    """Node's fileURLToPath: percent-decoded; Windows: file:///C:/x -> C: then x, file://host/share/x -> a UNC path;
    elsewhere file:///x -> /x. ValueError where Node throws: an encoded separator, a host off Windows, no drive."""
    parts = urllib.parse.urlsplit(url)
    host = '' if parts.netloc.casefold() == 'localhost' else parts.netloc
    windows = platform == 'win32'
    if '%2f' in parts.path.casefold() or (windows and '%5c' in parts.path.casefold()):
        raise ValueError(f'{AGENT_DIR_ENV}: an encoded separator in a file URL: {url}')
    path = urllib.parse.unquote(parts.path)
    if not windows:
        if host:
            raise ValueError(f'{AGENT_DIR_ENV}: a file URL with host {host!r}: {url}')
        return path
    if host:
        return BACKSLASH * 2 + host + path.replace('/', BACKSLASH)
    if not _URL_DRIVE.match(path):
        raise ValueError(f'{AGENT_DIR_ENV}: a file URL with no drive: {url}')
    return path[1:].replace('/', BACKSLASH)


def _home(env: Mapping[str, str], platform: str) -> Path:
    """The home Node's os.homedir reads first (USERPROFILE on Windows, HOME elsewhere), then the other, then
    Path.home()."""
    names = ('USERPROFILE', 'HOME') if platform == 'win32' else ('HOME', 'USERPROFILE')
    value = next((env[name] for name in names if env.get(name)), None)
    return Path(value) if value else Path.home()


def _windows_shell_path(path: str) -> str:
    """/c/x, /mnt/c/x, /cygdrive/c/x -> C:\\x; anything else as given (UNC //, a backslash: never)."""
    if not path.startswith('/') or path.startswith('//') or '\\' in path:
        return path
    match = _SHELL_DRIVE_PATH.fullmatch(path)
    if match is None:
        return path
    return match[1].upper() + ':\\' + (match[2] or '').replace('/', '\\')


def state_file(state_folder: Path, row: str) -> Path:
    """A bound row's state file: <pi state>/sessions/<row id>.json (spec D1). A name that is not a row id -> ValueError:
    a value read from elsewhere never becomes a path."""
    if not ROW_ID.fullmatch(row):
        raise ValueError(f'not a row id: {row!r}')
    return state_folder / SESSIONS_FOLDER / f'{row}.json'


def wake_file(row: str, state_folder: Path | None = None) -> Path:
    """A bound Pi row's wake file, beside its state file: <pi state>/sessions/<row id>.wake (spec D4; ruling T4c-a: the
    one source of its path). `state_folder` None: this process's {pi_state} (pi_state_dir). A name that is not a row
    id -> ValueError, as state_file."""
    if not ROW_ID.fullmatch(row):
        raise ValueError(f'not a row id: {row!r}')
    folder = pi_state_dir(os.environ) if state_folder is None else state_folder
    return folder / SESSIONS_FOLDER / f'{row}{WAKE_SUFFIX}'


def scratch_dir(row: str) -> Path:
    """A bound Pi row's scratch folder, <OS temp>/sinter-pi/<row id> (spec D6: write and edit allowed there besides
    its tree). A name that is not a row id -> ValueError, as state_file."""
    if not ROW_ID.fullmatch(row):
        raise ValueError(f'not a row id: {row!r}')
    return Path(tempfile.gettempdir()) / SCRATCH_FOLDER / row


def lock_file(state: Path) -> Path:
    """The state file's lock, beside it (ag_hook's naming)."""
    return state.with_name(state.name + '.lock')


def lock(path: Path, wait: float | None = None) -> bool:
    """Create `path` (O_EXCL) within `wait` seconds (None: LOCK_WAIT_S, the hooks'; sessions.py's writers wait longer);
    a lock older than LOCK_STALE_S was a killed holder's: broken by one contender only (_broken)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    deadline = time.monotonic() + (LOCK_WAIT_S if wait is None else wait)
    while True:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return True
        except (FileExistsError, PermissionError):  # Windows: PermissionError while a delete is pending
            if _stale(path) and _broken(path):
                continue
        except OSError:
            return False
        if time.monotonic() >= deadline:
            return False
        time.sleep(LOCK_POLL_S)


def unlock(path: Path) -> None:
    with contextlib.suppress(OSError):
        path.unlink()


class LockBusy(OSError):
    """locked: the lock was not taken within its wait; the with body did not run."""


@contextlib.contextmanager
def locked(path: Path, wait: float | None = None) -> Iterator[None]:
    """lock(path, wait) around a with block, removed after. Not taken -> LockBusy before the body (T1b-M2: a caller
    never writes unlocked by mistake)."""
    if not lock(path, wait):
        raise LockBusy(f'lock busy: {path}')
    try:
        yield
    finally:
        unlock(path)


def _broken(path: Path) -> bool:
    """Remove a stale lock under its breaker (`<lock>.break`, O_EXCL), only while it is still stale when re-read there:
    two contenders that both saw it stale never both take it, the second finds the first's fresh lock (T1b-M1). A
    breaker past LOCK_STALE_S was a killed contender's: removed, this round still refused. Limit (review M3, accepted):
    that removal is itself check-then-unlink, so with a contender killed inside its breaker and four more racing, one
    may delete a fresh breaker and two may hold the lock once: at worst one lost update (each write stays atomic)."""
    breaker = path.with_name(path.name + BREAK_SUFFIX)
    try:
        os.close(os.open(breaker, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except (FileExistsError, PermissionError):
        if _stale(breaker):
            _removed(breaker)
        return False
    except OSError:
        return False
    try:
        return _stale(path) and _removed(path)
    finally:
        _removed(breaker)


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


def write_atomic(path: Path, data: Mapping[str, object]) -> bool:
    """A temp file of its own (T1b-M1: unique per write, removed on any failure) + os.replace, REPLACE_TRIES tries;
    False when the temp write or every replace failed (the caller's next call writes again). The folder must exist
    (lock made it). Bytes as ag_hook's (text mode: the platform's line ends)."""
    text = json.dumps(dict(data), indent=1) + '\n'
    try:
        handle, name = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=path.parent)
    except OSError:
        return False
    temp = Path(name)
    try:
        with open(handle, 'w', encoding='utf-8') as stream:
            stream.write(text)
    except (OSError, ValueError):  # ValueError: text the encoding refuses
        _removed(temp)
        return False
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(temp, path)
            return True
        except OSError:
            if attempt + 1 < REPLACE_TRIES:
                time.sleep(REPLACE_PAUSE_S)
    with contextlib.suppress(OSError):
        temp.unlink()
    return False


def kept_keys(keys: list[str], pending_keys: set[str]) -> list[str]:
    """At most NOTIFIED_MAX notify keys: every pending one, then the newest of the rest (a key gone stays a while: a
    job started on an earlier day must not come back as new)."""
    keys = list(dict.fromkeys(keys))
    others = [key for key in keys if key not in pending_keys]
    dropped = set(others[:max(0, len(keys) - NOTIFIED_MAX)])
    return [key for key in keys if key not in dropped]


# -- cost (spec D8; R8: sessions_pi_runner counts with these): a Pi session file's spend, entry by entry -------------
COST_READ_MAX = 8 * 1024 * 1024  # bytes parsed per call: a long file is caught up over later calls (hook budget)
SESSION_HEADER_MAX = 65536  # bytes of a session file's first line read (sessions_pi_caller.PI_HEADER_MAX)
UNKNOWN_PROVIDER = 'unknown'  # a cost whose message names no provider (a tool result's subagents)
MODEL_MAX = 80  # T2a-M1: `model` is outside-written text: provider/id, this long at most, of _MODEL_PART only
_MODEL_PART = re.compile(r'[A-Za-z0-9_.:@+-]+')


def usd(value: object) -> float:
    """A cost: Pi's {total, ...} or a subagent's plain number; anything else, negative or not finite -> 0."""
    if isinstance(value, dict):
        value = value.get('total')
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        return 0.0
    return float(value)


def subagent_usages(message: Mapping[str, Any]) -> list[object]:
    """Usage of each subagent result a tool reports (Pi's subagent example: details.results[].usage)."""
    details = message.get('details')
    results = details.get('results') if isinstance(details, dict) else None
    return [result.get('usage') for result in results if isinstance(result, dict)] if isinstance(results, list) else []


def entry_cost(entry: object) -> float:
    """USD one session-file entry adds: an assistant message's usage; a tool result's own usage and its subagents'
    (overstated, never hidden); anything else 0."""
    message = entry.get('message') if isinstance(entry, dict) and entry.get('type') == 'message' else None
    if not isinstance(message, dict) or message.get('role') not in ('assistant', 'toolResult'):
        return 0.0
    usages = [message.get('usage')] + (subagent_usages(message) if message.get('role') == 'toolResult' else [])
    return sum(usd(usage.get('cost')) for usage in usages if isinstance(usage, dict))


def model_text(provider: object, model: object) -> str | None:
    """`provider/model` when both are _MODEL_PART text and the whole is at most MODEL_MAX long; else None."""
    parts = (provider, model)
    if not all(isinstance(part, str) and _MODEL_PART.fullmatch(part) for part in parts):
        return None
    text = f'{provider}/{model}'
    return text if len(text) <= MODEL_MAX else None


def entry_model(entry: object) -> tuple[object, object] | None:
    """(provider, model) an entry names: an assistant message's, a model_change's; None for any other entry."""
    if isinstance(entry, dict) and entry.get('type') == 'model_change':
        return entry.get('provider'), entry.get('modelId')
    message = entry.get('message') if isinstance(entry, dict) and entry.get('type') == 'message' else None
    return (message.get('provider'), message.get('model')) if isinstance(message, dict) \
        and message.get('role') == 'assistant' else None


def cost_update(state: object, file: str | os.PathLike[str], *, zone: tzinfo | None = None,
                seen: Callable[[object], None] | None = None) -> dict[str, Any]:
    """A state's `cost` ({COST_OFFSET, COST_BY_DAY, COST_BY_MONTH_PROVIDER}) after the entries `file` gained since its
    offset: USD by `zone`'s calendar day (None: this machine's) and by month and provider. Only entries not before
    the header's timestamp count (a fork's copied history never twice); a file shorter than the offset, or a damaged
    state -> parsed from 0, totals reset (R2-m9); a last line without its newline waits (m5); COST_READ_MAX bytes a
    call. `seen`: each whole entry parsed. Unreadable file -> the state as read."""
    kept = state if isinstance(state, dict) else {}
    offset = kept.get(COST_OFFSET)
    by_day, by_month = kept.get(COST_BY_DAY), kept.get(COST_BY_MONTH_PROVIDER)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0 or not _amounts(by_day) \
            or not isinstance(by_month, dict) or not all(_amounts(spent) for spent in by_month.values()):
        offset, by_day, by_month = 0, {}, {}
    days = dict(by_day) if isinstance(by_day, dict) else {}  # _amounts checked: the isinstance is for mypy
    months = {month: dict(spent) for month, spent in by_month.items() if isinstance(spent, dict)} \
        if isinstance(by_month, dict) else {}
    try:
        with open(file, 'rb') as stream:
            if os.fstat(stream.fileno()).st_size < offset:
                offset, days, months = 0, {}, {}
            header = _json_line(stream.readline(SESSION_HEADER_MAX))
            start = _moment(header.get('timestamp')) if isinstance(header, dict) else None
            stream.seek(offset)
            read = 0
            while read < COST_READ_MAX:
                line = stream.readline()
                if not line.endswith(b'\n'):
                    break
                read, offset = read + len(line), offset + len(line)
                entry = _json_line(line)
                if seen is not None and isinstance(entry, dict):
                    seen(entry)
                when, spent = _moment(entry.get('timestamp')) if isinstance(entry, dict) else None, entry_cost(entry)
                if when is None or spent <= 0 or (start is not None and when < start):
                    continue
                local = when.astimezone(zone)
                day, month = local.strftime(COST_DAY_FORMAT), local.strftime(COST_MONTH_FORMAT)
                found = entry_model(entry)
                provider = found[0] if found and isinstance(found[0], str) and _MODEL_PART.fullmatch(found[0]) \
                    and len(found[0]) <= MODEL_MAX else UNKNOWN_PROVIDER
                days[day] = days.get(day, 0.0) + spent
                months.setdefault(month, {})[provider] = months.get(month, {}).get(provider, 0.0) + spent
    except OSError:
        pass
    return {COST_OFFSET: offset, COST_BY_DAY: days, COST_BY_MONTH_PROVIDER: months}


def _amounts(found: object) -> bool:
    """A kept total: {key: finite number not below 0}; else damaged (M1: one bad value froze every later idle)."""
    return isinstance(found, dict) and all(not isinstance(value, bool) and isinstance(value, (int, float))
                                           and math.isfinite(value) and value >= 0 for value in found.values())


def _json_line(line: bytes) -> object:
    try:
        return json.loads(line.decode('utf-8'))
    except ValueError:  # UnicodeDecodeError and JSONDecodeError both
        return None


def _moment(text: object) -> datetime | None:
    """A session file's ISO timestamp (Pi: 2026-12-01T10:00:00.000Z), aware; no zone given -> UTC."""
    if not isinstance(text, str):
        return None
    try:
        moment = datetime.fromisoformat(text[:-1] + '+00:00' if text.endswith('Z') else text)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)


# -- the database read: ag_hook's layer, copied (ruling R1: ag_hook keeps its own until j361; parity tested) ---------
SCHEMA_EXPECTED = 18  # sessions_store.SCHEMA_VERSION: another schema -> nothing read
DB_TIMEOUT_S = 0.3  # a writer holding the database past this: nothing read (the hook never waits on it)
DATABASE = Path('.claude') / 'session-roles' / 'sessions.db'  # sessions_base.DATABASE
AG_HARNESS = 'antigravity:'  # sessions_outside.AG.name_prefix: a bound Antigravity row's name starts so
PI_HARNESS = 'pi:'  # sessions_outside_rows.PI_HARNESS
SESSION_ID = re.compile(r'[0-9A-Za-z-]{1,64}')  # sessions_base.SESSION_ID: the coordinator's holder
GRANTED_JOB = re.compile(r'\bj([1-9][0-9]{0,8})\b')  # sessions_go.GRANTED_JOB: the jobs a grant names
_VISIBLE_JOB = "(origin != 'external' OR cleared_at IS NOT NULL)"  # sessions_store._VISIBLE_JOB


class Unreadable(Exception):
    """The database is not the schema this core reads."""


class Binding(NamedTuple):
    name: str  # <harness><role>
    row: int  # sessions.id


@contextlib.contextmanager
def snapshot(db: Path, timeout_s: float = DB_TIMEOUT_S) -> Iterator[sqlite3.Connection]:
    """One read transaction on a read-only connection (`mode=ro`: never creates or writes the file); the schema checked
    first (Unreadable). A hot journal or a writer past `timeout_s` fails the open (sqlite3.Error)."""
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


def binding(db: Path, row: str, harness: str, timeout_s: float = DB_TIMEOUT_S) -> Binding | None:
    """Row `row`'s binding: its sessions row holding a `harness` name (AG_HARNESS, PI_HARNESS); None when unbound or
    the database unreadable."""
    try:
        with snapshot(db, timeout_s) as conn:
            return binding_in(conn, row, harness)
    except (sqlite3.Error, OSError, Unreadable):
        return None


def binding_in(conn: sqlite3.Connection, row: str, harness: str) -> Binding | None:
    found = conn.execute('SELECT id, name FROM sessions WHERE conversation_id = ?', (row,)).fetchone()
    if found is None or not isinstance(found[1], str) or not found[1].startswith(harness):
        return None
    return Binding(found[1], found[0])


def pending_in(conn: sqlite3.Connection, bound: Binding, row: str, now: datetime) -> list[tuple[str, str]]:
    """Notify keys and kinds: `briefing:<name>` (briefing); `message:<outbox id>` per unread message and `job:<id>` per
    open unstarted job (new); at most one `grant:<stamp>:j<id>` (work): the row's grant with clearance left on an open
    day not paused, for the first open unstarted job it clears (its named jobs in order, else the row's oldest).
    Started = a start today under the job's line, as go judges it, or the row's current job."""
    keys = [(f'briefing:{bound.name}', 'briefing')]
    keys += [(f'message:{found[0]}', 'new') for found in conn.execute(
        'SELECT id FROM outbox WHERE to_name = ? AND read_at IS NULL ORDER BY id', (bound.name,))]
    data = coordinator_data(conn)
    found_day = data.get('day')
    day: dict[str, Any] = found_day if isinstance(found_day, dict) else {}
    day_id = day.get('id') if parse_stamp(day.get('id')) is not None else None
    started = {found[0] for found in conn.execute('SELECT task FROM starts WHERE session = ? AND day = ?',
                                                  (bound.row, day_id or ''))}
    jobs = {found[0]: (found[1] or f'j{found[0]}', found[2]) for found in conn.execute(
        f'SELECT id, title, current FROM jobs WHERE owner = ? AND closed_at IS NULL AND {_VISIBLE_JOB} ORDER BY id',
        (bound.row,))}
    unstarted = [number for number, (line, current) in jobs.items() if not current and line not in started]
    keys += [(f'job:{number}', 'new') for number in unstarted]
    if day_id is None or _text(day.get('closed')) or paused(day, now):
        return keys
    grant = grant_of(data, row)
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


def coordinator_data(conn: sqlite3.Connection) -> dict[str, Any]:
    """The coordinator's record ({} when none, damaged, or no valid holder: sessions_coordination._coordinator_from)."""
    found = conn.execute('SELECT data FROM coordinator WHERE only = 1').fetchone()
    try:
        data = json.loads(found[0]) if found is not None else None
    except (TypeError, ValueError):
        return {}
    holder = data.get('holder') if isinstance(data, dict) else None
    return data if isinstance(data, dict) and isinstance(holder, str) and SESSION_ID.fullmatch(holder) else {}


def grant_of(data: Mapping[str, Any], row: str) -> tuple[int, str, str] | None:
    """The grant given to this row's id (count, tasks, granted stamp), as sessions_coordination._grant reads it."""
    grants = data.get('grants')
    item = grants.get(row) if isinstance(grants, dict) else None
    count = item.get('count') if isinstance(item, dict) else None
    if not isinstance(item, dict) or not isinstance(count, int) or isinstance(count, bool) or count < 1:
        return None
    return count, _text(item.get('tasks')), _text(item.get('granted'))


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ''


def parse_stamp(text: object) -> datetime | None:
    if not isinstance(text, str):
        return None
    try:
        return datetime.strptime(text, STAMP_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def paused(day: Mapping[str, Any], now: datetime) -> bool:
    """Go stops on a paused day, so the work line waits for the pause to lapse."""
    until = parse_stamp(day.get('pausedUntil'))
    return until is not None and now < until


# -- the path resolver: moved from pi/guard_pi.py (which imports it) -------------------------------------------------
VERBATIM = BACKSLASH * 2 + '?' + BACKSLASH
VERBATIM_UNC = VERBATIM + 'UNC' + BACKSLASH
ASCII_FOLD = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)
SETTLE_ROUNDS = 6
DEVICE_NAMES = frozenset({'con', 'prn', 'aux', 'nul', 'conin$', 'conout$'})
DEVICE_DIGITS = '0123456789' + chr(0xB9) + chr(0xB2) + chr(0xB3)  # COM1, COM superscript one..three
DRIVE = re.compile('[A-Za-z]:')


class Denied(Exception):
    """A judged refusal; its text goes back to the agent."""


def settle(path: str, windows: bool) -> str:
    """Normalise until a fixed point: a trim can uncover a junction the previous realpath could not see."""
    current = path
    for _ in range(SETTLE_ROUNDS):
        following = _normalise(current, windows)
        if following == current:
            return current
        current = following
    raise Denied('path does not settle to one real path')


def _normalise(path: str, windows: bool) -> str:
    resolved = os.path.realpath(path)
    if windows:
        resolved = _long_name(_trim_names(strip_verbatim(resolved)))
    return resolved


def strip_verbatim(path: str) -> str:
    if path.startswith(VERBATIM_UNC):
        return BACKSLASH * 2 + path[len(VERBATIM_UNC):]
    if path.startswith(VERBATIM):
        return path[len(VERBATIM):]
    return path


def _trim_names(path: str) -> str:
    """Windows opens `name.`, `name `, `name::$DATA` and `name:stream` as `name`: cut each name the same way."""
    drive, rest = os.path.splitdrive(path)
    trimmed = []
    for name in rest.replace('/', BACKSLASH).split(BACKSLASH):
        if name:
            name = name.split(':', 1)[0].rstrip('. ')
            if not name:
                raise Denied('a path name is empty after Windows trims')
        trimmed.append(name)
    return drive + BACKSLASH.join(trimmed)


_get_long_path_name: Callable[[str, Any, int], int] | None = None


def _long_name(path: str) -> str:
    """8.3 names -> long names on the longest existing prefix (GetLongPathNameW)."""
    function = _long_path_function()
    if function is None:
        return path
    import ctypes
    head, tail = path, list[str]()
    while True:
        size = function(head, None, 0)
        if size:
            buffer = ctypes.create_unicode_buffer(size)
            if function(head, buffer, size):
                return os.path.join(buffer.value, *reversed(tail))
        parent, name = os.path.split(head)
        if not name or parent == head:
            return path
        tail.append(name)
        head = parent


def _long_path_function() -> Callable[[str, Any, int], int] | None:
    global _get_long_path_name
    if os.name != 'nt':
        return None
    if _get_long_path_name is None:
        import ctypes
        function = getattr(ctypes, 'windll').kernel32.GetLongPathNameW
        function.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
        function.restype = ctypes.c_uint32
        _get_long_path_name = function
    return _get_long_path_name


def fold(text: str, windows: bool) -> str:
    """ASCII-only case fold: realpath gives the root part its on-disk case; full casefold could merge distinct names."""
    return text.translate(ASCII_FOLD) if windows else text


def names_below(resolved: str, root: str, windows: bool) -> list[str] | None:
    """Names below `root` ([] = the root itself); None when `resolved` is outside it."""
    if fold(resolved, windows) == fold(root, windows):
        return []
    prefix = root if root.endswith(os.sep) else root + os.sep
    if len(resolved) <= len(prefix) or fold(resolved[:len(prefix)], windows) != fold(prefix, windows):
        return None
    return resolved[len(prefix):].split(os.sep)


def protected_component(name: str, names: frozenset[str], short_stems: Iterable[str]) -> bool:
    """`name` is one of `names` (casefolded) by any alias, every platform (macOS folds case too): stream and trailing
    dot/space cut, case and NFKC folds, an 8.3 form `<stem><digits>`."""
    base = name.split(':', 1)[0].rstrip('. ')
    forms = {base.casefold(), base.lower(), base.upper().lower(),
             unicodedata.normalize('NFKC', base).casefold().rstrip('. ')}
    return bool(forms & names) or any(form.startswith(stem) and form[len(stem):].isdigit()
                                      for form in forms for stem in short_stems)


def is_device_name(name: str) -> bool:
    """A Windows device name (CON, NUL, COM1, ...), with any extension, stream or trailing dots and spaces."""
    stem = name.split(':', 1)[0].rstrip('. ').split('.', 1)[0].rstrip(' ').casefold()
    return stem in DEVICE_NAMES or (len(stem) == 4 and stem[:3] in ('com', 'lpt') and stem[3] in DEVICE_DIGITS)


def bad_character(text: str) -> bool:
    """A control, format or non-ASCII space character: Pi rewrites or refuses those."""
    for character in text:
        category = unicodedata.category(character)
        if category[0] == 'C' or (category[0] == 'Z' and character != ' '):
            return True
    return False


def check_drive_names(raw: str) -> None:
    """ntpath reads `x:` at the start of a later name as a drive (`src/x:stream` resolves outside): say so."""
    for name in os.path.splitdrive(strip_verbatim(raw))[1].replace('/', BACKSLASH).split(BACKSLASH):
        if DRIVE.match(name):
            raise Denied(f'{name!r}: a one-letter name before ":" reads as a drive on Windows; name the file plainly')


# -- the write fence (spec D6; owner decision Q4: write and edit only, bash and powershell never judged) ---------------
AG_PROTECTED = ('.claude/', 'CLAUDE.md', '.agents/', '.git/', '.gemini/')  # sessions_ag.PROTECTED
PI_PROTECTED = AG_PROTECTED + ('.pi/', 'AGENTS.md')  # sessions_outside.PI.protected: inside the row's tree
CLAUDE_CONFIG_ENV = 'CLAUDE_CONFIG_DIR'
WRITE_REFUSED = 'Sinter: not written'
WRITE_REASON_MAX = 1000


def write_deny_roots(env: Mapping[str, str], platform: str = sys.platform,
                     cwd: Path | None = None) -> tuple[Path, ...]:
    """Folders a bound Pi row never writes, even under its tree or scratch folder (spec D6): the Claude config folder
    (CLAUDE_CONFIG_DIR, else <home>/.claude), Pi's agent folder, {pi_state}. ValueError when one cannot be found: the
    caller then denies every write."""
    given = env.get(CLAUDE_CONFIG_ENV)
    claude = _absolute(given, platform, cwd, CLAUDE_CONFIG_ENV) if given else _home(env, platform) / '.claude'
    return claude, pi_agent_dir(env, platform, cwd), pi_state_dir(env, platform)


def judge_write(raw: object, cwd: str | os.PathLike[str], tree: str | os.PathLike[str],
                temp_root: str | os.PathLike[str], deny_roots: Iterable[str | os.PathLike[str]],
                deny_names: Iterable[str], *, platform: str = sys.platform) -> tuple[bool, str]:
    """(True, the resolved absolute path to write) or (False, reason) for a bound Pi row's `write`/`edit` of `raw`
    (relative: to `cwd`). Allowed only below `tree` or `temp_root` (its scratch folder); never at or below a deny
    root; inside the tree never a `deny_names` part at any depth. Judged on the resolved path (realpath of the deepest
    existing parent, junctions and symlinks followed, Windows trims and 8.3 names). Doubt or any error -> denied."""
    windows = platform == 'win32'
    try:
        return True, _allowed_write(raw, cwd, tree, temp_root, deny_roots, deny_names, windows,
                                    fold_case=windows or platform == 'darwin')
    except Denied as refusal:
        return False, f'{WRITE_REFUSED}: {refusal}'[:WRITE_REASON_MAX]
    except Exception as error:  # fail closed on anything
        return False, f'{WRITE_REFUSED}: the path could not be judged ({type(error).__name__}: {error})'[
            :WRITE_REASON_MAX]


def _allowed_write(raw: object, cwd: str | os.PathLike[str], tree: str | os.PathLike[str],
                   temp_root: str | os.PathLike[str], deny_roots: Iterable[str | os.PathLike[str]],
                   deny_names: Iterable[str], windows: bool, fold_case: bool) -> str:
    if not isinstance(raw, str) or not raw:
        raise Denied('write and edit need a path')
    _check_session_raw(raw, windows)
    places = {'session folder': os.fspath(cwd), 'tree': os.fspath(tree), 'scratch folder': os.fspath(temp_root)}
    for label, place in places.items():
        if not os.path.isabs(place):
            raise Denied(f'the {label} is not a full path: {place!r}')
    if not os.path.isdir(places['tree']):
        raise Denied(f'your tree is missing: {places["tree"]}')
    joined = os.path.join(places['session folder'], raw)
    tree_root, scratch = settle(places['tree'], windows), settle(places['scratch folder'], windows)
    if windows:  # before realpath: resolving a UNC path connects to its host with the user's credentials
        drive = fold(os.path.splitdrive(strip_verbatim(joined))[0], True)
        given = (places['tree'], places['scratch folder'])  # subst/mapped drive: realpath gives its target (M1)
        drives = {fold(os.path.splitdrive(strip_verbatim(root))[0], True) for root in (*given, tree_root, scratch)}
        if not drive or drive not in drives:
            raise Denied(f'{raw} is on another drive or share: write in {tree_root}')
        check_drive_names(raw)
    resolved = settle(joined, windows)
    for root in deny_roots:
        for form in {settle(os.path.abspath(root), windows), os.path.abspath(root)}:
            if _at_or_below(resolved, form, fold_case):
                raise Denied(f'{resolved} is in {form}, which a Pi session on the board never writes')
    names = {name.rstrip('/') for name in deny_names}
    folded = frozenset(name.casefold() for name in names)
    stems = {name.lstrip('.').split('.')[0].casefold()[:6] + '~' for name in names}
    below = names_below(resolved, tree_root, windows)
    if below is None:
        below = names_below(resolved, scratch, windows)
        if below is None:
            raise Denied(f'{resolved} is outside your tree: write in {tree_root} (scratch files: {scratch})')
    elif any(protected_component(name, folded, stems) for name in below):
        raise Denied(f'protected path {resolved}: inside your tree never change {", ".join(sorted(deny_names))} '
                     '(each a whole path part, at any depth)')
    if not below:
        raise Denied(f'{resolved} is a folder, not a file')
    if windows and any(is_device_name(name) for name in below):
        raise Denied(f'{resolved} names a Windows device')
    if bad_character(resolved):
        raise Denied('the resolved path holds a control, format or non-ASCII space character')
    return resolved


def _at_or_below(resolved: str, root: str, fold_case: bool) -> bool:
    """`resolved` is `root` or below it. fold_case (Windows, macOS: volumes fold case by default; M2): casefold + NFC
    both sides; may merge names a case-sensitive volume keeps apart: more refusals only (fail closed)."""
    if fold_case:
        resolved, root = (unicodedata.normalize('NFC', text.casefold()) for text in (resolved, root))
    prefix = root if root.endswith(os.sep) else root + os.sep
    return resolved == root or resolved.startswith(prefix)


def _check_session_raw(raw: str, windows: bool) -> None:
    """Refuse the forms Pi's normalizePath would rewrite into another path (its @, ~, file: URL, /c/x, unicode
    spaces): what is judged is what Pi opens."""
    if raw[0] in ('@', '~'):
        raise Denied(f'path may not start with {raw[0]!r}: give the path in your tree')
    if raw[:5].casefold() == 'file:':
        raise Denied('path may not be a file: URL: give the path in your tree')
    if windows and raw[0] == '/' and raw[1:2] != '/':
        raise Denied('path may not start with a single / on Windows (Pi reads /c/x as C:/x): give the full path')
    if bad_character(raw):
        raise Denied('path holds a control, format or non-ASCII space character')
