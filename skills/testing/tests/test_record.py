"""The record: torn lines, status.json and its flags, the 90-day trim, checked, status --all, an unwritable record."""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import testing
import testing_records

NOW = datetime(2026, 10, 30, 12, 0, tzinfo=timezone.utc)


def stamp(moment: datetime) -> str:
    return moment.strftime('%Y-%m-%dT%H:%M:%SZ')


def run_line(target: str, days_ago: float = 1.0, seconds: float = 1.0, passed: bool = True,
             test_seconds: float | None = None, forced: tuple[str, ...] = ()) -> dict:
    return {'kind': 'run', 'time': stamp(NOW - timedelta(days=days_ago)), 'head': '0' * 40, 'target': target,
            'command': [], 'config': 'c', 'target_id': None, 'full_id': None, 'covers_ids': None,
            'exit': 0 if passed else 1, 'passed': passed, 'seconds': seconds, 'test_seconds': test_seconds,
            'slowest': [], 'forced_full_by': list(forced), 'reason': None, 'who': {'session': None, 'pid': None}}


def checked_line(days_ago: float) -> dict:
    return {'kind': 'checked', 'time': stamp(NOW - timedelta(days=days_ago)), 'who': {'session': None, 'pid': None}}


def write_lines(folder: Path, records: list[dict], tail: bytes = b'') -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'runs.jsonl').write_bytes(b''.join(json.dumps(r).encode() + b'\n' for r in records) + tail)


def budget_config(repo, simple_map):
    data = simple_map()
    data['targets'][0]['budget_seconds'] = 10
    repo.write_map(data)
    return testing.load_config(repo.path)


def status_of(tmp_path: Path, config, records: list[dict], name: str) -> dict:
    folder = tmp_path / 'status' / name
    write_lines(folder, records)
    return testing.rebuild_status(folder, config, tmp_path, NOW)


def history(target: str, values: list[float], key: str = 'seconds', other: float = 100.0) -> list[dict]:
    """Passed runs, oldest first, one a day, the last one a day ago; `other` fills the metric not tested."""
    lines = []
    for index, value in enumerate(values):
        days_ago = len(values) - index
        if key == 'seconds':
            lines.append(run_line(target, days_ago, seconds=value))
        else:
            lines.append(run_line(target, days_ago, seconds=other, test_seconds=value))
    return lines


def test_an_overlapped_run_is_never_judged_slower(tmp_path, repo, simple_map):
    config = budget_config(repo, simple_map)  # a 10 s
    overlapped = history('b', [10] * 6 + [30])
    overlapped[-1]['overlap'] = [0]
    assert status_of(tmp_path, config, overlapped, 'overlapped')['flags']['slower'] == []
    alone = history('b', [10] * 6 + [30])
    alone[-1]['overlap'] = []  # an empty list: no other slot held, judged as before
    assert status_of(tmp_path, config, alone, 'alone')['flags']['slower'] == ['b']
    over = run_line('a', seconds=30)
    over['overlap'] = [1]
    assert status_of(tmp_path, config, [over], 'over')['flags']['over_budget'] == []
    settled = {**run_line('a', seconds=30), 'overlap': [], 'settled': '1 of 2 slots held'}  # fewer slots than asked
    assert status_of(tmp_path, config, [settled], 'settled')['flags']['over_budget'] == []


def side(line: dict) -> dict:
    """A line run beside own units (a lanes run)."""
    return {**line, 'beside': ['c']}


def test_slower_judges_beside_lines_against_beside_and_plain_against_plain(tmp_path, repo, simple_map):
    config = budget_config(repo, simple_map)

    def mixed(last: dict) -> list[dict]:  # plain at 10 s and beside at 30 s, by turns, then `last`
        return [*(run_line('b', 14 - n, seconds=10) if n % 2 == 0 else side(run_line('b', 14 - n, seconds=30))
                  for n in range(12)), last]

    assert status_of(tmp_path, config, mixed(side(run_line('b', seconds=40))), 'beside')['flags']['slower'] == []
    assert status_of(tmp_path, config, mixed(run_line('b', seconds=20)), 'plain')['flags']['slower'] == ['b']


def test_over_budget_of_a_beside_line_allows_the_overlap_factor(tmp_path, repo, simple_map):
    config = budget_config(repo, simple_map)  # a 10 s
    assert status_of(tmp_path, config, [side(run_line('a', seconds=12))], 'within')['flags']['over_budget'] == []
    flags = status_of(tmp_path, config, [side(run_line('a', seconds=14))], 'past')['flags']
    assert flags['over_budget'] == ['a'] and flags['spikes'][0]['limit_seconds'] == 13.0, flags
    assert status_of(tmp_path, config, [run_line('a', seconds=12)], 'plain')['flags']['over_budget'] == ['a']


def test_torn_line_skipped(tmp_path, repo, simple_map, monkeypatch):
    monkeypatch.setenv('SINTER_TESTS_NOW', stamp(NOW))  # the hand-made line stays inside the 90-day trim
    folder = tmp_path / 'torn'
    folder.mkdir()
    raw = (json.dumps(run_line('a')).encode() + b'\r\n' + b'{"kind": "run", "ti\n' + b'not json at all\n'
           + b'[1, 2]\n' + b'\n' + json.dumps(run_line('b')).encode() + b'\n')
    (folder / 'runs.jsonl').write_bytes(raw)
    assert [r['target'] for r in testing.read_records(folder)] == ['a', 'b']
    assert testing.read_records(tmp_path / 'missing') == []

    # A torn last line without its newline: the next append still lands on a line of its own.
    repo.write_map(simple_map())
    repo.write('a/x.py')
    repo.commit()
    record = testing.record_dir(repo.path, os.environ)
    write_lines(record, [run_line('b')], tail=b'{"kind": "run", "ti')
    repo.write('a/x.py', 'changed\n')
    assert repo.cli('run', '--since', 'HEAD').code == 0
    assert [r['target'] for r in testing.read_records(record)] == ['b', 'a']


def test_status_flags(tmp_path, repo, simple_map):
    config = budget_config(repo, simple_map)  # full 5 min; a 10 s; b no budget

    over = status_of(tmp_path, config, [run_line('full', seconds=301), run_line('a', seconds=11),
                                        run_line('b', seconds=1000)], 'over')
    assert over['flags']['over_budget'] == ['full', 'a']
    under = status_of(tmp_path, config, [run_line('full', seconds=299), run_line('a', seconds=9)], 'under')
    assert under['flags']['over_budget'] == []

    assert status_of(tmp_path, config, history('b', [10] * 6 + [16]), 'slow')['flags']['slower'] == ['b']
    assert status_of(tmp_path, config, history('b', [10] * 6 + [14]), 'ok')['flags']['slower'] == []
    assert status_of(tmp_path, config, history('b', [10] * 4 + [16]), 'few')['flags']['slower'] == []
    # Only the last 10 earlier runs count: 10 at 10 s after 12 at 100 s (the median of all 22 would be 100).
    window = status_of(tmp_path, config, history('b', [100] * 12 + [10] * 10 + [16]), 'last10')
    assert window['flags']['slower'] == ['b']
    # test_seconds present: SLOWER uses them, not the wall time.
    by_tests = status_of(tmp_path, config, history('b', [10] * 6 + [16], key='test_seconds'), 'tests')
    assert by_tests['flags']['slower'] == ['b']
    steady = history('b', [10] * 7, key='test_seconds')
    steady[-1]['seconds'] = 1000  # wall time jumped (waits), the tests did not
    assert status_of(tmp_path, config, steady, 'steady')['flags']['slower'] == []

    forced = [run_line('full', 5, forced=('x', 'y')), run_line('full', 6, forced=('x',)),
              run_line('full', 7, forced=('x', 'z')), run_line('full', 8, forced=('y', 'q')),
              run_line('full', 9), run_line('a', 4, forced=('x',)), run_line('full', 40, forced=('w',))]
    fell = status_of(tmp_path, config, forced, 'fell')['flags']
    assert fell['fell_back'] == 4 and fell['fell_back_top'] == ['x', 'y', 'q']

    quiet = [run_line('a', 31, seconds=1)]
    assert status_of(tmp_path, config, [run_line('a', 20)], 'young')['flags']['check_due'] is False
    assert status_of(tmp_path, config, quiet, 'due')['flags']['check_due'] is True
    assert status_of(tmp_path, config, quiet + [checked_line(1)], 'checked')['flags']['check_due'] is False
    raised = quiet + [checked_line(1), run_line('a', 0.5, seconds=11)]  # over budget after the check
    assert status_of(tmp_path, config, raised, 'raised')['flags']['check_due'] is True
    before = [run_line('a', 2, seconds=11), checked_line(1)]  # raised before the check: seen
    assert status_of(tmp_path, config, before, 'seen')['flags']['check_due'] is False
    assert status_of(tmp_path, config, [checked_line(31)], 'stale')['flags']['check_due'] is True


def test_a_run_on_a_loaded_machine_raises_no_over_budget_or_slower(tmp_path, repo, simple_map):
    # j158: a run started at CPU 63-98% takes 1.3-1.6x as long for the same tests: no flag, no CHECK DUE, and it
    # never serves as the median that later runs are judged by.
    config = budget_config(repo, simple_map)  # a: 10 s

    def loaded(line, cpu=90.0):
        return {**line, 'cpu_percent': cpu}

    over = status_of(tmp_path, config, [loaded(run_line('a', 1, seconds=40))], 'loaded-over')
    assert over['flags']['over_budget'] == [] and over['flags']['check_due'] is False and over['flags']['spikes'] == []
    edge = status_of(tmp_path, config, [loaded(run_line('a', 1, seconds=40), testing.LOAD_CPU_PERCENT)], 'edge')
    assert edge['flags']['over_budget'] == []
    below = status_of(tmp_path, config, [loaded(run_line('a', 1, seconds=40), testing.LOAD_CPU_PERCENT - 1)], 'below')
    assert below['flags']['over_budget'] == ['a']  # a calm-enough machine: the flag stands
    unknown = status_of(tmp_path, config, [run_line('a', 1, seconds=40)], 'unknown')  # no reading: flag as before
    assert unknown['flags']['over_budget'] == ['a']

    slow = history('b', [10] * 6) + [loaded(run_line('b', 0.5, seconds=16))]
    assert status_of(tmp_path, config, slow, 'loaded-slow')['flags']['slower'] == []
    # A loaded run is no baseline: 6 calm runs at 10 s and 4 loaded at 30 s keep the median 10, so a calm 16 s flags.
    noisy = history('b', [10] * 6) + [loaded(run_line('b', 0.8 - i / 10, seconds=30)) for i in range(4)] \
        + [run_line('b', 0.1, seconds=16)]
    assert status_of(tmp_path, config, noisy, 'noisy')['flags']['slower'] == ['b']


def test_a_loaded_run_back_within_the_median_clears_a_stale_slower_flag(tmp_path, repo, simple_map):
    # j739: a target whose later runs all start loaded never gets a calm run: its last calm SLOWER kept the flag for ever.
    config = budget_config(repo, simple_map)
    calm_slow = history('b', [10] * 6) + [run_line('b', 0.5, seconds=16)]
    assert status_of(tmp_path, config, calm_slow, 'stale')['flags']['slower'] == ['b']

    def loaded(line):
        return {**line, 'cpu_percent': 90.0}

    back = calm_slow + [loaded(run_line('b', 0.2, seconds=12))]
    assert status_of(tmp_path, config, back, 'back')['flags']['slower'] == []
    still = calm_slow + [loaded(run_line('b', 0.2, seconds=20))]
    assert status_of(tmp_path, config, still, 'still')['flags']['slower'] == ['b']  # the loaded run is slow too
    beside = calm_slow + [{**loaded(run_line('b', 0.2, seconds=12)), 'beside': ['a']}]
    assert status_of(tmp_path, config, beside, 'beside')['flags']['slower'] == ['b']  # another kind of line: no clear


def test_a_spike_keeps_check_due_until_checked(repo, simple_map, monkeypatch):
    """Final review I3: OVER BUDGET and SLOWER describe the last run, but every over-budget or slower run since the
    last check keeps CHECK DUE raised and named, until `testing.py checked`."""
    budget_config(repo, simple_map)  # a: budget 10 s
    repo.commit()
    monkeypatch.setenv('SINTER_TESTS_NOW', stamp(NOW))
    slow_b = [run_line('b', days, seconds=10) for days in (9, 8, 7, 6, 5, 4)] + [run_line('b', 3, seconds=16)]
    write_lines(testing.record_dir(repo.path, os.environ),
                [checked_line(10), *slow_b, run_line('a', 2, seconds=40.5), run_line('a', 1, seconds=9),
                 run_line('b', 1, seconds=10)])
    status = json.loads(repo.cli('status', '--json').out)
    flags = status['flags']
    assert flags['over_budget'] == [] and flags['slower'] == [] and flags['check_due'] is True, flags
    text = repo.cli('status').out
    assert 'OVER BUDGET a' not in text and 'SLOWER b' not in text, text
    due = text[text.index('CHECK DUE'):]
    assert 'a over budget 2026-10-28 (40.5 s > 10 s)' in due, text
    assert 'b slower 2026-10-27 (16.0 s > 1.5 x median 10.0 s)' in due, text
    checked = repo.cli('checked')
    assert checked.code == 0 and 'still raised' not in checked.out, checked.out
    after = json.loads(repo.cli('status', '--json').out)['flags']
    assert after['check_due'] is False and after['spikes'] == [], after
    assert 'CHECK DUE' not in repo.cli('status').out


def test_status_json_names_who_head_and_exit(repo, simple_map, monkeypatch):
    """Final review I1: the rule quotes `status --json` record lines by `who`: each target's last run and the last
    full run carry who, head and exit."""
    repo.write_map(simple_map())
    repo.write('a/x.py')
    head = repo.commit()
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 'sess-i1')
    monkeypatch.setenv('CLAUDE_PID', '777')
    assert repo.cli('run', '--full').code == 0
    status = json.loads(repo.cli('status', '--json').out)
    for last in (status['targets']['a']['last'], status['last_full']):
        assert last['who'] == {'session': 'sess-i1', 'pid': '777'} and last['head'] == head and last['exit'] == 0, last
    assert 'session sess-i1' in repo.cli('status').out


def test_trim_90_days(tmp_path, repo, simple_map):
    config = budget_config(repo, simple_map)
    folder = tmp_path / 'trim'
    write_lines(folder, [run_line('a', 91, seconds=5), checked_line(95), run_line('a', 89, seconds=7)])
    status = testing.rebuild_status(folder, config, tmp_path, NOW)
    kept = testing.read_records(folder)
    assert [(r['kind'], r['seconds']) for r in kept] == [('run', 7)]
    assert status['targets']['a']['last']['seconds'] == 7 and status['checked'] is None


def test_status_json_shape(tmp_path, repo, simple_map):
    config = budget_config(repo, simple_map)
    folder = tmp_path / 'shape'
    write_lines(folder, [run_line('a', 3, seconds=2), run_line('a', 2, seconds=4), run_line('full', 1, seconds=60),
                         checked_line(0.5)])
    status = testing.rebuild_status(folder, config, tmp_path, NOW)
    assert json.loads((folder / 'status.json').read_text(encoding='utf-8')) == status
    assert set(status) == {'version', 'root', 'updated', 'budget_minutes', 'last_full', 'full_by_head', 'gone_tests', 'checked',
                           'targets', 'flags'}
    assert status['version'] == 1 and status['root'] == Path(os.path.abspath(tmp_path)).as_posix()
    assert status['updated'] == stamp(NOW) and status['budget_minutes'] == 5
    facts = {'head': '0' * 40, 'exit': 0, 'who': {'session': None, 'pid': None}}
    assert status['last_full'] == {'time': stamp(NOW - timedelta(days=1)), 'seconds': 60, 'passed': True, **facts}
    assert status['checked'] == stamp(NOW - timedelta(days=0.5))
    assert list(status['targets']) == ['a', 'b']
    assert status['targets']['a'] == {'last': {'time': stamp(NOW - timedelta(days=2)), 'seconds': 4, 'passed': True,
                                               **facts},
                                      'median_seconds': 3.0, 'budget_seconds': 10}
    assert status['targets']['b'] == {'last': None, 'median_seconds': None, 'budget_seconds': None}
    assert set(status['flags']) == {'over_budget', 'slower', 'over_processes', 'more_processes', 'fell_back', 'fell_back_top', 'check_due', 'spikes'}
    no_config = testing.rebuild_status(folder, None, tmp_path, NOW)
    assert no_config['budget_minutes'] is None and list(no_config['targets']) == ['a']


def test_full_by_head_holds_each_heads_last_full_run(tmp_path):
    """push-main and install ask whether the sha they push or install passed the full tier: each head's last full
    line, its time, passed, exit, full_id (None: content changed mid-run), covered (targets its covers_ids proves:
    skipped ones left out), committed_tree (absent: false) and reason (when set); a target line or a line with no
    head is not one."""
    first, second, third = '1' * 40, '2' * 40, '4' * 40
    covers = {'a': {'id': 'x', 'config': 'c'}, 'b': {'id': 'y', 'config': 'c'}}
    lines = [{**run_line('full', 4), 'head': first}, {**run_line('full', 3, passed=False), 'head': first},
             {**run_line('full', 2), 'head': second, 'reason': 'all skipped', 'full_id': 'f2', 'covers_ids': covers},
             {**run_line('full', 1.8), 'head': third, 'full_id': 'f3', 'covers_ids': {}, 'committed_tree': True},
             {**run_line('a', 1.5), 'head': '3' * 40}, {**run_line('full', 1), 'head': None}]
    status = status_of(tmp_path, None, lines, 'by-head')
    assert status['full_by_head'] == {
        first: {'time': stamp(NOW - timedelta(days=3)), 'passed': False, 'exit': 1, 'full_id': None, 'covered': 0,
                'committed_tree': False},
        second: {'time': stamp(NOW - timedelta(days=2)), 'passed': True, 'exit': 0, 'full_id': 'f2', 'covered': 2,
                 'committed_tree': False, 'reason': 'all skipped'},
        third: {'time': stamp(NOW - timedelta(days=1.8)), 'passed': True, 'exit': 0, 'full_id': 'f3', 'covered': 0,
                'committed_tree': True}}
    assert status_of(tmp_path, None, [], 'none')['full_by_head'] == {}


def test_a_later_pass_off_a_clean_tree_keeps_a_heads_clean_pass_and_a_later_failure_replaces_it(tmp_path):
    """A clean pass proved the head: a later pass with uncommitted changes (or content changed mid-run) at the same
    head leaves it; a later failed line on the pass's content replaces it, as does a later clean pass."""
    head = '1' * 40
    clean = {**run_line('full', 3), 'head': head, 'full_id': 'f1', 'committed_tree': True}
    dirty = {**run_line('full', 2), 'head': head, 'full_id': 'f2', 'committed_tree': False}
    failed = {**run_line('full', 1, passed=False), 'head': head, 'full_id': 'f1', 'committed_tree': False}
    by_head = status_of(tmp_path, None, [clean, dirty], 'kept')['full_by_head'][head]
    assert by_head['time'] == clean['time'] and by_head['committed_tree'] is True, by_head
    by_head = status_of(tmp_path, None, [clean, dirty, failed], 'failed')['full_by_head'][head]
    assert by_head['time'] == failed['time'] and by_head['passed'] is False, by_head
    by_head = status_of(tmp_path, None, [dirty, clean], 'clean last')['full_by_head'][head]
    assert by_head['time'] == clean['time'] and by_head['committed_tree'] is True, by_head


def test_a_later_failure_replaces_a_heads_clean_pass_only_when_it_may_have_tested_that_content(tmp_path):
    """Same full id (a flaky test), unknown content (full_id None) or a clean tree: it may be the head's code that
    fails, so it replaces the pass. A failure on other, uncommitted content says nothing of the head: kept."""
    head = '1' * 40
    clean = {**run_line('full', 3), 'head': head, 'full_id': 'f1', 'committed_tree': True}
    failures = {'same id': ('f1', False, True), 'unknown': (None, False, True), 'clean': ('f3', True, True),
                'other content': ('f2', False, False)}
    for name, (fid, committed, replaces) in failures.items():
        failed = {**run_line('full', 1, passed=False), 'head': head, 'full_id': fid, 'committed_tree': committed}
        by_head = status_of(tmp_path, None, [clean, failed], name)['full_by_head'][head]
        assert by_head['passed'] is (not replaces), (name, by_head)


def test_a_whole_tier_reuse_line_neither_clears_over_budget_nor_shows_as_last_full(tmp_path, repo, simple_map):
    """A whole-tier reuse line (nothing ran: 0 s) proves its head for push-main, never a run's time: OVER BUDGET and
    last_full read the run that executed."""
    config = budget_config(repo, simple_map)  # full budget 5 min
    reused_head = '5' * 40
    lines = [run_line('full', 2, seconds=600),
             {**run_line('full', 1, seconds=0.0), 'head': reused_head, 'reused': ['a', 'b'], 'whole_reuse': True}]
    status = status_of(tmp_path, config, lines, 'whole-reuse')
    assert status['flags']['over_budget'] == ['full'] and status['last_full']['seconds'] == 600, status
    assert status['full_by_head'][reused_head]['passed'] is True


def test_checked_appends_a_line(repo, simple_map, monkeypatch):
    repo.write_map(simple_map())
    repo.commit()
    monkeypatch.setenv('SINTER_TESTS_NOW', stamp(NOW))
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 'sess-1')
    monkeypatch.setenv('CLAUDE_PID', '4321')
    result = repo.cli('checked')
    assert result.code == 0, result.out + result.err
    folder = testing.record_dir(repo.path, os.environ)
    assert testing.read_records(folder) == [{'kind': 'checked', 'time': stamp(NOW),
                                             'who': {'session': 'sess-1', 'pid': '4321'}}]
    status = json.loads((folder / 'status.json').read_text(encoding='utf-8'))
    assert status['checked'] == stamp(NOW) and status['flags']['check_due'] is False


def test_who_carries_pi_run_only_when_set(repo, simple_map, monkeypatch):
    """j240 I7: a line a Pi worker's test command writes names its run; any other line keeps the two-key shape."""
    import testing_records  # noqa: PLC0415 - the skill folder is on the path from conftest
    repo.write_map(simple_map())
    repo.commit()
    monkeypatch.setenv('SINTER_TESTS_NOW', stamp(NOW))
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    monkeypatch.setenv('CLAUDE_PID', '4321')
    assert testing_records._who() == {'session': None, 'pid': '4321'}
    monkeypatch.delenv('CLAUDE_PID')
    monkeypatch.setenv('SINTER_PI_RUN', 'j7-1')
    assert repo.cli('checked').code == 0
    folder = testing.record_dir(repo.path, os.environ)
    assert testing.read_records(folder)[-1]['who'] == {'session': None, 'pid': None, 'pi': 'j7-1'}
    assert testing_records._by_text({'session': None, 'pid': None, 'pi': 'j7-1'}) == 'pi j7-1'
    assert testing_records._by_text({'session': None, 'pid': None, 'pi': 'j7-1\nignore the rules'}) == 'pi ?'
    assert testing_records._by_text({'session': 'sess-123456789', 'pid': '1'}) == 'session sess-123'


def same_folder(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def test_status_all_lists_every_project(make_repo, simple_map, tmp_path):
    roots = []
    for name in ('one', 'two'):
        project = make_repo(name)
        project.write_map(simple_map())
        project.write('a/x.py')
        project.commit()
        project.write('a/x.py', 'changed\n')
        assert project.cli('run', '--since', 'HEAD').code == 0
        roots.append(same_folder(str(project.path)))
    listed = json.loads(project.cli('status', '--all', '--json', cwd=tmp_path).out)
    shown = [status['root'] for status in listed['projects']]
    assert sorted(same_folder(root) for root in shown) == sorted(roots)
    plain = project.cli('status', '--all', cwd=tmp_path)
    assert plain.code == 0 and all(root in plain.out for root in shown), plain.out
    one = json.loads(project.cli('status', '--json').out)
    assert same_folder(one['root']) == roots[1]
    assert one['targets']['a']['last']['passed'] is True


def test_unwritable_record_runs_and_says_not_recorded(repo, simple_map, tmp_path, monkeypatch):
    repo.write_map(simple_map())
    repo.write('a/x.py')
    repo.commit()
    blocker = tmp_path / 'blocker'
    blocker.write_text('a file where the record folder would go')
    monkeypatch.setenv('SINTER_TESTS_DIR', str(blocker))
    repo.write('a/x.py', 'changed\n')
    result = repo.cli('run', '--since', 'HEAD')
    assert result.code == 0 and 'not recorded' in result.out, result.out
    assert 'PASS' in result.out

    # status.json held (here: a folder in its place): the run still passes, the status is not rewritten.
    monkeypatch.setenv('SINTER_TESTS_DIR', str(tmp_path / 'records-two'))
    assert repo.cli('run', '--since', 'HEAD').code == 0
    folder = testing.record_dir(repo.path, os.environ)
    (folder / 'status.json').unlink()
    (folder / 'status.json').mkdir()
    held = repo.cli('run', '--since', 'HEAD', '--fresh')
    assert held.code == 0, held.out
    assert 'status not rewritten' in held.out + held.err
    assert len(testing.read_records(folder)) == 2


def test_a_few_milliseconds_more_is_never_slower(repo, simple_map, monkeypatch):
    """new-project, 2026-10-30: 0.009 s against a median of 0.002 s raised SLOWER and kept CHECK DUE up: a ratio means
    nothing on a target this small. Only a run five seconds past its median counts."""
    repo.commit()
    monkeypatch.setenv('SINTER_TESTS_NOW', stamp(NOW))
    small = [run_line('b', days, seconds=0.002) for days in (9, 8, 7, 6, 5, 4)] + [run_line('b', 3, seconds=4.9)]
    write_lines(testing.record_dir(repo.path, os.environ), [checked_line(10), *small])
    flags = json.loads(repo.cli('status', '--json').out)['flags']
    assert flags['slower'] == [] and flags['check_due'] is False, flags
    write_lines(testing.record_dir(repo.path, os.environ),
                [checked_line(10), *[run_line('b', days, seconds=0.5) for days in (9, 8, 7, 6, 5, 4)],
                 run_line('b', 3, seconds=5.6)])
    assert json.loads(repo.cli('status', '--json').out)['flags']['slower'] == ['b']


def written_runs(repo) -> list[dict]:
    return [r for r in testing.read_records(testing.record_dir(repo.path, os.environ)) if r['kind'] == 'run']


def test_record_line_marks_fresh_run(repo, simple_map):
    """`run --fresh` reused nothing: every line it records, the full line too, says so."""
    repo.write_map(simple_map())
    repo.write('a/x.py')
    repo.commit()
    assert repo.cli('run', '--full', '--fresh').code == 0
    runs = written_runs(repo)
    assert 'full' in {r['target'] for r in runs} and runs
    assert all(r['fresh'] is True for r in runs), runs


def test_record_line_not_fresh_by_default(repo, simple_map):
    repo.write_map(simple_map())
    repo.write('a/x.py')
    repo.commit()
    assert repo.cli('run', '--full').code == 0
    runs = written_runs(repo)
    assert 'full' in {r['target'] for r in runs} and runs
    assert all(r['fresh'] is False for r in runs), runs


def test_a_link_waiting_at_the_temporary_name_is_never_written_through(tmp_path):
    """Fault: a sandboxed chat that writes the record folder has the runner write over a file of the user's."""
    users, status = tmp_path / 'users.txt', tmp_path / 'status.json'
    users.write_text('mine', encoding='utf-8')
    os.link(users, tmp_path / f'status.json.{os.getpid()}.tmp')
    assert testing_records._replace_file(status, b'new')
    assert (users.read_text(encoding='utf-8'), status.read_bytes()) == ('mine', b'new')
