"""`reach` (spec 2026-10-17 D5): may a model's message to a session go? The coordinator mod's session.send hook asks it
before every send and files the message in the session's queue when it may not."""
import json
import os
import subprocess
import sys
from datetime import timedelta

import pytest

import sessions
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, cli, coordinated, coordinator_file, crew, jsonl,
                     me, model_request, project, put_file, request, title, wait_on, write_record, write_transcript)
from sessions import State

PIPE = r'\\.\pipe\claude-ships'


def ago(minutes):
    return NOW - timedelta(minutes=minutes)


def idle_for(root, sid, name, minutes, context=150_000):
    """The session's last model request was `minutes` ago."""
    write_transcript(root, sid, jsonl(title(sid, name), model_request(ago(minutes), context, sid)))


OPEN_DAY = {'id': '2026-10-06T08:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}


def paced(root, day=OPEN_DAY):
    """guns (process 100), ships (101) and terrain (102, the coordinator, a day open) running; ships idle two hours
    on a big prompt (cold), guns and terrain warm."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, day=day)
    idle_for(root, SID_B, 'ships', 120)
    idle_for(root, SID_A, 'guns', 5)
    idle_for(root, SID_C, 'terrain', 300)  # cold, but the coordinator's


def verdict(root, to, capsys, sid=SID_A, pid=100):
    """What `reach --to` says, as the session `sid` (process `pid`) asks it."""
    capsys.readouterr()
    assert sessions.run_reach(root, me(root, sid=sid, pid=pid), NOW, to, as_json=True, state_of=alive) == 0
    return json.loads(capsys.readouterr().out)


ADDRESS_B = 'acme-65'  # process 101, as write_record names it


def test_a_cold_session_is_not_reached_and_the_verdict_says_how_cold(tmp_path, capsys):
    paced(tmp_path)
    assert verdict(tmp_path, ADDRESS_B, capsys) == {
        'allow': False, 'id': SID_B, 'name': 'ships', 'cold': True, 'idleMinutes': 120, 'context': 150_000,
        'why': 'cold', 'handBack': False, 'sendTo': ADDRESS_B}


def test_the_verdict_names_the_address_to_send_to_whatever_the_session_was_asked_by(tmp_path, capsys):
    # j312: after a restart every address changes; the coordinator knows a session by its id, and SendMessage needs
    # the address of the moment.
    paced(tmp_path)
    assert verdict(tmp_path, SID_B[:8], capsys)['sendTo'] == ADDRESS_B
    assert verdict(tmp_path, 'nobody-00', capsys)['sendTo'] is None


def test_a_shared_address_sends_to_the_sessions_own_pipe(tmp_path, capsys):
    # As `all` says (test_listing): a bare send to a shared address is refused; the pipe reaches the session alone.
    paced(tmp_path)
    write_record(tmp_path, 101, SID_B, name='acme-57', messagingSocketPath=PIPE)
    write_record(tmp_path, 100, SID_A, name='acme-57', messagingSocketPath=r'\\.\pipe\claude-guns')
    assert verdict(tmp_path, SID_B[:8], capsys)['sendTo'] == f'uds:{PIPE}'
    write_record(tmp_path, 101, SID_B, name='acme-57')  # no pipe in its record: nothing to send to
    assert verdict(tmp_path, SID_B[:8], capsys)['sendTo'] is None


def test_an_address_a_session_of_another_project_shares_sends_to_the_pipe(tmp_path, capsys):
    # j620 (2026-10-24): Acme' and data-app's coordinators both named `coordinator` (coordinator.md
    # asks for it); reach counted this project's sessions only, gave the bare name, and SendMessage refused it (or a
    # session picked the other project's coordinator from ListAgents).
    paced(tmp_path)
    write_record(tmp_path, 102, SID_C, name='coordinator', messagingSocketPath=r'\\.\pipe\claude-terrain')
    other = tmp_path / 'data-app'
    other.mkdir()
    write_record(tmp_path, 103, SID_D, name='coordinator', cwd=str(other), messagingSocketPath=r'\\.\pipe\claude-gui')
    assert verdict(tmp_path, SID_C[:8], capsys)['sendTo'] == r'uds:\\.\pipe\claude-terrain'
    assert verdict(tmp_path, 'coordinator', capsys)['id'] == SID_C  # the other project's is not this one's to find


def test_a_warm_session_is_reached(tmp_path, capsys):
    paced(tmp_path)
    idle_for(tmp_path, SID_B, 'ships', 54)
    got = verdict(tmp_path, ADDRESS_B, capsys)
    assert (got['allow'], got['cold'], got['idleMinutes'], got['why']) == (True, False, 54, 'warm')


def test_a_busy_session_and_a_small_one_are_warm_whatever_their_last_request(tmp_path, capsys):
    paced(tmp_path)
    write_record(tmp_path, 101, SID_B, status='busy')
    assert verdict(tmp_path, ADDRESS_B, capsys)['why'] == 'warm'
    write_record(tmp_path, 101, SID_B)
    idle_for(tmp_path, SID_B, 'ships', 120, context=49_999)
    assert verdict(tmp_path, ADDRESS_B, capsys)['allow'] is True


def test_no_coordinator_means_every_message_goes(tmp_path, capsys):
    crew(tmp_path)
    idle_for(tmp_path, SID_B, 'ships', 120)
    got = verdict(tmp_path, ADDRESS_B, capsys)
    assert (got['allow'], got['why'], got['cold']) == (True, 'no coordinator', True)
    coordinated(tmp_path)  # the agreement's section, but no session took the role
    assert verdict(tmp_path, ADDRESS_B, capsys)['why'] == 'no coordinator'


def test_an_address_nobody_runs_is_for_the_engine_to_judge(tmp_path, capsys):
    paced(tmp_path)
    # The last two: a pipe nobody has, and seven characters of an id (an id start is eight or more).
    for to in ('agent-a1b2c3', 'closed-session-12', r'uds:\\.\pipe\nobody', 'fe81d7a', ''):
        assert verdict(tmp_path, to, capsys) == {
            'allow': True, 'id': None, 'name': None, 'cold': False, 'idleMinutes': None, 'context': None,
            'why': 'not a running session', 'handBack': False, 'sendTo': None}


def test_a_session_name_finds_the_session_and_its_address_but_the_engine_judges_the_send(tmp_path, capsys):
    # j313: the coordinator asked `reach --to bots` for bots' address and heard "not a running session". A name finds
    # the one running session of that name, last (after address, pipe and id start), with any case. The mod's send
    # hook asks reach too, and a SendMessage to a name may mean an in-process agent of that name, which the engine
    # prefers: so a name always answers allow, and the engine judges it as before.
    paced(tmp_path)
    for to in ('ships', 'Ships'):
        got = verdict(tmp_path, to, capsys)
        assert (got['allow'], got['id'], got['cold'], got['why'], got['sendTo']) == (
            True, SID_B, True, 'a session name, not an address', ADDRESS_B)
    capsys.readouterr()
    assert sessions.run_reach(tmp_path, me(tmp_path), NOW, 'ships', state_of=alive) == 0
    assert capsys.readouterr().out == ('allow: a session name, not an address '
                                       '(ships, idle 120 min, 150k context, send to acme-65)\n')


def test_a_name_two_running_sessions_share_finds_neither(tmp_path, capsys):
    paced(tmp_path)
    idle_for(tmp_path, SID_A, 'ships', 5)  # guns renamed itself ships
    got = verdict(tmp_path, 'ships', capsys)
    assert (got['allow'], got['id'], got['why']) == (True, None, 'ambiguous')


def test_the_coordinator_may_message_a_cold_session_and_anyone_may_message_the_coordinator(tmp_path, capsys):
    paced(tmp_path)
    got = verdict(tmp_path, ADDRESS_B, capsys, sid=SID_C, pid=102)
    assert (got['allow'], got['why'], got['cold']) == (True, 'coordinator', True)
    got = verdict(tmp_path, 'acme-66', capsys)
    assert (got['allow'], got['why'], got['cold'], got['name']) == (True, 'coordinator', True, 'terrain')


def test_the_verdict_says_when_the_message_hands_back_a_request_the_receiver_gave_the_sender(tmp_path, capsys):
    # Review M5: ships handed guns a request; guns' message to ships, cold, is its answer: filed as a follow-up.
    paced(tmp_path)
    assert verdict(tmp_path, ADDRESS_B, capsys)['handBack'] is False
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_C, 'terrain')])  # not ships' request
    assert verdict(tmp_path, ADDRESS_B, capsys)['handBack'] is False
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_C, 'terrain'), request(SID_B, 'ships')])
    got = verdict(tmp_path, ADDRESS_B, capsys)
    assert (got['allow'], got['why'], got['handBack']) == (False, 'cold', True)


def test_an_item_the_receiver_queued_for_the_sender_is_a_hand_back_until_it_is_finished(tmp_path, capsys):
    paced(tmp_path)
    assert sessions.run_queue(tmp_path, me(tmp_path, sid=SID_B, pid=101), NOW, 'guns', job='Sights',
                              state_of=alive, work=True) == 0  # ships queues work for guns
    assert verdict(tmp_path, ADDRESS_B, capsys)['handBack'] is True
    number = sessions.load_coordinator(project(tmp_path)).data['queue'][SID_A]['items'][0]['id']
    put_file(tmp_path, SID_A, 'Weapons.', queueDone=[number])
    assert verdict(tmp_path, ADDRESS_B, capsys)['handBack'] is False


def test_the_work_is_the_receivers_still_after_it_ran_clear(tmp_path, capsys):
    paced(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships')])
    put_file(tmp_path, SID_B, 'Craft.', pid=101, procStart=str(START + 101))
    write_record(tmp_path, 101, SID_D)  # ships ran /clear: conversation D, its file still under B
    idle_for(tmp_path, SID_D, 'ships', 120)
    got = verdict(tmp_path, ADDRESS_B, capsys)
    assert (got['id'], got['handBack']) == (SID_D, True)


@pytest.mark.parametrize('day', [None, {**OPEN_DAY, 'closed': '2026-10-06T19:00:00Z'}], ids=['none', 'closed'])
def test_a_cold_session_is_reached_when_no_day_is_open_for_nothing_would_wake_it(tmp_path, capsys, day):
    paced(tmp_path, day=day)
    got = verdict(tmp_path, ADDRESS_B, capsys)
    assert (got['allow'], got['why'], got['cold']) == (True, 'no day open', True)


def test_a_cold_session_is_reached_when_the_coordinators_process_has_ended(tmp_path, capsys):
    paced(tmp_path)
    capsys.readouterr()
    sessions.run_reach(tmp_path, me(tmp_path), NOW, ADDRESS_B, as_json=True,
                       state_of=lambda p, start: State.GONE if p == 102 else State.RUNNING)
    got = json.loads(capsys.readouterr().out)
    assert (got['allow'], got['why'], got['cold']) == (True, 'coordinator not running', True)


def test_a_cold_session_waiting_on_the_sender_is_reached(tmp_path, capsys):
    paced(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='the guns'))
    got = verdict(tmp_path, ADDRESS_B, capsys)
    assert (got['allow'], got['why'], got['cold']) == (True, 'waits on you', True)
    got = verdict(tmp_path, ADDRESS_B, capsys, sid=SID_C, pid=102)  # someone else's message is not the answer
    assert got['why'] == 'coordinator'
    write_record(tmp_path, 103, SID_D)
    idle_for(tmp_path, SID_D, 'UI', 5)
    assert verdict(tmp_path, ADDRESS_B, capsys, sid=SID_D, pid=103)['allow'] is False


def test_a_cold_session_waiting_on_the_sender_through_another_is_reached_and_a_clear_changes_nothing(tmp_path, capsys):
    paced(tmp_path)
    write_record(tmp_path, 103, SID_D)
    idle_for(tmp_path, SID_D, 'UI', 5)
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_D, 'UI', job='a panel'))
    put_file(tmp_path, SID_D, 'UI.', waiting=wait_on(SID_A, 'guns', job='the guns'))
    assert verdict(tmp_path, ADDRESS_B, capsys)['why'] == 'waits on you'
    # guns ran /clear: it is conversation E now, its file still under A; ships' wait on A still finds it
    clear = '3b0c9a4e-7a51-4d52-9d59-0e9d7b62b111'
    put_file(tmp_path, SID_A, 'Weapons.', pid=100, procStart=str(START + 100))
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='the guns'))
    write_record(tmp_path, 100, clear)
    assert verdict(tmp_path, ADDRESS_B, capsys, sid=clear, pid=100)['why'] == 'waits on you'


def test_a_session_is_found_by_address_without_regard_to_case_by_pipe_and_by_the_start_of_its_id(tmp_path, capsys):
    paced(tmp_path)
    write_record(tmp_path, 101, SID_B, messagingSocketPath=PIPE)
    for to in (ADDRESS_B, ADDRESS_B.upper(), 'Acme-65', f'uds:{PIPE}', f'UDS:{PIPE.upper()}', SID_B,
               SID_B[:8], SID_B[:8].upper(), SID_B[:20]):
        got = verdict(tmp_path, f' {to} ', capsys)
        assert (got['id'], got['allow']) == (SID_B, False), to


def test_two_sessions_sharing_an_address_are_not_told_apart_unless_by_pipe(tmp_path, capsys):
    paced(tmp_path)
    write_record(tmp_path, 101, SID_B, name='shared-1a', messagingSocketPath=PIPE)
    write_record(tmp_path, 103, SID_D, name='shared-1a', messagingSocketPath=r'\\.\pipe\claude-ui')
    idle_for(tmp_path, SID_D, 'UI', 5)
    got = verdict(tmp_path, 'shared-1a', capsys)
    assert (got['allow'], got['id'], got['why']) == (True, None, 'ambiguous')
    assert verdict(tmp_path, f'uds:{PIPE}', capsys)['id'] == SID_B
    assert verdict(tmp_path, r'uds:\\.\pipe\claude-ui', capsys)['why'] == 'warm'


def test_an_id_start_shared_by_two_sessions_addresses_neither(tmp_path, capsys):
    paced(tmp_path)
    twin = SID_B[:12] + '-0000-4000-8000-000000000000'
    write_record(tmp_path, 103, twin)
    got = verdict(tmp_path, SID_B[:10], capsys)
    assert (got['allow'], got['why']) == (True, 'ambiguous')
    assert verdict(tmp_path, SID_B, capsys)['id'] == SID_B


def test_a_message_to_oneself_goes(tmp_path, capsys):
    paced(tmp_path)
    idle_for(tmp_path, SID_B, 'ships', 120)
    got = verdict(tmp_path, ADDRESS_B, capsys, sid=SID_B, pid=101)
    assert (got['allow'], got['why']) == (True, 'yourself')


def test_a_session_that_ran_clear_is_still_itself(tmp_path, capsys):
    paced(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', pid=101, procStart=str(START + 101))
    write_record(tmp_path, 101, SID_D)  # ships ran /clear: conversation D, its file still under B
    idle_for(tmp_path, SID_D, 'ships', 120)
    assert verdict(tmp_path, ADDRESS_B, capsys, sid=SID_D, pid=101)['why'] == 'yourself'


def test_a_session_whose_process_has_ended_is_not_running(tmp_path, capsys):
    paced(tmp_path)
    capsys.readouterr()
    sessions.run_reach(tmp_path, me(tmp_path), NOW, ADDRESS_B, as_json=True,
                       state_of=lambda p, start: State.GONE if p == 101 else State.RUNNING)
    assert json.loads(capsys.readouterr().out)['why'] == 'not a running session'


def test_reach_writes_nothing(tmp_path, capsys):
    paced(tmp_path)
    database = project(tmp_path) / '.claude' / 'session-roles' / 'sessions.db'
    before = database.read_bytes()
    verdict(tmp_path, ADDRESS_B, capsys)
    verdict(tmp_path, 'nobody-00', capsys)
    assert database.read_bytes() == before


def test_without_json_it_prints_one_line(tmp_path, capsys):
    paced(tmp_path)
    capsys.readouterr()
    assert sessions.run_reach(tmp_path, me(tmp_path), NOW, ADDRESS_B, state_of=alive) == 0
    assert capsys.readouterr().out == 'deny: cold (ships, idle 120 min, 150k context, send to acme-65)\n'
    assert sessions.run_reach(tmp_path, me(tmp_path), NOW, 'nobody-00', state_of=alive) == 0
    assert capsys.readouterr().out == 'allow: not a running session\n'


def test_a_caller_the_records_do_not_show_cannot_be_judged_so_its_message_goes(tmp_path, capsys):
    # Without its record the coordinator could not be told from a peer, and its Go and grants would be filed, not sent.
    paced(tmp_path)
    capsys.readouterr()
    for env in ({'CLAUDE_CONFIG_DIR': str(tmp_path), 'CLAUDE_CODE_SESSION_ID': SID_A},  # no process id
                me(tmp_path, sid=SID_A, pid=999)):  # a process no record shows
        assert sessions.run_reach(tmp_path, env, NOW, ADDRESS_B, as_json=True, state_of=alive) == 0
        got = json.loads(capsys.readouterr().out)
        assert (got['allow'], got['why'], got['cold']) == (True, 'caller not found', True)


def test_the_command_line_takes_to_and_json(tmp_path, capsys):
    coordinated(tmp_path)
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])  # a second live process
    holder = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])  # and the coordinator's
    try:
        for pid, sid, name in ((os.getpid(), SID_A, 'guns-1a'), (child.pid, SID_B, 'ships-1a'),
                               (holder.pid, SID_C, 'terrain-1a')):
            write_record(tmp_path, pid, sid, procStart=str(sessions.process_creation_time(pid)), name=name)
        coordinator_file(tmp_path, SID_C, holder.pid, sessions.process_creation_time(holder.pid), day=OPEN_DAY)
        idle_for(tmp_path, SID_B, 'ships', 120)
        asking = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': str(os.getpid())}
        assert cli(tmp_path, 'reach', '--to', 'ships-1a', '--json', **asking) == 0
        got = json.loads(capsys.readouterr().out)
        assert (got['allow'], got['id'], got['why']) == (False, SID_B, 'cold')
        assert cli(tmp_path, 'reach', '--to', 'ships-1a', **asking) == 0
        assert capsys.readouterr().out == 'deny: cold (ships, idle 120 min, 150k context, send to ships-1a)\n'
        with pytest.raises(SystemExit) as stopped:
            cli(tmp_path, 'reach', **asking)  # --to is required
        assert stopped.value.code == 2
    finally:
        for process in (child, holder):
            process.kill()
            process.wait()


def test_outside_a_session_it_fails_as_json_for_the_hook_to_read_as_no_answer(tmp_path, capsys):
    paced(tmp_path)
    capsys.readouterr()
    assert cli(tmp_path, 'reach', '--to', ADDRESS_B, '--json') == 2
    assert 'error' in json.loads(capsys.readouterr().out)


def test_the_mods_dash_leading_values_parse_whole_after_an_equals_sign(capsys):
    # The mod sends --to=<address> and --job=<first line>: bare, a value like `---` or `-v2` is an option to argparse.
    parser = sessions.build_parser()
    assert parser.parse_args(['reach', '--to=-ships', '--json']).to == '-ships'
    for line in ('---', '-v2', '-v2 fix', '--text-file'):
        assert parser.parse_args(['queue', SID_B, f'--job={line}', '--text-file', '-']).job == line
    with pytest.raises(SystemExit):
        parser.parse_args(['queue', SID_B, '--job', '---'])
