"""The job, jobs and gates commands, and the mod's events (spec 2026-10-15 "Stage 2": Commands, R30)."""
import json
import os
import time

import sessions
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_D, cli, crew, event_file, jobs_of, link_folder, me, project, \
    refuse_database, write_record

ME = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
SHIPS = {'CLAUDE_CODE_SESSION_ID': SID_B, 'CLAUDE_PID': '101'}


def run(root, *argv):
    return cli(root, *argv, **ME)


def test_agent_seen_keeps_the_strongest_pair_on_the_current_job(tmp_path, capsys):
    crew(tmp_path)
    assert run(tmp_path, 'job', 'new', 'Build') == 0
    for seen, expected in (('sonnet medium', ('sonnet', 'medium')), ('opus high', ('opus', 'high')),
                           ('sonnet max', ('opus', 'high')), ('claude-opus-5-5 xhigh', ('opus', 'xhigh')),
                           ('opus', ('opus', 'xhigh')), ('other-model high', ('opus', 'xhigh')),
                           ('fable', ('fable', None)), ('opus max', ('fable', None))):
        assert run(tmp_path, 'job', '--agent-seen', seen) == 0
        [only] = jobs_of(tmp_path)
        assert (only['model'], only['effort']) == expected, seen


def test_agent_seen_with_no_current_job_does_nothing(tmp_path, capsys):
    crew(tmp_path)
    assert run(tmp_path, 'job', '--agent-seen', 'opus high') == 0
    assert jobs_of(tmp_path) == []


def test_agent_seen_takes_nothing_else(tmp_path, capsys):
    crew(tmp_path)
    assert run(tmp_path, 'job', '--agent-seen', 'opus', '--stage', 'build') == 2


def test_an_event_file_moves_the_job_and_is_deleted(tmp_path, capsys):
    crew(tmp_path)
    path = event_file(tmp_path, {'kind': 'skill', 'skill': 'superpowers:brainstorming', 'args': 'Jobs on the board'})
    assert run(tmp_path, 'job', '--event-file', str(path)) == 0
    assert capsys.readouterr().out.strip() == 'j1: new at spec'
    assert not path.exists()
    assert [(j['title'], j['stage'], j['current']) for j in jobs_of(tmp_path)] == [('Jobs on the board', 'spec', 1)]


def test_an_event_file_outside_the_events_folder_is_refused_and_left_alone(tmp_path, capsys):
    crew(tmp_path)
    path = tmp_path / 'elsewhere.json'
    path.write_text('{"kind": "skill", "skill": "brainstorming"}', encoding='utf-8')
    assert run(tmp_path, 'job', '--event-file', str(path)) == 2
    assert path.exists() and 'events' in capsys.readouterr().out


def test_an_event_that_is_no_event_changes_nothing_and_is_deleted(tmp_path, capsys):
    crew(tmp_path)
    path = event_file(tmp_path, {'kind': 'nothing'})
    assert run(tmp_path, 'job', '--event-file', str(path)) == 0
    assert 'nothing changed' in capsys.readouterr().out and not path.exists()


def test_an_event_left_a_day_ago_is_swept_by_the_next(tmp_path):
    crew(tmp_path)
    old = event_file(tmp_path, {'kind': 'skill', 'skill': 'x'}, '1791136810000-a1b2.json')
    other = event_file(tmp_path, {}, 'settings.json')
    for path in (old, other):
        os.utime(path, (time.time() - 2 * 86400,) * 2)
    run(tmp_path, 'job', '--event-file', str(event_file(tmp_path, {'kind': 'skill', 'skill': 'x'})))
    assert not old.exists() and other.exists()


def test_an_events_folder_that_is_a_link_is_refused_and_left_alone(tmp_path, capsys):
    crew(tmp_path)
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    old, mine = elsewhere / '1791136810000-a1b2.json', elsewhere / '1791316810000-a1b2.json'
    for path in (old, mine):
        path.write_text('{"kind": "skill", "skill": "x"}', encoding='utf-8')
    os.utime(old, (time.time() - 2 * 86400,) * 2)
    events = project(tmp_path) / '.claude' / 'session-roles' / 'events'
    events.parent.mkdir(parents=True, exist_ok=True)
    link_folder(events, elsewhere)
    assert run(tmp_path, 'job', '--event-file', str(events / mine.name)) == 1
    assert 'is a link' in capsys.readouterr().out and old.exists() and mine.exists()


def test_a_busy_database_leaves_the_event_for_the_mods_retry(tmp_path, monkeypatch):
    crew(tmp_path)
    path = event_file(tmp_path, {'kind': 'skill', 'skill': 'brainstorming'})
    refuse_database(monkeypatch)
    assert run(tmp_path, 'job', '--event-file', str(path)) == 2
    assert path.exists()


def test_an_event_after_a_clear_moves_the_job_of_the_sessions_row(tmp_path, capsys):
    crew(tmp_path)
    sessions.run_register(tmp_path, me(tmp_path), NOW, 'guns: the guns')  # its record carries its process
    run(tmp_path, 'job', 'new', 'Fit the gun')
    write_record(tmp_path, 100, SID_D)  # /clear: the same process under a new conversation id
    capsys.readouterr()
    path = event_file(tmp_path, {'kind': 'skill', 'skill': 'writing-plans'})
    assert cli(tmp_path, 'job', '--event-file', str(path), CLAUDE_CODE_SESSION_ID=SID_D, CLAUDE_PID='100') == 0
    assert capsys.readouterr().out.strip() == 'j1: intake -> plan'
    assert len(jobs_of(tmp_path)) == 1


def test_job_shows_the_current_job_and_a_handle_shows_any_job_with_its_history(tmp_path, capsys):
    crew(tmp_path)
    run(tmp_path, 'job', '--event-file', str(event_file(tmp_path, {'kind': 'skill', 'skill': 'brainstorming',
                                                                     'args': 'A'})))
    capsys.readouterr()
    assert run(tmp_path, 'job') == 0
    assert capsys.readouterr().out.strip() == 'j1  spec  A  (current; under a minute in spec; your request)'
    assert run(tmp_path, 'job', 'j1') == 0
    out = capsys.readouterr().out
    assert out.startswith('j1  spec  A  (guns; current;')  # a handle names its owner (P10)
    assert '   history:\n   2026-10-06 20:00  spec  mod  new' in out


def test_job_with_no_current_job_says_so(tmp_path, capsys):
    crew(tmp_path)
    assert run(tmp_path, 'job') == 0
    assert capsys.readouterr().out.strip() == 'No current job.'


def test_the_session_corrects_the_stage_in_any_direction_and_history_says_by_session(tmp_path):
    crew(tmp_path)
    run(tmp_path, 'job', 'new', 'Fit the gun')
    assert run(tmp_path, 'job', '--stage', 'review') == 0
    assert run(tmp_path, 'job', 'j1', '--stage', 'spec') == 0
    with sessions._reading(project(tmp_path)) as conn:
        assert [(h['stage'], h['by']) for h in store.history(conn, 1)] == [
            ('intake', 'session'), ('intake', 'command'), ('review', 'session'), ('spec', 'session')]  # j478 B: current
    assert run(tmp_path, 'job', '--stage', 'done') == 2


def test_new_current_done_drop_and_merge_follow_the_current_job_rules(tmp_path):
    crew(tmp_path)
    for title in ('First', 'Second', 'Third'):
        run(tmp_path, 'job', 'new', title)
    assert run(tmp_path, 'job', 'j1', 'current') == 0
    assert run(tmp_path, 'job', 'done') == 0  # j1 done: of the set-aside jobs, j3 (the higher id at one time) current
    assert run(tmp_path, 'job', 'j3', '--merge', 'j2') == 0  # j3 merged into j2, now current
    rows = {j['id']: j for j in jobs_of(tmp_path)}
    assert (rows[1]['closed_how'], rows[3]['closed_how'], rows[2]['current']) == ('done', 'merged', 1)
    assert run(tmp_path, 'job', 'drop') == 0
    assert [j['closed_how'] for j in jobs_of(tmp_path)] == ['done', 'dropped', 'merged']


def test_a_handle_that_is_not_an_open_job_of_yours_changes_nothing(tmp_path):
    crew(tmp_path)
    run(tmp_path, 'job', 'new', 'Mine')
    run(tmp_path, 'job', 'done')
    cli(tmp_path, 'job', 'new', 'Theirs', **SHIPS)
    before = jobs_of(tmp_path)
    assert run(tmp_path, 'job', 'j1', 'current') == 2
    assert run(tmp_path, 'job', 'j2', 'drop') == 2
    assert run(tmp_path, 'job', 'j9', 'drop') == 2
    assert run(tmp_path, 'job', 'new', 'X', 'extra') == 2
    assert jobs_of(tmp_path) == before


def test_a_job_merged_into_itself_or_a_job_not_yours_is_refused(tmp_path):
    crew(tmp_path)
    run(tmp_path, 'job', 'new', 'Mine')
    cli(tmp_path, 'job', 'new', 'Theirs', **SHIPS)
    assert run(tmp_path, 'job', '--merge', 'j1') == 2
    assert run(tmp_path, 'job', '--merge', 'j2') == 2
    assert [j['closed_at'] for j in jobs_of(tmp_path)] == [None, None]


def test_the_title_changes_by_the_session(tmp_path):
    crew(tmp_path)
    run(tmp_path, 'job', 'new', 'Old')
    assert run(tmp_path, 'job', '--title', 'New name') == 0
    assert jobs_of(tmp_path)[0]['title'] == 'New name'


def test_jobs_lists_mine_or_everyones_open_and_the_closed_since_a_date(tmp_path, capsys):
    crew(tmp_path)
    run(tmp_path, 'job', 'new', 'Mine')
    cli(tmp_path, 'job', 'new', 'Theirs', **SHIPS)
    run(tmp_path, 'job', 'new', 'Finished')
    run(tmp_path, 'job', 'done')
    capsys.readouterr()
    run(tmp_path, 'jobs')
    assert [line.split('  ')[2] for line in capsys.readouterr().out.splitlines()] == ['Mine']
    run(tmp_path, 'jobs', '--all')
    out = capsys.readouterr().out
    assert {line.split('  ')[2] for line in out.splitlines()} == {'Mine', 'Theirs'}
    assert '(guns;' in out and '(ships;' in out  # owners by the board's names, not ids (plan review P10)
    run(tmp_path, 'jobs', '--closed', '--since', '2026-10-06')
    assert 'Finished' in capsys.readouterr().out
    run(tmp_path, 'jobs', '--closed', '--since', '2026-10-08')
    assert capsys.readouterr().out.strip() == 'No jobs.'
    assert run(tmp_path, 'jobs', '--since', '2026-10-06') == 2


def test_gates_are_listed_set_and_cleared_and_a_bad_pattern_refused(tmp_path, capsys):
    crew(tmp_path)
    assert run(tmp_path, 'gates') == 0
    assert capsys.readouterr().out.strip() == 'Gate patterns: none.'
    assert run(tmp_path, 'gates', '--set', r'Scripts[\\/]netcheck\.ps1\b', '--set', 'gate2') == 0
    capsys.readouterr()
    run(tmp_path, 'gates')
    assert capsys.readouterr().out.splitlines()[1:] == [r'  Scripts[\\/]netcheck\.ps1\b', '  gate2']
    assert run(tmp_path, 'gates', '--set', '(unclosed') == 2
    assert run(tmp_path, 'gates', '--clear') == 0
    capsys.readouterr()
    run(tmp_path, 'gates')
    assert capsys.readouterr().out.strip() == 'Gate patterns: none.'


def test_the_board_carries_the_gate_patterns(tmp_path, capsys):
    crew(tmp_path)
    run(tmp_path, 'gates', '--set', 'gate1')
    capsys.readouterr()
    assert run(tmp_path, 'board', '--json') == 0
    assert json.loads(capsys.readouterr().out)['gates'] == ['gate1']


def test_a_gate_event_moves_the_current_job_to_gates_with_the_projects_patterns(tmp_path, capsys):
    crew(tmp_path)
    run(tmp_path, 'gates', '--set', r'Scripts[\\/]gates\.ps1\b(?!.*-WhatIf).*-All\b')
    run(tmp_path, 'job', 'new', 'Fit the gun')
    capsys.readouterr()
    run(tmp_path, 'job', '--event-file', str(event_file(tmp_path, {'kind': 'shell',
                                                                     'command': r'Scripts\gates.ps1 -All'})))
    assert capsys.readouterr().out.strip() == 'j1: intake -> gates'


def test_a_waiting_session_shows_on_its_current_job(tmp_path, capsys):
    crew(tmp_path)
    run(tmp_path, 'job', 'new', 'Fit the gun')
    run(tmp_path, 'status', '--doing', 'Fit the gun', '--stuck', 'which barrel?', '--on', 'user')
    capsys.readouterr()
    run(tmp_path, 'jobs')
    assert capsys.readouterr().out.rstrip().endswith('your request; waiting on you)')


def test_a_job_at_spec_or_plan_is_not_built_so_done_is_refused_and_drop_or_a_corrected_stage_still_close_it(
        tmp_path, capsys):
    """j108: a session closed its job done on writing the plan; the plan still waited for its grant and the board
    showed nothing for it. A job stays open until its plan has run (Robin 2026-10-15)."""
    crew(tmp_path)
    run(tmp_path, 'job', 'new', 'Fit the gun')
    for stage in ('spec', 'plan'):
        run(tmp_path, 'job', '--stage', stage)
        capsys.readouterr()
        assert run(tmp_path, 'job', 'done') == 2
        assert run(tmp_path, 'job', 'j1', 'done') == 2
        assert capsys.readouterr().out.count(f'j1 is at {stage}: designed, not built') == 2
        assert jobs_of(tmp_path)[0]['closed_at'] is None
    assert run(tmp_path, 'job', '--stage', 'build') == 0
    assert run(tmp_path, 'job', 'done') == 0
    run(tmp_path, 'job', 'new', 'Paint it')
    run(tmp_path, 'job', '--stage', 'plan')
    assert run(tmp_path, 'job', 'drop') == 0
    assert [j['closed_how'] for j in jobs_of(tmp_path)] == ['done', 'dropped']
