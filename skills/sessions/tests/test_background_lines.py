"""j475: each background task (a run_in_background shell, a Monitor) shows under its session on the board: what it is,
since when, and done, failed or stopped once it ends. Source: the Stop hook's `background_tasks` (j291 saves it), the
end state from the transcript's task-notification. Black box: hook in, board JSON out."""
import io
import json
from datetime import timedelta

import pytest

import sessions
from helpers import NOW, project, SID_B
from sessions_base import _stamp, BACKGROUND_BUSY_MINUTES, BACKGROUND_ENDED_MINUTES
from test_background_busy import idle_ships, scene, ships

SHELL = {'id': 'bk2x9q7mf', 'type': 'shell', 'status': 'running', 'description': 'full test tier',
         'command': 'python -m pytest tests'}
MONITOR = {'id': 'bm4h1z8pd', 'type': 'monitor', 'status': 'running', 'description': 'watch the deploy log',
           'command': 'tail -f deploy.log'}
AGENT = {'id': 'a9f3c2d1e8b7a6f5', 'type': 'subagent', 'status': 'running', 'description': 'task review',
         'agent_type': 'lean-worker'}


def stop(root, monkeypatch, tasks, at, transcript=None):
    """ships's Stop hook as Claude Code feeds it, its transcript at `transcript` (a path) or none."""
    hook = {'session_id': SID_B, 'transcript_path': str(transcript or ''), 'cwd': str(project(root)),
            'hook_event_name': 'Stop', 'stop_hook_active': False, 'background_tasks': tasks, 'session_crons': []}
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(json.dumps(hook).encode('utf-8'))))
    return sessions.main(['background', '--hook'], {'CLAUDE_CONFIG_DIR': str(root)}, at)


def transcript(root, *lines):
    """A transcript of (minutes before NOW, text) records, as Claude Code writes them: one JSON object a line."""
    path = root / 'transcript.jsonl'
    with path.open('a', encoding='utf-8') as out:
        for minutes, text in lines:
            out.write(json.dumps({'type': 'user', 'timestamp': _stamp(NOW - timedelta(minutes=minutes)),
                                  'message': {'role': 'user', 'content': text}}) + '\n')
    return path


def started(task_id):
    return f'Command running in background with ID: {task_id}. Output is being written to: x/{task_id}.output'


def notified(task_id, status):
    return (f'<task-notification>\n<task-id>{task_id}</task-id>\n<output-file>x/{task_id}.output</output-file>\n'
            f'<status>{status}</status>\n<summary>Background command finished</summary>\n</task-notification>')


def at(minutes):
    return NOW - timedelta(minutes=minutes)


def line(what, kind, state, since, ended=None):
    return {'what': what, 'kind': kind, 'state': state, 'since': _stamp(at(since)),
            'endedAt': None if ended is None else _stamp(at(ended))}


# -- running ---------------------------------------------------------------------------------------------------------

def test_a_running_shell_shows_with_its_start_from_the_transcript(tmp_path, monkeypatch, capsys):
    scene(tmp_path, minutes=40)
    path = transcript(tmp_path, (52, started(SHELL['id'])))
    assert stop(tmp_path, monkeypatch, [SHELL], at(40), path) == 0
    assert capsys.readouterr().out == ''
    row = ships(tmp_path)
    assert row['background'] == [line('full test tier', 'shell', 'running', 52)]
    assert (row['backgroundRunning'], row['isBusy']) == (1, True)


def test_no_transcript_the_first_stop_that_saw_it_is_its_start_and_later_stops_keep_it(tmp_path, monkeypatch):
    scene(tmp_path, minutes=40)
    stop(tmp_path, monkeypatch, [SHELL], at(90))
    stop(tmp_path, monkeypatch, [SHELL, MONITOR], at(40))
    assert ships(tmp_path)['background'] == [line('watch the deploy log', 'monitor', 'running', 40),
                                             line('full test tier', 'shell', 'running', 90)]


def test_a_background_agent_holds_the_session_busy_but_gets_no_line_its_box_shows_it(tmp_path, monkeypatch):
    scene(tmp_path, minutes=40)
    stop(tmp_path, monkeypatch, [AGENT], at(40))
    row = ships(tmp_path)
    assert (row['isBusy'], row['background'], row['backgroundRunning']) == (True, [], 0)


def test_the_command_stands_in_for_a_missing_description_one_line_cut_short(tmp_path, monkeypatch):
    scene(tmp_path, minutes=40)
    task = dict(SHELL, description='', command='python -m pytest \\\n  ' + 'tests/' * 40)
    stop(tmp_path, monkeypatch, [task], at(40))
    what = ships(tmp_path)['background'][0]['what']
    assert '\n' not in what and what.startswith('python -m pytest \\ tests/') and len(what) <= 80
    assert what.endswith('…')


def test_a_list_from_an_earlier_idle_period_shows_no_running_line(tmp_path, monkeypatch):
    scene(tmp_path, minutes=40)
    stop(tmp_path, monkeypatch, [SHELL], at(90))  # a later turn ended with no Stop hook
    assert ships(tmp_path)['background'] == []


def test_a_run_past_the_busy_bound_shows_no_running_line(tmp_path, monkeypatch):
    idle = BACKGROUND_BUSY_MINUTES + 5
    scene(tmp_path, minutes=idle)
    stop(tmp_path, monkeypatch, [SHELL], at(idle))
    assert ships(tmp_path)['background'] == []


# -- ended -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('status, state', [('completed', 'done'), ('failed', 'failed'), ('stopped', 'stopped'),
                                           ('killed', 'stopped')])
def test_a_task_gone_from_the_next_stop_shows_its_end_from_its_notification(tmp_path, monkeypatch, status, state):
    scene(tmp_path, minutes=5)
    path = transcript(tmp_path, (30, started(SHELL['id'])))
    stop(tmp_path, monkeypatch, [SHELL], at(25), path)
    transcript(tmp_path, (8, notified(SHELL['id'], status)))
    stop(tmp_path, monkeypatch, [], at(5), path)
    row = ships(tmp_path)
    assert row['background'] == [line('full test tier', 'shell', state, 30, ended=5)]
    assert (row['backgroundRunning'], row['isBusy']) == (0, False)


def test_no_notification_found_it_reads_ended(tmp_path, monkeypatch):
    scene(tmp_path, minutes=5)
    stop(tmp_path, monkeypatch, [SHELL], at(25))
    stop(tmp_path, monkeypatch, [], at(5))
    assert ships(tmp_path)['background'] == [line('full test tier', 'shell', 'ended', 25, ended=5)]


def test_one_ends_while_another_runs_both_show_running_first(tmp_path, monkeypatch):
    scene(tmp_path, minutes=5)
    stop(tmp_path, monkeypatch, [SHELL, MONITOR], at(25))
    stop(tmp_path, monkeypatch, [MONITOR], at(5))
    assert ships(tmp_path)['background'] == [line('watch the deploy log', 'monitor', 'running', 25),
                                             line('full test tier', 'shell', 'ended', 25, ended=5)]


def test_an_ended_line_shows_while_busy_and_goes_after_its_window(tmp_path, monkeypatch):
    scene(tmp_path, minutes=5)
    stop(tmp_path, monkeypatch, [SHELL], at(BACKGROUND_ENDED_MINUTES + 30))
    stop(tmp_path, monkeypatch, [], at(BACKGROUND_ENDED_MINUTES + 1))
    assert ships(tmp_path)['background'] == []


def test_an_ended_line_is_pruned_from_the_saved_file_after_its_window(tmp_path, monkeypatch):
    scene(tmp_path, minutes=5)
    stop(tmp_path, monkeypatch, [SHELL], at(80))
    stop(tmp_path, monkeypatch, [], at(60))
    stop(tmp_path, monkeypatch, [], at(5))
    from sessions_background import BACKGROUND_DIR
    assert not (project(tmp_path) / BACKGROUND_DIR / f'{SID_B}.json').exists()


# -- damage never breaks the save, nor the board ---------------------------------------------------------------------

def test_a_damaged_transcript_falls_back(tmp_path, monkeypatch):
    scene(tmp_path, minutes=40)
    path = tmp_path / 'transcript.jsonl'
    path.write_bytes(b'\xff\xfe{not json\n' + json.dumps({'timestamp': 'nonsense', 'x': SHELL['id']}).encode() + b'\n')
    assert stop(tmp_path, monkeypatch, [SHELL], at(40), path) == 0
    assert ships(tmp_path)['background'] == [line('full test tier', 'shell', 'running', 40)]


def test_a_file_saved_before_j475_still_counts_and_shows_no_lines(tmp_path):
    scene(tmp_path, minutes=40)
    from sessions_background import BACKGROUND_DIR
    saved = project(tmp_path) / BACKGROUND_DIR / f'{SID_B}.json'
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps({'running': 1, 'at': _stamp(at(40))}), encoding='utf-8')
    row = ships(tmp_path)
    assert (row['isBusy'], row['background'], row['backgroundRunning']) == (True, [], 0)


def test_a_closed_or_damaged_entry_in_the_saved_file_is_skipped(tmp_path, monkeypatch):
    scene(tmp_path, minutes=40)
    stop(tmp_path, monkeypatch, [SHELL], at(40))
    from sessions_background import BACKGROUND_DIR
    saved = project(tmp_path) / BACKGROUND_DIR / f'{SID_B}.json'
    data = json.loads(saved.read_text(encoding='utf-8'))
    data['tasks'].append({'id': 7, 'what': None})
    data['ended'] = ['nonsense']
    saved.write_text(json.dumps(data), encoding='utf-8')
    assert ships(tmp_path)['background'] == [line('full test tier', 'shell', 'running', 40)]


def test_a_closed_sessions_leftover_file_goes_at_another_sessions_stop_once_past_the_busy_bound(tmp_path, monkeypatch):
    # review m3 (j291): no file kept forever, though a closed session never runs its own Stop again
    from sessions_background import BACKGROUND_DIR
    scene(tmp_path, minutes=40)
    folder = project(tmp_path) / BACKGROUND_DIR
    folder.mkdir(parents=True, exist_ok=True)
    old, recent = folder / f'{"1" * 8}-0000-4000-8000-{"0" * 12}.json', folder / f'{"2" * 8}-0000-4000-8000-{"0" * 12}.json'
    old.write_text(json.dumps({'running': 1, 'at': _stamp(at(45 + BACKGROUND_BUSY_MINUTES))}), encoding='utf-8')
    recent.write_text(json.dumps({'running': 1, 'at': _stamp(at(50))}), encoding='utf-8')
    (folder / 'notes.txt').write_text('not ours', encoding='utf-8')
    stop(tmp_path, monkeypatch, [SHELL], at(40))
    names = sorted(path.name for path in folder.iterdir())
    assert names == sorted([recent.name, 'notes.txt', f'{SID_B}.json']), names


def test_a_later_line_quoting_the_task_id_does_not_hide_its_notification(tmp_path, monkeypatch):
    # real run 2026-12-11: the session's own grep output quoted `<task-id>ID</task-id>` after the notification
    scene(tmp_path, minutes=5)
    stop(tmp_path, monkeypatch, [SHELL], at(25))
    path = transcript(tmp_path, (9, notified(SHELL['id'], 'failed')),
                      (7, f'grep found <task-id>{SHELL["id"]}</task-id> completed'))
    stop(tmp_path, monkeypatch, [], at(5), path)
    assert ships(tmp_path)['background'][0]['state'] == 'failed'


# -- j791 T3: a job run's line stays; only its place frees -----------------------------------------------------------

def test_a_job_run_seen_at_two_stops_keeps_its_line_and_start_and_its_place_stays_free(tmp_path, monkeypatch):
    from test_background_busy import coordinator_view, JOB_RUN
    from test_plan_advance import setting
    setting(tmp_path, at_once=1)
    idle_ships(tmp_path, 40)
    stop(tmp_path, monkeypatch, [JOB_RUN], at(90))
    stop(tmp_path, monkeypatch, [JOB_RUN], at(40))  # each Stop reads the command again
    row = coordinator_view(tmp_path)
    assert row['background'] == [line('job run', 'shell', 'running', 90)]
    assert (row['isBusy'], row['countsAsWorking'], row['place']) == (True, False, None)
