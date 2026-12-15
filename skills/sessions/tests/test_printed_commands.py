"""Printed commands name a session by its id key or a bare name, a job by its handle: never a session name or job
title as free text (spec G4). A session titled `$(calc)` or `x" & calc & "` must never sit inside a command Sinter
prints. Config root and project are tmp."""
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import sessions
import sessions_base
import sessions_coordination
import sessions_nesting
import sessions_notes
import sessions_open
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, crew, jsonl, me,
                     project, put_file, title, write_record, write_transcript)
from test_board import board, holding_setting
from test_check import checked_session
from test_ask_for import ask
from test_ask_remote import DAY, GRANT, PIPE, QUESTION, STARTS, ask as own_ask, relay, switch
from test_fold import new_job, own_job
from test_for_owner import GUNS, TERRAIN, closed_owner, drop, job, made, notices, scene
from test_merge_apply import apply as merge_apply, refuse_audio, two_files
from test_merge_plan import NOTE, board as merge_board
from test_merge_suggest import (database as suggest_database, done as suggest_done, handovers,
                                lines as suggestion_lines, session as suggest_session, sid_of)
from test_park import REASON, name_ships, park, setting as park_setting
from test_printed_command_sources import COMMAND_START, LINE_START, unquoted
from test_plan_advance import advance, plan, role, send, setting as plan_setting
from test_notes_commands import TERRAIN, crewed, notes, put_note  # noqa: F401 (crewed: fixture)
from test_open import board_folder, brief, opening, Runner
from test_queue import queue
from test_recover_prompt_text import TWIN, fragments
from test_spaces import GAME, registered
from test_transcript_gone import LOST_IDS, SID_E, STATUS, recover, setting

LEFT_QUOTE, RIGHT_QUOTE = chr(0x2018), chr(0x2019)  # PowerShell reads both as a single quote
NEWLINE = chr(10)
TITLES = ['x" & calc & "', '$(calc)', '`calc`', 'calc' + NEWLINE + '$(calc)', f'x{LEFT_QUOTE}; calc; {RIGHT_QUOTE}',
          "it's $(calc)"]
JOB_TITLES = ['x" & calc & "', '$(calc) lights', '`calc` lamps', f'x{LEFT_QUOTE}; calc; {RIGHT_QUOTE}']
SPAN_END = re.compile(r'`|\. |; |, | \(|\)|\.$')  # a command ends where its sentence goes on, outside quotes


def command_lines(text):
    """Every line holding a command form or a name flag (the source guard's); a bare verb alone (`Day: open since`) is
    prose. Spans (`command_spans`) start at verbs too."""
    return [line for line in text.splitlines() if LINE_START.search(line)]


def command_spans(text):
    """Each command in `text`: from a command start to where its sentence goes on (prose around it left out); a
    break mark inside a quoted argument is the argument's."""
    for line in text.splitlines():
        for start in COMMAND_START.finditer(line):
            rest = line[start.end():]
            end = SPAN_END.search(unquoted(rest))
            yield start.group() + rest[:end.start() if end else len(rest)]


def command_part(line, start='sessions.py'):
    """The line from its last `start` on: the command, prose before it left out."""
    return line[line.rindex(start):]


def assert_clean(parts, name):
    for piece in fragments(name):
        assert not [part for part in parts if piece in part], (piece, parts)


def test_a_span_runs_through_a_quoted_argument():
    """A break mark inside a quoted argument is the argument's text, never the command's end."""
    spans = list(command_spans('Then sessions.py queue ab12cd34 --note "a, b. c" first.'))
    assert spans[0] == 'sessions.py queue ab12cd34 --note "a, b. c" first', spans


def test_a_span_starts_at_a_name_flag_or_a_session_verb():
    """Printed text: a name flag or a session verb starts a command span; a bare verb alone never makes a command line."""
    assert [span for span in command_spans('guns: idle 9 d: in pm: merge --from $(calc)') if '$(calc' in span]
    assert [span for span in command_spans('then `resume $(calc)` there') if '$(calc' in span]
    assert command_lines('Day: open since 11:00 ($(calc): cleared)') == []
    assert command_lines('in pm: merge --from $(calc)') == ['in pm: merge --from $(calc)']


# -- check (whole lines) ---------------------------------------------------------------------------------------------

def check_output(root, monkeypatch, capsys, names):
    folder, env = checked_session(root, monkeypatch)
    for session_id, name in names.items():
        put_file(root, session_id, 'Lost.', folder=folder, name=name)
    capsys.readouterr()
    assert sessions.run_check(root, env) == 1
    return capsys.readouterr().out, env


@pytest.mark.parametrize('name', TITLES)
def test_check_names_a_lost_session_by_its_key_on_every_command_line(tmp_path, monkeypatch, capsys, name):
    out, env = check_output(tmp_path, monkeypatch, capsys, {SID_E: name})
    commands = command_lines(out)
    assert any(f'sessions.py recover-prompt {SID_E[:8]};' in line for line in commands)
    assert any(f'sessions.py forget {SID_E[:8]} ' in line for line in commands)
    assert_clean(commands, name)
    assert f'"{" ".join(name.split())}" ({SID_E[:8]})' in out  # the name stays, quoted prose on its own line
    capsys.readouterr()
    assert sessions.run_recover_prompt(tmp_path, env, datetime.now(timezone.utc), SID_E[:8]) == 0
    assert f'({SID_E[:8]}): its transcript is gone' in capsys.readouterr().out


def test_check_carries_the_longer_key_when_another_id_shares_the_8(tmp_path, monkeypatch, capsys):
    out, _ = check_output(tmp_path, monkeypatch, capsys, {SID_E: 'weapons', TWIN: 'twin'})
    assert f'sessions.py recover-prompt {SID_E[:13]};' in out and f'sessions.py recover-prompt {TWIN[:13]};' in out


def test_check_summary_names_sessions_in_prose_and_its_commands_by_placeholder(tmp_path, monkeypatch, capsys):
    names = dict(zip(LOST_IDS.values(), TITLES))
    out, _ = check_output(tmp_path, monkeypatch, capsys, names)
    commands = command_lines(out)
    assert any('sessions.py recover-prompt <id>;' in line for line in commands)
    for name in TITLES:
        assert_clean(commands, name)


# -- recover-prompt head (T3-M1) -------------------------------------------------------------------------------------

# Covered in test_recover_prompt_text: the head starts with the quoted name.


def test_check_summary_keys_are_the_longer_ones_when_ids_share_the_8(tmp_path, monkeypatch, capsys):
    twins = {lost[:8] + '-ffff' + lost[13:]: f'twin{index}' for index, lost in enumerate(LOST_IDS.values())}
    out, _ = check_output(tmp_path, monkeypatch, capsys, {**dict(zip(LOST_IDS.values(), TITLES)), **twins})
    summary = next(line for line in out.splitlines() if 'lost their transcript' in line)
    keys = re.findall(r'\(([0-9a-f-]{8,})\)', summary)  # each lost id shares its first 8 with a twin
    assert keys and all(len(key) == 13 for key in keys), summary

# -- setup / register (whole lines) ----------------------------------------------------------------------------------

@pytest.mark.parametrize('name', TITLES)
def test_register_space_hint_keeps_a_name_out_of_its_command(tmp_path, capsys, name):
    lines = registered(tmp_path, capsys, name, [GAME])
    commands = command_lines('\n'.join(lines))
    assert commands and all('sessions.py space move <its name> <space>' in line for line in commands)
    assert_clean(commands, name)


def test_register_space_hint_carries_a_bare_name(tmp_path, capsys):
    assert registered(tmp_path, capsys, 'rifles', [GAME])[-2:] == [
        'No space lists "rifles".', "With the user's OK: sessions.py space move rifles <space>"]


# -- board text (whole lines) ----------------------------------------------------------------------------------------

@pytest.mark.parametrize('name', TITLES)
def test_board_unstarted_line_forgets_by_its_whole_id(name):
    row = sessions_nesting.Unstarted(SID_E, name, None, '2026-10-06T15:00:00Z')
    lines = sessions_nesting.unstarted_lines(row)
    commands = command_lines('\n'.join(lines))
    assert commands == [f'  sessions.py forget {SID_E} clears it']  # no pool here: the whole id
    assert_clean(commands, name)


@pytest.mark.parametrize('name', TITLES)
def test_board_holding_line_grants_by_key(tmp_path, name):
    holding_setting(tmp_path)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, name)))
    put_file(tmp_path, SID_A, 'Weapons.', name=name)
    text = board(tmp_path, sid=SID_C, pid=102, brief=True)
    assert f'holding a place; this frees it:\n  grant {SID_A[:8]} --count 0\n' in text + '\n'
    assert_clean(command_lines(text), name)  # whole lines: the name is prose on the line above


def test_board_holding_line_carries_the_longer_key_when_another_id_shares_the_8(tmp_path):
    holding_setting(tmp_path)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, '$(calc)')))
    put_file(tmp_path, SID_A, 'Weapons.', name='$(calc)')
    put_file(tmp_path, SID_A[:8] + '-ffff' + SID_A[13:], 'Twin.', name='twin')  # closed, shares SID_A's first 8
    assert f'\n  grant {SID_A[:13]} --count 0' in board(tmp_path, sid=SID_C, pid=102, brief=True)


@pytest.mark.parametrize('length', [8, 13])
def test_board_holding_line_never_prints_a_name_the_resolver_reads_as_another_id(tmp_path, length):
    twin = 'deadbeef' + SID_B[8:]  # closed, its transcript kept: in the resolver's first pool
    name = twin[:length]
    holding_setting(tmp_path)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, name)))
    put_file(tmp_path, SID_A, 'Weapons.', name=name)
    write_transcript(tmp_path, twin, jsonl(title(twin, 'twin')))
    put_file(tmp_path, twin, 'Twin.', name='twin')
    word = re.search(r'\n  grant (\S+) --count 0', board(tmp_path, sid=SID_C, pid=102, brief=True)).group(1)
    env = me(tmp_path, sid=SID_C, pid=102)
    caller = sessions.find_caller(tmp_path, env)
    directory = sessions.build_directory(tmp_path, env, NOW, alive, caller=caller)
    files = sessions.load_session_files(caller.root)
    assert (word, sessions.resolve_session(directory, word, files=files).session_id) == (SID_A[:8], SID_A)


@pytest.mark.parametrize('name', ['deadbeef', 'DEADBEEF', 'deadbeef-f69f', '12345678', '1234-5678'])
def test_command_word_never_takes_a_name_the_resolver_reads_as_an_id_start(name):
    assert sessions_base.command_word(name, 'KEY') == 'KEY'


@pytest.mark.parametrize('name', ['deadbee', 'deadbeefz', 'decade-cafe-x', 'pi:builder'])
def test_command_word_keeps_a_short_hex_word_and_any_word_past_hex(name):
    assert sessions_base.command_word(name, 'KEY') == name


def test_command_word_refuses_a_name_a_pool_id_starts_with():
    import sessions_command_words
    pool = ['pi-0b9e2a51-3c7d-4f18-9e2a-6d5c4b3a2f10', SID_A]
    assert sessions_command_words.command_word('PI-0B9E2A51', 'KEY', pool) == 'KEY'  # the resolver casefolds
    assert sessions_command_words.command_word('pi-0b9e', 'KEY', pool) == 'pi-0b9e'  # under 8: never an id key
    assert sessions_command_words.command_word('scout-two', 'KEY', pool) == 'scout-two'
    assert sessions_base.command_word is sessions_command_words.command_word  # one rule, re-exported


def test_command_words_module_is_a_leaf():
    import ast
    import sessions_command_words
    tree = ast.parse(Path(sessions_command_words.__file__).read_text(encoding='utf-8'))
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module or '' for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not [name for name in imported if name.startswith('sessions')], imported


# -- needs, refusals, notices (the command part) ---------------------------------------------------------------------

@pytest.mark.parametrize('name', TITLES)
def test_closed_session_notes_need_names_it_by_key(crewed, capsys, name):
    write_transcript(crewed, SID_D, jsonl(title(SID_D, name)))
    put_file(crewed, SID_D, 'UI.', name=name)
    put_note(crewed, SID_D, 'Old one', NOW - timedelta(days=2))
    capsys.readouterr()
    assert sessions.run_advance(crewed, me(crewed, sid=TERRAIN[0], pid=TERRAIN[1]), NOW, state_of=alive) == 0
    needs = [line for line in capsys.readouterr().out.splitlines() if 'notes --for' in line]
    assert needs and all(line == f'  sessions.py notes --for {SID_D[:8]}' for line in needs)  # whole line
    assert notes(crewed, by=TERRAIN, for_session=SID_D[:8]) == 0


def test_closed_session_notes_need_folds_its_name_to_one_line(crewed, capsys):
    name = 'old' + NEWLINE + 'ui'
    write_transcript(crewed, SID_D, jsonl(title(SID_D, name)))
    put_file(crewed, SID_D, 'UI.', name=name)
    put_note(crewed, SID_D, 'Old one', NOW - timedelta(days=2))
    directory = sessions.build_directory(crewed, me(crewed, sid=TERRAIN[0], pid=TERRAIN[1]), NOW, alive)
    files = sessions.load_session_files(project(crewed))
    needs = sessions_notes.closed_note_needs(project(crewed), directory, files, NOW)
    assert [need['text'].split(NEWLINE)[0] for need in needs] == [
        'notes: old ui (closed) 1 unread; the coordinator reads them:']


@pytest.mark.parametrize('name', TITLES)
def test_queue_refusal_names_the_session_by_key(tmp_path, name):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, name)))
    put_file(tmp_path, SID_A, 'Weapons.', name=name)
    with pytest.raises(sessions.Refusal) as refused:
        queue(tmp_path, SID_A[:8], drop='j9')
    text = str(refused.value)
    assert text.endswith(f'What it has:\n  sessions.py queue {SID_A[:8]}')
    assert_clean(command_lines(text), name)  # whole lines: the name is prose on the line above


@pytest.mark.parametrize('name', ['scout', *TITLES])
def test_open_refusal_forgets_a_closed_session_by_key_unless_bare(tmp_path, name):
    path = brief(tmp_path)
    _, refusal = sessions_open._checked(' '.join(name.split()), path, 'opus', {}, {' '.join(name.split()): SID_D})
    assert refusal.endswith(f'\n  sessions.py forget {"scout" if name == "scout" else SID_D}')
    if name != 'scout':  # a bare word rides by design
        assert_clean(command_lines(refusal), name)  # whole lines


@pytest.mark.parametrize('name', ['scout', *TITLES])
def test_open_did_not_start_forgets_by_its_whole_id_unless_bare(tmp_path, name):
    board_folder(tmp_path)
    code, text = opening(tmp_path, Runner(vscode=sessions_open.DID_NOT_START), name=name)
    assert code == 1 and 'did not start' in text, text
    uuid = next(word for word in text.replace('(', ' ').replace(')', ' ').split() if len(word) == 36)
    assert text.endswith(f'\n  sessions.py forget {"scout" if name == "scout" else uuid}')
    if name != 'scout':
        assert_clean(command_lines(text), name)  # whole lines


@pytest.mark.parametrize('name', TITLES)
def test_named_never_quotes_a_name(name):
    assert sessions_base._named(sessions_base.Who(' '.join(name.split()), SID_E)) == SID_E  # no pool: whole id
    assert sessions_base.command_word(name, 'KEY') == 'KEY'
    assert sessions_base.command_word('guns.v2_x-1', 'KEY') == 'guns.v2_x-1'


# -- sweep: the printing verbs over one name and one job title, every command line whole -----------------------------

SESSION_NAME = f'x" `calc` $(calc) it{RIGHT_QUOTE}s'
JOB_TITLE = 'jq" `calc2` $(calc2) lamps'  # no fragment a fixed command holds (`y"` ends a quoted sessions.py path)


def test_printing_verbs_hold_no_session_name_or_job_title_on_any_command_line(tmp_path, monkeypatch, capsys):
    board_root, check_root, setup_root = (tmp_path / part for part in ('board', 'check', 'setup'))
    setting(board_root)
    put_file(board_root, SID_E, 'Weapons.', name=SESSION_NAME, status=STATUS)
    made(board_root, SID_B, JOB_TITLE, current=True)
    capsys.readouterr()
    printed = []
    for as_json in (False, True):  # the JSON carries the job title; the views build their commands from it
        assert sessions.run_board(board_root, me(board_root), NOW, alive, as_json=as_json) == 0
        printed.append(capsys.readouterr().out)
    assert recover(board_root, SID_E[:8]) == 0
    printed.append(capsys.readouterr().out)
    check_root.mkdir()
    printed.append(check_output(check_root, monkeypatch, capsys, {SID_E: SESSION_NAME})[0])
    setup_root.mkdir()
    printed.append('\n'.join(registered(setup_root, capsys, SESSION_NAME, [GAME])))
    text = '\n'.join(printed)
    assert 'calc2' in text and '$(calc)' in text  # both shown, as prose
    commands = command_lines(text)
    assert len(commands) >= 4
    assert_clean(commands, SESSION_NAME)
    assert_clean(commands, JOB_TITLE)


# -- sweep: refusals, needs and notices over the same name and title, every command span ------------------------------

def refused(action):
    with pytest.raises(sessions.Refusal) as refusal:
        action()
    return str(refusal.value)


def named_crew(root, sid, twin=False):
    """guns, ships, terrain running (terrain the coordinator); `sid` titled SESSION_NAME."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102)
    write_transcript(root, sid, jsonl(title(sid, SESSION_NAME)))
    put_file(root, sid, 'Named.', name=SESSION_NAME)
    if twin:
        twin_of(root, sid)


def twin_of(root, sid):
    """A closed session whose id shares `sid`'s first 8 characters: the key grows to 13 (scenes address by 13)."""
    put_file(root, sid[:8] + '-ffff' + sid[13:], 'Twin.', name='twin')


def advance_needs(root, capsys, twin=False):
    named_crew(root, SID_D, twin)  # closed, a note unread for days: advance's notes need
    put_note(root, SID_D, 'Old one', NOW - timedelta(days=2))
    capsys.readouterr()
    assert sessions.run_advance(root, me(root, sid=TERRAIN[0], pid=TERRAIN[1]), NOW, state_of=alive) == 0
    return capsys.readouterr().out


def queue_refusal(root, capsys, twin=False):
    named_crew(root, SID_A, twin)
    return refused(lambda: queue(root, SID_A[:13], drop='j9'))


def ask_for(root, capsys, twin=False):
    named_crew(root, SID_A, twin)
    capsys.readouterr()
    assert ask(root, why='Which sight first?', for_session=SID_A[:13]) == 0
    return capsys.readouterr().out


def park_and_grant(root, capsys, twin=False):
    park_setting(root)
    name_ships(root, SESSION_NAME)
    if twin:
        twin_of(root, SID_B)
    capsys.readouterr()
    assert park(root, SID_B[:13], REASON) == 0
    return capsys.readouterr().out + refused(lambda: sessions.run_grant(
        root, me(root, sid=SID_C, pid=102), NOW, SID_B[:13], 1, 'j3', state_of=alive))


def open_refusals(root, capsys, twin=False):
    shown = ' '.join(SESSION_NAME.split())
    _, twin = sessions_open._checked(shown, brief(root), 'opus', {}, {shown: SID_D})
    board_folder(root)
    _, text = opening(root, Runner(vscode=sessions_open.DID_NOT_START), name=SESSION_NAME)
    return twin + '\n' + text


def for_owner_recent(root, capsys, twin=False):
    plan_setting(root)
    closed_owner(root, days=1, name=SESSION_NAME)  # active within CLOSED_LONG_DAYS: refused
    if twin:
        twin_of(root, SID_D)
    return refused(lambda: drop(root, made(root, SID_D, JOB_TITLE)))


def for_owner_long(root, capsys, twin=False):
    plan_setting(root)
    closed_owner(root, name=SESSION_NAME)
    if twin:
        twin_of(root, SID_D)
    started = refused(lambda: drop(root, made(root, SID_D, JOB_TITLE, current=True)))
    moved, renamed = made(root, SID_D, JOB_TITLE), made(root, SID_D, JOB_TITLE)
    assert job(root, [f'j{moved}'], for_owner=True, owner='ships', why='ships builds it') == 0
    assert job(root, [f'j{renamed}'], for_owner=True, title='Dock lamps', why='a clearer name') == 0
    return '\n'.join([started, *(text for _, text in notices(root))])


SCENES = {scene.__name__: scene for scene in (advance_needs, queue_refusal, ask_for, park_and_grant, open_refusals,
                                              for_owner_recent, for_owner_long)}


@pytest.mark.parametrize('scene_name', SCENES)
def test_refusals_needs_and_notices_hold_no_session_name_or_job_title_in_a_command(tmp_path, capsys, scene_name):
    text = SCENES[scene_name](tmp_path, capsys)
    spans = list(command_spans(text))
    assert spans and 'calc' in text, text  # commands printed; the name or title shown, as prose
    assert_clean(spans, SESSION_NAME)
    assert_clean(spans, JOB_TITLE)


TWINNED = {'advance_needs': SID_D, 'queue_refusal': SID_A, 'ask_for': SID_A, 'park_and_grant': SID_B,
           'for_owner_recent': SID_D, 'for_owner_long': SID_D}


@pytest.mark.parametrize('scene_name', TWINNED)
def test_commands_carry_the_longer_key_when_another_id_shares_the_8(tmp_path, capsys, scene_name):
    """T3b-M2: an 8-character key two ids share resolves to neither; the pool-aware key is 13 then."""
    sid = TWINNED[scene_name]
    spans = [span for span in command_spans(SCENES[scene_name](tmp_path, capsys, twin=True)) if sid[:8] in span]
    assert spans and all(sid[:13] in span for span in spans), spans


@pytest.mark.parametrize('module', ['sessions_check', 'sessions_notes', 'sessions_owner', 'sessions_board',
                                    'sessions_work', 'sessions_day', 'sessions_handover'])
def test_modules_import_in_either_order_with_the_harness(module):
    skill = str(Path(sessions_base.__file__).resolve().parent)
    for first, second in ((module, 'sessions_harness'), ('sessions_harness', module)):
        code = f'import sys; sys.path.insert(0, {skill!r}); import {first}; import {second}'
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stderr


# -- a move's split commands: the plan item's and the grant's session by key -----------------------------------------

def record_naming(root, name, plan_items=True):
    """The coordinator's record with its plan items and grants carrying `name` (as a session so titled would)."""
    data = role(root).data
    data = {**data, 'plan': [{**item, 'name': name} for item in data.get('plan', [])] if plan_items else [],
            'grants': {key: {**value, 'name': name} for key, value in data.get('grants', {}).items()}}
    sessions_coordination.write_coordinator(project(root), data, sessions_base._stamp(NOW))


@pytest.mark.parametrize('name', TITLES)
def test_move_refusal_re_adds_a_plan_item_by_key(tmp_path, name):
    plan_setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 2, 'j1, j2')
    record_naming(tmp_path, name)
    with pytest.raises(sessions.Refusal) as refused:
        job(tmp_path, ['j1'], by=GUNS, owner='ships')
    part = command_part(str(refused.value), 'plan add ')
    assert part.startswith(f'plan add {SID_A[:8]} --count 1 --tasks "j2"'), part
    assert_clean([part], name)


@pytest.mark.parametrize('name', TITLES)
def test_move_refusal_takes_a_grant_back_by_key(tmp_path, capsys, name):
    plan_setting(tmp_path, at_once=1)
    plan(tmp_path, 'add', 'guns', 1, 'j1, j2')
    assert advance(tmp_path, capsys) == [send('guns', 'j1, j2')]
    record_naming(tmp_path, name, plan_items=False)
    with pytest.raises(sessions.Refusal) as refused:
        job(tmp_path, ['j1'], by=GUNS, owner='ships')
    part = command_part(str(refused.value), 'sessions.py grant ')
    assert part.startswith(f'sessions.py grant {SID_A} --count 0'), part
    assert_clean([part], name)


@pytest.mark.parametrize('job_title', JOB_TITLES)
def test_retitle_notice_undo_carries_no_title(tmp_path, capsys, job_title):
    scene(tmp_path)
    number = made(tmp_path, SID_D, job_title)
    capsys.readouterr()
    assert job(tmp_path, [f'j{number}'], for_owner=True, title='Dock lamps', why='a clearer name') == 0
    (_, notice), = notices(tmp_path)
    undo = command_part(notice)
    assert undo == f'sessions.py job j{number} --for-owner --title <the old title above> --why "<line>".'
    assert_clean([undo], job_title)


# -- handover: a relay's parked place-back line and ask --for's --at-pc refusal (re-review R1-3) ---------------------

@pytest.mark.parametrize('name', TITLES)
def test_relay_to_a_parked_session_names_it_by_key_in_its_park_command(tmp_path, capsys, name):
    crew(tmp_path)
    write_record(tmp_path, 100, SID_A, messagingSocketPath=PIPE)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={SID_A: GRANT}, parks={SID_A: {
        'by': 'coordinator', 'since': '2026-10-06T19:30:00Z', 'until': None, 'reason': 'waits for review'}})
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, name)))
    put_file(tmp_path, SID_A, 'Guns.', starts=STARTS, name=name)
    switch(tmp_path, 'on')
    own_ask(tmp_path, why=QUESTION)
    capsys.readouterr()
    assert relay(tmp_path, 'a1', session=SID_A[:13]) == 0
    text = capsys.readouterr().out
    assert f'`park {SID_A[:8]} --off`' in text and 'No place given back' in text, text
    assert_clean(list(command_spans(text)), name)


@pytest.mark.parametrize('name', TITLES)
def test_at_pc_refusal_names_the_session_by_key(tmp_path, name):
    named_crew(tmp_path, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, name)))
    put_file(tmp_path, SID_A, 'Named.', name=name)
    assert own_ask(tmp_path, why=QUESTION) == 0
    text = refused(lambda: sessions.run_ask(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, None, QUESTION, None,
                                            state_of=alive, for_session=SID_A[:13], at_pc=''))  # '': the flag on a new ask
    assert text.endswith(f'sessions.py ask --for {SID_A[:8]} --at-pc a1.'), text
    assert_clean(list(command_spans(text)), name)


# -- merge --suggest, a fold's move hint, merge's re-run line: a session by its word (final review F-I1) -------------

@pytest.mark.parametrize('name', TITLES)
def test_merge_suggest_names_each_source_by_its_key(tmp_path, name):
    conn = suggest_database(tmp_path)
    idle, sound = suggest_session(conn, 1, name, 30), suggest_session(conn, 2, 'sound', 0)
    handovers(conn, idle, sound, 2, days_ago=9)
    guns, other = suggest_session(conn, 3, 'guns', 0), suggest_session(conn, 4, name, 0)
    handovers(conn, guns, other, 3)
    handovers(conn, other, guns, 2)
    handovers(conn, sound, guns, 1)  # guns the busier: the pair's target
    suggest_done(conn)
    commands = [command_part(line, 'merge --from') for line in '\n'.join(suggestion_lines(tmp_path)).splitlines()
                if 'merge --from' in line]
    assert sorted(commands) == [f'merge --from {sid_of(1)[:8]}', f'merge --from {sid_of(4)[:8]}'], commands


@pytest.mark.parametrize('name', TITLES)
def test_fold_move_hint_names_the_new_owner_by_its_key(tmp_path, capsys, name):
    named_crew(tmp_path, SID_B)
    write_transcript(tmp_path, SID_B, jsonl(title(SID_B, name)))
    put_file(tmp_path, SID_B, 'Named.', name=name)
    theirs = own_job(tmp_path, SID_A, 'Guns own job')
    _, out = new_job(tmp_path, capsys, 'Harbour', [theirs])
    assert f'(job j{theirs} --owner {SID_B})' in out, out
    assert_clean(list(command_spans(out)), name)


@pytest.mark.parametrize('name', [name for name in TITLES if NEWLINE not in name])  # `--from` reads no line break
def test_merge_rerun_line_names_a_source_by_its_key(tmp_path, monkeypatch, capsys, name):
    merge_board(tmp_path, monkeypatch)
    write_transcript(tmp_path, SID_B, jsonl(title(SID_B, name)))  # SFX retitled: `--from` takes the title
    _, audio = two_files(tmp_path)
    refuse_audio(monkeypatch, audio)
    code, lines = merge_apply(tmp_path, capsys, '--from', name, '--from', 'VFX', '--note', NOTE)
    rerun = [line for line in lines if line.startswith('run the dry run again')]
    assert code == 1 and rerun, lines
    command = command_part(rerun[0], ' merge ')
    assert command == f' merge --from {SID_B[:8]} --from VFX', command
