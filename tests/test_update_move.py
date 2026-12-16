"""`sinter.py update --apply` (sinterlib/update_move.py): the move and the install. Temp repos only (update_repos): a
bare origin, a seed that pushes to it, the clone under test; config dir confined; no network; the install runner is
injected (no real install ever runs)."""
import os
import subprocess
from datetime import datetime

import pytest

from helpers import installer
from sinterlib import config, process, update, update_check, update_move
from update_repos import Repos, environment, git, isolated_git, write_record  # noqa: F401  (isolated_git: autouse)

sinter = installer()
BACKUP = 'sinter-before-update-20261216-120000'


@pytest.fixture
def repos(tmp_path):
    return Repos(tmp_path)


class Installs:
    """The injected install runner: records each harness, returns `code`."""

    def __init__(self, code=0):
        self.code, self.harnesses, self.envs = code, [], []

    def __call__(self, clone, harness, env=None):
        self.harnesses.append(harness)
        self.envs.append(env)
        return self.code


def installed(repos, *flags, name='clone'):
    clone = repos.clone(name, *flags)
    write_record(clone)
    return clone


def apply(clone, installs):
    return update_move.apply(clone, environment(), run_install=installs, now=lambda: datetime(2026, 12, 16, 12, 0, 0))


def head(clone, ref='HEAD'):
    return git(clone, 'rev-parse', ref)


def branch(clone):
    return git(clone, 'symbolic-ref', '--short', 'HEAD')


def upstream(clone, name):
    return git(clone, 'rev-parse', '--abbrev-ref', '--symbolic-full-name', f'{name}@{{u}}')


def exists(clone, ref):
    return git(clone, 'rev-parse', '--verify', '-q', ref, check=False) == 0


def refs(clone):
    return git(clone, 'for-each-ref', '--format=%(refname) %(objectname)', 'refs/heads')


def test_forward_on_main_fast_forwards_and_installs_once(repos):
    clone = installed(repos)
    tip = repos.commit('second')
    installs = Installs()
    assert apply(clone, installs) == 0
    assert (branch(clone), head(clone)) == ('main', tip)
    assert upstream(clone, 'main') == 'origin/main' and head(clone, 'origin/main') == tip
    assert installs.harnesses == [config.CLAUDE]


def test_two_records_install_twice(repos):
    clone = installed(repos)
    write_record(clone, config.ANTIGRAVITY)
    repos.commit('second')
    installs = Installs()
    assert apply(clone, installs) == 0
    assert installs.harnesses == [config.CLAUDE, config.ANTIGRAVITY]


def test_plan_then_apply_after_replace_keeps_old_line(repos, capsys):
    clone = installed(repos)
    old = repos.commit('second')
    git(clone, 'pull', '-q', '--ff-only')
    tip = repos.replace_history('fresh one', 'fresh two')
    assert update.main_plan(clone, environment()) == 0
    installs = Installs()
    assert apply(clone, installs) == 0
    assert head(clone, BACKUP) == old and head(clone, 'main') == tip == head(clone, 'origin/main')
    assert git(clone, 'merge-base', '--is-ancestor', repos.first, BACKUP, check=False) == 0
    out = capsys.readouterr().out
    assert f'History on origin was replaced; your old line is kept as branch {BACKUP}.' in out
    assert installs.harnesses == [config.CLAUDE]


def test_backup_name_taken_gets_two(repos):
    clone = installed(repos)
    git(clone, 'branch', BACKUP)
    repos.replace_history('fresh')
    assert apply(clone, Installs()) == 0
    assert head(clone, f'{BACKUP}-2') == repos.first


def test_good_clone_moves_to_main_and_drops_good(repos):
    repos.set_good(repos.first)
    clone = installed(repos, '-b', 'good')
    repos.drop_good()
    tip = repos.commit('second')
    assert apply(clone, Installs()) == 0
    assert (branch(clone), head(clone)) == ('main', tip)
    assert not exists(clone, 'refs/heads/good') and not exists(clone, 'refs/remotes/origin/good')
    assert git(clone, 'config', '--get-regexp', r'^branch\.good\.', check=False) == 1


def test_main_to_live_good_switches_good_and_leaves_main(repos):
    clone = installed(repos)
    good = repos.commit('second')
    repos.commit('third')
    repos.set_good(good)
    assert apply(clone, Installs()) == 0
    assert (branch(clone), head(clone)) == ('good', good)
    assert head(clone, 'refs/heads/main') == repos.first and upstream(clone, 'good') == 'origin/good'


def test_single_branch_clone_of_good_origin_drops_good(repos):
    repos.set_good(repos.first)
    clone = installed(repos, '--single-branch', '-b', 'good')
    repos.drop_good()
    tip = repos.commit('second')
    installs = Installs()
    assert apply(clone, installs) == 0
    assert git(clone, 'config', '--get-all', 'remote.origin.fetch') == '+refs/heads/main:refs/remotes/origin/main'
    assert not exists(clone, 'refs/remotes/origin/good')
    assert (branch(clone), head(clone)) == ('main', tip) and installs.harnesses == [config.CLAUDE]


def test_single_branch_clone_with_live_good_fetches_both(repos):
    repos.set_good(repos.first)
    clone = installed(repos, '--single-branch', '-b', 'good')
    good = repos.commit('second')
    repos.commit('third')
    repos.set_good(good)
    assert apply(clone, Installs()) == 0
    assert git(clone, 'config', '--get-all', 'remote.origin.fetch').splitlines() == [
        '+refs/heads/main:refs/remotes/origin/main', '+refs/heads/good:refs/remotes/origin/good']
    assert (branch(clone), head(clone)) == ('good', good) and upstream(clone, 'good') == 'origin/good'


def test_origin_moving_before_the_real_fetch_refuses_and_moves_nothing(repos, monkeypatch, capsys):
    clone = installed(repos)
    repos.commit('second')
    original = update.git

    def racing(where, *args, **named):
        if named.get('kind') == 'fetch' and '--prune' in args:
            repos.commit('pushed meanwhile')
        return original(where, *args, **named)

    monkeypatch.setattr(update, 'git', racing)
    before = refs(clone)
    installs = Installs()
    assert apply(clone, installs) == 1
    assert 'Refused: origin moved during the update: run it again.' in capsys.readouterr().out
    assert refs(clone) == before and installs.harnesses == []


def test_failing_switch_reports_status_lock_and_undo(repos, capsys):
    clone = installed(repos)
    repos.replace_history('fresh')
    (clone / '.git' / 'index.lock').write_text('', encoding='utf-8')  # git switch cannot take the index
    installs = Installs()
    assert apply(clone, installs) == 1
    err = capsys.readouterr().err
    assert 'Stopped: git switch failed: ' in err and 'git status --short:' in err
    assert 'index.lock remains' in err and f'To undo: git switch -f {BACKUP}' in err
    assert installs.harnesses == [] and head(clone, BACKUP) == repos.first


class StillRunning:
    """A Popen whose process never finishes within the wait; records any attempt to stop it."""
    pid = 4242

    def __init__(self):
        self.stopped = []

    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired('git', timeout)

    def kill(self):
        self.stopped.append('kill')

    def terminate(self):
        self.stopped.append('terminate')


def test_move_timeout_reports_still_running_and_never_kills(repos, monkeypatch, capsys):
    clone = installed(repos)
    repos.commit('second')
    real, fake = subprocess.Popen, StillRunning()
    monkeypatch.setattr(update.subprocess, 'Popen',
                        lambda args, **named: fake if 'merge' in args else real(args, **named))
    installs = Installs()
    assert apply(clone, installs) == 1
    assert 'git is still running (pid 4242); wait for it, then run git status' in capsys.readouterr().err
    assert fake.stopped == [] and installs.harnesses == []


def test_old_good_delete_failing_is_reported_and_install_runs(repos, capsys):
    repos.set_good(repos.first)
    clone = installed(repos, '-b', 'good')
    repos.drop_good()
    repos.commit('second')
    (clone / '.git' / 'refs' / 'heads' / 'good.lock').write_text('', encoding='utf-8')  # git branch -D cannot lock it
    installs = Installs()
    assert apply(clone, installs) == 0
    assert 'Could not remove the old good branch: ' in capsys.readouterr().err
    assert exists(clone, 'refs/heads/good') and installs.harnesses == [config.CLAUDE]


def test_failed_install_makes_the_update_fail(repos):
    clone = installed(repos)
    repos.commit('second')
    assert apply(clone, Installs(code=3)) == 3


def test_ahead_moves_nothing_installs_nothing(repos, capsys):
    repos.set_good(repos.first)
    repos.commit('second')
    clone = installed(repos)
    before, installs = refs(clone), Installs()
    assert apply(clone, installs) == 0
    assert capsys.readouterr().out == 'This clone is ahead of the proven line; nothing to update.\n'
    assert refs(clone) == before and installs.harnesses == []


def test_current_moves_nothing_and_still_installs(repos, capsys):
    clone = installed(repos)
    before, installs = refs(clone), Installs()
    assert apply(clone, installs) == 0
    assert capsys.readouterr().out == f'Sinter is up to date ({repos.first[:7]}).\n'
    assert refs(clone) == before and installs.harnesses == [config.CLAUDE]


def test_apply_through_sinter_py_refuses_without_a_record(repos, capsys):
    clone = repos.clone()
    assert sinter.main(['update', '--apply'], env=environment(), sinter_dir=clone) == 1
    assert capsys.readouterr().out.startswith('Refused: Sinter is not installed here yet')


# Review A fixes


def test_ignored_folder_under_a_replaced_history_refuses_and_keeps_it(repos, capsys):
    repos.ship('ignore data', {'.gitignore': 'data/\n'})
    clone = installed(repos)
    (clone / 'data').mkdir()
    (clone / 'data' / 'mine.db').write_text('MY DATA\n', encoding='utf-8')
    repos.replace_history('new start')
    repos.ship('data is a file now', {'data': 'a file now\n'})
    installs = Installs()
    assert apply(clone, installs) == 1
    assert 'move or delete data/mine.db; the update would overwrite it' in capsys.readouterr().out
    assert (clone / 'data' / 'mine.db').read_text(encoding='utf-8') == 'MY DATA\n'
    assert not exists(clone, f'refs/heads/{BACKUP}') and installs.harnesses == []


def wrap_git(monkeypatch, change):
    """update.git through `change(args, named)`: a Ran replaces git's answer; None lets git run."""
    original = update.git

    def wrapped(where, *args, **named):
        answer = change(args, named)
        return answer if answer is not None else original(where, *args, **named)

    monkeypatch.setattr(update, 'git', wrapped)


def test_stop_report_shows_gits_lines_and_warns_before_the_undo(repos, monkeypatch, capsys):
    repos.ship('settings', {'settings.json': 'shipped v1\n'})
    clone = installed(repos)
    repos.ship('settings v2', {'settings.json': 'shipped v2\n'})

    def edit_before_merge(args, named):  # a change made after the survey's guard
        if named.get('kind') == 'move' and args[0] == 'merge':
            (clone / 'settings.json').write_text('MY EDIT\n', encoding='utf-8')

    wrap_git(monkeypatch, edit_before_merge)
    assert apply(clone, Installs()) == 1
    err = capsys.readouterr().err
    assert '\n  settings.json\n' in err  # git's own file list, under its first line
    assert ' M settings.json' in err and 'discards the changes listed above' in err
    assert (clone / 'settings.json').read_text(encoding='utf-8') == 'MY EDIT\n'


def test_stop_report_never_says_clean_when_status_failed(repos, monkeypatch, capsys):
    clone = installed(repos)
    repos.replace_history('fresh')
    (clone / '.git' / 'index.lock').write_text('', encoding='utf-8')
    wrap_git(monkeypatch, lambda args, named: process.Ran(128, '', 'fatal: cannot read the index')
             if args[:2] == ('status', '--short') else None)
    assert apply(clone, Installs()) == 1
    err = capsys.readouterr().err
    assert '(clean)' not in err and 'git status could not run: fatal: cannot read the index' in err


def test_failed_upstream_after_the_move_says_what_moved_and_no_undo(repos, monkeypatch, capsys):
    clone = installed(repos)
    tip = repos.commit('second')
    wrap_git(monkeypatch, lambda args, named: process.Ran(1, '', 'fatal: no upstream here')
             if args[0] == 'branch' and args[1].startswith('--set-upstream-to') else None)
    installs = Installs()
    assert apply(clone, installs) == 1
    err = capsys.readouterr().err
    assert f'The update moved main to {tip[:7]}; only setting its upstream failed: fatal: no upstream here.' in err
    assert 'git branch --set-upstream-to=origin/main main' in err and 'To undo' not in err
    assert head(clone) == tip and installs.harnesses == []


def still_running_on(monkeypatch, word):
    real, fake = subprocess.Popen, StillRunning()
    monkeypatch.setattr(update.subprocess, 'Popen', lambda args, **named: fake if word in args else real(args, **named))
    return fake


def test_switch_timeout_after_the_backup_names_the_backup(repos, monkeypatch, capsys):
    clone = installed(repos)
    repos.replace_history('fresh')
    still_running_on(monkeypatch, 'switch')
    assert apply(clone, Installs()) == 1
    assert f'your old line is kept as branch {BACKUP}.' in capsys.readouterr().out


def test_old_good_delete_timeout_says_good_may_stay(repos, monkeypatch, capsys):
    repos.set_good(repos.first)
    clone = installed(repos, '-b', 'good')
    repos.drop_good()
    repos.commit('second')
    still_running_on(monkeypatch, '-D')
    installs = Installs()
    assert apply(clone, installs) == 0
    err = capsys.readouterr().err
    assert 'git is still running' in err and 'the old good branch may stay: once git is done, git branch -D good' in err
    assert installs.harnesses == [config.CLAUDE]


def test_install_runs_with_the_env_the_survey_used(repos):
    clone = installed(repos)
    repos.commit('second')
    env, installs = {**environment(), 'SINTER_UPDATE_TEST_MARK': '1'}, Installs()
    assert update_move.apply(clone, env, run_install=installs) == 0
    assert installs.envs == [env]


def test_public_clone_on_good_after_replace_and_drop(repos):
    repos.set_good(repos.first)
    clone = installed(repos)
    git(clone, 'switch', '-q', 'good')
    repos.drop_good()
    tip = repos.replace_history('new start')
    assert update.main_plan(clone, environment()) == 0
    assert apply(clone, Installs()) == 0
    assert (branch(clone), head(clone)) == ('main', tip) and head(clone, BACKUP) == repos.first
    assert not exists(clone, 'refs/heads/good') and not exists(clone, 'refs/remotes/origin/good')


# Final review fixes


def test_main_and_live_good_at_one_commit_apply_moves_nothing(repos, capsys):
    repos.set_good(repos.first)
    clone = installed(repos)
    before, installs = refs(clone), Installs()
    assert apply(clone, installs) == 0
    assert branch(clone) == 'main' and refs(clone) == before and installs.harnesses == [config.CLAUDE]
    assert capsys.readouterr().out == f'Sinter is up to date ({repos.first[:7]}).\n'


def test_current_sets_a_missing_upstream(repos, capsys):
    clone = installed(repos)
    git(clone, 'branch', '--unset-upstream', 'main')
    installs = Installs()
    assert apply(clone, installs) == 0
    assert upstream(clone, 'main') == 'origin/main' and installs.harnesses == [config.CLAUDE]


def test_current_drops_the_old_good_left_by_a_failed_upstream_step(repos, capsys):
    repos.set_good(repos.first)
    clone = installed(repos)
    git(clone, 'branch', 'good', 'origin/good')
    repos.drop_good()
    git(clone, 'fetch', '-q', '--prune', 'origin')
    installs = Installs()
    assert apply(clone, installs) == 0
    assert not exists(clone, 'refs/heads/good') and branch(clone) == 'main'
    assert 'Removed the old good branch.' in capsys.readouterr().out and installs.harnesses == [config.CLAUDE]


def apply_lock():
    return update_check.apply_lock_path(environment())


def test_second_apply_while_one_runs_refuses(repos, capsys):
    clone = installed(repos)
    repos.commit('second')
    lock = apply_lock()
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text('4242\n', encoding='utf-8')
    before, installs = refs(clone), Installs()
    assert apply(clone, installs) == 1
    assert capsys.readouterr().out == 'An update is already running.\n'
    assert refs(clone) == before and installs.harnesses == [] and lock.exists()


def test_apply_takes_over_a_stale_lock_and_removes_its_own(repos):
    clone = installed(repos)
    tip = repos.commit('second')
    lock = apply_lock()
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text('4242\n', encoding='utf-8')
    old = lock.stat().st_mtime - 31 * 60
    os.utime(lock, (old, old))
    seen = []
    installs = Installs()
    real = installs.__call__

    def install_while_locked(clone_path, harness, env=None):
        seen.append(apply_lock().exists())
        return real(clone_path, harness, env)

    assert update_move.apply(clone, environment(), run_install=install_while_locked) == 0
    assert head(clone) == tip and seen == [True] and not lock.exists()
