"""An argument of a printed command. A session (spec G4): its bare name, else its id key. A path or a space's name: one
literal word. Leaf: no sessions_* import, so sessions_base (re-exports command_word) and sessions_harness both take it
without a cycle."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

SHORT_ID = 8  # resolve_session's shortest id key: it matches an id start before any name
# ASCII, bare in PowerShell, POSIX; no leading dash (an option); ':' outside rows; not 8+ hex/dash (resolver: id first)
COMMAND_WORD = re.compile(r'(?![0-9A-Fa-f-]{8,}\Z)[0-9A-Za-z_.][0-9A-Za-z_.:-]*')

BARE_WORD = re.compile(r'(?!-)[\w./:+=-]+')
# PowerShell takes the curly quotes for the straight ones
NOT_IN_DOUBLE = frozenset('"\u201c\u201d\u201e$`\\!')
NOT_IN_SINGLE = frozenset("'\u2018\u2019\u201a\u201b")
UNSEEN = frozenset({'Cc', 'Cf', 'Cs', 'Zl', 'Zp'})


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


def printed_word(text: str, instead: str) -> str:
    """`text` as one literal word in bash and in PowerShell: bare, else in the quotes that keep every character as it
    is. `instead`, a placeholder, where neither does, or where the command would read it as an option. PowerShell 5.1
    hands a program neither a `"` nor a last backslash whole."""
    if BARE_WORD.fullmatch(text):
        return text
    if not text or text.startswith('-') or '"' in text or text.endswith('\\') or any(unicodedata.category(mark) in UNSEEN for mark in text):
        return instead
    held = set(text)
    if not held & NOT_IN_DOUBLE:
        return f'"{text}"'
    return instead if held & NOT_IN_SINGLE else f"'{text}'"
