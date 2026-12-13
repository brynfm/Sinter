"""Claude `go`'s answer per state, pinned before go's rules moved into one decision both callers share (spec D3 [I5]):
stdout and exit of each call, against go_golden.json beside this file. A change to go's words or order fails here;
regenerate only on purpose: GO_GOLDEN_WRITE=1 python -m pytest skills/sessions/tests/test_go_golden.py."""
import json
import os
from pathlib import Path

import pytest

import sessions
import sessions_gpu as gpu
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, me, project,
                     put_file, request, triaged, wait_on)
from sessions import State
from sessions_mode import AUTONOMOUS
from sessions_when import when_text  # j478 F4: a park or pause stamp's date when not today

GOLDEN = Path(__file__).with_name('go_golden.json')
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
GRANT = {'name': 'guns', 'count': 3, 'tasks': 'attachments tasks 5-7', 'granted': '2026-10-06T13:00:00Z', 'pid': 100,
         'procStart': str(START + 100)}
PARKED = {SID_A: {'by': 'coordinator', 'since': '2026-10-06T19:30:00Z', 'until': None, 'reason': 'waits for review'}}
PAUSED_UNTIL = '2026-10-07T00:00:00Z'
CLOCKS = ('2026-10-06T19:30:00Z', PAUSED_UNTIL)  # local-time renderings: masked, so the file holds on any zone


def paced(root, day=DAY, grants=None, **fields):
    """Each session triaged (j478 T): the pinned answers are go's other rules."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, day=day, grants=grants or {}, **{'triage': triaged(), **fields})


def go(root, task=None, entry=None, sid=SID_A, pid=100, states=None, needs=None):
    states = states or {}
    return sessions.run_go(root, me(root, sid=sid, pid=pid), NOW, task, entry,
                           state_of=lambda p, start: states.get(p, State.RUNNING), needs=needs)


def next_jobs(root, *titles):
    sessions.run_status(root, me(root), NOW, None, list(titles), None, state_of=alive)


def put(root, key, value):
    with sessions._writing(project(root)) as conn:
        store.set_setting(conn, key, value)


def no_coordinator(root):
    crew(root)
    return [go(root, 'attachments task 5')]


def coordinator_itself(root):
    paced(root, day=None)
    return [go(root, 'read the board', sid=SID_C, pid=102)]


def already_started(root):
    paced(root, grants={SID_A: GRANT})
    return [go(root, 'attachments task 5'), go(root, 'attachments task 5')]


def parked(root):
    paced(root, parks=PARKED)
    return [go(root, 'attachments task 5')]


def paused(root):
    paced(root, day={**DAY, 'pausedUntil': PAUSED_UNTIL, 'pauseReason': 'usage'}, grants={SID_A: GRANT})
    return [go(root, 'attachments task 5')]


def dropped_project(root):
    paced(root)
    running = lambda pid, start: State.RUNNING  # noqa: E731
    assert sessions.run_project(root, me(root), NOW, ['new', 'Vault'], state_of=running) == 0
    assert sessions.run_job(root, me(root), NOW, ['new', 'Vault VM']) == 0
    assert sessions.run_job(root, me(root), NOW, [], project='p1') == 0
    assert sessions.run_project(root, me(root), NOW, ['p1', 'drop'], state_of=running) == 0
    return [go(root, entry='j1')]


def held_job(root):
    paced(root)
    assert sessions.run_job(root, me(root, sid=SID_B, pid=101), NOW, ['new', 'VLAN']) == 0
    assert sessions.run_job(root, me(root), NOW, ['new', 'Vault VM']) == 0
    assert sessions.run_job(root, me(root), NOW, ['j2'], after=['j1']) == 0
    return [go(root, entry='j2')]


def gpu_held(root):  # j272 D5b: ships holds the GPU for a local model in render-farm
    paced(root, grants={SID_A: GRANT})
    other = root / 'render-farm'
    other.mkdir()
    assert gpu.take({}, 'local', other, SID_B, 'j9', 'local step', NOW, [], [], gpu.job_open, None)[0]
    return [go(root, 'render the hangar', needs='engine')]


def gpu_engine_go(root):  # cleared, then already started: each reminds to take the GPU per engine run
    paced(root, grants={SID_A: GRANT})
    return [go(root, 'render the hangar', needs='engine'), go(root, 'render the hangar', needs='engine')]


def sender_waits(root):
    paced(root, day={**DAY, 'closed': '2026-10-06T18:00:00Z'})
    put_file(root, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')])
    put_file(root, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    return [go(root, entry='j1')]


def share_spent(root):
    paced(root, grants={SID_A: GRANT})
    put(root, 'mode', AUTONOMOUS)
    put(root, 'share', 50)
    put(root, 'weekUsed', {'resetsAt': '2026-10-09T00:00:00Z', 'days': {'2026-10-05': 30.0, '2026-10-06': 30.0}})
    return [go(root, 'attachments task 5')]


def grant_names_another_job(root):
    paced(root, grants={SID_A: {**GRANT, 'count': 1, 'tasks': 'j2 (Paint it), task 1'}})
    next_jobs(root, 'Fit the gun', 'Paint it')
    return [go(root, entry='j1')]


def clearance_left_with_next(root):
    paced(root, grants={SID_A: {**GRANT, 'count': 2, 'tasks': 'j1, j2'}})
    next_jobs(root, 'Fit the gun', 'Paint it', 'Wire it')
    return [go(root, entry='j1')]


def clearance_left_count_only(root):
    paced(root, grants={SID_A: GRANT})
    return [go(root, 'attachments task 5')]


def last_one_cleared(root):
    paced(root, grants={SID_A: {**GRANT, 'count': 1}})
    return [go(root, 'attachments task 5')]


def coordinator_not_running(root):
    paced(root, grants={SID_A: {**GRANT, 'count': 1}})
    gone = {102: State.GONE}
    return [go(root, 'attachments task 5', states=gone), go(root, 'attachments task 6', states=gone)]


def day_not_open(root):
    paced(root, day=None, grants={SID_A: GRANT})
    return [go(root, 'attachments task 5')]


def day_closed(root):
    paced(root, day={**DAY, 'closed': '2026-10-06T18:00:00Z'}, grants={SID_A: GRANT})
    return [go(root, 'attachments task 5')]


def used_up(root):
    paced(root, grants={SID_A: {**GRANT, 'count': 1}})
    return [go(root, 'attachments task 5'), go(root, 'attachments task 6')]


def used_up_current_started(root):
    paced(root, grants={SID_A: {**GRANT, 'count': 1}})
    next_jobs(root, 'Part A final')
    first = go(root, entry='j1')
    next_jobs(root, 'build + verify fixes')
    return [first, go(root, entry='j2')]


def no_grant(root):
    paced(root)
    put_file(root, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='paint the hull')])
    return [go(root, entry='j1')]


STATES = {state.__name__: state for state in (
    no_coordinator, coordinator_itself, already_started, parked, paused, dropped_project, held_job, gpu_held,
    gpu_engine_go, sender_waits,
    share_spent, grant_names_another_job, clearance_left_with_next, clearance_left_count_only, last_one_cleared,
    coordinator_not_running, day_not_open, day_closed, used_up, used_up_current_started, no_grant)}


def masked(text):
    for stamp in CLOCKS:  # a park or pause stamp with its date first (when_text), then a bare clock
        text = text.replace(when_text(stamp, NOW), f'<clock {stamp}>').replace(sessions._clock(stamp), f'<clock {stamp}>')
    return text


def answers(tmp_path, capsys, state):
    """Each go call's exit and its own stdout; the setting's output before it dropped."""
    found = []
    real = sessions.run_go

    def recorded(*args, **kwargs):
        capsys.readouterr()
        code = real(*args, **kwargs)
        found.append({'code': code, 'out': masked(capsys.readouterr().out)})
        return code

    sessions_run_go = pytest.MonkeyPatch()
    sessions_run_go.setattr(sessions, 'run_go', recorded)
    try:
        codes = STATES[state](tmp_path)
    finally:
        sessions_run_go.undo()
    assert [item['code'] for item in found] == codes
    return found


@pytest.mark.parametrize('state', sorted(STATES))
def test_claude_go_answer_pinned(tmp_path, capsys, state):
    got = answers(tmp_path, capsys, state)
    if os.environ.get('GO_GOLDEN_WRITE'):
        pinned = json.loads(GOLDEN.read_text(encoding='utf-8')) if GOLDEN.is_file() else {}
        GOLDEN.write_text(json.dumps({**pinned, state: got}, indent=1, sort_keys=True) + '\n', encoding='utf-8')
    assert json.loads(GOLDEN.read_text(encoding='utf-8'))[state] == got


def test_golden_file_names_every_state():
    assert sorted(json.loads(GOLDEN.read_text(encoding='utf-8'))) == sorted(STATES)
