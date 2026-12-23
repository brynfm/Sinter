"""`sessions.py batch <plan> --ready`: the stretches of free tasks, the ties, the exit codes. A temp git repo per test."""
import json

import pytest

import sessions
import sessions_lanes
from helpers import NOW, fresh_repo, git

NOT_CHECKED = 'Not checked here: files an earlier task creates (`batch` and `land --open` judge them).'
NO_MAP = 'No test map: test targets not compared.'
USUAL = ('Usual builder: Opus 18 min, Sonnet 9 (2026-12-22). Worth it for three or more parts of ten minutes and up, of '
         'similar length.')


def task(task_id, *paths, more=()):
    files = ['**Files:**', *(f'- Modify: `{path}`' for path in paths), ''] if paths else []
    return '\n'.join([f'### Task {task_id}: a piece', '', *files, *more, ''])


@pytest.fixture
def ready(tmp_path, monkeypatch, capsys):
    """(plan text, options) -> (exit code, printed lines); `ready.map(targets)` writes the test map first."""
    folder = fresh_repo(tmp_path, monkeypatch)
    config = tmp_path / 'config'
    config.mkdir(exist_ok=True)
    for path in ('a/0.py', 'b/shared.py'):
        (folder / path).parent.mkdir(exist_ok=True)
        (folder / path).write_text('x\n', encoding='utf-8')
    git(folder, 'add', '.')

    def run(tasks, *words, form=('--ready',)):
        (folder / 'plan.md').write_text('# A plan\n\n' + '\n'.join(tasks), encoding='utf-8')
        capsys.readouterr()
        code = sessions.main(['batch', 'plan.md', *form, *words], {'CLAUDE_CONFIG_DIR': str(config)}, NOW)
        return code, capsys.readouterr().out.splitlines()

    def put_map(*targets):
        (folder / '.claude').mkdir(exist_ok=True)
        (folder / '.claude' / 'tests.json').write_text(json.dumps(
            {'version': 1, 'targets': [{'name': str(paths), 'paths': paths} for paths in targets]}), encoding='utf-8')
    run.map = put_map
    return run


def test_free_neighbours_are_cut_at_the_batch_size_without_a_test_map(ready):
    assert ready([task(str(number), f'a/{number}.py') for number in range(1, 6)]) == (0, [
        'Free together: Tasks 1, 2, 3.', 'Two only: Tasks 4, 5 (rarely worth it).', USUAL, NO_MAP, NOT_CHECKED])


def test_a_tied_plan_names_each_tie_once_the_task_to_land_first_and_the_target(ready):
    ready.map(['a/**'], ['**'])
    code, lines = ready([
        task('1', 'a/1.py', more=['Produces: `make_part()`']),
        task('2', 'b/shared.py', more=['Calls make_part.']),
        task('3', 'b/*.py', more=['After Task 1.']),
        task('4', 'b/shared.py', 'a/4.py')])
    assert (code, lines) == (1, [
        'No tasks free together.',
        'Tied by b/shared.py: Tasks 2, 3, 4. Split it, or one owner.',
        'Task 1 ties Tasks 2, 3 (named or its output used). Land it first.',
        'One test target (a/**): Tasks 1, 4.', NOT_CHECKED])


def test_ties_stop_at_five_most_tasks_first(ready):
    pairs = [task(f'{number}{letter}', f'a/{number}.py') for number in range(1, 7) for letter in 'ab']
    lines = ready([*pairs, task('7', 'a/6.py')])[1]
    ties = [line for line in lines if line.startswith('Tied by')]
    assert len(ties) == 5 and ties[0] == 'Tied by a/6.py: Tasks 6a, 6b, 7. Split it, or one owner.'


def test_a_risky_task_ends_a_stretch_and_plain_batch_ignores_the_line(ready):
    ready.map()
    plain = [task(str(number), f'a/{number}.py') for number in range(1, 6)]
    risky = [*plain[:3], task('4', 'a/4.py', more=['**Risky: yes** - locks']), plain[4]]
    assert ready(risky) == (0, ['Free together: Tasks 1, 2, 3.', USUAL, NOT_CHECKED])
    assert ready([*plain[:1], task('2', more=['Risky: yes']), *plain[2:4]])[1][0] == (
        'Two only: Tasks 3, 4 (rarely worth it).')
    marked = [text + 'Batch: Task 3, Task 4\n' if text is plain[0] else text for text in plain]
    marked_risky = [marked[0], *risky[1:]]
    # refused for its untracked files, word for word the same either way
    assert ready(marked, form=()) == ready(marked_risky, form=())


def test_a_mention_puts_the_earlier_task_first_whichever_names_the_other(ready):
    ready.map()
    tasks = [task('1', 'a/1.py', more=['Deleted in Task 2.']), task('2', 'a/2.py', more=['After Task 1.']),
             task('3', 'a/3.py', more=['Calls make_part.']), task('4', 'a/4.py', more=['Produces: `make_part()`'])]
    assert ready(tasks) == (
        1, ['Two only: Tasks 2, 3 (rarely worth it).',
            'Task 4 ties Task 3 (named or its output used).',
            'Task 1 ties Task 2 (named or its output used). Land it first.', NOT_CHECKED])


def test_from_leaves_earlier_tasks_out(ready):
    ready.map()
    tasks = [task('1', 'a/1.py'), *(task(str(number), f'a/{number}.py', more=['Uses Task 1.']) for number in (2, 3, 4))]
    assert ready(tasks)[1][1] == (
        'Task 1 ties Tasks 2, 3, 4 (named or its output used). Land it first.')
    assert ready(tasks, '--from', '2') == (0, ['Free together: Tasks 2, 3, 4.', USUAL, NOT_CHECKED])
    unread = '### Task 1: a piece\n\n**Files:** `a/1.py`\n'  # done: its unread line is no gap
    assert ready([unread, *tasks[1:]], '--from', '2')[1] == ['Free together: Tasks 2, 3, 4.', USUAL, NOT_CHECKED]
    assert ready(tasks, '--from', '9') == (2, ['Task 9 is not in the plan plan.md.'])


def test_short_headings_with_plain_files_lines_are_compared(ready):
    ready.map()
    short = [f'### T{number}: a piece\n\nFiles: modify `a/{number}.py`;\ntests `a/test_{number}.py`.\n'
             for number in range(1, 5)]
    tied = '### T5: a piece\n\nFiles: modify `a/{4,9}.py`.\n'
    assert ready([task('1', 'a/1.py'), *short[1:], tied], '--from', 'T2') == (0, [
        'Free together: Tasks 2, 3, 4.', 'Tied by a/4.py: Tasks 4, 5. Split it, or one owner.', USUAL, NOT_CHECKED])


def test_short_form_ties_and_risky_tasks_are_held(ready):
    ready.map()

    def short(task_id, *more, mark=''):
        return '\n'.join([f'### T{task_id}: a piece{mark}', '', f'Files: modify `a/{task_id}.py`.', *more, ''])
    tied = [short(1, 'Interfaces (produces):', '- `make_part()`'), short(2, '', 'Calls make_part.'),
            short(3, '', 'After T2.')]
    assert ready(tied) == (1, [
        'No tasks free together.',
        'Task 1 ties Task 2 (named or its output used). Land it first.',
        'Task 2 ties Task 3 (named or its output used). Land it first.', NOT_CHECKED])
    risky = ['Risky (own review): T2 (locks),\nT4 (timing).\n', short(1), short(2), short(3), short(4),
             short(5, mark=' (Risky)'), short(6)]
    assert ready(risky) == (1, ['No tasks free together.', NOT_CHECKED])
    ranged = ready(['Risky: T1-T2\n', *risky[1:4]])
    assert ranged[1][0] == 'No tasks free together.' and ranged[1][1].endswith('First: Line 3: Risky: T1-T2')


@pytest.mark.parametrize(('risky', 'held', 'reported'), [
    ('Risky: T1 - history, 3.', '1', True), ('Risky: T1: history; 3.', '1', True),
    ('Risky: T1, and also 3.', '1', True),
    ('Risky:\n- T1\n- 2', '1', True), ('Risky:\n- T1\n\n- T2', '12', False), ('Risky: T1.\n\n- T2', '12', False),
    ('Risky: T1, T3.\n\nT2 is plain.', '13', False), ('## Risky tasks\n\nT1 and T2', '12', False),
    ('Risky: T1\n```\nT2\n```', '1', True)])
def test_a_risky_list_holds_each_task_or_is_reported(risky, held, reported):
    text = '\n'.join([risky, '', *(f'### T{number}: a piece\n' for number in (1, 2, 3))])
    named, unread = sessions_lanes.risky_lists(text, 1)
    assert (named, bool(unread)) == (set(held), reported)


def test_from_reads_a_risky_list_under_a_done_task_and_names_in_code_are_said(ready):
    ready.map()
    code = ['Interfaces, produces:', '```python', 'def make_part(): ...', '```']
    tasks = [task('1', 'a/1.py', more=['Risky: yes', '', 'Risky (locks): T3']), task('2', 'a/2.py', more=code),
             task('3', 'a/3.py'), task('4', 'a/4.py', more=code)]
    assert ready(tasks, '--from', '2') == (1, [
        'No tasks free together.', 'Produced names in a code block, not compared: Tasks 2, 4.', NOT_CHECKED])


def test_plain_batch_judges_a_short_mark(ready):
    def pair(use):
        return ['Batch: T1, T2\n', '### T1: a piece\n\nFiles: modify `a/0.py`.\nInterfaces, produces: `make_part()`\n',
                f'### T2: a piece\n\nFiles: modify `b/shared.py`.\n\n{use}\n']
    assert ready(pair('Alone.'), form=())[0] == 0
    code, lines = ready(pair('Calls make_part.'), form=())
    assert code == 1 and any('uses `make_part`' in line and 'which Task 1 produces' in line for line in lines)


def test_what_could_not_be_compared_is_said(ready):
    ready.map()
    code, lines = ready([task('1', 'a/1.py'), task('2'), task('3', 'a/3.py', more=['As the previous task.']),
                         '### Task 4: a piece\n\n**Files:** `a/4.py`\n'])
    assert code == 1 and lines[0] == 'No tasks free together.'
    assert '`previous task` names a task by its place; name the task by its id.' in lines[1]
    assert lines[2] == 'Left out, no Files list: Tasks 2, 4.'
    assert lines[3].startswith("Plan lines not read, so not compared: 1. First: Line ") and "Task 4's Files" in lines[3]


def test_no_stretch_across_a_task_without_files(ready):
    ready.map()
    code, lines = ready([task('1', 'a/1.py'), task('2'), task('3', 'a/3.py'), task('4', 'a/4.py')])
    assert (code, lines[0]) == (1, 'Two only: Tasks 3, 4 (rarely worth it).')


@pytest.mark.parametrize(('files', 'said'), [
    ('- Modify: `shared.py`', 'shared.py'), ('- Modify: `SK/shared.py`', 'SK/shared.py'),
    ('- Modify: `a/2.py`, b/shared.py', 'b/shared.py, not in backticks')])
def test_a_path_not_from_the_repo_root_is_said_and_never_free(ready, files, said):
    ready.map()
    short = f'### Task 2: a piece\n\n**Files:**\n{files}\n'
    assert ready([task('1', 'a/1.py'), short, task('3', 'b/shared.py')]) == (1, [
        'No tasks free together.', f'Paths not from the repo root, so not compared: 1. First: {said} (Task 2).',
        NOT_CHECKED])


def test_a_path_the_plan_creates_is_compared(ready):
    ready.map()
    made = '### Task 1: a piece\n\n**Files:**\n- Create: `new/one.py`\n'
    assert ready([made, task('2', 'new/one.py'), task('3', 'a/3.py'), task('4', 'a/4.py')], '--from', '2') == (
        0, ['Free together: Tasks 2, 3, 4.', USUAL, NOT_CHECKED])


def test_no_task_heading_read_and_a_risky_list_are_said(ready):
    assert ready(['### T1-T2: a piece\n'])[1][0].endswith('[letter]:": ### T1-T2: a piece')
    assert ready(['## T1: a piece\n']) == (2, ['No task headings read (### Task <number> or ### T<number>).'])
    ready.map()
    assert ready(['Risky (locks): T3\n', task('1', 'a/1.py')])[1][-2] == (
        "Risky lines not read (`Risky: yes`, in the task's section): 1. First: Line 3: Risky (locks): T3")


@pytest.mark.parametrize('words', [('--ready', '--lane-paths'), ('--from', '1'), ('--ready', '1', 'a..b')])
def test_options_of_another_form_are_usage(ready, words):
    assert ready([task('1', 'a/1.py')], *words, form=()) == (
        2, ['Usage: sessions.py batch <plan.md> --ready [--from <task id>]'])
