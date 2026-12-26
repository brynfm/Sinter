"""I13: kit code imports on Linux CI: no Windows-only API at module level; every rehearsal module imports flat."""
# testing-select: reads rehearsal/*.py
import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
KIT = ROOT / 'rehearsal'
WINDOWS_NAMES = ('windll', 'WinDLL', 'wintypes')
CHECKED = sorted(KIT.glob('*.py')) + [ROOT / 'sinterlib' / 'location.py', ROOT / 'sinterlib' / 'rehearsal_seam.py']


def module_level_windows_names(source: str) -> list[str]:
    """Windows-only names that run at import: anywhere but a function or lambda body (defaults, decorators and
    class bodies run at import too). `getattr(ctypes, 'windll')` counts: the string fails the same way."""
    found: list[str] = []

    def visit(node: ast.AST) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            deferred = node.body if isinstance(node.body, list) else [node.body]
            for child in ast.iter_child_nodes(node):
                if child not in deferred:
                    visit(child)
            return
        names: list[str] = []
        if isinstance(node, ast.Name):
            names = [node.id]
        elif isinstance(node, ast.Attribute):
            names = [node.attr]
        elif isinstance(node, ast.alias):
            names = [*node.name.split('.'), node.asname or '']
        elif isinstance(node, ast.ImportFrom):
            names = (node.module or '').split('.')
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names = [node.value]
        found.extend(f'line {getattr(node, "lineno", "?")}: {name}' for name in names if name in WINDOWS_NAMES)
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(ast.parse(source))
    return found


@pytest.mark.parametrize('path', CHECKED, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_no_windows_api_at_module_level(path):
    assert module_level_windows_names(path.read_text(encoding='utf-8')) == []


@pytest.mark.parametrize('source, caught', [
    ('import ctypes\nKERNEL = ctypes.windll.kernel32\n', True),
    ('import ctypes\nKERNEL = getattr(ctypes, "windll")\n', True),
    ('import ctypes.wintypes\n', True),
    ('from ctypes import wintypes\n', True),
    ('from ctypes.wintypes import DWORD\n', True),
    ('from ctypes import WinDLL\n', True),
    ('import ctypes\ndef f(kernel=ctypes.windll.kernel32):\n    return kernel\n', True),
    ('import ctypes\nclass A:\n    KERNEL = ctypes.windll\n', True),
    ('import ctypes\ndef f():\n    return getattr(ctypes, "windll").kernel32\n', False),
    ('def f():\n    from ctypes import wintypes\n    return wintypes.DWORD\n', False),
    ('import ctypes\nf = lambda: ctypes.windll\n', False),
    ('"""Mentions windll in prose."""\n', False),
])
def test_checker_sees_module_level_use(source, caught):
    assert bool(module_level_windows_names(source)) is caught


@pytest.mark.parametrize('module', sorted(path.stem for path in KIT.glob('*.py')))
def test_every_rehearsal_module_imports(module):
    """Fresh interpreter, flat import as the kit's own modules do (kit folder and repo root on the path)."""
    env = {**os.environ, 'PYTHONPATH': os.pathsep.join([str(KIT), str(ROOT)])}
    result = subprocess.run([sys.executable, '-c', f'import {module}'], cwd=str(KIT), env=env,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
