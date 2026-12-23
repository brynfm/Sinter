"""Install's full-pass line (sinterlib.full_pass): warn, never refuse, when the installed sha has no passed full run.
A fake testing.py in a tmp config answers; tmp git repos hold the sha: never the real config, record or repo. Also
pins push-main's pass rule to install's (one table through both)."""
import importlib
import json
import sys
from pathlib import Path

import pytest

from sinterlib import config, full_pass
from test_proven import NOT_PROVEN, NOW, commit, committed_world, git, proven_line, push, ref, seeds  # noqa: F401

FAKE = '''import sys, time
if sys.argv[1:] != ['status', '--json']:
    sys.exit(9)
time.sleep({sleep})
print({stdout!r})
sys.exit({code})
'''
PASS = {'time': '2026-12-15T10:00:00Z', 'passed': True, 'exit': 0, 'full_id': 'f1', 'covered': 2,
        'committed_tree': True}
SESSIONS_SKILL = Path(__file__).resolve().parent.parent / 'skills' / 'sessions' / 'skill'


@pytest.fixture
def clone(tmp_path):
    """A clone's own top folder with one commit: (folder, sha)."""
    folder = tmp_path / 'Sinter'
    folder.mkdir()
    git(folder, 'init', '-q', '-b', 'main')
    (folder / 'file.txt').write_text('one\n', encoding='utf-8')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'one')
    return folder, git(folder, 'rev-parse', 'HEAD')


def fake_testing(claude, runs=None, stdout=None, code=0, sleep=0):
    """`claude`/skills/testing/testing.py: prints `stdout`, else a status holding `runs` as full_by_head."""
    path = claude / 'skills' / 'testing' / 'testing.py'
    path.parent.mkdir(parents=True, exist_ok=True)
    text = stdout if stdout is not None else json.dumps({'version': 1, 'full_by_head': runs or {}})
    path.write_text(FAKE.format(sleep=sleep, stdout=text, code=code), encoding='utf-8')


def lines(folder, tmp_path, canary=True, harness=config.CLAUDE, dirty=(), extensions_failed=False):
    return full_pass.lines(folder, {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config')}, canary, harness, list(dirty),
                           extensions_failed)


@pytest.mark.parametrize('case', ['no full run', 'another sha', 'failed', 'all skipped', 'exit false',
                                  'content changed mid-run', 'nothing covered', 'not a clean tree'])
def test_no_passed_full_run_on_the_installed_sha_warns_once(clone, tmp_path, case):
    folder, sha = clone
    runs = {'no full run': {}, 'another sha': {'0' * 40: PASS}, 'failed': {sha: {**PASS, 'passed': False, 'exit': 1}},
            'all skipped': {sha: {**PASS, 'reason': 'all skipped'}}, 'exit false': {sha: {**PASS, 'exit': False}},
            'content changed mid-run': {sha: {**PASS, 'full_id': None}},
            'nothing covered': {sha: {**PASS, 'covered': 0}},
            'not a clean tree': {sha: {**PASS, 'committed_tree': False}}}[case]
    fake_testing(tmp_path / 'config', runs)
    assert lines(folder, tmp_path) == [f'Full pass: none on {sha[:12]} (the push batch runs it).']


@pytest.mark.parametrize('exit_code', [0, 2])
def test_a_passed_full_run_on_the_installed_sha_says_nothing(clone, tmp_path, exit_code):
    folder, sha = clone
    fake_testing(tmp_path / 'config', {sha: {**PASS, 'exit': exit_code}})
    assert lines(folder, tmp_path) == []


def test_docs_commits_after_the_push_leave_its_full_run_valid(clone, tmp_path):
    folder, sha = clone
    push(folder, sha)
    (folder / 'docs').mkdir()
    commit(folder, 'a', 'docs/note.md')
    fake_testing(tmp_path / 'config', {sha: PASS})
    assert lines(folder, tmp_path) == []
    commit(folder, 'two')
    head = ref(folder, 'HEAD')
    assert lines(folder, tmp_path) == [f'Full pass: none on {head[:12]} (the push batch runs it).']


@pytest.mark.parametrize('case, why', [
    ('absent', 'testing.py not found at '), ('error', 'testing.py status --json exited 3'),
    ('bad json', 'testing.py status --json printed no full_by_head'),
    ('no field', 'testing.py status --json printed no full_by_head'),
    ('timeout', 'testing.py status --json did not answer in 0.5 s'), ('raises', 'OSError: no interpreter')])
def test_a_lookup_that_cannot_answer_says_unknown(clone, tmp_path, monkeypatch, case, why):
    folder, sha = clone
    claude = tmp_path / 'config'
    if case == 'error':
        fake_testing(claude, stdout='', code=3)
    elif case == 'bad json':
        fake_testing(claude, stdout='{"full_by_head": ')
    elif case == 'no field':
        fake_testing(claude, stdout=json.dumps({'version': 1}))
    elif case == 'timeout':
        monkeypatch.setattr(full_pass, 'STATUS_TIMEOUT_SECONDS', 0.5)
        fake_testing(claude, {sha: PASS}, sleep=5)
    elif case == 'raises':
        def broken(*args, **kwargs):
            raise OSError('no interpreter')
        monkeypatch.setattr(full_pass, '_full_runs', broken)
    (line,) = lines(folder, tmp_path)
    assert line.startswith(f'Full pass: unknown on {sha[:12]} (') and why in line and line.endswith(').'), line


def test_off_the_canary_off_claude_or_outside_a_clone_says_nothing(clone, tmp_path):
    folder, _ = clone
    fake_testing(tmp_path / 'config', {})
    assert lines(folder, tmp_path, canary=False) == []
    assert lines(folder, tmp_path, harness=config.ANTIGRAVITY) == []
    (tmp_path / 'plain').mkdir()
    assert lines(tmp_path / 'plain', tmp_path) == []


@pytest.mark.parametrize('case', ['uncommitted', 'extensions failed'])
def test_no_line_where_the_proof_line_is_silent(clone, tmp_path, case):
    folder, _ = clone
    fake_testing(tmp_path / 'config', {})
    if case == 'uncommitted':
        assert lines(folder, tmp_path, dirty=['rules/one.md']) == []
    else:
        assert lines(folder, tmp_path, extensions_failed=True) == []


def test_a_canary_install_puts_the_line_after_the_proof_line_and_still_passes(tmp_path):
    world = committed_world(tmp_path, canary=True)
    head = ref(world.sinter, 'HEAD')
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)  # no testing.py: unknown
    shown = out.splitlines()
    assert code == 0 and shown[-1] == 'Check: pass', out
    assert shown[-3] == proven_line(head) and shown[-2].startswith(f'Full pass: unknown on {head[:12]} ('), out


def test_a_canary_install_without_a_full_pass_warns_and_still_passes(tmp_path):
    world = committed_world(tmp_path, canary=True)
    world.sinter_file('rules/one.md', '# One\n\nNewer.\n')
    git(world.sinter, 'commit', '-q', '-am', 'two')
    two = ref(world.sinter, 'HEAD')
    fake_testing(world.claude, {'0' * 40: PASS})
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)  # not pushed, no full pass
    shown = out.splitlines()  # the fake testing.py adds a Check note on its own: an unknown file
    assert code == 0 and shown[-1] == 'Check: pass', out
    assert shown[shown.index(NOT_PROVEN) + 1] == f'Full pass: none on {two[:12]} (the push batch runs it).', out


def test_a_canary_install_with_a_full_pass_says_nothing_of_it(tmp_path):
    world = committed_world(tmp_path, canary=True)
    head = ref(world.sinter, 'HEAD')
    push(world.sinter, 'main')
    fake_testing(world.claude, {head: PASS})
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass' and proven_line(head) in out.splitlines(), out
    assert 'Full pass' not in out, out


PIN_TABLE = [  # (entry, passes): the one rule push-main refuses on and install warns on
    (PASS, True), ({**PASS, 'exit': 2}, True), ({**PASS, 'reused': ['a', 'b']}, True), (None, False), ('x', False),
    ({**PASS, 'passed': False}, False), ({**PASS, 'passed': 1}, False), ({**PASS, 'exit': 1}, False),
    ({**PASS, 'exit': True}, False), ({**PASS, 'exit': None}, False), ({**PASS, 'full_id': None}, False),
    ({**PASS, 'full_id': 3}, False), ({**PASS, 'covered': 0}, False), ({**PASS, 'covered': True}, False),
    ({**PASS, 'covered': None}, False), ({**PASS, 'reason': 'all skipped'}, False),
    ({key: value for key, value in PASS.items() if key != 'covered'}, False),
    ({**PASS, 'committed_tree': False}, False), ({**PASS, 'committed_tree': 1}, False),
    ({**PASS, 'committed_tree': None}, False),
    ({key: value for key, value in PASS.items() if key != 'committed_tree'}, False)]


@pytest.mark.parametrize('entry, passes', PIN_TABLE)
def test_push_main_and_install_judge_a_full_line_alike(monkeypatch, entry, passes):
    if str(SESSIONS_SKILL) not in sys.path:
        monkeypatch.syspath_prepend(str(SESSIONS_SKILL))
    push_main = importlib.import_module('sessions_push_main')
    assert push_main.full_passed(entry) is passes and full_pass.passed(entry) is passes
