"""Tests for retired names in the resolver (j219 task 2, spec 2026-11-30 M7, Rev 2.1 rulings): routing callers follow
a merged session's retired name to its target through their own pool, structural callers refuse it naming the target;
the new name is the target's for every caller; the Directory carries the merge data; a project without merges lists
byte for byte as before."""
import os
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest

import sessions
import sessions_external as external
import sessions_key as key
import sessions_seen
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, crew, directory,
                     jobs_of, jsonl, listing, me, message_file, project, put_file, read_coordinator, read_file, request,
                     title, wait_on, write_record, write_transcript)

SID_E = '9c1f4e2a-7b3d-4c5e-8f6a-1b2c3d4e5f60'  # SFX's conversation before a /clear: in the merge record too
SID_F = '4d2b7e10-3a5c-4f8e-9b1d-6c7a8e9f0a12'  # a session of its own, not merged
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
AT = '2026-10-06T19:00:00Z'
REFUSED = 'sound was merged into guns: name guns'
NOTE = 'sound was merged into guns'
OUTSIDE = 'antigravity:builder'
GOLDEN = Path(__file__).parent / 'fixtures' / 'no_merge_listing.txt'


def status(*next_lines):
    return {'doing': '', 'next': list(next_lines), 'stuck': '', 'at': AT}


def merged(root, tab=False, leftover=False, by_tab=False):
    """guns (100, the target, job j1), ships (101), terrain (102, the coordinator, a day open); SFX, registered as
    sound, merged into guns under the new name effects (conversations SID_D and, before a /clear, SID_E); its record
    gone, as the merge leaves it. `tab`: SFX's tab still open (running, titled SFX). `leftover`: its record still
    there (a partial apply), registered as sound; `by_tab`: written by the tab's process (103), as after a /clear."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, day=DAY)
    put_file(root, SID_A, 'Weapons.', status=status('recoil'))
    put_file(root, SID_B, 'Craft.')
    put_file(root, SID_C, 'Terrain.')
    if leftover:
        process = {'pid': 103, 'procStart': str(START + 103)} if by_tab else {}
        put_file(root, SID_D, 'Sound effects.', name='sound', **process)
    if tab:
        write_record(root, 103, SID_D)
        write_transcript(root, SID_D, jsonl(title(SID_D, 'SFX')))
    with sessions._writing(project(root)) as conn:
        store.record_merge(conn, store.key_of(conn, SID_A), 'effects', 'plan01', 'backup/merge-plan01.db', {},
                           [{'ids': [SID_E, SID_D]}], ['SFX', 'sound'], AT)
    return root


def terrain(root):
    return me(root, sid=SID_C, pid=102)


def ships(root):
    return me(root, sid=SID_B, pid=101)


def guns_key(root):
    with sessions._reading(project(root)) as conn:
        return store.key_of(conn, SID_A)


def held(root):
    """What a refused command must leave as it was: the target's record, the coordinator's, every job."""
    return read_file(root, SID_A), read_coordinator(root), jobs_of(root)


def refusal(call, *args, **options):
    with pytest.raises(sessions.Refusal) as caught:
        call(*args, **options)
    return str(caught.value)


# -- routing callers follow a retired name ------------------------------------------------------------------------

def test_grant_follows_a_retired_name(tmp_path, capsys):
    merged(tmp_path)
    capsys.readouterr()
    assert sessions.run_grant(tmp_path, terrain(tmp_path), NOW, 'sound', 1, 'j1', state_of=alive) == 0
    said = capsys.readouterr()
    assert said.out.startswith('guns is cleared for its next task: j1.')
    assert NOTE in said.err
    assert list(read_coordinator(tmp_path)['grants']) == [SID_A]


@pytest.mark.parametrize('caller', [terrain, ships])  # the coordinator's queue, a peer's (two resolver calls)
def test_queue_follows_a_retired_name(tmp_path, capsys, caller):
    merged(tmp_path)
    capsys.readouterr()
    assert sessions.run_queue(tmp_path, caller(tmp_path), NOW, 'sound', job='Mix the shots',
                              state_of=alive, work=True) == 0
    assert NOTE in capsys.readouterr().err
    assert [job['owner'] for job in jobs_of(tmp_path) if job['title'] == 'Mix the shots'] == [guns_key(tmp_path)]


def test_wait_follows_a_retired_name(tmp_path, capsys):
    merged(tmp_path)
    capsys.readouterr()
    assert sessions.run_wait(tmp_path, ships(tmp_path), NOW, 'sound', 'Fit the gun', 'Test it', False,
                             state_of=alive) == 0
    assert NOTE in capsys.readouterr().err
    waiting = read_file(tmp_path, SID_B)['waiting']
    assert (waiting['on'], waiting['onId']) == ('guns', SID_A)


def test_status_on_follows_a_retired_name(tmp_path, capsys):
    merged(tmp_path)
    capsys.readouterr()
    assert sessions.run_status(tmp_path, ships(tmp_path), NOW, None, None, 'Waits on the shot sounds', 'sound',
                               state_of=alive) == 0
    assert NOTE in capsys.readouterr().err
    assert read_file(tmp_path, SID_B)['status']['stuckOn'] == SID_A


def test_backlog_from_follows_a_retired_name(tmp_path, capsys):
    merged(tmp_path)
    capsys.readouterr()
    assert sessions.run_backlog(tmp_path, ships(tmp_path), NOW, 'add', sender='sound', job='Fit the gun',
                                text_file=str(message_file(tmp_path, 'The whole message.')), state_of=alive,
                                work=True) == 0
    assert NOTE in capsys.readouterr().err
    assert [entry['fromId'] for entry in read_file(tmp_path, SID_B)['backlog']] == [SID_A]


def test_send_external_follows_a_retired_name(tmp_path, capsys, monkeypatch):
    merged(tmp_path)
    monkeypatch.chdir(project(tmp_path))  # an outside harness runs in the project's folder
    with sessions._writing(project(tmp_path)) as conn:
        store.add_external(conn, OUTSIDE, AT)
    capsys.readouterr()
    assert external.run_send(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)}, NOW, OUTSIDE, 'sound',
                             'Mix the shots', None, state_of=alive) == 0
    assert NOTE in capsys.readouterr().err
    assert [job['owner'] for job in jobs_of(tmp_path) if job['origin'] == 'external'] == [guns_key(tmp_path)]


def test_plan_add_follows_a_retired_name(tmp_path, capsys):
    merged(tmp_path)
    capsys.readouterr()
    assert sessions.run_plan(tmp_path, terrain(tmp_path), NOW, 'add', session='sound', count=1, tasks='j1',
                             state_of=alive) == 0
    assert NOTE in capsys.readouterr().err
    assert [item['sessionId'] for item in read_coordinator(tmp_path)['plan']] == [SID_A]


# -- structural callers refuse it ---------------------------------------------------------------------------------

@pytest.mark.parametrize('command', ['run_adopt', 'run_forget', 'run_recover_prompt'])
def test_adopt_refuses_a_retired_name(tmp_path, command):  # adopt, forget, recover-prompt: one resolver call
    merged(tmp_path)
    before = held(tmp_path)
    assert refusal(getattr(sessions, command), tmp_path, ships(tmp_path), NOW, 'sound', state_of=alive) == REFUSED
    assert held(tmp_path) == before


@pytest.mark.parametrize('command', ['run_adopt', 'run_forget', 'run_recover_prompt'])
def test_adopt_refuses_a_merged_source_left_over(tmp_path, command):  # its name never matches its own file
    merged(tmp_path, leftover=True)
    before = held(tmp_path), read_file(tmp_path, SID_D)
    assert refusal(getattr(sessions, command), tmp_path, ships(tmp_path), NOW, 'sound', state_of=alive) == REFUSED
    assert (held(tmp_path), read_file(tmp_path, SID_D)) == before


def test_close_ask_refuses_a_retired_name(tmp_path):
    merged(tmp_path)
    before = held(tmp_path)
    assert refusal(sessions.run_close_ask, tmp_path, terrain(tmp_path), NOW, 'sound', state_of=alive) == REFUSED
    assert held(tmp_path) == before


def test_key_refuses_a_retired_name(tmp_path):
    merged(tmp_path)
    before = held(tmp_path)
    assert refusal(key.run_key, tmp_path, terrain(tmp_path), NOW, 'sound', 'on', state_of=alive) == REFUSED
    assert held(tmp_path) == before


def test_seen_refuses_a_retired_name(tmp_path):
    merged(tmp_path)
    before = held(tmp_path)
    assert refusal(sessions_seen.run_seen, tmp_path, terrain(tmp_path), NOW, 'sound', state_of=alive) == REFUSED
    assert held(tmp_path) == before


def test_lead_refuses_a_retired_name(tmp_path):
    merged(tmp_path)
    before = held(tmp_path)
    assert refusal(sessions.run_project, tmp_path, terrain(tmp_path), NOW, ['new', 'Sound pass'], lead='sound',
                   state_of=alive) == REFUSED
    assert held(tmp_path) == before


def test_ask_for_refuses_a_retired_name(tmp_path):  # an ask on another session's card
    merged(tmp_path)
    before = held(tmp_path)
    assert refusal(sessions.run_ask, tmp_path, terrain(tmp_path), NOW, None, 'Which mix?', None, state_of=alive,
                   for_session='sound') == REFUSED
    assert held(tmp_path) == before


def test_park_refuses_a_retired_name(tmp_path):
    merged(tmp_path)
    before = held(tmp_path)
    assert refusal(sessions.run_park, tmp_path, terrain(tmp_path), NOW, 'sound', 'waits for review', None, False,
                   state_of=alive) == REFUSED
    assert held(tmp_path) == before


# -- precedence and pools -----------------------------------------------------------------------------------------

def test_grant_to_retired_name_of_a_closed_target_refused(tmp_path):
    merged(tmp_path)
    before = held(tmp_path)

    def guns_closed(pid, start):
        return sessions.State.GONE if pid == 100 else sessions.State.RUNNING

    assert refusal(sessions.run_grant, tmp_path, terrain(tmp_path), NOW, 'sound', 1, 'j1',
                   state_of=guns_closed) == 'guns is not running: grant it work when it runs.'
    assert held(tmp_path) == before


def test_a_running_only_caller_never_follows_to_a_closed_target(tmp_path):
    merged(tmp_path)
    gone = {100: sessions.State.GONE}
    with pytest.raises(sessions.UnknownSession):
        sessions.resolve_session(directory(tmp_path, states=gone), 'sound', follow_merged=True)
    assert sessions.resolve_session(directory(tmp_path, states=gone), 'sound', include_closed=True,
                                    follow_merged=True) == sessions.Who('guns', SID_A)


def test_live_session_with_the_name_wins(tmp_path, capsys):
    merged(tmp_path)
    write_record(tmp_path, 104, SID_F)
    write_transcript(tmp_path, SID_F, jsonl(title(SID_F, 'sound')))
    capsys.readouterr()
    for follow in (True, False):
        assert sessions.resolve_session(directory(tmp_path), 'sound', follow_merged=follow) == sessions.Who(
            'sound', SID_F)
    assert capsys.readouterr().err == ''


def test_closed_namesake_wins_over_record_for_wait(tmp_path):
    merged(tmp_path)
    put_file(tmp_path, SID_F, 'Other sound.', name='sound')  # closed, its file carries the name
    with pytest.raises(sessions.UnknownSession):  # wait's pool is running sessions: the namesake is not there either
        sessions.run_wait(tmp_path, ships(tmp_path), NOW, 'sound', 'Fit the gun', 'Test it', False, state_of=alive)
    assert read_file(tmp_path, SID_B)['waiting'] is None
    assert sessions.resolve_session(directory(tmp_path), 'sound', include_closed=True,
                                    follow_merged=True) == sessions.Who('sound', SID_F)


def test_new_name_resolves_before_rename(tmp_path, capsys):
    merged(tmp_path)
    capsys.readouterr()
    for follow in (True, False):  # every caller: the new name is the target's, not a retired one
        assert sessions.resolve_session(directory(tmp_path), 'Effects', follow_merged=follow) == sessions.Who(
            'guns', SID_A)
    assert capsys.readouterr().err == ''
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns'), title(SID_A, 'effects')))  # renamed at last
    assert sessions.resolve_session(directory(tmp_path), 'effects') == sessions.Who('effects', SID_A)


def test_registered_and_title_names_both_resolve(tmp_path):
    merged(tmp_path, tab=True)  # SFX's tab still open, titled SFX: never a candidate for its own old name
    for name in ('sound', 'SFX', 'sfx'):
        assert sessions.resolve_session(directory(tmp_path), name, follow_merged=True) == sessions.Who('guns', SID_A)
    assert refusal(sessions.resolve_session, directory(tmp_path), 'SFX') == 'SFX was merged into guns: name guns'


def test_id_prefix_of_a_merged_conversation_resolves(tmp_path):
    merged(tmp_path)
    for text in (SID_D[:8], SID_E[:13]):
        assert sessions.resolve_session(directory(tmp_path), text, follow_merged=True) == sessions.Who('guns', SID_A)
    assert refusal(sessions.resolve_session, directory(tmp_path), SID_E[:8]) == (
        f'{SID_E[:8]} was merged into guns: name guns')


def test_merged_note_on_stderr(tmp_path, capsys):
    merged(tmp_path)
    capsys.readouterr()
    assert sessions.resolve_session(directory(tmp_path), 'SOUND', follow_merged=True) == sessions.Who('guns', SID_A)
    assert capsys.readouterr().err.splitlines() == [NOTE]  # the name as recorded, not as typed


# -- the Directory's merge data ------------------------------------------------------------------------------------

def test_directory_carries_the_merge_data(tmp_path):
    merged(tmp_path)
    assert directory(tmp_path).merged == sessions.MergeLookup(
        names={'sfx': (SID_A, 'SFX'), 'sound': (SID_A, 'sound')}, ids={SID_E: SID_A, SID_D: SID_A},
        new_names={'effects': SID_A})


def test_merge_lookup_without_a_database_is_empty(tmp_path):
    assert not (project(tmp_path) / sessions.FILES_DIR / store.DB_NAME).exists()
    assert sessions.merge_lookup(project(tmp_path)) == sessions.MergeLookup(names={}, ids={}, new_names={})


def test_merge_lookup_with_the_tables_missing_is_empty(tmp_path):
    merged(tmp_path)
    path = project(tmp_path) / sessions.FILES_DIR / store.DB_NAME
    conn = sqlite3.connect(path)
    try:
        for table in ('merged_sessions', 'merges'):
            conn.execute(f'DROP TABLE {table}')
        conn.commit()
    finally:
        conn.close()
    assert sessions.merge_lookup(project(tmp_path)) == sessions.MergeLookup(names={}, ids={}, new_names={})


@pytest.mark.parametrize('bad', [None, b'SFX', ''])
def test_merge_lookup_skips_a_malformed_name(tmp_path, bad):  # a hand edit or damage: that name only, never a raise
    merged(tmp_path)
    conn = sqlite3.connect(project(tmp_path) / sessions.FILES_DIR / store.DB_NAME)
    try:
        conn.execute("UPDATE merged_sessions SET name = ? WHERE name = 'SFX'", (bad,))
        conn.execute('UPDATE merges SET new_name = ?', (b'effects',))
        conn.commit()
    finally:
        conn.close()
    assert directory(tmp_path).merged == sessions.MergeLookup(
        names={'sound': (SID_A, 'sound')}, ids={SID_E: SID_A, SID_D: SID_A}, new_names={})


# -- no merge: as before ------------------------------------------------------------------------------------------

def aged(path, days):
    """A transcript last written `days` before NOW, at midday UTC: the listing's local date holds in every zone
    within eleven hours of UTC."""
    stamp = (NOW - timedelta(days=days, hours=8)).timestamp()
    os.utime(path, (stamp, stamp))


def quiet_project(root):
    """No merge: guns (100) holding a request from ships; ships (101, registered as hulls) waiting on guns; terrain
    (102); sound, titled SFX, closed two days; VFX closed a month."""
    crew(root, statuses=('idle', 'busy', 'idle'))
    put_file(root, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships')])
    put_file(root, SID_B, 'Craft.', name='hulls', waiting=wait_on(SID_A, 'guns'))
    put_file(root, SID_D, 'Sound effects.', name='sound')
    put_file(root, SID_F, 'Old effects.', name='VFX')
    for sid in (SID_A, SID_B, SID_C):
        aged(root / 'projects' / 'C--Dev-Acme' / f'{sid}.jsonl', 0)
    aged(write_transcript(root, SID_D, jsonl(title(SID_D, 'SFX'))), 2)
    aged(write_transcript(root, SID_F, jsonl(title(SID_F, 'VFX'))), 30)


def test_no_merge_listing_unchanged(tmp_path):  # golden: captured from the code before the merge (BASE 2f978e4)
    quiet_project(tmp_path)
    assert listing(tmp_path) == GOLDEN.read_text(encoding='utf-8')
