"""The map's first look: cheap checks before a heavy run joins the queue."""
import pytest
from test_run import project, script  # noqa: F401  (fixture)


@pytest.fixture
def looked(project):  # noqa: F811
    """`a` is a heavy target; look.py is the first look, its exit code the file's last line."""
    project.data['targets'][0]['budget_seconds'] = 600
    project.data['first_look'] = [['{python}', 'docs/look.py']]
    project.set_map()

    def look(code: int) -> None:
        project.repo.write('docs/look.py', script('look', code=code))
    look(1)
    project.repo.commit()
    project.repo.write('a/x.py', 'changed\n')
    project.look = look
    return project


def test_a_failing_look_ends_a_heavy_run_before_anything_runs_or_is_recorded(looked):
    result = looked.run('--since', 'HEAD', '--job', 'j1')
    assert result.code == 1 and 'first-look failed' in result.out, result.out
    assert looked.ran() == ['look'] and looked.lines() == []
    looked.look(0)
    assert looked.run('--since', 'HEAD', '--job', 'j1').code == 0  # not the job's one run yet
    assert looked.ran() == ['look', 'look', 'a']


@pytest.mark.parametrize('how', ['option', 'broken', 'light', 'nested'])
def test_a_look_never_holds_these_runs(looked, how, monkeypatch):
    options = ['--no-first-look'] if how == 'option' else []
    if how == 'broken':
        looked.look(4)
    elif how == 'light':
        looked.data['targets'][0]['budget_seconds'] = 5
        looked.set_map()
    elif how == 'nested':
        monkeypatch.setattr('testing_turn.nested', lambda env: True)
    result = looked.run('--since', 'HEAD', *options)
    assert result.code == 0 and looked.ran() == (['look', 'a'] if how == 'broken' else ['a']), result.out


def test_a_run_with_a_place_in_the_queue_does_not_look_again(looked):
    """Fault: each retry of a waiting run spends up to a minute of its reserved turn on the same look."""
    import testing_queue
    import testing_turn
    queue = testing_queue.Queue(testing_turn.folder(testing_turn.os.environ))
    ticket = queue.join(testing_turn.worktree_key(looked.repo.path), 1.0)
    testing_queue._release(ticket.fd)
    result = looked.run('--since', 'HEAD')
    assert result.code == 0 and looked.ran() == ['a'], result.out
