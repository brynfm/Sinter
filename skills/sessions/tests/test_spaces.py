"""Tests for spaces: named groups of sessions in the agreement's `## Spaces` section (spec 2026-10-14-spaces-design
§1-§2). Grouping only: a space grants no ownership or permission."""
import os
import threading
import time

import pytest

import sessions
from helpers import patch_all  # noqa: E402
from helpers import (NOW, SID_A, SID_C, SID_D, START, alive, coordinated, coordinator_file, crew, fresh_repo,
                     jsonl, live_record, project, put_file, register_env, request, setup, title,
                     with_spaces, write_transcript)
from sessions import Space, Spaces

MARK = '<!-- /sessions agreement for: Robin -->\n# Working with the other sessions\n\nThe standard part.\n'
COORDINATOR = '## With a coordinator\n\nOne session paces the others.'
PROJECT = '## This project\n\nBuild first.'
GAME = Space('Game', 'the play itself.', ('character', 'guns', 'gates & perf'), ('Plugins/BSCharacter',))
TOOLS = Space('Tools', 'the workflow and the gates.', ('project tools',))


def spaces_text(*spaces):
    return sessions.render_spaces(list(spaces))


def write_agreement(folder, *parts):
    """The agreement, its parts in the order given (a hand edit may leave them in any order)."""
    path = folder / '.claude' / 'rules' / 'sessions.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(MARK + ''.join(f'\n{part.strip()}\n' for part in parts), encoding='utf-8')
    return path


# -- parse and render -----------------------------------------------------------------------------

def test_spaces_round_trip():
    text = spaces_text(GAME, TOOLS)
    assert text.splitlines()[0] == '## Spaces'
    assert ('- **Game**: the play itself.\n  - sessions: character; guns; gates & perf\n'
            '  - folders: Plugins/BSCharacter') in text
    parsed = sessions.parse_spaces(text)
    assert parsed.spaces == (GAME, TOOLS) and parsed.lost == () and parsed.doubled == ()


def test_no_spaces_render_as_no_section():
    assert sessions.render_spaces([]) == ''
    assert sessions.parse_spaces('') == Spaces()


def test_parse_reports_lines_a_write_would_drop():
    text = ('## Spaces\n\n' + sessions.SPACES_INTRO + '\n\n'
            '  - sessions: early\n'
            '- **Game**: the play itself.\n'
            '    - sessions: guns; ships\n'
            '\t- folders: Plugins/BSShip\n'
            'A note someone wrote here.\n'
            '- loose bullet\n'
            '- **game**: again.\n'
            '  - sessions: lost too\n')
    parsed = sessions.parse_spaces(text)
    assert parsed.spaces == (Space('Game', 'the play itself.', ('guns', 'ships'), ('Plugins/BSShip',)),)
    assert parsed.lost == ('- sessions: early', 'A note someone wrote here.', '- loose bullet', '- **game**: again.',
                           '- sessions: lost too')


def test_a_name_in_two_spaces_is_doubled_and_the_first_wins():
    parsed = sessions.parse_spaces(spaces_text(GAME, Space('World', 'maps.', ('terrain', 'Guns'))))
    assert parsed.doubled == ('guns',)
    assert sessions.space_of(parsed, ' GUNS ') == 'Game'
    assert sessions.space_of(parsed, 'terrain') == 'World'
    assert sessions.space_of(parsed, 'sound') is None and sessions.space_of(parsed, None) is None


def test_a_repeated_sub_line_is_lost_text_so_writes_refuse():
    # Final review M1: keeping only the last `sessions:` line dropped the first one's names on the next write.
    parsed = sessions.parse_spaces(spaces_text(GAME) + '\n  - sessions: extra')
    assert parsed.spaces == (GAME,)
    assert parsed.lost == ('- sessions: extra',)


def test_project_spaces_reads_the_agreement_and_is_empty_without_one(tmp_path):
    folder = project(tmp_path)
    assert sessions.project_spaces(folder) == Spaces()
    write_agreement(folder, spaces_text(GAME), PROJECT)
    assert sessions.project_spaces(folder).spaces == (GAME,)
    assert sessions.project_spaces(project(tmp_path, 'Loose', set_up=False)) == Spaces()


# -- the parts of the agreement -------------------------------------------------------------------

def test_parts_split_at_the_nearest_heading_in_either_order(tmp_path):
    text = write_agreement(project(tmp_path), spaces_text(GAME), COORDINATOR, PROJECT).read_text(encoding='utf-8')
    assert sessions._coordinator_part(text) == COORDINATOR
    assert sessions._spaces_part(text) == spaces_text(GAME)
    assert sessions._standard_part(text) == MARK.strip()
    assert sessions._project_part(text).strip() == PROJECT
    assert not sessions._in_order(text)
    canonical = sessions._assemble(text, sessions._spaces_part(text))
    assert sessions._in_order(canonical)
    assert canonical == MARK + f'\n{COORDINATOR}\n\n{spaces_text(GAME)}\n\n{PROJECT}\n'


def test_spaces_words_inside_the_project_part_are_the_projects_own(tmp_path):
    text = write_agreement(project(tmp_path), PROJECT + '\n\n## Spaces\n\nOurs.').read_text(encoding='utf-8')
    assert sessions._spaces_part(text) == '' and sessions._in_order(text)


def test_render_agreement_places_the_spaces_part_between_coordinator_and_project():
    text = sessions.render_agreement('# Working with the other sessions\n\nThe standard part.', 'Robin', 'x.py',
                                     PROJECT, COORDINATOR, spaces_text(GAME))
    assert text == MARK + f'\n{COORDINATOR}\n\n{spaces_text(GAME)}\n\n{PROJECT}\n'


# -- setup keeps the section ----------------------------------------------------------------------

def test_refresh_keeps_the_spaces_part_verbatim_and_restores_order(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    section = spaces_text(GAME) + '\nA line someone added by hand.'
    path = write_agreement(repo, section, COORDINATOR, PROJECT)
    assert setup(tmp_path, refresh=True) == 0
    text = path.read_text(encoding='utf-8')
    assert sessions._spaces_part(text) == section
    assert sessions._coordinator_part(text).startswith('## With a coordinator')
    assert sessions._in_order(text) and text.endswith(f'\n{PROJECT}\n')
    assert 'Sections put back in order.' in capsys.readouterr().out


@pytest.mark.parametrize('change', ['add', 'remove'])
def test_coordinator_toggles_keep_the_spaces_part(tmp_path, monkeypatch, change):
    repo = fresh_repo(tmp_path, monkeypatch)
    path = write_agreement(repo, *(['## With a coordinator\n\nOld.'] if change == 'remove' else []),
                           spaces_text(GAME, TOOLS), PROJECT)
    assert setup(tmp_path, coordinator=change) == 0
    text = path.read_text(encoding='utf-8')
    assert sessions._spaces_part(text) == spaces_text(GAME, TOOLS)
    assert bool(sessions._coordinator_part(text)) == (change == 'add')


# -- check ----------------------------------------------------------------------------------------

def check_lines(tmp_path, monkeypatch, capsys, *parts):
    folder = project(tmp_path)
    (folder / 'Plugins' / 'BSCharacter').mkdir(parents=True)
    write_agreement(folder, *parts)
    monkeypatch.chdir(folder)
    sessions.run_check(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)})
    return capsys.readouterr().out.splitlines()


def test_check_names_the_spaces_of_a_clean_section(tmp_path, monkeypatch, capsys):
    lines = check_lines(tmp_path, monkeypatch, capsys, spaces_text(GAME, TOOLS), PROJECT)
    assert 'ok    its spaces: Game, Tools' in lines
    assert not any('out of order' in line or 'no longer exist' in line for line in lines)


def test_check_reports_spaces_problems(tmp_path, monkeypatch, capsys):
    gone = Space('World', 'maps.', ('guns',), ('Plugins/Gone',))
    lines = check_lines(tmp_path, monkeypatch, capsys, spaces_text(GAME, gone) + '\nStray words.', COORDINATOR,
                        PROJECT)
    assert ('FAIL  its spaces section has lines a space command would drop: Stray words. (fix them by hand)'
            in lines)
    assert 'FAIL  sessions in more than one space (the first wins): guns' in lines
    assert 'FAIL  space folders that no longer exist: Plugins/Gone (World)' in lines
    assert 'FAIL  its sections are out of order: the next setup --refresh or space write puts them back' in lines


def test_check_reports_a_heading_inside_the_project_part(tmp_path, monkeypatch, capsys):
    # Final review I2: a section appended at the end of the file is the project's own text, so nothing groups and
    # the next space write adds a second section; check names it.
    lines = check_lines(tmp_path, monkeypatch, capsys, PROJECT, spaces_text(GAME), COORDINATOR)
    assert ("FAIL  a ## Spaces heading sits inside ## This project, which makes it the project's own text: move it "
            'above that heading') in lines
    assert ("FAIL  a ## With a coordinator heading sits inside ## This project, which makes it the project's own "
            'text: move it above that heading') in lines


# -- the agreement's lock -------------------------------------------------------------------------

def test_agreement_lock_waits_for_a_write_that_holds_it_then_goes(tmp_path):
    folder = project(tmp_path)
    held = folder / '.claude' / 'session-roles' / sessions.AGREEMENT_LOCK_FILE
    held.parent.mkdir(parents=True, exist_ok=True)
    held.write_text('4242', encoding='utf-8')
    threading.Thread(target=lambda: (time.sleep(0.2), held.unlink())).start()
    with sessions.agreement_lock(folder):
        assert held.read_text(encoding='ascii') != '4242'
    assert not held.exists()


def test_agreement_lock_refuses_while_another_write_holds_it(tmp_path, monkeypatch):
    folder = project(tmp_path)
    held = folder / '.claude' / 'session-roles' / sessions.AGREEMENT_LOCK_FILE
    held.parent.mkdir(parents=True, exist_ok=True)
    held.write_text('4242', encoding='utf-8')
    patch_all(monkeypatch, 'LOCK_WAIT_SECONDS', 0.2)
    with pytest.raises(sessions.Refusal, match=r"^The project's agreement is busy \(another write holds it\): try "
                                                r'again in a moment\.$'):
        with sessions.agreement_lock(folder):
            pass
    assert held.read_text(encoding='utf-8') == '4242'


# -- the space command ----------------------------------------------------------------------------

def agreement_of(root):
    return project(root) / '.claude' / 'rules' / 'sessions.md'


def space(root, action=None, *args, **options):
    """`space` as the user's shell runs it: from the project folder, with no session in its environment."""
    return sessions.run_space(root, {'CLAUDE_CONFIG_DIR': str(root)}, NOW, action, *args, state_of=alive, **options)


def test_space_lists_spaces_with_session_states(tmp_path, capsys):
    crew(tmp_path)  # guns, ships, terrain running
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)  # terrain holds the role
    put_file(tmp_path, SID_D, 'Sound.', backlog=[request(SID_A, 'guns')])
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'sound')))
    with_spaces(tmp_path, Space('Game', 'the play itself.', ('guns', 'Sound', 'match'), ('Plugins/BSCharacter',)))
    assert space(tmp_path) == 0
    assert capsys.readouterr().out.splitlines() == [
        'Game: the play itself.',
        '  sessions: guns (running), Sound (not running), match (not started)',
        '  folders: Plugins/BSCharacter',
        'No space: ships']


def test_space_lists_names_alone_when_the_records_cannot_be_read(tmp_path, capsys):
    with_spaces(tmp_path, GAME)
    assert space(tmp_path) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[:2] == ['Game: the play itself.', '  sessions: character, guns, gates & perf']
    assert out[-1] == sessions.FALLBACK


def test_space_list_without_spaces_says_how_to_add_them(tmp_path, capsys):
    assert space(tmp_path) == 0
    assert capsys.readouterr().out == ('No spaces yet: suggest them with /sessions suggest, or add one with '
                                       'sessions.py space add.\n')


def test_space_add_dry_run_shows_the_section_and_writes_nothing(tmp_path, capsys):
    before = agreement_of(tmp_path).read_text(encoding='utf-8')
    assert space(tmp_path, 'add', 'Tools', purpose='the workflow and the gates.', sessions=['project tools'],
                 dry_run=True) == 0
    out = capsys.readouterr().out
    assert out.startswith(f'Would write this ## Spaces section in {agreement_of(tmp_path).as_posix()}:\n\n'
                          '## Spaces\n')
    assert '- **Tools**: the workflow and the gates.\n  - sessions: project tools\n' in out
    assert out.endswith("Run it again without --dry-run on the user's yes.\n")
    assert agreement_of(tmp_path).read_text(encoding='utf-8') == before


def test_space_writes_keep_the_style_line_and_its_in_a_workspace_line(tmp_path, capsys):  # j223 review M3
    head = MARK.replace('-->\n', f'-->\nStyle: workspace\n{sessions.WORKSPACE_NOTE}\n', 1)
    path = write_agreement(project(tmp_path), PROJECT)
    path.write_text(path.read_text(encoding='utf-8').replace(MARK, head, 1), encoding='utf-8')
    for name in ('alpha', 'beta'):
        (project(tmp_path) / name).mkdir()
    assert space(tmp_path, 'add', 'Game', purpose='the play itself.', sessions=['guns'], folders=['alpha']) == 0
    assert space(tmp_path, 'change', 'Game', folders=['beta']) == 0
    game = Space('Game', 'the play itself.', ('guns',), ('beta',))
    assert path.read_text(encoding='utf-8') == head + f'\n{spaces_text(game)}\n\n{PROJECT}\n'


def test_space_add_writes_and_keeps_the_other_parts_in_order(tmp_path, capsys):
    path = write_agreement(project(tmp_path), spaces_text(TOOLS), COORDINATOR, PROJECT)  # out of order
    assert space(tmp_path, 'add', 'Game', purpose='the play itself.', sessions=['guns']) == 0
    game = Space('Game', 'the play itself.', ('guns',))
    assert path.read_text(encoding='utf-8') == MARK + f'\n{COORDINATOR}\n\n{spaces_text(TOOLS, game)}\n\n{PROJECT}\n'
    assert capsys.readouterr().out.splitlines() == [
        f'Spaces written to {path.as_posix()}. If the project keeps it in git, commit it by pathspec.',
        'Sections put back in order.']


def test_space_add_moves_a_session_from_another_space(tmp_path, capsys):
    with_spaces(tmp_path, TOOLS)
    assert space(tmp_path, 'add', 'Game', purpose='the play itself.', sessions=['Project Tools']) == 0
    assert capsys.readouterr().out.splitlines()[1:] == ['Project Tools moved from Tools.']
    assert sessions.project_spaces(project(tmp_path)).spaces == (
        Space('Tools', TOOLS.purpose), Space('Game', 'the play itself.', ('Project Tools',)))


def test_space_change_renames_replaces_lists_and_empties_with_none(tmp_path):
    (project(tmp_path) / 'Plugins' / 'BSShip').mkdir(parents=True)
    with_spaces(tmp_path, Space('Game', 'old.', ('guns',)), TOOLS)
    assert space(tmp_path, 'change', 'game', rename='GAME', purpose='new.', sessions=['ships', 'turrets'],
                 folders=['./Plugins\\BSShip\\']) == 0
    assert sessions.project_spaces(project(tmp_path)).spaces[0] == Space('GAME', 'new.', ('ships', 'turrets'),
                                                                         ('Plugins/BSShip',))
    assert space(tmp_path, 'change', 'GAME', sessions=['none'], folders=['none']) == 0
    assert sessions.project_spaces(project(tmp_path)).spaces[0] == Space('GAME', 'new.')


def test_space_move_between_spaces_into_none_and_when_already_there(tmp_path, capsys):
    with_spaces(tmp_path, GAME, TOOLS)
    assert space(tmp_path, 'move', 'Guns', to='tools') == 0
    assert space(tmp_path, 'move', 'sound', to='Tools') == 0
    assert space(tmp_path, 'move', 'guns', to='Tools') == 0
    assert space(tmp_path, 'move', 'project tools', to='none') == 0
    assert space(tmp_path, 'move', 'project tools', to='none') == 0
    lines = [line for line in capsys.readouterr().out.splitlines() if not line.startswith('Spaces written')]
    assert lines == ['Guns moved from Game to Tools.', 'sound joins Tools.', 'guns is in Tools already.',
                     'project tools is in no space now.', 'project tools is in no space already.']
    assert sessions.project_spaces(project(tmp_path)).spaces == (
        Space('Game', GAME.purpose, ('character', 'gates & perf'), GAME.folders),
        Space('Tools', TOOLS.purpose, ('Guns', 'sound')))


def test_space_remove_unplaces_its_sessions_and_the_last_takes_the_section(tmp_path, capsys):
    path = with_spaces(tmp_path, GAME, TOOLS)
    assert space(tmp_path, 'remove', 'game') == 0
    assert capsys.readouterr().out.splitlines()[1:] == [
        'Its sessions are in no space now: character, guns, gates & perf.']
    assert space(tmp_path, 'remove', 'Tools', dry_run=True) == 0
    assert '(none: the section goes)' in capsys.readouterr().out
    assert space(tmp_path, 'remove', 'Tools') == 0
    assert '## Spaces' not in path.read_text(encoding='utf-8')


@pytest.mark.parametrize('action, args, options, message', [
    ('add', ['Ga*me'], {'purpose': 'p'}, 'A space name is 1-40 printable characters without *, ; or :; "Ga*me" is '
                                         'not.'),
    ('add', ['x' * 41], {'purpose': 'p'}, f'A space name is 1-40 printable characters without *, ; or :; "{"x" * 41}" '
                                          'is not.'),
    ('add', ['None'], {'purpose': 'p'}, '"None" is kept for the commands themselves (none, No space): choose another '
                                        'name.'),
    ('add', ['no space'], {'purpose': 'p'}, '"no space" is kept for the commands themselves (none, No space): choose '
                                            'another name.'),
    ('add', ['game'], {'purpose': 'p'}, 'There is a space called Game already.'),
    ('add', ['World'], {'purpose': ' '}, 'A purpose is one line of 1-200 characters.'),
    ('add', ['World'], {'purpose': 'p', 'sessions': ['a;b']}, 'A session name is 1-60 characters on one line, without '
                                                             ';: rename that session first ("a;b").'),
    ('add', ['World'], {'purpose': 'p', 'folders': ['../x']}, '../x reaches outside the project: name folders relative '
                                                             'to it, with /.'),
    ('add', ['World'], {'purpose': 'p', 'folders': ['/Dev']}, '/Dev reaches outside the project: name folders relative '
                                                             'to it, with /.'),
    ('add', ['World'], {'purpose': 'p', 'folders': ['C:/x']}, 'C:/x reaches outside the project: name folders relative '
                                                             'to it, with /.'),
    ('add', ['World'], {'purpose': 'p', 'folders': ['notes.md']}, 'notes.md is not a folder in {root}: name folders '
                                                                 'relative to it, with /.'),
    ('change', ['World'], {'purpose': 'p'}, 'There is no space called World: the spaces are Game, Tools.'),
    ('change', ['Game'], {}, 'Nothing to change: give --name, --purpose, --session or --folder.'),
    ('change', ['Game'], {'rename': 'tools'}, 'There is a space called Tools already.'),
    ('change', ['Game'], {'sessions': ['none', 'guns']}, 'none empties the list on its own: give --session none by '
                                                         'itself.'),
    ('change', ['Game'], {'folders': ['none', 'x']}, 'none empties the list on its own: give --folder none by itself.'),
    ('move', ['guns'], {'to': 'World'}, 'There is no space called World: the spaces are Game, Tools.'),
    ('remove', ['World'], {}, 'There is no space called World: the spaces are Game, Tools.'),
])
def test_space_refusals(tmp_path, action, args, options, message):
    path = with_spaces(tmp_path, GAME, TOOLS)
    (project(tmp_path) / 'notes.md').write_text('x', encoding='utf-8')
    before = path.read_text(encoding='utf-8')
    with pytest.raises(sessions.Refusal) as refused:
        space(tmp_path, action, *args, **options)
    assert str(refused.value) == message.replace('{root}', project(tmp_path).as_posix())
    assert path.read_text(encoding='utf-8') == before


def test_space_refuses_an_unknown_space_when_there_are_none(tmp_path):
    with pytest.raises(sessions.Refusal, match=r'^There is no space called World: this project has no spaces yet\.$'):
        space(tmp_path, 'remove', 'World')


def test_space_writes_refuse_while_lines_would_be_lost(tmp_path):
    path = with_spaces(tmp_path, GAME)
    path.write_text(path.read_text(encoding='utf-8').replace('- **Game**', 'A hand note.\n- **Game**'),
                    encoding='utf-8')
    before = path.read_text(encoding='utf-8')
    with pytest.raises(sessions.Refusal) as refused:
        space(tmp_path, 'move', 'ships', to='Game')
    assert str(refused.value) == ('Lines in its ## Spaces section a write would drop: "A hand note.". Fix these lines '
                                  f'in {path.as_posix()} by hand, or remove them, then run it again.')
    assert path.read_text(encoding='utf-8') == before


def test_space_writes_wait_for_the_agreements_lock(tmp_path, monkeypatch):
    with_spaces(tmp_path, GAME)
    held = project(tmp_path) / '.claude' / 'session-roles' / sessions.AGREEMENT_LOCK_FILE
    held.parent.mkdir(parents=True, exist_ok=True)
    held.write_text('4242', encoding='utf-8')
    patch_all(monkeypatch, 'LOCK_WAIT_SECONDS', 0.2)
    with pytest.raises(sessions.Refusal, match="^The project's agreement is busy"):
        space(tmp_path, 'move', 'ships', to='Game')


def test_space_needs_an_agreement(tmp_path, monkeypatch):
    monkeypatch.chdir(project(tmp_path, 'Loose', set_up=False))
    with pytest.raises(sessions.Refusal) as refused:
        space(tmp_path)
    assert str(refused.value) == sessions.NOT_SET_UP


def test_the_command_line_takes_space(tmp_path, capsys):
    assert sessions.main(['space', 'add', 'Game', '--purpose', 'the play itself.', '--session', 'guns', '--session',
                          'ships'], {'CLAUDE_CONFIG_DIR': str(tmp_path)}, NOW) == 0
    assert sessions.main(['space', 'move', 'ships', 'none', '--dry-run'], {'CLAUDE_CONFIG_DIR': str(tmp_path)},
                         NOW) == 0
    assert sessions.main(['space', 'change', 'Game', '--name', 'Play'], {'CLAUDE_CONFIG_DIR': str(tmp_path)}, NOW) == 0
    capsys.readouterr()
    assert sessions.main(['space'], {'CLAUDE_CONFIG_DIR': str(tmp_path)}, NOW) == 0
    assert capsys.readouterr().out.startswith('Play: the play itself.\n  sessions: guns, ships\n')
    assert sessions.main(['space', 'remove', 'Nope'], {'CLAUDE_CONFIG_DIR': str(tmp_path)}, NOW) == 2


# -- register names the session's space -----------------------------------------------------------

def registered(root, capsys, name=None, spaces=(), coordinator=False):
    live_record(root)
    if name:
        write_transcript(root, SID_A, jsonl(title(SID_A, name)))
    if coordinator:
        coordinated(root)
    if spaces:
        with_spaces(root, *spaces)
    assert sessions.run_register(root, register_env(root, pid=os.getpid()), NOW, 'Weapons.', coordinator) == 0
    return capsys.readouterr().out.splitlines()


def test_register_names_the_sessions_space(tmp_path, capsys):
    assert registered(tmp_path, capsys, 'guns', [GAME])[-1] == 'Space: Game.'


def test_register_says_when_no_space_lists_a_renamed_session(tmp_path, capsys):
    assert registered(tmp_path, capsys, 'rifles', [GAME])[-2:] == [
        'No space lists "rifles".', "With the user's OK: sessions.py space move rifles <space>"]


def test_register_asks_for_a_name_when_the_session_has_none(tmp_path, capsys):
    assert registered(tmp_path, capsys, None, [GAME])[-1] == (
        'No space: this session has no name yet: name it with the renameSession tool (isAskedFor false), '
        'else ask the user to /rename it.')


def test_register_says_nothing_of_spaces_without_any_or_to_the_coordinator(tmp_path, capsys):
    lines = registered(tmp_path, capsys, 'guns')
    assert not any(line.startswith(('Space:', 'No space')) for line in lines)
    lines = registered(tmp_path, capsys, 'rifles', [GAME], coordinator=True)
    assert any('coordinator' in line for line in lines)
    assert not any(line.startswith(('Space:', 'No space')) for line in lines)


def _open_refusing(times, pending=True):
    """os.open that raises PermissionError `times` times, then opens. `pending`: the lock file is there meanwhile
    (Windows: the last holder's file still being deleted), gone once it opens."""
    real, left = os.open, [times]

    def opener(path, flags, *rest):
        if left[0] > 0:
            left[0] -= 1
            if pending:
                open(path, 'a').close()
            raise PermissionError(13, 'Access is denied')
        if pending and os.path.exists(path):
            os.remove(path)
        return real(path, flags, *rest)
    return opener


@pytest.mark.skipif(os.name != 'nt', reason='delete pending is Windows only')
def test_a_lock_file_still_being_deleted_is_waited_for(tmp_path, monkeypatch):
    import sessions_coordination
    monkeypatch.setattr(sessions_coordination.os, 'open', _open_refusing(3))
    with sessions_coordination.file_lock(tmp_path / 'x.lock', 'busy'):
        assert (tmp_path / 'x.lock').exists()


@pytest.mark.skipif(os.name != 'nt', reason='delete pending is Windows only')
def test_a_lock_that_stays_refused_past_the_wait_is_busy(tmp_path, monkeypatch):
    import sessions_coordination
    monkeypatch.setattr(sessions_coordination, 'LOCK_WAIT_SECONDS', 0.2)
    monkeypatch.setattr(sessions_coordination.os, 'open', _open_refusing(10_000))
    with pytest.raises(sessions.Refusal, match='busy'):
        with sessions_coordination.file_lock(tmp_path / 'x.lock', 'busy'):
            pass


def test_an_old_lock_that_cannot_be_deleted_is_busy_not_an_endless_loop(tmp_path, monkeypatch):
    import sessions_coordination
    lock = tmp_path / 'x.lock'
    lock.write_text('1', encoding='ascii')
    os.utime(lock, (1, 1))
    monkeypatch.setattr(sessions_coordination, 'LOCK_WAIT_SECONDS', 0.0)
    looks = iter(range(100))  # the endless loop ends here

    def refused(path, **how):
        next(looks)
        raise PermissionError(13, 'Access is denied', str(path))
    monkeypatch.setattr(sessions_coordination.Path, 'unlink', refused)
    with pytest.raises(sessions.Refusal, match='busy'):
        with sessions_coordination.file_lock(lock, 'busy'):
            pass


@pytest.mark.skipif(os.name != 'nt', reason='delete pending is Windows only')
def test_a_lock_gone_between_the_refusal_and_the_look_is_taken_and_a_folder_that_takes_no_file_raises(tmp_path, monkeypatch):
    import sessions_coordination
    monkeypatch.setattr(sessions_coordination.time, 'sleep', lambda seconds: None)
    monkeypatch.setattr(sessions_coordination.os, 'open', _open_refusing(2, pending=False))
    with sessions_coordination.file_lock(tmp_path / 'x.lock', 'busy'):
        assert (tmp_path / 'x.lock').exists()
    monkeypatch.setattr(sessions_coordination.os, 'open', _open_refusing(10_000, pending=False))
    with pytest.raises(PermissionError):
        with sessions_coordination.file_lock(tmp_path / 'x.lock', 'busy'):
            pass
