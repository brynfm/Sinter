"""Store change vectors (data/store_changes): the one place that knows their layout. Every helper test reads them here
(T6 sessions_trust_change, T8 helper.py, T7 helper.ps1 parity).

Layout: `<group>/<vector>/` with group valid | stale | bad; `change.json`; valid and stale add `before/` and `expected/`
store trees and `expected_lines.txt`; bad adds `reason.txt`. A tree's floor files sit under a short name
(`privacy-floor/record.json`): a real one (`git-<40 hex>.json`) puts tracked paths past the 110-character limit
(tests/test_tracked_path_length.py). store_tree gives each the name the store uses, `<project, ':' -> '-'>.json`; a file
whose content names no project keeps its own name (a reset vector's unreadable floor file)."""
import json
from pathlib import Path

VECTORS = Path(__file__).resolve().parent / 'data' / 'store_changes'
FLOORS = 'privacy-floor'


def vectors(group: str) -> list[Path]:
    return sorted(path for path in (VECTORS / group).iterdir() if path.is_dir())


def _store_name(relative: str, data: bytes) -> str:
    folder, _, _name = relative.rpartition('/')
    if folder != FLOORS:
        return relative
    try:
        project = json.loads(data).get('project')
    except (ValueError, AttributeError):
        return relative
    return f'{FLOORS}/{project.replace(":", "-")}.json' if isinstance(project, str) else relative


def store_tree(folder: Path) -> dict[str, bytes]:
    """A vector's before/ or expected/ tree as the store holds it: store-relative name -> bytes; {} when absent."""
    if not folder.exists():
        return {}
    tree: dict[str, bytes] = {}
    for path in folder.rglob('*'):
        if path.is_file():
            data = path.read_bytes()
            name = _store_name(path.relative_to(folder).as_posix(), data)
            assert name not in tree, f'{folder}: two files are the store file {name}'
            tree[name] = data
    return tree


def make_store(folder: Path, store: Path) -> None:
    """A store folder holding a vector's before/ tree under the store's own names (nothing when it has none)."""
    tree = store_tree(folder)
    if not tree:
        return
    store.mkdir(parents=True, exist_ok=True)
    for name, data in tree.items():
        path = store / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
