"""j971: a Pi worker's clone holds the repository it was started in and no other; its context files stay in it."""
import os
import sys
from pathlib import Path

import pytest

import sessions_pi_clone as pi_clone
import sessions_pi_runner as runner
from sessions_base import Refusal
from test_pi_runner import git

FILE = ('-c', 'protocol.file.allow=always')


def made(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True)
    git(folder, 'init', '-q', '-b', 'main')
    git(folder, 'config', 'user.name', 'a')
    git(folder, 'config', 'user.email', 'a@example.invalid')
    (folder / name).write_text('made-up', encoding='utf-8')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'a')
    return folder


@pytest.fixture
def two(tmp_path):
    """The project and another repository beside it."""
    return made(tmp_path / 'project', 'mine.txt'), made(tmp_path / 'other', 'theirs.txt')


def held(folder: Path, tmp_path: Path) -> set[str]:
    clone = tmp_path / 'state' / 'work' / folder.name
    top, head = pi_clone.repo_head(folder)
    pi_clone.make_clone(top, clone, head, dict(os.environ), room=False)
    return {path.name for path in clone.iterdir()} - {'.git', '.gitmodules', 'part'}


def folder_link(at: Path, target: Path) -> None:
    if sys.platform == 'win32':
        import _winapi
        _winapi.CreateJunction(str(target), str(at))
    else:
        at.symlink_to(target, target_is_directory=True)


def pointer(sub: Path, other: Path) -> None:
    (sub / '.git').write_text(f'gitdir: {(other / ".git").as_posix()}\n', encoding='utf-8')


def made_up_record(sub: Path, other: Path) -> None:
    record = sub / 'fake' / 'worktrees' / 'x'
    record.mkdir(parents=True)
    (record / 'HEAD').write_text(git(other, 'rev-parse', 'HEAD') + '\n', encoding='utf-8')
    (record / 'commondir').write_text((other / '.git').as_posix() + '\n', encoding='utf-8')
    (record / 'gitdir').write_text((sub / '.git').as_posix() + '\n', encoding='utf-8')
    (sub / '.git').write_text(f'gitdir: {record.as_posix()}\n', encoding='utf-8')


def folder_with_common(sub: Path, other: Path) -> None:
    (sub / '.git').mkdir()
    (sub / '.git' / 'HEAD').write_text(git(other, 'rev-parse', 'HEAD') + '\n', encoding='utf-8')
    (sub / '.git' / 'commondir').write_text((other / '.git').as_posix() + '\n', encoding='utf-8')


def network(sub: Path, _other: Path) -> None:
    (sub / '.git').write_text('gitdir: //made-up.invalid/share/.git\n', encoding='utf-8')


@pytest.mark.parametrize('name', [pointer, made_up_record, folder_with_common, network])
def test_a_folder_that_names_another_repository_is_refused(two, tmp_path, name):
    project, other = two
    sub = project / 'sub'
    sub.mkdir()
    name(sub, other)
    with pytest.raises(Refusal, match='no git store of its own'):
        pi_clone.repo_head(sub)
    with pytest.raises(Refusal, match='no git store of its own'):
        pi_clone.make_clone(sub, tmp_path / 'state' / 'work' / 'x', 'HEAD', dict(os.environ), room=False)


def parts_linked(sub: Path, other: Path) -> None:
    (sub / '.git').mkdir()
    (sub / '.git' / 'HEAD').write_text('ref: refs/heads/main\n', encoding='utf-8')
    for name in ('objects', 'refs'):
        folder_link(sub / '.git' / name, other / '.git' / name)


def one_branch_folder_linked(sub: Path, other: Path) -> None:
    git(sub, 'init', '-q', '-b', 'x/main')
    folder_link(sub / '.git' / 'refs' / 'heads' / 'x', other / '.git' / 'refs' / 'heads')


def borrowed(sub: Path, other: Path) -> None:
    git(sub, 'init', '-q')
    (sub / '.git' / 'objects' / 'info' / 'alternates').write_text((other / '.git' / 'objects').as_posix() + '\n',
                                                                  encoding='utf-8')
    (sub / '.git' / 'HEAD').write_text(git(other, 'rev-parse', 'HEAD') + '\n', encoding='utf-8')


@pytest.mark.parametrize('make, why', [(parts_linked, 'is a link'), (one_branch_folder_linked, 'is a link'),
                                       (borrowed, 'git repack')])
def test_a_store_with_parts_of_another_is_refused(two, tmp_path, make, why):
    project, other = two
    sub = project / 'sub'
    sub.mkdir()
    make(sub, other)
    with pytest.raises(Refusal, match=why):
        pi_clone.repo_head(sub)


def test_a_commit_on_no_branch_of_a_shallow_repository_is_cloned(two, tmp_path):
    project, _other = two
    (project / 'two.txt').write_text('x', encoding='utf-8')
    git(project, 'add', '-A')
    git(project, 'commit', '-q', '-m', 'b')
    shallow = tmp_path / 'shallow'
    git(tmp_path, 'clone', '-q', '--depth', '1', project.as_uri(), str(shallow))
    git(shallow, 'config', 'user.name', 'a')
    git(shallow, 'config', 'user.email', 'a@example.invalid')
    git(shallow, 'worktree', 'add', '-q', '--detach', str(tmp_path / 'side'))
    (tmp_path / 'side' / 'only-here.txt').write_text('x', encoding='utf-8')
    git(tmp_path / 'side', 'add', '-A')
    git(tmp_path / 'side', 'commit', '-q', '-m', 'on no branch')
    assert held(tmp_path / 'side', tmp_path) == {'mine.txt', 'two.txt', 'only-here.txt'}


def test_an_older_clone_of_another_repository_is_known_by_its_objects(two, tmp_path):
    project, other = two
    git(tmp_path, 'clone', '-q', '--shared', str(other), str(tmp_path / 'old'))
    with pytest.raises(Refusal, match='without --resume'):
        pi_clone.refuse_other_objects(tmp_path / 'old', str(project / '.git'))
    assert pi_clone.refuse_other_objects(tmp_path / 'old', str(other / '.git'))
    (tmp_path / 'old' / '.git' / 'objects' / 'info' / 'alternates').unlink()  # as a clone of a shallow one is made
    with pytest.raises(Refusal, match='without --resume'):
        pi_clone.refuse_older_clone(tmp_path / 'old', str(project / '.git'))
    (project / '.git' / 'shallow').write_text('', encoding='utf-8')
    pi_clone.refuse_older_clone(tmp_path / 'old', str(project / '.git'))


def test_a_store_inside_the_store_is_refused_before_the_clone(two, tmp_path):
    project, other = two
    (project / '.git' / '.git').write_text(f'gitdir: {(other / ".git").as_posix()}\n', encoding='utf-8')
    with pytest.raises(Refusal, match='would read that one'):
        pi_clone.make_clone(project, tmp_path / 'clone', 'HEAD', dict(os.environ))
    assert not (tmp_path / 'clone').exists()


def test_a_submodule_with_a_worktrees_folder_in_its_name_is_cloned(two, tmp_path):
    project, other = two
    git(project, *FILE, 'submodule', 'add', '-q', '--name', 'worktrees/part', str(other), 'part')
    assert held(project / 'part', tmp_path) == {'theirs.txt'}


def test_another_work_tree_in_the_config_and_a_store_set_apart_are_refused(two, tmp_path):
    project, other = two
    git(project, 'config', 'core.worktree', other.as_posix())
    with pytest.raises(Refusal, match='core.worktree'):
        pi_clone.repo_head(project)
    apart = tmp_path / 'apart'
    git(tmp_path, 'init', '-q', '--separate-git-dir', str(tmp_path / 'store'), str(apart))
    with pytest.raises(Refusal, match='no git store of its own'):
        pi_clone.repo_head(apart)


def test_worktrees_and_submodules_are_cloned_with_their_own_files(two, tmp_path):
    project, other = two
    git(project, 'worktree', 'add', '-q', '--detach', str(project / 'near'))
    git(other, 'worktree', 'add', '-q', str(project / 'far'))
    git(tmp_path, 'clone', '-q', '--bare', str(other), str(tmp_path / 'bare.git'))
    git(tmp_path / 'bare.git', 'worktree', 'add', '-q', str(tmp_path / 'of-bare'))
    (project / 'near' / 'only-here.txt').write_text('x', encoding='utf-8')
    git(project / 'near', 'add', '-A')
    git(project / 'near', 'commit', '-q', '-m', 'on no branch')
    git(project, *FILE, 'submodule', 'add', '-q', str(other), 'part')
    git(project, 'commit', '-q', '-m', 'part')
    git(project, 'worktree', 'add', '-q', str(tmp_path / 'side'))
    git(tmp_path / 'side', *FILE, 'submodule', 'update', '-q', '--init')
    assert held(project, tmp_path) == {'mine.txt'}
    assert held(project / 'near', tmp_path) == {'mine.txt', 'only-here.txt'}
    for number, folder in enumerate((project / 'far', tmp_path / 'of-bare', project / 'part', tmp_path / 'side' / 'part')):
        assert held(folder, tmp_path / str(number)) == {'theirs.txt'}


LINKS = [('../../secret.txt', False), ('docs/../../secret.txt', False), ('docs/out', False), ('CLAUDE.md', True),
         ('docs/in.md', True), ('docs/../gone.md', True)]


@pytest.mark.parametrize('target, stays', LINKS)
def test_a_context_file_that_leads_out_of_the_clone_starts_no_round(tmp_path, monkeypatch, target, stays):
    clone = tmp_path / 'clone'
    (clone / 'docs').mkdir(parents=True)
    for name in ('CLAUDE.md', 'docs/in.md'):
        (clone / name).write_text('x', encoding='utf-8')
    try:
        os.symlink(tmp_path / 'secret.txt', clone / 'docs' / 'out')
        os.symlink(target, clone / 'AGENTS.md')
    except OSError:
        pytest.skip('no right to make links here')
    monkeypatch.setattr(runner, 'PI_COMMAND', [sys.executable, '-c', 'pass'])
    monkeypatch.setattr(runner, 'WORKER_MD', tmp_path / 'gone.md')  # what stops the round after this check
    worker = runner._Runner(tmp_path / 'state', 'j7-1')
    worker.record = {'clone': str(clone), 'brief': str(tmp_path / 'brief.md'), 'piModel': 'a/b', 'thinking': 'off'}
    with pytest.raises(runner._Ended) as ended:
        worker.pi_round(False, tmp_path / 'brief.md')
    assert ('gone.md' if stays else 'leads out of the Pi clone') in ended.value.reason
