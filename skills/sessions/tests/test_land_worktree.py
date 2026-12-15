"""`land --branch` for worktree branches, j<N>[-slug] and worktree-agent-<id> (j562): which names, merge commits
refused, and the coordinator's recorded OK for protected paths. Same tmp repo as test_land_branch."""
from types import SimpleNamespace

import pytest

import sessions
import sessions_digest
import sessions_land_branch as branch_land
import sessions_land_worktree as worktree
import sessions_store as store
from helpers import NOW
from land_helpers import commit, edit, git_ok
from sessions_base import Refusal
from sessions_land_state import LandError
from test_land_branch import (DB_STAMP, common, head_of, host_view, main_commit, main_state, never,  # noqa: F401
                              passing, repo, stays_in_tmp)

COORDINATOR = '11111111-1111-1111-1111-111111111111'
AUTHOR = '22222222-2222-2222-2222-222222222222'


@pytest.fixture(autouse=True)
def coordinated(monkeypatch):
    monkeypatch.setattr(worktree, 'project_coordinator', lambda project: SimpleNamespace(holder=COORDINATOR))
    monkeypatch.setattr(worktree, 'find_caller', lambda root, env, need_records: SimpleNamespace(
        session_id=env.get('CLAUDE_CODE_SESSION_ID', AUTHOR)))


def branch_commit(repo, branch, path='tools/alpha.py', text='job', message='job work'):
    tree = repo.main / '.claude' / 'worktrees' / branch
    if not tree.exists():
        git_ok(repo.main, 'worktree', 'add', '-q', str(tree), '-b', branch)
    edit(tree, path, text + '\n')
    return commit(tree, message)


def land(repo, branch, sha, protected_ok=False, ok=None, runner=passing, caller=AUTHOR):
    env = {**repo.env, 'CLAUDE_CODE_SESSION_ID': caller}
    return branch_land.land_branch(repo.main.resolve(), branch, sha, env, NOW, protected_ok, runner, ok=ok)


def refused(repo, branch, sha, **options):
    before = main_state(repo)
    with pytest.raises(LandError) as caught:
        land(repo, branch, sha, runner=never, **options)
    assert caught.value.code == 1 and main_state(repo) == before, str(caught.value)
    return str(caught.value)


def decide(repo, sha, session=COORDINATOR, text=None):
    with sessions._writing(repo.main) as conn:
        return f'd{store.add_decision(conn, DB_STAMP, session, text or f"OK to land {sha[:8]}", "j7", False, None)}'


@pytest.mark.parametrize('branch', ['j7', 'j7-fix-up', 'worktree-agent-a1b2c3'])
def test_a_worktree_branch_lands_and_keeps_its_own_record(repo, branch):
    sha = branch_commit(repo, branch)
    main_commit(repo)
    line = land(repo, branch, sha)[-1]
    assert line.startswith(f'{branch}: landed {sha} on ')
    assert git_ok(repo.main, 'log', '--format=%s', '-2').splitlines() == ['job work', 'main moved']
    assert branch_land.branch_record_path(common(repo), branch, 'wt').is_file()
    assert not branch_land.branch_record_path(common(repo), branch).exists()
    assert 'landed already' in refused(repo, branch, sha)


@pytest.mark.parametrize('branch', ['main', 'refs/heads/j7', 'j7/../x', 'jx', 'J7', 'j7-Fix', 'j7~1', 'j7@{1}',
                                    'worktree-agent-', 'worktree-agent-x/y', 'j7-' + 'a' * 33, 'feature'])
def test_other_names_are_refused(repo, branch):
    branch_commit(repo, 'j7')
    assert 'is not a branch land takes' in refused(repo, branch, head_of(repo.main))


def test_a_branch_with_a_merge_commit_is_refused(repo):
    branch_commit(repo, 'j7')
    main_commit(repo)
    tree = repo.main / '.claude' / 'worktrees' / 'j7'
    git_ok(tree, 'merge', '-q', '--no-edit', 'main')
    said = refused(repo, 'j7', head_of(tree))
    assert 'merge commits' in said and 'rebase j7 onto' in said


def test_protected_paths_need_the_flag_and_the_coordinators_ok(repo):
    sha = branch_commit(repo, 'j7', 'hooks/guard.py')
    assert 'protected paths' in refused(repo, 'j7', sha)
    assert '--ok d<N>' in refused(repo, 'j7', sha, protected_ok=True)
    assert 'protected paths' in refused(repo, 'j7', sha, ok=decide(repo, sha))  # the id alone is not the flag
    ok = decide(repo, sha)
    line = land(repo, 'j7', sha, protected_ok=True, ok=ok)[-1]
    assert line.endswith(f'protected paths under {ok}: hooks/guard.py')
    record, _ = branch_land.read_branch_record(common(repo), 'j7', 'wt')
    assert record.allowed == [{'sha': sha, 'ok': ok, 'paths': ['hooks/guard.py']}]


@pytest.mark.parametrize('case, why', [('made up', 'no such decision'), ('not an id', 'no such decision'),
                                       ('self', 'not recorded by the coordinator'),
                                       ('another commit', 'does not name this commit'),
                                       ('coordinator lands', 'cannot OK its own landing')])
def test_an_ok_that_does_not_hold_is_refused(repo, case, why):
    sha = branch_commit(repo, 'j7', 'hooks/guard.py')
    options = {'ok': decide(repo, sha)}
    if case == 'made up':
        options['ok'] = 'd999'
    elif case == 'not an id':
        options['ok'] = 'yes'
    elif case == 'self':
        options['ok'] = decide(repo, sha, session=AUTHOR)
    elif case == 'another commit':
        options['ok'] = decide(repo, sha, text='OK to land everything')
    else:
        options['caller'] = COORDINATOR
    assert why in refused(repo, 'j7', sha, protected_ok=True, **options)


@pytest.mark.parametrize('session, mine, records, allowed', [
    (COORDINATOR, False, ['r'], False),  # the id borrowed by another process
    (COORDINATOR, True, ['r'], True),
    (COORDINATOR, None, ['r'], True),  # process check unavailable: by environment
    (COORDINATOR, False, [], True),  # a sandbox reads no records
    (AUTHOR, False, ['r'], True),  # not claiming the role
])
def test_no_decision_is_logged_under_a_borrowed_coordinator_id(monkeypatch, tmp_path, session, mine, records,
                                                               allowed):
    monkeypatch.setattr(sessions_digest, 'project_coordinator', lambda project: SimpleNamespace(holder=COORDINATOR))
    monkeypatch.setattr(sessions_digest, 'find_caller',
                        lambda root, env, need_records: SimpleNamespace(records=records))
    monkeypatch.setattr(sessions_digest, 'coordinator_process', lambda caller, coordinator: mine)
    env = {'CLAUDE_CODE_SESSION_ID': session}
    if allowed:
        sessions_digest._refuse_borrowed_role(tmp_path, env, tmp_path)
    else:
        with pytest.raises(Refusal, match='not its process'):
            sessions_digest._refuse_borrowed_role(tmp_path, env, tmp_path)


def test_the_command_takes_ok(repo, monkeypatch, capsys):
    monkeypatch.setattr(branch_land, 'run_tests', passing)
    sha = branch_commit(repo, 'j7', 'hooks/guard.py')
    words = ['land', '--branch', 'j7', '--commit', sha, '--protected-ok', '--ok', decide(repo, sha)]
    assert sessions.main(words, {**repo.env, 'CLAUDE_CODE_SESSION_ID': AUTHOR}, NOW) == 0, capsys.readouterr().out
    assert 'protected paths under d' in capsys.readouterr().out


def test_a_landing_without_protected_paths_records_no_ok(repo):
    sha = branch_commit(repo, 'j7')
    land(repo, 'j7', sha)
    assert branch_land.read_branch_record(common(repo), 'j7', 'wt')[0].allowed is None
