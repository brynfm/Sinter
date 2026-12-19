"""`sessions.py push-main` (j554): the coordinator pushes main to origin, a fast-forward only, protected paths only on
its recorded `push-ok <sha>`. Same tmp repo as test_land_branch, plus a bare origin under tmp_path: never the real
repo or remote."""
import os
import subprocess
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import role_fence
import role_identity as identity
import sessions
import sessions_digest
import sessions_land_worktree as worktree
import sessions_push_good as push_good
import sessions_push_main as push_main
import sessions_push_rights as push_rights
import sessions_role
import sessions_role_store as roles
import sessions_store as store
from helpers import NOW
from land_helpers import commit, edit, git_ok
from test_land_branch import DB_STAMP, head_of, host_view, main_commit, repo, stays_in_tmp  # noqa: F401
from test_role_commands import CLAUDE_WALK

COORDINATOR = '11111111-1111-1111-1111-111111111111'
OTHER = '22222222-2222-2222-2222-222222222222'


@pytest.fixture(autouse=True)
def coordinated(monkeypatch):
    monkeypatch.setattr(worktree, 'project_coordinator', lambda project: SimpleNamespace(holder=COORDINATOR))
    monkeypatch.setattr(worktree, 'coordinator_here', lambda held: True)  # the pusher is the coordinator


@pytest.fixture(autouse=True)
def full_pass(monkeypatch):
    """Every sha asked holds a passed full run: the record check has its own tests (test_push_main_full_pass)."""
    monkeypatch.setattr(push_main, '_full_runs', lambda main, env, sha: {sha: {'passed': True, 'exit': 0,
                                                                          'full_id': 'f', 'covered': 1,
                                                                          'committed_tree': True}})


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
    assert 'Push right: coordinator seat vacant (role show coordinator): role check off.' in out  # j719: no seat


def test_nothing_ahead_is_nothing_to_push(repo, origin, capsys):
    before = origin_main(origin)
    assert push(repo, capsys) == (0, f'Nothing to push.\n{push_good.NOTHING_SOAKED.format(due="")}\n')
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
                                  'AGENTS.md', '.pi/x', 'tools/CLAUDE~1/x', 'skills/sessions/skill/role_fence.py',
                                  'sinter.py', '.mcp.json', 'tools/CLAUDE.local.md', 'docs/GEMINI.md'])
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
        if 'push' in args:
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
    monkeypatch.setattr(sessions_role, 'power_refusal', lambda main, power, env, **checks: f'REFUSED: no {power} power '
                                                                                             'here.')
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
    assert push_main.AFTER_LANDING in out  # j719: a grantee in a worktree lands first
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



# -- push rights (j719 spec Tests 3, 4) ----------------------------------------------------------------------------

@pytest.fixture
def seated(repo, monkeypatch):
    """The coordinator seat bound to COORDINATOR's row; OTHER a Claude session (name acme-other). Walk, console and
    own process faked: no process list read."""
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    monkeypatch.setattr(identity, 'open_console', lambda: None)
    monkeypatch.setattr(sessions_role, '_own_process', lambda root, env: (None, None))
    with sessions._writing(repo.main) as conn:
        rows = {sid: conn.execute('INSERT INTO sessions (conversation_id, name) VALUES (?, ?)', (sid, name)).lastrowid
                for sid, name in ((COORDINATOR, 'acme-coordinator'), (OTHER, 'acme-other'))}
        roles.move_seat(conn, roles.COORDINATOR, None, holder=str(rows[COORDINATOR]), reserved_for=None,
                        fence_hash=None, claim_tip=None, since=DB_STAMP)
    return rows


def rights(repo, *words, caller=COORDINATOR):
    return sessions.main(['push-rights', *words], {**repo.env, 'CLAUDE_CODE_SESSION_ID': caller},
                         datetime.now(timezone.utc))


def grants(repo):
    with sessions._reading(repo.main) as conn:
        return role_fence.push_grants(conn)


def test_a_grant_pushes_its_sha_once_and_a_tip_moved_past_it_is_refused(repo, origin, capsys, seated):
    sha = main_commit(repo)
    assert rights(repo, '--grant', 'coordinator', sha) != 0  # a bare role name: role:coordinator follows the seat
    assert 'use role:coordinator' in capsys.readouterr().out and grants(repo) == []
    assert rights(repo, '--grant', 'acme-other', sha) == 0
    (grant,) = grants(repo)
    assert (grant.to, grant.sha, grant.used) == (str(seated[OTHER]), sha, None)
    code, out = push(repo, capsys, caller=OTHER)
    assert code == 0, out
    assert f'Push right: on grant {grant.id}.' in out and origin_main(origin) == sha
    assert grants(repo)[0].used is not None  # used once
    later = main_commit(repo, path='tools/later.py', message='later')
    assert rights(repo, '--grant', 'acme-other', later) == 0
    latest = main_commit(repo, path='tools/latest.py', message='latest')  # the tip moves past the grant
    capsys.readouterr()
    code, out = push(repo, capsys, caller=OTHER)
    assert code == 1 and f'Main is at {latest[:12]}: ask the coordinator for a grant' in out, out
    assert origin_main(origin) == sha


GRANT_REFUSALS = {'not the tip': 'is not it', 'protected paths, no OK': 'REFUSED: protected paths',
                  'no passed run': 'REFUSED: no passed full run'}


@pytest.mark.parametrize('case', list(GRANT_REFUSALS))
def test_a_grant_runs_push_mains_checks_first_and_writes_nothing_on_a_refusal(repo, origin, capsys, monkeypatch,
                                                                             seated, case):
    """TR-F1: a grant only for a sha push-main would push: main's tip, protected paths OKed, tests passed."""
    if case == 'protected paths, no OK':
        edit(repo.main, 'hooks/x', 'changed\n')
        sha = commit(repo.main, 'protected work')
    else:
        older = main_commit(repo)
        sha = main_commit(repo, path='tools/later.py', message='later')
    if case == 'not the tip':
        sha = older
    if case == 'no passed run':
        monkeypatch.setattr(push_main, '_full_runs', lambda main, env, sha: {})
        monkeypatch.setattr(push_main, '_range_covered', lambda main, env, base, sha: False)
        monkeypatch.setattr(push_main, '_main_passed', lambda main, env, base, sha: False)
    assert rights(repo, '--grant', 'acme-other', sha) != 0
    assert GRANT_REFUSALS[case] in capsys.readouterr().out
    assert grants(repo) == []
    with sessions._reading(repo.main) as conn:
        assert not store.decisions_since(conn, '')


def test_a_revoked_grant_pushes_nothing(repo, origin, capsys, seated):
    sha = main_commit(repo)
    before = origin_main(origin)
    assert rights(repo, '--grant', 'acme-other', sha) == 0
    (grant,) = grants(repo)
    assert rights(repo, '--revoke', grant.id) == 0
    assert grants(repo)[0].used is not None
    capsys.readouterr()
    code, out = push(repo, capsys, caller=OTHER)
    assert code == 1 and 'ask the coordinator for a grant' in out, out
    assert origin_main(origin) == before
    with sessions._reading(repo.main) as conn:
        assert sorted(row['text'].split(':')[0] for row in store.decisions_since(conn, '')) == [
            f'push-rights grant {grant.id}', f'push-rights revoke {grant.id}']


def test_push_rights_writes_refused_for_a_non_coordinator_nothing_written(repo, capsys, monkeypatch):
    monkeypatch.setattr(worktree, 'coordinator_here', lambda held: False)  # no seat, not the coordinator's process
    assert rights(repo, '--grant', 'role:dev', 'a' * 40, caller=OTHER) != 0
    assert 'Nothing written' in capsys.readouterr().out
    assert rights(repo, '--role', 'dev', 'on', caller=OTHER) != 0
    with sessions._reading(repo.main) as conn:
        assert role_fence.push_grants(conn) == [] and role_fence.push_roles(conn) == []
        assert not store.decisions_since(conn, '')


def test_push_rights_writes_refused_for_a_session_not_holding_the_bound_seat(repo, capsys, seated):
    assert rights(repo, '--grant', 'acme-other', 'a' * 40, caller=OTHER) != 0
    assert 'Nothing written' in capsys.readouterr().out
    assert grants(repo) == []
    with sessions._reading(repo.main) as conn:
        assert not store.decisions_since(conn, '')


def test_push_rights_writes_with_the_fence_off_take_the_unbound_check(repo, capsys, monkeypatch, seated):
    """j728 W2 (review T1): an off fence reads the seat as unbound for the writer gate too: a session that is not the
    coordinator's own process is refused, nothing written; the coordinator's process still writes."""
    with sessions._writing(repo.main) as conn:
        store.set_setting(conn, role_fence.ROLE_FENCE_OFF_KEY, [roles.COORDINATOR])
    monkeypatch.setattr(worktree, 'coordinator_here', lambda held: False)
    assert rights(repo, '--role', 'dev', 'on', caller=OTHER) != 0
    assert push_rights.NOT_COORDINATOR in capsys.readouterr().out
    with sessions._reading(repo.main) as conn:
        assert role_fence.push_roles(conn) == [] and not store.decisions_since(conn, '')
    monkeypatch.setattr(worktree, 'coordinator_here', lambda held: True)
    assert rights(repo, '--role', 'dev', 'on') == 0
    with sessions._reading(repo.main) as conn:
        assert role_fence.push_roles(conn) == ['dev']


def index_commit(repo, path, mode='100644', data=b'changed\n', message='index work'):
    """A commit holding `path` written through the index only: names a Windows checkout cannot hold, gitlinks."""
    if mode == '160000':
        target = head_of(repo.main)
    else:
        target = subprocess.run(['git', 'hash-object', '-w', '--stdin'], cwd=repo.main, input=data,
                                capture_output=True, check=True).stdout.decode().strip()
    unchecked = ('-c', 'core.protectNTFS=false')  # a name Windows refuses, held in the index only
    git_ok(repo.main, *unchecked, 'update-index', '--add', '--cacheinfo', f'{mode},{target},{path}')
    git_ok(repo.main, *unchecked, 'commit', '-q', '-m', message)
    return head_of(repo.main)


def bare_main(bare):
    return git_ok(bare, 'rev-parse', 'refs/heads/main')


def test_a_push_url_elsewhere_is_refused_by_the_lease(repo, origin, capsys, tmp_path):
    other = tmp_path / 'other.git'
    git_ok(tmp_path, 'init', '-q', '--bare', str(other))
    git_ok(repo.main, 'push', '-q', str(other), 'main:refs/heads/main')  # behind origin from here on
    main_commit(repo, path='tools/gamma.py', message='on origin')
    git_ok(repo.main, 'push', '-q', 'origin', 'main:refs/heads/main')
    main_commit(repo)
    git_ok(repo.main, 'config', 'remote.origin.pushurl', str(other))
    before, elsewhere = origin_main(origin), bare_main(other)
    code, out = push(repo, capsys)
    assert code == 1 and 'git push failed' in out, out
    assert (origin_main(origin), bare_main(other)) == (before, elsewhere)


@pytest.mark.parametrize('how', ['moved back', 'advanced'])
def test_origin_moving_after_the_check_is_refused(repo, origin, capsys, monkeypatch, how):
    start = origin_main(origin)
    main_commit(repo, path='tools/gamma.py', message='checked base')
    git_ok(repo.main, 'push', '-q', 'origin', 'main:refs/heads/main')
    main_commit(repo)
    real = push_main.run_git
    moved = []

    def run_git(folder, *args, **options):
        if 'push' in args and not moved:
            if how == 'moved back':
                git_ok(origin, 'update-ref', 'refs/heads/main', start)
            else:  # a commit off the checked base, not in main
                base = origin_main(origin)
                other = git_ok(repo.main, 'commit-tree', f'{base}^{{tree}}', '-p', base, '-m', 'elsewhere')
                git_ok(repo.main, 'push', '-q', 'origin', f'{other}:refs/heads/main')
            moved.append(origin_main(origin))
        return real(folder, *args, **options)
    monkeypatch.setattr(push_main, 'run_git', run_git)
    code, out = push(repo, capsys)
    assert code == 1 and 'git push failed' in out, out
    assert origin_main(origin) == moved[0]


def test_a_replace_ref_does_not_hide_a_protected_path(repo, origin, capsys):
    parent = head_of(repo.main)
    edit(repo.main, 'hooks/x', 'changed\n')
    sha = commit(repo.main, 'protected work')
    tree = git_ok(repo.main, 'rev-parse', f'{parent}^{{tree}}')
    fake = git_ok(repo.main, 'commit-tree', tree, '-p', parent, '-m', 'protected work')
    git_ok(repo.main, 'replace', sha, fake)
    before = origin_main(origin)
    code, out = push(repo, capsys)
    assert code == 2 and 'hooks/x' in out, out
    assert origin_main(origin) == before


def test_a_gitlink_hidden_by_diff_config_is_seen(repo, origin, capsys):
    git_ok(repo.main, 'config', 'diff.ignoreSubmodules', 'all')
    index_commit(repo, 'hooks/sub', mode='160000')
    code, out = push(repo, capsys)
    assert code == 2 and 'PROTECTED PATHS:\nhooks/sub\n' in out, out


def test_a_path_with_a_space_is_seen(repo, origin, capsys):
    edit(repo.main, 'hooks/my file.py', 'changed\n')
    commit(repo.main, 'protected work')
    code, out = push(repo, capsys)
    assert code == 2 and 'PROTECTED PATHS:\nhooks/my file.py\n' in out, out


def test_printed_paths_and_log_lines_are_sanitised(repo, origin, capsys):
    index_commit(repo, 'hooks/a\rb', message='subject \x1b[31mred\x1b[0m')
    code, out = push(repo, capsys)
    assert code == 2, out
    assert '\r' not in out and '\x1b' not in out
    assert 'hooks/a\\nb' in out and 'subject [31mred[0m' in out


def test_owner_only_paths_are_marked(repo, origin, capsys):
    for path in ('settings/shared.json', 'tools/CLAUDE.md', '.claude/rules/a.md', '.claude/settings.json',
                 'hooks/x', '.claude/tests.json', 'rules/testing.md', 'AGENTS.md'):  # last two: coordinator's (12-18)
        edit(repo.main, path, 'changed\n')
    commit(repo.main, 'mixed work')
    code, out = push(repo, capsys)
    assert code == 2, out
    assert ("owner-only (the owner's typed yes before the OK): .claude/rules/a.md, .claude/settings.json, "
            'settings/shared.json, tools/CLAUDE.md\n') in out


# -- the good step (j741 D2): origin/good gets the canary's proof once it soaked ----------------------------------------

def prove_good(repo, sha, hours_ago):
    """good -> `sha` with the canary's proven line, its reflog entry dated `hours_ago` before NOW."""
    when = NOW - timedelta(hours=hours_ago)
    env = {**os.environ, 'GIT_COMMITTER_DATE': f'{int(when.timestamp())} +0000'}
    subprocess.run(['git', 'update-ref', '-m', push_good.PROVEN_LINES[0], 'refs/heads/good', sha], cwd=repo.main,
                   check=True, capture_output=True, env=env)


def origin_good(origin):
    ran = subprocess.run(['git', 'rev-parse', '--verify', '-q', 'refs/heads/good'], cwd=origin, capture_output=True,
                         text=True)
    return ran.stdout.strip() or None


def test_main_then_the_soaked_good_is_shared_and_an_equal_one_skipped(repo, origin, capsys):
    first = head_of(repo.main)
    prove_good(repo, first, 30)
    sha = main_commit(repo)
    prove_good(repo, sha, 1)  # still soaking: not shared
    code, out = push(repo, capsys)
    assert code == 0, out
    assert origin_main(origin) == sha and origin_good(origin) == first
    assert f'Pushed {first[:12]} to origin/good (soaked: proven 2026-10-05 14:00 UTC).' in out, out
    code, out = push(repo, capsys)
    assert code == 0 and f'Good: origin/good is at {first[:12]} already; next due 2026-10-07 19:00 UTC.' in out, out
    assert origin_good(origin) == first


def test_no_good_shares_nothing_and_nothing_soaked_says_when(repo, origin, capsys):
    prove_good(repo, head_of(repo.main), 30)
    code, out = push(repo, capsys, '--no-good')
    assert code == 0 and push_good.NO_GOOD in out and origin_good(origin) is None, out
    sha = main_commit(repo)
    prove_good(repo, sha, 2)
    code, out = push(repo, capsys, '--dry-run')
    assert code == 0 and f'Dry run: would push {head_of(repo.main)[:12]} to origin/main.' in out, out
    assert 'Dry run: would push' in out.split('origin/main.')[1] and origin_good(origin) is None, out


def test_a_diverged_origin_good_is_a_warning_after_main_and_refused_with_good_only(repo, origin, capsys):
    first = head_of(repo.main)
    side = git_ok(repo.main, 'commit-tree', f'{first}^{{tree}}', '-p', first, '-m', 'side')
    git_ok(repo.main, 'push', '-q', 'origin', f'{side}:refs/heads/good')
    sha = main_commit(repo)
    prove_good(repo, sha, 30)
    code, out = push(repo, capsys)
    assert code == 0 and origin_main(origin) == sha, out
    assert f'Warning: good not shared: soaked good {sha[:12]} and origin/good {side[:12]} have diverged' in out, out
    code, out = push(repo, capsys, '--good-only')
    assert code == 1 and out.startswith('good not shared: ') and origin_good(origin) == side, out


def test_a_soaked_good_not_in_main_on_origin_is_refused(repo, origin, capsys):
    ahead = main_commit(repo)
    prove_good(repo, ahead, 30)  # main holds it locally, origin/main does not: --good-only pushes no main
    code, out = push(repo, capsys, '--good-only')
    assert code == 1 and 'is not in origin/main' in out and origin_good(origin) is None, out


def test_a_grantee_pushes_main_only(repo, origin, capsys, seated):
    prove_good(repo, head_of(repo.main), 30)
    sha = main_commit(repo)
    assert rights(repo, '--grant', 'acme-other', sha) == 0
    capsys.readouterr()
    code, out = push(repo, capsys, caller=OTHER)
    assert code == 0 and origin_main(origin) == sha, out
    assert push_good.GRANT_ONLY in out and origin_good(origin) is None, out


def test_good_now_shares_local_good_unsoaked_only_on_the_exact_decision(repo, origin, capsys):
    sha = head_of(repo.main)
    prove_good(repo, sha, 0)
    wrong = decide(repo, f'push-ok {sha} unproven-tests')
    code, out = push(repo, capsys, '--good-now', wrong, '--good-only')
    assert code == 1 and f'--good-now {wrong}: its text is not "push-ok {sha} good-now". Nothing pushed.' in out, out
    assert push(repo, capsys, '--good-now', wrong, '--check-good', sha)[0] == 1
    ok = decide(repo, f'push-ok {sha} good-now')
    assert push(repo, capsys, '--good-now', ok, '--check-good', sha) == (
        0, f'OK: {ok} is the coordinator\'s "push-ok {sha} good-now".\n')
    assert push(repo, capsys, '--good-now', ok, '--no-good') == (1, push_good.BOTH + '\n')
    code, out = push(repo, capsys, '--good-now', ok)
    assert code == 0 and f'Pushed {sha[:12]} to origin/good (unsoaked ({ok})).' in out, out
    assert origin_good(origin) == sha


def test_an_unexpected_error_in_the_good_step_is_a_warning_after_main(repo, origin, capsys, monkeypatch):
    """j741 M1: main is out already: a crash in the good step names its class only, exit 0; --good-only exits 1."""
    prove_good(repo, head_of(repo.main), 30)
    sha = main_commit(repo)

    def broken(main):
        raise OSError('C:/Users/Someone/secret')
    monkeypatch.setattr(push_good, '_remote_good', broken)
    code, out = push(repo, capsys)
    assert code == 0 and origin_main(origin) == sha, out
    assert 'Warning: good not shared: the good step failed (OSError).' in out and 'Someone' not in out, out
    code, out = push(repo, capsys, '--good-only')
    assert code == 1 and out == 'good not shared: the good step failed (OSError).\n', out
