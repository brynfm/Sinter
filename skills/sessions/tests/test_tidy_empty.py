"""Tests for `tidy --empty`: only old folder trees without a file go (j866). Creation time cannot be set, so `now` moves."""
import os
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

import sessions
import sessions_tidy

LATER = datetime.now(timezone.utc) + timedelta(days=8)
SHIPPED_SWITCH = sessions_tidy.REMOVE_EMPTY_FOLDERS  # before any test turns it on


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    """A session's scratchpad, every place tidy looks in redirected here, and the switch on."""
    project = tmp_path / 'project'
    (project / '.git').mkdir(parents=True)
    monkeypatch.chdir(project)
    monkeypatch.setattr(sessions_tidy, 'SYSTEM_TEMP', str(tmp_path / 'temp'))
    monkeypatch.setattr(sessions_tidy, 'REMOVE_EMPTY_FOLDERS', True)
    folder = tmp_path / 'temp' / 'claude' / 's' / '123' / 'scratchpad'
    folder.mkdir(parents=True)
    return folder


def tidy(scratch, *extra, now=LATER):
    temp = str(scratch.parents[3])
    return sessions.main(['tidy', '--empty', *extra],
                         {'CLAUDE_CONFIG_DIR': temp, 'TEMP': temp, 'TMP': temp, 'TMPDIR': temp}, now)


def test_a_tree_goes_only_when_no_file_is_anywhere_in_it(scratch, tmp_path, capsys):
    # Faults: a file's folder judged empty; the scratchpad a running session was told of removed; a place left out.
    (scratch / 'bare' / 'a' / 'b').mkdir(parents=True)
    (scratch / 'mixed' / 'empty').mkdir(parents=True)
    kept = scratch / 'mixed' / 'deep' / 'er' / 'note.txt'
    kept.parent.mkdir(parents=True)
    kept.write_text('x', encoding='utf-8')
    test_folder = tmp_path / 'temp' / 'sinter-tests' / 'project' / 'target'
    project_folder = tmp_path / 'project' / '.cache' / 'scratch' / 'j1'
    for folder in (test_folder, project_folder):
        (folder / 'x').mkdir(parents=True)
    assert tidy(scratch, '--dry-run') == 0
    assert 'Would remove 4 of 7 Claude scratch folders' in capsys.readouterr().out  # rmdir would hide a wrong choice
    assert tidy(scratch) == 0
    assert sorted(path.name for path in scratch.iterdir()) == ['mixed']
    assert kept.is_file() and not (scratch / 'mixed' / 'empty').exists()
    assert not test_folder.exists() and not project_folder.exists() and project_folder.parent.is_dir()
    kept.unlink()
    assert tidy(scratch) == 0
    assert list(scratch.iterdir()) == []


def test_a_tree_made_in_the_last_week_stays(scratch):
    # Fault: a folder a session made for its next step removed under it.
    (scratch / 'fresh' / 'out').mkdir(parents=True)
    assert tidy(scratch, now=datetime.now(timezone.utc) + timedelta(days=6)) == 0
    assert (scratch / 'fresh' / 'out').is_dir()


def test_a_repository_keeps_its_empty_folders(scratch):
    # Fault: refs/ or an empty folder of the work tree removed: git no longer knows the repository.
    itself = scratch.parents[1] / '456' / 'scratchpad'  # the scratchpad is the repository
    for git_folder in (scratch / 'clone' / '.git', scratch / 'bare.git', itself):
        (git_folder / 'refs' / 'tags').mkdir(parents=True)
        (git_folder / 'HEAD').write_text('ref: refs/heads/main\n', encoding='utf-8')
    (scratch / 'clone' / 'out').mkdir()
    (scratch / 'worktree' / 'out').mkdir(parents=True)
    (scratch / 'worktree' / '.git').write_text('gitdir: elsewhere\n', encoding='utf-8')
    assert tidy(scratch) == 0
    for folder in ('clone/.git/refs/tags', 'bare.git/refs/tags', 'clone/out', 'worktree/out'):
        assert (scratch / folder).is_dir(), folder
    assert (itself / 'refs' / 'tags').is_dir()


def test_a_link_is_neither_followed_nor_removed(scratch, tmp_path):
    # Fault: an empty folder outside the scratchpad removed through a junction or symlink.
    outside = tmp_path / 'outside'
    (outside / 'empty').mkdir(parents=True)
    (scratch / 'entry').mkdir()
    for link in (scratch / 'entry' / 'link', scratch / 'top-link'):
        if os.name == 'nt':
            subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(outside)], check=True, capture_output=True)
        else:
            link.symlink_to(outside, target_is_directory=True)
    assert tidy(scratch) == 0
    assert (outside / 'empty').is_dir() and (scratch / 'entry' / 'link' / 'empty').is_dir()
    assert (scratch / 'top-link' / 'empty').is_dir()


def test_nothing_goes_in_a_dry_run_or_while_the_switch_is_off(scratch, monkeypatch, capsys):
    # Fault: folders removed before the user agreed.
    (scratch / 'bare' / 'a').mkdir(parents=True)
    assert tidy(scratch, '--dry-run') == 0
    assert 'Would remove 2 of 2 Claude scratch folders' in capsys.readouterr().out
    assert SHIPPED_SWITCH is False
    monkeypatch.setattr(sessions_tidy, 'REMOVE_EMPTY_FOLDERS', False)  # never undo(): the redirects would go too
    assert tidy(scratch) == 2
    assert (scratch / 'bare' / 'a').is_dir()
