"""status: `full pass due: <n> commits on main since <sha>` when main moved past the last full pass."""
import subprocess

import testing_due
import testing_records


def git(cwd, *args):
    subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True,
                   env={**__import__('os').environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
                        'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'})


def repo(tmp_path, commits):
    root = tmp_path / 'repo'
    root.mkdir()
    git(root, 'init', '-q', '-b', 'main')
    shas = []
    for index in range(commits):
        (root / 'f.txt').write_text(str(index))
        git(root, 'add', '.')
        git(root, 'commit', '-q', '-m', f'c{index}')
        shas.append(subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root, capture_output=True, text=True,
                                   check=True).stdout.strip())
    return root, shas


def test_the_line_counts_commits_on_main_since_the_last_full_pass(tmp_path):
    root, shas = repo(tmp_path, 4)
    assert testing_due.due_line(root, shas[0]) == f'full pass due: 3 commits on main since {shas[0][:12]}'


def test_one_commit_reads_singular(tmp_path):
    root, shas = repo(tmp_path, 2)
    assert testing_due.due_line(root, shas[0]) == f'full pass due: 1 commit on main since {shas[0][:12]}'


def test_no_line_when_the_full_pass_is_at_main(tmp_path):
    root, shas = repo(tmp_path, 2)
    assert testing_due.due_line(root, shas[-1]) is None


def test_no_line_without_a_recorded_full_pass_an_unknown_sha_or_no_repository(tmp_path):
    root, shas = repo(tmp_path, 2)
    assert testing_due.due_line(root, None) is None
    assert testing_due.due_line(root, 'f' * 40) is None
    assert testing_due.due_line(tmp_path / 'missing', shas[0]) is None


def test_status_lines_carry_the_due_line_after_the_full_tier_line(tmp_path):
    root, shas = repo(tmp_path, 3)
    status = {'root': str(root), 'last_full': {'time': 't', 'passed': True, 'head': shas[0]}, 'targets': {},
              'flags': []}
    lines = testing_records._status_lines(status)
    assert lines[2] == f'  full pass due: 2 commits on main since {shas[0][:12]}'
    assert lines[1].startswith('  full tier  last t PASS')
