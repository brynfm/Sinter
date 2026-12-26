"""`proof BASE SHA`: what a push asks before and after its run. A wrong "passed" pushes untested code; a "to_run" one
plain run cannot turn into "passed" locks the user out."""
import json

import pytest

EARLIER, STARTED = '2026-01-31T10:00:00Z', '2026-01-31T11:00:00Z'
READS = "import pathlib; raise SystemExit('bad' in ''.join(p.read_text() for p in pathlib.Path('b').iterdir()))"
TEST = ('import pathlib\nimport pytest\nimport code_a\n'
        'def test_a():\n'
        "    if pathlib.Path('skip.flag').exists():\n        pytest.skip('its tool is missing')\n"
        "    assert not pathlib.Path('fail.flag').exists()\n")
MAP = '.claude/tests.json'
BOTH = {'a': 'passed', 'b': 'passed'}
TO_RUN = {'a': 'to_run', 'b': 'to_run'}


def project_map(**changes):
    """a: pytest, so a run is narrowed; b fails while a file of b says bad. *.flag files are ignored: the machine's side
    of a result, not the commit's."""
    return {'version': 1, 'full': {'budget_minutes': 5}, 'no_tests': ['.claude/**', 'docs/**'], 'full_on': ['lock.txt'],
            'targets': [
                {'name': 'a', 'paths': ['a/**'], 'junit': True,
                 'command': ['{python}', '-m', 'pytest', 'a', '-q', '-p', 'no:cacheprovider', '--junitxml={junit}']},
                {'name': 'b', 'paths': ['b/**'], 'command': ['{python}', '-c', READS]}], **changes}


@pytest.fixture
def base(repo, monkeypatch):
    monkeypatch.setenv('SINTER_TESTS_NOW', EARLIER)
    repo.write('.gitignore', '*.flag\n__pycache__/\n')
    for path, text in {'a/code_a.py': 'ONE = 1\n', 'a/test_a.py': TEST, 'b/b.txt': '1', 'docs/x.md': '1'}.items():
        repo.write(path, text)
    repo.write_map(project_map())
    return repo.commit()


def commit(repo, message='change', **texts):
    """Commits new content for the paths named a, b, docs, lock or stray."""
    paths = {'a': 'a/code_a.py', 'b': 'b/b.txt', 'docs': 'docs/x.md', 'lock': 'lock.txt', 'stray': 'tools/x.sh'}
    for name, text in texts.items():
        repo.write(paths[name], text)
    return repo.commit(message=message)


def ask(repo, base, *more, sha='HEAD', cwd=None):
    said = repo.cli('proof', base, sha, '--json', *more, cwd=cwd)
    found = json.loads(said.out)
    assert said.code == (2 if found['cannot_tell'] else
                         int(any(unit['state'] in ('to_run', 'cannot_start') for unit in found['selected']))), said.out
    return found


def states(found):
    return {unit['name']: unit['state'] for unit in found['selected']}


def run(repo, base, every, cwd=None):
    return repo.cli('run', *(('--full',) if every else ('--since', base)), '--job', 'none', cwd=cwd)


# --- each may go out after one plain run: (base to ask about, states before, states after) --------------------------

def no_base(repo, base):
    return '-', TO_RUN, BOTH


def full_on_path(repo, base):
    commit(repo, lock='2')
    return base, TO_RUN, BOTH


def tool_versions(repo, base):
    base = remap(repo, tool_versions=[['{python}', '--version']])
    commit(repo, b='2')
    return base, {'b': 'to_run'}, {'b': 'passed'}


def remap(repo, **changes):
    repo.write_map(project_map(**changes))
    return repo.commit(message='map')


def map_changed(repo, base):
    remap(repo, slowest=3)
    return base, TO_RUN, BOTH


def failed_once_on_this_content(repo, base):
    commit(repo, a='ONE = 2\n')
    (repo.path / 'fail.flag').write_text('')
    assert run(repo, base, False).code == 1
    (repo.path / 'fail.flag').unlink()
    return base, {'a': 'to_run'}, {'a': 'passed'}


def all_skipped(repo, base):
    commit(repo, a='ONE = 2\n')
    (repo.path / 'skip.flag').write_text('')
    assert run(repo, base, False).code == 0
    return base, {'a': 'to_run'}, {'a': 'skipped'}


def never_reused(repo, base):
    base = remap(repo, reuse_max_age_hours=0)
    commit(repo, a='ONE = 2\n', b='2')
    assert run(repo, base, False).code == 0
    return base, TO_RUN, BOTH


def stray_untracked_file(repo, base):
    commit(repo, a='ONE = 2\n')
    repo.write('notes.txt', 'code_a.py\n')
    return base, {'a': 'to_run'}, {'a': 'passed'}


def commits_that_undo_each_other(repo, base):
    commit(repo, b='bad')
    commit(repo, b='1')
    return base, {}, {}


def docs_with_a_merge(repo, base):
    repo.git('checkout', '-q', '-b', 'side')
    commit(repo, docs='2')
    repo.git('checkout', '-q', 'main')
    repo.write('docs/y.md')
    repo.commit()
    repo.git('merge', '-q', '--no-edit', 'side')
    return base, {}, {}


def only_uncovered_paths(repo, base):
    commit(repo, stray='x')
    return base, {}, {}


def full_command_beside_a_skipped_target(repo, base):
    remap(repo, full={'budget_minutes': 5, 'command': ['{python}', '-c', READS], 'covers': ['b']})
    (repo.path / 'skip.flag').write_text('')
    return base, {'full': 'to_run', 'a': 'to_run'}, {'full': 'passed', 'a': 'skipped'}


def paths_that_wait_for_the_full_run(repo, base):
    a, b = project_map()['targets']
    base = remap(repo, targets=[a, {**b, 'keys': ['schema/**']}, {
        'name': 'whole', 'paths': ['whole/**'], 'inputs': ['docs/**'], 'tier': 'full', 'command': b['command']}])
    repo.write('schema/x.txt')
    commit(repo, docs='2')
    waiting = ask(repo, base)['waiting']
    assert waiting == [{'name': 'b', 'paths': ['schema/x.txt']}, {'name': 'whole', 'paths': ['docs/x.md']}]
    return base, {}, {}


@pytest.mark.parametrize('arrange', [
    no_base, full_on_path, tool_versions, map_changed, failed_once_on_this_content, all_skipped, never_reused,
    stray_untracked_file, commits_that_undo_each_other, docs_with_a_merge, only_uncovered_paths,
    paths_that_wait_for_the_full_run, full_command_beside_a_skipped_target])
def test_one_plain_run_is_enough(repo, base, monkeypatch, arrange):
    asked, before, after = arrange(repo, base)
    monkeypatch.setenv('SINTER_TESTS_NOW', STARTED)
    found = ask(repo, asked)
    assert states(found) == before and not found['uncommitted_read'], found
    assert found['uncovered'] == {only_uncovered_paths: ['tools/x.sh'], no_base: ['.gitignore']}.get(
        arrange, [])
    if before:
        ran = run(repo, asked, found['every_target'])
        assert ran.code in (0, 2), ran.out + ran.err
    found = ask(repo, asked, '--started', STARTED)
    assert states(found) == after and not found['uncommitted_read'], found
    assert found['uncommitted_other'] == (['notes.txt'] if arrange is stray_untracked_file else [])


# --- none may go out, though a run or the disk says fine: the answer ------------------------------------------------

def hidden_edit(repo, base, monkeypatch):
    commit(repo, b='bad')
    repo.git('update-index', '--assume-unchanged', 'b/b.txt')
    repo.write('b/b.txt', 'good')
    assert run(repo, base, False).code == 0
    return ask(repo, base, '--started', EARLIER), {'b': 'to_run'}, ['b/b.txt']


def edited_read_path(repo, base, monkeypatch):
    commit(repo, b='bad')
    repo.write('b/b.txt', 'good')
    assert run(repo, base, False).code == 0
    return ask(repo, base, '--started', EARLIER), {'b': 'to_run'}, ['b/b.txt']


def forgotten_conftest_above_the_target(repo, base, monkeypatch):
    commit(repo, a='ONE = 2\n')
    repo.write('conftest.py', '')
    assert run(repo, base, False).code in (0, 2)
    return ask(repo, base, '--started', EARLIER), {'a': 'passed'}, ['conftest.py']


def untracked_file_a_target_reads(repo, base, monkeypatch):
    commit(repo, b='2')
    repo.write('b/forgotten.txt', '1')
    assert run(repo, base, False).code == 0
    return ask(repo, base, '--started', EARLIER), {'b': 'to_run'}, ['b/forgotten.txt']


def run_in_a_chats_sandbox(repo, base, monkeypatch):
    commit(repo, b='2')
    monkeypatch.setenv('CODEX_THREAD_ID', 'x')
    assert run(repo, base, False).code == 0
    monkeypatch.delenv('CODEX_THREAD_ID')
    return ask(repo, base, '--started', EARLIER), {'b': 'to_run'}, []


def map_that_drops_the_broken_target(repo, base, monkeypatch):
    commit(repo, b='bad')
    remap(repo, targets=project_map()['targets'][:1], no_tests=['.claude/**', 'docs/**', 'b/**'])
    found = ask(repo, base)
    assert found['every_target'] and found['how_tests_run_changed'] == [MAP]
    return found, {'a': 'to_run'}, []


def map_weakened_and_restored(repo, base, monkeypatch):
    before = remap(repo, targets=project_map()['targets'][:1], no_tests=['.claude/**', 'docs/**', 'b/**'])
    commit(repo, 'j7: broken', b='bad', a='ONE = 2\n')
    assert repo.cli('run', '--since', before, '--job', 'j7').code == 0
    remap(repo)
    return ask(repo, base), TO_RUN, []


def failed_full_run_on_the_commit(repo, base, monkeypatch):
    commit(repo, 'j7: change', a='ONE = 2\n')
    assert repo.cli('run', '--since', base, '--job', 'j7').code == 0
    covered = ask(repo, base)
    assert covered['by'] == 'jobs' and not covered['selected'] and not covered['every_target']
    (repo.path / 'fail.flag').write_text('')
    assert repo.cli('run', '--full', '--fresh').code == 1
    found = ask(repo, base)
    assert found['every_target']
    return found, {'a': 'to_run', 'b': 'passed'}, []


def skipped_whole_after_it_failed(repo, base, monkeypatch):
    commit(repo, a='ONE = 2\n')
    (repo.path / 'fail.flag').write_text('')
    assert run(repo, base, False).code == 1
    (repo.path / 'skip.flag').write_text('')
    monkeypatch.setenv('SINTER_TESTS_NOW', STARTED)
    assert run(repo, base, False).code == 0
    found = ask(repo, base, '--started', STARTED)
    assert found['selected'][0]['why'] == 'it failed on this content, and since then all its tests were skipped'
    return found, {'a': 'to_run'}, []


def wider_map_on_the_main_trees_disk(repo, base, monkeypatch):
    tree = repo.path.parent / 'tree'
    repo.git('worktree', 'add', '-q', '-b', 'side', str(tree))
    (tree / 'b' / 'b.txt').write_text('bad')
    repo.git('commit', '-qam', 'change', cwd=tree)
    repo.write_map(project_map(targets=project_map()['targets'][:1], no_tests=['**']))
    return ask(repo, base, cwd=tree), {'b': 'to_run'}, []


@pytest.mark.parametrize('arrange', [
    hidden_edit, edited_read_path, forgotten_conftest_above_the_target, untracked_file_a_target_reads, run_in_a_chats_sandbox,
    map_that_drops_the_broken_target, map_weakened_and_restored, failed_full_run_on_the_commit,
    skipped_whole_after_it_failed, wider_map_on_the_main_trees_disk])
def test_what_the_commit_itself_did_not_pass_is_never_passed(repo, base, monkeypatch, arrange):
    found, expected, uncommitted = arrange(repo, base, monkeypatch)
    assert states(found) == expected and found['uncommitted_read'] == uncommitted, found


def test_doubt_is_said_and_never_passes(repo, base, tmp_path):
    """Each row: what stops the answer, or the one honest "no tests"."""
    head = commit(repo, b='2')
    repo.git('checkout', '-q', '--orphan', 'elsewhere')
    apart = commit(repo, b='3')
    repo.git('checkout', '-q', 'main')
    assert 'not HEAD' in ask(repo, base, sha=base)['cannot_tell']
    assert "not in HEAD's history" in ask(repo, apart)['cannot_tell']
    assert 'not one commit' in ask(repo, 'nowhere')['cannot_tell']
    repo.write('.claude/tests.json', '{}')
    assert ask(repo, base)['uncommitted_read'] == [MAP]  # no_tests holds it, and a run would go by it
    repo.commit()
    assert MAP in ask(repo, head)['cannot_tell']
    repo.git('rm', '-q', '--cached', MAP)
    repo.write('.gitignore', '*.flag\n__pycache__/\n.claude/\n')
    repo.git('commit', '-qam', 'the map is ignored now')
    tree = tmp_path / 'tree'
    repo.git('worktree', 'add', '-q', '--detach', str(tree))
    for folder in (repo.path, tree):
        assert ask(repo, head, cwd=folder)['cannot_tell'] == 'The test map is not committed.'
    (repo.path / MAP).unlink()
    found = ask(repo, head)
    assert found['no_map'] and not found['selected'] and found['how_tests_run_changed'] == [MAP]
