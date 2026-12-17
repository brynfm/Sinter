"""sessions_land_run test runner (j208 T4b, landing-gate spec G7 step 8): runner_path, run_tests, result_text. Never the
real runner or the real Claude config: `here`, the module's folder and the config root all point into tmp_path; the
runner is a stub script the test writes."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import sessions_land_run as land_run
from land_helpers import land_stays_in_tmp
from sessions_base import NO_WINDOW, config_root
from sessions_land_state import LandError

TOTAL = 'total 0.1s: 3 passed'
STUB = '''import json, os, sys
print("noise on stdout")
print("total 0.0s: first", flush=True)
print("noise on stderr", file=sys.stderr)
print("%s")
json.dump({"argv": sys.argv[1:], "cwd": os.getcwd()}, open(sys.argv[0] + ".json", "w"))
sys.exit(3)
''' % TOTAL


def runner_in(root: Path, text: str = '') -> Path:
    path = root / 'testing' / 'testing.py'
    path.parent.mkdir(parents=True)
    path.write_text(text)
    return path


@pytest.fixture(autouse=True)
def stays_in_tmp(tmp_path, monkeypatch):
    land_stays_in_tmp(tmp_path, monkeypatch)


@pytest.fixture
def places(tmp_path, monkeypatch):
    """here = tmp/skills/sessions; config = tmp/cfg/skills; this module's folder faked to here. env: the whole
    environment, as land_lane passes it, with the config root moved."""
    here = tmp_path / 'skills' / 'sessions'
    here.mkdir(parents=True)
    monkeypatch.setattr(land_run, '__file__', str(here / 'sessions_land_run.py'))
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(tmp_path / 'cfg')}
    return here, tmp_path / 'cfg' / 'skills', env


def test_default_here_is_this_modules_folder(tmp_path, monkeypatch):
    """The real __file__: only the looked-up path is asserted (is_file faked), nothing is run."""
    seen: list[Path] = []
    monkeypatch.setattr(Path, 'is_file', lambda self: seen.append(self) or False)
    assert land_run.runner_path({'CLAUDE_CONFIG_DIR': str(tmp_path)}) is None
    here = Path(os.path.abspath(land_run.__file__)).parent
    assert seen[0] == here.parent / 'testing' / 'testing.py'


def test_runner_path_sibling_first(places):
    here, config, env = places
    sibling = runner_in(here.parent)
    runner_in(config)
    assert land_run.runner_path(env, here) == sibling


def test_runner_path_config_second(places):
    here, config, env = places
    assert land_run.runner_path(env, here) is None
    found = runner_in(config)
    assert land_run.runner_path(env, here) == found


def test_runner_path_skips_repo_copy(places):
    here, config, env = places
    repo_copy = here.parent / 'testing' / 'skill' / 'testing.py'
    repo_copy.parent.mkdir(parents=True)
    repo_copy.write_text('')
    assert land_run.runner_path(env, here) is None


def test_run_tests_missing_runner_exit_2(places, tmp_path):
    here, config, env = places
    with pytest.raises(LandError) as caught:
        land_run.run_tests(tmp_path, 'abc', tmp_path / 'out' / 'run.txt', env)
    assert caught.value.code == 2
    text = str(caught.value)
    assert text.startswith('testing.py not found: tried ')
    assert str(here.parent / 'testing' / 'testing.py') in text
    assert str(config / 'testing' / 'testing.py') in text


def test_run_tests_runs_stub(places, tmp_path):
    here, config, env = places
    stub = runner_in(here.parent, STUB)
    tree = tmp_path / 'tree'
    tree.mkdir()
    output = tmp_path / 'deep' / 'er' / 'run.txt'
    code, line = land_run.run_tests(tree, 'abc123', output, env)
    assert (code, line) == (3, TOTAL)
    seen = json.loads(Path(str(stub) + '.json').read_text())
    assert seen['argv'] == ['run', '--since', 'abc123']
    assert Path(seen['cwd']).resolve() == tree.resolve()
    written = output.read_text()
    assert 'noise on stdout' in written and 'noise on stderr' in written and TOTAL in written


@pytest.mark.parametrize('fault', ['output folder', 'interpreter'])
def test_run_tests_os_error_exit_2(places, tmp_path, monkeypatch, fault):
    """The output folder cannot be made (a file in its place), or the interpreter cannot start: one line, exit 2."""
    here, config, env = places
    runner_in(config, STUB)
    output = tmp_path / 'out' / 'run.txt'
    if fault == 'output folder':
        output = tmp_path / 'blocked' / 'run.txt'
        (tmp_path / 'blocked').write_text('a file, not a folder')
    else:
        monkeypatch.setattr(land_run.sys, 'executable', str(tmp_path / 'no-such-python'))
    with pytest.raises(LandError) as caught:
        land_run.run_tests(tmp_path, 'abc', output, env)
    text = str(caught.value)
    assert caught.value.code == 2
    assert text.startswith(f'Cannot run the tests (output {output}): ') and len(text.splitlines()) == 1


def test_config_dir_confined_to_the_test_folder(tmp_path):
    """Final review F6, ledger T4c-r1: code reading os.environ (owner_in_view, a caller env without the key) finds the
    Claude config under tmp_path, and no sandbox flag from the real environment."""
    assert config_root(os.environ).resolve().is_relative_to(tmp_path.resolve())
    assert 'SANDBOX_RUNTIME' not in os.environ


def test_runner_outside_the_test_folder_refused(tmp_path, tmp_path_factory):
    elsewhere = tmp_path_factory.mktemp('elsewhere')
    runner_in(elsewhere / 'skills')
    with pytest.raises(AssertionError, match='outside the test folder'):
        land_run.runner_path({'CLAUDE_CONFIG_DIR': str(elsewhere)}, tmp_path / 'skills' / 'sessions')


def test_run_tests_process_options(places, tmp_path, monkeypatch):
    """Ledger T4b-m4: stdin closed, no timeout (a targeted run takes minutes), no console window, the env whole."""
    here, config, env = places
    runner = runner_in(config)
    seen = []

    def run(command, **options):
        seen.append((command, options))
        return subprocess.CompletedProcess(command, 0)
    monkeypatch.setattr(land_run.subprocess, 'run', run)
    assert land_run.run_tests(tmp_path, 'abc', tmp_path / 'out' / 'run.txt', env) == (0, 'exit 0, no total line')
    [(command, options)] = seen
    assert command == [sys.executable, str(runner), 'run', '--since', 'abc']
    assert options['stdin'] is subprocess.DEVNULL and options['stderr'] is subprocess.STDOUT
    assert options.get('timeout') is None
    assert options['creationflags'] == (NO_WINDOW if sys.platform == 'win32' else 0)
    # j587 T1: the run picks targets from real objects too, never a refs/replace stand-in's paths
    assert options['env'] == {**env, 'GIT_NO_REPLACE_OBJECTS': '1', 'SINTER_JOB': 'none'} and options['cwd'] == tmp_path


@pytest.mark.parametrize('text, code, expect', [
    ('x\nNOTHING TO TEST: no target\ntotal 1s: a\n', 0, 'nothing to test'),
    ('total 1s: a\nmore\ntotal 2s: b  \n', 1, 'total 2s: b'),
    ('just words\n', 3, 'exit 3, no total line'),
    ('', 2, 'exit 2, no total line'),
])
def test_result_text(text, code, expect):
    assert land_run.result_text(text, code) == expect
