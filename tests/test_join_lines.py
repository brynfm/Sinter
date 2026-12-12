"""j205 D1: join the two main lines (sinterlib/join_lines.py). Temp repos only: a bare origin and a home clone whose
local main is a different commit chain with the same tree as origin/main."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

import helpers  # noqa: F401  (puts the repo root on sys.path)
from sinterlib import join_lines
from sinterlib.config import Refusal


def git(repo, *args, check=True, data=False):
    done = subprocess.run(['git', *args], cwd=repo, capture_output=True)
    if check and done.returncode != 0:
        raise AssertionError(f'git {args}: {done.stderr.decode(errors="replace")}')
    if data:
        return done.stdout
    return done.stdout.decode().strip() if check else done.returncode


@pytest.fixture(autouse=True)
def isolated_git(tmp_path_factory, monkeypatch):
    config_file = tmp_path_factory.mktemp('gitcfg') / 'gitconfig'
    config_file.write_text('[user]\n\tname = Zebulon Tester\n\temail = zebulon@example.invalid\n'
                           '[init]\n\tdefaultBranch = main\n', encoding='utf-8')
    fake_home = tmp_path_factory.mktemp('fakehome')
    monkeypatch.setenv('HOME', str(fake_home))
    monkeypatch.setenv('USERPROFILE', str(fake_home))
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(config_file))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.delenv('GIT_DIR', raising=False)
    monkeypatch.delenv('GIT_WORK_TREE', raising=False)
    monkeypatch.delenv('GIT_INDEX_FILE', raising=False)


def build_template(root: Path):
    origin = root / 'origin.git'
    seed = root / 'seed'
    home = root / 'home'
    git(root, 'init', '--bare', '-b', 'main', str(origin))
    git(root, 'clone', str(origin), str(seed))
    (seed / 'alpha.txt').write_text('alpha\n')
    git(seed, 'add', '.')
    git(seed, 'commit', '-m', 'first')
    (seed / 'beta.txt').write_text('beta\n')
    git(seed, 'add', '.')
    git(seed, 'commit', '-m', 'second')
    git(seed, 'push', 'origin', 'main')
    git(root, 'clone', str(origin), str(home))
    tree = git(home, 'rev-parse', 'main^{tree}')
    rewritten = git(home, 'commit-tree', tree, '-m', 'rewritten root')
    git(home, 'update-ref', 'refs/heads/main', rewritten)
    git(home, 'reset', '--hard', '-q')
    git(home, 'branch', 'good', 'main')


@pytest.fixture(scope='session')
def template(tmp_path_factory):
    root = tmp_path_factory.mktemp('template')
    # Session scope: env set by hand, the autouse fixture is per test.
    config_file = root / 'gitconfig'
    config_file.write_text('[user]\n\tname = Zebulon Tester\n\temail = zebulon@example.invalid\n', encoding='utf-8')
    patch = pytest.MonkeyPatch()
    for name, value in {'HOME': str(root), 'USERPROFILE': str(root), 'GIT_CONFIG_GLOBAL': str(config_file),
                        'GIT_CONFIG_NOSYSTEM': '1'}.items():
        patch.setenv(name, value)
    try:
        build_template(root)
    finally:
        patch.undo()
    return root


@pytest.fixture
def lines(template, tmp_path):
    shutil.copytree(template / 'origin.git', tmp_path / 'origin.git')
    shutil.copytree(template / 'home', tmp_path / 'home')
    git(tmp_path / 'home', 'remote', 'set-url', 'origin', str(tmp_path / 'origin.git'))
    return tmp_path


def commit_on_origin(lines, name, content):
    """A route-style commit: made in a fresh clone, pushed to origin main."""
    clone = lines / f'clone-{name}'
    git(lines, 'clone', str(lines / 'origin.git'), str(clone))
    (clone / f'{name}.txt').write_text(content)
    git(clone, 'add', '.')
    git(clone, 'commit', '-m', f'origin {name}')
    git(clone, 'push', 'origin', 'main')
    return clone


def commit_at_home(home, name, content, message=None):
    (home / f'{name}.txt').write_text(content)
    git(home, 'add', '.')
    git(home, 'commit', '-m', message or f'home {name}')


def test_join_makes_one_merge_with_both_parents(lines):
    home = lines / 'home'
    ours = git(home, 'rev-parse', 'refs/heads/main')
    theirs = git(home, 'rev-parse', 'refs/remotes/origin/main')
    assert ours != theirs
    (home / 'staged.txt').write_text('staged\n')
    git(home, 'add', 'staged.txt')
    (home / 'loose.txt').write_text('loose\n')
    before = git(home, 'status', '--porcelain=v1', '-z', data=True)
    code, out = join_lines.join(home, apply=True, fetch=True, cited_roots=[])
    assert code == 0, out
    merged = git(home, 'rev-parse', 'refs/heads/main')
    assert git(home, 'rev-list', '--parents', '-n1', merged).split() == [merged, ours, theirs]
    assert git(home, 'rev-parse', f'{merged}^{{tree}}') == git(home, 'rev-parse', f'{ours}^{{tree}}')
    assert git(home, 'log', '-1', '--format=%s', merged) == join_lines.MESSAGE
    assert git(home, 'status', '--porcelain=v1', '-z', data=True) == before
    assert git(home, 'merge-base', '--is-ancestor', 'refs/remotes/origin/main', 'refs/heads/main', check=False) == 0


def test_join_refuses_different_trees(lines):
    home = lines / 'home'
    commit_on_origin(lines, 'gamma', 'gamma\n')
    ours = git(home, 'rev-parse', 'refs/heads/main')
    code, out = join_lines.join(home, apply=True, cited_roots=[])
    assert code == 1 and 'tree' in ' '.join(out).lower()
    assert git(home, 'rev-parse', 'refs/heads/main') == ours
    with pytest.raises(Refusal):
        join_lines.plan_join(home)


def test_join_refuses_when_main_moved(lines, monkeypatch):
    home = lines / 'home'
    ours = git(home, 'rev-parse', 'refs/heads/main')
    real_plan = join_lines.plan_join
    moved = {}

    def plan_then_move(repo, **kwargs):
        planned = real_plan(repo, **kwargs)
        git(repo, 'commit', '--allow-empty', '-m', 'moved meanwhile')
        moved['tip'] = git(repo, 'rev-parse', 'refs/heads/main')
        return planned

    monkeypatch.setattr(join_lines, 'plan_join', plan_then_move)
    code, out = join_lines.join(home, apply=True, cited_roots=[])
    text = '\n'.join(out)
    assert code == 1
    assert git(home, 'rev-parse', 'refs/heads/main') == moved['tip'] != ours
    assert ours in text
    assert git(home, 'rev-parse', 'refs/remotes/origin/main') in text


def test_join_plan_writes_nothing(lines):
    home = lines / 'home'
    refs_before = git(home, 'for-each-ref')
    objects_before = git(home, 'count-objects', '-v')
    status_before = git(home, 'status', '--porcelain=v1', '-z', data=True)
    code, out = join_lines.join(home, apply=False, fetch=False, cited_roots=[home / 'docs'])
    text = '\n'.join(out)
    assert code == 0
    assert git(home, 'rev-parse', 'refs/heads/main') in text
    assert git(home, 'rev-parse', 'refs/remotes/origin/main') in text
    assert git(home, 'rev-parse', 'main^{tree}') in text
    assert 'cited unreachable: 0' in text
    assert git(home, 'for-each-ref') == refs_before
    assert git(home, 'count-objects', '-v') == objects_before
    assert git(home, 'status', '--porcelain=v1', '-z', data=True) == status_before


def test_bundle_verifies_and_lists_heads(lines):
    home = lines / 'home'
    out_file = lines / 'backup.bundle'
    got = join_lines.bundle(home, out_file)
    assert got == [f'main {git(home, "rev-parse", "refs/heads/main")}',
                   f'origin/main {git(home, "rev-parse", "refs/remotes/origin/main")}',
                   f'good {git(home, "rev-parse", "refs/heads/good")}']
    assert git(home, 'bundle', 'verify', str(out_file), check=False) == 0


def test_bundle_refuses_existing_file(lines):
    existing = lines / 'there.bundle'
    existing.write_bytes(b'keep me')
    with pytest.raises(Refusal):
        join_lines.bundle(lines / 'home', existing)
    assert existing.read_bytes() == b'keep me'


def test_cited_hashes_stay_reachable(lines):
    home = lines / 'home'
    ours = git(home, 'rev-parse', 'refs/heads/main')
    theirs = git(home, 'rev-parse', 'refs/remotes/origin/main')
    docs = home / 'docs'
    docs.mkdir()
    (docs / 'note.md').write_text(f'cites {theirs} and the short {theirs[:9]} and {ours} and deadbeef00 here\n')
    (docs / 'code.py').write_text(f'# {git(home, "rev-parse", "refs/remotes/origin/main~1")}\n')
    assert join_lines.cited_unreachable(home, [docs, home / 'absent'], ours) == {theirs}
    code, out = join_lines.join(home, apply=False, fetch=False, cited_roots=[docs])
    assert code == 0 and 'cited unreachable: 1' in '\n'.join(out)
    code, out = join_lines.join(home, apply=True, fetch=False, cited_roots=[docs])
    assert code == 0, out
    assert join_lines.cited_unreachable(home, [docs], git(home, 'rev-parse', 'refs/heads/main')) == set()


def test_already_joined_refused(lines):
    home = lines / 'home'
    assert join_lines.join(home, apply=True, cited_roots=[])[0] == 0
    joined = git(home, 'rev-parse', 'refs/heads/main')
    code, out = join_lines.join(home, apply=True, cited_roots=[])
    assert code == 1 and 'Lines already joined.' in '\n'.join(out)
    assert git(home, 'rev-parse', 'refs/heads/main') == joined


def test_join_again_after_new_divergence(lines):
    home = lines / 'home'
    assert join_lines.join(home, apply=True, cited_roots=[])[0] == 0
    first_merge = git(home, 'rev-parse', 'refs/heads/main')
    commit_at_home(home, 'delta', 'delta\n')
    commit_on_origin(lines, 'delta', 'delta\n')
    code, out = join_lines.join(home, apply=True, cited_roots=[])
    assert code == 0, out
    second_merge = git(home, 'rev-parse', 'refs/heads/main')
    theirs = git(home, 'rev-parse', 'refs/remotes/origin/main')
    assert second_merge != first_merge
    assert git(home, 'rev-list', '--parents', '-n1', second_merge).split()[2] == theirs
    for ancestor in (first_merge, theirs):
        assert git(home, 'merge-base', '--is-ancestor', ancestor, second_merge, check=False) == 0
    assert git(home, 'rev-parse', f'{second_merge}^{{tree}}') == git(home, 'rev-parse', f'{theirs}^{{tree}}')


def test_status_runs_without_optional_locks(lines, monkeypatch):
    """T1-m1: a re-join runs in the live checkout beside other sessions: git status must not take the index lock."""
    calls = []
    real = join_lines.run_git

    def spy(repo, *args, **kwargs):
        calls.append(args)
        return real(repo, *args, **kwargs)
    monkeypatch.setattr(join_lines, 'run_git', spy)
    code, out = join_lines.join(lines / 'home', apply=True, fetch=False, cited_roots=[])
    assert code == 0, out
    status_calls = [args for args in calls if 'status' in args]
    assert len(status_calls) == 2 and all(args[0] == '--no-optional-locks' for args in status_calls), status_calls


def test_fetch_text_when_git_did_not_run(lines, monkeypatch):
    monkeypatch.setattr(join_lines.process, 'run_bounded', lambda *args, **kwargs: None)
    code, out = join_lines.join(lines / 'home', apply=False, cited_roots=[])
    assert (code, out) == (1, [f'git fetch origin did not run or did not finish within '
                               f'{join_lines.FETCH_TIMEOUT:g} s'])


def test_post_check_failure_prints_a_working_undo(lines, monkeypatch):
    home = lines / 'home'
    ours = git(home, 'rev-parse', 'refs/heads/main')
    real, tips = join_lines.cited_unreachable, []

    def cited(repo, roots, tip):  # the check after the move finds a newly unreachable commit
        tips.append(tip)
        found = real(repo, roots, tip)
        return found if len(tips) == 1 else found | {'f' * 40}
    monkeypatch.setattr(join_lines, 'cited_unreachable', cited)
    code, out = join_lines.join(home, apply=True, fetch=False, cited_roots=[])
    merged = git(home, 'rev-parse', 'refs/heads/main')
    assert code == 1 and merged != ours, out
    assert out[-3:] == ['Post-check failed: a cited commit became unreachable.', f'Before {ours}, after {merged}.',
                        f'Undo: git update-ref refs/heads/main {ours} {merged}']
    git(home, *out[-1].removeprefix('Undo: git ').split())
    assert git(home, 'rev-parse', 'refs/heads/main') == ours


def test_cli_main_plan_default_repo_and_bundle(lines, monkeypatch, capsys):
    home = lines / 'home'
    main_hash = git(home, 'rev-parse', 'refs/heads/main')
    monkeypatch.chdir(home)  # no --repo: the work tree it runs in
    assert join_lines.main(['--no-fetch']) == 0
    out = capsys.readouterr().out
    assert f'ours   {main_hash}' in out and 'Plan only; --apply makes the merge commit.' in out, out
    target = lines / 'cli.bundle'
    assert join_lines.main(['--repo', str(home), '--bundle', str(target)]) == 0
    assert capsys.readouterr().out.splitlines()[0] == f'main {main_hash}'
    assert git(home, 'rev-parse', 'refs/heads/main') == main_hash  # --bundle returns before any join
    assert join_lines.main(['--repo', str(home), '--bundle', str(target)]) == 1
    assert 'refusing to overwrite' in capsys.readouterr().out


def test_cited_short_prefix_alone_resolves(lines):
    home = lines / 'home'
    ours = git(home, 'rev-parse', 'refs/heads/main')
    parent = git(home, 'rev-parse', 'refs/remotes/origin/main~1')  # unreachable from ours in the template
    docs = home / 'docs'
    docs.mkdir()
    (docs / 'note.md').write_text(f'cites only the short {parent[:10]} here\n')
    assert join_lines.cited_unreachable(home, [docs], ours) == {parent}


def test_join_commit_has_the_sinter_identity_and_no_signature(lines):
    """T1-m6: global identity is the fixture's other person; a signing config with no signer must not matter."""
    home = lines / 'home'
    git(home, 'config', '--local', 'commit.gpgsign', 'true')
    git(home, 'config', '--local', 'gpg.program', str(lines / 'no-such-signer'))
    code, out = join_lines.join(home, apply=True, fetch=False, cited_roots=[])
    assert code == 0, out
    merged = git(home, 'rev-parse', 'refs/heads/main')
    assert join_lines.DEV_IDENTITY == 'Sinter <sinter@example.invalid>'  # j489 D10: dev commits unchanged (j214 D4)
    who = join_lines.DEV_IDENTITY
    assert git(home, 'log', '-1', '--format=%an <%ae>|%cn <%ce>', merged) == f'{who}|{who}'
    assert 'gpgsig' not in git(home, 'cat-file', 'commit', merged)
