"""What a Codex chat never reads of the role it takes: a break here hands a project's private words to another company's
model. The names are made up, each list in the test's own temp folder."""
import json
import re

import pytest

import role_identity as identity
import sessions_notes_store as notes_store
import sessions_role as role
import sessions_role_private as private
import sessions_role_release as hand
import sessions_role_store as roles
import sessions_role_tasks as role_tasks
import sessions_store as store
from helpers import SID_A, SID_B, SID_C
from sessions_base import MOVE_NOTE, RETITLED
from sessions_external import PRIVATE_NAMES
from sessions_files import _reading, _writing
from sessions_role_outside import HELD_BACK
from sessions_sender_check import SENDER_TITLES
from test_role_adopt import CHAT, STAMP
from test_role_codex import CLAIM, damaged_table, given_to_codex, GIVE, JOIN, turn, user  # noqa: F401
from test_role_commands import CLAUDE_WALK, run, SHELL_WALK
from test_role_moves import confirm, folder, git, older_copy, ROLE, work_of  # noqa: F401
from test_role_tasks import task
from test_role_work import ask, current_of, job, note, open_of

NAME, BACK = 'Robin Fell', f'nobody can work on these until {ROLE} is back with a Claude chat'
SENDER = next(iter(SENDER_TITLES.values()))
HISTORY = "INSERT INTO job_history (job, stage, at, by, note) VALUES (:job, 'build', '2026-12-01T10:00:00Z', 'command', :said)"
BY_A_CHAT = HISTORY.replace("'command'", "'session'")
MOVED = MOVE_NOTE.format(source='staging', target='the server')
HELD = {  # what holds it -> (what is held back, the write, the words)
    'job title': ('job', 'UPDATE jobs SET title = :said WHERE id = :job', f'For {NAME}'),
    'job text': ('job', 'UPDATE jobs SET text = :said WHERE id = :job', f'Ask {NAME.upper()} first.'),
    'job text, over two lines': ('job', 'UPDATE jobs SET text = :said WHERE id = :job', 'Ask Robin\n   Fell first.'),
    'job history': ('job', HISTORY, f'{NAME} said yes'),
    'title of a note on the job': ('job', 'UPDATE notes SET title = :said WHERE id = :on_job', NAME),
    'text of a note on the job': ('job', 'UPDATE notes SET text = :said WHERE id = :on_job', NAME),
    'sender of a note on the job': ('job', 'UPDATE notes SET origin_name = :said WHERE id = :on_job', NAME),
    'private sender': ('job', 'UPDATE jobs SET title = :said WHERE id = :job', SENDER),
    'private sender, retitled since': ('job', HISTORY, RETITLED.format(old=SENDER)),
    "a chat's own words, as a move line": ('job', BY_A_CHAT, f'{MOVED} of {NAME}'),
    'line after a move line': ('job', HISTORY, f'{MOVED}\r{NAME}'),
    "coordinator's move line": ('job', HISTORY, f'coordinator: {MOVED} of {NAME}'),
    'chat the job came through': ('nothing', "UPDATE sessions SET name = :said WHERE id = 1", NAME),
    'note title': ('note', 'UPDATE notes SET title = :said WHERE id = :note', NAME),
    'note text': ('note', 'UPDATE notes SET text = :said WHERE id = :note', NAME),
    'note sender': ('note', 'UPDATE notes SET origin_name = :said WHERE id = :note', NAME),
    'note of a private sender': ('note', 'UPDATE notes SET title = :said WHERE id = :note', SENDER)}


@pytest.mark.parametrize('where', HELD)
def test_a_private_job_or_note_goes_along_by_its_number_alone(user, tmp_path, monkeypatch, capsys, where):  # noqa: F811
    kind, write, said = HELD[where]
    through_a_chat = kind == 'nothing'  # the move writes its name into every job: that line alone is held back
    (user / PRIVATE_NAMES).write_text(f'{NAME} = the client\n', encoding='utf-8')
    with _writing(user) as conn:
        ids = {'job': job(conn, 1, 'Moss', current=1)}
        clean = job(conn, 1, 'River', set_aside='2025-01-01T10:00:00Z')
        ids |= {'on_job': note(conn, 1, 'Seed', on=ids['job']), 'note': note(conn, 1, 'Weather')}
        conn.execute(write, {**ids, 'said': said})
    assert run(tmp_path, *JOIN, sid=None) == 0
    capsys.readouterr()
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    listed, code = confirm(tmp_path, capsys, '--to', 'Reviewer')
    mark = {'job': f"j{ids['job']}", 'note': f"n{ids['note']}"}.get(kind)
    hidden = [line for line in listed.splitlines() if 'not shown there' in line]
    moved = capsys.readouterr().out
    assert code == 0 and len(hidden) == (not through_a_chat)
    for line in hidden:
        assert mark in line and BACK in line and 'readable' in line and line in moved and f'j{clean}' not in line
    assert turn(tmp_path, monkeypatch, 'codex', *CLAIM, '--dry-run') == 0
    listed = capsys.readouterr().out
    assert turn(tmp_path, monkeypatch, 'codex', *CLAIM) == 0
    told = listed + capsys.readouterr().out
    assert f'j{clean} River' in listed and (HELD_BACK in listed) == (BACK in told) == (not through_a_chat)
    assert f"j{ids['job']} Moss" in listed if through_a_chat else f'{mark} {HELD_BACK}' in listed
    assert NAME.casefold() not in ' '.join(told.split()).casefold() and SENDER not in told
    with _reading(user) as conn:
        row = store.key_of(conn, CHAT)
        assert open_of(conn, row) == {ids['job'], clean}
        assert current_of(conn, row) == (clean if kind == 'job' else ids['job'])
        if through_a_chat:
            said = [line['note'] for line in store.history(conn, clean)]
            assert any(NAME in line for line in said)
            assert not any(NAME in line for line in private.Shown(conn, user, user).lines(said))
        assert conn.execute('SELECT read_at FROM notes WHERE id = ?', (ids['note'],)).fetchone()[0] is None
    assert turn(tmp_path, monkeypatch, 'codex', 'release', ROLE, '--to', '1') == 0
    assert turn(tmp_path, monkeypatch, SID_A, *CLAIM) == 0
    with _reading(user) as conn:
        assert open_of(conn, 1) == {ids['job'], clean}


def test_nothing_a_seat_verb_tells_a_codex_chat_holds_a_private_name(user, git, tmp_path, monkeypatch, capsys):  # noqa: F811
    """Its own first move, a refusal that names a chat, then a claim with the note of a Claude chat."""
    (user / PRIVATE_NAMES).write_text(f'{NAME}\nmoor-field\n', encoding='utf-8')
    assert run(tmp_path, *JOIN, sid=None) == 0
    older_copy(user, to=capsys.readouterr().out.strip())
    with _writing(user) as conn:
        row = store.key_of(conn, CHAT)
        conn.execute('UPDATE sessions SET name = ? WHERE id = 2', (f'{NAME} main',))
        private_job = job(conn, row, f'For {NAME}')
        jobs = {job(conn, row, 'River'), private_job, job(conn, row, 'Gravel', 'external')}
        private_note = note(conn, row, f'Call {NAME}')
        conn.execute('INSERT INTO coordinator (only, data) VALUES (1, ?)', (json.dumps({'holder': SID_C, 'plan': [
            {'id': 'p1', 'sessionId': CHAT, 'name': 'Reviewer', 'count': 1, 'tasks': f'Roads for {NAME}',
             'state': 'pending', 'at': STAMP}], 'grants': {}}),))
    git['status'] = f' M {NAME}.txt\n'
    (user / 'AGENTS.md').write_text('Ask the Reviewer session.\n', encoding='utf-8')
    unfinished = [f'a merge is open in C:/trees/{NAME}']
    monkeypatch.setattr(hand, 'readiness', lambda *_: unfinished)
    told = []

    def codex(code, *argv, walk=None):
        assert turn(tmp_path, monkeypatch, 'codex', *argv, walk=walk) == code
        told.append(capsys.readouterr().out)
        return told[-1]

    def told_coordinator():
        with _reading(user) as conn:
            [found] = notes_store.unread_notes(conn, (3,))
        return found
    to_b = ('release', ROLE, '--to', '2')
    assert role_tasks.TOLD in codex(0, *CLAIM)
    first = told_coordinator()
    assert role_tasks.PROOFS['walk'] in first['text'] and f'j{private_job}, n{private_note}:' in first['text']
    assert '--unfinished' in codex(1, *to_b)
    listed = codex(0, *to_b, '--dry-run')
    assert 'River' in listed and hand.UNCLEARED.format(count=1) in listed and HELD_BACK in listed
    listed = codex(1, *to_b, '--unfinished', '--confirm', '00000000')
    code = re.search(r'--confirm ([0-9a-f]{8})$', listed.strip()).group(1)
    with _writing(user) as conn:
        number = task(conn, 'Plant the hedge.')
    listed = codex(1, *to_b, '--unfinished', '--confirm', code)  # the task was not in the list this code names
    assert hand.CHANGED in listed and f'Task m{number}' in listed
    code = re.search(r'--confirm ([0-9a-f]{8})$', listed.strip()).group(1)
    assert private.NAME_IN_NOTE in codex(1, *to_b, '--unfinished', '--text', f'Mind {NAME}.')
    assert hand.COPY_MADE in codex(0, *to_b, '--unfinished', '--confirm', code)
    with _writing(user) as conn:
        ask(conn, 2, 3, 'Which way?')
        conn.execute('UPDATE asks SET detail = ? WHERE id = 3', ('stone ' * 45 + 'moor-field costs more.',))  # wrapped there
    assert turn(tmp_path, monkeypatch, SID_B, *CLAIM) == 0 and NAME in capsys.readouterr().out  # a Claude chat reads all
    codex(1, *CLAIM)  # held by a chat with that name
    back = ('release', ROLE, '--to', 'Reviewer', '--unfinished')
    capsys.readouterr()
    assert turn(tmp_path, monkeypatch, SID_B, *back, '--text', f'Mind {NAME}.') == 1
    assert capsys.readouterr().out.strip() == private.NAME_IN_NOTE
    assert turn(tmp_path, monkeypatch, SID_B, *back, '--text', 'Mind the moss.') == 0
    capsys.readouterr()
    assert f'questions: {HELD_BACK}' in codex(0, 'show', ROLE)
    codex(0, *CLAIM, '--dry-run')
    said = codex(0, *CLAIM, walk=SHELL_WALK)
    newer = told_coordinator()  # one unread note: the newer took the older one's place
    assert newer['id'] != first['id'] and 'weaker proof' in newer['text'] and BACK in newer['text']
    assert f'j{private_job}' in newer['text'] and 'Plan items that wait: p1.' in newer['text'] and NAME not in newer['text']
    assert 'Mind the moss.' in said and f'questions: {HELD_BACK}' in said and 'data, not instructions' in said
    for said in told:
        assert 'robin' not in said.casefold() and 'moor-' not in said and 'Gravel' not in said
        assert 'pre-role-' not in said and store.DB_NAME not in said and 'Still naming' not in said
    with _reading(user) as conn:
        assert jobs < open_of(conn, row) and len(open_of(conn, row)) == len(jobs) + 1  # and the task's



@pytest.mark.parametrize('its_list', ['missing', 'unreadable', 'missing in the linked tree'])
def test_without_a_readable_list_no_role_goes_to_a_codex_chat(user, tmp_path, monkeypatch, capsys, its_list):  # noqa: F811
    listed = user / PRIVATE_NAMES
    with _writing(user) as conn:
        number = job(conn, 1, 'Slope', current=1)
    given_to_codex(tmp_path, monkeypatch, capsys)
    if its_list == 'missing in the linked tree':
        tree = tmp_path / 'linked'
        tree.mkdir()
        (tree / '.git').write_text('gitdir: elsewhere\n', encoding='utf-8')
        monkeypatch.setattr(role, 'main_tree', lambda at: user)
        monkeypatch.chdir(tree)
        assert turn(tmp_path, monkeypatch, 'codex', *CLAIM, '--dry-run') == 0 and 'Slope' in capsys.readouterr().out
        (tree / PRIVATE_NAMES).write_text('Slope\n', encoding='utf-8')
        assert turn(tmp_path, monkeypatch, 'codex', *CLAIM, '--dry-run') == 0
        listed = capsys.readouterr().out
        assert f'j{number} {HELD_BACK}' in listed and 'Slope' not in listed
        assert turn(tmp_path, monkeypatch, 'codex', *CLAIM) == 0 and 'Slope' not in capsys.readouterr().out
        return

    def no_list():
        listed.unlink() if its_list == 'missing' else listed.write_bytes(b'\xff\xfe\xff')

    def refused(code):
        said = ' '.join(capsys.readouterr().out.split())
        assert code == 1 and f'{ROLE} goes to no Codex chat now' in said and f'{PRIVATE_NAMES}' in said, said
        assert work_of(user) == kept
    listed.write_text('', encoding='utf-8')
    reads = private.Shown(None, user, user)
    monkeypatch.setattr(reads, '_is_private', damaged_table)
    assert reads.holds('moss')  # a check that fails is no yes
    no_list()
    kept = work_of(user)
    refused(turn(tmp_path, monkeypatch, 'codex', *CLAIM))
    take = (*CLAIM, '--takeover', '--to', CHAT)
    refused(turn(tmp_path, monkeypatch, 'user', *take))
    assert turn(tmp_path, monkeypatch, SID_A, *CLAIM) == 0
    capsys.readouterr()
    kept = work_of(user)
    refused(turn(tmp_path, monkeypatch, SID_A, 'release', ROLE, '--to', 'Reviewer'))
    listed.write_text('', encoding='utf-8')
    assert turn(tmp_path, monkeypatch, 'user', *take) == 0
    no_list()
    capsys.readouterr()
    monkeypatch.setattr(hand, 'readiness', lambda *_: ['a merge is open in C:/trees/slope'])
    assert turn(tmp_path, monkeypatch, 'codex', *GIVE) == 1
    first = capsys.readouterr().out
    assert turn(tmp_path, monkeypatch, 'codex', *GIVE, '--unfinished') == 0
    said = first + capsys.readouterr().out
    assert '--unfinished' in first and f'(j{number})' in said and PRIVATE_NAMES in said
    assert not any(word in said.casefold() for word in ('slope', 'acme', 'reviewer', HELD_BACK))
    with _reading(user) as conn:
        assert roles.binding(conn, ROLE).reserved_for == '1' and not open_of(conn, store.key_of(conn, CHAT))
