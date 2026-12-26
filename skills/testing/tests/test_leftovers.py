"""What a target's last run left: aside before the target starts, deleted behind it, nothing else touched."""
import os
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

import testing_leftovers as leftovers
from testing_fold import one_at_a_time
from test_run import project  # noqa: F401  (fixture)


def link(at: Path, to: Path) -> None:
    if sys.platform == 'win32':  # a junction needs no rights
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(at), str(to)], check=True, capture_output=True)
    else:
        at.symlink_to(to, target_is_directory=True)


def last_folder(tmp_path: Path) -> Path:
    made = tmp_path / 'sinter-tests' / 'project' / 'root'
    (made / 'deep').mkdir(parents=True)
    return made


def test_the_deletion_takes_the_folder_and_nothing_a_link_in_it_points_to(tmp_path):
    """Faults: the user's files behind a link are deleted; git's read-only files keep the folder for ever."""
    folder, kept = last_folder(tmp_path), tmp_path / 'kept'
    kept.mkdir()
    (kept / 'file').write_text('mine')
    link(folder / 'deep' / 'link', kept)
    (folder / 'deep' / 'object').write_text('x')
    os.chmod(folder / 'deep' / 'object', stat.S_IREAD)
    if os.name != 'nt':
        os.chmod(kept / 'file', 0o640)
        (folder / 'deep' / 'to file').symlink_to(kept / 'file')
        os.chmod(folder / 'deep', 0o500)
    beside = folder.with_name('root-ag')
    beside.mkdir()
    (aside,) = leftovers.set_aside(folder)
    assert not folder.exists() and aside.is_dir()
    leftovers.delete(str(beside))  # not a name made here
    leftovers.delete(str(aside))
    assert not aside.exists() and beside.is_dir() and (kept / 'file').read_text() == 'mine'
    assert os.name == 'nt' or stat.S_IMODE((kept / 'file').stat().st_mode) == 0o640


def test_old_folders_never_pile_up_where_deletions_do_not_get_done(tmp_path):
    """Fault: one more old folder a run, until the disk is full (a sandbox ends the deletion with its command)."""
    folder = last_folder(tmp_path)
    for _ in range(leftovers.MOST_ASIDE + 2):
        folder.mkdir(exist_ok=True)
        left = leftovers.set_aside(folder)
    assert folder.is_dir() and len(left) == leftovers.MOST_ASIDE == len(os.listdir(folder.parent)) - 1


@pytest.mark.parametrize('linked', ['the folder', 'the project'])
def test_a_link_in_the_way_is_neither_renamed_nor_followed(tmp_path, linked):
    """Fault: a link in the temp folder sends the rename or the deletion into another place."""
    real = last_folder(tmp_path / 'real')
    top = tmp_path / 'sinter-tests'
    if linked == 'the project':
        top.mkdir()
        link(top / 'project', real.parent)
        name = 'root.old-1-1'
        real.rename(real.with_name(name))
        real = real.with_name(name)
    else:
        (top / 'project').mkdir(parents=True)
        name = 'root.old-1-1'
        link(top / 'project' / name, real)
        link(top / 'project' / 'root', real)
        assert leftovers.set_aside(top / 'project' / 'root') == [top / 'project' / name]
    leftovers.delete(str(top / 'project' / name))
    assert (real / 'deep').is_dir()


def test_a_run_finds_its_folder_empty_and_the_old_one_goes_behind_it(project, tmp_path, monkeypatch):  # noqa: F811
    """Faults: the target waits for the deletion or meets old files; two deletions at once; what a stopped one left
    stays for good."""
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))  # not the machine's folder, where a real run may delete
    project.repo.write('a/t.py', "import os, sys\nassert not os.path.exists(sys.argv[1])\nos.mkdir(sys.argv[1])\n")
    project.data['targets'][0]['command'] = ['{python}', 'a/t.py', '{basetemp}']
    project.set_map()
    parent = Path(tempfile.gettempdir()) / 'sinter-tests' / project.folder.name
    for name in ('a', 'a.old-1-1'):
        (parent / name / 'old').mkdir(parents=True)
    with one_at_a_time(parent.parent / leftovers.LOCK, 5) as mine:
        result = project.run('--target', 'a', '--fresh')
        assert mine and result.code == 0, result.out + result.err
        time.sleep(2 * leftovers.ASK_SECONDS)
        assert len(os.listdir(parent)) == 3
    until = time.monotonic() + 60
    while (names := os.listdir(parent)) != ['a'] and time.monotonic() < until:
        time.sleep(0.05)
    assert names == ['a'] and os.listdir(parent / 'a') == []
