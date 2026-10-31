"""Security unit 5 F1: a committed link at or above a generated file never redirects the write out of the project.
A junction proves it where symlinks need a privilege (Windows); the symlink tests skip there."""
import os
import subprocess
import sys

import pytest

import knowledge
import knowledge_notes
import knowledge_setup
from knowledge_notes import INDEX, UnsafePath


def can_symlink(folder) -> bool:
    try:
        os.symlink(folder / 'target', folder / 'probe')
    except (OSError, NotImplementedError):
        return False
    os.unlink(folder / 'probe')
    return True


@pytest.fixture
def outside(tmp_path_factory):
    folder = tmp_path_factory.mktemp('outside')
    (folder / 'victim.md').write_bytes(b'keep\n')
    return folder


def test_index_writes_through_a_replace_and_leaves_no_temp_file(project, note):
    note('a')
    assert knowledge.run_index(project) == 0
    assert sorted(path.name for path in (project / 'docs/knowledge').iterdir()) == ['INDEX.md', 'a.md']


@pytest.mark.skipif(sys.platform != 'win32', reason='a junction is a Windows folder link')
def test_index_refuses_a_junction_leading_out_of_the_project(project, outside, capsys):
    (project / 'docs').mkdir()
    made = subprocess.run(['cmd', '/c', 'mklink', '/J', str(project / 'docs' / 'knowledge'), str(outside)],
                          capture_output=True, text=True)
    assert made.returncode == 0, made.stderr
    assert knowledge.run_index(project) == 1
    assert 'INDEX.md' in capsys.readouterr().out
    assert sorted(path.name for path in outside.iterdir()) == ['victim.md']


def test_index_refuses_a_symlink_at_the_file(project, outside, capsys):
    if not can_symlink(project):
        pytest.skip('this machine cannot make symlinks')
    (project / 'docs/knowledge').mkdir(parents=True)
    os.symlink(outside / 'victim.md', project / INDEX)
    assert knowledge.run_index(project) == 1
    assert (outside / 'victim.md').read_bytes() == b'keep\n'


def test_setup_refuses_a_dangling_symlink_at_the_file(project, outside):
    if not can_symlink(project):
        pytest.skip('this machine cannot make symlinks')
    (project / 'docs/knowledge').mkdir(parents=True)
    os.symlink(outside / 'new.md', project / INDEX)
    lines = knowledge_setup.setup(project)
    assert any(line.startswith(knowledge_setup.REFUSED) and INDEX in line for line in lines), lines
    assert not (outside / 'new.md').exists()


def test_a_link_inside_the_project_is_refused_too(project, monkeypatch):
    """Runs everywhere: a link is refused wherever it leads."""
    path = project / INDEX
    real = type(path).is_symlink
    monkeypatch.setattr(type(path), 'is_symlink', lambda self: self == path or real(self))
    with pytest.raises(UnsafePath):
        knowledge_notes.write_inside(project, path, b'text')
    assert not path.exists()
