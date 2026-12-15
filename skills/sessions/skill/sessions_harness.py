"""Resume lines per harness (j531). Renderer: typed argv items -> one command line; no free text passes."""
import os
import re
import shlex
from dataclasses import dataclass
from typing import Sequence

ITEM_KINDS = ('command', 'flag', 'id', 'verb', 'path')
SHELLS = ('powershell', 'posix')
BARE_TEXT = re.compile(r'[0-9A-Za-z._-]+')
NO_LEADING_DASH = ('command', 'id')  # a leading dash would read as an option


@dataclass(frozen=True)
class Item:
    text: str
    kind: str


def default_shell() -> str:
    return 'powershell' if os.name == 'nt' else 'posix'


def _quote_path(text: str, shell: str) -> str:
    if shell == 'powershell':
        return "'" + text.replace("'", "''") + "'"
    return shlex.quote(text)


def _bare(item: Item) -> str:
    if not BARE_TEXT.fullmatch(item.text):
        raise ValueError(f'{item.kind} item holds characters outside [0-9A-Za-z._-]')
    if item.kind in NO_LEADING_DASH and item.text.startswith('-'):
        raise ValueError(f'{item.kind} item starts with a dash')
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
        words.append(_quote_path(item.text, shell) if item.kind == 'path' else _bare(item))
    return ' '.join(words)
