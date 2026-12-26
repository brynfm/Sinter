"""hooks/worktree-create.py and hooks/worktree-remove.py (j185), run as Claude Code runs them (in this process: in_process.py) (JSON on
stdin, the path on stdout), on throwaway git repositories in tmp_path, the hook's own process in tmp_path too: every
write stays there."""
import functools
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import ROOT
from in_process import run_script

CREATE = ROOT / 'hooks' / 'worktree-create.py'
REMOVE = ROOT / 'hooks' / 'worktree-remove.py'


def git(cwd, *args: str) -> str:
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture(scope='module')
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp('built') / 'repo'
    root.mkdir()
    git(root, 'init', '-q', '-b', 'main')
    git(root, 'config', 'user.email', 'test@example.com')
    git(root, 'config', 'user.name', 'test')
    git(root, 'config', 'core.autocrlf', 'false')
    (root / '.gitignore').write_text('.claude/\n', encoding='utf-8')
    (root / 'base.txt').write_text('base\n', encoding='utf-8')
    git(root, 'add', '.')
    git(root, 'commit', '-q', '-m', 'base')
    # ignored in every worktree of this repository: a report folder and a build folder, as Sinter's temp/ and target/
    (root / '.git' / 'info' / 'exclude').write_text('temp/\ntarget/\n', encoding='utf-8')
    return root


@pytest.fixture
def repo(tmp_path, built):
    return shutil.copytree(built, tmp_path / 'repo')


def lower_drive(path) -> str:
    """A session folder as VS Code gives it on Windows: drive letter in lowercase."""
    text = str(path)
    return text[0].lower() + text[1:] if len(text) > 1 and text[1] == ':' else text


def fixed_disk(free_gib: float):
    """The create hook's disk reader fixed (j188 review M2): a test never depends on the test machine's free disk."""
    def patch(module):
        if not hasattr(module, 'create'):
            return
        make = module.create
        usage = types.SimpleNamespace(free=int(free_gib * 1024 ** 3))
        module.create = lambda cwd, name: make(cwd, name, disk_usage=lambda path: usage)
    return patch


PLENTY_GIB = 1024


def hook(script: Path, run_in: Path, disk_free_gib: float | None = None, process: bool = False,
         **payload) -> subprocess.CompletedProcess:
    """A hook run as Claude Code runs it, its process in run_in (a tmp folder): a payload missing a field never
    reaches the Sinter checkout through the process's own folder. disk_free_gib: the create hook with that much free.
    process: the file in its own Python; else its main() here."""
    data = json.dumps(payload).encode('utf-8')
    env = {key: value for key, value in os.environ.items() if key != 'CLAUDE_PROJECT_DIR'}  # a session's own project
    env['GIT_CEILING_DIRECTORIES'] = str(run_in.parent)  # a temp folder inside a repository is no project here
    if process:
        return subprocess.run([sys.executable, str(script)], input=data, capture_output=True, timeout=60, cwd=run_in,
                              env=env)
    patch = None if disk_free_gib is None else fixed_disk(disk_free_gib)
    return run_script(script, data, env=env, cwd=run_in, patch=patch)


def create(repo: Path, name: str, disk_free_gib: float | None = PLENTY_GIB) -> subprocess.CompletedProcess:
    """disk_free_gib None: the hook file itself, reading the real disk."""
    return hook(CREATE, repo.parent, disk_free_gib, process=disk_free_gib is None, hook_event_name='WorktreeCreate',
                session_id='s1', cwd=lower_drive(repo), name=name)


def remove(repo: Path, path) -> subprocess.CompletedProcess:
    return hook(REMOVE, repo.parent, hook_event_name='WorktreeRemove', session_id='s1', cwd=str(repo),
                worktree_path=str(path))


def made(repo: Path, name: str) -> Path:
    done = create(repo, name)
    assert done.returncode == 0, done.stderr.decode()
    return Path(done.stdout.decode('utf-8'))


def branches(repo: Path) -> set:
    return set(git(repo, 'branch', '--format=%(refname:short)').split())


def commit(tree: Path, name: str) -> None:
    (tree / name).write_text('agent work\n', encoding='utf-8')
    git(tree, 'add', '.')
    git(tree, 'commit', '-q', '-m', f'agent work {name}')


def test_create_prints_the_path_exactly_as_git_spells_it_from_a_lowercase_drive_session_folder(repo):
    if sys.platform == 'win32':
        assert lower_drive(repo) != str(repo)  # the case that made Claude Code refuse
    done = create(repo, 'agent-a1')
    assert done.returncode == 0, done.stderr.decode()
    printed = done.stdout.decode('utf-8')
    assert Path(printed).is_absolute() and Path(printed).is_dir()
    top = git(printed, 'rev-parse', '--show-toplevel').strip()
    assert printed.replace(os.sep, '/') == top  # exact case: Claude Code compares the two as strings
    assert Path(printed).parent == Path(git(repo, 'rev-parse', '--show-toplevel').strip()) / '.claude' / 'worktrees'
    assert git(printed, 'branch', '--show-current').strip() == 'worktree-agent-a1'


def test_create_twice_with_one_name_gives_the_same_worktree_back(repo):
    first = made(repo, 'agent-a2')
    (first / 'work.txt').write_text('in progress\n', encoding='utf-8')
    assert made(repo, 'agent-a2') == first
    assert (first / 'work.txt').is_file()
    assert len(git(repo, 'worktree', 'list').splitlines()) == 2  # the main tree and this one


@pytest.mark.parametrize('name', ['../evil', 'a/b', 'a' + os.sep + 'b', '', '.', '..', 'x' * 65, 'c:x', 'a b'])
def test_create_refuses_a_name_that_is_not_one_plain_folder_name(repo, name):
    done = create(repo, name)
    assert done.returncode == 1 and done.stdout == b'' and b'refused' in done.stderr
    assert not (repo / '.claude').exists() and branches(repo) == {'main'}


def test_create_says_a_name_with_a_slash_is_not_supported_by_the_sinter_hook(repo):
    done = create(repo, 'feat/x')
    assert done.returncode == 1 and done.stdout == b''
    assert b'not supported by the Sinter worktree hook' in done.stderr


def test_create_outside_a_repository_fails_with_nothing_on_stdout(tmp_path):
    done = hook(CREATE, tmp_path, hook_event_name='WorktreeCreate', cwd=str(tmp_path), name='agent-a3')
    assert done.returncode == 1 and done.stdout == b'' and done.stderr


def test_create_refuses_a_payload_without_cwd_even_run_from_inside_a_repository(repo):
    done = hook(CREATE, repo, hook_event_name='WorktreeCreate', session_id='s1', name='agent-a4')
    assert done.returncode == 1 and done.stdout == b'' and b'cwd' in done.stderr
    assert not (repo / '.claude').exists() and branches(repo) == {'main'}


def test_create_never_resumes_a_locked_worktree_a_stopped_add_left_and_names_the_fix(repo):
    path = made(repo, 'agent-a5')
    git(repo, 'worktree', 'lock', '--reason', 'initializing', str(path))  # what a killed `git worktree add` leaves
    done = create(repo, 'agent-a5')
    assert done.returncode == 1 and done.stdout == b''
    assert b'git worktree unlock' in done.stderr and b'worktrees --remove' in done.stderr
    assert path.is_dir() and 'locked initializing' in git(repo, 'worktree', 'list', '--porcelain')


def test_create_attaches_a_leftover_branch_with_no_worktree_and_says_so(repo):
    git(repo, 'branch', 'worktree-agent-a6')
    git(repo, 'switch', '-q', 'worktree-agent-a6')
    commit(repo, 'earlier.txt')  # work the branch kept after its folder went
    git(repo, 'switch', '-q', 'main')
    tip = git(repo, 'rev-parse', 'worktree-agent-a6').strip()
    done = create(repo, 'agent-a6')
    assert done.returncode == 0, done.stderr.decode()
    path = Path(done.stdout.decode('utf-8'))
    assert git(path, 'branch', '--show-current').strip() == 'worktree-agent-a6'
    assert git(path, 'rev-parse', 'HEAD').strip() == tip and (path / 'earlier.txt').is_file()
    assert b'attached existing branch worktree-agent-a6' in done.stderr


def test_create_refuses_a_leftover_branch_checked_out_elsewhere(repo, tmp_path):
    elsewhere = tmp_path / 'elsewhere'
    git(repo, 'worktree', 'add', '-q', '-b', 'worktree-agent-a7', str(elsewhere), 'HEAD')
    done = create(repo, 'agent-a7')
    assert done.returncode == 1 and done.stdout == b'' and b'checked out' in done.stderr
    assert not (repo / '.claude' / 'worktrees' / 'agent-a7').exists() and elsewhere.is_dir()


def test_create_warns_that_a_worktreeinclude_file_is_not_applied(repo):
    (repo / '.worktreeinclude').write_text('.env\n', encoding='utf-8')
    done = create(repo, 'agent-a8')
    assert done.returncode == 0, done.stderr.decode()
    assert b'.worktreeinclude' in done.stderr and b'not applied' in done.stderr


def test_create_warns_that_sparse_checkout_is_not_applied(repo):
    git(repo, 'config', 'core.sparseCheckout', 'true')
    done = create(repo, 'agent-a9')
    assert done.returncode == 0, done.stderr.decode()
    assert b'sparse' in done.stderr and b'not applied' in done.stderr


def create_module():
    """The create hook loaded in this process: a test passes its cap, floor and disk reader as parameters."""
    spec = importlib.util.spec_from_file_location('worktree_create', CREATE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def free_disk(gib: float, asked: list | None = None):
    """A shutil.disk_usage stand-in: `gib` GiB free on any path; each path asked goes in `asked`."""
    def usage(path):
        if asked is not None:
            asked.append(path)
        return SimpleNamespace(free=int(gib * 1024 ** 3))
    return usage


def big_file(tree: Path, name: str, size: int = 1_600_000) -> None:
    """A tracked file of `size` bytes (over 1 MiB): `ls-tree -l` counts it whole, compressed or not."""
    (tree / name).write_bytes(b'x' * size)
    git(tree, 'add', name)
    git(tree, 'commit', '-q', '-m', f'add {name}')


def test_create_runs_worktree_add_with_lfs_smudge_skipped(repo, tmp_path, monkeypatch):
    """j188: an asset-heavy repo's trees took ~14 GB each, LFS files smudged. GIT_LFS_SKIP_SMUDGE=1 reaches the processes
    `worktree add` starts: a post-checkout hook stands in for git-lfs's smudge filter and writes what it saw."""
    monkeypatch.delenv('GIT_LFS_SKIP_SMUDGE', raising=False)
    seen = tmp_path / 'seen.txt'
    hooks = tmp_path / 'git-hooks'
    hooks.mkdir()
    script = hooks / 'post-checkout'
    script.write_text(f'#!/bin/sh\necho "${{GIT_LFS_SKIP_SMUDGE:-unset}}" > "{seen.as_posix()}"\n', encoding='utf-8',
                      newline='\n')
    script.chmod(0o755)
    git(repo, 'config', 'core.hooksPath', hooks.as_posix())
    done = create(repo, 'agent-l1')
    assert done.returncode == 0, done.stderr.decode()
    assert seen.read_text(encoding='utf-8').strip() == '1'
    assert b'LFS files left as pointers' not in done.stderr  # no filter=lfs path in this repo


def test_create_notes_that_lfs_files_stay_pointers_when_the_repo_has_an_lfs_path(repo):
    (repo / 'model.bin').write_bytes(b'not a pointer\n')
    git(repo, 'add', 'model.bin')
    git(repo, 'commit', '-q', '-m', 'asset')
    # the attribute after the file: git-lfs, installed or not, never cleans it; only the note is checked
    (repo / '.gitattributes').write_text('*.bin filter=lfs diff=lfs merge=lfs -text\n', encoding='utf-8')
    git(repo, 'add', '.gitattributes')
    git(repo, 'commit', '-q', '-m', 'lfs')
    done = create(repo, 'agent-l2')
    assert done.returncode == 0, done.stderr.decode()
    assert b'LFS files left as pointers: run `git lfs pull --include <path>` in the worktree' in done.stderr


def test_create_refuses_a_tree_over_its_size_cap_and_makes_no_tree_or_branch(repo):
    big_file(repo, 'asset.bin')
    hook_module = create_module()
    with pytest.raises(hook_module.Refused) as refused:
        hook_module.create(lower_drive(repo), 'agent-s1', max_tree_mb=1, disk_usage=free_disk(500))
    text = str(refused.value)
    assert 'over the cap of 1 MB (MAX_TREE_MB in hooks/worktree-create.py)' in text and hook_module.FIX in text
    assert not (repo / '.claude' / 'worktrees' / 'agent-s1').exists() and branches(repo) == {'main'}
    assert len(git(repo, 'worktree', 'list').splitlines()) == 1


def test_a_size_refusal_goes_to_stderr_under_the_hooks_prefix_with_nothing_on_stdout(repo, monkeypatch, capsys):
    big_file(repo, 'asset.bin')
    hook_module = create_module()
    monkeypatch.setattr(hook_module, 'create', functools.partial(hook_module.create, max_tree_mb=1))
    payload = json.dumps({'hook_event_name': 'WorktreeCreate', 'cwd': lower_drive(repo), 'name': 'agent-s2'})
    monkeypatch.setattr(sys, 'stdin', io.TextIOWrapper(io.BytesIO(payload.encode('utf-8'))))
    assert hook_module.main() == 1
    out, err = capsys.readouterr()
    assert out == '' and err.startswith('Sinter worktree-create: refused: the checkout of HEAD is estimated at 1.5 MB')


def test_create_refuses_when_the_tree_would_leave_its_disk_under_the_free_floor(repo):
    hook_module = create_module()
    asked = []
    with pytest.raises(hook_module.Refused) as refused:
        hook_module.create(lower_drive(repo), 'agent-s3', disk_usage=free_disk(hook_module.MIN_FREE_GB - 1, asked))
    text = str(refused.value)
    assert f'{hook_module.MIN_FREE_GB - 1:.1f} GiB free' in text and hook_module.FIX in text
    assert f'under the floor of {hook_module.MIN_FREE_GB} GiB (MIN_FREE_GB in hooks/worktree-create.py)' in text
    assert [Path(path).resolve() for path in asked] == [repo.resolve()]  # the disk the tree goes on
    assert not (repo / '.claude' / 'worktrees' / 'agent-s3').exists() and branches(repo) == {'main'}


def test_create_makes_the_tree_under_the_cap_and_above_the_floor(repo):
    big_file(repo, 'asset.bin')
    hook_module = create_module()
    path, notes = hook_module.create(lower_drive(repo), 'agent-s4', max_tree_mb=2, min_free_gb=20,
                                     disk_usage=free_disk(21))
    assert (Path(path) / 'asset.bin').is_file() and 'worktree-agent-s4' in branches(repo) and notes == []


def test_resume_by_name_is_never_refused_by_size_or_disk(repo):
    first = made(repo, 'agent-s5')
    hook_module = create_module()
    assert hook_module.create(lower_drive(repo), 'agent-s5', max_tree_mb=0, disk_usage=free_disk(0)) == (str(first), [])


def test_a_leftover_branch_is_measured_by_its_own_tree_not_by_head(repo):
    git(repo, 'switch', '-q', '-c', 'worktree-agent-s6')
    big_file(repo, 'asset.bin')
    git(repo, 'switch', '-q', 'main')
    hook_module = create_module()
    with pytest.raises(hook_module.Refused) as refused:
        hook_module.create(lower_drive(repo), 'agent-s6', max_tree_mb=1, disk_usage=free_disk(500))
    assert 'the checkout of refs/heads/worktree-agent-s6' in str(refused.value)
    assert not (repo / '.claude' / 'worktrees' / 'agent-s6').exists()
    path, _ = hook_module.create(lower_drive(repo), 'agent-s7', max_tree_mb=1, disk_usage=free_disk(500))  # HEAD: small
    assert Path(path).is_dir()


def test_the_floor_counts_the_tree_free_space_just_above_it_less_the_tree_is_refused(repo):
    """j188 review M3: free alone is over the floor; free minus the estimate (1.6 MB) is under it."""
    big_file(repo, 'asset.bin')
    hook_module = create_module()
    with pytest.raises(hook_module.Refused) as refused:
        hook_module.create(lower_drive(repo), 'agent-f1', min_free_gb=1, disk_usage=free_disk(1 + 1 / 1024))
    assert 'after this tree' in str(refused.value) and 'under the floor of 1 GiB' in str(refused.value)
    assert not (repo / '.claude' / 'worktrees' / 'agent-f1').exists() and branches(repo) == {'main'}


def test_a_partial_clone_missing_blobs_is_refused_and_nothing_is_fetched_to_measure(repo, tmp_path):
    """j188 review M1: `ls-tree -l` fetched each missing blob of a partial clone one by one before the decision."""
    git(repo, 'config', 'uploadpack.allowFilter', 'true')
    clone = tmp_path / 'clone'
    git(tmp_path, 'clone', '-q', '--no-checkout', '--filter=blob:none', repo.as_uri(), str(clone))

    def missing() -> list:
        listed = git(clone, 'rev-list', '--objects', '--missing=print', 'HEAD')
        return [line for line in listed.splitlines() if line.startswith('?')]
    before = missing()
    assert len(before) == 2  # .gitignore, base.txt: no blob of HEAD is local
    done = create(clone, 'agent-p1')
    assert done.returncode == 1 and done.stdout == b''
    assert b'partial clone: sizes unknown for 2 files' in done.stderr
    assert b'run this agent in the main folder' in done.stderr
    assert missing() == before  # the estimate fetched none
    assert not (clone / '.claude' / 'worktrees' / 'agent-p1').exists() and branches(clone) == {'main'}


def test_a_hook_run_in_a_test_reads_the_disk_the_test_gives_it_never_the_real_one(repo):
    """j188 review M2: these tests hold on a test machine with little free disk."""
    done = create(repo, 'agent-d1', disk_free_gib=0)
    assert done.returncode == 1 and done.stdout == b'' and b'under the floor of' in done.stderr
    assert not (repo / '.claude' / 'worktrees' / 'agent-d1').exists()
    assert made(repo, 'agent-d2').is_dir()  # the helper's default: plenty free


def test_the_remove_hook_file_runs_as_its_own_process(repo):
    tree = made(repo, 'agent-d4')
    done = hook(REMOVE, repo.parent, process=True, hook_event_name='WorktreeRemove', session_id='s1', cwd=str(repo),
                worktree_path=str(tree))
    assert done.returncode == 0 and not tree.exists(), done.stderr.decode()


@pytest.mark.parametrize('script', [CREATE, REMOVE], ids=['create', 'remove'])
def test_a_refusal_by_the_hook_file_itself_exits_1(repo, script):
    done = hook(script, repo.parent, process=True, session_id='s1', name='agent-d5')  # no cwd
    assert done.returncode == 1 and done.stdout == b'' and b'no cwd' in done.stderr, done.stderr


def test_the_hook_file_itself_makes_a_tree_reading_the_real_disk(repo):
    floor = create_module().MIN_FREE_GB
    if shutil.disk_usage(repo).free < (floor + 1) * 1024 ** 3:
        pytest.skip(f'under {floor + 1} GiB free here: the hook refuses by design')
    done = create(repo, 'agent-d3', disk_free_gib=None)
    assert done.returncode == 0, done.stderr.decode()
    assert Path(done.stdout.decode('utf-8')).is_dir()


# j231: a tree copied from a workspace root holds none of its repositories' code: refused, cd into the repo first.
WORKSPACE_REFUSAL = ('is a workspace folder: a copy of it holds none of its repositories\' code. cd into the repository '
                     'the agent works in (go names it), then start the agent again.')


MARK = '<!-- /sessions agreement for: Robin -->'  # an agreement's first line (sessions_base AGREEMENT_MARK)
NL = chr(10)
CR = chr(13)
WORKSPACE_TEXT = NL.join([MARK, 'Style: workspace', '# Working with the other sessions', ''])


def agreement(root: Path, text: str = '# Working with the other sessions\n') -> None:
    """The sessions agreement a board or project carries: `.claude/rules/sessions.md`, written as given (no newline
    translation: a CRLF case is CRLF on disk)."""
    rules = root / '.claude' / 'rules'
    rules.mkdir(parents=True, exist_ok=True)
    (rules / 'sessions.md').write_bytes(text.encode('utf-8'))


def inner_repo(parent: Path, name: str) -> Path:
    """A repository with one commit in `parent/name` (parents made as needed)."""
    root = parent / name
    root.mkdir(parents=True)
    git(root, 'init', '-q', '-b', 'main')
    git(root, 'config', 'user.email', 'test@example.com')
    git(root, 'config', 'user.name', 'test')
    (root / 'code.txt').write_text('code\n', encoding='utf-8')
    git(root, 'add', '.')
    git(root, 'commit', '-q', '-m', 'code')
    return root


def assert_workspace_refused(workspace: Path, name: str) -> None:
    done = create(workspace, name)
    assert done.returncode == 1 and done.stdout == b''
    text = done.stderr.decode('utf-8')
    assert text.startswith('Sinter worktree-create: ') and WORKSPACE_REFUSAL in text
    assert str(Path(git(workspace, 'rev-parse', '--show-toplevel').strip())) in text
    assert not (workspace / '.claude' / 'worktrees').exists() and branches(workspace) == {'main'}
    assert len(git(workspace, 'worktree', 'list').splitlines()) == 1


def test_create_refuses_a_workspace_root_with_a_style_line_and_makes_nothing(repo):
    agreement(repo, WORKSPACE_TEXT)
    assert_workspace_refused(repo, 'agent-w1')


def test_create_makes_the_tree_when_the_style_line_is_not_right_after_the_agreements_first_line(repo):
    """j231 review M1 (W20): the sessions code reads line 2 alone; a `Style: workspace` line further down is text."""
    agreement(repo, NL.join([MARK, '# Working with the other sessions', '', 'Style: workspace', '']))
    assert made(repo, 'agent-w6').is_dir() and 'worktree-agent-w6' in branches(repo)


def test_create_makes_the_tree_at_an_old_workspace_root_without_a_style_line_as_today(repo):
    """Controller ruling (j231): the Style line alone marks a workspace; repositories below never count."""
    agreement(repo)
    inner_repo(repo, 'app')
    inner_repo(repo, 'group/site')
    assert made(repo, 'agent-w2').is_dir() and 'worktree-agent-w2' in branches(repo)


def test_create_refuses_resume_by_name_of_a_tree_left_at_a_workspace_root(repo):
    agreement(repo, WORKSPACE_TEXT)
    path = repo / '.claude' / 'worktrees' / 'agent-w3'
    git(repo, 'worktree', 'add', '-q', '-b', 'worktree-agent-w3', str(path), 'HEAD')
    (path / 'work.txt').write_text('uncommitted\n', encoding='utf-8')
    before = (git(repo, 'rev-parse', 'worktree-agent-w3'), git(repo, 'worktree', 'list', '--porcelain'),
              sorted(entry.name for entry in path.iterdir()))
    done = create(repo, 'agent-w3')
    assert done.returncode == 1 and done.stdout == b'' and WORKSPACE_REFUSAL in done.stderr.decode('utf-8')
    # j231 review M2 (W21): the tree folder, its files, its branch and git's entry for it left as they were
    after = (git(repo, 'rev-parse', 'worktree-agent-w3'), git(repo, 'worktree', 'list', '--porcelain'),
             sorted(entry.name for entry in path.iterdir()))
    assert after == before and (path / 'work.txt').read_text(encoding='utf-8') == 'uncommitted\n'


def test_create_makes_the_tree_in_an_inner_repository_of_a_workspace_as_today(repo):
    agreement(repo, WORKSPACE_TEXT)
    app = inner_repo(repo, 'app')
    inner_repo(repo, 'site')
    agreement(app)  # its own agreement, no repositories below it
    tree = made(app, 'agent-w4')
    assert tree.parent == Path(git(app, 'rev-parse', '--show-toplevel').strip()) / '.claude' / 'worktrees'
    assert (tree / 'code.txt').is_file() and 'worktree-agent-w4' in branches(app)


def test_create_makes_the_tree_in_a_repo_holding_two_repositories_but_no_agreement(repo):
    inner_repo(repo, 'one')
    inner_repo(repo, 'two')
    assert made(repo, 'agent-p4').is_dir()


def test_workspace_root_is_marked_by_its_agreements_style_line_alone(tmp_path):
    hook_module = create_module()
    root = tmp_path / 'board'
    assert not hook_module.is_workspace_root(str(root))  # no folder
    agreement(root)
    for name in ('a', 'b', 'c'):
        (root / name / '.git').mkdir(parents=True)
    assert not hook_module.is_workspace_root(str(root))  # repositories below never count
    for second, expected in (('Style: per project', False), ('Style: workspace  ', True), ('Style:workspace', True),
                             ('Style: workspaces', False)):
        for newline in (NL, CR + NL):  # W21: CRLF on disk reads the same
            agreement(root, newline.join([MARK, second, 'More.', '']))
            assert hook_module.is_workspace_root(str(root)) is expected, (second, newline)
    agreement(root, NL.join(['Intro.', 'Style: workspace', 'More.', '']))
    assert not hook_module.is_workspace_root(str(root))  # no agreement mark on line 1


def sessions_agreement():
    import sys as system
    folder = str(Path(__file__).resolve().parent.parent / 'skills' / 'sessions' / 'skill')
    if folder not in system.path:
        system.path.insert(0, folder)
    import sessions_agreement as module
    return module


def test_the_hooks_own_style_read_agrees_with_the_sessions_code_on_every_case():
    """W20 parity: the hook's local mirror (used when the sessions skill cannot load) vs agreement_style."""
    agreements = sessions_agreement()
    template = '# Working with the other sessions' + NL + 'Run <script>.' + NL
    workspace = agreements.render_agreement(template, 'Robin', 'sessions.py', '', style=agreements.WORKSPACE)
    per_project = agreements.render_agreement(template, 'Robin', 'sessions.py', '## This project' + NL + 'Style: workspace')
    cases = {
        'rendered workspace': (workspace, True),
        'rendered per project, a Style line in its own part': (per_project, False),
        'rendered workspace, CRLF': (workspace.replace(NL, CR + NL), True),
        'no space': (NL.join([MARK, 'Style:workspace', '']), True),
        'indented': (NL.join([MARK, '  Style: workspace', '']), True),
        'line 4': (NL.join([MARK, 'Text.', '', 'Style: workspace', '']), False),
        'no mark': (NL.join(['Style: workspace', '']), False),
        'BOM before the mark': (chr(0xFEFF) + workspace, False),
        'split over two lines': (NL.join([MARK, 'Style:', 'workspace', '']), False),
        'mark alone': (MARK, False),
        'other value': (NL.join([MARK, 'Style: workspaces', '']), False),
    }
    hook_module = create_module()
    for name, (text, expected) in cases.items():
        assert (agreements.agreement_style(text) == agreements.WORKSPACE) is expected, name
        assert hook_module.style_is_workspace(text) is expected, name


def test_the_hook_reads_the_style_with_the_sessions_code_when_it_loads_else_its_own_mirror(tmp_path):
    """Design D2: import as worktree-remove.py's from_the_skill does; a hook copied alone keeps its local read."""
    beside = create_module()
    assert beside.workspace_reader() is not beside.style_is_workspace
    assert beside.workspace_reader()(WORKSPACE_TEXT) is True
    alone = tmp_path / 'hooks' / 'worktree-create.py'
    alone.parent.mkdir()
    shutil.copyfile(CREATE, alone)
    spec = importlib.util.spec_from_file_location('worktree_create_alone', alone)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.workspace_reader() is module.style_is_workspace


def test_an_installed_style_reader_that_raises_falls_back_to_the_hooks_own_read(repo, tmp_path):
    # j232 review M2 (W23): the loaded agreement_style's call is guarded too; a raise never refuses a create
    hooks = tmp_path / 'config' / 'hooks'
    hooks.mkdir(parents=True)
    copied = hooks / 'worktree-create.py'
    shutil.copyfile(CREATE, copied)
    skill = tmp_path / 'config' / 'skills' / 'sessions'
    skill.mkdir(parents=True)
    (skill / 'sessions_agreement.py').write_text(
        "WORKSPACE = 'workspace'" + NL + NL + NL + 'def agreement_style(text):' + NL
        + "    raise RuntimeError('an older install')" + NL, encoding='utf-8')
    for part in ('sessions_room.py', 'sessions_links.py', 'git_start.py', 'sessions_tree_repo.py',
                 'sessions_land_hooks.py'):  # an install holds the whole skill: what the hook asks of it
        shutil.copyfile(CREATE.parents[1] / 'skills' / 'sessions' / 'skill' / part, skill / part)
    agreement(repo)  # per project: the reader is called, raises, the mirror says not a workspace
    done = hook(copied, repo.parent, PLENTY_GIB, hook_event_name='WorktreeCreate', session_id='s1',
                cwd=lower_drive(repo), name='agent-w7')
    assert done.returncode == 0, done.stderr.decode()
    assert Path(done.stdout.decode('utf-8')).is_dir() and 'worktree-agent-w7' in branches(repo)
    agreement(repo, WORKSPACE_TEXT)  # a workspace: the mirror refuses, as the sessions code would
    refused = hook(copied, repo.parent, PLENTY_GIB, hook_event_name='WorktreeCreate', session_id='s1',
                   cwd=lower_drive(repo), name='agent-w8')
    assert refused.returncode == 1 and WORKSPACE_REFUSAL in refused.stderr.decode('utf-8')


@pytest.mark.parametrize('linked', ['.claude', '.claude/worktrees', '.claude/worktrees/agent-l1'])
def test_create_makes_no_tree_where_a_link_leads_out_of_the_project(repo, tmp_path, linked):
    away = tmp_path / 'away'
    away.mkdir()
    link = repo / linked
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == 'nt':
        import _winapi
        _winapi.CreateJunction(str(away), str(link))
    else:
        link.symlink_to(away, target_is_directory=True)
    done = create(repo, 'agent-l1')
    assert done.returncode == 1 and b'links out of the project' in done.stderr
    assert not list(away.iterdir()) and 'worktree-agent-l1' not in branches(repo)


def leaves_a_mark(at: Path, mark: Path, out: str = '') -> str:
    """A program git can be told to start: it writes `mark`."""
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(f'#!/bin/sh\necho ran > "{mark.as_posix()}"\n{out}\n', encoding='utf-8', newline='\n')
    at.chmod(0o755)
    return at.as_posix()


@pytest.mark.parametrize('named', ['.husky', 'whole path'])
def test_create_runs_no_hook_from_a_folder_a_commit_can_change(repo, tmp_path, named):
    mark = tmp_path / 'ran'
    leaves_a_mark(repo / '.husky' / 'post-checkout', mark)
    git(repo, 'config', 'core.hooksPath', '.husky' if named == '.husky' else (repo / '.husky').as_posix())
    done = create(repo, 'agent-h1')
    assert done.returncode == 0 and b'left out' in done.stderr, done.stderr.decode()
    assert not mark.exists()


def test_create_in_a_repository_inside_the_project_runs_no_hook_of_its_own(repo, tmp_path):
    inner, mark = inner_repo(repo, 'inner'), tmp_path / 'ran'
    leaves_a_mark(inner / '.git' / 'hooks' / 'post-checkout', mark)
    done = create(inner, 'agent-h2')
    assert done.returncode == 0 and b'left out' in done.stderr, done.stderr.decode()
    assert not mark.exists() and Path(done.stdout.decode('utf-8')).is_dir()


def test_create_starts_no_program_of_the_config_for_its_questions(repo, tmp_path):
    mark = tmp_path / 'ran'
    git(repo, 'config', 'core.fsmonitor', leaves_a_mark(tmp_path / 'watch.sh', mark))
    assert create(repo, 'agent-h3').returncode == 0
    assert not mark.exists()


@pytest.mark.parametrize('key', ['filter.x.smudge', 'filter.x.process', 'filter.lfs.smudge', 'lfs.extension.x.clean',
                                 'hook.x.command'])
def test_create_refuses_a_repository_inside_the_project_whose_config_names_a_program_for_files(repo, key):
    inner = inner_repo(repo, 'inner')
    git(inner, 'config', key, 'sh ./own.sh')
    done = create(inner, 'agent-f1')
    assert done.returncode == 1 and key.encode() in done.stderr
    assert not (inner / '.claude' / 'worktrees' / 'agent-f1').exists() and 'worktree-agent-f1' not in branches(inner)


def test_a_linked_work_tree_as_the_project_is_judged_like_a_repository_of_its_own(repo, tmp_path, monkeypatch):
    side, module = tmp_path / 'side', create_module()
    git(repo, 'worktree', 'add', '-q', str(side))
    git(repo, 'config', 'filter.x.smudge', 'sh ./own.sh')
    monkeypatch.setenv('CLAUDE_PROJECT_DIR', str(side))
    for led_to in (None, repo / '.git'):  # as git wrote it, then to a store whose own word is that it is a main one
        if led_to is not None:
            (side / '.git').unlink()  # git hides it: Windows refuses to write over it
            (side / '.git').write_text(f'gitdir: {led_to.as_posix()}\n', encoding='utf-8')
        said = module.from_the_skill('sessions_tree_repo').look(str(side)).refusal('Nothing is made')
        assert 'filter.x.smudge' in said and 'main folder' in said


def test_create_runs_no_hook_from_a_folder_that_lies_elsewhere_seen_from_the_new_tree(repo, tmp_path):
    mark = tmp_path / 'ran'
    leaves_a_mark(repo / '.claude' / 'worktrees' / 'hooks' / 'post-index-change', mark)
    git(repo, 'config', 'core.hooksPath', '../hooks')
    done = create(repo, 'agent-h5')
    assert done.returncode == 0 and not mark.exists(), done.stderr.decode()


def test_create_runs_the_stores_own_hook_when_the_setting_names_that_folder(repo, tmp_path):
    mark = tmp_path / 'ran'
    leaves_a_mark(repo / '.git' / 'hooks' / 'reference-transaction', mark)
    git(repo, 'config', 'core.hooksPath', '.git/hooks')
    done = create(repo, 'agent-h6')
    assert done.returncode == 0 and mark.exists() and b'left out' not in done.stderr, done.stderr.decode()


def test_a_landing_tree_in_the_store_brings_no_hook(repo, tmp_path):
    hooks = create_module().from_the_skill('sessions_land_hooks')
    tree = repo / '.git' / 'sinter-land' / 'tree-x'
    git(repo, 'config', 'core.hooksPath', '../hooks')
    assert hooks.OFF[1] in hooks.choice(repo, tree).options
    git(repo, 'config', '--unset', 'core.hooksPath')
    assert hooks.OFF[1] not in hooks.choice(repo, tree).options


def test_create_says_nothing_of_a_hooks_folder_with_no_hook_for_a_tree(repo):
    (repo / '.husky' / '_').mkdir(parents=True)
    for name in ('pre-commit', '_/pre-commit', '_/post-checkout'):  # husky's `_` holds a file for each hook
        (repo / '.husky' / name).write_text('', encoding='utf-8')
    git(repo, 'config', 'core.hooksPath', '.husky/_')
    done = create(repo, 'agent-h4')
    assert done.returncode == 0 and b'left out' not in done.stderr, done.stderr.decode()


def test_create_makes_a_tree_in_a_repository_inside_the_project_with_git_lfs_lines(repo):
    inner = inner_repo(repo, 'inner')
    for part, line in (('clean', 'git-lfs clean -- %f'), ('smudge', 'git-lfs smudge -- %f'),
                       ('process', 'git-lfs filter-process'), ('required', 'true')):
        git(inner, 'config', f'filter.lfs.{part}', line)
    assert made(inner, 'agent-f2').is_dir()


def test_create_looks_for_links_again_right_before_the_tree_is_made(repo, tmp_path):
    away, folder, module = tmp_path / 'away', repo / '.claude' / 'worktrees', create_module()
    away.mkdir()
    folder.mkdir(parents=True)

    def swapping(path):  # the disk is asked after the first look
        folder.rmdir()
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(away), str(folder))
        else:
            folder.symlink_to(away, target_is_directory=True)
        return SimpleNamespace(free=PLENTY_GIB * 1024 ** 3)
    with pytest.raises(module.Refused, match='links out of the project'):
        module.create(str(repo), 'agent-l2', disk_usage=swapping)
    assert not list(away.iterdir()) and 'worktree-agent-l2' not in branches(repo)


def test_remove_takes_a_clean_unchanged_worktree_and_its_branch(repo):
    path = made(repo, 'agent-r1')
    done = remove(repo, path)
    assert done.returncode == 0, done.stderr.decode()
    assert not path.exists() and 'worktree-agent-r1' not in branches(repo)


def test_remove_keeps_a_dirty_worktree_and_says_why_on_one_line_without_failing(repo):
    path = made(repo, 'agent-r2')
    (path / 'notes.txt').write_text('never committed\n', encoding='utf-8')
    done = remove(repo, path)
    assert done.returncode == 0 and b'kept' in done.stderr and b'uncommitted' in done.stderr
    assert done.stderr.decode().count('\n') == 1  # one line: the reason, whatever git printed
    assert (path / 'notes.txt').is_file() and 'worktree-agent-r2' in branches(repo)


def test_remove_keeps_work_a_git_setting_hides_from_status(repo):
    path = made(repo, 'agent-r21')
    git(repo, 'config', 'status.showUntrackedFiles', 'no')
    (path / 'notes.txt').write_text('never committed\n', encoding='utf-8')
    done = remove(repo, path)
    assert b'uncommitted' in done.stderr and (path / 'notes.txt').is_file()


@pytest.mark.parametrize('mark', ['--skip-worktree', '--assume-unchanged'])
def test_remove_keeps_a_file_git_is_told_not_to_look_at_unless_it_is_not_there(repo, mark):
    edited, sparse = made(repo, 'agent-r22'), made(repo, 'agent-r23')
    for path in (edited, sparse):
        git(path, 'update-index', mark, 'base.txt')
    (edited / 'base.txt').write_text('an edit status never shows\n', encoding='utf-8')
    (sparse / 'base.txt').unlink()
    assert b'told not to look at' in remove(repo, edited).stderr and (edited / 'base.txt').is_file()
    remove(repo, sparse)
    assert not sparse.exists()


def test_remove_keeps_a_worktree_whose_commits_are_on_no_other_branch(repo):
    path = made(repo, 'agent-r3')
    commit(path, 'done.txt')
    done = remove(repo, path)
    assert done.returncode == 0 and b'1 commit(s) not reachable from any other branch' in done.stderr
    assert path.is_dir() and 'worktree-agent-r3' in branches(repo)


def test_remove_keeps_a_worktree_with_a_commit_only_its_own_reference_names(repo):
    path = made(repo, 'agent-r25')
    aside = git(path, 'commit-tree', 'HEAD^{tree}', '-p', 'HEAD', '-m', 'kept aside').strip()
    git(path, 'update-ref', 'refs/worktree/kept', aside)
    done = remove(repo, path)
    assert done.returncode == 0 and b'refs/worktree/kept' in done.stderr, done.stderr
    assert git(path, 'rev-parse', 'refs/worktree/kept').strip() == aside


def test_remove_takes_one_whose_commits_are_merged(repo):
    path = made(repo, 'agent-r4')
    commit(path, 'done.txt')
    git(repo, 'merge', '-q', '--ff-only', 'worktree-agent-r4')
    assert remove(repo, path).returncode == 0
    assert not path.exists() and 'worktree-agent-r4' not in branches(repo)


def test_remove_keeps_commits_a_detached_main_tree_head_alone_reaches(repo):
    path = made(repo, 'agent-r5')
    commit(path, 'done.txt')
    git(repo, 'switch', '-q', '--detach', 'worktree-agent-r5')  # main tree mid-rebase or bisect: HEAD off any branch
    done = remove(repo, path)
    assert done.returncode == 0 and b'not reachable from any other branch' in done.stderr
    assert path.is_dir() and 'worktree-agent-r5' in branches(repo)


@pytest.mark.skipif(sys.platform != 'win32', reason='junctions are Windows only')
def test_remove_leaves_what_a_junction_in_the_tree_leads_to(repo, tmp_path):
    import _winapi
    path = made(repo, 'agent-r24')
    kept = tmp_path / 'kept'
    kept.mkdir()
    (kept / 'file.txt').write_text('mine', encoding='utf-8')
    assert Path(os.path.realpath(path)).is_relative_to(os.path.realpath(tmp_path))  # nothing else can be emptied
    _winapi.CreateJunction(str(kept), str(path / 'target'))
    done = remove(repo, path)
    assert (kept / 'file.txt').is_file() and not path.exists(), done.stderr.decode()


def test_remove_keeps_a_worktree_with_ignored_files_that_are_not_build_output(repo):
    path = made(repo, 'agent-r6')
    (path / 'temp').mkdir()
    (path / 'temp' / 'x.md').write_text('a review report\n', encoding='utf-8')
    done = remove(repo, path)
    assert done.returncode == 0 and b'kept' in done.stderr and b'temp/' in done.stderr
    assert (path / 'temp' / 'x.md').is_file() and 'worktree-agent-r6' in branches(repo)


def test_remove_takes_a_worktree_whose_only_ignored_files_are_build_output(repo):
    path = made(repo, 'agent-r7')
    (path / 'target').mkdir()
    (path / 'target' / 'out.bin').write_bytes(b'0')
    done = remove(repo, path)
    assert done.returncode == 0, done.stderr.decode()
    assert not path.exists() and 'worktree-agent-r7' not in branches(repo)


def test_remove_keeps_a_worktree_with_a_repository_in_its_build_output(repo):
    path = made(repo, 'agent-r24')
    inner = path / 'target' / 'deep' / 'inner'
    inner.mkdir(parents=True)
    git(inner, 'init', '-q')
    assert b'kept' in remove(repo, path).stderr and (inner / '.git').is_dir()


@pytest.mark.skipif(sys.platform == 'win32', reason='Windows has no such file name')
@pytest.mark.parametrize('name', [b'caf\xe9.txt', b'cr\rname.txt'])
def test_remove_keeps_a_skipped_file_whose_name_does_not_decode(repo, name):
    path = made(repo, 'agent-r25')
    odd = os.path.join(os.fsencode(path), name)
    with open(odd, 'wb') as out:
        out.write(b'one')
    git(path, 'add', '.')
    git(path, 'commit', '-q', '-m', 'odd name')
    git(repo, 'merge', '-q', '--ff-only', 'worktree-agent-r25')
    git(path, 'update-index', '--skip-worktree', os.fsdecode(name))
    with open(odd, 'wb') as out:
        out.write(b'an edit')
    remove(repo, path)
    assert os.path.exists(odd)


def test_remove_keeps_a_worktree_off_its_own_branch(repo):
    path = made(repo, 'agent-r8')
    git(path, 'switch', '-q', '-c', 'side')
    done = remove(repo, path)
    assert done.returncode == 0 and b'not on its own branch' in done.stderr
    assert path.is_dir() and {'side', 'worktree-agent-r8'} <= branches(repo)


def test_remove_keeps_a_worktree_on_a_detached_head(repo):
    path = made(repo, 'agent-r9')
    git(path, 'switch', '-q', '--detach')
    commit(path, 'detached.txt')
    done = remove(repo, path)
    assert done.returncode == 0 and b'kept' in done.stderr
    assert (path / 'detached.txt').is_file()


def test_remove_keeps_commits_made_on_a_detached_head_and_left_behind(repo):
    path = made(repo, 'agent-r10')
    git(path, 'switch', '-q', '--detach')
    commit(path, 'detached.txt')
    git(path, 'switch', '-q', 'worktree-agent-r10')  # back on its branch: the commit lives in its HEAD log alone
    done = remove(repo, path)
    assert done.returncode == 0 and b'1 commit(s) not reachable from any other branch' in done.stderr
    assert path.is_dir() and 'worktree-agent-r10' in branches(repo)


def test_remove_keeps_a_locked_worktree_and_its_lock(repo):
    path = made(repo, 'agent-r11')
    git(repo, 'worktree', 'lock', '--reason', 'held on purpose', str(path))
    done = remove(repo, path)
    assert done.returncode == 0 and b'kept' in done.stderr and b'locked' in done.stderr
    assert path.is_dir() and 'locked held on purpose' in git(repo, 'worktree', 'list', '--porcelain')


@pytest.mark.skipif(sys.platform != 'win32', reason='only Windows stops a delete at a file a program holds open')
def test_remove_stopped_part_way_says_partly_deleted_not_kept(repo):
    path = made(repo, 'agent-r12')
    (path / 'target').mkdir()
    held = path / 'target' / 'held.bin'
    held.write_bytes(b'0')
    with held.open('rb'):
        done = remove(repo, path)
    assert done.returncode == 0 and b'partly deleted' in done.stderr and b'kept' not in done.stderr
    assert done.stderr.decode().count('\n') == 1
    assert 'worktree-agent-r12' in branches(repo)


@pytest.mark.parametrize('key, out', [('core.fsmonitor', ''), ('filter.x.clean', 'cat')])
def test_remove_asks_by_the_main_trees_record_not_by_the_folders_git_file(repo, tmp_path, key, out):
    path, mark, own = made(repo, 'agent-r26'), tmp_path / 'ran', tmp_path / 'own'
    shutil.copytree(repo / '.git', own)
    git(tmp_path, 'config', '--file', str(own / 'config'), key, leaves_a_mark(tmp_path / 'own.sh', mark, out))
    (own / 'info' / 'attributes').write_text('* filter=x\n', encoding='utf-8')
    (path / '.git').unlink()  # git hides it: Windows refuses to write over it
    (path / '.git').write_text(f'gitdir: {(own / "worktrees" / "agent-r26").as_posix()}\n', encoding='utf-8')
    os.utime(path / 'base.txt', (1, 1))  # its time differs from the index: git reads the file again
    done = remove(repo, path)
    assert not mark.exists() and b'kept' in done.stderr, done.stderr.decode()
    assert path.is_dir() and 'worktree-agent-r26' in branches(repo)


def test_remove_keeps_a_tree_whose_repository_names_a_program_for_files(repo):
    inner = inner_repo(repo, 'inner')
    path = made(inner, 'agent-r27')
    git(inner, 'config', 'filter.x.clean', 'sh ./own.sh')
    done = remove(inner, path)
    assert b'kept' in done.stderr and b'filter.x.clean' in done.stderr and path.is_dir()
    git(inner, 'config', '--unset', 'filter.x.clean')
    remove(inner, path)
    assert not path.exists()


@pytest.mark.parametrize('verb', ['status', 'ls-files', 'reflog', 'rev-list'])
def test_remove_takes_nothing_when_a_git_call_fails(repo, verb):
    path = made(repo, 'agent-r28')
    commit(path, 'work.txt')
    lost = git(path, 'rev-parse', 'HEAD').strip()
    git(path, 'reset', '-q', '--hard', 'HEAD~1')  # the commit lives in the logs alone

    def failing(module):
        real = module.git

        def one_fails(where, *args, **more):
            if verb in args or verb == 'reflog' and '-g' in args:
                return subprocess.CompletedProcess(args, 128, '', 'fatal: unable to start')
            return real(where, *args, **more)
        module.git = one_fails
    data = json.dumps({'cwd': str(repo), 'worktree_path': str(path)}).encode('utf-8')
    done = run_script(REMOVE, data, cwd=repo.parent, patch=failing)
    assert done.returncode == 0 and b'kept' in done.stderr and b'failed' in done.stderr, done.stderr.decode()
    assert path.is_dir() and lost in git(repo, 'log', '-g', '--format=%H', 'worktree-agent-r28')


def test_remove_refuses_a_payload_without_cwd(repo):
    path = made(repo, 'agent-r13')
    done = hook(REMOVE, repo.parent, hook_event_name='WorktreeRemove', session_id='s1', worktree_path=str(path))
    assert done.returncode == 1 and b'cwd' in done.stderr
    assert path.is_dir() and 'worktree-agent-r13' in branches(repo)


@pytest.mark.parametrize('where', ['beside', 'other-folder', 'climbs-out'])
def test_remove_refuses_a_worktree_outside_claude_worktrees_and_touches_nothing(repo, tmp_path, where):
    outside = {'beside': tmp_path / 'agent-o1', 'other-folder': repo / '.claude' / 'other' / 'agent-o1',
               'climbs-out': repo / '.claude' / 'other' / 'agent-o1'}[where]
    git(repo, 'worktree', 'add', '-q', '-b', 'worktree-agent-o1', str(outside), 'HEAD')
    given = repo / '.claude' / 'worktrees' / '..' / 'other' / 'agent-o1' if where == 'climbs-out' else outside
    done = remove(repo, given)
    assert done.returncode == 1 and b'refused' in done.stderr
    assert outside.is_dir() and 'worktree-agent-o1' in branches(repo)


def test_remove_refuses_a_plain_folder_under_claude_worktrees(repo):
    folder = repo / '.claude' / 'worktrees' / 'agent-p1'
    folder.mkdir(parents=True)
    (folder / 'keep.txt').write_text('not a worktree\n', encoding='utf-8')
    done = remove(repo, folder)
    assert done.returncode == 1 and (folder / 'keep.txt').is_file()
