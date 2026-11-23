"""j151 review M2: the sessions skill's MANAGED_FOLDERS twin (it installs alone, cannot import cidelib) stays equal to
cidelib's."""
import importlib.util

from helpers import ROOT
from cidelib import config


def test_the_skills_managed_folders_equal_cidelibs():
    spec = importlib.util.spec_from_file_location('sessions_setup_twin', ROOT / 'skills/sessions/skill/sessions_setup.py',
                                                  submodule_search_locations=[])
    import sys
    sys.path.insert(0, str(ROOT / 'skills/sessions/skill'))
    try:
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(ROOT / 'skills/sessions/skill'))
    assert module.MANAGED_FOLDERS == config.MANAGED_FOLDERS
