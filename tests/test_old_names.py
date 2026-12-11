"""Old/new name constants differ (canary before and after the rename) and the installer loads by path only."""
import inspect
import sys
from pathlib import Path

from helpers import INSTALLER_FILE, installer_kwargs, load_installer
from sinterlib import old_names


def test_every_old_new_pair_differs():
    pairs = {name[4:]: (getattr(old_names, name), getattr(old_names, 'NEW_' + name[4:]))
             for name in dir(old_names) if name.startswith('OLD_') and hasattr(old_names, 'NEW_' + name[4:])}
    assert {'STATE', 'MARKETPLACE', 'EXTENSION', 'PRODUCT', 'INSTALLER', 'ENV_PREFIX'} <= set(pairs)
    assert [name for name, (old, new) in pairs.items() if old == new] == []
    assert old_names.OLD_PRODUCT != old_names.NEW_PRODUCT


def test_load_installer_by_path(tmp_path):
    before = set(sys.modules)
    module = load_installer()
    assert callable(module.main)
    assert Path(INSTALLER_FILE).stem not in set(sys.modules) - before
    keywords = installer_kwargs(tmp_path)
    assert list(keywords.values()) == [tmp_path]
    assert set(keywords) <= set(inspect.signature(module.main).parameters)


def test_new_session_prefix_is_the_session_code():
    """Owner decision 2026-12-06: sessions go by the code sntr (`sntr dev`), not the product word. Migrate renames
    `<old> <role>` to it, rollback back; test_rename_after keeps the sessions skill's NAME_PREFIX equal."""
    assert old_names.NEW_SESSION_PREFIX == 'sntr '
