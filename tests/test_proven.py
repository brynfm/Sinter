"""j172 D2-D4: the `canary` key, the proven branch `good` a canary's clean install moves (prove), the gate on other
machines (gate). Tmp git repos only (init, commit, a bare origin, fetch): never the real repo's refs."""
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from helpers import ROOT, World
from sinterlib import antigravity, apply as applying, config, extensions, pack, proven, rollback

NOW = datetime(2026, 11, 25, 9, 30, 0)
NOT_PROVEN = 'Not proven: this tree is not on origin/main (push, then install again).'
SEEDS = {}  # root budget (T3 M3): repos + bare origins built once per module, copied per test


@pytest.fixture(scope='module', autouse=True)
def seeds(tmp_path_factory):
    SEEDS.clear()
    SEEDS['root'] = tmp_path_factory.mktemp('seeds')
    yield
    SEEDS.clear()


def from_seed(name: str, build, folder: Path, whole=True):
    """Copy seed `name` (a repo, `origin.git` beside it or none, made once by `build(seed_folder)`, whose answer this gives)
    to `folder` (`whole` = working tree too, else `.git` only) and `folder.parent / 'origin.git'`; origin points at the
    copy. Each test gets its own copy: no test sees another's refs."""
    seed = SEEDS['root'] / name / 'Sinter'
    if name not in SEEDS:
        SEEDS[name] = build(seed)
    if whole:
        shutil.copytree(seed, folder)
    else:
        shutil.copytree(seed / '.git', folder / '.git')
    origin = folder.parent / 'origin.git'
    if not (seed.parent / 'origin.git').exists():
        return SEEDS[name]
    shutil.copytree(seed.parent / 'origin.git', origin)
    config_file = folder / '.git' / 'config'
    text, count = re.subn(r'(?m)^(\s*url = ).*$', lambda found: found.group(1) + origin.as_posix(),
                          config_file.read_text(encoding='utf-8'))
    assert count == 1, text
    config_file.write_text(text, encoding='utf-8')
    return SEEDS[name]


def git(cwd: Path, *args: str, check=True) -> str:
    return subprocess.run(['git', '-c', 'user.name=Test Person', '-c', 'user.email=test@example.com',
                           '-c', 'commit.gpgsign=false', '-c', 'init.defaultBranch=main', '-c', 'pull.ff=only',
                           '-c', 'maintenance.auto=false', *args],  # else a commit starts git again to look for work
                          cwd=cwd, check=check, capture_output=True, text=True).stdout.strip()


def commit(repo: Path, text: str, name='file.txt') -> str:
    (repo / name).write_text(text + '\n', encoding='utf-8')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', text)
    return ref(repo, 'HEAD')


def with_origin(repo: Path) -> Path:
    """A bare `origin` beside `repo` holding its main; the push sets origin/main."""
    origin = repo.parent / 'origin.git'
    git(repo.parent, 'init', '-q', '--bare', '-b', 'main', str(origin))
    git(repo, 'remote', 'add', 'origin', str(origin))
    git(repo, 'push', '-q', 'origin', 'main')
    return origin


def new_repo(folder: Path, origin=True) -> tuple:
    """`folder` a repo with commit one; (folder, its sha); with a bare origin holding it."""
    if origin:
        return folder, from_seed('repo', build_repo, folder)
    folder.mkdir(parents=True, exist_ok=True)
    git(folder, 'init', '-q', '-b', 'main')
    return folder, commit(folder, 'one')


def build_repo(seed: Path) -> str:
    _, one = new_repo(seed, origin=False)
    with_origin(seed)
    return one


def push(repo: Path, source: str, branch='main') -> None:
    """What `git push origin <source>:<branch>` leaves in the clone: its origin/<branch>. proven reads only
    these refs (never fetches), so the bare origin is not updated: a real push costs ~0.1 s (root budget)."""
    git(repo, 'update-ref', f'refs/remotes/origin/{branch}', source)


def ref(repo: Path, name: str):
    """The commit `name` stands at, None without one; a loose ref read from its file, all else asked of git."""
    try:
        found = (repo / '.git' / name).read_text(encoding='ascii').strip()
        if found.startswith('ref: '):
            found = (repo / '.git' / found.removeprefix('ref: ')).read_text(encoding='ascii').strip()
        if re.fullmatch('[0-9a-f]{40}', found):
            return found
    except OSError:
        pass
    done = subprocess.run(['git', 'rev-parse', '--verify', '-q', name], cwd=repo, capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else None


def prove(repo, canary=True, harness=config.CLAUDE, dirty=(), extensions_failed=False, started=None):
    return proven.prove(repo, canary, harness, list(dirty), extensions_failed, started or ref(repo, 'HEAD'), list)


def proven_line(sha: str) -> str:
    return f'Proven: good = {sha[:7]}.'


# D2: the canary key.

def test_no_repo_machine_list_sets_canary():
    lists = sorted((ROOT / 'machines').glob('*.json'))
    assert lists
    for path in lists:
        assert config.CANARY_KEY not in json.loads(path.read_text(encoding='utf-8-sig')), path.name


def test_canary_is_read_on_every_list_load_path_and_absent_is_false(tmp_path):
    world = World(tmp_path)
    assert config.is_canary(config.load(world.sinter, world.env, 'home')) is False  # the repo list: absent
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({'base': 'home', 'canary': True}))
    assert config.is_canary(config.load(world.sinter, world.env, 'home')) is True  # machine.local.json over its kind
    own = world.sinter_file('own.json', json.dumps({'system': 'windows', 'root': '{home}/dev', 'rules': ['one'],
                                                  'canary': True}))
    assert config.is_canary(config.load(world.sinter, world.env, '', machine_file=own)) is True  # --machine-file
    copy = config.local_list(config.harness_dirs(world.env, config.CLAUDE)[1])
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_bytes(own.read_bytes())
    assert config.is_canary(config.load(world.sinter, world.env, config.LOCAL)) is True  # the local copy


def test_a_canary_that_is_not_true_or_false_is_refused(tmp_path):
    world = World(tmp_path)
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({'base': 'home', 'canary': 'yes'}))
    with pytest.raises(config.Refusal, match='"canary" in .*machine.local.json must be true or false'):
        config.load(world.sinter, world.env, 'home')


# D3: prove.

def test_a_tree_equal_to_origin_main_proves_origin_main_and_creates_good(tmp_path):
    repo, one = new_repo(tmp_path / 'Sinter')
    git(repo, 'commit', '-q', '--amend', '-m', 'same tree, own commit')
    assert ref(repo, 'HEAD') != one
    assert prove(repo) == [proven_line(one)]
    assert ref(repo, 'refs/heads/good') == one


def test_the_publish_hint_shows_only_where_the_public_url_is_set(tmp_path):
    """j214 final M8: publish is the maintainer's command (it authors as IDENTITY); a stranger's canary is never told
    to publish. sinter.sharedUrl (or the old key) set -> the hint."""
    from sinterlib import publish_checks
    assert proven.SHARED_URL_KEY == publish_checks._prepush().SHARED_URL_KEY
    repo, one = new_repo(tmp_path / 'Sinter')
    git(repo, 'config', '--local', proven.SHARED_URL_KEY, '')  # blank = unset, as publish reads it
    assert prove(repo) == [proven_line(one)]
    for key in (proven.SHARED_URL_KEY, proven.OLD_SHARED_URL_KEY):
        git(repo, 'config', '--local', '--unset-all', proven.SHARED_URL_KEY, check=False)
        git(repo, 'config', '--local', key, str(tmp_path / 'public.git'))
        assert prove(repo) == [proven_line(one) + ' Publish it: python sinter.py publish.'], key
        git(repo, 'config', '--local', '--unset-all', key)


def test_head_behind_origin_main_proves_head(tmp_path):
    repo, one = new_repo(tmp_path / 'Sinter')
    commit(repo, 'two')
    push(repo, 'main')
    git(repo, 'switch', '-q', '--detach', one)
    assert prove(repo) == [proven_line(one)]
    assert ref(repo, 'refs/heads/good') == one


def test_a_head_off_origin_main_proves_nothing(tmp_path):
    repo, one = new_repo(tmp_path / 'Sinter')
    side = git(repo, 'commit-tree', f'{one}^{{tree}}', '-p', one, '-m', 'origin moved on')
    push(repo, side)
    commit(repo, 'local only')  # diverged: neither holds the other
    assert prove(repo) == [NOT_PROVEN]
    assert ref(repo, 'refs/heads/good') is None


def docs_commit(repo: Path, text: str) -> str:
    (repo / 'docs').mkdir(exist_ok=True)
    return commit(repo, text, 'docs/note.md')


def test_commits_only_in_docs_after_the_push_prove_the_pushed_commit(tmp_path):
    repo, one = new_repo(tmp_path / 'Sinter')
    docs_commit(repo, 'a')
    docs_commit(repo, 'b')
    assert prove(repo) == [proven_line(one)]
    assert ref(repo, 'refs/heads/good') == one


@pytest.mark.parametrize('name', ['docs.txt', 'skills/docs/note.md'])
def test_an_unpushed_commit_outside_docs_still_proves_nothing(tmp_path, name):
    repo, _ = new_repo(tmp_path / 'Sinter')
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    commit(repo, 'local only', name)
    docs_commit(repo, 'a')  # the newest commit alone is docs: the whole difference counts
    assert prove(repo) == [NOT_PROVEN]
    assert ref(repo, 'refs/heads/good') is None


def test_a_file_moved_into_docs_is_not_a_docs_only_change(tmp_path):
    repo, _ = new_repo(tmp_path / 'Sinter')
    (repo / 'docs').mkdir()
    git(repo, 'mv', 'file.txt', 'docs/file.txt')
    git(repo, 'commit', '-q', '-m', 'moved')
    assert prove(repo) == [NOT_PROVEN]


def test_a_git_error_is_never_a_docs_only_change(tmp_path):
    repo, one = new_repo(tmp_path / 'Sinter')
    assert proven.docs_only(repo, one, one) is True
    assert proven.docs_only(repo, one, 'f' * 40) is False


def test_a_commit_landing_during_the_install_is_never_proven_unless_docs_only(tmp_path):
    repo, one = new_repo(tmp_path / 'Sinter')
    two = commit(repo, 'two')
    push(repo, 'main')  # landed and pushed while the files of `one` were installed
    assert prove(repo, started=one) == [proven.MOVED]
    assert ref(repo, 'refs/heads/good') is None
    docs_commit(repo, 'a')
    assert prove(repo, started=two) == [proven_line(two)]


def test_good_moves_only_forward(tmp_path):
    repo, one = new_repo(tmp_path / 'Sinter')
    git(repo, 'update-ref', 'refs/heads/good', one)
    two = commit(repo, 'two')
    push(repo, 'main')
    assert prove(repo) == [proven_line(two)]  # behind: fast-forward
    assert ref(repo, 'refs/heads/good') == two
    git(repo, 'switch', '-q', '--detach', one)
    kept = f'Proven: {one[:7]}; good stays at {two[:7]} (it moves only forward).'
    assert prove(repo) == [kept]  # good ahead: left
    assert ref(repo, 'refs/heads/good') == two
    sideways = git(repo, 'commit-tree', f'{one}^{{tree}}', '-m', 'unrelated')
    git(repo, 'update-ref', 'refs/heads/good', sideways)
    assert prove(repo) == [f'Proven: {one[:7]}; good stays at {sideways[:7]} (it moves only forward).']
    assert ref(repo, 'refs/heads/good') == sideways


def test_good_moved_by_another_writer_before_the_update_is_never_moved_back(tmp_path, monkeypatch):
    # Review M1: update-ref gets the old value it read, so a move in between makes it fail, not overwrite.
    repo, one = new_repo(tmp_path / 'Sinter')
    git(repo, 'update-ref', 'refs/heads/good', one)
    two = commit(repo, 'two')
    push(repo, 'main')
    three = git(repo, 'commit-tree', f'{two}^{{tree}}', '-p', two, '-m', 'three')
    real = proven._git

    def racing(sinter, *args):
        if args[0] == 'update-ref':
            git(repo, 'update-ref', 'refs/heads/good', three)  # the other writer
        return real(sinter, *args)
    monkeypatch.setattr(proven, '_git', racing)
    line, = prove(repo)
    assert line.startswith(f'Proven: {two[:7]}; good not moved: '), line
    assert ref(repo, 'refs/heads/good') == three


def test_a_git_error_while_comparing_or_updating_says_so(tmp_path, monkeypatch):
    # Review M2: merge-base exit 1 = not an ancestor; any other code or no git = could not compare.
    repo, one = new_repo(tmp_path / 'Sinter')
    git(repo, 'update-ref', 'refs/heads/good', one)
    two = commit(repo, 'two')
    push(repo, 'main')
    real = proven._git
    broken = {}

    def failing(sinter, *args):
        return broken[args[0]](args) if args[0] in broken else real(sinter, *args)
    monkeypatch.setattr(proven, '_git', failing)
    for result in (None, subprocess.CompletedProcess([], 128, b'', b'fatal: shallow')):
        broken['merge-base'] = lambda args, result=result: result
        assert prove(repo) == [f'Proven: {two[:7]}; good not moved: git could not compare {one[:7]} and {two[:7]}.']
    del broken['merge-base']
    broken['update-ref'] = lambda args: None
    assert prove(repo) == [f'Proven: {two[:7]}; good not moved: git did not run or did not finish.']
    assert ref(repo, 'refs/heads/good') == one


def test_no_proof_on_dirt_failed_extensions_a_non_canary_or_antigravity(tmp_path):
    repo, _ = new_repo(tmp_path / 'Sinter')
    assert prove(repo, dirty=['rules/one.md']) == []
    assert prove(repo, extensions_failed=True) == []
    assert prove(repo, canary=False) == []
    assert prove(repo, harness=config.ANTIGRAVITY) == []
    assert ref(repo, 'refs/heads/good') is None


def test_a_folder_inside_another_repo_proves_nothing(tmp_path):
    outer, _ = new_repo(tmp_path / 'outer', origin=False)
    inner = outer / 'Sinter'
    inner.mkdir()
    commit(inner, 'inner')
    with_origin(outer)
    assert prove(inner) == []
    assert ref(outer, 'refs/heads/good') is None


def test_no_origin_main_proves_nothing(tmp_path):
    repo, _ = new_repo(tmp_path / 'Sinter', origin=False)
    assert prove(repo) == []
    assert ref(repo, 'refs/heads/good') is None


# D4: gate.

def test_head_is_proven_by_its_tree_or_as_an_ancestor_of_origin_good(tmp_path):
    repo, one = new_repo(tmp_path / 'Sinter')
    push(repo, 'main', 'good')
    git(repo, 'commit', '-q', '--amend', '-m', 'same tree, own commit')
    assert proven.gate(repo, False) == ([], True)  # by tree
    git(repo, 'switch', '-q', '--detach', one)
    two = commit(repo, 'two')
    push(repo, two, 'good')
    git(repo, 'switch', '-q', '--detach', one)
    assert proven.gate(repo, False) == ([], True)  # by ancestor


def unproven_line(head: str, good: str, behind: str) -> str:
    return (f'Not yet installed cleanly on the canary machine: {head[:7]}. Proven: origin/good = {good[:7]}{behind}. '
            'Fetch it: git fetch origin good. Or wait for the canary install.')


def test_an_unproven_head_gets_the_line_with_its_count(tmp_path, monkeypatch):
    repo, one = new_repo(tmp_path / 'Sinter')
    push(repo, 'main', 'good')
    commit(repo, 'two')
    three = commit(repo, 'three')
    assert proven.gate(repo, False) == ([unproven_line(three, one, ' (2 commits behind HEAD)')], False)
    git(repo, 'switch', '-q', '--detach', f'{three}~1')
    two = ref(repo, 'HEAD')
    assert proven.gate(repo, False) == ([unproven_line(two, one, ' (1 commit behind HEAD)')], False)
    monkeypatch.setattr(proven, '_behind', lambda sinter, good, head: None)  # rev-list failed: no count
    assert proven.gate(repo, False) == ([unproven_line(two, one, '')], False)


def test_no_origin_good_or_a_canary_means_no_gate(tmp_path):
    repo, _ = new_repo(tmp_path / 'Sinter')
    commit(repo, 'two')
    assert proven.gate(repo, False) == ([], True)  # no origin/good
    push(repo, 'HEAD~1', 'good')
    assert proven.gate(repo, False)[1] is False
    assert proven.gate(repo, True) == ([], True)  # a canary


def test_a_clone_without_trees_is_gated_as_a_full_one(tmp_path):
    """Fault: a question that never fetches finds no origin/good tree, and the gate opens as if there were no origin/good."""
    full, one = new_repo(tmp_path / 'full')
    two = commit(full, 'two')
    for branch, source in (('main', two), ('good', one)):
        git(full, 'push', '-q', 'origin', f'{source}:refs/heads/{branch}')
    origin = tmp_path / 'origin.git'
    git(origin, 'config', 'uploadpack.allowFilter', 'true')
    git(origin, 'config', 'uploadpack.allowAnySHA1InWant', 'true')
    git(tmp_path, 'clone', '-q', '--filter=tree:0', origin.as_uri(), 'partial')
    assert proven.gate(tmp_path / 'partial', False) == ([unproven_line(two, one, ' (1 commit behind HEAD)')], False)
    git(tmp_path, 'clone', '-q', '--filter=tree:0', origin.as_uri(), 'cut_off')
    origin.rename(tmp_path / 'gone.git')  # its server does not answer: good's files cannot be read, which is no yes
    assert proven.gate(tmp_path / 'cut_off', False) == (
        [unproven_line(two, one, ' (1 commit behind HEAD)'), proven.UNREAD], False)


def test_docs_commits_after_a_proof_keep_the_gate_open(tmp_path):
    repo, one = new_repo(tmp_path / 'Sinter')
    push(repo, one, 'good')
    docs_commit(repo, 'a')
    assert proven.gate(repo, False) == ([], True)  # past origin/good
    two = commit(repo, 'two')
    assert proven.gate(repo, False)[1] is False
    push(repo, two)
    assert prove(repo) == [proven_line(two)]
    docs_commit(repo, 'b')
    assert proven.gate(repo, False) == ([], True)  # past this clone's own proof
    commit(repo, 'three')
    assert proven.gate(repo, False)[1] is False


def stale_good(repo: Path) -> str:
    """origin/good at a commit sharing no history with HEAD, as a public clone keeps it after the history push
    (j214 D5) until `git fetch --prune`."""
    git(repo, 'switch', '-q', '--orphan', 'old')
    old = commit(repo, 'old history')
    git(repo, 'switch', '-q', 'main')
    git(repo, 'branch', '-q', '-D', 'old')
    push(repo, old, 'good')
    return old


def test_this_clones_own_proof_opens_the_gate_for_its_other_installs(tmp_path):
    """j778: the canary's Claude Code install moved local good; the same clone's Antigravity install (a machine list
    without canary) is not held back to origin/good, which moves only at push after the soak. A local good without
    the proven reflog line (a branch made by hand) opens nothing."""
    repo, one = new_repo(tmp_path / 'Sinter')
    push(repo, 'main', 'good')
    two = commit(repo, 'two') or ref(repo, 'HEAD')
    assert proven.gate(repo, False)[1] is False
    git(repo, 'branch', '-q', 'good')  # by hand: no proven reflog line
    assert proven.gate(repo, False)[1] is False
    git(repo, 'branch', '-q', '-D', 'good')
    push(repo, 'main', 'main')
    assert prove(repo) == [proven.PROVEN.format(short=two[:7])]
    assert proven.gate(repo, False) == ([], True)
    three = commit(repo, 'three') or ref(repo, 'HEAD')
    lines, passed = proven.gate(repo, False)  # newer than the proof: held as before, told to prove it here first
    assert not passed and lines[-1] == proven.PROVE_HERE_FIRST, lines
    git(repo, 'branch', '-q', '-f', 'good', three)  # moved forward by hand: its newest reflog line is not a proof
    assert proven.gate(repo, False)[1] is False


def test_a_stale_origin_good_fails_closed_with_its_line(tmp_path):
    repo, _ = new_repo(tmp_path / 'Sinter')
    stale_good(repo)
    assert proven.gate(repo, False) == ([proven.STALE_GOOD], False)
    assert proven.STALE_GOOD == ('origin/good is left from a replaced history (no commit in common with HEAD): '
                                 'git fetch --prune origin, then install again.')


def test_a_shallow_clone_without_a_common_commit_stays_unproven(tmp_path):
    """j214 D5: a shallow clone cannot tell a replaced history from a cut one: the line it had."""
    repo, _ = new_repo(tmp_path / 'Sinter')
    origin = tmp_path / 'origin.git'
    commit(repo, 'two')
    commit(repo, 'three')
    git(repo, 'push', '-q', 'origin', 'main', 'main~2:refs/heads/good')
    shallow = tmp_path / 'shallow'
    git(tmp_path, 'clone', '-q', '--depth', '1', origin.as_uri(), str(shallow))
    git(shallow, 'fetch', '-q', '--depth', '1', 'origin', 'good:refs/remotes/origin/good')
    lines, proved = proven.gate(shallow, False)
    assert proved is False and len(lines) == 1 and lines[0].startswith('Not yet installed cleanly'), lines


def test_origin_good_is_none_when_stale(tmp_path):
    """j214 D5: rollback advice never names `git checkout origin/good` for a good left from a replaced history."""
    repo, one = new_repo(tmp_path / 'Sinter')
    push(repo, one, 'good')
    assert proven.origin_good(repo) == one
    stale_good(repo)
    assert proven.origin_good(repo) is None
    assert 'origin/good' not in rollback._advice(repo, one, 'b' * 40)


def test_which_pull_forms_bring_origin_good(tmp_path):
    """I7: `git pull` fetches every branch the clone tracks, origin/good too; `git pull origin main` updates only
    origin/main. The gate line names `git fetch origin good` either way."""
    canary, one = new_repo(tmp_path / 'canary')
    origin = canary.parent / 'origin.git'
    git(canary, 'push', '-q', 'origin', 'main:good')
    for name in ('plain', 'named'):
        git(tmp_path, 'clone', '-q', str(origin), name)
    two = commit(canary, 'two')
    git(canary, 'push', '-q', 'origin', 'main', 'main:good')
    git(tmp_path / 'plain', 'pull', '-q')
    git(tmp_path / 'named', 'pull', '-q', 'origin', 'main')
    assert ref(tmp_path / 'plain', 'refs/remotes/origin/good') == two
    assert ref(tmp_path / 'named', 'refs/remotes/origin/good') == one  # still the old one
    git(tmp_path / 'named', 'fetch', '-q', 'origin', 'good')
    assert ref(tmp_path / 'named', 'refs/remotes/origin/good') == two
    assert 'Fetch it: git fetch origin good.' in unproven_line(two, one, '')


# Through sinter.py.

def committed_world(tmp_path, canary=False) -> World:
    """A World whose Sinter folder is committed (commit one) and on a bare origin; `.git` from a seed World with the
    same files."""
    return seeded_world(f'world-{canary}', lambda folder: plain_world(folder, canary), tmp_path)


def seeded_world(name: str, build, tmp_path, origin=True) -> World:
    """`build(folder)`'s World, its Sinter folder committed (commit one)."""
    def seed_of(seed: Path) -> str:
        world = build(seed.parent)
        git(world.sinter, 'init', '-q', '-b', 'main')
        one = commit_all(world, 'one')
        if origin:
            with_origin(world.sinter)
        return one
    world = build(tmp_path)
    from_seed(name, seed_of, world.sinter, whole=False)
    return world


def commit_all(world: World, message: str) -> str:
    git(world.sinter, 'add', '-A')
    git(world.sinter, 'commit', '-q', '-m', message)
    return ref(world.sinter, 'HEAD')


def plain_world(tmp_path, canary) -> World:
    world = World(tmp_path)
    if canary:
        world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({'base': 'home', 'canary': True}))
    return world


def test_a_shipped_commit_pushed_during_the_canary_install_is_not_proven(tmp_path, monkeypatch):
    world = committed_world(tmp_path, canary=True)
    own_apply = extensions.apply

    def landed(*args):  # after the files are written; README.md: the self-check cannot see it
        world.sinter_file('README.md', 'landed meanwhile')
        git(world.sinter, 'add', 'README.md')
        git(world.sinter, 'commit', '-q', '-m', 'two')
        push(world.sinter, 'main')
        return own_apply(*args)
    monkeypatch.setattr(extensions, 'apply', landed)
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0 and proven.MOVED in out.splitlines(), out
    assert ref(world.sinter, 'refs/heads/good') is None


@pytest.mark.parametrize('case', ['nothing', 'an edit', 'the own list', 'the own list and an edit in it',
                                  'an edit in the list before the own write', 'the own list under another case',
                                  'an edit committed after the last look', 'git silent'])
def test_an_edit_made_while_the_canary_installs_is_never_proven(tmp_path, monkeypatch, case):
    """Fault: text no commit holds is installed and HEAD is marked proven for it; or the list `--sandbox` writes into the
    folder by itself takes the proof away."""
    def sandboxed_canary(folder: Path) -> World:
        made = World(folder)
        made.sinter_file('rules/sandbox.md', '# Sandboxed\n\nText.\n')
        home = made.sinter / 'machines' / 'home.json'
        home.write_text(json.dumps({**json.loads(home.read_text(encoding='utf-8')), 'canary': True}), encoding='utf-8')
        return made
    world = seeded_world('sandboxed', sandboxed_canary, tmp_path)
    listed = world.sinter / 'machines' / 'home.json'
    own_apply, own_version = extensions.apply, applying.sinter_version

    def longer_list():
        listed.write_text(listed.read_text(encoding='utf-8') + '\n', encoding='utf-8')

    def late(*args):  # after the files are written
        if case == 'an edit':
            world.sinter_file('README.md', 'typed meanwhile')  # the self-check cannot see it
        if case == 'the own list and an edit in it':
            longer_list()
        if case == 'git silent':
            monkeypatch.setattr(pack, '_changed', silent)
        return own_apply(*args)

    def silent(sinter):
        raise config.Refusal('git status failed')

    def version(sinter):  # read after the first look at uncommitted files
        monkeypatch.setattr(applying, 'sinter_version', own_version)
        if case == 'an edit in the list before the own write':
            longer_list()
        return own_version(sinter)
    monkeypatch.setattr(extensions, 'apply', late)
    monkeypatch.setattr(applying, 'sinter_version', version)
    sandbox = ['--sandbox'] if 'list' in case else []
    if case == 'an edit committed after the last look':
        own_look = pack.edited_since

        def look(*args):
            world.sinter_file('README.md', 'typed meanwhile')
            found = own_look(*args) and []  # as if typed and committed once the look was over
            git(world.sinter, 'add', 'README.md')
            git(world.sinter, 'commit', '-q', '-m', 'two')
            return found
        monkeypatch.setattr(pack, 'edited_since', look)
    machine = 'Home' if case == 'the own list under another case' and sys.platform == 'win32' else 'home'
    code, out = world.run('install', '--machine', machine, *sandbox, '--apply', now=NOW)
    head = ref(world.sinter, 'HEAD')
    said = {'nothing': proven_line(head), 'the own list': proven_line(head),
            'the own list under another case': proven_line(head),
            'an edit committed after the last look': proven.MOVED, 'git silent': proven.EDITS_UNKNOWN,
            'an edit': proven.EDITED.format(paths='README.md')}.get(
                case, proven.EDITED.format(paths='machines/home.json'))
    assert code == 0 and said in out.splitlines(), out
    assert ('sandbox' in listed.read_text(encoding='utf-8')) is bool(sandbox)
    assert ref(world.sinter, 'refs/heads/good') == (head if said == proven_line(head) else None)


def test_a_machine_that_is_no_canary_moves_no_good(tmp_path):
    world = committed_world(tmp_path)
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0 and 'Proven' not in out, out
    assert ref(world.sinter, 'refs/heads/good') is None


def antigravity_world(tmp_path, monkeypatch) -> World:
    """A World with the Antigravity plugin's own files, not yet a repo."""
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: '/usr/bin/python3')
    monkeypatch.setattr(antigravity, 'validate', lambda root: [])
    world = World(tmp_path)
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one'], 'harness': 'antigravity'})
    for name in ('guard.py', 'guard_windows.py', 'guard_names.py', 'guard_claudefiles.py', 'guard_toolfiles.py',
                 'guard_requests.py', 'guard_lexer.py', 'guard_reader.py', 'guard_shell.py', 'guard_git_tree.py',
                 'guard_git_refs.py', 'guard_git.py', 'ag_hook.py', 'hooks.json', 'skills/sinter-inbox/SKILL.md'):
        world.sinter_file(f'harness/antigravity/{name}', (ROOT / 'harness' / 'antigravity' / name).read_bytes())
    for core in ('skills/sessions/skill/outside_hook_core.py',  # the board hook's core, shipped beside it (j361)
                 'skills/sessions/skill/outside_hook_paths.py',
                 'skills/sessions/skill/pi/pi_budget_start.py'):  # and its start-line spawn (rule budget)
        world.sinter_file(core, (ROOT / core).read_bytes())
    return world


# README.md is shipped but no install writes it: only the version can fail the check.
@pytest.mark.parametrize('name, passes', [('docs/note.md', True), ('README.md', False)])
def test_a_commit_during_an_antigravity_install_fails_its_check_unless_docs_only(tmp_path, monkeypatch, name, passes):
    world = seeded_world('antigravity', lambda folder: antigravity_world(folder, monkeypatch), tmp_path, origin=False)
    one = ref(world.sinter, 'HEAD')

    def landed(root):  # runs after the plugin is written, before the self-check
        world.sinter_file(name, 'landed meanwhile')
        commit_all(world, 'two')
        return []
    monkeypatch.setattr(antigravity, 'validate', landed)
    code, out = world.run('install', '--harness', 'antigravity', '--machine', 'home', '--apply', now=NOW)
    assert ref(world.sinter, 'HEAD') != one
    assert (code == 0, out.splitlines()[-1]) == (passes, 'Check: pass' if passes else 'Check: FAIL'), out
    code, out = world.run('status', '--harness', 'antigravity')
    assert code == 0 and ('plugin.json' in out) is not passes, out


def test_an_antigravity_canary_moves_no_good_and_an_antigravity_install_is_gated(tmp_path, monkeypatch):
    world = antigravity_world(tmp_path, monkeypatch)
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({'base': 'home', 'canary': True}))
    git(world.sinter, 'init', '-q', '-b', 'main')
    git(world.sinter, 'add', '-A')
    git(world.sinter, 'commit', '-q', '-m', 'one')
    with_origin(world.sinter)
    code, out = world.run('install', '--harness', 'antigravity', '--machine', 'home', '--apply', now=NOW)
    assert code == 0 and 'Proven' not in out, out
    assert ref(world.sinter, 'refs/heads/good') is None
    push(world.sinter, 'main', 'good')
    (world.sinter / config.LOCAL_LIST_DEFAULT).unlink()  # no longer the canary
    git(world.sinter, 'commit', '-q', '-am', 'two')
    code, out = world.run('install', '--harness', 'antigravity', '--machine', 'home')
    assert code == 0 and 'Not yet installed cleanly on the canary machine' in out, out


def test_an_unproven_install_plan_says_so_and_apply_refuses_unless_unproven(tmp_path):
    world = committed_world(tmp_path)
    one = ref(world.sinter, 'HEAD')
    push(world.sinter, 'main', 'good')
    world.sinter_file('rules/one.md', '# One\n\nNewer.\n')
    git(world.sinter, 'commit', '-q', '-am', 'two')
    two = ref(world.sinter, 'HEAD')
    line = unproven_line(two, one, ' (1 commit behind HEAD)')
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and line in out.splitlines(), out
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 1 and out.startswith(line) and '--unproven' in out and "only on the user's yes" in out, out
    assert 'Nothing was written.' in out and not (world.claude / 'sinter').exists()
    assert world.run('install', '--machine', 'home', '--unproven')[0] == 1  # goes with --apply
    code, out = world.run('install', '--machine', 'home', '--apply', '--unproven', now=NOW)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass', out
    assert b'Newer.' in world.live_bytes('CLAUDE.md')


def test_without_origin_good_and_on_the_canary_there_is_no_gate(tmp_path):
    world = committed_world(tmp_path)
    world.sinter_file('rules/one.md', '# One\n\nNewer.\n')
    git(world.sinter, 'commit', '-q', '-am', 'two')
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and 'Not yet installed' not in out, out
    push(world.sinter, 'HEAD~1', 'good')
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({'base': 'home', 'canary': True}))
    git(world.sinter, 'add', '-A')
    git(world.sinter, 'commit', '-q', '-m', 'the canary')
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and 'Not yet installed' not in out, out
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)  # HEAD not pushed: not proven
    assert code == 0 and out.splitlines()[-3::2] == [NOT_PROVEN, 'Check: pass'], out  # the full-pass line between
    push(world.sinter, 'main')
    world.sinter_file('rules/one.md', '# One\n\nNot committed.\n')
    code, out = world.run('install', '--machine', 'home', '--apply', '--uncommitted', now=NOW)
    assert code == 0 and out.splitlines()[-1] == 'Check: pass' and 'Proven' not in out, out  # dirt: no proof
    assert ref(world.sinter, 'refs/heads/good') is None


def test_rollback_reads_origin_good_from_proven(monkeypatch, tmp_path):
    monkeypatch.setattr(proven, 'origin_good', lambda sinter: 'f' * 40)
    assert rollback._advice(tmp_path, 'a' * 40, 'b' * 40).endswith('git checkout origin/good')


def test_rollback_advice_names_unproven_only_where_the_gate_applies(monkeypatch, tmp_path):
    # T2 M8: no origin/good = no gate; an unknown start names no checkout
    back, start, end = 'The next install puts bbbbbbb back.', 'a' * 40, 'b' * 40
    monkeypatch.setattr(proven, 'origin_good', lambda sinter: None)
    assert rollback._advice(tmp_path, start, end) == back + ' To stay back: git checkout aaaaaaa'
    assert rollback._advice(tmp_path, None, end) == back
    assert rollback._advice(tmp_path, 'no git', end) == back
    monkeypatch.setattr(proven, 'origin_good', lambda sinter: end)  # the undone commit is origin/good
    monkeypatch.setattr(proven, '_is_ancestor', lambda sinter, older, newer: True)
    assert rollback._advice(tmp_path, start, end) == back + ' To stay back: git checkout aaaaaaa'
    monkeypatch.setattr(proven, '_is_ancestor', lambda sinter, older, newer: False)
    assert rollback._advice(tmp_path, start, end) == (back + ' To stay back: git checkout aaaaaaa, then install with '
                                                      "--unproven only on the user's yes")
    monkeypatch.setattr(proven, 'docs_after', lambda sinter, older, newer: True)  # the gate passes it too
    assert rollback._advice(tmp_path, start, end) == back + ' To stay back: git checkout aaaaaaa'
    # final M8: a canary is never gated: the commit before, no --unproven, whatever origin/good holds
    assert rollback._advice(tmp_path, start, end, canary=True) == back + ' To stay back: git checkout aaaaaaa'
    monkeypatch.setattr(proven, 'origin_good', lambda sinter: 'f' * 40)
    assert rollback._advice(tmp_path, start, end, canary=True) == back + ' To stay back: git checkout aaaaaaa'


# j741 D2: the soak (O8). Age = reflog time of the canary's proven entry, never commit time.

SOAK_NOW = datetime(2026, 11, 25, 9, 30, 0, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


def good_at(repo: Path, commit_id: str, when: datetime, line: str = proven.PROVEN_REFLOG) -> None:
    """good -> `commit_id` with a reflog entry dated `when` (git takes the entry's time from GIT_COMMITTER_DATE)."""
    env = {**os.environ, 'GIT_COMMITTER_DATE': f'{int(when.timestamp())} +0000'}
    subprocess.run(['git', '-c', 'user.name=Test Person', '-c', 'user.email=test@example.com', 'update-ref', '-m', line,
                    'refs/heads/good', commit_id], cwd=repo, check=True, capture_output=True, env=env)


def soak_repo(tmp_path: Path) -> tuple:
    def three_commits(seed: Path) -> tuple:
        _, one = new_repo(seed, origin=False)
        return one, commit(seed, 'two'), commit(seed, 'three')
    return tmp_path / 'Sinter', *from_seed('soak', three_commits, tmp_path / 'Sinter')


def test_soaked_good_is_the_newest_proof_a_soak_old_by_reflog_time(tmp_path):
    repo, one, two, three = soak_repo(tmp_path)
    good_at(repo, one, SOAK_NOW - 72 * HOUR)
    good_at(repo, two, SOAK_NOW - 25 * HOUR)
    good_at(repo, three, SOAK_NOW - HOUR)  # its commit is older than an hour or not: only the proof's time counts
    assert proven.soaked_good(repo, SOAK_NOW) == two
    assert proven.next_due(repo, SOAK_NOW) == SOAK_NOW + 23 * HOUR
    assert proven.due_text(proven.next_due(repo, SOAK_NOW)) == '; next due 2026-11-26 08:30 UTC'
    good_at(repo, three, SOAK_NOW, line='moved by hand')  # not a proof: changes nothing
    good_at(repo, two, SOAK_NOW + 22 * HOUR, line='moved back by hand')
    good_at(repo, three, SOAK_NOW + 23 * HOUR)  # proven again: the first proof counts
    assert proven.soaked_good(repo, SOAK_NOW + 24 * HOUR) == three


def test_a_proof_dated_in_the_future_is_not_soaked(tmp_path):
    repo, one, _, _ = soak_repo(tmp_path)
    good_at(repo, one, SOAK_NOW + HOUR)
    assert proven.soaked_good(repo, SOAK_NOW + 30 * HOUR) == one
    assert proven.soaked_good(repo, SOAK_NOW) is None
    assert proven.next_due(repo, SOAK_NOW) == SOAK_NOW + 25 * HOUR


def test_a_proof_no_longer_on_good_is_skipped(tmp_path):
    repo, one, two, _ = soak_repo(tmp_path)
    good_at(repo, one, SOAK_NOW - 72 * HOUR)
    good_at(repo, two, SOAK_NOW - 48 * HOUR)
    good_at(repo, one, SOAK_NOW - 47 * HOUR, line='moved back by hand')
    assert proven.soaked_good(repo, SOAK_NOW) == one


def test_no_proof_soaks_nothing(tmp_path):
    repo, one, _, _ = soak_repo(tmp_path)
    assert proven.soaked_good(repo, SOAK_NOW) is None and proven.next_due(repo, SOAK_NOW) is None
    assert proven.due_text(None) == ''
    good_at(repo, one, SOAK_NOW - 72 * HOUR, line='by hand')
    assert proven.soaked_good(repo, SOAK_NOW) is None
    subprocess.run(['git', 'reflog', 'expire', '--expire=all', '--all'], cwd=repo, check=True, capture_output=True)
    assert proven.soaked_good(repo, SOAK_NOW) is None  # reflog wiped: fail-safe


def test_push_mains_good_step_soaks_as_proven_does(tmp_path, monkeypatch):
    """The installed skill cannot import sinterlib: its twins must agree with proven (the value and the answer)."""
    monkeypatch.syspath_prepend(str(ROOT / 'skills' / 'sessions' / 'skill'))
    push_good = importlib.import_module('sessions_push_good')
    assert push_good.SOAK_SECONDS == proven.SOAK_SECONDS
    assert push_good.PROVEN_LINES == (proven.PROVEN_REFLOG, proven.FORMER_PROVEN_REFLOG)
    repo, one, two, three = soak_repo(tmp_path)
    good_at(repo, one, SOAK_NOW - 72 * HOUR, line=proven.FORMER_PROVEN_REFLOG)
    good_at(repo, two, SOAK_NOW - 25 * HOUR)
    good_at(repo, three, SOAK_NOW - HOUR)

    def agree(expected_soaked):
        for moment in (SOAK_NOW, SOAK_NOW - 2 * HOUR, SOAK_NOW + 30 * HOUR):
            found = push_good.soaked(repo, moment)
            assert (found[0] if found else None) == proven.soaked_good(repo, moment)
            assert push_good.due_tail(repo, moment) == proven.due_text(proven.next_due(repo, moment))
        assert proven.soaked_good(repo, SOAK_NOW) == expected_soaked
    agree(two)
    good_at(repo, one, SOAK_NOW - HOUR, line='moved back by hand')  # two and three no longer on good
    agree(one)
    subprocess.run(['git', 'reflog', 'expire', '--expire=all', '--all'], cwd=repo, check=True, capture_output=True)
    agree(None)  # reflog wiped
