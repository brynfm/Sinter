"""A test run made inside Codex's sandbox is never proof: its record can be forged by the chat that made it."""
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import testing
import testing_fold
import testing_records
import testing_sandbox

CHAT = 'CODEX_THREAD_ID'
CHECK = "import pathlib; raise SystemExit('bad' in pathlib.Path('a/a.txt').read_text())"
TREE = Path(*testing_fold.TREE_PARTS)


@pytest.fixture
def job(repo):
    """One target that fails while a/a.txt says bad; a commit of job j7 changes it; git ignores the tree's records."""
    repo.write_map({'version': 1, 'full': {'budget_minutes': 5}, 'no_tests': ['.claude/**', '.gitignore'], 'targets': [
        {'name': 'a', 'paths': ['a/**'], 'command': ['{python}', '-c', CHECK]}]})
    repo.write('.gitignore', '.claude/session-roles/\n')
    repo.write('a/a.txt', '1')
    base = repo.commit()
    repo.write('a/a.txt', '2')
    repo.commit(message='j7: change')
    return base


@pytest.fixture
def chat(monkeypatch):
    """chat(True): a Codex chat's shell; chat(False): the user's terminal."""
    return lambda on: monkeypatch.setenv(CHAT, '') if on else monkeypatch.delenv(CHAT, raising=False)


@pytest.fixture
def closed(tmp_path, monkeypatch):
    """The machine's record folder cannot be written, as in the sandbox."""
    blocker = tmp_path / 'blocker'
    blocker.write_text('a file where the record folder would go')
    monkeypatch.setenv('SINTER_TESTS_DIR', str(blocker))


def folder_of(repo):
    return testing.record_dir(repo.path, os.environ)


def lines_in(folder):
    return [json.loads(row) for row in (folder / 'runs.jsonl').read_text(encoding='utf-8').splitlines()]


def in_tree(repo, *lines):
    path = repo.path / TREE / 'runs.jsonl'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join((line if isinstance(line, str) else json.dumps(line)) + '\n' for line in lines), 'utf-8')
    return path


def at(**ago):
    return (datetime.now(timezone.utc) - timedelta(**ago)).strftime('%Y-%m-%dT%H:%M:%SZ')


def run_of(**more):
    return {'kind': 'run', 'time': at(hours=1), 'target': 'a', 'passed': True, 'head': 'a' * 40, 'seconds': 2.5,
            'exit': 0, **more}


def reused(repo, *words):
    plan = json.loads(repo.cli('run', *words, '--plan', '--json').out)
    return [entry['name'] for entry in plan['reused']]


@pytest.mark.parametrize('value', [0, 'false', None, 'kind'])
def test_sandbox_run_is_no_proof_on_any_path(repo, job, value):
    """Real passes first, proven on every path; the same lines with the sandbox's mark or kind prove nothing."""
    import testing_behind
    assert repo.cli('run', '--since', job, '--job', 'j7').code == 0
    assert repo.cli('run', '--full').code == 0
    head, folder = repo.git('rev-parse', 'HEAD'), folder_of(repo)

    def proofs():
        status = json.loads(repo.cli('status', '--json').out)
        return {'full': status['full_by_head'].get(head, {}).get('passed'), 'last_full': bool(status['last_full']),
                'target': bool(status['targets']['a']['last']), 'covered': repo.cli('covered', job, 'HEAD').code == 0,
                'reused': reused(repo, '--since', job), 'full reused': reused(repo, '--full'),
                'behind': testing_behind._from_sha(repo.path, folder, testing.read_records(folder), head) == head}

    assert proofs() == {'full': True, 'last_full': True, 'target': True, 'covered': True, 'reused': ['a'],
                        'full reused': ['a'], 'behind': True}
    marked = [{**line, **({'kind': f'sandbox-{line["kind"]}'} if value == 'kind' else {'sandbox': value})}
              for line in lines_in(folder)]
    (folder / 'runs.jsonl').write_text(''.join(json.dumps(line) + '\n' for line in marked), 'utf-8')
    assert proofs() == {'full': None, 'last_full': False, 'target': False, 'covered': False, 'reused': [],
                        'full reused': [], 'behind': False}
    assert len(lines_in(folder)) == len(marked)  # a status takes no line out


@pytest.mark.parametrize('sign', ['CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'CODEX_SANDBOX',
                                  'CODEX_SANDBOX_NETWORK_DISABLED'])
def test_a_run_from_a_codex_chat_is_marked_where_it_can_write_the_normal_folder(repo, job, monkeypatch, sign):
    monkeypatch.setenv(sign, 'a-value')
    ran = repo.cli('run', '--since', job, '--job', 'j7')
    said = f"recorded as a Codex chat's run, because {sign} is set: no proof for a push"
    assert ran.code == 0 and ran.out.count(said) == 1 and 'a-value' not in ran.out + ran.err
    kinds = [(line['kind'], line['sandbox']) for line in lines_in(folder_of(repo))]
    assert kinds == [('sandbox-run', True), ('sandbox-job-run', True)]  # an older testing.py knows neither
    assert reused(repo, '--since', job) == []  # a plan is what push-main reads: never the chat's own runs
    monkeypatch.delenv(sign)
    assert testing.read_records(folder_of(repo)) == [] and repo.cli('covered', job, 'HEAD').code == 1


def test_a_run_outside_codex_writes_no_mark_and_no_status_field(repo, job):
    ran = repo.cli('run', '--since', job, '--job', 'j7')
    assert ran.code == 0 and 'no proof' not in ran.out
    assert not any('sandbox' in line for line in lines_in(folder_of(repo)))
    assert 'sandbox' not in repo.cli('status', '--json').out + repo.cli('status').out


def test_a_sandbox_run_leaves_the_jobs_one_run(repo, job, chat):
    chat(True)
    assert repo.cli('run', '--since', job, '--job', 'j7').code == 0
    assert repo.cli('run', '--since', job, '--job', 'j7', '--fresh').code == 2  # the chat had its own
    chat(False)
    assert repo.cli('run', '--since', job, '--job', 'j7').code == 0
    assert repo.cli('covered', job, 'HEAD').code == 0


def test_a_sandbox_run_starts_no_fix_and_is_no_failed_run(repo, job, chat):
    chat(True)
    repo.write('a/a.txt', 'bad')
    repo.commit(message='j7: bad')
    assert repo.cli('run', '--since', job, '--job', 'j7').code == 1
    chat(False)
    assert 'no targeted run is recorded' in repo.cli('run', '--failed', '--job', 'j7').err
    fix = repo.cli('run', '--since', job, '--job', 'j7', '--fix')  # no last run: the job's first, whole range
    assert fix.code == 1 and lines_in(folder_of(repo))[-1].get('fix') is None


def test_a_sandbox_failure_undoes_no_real_pass(repo, job, chat):
    assert repo.cli('run', '--full').code == 0
    folder = folder_of(repo)
    for line in lines_in(folder):
        with (folder / 'runs.jsonl').open('a', encoding='utf-8') as sink:
            sink.write(json.dumps({**line, 'passed': False, 'exit': 1, 'time': at(seconds=-1), 'sandbox': True}) + '\n')
    assert reused(repo, '--full') == ['a'] and reused(repo, '--since', job) == ['a']
    entry = json.loads(repo.cli('status', '--json').out)['full_by_head'][repo.git('rev-parse', 'HEAD')]
    assert entry['passed'] is True


def test_a_codex_chat_writes_no_state_a_later_run_relies_on(repo, job, chat, monkeypatch):
    import testing_waits
    import testing_worth
    chat(True)
    for words in (['behind'], ['checked'], ['forget-peaks', 'a', '--above', '1', '--why', 'x'],
                  ['worth', '--judged', 'a/a.txt', '--verdict', 'keep', '--why', 'x']):
        result = repo.cli(*words)
        assert result.code == 2 and f'and {CHAT} is set' in result.err, words
    folder = folder_of(repo)
    assert testing_waits._append(folder, 'waits.jsonl', dict) is False
    assert testing_waits._append(folder, 'holds.jsonl', dict) is False
    assert not folder.exists()
    monkeypatch.setattr(testing_worth, 'report', lambda *_: ({'files': []}, [{'file': 'a/a.txt'}]))
    assert repo.cli('worth').code == 0 and not (folder / 'runs.jsonl').exists()  # no `caught` line
    chat(False)
    assert repo.cli('worth').code == 0 and [line['kind'] for line in lines_in(folder)] == ['caught']


def test_the_runner_plans_no_time_by_a_sandbox_run(repo, job, chat):
    """And sees it only for itself: a run another tool takes as proof (a plan, job `none`) stands on proof alone."""
    chat(True)
    folder = folder_of(repo)
    testing_records._append_lines(folder, [run_of(peak_rss_bytes=5, processes=9, test_seconds=1.0)])
    found = testing_sandbox.run_records(folder, repo.path, os.environ, False)
    assert [line['kind'] for line in found] == ['run'] and not set(found[0]) & set(testing_sandbox.LEARNED)
    assert testing_sandbox.run_records(folder, repo.path, os.environ, True) == []
    assert repo.cli('run', '--since', job, '--job', 'j7').code == 0
    assert 'REUSED' not in repo.cli('run', '--since', job, '--job', 'none').out


def test_record_goes_to_the_tree_when_the_normal_folder_is_closed(repo, job, chat, closed):
    chat(True)
    result = repo.cli('run', '--since', job, '--job', 'j7')
    assert result.code == 0 and 'not recorded' not in result.out, result.out
    assert {line['kind'] for line in lines_in(repo.path / TREE)} == {'sandbox-run', 'sandbox-job-run'}
    assert all(line['sandbox'] is True for line in lines_in(repo.path / TREE))
    assert repo.git('status', '--porcelain') == ''
    chat(False)
    shown = repo.cli('status').out
    assert "a          last" in shown and "(in Codex's sandbox: no proof)" in shown


@pytest.mark.parametrize('ignore', ['', '*.jsonl\n', 'tracked'])
def test_written_only_when_git_ignores_the_folder(repo, job, chat, closed, ignore):
    if ignore == 'tracked':
        in_tree(repo, run_of())
        repo.git('add', '-f', str(TREE / 'runs.jsonl'))
        repo.git('commit', '-q', '-m', 'j7: tracked')
    else:
        repo.write('.gitignore', ignore)
        repo.commit('.gitignore', message='j7: no ignore')
    before = repo.git('status', '--porcelain')
    chat(True)
    result = repo.cli('run', '--since', job, '--job', 'j7')
    assert result.code == 0 and result.out.count('run not recorded: git does not ignore') == 1, result.out
    assert repo.git('status', '--porcelain') == before


def linked(where: Path, to: Path):
    to.mkdir(parents=True, exist_ok=True)
    where.parent.mkdir(parents=True, exist_ok=True)
    if os.name == 'nt':
        import _winapi
        _winapi.CreateJunction(str(to), str(where))
    else:
        where.symlink_to(to, target_is_directory=True)


@pytest.mark.parametrize('depth', [1, 2, 3])
def test_linked_tests_folder_is_refused(repo, job, chat, closed, tmp_path, depth):
    elsewhere = tmp_path / 'elsewhere'
    repo.write('.gitignore', '.claude\n')
    repo.commit('.gitignore', message='j7: ignore a link too')
    if depth == 1:  # the map moves with the folder
        (repo.path / '.claude').rename(elsewhere)
    linked(repo.path.joinpath(*testing_fold.TREE_PARTS[:depth]), elsewhere)
    chat(True)
    result = repo.cli('run', '--since', job, '--job', 'j7')
    assert result.code == 0 and 'is a link' in result.out
    assert [path.name for path in elsewhere.iterdir()] == (['tests.json'] if depth == 1 else [])
    target = elsewhere.joinpath(*testing_fold.TREE_PARTS[depth:])
    target.mkdir(parents=True, exist_ok=True)
    (target / 'runs.jsonl').write_text(json.dumps(run_of()) + '\n', 'utf-8')
    assert testing_fold.fold(repo.path, tmp_path / 'record') == 0 and not (tmp_path / 'record').exists()


def test_fold_reads_no_second_name_of_another_file(repo, tmp_path):
    secret = tmp_path / 'other.jsonl'
    secret.write_text(json.dumps(run_of()) + '\n', 'utf-8')
    path = in_tree(repo)
    path.unlink()
    os.link(secret, path)
    assert testing_fold.fold(repo.path, tmp_path / 'record') == 0


def test_queue_folder_closed_runs_unqueued_and_says_so_once(repo, job, chat, closed, tmp_path, monkeypatch):
    monkeypatch.setenv('SINTER_TEST_QUEUE_DIR', str(tmp_path / 'blocker'))
    repo.write_map({**json.loads((repo.path / '.claude/tests.json').read_text('utf-8')), 'full': {
        'budget_minutes': 5, 'command': ['{python}', '-c', 'pass'], 'covers': 'all'}})
    repo.commit(message='j7: map')
    chat(True)
    result = repo.cli('run', '--full')
    said = result.out + result.err
    assert result.code == 0 and len(re.findall(r'unqueued|without waiting for other runs', said)) == 1, said


def test_a_forged_unmarked_line_is_marked_by_fold_and_by_joined(repo, tmp_path):
    in_tree(repo, run_of(), run_of(target='b', sandbox=False), {'kind': 'job-run', 'time': at(hours=1), 'job': 'j7',
                                                                'clean': True, 'committed_tree': True, 'base': 'b'})
    record = tmp_path / 'record'
    assert all(line['sandbox'] is True for line in testing_records.joined(record, repo.path))
    assert testing_fold.fold(repo.path, record) == 3
    assert all(line['sandbox'] is True for line in lines_in(record)) and testing.read_records(record) == []


def test_fold_drops_unknown_kinds_and_keys(repo, tmp_path):
    good = run_of()
    in_tree(repo, {**good, 'covers_ids': {'a': 1}, 'who': {'session': 'x'}}, {'kind': 'checked', 'time': at(hours=1)},
            {'kind': 'caught', 'time': at(hours=1)}, {'kind': ['run']}, run_of(time=at(hours=-1)),
            run_of(time=at(days=91)), run_of(time='soon'), run_of(target='x' * 101), run_of(exit=10 ** 400, passed=None),
            run_of(target='\x1b[2J'), run_of(passed=1), 'torn {', '[1]', '[' * 100_000,
            '{"kind": "run", "seconds": NaN}',
            run_of(target='b', seconds=10 ** 400, exit='0', head='x' * 65, reason=['long']))
    record = tmp_path / 'record'
    assert repo.cli('status').code == 0
    assert testing_fold.fold(repo.path, record) == 2
    assert lines_in(record) == [{**good, 'kind': 'sandbox-run', 'sandbox': True},
                                {'kind': 'sandbox-run', 'time': good['time'], 'target': 'b', 'passed': True,
                                 'sandbox': True}]


def test_fold_adds_a_line_once_and_only_the_newest(repo, tmp_path):
    record, path = tmp_path / 'record', in_tree(repo, run_of(), run_of())
    assert [testing_fold.fold(repo.path, record) for _ in range(2)] == [1, 0]
    path.write_text(path.read_text('utf-8') + json.dumps(run_of(target='b')) + '\n', 'utf-8')
    (record / 'runs.jsonl').open('a', encoding='utf-8').write('torn')
    assert testing_fold.fold(repo.path, record) == 1
    assert [line['target'] for line in testing_records.all_records(record)] == ['a', 'b']
    many = [run_of(target=f't{number}', junk='x' * 5000) for number in range(400)]
    in_tree(repo, *many)
    assert 0 < testing_fold.fold(repo.path, record) <= testing_fold.FOLD_LINES
    assert testing_records.all_records(record)[-1]['target'] == 't399'
    in_tree(repo, 'x' * (testing_fold.TREE_BYTES + 10))
    assert testing_fold.fold(repo.path, record) == 0


def test_fold_and_the_trim_wait_for_the_lock_and_for_room(repo, job, tmp_path, monkeypatch):
    """Whoever may read the lock can hold it: then no line is folded, and the record is not replaced under a writer."""
    record = tmp_path / 'record'
    in_tree(repo, *[run_of(target=f't{number}') for number in range(5)])
    old = run_of(time=at(days=100))
    testing_records._append_lines(record, [old, run_of()])
    monkeypatch.setattr(testing_fold, 'FOLD_WAIT_SECONDS', 0.05)
    monkeypatch.setattr(testing_records, 'WRITE_WAIT_SECONDS', 0.05)
    monkeypatch.setattr(testing_fold, 'MARKED_LINES', 3)
    with testing_fold.one_at_a_time(record / testing_fold.WRITE_LOCK, 1) as mine:
        assert mine and testing_fold.fold(repo.path, record) == 0
        testing.rebuild_status(record, None, repo.path, testing.now_utc())
        assert lines_in(record)[0] == old
    assert [testing_fold.fold(repo.path, record) for _ in range(2)] == [3, 0]
    testing.rebuild_status(record, None, repo.path, testing.now_utc())
    assert [line['target'] for line in lines_in(record)] == ['a', 't2', 't3', 't4']
