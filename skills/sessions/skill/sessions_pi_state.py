"""Pi workers' machine state (spec D1-D2, j240): the {pi_state} folder, models.json, the ledger, the start lock, run
records under runs/ and their liveness, provider spend, reconcile. Machine-wide (one key, one PC), whichever Claude
config runs. Every function takes the state folder it reads or writes.

Run record keys this module reads: `run`, `job`, `state` (`starting` from claim_run; the runner writes `running`, then
`done|failed|stopped|over-budget`), `claimerPid`, `claimerStart`, `runnerPid`, `runnerStart` (the runner writes its
own), `view` (pid view of the claimer and its runner), `provider`, `model`, `project`, `tier`, `costUsd`.
Ledger lines: `kind` = `start|end|verdict`; end lines carry run, project, model, provider, costUsd, status, reason.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone, tzinfo
from pathlib import Path
from typing import TYPE_CHECKING, Any

from outside_hook_process import pid_view
from sessions_base import REPLACE_PAUSE_SECONDS, REPLACE_TRIES, Refusal, State, process_creation_time, process_state
from sessions_state import env_value, state_dir as resolve_state_dir

if TYPE_CHECKING:
    from sessions_pi_local import LocalProvider

STATE_ENV = 'SINTER_PI_STATE'
TIERS = ('mechanical', 'bounded', 'hard')
NAME = re.compile(r'[a-z0-9-]{1,32}')
PROVIDER_PATTERN = r'[a-z0-9][a-z0-9._-]*'  # one pattern for a model id's provider and a budget's (M2.4)
PROVIDER = re.compile(PROVIDER_PATTERN)
MODEL = re.compile(PROVIDER_PATTERN + r'/[A-Za-z0-9][A-Za-z0-9._:/@-]*')  # Pi's provider/id
THINKING = re.compile(r'[a-z]{1,16}')
JOB = re.compile(r'j[1-9][0-9]*')
RUN = re.compile(r'(j[1-9][0-9]*)-([1-9][0-9]*)')
MODELS_FILE = 'models.json'
LEDGER_FILE = 'ledger.jsonl'
LOCK_FILE = 'start.lock'
MODELS_LOCK_FILE = 'models.lock'
RUNS_FOLDER = 'runs'
ENDED_STATES = ('done', 'failed', 'stopped', 'over-budget')
RUNNER_GONE = 'runner gone'
RUNNER_NEVER_STARTED = 'the runner never started'
PRIVATE_FAILED, PRIVATE_STOPPED = 'worker-failed', 'stopped'  # sessions_pi_private REASONS values (ended_reason)
RUNNER_START_SECONDS = 60  # a launched run whose runner wrote no pid by then failed to start (setup errors go nowhere)
START_WAIT_SECONDS = 5.0  # another pi command starting a run: waited this long, then START_BUSY
MODELS_WAIT_SECONDS = 3.0  # another models.json writer: waited this long, then MODELS_BUSY (holds never probe)
LOCK_PAUSE_SECONDS = 0.05
RELEASE_RETRIES = 40  # x LOCK_PAUSE_SECONDS = 2 s: a waiter's read holds the file open only for a moment
FORCED_POLL_SECONDS = 0.1  # end_run_forced: how often its bounded wait reads the killed run's record
LOCK_EMPTY_SECONDS = 30  # an empty or broken lock or record older than this was left by a process killed writing it
BINARY = getattr(os, 'O_BINARY', 0)  # Windows: no newline translation on os.write
LEDGER_LOCK_AT = 1 << 40  # Windows: the appenders' byte-range lock, past any real data, so readers never meet it
FALLBACK_COMMIT_NAME = 'Pi worker'  # a run's commit identity when its project has no user.name / user.email
FALLBACK_COMMIT_EMAIL = 'pi-worker@localhost'

MODELS_DAMAGED = '{path} cannot be read ({detail}): fix it, or move it aside to start an empty model list.'
MODELS_NOT_SAVED = 'Not saved: {detail}. {path} is unchanged.'
START_BUSY = 'Another pi command is starting a run ({holder}): run again when it ends. Its lock: {path}.'
MODELS_BUSY = 'Another pi command is changing models.json ({holder}): run again when it ends. Its lock: {path}.'

def commit_identity(record: Mapping[str, Any]) -> tuple[str, str]:
    """(name, email) a run's commits carry: its record's commitName / commitEmail, the fallback for a record without."""
    name, email = record.get('commitName'), record.get('commitEmail')
    if isinstance(name, str) and name and isinstance(email, str) and email:
        return name, email
    return FALLBACK_COMMIT_NAME, FALLBACK_COMMIT_EMAIL


_HELD: dict[tuple[str, int], int] = {}  # file locks held, by (path, thread): a nested take in one thread does not wait on itself


def state_dir(env: Mapping[str, str], platform: str = sys.platform) -> Path:
    """{pi_state} (spec D1): env's SINTER_PI_STATE, else this process's, else %LOCALAPPDATA%/sinter/pi on Windows, else
    ~/.local/state/sinter/pi. An empty value counts as unset."""
    for source in (env, os.environ):
        value = env_value(source, 'PI_STATE')  # STATE_ENV names it in full: the runner writes that one
        if value:
            return Path(value)
    local = env.get('LOCALAPPDATA') or os.environ.get('LOCALAPPDATA')
    if platform == 'win32' and local:
        return resolve_state_dir(Path(local)) / 'pi'
    return resolve_state_dir(Path.home() / '.local' / 'state') / 'pi'


# -- models.json ------------------------------------------------------------------------------------

PLAN_PROVIDERS: tuple[str, ...] = ('openai', 'openai-codex')  # j484 D1: providers whose terms allow a plan login
PLAN_ONLY_PROVIDERS: tuple[str, ...] = ('openai-codex',)  # j484 D1: a plan login only; the one source (T2-M3)
BILLINGS = ('key', 'plan')


@dataclass(frozen=True)
class ModelEntry:
    name: str
    model: str
    thinking: str
    tiers: tuple[str, ...]
    at_once: int
    projects: tuple[str, ...]
    notes: str
    billing: str = 'key'  # j484 D1: 'plan' = a ChatGPT plan login; last, so positional constructors keep working

    @property
    def provider(self) -> str:
        return self.model.split('/', 1)[0]


@dataclass(frozen=True)
class Budget:
    """One provider credential's caps (spec D1 Q7); values only from models.json, never a default in code."""
    monthly_usd: float | None
    max_run_usd: float | None
    max_turns: int | None
    max_minutes: int | None
    idle_minutes: int | None
    fix_rounds: int


@dataclass(frozen=True)
class Models:
    entries: dict[str, ModelEntry]
    budgets: dict[str, Budget]
    local: dict[str, LocalProvider] = field(default_factory=dict)  # j272: local-model providers (sessions_pi_local)


USD_KEYS = (('monthlyUsd', 'monthly_usd'), ('maxRunUsd', 'max_run_usd'))
COUNT_KEYS = (('maxTurns', 'max_turns'), ('maxMinutes', 'max_minutes'), ('idleMinutes', 'idle_minutes'))


def _whole(value: object) -> int | None:
    """The value when it is a whole number (a JSON true is not), else None."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _count(value: object, least: int, what: str) -> int:
    whole = _whole(value)
    if whole is None or whole < least:
        raise ValueError(f'{what} {value!r}: a whole number, {least} or more')
    return whole


def _strings(value: object, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise ValueError(f'{what}: a list of names')
    return tuple(value)


def entry_fields(data: object) -> tuple[str, str, str, tuple[str, ...], int, tuple[str, ...], str]:
    """Validate the original fields without constructing a dispatchable entry."""
    if not isinstance(data, dict):
        raise ValueError('an entry is not an object')
    name = data.get('name')
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError(f'name {name!r}: lowercase letters, digits and hyphens, 1 to 32')
    model = data.get('model')
    if not isinstance(model, str) or not MODEL.fullmatch(model):
        raise ValueError(f'{name}: model {model!r}: provider/id, as `pi --list-models` prints it')
    thinking = data.get('thinking')
    if not isinstance(thinking, str) or not THINKING.fullmatch(thinking):
        raise ValueError(f'{name}: thinking {thinking!r}: a Pi thinking level (off, low, medium, high ...)')
    tiers = _strings(data.get('tiers', []), f'{name}: tiers')
    if any(tier not in TIERS for tier in tiers) or len(set(tiers)) != len(tiers):
        raise ValueError(f'{name}: tiers {list(tiers)}: each once, of {", ".join(TIERS)}')
    at_once = _count(data.get('atOnce'), 1, f'{name}: atOnce')
    projects = _strings(data.get('projects', []), f'{name}: projects')
    notes = data.get('notes', '')
    if not isinstance(notes, str):
        raise ValueError(f'{name}: notes: text')
    return name, model, thinking, tuple(tier for tier in TIERS if tier in tiers), at_once, projects, notes


def entry_from(data: object) -> ModelEntry:
    """Only a validated billing choice can form a model entry."""
    fields = entry_fields(data)
    name, model = fields[:2]
    assert isinstance(data, dict)
    billing = data.get('billing', 'key')
    provider = model.split('/', 1)[0]
    if billing not in BILLINGS:
        raise ValueError(f'{name}: billing {billing!r}: one of {", ".join(BILLINGS)}: set "billing" to key or plan')
    if billing == 'plan' and provider not in PLAN_PROVIDERS:
        raise ValueError(f'{name}: billing plan: only for {", ".join(PLAN_PROVIDERS)}: '
                         '--billing key (or "billing": "key" in the file)')
    if provider in PLAN_ONLY_PROVIDERS and billing != 'plan':
        raise ValueError(f'{name}: {provider} signs in with a ChatGPT plan only: '
                         '--billing plan (or "billing": "plan" in the file)')
    return ModelEntry(*fields, billing)


def entry_data(entry: ModelEntry) -> dict[str, Any]:
    data = {'name': entry.name, 'model': entry.model, 'thinking': entry.thinking, 'tiers': list(entry.tiers),
            'atOnce': entry.at_once, 'projects': list(entry.projects), 'notes': entry.notes}
    return {**data, 'billing': 'plan'} if entry.billing == 'plan' else data  # key: unwritten, old files unchanged


def budget_from(provider: object, data: object, local: bool = False, loopback: bool = True) -> Budget:
    """One provider's budget; a missing cap is none, fixRounds is required. ValueError names the bad field. `local`
    (j272 D5): no USD cap (no spend); maxTurns, maxMinutes, idleMinutes required unless not `loopback` (R21)."""
    if not isinstance(provider, str) or not PROVIDER.fullmatch(provider):
        raise ValueError(f'budget {provider!r}: a provider name, lowercase')
    if not isinstance(data, dict):
        raise ValueError(f'budget {provider}: not an object')
    values: dict[str, Any] = {}
    for key, field in USD_KEYS:
        value = data.get(key)
        if local and value is not None:
            raise ValueError(f'budget {provider}: {key}: a local provider has no spend, so no USD cap: leave it out')
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                  or not math.isfinite(value) or value < 0):  # NaN passes every comparison (M2.2)
            raise ValueError(f'budget {provider}: {key} {value!r}: a number of USD, 0 or more, or none')
        values[field] = None if value is None else float(value)
    for key, field in COUNT_KEYS:
        value = data.get(key)
        if local and loopback and value is None:
            raise ValueError(f'budget {provider}: {key}: a local provider needs it (its only caps are counts)')
        values[field] = None if value is None else _count(value, 1, f'budget {provider}: {key}')
    return Budget(fix_rounds=_count(data.get('fixRounds'), 0, f'budget {provider}: fixRounds'), **values)


def budget_data(budget: Budget) -> dict[str, Any]:
    data = {key: getattr(budget, field) for key, field in USD_KEYS + COUNT_KEYS}
    return {**data, 'fixRounds': budget.fix_rounds}


def models_from(data: object) -> Models:
    """A whole models file: {"entries": [...], "budgets": {provider: {...}}}; ValueError on the first bad part."""
    if not isinstance(data, dict):
        raise ValueError('not an object')
    listed, budgets = data.get('entries', []), data.get('budgets', {})
    if not isinstance(listed, list):
        raise ValueError('entries: not a list')
    if not isinstance(budgets, dict):
        raise ValueError('budgets: not an object')
    from sessions_pi_local import local_from, loopback_of  # lazy: that module imports nothing from here
    local = local_from(data.get('local', {}))
    entries: dict[str, ModelEntry] = {}
    for item in listed:
        entry = entry_from(item)
        if entry.name in entries:
            raise ValueError(f'{entry.name}: listed twice')
        if entry.billing == 'plan' and entry.provider in local:
            raise ValueError(f'{entry.name}: {entry.provider} is a local provider: no billing plan, --billing key')
        entries[entry.name] = entry
    return Models(entries, {provider: budget_from(provider, value, provider in local, loopback_of(local, provider))
                            for provider, value in budgets.items()}, local)


def read_models_text(state: Path) -> str:
    """A single snapshot for strict loading and any subsequent display-only diagnosis."""
    try:
        return (state / MODELS_FILE).read_text(encoding='utf-8')
    except FileNotFoundError:
        return '{}'


def parse_models(state: Path, text: str) -> Models:
    try:
        return models_from(json.loads(text))
    except ValueError as error:  # JSON's too
        raise Refusal(MODELS_DAMAGED.format(path=state / MODELS_FILE, detail=error)) from None


def load_models(state: Path) -> Models:
    """Strict operational loader. A damaged budget must never silently drop to none."""
    return parse_models(state, read_models_text(state))


def models_text(state: Path, models: Models) -> str:
    """models.json's text for `models`, read back as load_models reads it: what it would refuse (a USD cap on a local
    provider, I1) -> Refusal(MODELS_NOT_SAVED), so no write ever leaves a file every pi verb refuses."""
    data = {'entries': [entry_data(models.entries[name]) for name in sorted(models.entries)],
            'budgets': {provider: budget_data(models.budgets[provider]) for provider in sorted(models.budgets)}}
    if models.local:
        from sessions_pi_local import local_data  # lazy: that module imports nothing from here
        data['local'] = local_data(models.local)
    text = json.dumps(data, indent=2) + '\n'
    try:
        models_from(json.loads(text))
    except ValueError as error:
        raise Refusal(MODELS_NOT_SAVED.format(detail=error, path=state / MODELS_FILE)) from None
    return text


def save_models(state: Path, models: Models) -> None:
    _write_atomic(state / MODELS_FILE, models_text(state, models))


def _write_atomic(path: Path, text: str, mode: int | None = None) -> None:
    """Whole file by temp + os.replace: a reader sees the old text or the new, never half. `mode` given (a file that
    may hold a secret keeps its protection, I2): the temp is created owner-only and exclusive, then given `mode`
    before the replace; None: the default mode. Windows: a reader holding the file makes the replace fail for a
    moment: retried."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f'{path.name}.{os.getpid()}.tmp')
    if mode is None:
        handle = open(temp, 'w', encoding='utf-8', newline='\n')
    else:
        temp.unlink(missing_ok=True)  # a crashed run's leftover; O_EXCL still refuses one planted after this
        handle = os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | BINARY, 0o600), 'w',
                           encoding='utf-8', newline='\n')
    with handle:
        handle.write(text)
    if mode is not None:
        os.chmod(temp, mode)
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(temp, path)
            return
        except PermissionError:
            if attempt + 1 == REPLACE_TRIES:
                with contextlib.suppress(OSError):
                    temp.unlink()
                raise
            time.sleep(REPLACE_PAUSE_SECONDS)


# -- the ledger -------------------------------------------------------------------------------------


def _stamp(moment: datetime) -> str:
    return moment.isoformat(timespec='seconds')


def append_ledger(state: Path, line: dict[str, Any]) -> None:
    """One JSON line onto ledger.jsonl, `at` (now, UTC) added unless given. A line a killed writer left torn is closed
    first, so this one starts on its own line. One write call, append mode. Windows emulates append by seek + write:
    appenders take a byte-range lock at LEDGER_LOCK_AT first (M2.1; msvcrt retries it 10 s, then OSError)."""
    entry = {**line, 'at': line.get('at') or _stamp(datetime.now(timezone.utc))}
    data = (json.dumps(entry) + '\n').encode('utf-8')
    state.mkdir(parents=True, exist_ok=True)
    handle = os.open(state / LEDGER_FILE, os.O_RDWR | os.O_CREAT | os.O_APPEND | BINARY)
    try:
        if sys.platform == 'win32':
            import msvcrt
            os.lseek(handle, LEDGER_LOCK_AT, os.SEEK_SET)
            msvcrt.locking(handle, msvcrt.LK_LOCK, 1)
        try:
            size = os.fstat(handle).st_size
            if size:
                os.lseek(handle, size - 1, os.SEEK_SET)
                if os.read(handle, 1) != b'\n':
                    data = b'\n' + data
            os.write(handle, data)
        finally:
            if sys.platform == 'win32':
                os.lseek(handle, LEDGER_LOCK_AT, os.SEEK_SET)
                msvcrt.locking(handle, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(handle)


def read_ledger(state: Path) -> list[dict[str, Any]]:
    """Every whole ledger line that is a JSON object, in order; torn or foreign lines skipped."""
    try:
        raw = (state / LEDGER_FILE).read_bytes()
    except FileNotFoundError:
        return []
    lines = []
    for chunk in raw.split(b'\n'):
        try:
            item = json.loads(chunk.decode('utf-8'))
        except ValueError:
            continue
        if isinstance(item, dict):
            lines.append(item)
    return lines


# -- the start lock ---------------------------------------------------------------------------------


def _alive(pid: object, start: object, view: object) -> bool:
    """Whether a stored pid + start still names a running process. Only a sure end counts as ended: a pid from another
    pid view (the Bash sandbox's own namespace) or one this process may not open counts as running."""
    number = _whole(pid)
    if number is None or number <= 0:
        return False
    if isinstance(view, str) and view != pid_view():
        return True
    try:
        return process_state(number, _whole(start)) is not State.GONE
    except OSError:  # ctypes or the OS could not answer
        return True


def _seen(path: Path) -> tuple[bytes, tuple[int, int, int], float] | None:
    """The file's bytes, identity (device, file id, mtime ns) and mtime; None when it is gone."""
    try:
        info = path.stat()
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    return raw, (info.st_dev, info.st_ino, info.st_mtime_ns), info.st_mtime


def _remove_if_same(path: Path, seen: tuple[bytes, tuple[int, int, int], float]) -> None:
    """Remove the lock if it is still the file judged: one another process took over meanwhile is its own."""
    with contextlib.suppress(OSError):
        now = _seen(path)
        if now is not None and now[:2] == seen[:2]:
            os.remove(path)


def _holder(raw: bytes) -> dict[str, Any] | None:
    try:
        data = json.loads(raw.decode('utf-8'))
    except ValueError:
        return None
    if not isinstance(data, dict) or _whole(data.get('pid')) is None or not isinstance(data.get('view'), str):
        return None
    return data


def _busy(path: Path) -> str | None:
    """Who holds the lock, as START_BUSY says it; None after removing a lock its holder left (ended, or empty past
    LOCK_EMPTY_SECONDS) or when it went meanwhile: then the caller tries again at once."""
    try:
        seen = _seen(path)
    except OSError:  # Windows: its holder deleting it this moment
        return 'its lock cannot be read now'
    if seen is None:
        return None
    holder = _holder(seen[0])
    if holder is None:
        if time.time() - seen[2] <= LOCK_EMPTY_SECONDS:
            return 'its lock is being written'
    elif _alive(holder['pid'], holder.get('start'), holder['view']) and not _left_by_this_process(holder, path):
        return f'pid {holder["pid"]}, since {holder.get("time")}'
    _remove_if_same(path, seen)
    return None


def _left_by_this_process(holder: dict[str, Any], path: Path) -> bool:
    """The holder is this process (same pid, start, view) and a release that failed left it: its thread has ended, or
    it is the calling thread with no hold of this path (the caller is in _take, so it did not just make the file)."""
    pid = os.getpid()
    if not (holder.get('pid') == pid and holder.get('view') == pid_view()
            and holder.get('start') == process_creation_time(pid)):
        return False
    thread = holder.get('thread')
    if thread == threading.get_ident():
        return not _HELD.get((os.path.normcase(os.path.abspath(path)), thread))
    return thread not in {live.ident for live in threading.enumerate()}


def _release(path: Path, mine: dict[str, Any]) -> None:
    """Remove the lock while it still holds this thread. Windows refuses the delete while a waiter has it open to
    read: retried RELEASE_RETRIES times LOCK_PAUSE_SECONDS apart, so a waiter never sits out its wait on a free lock."""
    for _ in range(RELEASE_RETRIES):
        try:
            if _holds(path, mine):
                os.remove(path)
            return
        except PermissionError:
            time.sleep(LOCK_PAUSE_SECONDS)
        except OSError:
            return


def _take(path: Path, mine: dict[str, Any], busy_text: str, wait_seconds: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + wait_seconds
    refused = 0  # in a row, with no file there
    while True:
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | BINARY)
            break
        except FileExistsError:
            refused, holder = 0, _busy(path)
        except PermissionError:  # Windows: the last holder's lock still being deleted, and maybe gone since
            refused = 0 if os.path.lexists(path) else refused + 1
            if refused > (RELEASE_RETRIES if sys.platform == 'win32' else 0):
                raise  # the folder itself takes no file
            holder = 'its lock is being removed'
        if holder is None:
            continue
        if not refused and time.monotonic() >= deadline:  # refused: its own count ends it
            raise Refusal(busy_text.format(holder=holder, path=path)) from None
        time.sleep(LOCK_PAUSE_SECONDS)
    try:
        os.write(handle, json.dumps(mine).encode('utf-8'))
    except OSError:
        os.close(handle)
        with contextlib.suppress(OSError):
            os.remove(path)
        raise
    os.close(handle)


def _holds(path: Path, mine: dict[str, Any]) -> bool:
    seen = _seen(path)
    holder = _holder(seen[0]) if seen is not None else None
    return holder is not None and all(holder.get(key) == mine[key] for key in ('pid', 'start', 'view', 'thread'))


@contextlib.contextmanager
def pi_file_lock(path: Path, now: datetime, busy_text: str, wait_seconds: float) -> Iterator[None]:
    """A lock file held for the body: created exclusive, holding pid, process start, pid view, thread and time. Held
    by a live process (or another thread of this one) -> waited `wait_seconds`, then Refusal(busy_text, formatted with
    holder and path); left by one that ended (a reused pid has another start), or by an ended thread of this process
    or this thread outside a hold (its release failed) -> taken over. Nested in the same thread -> no second take.
    Released only while the file still holds this thread; a delete Windows refuses for a moment is retried."""
    key = (os.path.normcase(os.path.abspath(path)), threading.get_ident())
    if _HELD.get(key):
        _HELD[key] += 1
        try:
            yield
        finally:
            _HELD[key] -= 1
        return
    with _one_take(path, now, busy_text, wait_seconds):
        yield


@contextlib.contextmanager
def pid_lock(path: Path, now: datetime, wait: float, busy: str) -> Iterator[None]:
    """pi_file_lock without the nesting: held by this thread too -> waited `wait` seconds, then Refusal(busy, with
    {holder} and {path}), as from any other holder (a second join in one process, j353 I1). No stale age: a holder may
    hold it for minutes."""
    with _one_take(path, now, busy, wait):
        yield


@contextlib.contextmanager
def _one_take(path: Path, now: datetime, busy_text: str, wait_seconds: float) -> Iterator[None]:
    """The lock file taken once for the body; _HELD marks it this thread's, so a take that finds it here waits."""
    key = (os.path.normcase(os.path.abspath(path)), threading.get_ident())
    mine = {'pid': os.getpid(), 'start': process_creation_time(os.getpid()), 'view': pid_view(),
            'thread': threading.get_ident(), 'time': _stamp(now)}
    _take(path, mine, busy_text, wait_seconds)
    _HELD[key] = 1
    try:
        yield
    finally:
        _HELD.pop(key, None)
        _release(path, mine)


@contextlib.contextmanager
def start_lock(state: Path, now: datetime) -> Iterator[None]:
    """{pi_state}/start.lock held for the body (spec D2 p-I2), a pi_file_lock: waited START_WAIT_SECONDS, then
    Refusal(START_BUSY)."""
    with pi_file_lock(state / LOCK_FILE, now, START_BUSY, START_WAIT_SECONDS):
        yield


@contextlib.contextmanager
def models_lock(state: Path, now: datetime) -> Iterator[None]:
    """{pi_state}/models.lock held for a models.json writer's reload + change + save (j423), so no writer saves over
    another's change: waited MODELS_WAIT_SECONDS, then Refusal(MODELS_BUSY). Never held across a probe of Pi or a
    server. Readers take none: the save is atomic."""
    with pi_file_lock(state / MODELS_LOCK_FILE, now, MODELS_BUSY, MODELS_WAIT_SECONDS):
        yield


# -- run records ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RunView:
    run: str
    record: dict[str, Any]
    live: bool


def _record_path(state: Path, run: str) -> Path:
    if not RUN.fullmatch(run):
        raise ValueError(f'not a run id: {run!r}')
    return state / RUNS_FOLDER / f'{run}.json'


def claim_run(state: Path, job: str, record: dict[str, Any]) -> str:
    """The next free run id `<job>-<n>` (spec D2 I4), claimed by exclusive create of runs/<run>.json: two processes
    never get one id. The record starts `starting` with the claimer's pid + start. An id the ledger already names (a
    cleaned run) is never reused: its end line would hide the new run's spend."""
    if not JOB.fullmatch(job):
        raise ValueError(f'not a job: {job!r}')
    folder = state / RUNS_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    used = {line.get('run') for line in read_ledger(state)}
    number = 0
    while True:
        number += 1
        run = f'{job}-{number}'
        if run in used:
            continue
        try:
            handle = os.open(folder / f'{run}.json', os.O_CREAT | os.O_EXCL | os.O_WRONLY | BINARY)
        except FileExistsError:
            continue
        claimed = {**record, 'run': run, 'job': job, 'state': 'starting', 'claimerPid': os.getpid(),
                   'claimerStart': process_creation_time(os.getpid()), 'view': pid_view()}
        try:
            os.write(handle, json.dumps(claimed, indent=2).encode('utf-8'))
        finally:
            os.close(handle)
        return run


def claim_start(state: Path, run: str) -> bool:
    """Exclusive create of runs/<run>.started (M6.1): the runner before its first `running` write, pi run's failure
    path before it writes `failed`. True for the one that made it; the other leaves the record alone."""
    marker = _record_path(state, run).with_suffix('.started')
    try:
        os.close(os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY | BINARY))
    except FileExistsError:
        return False
    return True


def write_record(state: Path, run: str, record: dict[str, Any]) -> None:
    """The whole record, atomically (temp + replace)."""
    _write_atomic(_record_path(state, run), json.dumps(record, indent=2) + '\n')


def _live(record: dict[str, Any]) -> bool:
    """Liveness from pid + start, never from the record's state (spec D2 I4): the runner's once it wrote its pid;
    before that, while `starting`, the claimer's."""
    if 'runnerPid' in record:
        return _alive(record.get('runnerPid'), record.get('runnerStart'), record.get('view'))
    if record.get('state') == 'starting':
        launched = record.get('launchedAt')  # pi run's time.time() at launch: a runner silent past the bound is dead
        if isinstance(launched, (int, float)) and time.time() - launched > RUNNER_START_SECONDS:
            return False
        return _alive(record.get('claimerPid'), record.get('claimerStart'), record.get('view'))
    return False


def read_run(state: Path, run: str) -> RunView | None:
    """One run's record and liveness; None when there is none. A record still empty or broken counts live while
    young (a claimer writing it), then as an ended run with state `unreadable`."""
    result = _run_data(state, run)
    if result is None:
        return None
    record, modified = result
    if record is None:
        return RunView(run, {'run': run, 'state': 'unreadable'}, time.time() - modified <= LOCK_EMPTY_SECONDS)
    return RunView(run, record, _live(record))


def _run_data(state: Path, run: str) -> tuple[dict[str, Any] | None, float] | None:
    """Read the local record only. Dollar accounting needs no process lookup under a project claim."""
    try:
        path = _record_path(state, run)
    except ValueError:
        return None
    for attempt in range(REPLACE_TRIES):
        try:
            raw, modified = path.read_bytes(), path.stat().st_mtime
            break
        except FileNotFoundError:
            return None
        except PermissionError:  # Windows: the runner replacing it this moment
            if attempt + 1 == REPLACE_TRIES:
                raise
            time.sleep(REPLACE_PAUSE_SECONDS)
    try:
        record = json.loads(raw.decode('utf-8'))
    except ValueError:
        record = None
    return (record if isinstance(record, dict) else None), modified


def _run_order(run: str) -> tuple[int, int]:
    found = RUN.fullmatch(run)
    return (int(found.group(1)[1:]), int(found.group(2))) if found else (0, 0)


def _run_names(state: Path) -> list[str]:
    names = [path.stem for path in (state / RUNS_FOLDER).glob('*.json') if RUN.fullmatch(path.stem)]
    return sorted(names, key=_run_order)


def runs(state: Path) -> list[RunView]:
    """Every run record, by job number then run number."""
    views = (read_run(state, run) for run in _run_names(state))
    return [view for view in views if view is not None]


# -- spend ------------------------------------------------------------------------------------------


def _local_zone() -> tzinfo | None:
    """The zone months are counted in: None = this machine's local time (spec D1 M6). Tests fix one."""
    return None


def _month(moment: datetime) -> tuple[int, int]:
    local = moment.astimezone(_local_zone())
    return local.year, local.month


def _month_of(stamp: object) -> tuple[int, int] | None:
    """The local calendar month of a ledger `at`; None when it is not a time (the line is not counted)."""
    if not isinstance(stamp, str):
        return None
    try:
        moment = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    return _month(moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc))


def recorded_cost(data: Mapping[str, Any]) -> float:
    """A missing cost precedes the runner's first update. Never turn a damaged amount into zero spend."""
    value = data.get('costUsd', 0)
    # Compare before converting. A large JSON integer can overflow float() and even math.isfinite().
    if type(value) not in (int, float) or not 0 <= value <= sys.float_info.max:
        raise Refusal('Pi has an invalid recorded cost. Check the run and ledger before continuing.')
    return float(value)


def _ended(lines: list[dict[str, Any]]) -> set[object]:
    return {line.get('run') for line in lines if line.get('kind') == 'end'}


def _first_ends(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each run's first end line: a second one (the runner's fallback past the lock wait, N1) is never counted."""
    seen: set[object] = set()
    firsts = []
    for line in lines:
        if line.get('kind') == 'end' and line.get('run') not in seen:
            seen.add(line.get('run'))
            firsts.append(line)
    return firsts


def provider_spend(state: Path, provider: str, now: datetime, views: list[RunView] | None = None,
                   lines: list[dict[str, Any]] | None = None) -> float:
    """USD spent on a provider's credential this local calendar month (spec D2 p-I3): its ledger end lines dated in
    the month, plus every record of that provider without an end line at its recorded cost: a run killed mid-round
    still counts, and a run spanning the month books at its end. `views` and `lines` (runs(state), read_ledger(state)):
    a caller totalling many providers reads them once."""
    lines = read_ledger(state) if lines is None else lines
    month = _month(now)
    total = sum(recorded_cost(line) for line in _first_ends(lines) if line.get('provider') == provider
                and line.get('billing') != 'plan' and _month_of(line.get('at')) == month)  # j484: plan = no USD
    ended = _ended(lines)
    if views is None:
        records = ((run, result[0]) for run in _run_names(state) if run not in ended
                   and (result := _run_data(state, run)) is not None and result[0] is not None)
    else:
        records = ((view.run, view.record) for view in views)
    return total + sum(recorded_cost(record) for run, record in records if run not in ended
                       and record.get('provider') == provider and record.get('billing') != 'plan')


def ended_reason(record: Mapping[str, Any], reason: str, stop: bool = False) -> str:
    """The reason an end writes: a private record's is a sessions_pi_private REASONS value only (D23), any other text
    mapped (`stop` -> `stopped`, else `worker-failed`); any other record's unchanged."""
    if not record.get('private'):
        return reason
    import sessions_pi_private  # lazy: it imports this module
    if reason in sessions_pi_private.REASONS:
        return reason
    return PRIVATE_STOPPED if stop else PRIVATE_FAILED


def reconcile(state: Path, now: datetime) -> list[str]:
    """End lines for runs whose process is gone and that have none (spec D2 p-I3), under the start lock: status
    `stopped`, reason `runner gone` (private record: ended_reason), at the recorded cost; a record that already says
    how it ended keeps that. The record is marked too. Returns the runs ended here."""
    done: list[str] = []
    with start_lock(state, now):
        ended = _ended(read_ledger(state))
        for view in runs(state):
            if view.run in ended or view.live:
                continue
            record = view.record
            finished = record.get('state') in ENDED_STATES
            unstarted = record.get('state') == 'starting'  # its runner never wrote its pid
            status = record['state'] if finished else 'failed' if unstarted else 'stopped'
            reason = ended_reason(record, record.get('reason', '') if finished else RUNNER_NEVER_STARTED if unstarted
                                  else RUNNER_GONE)
            at = record['ended'] if finished and _month_of(record.get('ended')) is not None else _stamp(now)  # M2.3
            append_ledger(state, {'kind': 'end', 'run': view.run, 'job': record.get('job'),
                                  'project': record.get('project'), 'model': record.get('model'),
                                  'provider': record.get('provider'), 'tier': record.get('tier'),
                                  'costUsd': recorded_cost(record), 'status': status, 'reason': reason, 'at': at,
                                  **({'billing': 'plan'} if record.get('billing') == 'plan' else {})})
            if not finished and record.get('state') != 'unreadable':
                write_record(state, view.run, {**record, 'state': status, 'reason': reason, 'ended': _stamp(now)})
            done.append(view.run)
    return done


def end_run_forced(state: Path, run: str, now: datetime, outcome: str, reason: str, kill: Callable[[int], None],
                   wait_seconds: float, sleep: Callable[[float], None] = time.sleep,
                   monotonic: Callable[[], float] = time.monotonic) -> bool:
    """A run ended by force (`pi stop --force`, the runs on a server `pi local stop` stops): its runner's tree killed
    first, a bounded wait for the run to read as gone, then under the start lock a record still open ends `outcome`
    with `reason`, and reconcile writes its end line. False: still live after `wait_seconds`, nothing written; True
    otherwise, a run already over included."""
    view = read_run(state, run)
    if view is None or not view.live:
        return True
    pid = view.record.get('runnerPid')
    if isinstance(pid, int) and pid > 0:
        kill(pid)
    deadline = monotonic() + wait_seconds
    while (current := read_run(state, run)) is not None and current.live and monotonic() < deadline:
        sleep(FORCED_POLL_SECONDS)
    if current is not None and current.live:
        return False
    with start_lock(state, now):
        if current is not None and current.record.get('state') not in ENDED_STATES:
            write_record(state, run, {**current.record, 'state': outcome,
                                      'reason': ended_reason(current.record, reason, stop=True),
                                      'ended': now.astimezone(timezone.utc).isoformat()})
        reconcile(state, now)
    return True
