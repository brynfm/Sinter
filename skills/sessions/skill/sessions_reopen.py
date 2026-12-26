"""The reopen files in FILES_DIR/dashboard, read: the ask's held place, the mod's failed reopens, the extension's
reason one did not start (j161 Part 2, R21, j427). Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sessions_base import (
    FILES_DIR, _parse_moment, REOPEN_CLAIMED_FILE, REOPEN_FAILED_FILE, REOPEN_FILE,
    REOPEN_REFUSED_FILE, REOPEN_WAIT_MINUTES)
from sessions_transcript import find_transcript
from sessions_directory import Directory
from sessions_links import read_own


def _dashboard_json(project: Path, name: str) -> Any:
    """A JSON file the coordinator mod writes in FILES_DIR/dashboard; None when missing or unreadable."""
    try:
        return json.loads(read_own(project / FILES_DIR / 'dashboard' / name).decode('utf-8'))
    except (OSError, ValueError):
        return None


def reopen_pending(directory: Directory, now: datetime) -> dict | None:
    """The mod's reopen ask (REOPEN_FILE, j161 Part 2), or the extension's claim of it (REOPEN_CLAIMED_FILE, R21),
    `{id, at}` while it holds a place: under REOPEN_WAIT_MINUTES old (a minute ahead allowed: clocks) and its session
    not running yet, by any id it has had or (a new, unlinked id) by its name. Else None. A file present but unreadable
    (read mid-write: the mod's write is not atomic) holds the place too, timed by its mtime, id ''."""
    for name in (REOPEN_FILE, REOPEN_CLAIMED_FILE):
        ask = _reopen_ask(directory.root / FILES_DIR / 'dashboard' / name)
        if ask is None:
            continue
        sid, at = ask
        if not timedelta(minutes=-1) <= now - at < timedelta(minutes=REOPEN_WAIT_MINUTES):
            continue
        shown = directory.display.get(sid) if sid else None
        if sid and (sid in directory.aliases or any(row.session_id == sid or (shown and row.name == shown)
                                                    for row in directory.running)):
            continue  # registered: its own place rules count it now
        return {'id': sid, 'at': at.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')}
    return None


def _reopen_ask(path: Path) -> tuple[str, datetime] | None:
    """A reopen file's (id, at): None when missing or holding no id; ('', mtime) when unreadable."""
    try:
        text = read_own(path)
        mtime = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    except OSError:
        return None
    try:
        ask = json.loads(text.decode('utf-8'))
    except ValueError:
        return '', mtime
    if not isinstance(ask, dict) or not isinstance(ask.get('id'), str) or not ask['id']:
        return None
    at = _parse_moment(ask.get('at'))
    return (ask['id'], at) if at is not None else None


def reopen_failed(project: Path, now: datetime) -> set[str]:
    """Sessions whose second reopen today did not start (REOPEN_FAILED_FILE, the mod's record): `{id: local date}`,
    today's only."""
    failed = _dashboard_json(project, REOPEN_FAILED_FILE)
    today = now.astimezone().date().isoformat()
    return {sid for sid, day in failed.items() if day == today} if isinstance(failed, dict) else set()


REOPEN_WHY_MAX = 300  # characters of the extension's reason kept (board.ts REFUSED_MAX)


def reopen_refused(root: Path, project: Path, now: datetime) -> dict[str, str]:
    """j427: why the extension did not start the claimed reopen ask (REOPEN_REFUSED_FILE `refused`, `refusedAt`), by
    its session id, on one line: for the ask the claim holds now (REOPEN_CLAIMED_FILE's id and at, review m2), refused
    today (local, as reopen_failed), and its transcript not written since (else the session ran after it: the reason
    is old)."""
    claim = _reopen_ask(project / FILES_DIR / 'dashboard' / REOPEN_CLAIMED_FILE)
    refusal = _dashboard_json(project, REOPEN_REFUSED_FILE)
    if claim is None or not isinstance(refusal, dict):
        return {}
    sid, why, at = refusal.get('id'), refusal.get('refused'), _parse_moment(refusal.get('refusedAt'))
    if not isinstance(sid, str) or not isinstance(why, str) or not why.strip() or at is None:
        return {}
    if (sid, _parse_moment(refusal.get('at'))) != claim:
        return {}
    if at.astimezone().date() != now.astimezone().date():
        return {}
    transcript = find_transcript(root, sid)
    with contextlib.suppress(OSError):
        if transcript is not None and transcript.stat().st_mtime > at.timestamp():
            return {}
    return {sid: ' '.join(why.split())[:REOPEN_WHY_MAX]}


# j445: a window that claims but never says why runs an extension build older than j427 (its host loaded before install).
NO_REASON = 'no VS Code window said why; one may run an older Sinter extension: Reload Window, then reopen.'


def reopen_reasons(root: Path, project: Path, now: datetime) -> dict[str, str]:
    """reopen_refused's reasons, and (j445) NO_REASON for the claimed ask's session when its reopen failed today
    (reopen_failed, a mark of today) with none: a real refusal wins. None when the claim names no session, was made
    on another local day than the mark's (review M2: an older ask, not the one that lapsed) or its transcript was
    written after the claim (it ran since)."""
    reasons = reopen_refused(root, project, now)
    claim = _reopen_ask(project / FILES_DIR / 'dashboard' / REOPEN_CLAIMED_FILE)
    if claim is None or not claim[0] or claim[0] in reasons or claim[0] not in reopen_failed(project, now):
        return reasons
    sid, at = claim
    if at.astimezone().date() != now.astimezone().date():
        return reasons
    transcript = find_transcript(root, sid)
    with contextlib.suppress(OSError):
        if transcript is not None and transcript.stat().st_mtime > at.timestamp():
            return reasons
    return {**reasons, sid: NO_REASON}
