"""The one-shot join intent (j403 spec D2): Sinter's Pi extension writes `<pi state>/join-intents/<row id>.json` =
{role, nonceSha256, createdAt} once the user confirms `/sinter-join` in the Pi terminal, then runs `pi session join
--role R --add` with the nonce on stdin only. `--add` adds an unlisted role only when take_intent matches; the file is
consumed whatever the outcome. Contract (plan review I4): nonceSha256 = lowercase sha256 hex of the 64 lowercase hex
chars as ASCII; role bare (no `pi:`), trimmed; createdAt as JavaScript's toISOString writes it (_parse_moment). Part
of sessions.py, one module per area."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from sessions_base import _parse_moment

JOIN_INTENT_TTL_S = 120  # an intent older than this: refused (the user confirmed too long ago)
FUTURE_SKEW_S = 5  # createdAt ahead of now by more: refused (not written by this machine's clock just now)
INTENTS_FOLDER = 'join-intents'  # under the Pi state folder
NONCE_BYTES_MAX = 200  # stdin read stops here: a nonce is 64 characters and a line end
NONCE_READ_SECONDS = 5  # a pipe whose writer never closes it: given up after this (review I7); read at call time
NONCE = re.compile(r'[0-9a-f]{64}')


def intent_path(state: Path, row: str) -> Path:
    return state / INTENTS_FOLDER / f'{row}.json'


def take_intent(state: Path, row: str, role: str, nonce: str | None, now: datetime) -> bool:
    """True only when this row's intent names `role`, holds sha256(nonce) and was written within the TTL (not in the
    future). The file is consumed in every case (review M5): renamed to a name of this process first, so of two racing
    takers one gets it and the other finds nothing; then read and deleted."""
    path = intent_path(state, row)
    taken = path.with_name(f'{row}.{os.getpid()}.taken')
    try:
        os.replace(path, taken)
    except OSError:
        return False
    try:
        data = json.loads(taken.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = None
    finally:
        with contextlib.suppress(OSError):
            taken.unlink()
    if not isinstance(data, dict) or not isinstance(nonce, str) or not NONCE.fullmatch(nonce):
        return False
    stored, created = data.get('nonceSha256'), _parse_moment(data.get('createdAt'))
    if data.get('role') != role.strip() or not isinstance(stored, str) or created is None:
        return False
    if not hmac.compare_digest(stored.encode('utf-8'), hashlib.sha256(nonce.encode('ascii')).hexdigest().encode('ascii')):
        return False
    moment = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    age = (moment - created).total_seconds()
    return -FUTURE_SKEW_S <= age <= JOIN_INTENT_TTL_S


def read_nonce(stream) -> str | None:
    """The nonce from stdin: None for no stream, a terminal (at once, nothing read: a hand-run `--add` never hangs),
    an unreadable one, a read past NONCE_READ_SECONDS (a pipe left open, review I7), or text not 64 lowercase hex
    once stripped. At most NONCE_BYTES_MAX bytes read, in a daemon thread: from the descriptor where there is one (no
    lock of the stream's held, so interpreter shutdown never waits on it), else the stream's buffer."""
    if stream is None:
        return None
    try:
        if stream.isatty():
            return None
    except (OSError, ValueError, AttributeError):
        return None
    got: list[bytes] = []
    thread = threading.Thread(target=_read_into, args=(stream, got), daemon=True)
    thread.start()
    thread.join(NONCE_READ_SECONDS)
    if thread.is_alive() or not got:
        return None
    try:
        text = got[0].decode('ascii').strip()
    except UnicodeDecodeError:
        return None
    return text if NONCE.fullmatch(text) else None


def _read_into(stream, got: list[bytes]) -> None:
    try:
        try:
            descriptor = stream.fileno()
        except (OSError, ValueError, AttributeError):
            descriptor = None
        if descriptor is None:
            data = getattr(stream, 'buffer', stream).read(NONCE_BYTES_MAX)
            got.append(data.encode('utf-8') if isinstance(data, str) else bytes(data or b''))
            return
        chunks = b''
        while len(chunks) < NONCE_BYTES_MAX:
            chunk = os.read(descriptor, NONCE_BYTES_MAX - len(chunks))
            if not chunk:
                break
            chunks += chunk
        got.append(chunks)
    except (OSError, ValueError):
        return
