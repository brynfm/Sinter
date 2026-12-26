"""beat: while a chat outside Claude coordinates, an open Claude chat's tick keeps day, page and notices up. A fault leaves the
day shut and the page old, or acts for a seat, a day or a place that is not its own."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import role_facts
import role_identity as identity
import sessions
import sessions_beat as beat
import sessions_beat_notices as told
import sessions_beat_page as beat_page
import sessions_beat_ring as beat_ring
import sessions_codex_gate as codex_gate
import sessions_coordinator_store as marks
import sessions_day
import sessions_files
import sessions_halt
import sessions_msg_ring as msg_ring
import sessions_msg_ring_due as ring_due
import sessions_pi_caller as pi_caller
import sessions_publish
import sessions_seat_move as moves
import sessions_store as store
import sessions_toast
import sessions_usage
from helpers import CODEX_SEAT_CHAT, NOW
from sessions_base import _stamp, DATABASE
from test_claude_wake import write
from test_coordinator_gate import claude_holds, fleet, left_the_role  # noqa: F401 -- the fixture
from test_plan_run import change, planned, record, resumed_at_the_terminal, states

HOOKS = Path(__file__).parents[3] / 'mods' / 'coordinator' / 'hooks'
MIN = timedelta(minutes=1)


@pytest.fixture
def quiet(fleet, monkeypatch):  # noqa: F811
    """No notice comes up, no Codex starts, no process list is read: what would have been, kept."""
    fleet.shown, fleet.rung, fleet.why, fleet.looks = [], [], None, []
    monkeypatch.setattr(sessions_toast, 'show', lambda title, text, env: fleet.shown.append((title, text)) or True)
    monkeypatch.setattr(msg_ring, '_ring', lambda env, chat, notice: fleet.rung.append(notice) or fleet.why)
    monkeypatch.setattr(told, 'is_held', lambda beat: fleet.looks.append(beat.now) or fleet.held)
    fleet.held = False
    return fleet


def run(fleet, now=NOW):  # noqa: F811
    """One beat, nobody above it: what it did."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert sessions.main(['beat', '--json'], {'CLAUDE_CONFIG_DIR': str(fleet.root)}, now) == 0
    return json.loads(out.getvalue())


def at_once(fleet, module, now, write_of_it=1):  # noqa: F811
    """Two beats, each past its first look: the second whole, over connections of its own, before the first makes that write
    of `module`. What they did."""
    did, writes = [], []

    def claimed(project, real=module._claim):
        writes.append(project)
        if len(writes) == write_of_it:
            scope = sessions_files._WRITES  # another process has its own
            write(fleet, lambda conn: store.set_setting(conn, beat.MARK, None))
            did.extend(run(fleet, now)['ran'])
            sessions_files._WRITES = scope
        real(project)
    with fleet.patch.context() as patched:
        patched.setattr(module, '_claim', claimed)
        ran = run(fleet, now).get('ran', [])
    assert did and len(writes) >= write_of_it
    return [*ran, *did]


def read(fleet, query, *given):  # noqa: F811
    with sessions._reading(fleet.folder) as conn:
        return [tuple(row) for row in conn.execute(query, given)]


def folder(fleet):  # noqa: F811
    return fleet.folder / '.claude' / 'session-roles'


def page(fleet):  # noqa: F811
    return beat_page._parse_board_data((folder(fleet) / 'dashboard' / 'board-data.js').read_text(encoding='utf-8'))


def offered_and_taken(fleet):  # noqa: F811
    """A Claude chat had the seat and gives it to that Codex chat, which takes it and runs no command."""
    claude_holds(fleet)
    fleet.patch.setattr(role_facts, 'collect_facts', lambda *_, **__: {'dirty': 0})  # no git, no test runner
    fleet.patch.setattr(moves, 'tell_target', lambda *given: True)
    said = fleet.argv('terrain', 'role', 'release', 'coordinator', '--to', CODEX_SEAT_CHAT)
    assert said.startswith('exit 0'), said
    before = record(fleet)
    taken = write(fleet, lambda conn: moves.take(conn, CODEX_SEAT_CHAT, moves.TOOL, NOW, root=fleet.root))
    assert isinstance(taken, moves.Taken) and marks.SEAT_FROM not in before and record(fleet)[marks.SEAT_FROM]['revision'] == taken.revision, taken


def chat_is(state):
    return lambda fleet: write(fleet, lambda conn: conn.execute('UPDATE chat_members SET state = ?', (state,)))


CASES = {'Claude holds': claude_holds, 'it was offered the seat and took it': offered_and_taken, 'it was thrown out': chat_is('revoked'),
         'it left the messages': chat_is('left'), 'it left the role': left_the_role}


@pytest.mark.parametrize('case, does', [
    ('its commands ran here', 'all'), ('it took the seat here', 'no plan'), ('its commands ran elsewhere', ''),
    ('neither', ''), ('Claude holds', ''), ('it was offered the seat and took it', 'no plan'), ('it was thrown out', ''),
    ('it left the messages', ''), ('it left the role', '')])
def test_a_beat_works_at_the_holders_own_place_alone(quiet, case, does):
    """Fault: two places keep one seat's page and day, or none does before the holder's first command."""
    planned(quiet)
    change(quiet, day={**record(quiet)['day'], 'atOnce': 3})
    here = record(quiet)[marks.RUNS_FROM]
    fields = {'its commands ran here': {}, 'it took the seat here': {marks.RUNS_FROM: None, marks.SEAT_FROM: here},
              'its commands ran elsewhere': {marks.RUNS_FROM: {**here, 'folder': 'x'}, marks.SEAT_FROM: here},
              'neither': {marks.RUNS_FROM: None}}.get(case, {})
    change(quiet, **fields)
    CASES.get(case, lambda fleet: None)(quiet)
    before = read(quiet, 'SELECT count(*) FROM role_log')
    ran = run(quiet).get('ran', [])
    assert ('page' in ran, 'plan' in ran) == (bool(does), does == 'all')
    if not does:
        assert read(quiet, 'SELECT count(*) FROM role_log') == before and not (folder(quiet) / 'live.json').exists()


def test_a_ticks_beat_is_its_own_process_and_names_the_tick(quiet, monkeypatch):
    """Fault: a mark of the shell above the tick refuses the beat for ever, or the log says the user did what a chat caused."""
    planned(quiet)
    write(quiet, lambda conn: (store.set_setting(conn, 'mode', 'autonomous'), store.set_setting(conn, 'dayStart', '00:00')))
    asked = {identity.SESSION_ENV, *identity.PI_ENV_KEYS, *pi_caller.PI_ENV_MARKERS, pi_caller.PI_MARK_ENV, pi_caller.AI_AGENT_ENV,
             *pi_caller.CLAUDE_ENV_MARKERS, *codex_gate.CODEX_ENV, 'ANTIGRAVITY_X', 'CODEX_SANDBOX_NETWORK_DISABLED'}
    assert beat.without_marks({**dict.fromkeys(asked, 'x'), 'CODEX_HOME': 'h', 'CLAUDE_CONFIG_DIR': 'c'}) == {
        'CODEX_HOME': 'h', 'CLAUDE_CONFIG_DIR': 'c'}
    assert [beat._is_due({'at': _stamp(NOW)}, NOW - gap) for gap in (timedelta(seconds=1), 2 * MIN)] == [False, True], 'a clock set back'
    journal, ended = Path(f'{quiet.folder / DATABASE}-journal'), []
    with monkeypatch.context() as patched:  # its minute is over while a write is open: the write ends first
        patched.setattr(beat.os, '_exit', lambda code: ended.append((code, journal.exists())))
        patched.setattr(beat.time, 'sleep', lambda seconds: journal.unlink())
        journal.write_bytes(b'')
        beat._end([quiet.folder])
    assert ended == [(1, False)]
    started = []
    monkeypatch.setattr(ring_due, 'spawn', lambda *given: started.append(given) or True)
    monkeypatch.setenv('ANTIGRAVITY_X', '1')
    now = datetime.now(timezone.utc)
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(quiet.root), 'CODEX_THREAD_ID': 'x', 'ANTIGRAVITY_X': '1',
           'CODEX_HOME': str(quiet.root.parent / 'codex')}
    monkeypatch.setattr(beat.plan_run, '_may_cause', lambda *given: True)
    monkeypatch.setattr(beat.plan_run, '_member', lambda *given: '2')
    beat.from_tick(quiet.root, env, now)
    beat.from_tick(quiet.root, env, now)
    assert len(started) == 1, 'claimed once'
    where, given, words = started[0]
    ran = subprocess.run([sys.executable, str(Path(beat.__file__).with_name('sessions.py')), *words, '--json'], cwd=where, env=given,
                         capture_output=True, text=True, timeout=60)
    assert 'page' in json.loads(ran.stdout)['ran'], ran.stdout + ran.stderr
    assert {member for member, in read(quiet, "SELECT member_id FROM role_log WHERE detail LIKE '%\"beat\"%'")} == {'2'}


def test_a_newer_page_and_a_restart_keep_what_stands(quiet, monkeypatch):
    """Fault: a beat's older page lies over a newer one, or a restart empties the list `restore` opens again."""
    planned(quiet)
    run(quiet)
    live = folder(quiet) / 'live.json'
    everyone = {row['name'] for row in json.loads(live.read_text())}
    assert {'guns', 'ships'} <= everyone and page(quiet)['mod']['nextTickAt'] == _stamp(NOW + 10 * MIN)
    live.write_text(live.read_text().replace('00Z', '00.000Z'))  # as the mod writes its stamps
    real = beat_page.read_board

    def without(*names):
        def board(*given):
            found = real(*given)
            return {**found, 'sessions': [row for row in found['sessions'] if row['name'] not in names]}
        monkeypatch.setattr(beat_page, 'read_board', board)
        return lambda at: run(quiet, NOW + at * MIN) and {row['name'] for row in json.loads(live.read_text())}
    assert without(*everyone)(5) == without(*everyone)(60) == everyone, 'nobody runs: nobody leaves'
    names = without('ships')
    assert names(62) == names(72) == everyone and 'ships' not in names(80)
    assert 'ships' in without()(82) and 'ships' in without('ships')(120), 'a pause between beats begins the count anew'

    def claimed(*given):
        found = real(*given)
        with contextlib.redirect_stdout(said):  # not in the beat's own answer
            for words in (('join', 'rigging', '--new'), ('claim', 'rigging')):
                quiet.argv('ships', 'role', *words)
        return found
    said = io.StringIO()
    monkeypatch.setattr(beat_page, 'read_board', claimed)
    assert 'page' in run(quiet, NOW + 125 * MIN)['ran'], said.getvalue()
    assert 'rigging' in {line['role'] for line in page(quiet)['board']['roles']}, said.getvalue()

    newer = _stamp(NOW + 128 * MIN + timedelta(seconds=2))

    def published(*given, lines=beat_page.role_lines.board_roles, **more):  # another writes while the roles are read
        file = folder(quiet) / 'dashboard' / 'board-data.js'
        file.write_text(file.read_text(encoding='utf-8').replace(page(quiet)['mod']['writtenAt'], newer), encoding='utf-8')
        return lines(*given, **more)

    def then_published(*given):
        found = real(*given)
        patched.setattr(beat_page.role_lines, 'board_roles', published)
        return found
    with monkeypatch.context() as patched:
        patched.setattr(beat_page, 'read_board', then_published)
        assert 'page' not in run(quiet, NOW + 128 * MIN)['ran'] and page(quiet)['mod']['writtenAt'] == newer
    (folder(quiet) / 'dashboard' / 'style.css').write_bytes(b'\xff')  # laid there by a chat
    copied = [sessions_publish.copy_page(HOOKS.parent / 'dashboard', folder(quiet) / 'dashboard') for _ in range(2)]
    assert copied == [list(sessions_publish.PAGE_FILES), []]

    def moved(*given):
        claude_holds(quiet)
        return real(*given)
    monkeypatch.setattr(beat_page, 'read_board', moved)
    before = page(quiet)
    assert 'page' not in run(quiet, NOW + 130 * MIN)['ran'] and page(quiet) == before


@pytest.mark.parametrize('at, day, rolls', [
    ('08:30', {}, True), ('07:30', {}, False), ('09:10', {'closed': '09:05'}, False), ('09:10', {'closed': '00:30'}, True),
    ('09:10', {'closed': '23:00'}, False), ('09:10', {'closed': 'x'}, True), ('09:10', {'id': '07:00', 'closed': '07:30'}, False),
    ('attended', {}, False), ('two at once', {}, True), ('two at the mark', {}, True), ('stopped', {}, True)])
def test_the_day_opens_once_and_a_day_the_user_closed_stays_closed(quiet, monkeypatch, at, day, rolls):
    """Fault: a day opens after the user closed it today, twice, or without the switch that lets it."""
    monkeypatch.setattr(sessions_day, 'LOCAL_ZONE', timezone.utc)
    planned(quiet)
    today = NOW + timedelta(days=1)

    def moment(clock):
        return today.replace(hour=int(clock[:2]), minute=int(clock[3:]), second=0) if ':' in clock else None
    given = {name: _stamp(moment(value)) if moment(value) else value for name, value in day.items()}
    change(quiet, day={**record(quiet)['day'], 'pausedUntil': _stamp(today + timedelta(days=2)), **given})
    if at != 'attended':
        write(quiet, lambda conn: store.set_setting(conn, 'mode', 'autonomous'))
    now, before = moment(at) or moment('09:00'), record(quiet)
    if at == 'stopped':  # a place is free and no pause runs: the stop alone holds the plan
        assert quiet.argv('guns', 'halt', 'stop', '--words', 'Stop.').startswith('exit 0')
        change(quiet, day={**before['day'], 'pausedUntil': None, 'atOnce': 3})
        assert set(run(quiet, now)['ran']) >= {'roll', 'page'} and states(quiet) == [item['state'] for item in before['plan']]
        return
    ran = at_once(quiet, beat, now, 2 if at == 'two at once' else 1) if at.startswith('two') else run(quiet, now)['ran']
    assert ran.count('roll') == len(read(quiet, 'SELECT 1 FROM role_log WHERE action = ?', beat.ROLLED)) == rolls
    assert ('roll' in ran, record(quiet)['day']['id'] == _stamp(now)) == (rolls, rolls)
    assert at != 'two at the mark' or ran.count('page') == 1
    if rolls:
        after = record(quiet)
        assert [item['id'] for item in after['plan']] == [item['id'] for item in before['plan'] if item['state'] != 'done']
        assert after['day']['atOnce'] == before['day']['atOnce'] and after['day']['pausedUntil'] == _stamp(today + timedelta(days=2))
        assert 'roll' not in run(quiet, now + 5 * MIN)['ran']


def test_the_ledger_follows_the_newest_reading(quiet):
    """Fault: the week's share stands still, so work goes past it or stops on old numbers."""
    planned(quiet)
    seven = {'percentUsed': 20.0, 'resetsAt': _stamp(NOW + timedelta(days=3))}
    quiet.patch.setattr(beat, 'project_usage', lambda project: {'at': quiet.at, 'sevenDay': seven})
    for step, percent in enumerate((20.0, 26.0)):
        quiet.at, seven['percentUsed'] = _stamp(NOW + step * MIN), percent
        assert 'budget' in run(quiet, NOW + 3 * step * MIN)['ran']
    assert record(quiet)['budget']['used'] == 6.0 and 'budget' not in run(quiet, NOW + 9 * MIN)['ran']


SEQUENCE = """
const { decide, freshMemory } = await import(process.argv[1])
const fs = await import('node:fs')
const { boards } = JSON.parse(fs.readFileSync(0, 'utf8'))
let memory = freshMemory()
const out = []
for (const [board, now] of boards) {
  const said = decide({ board, memory, now, quiet: false, usage: null, usageSuspect: false, nudge: false, nudgeRefused: [],
    coordinator: { busy: false, lastActiveMs: null } })
  memory = said.memory
  out.push({ toasts: said.toasts, told: memory.toasted })
}
console.log(JSON.stringify(out))
"""


def row(name, **more):
    return {'id': f'{name}-0000', 'shortId': name, 'name': name, 'state': 'idle', 'isBusy': False, 'idleMinutes': 6, 'cleared': None,
            'waitsOn': None, 'asks': [], 'open': [], 'space': None, 'park': None, 'status': None, 'waitingFor': None, **more}


def test_what_the_user_is_told_and_how(quiet, monkeypatch, tmp_path):
    """Fault: a notice comes at each beat, never again, all at once, over a shared screen, or starts a program laid in the project."""
    ask = {'id': 4, 'why': 'May I?', 'at': 'a', 'run': None}
    stuck = row('ships', status={'stuck': 'Which\nmast?', 'stuckKind': 'user', 'next': []}, space='Deck')
    base = {'day': None, 'budget': None, 'accounts': [], 'otherTools': [], 'sessions': []}
    boards = [[stuck], [], [stuck], [], [], [stuck], [row('ships', state='waiting', waitingFor='permission')], [row('ships', asks=[ask])],
              [row('ships', asks=[{**ask, 'at': 'b', 'run': 'ls'}])], [row('ships')], [row('ships', asks=[ask])]]
    seven = {'percentUsed': 100, 'resetsAt': _stamp(NOW + timedelta(days=2))}
    base['accounts'] = [{'key': 'k1', 'name': 'Home', 'inUse': True, 'state': 'tracked', 'sevenDay': seven, 'fiveHour': None, 'fable': None, 'anchor': 0, 'advice': None}]
    base['otherTools'] = [{'tool': 'codex', 'key': 'c1', 'name': '', 'near': True, 'windows': [{**seven, 'label': 'weekly', 'percentUsed': 91}]}]
    kept, mine = {}, []
    for step, sessions_now in enumerate(boards):
        fresh, kept = told.notices({**base, 'sessions': sessions_now}, kept, NOW + step * MIN)
        mine.append([notice[:4] for notice in fresh])
    assert [len(each) for each in mine] == [3, 0, 0, 0, 0, 1, 1, 1, 1, 0, 1]
    node = shutil.which('node')
    if node is not None:  # the mod's own rules on the same boards: the same words at the same moments, the same signatures kept
        whole = {**base, 'coordinator': None, 'needs': None, 'jobs': [], 'notRunning': [], 'closedBars': [], 'caller': {'id': 'x', 'isCoordinator': True}}
        given = {'boards': [[{**whole, 'sessions': each}, int((NOW + step * MIN).timestamp() * 1000)] for step, each in enumerate(boards)]}
        ran = subprocess.run([node, '--input-type=module', '-e', SEQUENCE, (HOOKS / 'decide.ts').as_uri()], input=json.dumps(given),
                             capture_output=True, encoding='utf-8', timeout=60)
        theirs = json.loads(ran.stdout or '[]')
        assert [sorted((each['title'], each['text']) for each in step['toasts']) for step in theirs] == [
            sorted((notice[2], notice[3]) for notice in step) for step in mine], ran.stderr[-600:]
        assert theirs[-1]['told'] == kept['told']
    assert mine[0][-1:] == [('needs:ships-0000', 'Which\nmast?', 'ships (Deck) needs you', 'Which\nmast?')]
    crowd = [told.Notice(str(number), '', f't{number}', 'x', f'w{number}') for number in range(5)]
    assert told.shown(crowd, False)[2] == ('3 more need you', 'w2, w3, w4') and len(told.shown(crowd, True)) == 1
    day = {'open': True, 'started': 2, 'since': 's', 'total': 2}
    for more, ends in (({}, True), ({'codexPlaces': [{'chat': 'c'}]}, False), ({'piSessions': [{'busy': True}]}, False)):
        _, kept = told.notices({**base, 'day': day, **more}, {}, NOW)
        assert ([each.key for each in told.notices({**base, 'day': day, **more}, kept, NOW + 15 * MIN)[0]] == ['dayend']) is ends
    planned(quiet)
    quiet.argv('guns', 'ask', '--why', 'May the mast be shorter?')
    quiet.held = True
    run(quiet)
    assert not quiet.shown
    quiet.held = False
    run(quiet, NOW + 5 * MIN), run(quiet, NOW + 9 * MIN)
    assert quiet.looks == [NOW, NOW + 5 * MIN], 'the process list is read only with something to tell'
    assert quiet.shown == [('guns asks you', 'May the mast be shorter?')] and page(quiet)['mod']['notices'][-1]['title'] == 'guns asks you'
    quiet.argv('ships', 'ask', '--why', 'May the sail be red?')
    assert at_once(quiet, told, NOW + 13 * MIN).count('shown') == 1
    assert quiet.shown[1:] == [('ships asks you', 'May the sail be red?')], 'two beats at once'
    now, real, rows = [NOW + 13 * MIN], beat_page.read_board, []
    monkeypatch.setattr(beat_page, 'read_board', lambda *given: {
        **(board := real(*given)), 'sessions': list(rows), 'codexPlaces': [], 'day': {**board['day'], 'started': 2}})

    def titles(*sessions_now, gap=20, held=False):
        """What one more beat shows, those chats on the board."""
        rows[:], quiet.held, before = sessions_now, held, len(quiet.shown)
        now[0] += gap * MIN
        run(quiet, now[0])
        return [title for title, _ in quiet.shown[before:]]
    waits, asks = row('ships', state='waiting', waitingFor='permission'), row('guns', asks=[ask])
    begun, busy = record(quiet), row('busy', isBusy=True)
    assert titles(waits, busy) == ['ships needs you'] and titles(row('ships'), asks, busy, held=True) == []
    assert titles(waits, asks, busy, held=True) == [] and titles(waits, asks, busy) == ['ships needs you', 'guns asks you'], 'back while held'
    change(quiet, **{marks.RUNS_FROM: None, marks.SEAT_FROM: begun[marks.RUNS_FROM]})
    assert titles() == titles() == [], 'the plan waits for the first command'
    change(quiet, **{**begun, 'plan': [{**item, 'state': 'done'} for item in begun['plan']]})
    assert quiet.argv('guns', 'halt', 'stop', '--words', 'Stop.').startswith('exit 0') and titles() == titles() == [], "the user's stop"
    resumed_at_the_terminal(quiet)
    assert titles() == [] and titles() == ['Day done']
    change(quiet, plan=[{**item, 'state': 'pending'} for item in begun['plan'][:2]])
    past = beat.plan_run.Ran(None, (), dict.fromkeys(('p1', 'p2'), told.PAST_TOTAL), (), None, False)
    with monkeypatch.context() as patched:
        patched.setattr(beat.plan_run, 'run_plan_on', lambda *given, **more: ran[0])
        ran = [past]
        assert titles(busy) == ["The day's total is reached"]
        assert quiet.shown[-1][1] == '2 planned jobs wait: raise it in the side bar, tell the coordinator a new total, or leave them for tomorrow.'
        ran = [None]
        assert titles(busy) == []
        ran = [past]
        assert titles(busy) == [], 'a step that failed once'
    monkeypatch.setattr(sessions_toast, 'SCRIPT', HOOKS.parent / 'scripts' / 'toast.ps1')
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'powershell.exe').write_text('')
    found = sessions_toast.command('$(calc)', '`calc`', {'DISPLAY': ':0', **os.environ})
    if found is not None:
        assert os.path.isabs(found[0][0]) and Path(found[0][0]).parent != tmp_path
        assert sys.platform != 'win32' or 'calc' not in ' '.join(found[0])
    if sys.platform == 'win32':
        monkeypatch.setenv('SystemRoot', r'D:\Win')
        assert sessions_toast.command('t', 'x', beat.without_marks(os.environ))[0][0].startswith('D:\\Win\\System32\\')


def test_the_coordinator_is_rung_once_for_each_state(quiet, monkeypatch):
    """Fault: Codex' allowance goes on rings that say nothing new, that nobody can answer, or that keep failing."""
    from codex_server_table import TABLE
    assert all(verb in {entry.verb for entry in TABLE}
               for notice in (msg_ring.NOTICE, msg_ring.SEAT_NOTICE, msg_ring.WAKE_NOTICE)
               for verb in re.findall(r'with the verb ([a-z_ ]+?)\.', notice)) and 'verb' not in msg_ring.PLAN_NOTICE
    planned(quiet)
    begun, at = record(quiet), [0]
    plan = [{**item, 'state': 'done'} for item in begun['plan']]

    def beats(items, count=2, minutes=40):
        change(quiet, plan=items)
        before = len(quiet.rung)
        for _ in range(count):
            at[0] += minutes
            run(quiet, NOW + at[0] * MIN)
        return len(quiet.rung) - before
    monkeypatch.setattr(sessions_day, 'LOCAL_ZONE', timezone.utc)
    monkeypatch.setattr(beat_ring, '_may_ring', lambda *given, real=beat_ring._may_ring: not quiet.at_limit and real(*given))
    quiet.at_limit = False
    first, second = plan, plan[:2]
    assert (beats(first, 1, 3), beats(first, 1, 3)) == (0, 1), 'seen by two beats'
    assert (beats(second, 2, 3), beats(first, 2, 3), beats(second, 2, 3)) == (1, 0, 0), 'A, B, A, B'
    quiet.why = 'codex did not start'
    assert beats(plan[:1], 5, 3) == 0, 'two an hour'
    write(quiet, lambda conn: conn.execute('DELETE FROM msg_log'))
    assert beats(plan[:1], 5, 3) == 2, 'a ring that never went out is tried again, in the caps'
    write(quiet, lambda conn: conn.execute('DELETE FROM msg_log'))
    quiet.why = 'codex did not answer in 20 s'
    assert beats(plan[:1], 5, 3) == 1, 'a time-out may have begun a turn'
    evening = at[0]
    assert beats(plan[:1], 1, 60) == 0, 'the holder used a command since: it was reached'
    write(quiet, lambda conn: conn.execute('UPDATE role_log SET at = ? WHERE action = ?', (NOW.strftime(beat_ring.ROLE_STAMP), beat_ring.USED)))
    assert (beats(plan[:1], 1, 60), beats(plan[:1], 1, 60), beats(plan[:1], 2, 60)) == (1, 1, 0), 'again after an hour, three in all'
    at[0] = evening  # what follows is one day's
    write(quiet, lambda conn: conn.execute('DELETE FROM msg_log'))
    quiet.codex('advance')
    assert beats(plan[:1], 3, 3) == 0, 'it has read it itself'
    thrown = [{**begun['plan'][1], 'state': 'pending', 'by': 'gone'}]
    for command, before, rung in (('plan', 1, 1), ('advance', 0, 0)):  # only `advance` says why an item waits, a beat before it or not
        write(quiet, lambda conn: (conn.execute('DELETE FROM msg_log'), store.set_setting(conn, beat_ring.MARK, None)))
        assert beats(thrown, before, 3) == 0
        change(quiet, plan=thrown)
        assert 'p2' in quiet.codex(command) and beats(thrown, 3, 3) == rung, command
    write(quiet, lambda conn: conn.execute('DELETE FROM msg_log'))
    with sessions._reading(quiet.folder) as conn:
        seated = beat.standing(conn, quiet.root, quiet.folder)
        full = {'otherTools': [{'tool': 'codex', 'windows': [{'percentUsed': 100, 'resetsAt': _stamp(NOW + timedelta(days=1))}]}]}
        later = NOW + timedelta(days=9)
        assert beat_ring._may_ring(conn, seated, {}, [], later) and beat_ring._may_ring(conn, seated, full, [], later)
        used = datetime.strptime(conn.execute('SELECT at FROM role_log WHERE action = ? ORDER BY rowid DESC', (beat_ring.USED,)).fetchone()[0],
                                 beat_ring.ROLE_STAMP)
        assert not beat_ring._may_ring(conn, seated, {}, [], used + 5 * MIN), 'within 10 min of its command'
        assert not beat_ring._may_ring(conn, seated, {}, [later - 2 * MIN * number * 60 for number in range(1, 9)], later), '8 a day'
        assert not beat_ring._may_ring(conn, seated, full, [], NOW)
        for reset in (None, ''):
            full['otherTools'][0]['windows'][0]['resetsAt'] = reset
            assert not beat_ring._may_ring(conn, seated, full, [], later), 'at its limit, the reset not known'
    with sessions._reading(quiet.folder) as conn:  # guns began j1 of the plan and stands idle
        rows = {name: row('guns', id=name) for name in [grant.session_id for grant in seated.record.grants]}
        assert not beat_ring._idle_states(conn, quiet.folder, seated, rows, NOW), 'six minutes'
        for name in rows:
            rows[name]['idleMinutes'] = 25
        assert any('guns has been idle for 25 min with j' in line for line in beat_ring._idle_states(conn, quiet.folder, seated, rows, NOW).values())
        named = {name: {**each, 'name': 'Ships crew;\ncalc', 'background': [{'state': 'ended'}]} for name, each in rows.items()}
        [line] = beat_ring._idle_states(conn, quiet.folder, seated, named, NOW).values()
        assert re.fullmatch(r'Ships crew; calc has been idle for 25 min with j\d+ open: ask it with '
                            r'`sessions\.py msg send --to \d+ --text "<the question>"`\.', line), line
        for why in ({'waitsOn': {}}, {'agents': 1}, {'backgroundRunning': 1}, {'state': 'waiting'}, {'limitedUntil': _stamp(NOW + MIN)}, {'asks': [{'id': 1}]}, {'park': {}}):
            assert not beat_ring._idle_states(conn, quiet.folder, seated, {name: {**each, **why} for name, each in rows.items()}, NOW), why
    write(quiet, lambda conn: conn.execute('DELETE FROM msg_log'))
    assert quiet.argv('guns', 'halt', 'stop', '--words', 'Stop.').startswith('exit 0') and beats(plan[1:2], 3, 3) == 0, "the user's stop"
    resumed_at_the_terminal(quiet)
    assert beats(plan[1:2], 3, 3) == 1
    write(quiet, lambda conn: conn.execute('DELETE FROM msg_log'))
    with monkeypatch.context() as patched:
        def stopped(project, real=beat_ring._claim):
            write(quiet, lambda conn: store.set_setting(conn, sessions_halt.SETTING, 'a stop saved while the ring waits for the store'))
            real(project)
        patched.setattr(beat_ring, '_claim', stopped)
        assert beats(plan[1:2], 1, 3) == 0
    write(quiet, lambda conn: store.set_setting(conn, sessions_halt.SETTING, None))
    assert beats(plan[:1], 1, 3) == 0
    at[0] += 3
    assert at_once(quiet, beat_ring, NOW + at[0] * MIN).count('ring') == 1 and beats(plan[:1], 1, 3) == 0, 'two at once'
    real = sessions_publish.read_board

    def idle(*given):
        found = real(*given)
        return {**found, 'sessions': [{**each, 'isBusy': False, 'idleMinutes': 25, 'asks': [], 'background': None} for each in found['sessions']]}
    waits = [{**item, 'state': 'pending'} for item in begun['plan'][1:2]]
    moved_on = [{**waits[0], 'sessionId': '0' * 8}]  # its chat is found by its process alone, as after /clear
    assert quiet.argv('ships', 'status', '--stuck', 'The tree', '--on', 'blocked').startswith('exit 0')
    for case, fields, board in ((beat_ring.HELD, {'plan': [{**waits[0], 'by': 'gone'}]}, real), (beat_ring.HELD, {'plan': moved_on}, real),
                                (beat_ring.IDLE, {'plan': begun['plan'][:1]}, idle),
                                (beat_ring.FIRST, {'plan': waits, marks.RUNS_FROM: None, marks.SEAT_FROM: begun[marks.RUNS_FROM]}, real)):
        monkeypatch.setattr(beat_page, 'read_board', board)
        monkeypatch.setattr(sessions_publish, 'read_board', board)
        write(quiet, lambda conn: conn.execute('DELETE FROM msg_log'))
        change(quiet, **{**begun, **fields})
        assert beats(fields['plan'], 3, 3) == 1, case
        said = [state for detail, in read(quiet, 'SELECT detail FROM msg_log WHERE action = ?', beat_ring.RING) for state in json.loads(detail)['states']]
        assert [state.partition(':')[0] for state in said] == [case], said
        if case == beat_ring.IDLE:
            assert 'guns has been idle for 25 min with j' in quiet.codex('advance')
    change(quiet, **{**begun, 'grants': {}})
    monkeypatch.setattr(beat_page, 'read_board', real)
    write(quiet, lambda conn: conn.execute('DELETE FROM msg_log'))
    assert beats(plan[:1], 2, 3) == 1
    at[0] += 24 * 60
    assert beats(plan[:1], 3, 3) == 0, 'the same day of the plan, past midnight'
    change(quiet, day={**record(quiet)['day'], 'pausedUntil': _stamp(NOW + timedelta(days=5))})
    assert beats(plan[1:], 3, 3) == 0, 'paused'
