"""Tests for the privacy hooks' install (j277 T6; spec D7): marked shims baking the installing Python and privacy_hooks.py,
a foreign untracked hook chained only after yes and never overwritten, a hooks folder in the work tree (husky,
`.githooks`) given one path-free guarded line, every write checked against the bytes planned. Every repo sits under
tmp_path; invented names only."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import privacy_hooks
import privacy_hooks_install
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
    assert 'Sinter removed for good: delete this hook' in err(refused) and 'hooks/pre-commit' in err(refused)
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


def shared_hooks(tmp_path, *repos):
    """One hooks folder outside every repo (a global core.hooksPath), set in each tmp repo's own config only."""
    folder = tmp_path / 'shared-hooks'
    folder.mkdir(exist_ok=True)
    for each in repos:
        git(each, 'config', 'core.hooksPath', folder.as_posix())
    return folder


def files(folder):
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def test_shared_hooks_folder_refused_lines_by_hand_other_repo_commits(repo, tmp_path):
    """review I1: a hooks folder other repos run too gets nothing written; the guarded lines, added by hand, pass in a
    repo without the privacy hook."""
    other = new_repo(tmp_path, 'other')
    shared = shared_hooks(tmp_path, repo, other)
    hook_file(shared, 'pre-commit', '#!/bin/sh\necho team >&2\n')
    untouched = files(shared)
    with pytest.raises(privacy_hooks.SharedHooks) as refused:
        privacy_hooks.install(repo, never)
    said = str(refused.value)
    assert 'is shared by other repos' in said and str(privacy_hooks.place_of(repo).hooks) in said
    assert all(privacy_hooks.guard_block(name) in said for name in HOOKS)
    assert files(shared) == untouched and not (repo / '.git' / 'sinter-hooks').exists()
    active = privacy_hooks.hooks_active(repo)
    assert not active[0] and 'is shared by other repos' in active[1]
    for name in HOOKS:  # the lines added by hand, right after the shebang
        first, _, rest = ((shared / name).read_text(encoding='utf-8') if (shared / name).exists() else '#!/bin/sh\n'
                          ).partition('\n')
        hook_file(shared, name, f'{first}\n{privacy_hooks.guard_block(name)}\n{rest}')
    by_hand = files(shared)
    privacy_hooks.install(repo, never)  # this repo's own shims only
    assert files(shared) == by_hand and privacy_hooks.hooks_active(repo) == (True, 'hooks active')
    privacy_on(repo, tmp_path)
    stage(repo, 'notes.md', 'Quillon\n')
    named = run(repo, 'commit', '-m', 'named')
    assert named.returncode != 0 and 'private name U1' in err(named)
    stage(other, 'notes.md', 'Quillon\n')
    done = run(other, '-c', 'user.name=o', '-c', 'user.email=o@o', 'commit', '-m', 'other')
    assert done.returncode == 0 and 'team' in err(done), err(done)
    privacy_hooks.uninstall(repo)
    assert files(shared) == by_hand


def test_autonomous_shared_hooks_folder_writes_nothing_there(repo, tmp_path):
    shared = shared_hooks(tmp_path, repo)
    assert auto.install_hook(repo) == 'shared'
    assert not files(shared) and not (repo / '.git' / 'sinter-hooks').exists()
    assert privacy_hooks.GUARDED_LINE.format(name='pre-push') in auto.chain_line(repo)
    assert auto.hook_file(repo) == privacy_hooks.place_of(repo).hooks / 'pre-push'


HUSKY_H = ('#!/usr/bin/env sh\nn=$(basename "$0")\ns=$(dirname "$(dirname "$0")")/$n\n[ ! -f "$s" ] && exit 0\n'
           'sh -e "$s" "$@"\n')


def husky(folder):
    """husky v9 as `npm install` leaves it: generated, gitignored `.husky/_` (`h`, one stub per hook) running the
    tracked `.husky/<name>`; core.hooksPath = .husky/_."""
    generated = folder / '.husky' / '_'
    for name in HOOKS:
        hook_file(generated, name, '#!/usr/bin/env sh\n. "$(dirname "$0")/h"\n')
    hook_file(generated, 'h', HUSKY_H)
    hook_file(generated, '.gitignore', '*\n')
    git(folder, 'config', 'core.hooksPath', '.husky/_')
    return generated


@pytest.mark.parametrize('wrap', ['# {}', '  #{}', "echo '{}'"])
def test_guarded_line_in_a_comment_or_echo_is_not_active(repo, wrap):
    """final-a M2: a guarded line inside a comment or an echo runs nothing: hooks inactive, install adds it again."""
    hook_file(repo / '.husky', 'pre-commit', 'echo team >&2\n')
    husky(repo)
    privacy_hooks.install(repo, lambda change: True)
    script = repo / '.husky' / 'pre-commit'
    line = privacy_hooks.GUARDED_LINE.format(name='pre-commit')
    script.write_bytes(script.read_bytes().replace(line.encode(), wrap.format(line).encode()))
    assert line in script.read_text(encoding='utf-8') and not privacy_hooks.hooks_active(repo)[0]
    assert [change for change in privacy_hooks.install_plan(repo) if change.path == script]


def test_husky_guarded_line_in_tracked_script_survives_regeneration(repo, tmp_path):
    """review I2: the line goes in `.husky/<name>` (husky v9 scripts: no shebang), never in the generated `.husky/_`."""
    hook_file(repo / '.husky', 'pre-commit', 'echo team >&2\n')
    generated = husky(repo)
    asked = []
    privacy_hooks.install(repo, lambda change: asked.append(change) or True)
    assert sorted((change.path.parent.name, change.path.name, change.kind) for change in asked) == [
        ('.husky', name, 'tracked-line') for name in sorted(HOOKS)]
    for name in HOOKS:
        assert privacy_hooks.GUARDED_LINE.format(name=name) in (repo / '.husky' / name).read_text(encoding='utf-8')
    assert (repo / '.husky' / 'pre-commit').read_text(encoding='utf-8').endswith('echo team >&2\n')
    shutil.rmtree(generated)
    husky(repo)  # the next `npm install` regenerates `.husky/_`
    assert privacy_hooks.hooks_active(repo) == (True, 'hooks active')
    privacy_on(repo, tmp_path)
    stage(repo, 'notes.md', 'Quillon\n')
    named = run(repo, 'commit', '-m', 'named')
    assert named.returncode != 0 and 'private name U1' in err(named)
    stage(repo, 'notes.md', 'clean\n')
    done = run(repo, 'commit', '-m', 'clean')
    assert done.returncode == 0 and 'team' in err(done), err(done)


@pytest.mark.parametrize('pasted', ['no note line', 'no final newline'])
def test_uninstall_keeps_the_side_shim_a_hook_still_runs(repo, pasted):
    """review M1: our chain lines pasted by hand (not byte-exact): the shim they run stays."""
    hooks = repo / '.git' / 'hooks'
    text = (f'#!/bin/sh\n{privacy_hooks.CHAIN_LINE.format(name="pre-commit")}\necho mine >&2\n'
            if pasted == 'no note line' else f'#!/bin/sh\necho mine >&2\n{privacy_hooks.chain_block("pre-commit")}')
    hook_file(hooks, 'pre-commit', text)
    privacy_hooks.install(repo, never, hooks=('pre-commit',))  # its line already there: the side shim only
    side = repo / '.git' / 'sinter-hooks' / 'pre-commit'
    assert side.read_bytes() == shim('pre-commit')
    told = privacy_hooks.uninstall(repo, hooks=('pre-commit',))
    assert side.read_bytes() == shim('pre-commit') and (hooks / 'pre-commit').read_bytes() == text.encode()
    assert [line for line in told if line.startswith('kept') and 'take its lines out first' in line]
    stage(repo, 'notes.md', 'clean\n')
    done = run(repo, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-m', 'clean')
    assert done.returncode == 0 and 'mine' in err(done), err(done)


def test_remove_hook_not_removed_while_ours_still_runs_or_changed(repo, monkeypatch):
    """review M1: remove_hook says `removed` only when nothing of ours runs any more."""
    hook = hook_file(repo / '.git' / 'hooks', 'pre-push', f'#!/bin/sh\n{privacy_hooks.CHAIN_LINE.format(name="pre-push")}\n')
    assert auto.install_hook(repo) == 'installed' and auto.hook_state(repo) == 'ours'
    assert auto.remove_hook(repo) == 'unknown' and auto.hook_state(repo) == 'ours'
    hook.unlink()
    assert auto.install_hook(repo) == 'installed' and hook.read_bytes() == shim('pre-push')

    def changed_under_me(root, hooks):  # someone rewrote the hook between the read and the delete
        hook.write_bytes(b'#!/bin/sh\necho theirs\n')
        return [f'{hook}: {privacy_hooks.CHANGED}']
    monkeypatch.setattr(privacy_hooks, 'uninstall', changed_under_me)
    assert auto.remove_hook(repo) == 'unknown'


def link_or_skip(link, target):
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip('symlinks unavailable here (Windows without the privilege)')


def test_symlinked_hook_refused_lines_printed_link_kept(repo):
    """review M2: a hook that is a link to a tracked script: nothing written through it or over it."""
    script = hook_file(repo / 'scripts', 'pre-commit', '#!/bin/sh\necho team >&2\n')
    hook = repo / '.git' / 'hooks' / 'pre-commit'
    hook.parent.mkdir(exist_ok=True)
    link_or_skip(hook, Path('..', '..', 'scripts', 'pre-commit'))
    with pytest.raises(privacy_hooks.NotShell, match='is a link') as refused:
        privacy_hooks.install(repo, lambda change: True)
    assert privacy_hooks.chain_block('pre-commit') in str(refused.value)
    assert hook.is_symlink() and script.read_bytes() == b'#!/bin/sh\necho team >&2\n'


def test_hook_seen_as_link_never_written_through(repo, monkeypatch):
    """review M2 where this machine makes no symlink: the hook reported as a link gets the same refusal, and uninstall
    leaves a chain block in it (and the shim it runs)."""
    hook = hook_file(repo / '.git' / 'hooks', 'pre-commit', '#!/bin/sh\necho team >&2\n')
    real = Path.is_symlink
    monkeypatch.setattr(Path, 'is_symlink', lambda self: self == hook or real(self))
    with pytest.raises(privacy_hooks.NotShell, match='is a link'):
        privacy_hooks.install(repo, lambda change: True)
    assert hook.read_bytes() == b'#!/bin/sh\necho team >&2\n' and not (repo / '.git' / 'sinter-hooks').exists()
    chained = f'#!/bin/sh\n{privacy_hooks.chain_block("pre-commit")}\necho team >&2\n'.encode()
    hook.write_bytes(chained)  # the lines added by hand
    privacy_hooks.install(repo, never, hooks=('pre-commit',))
    privacy_hooks.uninstall(repo, hooks=('pre-commit',))
    assert hook.read_bytes() == chained and (repo / '.git' / 'sinter-hooks' / 'pre-commit').read_bytes() == shim('pre-commit')


def test_hook_git_skips_without_execute_bit_is_inactive(repo, monkeypatch):
    """review M3: a chained foreign hook without its execute bit: git ignores it, so ours does not run."""
    hook = hook_file(repo / '.git' / 'hooks', 'pre-commit', '#!/bin/sh\necho mine >&2\n')
    privacy_hooks.install(repo, lambda change: True)
    assert privacy_hooks.hooks_active(repo) == (True, 'hooks active')
    hook.chmod(0o644)
    if sys.platform == 'win32':  # no execute bit here: report the hook as Linux would
        real = privacy_hooks_install._executable
        monkeypatch.setattr(privacy_hooks_install, '_executable', lambda path: path != hook and real(path))
    active = privacy_hooks.hooks_active(repo)
    assert not active[0] and 'not executable' in active[1] and 'pre-commit' in active[1]


def test_apply_changes_refuses_only_the_file_changed_after_its_yes(repo):
    """review M4: apply_changes' second check: the file edited between the yes and the write is refused, the rest
    written."""
    hooks = repo / '.git' / 'hooks'
    mine, late = '#!/bin/sh\necho mine >&2\n', b'#!/bin/sh\necho late >&2\n'
    hook_file(hooks, 'pre-commit', mine)
    hook_file(hooks, 'pre-push', mine)

    def yes_then_edited(change):
        if change.path.name == 'pre-commit':
            change.path.write_bytes(late)
        return True
    told = privacy_hooks.install(repo, yes_then_edited)
    refused = [line for line in told if line.endswith(privacy_hooks.CHANGED)]
    assert len(refused) == 1 and 'pre-commit' in refused[0]
    assert (hooks / 'pre-commit').read_bytes() == late
    assert privacy_hooks.CHAIN_LINE.format(name='pre-push').encode() in (hooks / 'pre-push').read_bytes()
    assert (hooks / 'commit-msg').read_bytes() == shim('commit-msg')
    assert all((repo / '.git' / 'sinter-hooks' / name).read_bytes() == shim(name) for name in ('pre-commit', 'pre-push'))


def test_install_from_a_linked_worktree_uses_the_common_dir(repo, tmp_path):
    """review M4: shims and side shims land in the common dir; both trees see the hooks active."""
    tree = tmp_path / 'tree'
    git(repo, 'worktree', 'add', '-q', '-b', 'side', str(tree))
    hook_file(repo / '.git' / 'hooks', 'pre-commit', '#!/bin/sh\necho mine >&2\n')
    privacy_hooks.install(tree, lambda change: True)
    assert (repo / '.git' / 'sinter-hooks' / 'pre-commit').read_bytes() == shim('pre-commit')
    assert (repo / '.git' / 'hooks' / 'pre-push').read_bytes() == shim('pre-push')
    assert not (repo / '.git' / 'worktrees' / 'tree' / 'sinter-hooks').exists()
    assert all(privacy_hooks.hooks_active(folder) == (True, 'hooks active') for folder in (repo, tree))
    stage(tree, 'notes.md', 'clean\n')
    done = run(tree, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-m', 'clean')
    assert done.returncode == 0 and 'mine' in err(done), err(done)
