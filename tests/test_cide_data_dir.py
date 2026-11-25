"""j56 T4: three scripts find CIDE's data folder from their own path. `antigravity_data_dir` is copied into each
(a script runs alone, without CIDE's package): the copies must stay equal."""
import ast
import functools
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent  # not `helpers`: other suites ship a module of that name

SCRIPTS = (ROOT / 'skills' / 'testing' / 'skill' / 'testing.py',
           ROOT / 'skills' / 'backup' / 'skill' / 'backup.py',
           ROOT / 'skills' / 'sessions' / 'skill' / 'sessions_accounts.py')


def helper_source(path: Path) -> str:
    text = path.read_text(encoding='utf-8')
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef) and node.name == 'antigravity_data_dir':
            return ast.get_source_segment(text, node)
    raise AssertionError(f'{path.name} has no antigravity_data_dir')


def load_from(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look the module up by name while the class is made
    try:
        spec.loader.exec_module(module)
    finally:
        del sys.modules[name]
    return module


@functools.cache
def load_testing():
    """testing.py, run once per session."""
    return load_from(SCRIPTS[0], 'testing_for_data_dir')


def folder_link(target: Path, link: Path):
    """A folder link: a symbolic link, else (Windows without the symlink privilege) a junction, else skip."""
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if sys.platform != 'win32':
            pytest.skip('no symbolic links here')
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)], check=True, capture_output=True)


def test_copies_equal():
    first = helper_source(SCRIPTS[0])
    for path in SCRIPTS[1:]:
        assert helper_source(path) == first, path.name


def test_antigravity_layout(tmp_path):
    here = tmp_path / '.gemini' / 'config' / 'plugins' / 'cide' / 'skills' / 'testing' / 'testing.py'
    assert load_testing().antigravity_data_dir(here) == tmp_path / '.gemini' / 'cide'


def test_near_miss_layout_not_antigravity(tmp_path):
    testing = load_testing()
    other = tmp_path / '.gemini' / 'config' / 'plugins' / 'other' / 'skills' / 'x' / 'y.py'
    assert testing.antigravity_data_dir(other) is None
    assert testing.antigravity_data_dir(tmp_path / '.claude' / 'skills' / 'testing' / 'testing.py') is None


def test_a_path_too_short_for_the_layout_is_not_antigravity():
    assert load_testing().antigravity_data_dir(Path('/testing.py')) is None


def test_a_linked_skill_folder_keeps_the_layout(tmp_path):
    """Absolute, never resolved: the plugin's skill folder links elsewhere, the script still finds ~/.gemini/cide."""
    real = tmp_path / 'clone' / 'testing'
    real.mkdir(parents=True)
    for script in SCRIPTS[0].parent.glob('*.py'):  # testing.py imports its sibling modules
        (real / script.name).write_bytes(script.read_bytes())
    linked = tmp_path / '.gemini' / 'config' / 'plugins' / 'cide' / 'skills' / 'testing'
    folder_link(real, linked)
    module = load_from(linked / 'testing.py', 'testing_through_a_link')
    assert module.antigravity_data_dir() == tmp_path / '.gemini' / 'cide'
