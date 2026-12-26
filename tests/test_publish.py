"""j205 D2/D3 (spec docs/2026-11-27-two-repos-spec.md): `sinter.py publish` (sinterlib/publish.py): one snapshot commit of
good minus the publish-ignore paths, every check, a plan; --apply pushes it by URL to the shared repo. Temp repos under
tmp_path only (bare shared, bare origin, a home clone); HOME, USERPROFILE and git config redirected; the private-names
list is a temp file of invented words; keys are built from parts at run time: no key-shaped literal in this file."""
import argparse
import ast
import json
import os
import shutil
import socket
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import helpers
from sinterlib import config, pack, process, proven
from sinterlib import publish
from sinterlib import publish_checks as checks
from sinterlib.config import Refusal

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 11, 27, 9, 30, 15, tzinfo=timezone.utc)
EARLIER = datetime(2026, 11, 20, 8, 0, 0, tzinfo=timezone.utc)
PROVEN_AT = NOW - timedelta(days=2)  # j741 D2: every good move dated here (git's committer date), so a proof soaked
ENV = {'USERNAME': 'plinthwick', 'COMPUTERNAME': 'grassmoor-box'}  # run-time terms: invented
HOST = 'fernwhistle-box'  # socket.gethostname() in every test: invented
NAMES_FILE = 'frobmorten\n~quaxley = a stand-in\n'
KEY = 'ghp_' + 'a' * 36
LABELS = ['C1', 'C1b', 'C2', 'C3', 'C4', 'C5', 'C6', 'C7']
BENIGN = {'skills/x/skill/new.md': 'new text\n'}
FILES = {
    '.gitignore': 'private-names.local.txt\nmachine.local.json\n',
    'README.md': 'readme of the kit\n',
    'sinter.py': 'print("kit")\n',
    'docs/plan.md': 'owner plan\n',
    'docs/linux-team-sandbox.md': 'colleague doc\n',
    'skills/x/skill/SKILL.md': 'skill\n',
    'tests/test_thing.py': 'def test_thing(): pass\n',
}


def git(repo, *args, env=None, stdin=None):
    done = subprocess.run(['git', *args], cwd=repo, input=stdin, capture_output=True, env=env)
    if done.returncode != 0:
        raise AssertionError(f'git {args}: {done.stderr.decode(errors="replace")}')
    return done.stdout.decode('utf-8').strip()


def stamp(when):
    return f'{int(when.timestamp())} +0000'


def isolate(patch, root):
    patch.setattr(socket, 'gethostname', lambda: HOST)
    root.mkdir(parents=True, exist_ok=True)
    config_file = root / 'gitconfig'
    config_file.write_text('[user]\n\tname = Fixture Author\n\temail = fixture@example.invalid\n'
                           '[init]\n\tdefaultBranch = main\n[core]\n\tautocrlf = false\n', encoding='utf-8')
    home = root / 'userhome'
    home.mkdir(exist_ok=True)
    template = root / 'template'  # what `git init` copies: the folders, none of its 14 sample hooks
    (template / 'hooks').mkdir(parents=True, exist_ok=True)
    for name, value in {'HOME': str(home), 'USERPROFILE': str(home), 'GIT_CONFIG_GLOBAL': str(config_file),
                        'GIT_CONFIG_NOSYSTEM': '1', 'GIT_TEMPLATE_DIR': str(template),
                        'GIT_COMMITTER_DATE': stamp(PROVEN_AT)}.items():
        patch.setenv(name, value)
    for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE'):
        patch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def isolated_git(tmp_path_factory, monkeypatch):
    isolate(monkeypatch, tmp_path_factory.mktemp('gitenv'))


def write(repo, files):
    for name, content in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            path.write_text(content, encoding='utf-8', newline='\n')
        else:
            path.write_bytes(content)


def commit(home, files=None, remove=(), message='work'):
    write(home, files or {})
    for name in remove:
        git(home, 'rm', '-q', '--', name)
    git(home, 'add', '-A')
    git(home, 'commit', '-q', '--allow-empty', '-m', message)
    return (home / '.git' / 'refs' / 'heads' / branch_of(home)).read_text(encoding='utf-8').strip()


def branch_of(home):
    return (home / '.git' / 'HEAD').read_text(encoding='utf-8').strip().removeprefix('ref: refs/heads/')


def advance(w, files=None, remove=()):
    """A new commit on main and good moved to it, as a clean canary install does."""
    head = commit(w.home, files, remove)
    git(w.home, 'update-ref', '-m', proven.PROVEN_REFLOG, 'refs/heads/good', head)
    return head


def build_fresh(root):
    world = root / 'world'
    home = world / 'home'
    home.mkdir(parents=True)
    git(world, 'init', '-q', '--bare', '-b', 'main', 'origin.git')
    git(world, 'init', '-q', '--bare', '-b', 'main', 'shared.git')
    git(home, 'init', '-q', '-b', 'main')
    shutil.copyfile(ROOT / '.gitattributes', home / '.gitattributes')  # the real file, read only
    write(home, FILES)
    (home / pack.PRIVATE_NAMES).write_text(NAMES_FILE, encoding='utf-8')
    commit(home, message='one')
    git(home, 'remote', 'add', 'origin', str(world / 'origin.git'))
    git(home, 'config', '--local', 'sinter.sharedUrl', str(world / 'shared.git'))
    git(home, 'push', '-q', 'origin', 'refs/heads/main:refs/heads/main')
    git(home, 'update-ref', '-m', proven.PROVEN_REFLOG, 'refs/heads/good', 'HEAD')
    few_files(home, world / 'origin.git')
    return world


def few_files(*repos):
    """Every test copies these: one pack each, no folder per object."""
    for repo in repos:
        git(repo, '-c', 'repack.writeBitmaps=false', 'repack', '-adq')


def publish_env(when, person=None):
    """git's author and committer variables for `person` (default: the publish identity, never a literal here)."""
    name, email = (person or checks.IDENTITY).removesuffix('>').split(' <')
    stamp = f'{int(when.timestamp())} +0000'
    return {**os.environ, 'GIT_AUTHOR_NAME': name, 'GIT_AUTHOR_EMAIL': email, 'GIT_AUTHOR_DATE': stamp,
            'GIT_COMMITTER_NAME': name, 'GIT_COMMITTER_EMAIL': email, 'GIT_COMMITTER_DATE': stamp}


def build_published(root, fresh):
    """The fresh world after one publish made by hand (plumbing, not the code under test)."""
    w = copy_world(fresh, root)
    good = git(w.home, 'rev-parse', 'refs/heads/good')
    tree, _ = checks.build_tree(w.home, good)
    first = git(w.home, '-c', 'commit.gpgsign=false', 'commit-tree', tree, '-F', '-', env=publish_env(EARLIER),
                stdin=checks.publish_message(EARLIER, good).encode('utf-8'))
    git(w.home, 'push', '-q', str(w.shared), f'{first}:refs/heads/main')  # j214: the public repo holds main only
    git(w.home, 'update-ref', publish.SHARED_REF, first)
    few_files(w.home, w.shared)
    return w.root


def copy_world(source, parent):
    target = parent / 'world'
    shutil.copytree(source, target)
    w = SimpleNamespace(root=target, home=target / 'home', origin=target / 'origin.git', shared=target / 'shared.git')
    config_file = w.home / '.git' / 'config'
    text = config_file.read_text(encoding='utf-8')
    old, new = (str(folder).replace(chr(92), chr(92) * 2) for folder in (source, target))  # as git writes a path
    assert text.count(old) == 2, text  # origin's URL and the shared one
    config_file.write_text(text.replace(old, new), encoding='utf-8', newline='\n')
    return w


@pytest.fixture(scope='session')
def templates(tmp_path_factory):
    root = tmp_path_factory.mktemp('publish-template')
    patch = pytest.MonkeyPatch()  # session scope: env set by hand, the autouse fixture is per test
    isolate(patch, root / 'env')
    try:
        fresh = build_fresh(root / 'fresh')
        published = build_published(root / 'published', fresh)
    finally:
        patch.undo()
    return SimpleNamespace(fresh=fresh, published=published)


@pytest.fixture
def fresh(templates, tmp_path):
    return copy_world(templates.fresh, tmp_path)


@pytest.fixture
def world(templates, tmp_path):
    return copy_world(templates.published, tmp_path)


def run_whole(w, *, apply=False, canary=True, allow_binary=(), new_top=(), now=NOW, audit=False, good_now=None):
    return publish.run(w.home, ENV, apply=apply, audit=audit, canary=canary, allow_binary=list(allow_binary),
                       new_top=list(new_top), now=now, good_now=good_now)


def run(w, **how):
    """run_whole without its line of loaded names (one test reads that)."""
    code, lines = run_whole(w, **how)
    return code, [line for line in lines if not line.startswith('Private names: ')]


def heads(w):
    return helpers.refs_held(w.shared)


def state(w):
    """What a refused publish must leave as it was: the shared repo's refs and the home repo's copy of its main."""
    return heads(w), helpers.refs_held(w.home / '.git').get(publish.SHARED_REF, '')


def tip(w):
    return heads(w)['refs/heads/main']


def fail_lines(lines, label):
    return [line for line in lines if line.startswith(f'{label} FAIL ')]


def network_calls(monkeypatch):
    calls = []
    real = process.run_bounded

    def spy(args, **kwargs):
        calls.append(list(args))
        return real(args, **kwargs)
    monkeypatch.setattr(process, 'run_bounded', spy)
    return calls


def pushes(calls):
    return [call for call in calls if 'push' in call]


def is_role_check(args):
    return len(args) == 7 and Path(args[1]).name == 'sessions.py' and list(args[2:5]) == ['role', 'check', 'publish']


def fake_role_check(monkeypatch, result):
    """`sessions.py role check publish` answered by `result` (a process.Ran, or None = did not run); other programs
    run as before. Returns its calls: (args, keyword arguments)."""
    calls = []
    real = process.run_bounded

    def runner(args, **kwargs):
        if is_role_check(args):
            calls.append((list(args), kwargs))
            return result
        return real(args, **kwargs)
    monkeypatch.setattr(process, 'run_bounded', runner)
    return calls


@pytest.fixture(autouse=True)
def role_allowed(monkeypatch):
    """Every test: the role check faked, allowed (never a real sessions.py run)."""
    return fake_role_check(monkeypatch, process.Ran(0, '', ''))


def test_plan_default_pushes_nothing(world, monkeypatch):
    calls = network_calls(monkeypatch)
    shared_tip = tip(world)
    advance(world, BENIGN)
    before = state(world)
    code, lines = run(world)
    assert code == 0, lines
    assert lines[0] == f'Publish plan: 1 added, 0 changed, 0 removed vs published {shared_tip}'
    assert '  added skills/x/skill/new.md' in lines
    assert 'Message: Publish 2026-11-27 09:30Z' in lines
    assert [line for line in lines if line.startswith('C')] == [f'{label} pass' for label in LABELS], lines
    assert lines[-1].startswith('Apply: python "'), lines
    assert state(world) == before
    assert pushes(calls) == []


@pytest.mark.parametrize('listed', ['the names', 'only an allowed phrase', None])
def test_publish_and_its_audit_say_how_many_names_they_look_for(world, listed):
    """One of two lists lost showed nowhere: the check ran with fewer names and passed."""
    advance(world, BENIGN)
    if listed != 'the names':
        (world.home / pack.PRIVATE_NAMES).unlink()
    if listed == 'only an allowed phrase':
        (world.home / pack.PRIVATE_NAMES).write_text('# none\n-an allowed phrase\n', encoding='utf-8')
    before = state(world)
    code, lines = run_whole(world, apply=True)
    audit_code, audited = run_whole(world, audit=True)
    assert lines[0] == audited[0]
    assert not any(name in '\n'.join([*lines, *audited]) for name in ('frobmorten', 'quaxley'))
    if listed == 'the names':
        assert code == 0 and lines[0] == 'Private names: 2 loaded from 1 list', lines
        return
    assert lines[0].startswith('WARNING: private names: 0 loaded'), lines
    assert (code, audit_code) == (1, 1) and state(world) == before, lines
    assert 'C2 FAIL no private-names list' in '\n'.join(lines), lines


def test_an_unreadable_list_in_sinters_folder_refuses(world):
    """It read as no list, so publish looked for none of its names."""
    (world.home / pack.PRIVATE_NAMES).unlink()
    (world.home / pack.PRIVATE_NAMES).mkdir()
    before = state(world)
    code, lines = run_whole(world, apply=True)
    assert code == 1 and pack.PRIVATE_NAMES in lines[0] and 'unreadable' in lines[0] and state(world) == before, lines


def test_nothing_new(world):
    shared_tip = tip(world)
    before = state(world)
    good = git(world.home, 'rev-parse', 'refs/heads/good')  # the published source: not newer
    assert run(world, apply=True) == (0, [publish.NOT_NEWER.format(label='soaked good', good=good, source=good)])
    advance(world, {'docs/plan.md': 'a changed owner plan\n'})  # publish-ignored: still nothing new
    assert run(world, apply=True) == (0, [f'Publish: nothing new (public repo at {shared_tip})'])
    assert state(world) == before


def test_first_publish_one_root_commit_main_only(fresh):
    git(fresh.shared, 'symbolic-ref', 'HEAD', 'refs/heads/trunk')  # a host that chose another default branch
    good = git(fresh.home, 'rev-parse', 'refs/heads/good')
    code, lines = run(fresh, apply=True)
    assert code == 0, lines
    found = heads(fresh)
    new = found['refs/heads/main']
    assert set(found) == {'refs/heads/main'}, found  # j214 D3: no good; HEAD names trunk, unborn: not listed
    assert git(fresh.shared, 'rev-list', '--parents', new) == new  # one commit, no parent
    assert git(fresh.home, 'rev-parse', publish.SHARED_REF) == new
    assert lines[0] == 'Publish plan: 7 added, 0 changed, 0 removed vs published none'
    assert {'  docs: 1 files', '  skills: 1 files', '  README.md: 1 files'} <= set(lines), lines
    assert f'Publish: {new} from good {good[:7]} (7 added, 0 changed, 0 removed). Check: pass' in lines
    assert lines[-1] == "Set the default branch to main in the repository's settings."
    published = git(fresh.shared, 'ls-tree', '-r', '--name-only', new).splitlines()
    assert 'docs/linux-team-sandbox.md' in published and 'docs/plan.md' not in published


def test_apply_pushes_one_refspec_main(world, monkeypatch):
    url, some = str(world.shared), 'a' * 40
    args = publish.push_args(url, some)
    assert args[:2] == ['git', 'push'] and '--atomic' in args
    assert args[-2:] == [url, f'{some}:refs/heads/main'] and not [arg for arg in args if 'good' in arg]
    assert not {'--force', '-f', '--force-with-lease', '--all', '--tags', '--mirror', '--delete', '--prune'} & set(args)
    assert not [arg for arg in args if arg.startswith('+')]
    calls = network_calls(monkeypatch)
    old = tip(world)
    good = advance(world, {**BENIGN, 'sinter.py': 'print("kit two")\n'}, remove=['README.md'])
    code, lines = run(world, apply=True)
    assert code == 0, lines
    new = tip(world)
    assert set(heads(world)) == {'HEAD', 'refs/heads/main'}
    assert git(world.shared, 'rev-parse', f'{new}^') == old  # fast-forward: the old tip is its parent
    assert git(world.home, 'rev-parse', publish.SHARED_REF) == new
    assert pushes(calls) == [publish.push_args(url, new)]
    assert {'  added skills/x/skill/new.md', '  changed sinter.py', '  removed README.md'} <= set(lines), lines
    assert lines[-1] == f'Publish: {new} from good {good[:7]} (1 added, 1 changed, 1 removed). Check: pass'
    assert not [line for line in lines if line.startswith('Apply:')]


def test_push_if_clean_refuses_with_reasons(world, monkeypatch):
    calls = network_calls(monkeypatch)
    with pytest.raises(Refusal):
        publish._push_if_clean(['C2 x: name'], str(world.shared), 'a' * 40, repo=world.home, target=publish.PUBLIC_REPO)
    assert calls == []


FAILING = {
    'C2': ({'skills/x/skill/new.md': 'a note on frobmorten\n'}, None),
    'C3': ({'skills/x/skill/conf.txt': f'token = {KEY}\n'}, None),
    'C1b': ({'extras/thing.md': 'thing\n'}, None),
    'C1': (BENIGN, 'tree_matches'),
    'C5': (BENIGN, 'identity_exact'),
    'C6': (BENIGN, 'reach_only_publish'),
}


@pytest.mark.parametrize('label', list(FAILING))
def test_apply_with_failing_check_pushes_nothing(world, monkeypatch, label):
    files, patched = FAILING[label]
    if patched:
        monkeypatch.setattr(checks, patched, lambda *args, **kwargs: [f'{label} forced: a stand-in failure'])
    advance(world, files)
    before = state(world)
    code, lines = run(world, apply=True)
    assert code == 1, lines
    assert fail_lines(lines, label), lines
    assert not [line for line in lines if line.endswith('Check: pass')], lines
    assert state(world) == before


@pytest.mark.parametrize('kind', ['url', 'pushurl'])
def test_remote_with_shared_url_refused(world, monkeypatch, kind):
    git(world.home, 'config', '--local', 'sinter.sharedUrl', 'https://x/y')
    if kind == 'url':
        git(world.home, 'remote', 'add', 'mirror', 'https://X/Y.git')
    else:
        git(world.home, 'remote', 'add', 'mirror', 'https://elsewhere.invalid/other')
        git(world.home, 'remote', 'set-url', '--push', 'mirror', 'https://X/Y.git')
    advance(world, BENIGN)
    calls = network_calls(monkeypatch)
    before = state(world)
    code, lines = run(world, apply=True)
    assert code == 1 and len(lines) == 1 and lines[0].startswith("Refused: remote mirror has the public repo's URL"), lines
    assert calls == [] and state(world) == before


def test_missing_url_refused(world, monkeypatch):
    git(world.home, 'config', '--local', '--unset', 'sinter.sharedUrl')
    advance(world, BENIGN)
    calls = network_calls(monkeypatch)
    before = state(world)
    assert run(world, apply=True) == (1, ["Set the public repo's URL first: git config --local sinter.sharedUrl <url>"])
    assert calls == [] and state(world) == before


@pytest.mark.parametrize('case', ['missing', 'timed out'])
def test_ls_remote_failure_refused(world, monkeypatch, tmp_path, case):
    advance(world, BENIGN)
    before = state(world)
    if case == 'missing':
        git(world.home, 'config', '--local', 'sinter.sharedUrl', str(tmp_path / 'nowhere.git'))
    else:
        monkeypatch.setattr(process, 'run_bounded', lambda args, **kwargs: None)
    code, lines = run(world, apply=True)
    assert code == 1 and len(lines) == 1 and 'ls-remote' in lines[0], lines
    assert state(world) == before


def test_c4_reflog_not_proven(world, monkeypatch):
    advance(world, BENIGN)
    moved = commit(world.home, {'skills/x/skill/two.md': 'two\n'})
    git(world.home, 'update-ref', '-m', 'moved by hand', 'refs/heads/good', moved)
    fake_good_now_check(monkeypatch, process.Ran(0, 'OK\n', ''))  # local good itself: C4 reads its reflog
    before = state(world)
    code, lines = run(world, apply=True, good_now='d7')
    assert code == 1 and fail_lines(lines, 'C4'), lines
    assert state(world) == before


def test_c4_good_not_ancestor(world):
    git(world.home, 'checkout', '-q', '-b', 'side')
    side = commit(world.home, {'skills/x/skill/side.md': 'side\n'})
    git(world.home, 'checkout', '-q', 'main')
    git(world.home, 'update-ref', '-m', proven.PROVEN_REFLOG, 'refs/heads/good', side)
    before = state(world)
    code, lines = run(world, apply=True)
    assert code == 1 and fail_lines(lines, 'C4'), lines
    assert state(world) == before


def test_naive_now_refused(world, monkeypatch):
    advance(world, BENIGN)
    calls = network_calls(monkeypatch)
    before = state(world)
    code, lines = run(world, apply=True, now=datetime(2026, 11, 27, 9, 30))
    assert code == 1 and len(lines) == 1 and 'aware' in lines[0], lines
    assert calls == [] and state(world) == before


def test_message_time_is_utc_of_commit_epoch(world):
    advance(world, BENIGN)
    local = datetime(2026, 11, 28, 1, 15, 40, tzinfo=timezone(timedelta(hours=5)))
    code, lines = run(world, apply=True, now=local)
    assert code == 0, lines
    epoch = int(local.timestamp())
    raw = git(world.shared, 'cat-file', 'commit', 'refs/heads/main')
    head, _, message = raw.partition('\n\n')
    assert f'author {checks.IDENTITY} {epoch} +0000' in head.splitlines()
    assert f'committer {checks.IDENTITY} {epoch} +0000' in head.splitlines()
    stamp = datetime.fromtimestamp(epoch, timezone.utc).strftime('%Y-%m-%d %H:%M')
    assert stamp == '2026-11-27 20:15'
    assert message.splitlines()[0] == f'Publish {stamp}Z'
    assert f'Message: Publish {stamp}Z' in lines


def test_odd_paths_publish_exactly(world):
    odd = ['skills/x/skill/with space.md', 'skills/x/skill/' + chr(0xFC) + '.md', 'skills/x/skill/-dash.md']
    good = advance(world, {path: 'odd\n' for path in odd})
    code, lines = run(world, apply=True)
    assert code == 0, lines
    assert {f'  added {path}' for path in odd} <= set(lines), lines

    def listed(repo, treeish):
        return [path for path in git(repo, 'ls-tree', '-r', '-z', '--name-only', treeish).split(chr(0)) if path]
    published = listed(world.shared, 'refs/heads/main')
    assert set(odd) <= set(published)
    assert published == [path for path in listed(world.home, good) if path != 'docs/plan.md']


def test_good_read_once(world, monkeypatch):
    fake_good_now_check(monkeypatch, process.Ran(0, 'OK\n', ''))  # local good is the hash published
    first = advance(world, {'skills/x/skill/first.md': 'first\n'})
    later = commit(world.home, {'skills/x/skill/later.md': 'later\n'})  # main only: good stays at first
    calls, moved = [], []
    real = checks.run_git

    def resolves():
        return [args for args in calls if 'reflog' not in args and any('refs/heads/good' in part for part in args)]

    def spy(repo, *args, **kwargs):
        out = real(repo, *args, **kwargs)
        calls.append(args)
        if resolves() and not moved:  # good moves just after publish first reads it
            git(world.home, 'update-ref', '-m', proven.PROVEN_REFLOG, 'refs/heads/good', later, first)
            moved.append(later)
        return out
    monkeypatch.setattr(checks, 'run_git', spy)
    before = state(world)
    code, lines = run(world, apply=True, good_now='d7')
    assert len(resolves()) == 1, resolves()
    assert code == 1 and fail_lines(lines, 'C4'), lines  # the move is seen: newest reflog entry is not the hash read
    assert '  added skills/x/skill/first.md' in lines and not [line for line in lines if 'later.md' in line], lines
    assert state(world) == before


def test_failed_push_leaves_ref(world):
    hook = world.shared / 'hooks' / 'pre-receive'
    hook.parent.mkdir(exist_ok=True)
    hook.write_text('#!/bin/sh\necho refused by the fixture >&2\nexit 1\n', encoding='utf-8', newline='\n')
    hook.chmod(0o755)
    advance(world, BENIGN)
    before = state(world)
    code, lines = run(world, apply=True)
    assert code == 1, lines
    assert lines[-1].startswith('Publish: push failed, nothing published: '), lines
    assert 'refused by the fixture' in lines[-1], lines
    assert state(world) == before


def test_plan_prints_apply_line_never_git_push(world, monkeypatch):
    calls = network_calls(monkeypatch)
    advance(world, {'extras/a.md': 'extra\n', 'skills/x/skill/pic.bin': bytes(range(256))})
    before = state(world)
    code, lines = run(world, allow_binary=['skills/x/skill/pic.bin'], new_top=['extras'])
    assert code == 0, lines
    sinter_py = (world.home / 'sinter.py').resolve().as_posix()
    assert lines[-1] == (f'Apply: python "{sinter_py}" publish --apply --allow-binary skills/x/skill/pic.bin '
                         '--new-top extras')
    assert 'git push' not in ' '.join(lines)
    assert pushes(calls) == [] and state(world) == before


def test_audit_with_apply_refused(world, monkeypatch):
    calls = network_calls(monkeypatch)
    code, lines = run(world, apply=True, audit=True)
    assert code == 1 and len(lines) == 1, lines
    assert calls == []


def audit_lines(w):
    code, lines = run(w, audit=True)
    return code, [line for line in lines if line.startswith('Audit ')], lines


def test_audit_finds_name_added_later(world):
    first = tip(world)
    advance(world, {'skills/x/skill/note.md': 'a zorptang note\n'})
    assert run(world, apply=True)[0] == 0
    second = tip(world)
    advance(world, remove=['skills/x/skill/note.md'])
    assert run(world, apply=True)[0] == 0
    third = tip(world)
    assert len({first, second, third}) == 3
    assert audit_lines(world)[:2] == (0, [f'Audit {first}: pass', f'Audit {second}: pass', f'Audit {third}: pass'])
    with (world.home / pack.PRIVATE_NAMES).open('a', encoding='utf-8') as names:
        names.write('zorptang\n')  # a name added after the publishes: only the middle commit's tree holds it
    code, audit, lines = audit_lines(world)
    assert code == 1, lines
    assert [line.split(': ')[0] for line in audit] == [f'Audit {first}', f'Audit {second}', f'Audit {third}']
    assert audit[0].endswith(': pass') and audit[2].endswith(': pass'), audit
    assert audit[1].startswith(f'Audit {second}: FAIL C2 skills/x/skill/note.md'), audit
    assert 'zorptang' not in '\n'.join(lines)  # reasons masked


def test_audit_finds_key_in_history(world):
    first = tip(world)
    git(world.shared, 'config', 'gc.auto', '0')
    leaked = git(world.home, 'commit-tree', git(world.home, 'rev-parse', f'{first}^{{tree}}'), '-p', first, '-m',
                 f'note {KEY}')
    git(world.home, 'push', '-q', str(world.shared), f'{leaked}:refs/heads/main')
    code, audit, lines = audit_lines(world)
    assert code == 1 and audit[0] == f'Audit {first}: pass', lines
    assert audit[1].startswith(f'Audit {leaked}: FAIL ') and 'C3 message:1: ' in audit[1], lines
    assert KEY not in '\n'.join(lines), lines


def test_audit_writes_nothing(world, monkeypatch):
    calls = network_calls(monkeypatch)
    shared_tip = tip(world)
    git(world.home, 'update-ref', '-d', publish.SHARED_REF)  # the one ref an audit may write
    advance(world, BENIGN)  # home moves on: its refs, index and work tree must stay as they are

    def snapshot():
        refs = [line for line in git(world.home, 'for-each-ref').splitlines() if publish.SHARED_REF not in line]
        return refs, git(world.home, 'status', '--porcelain'), git(world.home, 'reflog', 'show', 'refs/heads/good'), \
            heads(world)

    before = snapshot()
    code, audit, lines = audit_lines(world)
    assert (code, audit) == (0, [f'Audit {shared_tip}: pass']), lines
    assert snapshot() == before
    assert git(world.home, 'rev-parse', publish.SHARED_REF) == shared_tip
    assert pushes(calls) == [] and all(call[1] in ('ls-remote', '-c') for call in calls), calls
    assert audit_lines(world)[:2] == (0, [f'Audit {shared_tip}: pass'])  # again: SHARED_REF unchanged
    assert git(world.home, 'rev-parse', publish.SHARED_REF) == shared_tip


@pytest.mark.parametrize('case', ['extra branch', 'extra tag', 'good'])
def test_audit_flags_extra_ref(world, case):
    old = tip(world)
    if case == 'good':  # j214: main only; good at main is an unexpected ref too
        git(world.shared, 'update-ref', 'refs/heads/good', old)
    elif case == 'extra branch':
        git(world.shared, 'update-ref', 'refs/heads/side', old)
    else:
        git(world.shared, 'update-ref', 'refs/tags/v1', old)
    code, audit, lines = audit_lines(world)
    assert code == 1, lines
    refs = [line for line in audit if line.startswith('Audit refs: FAIL ')]
    assert len(refs) == 1 and all(line.startswith('Audit ') for line in audit), audit
    assert [line for line in audit if ': pass' in line], audit  # commits still reported


def test_audit_empty_shared(fresh):
    assert run(fresh, audit=True) == (0, ['Audit: the public repo has no main: nothing to audit'])
    assert heads(fresh) == {}


@pytest.mark.parametrize('case', ['good without main', 'branch only'])
def test_audit_refs_without_main_fail(world, case):
    first = tip(world)
    git(world.home, 'update-ref', '-d', publish.SHARED_REF)  # as if home never fetched
    git(world.shared, 'update-ref', 'refs/heads/side' if case == 'branch only' else 'refs/heads/good', first)
    git(world.shared, 'update-ref', '-d', 'refs/heads/main')
    code, lines = run(world, audit=True)
    assert code == 1 and [line for line in lines if line.startswith('Audit refs: FAIL ')], lines
    assert not [line for line in lines if ': pass' in line], lines


def test_audit_flags_commit_not_made_by_publish(world):
    first = tip(world)
    other = git(world.home, 'commit-tree', git(world.home, 'rev-parse', f'{first}^{{tree}}'), '-p', first, '-m', 'hand')
    git(world.home, 'push', '-q', str(world.shared), f'{other}:refs/heads/main')
    code, audit, lines = audit_lines(world)
    assert code == 1 and audit[0] == f'Audit {first}: pass', lines
    assert audit[1].startswith(f'Audit {other}: FAIL C5 '), audit


def good_tree(w):
    return checks.build_tree(w.home, git(w.home, 'rev-parse', 'refs/heads/good'))[0]


def tree_with(w, tree, files):
    """`tree` plus top-level files {name: text}, by plumbing (hash-object, mktree)."""
    listing = git(w.home, 'ls-tree', tree).splitlines()
    for name, text in files.items():
        blob = git(w.home, 'hash-object', '-w', '--stdin', stdin=text.encode('utf-8'))
        listing.append(f'100644 blob {blob}{chr(9)}{name}')
    return git(w.home, 'mktree', stdin=(chr(10).join(listing) + chr(10)).encode('utf-8'))


def rebuilt_chain(w, trees):
    """Commits shaped as j489's rebuilt history (publish identity at +0100, no Published-from line), one per tree,
    pushed as the public main. Plumbing, not the code under test."""
    chain: list[str] = []
    for index, tree in enumerate(trees):
        when = EARLIER + timedelta(minutes=index)
        env = publish_env(when)
        env['GIT_AUTHOR_DATE'] = env['GIT_COMMITTER_DATE'] = f'{int(when.timestamp())} +0100'
        chain.append(git(w.home, '-c', 'commit.gpgsign=false', 'commit-tree', tree,
                         *(['-p', chain[-1]] if chain else []), '-m', f'rebuilt history {index}', env=env))
    git(w.home, 'push', '-q', str(w.shared), f'{chain[-1]}:refs/heads/main')
    return chain


def pin_rebuilt(monkeypatch, chain, fixture_blobs=()):
    monkeypatch.setattr(checks, 'REBUILT_TIP', chain[-1])
    monkeypatch.setattr(checks, 'REBUILT_FIXTURE_BLOBS', frozenset(fixture_blobs))


def test_audit_rebuilt_commits_pass_without_c5(fresh, monkeypatch):
    """j214 D2: commits at or before REBUILT_TIP were not made by publish; the audit waives C5 for them."""
    chain = rebuilt_chain(fresh, [good_tree(fresh)] * 2)
    pin_rebuilt(monkeypatch, chain)
    code, audit, lines = audit_lines(fresh)
    assert (code, audit) == (0, [f'Audit {commit}: pass' for commit in chain]), lines


def test_audit_key_at_fixture_blob_in_rebuilt_commit_is_a_note(fresh, monkeypatch):
    """j214 D2: a key in a REBUILT_FIXTURE_BLOBS blob (j489's reviewed C3 accepts) of a rebuilt commit -> a note line,
    exit unaffected, key masked."""
    tree = tree_with(fresh, good_tree(fresh), {'fixture.txt': 'sample ' + KEY + chr(10)})
    chain = rebuilt_chain(fresh, [tree])
    pin_rebuilt(monkeypatch, chain, [git(fresh.home, 'rev-parse', f'{tree}:fixture.txt')])
    code, lines = run(fresh, audit=True)
    assert code == 0 and len(lines) == 2 and lines[0] == f'Audit {chain[0]}: pass', lines
    assert lines[1].startswith(f'Audit {chain[0]}: note C3 fixture.txt:1: '), lines
    assert lines[1].endswith(' (a reviewed j489 fixture blob)') and KEY not in chr(10).join(lines), lines


def test_audit_key_elsewhere_in_rebuilt_commit_fails_c3(fresh, monkeypatch):
    """j214 D2: only the listed fixture blobs become notes; a key in any other blob of a rebuilt commit fails C3."""
    tree = tree_with(fresh, good_tree(fresh), {'fixture.txt': 'sample ' + KEY + chr(10),
                                               'other.txt': 'leaked ' + KEY + chr(10)})
    chain = rebuilt_chain(fresh, [tree])
    pin_rebuilt(monkeypatch, chain, [git(fresh.home, 'rev-parse', f'{tree}:fixture.txt')])
    code, audit, lines = audit_lines(fresh)
    assert code == 1 and audit[0].startswith(f'Audit {chain[0]}: FAIL C3 other.txt:1: '), lines
    assert 'fixture.txt' not in audit[0] and KEY not in chr(10).join(lines), lines


def test_audit_a_hand_made_commit_past_the_pin_fails_c5(fresh, monkeypatch):
    """j214 final M3: the C5 waiver covers the rebuilt commits only, never a commit on top of them."""
    chain = rebuilt_chain(fresh, [good_tree(fresh)] * 2)
    pin_rebuilt(monkeypatch, chain)
    other = git(fresh.home, 'commit-tree', good_tree(fresh), '-p', chain[-1], '-m', 'hand')
    git(fresh.home, 'push', '-q', str(fresh.shared), f'{other}:refs/heads/main')
    code, audit, lines = audit_lines(fresh)
    assert code == 1 and audit[:2] == [f'Audit {commit}: pass' for commit in chain], lines
    assert audit[2].startswith(f'Audit {other}: FAIL C5 '), audit


def test_audit_fixture_blob_in_a_publish_commit_past_the_pin_fails_c3(fresh, monkeypatch):
    """j214 final M3: a REBUILT_FIXTURE_BLOBS blob is a note only inside a rebuilt commit; in a publish commit on top
    of the pin it fails C3."""
    tree = tree_with(fresh, good_tree(fresh), {'fixture.txt': 'sample ' + KEY + chr(10)})
    chain = rebuilt_chain(fresh, [good_tree(fresh)])
    pin_rebuilt(monkeypatch, chain, [git(fresh.home, 'rev-parse', f'{tree}:fixture.txt')])
    good = git(fresh.home, 'rev-parse', 'refs/heads/good')
    when = EARLIER + timedelta(hours=1)
    top = git(fresh.home, '-c', 'commit.gpgsign=false', 'commit-tree', tree, '-p', chain[-1], '-F', '-',
              env=publish_env(when), stdin=checks.publish_message(when, good).encode('utf-8'))
    git(fresh.home, 'push', '-q', str(fresh.shared), f'{top}:refs/heads/main')
    code, audit, lines = audit_lines(fresh)
    assert code == 1 and audit[0] == f'Audit {chain[0]}: pass', lines
    assert audit[1].startswith(f'Audit {top}: FAIL C3 fixture.txt:1: ') and 'C5' not in audit[1], lines
    assert not [line for line in lines if ': note ' in line] and KEY not in chr(10).join(lines), lines


def test_audit_rebuilt_commit_with_another_identity_or_header_fails_c5(fresh, monkeypatch):
    """j214 final M6: a rebuilt commit's author and committer are IDENTITY (any time zone) and it has no header beyond
    tree, parent, author, committer."""
    tree = good_tree(fresh)
    stamp = f'{int(EARLIER.timestamp())} +0100'

    def raw_commit(parent, person, extra=()):
        lines = [f'tree {tree}', *([f'parent {parent}'] if parent else []), f'author {person} {stamp}',
                 f'committer {person} {stamp}', *extra]
        return git(fresh.home, 'hash-object', '-t', 'commit', '-w', '--stdin',
                   stdin=(chr(10).join(lines) + chr(10) + chr(10) + 'rebuilt' + chr(10)).encode('utf-8'))
    first = raw_commit(None, checks.IDENTITY)
    second = raw_commit(first, 'Other Person <other@example.invalid>')
    third = raw_commit(second, checks.IDENTITY, ['encoding ISO-8859-1'])
    git(fresh.home, 'push', '-q', str(fresh.shared), f'{third}:refs/heads/main')
    pin_rebuilt(monkeypatch, [first, second, third])
    code, audit, lines = audit_lines(fresh)
    failed = 'FAIL C5 rebuilt commit: unexpected identity or header'
    assert (code, audit) == (1, [f'Audit {first}: pass', f'Audit {second}: {failed}', f'Audit {third}: {failed}']), lines


def test_apply_onto_rebuilt_chain_is_refused(fresh, monkeypatch):
    """j741 D2: the rebuilt tip (REBUILT_TIP) names no Published-from source, so no soaked good can be shown newer
    than what it holds: refused, nothing pushed (was j214 D2-D4: one publish commit on it)."""
    chain = rebuilt_chain(fresh, [good_tree(fresh)] * 2)
    pin_rebuilt(monkeypatch, chain)
    advance(fresh, BENIGN)
    code, lines = run(fresh, apply=True)
    assert code == 1 and len(lines) == 1 and 'is the rebuilt tip' in lines[0], lines
    assert heads(fresh)['refs/heads/main'] == chain[-1]


SHARED_WORDS = ('shared repo', 'shared tip')
REPO_PATH_TEXT = {publish.SHARED_REPO,  # `--repo` path text keeps its words (j214 D8)
                  'the shared tip names no source: the whole config counts as changed'}


def string_literals(path):
    """Every string literal of a module (f-string parts included) but docstrings and other bare string statements."""
    tree = ast.parse(path.read_text(encoding='utf-8'))
    bare = {id(node.value) for node in ast.walk(tree)
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)}
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in bare]


def says_shared(text):
    return any(word in text.lower() for word in SHARED_WORDS)


def test_sinter_path_text_says_public_repo():
    """j214 D8: strangers read Sinter's publish text: `public repo`, `published tip`; `shared repo` is `--repo` text."""
    found = [(name, text) for name in ('publish.py', 'publish_checks.py', 'publish_repo.py')
             for text in string_literals(ROOT / 'sinterlib' / name) if says_shared(text) and text not in REPO_PATH_TEXT]
    assert found == []
    installer = helpers.installer()
    commands = next(action for action in installer.build_parser(**helpers.installer_kwargs(ROOT))._actions
                    if isinstance(action, argparse._SubParsersAction))
    summary = [action.help for action in commands._choices_actions if action.dest == 'publish']
    flags = [action.help or '' for action in commands.choices['publish']._actions
             if not {'--repo', '--config-changed'} & set(action.option_strings)]
    usage = installer.__doc__.partition('python sinter.py publish [')[2].partition('python sinter.py publish --repo')[0]
    assert len(summary) == 1 and usage and [text for text in [*summary, *flags, usage] if says_shared(text)] == []


def test_audit_missing_url_refused(world):
    git(world.home, 'config', '--local', '--unset-all', 'sinter.sharedUrl')
    assert run(world, audit=True) == (1, [publish.NO_URL])


def test_cli_publish_wired(tmp_path):
    world = helpers.World(tmp_path)
    shutil.copyfile(ROOT / '.gitattributes', world.sinter / '.gitattributes')
    world.sinter_file('.gitignore', 'private-names.local.txt\nmachine.local.json\n')
    world.sinter_file(pack.PRIVATE_NAMES, NAMES_FILE)
    shared = tmp_path / 'shared.git'
    git(tmp_path, 'init', '-q', '--bare', '-b', 'main', str(shared))
    git(world.sinter, 'init', '-q', '-b', 'main')
    commit(world.sinter, message='one')
    git(world.sinter, 'update-ref', '-m', proven.PROVEN_REFLOG, 'refs/heads/good', 'HEAD')
    git(world.sinter, 'config', '--local', 'sinter.sharedUrl', str(shared))
    world.live_file('sinter/installed.json', json.dumps({'machine': 'home'}))
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({'base': 'home', 'canary': True}))
    code, out = world.run('publish')
    assert code == 0 and 'Publish plan: ' in out and 'Apply: python "' in out, out
    (world.sinter / config.LOCAL_LIST_DEFAULT).unlink()  # no longer the canary
    code, out = world.run('publish')
    assert code == 1 and 'C4 FAIL ' in out, out
    assert git(world.sinter, 'ls-remote', str(shared)) == ''


def test_host_name_is_the_invented_one(world):
    """T3-M5: the real host name never meets fixture words (and never shows in a failure)."""
    terms = publish._terms(world.home, ENV, str(world.shared), [], sinter_path=True)
    redirected = socket.gethostname() == HOST and ('host name', HOST) in terms
    assert redirected


def publish_commit_by_hand(w, when, parent=None):
    """A commit shaped as publish makes it (identity, message), made by plumbing: not the code under test."""
    good = git(w.home, 'rev-parse', 'refs/heads/good')
    tree, _ = checks.build_tree(w.home, good)
    return git(w.home, '-c', 'commit.gpgsign=false', 'commit-tree', tree, *(['-p', parent] if parent else []),
               '-F', '-', env=publish_env(when), stdin=checks.publish_message(when, good).encode('utf-8'))


def test_failure_after_first_push_names_the_publish(fresh, monkeypatch):
    """I2: the push is done and permanent; a failed read-back must not read as nothing happened."""
    calls = []
    real = process.run_bounded

    def spy(args, **kwargs):
        calls.append(list(args))
        return None if 'ls-remote' in args and pushes(calls) else real(args, **kwargs)
    monkeypatch.setattr(process, 'run_bounded', spy)
    code, lines = run(fresh, apply=True)
    new = heads(fresh)['refs/heads/main']
    assert code == 1, lines
    assert [line for line in lines if line.startswith(f'Publish: {new} from good ')], lines
    assert lines[-1] == (f'Published {new}; the check after it failed: git ls-remote did not run or did not '
                         f'finish within {publish.LS_REMOTE_SECONDS} s.'), lines


def test_update_ref_failure_after_push_names_the_publish(world, monkeypatch):
    """T3-M4 with I2: the push landed, the home copy of shared main did not move."""
    old = tip(world)
    advance(world, BENIGN)
    real = checks.run_git

    def spy(repo, *args, **kwargs):
        if args[:1] == ('update-ref',):
            raise Refusal('git update-ref failed: a stand-in failure')
        return real(repo, *args, **kwargs)
    monkeypatch.setattr(checks, 'run_git', spy)
    code, lines = run(world, apply=True)
    new = tip(world)
    assert code == 1 and new != old, lines
    assert [line for line in lines if line.startswith(f'Publish: {new} from good ')], lines
    assert lines[-1].startswith(f'Published {new}; the check after it failed: {publish.SHARED_REF} was not moved'), lines
    assert git(world.home, 'rev-parse', publish.SHARED_REF) == old


def test_first_publish_refused_when_shared_holds_another_branch(fresh, monkeypatch):
    """I3: a repo made with a README on a default branch not named main is not empty."""
    seed = git(fresh.home, 'commit-tree', 'HEAD^{tree}', '-m', 'readme by the host')  # the fixture identity
    git(fresh.home, 'push', '-q', str(fresh.shared), f'{seed}:refs/heads/trunk')
    git(fresh.shared, 'symbolic-ref', 'HEAD', 'refs/heads/trunk')
    calls = network_calls(monkeypatch)
    before = state(fresh)
    code, lines = run(fresh, apply=True)
    assert (code, lines) == (1, ['Refused: the public repo is not empty (refs/heads/trunk): a first publish needs an '
                                 'empty repo.'])
    assert pushes(calls) == [] and state(fresh) == before


@pytest.mark.parametrize('case', ['plan', 'nothing new', 'apply'])
def test_public_good_branch_refused(world, monkeypatch, case):
    """j214 D3: the public repo holds main only; a good there (left from before) stops every publish before the fetch."""
    git(world.shared, 'update-ref', 'refs/heads/good', tip(world))
    if case != 'nothing new':
        advance(world, BENIGN)
    calls = network_calls(monkeypatch)
    before = state(world)
    code, lines = run(world, apply=case != 'plan')
    assert (code, lines) == (1, ['Refused: the public repo has a good branch; it holds main only: delete it there. '
                                 'Nothing pushed.'])
    assert [call for call in calls if 'ls-remote' not in call] == [] and state(world) == before


def test_first_line_prefers_the_cause():
    """T3-M1: git's first stderr line is often To or From and the URL; the cause comes later."""
    nl = chr(10)
    rejected = ' ! [rejected]        main -> main (fetch first)'
    text = nl.join(['To C:/x/shared.git', rejected, 'error: failed to push some refs', ''])
    assert publish._first_line(text, 1) == rejected.strip()
    text = nl.join(['From C:/x/shared.git', 'fatal: could not read from remote', ''])
    assert publish._first_line(text, 128) == 'fatal: could not read from remote'
    assert publish._first_line(nl.join(['remote: refused by the hook', 'To C:/x']), 1) == 'remote: refused by the hook'
    assert publish._first_line(nl.join(['error: one', 'fatal: two']), 1) == 'error: one'
    assert publish._first_line('plain words' + nl, 1) == 'plain words'
    assert publish._first_line('', 2) == 'exit 2'


def test_shared_main_rewritten_refused_by_fetch_and_ref_kept(world):
    """N5, T3-M3: shared main replaced by a publish commit not descended from the one fetched before: the fetch (no
    plus refspec) refuses, the home copy stays, and the line says how to start over after a recreate."""
    old = tip(world)
    other = publish_commit_by_hand(world, NOW)
    git(world.home, 'push', '-q', '--force', str(world.shared), f'{other}:refs/heads/main')  # j214: main only
    advance(world, BENIGN)
    before = state(world)
    code, lines = run(world, apply=True)
    assert code == 1 and len(lines) == 1 and lines[0].startswith("Refused: git fetch of the public repo's main failed: "), lines
    assert lines[0].endswith(publish.RECREATED), lines
    assert state(world) == before and before[1] == old


def test_foreign_tip_names_the_recreate_step(world):
    """T3-M3: a foreign tip on shared is permanent; the way out is a recreated repo and a dropped home copy."""
    old = tip(world)
    foreign = git(world.home, 'commit-tree', f'{old}^{{tree}}', '-p', old, '-m', 'written by hand')
    git(world.home, 'push', '-q', str(world.shared), f'{foreign}:refs/heads/main')
    code, lines = run(world, apply=True)
    assert code == 1 and publish.RECREATED in lines, lines
    assert publish.RECREATED == f'After the public repo is recreated: git update-ref -d {publish.SHARED_REF}'


@pytest.mark.parametrize('name', ['origin', 'blank'])
def test_shared_url_naming_a_remote_refused(world, monkeypatch, name):
    """T3-M6: git takes a remote name for that remote: publish and audit would read or push there."""
    if name == 'blank':  # a remote with no URL at all
        git(world.home, 'config', '--local', 'remote.blank.fetch', '+refs/heads/*:refs/remotes/blank/*')
    git(world.home, 'config', '--local', 'sinter.sharedUrl', name)
    advance(world, BENIGN)
    calls = network_calls(monkeypatch)
    before = state(world)
    for audit in (False, True):
        code, lines = run(world, apply=not audit, audit=audit)
        assert code == 1 and lines == [f'Refused: sinter.sharedUrl is "{name}", the name of a remote here: set the '
                                       'URL itself.'], lines
    assert calls == [] and state(world) == before


def test_no_shared_main_but_home_copy_refused(fresh, monkeypatch):
    """T3-M4: Recovery rests on it: a recreated or wrong repo is never taken for a first publish."""
    git(fresh.home, 'update-ref', publish.SHARED_REF, 'refs/heads/good')
    calls = network_calls(monkeypatch)
    before = state(fresh)
    code, lines = run(fresh, apply=True)
    assert code == 1 and len(lines) == 1 and f'git update-ref -d {publish.SHARED_REF}' in lines[0], lines
    assert pushes(calls) == [] and state(fresh) == before


def test_shared_main_moved_between_list_and_fetch_refused(world, monkeypatch):
    old = tip(world)
    advance(world, BENIGN)
    later = publish_commit_by_hand(world, NOW, parent=old)
    calls = []
    real = process.run_bounded

    def spy(args, **kwargs):
        calls.append(list(args))
        if 'fetch' in args:  # shared moves after ls-remote listed it, before the fetch
            git(world.home, 'push', '-q', str(world.shared), f'{later}:refs/heads/main')
        return real(args, **kwargs)
    monkeypatch.setattr(process, 'run_bounded', spy)
    code, lines = run(world, apply=True)
    assert (code, lines) == (1, [f"Refused: the public repo's main moved during publish ({old} listed, {later} "
                                 'fetched): run it again.'])
    assert pushes(calls) == [] and tip(world) == later


def test_nothing_new_with_a_c4_reason_exits_1(world):
    shared_tip = tip(world)
    advance(world, {'docs/plan.md': 'a changed owner plan\n'})  # publish-ignored: newer source, same tree
    before = state(world)
    code, lines = run(world, apply=True, canary=False)
    assert code == 1 and lines[0] == f'Publish: nothing new (public repo at {shared_tip})' and fail_lines(lines, 'C4'), lines
    assert state(world) == before


def test_push_timeout_says_it_may_have_landed(world, monkeypatch):
    advance(world, BENIGN)
    real = process.run_bounded
    monkeypatch.setattr(process, 'run_bounded', lambda args, **kwargs: None if 'push' in args else real(args, **kwargs))
    before = state(world)
    code, lines = run(world, apply=True)
    assert code == 1 and len(lines) == 1 and 'may or may not hold' in lines[0], lines
    assert state(world) == before


@pytest.mark.parametrize('case', ['twice', 'dash'])
def test_shared_url_set_twice_or_option_like_refused(world, monkeypatch, case):
    if case == 'twice':
        git(world.home, 'config', '--local', '--add', 'sinter.sharedUrl', str(world.shared))
    else:
        git(world.home, 'config', '--local', '--unset', 'sinter.sharedUrl')
        with (world.home / '.git' / 'config').open('a', encoding='utf-8') as handle:
            handle.write(chr(10).join(['[sinter]', chr(9) + 'sharedUrl = -oops-an-option', '']))
    advance(world, BENIGN)
    calls = network_calls(monkeypatch)
    before = state(world)
    code, lines = run(world, apply=True)
    assert code == 1 and len(lines) == 1 and lines[0].startswith('Refused: sinter.sharedUrl '), lines
    assert calls == [] and state(world) == before


def test_first_publish_with_head_on_main_has_no_default_branch_line(fresh):
    code, lines = run(fresh, apply=True)
    new = heads(fresh)['refs/heads/main']
    assert code == 0 and lines[-1].startswith(f'Publish: {new} from good '), lines
    assert publish.DEFAULT_BRANCH not in lines


def test_checks_differing_from_good_refused(world, monkeypatch):
    """N2: the checks that decide an irreversible push are good's, not a half-edited work tree's."""
    monkeypatch.setattr(publish, 'CHECK_FILES', ('sinter.py',))
    advance(world, BENIGN)
    write(world.home, {'sinter.py': 'print("half edited")' + chr(10)})  # not committed
    calls = network_calls(monkeypatch)
    before = state(world)
    code, lines = run(world, apply=True)
    assert (code, lines) == (1, ['Refused: the publish checks in this work tree differ from good (sinter.py): commit '
                                 'and install first, so the checks that run are the ones good holds.'])
    assert calls == [] and state(world) == before


# -- an earlier product name's git keys (the rename of the product), neutral names ---------------------------------

OLDR, NEWR = 'refs/oldname/shared/main', 'refs/newname/shared/main'


def _renamed_keys(monkeypatch):
    monkeypatch.setattr(checks._prepush(), 'SHARED_URL_KEY', 'newname.sharedUrl')
    monkeypatch.setattr(publish, 'OLD_SHARED_URL_KEY', 'oldname.sharedUrl')
    monkeypatch.setattr(publish, 'SHARED_REF', NEWR)
    monkeypatch.setattr(publish, 'OLD_SHARED_REF', OLDR)


def test_old_shared_url_and_ref_read_when_new_absent(world, monkeypatch):
    _renamed_keys(monkeypatch)
    home = world.home
    assert publish.shared_url(home) is None and publish.shared_ref(home) == NEWR  # neither key nor ref
    git(home, 'config', '--local', 'oldname.sharedUrl', str(world.shared))
    git(home, 'update-ref', OLDR, 'refs/heads/good')
    assert publish.shared_url(home) == str(world.shared) and publish.shared_ref(home) == OLDR
    git(home, 'config', '--local', 'newname.sharedUrl', 'https://new.invalid/repo')
    git(home, 'update-ref', NEWR, 'refs/heads/good')
    assert publish.shared_url(home) == 'https://new.invalid/repo' and publish.shared_ref(home) == NEWR  # new wins


def test_old_shared_url_is_checked_like_the_new_one(world, monkeypatch):
    _renamed_keys(monkeypatch)
    git(world.home, 'config', '--local', '--add', 'oldname.sharedUrl', 'one')
    git(world.home, 'config', '--local', '--add', 'oldname.sharedUrl', 'two')
    with pytest.raises(Refusal, match='oldname.sharedUrl is set 2 times'):
        publish.shared_url(world.home)


def test_a_publish_moves_the_old_ref_while_the_new_is_absent(world, monkeypatch):
    old_tip = git(world.home, 'rev-parse', publish.SHARED_REF)
    monkeypatch.setattr(publish, 'OLD_SHARED_REF', publish.SHARED_REF)  # the ref the world holds
    monkeypatch.setattr(publish, 'SHARED_REF', NEWR)
    network_calls(monkeypatch)
    advance(world, {**BENIGN, 'sinter.py': 'print("kit two")\n'})
    code, lines = run(world, apply=True)
    assert code == 0, lines
    new = tip(world)
    assert git(world.home, 'rev-parse', publish.OLD_SHARED_REF) == new != old_tip
    assert subprocess.run(['git', 'rev-parse', '--verify', '--quiet', NEWR], cwd=world.home,
                          capture_output=True).returncode == 1


def test_a_blank_new_shared_url_stops_there_never_the_old_key(world, monkeypatch):
    """A blank new key is misconfigured: no shared URL, as before; the old key is not read past it."""
    _renamed_keys(monkeypatch)
    git(world.home, 'config', '--local', 'oldname.sharedUrl', str(world.shared))
    git(world.home, 'config', '--local', 'newname.sharedUrl', '  ')
    assert publish.shared_url(world.home) is None


ROLE_REFUSED = ('coordinator is held by member 2 (claude) since 2026-12-14T10:00:00Z. You may read and discuss only '
                '(role show coordinator). Ask the user if you think you should hold it.')


def test_apply_refused_by_role_check_pushes_nothing(world, monkeypatch):
    role = fake_role_check(monkeypatch, process.Ran(1, ROLE_REFUSED + '\n', ''))
    calls = network_calls(monkeypatch)
    advance(world, BENIGN)
    before = state(world)
    assert run(world, apply=True) == (1, [ROLE_REFUSED])
    assert pushes(calls) == [] and state(world) == before
    [(args, kwargs)] = role
    assert args == [sys.executable, str(world.home / 'skills' / 'sessions' / 'skill' / 'sessions.py'), 'role', 'check',
                    'publish', '--project', str(world.home)]  # F2-I1: the repo published, never the caller's folder
    assert kwargs['cwd'] == world.home


@pytest.mark.parametrize('result, cause', [(None, None),
                                           (process.Ran(2, '', 'usage: sessions.py role check\nmore\n'),
                                            'usage: sessions.py role check'),
                                           (process.Ran(1, '', ''), 'exit 1')])
def test_apply_role_check_cannot_run_pushes_nothing(world, monkeypatch, result, cause):
    fake_role_check(monkeypatch, result)
    cause = cause or f'did not run or did not finish within {publish.ROLE_CHECK_SECONDS} s'
    calls = network_calls(monkeypatch)
    advance(world, BENIGN)
    before = state(world)
    assert run(world, apply=True) == (1, [f'Publish refused: role check could not run: {cause}'])
    assert pushes(calls) == [] and state(world) == before


CHAINED = ('Traceback (most recent call last):\n  File "a.py", line 1\nValueError: first\n\nDuring handling of the '
           'above exception, another exception occurred:\n\nTraceback (most recent call last):\n  File "b.py", line 2\n'
           '\x1b[1;35msqlite3.OperationalError\x1b[0m: \x1b[35mdatabase is locked\nName: Someone\nException ignored in: x\n')


GROUP = ('  + Exception Group Traceback (most recent call last):\n  |   File "c.py", line 3\n'
         '  | ExceptionGroup: Someone (1 sub-exception)\n  +-+---------------- 1 ----------------\n'
         '    | ValueError: C:/Users/Someone/db\n    +------------------------------------\n')


@pytest.mark.parametrize('crash, kind', [('Traceback (most recent call last):\n  File "x.py", line 1\n'
                                          'sqlite3.OperationalError: C:/Users/Someone/db\n', 'sqlite3.OperationalError'),
                                         (CHAINED, 'sqlite3.OperationalError'),
                                         (GROUP, 'unknown error')])  # j741 I1: header only inside a line
def test_apply_role_check_crash_names_class_and_saves_traceback(world, monkeypatch, tmp_path, crash, kind):
    """j741 D1: a crashed role check shows its exception class, never the message (it may hold a path or a name),
    even when a chained, coloured or multi-line message or a shutdown line follows; the whole stderr goes to the
    Claude config's sinter/logs."""
    config = tmp_path / 'config'
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(config))
    fake_role_check(monkeypatch, process.Ran(1, 'a printed line\n', crash))
    calls = network_calls(monkeypatch)
    advance(world, BENIGN)
    code, lines = run(world, apply=True)
    [log] = (config / 'sinter' / 'logs').glob(publish.ROLE_LOG_PREFIX + '*.log')
    assert (code, lines) == (1, [f'Publish refused: role check could not run: {kind} (traceback: '
                                 f'sinter/logs/{log.name} in the Claude config folder)'])
    assert log.read_bytes() == crash.encode('utf-8') and pushes(calls) == []


def test_plan_mode_skips_role_check(world, role_allowed):
    advance(world, BENIGN)
    code, lines = run(world)
    assert code == 0 and lines[-1].startswith('Apply: '), lines
    assert role_allowed == []


def test_role_check_bound_covers_the_owner_code_window():
    """j728 D1: publish's role-check bound = the owner's code window (role_console.ROLE_CONFIRM_SECONDS, mirrored:
    publish imports no sessions code) plus a margin; the mirror equals the source."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('role_console_for_publish',
                                                  ROOT / 'skills' / 'sessions' / 'skill' / 'role_console.py')
    console = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(console)
    assert publish.OWNER_CODE_SECONDS == console.ROLE_CONFIRM_SECONDS
    assert publish.ROLE_CHECK_SECONDS == console.ROLE_CONFIRM_SECONDS + publish.ROLE_CHECK_MARGIN_SECONDS
    assert publish.ROLE_CHECK_MARGIN_SECONDS > 0


# -- j741 D2: publish takes the soaked good ------------------------------------------------------------------------

def good_by_hand(w, sha, when, line=proven.PROVEN_REFLOG):
    """good -> `sha`, its reflog entry dated `when`."""
    git(w.home, 'update-ref', '-m', line, 'refs/heads/good', sha, env={**os.environ, 'GIT_COMMITTER_DATE': stamp(when)})


def fake_good_now_check(monkeypatch, result):
    """`sessions.py push-main --good-now ... --check-good ...` answered by `result`; other programs as before."""
    calls = []
    real = process.run_bounded

    def runner(args, **kwargs):
        if list(args[2:4]) == ['push-main', '--good-now']:
            calls.append(list(args))
            return result
        return real(args, **kwargs)
    monkeypatch.setattr(process, 'run_bounded', runner)
    return calls


def test_publish_takes_the_soaked_good_never_a_newer_local_good(world):
    soaked = advance(world, {'skills/x/skill/first.md': 'first\n'})
    later = commit(world.home, {'skills/x/skill/later.md': 'later\n'})
    good_by_hand(world, later, NOW - timedelta(hours=1))  # proven an hour ago: still soaking
    code, lines = run(world)
    assert code == 0 and lines[-2] == f'Source: soaked good {soaked} as of now (apply picks again)', lines
    code, lines = run(world, apply=True)
    assert code == 0 and f'Source: soaked good {soaked}' in lines, lines
    assert lines[-1].startswith(f'Publish: {tip(world)} from good {soaked[:7]} '), lines
    published = git(world.shared, 'ls-tree', '-r', '--name-only', 'refs/heads/main').splitlines()
    assert 'skills/x/skill/first.md' in published and 'skills/x/skill/later.md' not in published


def test_nothing_soaked_publishes_nothing_and_says_when(fresh, monkeypatch):
    git(fresh.home, 'reflog', 'expire', '--expire=all', '--all')
    good_by_hand(fresh, commit(fresh.home, BENIGN), NOW - timedelta(hours=1))
    calls = network_calls(monkeypatch)
    assert run(fresh, apply=True) == (0, ['Publish: nothing soaked yet; next due 2026-11-28 08:30 UTC'])
    assert run(fresh, apply=True, canary=False) == (0, ['Publish: nothing soaked yet; next due 2026-11-28 08:30 UTC',
                                                        f'C4 FAIL {publish.NOT_CANARY[3:]}'])  # j741 M3
    assert calls == [] and heads(fresh) == {}


@pytest.mark.parametrize('case', ['older', 'diverged'])
def test_a_soaked_good_not_newer_than_the_published_source_never_publishes(world, case):
    """A rollback of the public repo: the tip was published from a newer (or another) source than the soaked good."""
    soaked = advance(world, BENIGN)
    if case == 'older':
        source = commit(world.home, {'skills/x/skill/newer.md': 'newer\n'})
    else:
        source = git(world.home, 'commit-tree', f'{soaked}^{{tree}}', '-p', f'{soaked}^', '-m', 'side')
    good_by_hand(world, source, PROVEN_AT, line='by hand')
    newer = publish_commit_by_hand(world, NOW, parent=tip(world))
    git(world.home, 'push', '-q', str(world.shared), f'{newer}:refs/heads/main')
    good_by_hand(world, soaked if case == 'diverged' else source, PROVEN_AT, line='by hand')
    before = heads(world)  # the home copy of the public main follows the fetch
    code, lines = run(world, apply=True)
    if case == 'older':
        assert (code, lines) == (0, [publish.NOT_NEWER.format(label='soaked good', good=soaked, source=source)])
    else:
        assert code == 1 and len(lines) == 1 and 'have diverged' in lines[0] and source in lines[0], lines
    assert heads(world) == before


def test_good_now_publishes_local_good_unsoaked_only_on_the_coordinators_ok(world, monkeypatch):
    local = commit(world.home, BENIGN)
    good_by_hand(world, local, NOW - timedelta(hours=1))
    refused = f'--good-now d7: its text is not "push-ok {local} good-now".'
    checks_run = fake_good_now_check(monkeypatch, process.Ran(1, refused + '\n', ''))
    before = state(world)
    assert run(world, apply=True, good_now='d7') == (1, [f'Publish refused: {refused}'])
    assert checks_run[0][2:] == ['push-main', '--good-now', 'd7', '--check-good', local] and state(world) == before
    assert run(world, apply=True, good_now='seven')[0] == 1 and len(checks_run) == 1
    fake_good_now_check(monkeypatch, process.Ran(0, 'OK\n', ''))
    code, lines = run(world, apply=True, good_now='d7')
    assert code == 0 and f'Source: good {local}, unsoaked (d7)' in lines, lines
    assert lines[-1].startswith(f'Publish: {tip(world)} from good {local[:7]} '), lines
