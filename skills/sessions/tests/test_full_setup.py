"""j387 Task 3b: a first setup writes the coordinator section by default (R1, R8), `setup --project-part` first fill on
an existing agreement (R10), `decline` (R11), the board page path printed by `register --coordinator` and
`board --publish` (R6)."""
import json
import os

import pytest

import sessions
import sessions_agreement
import sessions_decline
import sessions_publish as publish
from helpers import (NOW, SID_C, START, alive, cli, coordinated, coordinator_file, crew, fresh_repo, live_record, me,
                     project, register_env, setup)

TODAY = NOW.astimezone().strftime('%Y-%m-%d')  # decline dates by the local day


def agreement(folder):
    return (folder / '.claude' / 'rules' / 'sessions.md').read_text(encoding='utf-8')


def board_page(folder):
    return (folder / '.claude' / 'session-roles' / 'dashboard' / 'index.html').as_posix()


# -- setup: the coordinator section by default --------------------------------------------------------------------

def test_a_first_setup_writes_the_coordinator_section_by_default(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert cli(tmp_path, 'setup', '--user', 'Robin') == 0
    out = capsys.readouterr().out
    assert '## With a coordinator' in agreement(repo)
    assert 'with the coordinator section' in out
    assert out.rstrip().splitlines()[-1].startswith('Next: ') and 'register' in out.splitlines()[-1]
    assert '--coordinator' in out.rstrip().splitlines()[-1]


def test_no_coordinator_on_a_first_setup_writes_none(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--no-coordinator') == 0
    out = capsys.readouterr().out
    assert '## With a coordinator' not in agreement(repo)
    assert '--coordinator' not in out.rstrip().splitlines()[-1]


def test_no_coordinator_on_an_existing_agreement_keeps_its_meaning(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert cli(tmp_path, 'setup', '--user', 'Robin') == 0
    assert cli(tmp_path, 'setup', '--no-coordinator') == 0
    assert '## With a coordinator' not in agreement(repo)
    capsys.readouterr()
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--no-coordinator') == 2  # the user stays the agreement's
    assert "keep the agreement's user and project part" in capsys.readouterr().out


def test_no_coordinator_alone_on_a_folder_not_set_up_changes_nothing(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert cli(tmp_path, 'setup', '--no-coordinator') == 2
    assert 'nothing to change' in capsys.readouterr().out
    assert not (repo / '.claude').exists()


def test_the_dry_run_of_a_first_setup_shows_the_section(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--dry-run') == 0
    assert '## With a coordinator' in capsys.readouterr().out
    assert not (repo / '.claude').exists()


def test_the_test_helper_sets_up_without_a_coordinator_unless_asked(tmp_path, monkeypatch):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert setup(tmp_path, 'Robin') == 0
    assert '## With a coordinator' not in agreement(repo)


# -- setup --project-part: first fill (R10) -------------------------------------------------------------------------

def part_file(tmp_path, text='Done means the tests pass.'):
    path = tmp_path / 'part.md'
    path.write_text(text, encoding='utf-8')
    return path


@pytest.fixture
def fresh_folder(tmp_path, monkeypatch):
    folder = project(tmp_path, 'Orchard', set_up=False)
    monkeypatch.chdir(folder)
    monkeypatch.setattr(sessions.sessions_setup, 'keep_conversations', lambda *a, **kw: None)
    return folder


def test_staged_first_setup_and_first_fill(tmp_path, fresh_folder, capsys):
    args = ('setup', '--user', 'Robin', '--coordinator', '--staged-roles')
    assert cli(tmp_path, *args, '--dry-run') == 0
    assert 'Role plan: staged-v1' in capsys.readouterr().out
    assert not (fresh_folder / '.claude').exists()
    assert cli(tmp_path, *args) == 0
    assert not list((fresh_folder / sessions.FILES_DIR).iterdir())
    assert sessions.session_candidates(fresh_folder) == 1  # only the unregistered coordinator
    first = agreement(fresh_folder)
    assert '## With a coordinator' in first and '## This project\n\nRole plan: staged-v1\n' in first
    for phrase in ('before sensitive work', 'work worth protecting', 'first checkable result',
                   'optional', 'without waking everyone'):
        assert phrase in first
    assert not sessions_agreement.project_part_present(first)
    assert not sessions_decline.known_role(first, 'milestone')
    assert cli(tmp_path, 'decline', 'backup') == 0
    assert cli(tmp_path, 'setup', '--refresh') == 0
    before = agreement(fresh_folder)
    assert not sessions_agreement.project_part_present(before)
    for bad in ('Role plan: full', 'Declined roles: tests', '   ', '## This project\n \n'):
        assert cli(tmp_path, 'setup', '--project-part', str(part_file(tmp_path, bad))) == 2
        assert agreement(fresh_folder) == before
    fill = ('setup', '--project-part', str(part_file(tmp_path)))
    assert cli(tmp_path, *fill, '--dry-run') == 0 and agreement(fresh_folder) == before
    assert cli(tmp_path, *fill) == 0
    after = agreement(fresh_folder)
    assert sessions_agreement.project_part_present(after) and sessions_agreement.staged_roles(after)
    assert 'Done means the tests pass.' in after and 'Declined roles: backup' in after
    assert cli(tmp_path, *fill) == 2 and agreement(fresh_folder) == after


def test_staged_never_downgrades_existing_setup_or_state(tmp_path, fresh_folder):
    args = ('setup', '--user', 'Robin', '--coordinator')
    assert cli(tmp_path, *args, '--staged-roles', '--project-part', str(part_file(tmp_path))) == 2
    assert cli(tmp_path, *args, '--staged-roles', '--state-dir', 'other') == 2
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--no-coordinator', '--staged-roles') == 2
    assert not (fresh_folder / '.claude').exists()
    (fresh_folder / sessions.FILES_DIR).mkdir(parents=True)
    assert cli(tmp_path, *args, '--staged-roles') == 2
    assert cli(tmp_path, *args) == 0
    before = agreement(fresh_folder)
    assert sessions.session_candidates(fresh_folder) == 5
    assert cli(tmp_path, 'setup', '--coordinator', '--staged-roles') == 2
    assert cli(tmp_path, *args, '--staged-roles') == 2
    assert cli(tmp_path, 'setup', '--project-part', str(part_file(tmp_path, sessions_agreement.STAGED_PLAN))) == 2
    assert agreement(fresh_folder) == before and 'Role plan:' not in before


def test_interrupted_staged_setup_recovers_only_on_explicit_empty_retry(tmp_path, fresh_folder, monkeypatch):
    args = ('setup', '--user', 'Robin', '--coordinator', '--staged-roles')
    assert cli(tmp_path, *args, '--resume-staged') == 2
    with monkeypatch.context() as broken:
        def fail(*_):
            raise OSError('interrupted')
        broken.setattr(sessions.sessions_setup, 'write_atomic', fail)
        assert cli(tmp_path, *args) == 1
    assert not (fresh_folder / sessions.AGREEMENT).exists()
    state = fresh_folder / sessions.FILES_DIR
    assert state.is_dir() and not list(state.iterdir())
    assert cli(tmp_path, *args) == 2
    assert cli(tmp_path, *args, '--resume-staged', '--dry-run') == 0
    assert not (fresh_folder / sessions.AGREEMENT).exists()
    assert cli(tmp_path, *args, '--resume-staged') == 0
    assert sessions_agreement.staged_roles(agreement(fresh_folder)) and not list(state.iterdir())
    assert cli(tmp_path, *args, '--resume-staged') == 2


def test_staged_recovery_refuses_unrelated_nonempty_state(tmp_path, fresh_folder):
    args = ('setup', '--user', 'Robin', '--coordinator')
    state = fresh_folder / sessions.FILES_DIR
    state.mkdir(parents=True)
    (state / 'existing').write_bytes(b'preserve')
    assert cli(tmp_path, *args, '--resume-staged') == 2
    assert cli(tmp_path, *args, '--staged-roles', '--resume-staged') == 2
    assert (state / 'existing').read_bytes() == b'preserve'
    assert not (fresh_folder / sessions.AGREEMENT).exists()


def test_staged_needs_exact_opt_in(tmp_path, fresh_folder):
    args = ('setup', '--user', 'Robin')
    with pytest.raises(SystemExit) as error:
        cli(tmp_path, *args, '--coordinator', '--staged')
    assert error.value.code == 2
    assert cli(tmp_path, *args, '--staged-roles') == 2
    assert cli(tmp_path, *args, '--project-part', str(part_file(tmp_path, sessions_agreement.STAGED_PLAN))) == 2
    assert not (fresh_folder / '.claude').exists()


def test_project_part_first_fill_on_an_agreement_without_one(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert cli(tmp_path, 'setup', '--user', 'Robin') == 0
    before = agreement(repo)
    capsys.readouterr()
    assert cli(tmp_path, 'setup', '--project-part', str(part_file(tmp_path)), '--dry-run') == 0
    assert agreement(repo) == before
    assert cli(tmp_path, 'setup', '--project-part', str(part_file(tmp_path))) == 0
    text = agreement(repo)
    assert text == before + '\n## This project\n\nDone means the tests pass.\n'
    assert 'project part' in capsys.readouterr().out


def test_project_part_first_fill_keeps_a_declined_line(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert cli(tmp_path, 'setup', '--user', 'Robin') == 0
    assert cli(tmp_path, 'decline', 'backup') == 0
    assert cli(tmp_path, 'setup', '--project-part', str(part_file(tmp_path))) == 0
    text = agreement(repo)
    assert text.endswith(f'## This project\n\nDone means the tests pass.\n\nDeclined roles: backup ({TODAY})\n')


def test_project_part_on_an_agreement_with_one_is_refused_as_today(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--project-part', str(part_file(tmp_path, 'First.'))) == 0
    before = agreement(repo)
    capsys.readouterr()
    assert cli(tmp_path, 'setup', '--project-part', str(part_file(tmp_path, 'Second.'))) == 2
    assert 'exists already' in capsys.readouterr().out
    assert agreement(repo) == before


def test_project_part_with_a_user_on_an_existing_agreement_is_refused(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert cli(tmp_path, 'setup', '--user', 'Robin') == 0
    before = agreement(repo)
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--project-part', str(part_file(tmp_path))) == 2
    assert agreement(repo) == before


# -- decline (R11) ---------------------------------------------------------------------------------------------------

def test_decline_writes_one_line_in_the_project_part_and_ready_reads_it(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--project-part', str(part_file(tmp_path))) == 0
    assert cli(tmp_path, 'decline', 'security') == 0
    assert cli(tmp_path, 'decline', 'backup') == 0
    text = agreement(repo)
    assert text.endswith(f'## This project\n\nDone means the tests pass.\n\n'
                         f'Declined roles: security ({TODAY}), backup ({TODAY})\n')
    assert text.count('Declined roles:') == 1
    assert sessions.declined_roles(text) == {'security', 'backup'}
    capsys.readouterr()
    assert cli(tmp_path, 'ready', '--json') == 1
    assert '"security": "declined"' in capsys.readouterr().out


def test_decline_without_a_project_part_makes_one(tmp_path, monkeypatch):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert cli(tmp_path, 'setup', '--user', 'Robin') == 0
    assert cli(tmp_path, 'decline', 'pm') == 0
    assert agreement(repo).endswith(f'\n## This project\n\nDeclined roles: pm ({TODAY})\n')


def test_decline_twice_keeps_one_entry_and_undo_takes_it_back(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--project-part', str(part_file(tmp_path))) == 0
    assert cli(tmp_path, 'decline', 'tests') == 0
    assert cli(tmp_path, 'decline', 'tests') == 0
    assert 'already declined' in capsys.readouterr().out
    assert agreement(repo).count('tests (') == 1
    assert cli(tmp_path, 'decline', 'security') == 0
    assert cli(tmp_path, 'decline', '--undo', 'tests') == 0
    assert agreement(repo).endswith(f'Declined roles: security ({TODAY})\n')
    assert cli(tmp_path, 'decline', '--undo', 'security') == 0
    text = agreement(repo)
    assert 'Declined roles' not in text and text.endswith('## This project\n\nDone means the tests pass.\n')
    capsys.readouterr()
    assert cli(tmp_path, 'decline', '--undo', 'security') == 0
    assert 'not declined' in capsys.readouterr().out


def test_decline_takes_a_stack_role_the_agreement_names_and_refuses_an_unknown_one(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    part = part_file(tmp_path, 'Sessions: dev builds, architect decides.')
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--project-part', str(part)) == 0
    assert cli(tmp_path, 'decline', 'architect') == 0
    assert f'Declined roles: architect ({TODAY})' in agreement(repo)
    before = agreement(repo)
    capsys.readouterr()
    assert cli(tmp_path, 'decline', 'sound') == 2
    out = capsys.readouterr().out
    assert "'sound'" in out and 'coordinator, pm, tests, security, backup' in out
    assert agreement(repo) == before


def test_decline_coordinator_makes_ready_count_it_declined(tmp_path, monkeypatch, capsys):
    fresh_repo(tmp_path, monkeypatch)  # review 3a M5: coordinator is a core role a person may decline (R1)
    assert cli(tmp_path, 'setup', '--user', 'Robin') == 0
    assert cli(tmp_path, 'decline', 'coordinator') == 0
    capsys.readouterr()
    cli(tmp_path, 'ready', '--json')
    got = json.loads(capsys.readouterr().out)
    assert got['coordinator'] == got['roles']['coordinator'] == 'declined'
    assert not any('coordinator' in fix for fix in got['fixes'])


def test_decline_needs_a_set_up_project(tmp_path, monkeypatch, capsys):
    fresh_repo(tmp_path, monkeypatch)
    assert cli(tmp_path, 'decline', 'pm') == 2


def test_decline_holds_the_agreement_lock(tmp_path, monkeypatch):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert cli(tmp_path, 'setup', '--user', 'Robin') == 0
    taken = []
    real = sessions.sessions_decline.agreement_lock

    def lock(folder):
        taken.append(folder)
        return real(folder)

    monkeypatch.setattr(sessions.sessions_decline, 'agreement_lock', lock)
    assert cli(tmp_path, 'decline', 'pm') == 0
    assert len(taken) == 1 and os.path.samefile(taken[0], repo)


def test_ready_ignores_a_declined_line_outside_the_project_part(tmp_path):
    text = ('<!-- /sessions agreement for: Robin -->\n# Working\n\nDeclined roles: pm (2026-01-01)\n\n'
            '## This project\n\nNotes.\n')
    assert sessions.declined_roles(text) == set()


# -- the board page path (R6) ----------------------------------------------------------------------------------------

def test_register_coordinator_prints_the_board_page_path(tmp_path, capsys):
    folder = project(tmp_path)
    live_record(tmp_path)
    coordinated(tmp_path)
    assert sessions.run_register(tmp_path, register_env(tmp_path, pid=os.getpid()), NOW, 'Paces.', True) == 0
    out = capsys.readouterr().out
    assert f'Board = {board_page(folder)}' in out
    assert "VS Code shows it in Sinter's side bar, elsewhere open it in a browser" in out


def test_register_without_coordinator_prints_no_board_path(tmp_path, capsys):
    live_record(tmp_path)
    project(tmp_path)
    assert sessions.run_register(tmp_path, register_env(tmp_path, pid=os.getpid()), NOW, 'Builds.') == 0
    assert 'Board = ' not in capsys.readouterr().out


def test_publish_prints_the_board_page_path(tmp_path, monkeypatch, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    folder = tmp_path / 'page'
    folder.mkdir()
    for name in publish.PAGE_FILES:
        (folder / name).write_text('x', encoding='utf-8')
    monkeypatch.setattr(publish, 'page_folder', lambda: folder)
    monkeypatch.setattr(publish, 'start_detached_update', lambda root, minutes: True)
    assert publish.run_publish(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, state_of=alive) == 0
    assert f'Board = {board_page(project(tmp_path))}' in capsys.readouterr().out


@pytest.mark.parametrize('flag', ['--publish'])
def test_the_publish_help_names_the_board_page(flag):
    board = sessions.build_parser()._subparsers._group_actions[0].choices['board']
    action = next(action for action in board._actions if flag in action.option_strings)
    assert 'dashboard/index.html' in action.help


# -- review 3b findings -------------------------------------------------------------------------------------------

HEAD = '<!-- /sessions agreement for: Robin -->\n# Working with the other sessions\n'


def test_project_part_present_ignores_a_declined_line_alone():
    present = sessions_agreement.project_part_present  # R9 and R10 share it (review 3b Important)
    assert not present(HEAD)
    assert not present(HEAD + '\n## This project\n\nDeclined roles: pm (2026-12-08)\n')
    assert not present(HEAD + '\n## This project\n\n- Declined roles: pm (2026-12-08)\n\n')
    assert present(HEAD + '\n## This project\n\nDone means the tests pass.\n\nDeclined roles: pm (2026-12-08)\n')


def test_decline_refuses_words_of_the_heading_and_the_declined_line(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)  # review 3b M1
    part = part_file(tmp_path, 'Sessions: dev builds, architect decides.')
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--project-part', str(part)) == 0
    assert cli(tmp_path, 'decline', 'architect') == 0
    before = agreement(repo)
    for word in ('project', 'this', 'roles', 'declined'):
        assert cli(tmp_path, 'decline', word) == 2, word
    assert agreement(repo) == before


def test_a_hand_written_project_manager_reads_as_pm():
    text = HEAD + '\n## This project\n\nDeclined roles: project manager (2026-12-01), Security\n'
    assert sessions_agreement.declined_items(text) == [('pm', '2026-12-01'), ('security', '')]  # review 3b M2


def test_ready_shows_a_declined_stack_role(tmp_path, monkeypatch, capsys):
    fresh_repo(tmp_path, monkeypatch)  # review 3b M2: R11 says ready shows declined roles
    part = part_file(tmp_path, 'Sessions: dev builds, architect decides.')
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--project-part', str(part)) == 0
    assert cli(tmp_path, 'decline', 'architect') == 0
    capsys.readouterr()
    cli(tmp_path, 'ready', '--json')
    got = json.loads(capsys.readouterr().out)
    assert list(got['roles']) == ['coordinator', 'pm', 'tests', 'security', 'backup', 'architect']
    assert got['roles']['architect'] == 'declined'
    cli(tmp_path, 'ready')
    assert 'ok    role architect: declined\n' in capsys.readouterr().out


def test_with_declined_keeps_a_hand_written_bullet():
    text = HEAD + '\n## This project\n\nNotes.\n\n- Declined roles: pm (2026-12-01)\n'
    items = [('pm', '2026-12-01'), ('tests', '2026-12-02')]  # review 3b M5
    assert sessions_agreement.with_declined(text, items).endswith(
        '\n- Declined roles: pm (2026-12-01), tests (2026-12-02)\n')


@pytest.mark.parametrize('flag', [['--style', 'workspace'], ['--own-board']])
def test_project_part_first_fill_refuses_flags_it_would_ignore(tmp_path, monkeypatch, capsys, flag):
    repo = fresh_repo(tmp_path, monkeypatch)  # review 3b M5
    assert cli(tmp_path, 'setup', '--user', 'Robin') == 0
    before = agreement(repo)
    capsys.readouterr()
    assert cli(tmp_path, 'setup', '--project-part', str(part_file(tmp_path)), *flag) == 2
    assert flag[0] in capsys.readouterr().out
    assert agreement(repo) == before


def test_known_role_takes_any_word_of_the_project_part():
    known = sessions_decline.known_role  # ledger R-m3: the documented looseness, pinned
    text = HEAD + '\n## This project\n\nSessions: dev builds, architect decides.\n'
    assert known(text, 'architect') and known(text, 'security')
    assert known(text, 'builds')  # any body word passes: stack roles have no structured list
    assert not known(text, 'sound')


def test_the_usage_lines_name_the_first_fill_and_a_first_setup_without_a_coordinator():
    doc = sessions.__doc__  # j387 final review M3: the usage lines lagged 3b (R10 first fill, R1 default section)
    assert 'sessions.py setup --project-part FILE [--dry-run]' in doc
    assert 'a first setup writes the coordinator section unless --no-coordinator' in doc
    parser = sessions.build_parser()
    assert parser.parse_args(['setup', '--project-part', 'part.md']).project_part == 'part.md'
    assert parser.parse_args(['setup', '--user', 'Robin', '--no-coordinator']).coordinator == 'remove'
