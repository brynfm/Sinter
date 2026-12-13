"""Tests for `ready` (j387 R5): is this project's full setup in place, and `register --role` (R12)."""
import json
import subprocess

import pytest

import sessions
import sessions_directory
import sessions_state_dir
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, coordinated, coordinator_file, project, put_file,
                     read_file, register_env, write_record)
from sessions import State

SID_E = '9b1c2d3e-4f50-4a6b-8c7d-0e1f2a3b4c5d'
SID_F = '1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5e'


def running(pid, start):
    return State.RUNNING


def ready(root, capsys, as_json=True, env=None, state_of=running):
    """`ready` from the project folder, run without a session (no CLAUDE_PID, no session id)."""
    capsys.readouterr()
    code = sessions.run_ready(root, env or {'CLAUDE_CONFIG_DIR': str(root)}, as_json, state_of=state_of)
    out = capsys.readouterr().out
    return code, (json.loads(out) if as_json else out)


def page(folder):
    path = folder / '.claude' / 'session-roles' / 'dashboard' / 'index.html'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('<html></html>', encoding='utf-8')
    return path


def full_team(root):
    """Acme with its coordinator running (process 100) and every core role a tagged or suffix-named session."""
    folder = project(root)
    coordinated(root)
    write_record(root, 100, SID_A)
    coordinator_file(root, SID_A, 100, START + 100)
    put_file(root, SID_A, 'Coordinator: paces the others.', name='acme coordinator', role='coordinator')
    put_file(root, SID_B, 'Plans the work.', name='acme pm')
    put_file(root, SID_C, 'Runs the tests.', name='Checks', role='tests')
    put_file(root, SID_D, 'Security review.', name='acme security')
    put_file(root, SID_E, 'Backups.', name='acme backup')
    page(folder)
    return folder


def declined(folder, line):
    agreement = folder / '.claude' / 'rules' / 'sessions.md'
    agreement.write_text(agreement.read_text(encoding='utf-8') + f'\n## This project\n\n{line}\n', encoding='utf-8')


def test_a_full_team_is_ready(tmp_path, capsys):
    full_team(tmp_path)
    code, got = ready(tmp_path, capsys)
    assert code == 0
    assert list(got) == ['coordinator', 'page', 'roles', 'fixes']
    assert got == {'coordinator': 'running', 'page': 'present',
                   'roles': {name: 'registered' for name in ('coordinator', 'pm', 'tests', 'security', 'backup')},
                   'fixes': []}


def test_staged_coordinator_and_page_still_required(tmp_path, capsys):
    folder = project(tmp_path)
    coordinated(tmp_path)
    declined(folder, sessions.STAGED_PLAN)
    code, got = ready(tmp_path, capsys)
    assert code == 1 and got['coordinator'] == got['page'] == 'missing'
    assert got['fixes'] == [sessions.FIX_COORDINATOR, sessions.FIX_PAGE]
    assert sessions.session_candidates(folder) == 1
    page(folder)
    write_record(tmp_path, 100, SID_A)
    coordinator_file(tmp_path, SID_A, 100, START + 100)
    code, got = ready(tmp_path, capsys, state_of=lambda *_: State.GONE)
    assert code == 1 and got['coordinator'] == 'not running' and got['fixes'] == [sessions.FIX_COORDINATOR]
    code, got = ready(tmp_path, capsys)
    assert code == 0 and got == {'coordinator': 'running', 'page': 'present', 'fixes': [],
                                'roles': {'coordinator': 'registered', 'tests': 'planned', 'security': 'planned',
                                          'backup': 'planned', 'pm': 'optional'}}
    code, text = ready(tmp_path, capsys, as_json=False)
    assert code == 0 and 'role pm: optional' in text and 'role tests: planned' in text
    assert 'full setup' not in text and sessions.session_candidates(folder) == 0


def test_staged_decline_does_not_replace_a_running_coordinator(tmp_path, capsys):
    folder = project(tmp_path)
    coordinated(tmp_path)
    declined(folder, sessions.STAGED_PLAN + '\n\nDeclined roles: coordinator')
    page(folder)
    code, got = ready(tmp_path, capsys)
    assert code == 1 and got['coordinator'] == 'declined'
    assert got['roles']['coordinator'] == 'declined' and got['roles']['security'] == 'planned'
    assert len(got['fixes']) == 1 and 'Review the decline with the user' in got['fixes'][0]
    code, text = ready(tmp_path, capsys, as_json=False)
    assert code == 1 and 'FAIL  coordinator: declined' in text


def test_staged_unreadable_records_still_fail(tmp_path, capsys, monkeypatch):
    folder = project(tmp_path)
    coordinated(tmp_path)
    declined(folder, sessions.STAGED_PLAN)
    coordinator_file(tmp_path, SID_A, 100, START + 100)

    def unreadable(root, stamp):
        raise sessions.RecordsUnavailable('unavailable')

    monkeypatch.setattr(sessions_directory, 'load_records', unreadable)
    code, got = ready(tmp_path, capsys)
    assert code == 1 and got['coordinator'] == 'unknown'
    assert got['fixes'] == ['sessions.py ready', 'sessions.py board --publish']


def test_staged_existing_records_win(tmp_path, capsys):
    folder = project(tmp_path)
    coordinated(tmp_path)
    declined(folder, sessions.STAGED_PLAN + '\n\nDeclined roles: security')
    put_file(tmp_path, SID_B, 'Checks.', name='acme tests')
    put_file(tmp_path, SID_C, 'Plans.', name='Scope', role='pm')
    _, got = ready(tmp_path, capsys)
    assert got['roles'] == {'coordinator': 'missing', 'pm': 'registered', 'tests': 'registered',
                            'security': 'declined', 'backup': 'planned'}


def test_staged_lookalikes_never_suppress_missing_roles(tmp_path, capsys):
    plan = sessions.STAGED_PLAN
    folder = project(tmp_path)
    for part in ('Role plan: staged-v1', plan.replace('v1', 'v2'), 'Example:\n\n' + plan, plan + '\n\n' + plan,
                 plan + '\n\nRole plan: full', plan.replace('planned', 'deferred')):
        coordinated(tmp_path)
        declined(folder, part)
        code, got = ready(tmp_path, capsys)
        assert code == 1 and set(got['roles'].values()) == {'missing'}
        assert sessions.session_candidates(folder) == 5


def test_a_project_not_set_up_is_not_ready_and_says_how(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(project(tmp_path, 'Fresh', set_up=False))
    code, got = ready(tmp_path, capsys)
    assert code == 1
    assert got['coordinator'] == 'missing' and got['page'] == 'missing'
    assert set(got['roles'].values()) == {'missing'}
    assert got['fixes'][0].startswith('sessions.py setup')


def test_no_coordinator_section_points_to_setup_coordinator(tmp_path, capsys):
    full_team(tmp_path)
    agreement = project(tmp_path) / '.claude' / 'rules' / 'sessions.md'
    agreement.write_text('<!-- /sessions agreement for: Robin -->\n# Working with the other sessions\n',
                         encoding='utf-8')
    code, got = ready(tmp_path, capsys)
    assert code == 1 and got['coordinator'] == 'missing' and got['roles']['coordinator'] == 'missing'
    assert got['fixes'] == ['sessions.py setup --coordinator']


def test_a_coordinator_not_running_is_not_ready(tmp_path, capsys):
    full_team(tmp_path)
    code, got = ready(tmp_path, capsys, state_of=lambda pid, start: State.GONE)
    assert code == 1 and got['coordinator'] == 'not running' and got['roles']['coordinator'] == 'registered'
    assert got['fixes'] == ['sessions.py register --note "<what it handles>" --coordinator']


def test_a_missing_page_is_not_ready_and_the_fix_writes_it(tmp_path, capsys):
    folder = full_team(tmp_path)
    (folder / '.claude' / 'session-roles' / 'dashboard' / 'index.html').unlink()
    code, got = ready(tmp_path, capsys)
    assert code == 1 and got['page'] == 'missing'
    assert got['fixes'] == ['sessions.py board --publish']


def test_the_web_has_no_page_to_check(tmp_path, capsys):
    folder = full_team(tmp_path)
    (folder / '.claude' / 'session-roles' / 'dashboard' / 'index.html').unlink()
    code, got = ready(tmp_path, capsys, env={'CLAUDE_CONFIG_DIR': str(tmp_path), 'CLAUDE_CODE_REMOTE': 'true'})
    assert code == 0 and got['page'] == 'n/a'


def test_a_sandbox_that_cannot_write_the_page_has_none_to_check(tmp_path, capsys, monkeypatch):
    folder = full_team(tmp_path)
    (folder / '.claude' / 'session-roles' / 'dashboard' / 'index.html').unlink()
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path), 'SANDBOX_RUNTIME': '1'}
    assert ready(tmp_path, capsys, env=env)[1]['page'] == 'missing'  # writable: board --publish can write it
    monkeypatch.setattr(sessions_state_dir, '_writable', lambda path: False)
    code, got = ready(tmp_path, capsys, env=env)
    assert code == 0 and got['page'] == 'n/a'


def test_untagged_sessions_count_by_their_name_suffix_only(tmp_path, capsys):
    folder = project(tmp_path)
    coordinated(tmp_path)
    write_record(tmp_path, 100, SID_A)
    coordinator_file(tmp_path, SID_A, 100, START + 100)
    page(folder)
    put_file(tmp_path, SID_B, 'Plans.', name='Acme Project Manager')
    put_file(tmp_path, SID_C, 'Contests.', name='contests')  # no word boundary: not tests
    put_file(tmp_path, SID_D, 'UI.', name='acme backup', role='pm')  # tagged: its tag wins over its name
    put_file(tmp_path, SID_E, 'Sec.', name='sec-security')
    code, got = ready(tmp_path, capsys)
    assert code == 1
    assert got['roles'] == {'coordinator': 'registered', 'pm': 'registered', 'tests': 'missing',
                            'security': 'registered', 'backup': 'missing'}
    # final review I1: a role's fix is a sentence for that role's own session, never a command this reader runs
    assert got['fixes'] == ['open the tests session and register there with --role tests, or run sessions.py '
                            'decline tests',
                            'open the backup session and register there with --role backup, or run sessions.py '
                            'decline backup']


def test_declined_roles_are_shown_and_need_no_fix(tmp_path, capsys):
    folder = project(tmp_path)
    coordinated(tmp_path)
    write_record(tmp_path, 100, SID_A)
    coordinator_file(tmp_path, SID_A, 100, START + 100)
    page(folder)
    put_file(tmp_path, SID_B, 'Plans.', name='acme pm')
    put_file(tmp_path, SID_C, 'Tests.', name='acme tests')
    declined(folder, 'Declined roles: security (2026-12-08), backup (2026-12-09)')
    code, got = ready(tmp_path, capsys)
    assert code == 0 and got['fixes'] == []
    assert (got['roles']['security'], got['roles']['backup']) == ('declined', 'declined')


def test_a_declined_coordinator_is_not_a_failure(tmp_path, capsys):
    folder = project(tmp_path)
    page(folder)
    declined(folder, '- Declined roles: coordinator (2026-12-08), pm (2026-12-08), tests (2026-12-08), '
                     'security (2026-12-08), backup (2026-12-08)')
    code, got = ready(tmp_path, capsys)
    assert code == 0 and got['coordinator'] == 'declined' and set(got['roles'].values()) == {'declined'}


def test_the_text_form_gives_one_line_per_item_and_its_fix(tmp_path, capsys):
    folder = full_team(tmp_path)
    (folder / '.claude' / 'session-roles' / 'dashboard' / 'index.html').unlink()
    code, out = ready(tmp_path, capsys, as_json=False)
    lines = out.splitlines()
    assert code == 1
    assert lines[0] == 'ok    coordinator: running'
    board = (folder / '.claude' / 'session-roles' / 'dashboard' / 'index.html').as_posix()
    assert lines[1] == f'FAIL  page: missing ({board}); fix: sessions.py board --publish'
    assert 'ok    role tests: registered' in lines
    assert lines[-1] == 'Not ready: 1 item to fix.'
    page(folder)
    code, out = ready(tmp_path, capsys, as_json=False)
    assert code == 0 and out.splitlines()[-1] == 'Ready: the full setup is in place.'


def test_the_parser_takes_ready_and_register_role():
    parser = sessions.build_parser()
    assert parser.parse_args(['ready', '--json']).json
    assert parser.parse_args(['register', '--note', 'x', '--role', 'tests']).role == 'tests'
    with pytest.raises(SystemExit):
        parser.parse_args(['register', '--note', 'x', '--role', 'ui'])


def register(root, role, sid=SID_A, pid=100):
    return sessions.run_register(root, register_env(root, sid=sid, pid=pid), NOW, 'Runs the tests.', role=role,
                                 state_of=running)


def test_register_role_is_kept_in_the_database_across_later_writes(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A)
    assert register(tmp_path, 'tests') == 0
    assert read_file(tmp_path)['role'] == 'tests'
    assert register(tmp_path, None) == 0  # a later register without --role keeps the tag
    assert read_file(tmp_path)['role'] == 'tests'
    assert sessions.load_session_files(project(tmp_path))[SID_A].role == 'tests'


def test_register_role_coordinator_takes_the_coordinator_role(tmp_path, capsys):
    coordinated(tmp_path)
    write_record(tmp_path, 100, SID_A)
    assert register(tmp_path, 'coordinator') == 0
    assert sessions.load_coordinator(project(tmp_path)).holder == SID_A
    assert read_file(tmp_path)['role'] == 'coordinator'


def test_register_role_coordinator_refuses_where_register_coordinator_would(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A)
    assert register(tmp_path, 'coordinator') == 2
    assert 'agreement has no coordinator section' in capsys.readouterr().out


def test_the_coordinators_own_session_cannot_take_another_core_role(tmp_path, capsys):
    coordinated(tmp_path)  # final review I1: a coordinator running a role's fix retagged itself; ready went green
    write_record(tmp_path, 100, SID_A)
    write_record(tmp_path, 200, SID_B)
    assert register(tmp_path, 'coordinator') == 0
    capsys.readouterr()
    assert register(tmp_path, 'tests') == 2
    assert "this project's coordinator" in capsys.readouterr().out
    assert read_file(tmp_path)['role'] == 'coordinator'
    assert register(tmp_path, 'coordinator') == 0  # its own role again: allowed
    assert register(tmp_path, 'tests', sid=SID_B, pid=200) == 0  # another session takes tests
    assert read_file(tmp_path, SID_B)['role'] == 'tests'


def test_register_coordinator_with_another_role_refuses(tmp_path, capsys):
    coordinated(tmp_path)
    write_record(tmp_path, 100, SID_A)
    assert sessions.run_register(tmp_path, register_env(tmp_path, pid=100), NOW, 'Paces.', True, role='tests',
                                 state_of=running) == 2
    assert sessions.load_coordinator(project(tmp_path)) is None


def test_a_record_with_an_unknown_role_reads_as_untagged(tmp_path):
    put_file(tmp_path, SID_F, 'x', name='acme tests', role='wizard')
    assert sessions.load_session_files(project(tmp_path))[SID_F].role == ''


def test_from_a_repository_inside_a_workspace_ready_answers_for_the_workspace_board(tmp_path, capsys, monkeypatch):
    space = full_team(tmp_path)  # review 3a I1: the child repo has .git and no agreement; setup there is refused
    agreement = space / '.claude' / 'rules' / 'sessions.md'
    agreement.write_text(agreement.read_text(encoding='utf-8').replace('-->\n', '-->\nStyle: workspace\n', 1),
                         encoding='utf-8')
    inner = space / 'alpha'
    inner.mkdir()
    subprocess.run(['git', 'init', '-q', str(inner)], check=True, capture_output=True)
    monkeypatch.chdir(inner)
    code, got = ready(tmp_path, capsys)
    assert code == 0 and got['coordinator'] == 'running' and got['page'] == 'present'
    (space / '.claude' / 'session-roles' / 'dashboard' / 'index.html').unlink()
    code, got = ready(tmp_path, capsys)
    assert code == 1 and got['fixes'] == [f'in {space.as_posix()}: sessions.py board --publish']
    code, out = ready(tmp_path, capsys, as_json=False)
    assert out.splitlines()[0] == (f'ok    board: {space.as_posix()}, the board this repository is inside; '
                                   'run the fixes there')


def test_unreadable_records_make_the_coordinator_unknown_not_closed(tmp_path, capsys, monkeypatch):
    full_team(tmp_path)  # review 3a M3: register --coordinator would fail too; say why instead

    def unreadable(root, stamp):
        raise sessions.RecordsUnavailable('no records')
    monkeypatch.setattr(sessions_directory, 'load_records', unreadable)
    code, got = ready(tmp_path, capsys)
    assert code == 1 and got['coordinator'] == 'unknown'
    assert got['fixes'] == ['sessions.py ready']  # ledger R-m1: a command; the reason is in the text line
    code, out = ready(tmp_path, capsys, as_json=False)
    assert out.splitlines()[0] == ('FAIL  coordinator: unknown (the session records could not be read: run again in a '
                                   'moment); fix: sessions.py ready')


def test_the_text_form_names_no_page_path_where_there_is_no_board(tmp_path, capsys):
    folder = full_team(tmp_path)  # review 3a M2
    (folder / '.claude' / 'session-roles' / 'dashboard' / 'index.html').unlink()
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path), 'CLAUDE_CODE_REMOTE': 'true'}
    code, out = ready(tmp_path, capsys, as_json=False, env=env)
    assert code == 0 and out.splitlines()[1] == 'ok    page: n/a'


def test_a_declined_word_that_names_no_role_is_not_shown(tmp_path, capsys):
    folder = full_team(tmp_path)  # ledger R-m2: a hand-written `none` is no declined stack role
    declined(folder, 'Sessions: architect decides.\n\nDeclined roles: none, n/a, architect (2026-12-01)')
    code, got = ready(tmp_path, capsys)
    assert code == 0
    assert list(got['roles']) == ['coordinator', 'pm', 'tests', 'security', 'backup', 'architect']
