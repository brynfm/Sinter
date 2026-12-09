"""Constants, errors, time stamps, and Claude Code's own records: processes, transcripts, warmth.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import calendar
import contextlib
import dataclasses
import decimal
import enum
import errno
import functools
import json
import mmap
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)

if TYPE_CHECKING:  # annotations only: a run-time import here would be a cycle
    from sessions_files import Status


AGREEMENT = Path('.claude') / 'rules' / 'sessions.md'
FILES_DIR = Path('.claude') / 'session-roles'
ROADMAP_FOLDER = FILES_DIR / 'roadmap'  # here, not sessions_roadmap: that imports sessions_board, which reads these
ROADMAP_DATA_FILE = 'roadmap-data.js'
EXCLUDES = ('/.claude/rules/sessions.md', '/.claude/session-roles/')
COORDINATOR_FILE = '_coordinator.json'  # before the database: imported by its first write
DATABASE = FILES_DIR / store.DB_NAME
# suggest.md's core roles, plus coordinator and project manager. Here (lowest part): merge's file planner reads it;
# merge --suggest and ready use core_role_of (R12).
CORE_ROLE_NAMES = frozenset({'coordinator', 'project manager', 'tests', 'security', 'backup'})
CORE_ROLES = ('coordinator', 'pm', 'tests', 'security', 'backup')  # register --role, ready (j387 R12, R5)
_ROLE_SUFFIX = re.compile(r'(?:^|[\s_-])(pm|project[\s_-]+manager|tests|security|backup)$', re.IGNORECASE)


def core_role_of(name: str | None, role: str = '') -> str:
    """A session's core role: its `register --role` tag, else (untagged, or a tag outside CORE_ROLES: review 4-m1)
    its name's suffix (R12); '' none."""
    if role in CORE_ROLES:
        return role
    found = _ROLE_SUFFIX.search((name or '').strip())
    return '' if found is None else 'pm' if found.group(1).lower().startswith('project') else found.group(1).lower()


def board_page(project: Path) -> Path:
    """R6: the board page; `project` is the board root (workspace style: the folder's)."""
    return project / FILES_DIR / 'dashboard' / 'index.html'


def board_line(project: Path) -> str:
    """R6's board sentence with the page's path: register --coordinator and board --publish print it."""
    return (f'Board = {board_page(project).as_posix()}, written by the coordinator; VS Code shows it in Sinter\'s side '
            'bar, elsewhere open it in a browser; never build another.')


IMPORTED_PREFIX = 'imported-'  # the JSON records moved aside once imported: the rollback's copy (spec 1a)
EVENTS_DIR = 'events'  # the coordinator mod's event files, in FILES_DIR (spec J27, R30)
NOTEBOOK = FILES_DIR / '_coordinator.md'  # coordinator.md "Your notebook"
NOTEBOOK_WORDS = 1_500  # coordinator.md's ceiling: read whole after every /clear and compaction; grew ~200 a day (j266)
NOTEBOOK_PRUNE = 'prune it now (standing choices stay; dated entries over a week old, superseded and finished ones go)'
JOB_ACTIONS = ('done', 'drop', 'current', 'reopen')
UNBUILT = ('spec', 'plan')  # designed, not built: done waits until the plan has run (j115, user 2026-10-15)
HOLD_IDLE_MINUTES = 30  # j78: one held a place 11 h, cleared and idle, while nothing else could start
CLOSE_IDLE_MINUTES = HOLD_IDLE_MINUTES  # j161: idle this long with no work -> the board says it can close
PASSED_OVER_HOURS = 24  # j161 4a: a session with ready work passed over this long goes first in the coordinator's order
INTAKE_STALE_DAYS = 14  # j161 4b: an intake job older than this goes to the user in a triage turn, never dropped alone
TRIAGE_OVER = 10  # j161 4b: a session holding more open jobs than this is triaged (once a day, or +TRIAGE_OVER // 2)
# j161 Part 2: the mod's reopen ask, in FILES_DIR/dashboard beside open-terminal.json (mods/coordinator/hooks/pane.ts
# REOPEN_ASK, REOPEN_FAILED). A fresh ask holds a place until its session registers or this many minutes pass.
REOPEN_WAIT_MINUTES = 10
REOPEN_FILE = 'reopen.json'  # {id, at}: the mod writes, the claude-board extension claims by renaming it to
REOPEN_CLAIMED_FILE = 'reopen.claimed.json'  # R21: same content; holds the place until registered or the wait passes
REOPEN_FAILED_FILE = 'reopen-failed.json'  # {id: local date}: the mod's sessions whose 2nd reopen did not start
# j169: the coordinator opens and closes tabs, the same at the PC and away. Same dashboard folder. The claude-board
# extension writes what it opened and which tab was in use; Python owns every rule on them.
USER_QUIET_MINUTES = 30  # j169 R3: seen this recently = in use; the coordinator never closes it (ruling (2))
SEEN_FILE = 'seen.json'  # {id: ISO}: the tab in front while focused and active, or `sessions.py seen` (j209)
SEEN_KEEP_DAYS = 30  # seen.json entries older than this dropped on write (j209 U1)
FRESH_START_SECONDS = 60  # a state change this soon after its process start = the start (a reload), no finished work
OPENED_FILE = 'opened.json'  # {id: openedAt ms}: the extension's reopens; only such sessions may auto close (D3)
CLOSE_FILE = 'close.json'  # {id, at}: `sessions.py close-ask` writes (D5); the extension that opened that tab claims it
CLOSE_CLAIMED_FILE = 'close.claimed.json'  # the claim: close.json renamed, same content (D7)
ORIGIN_WORDS = {'request': 'your request', 'queued': 'queued', 'log': 'log', 'next': 'next list',
                'external': 'from outside'}  # external: the fallback when the row names no harness (j58)
BOARD_CLOSED_MAX = 50  # the newest closed jobs the board carries, today's among them (spec stage 3: Earlier)
BUSY = 'The sessions database is busy (another write holds it): try again in a moment.'
READ_ONLY = ('{path} is read-only here (the Bash sandbox mounts .claude read-only). Sessions state: run '
             '"sessions.py setup --state-dir .sinter/session-roles" once from your own terminal. Agreement or settings: '
             'run this command there.')  # spec 2026-10-19-sessions-state-outside-claude-design.md
# Where Claude Code's Bash sandbox mounts .claude read-only (CIDE #9), run from the user's own terminal: each writes
# under .claude, or (an issue) is refused by the sandbox's network proxy. check names them.
TERMINAL_ONLY = ('sinter.py install --apply', 'sessions.py setup (--refresh, --coordinator, --state-dir)',
                 'sessions.py space', 'posting a GitHub issue')
SANDBOX_RULE_HEADING = '# Working in a sandboxed Bash'  # Sinter rules/sandbox.md's first line (CIDE #21)
NO_SANDBOX_RULE = ("Sinter's sandbox rules are not in {path}: give the user, for their own terminal, `sinter.py install "
                   '--sandbox --apply` (Sinter rules/sandbox.md: how to run commands in this sandbox)')
DANGLING = ('.claude/session-roles links to {target}, which is missing: restore it, or remove the link to start a new '
            'state folder.')
LSTART_FORMAT = '%a %b %d %H:%M:%S %Y'  # macOS `ps -o lstart`, Claude Code's procStart there (CIDE #12)
PS_SECONDS = 5
NEWER = "This project's sessions database is newer than sessions.py: update Sinter (sinter.py install)."
LOCK_WAIT_SECONDS = 2.0  # the agreement lock's
LOCK_STALE_SECONDS = 30  # a lock this old was left by a write that died: no write holds it that long
PROJECT_PART = '## This project'
COORDINATOR_PART = '## With a coordinator'
SPACES_PART = '## Spaces'
SPACES_INTRO = ('Each session belongs to one space; the board groups them. Grouping only: a space grants no '
                'ownership or\npermission. Change this list only with `sessions.py space`, on the user\'s word.')
SPACE_LINE = re.compile(r'^- \*\*(?P<name>[^*]+)\*\*: (?P<purpose>.+)$')
SPACE_SUBLINE = re.compile(r'^\s+- (?P<key>sessions|folders|former):\s*(?P<items>.*)$', re.IGNORECASE)
AGREEMENT_LOCK_FILE = '_agreement.lock'  # held across every read-modify-write of the agreement
SPACE_NAME_MAX = 40
SPACE_PURPOSE_MAX = 200
SPACE_MEMBER_MAX = 60
RESERVED_SPACES = ('none', 'no space')  # `space move SESSION none`; the board's group for sessions in none
SURVEY_DEPTH = 4  # folders below the project: Work/infra/sub/repo is 3
SURVEY_SKIP = frozenset({'node_modules', '__pycache__', 'venv', 'Binaries', 'Intermediate', 'Saved',
                         'DerivedDataCache'})  # tool and build output: no repository of the user's own
SURVEY_GIT_SECONDS = 60
SURVEY_DAYS = 90
SURVEY_BUSY = 5  # commits in the window that make a folder worth a space's cover
SURVEY_REPO_LINES = 15
SURVEY_SUBFOLDERS = 5
PLAN_DAYS = 30
AGREEMENT_MARK = re.compile(r'^<!-- /sessions agreement for: (.+?) -->$', re.MULTILINE)
NOTE_MAX = 300
LINE_MAX = 200
TEXT_MAX = 8000
STATUS_NEXT_MAX = 5
FORMER_IDS_MAX = 10  # the ids a conversation had before /clear (or adopted) that its session file remembers
NO_DAY_STARTS_MAX = 5  # starts kept while no day is on file: no new day would ever clear them
QUEUE_DONE_MAX = 50  # finished queue ids a session file keeps: the coordinator prunes them at its next write
ASKS_NUDGE = 5  # open questions on the board from which it nudges a review (j385: no cap on waiting asks)
ASKS_WALK = 10  # open questions past which the coordinator offers the user a chat walk-through
ASK_NOW_SLACK = timedelta(minutes=1)  # a turn's question this soon before its session went idle: waiting now
RUN_MAX = 1000  # an ask's command: printable ASCII, typed unrun into a terminal (S13)
QUEUE_ORPHAN_DAYS = 14  # a queue key naming no session file goes once its newest item is this old
DEFAULT_AT_ONCE = 3
PACE_EXTRA_MAX = 2  # j440, the day's pace on: at most this many places more than the day's number, never under one
FORWARD_MIN_HOURS = 1  # j497 D2: the shortest time to a reset the forward rate divides by
SWITCH_WORTH_DAYS = 0.5  # j497 D5: pool days a sooner account must offer before its reset to be worth a switch
DEFAULT_WEEK_DAYS = 5  # the usage budget: a day's share is a fifth of the week (user, 2026-10-14)
LIMIT_PERCENT = 99  # a window this full: its session stops until it resets (j279; the coordinator mod's hold uses 99 too)
WEEK_DAYS = (5, 7, 0)  # its choices: a five- or seven-day week, or off
WINDOW_SLACK = timedelta(hours=1)  # reset times this close name one seven-day window
# An account's default size (relative weekly allowance) by plan. Anthropic publishes no current weekly limit per plan
# (searched 2026-10-20; its July 2025 hour estimates are no longer current), so the plan multipliers stand in. The user's
# week to 2026-10-18 suggested nearer 2:1 than 4:1 for Ultra against Max (then named Max 20x, Max 5x; one
# observation; usage accounts design D4): correct a size per account. Team seats (the user, 2026-10-22): Anthropic's
# "What is the Team plan?" (read 2026-10-22) gives Standard 1.25x and Premium 6.25x Pro's per-session allowance.
PLAN_SIZES = {'pro': 1, 'max': 5, 'ultra': 20, 'teams-standard': 1.25, 'teams-premium': 6.25}
# j74: Anthropic renamed Max 5x -> Max, Max 20x -> Ultra; an old key, stored or typed, reads as its new one.
OLD_PLANS = {'max5x': 'max', 'max20x': 'ultra'}
FIVE_HOUR_PLANS = tuple(plan for plan in PLAN_SIZES if plan != 'ultra')  # Ultra: weekly limits only, no five-hour
AT_ONCE_MAX = 20  # the side bar's limit on what a click may ask for; the total: 1 or more, as `day set --total` (j159)
REQUEST_MAX_AGE = timedelta(minutes=10)  # a side-bar request older than this is deleted unapplied: never late
REQUEST_SKEW = timedelta(minutes=1)  # one stamped further ahead than this is refused: it would never expire
GRANT_MAX = 10
ACTIVE_MINUTES = 10
START_SETTLE_SECONDS = 30  # a state set this soon after the session started is its first, not the user talking
# Warm and cold (spec 2026-10-17): a model request keeps the prompt cache 60 min; a message to a session idle longer
# re-writes its whole context. A cold write this small is cheap, so such a session counts as warm.
WARM_MINUTES = 55
CHEAP_CONTEXT = 50_000
TRANSCRIPT_TAIL = 256 * 1024  # how much of a transcript's end is read for its last request
REQUEST_NEEDLE = b'"usage"'  # a line worth parsing for a request: whatever its spacing or key order
STALE_MINUTES = 30  # a status line this old, with work after it, may be out of date (board truth §4)
STALE_GAP_MINUTES = 5  # work this long past the line: a line left at a task's start, not one written on stopping
# Stuck work (j42 T3, from OpenRig): unclaimed this long -> flagged on the board; STUCK_NEEDS_YOU_TIMES as long -> Needs you.
CLEARED_STUCK_HOURS = 4  # a grant with clearance left: no named job current or moved, no start, no turn
HANDOVER_STUCK_HOURS = 24  # an open handover job, not current, no stage move
WAIT_STUCK_HOURS = 4  # an open `wait --on`, no answer
STUCK_NEEDS_YOU_TIMES = 2
STUCK_ON_WORDS = ('user', 'blocked')  # `status --on`, besides a session's name (board truth §3)
STOP = 3  # go's exit when the session must not start the task
BOARD_LINE_MAX = 120
HERE_PART_MAX = 40  # a doing or stuck text inside a session's own line (`here`)
BOARD_NEXT_MAX = 3
NOT_RUNNING_DAYS = 14
# Claude Code deletes a conversation left unused cleanupPeriodDays (default 30). A session here is a long-lived
# role, so setup keeps conversations this long, in the user's settings. A year, not longer: transcripts hold every
# screenshot and tool output, some 10 GB a month here (user, 2026-10-14).
KEEP_CONVERSATION_DAYS = 365
CLAUDE_DEFAULT_CLEANUP_DAYS = 30
# A subagent's transcript is never reopened and is mostly screenshots: `tidy` deletes it after this many days
# (user, 2026-10-14: "about 30 days"; the coordinator mod's setting can lower it).
SUBAGENT_DAYS = 30
SUBAGENT_FILE = re.compile(r'(agent-[0-9A-Za-z]+)\.(?:jsonl|meta\.json)')
TEMP_MAX_AGE = timedelta(days=1)  # a write stopped part way leaves a .tmp file; no write takes a day
TITLE_NEEDLE = b'"type":"custom-title"'
HIDDEN_KINDS = frozenset({'daemon', 'daemon-worker'})
SESSION_ID = re.compile(r'[0-9A-Za-z-]{1,64}')
SID_SHAPE = '00000000-0000-0000-0000-000000000000'  # a full conversation id, as Claude Code writes one
AG_PREFIX = 'ag-'  # an Antigravity row's conversation_id starts so: its harness, no column of its own
UNKNOWN_ADDRESS = '(unknown: check ListAgents)'
# Two running sessions drew one derived address (folder name + one random byte at each start, Claude Code 2.1.301
# `tu`, while its flag tengu_session_stable_address is off). A /rename typed in a session makes its name its address
# (nameSource "user") until it restarts; a session cannot run /rename itself (CIDE j398).
SHARED_ADDRESS = ('Shared address {address}: {names}. Claude Code draws a session\'s address at random when it starts; '
                  'the rows above give each its own uds: address. For short ones, the user types /rename <its name> '
                  'in each: its name is then its address until it restarts.')
STAMP_FORMAT = '%Y-%m-%dT%H:%M:%SZ'
# Windows creation flags, one place (review C-F17).
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: a console child must not flash a window over a full-screen program
DETACHED_PROCESS = 0x00000008  # no console of its parent's: it outlives the call that started it

# Windows process checks, through kernel32.
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259
ERROR_INVALID_PARAMETER = 87
FILETIME_PER_SECOND = 10_000_000

REPLACE_TRIES = store.REPLACE_TRIES  # defined in sessions_store (the lowest module), which os.replace retries need
REPLACE_PAUSE_SECONDS = store.REPLACE_PAUSE_SECONDS

FALLBACK = ("Could not read Claude Code's session records (an update may have changed them). "
            'Use ListAgents instead; it shows addresses but not roles.')
NOT_SET_UP = 'This project is not set up for /sessions: ask the user to set it up (/sessions setup).'
ROLE_UNREADABLE = ("Could not read Claude Code's session records, so whether this session holds the coordinator role "
                   'cannot be checked: tell the user in one line.')


class RecordsUnavailable(Exception):
    """Claude Code's session records are missing, or none of them can be read."""


class RecordsForeign(RecordsUnavailable):
    """Records can be read and none carries this machine's stamp: the stamp is computed wrongly here."""

    def __init__(self, stamp: str, foreign: int):
        super().__init__(stamp)
        self.stamp, self.foreign = stamp, foreign


class Refusal(Exception):
    """A command that cannot go ahead. The message says why, and what to do instead."""


class WriteFailed(Exception):
    """A file could not be written, for a reason outside the script (a locked file, a full disk). The message
    says so in one line and what changed; the command exits 1, as register does."""


def unwritable_line(error: BaseException) -> str | None:
    """The one line for a write that met a read-only .claude (CIDE #6: the Bash sandbox mounts it so) or a state link
    whose folder is missing; None for anything else. Reads `error`, then each `__cause__`. EACCES outside .claude is
    a real permission problem: None, so its traceback stays."""
    seen: BaseException | None = error
    while seen is not None:
        if isinstance(seen, store.StoreReadOnly):
            return READ_ONLY.format(path=Path(seen.path or DATABASE).as_posix())
        if isinstance(seen, OSError):
            name = _file_named(seen)
            if isinstance(seen, FileExistsError) and name and os.path.islink(name) and not os.path.exists(name):
                return DANGLING.format(target=os.readlink(name))
            if seen.errno == errno.EROFS or (_posix() and seen.errno in (errno.EACCES, errno.EPERM) and name
                                             and '.claude' in Path(name).parts):
                return READ_ONLY.format(path=Path(name or FILES_DIR).as_posix())
        seen = seen.__cause__
    return None


def _posix() -> bool:
    """Not Windows: there a file in use is EACCES too (WinError 32), and no sandbox mounts .claude read-only."""
    return sys.platform != 'win32'


def _file_named(error: OSError) -> str | None:
    """The path an OSError names: None for SQLite's and descriptor writes."""
    name = error.filename
    return os.fsdecode(name) if isinstance(name, (str, bytes, os.PathLike)) else None


class State(enum.Enum):
    RUNNING = 'running'
    UNVERIFIED = 'unverified'  # the process exists, but its start time could not be checked
    GONE = 'gone'


@dataclasses.dataclass(frozen=True)
class Record:
    """One running session, as Claude Code records it in <config root>/sessions/<pid>.json."""
    pid: int
    session_id: str
    address: str | None  # None: the record names no address, and the script never guesses one
    status: str
    waiting_for: str | None
    cwd: str
    kind: str
    proc_start: int | None
    status_updated_at: datetime | None
    pipe: str | None = None  # its messaging socket: `uds:` + this reaches it alone when its address is shared
    started_at: datetime | None = None  # `startedAt`: when this process started (a reload restarts every one)
    out_of_view: bool = False  # this machine's, from another PID namespace (the Bash sandbox): process uncheckable


def config_root(env: Mapping[str, str]) -> Path:
    """Claude Code's config folder: $CLAUDE_CONFIG_DIR, else ~/.claude."""
    value = env.get('CLAUDE_CONFIG_DIR')
    return Path(value) if value else Path.home() / '.claude'


def parse_filetime(value: object) -> int | None:
    """A process start time from a record or a file. Claude Code stores it as a decimal string (a float loses
    digits); on macOS as `ps -o lstart` text, read as whole seconds since the epoch (CIDE #12)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(decimal.Decimal(str(value)))
    except (decimal.InvalidOperation, ValueError, OverflowError):
        return _lstart_seconds(value) if isinstance(value, str) else None


def _lstart_seconds(text: str) -> int | None:
    """`ps -o lstart` text (UTC, C locale) as seconds since the epoch: Claude Code runs ps with TZ=UTC (CIDE #12)."""
    try:
        return calendar.timegm(time.strptime(text.strip(), LSTART_FORMAT))
    except (ValueError, OverflowError):
        return None


def _int_or_none(value: object) -> int | None:
    try:
        return int(str(value))
    except ValueError:
        return None


def _one_line(text: str) -> str:
    """Text a session or a person wrote, as one line: every run of whitespace, line breaks included, is one space.

    A note or a title holding a line break would otherwise print a row of its own in the listing.
    """
    return ' '.join(text.split())


def _epoch_ms(value: object) -> datetime | None:
    """A time Claude Code records as milliseconds since 1970 (`statusUpdatedAt`), or None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return datetime.fromtimestamp(float(value) / 1000, timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime(STAMP_FORMAT)


def _parse_stamp(text: str) -> datetime | None:
    try:
        return datetime.strptime(text, STAMP_FORMAT).replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _parse_moment(text: str | None) -> datetime | None:
    """An ISO 8601 moment with its offset (`Z` or `+01:00`, fractions allowed), as the engine and JavaScript write
    them; None without an offset. Python 3.10's fromisoformat takes no `Z`, hence the swap."""
    if not isinstance(text, str):
        return None
    try:
        moment = datetime.fromisoformat(text[:-1] + '+00:00' if text.endswith('Z') else text)
        return moment.astimezone(timezone.utc) if moment.tzinfo is not None else None
    except (ValueError, OverflowError):  # OverflowError: past datetime's range once in UTC (9999-12-31T23:59-01:00)
        return None


def _read_proc(path: str) -> str:
    return Path(path).read_text(encoding='utf-8', errors='replace')


def machine_stamp(platform: str, hostname: str, read: Callable[[str], str] = _read_proc,
                  readlink: Callable[[str], str] = os.readlink) -> str:
    """This machine's `pidDomain`, computed as Claude Code computes it, prefixed with its build's platform (CIDE #1:
    Windows build 2.1.291 `Tis` writes win32, Linux build 2.1.299 `EDs` linux).

    Windows: win32:<hostname, lower case>. Linux and WSL: linux:<machine id>:<pid namespace>, each part empty
    when unreadable, as Claude Code does. Anything else: the bare platform (macOS darwin: inferred, not observed).
    """
    if platform == 'win32':
        return f'win32:{hostname.lower()}'
    if platform.startswith('linux'):
        machine = namespace = ''
        with contextlib.suppress(OSError):
            machine = read('/etc/machine-id').strip()
        with contextlib.suppress(OSError):
            namespace = readlink('/proc/self/ns/pid')
        return f'linux:{machine}:{namespace}'
    return platform


def this_machine_stamp(root: Path, env: Mapping[str, str], platform: str = sys.platform,
                       hostname: str | None = None) -> tuple[str, str]:
    """This machine's stamp and where it came from. Windows and Linux: computed (observed, CIDE #1). Elsewhere the
    computed one is a guess (macOS never observed), so the `pidDomain` of this session's own record (CLAUDE_PID),
    which Claude Code wrote, wins when there is one (j360)."""
    computed = machine_stamp(platform, socket.gethostname() if hostname is None else hostname)
    if platform == 'win32' or platform.startswith('linux'):
        return computed, 'computed'
    pid = _int_or_none(env.get('CLAUDE_PID'))
    data = _record_data(root / 'sessions' / f'{pid}.json') if pid is not None else None
    domain = data.get('pidDomain') if data is not None and int(data['pid']) == pid else None
    return (domain, "this session's record") if isinstance(domain, str) and domain else (computed, 'computed')


def _out_of_view(domain: str, stamp: str) -> bool:
    """A record from this machine in another PID namespace: same linux:<machine id>, other namespace. The Bash
    sandbox (bubblewrap) gives each command a namespace of its own, so every host record reads so from inside it
    (CIDE #5). An empty machine id (a container's) never matches."""
    mine, theirs = stamp.split(':', 2), domain.split(':', 2)
    return (len(mine) == len(theirs) == 3 and mine[0] == theirs[0] == 'linux' and mine[1] != ''
            and mine[1] == theirs[1])


def _record_data(path: Path) -> dict | None:
    """A record file's contents, or None when it cannot be read as a session record (a pid and a conversation
    id)."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        pid = int(data['pid'])
        session_id = data['sessionId']
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if pid <= 0 or not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
        return None
    return data


def _record_kind(data: dict, stamp: str) -> str:
    """'hidden' for a spare process or a background daemon, 'out of view' for this machine's record from another
    PID namespace, 'foreign' for another machine's record (its `pidDomain` is not this machine's stamp), else
    'listed'."""
    if data.get('spare') is True or data.get('kind') in HIDDEN_KINDS:
        return 'hidden'
    domain = data.get('pidDomain')
    if not isinstance(domain, str) or domain.casefold() == stamp.casefold():
        return 'listed'
    return 'out of view' if _out_of_view(domain, stamp) else 'foreign'


def load_records(root: Path, stamp: str) -> tuple[list[Record], int]:
    """The session records worth listing, and how many record files could not be read.

    Reads only <root>/sessions/*.json: the *.key files beside them are messaging credentials. Skips spare
    processes, daemons, and records carrying another machine's stamp. Raises RecordsUnavailable when the
    folder is missing, or holds records and none can be read; RecordsForeign when records can be read and
    none carries this machine's stamp.
    """
    folder = root / 'sessions'
    if not folder.is_dir():
        raise RecordsUnavailable(str(folder))
    records: list[Record] = []
    readable = unreadable = foreign = 0
    for path in sorted(folder.glob('*.json')):
        data = _record_data(path)
        if data is None:
            unreadable += 1
            continue
        readable += 1
        kind = _record_kind(data, stamp)
        if kind == 'foreign':
            foreign += 1
        if kind not in ('listed', 'out of view'):
            continue
        name, status, waiting = data.get('name'), data.get('status'), data.get('waitingFor')
        records.append(Record(
            pid=int(data['pid']),
            session_id=data['sessionId'],
            address=name if isinstance(name, str) and name else None,
            status=status if isinstance(status, str) and status else 'unknown',
            waiting_for=waiting if isinstance(waiting, str) and waiting else None,
            cwd=data['cwd'] if isinstance(data.get('cwd'), str) else '',
            kind=data['kind'] if isinstance(data.get('kind'), str) else 'interactive',
            proc_start=parse_filetime(data.get('procStart')),
            status_updated_at=_epoch_ms(data.get('statusUpdatedAt')),
            pipe=pipe if isinstance(pipe := data.get('messagingSocketPath'), str) and pipe else None,
            started_at=_epoch_ms(data.get('startedAt')),
            out_of_view=kind == 'out of view',
        ))
    if unreadable and not readable:
        raise RecordsUnavailable(str(folder))
    if foreign and not records:
        raise RecordsForeign(stamp, foreign)
    return records, unreadable


@functools.lru_cache(maxsize=1)
def _kernel32():
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    kernel32.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    return kernel32


def _creation_filetime(kernel32, handle) -> int | None:
    import ctypes
    from ctypes import wintypes
    times = [wintypes.FILETIME() for _ in range(4)]
    if not kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
        return None
    return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime


def _windows_state(pid: int, proc_start: int | None) -> State:
    """Windows reuses process ids, so a live process whose creation time differs from the record's by more
    than a second is a stranger."""
    import ctypes
    from ctypes import wintypes
    kernel32 = _kernel32()
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        # 87: no such process. Anything else (5 is access denied) means it exists but is not ours
        # to open; listing it unverified beats hiding a live session.
        return State.GONE if ctypes.get_last_error() == ERROR_INVALID_PARAMETER else State.UNVERIFIED
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return State.UNVERIFIED
        if code.value != STILL_ACTIVE:
            return State.GONE
        if proc_start is None:
            return State.RUNNING
        created = _creation_filetime(kernel32, handle)
        if created is None:
            return State.UNVERIFIED
        return State.RUNNING if abs(created - proc_start) <= FILETIME_PER_SECOND else State.GONE
    finally:
        kernel32.CloseHandle(handle)


def _stat_fields(text: str) -> tuple[str, str] | None:
    """The state and the start time from a /proc/<pid>/stat line, or None if it cannot be parsed.

    The start time is field 22 (`starttime`). The command name in field 2 can hold spaces and brackets, so the
    fields are counted after the last ')': the first is the state (field 3), the twentieth the start time.
    """
    close = text.rfind(')')
    if close < 0:
        return None
    fields = text[close + 1:].split()
    if len(fields) < 20:
        return None
    return fields[0], fields[19]


def _posix_state(pid: int, alive: State, kill: Callable[[int, int], None] = os.kill) -> State:
    """Whether a process exists, by os.kill(pid, 0), which on POSIX sends no signal.

    Never on Windows: there CPython turns every signal but CTRL_C_EVENT and CTRL_BREAK_EVENT into
    TerminateProcess, so the call would kill the session.
    """
    if sys.platform == 'win32' and kill is os.kill:
        raise RuntimeError('os.kill(pid, 0) terminates the process on Windows')
    try:
        kill(pid, 0)
    except ProcessLookupError:
        return State.GONE
    except OSError:  # PermissionError: it exists, and belongs to another user
        return State.UNVERIFIED
    return alive


def _ps_start(pid: int, run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> int | None:
    """A process's start on macOS, by `ps` in the C locale (English names, as strptime reads them) and in UTC, as
    Claude Code writes procStart."""
    try:
        done = run(['ps', '-o', 'lstart=', '-p', str(pid)], capture_output=True, text=True, timeout=PS_SECONDS,
                   env={**os.environ, 'LC_ALL': 'C', 'TZ': 'UTC'})
    except (OSError, subprocess.SubprocessError):
        return None
    return _lstart_seconds(done.stdout) if done.returncode == 0 and done.stdout.strip() else None


def _darwin_state(pid: int, proc_start: int | None, start_of: Callable[[int], int | None] = _ps_start,
                  kill: Callable[[int, int], None] = os.kill) -> State:
    """macOS records carry the start as whole seconds (CIDE #12): a live pid whose start differs was reused."""
    alive = _posix_state(pid, State.RUNNING, kill)
    if alive is not State.RUNNING or proc_start is None:
        return alive
    started = start_of(pid)
    if started is None:
        return State.UNVERIFIED
    return State.RUNNING if abs(started - proc_start) <= 1 else State.GONE


def _linux_state(pid: int, proc_start: int | None, read: Callable[[str], str] = _read_proc,
                 kill: Callable[[int, int], None] = os.kill) -> State:
    """Linux records carry the start time from /proc (clock ticks since boot), which must match exactly."""
    try:
        text = read(f'/proc/{pid}/stat')
    except FileNotFoundError:
        return State.GONE
    except OSError:  # /proc hidden from this user: existence only
        return _posix_state(pid, State.UNVERIFIED, kill)
    parsed = _stat_fields(text)
    if parsed is None:
        return State.UNVERIFIED
    state, started = parsed
    if state == 'Z':
        return State.GONE
    if proc_start is None:
        return State.RUNNING
    return State.RUNNING if _int_or_none(started) == proc_start else State.GONE


def process_state(pid: int, proc_start: int | None) -> State:
    """Whether the process behind a session record is still that session."""
    if sys.platform == 'win32':
        return _windows_state(pid, proc_start)
    if sys.platform.startswith('linux'):
        return _linux_state(pid, proc_start)
    if sys.platform == 'darwin':
        return _darwin_state(pid, proc_start)
    return _posix_state(pid, State.RUNNING)  # others: existence only, untested


def record_state(record: Record, state_of: Callable[[int, int | None], State] = process_state) -> State:
    """A record's process state by `state_of`; unverified when out of view (CIDE #5): the sandbox sees none of the
    host's processes, and `updatedAt` moves only on a status change, so an idle session's age proves nothing."""
    return State.UNVERIFIED if record.out_of_view else state_of(record.pid, record.proc_start)


def process_creation_time(pid: int) -> int | None:
    """When a process started, in its session record's unit: a FILETIME on Windows, clock ticks since boot on
    Linux. None elsewhere, or when the process cannot be read. `check` and the tests use it."""
    if sys.platform == 'win32':
        kernel32 = _kernel32()
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            return _creation_filetime(kernel32, handle)
        finally:
            kernel32.CloseHandle(handle)
    if sys.platform.startswith('linux'):
        try:
            parsed = _stat_fields(_read_proc(f'/proc/{pid}/stat'))
        except OSError:
            return None
        return _int_or_none(parsed[1]) if parsed else None
    if sys.platform == 'darwin':
        return _ps_start(pid)
    return None


PROCESS_COMMAND_LINE_INFORMATION = 60  # NtQueryInformationProcess's class for the command line, Windows 8.1 on


def _windows_arguments(pid: int) -> list[str] | None:
    import ctypes
    from ctypes import wintypes

    class UnicodeString(ctypes.Structure):
        _fields_ = (('Length', wintypes.USHORT), ('MaximumLength', wintypes.USHORT), ('Buffer', ctypes.c_void_p))

    ntdll = ctypes.WinDLL('ntdll')
    ntdll.NtQueryInformationProcess.restype = wintypes.LONG
    ntdll.NtQueryInformationProcess.argtypes = (wintypes.HANDLE, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG,
                                                ctypes.POINTER(wintypes.ULONG))
    shell32 = ctypes.WinDLL('shell32')
    shell32.CommandLineToArgvW.restype = ctypes.POINTER(ctypes.c_wchar_p)
    shell32.CommandLineToArgvW.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int))
    kernel32 = _kernel32()
    kernel32.LocalFree.restype = ctypes.c_void_p
    kernel32.LocalFree.argtypes = (ctypes.c_void_p,)
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        size = wintypes.ULONG()
        ntdll.NtQueryInformationProcess(handle, PROCESS_COMMAND_LINE_INFORMATION, None, 0, ctypes.byref(size))
        if not size.value:
            return None
        buffer = ctypes.create_string_buffer(size.value)  # a UNICODE_STRING, its text after it in this buffer
        if ntdll.NtQueryInformationProcess(handle, PROCESS_COMMAND_LINE_INFORMATION, buffer, size,
                                           ctypes.byref(size)) != 0:
            return None
        text = UnicodeString.from_buffer(buffer)
        line = ctypes.wstring_at(text.Buffer, text.Length // 2) if text.Buffer else ''
    finally:
        kernel32.CloseHandle(handle)
    count = ctypes.c_int()
    argv = shell32.CommandLineToArgvW(line, ctypes.byref(count))
    if not argv:
        return None
    try:
        return [argv[index] for index in range(count.value)]
    finally:
        kernel32.LocalFree(ctypes.cast(argv, ctypes.c_void_p))


def process_arguments(pid: int) -> list[str] | None:
    """A process's command line as it was started, `argv[0]` first; None when it cannot be read (gone, not ours, or
    a platform not read here)."""
    if sys.platform == 'win32':
        return _windows_arguments(pid)
    if sys.platform.startswith('linux'):
        try:
            with open(f'/proc/{pid}/cmdline', 'rb') as file:
                raw = file.read()
        except OSError:
            return None
        return raw.decode(errors='replace').split('\0')[:-1] or None
    return None


def started_to_print(arguments: list[str]) -> bool:
    """A `claude -p` run: no person at a prompt, whatever its record says. One a session starts inherits the
    session's environment, so its record reads `interactive`, entrypoint `claude-vscode` (j631 live check
    2026-10-27)."""
    return any(word in ('-p', '--print') for word in arguments[1:])


def _same_start(first: int, second: int) -> bool:
    """Two records of one process: a FILETIME may drift by a float's rounding; macOS whole seconds by one; Linux
    ticks match exactly."""
    return abs(first - second) <= {'win32': FILETIME_PER_SECOND, 'darwin': 1}.get(sys.platform, 0)


def find_transcript(root: Path, session_id: str) -> Path | None:
    """The conversation's transcript, found by glob: the project-folder naming is Claude Code's own.

    If two project folders hold it, the most recently written wins.
    """
    if not SESSION_ID.fullmatch(session_id):
        return None
    newest, newest_time = None, -1.0
    for path in (root / 'projects').glob(f'*/{session_id}.jsonl'):
        try:
            modified = path.stat().st_mtime
        except OSError:
            continue  # gone between the glob and the stat
        if path.is_file() and modified > newest_time:
            newest, newest_time = path, modified
    return newest


def read_title(transcript: Path, session_id: str) -> str | None:
    """The conversation's latest name: None if no title line was ever written, '' if the latest cleared it.

    Claude Code re-writes the title line only once per user prompt, so during a long piece of work
    the latest one can be tens of MB from the end (37.2 MB in guns, 2026-10-06). rfind over a memory
    map finds it in milliseconds. Each hit is checked by parsing its whole line: title text quoted
    inside a message is JSON-escaped and cannot match, a title-shaped object nested in another line
    fails the type check, and a line carrying another conversation's id (a fork's parent) is skipped.

    While the file is open (milliseconds), Windows refuses to truncate a mapped file, and Python's open
    handle refuses a rename or delete. That is harmless while Claude Code only appends to transcripts; if
    it ever rewrites them in place, read the tail in chunks instead of mapping the whole file.
    """
    try:
        with open(transcript, 'rb') as handle:
            if os.fstat(handle.fileno()).st_size == 0:
                return None
            with mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as view:
                end = len(view)
                while end > 0:
                    hit = view.rfind(TITLE_NEEDLE, 0, end)
                    if hit < 0:
                        return None
                    start = view.rfind(b'\n', 0, hit) + 1
                    stop = view.find(b'\n', hit)
                    found = _title_in_line(view[start:len(view) if stop < 0 else stop], session_id)
                    if found is not None:
                        return found
                    end = start
                return None
    except (OSError, ValueError):
        return None


def _title_in_line(raw: bytes, session_id: str) -> str | None:
    """The title one line sets ('' when it clears the title), or None when the line is not a title line."""
    try:
        entry = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(entry, dict) or entry.get('type') != 'custom-title':
        return None
    if entry.get('sessionId') != session_id or not isinstance(entry.get('customTitle'), str):
        return None
    return _one_line(entry['customTitle'])


class RequestNotInTail(LookupError):
    """read_last_request: the transcript is longer than its tail and the tail holds no request. The last one, if the
    conversation has one, lies further back (a huge tool result after it), so "none" would be a guess."""


def read_last_request(transcript: Path) -> tuple[datetime, int] | None:
    """The session's newest model request in its transcript's last TRANSCRIPT_TAIL bytes: when it began, and the
    prompt it carried (input + cache read + cache write tokens). A response is a row per content block, all with one
    `message.id`, the last stamped when the response ended; the cache's hour runs from the request, so the time is the
    earliest of those rows (a row with no id stands alone). None: none in a transcript read whole (an empty or new
    conversation), or the newest row's time cannot be read (never an older request's time for it). Raises OSError when
    the file cannot be read, and RequestNotInTail when a longer file's tail holds none.

    Read from the end by rfind, as read_title does. A line the tail cuts at its start, and a line half written (the
    session is appending), fail to parse and are passed over."""
    with open(transcript, 'rb') as handle:
        size = os.fstat(handle.fileno()).st_size
        handle.seek(max(0, size - TRANSCRIPT_TAIL))
        tail = handle.read()
    end = len(tail)
    latest: tuple[int, str | None] | None = None  # the newest request's prompt, and its response's id
    began: datetime | None = None  # the earliest row of that response
    while end > 0:
        hit = tail.rfind(REQUEST_NEEDLE, 0, end)
        if hit < 0:
            break
        start = tail.rfind(b'\n', 0, hit) + 1
        stop = tail.find(b'\n', hit)
        found = _request_in_line(tail[start:len(tail) if stop < 0 else stop])
        end = start
        if found is None:
            continue
        at, context, response = found
        if latest is None:
            if at is None:
                return None
            latest, began = (context, response), at
            if response is None:
                break
        elif response != latest[1]:
            break  # the response before
        elif at is not None and began is not None:
            began = min(began, at)
    if latest is not None and began is not None:
        return began, latest[0]
    if size > TRANSCRIPT_TAIL:
        raise RequestNotInTail
    return None


def _request_in_line(raw: bytes) -> tuple[datetime | None, int, str | None] | None:
    """The row's time, the prompt size and the response id (`message.id`) of the model request one line records; None
    when the line is no request of the session: not an assistant row, a subagent's (its own prompt, not the session's),
    an API error's, or one that carried no tokens."""
    try:
        row = json.loads(raw)
    except ValueError:
        return None
    message = row.get('message') if isinstance(row, dict) else None
    if (not isinstance(row, dict) or row.get('type') != 'assistant' or row.get('isSidechain') is True
            or row.get('isApiErrorMessage') is True or not isinstance(message, dict)
            or message.get('model') == '<synthetic>' or not isinstance(message.get('usage'), dict)):
        return None
    tokens = (message['usage'].get(key) for key in ('input_tokens', 'cache_read_input_tokens',
                                                    'cache_creation_input_tokens'))
    context = sum(count for count in tokens if isinstance(count, int) and not isinstance(count, bool) and count > 0)
    response = message.get('id')
    return (_parse_moment(row.get('timestamp')), context,
            response if isinstance(response, str) and response else None) if context > 0 else None


def warmth(state: str, last_request_at: datetime | None, context_tokens: int | None,
           now: datetime) -> tuple[bool, int | None]:
    """Whether a message to a session would re-write its prompt cache (it is cold), and the whole minutes since its
    last request (None when not known). Only an idle record can be cold: a running turn, a prompt waiting (the
    message lands when the user answers, a write that happens anyway) or a state not known is warm. So is a session
    whose last request is under WARM_MINUTES old, or not known, or whose prompt is under CHEAP_CONTEXT (a cold write
    that small costs little). Any doubt: warm."""
    idle = None if last_request_at is None else max(0, int((now - last_request_at).total_seconds() // 60))
    if idle is None or state != 'idle' or idle < WARM_MINUTES:
        return False, idle
    return (context_tokens is None or context_tokens >= CHEAP_CONTEXT), idle


@dataclasses.dataclass(frozen=True)
class Warmth:
    """A running session's warmth: see `warmth`. `context`: the prompt of its last request, tokens; `last_request_at`:
    when it was made (None: not known)."""
    cold: bool = False
    idle_minutes: int | None = None
    context: int | None = None
    last_request_at: datetime | None = None

    @property
    def warm_until(self) -> datetime | None:
        """When a wake starts to re-write its cache (j290): the last request plus WARM_MINUTES; None: not known."""
        return None if self.last_request_at is None else self.last_request_at + timedelta(minutes=WARM_MINUTES)


def session_warmth(record: Record, transcript: Path | None, now: datetime) -> Warmth:
    """A running session's warmth from its transcript's last request. No transcript, or no request in it (an empty
    tab, a conversation new after /clear): warm. A transcript that cannot be read, or whose tail holds no request
    though the file is longer: the record's last state change stands for the request, unless it was set as the
    process started (a reload restarts every session, and each sets its first state) or is missing: then warm. File
    times say nothing: a reload or a queued line appends with no request."""
    at: datetime | None = None
    context: int | None = None
    if transcript is not None:
        try:
            found = read_last_request(transcript)
        except (OSError, RequestNotInTail):
            changed, started = record.status_updated_at, record.started_at
            settle = timedelta(seconds=START_SETTLE_SECONDS)
            if changed is not None and (started is None or abs(changed - started) > settle):
                at = changed
        else:
            at, context = found if found is not None else (None, None)
    cold, idle = warmth(record.status, at, context, now)
    return Warmth(cold=cold, idle_minutes=idle, context=context, last_request_at=at)


def _home() -> Path | None:
    """The user's home folder, or None when the system cannot say."""
    try:
        return Path.home()
    except (RuntimeError, KeyError, OSError):
        return None


def _real(folder: Path) -> str:
    """A folder's real path, to compare two names for one folder (a link, a drive letter's case)."""
    return os.path.normcase(os.path.realpath(folder))


def _text(value: object) -> str:
    return _one_line(value) if isinstance(value, str) else ''


def _number(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 else None


@dataclasses.dataclass(frozen=True)
class Queued:
    """Work recorded for a session (`queue`), kept in COORDINATOR_FILE: the coordinator's, or filed by another session
    (`sender`, spec 2026-10-17 D3). The session sees it in its backlog and names it by `handle`."""
    id: int
    job: str
    text: str
    queued: str
    sender: Who | None = None  # the session that filed it; None: the coordinator queued it
    external: str | None = None  # j58: cleared outside work, its outside name (no sender)

    @property
    def handle(self) -> str:
        return f'j{self.id}'


def _queued(item: object) -> Queued | None:
    if not isinstance(item, dict) or _number(item.get('id')) is None:
        return None
    text, sender = item.get('text'), item.get('sender')
    filed = (Who(name=_text(sender.get('name')) or sender['id'][:8], session_id=sender['id'])
             if isinstance(sender, dict) and isinstance(sender.get('id'), str) and SESSION_ID.fullmatch(sender['id'])
             else None)
    outside = item.get('external')
    return Queued(id=item['id'], job=_text(item.get('job'))[:LINE_MAX], text=text if isinstance(text, str) else '',
                  queued=_text(item.get('queued')), sender=filed,
                  external=_text(outside) or 'unnamed' if isinstance(outside, str) else None)


def _queue_items(data: Mapping[str, object]) -> dict[str, tuple[str, list[Queued]]]:
    """The queue as COORDINATOR_FILE holds it: session id -> (its name when queued, its items in order)."""
    raw = data.get('queue')
    found: dict[str, tuple[str, list[Queued]]] = {}
    for key, value in (raw.items() if isinstance(raw, dict) else ()):
        if not isinstance(key, str) or not SESSION_ID.fullmatch(key) or not isinstance(value, dict):
            continue
        items = value.get('items') if isinstance(value.get('items'), list) else []
        found[key] = (_text(value.get('name')) or key[:8], [q for q in map(_queued, items) if q is not None])
    return found


@dataclasses.dataclass(frozen=True)
class Who:
    name: str
    session_id: str


def _named(who: Who) -> str:
    """A session as a command's argument, the same in PowerShell and bash: bare, else single-quoted (no expansion in
    either); a name with a quote or a leading dash (argparse would read an option) by the start of its id."""
    if re.fullmatch(r'[\w.][\w.-]*', who.name):
        return who.name
    return f"'{who.name}'" if "'" not in who.name and not who.name.startswith('-') else who.session_id[:8]


def _line(label: str, text: str | None) -> str:
    return _text_line(label, text or '', LINE_MAX)


def _trim_job(job: str | None, text: str) -> tuple[str, str]:
    """`queue`/`backlog add` --job as one line and the text after it. Over LINE_MAX: trimmed to LINE_MAX-1 + '…', said,
    and the whole line heads the text (nothing is lost). Empty: refused."""
    whole = _one_line(job or '')
    if len(whole) <= LINE_MAX:
        return _line('--job', job), text
    print(f'--job trimmed to {LINE_MAX} characters; the whole line is at the top of the text.')
    return whole[:LINE_MAX - 1] + '…', f'{whole}\n\n{text}' if text else whole


def _cut_text(text: str, rest: str) -> str:
    """A handover's text kept to TEXT_MAX characters; `rest` says where the cut part is."""
    if len(text) > TEXT_MAX:
        return text[:TEXT_MAX] + f'\n[cut at {TEXT_MAX} characters: {rest}]'
    return text


def scratch_roots() -> list[str]:
    """Folders whose files a command may delete once it has read them: the system temp folder (Claude Code's
    scratchpad is under it), as named and as its real path (as sessions_tokens_read.project_of)."""
    temp = tempfile.gettempdir()
    return [temp, os.path.realpath(temp)]


def is_scratch_file(path: Path) -> bool:
    """A --text-file written for the call, so deleted after (review B-F1, C-F12, M1): its real path (links
    followed) under a scratch_roots() folder's real path, or its path as named in a project's
    .claude/session-roles/ (a state-dir link's target folder is not matched). The named path never counts for
    temp: a link inside temp to a folder outside it would delete a real file. Any other file is the user's: kept."""
    named, real = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.realpath(path))
    for root in scratch_roots():
        folder = os.path.normcase(os.path.realpath(root)).rstrip(os.sep) + os.sep
        if real.startswith(folder):
            return True
    parts = [os.path.normcase(part) for part in Path(named).parts]
    return any(parts[index:index + 2] == ['.claude', 'session-roles'] for index in range(len(parts) - 1))


def decode_text(data: bytes, source: str) -> str:
    """Text a command reads (--text-file, --project-part, standard input): UTF-16 by its mark (PowerShell 5.1's `>`
    and Out-File), else UTF-8 with or without its mark. Anything else: a one-line refusal, never a traceback
    (review B-F6)."""
    try:
        if data.startswith((b'\xff\xfe', b'\xfe\xff')):
            return data.decode('utf-16')
        return data.decode('utf-8-sig')
    except UnicodeError:
        raise Refusal(f'{source} is not UTF-8 text: write it with the Write tool, in UTF-8.') from None


def read_text_file(path: Path) -> str:
    """A file's text by decode_text, line ends made LF as Path.read_text makes them. OSError passes to the caller."""
    text = decode_text(path.read_bytes(), str(path))
    return text.replace('\r\n', '\n').replace('\r', '\n')


def _text_line(label: str, text: str, most: int) -> str:
    line = _one_line(text)
    if not 1 <= len(line) <= most:
        raise Refusal(f'{label} must be 1-{most} characters on one line; this one is {len(line)}.')
    return line


def _age(stamp: str, now: datetime) -> str:
    """How long ago a stamp was, in its largest whole unit ('under a minute', '12 min', '3 h', '2 d'); '?' when it
    cannot be read."""
    moment = _parse_stamp(stamp)
    if moment is None:
        return '?'
    minutes = max(0, int((now - moment).total_seconds() // 60))
    if minutes < 1:
        return 'under a minute'
    if minutes < 60:
        return f'{minutes} min'
    return f'{minutes // 60} h' if minutes < 48 * 60 else f'{minutes // (24 * 60)} d'


def _clock(stamp: str) -> str:
    moment = _parse_stamp(stamp)
    return moment.astimezone().strftime('%H:%M') if moment is not None else '?'


def _cut(line: str) -> str:
    return line if len(line) <= BOARD_LINE_MAX else line[:BOARD_LINE_MAX - 3] + '...'


def notebook_line(project: Path, at_close: bool = False) -> str | None:
    """The coordinator's prune prompt: on the board only past NOTEBOOK_WORDS; at day close whenever a notebook
    exists. None otherwise, or when it cannot be read."""
    try:
        words = len((project / NOTEBOOK).read_text(encoding='utf-8', errors='replace').split())
    except OSError:
        return None
    if words > NOTEBOOK_WORDS:
        return f'Notebook: {words:,} words, over {NOTEBOOK_WORDS:,}: {NOTEBOOK_PRUNE}.'
    return f'Notebook: {words:,} words (keep it under {NOTEBOOK_WORDS:,}): {NOTEBOOK_PRUNE}.' if at_close else None


def _stuck_kind(status: Status | None) -> str:
    """Who can unstick a stuck line: 'user', 'session' or 'blocked'; '' for none (board truth §3)."""
    if status is None or not status.stuck:
        return ''
    return status.stuck_on if status.stuck_on in STUCK_ON_WORDS else 'session'


JOB_HANDLE = re.compile(r'j([1-9][0-9]{0,8})')
_MERGE_TEXT = 'merged into j'  # no regex special in it: the pattern below takes it as is
MERGE_NOTE = _MERGE_TEXT + '{target}'  # a merge's history note; export reads merged_into back from it (j199 D10)
MERGE_NOTE_PATTERN = re.compile(_MERGE_TEXT + '([1-9][0-9]*)')


def grant_job_ids(tasks: str) -> frozenset[int]:
    """Job ids a grant's `--tasks` text names (`j27`): the next-list hold and the board's `cleared.jobs` (j126)."""
    return frozenset(int(number) for number in re.findall(rf'\b{JOB_HANDLE.pattern}\b', tasks))


def _plural(count: int, word: str) -> str:
    return f'{count} {word}' + ('' if count == 1 else 's')


def _unstuck(status: dict) -> dict:
    """A status line as a file holds it, with its stuck line and that line's kind cleared."""
    return {**{key: value for key, value in status.items() if key not in ('stuckOn', 'stuckJob')}, 'stuck': ''}
