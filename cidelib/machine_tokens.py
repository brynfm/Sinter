"""Old product tokens in a machine list (before the rename of the product), mapped to the new ones as the list loads.

A person's own list (machine.local.json, install --machine-file) keeps working: `{oldname}` placeholders and
`@oldname-mods` plugin sources are replaced inside any string, the extension ids when they are the whole string. The
list file is never rewritten here; the note names it so the person can update it."""
from __future__ import annotations

from typing import Any

from cidelib.old_names import OLD_MACHINE_TOKENS

MACHINE_TOKENS_NOTE = 'Old names in {file} were read as the new ones; update that file to stop this note.'


def map_old_tokens(data: Any) -> tuple[Any, bool]:
    """`data` with every OLD_MACHINE_TOKENS token replaced, and whether any was."""
    if isinstance(data, str):
        if data in OLD_MACHINE_TOKENS:
            return OLD_MACHINE_TOKENS[data], True
        found = data
        for old, new in OLD_MACHINE_TOKENS.items():
            if old[:1] in '{@':
                found = found.replace(old, new)
        return found, found != data
    if isinstance(data, list):
        pairs = [map_old_tokens(item) for item in data]
        return [item for item, _ in pairs], any(changed for _, changed in pairs)
    if isinstance(data, dict):
        pairs = {key: map_old_tokens(item) for key, item in data.items()}
        return {key: item for key, (item, _) in pairs.items()}, any(changed for _, changed in pairs.values())
    return data, False
