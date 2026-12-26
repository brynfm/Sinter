"""j508 Task 5 (sessions-git): the role fence through real git. A stale Codex chat's push refused by the pre-push shim
(spec test seven (a): the one test that reads its own real process ancestry, read-only), --no-verify the documented
residual (T7 g); the land power at each land route's entry and again right before its merge (spec test six, T7 e).
Repos and remotes under tmp_path only; walk and console injected everywhere else."""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

import prepush_scan
import role_fence
import role_identity as identity
import sessions
import sessions_claude_md as auto
import sessions_land_branch as branch_land
import sessions_land_state as land_state
import sessions_pi_land as pi_land
import sessions_pi_state as pi_state
import sessions_role as role
import sessions_role_store as roles
import sessions_store as store
import test_role_commands as commands
from helpers import old_token_hash, NOW, SID_A, SID_B, SID_C, patch_all, project, seat_codex
from land_helpers import NL, commit, edit, git_ok, land_stays_in_tmp, lane_repo
from sessions_base import EXCLUDES
from sessions_files import _writing
from test_pi_land import Rig
from test_role_commands import CLAUDE_WALK, move, never_opened, seat

CODEX_WALK = [identity.Proc(10, 1, 'codex.exe', 5, '')]  # as test_role_claim's: a Codex chat, no harness above
IGNORED = ('.claude/session-roles/', '.claude/worktrees/', 'temp/')  # as test_land_branch's .gitignore
PASSED = 'total 3 passed'
PI_ROLE = 'builder'
CODEX_MEMBER = 'codex-1a2b3c4d'


@pytest.fixture(autouse=True)
def host_view(monkeypatch):
    """This run's pid view is faked: no test reads /proc, and every system answers alike."""
    patch_all(monkeypatch, 'pid_view', lambda: 'host', raising=False)


def as_caller(monkeypatch, walk):
    """The walk every role check here reads; the console never proves the owner (a harness walk never asks it)."""
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: walk)
    monkeypatch.setattr(identity, 'open_console', lambda: None)


def rows(folder):
    """Sessions rows for SID_A, SID_B, SID_C in `folder`'s db, made when missing: {sid: row id as text}."""
    with _writing(folder) as conn:
        for sid, name in ((SID_A, 'acme-a'), (SID_B, 'acme-b'), (SID_C, 'acme-c')):
            if conn.execute('SELECT 1 FROM sessions WHERE conversation_id = ?', (sid,)).fetchone() is None:
                conn.execute('INSERT INTO sessions (conversation_id, name) VALUES (?, ?)', (sid, name))
        found = conn.execute('SELECT id, conversation_id FROM sessions WHERE conversation_id IN (?, ?, ?)',
                             (SID_A, SID_B, SID_C))
        return {sid: str(row) for row, sid in found}


def seated(folder):
    """SID_A holds coordinator; SID_A and SID_B are Claude members; SID_C is registered, no member."""
    ids = rows(folder)
    seat(folder, holder=ids[SID_A], member_rows=((int(ids[SID_A]), 'claude'), (int(ids[SID_B]), 'claude')))
    return ids


def held(folder):
    """The refusal text naming the seat as the db holds it now (a Claude holder)."""
    with _writing(folder) as conn:
        now = roles.binding(conn, 'coordinator')
    return role.POWER_REFUSED.format(role='coordinator', member=now.holder, harness='claude', time=now.since)


def actions(folder):
    return [action for action, _ in commands.log_rows(folder)]


def excluded(main):
    """The project's own files git never lists, as `sessions.py setup` excludes them (EXCLUDES)."""
    info = main / '.git' / 'info'
    info.mkdir(exist_ok=True)
    with open(info / 'exclude', 'a', encoding='utf-8') as file:
        file.write(NL.join(EXCLUDES) + NL)


def runner_doing(call=None):
    """A test runner that passes, after `call` (the seat moved between entry and merge)."""
    def runner(tree, since, output, env):
        if call is not None:
            call()
        return 0, PASSED
    return runner


# -- the three land routes -------------------------------------------------------------------------------------------


class LaneRoute:
    """`land plan.md 1`: lane_repo's main (EXCLUDES in .git/info/exclude), batch 1 open, task 1's lane committed."""

    def __init__(self, tmp_path, monkeypatch):
        self.monkeypatch = monkeypatch
        land_stays_in_tmp(tmp_path, monkeypatch)  # lane and branch only: it would wrap pi_state's write_record too
        repo = lane_repo(tmp_path, monkeypatch)
        self.main, self.env = repo.main, repo.env
        excluded(self.main)
        self.ids = seated(self.main)
        assert sessions.main(['land', '--open', 'plan.md', '1'], self.env, NOW) == 0
        assert sessions.main(['land', '--agents', 'plan.md', '1', '1=a1', '2=a2'], self.env, NOW) == 0
        edit(repo.lanes['a1'], 'tools/alpha.py', 'lane' + NL)
        commit(repo.lanes['a1'], 'lane work')

    def before_merge(self, call):
        patch_all(self.monkeypatch, 'run_tests', runner_doing(call))

    def land(self, env):  # tests on: the seat moves while they run
        return sessions.main(['land', 'plan.md', '1', '--tests', 'on'], {**self.env, **env}, NOW)

    def state(self):
        path = land_state.common_dir(self.main) / land_state.STATE_FOLDER / land_state.RECORD_NAME
        return git_ok(self.main, 'rev-parse', 'HEAD'), path.read_bytes()


class BranchRoute:
    """`land --branch pi/builder --commit <sha>`: test_land_branch's repo (IGNORED committed, pi:builder listed),
    one Pi commit on the branch."""

    def __init__(self, tmp_path, monkeypatch):
        self.monkeypatch = monkeypatch
        land_stays_in_tmp(tmp_path, monkeypatch)
        repo = lane_repo(tmp_path, monkeypatch, agents=())
        self.main, self.env = repo.main, repo.env
        (self.main / '.gitignore').write_bytes((NL.join(IGNORED) + NL).encode())
        git_ok(self.main, 'add', '.gitignore')
        commit(self.main, 'ignore')
        with _writing(self.main) as conn:
            store.add_external(conn, 'pi:' + PI_ROLE, NOW.strftime('%Y-%m-%dT%H:%M:%SZ'))
        git_ok(self.main, 'worktree', 'add', '-q', '.claude/worktrees/pi-' + PI_ROLE, '-b', 'pi/' + PI_ROLE)
        tree = self.main / '.claude' / 'worktrees' / ('pi-' + PI_ROLE)
        edit(tree, 'tools/alpha.py', 'pi' + NL)
        self.sha = commit(tree, 'pi work')
        self.ids = seated(self.main)

    def before_merge(self, call):
        patch_all(self.monkeypatch, 'run_tests', runner_doing(call))

    def land(self, env):
        return sessions.main(['land', '--branch', 'pi/' + PI_ROLE, '--commit', self.sha], {**self.env, **env}, NOW)

    def state(self):
        path = branch_land.branch_record_path(land_state.common_dir(self.main), PI_ROLE)
        return git_ok(self.main, 'rev-parse', 'HEAD'), path.read_bytes() if path.exists() else None


class PiRoute:
    """`pi land j7-1`: test_pi_land's Rig, the run's work accepted. Its fence reads os.environ (no env parameter
    there): the caller's identity is set in the process env."""

    def __init__(self, tmp_path, monkeypatch):
        self.monkeypatch = monkeypatch
        self.rig = Rig(tmp_path, monkeypatch)
        self.main = self.rig.project
        self.rig.work({'app.txt': 'new\n'})
        assert self.rig.verdict() == 0
        monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path))
        self.ids = seated(self.main)

    def before_merge(self, call):
        real = pi_land._hook_refusal

        def hooked(main, before, tip):
            if call is not None:
                call()
            return real(main, before, tip)
        self.monkeypatch.setattr(pi_land, '_hook_refusal', hooked)

    def land(self, env):
        for key in (identity.SESSION_ENV, 'SINTER_ROLE_FENCE'):
            self.monkeypatch.delenv(key, raising=False)
        for key, value in env.items():
            self.monkeypatch.setenv(key, value)
        return self.rig.land()  # the dispatcher's own env (SID_A) for pi land's caller check

    def state(self):
        return self.rig.head(), pi_state.read_run(self.rig.state, 'j7-1').record.get('landed')


ROUTES = {'lane': LaneRoute, 'branch': BranchRoute, 'pi land': PiRoute}


@pytest.fixture(params=list(ROUTES))
def route(request, tmp_path, monkeypatch, capsys):
    made = ROUTES[request.param](tmp_path, monkeypatch)
    made.before_merge(None)
    capsys.readouterr()
    return made


def refused_land(route, capsys, env, text):
    """Exit 1, the one refusal line, nothing merged and no landing written."""
    before = route.state()
    assert route.land(env) == 1
    assert text in capsys.readouterr().out
    assert route.state() == before


@pytest.mark.parametrize('who', ['anonymous', 'old token', 'former holder'])
def test_each_land_route_refuses_anonymous_and_former_holder(route, monkeypatch, capsys, who):
    """Spec test six, T7 e: a Codex chat, one with the token an older version stored for the seat (it opens no push
    either), and the member the seat moved away from, are refused at the route's entry: the runner never runs, main's
    tip unchanged."""
    route.before_merge(lambda: pytest.fail('the route ran past its entry'))
    if who != 'former holder':
        as_caller(monkeypatch, CODEX_WALK)
        env = {'SINTER_ROLE_FENCE': 'old-token'} if who == 'old token' else {}
        with _writing(route.main) as conn:
            conn.execute('UPDATE role_bindings SET fence_hash = ?', (old_token_hash('old-token'),))
        assert role_fence.push_refusal(route.main, env, CODEX_WALK, never_opened) == held(route.main)
    else:
        move(route.main, route.ids[SID_B])
        as_caller(monkeypatch, CLAUDE_WALK)
        env = {identity.SESSION_ENV: SID_A}
    refused_land(route, capsys, env, held(route.main))
    assert actions(route.main) == ['power refused']


def test_land_allowed_for_registered_non_member(route, monkeypatch, capsys):
    """A registered session that is no member lands (role_check's land rule); the power is checked twice: at entry
    and right before the merge."""
    as_caller(monkeypatch, CLAUDE_WALK)
    before = route.state()[0]
    assert route.land({identity.SESSION_ENV: SID_C}) == 0, capsys.readouterr().out
    assert route.state()[0] != before
    assert actions(route.main) == ['power allowed', 'power allowed']


def test_land_rechecks_before_merge(route, monkeypatch, capsys):
    """The holder passes the entry; the seat moves while its tests run: refused before the pending landing or the
    merge, nothing written."""
    as_caller(monkeypatch, CLAUDE_WALK)
    route.before_merge(lambda: move(route.main, route.ids[SID_B]))
    before = route.state()
    assert route.land({identity.SESSION_ENV: SID_A}) == 1
    assert held(route.main) in capsys.readouterr().out
    assert route.state() == before
    assert actions(route.main) == ['power allowed', 'power refused']


# -- push ------------------------------------------------------------------------------------------------------------


def git(cwd, *args, env=None):
    return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=cwd,
                          capture_output=True, text=True, encoding='utf-8', errors='replace', env=env)


def pushed_project(tmp_path):
    """A set-up project (no privacy.json: privacy off) as a git repo, its first commit pushed to a bare `origin`;
    coordinator held by SID_A; one more commit to push."""
    folder = project(tmp_path)
    remote = tmp_path / 'remote.git'
    assert git(tmp_path, 'init', '-q', '--bare', '-b', 'main', str(remote)).returncode == 0
    assert git(folder, 'init', '-q', '-b', 'main').returncode == 0
    assert git(folder, 'remote', 'add', 'origin', remote.as_posix()).returncode == 0
    (folder / 'README.md').write_text('# Acme\n', encoding='utf-8')
    assert git(folder, 'add', 'README.md').returncode == 0
    assert git(folder, 'commit', '-q', '-m', 'start').returncode == 0
    assert git(folder, 'push', '-q', 'origin', 'main').returncode == 0
    excluded(folder)
    seated(folder)
    (folder / 'more.txt').write_text('more\n', encoding='utf-8')
    assert git(folder, 'add', 'more.txt').returncode == 0
    assert git(folder, 'commit', '-q', '-m', 'more').returncode == 0
    return folder


def remote_head(folder):
    return git(folder, 'ls-remote', 'origin', 'refs/heads/main').stdout.split('\t')[0]


CODEX_RUNS_GIT = ('import os, subprocess, sys\n'
                  'env = dict(os.environ)\n'
                  'env.pop("PYTHONHOME", None)\n'
                  'ran = subprocess.run(["git", *sys.argv[1:]], env=env, capture_output=True, text=True, '
                  'encoding="utf-8", errors="replace")\n'
                  'sys.stderr.write(ran.stderr)\n'
                  'sys.exit(ran.returncode)\n')


def codex(tmp_path):
    """A copy of the base Python named codex.exe (POSIX codex), the DLLs it loads beside it, and its env (PYTHONHOME
    = the base prefix); skipped when the copy cannot start."""
    folder = tmp_path / 'codex-bin'
    folder.mkdir()
    base = Path(sys.base_prefix)
    if sys.platform == 'win32':
        source, target = base / 'python.exe', folder / 'codex.exe'
        for library in (*base.glob('python3*.dll'), *base.glob('vcruntime*.dll')):
            shutil.copy2(library, folder / library.name)
    else:
        source, target = Path(sys.executable).resolve(), folder / 'codex'
    shutil.copy2(source, target)
    env = {**os.environ, 'PYTHONHOME': sys.base_prefix}
    env.pop('SINTER_ROLE_FENCE', None)
    try:
        ran = subprocess.run([str(target), '-c', 'print(7)'], env=env, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as error:
        pytest.skip(f'a Python copy named codex cannot start here: {error}')
    if ran.returncode != 0 or ran.stdout.strip() != '7':
        pytest.skip(f'a Python copy named codex cannot start here: exit {ran.returncode} {ran.stderr.strip()}')
    return target, env


def codex_git(launcher, folder, *args):
    target, env = launcher
    return subprocess.run([str(target), '-c', CODEX_RUNS_GIT, *args], cwd=folder, env=env, capture_output=True,
                          text=True, encoding='utf-8', errors='replace', timeout=300)


SHIMS = {'privacy_hooks (default)': None, 'prepush_scan': Path(prepush_scan.__file__)}


@pytest.mark.parametrize('shim', list(SHIMS))
def test_stale_codex_push_refused_by_role_fence(tmp_path, monkeypatch, privacy_git, shim):
    """Spec test seven (a): `git push` from a process named codex (a stale Codex chat), the shim installed on either
    scanner, privacy off: the hook reads the real ancestry, finds codex nearest, refuses; no bypass is named."""
    folder = pushed_project(tmp_path)
    monkeypatch.chdir(folder)
    scanner = SHIMS[shim]
    assert (auto.install_hook(folder) if scanner is None else auto.install_hook(folder, scanner=scanner)) == 'installed'
    launcher = codex(tmp_path)
    before = remote_head(folder)
    ran = codex_git(launcher, folder, 'push', 'origin', 'main')
    assert ran.returncode != 0, ran.stderr
    assert held(folder) in ran.stderr and '--no-verify' not in ran.stderr
    assert remote_head(folder) == before


BESIDE = 'import subprocess, sys; subprocess.Popen(sys.argv[1:], stdin=-3, stdout=-3, stderr=-3)'  # -3: DEVNULL
CODEX_TELLS_GIT = ('import os, subprocess, sys\n'
                   'env = {name: value for name, value in os.environ.items() if name != "PYTHONHOME"}\n'
                   'ran = subprocess.run(["git", *sys.argv[2:]], env=env, capture_output=True, text=True, '
                   'encoding="utf-8", errors="replace")\n'
                   'with open(sys.argv[1] + ".part", "w", encoding="utf-8") as file:\n'
                   '    file.write(f"{ran.returncode}\\n{ran.stderr}")\n'
                   'os.replace(sys.argv[1] + ".part", sys.argv[1])\n')


def seated_codex_git(launcher, folder, *args):
    """`git` from the seat's own chat, (exit code, stderr). The program that started codex has ended: whatever runs these
    tests, a Claude Code too, is no harness above it."""
    target, inherited = launcher
    env = {name: value for name, value in inherited.items() if not name.startswith(('CLAUDE', 'CODEX', 'PI_'))}
    told = folder.parent / 'told.txt'
    told.unlink(missing_ok=True)
    subprocess.run([sys.executable, '-c', BESIDE, str(target), '-c', CODEX_TELLS_GIT, str(told), *args], cwd=folder,
                   env={**env, 'CODEX_THREAD_ID': 'thread-1'}, check=True, timeout=60)
    ends = time.monotonic() + 120
    while not told.exists() and time.monotonic() < ends:
        time.sleep(0.05)
    code, _, said = told.read_text(encoding='utf-8').partition('\n')
    return int(code), said


def test_the_seated_codex_chats_push_passes_the_real_hook_in_its_one_shape(tmp_path, monkeypatch, privacy_git):
    """Fault: the hook's own process, git and ancestry read another way than the faked ones: the chat pushes nothing, or
    more than main."""
    folder = pushed_project(tmp_path)
    monkeypatch.chdir(folder)
    seat_codex(folder, thread_hash=old_token_hash('thread-1'))
    assert auto.install_hook(folder) == 'installed'
    launcher, before = codex(tmp_path), remote_head(folder)
    tip = git(folder, 'rev-parse', 'HEAD').stdout.strip()

    def refused(*refspecs):
        code, said = seated_codex_git(launcher, folder, 'push', 'origin', *refspecs)
        assert code != 0 and 'coordinator is held by' in said, (refspecs, said)
    refused('main:side')
    refused('main', 'main:side')
    assert remote_head(folder) == before != tip
    code, said = seated_codex_git(launcher, folder, 'push', 'origin', 'main')
    assert code == 0 and remote_head(folder) == tip, said
    refused(':main')
    refused('+main~1:main')  # forced: back over what is there
    assert remote_head(folder) == tip and git(folder, 'ls-remote', 'origin', 'refs/heads/side').stdout == ''


def test_stale_codex_no_verify_push_passes(tmp_path, monkeypatch, privacy_git):
    """T7 g, the documented residual: --no-verify skips every hook, the role fence too."""
    folder = pushed_project(tmp_path)
    monkeypatch.chdir(folder)
    assert auto.install_hook(folder) == 'installed'
    ran = codex_git(codex(tmp_path), folder, 'push', '--no-verify', 'origin', 'main')
    assert ran.returncode == 0, ran.stderr
    assert remote_head(folder) == git(folder, 'rev-parse', 'HEAD').stdout.strip()


def test_push_from_worktree_reads_main_tree_db(tmp_path, monkeypatch, privacy_git, capsys):
    """A push from a linked worktree reads the main tree's db (git's common dir), never a stray one in the tree."""
    main = project(tmp_path)
    assert git(main, 'init', '-q', '-b', 'main').returncode == 0
    assert git(main, 'commit', '-q', '--allow-empty', '-m', 'start').returncode == 0
    excluded(main)
    seated(main)
    tree = tmp_path / 'tree'
    assert git(main, 'worktree', 'add', '-q', '-b', 'side', str(tree)).returncode == 0
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    monkeypatch.setattr(identity, 'open_console', never_opened)
    assert role_fence.push_gate(tree, {identity.SESSION_ENV: SID_B}) == 1
    assert held(main) in capsys.readouterr().err
    assert role_fence.push_gate(tree, {identity.SESSION_ENV: SID_A}) == 0
    assert not (tree / '.claude').exists()


def test_push_from_worktree_of_a_non_ascii_main_tree_is_fenced(tmp_path, monkeypatch, privacy_git, capsys):
    """F-I1: the main tree under a non-ASCII folder (`Jørg`): a push from its linked worktree reads that main tree's
    db (git's UTF-8 output read as UTF-8), so a non-holder is refused; before, the db was missed and the push allowed."""
    main = project(tmp_path / 'Jørg')
    assert git(main, 'init', '-q', '-b', 'main').returncode == 0
    assert git(main, 'commit', '-q', '--allow-empty', '-m', 'start').returncode == 0
    excluded(main)
    seated(main)
    tree = tmp_path / 'tree'
    assert git(main, 'worktree', 'add', '-q', '-b', 'side', str(tree)).returncode == 0
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    monkeypatch.setattr(identity, 'open_console', never_opened)
    assert role_fence.push_gate(tree, {identity.SESSION_ENV: SID_B}) == 1
    assert held(main) in capsys.readouterr().err
    assert role_fence.push_gate(tree, {identity.SESSION_ENV: SID_A}) == 0
