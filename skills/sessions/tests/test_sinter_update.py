"""The board's Sinter update line: read from the background check's cache only, shown while the clone still sits where
the check saw it. Confined: temp config folder, fake clone `.git` trees, env passed in."""
import json

import pytest
import sessions_board
import sessions_sinter_update as update
from helpers import NOW, alive, crew, me

SHA = 'a' * 40
OTHER = 'b' * 40
FORWARD = 'Sinter update available: 3 new (python sinter.py update)'
REPLACED = 'Sinter update available: a new history (python sinter.py update keeps your old line)'
DETAIL = ('Reinstalls Sinter where this clone installed it. Open sessions keep the old files until you reload. '
          'Undo: python sinter.py rollback --apply.')
NOTICE = {'class': 'forward', 'incoming': 3, 'target': OTHER, 'line': FORWARD,
          'title': 'Update Sinter: 3 new changes from its source.', 'detail': DETAIL}


def fake_clone(folder, head=SHA, packed=False):
    """A clone whose `.git` holds HEAD -> refs/heads/main, loose or in packed-refs."""
    git = folder / '.git'
    (git / 'refs' / 'heads').mkdir(parents=True)
    (git / 'HEAD').write_text('ref: refs/heads/main\n', encoding='utf-8')
    if packed:
        (git / 'packed-refs').write_text(f'# pack-refs with: peeled fully-peeled sorted\n{OTHER} refs/heads/good\n'
                                         f'{head} refs/heads/main\n', encoding='utf-8')
    else:
        (git / 'refs' / 'heads' / 'main').write_text(head + '\n', encoding='utf-8')
    return folder


def setup(tmp_path, kind='forward', incoming=3, head=SHA, clone=None, installed=None):
    """Config folder with installed.json naming `installed` (default the clone) and a cache for `clone`."""
    config = tmp_path / 'config'
    clone = clone if clone is not None else fake_clone(tmp_path / 'Sinter')
    state = config / 'sinter'
    state.mkdir(parents=True, exist_ok=True)
    (state / 'installed.json').write_text(json.dumps({'sinter': str(installed or clone)}), encoding='utf-8')
    (state / 'update-check.json').write_text(json.dumps(
        {'checked': '2026-12-16T10:00:00+00:00', 'clone': clone.as_posix(), 'head': head, 'target_branch': 'main',
         'target': OTHER, 'class': kind, 'incoming': incoming}), encoding='utf-8')
    return {'CLAUDE_CONFIG_DIR': str(config)}


def test_no_cache_shows_nothing(tmp_path):
    (tmp_path / 'config' / 'sinter').mkdir(parents=True)
    assert update.update_notice({'CLAUDE_CONFIG_DIR': str(tmp_path / 'config')}) is None


def test_forward_with_matching_head_gives_the_count_line(tmp_path):
    assert update.update_notice(setup(tmp_path)) == NOTICE


def test_replaced_gives_the_new_history_line(tmp_path):
    assert update.update_notice(setup(tmp_path, kind='replaced', incoming=None)) == {
        'class': 'replaced', 'incoming': None, 'target': OTHER, 'line': REPLACED,
        'title': 'Update Sinter: its source has a new history; your old one is kept.', 'detail': DETAIL}


def test_head_moved_since_the_check_hides_it(tmp_path):
    """A hand `git pull` after the check: the cache's head no longer matches the clone."""
    assert update.update_notice(setup(tmp_path, head=OTHER)) is None


def test_head_read_from_packed_refs(tmp_path):
    clone = fake_clone(tmp_path / 'Sinter', packed=True)
    assert update.update_notice(setup(tmp_path, clone=clone))['line'] == FORWARD


def test_detached_head_compares_its_sha(tmp_path):
    clone = fake_clone(tmp_path / 'Sinter')
    (clone / '.git' / 'HEAD').write_text(SHA + '\n', encoding='utf-8')
    assert update.update_notice(setup(tmp_path, clone=clone))['line'] == FORWARD


@pytest.mark.parametrize('absolute', [False, True])
def test_git_file_points_at_a_worktree_gitdir_with_common_refs(tmp_path, absolute):
    """`.git` as a file (`gitdir: ...`): HEAD in the worktree's gitdir, the branch in the common folder's refs."""
    common = tmp_path / 'store' / '.git'
    (common / 'refs' / 'heads').mkdir(parents=True)
    (common / 'refs' / 'heads' / 'main').write_text(SHA + '\n', encoding='utf-8')
    gitdir = common / 'worktrees' / 'Sinter'
    gitdir.mkdir(parents=True)
    (gitdir / 'HEAD').write_text('ref: refs/heads/main\n', encoding='utf-8')
    (gitdir / 'commondir').write_text('../..\n', encoding='utf-8')
    clone = tmp_path / 'Sinter'
    clone.mkdir()
    (clone / '.git').write_text(f'gitdir: {gitdir if absolute else "../store/.git/worktrees/Sinter"}\n',
                                encoding='utf-8')
    assert update.update_notice(setup(tmp_path, clone=clone))['line'] == FORWARD


@pytest.mark.parametrize('damage', ['cache', 'head', 'ref', 'record', 'incoming'])
def test_unreadable_input_hides_it(tmp_path, damage):
    env = setup(tmp_path, incoming='many' if damage == 'incoming' else 3)
    state = tmp_path / 'config' / 'sinter'
    if damage == 'cache':
        (state / 'update-check.json').write_text('{not json', encoding='utf-8')
    elif damage == 'head':
        (tmp_path / 'Sinter' / '.git' / 'HEAD').unlink()
    elif damage == 'ref':
        (tmp_path / 'Sinter' / '.git' / 'refs' / 'heads' / 'main').unlink()
    elif damage == 'record':
        (state / 'installed.json').write_text('[]', encoding='utf-8')
    assert update.update_notice(env) is None


def test_cache_for_another_clone_than_installed_hides_it(tmp_path):
    other = fake_clone(tmp_path / 'Elsewhere')
    assert update.update_notice(setup(tmp_path, installed=other)) is None


@pytest.mark.parametrize('kind', ['ahead', 'current', 'diverged'])
def test_other_classes_show_nothing(tmp_path, kind):
    assert update.update_notice(setup(tmp_path, kind=kind, incoming=0)) is None


# -- the board: top line of the text (brief too), `sinter_update` in the JSON ---------------------------------------


def board_with_cache(tmp_path):
    """The crew's config folder holding a forward cache for a fake clone beside it."""
    config = tmp_path / 'config'
    crew(config)
    setup(tmp_path)
    return config


@pytest.mark.parametrize('brief', [False, True])
def test_text_board_starts_with_the_line(tmp_path, capsys, brief):
    config = board_with_cache(tmp_path)
    capsys.readouterr()
    assert sessions_board.run_board(config, me(config), NOW, state_of=alive, brief=brief) == 0
    assert capsys.readouterr().out.splitlines()[0] == FORWARD


def test_board_json_carries_the_notice(tmp_path, capsys):
    config = board_with_cache(tmp_path)
    assert sessions_board.board_json(config, me(config), NOW, state_of=alive)['sinter_update'] == NOTICE


def test_board_without_cache_has_null_and_no_line(tmp_path, capsys):
    crew(tmp_path)
    assert sessions_board.board_json(tmp_path, me(tmp_path), NOW, state_of=alive)['sinter_update'] is None
    capsys.readouterr()
    assert sessions_board.run_board(tmp_path, me(tmp_path), NOW, state_of=alive) == 0
    assert 'Sinter update' not in capsys.readouterr().out


def test_forward_with_no_new_commit_shows_nothing(tmp_path):
    assert update.update_notice(setup(tmp_path, incoming=0)) is None
