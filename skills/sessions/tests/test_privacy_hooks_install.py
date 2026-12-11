"""Tests for the privacy hooks' install (j277 T6; spec D7): marked shims baking the installing Python and privacy_hooks.py,
a foreign untracked hook chained only after yes and never overwritten, a hooks folder in the work tree (husky,
`.githooks`) given one path-free guarded line, every write checked against the bytes planned. Every repo sits under
tmp_path; invented names only."""
import subprocess
import sys
from pathlib import Path

import pytest

import privacy_hooks
import sessions_claude_md as auto
from test_privacy_hooks import commit, git, head, new_repo, privacy_on, stage, user_list

pytestmark = pytest.mark.usefixtures('privacy_git')

HOOKS = ('pre-commit', 'commit-msg', 'pre-push')


def never(change):
    raise AssertionError(f'asked about {change.path} ({change.kind})')


def shim(name, python=sys.executable, hooks_py=None):
    return privacy_hooks.shim_text(name, python, hooks_py or privacy_hooks.HOOKS_PY).encode('utf-8')


def hook_file(folder, name, text):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    path.chmod(0o755)
    return path


def run(folder, *args):
    return subprocess.run(['git', *args], cwd=folder, capture_output=True)


def err(done):
    return done.stderr.decode('utf-8', 'replace')


@pytest.fixture
def repo(tmp_path):
    """A repo with one commit (no hook yet), privacy not on."""
    folder = new_repo(tmp_path, 'repo')
    commit(folder, 'README.md', '# Project\n', 'start', GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t',
           GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
    return folder


def test_install_fresh(repo):
    told = privacy_hooks.install(repo, never)
    for name in HOOKS:
        hook = repo / '.git' / 'hooks' / name
        assert hook.read_bytes() == shim(name)
        assert sys.platform == 'win32' or hook.stat().st_mode & 0o111
    assert len(told) == 3 and privacy_hooks.hooks_active(repo) == (True, 'hooks active')
    assert not (repo / '.git' / 'sinter-hooks').exists()
    assert privacy_hooks.install_plan(repo) == []  # installed again: nothing to change


def test_ours_rewritten(repo, tmp_path):
    hook = hook_file(repo / '.git' / 'hooks', 'pre-commit', '')
    old = privacy_hooks.shim_text('pre-commit', (tmp_path / 'old' / 'python').as_posix(), tmp_path / 'old' / 'h.py')
    hook.write_bytes(old.encode('utf-8'))
    plan = privacy_hooks.install_plan(repo)
    assert [change.kind for change in plan if change.path == hook] == ['write']
    privacy_hooks.apply_changes(plan, never)
    assert hook.read_bytes() == shim('pre-commit')


def test_foreign_untracked_chained_after_yes_never_overwritten(repo, tmp_path):
    hooks = repo / '.git' / 'hooks'
    mine = '#!/bin/sh\necho mine >&2\n'
    seen = '#!/bin/sh\ncat > "$(git rev-parse --git-common-dir)/seen-refs"\n'
    hook_file(hooks, 'pre-commit', mine)
    hook_file(hooks, 'pre-push', seen)
    told = privacy_hooks.install(repo, lambda change: False)
    assert (hooks / 'pre-commit').read_bytes() == mine.encode() and (hooks / 'pre-push').read_bytes() == seen.encode()
    assert [line for line in told if 'not confirmed' in line] and not privacy_hooks.hooks_active(repo)[0]
    asked = []
    privacy_hooks.install(repo, lambda change: asked.append(change) or True)
    assert sorted(change.path.name for change in asked) == ['pre-commit', 'pre-push']
    for change in asked:
        assert change.kind == 'chain' and change.before in (mine.encode(), seen.encode())
        assert f'+{privacy_hooks.CHAIN_LINE.format(name=change.path.name)}\n' in privacy_hooks.diff_text(change)
        assert change.path.read_bytes() == change.after
        assert privacy_hooks.CHAIN_LINE.format(name=change.path.name).encode() in change.after
        assert change.after.startswith(b'#!/bin/sh\n') and change.after.endswith(change.before.split(b'\n', 1)[1])
    for name in ('pre-commit', 'pre-push'):
        assert (repo / '.git' / 'sinter-hooks' / name).read_bytes() == shim(name)
    assert (hooks / 'commit-msg').read_bytes() == shim('commit-msg')  # no foreign one: the shim is the hook
    assert privacy_hooks.hooks_active(repo) == (True, 'hooks active')
    privacy_on(repo, tmp_path)
    stage(repo, 'notes.md', 'Quillon\n')
    refused = run(repo, 'commit', '-m', 'named')
    assert refused.returncode != 0 and 'private name U1' in err(refused) and 'mine' not in err(refused)
    stage(repo, 'notes.md', 'clean\n')
    done = run(repo, 'commit', '-m', 'clean')
    assert done.returncode == 0 and 'mine' in err(done)  # ours first, then the foreign hook's own work
    pushed = run(repo, 'push', 'origin', 'main')
    assert pushed.returncode == 0, err(pushed)
    assert b'refs/heads/main' in (repo / '.git' / 'seen-refs').read_bytes()  # git's ref lines still reach it
    privacy_hooks.uninstall(repo)
    assert (hooks / 'pre-commit').read_bytes() == mine.encode() and (hooks / 'pre-push').read_bytes() == seen.encode()
    assert not [path for path in (repo / '.git' / 'sinter-hooks').glob('*')]


def tracked_hooks(folder):
    """`.githooks` tracked, git told to run hooks from it; the team's pre-commit echoes."""
    hook_file(folder / '.githooks', 'pre-commit', '#!/bin/sh\necho team >&2\n')
    git(folder, 'add', '.githooks')
    git(folder, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 'team hooks')
    git(folder, 'config', 'core.hooksPath', '.githooks')


def test_tracked_folder_gets_guarded_line_no_home_path(repo, tmp_path):
    tracked_hooks(repo)
    asked = []
    privacy_hooks.install(repo, lambda change: asked.append(change) or True)
    assert sorted((change.path.name, change.kind) for change in asked) == [
        ('commit-msg', 'tracked-line'), ('pre-commit', 'tracked-line'), ('pre-push', 'tracked-line')]
    for name in HOOKS:
        text = (repo / '.githooks' / name).read_text(encoding='utf-8')
        assert privacy_hooks.GUARDED_LINE.format(name=name) in text
        assert str(tmp_path) not in text and tmp_path.as_posix() not in text and ':/' not in text
        assert Path(sys.executable).name not in text and 'privacy_hooks.py' not in text
        assert (repo / '.git' / 'sinter-hooks' / name).read_bytes() == shim(name)
    assert (repo / '.githooks' / 'pre-commit').read_text(encoding='utf-8').endswith('echo team >&2\n')
    assert privacy_hooks.hooks_active(repo) == (True, 'hooks active')
    privacy_on(repo, tmp_path)
    stage(repo, 'notes.md', 'Quillon\n')
    refused = run(repo, 'commit', '-m', 'named')
    assert refused.returncode != 0 and 'private name U1' in err(refused)
    stage(repo, 'notes.md', 'clean\n')
    done = run(repo, 'commit', '-m', 'clean')
    assert done.returncode == 0 and 'team' in err(done)


def test_clone_without_shim_commits(repo, tmp_path):
    tracked_hooks(repo)
    privacy_hooks.install(repo, lambda change: True)
    git(repo, 'add', '.githooks')
    git(repo, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--no-verify', '-m', 'guarded')
    clone = tmp_path / 'colleague'
    git(tmp_path, 'clone', '-q', str(repo), str(clone))
    git(clone, 'config', 'core.hooksPath', '.githooks')
    assert not (clone / '.git' / 'sinter-hooks').exists()
    (clone / 'notes.md').write_bytes(b'Quillon is on no list here.\n')
    git(clone, 'add', 'notes.md')
    done = run(clone, '-c', 'user.name=c', '-c', 'user.email=c@c', 'commit', '-m', 'colleague')
    assert done.returncode == 0, err(done)
    assert 'team' in err(done)


@pytest.mark.parametrize('moved', ['hooks', 'python'])
def test_shim_present_scanner_missing_refuses(repo, tmp_path, moved):
    away = tmp_path / 'moved'
    away.mkdir()
    hooks_py, python = away / 'privacy_hooks.py', away / 'python.exe'
    hooks_py.write_bytes(privacy_hooks.HOOKS_PY.read_bytes())
    python.write_bytes(b'')
    if moved == 'hooks':
        privacy_hooks.install(repo, never, hooks_py=hooks_py)
        hooks_py.unlink()
    else:
        privacy_hooks.install(repo, never, python=str(python))
        python.unlink()
    before = head(repo)
    stage(repo, 'notes.md', 'clean\n')
    refused = run(repo, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-m', 'clean')
    assert refused.returncode != 0 and head(repo) == before
    assert 'missing' in err(refused) and privacy_hooks.FIX in err(refused)
    assert not privacy_hooks.hooks_active(repo)[0]
    with pytest.raises(privacy_hooks.HooksRefused, match='missing'):
        privacy_hooks.install_plan(repo, hooks_py=hooks_py, python=str(python))


def test_autonomous_installs_same_shim(repo):
    assert auto.install_hook(repo) == 'installed'
    hooks = repo / '.git' / 'hooks'
    assert (hooks / 'pre-push').read_bytes() == shim('pre-push')
    assert not (hooks / 'pre-commit').exists() and not (hooks / 'commit-msg').exists()  # P15: no commit hook
    assert auto.hook_state(repo) == 'ours'
    assert auto.remove_hook(repo) == 'removed' and not (hooks / 'pre-push').exists()


def test_old_marker_is_ours(repo):
    hook = hook_file(repo / '.git' / 'hooks', 'pre-push', "#!/bin/sh\n# sinter prepush-scan\nexec python '/x/prepush_scan.py' \"$@\"\n")
    assert privacy_hooks.is_ours(hook.read_bytes()) and auto.hook_state(repo) == 'ours'
    assert [change.kind for change in privacy_hooks.install_plan(repo, hooks=('pre-push',))] == ['write']
    privacy_hooks.install(repo, never, hooks=('pre-push',))
    assert hook.read_bytes() == shim('pre-push')
    hook.write_bytes(b"#!/bin/sh\n# sinter prepush-scan\nexec python '/x/prepush_scan.py' \"$@\"\n")
    privacy_hooks.uninstall(repo)
    assert not hook.exists()


def test_shim_runs_with_space_in_python_path(repo, tmp_path):
    spaced = tmp_path / "py with space's"
    spaced.mkdir()
    python = hook_file(spaced, 'python', f"#!/bin/sh\nexec '{Path(sys.executable).as_posix()}' \"$@\"\n")
    privacy_hooks.install(repo, never, python=str(python))
    assert privacy_hooks.hooks_active(repo) == (True, 'hooks active')
    privacy_on(repo, tmp_path)
    stage(repo, 'notes.md', 'Quillon\n')
    refused = run(repo, 'commit', '-m', 'named')
    assert refused.returncode != 0 and 'private name U1' in err(refused)
    stage(repo, 'notes.md', 'clean\n')
    assert run(repo, 'commit', '-m', 'clean').returncode == 0


def test_apply_changes_refuses_file_changed_since_plan(repo):
    plan = privacy_hooks.install_plan(repo)
    assert all(change.before is None for change in plan)
    late = hook_file(repo / '.git' / 'hooks', 'pre-commit', '#!/bin/sh\necho late\n')
    told = privacy_hooks.apply_changes(plan, never)
    assert told == [f'{plan[0].path}: {privacy_hooks.CHANGED}'] and plan[0].path.name == 'pre-commit'
    assert late.read_bytes() == b'#!/bin/sh\necho late\n'
    assert not (repo / '.git' / 'hooks' / 'pre-push').exists()  # nothing written: plan again


def test_git_commit_refused_when_lists_unreadable(repo, tmp_path):
    """d178 item 3: the lists cannot be read (a folder at the user list's path) -> the commit is refused, loudly."""
    privacy_hooks.install(repo, never)
    privacy_on(repo, tmp_path)
    user_list(tmp_path).unlink()
    user_list(tmp_path).mkdir()
    before = head(repo)
    stage(repo, 'notes.md', 'clean\n')
    refused = run(repo, 'commit', '-m', 'clean')
    said = err(refused)
    assert refused.returncode != 0 and head(repo) == before
    assert str(user_list(tmp_path)) in said and 'make it a UTF-8' in said
    assert not [line for line in said.splitlines() if 'pass' in line.lower() or line.strip().lower() == 'ok']
