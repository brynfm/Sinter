"""Landed worktrees removed (j548 Part B): `land --branch` removes the landed job's own tree right after the landing,
`worktrees --clean` the ones kept then; the branch always stays, anything git could lose keeps the tree. Real git
repositories under tmp_path (test_land_branch's repo), session records under its config folder."""
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

import chat_hook
import sessions
import sessions_rename  # its testing_module by name here would be collected as a test
import sessions_worktrees
import sessions_worktrees_holds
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
        place = getattr(cwd, 'folder', cwd)
        assert Path(place).resolve().is_relative_to(root), place  # strict: no "unsure counts as inside" (review B-3)
        return real(cwd, *args)

    for module in (landed_trees, sessions_worktrees):
        monkeypatch.setattr(module, '_git', guarded)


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


def chat_files(repo, tree, days, *others):
    """What a Codex chat leaves in the tree it worked in, last written `days` ago: an unread note, a used one, records."""
    note = chat_hook.handoff_path(tree, chat_hook.thread_hash('a chat'))
    tests = tree / '.claude' / 'session-roles' / 'tests'
    run = {'kind': 'run', 'time': f'{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}', 'target': 'boats', 'passed': True}
    git_ok(repo.main, 'config', 'core.longpaths', 'true')  # these names under a runner's temp folder
    with (common(repo) / 'info' / 'exclude').open('ab') as exclude:
        exclude.write(b'/.claude/session-roles/\n')
    old = (time.time() - days * 86400,) * 2
    for path, text in ((note, 'next: sails'), (note.with_name('handoff.used-20260104-000000.md'), 'next: hull'),
                       (tests / 'runs.jsonl', json.dumps(run) + '\n'), (tests / 'records.lock', ''),
                       *((tree / other, 'mine') for other in others)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        os.utime(path, old)
    for folder in (note.parent, note.parent.parent, tests, tests.parent, tests.parent.parent):
        os.utime(folder, old)
    return note


OLD = sessions_worktrees_holds.CHAT_IDLE_DAYS + 1


def test_a_codex_chats_notes_and_records_go_with_it_once_old_the_records_kept_in_the_project(ready, capsys):
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    chat_files(ready, tree, OLD)
    out = land(ready, 'j7', sha, capsys)
    assert f'{tree.name} removed (branch j7 kept)' in out and not tree.exists(), out
    kept, = Path(ready.env['CLAUDE_CONFIG_DIR']).glob('sinter/tests/*/runs.jsonl')
    assert '"boats"' in kept.read_text(encoding='utf-8')


def test_a_file_of_no_codex_chat_beside_its_notes_keeps_it(ready, capsys):
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    chat_files(ready, tree, OLD, '.claude/session-roles/handoffs/plan.md')
    out = land(ready, 'j7', sha, capsys)
    assert (tree / '.claude').is_dir() and 'ignored files that are not build output: .claude/' in out, out


@pytest.mark.parametrize('when', ['one note written today', 'its old note given back today', 'a note during the copy'])
def test_a_codex_chat_there_lately_keeps_it(ready, capsys, monkeypatch, when):
    """Fault: a chat still at work loses its folder; no session record shows it."""
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    note = chat_files(ready, tree, OLD)
    copied = landed_trees.keep_chat_records
    if when == 'one note written today':
        os.utime(note)
    elif when == 'its old note given back today':
        assert 'next: sails' in ''.join(chat_hook.feed_handoff(tree, note)) and not note.exists()
    else:
        monkeypatch.setattr(landed_trees, 'keep_chat_records', lambda *args: copied(*args) or os.utime(note) or '')
    out = land(ready, 'j7', sha, capsys)
    assert note.parent.is_dir() and "a Codex chat's handoff note or test records, written in the last" in out, out


def test_a_codex_chats_records_that_cannot_be_copied_keep_it(ready, capsys):
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    chat_files(ready, tree, OLD)
    testing = sessions_rename.testing_module(ready.env)
    (testing.record_dir(ready.main, ready.env) / 'runs.jsonl').mkdir(parents=True)  # nothing can be written there
    out = land(ready, 'j7', sha, capsys)
    assert tree.exists() and "test records could not be copied into the project's" in out, out
    fold = sessions_worktrees_holds.folding_module(testing)
    assert fold.TREE_PARTS == sessions_worktrees_holds.CHAT_RECORDS
    assert {fold.RUNS_FILE, fold.WRITE_LOCK} == {'runs.jsonl', 'records.lock'}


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


def test_a_tree_whose_commits_are_on_main_as_copies_another_branch_landed_goes(ready, capsys):
    """Its first commit was another job's, landed in a rebased copy; its last landed from a rebased branch too."""
    tree, (first, second, third) = job_tree(ready, 'j7', 'one', 'two', 'three')
    folder = common(ready) / 'sinter-land'
    folder.mkdir(exist_ok=True)
    (folder / 'wt-j7.json').write_text(json.dumps({'landed': [first], 'pending': None}), encoding='utf-8')
    main_commit(ready)
    git_ok(ready.main, 'cherry-pick', first, second)
    git_ok(tree, 'reset', '-q', '--hard', second)  # the third only in the reflogs
    out = clean(ready, capsys, 'j7')
    assert tree.exists() and '1 commit only in its reflogs' in out, out
    git_ok(tree, 'reset', '-q', '--hard', third)
    out = clean(ready, capsys, 'j7')
    assert tree.exists() and "its files are not a landed commit's" in out, out
    git_ok(ready.main, 'cherry-pick', third)
    out = clean(ready, capsys, 'j7')
    assert f'{tree.name} removed (branch j7 kept)' in out and not tree.exists(), out


def test_a_tree_with_no_work_yet_goes_only_by_its_name(ready, capsys):
    """Part one of the job lands from `j7-docs`; `j7`, made for part two, holds nothing but main's commits."""
    tree, _ = job_tree(ready, 'j7')
    docs, (sha,) = job_tree(ready, 'j7-docs', 'one')
    main_commit(ready)
    out = land(ready, 'j7-docs', sha, capsys)
    assert tree.exists() and not docs.exists() and 'goes only by name' in out, out
    out = clean(ready, capsys)
    assert tree.exists() and 'goes only by name' in out, out
    git_ok(tree, 'reset', '-q', '--hard', sha)  # its files are the landed commit's now, the work still not begun
    out = clean(ready, capsys)
    assert tree.exists() and 'goes only by name' in out, out
    out = clean(ready, capsys, 'j7')
    assert f'{tree.name} removed (branch j7 kept)' in out and not tree.exists(), out


@pytest.mark.parametrize('config, lost, twin', [
    (('diff.context', '0'), 'a\nb\nX\nc\nd\ne\nf\ng\nh\n', 'a\nb\nc\nd\ne\nf\nX\ng\nh\n'),
    (('core.attributesFile', '{attributes}'), 'a\nX\0one\n', 'a\nX\0two\n')])
def test_a_commit_that_only_looks_like_one_on_main_keeps_the_tree(ready, capsys, tmp_path, config, lost, twin):
    """The repository's config hides the difference between a commit reset away and one on main."""
    (tmp_path / 'attributes').write_text('*.txt diff\n', encoding='utf-8')
    edit(ready.main, 'twin.txt', 'a\nb\nc\nd\ne\nf\ng\nh\n')
    commit(ready.main, 'before')
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    edit(tree, 'twin.txt', lost)
    commit(tree, 'lost')
    git_ok(tree, 'reset', '-q', '--hard', sha)
    edit(ready.main, 'twin.txt', twin)
    commit(ready.main, 'twin')
    git_ok(ready.main, 'config', config[0], config[1].format(attributes=(tmp_path / 'attributes').as_posix()))
    land(ready, 'j7', sha, capsys)
    out = clean(ready, capsys, 'j7')
    assert tree.exists() and ('only in its reflogs' in out or 'could not be compared' in out), out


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

    monkeypatch.setattr(sessions_worktrees, '_git', refusing)
    out = land(ready, 'j7', sha, capsys)
    assert tree.exists() and 'git worktree remove did not finish (fatal: refused)' in out, out
    assert 'check the folder before anything else' in out and 'nothing deleted' not in out
    assert 'delete the folder' not in out


def test_a_file_written_after_the_last_check_keeps_the_tree(ready, capsys, monkeypatch):
    """Fault: the removal is forced, so git looks at nothing: without a status right before it the file is gone."""
    tree, (sha,) = job_tree(ready, 'j7', 'one')
    real, asked = landed_trees._proof, []

    def then_written(*args):
        asked.append(args)
        if len(asked) == 2:  # judged, then judged again: the proof is the last question before the removal
            (tree / 'late.txt').write_text('late\n', encoding='utf-8')
        return real(*args)

    monkeypatch.setattr(landed_trees, '_proof', then_written)
    out = land(ready, 'j7', sha, capsys)
    assert (tree / 'late.txt').is_file() and len(asked) == 2 and 'it contains modified or untracked files' in out, out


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
