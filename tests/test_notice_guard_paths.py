"""j325 S1 T9 (plan R14, Ruling F17): the SessionStart notice hook rewrites the guard's marked-path list through the
installed sessions.py, inside a budget of 1 s or less, and says nothing about it. A stand-in sessions.py records how it
was called; config root, home and cwd are temp folders."""
import importlib.util
import json
import os
import subprocess
import sys

from helpers import ROOT

HOOK = ROOT / 'hooks' / 'sinter-notice.py'
STAND_IN = ('import json, os, sys, pathlib\n'
            'state = pathlib.Path(os.environ["CLAUDE_CONFIG_DIR"]) / "sinter"\n'
            'state.mkdir(parents=True, exist_ok=True)\n'
            '(state / "guard-paths.json").write_text(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd()}))\n'
            'print("guard paths: written")\n')
# j332: the run widens the budget (a loaded machine starts Python slowly); the constant itself is checked apart.
LOADER = ('import importlib.util, sys\n'
          'spec = importlib.util.spec_from_file_location("sinter_notice_hook", sys.argv[1])\n'
          'hook = importlib.util.module_from_spec(spec)\n'
          'spec.loader.exec_module(hook)\n'
          'hook.GUARD_PATHS_SECONDS = 25\n'
          'sys.exit(hook.main())\n')


def load_hook():
    spec = importlib.util.spec_from_file_location('sinter_notice_hook', HOOK)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    return hook


def test_guard_paths_refreshed_by_session_start_hook(tmp_path):
    assert 0 < load_hook().GUARD_PATHS_SECONDS <= 1  # F17: inside the hook's time budget
    claude, home = tmp_path / 'claude', tmp_path / 'home'
    script = claude / 'skills' / 'sessions' / 'sessions.py'
    script.parent.mkdir(parents=True)
    script.write_text(STAND_IN, encoding='utf-8')
    cwd = home / 'project'
    (cwd / '.git').mkdir(parents=True)
    (cwd / '.sinter').mkdir()  # a marked git tree: no nudge line
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(claude), 'USERPROFILE': str(home), 'HOME': str(home)}
    done = subprocess.run([sys.executable, '-I', '-c', LOADER, str(HOOK)], input=b'{}', capture_output=True, env=env,
                          cwd=cwd, timeout=60)
    assert (done.returncode, done.stdout) == (0, b'')  # the refresh says nothing
    written = json.loads((claude / 'sinter' / 'guard-paths.json').read_text(encoding='utf-8'))
    assert written['argv'] == ['privacy', 'guard-paths']
    assert os.path.normcase(written['cwd']) == os.path.normcase(str(cwd))  # the session's folder: its repo is listed


def test_guard_paths_timeout_says_one_line(tmp_path):
    """Review F3: a refresh past its budget leaves the list as it was: one line says so. No guard reads the list since
    the guard cut (it feeds trust setup's known projects): the line claims no protection."""
    claude, home = tmp_path / 'claude', tmp_path / 'home'
    script = claude / 'skills' / 'sessions' / 'sessions.py'
    script.parent.mkdir(parents=True)
    script.write_text('import time\ntime.sleep(30)\n', encoding='utf-8')
    cwd = home / 'project'
    (cwd / '.git').mkdir(parents=True)
    (cwd / '.sinter').mkdir()  # a marked git tree: no nudge line
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(claude), 'USERPROFILE': str(home), 'HOME': str(home)}
    loader = LOADER.replace('GUARD_PATHS_SECONDS = 25', 'GUARD_PATHS_SECONDS = 0.001')  # never enough to start Python
    done = subprocess.run([sys.executable, '-I', '-c', loader, str(HOOK)], input=b'{}', capture_output=True, env=env,
                          cwd=cwd, timeout=60)
    lines = done.stdout.decode('utf-8').splitlines()
    assert done.returncode == 0
    assert len(lines) == 1, lines
    assert 'privacy guard-paths' in lines[0] and 'not refreshed' in lines[0]
    said = lines[0].split('`')[0]  # the words before the command (its path holds this test's name)
    assert 'guard' not in said.replace('guard-paths.json', '') and 'trust setup' in said
