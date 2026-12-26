"""Constants, errors, time stamps, and Claude Code's own records: processes.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import dataclasses
import decimal
import errno
import json
import os
import re
import socket
import sys
import tempfile
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

import pid_namespace  # the Bash sandbox rule, stdlib only (shared with role_identity)
from pid_namespace import INITIAL_PID_NAMESPACE, RUNTIME_FD_EXEC, RUNTIME_SHELLS, SANDBOX_PID_ONE  # noqa: F401
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_command_words import command_word, COMMAND_WORD  # noqa: F401 -- leaf; re-exported for the printing sites
from outside_hook_process import (  # noqa: F401 -- the hook's stdlib copy; names re-exported unchanged
    ERROR_INVALID_PARAMETER, FILETIME_PER_SECOND, LSTART_FORMAT, PROCESS_QUERY_LIMITED_INFORMATION, PS, PS_ENV,
    PS_SECONDS, STILL_ACTIVE, State, _creation_filetime, _darwin_state, _int_or_none, _kernel32, _linux_state,
    _lstart_seconds, _posix_state, _ps_start, _read_proc, _stat_fields, _windows_state, process_creation_time,
    process_state)

if TYPE_CHECKING:  # annotations only: a run-time import here would be a cycle
    from sessions_files import Status


AGREEMENT = Path('.claude') / 'rules' / 'sessions.md'
FILES_DIR = Path('.claude') / 'session-roles'
ROADMAP_FOLDER = FILES_DIR / 'roadmap'  # here, not sessions_roadmap: that imports sessions_board, which reads these
ROADMAP_DATA_FILE = 'roadmap-data.js'
EXCLUDES = ('/.claude/rules/sessions.md', '/.claude/session-roles/')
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


EVENTS_DIR = 'events'  # the coordinator mod's event files, in FILES_DIR (spec J27, R30)
NOTEBOOK = FILES_DIR / '_coordinator.md'  # coordinator.md "Your notebook"
NOTEBOOK_WORDS = 1_500  # coordinator.md's ceiling: read whole after every /clear and compaction; grew ~200 a day (j266)
NOTEBOOK_PRUNE = 'prune it now (standing choices stay; dated entries over a week old, superseded and finished ones go)'
JOB_ACTIONS = ('done', 'drop', 'current', 'reopen', 'keep')
UNBUILT = ('spec', 'plan')  # designed, not built: done waits until the plan has run (j115, user 2026-10-15)
HOLD_IDLE_MINUTES = 30  # j78: one held a place 11 h, cleared and idle, while nothing else could start
CLOSE_IDLE_MINUTES = HOLD_IDLE_MINUTES  # j161: idle this long with no work -> the board says it can close
BACKGROUND_BUSY_MINUTES = 120  # j291: idle on its own background run holds a session busy this long at most; j791:
# keep >= testing_turn.QUEUE_MINUTES + longest job run, else a queued run reads idle mid-run and gets new work
BACKGROUND_ENDED_MINUTES = 15  # j475: an ended background task's line stays on the board this long
STOP_SLACK_SECONDS = 60  # j291: Stop hook save vs the record's idle stamp, either first; > every Stop timeout
PASSED_OVER_HOURS = 24  # j161 4a: a session with ready work passed over this long goes first in the coordinator's order
TRIAGE_DUE_DAYS = 7  # j478 T, owner 2026-12-12: a session reads and triages its own list about weekly; replaces
# j161 4b's count rule (TRIAGE_OVER, retired): a big list is not a stale one, a small one can be
UNTOUCHED_DAYS = 30  # j478 B, owner 2026-12-12: a month untouched, intake, never started = no live discussion holds it
KEPT_QUIET_DAYS = 90  # j478 B, owner 2026-12-12: a job the owner kept as still valid is not tagged again for 3 months
# j478 F1, owner Q7 2026-12-12 (asked for a proposal; coordinator's two weeks, decision d192): the coordinator acts on
# another session's job only when that session's last activity is older than this; a closer one decides for itself
CLOSED_LONG_DAYS = 14
NOTE_PREVIEW = 300  # j478 P1: `notes` prints this much of each note's text, enough to judge it; `note n<id>`: whole
NOTES_READ_SHOWN = 50  # j478 P1: `notes --all` adds this many read notes, newest first: the recent past, not all
NOTES_CLOSED_DAYS = 1  # j478 P1: a closed session's note unread this long goes to the coordinator's needs list
REFUSED_SHOWN_HOURS = 24  # j478: a refused unlabelled message stays on the coordinator's board this long, never silent
# j161 Part 2: the mod's reopen ask, in FILES_DIR/dashboard beside open-terminal.json (mods/coordinator/hooks/pane.ts
# REOPEN_ASK, REOPEN_FAILED). A fresh ask holds a place until its session registers or this many minutes pass.
REOPEN_WAIT_MINUTES = 10
REOPEN_FILE = 'reopen.json'  # {id, at}: the mod writes, the claude-board extension claims by renaming it to
REOPEN_CLAIMED_FILE = 'reopen.claimed.json'  # R21: the ask as claimed; holds the place until registered or the wait passes
REOPEN_REFUSED_FILE = 'reopen.refused.json'  # j427: {id, at, refused, refusedAt}: why the claimed ask (id, at) did not start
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
# A rollback leaves a newer store too: both ways out, as role_fence.STORE_NEWER names them.
NEWER = ("This project's sessions database is newer than sessions.py: install Sinter again, or after a rollback: "
         'python sinter.py restore-stores (writes since the upgrade go to an aside copy).')
LOCK_WAIT_SECONDS = 2.0  # the agreement lock's
LOCK_GONE_TRIES = 5  # Windows, no lock file there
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
CUT_REST = "the rest is in the sender's conversation"  # _cut_text's `rest` for a queued job's or a note's text
STATUS_NEXT_MAX = 5
FORMER_IDS_MAX = 10  # the ids a conversation had before /clear (or adopted) that its session file remembers
NO_DAY_STARTS_MAX = 5  # starts kept while no day is on file: no new day would ever clear them
QUEUE_DONE_MAX = 50  # finished queue ids a session file keeps: the coordinator prunes them at its next write
ASKS_NUDGE = 5  # open questions on the board from which it nudges a review (j385: no cap on waiting asks)
ASKS_WALK = 10  # open questions past which the coordinator offers the user a chat walk-through
ASK_NOW_SLACK = timedelta(minutes=1)  # a turn's question this soon before its session went idle: waiting now
RUN_MAX = 1000  # an ask's command: printable ASCII, typed unrun into a terminal (S13)
QUEUE_ORPHAN_DAYS = 14  # a key naming no session file leaves the saved queue at this age; its jobs stay open (W)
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
# j707: plans `account tool <tool> --plan` takes; checked 2026-12-18 against the vendors' plan pages (prolite: seen in
# Codex's own data). A read plan outside the list is shown as read; only a typed plan is checked. No size: no pace.
TOOL_PLANS = {'codex': ('free', 'go', 'plus', 'prolite', 'pro', 'business', 'enterprise', 'edu'),
              'antigravity': ('free', 'plus', 'pro', 'ultra')}
OTHER_TOOL_NEAR_PERCENT = 85  # a Codex window this full: a near notice, indication only (own value: never a hold)
OTHER_TOOL_FILES = 20  # the newest Codex chat files read for usage per board build
AT_ONCE_MAX = 20  # the side bar's limit on what a click may ask for; the total: 1 or more, as `day set --total` (j159)
REQUEST_MAX_AGE = timedelta(minutes=10)  # a side-bar request older than this is deleted unapplied: never late
REQUEST_SKEW = timedelta(minutes=1)  # one stamped further ahead than this is refused: it would never expire
GRANT_MAX = 10
ACTIVE_MINUTES = 10
RELAY_LOG_HOURS = 48  # a relayed answer's board line outlives this once seen (j377 G10)
RELAY_BOARD_LINES = 10  # the text board's relayed answers: the newest this many, the rest counted (board --json: all)
DECIDED_BOARD_LINES = 10  # the same for what the coordinator decided for the user, counted apart
# Warm and cold (spec 2026-10-17): a model request keeps the prompt cache 60 min; a message to a session idle longer
# re-writes its whole context. A cold write this small is cheap, so such a session counts as warm.
WARM_MINUTES = 55
QUIET_MINUTES = 60  # a turn with no step this long may hang: a tool call ends within 10 min, an answer sooner
CHEAP_CONTEXT = 50_000
STALE_MINUTES = 30  # a status line this old, with work after it, may be out of date (board truth §4)
STALE_GAP_MINUTES = 5  # work this long past the line: a line left at a task's start, not one written on stopping
# Stuck work (j42 T3, from OpenRig): unclaimed this long -> flagged on the board; STUCK_OVERDUE_TIMES as long ->
# overdue: the coordinator's to take back or drop, never a Needs you item (j649).
CLEARED_STUCK_HOURS = 4  # a grant with clearance left: no named job current or moved, no start, no turn
HANDOVER_STUCK_HOURS = 24  # an open handover job, not current, no stage move
WAIT_STUCK_HOURS = 4  # an open `wait --on`, no answer
STUCK_OVERDUE_TIMES = 2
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
HIDDEN_KINDS = frozenset({'daemon', 'daemon-worker'})
SESSION_ID = re.compile(r'[0-9A-Za-z-]{1,64}')
CODEX_CHAT_ID = re.compile(r'codex-[0-9a-f]{8}')  # a Codex chat's id everywhere: sessions_msg_store.mint_codex_id's
SHELF_PREFIX = 'role-'  # a role's shelf row (sessions_role_work): conversation id role-<name>, no chat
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


def has_record(folder: Path) -> bool:
    """Whether config folder `folder` holds an install record: `sinter`'s, or an old install's in `cide` until the state
    move marked it left. Unreadable, or a link whose target is away -> OSError: never read as "no record", which would
    move the root."""
    def there(*parts: str) -> bool:
        try:
            os.stat(folder.joinpath(*parts))
        except (FileNotFoundError, NotADirectoryError):
            return False
        return True

    if there('sinter', 'installed.json') or (there('cide', 'installed.json') and not there('sinter', '.migrated')):
        return True
    if os.path.lexists(folder) and not os.path.exists(folder):
        raise OSError(f'{folder} is a link whose target cannot be reached')
    return False


def account_folders(home: Path) -> list[Path]:
    """Each account's `.claude-<name>` in the home folder with a record, by name. Lists it; unreadable -> OSError."""
    names = sorted(name for name in os.listdir(home) if os.path.normcase(name).startswith('.claude-'))
    return [home / name for name in names if has_record(home / name)]


def own_root(home: Path) -> Path | None:
    """Home's `.sinter` when Sinter is recorded there and in no Claude folder, else None."""
    own = home / '.sinter'
    return own if config_root({}, home) == own else None


def config_root(env: Mapping[str, str], home: Path | None = None) -> Path:
    """The folder Sinter works from: CLAUDE_CONFIG_DIR; home's `.sinter` when only it has a record; else home's
    `.claude`, also when an account's `.claude-<name>` has a record (it may be a hand copy: never picked here) or a
    folder is unreadable. Copied into every script that runs alone (source: sinterlib/roots.py);
    tests/test_sinter_data_dir.py keeps the copies equal."""
    value = env.get('CLAUDE_CONFIG_DIR')
    if value is None and os.name == 'nt' and env is not os.environ:  # a plain dict may hold the name in another case
        value = next((found for name, found in env.items() if name.upper() == 'CLAUDE_CONFIG_DIR'), None)
    if value:
        return Path(value)
    home = Path.home() if home is None else home
    claude, own = home / '.claude', home / '.sinter'
    try:  # the home folder is listed last: only a machine with an own record pays for it
        alone = not has_record(claude) and has_record(own) and not account_folders(home)
    except OSError:
        return claude
    return own if alone else claude


def read_settings(root: Path) -> tuple[Path, dict | None, str | None]:
    """The user's Claude Code settings: (path, settings, None), {} for no file; (path, None, problem) when unreadable."""
    path = root / 'settings.json'
    if not path.exists():
        return path, {}, None
    try:
        settings = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        return path, None, str(error)
    return (path, settings, None) if isinstance(settings, dict) else (path, None, 'not a JSON object')


def parse_filetime(value: object) -> int | None:
    """A process start time from a record or a file. Claude Code stores it as a decimal string (a float loses
    digits); on macOS as `ps -o lstart` text, read as whole seconds since the epoch (CIDE #12)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(decimal.Decimal(str(value)))
    except (decimal.InvalidOperation, ValueError, OverflowError):
        return _lstart_seconds(value) if isinstance(value, str) else None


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


def is_this_machine(kept: str, stamp: str) -> bool:
    """Whether a stamp kept in a store was made on this machine: the same one, or _out_of_view's other PID namespace. One
    of linux with no machine id (a container's) names no machine, not even its own."""
    return _out_of_view(kept, stamp) or kept.casefold() == stamp.casefold() and not stamp.startswith('linux::')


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


def _pid_one_comm(read: Callable[[str], str] = _read_proc) -> str | None:
    """The name of pid 1 in this process's PID namespace (/proc/1/comm); None when unreadable."""
    try:
        return read('/proc/1/comm').strip()
    except (OSError, ValueError):
        return None


PID_ONE_COMM: Callable[[], str | None] = _pid_one_comm  # test seam: read as sessions_base.PID_ONE_COMM




def _pid_one_argv(read: Callable[[str], str] = _read_proc) -> list[str] | None:
    """pid 1's argv in this PID namespace (/proc/1/cmdline, NUL-separated); None when unreadable."""
    try:
        return read('/proc/1/cmdline').rstrip('\0').split('\0')
    except (OSError, ValueError):
        return None


def _sandbox_runtime_set(environ: Mapping[str, str] = os.environ) -> bool:
    return environ.get('SANDBOX_RUNTIME') == '1'


PID_ONE_ARGV: Callable[[], list[str] | None] = _pid_one_argv  # test seam: read as sessions_base.PID_ONE_ARGV
SANDBOX_RUNTIME_SET: Callable[[], bool] = _sandbox_runtime_set  # test seam: never the runner's own env


def pid_one_shown() -> str:
    """pid 1 as `check` names it: its comm, plus its first three argv words when the comm is an fd number (the
    runtime's fd exec), so a misread is legible."""
    comm = PID_ONE_COMM()
    if comm is None:
        return 'unreadable'
    argv = PID_ONE_ARGV() if comm.isdigit() else None
    return f'{comm} ({" ".join(argv[:3])})' if argv else comm


def _runtime_pid_one() -> bool:
    """pid_namespace.runtime_pid_one by this module's seams."""
    return pid_namespace.runtime_pid_one(PID_ONE_ARGV(), SANDBOX_RUNTIME_SET())


def _live_nested(platform: str = sys.platform, levels: Callable[[], int] | None = None,
                 readlink: Callable[[str], str] = os.readlink,
                 pid_one: Callable[[], str | None] | None = None) -> bool:
    """This process runs in the Bash sandbox's own PID namespace, read live from the kernel, never from a record:
    below the kernel's first namespace AND that namespace's pid 1 is bubblewrap or the sandbox runtime's fd exec
    (_runtime_pid_one). A container, devcontainer or WSL2 session (pid 1 init, systemd, docker-init, a shell) is not
    nested: its own records are in view, so an out-of-view one there is crafted. Not Linux, or unreadable -> False.
    `levels` None = sessions_process_chain._ns_levels; `pid_one` None = PID_ONE_COMM. The rule: pid_namespace."""
    if levels is None:
        import sessions_process_chain  # at call time: it imports this module
        levels = sessions_process_chain._ns_levels
    return pid_namespace.live_nested(platform, levels, readlink, pid_one or PID_ONE_COMM, PID_ONE_ARGV,
                                     SANDBOX_RUNTIME_SET)


_nested_seen: list[bool] = []  # _live_nested once per run: a process keeps its PID namespace


def _nested_once() -> bool:
    if not _nested_seen:
        _nested_seen.append(_live_nested())
    return _nested_seen[0]


PID_NAMESPACE_NESTED: Callable[[], bool] = _nested_once  # test seam: read as sessions_base.PID_NAMESPACE_NESTED


def process_out_of_view(record: Record) -> bool:
    """The one rule for "this record's process cannot be checked from here": this process really runs in a nested PID
    namespace (live kernel read; a record's pidDomain is writable by any same-user process, so never enough alone)
    and the record is this machine's from another namespace (the Bash sandbox, CIDE #5). Another machine's record is
    never loaded, so never matches. Accepted risk: a process that makes its own PID namespace (its pid 1 bwrap, a
    fake one named bwrap, or an imitation of the runtime's fd exec with SANDBOX_RUNTIME=1) and forges CLAUDE_PID gets
    env identity, as the sandbox does; nothing stronger is provable from inside a namespace."""
    return record.out_of_view and PID_NAMESPACE_NESTED()


def record_state(record: Record, state_of: Callable[[int, int | None], State] = process_state) -> State:
    """A record's process state by `state_of`; unverified when out of view (CIDE #5): the sandbox sees none of the
    host's processes, and `updatedAt` moves only on a status change, so an idle session's age proves nothing."""
    return State.UNVERIFIED if process_out_of_view(record) else state_of(record.pid, record.proc_start)


def _same_start(first: int, second: int) -> bool:
    """Two records of one process: a FILETIME may drift by a float's rounding; macOS whole seconds by one; Linux
    ticks match exactly."""
    return abs(first - second) <= {'win32': FILETIME_PER_SECOND, 'darwin': 1}.get(sys.platform, 0)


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
    """Work recorded for a session (`queue`), kept in the coordinator's record: the coordinator's, or filed by another session
    (`sender`, spec 2026-10-17 D3). The session sees it in its backlog and names it by `handle`."""
    id: int
    job: str
    text: str
    queued: str
    sender: Who | None = None  # the session that filed it; None: the coordinator queued it
    external: str | None = None  # j58: cleared outside work, its outside name (no sender)
    by: str | None = None  # the coordinator's chat id where it queued this from outside Claude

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
                  external=_text(outside) or 'unnamed' if isinstance(outside, str) else None,
                  by=by if isinstance(by := item.get('by'), str) and CODEX_CHAT_ID.fullmatch(by) else None)


def _queue_items(data: Mapping[str, object]) -> dict[str, tuple[str, list[Queued]]]:
    """The queue as the coordinator's record holds it: session id -> (its name when queued, its items in order)."""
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
    role: str = ''  # set where a role's name was given and the role answered: the role and who holds it, for output

    @property
    def shown(self) -> str:
        return self.role or self.name


def _named(who: Who) -> str:
    """A session as a command's argument: bare name, else its whole id (no pool here for a shorter safe key)."""
    return command_word(who.name, who.session_id)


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
# Admin history notes (j478 B: never restart a job's untouched clock, sessions_tagged.ADMIN_NOTES). The store's own
# writers' are defined in sessions_store (it cannot import this module) and named here; the rest defined here.
NEW_NOTE, MOVED_TO, MOVED_NOTE, QUEUED_TO = store.NEW_NOTE, store.MOVED_TO, store.MOVED_NOTE, store.QUEUED_TO
CLEARED_NOTE, STAGE_2_NOTE, CURRENT_NOTE = store.CLEARED_NOTE, store.STAGE_2_NOTE, store.CURRENT_NOTE
MERGE_MOVED = 'moved from {source} (merge)'  # a job from a merged database (sessions_merge_fold), by 'command'
MOVE_NOTE = 'moved from {source} to {target}'  # a job moved between sessions (j478 F2)
MOVED_ORIGIN = ' (was {origin})'  # after MOVE_NOTE: a next or handover job moved becomes queued
RETITLED = 'retitled from "{old}"'  # activity, never admin (sessions_tagged.ADMIN_NOTES): an edit is work on it
LINK_PROJECT = 'project {old} -> {new}'  # `job --project`: the parts of a link change (_link_change), joined ', '
LINK_PHASE = 'phase {old} -> {new}'
LINK_PHASE_SET = 'phase {phase}'
LINK_BY = '{change} by {who}'
KEPT_NOTE = 'kept: {why}'  # `job jN keep`: activity, quiet KEPT_QUIET_DAYS (not admin)
TRIAGE_NOTE = 'triage: {why}'  # `triage close`: the session's own close, activity (j478 T)
TO_TRIAGE_NOTE = 'to triage: {why}'  # F1 flag, written with the coordinator prefix: live while newer than
# the owner's triage stamp (j478 T, F1)


def grant_job_ids(tasks: str) -> frozenset[int]:
    """Job ids a grant's `--tasks` text names (`j27`): the next-list hold and the board's `cleared.jobs` (j126)."""
    return frozenset(int(number) for number in re.findall(rf'\b{JOB_HANDLE.pattern}\b', tasks))


def _plural(count: int, word: str) -> str:
    return f'{count} {word}' + ('' if count == 1 else 's')


def _unstuck(status: dict) -> dict:
    """A status line as a file holds it, with its stuck line and that line's kind cleared."""
    return {**{key: value for key, value in status.items() if key not in ('stuckOn', 'stuckJob')}, 'stuck': ''}
