"""testing.py done-when: each task of a plan or brief names how it is proven (a command with its exit code, a file
path, a number); list items naming none are flagged; a task with no proof at all exits 1."""
import pytest

import testing_done_when


@pytest.mark.parametrize('item', [
    '- `python testing.py run --since BASE` exits 0',
    '- red: `pytest tests/x` fails, then green',
    '- edit `sinterlib/location.py`',
    '- New module install_doc.py renders the section',
    '- the body stays under 3000 chars',
])
def test_an_item_naming_a_command_and_exit_a_file_or_a_number_is_proven(item):
    assert flagged_items(item) == []


def flagged_items(item: str) -> list:
    """The flagged items of one task holding this item."""
    return [flag.text for unit in testing_done_when.units(f'### Task 1: x\n{item}\n') for flag in unit.flagged]


@pytest.mark.parametrize('item', [
    '- handle edge cases',
    '- run `pytest -q` until happy',
    '- [ ] **Step 2:** implement',
    '- Consumes: Task 1 output',
])
def test_a_vague_item_is_flagged(item):
    assert flagged_items(item) == [item]


@pytest.mark.parametrize('item', [
    '- [ ] **Step 4:** green `--one`; targeted `--since <BASE>`.',
    '- [ ] **Step 5:** commit.',
])
def test_a_flag_command_with_an_exit_word_or_a_bare_commit_step_is_not_flagged(item):
    assert flagged_items(item) == []


def test_a_continuation_line_joins_its_item():
    text = '## Item 2\n- New module renders the section\n  into `sinterlib/install_doc.py`\n'
    assert [unit.flagged for unit in testing_done_when.units(text)] == [[]]


def test_fenced_code_is_not_an_item():
    text = '### Task 1: x\n- edit `a.py`\n```\n- handle edge cases\n```\n'
    assert [unit.flagged for unit in testing_done_when.units(text)] == [[]]


def test_sections_outside_tasks_are_skipped_when_the_plan_has_tasks():
    text = '## Global Constraints\n- be careful\n### Task 1: x\n- edit `a.py`\n'
    assert [unit.title for unit in testing_done_when.units(text)] == ['Task 1: x']


def test_a_brief_without_task_headings_checks_each_section():
    text = '# Brief\n## Why\nprose only\n## Item 1\n- edit `a.py`\n## Item 2\n- be robust\n'
    assert [unit.title for unit in testing_done_when.units(text)] == ['Item 1', 'Item 2']


def test_a_brief_background_section_is_not_a_task():
    text = '## Why\n1. gaps nobody checks\n## Report (reply text)\n- status and concerns\n## Item 1\n- edit `a.py`\n'
    assert [unit.title for unit in testing_done_when.units(text)] == ['Item 1']


def run(repo, text: str):
    repo.write('plan.md', text)
    return repo.cli('done-when', 'plan.md')


def test_a_task_whose_every_item_is_vague_exits_1(repo):
    result = run(repo, '### Task 1: x\n- edit `a.py`\n### Task 2: y\n- handle edge cases\n- make it robust\n')
    assert result.code == 1 and 'NO PROOF  Task 2: y' in result.out, result.out


def test_a_task_with_one_proven_item_passes_and_flags_the_vague_one(repo):
    result = run(repo, '### Task 1: x\n- edit `a.py`\n- handle edge cases\n')
    assert result.code == 0 and 'L3 - handle edge cases' in result.out, result.out


def test_a_file_with_no_items_exits_2(repo):
    result = run(repo, '# Plan\nprose only\n')
    assert result.code == 2 and 'no list items' in result.err, result.out + result.err


def test_a_missing_file_exits_2(repo):
    assert repo.cli('done-when', 'none.md').code == 2
