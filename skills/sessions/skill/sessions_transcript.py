"""Claude Code's conversation transcripts: find one, read its title and its last model request; a running
session's warmth from that request. Part of sessions.py, one module per area."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import mmap
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sessions_base import CHEAP_CONTEXT, _one_line, _parse_moment, Record, SESSION_ID, WARM_MINUTES

START_SETTLE_SECONDS = 30  # a state set this soon after the session started is its first, not the user talking
TRANSCRIPT_TAIL = 256 * 1024  # how much of a transcript's end is read for its last request
TRANSCRIPT_REACH = (TRANSCRIPT_TAIL, 4 << 20, 64 << 20)  # and further, where pictures or long outputs fill it
REQUEST_NEEDLE = b'"usage"'  # a line worth parsing for a request: whatever its spacing or key order
TITLE_NEEDLE = b'"type":"custom-title"'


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
    """read_last_request: the transcript is longer than TRANSCRIPT_REACH and holds no request there: "none" would be a guess."""


def read_last_request(transcript: Path) -> tuple[datetime, int] | None:
    """The session's newest model request in its transcript's end (TRANSCRIPT_REACH): when it began, and the
    prompt it carried (input + cache read + cache write tokens). A response is a row per content block, all with one
    `message.id`, the last stamped when the response ended; the cache's hour runs from the request, so the time is the
    earliest of those rows (a row with no id stands alone). None: none in a transcript read whole (an empty or new
    conversation), or the newest row's time cannot be read (never an older request's time for it). Raises OSError when
    the file cannot be read, and RequestNotInTail when a longer file's end holds none.

    Read from the end by rfind, as read_title does. A line the tail cuts at its start, and a line half written (the
    session is appending), fail to parse and are passed over."""
    with open(transcript, 'rb') as handle:
        size = os.fstat(handle.fileno()).st_size
        for reach in TRANSCRIPT_REACH:
            handle.seek(max(0, size - reach))
            is_found, request = _newest_request(handle.read())
            if is_found or size <= reach:
                return request
    raise RequestNotInTail


def _newest_request(tail: bytes) -> tuple[bool, tuple[datetime, int] | None]:
    """Whether `tail` holds a request, and the newest; None with True: its time cannot be read."""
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
                return True, None
            latest, began = (context, response), at
            if response is None:
                break
        elif response != latest[1]:
            break  # the response before
        elif at is not None and began is not None:
            began = min(began, at)
    return (True, (began, latest[0])) if latest is not None and began is not None else (False, None)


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
    stepped_at: datetime | None = dataclasses.field(default=None, compare=False)  # its last request, else the file's last write

    @property
    def warm_until(self) -> datetime | None:
        """When a wake starts to re-write its cache (j290): the last request plus WARM_MINUTES; None: not known."""
        return None if self.last_request_at is None else self.last_request_at + timedelta(minutes=WARM_MINUTES)


def session_warmth(record: Record, transcript: Path | None, now: datetime) -> Warmth:
    """A running session's warmth from its transcript's last request. No transcript, or no request in it (an empty
    tab, a conversation new after /clear): warm. A transcript that cannot be read, or whose end holds no request
    though the file is longer: the record's last state change stands for the request, unless it was set as the
    process started (a reload restarts every session, and each sets its first state) or is missing: then warm. File
    times say nothing: a reload or a queued line appends with no request."""
    at: datetime | None = None
    context: int | None = None
    stepped: datetime | None = None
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
            stepped = at
        if stepped is None:
            with contextlib.suppress(OSError):
                stepped = datetime.fromtimestamp(transcript.stat().st_mtime, timezone.utc)
    cold, idle = warmth(record.status, at, context, now)
    return Warmth(cold=cold, idle_minutes=idle, context=context, last_request_at=at, stepped_at=stepped)
