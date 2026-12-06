"""Security unit 6 F1, F2: an exe in the starting folder never runs, nor is reported, in place of the real one."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from sinterlib import process

ROOT = Path(__file__).resolve().parents[1]
CALL = ("import sys; sys.path.insert(0, sys.argv[1]); import sinter; from sinterlib.process import run_bounded; "
        "print(run_bounded(['git', '--version'], timeout=30)[1])")


@pytest.mark.skipif(sys.platform != 'win32' or shutil.which('git') is None, reason='Windows lookup, needs git')
def test_sinter_never_runs_a_git_exe_in_the_starting_folder(tmp_path):
    shutil.copy(Path(os.environ['SystemRoot']) / 'System32' / 'whoami.exe', tmp_path / 'git.exe')
    env = {key: value for key, value in os.environ.items() if key.lower() != 'nodefaultcurrentdirectoryinexepath'}
    done = subprocess.run([sys.executable, '-c', CALL, str(ROOT)], cwd=tmp_path, env=env, capture_output=True,
                          text=True, timeout=60)
    assert 'git version' in done.stdout, done.stdout + done.stderr


def test_which_rejects_a_hit_in_the_starting_folder(tmp_path, monkeypatch):
    """Python 3.10, 3.11 on Windows search the current folder first whatever PATH says."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('PATH', str(tmp_path.parent))
    assert process.which_outside_start('code', lambda name: str(tmp_path / 'code.exe')) is None
    assert process.which_outside_start('code', lambda name: '.\code.exe') is None


def test_which_keeps_a_hit_elsewhere_or_a_starting_folder_on_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    elsewhere = str(tmp_path.parent / 'bin' / 'code.exe')
    monkeypatch.setenv('PATH', str(tmp_path.parent))
    assert process.which_outside_start('code', lambda name: elsewhere) == elsewhere
    assert process.which_outside_start('code', lambda name: None) is None
    monkeypatch.setenv('PATH', str(tmp_path))
    here = str(tmp_path / 'code.exe')
    assert process.which_outside_start('code', lambda name: here) == here
