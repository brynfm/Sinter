"""Old product tokens in a machine list (before the rename of the product), read as today's tokens as the list loads.

A person's own list (machine.local.json, install --machine-file) keeps working: the old path placeholder and the old
marketplace in plugin sources are replaced inside any string, the old extension id when it is the whole string. Each
maps to today's token, never to a fixed new one: before the rename old == today, so nothing changes and no note shows.
Retired extension ids (OLD_RETIRED_EXTENSIONS) are left alone: extensions.RETIRED reads them, before and after. The
list file is never rewritten here; the note names it so the person can update it."""
from __future__ import annotations

from typing import Any

from cidelib.old_names import OLD_EXTENSION, OLD_MARKETPLACE, OLD_PLACEHOLDER

# Today's tokens; the rename rewrites them. Owners (pinned by tests/test_config.py): config.load's path values,
# mods/.claude-plugin/marketplace.json "name", extensions.CIDE_EXTENSION.
PLACEHOLDER = 'cide'
MARKETPLACE = 'cide-mods'
EXTENSION = 'cide.cide'

MACHINE_TOKENS_NOTE = 'Old names in {file} were read as the new ones; update that file to stop this note.'


def read_as() -> tuple[dict[str, str], dict[str, str]]:
    """(tokens replaced inside any string, tokens replaced when the whole string): old -> today's, unequal pairs only."""
    inside = {'{' + OLD_PLACEHOLDER + '}': '{' + PLACEHOLDER + '}', '@' + OLD_MARKETPLACE: '@' + MARKETPLACE}
    whole = {OLD_EXTENSION: EXTENSION}
    return ({old: new for old, new in inside.items() if old != new},
            {old: new for old, new in whole.items() if old != new})


def map_old_tokens(data: Any) -> tuple[Any, bool]:
    """`data` with every old token read as today's, and whether anything changed."""
    inside, whole = read_as()
    return _mapped(data, inside, whole)


def _mapped(data: Any, inside: dict[str, str], whole: dict[str, str]) -> tuple[Any, bool]:
    if isinstance(data, str):
        found = whole.get(data, data)
        for old, new in inside.items():
            found = found.replace(old, new)
        return found, found != data
    if isinstance(data, list):
        pairs = [_mapped(item, inside, whole) for item in data]
        return [item for item, _ in pairs], any(changed for _, changed in pairs)
    if isinstance(data, dict):
        pairs = {key: _mapped(item, inside, whole) for key, item in data.items()}
        return {key: item for key, (item, _) in pairs.items()}, any(changed for _, changed in pairs.values())
    return data, False
