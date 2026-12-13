"""Tests for `roadmap`: the project's roadmap page data from the sessions database, written beside the page files. Page
files here are a small fake folder; the real ones have their own tests."""
import dataclasses
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import sessions
import sessions_board
import sessions_projects
import sessions_roadmap as roadmap
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, SID_D, cli, crew, directory, me, project, put_file, wait_on

STAMP = sessions._stamp(NOW)
FONT = b'\x00\xff\r\n\x80\n\r font bytes'
HOSTILE = '</script><img src=x onerror=alert(1)>\nsecond line ' + 'x' * 5000


def db(root):
    return project(root) / '.claude' / 'session-roles' / store.DB_NAME


def page_files(tmp_path, app='A'):
    """A fake page folder, as the install puts it beside the script."""
    folder = tmp_path / 'page'
    (folder / 'fonts').mkdir(parents=True, exist_ok=True)
    for name, text in (('index.html', '<html>'), ('style.css', 'body {}'), ('app.js', app)):
        (folder / name).write_text(text, encoding='utf-8')
    (folder / 'fonts' / 'Mono.ttf').write_bytes(FONT)
    return folder


def output(root):
    return project(root) / '.claude' / 'session-roles' / 'roadmap'


def written(root):
    text = (output(root) / 'roadmap-data.js').read_text(encoding='utf-8')
    assert text.startswith('window.__ROADMAP__ = ') and text.endswith(';\n')
    return json.loads(text[len('window.__ROADMAP__ = '):-2])


def run(root, source):
    return roadmap.run_roadmap(root, me(root), NOW, source=source)


def seeded(root):
    """guns, ships and terrain running here, guns with a record, so the database exists."""
    crew(root)
    put_file(root, SID_A, 'Weapons.')
    return project(root)


def job(conn, title='task', closed=None, at=STAMP, project_id=None, next_rank=None, backlog_order=None, sid=SID_A):
    number = store.new_job(conn, store.key_of(conn, sid), title, 'intake', STAMP, 'command', current=False)
    if closed:
        store.close_job(conn, number, closed, at, 'command')
    if project_id is not None:
        store.link_job(conn, number, project_id, 'build')
    conn.execute('UPDATE jobs SET next_rank = ?, backlog_order = ? WHERE id = ?', (next_rank, backlog_order, number))
    return number


def new_project(conn, name, rank=None, closed_at=None, due=None):
    number = store.new_project(conn, name, None, '2026-10-01', due, '', STAMP, 'session')
    conn.execute('UPDATE projects SET rank = ?, closed_at = ?, closed_how = ? WHERE id = ?',
                 (rank, closed_at, 'done' if closed_at else None, number))
    return number


def data(root, overview=None):
    with sessions._reading(project(root)) as conn:
        return roadmap.roadmap_data(conn, overview, 'Acme', directory(root), NOW)


def group(found, name):
    return next(item for item in found['groups'] if item['name'] == name)


def test_groups_ranked_no_project_last(tmp_path):
    with sessions._writing(seeded(tmp_path)) as conn:
        unranked = new_project(conn, 'unranked')
        second = new_project(conn, 'second', rank=2)
        first = new_project(conn, 'first', rank=1)
        job(conn, 'loose')
    found = data(tmp_path)
    assert [item['id'] for item in found['groups']] == [first, second, unranked, None]
    assert (found['groups'][-1]['name'], found['groups'][-1]['rank'], found['groups'][-1]['due'],
            found['groups'][-1]['dateState']) == (None, None, None, None)
    assert found['groups'][0]['rank'] == 1


def test_no_project_group_only_with_jobs(tmp_path):
    with sessions._writing(seeded(tmp_path)) as conn:
        new_project(conn, 'empty')
    assert [item['name'] for item in data(tmp_path)['groups']] == ['empty']


def test_job_order(tmp_path):
    late, early = '2026-10-05T10:00:00Z', '2026-10-01T10:00:00Z'
    with sessions._writing(seeded(tmp_path)) as conn:
        plain = job(conn, 'plain')
        backlog = job(conn, 'backlog', backlog_order=1)
        ranked_two = job(conn, 'ranked two', next_rank=2)
        ranked_one = job(conn, 'ranked one', next_rank=1, backlog_order=5)
        done_late = job(conn, 'done late', closed='done', at=late)
        done_early = job(conn, 'done early', closed='done', at=early)
    [only] = data(tmp_path)['groups']
    assert [item['id'] for item in only['jobs']] == [done_early, done_late, ranked_one, ranked_two, backlog, plain]


def test_job_fields(tmp_path):
    with sessions._writing(seeded(tmp_path)) as conn:
        number = job(conn, 'with plan')
        conn.execute('UPDATE jobs SET plan_done = 2, plan_total = 7 WHERE id = ?', (number,))
    [only] = data(tmp_path)['groups'][0]['jobs']
    assert only == {'id': number, 'title': 'with plan', 'stage': 'intake', 'closed': None, 'planDone': 2,
                    'planTotal': 7, 'model': None, 'effort': None, 'waitsOn': []}


@pytest.mark.parametrize('ledger, stored, total, expected', [
    ('marked', 1, 7, 3), ('legacy', None, None, 3), ('marked', 4, 7, 4), ('marked', 1, 2, 2),
    ('wrong header', 1, 7, 1), ('wrong marker', 1, 7, 1), ('unreadable', 1, 7, 1), ('missing', 1, 7, 1),
])
def test_open_plan_progress_matches_board_without_updating_the_job(tmp_path, ledger, stored, total, expected):
    root = seeded(tmp_path)
    plan = 'docs/path.md'
    with sessions._writing(root) as conn:
        store.set_fields(conn, job(conn), plan_file=plan, plan_done=stored, plan_total=total)
    place = root / '.superpowers' / 'sdd' / ('path-2' if ledger == 'marked' else 'path')
    place.mkdir(parents=True)
    if ledger in ('marked', 'wrong marker'):
        (place / 'plan-path').write_text(plan if ledger == 'marked' else 'old/path.md', encoding='utf-8')
    if ledger == 'unreadable':
        (place / 'progress.md').mkdir()
    elif ledger != 'missing':
        header = 'old/path.md' if ledger == 'wrong header' else plan
        text = (f'# SDD ledger — plan: {header}\nTask 4: complete\n- Task 2: complete\n'
                'Task 4: complete\n* Task 7: complete\nTask 1: in progress\n')
        (place / 'progress.md').write_text(text, encoding='utf-8')
    before = db(tmp_path).read_bytes()
    [board], _ = sessions_board._board_jobs(tmp_path, root, directory(tmp_path), {}, NOW)
    [item] = data(tmp_path)['groups'][0]['jobs']
    assert board['plan']['done'] == expected
    assert (item['planDone'], item['planTotal']) == (board['plan']['done'], total)
    assert db(tmp_path).read_bytes() == before


def test_plan_markers_once_per_render_only_for_visible_open_plans(tmp_path, monkeypatch):
    root = seeded(tmp_path)
    base = root / '.superpowers' / 'sdd'
    for name in ('first', 'loose', 'closed'):
        place = base / name
        place.mkdir(parents=True)
        (place / 'plan-path').write_text(f'{name}.md', encoding='utf-8')
        (place / 'progress.md').write_text(f'# SDD ledger — plan: {name}.md\nTask 2: complete\n', encoding='utf-8')
    with sessions._writing(root) as conn:
        first = new_project(conn, 'first')
        old = new_project(conn, 'old', closed_at=sessions._stamp(NOW - timedelta(days=31)))
        store.set_fields(conn, job(conn, project_id=old, closed='done'), plan_file='first.md')
        store.set_fields(conn, job(conn, closed='done'), plan_file='closed.md', plan_done=None, plan_total=4)
        job(conn, 'no plan')
        hidden = job(conn)
        store.set_fields(conn, hidden, plan_file='first.md')
        conn.execute("UPDATE jobs SET origin = 'external', cleared_at = NULL WHERE id = ?", (hidden,))
    reads = []
    original_open = Path.open

    def counted(path, *args, **kwargs):
        if path.name in ('plan-path', 'progress.md'):
            reads.append(path)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'open', counted)
    found = data(tmp_path)
    assert reads == []
    assert found['olderProjects'] == 1
    assert [(j['planDone'], j['planTotal']) for j in group(found, None)['jobs']] == [(None, 4), (None, None)]
    with sessions._writing(root) as conn:
        store.set_fields(conn, job(conn, project_id=first), plan_file='first.md', plan_done=0)
        store.set_fields(conn, job(conn), plan_file='loose.md', plan_done=0)
    listed = directory(tmp_path)
    monkeypatch.chdir(tmp_path)  # the project comes from Directory.root, independent of the working directory
    with sessions._reading(root) as conn:
        found = roadmap.roadmap_data(conn, None, 'Acme', listed, NOW)
    assert sorted(reads) == sorted([base / name / 'plan-path' for name in ('first', 'loose', 'closed')] +
                                   [base / name / 'progress.md' for name in ('first', 'loose')])
    assert [j['planDone'] for g in found['groups'] for j in g['jobs']] == [1, None, None, 1]


@pytest.mark.parametrize('view', ['roadmap', 'board'])
@pytest.mark.parametrize('miss', [False, True])
def test_shared_ledger_evidence_once_per_render_with_each_jobs_own_limits(tmp_path, monkeypatch, view, miss):
    root = seeded(tmp_path)
    plan = 'docs/shared.md'
    with sessions._writing(root) as conn:
        linked = new_project(conn, 'linked')
        for index, (floor, total) in enumerate([(0, 12), (0, 12), (9, 12), (0, 4)]):
            number = job(conn, project_id=linked if index == 0 else None)
            spelling = 'DOCS\\SHARED.MD' if os.name == 'nt' and index == 1 else plan
            store.set_fields(conn, number, plan_file=spelling, plan_done=floor, plan_total=total)
    place = root / '.superpowers' / 'sdd' / 'shared-2'
    place.mkdir(parents=True)
    (place / 'plan-path').write_text(plan, encoding='utf-8')
    ledger = place / 'progress.md'
    ledger.write_text(f'# SDD ledger — plan: {plan}\n' + ''.join(f'Task {n}: complete\n' for n in range(1, 7)),
                      encoding='utf-8')
    original_open = Path.open
    reads = 0

    def changing(path, *args, **kwargs):
        nonlocal reads
        if path == ledger:
            reads += 1
            if reads == 1 and miss:
                raise PermissionError(path)
            if reads == 2:
                with original_open(path, 'a', encoding='utf-8') as handle:
                    handle.write('Task 7: complete\n')
        return original_open(path, *args, **kwargs)

    def counts():
        if view == 'board':
            rows, _ = sessions_board._board_jobs(tmp_path, root, directory(tmp_path), {}, NOW)
            return [row['plan']['done'] for row in sorted(rows, key=lambda r: r['id'])]
        return [row['planDone'] for g in data(tmp_path)['groups'] for row in g['jobs']]

    monkeypatch.setattr(Path, 'open', changing)
    assert counts() == ([0, 0, 9, 0] if miss else [6, 6, 9, 4])
    assert reads == 1
    assert counts() == [7, 7, 9, 4]
    assert reads == 2


def test_shared_legacy_workspace_still_requires_each_plans_exact_header(tmp_path):
    root = seeded(tmp_path)
    with sessions._writing(root) as conn:
        for plan in ('old/path.md', 'docs/path.md', 'other/path.md'):
            store.set_fields(conn, job(conn), plan_file=plan, plan_done=0)
    place = root / '.superpowers' / 'sdd' / 'path'
    place.mkdir(parents=True)
    (place / 'progress.md').write_text('# SDD ledger — plan: docs/path.md\nTask 1: complete\n', encoding='utf-8')
    assert [j['planDone'] for j in group(data(tmp_path), None)['jobs']] == [0, 1, 0]


def test_roadmap_releases_database_before_reading_plan_files(tmp_path, monkeypatch):
    root = seeded(tmp_path)
    plan = 'docs/local-plan.md'
    with sessions._writing(root) as conn:
        store.set_fields(conn, job(conn), plan_file=plan, plan_done=0, plan_total=7)
    place = root / '.superpowers' / 'sdd' / 'marked'
    place.mkdir(parents=True)
    (place / 'plan-path').write_text(plan, encoding='utf-8')
    (place / 'progress.md').write_text(f'# SDD ledger — plan: {plan}\nTask 2: complete\n', encoding='utf-8')
    direct = data(tmp_path)
    assert plan not in json.dumps(direct)
    reads = []
    original_open = Path.open
    probe = store.connect(db(tmp_path))

    def checked(path, *args, **kwargs):
        if path.parent == place:
            probe.execute('BEGIN EXCLUSIVE')
            probe.rollback()
            reads.append(path.name)
        return original_open(path, *args, **kwargs)

    try:
        probe.execute('PRAGMA busy_timeout = 0')
        monkeypatch.setattr(Path, 'open', checked)
        assert run(tmp_path, page_files(tmp_path)) == 0
    finally:
        probe.close()
    assert reads == ['plan-path', 'progress.md']
    assert written(tmp_path)['groups'] == direct['groups']
    assert group(direct, None)['jobs'][0]['planDone'] == 1
    assert plan not in json.dumps(written(tmp_path))


def test_waits_on_lists_open_targets_only(tmp_path):
    with sessions._writing(seeded(tmp_path)) as conn:
        first = job(conn, 'open target')
        second = job(conn, 'closed target')
        held = job(conn, 'held')
        finished = job(conn, 'closed and held')
        store.set_after(conn, held, [first, second])
        store.set_after(conn, finished, [first])
        store.close_job(conn, second, 'done', STAMP, 'command')
        store.close_job(conn, finished, 'done', STAMP, 'command')
    jobs = {item['id']: item for item in data(tmp_path)['groups'][0]['jobs']}
    assert (jobs[held]['waitsOn'], jobs[first]['waitsOn'], jobs[finished]['waitsOn']) == ([first], [], [])


def test_closed_how_sent_for_projects_none_for_loose(tmp_path):
    with sessions._writing(seeded(tmp_path)) as conn:
        new_project(conn, 'open one')
        new_project(conn, 'closed one', closed_at=STAMP)
        job(conn, 'loose')
    found = data(tmp_path)
    assert (group(found, 'open one')['closedHow'], group(found, 'closed one')['closedHow'],
            group(found, None)['closedHow']) == (None, 'done', None)


def test_dropped_left_out(tmp_path):
    with sessions._writing(seeded(tmp_path)) as conn:
        kept = job(conn, 'kept')
        job(conn, 'dropped', closed='dropped')
        job(conn, 'merged', closed='merged')
    found = data(tmp_path)
    assert [item['id'] for item in found['groups'][0]['jobs']] == [kept]
    assert found['days'] == {}


def test_counts_match_progress(tmp_path):
    with sessions._writing(seeded(tmp_path)) as conn:
        number = new_project(conn, 'counted')
        job(conn, project_id=number)
        job(conn, project_id=number, closed='done')
        job(conn, project_id=number, closed='done')
        job(conn, project_id=number, closed='dropped')
        job(conn, project_id=number, closed='merged')
        job(conn, 'loose')
        job(conn, 'loose done', closed='done')
        job(conn, 'loose dropped', closed='dropped')
        whole = sessions_projects.progress(store.project_counts(conn))[number][0]
    found = data(tmp_path)
    counted = group(found, 'counted')
    assert (counted['done'], counted['open']) == (whole.done, whole.counted - whole.done) == (2, 1)
    assert len(counted['jobs']) == 3
    assert (found['groups'][-1]['done'], found['groups'][-1]['open']) == (1, 1)


def test_negative_rank_sorts_first(tmp_path):
    with sessions._writing(seeded(tmp_path)) as conn:
        new_project(conn, 'zero', rank=0)
        new_project(conn, 'negative', rank=-1)
        new_project(conn, 'none')
    assert [item['name'] for item in data(tmp_path)['groups']] == ['negative', 'zero', 'none']


def test_date_state_and_due(tmp_path):
    with sessions._writing(seeded(tmp_path)) as conn:
        late = new_project(conn, 'late', due='2026-10-02')
        job(conn, project_id=late)
        new_project(conn, 'nothing')
    found = data(tmp_path)
    assert (group(found, 'late')['dateState'], group(found, 'late')['due']) == ('late', '2026-10-02')
    assert (group(found, 'nothing')['dateState'], group(found, 'nothing')['due']) == ('no tasks yet', None)


def test_closed_projects_shown_recent_or_with_open_jobs(tmp_path):
    recent = sessions._stamp(NOW - timedelta(days=29))
    old = sessions._stamp(NOW - timedelta(days=31))
    with sessions._writing(seeded(tmp_path)) as conn:
        new_project(conn, 'recent', closed_at=recent)
        held = new_project(conn, 'old with open job', closed_at=old)
        job(conn, 'still open', project_id=held)
        gone = new_project(conn, 'old', closed_at=old)
        job(conn, 'old job', project_id=gone, closed='done', at='2026-08-01T10:00:00Z')
        new_project(conn, 'older', closed_at=old)
        missing = job(conn, 'links to no project')
        conn.execute('UPDATE jobs SET project = 999 WHERE id = ?', (missing,))
    found = data(tmp_path)
    assert [item['name'] for item in found['groups']] == ['recent', 'old with open job', None]
    assert found['olderProjects'] == 2
    assert [item['id'] for item in found['groups'][-1]['jobs']] == [missing]
    assert found['days'] == {'2026-08-01': 1}  # the days chart counts every done job, shown or not


def test_missing_overview_null(tmp_path):
    seeded(tmp_path)
    source = page_files(tmp_path)
    assert run(tmp_path, source) == 0
    assert written(tmp_path)['overview'] is None
    (project(tmp_path) / 'docs').mkdir()
    (project(tmp_path) / 'docs' / 'project-overview.md').write_text('# Acme\n\nWhat it is.\n', encoding='utf-8')
    assert run(tmp_path, source) == 0
    assert written(tmp_path)['overview'] == '# Acme\n\nWhat it is.\n'


def test_name_is_the_project_folder(tmp_path):
    seeded(tmp_path)
    assert run(tmp_path, page_files(tmp_path)) == 0
    assert written(tmp_path)['name'] == 'Acme'


def test_hostile_title_escaped_in_script(tmp_path):
    with sessions._writing(seeded(tmp_path)) as conn:
        job(conn, HOSTILE)
    assert run(tmp_path, page_files(tmp_path)) == 0
    text = (output(tmp_path) / 'roadmap-data.js').read_text(encoding='utf-8')
    assert '</script>' not in text and '</' not in text
    assert written(tmp_path)['groups'][0]['jobs'][0]['title'] == HOSTILE


def test_database_unchanged_at_current_schema(tmp_path):
    with sessions._writing(seeded(tmp_path)) as conn:
        job(conn)
    before = hashlib.sha256(db(tmp_path).read_bytes()).hexdigest()
    assert run(tmp_path, page_files(tmp_path)) == 0
    assert hashlib.sha256(db(tmp_path).read_bytes()).hexdigest() == before


@pytest.mark.parametrize('database', ['missing', 'version 0'])
def test_empty_database_writes_page(tmp_path, database):
    crew(tmp_path)
    if database == 'version 0':
        db(tmp_path).parent.mkdir(parents=True)
        store.connect(db(tmp_path)).close()
    assert run(tmp_path, page_files(tmp_path)) == 0
    found = written(tmp_path)
    assert (found['sessions'], found['groups'], found['days'], found['needsYou'], found['waits']) == ([], [], {}, 0, 0)
    assert (found['sessionCount'], found['olderProjects'], found['overview']) == (0, 0, None)
    assert (found['agentsTotal'], found['stuckTotal']) == (0, 0)
    assert (output(tmp_path) / 'index.html').read_text(encoding='utf-8') == '<html>'
    assert db(tmp_path).exists() == (database == 'version 0')  # a read never makes the database


def test_no_jobs_writes_page(tmp_path):
    seeded(tmp_path)
    assert run(tmp_path, page_files(tmp_path)) == 0
    assert written(tmp_path)['groups'] == []


def test_800_jobs_draws_data(tmp_path):
    with sessions._writing(seeded(tmp_path)) as conn:
        number = new_project(conn, 'large')
        for index in range(400):
            job(conn, f'linked {index}', project_id=number)
            job(conn, f'loose {index}')
    assert run(tmp_path, page_files(tmp_path)) == 0
    found = written(tmp_path)
    assert [len(item['jobs']) for item in found['groups']] == [400, 400]


def test_busy_keeps_old_page(tmp_path, monkeypatch, capsys):
    seeded(tmp_path)
    source = page_files(tmp_path)
    monkeypatch.setattr(roadmap, 'page_folder', lambda: source)
    env = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
    assert cli(tmp_path, 'roadmap', **env) == 0
    capsys.readouterr()
    before = {path: path.read_bytes() for path in output(tmp_path).rglob('*') if path.is_file()}
    assert len(before) == 5
    page_files(tmp_path, app='changed since')
    monkeypatch.setattr(store, 'BUSY_SECONDS', 0.1)
    holder = store.connect(db(tmp_path))
    holder.execute('BEGIN EXCLUSIVE')
    try:
        assert cli(tmp_path, 'roadmap', **env) == 2
    finally:
        store.rollback(holder)
        holder.close()
    assert capsys.readouterr().out.strip() == sessions.BUSY
    assert {path: path.read_bytes() for path in output(tmp_path).rglob('*') if path.is_file()} == before


def test_roadmap_upgrades_v9(tmp_path):
    with sessions._writing(seeded(tmp_path)) as conn:
        job(conn, 'from before')
        conn.execute('ALTER TABLE projects DROP COLUMN rank')
        conn.execute('ALTER TABLE jobs DROP COLUMN model')
        conn.execute('ALTER TABLE jobs DROP COLUMN effort')
        conn.execute('PRAGMA user_version = 9')
    assert run(tmp_path, page_files(tmp_path)) == 0
    assert [item['title'] for item in written(tmp_path)['groups'][0]['jobs']] == ['from before']
    assert list((db(tmp_path).parent / 'backup').glob(f'pre-v{store.SCHEMA_VERSION}-*.db'))
    conn = store.connect(db(tmp_path), read_only=True)
    assert store.version(conn) == store.SCHEMA_VERSION
    conn.close()


def test_fonts_copied_as_bytes(tmp_path):
    seeded(tmp_path)
    assert run(tmp_path, page_files(tmp_path)) == 0
    assert (output(tmp_path) / 'fonts' / 'Mono.ttf').read_bytes() == FONT


def test_page_files_copied_only_when_differing(tmp_path):
    seeded(tmp_path)
    source = page_files(tmp_path)
    assert run(tmp_path, source) == 0
    old = 1_000_000_000
    for name in ('app.js', 'style.css'):
        os.utime(output(tmp_path) / name, (old, old))
    page_files(tmp_path, app='new')
    assert run(tmp_path, source) == 0
    assert (output(tmp_path) / 'app.js').read_text(encoding='utf-8') == 'new'
    assert (output(tmp_path) / 'app.js').stat().st_mtime != old
    assert (output(tmp_path) / 'style.css').stat().st_mtime == old


def test_missing_page_files_refused_before_writing(tmp_path, capsys):
    seeded(tmp_path)
    source = page_files(tmp_path)
    (source / 'style.css').unlink()
    with pytest.raises(sessions.Refusal):
        run(tmp_path, source)
    assert not output(tmp_path).exists()


def test_next_from_lowest_next_rank(tmp_path):
    with sessions._writing(seeded(tmp_path)) as conn:
        job(conn, 'after', next_rank=2)
        job(conn, 'first', next_rank=1)
        job(conn, 'finished', closed='done')
        job(conn, 'unranked')
    found = data(tmp_path)
    guns = next(item for item in found['sessions'] if item['name'] == 'guns')
    ships = next(item for item in found['sessions'] if item['name'] == 'ships')
    assert (guns['next'], ships['next']) == ('first', '')


STATUS = {'doing': 'Guns', 'next': [], 'stuck': 'Which map?', 'stuckOn': 'user', 'at': '2026-10-06T19:00:00Z'}


def test_sessions_running_and_with_status_newest_first(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status=STATUS)
    put_file(tmp_path, SID_B, 'Ships.', status={**STATUS, 'doing': 'Ships', 'stuck': '', 'stuckOn': None,
                                                'at': '2026-10-06T19:30:00Z'})
    with sessions._writing(project(tmp_path)) as conn:
        store.write_agents(conn, SID_A, 3, STAMP)
    found = data(tmp_path)
    assert found['sessionCount'] == 3
    assert [item['name'] for item in found['sessions']] == ['ships', 'guns', 'terrain']
    assert found['sessions'][1] == {'name': 'guns', 'doing': 'Guns', 'next': '', 'stuck': 'Which map?',
                                    'stuckOn': 'user', 'agents': 3}
    assert found['sessions'][2] == {'name': 'terrain', 'doing': '', 'next': '', 'stuck': '', 'stuckOn': None,
                                    'agents': 0}


def test_at_most_eight_sessions_count_is_running(tmp_path):
    crew(tmp_path)
    with sessions._writing(project(tmp_path)) as conn:
        for index in range(10):
            sid = f'00000000-0000-4000-8000-{index:012d}'
            store.party(conn, sid, None)
            conn.execute("INSERT INTO statuses (session, doing, next, stuck, stuck_on, at) "
                         "VALUES (?, 'Old', '[]', '', NULL, ?)",
                         (store.key_of(conn, sid), f'2026-10-0{1 + index % 5}T10:00:00Z'))
    found = data(tmp_path)
    assert len(found['sessions']) == 8 and found['sessionCount'] == 3


def test_totals_counted_before_the_row_cap(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    with sessions._writing(project(tmp_path)) as conn:
        store.write_agents(conn, SID_A, 3, STAMP)
        store.write_agents(conn, SID_B, 2, STAMP)
        for index in range(10):
            sid = f'00000000-0000-4000-8000-{index:012d}'
            store.party(conn, sid, None)
            conn.execute("INSERT INTO statuses (session, doing, next, stuck, stuck_on, at) "
                         "VALUES (?, 'Old', '[]', 'Which?', 'user', ?)",
                         (store.key_of(conn, sid), f'2026-10-0{1 + index % 5}T10:00:00Z'))
    found = data(tmp_path)
    assert len(found['sessions']) == 8
    assert sum(bool(item['stuck']) for item in found['sessions']) == 5  # three rows go to the running sessions
    assert (found['stuckTotal'], found['agentsTotal']) == (10, 5)


def test_needs_you_counts_running_sessions_only(tmp_path):
    crew(tmp_path)
    ask = {'id': 1, 'run': '', 'why': 'Which way?', 'at': STAMP}
    put_file(tmp_path, SID_A, 'Weapons.', asks=[ask])
    put_file(tmp_path, SID_D, 'Closed long ago.', asks=[ask, {**ask, 'id': 2}], askLast=2)
    assert data(tmp_path)['needsYou'] == 1
    listed = directory(tmp_path)
    tabs = [dataclasses.replace(row, empty=row.session_id == SID_A) for row in listed.running]
    with sessions._reading(project(tmp_path)) as conn:
        found = roadmap.roadmap_data(conn, None, 'Acme', dataclasses.replace(listed, running=tabs), NOW)
    assert found['needsYou'] == 0  # an empty tab is no session


def test_needs_you_and_waits_counted(tmp_path):
    crew(tmp_path)
    ask = {'id': 3, 'run': '', 'why': 'Which way?', 'at': STAMP}
    put_file(tmp_path, SID_A, 'Weapons.', asks=[ask, {**ask, 'id': 4}], askLast=4, waiting=wait_on(SID_B, 'ships'))
    put_file(tmp_path, SID_C, 'Terrain.', waiting=wait_on(SID_B, 'ships'))
    with sessions._writing(project(tmp_path)) as conn:
        store.put_answer(conn, SID_A, 4, 'That way.', STAMP, 'coordinator')
    found = data(tmp_path)
    assert (found['needsYou'], found['waits']) == (1, 2)  # an answered ask no longer needs the user


def test_local_dates(tmp_path):
    stamp = '2026-10-06T23:30:00Z'
    assert roadmap._local_date(stamp, timezone(timedelta(hours=2))) == '2026-10-07'
    assert roadmap._local_date(stamp, timezone(timedelta(hours=-2))) == '2026-10-06'
    with sessions._writing(seeded(tmp_path)) as conn:
        job(conn, 'late at night', closed='done', at=stamp)
    found = data(tmp_path)
    here = datetime(2026, 10, 6, 23, 30, tzinfo=timezone.utc).astimezone().date().isoformat()
    assert found['groups'][0]['jobs'][0]['closed'] == here
    assert found['days'] == {here: 1}


def test_running_sessions_first_then_others_by_newest_status(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status=STATUS)
    with sessions._writing(project(tmp_path)) as conn:
        for index in range(10):
            sid = f'00000000-0000-4000-8000-{index:012d}'
            store.party(conn, sid, None)
            conn.execute("INSERT INTO statuses (session, doing, next, stuck, stuck_on, at) "
                         "VALUES (?, ?, '[]', '', NULL, ?)",
                         (store.key_of(conn, sid), f'Newer {index}', f'2026-10-06T19:5{index}:00Z'))
    shown = data(tmp_path)['sessions']
    assert [item['name'] for item in shown[:3]] == ['guns', 'ships', 'terrain']  # newest status, then none by name
    assert [item['doing'] for item in shown[3:]] == ['Newer 9', 'Newer 8', 'Newer 7', 'Newer 6', 'Newer 5']


def test_agents_stale_or_not_running_count_zero(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_D, 'Closed.', status=STATUS)
    with sessions._writing(project(tmp_path)) as conn:
        store.write_agents(conn, SID_A, 3, '2026-01-01T00:00:00Z')  # before this process started
        store.write_agents(conn, SID_B, 2, STAMP)
        store.write_agents(conn, SID_D, 4, STAMP)  # no process
    found = {item['name']: item['agents'] for item in data(tmp_path)['sessions']}
    assert (found['guns'], found['ships'], found[SID_D[:8]]) == (0, 2, 0)


def test_missing_page_files_leave_an_older_database_alone(tmp_path):
    with sessions._writing(seeded(tmp_path)) as conn:
        conn.execute('ALTER TABLE projects DROP COLUMN rank')
        conn.execute('PRAGMA user_version = 9')
    source = page_files(tmp_path)
    (source / 'app.js').unlink()
    with pytest.raises(sessions.Refusal):
        run(tmp_path, source)
    conn = store.connect(db(tmp_path), read_only=True)
    assert store.version(conn) == 9
    conn.close()
    assert not (db(tmp_path).parent / 'backup').exists()


def test_unreadable_overview_null(tmp_path, monkeypatch):
    seeded(tmp_path)
    (project(tmp_path) / 'docs').mkdir()
    (project(tmp_path) / 'docs' / 'project-overview.md').write_text('# Acme\n', encoding='utf-8')
    real = Path.read_text

    def refusing(path, *args, **kwargs):
        if path.name == 'project-overview.md':
            raise PermissionError(path)
        return real(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'read_text', refusing)
    assert run(tmp_path, page_files(tmp_path)) == 0
    monkeypatch.undo()
    assert written(tmp_path)['overview'] is None


def test_fonts_no_longer_in_source_removed(tmp_path):
    seeded(tmp_path)
    source = page_files(tmp_path)
    assert run(tmp_path, source) == 0
    (output(tmp_path) / 'fonts' / 'Old.ttf').write_bytes(b'old')
    (output(tmp_path) / 'kept.txt').write_text('not a font', encoding='utf-8')
    assert run(tmp_path, source) == 0
    assert [path.name for path in (output(tmp_path) / 'fonts').iterdir()] == ['Mono.ttf']
    assert (output(tmp_path) / 'kept.txt').is_file()


def test_empty_tab_with_status_not_listed(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status=STATUS)
    listed = directory(tmp_path)
    tabs = [dataclasses.replace(row, empty=row.session_id == SID_A) for row in listed.running]
    with sessions._reading(project(tmp_path)) as conn:
        found = roadmap.roadmap_data(conn, None, 'Acme', dataclasses.replace(listed, running=tabs), NOW)
    assert [item['name'] for item in found['sessions']] == ['ships', 'terrain'] and found['sessionCount'] == 2


def test_the_roadmap_reads_the_database_only_through_the_store():  # review C-F18: SQL lives with the schema
    assert 'execute(' not in Path(roadmap.__file__).read_text(encoding='utf-8')
