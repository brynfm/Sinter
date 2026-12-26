"""The parts of a beat that a VS Code window brings in: the side bar's requests and the closed chat with planned work. A fault
applies a request twice or never, or opens a chat that nobody planned work for."""
import contextlib
import io
import json
import re
import shutil
import sqlite3
import subprocess
import threading
from datetime import timedelta
from pathlib import Path

import pytest

import privacy_sandbox
import sessions
import sessions_base
import sessions_beat as beat
import sessions_beat_page as beat_page
import sessions_beat_reopen as reopening
import sessions_beat_requests as requests
import sessions_beat_ring as ring
import sessions_files
import sessions_halt
import sessions_msg_ring_due as ring_due
import sessions_msg_store as msg_store
import sessions_plan_run as plan_run
import sessions_store as store
import sessions_usage
from helpers import CODEX_SEAT_CHAT, me, move_seat, NOW, SID_A, SID_B, write_record
from sessions_accounts import accounts_path
from sessions_base import _stamp
from test_beat import folder, MIN, page, quiet, read, run  # noqa: F401 -- the fixture
from test_claude_wake import clock, write
from test_coordinator_gate import claude_holds, fleet, give, mate, MATE  # noqa: F401 -- the fixture
from test_plan_run import change, planned, queued, record

MODS = Path(__file__).parents[3] / 'mods'


def lay(fleet, number, body, ago=timedelta(0)):  # noqa: F811
    path = folder(fleet) / 'dashboard' / 'requests' / f'{number}-abcd.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'at': int((NOW - ago).timestamp() * 1000), **body}), encoding='utf-8')
    return path


def window(fleet, now=NOW):  # noqa: F811
    with contextlib.redirect_stdout(out := io.StringIO()):
        assert sessions.main(['beat', '--json', '--window'], {'CLAUDE_CONFIG_DIR': str(fleet.root)}, now) == 0
    return json.loads(out.getvalue())


def beats_with_rings(fleet, minutes):  # noqa: F811
    """A window's beat at each of them, and what it starts: its own process, told the project by the folder alone."""
    for minute in minutes:
        started = []
        with fleet.patch.context() as patched:
            patched.setattr(ring_due, 'spawn', lambda project, env, words=('msg', 'ring'): started.append((words, env)) or True)
            patched.chdir(fleet.folder)
            window(fleet, NOW + minute * MIN)
            for words, env in started:
                with contextlib.redirect_stdout(io.StringIO()):
                    assert words != ring_due.BY_ITSELF or sessions.main([*words], env, NOW + minute * MIN) == 0


def test_a_side_bar_request_is_applied_once_and_logged(quiet, monkeypatch):  # noqa: F811
    """Fault: a press waits for the next beat, is applied twice, leaves no trace, or makes a beat due again and again."""
    planned(quiet)
    assert 'requests' not in run(quiet)['ran'] and 'why' in run(quiet, NOW + MIN)
    lay(quiet, 1, {'atOnce': 3})
    lay(quiet, 2, {'weekDays': 7})
    old = lay(quiet, 3, {'atOnce': 9}, ago=11 * MIN)
    held = lay(quiet, 4, {'total': 12})
    held.unlink()
    held.mkdir()  # answered, and not to be deleted
    mark = read(quiet, "SELECT value FROM settings WHERE key = 'beat'")
    assert run(quiet, NOW + MIN)['ran'][:1] == ['requests'], 'whatever the mark says'
    assert read(quiet, "SELECT value FROM settings WHERE key = 'beat'") == mark
    assert record(quiet)['day']['atOnce'] == 3 and record(quiet)['budget']['weekDays'] == 7 and not old.exists() and held.is_dir()
    logged = [json.loads(row[0]) for row in read(quiet, 'SELECT detail FROM role_log WHERE action = ?', requests.APPLIED)]
    assert [(line['kind'], line['old'], line['new'], line['by']) for line in logged] == [
        ('atOnce', {'atOnce': 1}, {'atOnce': 3}, 'a request file'), ('weekDays', logged[1]['old'], {'weekDays': 7}, 'a request file')]
    said = page(quiet)['mod']['requests']
    assert [(each['id'], each['ok']) for each in said] == [('1-abcd', True), ('2-abcd', True), ('3-abcd', False), ('4-abcd', False)]
    assert said[2]['said'] == 'expired' and all(each['at'] for each in said)
    assert 'why' in run(quiet, NOW + MIN), 'the one that stays is not waiting'
    lay(quiet, 1, {'atOnce': 7})  # a beat that ended between its save and the delete
    write(quiet, lambda conn: store.set_setting(conn, requests.REPLIES, {'replies': [], 'answered': ['1-abcd.json', '4-abcd.json']}))
    assert 'requests' not in run(quiet, NOW + 3 * MIN)['ran'] and record(quiet)['day']['atOnce'] == 3
    assert not (folder(quiet) / 'dashboard' / 'requests' / '1-abcd.json').exists()
    change(quiet, day={**record(quiet)['day'], 'open': False, 'closed': _stamp(NOW)})
    lay(quiet, 5, {'atOnce': 8})
    assert window(quiet, NOW + 3 * MIN)['ran'][0] == 'requests' and page(quiet)['mod']['requests'][-1]['said'] == 'refused: no day is open'
    started = []
    monkeypatch.setattr(ring_due, 'spawn', lambda project, env, words=(): started.append(words) or True)
    lay(quiet, 6, {'levelKeep': True})
    beat.from_tick(quiet.root, {'CLAUDE_CONFIG_DIR': str(quiet.root)}, NOW + 3 * MIN)
    assert not started, 'a file alone starts nothing from a tick'
    assert beat.for_a_request(quiet.root, quiet.folder, {'CLAUDE_CONFIG_DIR': str(quiet.root)}) and started == [('beat',)]

    def asks():
        return sessions_usage._write_request(quiet.root, me(quiet.root), NOW + 3 * MIN, 'levelKeep', True, sessions.process_state)
    assert 'applied in a moment' in asks() and len(started) == 2
    monkeypatch.setattr(privacy_sandbox, 'sandbox_on', lambda env, project: True)
    assert 'within about 2 minutes' in asks() and len(started) == 2, 'its beat would be sandboxed too'
    for path in (folder(quiet) / 'dashboard' / 'requests').glob('*.json'):
        path.unlink() if path.is_file() else path.rmdir()
    change(quiet, day={**record(quiet)['day'], 'open': True, 'closed': ''})
    # A request that comes while a beat runs: before its write, applied by it; after its step, by the next
    for at, (module, name) in enumerate(((requests, '_claim'), (plan_run, 'run_plan_on'))):
        with monkeypatch.context() as patched:
            patched.setattr(module, name, lambda *given, real=getattr(module, name), at=at, **more: (
                lay(quiet, 20 + at, {'total': 20 + at}), real(*given, **more))[1])
            lay(quiet, 10 + at, {'atOnce': 4 + at})
            run(quiet, NOW + 3 * MIN)
        assert (record(quiet)['day']['atOnce'], record(quiet)['day']['total']) == (4 + at, 20)
    assert run(quiet, NOW + 3 * MIN)['ran'][0] == 'requests' and record(quiet)['day']['total'] == 21 and 'why' in run(quiet, NOW + 3 * MIN)
    news = [json.loads(row[0])['new'] for row in read(quiet, 'SELECT detail FROM role_log WHERE action = ?', requests.APPLIED)]
    assert news[2:] == [{'atOnce': 4}, {'total': 20}, {'atOnce': 5}, {'total': 21}], 'each once'
    # An accounts registry that stays locked: one wait in the store's write, so another chat's write goes through
    lock = accounts_path({'CLAUDE_CONFIG_DIR': str(quiet.root)}).with_suffix('.lock')
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.touch()
    held = [lay(quiet, 30 + at, {'account': {'action': 'never', 'anchor': 1000}}) for at in range(3)]
    lay(quiet, 33, {'atOnce': 6})
    waited, wrote = [], []

    def writes():
        with contextlib.suppress(sqlite3.OperationalError), contextlib.closing(
                sqlite3.connect(quiet.folder / sessions_base.DATABASE, timeout=store.BUSY_SECONDS)) as conn, conn:
            conn.execute('UPDATE settings SET value = value')
            wrote.append(True)
    other = threading.Thread(target=writes)

    def waits(*given, real=sessions_usage.apply_request):
        waited.append(1)
        if len(waited) == 1:
            other.start()
        return real(*given)
    monkeypatch.setattr(sessions_usage, 'apply_request', waits)
    run(quiet, NOW + 3 * MIN)
    other.join()
    lock.unlink()
    assert (len(waited), wrote, record(quiet)['day']['atOnce']) == (1, [True], 6) and all(path.exists() for path in held)
    assert run(quiet, NOW + 3 * MIN)['ran'][0] == 'requests' and not any(path.exists() for path in held)
    lay(quiet, 6, {'levelKeep': True})
    claude_holds(quiet)
    assert 'why' in window(quiet, NOW + 9 * MIN) and (folder(quiet) / 'dashboard' / 'requests' / '6-abcd.json').exists()
    late, new = lay(quiet, 40, {'atOnce': 9}), lay(quiet, 41, {'total': 30})  # the first: applied by a beat, and not deleted
    write(quiet, lambda conn: store.set_setting(conn, requests.REPLIES, {'replies': [], 'answered': [late.name]}))
    assert '"id": "41-abcd"' in quiet.argv('terrain', 'requests') and not late.exists() and not new.exists()
    assert (record(quiet)['day']['atOnce'], record(quiet)['day']['total']) == (6, 30), 'an old number is not applied again'
    source = (MODS / 'sinter-extension' / 'boardBeat.ts').read_text(encoding='utf-8')
    names = [set(re.findall(r"'([A-Z_]+)'", re.search(rf'const {name} = \[(.*?)\]', source, re.S)[1])) for name in ('DROPPED_ENV', 'DROPPED_START')]
    assert names == [set(beat.CALLER_MARKS), set(beat.CALLER_MARKS_START)]
    assert f'const LAPSES_MS = {sessions_usage.REQUEST_MAX_AGE // MIN} * 60_000' in source


CHOOSE = '''
const { reopenChoice } = await import(process.argv[1])
const given = JSON.parse((await import('node:fs')).readFileSync(0, 'utf8'))
console.log(JSON.stringify(given.map(([board, kept, now]) => {
  const { target, failed, reopens } = reopenChoice(board, kept, now)
  return [target?.id ?? null, failed, reopens]
})))
'''


def test_the_choice_is_the_mods_own():
    """Fault: under a Codex coordinator another chat is opened than under a Claude one, or one more often."""
    at = int(NOW.timestamp() * 1000)
    day = {'open': True, 'pausedUntil': None, 'room': True, 'working': 1, 'atOnce': 2, 'atOnceNow': 2}
    bars = [{'id': name, 'name': name, 'work': 1, 'ready': 1, 'openMe': True, 'coordinator': False} for name in ('ui', 'map')]
    whole = {'caller': {'isCoordinator': True}, 'today': {'date': '2026-10-13'}, 'reopenWaitMinutes': 10, 'reopening': None, 'halt': None,
             'coordinator': None, 'day': day, 'sessions': [], 'closedBars': bars, 'planNotRunning': [{'item': 'p1', 'id': 'ui'}, {'item': 'p2', 'id': 'map'}]}

    def tried(attempts, total, minutes, date='2026-10-13'):
        return {'ui': {'day': date, 'attempts': attempts, 'total': total, 'at': at - minutes * 60_000}}

    def bar(**more):
        return {**whole, 'closedBars': [{**bars[0], **more}, bars[1]]}
    question = {'item': 'p1', 'id': 'ui', 'hold': 'user'}
    rows = [(whole, {}), *((whole, tried(*each)) for each in ((1, 1, 5), (1, 1, 10), (2, 2, 5), (2, 2, 10), (0, 4, 10), (2, 2, 10, '2026-10-12'))),
            *(({**whole, 'day': {**day, **more}}, {}) for more in ({'open': False}, {'pausedUntil': 'x'}, {'room': False}, {'room': None},
                                                                  {'working': 2}, {'atOnceNow': None}, {'atOnceNow': 1})),
            *(({**whole, **more}, tried(1, 1, 5)) for more in (
                {'sessions': [{'id': 'ui', 'name': 'x'}]}, {'sessions': [{'id': 'new', 'name': 'ui'}]}, {'closedBars': bars[1:]})),
            *(({**whole, **more}, {}) for more in (
                {'halt': {'state': 'stop'}}, {'reopening': {'id': 'x'}}, {'coordinator': {'id': 'ui'}}, {'day': None}, {'planNotRunning': []},
                {'reopenPlan': [{**question, 'hold': 'parked'}]}, {'reopenPlan': [{**question, 'hold': 'held'}]}, {'reopenPlan': [question]})),
            *((bar(**more), {}) for more in ({'openMe': False}, {'coordinator': True}, {'transcriptGone': True}, {'reopenFailed': True})),
            *(({**bar(**more), 'reopenPlan': [question]}, {}) for more in ({'openMe': False, 'ready': 0}, {'openMe': False}, {'work': 0}))]
    here = [reopening.choice(board, kept, NOW, lambda item, chat: None) for board, kept in rows]
    assert [found.target for found in here[:7]] == ['ui', None, 'ui', None, 'map', 'map', 'ui'] and here[4].failed == {'ui': '2026-10-13'}
    assert reopening.choice(whole, {}, NOW, lambda item, chat: 'thrown out' if item == 'p1' else None).target == 'map'
    if (node := shutil.which('node')) is not None:
        ran = subprocess.run([node, '--input-type=module', '-e', CHOOSE, (MODS / 'coordinator' / 'hooks' / 'decide.ts').as_uri()],
                             input=json.dumps([[board, kept, at] for board, kept in rows]), capture_output=True, text=True, encoding='utf-8', timeout=60)
        assert ran.returncode == 0, ran.stderr
        assert json.loads(ran.stdout) == [[found.target, found.failed, found.tries] for found in here]


@pytest.mark.parametrize('case', ['', 'no window', 'thrown out', 'its job moved', 'stop', 'day closed', 'paused', 'no place', 'busy', 'late',
                                  'another asked', 'claimed for another', 'a plan run meanwhile', 'Claude holds',
                                  'Claude takes it meanwhile', 'given up under Claude', 'after a clear'])
def test_a_closed_chat_is_asked_open_for_its_planned_job_alone(quiet, monkeypatch, case):  # noqa: F811
    """Fault: a chat opens on the word of one the user threw out, under the user's stop, past the day's places, or without end."""
    jobs, _ = planned(quiet, places=2)
    (quiet.root / 'sessions' / '101.json').unlink()  # ships closed
    dashboard = folder(quiet) / 'dashboard'
    dashboard.mkdir(parents=True, exist_ok=True)
    day, plan = record(quiet)['day'], [{**item, 'state': 'pending'} for item in record(quiet)['plan'] if item['tasks'] == f'j{jobs[1]}']
    fields = {'thrown out': {'plan': [{**plan[0], 'by': 'gone'}]}, 'day closed': {'day': {**day, 'open': False, 'closed': _stamp(NOW)}},
              'paused': {'day': {**day, 'pausedUntil': _stamp(NOW + 60 * MIN)}}, 'no place': {'day': {**day, 'atOnce': 1}}}
    change(quiet, **{'plan': plan, **fields.get(case, {})})
    monkeypatch.setattr(ring_due, 'spawn', lambda project, env, words=(): True)
    looks, chat, today = [], SID_B, NOW.astimezone().date().isoformat()
    monkeypatch.setattr(reopening, '_is_busy', lambda beat: looks.append(beat.now) or case == 'busy')
    kept = {}
    if case == 'its job moved':  # one of the item's two, handed to guns after the plan was made
        other = queued(quiet, 'ships', 'Mend the net')
        change(quiet, plan=[{**plan[0], 'tasks': f'j{jobs[1]}, j{other}', 'count': 2}])
        write(quiet, lambda conn: conn.execute(
            'UPDATE jobs SET owner = (SELECT id FROM sessions WHERE conversation_id = ?) WHERE id = ?', (SID_A, other)))
    elif case == 'after a clear':  # the plan names the id it had then
        chat = 'dddddddd-0000-4000-8000-000000000000'
        write(quiet, lambda conn: (conn.execute('INSERT INTO former_ids SELECT conversation_id, id, 0 FROM sessions WHERE conversation_id = ?',
                                                (SID_B,)),
                                   conn.execute('UPDATE sessions SET conversation_id = ? WHERE conversation_id = ?', (chat, SID_B))))
        found = next(quiet.root.glob(f'projects/*/{SID_B}.jsonl'))
        found.rename(found.with_name(f'{chat}.jsonl'))
    elif case == 'given up under Claude':  # by its mod, whose tries the store does not know; guns runs again
        (dashboard / 'reopen-failed.json').write_text(json.dumps({SID_B: today, SID_A: today, 'old': '2026-01-01'}), encoding='utf-8')
    elif case == 'Claude takes it meanwhile':
        kept = {SID_B: {'day': '2026-01-01', 'attempts': 1, 'total': 1, 'at': 0}}
        write(quiet, lambda conn: store.set_setting(conn, reopening.MARK, kept))
        monkeypatch.setattr(reopening, 'choice', lambda *given, real=reopening.choice: (real(*given), claude_holds(quiet))[0])
    elif case == 'stop':
        write(quiet, lambda conn: store.set_setting(conn, sessions_halt.SETTING, {'state': 'stop'}))
    elif case == 'no place':
        write_record(quiet.root, 100, SID_A, status='busy')
    elif case == 'a plan run meanwhile':
        monkeypatch.setattr(reopening, 'board_data', lambda *given, real=reopening.board_data: (
            real(*given), change(quiet, plan=[*plan, {**plan[0], 'id': 'p9'}]))[0])
    elif case == 'late':
        monkeypatch.setattr(reopening, 'LATEST', timedelta(0))
    elif case in ('another asked', 'claimed for another'):
        (dashboard / ('reopen.json' if case == 'another asked' else 'reopen.claimed.json')).write_text(
            json.dumps({'id': 'cccccccc-0000-4000-8000-000000000000', 'at': _stamp(NOW)}), encoding='utf-8')
    elif case == 'Claude holds':
        claude_holds(quiet)
    before = (dashboard / 'reopen.json').read_text(encoding='utf-8') if (dashboard / 'reopen.json').exists() else None
    ran = (run if case == 'no window' else window)(quiet).get('ran', [])
    tries = [json.loads(row[0]) for row in read(quiet, 'SELECT value FROM settings WHERE key = ?', reopening.MARK)]
    if case and case != 'after a clear':
        assert 'closed chat' not in ran and [tried for tried in tries if tried] == ([kept] if kept else [])
        assert bool(looks) == (case in ('busy', 'late', 'a plan run meanwhile')), 'the computer is looked at for an item the plan would give'
        if case == 'given up under Claude':
            assert json.loads((dashboard / 'reopen-failed.json').read_text(encoding='utf-8')) == {SID_B: today}
        assert (dashboard / 'reopen.json').exists() == (before is not None) and (before is None or (dashboard / 'reopen.json').read_text(encoding='utf-8') == before)
        return
    asked = json.loads((dashboard / 'reopen.json').read_text(encoding='utf-8'))
    assert asked['id'] == chat and ran[-1] == 'closed chat' and [tried['attempts'] for tried in tries[0].values()] == [1] and list(tries[0]) == [asked['id']]
    if not case:
        (dashboard / 'reopen.json').unlink()
        write(quiet, lambda conn: store.set_setting(conn, reopening.MARK, {}))
        did = []
        with monkeypatch.context() as patched:  # two windows at one moment: the second whole before the first one's claim

            def claimed(project, real=beat._claim):
                if not did:
                    scope, sessions_files._WRITES = sessions_files._WRITES, None  # another process has its own
                    did.append(None)
                    did[0] = window(quiet, NOW + 2 * MIN)
                    sessions_files._WRITES = scope
                real(project)
            patched.setattr(beat, '_claim', claimed)
            assert window(quiet, NOW + 2 * MIN) == {'why': beat.NOT_DUE} and did[0]['ran'][-1] == 'closed chat'
        assert [tried['total'] for tried in json.loads(read(quiet, 'SELECT value FROM settings WHERE key = ?', reopening.MARK)[0][0]).values()] == [1]
        # the file could not be written: no try is lost. The process ended before it: one is
        (dashboard / 'reopen.json').unlink()
        write(quiet, lambda conn: store.set_setting(conn, reopening.MARK, {}))
        for at, (error, left) in enumerate(((OSError('x'), 0), (KeyboardInterrupt(), 1))):
            with monkeypatch.context() as patched:
                patched.setattr(reopening, 'write_atomic', lambda *given, error=error: (_ for _ in ()).throw(error))
                with contextlib.suppress(KeyboardInterrupt):
                    window(quiet, NOW + (4 + 2 * at) * MIN)
            now_kept = json.loads(read(quiet, 'SELECT value FROM settings WHERE key = ?', reopening.MARK)[0][0])
            assert [tried['attempts'] for tried in now_kept.values()] == [1] * left and not (dashboard / 'reopen.json').exists()
        said = [json.loads(row[0]) for row in read(quiet, 'SELECT detail FROM role_log WHERE action = ?', beat.FAILED)]
        assert said == [{'reason': 'OSError', 'cause': 'closed chat'}]
        assert 'closed chat' not in window(quiet, NOW + 8 * MIN)['ran'] and 'closed chat' in window(quiet, NOW + 17 * MIN)['ran']
        return
    saved = []
    for tick in range(3, 60, 3):  # it never starts: two tries, ten minutes apart, then none that day
        saved += ['closed chat' in window(quiet, NOW + tick * MIN)['ran']]
    told = [json.loads(row[0])['states'] for row in read(quiet, 'SELECT detail FROM msg_log WHERE action = ?', ring.RING)]
    assert [f'held:{plan[0]["id"]}=j{jobs[1]}:not running'] in told, 'no window opens it any more: the coordinator hears of it'
    assert [ring._is_lost(bar) for bar in (None, {'transcriptGone': True}, {'openMe': True})] == [True, True, False]
    assert sum(saved) == 1 and asked['id'] in json.loads((dashboard / 'reopen-failed.json').read_text(encoding='utf-8'))


def test_a_windows_beat_alone_rings_again_for_a_task_and_then_the_user_hears(quiet):  # noqa: F811
    """Faults: with no Claude chat to tick nothing rings again; a task its chat never heard of waits for good, unsaid; a failed
    message ring holds the plan's own rings back for hours."""
    planned(quiet)
    mate(quiet)
    quiet.why = why = 'codex did not answer in 20 s'
    assert f'Not rung ({why}): tried again at the next' in give(quiet)
    tries = []
    for minute in range(3, 24, 3):
        beats_with_rings(quiet, [minute])
        tries.append(sum('sent you a task' in notice for notice in quiet.rung))
    assert tries == [1, 2, 2, 3, 3, 3, 3]
    assert [text for title, text in quiet.shown if title == 'Builder did not hear of its task'] == [
        f'Codex gave no answer 3 times ({why}): open that chat.']
    assert f', not rung ({why})' in quiet.codex('msg', 'sent')
    seat, later, due = CODEX_SEAT_CHAT, NOW + timedelta(days=9), {'due': _stamp(NOW + timedelta(days=9))}
    for number, (more, may) in enumerate((({}, True), (due, False))):
        write(quiet, lambda conn: (msg_store.log(conn, _stamp(later), seat, 'ring', {'id': 900 + number}),
                                   msg_store.log(conn, _stamp(later), seat, 'ring failed', {'id': 900 + number, 'why': why, **more})))
        with sessions._reading(quiet.folder) as conn:
            assert ring._may_ring(conn, beat.standing(conn, quiet.root, quiet.folder), {}, [], later) is may


UNHEARD = {  # what comes of the one ring of a task and a note -> what the user hears of the task, how many `msg sent` says were not rung
    'the task rides on the note': ('Codex gave no answer 3 times', 2), 'the note replaces its second try': ('Codex gave no answer 3 times', 2),
    'the note is rung after its last': (None, 0), 'nothing runs here for a day': ('It was not rung', 1)}


@pytest.mark.parametrize('case', UNHEARD)
def test_a_task_nobody_was_rung_for_is_told_whichever_message_the_ring_names(quiet, case):  # noqa: F811
    """Faults: the ring that fails for good names a note, and the task beside it waits unsaid; the chat was rung since, and the
    user is sent to it for nothing; a second try is too old to be made, and nobody hears of that either."""
    expected, not_rung = UNHEARD[case]
    planned(quiet)
    mate(quiet)
    quiet.why = why = 'codex did not answer in 20 s'

    def note(minute):
        clock(quiet, minute)
        assert quiet.codex('msg', 'send', '--to', MATE, '--text', 'The hold is dry.').startswith('exit 0')
    if case == 'the task rides on the note':
        ring_due.touch_ticker(quiet.folder, NOW)
        note(0)
    clock(quiet, 0.3)
    assert ('Rides on the ring' in give(quiet)) is ('rides' in case)
    beats_with_rings(quiet, [3])
    if case == 'the note replaces its second try':
        note(4)
    if case == 'the note is rung after its last':
        beats_with_rings(quiet, [6, 12])
        assert len(quiet.rung) == 3
        quiet.why = None
        note(13)
    beats_with_rings(quiet, [30 * 60, 30 * 60 + 3] if 'for a day' in case else range(15, 30, 3))
    assert [text for title, text in quiet.shown if title == 'Builder did not hear of its task'] == (
        [f'{expected} ({why}): open that chat.'] if expected else [])
    clock(quiet, 30 * 60 + 3 if 'for a day' in case else 30)
    assert quiet.codex('msg', 'sent').count(f'not collected yet, not rung ({why})') == not_rung


def test_what_the_store_says_waits_for_a_heavy_program_and_a_plan_that_fails_by_turns_is_told_once_each(quiet, monkeypatch):  # noqa: F811
    """Faults: a notice held back for a game is taken as told; two reasons by turns are a notice at every beat; a failure under an
    earlier holder counts as the first of two."""
    planned(quiet)
    mate(quiet)
    quiet.why = 'codex did not answer in 20 s'
    give(quiet)
    errors = [OSError, PermissionError]

    def fails(*given):
        errors.reverse()
        raise errors[0]('x')
    monkeypatch.setattr(plan_run, 'machine_view', fails)
    quiet.held = True
    beats_with_rings(quiet, range(3, 21, 3))
    assert quiet.shown == []
    quiet.held = False
    beats_with_rings(quiet, range(21, 36, 3))
    titles = [title for title, _ in quiet.shown]
    assert titles.count('The plan does not run') == 2 and titles.count('Builder did not hear of its task') == 1
    [(holder, revision)] = read(quiet, "SELECT holder, revision FROM role_bindings WHERE role = 'coordinator'")
    write(quiet, lambda conn: move_seat(conn, holder))
    change(quiet, runsFrom={**record(quiet)['runsFrom'], 'revision': revision + 1})  # its first command there
    errors[:] = [ValueError, ValueError]
    quiet.shown.clear()
    beats_with_rings(quiet, [36])
    assert quiet.shown == []
    beats_with_rings(quiet, [39])
    assert [title for title, _ in quiet.shown] == ['The plan does not run']


@pytest.mark.parametrize('where, step', [((plan_run,), 'plan'), ((plan_run, beat_page), 'page')], ids=['the plan alone', 'the page too'])
def test_a_plan_that_fails_twice_in_a_row_is_told_once(quiet, monkeypatch, where, step):  # noqa: F811
    """Faults: no job is handed out any more and nobody hears of it, least of all where the same fault stops the page; the user
    is told of one failure that is over, or at each beat."""
    planned(quiet)

    def fails(*given):
        raise OSError('x')
    told = []
    for minute, is_broken in ((3, True), (6, False), (9, True), (12, True), (15, True)):
        before = len(quiet.shown)
        with monkeypatch.context() as patched:
            for module in where if is_broken else ():
                patched.setattr(module, 'machine_view', fails)
            if not is_broken:  # a plan with nothing to do answers as a failed one does
                patched.setattr(plan_run, '_standing', lambda *given: None)
            run(quiet, NOW + minute * MIN)
        told.append([title for title, _ in quiet.shown[before:]])
    assert told == [[], [], [], ['The plan does not run'], []] and '(OSError)' in quiet.shown[-1][1]
    assert f'its {step} step failed at {_stamp(NOW + 3 * MIN)}: OSError' in quiet.argv('guns', 'role', 'show', 'coordinator')
    [view] = json.loads(quiet.argv('guns', 'role', 'show', 'coordinator', '--json').split('\n', 1)[1])['roles']
    assert view['failed'] == {'step': step, 'reason': 'OSError', 'at': _stamp(NOW + 3 * MIN)}


def test_a_windows_beat_claims_at_once_and_waits_for_no_ring(quiet, monkeypatch):  # noqa: F811
    """Fault: a window waits 20 s for Codex to start, the ring it handed on goes out twice, or for a seat that has moved."""
    planned(quiet)
    change(quiet, plan=[{**item, 'state': 'done'} for item in record(quiet)['plan']])
    started = []
    monkeypatch.setattr(ring_due, 'spawn', lambda project, env, words=(): started.append(words) or quiet.starts)
    quiet.starts = True
    assert 'ring' not in window(quiet)['ran'] and 'why' in window(quiet, NOW + MIN)
    data = page(quiet)['mod']
    assert (data['writtenAt'], data['nextTickAt']) == (_stamp(NOW), _stamp(NOW + 2 * MIN))
    kept = json.loads(read(quiet, "SELECT value FROM settings WHERE key = 'beat'")[0][0])
    assert (kept['by'], kept['taken']) == ('window', True)
    assert 'ring' in window(quiet, NOW + 2 * MIN)['ran'] and (started, quiet.rung) == ([('beat',)], [])
    assert [run(quiet, NOW + 2 * MIN) for _ in range(2)][0] == {'ran': ['sent']} and len(quiet.rung) == 1
    quiet.starts = False  # no process began: said again by the next beats
    write(quiet, lambda conn: conn.execute('DELETE FROM msg_log'))
    assert 'ring' in window(quiet, NOW + 4 * MIN)['ran'] and run(quiet, NOW + 4 * MIN).get('ran') is None
    quiet.starts = True
    assert 'ring' in window(quiet, NOW + 6 * MIN)['ran']
    assert 'ring' not in window(quiet, NOW + 8 * MIN)['ran'], 'two an hour, the lost one too'
    lost = [json.loads(row[0]) for row in read(quiet, 'SELECT detail FROM msg_log WHERE action = ? ORDER BY rowid', ring.RING_FAILED)][-1]
    assert lost['why'] == ring.NEVER_WENT_OUT[0] and lost['states'], 'its process never began'
    assert 'ring' in window(quiet, NOW + 68 * MIN)['ran'], 'said again'
    claude_holds(quiet)
    assert run(quiet, NOW + 68 * MIN).get('ran') is None and len(quiet.rung) == 1
