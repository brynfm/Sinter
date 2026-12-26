"""Tests for merge's file planner (j219 task 4, spec 2026-11-30 M5, M6): the agreement's Spaces with a former line,
routing lines rewritten on adjacency only, everything else naming a party a mention left as is, prompts for the
notebook and the sources' handoff notes. The planner writes nothing."""
import os
import stat
import subprocess

import pytest

import sessions
import sessions_merge_files as merge_files
from helpers import NOW, alive, project, with_spaces
from sessions import Space
from sessions_land_state import LandError
from sessions_merge_files import SourceNames

MARK = '<!-- /sessions agreement for: Robin -->\n# Working with the other sessions\n\nThe standard part.\n'
PARTIES = ['guns', 'SFX', 'VFX']
SFX = SourceNames(('SFX', 'sound'), ('sid-sfx-1', 'sid-sfx-0'))  # titled SFX, registered as sound
VFX = SourceNames(('VFX',), ('sid-vfx',))
GAME = Space('Game', 'the play itself.', ('guns', 'ships'), ('Game',))
AUDIO = Space('Audio', 'sound and music.', ('SFX',))
VISUAL = Space('Visual', 'effects on screen.', ('VFX', 'lights'))


def put(path, text):
    """A file holding exactly this text: LF line ends on every platform."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    return path


def board(root, *spaces, part='## This project\n\nBuild first.\n', head=MARK):
    """The project's agreement: the standard part, these spaces, the project part."""
    folder = project(root)
    section = sessions.render_spaces(list(spaces))
    put(folder / '.claude' / 'rules' / 'sessions.md', head + (f'\n{section}\n' if section else '') + f'\n{part}')
    return folder


def agreement(root):
    return project(root) / '.claude' / 'rules' / 'sessions.md'


def plan(root, sources=(SFX, VFX), new='effects', space=None, target='guns'):
    return merge_files.plan_files(project(root), root / 'config', target, list(sources), new, space)


def changed(result):
    return {change.path: change.after for change in result.changes}


def spaces_after(result, root):
    return sessions.parse_spaces(sessions._spaces_part(changed(result)[agreement(root)])).spaces


# -- one line -------------------------------------------------------------------------------------

@pytest.mark.parametrize('line, rewritten', [
    ('Audio work goes to the SFX session.', 'Audio work goes to the effects session.'),
    ('Both SFX sessions answer.', 'Both effects sessions answer.'),
    ('Hand mixing to session SFX now.', 'Hand mixing to session effects now.'),
    ('- Mixing -> SFX', '- Mixing -> effects'),
    ('- Mixing ->SFX  ', '- Mixing ->effects  '),
    ('Owner: `SFX`.', 'Owner: `effects`.'),
    ('Ask the sfx Session.', 'Ask the effects Session.'),
    ('The SFX session, or `SFX` when it is busy.', 'The effects session, or `effects` when it is busy.'),
])
def test_each_adjacency_form_is_rewritten(line, rewritten):
    assert merge_files.rewrite_line(line, PARTIES, 'effects') == rewritten


@pytest.mark.parametrize('line', [
    'SFX handles audio.',  # prose
    '- Mixing -> SFX first',  # the arrow's name not at the line end
    'The SFX-team session.',  # a longer word
    'Audio goes to the pre-SFX session.',  # a leading `-` joins the word too
    'Ask the effects session.',  # the new name already
    'No party here.',
])
def test_lines_without_a_party_in_an_adjacency_form_are_left(line):
    assert merge_files.rewrite_line(line, PARTIES, 'effects') is None


def test_new_name_already_at_the_match_is_left():
    assert merge_files.rewrite_line('- Mixing -> effects', ['guns', 'effects'], 'effects') is None
    assert merge_files.rewrite_line('Hand it to session sound design.', ['sound'], 'sound design') is None


def test_names_like_cpp_and_ui_ux():
    parties = ['C++', 'UI/UX']
    assert merge_files.rewrite_line('- Engine code -> C++', parties, 'native') == '- Engine code -> native'
    assert merge_files.rewrite_line('Menus go to the ui/ux session.', parties, 'front') == 'Menus go to the front session.'
    assert merge_files.rewrite_line('Owner: `UI/UX`.', parties, 'front') == 'Owner: `front`.'
    assert merge_files.rewrite_line('The C++17 session builds it.', parties, 'native') is None
    assert merge_files.rewrite_line('Ask the C++ session or the UI/UX session.', parties, 'native') is None


# -- rule files -----------------------------------------------------------------------------------

@pytest.mark.parametrize('line, rewritten', [
    ('- Plans -> Project Manager', '- Plans -> quality'),
    ('Ask the COORDINATOR session.', 'Ask the quality session.'),
    ('Ask session project manager.', None),
    ('Owner: `Coordinator`.', None),
    ('Each session tests its own change before commit.', None),
    ('Unit tests live in `tests`.', None),
])
def test_core_role_names_route_only_before_session_or_after_an_arrow(line, rewritten):
    parties = ['tests', 'project manager', 'coordinator']
    assert merge_files.rewrite_line(line, parties, 'quality') == rewritten


def test_core_role_word_in_prose_is_a_mention(tmp_path):
    folder = board(tmp_path)
    prose = ['Run the tests before a commit.', 'Each session tests its own change before commit.',
             'Unit tests live in `tests`.', 'Keep session security tight: no tokens in logs.']
    put(folder / 'CLAUDE.md', '\n'.join(prose + ['- Test work -> tests', 'Hand the run to the tests session.']) + '\n')
    sources = [SourceNames(('tests',), ('sid-tests',)), SourceNames(('Security',), ('sid-security',))]
    result = plan(tmp_path, sources=sources, new='quality')
    assert changed(result) == {folder / 'CLAUDE.md': '\n'.join(
        prose + ['- Test work -> quality', 'Hand the run to the quality session.']) + '\n'}
    assert result.mentions == ['tests: 3 plain-word uses in 1 file left as is',  # j238 fix 3: no reference form
                               'Security: 1 plain-word use in 1 file left as is']
    assert result.refusals == []


def test_rewritten_line_still_naming_a_party_is_a_mention(tmp_path):
    folder = board(tmp_path)
    put(folder / 'CLAUDE.md', '# Rules\nSFX session: SFX owns the mixer.\n')
    result = plan(tmp_path)
    assert changed(result) == {folder / 'CLAUDE.md': '# Rules\neffects session: SFX owns the mixer.\n'}
    assert result.mentions == ['mention, left as is: CLAUDE.md:2']


def test_two_parties_on_a_line_is_a_mention(tmp_path):
    folder = board(tmp_path)
    put(folder / 'CLAUDE.md', '# Rules\nThe SFX session and the VFX session share the mixer.\n')
    result = plan(tmp_path)
    assert merge_files.rewrite_line('The SFX session and the VFX session share the mixer.', PARTIES, 'effects') is None
    assert result.changes == [] and result.mentions == ['mention, left as is: CLAUDE.md:2']


def test_fenced_code_skipped(tmp_path):
    folder = board(tmp_path)
    text = '- Mixing -> SFX\n```\n- Mixing -> SFX\n```\n~~~text\n`SFX`\n~~~\n'
    path = put(folder / '.claude' / 'rules' / 'audio.md', text)
    result = plan(tmp_path)
    assert changed(result) == {path: text.replace('-> SFX', '-> effects', 1)}
    assert result.mentions == ['mention, left as is: .claude/rules/audio.md:3',
                               'mention, left as is: .claude/rules/audio.md:6']


def test_line_ends_kept(tmp_path):
    folder = board(tmp_path)
    path = put(folder / 'CLAUDE.md', '# Rules\r\n- Mixing -> SFX\r\n')
    assert changed(plan(tmp_path)) == {path: '# Rules\r\n- Mixing -> effects\r\n'}


def crlf(path):
    """The file with every line end CRLF, as with_spaces on Windows, git's autocrlf or a hand edit leaves it."""
    return put(path, path.read_bytes().decode('utf-8').replace('\r\n', '\n').replace('\n', '\r\n'))


def test_crlf_agreement_planned_as_lf_and_kept_crlf(tmp_path):
    audio = Space('Audio', 'sound and music.', ('SFX',), ('Audio',))
    board(tmp_path, GAME, audio, part='## This project\n\n- Mixing -> SFX\n')
    as_lf = changed(plan(tmp_path, sources=[SFX], space='Game'))[agreement(tmp_path)]
    path = crlf(agreement(tmp_path))
    before = path.read_bytes().decode('utf-8')
    assert plan(tmp_path, sources=[SFX]).refusals == [
        merge_files.SPACE_EMPTIED.format(space='Audio', folders='Audio')]
    chosen = plan(tmp_path, sources=[SFX], space='Game')
    assert chosen.refusals == []
    change, = chosen.changes
    assert change.before == before  # exact bytes: apply compares the file with them
    assert change.after == as_lf.replace('\n', '\r\n') and '\n' not in change.after.replace('\r\n', '')
    assert '- Mixing -> effects\r\n' in change.after
    assert sessions.parse_spaces(sessions._spaces_part(change.after.replace('\r\n', '\n'))).spaces == (
        Space('Game', GAME.purpose, ('effects', 'ships'), GAME.folders, ('guns', 'SFX', 'sound')),
        Space('Audio', audio.purpose, (), audio.folders))


def test_mixed_line_ends_refused_when_the_file_would_change(tmp_path):
    folder = board(tmp_path)
    path = put(folder / 'CLAUDE.md', '# Rules\r\n- Mixing -> SFX\n')
    put(folder / '.claude' / 'rules' / 'style.md', 'Tabs.\r\nSpaces.\n')  # mixed, unchanged: no refusal
    result = plan(tmp_path)
    assert result.refusals == [merge_files.MIXED_ENDS.format(path=path.as_posix())]
    assert result.refusals == [f'{path.as_posix()} mixes CRLF and LF line ends: make them one kind, then run it '
                               'again.']
    assert result.changes == []


def test_agreement_rewrites_only_its_project_part(tmp_path):
    head = MARK + 'Routing example: -> SFX\n'
    board(tmp_path, head=head, part='## This project\n\n- Mixing -> SFX\n- SFX is loud.\n')
    result = plan(tmp_path)
    assert changed(result) == {agreement(tmp_path): head + '\n## This project\n\n- Mixing -> effects\n- SFX is loud.\n'}
    assert result.mentions == ['SFX: 1 plain-word use in 1 file left as is']  # line 10, prose


def test_idempotent_second_pass(tmp_path):
    part = '## This project\n\n- Mixing -> SFX\n- Particles -> VFX\n- Ask the guns session about aim.\n'
    folder = board(tmp_path, GAME, AUDIO, VISUAL, part=part)
    put(folder / 'CLAUDE.md', 'Audio goes to the SFX session.\nSFX keeps the mixer warm.\n')
    first = plan(tmp_path)
    assert first.refusals == [] and first.prompts == []
    game = Space('Game', GAME.purpose, ('effects', 'ships'), ('Game',), ('guns', 'SFX', 'sound', 'VFX'))
    spaces = sessions.render_spaces([game, Space('Audio', AUDIO.purpose), Space('Visual', VISUAL.purpose, ('lights',))])
    assert changed(first) == {
        agreement(tmp_path): MARK + f'\n{spaces}\n' + '\n## This project\n\n- Mixing -> effects\n'
                                                       '- Particles -> effects\n- Ask the effects session about aim.\n',
        folder / 'CLAUDE.md': 'Audio goes to the effects session.\nSFX keeps the mixer warm.\n'}
    assert first.mentions == ['SFX: 1 plain-word use in 1 file left as is']  # CLAUDE.md:2, prose
    assert all(change.repository == folder for change in first.changes)
    assert all(change.path.read_bytes().decode('utf-8') == change.before for change in first.changes)  # wrote nothing
    for change in first.changes:
        put(change.path, change.after)
    second = plan(tmp_path)
    assert second.changes == [] and second.mentions == first.mentions and second.refusals == []


def test_workspace_inner_repo_rules_included(tmp_path):
    folder = board(tmp_path)
    engine = folder / 'Engine'
    (engine / '.git').mkdir(parents=True)
    tools = folder / 'Work' / 'tools'
    (tools / '.git').mkdir(parents=True)
    put(folder / 'CLAUDE.md', '- Mixing -> SFX\n')
    put(engine / 'CLAUDE.md', 'Audio bugs go to the SFX session.\n')
    put(engine / '.claude' / 'rules' / 'deep' / 'audio.md', 'Owner: `VFX`.\n')
    put(tools / 'CLAUDE.md', 'SFX is loud.\n')
    result = plan(tmp_path)
    assert [(change.path, change.repository) for change in result.changes] == [
        (folder / 'CLAUDE.md', folder), (engine / 'CLAUDE.md', engine),
        (engine / '.claude' / 'rules' / 'deep' / 'audio.md', engine)]
    assert result.mentions == ['SFX: 1 plain-word use in 1 file left as is']  # Work/tools/CLAUDE.md:1, prose


def test_wrapped_bullet_continuation_lines_get_the_same_rewrite(tmp_path):
    """j238 fix 1: a rewritten bullet's indented continuation lines take the same rename (prose included), up to the
    next bullet, heading or blank line; a continuation naming a second party stays a mention."""
    folder = board(tmp_path)
    text = ('# Rules\n- Audible events -> SFX session, which designs each cue:\n'
            '  send SFX one line per event; SFX designs the mix.\n'
            '  SFX and VFX share the bus.\n'
            '- SFX is loud.\n'
            '  SFX stays.\n'
            '- Hits -> SFX\n'
            '\n'
            '  SFX after a blank line.\n')
    path = put(folder / 'CLAUDE.md', text)
    result = plan(tmp_path)
    assert changed(result) == {path: (
        '# Rules\n- Audible events -> effects session, which designs each cue:\n'
        '  send effects one line per event; effects designs the mix.\n'
        '  SFX and VFX share the bus.\n'
        '- SFX is loud.\n'
        '  SFX stays.\n'
        '- Hits -> effects\n'
        '\n'
        '  SFX after a blank line.\n')}
    assert 'mention, left as is: CLAUDE.md:3' not in result.mentions
    assert 'mention, left as is: CLAUDE.md:4' in result.mentions  # two parties: never half renamed silently


def test_core_role_bullet_continuation_renames_routing_forms_only(tmp_path):
    """j238 review I1: a core-role name is a common word, so its continuation lines take the rename in routing forms
    only; prose stays, a mention."""
    folder = board(tmp_path)
    path = put(folder / 'CLAUDE.md', '- Test work -> tests session:\n  run the tests before each commit.\n'
                                     '  then hand the run to the tests session.\n')
    result = plan(tmp_path, sources=[SourceNames(('tests',), ('sid-tests',))], new='quality')
    assert changed(result) == {path: '- Test work -> quality session:\n  run the tests before each commit.\n'
                                     '  then hand the run to the quality session.\n'}
    assert 'mention, left as is: CLAUDE.md:2' in result.mentions


def test_continuation_keeps_paths_and_file_names(tmp_path):
    """j238 review M2: a stand touching `/`, a backslash or `.`+word, or inside a backticked path, is a path or file
    name: left as is, the line a mention; the rest of the line takes the rename."""
    folder = board(tmp_path)
    back = chr(92)
    line = f'  see docs/SFX/notes.md, SFX.md, C:{back}Work{back}SFX, `tools/mix SFX`, http://x.test/SFX; SFX mixes.'
    path = put(folder / 'CLAUDE.md', f'- Audible events -> SFX session:\n{line}\n')
    result = plan(tmp_path)
    assert changed(result) == {path: f'- Audible events -> effects session:\n{line[:-10]}effects mixes.\n'}
    assert 'mention, left as is: CLAUDE.md:2' in result.mentions


def test_hash_number_in_continuation_keeps_the_bullet(tmp_path):
    """j238 review M3: `#123` at the start of a continuation line is no heading: the bullet goes on."""
    folder = board(tmp_path)
    path = put(folder / 'CLAUDE.md', '- Audible events -> SFX session:\n  #123 tracks it;\n'
                                     '  send SFX one line per event.\n')
    assert changed(plan(tmp_path)) == {path: '- Audible events -> effects session:\n  #123 tracks it;\n'
                                             '  send effects one line per event.\n'}


@pytest.mark.parametrize('line', ['Ask VFX about particles.', 'Then tell vfx.', 'Ping VFX when done.',
                                  'Hand it to VFX now.'])
def test_ask_tell_ping_hand_forms_are_session_references(tmp_path, line):
    """j238 review M7: `ask|tell|ping|hand (it )?to <name>` refers to the session: a per-line mention."""
    folder = board(tmp_path)
    put(folder / 'CLAUDE.md', line + '\n')
    assert merge_files.scan_mentions(folder, ['VFX']) == ['mention, left as is: CLAUDE.md:1']


def test_core_role_name_after_ask_is_a_plain_word(tmp_path):
    folder = board(tmp_path)
    put(folder / 'CLAUDE.md', 'Ask security about tokens.\n')
    assert merge_files.scan_mentions(folder, ['security']) == ['security: 1 plain-word use in 1 file left as is']


def test_not_tracked_counts_a_file_tracked_when_git_cannot_run(tmp_path, monkeypatch):
    """j238 review M5: no git (LandError) -> tracked, the commit advice as before."""
    def no_git(*args, **kwargs):
        raise LandError(2, 'Cannot run git')
    monkeypatch.setattr(merge_files, 'run_git', no_git)
    assert merge_files.not_tracked([merge_files.FileChange(tmp_path / 'a.md', tmp_path, '', 'x')]) == []


def test_not_tracked_reads_the_path_literally(tmp_path):
    """j238 review M6: `a[1].md` is a file name, never a glob: untracked while `a1.md` is tracked -> not tracked;
    tracked itself -> tracked. Git runs in the test's temp root only."""
    for name in ('a[1].md', 'a1.md', 'b[2].md'):
        (tmp_path / name).write_bytes(b'x')
    subprocess.run(['git', 'init', '-q'], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(['git', '--literal-pathspecs', 'add', 'a1.md', 'b[2].md'], cwd=tmp_path, check=True,
                   capture_output=True)
    changes = [merge_files.FileChange(tmp_path / name, tmp_path, '', 'y') for name in ('a[1].md', 'b[2].md')]
    assert merge_files.not_tracked(changes) == changes[:1]


def test_session_references_listed_and_plain_word_uses_counted(tmp_path):
    """j238 fix 3: a hit in a session-reference form stays a per-line mention; any other whole-word hit is counted on
    one line per name (visual effects, not the session)."""
    folder = board(tmp_path)
    put(folder / 'CLAUDE.md', 'VFX budget is tight.\nVFX and VFX again.\n')
    notes = folder / 'docs' / 'knowledge' / 'decisions' / 'look.md'
    put(notes, "Work from VFX goes here.\nVFX's queue is long.\n- VFX\nHand it to VFX now.\n`VFX` owns it.\n"
               '- Mixing -> VFX first\nAsk the vfx session.\nMore VFX on hits.\nHand it to session VFX.\n')
    listed = [f'mention, left as is: docs/knowledge/decisions/look.md:{number}' for number in (1, 2, 3, 4, 5, 6, 7, 9)]
    counted = 'VFX: 3 plain-word uses in 2 files left as is'
    assert plan(tmp_path, sources=[VFX]).mentions == [*listed, counted]
    assert merge_files.scan_mentions(folder, ['VFX']) == [*listed, counted]


def test_one_plain_word_use_reads_singular(tmp_path):
    folder = board(tmp_path)
    put(folder / 'CLAUDE.md', 'VFX budget is tight.\n')
    assert plan(tmp_path, sources=[VFX]).mentions == ['VFX: 1 plain-word use in 1 file left as is']


def test_decision_notes_mentions_only(tmp_path):
    folder = board(tmp_path)
    put(folder / 'docs' / 'knowledge' / 'decisions' / 'audio.md', '# Audio\n- Mixing -> SFX\nNo party.\n')
    result = plan(tmp_path)
    assert result.changes == []
    assert result.mentions == ['mention, left as is: docs/knowledge/decisions/audio.md:2']


@pytest.mark.skipif(hasattr(os, 'geteuid') and os.geteuid() == 0, reason='root writes read-only files')
def test_read_only_file_refused(tmp_path):
    folder = board(tmp_path)
    path = put(folder / 'CLAUDE.md', '- Mixing -> SFX\n')
    os.chmod(path, stat.S_IREAD)
    try:
        result = plan(tmp_path)
    finally:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    assert result.refusals == [f'{path.as_posix()} is read-only: make it writable, then run it again.']


def test_new_name_must_pass_as_a_space_member(tmp_path):
    board(tmp_path)
    result = plan(tmp_path, new='a;b')
    assert result.refusals == [f'A session name is 1-{sessions.SPACE_MEMBER_MAX} characters on one line, without ;: '
                               'rename that session first ("a;b").']
    assert result.changes == []


# -- prompts --------------------------------------------------------------------------------------

def test_notebook_prompt(tmp_path):
    folder = board(tmp_path)
    put(folder / '.claude' / 'session-roles' / '_coordinator.md',
        '# Notebook\nSFX waits on guns.\nNothing.\nVFX: lights next.\n')
    result = plan(tmp_path)
    assert result.prompts == ['coordinator: update these lines: .claude/session-roles/_coordinator.md lines 2, 4']
    assert result.changes == [] and result.mentions == []


def test_handoff_paths_by_id(tmp_path):
    board(tmp_path)
    note = put(tmp_path / 'config' / 'sinter' / 'handoffs' / 'sid-sfx-0' / 'handoff.md', 'Handoff.\n')
    assert plan(tmp_path).prompts == [f'handoff note of SFX: {note.as_posix()}']


def test_handoff_of_a_source_with_no_name_left_reads_a_neutral_label(tmp_path):
    """T5-m8: an untitled source keeps no name after the id-start filter: its prompt names it neutrally, never by an
    empty name nor its id's start."""
    board(tmp_path)
    note = put(tmp_path / 'config' / 'sinter' / 'handoffs' / 'sid-vfx' / 'handoff.md', 'Handoff.\n')
    assert plan(tmp_path, sources=[SourceNames((), ('sid-vfx',))]).prompts == [
        f'handoff note of an unnamed session: {note.as_posix()}']


def test_lone_cr_is_no_line_end(tmp_path):
    """T5-m7: only CRLF counts as a CRLF end; a lone CR inside a line is text: the file is rewritten, the CR kept."""
    folder = board(tmp_path)
    lf = put(folder / 'CLAUDE.md', '# Rules\nprogress\rbar\n- Mixing -> SFX\n')
    crlf_file = put(folder / '.claude' / 'rules' / 'style.md', 'Odd\r mark.\r\n- Mixing -> VFX\r\n')
    result = plan(tmp_path)
    assert result.refusals == []
    assert changed(result) == {lf: '# Rules\nprogress\rbar\n- Mixing -> effects\n',
                               crlf_file: 'Odd\r mark.\r\n- Mixing -> effects\r\n'}


# -- spaces ---------------------------------------------------------------------------------------

def test_former_line_round_trips_space_change_move_remove(tmp_path):
    game = Space('Game', 'the play itself.', ('effects',), (), ('SFX', 'VFX'))
    text = sessions.render_spaces([game])
    assert text.splitlines()[-1] == '  - former: SFX; VFX'
    assert sessions.parse_spaces(text).spaces == (game,) and sessions.parse_spaces(text).lost == ()
    with_spaces(tmp_path, game, Space('Tools', 'the workflow.', ('ships',)))
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path)}
    assert sessions.run_space(tmp_path, env, NOW, 'change', 'Game', 'the game.', 'Play', state_of=alive) == 0
    assert sessions.run_space(tmp_path, env, NOW, 'move', 'ships', to='Play', state_of=alive) == 0
    assert sessions.run_space(tmp_path, env, NOW, 'remove', 'Tools', state_of=alive) == 0
    assert sessions.project_spaces(project(tmp_path)).spaces == (
        Space('Play', 'the game.', ('effects', 'ships'), (), ('SFX', 'VFX')),)


def test_space_remove_names_the_former_names_it_drops(tmp_path, capsys):
    with_spaces(tmp_path, Space('Game', 'the play itself.', ('effects',), (), ('SFX', 'VFX')),
                Space('Tools', 'the workflow.', ('ships',)))
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path)}
    capsys.readouterr()
    assert sessions.run_space(tmp_path, env, NOW, 'remove', 'Game', state_of=alive) == 0
    lines = [line for line in capsys.readouterr().out.splitlines() if not line.startswith('Spaces written')]
    assert lines == ['Its sessions are in no space now: effects.', 'Its former names are dropped: SFX; VFX.']


def test_space_remove_with_former_names_and_no_sessions_names_only_them(tmp_path, capsys):
    """T4-m1: a space holding former names and no session: the removal's only line drops them."""
    with_spaces(tmp_path, Space('Game', 'the play itself.', (), (), ('SFX', 'VFX')),
                Space('Tools', 'the workflow.', ('ships',)))
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path)}
    capsys.readouterr()
    assert sessions.run_space(tmp_path, env, NOW, 'remove', 'Game', state_of=alive) == 0
    lines = [line for line in capsys.readouterr().out.splitlines() if not line.startswith('Spaces written')]
    assert lines == ['Its former names are dropped: SFX; VFX.']
    assert sessions.project_spaces(project(tmp_path)).spaces == (Space('Tools', 'the workflow.', ('ships',)),)


def test_space_flag_wins_over_the_targets_own_space(tmp_path):
    board(tmp_path, GAME, AUDIO, VISUAL)  # the target, guns, is in Game
    result = plan(tmp_path, space='Audio')
    assert result.refusals == []
    assert spaces_after(result, tmp_path) == (
        Space('Game', GAME.purpose, ('ships',), GAME.folders),
        Space('Audio', AUDIO.purpose, ('effects',), (), ('guns', 'SFX', 'sound', 'VFX')),
        Space('Visual', VISUAL.purpose, ('lights',)))


def test_space_emptied_refused_and_space_flag_resolves(tmp_path):
    audio = Space('Audio', 'sound and music.', ('SFX',), ('Audio',))
    graphics = Space('Graphics', 'what is on screen.', ('VFX',), ('FX', 'Shaders'))
    board(tmp_path, audio, graphics)
    refused = plan(tmp_path, target='fresh')
    assert refused.refusals == [merge_files.SPACE_EMPTIED.format(space='Graphics', folders='FX, Shaders')]
    assert refused.refusals == ['space Graphics would keep folders FX, Shaders and no session: --space NAME or merge '
                                'the spaces first']
    chosen = plan(tmp_path, target='fresh', space='graphics')
    assert chosen.refusals == []
    assert spaces_after(chosen, tmp_path) == (
        Space('Audio', audio.purpose, (), ('Audio',)),
        Space('Graphics', graphics.purpose, ('effects',), graphics.folders, ('fresh', 'SFX', 'sound', 'VFX')))
    alone = plan(tmp_path, sources=[VFX], target='fresh')  # the first source's space, none emptied
    assert alone.refusals == []
    assert spaces_after(alone, tmp_path) == (
        audio, Space('Graphics', graphics.purpose, ('effects',), graphics.folders, ('fresh', 'VFX')))
    missing = plan(tmp_path, space='Sound')
    assert missing.refusals == ['There is no space called Sound: the spaces are Audio, Graphics.']


def test_unparseable_spaces_refused(tmp_path):
    board(tmp_path, AUDIO)
    path = agreement(tmp_path)
    put(path, path.read_bytes().decode('utf-8').replace('  - sessions: SFX\n', '  - sessions: SFX\nA loose note.\n'))
    result = plan(tmp_path)
    assert result.refusals == [f'{path.as_posix()}: its ## Spaces section has lines a write would drop '
                               '("A loose note."): fix them by hand, then run it again.']
    assert result.changes == []


def test_a_name_that_is_a_roles_too_stays_in_spaces_and_rule_files(tmp_path):
    """There it means the role: rewritten or moved, the role's holder falls out of its space and its lines route
    elsewhere. Each place says so in one line for the name; as the merged chat's own name it stands once."""
    folder = board(tmp_path, GAME, AUDIO, VISUAL)
    rules = '- Mixing -> SFX\n  SFX designs the mix.\n- Lights -> VFX\n'
    path = put(folder / 'CLAUDE.md', rules)

    def named_like_a_role(new, space=None):
        return merge_files.plan_files(folder, tmp_path / 'config', 'guns', [SFX, VFX], new, space, ['sfx'])
    result = named_like_a_role('effects')
    assert result.refusals == []
    assert changed(result)[path] == rules.replace('VFX', 'effects')
    game, audio, visual = spaces_after(result, tmp_path)
    assert (game.sessions, game.former) == (('effects', 'ships'), ('guns', 'sound', 'VFX'))
    assert (audio, visual.sessions) == (AUDIO, ('lights',))
    assert result.kept == ["SFX stays, it is a role's name: CLAUDE.md:1, CLAUDE.md:2, space Audio, "
                           'not a former name of space Game']
    assert not any('SFX' in line or 'CLAUDE.md:1' in line for line in result.mentions)
    taken = named_like_a_role('SFX')
    assert [space.sessions for space in spaces_after(taken, tmp_path)] == [('ships',), ('SFX',), ('lights',)]
    assert taken.kept == ["SFX stays, it is a role's name: space Audio"]
    assert named_like_a_role('SFX', space='Game').refusals == [
        "SFX is a role's name and stays in space Audio: choose that space, or another name for the merged chat"]


# -- mentions after a merge -----------------------------------------------------------------------

def test_scan_mentions(tmp_path):
    part = '## This project\n\n- Mixing -> SFX\n- Lights -> effects\n'
    folder = board(tmp_path, Space('Game', 'the play.', ('effects',), (), ('SFX', 'VFX')), part=part)
    put(folder / 'CLAUDE.md', 'Ask the vfx session.\n```\nsessions.py queue SFX\n```\n')
    put(folder / 'docs' / 'knowledge' / 'decisions' / 'a.md', 'SFX stays.\n')
    line = agreement(tmp_path).read_bytes().decode('utf-8').split('\n').index('- Mixing -> SFX') + 1
    assert merge_files.scan_mentions(folder, ['SFX', 'VFX']) == [
        'mention, left as is: CLAUDE.md:1', 'mention, left as is: CLAUDE.md:3',
        f'mention, left as is: .claude/rules/sessions.md:{line}',
        'SFX: 1 plain-word use in 1 file left as is']  # decisions/a.md:1, prose; CLAUDE.md:3, fenced code: listed
