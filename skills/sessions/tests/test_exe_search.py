"""j582 (j554 final review F11): on Windows CreateProcess searches the parent's current folder for a bare `git` unless
NoDefaultCurrentDirectoryInExePath is set in the parent's environment (probe 2026-12-15, Python 3.13.5, Windows 11:
a git.exe in the current folder ran with the variable unset, PATH's git with it set). Every entry script of the
sessions skill sets it before starting git; the Pi runner and guard_pi.py run under ENV_KEEP-only environments
(sessions_pi_identity), so they set it themselves."""
# testing-select: reads skills/sessions/skill/**/*.py
from __future__ import annotations

import importlib.util
import os
import re
from pathlib import Path
from types import ModuleType

import pytest

import sessions_pi_runner as runner

SKILL = Path(__file__).resolve().parents[1] / 'skill'
GUARD_FILE = SKILL / 'pi' / 'guard_pi.py'
EXE_SEARCH = 'NoDefaultCurrentDirectoryInExePath'
SETS = f"os.environ.setdefault('{EXE_SEARCH}', '1')"
ENTRY = re.compile(r"^if __name__ == '__main__'", re.MULTILINE)
COVERED = ('sessions.py', 'prepush_scan.py', 'privacy_hooks.py', 'sessions_pi_runner.py', 'pi/guard_pi.py',
           'codex_server.py', 'codex_server_child.py')
EXEMPT = {  # entry scripts that start no git; a bare `git` in one fails test_exempt_entry_scripts_start_no_git
    'sessions_placement.py': 'no program started',
    'sessions_pi_server_os.py': 'starts the server by absolute path, ps and taskkill: no git',
    'pi/pi_session_hook.py': 'no program started',
    'store/helper.py': 'isolated helper; starts sudo only',
    'sessions_store_undo.py': 'starts sqlite_recovery with this Python by absolute path: no git',
    'sqlite_recovery.py': 'no program started',
}
BARE_GIT = re.compile(r"""\[\s*['"]git['"]""")


@pytest.fixture
def no_exe_search(monkeypatch: pytest.MonkeyPatch) -> None:
    """The variable absent, restored after: setenv first so teardown puts back whatever the real environment held."""
    monkeypatch.setenv(EXE_SEARCH, 'placeholder')
    monkeypatch.delenv(EXE_SEARCH)


def _entry_scripts() -> list[str]:
    return sorted(path.relative_to(SKILL).as_posix() for path in SKILL.rglob('*.py')
                  if ENTRY.search(path.read_text(encoding='utf-8')))


def test_every_entry_script_classified() -> None:
    assert _entry_scripts() == sorted([*COVERED, *EXEMPT])


@pytest.mark.parametrize('script', COVERED)
def test_covered_entry_script_sets_the_variable(script: str) -> None:
    assert SETS in (SKILL / script).read_text(encoding='utf-8')


@pytest.mark.parametrize('script', sorted(EXEMPT))
def test_exempt_entry_scripts_start_no_git(script: str) -> None:
    assert not BARE_GIT.search((SKILL / script).read_text(encoding='utf-8'))


@pytest.mark.parametrize('hook', ['worktree-create.py', 'worktree-remove.py'])
def test_worktree_hook_main_sets_the_variable_first(hook: str) -> None:
    # both hooks start git from the session's folder: the variable is main()'s first statement
    text = (SKILL.parents[2] / 'hooks' / hook).read_text(encoding='utf-8')
    assert f'def main() -> int:\n    {SETS}' in text


def test_runner_main_sets_the_variable(no_exe_search: None, capsys: pytest.CaptureFixture[str]) -> None:
    assert runner.main([]) == 2
    assert os.environ.get(EXE_SEARCH) == '1'


def _guard() -> ModuleType:
    spec = importlib.util.spec_from_file_location('guard_pi', GUARD_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_guard_main_sets_the_variable(no_exe_search: None, capsys: pytest.CaptureFixture[str]) -> None:
    assert _guard().main('', []) == 0
    assert '"block": true' in capsys.readouterr().out
    assert os.environ.get(EXE_SEARCH) == '1'
