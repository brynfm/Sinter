"""What waits on the user: the one list, and that every surface prints its number and shows its items."""
import dataclasses
import json
from types import SimpleNamespace

import pytest

import sessions
import sessions_needs
import sessions_remote
import sessions_tick
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, crew,
                     jsonl, me, project, put_file, seat_codex, title, write_record, write_transcript)
from sessions_ask_items import Ask
from sessions_base import Record
from sessions_directory import Dormant, Row
from sessions_needs import needs, Reports, reports_of
from sessions_outside_rows import OutsideRow
from sessions_workload import Work

SID_E = '6172839a-c9c9-4c91-8f31-31665ddc9b7d'
PI_ROW = 'pi-0b9e2a51-3c7d-4f18-9e2a-6d5c4b3a2f10'
AT = '2026-10-06T19:00:00Z'
READY = Work(1, 1, 7, 'Fit the gun')
WAITING = Reports(19, 2, {'title': 'Install fails', 'at': AT})


def ask(number, why='Which way?', run='', at=AT, **fields):
    return Ask(id=number, run=run, why=why, at=at, **fields)


def file(sid, *asks, stuck=''):
    status = SimpleNamespace(stuck=stuck, stuck_on='user') if stuck else None
    return SimpleNamespace(session_id=sid, name=None, asks=asks, status=status)


def row(sid, state='idle', waiting_for=None, **fields):
    record = Record(pid=1, session_id=sid, address=None, status=state, waiting_for=waiting_for, cwd='', kind='interactive',
                    proc_start=None, status_updated_at=NOW)
    return dataclasses.replace(Row(name=sid[:4], address=None, status=state, short_id=sid[:8], session_id=sid, note=None,
                                   is_you=False, changed=False, folder='Acme', kind='interactive', open=0,
                                   waiting_on=None, record=record), **fields)


def closed(sid, **fields):
    return Dormant(name=sid[:4], last_active='', short_id=sid[:8], session_id=sid, note=None, open=0, **fields)


def outside(sid, stuck='Which crane?', on='user'):
    return OutsideRow(sid, sid, None, None, False, None, 0, stuck, on, on)


def listed(running=(), dormant=(), files=(), antigravity=(), pi_sessions=(), works=None, offers=(),
           reports=Reports(), seated=True):
    held = {item.session_id: item for item in files}
    listing = SimpleNamespace(running=list(running), dormant=list(dormant), files=held, antigravity=list(antigravity),
                              pi_sessions=list(pi_sessions),
                              display={item.session_id: item.name for item in (*running, *dormant)})
    return needs(listing, held, works or {}, offers, reports, seated)


def found(*args, **given):
    return listed(*args, **given).data()


def kinds(data):
    assert data['count'] == data['questions'] + data['atPc'] == len(data['items'])
    return [(item['kind'], item['atPc'], item.get('session'), item.get('ask')) for item in data['items']]


OWN = {'name': SID_D[:4], 'id': SID_D, 'why': 'Which way?', 'run': '', 'at': AT, 'later': False, 'gone': False}


@pytest.mark.parametrize('given, expected', [
    (dict(running=[row(SID_A)], files=[file(SID_A, ask(1), ask(2, 'Push', run='git push'), ask(3, 'Look', at_pc=True),
                                            ask(4, 'Later?', later=True), ask(5, 'Done?', answer='Yes.'))]),
     [('ask', False, SID_A, 1), ('ask', False, SID_A, 4), ('ask', True, SID_A, 2), ('ask', True, SID_A, 3)]),
    (dict(running=[row(SID_A)], files=[file(SID_A, stuck='Which sight?')]), [('stuck', False, SID_A, None)]),
    (dict(running=[row(SID_A)], files=[file(SID_A, ask(1, 'Which sight?'), stuck='Which sight?')]), [('ask', False, SID_A, 1)]),
    (dict(antigravity=[outside('ag-1'), outside('ag-2', on='blocked')],
          pi_sessions=[outside('pi-1'), outside('pi-2', None, '')]),
     [('stuck', False, 'ag-1', None), ('stuck', False, 'pi-1', None)]),
    (dict(running=[row(SID_A, 'waiting')]), [('prompt', True, SID_A, None)]),  # no word of what for: still a prompt
    (dict(running=[row(SID_A, 'waiting')], files=[file(SID_A, ask(1, dialog=True))]), [('ask', True, SID_A, 1)]),
    (dict(running=[row(SID_A, empty=True)]), []),
    # one conversation open in two windows: each thing once
    (dict(running=[row(SID_A), row(SID_A, 'waiting')], files=[file(SID_A, ask(1), stuck='Which sight?')]),
     [('prompt', True, SID_A, None), ('stuck', False, SID_A, None), ('ask', False, SID_A, 1)]),
    (dict(dormant=[closed(SID_D)], works={SID_D: READY}), [('open', True, SID_D, None)]),
    (dict(dormant=[closed(SID_D, coordinator=True)], works={SID_D: READY}), []),
    (dict(offers=[{'uuid': 'u', 'name': 'art', 'why': 'x', 'at': AT}]), [('offer', True, None, None)]),
    (dict(reports=WAITING, seated=False), [('reports', False, None, None)]),
    (dict(reports=WAITING, seated=True), []),
    (dict(seated=False), []),
    # the coordinator's command that a chat asks for too: the chat's, once
    (dict(running=[row(SID_C, coordinator=True), row(SID_A)], files=[
        file(SID_C, ask(1, 'Push', run='git push')), file(SID_A, ask(2, 'Ship', run='git  push'))]),
     [('ask', True, SID_A, 2)]),
])
def test_each_kind_is_one_item_in_its_part(given, expected):
    assert kinds(found(**given)) == expected


def test_a_closed_chats_ask_carries_its_own_fields_and_the_closed_coordinators_does_not():
    data = found(dormant=[closed(SID_D)], files=[file(SID_D, ask(1))])
    assert data['items'] == [{'kind': 'ask', 'atPc': False, 'session': SID_D, 'ask': 1, 'own': OWN}]
    gone = found(dormant=[closed(SID_D, transcript_gone=True)], files=[file(SID_D, ask(1))])
    assert gone['items'][0]['own'] == {**OWN, 'gone': True}
    lead = found(dormant=[closed(SID_D, coordinator=True)], files=[file(SID_D, ask(1))])
    assert lead['items'] == [{'kind': 'ask', 'atPc': False, 'session': SID_D, 'ask': 1}]
    for coordinator in (False, True):  # the phone and the digest say it from here
        shut = closed(SID_D, coordinator=coordinator, transcript_gone=True)
        assert listed(dormant=[shut], files=[file(SID_D, ask(1))]).items[0].is_gone


def test_an_outside_chats_question_carries_its_words_marked_as_outside_text():
    kept = SimpleNamespace(session_id='pi-1', status=SimpleNamespace(at=AT))
    words = {'name': 'pi-1', 'id': 'pi-1', 'why': '(outside, unverified) "Which crane?"', 'run': '', 'at': AT,
             'later': False, 'gone': False, 'outside': True}
    assert found(files=[kept], pi_sessions=[outside('pi-1')])['items'] == [
        {'kind': 'stuck', 'atPc': False, 'session': 'pi-1', 'own': words}]
    assert found(pi_sessions=[outside('pi-1')])['items'][0]['own'] == {**words, 'at': ''}


def test_the_oldest_report_is_the_oldest_with_a_date():
    rows = [{'title': title, 'at': at} for title, at in (('No date', ''), ('New', AT), ('Old', '2026-09-01T10:00:00Z'))]
    assert reports_of(rows, []).oldest['title'] == 'Old' and reports_of(rows[:1], []).oldest['title'] == 'No date'


def test_the_same_words_are_one_item_the_running_chats_and_at_the_pc_only_when_every_chats_is():
    data = found([row(SID_A)], [closed(SID_D)], [file(SID_D, ask(1, at='2026-10-01T10:00:00Z')), file(SID_A, ask(2, at_pc=True))])
    assert data['items'] == [{'kind': 'ask', 'atPc': False, 'session': SID_A, 'ask': 2, 'also': [SID_D[:4]]}]


def test_what_waits_at_the_pc_this_moment_is_drawn_first_and_an_unchecked_prompt_never_waits_now():
    asks = file(SID_A, ask(1))
    data = found([row(SID_A), row(SID_B, 'waiting', 'approve Bash')], files=[asks])
    assert kinds(data) == [('prompt', True, SID_B, None), ('ask', False, SID_A, 1)] and data['items'][0]['now'] is True
    data = found([row(SID_A), row(SID_B, 'waiting', status='waiting, unverified')], files=[asks])
    assert kinds(data) == [('ask', False, SID_A, 1), ('prompt', True, SID_B, None)]
    assert data['items'][1] == {'kind': 'prompt', 'atPc': True, 'session': SID_B, 'unverified': True}
    dialog = found([row(SID_A, 'waiting')], files=[file(SID_A, ask(1, dialog=True))])
    assert dialog['items'][0]['now'] is True  # the prompt's own mark


# -- one practice board, every surface --------------------------------------------------------------------------------

def stored(number, why, run='', **fields):
    return {'id': number, 'run': run, 'why': why, 'at': AT, **fields}


@pytest.fixture
def practice(tmp_path, monkeypatch):
    """One of each kind: guns asks, ships waits at a prompt and repeats a question, terrain is stuck; one closed chat
    asks, one closed chat has ready work; a Pi chat is stuck; an offer; a refused message and a report."""
    crew(tmp_path)
    write_record(tmp_path, 101, SID_B, status='waiting', waitingFor='approve Bash')
    put_file(tmp_path, SID_A, 'Guns.', asks=[stored(1, 'Which sight?'), stored(2, 'Push it', run='git push')], askLast=2)
    put_file(tmp_path, SID_B, 'Ships.', asks=[stored(1, 'which  sight?')], askLast=1)
    put_file(tmp_path, SID_C, 'Terrain.', status={'doing': '', 'next': [], 'stuck': 'Which biome?', 'stuckOn': 'user', 'at': AT})
    put_file(tmp_path, SID_D, 'Art.', name='art', asks=[stored(1, 'Which palette?')], askLast=1)
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'art')))
    put_file(tmp_path, SID_E, 'Models.', name='models')
    write_transcript(tmp_path, SID_E, jsonl(title(SID_E, 'models')))
    put_file(tmp_path, PI_ROW, None, name='pi:cranes', updatedAt=AT,
             status={'doing': '', 'next': [], 'stuck': 'Which crane?', 'stuckOn': 'user', 'at': AT})
    with sessions._writing(project(tmp_path)) as conn:
        import sessions_store as store
        store.new_job(conn, store.key_of(conn, SID_E), 'Paint', 'build', AT, 'command', current=False)
    import sessions_notes
    import sessions_offer_start
    import sessions_raised
    monkeypatch.setattr(sessions_offer_start, 'board_offers', lambda *_: [{'uuid': 'u-1', 'name': 'sound', 'why': 'music', 'at': AT}])
    monkeypatch.setattr(sessions_notes, 'refused_rows', lambda *_: [
        {'sender': 'guns', 'target': 'ships', 'title': 'Secret', 'at': AT, 'resent': resent} for resent in (False, True)])
    report = [{'where': '2026-10-01-x.md', 'title': 'Install fails', 'at': '2026-09-30T20:00:00Z'}]
    for part in (sessions, sessions_raised):  # the board holds its own binding
        monkeypatch.setattr(part, 'raised_data', lambda *_: report, raising=False)
    monkeypatch.setattr(sys_board(), 'raised_data', lambda *_: report)
    return tmp_path


def test_the_coordinators_own_line_says_the_boards_number_and_its_prompt_is_listed(practice, capsys):
    coordinated(practice)
    coordinator_file(practice, SID_C, 102, START + 102)
    write_record(practice, 102, SID_C, status='waiting', waitingFor='approve Edit')
    env = me(practice, sid=SID_C, pid=102)
    board = json.loads(said(capsys, lambda: sessions.run_board(practice, env, NOW, state_of=alive, as_json=True)))
    waiting = board['needs']['count']
    assert waiting == 9  # the coordinator's prompt in, the reports out
    line = f'coordinator · {waiting} waiting on you · no day open'
    assert said(capsys, lambda: sessions.run_here(practice, env, NOW, state_of=alive)) == f'{line}\n'
    here = json.loads(said(capsys, lambda: sessions.run_here(practice, env, NOW, state_of=alive, as_json=True)))
    tick = json.loads(said(capsys, lambda: sessions_tick.run_tick(practice, env, NOW, state_of=alive)))
    assert here['line'] == tick['here']['data'] == line
    text = said(capsys, lambda: sessions.run_board(practice, me(practice), NOW, state_of=alive))
    assert '  terrain: waiting for approve Edit.' in text.splitlines()


def test_a_closed_coordinators_question_keeps_its_words_in_the_boards_data(practice, capsys):
    coordinated(practice)
    coordinator_file(practice, SID_D, 999, START)
    data = json.loads(said(capsys, lambda: sessions.run_board(practice, me(practice), NOW, state_of=alive, as_json=True)))
    assert data['coordinator']['running'] is False
    assert [item['why'] for item in data['coordinator']['asks']] == ['Which palette?']


def sys_board():
    import sessions_board
    return sessions_board


def said(capsys, run):
    capsys.readouterr()
    assert run() == 0
    return capsys.readouterr().out


def test_every_surface_prints_the_one_number_and_shows_each_item(practice, capsys, monkeypatch):
    env = me(practice)
    data = json.loads(said(capsys, lambda: sessions.run_board(practice, env, NOW, state_of=alive, as_json=True)))
    waiting = data['needs']
    assert sorted(item['kind'] for item in waiting['items']) == [
        'ask', 'ask', 'ask', 'offer', 'open', 'prompt', 'reports', 'stuck', 'stuck']
    number = f'{waiting["count"]} ({waiting["questions"]} questions, {waiting["atPc"]} at the PC)'
    assert waiting['count'] == 9 and data['askSummary']['open'] == 3 and 'reports' not in data
    assert SID_D in [item['id'] for item in data['notRunning']]
    words = ('Which sight?', 'git push', 'Which palette?', 'Which biome?', 'approve Bash', 'open me: models', 'music',
             '1 report about Sinter and 1 undelivered message between chats',
             'pi:cranes: (outside, unverified) "Which crane?"')
    for brief in (False, True):
        board = said(capsys, lambda: sessions.run_board(practice, env, NOW, state_of=alive, brief=brief))
        assert f'Needs you: {number}; oldest ' in board
        assert [word for word in words if word not in board] == []
    phone = said(capsys, lambda: sessions_remote.run_remote(practice, env, NOW, None, state_of=alive))
    assert f'Waiting on you: {number}.' in phone
    assert [word for word in words if word not in phone] == []
    after = phone.split(f'{number}.\n')[1].splitlines()
    assert len([line for line in after if line not in ('When you can:', 'At the PC:')]) == waiting['count']
    digest = said(capsys, lambda: sessions.run_digest(practice, env, NOW, None, state_of=alive))
    section = digest.split('## Waits on you\n')[1].split('\n\n')[0].splitlines()
    assert section[0] == f'Needs you: {number}.' and len(section) == 1 + waiting['count']
    listing = sessions.build_directory(practice, env, NOW, alive)
    count = sessions_needs.read_needs(practice, listing, sessions.load_session_files(project(practice)), NOW).count
    monkeypatch.setattr('sessions_roadmap.build_directory', lambda *_, **__: listing)
    pages = practice / 'pages'
    pages.mkdir()
    for name in ('index.html', 'style.css', 'app.js'):
        (pages / name).write_text('', encoding='utf-8')
    said(capsys, lambda: sessions.run_roadmap(practice, env, NOW, source=pages))
    written = next(project(practice).rglob('roadmap-data.js')).read_text(encoding='utf-8')
    assert count == waiting['count'] and f'"needsYou": {count}' in written.replace('":', '": ').replace(':  ', ': ')


def test_with_a_coordinator_in_another_tool_the_reports_leave_the_list_and_the_numbers(practice, capsys, monkeypatch):
    coordinated(practice)
    seat_codex(project(practice))
    env = me(practice)
    data = json.loads(said(capsys, lambda: sessions.run_board(practice, env, NOW, state_of=alive, as_json=True)))
    assert data['needs']['count'] == 8 and all(item['kind'] != 'reports' for item in data['needs']['items'])
    assert data['reports'] == {'raised': 1, 'undelivered': 1, 'oldest': {'title': 'Install fails', 'at': '2026-09-30T20:00:00Z'}}
    line = 'Reports: 1 raised, 1 message undelivered in the last day; oldest: Install fails, 6 d. List: raised.'
    assert 'Reports:' not in said(capsys, lambda: sessions.run_board(practice, env, NOW, state_of=alive))
    monkeypatch.setattr(sys_board(), '_sees_outside', lambda *_: True)  # the user's own terminal
    assert line in said(capsys, lambda: sessions.run_board(practice, env, NOW, state_of=alive)).splitlines()
