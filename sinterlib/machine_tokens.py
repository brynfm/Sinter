"""Old product tokens in a machine list (before the rename of the product), read as today's tokens as the list loads.

A person's own list (machine.local.json, install --machine-file) keeps working: the old path placeholder and the old
marketplace in plugin ids are replaced inside any string and any object key (settings.enabledPlugins), the old
marketplace as a whole key (extraKnownMarketplaces only) and the old extension id as a whole string. Each maps to today's
token, never to a fixed new one: before the rename old == today, so nothing changes. Each file is mapped on its own
before the local list is laid over its kind, so the person's old key beats the repo list's today's key; inside one
file today's key beats the old one. Retired extension ids (OLD_RETIRED_EXTENSIONS) stay as written (extensions.RETIRED
reads them) but count as old: the note shows. The list file is never rewritten here; the note names it."""
from __future__ import annotations

from typing import Any

from sinterlib.old_names import OLD_EXTENSION, OLD_MARKETPLACE, OLD_PLACEHOLDER, OLD_RETIRED_EXTENSIONS

# Today's tokens; the rename rewrites them. Owners (pinned by tests/test_config.py): config.load's path values,
# mods/.claude-plugin/marketplace.json "name", extensions.SINTER_EXTENSION.
PLACEHOLDER = 'sinter'
MARKETPLACE = 'sinter-mods'
EXTENSION = 'sinter.sinter'

MARKETPLACES_KEY = 'extraKnownMarketplaces'  # the one object whose keys are marketplace names (review T3-N2)
MACHINE_TOKENS_NOTE = 'Old names in {file} were read as the new ones; update that file to stop this note.'


class _Tables:
    """Old -> today's, unequal pairs only: `inside` any string or key, `whole` strings, `whole_keys` keys of
    MARKETPLACES_KEY's object."""

    def __init__(self) -> None:
        self.inside = _unequal({'{' + OLD_PLACEHOLDER + '}': '{' + PLACEHOLDER + '}',
                                '@' + OLD_MARKETPLACE: '@' + MARKETPLACE})
        self.whole = _unequal({OLD_EXTENSION: EXTENSION})
        self.whole_keys = _unequal({OLD_MARKETPLACE: MARKETPLACE})
        self.retired = {name.casefold() for name in OLD_RETIRED_EXTENSIONS}

    def text(self, value: str, whole: dict[str, str]) -> str:
        found = whole.get(value, value)
        for old, new in self.inside.items():
            found = found.replace(old, new)
        return found


def _unequal(pairs: dict[str, str]) -> dict[str, str]:
    return {old: new for old, new in pairs.items() if old != new}


def map_old_tokens(data: Any) -> tuple[Any, bool]:
    """`data` with every old token read as today's, and whether it held any old name (a retired id counts)."""
    return _mapped(data, _Tables())


def tokens_note(ctx: Any) -> str | None:
    """The one line naming the list file(s) whose old names were read as today's (ctx.tokens_mapped); None: none."""
    return MACHINE_TOKENS_NOTE.format(file=ctx.tokens_mapped) if ctx.tokens_mapped else None


def _mapped(data: Any, tables: _Tables, parent: Any = None) -> tuple[Any, bool]:
    if isinstance(data, str):
        found = tables.text(data, tables.whole)
        return found, found != data or data.casefold() in tables.retired
    if isinstance(data, list):
        pairs = [_mapped(item, tables) for item in data]
        return [item for item, _ in pairs], any(changed for _, changed in pairs)
    if isinstance(data, dict):
        out: dict = {}
        changed = False
        whole_keys = tables.whole_keys if parent == MARKETPLACES_KEY else {}
        for key, item in data.items():
            value, item_changed = _mapped(item, tables, key)
            new_key = tables.text(key, whole_keys) if isinstance(key, str) else key
            changed = changed or item_changed or new_key != key
            if new_key != key and new_key in data:  # today's key in the same file wins over the old one
                continue
            out[new_key] = value
        return out, changed
    return data, False
