"""Resume lines per harness (j531). Renderer: typed argv items -> one command line; no free text passes."""
import os
import re
import shlex
from dataclasses import dataclass
from typing import Sequence

ITEM_KINDS = ('command', 'flag', 'id', 'verb', 'path')
SHELLS = ('powershell', 'posix')
# ASCII-only classes + fullmatch: no \w (Unicode look-alikes), no re.match + $ (trailing newline)
BARE_PATTERNS = {
    'command': re.compile('[0-9A-Za-z][0-9A-Za-z._-]*'),  # '.' first = dot-source / source
    'flag': re.compile('[0-9A-Za-z._-]+'),
    'verb': re.compile('[0-9A-Za-z._-]+'),
    'id': re.compile('[0-9A-Za-z][0-9A-Za-z-]*'),  # spec D3; no leading dash
}
# PowerShell reads all five as a single quote; doubling one escapes it (EscapeSingleQuotedStringContent)
POWERSHELL_QUOTES = "'\u2018\u2019\u201a\u201b"
BACKSLASH = chr(92)


@dataclass(frozen=True)
class Item:
    text: str
    kind: str


def default_shell() -> str:
    return 'powershell' if os.name == 'nt' else 'posix'


def _quote_path(text: str, shell: str) -> str:
    # PowerShell 5.1 legacy native-arg passing: drops '' args, leaves " unescaped, "...\" eats the close
    if not text or '"' in text or text.endswith(BACKSLASH):
        raise ValueError('path is empty, holds a double quote or ends in a backslash')
    if any(ord(character) < 32 or ord(character) == 127 for character in text):
        raise ValueError('path holds a control character')
    if shell == 'powershell':
        return "'" + ''.join(character * 2 if character in POWERSHELL_QUOTES else character
                             for character in text) + "'"
    return shlex.quote(text)


def _bare(item: Item) -> str:
    if not BARE_PATTERNS[item.kind].fullmatch(item.text):
        raise ValueError(f'{item.kind} item holds characters outside its pattern')
    # PowerShell 5.1 splits a native arg that starts with '-' at its first '.'
    if item.text.startswith('-') and '.' in item.text:
        raise ValueError(f'{item.kind} item starts with a dash and holds a dot')
    return item.text


def render(items: Sequence[Item], shell: str) -> str:
    """One command line; raises ValueError on any item that is not one of ITEM_KINDS' safe forms."""
    if shell not in SHELLS:
        raise ValueError(f'unknown shell: {shell!r}')
    if not items or items[0].kind != 'command':
        raise ValueError('first item must be a command')
    words = []
    for item in items:
        if item.kind not in ITEM_KINDS:
            raise ValueError(f'unknown item kind: {item.kind!r}')
        if not isinstance(item.text, str):
            raise ValueError(f'{item.kind} item text is not a string')
        words.append(_quote_path(item.text, shell) if item.kind == 'path' else _bare(item))
    return ' '.join(words)
