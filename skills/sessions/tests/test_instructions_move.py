"""`sessions.py instructions`: which file is the project's guide, the one-line CLAUDE.md, the move to AGENTS.md. The file
moved holds a project's rules, often with uncommitted lines: after a refusal, a failed commit or a kill they are on the
disk. Every run in a temp git repository; conftest makes the temp folder the home folder."""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import sessions_bridge
import sessions_instructions as instructions
import sessions_privacy
from helpers import NOW, SYMLINKS, sessions
from sessions_claude_md import HEADING, project_state, template_text, write_section
from sessions_push_main import AREA_LINE, guide_at

pytestmark = pytest.mark.usefixtures('privacy_git')

SKILL = Path(instructions.__file__).parent
ALWAYS = '.agents/rules/' + sessions_bridge.ALWAYS_ON_NAME
G = '# Guide\n'
LINK = '@AGENTS.md\n'
COMMITTED = '# Acme\n\nOne.\nTwo.\n'
EDITED = '# Acme\n\nOne.\nMine, not committed.\nTwo.\n'


@pytest.fixture(autouse=True)
def who_commits(monkeypatch):
    for role in ('AUTHOR', 'COMMITTER'):
        monkeypatch.setenv(f'GIT_{role}_NAME', 't')
        monkeypatch.setenv(f'GIT_{role}_EMAIL', 't@example.invalid')


def git(folder, *args):
    done = subprocess.run(['git', *args], cwd=folder, capture_output=True, stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stderr.decode('utf-8', 'replace')
    return done.stdout.decode('utf-8', 'replace')


def put(folder, relative, text):
    path = folder / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    return path


def repo(files, edited=None):
    """The test's project (the cwd conftest sets), `files` committed; `edited`: CLAUDE.md on the disk after that."""
    folder = Path.cwd()
    git(folder, 'init', '-q', '-b', 'main')
    git(folder, 'config', 'core.autocrlf', 'false')
    put(folder, '.gitignore', '.claude/session-roles/\n')
    for relative, text in files.items():
        put(folder, relative, text)
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'init')
    if edited is not None:
        put(folder, 'CLAUDE.md', edited)
    return folder


def hook(folder, text, name='pre-commit'):
    path = folder / '.git' / 'hooks' / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b'#!/bin/sh\n' + text.encode('utf-8'))
    path.chmod(0o755)


def run(capsys, *argv):
    """(exit code, what it printed); the environment given names no PATH, so no `claude` is found."""
    capsys.readouterr()
    code = sessions.main(['instructions', *argv], {'CLAUDE_CONFIG_DIR': os.environ['CLAUDE_CONFIG_DIR']}, NOW)
    return code, capsys.readouterr().out


def state(folder):
    """Status, both diffs, HEAD, and every file's bytes but Sinter's own records."""
    return (git(folder, 'status', '--porcelain', '--untracked-files=all'), git(folder, 'diff', 'HEAD'),
            git(folder, 'diff', '--cached'), git(folder, 'rev-parse', 'HEAD'),
            {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob('*'))
             if path.is_file() and not {'.git', 'session-roles'} & {*path.relative_to(folder).parts}})


def copies(folder):
    return list((folder / '.git').glob(instructions.COPY_PREFIX + '*'))


# -- which file is the guide ------------------------------------------------------------------------------------------

@pytest.mark.parametrize('files, above, guide, linked, words', [
    ({'AGENTS.md': G}, False, 'AGENTS.md', False, 'every tool reads it'),
    ({'AGENTS.md': G}, True, 'AGENTS.md', False, 'because of ../CLAUDE.md: sessions.py instructions --link'),
    ({'AGENTS.md': G, 'CLAUDE.local.md': 'x\n'}, False, 'AGENTS.md', False, 'because of CLAUDE.local.md'),
    ({'AGENTS.md': G, 'CLAUDE.md': LINK}, True, 'AGENTS.md', True, 'the one line that loads it'),
    ({'AGENTS.md': G, 'CLAUDE.md': LINK + '## Mine\n'}, False, 'CLAUDE.md', False, 'permissions count in CLAUDE.md only'),
    ({'AGENTS.md': G, 'CLAUDE.md': G}, False, 'CLAUDE.md', False, 'AGENTS.md is what other tools read'),
    ({'CLAUDE.md': G}, False, 'CLAUDE.md', False, 'there is no AGENTS.md'),
    ({'.claude/CLAUDE.md': G}, False, '.claude/CLAUDE.md', False, 'there is no AGENTS.md'),
    ({'.claude/CLAUDE.md': G, 'AGENTS.md': G}, False, '.claude/CLAUDE.md', False, 'what other tools read'),
    ({}, False, 'AGENTS.md', False, 'to be made'),
    ({}, True, 'AGENTS.md', False, 'to be made. Claude Code skips it because of ../CLAUDE.md')])
def test_the_guide_of_each_layout_is_the_one_a_push_judges_by(files, above, guide, linked, words, capsys):
    folder = repo(files)
    if above:
        put(folder.parent, 'CLAUDE.md', '# Workspace\n')
    found = instructions.guide_file(folder)
    assert (found.path, found.linked) == (folder / guide, linked) and words in found.why
    assert guide_at(folder, 'HEAD').path == guide
    before = state(folder)
    code, out = run(capsys)
    assert code == 0 and out.startswith(f'Guide: {guide} ({found.why})\n') and state(folder) == before


def test_a_byte_order_mark_does_not_hide_the_link_line():
    folder = repo({'AGENTS.md': G, 'CLAUDE.md': '\ufeff' + LINK})
    found = instructions.guide_file(folder)
    assert (found.path, found.linked) == (folder / 'AGENTS.md', True)


# -- the one-line CLAUDE.md -------------------------------------------------------------------------------------------

def test_link_writes_the_line_beside_a_hidden_agents_md_only(capsys):
    folder = repo({'AGENTS.md': G})
    code, out = run(capsys, '--link')
    assert code == 0 and 'Nothing written' in out and not (folder / 'CLAUDE.md').exists()
    put(folder.parent, 'CLAUDE.md', '# Workspace\n')
    assert run(capsys, '--link')[0] == 0
    assert (folder / 'CLAUDE.md').read_bytes() == LINK.encode('utf-8')
    assert git(folder, 'status', '--porcelain') == '?? CLAUDE.md\n'


@pytest.mark.parametrize('there', ['CLAUDE.md', '.claude/CLAUDE.md'])
def test_link_writes_nothing_beside_another_guide(there, capsys):
    folder = repo({'AGENTS.md': G, there: G})
    put(folder.parent, 'CLAUDE.md', '# Workspace\n')
    before = state(folder)
    code, out = run(capsys, '--link')
    assert code == 2 and f'{there} is there already' in out and state(folder) == before


# -- the move ---------------------------------------------------------------------------------------------------------

def test_a_clean_move_keeps_the_text_and_its_sections(capsys):
    folder = repo({'CLAUDE.md': COMMITTED})
    write_section(folder / 'CLAUDE.md', template_text())
    write_section(folder / 'CLAUDE.md', sessions_privacy.private_block_text(), heading=sessions_privacy.PRIVATE_HEADING)
    git(folder, 'commit', '-q', '-am', 'sections')
    code, out = run(capsys, '--to-agents')
    assert code == 0 and 'Undo: git revert ' + git(folder, 'rev-parse', 'HEAD').strip() in out
    assert git(folder, 'rev-parse', 'HEAD:AGENTS.md') == git(folder, 'rev-parse', 'HEAD^:CLAUDE.md')
    assert git(folder, 'status', '--porcelain') == '' and not (folder / 'CLAUDE.md').exists() and not copies(folder)
    assert project_state(folder, template_text(), heading=HEADING) == 'same'
    assert project_state(folder, sessions_privacy.private_block_text(), heading=sessions_privacy.PRIVATE_HEADING) == 'same'


def test_uncommitted_lines_stay_and_stay_uncommitted(capsys):
    folder = repo({'CLAUDE.md': COMMITTED}, EDITED)

    def lines(name):
        return git(folder, 'diff', 'HEAD', '--', name).partition('@@')[2]
    before = lines('CLAUDE.md')
    code, out = run(capsys, '--to-agents')
    assert code == 0 and 'still uncommitted' in out
    assert lines('AGENTS.md') == before != ''
    assert (folder / 'AGENTS.md').read_bytes() == EDITED.encode('utf-8')
    assert git(folder, 'show', 'HEAD:AGENTS.md') == COMMITTED


def test_under_a_file_that_hides_it_the_link_line_is_committed_too(capsys):
    folder = repo({'CLAUDE.md': COMMITTED}, EDITED)
    put(folder.parent, 'CLAUDE.md', '# Workspace\n')
    assert run(capsys, '--to-agents')[0] == 0
    assert git(folder, 'show', 'HEAD:CLAUDE.md') == LINK and git(folder, 'show', 'HEAD:AGENTS.md') == COMMITTED
    assert git(folder, 'status', '--porcelain') == ' M AGENTS.md\n'
    assert run(capsys)[1].startswith('Guide: AGENTS.md (CLAUDE.md is the one line that loads it)')


@pytest.mark.parametrize('above', [False, True])
@pytest.mark.parametrize('name, text', [('pre-commit', 'exit 1\n'), ('pre-commit', 'git add -u\nexit 1\n'),
                                        ('commit-msg', 'exit 1\n'),
                                        ('pre-commit', "printf '@AGENTS.md\\r\\n' > CLAUDE.md\nexit 1\n")])
def test_a_refusing_hook_leaves_everything_as_it_was(name, text, above, capsys):
    folder = repo({'CLAUDE.md': COMMITTED}, EDITED)
    if above:
        put(folder.parent, 'CLAUDE.md', '# Workspace\n')
    hook(folder, 'echo not today >&2\n' + text, name)
    before = state(folder)
    code, out = run(capsys, '--to-agents')
    assert code == 1 and 'not today' in out and state(folder) == before and not copies(folder)


def test_a_line_another_writer_adds_during_the_commit_is_never_written_over(capsys):
    folder = repo({'CLAUDE.md': COMMITTED}, EDITED)
    hook(folder, 'echo later >> AGENTS.md\nexit 1\n')
    code, out = run(capsys, '--to-agents')
    assert code == 1 and (folder / 'CLAUDE.md').read_bytes() == (EDITED + 'later\n').encode('utf-8')
    assert [copy.read_bytes() for copy in copies(folder)] == [EDITED.encode('utf-8')] and copies(folder)[0].name in out


def test_a_hook_that_commits_the_uncommitted_lines_is_named(capsys):
    folder = repo({'CLAUDE.md': COMMITTED}, EDITED)
    hook(folder, 'git add -u\n')
    code, out = run(capsys, '--to-agents')
    assert code == 0 and 'A commit hook changed the text it committed' in out
    assert 'Undo: first copy AGENTS.md outside the project' in out and git(folder, 'status', '--porcelain') == ''


def test_what_a_hook_stages_beside_the_guide_is_not_taken_back_by_the_next_commit(capsys):
    """Fault: the hook's `git add` reaches the commit's own index alone, and the shared one holds the old text."""
    folder = repo({'CLAUDE.md': COMMITTED, 'docs/index.md': 'old\n'})
    hook(folder, 'echo new > docs/index.md\necho x > made.txt\ngit add docs/index.md made.txt\n')
    code, out = run(capsys, '--to-agents')
    assert code == 0 and 'The commit took more along, staged by a hook: docs/index.md, made.txt' in out
    assert git(folder, 'status', '--porcelain') == ''


def test_what_another_session_stages_while_the_hook_runs_stays_out_of_the_commit(capsys):
    folder = repo({'CLAUDE.md': COMMITTED}, EDITED)
    # the unset: another session's git goes by the shared index, not by the one of this commit
    hook(folder, 'unset $(git rev-parse --local-env-vars)\necho theirs > new.txt\ngit add new.txt\n')
    code, out = run(capsys, '--to-agents')
    assert code == 0 and 'Undo: git revert ' in out
    assert 'new.txt' not in git(folder, 'show', '--format=', '--name-only', 'HEAD')
    assert git(folder, 'status', '--porcelain') == ' M AGENTS.md\nA  new.txt\n'


@pytest.mark.parametrize('puts_away', [False, True])
def test_killed_inside_the_hook_the_lines_are_on_the_disk(puts_away, capsys):
    """`puts_away`: a hook that takes uncommitted lines off the file while it runs, as the pre-commit program does."""
    folder = repo({'CLAUDE.md': COMMITTED}, EDITED)
    flag = folder / '.git' / 'in-hook'
    hook(folder, ('git checkout -q -- .\n' if puts_away else '') + 'touch .git/in-hook\nsleep 60\n')
    code = (f'import os, sys; sys.path.insert(0, {str(SKILL)!r}); from pathlib import Path; import sessions_instructions; '
            'sessions_instructions.run_instructions(Path.cwd(), {}, "move")')
    started = subprocess.Popen([sys.executable, '-c', code], cwd=folder, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        deadline = time.monotonic() + 60
        while not flag.exists() and started.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert flag.exists()
    finally:
        if sys.platform == 'win32':
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(started.pid)], capture_output=True)
        else:
            os.killpg(started.pid, signal.SIGKILL)
        started.wait(30)
    kept = [copy.read_bytes() for copy in copies(folder)]
    assert kept == [EDITED.encode('utf-8')]
    assert puts_away or (folder / 'AGENTS.md').read_bytes() == EDITED.encode('utf-8')
    out = run(capsys)[1]
    assert 'a move stopped half way' in out and copies(folder)[0].as_posix() in out


# -- refusals ---------------------------------------------------------------------------------------------------------

def staged(folder):
    put(folder, 'other.txt', 'y\n')
    git(folder, 'add', 'other.txt')


def merging(folder):
    git(folder, 'stash', '-q')
    git(folder, 'switch', '-q', '-c', 'side')
    put(folder, 'side.txt', 'x\n')
    git(folder, 'add', 'side.txt')
    git(folder, 'commit', '-q', '-m', 'side')
    git(folder, 'switch', '-q', 'main')
    git(folder, 'merge', '-q', '--no-ff', '--no-commit', 'side')


def untracked(folder):
    git(folder, 'rm', '-q', '--cached', 'CLAUDE.md')
    git(folder, 'commit', '-q', '-m', 'gone')


def variant(folder):
    (folder / 'CLAUDE.md').rename(folder / 'aside')
    (folder / 'aside').rename(folder / 'claude.md')


def staged_agents(folder):
    put(folder, 'AGENTS.md', G)
    git(folder, 'add', 'AGENTS.md')


def killed_in_git_mv(folder):
    (folder / 'CLAUDE.md').rename(folder / 'AGENTS.md')
    put(folder, '.git/index.lock', '')  # git mv holds it while it renames


def killed_taking_it_back(folder):
    git(folder, 'mv', 'CLAUDE.md', 'AGENTS.md')
    (folder / 'AGENTS.md').rename(folder / 'CLAUDE.md')


@pytest.mark.parametrize('change, words', [
    (lambda folder: put(folder, 'AGENTS.md', G), 'two guides: CLAUDE.md and AGENTS.md'),
    (staged_agents, 'two guides: CLAUDE.md and AGENTS.md'), (killed_in_git_mv, 'a move stopped half way'),
    (killed_taking_it_back, 'a move was taken back half way'),
    (lambda folder: put(folder, '.gitattributes', 'CLAUDE.md export-ignore filter=x\n'), '/AGENTS.md export-ignore filter=x'),
    (lambda folder: put(folder, '.claude/CLAUDE.md', G), 'two guides: CLAUDE.md and .claude/CLAUDE.md'),
    (lambda folder: put(folder, 'AGENTS.override.md', G), 'AGENTS.override.md is there'),
    (lambda folder: (folder / 'CLAUDE.md').unlink(), 'there is no CLAUDE.md here'),
    (lambda folder: git(folder, 'update-index', '--assume-unchanged', 'CLAUDE.md'), 'overlook changes'),
    (staged, 'staged already (other.txt)'), (merging, 'MERGE_HEAD'), (untracked, 'does not track CLAUDE.md'),
    (variant, 'the file is named claude.md')])
def test_a_refused_move_changes_nothing(change, words, capsys):
    folder = repo({'CLAUDE.md': COMMITTED, 'other.txt': 'x\n'}, EDITED)
    change(folder)
    before = state(folder)
    code, out = run(capsys, '--to-agents')
    assert code == 2 and words in out and state(folder) == before and not copies(folder)
    code, out = run(capsys)
    assert code == 0 and words in out and state(folder) == before


@SYMLINKS
def test_a_linked_claude_md_is_not_moved(capsys):
    folder = repo({'guide/text.md': COMMITTED})
    (folder / 'CLAUDE.md').symlink_to(Path('guide') / 'text.md')
    git(folder, 'add', 'CLAUDE.md')
    git(folder, 'commit', '-q', '-m', 'link')
    code, out = run(capsys, '--to-agents')
    assert code == 2 and 'CLAUDE.md is a link' in out and (folder / 'CLAUDE.md').is_symlink()


def test_a_worktree_waits_for_the_main_trees_uncommitted_lines(tmp_path, monkeypatch, capsys):
    main = repo({'CLAUDE.md': COMMITTED}, EDITED)
    tree = tmp_path / 'trees' / 'job'
    git(main, 'worktree', 'add', '-q', '-b', 'job', str(tree))
    monkeypatch.chdir(tree)
    before = state(main), state(tree)
    code, out = run(capsys, '--to-agents')
    assert code == 2 and 'uncommitted lines in CLAUDE.md' in out and (state(main), state(tree)) == before
    git(main, 'checkout', '-q', '--', 'CLAUDE.md')
    assert run(capsys, '--to-agents')[0] == 0
    assert (tree / 'AGENTS.md').is_file() and (main / 'CLAUDE.md').is_file()


@pytest.mark.parametrize('version, code', [('2.1.276', 2), ('2.1.277', 0), ('unreadable', 0)])
def test_only_a_claude_known_to_be_too_old_stops_the_move(version, code, tmp_path, capsys):
    folder = repo({'CLAUDE.md': COMMITTED})
    name, text = ('claude.cmd', f'@echo {version}\r\n') if sys.platform == 'win32' else \
        ('claude', f'#!/bin/sh\necho {version}\n')
    put(tmp_path, f'bin/{name}', text).chmod(0o755)
    env = {**os.environ, 'PATH': str(tmp_path / 'bin')}
    if code == 2:
        with pytest.raises(sessions.Refusal, match='2.1.276'):
            instructions.run_instructions(folder, env, 'move')
        assert (folder / 'CLAUDE.md').is_file()
    else:
        assert instructions.run_instructions(folder, env, 'move') == 0
        assert '2.1.277 or later' in capsys.readouterr().out


# -- the bridge, and what is left to do -------------------------------------------------------------------------------

def test_the_bridge_file_keeps_the_other_rules(capsys):
    folder = repo({'CLAUDE.md': '# Acme\nOld line.\n', '.claude/rules/knowledge.md': 'Know this.\n'})
    assert sessions_bridge.run_bridge(folder, True) == 0
    assert run(capsys, '--to-agents')[0] == 0
    text = (folder / ALWAYS).read_text(encoding='utf-8')
    assert 'Know this.' in text and 'Old line.' not in text


@pytest.mark.parametrize('above', [False, True])
def test_a_bridge_file_with_no_source_left_goes(above, capsys):
    folder = repo({'CLAUDE.md': '# Acme\nOld line.\n'})
    if above:
        put(folder.parent, 'CLAUDE.md', '# Workspace\n')
    assert sessions_bridge.run_bridge(folder, True) == 0 and (folder / ALWAYS).is_file()
    assert run(capsys, '--to-agents')[0] == 0
    assert not (folder / ALWAYS).exists()


def test_what_is_left_is_listed_even_when_the_bridge_refuses(capsys):
    folder = repo({'CLAUDE.md': '# Acme\n- `.claude/rules/areas/db.md`: tables\n', 'README.md': 'See CLAUDE.md.\n',
                   '.claude/rules/sessions.md': 'CLAUDE.md\n', '.claude/rules/areas/db.md': 'x\n',
                   '.claude/rules/areas/net.md': 'x\n', '.claude/rules/areas/web/a.md': 'x\n',
                   '.claude/rules/areas/web/b.md': 'x\n'})
    git(folder, 'switch', '-q', '-c', 'edits-it')
    put(folder, 'CLAUDE.md', '# Other\n')
    git(folder, 'commit', '-q', '-am', 'edit')
    git(folder, 'switch', '-q', 'main')
    git(folder, 'branch', 'edits-nothing')
    assert sessions_bridge.run_bridge(folder, True) == 0
    put(folder, '.agents/rules/sinter-mine.md', 'mine\n')
    branches = 'Branches with their own edit of CLAUDE.md: edits-it. '
    assert branches in run(capsys)[1]
    code, out = run(capsys, '--to-agents')
    assert code == 0 and 'did not write' in out and branches in out and 'Undo: git revert ' in out
    assert '\n  README.md\n' in out and '\n  .claude/rules/sessions.md (not by hand: /sessions setup --refresh)\n' in out
    assert AREA_LINE.findall(out) == ['.claude/rules/areas/net.md']
    assert out.count('.claude/rules/areas/web') == 1
