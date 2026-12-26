"""j277 T9: `sessions.py privacy mark` / `unmark` (spec D22, D24; plan P7, P9, P10): the privacy.json `private` entry,
the .gitignore line, Claude Code's Read deny in the repo's and the workspace's .claude/settings.json, the CLAUDE.md
private-paths block and the `private:` check line. Repos and workspaces under the temp folder only; git only there."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import privacy_hooks
import sessions
import sessions_claude_md as section
import sessions_privacy
import sessions_privacy_mark as marks
from outside_hook_privacy import NoTrustedStore, level_of, matches, read_config
from sessions_base import Refusal

pytestmark = pytest.mark.usefixtures('privacy_git')


def git(cwd, *args):
    done = subprocess.run(['git', *args], cwd=cwd, capture_output=True)
    assert done.returncode == 0, done.stderr.decode(errors='replace')
    return done.stdout.decode('utf-8', 'replace').strip()


def new_repo(folder):
    folder.mkdir(parents=True, exist_ok=True)
    git(folder, 'init', '-q', '-b', 'main')
    git(folder, 'config', 'user.name', 'Test Writer')
    git(folder, 'config', 'user.email', 'writer@example.invalid')
    return folder


@pytest.fixture
def repo(monkeypatch):
    """The set-up project folder (conftest in_project) as a git repo; run as the user's terminal would."""
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    return new_repo(Path.cwd())


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """`ws/app` a repo inside the workspace `ws` (its .claude/settings.json holds other keys); cwd `ws/app/sub`."""
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    ws = tmp_path / 'ws'
    app = new_repo(ws / 'app')
    (app / 'sub').mkdir()
    (app / 'data').mkdir()
    (ws / '.claude').mkdir(parents=True)
    held = {'model': 'haiku', 'permissions': {'allow': ['Bash(ls)'], 'deny': ['Read(/secrets/**)']}, 'env': {'A': '1'}}
    (ws / '.claude' / 'settings.json').write_bytes(json.dumps(held, indent=2).encode('utf-8'))
    monkeypatch.chdir(app / 'sub')
    return ws


def privacy(capsys, *words, env=None):
    code = sessions.main(['privacy', *words], env=env)
    out, err = capsys.readouterr()
    return code, out + err


def settings(folder):
    return json.loads((folder / '.claude' / 'settings.json').read_bytes().decode('utf-8'))


def denied(folder):
    path = folder / '.claude' / 'settings.json'
    return settings(folder).get('permissions', {}).get('deny', []) if path.exists() else []


def ignored(folder):
    path = folder / '.gitignore'
    return path.read_bytes().decode('utf-8').splitlines() if path.exists() else []


def marked(folder):
    """The `private` entries as (path, level); the `added` record left out."""
    return [(entry['path'], entry['level']) for entry in read_config(folder)['private']]


def block_state(folder):
    return section.section_state(folder / 'CLAUDE.md', sessions_privacy.private_block_text(),
                                 heading=sessions_privacy.PRIVATE_HEADING)


def files_of(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob('*'))
            if path.is_file() and '.git' not in path.relative_to(folder).parts}


def test_mark_adds_gitignore_deny_block(repo, capsys):
    (repo / 'data').mkdir()
    before = files_of(repo)
    code, said = privacy(capsys, 'mark', 'data')
    assert code == 0, said
    assert '--apply' in said and 'Read(/data/**)' in said
    assert files_of(repo) == before  # a plan writes nothing
    code, said = privacy(capsys, 'mark', 'data', '--apply')
    assert code == 0, said
    assert read_config(repo)['private'] == [{'path': '/data/', 'level': 'restricted',
                                             'added': {'gitignore': True, 'deny': ['.claude/settings.json']}}]
    assert '/data/' in ignored(repo)
    assert denied(repo) == ['Read(/data/**)']
    assert block_state(repo) == 'same'
    code, said = privacy(capsys, 'mark', 'data', '--apply')  # again: nothing doubled
    assert code == 0, said
    assert ignored(repo).count('/data/') == 1 and denied(repo) == ['Read(/data/**)']
    assert len(read_config(repo)['private']) == 1


def test_workspace_settings_get_line(workspace, capsys):
    app = workspace / 'app'
    assert marks.workspace_of(app) == workspace
    code, said = privacy(capsys, 'mark', '../data', '--apply')
    assert code == 0, said
    held = settings(workspace)
    assert list(held) == ['model', 'permissions', 'env'] and held['env'] == {'A': '1'}
    assert held['permissions']['allow'] == ['Bash(ls)']
    assert held['permissions']['deny'] == ['Read(/secrets/**)', 'Read(/app/data/**)']
    assert denied(app) == ['Read(/data/**)']
    assert read_config(app)['private'][0]['added']['deny'] == ['.claude/settings.json', '../.claude/settings.json']
    code, said = privacy(capsys, 'mark', '*.xlsx', '--apply')
    assert code == 0, said
    assert denied(workspace)[-1] == 'Read(/app/**/*.xlsx)' and denied(app)[-1] == 'Read(/**/*.xlsx)'
    assert privacy(capsys, 'unmark', '/data/', '--apply')[0] == 0  # what mark added goes again
    assert denied(workspace) == ['Read(/secrets/**)', 'Read(/app/**/*.xlsx)'] and denied(app) == ['Read(/**/*.xlsx)']


def test_workspace_walk_stops_below_home(tmp_path):
    app = new_repo(tmp_path / 'app')  # its parent is the home folder (conftest): never a workspace
    (tmp_path / '.claude').mkdir(exist_ok=True)
    (tmp_path / '.claude' / 'settings.json').write_bytes(b'{}')
    assert marks.workspace_of(app) is None


def test_mark_existing_path_stored_anchored(repo, tmp_path, monkeypatch):
    (repo / 'a').mkdir()
    (repo / 'a' / 'b.xlsx').write_bytes(b'x')
    assert marks.mark_pattern(repo, 'a') == '/a/'
    assert marks.mark_pattern(repo, str(repo / 'a' / 'b.xlsx')) == '/a/b.xlsx'
    monkeypatch.chdir(repo / 'a')
    assert marks.mark_pattern(repo, 'b.xlsx') == '/a/b.xlsx'
    assert marks.mark_pattern(repo, '.') == '/a/'
    assert marks.mark_pattern(repo, '*.xlsx') == '*.xlsx'  # a glob as typed, whatever the current folder
    outside = tmp_path / 'elsewhere.txt'
    outside.write_bytes(b'x')
    with pytest.raises(Refusal, match='outside'):
        marks.mark_pattern(repo, str(outside))
    with pytest.raises(Refusal):
        marks.mark_pattern(repo, str(repo))


def link_folder(target, link):
    """A symbolic link, else (Windows without Developer Mode) a junction."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if sys.platform != 'win32':
            pytest.skip('symbolic links not allowed here')
        import _winapi
        _winapi.CreateJunction(str(target), str(link))


def test_mark_from_a_linked_folder_stays_in_the_repo(repo, tmp_path, monkeypatch):
    (repo / 'a').mkdir()
    (repo / 'a' / 'b.xlsx').write_bytes(b'x')
    link_folder(repo, tmp_path / 'linked')
    monkeypatch.chdir(tmp_path / 'linked' / 'a')
    assert marks.mark_pattern(repo, 'b.xlsx') == '/a/b.xlsx'


def test_glob_mark_deny_and_gitignore_forms(repo, capsys):
    (repo / 'data').mkdir()
    (repo / 'a').mkdir()
    (repo / 'a' / 'b.csv').write_bytes(b'1')
    for target, pattern, rule in (('*.xlsx', '*.xlsx', 'Read(/**/*.xlsx)'), ('data/', '/data/', 'Read(/data/**)'),
                                  ('/a/b.csv', '/a/b.csv', 'Read(/a/b.csv)')):
        assert marks.mark_pattern(repo, target) == pattern
        assert marks.deny_rule(pattern) == rule
        code, said = privacy(capsys, 'mark', target, '--apply')
        assert code == 0, said
        assert pattern in ignored(repo) and rule in denied(repo)
    assert marks.deny_rule('data/') == 'Read(/**/data/**)'  # slash-less folder: any depth, as gitignore
    assert marks.deny_rule('/data/', 'app') == 'Read(/app/data/**)'
    assert marks.deny_rule('*.xlsx', 'a/b') == 'Read(/a/b/**/*.xlsx)'
    assert marks.deny_rule('/drafts (old)/') == 'Read(/drafts [(]old[)]/**)'  # Claude Code's literal parenthesis


def test_unmark_removes_them(repo, capsys):
    """final-b M3: unmark of the last mark leaves the tree as before the mark: files mark made go when left empty."""
    (repo / 'data').mkdir()
    before_mark, had_claude = files_of(repo), (repo / '.claude').exists()
    code, said = privacy(capsys, 'mark', 'data', '--apply')
    assert code == 0, said
    before = files_of(repo)
    code, said = privacy(capsys, 'unmark', 'data')
    assert code == 0, said
    assert files_of(repo) == before and 'mark made it' in said
    code, said = privacy(capsys, 'unmark', 'data', '--apply')
    assert code == 0, said
    assert files_of(repo) == before_mark and (repo / '.claude').exists() == had_claude
    assert block_state(repo) == 'missing'  # mode off, no mark left: the block goes too


def test_unmark_keeps_a_file_mark_made_that_holds_more(repo, capsys):
    (repo / 'data').mkdir()
    assert privacy(capsys, 'mark', 'data', '--apply')[0] == 0
    (repo / '.gitignore').write_bytes((repo / '.gitignore').read_bytes() + b'build/\n')
    assert privacy(capsys, 'unmark', 'data', '--apply')[0] == 0
    assert ignored(repo) == ['build/'] and not (repo / '.claude' / 'privacy.json').exists()


def test_unmark_of_the_last_mark_removes_what_mark_made_in_the_workspace(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    ws = tmp_path / 'ws'
    app = new_repo(ws / 'app')
    (ws / 'CLAUDE.md').write_bytes(b'# ws\n')
    (app / 'data').mkdir()
    monkeypatch.chdir(app)
    before = files_of(ws)
    assert privacy(capsys, 'mark', 'data', '--apply')[0] == 0
    assert denied(ws) == ['Read(/app/data/**)']
    code, said = privacy(capsys, 'unmark', 'data', '--apply')
    assert code == 0, said
    assert files_of(ws) == before and not (ws / '.claude').exists(), said  # app/.claude: sessions.py's own folder


@pytest.mark.parametrize('escape', ['../outside/.gitignore', 'ABSOLUTE'])
def test_unmark_never_removes_a_created_entry_outside_the_repo(tmp_path, monkeypatch, capsys, escape):
    """j277 final-d N2: `created` comes from a tracked file: an entry leaving the repo (`..`, an absolute path) is
    skipped with a warning, the blank file it names stays. Everything under tmp_path."""
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    box = tmp_path / 'box'
    app = new_repo(box / 'app')
    outside = box / 'outside' / '.gitignore'
    outside.parent.mkdir()
    outside.write_bytes(b'')
    (app / 'data').mkdir()
    monkeypatch.chdir(app)
    assert privacy(capsys, 'mark', 'data', '--apply')[0] == 0
    config = json.loads((app / '.claude' / 'privacy.json').read_bytes().decode('utf-8'))
    config['created'] += [outside.as_posix() if escape == 'ABSOLUTE' else escape]
    (app / '.claude' / 'privacy.json').write_bytes(json.dumps(config, indent=2).encode('utf-8'))
    code, said = privacy(capsys, 'unmark', 'data', '--apply')
    assert code == 0, said
    assert outside.exists() and 'outside the repo' in said and 'kept' in said, said
    assert not (app / '.claude' / 'privacy.json').exists()  # the entry inside the repo still goes


@pytest.mark.parametrize('entry', ['l/../../x/.gitignore', 'l/.gitignore'])
def test_unmark_acts_on_the_path_it_judged(repo, tmp_path, capsys, entry):
    # Fault: judged through the link, inside; removed as text, outside. Behind a link nothing is one mark made.
    (repo / 'a' / 'b').mkdir(parents=True)
    theirs = repo.parent / 'x'
    theirs.mkdir()
    (theirs / '.gitignore').write_bytes(b'')
    link_folder(repo / 'a' / 'b' if '..' in entry else theirs, repo / 'l')
    (repo / 'data').mkdir()
    assert privacy(capsys, 'mark', 'data', '--apply')[0] == 0
    place = repo / '.claude' / 'privacy.json'
    config = json.loads(place.read_bytes().decode('utf-8'))
    config['created'].append(entry)
    place.write_bytes(json.dumps(config, indent=2).encode('utf-8'))
    code, said = privacy(capsys, 'unmark', 'data', '--apply')
    assert code == 0 and (theirs / '.gitignore').exists() and 'outside the repo' in said, said


def test_unmark_keeps_a_rule_another_mark_needs(repo, capsys):
    (repo / 'data').mkdir()
    assert privacy(capsys, 'mark', 'data', '--apply')[0] == 0
    assert privacy(capsys, 'mark', '/data/**', '--apply')[0] == 0  # a glob giving the same deny line
    assert denied(repo) == ['Read(/data/**)']
    code, said = privacy(capsys, 'unmark', '/data/**', '--apply')
    assert code == 0, said
    assert denied(repo) == ['Read(/data/**)'] and marked(repo) == [('/data/', 'restricted')]
    assert '/data/' in ignored(repo) and '/data/**' not in ignored(repo)


def test_unmark_takes_a_doubled_entry_out_whole(repo, capsys):
    (repo / 'data').mkdir()
    assert privacy(capsys, 'mark', 'data', '--apply')[0] == 0
    config = read_config(repo)
    config['private'].append({'path': '/data/', 'level': 'own'})  # doubled by hand
    (repo / '.claude' / 'privacy.json').write_bytes(json.dumps(config).encode('utf-8'))
    assert privacy(capsys, 'unmark', 'data', '--apply')[0] == 0
    assert read_config(repo) is None and denied(repo) == []  # privacy.json mark made, left empty: gone (final-b M3)


def test_mark_works_with_mode_off(repo, tmp_path, capsys):
    code, said = privacy(capsys, 'mark', '--apply')  # no target: creates private/ and marks it
    assert code == 0, said
    assert (repo / 'private').is_dir()
    config = read_config(repo)
    assert config['mode'] is False and marked(repo) == [('/private/', 'restricted')]
    assert privacy_hooks.hook_state(repo, 'pre-commit') == 'absent'
    state = tmp_path / '.claude' / 'sinter'  # no names list needed; j325 T9's guard-paths.json alone is there
    assert [path.name for path in state.iterdir()] == ['guard-paths.json']
    assert marks.mark_check_lines(repo) == [(True, 'private: 1 path, ignored, denied')]


def test_tracked_path_warns_nothing_untracked_without_yes(repo, capsys):
    (repo / 'data').mkdir()
    (repo / 'data' / 'a.csv').write_bytes(b'1\n')
    git(repo, 'add', '--', 'data/a.csv')
    git(repo, 'commit', '-q', '-m', 'start')
    code, said = privacy(capsys, 'mark', 'data', '--apply')
    assert code == 0, said
    assert 'tracked' in said and 'history' in said and '--untrack' in said
    assert git(repo, 'ls-files') == 'data/a.csv'
    plan = marks.mark_plan(repo, 'data', 'restricted')
    assert plan.tracked == ['data/a.csv']
    marks.apply_mark(plan, lambda files: False)
    assert git(repo, 'ls-files') == 'data/a.csv'
    code, said = privacy(capsys, 'mark', 'data', '--apply', '--untrack')
    assert code == 0, said
    assert 'data/a.csv' not in git(repo, 'ls-files').splitlines()
    assert (repo / 'data' / 'a.csv').read_bytes() == b'1\n'  # out of the index only


def test_glob_warns(repo, capsys):
    (repo / 'data').mkdir()
    code, said = privacy(capsys, 'mark', '*.xlsx')
    assert code == 0, said
    assert 'glob' in said and 'folder' in said
    code, said = privacy(capsys, 'mark', 'data')
    assert code == 0 and 'glob' not in said


def test_unmarked_private_flagged(repo, capsys):
    (repo / 'private').mkdir()
    lines = sessions_privacy.check_lines(repo)
    assert any(not ok and '`private/` not marked' in line and 'privacy mark private' in line for ok, line in lines)
    code, said = privacy(capsys, 'mark', 'private', '--apply')
    assert code == 0, said
    assert marks.mark_check_lines(repo) == [(True, 'private: 1 path, ignored, denied')]
    (repo / '.gitignore').write_bytes(b'')
    (ok, line), = marks.mark_check_lines(repo)
    assert not ok and '.gitignore' in line and 'privacy mark' in line


def test_renamed_repo_stale_and_missing_deny_flagged(workspace, monkeypatch, capsys):
    code, said = privacy(capsys, 'mark', '../data', '--apply')
    assert code == 0, said
    assert denied(workspace)[-1] == 'Read(/app/data/**)'
    monkeypatch.chdir(workspace)
    os.rename(workspace / 'app', workspace / 'app2')
    moved = workspace / 'app2'
    (ok, line), = marks.mark_check_lines(moved)
    assert not ok and 'stale' in line and 'missing' in line and 'privacy mark' in line
    monkeypatch.chdir(moved)
    code, said = privacy(capsys, 'mark', 'data', '--apply')  # the fix: mark again
    assert code == 0, said
    assert denied(workspace) == ['Read(/secrets/**)', 'Read(/app2/data/**)']
    assert marks.mark_check_lines(moved) == [(True, 'private: 1 path, ignored, denied')]


def test_a_users_own_deny_for_an_absent_folder_is_kept(workspace, capsys):
    """final-b M1: a workspace line mark never wrote stays though its folder is absent; only lines mark recorded go."""
    held = settings(workspace)
    held['permissions']['deny'].append('Read(/clients/data/**)')  # the user's own; `clients` not cloned here
    (workspace / '.claude' / 'settings.json').write_bytes(json.dumps(held, indent=2).encode('utf-8'))
    code, said = privacy(capsys, 'mark', '../data', '--apply')
    assert code == 0, said
    assert denied(workspace) == ['Read(/secrets/**)', 'Read(/clients/data/**)', 'Read(/app/data/**)']
    assert 'kept (not written by mark' in said
    assert read_config(workspace / 'app')['private'][0]['added']['rules'] == ['Read(/app/data/**)']
    assert marks.mark_check_lines(workspace / 'app') == [(True, 'private: 1 path, ignored, denied')]
    assert privacy(capsys, 'unmark', '/data/', '--apply')[0] == 0
    assert denied(workspace) == ['Read(/secrets/**)', 'Read(/clients/data/**)']


def test_mark_lower_than_existing_refused(repo, capsys):
    (repo / 'data').mkdir()
    (repo / 'notes').mkdir()
    assert privacy(capsys, 'mark', 'data', '--apply')[0] == 0
    code, said = privacy(capsys, 'mark', 'data', '--level', 'own', '--apply')
    assert code == 2
    assert marks.LOWERING in said and 'unmark' not in said
    assert marked(repo) == [('/data/', 'restricted')]
    assert privacy(capsys, 'mark', 'notes', '--level', 'own', '--apply')[0] == 0
    assert privacy(capsys, 'mark', 'notes', '--apply')[0] == 0  # raising is free
    assert marked(repo)[-1] == ('/notes/', 'restricted')


def test_unmark_from_session_refused(repo, capsys):
    (repo / 'data').mkdir()
    assert privacy(capsys, 'mark', 'data', '--apply')[0] == 0
    code, said = privacy(capsys, 'unmark', 'data', '--apply', env={**os.environ, 'CLAUDE_CODE_SESSION_ID': 'x'})
    assert code == 2 and 'own terminal' in said
    assert marked(repo) == [('/data/', 'restricted')]


def test_unparseable_settings_refused_never_overwritten(repo, capsys):
    (repo / 'data').mkdir()
    (repo / '.claude').mkdir(exist_ok=True)
    broken = b'{"permissions": {"deny": [\n'
    (repo / '.claude' / 'settings.json').write_bytes(broken)
    code, said = privacy(capsys, 'mark', 'data', '--apply')
    assert code == 1
    assert '.claude/settings.json' in said and 'fix' in said and 'Read(/data/**)' in said
    assert (repo / '.claude' / 'settings.json').read_bytes() == broken
    assert '/data/' in ignored(repo)  # the other pieces still land


def test_settings_keep_line_endings_and_indent(repo, capsys):
    (repo / 'data').mkdir()
    (repo / '.claude').mkdir(exist_ok=True)
    (repo / '.claude' / 'settings.json').write_bytes(b'{\r\n    "model": "x"\r\n}\r\n')
    assert privacy(capsys, 'mark', 'data', '--apply')[0] == 0
    data = (repo / '.claude' / 'settings.json').read_bytes()
    assert b'\r\n    "model": "x",\r\n' in data and b'\n' not in data.replace(b'\r\n', b'')
    assert denied(repo) == ['Read(/data/**)']


def is_ignored(folder, name):
    done = subprocess.run(['git', 'check-ignore', '-q', '--', name], cwd=folder, capture_output=True)
    assert done.returncode in (0, 1), done.stderr.decode(errors='replace')
    return done.returncode == 0


def test_existing_name_with_glob_characters_marked_literally(repo, capsys):
    """Review I1: an existing `a[1].csv` is a path, its `[` escaped as `[[]`: ignored, denied and covered; `a1.csv`
    (what the bare class would match) is not. A glob that names no file stays a glob."""
    (repo / 'a[1].csv').write_bytes(b'1')
    (repo / 'a1.csv').write_bytes(b'1')
    assert marks.mark_pattern(repo, 'a[1].csv') == '/a[[]1].csv'
    assert marks.mark_pattern(repo, 'b[0-9].csv') == 'b[0-9].csv'
    code, said = privacy(capsys, 'mark', 'a[1].csv', '--apply')
    assert code == 0 and 'glob' not in said, said
    assert '/a[[]1].csv' in ignored(repo) and denied(repo) == ['Read(/a[[]1].csv)']
    assert is_ignored(repo, 'a[1].csv') and not is_ignored(repo, 'a1.csv')
    assert matches('/a[[]1].csv', 'a[1].csv', False) and not matches('/a[[]1].csv', 'a1.csv', False)
    assert level_of(repo / 'a[1].csv', NoTrustedStore('absent')) == 'restricted'
    assert level_of(repo / 'a1.csv', NoTrustedStore('absent')) is None


def test_existing_path_stored_in_its_disk_case(repo, capsys):
    """Review I2: each name as its folder lists it. POSIX: a different-case path does not exist, kept as typed."""
    (repo / 'Data' / 'Sub').mkdir(parents=True)
    (repo / 'Data' / 'Sub' / 'f.csv').write_bytes(b'1')
    if sys.platform != 'win32':
        assert marks.mark_pattern(repo, 'DATA') == '/DATA'
        return
    assert marks.mark_pattern(repo, 'DATA') == '/Data/'
    assert marks.mark_pattern(repo, 'data/SUB/F.CSV') == '/Data/Sub/f.csv'
    code, said = privacy(capsys, 'mark', 'DATA', '--apply')
    assert code == 0, said
    assert denied(repo) == ['Read(/Data/**)'] and '/Data/' in ignored(repo)


def test_unmark_keeps_lines_the_user_wrote(repo, capsys):
    """Review M1: unmark takes out only the lines mark added; a line there before the mark stays."""
    (repo / 'data').mkdir()
    (repo / '.gitignore').write_bytes(b'/data/\n')
    (repo / '.claude').mkdir(exist_ok=True)
    (repo / '.claude' / 'settings.json').write_bytes(b'{"permissions": {"deny": ["Read(/data/**)"]}}\n')
    assert privacy(capsys, 'mark', 'data', '--apply')[0] == 0
    assert read_config(repo)['private'][0]['added'] == {'gitignore': False, 'deny': []}
    code, said = privacy(capsys, 'unmark', 'data', '--apply')
    assert code == 0, said
    assert read_config(repo) is None  # mark made privacy.json; the user's files stay
    assert ignored(repo) == ['/data/'] and denied(repo) == ['Read(/data/**)']
    assert 'kept' in said


def test_worktree_is_never_its_main_repos_workspace(tmp_path):
    """Review M2: an ancestor that is a git work tree is no workspace: a worktree under `<repo>/.claude/worktrees`
    never writes into the main tree's settings."""
    main = new_repo(tmp_path / 'proj')
    (main / '.claude').mkdir()
    (main / '.claude' / 'settings.json').write_bytes(b'{}')
    git(main, 'commit', '-q', '--allow-empty', '-m', 'start')
    git(main, 'worktree', 'add', '-q', '-b', 'wt', str(main / '.claude' / 'worktrees' / 'wt'))
    assert (main / '.claude' / 'worktrees' / 'wt' / '.git').is_file()
    assert marks.workspace_of(main / '.claude' / 'worktrees' / 'wt') is None


def test_nested_repo_gets_its_outer_projects_deny(tmp_path, monkeypatch, capsys):
    """final-b I1: an independent repo inside an outer git repo that is the Claude project: the outer settings get the
    deny (D22: a session opened there loads no inner repo settings). Only a linked worktree stops the walk (above)."""
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    outer = new_repo(tmp_path / 'proj')
    (outer / 'CLAUDE.md').write_text('# proj\n', encoding='utf-8')
    docs = new_repo(outer / 'docs')
    (docs / 'private').mkdir()
    monkeypatch.chdir(docs)
    assert marks.workspace_of(docs) == outer
    code, said = privacy(capsys, 'mark', 'private', '--apply')
    assert code == 0, said
    assert denied(outer) == ['Read(/docs/private/**)'] and denied(docs) == ['Read(/private/**)']


def test_block_text_holds_no_trust_value():
    """S5: the block names the rules' source, never a rule value: no trust value (`open`, `org`, `machine`) as a
    value. The two words of D24's verbatim text that are no trust value (the verb, the store's name) are taken out
    first; any other use fails."""
    text = sessions_privacy.private_block_text()
    assert '`privacy-rules.json`' in text
    for phrase in ('Never open,', "the machine store's"):
        assert phrase in text
        text = text.replace(phrase, '')
    assert not re.search(r'\b(open|org|machine)\b', text, re.IGNORECASE)
    assert not re.search(r'\b(own|personal|restricted)\b\W{0,4}(->|=|:)', text)  # no level-to-trust table
