"""A session as a printed command's argument (spec G4): its bare name, else its id key. Leaf: no sessions_* import, so
sessions_base (re-exports it) and sessions_harness both take it without a cycle."""
from __future__ import annotations

import re
from collections.abc import Iterable

SHORT_ID = 8  # resolve_session's shortest id key: it matches an id start before any name
# ASCII, bare in PowerShell, POSIX; no leading dash (an option); ':' outside rows; not 8+ hex/dash (resolver: id first)
COMMAND_WORD = re.compile(r'(?![0-9A-Fa-f-]{8,}\Z)[0-9A-Za-z_.][0-9A-Za-z_.:-]*')


def command_word(name: str | None, key: str, pool: Iterable[str] = ()) -> str:
    """`name` when one bare word the resolver reads as that name, else `key` (an id key). Never quoted: no free text
    rides in a command (PowerShell reads look-alike quotes as quotes). `pool`: the ids the resolver searches; a name
    of SHORT_ID+ characters any of them starts with (Pi, Antigravity rows too) is no name."""
    if not name or not COMMAND_WORD.fullmatch(name):
        return key
    folded = name.casefold()
    if len(name) >= SHORT_ID and any(other.casefold().startswith(folded) for other in pool):
        return key
    return name
