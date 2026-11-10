"""j56 T4: three scripts find CIDE's data folder from their own path. `antigravity_data_dir` is copied into each
(a script runs alone, without CIDE's package): the copies must stay equal."""
import ast
import importlib.util
import sys
from pathlib import Path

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


def load_testing():
    path = SCRIPTS[0]
    spec = importlib.util.spec_from_file_location('testing_for_data_dir', path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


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
