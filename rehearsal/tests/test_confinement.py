"""Global Constraints (plan line 20-21): conftest's autouse fixture roots every real-home and temp variable in
tmp_path; rehearsal/ then the repo root lead sys.path."""
import os
import sys
import tempfile
from pathlib import Path

import conftest

CONFINED = ('CLAUDE_CONFIG_DIR', 'HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'TEMP', 'TMP')


def test_environment_roots_point_under_tmp_path(tmp_path):
    for name in CONFINED:
        value = Path(os.environ[name])
        assert value.is_relative_to(tmp_path), name
        assert value.is_dir(), name
    assert Path(tempfile.gettempdir()).is_relative_to(tmp_path)
    assert Path.home().is_relative_to(tmp_path)


def test_rehearsal_folder_then_repo_root_lead_sys_path():
    """pytest's rootdir-relative import puts `rehearsal/tests` itself first; the conftest pair follows it."""
    leading = [entry for entry in sys.path if entry != str(Path(__file__).resolve().parent)][:2]
    assert leading == [str(conftest.KIT), str(conftest.REPO_ROOT)]
