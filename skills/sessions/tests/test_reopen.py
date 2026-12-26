"""j161 Part 2, Task 4a (ruling R11): the coordinator mod's reopen ask holds a place in Python's count until its
session registers or REOPEN_WAIT_MINUTES pass; the board JSON carries what the mod's choice reads; a reopen that did
not start twice today shows as `opened NAME, it did not start`."""
import json
import os
import re
from datetime import timedelta

import pytest

import sessions
import sessions_store as store
import sessions_reopen
from helpers import NOW, SID_A, SID_B, SID_C, SID_D, alive, answer, jsonl, me, project, put_file, title, write_record, write_transcript
from sessions_base import (Refusal, FILES_DIR, REOPEN_CLAIMED_FILE, REOPEN_FAILED_FILE, REOPEN_FILE, REOPEN_REFUSED_FILE,
                           REOPEN_WAIT_MINUTES)
from test_board_json import SID_E, board_json, closed_entry, bar, closed_session
from test_plan_advance import advance, plan, send, setting, states, status


def ask(root, sid=SID_D, at=NOW):
    """The mod's reopen.json, `at` as JavaScript's toISOString writes it."""
    folder = project(root) / FILES_DIR / 'dashboard'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / REOPEN_FILE).write_text(json.dumps({'id': sid, 'at': at.strftime('%Y-%m-%dT%H:%M:%S.000Z')}),
                                      encoding='utf-8')


def failed(root, sid=SID_D, day=None):
    folder = project(root) / FILES_DIR / 'dashboard'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / REOPEN_FAILED_FILE).write_text(json.dumps({sid: day or NOW.astimezone().date().isoformat()}),
                                             encoding='utf-8')


def one_place(root):
    """One place; guns, ships running; UI (SID_D) closed with j4 ready; ships's j3 planned."""
    setting(root, at_once=1)
    closed_session(root, status=status('panel'))
    plan(root, 'add', 'ships', 1, 'j3')


def test_pending_reopen_holds_place(tmp_path, capsys):
    one_place(tmp_path)
    ask(tmp_path)
    advance(tmp_path, capsys)
    assert states(tmp_path) == [('p1', 'pending')]  # UI's ask holds the one place


def test_pending_reopen_holds_place_until_the_wait_passes(tmp_path, capsys):
    one_place(tmp_path)
    ask(tmp_path, at=NOW - timedelta(minutes=REOPEN_WAIT_MINUTES))
    assert advance(tmp_path, capsys)[0] == send('ships', 'j3')


def test_pending_reopen_holds_place_until_registered(tmp_path, capsys):
    one_place(tmp_path)
    ask(tmp_path)
    write_record(tmp_path, 103, SID_D)  # UI started: idle, no grant, so no place of its own
    assert advance(tmp_path, capsys)[0] == send('ships', 'j3')


def test_board_day_working_counts_the_ask(tmp_path, capsys):
    one_place(tmp_path)
    ask(tmp_path)
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert data['day']['working'] == 1


def test_board_json_carries_the_reopen_fields(tmp_path):
    setting(tmp_path, at_once=1)
    closed_session(tmp_path, status=status('panel'))
    plan(tmp_path, 'add', 'UI', 1, 'j4')
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert data['reopenWaitMinutes'] == REOPEN_WAIT_MINUTES
    assert 'reopenAttended' not in data  # j169 R1: every project reopens; no presence gate
    assert data['reopening'] is None
    assert data['planNotRunning'] == [{'item': 'p1', 'id': SID_D}]
    assert data['day']['room'] is True and data['day']['shareSpent'] is None
    ask(tmp_path)
    assert board_json(tmp_path, sid=SID_C, pid=102)['reopening'] == {'id': SID_D, 'at': '2026-10-06T20:00:00.000Z'}


@pytest.mark.parametrize('hold', ['user', 'plain', 'two', 'other question', 'dependency', 'turn', 'later', 'blocked',
                                  'folded', 'triage', 'answered'])
def test_reopen_question_does_not_clear_a_planned_job(tmp_path, capsys, monkeypatch, hold):
    import sessions_workload

    setting(tmp_path, at_once=1)
    question = 'Which sample?'
    asks = [{'id': 1, 'run': '', 'why': 'Other?' if hold == 'other question' else question,
             'at': '2026-10-06T19:50:00Z', 'turn': hold == 'turn', 'later': hold == 'later'}]
    if hold == 'two':
        asks.append({**asks[0], 'id': 2, 'why': 'Second?'})
    line = status('panel', stuck=question, on='blocked' if hold == 'blocked' else 'user')
    closed_session(tmp_path, status=status('panel') if hold == 'plain' else line, asks=asks, askLast=len(asks))
    if hold == 'dependency':
        with sessions._writing(project(tmp_path)) as conn:
            store.set_after(conn, 4, [1])
    plan(tmp_path, 'add', 'UI', 1, 'j4')
    if hold == 'answered':
        answer(tmp_path, SID_D)
    # Inject the exclusions at the workload boundary. A live pending plan normally prevents automatic tagging.
    if hold == 'folded':
        monkeypatch.setattr(sessions_workload.sessions_fold, 'open_folds', lambda conn: {4: 1})
    if hold == 'triage':
        monkeypatch.setattr(sessions_workload.sessions_tagged, 'tagged_jobs',
                            lambda conn, keys, *args: {4: NOW} if store.key_of(conn, SID_D) in keys else {})
    data = board_json(tmp_path, sid=SID_C, pid=102)
    if hold == 'answered':
        assert data['planNotRunning'] == [{'item': 'p1', 'id': SID_D}] and 'reopenPlan' not in data
        return
    assert data['planNotRunning'] == []
    eligible = hold in ('user', 'plain')
    assert data['reopenPlan'] == [{'item': 'p1', 'id': SID_D, 'hold': 'user' if eligible else 'held'}]
    assert bar(data, SID_D)['ready'] == 0 and bar(data, SID_D)['openMe'] is False
    if eligible:
        write_record(tmp_path, 103, SID_D)
        assert advance(tmp_path, capsys, as_json=True)['sends'] == []
    assert states(tmp_path) == [('p1', 'pending')]


@pytest.mark.parametrize('answered', [False, True])
def test_incomplete_clearance_never_reopens_or_receives_a_grant(tmp_path, capsys, answered):
    setting(tmp_path, at_once=1)
    question = 'Which sample?'
    asks = [{'id': 1, 'run': '', 'why': question, 'at': '2026-10-06T19:50:00Z'}]
    closed_session(tmp_path, status=status('panel', stuck=question, on='user'), asks=asks, askLast=1)
    plan(tmp_path, 'add', 'UI', 1, 'j4')
    with sessions._writing(project(tmp_path)) as conn:
        conn.execute("UPDATE jobs SET origin='external', cleared_at='2026-10-06T19:59:00Z' WHERE id=4")
    if answered:
        answer(tmp_path, SID_D)
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert not data['planNotRunning']
    assert all(item.get('hold') == 'held' for item in data.get('reopenPlan', []))
    assert all(job['id'] != 4 for job in data['jobs'])
    write_record(tmp_path, 103, SID_D)
    result = advance(tmp_path, capsys, as_json=True)
    assert result['sends'] == []
    assert states(tmp_path) == [('p1', 'pending')]


def test_board_json_room_false_past_the_share(tmp_path, monkeypatch):
    import sessions_board
    setting(tmp_path, at_once=1)
    monkeypatch.setattr(sessions_board, 'past_share', lambda root, now: 50)
    day = board_json(tmp_path, sid=SID_C, pid=102)['day']
    assert day['room'] is False and day['shareSpent'] == 50


def test_reopen_attempt_cap_needs_you_line(tmp_path, capsys):
    setting(tmp_path)
    closed_session(tmp_path, status=status('panel'))
    failed(tmp_path)
    out = advance(tmp_path, capsys, as_json=True)
    assert {'sig': f'reopen-failed:{SID_D}:j4', 'text': 'opened UI, it did not start'} in out['needs']
    assert not [need for need in out['needs'] if need['sig'].startswith('closed:')]
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert closed_entry(data, SID_D)['reopenFailed'] is True and bar(data, SID_D)['reopenFailed'] is True
    capsys.readouterr()
    sessions.run_board(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, state_of=alive)
    assert 'opened UI, it did not start' in capsys.readouterr().out


def test_a_failure_recorded_another_day_is_not_shown(tmp_path, capsys):
    setting(tmp_path)
    closed_session(tmp_path, status=status('panel'))
    failed(tmp_path, day='2026-10-05')
    out = advance(tmp_path, capsys, as_json=True)
    assert not [need for need in out['needs'] if need['sig'].startswith('reopen-failed:')]
    assert 'reopenFailed' not in closed_entry(board_json(tmp_path, sid=SID_C, pid=102), SID_D)


# -- Task 4a fix round ---------------------------------------------------------------------------------------------

def claimed(root, sid=SID_D, at=NOW):
    """The extension's claim (R21): reopen.json renamed to REOPEN_CLAIMED_FILE, same content."""
    ask(root, sid=sid, at=at)
    folder = project(root) / FILES_DIR / 'dashboard'
    (folder / REOPEN_FILE).replace(folder / REOPEN_CLAIMED_FILE)


def test_claimed_reopen_holds_place(tmp_path, capsys):
    one_place(tmp_path)
    claimed(tmp_path)
    assert board_json(tmp_path, sid=SID_C, pid=102)['reopening'] == {'id': SID_D, 'at': '2026-10-06T20:00:00.000Z'}
    advance(tmp_path, capsys)
    assert states(tmp_path) == [('p1', 'pending')]  # UI's claimed ask still holds the one place


def test_claimed_reopen_holds_place_until_the_wait_passes_or_registered(tmp_path, capsys):
    one_place(tmp_path)
    claimed(tmp_path, at=NOW - timedelta(minutes=REOPEN_WAIT_MINUTES))
    assert board_json(tmp_path, sid=SID_C, pid=102)['reopening'] is None
    claimed(tmp_path)
    write_record(tmp_path, 103, SID_D)
    assert advance(tmp_path, capsys)[0] == send('ships', 'j3')


def test_unreadable_reopen_holds_place_by_its_time(tmp_path, capsys):
    # m4: the mod's write is not atomic; a read mid-write still counts the place, timed by the file's mtime
    one_place(tmp_path)
    ask(tmp_path)
    path = project(tmp_path) / FILES_DIR / 'dashboard' / REOPEN_FILE
    path.write_text('{"id": "5061', encoding='utf-8')
    os.utime(path, (NOW.timestamp(), NOW.timestamp()))
    advance(tmp_path, capsys)
    assert states(tmp_path) == [('p1', 'pending')]
    stale = (NOW - timedelta(minutes=REOPEN_WAIT_MINUTES)).timestamp()
    os.utime(path, (stale, stale))
    assert advance(tmp_path, capsys)[0] == send('ships', 'j3')


def test_reopen_registered_under_a_new_id_by_name(tmp_path, capsys):
    # m3: a reopen that starts under a new, unlinked id, same name: registered, the stand-in lets the place go
    one_place(tmp_path)
    ask(tmp_path)
    write_record(tmp_path, 103, SID_E)
    write_transcript(tmp_path, SID_E, jsonl(title(SID_E, 'UI')))
    put_file(tmp_path, SID_E, 'UI.')
    assert send('ships', 'j3') in advance(tmp_path, capsys)


def test_plan_not_running_maps_a_former_id_to_the_closed_session(tmp_path):
    # m2: a plan item naming the id a closed session had before a /clear points at that session's current id
    setting(tmp_path, at_once=1)
    closed_session(tmp_path, status=status('panel'), formerIds=[SID_E])
    plan(tmp_path, 'add', 'UI', 1, 'j4')
    data = sessions.load_coordinator(project(tmp_path)).data
    data['plan'][0]['sessionId'] = SID_E
    sessions.write_coordinator(project(tmp_path), data, '2026-10-06T20:00:00Z')
    assert board_json(tmp_path, sid=SID_C, pid=102)['planNotRunning'] == [{'item': 'p1', 'id': SID_D}]


def test_the_stand_in_names_the_place_on_the_day_line_and_in_a_grant_refusal(tmp_path, capsys):
    # m6: the stand-in Row passes _place_name: `UI: reopening`
    one_place(tmp_path)
    ask(tmp_path)
    capsys.readouterr()
    sessions.run_board(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, state_of=alive)
    assert '1 of 1 places in use (UI: reopening)' in capsys.readouterr().out
    with pytest.raises(Refusal, match=re.escape('1 sessions hold places (UI: reopening)')):
        sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'ships', 1, 'j3', state_of=alive)


def test_plan_not_running_skips_an_item_whose_named_jobs_are_none_ready(tmp_path):
    # final review M-b: the item names only a held job; the session's other job is ready. Reopening it for this item
    # would leave the tab open and idle (advance blocks the item: held by j1), so the item is no reopen target
    setting(tmp_path, at_once=1)
    closed_session(tmp_path, status=status('panel', 'icons'))  # j4, j5
    with sessions._writing(project(tmp_path)) as conn:
        store.set_after(conn, 4, [1])
    plan(tmp_path, 'add', 'UI', 1, 'j4')
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert closed_entry(data, SID_D)['openMe'] is True  # j5 is ready
    assert data['planNotRunning'] == []
    plan(tmp_path, 'add', 'UI', 1, 'j5')
    assert board_json(tmp_path, sid=SID_C, pid=102)['planNotRunning'] == [{'item': 'p2', 'id': SID_D}]


# -- j427: why the extension's claimed reopen did not start --------------------------------------------------------

WHY = 'UI is open in this window already.'


def refused(root, why=WHY, sid=SID_D, at=NOW, claim_at=None, **extra):
    """The extension's claimed ask (claim_at: its own `at`, else `at`) and its reason beside it (j427 review m2:
    REOPEN_REFUSED_FILE, {id, at, refused, refusedAt}); the closed session's transcript last written an hour before (a
    refused reopen never writes it)."""
    claimed(root, sid=sid, at=claim_at or at)
    stamp = at.strftime('%Y-%m-%dT%H:%M:%S.000Z')
    (project(root) / FILES_DIR / 'dashboard' / REOPEN_REFUSED_FILE).write_text(
        json.dumps({'id': sid, 'at': stamp, 'refused': why, 'refusedAt': stamp, **extra}), encoding='utf-8')
    quiet = (at - timedelta(hours=1)).timestamp()
    os.utime(sessions.find_transcript(root, SID_D), (quiet, quiet))


def board_text(root, capsys):
    capsys.readouterr()
    sessions.run_board(root, me(root, sid=SID_C, pid=102), NOW, state_of=alive)
    return capsys.readouterr().out


def test_a_first_refusal_carries_its_reason_on_the_not_running_entry_and_the_text_board(tmp_path, capsys):
    setting(tmp_path)
    closed_session(tmp_path, status=status('panel'))
    refused(tmp_path, why='UI is open in\nthis window   already.')
    data = board_json(tmp_path, sid=SID_C, pid=102)
    entry = closed_entry(data, SID_D)
    assert entry['reopenWhy'] == WHY and 'reopenFailed' not in entry
    assert 'reopenWhy' not in bar(data, SID_D)  # the bar's beside reopenFailed only: the mod still tries again
    assert f'opened UI, it did not start: {WHY}' in board_text(tmp_path, capsys)


def test_the_reason_beside_reopen_failed_on_both_entries(tmp_path, capsys):
    setting(tmp_path)
    closed_session(tmp_path, status=status('panel'))
    failed(tmp_path)
    refused(tmp_path)
    data = board_json(tmp_path, sid=SID_C, pid=102)
    for entry in (closed_entry(data, SID_D), bar(data, SID_D)):
        assert (entry['reopenFailed'], entry['reopenWhy']) == (True, WHY)
    assert f'opened UI, it did not start: {WHY}' in board_text(tmp_path, capsys)


@pytest.mark.parametrize('case', ['another day', 'ran since', 'another id', 'no reason', 'blank reason', 'no moment',
                                  'another ask', 'claim of another id', 'no claim'])
def test_a_reason_not_for_this_closed_run_is_left_out(tmp_path, capsys, case):
    setting(tmp_path)
    closed_session(tmp_path, status=status('panel'))
    folder = project(tmp_path) / FILES_DIR / 'dashboard'
    if case == 'another day':
        refused(tmp_path, at=NOW - timedelta(days=1))
    elif case == 'another id':
        refused(tmp_path, sid=SID_E)
    elif case == 'another ask':  # review m2: the claim is a later ask of the same session: its reason not given yet
        refused(tmp_path, claim_at=NOW + timedelta(seconds=40))
    elif case == 'claim of another id':
        refused(tmp_path)
        ask(tmp_path, sid=SID_E)
        (folder / REOPEN_FILE).replace(folder / REOPEN_CLAIMED_FILE)
    elif case == 'no claim':
        refused(tmp_path)
        (folder / REOPEN_CLAIMED_FILE).unlink()
    else:
        refused(tmp_path, **{'no reason': {'refused': None}, 'blank reason': {'refused': '  '},
                             'no moment': {'refusedAt': 'soon'}, 'ran since': {}}[case])
    if case == 'ran since':  # written after the refusal: the session ran since (reopened by hand)
        os.utime(sessions.find_transcript(tmp_path, SID_D), (NOW.timestamp() + 60, NOW.timestamp() + 60))
    assert 'reopenWhy' not in closed_entry(board_json(tmp_path, sid=SID_C, pid=102), SID_D)
    text = board_text(tmp_path, capsys)
    assert 'it did not start' not in text and 'open me: UI' in text


# -- j445: a claimed ask that lapsed with no reason (a window on an extension build older than j427) ----------------

def lapsed(root):
    """The extension's claim of UI's ask, the mod's failed mark today, no reason; the transcript an hour before."""
    claimed(root)
    failed(root)
    quiet = (NOW - timedelta(hours=1)).timestamp()
    os.utime(sessions.find_transcript(root, SID_D), (quiet, quiet))


def test_a_lapsed_claim_with_no_reason_shows_the_fallback_on_both_entries_and_the_text_board(tmp_path, capsys):
    setting(tmp_path)
    closed_session(tmp_path, status=status('panel'))
    lapsed(tmp_path)
    data = board_json(tmp_path, sid=SID_C, pid=102)
    for entry in (closed_entry(data, SID_D), bar(data, SID_D)):
        assert (entry['reopenFailed'], entry['reopenWhy']) == (True, sessions_reopen.NO_REASON)
    # the text board may cut a long line: its start shows the reason is this one
    assert 'opened UI, it did not start: no VS Code window said why' in board_text(tmp_path, capsys)


@pytest.mark.parametrize('case', ['no failed mark', 'mark another day', 'claim of another id', 'claim another day', 'ran since'])
def test_no_fallback_unless_this_claim_lapsed_today(tmp_path, capsys, case):
    setting(tmp_path)
    closed_session(tmp_path, status=status('panel'))
    lapsed(tmp_path)
    folder = project(tmp_path) / FILES_DIR / 'dashboard'
    if case == 'no failed mark':
        (folder / REOPEN_FAILED_FILE).unlink()
    elif case == 'mark another day':
        failed(tmp_path, day='2026-10-05')
    elif case == 'claim of another id':
        ask(tmp_path, sid=SID_E)
        (folder / REOPEN_FILE).replace(folder / REOPEN_CLAIMED_FILE)
    elif case == 'claim another day':
        # review M2: yesterday's ask of D (its refusal now stale) plus today's failed mark: no window took today's asks
        claimed(tmp_path, at=NOW - timedelta(days=1))
        old = (NOW - timedelta(days=3)).timestamp()
        os.utime(sessions.find_transcript(tmp_path, SID_D), (old, old))
    else:
        os.utime(sessions.find_transcript(tmp_path, SID_D), (NOW.timestamp() + 60, NOW.timestamp() + 60))
    assert sessions_reopen.NO_REASON not in json.dumps(board_json(tmp_path, sid=SID_C, pid=102))
    assert 'Sinter extension' not in board_text(tmp_path, capsys)


# -- j433 Part B: a granted session that closed (a restart) keeps its place, plan order before open sessions ----------

def granted_then_closed(root, capsys, at_once):
    """guns granted p1 (j1), then closed (its record gone); ships's j3 planned as p2."""
    setting(root, at_once=at_once)
    plan(root, 'add', 'guns', 1, 'j1')
    advance(root, capsys)
    (root / 'sessions' / '100.json').unlink()  # guns closes
    plan(root, 'add', 'ships', 1, 'j3')


def test_a_granted_closed_session_is_first_to_reopen_and_holds_its_place(tmp_path, capsys):
    granted_then_closed(tmp_path, capsys, at_once=1)
    out = advance(tmp_path, capsys, as_json=True)
    assert states(tmp_path) == [('p1', 'granted'), ('p2', 'pending')]  # open, idle ships waits behind guns
    assert not [need for need in out['needs'] if need['sig'].startswith('free:')]
    assert board_json(tmp_path, sid=SID_C, pid=102)['planNotRunning'] == [{'item': 'p1', 'id': SID_A}]


def test_a_granted_closed_session_takes_one_place_only(tmp_path, capsys):
    granted_then_closed(tmp_path, capsys, at_once=2)
    assert send('ships', 'j3') in advance(tmp_path, capsys)
    assert states(tmp_path) == [('p1', 'granted'), ('p2', 'granted')]


def test_a_granted_closed_session_being_reopened_is_counted_once(tmp_path, capsys):
    granted_then_closed(tmp_path, capsys, at_once=2)
    ask(tmp_path, sid=SID_A)  # the stand-in holds guns's place already
    assert send('ships', 'j3') in advance(tmp_path, capsys)
    assert states(tmp_path) == [('p1', 'granted'), ('p2', 'granted')]


def test_a_granted_closed_session_whose_reopen_failed_today_holds_no_place(tmp_path, capsys):
    granted_then_closed(tmp_path, capsys, at_once=1)
    failed(tmp_path, sid=SID_A)
    assert send('ships', 'j3') in advance(tmp_path, capsys)
    assert states(tmp_path) == [('p1', 'granted'), ('p2', 'granted')]


def test_a_later_item_planned_ahead_of_the_granted_closed_one_is_granted(tmp_path, capsys):
    # review BM4: a waiting item holds a place only for the items after it in plan order
    setting(tmp_path, at_once=1)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    advance(tmp_path, capsys)
    (tmp_path / 'sessions' / '100.json').unlink()  # guns closes
    plan(tmp_path, 'add', 'ships', 1, 'j3', before='p1')
    assert send('ships', 'j3') in advance(tmp_path, capsys)
    assert states(tmp_path) == [('p2', 'granted'), ('p1', 'granted')]


def test_a_granted_closed_session_reopened_under_a_new_id_holds_no_second_place(tmp_path, capsys):
    # review BM1: running under a new, unlinked id, same name: registered (as reopen_pending and the mod read it)
    granted_then_closed(tmp_path, capsys, at_once=2)
    write_record(tmp_path, 104, SID_E, status='busy')
    write_transcript(tmp_path, SID_E, jsonl(title(SID_E, 'guns')))
    put_file(tmp_path, SID_E, 'Weapons.')
    assert send('ships', 'j3') in advance(tmp_path, capsys)
    assert states(tmp_path) == [('p1', 'granted'), ('p2', 'granted')]


def test_an_unreadable_reopen_ask_stands_for_the_first_waiting_session(tmp_path, capsys):
    # review BM2: the mod's ask read mid-write names no id; it is the first waiting item's, so no double count
    granted_then_closed(tmp_path, capsys, at_once=2)
    path = project(tmp_path) / FILES_DIR / 'dashboard' / REOPEN_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"id": "5061', encoding='utf-8')
    os.utime(path, (NOW.timestamp(), NOW.timestamp()))
    assert send('ships', 'j3') in advance(tmp_path, capsys)
    assert states(tmp_path) == [('p1', 'granted'), ('p2', 'granted')]


def test_a_cleared_idle_session_holds_a_place_a_granted_closed_one_keeps(tmp_path, capsys):
    # review BM3: guns's place counts, so idle cleared ships holds the last place UI's p3 waits for
    setting(tmp_path, at_once=2, ui=True)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    advance(tmp_path, capsys)
    (tmp_path / 'sessions' / '100.json').unlink()  # guns closes
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    advance(tmp_path, capsys)
    plan(tmp_path, 'add', 'UI', 1, 'j4')
    write_record(tmp_path, 101, SID_B, statusUpdatedAt=1791295200000)  # ships idle since 14:00: 360 min at NOW
    assert states(tmp_path) == [('p1', 'granted'), ('p2', 'granted'), ('p3', 'pending')]
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert next(row for row in data['sessions'] if row['name'] == 'ships').get('holdsPlace') is True
