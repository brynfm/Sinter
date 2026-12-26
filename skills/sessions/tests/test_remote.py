"""Tests for `remote` (j631 T2, spec 2026-10-24 D1, D2, D7): the switch, the check, the no-mod hook and the typed-only
auto-off. While the user is away with Remote Control on the coordinator, no session freezes on a question dialog."""
import io
import json
import sqlite3
from datetime import timedelta

import pytest

import sessions
import sessions_coordination
import sessions_remote
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, cli, coordinated, coordinator_file, crew, me, project,
                     put_file, read_file, write_record)
from sessions_base import ACTIVE_MINUTES, _clock, DATABASE, Refusal, _stamp, State
from sessions_coordination import project_coordinator
from sessions_when import when_text  # j478 F4: a park or pause stamp's date when not today
from sessions_directory import find_caller

NOT_REMOTE = 'Not remote: ask in your window.\n'


@pytest.fixture
def crewed(tmp_path):
    crew(tmp_path)  # guns (SID_A, 100), ships (SID_B, 101), terrain (SID_C, 102): terrain holds the role here
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    for sid, note in ((SID_A, 'Guns.'), (SID_B, 'Ships.'), (SID_C, 'Terrain.')):
        put_file(tmp_path, sid, note)
    return tmp_path


def remote(root, action=None, sid=SID_C, pid=102, state_of=alive, **options):
    return sessions_remote.run_remote(root, me(root, sid=sid, pid=pid), NOW, action, state_of=state_of, **options)


def switch(root):
    return sessions_remote.read_remote(project(root))


def holder_gone(pid, start):
    return State.GONE if pid == 102 else State.RUNNING


def test_remote_on_and_off_are_the_coordinators_only(crewed, capsys):
    assert cli(crewed, 'remote', 'on', **me(crewed)) == 2
    assert "remote is the coordinator's" in capsys.readouterr().out
    assert switch(crewed).on is False
    assert remote(crewed, 'on') == 0
    assert capsys.readouterr().out == ('Remote on: questions from the sessions come to you; sessions.py remote lists '
                                       'them (remote.md).\n')
    assert (switch(crewed).on, switch(crewed).since, switch(crewed).by) == (True, '2026-10-06T20:00:00Z', SID_C)
    assert remote(crewed, 'on') == 0
    assert 'already on' in capsys.readouterr().out
    with pytest.raises(Refusal, match="remote is the coordinator's"):
        remote(crewed, 'off', sid=SID_A, pid=100)
    assert switch(crewed).on is True
    assert remote(crewed, 'off') == 0
    assert capsys.readouterr().out == 'Remote off: sessions ask in their own windows again.\n'
    assert switch(crewed).on is False
    assert remote(crewed, 'off') == 0
    assert 'already off' in capsys.readouterr().out


def test_check_is_in_force_only_while_the_coordinator_runs(crewed, capsys):
    remote(crewed, 'on')
    capsys.readouterr()
    assert remote(crewed, sid=SID_A, pid=100, check=True) == 0
    assert capsys.readouterr().out == sessions_remote.DENY_SESSION + '\n'
    assert remote(crewed, sid=SID_A, pid=100, check=True, state_of=holder_gone) == 1  # coordinator closed
    assert capsys.readouterr().out == NOT_REMOTE
    assert remote(crewed, check=True) == 1  # the coordinator itself
    assert capsys.readouterr().out == NOT_REMOTE
    remote(crewed, 'off')
    capsys.readouterr()
    assert remote(crewed, sid=SID_A, pid=100, check=True) == 1
    assert capsys.readouterr().out == NOT_REMOTE


def test_check_agent_prints_the_agent_text(crewed, capsys):
    remote(crewed, 'on')
    capsys.readouterr()
    assert remote(crewed, sid=SID_A, pid=100, check=True, agent=True) == 0
    assert capsys.readouterr().out == sessions_remote.DENY_AGENT + '\n'


def hook(root, text, env=None, state_of=alive):
    env = me(root, sid=SID_A, pid=100) if env is None else env
    return sessions_remote.run_remote(root, env, NOW, None, hook=text, state_of=state_of)


def denial(text):
    return json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                                              'permissionDecisionReason': text}}) + '\n'


def test_hook_denies_while_in_force_and_says_nothing_otherwise(crewed, capsys):
    stdin = json.dumps({'session_id': SID_A, 'hook_event_name': 'PreToolUse', 'tool_name': 'AskUserQuestion'})
    assert hook(crewed, stdin) == 0
    assert capsys.readouterr().out == ''
    remote(crewed, 'on')
    capsys.readouterr()
    assert hook(crewed, stdin) == 0
    assert capsys.readouterr().out == denial(sessions_remote.DENY_SESSION)
    assert hook(crewed, json.dumps({'session_id': SID_A, 'agent_id': 'a1b2'})) == 0
    assert capsys.readouterr().out == denial(sessions_remote.DENY_AGENT)
    assert hook(crewed, stdin, state_of=holder_gone) == 0
    assert capsys.readouterr().out == ''


@pytest.mark.parametrize('text', ['', 'not json', '{}', '[1]'])
def test_hook_on_bad_input_prints_nothing_and_exits_0(crewed, capsys, text):
    remote(crewed, 'on')
    capsys.readouterr()
    assert hook(crewed, text, env={'CLAUDE_CONFIG_DIR': str(crewed)}) == 0
    assert capsys.readouterr().out == ''


def test_hook_with_an_unreadable_store_prints_nothing_and_exits_0(crewed, capsys):
    remote(crewed, 'on')
    capsys.readouterr()
    (project(crewed) / '.claude' / 'session-roles' / 'sessions.db').write_bytes(b'not a database' * 100)
    assert hook(crewed, json.dumps({'session_id': SID_A})) == 0
    assert capsys.readouterr().out == ''
    assert cli(crewed, 'remote', '--check', **me(crewed)) == 1


def test_hook_without_claude_pid_judges_by_conversation(crewed, capsys):
    remote(crewed, 'on')
    capsys.readouterr()
    bare = {'CLAUDE_CONFIG_DIR': str(crewed)}
    assert hook(crewed, json.dumps({'session_id': SID_C}), env=bare) == 0
    assert capsys.readouterr().out == ''  # the coordinator's own dialog
    assert hook(crewed, json.dumps({'session_id': SID_A}), env=bare) == 0
    assert capsys.readouterr().out == denial(sessions_remote.DENY_SESSION)


def test_hook_without_claude_pid_never_denies_a_conversation_with_no_record(crewed, capsys):
    """Final review 4: just after the coordinator's /clear its new conversation has no record yet: cannot judge."""
    remote(crewed, 'on')
    capsys.readouterr()
    bare = {'CLAUDE_CONFIG_DIR': str(crewed)}
    assert hook(crewed, json.dumps({'session_id': SID_D}), env=bare) == 0
    assert capsys.readouterr().out == ''


# -- is_holder stays routing (j260 spec D2): a hook's env may lack CLAUDE_PID -------------------------------------

def holds(root, monkeypatch, sid, pid=None):
    """is_holder as the hook asks it: without CLAUDE_PID the folder is the working directory."""
    monkeypatch.chdir(project(root))
    env = {'CLAUDE_CONFIG_DIR': str(root), 'CLAUDE_CODE_SESSION_ID': sid}
    if pid is not None:
        env['CLAUDE_PID'] = str(pid)
    caller = find_caller(root, env)
    return sessions_remote.is_holder(caller, project_coordinator(caller.root), alive)


def chain(monkeypatch, state):
    monkeypatch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: state)


def test_is_holder_own_none_chain_true_is_true(crewed, monkeypatch):
    asked = []
    monkeypatch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: asked.append(pid) is None and pid == 102)
    assert holds(crewed, monkeypatch, SID_A) is True  # guns' conversation, but the hook runs in the holder's chain
    assert asked == [102]


def test_is_holder_own_none_chain_false_no_record_is_none(crewed, monkeypatch):
    chain(monkeypatch, False)
    assert holds(crewed, monkeypatch, SID_D) is None  # a /clear's new id has no record yet: never deny


def test_is_holder_own_none_chain_none_falls_to_conversation(crewed, monkeypatch):
    chain(monkeypatch, None)
    assert holds(crewed, monkeypatch, SID_A) is False
    assert holds(crewed, monkeypatch, SID_C) is True


def test_is_holder_other_record_is_false_chain_not_consulted(crewed, monkeypatch):
    def consulted(pid, caller):
        pytest.fail("CHAIN consulted although the caller's own record is known")
    monkeypatch.setattr(sessions_coordination, 'CHAIN', consulted)
    assert holds(crewed, monkeypatch, SID_A, pid=100) is False


def test_the_deny_says_an_at_pc_question_waits_for_the_users_return():
    assert '(an --at-pc one waits for the user at the PC)' in sessions_remote.DENY_SESSION


def test_the_deny_names_owner_only_items_and_drops_the_copied_list():
    """j377 N3: the owner-only list lives in the global rule; the deny names it, never copies it."""
    assert '(an owner-only item, or one needing the PC: add --at-pc)' in sessions_remote.DENY_SESSION
    assert 'a push, history, settings' not in sessions_remote.DENY_SESSION


def typed(minutes):
    """The mod's typed stamp `minutes` before NOW (negative = after NOW: mod and Python clocks differ)."""
    return _stamp(NOW - timedelta(minutes=minutes))


def hold(root, sid=SID_A, pid=100, **options):
    return remote(root, sid=sid, pid=pid, check=True, hold=True, **options)


HOLD_OPEN = 'The user typed here lately: ask in your window.\n'


def test_hold_opens_when_typed_lately_and_ignores_remote(crewed, capsys):
    """j377 R1 mod path: the dialog opens on a recent typed prompt even with remote on, and is held with it off."""
    remote(crewed, 'on')
    capsys.readouterr()
    assert hold(crewed, typed_at=typed(5)) == 1
    assert capsys.readouterr().out == HOLD_OPEN
    remote(crewed, 'off')
    capsys.readouterr()
    assert hold(crewed) == 0
    assert capsys.readouterr().out == sessions_remote.DENY_SESSION + '\n'


def test_hold_denies_an_old_or_absent_stamp(crewed, capsys):
    assert hold(crewed, typed_at=typed(15)) == 0
    assert capsys.readouterr().out == sessions_remote.DENY_SESSION + '\n'
    assert hold(crewed) == 0
    assert capsys.readouterr().out == sessions_remote.DENY_SESSION + '\n'


def test_hold_boundary_and_future_and_unreadable_stamps(crewed, capsys):
    assert hold(crewed, typed_at=typed(ACTIVE_MINUTES)) == 1  # exactly the window: still lately
    assert capsys.readouterr().out == HOLD_OPEN
    assert hold(crewed, typed_at=typed(-2)) == 1  # after NOW: the mod's clock ahead of Python's
    assert capsys.readouterr().out == HOLD_OPEN
    assert hold(crewed, typed_at='junk') == 0  # unreadable = absent
    assert capsys.readouterr().out == sessions_remote.DENY_SESSION + '\n'
    mod_form = (NOW - timedelta(minutes=5)).strftime('%Y-%m-%dT%H:%M:%S.000Z')  # toISOString(), as the mod sends it
    assert mod_form.endswith(':00.000Z')
    assert hold(crewed, typed_at=mod_form) == 1
    assert capsys.readouterr().out == HOLD_OPEN


def test_hold_never_holds_the_coordinator_holder(crewed, capsys):
    assert hold(crewed, sid=SID_C, pid=102) == 1
    assert capsys.readouterr().out == HOLD_OPEN


def test_hold_agent_prints_the_agent_text(crewed, capsys):
    assert hold(crewed, typed_at=typed(15), agent=True) == 0
    assert capsys.readouterr().out == sessions_remote.DENY_AGENT + '\n'


def test_hold_opens_with_no_coordinator_registered(tmp_path, capsys):
    """T6-m2: set up and coordinated, but no role file: nobody to hold for, the dialog opens."""
    crew(tmp_path)
    coordinated(tmp_path)
    assert hold(tmp_path, typed_at=typed(15)) == 1
    assert capsys.readouterr().out == HOLD_OPEN


def test_hold_opens_in_a_project_not_set_up_without_reading_the_coordinator(crewed, capsys, monkeypatch):
    """T6-m2: no agreement = not set up: opens before any coordinator lookup."""
    (project(crewed) / '.claude' / 'rules' / 'sessions.md').unlink()
    looked = []
    monkeypatch.setattr(sessions_remote, 'project_coordinator', lambda folder: looked.append(folder))
    assert hold(crewed, typed_at=typed(15)) == 1
    assert capsys.readouterr().out == HOLD_OPEN
    assert looked == []


def test_hold_opens_when_the_check_itself_fails(crewed, capsys, monkeypatch):
    """T6-m2: a check never blocks: an error inside the hold gate (here the process probe) opens the dialog, by an
    exit of its own (the mod notes it), never as "typed lately". One that passes at the second try changes nothing."""
    def broken(pid, start):
        raise OSError('process table unreadable')
    assert hold(crewed, typed_at=typed(15), state_of=broken) == 2
    assert capsys.readouterr().out == sessions_remote.HOLD_FAILED.format(error='process table unreadable') + '\n'
    real, tries = sessions_remote._hold_denial, []

    def once_broken(*args):
        tries.append(args)
        return broken(0, 0) if len(tries) == 1 else real(*args)
    monkeypatch.setattr(sessions_remote, '_hold_denial', once_broken)
    assert hold(crewed, typed_at=typed(15)) == 0 and len(tries) == 2
    assert capsys.readouterr().out == sessions_remote.DENY_SESSION + '\n'


def test_hold_flags_go_with_check(crewed):
    with pytest.raises(Refusal):
        remote(crewed, check=False, hold=True)
    with pytest.raises(Refusal):
        remote(crewed, check=True, typed_at=typed(1))
    with pytest.raises(Refusal):
        remote(crewed, check=False, typed_at=typed(1))


@pytest.mark.parametrize('extra', [['--hold'], ['--typed-at', '2026-10-06T19:55:00.000Z']])
def test_hook_with_hold_flags_is_refused_before_the_hook_runs(crewed, capsys, monkeypatch, extra):
    """T6-m1: --hook ignored --hold and --typed-at silently; refused at dispatch, never inside the hook branch. As a
    hook (main) the refusal is silent and exits 0: a hook never blocks by its own error."""
    stdin = json.dumps({'session_id': SID_A, 'hook_event_name': 'PreToolUse', 'tool_name': 'AskUserQuestion'})
    remote(crewed, 'on')
    capsys.readouterr()
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(stdin.encode())))
    assert sessions._main(['remote', '--hook', *extra], me(crewed), NOW) == 2
    assert capsys.readouterr().out == '--hook takes no --hold or --typed-at.\n'
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(stdin.encode())))
    assert sessions.main(['remote', '--hook', *extra], me(crewed), NOW) == 0
    assert capsys.readouterr().out == ''


def test_no_mod_hook_denies_through_the_real_switch(crewed, capsys):
    """j377 N1 (guard): without the mod the settings hook keeps today's rule, through the real switch."""
    stdin = json.dumps({'session_id': SID_A, 'hook_event_name': 'PreToolUse', 'tool_name': 'AskUserQuestion'})
    remote(crewed, 'on')
    capsys.readouterr()
    assert hook(crewed, stdin) == 0
    assert capsys.readouterr().out == denial(sessions_remote.DENY_SESSION)
    remote(crewed, 'off')
    capsys.readouterr()
    assert hook(crewed, stdin) == 0
    assert capsys.readouterr().out == ''


def test_on_or_off_with_hook_is_refused(crewed):
    with pytest.raises(Refusal, match='remote on|off takes no --check, --hook or --buzz.'):
        remote(crewed, 'on', hook='{}')


VS_CODE = ['claude.exe', '--output-format', 'stream-json', '--input-format', 'stream-json']  # the panel, measured


def spoke(root, sid, pid, typed=False, arguments=VS_CODE):
    return sessions.run_spoke(root, me(root, sid=sid, pid=pid), NOW, typed=typed, state_of=alive,
                              arguments_of=lambda _pid: arguments)


def test_a_typed_prompt_elsewhere_switches_remote_off(crewed, capsys):
    remote(crewed, 'on')
    capsys.readouterr()
    assert spoke(crewed, SID_A, 100, typed=True) == 0
    assert capsys.readouterr().out == 'Remote off: the user typed in this session.\n'
    assert switch(crewed).on is False


def test_a_typed_prompt_to_the_coordinator_leaves_it_on(crewed, capsys):
    remote(crewed, 'on')
    capsys.readouterr()
    assert spoke(crewed, SID_C, 102, typed=True) == 0
    assert capsys.readouterr().out == ''
    assert switch(crewed).on is True


def test_a_headless_run_never_switches_remote_off(crewed, capsys):
    write_record(crewed, 103, SID_B, kind='sdk-cli')
    remote(crewed, 'on')
    capsys.readouterr()
    assert spoke(crewed, SID_B, 103, typed=True) == 0
    assert capsys.readouterr().out == ''
    assert switch(crewed).on is True


@pytest.mark.parametrize('flag', ['-p', '--print'])
def test_a_print_run_a_session_started_never_switches_remote_off(crewed, capsys, flag):
    """Live check 2026-10-27: its record said `interactive` (the parent's environment); its arguments say -p."""
    remote(crewed, 'on')
    capsys.readouterr()
    assert spoke(crewed, SID_A, 100, typed=True, arguments=['claude', flag, '--no-session-persistence', 'ok']) == 0
    assert capsys.readouterr().out == ''
    assert switch(crewed).on is True


def test_a_typed_prompt_from_a_process_that_cannot_be_read_leaves_it_on(crewed, capsys):
    """Unknown: kept on. A wrong off leaves sessions frozen on dialogs while the user is away; a wrong on, a dialog
    posted to the board while they are here."""
    remote(crewed, 'on')
    capsys.readouterr()
    assert spoke(crewed, SID_A, 100, typed=True, arguments=None) == 0
    assert switch(crewed).on is True


def turn_asks(root, sid):
    return [item['why'] for item in read_file(root, sid=sid).get('asks', []) if item.get('turn')]


def test_an_untyped_prompt_leaves_it_on_and_keeps_turn_asks(crewed, capsys):
    sessions.run_asked(crewed, me(crewed), NOW, 'Which sight first?')
    remote(crewed, 'on')
    assert spoke(crewed, SID_A, 100) == 0
    assert switch(crewed).on is True
    assert turn_asks(crewed, SID_A) == ['Which sight first?']  # the phone has not seen it yet
    assert spoke(crewed, SID_A, 100, typed=True) == 0
    assert turn_asks(crewed, SID_A) == []  # typed: the prompt answers it, as before


def test_an_untyped_prompt_clears_turn_asks_when_not_remote(crewed):
    sessions.run_asked(crewed, me(crewed), NOW, 'Which sight first?')
    assert spoke(crewed, SID_A, 100) == 0
    assert turn_asks(crewed, SID_A) == []


def test_board_json_and_here_carry_remote(crewed, capsys):
    capsys.readouterr()
    assert sessions.run_board(crewed, me(crewed, sid=SID_C, pid=102), NOW, state_of=alive, as_json=True) == 0
    assert json.loads(capsys.readouterr().out)['remote'] is False
    remote(crewed, 'on')
    capsys.readouterr()
    assert sessions.run_board(crewed, me(crewed, sid=SID_C, pid=102), NOW, state_of=alive, as_json=True) == 0
    assert json.loads(capsys.readouterr().out)['remote'] is True
    assert sessions.run_here(crewed, me(crewed), NOW, state_of=alive, as_json=True) == 0
    assert json.loads(capsys.readouterr().out)['remote'] is True


def test_board_day_line_says_remote_on(crewed, capsys):
    capsys.readouterr()
    sessions.run_board(crewed, me(crewed, sid=SID_C, pid=102), NOW, state_of=alive)
    assert 'Remote: on.' not in capsys.readouterr().out
    remote(crewed, 'on')
    capsys.readouterr()
    sessions.run_board(crewed, me(crewed, sid=SID_C, pid=102), NOW, state_of=alive)
    day = next(line for line in capsys.readouterr().out.splitlines() if line.startswith('Day:'))
    assert day.endswith(' Remote: on.')


# -- the phone list and the buzz (j631 T4, spec D5, D6) --------------------------------------------------

DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
SIGHT = 'Which sight first?'


def start(task):
    return {'day': DAY['id'], 'task': task, 'at': '2026-10-06T14:00:00Z', 'by': 'adopted', 'grant': ''}


def open_day(root, **day):
    coordinator_file(root, SID_C, 102, START + 102, day={**DAY, **day})


def say(root, sid, pid, why, minutes=0, **options):
    """A session files an ask, `minutes` after NOW."""
    return sessions.run_ask(root, me(root, sid=sid, pid=pid), NOW + timedelta(minutes=minutes), None, why, None,
                            state_of=alive, **options)


def listed(root, capsys, sid=SID_A, pid=100):
    capsys.readouterr()
    assert remote(root, sid=sid, pid=pid) == 0
    return capsys.readouterr().out.splitlines()


def buzzed(root, capsys, minutes=0):
    capsys.readouterr()
    assert sessions_remote.run_remote(root, me(root, sid=SID_C, pid=102), NOW + timedelta(minutes=minutes), None,
                                      buzz=True, state_of=alive) == 0
    return capsys.readouterr().out.splitlines()


def test_phone_list_heads_with_day_working_and_count(crewed, capsys):
    assert listed(crewed, capsys) == ['Remote is off.', 'Day: none open.', 'Working: nobody.',
                                      'Waiting on you: 0 (0 questions, 0 at the PC).']
    remote(crewed, 'on')
    open_day(crewed)
    put_file(crewed, SID_A, 'Guns.', starts=[start('sights')])
    write_record(crewed, 100, SID_A, status='busy')
    write_record(crewed, 101, SID_B, status='busy')
    write_record(crewed, 102, SID_C, status='busy')  # the coordinator reading its own list is not "working"
    assert listed(crewed, capsys) == [
        'Day: normal day, 3 working at once, unlimited tasks; 1 of no limit started.', 'Working: guns, ships.',
        'Waiting on you: 0 (0 questions, 0 at the PC).']
    open_day(crewed, total=4)
    assert listed(crewed, capsys)[0] == 'Day: normal day, 3 working at once, at most 4 tasks; 1 of 4 started.'
    open_day(crewed, pausedUntil='2026-10-07T00:00:00Z', pauseReason='the user sleeps')
    assert listed(crewed, capsys)[0] == f'Day: Paused until {when_text("2026-10-07T00:00:00Z", NOW)} (the user sleeps).'


def test_phone_list_ranks_blocking_asks_first(crewed, capsys):
    remote(crewed, 'on')
    say(crewed, SID_B, 101, 'Paint it red?', minutes=0, detail='Red\nGrey')
    say(crewed, SID_A, 100, 'Zoom level?', minutes=1)
    cli(crewed, 'job', 'new', 'Sights', **me(crewed, sid=SID_A, pid=100))
    say(crewed, SID_A, 100, SIGHT, minutes=2)  # asked in its current job: it blocks that job
    assert listed(crewed, capsys)[2:] == ['Waiting on you: 3 (3 questions, 0 at the PC).', f'guns a3: {SIGHT}',  # d111 ids
                                          'ships a1: Paint it red?', '  Red', '  Grey', 'guns a2: Zoom level?']


def test_phone_list_shows_a_run_ask_with_its_command(crewed, capsys):
    remote(crewed, 'on')
    sessions.run_ask(crewed, me(crewed), NOW, 'git push origin main', 'Push the sights?', None, state_of=alive)
    assert listed(crewed, capsys)[3:] == ['At the PC:', 'guns a1 (run): Push the sights?: git push origin main']


def test_phone_list_puts_at_pc_asks_and_permission_prompts_last(crewed, capsys):
    remote(crewed, 'on')
    say(crewed, SID_A, 100, 'Playtest the recoil?', at_pc='')
    say(crewed, SID_B, 101, SIGHT, minutes=1)
    write_record(crewed, 100, SID_A, status='waiting', waitingFor='approve Bash')
    assert listed(crewed, capsys)[2:] == [
        'Waiting on you: 3 (1 question, 2 at the PC).', f'ships a2: {SIGHT}', 'At the PC:', 'guns a1: Playtest the recoil?',
        'guns: waiting for approve Bash.']


def test_phone_list_skips_an_answered_ask(crewed, capsys):
    remote(crewed, 'on')
    say(crewed, SID_A, 100, SIGHT)
    sessions.run_ask(crewed, me(crewed, sid=SID_C, pid=102), NOW, None, None, None, state_of=alive, for_session='guns',
                     answer='a1', text='B.')
    assert listed(crewed, capsys)[2:] == ['Waiting on you: 0 (0 questions, 0 at the PC).']


def test_phone_list_lines_fit_and_name_no_path(crewed, capsys):
    remote(crewed, 'on')
    say(crewed, SID_A, 100, 'Which of the many long sight options should guns build first? ' * 3,
        detail='\n'.join(f'Option {n}: ' + 'a very long description of the option ' * 5 for n in range(3)))
    sessions.run_ask(crewed, me(crewed, sid=SID_B, pid=101), NOW, 'git push origin main ' * 10, 'Push?', None,
                     state_of=alive)
    out = listed(crewed, capsys)
    assert len(out) > 5
    assert all(len(line) <= 120 for line in out)
    assert any(line.endswith('...') for line in out)
    text = '\n'.join(out)
    assert str(crewed) not in text and str(project(crewed)) not in text and 'sessions.db' not in text


def test_buzz_lists_only_new_questions_once(crewed, capsys):
    remote(crewed, 'on')
    say(crewed, SID_A, 100, SIGHT)
    say(crewed, SID_B, 101, 'Playtest the recoil?', minutes=1, at_pc='')
    assert buzzed(crewed, capsys) == ['2 new for you:', f'guns: {SIGHT}', 'ships: Playtest the recoil? (at the PC)',
                                      'Idle: every session waits on you.']
    assert buzzed(crewed, capsys) == []
    say(crewed, SID_A, 100, 'Zoom level?', minutes=2)
    assert buzzed(crewed, capsys) == ['1 new for you:', 'guns: Zoom level?']
    kept = sessions_remote.read_remote(project(crewed)).buzzed
    assert sorted(kept) == sorted([f'{SID_A}#1', f'{SID_A}#3', f'{SID_B}#2'])  # d111: ids count across the project
    sessions.run_ask(crewed, me(crewed), NOW, None, None, '3', state_of=alive)  # guns a3 done: pruned
    assert buzzed(crewed, capsys) == []
    assert sorted(sessions_remote.read_remote(project(crewed)).buzzed) == sorted([f'{SID_A}#1', f'{SID_B}#2'])


def test_buzz_says_day_done_once(crewed, capsys):
    remote(crewed, 'on')
    open_day(crewed, total=2)
    put_file(crewed, SID_A, 'Guns.', starts=[start('sights'), start('barrel')])
    assert buzzed(crewed, capsys) == ['Day done: 2 of 2 started.']
    assert buzzed(crewed, capsys) == []
    assert buzzed(crewed, capsys, minutes=24 * 60) == ['Day done: 2 of 2 started.']  # a new calendar day buzzes again


def test_buzz_says_idle_once_a_day(crewed, capsys):
    remote(crewed, 'on')
    assert buzzed(crewed, capsys) == []  # nobody busy, but nothing waits either
    write_record(crewed, 101, SID_B, status='busy')
    say(crewed, SID_A, 100, SIGHT)
    assert buzzed(crewed, capsys) == ['1 new for you:', f'guns: {SIGHT}']  # ships still works
    write_record(crewed, 101, SID_B, status='idle')
    assert buzzed(crewed, capsys) == ['Idle: every session waits on you.']
    assert buzzed(crewed, capsys) == []
    assert buzzed(crewed, capsys, minutes=24 * 60) == ['Idle: every session waits on you.']
    assert sessions_remote.read_remote(project(crewed)).idle_day != ''


def test_buzz_counts_a_permission_prompt_as_waiting(crewed, capsys):
    remote(crewed, 'on')
    write_record(crewed, 100, SID_A, status='waiting', waitingFor='approve Bash')
    assert buzzed(crewed, capsys) == ['Idle: every session waits on you.']


def test_buzz_is_the_coordinators_and_silent_when_off(crewed, capsys):
    say(crewed, SID_A, 100, SIGHT)
    assert buzzed(crewed, capsys) == []  # off
    assert remote(crewed, sid=SID_A, pid=100, buzz=True) == 0
    assert capsys.readouterr().out == ''
    assert sessions_remote.read_remote(project(crewed)).buzzed == ()
    remote(crewed, 'on')
    capsys.readouterr()
    with pytest.raises(Refusal, match="remote --buzz is the coordinator's"):
        remote(crewed, sid=SID_A, pid=100, buzz=True)


def test_buzz_marks_survive_a_new_process(crewed, capsys):
    remote(crewed, 'on')
    say(crewed, SID_A, 100, SIGHT)
    buzzed(crewed, capsys)
    again = sessions_remote.read_remote(project(crewed))  # read afresh from the database
    assert again.on is True and again.buzzed == (f'{SID_A}#1',) and again.idle_day != ''
    assert (again.since, again.by) == ('2026-10-06T20:00:00Z', SID_C)
    assert buzzed(crewed, capsys) == []


# -- automatic remote (j152): the coordinator mod switches it with the phone; an open dialog is marked ------------

ON_LINE = 'Remote on: questions from the sessions come to you; sessions.py remote lists them (remote.md).'
OFF_LINE = 'Remote off: sessions ask in their own windows again.'
DIALOGS_HEAD = 'Question dialogs open now (answer at the PC, or tell the session to close it):'


def dialog(root, sid, pid, question=SIGHT):
    return sessions.run_asked(root, me(root, sid=sid, pid=pid), NOW, question, dialog=True)


def test_a_manual_off_turns_off_an_on(crewed, capsys):
    remote(crewed, 'on')
    capsys.readouterr()
    assert remote(crewed, 'off') == 0
    assert capsys.readouterr().out.splitlines() == [OFF_LINE]
    assert switch(crewed).on is False


def test_remote_has_no_auto_flag(crewed, capsys):
    # j163: the mod calls `remote on` plain; the flag and its stored mark were dead
    with pytest.raises(SystemExit):
        cli(crewed, 'remote', 'on', '--auto', **me(crewed))
    assert 'unrecognized arguments: --auto' in capsys.readouterr().err
    assert not hasattr(sessions_remote.Remote(on=True), 'auto')


def test_an_older_database_holding_the_dropped_auto_field_still_reads(crewed):
    remote(crewed, 'on')
    with sqlite3.connect(project(crewed) / DATABASE) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = 'remote'").fetchone()
        conn.execute("UPDATE settings SET value = ? WHERE key = 'remote'",
                     (json.dumps({**json.loads(row[0]), 'auto': True}),))
    conn.close()
    assert (switch(crewed).on, switch(crewed).since, switch(crewed).by) == (True, '2026-10-06T20:00:00Z', SID_C)
    assert remote(crewed, 'off') == 0
    assert switch(crewed).on is False


def watch_write_lock(monkeypatch, root):
    """What another writer meets at each read of the remote setting: 'locked' (a write transaction is open) or 'wrote'."""
    read = sessions_remote.store.get_setting
    others: list[str] = []

    def get_setting(conn, key):
        if key == 'remote':
            other = sqlite3.connect(project(root) / DATABASE, timeout=0, isolation_level=None)
            try:
                other.execute('BEGIN IMMEDIATE')
                other.execute('ROLLBACK')
                others.append('wrote')
            except sqlite3.OperationalError:
                others.append('locked')
            finally:
                other.close()
        return read(conn, key)

    monkeypatch.setattr(sessions_remote.store, 'get_setting', get_setting)
    return others


def test_a_switch_reads_and_writes_in_one_write_transaction(crewed, monkeypatch):
    """M4: no other write lands between the switch's read and its write (the write lock is held while it reads)."""
    remote(crewed, 'off')  # the database made
    others = watch_write_lock(monkeypatch, crewed)
    assert remote(crewed, 'on') == 0
    assert others[-1] == 'locked'  # the read that decides the write
    assert switch(crewed).on is True


def test_the_typed_prompt_off_reads_and_writes_in_one_write_transaction(crewed, monkeypatch, capsys):
    """j163 m3: the off decides on a read made inside the write transaction, so a racing on is never written over."""
    remote(crewed, 'on')
    capsys.readouterr()
    others = watch_write_lock(monkeypatch, crewed)
    assert spoke(crewed, SID_A, 100, typed=True) == 0
    assert others[-1] == 'locked'
    assert capsys.readouterr().out == 'Remote off: the user typed in this session.\n'
    assert switch(crewed).on is False


def test_a_switch_that_changes_nothing_opens_no_write_transaction(crewed, monkeypatch, capsys):
    """j163 m5: read first; the write transaction only when the switch changes. (A project with no database refuses
    first: the coordinator is recorded in the database, so `off` there creates none either.)"""
    def no_write(project_root):
        raise AssertionError('a write transaction was opened')

    real = sessions_remote._writing
    monkeypatch.setattr(sessions_remote, '_writing', no_write)
    assert remote(crewed, 'off') == 0
    assert 'already off' in capsys.readouterr().out
    monkeypatch.setattr(sessions_remote, '_writing', real)  # never undo(): it drops conftest's seams (CHAIN) too
    remote(crewed, 'on')
    capsys.readouterr()
    monkeypatch.setattr(sessions_remote, '_writing', no_write)
    assert remote(crewed, 'on') == 0
    assert 'already on' in capsys.readouterr().out
    assert switch(crewed).on is True


def test_remote_on_lists_the_running_sessions_open_dialogs(crewed, capsys):
    dialog(crewed, SID_A, 100)
    dialog(crewed, SID_B, 101, 'Paint it red?')
    sessions.run_asked(crewed, me(crewed, sid=SID_B, pid=101), NOW, 'Zoom level?')  # a turn's question: no dialog
    capsys.readouterr()
    ships_closed = lambda pid, start: State.GONE if pid == 101 else State.RUNNING  # noqa: E731
    assert remote(crewed, 'on', state_of=ships_closed) == 0
    assert capsys.readouterr().out.splitlines() == [ON_LINE, DIALOGS_HEAD, f'  guns: {SIGHT}']


def test_remote_on_with_no_open_dialog_lists_none(crewed, capsys):
    sessions.run_asked(crewed, me(crewed), NOW, 'Zoom level?')
    capsys.readouterr()
    assert remote(crewed, 'on') == 0
    assert capsys.readouterr().out.splitlines() == [ON_LINE]


def test_phone_list_and_buzz_mark_an_open_dialog(crewed, capsys):
    remote(crewed, 'on')
    dialog(crewed, SID_A, 100)
    assert listed(crewed, capsys)[3:] == ['At the PC:', f'guns a1 (dialog open: answer at the PC): {SIGHT}']
    assert buzzed(crewed, capsys)[:2] == ['1 new for you:', f'guns (dialog open: answer at the PC): {SIGHT}']


def test_board_marks_an_open_dialog(crewed, capsys):
    dialog(crewed, SID_A, 100)
    capsys.readouterr()
    sessions.run_board(crewed, me(crewed, sid=SID_C, pid=102), NOW, state_of=alive)
    assert f'  asks you (dialog open: answer at the PC): {SIGHT}' in capsys.readouterr().out.splitlines()
    sessions.run_board(crewed, me(crewed, sid=SID_C, pid=102), NOW, state_of=alive, as_json=True)
    board = json.loads(capsys.readouterr().out)
    guns = next(item for item in board['sessions'] if item['id'] == SID_A)
    assert [(item['why'], item['dialog']) for item in guns['asks']] == [(SIGHT, True)]
