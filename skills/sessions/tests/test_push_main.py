"""`sessions.py push-main` (j554): the coordinator pushes main to origin, a fast-forward only, protected paths only on
its recorded `push-ok <sha>`. Same tmp repo as test_land_branch, plus a bare origin under tmp_path: never the real
repo or remote."""
import hashlib
import os
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import role_fence
import role_identity as identity
import sessions
import sessions_digest
import sessions_directory
import sessions_land_worktree as worktree
import sessions_push_good as push_good
import sessions_push_main as push_main
import sessions_push_rights as push_rights
import sessions_role
import sessions_role_store as roles
import sessions_seat
import sessions_store as store
from helpers import NOW, seat_codex
from land_helpers import built_once, commit, edit, git_ok
from test_land_branch import DB_STAMP, head_of, host_view, main_commit, repo, stays_in_tmp  # noqa: F401
from sessions_base import AGREEMENT, DATABASE
from sessions_land_state import LandError
from test_role_claim import CODEX_WALK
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
    def build(made):
        git_ok(tmp_path, 'init', '-q', '--bare', str(made))
        git_ok(repo.main, 'push', '-q', str(made), 'main:refs/heads/main')

    bare = tmp_path / 'origin.git'
    built_once(tmp_path, 'origin.git', bare, build)  # every copy of `repo` starts at one commit
    with open(repo.main / '.git' / 'config', 'a', encoding='utf-8') as config:  # as `remote add` and that push leave it
        config.write(f'[remote "origin"]\n\turl = {bare.as_posix()}\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n')
    tracked = repo.main / '.git' / 'refs' / 'remotes' / 'origin' / 'main'
    tracked.parent.mkdir(parents=True)
    tracked.write_text(repo.start + '\n', encoding='utf-8')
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
    hook = repo.main / '.git' / 'hooks' / 'pre-push'
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho 'pre-push scan: No private names list: names are not checked.' >&2\necho 'other words' >&2\n",
                    encoding='utf-8', newline='\n')
    hook.chmod(0o755)
    code, out = push(repo, capsys)
    assert code == 0, out
    assert origin_main(origin) == sha
    assert 'main moved' in out and f'Pushed {sha[:12]} to origin/main.' in out
    assert 'covered by' not in out and 'PROTECTED' not in out
    assert 'pre-push scan: No private names list' in out and 'other words' not in out  # the hook's
    assert 'Push right: coordinator seat vacant (role show coordinator): role check off.' in out  # j719: no seat


def test_nothing_ahead_is_nothing_to_push(repo, origin, capsys):
    before = origin_main(origin)
    assert push(repo, capsys) == (0, f'Nothing to push.\n{push_good.NOTHING_SOAKED.format(due="")}\n')
    assert origin_main(origin) == before


@pytest.mark.parametrize('case', ['diverged', 'a planted parent', 'shallow'])
def test_not_a_fast_forward_is_refused(repo, origin, capsys, case):
    main_commit(repo, path='tools/gamma.py', message='only on origin')
    git_ok(repo.main, 'push', '-q', 'origin', 'main:refs/heads/main')
    git_ok(repo.main, 'reset', '-q', '--hard', 'HEAD~1')
    before = origin_main(origin)
    main_commit(repo)
    planted = {'a planted parent': ('info/grafts', f'{head_of(repo.main)} {before}\n'),
               'shallow': ('shallow', f'{head_of(repo.main)}\n')}.get(case)
    if planted is not None:  # else the lease alone lets the push drop what origin holds
        (repo.main / '.git' / 'info').mkdir(exist_ok=True)
        (repo.main / '.git' / planted[0]).write_text(planted[1], encoding='utf-8')
    code, out = push(repo, capsys)
    assert code == 1 and ('REFUSED: this is a shallow clone' if case == 'shallow' else 'REFUSED: not a fast-forward') in out, out
    assert origin_main(origin) == before


PROTECTED = ['hooks/x', 'mods/guard/a', 'sub/CLAUDE.md', '.gitignore', 'mods/foo/hooks/h.ts', 'harness/run.py',
             'machines/home.json', 'settings/shared.json', 'rules/a.md', 'AGENTS.md', '.pi/x', 'tools/CLAUDE~1/x',
             'skills/sessions/skill/role_fence.py', 'sinter.py', '.mcp.json', 'tools/CLAUDE.local.md', 'docs/GEMINI.md',
             *(f'skills/sessions/skill/{name}.py' for name in (  # who a Codex chat is and what it may run
                 'sessions_coordinator_gate', 'sessions_codex_gate', 'sessions_role_codex', 'sessions_msg_members'))]


def test_each_protected_path_without_an_ok_is_refused_with_the_command_to_run(repo, origin, capsys):
    """One commit holds them all: each is judged and printed by itself."""
    for path in [*PROTECTED, 'tools/plain.py']:
        edit(repo.main, path, 'changed\n')
    sha = commit(repo.main, 'protected work')
    before = origin_main(origin)
    code, out = push(repo, capsys)
    assert code == 2, out
    listed = out.split('PROTECTED PATHS:\n')[1].splitlines()[:len(PROTECTED) + 1]
    assert sorted(listed[:-1]) == sorted(PROTECTED) and listed[-1] != 'tools/plain.py', out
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


def test_an_ok_that_does_not_hold_is_refused(repo, origin, capsys, monkeypatch):
    """One repo for every case: a refusal changes nothing, which each case checks."""
    edit(repo.main, 'hooks/x', 'changed\n')
    sha = commit(repo.main, 'protected work')
    holds = decide(repo, f'push-ok {sha}')
    before = origin_main(origin)

    def refused(ok, why):
        code, out = push(repo, capsys, '--protected-ok', ok)
        assert code == 1, (ok, why, out)
        assert out.rstrip().endswith('. Nothing pushed.') and f'--protected-ok {ok}: ' in out and why in out, (ok, why, out)
        assert origin_main(origin) == before, (ok, why)
    other_text = 'its text is not "push-ok'
    refused('d999', 'no such decision')
    refused('yes', 'no such decision')
    refused(decide(repo, f'push-ok {sha}', session=OTHER), 'not recorded by the coordinator')
    for text in (f'push-ok {sha[:12]}', f'push-ok {"0" * 40}', f'land-ok j7 {sha}', f'Rejected: push-ok {sha}'):
        refused(decide(repo, text), other_text)
    monkeypatch.setattr(worktree, 'project_coordinator', lambda project: None)
    refused(holds, 'no coordinator')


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
    with pytest.MonkeyPatch.context() as named:  # the name kept for the user's press in VS Code
        named.setattr(push_rights, '_writer', lambda *_: 'User-Press')
        assert rights(repo, '--grant', 'acme-other', sha) != 0
    assert 'is kept for the user' in capsys.readouterr().out and grants(repo) == []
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
        monkeypatch.setattr(push_main, '_range_covered', lambda main, env, base, sha: (False, None))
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


RULES = '# Rules\n'
LINK = '@AGENTS.md\n'
AREA = '.claude/rules/areas/{}.md'


def line(name):
    return f'- `{AREA.format(name)}`: lessons.\n'


def put(repo, files):
    """One commit of `files`, through the index: a text, None (removed), or (mode, bytes)."""
    if not files:
        return
    for path, held in files.items():
        if held is None:
            git_ok(repo.main, 'update-index', '--force-remove', path)
            continue
        mode, data = held if isinstance(held, tuple) else ('100644', held.encode())
        blob = subprocess.run(['git', 'hash-object', '-w', '--stdin'], cwd=repo.main, input=data, capture_output=True,
                              check=True).stdout.decode().strip()
        git_ok(repo.main, 'update-index', '--add', '--cacheinfo', f'{mode},{blob},{path}')
    commit(repo.main, 'files')


def on_origin(repo, files):
    put(repo, files)
    git_ok(repo.main, 'push', '-q', 'origin', 'main:refs/heads/main')


def owners_of(repo, capsys, change):
    """What push-main lists as the owner's when `change` is pushed."""
    put(repo, change)
    code, out = push(repo, capsys)
    assert code == 2, out
    start = push_main.OWNER_ONLY.format(paths='')
    return {path for line in out.splitlines() if line.startswith(start) for path in line.removeprefix(start).split(', ')}


SINTER = {'sinter.py': 'x\n', 'sinterlib/pack.py': 'x\n'}
EXEMPT = dict.fromkeys(push_main.NOT_GUIDES, 'changed\n')


@pytest.mark.parametrize('base, change, owners', [
    ({'CLAUDE.md': RULES, 'AGENTS.md': 'a\n'}, {'AGENTS.md': 'b\n'}, set()),  # the coordinator's (12-18)
    ({'AGENTS.md': 'a\n'}, {'AGENTS.md': 'b\n'}, {'AGENTS.md'}),
    ({'CLAUDE.md': LINK, 'AGENTS.md': 'a\n'}, {'AGENTS.md': 'b\n'}, {'AGENTS.md'}),
    ({'CLAUDE.md': RULES + LINK, 'AGENTS.md': line('mods')}, {'AGENTS.md': 'b\n', AREA.format('mods'): 'x\n'},
     {'AGENTS.md', AREA.format('mods')}),
    ({'CLAUDE.md': RULES + '@docs/more.md\n'}, {'AGENTS.md': 'b\n'}, {'AGENTS.md'}),  # it may import AGENTS.md in turn
    ({'CLAUDE.md': RULES, 'AGENTS.md': line('mods')}, {AREA.format('mods'): 'x\n'}, {AREA.format('mods')}),
    # what the guide imports is the guide's text, in turn and from the importing file's folder; a mention that names no file is none
    ({'CLAUDE.md': RULES + 'See @docs/House.md, by @someone.\n', 'docs/house.md': '@in/more.md\n', 'docs/in/more.md': 'a\n', 'in/more.md': 'a\n'},
     {'docs/house.md': 'b\n', 'docs/in/more.md': 'b\n', 'in/more.md': 'b\n'}, {'docs/house.md', 'docs/in/more.md'}),
    ({'CLAUDE.md': LINK, 'AGENTS.md': '- @my\\ house.md\n', 'my house.md': 'a\n'}, {'my house.md': None}, {'my house.md'}),
    ({'CLAUDE.md': RULES, 'AGENTS.md': '@house.md\n', 'house.md': 'a\n'}, {'house.md': 'b\n', 'settings/a.json': '{}\n'}, {'settings/a.json'}),
    ({'CLAUDE.md': line('mods') + '@' + AREA.format('mods') + '\n', AREA.format('mods'): 'a\n'}, {AREA.format('mods'): 'x\n'},
     {AREA.format('mods')}),
    ({'.claude/CLAUDE.md': line('mods'), 'AGENTS.md': line('new')},
     {'AGENTS.md': 'b\n', AREA.format('mods'): 'x\n', AREA.format('new'): 'x\n'}, {AREA.format('new')}),
    ({'CLAUDE.md': LINK, '.claude/CLAUDE.md': RULES}, {'AGENTS.md': 'b\n'}, {'AGENTS.md'}),  # through the root one
    ({'AGENTS.md': line('mods') + line('AGENTS')}, {AREA.format('mods'): 'x\n', AREA.format('AGENTS'): 'x\n'},
     {AREA.format('AGENTS')}),
    ({'CLAUDE.md': RULES}, {'skills/AGENTS.md': 'x\n', 'rules/subagents.md': 'x\n', 'tools/Agents.Override.MD': 'x\n'},
     {'skills/AGENTS.md', 'tools/Agents.Override.MD'}),
    ({'CLAUDE.md': RULES}, EXEMPT, set(EXEMPT)),
    ({'CLAUDE.md': RULES, 'sinter.py': 'x\n'}, EXEMPT, set(EXEMPT)),
    ({'CLAUDE.md': RULES, **SINTER}, {**EXEMPT, 'mods/AGENTS.md': 'x\n'}, {'mods/AGENTS.md'}),
    # the same where the guide itself cannot be told: a link, bytes that are no text, a name spelled otherwise, a mark first
    ({'CLAUDE.md': ('120000', b'docs/guide.md'), 'docs/guide.md': '@house.md\n', 'docs/house.md': 'a\n'},
     {'docs/guide.md': 'b\n', 'docs/house.md': 'b\n'}, {'docs/guide.md', 'docs/house.md'}),
    ({'AGENTS.md': ('120000', b'docs/guide.md'), 'docs/guide.md': 'a\n'}, {'docs/guide.md': 'b\n'}, {'docs/guide.md'}),
    ({'CLAUDE.md': ('100644', b'caf\xe9 @house.md\n'), 'house.md': 'a\n'}, {'house.md': 'b\n'}, {'house.md'}),
    ({'claude.md': '@house.md\n', 'house.md': 'a\n'}, {'house.md': 'b\n'}, {'house.md'}),
    ({'CLAUDE.md': ('100644', b'\xef\xbb\xbf@AGENTS.md\n'), 'AGENTS.md': '@house.md\n', 'house.md': 'a\n'},
     {'AGENTS.md': 'b\n', 'house.md': 'b\n'}, {'AGENTS.md', 'house.md'}),
    # from a rule file, from a guide below the root, by a whole path and by one that climbs out and back in
    ({'CLAUDE.md': RULES, '.claude/rules/a.md': '@../../docs/house.md\n', 'docs/house.md': 'a\n', 'app/CLAUDE.md': '@more.md\n', 'app/more.md': 'a\n'},
     {'docs/house.md': 'b\n', 'app/more.md': 'b\n'}, {'docs/house.md', 'app/more.md'}),
    ({'CLAUDE.md': '@C:/dev/acme/docs/house.md\n@~/acme/in/x.md\n@../acme/y.md\n', 'docs/house.md': 'a\n', 'in/x.md': 'a\n', 'y.md': 'a\n', 'z.md': 'a\n'},
     {'docs/house.md': 'b\n', 'in/x.md': 'b\n', 'y.md': 'b\n', 'z.md': 'b\n', 'settings/a.json': '{}\n'},
     {'docs/house.md', 'in/x.md', 'y.md', 'settings/a.json'}),
    # through a linked folder; a link into itself ends; code shown in the guide is no import
    ({'CLAUDE.md': '@docs/house.md\n@loop/x.md\n', 'docs': ('120000', b'real'), 'real/house.md': 'a\n', 'loop': ('120000', b'loop/in')},
     {'real/house.md': 'b\n'}, {'real/house.md'}),
    ({'CLAUDE.md': 'Try `/review @src/app.py` on a change.\n', 'src/app.py': 'a\n'}, {'src/app.py': 'b\n', 'settings/a.json': '{}\n'},
     {'settings/a.json'}),
    # rules behind a linked folder; imports in a rule file or an AGENTS.md below the root
    ({'CLAUDE.md': RULES, '.claude/rules/shared': ('120000', b'../../docs/rules'), 'docs/rules/a.md': '@../more.md\n', 'docs/more.md': 'a\n',
      'docs/other.md': 'a\n'}, {'docs/rules/a.md': 'b\n', 'docs/more.md': 'b\n', 'docs/other.md': 'b\n', 'settings/a.json': '{}\n'},
     {'docs/rules/a.md', 'docs/more.md', 'settings/a.json'}),
    ({'CLAUDE.md': RULES, 'app/.claude/rules/a.md': '@../../x.md\n', 'app/x.md': 'a\n', 'lib/AGENTS.md': '@y.md\n', 'lib/y.md': 'a\n'},
     {'app/x.md': 'b\n', 'lib/y.md': 'b\n'}, {'app/x.md', 'lib/y.md'}),
    # links: the pair loads AGENTS.md, any other may
    ({'CLAUDE.md': ('120000', b'AGENTS.md'), 'AGENTS.md': line('mods')}, {'AGENTS.md': 'b\n', AREA.format('mods'): 'x\n'},
     {'AGENTS.md'}),
    ({'CLAUDE.md': ('120000', b'docs/guide.md'), 'AGENTS.md': line('mods')},
     {'AGENTS.md': 'b\n', AREA.format('mods'): 'x\n'}, {'AGENTS.md', AREA.format('mods')}),
    ({'AGENTS.md': ('120000', line('mods').encode())}, {AREA.format('mods'): 'x\n'}, {AREA.format('mods')}),
    # it cannot be told: the stricter answer
    ({'Claude.md': RULES, 'AGENTS.md': line('mods')}, {'AGENTS.md': 'b\n', AREA.format('mods'): 'x\n'},
     {'AGENTS.md', AREA.format('mods')}),
    ({'CLAUDE.md': ('100644', line('mods').encode('utf-16'))}, {'AGENTS.md': 'b\n', AREA.format('mods'): 'x\n'},
     {'AGENTS.md', AREA.format('mods')}),
])
def test_the_guide_origin_holds_decides_which_files_are_the_owners(repo, origin, capsys, base, change, owners):
    """Fault: the file that instructs a project's sessions changes on the coordinator's OK alone."""
    on_origin(repo, base)
    assert owners_of(repo, capsys, change) == owners


@pytest.mark.parametrize('base, change', [
    ({'CLAUDE.md': RULES}, {'CLAUDE.md': None}),
    ({'CLAUDE.md': RULES}, {'CLAUDE.md': ''}),
    ({'CLAUDE.md': RULES}, {'CLAUDE.md': LINK}),
    ({'CLAUDE.md': RULES}, {'CLAUDE.md': ('120000', b'AGENTS.md')}),
    ({}, {'AGENTS.md': RULES}),
    ({}, {'.claude/CLAUDE.md': RULES}),
], ids=['removed', 'emptied', 'reduced to the link', 'made a link', 'a first AGENTS.md', 'a .claude/CLAUDE.md'])
def test_a_push_that_changes_which_file_is_the_guide_needs_the_owner(repo, origin, capsys, base, change):
    """Fault: a branch moves the guide to a file it writes itself, and nobody asks the owner."""
    on_origin(repo, base)
    assert owners_of(repo, capsys, change) == set(change)


@pytest.mark.parametrize('claude', [None, RULES + LINK, RULES + 'See @docs/house\n'],
                         ids=['removed', 'given the import', 'an import of another name'])
def test_a_push_that_makes_sessions_load_agents_md_names_it_with_its_whole_text(repo, origin, capsys, claude):
    """Fault: the owner says yes to CLAUDE.md alone and never hears that AGENTS.md instructs sessions from now on."""
    on_origin(repo, {'CLAUDE.md': RULES, 'AGENTS.md': 'a\n'})
    put(repo, {'CLAUDE.md': claude})
    assert push_main.NOW_LOADED.format(paths='AGENTS.md') in push(repo, capsys)[1].splitlines()
    assert owners_of(repo, capsys, {'AGENTS.md': 'b\n'}) == {'CLAUDE.md', 'AGENTS.md'}


def test_a_push_that_adds_an_import_names_the_file_with_its_whole_text(repo, origin, capsys):
    """Fault: the owner says yes to one line of CLAUDE.md and never hears that another file instructs sessions from now on."""
    on_origin(repo, {'CLAUDE.md': RULES, 'AGENTS.md': 'a\n', 'docs/house.md': 'a\n'})
    put(repo, {'CLAUDE.md': RULES + '@docs/house.md\n'})
    assert push_main.NOW_LOADED.format(paths='AGENTS.md, docs/house.md') in push(repo, capsys)[1].splitlines()
    assert owners_of(repo, capsys, {'docs/house.md': 'b\n'}) == {'CLAUDE.md', 'docs/house.md'}


def test_git_not_answering_lists_more_files_never_fewer(repo, origin, capsys, monkeypatch):
    on_origin(repo, {'CLAUDE.md': line('mods')})
    real = push_main.run_git

    def run_git(folder, *args, **options):
        if args[0] == 'ls-tree':
            raise LandError(2, 'git ran past its time')
        return real(folder, *args, **options)
    monkeypatch.setattr(push_main, 'run_git', run_git)
    changed = {'AGENTS.md': 'b\n', AREA.format('mods'): 'x\n'}
    assert owners_of(repo, capsys, changed) == set(changed)


def test_owner_only_paths_are_marked(repo, origin, capsys):
    on_origin(repo, {'CLAUDE.md': RULES})
    for path in ('settings/shared.json', 'tools/CLAUDE.md', '.claude/rules/a.md', '.claude/settings.json',
                 'hooks/x', '.claude/tests.json', 'rules/testing.md', 'AGENTS.md',  # last two: coordinator's (12-18)
                 'CLAUDE.local.md', 'sub/.claude/settings.local.json', 'sub/.claude/rules/b.md', 'sub/.claude/skills/x.md'):
        edit(repo.main, path, 'changed\n')
    commit(repo.main, 'mixed work')
    index_commit(repo, 'CLAUDE~1/rules/x.md')  # git writes through a short name into the file it stands for
    index_commit(repo, 'other/.claude')  # a link in the folder's place
    code, out = push(repo, capsys)
    assert code == 2, out
    assert ("owner-only (the owner's typed yes before the OK): .claude/rules/a.md, .claude/settings.json, CLAUDE.local.md, "
            'CLAUDE~1/rules/x.md, other/.claude, settings/shared.json, sub/.claude/rules/b.md, sub/.claude/settings.local.json, '
            'tools/CLAUDE.md\n') in out


def test_only_an_area_file_the_pushed_guide_already_named_is_no_owners(repo, origin, capsys):
    """Fault: a push exempts its own rule file by naming it, or a named area file becomes a link to another file."""
    edit(repo.main, 'CLAUDE.md', line('mods') + line('link') + line('gone') + line('CLAUDE')
         + '- `.claude/rules/areas/prose.md` is the owner\'s\n- `.claude/rules/sessions.md`: how sessions work.\n')
    for name in ('gone', 'link'):
        edit(repo.main, f'.claude/rules/areas/{name}.md', 'old\n')
    git_ok(repo.main, 'push', '-q', 'origin', commit(repo.main, 'guide') + ':refs/heads/main')
    for name in ('areas/mods', 'areas/prose', 'areas/new', 'areas/CLAUDE', 'sessions'):
        edit(repo.main, f'.claude/rules/{name}.md', 'changed\n')
    edit(repo.main, 'CLAUDE.md', line('mods') + line('new'))
    git_ok(repo.main, 'rm', '-q', '.claude/rules/areas/gone.md')
    commit(repo.main, 'rule files')
    index_commit(repo, '.claude/rules/areas/link.md', mode='120000', data=b'../sessions.md')
    code, out = push(repo, capsys)
    assert code == 2, out  # still protected: the coordinator's OK is asked as before
    assert ("owner-only (the owner's typed yes before the OK): .claude/rules/areas/CLAUDE.md, .claude/rules/areas/gone.md, "
            '.claude/rules/areas/link.md, .claude/rules/areas/new.md, .claude/rules/areas/prose.md, '
            '.claude/rules/sessions.md, CLAUDE.md\n') in out, out
    assert ("area knowledge file (its session's own edit; read it: text on permissions, process or sessions still needs "
            "the owner's typed yes): .claude/rules/areas/mods.md\n") in out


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


CHAT = {'CODEX_THREAD_ID': 'thread-1'}


@pytest.fixture
def chat(repo, origin, monkeypatch, capsys):
    """push-main as the Codex chat of `thread-1`, which holds the seat."""
    agreement = repo.main / AGREEMENT
    agreement.parent.mkdir(parents=True, exist_ok=True)
    agreement.write_text('# x\n\n## With a coordinator\n\nx\n', encoding='utf-8')
    (repo.main / 'private-names.local.txt').write_text('', encoding='utf-8')  # the board page is held back without it
    seat_codex(repo.main, thread_hash=hashlib.sha256(b'thread-1').hexdigest())
    monkeypatch.setattr(sessions_seat, '_coordinator_part', lambda text: text)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CODEX_WALK)
    monkeypatch.setattr(sessions_directory, '_markers_above', lambda: frozenset({'codex'}))
    monkeypatch.chdir(repo.main)

    def run(*words, **env):
        inherited = {key: value for key, value in repo.env.items() if not key.startswith('CLAUDE_CODE')}
        code = sessions.main(['push-main', *words], {**inherited, **CHAT, **env}, NOW)
        return code, capsys.readouterr().out
    return run


def test_a_codex_chat_pushes_main_and_the_store_is_free_meanwhile(repo, origin, chat, monkeypatch):
    """Fault: the seat's proof keeps the store locked through fetch and push."""
    tip, real, wrote = main_commit(repo, 'a.txt', message='sessions.py land x'), push_main._run, []

    def writes_meanwhile(main, *args, **named):
        if args[0] in ('fetch', 'push'):
            with closing(sqlite3.connect(main / DATABASE, timeout=0)) as other:
                other.execute("INSERT INTO settings (key, value) VALUES (?, '1')", (f'x-{len(wrote)}',))
                other.commit()
            wrote.append(args[0])
        return real(main, *args, **named)
    monkeypatch.setattr(push_main, '_run', writes_meanwhile)
    git_ok(repo.main, 'config', 'push.followTags', 'true')  # the hook would refuse the tag, and main with it
    git_ok(repo.main, 'tag', '-a', 'v1', '-m', 'v1')
    code, out = chat('--no-good', '--dry-run')
    assert code == 0 and 'push-main: dry run, nothing pushed' in out and origin_main(origin) != tip
    code, out = chat('--no-good')
    assert code == 0 and out.startswith(f'push-main: pushed, {tip[:12]}') and origin_main(origin) == tip, out
    assert 'as coordinator holder (a Codex chat, its own process seen)' in out and ' sessions.py land x' in out
    assert wrote == ['fetch', 'fetch', 'push']
    with sessions._writing(repo.main) as conn:
        used = conn.execute("SELECT detail FROM role_log WHERE action = 'coordinator verb'").fetchall()
    assert len(used) == 2 and all(tip in row[0] and '"proof": "walk"' in row[0] for row in used)
    # good: no new branch by a chat, main still out; then moved forward; a server's command is never made ready to run
    prove_good(repo, tip, 30)
    newer = main_commit(repo, 'b.txt', message='two')
    code, out = chat()
    assert code == 0 and origin_main(origin) == newer and push_good.CHAT_FIRST_GOOD in out, out
    assert origin_good(origin) is None
    git_ok(origin, 'update-ref', 'refs/heads/good', repo.start)
    hook = origin / 'hooks' / 'pre-receive'
    hook.parent.mkdir(exist_ok=True)
    hook.write_text('#!/bin/sh\necho "run sessions.py land x" >&2\nexit 1\n', encoding='utf-8', newline='\n')
    hook.chmod(0o755)
    code, out = chat()
    assert code == 0 and 'Warning: good not shared: git push failed' in out and 'run sessions.py land x' in out, out
    hook.unlink()
    code, out = chat()
    assert code == 0 and f'Pushed {tip[:12]} to origin/good' in out and origin_good(origin) == tip, out
    assert git_ok(origin, 'tag') == ''


def test_what_push_main_refuses_a_codex_chat(repo, origin, chat, monkeypatch):
    """Fault: a closed option, a protected path, or a seat nobody proves lets a Codex chat push."""
    start = origin_main(origin)
    main_commit(repo, 'a.txt', message='one')
    for words in (('--protected-ok', 'd1'), ('--unproven-tests', 'd1'), ('--good-only',), ('--good-now', 'd1')):
        code, out = chat(*words)
        assert code != 0 and 'This runs in a Codex chat' in out, words
    assert chat(CODEX_THREAD_ID='thread-2')[0] != 0
    with monkeypatch.context() as patched:  # its own runs never count: told who can make one that does
        patched.setattr(push_main, '_full_runs', lambda main, env, sha: {})
        code, out = chat('--dry-run')
        assert code == 1 and 'A run made in a Codex chat proves nothing here' in out and '--unproven-tests' not in out
        assert out.startswith('push-main: refused')  # not headed as a dry run that went well
        patched.setattr(push_main, 'main_tree', lambda folder: (_ for _ in ()).throw(LandError(2, 'git is silent')))
        code, out = chat()
        assert code == 2 and 'git is silent' in out and 'LandError' not in out

    def set_to(change):
        with sessions._writing(repo.main) as conn:
            change(conn)
    set_to(lambda conn: store.set_setting(conn, role_fence.ROLE_FENCE_OFF_KEY, ['coordinator']))
    code, out = chat()
    assert code != 0 and 'the role check of the coordinator' in out
    set_to(lambda conn: store.set_setting(conn, role_fence.ROLE_FENCE_OFF_KEY, []))
    main_commit(repo, '.claude/rules/x.md', message='two')
    code, out = chat()
    assert code != 0 and 'a Codex chat does not push those' in out and '--protected-ok' not in out
    for change in ('UPDATE role_bindings SET holder = NULL', 'DELETE FROM role_bindings'):
        set_to(lambda conn: conn.execute(change))
        assert chat()[0] != 0, change
    assert origin_main(origin) == start
