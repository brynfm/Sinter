"""testing.py escapes: `Escape: <stage>` trailers counted per calendar month over HEAD's history. Tmp repo only;
commit dates fixed (+0000), `today` injected through the hidden `--today`."""
import re

import pytest

TODAY = '2026-12-10'


@pytest.fixture
def dated(repo, monkeypatch):
    """dated(day, *paragraphs) -> an empty commit on that day (UTC noon), one -m per paragraph."""
    def commit(day: str, *paragraphs: str) -> None:
        stamp = f'{day}T12:00:00+0000'
        monkeypatch.setenv('GIT_AUTHOR_DATE', stamp)
        monkeypatch.setenv('GIT_COMMITTER_DATE', stamp)
        args = ['-c', 'commit.gpgsign=false', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                'commit', '-q', '--allow-empty']
        for paragraph in paragraphs:
            args += ['-m', paragraph]
        repo.git(*args)
    return commit


def table(out: str) -> dict:
    """{month: {column: int}} from the output's header and month rows."""
    lines = out.splitlines()
    header = next(line for line in lines if line.startswith('month')).split()[1:]
    rows = {}
    for line in lines:
        if re.match(r'\d{4}-\d{2}', line):
            month, *values = line.split()
            rows[month.rstrip('*')] = dict(zip(header, (int(value) for value in values)))
    return rows


def escapes(repo, *args):
    return repo.cli('escapes', '--today', TODAY, *args)


def test_trailers_count_per_month_and_commits_per_month(repo, dated):
    dated('2026-11-03', 'fix a', 'Escape: build')
    dated('2026-11-04', 'plain work')
    dated('2026-12-01', 'fix b', 'Escape: task-review')
    dated('2026-12-02', 'fix c', 'Escape: build')
    result = escapes(repo)
    assert result.code == 0, result.err
    rows = table(result.out)
    assert list(rows) == ['2026-10', '2026-11', '2026-12']
    assert rows['2026-11']['build'] == 1 and rows['2026-11']['escapes'] == 1 and rows['2026-11']['commits'] == 2
    assert rows['2026-12']['build'] == 1 and rows['2026-12']['task-review'] == 1
    assert rows['2026-12']['escapes'] == 2 and rows['2026-12']['commits'] == 2
    assert '2026-12*' in result.out and 'partial' in result.out


def test_empty_months_show_zero_rows(repo, dated):
    dated('2026-12-01', 'fix', 'Escape: use')
    rows = table(escapes(repo).out)
    assert rows['2026-10'] == rows['2026-11']
    assert set(rows['2026-10'].values()) == {0}


def test_months_one_gives_one_row(repo, dated):
    dated('2026-11-20', 'fix', 'Escape: build')
    dated('2026-12-01', 'fix', 'Escape: install')
    rows = table(escapes(repo, '--months', '1').out)
    assert list(rows) == ['2026-12']
    assert rows['2026-12']['install'] == 1 and rows['2026-12']['build'] == 0 and rows['2026-12']['commits'] == 1


def test_an_unknown_stage_counts_as_other_with_its_sha(repo, dated):
    dated('2026-12-01', 'fix', 'Escape: lint')
    sha = repo.git('rev-parse', '--short', 'HEAD')
    result = escapes(repo)
    rows = table(result.out)
    assert rows['2026-12']['other'] == 1 and rows['2026-12']['escapes'] == 1
    assert any(line.startswith('other:') and sha in line for line in result.out.splitlines()), result.out
    assert result.code == 0


def test_feature_review_counts_in_its_own_column(repo, dated):
    # j596 Q3 B: a feature review is its own stage, never `other`
    dated('2026-12-01', 'fix', 'Escape: feature-review')
    rows = table(escapes(repo).out)
    assert rows['2026-12'].get('feature-review') == 1, rows['2026-12']
    assert rows['2026-12']['other'] == 0 and rows['2026-12']['escapes'] == 1


def test_two_escape_lines_in_one_commit_count_each_stage_once(repo, dated):
    dated('2026-12-01', 'fix', 'Escape: build\nEscape: full-tier\nEscape: build')
    rows = table(escapes(repo).out)
    assert rows['2026-12']['build'] == 1 and rows['2026-12']['full-tier'] == 1 and rows['2026-12']['escapes'] == 2


def test_key_and_value_case_and_spaces_are_normalised(repo, dated):
    dated('2026-12-01', 'fix', 'escape:install')
    dated('2026-12-02', 'fix', 'Escape:  Build ')
    rows = table(escapes(repo).out)
    assert rows['2026-12']['install'] == 1 and rows['2026-12']['build'] == 1 and rows['2026-12']['other'] == 0


def test_an_empty_escape_value_is_unparsed(repo, dated):
    dated('2026-12-01', 'fix', 'Escape:')
    sha = repo.git('rev-parse', '--short', 'HEAD')
    result = escapes(repo)
    assert table(result.out)['2026-12']['escapes'] == 0
    assert any(line.startswith('unparsed:') and sha in line for line in result.out.splitlines()), result.out


def test_a_comma_list_counts_each_stage_once(repo, dated):
    dated('2026-12-01', 'fix', 'Escape: build, install')
    rows = table(escapes(repo).out)
    assert rows['2026-12']['build'] == 1 and rows['2026-12']['install'] == 1 and rows['2026-12']['escapes'] == 2


def test_a_failed_git_log_cannot_run_and_prints_no_table(repo, dated, monkeypatch):
    import testing_escapes
    dated('2026-12-01', 'fix', 'Escape: build')
    real = testing_escapes._git
    monkeypatch.setattr(testing_escapes, '_git', lambda cwd, *args: None if args[0] == 'log' else real(cwd, *args))
    result = escapes(repo)
    assert result.code == 3
    assert 'CANNOT RUN' in result.out + result.err
    assert 'month' not in result.out


def test_a_trailer_inside_prose_is_unparsed(repo, dated):
    dated('2026-12-01', 'fix', 'Escape: build\nmore prose about it', 'last words.')
    sha = repo.git('rev-parse', '--short', 'HEAD')
    result = escapes(repo)
    rows = table(result.out)
    assert rows['2026-12']['escapes'] == 0
    assert any(line.startswith('unparsed:') and sha in line for line in result.out.splitlines()), result.out
    assert result.code == 0


def test_a_merge_commit_is_left_out(repo, dated):
    dated('2026-12-01', 'base')
    repo.git('checkout', '-q', '-b', 'side')
    dated('2026-12-02', 'side work')
    repo.git('checkout', '-q', 'main')
    dated('2026-12-03', 'main work')
    repo.git('-c', 'commit.gpgsign=false', 'merge', '-q', '--no-ff', '-m', 'merge side', '-m', 'Escape: use', 'side')
    rows = table(escapes(repo).out)
    assert rows['2026-12']['use'] == 0 and rows['2026-12']['commits'] == 3


def test_no_repo_cannot_run(tmp_path, monkeypatch):
    import io
    from contextlib import redirect_stderr, redirect_stdout

    import testing
    outside = tmp_path / 'outside'
    outside.mkdir()
    monkeypatch.chdir(outside)
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = testing.main(['escapes', '--today', TODAY])
    assert code == 3
    assert 'CANNOT RUN' in out.getvalue() + err.getvalue()
