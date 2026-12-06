"""Usage share (j68 T9, spec 2026-11-10 D10): autonomous projects on one account share its week. `mode autonomous
--share N` registers the project's percent in {claude}/sinter/shares.json (sum <= 100); the budget reading keeps the
project's week-to-date use (`weekUsed`); advance and grant start nothing in an autonomous project whose use
reached its share. Attended projects take no part."""
import json
import sys

import pytest

import sessions
import sessions_files
import sessions_store as store
from helpers import NOW, SID_A, SID_C, alive, cli, git_project, me, project, no_record, read_file
from test_advance_autonomous import setting as autonomous_setting
from test_go import go, GRANT, paced

RESETS = '2026-10-10T07:00:00.000Z'
NEXT_RESETS = '2026-10-17T07:00:00.000Z'
SPENT = ('This project used its share of the week (50%): nothing starts until the week turns or the share '
         'grows.')
ALL_FILL = [('p1', 'granted'), ('p2', 'pending')]  # p2 is guns' too: it waits on p1's grant
NONE_FILL = [('p1', 'pending'), ('p2', 'pending')]


def stored(folder, key):
    with sessions_files._reading(folder) as conn:
        return store.get_setting(conn, key) if conn is not None else None


def put(folder, key, value):
    with sessions._writing(folder) as conn:
        store.set_setting(conn, key, value)


def shares_file(root):
    return root / 'sinter' / 'shares.json'


def shares(root):
    path = shares_file(root)
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None


def key(folder):
    text = str(folder.resolve())
    return text.casefold() if sys.platform == 'win32' else text


# -- registering a share: mode autonomous --share N ---------------------------------------------------------------

@pytest.fixture
def two(tmp_path, monkeypatch):
    """Two set-up git projects, Acme and Bolt, on one account (CLAUDE_CONFIG_DIR = tmp_path)."""
    return tmp_path, git_project(tmp_path, monkeypatch, 'Acme'), git_project(tmp_path, monkeypatch, 'Bolt')


def switch(root, folder, monkeypatch, *argv):
    monkeypatch.chdir(folder)
    return cli(root, 'mode', *argv)


def test_shares_past_100_are_refused_and_name_the_others(two, monkeypatch, capsys):
    root, acme, bolt = two
    assert switch(root, acme, monkeypatch, 'autonomous', '--share', '60') == 0
    assert shares(root) == {key(acme): 60}
    capsys.readouterr()
    assert switch(root, bolt, monkeypatch, 'autonomous', '--share', '50') == 2
    out = capsys.readouterr().out
    assert f'{key(acme)} 60%' in out and '40% left' in out and 'mode autonomous --share 40 or less' in out  # T9-M1
    assert stored(bolt, 'mode') is None and stored(bolt, 'share') is None
    assert not (bolt / 'CLAUDE.md').exists()  # refused before anything changed
    assert shares(root) == {key(acme): 60}
    assert switch(root, bolt, monkeypatch, 'autonomous', '--share', '40') == 0
    assert shares(root) == {key(acme): 60, key(bolt): 40}


def test_a_project_changing_its_own_share_is_not_counted_twice(two, monkeypatch):
    root, acme, bolt = two
    assert switch(root, acme, monkeypatch, 'autonomous', '--share', '60') == 0
    assert switch(root, bolt, monkeypatch, 'autonomous', '--share', '40') == 0
    assert switch(root, acme, monkeypatch, 'autonomous', '--share', '70') == 2
    assert stored(acme, 'share') == 60
    assert switch(root, acme, monkeypatch, 'autonomous', '--share', '50') == 0
    assert shares(root) == {key(acme): 50, key(bolt): 40}


def test_the_file_is_lf_json_keyed_by_the_resolved_path(two, monkeypatch):
    root, acme, _ = two
    assert switch(root, acme, monkeypatch, 'autonomous', '--share', '25') == 0
    data = shares_file(root).read_bytes()
    assert b'\r\n' not in data and data.endswith(b'\n')
    assert json.loads(data) == {key(acme): 25}


def test_attended_deletes_the_entry_and_autonomous_without_share_keeps_the_stored_one(two, monkeypatch):
    root, acme, bolt = two
    assert switch(root, acme, monkeypatch, 'autonomous', '--share', '60') == 0
    assert switch(root, acme, monkeypatch, 'attended') == 0
    assert shares(root) == {}
    assert stored(acme, 'share') == 60
    assert switch(root, acme, monkeypatch, 'autonomous') == 0
    assert stored(acme, 'share') == 60
    assert shares(root) == {key(acme): 60}  # the stored share counts again
    assert switch(root, acme, monkeypatch, 'attended') == 0
    assert switch(root, bolt, monkeypatch, 'autonomous', '--share', '50') == 0
    assert switch(root, acme, monkeypatch, 'autonomous') == 2  # its stored 60 no longer fits beside Bolt's 50
    assert stored(acme, 'mode') == 'attended'
    assert shares(root) == {key(bolt): 50}


def test_a_gone_projects_share_is_dropped_and_counts_nothing(two, monkeypatch):  # T9-M4
    root, acme, bolt = two
    gone = root / 'work' / 'Gone'
    shares_file(root).parent.mkdir(parents=True)
    shares_file(root).write_text(json.dumps({key(bolt): 20, str(gone): 70}), encoding='utf-8')
    assert switch(root, acme, monkeypatch, 'autonomous', '--share', '50') == 0
    assert shares(root) == {key(acme): 50, key(bolt): 20}


def test_no_share_writes_no_file(two, monkeypatch):
    root, acme, _ = two
    assert switch(root, acme, monkeypatch, 'autonomous') == 0
    assert not shares_file(root).parent.exists()


def test_an_attended_project_never_writes_the_file(two, monkeypatch):
    root, acme, _ = two
    assert switch(root, acme, monkeypatch, 'attended') == 0
    assert not shares_file(root).parent.exists()


def test_a_damaged_file_is_refused_and_kept(two, monkeypatch, capsys):
    root, acme, _ = two
    shares_file(root).parent.mkdir(parents=True)
    shares_file(root).write_text('{not json', encoding='utf-8')
    capsys.readouterr()
    assert switch(root, acme, monkeypatch, 'autonomous', '--share', '30') == 2
    assert 'shares.json' in capsys.readouterr().out
    assert shares_file(root).read_text(encoding='utf-8') == '{not json'
    assert stored(acme, 'mode') is None


def test_a_refusal_after_registering_takes_the_entry_back(two, monkeypatch):
    root, acme, _ = two
    (acme / 'CLAUDE.md').write_text('## Decisions: autonomous project\n\nMy own words.\n', encoding='utf-8')
    assert switch(root, acme, monkeypatch, 'autonomous', '--share', '30') == 2  # the section was edited by hand
    assert not shares(root)


# -- week-to-date use: the budget reading keeps it ------------------------------------------------------------------

def reading(root, percent, at, resets_at=RESETS):
    moment = sessions._parse_moment(at)
    assert sessions.run_budget(root, me(root, sid=SID_C, pid=102), moment, percent, resets_at, at,
                               state_of=alive) == 0


def local_date(at):
    return sessions._parse_moment(at).astimezone().date().isoformat()


DAY_1 = ('2026-10-04T10:00:00Z', '2026-10-04T12:00:00Z')
DAY_2 = ('2026-10-05T10:00:00Z', '2026-10-05T12:00:00Z')


def two_days_of_30(root):
    """Day 1 moves 10 -> 40, day 2 40 -> 70: 30 each (a day's first reading counts nothing)."""
    for (first, second), (low, high) in ((DAY_1, (10, 40)), (DAY_2, (40, 70))):
        reading(root, low, first)
        reading(root, high, second)


@pytest.mark.parametrize('mode', ['autonomous', None])
def test_the_ledger_keeps_the_week_by_day(tmp_path, mode):
    autonomous_setting(tmp_path, mode)
    two_days_of_30(tmp_path)
    assert stored(project(tmp_path), 'weekUsed') == {
        'resetsAt': RESETS, 'days': {local_date(DAY_1[0]): 30.0, local_date(DAY_2[0]): 30.0}}


AFTER_RESET = '2026-10-10T08:00:00Z'  # past RESETS: the week turned


def test_a_week_turn_starts_the_week_empty(tmp_path):
    autonomous_setting(tmp_path)
    two_days_of_30(tmp_path)
    reading(tmp_path, 5, AFTER_RESET, NEXT_RESETS)
    assert stored(project(tmp_path), 'weekUsed') == {'resetsAt': NEXT_RESETS, 'days': {local_date(AFTER_RESET): 0.0}}


def test_another_accounts_window_keeps_the_week_so_far(tmp_path):  # T9-M3: the ledger's j202 branch
    autonomous_setting(tmp_path)
    two_days_of_30(tmp_path)
    reading(tmp_path, 5, '2026-10-05T13:00:00Z', NEXT_RESETS)  # RESETS still ahead: another account's meter
    assert stored(project(tmp_path), 'weekUsed') == {
        'resetsAt': RESETS, 'days': {local_date(DAY_1[0]): 30.0, local_date(DAY_2[0]): 30.0}}
    reading(tmp_path, 15, '2026-10-05T14:00:00Z', NEXT_RESETS)  # its meter moves 10 today: the larger day stands
    assert stored(project(tmp_path), 'weekUsed')['days'][local_date(DAY_2[0])] == 30.0


def test_without_a_reset_time_days_past_a_week_drop(tmp_path):  # T9-M2
    autonomous_setting(tmp_path)
    put(project(tmp_path), 'weekUsed', {'resetsAt': '', 'days': {'2026-09-26': 50.0, '2026-09-29': 20.0}})
    reading(tmp_path, 10, DAY_1[0], None)
    reading(tmp_path, 40, DAY_1[1], None)
    assert stored(project(tmp_path), 'weekUsed') == {
        'resetsAt': '', 'days': {'2026-09-29': 20.0, local_date(DAY_1[0]): 30.0}}


# -- advance: nothing starts past the share --------------------------------------------------------------------------

def advance(root, capsys):
    capsys.readouterr()
    assert sessions.run_advance(root, me(root, sid=SID_C, pid=102), NOW, as_json=True, state_of=alive) == 0
    out = json.loads(capsys.readouterr().out)
    plan = [(item['id'], item['state']) for item in sessions.load_coordinator(project(root)).data.get('plan', [])]
    return plan, [need['text'] for need in out['needs']]


def test_past_the_share_nothing_fills_and_the_user_hears_it(tmp_path, capsys):
    autonomous_setting(tmp_path)
    put(project(tmp_path), 'share', 50)
    two_days_of_30(tmp_path)
    plan, needs = advance(tmp_path, capsys)
    assert plan == NONE_FILL
    assert SPENT in needs


def test_a_week_turn_lets_it_fill(tmp_path, capsys):
    autonomous_setting(tmp_path)
    put(project(tmp_path), 'share', 50)
    two_days_of_30(tmp_path)
    reading(tmp_path, 5, AFTER_RESET, NEXT_RESETS)
    plan, needs = advance(tmp_path, capsys)
    assert plan == ALL_FILL and SPENT not in needs


def test_another_accounts_window_still_holds_a_spent_share(tmp_path, capsys):  # T9-M3: fails closed
    autonomous_setting(tmp_path)
    put(project(tmp_path), 'share', 50)
    two_days_of_30(tmp_path)
    reading(tmp_path, 5, '2026-10-05T13:00:00Z', NEXT_RESETS)
    plan, needs = advance(tmp_path, capsys)
    assert plan == NONE_FILL and SPENT in needs


@pytest.mark.parametrize('day, plan', [('2026-09-29', ALL_FILL), ('2026-09-30', NONE_FILL)])
def test_without_a_reset_time_a_week_old_day_counts_nothing(tmp_path, capsys, day, plan):  # T9-M2
    autonomous_setting(tmp_path)
    put(project(tmp_path), 'share', 50)
    put(project(tmp_path), 'weekUsed', {'resetsAt': '', 'days': {day: 60.0}})
    assert advance(tmp_path, capsys)[0] == plan  # NOW 2026-10-06: 09-29 is 7 local days back, 09-30 is 6


def test_a_week_past_its_reset_counts_nothing(tmp_path, capsys):
    autonomous_setting(tmp_path)
    put(project(tmp_path), 'share', 50)
    put(project(tmp_path), 'weekUsed', {'resetsAt': '2026-10-06T19:00:00Z', 'days': {'2026-10-05': 60.0}})
    assert advance(tmp_path, capsys)[0] == ALL_FILL  # NOW is past that reset: the week turned, no reading yet


def test_under_the_share_it_fills(tmp_path, capsys):
    autonomous_setting(tmp_path)
    put(project(tmp_path), 'share', 70)
    two_days_of_30(tmp_path)
    plan, needs = advance(tmp_path, capsys)
    assert plan == ALL_FILL and not any('share of the week' in text for text in needs)


def test_no_share_set_never_holds(tmp_path, capsys):
    autonomous_setting(tmp_path)
    two_days_of_30(tmp_path)
    assert advance(tmp_path, capsys)[0] == ALL_FILL


def test_an_attended_project_ignores_its_share(tmp_path, capsys):
    autonomous_setting(tmp_path, mode=None)
    put(project(tmp_path), 'share', 50)
    two_days_of_30(tmp_path)
    plan, needs = advance(tmp_path, capsys)
    assert plan == ALL_FILL and SPENT not in needs


# -- grant: the same share holds the coordinator's own clearing (review F3) ------------------------------------------

def grant(root, count, tasks='j3'):
    return sessions.run_grant(root, me(root, sid=SID_C, pid=102), NOW, 'ships', count, tasks, state_of=alive)


def test_past_the_share_grant_is_refused_in_one_line(tmp_path):
    autonomous_setting(tmp_path)
    put(project(tmp_path), 'share', 50)
    two_days_of_30(tmp_path)
    with pytest.raises(sessions.Refusal) as refused:
        grant(tmp_path, 1)
    assert str(refused.value) == SPENT
    assert 'grants' not in sessions.load_coordinator(project(tmp_path)).data or not any(
        value.get('name') == 'ships' for value in sessions.load_coordinator(project(tmp_path)).data['grants'].values())


def test_past_the_share_a_grant_can_still_be_taken_back(tmp_path, capsys):
    autonomous_setting(tmp_path)
    put(project(tmp_path), 'share', 50)
    assert grant(tmp_path, 1) == 0
    two_days_of_30(tmp_path)
    capsys.readouterr()
    assert grant(tmp_path, 0, tasks=None) == 0
    assert capsys.readouterr().out == ('ships is no longer cleared; it holds a place only while busy or while the user talks to it.\n')
    assert not any(value.get('name') == 'ships'
                   for value in sessions.load_coordinator(project(tmp_path)).data.get('grants', {}).values())


@pytest.mark.parametrize('mode, share', [('autonomous', 70), (None, 50)])
def test_under_the_share_or_attended_grant_clears(tmp_path, capsys, mode, share):
    autonomous_setting(tmp_path, mode=mode)
    put(project(tmp_path), 'share', share)
    two_days_of_30(tmp_path)
    capsys.readouterr()
    assert grant(tmp_path, 1) == 0
    assert 'ships is cleared for its next task' in capsys.readouterr().out


# -- go: a grant made before the share ran out does not start tasks past it (j85 closing pass) --------------------------

def test_past_the_share_go_says_stop_in_one_line_and_starts_nothing(tmp_path, capsys):
    autonomous_setting(tmp_path)
    put(project(tmp_path), 'share', 50)
    paced(tmp_path, grants={SID_A: GRANT})  # cleared while the share still had room
    two_days_of_30(tmp_path)
    capsys.readouterr()
    assert go(tmp_path, 'attachments task 5') == sessions.STOP
    assert capsys.readouterr().out == SPENT + '\n'
    assert no_record(tmp_path) or read_file(tmp_path)['starts'] == []


def test_under_the_share_go_starts_a_granted_task(tmp_path, capsys):
    autonomous_setting(tmp_path)
    put(project(tmp_path), 'share', 70)
    paced(tmp_path, grants={SID_A: GRANT})
    two_days_of_30(tmp_path)
    capsys.readouterr()
    assert go(tmp_path, 'attachments task 5') == 0
    assert capsys.readouterr().out.startswith('Go:')
