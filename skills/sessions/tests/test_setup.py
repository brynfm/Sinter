"""Tests for `setup`: a project's agreement and its sessions' folder, kept out of git."""
import json
import os

import pytest

import sessions
from helpers import patch_all  # noqa: E402
from helpers import cli, fresh_repo, git, project, refuse_replace, setup, use_home


def test_a_dry_run_names_its_folder_shows_the_whole_agreement_and_writes_nothing(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    part = tmp_path / 'part.md'
    part.write_text('Done means the tests pass: python -m pytest.', encoding='utf-8')
    assert setup(tmp_path, 'Robin', part, dry_run=True) == 0
    head, _, out = capsys.readouterr().out.partition('\n\n')
    tail = (": this agreement goes in .claude/rules/sessions.md there, and .claude/session-roles/ is made for the "
            "sessions' own files.")
    assert head.startswith('Would set up ') and head.endswith(tail)
    assert os.path.samefile(head[len('Would set up '):-len(tail)], repo)
    assert out.startswith('<!-- /sessions agreement for: Robin -->\n# Working with the other sessions\n\n'
                          'Robin runs several Claude sessions on this project')
    assert f'script is {(tmp_path / "skills" / "sessions" / "sessions.py").as_posix()})' in out
    out, _, note = out.rpartition('\nIt would also keep')  # the retention note follows the agreement
    assert note and out.endswith('\n\n## This project\n\nDone means the tests pass: python -m pytest.\n')
    assert '<user>' not in out and '<script>' not in out
    assert not (repo / '.claude').exists()


def retention(root):
    """cleanupPeriodDays in the test's user settings, or None with no settings file."""
    path = root / 'settings.json'
    return json.loads(path.read_text(encoding='utf-8')).get('cleanupPeriodDays') if path.exists() else None


def test_setup_keeps_claude_codes_conversations_for_a_year(tmp_path, monkeypatch, capsys):
    # Claude Code deletes a conversation left unused 30 days (its default); a session here is a long-lived role.
    fresh_repo(tmp_path, monkeypatch)
    assert setup(tmp_path, 'Robin') == 0
    assert retention(tmp_path) == sessions.KEEP_CONVERSATION_DAYS == 365
    out = capsys.readouterr().out
    assert (f"  kept Claude Code's conversations 365 days, not 30 (its default) "
            f"(cleanupPeriodDays in {(tmp_path / 'settings.json').as_posix()})") in out


def test_a_dry_run_says_it_would_raise_the_retention_and_writes_no_settings(tmp_path, monkeypatch, capsys):
    fresh_repo(tmp_path, monkeypatch)
    assert setup(tmp_path, 'Robin', dry_run=True) == 0
    out = capsys.readouterr().out
    assert out.endswith("\nIt would also keep Claude Code's conversations 365 days, not 30 (its default) "
                        f"(cleanupPeriodDays in {(tmp_path / 'settings.json').as_posix()}).\n\n"
                        'style: per project (0 repositories under it)\n')
    assert not (tmp_path / 'settings.json').exists()


def test_raising_the_retention_keeps_every_other_setting_and_a_chosen_one_is_left_alone(
        tmp_path, monkeypatch, capsys):
    # Only Claude Code's default is raised: any number above it was chosen (tidy --conversation-days, the mod's
    # setting), shorter or longer than setup's.
    repo = fresh_repo(tmp_path, monkeypatch)
    settings = tmp_path / 'settings.json'
    settings.write_text(json.dumps({'model': 'opus', 'cleanupPeriodDays': 30, 'env': {'A': 'é'}}, indent=2),
                        encoding='utf-8')
    assert setup(tmp_path, 'Robin') == 0
    assert json.loads(settings.read_text(encoding='utf-8')) == {'model': 'opus', 'cleanupPeriodDays': 365,
                                                                  'env': {'A': 'é'}}
    assert 'conversations 365 days, not 30 (' in capsys.readouterr().out
    for chosen in (90, 9999):
        settings.write_text(json.dumps({'cleanupPeriodDays': chosen}), encoding='utf-8')
        (repo / '.claude' / 'rules' / 'sessions.md').unlink()
        assert setup(tmp_path, 'Robin') == 0
        assert settings.read_text(encoding='utf-8') == json.dumps({'cleanupPeriodDays': chosen})
        assert "conversations" not in capsys.readouterr().out


def test_settings_that_cannot_be_read_are_left_alone_and_the_user_is_told(tmp_path, monkeypatch, capsys):
    fresh_repo(tmp_path, monkeypatch)
    settings = tmp_path / 'settings.json'
    settings.write_text('{ "model": "opus", ', encoding='utf-8')
    assert setup(tmp_path, 'Robin') == 0
    assert settings.read_text(encoding='utf-8') == '{ "model": "opus", '
    out = capsys.readouterr().out
    assert (f"  WARNING: could not read {settings.as_posix()} (") in out
    assert 'Claude Code deletes a conversation left unused 30 days: set cleanupPeriodDays there to 365' in out


def test_refresh_raises_the_retention_too(tmp_path, monkeypatch, capsys):
    agreement = coordinated_repo(tmp_path, monkeypatch)
    (tmp_path / 'settings.json').write_text('{"cleanupPeriodDays": 30}', encoding='utf-8')
    capsys.readouterr()
    assert setup(tmp_path, refresh=True, dry_run=True) == 0
    assert "\nIt would also keep Claude Code's conversations 365 days, not 30 (" in capsys.readouterr().out
    assert retention(tmp_path) == 30
    assert setup(tmp_path, refresh=True) == 0
    assert retention(tmp_path) == 365
    assert "kept Claude Code's conversations 365 days, not 30 (" in capsys.readouterr().out
    assert agreement.is_file()


def test_setup_writes_the_agreement_and_the_folder_and_keeps_both_out_of_git(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert setup(tmp_path, 'Robin') == 0
    agreement = repo / '.claude' / 'rules' / 'sessions.md'
    assert agreement.read_text(encoding='utf-8').startswith('<!-- /sessions agreement for: Robin -->\n')
    (repo / '.claude' / 'session-roles' / 'x.json').write_text('{}', encoding='utf-8')
    for path in ('.claude/rules/sessions.md', '.claude/session-roles/x.json'):
        assert git(repo, 'check-ignore', '-q', path).returncode == 0, path
    assert git(repo, 'status', '--porcelain').stdout == ''
    assert 'kept both out of git' in capsys.readouterr().out


def test_setup_from_a_subfolder_sets_up_the_repository_top(tmp_path, monkeypatch):
    repo = fresh_repo(tmp_path, monkeypatch)
    inner = repo / 'src' / 'strategies'
    inner.mkdir(parents=True)
    monkeypatch.chdir(inner)
    assert setup(tmp_path, 'Robin') == 0
    assert (repo / '.claude' / 'rules' / 'sessions.md').is_file()
    assert git(repo, 'check-ignore', '-q', '.claude/rules/sessions.md').returncode == 0


def test_setup_works_in_a_folder_whose_name_has_spaces_and_accents(tmp_path, monkeypatch):
    repo = fresh_repo(tmp_path, monkeypatch, name='Input Project é')
    assert setup(tmp_path, 'Robin') == 0
    assert git(repo, 'check-ignore', '-q', '.claude/rules/sessions.md').returncode == 0
    assert git(repo, 'status', '--porcelain').stdout == ''


def test_setup_outside_git_writes_no_exclusions(tmp_path, monkeypatch, capsys):
    plain = project(tmp_path, 'Input', set_up=False)
    monkeypatch.chdir(plain)
    assert setup(tmp_path, 'Robin') == 0
    assert (plain / '.claude' / 'rules' / 'sessions.md').is_file()
    assert (plain / '.claude' / 'session-roles').is_dir()
    assert 'not a git repository' in capsys.readouterr().out


def test_setup_warns_when_git_cannot_say_whether_this_is_a_repository(tmp_path, monkeypatch, capsys):
    # A missing git (or a repository git refuses) must not read as "not a repository": the files would then
    # sit in a repository unexcluded.
    plain = project(tmp_path, 'Work', set_up=False)
    monkeypatch.chdir(plain)

    def no_git(*args, **kwargs):
        raise FileNotFoundError('git')

    monkeypatch.setattr(sessions.subprocess, 'run', no_git)
    assert setup(tmp_path, 'Robin') == 0
    out = capsys.readouterr().out
    assert 'WARNING: git could not check this folder (git could not run: git)' in out
    assert 'not a git repository' not in out


def test_setup_needs_a_name_and_refuses_when_an_agreement_exists(tmp_path, monkeypatch, capsys):
    fresh_repo(tmp_path, monkeypatch)
    assert setup(tmp_path) == 2
    assert "needs the user's name" in capsys.readouterr().out
    assert setup(tmp_path, 'Robin') == 0
    capsys.readouterr()
    assert setup(tmp_path, 'Robin') == 2
    assert 'exists already' in capsys.readouterr().out


def test_each_exclusion_is_added_once(tmp_path, monkeypatch):
    repo = fresh_repo(tmp_path, monkeypatch)
    exclude = repo / '.git' / 'info' / 'exclude'
    exclude.write_text('# mine\n/.claude/session-roles/', encoding='utf-8')  # no final line break
    assert sessions.exclude_from_git(repo) == ['/.claude/rules/sessions.md']
    assert sessions.exclude_from_git(repo) == []
    assert exclude.read_text(encoding='utf-8') == '# mine\n/.claude/session-roles/\n/.claude/rules/sessions.md\n'


def test_refresh_rewrites_the_standard_part_and_keeps_the_project_part(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    agreement = repo / '.claude' / 'rules' / 'sessions.md'
    agreement.parent.mkdir(parents=True)
    agreement.write_text('<!-- /sessions agreement for: Robin -->\n# Working with the other sessions\n\n'
                         'An old standard part.\n\n## This project\n\nBuild first.\n', encoding='utf-8')
    assert setup(tmp_path, refresh=True, dry_run=True) == 0
    head, _, out = capsys.readouterr().out.partition('\n\n')
    assert head.startswith('Would rewrite the standard part of ') and head.endswith(', which would then read:')
    assert os.path.samefile(head[len('Would rewrite the standard part of '):-len(', which would then read:')],
                            agreement)
    assert 'Robin runs several Claude sessions' in out
    assert 'An old standard part.' in agreement.read_text(encoding='utf-8')
    assert setup(tmp_path, refresh=True) == 0
    text = agreement.read_text(encoding='utf-8')
    assert 'An old standard part.' not in text and 'Robin runs several Claude sessions' in text
    assert text.endswith('\n\n## This project\n\nBuild first.\n')


def test_refresh_refuses_without_an_agreement_or_its_owner_line(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert setup(tmp_path, refresh=True) == 2
    agreement = repo / '.claude' / 'rules' / 'sessions.md'
    agreement.parent.mkdir(parents=True)
    agreement.write_text('# Working with the other sessions\n', encoding='utf-8')
    assert setup(tmp_path, refresh=True) == 2
    assert 'no "/sessions agreement for" line' in capsys.readouterr().out


def test_setup_will_not_set_up_a_home_folder_kept_in_git(tmp_path, monkeypatch, capsys):
    # A loose folder's nearest repository can be the home folder itself (dotfiles); setting that up would put
    # the agreement in the home folder's .claude/, Claude Code's own configuration folder.
    home = tmp_path / 'home'
    home.mkdir()
    git(home, 'init', '-q')
    loose = home / 'notes'
    loose.mkdir()
    monkeypatch.chdir(loose)
    use_home(monkeypatch, home)
    env = {'CLAUDE_CONFIG_DIR': str(home / '.claude')}
    for dry_run in (True, False):
        assert setup(home / '.claude', 'Robin', dry_run=dry_run, env=env) == 2
        out = capsys.readouterr().out
        assert out.startswith('Will not set up ') and 'it is your home folder, not a project' in out
        assert 'git init' in out and out.count('\n') == 1
    assert not (home / '.claude').exists()


def test_setup_will_not_set_up_the_home_folder_a_folder_holding_it_or_the_config_folders_parent(
        tmp_path, monkeypatch, capsys):
    work = project(tmp_path, 'Desk', set_up=False).parent
    home = work / 'home'
    home.mkdir()
    use_home(monkeypatch, home)
    for folder, config, reason in ((home, home / '.claude', 'it is your home folder, not a project'),
                                   (work, home / '.claude', 'it holds your home folder'),
                                   (work / 'Desk', work / 'Desk' / '.claude',
                                    "its .claude folder is Claude Code's own configuration folder")):
        monkeypatch.chdir(folder)
        assert setup(config, 'Robin', env={'CLAUDE_CONFIG_DIR': str(config)}) == 2, folder
        assert reason in capsys.readouterr().out
        assert not (folder / '.claude' / 'rules').exists()


def test_a_missing_project_part_is_refused_in_one_line(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    missing = tmp_path / 'no-such-part.md'
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--project-part', str(missing)) == 2
    out = capsys.readouterr().out
    assert out.startswith(f'Could not read the project part from {missing} (') and out.count('\n') == 1
    assert not (repo / '.claude').exists()


def test_a_project_part_in_cp1252_is_refused_in_one_line_and_one_in_utf16_is_read(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    part = tmp_path / 'part.md'
    part.write_bytes('Builds: café.'.encode('cp1252'))
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--project-part', str(part)) == 2
    assert capsys.readouterr().out == f'{part} is not UTF-8 text: write it with the Write tool, in UTF-8.\n'
    assert not (repo / '.claude').exists()
    part.write_bytes('﻿Builds: café.\r\n'.encode('utf-16-le'))
    assert cli(tmp_path, 'setup', '--user', 'Robin', '--project-part', str(part)) == 0
    assert 'Builds: café.\n' in (repo / '.claude' / 'rules' / 'sessions.md').read_text(encoding='utf-8')


def test_a_setup_that_fails_part_way_says_so_and_running_it_again_finishes_it(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    real = sessions.exclude_from_git

    def locked(top):
        raise PermissionError(13, 'Permission denied')

    patch_all(monkeypatch, 'exclude_from_git', locked)
    assert cli(tmp_path, 'setup', '--user', 'Robin') == 1
    out = capsys.readouterr().out
    assert out.startswith('Could not set up ') and 'Run setup again' in out and out.count('\n') == 1
    patch_all(monkeypatch, 'exclude_from_git', real)
    assert cli(tmp_path, 'setup', '--user', 'Robin') == 0
    assert (repo / '.claude' / 'rules' / 'sessions.md').is_file()
    assert git(repo, 'status', '--porcelain').stdout == ''


def test_a_refresh_that_cannot_write_changes_nothing_and_says_so_in_one_line(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    agreement = repo / '.claude' / 'rules' / 'sessions.md'
    agreement.parent.mkdir(parents=True)
    old = '<!-- /sessions agreement for: Robin -->\n# Working with the other sessions\n\nAn old standard part.\n'
    agreement.write_text(old, encoding='utf-8')
    refuse_replace(monkeypatch)
    assert cli(tmp_path, 'setup', '--refresh') == 1
    out = capsys.readouterr().out
    assert out.startswith('Could not write ') and out.endswith('Nothing changed; try again in a moment.\n')
    assert out.count('\n') == 1
    assert agreement.read_text(encoding='utf-8') == old


def coordinated_repo(root, monkeypatch):
    """A fresh repository set up with a project part."""
    repo = fresh_repo(root, monkeypatch)
    path = root / 'part.md'
    path.write_text('Build first.', encoding='utf-8')
    assert setup(root, 'Robin', path) == 0
    return repo / '.claude' / 'rules' / 'sessions.md'


def test_the_coordinator_section_is_shown_first_then_added_before_the_project_part(tmp_path, monkeypatch, capsys):
    agreement = coordinated_repo(tmp_path, monkeypatch)
    before = agreement.read_text(encoding='utf-8')
    capsys.readouterr()
    assert setup(tmp_path, coordinator='add', dry_run=True) == 0
    head, _, shown = capsys.readouterr().out.partition('\n\n')
    assert head.startswith('Would add the coordinator section to ') and head.endswith(', which would then read:')
    assert agreement.read_text(encoding='utf-8') == before
    assert setup(tmp_path, coordinator='add') == 0
    text = agreement.read_text(encoding='utf-8')
    assert text == shown
    assert (text.index('Robin runs several Claude sessions') < text.index('## With a coordinator')
            < text.index('## This project'))
    assert 'Ask the coordinator, not Robin:' in text and '<user>' not in text
    assert text.endswith('## This project\n\nBuild first.\n')


def test_refresh_keeps_the_coordinator_section_and_no_coordinator_removes_it(tmp_path, monkeypatch, capsys):
    agreement = coordinated_repo(tmp_path, monkeypatch)
    setup(tmp_path, coordinator='add')
    agreement.write_text(agreement.read_text(encoding='utf-8').replace('paces their work', 'runs their work'),
                         encoding='utf-8')
    assert setup(tmp_path, refresh=True) == 0
    text = agreement.read_text(encoding='utf-8')
    assert 'paces their work' in text and text.endswith('Build first.\n')
    assert setup(tmp_path, coordinator='remove') == 0
    text = agreement.read_text(encoding='utf-8')
    assert '## With a coordinator' not in text and text.endswith('## This project\n\nBuild first.\n')
    capsys.readouterr()
    assert setup(tmp_path, coordinator='remove') == 0
    assert 'has no coordinator section: nothing to remove.' in capsys.readouterr().out
    assert agreement.read_text(encoding='utf-8') == text


def test_removing_the_coordinator_section_needs_an_agreement(tmp_path, monkeypatch, capsys):
    fresh_repo(tmp_path, monkeypatch)
    assert setup(tmp_path, coordinator='remove') == 2
    assert 'is not set up for /sessions: nothing to change.' in capsys.readouterr().out


def test_a_first_setup_takes_the_coordinator_section_in_one_call(tmp_path, monkeypatch, capsys):
    # j268: new-project step 6 runs `setup --user <name> --coordinator` on a folder not set up yet
    repo = fresh_repo(tmp_path, monkeypatch)
    assert setup(tmp_path, coordinator='add') == 2  # still needs the user's name
    assert '--user NAME' in capsys.readouterr().out
    assert setup(tmp_path, 'Robin', coordinator='add', dry_run=True) == 0
    assert '## With a coordinator' in capsys.readouterr().out
    assert setup(tmp_path, 'Robin', coordinator='add', style='workspace') == 0
    out = capsys.readouterr().out
    assert 'with the coordinator section' in out, out
    text = (repo / '.claude' / 'rules' / 'sessions.md').read_text(encoding='utf-8')
    assert 'Ask the coordinator, not Robin:' in text and 'Style: workspace' in text
    assert setup(tmp_path, refresh=True) == 0  # the section is kept like one added later
    assert '## With a coordinator' in (repo / '.claude' / 'rules' / 'sessions.md').read_text(encoding='utf-8')


def test_the_same_words_inside_the_project_part_are_not_a_coordinator_section():
    text = ('<!-- /sessions agreement for: Robin -->\n# Working with the other sessions\n\nStandard.\n\n'
            '## This project\n\nNotes:\n## With a coordinator\nnot a section\n')
    assert sessions._coordinator_part(text) == ''
    assert sessions._standard_part(text).endswith('Standard.')
    assert sessions._project_part(text).startswith('## This project')


def test_adding_the_section_again_replaces_it_with_the_installed_text_and_says_so(tmp_path, monkeypatch, capsys):
    agreement = coordinated_repo(tmp_path, monkeypatch)
    setup(tmp_path, coordinator='add')
    agreement.write_text(agreement.read_text(encoding='utf-8').replace('paces their work', 'runs their work'),
                         encoding='utf-8')
    capsys.readouterr()
    assert setup(tmp_path, coordinator='add', dry_run=True) == 0
    assert capsys.readouterr().out.startswith('Would replace the coordinator section of ')
    assert setup(tmp_path, coordinator='add') == 0
    assert capsys.readouterr().out.startswith('Replaced the coordinator section of ')
    assert 'paces their work' in agreement.read_text(encoding='utf-8')


def test_changing_an_agreement_keeps_its_user_and_project_part_and_refuses_new_ones(tmp_path, monkeypatch, capsys):
    agreement = coordinated_repo(tmp_path, monkeypatch)
    before = agreement.read_text(encoding='utf-8')
    capsys.readouterr()
    assert setup(tmp_path, 'Someone Else', coordinator='add') == 2
    assert setup(tmp_path, part=tmp_path / 'part.md', refresh=True) == 2
    assert capsys.readouterr().out.count("keep the agreement's user and project part") == 2
    assert agreement.read_text(encoding='utf-8') == before


def test_a_heading_with_more_words_on_its_line_is_not_the_coordinator_section():
    text = ('<!-- /sessions agreement for: Robin -->\n# Working with the other sessions\n\nStandard.\n\n'
            '## With a coordinator (draft)\n\nNot yet.\n\n## This project\n\nNotes.\n')
    assert sessions._coordinator_part(text) == ''
    assert sessions._coordinator_part(text.replace(' (draft)', '')) == '## With a coordinator\n\nNot yet.'


def test_a_skill_folder_missing_a_template_is_refused_in_one_line(tmp_path, monkeypatch):
    coordinated_repo(tmp_path, monkeypatch)
    patch_all(monkeypatch, '__file__', str(tmp_path / 'partial' / 'sessions.py'))
    with pytest.raises(sessions.Refusal, match='missing coordinator-rules.md') as refusal:
        setup(tmp_path, coordinator='add')
    assert '\n' not in str(refusal.value)


# -- work style: the agreement's `Style: workspace` line (j223) -----------------------------------------------------

WORKSPACE_NOTE = ('In a workspace: run git, testing.py, knowledge.py and backup.py from inside your repository '
                  '(go names it); cd there before an isolated agent too: its worktree is made in the repository your '
                  'shell is in.')  # j233 (design D6 post-fix): the line under `Style: workspace`, in the test's words
OLD_WORKSPACE_NOTE = ('In a workspace: run git, testing.py, knowledge.py and backup.py from inside your repository '
                      '(go names it).')  # j225's line: on boards set up since then


def test_render_writes_the_style_line_after_the_first_line_only_for_a_workspace():
    from sessions_agreement import render_agreement
    plain = render_agreement('# Rules for <user>', 'Robin', 's', '')
    assert plain == '<!-- /sessions agreement for: Robin -->\n# Rules for Robin\n'
    assert render_agreement('# Rules for <user>', 'Robin', 's', '', style='per project') == plain
    assert (render_agreement('# Rules for <user>', 'Robin', 's', '', style='workspace')
            == f'<!-- /sessions agreement for: Robin -->\nStyle: workspace\n{WORKSPACE_NOTE}\n# Rules for Robin\n')


def test_the_style_is_per_project_unless_the_second_line_says_workspace_and_an_unknown_value_is_named():
    from sessions_agreement import agreement_style, style_problem
    head = '<!-- /sessions agreement for: Robin -->\n'
    assert agreement_style(head + '# Rules\n') == 'per project' and style_problem(head + '# Rules\n') is None
    assert agreement_style(head + 'Style: workspace\n# Rules\n') == 'workspace'
    assert style_problem(head + 'Style: workspace\n# Rules\n') is None
    assert agreement_style(head + 'Style: galaxy\n# Rules\n') == 'per project'
    assert style_problem(head + 'Style: galaxy\n# Rules\n') == '`Style: galaxy` unknown; known: workspace'
    assert agreement_style(head + '# Rules\nStyle: workspace\n') == 'per project'  # only directly after line one


def inner_repos(folder, *names):
    for name in names:
        (folder / name).mkdir(parents=True)
        git(folder / name, 'init', '-q')


def test_first_setup_in_a_folder_of_two_repositories_stays_per_project_and_names_the_flag(tmp_path, monkeypatch,
                                                                                          capsys):
    repo = fresh_repo(tmp_path, monkeypatch)  # j233 (W19): a repository count never picks the style
    inner_repos(repo, 'alpha', 'nested/beta')
    assert setup(tmp_path, 'Robin') == 0
    text = (repo / '.claude' / 'rules' / 'sessions.md').read_text(encoding='utf-8')
    assert 'Style:' not in text and text.startswith('<!-- /sessions agreement for: Robin -->\n# Working with')
    assert ('style: per project (2 repositories under it); --style workspace for one board over them all'
            in capsys.readouterr().out)


def test_first_setup_of_a_per_project_repo_holding_four_reference_clones_stays_per_project(tmp_path, monkeypatch):
    repo = fresh_repo(tmp_path, monkeypatch)
    inner_repos(repo, *(f'reference/clone{number}' for number in range(4)))
    assert setup(tmp_path, 'Robin') == 0
    assert 'Style:' not in (repo / '.claude' / 'rules' / 'sessions.md').read_text(encoding='utf-8')


@pytest.mark.parametrize('inner', [(), ('alpha',)])
def test_first_setup_with_fewer_than_two_inner_repositories_stays_per_project(tmp_path, monkeypatch, capsys, inner):
    repo = fresh_repo(tmp_path, monkeypatch)
    inner_repos(repo, *inner)
    assert setup(tmp_path, 'Robin') == 0
    text = (repo / '.claude' / 'rules' / 'sessions.md').read_text(encoding='utf-8')
    assert 'Style:' not in text
    assert text.startswith('<!-- /sessions agreement for: Robin -->\n# Working with')
    out = capsys.readouterr().out
    assert f'style: per project ({len(inner)} repositor{"y" if inner else "ies"} under it)\n' in out
    assert '--style workspace' not in out


def test_style_flag_overrides_the_count_both_ways(tmp_path, monkeypatch):
    repo = fresh_repo(tmp_path, monkeypatch)
    inner_repos(repo, 'alpha', 'beta')
    assert setup(tmp_path, 'Robin', style='per-project') == 0
    assert 'Style:' not in (repo / '.claude' / 'rules' / 'sessions.md').read_text(encoding='utf-8')
    other = fresh_repo(tmp_path, monkeypatch, name='Single')
    assert setup(tmp_path, 'Robin', style='workspace') == 0
    assert (other / '.claude' / 'rules' / 'sessions.md').read_text(encoding='utf-8').startswith(
        '<!-- /sessions agreement for: Robin -->\nStyle: workspace\n')


def test_refresh_keeps_the_style_line_and_style_adds_and_removes_it(tmp_path, monkeypatch, capsys):
    agreement = coordinated_repo(tmp_path, monkeypatch)
    plain = agreement.read_text(encoding='utf-8')
    assert setup(tmp_path, refresh=True, style='workspace', dry_run=True) == 0
    assert agreement.read_text(encoding='utf-8') == plain
    assert 'Style: workspace' in capsys.readouterr().out
    assert setup(tmp_path, refresh=True, style='workspace') == 0
    text = agreement.read_text(encoding='utf-8')
    assert text == plain.replace('-->\n', f'-->\nStyle: workspace\n{WORKSPACE_NOTE}\n', 1)
    assert text.endswith('## This project\n\nBuild first.\n')
    assert setup(tmp_path, refresh=True) == 0
    assert agreement.read_text(encoding='utf-8') == text
    assert setup(tmp_path, refresh=True, style='per-project') == 0
    assert agreement.read_text(encoding='utf-8') == plain


@pytest.mark.parametrize('style', [None, 'workspace'])
def test_refresh_of_a_board_holding_the_earlier_note_writes_the_new_note_alone(tmp_path, monkeypatch, style):
    agreement = coordinated_repo(tmp_path, monkeypatch)  # j233: boards written since j225 hold j225's line
    plain = agreement.read_text(encoding='utf-8')
    agreement.write_text(plain.replace('-->\n', f'-->\nStyle: workspace\n{OLD_WORKSPACE_NOTE}\n', 1), encoding='utf-8')
    assert setup(tmp_path, refresh=True, style=style) == 0
    text = agreement.read_text(encoding='utf-8')
    assert text == plain.replace('-->\n', f'-->\nStyle: workspace\n{WORKSPACE_NOTE}\n', 1)
    assert text.count('In a workspace:') == 1


def test_refresh_to_per_project_drops_the_earlier_note_too(tmp_path, monkeypatch):
    agreement = coordinated_repo(tmp_path, monkeypatch)
    plain = agreement.read_text(encoding='utf-8')
    agreement.write_text(plain.replace('-->\n', f'-->\nStyle: workspace\n{OLD_WORKSPACE_NOTE}\n', 1), encoding='utf-8')
    assert setup(tmp_path, refresh=True, style='per-project') == 0
    assert agreement.read_text(encoding='utf-8') == plain


def test_refresh_drops_an_unknown_style_line_and_says_so(tmp_path, monkeypatch, capsys):  # j223 review M2
    agreement = coordinated_repo(tmp_path, monkeypatch)
    plain = agreement.read_text(encoding='utf-8')
    agreement.write_text(plain.replace('-->\n', '-->\nStyle: galaxy\n', 1), encoding='utf-8')
    capsys.readouterr()
    assert setup(tmp_path, refresh=True) == 0
    assert agreement.read_text(encoding='utf-8') == plain
    assert '`Style: galaxy` unknown; known: workspace: that line goes (no line = per project).' in (
        capsys.readouterr().out)


def test_an_empty_style_value_is_named_without_a_trailing_space_and_no_space_after_the_colon_counts():
    from sessions_agreement import agreement_style, style_problem  # j223 review M4
    head = '<!-- /sessions agreement for: Robin -->\n'
    assert style_problem(head + 'Style:\n# Rules\n') == '`Style:` unknown; known: workspace'
    assert style_problem(head + 'Style:   \n# Rules\n') == '`Style:` unknown; known: workspace'
    assert agreement_style(head + 'Style:workspace\n# Rules\n') == 'workspace'
    assert style_problem(head + 'Style:workspace\n# Rules\n') is None


def test_style_with_state_dir_on_a_set_up_project_is_refused(tmp_path, monkeypatch, capsys):
    coordinated_repo(tmp_path, monkeypatch)
    monkeypatch.setattr('sessions_setup.refuse_windows', lambda: None)
    capsys.readouterr()
    assert sessions.run_setup(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)}, None, None, False, False, None,
                              'state', style='workspace') == 2
    assert '--style' in capsys.readouterr().out


def test_the_style_flags_help_says_a_first_setup_is_per_project_without_it():
    import argparse  # j233 review I1 (W19): the help states the rule setup runs, never a repository count
    commands = next(action for action in sessions.build_parser()._actions
                    if isinstance(action, argparse._SubParsersAction))
    style = next(action for action in commands.choices['setup']._actions if '--style' in action.option_strings)
    assert style.help == ("workspace: one board for every repository under this folder; per-project: one board per "
                          'project. A first setup without it is per project, whatever the folder holds; with --refresh '
                          "it adds or removes the agreement's Style line")


def test_the_style_flag_is_on_the_command_line():
    args = sessions.build_parser().parse_args(['setup', '--refresh', '--style', 'per-project'])
    assert args.style == 'per-project' and args.refresh


def board_with_inner(root, monkeypatch, text):
    """<root>/work/Space holding agreement `text`, with an unset repository alpha under it made the current
    directory (j229)."""
    space = project(root, 'Space', set_up=False)
    agreement = space / '.claude' / 'rules' / 'sessions.md'
    agreement.parent.mkdir(parents=True)
    agreement.write_text(text, encoding='utf-8')
    inner = space / 'alpha'
    inner.mkdir()
    git(inner, 'init', '-q')
    monkeypatch.chdir(inner)
    return space, inner


def refused_text(inner, space):
    return (f'Will not set up {inner.as_posix()}: it is a repository inside {space.as_posix()}, which is set up for '
            f'/sessions: sessions opened in {space.as_posix()} share its board. Open the session there. A separate '
            'board for this repository only on the user\'s word: setup --own-board.')


@pytest.mark.parametrize('parent', ['<!-- /sessions agreement for: Robin -->\nStyle: workspace\n# Working with\n',
                                    '<!-- /sessions agreement for: Robin -->\n# Working with\n'])
@pytest.mark.parametrize('dry_run', [False, True])
def test_first_setup_in_a_repository_under_a_board_is_refused_and_writes_nothing(
        tmp_path, monkeypatch, capsys, parent, dry_run):  # j229: a parent with no Style line counts too
    space, inner = board_with_inner(tmp_path, monkeypatch, parent)
    capsys.readouterr()
    assert setup(tmp_path, 'Robin', dry_run=dry_run) == 2
    assert capsys.readouterr().out.strip() == refused_text(inner, space)
    assert not (inner / '.claude').exists()
    assert not (tmp_path / 'settings.json').exists()


def test_own_board_sets_up_a_repository_under_a_board(tmp_path, monkeypatch):
    _, inner = board_with_inner(tmp_path, monkeypatch, '<!-- /sessions agreement for: Robin -->\n# Working with\n')
    assert setup(tmp_path, 'Robin', own_board=True) == 0
    assert (inner / '.claude' / 'rules' / 'sessions.md').is_file()
    assert '## With a coordinator' not in (inner / '.claude' / 'rules' / 'sessions.md').read_text(encoding='utf-8')


def test_refresh_in_a_repository_under_a_board_keeping_its_own_agreement_runs(tmp_path, monkeypatch):
    _, inner = board_with_inner(tmp_path, monkeypatch, '<!-- /sessions agreement for: Robin -->\n# Working with\n')
    assert setup(tmp_path, 'Robin', own_board=True) == 0
    assert setup(tmp_path, refresh=True) == 0


def test_setup_from_the_workspace_folder_itself_is_not_refused(tmp_path, monkeypatch):
    space = fresh_repo(tmp_path, monkeypatch, name='Space')  # j229 W15: board_above looks above, never at it
    inner_repos(space, 'alpha', 'beta')
    alpha_agreement = space / 'alpha' / '.claude' / 'rules' / 'sessions.md'
    alpha_agreement.parent.mkdir(parents=True)
    alpha_agreement.write_text('<!-- /sessions agreement for: Robin -->\n# Working with\n', encoding='utf-8')
    assert setup(tmp_path, 'Robin', style='workspace') == 0
    assert (space / '.claude' / 'rules' / 'sessions.md').read_text(encoding='utf-8').startswith(
        '<!-- /sessions agreement for: Robin -->\nStyle: workspace\n')
    from sessions_style import board_above  # j233 review M1: the walk reads neither the folder itself nor below it
    assert board_above(space) is None
    assert setup(tmp_path, refresh=True) == 0


def test_a_folder_above_that_is_no_board_leaves_first_setup_alone(tmp_path, monkeypatch):
    space = project(tmp_path, 'Space', set_up=False)
    inner = space / 'alpha'
    inner.mkdir()
    git(inner, 'init', '-q')
    monkeypatch.chdir(inner)
    assert setup(tmp_path, 'Robin') == 0
    assert (inner / '.claude' / 'rules' / 'sessions.md').is_file()


def test_the_own_board_flag_is_on_the_command_line():
    assert sessions.build_parser().parse_args(['setup', '--user', 'Robin', '--own-board']).own_board
    assert not sessions.build_parser().parse_args(['setup', '--user', 'Robin']).own_board
