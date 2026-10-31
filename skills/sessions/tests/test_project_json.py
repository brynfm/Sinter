"""`project p<id> --json` and `projects --json` (spec docs/2026-10-17-project-report-and-tracker-design.md, plan
docs/2026-10-17-project-report-and-tracker.md): the facts a report or a tracker push copies, on the board's project
object; read-only, and nothing else rides on --json."""
import json

import pytest

from helpers import crew
from test_delivery_projects import dump, linked_setting, new_project, new_task, run

BOARD_KEYS = ['id', 'handle', 'name', 'lead', 'start', 'due', 'dueWhy', 'state', 'percent', 'done', 'counted',
              'elapsed', 'daysLeft', 'phases', 'closedAt', 'closedHow', 'docs', 'rank', 'history']
TASK_KEYS = {'id', 'handle', 'title', 'owner', 'phase', 'stage', 'createdAt', 'closedAt', 'closedHow', 'counted',
             'held', 'after'}


def setting(root, capsys):
    """linked_setting (p1: guns's j1 design done, j2 design; ships's j3 build after j2; guns's j4 in no project), then
    guns's j5 in p1's build, dropped; j3 also after j4 (outside the project), and j4 done."""
    linked_setting(root, capsys)
    new_task(root, capsys, 'Spare idea')
    run(root, capsys, 'job', '--project', 'p1', '--phase', 'build')
    run(root, capsys, 'job', 'j5', 'drop')
    run(root, capsys, 'job', 'j3', '--after', 'j2,j4')
    run(root, capsys, 'job', 'j4', 'done')


def test_project_json_carries_the_numbers_the_text_view_and_the_board_show(tmp_path, capsys):
    setting(tmp_path, capsys)
    found = json.loads(run(tmp_path, capsys, 'project', 'p1', '--json'))
    assert '33% done (1 of 3)' in run(tmp_path, capsys, 'project', 'p1')  # the dropped j5 is not counted
    assert (found['done'], found['counted'], found['percent']) == (1, 3, 33)
    [board] = json.loads(run(tmp_path, capsys, 'board', '--json'))['projects']
    for key in BOARD_KEYS[:-1]:
        assert found[key] == board[key], key
    assert list(found) == [*BOARD_KEYS, 'createdAt', 'tasks']
    assert found['createdAt']


def test_project_json_lists_every_task_with_its_whole_order(tmp_path, capsys):
    setting(tmp_path, capsys)
    tasks = {task['handle']: task for task in json.loads(run(tmp_path, capsys, 'project', 'p1', '--json'))['tasks']}
    assert sorted(tasks) == ['j1', 'j2', 'j3', 'j5']
    assert all(set(task) == TASK_KEYS for task in tasks.values())
    # every edge: an open target in the project, and a closed one outside it, each named and placed
    assert tasks['j3']['after'] == [
        {'handle': 'j2', 'title': 'Write the design', 'owner': 'guns', 'stage': 'intake', 'open': True},
        {'handle': 'j4', 'title': 'Unlinked', 'owner': 'guns', 'stage': 'done', 'open': False}]
    assert (tasks['j3']['held'], tasks['j2']['held']) == (True, False)
    assert (tasks['j3']['owner']['name'], tasks['j3']['phase']) == ('ships', 'build')
    assert (tasks['j5']['counted'], tasks['j5']['closedHow'], tasks['j1']['counted']) == (False, 'dropped', True)
    assert tasks['j1']['closedAt'] and tasks['j2']['closedAt'] is None


def test_project_json_history_is_complete(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    for number in range(11):
        run(tmp_path, capsys, 'project', 'p1', '--note', f'step {number}')
    history = json.loads(run(tmp_path, capsys, 'project', 'p1', '--json'))['history']
    assert [row['change'] for row in history] == ['new', *(f'step {number}' for number in range(11))]
    [board] = json.loads(run(tmp_path, capsys, 'board', '--json'))['projects']
    assert len(board['history']) == 10  # the board keeps its limit


def test_projects_json_lists_the_board_objects_in_the_text_order(tmp_path, capsys):
    crew(tmp_path)
    assert json.loads(run(tmp_path, capsys, 'projects', '--json')) == []
    new_project(tmp_path, capsys, name='Later', due='2026-12-20')
    new_project(tmp_path, capsys, name='Sooner', due='2026-11-20')
    found = json.loads(run(tmp_path, capsys, 'projects', '--json'))
    assert [project['name'] for project in found] == ['Sooner', 'Later']
    text = run(tmp_path, capsys, 'projects')
    assert text.index('Sooner') < text.index('Later')
    assert all(list(project) == BOARD_KEYS for project in found)
    run(tmp_path, capsys, 'project', 'p1', 'drop')
    assert [project['name'] for project in json.loads(run(tmp_path, capsys, 'projects', '--json', '--all'))] == [
        'Sooner', 'Later']


@pytest.mark.parametrize('argv', [
    ['project', 'p1', 'done', '--json'], ['project', 'new', 'Vault', '--json'],
    ['project', 'p1', '--due', '2026-12-02', '--why', 'audit moved', '--json'], ['project', '--json'],
    ['project', 'p1', '--note', 'a note', '--json'], ['project', 'p1', 'done', '--anyway', '--json']])
def test_json_takes_nothing_else(tmp_path, capsys, argv):
    crew(tmp_path)
    new_project(tmp_path, capsys)  # p1 exists and has no task: `p1 done` would succeed
    before = dump(tmp_path)
    out = json.loads(run(tmp_path, capsys, *argv, code=2))
    assert '--json takes nothing else' in out['error']
    assert dump(tmp_path) == before


def test_the_board_json_is_unchanged_by_the_factoring(tmp_path, capsys):
    linked_setting(tmp_path, capsys)
    [board] = json.loads(run(tmp_path, capsys, 'board', '--json'))['projects']
    assert list(board) == BOARD_KEYS
