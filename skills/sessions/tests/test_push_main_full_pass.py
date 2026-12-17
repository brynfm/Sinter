"""`push-main` refuses without a passed full run on the sha it pushes, read from `testing.py status --json`; the
owner's recorded yes (`--unproven-tests d<N>`) stands in. A fake testing.py in the tmp config folder answers: never
the real runner, record, repo or remote."""
import json
import os
from pathlib import Path

import pytest

import sessions
import sessions_push_main as push_main
import sessions_store as store
from helpers import NOW
from land_helpers import commit, edit
from test_land_branch import DB_STAMP, host_view, main_commit, repo, stays_in_tmp  # noqa: F401
from test_push_main import COORDINATOR, OTHER, coordinated, origin, origin_main  # noqa: F401

FAKE = '''import sys, time
if sys.argv[1:] != ['status', '--json']:
    sys.exit(9)
time.sleep({sleep})
sys.stderr.write({stderr!r})
print({stdout!r})
sys.exit({code})
'''
PASS = {'time': '2026-12-15T10:00:00Z', 'passed': True, 'exit': 0, 'full_id': 'f1', 'covered': 2,
        'committed_tree': True}
SYSTEM = {name: os.environ[name] for name in ('SYSTEMROOT', 'PATH') if name in os.environ}  # Python starts on Windows


def fake_testing(repo, runs=None, stdout=None, code=0, stderr='', sleep=0):
    """The config's testing.py: prints `stdout`, else a status holding `runs` as full_by_head."""
    path = Path(repo.env['CLAUDE_CONFIG_DIR']) / 'skills' / 'testing' / 'testing.py'
    path.parent.mkdir(parents=True, exist_ok=True)
    text = stdout if stdout is not None else json.dumps({'version': 1, 'full_by_head': runs or {}})
    path.write_text(FAKE.format(sleep=sleep, stderr=stderr, stdout=text, code=code), encoding='utf-8')


def push(repo, capsys, *words):
    code = sessions.main(['push-main', *words], {**repo.env, **SYSTEM, 'CLAUDE_CODE_SESSION_ID': COORDINATOR}, NOW)
    return code, capsys.readouterr().out


def decide(repo, text, session=COORDINATOR):
    with sessions._writing(repo.main) as conn:
        return f'd{store.add_decision(conn, DB_STAMP, session, text, "docs/x.md", False, None)}'


def refused_line(sha):
    return (f'REFUSED: no passed full run on {sha[:12]}: run testing.py run --full on main, or push-main '
            "--unproven-tests d<N> on the owner's recorded yes. A run with uncommitted changes proves nothing: "
            'commit or stash them (line endings alone: git add --renormalize . and commit), then run testing.py run '
            '--full again. Nothing pushed.')


@pytest.mark.parametrize('case', ['no full run', 'another sha', 'failed', 'failed with exit 2', 'all skipped',
                                  'exit 3', 'exit true', 'content changed mid-run', 'nothing covered',
                                  'not a clean tree'])
def test_no_passed_full_run_on_the_sha_is_refused(repo, origin, capsys, case):
    sha = main_commit(repo)
    runs = {'no full run': {}, 'another sha': {'0' * 40: PASS},
            'failed': {sha: {**PASS, 'passed': False, 'exit': 1}},
            'failed with exit 2': {sha: {**PASS, 'passed': False, 'exit': 2}},
            'all skipped': {sha: {**PASS, 'reason': 'all skipped'}},
            'exit 3': {sha: {**PASS, 'exit': 3}}, 'exit true': {sha: {**PASS, 'exit': True}},
            'content changed mid-run': {sha: {**PASS, 'full_id': None}},
            'nothing covered': {sha: {**PASS, 'covered': 0}},
            'not a clean tree': {sha: {**PASS, 'committed_tree': False}}}[case]
    fake_testing(repo, runs)
    before = origin_main(origin)
    code, out = push(repo, capsys)
    assert code == 1 and out.rstrip().endswith(refused_line(sha)), out
    assert origin_main(origin) == before


@pytest.mark.parametrize('exit_code', [0, 2])
def test_a_passed_full_run_on_the_sha_pushes(repo, origin, capsys, exit_code):
    sha = main_commit(repo)
    fake_testing(repo, {'0' * 40: {**PASS, 'passed': False}, sha: {**PASS, 'exit': exit_code}})
    code, out = push(repo, capsys)
    assert code == 0, out
    assert origin_main(origin) == sha and f'Pushed {sha[:12]} to origin/main.' in out and 'unproven' not in out


def fake_covered(repo, code):
    """The config's testing.py answers `covered BASE SHA` with `code` and `status --json` with an empty record."""
    path = Path(repo.env['CLAUDE_CONFIG_DIR']) / 'skills' / 'testing' / 'testing.py'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('import sys\nif sys.argv[1:2] == ["covered"]:\n    sys.exit(%d)\n'
                    'print(\'{"full_by_head": {}}\')\n' % code, encoding='utf-8')


def test_a_range_whose_commits_each_had_a_passed_job_run_pushes_without_a_full_run(repo, origin, capsys):
    sha = main_commit(repo)
    fake_covered(repo, 0)
    code, out = push(repo, capsys)
    assert code == 0 and origin_main(origin) == sha, out


def test_a_failed_full_run_on_the_sha_beats_a_covered_range(repo, origin, capsys):
    sha = main_commit(repo)
    path = Path(repo.env['CLAUDE_CONFIG_DIR']) / 'skills' / 'testing' / 'testing.py'
    path.parent.mkdir(parents=True, exist_ok=True)
    failed = json.dumps({'full_by_head': {sha: {**PASS, 'passed': False, 'exit': 1}}})
    path.write_text('import sys\nif sys.argv[1:2] == ["covered"]:\n    sys.exit(0)\nprint(%r)\n' % failed,
                    encoding='utf-8')
    before = origin_main(origin)
    code, out = push(repo, capsys)
    assert code == 1 and out.rstrip().endswith(refused_line(sha)) and origin_main(origin) == before, out


def test_a_range_with_an_uncovered_commit_still_needs_the_full_pass(repo, origin, capsys):
    sha = main_commit(repo)
    fake_covered(repo, 1)
    before = origin_main(origin)
    code, out = push(repo, capsys)
    assert code == 1 and out.rstrip().endswith(refused_line(sha)) and origin_main(origin) == before, out


def test_a_dry_run_without_a_full_pass_is_refused_too(repo, origin, capsys):
    sha = main_commit(repo)
    fake_testing(repo, {})
    code, out = push(repo, capsys, '--dry-run')
    assert code == 1 and refused_line(sha) in out and 'would push' not in out, out


@pytest.mark.parametrize('case, why', [
    ('absent', 'testing.py not found'), ('error', 'testing.py status --json exited 3: boom'),
    ('bad json', 'testing.py status --json printed no JSON object'),
    ('not an object', 'testing.py status --json printed no JSON object'),
    ('no field', 'testing.py status --json holds no full_by_head'),
    ('timeout', 'testing.py status --json did not answer in 0.5 s')])
def test_a_lookup_that_cannot_answer_is_refused_with_its_reason(repo, origin, capsys, monkeypatch, case, why):
    sha = main_commit(repo)
    if case == 'error':
        fake_testing(repo, stdout='', code=3, stderr='Traceback\nboom\n')
    elif case == 'bad json':
        fake_testing(repo, stdout='{"full_by_head": ')
    elif case == 'not an object':
        fake_testing(repo, stdout='[1, 2]')
    elif case == 'no field':
        fake_testing(repo, stdout=json.dumps({'version': 1, 'last_full': {'head': sha, **PASS}}))
    elif case == 'timeout':
        monkeypatch.setattr(push_main, 'STATUS_TIMEOUT_SECONDS', 0.5)
        fake_testing(repo, {sha: PASS}, sleep=5)
    before = origin_main(origin)
    code, out = push(repo, capsys)
    assert code == 1, out
    assert f'REFUSED: cannot check the full pass on {sha[:12]}: {why}' in out and out.rstrip().endswith(
        'Nothing pushed.'), out
    assert origin_main(origin) == before


@pytest.mark.parametrize('case, why', [('missing id', 'no such decision'), ('other session', 'not recorded by the '
                                       'coordinator'), ('the protected ok', 'its text is not "push-ok'),
                                       ('another sha', 'its text is not "push-ok')])
def test_unproven_tests_without_the_recorded_yes_is_refused(repo, origin, capsys, case, why):
    sha = main_commit(repo)
    ok = {'missing id': lambda: 'd999', 'other session': lambda: decide(repo, f'push-ok {sha} unproven-tests', OTHER),
          'the protected ok': lambda: decide(repo, f'push-ok {sha}'),
          'another sha': lambda: decide(repo, f'push-ok {"0" * 40} unproven-tests')}[case]()
    fake_testing(repo, {sha: PASS})  # a pass does not make a bad OK good
    before = origin_main(origin)
    code, out = push(repo, capsys, '--unproven-tests', ok)
    assert code == 1 and f'--unproven-tests {ok}: ' in out and why in out, out
    assert out.rstrip().endswith('. Nothing pushed.') and origin_main(origin) == before


def test_unproven_tests_on_the_recorded_yes_pushes_without_asking_the_record(repo, origin, capsys):
    sha = main_commit(repo)
    ok = decide(repo, f'push-ok {sha} unproven-tests')  # no testing.py at all: the check is skipped
    code, out = push(repo, capsys, '--unproven-tests', ok)
    assert code == 0, out
    assert origin_main(origin) == sha
    assert f"Pushed {sha[:12]} to origin/main; tests: unproven (owner's yes)." in out


def test_protected_and_unproven_both_show_on_the_push_line(repo, origin, capsys):
    edit(repo.main, 'hooks/x', 'changed\n')
    sha = commit(repo.main, 'protected work')
    covered, unproven = decide(repo, f'push-ok {sha}'), decide(repo, f'push-ok {sha} unproven-tests')
    code, out = push(repo, capsys, '--protected-ok', covered, '--unproven-tests', unproven)
    assert code == 0, out
    assert f"Pushed {sha[:12]} to origin/main, covered by {covered}; tests: unproven (owner's yes)." in out


def fake_main_plan(repo, plan, since=None, code=0):
    """An uncovered range; `run --main --plan --json` answers `plan`, `run --since .. --plan --json` answers `since`
    (default: the same plan); the record holds no full run."""
    path = Path(repo.env['CLAUDE_CONFIG_DIR']) / 'skills' / 'testing' / 'testing.py'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('import sys\nif sys.argv[1:2] == ["covered"]:\n    sys.exit(1)\n'
                    'if sys.argv[1:2] == ["run"]:\n    print({"--main": %r, "--since": %r}[sys.argv[2]])\n'
                    '    sys.exit(%d)\nprint(\'{"full_by_head": {}}\')\n'
                    % (json.dumps(plan), json.dumps(since if since is not None else plan), code), encoding='utf-8')


def test_an_uncovered_range_whose_main_tier_and_touched_targets_all_passed_pushes_without_a_full_run(repo, origin, capsys):
    sha = main_commit(repo)
    fake_main_plan(repo, {'selected': ['guard', 'publish'], 'reused': [{'name': 'publish'}, {'name': 'guard'}]})
    code, out = push(repo, capsys)
    assert code == 0 and origin_main(origin) == sha, out


@pytest.mark.parametrize('plan, since, code', [
    ({'selected': ['guard', 'publish'], 'reused': [{'name': 'guard'}]}, None, 0),  # a main target still to run
    ({'selected': [], 'reused': []}, None, 0),  # no main tier
    ({'selected': ['guard'], 'reused': [{'name': 'guard'}]}, None, 2),  # the planner failed
    ({'selected': ['guard'], 'reused': [{'name': 'guard'}]}, {'selected': ['sessions'], 'reused': []}, 0),
    # a main tier all passed, but the uncovered commit's own target did not run at this content
    ({'selected': ['guard'], 'reused': [{'name': 'guard'}]}, {'selected': [], 'reused': []}, 0),
    # the uncovered commit touches a path no target reads: nothing tested it
    ({'selected': ['guard'], 'reused': [{'name': 'guard'}]},
     {'full': True, 'selected': ['sessions'], 'reused': [{'name': 'sessions'}]}, 0),  # forced full tier
    ([], None, 0)])
def test_a_main_tier_not_fully_passed_still_needs_the_full_pass(repo, origin, capsys, plan, since, code):
    sha = main_commit(repo)
    fake_main_plan(repo, plan, since, code)
    before = origin_main(origin)
    result, out = push(repo, capsys)
    assert result == 1 and out.rstrip().endswith(refused_line(sha)) and origin_main(origin) == before, out


def test_a_dirty_main_tree_never_lets_a_main_tier_pass_stand_for_the_sha(repo, origin, capsys):
    sha = main_commit(repo)
    fake_main_plan(repo, {'selected': ['guard'], 'reused': [{'name': 'guard'}]})
    edit(repo.main, 'tools/beta.py', 'uncommitted fix\n')
    before = origin_main(origin)
    code, out = push(repo, capsys)
    assert code == 1 and out.rstrip().endswith(refused_line(sha)) and origin_main(origin) == before, out
