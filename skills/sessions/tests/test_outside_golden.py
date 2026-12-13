"""j362 T1: today's Antigravity (AG) output pinned byte for byte before the outside-row code is refactored (Pi sessions
plan). Each output is a file under golden/ag/; a test compares by default. SINTER_GOLDEN_UPDATE=1 rewrites the files
(then read them: a golden is only worth what it shows). Volatile text is normalised on both sides by `normalise`: the
temp folder (any spelling) -> <TMP>, the repo checkout -> <REPO>; clocks are injected (NOW), ids come from the fixtures.
The hook golden reads harness/antigravity/ag_hook.py (the `sessions` target lists it as an input)."""
import importlib.util
import json
import os
import re
from datetime import timedelta
from pathlib import Path

import pytest

import sessions
import sessions_ag
import sessions_external as external
import sessions_files
import sessions_store as store
from helpers import (NOW, SID_A, SID_C, START, alive, coordinated, coordinator_file, crew, me, project,
                     use_home)

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / 'golden' / 'ag'
REPO = HERE.parent.parent.parent
HOOK_PATH = REPO / 'harness' / 'antigravity' / 'ag_hook.py'
UPDATE = os.environ.get('SINTER_GOLDEN_UPDATE') == '1'

STAMP = '2026-10-06T20:00:00Z'
GRANTED = '2026-10-06T19:30:00Z'
ROLE = 'orchestrator'
NAME = 'antigravity:orchestrator'
OTHER = 'antigravity:builder'
CHAT_A = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
CHAT_B = '9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d'
ROW_A = 'ag-' + CHAT_A
PREFIX = 'python "C:/cfg/skills/sessions/sessions.py"'
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}


def normalise(text, tmp_path):
    """The one place volatile text is fixed: the temp folder in every spelling, the checkout root."""
    for base, token in ((tmp_path, '<TMP>'), (REPO, '<REPO>')):
        for form in {str(base), str(base.resolve())}:
            for spelled in (form, form.replace('\\', '/'), form.replace('\\', '\\\\')):
                text = text.replace(spelled, token)
    return re.sub(r'<(TMP|REPO)>[\\/][^\s"\']*', lambda found: found.group(0).replace('\\\\', '/').replace('\\', '/'),
                  text)


def check(tmp_path, name, text):
    """Compare `text` (normalised) with golden/ag/<name>; rewrite it under SINTER_GOLDEN_UPDATE=1."""
    shown = normalise(text, tmp_path)
    path = GOLDEN / name
    if UPDATE:
        GOLDEN.mkdir(parents=True, exist_ok=True)
        path.write_bytes(shown.encode('utf-8'))
    assert path.is_file(), f'no golden {name}: run once with SINTER_GOLDEN_UPDATE=1'
    stored = path.read_bytes().decode('utf-8').replace('\r\n', '\n')  # git may check the file out with CRLF
    assert shown == stored, f'golden {name} differs'


# -- the world --------------------------------------------------------------------------------------------------------

@pytest.fixture
def board(tmp_path, monkeypatch):
    """Acme: guns, ships, terrain running (terrain the coordinator, day open), two AG names on the outside list, the
    install prefix file and every home / state folder temp ones. No chat joined."""
    use_home(monkeypatch, tmp_path / 'home')
    crew(tmp_path)
    folder = project(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={})
    with sessions._writing(folder) as conn:
        for name in (NAME, OTHER):
            store.add_external(conn, name, STAMP)
    prefix = tmp_path / 'skill' / 'ag-command.json'
    prefix.parent.mkdir()
    prefix.write_text(json.dumps({'prefix': PREFIX}), encoding='utf-8')
    monkeypatch.setattr(sessions_ag, 'PREFIX_FILE', prefix)
    return folder


def ag_env(tmp_path, chat=CHAT_A, **more):
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'SINTER_AG_STATE': str(tmp_path / 'ag-state'), **more}
    if chat is not None:
        env['ANTIGRAVITY_CONVERSATION_ID'] = chat
    return env


def coordinator_env(tmp_path):
    return {**me(tmp_path, sid=SID_C, pid=102), 'SINTER_AG_STATE': str(tmp_path / 'ag-state')}


def guns_env(tmp_path):
    return {**me(tmp_path), 'SINTER_AG_STATE': str(tmp_path / 'ag-state')}


def run(capsys, tmp_path, argv, env):
    """`sessions.main(argv, env)` as text: 'exit N' then what it printed."""
    capsys.readouterr()
    code = sessions.main(argv, env, NOW)
    return f'exit {code}\n' + capsys.readouterr().out


def ag(capsys, tmp_path, *argv, chat=CHAT_A):
    return run(capsys, tmp_path, ['ag', *argv], ag_env(tmp_path, chat))


def printed(capsys, call):
    """What a direct call prints, with its return code."""
    capsys.readouterr()
    code = call()
    return f'exit {code}\n' + capsys.readouterr().out


def refusal(call):
    with pytest.raises(sessions.Refusal) as refused:
        call()
    return str(refused.value) + '\n'


def coordinator_scope(tmp_path, call):
    """external release / remove as main runs them: one write transaction, the coordinator's window."""
    return sessions_files._in_scope(lambda: call(coordinator_env(tmp_path), lambda pid: pid == 102))


def add_job(folder, title, text=''):
    with sessions._writing(folder) as conn:
        return store.new_job(conn, store.key_of(conn, ROW_A), title, 'intake', STAMP, 'command', False, text=text)


def ag_grant(tasks):
    return {'name': NAME, 'count': 1, 'tasks': tasks, 'granted': GRANTED, 'pid': None, 'procStart': None}


def put_grants(tmp_path, grants):
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants=grants)


def board_json(capsys, tmp_path):
    capsys.readouterr()
    assert sessions.run_board(tmp_path, guns_env(tmp_path), NOW, state_of=alive, as_json=True) == 0
    return json.loads(capsys.readouterr().out)


def pretty(value):
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + '\n'


def ag_block(text):
    """The Antigravity heading and its rows, up to the next blank line."""
    lines = text.splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith('Antigravity ('))
    end = next((index for index in range(start + 1, len(lines)) if not lines[index].strip()), len(lines))
    return '\n'.join(lines[start:end]) + '\n'


# -- refusals before a name -------------------------------------------------------------------------------------------

def test_refusals_without_a_name(board, tmp_path, capsys):
    out = ag(capsys, tmp_path, 'join', '--role', ROLE, chat=None)  # NO_CONVERSATION
    assert sessions_ag.NO_CONVERSATION[:20] in out
    check(tmp_path, 'refusal_no_conversation.txt', out)
    given = ag_env(tmp_path, CLAUDE_CODE_SESSION_ID=SID_A)  # AG_ONLY: a Claude Code caller
    out = run(capsys, tmp_path, ['ag', 'join', '--role', ROLE], given)
    assert sessions_ag.AG_ONLY[:20] in out
    check(tmp_path, 'refusal_ag_only.txt', out)
    text = ''
    for argv in (['status', '--doing', 'x'], ['inbox'], ['go', '--entry', 'j1'], ['done', 'j1'], ['leave']):
        out = ag(capsys, tmp_path, *argv)
        assert sessions_ag.NOT_JOINED in out
        text += f'$ ag {" ".join(argv)}\n{out}'
    check(tmp_path, 'refusal_not_joined.txt', text)


# -- join, the working verbs, the board ------------------------------------------------------------------------------

def test_join_verbs_and_board(board, tmp_path, capsys):
    out = ag(capsys, tmp_path, 'join', '--role', ROLE)
    assert NAME in out and 'ag inbox' in out
    check(tmp_path, 'ag_join_briefing.txt', out)
    out = ag(capsys, tmp_path, 'join', '--role', ROLE, chat=CHAT_B)  # BOUND: the name is taken
    assert 'bound to another Antigravity chat' in out
    check(tmp_path, 'refusal_bound.txt', out)
    check(tmp_path, 'ag_status.txt', ag(capsys, tmp_path, 'status', '--doing', 'Mapping the hull', '--stuck',
                                         'Waits for the chart', '--on', 'user'))

    chat = tmp_path / 'ag-state' / 'chats' / f'{ROW_A}.json'  # what the hook leaves: busy, seen 10 s ago
    chat.parent.mkdir(parents=True)
    chat.write_text(json.dumps({'project': str(board), 'busy': True,
                                'seenAt': (NOW - timedelta(seconds=10)).strftime('%Y-%m-%dT%H:%M:%S.000Z')}),
                    encoding='utf-8')
    data = board_json(capsys, tmp_path)
    assert [each['name'] for each in data['antigravity']] == [NAME]
    check(tmp_path, 'board_json_sessions.json', pretty(data['sessions']))
    check(tmp_path, 'board_json_antigravity.json', pretty(data['antigravity']))
    capsys.readouterr()
    assert sessions.run_board(tmp_path, guns_env(tmp_path), NOW, state_of=alive) == 0
    check(tmp_path, 'board_text_ag_block.txt', ag_block(capsys.readouterr().out))
    listing = sessions.format_directory(sessions.build_directory(tmp_path, guns_env(tmp_path), NOW, state_of=alive))
    check(tmp_path, 'listing_ag_block.txt', ag_block(listing))  # the bare `sessions.py` page, liveness injected

    with sessions._writing(board) as conn:
        store.post_outbox(conn, NAME, SID_A, 'guns', 'Use the blue palette.', STAMP)
    assert sessions.run_queue(tmp_path, coordinator_env(tmp_path), NOW, NAME, job='Paint the hull',
                              text='Two coats.', state_of=alive, work=True) == 0
    check(tmp_path, 'ag_inbox.txt', ag(capsys, tmp_path, 'inbox'))
    check(tmp_path, 'ag_inbox_again.txt', ag(capsys, tmp_path, 'inbox'))

    [number] = [each for each in range(1, 20) if _is_open_job(board, each)]
    check(tmp_path, 'ag_go_not_cleared.txt', ag(capsys, tmp_path, 'go', '--entry', f'j{number}'))
    check(tmp_path, 'grant_on_ag_row.txt', printed(capsys, lambda: sessions.run_grant(
        tmp_path, coordinator_env(tmp_path), NOW, NAME, 1, f'j{number}', state_of=alive)))
    check(tmp_path, 'queue_on_ag_row.txt', printed(capsys, lambda: sessions.run_queue(
        tmp_path, coordinator_env(tmp_path), NOW, NAME, job='Test the hull', state_of=alive, work=True)))
    check(tmp_path, 'ag_go_cleared.txt', ag(capsys, tmp_path, 'go', '--entry', f'j{number}'))
    check(tmp_path, 'ag_done_not_started.txt', ag(capsys, tmp_path, 'done', 'j99'))
    check(tmp_path, 'ag_done.txt', ag(capsys, tmp_path, 'done', f'j{number}'))
    check(tmp_path, 'ag_leave_open_jobs.txt', ag(capsys, tmp_path, 'leave'))
    with sessions._writing(board) as conn:
        for each in store.open_jobs(conn, store.key_of(conn, ROW_A)):
            store.close_job(conn, each['id'], 'done', STAMP, 'command')
    check(tmp_path, 'ag_leave.txt', ag(capsys, tmp_path, 'leave'))


def _is_open_job(folder, number):
    with sessions._reading(folder) as conn:
        found = conn.execute('SELECT 1 FROM jobs WHERE id = ? AND closed_at IS NULL AND title = ?',
                             (number, 'Paint the hull')).fetchone()
    return found is not None


# -- the coordinator's verbs on an AG name ---------------------------------------------------------------------------

def test_claude_verb_refused_for_an_ag_row(board, tmp_path, capsys):
    assert sessions.main(['ag', 'join', '--role', ROLE], ag_env(tmp_path), NOW) == 0
    given = {**me(tmp_path, sid=SID_C, pid=102), 'SINTER_AG_STATE': str(tmp_path / 'ag-state')}
    text = ''
    for argv in (['forget', NAME], ['park', NAME, '--reason', 'Waits for the gun'], ['key', NAME, 'on']):
        out = run(capsys, tmp_path, argv, given)
        assert 'is an Antigravity chat' in out
        text += f'$ {" ".join(argv)}\n{out}'
    check(tmp_path, 'refusal_ag_target.txt', text)


def test_external_add_release_remove(board, tmp_path, capsys, monkeypatch):
    def add(name):
        return printed(capsys, lambda: external.run_external(
            tmp_path, coordinator_env(tmp_path), NOW, 'add', name, state_of=alive, in_chain=lambda pid: pid == 102))
    check(tmp_path, 'external_add_paste.txt', add('antigravity:mapper'))
    monkeypatch.setattr(sessions_ag, 'PREFIX_FILE', tmp_path / 'missing' / 'ag-command.json')
    check(tmp_path, 'external_add_no_prefix.txt', add('antigravity:planner'))
    monkeypatch.setattr(sessions_ag, 'PREFIX_FILE', tmp_path / 'skill' / 'ag-command.json')

    assert sessions.main(['ag', 'join', '--role', ROLE], ag_env(tmp_path), NOW) == 0
    capsys.readouterr()

    def release(name):
        return coordinator_scope(tmp_path, lambda env, chain: external.run_release(
            tmp_path, env, NOW, name, False, state_of=alive, in_chain=chain))

    def remove(name):
        return coordinator_scope(tmp_path, lambda env, chain: external.run_external(
            tmp_path, env, NOW, 'remove', name, state_of=alive, in_chain=chain))

    check(tmp_path, 'external_remove_bound.txt', refusal(lambda: remove(NAME)))
    check(tmp_path, 'external_release_not_bound.txt', refusal(lambda: release(OTHER)))
    check(tmp_path, 'external_release.txt', printed(capsys, lambda: release(NAME)))
    check(tmp_path, 'external_remove.txt', printed(capsys, lambda: remove(NAME)))


def test_release_moves_jobs_and_grant(board, tmp_path, capsys):
    assert sessions.main(['ag', 'join', '--role', ROLE], ag_env(tmp_path), NOW) == 0
    number = add_job(board, 'Map the hull')
    put_grants(tmp_path, {ROW_A: ag_grant(f'j{number}')})
    out = printed(capsys, lambda: coordinator_scope(tmp_path, lambda env, chain: external.run_release(
        tmp_path, env, NOW, NAME, False, state_of=alive, in_chain=chain)))
    assert f'j{number}' in out
    check(tmp_path, 'external_release_jobs_grant.txt', out)


# -- the hook's replies ----------------------------------------------------------------------------------------------

def load_hook():
    spec = importlib.util.spec_from_file_location('ag_hook_golden', HOOK_PATH)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    return hook


def test_hook_replies(board, tmp_path, capsys):
    hook = load_hook()
    own_prefix = tmp_path / 'plugin' / 'scripts' / 'ag-command.json'
    own_prefix.parent.mkdir(parents=True)
    own_prefix.write_text(json.dumps({'prefix': PREFIX}), encoding='utf-8')
    assert sessions.main(['ag', 'join', '--role', ROLE], ag_env(tmp_path), NOW) == 0
    capsys.readouterr()
    folder = str(board)
    env = {'SINTER_AG_STATE': str(tmp_path / 'ag-state'), 'ANTIGRAVITY_CONVERSATION_ID': CHAT_A,
           'CLAUDE_CONFIG_DIR': str(tmp_path / 'config')}

    def reply(event, **extra):
        data = {'hookEventName': event, 'conversationId': CHAT_A, 'workspacePaths': [folder], 'cwd': folder, **extra}
        return hook.reply(event, data, env, tmp_path, NOW, own_prefix)

    text = ''

    def record(label, out):
        nonlocal text
        text += f'$ {label}\n{out}\n'

    record('SessionStart', reply('SessionStart'))
    record('PreInvocation (first: briefing)', reply('PreInvocation'))
    record('PreInvocation (nothing new)', reply('PreInvocation'))
    with sessions._writing(board) as conn:
        store.post_outbox(conn, NAME, SID_C, 'terrain', 'Check the hull.', STAMP)
    record('PreInvocation (a message)', reply('PreInvocation'))
    number = add_job(board, 'Map the hull')
    put_grants(tmp_path, {ROW_A: ag_grant(f'j{number}')})
    record('PreInvocation (work cleared)', reply('PreInvocation'))
    record('Stop', reply('Stop'))
    check(tmp_path, 'hook_turn_lines.txt', text)

    def tool(target, name='write_file'):
        return reply('PreToolUse', toolCall={'name': name, 'args': {'Path': target, 'Content': 'x', 'Overwrite': True}})

    denied = tool(str(board / '.claude' / 'settings.json'))
    assert json.loads(denied)['decision'] == 'deny'
    check(tmp_path, 'hook_protected_refusal.txt', denied + '\n')
    check(tmp_path, 'hook_protected_refusal_claude_md.txt', tool(str(board / 'CLAUDE.md'), 'edit_file') + '\n')
    assert tool(str(board / 'src' / 'main.py')) == ''
