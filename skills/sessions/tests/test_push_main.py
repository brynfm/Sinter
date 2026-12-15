"""`sessions.py push-main` (j554): the coordinator pushes main to origin, a fast-forward only, protected paths only on
its recorded `push-ok <sha>`. Same tmp repo as test_land_branch, plus a bare origin under tmp_path: never the real
repo or remote."""
from types import SimpleNamespace

import pytest

import sessions
import sessions_digest
import sessions_land_worktree as worktree
import sessions_push_main as push_main
import sessions_role
import sessions_store as store
from helpers import NOW
from land_helpers import commit, edit, git_ok
from test_land_branch import DB_STAMP, head_of, host_view, main_commit, repo, stays_in_tmp  # noqa: F401

COORDINATOR = '11111111-1111-1111-1111-111111111111'
OTHER = '22222222-2222-2222-2222-222222222222'


@pytest.fixture(autouse=True)
def coordinated(monkeypatch):
    monkeypatch.setattr(worktree, 'project_coordinator', lambda project: SimpleNamespace(holder=COORDINATOR))
    monkeypatch.setattr(worktree, 'coordinator_here', lambda held: True)  # the pusher is the coordinator


@pytest.fixture
def origin(repo, tmp_path):
    """A bare origin under tmp_path holding main as the repo has it now."""
    bare = tmp_path / 'origin.git'
    git_ok(tmp_path, 'init', '-q', '--bare', str(bare))
    git_ok(repo.main, 'remote', 'add', 'origin', str(bare))
    git_ok(repo.main, 'push', '-q', 'origin', 'main:refs/heads/main')
    return bare


def origin_main(origin):
    return git_ok(origin, 'rev-parse', 'refs/heads/main')


def push(repo, capsys, *words, caller=COORDINATOR):
    code = sessions.main(['push-main', *words], {**repo.env, 'CLAUDE_CODE_SESSION_ID': caller}, NOW)
    return code, capsys.readouterr().out


def decide(repo, text, session=COORDINATOR):
    with sessions._writing(repo.main) as conn:
        return f'd{store.add_decision(conn, DB_STAMP, session, text, "docs/x.md", False, None)}'


def test_a_fast_forward_without_protected_paths_pushes_the_sha_with_no_ok(repo, origin, capsys):
    sha = main_commit(repo)
    code, out = push(repo, capsys)
    assert code == 0, out
    assert origin_main(origin) == sha
    assert 'main moved' in out and f'Pushed {sha[:12]} to origin/main.' in out
    assert 'covered by' not in out and 'PROTECTED' not in out


def test_nothing_ahead_is_nothing_to_push(repo, origin, capsys):
    before = origin_main(origin)
    assert push(repo, capsys) == (0, 'Nothing to push.\n')
    assert origin_main(origin) == before


@pytest.mark.parametrize('case', ['origin ahead', 'diverged'])
def test_not_a_fast_forward_is_refused(repo, origin, capsys, case):
    main_commit(repo, path='tools/gamma.py', message='only on origin')
    git_ok(repo.main, 'push', '-q', 'origin', 'main:refs/heads/main')
    git_ok(repo.main, 'reset', '-q', '--hard', 'HEAD~1')
    if case == 'diverged':
        main_commit(repo)
    before = origin_main(origin)
    code, out = push(repo, capsys)
    assert code == 1 and 'REFUSED: not a fast-forward' in out
    assert origin_main(origin) == before


@pytest.mark.parametrize('path', ['hooks/x', 'mods/guard/a', 'sub/CLAUDE.md', '.gitignore', 'mods/foo/hooks/h.ts',
                                  'harness/run.py', 'machines/home.json', 'settings/shared.json', 'rules/a.md',
                                  'AGENTS.md', '.pi/x', 'tools/CLAUDE~1/x'])
def test_a_protected_path_without_an_ok_is_refused_with_the_command_to_run(repo, origin, capsys, path):
    edit(repo.main, path, 'changed\n')
    sha = commit(repo.main, 'protected work')
    before = origin_main(origin)
    code, out = push(repo, capsys)
    assert code == 2, out
    assert f'PROTECTED PATHS:\n{path}\n' in out
    assert (f'REFUSED: protected paths; the coordinator logs sessions.py decided "push-ok {sha}" --where <file>, '
            'then push-main --protected-ok d<N>.') in out
    assert origin_main(origin) == before


def test_a_rename_out_of_a_protected_folder_is_protected(repo, origin, capsys):
    edit(repo.main, 'hooks/guard.py', 'guard\n')
    git_ok(repo.main, 'push', '-q', 'origin', commit(repo.main, 'guard') + ':refs/heads/main')
    git_ok(repo.main, 'mv', 'hooks/guard.py', 'tools/guard.py')
    commit(repo.main, 'moved')
    code, out = push(repo, capsys)
    assert code == 2 and 'hooks/guard.py' in out


def test_the_coordinators_ok_pushes_protected_paths(repo, origin, capsys):
    edit(repo.main, 'hooks/x', 'changed\n')
    sha = commit(repo.main, 'protected work')
    ok = decide(repo, f'push-ok {sha}')
    code, out = push(repo, capsys, '--protected-ok', ok)
    assert code == 0, out
    assert origin_main(origin) == sha
    assert f'Pushed {sha[:12]} to origin/main, covered by {ok}.' in out


@pytest.mark.parametrize('case, why', [('missing id', 'no such decision'), ('not an id', 'no such decision'),
                                       ('other session', 'not recorded by the coordinator'),
                                       ('short sha', 'its text is not "push-ok'),
                                       ('another sha', 'its text is not "push-ok'),
                                       ('a land-ok', 'its text is not "push-ok'),
                                       ('a refusal', 'its text is not "push-ok'),
                                       ('no coordinator', 'no coordinator')])
def test_an_ok_that_does_not_hold_is_refused(repo, origin, capsys, monkeypatch, case, why):
    edit(repo.main, 'hooks/x', 'changed\n')
    sha = commit(repo.main, 'protected work')
    ok = decide(repo, f'push-ok {sha}')
    if case == 'missing id':
        ok = 'd999'
    elif case == 'not an id':
        ok = 'yes'
    elif case == 'other session':
        ok = decide(repo, f'push-ok {sha}', session=OTHER)
    elif case == 'short sha':
        ok = decide(repo, f'push-ok {sha[:12]}')
    elif case == 'another sha':
        ok = decide(repo, f'push-ok {"0" * 40}')
    elif case == 'a land-ok':
        ok = decide(repo, f'land-ok j7 {sha}')
    elif case == 'a refusal':
        ok = decide(repo, f'Rejected: push-ok {sha}')
    else:
        monkeypatch.setattr(worktree, 'project_coordinator', lambda project: None)
    before = origin_main(origin)
    code, out = push(repo, capsys, '--protected-ok', ok)
    assert code == 1, out
    assert out.rstrip().endswith('. Nothing pushed.') and f'--protected-ok {ok}: ' in out and why in out
    assert origin_main(origin) == before


def test_only_the_checked_sha_is_pushed_when_main_moves_meanwhile(repo, origin, capsys, monkeypatch):
    sha = main_commit(repo)
    real = push_main.run_git
    moved = []

    def run_git(folder, *args, **options):
        if args[:1] == ('push',):
            moved.append(main_commit(repo, path='tools/late.py', message='late'))
        return real(folder, *args, **options)
    monkeypatch.setattr(push_main, 'run_git', run_git)
    code, out = push(repo, capsys)
    assert code == 0, out
    assert origin_main(origin) == sha and head_of(repo.main) == moved[0] != sha


def test_a_dry_run_pushes_nothing(repo, origin, capsys):
    edit(repo.main, 'hooks/x', 'changed\n')
    sha = commit(repo.main, 'protected work')
    ok = decide(repo, f'push-ok {sha}')
    before = origin_main(origin)
    code, out = push(repo, capsys, '--protected-ok', ok, '--dry-run')
    assert code == 0, out
    assert f'Dry run: would push {sha[:12]} to origin/main, covered by {ok}.' in out
    assert origin_main(origin) == before
    assert push(repo, capsys, '--dry-run')[0] == 2  # the refusal's exit, no OK
    assert origin_main(origin) == before


def test_power_refused_pushes_nothing(repo, origin, capsys, monkeypatch):
    main_commit(repo)
    monkeypatch.setattr(sessions_role, 'power_refusal', lambda main, power, env: f'REFUSED: no {power} power here.')
    before = origin_main(origin)
    code, out = push(repo, capsys)
    assert code == 1 and 'REFUSED: no push power here.' in out
    assert origin_main(origin) == before


def test_a_linked_worktree_is_refused(repo, origin, capsys, monkeypatch):
    main_commit(repo)
    monkeypatch.chdir(repo.tree)
    before = origin_main(origin)
    code, out = push(repo, capsys)
    assert code == 2 and 'Run push-main from the main tree' in out and 'not a linked worktree' in out
    assert origin_main(origin) == before


def test_no_origin_is_refused(repo, capsys):
    main_commit(repo)
    code, out = push(repo, capsys)
    assert code == 1 and 'git fetch origin failed' in out


def test_the_decided_command_refuses_a_push_ok_from_another_process(repo, monkeypatch, capsys):
    monkeypatch.setattr(sessions_digest, 'project_coordinator', lambda project: SimpleNamespace(holder=COORDINATOR))
    monkeypatch.setattr(sessions_digest, 'coordinator_here', lambda held: False)
    monkeypatch.setattr(sessions_digest, '_session_caller', lambda root, env, need_records:
                        SimpleNamespace(root=repo.main, session_id=COORDINATOR))  # env names the holder: no proof
    words = ['decided', f'push-ok {"a" * 40}', '--where', 'docs/x.md']
    assert sessions.main(words, {**repo.env, 'CLAUDE_CODE_SESSION_ID': COORDINATOR}, NOW) != 0
    assert 'push-ok line is the coordinator\'s: nothing logged' in capsys.readouterr().out
    with sessions._reading(repo.main) as conn:
        assert conn is None or not store.decisions_since(conn, '')


def test_the_coordinators_process_logs_a_push_ok_under_the_holder_id_and_push_main_takes_it(repo, origin, capsys,
                                                                                         monkeypatch):
    monkeypatch.setattr(sessions_digest, 'project_coordinator', lambda project: SimpleNamespace(holder=COORDINATOR))
    monkeypatch.setattr(sessions_digest, 'coordinator_here', lambda held: True)
    monkeypatch.setattr(sessions_digest, '_session_caller', lambda root, env, need_records:
                        SimpleNamespace(root=repo.main, session_id=OTHER))  # a /clear changed the session's id
    edit(repo.main, 'hooks/x', 'changed\n')
    sha = commit(repo.main, 'protected work')
    words = ['decided', f'push-ok {sha}', '--where', 'docs/x.md']
    assert sessions.main(words, {**repo.env, 'CLAUDE_CODE_SESSION_ID': OTHER}, NOW) == 0
    with sessions._reading(repo.main) as conn:
        (row,) = store.decisions_since(conn, '')
    assert row['session'] == COORDINATOR and row['text'] == f'push-ok {sha}'
    capsys.readouterr()
    code, out = push(repo, capsys, '--protected-ok', f'd{row["id"]}')
    assert code == 0, out
    assert origin_main(origin) == sha
