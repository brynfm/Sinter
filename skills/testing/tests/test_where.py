"""testing.py where: what the record says the tests cost, the largest cause, and the offer's answer. Tmp repo and record
folder only."""
import json
import os
import re
from datetime import timedelta

import pytest

import testing
import testing_fold
import testing_where
from test_record import NOW, checked_line, run_line, stamp, write_lines
from test_worth import junit


@pytest.fixture
def project(repo, simple_map, monkeypatch):
    monkeypatch.setenv('SINTER_TESTS_NOW', stamp(NOW))
    repo.write_map(simple_map())
    for name in ('tests/test_slow.py', 'tests/test_quick.py'):
        repo.write(name)
    repo.commit()
    return repo


def record(project, *lines, tail=b''):
    folder = testing.record_dir(project.path, os.environ)
    write_lines(folder, list(lines), tail)
    return folder


def found(project):
    return json.loads(project.cli('where', '--json').out)


def test_what_passed_before_in_the_job_is_counted_once_per_file(project):
    """Faults: a repeat is invented where no job is known or by another session's run on the same commit, a narrowed run
    counts as the whole target, a failed run as a pass, or the time no job is known for goes unsaid."""
    record(project,
           {**run_line('a', 5, 60), 'job': 'j1', 'files': ['x', 'y']},
           {**run_line('a', 4, 100), 'job': 'j1', 'files': ['y', 'z']},
           {**run_line('a', 3, 20, passed=False), 'job': 'j1'}, {**run_line('a', 2.5, 20), 'job': 'j1', 'files': ['w']},
           {**run_line('a', 2, 100), 'job': 'j2', 'files': ['x']},
           {**run_line('b', 2, 50), 'head': '1' * 40}, {**run_line('b', 1, 50), 'head': '1' * 40},
           {'kind': 'job-run', 'time': stamp(NOW), 'job': 'j3', 'head': '1' * 40, 'failed': {},
            'who': {'session': None, 'pid': None}},
           {**run_line('b', 0.5, 100), 'head': '1' * 40, 'who': {'session': 'another', 'pid': None}})
    result = found(project)
    assert result['again'] == pytest.approx((50 + 50) / 500) and result['no_job'] == pytest.approx(100 / 500)


def test_no_minute_counts_twice_and_a_damaged_line_costs_only_itself(project):
    """Faults: a full run's line adds what its targets' lines already say; a torn line, one without a time, one from
    before the days asked for or one of a million years stops the command or moves the figures."""
    full = {**run_line('full', 1, 1800), 'time': stamp(NOW - timedelta(days=1))}
    inside = {**run_line('b', 1, 600), 'time': stamp(NOW - timedelta(days=1) + timedelta(seconds=1200))}
    record(project, run_line('a', 1, 1200), inside, full, run_line('a', 3, 1800), run_line('a', 60, 9e4),
           run_line('a', 1, 1e15), {**run_line('full', 1, 0), 'whole_reuse': True, 'time': stamp(NOW)},
           {'kind': 'run', 'target': 'a'}, {**run_line('a', 1), 'seconds': 'x'}, {**run_line('a', 1), 'files': [None]},
           tail=b'{"kind": "run", "tar')
    result = found(project)
    assert (result['days'], round(result['minutes'])) == (2, 30), result
    assert result['full'] == pytest.approx(0.5, abs=0.01), result


def test_a_target_beside_the_full_command_counts_when_it_ran_on_its_own(project, simple_map):
    """Faults: its own runs vanish and the project hears there is nothing to gain; or the full command's line, which
    holds it, counts it a second time; a Codex chat's line counts twice, from its tree and folded into the record."""
    data = simple_map()
    data['full'].update(command=['{python}', '-c', ''], covers='all')
    data['targets'][0]['beside'] = True
    project.write_map(data)
    chat = testing_fold.marked(run_line('b', 3, 600))
    record(project, run_line('a', 2, 3000), run_line('full', 1, 1200), run_line('a', 1, 600), chat)
    write_lines(project.path.joinpath(*testing_fold.TREE_PARTS), [chat])
    result = found(project)
    assert (result['days'], round(result['minutes'] * 3)) == (3, 80), result
    assert result['chat'] == pytest.approx(600 / 4800), result


@pytest.mark.parametrize('minutes, reports, words', [
    (20, 'tests.test_slow', 'nothing to gain'), (200, None, 'report their times'),
    (200, 'cargo', 'spread over many small things'),
    (200, 'tests.test_slow', 'slowest test files take 200')])
def test_the_verdict_names_what_to_do_in_words_a_person_reads(project, minutes, reports, words):
    """Faults: a small project is offered work that cannot pay; a cause is guessed without reports, or reports are asked
    for that are there; the person who decides gets the map's words."""
    folder = record(project, run_line('a', 1, minutes * 60))
    if reports:
        junit(folder, 'a', (reports, 'test_x', 90), ('tests.test_quick', 'test_y', 10))
    line = project.cli('where').out.splitlines()[-1]
    assert words in line and f'{minutes} minutes a day' in line, line
    assert not re.search(r'junit|full_on|target|job|`|_', line), line


def test_an_answer_outlives_the_trim_and_comes_back_only_when_due(project, monkeypatch):
    """Fault: the owner said no and is asked again at every check, or said later and never again."""
    def offered(days, minutes):
        moment = NOW + timedelta(days=days)
        monkeypatch.setenv('SINTER_TESTS_NOW', stamp(moment))
        ran = {**run_line('a', seconds=minutes * 60), 'time': stamp(moment - timedelta(hours=1))}
        testing._append_lines(folder, [ran])
        testing.rebuild_status(folder, None, project.path, moment)
        return found(project)['offer']

    folder = record(project, checked_line(1))
    assert offered(0, 100)
    assert project.cli('where', '--answer', 'later').code == 2  # no reason given
    assert project.cli('where', '--answer', 'later', '--why', 'after the release').code == 0
    assert not offered(testing_where.LATER_DAYS - 1, 100) and offered(testing_where.LATER_DAYS, 100)
    assert project.cli('where', '--answer', 'no', '--why', 'fast enough').code == 0
    assert not offered(200, 190) and offered(400, 210)


def test_a_codex_chat_gets_the_whole_line_and_nothing_a_shell_would_run(project, monkeypatch):
    """Faults: a chat records an answer nobody gave; the line it hands over runs words of its own in the user's
    terminal, or has to be put together by hand."""
    folder = record(project, run_line('a', 1, 6000))
    monkeypatch.setenv('CODEX_THREAD_ID', 'x')
    before = (folder / 'runs.jsonl').read_bytes()
    result = project.cli('where', '--answer', 'no', '--why', 'not $(del x) "; `y` \u201c& now')
    folder_line, line = result.err.splitlines()[-2:]
    assert folder_line == f'cd "{project.path.as_posix()}"' and result.code == 2
    assert (folder / 'runs.jsonl').read_bytes() == before
    assert line.endswith('where --answer no --why "not (del x) ; y now"') and 'python' in line, line
    assert project.cli('where').code == 0  # reading is no answer
