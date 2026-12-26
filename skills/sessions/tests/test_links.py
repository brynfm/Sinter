"""Links below a project's session-roles: no write or delete of Sinter's leaves the project through one."""
import os
import re
import stat
import types

import pytest

import sessions_links
import sessions_store as store
from helpers import link_folder, NOW, project
from sessions_files import write_atomic
from sessions_own_folder import own_folder
from sessions_base import Refusal
from sessions_tick import failure_of
from test_background_busy import SHELL, scene, stop_hook


def roles_of(folder):
    path = folder / '.claude' / 'session-roles'
    path.mkdir(parents=True, exist_ok=True)
    return path


def outside(tmp_path, *names):
    folder = tmp_path / 'elsewhere'
    folder.mkdir()
    for name in names:
        (folder / name).write_text('the user\'s', encoding='utf-8')
    return folder


@pytest.mark.parametrize('read_only', [False, True])
def test_the_store_stays_closed_beside_a_linked_folder(tmp_path, read_only):
    # Fault: a linked folder deep in the state is opened past, and a later write lands in the user's folder.
    roles, away = roles_of(tmp_path / 'p'), outside(tmp_path)
    store.connect(roles / store.DB_NAME).close()
    (roles / 'dashboard' / 'reopening').mkdir(parents=True)
    link_folder(roles / 'dashboard' / 'reopening' / 'x', away)
    with pytest.raises(store.StoreLinked) as refused:
        store.connect(roles / store.DB_NAME, read_only=read_only)
    said, code = failure_of(refused.value)
    assert code == 1 and 'reopening' in said and 'is a link' in said and '\n' not in said
    assert list(away.iterdir()) == []


def test_the_store_stays_closed_beside_a_linked_file(tmp_path, monkeypatch):
    # Fault: a linked file is written through. Its database is not even made.
    roles, away = roles_of(tmp_path / 'p'), outside(tmp_path, 'notes.txt')
    try:
        os.symlink(away / 'notes.txt', roles / 'ring-ticker')
    except OSError:  # Windows without the right to make one: any plain file stands for it
        (roles / 'ring-ticker').write_bytes(b'')
        monkeypatch.setattr(sessions_links, 'is_link', lambda info: stat.S_ISREG(info.st_mode))
    with pytest.raises(store.StoreLinked):
        store.connect(roles / store.DB_NAME)
    assert not (roles / store.DB_NAME).exists() and (away / 'notes.txt').read_text(encoding='utf-8') == "the user's"


@pytest.mark.parametrize('linked', ['.claude', '.claude/session-roles'])
def test_a_state_folder_that_leaves_the_project_is_refused(tmp_path, linked):
    # Fault: a project comes with its whole state folder linked to a folder of the user's; inside the project it may.
    away, repo = outside(tmp_path), tmp_path / 'p'
    link = repo / linked
    link.parent.mkdir(parents=True)
    link_folder(link, away)
    database = repo / '.claude' / 'session-roles' / store.DB_NAME
    says = f"This project's {linked} leads to {away.resolve().as_posix()}, outside the project"
    with pytest.raises(store.StoreLinked) as stopped:
        store.connect(database)
    assert failure_of(stopped.value)[0].startswith(says)
    with pytest.raises(Refusal, match=re.escape(says)):
        write_atomic(database.with_name('live.json'), '[]')
    assert list(away.iterdir()) == []
    inside = tmp_path / 'q' / '.sinter' / 'state'
    inside.mkdir(parents=True)
    (tmp_path / 'q' / linked).parent.mkdir(exist_ok=True)
    link_folder(tmp_path / 'q' / linked, inside)
    assert sessions_links.linked_folder(tmp_path / 'q' / '.claude' / 'session-roles' / 'events') is None


def test_a_folder_kept_by_onedrive_is_no_link():
    # Fault: every project in a synced folder is refused.
    entry = types.SimpleNamespace(st_mode=stat.S_IFDIR, st_reparse_tag=0x9000001A)
    junction = types.SimpleNamespace(st_mode=stat.S_IFDIR, st_reparse_tag=0xA0000003)
    assert not sessions_links.is_link(entry) and sessions_links.is_link(junction)


def test_a_linked_database_is_refused_however_many_files_lie_before_it(tmp_path, monkeypatch):
    # Fault: the walk stops at its limit and the store opens the user's file.
    roles, away = roles_of(tmp_path / 'p'), outside(tmp_path)
    monkeypatch.setattr(sessions_links, 'ENTRIES_MOST', 0)
    link_folder(roles / store.DB_NAME, away)
    with pytest.raises(store.StoreLinked):
        store.connect(roles / store.DB_NAME)


def test_a_file_is_not_written_through_a_link_put_there_later(tmp_path):
    # Fault: only the opening looks, so a link made after it takes the write.
    roles, away = roles_of(tmp_path / 'p'), outside(tmp_path)
    store.connect(roles / store.DB_NAME).close()
    link_folder(roles / 'dashboard', away)
    with pytest.raises(Refusal, match='is a link'):
        write_atomic(roles / 'dashboard' / 'requests' / 'x.json', '{}')
    assert list(away.iterdir()) == []
    assert own_folder(tmp_path / 'p', 'events') == roles / 'events'


@pytest.mark.parametrize('tasks', [[SHELL], []])
def test_a_turn_end_leaves_a_linked_background_folder_alone(tmp_path, monkeypatch, capsys, tasks):
    # Fault: the Stop hook, outside the sandbox, saves and prunes in the user's folder.
    scene(tmp_path)
    old = '11111111-2222-3333-4444-555555555555.json'
    away = outside(tmp_path, old)
    os.utime(away / old, (1, 1))
    link_folder(roles_of(project(tmp_path)) / 'background', away)
    capsys.readouterr()
    assert stop_hook(tmp_path, monkeypatch, tasks, NOW) == 0
    assert capsys.readouterr() == ('', '')
    assert [path.name for path in away.iterdir()] == [old]


def test_a_linked_backup_folder_is_neither_filled_nor_pruned(tmp_path):
    # Fault: the daily copy lands outside and the pruning deletes the user's own files of that name.
    names = [f'sessions-2020-01-{day:02d}.db' for day in range(1, 12)]
    roles, away = roles_of(tmp_path / 'p'), outside(tmp_path, *names)
    conn = store.connect(roles / store.DB_NAME)
    try:
        link_folder(roles / 'backup', away)
        with pytest.raises(store.StoreLinked):
            store.backup(conn, roles, '2026-01-01')
        with pytest.raises(store.StoreLinked):
            store.backup_before_upgrade(conn, roles, '2026-01-01')
    finally:
        conn.close()
    assert sorted(path.name for path in away.iterdir()) == names
