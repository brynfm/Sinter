"""`sinter.py update --check` (sinterlib/update_check.py): the background check and its cache. Temp repos only
(update_repos): a bare origin, a seed that pushes to it, the clone under test; config dir confined; no network."""
import json
import os
from datetime import datetime, timedelta, timezone

import pytest

from helpers import installer
from sinterlib import update, update_check
from update_repos import Repos, environment, git, isolated_git  # noqa: F401  (isolated_git: autouse)

sinter = installer()
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def repos(tmp_path):
    return Repos(tmp_path)


def cache_file():
    return update_check.cache_path(environment())


def lock_file():
    return update_check.lock_path(environment())


def write_cache(clone, checked: datetime, **fields) -> dict:
    data = {'checked': checked.isoformat(timespec='seconds'), 'clone': str(clone).replace('\\', '/'),
            'head': 'old', 'target_branch': 'main', 'target': 'old', 'class': 'current', 'incoming': 0, **fields}
    cache_file().parent.mkdir(parents=True, exist_ok=True)
    cache_file().write_text(json.dumps(data), encoding='utf-8')
    return data


def read_cache() -> dict:
    return json.loads(cache_file().read_text(encoding='utf-8'))


def hold_lock(age_seconds: float) -> None:
    lock_file().parent.mkdir(parents=True, exist_ok=True)
    lock_file().write_text('1\n', encoding='utf-8')
    stamp = NOW.timestamp() - age_seconds
    os.utime(lock_file(), (stamp, stamp))


def outside_refs(clone) -> str:
    """Every ref but the private incoming namespace, with its commit: what --check must never change."""
    refs = git(clone, 'for-each-ref', '--format=%(refname) %(objectname)')
    return '\n'.join(line for line in refs.splitlines() if not line.startswith(update.INCOMING))


def test_fresh_cache_calls_no_git(repos, monkeypatch):
    clone = repos.clone()
    old = write_cache(clone, NOW - timedelta(hours=5))
    calls = []
    monkeypatch.setattr(update, 'git', lambda *args, **kwargs: calls.append(args))
    assert update_check.check(clone, environment(), NOW) == 0
    assert calls == []
    assert read_cache() == old


def test_stale_cache_rewritten_refs_outside_incoming_untouched(repos):
    clone = repos.clone()
    write_cache(clone, NOW - timedelta(hours=update_check.DAILY_MAX_AGE_HOURS + 1))
    before = outside_refs(clone)
    head = git(clone, 'rev-parse', 'HEAD')
    tip = repos.commit('second')
    assert update_check.check(clone, environment(), NOW) == 0
    assert read_cache() == {'checked': '2026-12-16T12:00:00+00:00', 'clone': str(clone).replace('\\', '/'),
                            'head': head, 'target_branch': 'main', 'target': tip, 'class': 'forward', 'incoming': 1}
    assert outside_refs(clone) == before
    assert git(clone, 'rev-parse', 'HEAD') == head
    assert not lock_file().exists()


def test_max_age_hours_sets_freshness(repos):
    clone = repos.clone()
    write_cache(clone, NOW - timedelta(hours=2))
    assert update_check.check(clone, environment(), NOW, max_age_hours=1) == 0
    assert read_cache()['checked'] == '2026-12-16T12:00:00+00:00'


def test_cache_of_another_clone_is_stale(repos):
    clone = repos.clone()
    write_cache(clone.parent / 'elsewhere', NOW - timedelta(hours=1))
    assert update_check.check(clone, environment(), NOW) == 0
    assert read_cache()['clone'] == str(clone).replace('\\', '/')


def test_held_fresh_lock_is_a_no_op(repos):
    clone = repos.clone()
    hold_lock(age_seconds=60)
    assert update_check.check(clone, environment(), NOW) == 0
    assert not cache_file().exists()
    assert lock_file().exists()


def test_stale_lock_taken_and_gone_after(repos):
    clone = repos.clone()
    hold_lock(age_seconds=11 * 60)
    assert update_check.check(clone, environment(), NOW) == 0
    assert read_cache()['class'] == 'current'
    assert not lock_file().exists()


def test_dirty_tree_still_caches_forward(repos):
    clone = repos.clone()
    (clone / 'first.txt').write_text('changed by hand\n', encoding='utf-8')
    (clone / 'loose.txt').write_text('untracked\n', encoding='utf-8')
    repos.commit('second')
    assert update_check.check(clone, environment(), NOW) == 0
    assert read_cache()['class'] == 'forward'
    assert (clone / 'first.txt').read_text(encoding='utf-8') == 'changed by hand\n'


def test_replaced_history_caches_none_incoming(repos):
    clone = repos.clone()
    repos.replace_history('new start')
    assert update_check.check(clone, environment(), NOW) == 0
    cached = read_cache()
    assert (cached['class'], cached['incoming']) == ('replaced', None)


def test_unreachable_origin_keeps_old_cache(repos):
    clone = repos.clone()
    git(clone, 'remote', 'set-url', 'origin', str(repos.root / 'gone.git'))
    old = write_cache(clone, NOW - timedelta(hours=update_check.DAILY_MAX_AGE_HOURS + 1))
    assert update_check.check(clone, environment(), NOW) == 0
    assert read_cache() == old
    assert not lock_file().exists()


def test_replace_failing_exits_zero_temp_names_unique_and_cleared(repos, monkeypatch):
    clone = repos.clone()
    sources = []

    def failing_replace(source, target):
        sources.append(os.path.basename(source))
        raise PermissionError('in use')

    monkeypatch.setattr(update_check.os, 'replace', failing_replace)
    assert update_check.check(clone, environment(), NOW) == 0
    assert update_check.check(clone, environment(), NOW) == 0
    assert len(sources) == 2 and sources[0] != sources[1]
    assert sorted(path.name for path in cache_file().parent.iterdir()) == []


def test_check_through_sinter_py(repos):
    clone = repos.clone()
    assert sinter.main(['update', '--check', '--max-age-hours', '0'], env=environment(), sinter_dir=clone) == 0
    assert read_cache()['class'] == 'current'


@pytest.mark.parametrize('argv', [['update', '--apply', '--check'], ['update', '--max-age-hours', '2'],
                                  ['update', '--apply', '--max-age-hours', '2']])
def test_usage_errors(repos, argv):
    clone = repos.clone()
    with pytest.raises(SystemExit) as caught:
        sinter.main(argv, env=environment(), sinter_dir=clone)
    assert caught.value.code == 2
    assert not cache_file().exists()


def test_folder_inside_another_repository_fetches_nothing_and_writes_no_cache(repos):
    parent = repos.clone('parent')
    repos.commit('second')
    folder = parent / 'sinter-from-a-zip'
    folder.mkdir()
    (folder / 'sinter.py').write_text('', encoding='utf-8')
    before = git(parent, 'for-each-ref', '--format=%(refname) %(objectname)')
    assert update_check.check(folder, environment(), NOW) == 0
    assert git(parent, 'for-each-ref', '--format=%(refname) %(objectname)') == before
    assert not cache_file().exists() and not lock_file().exists()
