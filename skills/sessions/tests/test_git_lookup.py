"""Security unit 6 F2: on Windows, an exe in the folder sessions.py starts from never runs in place of the real one."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1] / 'skill'
CALL = "import sessions, subprocess; print(subprocess.run(['git', '--version'], capture_output=True, text=True).stdout)"


@pytest.mark.skipif(sys.platform != 'win32' or shutil.which('git') is None, reason='Windows lookup, needs git')
def test_a_git_exe_in_the_starting_folder_does_not_run(tmp_path):
    shutil.copy(Path(os.environ['SystemRoot']) / 'System32' / 'whoami.exe', tmp_path / 'git.exe')
    env = {key: value for key, value in os.environ.items() if key.lower() != 'nodefaultcurrentdirectoryinexepath'}
    env['PYTHONPATH'] = str(SKILL)
    done = subprocess.run([sys.executable, '-c', CALL], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    assert 'git version' in done.stdout, done.stdout + done.stderr
