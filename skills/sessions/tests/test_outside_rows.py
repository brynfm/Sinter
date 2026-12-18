"""Outside rows (Pi sessions spec D1): Antigravity's row class generalised by harness prefix; a Pi session's row
(`pi-<id>`, name `pi:<role>`) read from its state file under {pi_state}/sessions, busy or quiet by an injected clock,
on the board (`piSessions[]`, a text block) and never a closed Claude session; its cost shown by `pi models` only.
Every run on a temp project, a temp {pi_state} (conftest) and a temp AG state folder; never ~/.pi or ~/.gemini."""
import hashlib
import json
import os
from datetime import timedelta

import pytest

import outside_hook_core as core
import outside_hook_process
import sessions
import sessions_ag_rows
import sessions_board
import sessions_role_store as roles
import sessions_outside_rows as outside
from sessions_files import _writing
from helpers import (NOW, SID_A, SID_C, START, alive, coordinated, coordinator_file, crew, me, project, put_file,
                     use_home)

STAMP = '2026-10-06T20:00:00Z'
NAME = 'pi:builder'
PI_ID = '0b9e2a51-3c7d-4f18-9e2a-6d5c4b3a2f10'
PI_ROW = 'pi-' + PI_ID
MODEL = 'anthropic/claude-sonnet-4-5'
AG_KEYS = {'name', 'id', 'status', 'seenAt', 'busy', 'quietSeconds', 'open', 'place'}


def moment(at):
    return at.strftime('%Y-%m-%dT%H:%M:%S.000Z')


def today(at=NOW):
    return at.astimezone().strftime(core.COST_DAY_FORMAT)


@pytest.fixture
def board(tmp_path, monkeypatch):
    """Acme: guns, ships, terrain running (terrain the coordinator); the user's home a temp one."""
    use_home(monkeypatch, tmp_path / 'home')
    crew(tmp_path)
    folder = project(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    return folder


def pi_state(tmp_path):
    return tmp_path / 'pi-state'  # conftest's SINTER_PI_STATE


def env_of(tmp_path, **more):
    return {**me(tmp_path, sid=SID_C, pid=102), 'SINTER_AG_STATE': str(tmp_path / 'ag-state'),
            'SINTER_PI_STATE': str(pi_state(tmp_path)), 'PI_CODING_AGENT_DIR': str(tmp_path / 'pi-agent'), **more}


def bind(tmp_path, row=PI_ROW, name=NAME, **status):
    """A bound Pi row as join will write it (T4a): a session record with the row id and its name, no pid."""
    put_file(tmp_path, row, None, name=name, updatedAt=STAMP, **({'status': {'doing': status['doing'], 'next': [],
                                                                          'stuck': '', 'at': STAMP}}
                                                                if status else {}))


def state_file(tmp_path, folder, row=PI_ROW, **data):
    path = core.state_file(pi_state(tmp_path), row)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({core.KEY_PROJECT: str(folder), **data}), encoding='utf-8')
    return path


def built(tmp_path, at=NOW):
    return sessions.build_directory(tmp_path, env_of(tmp_path), at, state_of=alive)


def block(text, heading='Pi sessions ('):
    lines = text.splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith(heading))
    rows = []
    for line in lines[start + 1:]:
        if not line.startswith(' '):
            break
        rows.append(line)
    return lines[start], rows


def test_harness_of_prefixes():
    assert outside.HARNESS_PREFIX == {'ag-': 'antigravity', 'pi-': 'pi'}
    assert outside.harness_of('ag-' + PI_ID) == 'antigravity' and outside.harness_of(PI_ROW) == 'pi'
    assert outside.harness_of(SID_A) is None and outside.harness_of('pi-') is None and outside.harness_of('') is None
    assert outside.is_outside(PI_ROW) and outside.is_outside('ag-x') and not outside.is_outside(SID_A)
    assert outside.is_ag('ag-x') and not outside.is_ag(PI_ROW)
    assert outside.PI_PREFIX is core.PI_PREFIX == 'pi-' and outside.PI_HARNESS == 'pi:'
    # the old module re-exports: existing imports keep the very same objects
    for name in ('AG_BUSY_STALE_S', 'ChatState', 'chat_state', 'ag_rows', 'ag_item', 'ag_cells', 'is_ag', 'AG_PREFIX',
                 'OUTSIDE', 'AG_TARGET', 'AG_KIND', 'AG_HEADING', 'GRANT_AG_LINE', 'AgRow', 'seen_minutes'):
        assert getattr(sessions_ag_rows, name) is getattr(outside, name), name


@pytest.mark.parametrize('given', ['x' * 62, 'C:/Users/someone/.pi/agent/sessions/one.jsonl', 'a b'])
def test_pi_row_id_long_id_hashed(board, tmp_path, given):
    """An id outside 61 of [0-9A-Za-z-]: `pi-` + the first 61 hex digits of its sha256 (AG's rule); the row reads."""
    row = core.row_id(given, outside.PI_PREFIX)
    assert row == 'pi-' + hashlib.sha256(given.encode('utf-8')).hexdigest()[:61] and len(row) == 64
    assert outside.harness_of(row) == 'pi'
    bind(tmp_path, row=row)
    state_file(tmp_path, board, row=row, seenAt=moment(NOW - timedelta(minutes=1)), busy=True)
    assert [(found.session_id, found.busy) for found in built(tmp_path).pi_sessions] == [(row, True)]


def test_pi_busy_quiet_stale(board, tmp_path):
    assert outside.PI_BUSY_STALE_S == outside.AG_BUSY_STALE_S == outside.BUSY_STALE_S['pi']
    stale = timedelta(seconds=outside.PI_BUSY_STALE_S)
    bind(tmp_path)
    found = built(tmp_path)
    assert [(row.name, row.seen_at, row.busy, row.quiet) for row in found.pi_sessions] == [(NAME, None, False, None)]
    assert found.antigravity == []

    state_file(tmp_path, board, seenAt=moment(NOW - stale + timedelta(seconds=1)), busy=True)
    assert [(row.busy, row.quiet) for row in built(tmp_path).pi_sessions] == [(True, None)]
    state_file(tmp_path, board, seenAt=moment(NOW - stale - timedelta(seconds=1)), busy=True)
    assert [(row.busy, row.quiet) for row in built(tmp_path).pi_sessions] == [(False, stale + timedelta(seconds=1))]
    state_file(tmp_path, board, seenAt=moment(NOW - timedelta(minutes=5)), busy=False)
    assert [(row.busy, row.quiet) for row in built(tmp_path).pi_sessions] == [(False, None)]
    state_file(tmp_path, board, seenAt=moment(NOW + timedelta(days=1)), busy=True)  # a clock far ahead: never seen
    assert [(row.seen_at, row.busy) for row in built(tmp_path).pi_sessions] == [(None, False)]
    # another project's state, a damaged file, a name that is no row id: never seen (as AG)
    path = state_file(tmp_path, tmp_path / 'work' / 'Other', seenAt=moment(NOW), busy=True)
    assert outside.row_state(pi_state(tmp_path), PI_ROW, board) == outside.UNSEEN
    path.write_text('{', encoding='utf-8')
    assert outside.row_state(pi_state(tmp_path), PI_ROW, board) == outside.UNSEEN
    assert outside.row_state(pi_state(tmp_path), 'not a row', board) == outside.UNSEEN


def linked(target, link):
    """`link` a junction (Windows: no privilege needed) or symlink to `target`; the test skips when neither can be
    made."""
    try:
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)
    except (OSError, ImportError, AttributeError) as error:
        pytest.skip(f'no junction or symlink here: {error}')
    return link


def test_project_through_another_spelling_reads_the_row(board, tmp_path):
    """A-M8: the hook writes `project` as its realpath; a Claude caller whose root is spelled another way (a junction,
    subst drive, 8.3 name) still reads the row, and write_bound(None) clears its `bound`."""
    other = linked(board, tmp_path / 'acme-link')
    state_file(tmp_path, os.path.realpath(board), seenAt=moment(NOW), busy=True,
               bound={core.BOUND_NAME: NAME, core.BOUND_TREE: str(board)})
    assert outside.row_state(pi_state(tmp_path), PI_ROW, other).busy is True
    assert outside.write_bound(pi_state(tmp_path), PI_ROW, other, None) is True
    assert core.KEY_BOUND not in json.loads(core.state_file(pi_state(tmp_path), PI_ROW).read_text(encoding='utf-8'))


def test_row_state_reads_pi_keys(board, tmp_path):
    state_file(tmp_path, board, seenAt=moment(NOW), busy=True, model=MODEL,
               cost={core.COST_OFFSET: 10, core.COST_BY_DAY: {today(): 0.25, '2000-01-01': 9.0},
                     core.COST_BY_MONTH_PROVIDER: {}},
               extensionSeenAt=STAMP, bound={core.BOUND_NAME: NAME, core.BOUND_TREE: str(board)})
    found = outside.row_state(pi_state(tmp_path), PI_ROW, board, today=today())
    assert (found.busy, found.model, found.cost_today, found.extension_seen, found.bound) == (
        True, MODEL, 0.25, STAMP, outside.Bound(NAME, str(board)))
    assert outside.row_state(pi_state(tmp_path), PI_ROW, board, today='1999-01-01').cost_today == 0.0
    assert outside.row_state(pi_state(tmp_path), PI_ROW, board).cost_today is None  # no day asked
    state_file(tmp_path, board, model=7, cost={core.COST_BY_DAY: {today(): 'lots'}}, bound='x', extensionSeenAt=1)
    found = outside.row_state(pi_state(tmp_path), PI_ROW, board, today=today())
    assert (found.model, found.cost_today, found.extension_seen, found.bound) == (None, None, None, None)


def entry(pid, start, **view):
    return {core.PROCESS_PID: pid, core.PROCESS_START: start, **view}


@pytest.mark.parametrize('written, read', [
    ([entry(1, 2), entry(3, None)], ((1, 2, None), (3, None, None))),  # no view (an earlier hook's): None, unknown
    ([entry(1, 2, view='pid:[4026531836]'), entry(3, 4, view='host')], ((1, 2, 'pid:[4026531836]'), (3, 4, 'host'))),
    ([], ()),  # present and empty: a takeover still reads no process gone
    ([entry(outside_hook_process.PID_MOST, 5)], ((outside_hook_process.PID_MOST, 5, None),)),
    ([entry(1, 2, view=7)], None),  # a view that is no text: malformed
    ([entry(True, 1)], None),  # a bool is no pid
    ([{core.PROCESS_PID: '1'}], None),
    ({core.PROCESS_PID: 1, core.PROCESS_START: 2}, None),  # no list
    ('[]', None),
    ([1], None),
    ([[1, 2]], None),
    ([entry(0, 1)], None),
    ([entry(-4, 1)], None),
    ([entry(outside_hook_process.PID_MOST + 1, 1)], None),  # past any pid: a Windows check would read another process
    ([entry(1.0, 1)], None),
    ([entry(1, 1.5)], None),
    ([entry(1, False)], None),
    ([entry(1, '2')], None),
    ([{core.PROCESS_PID: 1}], None),  # start missing: not the hook's shape
    ([entry(1, 2), 'junk'], None),  # one malformed entry: the whole list unread
], ids=lambda value: repr(value)[:40])
def test_state_processes(board, tmp_path, written, read):
    """Stage 2 spec D5 (M3): `processes` read as (pid, start, view); any entry malformed -> None, as absent."""
    state_file(tmp_path, board, seenAt=moment(NOW), processes=written)
    assert outside.row_state(pi_state(tmp_path), PI_ROW, board).processes == read


def test_state_processes_absent(board, tmp_path):
    state_file(tmp_path, board, seenAt=moment(NOW))
    assert outside.row_state(pi_state(tmp_path), PI_ROW, board).processes is None
    assert outside.UNSEEN.processes is None


def test_board_json_pi_sessions_keys(board, tmp_path):
    bind(tmp_path, doing='Fitting the guns')
    state_file(tmp_path, board, seenAt=moment(NOW - timedelta(minutes=5)), busy=True, model=MODEL,
               cost={core.COST_OFFSET: 0, core.COST_BY_DAY: {today(): 1.5}, core.COST_BY_MONTH_PROVIDER: {}})
    env = env_of(tmp_path)
    caller = sessions.find_caller(tmp_path, env)
    found = sessions.build_directory(tmp_path, env, NOW, alive, caller=caller)
    data = sessions.board_data(tmp_path, caller, found, sessions.load_session_files(caller.root), NOW, alive, env)
    [item] = data['piSessions']
    assert set(item) == AG_KEYS | {'model', 'costToday', 'noExtension', 'role'}
    assert item == {'name': NAME, 'id': PI_ROW, 'status': '(outside, unverified) "Fitting the guns"',
                    'seenAt': '2026-10-06T19:55:00Z', 'busy': True, 'quietSeconds': None, 'open': 0, 'place': 'busy',
                    'model': f'(outside, unverified) "{MODEL}"', 'costToday': 1.5,
                    'noExtension': False, 'role': None}  # busy holds a place (D7, T2b); no seat held
    assert data['antigravity'] == [] and data['pi'] is None  # the workers' key unchanged: None without models.json
    assert PI_ROW not in json.dumps(data['sessions'])


def test_no_extension_marked_until_a_newer_start(board, tmp_path, capsys):
    """Spec D5: noExtensionAt (a refused caller without the mark) newer than extensionSeenAt -> the listing's and the
    board's state cell say so and board --json `noExtension` is true; a newer extensionSeenAt (a start with the
    extension) clears it; no extensionSeenAt at all -> marked."""
    bind(tmp_path)
    seen = moment(NOW - timedelta(minutes=5))
    state_file(tmp_path, board, seenAt=seen, extensionSeenAt='2026-10-06T19:00:00Z', noExtensionAt='2026-10-06T19:30:00Z')
    env = env_of(tmp_path)
    [row] = outside.outside_rows(board, env, NOW, None, outside.PI)
    assert row.no_extension is True
    listing = block(sessions.format_directory(built(tmp_path)))[1][0]
    assert 'idle, seen 2026-10-06T19:55:00Z (no extension: restart Pi)' in listing
    capsys.readouterr()
    assert sessions_board.run_board(tmp_path, env, NOW, state_of=alive) == 0
    assert outside.NO_EXTENSION_SHOWN in block(capsys.readouterr().out, 'Pi chats (')[1][0]
    caller = sessions.find_caller(tmp_path, env)
    found = sessions.build_directory(tmp_path, env, NOW, alive, caller=caller)
    data = sessions.board_data(tmp_path, caller, found, sessions.load_session_files(caller.root), NOW, alive, env)
    assert data['piSessions'][0]['noExtension'] is True
    for kept in ({'extensionSeenAt': '2026-10-06T19:45:00Z'}, {'extensionSeenAt': '2026-10-06T19:30:00Z'}):
        state_file(tmp_path, board, seenAt=seen, noExtensionAt='2026-10-06T19:30:00Z', **kept)
        [row] = outside.outside_rows(board, env, NOW, None, outside.PI)
        assert row.no_extension is False, kept
        assert outside.NO_EXTENSION_SHOWN not in block(sessions.format_directory(built(tmp_path)))[1][0]
    state_file(tmp_path, board, seenAt=seen, noExtensionAt='2026-10-06T19:30:00Z')
    assert outside.outside_rows(board, env, NOW, None, outside.PI)[0].no_extension is True
    state_file(tmp_path, board, seenAt=seen, extensionSeenAt='2026-10-06T19:00:00Z', noExtensionAt='not a stamp')
    assert outside.outside_rows(board, env, NOW, None, outside.PI)[0].no_extension is False


def test_board_json_no_pi_rows_empty_list(board, tmp_path):
    env = env_of(tmp_path)
    caller = sessions.find_caller(tmp_path, env)
    found = sessions.build_directory(tmp_path, env, NOW, alive, caller=caller)
    data = sessions.board_data(tmp_path, caller, found, sessions.load_session_files(caller.root), NOW, alive, env)
    assert data['piSessions'] == []


def test_board_text_pi_block(board, tmp_path, capsys):
    bind(tmp_path, doing='Fitting the guns')
    state_file(tmp_path, board, seenAt=moment(NOW - timedelta(minutes=5)), busy=True, model=MODEL,
               cost={core.COST_BY_DAY: {today(): 0.5}})
    capsys.readouterr()
    assert sessions_board.run_board(tmp_path, env_of(tmp_path), NOW, state_of=alive) == 0
    out = capsys.readouterr().out
    heading, rows = block(out, 'Pi chats (')
    assert heading.startswith('Pi chats (1, outside Claude Code') and len(rows) == 1
    for part in (NAME, 'busy, seen 2026-10-06T19:55:00Z', PI_ROW[:11], f'model (outside, unverified) "{MODEL}"'):
        assert part in rows[0], part  # the board cuts a long line: the status shows in the listing's row
    assert 'Antigravity (' not in out
    listing = block(sessions.format_directory(built(tmp_path)))[1][0]  # the listing names it the same way
    assert NAME in listing and (f'model (outside, unverified) "{MODEL}", 0.50 USD today; (outside, unverified) '
                                '"Fitting the guns"') in listing


def test_board_json_pi_holder_in_role_row_and_in_pi_sessions(board, tmp_path, capsys):
    """Review I1: `role` (json) and `role <name>` (text) name only the seat a Pi chat holds; a member holding no seat,
    and the old holder after the owner's takeover to a Claude member, show `Pi seat` / role null. `tag` pi either way."""
    bind(tmp_path)
    state_file(tmp_path, board, seenAt=moment(NOW - timedelta(minutes=5)))
    env = env_of(tmp_path)

    def data():
        caller = sessions.find_caller(tmp_path, env)
        found = sessions.build_directory(tmp_path, env, NOW, alive, caller=caller)
        return sessions.board_data(tmp_path, caller, found, sessions.load_session_files(caller.root), NOW, alive, env)

    def shown() -> tuple[list, str, list]:
        got = data()
        capsys.readouterr()
        assert sessions_board.run_board(tmp_path, env, NOW, state_of=alive) == 0
        [row] = block(capsys.readouterr().out, 'Pi chats (')[1]
        members = [(m['member'], m['tag']) for entry in got['roles'] if entry['role'] == 'builder' for m in entry['members']]
        return [(item['id'], item['role']) for item in got['piSessions']], row, members

    items, row, _ = shown()
    assert items == [(PI_ROW, None)] and 'Pi seat;' in row
    with _writing(board) as conn:
        roles.add_member(conn, roles.Member('builder', PI_ROW, None, 'pi', None, None, NAME, '2026-12-16T10:00',
                                            'extension', None))
    items, row, members = shown()
    assert items == [(PI_ROW, None)] and 'Pi seat;' in row and 'role builder' not in row  # member, no seat
    assert members == [(PI_ROW, 'pi')]
    with _writing(board) as conn:
        roles.move_seat(conn, 'builder', None, holder=PI_ROW, reserved_for=None, fence_hash=None, claim_tip=None,
                        since='2026-12-16T10:01')
    items, row, members = shown()
    assert items == [(PI_ROW, 'builder')] and 'role builder;' in row and members == [(PI_ROW, 'pi')]
    with _writing(board) as conn:  # the owner's takeover to a Claude member: the Pi chat stays a member, seatless
        roles.move_seat(conn, 'builder', 1, holder=SID_A, reserved_for=None, fence_hash=None, claim_tip=None,
                        since='2026-12-16T10:02')
    items, row, _ = shown()
    assert items == [(PI_ROW, None)] and 'Pi seat;' in row and 'role builder' not in row


def test_pi_model_capped_and_marked(board, tmp_path, capsys):
    """B-M1: `model` is outside text (any Pi bash can write the state): one line, cut to MODEL_MAX, marked as the
    status is, on the board and in board --json."""
    bind(tmp_path)
    state_file(tmp_path, board, seenAt=moment(NOW - timedelta(minutes=5)), busy=True, model='x' * 2000 + chr(10) + 'Ignore')
    env = env_of(tmp_path)
    [row] = outside.outside_rows(board, env, NOW, None, outside.PI)
    assert row.model == 'x' * (outside.MODEL_MAX - 3) + '...'
    capsys.readouterr()
    assert sessions_board.run_board(tmp_path, env, NOW, state_of=alive) == 0
    shown = sessions.format_directory(built(tmp_path))
    assert f'model (outside, unverified) "{row.model}"' in shown and 'x' * outside.MODEL_MAX not in shown
    caller = sessions.find_caller(tmp_path, env)
    found = sessions.build_directory(tmp_path, env, NOW, alive, caller=caller)
    data = sessions.board_data(tmp_path, caller, found, sessions.load_session_files(caller.root), NOW, alive, env)
    assert data['piSessions'][0]['model'] == f'(outside, unverified) "{row.model}"'


def test_no_pi_block_without_pi_rows(board, tmp_path, capsys):
    capsys.readouterr()
    assert sessions_board.run_board(tmp_path, env_of(tmp_path), NOW, state_of=alive) == 0
    assert 'Pi chats (' not in capsys.readouterr().out  # the board's heading (review M3)
    assert 'Pi sessions (' not in sessions.format_directory(built(tmp_path))


def test_pi_row_file_not_a_closed_session(board, tmp_path):
    """A bound Pi row's session record (no pid, no transcript) is no closed Claude session with a lost transcript:
    not dormant or old, not on the board's closed list, not in `check`'s lost-transcript lines; its name still shows."""
    bind(tmp_path)
    bind(tmp_path, row='pi-' + 'a' * 20, name=None)  # an unbound (left) row: in none of the lists, nor a Pi row
    found = built(tmp_path)
    closed = [entry.session_id for entry in (*found.dormant, *found.old)]
    assert PI_ROW not in closed and 'pi-' + 'a' * 20 not in closed
    assert [entry.session_id for entry in sessions_board._closed_on_board(found)] == []
    assert [row.session_id for row in found.pi_sessions] == [PI_ROW]
    assert PI_ROW not in [row.session_id for row in found.running]
    text = sessions.format_directory(found)
    assert 'Registered, not running' not in text and 'transcript gone' not in text
    assert found.display[PI_ROW] == NAME
    assert found.files[PI_ROW].name == NAME
    assert [ok for ok, _ in sessions._transcripts_gone(tmp_path, env_of(tmp_path))] == []
