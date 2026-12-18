"""Codex and Antigravity usage beside the Claude accounts (j707, spec docs/2026-12-18-j707-codex-antigravity-usage-
design.md): the read model `other_tools`, hand entries in tools.json and their side-bar request, the `account` lines.
Indication only: nothing here feeds holds, pace, places or switch advice, and the accounts registry is never written.
Codex chat files are the user's transcripts: only `token_count` lines' `rate_limits` are parsed, and only the fields
kept below leave this module. Part of sessions.py, one module per area."""
from __future__ import annotations

import json
import math
import os
import re
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sessions_codex_chats  # by module: the tests' confinement patches its sessions_folder
from sessions_accounts import (
    account_key, accounts_path, ACTIVE_ACCOUNT_DAYS, anchor_of, anchors_match, _day_time, NAME_MAX)
from sessions_base import _parse_moment, OTHER_TOOL_FILES, OTHER_TOOL_NEAR_PERCENT, Refusal, _stamp, TOOL_PLANS
from sessions_coordination import file_lock
from sessions_files import write_atomic

TOOL_LABELS = {'codex': 'Codex', 'antigravity': 'Antigravity'}
TOOLS_VERSION = 1
CACHE_VERSION = 1
TAIL_BLOCK = 256 * 1024  # a chat file's tail is read in blocks this size
TAIL_MAX = 2 * 1024 * 1024  # and no further back than this
WEEK_MINUTES = 10080
MARK = b'"token_count"'  # a line without it is never parsed: chat text stays unread
PLAN_SHAPE = re.compile(r'[a-z0-9][a-z0-9_-]{0,31}')  # a read plan_type kept only in this shape
DIGITS = re.compile(r'[0-9]+')  # a date folder's name: ASCII digits only (str.isdigit takes others)
TOOLS_BUSY = 'The tools file is busy (another write holds it): try again in a moment.'
NO_ANTIGRAVITY_READING = 'no reading (see its Settings > Models)'


class ToolsUnreadable(Refusal):
    """tools.json exists but does not parse: a writer refuses rather than save over it."""


def tools_path(env: Mapping[str, str]) -> Path:
    return accounts_path(env).parent / 'tools.json'


def _cache_path(env: Mapping[str, str]) -> Path:
    return accounts_path(env).parent / 'other-usage-cache.json'


# ---- Codex chat files: one reading per file ----

def _number(value: object) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    return None


def _window(value: object) -> dict | None:
    """A rate-limit window as kept: {'minutes', 'percent', 'resetsAt'}; None when absent or malformed."""
    if not isinstance(value, dict):
        return None
    percent, minutes, resets = (_number(value.get(key)) for key in ('used_percent', 'window_minutes', 'resets_at'))
    if percent is None or minutes is None or minutes <= 0 or minutes != int(minutes):
        return None
    try:
        reset = None if resets is None else _stamp(datetime.fromtimestamp(resets, timezone.utc))
    except (OverflowError, OSError, ValueError):
        reset = None
    return {'minutes': int(minutes), 'percent': min(max(percent, 0.0), 100.0), 'resetsAt': reset}


def _kept(at: object, plan: object, windows: object) -> dict | None:
    """A reading in the one shape kept (file, cache): normalized stamp, plan in PLAN_SHAPE, windows as `_window`."""
    moment = _parse_moment(at) if isinstance(at, str) else None
    if moment is None or not isinstance(windows, list) or not windows:
        return None
    return {'at': _stamp(moment),
            'plan': plan if isinstance(plan, str) and PLAN_SHAPE.fullmatch(plan) else None,
            'windows': windows}


def _reading(line: bytes) -> dict | None:
    """A `token_count` line's rate limits, or None: any other line, null limits, a malformed line. Never raises; no
    text of the line is kept or said."""
    if MARK not in line:
        return None
    try:
        data = json.loads(line)
    except (ValueError, RecursionError):  # UnicodeDecodeError is a ValueError
        return None
    payload = data.get('payload') if isinstance(data, dict) and data.get('type') == 'event_msg' else None
    if not isinstance(payload, dict) or payload.get('type') != 'token_count':
        return None
    limits = payload.get('rate_limits')
    if not isinstance(limits, dict):
        return None
    windows = [window for window in (_window(limits.get('primary')), _window(limits.get('secondary'))) if window]
    return _kept(data.get('timestamp'), limits.get('plan_type'), windows)


def _last_reading(path: Path, size: int) -> dict | None:
    """The file's last reading, its tail read backwards in TAIL_BLOCK blocks, at most TAIL_MAX."""
    with path.open('rb') as file:
        end, carry, taken = size, b'', 0
        while end > 0 and taken < TAIL_MAX:
            start = max(0, end - TAIL_BLOCK)
            file.seek(start)
            block = file.read(end - start)
            taken += len(block)
            lines = (block + carry).split(b'\n')
            carry = lines.pop(0) if start > 0 else b''  # the start of a line that began in an earlier block
            for line in reversed(lines):
                found = _reading(line)
                if found is not None:
                    return found
            end = start
    return None


def _digits(folder: Path) -> list[Path]:
    """Subfolders named by digits (a year, month or day), newest first."""
    try:
        return sorted((item for item in folder.iterdir() if DIGITS.fullmatch(item.name) and item.is_dir()),
                      key=lambda item: int(item.name), reverse=True)
    except OSError:
        return []


def _newest_files(folder: Path, cap: int) -> list[tuple[Path, os.stat_result]]:
    """The newest chat files: date folders newest first, each folder's files newest first; stops at `cap`."""
    found: list[tuple[Path, os.stat_result]] = []
    for year in _digits(folder):
        for month in _digits(year):
            for day in _digits(month):
                files = []
                try:
                    paths = list(day.glob('rollout-*.jsonl'))
                except OSError:
                    continue
                for path in paths:
                    try:
                        files.append((path, path.stat()))
                    except OSError:
                        continue  # gone or locked: the others still count
                found += sorted(files, key=lambda item: item[1].st_mtime_ns, reverse=True)[:cap - len(found)]
                if len(found) >= cap:
                    return found
    return found


def _cached(value: object) -> dict | None:
    if not isinstance(value, dict):
        return None
    windows = value.get('windows')
    if not isinstance(windows, list):
        return None
    kept = [_window({'used_percent': item.get('percent'), 'window_minutes': item.get('minutes'),
                     'resets_at': _seconds(item.get('resetsAt'))}) for item in windows if isinstance(item, dict)]
    return _kept(value.get('at'), value.get('plan'), [window for window in kept if window])


def _seconds(stamp: object) -> float | None:
    moment = _parse_moment(stamp) if isinstance(stamp, str) else None
    return None if moment is None else moment.timestamp()


def _load_cache(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, RecursionError):
        return {}
    files = data.get('files') if isinstance(data, dict) and data.get('version') == CACHE_VERSION else None
    return files if isinstance(files, dict) else {}


def _readings(env: Mapping[str, str]) -> list[dict]:
    """One reading per recent chat file that has one; an unchanged file is served from the cache (one stat)."""
    cache_file = _cache_path(env)
    cache, fresh, readings = _load_cache(cache_file), {}, []
    for path, status in _newest_files(sessions_codex_chats.sessions_folder(env), OTHER_TOOL_FILES):
        held = cache.get(str(path))
        try:
            reading, known = None, False
            if (isinstance(held, dict) and held.get('size') == status.st_size
                    and held.get('mtime') == status.st_mtime_ns):
                stored = held.get('reading')
                reading = _cached(stored)
                known = stored is None or reading is not None  # an entry failing _cached: dropped, file read again
            if not known:
                reading = _last_reading(path, status.st_size)
        except (OSError, ValueError, OverflowError, TypeError):
            continue  # an odd number or an unreadable file drops that file only
        fresh[str(path)] = {'size': status.st_size, 'mtime': status.st_mtime_ns, 'reading': reading}
        if reading is not None:
            readings.append(reading)
    if fresh != cache:
        try:
            write_atomic(cache_file, json.dumps({'version': CACHE_VERSION, 'files': fresh}) + '\n')
        except OSError:
            pass  # a cache: the next build reads the files again
    return readings


# ---- Entries ----

def _label(minutes: int) -> str:
    return 'weekly' if minutes == WEEK_MINUTES else '5h' if minutes == 300 else f'{minutes / 60:g}h'


def _ahead(window: dict, now: datetime) -> bool:
    reset = _parse_moment(window['resetsAt'])
    return reset is None or reset > now


def _codex_entry(reading: dict, key: str, now: datetime) -> dict:
    windows = [{'label': _label(window['minutes']),
                'percentUsed': window['percent'] if _ahead(window, now) else None,
                'resetsAt': window['resetsAt']} for window in reading['windows']]
    live = [window for window in windows if window['percentUsed'] is not None]
    return {'tool': 'codex', 'key': key, 'name': None, 'plan': reading['plan'], 'windows': windows,
            'at': reading['at'], 'state': 'read' if live else 'reset',
            'near': any(window['percentUsed'] >= OTHER_TOOL_NEAR_PERCENT for window in live)}


def _accounts(readings: Sequence[dict], now: datetime) -> list[dict]:
    """Codex entries, one per account (its weekly reset anchor; no weekly window: its plan), newest reading first."""
    groups: list[tuple[int | None, str, dict]] = []  # anchor, key, newest reading
    cutoff = now - timedelta(days=ACTIVE_ACCOUNT_DAYS)
    for reading in sorted(readings, key=lambda item: item['at'], reverse=True):
        if (_parse_moment(reading['at']) or cutoff) <= cutoff:
            continue
        weekly = next((window for window in reading['windows'] if window['minutes'] == WEEK_MINUTES), None)
        anchor = anchor_of(weekly['resetsAt']) if weekly else None
        if anchor is not None:
            if any(held is not None and anchors_match(held, anchor) for held, _, _ in groups):
                continue
            groups.append((anchor, 'codex-' + account_key(anchor), reading))
        else:
            key = 'codex-' + (reading['plan'] or 'unknown')
            if all(held_key != key for _, held_key, _ in groups):
                groups.append((None, key, reading))
    entries = [_codex_entry(reading, key, now) for _, key, reading in groups]
    # Plan changes and moved resets leave old anchors behind (measured 2026-12-18: four in one week): a reset entry
    # gives way to any entry read after it.
    return [entry for entry in entries if entry['state'] != 'reset'
            or not any(other['at'] > entry['at'] for other in entries)]


def _load_tools(path: Path, strict: bool = False) -> dict:
    """tools.json's hand entries by tool, {'plan', 'name'}; missing -> {}; unreadable -> {} (a writer: ToolsUnreadable)."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        if strict:
            raise ToolsUnreadable(f'The tools file {path} cannot be read: nothing written; fix or delete it.') from None
        return {}
    tools = data.get('tools') if isinstance(data, dict) else None
    if not isinstance(tools, dict):
        if strict:
            raise ToolsUnreadable(f'The tools file {path} has no tool list: nothing written; fix or delete it.')
        return {}
    return {tool: {'plan': entry.get('plan') if entry.get('plan') in TOOL_PLANS[tool] else None,
                   'name': entry.get('name') if _name_ok(entry.get('name')) else None}
            for tool, entry in tools.items() if tool in TOOL_PLANS and isinstance(entry, dict)}


def _name_ok(name: object) -> bool:
    """A hand name: 1 to NAME_MAX characters, one line, no control or format characters (it reaches the
    coordinator's wake prompt)."""
    return (isinstance(name, str) and 0 < len(name.strip()) <= NAME_MAX
            and not any(unicodedata.category(char)[0] == 'C' or unicodedata.category(char) in ('Zl', 'Zp')
                        for char in name))


def other_tools(env: Mapping[str, str], now: datetime) -> list[dict]:
    """The board's `otherTools`: Codex accounts read from its chat files, then hand-entered tools. A hand entry's plan
    wins over the read one and its name labels the tool's newest account; a hand entry with no reading: state none."""
    entries = _accounts(_readings(env), now)
    hand = _load_tools(tools_path(env))
    for tool, given in hand.items():
        newest = next((entry for entry in entries if entry['tool'] == tool), None)
        if newest is None:
            entries.append({'tool': tool, 'key': tool, 'name': given['name'], 'plan': given['plan'], 'windows': [],
                            'at': None, 'state': 'none', 'near': False})
        else:
            newest.update(name=given['name'], plan=given['plan'] or newest['plan'])
    return entries


def board_other_tools(env: Mapping[str, str], now: datetime) -> list[dict]:
    """`other_tools` for the board: any failure gives [], never a broken board."""
    try:
        return other_tools(env, now)
    except Exception:  # noqa: BLE001 - an indicator: the board stands without it
        return []


# ---- Hand entries: `account tool` and its request ----

def checked_tool(body: object) -> tuple[dict | None, str]:
    """A tool request's fields, or None and the one-sentence refusal."""
    if not isinstance(body, Mapping):
        return None, 'A tool request must be a JSON object.'
    tool, plan, name, off = body.get('tool'), body.get('plan'), body.get('name'), body.get('off', False)
    if not isinstance(tool, str) or tool not in TOOL_PLANS:
        return None, f'A tool is one of {", ".join(TOOL_PLANS)}.'
    if not isinstance(off, bool) or body.keys() - {'tool', 'plan', 'name', 'off'}:
        return None, 'A tool request takes a plan, a name or off.'
    if off:
        if plan is not None or name is not None:
            return None, 'off takes no plan or name.'
        return {'tool': tool, 'off': True}, ''
    if plan not in TOOL_PLANS[tool]:
        return None, f'A {TOOL_LABELS[tool]} plan is one of {", ".join(TOOL_PLANS[tool])}.'
    if name is not None and not _name_ok(name):
        return None, f'A name is 1 to {NAME_MAX} characters on one line, no control characters.'
    return {'tool': tool, 'plan': plan, 'name': name.strip() if isinstance(name, str) else None, 'off': False}, ''


def apply_tool_request(path: Path, body: object) -> tuple[bool, str]:
    """Set or remove one tool's hand entry in tools.json. A refusal is (False, why); raises Refusal when the file stays
    locked, ToolsUnreadable when it cannot be read."""
    request, refusal = checked_tool(body)
    if request is None:
        return False, refusal
    tool, label = request['tool'], TOOL_LABELS[request['tool']]
    with file_lock(path.with_suffix('.lock'), TOOLS_BUSY):
        tools = _load_tools(path, strict=True)
        if request['off']:
            if tool not in tools:
                return False, f'{label} has no hand entry.'
            del tools[tool]
            said = f'{label}: hand entry removed.'
        else:
            tools[tool] = {'plan': request['plan'], 'name': request['name']}
            said = f'{label}: plan {request["plan"]}' + (f', name {request["name"]}' if request['name'] else '') + '.'
        write_atomic(path, json.dumps({'version': TOOLS_VERSION, 'tools': tools}, indent=2) + '\n')
    return True, said


def apply_tool_body(body: dict, env: Mapping[str, str]) -> tuple[bool, str | None]:
    """A side-bar file holding a tool request, as `requests` applies it; None: the file stays locked, try next run."""
    if body.keys() - {'at', 'tool'}:
        return False, 'refused: a tool request changes nothing else'
    try:
        applied, said = apply_tool_request(tools_path(env), body['tool'])
    except ToolsUnreadable as error:
        return False, f'refused: {error}'
    except Refusal:
        return False, None
    except OSError:
        return False, 'refused: the tools file cannot be written'
    return applied, said if applied else f'refused: {said}'


def tool_body(words: Sequence[str], plan: str | None, name: str | None, off: bool) -> dict:
    """`account tool <tool> --plan P [--name N]` or `--off` as a checked request body; Refusal when it is not one."""
    if len(words) != 2:
        raise Refusal(f'account tool needs the tool: {" or ".join(TOOL_PLANS)}.')
    body = {'tool': words[1].strip().lower(), 'plan': None if plan is None else plan.strip().lower(), 'name': name,
            'off': off}
    request, refusal = checked_tool({key: value for key, value in body.items() if value is not None})
    if request is None:
        raise Refusal(refusal + ('' if off or plan else f' account tool {words[1]} needs --plan, or --off.'))
    return request


# ---- `account` lines ----

def _clock(stamp: str | None, now: datetime) -> str:
    moment = _parse_moment(stamp)
    if moment is None:
        return '-'
    return f'{moment.astimezone():%H:%M}' if moment.astimezone().date() == now.astimezone().date() else _day_time(moment)


def _who(entry: dict) -> str:
    return TOOL_LABELS[entry['tool']] + (f' {entry["name"]}' if entry['name'] else '') + f' ({entry["key"]})'


def _window_text(window: dict, now: datetime) -> str:
    when = _clock(window['resetsAt'], now)
    if window['percentUsed'] is None:
        return f'{window["label"]} reset {when}, no reading since'
    return f'{window["label"]} used {window["percentUsed"]:g}%  resets {when}'


def near_line(entry: dict, now: datetime) -> str | None:
    """The near notice for one entry, or None when not near."""
    live = [window for window in entry['windows'] if window['percentUsed'] is not None]
    if not entry['near'] or not live:
        return None
    window = max(live, key=lambda item: item['percentUsed'])
    return (f'{_who(entry)} is near its {window["label"]} limit: {window["percentUsed"]:g}%, resets '
            f'{_clock(window["resetsAt"], now)}; indication only: nothing stops.')


def account_lines(env: Mapping[str, str], now: datetime) -> list[str]:
    """`account`'s lines under the Claude accounts: one per tool entry, then the near notices."""
    entries, lines = board_other_tools(env, now), []
    for entry in entries:
        if entry['state'] == 'none':
            shown = NO_ANTIGRAVITY_READING if entry['tool'] == 'antigravity' else 'no reading yet'
        else:
            shown = '  '.join(_window_text(window, now) for window in entry['windows'])
            shown += f'  read {_clock(entry["at"], now)}'
        lines.append(f'{entry["key"]}  {TOOL_LABELS[entry["tool"]]}  {entry["name"] or "-"}  plan {entry["plan"] or "-"}  '
                     + shown)
    return lines + [line for line in (near_line(entry, now) for entry in entries) if line]
