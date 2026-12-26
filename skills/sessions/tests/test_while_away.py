"""`mode --while-away`: the user's permission that the coordinator decides ordinary questions while they are away. Every
state of its two halves but the proven one is a no; only the user's terminal gives it."""
import os

import pytest

import sessions_claude_md as section
import sessions_coordination
import sessions_directory
import sessions_files
import sessions_store as store
import sessions_while_away as away
from helpers import NOW, SID_A, SID_C, START, alive, cli, coordinated, coordinator_file, crew, git, git_project, me
from sessions_base import Refusal
from sessions_strays import Process

YES = {'on': True, 'at': '2026-10-06T19:00:00Z', 'permission': away.PERMISSION}


@pytest.fixture
def here(tmp_path, monkeypatch):
    """A set-up project and git repo as the user's terminal sees it, with an instruction file of its own."""
    folder = git_project(tmp_path, monkeypatch)
    (folder / 'CLAUDE.md').write_bytes(b'# Acme\n')
    return tmp_path, folder


def setting(folder, key=away.SETTING):
    with sessions_files._reading(folder) as conn:
        return store.get_setting(conn, key) if conn is not None else None


def put(folder, key, value):
    with sessions_files._writing(folder) as conn:
        store.set_setting(conn, key, value)


def why_not(folder):
    with sessions_files._reading(folder) as conn:
        return away.why_not(conn, folder)


def section_there(folder):
    return section.project_state(folder, '', heading=away.HEADING) != 'missing'


def change(folder, old, new):
    path = folder / 'CLAUDE.md'
    text = path.read_text(encoding='utf-8')
    assert old in text
    path.write_text(text.replace(old, new), encoding='utf-8')


def to_agents(folder):
    """The section in an AGENTS.md that Claude Code skips because of the CLAUDE.md beside it."""
    (folder / 'AGENTS.md').write_bytes((folder / 'CLAUDE.md').read_bytes())
    (folder / 'CLAUDE.md').write_bytes(b'# Acme\n')


def older_template(folder):
    text = away.TEMPLATE_PATH.read_text(encoding='utf-8') + '- A rule since dropped.\n'
    (folder / 'CLAUDE.md').write_text(text, encoding='utf-8')
    put(folder, away.WRITTEN_KEY, section.section_hash(text))


def unreadable(folder):
    (folder / 'CLAUDE.md').unlink()
    (folder / 'CLAUDE.md').mkdir()


@pytest.mark.parametrize('spoil, reason', [
    (lambda folder: None, None),
    (older_template, None),
    (lambda folder: put(folder, away.SETTING, None), 'has not allowed it'),
    (lambda folder: put(folder, away.SETTING, {**YES, 'on': False}), 'took it back'),
    (lambda folder: put(folder, away.SETTING, {**YES, 'permission': away.PERMISSION - 1}), 'a new yes is needed'),
    (lambda folder: put(folder, away.SETTING, {**YES, 'permission': True}), 'cannot be read'),
    (lambda folder: put(folder, away.SETTING, {**YES, 'at': 7}), 'cannot be read'),
    (lambda folder: put(folder, away.SETTING, {**YES, 'on': 'yes'}), 'cannot be read'),
    (lambda folder: put(folder, away.SETTING, True), 'cannot be read'),
    (lambda folder: (folder / 'CLAUDE.md').write_bytes(b'# Acme\n'), 'is not in CLAUDE.md'),
    (lambda folder: change(folder, 'design, plans, ', 'plans, '), 'is edited by hand'),
    (lambda folder: (folder / 'AGENTS.md').write_bytes((folder / 'CLAUDE.md').read_bytes()), 'both hold'),
    (to_agents, 'which Claude Code skips'),
    (unreadable, 'CLAUDE.md'),
], ids=['as written', 'older template', 'no setting', 'off', 'older permission', 'permission no number', 'no stamp',
        'on no bool', 'setting no record', 'section missing', 'section edited', 'both files', 'skipped file', 'unreadable'])
def test_only_a_standing_yes_and_an_unedited_loaded_section_allow(here, spoil, reason):
    """Fault: a coordinator decides on a permission the user narrowed, took back, or never gave."""
    root, folder = here
    assert cli(root, 'mode', '--while-away', 'yes') == 0
    spoil(folder)
    said = why_not(folder)
    assert said is None if reason is None else said is not None and reason in said


def test_an_error_while_reading_is_a_no(here, monkeypatch):
    """Fault: a crash inside the question is taken for a yes, or ends the caller."""
    root, folder = here
    assert cli(root, 'mode', '--while-away', 'yes') == 0

    def broken(*args):
        raise RuntimeError
    monkeypatch.setattr(away, 'skipped_text', broken)
    assert 'cannot be read' in why_not(folder)


def test_yes_and_no_at_the_terminal_leave_the_file_as_it_was(here, capsys):
    root, folder = here
    assert cli(root, 'mode', '--while-away', 'yes') == 0
    assert 'may decide ordinary questions here (allowed since ' in capsys.readouterr().out
    assert cli(root, 'mode', '--while-away', 'no') == 0
    assert (setting(folder), (folder / 'CLAUDE.md').read_bytes()) == (None, b'# Acme\n')


def test_a_failed_yes_leaves_neither_half(here, monkeypatch):
    """Fault: the chats read a permission nothing backs."""
    root, folder = here
    real = store.set_setting

    def broken(conn, key, value):
        if key == away.SETTING:
            raise OSError('disk full')
        real(conn, key, value)
    monkeypatch.setattr(store, 'set_setting', broken)
    with pytest.raises(OSError):
        away.run_while_away(root, {'CLAUDE_CONFIG_DIR': str(root)}, NOW, 'yes', None)
    assert ((folder / 'CLAUDE.md').read_bytes(), setting(folder)) == (b'# Acme\n', None)


def test_an_edited_section_stays_and_is_named(here, capsys):
    """Fault: a switch overwrites or removes what the user wrote."""
    root, folder = here
    assert cli(root, 'mode', '--while-away', 'yes') == 0
    change(folder, 'design, plans, ', 'plans, ')
    edited = (folder / 'CLAUDE.md').read_bytes()
    capsys.readouterr()
    assert cli(root, 'mode', '--while-away', 'yes') == 2
    assert 'CLAUDE.md is edited by hand, nothing changed' in capsys.readouterr().out
    assert cli(root, 'mode', '--while-away', 'no') == 0
    assert 'CLAUDE.md is edited by hand: it stays' in capsys.readouterr().out
    assert (setting(folder), (folder / 'CLAUDE.md').read_bytes()) == (None, edited)


def test_autonomous_and_back_keeps_the_permission(here, capsys):
    """Fault: the round trip drops the user's yes, or both sections stand at once."""
    root, folder = here
    assert cli(root, 'mode', '--while-away', 'yes') == 0
    given, text = setting(folder), (folder / 'CLAUDE.md').read_bytes()
    capsys.readouterr()
    assert cli(root, 'mode', 'autonomous') == 0
    assert "the user's yes still stands" in capsys.readouterr().out
    assert (setting(folder), section_there(folder)) == (given, False)
    assert cli(root, 'mode', 'attended') == 0
    assert 'allowed since' in capsys.readouterr().out
    assert (setting(folder), (folder / 'CLAUDE.md').read_bytes(), why_not(folder)) == (given, text, None)


def test_a_failed_switch_to_autonomous_puts_the_section_back(here, monkeypatch):
    """Fault: the undo of two writes in one file leaves one of them."""
    root, folder = here
    assert cli(root, 'mode', '--while-away', 'yes') == 0
    text = (folder / 'CLAUDE.md').read_bytes()

    def broken(*args):
        raise OSError('disk full')
    monkeypatch.setattr(store, 'set_setting', broken)
    import sessions
    with pytest.raises(OSError):
        sessions.run_mode(root, {'CLAUDE_CONFIG_DIR': str(root)}, NOW, 'autonomous', None, None, False)
    assert (folder / 'CLAUDE.md').read_bytes() == text


@pytest.mark.parametrize('value', [None, {**YES, 'permission': away.PERMISSION - 1}])
def test_attended_takes_out_a_section_no_yes_stands_behind(here, value):
    """Fault: a permission taken back, or given for less, is written back by the next switch."""
    root, folder = here
    assert cli(root, 'mode', '--while-away', 'yes') == 0
    put(folder, away.SETTING, value)
    assert cli(root, 'mode', 'attended') == 0
    assert not section_there(folder)


@pytest.mark.parametrize('value, code, said', [('yes', 2, 'the coordinator already decides in an autonomous project'),
                                               ('no', 0, 'taken back: the project is autonomous')])
def test_while_autonomous_only_the_no_goes_through_and_autonomy_is_untouched(here, capsys, value, code, said):
    """Fault: the smaller permission's switch takes the larger one's section, hook or share, or the user's no waits."""
    root, folder = here
    assert cli(root, 'mode', '--while-away', 'yes') == 0
    assert cli(root, 'mode', 'autonomous', '--share', '40') == 0
    given, keys = setting(folder), ('mode', 'share', 'sectionWritten')
    before = [setting(folder, key) for key in keys], (folder / 'CLAUDE.md').read_bytes()
    capsys.readouterr()
    assert cli(root, 'mode', '--while-away', value) == code
    assert said in capsys.readouterr().out
    assert ([setting(folder, key) for key in keys], (folder / 'CLAUDE.md').read_bytes()) == before
    assert section.hook_state(folder) == 'ours' and setting(folder) == (given if value == 'yes' else None)


@pytest.mark.parametrize('words', [('autonomous',), ('--share', '4')])
def test_it_goes_alone(here, words):
    root, folder = here
    assert cli(root, 'mode', *words, '--while-away', 'yes') == 2
    assert (setting(folder), setting(folder, 'mode'), section_there(folder)) == (None, None, False)


@pytest.mark.parametrize('value', ['yes', 'no'])
def test_a_chat_cannot_switch_it(here, monkeypatch, value):
    """Fault: a chat, or a program under one that dropped its variables, gives itself the user's yes."""
    root, folder = here
    if value == 'no':
        assert cli(root, 'mode', '--while-away', 'yes') == 0
    before = setting(folder)
    assert cli(root, 'mode', '--while-away', value, **me(root)) == 2
    rows = [Process(7, 1, 'claude.exe', 100.0, None, 'claude.exe'), Process(os.getpid(), 7, 'python.exe', 1.0, None, '')]
    monkeypatch.setattr(sessions_directory, '_process_rows', lambda: rows)
    assert cli(root, 'mode', '--while-away', value) == 2
    assert setting(folder) == before and section_there(folder) is (value == 'no')


@pytest.fixture
def seated(here, monkeypatch):
    """Terrain (102) coordinates, its process proven; the permission stands."""
    root, folder = here
    crew(root)
    coordinated(root, folder)
    coordinator_file(root, SID_C, 102, START + 102, folder)
    monkeypatch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: True)
    assert cli(root, 'mode', '--while-away', 'yes') == 0
    return root, folder


def relay(root, value='no', words='no more deciding for me', sid=SID_C, pid=102):
    return away.run_while_away(root, me(root, sid=sid, pid=pid), NOW, value, words, state_of=alive)


def test_the_coordinator_takes_it_back_with_the_users_words(seated, capsys):
    """Fault: away from the PC the user cannot take it back, or a chat's word writes the instruction file."""
    root, folder = seated
    text = (folder / 'CLAUDE.md').read_bytes()
    capsys.readouterr()
    assert relay(root) == 0
    assert "goes with the next switch at the user's terminal" in capsys.readouterr().out
    assert setting(folder)['words'] == 'no more deciding for me' and 'took it back' in why_not(folder)
    assert (folder / 'CLAUDE.md').read_bytes() == text
    assert cli(root, 'mode', 'attended') == 0
    assert not section_there(folder)


@pytest.mark.parametrize('how, chain', [({'sid': SID_A, 'pid': 100}, True), ({}, None), ({'words': ' '}, True),
                                        ({'words': None}, True), ({'value': 'yes'}, True),
                                        ({'value': 'yes', 'words': None}, True),
                                        ({'value': 'yes', 'sid': SID_A, 'pid': 100}, True)],
                         ids=['another chat', 'process unproven', 'blank words', 'no words', 'yes', 'yes, no words',
                              'yes, another chat'])
def test_nothing_else_from_a_chat_moves_it(seated, monkeypatch, how, chain):
    """Fault: another chat ends it, or the coordinator gives itself the permission."""
    root, folder = seated
    before = setting(folder)
    monkeypatch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: chain)
    with pytest.raises(Refusal):
        relay(root, **how)
    assert setting(folder) == before


def test_the_show_says_when_worktree_chats_cannot_see_it(here, capsys):
    """Fault: chats in a worktree work without the section and nobody is told; or it is said of another change."""
    root, folder = here
    git(folder, 'add', 'CLAUDE.md')
    git(folder, '-c', 'user.name=a', '-c', 'user.email=a@example.com', 'commit', '-q', '-m', 'start')
    assert cli(root, 'mode', '--while-away', 'yes') == 0
    assert 'is not committed' in capsys.readouterr().out
    git(folder, '-c', 'user.name=a', '-c', 'user.email=a@example.com', 'commit', '-q', '-am', 'section')
    change(folder, '# Acme', '# Acme, changed')
    assert cli(root, 'mode') == 0
    out = capsys.readouterr().out
    assert 'allowed since' in out and 'is not committed' not in out
