"""Security unit 6 F1, F2: an exe in the starting folder never runs, nor is reported, in place of the real one."""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from sinterlib import process

ROOT = Path(__file__).resolve().parents[1]
LOOKUPS = ('sessions/skill/program_lookup.py', 'knowledge/skill/git_start.py', 'testing/skill/testing_argv.py')
# Lookups that start nothing on Windows: is it there, POSIX only, or a judgement on what another program would start.
NOT_STARTED = ('backup.py', 'sessions_launch.py', 'sessions_pi_identity.py', 'sessions_spaces.py', 'sessions_tokens.py')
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


def lookup(relative, monkeypatch):
    path = ROOT / 'skills' / relative
    monkeypatch.syspath_prepend(str(path.parent))
    spec = importlib.util.spec_from_file_location(f'lookup_{path.stem}', path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module.find_program


@pytest.mark.parametrize('variable', ['set', 'unset'])
@pytest.mark.parametrize('entry', ['', '.', os.path.join('.', '.')])
def test_the_skills_never_start_a_program_found_in_the_starting_folder(tmp_path, monkeypatch, entry, variable):
    """Python 3.10 and 3.11 on Windows put `.` first on a PATH without it, later ones where the variable is unset."""
    here, elsewhere = tmp_path / 'project', tmp_path / 'bin'
    name = 'planted.exe' if sys.platform == 'win32' else 'planted'
    for folder in (here, elsewhere):
        folder.mkdir()
        shutil.copy(sys.executable, folder / name)
    monkeypatch.chdir(here)
    monkeypatch.setenv('NoDefaultCurrentDirectoryInExePath', '1')
    if variable == 'unset':
        monkeypatch.delenv('NoDefaultCurrentDirectoryInExePath')
    in_front = variable == 'unset' and sys.platform == 'win32'  # then this Python itself looks here first
    monkeypatch.setenv('PATH', os.pathsep.join([entry, str(elsewhere)]))
    for find_program in (lookup(relative, monkeypatch) for relative in LOOKUPS):
        found = find_program('planted')
        assert found is None if in_front else os.path.normcase(found) == os.path.normcase(elsewhere / name)
        assert find_program('planted', path=entry + os.pathsep) is None
        assert find_program(os.path.join(os.curdir, name)) is not None  # named with its folder: the caller's choice


def test_the_skills_look_programs_up_in_one_place():
    holders = {path.name for path in (ROOT / 'skills').glob('*/skill/**/*.py')
               if re.search(r'\bshutil\.which\b|^from shutil import', path.read_text(encoding='utf-8'), re.MULTILINE)}
    assert holders == {*NOT_STARTED, 'git_start.py'}  # its copies: test_git_start.py keeps them equal
