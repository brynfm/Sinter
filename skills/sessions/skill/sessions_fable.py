"""The Fable spend guard's verdict (j116, spec docs/2026-11-12-fable-spend-guard-spec.md D1, D2, D7, D8 data):
`fable` says whether a Fable request goes ahead (`fable`) or runs on `opus`, from the newest Fable reading
(`usage --fable`, sessions_accounts.record_fable), the share setting and whether anyone is there to answer Claude
Code's credit prompt. `--hook`: the PreModelSwitch hook; `--refresh`: a stale reading starts a new one, detached.
The coordinator mod's step guard and the board read the same verdict. Part of sessions.py, one module per area (j207)."""
from __future__ import annotations

import contextlib
import dataclasses
import json
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta
from pathlib import Path

from sessions_accounts import FABLE_CLOCK_SLACK, Registry, accounts_path, load as load_accounts
from sessions_base import (
    DETACHED_PROCESS, _int_or_none, NO_WINDOW, _parse_moment, _stamp, Record,
    State)
from sessions_process_arguments import process_arguments, started_to_print
from sessions_directory import Caller, find_caller
from sessions_files import project_root, write_atomic
from sessions_key import is_key, key_sessions
from sessions_mode import AUTONOMOUS, read_mode
from sessions_state import env_value

SHARE_SETTING = 'SINTER_FABLE_SHARE'  # percent of the Fable meter (D1); shipped in settings/shared.json `env`
SHARE_DEFAULT = 80  # absent or unreadable setting
SHARE_ASKS = 100  # I4: at this share an attended session keeps Fable past the meter: Claude Code asks before credits
FRESH = timedelta(hours=2)  # FABLE_FRESH: a reading this young counts (D2)
NEAR = timedelta(minutes=5)  # FABLE_NEAR_MS: `--refresh` starts a reading at most this often (I4)
NEAR_BAND = 15  # FABLE_NEAR_BAND (D5, M7): "just under" = within this many points below the share
KEY_MAIN_LOOP_ON_FABLE = False  # owner 2026-12-09: key sessions run the session's own model; True restores j108 D3 (decisions/2026-12-08-fable-only-for-final-reviews-of-risky-work-cap-at-50-of-its.md)
REFRESH_STAMP = 'fable-refresh.stamp'  # beside the accounts registry: when `--refresh` last started a reading
FABLE_ALIAS, FABLE_ID = 'fable', 'claude-fable'
_SUFFIX = re.compile(r'\[[^\]]*\]$')  # `[1m]` and the like
_WHOLE = re.compile(r'\d{1,3}')


def is_fable(model: object) -> bool:
    """M3, one rule in all four predicates (fable.ts isFable, guard rules.ts isFable, sinter-notice.py is_fable):
    trimmed, lowercase, a trailing `[...]` dropped; then `fable`, `fable-...`, or holding `claude-fable`."""
    if not isinstance(model, str):
        return False
    name = _SUFFIX.sub('', model.strip().lower())
    return name == FABLE_ALIAS or name.startswith(FABLE_ALIAS + '-') or FABLE_ID in name


def read_share(env: Mapping[str, str]) -> tuple[int, str]:
    """The share and where it came from: 'setting' (0-100), 'default' (absent or empty), 'unreadable' (else)."""
    raw = (env_value(env, 'FABLE_SHARE') or '').strip()  # SHARE_SETTING names it in full
    if not raw:
        return SHARE_DEFAULT, 'default'
    if _WHOLE.fullmatch(raw) and int(raw) <= 100:
        return int(raw), 'setting'
    return SHARE_DEFAULT, 'unreadable'


@dataclasses.dataclass(frozen=True)
class Reading:
    """The newest Fable reading: `percent` None = the probe found no Fable window; `read_at` None = an older
    record, read stale."""
    percent: float | None
    resets_at: str | None
    read_at: str | None


def reading_of(registry: Registry) -> Reading | None:
    """The registry newest account's Fable reading (one account in use per machine, M6); None when never read."""
    account = next((item for item in registry.accounts if item.anchor == registry.newest_anchor), None)
    if account is None:
        return None
    if account.fable is not None:
        return Reading(account.fable['percentUsed'], account.fable.get('resetsAt'), account.fable_read_at)
    return None if account.fable_read_at is None else Reading(None, None, account.fable_read_at)


def _percent(value: float) -> str:
    return f'{value:.0f}' if value == int(value) else f'{value:.1f}'


def _fresh(reading: Reading, now: datetime) -> bool:
    """Read within FRESH; a read time past the clock slack ahead (a clock set back, M8) is stale."""
    read = _parse_moment(reading.read_at)
    return read is not None and -FABLE_CLOCK_SLACK <= now - read <= FRESH


def _state(reading: Reading | None, share: int, now: datetime) -> tuple[str, str]:
    """under | over | unknown, and why. Over the share holds until that reading's reset, stale or not (I2)."""
    if reading is None:
        return 'unknown', 'no Fable reading yet'
    if reading.percent is None:
        return 'unknown', f'no Fable window (probed {reading.read_at})'
    reset = _parse_moment(reading.resets_at)
    if reset is not None and reset <= now:
        return 'unknown', 'the Fable week reset since the last reading'
    fresh = _fresh(reading, now)
    used = f'Fable week {_percent(reading.percent)}%'
    if reading.percent >= share and (reset is not None or fresh):
        return 'over', f'{used} >= share {share}% ({SHARE_SETTING})' + ('' if fresh else ', held until its reset')
    if not fresh:
        return 'unknown', f'Fable reading stale (read {reading.read_at or "at no recorded time"})'
    return 'under', f'{used} < share {share}%'


def decide(reading: Reading | None, share: int, source: str, unattended: bool, now: datetime,
           headless: bool = False) -> dict:
    """The verdict (D2): over -> opus; under -> fable; unknown -> attended fable (Claude Code asks before credits),
    unattended opus. Share 0 (M2) or a headless session (C1: no person, no credit prompt) -> opus whatever the
    reading, the state as read. Share 100 (I4): an attended session past the meter keeps Fable (Claude Code's own
    credit prompt asks the person); unattended stays opus. `cause` (j108 D2): why the verdict is opus, first match
    zero, headless, share (over), unknown; None when fable."""
    state, why = _state(reading, share, now)
    if share == 0:
        verdict, why = 'opus', f'{SHARE_SETTING} is 0: Fable off'
    elif headless:
        verdict, why = 'opus', why + '; headless (claude -p): opus whatever the reading'
    elif state == 'unknown':
        verdict = 'opus' if unattended else 'fable'
        why += '; unattended: opus' if unattended else '; attended: Claude Code asks before credits'
    elif state == 'over' and share == SHARE_ASKS and not unattended:
        verdict, why = 'fable', why + f'; share {SHARE_ASKS}, attended: Claude Code asks before credits'
    else:
        verdict = 'opus' if state == 'over' else 'fable'
    cause = None
    if verdict == 'opus':
        cause = 'zero' if share == 0 else 'headless' if headless else 'share' if state == 'over' else 'unknown'
    if source != 'setting':  # M10: the default in force says why
        why += f"; {SHARE_SETTING} {'not set' if source == 'default' else 'unreadable'}: {SHARE_DEFAULT}"
    return {'verdict': verdict, 'state': state, 'percentUsed': reading.percent if reading else None, 'share': share,
            'shareSource': source, 'readAt': reading.read_at if reading else None,
            'resetsAt': reading.resets_at if reading else None, 'unattended': unattended or headless, 'cause': cause, 'reason': why}


def headless(env: Mapping[str, str], arguments_of: Callable[[int], list[str] | None] | None = None) -> bool:
    """C1: the session's process started with -p/--print: no person, no credit prompt (`-p` bills credits without
    asking). Limit: a claude started from a tool call without -p runs headless too and reads attended here (spec D6;
    guard G8 refuses it). Unreadable: not headless."""
    pid = _int_or_none(env.get('CLAUDE_PID'))
    if pid is None:
        return False
    arguments = (arguments_of or process_arguments)(pid)
    return arguments is not None and started_to_print(arguments)


def _caller_and_mode(root: Path, env: Mapping[str, str]) -> tuple[Caller | None, bool]:
    """The caller (None when not found) and whether its project is in mode autonomous: the one lookup and the one mode
    read per verdict (j108 final M1). No caller: the project of the current folder for the mode. Unreadable: False."""
    try:
        caller = find_caller(root, env, need_records=False)
    except Exception:  # never in the verdict's way: no records, no stamp, no folder
        caller = None
    try:
        project = caller.root if caller is not None else project_root(Path.cwd())
        return caller, read_mode(project) == AUTONOMOUS
    except Exception:
        return caller, False


def _unattended_from(flag: bool, caller: Caller | None, autonomous: bool) -> bool:
    return flag or autonomous or (caller is not None and caller.own is not None and caller.own.kind != 'interactive')


def unattended(root: Path, env: Mapping[str, str], flag: bool = False) -> bool:
    """No person to answer the credit prompt (I3), one definition: `--unattended` (the mod: no local surface
    attached, or an autonomous project), an autonomous project, or a record whose kind is not `interactive`.
    Anything unreadable reads attended."""
    if flag:
        return True
    return _unattended_from(flag, *_caller_and_mode(root, env))


def _wants_reading(reading: Reading | None, share: int, now: datetime) -> bool:
    """A new reading is worth starting: none yet, a new week, stale, or just under the share (within NEAR_BAND)
    and older than NEAR (M7: no coordinator may be reading that often); never while one over the share holds (D5)."""
    if reading is None:
        return True
    reset = _parse_moment(reading.resets_at)
    if reset is not None and reset <= now:
        return True
    if reading.percent is not None and reading.percent >= share and reset is not None:
        return False
    if reading.percent is not None and share - NEAR_BAND <= reading.percent < share:
        read = _parse_moment(reading.read_at)
        if read is None or now - read >= NEAR:
            return True
    return not _fresh(reading, now)


def _start_reading() -> bool:
    """`usage --fable`, detached: the caller never waits on the probe."""
    command = [sys.executable, str(Path(__file__).with_name('sessions.py')), 'usage', '--fable']
    options: dict = {'stdin': subprocess.DEVNULL, 'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL,
                     'close_fds': True}
    if sys.platform == 'win32':
        options['creationflags'] = DETACHED_PROCESS | NO_WINDOW
    else:
        options['start_new_session'] = True
    try:
        subprocess.Popen(command, **options)
    except OSError:
        return False
    return True


def refresh_when_stale(env: Mapping[str, str], reading: Reading | None, share: int, now: datetime) -> bool:
    """Start a reading when one is wanted and none started within NEAR (machine-wide stamp, marked before the start
    so a failure waits too). True when one started."""
    if not _wants_reading(reading, share, now):
        return False
    stamp = accounts_path(env).parent / REFRESH_STAMP
    with contextlib.suppress(OSError, ValueError):
        last = _parse_moment(stamp.read_text(encoding='utf-8').strip())
        if last is not None and timedelta(0) <= now - last < NEAR:
            return False
    try:
        stamp.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(stamp, _stamp(now) + '\n')
    except OSError:
        return False
    return _start_reading()


def _autonomous_key(root: Path, env: Mapping[str, str],
                    seen: tuple[Caller | None, bool] | None = None) -> tuple[bool, bool]:
    """(mode autonomous, the caller is a key session) for the caller's project (j108 D1). `seen`: the caller and mode
    the verdict already read. No caller found: never key; anything unreadable reads (False, False)."""
    caller, autonomous = seen if seen is not None else _caller_and_mode(root, env)
    if not autonomous:
        return False, False
    try:
        return True, caller is not None and is_key(caller.root, caller.session_id or None, caller.records)
    except Exception:
        return True, False


def _verdict(root: Path, env: Mapping[str, str], now: datetime, flag: bool,
             arguments_of: Callable[[int], list[str] | None] | None,
             with_key: bool = True) -> tuple[dict, Reading | None, bool]:
    """The verdict, its reading, and whether the caller's project is in mode autonomous (the text line's suffix).
    `with_key` False (the hook, 5 s limit): no key lookup; `key` False, `mainLoop` opus, `autonomous` False."""
    reading = reading_of(load_accounts(accounts_path(env)))
    share, source = read_share(env)
    gone = headless(env, arguments_of)
    seen = _caller_and_mode(root, env)
    result = decide(reading, share, source, gone or _unattended_from(flag, *seen), now, headless=gone)
    autonomous, key = _autonomous_key(root, env, seen) if with_key else (False, False)
    result['key'] = key  # j108 R1: added here, never in decide()'s dict
    on_fable = KEY_MAIN_LOOP_ON_FABLE and key and not gone and result['unattended'] and result['verdict'] == 'fable'
    result['mainLoop'] = 'fable' if on_fable else 'opus'
    result['keyMainLoop'] = KEY_MAIN_LOOP_ON_FABLE  # false: the mod's main loop stops asking for a while
    return result, reading, autonomous


def verdict(root: Path, env: Mapping[str, str], now: datetime, flag: bool = False,
            arguments_of: Callable[[int], list[str] | None] | None = None,
            with_key: bool = True) -> tuple[dict, Reading | None]:
    result, reading, _ = _verdict(root, env, now, flag, arguments_of, with_key)
    return result, reading


def text_line(result: dict, autonomous: bool) -> str:
    """`fable`'s line; attended: unchanged since j116. Mode autonomous adds the key, the cause and the main loop."""
    line = f"Fable: {result['verdict']} ({result['reason']})"
    if not autonomous:
        return line
    return (f"{line}; key session: {'yes' if result['key'] else 'no'}; cause: {result['cause'] or 'none'}; "
            f"main loop: {result['mainLoop']}")


def board_guard(env: Mapping[str, str], now: datetime) -> dict | None:
    """The board's `fableGuard` (D8): the attended verdict; None when this machine has no accounts registry."""
    path = accounts_path(env)
    if not path.is_file():
        return None
    share, source = read_share(env)
    found = reading_of(load_accounts(path))
    guard = decide(found, share, source, False, now)
    # Owner change 2026-11-12: an indication for the board's Fable line, never read by a verdict, cause or model
    guard['aheadOfPace'] = found is not None and ahead_of_even_pace(found.percent, share, found.resets_at, now)
    return guard


def ahead_of_even_pace(percent: float | None, share: float, resets_at: str | None, now: datetime) -> bool:
    """Board only: the Fable meter is at or over share x (days since the week's start + 1) / 7. Week start = resets_at - 7
    days; days clamp 0..6. No percent, no readable reset, a reset passed, or share 0 (Fable off, final L3): False."""
    reset = _parse_moment(resets_at)
    if percent is None or reset is None or reset <= now or share <= 0:
        return False
    days = min(max((now - (reset - timedelta(days=7))).days, 0), 6)
    return percent >= share * (days + 1) / 7


MARK_KEY = 'Fable (key)'


def board_marks(project: Path, env: Mapping[str, str], now: datetime, records: Iterable[Record] = (),
                state_of: Callable[[int, int | None], State] | None = None,
                arguments_of: Callable[[int], list[str] | None] | None = None) -> dict[str, str]:
    """j108 D3: session id -> the board's Fable marker for each key session: `Fable (key)` (its main loop may run on
    Fable), or `Fable -> opus (<cause>)` when the unattended autonomous verdict is opus. A key session whose running
    record's process started with -p: the headless rule, as its own verdict (final L2). {} in mode attended or with no
    accounts registry. `records` let the coordinator's current id show after /clear (as `key_sessions`). Constant off
    (KEY_MAIN_LOOP_ON_FABLE): {}, the main loop is never on Fable, so neither mark says anything."""
    path = accounts_path(env)
    if not KEY_MAIN_LOOP_ON_FABLE or not path.is_file() or read_mode(project) != AUTONOMOUS:
        return {}
    share, source = read_share(env)
    found = reading_of(load_accounts(path))
    records = list(records)
    pids = {record.session_id: record.pid for record in records}

    def mark(session_id: str) -> str:
        pid = pids.get(session_id)
        arguments = (arguments_of or process_arguments)(pid) if pid is not None else None
        result = decide(found, share, source, True, now, headless=arguments is not None and started_to_print(arguments))
        return MARK_KEY if result['verdict'] == 'fable' else f"Fable -> opus ({result['cause']})"

    return {key.session_id: mark(key.session_id) for key in key_sessions(project, records, state_of)}


def _hook_answer(root: Path, env: Mapping[str, str], now: datetime, text: str,
                 arguments_of: Callable[[int], list[str] | None] | None) -> str | None:
    """PreModelSwitch (D7): a deny when the switch goes to Fable and the verdict is opus; else None."""
    data = json.loads(text)
    if not isinstance(data, dict) or not any(is_fable(data.get(key)) for key in ('to_model', 'requested_model')):
        return None
    result, _ = verdict(root, env, now, arguments_of=arguments_of, with_key=False)
    if result['verdict'] != 'opus':
        return None
    why = (f"Sinter's Fable guard ({SHARE_SETTING}): {result['reason']}. Stay on Opus: /model opus; the share is read "
           'at session start.')
    return json.dumps({'hookSpecificOutput': {'hookEventName': 'PreModelSwitch', 'permissionDecision': 'deny',
                                              'permissionDecisionReason': why}})


def run_fable(root: Path, env: Mapping[str, str], now: datetime, flag: bool = False, as_json: bool = False,
              refresh: bool = False, hook: str | None = None,
              arguments_of: Callable[[int], list[str] | None] | None = None) -> int:
    """`fable [--unattended] [--json] [--refresh]`: the verdict, one line or one JSON object; exit 0 on any verdict.
    `--hook`: `hook` is the PreModelSwitch input; prints a deny or nothing, and any failure prints nothing (a broken
    guard never blocks a switch)."""
    if hook is not None:
        try:
            answer = _hook_answer(root, env, now, hook, arguments_of)
        except Exception:
            answer = None
        if answer is not None:
            print(answer)
        return 0
    result, reading, autonomous = _verdict(root, env, now, flag, arguments_of)
    if refresh:
        refresh_when_stale(env, reading, result['share'], now)
    print(json.dumps(result) if as_json else text_line(result, autonomous))
    return 0
