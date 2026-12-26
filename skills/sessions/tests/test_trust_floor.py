"""Floors, project identity, floor verbs, guard paths (j325 S1 T9; spec D2; plan R8, R14, Q-B; Rulings F4, F8).

The conftest refuses every honour seam, GIT, ELEVATE and the owner's answer (ANSWER) unless a test sets it: no real
ACL, registry, git history, UAC or terminal input. Stores, repos and the config root live under the temp folder."""
import json
import os
import subprocess
from pathlib import Path

import pytest

import outside_hook_high_water as high_water
import outside_hook_privacy as privacy
import outside_hook_store as store_reader
import sessions
import sessions_privacy_mark as marks
import sessions_trust_change as trust_change
import sessions_trust_floor as floor
from outside_hook_privacy import level_of, read_config
from test_trust_store import PROJECT, config, data_file, honoured, write_store

pytestmark = pytest.mark.usefixtures('privacy_git')

ROOT_COMMIT = PROJECT[len('git:'):]


def terminal():
    """The owner's terminal env, read at call time after the fixtures (review I2): never the shell's config root."""
    return {name: value for name, value in os.environ.items() if name != 'CLAUDE_CODE_SESSION_ID'}


@pytest.fixture(autouse=True)
def on_windows_seams(monkeypatch):
    """The honour stubs below are the win32 ones (test_trust_store.honoured): the verbs judge as on Windows."""
    monkeypatch.setattr(floor, 'PLATFORM', 'win32')
    monkeypatch.setattr(trust_change, 'SYSTEM_FOLDERS', lambda: ('C:\\Windows', 'C:\\Windows\\System32'))


def git(cwd, *args):
    done = subprocess.run(['git', *args], cwd=cwd, capture_output=True)
    assert done.returncode == 0, done.stderr.decode(errors='replace')


def new_repo(folder):
    """A git repo with no commit: repo_top finds it; its history is the GIT seam's answer."""
    folder.mkdir(parents=True, exist_ok=True)
    git(folder, 'init', '-q', '-b', 'main')
    return folder


def machine_store(monkeypatch, tmp_path, **store):
    """A trusted store the verbs find (STORE_ROOT_OF), holding a current helper (R19: the store's own is chosen)."""
    root = write_store(tmp_path / 'machine-store', **store)
    (root / 'helper.ps1').write_bytes(b'exit 0\n')
    (root / 'helper.sha256').write_text(trust_change._sha256(b'exit 0\n') + '\n', encoding='ascii')
    honoured(monkeypatch, root)
    monkeypatch.setattr(privacy, 'STORE_ROOT_OF', lambda platform: root)
    view = privacy.current_store('win32')
    assert view.trusted
    return root


def git_history(monkeypatch, commits=(ROOT_COMMIT,), calls=None, failure=None):
    """GIT answering HEAD's root commits; commits None = no commit yet (rev-parse -q --verify HEAD exits 1, git's
    clean answer); `failure` = what every git call raises instead (git missing, a refusal, a timeout)."""
    def answer(argv):
        if calls is not None:
            calls.append(argv)
        if failure is not None:
            raise failure
        if argv[2:] == ['rev-list', '--max-parents=0', 'HEAD']:
            if commits is None:
                raise subprocess.CalledProcessError(128, 'git')  # unknown revision HEAD
            return ''.join(commit + '\n' for commit in commits)
        if argv[2:] == ['rev-parse', '-q', '--verify', 'HEAD'] and commits is None:
            raise subprocess.CalledProcessError(1, 'git')
        raise AssertionError(f'unexpected git {argv}')
    monkeypatch.setattr(store_reader, 'GIT', answer)


def helper(monkeypatch, code=0):
    """ELEVATE as a helper exiting `code`: each batch it is handed, read from the change file it names."""
    batches = []

    def elevate(argv, env):
        path = Path(argv[argv.index('-ChangeFile') + 1])
        batches.append(json.loads(path.read_text(encoding='ascii'))['changes'])
        return code
    monkeypatch.setattr(trust_change, 'ELEVATE', elevate)
    return batches


def answers(monkeypatch, *said):
    asked = []
    pending = list(said)

    def answer(question):
        asked.append(question)
        return pending.pop(0)
    monkeypatch.setattr(floor, 'ANSWER', answer)
    return asked


def run(capsys, *words, env=None):
    code = sessions.main(['privacy', *words], env=terminal() if env is None else env)
    out, err = capsys.readouterr()
    return code, out + err


def levels(folder):
    return [(entry['path'], entry['level']) for entry in read_config(folder)['private']]


def test_verb_env_read_after_the_fixtures(tmp_path):
    """Review I2: the env the verbs get is read at call time, so its config root is the fixtures' temp one."""
    assert terminal().get('CLAUDE_CONFIG_DIR') == os.environ['CLAUDE_CONFIG_DIR'] == str(tmp_path / '.claude')


def test_verbs_write_only_under_the_temp_folder(monkeypatch, tmp_path, capsys):
    """Review I2: a verb run end to end (change file, guard list) reaches no config root but the temp one."""
    roots = []
    real = floor.config_root

    def confined(env):
        root = real(env)
        if not Path(root).is_relative_to(tmp_path):
            raise AssertionError('a verb reached a config root outside the temp folder')  # no path printed
        roots.append(root)
        return root
    monkeypatch.setattr(floor, 'config_root', confined)
    repo = new_repo(Path.cwd())
    config(repo, [('/data/', 'own')])
    machine_store(monkeypatch, tmp_path)
    git_history(monkeypatch)
    helper(monkeypatch)
    assert run(capsys, 'confirm')[0] == 0
    assert roots and (tmp_path / '.claude' / 'sinter' / floor.GUARD_PATHS).is_file()
    assert not any((tmp_path / '.claude' / 'sinter' / floor.CHANGE_FOLDER).iterdir())  # the change file deleted


def test_project_id_git_root_shared_by_worktree(monkeypatch, tmp_path):
    main = tmp_path / 'main'
    (main / '.git').mkdir(parents=True)
    worktree = tmp_path / 'worktree'
    worktree.mkdir()
    (worktree / '.git').write_text(f'gitdir: {main}/.git/worktrees/worktree\n', encoding='utf-8')
    calls = []
    git_history(monkeypatch, commits=('c' * 40, 'b' * 40), calls=calls)
    assert floor.project_id(main) == floor.project_id(worktree) == 'git:' + 'b' * 40  # lexically smallest
    assert calls == [['-C', str(main), 'rev-list', '--max-parents=0', 'HEAD'],
                     ['-C', str(worktree), 'rev-list', '--max-parents=0', 'HEAD']]


def test_marker_id_without_git(tmp_path):
    folder = tmp_path / 'plain'
    folder.mkdir()
    assert floor.project_id(folder) is None  # GIT is refused: no .git, no git run
    minted = floor.project_id(folder, mint=True)
    assert minted.startswith('marker:') and len(minted) == len('marker:') + 32
    assert not (folder / floor.MARKER).exists()  # the caller writes it after the helper applied
    (folder / floor.MARKER).write_text('marker:' + 'd' * 32 + '\n', encoding='utf-8')
    assert floor.project_id(folder) == floor.project_id(folder, mint=True) == 'marker:' + 'd' * 32


def test_project_id_refuses_on_git_failure(monkeypatch, tmp_path):
    """Review M4: only git's clean "no commit yet" answer gives a marker id; any other git failure refuses (R8)."""
    repo = tmp_path / 'repo'
    (repo / '.git').mkdir(parents=True)
    git_history(monkeypatch, commits=None)
    assert floor.project_id(repo) is None and floor.project_id(repo, mint=True).startswith('marker:')
    for failure in (FileNotFoundError(2, 'no git'), subprocess.CalledProcessError(128, 'git'),
                    subprocess.TimeoutExpired('git', 5)):
        git_history(monkeypatch, failure=failure)
        with pytest.raises(sessions.Refusal, match='git'):
            floor.project_id(repo, mint=True)


def test_unconfirmed_counts_restricted(monkeypatch, tmp_path):
    project = config(tmp_path / 'project', [('/data/', 'own')])
    machine_store(monkeypatch, tmp_path)
    view = privacy.current_store('win32')
    assert floor.unconfirmed(project, view) == ['/data/']
    assert level_of(data_file(project), view, 'win32') == 'restricted'


def test_confirmed_is_max_of_floor_and_file(monkeypatch, tmp_path):
    project = config(tmp_path / 'project', [('/data/', 'own'), ('/notes/', 'personal')])
    machine_store(monkeypatch, tmp_path, floors=[(PROJECT, [project], {'/data/': 'personal', '/notes/': 'own'})])
    view = privacy.current_store('win32')
    (project / 'notes').mkdir()
    (project / 'notes' / 'a.md').write_text('x', encoding='utf-8')
    assert level_of(data_file(project), view, 'win32') == 'personal'  # floor above the file: the floor
    assert level_of(project / 'notes' / 'a.md', view, 'win32') == 'personal'  # file above the floor: the file
    assert floor.unconfirmed(project, view) == ['/notes/']  # its raise is not pinned yet


def test_confirm_pins_root(monkeypatch, tmp_path, capsys):
    repo = new_repo(Path.cwd())
    config(repo, [('/data/', 'own'), ('*.key', 'restricted')])
    machine_store(monkeypatch, tmp_path)
    git_history(monkeypatch)
    batches = helper(monkeypatch)
    code, said = run(capsys, 'confirm')
    assert code == 0, said
    real = os.path.realpath(repo)
    assert batches == [[
        {'kind': 'floor-root', 'project': PROJECT, 'old': None, 'new': [real]},
        {'kind': 'floor', 'project': PROJECT, 'root': real, 'path': '/data/', 'old': None, 'new': 'own'},
        {'kind': 'floor', 'project': PROJECT, 'root': real, 'path': '*.key', 'old': None, 'new': 'restricted'}]]
    assert not (repo / floor.MARKER).exists()  # a git project: its id is its root commit


def test_moved_root_offers_repoint(monkeypatch, tmp_path):
    moved = config(new_repo(tmp_path / 'new-place'), [('/data/', 'own'), ('/notes/', 'own')])
    old = tmp_path / 'old-place'  # gone: the project moved
    machine_store(monkeypatch, tmp_path, floors=[(PROJECT, [old], {'/data/': 'own'})])
    view = privacy.current_store('win32')
    git_history(monkeypatch)
    assert floor.unconfirmed(moved, view) == ['/data/', '/notes/']  # the floor applies at its recorded root only
    real = os.path.realpath(moved)
    assert floor.floor_changes(moved, view, ['/data/', '/notes/'], 'own') == [
        {'kind': 'floor-root', 'project': PROJECT, 'old': [str(old)], 'new': [real]},
        {'kind': 'floor', 'project': PROJECT, 'root': real, 'path': '/notes/', 'old': None, 'new': 'own'}]


def test_lower_without_helper_refused(monkeypatch, tmp_path, capsys):
    repo = new_repo(Path.cwd())
    config(repo, [('/data/', 'restricted')])
    session = {**terminal(), 'CLAUDE_CODE_SESSION_ID': 'x'}
    code, said = run(capsys, 'lower', '/data/', '--level', 'own', env=session)  # ELEVATE refused by the conftest
    assert code == 2 and 'own terminal' in said
    machine_store(monkeypatch, tmp_path)
    code, said = run(capsys, 'lower', '/data/', '--level', 'own', env=session)  # a store: still the terminal's
    assert code == 2 and 'own terminal' in said
    assert levels(repo) == [('/data/', 'restricted')]


def test_no_store_texts_name_their_cause(monkeypatch, tmp_path, capsys):
    """No helper.ps1 in the kit: confirm and lower say the Windows helper is not built yet; an untrusted store points
    at check. Neither sends the person to store setup (it cannot help there)."""
    repo = new_repo(Path.cwd())
    (repo / 'secret-plans').mkdir()
    assert run(capsys, 'mark', 'secret-plans', '--apply')[0] == 0
    monkeypatch.setattr(floor, 'KIT', tmp_path / 'kit')
    code, said = run(capsys, 'confirm')
    assert code == 2 and 'Windows store helper is not built yet' in said and 'store setup' not in said, said
    code, said = run(capsys, 'lower', 'secret-plans', '--level', 'own')
    assert code == 0 and 'not built yet' in said and 'store setup' not in said, said
    (tmp_path / 'kit').mkdir()
    (tmp_path / 'kit' / 'helper.ps1').write_text('kit helper\n', encoding='utf-8')
    monkeypatch.setattr(privacy, 'current_store', lambda platform: privacy.NoTrustedStore('untrusted'))
    code, said = run(capsys, 'confirm')
    assert code == 2 and 'honour check' in said and 'store setup' not in said, said


def test_lower_and_unmark_without_store_in_terminal(monkeypatch, tmp_path, capsys):
    """Spec D2: no store -> lower and unmark write privacy.json in the owner's terminal, no admin prompt (the conftest
    refuses ELEVATE); nothing printed names the mark (D20, review M2)."""
    repo = new_repo(Path.cwd())
    (repo / 'secret-plans').mkdir()
    assert run(capsys, 'mark', 'secret-plans', '--apply')[0] == 0
    code, said = run(capsys, 'lower', 'secret-plans', '--level', 'personal')
    assert code == 0, said
    assert levels(repo) == [('/secret-plans/', 'personal')] and 'secret-plans' not in said
    code, said = run(capsys, 'confirm')
    assert code == 2 and 'store' in said  # nothing to confirm without a store
    code, said = run(capsys, 'unmark', 'secret-plans', '--apply')
    assert code == 0, said
    assert privacy.marks_at(repo) == []


def test_lower_brings_a_floor_above_the_file_down(monkeypatch, tmp_path, capsys):
    """Review M3: lower compares against the effective level (max of floor and file) and can lower the floor."""
    repo = new_repo(Path.cwd())
    config(repo, [('/data/', 'own')])
    real = os.path.realpath(repo)
    machine_store(monkeypatch, tmp_path, floors=[(PROJECT, [Path(real)], {'/data/': 'personal'})])
    git_history(monkeypatch)
    code, said = run(capsys, 'lower', '/data/', '--level', 'personal')  # ELEVATE refused: the floor is personal
    assert code == 2 and 'not below' in said
    batches = helper(monkeypatch)
    code, said = run(capsys, 'lower', '/data/', '--level', 'own')
    assert code == 0, said
    assert batches == [[{'kind': 'floor', 'project': PROJECT, 'root': real, 'path': '/data/', 'old': 'personal',
                         'new': 'own'}]]
    assert levels(repo) == [('/data/', 'own')] and '/data/' not in said  # D20 (review M2)


def test_floor_change_old_reads_as_the_helper_does(monkeypatch, tmp_path, capsys):
    """T10 C1: an out-of-set level in the floor file is `old` null, as helper.py reads it (`_known`); the read side's
    fail-closed `restricted` made every lower or unmark of it exit 3 stale."""
    repo = new_repo(Path.cwd())
    config(repo, [('/data/', 'restricted')])
    real = os.path.realpath(repo)
    machine_store(monkeypatch, tmp_path, floors=[(PROJECT, [Path(real)], {'/data/': 'Own'})])
    git_history(monkeypatch)
    batches = helper(monkeypatch)
    code, said = run(capsys, 'lower', '/data/', '--level', 'personal')
    assert code == 0, said
    assert batches == [[{'kind': 'floor', 'project': PROJECT, 'root': real, 'path': '/data/', 'old': None,
                         'new': 'personal'}]]


def test_confirm_path_never_lowers_a_floor(monkeypatch, tmp_path, capsys):
    """T9 F1 ruling: `confirm PATH` keeps max(file, floor); only `lower` brings a floor down (ELEVATE refused)."""
    repo = new_repo(Path.cwd())
    config(repo, [('/data/', 'own')])
    machine_store(monkeypatch, tmp_path, floors=[(PROJECT, [Path(os.path.realpath(repo))], {'/data/': 'personal'})])
    git_history(monkeypatch)
    code, said = run(capsys, 'confirm', '/data/')
    assert code == 0 and 'nothing to confirm' in said, said


@pytest.mark.parametrize('words', [('confirm',), ('confirm', '/data/'), ('lower', '/data/', '--level', 'personal')])
def test_a_second_clone_lowers_a_stored_level_only_by_lower(monkeypatch, tmp_path, capsys, words):
    """The project is pinned at another clone, higher than this one's privacy.json: its own level is no word to lower."""
    repo = config(new_repo(Path.cwd()), [('/data/', 'own')])
    clone = tmp_path / 'clone'
    (clone / '.git').mkdir(parents=True)  # GIT answers the same root commit there
    machine_store(monkeypatch, tmp_path, floors=[(PROJECT, [clone], {'/data/': 'restricted'})])
    git_history(monkeypatch)
    batches = helper(monkeypatch)
    code, said = run(capsys, *words)
    assert code == 0, said
    real = os.path.realpath(repo)
    pinned = {'kind': 'floor-root', 'project': PROJECT, 'old': [str(clone)], 'new': [str(clone), real]}
    lowered = {'kind': 'floor', 'project': PROJECT, 'root': real, 'path': '/data/', 'old': 'restricted', 'new': 'personal'}
    assert batches == [[lowered, pinned] if words[0] == 'lower' else [pinned]]


def test_confirm_sends_an_out_of_set_floor_level_as_restricted(monkeypatch, tmp_path, capsys):
    """A hand-edited floor level (`Restricted`) reads restricted; confirm sends that valid level, never the raw text the
    helper refuses (exit 2)."""
    repo = new_repo(Path.cwd())
    config(repo, [('/data/', 'personal')])
    real = os.path.realpath(repo)
    machine_store(monkeypatch, tmp_path, floors=[(PROJECT, [Path(real)], {'/data/': 'Restricted'})])
    git_history(monkeypatch)
    batches = helper(monkeypatch)
    code, said = run(capsys, 'confirm', '/data/')
    assert code == 0, said
    assert batches == [[{'kind': 'floor', 'project': PROJECT, 'root': real, 'path': '/data/', 'old': None,
                         'new': 'restricted'}]]


def test_confirm_with_nothing_to_pin_launches_nothing(monkeypatch, tmp_path, capsys):
    """Review M1: an unpinned root with no mark: no admin prompt (the conftest refuses ELEVATE), no marker, exit 0."""
    repo = new_repo(Path.cwd())
    config(repo, [])
    machine_store(monkeypatch, tmp_path)
    git_history(monkeypatch, commits=None)
    code, said = run(capsys, 'confirm')
    assert code == 0 and 'nothing to confirm' in said
    assert not (repo / floor.MARKER).exists()
    assert floor.floor_changes(repo, privacy.current_store('win32'), [], 'own') == []


def test_mark_stands_when_the_offer_cannot_write(monkeypatch, tmp_path, capsys):
    """Review M7: the offered batch failing with an OSError leaves the mark made: a warning, exit 0."""
    repo = new_repo(Path.cwd())
    (repo / 'data').mkdir()
    machine_store(monkeypatch, tmp_path)
    git_history(monkeypatch)
    answers(monkeypatch, 'y')

    def refuse(changes, folder):
        raise PermissionError(13, 'denied')
    monkeypatch.setattr(trust_change, 'write_change_file', refuse)
    code, said = run(capsys, 'mark', 'data', '--apply')
    assert code == 0, said
    assert levels(repo) == [('/data/', 'restricted')] and floor.STAYS in said and 'PermissionError' in said


def unwritable_marker(monkeypatch):
    """The marker write fails after the helper applied the batch (a locked folder)."""
    def refuse(path, text):
        raise PermissionError(13, 'denied')
    monkeypatch.setattr(floor, '_write', refuse)


def counted_guard_writes(monkeypatch):
    calls = []
    original = floor.write_guard_paths

    def write(env, roots=()):
        calls.append(list(roots))
        return original(env, roots)
    monkeypatch.setattr(floor, 'write_guard_paths', write)
    return calls


def test_offer_applied_but_marker_unwritten_says_the_store_changed(monkeypatch, tmp_path, capsys):
    """T9 R1 N2: the offered batch applied, the minted marker cannot be written: said as a store change, never as
    `not offered`; the mark stands, exit 0, the guard paths written again after the apply."""
    repo = new_repo(Path.cwd())
    (repo / 'data').mkdir()
    machine_store(monkeypatch, tmp_path)
    git_history(monkeypatch, commits=None)
    answers(monkeypatch, 'y')
    batches = helper(monkeypatch)
    unwritable_marker(monkeypatch)
    writes = counted_guard_writes(monkeypatch)
    code, said = run(capsys, 'mark', 'data', '--apply')
    assert code == 0 and len(batches) == 1, said
    assert floor.MARKER_UNWRITTEN.split('{')[0] in said and 'PermissionError' in said
    assert 'not offered' not in said and floor.STAYS not in said
    assert levels(repo) == [('/data/', 'restricted')] and len(writes) == 2  # before the offer, after the apply


def test_lower_applied_but_marker_unwritten_finishes_the_rest(monkeypatch, tmp_path, capsys):
    """Review M5 (T9's verbs): the store changed, so privacy.json follows it and the guard paths are written; the
    unwritten marker is said, exit 2."""
    repo = new_repo(Path.cwd())
    config(repo, [('/data/', 'restricted')])
    machine_store(monkeypatch, tmp_path)
    git_history(monkeypatch, commits=None)
    batches = helper(monkeypatch)
    unwritable_marker(monkeypatch)
    writes = counted_guard_writes(monkeypatch)
    code, said = run(capsys, 'lower', '/data/', '--level', 'own')
    assert code == 2 and len(batches) == 1, said
    assert floor.MARKER_UNWRITTEN.split('{')[0] in said and 'nothing changed' not in said
    assert levels(repo) == [('/data/', 'own')] and len(writes) == 1 and not (repo / floor.MARKER).exists()


def test_unmark_through_the_helper(monkeypatch, tmp_path, capsys):
    """Review M8: a floor-held mark leaves through the admin prompt first; a decline leaves privacy.json untouched."""
    repo = new_repo(Path.cwd())
    (repo / 'data').mkdir()
    assert run(capsys, 'mark', 'data', '--apply')[0] == 0  # no store yet: nothing offered
    real = os.path.realpath(repo)
    machine_store(monkeypatch, tmp_path, floors=[(PROJECT, [Path(real)], {'/data/': 'restricted'})])
    git_history(monkeypatch)
    unmarking = {'kind': 'floor', 'project': PROJECT, 'root': real, 'path': '/data/', 'old': 'restricted', 'new': None}
    declined = helper(monkeypatch, code=1)
    code, said = run(capsys, 'unmark', 'data', '--apply')
    assert code == 1 and 'declined' in said and declined == [[unmarking]]
    assert levels(repo) == [('/data/', 'restricted')]
    applied = helper(monkeypatch, code=0)
    code, said = run(capsys, 'unmark', 'data', '--apply')
    assert code == 0, said
    assert applied == [[unmarking]] and privacy.marks_at(repo) == []


def test_unmark_of_an_out_of_set_floor_level_says_confirm_first(monkeypatch, tmp_path, capsys):
    """A hand-edited floor level the helper cannot take out (old and new both null is invalid): refused with the way
    through (confirm resets it to restricted), privacy.json untouched, the path never named (D20)."""
    repo = new_repo(Path.cwd())
    (repo / 'data').mkdir()
    assert run(capsys, 'mark', 'data', '--apply')[0] == 0
    real = os.path.realpath(repo)
    machine_store(monkeypatch, tmp_path, floors=[(PROJECT, [Path(real)], {'/data/': 'Restricted'})])
    git_history(monkeypatch)
    batches = helper(monkeypatch)
    code, said = run(capsys, 'unmark', 'data', '--apply')
    assert code == 2 and 'privacy confirm' in said and '/data/' not in said, said
    assert batches == [] and levels(repo) == [('/data/', 'restricted')]
    code, said = run(capsys, 'confirm', 'data')
    assert code == 0 and batches == [[{'kind': 'floor', 'project': PROJECT, 'root': real, 'path': '/data/',
                                       'old': None, 'new': 'restricted'}]], said


def test_linked_worktree_takes_no_floor_change(monkeypatch, tmp_path):
    """Review M8 (deviation 5): a linked worktree (`.git` file) refuses floor changes and is offered nothing."""
    worktree = config(tmp_path / 'worktree', [('/data/', 'own')])
    (worktree / '.git').write_text(f'gitdir: {tmp_path}/main/.git/worktrees/worktree\n', encoding='utf-8')
    machine_store(monkeypatch, tmp_path)
    view = privacy.current_store('win32')
    with pytest.raises(sessions.Refusal, match='linked worktree'):
        floor.floor_changes(worktree, view, ['/data/'], 'own')
    assert floor.offer_unconfirmed([worktree], view) == []  # the conftest refuses ANSWER: never asked
    floor.after_mark(worktree, terminal(), '/data/')  # the owner's terminal: still never asked


def test_guard_paths_unreadable_config_marks_the_whole_root(tmp_path):
    """Review M8 (P8): an unreadable privacy.json lists its whole root as marked."""
    project = tmp_path / 'project'
    (project / '.claude').mkdir(parents=True)
    (project / privacy.CONFIG).write_text('{not json', encoding='utf-8')
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config-root')}
    data = json.loads(floor.write_guard_paths(env, [project]).read_text(encoding='utf-8'))
    assert data['marked'] == [f'{project.as_posix()}/**']


def test_listed_roots_round_trip_glob_characters(tmp_path):
    """Review M8: a root holding `[`, `*` or `?` is listed as one-character classes and read back as itself."""
    path = tmp_path / 'guard-paths.json'
    roots = [Path('C:/work/a[b]'), Path('C:/work/c*d'), Path('C:/work/e?f'), Path('C:/work/[*]')]
    entries = [floor._glob(root / privacy.CONFIG) for root in roots]
    assert entries[0] == 'C:/work/a[[]b]/.claude/privacy.json' and entries[1] == 'C:/work/c[*]d/.claude/privacy.json'
    path.write_text(json.dumps({'schema': 1, 'marked': [], 'writeProtected': entries}), encoding='utf-8')
    assert floor.listed_roots(path) == roots
    folder = config(tmp_path / 'odd[1]', [('/data/', 'own')])  # `[` is a legal file name character everywhere
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config-root')}
    floor.write_guard_paths(env, [folder])
    assert folder in floor.listed_roots(floor.guard_paths_file(env))


def test_repoint_keeps_a_second_clone(monkeypatch, tmp_path, capsys):
    """Review M8: re-point keeps old roots still holding the project (a second clone), drops a gone one, and says so."""
    repo = config(new_repo(Path.cwd()), [('/data/', 'own')])
    clone = tmp_path / 'clone'
    (clone / '.git').mkdir(parents=True)  # GIT answers the same root commit there
    gone = tmp_path / 'gone'
    machine_store(monkeypatch, tmp_path, floors=[(PROJECT, [clone, gone], {'/data/': 'own'})])
    git_history(monkeypatch)
    batches = helper(monkeypatch)
    code, said = run(capsys, 'confirm')
    assert code == 0 and floor.REPOINT in said
    real = os.path.realpath(repo)
    assert batches == [[{'kind': 'floor-root', 'project': PROJECT, 'old': [str(clone), str(gone)],
                         'new': [str(clone), real]}]]


def test_wiped_guard_list_rebuilt_from_known_roots(tmp_path):
    """Security review F2: a list emptied by a file tool is rebuilt from every project setup knows (this repo), not
    only from the wiped file, whichever project's mark triggers the rewrite."""
    repo = config(new_repo(Path.cwd()), [('/data/', 'own')])
    other = config(tmp_path / 'other', [('/notes/', 'own')])
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config-root')}
    path = floor.write_guard_paths(env, [repo])
    path.write_text('{"marked": [], "writeProtected": []}', encoding='utf-8')
    floor.write_guard_paths(env, [other])
    data = json.loads(path.read_text(encoding='utf-8'))
    assert f'{repo.as_posix()}/data' in data['marked']
    assert f'{repo.as_posix()}/.claude/privacy.json' in data['writeProtected']


def test_handoffs_protected_in_the_state_folder(tmp_path):
    """Review M5: the Pi handoff entry follows the state folder (an old install's); the list stays at F8's path."""
    claude = tmp_path / 'config-root'
    (claude / floor.core.OLD_STATE_NAME).mkdir(parents=True)  # an install that never moved its state
    env = {'CLAUDE_CONFIG_DIR': str(claude)}
    path = floor.write_guard_paths(env)
    assert path == claude / 'sinter' / 'guard-paths.json'
    assert set(json.loads(path.read_text(encoding='utf-8'))['writeProtected']) == {
        (claude / floor.core.OLD_STATE_NAME / 'pi-handoffs').as_posix(), path.as_posix(), high_water.ROOT.as_posix()}


def test_high_water_folder_write_protected(tmp_path, monkeypatch):
    """Ruling F4 (T14): the high-water folder (R1, its getter: ROOT) is on the guard's writeProtected list, its path
    literal (a glob character in it escaped), whatever CLAUDE_CONFIG_DIR says."""
    monkeypatch.setattr(high_water, 'ROOT', tmp_path / 'profile [1]' / 'high-water')
    path = floor.write_guard_paths({'CLAUDE_CONFIG_DIR': str(tmp_path / 'config-root')})
    assert f'{tmp_path.as_posix()}/profile [[]1]/high-water' in json.loads(path.read_text(encoding='utf-8'))[
        'writeProtected']


def test_guard_paths_written_without_high_water_root(tmp_path, monkeypatch):
    """T14 M1: no high-water folder resolves (a uid with no passwd entry, the profile call failing): only that entry
    is left out (no record can be written where no folder resolves); the rest of the list is still written."""
    def missing():
        raise OSError('no profile folder')
    monkeypatch.setattr(high_water, 'ROOT', None)
    monkeypatch.setattr(high_water, 'PROFILE_DIR', missing)
    monkeypatch.setattr(high_water, 'PASSWD_HOME', missing)
    claude = tmp_path / 'config-root'
    path = floor.write_guard_paths({'CLAUDE_CONFIG_DIR': str(claude)})
    state = (claude / 'sinter').as_posix()
    assert set(json.loads(path.read_text(encoding='utf-8'))['writeProtected']) == {
        f'{state}/pi-handoffs', path.as_posix()}


def test_mark_refuses_lower_level(monkeypatch, tmp_path, capsys):
    repo = new_repo(Path.cwd())
    (repo / 'data').mkdir()
    machine_store(monkeypatch, tmp_path)
    git_history(monkeypatch)
    answers(monkeypatch, 'n')
    assert run(capsys, 'mark', 'data', '--apply')[0] == 0
    code, said = run(capsys, 'mark', 'data', '--level', 'own', '--apply')
    assert code == 2 and marks.LOWERING in said and 'privacy lower' in said
    assert levels(repo) == [('/data/', 'restricted')]


def test_mark_in_terminal_offers_prompt(monkeypatch, tmp_path, capsys):
    repo = new_repo(Path.cwd())
    (repo / 'data').mkdir()
    (repo / 'notes').mkdir()
    machine_store(monkeypatch, tmp_path)
    git_history(monkeypatch)
    asked = answers(monkeypatch, 'n')
    code, said = run(capsys, 'mark', 'data', '--level', 'own', '--apply')  # ELEVATE refused: never launched on no
    assert code == 0 and asked == [floor.QUESTION] and 'unconfirmed' in said
    assert levels(repo) == [('/data/', 'own')]
    batches = helper(monkeypatch)
    asked = answers(monkeypatch, 'y', 'n')
    code, said = run(capsys, 'mark', 'notes', '--apply')
    assert code == 0, said
    assert asked[0] == floor.QUESTION and len(asked) == 2  # then: add the other unconfirmed mark? no
    assert len(batches) == 1 and [change['path'] for change in batches[0] if change['kind'] == 'floor'] == ['/notes/']
    session = {**terminal(), 'CLAUDE_CODE_SESSION_ID': 'x'}
    monkeypatch.setattr(floor, 'ANSWER', lambda question: pytest.fail('a session is never asked'))
    (repo / 'more').mkdir()
    assert run(capsys, 'mark', 'more', '--apply', env=session)[0] == 0  # an agent's mark stays unconfirmed
    assert len(batches) == 1


def test_floor_written_only_after_helper_success(monkeypatch, tmp_path, capsys):
    repo = new_repo(Path.cwd())
    config(repo, [('/data/', 'restricted')])
    machine_store(monkeypatch, tmp_path)
    git_history(monkeypatch, commits=None)  # no commit yet: a marker id
    answers(monkeypatch)
    declined = helper(monkeypatch, code=1)
    code, said = run(capsys, 'lower', '/data/', '--level', 'own')
    assert code == 1 and 'declined' in said
    assert not (repo / floor.MARKER).exists() and levels(repo) == [('/data/', 'restricted')]
    applied = helper(monkeypatch, code=0)
    assert run(capsys, 'lower', '/data/', '--level', 'own')[0] == 0
    project = applied[0][0]['project']
    assert applied[0][0] == {'kind': 'floor-root', 'project': project, 'old': None, 'new': [os.path.realpath(repo)]}
    assert project != declined[0][0]['project']  # a fresh id each batch until one is written
    assert (repo / floor.MARKER).read_text(encoding='utf-8').strip() == project
    assert levels(repo) == [('/data/', 'own')]


def test_one_minted_id_per_batch(monkeypatch, tmp_path, capsys):
    """Review I1: no commit yet, the offer taken: the verb and its offer share one minted id, one `floor-root`."""
    repo = new_repo(Path.cwd())
    config(repo, [('/data/', 'restricted'), ('/notes/', 'own')])
    machine_store(monkeypatch, tmp_path)
    git_history(monkeypatch, commits=None)
    answers(monkeypatch, 'y')  # add the other unconfirmed mark: yes
    batches = helper(monkeypatch)
    code, said = run(capsys, 'lower', '/data/', '--level', 'own')
    assert code == 0, said
    pins = [change for change in batches[0] if change['kind'] == 'floor-root']
    assert len(pins) == 1 and {change['project'] for change in batches[0]} == {pins[0]['project']}
    assert sorted(change['path'] for change in batches[0] if change['kind'] == 'floor') == ['/data/', '/notes/']
    assert (repo / floor.MARKER).read_text(encoding='utf-8').strip() == pins[0]['project']


def test_two_clones_marking_one_pattern_take_the_higher_level():
    """T10 F1: two clones of one project offer one pattern at two levels: the floor takes the higher (whichever comes
    first), so neither clone's mark is left unconfirmed; an unmark (new null) is kept as sent, never raised."""
    project = 'marker:' + 'a' * 32

    def change(root, new):
        return {'kind': 'floor', 'project': project, 'root': root, 'path': '/data/', 'old': None, 'new': new}
    for first, second in (('own', 'restricted'), ('restricted', 'own')):
        kept = floor.merged([change('/one', first), change('/two', second)])
        assert [item['new'] for item in kept] == ['restricted'], (first, second)
    assert [item['new'] for item in floor.merged([change('/one', None), change('/two', 'personal')])] == [None]


def test_two_projects_pinning_one_root_refused(tmp_path):
    """Review I1: a batch pinning one folder for two projects fails closed before any prompt."""
    root = str(tmp_path / 'project')
    batch = [{'kind': 'floor-root', 'project': 'marker:' + 'a' * 32, 'old': None, 'new': [root]},
             {'kind': 'floor-root', 'project': 'marker:' + 'b' * 32, 'old': None, 'new': [root]}]
    with pytest.raises(sessions.Refusal, match='two projects'):
        floor.merged(batch)
    with pytest.raises(ValueError, match=r'changes\[1\]\.new'):
        trust_change.validate_change({'schema': trust_change.SCHEMA, 'changes': batch})


def test_guard_paths_written(monkeypatch, tmp_path, capsys):
    repo = new_repo(Path.cwd())
    config(repo, [('/data/', 'own'), ('*.key', 'restricted')])
    pinned = tmp_path / 'pinned'  # a floor-only project: no privacy.json, its marks in the store
    pinned.mkdir()
    machine_store(monkeypatch, tmp_path, floors=[(PROJECT, [pinned], {'/secret/': 'restricted'})])
    claude = tmp_path / 'config-root'
    env = {'CLAUDE_CONFIG_DIR': str(claude)}
    path = floor.write_guard_paths(env, [repo])
    assert path == claude / 'sinter' / 'guard-paths.json'  # Ruling F8: the path the guard mod reads
    top, other, state = repo.as_posix(), pinned.as_posix(), (claude / 'sinter').as_posix()
    data = json.loads(path.read_text(encoding='utf-8'))
    assert set(data['marked']) == {f'{top}/data', f'{top}/**/*.key', f'{other}/secret'}
    assert set(data['writeProtected']) == {f'{top}/.claude/privacy.json', f'{top}/.sinter-project',
                                           f'{other}/.claude/privacy.json', f'{other}/.sinter-project',
                                           f'{state}/pi-handoffs', f'{state}/guard-paths.json',
                                           high_water.ROOT.as_posix()}
    floor.write_guard_paths(env)  # a later refresh from elsewhere keeps the projects listed before
    assert set(json.loads(path.read_text(encoding='utf-8'))['marked']) == set(data['marked'])
    answers(monkeypatch, 'n')
    git_history(monkeypatch)
    (repo / 'notes').mkdir()
    assert run(capsys, 'mark', 'notes', '--apply', env={**terminal(), 'CLAUDE_CODE_SESSION_ID': 'x',
                                                        'CLAUDE_CONFIG_DIR': str(claude)})[0] == 0
    assert f'{top}/notes' in json.loads(path.read_text(encoding='utf-8'))['marked']  # every mark rewrites it
    path.unlink()
    code, said = run(capsys, 'guard-paths', env={**terminal(), 'CLAUDE_CODE_SESSION_ID': 'x',
                                                 'CLAUDE_CONFIG_DIR': str(claude)})
    assert code == 0 and f'{top}/notes' in json.loads(path.read_text(encoding='utf-8'))['marked']
    assert str(tmp_path) not in said  # D20: no path printed
