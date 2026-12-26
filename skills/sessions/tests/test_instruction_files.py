"""A project's sections live in AGENTS.md or CLAUDE.md: in the one holding it, a new one in the file Claude Code
loads. Both holding it: writers refuse naming both and write neither, readers count it present (privacy stays on).
Past five tests: a privacy block in the wrong file binds nobody, and nothing says so."""
import os
import subprocess
from pathlib import Path

import pytest

import privacy_scan
import sessions
import sessions_claude_md as section
import sessions_privacy
import sessions_store as store
from instruction_files import instruction_files, LINK, only_links, section_file
from outside_hook_privacy import read_config
from sessions_base import Refusal
from sessions_files import _writing
from sessions_merge_files import _in_scope
from sessions_privacy_paths import workspace_of
from sessions_push_main import guide_at

pytestmark = pytest.mark.usefixtures('privacy_git')

HEADING = '## Decisions: autonomous project'
PRIVACY = sessions_privacy.PRIVACY_HEADING
PRIVATE = sessions_privacy.PRIVATE_HEADING
BOTH = 'AGENTS.md and CLAUDE.md both hold {heading}: keep one'


def put(folder, name, text):
    path = folder / name
    path.write_bytes(text.encode('utf-8'))
    return path


def git(cwd, *args):
    done = subprocess.run(['git', *args], cwd=cwd, capture_output=True)
    assert done.returncode == 0, done.stderr.decode(errors='replace')


# -- the resolver: four layouts --------------------------------------------------------------------------------------

@pytest.mark.parametrize('files, holder, expected', [
    ((), None, 'CLAUDE.md'),
    (('AGENTS.md',), None, 'AGENTS.md'),
    (('CLAUDE.md',), None, 'CLAUDE.md'),
    (('AGENTS.md', 'CLAUDE.md'), None, 'CLAUDE.md'),  # Claude Code skips AGENTS.md beside it
    (('AGENTS.md',), 'AGENTS.md', 'AGENTS.md'),
    (('CLAUDE.md',), 'CLAUDE.md', 'CLAUDE.md'),
    (('AGENTS.md', 'CLAUDE.md'), 'CLAUDE.md', 'CLAUDE.md'),  # the section stays where it is
    (('AGENTS.md', 'CLAUDE.md'), 'AGENTS.md', 'AGENTS.md'),
])
def test_section_file_in_each_layout(tmp_path, files, holder, expected):
    # fault: a second copy of a section, or one in a file nobody reads
    for name in files:
        put(tmp_path, name, '# Rules\n\n' + (f'{HEADING}\n\n- A rule.\n' if name == holder else ''))
    assert section_file(tmp_path, HEADING) == tmp_path / expected
    assert instruction_files(tmp_path) == [tmp_path / name for name in files]


@pytest.mark.parametrize('shadow', ['p/CLAUDE.local.md', 'p/.claude/CLAUDE.md', 'CLAUDE.md'])
def test_a_new_section_never_goes_into_an_agents_md_claude_code_skips(tmp_path, shadow):
    # fault: privacy mode on, its block unread
    (tmp_path / 'p' / '.claude').mkdir(parents=True)
    put(tmp_path / 'p', 'AGENTS.md', '# Rules\n')
    assert section_file(tmp_path / 'p', PRIVACY).name == 'AGENTS.md'
    put(tmp_path, shadow, '# Rules\n')
    assert section_file(tmp_path / 'p', PRIVACY).name == 'CLAUDE.md'


@pytest.mark.parametrize('files, expected', [
    (('AGENTS.md',), 'AGENTS.md'),  # new here: a CLAUDE.md would silence the one above
    (('CLAUDE.md', 'AGENTS.md'), 'CLAUDE.md'),
    (('.claude/CLAUDE.md', 'p/AGENTS.md'), 'AGENTS.md'),  # tmp_path is home: the user's own file silences no project
    (('main/CLAUDE.md', 'main/.claude/worktrees/w/AGENTS.md'), 'AGENTS.md'),  # not loaded from a worktree inside it
])
def test_a_new_section_goes_where_the_loaded_files_above_leave_it_read(tmp_path, files, expected):
    # fault: a new file that silences the rules above, or a block nobody reads
    root = tmp_path / ('main/.claude/worktrees/w' if 'main' in files[0] else 'p')
    for folder in (root, tmp_path / '.claude', tmp_path / 'main' / '.git' / 'worktrees' / 'w'):
        folder.mkdir(parents=True)
    put(root, '.git', f'gitdir: {(tmp_path / "main" / ".git" / "worktrees" / "w").as_posix()}\n')
    for name in files:
        put(tmp_path, name, '# Rules\n')
    assert section_file(root, PRIVACY) == root / expected


@pytest.mark.parametrize('above', [False, True], ids=['alone', 'under a CLAUDE.md'])
@pytest.mark.parametrize('link', [LINK, '\r\n@AGENTS.md \r\n'])
def test_every_section_goes_past_the_one_line_claude_md(tmp_path, above, link):
    # fault: the first section makes the one line a guide of its own, and AGENTS.md is no longer the owner's
    root = tmp_path / 'p'
    root.mkdir()
    if above:
        put(tmp_path, 'CLAUDE.md', '# Rules\n')
    agents, claude = put(root, 'AGENTS.md', '# Rules\n'), put(root, 'CLAUDE.md', link)
    for heading in (HEADING, PRIVACY, PRIVATE):
        path = section.project_file(root, heading)
        assert path == agents
        assert section.write_section(path, f'{heading}\n\n- A rule.\n', heading=heading) == 'written'
        assert section.project_file(root, heading) == agents
        assert section.skipped_text(root, heading, 'the block') is None
        with pytest.raises(Refusal, match='both hold'):
            section.write_section(claude, f'{heading}\n\n- A rule.\n', heading=heading)
    assert claude.read_bytes() == link.encode()
    git(root, 'init', '-q')
    git(root, 'add', '--', 'AGENTS.md', 'CLAUDE.md')
    git(root, '-c', 'user.name=T', '-c', 'user.email=t@example.invalid', 'commit', '-q', '-m', 'start')
    assert guide_at(root, 'HEAD')[:3] == ('AGENTS.md', True, False)


def test_a_claude_md_with_more_than_the_line_keeps_its_sections(tmp_path):
    assert not any(only_links(text) for text in ('', '# Rules\n', LINK + 'More.\n', '@docs/AGENTS.md\n'))
    put(tmp_path, 'CLAUDE.md', LINK)
    assert section_file(tmp_path, HEADING).name == 'CLAUDE.md'  # the line leads nowhere: no AGENTS.md
    put(tmp_path, 'AGENTS.md', '# Rules\n')
    put(tmp_path, 'CLAUDE.md', LINK + 'More.\n')
    assert section_file(tmp_path, HEADING).name == 'CLAUDE.md'


def test_a_hard_linked_pair_stays_one_file_claude_code_reads(tmp_path):
    # fault: the first write splits the pair, the block left in the name Claude Code skips
    agents = put(tmp_path, 'AGENTS.md', '# Rules\n')
    os.link(agents, tmp_path / 'CLAUDE.md')
    path = section_file(tmp_path, HEADING)
    assert path.name == 'CLAUDE.md'
    section.write_section(path, section.template_text())
    assert os.path.samefile(agents, path) and HEADING in agents.read_text(encoding='utf-8')
    assert section.remove_section(section_file(tmp_path, HEADING), section.template_text()) == 'removed'
    assert agents.read_bytes() == b'# Rules\n' == path.read_bytes()


def test_a_linked_pair_is_one_file(tmp_path):
    # fault: every write refused, the section seen twice
    agents = put(tmp_path, 'AGENTS.md', f'{HEADING}\n- One.\n')
    try:
        os.symlink(agents, tmp_path / 'CLAUDE.md')
    except OSError:
        pytest.skip('this machine makes no file links')
    assert instruction_files(tmp_path) == [agents]
    assert section_file(tmp_path, HEADING) == agents
    section.remove_section(agents, f'{HEADING}\n- One.\n')
    assert agents.read_bytes() == b'' == (tmp_path / 'CLAUDE.md').read_bytes()  # emptied: no link left dangling


# -- writers refuse, readers keep it present -------------------------------------------------------------------------

def test_the_writer_refuses_under_its_lock_when_the_other_file_holds_the_section(tmp_path):
    """Two writers never leave a section in both files: a write into CLAUDE.md while AGENTS.md holds it is refused."""
    agents = put(tmp_path, 'AGENTS.md', f'{HEADING}\n- One.\n')
    with pytest.raises(Refusal, match=BOTH.format(heading=HEADING)):
        section.write_section(tmp_path / 'CLAUDE.md', section.template_text())
    assert not (tmp_path / 'CLAUDE.md').exists() and agents.read_text(encoding='utf-8') == f'{HEADING}\n- One.\n'


def test_a_new_section_for_the_file_no_longer_chosen_is_refused_under_the_lock(tmp_path):
    # the file is chosen outside the lock; the other file appearing since refuses, nothing written
    agents, claude = put(tmp_path, 'AGENTS.md', '# Rules\n'), tmp_path / 'CLAUDE.md'
    with pytest.raises(Refusal, match='changed under me'):  # CLAUDE.md chosen, AGENTS.md appeared since
        section.write_section(claude, section.template_text())
    assert not claude.exists()
    put(tmp_path, 'CLAUDE.md', '# Rules\n')
    with pytest.raises(Refusal, match='changed under me'):  # the other way round
        section.write_section(agents, section.template_text())
    assert claude.read_bytes() == b'# Rules\n' == agents.read_bytes()
    empty = tmp_path / 'empty'
    empty.mkdir()
    assert section.write_section(empty / 'CLAUDE.md', section.template_text()) == 'written'  # a path-level write


def test_an_unreadable_instruction_file_reads_present(tmp_path, monkeypatch):
    # a reader never crashes on it; the section counts as present (privacy stays on)
    put(tmp_path, 'CLAUDE.md', sessions_privacy.privacy_block_text())
    put(tmp_path, 'AGENTS.md', '# Rules\n')
    read_bytes = Path.read_bytes

    def refuse_agents(path):
        if path.name == 'AGENTS.md':
            raise PermissionError(13, 'denied', str(path))
        return read_bytes(path)

    monkeypatch.setattr(Path, 'read_bytes', refuse_agents)
    assert section.project_state(tmp_path, sessions_privacy.privacy_block_text(), heading=PRIVACY) == 'edited'
    assert section.file_label(tmp_path, PRIVACY) == 'AGENTS.md or CLAUDE.md'


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """The set-up project folder as a git repo with one commit, the user's terminal; the user list holds one name."""
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    folder = Path.cwd()
    git(folder, 'init', '-q', '-b', 'main')
    git(folder, 'config', 'user.name', 'Test Writer')
    git(folder, 'config', 'user.email', 'writer@example.invalid')
    lists = tmp_path / '.claude' / 'sinter' / privacy_scan.USER_LIST
    lists.parent.mkdir(parents=True, exist_ok=True)
    lists.write_bytes(b'Quillon\n')
    put(folder, 'README.md', '# Project\n')
    git(folder, 'add', '--', 'README.md')
    git(folder, 'commit', '-q', '-m', 'start')
    return folder


def sessions_store_mode(root, value):
    with _writing(root) as conn:
        store.set_setting(conn, 'mode', value)


def privacy(capsys, *words):
    code = sessions.main(['privacy', *words])
    out, err = capsys.readouterr()
    return code, out + err


def test_privacy_on_and_off_in_an_agents_md_project(repo, capsys):
    # fault: a new CLAUDE.md, which would make Claude Code skip the project's AGENTS.md
    agents = put(repo, 'AGENTS.md', '# Rules\n')
    code, said = privacy(capsys, 'on', '--apply', '--name', 'Lantern Works')
    assert code == 0, said
    assert section_file(repo, PRIVACY) == agents and section_file(repo, PRIVATE) == agents
    assert not (repo / 'CLAUDE.md').exists()
    code, said = privacy(capsys, 'off', '--apply')
    assert code == 0, said
    assert agents.read_bytes() == b'# Rules\n' and not (repo / 'CLAUDE.md').exists()


def test_a_privacy_block_in_both_files_refuses_writers_and_the_check_still_reads_it(repo, capsys):
    # fault: privacy off while a block of it still stands
    claude = put(repo, 'CLAUDE.md', '# Rules\n')
    code, said = privacy(capsys, 'on', '--apply', '--name', 'Lantern Works')
    assert code == 0, said
    block = sessions_privacy.privacy_block_text()
    agents = put(repo, 'AGENTS.md', block)
    claude_before, agents_before = claude.read_bytes(), agents.read_bytes()
    assert sessions_privacy.check_lines(repo)[0][0] is True  # present: no "block is gone"
    code, said = privacy(capsys, 'off')  # a plan listing a refusal exits 1
    assert code == 1 and 'refused: ' in said
    code, said = privacy(capsys, 'off', '--apply')
    assert code != 0 and BOTH.format(heading=PRIVACY) in said
    assert read_config(repo)['mode'] is True  # privacy stays on
    code, said = privacy(capsys, 'on', '--apply')
    assert code != 0 and BOTH.format(heading=PRIVACY) in said
    assert claude.read_bytes() == claude_before and agents.read_bytes() == agents_before


def test_a_block_claude_code_came_to_skip_fails_the_check_until_it_moves(repo, capsys):
    # fault: privacy reads healthy while its block binds nobody
    agents = put(repo, 'AGENTS.md', '# Rules\n')
    assert privacy(capsys, 'on', '--apply', '--name', 'Lantern Works')[0] == 0
    (repo / 'private').mkdir()
    assert privacy(capsys, 'mark', '--apply')[0] == 0
    assert all(ok for ok, _ in sessions_privacy.check_lines(repo))
    put(repo, 'CLAUDE.md', '# Rules\n')
    lines = sessions_privacy.check_lines(repo)
    assert [ok for ok, _ in lines] == [False, False]
    put(repo, 'CLAUDE.md', '@AGENTS.md\n')  # imported: loaded after all
    assert all(ok for ok, _ in sessions_privacy.check_lines(repo))
    put(repo, 'CLAUDE.md', '# Rules\n')
    assert all('is in AGENTS.md, which Claude Code skips because of CLAUDE.md' in line for _, line in lines)
    code, said = privacy(capsys, 'on', '--apply')
    assert code == 1 and 'which Claude Code skips' in said
    agents.write_bytes(b'# Rules\n')  # the fix it names
    assert privacy(capsys, 'on', '--apply')[0] == 0
    assert all(ok for ok, _ in sessions_privacy.check_lines(repo)) and section_file(repo, PRIVACY).name == 'CLAUDE.md'


def test_a_file_that_cannot_be_read_fails_the_check_and_stops_writers_before_they_write(repo, capsys, monkeypatch):
    # fault: a green check over a block nobody could read; hooks and mode written, then a crash
    claude = put(repo, 'CLAUDE.md', '# Rules\n')
    read_bytes = Path.read_bytes

    def refuse_claude(path):
        if path.name == 'CLAUDE.md':
            raise PermissionError(13, 'denied', str(path))
        return read_bytes(path)

    with monkeypatch.context() as broken:
        broken.setattr(Path, 'read_bytes', refuse_claude)
        assert sessions_privacy.check_lines(repo) == []  # never had privacy: no false alarm
        code, said = privacy(capsys, 'on', '--apply', '--name', 'Lantern Works')
        assert code != 0 and 'CLAUDE.md cannot be read' in said
    assert read_config(repo) is None and not (repo / '.git' / 'hooks' / 'pre-commit').exists()
    assert claude.read_bytes() == b'# Rules\n'
    assert privacy(capsys, 'on', '--apply', '--name', 'Lantern Works')[0] == 0
    monkeypatch.setattr(Path, 'read_bytes', refuse_claude)
    (ok, line), = sessions_privacy.check_lines(repo)
    assert not ok and 'CLAUDE.md cannot be read' in line


def test_every_writer_keeps_to_agents_md_where_it_is_the_only_one(repo, capsys):
    # fault: one writer makes a CLAUDE.md, and Claude Code skips the project's AGENTS.md from then on
    agents = put(repo, 'AGENTS.md', '# Rules\n')
    assert sessions.main(['mode', 'autonomous']) == 0
    assert section_file(repo, HEADING) == agents and section.mode_label(repo) == 'autonomous'
    (repo / 'private').mkdir()
    assert privacy(capsys, 'mark', '--apply')[0] == 0
    assert section_file(repo, PRIVATE) == agents
    sessions_store_mode(repo, 'attended')
    code, said = privacy(capsys, 'off')  # the section left alone keeps the pre-push scan
    assert code == 0 and 'the pre-push scan (this autonomous project relies on it)' in said
    sessions_store_mode(repo, 'autonomous')
    assert sessions.main(['mode', 'attended']) == 0
    assert HEADING not in agents.read_text(encoding='utf-8') and not (repo / 'CLAUDE.md').exists()


def test_who_reads_an_agents_md_for_what(tmp_path):
    repo = tmp_path / 'work' / 'group' / 'repo'
    repo.mkdir(parents=True)
    put(repo.parent, 'AGENTS.md', '# Rules\n')
    assert workspace_of(repo) == repo.parent
    put(tmp_path / 'work', 'CLAUDE.md', '# Rules\n')
    assert workspace_of(repo) == tmp_path / 'work'  # fault: its sessions lose the Read denies to the folder between
    put(repo, 'AGENTS.md', '# Rules\n')
    assert [(path.name, may) for _, path, may in _in_scope(repo)] == [('AGENTS.md', True)]
    put(repo, 'CLAUDE.md', '@AGENTS.md\n')  # fault: merge rewrites the guide other tools share
    assert [(path.name, may) for _, path, may in _in_scope(repo)] == [('AGENTS.md', False), ('CLAUDE.md', True)]
