"""harness/antigravity/guard.py's parts: G10 in guard_claudefiles.py, Codex's plain-read test in guard_requests.py,
loaded by path.
One missing or broken -> every call denied, naming it, the raw half included (no guard_windows.py either). Each run is
a copy in tmp_path, never the plugin's folder."""
import json
import os
import shutil
import subprocess
import sys

import pytest

from helpers import ROOT

HARNESS = ROOT / 'harness' / 'antigravity'
# j524: lexer, POSIX parse; j590: the parse's text pass; j784: the git half (G2-G4, shared with Codex)
PARTS = ('guard_names.py', 'guard_claudefiles.py', 'guard_toolfiles.py', 'guard_requests.py', 'guard_lexer.py',
         'guard_reader.py', 'guard_shell.py', 'guard_git_tree.py', 'guard_git_refs.py', 'guard_git.py')
REINSTALL = 'python sinter.py install --harness antigravity --apply'


def payload(command):
    return {'toolCall': {'name': 'run_command', 'args': {'command': command}}}


def run_copy(tmp_path, names, command, broken=None, appended=None):
    """guard.py run as Antigravity runs it (`python -I`), from a folder holding only `names`; `broken`: a part whose
    import raises; `appended`: (file, text) added to that copy's end. HOME at the temp root."""
    scripts = tmp_path / 'scripts'
    scripts.mkdir(parents=True)
    for name in names:
        shutil.copyfile(HARNESS / name, scripts / name)
    if broken:
        (scripts / broken).write_text("raise RuntimeError('a broken part')\n", encoding='utf-8')
    if appended:
        with open(scripts / appended[0], 'a', encoding='utf-8', newline='\n') as copy:
            copy.write(appended[1])
    env = {**os.environ, 'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path), 'PYTHONDONTWRITEBYTECODE': '1'}
    done = subprocess.run([sys.executable, '-I', str(scripts / 'guard.py')], input=json.dumps(payload(command)).encode(),
                          capture_output=True, env=env, cwd=tmp_path, timeout=60)
    assert done.returncode == 0 and done.stderr == b'', done
    return json.loads(done.stdout) if done.stdout else None


def assert_names(said, name):
    assert said and said['decision'] == 'deny', said
    assert name in said['reason'] and REINSTALL in said['reason'], said


@pytest.mark.parametrize('command, missing', [*(('ls', part) for part in PARTS),
                                              ('cat ~/.claude/.credentials.json', 'guard_shell.py')])
def test_a_missing_part_denies_every_call_naming_it(tmp_path, command, missing):
    names = ['guard.py', 'guard_windows.py', *(part for part in PARTS if part != missing)]
    assert_names(run_copy(tmp_path, names, command), missing)


@pytest.mark.parametrize('command', ['ls', 'cat ~/.claude/.credentials.json'])
def test_a_missing_part_denies_on_the_raw_path_too(tmp_path, command):
    """No guard_windows.py (F1: only the raw half runs): a missing part still denies, never allows."""
    names = ['guard.py', *(part for part in PARTS if part != 'guard_shell.py')]
    assert_names(run_copy(tmp_path, names, command), 'guard_shell.py')


@pytest.mark.parametrize('broken, dialect', [*((part, ['guard_windows.py']) for part in PARTS), ('guard_shell.py', [])])
def test_a_part_that_raises_on_import_denies_every_call_naming_it(tmp_path, broken, dialect):
    names = ['guard.py', *dialect, *(part for part in PARTS if part != broken)]
    assert_names(run_copy(tmp_path, names, 'ls', broken), broken)


@pytest.mark.parametrize('part, name', [('guard_claudefiles.py', 'claude_words_refusal'),
                                        ('guard_requests.py', '_plain_read'), ('guard_lexer.py', 'LinearShellLexer'),
                                        ('guard_reader.py', 'read_bash'), ('guard_shell.py', 'segments'),
                                        ('guard_git.py', 'git_rule'), ('guard_git_refs.py', 'private_index')])
def test_a_part_lacking_a_re_exported_name_denies_every_call_naming_it(tmp_path, part, name):
    """M1 (j436 review): a part that loads but lacks a name guard.py re-exports (an older or renamed copy) is broken:
    deny JSON naming it, exit 0, never an ImportError's traceback and exit 1."""
    names = ['guard.py', 'guard_windows.py', *PARTS]
    assert_names(run_copy(tmp_path, names, 'ls', appended=(part, f'del {name}\n')), part)


def test_with_every_part_an_ordinary_command_passes(tmp_path):
    assert run_copy(tmp_path, ['guard.py', 'guard_windows.py', *PARTS], 'ls') is None


def test_with_every_part_but_no_dialect_the_raw_half_still_denies(tmp_path):
    """M4 across the split: G10's raw half needs neither guard_windows.py nor a parse."""
    names = ['guard.py', *PARTS]
    assert 'guard G10' in run_copy(tmp_path, names, 'cat ~/.claude/.credentials.json')['reason']


def test_a_change_of_any_part_picks_the_guards_own_tests():
    """A new part joins both lists: a run is picked by the files a test names."""
    names = {path.name for path in HARNESS.glob('guard*.py')}
    for test in ('test_antigravity_guard.py', 'test_antigravity_guard_growth.py'):
        text = (ROOT / 'tests' / test).read_text(encoding='utf-8')
        assert not [name for name in names if f"'{name}'" not in text], test
