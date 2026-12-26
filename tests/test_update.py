"""`sinter.py update` plan (sinterlib/update.py): guards, classes, plan lines. Temp repos only (update_repos): a bare
origin, a seed that pushes to it, the clone under test; config dir confined; no network, no install."""
import os
import shutil
import sys

import pytest

from helpers import installer, trap
from sinterlib import config, update
from sinterlib.config import Refusal
from update_repos import Repos, environment, git, isolated_git, write_record  # noqa: F401  (isolated_git: autouse)

sinter = installer()
INCOMING_GOOD = 'refs/sinter/update/incoming/good'
THEN = 'Then: sinter.py install --apply'
ROLLBACK = '(it backs up what it replaces; sinter.py rollback --apply undoes it). After it: reload VS Code windows.'
RUN = 'Run: python sinter.py update --apply'


@pytest.fixture
def repos(tmp_path):
    return Repos(tmp_path)


def installed(repos, *flags, name='clone', url=None):
    clone = repos.clone(name, *flags, url=url)
    write_record(clone)
    return clone


def refused(clone) -> str:
    with pytest.raises(Refusal) as caught:
        update.survey(clone, environment())
    return str(caught.value)


# Step 1 and the clone check


def test_not_a_clone_refuses(tmp_path):
    folder = tmp_path / 'zip'
    folder.mkdir()
    write_record(folder)
    assert refused(folder) == (f'Refused: {config.posix(folder)} is not a git clone of Sinter with a commit; update it '
                               'the way you got it.')


def test_unborn_head_refuses(tmp_path):
    folder = tmp_path / 'empty'
    git(tmp_path, 'init', '-q', str(folder))
    write_record(folder)
    assert 'is not a git clone of Sinter with a commit' in refused(folder)


def test_no_record_refuses_not_installed(repos):
    clone = repos.clone()
    assert refused(clone) == update.NOT_INSTALLED


def test_record_of_another_folder_refuses_naming_it(repos):
    clone = repos.clone()
    other = repos.clone('other')
    write_record(other)
    message = refused(clone)
    assert config.posix(other) in message and 'update that one, or install from this one first' in message


@pytest.mark.skipif(sys.platform != 'win32', reason='case-blind paths: Windows only')
def test_record_differing_only_in_case_passes(repos):
    clone = repos.clone()
    write_record(str(clone).upper())
    situation, harnesses = update.survey(clone, environment())
    assert situation.kind == 'current' and harnesses == [config.CLAUDE]


# Step 2 guards


def test_a_clone_that_is_not_clean_refuses_naming_why(repos):
    clone = installed(repos)

    def write(name):
        (clone / name).write_text('mine\n', encoding='utf-8')

    def hidden():
        git(clone, 'config', 'status.showUntrackedFiles', 'no')
        write('notes.txt')
    for spoil, words, mend in (
            (lambda: git(clone, 'switch', '-q', '--detach'), 'detached', lambda: git(clone, 'switch', '-q', 'main')),
            (lambda: git(clone, 'switch', '-q', '-c', 'topic'), 'topic', lambda: git(clone, 'switch', '-q', 'main')),
            (lambda: write('first.txt'), '1 changed file(s)', lambda: git(clone, 'checkout', '-q', '--', 'first.txt')),
            (lambda: write('mine.txt'), '1 untracked file(s)', lambda: (clone / 'mine.txt').unlink()),
            (lambda: plant(clone, 'MERGE_HEAD'), 'a merge is under way',
             lambda: (clone / '.git' / 'MERGE_HEAD').unlink()),
            (lambda: plant(clone, 'rebase-apply', folder=True), 'a rebase is under way',
             lambda: (clone / '.git' / 'rebase-apply').rmdir()),
            (hidden, '1 untracked file(s)', lambda: (clone / 'notes.txt').unlink())):  # hidden by the user's config
        spoil()
        assert words in refused(clone), words
        mend()
    assert update.survey(clone, environment())[0].kind == 'current'  # each was mended: none answered for another


def plant(clone, name, folder=False):
    path = clone / git(clone, 'rev-parse', '--git-path', name)
    if folder:
        path.mkdir()
    else:
        path.write_text(git(clone, 'rev-parse', 'HEAD') + '\n', encoding='utf-8')


def test_cherry_pick_in_linked_worktree_refuses(repos):
    repos.set_good(repos.first)
    clone = repos.clone()
    linked = repos.root / 'linked'
    git(clone, 'worktree', 'add', '-q', str(linked), 'good')
    write_record(linked)
    plant(linked, 'CHERRY_PICK_HEAD')
    assert 'a cherry-pick is under way' in refused(linked)


@pytest.mark.parametrize('here, elsewhere', [('good', 'main'), ('main', 'good')])
def test_the_other_branch_in_another_worktree_refuses(repos, here, elsewhere):
    repos.set_good(repos.first)
    clone = installed(repos)
    git(clone, 'switch', '-q', here)
    git(clone, 'worktree', 'add', '-q', str(repos.root / 'side'), elsewhere)
    message = refused(clone)
    assert f'branch {elsewhere} is checked out in another worktree' in message and 'side' in message


# Steps 3-5: seen set, fetch, target


def test_fetch_failure_refuses_with_gits_first_line(repos):
    clone = installed(repos)
    os.rename(repos.origin, repos.root / 'gone.git')
    message = refused(clone)
    assert message.startswith('Refused: git could not reach origin: ') and 'origin.git' in message


def test_origin_without_good_deletes_incoming_good(repos):
    clone = installed(repos)
    git(clone, 'update-ref', INCOMING_GOOD, 'HEAD')
    update.classify(clone, environment())
    assert git(clone, 'rev-parse', '--verify', '-q', INCOMING_GOOD, check=False) != 0


def test_live_good_is_target_with_reason(repos):
    clone = installed(repos)
    good = repos.commit('second')
    repos.commit('third')
    repos.set_good(good)
    situation, _ = update.survey(clone, environment())
    assert (situation.target_branch, situation.target, situation.kind) == ('good', good, 'forward')
    assert situation.good_live and 'proven' in situation.target_reason


# Step 6 classes


def test_current(repos, capsys):
    clone = installed(repos)
    assert update.main_plan(clone, environment()) == 0
    assert capsys.readouterr().out.splitlines() == [f'Sinter is up to date ({repos.first[:7]}).',
                                                    'Nothing to move; --apply would only install again:', THEN,
                                                    ROLLBACK]


def test_forward_lists_subjects_and_count_and_the_steps(repos, capsys):
    clone = installed(repos)
    for subject in ('second', 'third', 'fourth'):
        repos.commit(subject)
    situation, _ = update.survey(clone, environment())
    assert situation.kind == 'forward' and situation.incoming_count == 3
    assert situation.incoming == ['fourth', 'third', 'second']
    assert sinter.main(['update'], env=environment(), sinter_dir=clone) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == f'Folder: {config.posix(clone)}'
    assert lines[-3:] == [THEN, ROLLBACK, RUN]
    assert '  - second' in lines
    write_record(clone, config.ANTIGRAVITY)
    situation, harnesses = update.survey(clone, environment())
    assert harnesses == [config.CLAUDE, config.ANTIGRAVITY]
    assert f'{THEN} --harness antigravity' in update.plan_lines(situation, harnesses)


def test_replaced_plan_names_new_history_and_backup(repos):
    clone = installed(repos)
    repos.replace_history('fresh one', 'fresh two')
    situation, harnesses = update.survey(clone, environment())
    assert situation.kind == 'replaced' and situation.incoming_count is None
    assert situation.incoming == ['fresh two', 'fresh one'] and not situation.own
    text = '\n'.join(update.plan_lines(situation, harnesses))
    assert 'a new history' in text and 'sinter-before-update-' in text
    assert f'git switch -C main {situation.target[:7]}' in text


def test_shallow_clone_replaced_with_no_own_commits(repos):
    repos.commit('second')
    clone = installed(repos, '--depth', '1', url=repos.origin.as_uri())
    repos.replace_history('fresh')
    situation, _ = update.survey(clone, environment())
    assert situation.kind == 'replaced' and not situation.own


def test_diverged_exact_refusal(repos):
    clone = installed(repos)
    repos.commit('theirs')
    repos.commit('mine', repo=clone)
    assert refused(clone) == 'Refused: this clone has 1 commit(s) of its own not on origin: mine. Nothing changed.'


def test_own_commit_in_replaced_refuses(repos):
    clone = installed(repos)
    repos.commit('mine', repo=clone)
    repos.replace_history('fresh')
    assert refused(clone) == 'Refused: this clone has 1 commit(s) of its own not on origin: mine. Nothing changed.'


def test_own_commit_on_local_main_while_on_good_refuses(repos):
    repos.set_good(repos.first)
    clone = installed(repos)
    repos.commit('mine', repo=clone)
    git(clone, 'switch', '-q', 'good')
    message = refused(clone)
    assert message.startswith('Refused: branch main has 1 commit(s) of its own not on origin: mine.')
    assert f'git branch my-work main; then point main at origin: git branch -f main {repos.first[:12]}' in message
    git(clone, 'branch', 'my-work', 'main')  # the advice, followed, unblocks the next run and keeps the commit
    git(clone, 'branch', '-f', 'main', repos.first[:12])
    situation, _ = update.survey(clone, environment())
    assert situation.kind == 'current' and git(clone, 'log', '-1', '--format=%s', 'my-work') == 'mine'


def test_merge_pull_reflog_does_not_hide_own_commits(repos):
    clone = installed(repos)
    repos.commit('theirs')
    repos.commit('mine', repo=clone)
    git(clone, 'pull', '-q', '--no-rebase', '--no-edit', 'origin', 'main')
    repos.commit('later')
    assert 'commit(s) of its own not on origin: ' in refused(clone)


def test_main_past_live_good_on_origin_is_ahead(repos, capsys):
    repos.set_good(repos.first)
    repos.commit('second')
    clone = installed(repos)
    assert update.main_plan(clone, environment()) == 0
    assert capsys.readouterr().out == 'This clone is ahead of the proven line; nothing to update.\n'


def test_hand_fetch_prune_after_replace_still_replaced(repos):
    clone = installed(repos)
    repos.replace_history('fresh')
    git(clone, 'fetch', '-q', '--prune', 'origin')
    situation, _ = update.survey(clone, environment())
    assert situation.kind == 'replaced'


def test_single_branch_clone_of_good_after_prune_replaced(repos):
    repos.set_good(repos.first)
    clone = installed(repos, '--single-branch', '-b', 'good')
    repos.drop_good()
    repos.replace_history('fresh')
    git(clone, 'remote', 'prune', 'origin')  # fetch --prune fails here: the exact good refspec finds no good
    assert git(clone, 'rev-parse', '--verify', '-q', 'refs/remotes/origin/good', check=False) != 0
    situation, _ = update.survey(clone, environment())
    assert (situation.kind, situation.branch, situation.target_branch) == ('replaced', 'good', 'main')
    assert situation.single_branch and not situation.good_live


# Step 8 and the plan


def test_ignored_files_the_target_would_overwrite_refuse_naming_each(repos):
    """A file it tracks, a file where it has a folder, a folder where it has a file, a file in a folder it fills."""
    repos.ship('ignore', {'.gitignore': 'local.cfg\ncache\nout/\nreports/\nMixed.cfg\n'})
    clone = installed(repos)
    for name in ('local.cfg', 'cache', 'out/log.txt', 'reports/report.txt', 'reports/other.txt', 'Mixed.cfg'):
        (clone / name).parent.mkdir(exist_ok=True)
        (clone / name).write_text('mine\n', encoding='utf-8')
    repos.ship('ship them', {'local.cfg': 'x\n', 'cache/x.txt': 'x\n', 'out': 'x\n', 'reports/report.txt': 'x\n',
                             'mixed.cfg': 'x\n'})
    hits = ['cache', 'local.cfg', 'out/log.txt', 'reports/report.txt']
    if git(clone, 'config', '--bool', '--default', 'false', 'core.ignorecase') == 'true':  # one file on this disk
        hits.append('Mixed.cfg')
    message = refused(clone)
    named = message.partition('move or delete ')[2].partition('; the update would overwrite')[0]
    assert sorted(named.split(', ')) == sorted(hits), message


@pytest.mark.parametrize('answer', [None, update.process.Ran(128, '', 'fatal: bad config line 3')])
def test_an_unanswered_question_on_name_case_refuses(repos, monkeypatch, answer):
    """Fault caught: taken for "not set", the target's Notes.txt replaced a person's ignored notes.txt unseen."""
    repos.ship('ignore', {'.gitignore': 'notes.txt\n'})
    clone = installed(repos)
    (clone / 'notes.txt').write_text('mine\n', encoding='utf-8')
    repos.ship('ship it', {'Notes.txt': 'theirs\n'})
    original = update.process.run_bounded
    monkeypatch.setattr(update.process, 'run_bounded', lambda args, **named: answer if 'core.ignorecase' in args else
                        original(args, **named))
    message = refused(clone)
    assert message.startswith('Refused: git config gave no answer here: ') and message.endswith('Nothing changed.')


def refs(clone):
    return git(clone, 'for-each-ref', '--format=%(refname) %(objectname)', 'refs/remotes', 'refs/heads')


def test_plan_leaves_remotes_and_branches_unchanged(repos):
    clone = installed(repos)
    repos.commit('second')
    repos.set_good(repos.first)
    before = refs(clone)
    assert update.main_plan(clone, environment()) == 0
    assert refs(clone) == before


def test_refusal_exits_one_through_sinter_py(repos, capsys):
    clone = repos.clone()
    assert sinter.main(['update'], env=environment(), sinter_dir=clone) == 1
    assert capsys.readouterr().out.startswith('Refused: Sinter is not installed here yet')


# Review A fixes: ignored files by path shape, pull reflog remote, hidden edits, plan lines matching apply


def test_fast_forward_pull_from_another_remote_is_own(repos):
    repos.set_good(repos.first)
    clone = installed(repos)
    git(clone, 'switch', '-q', 'good')
    colleague = repos.clone('colleague')
    repos.commit('colleague work', repo=colleague)
    git(clone, 'remote', 'add', 'colleague', str(colleague))
    git(clone, 'pull', '-q', '--ff-only', 'colleague', 'main')
    git(clone, 'switch', '-q', 'main')
    repos.drop_good()
    repos.commit('second')
    assert refused(clone).startswith('Refused: branch good has 1 commit(s) of its own not on origin: colleague work.')


def test_fast_forward_pull_from_the_configured_origin_still_counts(repos):
    clone = installed(repos)
    repos.commit('second')
    git(clone, 'pull', '-q', '--ff-only')  # names no remote: branch.main.remote is origin
    git(clone, 'update-ref', '-d', 'refs/remotes/origin/main')  # its reflog goes too: only main's pull entry is left
    repos.replace_history('fresh')
    situation, _ = update.survey(clone, environment())
    assert situation.kind == 'replaced' and not situation.own


def test_assume_unchanged_edit_refuses_and_keeps_it(repos):
    repos.ship('settings', {'settings.json': 'shipped v1\n'})
    clone = installed(repos)
    git(clone, 'update-index', '--assume-unchanged', 'settings.json')
    (clone / 'settings.json').write_text('MY EDIT\n', encoding='utf-8')
    repos.ship('settings v2', {'settings.json': 'shipped v2\n'})
    message = refused(clone)
    assert 'settings.json' in message and 'git update-index --no-assume-unchanged settings.json' in message
    assert (clone / 'settings.json').read_text(encoding='utf-8') == 'MY EDIT\n'


def test_skip_worktree_edit_refuses(repos):
    repos.ship('settings', {'settings.json': 'shipped v1\n'})
    clone = installed(repos)
    git(clone, 'update-index', '--skip-worktree', 'settings.json')
    (clone / 'settings.json').write_text('MY EDIT\n', encoding='utf-8')
    assert 'git update-index --no-skip-worktree settings.json' in refused(clone)


def plan_text(clone) -> str:
    situation, harnesses = update.survey(clone, environment())
    return '\n'.join(update.plan_lines(situation, harnesses))


def test_plan_names_adding_good_for_a_clone_fetching_main_only(repos):
    clone = installed(repos, '--single-branch', '-b', 'main')
    good = repos.commit('second')
    repos.set_good(good)
    text = plan_text(clone)
    assert 'git remote set-branches --add origin good' in text
    assert 'git remote set-branches origin main' not in text


def test_plan_forgets_old_good_only_when_the_fetch_leaves_it(repos):
    repos.set_good(repos.first)
    clone = installed(repos)
    repos.drop_good()
    repos.replace_history('fresh')
    assert ("forget origin's old good when the fetch leaves it: git update-ref -d refs/remotes/origin/good"
            in plan_text(clone))


# Final review fixes


def test_main_and_live_good_at_one_commit_on_main_is_current(repos, capsys):
    repos.set_good(repos.first)  # a promote: main and good on origin at one commit
    clone = installed(repos)
    situation, _ = update.survey(clone, environment())
    assert (situation.branch, situation.target_branch, situation.kind) == ('main', 'good', 'current')
    assert update.main_plan(clone, environment()) == 0
    assert capsys.readouterr().out.splitlines()[:2] == [f'Sinter is up to date ({repos.first[:7]}).',
                                                        'Nothing to move; --apply would only install again:']


def test_on_good_at_main_after_good_was_pruned_still_switches_to_main(repos):
    repos.set_good(repos.first)
    clone = installed(repos, '-b', 'good')
    repos.drop_good()
    situation, _ = update.survey(clone, environment())
    assert (situation.target_branch, situation.kind, situation.incoming_count) == ('main', 'forward', 0)
    assert 'Update: switch from good to main; same commit, nothing lost.' in update.plan_lines(situation, [])


def test_an_unreadable_ref_and_a_second_remote_leave_the_seen_set_right(repos):
    """Fault: one ref git cannot read empties every reflog's answer, or a pull counts by a remote git does not take."""
    clone = installed(repos)
    pulled = repos.commit('second')
    git(clone, 'pull', '-q')
    (clone / '.git/refs/remotes/origin/main').write_text(repos.first + '\n', encoding='utf-8')
    (clone / '.git/logs/refs/remotes/origin/main').unlink(missing_ok=True)  # only main's own pull names it now
    (clone / '.git/refs/remotes/origin/good').write_text('ab' * 20 + '\n', encoding='utf-8')
    git(clone, 'config', '--unset-all', 'branch.main.remote')
    for remote, counts in (('fork', False), ('origin', True)):  # the last value set is git's
        git(clone, 'config', '--add', 'branch.main.remote', remote)
        settings = update._settings(clone, environment(), update.SETTINGS)
        assert (pulled in update.seen_upstream(clone, environment(), settings)) is counts


def ignored_lists(monkeypatch):
    """Every ls-files -o -i call: (args, kind)."""
    calls, original = [], update.git

    def recording(where, *args, **named):
        if args[:1] == ('ls-files',) and '-i' in args:
            calls.append((args, named.get('kind', 'read')))
        return original(where, *args, **named)

    monkeypatch.setattr(update, 'git', recording)
    return calls


def test_ignored_folders_listed_collapsed_with_the_fetch_timeout(repos, monkeypatch):
    repos.ship('ignore temp', {'.gitignore': 'temp/\n'})
    clone = installed(repos)
    (clone / 'temp').mkdir()
    for number in range(3):
        (clone / 'temp' / f'{number}.log').write_text('log\n', encoding='utf-8')
    repos.ship('elsewhere', {'src/new.txt': 'new\n'})
    calls = ignored_lists(monkeypatch)
    situation, _ = update.survey(clone, environment())
    assert situation.ignored_hits == []
    assert calls == [(('ls-files', '-z', '-o', '-i', '--exclude-standard', '--directory'), 'list')]


def test_ignored_listing_past_its_time_refuses_naming_it(repos, monkeypatch):
    clone = installed(repos)
    repos.commit('second')
    original = update.process.run_bounded
    monkeypatch.setattr(update.process, 'run_bounded',
                        lambda args, **named: None if 'ls-files' in args and '-i' in args else original(args, **named))
    message = refused(clone)
    assert message.startswith('Refused: git did not finish listing the ignored files here within ')
    assert 'a very large ignored folder' in message and message.endswith('Nothing changed.')


def test_a_fetch_asks_nothing_and_keeps_the_users_ssh_command(repos, monkeypatch):
    clone = installed(repos)
    repos.commit('second')
    calls, original = [], update.process.run_bounded

    def recording(args, **named):
        if 'fetch' in args or 'ls-remote' in args:
            calls.append((args, named.get('env') or {}))
        return original(args, **named)

    monkeypatch.setattr(update.process, 'run_bounded', recording)
    update.survey(clone, {**environment(), 'GIT_ASKPASS': 'some-dialog', 'SSH_ASKPASS': 'ksshaskpass'})
    assert sorted('fetch' if 'fetch' in args else 'ls-remote' for args, _ in calls) == ['fetch', 'ls-remote']
    assert all('--no-write-fetch-head' in args for args, _ in calls if 'fetch' in args)
    for _, env in calls:
        assert [env[name] for name in ('GIT_TERMINAL_PROMPT', 'GIT_ASKPASS', 'SSH_ASKPASS', 'GIT_SSH_COMMAND')] == [
            '0', '', '', 'ssh -o BatchMode=yes']
    calls.clear()
    update.survey(clone, {**environment(), 'GIT_SSH_COMMAND': 'ssh -i mykey'})
    assert calls and all(env['GIT_SSH_COMMAND'] == 'ssh -i mykey' for _, env in calls)


def test_sparse_checkout_refuses_with_one_line(repos):
    clone = installed(repos)
    repos.commit('second')
    git(clone, 'sparse-checkout', 'set', '--no-cone', '/first.txt')
    assert refused(clone) == ('Refused: update does not handle sparse checkouts; update it with git pull.'
                              ' Nothing changed.')


def test_the_list_of_ignored_files_starts_nothing_the_config_names(repos, tmp_path):
    """Fault: the daily check, which nobody asked for, runs a program of the clone's config."""
    clone = installed(repos)
    trap(clone, tmp_path / 'started')
    ran = update.git(clone, 'ls-files', '-z', '-o', '-i', '--exclude-standard', env=environment(), kind='list')
    assert ran.code == 0 and not (tmp_path / 'started').exists()
