"""A typed command changes a project's own files inside the project only: a link the project brings, or a sandboxed chat
makes, never has it write, or copy in, a file of the user's."""
import os
import shutil
import subprocess

import pytest

import privacy_hooks_install
import sessions
import sessions_claude_md
import sessions_export
import sessions_land_branch
import sessions_land_state
import sessions_merge_files
import sessions_own_store
import sessions_privacy_paths
import sessions_setup
import sessions_setup_agents
import snapshot_folders
from helpers import cli, crew, link_folder, project
from instruction_files import NAMES
from outside_hook_privacy import CONFIG
from sessions_base import AGREEMENT, Refusal
from sessions_merge_files import SourceNames

pytestmark = pytest.mark.usefixtures('privacy_git')
AGREED = '<!-- /sessions agreement for: Robin -->\n# Working with the other sessions\n\n## This project\n\nBuild.\n'
SETTINGS = '.claude/settings.json'


def git(cwd, *args):
    subprocess.run(['git', *args], cwd=cwd, capture_output=True, check=True)


def new_repo(folder):
    folder.mkdir(parents=True, exist_ok=True)
    git(folder, 'init', '-q', '-b', 'main')
    return folder


def link(place, target):
    """`place` a link to the file `target`. Windows gives everybody only a link to a folder: refused by the same look."""
    place.parent.mkdir(parents=True, exist_ok=True)
    if os.name == 'nt':
        link_folder(place, target.parent)
    else:
        place.symlink_to(target)


def users(tmp_path, name, text):
    """A file of the user's outside the project, and the folder's whole content as it is now."""
    path = tmp_path / 'users' / name
    path.parent.mkdir(parents=True)
    path.write_bytes(text.encode('utf-8'))
    return path


def bare_project(tmp_path):
    """A project folder with no `.claude` yet."""
    folder = project(tmp_path, set_up=False)
    shutil.rmtree(folder / '.claude', ignore_errors=True)
    return folder


def content(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob('*') if path.is_file()}


@pytest.mark.parametrize('words', [
    ('setup', '--refresh'), ('decline', 'architect'), ('space', 'add', 'Audio', '--purpose', 'Sound.')])
@pytest.mark.parametrize('linked', ['.claude/rules', AGREEMENT.as_posix()])
def test_an_agreement_behind_a_link_is_not_rewritten(tmp_path, capsys, words, linked):
    folder, theirs = bare_project(tmp_path), users(tmp_path, AGREEMENT.name, AGREED)
    place = folder / linked
    place.parent.mkdir(parents=True)
    (link if linked == AGREEMENT.as_posix() else lambda at, file: link_folder(at, file.parent))(place, theirs)
    if not (folder / AGREEMENT).is_file():
        pytest.skip('Windows: a folder stands for the file, so nothing here is set up')
    code = cli(tmp_path, *words)
    said = ''.join(capsys.readouterr())
    assert code != 0 and 'is a link' in said
    assert content(theirs.parent) == {AGREEMENT.name: AGREED.encode()}


def test_a_first_setup_writes_nothing_behind_a_linked_rules_folder(tmp_path, capsys):
    folder, theirs = bare_project(tmp_path), users(tmp_path, 'mine.md', 'mine')
    (folder / '.claude').mkdir()
    link_folder(folder / '.claude' / 'rules', theirs.parent)
    assert cli(tmp_path, 'setup', '--user', 'Robin') != 0
    assert 'leads out of the project' in ''.join(capsys.readouterr())
    assert content(theirs.parent) == {'mine.md': b'mine'}


def test_a_linked_rules_folder_inside_the_project_is_meant(tmp_path):
    folder = bare_project(tmp_path)
    (folder / 'shared').mkdir()
    (folder / '.claude').mkdir()
    link_folder(folder / '.claude' / 'rules', folder / 'shared')
    assert cli(tmp_path, 'setup', '--user', 'Robin') == 0
    assert (folder / 'shared' / AGREEMENT.name).is_file()


def test_an_instruction_file_is_written_inside_the_project_only(tmp_path):
    folder, theirs = project(tmp_path), users(tmp_path, NAMES[1], 'mine\n')
    link(folder / NAMES[1], theirs)
    with pytest.raises(Refusal, match='leads out of the project'):
        sessions_claude_md.write_section(folder / NAMES[1], '## Part\n\nnew\n', heading='## Part')
    assert content(theirs.parent) == {NAMES[1]: b'mine\n'}


def test_a_merge_only_mentions_a_rule_file_kept_outside(tmp_path):
    folder = project(tmp_path)
    (folder / AGREEMENT).write_text(AGREED, encoding='utf-8')
    theirs = users(tmp_path, 'audio.md', 'Audio work goes to the SFX session.\n')
    if os.name == 'nt':
        link_folder(folder / '.claude' / 'rules' / 'theirs', theirs.parent)
    else:
        link(folder / '.claude' / 'rules' / 'audio.md', theirs)
    (folder / '.claude' / 'rules' / 'own.md').write_text('Audio work goes to the SFX session.\n', encoding='utf-8')
    plan = sessions_merge_files.plan_files(folder, tmp_path / 'config', 'guns', [SourceNames(('SFX',), ('sid',))],
                                           'effects', None)
    assert [change.path.name for change in plan.changes] == ['own.md']


@pytest.mark.parametrize('linked', ['sinter', 'cide'])
def test_a_landing_keeps_its_record_in_a_folder_of_its_own(tmp_path, linked):
    common, theirs = tmp_path / 'store', users(tmp_path, sessions_land_state.RECORD_NAME, 'mine')
    common.mkdir()
    link_folder(common / linked, theirs.parent)
    if linked == 'sinter':
        with pytest.raises(sessions_land_state.LandError, match='is a link'):
            sessions_land_state.write_record(common, None)
    else:
        sessions_land_state.write_record(common, None)
    assert content(theirs.parent) == {theirs.name: b'mine'}


def test_the_hooks_folder_in_the_git_folder_is_no_link(tmp_path):
    repo, theirs = new_repo(tmp_path / 'repo'), users(tmp_path, 'pre-push', 'mine')
    link_folder(repo / '.git' / privacy_hooks_install.SHIM_FOLDER, theirs.parent)
    with pytest.raises(privacy_hooks_install.HooksRefused, match='is a link'):
        privacy_hooks_install.install_plan(repo)
    assert content(theirs.parent) == {'pre-push': b'mine'}


def test_the_exclude_file_is_the_repositorys_own(tmp_path):
    repo, theirs = new_repo(tmp_path / 'repo'), users(tmp_path, 'exclude', 'mine\n')
    info = repo / '.git' / 'info'
    for path in info.iterdir():
        path.unlink()
    info.rmdir()
    link_folder(info, theirs.parent)
    with pytest.raises(Refusal, match='is a link'):
        sessions.exclude_from_git(repo)
    assert content(theirs.parent) == {'exclude': b'mine\n'}


# -- privacy: the worst case copies a private file's text into the project -------------------------------------------

@pytest.mark.parametrize('name', [CONFIG, '.gitignore', SETTINGS])
def test_a_mark_never_copies_in_what_a_link_names(tmp_path, monkeypatch, capsys, name):
    repo, theirs = new_repo(tmp_path / 'repo'), users(tmp_path, 'notes.json', '{"private": [], "secret": "x"}')
    link(repo / name, theirs)
    monkeypatch.chdir(repo)
    assert sessions.main(['privacy', 'mark', 'data', '--apply'], env={}) != 0
    assert 'is a link' in ''.join(capsys.readouterr())
    assert content(theirs.parent) == {'notes.json': b'{"private": [], "secret": "x"}'}
    assert not any(b'secret' in text for place, text in content(repo).items() if not place.startswith(name))


@pytest.mark.parametrize('name', [CONFIG, '.gitignore', '.gitattributes'])
def test_privacy_on_writes_nothing_beside_a_linked_file(tmp_path, monkeypatch, capsys, name):
    repo, theirs = new_repo(tmp_path / 'repo'), users(tmp_path, 'notes.json', '{}')
    link(repo / name, theirs)
    before = content(repo / '.git')
    monkeypatch.chdir(repo)
    assert sessions.main(['privacy', 'on', '--name', 'Lantern', '--apply'], env={}) != 0
    assert 'is a link' in ''.join(capsys.readouterr())
    assert content(theirs.parent) == {'notes.json': b'{}'} and content(repo / '.git') == before


def commit(folder):
    (folder / 'a').write_text('a', encoding='utf-8')
    git(folder, 'add', 'a')
    git(folder, '-c', 'user.name=T', '-c', 'user.email=t@example.invalid', 'commit', '-q', '-m', 'a')


@pytest.mark.parametrize('words', [
    ('privacy', 'on', '--name', 'Lantern', '--apply'), ('privacy', 'off', '--apply'),
    ('privacy', 'mark', 'a', '--apply', '--untrack'), ('setup', '--user', 'Robin')])
@pytest.mark.parametrize('named', ['file', 'link', 'work tree'])
def test_the_git_folder_of_another_repository_is_left_alone(tmp_path, monkeypatch, capsys, words, named):
    theirs, folder = new_repo(tmp_path / 'theirs'), bare_project(tmp_path)
    commit(theirs)
    privacy_hooks_install.install(theirs, lambda change: True)
    if named == 'file':
        (folder / '.git').write_text(f'gitdir: {(theirs / ".git").as_posix()}\n', encoding='utf-8')
    elif named == 'link':
        link_folder(folder / '.git', theirs / '.git')
    else:
        git(new_repo(folder), 'config', 'core.worktree', theirs.as_posix())
    (folder / 'a').write_text('a', encoding='utf-8')
    before = content(theirs)
    monkeypatch.chdir(folder)
    assert cli(tmp_path, *words) != 0
    assert 'so nothing is written' in ''.join(capsys.readouterr())
    after = content(theirs)
    assert {name: data for name, data in after.items() if name != '.git/index'} == \
        {name: data for name, data in before.items() if name != '.git/index'}
    assert subprocess.run(['git', 'ls-files'], cwd=theirs, capture_output=True, check=True).stdout == b'a\n'


def test_the_push_hook_of_another_repository_is_left_alone(tmp_path):
    theirs, folder = new_repo(tmp_path / 'theirs'), bare_project(tmp_path)
    (folder / '.git').write_text(f'gitdir: {(theirs / ".git").as_posix()}\n', encoding='utf-8')
    before = content(theirs)
    with pytest.raises(Refusal):
        sessions_claude_md.install_hook(folder)
    assert content(theirs) == before
    sessions_claude_md.install_hook(theirs)
    before = content(theirs)
    assert sessions_claude_md.remove_hook(folder) == 'unknown' and content(theirs) == before


def test_a_repository_knows_its_own_trees_and_no_other(tmp_path):
    problem, main = sessions_own_store.store_problem, new_repo(tmp_path / 'main')
    commit(main)
    git(main, 'worktree', 'add', '-q', str(tmp_path / 'tree'))
    git(main, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', main.as_posix(), 'inner')
    (main / 'deep').mkdir()
    git(tmp_path, 'clone', '-q', '--bare', main.as_posix(), 'bare.git')
    for folder in (main, main / 'deep', tmp_path / 'tree', main / 'inner', tmp_path / 'bare.git', tmp_path):
        assert problem(folder) is None, folder
    git(main / 'inner', 'sparse-checkout', 'init')
    apart = tmp_path / 'apart'
    git(tmp_path, 'init', '-q', '--separate-git-dir', str(tmp_path / 'store'), str(apart))
    assert problem(main / 'inner') is None and problem(apart) == sessions_own_store.KEPT_APART
    git(apart, 'config', 'core.worktree', apart.as_posix())
    assert problem(apart) is None
    (tmp_path / 'tree').rename(tmp_path / 'moved')
    assert problem(tmp_path / 'moved') == sessions_own_store.MOVED_TREE
    git(tmp_path / 'moved', 'worktree', 'repair')
    assert problem(tmp_path / 'moved') is None
    git(new_repo(tmp_path / 'wide' / 'project'), 'config', 'core.worktree', (tmp_path / 'wide').as_posix())
    assert problem(tmp_path / 'wide' / 'project') == sessions_own_store.ELSEWHERE
    inside = tmp_path / 'inside'  # a bare repository in the project's own folder, worktrees beside it
    git(tmp_path, 'clone', '-q', '--bare', main.as_posix(), str(inside / '.bare'))
    (inside / '.git').write_text('gitdir: ./.bare\n', encoding='utf-8')
    git(inside, 'worktree', 'add', '-q', 'side')
    assert problem(inside) is None and problem(inside / 'side') is None
    for number, store in enumerate((tmp_path / 'bare.git', main / '.git' / 'modules' / 'inner')):
        other = tmp_path / f'other{number}'
        other.mkdir()
        (other / '.git').write_text(f'gitdir: {store.as_posix()}\n', encoding='utf-8')
        assert problem(other) == sessions_own_store.KEPT_APART
    copy, record = tmp_path / 'copy', tmp_path / 'copy' / 'record'  # a record the project made itself
    record.mkdir(parents=True)
    (copy / '.git').write_text(f'gitdir: {record.as_posix()}\n', encoding='utf-8')
    (record / 'gitdir').write_text(f'{(copy / ".git").as_posix()}\n', encoding='utf-8')
    (record / 'commondir').write_text(f'{(main / ".git").as_posix()}\n', encoding='utf-8')
    (record / 'HEAD').write_text('ref: refs/heads/main\n', encoding='utf-8')
    assert problem(copy) == sessions_own_store.MOVED_TREE


def test_a_landing_makes_its_trees_and_records_in_a_folder_of_its_own(tmp_path):
    away = tmp_path / 'away'
    away.mkdir()
    (tmp_path / 'store').mkdir()
    link_folder(tmp_path / 'store' / sessions_land_branch.RECORD_FOLDER, away)
    for place in (sessions_land_branch.branch_record_path, sessions_land_branch.landing_tree_path):
        with pytest.raises(sessions_land_state.LandError):
            place(tmp_path / 'store', 'dev')


def test_the_exclude_file_with_a_second_name_changes_under_its_own_name_only(tmp_path):
    folder = new_repo(bare_project(tmp_path))
    exclude = folder / '.git' / 'info' / 'exclude'
    theirs = users(tmp_path, 'notes', 'mine\n')
    exclude.unlink()
    os.link(theirs, exclude)
    assert sessions_setup.exclude_from_git(folder)
    assert theirs.read_bytes() == b'mine\n' and exclude.read_text(encoding='utf-8').startswith('mine\n')


def test_setup_for_codex_alone_makes_no_folder_behind_a_link(tmp_path):
    folder = bare_project(tmp_path)
    (tmp_path / 'away').mkdir()
    link_folder(folder / '.claude', tmp_path / 'away')
    with pytest.raises(Refusal):
        sessions_setup_agents.run_alone(folder, False, False, None, [])
    assert list((tmp_path / 'away').iterdir()) == []


def test_another_accounts_home_is_no_workspace(tmp_path):
    folder = new_repo(tmp_path / 'person' / 'work')
    settings = tmp_path / 'person' / SETTINGS
    settings.parent.mkdir()
    settings.write_text('{}', encoding='utf-8')
    assert sessions_privacy_paths.workspace_of(folder) == tmp_path / 'person'
    (settings.parent / 'projects').mkdir()  # as Claude Code keeps it
    assert sessions_privacy_paths.workspace_of(folder) is None


# -- snapshot: the folder comes from the project's database -----------------------------------------------------------

def test_a_snapshot_goes_outside_only_where_this_machine_knows_it(tmp_path, capsys):
    crew(tmp_path)
    away = tmp_path / 'away'
    away.mkdir()
    assert cli(tmp_path, 'snapshot', '--folder', str(away)) == 0 and (away / sessions_export.SNAPSHOT_NAME).is_file()
    assert cli(tmp_path, 'snapshot') == 0
    known = [path for path in tmp_path.rglob('snapshot-folders.json')]
    assert len(known) == 1 and not known[0].is_relative_to(project(tmp_path))
    known[0].unlink()  # as on a machine the project was copied to
    for path in away.iterdir():
        path.unlink()
    capsys.readouterr()
    line = f'sessions.py snapshot --folder {away.as_posix()}'
    assert cli(tmp_path, 'snapshot') != 0 and line in ''.join(capsys.readouterr())[:200 + len(str(away))]
    cli(tmp_path, 'check')
    assert line in ''.join(capsys.readouterr())
    assert list(away.iterdir()) == []


def test_a_chosen_snapshot_folder_is_a_place_and_follows_a_renamed_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # Windows renames no folder a process works in
    env, folder = {'CLAUDE_CONFIG_DIR': str(tmp_path)}, project(tmp_path)
    for name in ('first', 'second'):
        (tmp_path / name).mkdir()
    given = tmp_path / 'chosen'
    link_folder(given, tmp_path / 'first')
    snapshot_folders.remember(env, folder, str(given))
    assert snapshot_folders.may_hold(env, folder, str(given))
    new = folder.rename(folder.with_name('Renamed'))
    assert snapshot_folders.renamed(env, folder, new, False) and not snapshot_folders.may_hold(env, new, str(given))
    assert snapshot_folders.renamed(env, folder, new, True) and snapshot_folders.may_hold(env, new, str(given))
    given.rmdir() if os.name == 'nt' else given.unlink()
    link_folder(given, tmp_path / 'second')
    assert not snapshot_folders.may_hold(env, new, str(given))
