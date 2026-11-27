"""sessions_land (j208 T3b, landing-gate spec G5, ruling Q3): `land --accept` takes main's foreign changes into the open
batch's record; `land --close` ends the batch. Reached through sessions.main; repos under tmp_path only."""
import json
import os

import pytest

import sessions_land_state as land_state
from helpers import NOW, git, patch_all
from land_helpers import NL, commit, edit, land, lane_repo, land_stays_in_tmp, main_state, plant_lock
from sessions_base import process_creation_time
from sessions_lanes import load_lane_rules

STAMP = NOW.isoformat(timespec='seconds')


@pytest.fixture(autouse=True)
def stays_in_tmp(tmp_path, monkeypatch):
    land_stays_in_tmp(tmp_path, monkeypatch)


@pytest.fixture(autouse=True)
def host_view(monkeypatch):
    """This run's pid view is faked: no test reads /proc, and every system answers alike."""
    patch_all(monkeypatch, 'pid_view', lambda: 'host', raising=False)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    return lane_repo(tmp_path, monkeypatch)


def record_path(repo):
    return repo.main / '.git' / land_state.STATE_FOLDER / land_state.RECORD_NAME


def record(repo):
    return json.loads(record_path(repo).read_bytes())


def said(capsys):
    return capsys.readouterr().out.strip()


def ok(folder, *args):
    ran = git(folder, *args)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout.strip()


def plan(repo):
    return (repo.main / 'plan.md').resolve()


def snapshot_now(repo):
    return land_state.snapshot(repo.main, repo.main / 'plan.md', 1, load_lane_rules(repo.main))


def opened(repo, capsys, *pairs):
    assert land(repo, '--open', 'plan.md', '1') == 0
    if pairs:
        assert land(repo, '--agents', 'plan.md', '1', *pairs) == 0
    said(capsys)


def landing(head, land_base='0' * 40):
    return {'land_base': land_base, 'head': head, 'rebased_from': head, 'tests': 'passed', 'time': STAMP}


def set_lane(repo, task, **changes):
    """The record's lane `task` changed by hand, as T4c's landing writes it."""
    data = record(repo)
    lane = next(lane for lane in data['lanes'] if lane['task'] == task)
    lane.update(changes)
    record_path(repo).write_bytes((json.dumps(data, indent=2) + NL).encode('utf-8'))


def lane_commit(repo, agent='a1', text='lane'):
    edit(repo.lanes[agent], 'tools/alpha.py' if agent == 'a1' else 'tools/beta.py', text + NL)
    return commit(repo.lanes[agent], 'lane work')


def landed_lane(repo):
    """Lane 1 landed by hand: its tip on main (fast-forward) and in the record."""
    tip = lane_commit(repo)
    ok(repo.main, 'merge', '-q', '--ff-only', 'worktree-agent-a1')
    set_lane(repo, '1', state='landed', landings=[landing(tip, repo.base)])
    return tip


# -- --accept ---------------------------------------------------------------------------------------


def test_accept_stores_new_head_and_snapshot(repo, capsys):
    opened(repo, capsys, '1=a1')
    lane_commit(repo)  # a lane's commit not on main: no refusal
    old_snapshot = record(repo)['snapshot']
    edit(repo.main, 'tools/beta.py', 'foreign' + NL)
    new_head = commit(repo.main, 'foreign')
    (repo.main / 'notes.txt').write_text('stray' + NL, encoding='utf-8')
    new_snapshot = snapshot_now(repo)
    assert new_snapshot != old_snapshot
    assert land(repo, '--accept', 'plan.md', '1') == 0
    assert said(capsys) == (f'Batch 1: accepted main {repo.base} -> {new_head}; snapshot {old_snapshot} -> '
                            f'{new_snapshot}')
    data = record(repo)
    assert (data['base'], data['head'], data['snapshot']) == (repo.base, new_head, new_snapshot)
    assert not (repo.main / '.git' / land_state.STATE_FOLDER / land_state.LOCK_NAME).exists()


def test_accept_tree_change_only(repo, capsys):
    opened(repo, capsys)
    old_snapshot = record(repo)['snapshot']
    (repo.main / 'tools' / 'alpha.py').write_text('edited' + NL, encoding='utf-8')
    new_snapshot = snapshot_now(repo)
    assert land(repo, '--accept', 'plan.md', '1') == 0
    assert said(capsys) == (f'Batch 1: accepted main {repo.base} -> {repo.base}; snapshot {old_snapshot} -> '
                            f'{new_snapshot}')
    assert (record(repo)['head'], record(repo)['snapshot']) == (repo.base, new_snapshot)


def test_accept_nothing_changed(repo, capsys):
    opened(repo, capsys, '1=a1')
    lane_commit(repo)
    before = record_path(repo).read_bytes(), record_path(repo).stat().st_mtime_ns
    assert land(repo, '--accept', 'plan.md', '1') == 0
    assert said(capsys) == 'Batch 1: nothing to accept.'
    assert (record_path(repo).read_bytes(), record_path(repo).stat().st_mtime_ns) == before


@pytest.mark.parametrize('move, where', [(('checkout', '-q', '-b', 'other'), 'refs/heads/other'),
                                         (('checkout', '-q', '--detach'), 'a detached HEAD')],
                         ids=['other-branch', 'detached'])
def test_accept_refuses_other_branch(repo, capsys, move, where):
    opened(repo, capsys)
    ok(repo.main, *move)
    state = main_state(repo)
    assert land(repo, '--accept', 'plan.md', '1') == 1
    assert said(capsys) == f'Main is on {where}, the batch opened on refs/heads/main: stop for the owner.'
    assert main_state(repo) == state


def test_accept_refuses_hand_merged_lane(repo, capsys):
    opened(repo, capsys, '1=a1', '2=a2')
    tip = lane_commit(repo)
    ok(repo.main, 'merge', '-q', '--ff-only', 'worktree-agent-a1')
    state = main_state(repo)
    assert land(repo, '--accept', 'plan.md', '1') == 1
    assert said(capsys) == (f"Task 1's branch and main share {tip} since the batch head (a hand merge, or main merged "
                            'into the lane): stop for the owner.')
    assert main_state(repo) == state


def drop_lane_tree(repo, agent):
    """The lane's worktree and branch removed, as `worktrees --clean` or a hand clean-up leaves them."""
    ok(repo.main, 'worktree', 'remove', '--force', '.claude/worktrees/agent-' + agent)
    ok(repo.main, 'branch', '-q', '-D', 'worktree-agent-' + agent)


def foreign_commit(repo, text='foreign'):
    edit(repo.main, 'tools/beta.py', text + NL)
    return commit(repo.main, 'foreign')


def _rewind(repo):
    ok(repo.main, 'reset', '-q', '--hard', repo.base)


def _rewrite(repo):
    ok(repo.main, 'reset', '-q', '--hard', repo.base)
    foreign_commit(repo, 'rewritten')


@pytest.mark.parametrize('spoil', [_rewind, _rewrite], ids=['rewound', 'rewritten'])
def test_accept_refuses_main_reset_or_rewritten(repo, capsys, spoil):
    """Review m1, ruling I1: the recorded head left main's history: stop for the owner, nothing written."""
    opened(repo, capsys)
    foreign_commit(repo)
    assert land(repo, '--accept', 'plan.md', '1') == 0
    old_head = record(repo)['head']
    said(capsys)
    spoil(repo)
    state = main_state(repo)
    assert land(repo, '--accept', 'plan.md', '1') == 1
    assert said(capsys) == (f'Main was reset or rewritten: {old_head} is not an ancestor of HEAD: stop for the owner.')
    assert main_state(repo) == state


def test_accept_skips_lanes_without_a_branch(repo, capsys):
    """Review m5: a lane with no agent, or whose branch is gone, has no commits to compare while HEAD moved."""
    opened(repo, capsys, '1=a1')  # Task 2 never given an agent (final review T3b-r2)
    drop_lane_tree(repo, 'a1')  # Task 1's branch gone
    assert [lane['agent'] for lane in record(repo)['lanes']] == ['a1', None]
    new_head = foreign_commit(repo)
    assert land(repo, '--accept', 'plan.md', '1') == 0
    assert said(capsys).startswith(f'Batch 1: accepted main {repo.base} -> {new_head}; snapshot ')
    assert record(repo)['head'] == new_head


def test_accept_refuses_pending(repo, capsys):
    opened(repo, capsys, '1=a1')
    set_lane(repo, '1', pending=landing(lane_commit(repo), repo.base))
    edit(repo.main, 'tools/beta.py', 'foreign' + NL)
    commit(repo.main, 'foreign')
    state = main_state(repo)
    assert land(repo, '--accept', 'plan.md', '1') == 1
    assert said(capsys) == 'Task 1 has a pending landing: rerun sessions.py land plan.md 1 first.'
    assert main_state(repo) == state


# -- --close ----------------------------------------------------------------------------------------


def test_close_needs_given_up_for_never_landed(repo, capsys):
    opened(repo, capsys, '1=a1', '2=a2')
    state = main_state(repo)
    assert land(repo, '--close', 'plan.md', '1') == 1
    assert said(capsys) == 'Task 1 never landed: land it or --given-up 1.'
    assert land(repo, '--close', 'plan.md', '1', '--given-up', '1') == 1
    assert said(capsys) == 'Task 2 never landed: land it or --given-up 2.'
    assert main_state(repo) == state


def test_close_lane_without_agent_needs_given_up(repo, capsys):
    """A lane never given an agent never ran: it needs --given-up like any never-landed lane (no branch to be gone)."""
    opened(repo, capsys, '1=a1')
    state = main_state(repo)
    assert land(repo, '--close', 'plan.md', '1', '--given-up', '1') == 1
    assert said(capsys) == 'Task 2 never landed: land it or --given-up 2.'
    assert main_state(repo) == state


def test_close_with_given_up_removes_record(repo, capsys):
    opened(repo, capsys, '1=a1', '2=a2')
    assert land(repo, '--close', 'plan.md', '1', '--given-up', '1', '--given-up', '2') == 0
    assert said(capsys) == 'Batch 1 closed: 0 landed, 2 given up.'
    assert not record_path(repo).exists()
    assert not (repo.main / '.git' / land_state.STATE_FOLDER / land_state.LOCK_NAME).exists()


def test_close_landed_lane_removes_record(repo, capsys):
    opened(repo, capsys, '1=a1', '2=a2')
    landed_lane(repo)
    assert land(repo, '--close', 'plan.md', '1', '--given-up', '2') == 0
    assert said(capsys) == 'Batch 1 closed: 1 landed, 1 given up.'
    assert not record_path(repo).exists()


def test_close_branch_gone_removable(repo, capsys):
    opened(repo, capsys, '1=a1', '2=a2')
    drop_lane_tree(repo, 'a2')
    assert land(repo, '--close', 'plan.md', '1', '--given-up', '1') == 0
    assert said(capsys) == ('Batch 1 closed: 0 landed, 1 given up.' + NL
                            + 'Task 2: branch worktree-agent-a2 gone; 0 landings.')
    assert not record_path(repo).exists()


def test_close_refuses_landed_tip_not_on_main(repo, capsys):
    opened(repo, capsys, '1=a1', '2=a2')
    tip = lane_commit(repo)
    set_lane(repo, '1', state='landed', landings=[landing(tip, repo.base)])
    state = main_state(repo)
    assert land(repo, '--close', 'plan.md', '1', '--given-up', '2') == 1
    assert said(capsys) == f"Task 1's landing {tip} is not on main: stop (git log)."
    assert main_state(repo) == state


def test_close_refuses_branch_past_landing(repo, capsys):
    opened(repo, capsys, '1=a1', '2=a2')
    landed_lane(repo)
    lane_commit(repo, text='more')
    state = main_state(repo)
    assert land(repo, '--close', 'plan.md', '1', '--given-up', '2') == 1
    assert said(capsys) == "Task 1's branch moved past its landing: land it again or --given-up 1."
    assert main_state(repo) == state


def test_close_refuses_pending(repo, capsys):
    opened(repo, capsys, '1=a1', '2=a2')
    set_lane(repo, '2', pending=landing(lane_commit(repo, 'a2'), repo.base))
    state = main_state(repo)
    assert land(repo, '--close', 'plan.md', '1', '--given-up', '1', '--given-up', '2') == 1
    assert said(capsys) == 'Task 2 has a pending landing: rerun sessions.py land plan.md 2 first.'
    assert main_state(repo) == state


def test_close_refuses_main_on_another_branch(repo, capsys):
    """Ruling I1 (review m3): close checks main is on the batch's ref first, as accept does."""
    opened(repo, capsys, '1=a1', '2=a2')
    ok(repo.main, 'checkout', '-q', '-b', 'other')
    state = main_state(repo)
    assert land(repo, '--close', 'plan.md', '1', '--given-up', '1', '--given-up', '2') == 1
    assert said(capsys) == ('Main is on refs/heads/other, the batch opened on refs/heads/main: stop for the owner.')
    assert main_state(repo) == state


def test_close_refuses_gone_lane_whose_landing_left_main(repo, capsys):
    """Ruling I1 (review m2): a gone branch with landings is removable only while its last landing is on the ref."""
    opened(repo, capsys, '1=a1', '2=a2')
    tip = landed_lane(repo)
    ok(repo.main, 'reset', '-q', '--hard', repo.base)
    drop_lane_tree(repo, 'a1')
    state = main_state(repo)
    assert land(repo, '--close', 'plan.md', '1', '--given-up', '2') == 1
    assert said(capsys) == f"Task 1's landing {tip} is not on main: stop (git log)."
    assert main_state(repo) == state


def test_close_gone_lane_with_landing_on_main(repo, capsys):
    opened(repo, capsys, '1=a1', '2=a2')
    landed_lane(repo)
    drop_lane_tree(repo, 'a1')
    assert land(repo, '--close', 'plan.md', '1', '--given-up', '2') == 0
    assert said(capsys) == ('Batch 1 closed: 0 landed, 1 given up.' + NL
                            + 'Task 1: branch worktree-agent-a1 gone; 1 landings.')
    assert not record_path(repo).exists()


def test_close_reads_given_up_from_the_command_line_only(repo, capsys):
    """Final review F8: nothing writes state given-up (close removes the record), so close never reads it: a lane is
    given up by --given-up alone."""
    opened(repo, capsys, '1=a1', '2=a2')
    set_lane(repo, '2', state='given-up')
    state = main_state(repo)
    assert land(repo, '--close', 'plan.md', '1', '--given-up', '1') == 1
    assert said(capsys) == 'Task 2 never landed: land it or --given-up 2.'
    assert main_state(repo) == state


@pytest.mark.parametrize('command', ['accept', 'close'])
def test_ancestry_git_error_exit_2(repo, capsys, command):
    """Ledger T3b-r1: `merge-base --is-ancestor` exit 128 (an unknown sha) is git's error, never "not an ancestor"."""
    opened(repo, capsys, '1=a1', '2=a2')
    unknown = 'f' * 40
    if command == 'accept':
        data = record(repo)
        data['head'] = unknown
        record_path(repo).write_bytes((json.dumps(data, indent=2) + NL).encode('utf-8'))
        words = ['--accept', 'plan.md', '1']
    else:
        set_lane(repo, '1', state='landed', landings=[landing(unknown, repo.base)])
        words = ['--close', 'plan.md', '1', '--given-up', '2']
    state = main_state(repo)
    assert land(repo, *words) == 2
    assert said(capsys).startswith(f'git merge-base --is-ancestor {unknown} ')
    assert main_state(repo) == state


def test_close_given_up_unknown_task_exit_2(repo, capsys):
    opened(repo, capsys, '1=a1', '2=a2')
    state = main_state(repo)
    assert land(repo, '--close', 'plan.md', '1', '--given-up', '1', '--given-up', '9') == 2
    assert said(capsys) == '--given-up 9: Task 9 is not in Batch 1 (1, 2).'
    assert main_state(repo) == state


def test_accept_and_close_hold_the_lock(repo, capsys):
    opened(repo, capsys, '1=a1', '2=a2')
    (repo.main / 'tools' / 'alpha.py').write_text('edited' + NL, encoding='utf-8')
    plant_lock(repo.main / '.git', os.getpid(), process_creation_time(os.getpid()))
    state = main_state(repo)
    assert land(repo, '--accept', 'plan.md', '1') == 75
    assert 'Landing in progress' in said(capsys)
    assert land(repo, '--close', 'plan.md', '1', '--given-up', '1', '--given-up', '2') == 75
    assert 'Landing in progress' in said(capsys)
    assert main_state(repo) == state
