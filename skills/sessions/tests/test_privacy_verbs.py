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
import sessions_store as store
from outside_hook_privacy import read_config
from privacy_commits import IDENTITY_KIND, MACHINE_ONLY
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
    assert user_list(tmp_path).as_posix() in said and listed.as_posix() in said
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
    assert f'python sinter.py publish --repo {top}' in said and 'from the Sinter folder' in said
    assert project_list(tmp_path, repo).as_posix() in said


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
