"""Projection keeps the hold but never discloses an unavailable prerequisite."""
import contextlib
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import sessions_board as board
import sessions_project_commands as projects
import sessions_projects as rules
import sessions_roadmap as roadmap
import sessions_store as store
import sessions_tokens_jobs as report
from sessions_base import DATABASE

STAMP = '2026-10-06T20:00:00Z'
NOW = datetime(2026, 10, 6, 20, tzinfo=timezone.utc)


@pytest.fixture
def sample(tmp_path, monkeypatch):
    root = tmp_path / 'fictional'
    conn = store.connect(root / DATABASE)
    try:
        store.begin_write(conn)
        store.create(conn)
        owner = store.party(conn, 'shown', 'Shown')
        other = store.party(conn, 'hidden-owner', 'Hidden')
        project = store.new_project(conn, 'Demo', None, '2026-10-01', None, '', STAMP, 'session')
        directory = SimpleNamespace(aliases={})
        for module in (projects, board):
            monkeypatch.setattr(module, '_reading', lambda path: contextlib.nullcontext(conn))
        monkeypatch.setattr(projects, '_session_caller', lambda *a, **kw: SimpleNamespace(root=root))
        monkeypatch.setattr(projects, 'build_directory', lambda *a, **kw: directory)
        monkeypatch.setattr(projects, '_owner_name', lambda root, directory, sid: sid)
        yield SimpleNamespace(root=root, conn=conn, owner=owner, other=other, project=project, directory=directory)
        assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    finally:
        conn.close()


def job(s, title, *, external=False, done=False, owner=None):
    number = store.new_job(s.conn, owner or s.owner, title, 'build', STAMP, 'session', False,
                           origin='external' if external else 'request')
    if external:
        s.conn.execute("UPDATE jobs SET cleared_at=?, cleared_by='coordinator' WHERE id=?", (STAMP, number))
    store.link_job(s.conn, number, s.project, 'build')
    if done:
        store.close_job(s.conn, number, 'done', STAMP, 'session')
    return number


def show(s, capsys):
    assert projects._project_json(s.root, {}, NOW, s.project, lambda *_: None) == 0
    return json.loads(capsys.readouterr().out)


@pytest.mark.parametrize('title', ['', 'Hidden prerequisite'])
@pytest.mark.parametrize('closed', [False, True])
def test_project_and_board_redact_only_unavailable_targets(sample, capsys, title, closed):
    s = sample
    bad = job(s, title, external=True, owner=s.other, done=closed)
    visible = job(s, 'Dependent')
    control = job(s, '', done=True)
    store.set_after(s.conn, visible, [bad, control])
    before = show(s, capsys)
    assert before['counted'] == 3
    task = next(t for t in before['tasks'] if t['id'] == visible)
    assert task['after'][0]['handle'] == f'j{bad}' and task['after'][0]['owner'] == 'hidden-owner'
    assert task['after'][1]['title'] == ''  # empty is a valid title, never a visibility test

    s.conn.execute('UPDATE jobs SET cleared_by=NULL WHERE id=?', (bad,))
    assert store.job(s.conn, bad) is None
    after = show(s, capsys)
    kept = next(t for t in after['tasks'] if t['id'] == visible)
    assert kept['after'] == task['after'][1:] and kept['held'] is (not closed)
    assert 'hidden-owner' not in json.dumps(after) and 'Hidden prerequisite' not in json.dumps(after)
    assert after['counted'] == len(after['tasks']) == 2 and after['done'] == 1
    assert after['phases'] == [{'phase': 'build', 'done': 1, 'counted': 2}]
    rows, summary = board._board_jobs(s.root, s.root, s.directory, {}, NOW)
    row = next(r for r in rows if r['id'] == visible)
    assert row['held'] is (not closed)
    assert row['after'] == [{'handle': f'j{control}', 'open': False, 'owner': 'shown'}]
    assert summary[0]['counted'] == 2 and summary[0]['percent'] == 50
    assert (visible in rules.held(store.after_edges(s.conn))) is (not closed)
    groups, _ = roadmap._groups(s.conn, store.jobs_not_dropped(s.conn), NOW)
    assert all(bad not in entry['waitsOn'] for entry in groups[0]['jobs'])
    text = '\n'.join(projects._project_lines(s.conn, store.project(s.conn, s.project), NOW, s.root, s.directory))
    assert f'j{bad}' not in text and 'hidden-owner' not in text
    assert ('held: after' in text) is (not closed)


def test_blocking_messages_do_not_name_an_unavailable_job(sample, capsys, monkeypatch):
    import sessions_advance as advance
    import sessions_go as go
    import sessions_outside as outside

    s = sample
    bad = job(s, 'Hidden', external=True, owner=s.other)
    task = job(s, 'Dependent')
    prior = job(s, 'Real blocker')
    store.set_after(s.conn, task, [bad, prior])
    store.set_after(s.conn, bad, [prior])
    s.conn.execute('UPDATE jobs SET cleared_by=NULL WHERE id=?', (bad,))
    monkeypatch.setattr(advance, '_reading', lambda path: contextlib.nullcontext(s.conn))
    looked_up = []
    facts = go.go_facts(s.conn, None, (), None, task, s.owner, None, None,
                        lambda sid: looked_up.append(sid) or 'Shown')
    decision = go.go_decision(facts, 'Dependent', NOW)
    assert decision.kind == 'held'
    go._claude_answer(s.root, None, None, None, NOW, 'Dependent', facts, decision, '')
    native = capsys.readouterr().out
    harness = SimpleNamespace(verb='pi', texts=SimpleNamespace(later='later'))
    other = outside._stop_text(decision, facts, 'sessions.py', harness, NOW)
    line = advance._handles(advance._holds(s.root, task))
    kept, = projects._kept_lines(s.conn, [prior])
    assert looked_up == ['shown']
    for text in (native, other, line, kept):
        assert 'unavailable job' in text and f'j{prior}' in text and f'j{bad}' not in text
        assert 'jNone' not in text and 'hidden-owner' not in text


def test_mixed_open_targets_still_show_the_real_blocker(sample, capsys):
    s = sample
    bad = job(s, 'Hidden')
    visible = job(s, 'Dependent')
    control = job(s, 'Real blocker', external=True)
    store.set_after(s.conn, visible, [bad, control])
    s.conn.execute('UPDATE jobs SET cleared_at=? WHERE id=?', (STAMP, bad))
    row = next(t for t in show(s, capsys)['tasks'] if t['id'] == visible)
    assert row['held'] and row['after'] == [{'handle': f'j{control}', 'title': 'Real blocker',
                                            'owner': 'shown', 'stage': 'build', 'open': True}]
    assert rules.edge_map(store.after_edges(s.conn)) == {visible: [bad, control]}
    tags = projects._link_tags(store.job(s.conn, visible), *projects._link_facts(s.conn))
    assert f'j{bad}' not in str(tags) and f'j{control}' in str(tags)


@pytest.mark.parametrize('title', ['', 'Hidden report title'])
def test_token_report_only_names_visible_jobs(sample, title):
    s = sample
    name = 'Visible control' if title else ''
    control = job(s, name, external=True, done=True)
    bad = job(s, title, external=True, done=True)
    s.conn.execute('UPDATE jobs SET cleared_by=NULL WHERE id=?', (bad,))
    store.commit(s.conn)  # report opens its own read-only connection
    finished = report.finished_jobs(s.root)
    assert [item['id'] for item in finished] == [control]
    counts = [dict(job=f'j{n}', calls=1, cache_write=0, cache_read=0, uncached=n, output=1, reads=0, rereads=0,
                   agents=0, thinking=0, thinking_estimated=0, input_equivalent=n, tools={}, spans=[])
              for n in (control, bad)]
    result = report.report_data(counts, finished, 0, NOW, 2)
    assert [(entry['id'], entry['title']) for entry in result['jobs']] == [(control, name or store.UNTITLED)]
    assert 'Hidden report title' not in json.dumps(result)
    assert result['medianInputEquivalent'] == control and result['withoutFigures'] == 0


def test_hidden_recent_job_does_not_take_the_last_board_slot(sample):
    s = sample
    control = job(s, 'Visible', done=True)
    bad = job(s, 'Hidden', external=True, done=True)
    s.conn.execute('UPDATE jobs SET cleared_at=? WHERE id=?', ('2026-02-29T00:00:00Z', bad))
    rows, history = store.board_jobs(s.conn, '2026-10-07T00:00:00Z', limit=1)
    assert [row['id'] for row in rows] == [control] and list(history) == [control]


def test_only_a_visible_open_job_keeps_an_old_closed_project_on_the_board(sample):
    s = sample
    number = job(s, 'Dependency', external=True)
    store.change_project(s.conn, s.project, STAMP, 'session', 'done', closed_at=STAMP, closed_how='done')
    tomorrow = '2026-10-07T00:00:00Z'
    assert [p['id'] for p in store.projects(s.conn, False, tomorrow)] == [s.project]
    s.conn.execute('UPDATE jobs SET cleared_by=NULL WHERE id=?', (number,))
    assert not store.projects(s.conn, False, tomorrow)
    assert [p['id'] for p in store.projects(s.conn, True, tomorrow)] == [s.project]
