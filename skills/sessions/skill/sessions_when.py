"""A park or pause stamp as people read it (j478 F4): today's local time alone, another day's with its date."""
from __future__ import annotations

from datetime import datetime, tzinfo

from sessions_base import _parse_stamp


def when_text(stamp: str, now: datetime, zone: tzinfo | None = None) -> str:
    """`stamp` (UTC) in local time: `HH:MM` on now's local day, else `YYYY-MM-DD HH:MM`; `?` when unreadable.
    `zone`: the machine's local zone when None (a test pins one)."""
    moment = _parse_stamp(stamp)
    if moment is None:
        return '?'
    local = moment.astimezone(zone)
    return local.strftime('%H:%M' if local.date() == now.astimezone(zone).date() else '%Y-%m-%d %H:%M')
