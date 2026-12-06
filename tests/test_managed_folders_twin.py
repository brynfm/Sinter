"""j151 review M2: the sessions skill's MANAGED_FOLDERS twin (it installs alone, cannot import sinterlib) stays equal to
sinterlib's."""
import importlib.util
import sys

from helpers import ROOT
from sinterlib import config


def test_the_skills_managed_folders_equal_sinterlibs():
    spec = importlib.util.spec_from_file_location('sessions_setup_twin', ROOT / 'skills/sessions/skill/sessions_setup.py')
    before = set(sys.modules)
    sys.path.insert(0, str(ROOT / 'skills/sessions/skill'))
    try:
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(ROOT / 'skills/sessions/skill'))
        for name in set(sys.modules) - before:  # the exec imported sibling modules under bare names
            if name.startswith('sessions_'):
                del sys.modules[name]
    assert module.MANAGED_FOLDERS == config.MANAGED_FOLDERS
