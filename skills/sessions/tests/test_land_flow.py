"""Whole flow, a group of its own (j208 T6, landing-gate spec Tests): two real lanes land through the gate on real git,
`--open` to `--close`. Everything under tmp_path; the runner is a stub testing.py in a tmp config root, run by the real
run_tests, never the real testing.py."""
import json
import os

import pytest

import sessions_land_run as land_run
import sessions_land_state as land_state
from helpers import git
from land_helpers import NL, commit, edit, git_ok, land, lane_repo, land_stays_in_tmp

TOTAL = 'total 0.1 s: 1 pass, 0 reused; flags: none'
STUB = NL.join([
    'import json, os, sys',
    'with open(os.environ["LAND_FLOW_LOG"], "a", encoding="utf-8") as log:',
    '    log.write(json.dumps({"cwd": os.getcwd(), "argv": sys.argv[1:]}) + chr(10))',
    f'print({TOTAL!r})',
    'sys.exit(0)',
    ''])


@pytest.fixture(autouse=True)
def stays_in_tmp(tmp_path, monkeypatch):
    land_stays_in_tmp(tmp_path, monkeypatch)


def test_two_lanes_land_through_the_gate(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)
    config = tmp_path / 'config'
    stub = config / 'skills' / 'testing' / 'testing.py'
    stub.parent.mkdir(parents=True)
    stub.write_text(STUB, encoding='utf-8')
    log = tmp_path / 'stub-log.jsonl'
    repo.env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(config), 'LAND_FLOW_LOG': str(log)}
    assert land_run.runner_path(repo.env) == stub  # the config copy, not an installed sibling

    assert land(repo, '--open', 'plan.md', '1') == 0
    edit(repo.lanes['a1'], 'tools/alpha.py', 'alpha = 2' + NL)
    commit(repo.lanes['a1'], 'alpha work')
    edit(repo.lanes['a2'], 'tools/beta.py', 'beta = 2' + NL)
    tip_two = commit(repo.lanes['a2'], 'beta work')
    assert land(repo, '--agents', 'plan.md', '1', '1=a1', '2=a2') == 0
    assert land(repo, 'plan.md', '1', '--tests', 'on') == 0
    head_after_one = git_ok(repo.main, 'rev-parse', 'HEAD')
    assert land(repo, 'plan.md', '2', '--tests', 'on') == 0
    assert land(repo, '--close', 'plan.md', '1') == 0

    subjects = git_ok(repo.main, 'log', '--format=%s', repo.base + '..HEAD').splitlines()
    assert subjects == ['beta work', 'alpha work']
    head = git_ok(repo.main, 'rev-parse', 'HEAD')
    assert head != tip_two  # lane 2 was rebased onto lane 1's landing
    assert git_ok(repo.main, 'rev-parse', 'refs/heads/worktree-agent-a2') == head
    tip_one = git_ok(repo.main, 'rev-parse', 'refs/heads/worktree-agent-a1')
    assert tip_one == head_after_one
    assert git(repo.main, 'merge-base', '--is-ancestor', tip_one, 'HEAD').returncode == 0  # lane 1 kept on main
    folder = repo.main / '.git' / land_state.STATE_FOLDER
    assert not (folder / land_state.RECORD_NAME).exists()
    assert not (folder / land_state.LOCK_NAME).exists()
    output = repo.main / 'temp' / 'batch1-task-1-land.txt'
    assert TOTAL in output.read_text(encoding='utf-8')
    asked = [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines()]
    assert {call['argv'][0] for call in asked} == {'run', 'shape'}  # shape: the count of new tests at each landing
    calls = [call for call in asked if call['argv'][0] == 'run']
    assert [os.path.realpath(call['cwd']) for call in calls] == [os.path.realpath(repo.lanes['a1']),
                                                                 os.path.realpath(repo.lanes['a2'])]
    assert calls[0]['argv'] == ['run', '--since', repo.base]
    assert calls[1]['argv'] == ['run', '--since', head_after_one]
