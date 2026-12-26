"""j277 T7: `sessions.py privacy` verbs (on, off, check, scan, history, share), the `privacy:` check line and the
CLAUDE.md privacy and private blocks (spec D3, D8, D13, D16, D18, D20, D24). Fake names only: Quillon (user list);
git only in repos under the temp folder, hooks only in those repos; lists under the temp Claude config."""
import os
import subprocess
from pathlib import Path

import pytest

import privacy_hooks
import privacy_scan
import sessions
import sessions_claude_md as section
import sessions_privacy
import sessions_privacy_report as sessions_report
import sessions_store as store
from helpers import link_folder
from outside_hook_privacy import CONFIG, read_config
from privacy_commits import IDENTITY_KIND, MACHINE_ONLY
from privacy_config import new_config, write_config
from sessions_files import _writing

pytestmark = pytest.mark.usefixtures('privacy_git')

PUBLIC = 'Lantern Works'
REAL = {'GIT_AUTHOR_NAME': 'Quillon Smith', 'GIT_AUTHOR_EMAIL': 'quillon@home.example',
        'GIT_COMMITTER_NAME': 'Quillon Smith', 'GIT_COMMITTER_EMAIL': 'quillon@home.example'}


def git(cwd, *args, env=None):
    done = subprocess.run(['git', *args], cwd=cwd, capture_output=True, env=env)
    assert done.returncode == 0, done.stderr.decode(errors='replace')
    return done.stdout.decode('utf-8', 'replace').strip()


def commit(folder, name, text, message, env=None):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    git(folder, 'add', '--', name)
    git(folder, 'commit', '-q', '-m', message, env={**os.environ, **env} if env else None)
    return git(folder, 'rev-parse', 'HEAD')


def home_form(path, tmp_path):
    """A path as the privacy verbs print it: the home folder (tmp_path in every test) as `~` (D3 shows it, D20)."""
    text, home = Path(path).as_posix(), tmp_path.as_posix()
    assert text.lower().startswith(home.lower() + '/'), text
    return '~' + text[len(home):]


def lists_folder(tmp_path):
    return tmp_path / '.claude' / 'sinter'


def user_list(tmp_path):
    return lists_folder(tmp_path) / privacy_scan.USER_LIST


def project_list(tmp_path, folder):
    return lists_folder(tmp_path) / privacy_scan.PROJECT_LISTS / f"{read_config(folder)['id']}.txt"


def privacy(capsys, *words):
    code = sessions.main(['privacy', *words])
    out, err = capsys.readouterr()
    return code, out + err


def turn_on(capsys):
    code, said = privacy(capsys, 'on', '--apply', '--name', PUBLIC)
    assert code == 0, said
    return said


def snapshot(folder, tmp_path):
    """Every file of the repo (git objects, index and the sessions database aside) and of the lists folder."""
    seen = {}
    for base in (folder, lists_folder(tmp_path)):
        for path in sorted(base.rglob('*')) if base.exists() else []:
            relative = path.relative_to(base).as_posix()
            if path.is_file() and not relative.startswith(('.git/objects/', '.git/index', '.claude/session-roles/')):
                seen[f'{base.name}/{relative}'] = path.read_bytes()
    return seen


def states(folder):
    claude_md = folder / 'CLAUDE.md'
    return (section.section_state(claude_md, sessions_privacy.privacy_block_text(),
                                  heading=sessions_privacy.PRIVACY_HEADING),
            section.section_state(claude_md, sessions_privacy.private_block_text(),
                                  heading=sessions_privacy.PRIVATE_HEADING))


@pytest.fixture
def repo(tmp_path):
    """The set-up project folder (conftest in_project) as a git repo with one clean commit; the user list holds
    Quillon. No hook installed."""
    folder = Path.cwd()
    git(folder, 'init', '-q', '-b', 'main')
    git(folder, 'config', 'user.name', 'Test Writer')
    git(folder, 'config', 'user.email', 'writer@example.invalid')
    user_list(tmp_path).parent.mkdir(parents=True, exist_ok=True)
    user_list(tmp_path).write_bytes(b'Quillon\n')
    commit(folder, 'README.md', '# Project\n', 'start')
    return folder


def with_remote(folder, tmp_path):
    remote = tmp_path / 'remote.git'
    git(tmp_path, 'init', '-q', '--bare', '-b', 'main', str(remote))
    git(folder, 'remote', 'add', 'origin', remote.as_posix())


# -- on / off ----------------------------------------------------------------------------------------------------------

def test_on_plan_writes_nothing(repo, tmp_path, capsys):
    before = snapshot(repo, tmp_path)
    code, said = privacy(capsys, 'on', '--name', PUBLIC)
    assert code == 0, said
    assert '--apply' in said and 'pre-commit' in said and '.gitignore' in said
    assert snapshot(repo, tmp_path) == before


def test_on_apply_writes_config_gitignore_identity_hooks_block(repo, tmp_path, capsys):
    said = turn_on(capsys)
    config = read_config(repo)
    assert config['mode'] is True and config['identity']['name'] == PUBLIC
    ignored = (repo / '.gitignore').read_text(encoding='utf-8').splitlines()
    assert all(line in ignored for line in MACHINE_ONLY) and '!.env.example' in ignored
    assert git(repo, 'config', '--local', 'user.name') == PUBLIC
    assert privacy_hooks.hooks_active(repo) == (True, 'hooks active')
    assert states(repo) == ('same', 'same')
    listed = project_list(tmp_path, repo)
    assert listed.read_bytes() == b''
    assert home_form(user_list(tmp_path), tmp_path) in said and home_form(listed, tmp_path) in said
    assert tmp_path.as_posix().lower() not in said.lower()
    assert turn_on(capsys) and (repo / '.gitignore').read_text(encoding='utf-8').splitlines() == ignored  # again: same


def test_on_apply_needs_a_name_first_time(repo, tmp_path, capsys):
    code, said = privacy(capsys, 'on', '--apply')
    assert code == 2 and '--name' in said and read_config(repo) is None


def test_off_removes_only_our_hooks_keeps_lists(repo, tmp_path, capsys):
    turn_on(capsys)
    foreign = repo / '.git' / 'hooks' / 'post-commit'
    foreign.write_bytes(b'#!/bin/sh\necho foreign\n')
    code, said = privacy(capsys, 'off', '--apply')
    assert code == 0, said
    assert [privacy_hooks.hook_state(repo, name) for name in privacy_hooks.HOOKS] == ['absent'] * 3
    assert foreign.read_bytes() == b'#!/bin/sh\necho foreign\n'
    assert user_list(tmp_path).read_bytes() == b'Quillon\n' and project_list(tmp_path, repo).is_file()
    assert read_config(repo)['mode'] is False
    assert states(repo) == ('missing', 'missing')  # final-b M3: no mark: the private-paths block `on` wrote goes too
    assert all(line in said for line in sessions_privacy.GITIGNORE_LINES)  # the .gitignore lines named as kept


def test_off_keeps_the_private_paths_block_while_a_mark_holds(repo, capsys):
    turn_on(capsys)
    (repo / 'data').mkdir()
    assert privacy(capsys, 'mark', 'data', '--apply')[0] == 0
    code, said = privacy(capsys, 'off', '--apply')
    assert code == 0, said
    assert states(repo) == ('missing', 'same')


def test_off_keeps_the_pre_push_an_autonomous_project_relies_on(repo, capsys):
    claude_md = repo / 'CLAUDE.md'
    section.write_section(claude_md, section.template_text())
    turn_on(capsys)
    code, said = privacy(capsys, 'off', '--apply')
    assert code == 0, said
    assert [privacy_hooks.hook_state(repo, name) for name in privacy_hooks.HOOKS] == ['absent', 'absent', 'ours']
    assert section.section_state(claude_md, section.template_text()) == 'same'
    assert 'pre-push' in said


# -- check line --------------------------------------------------------------------------------------------------------

def test_check_hooks_path_changed_fails_and_gate_fails(repo, capsys):
    turn_on(capsys)
    git(repo, 'config', 'core.hooksPath', 'elsewhere')
    lines = sessions_privacy.check_lines(repo)
    assert len(lines) == 1 and lines[0][0] is False and lines[0][1].startswith('privacy: ')
    assert 'privacy on' in lines[0][1]
    code, said = privacy(capsys, 'scan')
    assert code == 1 and 'hooks' in said


def test_check_ok_line(repo, capsys):
    assert sessions_privacy.check_lines(repo) == []  # no privacy.json, no marks: no line
    turn_on(capsys)
    assert sessions_privacy.check_lines(repo) == [(True, 'privacy: hooks active, identity set, lists user 1 + project 0')]


def test_check_shows_no_identity_or_term(repo, tmp_path, capsys):
    turn_on(capsys)
    hooks = tmp_path / 'Brackwater-hooks'
    hooks.mkdir()
    git(repo, 'config', 'core.hooksPath', hooks.as_posix())
    git(repo, 'config', '--local', 'user.name', 'Somebody Else')
    lines = sessions_privacy.check_lines(repo, {**os.environ, 'USERNAME': 'Brackwater', 'USER': 'Brackwater'})
    text = ' '.join(line for _, line in lines).lower()
    assert lines and lines[0][0] is False and 'identity' in text and 'hooks' in text
    assert not [word for word in ('brackwater', 'lantern', 'somebody', 'example.invalid') if word in text]


# -- scan (the gate) ---------------------------------------------------------------------------------------------------

def test_gate_scans_changed_range_only(repo, tmp_path, capsys):
    with_remote(repo, tmp_path)
    old = commit(repo, 'a.md', 'a\n', 'notes for Quillon')
    base = commit(repo, 'b.md', 'b\n', 'clean')
    git(repo, 'push', '-q', 'origin', 'main')
    new = commit(repo, 'c.md', 'c\n', 'Quillon again')
    turn_on(capsys)
    code, said = privacy(capsys, 'scan', '--since', base)
    assert code == 1 and f'{new[:12]} (commit message)' in said and old[:12] not in said
    code, said = privacy(capsys, 'scan')  # default range: the commits no remote has
    assert code == 1 and new[:12] in said and old[:12] not in said


def test_gate_full_scans_history(repo, capsys):
    old = commit(repo, 'a.md', 'a\n', 'notes for Quillon')
    commit(repo, 'b.md', 'b\n', 'clean')
    turn_on(capsys)
    code, said = privacy(capsys, 'scan', '--since', 'HEAD')
    assert code == 0, said
    code, said = privacy(capsys, 'scan', '--full')
    assert code == 1 and f'{old[:12]} (commit message)' in said


def test_gate_scans_the_tracked_tree_and_ref_names(repo, capsys):
    commit(repo, 'notes.md', 'first\nAsk Quillon.\n', 'notes')
    git(repo, 'branch', 'for-quillon')
    turn_on(capsys)
    code, said = privacy(capsys, 'scan', '--since', 'HEAD')
    assert code == 1 and 'notes.md:2: private name U1' in said and '(ref name)' in said


def test_gate_accepts_real_identity_pair(repo, capsys):
    commit(repo, 'a.md', 'a\n', 'real pair', env=REAL)
    turn_on(capsys)
    code, said = privacy(capsys, 'scan', '--full')
    assert code == 1 and IDENTITY_KIND in said
    git(repo, 'config', '--local', 'user.name', REAL['GIT_AUTHOR_NAME'])
    git(repo, 'config', '--local', 'user.email', REAL['GIT_AUTHOR_EMAIL'])
    git(repo, 'config', '--local', 'sinter.privacy.realIdentity', 'true')
    code, said = privacy(capsys, 'scan', '--full')
    assert code == 0, said


# -- history, share ----------------------------------------------------------------------------------------------------

def test_history_read_only_counts(repo, tmp_path, capsys):
    commit(repo, 'notes.md', 'Ask Quillon.\n', 'notes for Quillon')
    before = snapshot(repo, tmp_path)
    code, said = privacy(capsys, 'history')
    assert code == 1 and 'private name U1: 2' in said
    assert snapshot(repo, tmp_path) == before
    code, said = privacy(capsys, 'history', '--out', 'temp/history.txt')
    assert code == 1 and 'notes.md:1: private name U1' in (repo / 'temp' / 'history.txt').read_text(encoding='utf-8')
    code, said = privacy(capsys, 'history', '--out', 'history.txt')
    assert code == 2 and 'temp/' in said and not (repo / 'history.txt').exists()


def test_history_writes_nothing_where_temp_leads_out_of_the_project(repo, tmp_path_factory, capsys):
    away = tmp_path_factory.mktemp('away')
    link_folder(repo / 'temp', away)
    code, said = privacy(capsys, 'history', '--out', 'temp/history.txt')
    assert code == 2 and 'temp/' in said and not list(away.iterdir())


def test_scan_and_history_say_how_many_names_they_look_for(repo, tmp_path, capsys):
    for verb in ('scan', 'history'):
        assert '  Private names: 1 loaded from 1 list\n' in privacy(capsys, verb)[1]
    user_list(tmp_path).unlink()
    for verb in ('scan', 'history'):
        code, said = privacy(capsys, verb)
        assert code == 0 and '  WARNING: private names: 0 loaded' in said, said


def test_share_creates_project_list_prints_publish_line(repo, tmp_path, capsys):
    commit(repo, 'docs/design.md', 'design\n', 'docs')
    before = snapshot(repo, tmp_path)
    code, said = privacy(capsys, 'share', '--name', PUBLIC)
    assert code == 0 and '--apply' in said and snapshot(repo, tmp_path) == before
    code, said = privacy(capsys, 'share', '--apply', '--name', PUBLIC)
    assert code == 0, said
    config = read_config(repo)
    assert config['shared'] == {'source_ref': 'main'} and config['mode'] is False
    assert config['owner_only'] == ['docs/']
    assert project_list(tmp_path, repo).read_bytes() == b''
    assert '/docs/** publish-ignore' in (repo / '.gitattributes').read_text(encoding='utf-8').splitlines()
    top = git(repo, 'rev-parse', '--show-toplevel')
    assert f'python sinter.py publish --repo {home_form(top, tmp_path)}' in said and 'from the Sinter folder' in said
    assert home_form(project_list(tmp_path, repo), tmp_path) in said
    assert tmp_path.as_posix().lower() not in said.lower()


# -- CLAUDE.md sections ------------------------------------------------------------------------------------------------

def test_two_sections_located_independently(tmp_path):
    path = tmp_path / 'CLAUDE.md'
    original = b'# Project\n\nIntro.\n'
    autonomous, private_mode = section.template_text(), sessions_privacy.privacy_block_text()
    heading = sessions_privacy.PRIVACY_HEADING
    for first, second in (((autonomous, section.HEADING), (private_mode, heading)),
                          ((private_mode, heading), (autonomous, section.HEADING))):
        path.write_bytes(original)
        assert section.write_section(path, first[0], heading=first[1]) == 'written'
        assert section.write_section(path, second[0], heading=second[1]) == 'written'
        both = path.read_bytes()
        second_part = both[both.index(second[1].encode('utf-8')):]
        assert section.remove_section(path, first[0], heading=first[1]) == 'removed'
        assert path.read_bytes() == original + b'\n' + second_part
        assert section.section_state(path, second[0], heading=second[1]) == 'same'
        assert section.write_section(path, first[0], heading=first[1]) == 'written'
        first_part = path.read_bytes()[path.read_bytes().index(first[1].encode('utf-8')):]
        assert section.remove_section(path, second[0], heading=second[1]) == 'removed'
        assert path.read_bytes() == original + b'\n' + first_part
        assert section.section_state(path, first[0], heading=first[1]) == 'same'


def test_section_written_key_per_heading(repo, capsys):
    with _writing(repo) as conn:
        store.set_setting(conn, section.WRITTEN_KEY, 'autonomous-hash')
    turn_on(capsys)
    assert section._written_hash(repo, section.WRITTEN_KEY) == 'autonomous-hash'
    assert section._written_hash(repo, sessions_privacy.PRIVACY_KEY) == \
        section.section_hash(sessions_privacy.privacy_block_text())
    assert section._written_hash(repo, sessions_privacy.PRIVATE_KEY) == \
        section.section_hash(sessions_privacy.private_block_text())


# -- D20: no verb prints a listed name ---------------------------------------------------------------------------------

def test_every_verb_masks_planted_name(repo, tmp_path, capsys):
    commit(repo, 'notes.md', 'Ask Quillon.\n', 'notes for Quillon')
    git(repo, 'branch', 'quillon-work')
    said = []
    for words in (['on', '--name', PUBLIC], ['on', '--apply', '--name', PUBLIC], ['check'], ['scan'],
                  ['scan', '--full'], ['history'], ['history', '--out', 'temp/history.txt'], ['share'],
                  ['share', '--apply']):
        said.append(privacy(capsys, *words)[1])
    sessions.main(['check'])
    said.append(''.join(capsys.readouterr()))
    (repo / 'more.md').write_bytes(b'Quillon was here\n')
    git(repo, 'add', '--', 'more.md')
    hook = subprocess.run(['git', 'commit', '-q', '-m', 'more'], cwd=repo, capture_output=True)
    hook_said = hook.stdout.decode('utf-8', 'replace') + hook.stderr.decode('utf-8', 'replace')
    assert hook.returncode != 0 and 'private name U1' in hook_said
    said.append(hook_said)
    for words in (['off'], ['off', '--apply']):
        said.append(privacy(capsys, *words)[1])
    joined = '\n'.join(said)
    assert 'privacy: hooks active' in joined and 'private name U1' in joined
    assert 'quillon' not in joined.lower()


# -- review fixes (T7 fix round 1) -------------------------------------------------------------------------------------

def test_check_says_so_when_privacy_json_is_gone(repo, capsys):
    """I1 (D8): privacy.json deleted while our hooks or the block remain -> one FAIL line, not silence."""
    turn_on(capsys)
    (repo / CONFIG).unlink()
    lines = sessions_privacy.check_lines(repo)
    assert len(lines) == 1 and lines[0][0] is False and 'privacy.json' in lines[0][1], lines
    assert 'privacy off --apply' in lines[0][1]
    code, said = privacy(capsys, 'check')
    assert code == 1 and 'FAIL' in said
    privacy_hooks.uninstall(repo)  # the block alone still says so
    assert [ok for ok, _ in sessions_privacy.check_lines(repo)] == [False]
    section.remove_section(repo / 'CLAUDE.md', sessions_privacy.privacy_block_text(),
                           heading=sessions_privacy.PRIVACY_HEADING)
    assert sessions_privacy.check_lines(repo) == []  # nothing of privacy mode left: no line


def test_share_owner_only_folder_is_held_back_from_publish(repo, capsys, monkeypatch):
    """I2: an owner_only folder named without a trailing `/` covers the files inside it for publish's reader."""
    commit(repo, 'notes/a.md', 'a\n', 'notes')
    config = new_config(PUBLIC)
    config['owner_only'] = ['notes']
    write_config(repo, config)
    code, said = privacy(capsys, 'share', '--apply')
    assert code == 0, said
    assert '/notes/** publish-ignore' in (repo / '.gitattributes').read_text(encoding='utf-8').splitlines()
    git(repo, 'add', '--', '.gitattributes')
    git(repo, 'commit', '-q', '-m', 'attributes')
    monkeypatch.syspath_prepend(str(Path(sessions.__file__).resolve().parents[3]))
    from sinterlib import publish_checks
    _, ignored = publish_checks.build_tree(repo, git(repo, 'rev-parse', 'HEAD'))
    assert 'notes/a.md' in ignored and 'README.md' not in ignored


def test_on_off_say_less_when_nothing_can_be_masked(repo, tmp_path, capsys):
    """M1 (D20): the lists unreadable -> no masker: on/off print no raw hook path or hook line."""
    turn_on(capsys)
    shared = tmp_path / 'Brackwater-hooks'
    shared.mkdir()
    (shared / 'pre-commit').write_bytes((repo / '.git' / 'hooks' / 'pre-commit').read_bytes())
    git(repo, 'config', 'core.hooksPath', shared.as_posix())
    user_list(tmp_path).write_bytes(bytes([0xff, 0xfe, 0x51, 0x00, 0xc3]))  # not UTF-8
    said = [privacy(capsys, *words)[1] for words in (['on'], ['off', '--apply'])]
    assert not [text for text in said if 'brackwater' in text.lower()], said
    assert 'cannot be masked' in said[1]


def test_block_hashes_kept_in_privacy_json_without_a_database(repo, tmp_path, capsys, monkeypatch):
    """M2: privacy-only repo (no sessions database): a later template replaces the block; off removes it."""
    turn_on(capsys)
    assert not list(repo.rglob('*.db'))
    blocks = read_config(repo)['blocks']
    assert blocks == {'privacy': section.section_hash(sessions_privacy.privacy_block_text()),
                      'private': section.section_hash(sessions_privacy.private_block_text())}
    newer = tmp_path / 'privacy-block-newer.md'
    newer.write_text(sessions_privacy.privacy_block_text() + '\n- A rule a later version adds.\n', encoding='utf-8')
    monkeypatch.setattr(sessions_privacy, 'PRIVACY_BLOCK', newer)
    code, said = privacy(capsys, 'on', '--apply')
    assert code == 0 and 'replaced' in said and 'edited by hand' not in said, said
    assert states(repo)[0] == 'same'
    newest = tmp_path / 'privacy-block-newest.md'
    newest.write_text(sessions_privacy.privacy_block_text() + '\n- Another rule.\n', encoding='utf-8')
    monkeypatch.setattr(sessions_privacy, 'PRIVACY_BLOCK', newest)
    code, said = privacy(capsys, 'off', '--apply')
    assert code == 0 and states(repo)[0] == 'missing', said


def test_gate_default_range_covers_every_local_branch(repo, tmp_path, capsys):
    """M4: unpushed commits on a branch other than HEAD's are scanned by default."""
    with_remote(repo, tmp_path)
    git(repo, 'push', '-q', 'origin', 'main')
    git(repo, 'checkout', '-q', '-b', 'side')
    side = commit(repo, 's.md', 's\n', 'side work for Quillon')
    git(repo, 'checkout', '-q', 'main')
    turn_on(capsys)
    code, said = privacy(capsys, 'scan')
    assert code == 1 and side[:12] in said and 'no remote' not in said, said


def test_gate_default_range_covers_detached_head(repo, tmp_path, capsys):
    """X1 N1: a commit on a detached HEAD (no branch points at it) is in the default range, also once no branch is
    left (fail closed)."""
    with_remote(repo, tmp_path)
    git(repo, 'push', '-q', 'origin', 'main')
    git(repo, 'checkout', '-q', '--detach')
    loose = commit(repo, 'd.md', 'd\n', 'detached notes for Quillon')
    turn_on(capsys)
    code, said = privacy(capsys, 'scan')
    assert code == 1 and loose[:12] in said, said
    git(repo, 'branch', '-q', '-D', 'main')
    code, said = privacy(capsys, 'scan')
    assert code == 1 and loose[:12] in said, said


def test_gate_with_no_remote_scans_everything_and_says_so(repo, capsys):
    """M4: no remote -> every branch's whole history (fail closed), one line pointing at privacy history."""
    old = commit(repo, 'a.md', 'a\n', 'notes for Quillon')
    commit(repo, 'b.md', 'b\n', 'clean')
    turn_on(capsys)
    code, said = privacy(capsys, 'scan')
    assert code == 1 and old[:12] in said and 'no remote' in said and 'privacy history' in said, said


def test_plans_say_needs_name_once(repo, capsys):
    """M5: the plan line says what --name needs once, not twice."""
    for words in (['on'], ['share']):
        code, said = privacy(capsys, *words)
        assert code == 0 and said.count('--name NAME') == 1, said


def test_on_apply_hooks_changed_under_it_leaves_mode_off(repo, capsys, monkeypatch):
    """M6: a hook file changed under `on --apply` -> nothing else written, mode not on, the user told to run again."""
    monkeypatch.setattr(privacy_hooks, 'apply_changes',
                        lambda changes, yes: [f'{changes[0].path}: {privacy_hooks.CHANGED}'])
    code, said = privacy(capsys, 'on', '--apply', '--name', PUBLIC)
    assert code == 1 and read_config(repo) is None and 'privacy on --apply' in said, said
    assert not (repo / '.gitignore').exists()


def edit_block(repo):
    claude_md = repo / 'CLAUDE.md'
    heading = sessions_privacy.PRIVACY_HEADING.encode('utf-8')
    data = claude_md.read_bytes()
    edited = data.replace(heading + b'\n', heading + b'\nMy own line.\n', 1)
    assert edited != data
    claude_md.write_bytes(edited)
    return edited


def test_on_keeps_a_block_edited_by_hand(repo, capsys):
    """M7: `on --apply` never overwrites a privacy block edited by hand (refused-edited, exit 1)."""
    turn_on(capsys)
    edited = edit_block(repo)
    code, said = privacy(capsys, 'on', '--apply')
    assert code == 1 and 'edited by hand' in said and (repo / 'CLAUDE.md').read_bytes() == edited


def test_off_keeps_a_block_edited_by_hand(repo, capsys):
    """M7: `off --apply` keeps a privacy block edited by hand (edited-kept, exit 1)."""
    turn_on(capsys)
    edited = edit_block(repo)
    code, said = privacy(capsys, 'off', '--apply')
    assert code == 1 and 'remove it yourself' in said
    assert states(repo) == ('edited', 'missing')  # no mark: the private-paths block goes (final-b M3)
    kept = edited.split(sessions_privacy.PRIVATE_HEADING.encode('utf-8'))[0].rstrip()
    assert kept in (repo / 'CLAUDE.md').read_bytes()


def test_share_prints_listed_names_masked(repo, tmp_path, capsys):
    """final-b M4, X1 N2 (D20): branch, owner-only entries, .gitattributes lines and the repo path go through the
    masker: a branch, folder or repo named after a listed name is printed as ***."""
    user_list(tmp_path).write_bytes(b'Quillon\nAcme\n')  # Acme: the repo folder (conftest project)
    git(repo, 'checkout', '-q', '-b', 'quillon-work')
    commit(repo, 'Quillon-notes/a.md', 'a\n', 'notes')
    config = new_config(PUBLIC)
    config['owner_only'] = ['Quillon-notes/']
    write_config(repo, config)
    for words in (['share'], ['share', '--apply']):
        code, said = privacy(capsys, *words)
        assert code == 0, said
        assert 'quillon' not in said.lower() and 'acme' not in said.lower() and '***' in said, said


def test_share_with_unreadable_lists_prints_no_parent_folder(tmp_path, capsys, monkeypatch):
    """j277 final-d N3 (D20): nothing can mask (the lists are unreadable): the publish line names the repo as `<repo>`,
    never the folders above it (a client folder), nor the repo's own name."""
    folder = tmp_path / 'Clientco' / 'Widgetapp'
    folder.mkdir(parents=True)
    git(folder, 'init', '-q', '-b', 'main')
    git(folder, 'config', 'user.name', 'Test Writer')
    git(folder, 'config', 'user.email', 'writer@example.invalid')
    commit(folder, 'README.md', '# Project\n', 'start')
    monkeypatch.chdir(folder)
    user_list(tmp_path).parent.mkdir(parents=True, exist_ok=True)
    user_list(tmp_path).mkdir()  # a folder at the list's path: unreadable in any mode
    code, said = privacy(capsys, 'share')
    assert code == 0 and 'publish --repo' in said, said
    assert '<repo>' in said and 'clientco' not in said.lower() and 'widgetapp' not in said.lower(), said


def test_failed_scan_prints_no_home_path(repo, tmp_path, capsys):
    """final-b M4 (D20): the lists unreadable (no scope to mask with): the list path as ~, the fix, no home path."""
    user_list(tmp_path).unlink()
    user_list(tmp_path).mkdir()  # a folder at the list's path: unreadable in any mode
    for verb in ('scan', 'history'):
        code, said = privacy(capsys, verb)
        assert code == 2 and home_form(user_list(tmp_path), tmp_path) in said, said
        assert str(tmp_path).lower() not in said.lower() and tmp_path.as_posix().lower() not in said.lower()


def publish_modules(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(sessions.__file__).resolve().parents[3]))
    from sinterlib import publish_checks, publish_repo
    return publish_checks, publish_repo


@pytest.mark.parametrize('branch', ['fix#12', 'user@topic', 'caf\u00e9'])
def test_share_refuses_a_branch_name_publish_refuses(repo, capsys, monkeypatch, branch):
    """final-b M5 (a): share and publish take the same branch names and say the same: no share/publish loop."""
    _, publish_repo = publish_modules(monkeypatch)
    assert publish_repo.SOURCE_REF.pattern == sessions_report.BRANCH_NAME.pattern
    assert publish_repo.BRANCH_REFUSED == sessions_report.BRANCH_REFUSED
    git(repo, 'checkout', '-q', '-b', branch)
    code, said = privacy(capsys, 'share', '--apply', '--name', PUBLIC)
    assert code == 2 and sessions_report.BRANCH_REFUSED in said and read_config(repo) is None, said
    with pytest.raises(Exception, match='rename it'):
        publish_repo._source(repo, branch)


def test_share_without_owner_only_writes_the_root_attributes_publish_needs(repo, capsys, monkeypatch):
    """final-b M5 (b): nothing owner-only: share makes an empty root .gitattributes and says to commit it."""
    publish_checks, _ = publish_modules(monkeypatch)
    code, said = privacy(capsys, 'share', '--apply', '--name', PUBLIC)
    assert code == 0 and (repo / '.gitattributes').read_bytes() == b'' and 'commit .gitattributes' in said, said
    git(repo, 'add', '--', '.gitattributes')
    git(repo, 'commit', '-q', '-m', 'attributes')
    _, ignored = publish_checks.build_tree(repo, git(repo, 'rev-parse', 'HEAD'), owner_only=[])
    assert not ignored


def test_share_refuses_a_detached_head(repo, capsys):
    """M7: share needs a branch to record as the source."""
    git(repo, 'checkout', '-q', '--detach')
    code, said = privacy(capsys, 'share')
    assert code == 2 and 'not on a branch' in said


def test_scan_since_refuses_an_option(repo, capsys):
    """M7: `--since -x` is refused, never passed to git as an option."""
    code, said = privacy(capsys, 'scan', '--since=-x')
    assert code == 2 and 'not an option' in said
