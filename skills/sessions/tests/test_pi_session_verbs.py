"""Pi sessions plan R7 (j353 T4b, part 1): the tree room check lives in sessions_room; hooks/worktree-create.py loads it
as it loads sessions code, and refuses a tree when the module is missing (install incomplete). Real git repositories:
target sessions-git. Temp roots only; no machine or user git config."""
import importlib.util
import shutil
from pathlib import Path

import pytest

import sessions_pi_clone as pi_clone
import sessions_room
from helpers import git, git_project

HOOK = Path(__file__).resolve().parents[3] / 'hooks' / 'worktree-create.py'


def load_hook(path=HOOK, name='worktree_create_for_room'):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def repo(tmp_path, monkeypatch):
    folder = git_project(tmp_path, monkeypatch)
    for key, value in (('user.name', 'Room Tester'), ('user.email', 'room.tester@example.invalid'),
                       ('commit.gpgsign', 'false')):
        git(folder, 'config', key, value)
    (folder / 'a.txt').write_text('x' * 4000, encoding='utf-8')
    git(folder, 'add', '.')
    assert git(folder, 'commit', '-q', '-m', 'base').returncode == 0
    return folder


class Disk:
    def __init__(self, free):
        self.free = free


def test_worktree_create_hook_still_checks_room(repo, monkeypatch):
    hook, asked = load_hook(), []
    real = sessions_room.check_room

    def spied(*args, **kwargs):
        asked.append(args[:2])
        return real(*args, **kwargs)
    monkeypatch.setattr(sessions_room, 'check_room', spied)
    with pytest.raises(hook.Refused) as refused:
        hook.create(str(repo), 'agent-cap', max_tree_mb=0.001)
    text = str(refused.value)
    assert 'over the cap of 0.001 MB (MAX_TREE_MB in hooks/worktree-create.py)' in text and hook.FIX in text
    with pytest.raises(hook.Refused) as refused:
        hook.create(str(repo), 'agent-disk', disk_usage=lambda root: Disk(hook.MIN_FREE_GB * sessions_room.GB - 1))
    assert f'under the floor of {hook.MIN_FREE_GB} GiB (MIN_FREE_GB in hooks/worktree-create.py)' in str(refused.value)
    assert [rev for _, rev in asked] == ['HEAD', 'HEAD']
    assert not (repo / '.claude' / 'worktrees' / 'agent-cap').exists()
    path, _ = hook.create(str(repo), 'agent-ok', disk_usage=lambda root: Disk(10 ** 15))
    assert Path(path).is_dir() and len(asked) == 3
    shared = sessions_room.checkout_bytes(str(repo), 'HEAD', hook.FIX)
    assert hook.checkout_bytes(str(repo), 'HEAD') == shared == pi_clone.checkout_bytes(str(repo), 'HEAD') > 4000


def test_check_room_returns_text_or_none(repo):
    root = str(repo)
    assert sessions_room.check_room(root, 'HEAD', 2048, 0, 'fix it', lambda _: Disk(10 ** 15)) is None
    over = sessions_room.check_room(root, 'HEAD', 0.001, 0, 'fix it', lambda _: Disk(10 ** 15))
    assert over.startswith('refused: the checkout of HEAD') and over.endswith(': fix it')
    low = sessions_room.check_room(root, 'HEAD', 2048, 1, 'fix it', lambda _: Disk(10))
    assert 'GiB free on the disk of' in low and low.endswith(': fix it')
    assert 'git ls-tree nope failed' in sessions_room.check_room(root, 'nope', 2048, 0, 'fix it', lambda _: Disk(1))


def test_worktree_create_refuses_without_room_module(repo, tmp_path):
    lone = tmp_path / 'install' / 'hooks' / 'worktree-create.py'  # no skills/sessions beside it
    lone.parent.mkdir(parents=True)
    shutil.copyfile(HOOK, lone)
    hook = load_hook(lone, 'worktree_create_alone')
    with pytest.raises(hook.Refused) as refused:
        hook.create(str(repo), 'agent-alone')
    assert str(refused.value) == 'Sinter install incomplete: run sinter.py install'
    assert not (repo / '.claude' / 'worktrees' / 'agent-alone').exists()
