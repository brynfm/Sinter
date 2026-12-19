"""Landed worktrees removed (j548 Part B): `land --branch` removes the landed job's own tree right after the landing,
`worktrees --clean` the ones kept then; the branch always stays, anything git could lose keeps the tree. Real git
repositories under tmp_path (test_land_branch's repo), session records under its config folder."""
import json
from pathlib import Path

import pytest

import sessions
import sessions_worktrees_landed as landed_trees
from helpers import NOW
from land_helpers import commit, edit, git_ok
from sessions_base import Refusal
from test_land_branch import BRANCH, common, host_view, main_commit, pi_commit, repo, stays_in_tmp  # noqa: F401
from test_land_worktree import AUTHOR, coordinated  # noqa: F401  coordinated: autouse

SESSION = '33333333-3333-3333-3333-333333333333'
PID = 4242


@pytest.fixture(autouse=True)
def git_in_tmp(tmp_path, monkeypatch):
    """Every git run of the judge, its worktree remove included, names a folder under tmp_path."""
    root = tmp_path.resolve()
    real = landed_trees._git

    def guarded(cwd, *args):
        assert Path(cwd).resolve().is_relative_to(root), cwd  # strict: no "unsure counts as inside" (review B-3)
        return real(cwd, *args)

    monkeypatch.setattr(landed_trees, '_git', guarded)


@pytest.fixture
def ready(repo):
    """The repo with a readable, empty session records folder, and `.superpowers/`, `__pycache__/` ignored."""
    (records(repo)).mkdir(parents=True, exist_ok=True)
    exclude = common(repo) / 'info' / 'exclude'
    exclude.parent.mkdir(exist_ok=True)
    exclude.write_text('.superpowers/\n__pycache__/\n', encoding='utf-8')
    return repo


def records(repo) -> Path:
    return Path(repo.env['CLAUDE_CONFIG_DIR']) / 'sessions'


def job_tree(repo, branch, *texts):
    """A worktree on a new branch `branch` from main's HEAD; each of `texts` one commit there. (tree, shas)."""
    tree = repo.main / '.claude' / 'worktrees' / branch
    git_ok(repo.main, 'worktree', 'add', '-q', str(tree), '-b', branch)
    shas = []
    for index, text in enumerate(texts):
        edit(tree, f'tools/{branch}_{index}.py', text + '\n')
        shas.append(commit(tree, f'{branch} work {index}'))
    return tree, shas


def squash_branch(repo, source, name):
    """Branch `name` at one commit on main's HEAD holding `source`'s files: a squash landing's branch."""
    squash = git_ok(repo.main, 'commit-tree', f'{source}^{{tree}}', '-p', 'HEAD', '-m', f'{source} squashed')
    git_ok(repo.main, 'branch', name, squash)
    return squash


def land(repo, branch, sha, capsys):
    words = ['land', '--branch', branch, '--commit', sha, '--tests', 'off']
    code = sessions.main(words, {**repo.env, 'CLAUDE_CODE_SESSION_ID': AUTHOR}, NOW)
    out = capsys.readouterr().out
    assert code == 0, out
    return out


def clean(repo, capsys, *names):
    assert sessions.run_worktrees(repo.main, NOW, clean=True, names=names) == 0
    return capsys.readouterr().out


def session_at(repo, folder, pid=PID):
    (records(repo) / f'{pid}.json').write_text(json.dumps({'pid': pid, 'sessionId': SESSION, 'cwd': str(folder)}),
                                               encoding='utf-8')


def running(monkeypatch, *pids):
    monkeypatch.setattr(landed_trees, 'session_running', lambda record: record.pid in pids)


def branches(repo):
    return set(git_ok(repo.main, 'branch', '--format=%(refname:short)').split())


def test_a_squash_landed_job_tree_goes_after_landing_its_land_branch_and_its_branch_stays(ready, capsys):
    tree, _ = job_tree(ready, 'j7', 'one', 'two')
    squash = squash_branch(ready, 'j7', 'j7-land')
    out = land(ready, 'j7-land', squash, capsys)
    assert f'{tree.name} removed (branch j7 kept)' in out and not tree.exists(), out
    assert 'j7' in branches(ready)


def test_a_tree_holding_a_commit_that_did_not_land_stays(ready, capsys):
    tree, (first, _) = job_tree(ready, 'j7', 'one', 'two')
    out = land(ready, 'j7', first, capsys)
    assert tree.exists() and "kept: its files are not a landed commit's" in out, out


def test_a_commit_made_on_a_detached_head_there_keeps_it(ready, capsys):
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    git_ok(tree, 'checkout', '-q', '--detach')
    edit(tree, 'tools/lost.py', 'lost\n')
    commit(tree, 'detached work')
    git_ok(tree, 'checkout', '-q', 'j7')
    out = land(ready, 'j7', sha, capsys)
    assert tree.exists() and '1 commit only in its reflogs' in out, out


@pytest.mark.parametrize('path, why', [('notes.txt', '1 uncommitted change'),
                                       ('.superpowers/x.md', 'ignored files that are not build output: .superpowers/')])
def test_an_untracked_or_ignored_file_that_is_not_build_output_keeps_it(ready, capsys, path, why):
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    (tree / path).parent.mkdir(exist_ok=True)
    (tree / path).write_text('draft\n', encoding='utf-8')
    out = land(ready, 'j7', sha, capsys)
    assert (tree / path).exists() and why in out, out


def test_ignored_build_output_alone_goes_with_it(ready, capsys):
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    (tree / 'tools' / '__pycache__').mkdir()
    (tree / 'tools' / '__pycache__' / 'j7_0.pyc').write_bytes(b'\0')
    out = land(ready, 'j7', sha, capsys)
    assert f'{tree.name} removed (branch j7 kept)' in out and not tree.exists(), out


def test_a_pi_landing_and_another_idle_tree_are_left_alone(ready, capsys):
    other, _ = job_tree(ready, 'j9')
    out = land(ready, BRANCH, pi_commit(ready), capsys)
    assert ready.tree.exists() and other.exists()
    assert not any(line.startswith('worktree ') for line in out.splitlines()), out
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    out = land(ready, 'j7', sha, capsys)
    assert not tree.exists() and other.exists() and '/j9' not in out, out


def test_a_live_session_working_in_it_keeps_it_and_clean_removes_it_once_that_session_ended(ready, capsys, monkeypatch):
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    session_at(ready, tree / 'tools')
    running(monkeypatch, PID)
    out = land(ready, 'j7', sha, capsys)
    assert tree.exists() and f'kept: session pid {PID} works there' in out, out
    assert 'worktrees --clean j7 removes it once they clear' in out
    running(monkeypatch)
    out = clean(ready, capsys)
    assert f'{tree.name} removed (branch j7 kept)' in out and not tree.exists(), out
    assert 'j7' in branches(ready)


def test_unreadable_session_records_keep_it(ready, capsys):
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    (records(ready) / '1.json').write_text('{', encoding='utf-8')
    out = land(ready, 'j7', sha, capsys)
    assert tree.exists() and 'session records unreadable' in out, out


def test_a_tree_rebased_then_squash_landed_goes(ready, capsys):
    tree, _ = job_tree(ready, 'j7', 'one', 'two')
    main_commit(ready)
    git_ok(tree, 'rebase', '-q', 'main')  # the old copies now only in the reflogs: same patches as HEAD's
    squash = squash_branch(ready, 'j7', 'j7-land')
    out = land(ready, 'j7-land', squash, capsys)
    assert f'{tree.name} removed (branch j7 kept)' in out and not tree.exists(), out


def test_a_tree_whose_branch_was_deleted_stays(ready, capsys):
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    (records(ready) / '1.json').write_text('{', encoding='utf-8')  # kept at the landing
    assert tree.exists() and 'kept' in land(ready, 'j7', sha, capsys)
    (records(ready) / '1.json').unlink()
    git_ok(ready.main, 'update-ref', '-d', 'refs/heads/j7')
    out = clean(ready, capsys)
    assert tree.exists() and '/j7 kept: ' in out and 'git rev-parse HEAD failed' in out, out


def test_only_a_record_of_its_own_branch_name_or_its_slugs_proves_it(ready, capsys):
    tree, (sha,) = job_tree(ready, 'j54', 'one')
    git_ok(ready.main, 'merge', '-q', '--ff-only', 'j54')  # its work on main: only the landing record missing
    folder = common(ready) / 'sinter-land'
    folder.mkdir(exist_ok=True)
    (folder / 'wt-j548.json').write_text(json.dumps({'landed': [sha], 'pending': None}), encoding='utf-8')
    out = clean(ready, capsys)
    assert tree.exists() and 'kept: no landing on record for it' in out, out
    (folder / 'wt-j54-land.json').write_text(json.dumps({'landed': [sha], 'pending': None}), encoding='utf-8')
    out = clean(ready, capsys, 'j54')
    assert f'{tree.name} removed (branch j54 kept)' in out and not tree.exists(), out


def test_a_config_hiding_untracked_files_hides_nothing_from_the_check(ready, capsys):
    """Review B-1: status.showUntrackedFiles=no blinded git status and git worktree remove alike: files deleted."""
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    git_ok(tree, 'config', 'status.showUntrackedFiles', 'no')
    (tree / 'notes.txt').write_text('draft\n', encoding='utf-8')
    (tree / '.superpowers').mkdir()
    (tree / '.superpowers' / 'x.md').write_text('report\n', encoding='utf-8')
    out = land(ready, 'j7', sha, capsys)
    assert (tree / 'notes.txt').exists() and (tree / '.superpowers' / 'x.md').exists(), out
    assert '1 uncommitted change' in out and 'not build output: .superpowers/' in out, out


def test_a_reset_away_commit_differing_only_in_indentation_keeps_it(ready, capsys):
    """Review B-2: `patch-id --stable` strips whitespace, so a lost commit indented otherwise matched HEAD's."""
    tree = job_tree(ready, 'j7')[0]
    edit(tree, 'tools/w.py', 'if a:\n    x = 1\n')
    commit(tree, 'w')
    git_ok(tree, 'reset', '-q', '--hard', 'HEAD~1')
    edit(tree, 'tools/w.py', 'if a:\n        x = 1\n')
    commit(tree, 'w')
    squash = squash_branch(ready, 'j7', 'j7-land')
    out = land(ready, 'j7-land', squash, capsys)
    assert tree.exists() and '1 commit only in its reflogs' in out, out


def test_git_refusing_the_removal_says_nothing_was_deleted(ready, capsys, monkeypatch):
    """Review B-4: git's entry still listed = git stopped first: never advice to delete the folder."""
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    real = landed_trees._git

    def refusing(cwd, *args):
        if 'remove' in args:
            return landed_trees.subprocess.CompletedProcess(args, 128, '', 'fatal: refused')
        return real(cwd, *args)

    monkeypatch.setattr(landed_trees, '_git', refusing)
    out = land(ready, 'j7', sha, capsys)
    assert tree.exists() and 'git worktree remove did not finish (fatal: refused)' in out, out
    assert 'check the folder before anything else' in out and 'nothing deleted' not in out
    assert 'delete the folder' not in out


def test_an_agent_branch_landing_leaves_its_tree_to_the_agent_cleaner(ready, capsys):
    """Review B-5: clean_judged owns worktree-agent-<id> trees (it deletes their merged branch too)."""
    tree, (sha,) = job_tree(ready, 'worktree-agent-a1b2c3', 'one')
    out = land(ready, 'worktree-agent-a1b2c3', sha, capsys)
    assert tree.exists() and not any(line.startswith('worktree ') for line in out.splitlines()), out


def test_a_skip_worktree_file_with_local_edits_keeps_it(ready, capsys):
    """Review B-6: git status and git's own remove check both skip such a file."""
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    git_ok(tree, 'update-index', '--skip-worktree', 'tools/j7_0.py')
    (tree / 'tools' / 'j7_0.py').write_text('local edit\n', encoding='utf-8')
    out = land(ready, 'j7', sha, capsys)
    assert tree.exists() and 'files git skips checking (skip-worktree or assume-unchanged): tools/j7_0.py' in out, out


def test_a_live_daemon_working_in_it_keeps_it(ready, capsys, monkeypatch):
    """Review B-7: load_records skips daemons; the judge reads them too."""
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    (records(ready) / f'{PID}.json').write_text(json.dumps({'pid': PID, 'sessionId': SESSION, 'cwd': str(tree),
                                                            'kind': 'daemon'}), encoding='utf-8')
    running(monkeypatch, PID)
    out = land(ready, 'j7', sha, capsys)
    assert tree.exists() and f'kept: session pid {PID} works there' in out, out


def test_one_tree_failing_its_check_leaves_the_others_judged(ready, capsys, monkeypatch):
    """Review B-8: each tree's line as it is made; one failure is that tree's line only."""
    failing, (first,) = job_tree(ready, 'j7', 'one')
    other, (second,) = job_tree(ready, 'j8', 'two')
    folder = common(ready) / 'sinter-land'
    folder.mkdir(exist_ok=True)
    for name, sha in (('j7', first), ('j8', second)):
        (folder / f'wt-{name}.json').write_text(json.dumps({'landed': [sha], 'pending': None}), encoding='utf-8')
    real = landed_trees.landed_shas

    def shas(main, branch):
        if branch == 'j7':
            raise OSError('boom')
        return real(main, branch)

    monkeypatch.setattr(landed_trees, 'landed_shas', shas)
    out = clean(ready, capsys)
    assert failing.exists() and '/j7: the check failed (boom)' in out, out
    assert f'{other.name} removed (branch j8 kept)' in out and not other.exists(), out


def test_a_missing_job_name_refuses_before_a_named_pi_tree_is_touched(ready, monkeypatch):
    """Review B-9: every refusal before any removal."""
    import sessions_worktrees_pi
    called = []
    monkeypatch.setattr(sessions_worktrees_pi, 'run_named', lambda *args: called.append(args))
    with pytest.raises(Refusal, match='No worktree on branch j99'):
        sessions.run_worktrees(ready.main, NOW, clean=True, names=['pi-' + BRANCH.split('/')[1], 'j99'])
    assert not called


def test_a_hidden_record_read_error_keeps_every_tree_with_one_reason(ready, capsys, monkeypatch):
    """Review M-3: any error reading the records keeps the trees and says so; no traceback from --clean."""
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    folder = common(ready) / 'sinter-land'
    folder.mkdir(exist_ok=True)
    (folder / 'wt-j7.json').write_text(json.dumps({'landed': [sha], 'pending': None}), encoding='utf-8')

    def broken(root, stamp):
        raise ValueError('malformed record')

    monkeypatch.setattr(landed_trees, '_hidden_records', broken)
    out = clean(ready, capsys)
    assert tree.exists() and 'kept: session records unreadable' in out, out
