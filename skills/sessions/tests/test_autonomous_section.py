"""Tests for the CLAUDE.md section `mode` writes and removes (j68 T2, spec 2026-11-10 D2): bytes outside the section,
the BOM, line endings and the final newline kept; an edited section is never overwritten or removed unasked; the
integrity label on `mode` and the board header."""
import os

import pytest

import sessions
import sessions_autonomous as auto
import sessions_files
import sessions_store as store
from helpers import NOW, SID_C, START, cli, coordinated, coordinator_file, crew, git_project, me, project

HEADING = '## Decisions: autonomous project'
TEMPLATE = f'{HEADING}\n\n- One rule.\n\n### Sub\n\n- Another rule.\n'
BOM = b'\xef\xbb\xbf'


def section_bytes(ending=b'\n'):
    return TEMPLATE.encode('utf-8').replace(b'\n', ending)


def test_crlf_file_gets_the_section_at_its_end_and_loses_it_whole(tmp_path):
    path = tmp_path / 'CLAUDE.md'
    original = b'# Project\r\n\r\nBefore.\r\n\r\n## Other\r\n\r\nAfter.\r\n'
    path.write_bytes(original)
    assert auto.write_section(path, TEMPLATE) == 'written'
    assert path.read_bytes() == original + b'\r\n' + section_bytes(b'\r\n')
    assert auto.section_state(path, TEMPLATE) == 'same'
    assert auto.remove_section(path, TEMPLATE) == 'removed'
    assert path.read_bytes() == original


def test_bom_is_kept_and_the_section_ends_with_the_files_line_ending(tmp_path):
    path = tmp_path / 'CLAUDE.md'
    original = BOM + b'# Project\n'
    path.write_bytes(original)
    assert auto.write_section(path, TEMPLATE) == 'written'
    written = path.read_bytes()
    assert written.startswith(BOM + b'# Project\n\n' + HEADING.encode()) and written.endswith(b'- Another rule.\n')
    assert auto.remove_section(path, TEMPLATE) == 'removed'
    assert path.read_bytes() == original


def test_removal_at_eof_restores_a_missing_final_newline(tmp_path):
    path = tmp_path / 'CLAUDE.md'
    original = b'# Project\r\nLast line, no newline.'
    path.write_bytes(original)
    auto.write_section(path, TEMPLATE)
    assert path.read_bytes() == original + b'\r\n' + section_bytes(b'\r\n')
    assert auto.remove_section(path, TEMPLATE) == 'removed'
    assert path.read_bytes() == original


def test_a_section_in_the_middle_runs_to_the_next_heading_with_its_subheadings(tmp_path):
    path = tmp_path / 'CLAUDE.md'
    before, after = b'# Project\n\nIntro.\n', b'\n## Other\n\nKept.\n'
    path.write_bytes(before + b'\n' + section_bytes() + after)
    assert auto.section_state(path, TEMPLATE) == 'same'
    assert auto.remove_section(path, TEMPLATE) == 'removed'
    assert path.read_bytes() == before + after


def test_a_section_with_no_blank_line_before_it_keeps_the_line_above_whole(tmp_path):
    path = tmp_path / 'CLAUDE.md'
    path.write_bytes(b'Intro.\n' + section_bytes() + b'# Next\n')
    assert auto.remove_section(path, TEMPLATE) == 'removed'
    assert path.read_bytes() == b'Intro.\n# Next\n'


def test_a_text_after_the_section_under_a_sub_heading_is_part_of_it(tmp_path):
    path = tmp_path / 'CLAUDE.md'
    path.write_bytes(section_bytes() + b'### Extra\n\nAdded by hand.\n')
    assert auto.section_state(path, TEMPLATE) == 'edited'


def test_a_crlf_section_reads_same_despite_trailing_spaces(tmp_path):
    path = tmp_path / 'CLAUDE.md'
    path.write_bytes(b'# P\r\n\r\n' + section_bytes(b'\r\n').replace(b'One rule.', b'One rule.   '))
    assert auto.section_state(path, TEMPLATE) == 'same'


def test_no_file_is_created_holding_the_section_alone(tmp_path):
    path = tmp_path / 'CLAUDE.md'
    assert auto.section_state(path, TEMPLATE) == 'missing'
    assert auto.write_section(path, TEMPLATE) == 'written'
    assert path.read_bytes() == section_bytes()
    assert auto.remove_section(path, TEMPLATE) == 'removed'
    assert not path.exists()
    assert auto.remove_section(path, TEMPLATE) == 'absent'


def test_a_file_without_the_section_reads_missing_and_removal_leaves_it(tmp_path):
    path = tmp_path / 'CLAUDE.md'
    path.write_bytes(b'# P\n')
    assert auto.section_state(path, TEMPLATE) == 'missing'
    assert auto.remove_section(path, TEMPLATE) == 'absent'
    assert path.read_bytes() == b'# P\n'


def test_writing_over_the_same_section_changes_nothing(tmp_path):
    path = tmp_path / 'CLAUDE.md'
    auto.write_section(path, TEMPLATE)
    first = path.read_bytes()
    assert auto.write_section(path, TEMPLATE) == 'written'
    assert path.read_bytes() == first


def edited(tmp_path):
    path = tmp_path / 'CLAUDE.md'
    path.write_bytes(b'# P\n\n' + section_bytes().replace(b'One rule.', b'My own rule.') + b'\n## Other\n')
    return path


def test_an_edited_section_is_refused_unless_rewritten_and_never_removed(tmp_path):
    path = edited(tmp_path)
    original = path.read_bytes()
    assert auto.section_state(path, TEMPLATE) == 'edited'
    assert auto.write_section(path, TEMPLATE) == 'refused-edited'
    assert path.read_bytes() == original
    assert auto.remove_section(path, TEMPLATE) == 'edited-kept'
    assert path.read_bytes() == original
    assert auto.write_section(path, TEMPLATE, rewrite=True) == 'replaced'
    assert path.read_bytes() == b'# P\n\n' + section_bytes() + b'\n## Other\n'
    assert auto.section_state(path, TEMPLATE) == 'same'


def test_a_change_between_read_and_write_is_refused_and_the_file_untouched(tmp_path):
    path = tmp_path / 'CLAUDE.md'
    path.write_bytes(b'# P\n')

    def someone_writes():
        path.write_bytes(b'# Changed\n')
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))

    with pytest.raises(sessions.Refusal, match='CLAUDE.md changed under me: run again'):
        auto.write_section(path, TEMPLATE, before_write=someone_writes)
    assert path.read_bytes() == b'# Changed\n'
    auto.write_section(path, TEMPLATE)
    with pytest.raises(sessions.Refusal, match='CLAUDE.md changed under me: run again'):
        auto.remove_section(path, TEMPLATE, before_write=someone_writes)
    assert path.read_bytes() == b'# Changed\n'


def test_a_file_appearing_between_read_and_write_is_refused(tmp_path):
    path = tmp_path / 'CLAUDE.md'
    with pytest.raises(sessions.Refusal, match='CLAUDE.md changed under me: run again'):
        auto.write_section(path, TEMPLATE, before_write=lambda: path.write_bytes(b'# New\n'))
    assert path.read_bytes() == b'# New\n'


# -- through `mode` and the board -----------------------------------------------------------------------


@pytest.fixture
def here(tmp_path, monkeypatch):
    folder = git_project(tmp_path, monkeypatch)
    return tmp_path, folder


def setting(folder, key):
    with sessions_files._reading(folder) as conn:
        return store.get_setting(conn, key) if conn is not None else None


def test_mode_writes_the_shipped_template_and_attended_removes_it(here, capsys):
    root, folder = here
    original = b'# Acme\r\n\r\nRules.\r\n'
    (folder / 'CLAUDE.md').write_bytes(original)
    assert cli(root, 'mode', 'autonomous') == 0
    assert capsys.readouterr().out == 'mode: autonomous\n'
    text = (folder / 'CLAUDE.md').read_bytes()
    assert HEADING.encode() in text and b'\n' not in text.replace(b'\r\n', b'')
    assert auto.section_state(folder / 'CLAUDE.md', auto.template_text()) == 'same'
    assert cli(root, 'mode', 'attended') == 0
    assert capsys.readouterr().out == 'mode: attended\n'
    assert (folder / 'CLAUDE.md').read_bytes() == original


def test_shipped_template_starts_with_the_heading_and_names_no_person():
    text = auto.template_text()
    assert text.splitlines()[0] == HEADING and 'the user' in text


def test_mode_over_an_edited_section_refuses_without_rewrite(here, capsys):
    root, folder = here
    path = edited(folder)
    original = path.read_bytes()
    assert cli(root, 'mode', 'autonomous') == 2
    assert capsys.readouterr().out == 'edited by hand: run with --rewrite to replace it\n'
    assert path.read_bytes() == original and setting(folder, 'mode') is None
    assert cli(root, 'mode', 'autonomous', '--rewrite') == 0
    assert capsys.readouterr().out == 'mode: autonomous\n'
    assert auto.section_state(path, auto.template_text()) == 'same'


def test_attended_keeps_an_edited_section_and_still_switches(here, capsys):
    root, folder = here
    assert cli(root, 'mode', 'autonomous') == 0
    path = folder / 'CLAUDE.md'
    path.write_bytes(path.read_bytes() + b'One more line by hand.\n')
    edited_bytes = path.read_bytes()
    capsys.readouterr()
    assert cli(root, 'mode', 'attended') == 0
    assert capsys.readouterr().out == 'edited by hand: remove it yourself\nmode: attended\n'
    assert path.read_bytes() == edited_bytes and setting(folder, 'mode') == 'attended'


def test_mode_shows_the_integrity_label(here, capsys):
    root, folder = here
    assert auto.mode_label(folder) == 'attended'
    assert cli(root, 'mode', 'autonomous') == 0
    assert auto.mode_label(folder) == 'autonomous'
    path = folder / 'CLAUDE.md'
    path.write_bytes(path.read_bytes().replace(b'the user', b'nobody', 1))
    assert auto.mode_label(folder) == 'autonomous (section edited)'
    path.unlink()
    assert auto.mode_label(folder) == 'autonomous (section missing)'
    capsys.readouterr()
    assert cli(root, 'mode', **me(root)) == 0
    assert capsys.readouterr().out == 'mode: autonomous (section missing)\n'


def board(root):
    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, lambda p, s: sessions.State.RUNNING, caller=caller)
    return sessions.format_board(root, caller, directory, sessions.load_session_files(caller.root), NOW,
                                 lambda p, s: sessions.State.RUNNING)


def coordinated_crew(root, auto_day):
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102,
                     day={'id': '2026-10-06T19:12:00Z', 'closed': None, 'mode': 'auto' if auto_day else 'normal',
                          'atOnce': 3, 'total': 20})


def set_mode(folder, value):
    with sessions_files._writing(folder) as conn:
        store.set_setting(conn, 'mode', value)


def test_the_board_header_shows_the_mode_and_the_day_only_when_autonomous(tmp_path, monkeypatch):
    coordinated_crew(tmp_path, auto_day=True)
    folder = git_project(tmp_path, monkeypatch)
    assert 'mode: ' not in board(tmp_path)
    set_mode(folder, 'autonomous')
    assert board(tmp_path).splitlines()[1] == 'mode: autonomous (section missing) (no push scan) · day: auto'
    auto.write_section(folder / 'CLAUDE.md', auto.template_text())
    assert board(tmp_path).splitlines()[1] == 'mode: autonomous (no push scan) · day: auto'
    auto.install_hook(folder)
    assert board(tmp_path).splitlines()[1] == 'mode: autonomous · day: auto'


def test_the_board_header_says_normal_for_a_normal_day(tmp_path):
    coordinated_crew(tmp_path, auto_day=False)
    folder = project(tmp_path)
    set_mode(folder, 'autonomous')
    text = board(tmp_path)
    assert text.splitlines()[1] == 'mode: autonomous (section missing) (no push scan) · day: normal'
    assert ', normal day, ' in text and 'normal mode' not in text


def test_the_days_own_text_says_day_not_mode():
    day = sessions.Day(id='2026-10-06T19:12:00Z', closed='', auto=True, at_once=2, total=12)
    assert sessions._day_text(day) == 'auto day, 2 working at once, at most 12 tasks'
