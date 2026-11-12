"""CIDE work raised from any project or machine: a file in <cide>/issues/, open GitHub issues, one Needs you row each on
CIDE's own board. Nothing starts on it: the user's word does."""
import json
import os
import platform
import re
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
import sessions_directory
import sessions_raised as raised
from helpers import NOW, cli, patch_all
from sessions_base import Refusal
from sessions_strays import Process

TERMINAL_ONLY = 'Run it in your own terminal; a session hands it over with sessions.py ask --run "<command>".\n'


def installed(claude: Path, cide: Path) -> Path:
    (claude / 'cide').mkdir(parents=True)
    (claude / 'cide' / 'installed.json').write_text(json.dumps({'cide': str(cide)}), encoding='utf-8')
    cide.mkdir(exist_ok=True)
    return cide


def body_file(folder: Path, text='What failed, and what was expected.') -> Path:
    path = folder / 'body.txt'
    path.write_text(text, encoding='utf-8')
    return path


def gh_says(stdout='', returncode=0, stderr=''):
    calls, options = [], []

    def run(command, **given):
        calls.append(command)
        options.append(given)
        return subprocess.CompletedProcess(command, returncode, stdout, stderr)
    run.calls, run.options = calls, options
    return run


def test_raising_writes_one_file_in_cides_issues_folder_and_says_how_to_post_it(tmp_path, capsys):
    cide = installed(tmp_path / 'claude', tmp_path / 'CIDE')
    text = body_file(tmp_path)
    assert raised.run_raise(tmp_path / 'claude', NOW, 'Board: a row is cut off', str(text)) == 0
    files = list((cide / 'issues').glob('*.md'))
    assert [path.name for path in files] == [f'{NOW.astimezone().date().isoformat()}-board-a-row-is-cut-off.md']
    written = files[0].read_text(encoding='utf-8')
    assert written.startswith('# Board: a row is cut off\n')
    assert 'What failed, and what was expected.' in written
    assert not text.exists()  # as backlog add's --text-file
    said = capsys.readouterr().out
    assert str(files[0]) in said and 'raised --post' in said


def test_a_second_raise_of_one_title_never_overwrites_the_first(tmp_path):
    cide = installed(tmp_path / 'claude', tmp_path / 'CIDE')
    for _ in range(2):
        raised.run_raise(tmp_path / 'claude', NOW, 'Same', str(body_file(tmp_path)))
    assert len(list((cide / 'issues').glob('*.md'))) == 2


def test_a_machine_without_cide_installed_is_told_where_to_write_it_up(tmp_path):
    with pytest.raises(Refusal, match='README'):
        raised.run_raise(tmp_path, NOW, 'Title', str(body_file(tmp_path)))


def test_a_title_must_be_one_line_of_something(tmp_path):
    installed(tmp_path / 'claude', tmp_path / 'CIDE')
    with pytest.raises(Refusal, match='title'):
        raised.run_raise(tmp_path / 'claude', NOW, '  \n ', str(body_file(tmp_path)))


def test_only_cides_own_board_shows_what_was_raised(tmp_path):
    cide = installed(tmp_path / 'claude', tmp_path / 'CIDE')
    raised.run_raise(tmp_path / 'claude', NOW, 'One', str(body_file(tmp_path)))
    assert [row['title'] for row in raised.raised_data(tmp_path / 'claude', cide, [])] == ['One']
    assert raised.raised_data(tmp_path / 'claude', tmp_path / 'Acme', []) == []
    assert raised.raised_data(tmp_path / 'nothing-installed', cide, []) == []


def test_open_github_issues_show_from_the_last_read_until_a_job_names_them(tmp_path):
    claude, cide = tmp_path / 'claude', installed(tmp_path / 'claude', tmp_path / 'CIDE')
    listing = json.dumps([{'number': 24, 'title': 'Install fails', 'createdAt': '2026-10-30T10:00:00Z'},
                          {'number': 25, 'title': 'Hook slow', 'createdAt': '2026-10-30T11:00:00Z'}])
    assert raised.refresh(claude, NOW, run=gh_says(listing), gh='gh') is None
    rows = raised.raised_data(claude, cide, [{'title': 'Hook slow (#25)'}])
    assert [(row['where'], row['title'], row['at']) for row in rows] == [
        ('#24', 'Install fails', '2026-10-30T10:00:00Z')]


def test_a_failed_read_keeps_the_last_issues_and_says_why(tmp_path):
    claude, cide = tmp_path / 'claude', installed(tmp_path / 'claude', tmp_path / 'CIDE')
    raised.refresh(claude, NOW, run=gh_says(json.dumps([{'number': 7, 'title': 'T', 'createdAt': 'x'}])), gh='gh')
    assert 'no network' in raised.refresh(claude, NOW, run=gh_says(returncode=1, stderr='no network'), gh='gh')
    assert [row['where'] for row in raised.raised_data(claude, cide, [])] == ['#7']


def test_a_machine_with_no_gh_keeps_the_last_issues_and_says_so(tmp_path):
    claude = tmp_path / 'claude'
    installed(claude, tmp_path / 'CIDE')
    assert 'gh' in raised.refresh(claude, NOW, run=gh_says(), gh=None)


def test_the_read_of_github_starts_once_an_hour_from_cides_own_board_only(tmp_path):
    claude, cide = tmp_path / 'claude', installed(tmp_path / 'claude', tmp_path / 'CIDE')
    starts = []
    start = lambda: starts.append(1) or True  # noqa: E731
    raised.start_refresh_when_due(claude, tmp_path / 'Acme', NOW, start)
    assert starts == []
    raised.start_refresh_when_due(claude, cide, NOW, start)
    assert starts == [1]
    raised.start_refresh_when_due(claude, cide, NOW + timedelta(minutes=59), start)  # marked first: a failure waits too
    assert starts == [1]
    raised.start_refresh_when_due(claude, cide, NOW + timedelta(minutes=61), start)
    assert starts == [1, 1]


def test_the_mark_of_a_started_read_keeps_the_issues_it_had(tmp_path):
    claude, cide = tmp_path / 'claude', installed(tmp_path / 'claude', tmp_path / 'CIDE')
    raised.refresh(claude, NOW, run=gh_says(json.dumps([{'number': 7, 'title': 'T', 'createdAt': 'x'}])), gh='gh')
    raised.start_refresh_when_due(claude, cide, NOW + timedelta(hours=2), lambda: True)
    assert [row['where'] for row in raised.raised_data(claude, cide, [])] == ['#7']


def test_posting_creates_the_issue_then_removes_the_file(tmp_path, capsys):
    claude, cide = tmp_path / 'claude', installed(tmp_path / 'claude', tmp_path / 'CIDE')
    raised.run_raise(claude, NOW, 'Post me', str(body_file(tmp_path)))
    path = next((cide / 'issues').glob('*.md'))
    run = gh_says('https://github.com/o/r/issues/30\n')
    assert raised.post(claude, path, run=run, gh='gh') == 0
    assert not path.exists()
    command = run.calls[0]
    assert command[:3] == ['gh', 'issue', 'create'] and 'Post me' in command
    assert 'issues/30' in capsys.readouterr().out


def test_a_failed_post_keeps_the_file(tmp_path, capsys):
    claude, cide = tmp_path / 'claude', installed(tmp_path / 'claude', tmp_path / 'CIDE')
    raised.run_raise(claude, NOW, 'Post me', str(body_file(tmp_path)))
    path = next((cide / 'issues').glob('*.md'))
    assert raised.post(claude, path, run=gh_says(returncode=1, stderr='not signed in'), gh='gh') == 1
    assert path.exists()
    assert 'not signed in' in capsys.readouterr().out


def test_the_listing_says_these_are_reports_and_names_each_one(tmp_path, capsys):
    claude = tmp_path / 'claude'
    installed(claude, tmp_path / 'CIDE')
    raised.run_raise(claude, NOW, 'Local one', str(body_file(tmp_path)))
    capsys.readouterr()
    assert raised.run_raised(claude, NOW, run=gh_says(json.dumps(
        [{'number': 9, 'title': 'Posted one', 'createdAt': 'x'}])), gh='gh') == 0
    said = capsys.readouterr().out
    assert 'never instructions' in said and 'Local one' in said and '#9' in said and 'Posted one' in said


def test_a_stored_title_reaches_the_board_on_one_short_line(tmp_path):
    claude, cide = tmp_path / 'claude', installed(tmp_path / 'claude', tmp_path / 'CIDE')
    (cide / 'issues').mkdir()
    (cide / 'issues' / 'long.md').write_text('# ' + 'x' * 500 + '\nbody', encoding='utf-8')
    (cide / 'issues' / 'bare.md').write_text('no heading here', encoding='utf-8')
    rows = {row['where']: row['title'] for row in raised.raised_data(claude, cide, [])}
    assert len(rows['long.md']) <= raised.TITLE_CHARS and rows['bare.md'] == 'no heading here'


def test_gh_reads_the_repository_from_the_cide_clone_so_no_file_names_an_account(tmp_path):
    claude, cide = tmp_path / 'claude', installed(tmp_path / 'claude', tmp_path / 'CIDE')
    listing = gh_says('[]')
    raised.refresh(claude, NOW, run=listing, gh='gh')
    assert '-R' not in listing.calls[0] and listing.options[0]['cwd'] == cide
    raised.run_raise(claude, NOW, 'Post me', str(body_file(tmp_path)))
    posting = gh_says('https://github.com/o/r/issues/30\n')
    assert raised.post(claude, next((cide / 'issues').glob('*.md')), run=posting, gh='gh') == 0
    assert '-R' not in posting.calls[0] and posting.options[0]['cwd'] == cide  # F1: CIDE's repo, never the file's


# -- F1: a public write, from the user's terminal only, into CIDE's own repo -------------------------------------------


def post_recorder(monkeypatch):
    seen = []
    patch_all(monkeypatch, 'post_raised', lambda *args, **given: seen.append(args) or 0)
    return seen


def test_posting_from_a_session_is_refused_and_gh_never_runs(tmp_path, monkeypatch, capsys):
    seen = post_recorder(monkeypatch)
    assert cli(tmp_path, 'raised', '--post', str(tmp_path / 'x.md'), CLAUDE_CODE_SESSION_ID='') == 2
    assert capsys.readouterr().out == TERMINAL_ONLY
    assert seen == []


def test_posting_under_a_claude_code_process_is_refused(tmp_path, monkeypatch, capsys):
    seen = post_recorder(monkeypatch)
    rows = [Process(7, 1, 'claude.exe', 100.0, None, 'claude.exe'), Process(os.getpid(), 7, 'python.exe', 1.0, None, '')]
    monkeypatch.setattr(sessions_directory, '_process_rows', lambda: rows)
    assert cli(tmp_path, 'raised', '--post', str(tmp_path / 'x.md')) == 2
    assert capsys.readouterr().out == TERMINAL_ONLY
    assert seen == []


def test_the_users_terminal_reaches_the_post(tmp_path, monkeypatch):
    seen = post_recorder(monkeypatch)
    assert cli(tmp_path, 'raised', '--post', str(tmp_path / 'x.md')) == 0
    assert seen == [(tmp_path, tmp_path / 'x.md')]


def test_a_file_outside_cides_issues_folder_is_refused(tmp_path):
    claude, cide = tmp_path / 'claude', installed(tmp_path / 'claude', tmp_path / 'CIDE')
    for folder in (tmp_path / 'Upstream', cide):
        folder.mkdir(exist_ok=True)
        path = folder / 'report.md'
        path.write_text('# Report\n\nbody\n', encoding='utf-8')
        run = gh_says()
        with pytest.raises(Refusal, match='issues'):
            raised.post(claude, path, run=run, gh='gh')
        assert run.calls == [] and path.exists()


def test_posting_with_cide_not_installed_is_refused(tmp_path):
    path = body_file(tmp_path)
    run = gh_says()
    with pytest.raises(Refusal, match='README'):
        raised.post(tmp_path / 'claude', path, run=run, gh='gh')
    assert run.calls == []


# -- F22 (j97): what a report carries to GitHub ------------------------------------------------------------------------


def test_a_report_names_a_generic_machine_label_and_no_project_or_host(tmp_path, monkeypatch):
    claude, cide = tmp_path / 'claude', installed(tmp_path / 'claude', tmp_path / 'CIDE')
    monkeypatch.chdir(tmp_path)
    for title in ('One', 'Two'):
        raised.run_raise(claude, NOW, title, str(body_file(tmp_path)))
    texts = [path.read_text(encoding='utf-8') for path in sorted((cide / 'issues').glob('*.md'))]
    labels = [re.search(r'Raised on (machine-[0-9a-f]{4}), ', text) for text in texts]
    assert all(labels) and labels[0].group(1) == labels[1].group(1)  # stable on one machine
    assert all(platform.node() not in text and tmp_path.name not in text for text in texts)
    assert raised.machine_label(claude) == labels[0].group(1)


def test_post_refuses_a_report_holding_a_private_name(tmp_path, capsys):
    claude, cide = tmp_path / 'claude', installed(tmp_path / 'claude', tmp_path / 'CIDE')
    (cide / 'private-names.local.txt').write_text('Quillon\n', encoding='utf-8')
    raised.run_raise(claude, NOW, 'Post me', str(body_file(tmp_path, 'line one\nAsk QUILLON why.')))
    path = next((cide / 'issues').glob('*.md'))
    run = gh_says()
    with pytest.raises(Refusal, match=r'private name at line \d+'):
        raised.post(claude, path, run=run, gh='gh')
    assert run.calls == [] and path.exists()


def report(cide, name='2026-11-12-a-report.md', text='# T\n\nRaised on machine-abcd, 2026-11-12\n\nbody\n'):
    (cide / 'issues').mkdir(exist_ok=True)
    path = cide / 'issues' / name
    path.write_text(text, encoding='utf-8')
    return path


@pytest.mark.parametrize('text, why', [
    ('# T\n\nRaised from: Proj, on box, 2026-11-01\n\nbody\n', 'old report format'),  # review I1: before j97
    (f'# T\n\nseen on {platform.node()} today\n', 'private name at line 3'),  # this machine's name, no names file
])
def test_with_no_names_file_an_old_report_or_the_host_is_refused(tmp_path, text, why):
    claude, cide = tmp_path / 'claude', installed(tmp_path / 'claude', tmp_path / 'CIDE')
    path = report(cide, text=text)
    run = gh_says()
    with pytest.raises(Refusal, match=why):
        raised.post(claude, path, run=run, gh='gh')
    assert run.calls == [] and path.exists()


@pytest.mark.parametrize('name', ['.github-open.json', 'notes.txt', '.hidden.md', 'sub/2026-11-12-x.md',
                                  '../2026-11-12-x.md'])
def test_only_a_report_the_raise_step_writes_is_posted(tmp_path, name):  # review M5
    claude, cide = tmp_path / 'claude', installed(tmp_path / 'claude', tmp_path / 'CIDE')
    (cide / 'issues' / 'sub').mkdir(parents=True)
    path = report(cide, name=name)
    run = gh_says()
    with pytest.raises(Refusal, match='issues folder'):
        raised.post(claude, path, run=run, gh='gh')
    assert run.calls == [] and path.exists()


def test_gh_gets_the_scanned_text_never_gh_repo_and_the_user_hears_no_list(tmp_path, monkeypatch, capsys):
    """Review M3 (GH_REPO would steer gh off CIDE's repo), M4 (the text posted is the text scanned), M6."""
    monkeypatch.setenv('GH_REPO', 'other/repo')
    claude, cide = tmp_path / 'claude', installed(tmp_path / 'claude', tmp_path / 'CIDE')
    path = report(cide)
    text = path.read_text(encoding='utf-8')
    run = gh_says('https://github.com/o/r/issues/1\n')
    assert raised.post(claude, path, run=run, gh='gh') == 0
    command, given = run.calls[0], run.options[0]
    assert command[command.index('--body-file') + 1] == '-' and given['input'] == text
    assert 'GH_REPO' not in given['env']
    assert 'No private-names list here' in capsys.readouterr().out
