"""Pi tree reads: landed-through, the rebase line, the branch tip (temp git repos only)."""
from __future__ import annotations

import json
import shlex
import subprocess

import pytest

import sessions_land_branch as land_branch
import sessions_land_state as land_state
import sessions_pi_tree as pi_tree
from land_helpers import git_ok

ROLE = 'r'
BRANCH = 'pi/' + ROLE


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A main tree on `main` with commit A; no machine or user git config reaches it."""
    empty = tmp_path / 'gitconfig'
    empty.write_text('', encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(empty))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    folder = tmp_path / 'proj'
    folder.mkdir()
    git_ok(folder, 'init', '-q', '-b', 'main')
    for key, value in (('user.name', 'Tree Tester'), ('user.email', 'tree.tester@example.invalid'),
                       ('commit.gpgsign', 'false')):
        git_ok(folder, 'config', key, value)
    _commit(folder, 'a.txt', 'A')
    return folder


def _commit(folder, name, message):
    (folder / name).write_text(message + '\n', encoding='utf-8')
    git_ok(folder, 'add', '--', name)
    git_ok(folder, 'commit', '-q', '-m', message)
    return git_ok(folder, 'rev-parse', 'HEAD')


def _record(repo, landed):
    path = land_branch.branch_record_path(land_state.common_dir(repo), ROLE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'landed': landed, 'pending': None}), encoding='utf-8')


def _on_branch(repo, *names):
    """pi/r off main with one commit per name; main checked out again. The shas, in order."""
    git_ok(repo, 'checkout', '-q', '-b', BRANCH)
    shas = [_commit(repo, name, name) for name in names]
    git_ok(repo, 'checkout', '-q', 'main')
    return shas


def _cherry_picked(repo, *shas):
    """Main moves first (a rebased landing), else a same-second cherry-pick is the very same commit."""
    _commit(repo, 'm.txt', 'M')
    git_ok(repo, 'cherry-pick', *shas)


def _rebased_landing(repo):
    b, = _on_branch(repo, 'b.txt')
    _cherry_picked(repo, b)
    _record(repo, [b])
    return b


def _noop_landing(repo):
    b, = _on_branch(repo, 'b.txt')
    git_ok(repo, 'merge', '-q', '--ff-only', b)
    _record(repo, [b])
    return b


def _two_landed_reset(repo):
    b1, b2 = _on_branch(repo, 'b1.txt', 'b2.txt')
    _cherry_picked(repo, b1, b2)
    _record(repo, [b2])
    git_ok(repo, 'branch', '-f', BRANCH, b1)


def _rebase_branch(repo):
    git_ok(repo, 'checkout', '-q', BRANCH)
    git_ok(repo, 'rebase', '-q', 'main')
    git_ok(repo, 'checkout', '-q', 'main')


def _rebased_then_rebase(repo):
    _rebased_landing(repo)
    _rebase_branch(repo)


def _rebased_then_new(repo):
    """A rebased landing, then the session's next commit C on top of B, the tree not rebased yet. C's sha."""
    _rebased_landing(repo)
    git_ok(repo, 'checkout', '-q', BRANCH)
    c = _commit(repo, 'c.txt', 'C')
    git_ok(repo, 'checkout', '-q', 'main')
    return c


def _rebased_then_new_then_rebase(repo):
    _rebased_then_new(repo)
    _rebase_branch(repo)


def _noop_then_new(repo):
    _noop_landing(repo)
    git_ok(repo, 'checkout', '-q', BRANCH)
    _commit(repo, 'c.txt', 'C')
    git_ok(repo, 'checkout', '-q', 'main')


@pytest.mark.parametrize('setup, expected', [
    (_rebased_landing, True),
    (_rebased_then_rebase, False),
    (_noop_landing, False),
    (_noop_then_new, False),
    (_two_landed_reset, True),
    (_rebased_then_new, True),
    (_rebased_then_new_then_rebase, False),
], ids=['rebased-landing', 'after-rebase', 'noop-landing', 'noop-then-new-commit', 'two-landed-reset-to-first',
        'rebased-then-new-commit', 'rebased-then-new-commit-then-rebase'])
def test_tree_holds_landed_cases(repo, setup, expected):
    setup(repo)
    assert pi_tree.tree_holds_landed(repo, ROLE) is expected


def test_tree_holds_landed_not_a_repo(tmp_path):
    assert pi_tree.tree_holds_landed(tmp_path / 'nowhere', ROLE) is False
    plain = tmp_path / 'plain'
    plain.mkdir()
    assert pi_tree.tree_holds_landed(plain, ROLE) is False


def test_tree_holds_landed_skips_a_failing_merge_base(repo):
    b, = _on_branch(repo, 'b.txt')
    _cherry_picked(repo, b)
    _record(repo, ['f' * 40, b])  # the first sha is no object: skipped, the second still counts
    assert pi_tree.tree_holds_landed(repo, ROLE) is True


def test_git_failure_holds_no_landed_and_leaves_the_tip_unread(repo, monkeypatch):
    _rebased_landing(repo)

    def timed_out(*args, **kwargs):
        raise subprocess.TimeoutExpired(args, 1)

    monkeypatch.setattr(subprocess, 'run', timed_out)
    assert pi_tree.tree_holds_landed(repo, ROLE) is False
    with pytest.raises(pi_tree.Unread, match=pi_tree.GIT_FAILED):
        pi_tree.branch_tip(repo, ROLE)


def test_git_calls_carry_the_tree_timeout(repo, monkeypatch):
    _rebased_landing(repo)
    seen = []
    real = subprocess.run

    def spy(*args, **kwargs):
        seen.append(kwargs.get('timeout'))
        return real(*args, **kwargs)

    monkeypatch.setattr(pi_tree, 'TREE_GIT_SECONDS', 123)
    monkeypatch.setattr(subprocess, 'run', spy)
    pi_tree.tree_holds_landed(repo, ROLE)
    assert 123 in seen


def test_target_of(repo):
    assert pi_tree.target_of(repo) == 'main'
    git_ok(repo, 'checkout', '-q', '--detach')
    assert pi_tree.target_of(repo) is None


def test_a_target_whose_name_git_start_refuses(repo):
    b, = _on_branch(repo, 'b.txt')
    git_ok(repo, 'checkout', '-q', '-b', '100%Gain')
    assert pi_tree.branch_tip(repo, ROLE) == b


def test_branch_tip_cases(repo):
    b, = _on_branch(repo, 'b.txt')  # ahead, nothing landed
    assert pi_tree.branch_tip(repo, ROLE) == b
    assert len(b) == 40
    _record(repo, [b])  # tip == landed
    assert pi_tree.branch_tip(repo, ROLE) is None
    git_ok(repo, 'checkout', '-q', BRANCH)
    c = _commit(repo, 'c.txt', 'C')  # C on top of landed B
    git_ok(repo, 'checkout', '-q', 'main')
    assert pi_tree.branch_tip(repo, ROLE) == c
    git_ok(repo, 'branch', '-f', BRANCH, 'main')  # R empty
    assert pi_tree.branch_tip(repo, ROLE) is None


def test_branch_tip_after_rebased_landing_and_new_commit(repo):
    """T2-M4: a rebased landing, then C on top of B: C is the tip while the tree still holds B, C's rewrite once the
    tree rebases (git drops B: its copy is on the target)."""
    c = _rebased_then_new(repo)
    assert pi_tree.branch_tip(repo, ROLE) == c
    _rebase_branch(repo)
    rewritten = git_ok(repo, 'rev-parse', BRANCH)
    assert rewritten != c and pi_tree.branch_tip(repo, ROLE) == rewritten
    assert git_ok(repo, 'rev-list', 'main..' + BRANCH).split() == [rewritten]


def test_branch_tip_ancestor_of_landed(repo):
    b1, b2 = _on_branch(repo, 'b1.txt', 'b2.txt')
    _record(repo, [b2])
    git_ok(repo, 'branch', '-f', BRANCH, b1)
    assert pi_tree.branch_tip(repo, ROLE) is None


def test_branch_tip_after_noop_landing(repo):
    _noop_then_new(repo)
    tip = git_ok(repo, 'rev-parse', BRANCH)
    assert pi_tree.branch_tip(repo, ROLE) == tip


def test_branch_tip_branch_missing(repo):
    assert pi_tree.branch_tip(repo, ROLE) is None


def test_landed_through_is_land_rule(repo):
    git_ok(repo, 'checkout', '-q', '-b', BRANCH)
    b = _commit(repo, 'b.txt', 'B')
    c = _commit(repo, 'c.txt', 'C')
    a = git_ok(repo, 'rev-parse', 'main')
    assert land_branch.landed_through(repo, [b], b) is True
    assert land_branch.landed_through(repo, [b], a) is True  # an ancestor of a landed sha
    assert land_branch.landed_through(repo, [b], c) is False


def test_rebase_line(repo):
    _rebased_landing(repo)
    tree = repo / '.claude' / 'worktrees' / 'pi-r'
    assert pi_tree.rebase_line(repo, ROLE, tree) == pi_tree.REBASE_FIRST.format(target='main',
                                                                                tree=shlex.quote(str(tree)),
                                                                                branch='main')
    git_ok(repo, 'checkout', '-q', BRANCH)
    git_ok(repo, 'rebase', '-q', 'main')
    git_ok(repo, 'checkout', '-q', 'main')
    assert pi_tree.rebase_line(repo, ROLE, tree) is None


def test_tree_of_is_under_the_repository_top(repo, tmp_path):
    inner = repo / 'sub'
    inner.mkdir()
    assert pi_tree.tree_of(inner, ROLE) == repo / '.claude' / 'worktrees' / 'pi-r'
    assert pi_tree.tree_of(tmp_path / 'nowhere', ROLE) is None


def test_rebase_line_quotes_a_tree_path_with_spaces(repo):
    _rebased_landing(repo)
    tree = repo / 'a b' / 'pi-r'
    assert pi_tree.rebase_line(repo, ROLE, tree) == pi_tree.REBASE_FIRST.format(target='main', tree=f"'{tree}'",
                                                                                branch='main')


def _active(command):
    """What a POSIX shell reads as syntax in `command`: characters outside quotes, and $ or a backtick inside double
    quotes (single quotes keep everything literal)."""
    found, quote = [], None
    for char in command:
        if quote == "'":
            quote = None if char == "'" else quote
        elif quote == '"':
            quote = None if char == '"' else quote
            found += [char] if char in '$`' else []
        elif char in ("'", '"'):
            quote = char
        else:
            found.append(char)
    return ''.join(found)


def test_rebase_line_names_a_branch_that_looks_like_an_option_in_full(tmp_path, monkeypatch):
    monkeypatch.setattr(pi_tree, 'tree_holds_landed', lambda project, role: True)
    monkeypatch.setattr(pi_tree, 'target_of', lambda project: '--exec=id')
    line = pi_tree.rebase_line(tmp_path, ROLE, tmp_path)
    assert line.endswith(' rebase refs/heads/--exec=id).')


def test_rebase_line_is_shell_safe(tmp_path, monkeypatch):
    """T4-N1: a model pastes the command into a shell: the tree path and the branch are one literal word each there,
    whatever they hold ($, &, a backtick, parens, a quote): nothing of either outside single quotes."""
    monkeypatch.setattr(pi_tree, 'tree_holds_landed', lambda project, role: True)
    monkeypatch.setattr(pi_tree, 'target_of', lambda project: 'rel$x(1)')
    tree = tmp_path / "a $HOME & `id` (x) it's" / 'pi-r'
    line = pi_tree.rebase_line(tmp_path, ROLE, tree)
    command = line[line.index('(git ') + 1:line.rindex(').')]
    assert shlex.split(command) == ['git', '-C', str(tree), 'rebase', 'rel$x(1)']
    assert not set(_active(command)) & set('$&`()'), command
