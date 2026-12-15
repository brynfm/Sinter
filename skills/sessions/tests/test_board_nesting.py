"""Tests for opened sessions on the board (j404 task 4, spec 2026-12-09 Design, Nesting): a child lists directly under
its parent while the parent's entry is listed (running or not); parent not listed -> top level; a row that did not
start is top level, never nested. `board --json` carries each entry's `parent` and `opened`."""
from datetime import timedelta

import sessions
import sessions_opened_store as opened
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, SID_D, crew, jsonl, me, project, put_file, request, seen_all, title, \
    with_spaces, write_record, write_transcript
from sessions import Space, State

STALE = sessions._stamp(NOW - timedelta(minutes=opened.OPEN_START_MINUTES, seconds=1))  # did not start, at NOW
FRESH = sessions._stamp(NOW - timedelta(minutes=1))


def built(root, sid=SID_B, pid=101):
    def state_of(p, start):
        return State.RUNNING

    env = me(root, sid=sid, pid=pid)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, state_of, caller=caller)
    return caller, directory, sessions.load_session_files(caller.root), state_of


def board(root):
    caller, directory, files, state_of = built(root)
    return sessions.format_board(root, caller, directory, files, NOW, state_of)


def board_json(root):
    caller, directory, files, state_of = built(root)
    return sessions.board_data(root, caller, directory, files, NOW, state_of)


def open_child(root, child, parent, name, stamp=FRESH):
    """`child` opened by `parent` (its row written before the spawn), at `stamp`."""
    with sessions._writing(project(root)) as conn:
        parent_key = store.key_of(conn, parent) if parent else None
        return opened.record_opening(conn, child, name, parent_key, 'console', 'opus', stamp, ())


def registered_crew(root):
    """guns (A), ships (B), terrain (C) running and registered; terrain opened by guns."""
    seen_all(root)
    crew(root)
    put_file(root, SID_A, 'Weapons.')
    put_file(root, SID_B, 'Craft.')
    open_child(root, SID_C, SID_A, 'terrain')
    put_file(root, SID_C, 'Ground.')  # its register write: opening -> running


def at(lines, start):
    return next(index for index, line in enumerate(lines) if line.startswith(start))


def test_a_child_lists_under_its_parent_indented(tmp_path):
    registered_crew(tmp_path)
    lines = board(tmp_path).splitlines()
    guns = at(lines, 'guns (')
    assert lines[guns + 1].startswith('  terrain (')  # directly after guns, two spaces deeper
    assert at(lines, 'ships (') > guns + 1  # top level, after guns' child


def test_a_child_of_a_gone_parent_is_top_level(tmp_path):
    seen_all(tmp_path)
    crew(tmp_path)
    put_file(tmp_path, SID_D, 'Gone.')  # a row, never listed: not running, no work
    open_child(tmp_path, SID_C, SID_D, 'terrain')
    put_file(tmp_path, SID_C, 'Ground.')
    lines = board(tmp_path).splitlines()
    assert any(line.startswith('terrain (') for line in lines)
    assert not any(line.startswith('  terrain (') for line in lines)
    terrain = next(entry for entry in board_json(tmp_path)['sessions'] if entry['name'] == 'terrain')
    assert terrain['parent'] == SID_D and terrain['opened'] == 'running'


def test_a_running_child_of_a_stopped_parent_stays_nested(tmp_path):
    seen_all(tmp_path)
    crew(tmp_path)
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'UI')))
    put_file(tmp_path, SID_D, 'UI.', updatedAt='2026-10-06T19:00:00Z',
             backlog=[request(SID_A, 'guns', job='draw the ammo counter')])  # closed, with work: listed
    open_child(tmp_path, SID_C, SID_D, 'terrain')
    put_file(tmp_path, SID_C, 'Ground.')
    lines = board(tmp_path).splitlines()
    parent = next(index for index, line in enumerate(lines) if line.startswith('open me: UI')
                  or line.startswith('UI'))
    assert lines[parent + 1].startswith('  terrain ('), lines
    data = board_json(tmp_path)
    assert [entry['id'] for entry in data['notRunning']] == [SID_D]
    assert data['notRunning'][0]['parent'] is None and data['notRunning'][0]['opened'] is None


def test_did_not_start_is_top_level_never_nested(tmp_path):
    registered_crew(tmp_path)
    open_child(tmp_path, SID_D, SID_A, 'scout', stamp=STALE)  # no register in OPEN_START_MINUTES
    lines = board(tmp_path).splitlines()
    scout = at(lines, '"scout": did not start')  # top level: no indent
    assert not lines[scout - 1].startswith('guns (')
    assert lines[scout + 1] == f'  sessions.py forget {SID_D[:8]} clears it'  # spec G4: by id, its own line
    data = board_json(tmp_path)
    entry = next(item for item in data['notRunning'] if item['id'] == SID_D)
    assert entry['name'] == 'scout' and entry['opened'] == 'did not start' and entry['parent'] == SID_A
    assert SID_D not in [item['id'] for item in data['sessions']]


def test_a_running_unregistered_stale_opening_is_listed_once_as_running(tmp_path):
    """Final review M1: past OPEN_START_MINUTES with no register while its conversation runs (a first-run prompt in
    its terminal): one running entry, never also 'did not start' with a forget line."""
    registered_crew(tmp_path)
    open_child(tmp_path, SID_D, SID_A, 'scout', stamp=STALE)
    write_record(tmp_path, 103, SID_D)  # it runs; no register yet
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'scout')))
    assert 'did not start' not in board(tmp_path)
    data = board_json(tmp_path)
    assert SID_D not in [item['id'] for item in data['notRunning']]
    entry, = [item for item in data['sessions'] if item['id'] == SID_D]
    assert (entry['parent'], entry['opened']) == (SID_A, 'opening')


def test_nest_keeps_a_did_not_start_entry_at_the_top_even_with_its_parent_listed():
    import sessions_nesting as nesting
    parent = nesting.BoardEntry(SID_A, None, None, 'parent')
    child = nesting.BoardEntry(SID_B, SID_A, 'running', 'child')
    unstarted = nesting.BoardEntry(SID_C, SID_A, nesting.DID_NOT_START, 'unstarted')
    orphan = nesting.BoardEntry(SID_D, 'not-listed', 'running', 'orphan')
    assert [(entry.item, depth) for entry, depth in nesting.nest([unstarted, orphan, child, parent])] == [
        ('unstarted', 0), ('orphan', 0), ('parent', 0), ('child', 1)]


def test_json_carries_parent_and_opened(tmp_path):
    registered_crew(tmp_path)
    open_child(tmp_path, SID_D, SID_A, 'scout')  # opening, not stale: no record, never an entry
    data = board_json(tmp_path)
    by_name = {entry['name']: entry for entry in data['sessions']}
    assert (by_name['terrain']['parent'], by_name['terrain']['opened']) == (SID_A, 'running')
    assert (by_name['guns']['parent'], by_name['guns']['opened']) == (None, None)
    assert SID_D not in [entry['id'] for entry in data['sessions'] + data['notRunning']]


def test_json_marks_a_session_opened_in_a_terminal_tab(tmp_path):
    """j404 task 7: `terminalTab` on a session route D started (opened_route 'vscode'): the extension never reopens it
    in a Claude tab (its terminal tab revives it). Absent on every other entry."""
    registered_crew(tmp_path)  # terrain: opened in a console window
    open_child(tmp_path, SID_D, SID_A, 'UI')
    with sessions._writing(project(tmp_path)) as conn:
        opened.set_route(conn, store.key_of(conn, SID_D), 'vscode')
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'UI')))
    put_file(tmp_path, SID_D, 'UI.', updatedAt='2026-10-06T19:00:00Z',
             backlog=[request(SID_A, 'guns', job='draw the ammo counter')])  # closed, with work: listed
    data = board_json(tmp_path)
    gone, = [entry for entry in data['notRunning'] if entry['id'] == SID_D]
    bar, = [entry for entry in data['closedBars'] if entry['id'] == SID_D]
    assert gone['terminalTab'] is True and bar['terminalTab'] is True
    assert not any('terminalTab' in entry for entry in data['sessions'])  # terrain's console, guns never opened


def test_nest_places_a_parent_loop_once_and_a_self_parent_at_the_top():
    """Ledger T4-m1: nest()'s loop and self-parent branches."""
    import sessions_nesting as nesting
    first = nesting.BoardEntry(SID_A, SID_B, 'running', 'first')  # A under B, B under A: a loop
    second = nesting.BoardEntry(SID_B, SID_A, 'running', 'second')
    alone = nesting.BoardEntry(SID_C, SID_C, 'running', 'alone')  # its own parent: top level, in its own order
    top = nesting.BoardEntry(SID_D, None, None, 'top')
    assert [(entry.item, depth) for entry, depth in nesting.nest([alone, first, second, top])] == [
        ('alone', 0), ('top', 0), ('first', 0), ('second', 1)]


def test_a_child_nests_inside_its_space_with_its_asks_lines(tmp_path):
    """Ledger T4-m1: spaces mode nests as the plain board; every line of the child's block (its run line too) sits one
    level deeper."""
    registered_crew(tmp_path)
    put_file(tmp_path, SID_C, 'Ground.', asks=[{'id': 1, 'run': 'make maps', 'why': 'the maps need a rebuild',
                                                'at': '2026-10-06T19:50:00Z'}])
    with_spaces(tmp_path, Space('Game', 'the play itself.', ('guns', 'terrain')))
    lines = board(tmp_path).splitlines()
    game = at(lines, '[Game] ')
    guns = at(lines, 'guns (')
    assert game < guns and lines[guns + 1].startswith('  terrain (')
    assert '    run: make maps' in lines[guns + 2:guns + 4]
    assert at(lines, '[No space] ') > guns and at(lines, 'ships (') > at(lines, '[No space] ')
