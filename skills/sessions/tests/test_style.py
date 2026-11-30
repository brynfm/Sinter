"""Tests for check's split-board lines (j226, work styles 4): a repository under a workspace keeping its own
agreement, and a session whose board sits inside a workspace. Temp folders only; the walk stops at the temp root."""
import subprocess

from sessions_style import split_board_checks, unset_checks

MARK = '<!-- /sessions agreement for: Robin -->\n'
WORKSPACE = MARK + 'Style: workspace\n# Working with the other sessions\n'
PER_PROJECT = MARK + '# Working with the other sessions\n'


def repo(folder):
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(['git', 'init', '-q', str(folder)], check=True, capture_output=True)
    return folder


def agreement(folder, text):
    path = folder / '.claude' / 'rules' / 'sessions.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return text


def test_a_workspace_names_each_inner_repository_keeping_its_own_agreement(tmp_path):
    space = repo(tmp_path / 'space')
    text = agreement(space, WORKSPACE)
    agreement(repo(space / 'alpha'), PER_PROJECT)
    repo(space / 'tools' / 'beta')
    assert split_board_checks(space, text, stop=tmp_path) == [
        (False, f'alpha keeps its own sessions agreement: sessions started there get a separate board. Open '
                f'sessions in {space.as_posix()} instead; once its jobs are moved or closed, remove '
                'alpha/.claude/rules/sessions.md.')]


def test_a_workspace_whose_repositories_keep_no_agreement_gets_no_line(tmp_path):
    space = repo(tmp_path / 'space')
    text = agreement(space, WORKSPACE)
    repo(space / 'alpha')
    repo(space / 'beta')
    assert split_board_checks(space, text, stop=tmp_path) == []


def test_a_per_project_board_with_an_inner_agreement_gets_no_line(tmp_path):
    folder = repo(tmp_path / 'project')
    text = agreement(folder, PER_PROJECT)
    agreement(repo(folder / 'alpha'), PER_PROJECT)
    assert split_board_checks(folder, text, stop=tmp_path) == []


def test_a_session_in_a_workspaces_repository_is_told_to_open_the_workspace(tmp_path):
    space = tmp_path / 'space'
    space.mkdir()
    agreement(space, WORKSPACE)
    inner = repo(space / 'alpha')
    text = agreement(inner, PER_PROJECT)
    assert split_board_checks(inner, text, stop=tmp_path) == [
        (False, f'this session\'s board is {inner.as_posix()}, inside the workspace {space.as_posix()}: open the '
                f'session in {space.as_posix()} to share its board.')]


def test_an_unset_repository_in_a_workspace_is_told_the_workspace_and_not_setup(tmp_path):  # j226 review I1
    space = tmp_path / 'space'
    space.mkdir()
    agreement(space, WORKSPACE)
    inner = repo(space / 'alpha')
    assert unset_checks(inner, stop=tmp_path) == [
        (False, f'this session is in {inner.as_posix()}, a repository inside the workspace {space.as_posix()}: '
                f'open the session in {space.as_posix()} to share its board.'),
        (True, f'project {inner.as_posix()} is not set up')]


def test_an_unset_folder_with_no_workspace_above_is_only_not_set_up(tmp_path):
    inner = repo(tmp_path / 'loose' / 'alpha')
    assert unset_checks(inner, stop=tmp_path) == [(True, f'project {inner.as_posix()} is not set up (/sessions setup)')]


def test_a_session_under_a_per_project_parent_gets_no_line(tmp_path):
    outer = repo(tmp_path / 'outer')
    agreement(outer, PER_PROJECT)
    inner = repo(outer / 'alpha')
    assert split_board_checks(inner, agreement(inner, PER_PROJECT), stop=tmp_path) == []


def test_a_session_with_no_parent_agreement_gets_no_line(tmp_path):
    inner = repo(tmp_path / 'loose' / 'alpha')
    assert split_board_checks(inner, agreement(inner, PER_PROJECT), stop=tmp_path) == []


def test_the_walk_stops_at_the_stop_folder_and_never_reads_it(tmp_path):
    agreement(tmp_path, WORKSPACE)  # the stop folder (the home folder in use) is never a workspace parent
    inner = repo(tmp_path / 'alpha')
    assert split_board_checks(inner, agreement(inner, PER_PROJECT), stop=tmp_path) == []


def test_a_workspace_parent_too_deep_to_reach_the_repository_gets_no_line(tmp_path, monkeypatch):
    import sessions_spaces
    monkeypatch.setattr(sessions_spaces, 'SURVEY_DEPTH', 1)
    space = tmp_path / 'space'
    space.mkdir()
    agreement(space, WORKSPACE)
    inner = repo(space / 'group' / 'alpha')
    assert split_board_checks(inner, agreement(inner, PER_PROJECT), stop=tmp_path) == []


def test_an_unset_repository_under_a_board_with_no_style_line_is_told_the_board(tmp_path):  # j229
    outer = tmp_path / 'outer'
    outer.mkdir()
    agreement(outer, PER_PROJECT)
    inner = repo(outer / 'alpha')
    assert unset_checks(inner, stop=tmp_path) == [
        (False, f'this session is in {inner.as_posix()}, a repository inside the board {outer.as_posix()}: '
                f'open the session in {outer.as_posix()} to share its board.'),
        (True, f'project {inner.as_posix()} is not set up')]


def test_board_above_finds_any_style_and_stops_below_the_stop_folder(tmp_path):
    from sessions_style import board_above
    outer = tmp_path / 'outer'
    outer.mkdir()
    agreement(outer, PER_PROJECT)
    inner = repo(outer / 'alpha')
    assert board_above(inner, stop=tmp_path) == outer
    assert board_above(inner, stop=outer) is None
    assert board_above(repo(tmp_path / 'loose' / 'beta'), stop=tmp_path) is None
