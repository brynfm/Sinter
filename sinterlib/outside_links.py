"""Whether a link that ships leads to files that ship: a copy that follows it takes the content, which no packet holds."""
from __future__ import annotations

import unicodedata

from sinterlib.config import Refusal
from sinterlib.outside_names import SHOWN_NAME, shown
from sinterlib.outside_scan import Tree


def _on_disk(path: str) -> str:
    """Equal for two paths that some disk takes for one."""
    return unicodedata.normalize('NFC', path).casefold()


def refuse_loose_links(tree: Tree) -> None:
    unclear = {_on_disk(path) for path in (*tree.links, *tree.left_out)}
    for path in sorted(tree.links):
        if _is_loose(tree, path, unclear):
            raise Refusal(f'a link to something that does not ship with it: {shown(path)[:SHOWN_NAME]}')


def _is_loose(tree: Tree, path: str, unclear: set[str]) -> bool:
    target, place = tree.targets.get(path, ''), path.split('/')[:-1]  # a submodule has none and so leads to its own folder
    if target.startswith('/'):
        return True
    for step in target.split('/'):
        if step == '..':
            if not place:
                return True
            place.pop()
        elif step not in ('', '.'):
            place.append(step)
            if _on_disk('/'.join(place)) in unclear:  # it could be a link, and `..` behind it another folder
                return True
    found = '/'.join(place)
    if found in tree.hashes:
        return False
    inside = f'{found}/' if found else ''
    # A folder that holds the link itself has no end.
    return path.startswith(inside) or not any(name.startswith(inside) for name in tree.hashes) or \
        any(name.startswith(inside) for name in tree.left_out)
