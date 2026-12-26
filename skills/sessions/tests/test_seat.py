"""Who holds the coordinator's seat (sessions_seat.py), and every reader of it, the board (sessions_board.py)
too. golden/seat_claude_holder.json pins what a Claude holder's readers print: SINTER_GOLDEN_UPDATE=1 writes it again,
then read the difference."""
import dataclasses
import json
import os
import re
from datetime import timedelta
from pathlib import Path

import pytest

import outside_hook_core as core
import outside_hook_process
import role_facts
import role_fence
import role_identity as identity
import sessions
import sessions_ag
import sessions_land_worktree as worktree
import sessions_msg_members as msg_members
import sessions_msg_store as msg_store
import sessions_offer
import sessions_offer_outside as offer_outside
import sessions_outside
import sessions_outside_verbs as outside_verbs
import sessions_pi_caller
import sessions_pi_session as pi_session
import sessions_press
import sessions_role_seat as role_seat
import sessions_role_store as roles
import sessions_role_tasks as role_tasks
import sessions_seat as seat
import sessions_seat_move as moves
import sessions_store as store
import sessions_usage as usage
from board_contract import board_problems
from helpers import (CODEX_SEAT, CODEX_SEAT_CHAT, NOW, SID_A, SID_B, SID_C, START, coordinated, coordinator_file,
                     crew, jsonl, me, model_request, move_seat, project, put_file, read_coordinator, seat_codex,
                     seen_all, title, triaged, use_home, write_transcript)
from outside_cases import go_env
from sessions import State
from sessions_coordination import clearance
from sessions_external import PRIVATE_NAMES
from sessions_files import load_session_files
from sessions_offer import Offer
from sessions_role_codex import SeatCaller
from sessions_role_private import LIST_MISSING, Shown
from test_role_commands import Console, never_opened, run as run_role

GOLDEN = Path(__file__).resolve().parent / 'golden' / 'seat_claude_holder.json'
UPDATE = os.environ.get('SINTER_GOLDEN_UPDATE') == '1'
AT = '2026-10-06T19:00:00Z'
AG_CHAT = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
PI_SESSION = '7c1e9a20-3b4d-4f5e-8a6b-9c0d1e2f3a4b'
CLAUDE_STORES = ('unbound running', 'bound running', 'bound not running', 'no coordinator')


def bind_claude(folder):
    """terrain (process 102) as the seat's holder, by its binding."""
    with sessions._writing(folder) as conn:
        row = store.party(conn, SID_C, 'terrain')
        roles.add_member(conn, roles.Member('coordinator', str(row), row, 'claude', 102, str(START + 102), 'terrain', AT,
                                            'session', None))
        move_seat(conn, str(row))
        return str(row)


class World:
    """guns (100: j1, j2), ships (101: j3, j4) and terrain (102, the coordinator) in one project, driven through main."""

    def __init__(self, root, state, monkeypatch, capsys):
        self.root, self.capsys, self.said = root, capsys, {}
        crew(root)
        coordinated(root)
        seen_all(root)
        self.folder = project(root)
        for sid, note, lines in ((SID_A, 'Weapons.', ('recoil', 'spread')), (SID_B, 'Craft.', ('hull', 'mast'))):
            put_file(root, sid, note, status={'doing': '', 'next': list(lines), 'stuck': '', 'at': AT})
        put_file(root, SID_C, 'Paces.')
        if state != 'no coordinator':
            coordinator_file(root, SID_C, 102, START + 102, triage=triaged(SID_A, SID_B),
                             released={SID_A: '2026-10-06T18:00:00Z', SID_B: '2026-10-06T18:00:00Z'})
        if state.startswith('bound'):
            bind_claude(self.folder)
        if state == 'codex':
            seat_codex(self.folder)
        with sessions._writing(self.folder) as conn:
            store.add_external(conn, 'antigravity:builder', AT)
        gone = {102} if state == 'bound not running' else set()
        for reader in ('_windows_state', '_linux_state', '_darwin_state'):
            monkeypatch.setattr(outside_hook_process, reader,
                                lambda pid, start: State.GONE if pid in gone else State.RUNNING)
        monkeypatch.setattr(identity, 'read_walk', lambda pid=None: [identity.Proc(9, 1, 'claude.exe', 4, '')])
        monkeypatch.setattr(identity, 'open_console', lambda: None)
        prefix = root / 'ag-command.json'
        prefix.write_text(json.dumps({'prefix': 'python sessions.py'}), encoding='utf-8')
        monkeypatch.setattr(sessions_ag, 'PREFIX_FILE', prefix)
        monkeypatch.chdir(self.folder)

    def run(self, env, *argv, only=None):
        """`argv` through main; what it printed kept under its words. `only`: the lines holding this."""
        self.capsys.readouterr()
        try:
            code = sessions.main(list(argv), env, NOW)
        except SystemExit as ended:
            code = ended.code
        said = self.capsys.readouterr()
        lines = [*said.out.splitlines(), *(f'stderr: {line}' for line in said.err.splitlines())]
        return self.keep(' '.join(argv), [f'exit {code}', *(line for line in lines if only is None or only in line)])

    def keep(self, name, lines):
        self.said[f'{len(self.said):02}. {name}'] = lines
        return '\n'.join(lines)

    def argv(self, chat, *argv):
        return self.run({'guns': me(self.root), 'ships': me(self.root, SID_B, 101),
                         'terrain': me(self.root, SID_C, 102)}[chat], *argv)

    def guns(self, *argv, **more):
        self.run(me(self.root), *argv, **more)

    def ships(self, *argv, **more):
        self.run(me(self.root, SID_B, 101), *argv, **more)

    def terrain(self, *argv, **more):
        self.run(me(self.root, SID_C, 102), *argv, **more)

    def outside(self, *argv):
        env = {'CLAUDE_CONFIG_DIR': str(self.root), 'SINTER_AG_STATE': str(self.root / 'ag-state'),
               'ANTIGRAVITY_CONVERSATION_ID': AG_CHAT}
        return self.run(go_env(env, NOW) if argv[0] == 'go' else env, 'ag', *argv)

    def pi_gate(self):
        """Pi's project gate, the seam `pi session` asks before every verb."""
        header = self.root / 'pi-session.jsonl'
        header.write_text(json.dumps({'type': 'session', 'cwd': str(self.folder)}) + '\n', encoding='utf-8')
        try:
            said = sessions_pi_caller.pi_project({'PI_SESSION_ID': PI_SESSION, 'PI_SESSION_FILE': str(header)},
                                                 self.folder).name
        except sessions.Refusal as refused:
            said = str(refused)
        return self.keep('pi gate', [said])

    def shown(self):
        """What the board, the listing and the checks say now."""
        self.terrain('board')
        self.guns('board', '--json')
        self.terrain('board', '--json')
        self.guns()
        self.guns('ready')
        self.guns('ready', '--json')
        self.guns('check', only='oordinator')
        self.guns('here')
        self.terrain('here')
        self.guns('grants')
        self.guns('park')

    def record(self):
        self.keep('record', json.dumps(read_coordinator(self.root), indent=1, sort_keys=True).splitlines())

    def every_reader(self):
        self.guns('register', '--note', 'Weapons.')
        self.guns('go', '--entry', 'j1')
        self.shown()
        self.guns('plan')
        self.guns('day', 'open', '--unlimited')
        self.terrain('day', 'open', '--unlimited', '--at-once', '3')
        self.terrain('grant', 'guns', '--count', '1', '--tasks', 'j1')
        self.guns('go', '--entry', 'j1')
        self.guns('go', '--task', 'polish')
        self.ships('park', '--reason', 'waits for wood')
        self.ships('go', '--entry', 'j3')
        self.guns('park', 'ships', '--reason', 'no')
        self.guns('park')
        self.ships('park', '--off')
        self.guns('status', '--next', 'spread')
        self.guns('queue', 'ships', '--job', 'Fit the mast', '--work')
        self.guns('queue', 'terrain', '--job', 'Fit the keel', '--work')
        self.guns('queue', 'ships')
        self.terrain('queue', 'guns', '--job', 'Fit the sight', '--work')
        self.terrain('queue', 'guns')
        self.ships('backlog')
        self.guns('jobs')
        self.ships('triage')
        self.ships('triage', 'done')
        self.guns('reach', '--to', 'ships', '--json')
        self.guns('reach', '--to', 'terrain', '--json')
        self.outside('join', '--role', 'builder')
        self.outside('status', '--doing', 'the hull')
        self.terrain('queue', 'antigravity:builder', '--job', 'Paint the hull', '--work')
        self.outside('go', '--entry', 'j7')
        self.terrain('grant', 'antigravity:builder', '--count', '1', '--tasks', 'j7')
        self.outside('go', '--entry', 'j7')
        self.outside('inbox')
        self.pi_gate()
        self.shown()
        self.terrain('day', 'pause', '--until', '2026-10-06T23:30:00Z', '--reason', 'lunch')
        self.ships('go', '--entry', 'j3')
        self.terrain('day', 'resume')
        self.two_released_in_one_run()
        self.guns('halt', 'pause', '--words', 'stop for now')
        self.guns('halt', 'resume', '--words', 'go on')
        self.guns('halt')
        self.terrain('day', 'close')
        self.record()
        return self.said

    def two_released_in_one_run(self):
        """Both chats' grants end with their jobs, and one advance gives both the next: the second grant is worked out
        from what the first one changed."""
        self.terrain('grant', 'ships', '--count', '1', '--tasks', 'j3')
        self.terrain('plan', 'add', 'guns', '--count', '1', '--tasks', 'j2')
        self.terrain('plan', 'add', 'ships', '--count', '1', '--tasks', 'j4')
        with sessions._writing(self.folder) as conn:
            for number in (1, 3):
                store.close_job(conn, number, 'done', '2026-10-06T19:30:00Z', 'command')
        self.terrain('advance', '--json')
        self.record()
        self.terrain('plan')


def offer_pi(world):
    """An offer of a Pi role is refused for the next thing missing here, past the coordinator's check."""
    with sessions._reading(world.folder) as conn, pytest.raises(sessions.Refusal) as refused:
        offer_outside._refuse_pi(conn, world.folder, me(world.root),
                                 Offer(1, PI_SESSION, 'Hull', 'hull', 'the hull', 'due', AT, harness='pi'))
    return str(refused.value)


def merge_a_parked_chat(world):
    with sessions._writing(world.folder) as conn:
        parks = {SID_A: {'name': 'guns', 'by': 'self', 'reason': 'wood', 'since': AT}}
        store.write_coordinator(conn, {**(store.read_coordinator(conn) or {}), 'parks': parks}, AT)
    return world.argv('guns', 'merge', '--from', 'ships')


def list_without_fence(world):
    """The user switched the role's check off: the command itself refuses, and names the holder."""
    with sessions._writing(world.folder) as conn:
        store.set_setting(conn, role_fence.ROLE_FENCE_OFF_KEY, ['coordinator'])
    said = world.argv('guns', 'queue', 'ships')
    with sessions._writing(world.folder) as conn:
        store.set_setting(conn, role_fence.ROLE_FENCE_OFF_KEY, [])
    return said


def send_from_outside(world):
    return world.run({'CLAUDE_CONFIG_DIR': str(world.root)}, 'send', '--external', 'antigravity:builder', '--to', 'guns',
                     '--text', 'Trim the sail.')


def text_file(world, text):
    path = world.folder / 'words.txt'
    path.write_text(text, encoding='utf-8')
    return str(path)


def pi_chat(world):
    return sessions_outside.OutsideCaller(world.folder, PI_SESSION, 'pi-' + PI_SESSION, 'pi:scout')


def send_from_pi(world):
    with sessions._writing(world.folder) as conn:
        store.add_external(conn, 'pi:scout', AT)
    world.capsys.readouterr()
    try:
        outside_verbs.run_send(pi_chat(world), {'CLAUDE_CONFIG_DIR': str(world.root)}, NOW, 'guns',
                               text_file(world, 'Trim the sail.'), sessions_outside.PI)
    except sessions.Refusal as refused:
        return str(refused)
    return world.capsys.readouterr().out


def close_with_a_note(world):
    """A job of the Antigravity chat that names no sender, so its note is the coordinator's."""
    row = 'ag-' + AG_CHAT
    with sessions._writing(world.folder) as conn:
        store.queue_work(conn, row, 'antigravity:builder', None, 'none', 'none', 'Sew the flag', '', AT)
        number = conn.execute("SELECT id FROM jobs WHERE title = 'Sew the flag'").fetchone()[0]
        conn.execute('UPDATE jobs SET current = 1, origin_from = NULL WHERE id = ?', (number,))
    said = world.outside('done', f'j{number}', '--note-file', text_file(world, 'Sewn.'))
    with sessions._reading(world.folder) as conn:
        assert store.job(conn, number)['closed_at'] is None
    return said


def board_json(world):
    """What the dashboard and the extension read of the seat, the whole board held against the mod's types."""
    board = json.loads(world.argv('guns', 'board', '--json').splitlines()[1])
    assert board_problems(board) == []
    assert not any(row['id'] in (CODEX_SEAT, CODEX_SEAT_CHAT) for row in board['sessions'] + board['notRunning'])
    return json.dumps(board['coordinator'])


def reach_a_cold_chat(world):
    asked = NOW - timedelta(hours=2)
    write_transcript(world.root, SID_B, jsonl(title(SID_B, 'ships'), model_request(asked, 150_000, SID_B)))
    return world.argv('guns', 'reach', '--to', SID_B)


def triage_due(world):
    with sessions._writing(world.folder) as conn:
        data = store.read_coordinator(conn)
        store.write_coordinator(conn, {**data, 'triage': {SID_B: data['triage'][SID_B]}}, AT)
    return world.argv('guns', 'jobs')


CODEX_NAME = f'{CODEX_SEAT} (Planner, Codex)'
COORDINATES = f"a Claude coordinator's alone. {CODEX_NAME} coordinates this project now"
HELD = f'coordinator is held by {CODEX_SEAT}'  # the role check's own words
WAITS = f'an OK needs a Claude coordinator, and {CODEX_NAME} coordinates now'
CODEX_READERS = (  # what, (chat, words typed) or a call, what it says; in order: a row sees what the rows before it did
    ('board', ('guns', 'board'), f'Acme: coordinator {CODEX_NAME}, never seen. '),
    ('board --json', board_json, f'{{"name": "{CODEX_NAME}", "id": "{CODEX_SEAT}", "running": true, '
     '"harness": "codex", "lastSeen": null, "fableMark": null, "state": null, "stuck": "", '),
    ('listing', ('guns',), f'The coordinator here is {CODEX_NAME} (write to it: {seat.ROLE_ADDRESS}). Never seen.'),
    ('check', ('guns', 'check'), f'ok    coordinator: {CODEX_NAME}, never seen'),
    ('ready', ('guns', 'ready'), f'ok    coordinator: {CODEX_NAME}, never seen'),
    ('ready, its roles', ('guns', 'ready'), 'ok    role coordinator: registered'),
    ('ready --json', ('guns', 'ready', '--json'), '{"coordinator": "running"'),
    ('status line', ('ships', 'status', '--doing', 'the hull'),
     f'The coordinator here is {CODEX_NAME} (write to it: {seat.ROLE_ADDRESS}). Never seen.'),
    ('park', ('guns', 'park'), 'No session is parked.'),
    ('grants', ('guns', 'grants'), 'No grants, parks or recent take-backs.'),
    ('here', ('guns', 'here'), 'no current task · next j1 +1'),
    ('reach a cold chat', reach_a_cold_chat, 'allow: coordinator outside Claude'),
    ('queue to another chat', ('guns', 'queue', 'ships', '--job', 'Fit the mast', '--work'), 'Queued for ships as j5'),
    ('list a queue', ('guns', 'queue', 'ships'), HELD),
    ('drop from a queue', ('guns', 'queue', 'ships', '--drop', 'j5'), HELD),
    ('list a queue, role check off', list_without_fence, f"Listing a queue and --drop are the coordinator's: {CODEX_NAME}. Write to it"),
    ('backlog', ('ships', 'backlog'), 'Fit the mast'),
    ('jobs', ('ships', 'jobs'), 'Fit the mast'),
    ('triage', ('ships', 'triage'), 'Fit the mast'),
    ('triage done', ('ships', 'triage', 'done'), 'Triage stamped for'),
    ('triage due', triage_due, 'Triage first: '),
    ('day', ('guns', 'day', 'open', '--unlimited'), HELD),
    ('grant', ('guns', 'grant', 'ships', '--count', '1', '--tasks', 'j3'), HELD),
    ('plan', ('guns', 'plan', 'add', 'ships', '--count', '1', '--tasks', 'j3'), COORDINATES),
    ('advance', ('guns', 'advance', '--json'), COORDINATES),
    ('notes of another chat', ('guns', 'notes', '--for', 'ships'), f'notes --for: {COORDINATES}'),
    ('remote', ('guns', 'remote', 'on'), f'remote: {COORDINATES}'),
    ('external add', ('guns', 'external', 'add', 'antigravity:painter'), COORDINATES),
    ('offer', ('guns', 'offer', '--name', 'Hull', '--owns', 'the hull', '--why', 'due'),
     f"offer is the coordinator's: {CODEX_NAME}. Write to it: {seat.ROLE_ADDRESS}"),
    ('offer pi', offer_pi, offer_outside.NO_PI_EXTENSION),
    ('Pi verbs', lambda world: world.pi_gate(), 'Acme'),
    ('Antigravity verbs', lambda world: world.outside('join', '--role', 'builder'), 'exit 0'),
    ('Pi send', send_from_pi, 'it sees this when it next runs board or grants'),
    ('send --external', send_from_outside, 'it sees this when it next runs board or grants'),
    ('external clear', ('guns', 'external', 'clear', 'j1'), f"external clear is the coordinator's: {CODEX_NAME}"),
    ('Antigravity done with a note', close_with_a_note, outside_verbs.NO_WAY_TO_SEAT),
    ('account request', lambda world: usage._write_request(world.root, me(world.root), NOW, 'levelKeep', True,
                                                           sessions.process_state),
     f'nothing applies it now: {CODEX_NAME} coordinates'),
    ('land-ok', ('guns', 'decided', 'land-ok j1 abc', '--where', 'docs/a.md'), WAITS),
    ('any decision', ('guns', 'decided', 'blue sails', '--where', 'docs/a.md'), 'Logged d1'),
    ('--ok of a landing', lambda world: worktree.ok_refusal(world.folder, me(world.root), 'd1', 'land-ok j1 abc', True),
     WAITS),
    ('merge a parked chat', merge_a_parked_chat, 'guns is parked'),
    ('halt', ('guns', 'halt', 'pause', '--words', 'stop for now'), 'advance, the mod'),
    ('halt relayed', ('guns', 'halt', 'stop', '--relayed', '--words', 'stop'),
     'The user ends a halt in their own terminal'),
    ('halt resume', ('guns', 'halt', 'resume', '--words', 'go on'), f'halt resume by a session: {COORDINATES}'),
)


def normalised(said, root):
    """Every printed line with this run's folders named <TMP> and <REPO>, slashes one way, and without what follows this
    machine's clock: local times, and the day the test wrote its files."""
    places = [(form, '<TMP>') for form in {str(root), str(root.resolve())}]
    places.append((str(Path(__file__).resolve().parents[3]), '<REPO>'))

    def one(line):
        for form, named in places:
            for spelled in (form.replace('\\', '\\\\'), form, form.replace('\\', '/')):
                line = line.replace(spelled, named)
        line = re.sub(r'(?<![T\d:-])(?:\d{4}-\d\d-\d\d )?\d\d:\d\d(?!:?\d)', '<CLOCK>', line)
        line = re.sub(r'(?<="endsAt": ")[^"]*', '<DAY END>', line)  # local midnight
        line = re.sub(r'last active \d{4}-\d\d-\d\d', 'last active <DAY>', line)
        return re.sub(r'<(?:TMP|REPO)>[^\s"\']*', lambda found: re.sub(r'\\+', '/', found.group()), line)
    return {name: [one(line) for line in lines] for name, lines in said.items()}


def test_a_claude_holder_reads_as_before(tmp_path, monkeypatch, capsys):
    """Fault: a reader moved to the seat prints or writes something else for a Claude holder, or for no holder."""
    found = {}
    monkeypatch.setattr(sessions_press, 'PLATFORM', 'linux')  # Windows alone names the command that picks a backup
    for number, state in enumerate(CLAUDE_STORES):
        root = tmp_path / f'store{number}'
        use_home(monkeypatch, tmp_path / f'home{number}')
        found[state] = normalised(World(root, state, monkeypatch, capsys).every_reader(), root)
    if UPDATE:
        GOLDEN.write_bytes((json.dumps(found, indent=1, ensure_ascii=False) + '\n').encode('utf-8'))
    held = json.loads(GOLDEN.read_text(encoding='utf-8'))
    changed = [f'{state} / {name}' for state in held for name in {**held[state], **found[state]}
               if held[state].get(name) != found[state].get(name)]
    assert not changed, 'reads otherwise than before: ' + '; '.join(changed)


@pytest.mark.parametrize('state', ['no agreement section', 'no role tables', 'record alone', 'claude', 'codex', 'left',
                                   'revoked', 'member left', 'vacant', 'reserved', 'nobody'])
def test_project_seat_per_binding_state(tmp_path, state):
    """Faults: a chat outside Claude read as nobody or as a running process, a dead one as alive, an empty seat as held;
    two answers to who the Claude holder is; an older store read as busy, so a listing loses its coordinator."""
    crew(tmp_path)
    if state != 'no agreement section':
        coordinated(tmp_path)
    folder = project(tmp_path)
    parks = {SID_A: {'name': 'guns', 'by': 'self', 'reason': 'wood', 'since': AT}}
    if state != 'nobody':
        coordinator_file(tmp_path, SID_C, 102, START + 102, parks=parks)
    if state in ('claude', 'vacant', 'reserved'):
        row = bind_claude(folder)
    if state in ('vacant', 'reserved'):
        with sessions._writing(folder) as conn:
            move_seat(conn, None, reserved_for=row if state == 'reserved' else None)
    if state in ('codex', 'left', 'revoked', 'member left'):
        seat_codex(folder, label='Planner\nPad', chat_state=state if state in ('left', 'revoked') else 'member')
    if state == 'member left':
        with sessions._writing(folder) as conn:
            roles.set_left(conn, 'coordinator', CODEX_SEAT, AT)
    if state == 'no role tables':
        with sessions._writing(folder) as conn:
            for table in ('role_bindings', 'role_members'):
                conn.execute(f'DROP TABLE {table}')
    claude, found = sessions.project_coordinator(folder), seat.project_seat(folder, foreign=state == 'no role tables')
    if state in ('no agreement section', 'vacant', 'reserved', 'nobody'):
        assert (claude, found, seat.closed_to_seat(folder, 'day')) == (None, None, None)
        with sessions._reading(folder) as conn:  # the hooks do not read the agreement
            assert conn is None or core.has_coordinator(conn) is (state == 'no agreement section')
        return
    with sessions._reading(folder) as conn:
        alive = seat.is_running(found, conn, [], lambda pid, start: State.GONE)
        assert seat.project_seat(folder, conn) == found
        name = seat.seat_name(folder, found.seat, conn)
        seen = seat.last_seen(found.seat, conn)
        held = (core.coordinator_data(conn).get('parks'), core.has_coordinator(conn))  # the hooks' own reading
    assert held == (parks, True) and found.record.data['parks'] == parks
    if state in ('codex', 'left', 'revoked', 'member left'):
        assert claude is None and not isinstance(found.record, sessions.Coordinator)
        assert (found.seat.member, found.seat.chat, found.seat.conversation) == (CODEX_SEAT, CODEX_SEAT_CHAT, None)
        assert alive is (None if state == 'codex' else False) and seen is None
        assert name == f'{CODEX_SEAT} (Planner Pad, Codex)'
        assert seat.closed_to_seat(folder, 'day and grant') == seat.CLOSED.format(what='day and grant', name=name)
        (folder / PRIVATE_NAMES).write_text('Planner\n', encoding='utf-8')
        assert seat.seat_name(folder, found.seat) == f'{CODEX_SEAT} (Codex)'
        return
    assert found.record == claude and found.seat.conversation == claude.holder == SID_C and alive is False
    assert found.seat.revision == (1 if state == 'claude' else 0) and seat.closed_to_seat(folder, 'day') is None


def test_every_reader_knows_a_codex_holder(tmp_path, monkeypatch, capsys):
    """Fault: a reader that asks for a Claude holder says nobody coordinates while a Codex chat does, so work, a halt or
    a stamp is refused, or a refusal sends the user after a coordinator that is there."""
    use_home(monkeypatch, tmp_path / 'home')
    world = World(tmp_path / 'store', 'codex', monkeypatch, capsys)
    wrong = []
    for what, do, words in CODEX_READERS:
        said = do(world) if callable(do) else world.argv(*do)
        printed = capsys.readouterr()
        said = '\n'.join([said or '', printed.out, printed.err])
        if words not in said or 'no coordinator' in said or 'not running' in said:
            wrong.append(f'{what}: {said.strip()}')
    assert not wrong, 'reads otherwise than the seat stands:\n' + '\n'.join(wrong)
    what_programs_file(world, monkeypatch)
    a_seat_whose_chat_left(world)


DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': 9}
YESTERDAY, GRANTED = '2026-10-05T09:00:00Z', '2026-10-05T09:30:00Z'  # a grant the day roll carried
GO_NAME = f'{CODEX_SEAT_CHAT} (Planner, Codex)'  # go names the chat, by the id its messages have
PACES = seat.PACES_ONLY.format(name=GO_NAME)
ASK_IT = f'{GO_NAME} coordinates: {seat.ROLE_ADDRESS} --text "<one line>". Never seen. No answer: tell the user'
SPENT = ('Map the keel', 'grant', YESTERDAY)


def test_go_per_seat(tmp_path, monkeypatch, capsys):
    """Faults: every chat is stopped while a Codex chat coordinates, or a park or a pause stops nobody; a stop
    that never says how to reach it; a start missing from the grant or the day; a coordinator that left stops the work."""
    use_home(monkeypatch, tmp_path / 'home')
    world = World(tmp_path / 'store', 'codex', monkeypatch, capsys)
    ag, scout = 'ag-' + AG_CHAT, pi_chat(world)

    def record(**fields):
        with sessions._writing(world.folder) as conn:
            store.write_coordinator(conn, {**(store.read_coordinator(conn) or {}), **fields}, AT)

    def grant(name):
        return {'name': name, 'count': 2, 'tasks': 'two jobs', 'granted': GRANTED, 'pid': None, 'procStart': None}

    def charged(row, **more):
        """The row's own start of the day before, under the grant that still stands."""
        with sessions._writing(world.folder) as conn:
            own = next(each for each in store.read_sessions(conn) if each['sessionId'] == row)
            spent = {'day': YESTERDAY, 'task': SPENT[0], 'at': YESTERDAY, 'by': 'grant', 'grant': GRANTED, **more}
            store.write_session(conn, {**own, 'starts': [spent]}, AT)

    def starts(row):
        return [(start.task, start.by, start.day) for start in load_session_files(world.folder)[row].starts]

    def outside_job(row, name, title):
        with sessions._writing(world.folder) as conn:
            store.queue_work(conn, row, name, None, 'none', 'none', title, '', AT)
            return conn.execute('SELECT id FROM jobs WHERE title = ?', (title,)).fetchone()[0]

    # no day was ever opened
    said = world.argv('guns', 'go', '--entry', 'j1')
    assert said.startswith(f'exit {sessions.STOP}\nNot cleared: no day is open.') and ASK_IT in said and not starts(SID_A)

    # a day, and no grant; then grants made before the seat moved
    record(day=DAY, released={})
    said = world.argv('guns', 'go', '--entry', 'j1')
    assert 'this waits for the coordinator. If it told you' in said and ASK_IT in said and not starts(SID_A)
    record(grants={SID_B: {**grant('ships'), 'tasks': 'j4'}})
    said = world.argv('ships', 'go', '--entry', 'j3')
    assert said.startswith(f'exit {sessions.STOP}\n') and ASK_IT in said and not starts(SID_B)  # cleared for another job
    assert 'Kept j4 (cleared)' in world.argv('ships', 'status', '--next', 'j3')
    record(grants={SID_A: grant('guns'), ag: grant('antigravity:builder'), scout.row_id: grant('pi:scout')})
    charged(SID_A)
    said = world.argv('guns', 'go', '--entry', 'j2')
    assert said.startswith('exit 0\nGo') and PACES in said and starts(SID_A) == [SPENT, ('spread', 'grant', DAY['id'])]
    assert 'Go (already started: spread).' in world.argv('guns', 'go', '--entry', 'j2') and len(starts(SID_A)) == 2
    said = world.argv('guns', 'go', '--entry', 'j1')
    assert said.startswith(f'exit {sessions.STOP}\n') and ASK_IT in said  # used up
    assert 'guns: 0 of 2 left' in world.argv('guns', 'grants')
    world.outside('join', '--role', 'builder')
    number = outside_job(ag, 'antigravity:builder', 'Sew the flag')
    charged(ag)
    assert PACES in world.outside('go', '--entry', f'j{number}')
    assert 'Go (already started: Sew the flag).' in world.outside('go', '--entry', f'j{number}')
    assert starts(ag) == [SPENT, ('Sew the flag', 'grant', DAY['id'])]
    number = outside_job(scout.row_id, 'pi:scout', 'Climb the mast')
    with sessions._writing(world.folder) as conn:
        store.write_session(conn, {**sessions._payload(None, scout.row_id), 'name': 'pi:scout'}, AT)
    charged(scout.row_id, piJob=99)
    pi = dataclasses.replace(sessions_outside.PI, own_tree=False)
    for said in (PACES, 'Go (already started: Climb the mast).'):
        capsys.readouterr()
        assert outside_verbs.run_go(scout, NOW, f'j{number}', pi) == 0 and said in capsys.readouterr().out
    assert starts(scout.row_id) == [SPENT, ('Climb the mast', 'grant', DAY['id'])]
    assert load_session_files(world.folder)[scout.row_id].starts[1].pi_job == number

    # a start an older version kept as nobody's grant
    with sessions._writing(world.folder) as conn:
        own = next(each for each in store.read_sessions(conn) if each['sessionId'] == SID_B)
        store.write_session(conn, {**own, 'starts': [{'day': DAY['id'], 'task': 'mast', 'at': AT, 'by': 'unpaced'}]}, AT)
    assert starts(SID_B) == [('mast', 'unpaced', DAY['id'])]
    with sessions._writing(world.folder) as conn:
        store.write_session(conn, own, AT)

    # a park, one's own and the last coordinator's, and a pause
    refused = f'ask {CODEX_NAME} ({seat.ROLE_ADDRESS}) to park ships.'
    assert refused in world.argv('guns', 'park', 'ships', '--reason', 'no')
    assert 'Parked ships: ' in world.argv('ships', 'park', '--reason', 'waits for wood')
    assert world.argv('ships', 'go', '--entry', 'j3').startswith(f'exit {sessions.STOP}\nNot cleared: parked since')
    assert 'ships: by self since' in world.argv('guns', 'park') and 'parked: ships' in world.argv('guns', 'grants')
    assert refused in world.argv('guns', 'park', 'ships', '--off')
    assert 'Unparked ships.' in world.argv('ships', 'park', '--off')
    with sessions._reading(world.folder) as conn:
        assert not set(roles.MIRROR_KEYS) & store.read_coordinator(conn).keys()
    record(parks={SID_B: {'name': 'ships', 'by': 'coordinator', 'reason': 'wood', 'since': AT}})
    assert f'ask it ({CODEX_NAME} ({seat.ROLE_ADDRESS}))' in world.argv('ships', 'park', '--off')
    record(parks={}, day={**DAY, 'pausedUntil': '2026-10-06T23:30:00Z', 'pauseReason': 'lunch'})
    said = world.argv('ships', 'go', '--entry', 'j3')
    assert said.startswith(f'exit {sessions.STOP}\nPaused until') and starts(SID_B) == []

    # the coordinating chat leaves: nothing stops, nothing is counted
    with sessions._writing(world.folder) as conn:
        msg_store.set_state(conn, CODEX_SEAT_CHAT, 'left', AT, CODEX_SEAT_CHAT)
    said = world.argv('ships', 'go', '--entry', 'j3')
    assert said.startswith(f'exit 0\nGo (the chat that coordinated, {GO_NAME}, is gone: nobody coordinates here).')
    assert f'Tell the user in one line: {seat.WAY_OUT}.' in said and starts(SID_B) == []

    # a Claude chat has the seat again
    record(day=DAY)
    bind_claude(world.folder)
    assert '3 of 9 started' in world.argv('terrain', 'board')
    files = load_session_files(world.folder)
    held = sessions.project_coordinator(world.folder)
    assert held.holder == SID_C
    assert [clearance(given, files[given.session_id].starts) for given in held.grants] == [0, 0, 0]
    assert 'Go (already started: spread).' in world.argv('guns', 'go', '--entry', 'j2')
    assert 'Batch used up' in world.argv('guns', 'go', '--entry', 'j1')
    assert f'exit {sessions.STOP}' in world.argv('ships', 'go', '--entry', 'j4')


def a_seat_whose_chat_left(world):
    """Fault: a coordinator that is gone reads as one that is there, or its reader is not told the way out."""
    left = f'its chat is no longer in the project: {seat.WAY_OUT}'
    wrong = [what for what, do, words in (
        ('board', ('guns', 'board'), f'coordinator {CODEX_NAME}, {left}. '),
        ('board --json', board_json, f'"id": "{CODEX_SEAT}", "running": false, "harness": "codex", "lastSeen": "{AT}"'),
        ('listing', ('guns',), f'The coordinator here is {CODEX_NAME}, and {left}.'),
        ('check', ('guns', 'check'), f'coordinator: {CODEX_NAME}, {left}'),
        ('ready', ('guns', 'ready'), f'FAIL  coordinator: not running, {CODEX_NAME}, its chat is no longer in the project; '
         f'fix: {seat.WAY_OUT}'),
        ('ready --json', ('guns', 'ready', '--json'), '{"coordinator": "not running"'),
        ('Pi send', send_from_pi, 'nothing filed. Tell the user.'),
        ('send --external', send_from_outside, 'nothing filed. Tell the user.'),
    ) if words not in (do(world) if callable(do) else world.argv(*do))]
    assert not wrong, wrong


def what_programs_file(world, monkeypatch):
    """Fault: a line for the coordinator goes to a row made up for its chat, where nobody reads it; one carries a private
    name to another company's tool; a new Pi role comes in while nobody can be told; or the words then say that nobody
    coordinates."""
    folder, scout = world.folder, pi_chat(world)

    def told():
        """What waits for the role, then taken as read."""
        with sessions._writing(folder) as conn:
            waiting = msg_store.uncollected(conn, (), ('coordinator',), 99)
            msg_store.collect(conn, [found.id for found in waiting], AT, CODEX_SEAT_CHAT)
        return [(found.from_member, found.from_harness, found.body) for found in waiting]

    def join_by_offer(name, chat):
        offer = Offer(1, PI_SESSION, name, '', 'the hull', 'due', AT, harness='codex', started_at=AT)
        with sessions._writing(folder) as conn:
            sessions_offer._save(conn, 1, [offer], NOW)
            return msg_members._close_offer(conn, folder, chat, name, NOW)

    def add_pi_role():
        with sessions._writing(folder) as conn:
            coordinator = pi_session._add_external(conn, folder, 'pi:scout', store.externals(conn), AT)
            pi_session._queue_notice(conn, coordinator, [], scout, 'pi:scout', AT)

    assert told() == []
    join_by_offer('Hull', 'codex-11112222')
    ((sender, tool, body),) = told()
    assert f'{CODEX_NAME}, last seen 2026-10-0' in world.argv('guns', 'board')
    assert (sender, tool) == ('codex-11112222', 'codex') and body.startswith('A Codex chat named Hull is in, so o1 is')
    add_pi_role()
    ((sender, tool, body),) = told()
    assert (sender, tool) == (scout.row_id, 'pi') and body.startswith('pi:scout added through /sinter-join')
    with sessions._writing(folder) as conn:
        said = outside_verbs._note_to_seat(conn, scout, seat.outside_seat(folder, conn), 'pi:scout', 7, 'Seen.', NOW,
                                           sessions_outside.PI)
    ((sender, _, body),) = told()
    assert sender == scout.row_id and body == 'j7 is done. Its note:\nSeen.' and said.endswith(f', for {CODEX_NAME}.')
    claimed = world.argv('guns', 'role', 'join', 'rigger', '--new') + world.argv('guns', 'role', 'claim', 'rigger')
    assert role_tasks.TOLD in claimed, claimed
    with sessions._reading(folder) as conn:
        guns = str(store.key_of(conn, SID_A))
    ((sender, tool, body),) = told()
    assert (sender, tool) == (guns, 'claude') and body.startswith(f'{SID_A[:8]} holds rigger now.')
    with sessions._writing(folder) as conn:
        msg_store.insert_pending(conn, msg_store.ChatMember('codex-99990000', 'codex', 'Rope', 'e' * 64, 'pending',
                                                            'f' * 64, AT, AT, None, None, None, None))
        asker = SeatCaller(identity.Caller('codex', 'env', (), True), 'codex-99990001',
                           store.party(conn, 'codex-99990000', 'Rope'), 'walk', None, is_codex=True)

    def claimed_by_codex():
        with sessions._writing(folder) as conn:
            reads = Shown(conn, folder, folder, needs_list=False)
            return role_tasks.tell_of_claim(conn, folder, 'rigger', asker, reads, '2026-10-06T19:00:00+00:00')
    assert claimed_by_codex() == role_tasks.TOLD
    ((sender, tool, body),) = told()
    assert (sender, tool) == ('codex-99990000', 'codex') and body.startswith('Rope claimed rigger by itself.')

    (folder / PRIVATE_NAMES).write_text('Mizzen\n', encoding='utf-8')
    join_by_offer('Mizzen', 'codex-33334444')
    ((_, _, body),) = told()
    assert 'mizzen' not in body.casefold() and body.startswith('A Codex chat named codex-33334444 is in')
    (folder / PRIVATE_NAMES).write_bytes(b'\xff\xfe\xff')  # unreadable: the act goes on, no name goes out
    join_by_offer('Keel', 'codex-55556666')
    ((_, _, body),) = told()
    assert 'Keel' not in body
    (folder / PRIVATE_NAMES).unlink()

    with sessions._writing(folder) as conn:
        conn.execute("DELETE FROM externals WHERE name = 'pi:scout'")

    def nobody_told(reason):
        words = f'{CODEX_NAME} coordinates here and could not be told: {reason}.'
        with pytest.raises(sessions.Refusal) as refused:
            add_pi_role()
        assert (str(refused.value), claimed_by_codex()) == (f'Nothing was added: {words}', words)
        assert join_by_offer('Jib', 'codex-66667777') == words
    assert join_by_offer('Boom', 'codex-77778888') is None
    join_by_offer('Gaff', 'codex-77779999')
    with monkeypatch.context() as full:
        full.setattr(msg_store, 'UNCOLLECTED_PER_RECIPIENT', 2)
        nobody_told('it holds 2 messages it has not read')
    assert len(told()) == 2
    with sessions._writing(folder) as conn:
        msg_store.set_state(conn, CODEX_SEAT_CHAT, 'left', AT, CODEX_SEAT_CHAT)
    nobody_told(f'its chat is no longer in the project: {seat.WAY_OUT}')
    join_by_offer('Boom', 'codex-77778888')
    with sessions._reading(folder) as conn:
        rows = conn.execute('SELECT id FROM sessions WHERE conversation_id IN (?, ?)', (CODEX_SEAT, CODEX_SEAT_CHAT))
        assert rows.fetchall() == [] and 'pi:scout' not in store.externals(conn)
    assert told() == []


@pytest.mark.parametrize('before', ['bound running', 'unbound running'])
def test_no_way_into_codex_or_an_empty_seat(tmp_path, monkeypatch, capsys, before):
    """Fault: the seat goes to a chat that cannot do its work, or its chat walks away from it, and the project is left
    with a coordinator nobody can use, or the user cannot bring it back to a Claude chat."""
    use_home(monkeypatch, tmp_path / 'home')
    world = World(tmp_path / 'store', before, monkeypatch, capsys)
    folder, thread = world.folder, 'thread-1'
    park = {SID_B: {'name': 'ships', 'by': 'self', 'reason': 'wood', 'since': AT}}
    with sessions._writing(folder) as conn:
        store.write_coordinator(conn, {**store.read_coordinator(conn), 'parks': park}, AT)
    seat_codex(folder, thread_hash=msg_members._sha(thread), seated=False)
    monkeypatch.setattr(role_facts, 'collect_facts', lambda *_, **__: {})  # no git, no test runner
    into_codex = ('role', 'claim', 'coordinator', '--takeover', '--to', CODEX_SEAT)

    def stands():
        with sessions._reading(folder) as conn:
            logged = conn.execute("SELECT COUNT(*) FROM role_log WHERE action LIKE '% refused'").fetchone()[0]
            return (roles.binding(conn, 'coordinator'), store.read_coordinator(conn),
                    (msg_store.chat_member(conn, CODEX_SEAT_CHAT).state, moves.newest(conn))), logged

    def by(who, *argv, console=never_opened, past_the_gate=False):
        """`argv` typed by the user in their own terminal, or by the Codex chat; `past_the_gate`: the verb itself, not
        first what the script lets a Codex chat run at all."""
        chat = {msg_members.CODEX_THREAD_ENV: thread} if who == 'codex' else {}
        env = {'CLAUDE_CONFIG_DIR': str(world.root), **chat}
        with monkeypatch.context() as there:
            name = 'codex.exe' if who == 'codex' else 'pwsh.exe'
            there.setattr(identity, 'read_walk', lambda pid=None: [identity.Proc(10, 1, name, 5, '')])
            there.setattr(identity, 'open_console', console)
            if past_the_gate:
                code = run_role(world.root, *argv[1:], sid=None, extra=env)
                return f'exit {code}\n{capsys.readouterr().out}'
            return world.run(env, *argv)

    def refused(words, do, rows=0):
        held, logged = stands()
        said = do()
        assert words in said and 'exit 0' not in said, said
        assert stands() == (held, logged + rows), said

    def asked_in_the_write_alone(do):
        """The answer before the write a yes, as when the member changed in between."""
        asked, real = [], role_seat.cannot_coordinate

        def second_time(*given):
            asked.append(given)
            return real(*given) if len(asked) > 1 else None
        with monkeypatch.context() as between:
            between.setattr(role_seat, 'cannot_coordinate', second_time)
            said = do()
        assert len(asked) == 2
        return said

    def back_to_guns():
        world.argv('guns', 'role', 'join', 'coordinator')
        with sessions._reading(folder) as conn:
            guns = str(store.key_of(conn, SID_A))
        held = stands()[0][0]
        said = by('user', *into_codex[:-1], guns, console=Console)
        assert f'coordinator moved to {guns} (claude)' in said, said
        (now, record, _), _ = stands()
        assert (now.holder, now.reserved_for, now.fence_hash, now.revision) == (guns, None, None, held.revision + 1)
        assert (record['holder'], record['parks']) == (SID_A, park)
        assert sessions.project_coordinator(folder).holder == SID_A

    alone, no_chat = "coordinator's seat moves alone: --dry-run", (*into_codex[:-1], 'codex-0000cccc')
    with sessions._writing(folder) as conn:
        roles.add_member(conn, roles.Member('coordinator', no_chat[-1], None, 'codex', None, None, 'x', AT, 'owner', None))
    refused(LIST_MISSING, lambda: by('user', *into_codex), rows=1)  # it may get the seat without having held it, but not here
    refused(role_seat.CODEX_NO_CHAT, lambda: by('user', *no_chat), rows=1)
    refused(alone, lambda: by('user', *into_codex, '--dry-run'))
    refused(role_seat.CODEX_NO_CHAT, lambda: asked_in_the_write_alone(lambda: by('user', *no_chat, console=Console)), rows=1)

    with sessions._writing(folder) as conn:
        move_seat(conn, CODEX_SEAT, token='fence')  # by a takeover from before this was closed
        conn.execute("INSERT INTO sessions (conversation_id, has_file, name, note) VALUES (?, 1, 'Planner', 'Plans.')",
                     (CODEX_SEAT_CHAT,))  # a building role gave the chat a row
    refused(msg_members.HOLDS_SEAT, lambda: by('codex', 'msg', 'leave'))
    refused('use role claim coordinator', lambda: world.argv('guns', 'register', '--note', 'Leads.', '--coordinator'))
    refused("Planner holds this project's coordinator role", lambda: world.argv('guns', 'forget', CODEX_SEAT_CHAT))
    back_to_guns()

    with sessions._writing(folder) as conn:
        move_seat(conn, None, reserved_for=CODEX_SEAT)  # by a release from before
    claims = ('codex', 'role', 'claim', 'coordinator')
    refused('for any role but coordinator', lambda: by(*claims))
    refused('only a Claude member of coordinator claims it', lambda: by(*claims, past_the_gate=True), rows=1)
    back_to_guns()
    assert 'exit 0' in by('codex', 'msg', 'leave')
