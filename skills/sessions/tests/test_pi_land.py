"""pi verdict, land, clean (spec D6, j240 Task 7a): temp git repos only (a project and its Pi clone made by the real
make_clone); every refusal leaves the temp main's HEAD and tree as they were."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import sessions_land_branch as branch_land
import sessions_pi_land as pi_land
import sessions_pi_state as pi_state
from helpers import NOW, SID_A, SID_B, cli, crew, git_project
from land_helpers import COPY_CONFIG, built_once, committed_once
from sessions_base import process_creation_time
from sessions_land_state import common_dir, land_lock, pid_view
from sessions_pi_clone import make_clone
from sessions_pi_models import track_record

ME = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
SHIPS = {'CLAUDE_CODE_SESSION_ID': SID_B, 'CLAUDE_PID': '101'}
WORKER = ('-c', 'user.name=Worker', '-c', 'user.email=worker@example.invalid')
OWNER = ('-c', 'user.name=Owner', '-c', 'user.email=owner@example.invalid')


def git(folder, *args):
    done = subprocess.run(['git', '-C', str(folder), *args], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def write(folder, files):
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')


def tip(folder):
    """HEAD's commit, read without starting git."""
    head = (folder / '.git' / 'HEAD').read_text(encoding='utf-8').strip()
    return (folder / '.git' / head[5:]).read_text(encoding='utf-8').strip() if head.startswith('ref: ') else head


def cloned_once(tmp_path, project, clone, base):
    """The real make_clone's clone of `project`, made once per worker; a copy names its own project."""
    def build(made):
        make_clone(project, made / clone.name, base, dict(os.environ), room=False)
        with open(made / clone.name / '.git' / 'config', 'a', encoding='utf-8') as config:
            config.write(COPY_CONFIG)
        return project

    first = built_once(tmp_path, 'pi-land-clone', clone.parent, build)
    for name in ('config', 'objects/info/alternates'):
        path = clone / '.git' / name
        text = path.read_text(encoding='utf-8')
        for spelled in (Path.as_posix, str, lambda one: str(one).replace('\\', '\\\\')):  # config: escaped
            text = text.replace(spelled(first), spelled(project))
        left = re.search(re.escape(first.parents[1].name) + r'[\\/]', text)  # the first project's own temp folder
        assert project.parents[1].name in text and (first == project or left is None), text
        path.write_text(text, encoding='utf-8', newline='\n')


class Rig:
    """A project with app.txt and other.txt at its base commit, run j7-1's clone of it, and j7-1's record (done,
    dispatched by guns = SID_A). Only app.txt and other.txt are tracked in the project: the sessions files are not."""

    def __init__(self, tmp_path, monkeypatch):
        self.root, self.state = tmp_path, Path(os.environ['SINTER_PI_STATE'])
        self.project = git_project(tmp_path, monkeypatch, init=False)
        crew(tmp_path)
        write(self.project, {'app.txt': 'old\n', 'other.txt': 'other\n'})
        self.base = committed_once(tmp_path, 'pi-land', self.project, ('app.txt', 'other.txt'))
        self.clone = self.state / 'work' / 'j7-1'
        cloned_once(tmp_path, self.project, self.clone, self.base)
        self.record = {'run': 'j7-1', 'job': 'j7', 'model': 'haiku', 'provider': 'anthropic', 'tier': 'mechanical',
                       'state': 'done', 'reason': '', 'costUsd': 0.12, 'rounds': 1, 'dispatcher': SID_A,
                       'project': str(self.project), 'repo': str(self.project), 'base': self.base,
                       'clone': str(self.clone), 'branch': 'pi/j7-1', 'session': 'sinter-j7-1',
                       'sessionDir': str(self.state / 'sessions'),
                       'commitName': 'Worker', 'commitEmail': 'worker@example.invalid'}  # = WORKER
        pi_state.write_record(self.state, 'j7-1', self.record)

    def work(self, files, message='pi j7-1: work'):
        """The worker's commit on pi/j7-1 in the clone; the record's commit, as the runner writes it."""
        write(self.clone, files)
        git(self.clone, 'add', '-A')
        git(self.clone, *WORKER, 'commit', '-q', '-m', message)
        commit = tip(self.clone)
        self.record = {**self.record, 'commit': commit}
        pi_state.write_record(self.state, 'j7-1', self.record)
        return commit

    def main_commit(self, files):
        write(self.project, files)
        git(self.project, 'add', *files)
        git(self.project, *OWNER, 'commit', '-q', '-m', 'main moves on')
        return self.head()

    def head(self):
        return tip(self.project)

    def status(self):
        return git(self.project, 'status', '--porcelain', '--untracked-files=no')

    def unchanged(self, head):
        """Refused before any merge: main's HEAD, tree and merge state as they were."""
        assert self.head() == head and self.status() == ''
        assert not (self.project / '.git' / 'MERGE_HEAD').exists()
        assert 'landed' not in pi_state.read_run(self.state, 'j7-1').record

    def verdict(self, verdict='accepted', who=ME, run='j7-1'):
        return cli(self.root, 'pi', 'verdict', run, verdict, **who)

    def land(self, *extra, who=ME):
        return cli(self.root, 'pi', 'land', 'j7-1', *extra, **who)

    def clean(self, *extra, who=ME):
        return cli(self.root, 'pi', 'clean', 'j7-1', *extra, **who)

    def verdicts(self):
        return [line for line in pi_state.read_ledger(self.state) if line.get('kind') == 'verdict']


@pytest.fixture
def rig(tmp_path, monkeypatch):
    return Rig(tmp_path, monkeypatch)


def test_verdict_dispatcher_only(rig, capsys):
    rig.work({'app.txt': 'new\n'})
    assert rig.verdict(who=SHIPS) == 2 and 'another session' in capsys.readouterr().out
    assert rig.verdicts() == []
    assert rig.verdict() == 0
    [line] = rig.verdicts()
    assert {key: line[key] for key in ('kind', 'run', 'model', 'tier', 'verdict', 'costUsd', 'rounds')} == {
        'kind': 'verdict', 'run': 'j7-1', 'model': 'haiku', 'tier': 'mechanical', 'verdict': 'accepted',
        'costUsd': 0.12, 'rounds': 1}
    assert track_record(pi_state.read_ledger(rig.state)) == {('haiku', 'mechanical', 'accepted'): 1}


def test_verdict_accepted_needs_a_done_run(rig, capsys):
    pid = os.getpid()
    pi_state.write_record(rig.state, 'j7-1', {**rig.record, 'state': 'running', 'runnerPid': pid,
                                              'runnerStart': process_creation_time(pid), 'view': pid_view()})
    assert rig.verdict() == 2 and 'still running' in capsys.readouterr().out
    pi_state.write_record(rig.state, 'j7-1', {**rig.record, 'state': 'failed'})
    assert rig.verdict() == 2 and 'done' in capsys.readouterr().out
    assert rig.verdict('rejected') == 0 and [line['verdict'] for line in rig.verdicts()] == ['rejected']


def test_land_refused_without_accept(rig, capsys):
    rig.work({'app.txt': 'new\n'})
    head = rig.head()
    assert rig.land(who=SHIPS) == 2 and 'another session' in capsys.readouterr().out
    assert rig.land() == 1 and capsys.readouterr().out.startswith('NO_VERDICT')
    rig.unchanged(head)
    assert rig.verdict('rejected') == 0
    capsys.readouterr()
    assert rig.land() == 1 and capsys.readouterr().out.startswith('REJECTED')
    rig.unchanged(head)


def test_land_lock_held_exit_75(rig, capsys):
    rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    head = rig.head()
    with land_lock(common_dir(rig.project), 'another landing', NOW):
        capsys.readouterr()
        assert rig.land() == 75
        assert 'another landing' in capsys.readouterr().out
    rig.unchanged(head)


def test_land_dirty_refused(rig, capsys):
    rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    head = rig.head()
    (rig.project / 'other.txt').write_text('edited, not committed\n', encoding='utf-8')
    capsys.readouterr()
    assert rig.land() == 1 and capsys.readouterr().out.startswith('DIRTY')
    assert rig.head() == head and (rig.project / 'app.txt').read_text(encoding='utf-8') == 'old\n'
    assert (rig.project / 'other.txt').read_text(encoding='utf-8') == 'edited, not committed\n'
    assert 'landed' not in pi_state.read_run(rig.state, 'j7-1').record


PROTECTED = {'.claude/pi-test.md': 'x\n', '.claude/tests.json': '{}\n', 'CLAUDE.md': 'x\n', 'hooks/pi.py': 'x\n'}


def test_land_protected_refused_before_merge(rig, capsys):
    rig.work({'app.txt': 'new\n', **PROTECTED})
    assert rig.verdict() == 0
    head = rig.head()
    capsys.readouterr()
    assert rig.land() == 1
    out = capsys.readouterr().out
    assert out.startswith('PROTECTED_TOUCHED') and '--protected-ok' in out
    assert all(f'  {name}' in out.splitlines() for name in PROTECTED) and '  app.txt' not in out.splitlines()
    rig.unchanged(head)
    assert not (rig.project / 'hooks').exists()


def test_land_protected_ok(rig, capsys):
    commit = rig.work({'app.txt': 'new\n', 'hooks/pi.py': 'x\n'})
    assert rig.verdict() == 0
    capsys.readouterr()
    assert rig.land('--protected-ok') == 0 and capsys.readouterr().out.startswith('LANDED')
    assert rig.head() == commit and (rig.project / 'hooks' / 'pi.py').read_text(encoding='utf-8') == 'x\n'


def test_land_pi_extension_refused_then_landed_with_protected_ok(rig, capsys):
    """Ruling j380-7: a worker commit adding a project Pi extension (it would run in every Pi session there) is refused
    without --protected-ok, as land --branch refuses it; with it, it lands. The clone's exclude hides .pi/ from
    `git add -A` (sessions_pi_clone.HIDDEN); a worker's `git add -f` still commits it."""
    write(rig.clone, {'.pi/extensions/x.ts': 'export default function () {}\n'})
    git(rig.clone, 'add', '-f', '.pi/extensions/x.ts')
    commit = rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    head = rig.head()
    capsys.readouterr()
    assert rig.land() == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith('PROTECTED_TOUCHED') and '  .pi/extensions/x.ts' in out and '  app.txt' not in out, out
    rig.unchanged(head)
    assert rig.land('--protected-ok') == 0 and capsys.readouterr().out.startswith('LANDED')
    assert rig.head() == commit and (rig.project / '.pi' / 'extensions' / 'x.ts').is_file()


def test_one_protected_set_for_both_landings():
    """Ruling j380-7: one definition; land --branch uses the very tuple pi land RUN uses."""
    assert branch_land.PROTECTED_BRANCH is pi_land.PROTECTED_BRANCH
    assert {'.pi/', '.agents/', '.gemini/', 'AGENTS.md', 'settings/', 'mods/*/hooks/'} <= set(pi_land.PROTECTED_BRANCH)


@pytest.mark.parametrize('name', ['.gitattributes', 'sub/.gitignore', '.github/workflows/x.yml'])
def test_land_gitattributes_is_protected(rig, capsys, name):
    rig.work({name: '* text\n'})
    assert rig.verdict() == 0
    head = rig.head()
    capsys.readouterr()
    assert rig.land() == 1
    out = capsys.readouterr().out
    assert out.startswith('PROTECTED_TOUCHED') and f'  {name}' in out.splitlines()
    rig.unchanged(head)


def test_land_lfs_refused(rig, capsys):
    rig.main_commit({'.gitattributes': '*.bin filter=lfs diff=lfs merge=lfs -text\n'})
    head = rig.head()
    git(rig.clone, 'fetch', '-q', str(rig.project), 'HEAD')  # the worker's base has main's attributes
    git(rig.clone, 'reset', '-q', '--hard', 'FETCH_HEAD')
    rig.work({'data.bin': 'not a pointer\n', 'app.txt': 'new\n'})
    assert rig.verdict() == 0
    capsys.readouterr()
    assert rig.land() == 1
    out = capsys.readouterr().out
    assert out.startswith('LFS_PATHS') and '  data.bin' in out.splitlines() and '  app.txt' not in out.splitlines()
    rig.unchanged(head)


def test_land_ff_only(rig, capsys):
    commit = rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    capsys.readouterr()
    assert rig.land() == 0
    out = capsys.readouterr().out
    assert out.startswith('LANDED') and 'fast-forward' in out
    assert rig.head() == commit and (rig.project / 'app.txt').read_text(encoding='utf-8') == 'new\n'
    assert pi_state.read_run(rig.state, 'j7-1').record['landed'] == commit and rig.status() == ''


def test_land_merge_commit_when_diverged(rig, capsys):
    commit = rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    before = rig.main_commit({'other.txt': 'main moved\n'})
    capsys.readouterr()
    assert rig.land() == 0 and 'merge commit' in capsys.readouterr().out
    head = rig.head()
    assert git(rig.project, 'rev-parse', 'HEAD^1', 'HEAD^2').split() == [before, commit]
    assert (rig.project / 'app.txt').read_text(encoding='utf-8') == 'new\n'
    assert (rig.project / 'other.txt').read_text(encoding='utf-8') == 'main moved\n'
    assert pi_state.read_run(rig.state, 'j7-1').record['landed'] == head and rig.status() == ''


ONE_CASE = pytest.mark.skipif(os.name != 'nt', reason='this disk tells cases apart')


@pytest.mark.parametrize('mine, theirs', [
    ('keep.local', 'keep.local'),  # the same path
    ('box/deep/notes.local', 'box'),  # a file lands where my folder is
    ('spot.local', 'spot.local/inner.txt'),  # a folder lands where my file is
    ('clone/kept.local', 'clone/kept.local'),  # in a repository of its own: git never looks inside
    pytest.param('Case.local', 'case.local', marks=ONE_CASE),
    pytest.param('\u00c9.local', '\u00e9.local', marks=ONE_CASE),  # git folds ASCII letters only
])
@pytest.mark.parametrize('diverged', [False, True])
def test_land_never_replaces_a_file_git_ignores_here(rig, capsys, diverged, mine, theirs):
    """git merge replaces an ignored file without a word; the clone does not share the project's own ignore list."""
    (rig.project / '.git' / 'info').mkdir(exist_ok=True)
    (rig.project / '.git' / 'info' / 'exclude').write_text('*.local\n', encoding='utf-8')
    write(rig.project, {mine: 'mine\n'})
    if mine.startswith('clone/'):
        git(rig.project / 'clone', 'init', '-q')
    rig.work({theirs: 'theirs\n', 'app.txt': 'new\n'})
    assert rig.verdict() == 0
    head = rig.main_commit({'other.txt': 'main moved\n'}) if diverged else rig.head()
    capsys.readouterr()
    assert rig.land() == 1
    out = capsys.readouterr().out
    assert 'merge refused' in out and theirs.split('/')[0].split('.')[0] in out
    rig.unchanged(head)
    assert (rig.project / mine).read_text(encoding='utf-8') == 'mine\n'


def test_land_never_deletes_a_submodules_folder_with_files_in_it(rig, capsys):
    """git puts a file over the folder, its unpushed commits included; a landing that only takes the submodule out
    leaves the folder."""
    git(rig.project, 'update-index', '--add', '--cacheinfo', f'160000,{rig.base},sub')
    git(rig.project, *OWNER, 'commit', '-q', '-m', 'a submodule')
    (rig.project / 'sub').mkdir(exist_ok=True)
    head = rig.head()
    git(rig.clone, 'pull', '-q', str(rig.project))
    (rig.clone / 'sub').rmdir()
    rig.work({'sub': 'a file now\n'})
    write(rig.project, {'sub/mine.txt': 'mine\n'})
    assert rig.verdict() == 0
    capsys.readouterr()
    assert rig.land() == 1 and 'sub/mine.txt' in capsys.readouterr().out
    assert rig.head() == head and (rig.project / 'sub' / 'mine.txt').is_file()


def test_land_stops_at_an_edit_git_is_told_not_to_see(rig, capsys):
    rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    head = rig.main_commit({'other.txt': 'main moved\n'})
    git(rig.project, 'update-index', '--assume-unchanged', 'app.txt')
    write(rig.project, {'app.txt': 'my edit\n'})
    capsys.readouterr()
    assert rig.land() == 1 and '--no-assume-unchanged' in capsys.readouterr().out
    assert rig.head() == head and (rig.project / 'app.txt').read_text(encoding='utf-8') == 'my edit\n'


def test_land_puts_a_file_where_only_empty_folders_are(rig, capsys):
    (rig.project / 'box' / 'deep').mkdir(parents=True)
    rig.work({'box': 'theirs\n'})
    assert rig.verdict() == 0 and rig.land() == 0
    assert (rig.project / 'box').read_text(encoding='utf-8') == 'theirs\n'


def test_land_conflict_aborts_clean(rig, capsys):
    rig.work({'app.txt': 'worker\n'})
    assert rig.verdict() == 0
    head = rig.main_commit({'app.txt': 'main\n'})
    capsys.readouterr()
    assert rig.land() == 1
    out = capsys.readouterr().out
    assert out.startswith('LAND_CONFLICT') and '  app.txt' in out.splitlines()
    rig.unchanged(head)
    assert (rig.project / 'app.txt').read_text(encoding='utf-8') == 'main\n'


def seamed_git(monkeypatch, merge_tree=None):
    """pi land's git, recorded: every call's args and whether it mutates; `merge_tree(real result)` replaces the
    result of git merge-tree."""
    calls = []
    real = pi_land.run_git

    def run_git(folder, *args, mutating=False, data=None):
        calls.append((args, mutating))
        ran = real(folder, *args, mutating=mutating, data=data)
        return merge_tree(ran) if merge_tree is not None and 'merge-tree' in args else ran

    monkeypatch.setattr(pi_land, 'run_git', run_git)
    return calls


def test_land_conflict_found_before_any_merge(rig, capsys, monkeypatch):
    """The merged tree is computed first (git merge-tree): a conflict is refused with LAND_CONFLICT's text before git
    merge runs, so main's tree is never touched."""
    rig.work({'app.txt': 'worker\n'})
    assert rig.verdict() == 0
    head = rig.main_commit({'app.txt': 'main\n'})
    calls = seamed_git(monkeypatch)
    capsys.readouterr()
    assert rig.land() == 1
    out = capsys.readouterr().out
    assert out.startswith('LAND_CONFLICT') and '  app.txt' in out.splitlines() and 'not merged' in out, out
    assert not [args for args, mutating in calls if mutating], calls
    rig.unchanged(head)


FOO = 'line 1\nline 2\nline 3\nline 4\nline 5\n'  # enough lines for git's rename detection to pair the two paths


def test_land_refuses_mains_rename_into_a_protected_path(rig, capsys):
    """Main moved x/foo.py to hooks/foo.py after the worker's base, the worker edits x/foo.py: the branch's side
    shows only x/foo.py, the merge follows main's rename and writes the edit into hooks/foo.py. Refused naming it,
    nothing merged; --protected-ok lands it (a merge commit)."""
    rig.main_commit({'x/foo.py': FOO})
    git(rig.clone, 'fetch', '-q', str(rig.project), 'HEAD')  # the worker's base has x/foo.py
    git(rig.clone, 'reset', '-q', '--hard', 'FETCH_HEAD')
    (rig.project / 'hooks').mkdir()
    git(rig.project, 'mv', 'x/foo.py', 'hooks/foo.py')
    git(rig.project, *OWNER, 'commit', '-q', '-m', 'foo into hooks')
    head = rig.head()
    commit = rig.work({'x/foo.py': 'pi\n' + FOO})
    assert rig.verdict() == 0
    capsys.readouterr()
    assert rig.land() == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith('PROTECTED_TOUCHED') and '  hooks/foo.py' in out, out
    rig.unchanged(head)
    assert (rig.project / 'hooks' / 'foo.py').read_text(encoding='utf-8') == FOO
    assert rig.land('--protected-ok') == 0 and 'merge commit' in capsys.readouterr().out
    assert git(rig.project, 'rev-parse', 'HEAD^1', 'HEAD^2').split() == [head, commit]
    assert (rig.project / 'hooks' / 'foo.py').read_text(encoding='utf-8') == 'pi\n' + FOO
    assert not (rig.project / 'x' / 'foo.py').exists() and rig.status() == ''


def unknown_option(ran):
    return subprocess.CompletedProcess(ran.args, 129, b'', b"error: unknown option `write-tree'\n")


@pytest.mark.parametrize('diverged', [True, False])
def test_land_needs_merge_tree_only_for_a_merge_commit(rig, capsys, monkeypatch, diverged):
    """A git without merge-tree --write-tree (before 2.38): a run that needs a merge commit is refused in one line,
    nothing merged, never merged unchecked; a fast-forward still lands (before..tip is what lands)."""
    commit = rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    head = rig.main_commit({'other.txt': 'main moved\n'}) if diverged else rig.head()
    calls = seamed_git(monkeypatch, unknown_option)
    capsys.readouterr()
    if diverged:
        assert rig.land() == 1
        out = capsys.readouterr().out
        assert out.startswith('LAND_FAILED') and pi_land.OLD_GIT in out and len(out.splitlines()) == 1, out
        assert not [args for args, mutating in calls if mutating], calls
        rig.unchanged(head)
    else:
        assert rig.land() == 0 and 'fast-forward' in capsys.readouterr().out
        assert rig.head() == commit and not [args for args, _ in calls if 'merge-tree' in args]


def test_land_merge_unlike_the_checked_tree_stops(rig, capsys, monkeypatch):
    """The landed tree is compared with the tree the checks read: a merge commit with another tree (git merge chose
    otherwise than merge-tree) -> its own stop for the user, naming the undo and warning off a second land."""
    rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    head = rig.main_commit({'other.txt': 'main moved\n'})
    tree = git(rig.project, 'rev-parse', 'HEAD^{tree}').encode()
    seamed_git(monkeypatch, lambda ran: subprocess.CompletedProcess(ran.args, 0, tree + b'\0', b''))
    capsys.readouterr()
    assert rig.land() == 2
    out = capsys.readouterr().out
    assert f'git reset --keep {head}' in out and 'do not run pi land again' in out and 'Main moved' not in out, out
    assert git(rig.project, 'rev-parse', 'HEAD^1') == head


@pytest.mark.parametrize('undone', [True, False])
def test_land_undoes_a_conflict_only_the_merge_meets(rig, capsys, monkeypatch, undone):
    """git merge-tree found no conflict, git merge meets one: the merge is undone, main as it was, LAND_CONFLICT. An
    undo that did not work: a stop for the user, naming what is left changed."""
    rig.work({'app.txt': 'worker\n'})
    assert rig.verdict() == 0
    head = rig.main_commit({'app.txt': 'main\n'})
    tree = git(rig.project, 'rev-parse', 'HEAD^{tree}').encode()
    calls = seamed_git(monkeypatch, lambda ran: subprocess.CompletedProcess(ran.args, 0, tree + b'\0', b''))
    if not undone:
        recorded = pi_land.run_git
        monkeypatch.setattr(pi_land, 'run_git', lambda folder, *args, **options: recorded(
            folder, *(('merge-base', 'HEAD', 'HEAD') if '--abort' in args else args), **options))
    capsys.readouterr()
    assert rig.land() == (1 if undone else 2)
    out = capsys.readouterr().out
    if not undone:
        assert 'left changed by a failed merge' in out and 'UU app.txt' in out, out
        return
    assert out.startswith('LAND_CONFLICT') and '  app.txt' in out.splitlines(), out
    assert any('-m' in args for args, mutating in calls if mutating), calls  # the merge did start
    rig.unchanged(head)
    assert (rig.project / 'app.txt').read_text(encoding='utf-8') == 'main\n'


MERGE_SETTINGS = [('pull.twohead', 'ours', True), ('branch.{target}.mergeOptions', '-sours', True),
                  ('branch.{target}.mergeOptions', '--no-commit', True),
                  ('branch.{target}.mergeOptions', '--squash', False)]


@pytest.mark.parametrize('key, value, diverged', MERGE_SETTINGS)
def test_land_merges_as_checked_whatever_the_merge_config(rig, capsys, key, value, diverged):
    """git merge takes a strategy from pull.twohead and options from branch.<name>.mergeOptions; git merge-tree, which
    the checks read, merges with ort alone: the merge pins ort and empties the branch's options."""
    commit = rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    before = rig.main_commit({'other.txt': 'main moved\n'}) if diverged else rig.head()
    git(rig.project, 'config', key.format(target=git(rig.project, 'symbolic-ref', '--short', 'HEAD')), value)
    capsys.readouterr()
    assert rig.land() == 0, capsys.readouterr().out
    checked = git(rig.project, 'merge-tree', '--write-tree', before, commit)  # plain ort; the commit fetched by now
    if diverged:
        assert git(rig.project, 'rev-parse', 'HEAD^{tree}', 'HEAD^1', 'HEAD^2').split() == [checked, before, commit]
    else:
        assert rig.head() == commit
    assert rig.status() == '' and not (rig.project / '.git' / 'MERGE_HEAD').exists()
    assert pi_state.read_run(rig.state, 'j7-1').record['landed'] == rig.head()


POINTER = b'version https://git-lfs.github.com/spec/v1\noid sha256:' + b'0' * 64 + b'\nsize 12\n'  # LFS cleans as is


def test_land_refuses_mains_rename_into_an_lfs_path(rig, capsys, monkeypatch):
    """Main moved x/foo.bin under assets/, which LFS stores; the worker edits x/foo.bin: the merge writes the edit
    into assets/foo.bin. LFS_PATHS names it, nothing merged. foo.bin is a pointer, so git-lfs leaves main clean."""
    (rig.project / 'x').mkdir()
    (rig.project / 'x' / 'foo.bin').write_bytes(POINTER)
    (rig.project / '.gitattributes').write_bytes(b'assets/* filter=lfs diff=lfs merge=lfs -text\n')
    git(rig.project, 'add', '.gitattributes', 'x/foo.bin')
    git(rig.project, *OWNER, 'commit', '-q', '-m', 'lfs attributes')
    git(rig.clone, 'fetch', '-q', str(rig.project), 'HEAD')
    git(rig.clone, 'reset', '-q', '--hard', 'FETCH_HEAD')
    (rig.project / 'assets').mkdir()
    git(rig.project, 'mv', 'x/foo.bin', 'assets/foo.bin')
    git(rig.project, *OWNER, 'commit', '-q', '-m', 'foo into assets')
    head = rig.head()
    rig.work({'x/foo.bin': 'not a pointer\n'})
    assert rig.verdict() == 0
    calls = seamed_git(monkeypatch)
    capsys.readouterr()
    assert rig.land() == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith('LFS_PATHS') and '  assets/foo.bin' in out and '  x/foo.bin' not in out, out
    assert not [args for args, mutating in calls if mutating], calls
    rig.unchanged(head)


@pytest.mark.parametrize('code, stdout', [(128, b''), (0, b'not a tree\0')])
def test_land_merge_tree_failure_merges_nothing(rig, capsys, monkeypatch, code, stdout):
    """git merge-tree failing another way (an exit but 0, 1 or a usage error; no tree id) -> exit 2, nothing merged."""
    rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    head = rig.main_commit({'other.txt': 'main moved\n'})
    calls = seamed_git(monkeypatch, lambda ran: subprocess.CompletedProcess(ran.args, code, stdout, b'fatal: bad\n'))
    capsys.readouterr()
    assert rig.land() == 2
    assert 'git merge-tree failed' in capsys.readouterr().out
    assert not [args for args, mutating in calls if mutating], calls
    rig.unchanged(head)


def test_land_refuses_a_branch_moved_since_the_verdict(rig, capsys):
    rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    head = rig.head()
    write(rig.clone, {'app.txt': 'unreviewed\n'})
    git(rig.clone, *WORKER, 'commit', '-q', '-am', 'later')
    capsys.readouterr()
    assert rig.land() == 1 and capsys.readouterr().out.startswith('BRANCH_MOVED')
    rig.unchanged(head)


def test_verdict_pins_the_runs_own_commit_not_a_later_resume(rig, capsys):
    first = rig.work({'app.txt': 'new\n'})
    write(rig.clone, {'app.txt': 'resumed\n'})
    git(rig.clone, *WORKER, 'commit', '-q', '-am', 'pi j7-2: work')
    later = git(rig.clone, 'rev-parse', 'HEAD')
    pi_state.write_record(rig.state, 'j7-2', {**rig.record, 'run': 'j7-2', 'resumeOf': 'j7-1', 'commit': later})
    head = rig.head()
    assert rig.verdict() == 0  # on j7-1, after its resume j7-2 committed (review I1)
    assert [line['commit'] for line in rig.verdicts()] == [first]
    capsys.readouterr()
    assert rig.land() == 1 and capsys.readouterr().out.startswith('BRANCH_MOVED')
    rig.unchanged(head)


def test_land_into_a_branch_with_no_commit_says_so(rig, capsys):
    rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    git(rig.project, 'checkout', '-q', '--orphan', 'fresh')
    git(rig.project, 'rm', '-r', '-q', '--cached', '.')
    capsys.readouterr()
    assert rig.land() == 1  # review M2: never "git fetch failed"
    out = capsys.readouterr().out
    assert out.startswith('LAND_FAILED') and 'no commit yet' in out and 'fetch' not in out
    assert subprocess.run(['git', '-C', str(rig.project), 'rev-parse', '--verify', '-q', 'HEAD'],
                          capture_output=True).returncode != 0
    assert 'landed' not in pi_state.read_run(rig.state, 'j7-1').record


def test_clean_refuses_a_done_run_without_verdict_but_for_its_dispatcher(rig, capsys):
    rig.work({'app.txt': 'new\n'})
    capsys.readouterr()
    assert rig.clean(who=SHIPS) == 1 and capsys.readouterr().out.startswith('UNJUDGED j7-1')  # review M1
    assert cli(rig.root, 'pi', 'clean', 'j7-1') == 1 and capsys.readouterr().out.startswith('UNJUDGED j7-1')
    assert rig.clone.is_dir()
    assert rig.clean() == 0 and not rig.clone.exists()


def test_clean_refuses_unlanded_accepted(rig, capsys):
    rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    capsys.readouterr()
    assert rig.clean() == 1 and capsys.readouterr().out.startswith('UNLANDED')
    assert rig.clone.is_dir()
    assert rig.clean('--force') == 2 and 'own terminal' in capsys.readouterr().out
    assert rig.clone.is_dir()
    assert cli(rig.root, 'pi', 'clean', 'j7-1', '--force') == 0
    assert not rig.clone.exists()


def test_clean_counts_the_resumes_on_its_clone(rig, capsys):
    pi_state.write_record(rig.state, 'j7-2', {**rig.record, 'run': 'j7-2', 'resumeOf': 'j7-1'})
    pi_state.append_ledger(rig.state, {'kind': 'verdict', 'run': 'j7-2', 'model': 'haiku', 'tier': 'mechanical',
                                       'verdict': 'accepted'})
    assert rig.clean() == 1 and capsys.readouterr().out.startswith('UNLANDED j7-2')
    assert rig.clone.is_dir()


def test_clean_after_land(rig):
    rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0 and rig.land() == 0
    assert rig.clean() == 0 and not rig.clone.exists()


def test_clean_removes_tests_dir(rig, capsys):
    rig.work({'app.txt': 'new\n'})
    tests = rig.state / 'runs' / 'j7-1.tests'
    write(tests, {'record.json': '{}'})
    write(rig.state / 'runs', {'j7-1.guard.json': '{}'})
    sessions = rig.state / 'sessions'
    write(sessions, {'2026-12-02T10-00-00_sinter-j7-1.jsonl': '{}\n', '2026-12-02T10-00-00_sinter-j7-10.jsonl': '{}\n'})
    git(rig.project, 'branch', 'pi/j7-1', rig.base)
    capsys.readouterr()
    assert rig.clean() == 0
    assert not tests.exists() and not rig.clone.exists()
    assert sorted(path.name for path in sessions.iterdir()) == ['2026-12-02T10-00-00_sinter-j7-10.jsonl']
    assert not (rig.state / 'runs' / 'j7-1.guard.json').exists()  # j342: guard config goes with the run's files
    assert git(rig.project, 'branch', '--list', 'pi/j7-1') == ''
    record = pi_state.read_run(rig.state, 'j7-1').record
    assert record['cleaned'] and record['commit']  # the record stays: its cost and verdict are history


@pytest.mark.parametrize('before_3_12', [False, True])
def test_clean_never_follows_a_link_out_of_the_clone(rig, tmp_path, monkeypatch, before_3_12):
    if before_3_12:  # Python 3.10, 3.11: no os.path.isjunction (review C1)
        monkeypatch.delattr(os.path, 'isjunction', raising=False)
    outside = tmp_path / 'outside'
    write(outside, {'keep.txt': 'keep\n'})
    link = rig.clone / 'linked'
    if sys.platform == 'win32':
        import _winapi
        _winapi.CreateJunction(str(outside), str(link))
    else:
        os.symlink(outside, link, target_is_directory=True)
    assert rig.clean() == 0
    assert not rig.clone.exists() and (outside / 'keep.txt').read_text(encoding='utf-8') == 'keep\n'


def test_clean_refuses_a_live_run(rig, capsys):
    pid = os.getpid()
    pi_state.write_record(rig.state, 'j7-1', {**rig.record, 'state': 'running', 'runnerPid': pid,
                                              'runnerStart': process_creation_time(pid), 'view': pid_view()})
    assert rig.clean() == 2 and 'still running' in capsys.readouterr().out
    assert rig.clone.is_dir()


def test_protected_paths():
    touched = pi_land.protected_paths(['src/a.py', '.CLAUDE/x', 'docs/CLAUDE.md', '.git.', '.gitmodules',
                                       'hooks/h.py', 'src/hooks/h.py', 'claude.md'])
    assert touched == ['.CLAUDE/x', 'docs/CLAUDE.md', '.git.', '.gitmodules', 'hooks/h.py', 'claude.md']


def test_protected_paths_link_named_as_a_protected_folder():
    """N-M4: a symlink entry is one path; its last part `.claude`, or the whole path a top folder, is protected."""
    links = ['.claude', 'packages/app/.claude', 'hooks', '.Claude.']
    assert pi_land.protected_paths([*links, 'src/hooks', 'tools/x.claude']) == links


SHORT_NAMES = ('CLAUDE~1/settings.local.json', 'GITHUB~1/workflows/x.yml', 'PIC454~1/extensions/x.ts',
               'src/SETTIN~1.JSO')  # B2-I1: a Windows 8.3 alias part; a checkout writes it to the long name


def test_protected_paths_short_names():
    assert pi_land.protected_paths([*SHORT_NAMES, 'src/a~b.py', 'notes~/x.md']) == list(SHORT_NAMES)


REFUSING_HOOK = '#!/bin/sh\nif grep -q SECRETNAME "$1"; then echo "commit-msg: private name" >&2; exit 1; fi\nexit 0\n'


def test_land_runs_the_projects_commit_msg_hook_on_each_commit(rig, capsys):
    """I3: a clone has none of the project's hooks: land runs main's commit-msg on each incoming message first."""
    (rig.project / '.git' / 'hooks' / 'commit-msg').write_text(REFUSING_HOOK, encoding='utf-8', newline='\n')
    rig.work({'app.txt': 'new\n'}, message='pi j7-1: Fix SECRETNAME parser')
    head = rig.head()
    assert rig.verdict() == 0
    capsys.readouterr()
    assert rig.land() == 1
    out = capsys.readouterr().out
    assert out.startswith('HOOK_REFUSED') and 'private name' in out
    rig.unchanged(head)


def test_land_passes_a_commit_the_hook_accepts(rig, capsys):
    (rig.project / '.git' / 'hooks' / 'commit-msg').write_text(REFUSING_HOOK, encoding='utf-8', newline='\n')
    commit = rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0 and rig.land() == 0 and rig.head() == commit


# -- pi diff (N7): the run's commit, fetched into the project and diffed there ----------------------------------------

def diff_ref(rig, run='j7-1'):
    done = subprocess.run(['git', '-C', str(rig.project), 'rev-parse', '--verify', '-q', f'refs/pi/{run}'],
                          capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else None


def test_diff_shows_the_runs_commit_without_running_git_in_the_clone(rig, tmp_path, capsys):
    """The clone's config is the worker's to write: git diff there runs its diff.external. pi diff fetches the commit
    into the project (refs/pi/<run>, no checkout) and diffs there."""
    commit = rig.work({'app.txt': 'new\n', 'added.txt': 'added\n'})
    marker = tmp_path / 'clone-config-ran'
    git(rig.clone, 'config', 'diff.external', f"echo ran >> '{marker.as_posix()}' && true")
    subprocess.run(['git', '-C', str(rig.clone), 'diff', 'HEAD~1', 'HEAD'], capture_output=True)
    assert marker.exists()  # control: the trap fires for git diff in the clone
    marker.unlink()
    head = rig.head()
    capsys.readouterr()
    assert cli(rig.root, 'pi', 'diff', 'j7-1', **ME) == 0
    out = capsys.readouterr().out
    assert not marker.exists()
    assert pi_land.OUTSIDE in out and 'app.txt' in out and 'added.txt' in out and '+new' in out and '-old' in out
    assert diff_ref(rig) == commit and commit[:12] in out
    rig.unchanged(head)


def test_diff_shows_the_verdict_pin_not_a_later_commit(rig, capsys):
    pinned = rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    write(rig.clone, {'app.txt': 'unreviewed\n'})
    git(rig.clone, *WORKER, 'commit', '-q', '-am', 'later')
    capsys.readouterr()
    assert cli(rig.root, 'pi', 'diff', 'j7-1', **ME) == 0
    out = capsys.readouterr().out
    assert '+new' in out and 'unreviewed' not in out and 'verdict' in out
    assert diff_ref(rig) == pinned


def test_diff_without_a_run_commit_shows_the_branch_tip(rig, capsys):
    tip = rig.work({'app.txt': 'new\n'})
    pi_state.write_record(rig.state, 'j7-1', {**rig.record, 'commit': '--output=stolen.txt'})  # never an option
    capsys.readouterr()
    assert cli(rig.root, 'pi', 'diff', 'j7-1', **ME) == 0
    out = capsys.readouterr().out
    assert '+new' in out and 'branch tip' in out and diff_ref(rig) == tip
    assert not (rig.project / 'stolen.txt').exists()


def test_diff_of_a_run_whose_clone_is_gone_refuses(rig, capsys):
    pi_state.write_record(rig.state, 'j7-1', {**rig.record, 'clone': str(rig.state / 'work' / 'gone')})
    assert cli(rig.root, 'pi', 'diff', 'j7-1', **ME) == 2 and 'nothing to' in capsys.readouterr().out
    assert diff_ref(rig) is None


def test_clean_drops_the_diff_ref(rig, capsys):
    rig.work({'app.txt': 'new\n'})
    assert cli(rig.root, 'pi', 'diff', 'j7-1', **ME) == 0 and diff_ref(rig) is not None
    assert rig.clean() == 0
    assert diff_ref(rig) is None and 'refs/pi/j7-1' in capsys.readouterr().out


@pytest.mark.parametrize('ended', ['failed', 'stopped', 'over-budget'])
def test_clean_protects_any_ended_run_without_verdict(rig, capsys, ended):
    """N2: a failed, stopped or over-budget run is paid work too: only its dispatcher or the user drops it."""
    pi_state.write_record(rig.state, 'j7-1', {**rig.record, 'state': ended})
    assert rig.clean(who=SHIPS) == 1 and 'UNJUDGED' in capsys.readouterr().out and rig.clone.exists()
    assert rig.clean() == 0 and not rig.clone.exists()


def test_clean_again_after_clean_is_no_refusal(rig, capsys):
    """M7a.1: a run already cleaned has nothing left to lose: another session's second clean goes ahead."""
    assert rig.clean() == 0
    assert rig.clean(who=SHIPS) == 0
