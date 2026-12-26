"""A chat whose role moved on gets no new work: each place the scan finds putting work on a chat refuses, sends on or
leaves the chat's own work alone (what the scan cannot see: landings()). Process answers injected; every database in
the test's temp folder."""
import ast
import re
from pathlib import Path

import pytest

import outside_hook_process
import role_identity as identity
import sessions
import sessions_land_run as land_run
import sessions_notes_store as notes_store
import sessions_pi_session
import sessions_reach as reach
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, cli, coordinated, coordinator_file, crew, project,
                     put_file, triaged)
from outside_cases import harness  # noqa: F401 -- the fixture
from sessions_base import Refusal, Who
from sessions_land_state import LandError
from sessions_route import NO_LABEL
from test_ag_verbs import _handover_started, ag, board, joined, note_file  # noqa: F401 -- fixtures too
from test_role_commands import CLAUDE_WALK, SHELL_WALK, Console, run
from test_role_work import job

ROLE = 'rivers'
SKILL = Path(sessions.__file__).resolve().parent
AT = '2026-10-06T10:00:00Z'
NAMES = {SID_A: ('guns', 100), SID_B: ('ships', 101), SID_C: ('terrain', 102)}
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
OUTSIDE = 'antigravity:builder'

# -- every place that puts work on a chat ------------------------------------------------------------------------------

INSERTS = re.compile(r'INSERT (?:OR \w+ )?INTO (?:jobs|notes|waits|projects)\b')
OWNS = re.compile(r'UPDATE (?:jobs|notes) SET (?:.*, )?owner = |UPDATE projects SET (?:lead\b|\{)|UPDATE waits SET on_',
                  re.DOTALL)
CALLS = {'add_ask': 'sessions_store', 'queue_work': 'sessions_coordinator_store', 'file_external': 'sessions_external_store',
         'add_note': 'sessions_notes_store', 'new_job': 'sessions_store', 'reopen_job': 'sessions_store',
         'move_job': 'sessions_owner', 'reown_open_jobs': 'sessions_store', 'move_work': 'sessions_role_work',
         'move_lines_on': 'sessions_role_work',
         '_merge': 'sessions_store', '_save_coordinator': 'sessions_coordination', 'new_project': 'sessions_store',
         'change_project': 'sessions_store', 'write_session': 'sessions_store',
         'write_coordinator': 'sessions_coordination'}  # call -> where it is made
STORE, REFUSED = 'the write itself: its callers are below', 'refused'
OWN, FOLLOWS, NO_WORK = "the chat's own work", "goes to the job's owner", 'puts no work on a chat'
COORDINATOR, CHECKED, PI_ROWS = 'to the coordinator', 'checked before it', 'Pi rows only'
LANDINGS = {
    ('sessions_store', '_merge'): STORE, ('sessions_store', '_write_backlog'): STORE,
    ('sessions_store', '_own_row'): STORE, ('sessions_store', '_write_former'): STORE,
    ('sessions_store', 'write_session'): STORE, ('sessions_store', 'reown_open_jobs'): STORE,
    ('sessions_store', 'forget_session'): STORE, ('sessions_store', 'new_job'): STORE,
    ('sessions_store', 'set_next_list'): OWN, ('sessions_store', 'new_project'): STORE,
    ('sessions_store', 'change_project'): STORE, ('sessions_coordinator_store', 'write_coordinator'): STORE,
    ('sessions_coordinator_store', 'queue_work'): STORE, ('sessions_external_store', 'file_external'): STORE,
    ('sessions_notes_store', '<module>'): STORE, ('sessions_notes_store', 'add_note'): STORE,
    ('sessions_notes_store', 'move_job_notes'): STORE, ('sessions_owner', 'move_job'): STORE,
    ('sessions_role_work', 'move_work'): STORE, ('sessions_role_work', '_move_jobs'): STORE,
    ('sessions_role_work', '_move_waits'): STORE, ('sessions_role_work', 'move_lines_on'): STORE, ('sessions_files', 'write_session_file'): STORE,
    ('sessions_coordination', 'write_coordinator'): STORE, ('sessions_coordination', '_save_coordinator'): STORE,
    ('sessions_work', '_queue_as_coordinator'): REFUSED, ('sessions_work', '_queue_for_peer'): REFUSED,
    ('sessions_external', 'file_sent'): REFUSED, ('sessions_external', 'run_release'): COORDINATOR,
    ('sessions_land_press', 'asked'): "the chat's own ask, on its own record: no work is put on it",
    ('sessions_ask', '_ask_for'): REFUSED, ('sessions_owner', '_own_move'): REFUSED,
    ('sessions_owner', '_for_owner'): REFUSED, ('sessions_owner', 'write'): CHECKED,
    ('sessions_project_commands', '_new_project'): REFUSED, ('sessions_project_commands', '_change_project'): REFUSED,
    ('sessions_project_commands', '_close_project'): NO_WORK, ('sessions_day', '_grant_to'): REFUSED,
    ('sessions_labels', 'file_labelled'): 'a note: queue refuses before it, backlog lets it through',
    ('sessions_outside_verbs', 'run_done'): "to the role's holder, else its shelf",
    ('sessions_advance', 'run_plan'): NO_WORK, ('sessions_advance', 'advance_plan'): OWN,
    ('sessions_plan_run', 'run_add'): REFUSED, ('sessions_plan_run', 'run_advance_outside'): NO_WORK,
    ('sessions_go', '_go_job'): OWN, ('sessions_jobs', '_skill'): OWN, ('sessions_jobs', '_plan'): OWN,
    ('sessions_work', 'run_job'): OWN, ('sessions_work', '_reopen'): 'its own job, with how to hand it over',
    ('sessions_fold', 'reopen_closed_with'): 'its own job, with how to hand it over',
    ('sessions_relabel', '_note_to_work'): 'refused, but for the owner itself',
    ('sessions_relabel', '_job_to_note'): OWN, ('sessions_relabel', '_tell'): FOLLOWS,
    ('sessions_repeat', 'file_copy'): FOLLOWS, ('sessions_owner', 'tell'): FOLLOWS,
    ('sessions_handover', 'end_waits_on'): 'the wait moved with the role',
    ('sessions_offer', '_tell'): COORDINATOR, ('sessions_role_tasks', 'tell_of_seat'): COORDINATOR,
    ('sessions_pi_session', '_queue_notice'): COORDINATOR, ('sessions_role_release', 'hand_over'): 'the move of the role',
    ('sessions_role_reopen', '_open_again'): "to the role's holder, a chat's own job to that chat",
    ('sessions_role_job', '_close'): "the closer's line, to who has the role's work",
    ('sessions_role_job', '_new'): "its own work, or its role's while it holds one: on standby it holds none",
    ('sessions_role_job', '_open_again'): OWN, ('sessions_role_own', 'follow'): "the chat's own work, to its id now",
    ('sessions_role_tasks', '_new_job'): 'the move of the role: to its new holder or its shelf',
    ('sessions_role_tasks', 'tell_of_claim'): COORDINATOR,
    ('sessions_outside_takeover', 'take_over'): PI_ROWS, ('sessions_outside_takeover', '_repoint_waits'): PI_ROWS,
    ('sessions_outside_takeover', '_write_coordinator'): PI_ROWS, ('sessions_merge_fold', 'fold_source'): CHECKED,
    ('sessions_merge_fold', '_waits'): CHECKED, ('sessions_merge_apply', '_coordinator'): CHECKED,
    **{('sessions_merge_back_jobs', name): "its own again, a role's work never" for name in (
        '_put_jobs_back', '_put_leads_back', 'put_back')},
    ('sessions_merge_undo', '_undo'): 'a notice of the undo, not work',
    ('sessions_outside_verbs', 'run_go'): OWN, ('sessions_outside_verbs', 'run_status'): OWN,
    ('sessions_outside_verbs', '_clear_doing'): OWN, ('sessions_outside', 'run_join'): NO_WORK,
    ('sessions_outside', 'run_leave'): NO_WORK, ('sessions_pi_session', '_join_locked'): NO_WORK,
    ('sessions_pi_seat', '_gain'): NO_WORK, ('sessions_pi_seat', '_lose'): NO_WORK,
    ('sessions_role', '_mirror_holder'): NO_WORK, ('sessions_role_seat', '_mirror'): NO_WORK,
    ('sessions_seat_move', 'take'): NO_WORK,
    ('sessions_setup', 'run_register'): NO_WORK,
    ('sessions_day', '_change_day'): NO_WORK, ('sessions_park_verb', 'run_park'): NO_WORK, ('sessions_day', '_roll'): NO_WORK,
    ('sessions_usage', 'keep_reading'): NO_WORK, ('sessions_usage', 'answer_requests'): NO_WORK}


def sql_of(node):
    if isinstance(node, ast.JoinedStr):
        return ''.join(part.value if isinstance(part, ast.Constant) else '{}' for part in node.values)
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ''


MOVES_THE_SEAT = {  # (module, function) -> what happens to the role's work there
    ('sessions_role_seat', '_claim'): 'moves it', ('sessions_role_seat', 'takeover'): 'moves it',
    ('sessions_role_seat', '_release'): 'moves it',
    ('sessions_seat_move', 'take'): "none: the coordinator's seat moves alone",
    ('sessions_seat_move', '_bind'): 'none: it names the holder the seat had',
    ('sessions_pi_session', 'take_seat'): 'refuses a role that carries work',
    ('sessions_pi_session', 'release_seat'): 'none: a Pi chat never holds such a role',
    ('sessions_pi_roles_migrate', '_migrate_role'): 'none: a schema upgrade, before any shelf'}


def landings():
    """(module, function) of every such write or call in the sessions skill's code, and of every move of a seat. A bare
    call of a module's own function that
    only shares the name is another thing. Not seen: a call under another name (import as, getattr), SQL joined with +
    or with its column filled in, the chat a stuck line names (UPDATE statuses), and callers of write_session_file and
    _write_own, which save the caller's own record, its wait and backlog in it."""
    found, seats = set(), set()
    for path in SKILL.glob('**/*.py'):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        made_here = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}

        def look(node, inside):
            for child in ast.iter_child_nodes(node):
                within = child.name if isinstance(child, ast.FunctionDef) and inside == '<module>' else inside
                called = child.func if isinstance(child, ast.Call) else None
                name = getattr(called, 'attr', None) or getattr(called, 'id', None)
                if name == 'move_seat':
                    seats.add((path.stem, within))
                ours = name in CALLS and not (isinstance(called, ast.Name) and name in made_here
                                              and path.stem != CALLS[name])
                if ours or INSERTS.search(sql_of(child)) or OWNS.search(sql_of(child)):
                    found.add((path.stem, within))
                look(child, within)
        look(tree, '<module>')
    return found, seats


def test_every_place_that_puts_work_on_a_chat_or_moves_a_seat_is_known(folder):
    found, seats = landings()
    assert not (new := found - set(LANDINGS)), f'say what happens there when the chat is on standby: {sorted(new)}'
    assert not (gone := set(LANDINGS) - found), f'no longer puts work on a chat, take it off the table: {sorted(gone)}'
    assert seats == set(MOVES_THE_SEAT)
    with sessions._writing(folder) as conn, pytest.raises(Refusal, match='carries work'):
        sessions_pi_session.take_seat(conn, ROLE, 'pi:rivers', 'pi-1', roles.binding(conn, ROLE), 'now')


# -- what each does ----------------------------------------------------------------------------------------------------

@pytest.fixture
def folder(tmp_path, monkeypatch):
    """guns, ships and terrain running, terrain the coordinator with its day open; the role's jobs moved from guns to
    ships."""
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, triage=triaged())
    found = project(tmp_path)
    (found / '.git').mkdir()
    monkeypatch.chdir(found)
    for system in ('_windows_state', '_linux_state', '_darwin_state'):  # below the commands' bound defaults
        monkeypatch.setattr(outside_hook_process, system, alive)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    for sid in NAMES:
        put_file(tmp_path, sid, 'Mine.', name=NAMES[sid][0])
    put_file(tmp_path, SID_D, 'Closed.', name='decks')
    with sessions._writing(found) as conn:
        store.add_external(conn, OUTSIDE, AT)
    moved_on(found)
    return found


def moved_on(found, holder=SID_B, old=SID_A, moved=True):
    with sessions._writing(found) as conn:
        for sid in {old, holder} - {None}:
            row = store.key_of(conn, sid)
            roles.add_member(conn, roles.Member(ROLE, str(row), row, 'claude', None, None, 'x', AT, 'session', None))
        seen = roles.binding(conn, ROLE)
        roles.move_seat(conn, ROLE, seen.revision if seen else None, reserved_for=None, fence_hash=None, claim_tip=None,
                        since=AT, holder=str(store.key_of(conn, holder)) if holder else None)
        if moved:
            work.make_shelf(conn, ROLE)


def make_job(found, sid, title='Moss', **columns):
    with sessions._writing(found) as conn:
        return job(conn, store.key_of(conn, sid), title, **columns)


def as_chat(tmp_path, sid, *argv):
    given = {'CLAUDE_CODE_SESSION_ID': sid, 'CLAUDE_PID': str(NAMES[sid][1])} if sid else {}
    return cli(tmp_path, *argv, **given)


def landed(found):
    """All that could hold new work, but the job a refusal is about."""
    with sessions._reading(found) as conn:
        return [[tuple(row) for row in conn.execute(f'SELECT * FROM {table}')]
                for table in ('jobs', 'notes', 'asks', 'waits', 'projects', 'statuses', 'coordinator', 'former_ids')]


REFUSALS = {
    'queue, coordinator': (SID_C, 'queue', 'guns', '--job', 'Sights', '--work'),
    'queue, another chat': (SID_B, 'queue', 'guns', '--job', 'Sights', '--work'),
    'queue, no label': (SID_B, 'queue', 'guns', '--job', 'Sights'),
    'queue, a note': (SID_B, 'queue', 'guns', '--job', 'Sights', '--note'),
    "queue, into the holder's job": (SID_C, 'queue', 'guns', '--job', 'Sights', '--into', 'j{role}'),
    'backlog add': (SID_A, 'backlog', 'add', '--from', 'ships', '--job', 'Sights', '--text', 'All of it.', '--work'),
    'backlog add, a part': (SID_A, 'backlog', 'add', '--from', 'ships', '--job', 'j{role}', '--text', 'A part.'),
    'send from outside': (None, 'send', '--external', OUTSIDE, '--to', 'guns', '--text', 'Paint it.'),
    'ask --for': (SID_C, 'ask', '--for', 'guns', '--why', 'Which colour?'),
    'job --owner': (SID_B, 'job', 'j{role}', '--owner', 'guns'),
    'grant': (SID_C, 'grant', 'guns', '--count', '1', '--tasks', 'j{role}'),
    'plan add': (SID_C, 'plan', 'add', 'guns', '--count', '1', '--tasks', 'j{role}'),
    'grant, no job named': (SID_C, 'grant', 'guns', '--count', '1', '--tasks', 'The third part of the rivers plan'),
    'relabel': (SID_C, 'relabel', 'n{note}', '--work'),
    'wait --on': (SID_B, 'wait', '--on', 'guns', '--job', 'the sights', '--then', 'go on'),
    'status --on': (SID_B, 'status', '--stuck', 'the sights', '--on', 'guns'),
    'project --lead': (SID_C, 'project', 'new', 'Bridge', '--lead', 'guns'),
    'merge': (SID_A, 'merge', '--from', 'decks', '--note', 'Mine.', '--name', 'guns'),
    'adopt': (SID_A, 'adopt', 'decks'),
    'land': (SID_A, 'land', 'j{role}-moss')}
SAID = {'queue, no label': NO_LABEL,  # as to any chat
        'backlog add': f'You do not hold {ROLE}: ships (Claude) does.',
        'backlog add, a part': f'You do not hold {ROLE}: ships (Claude) does.',
        'send from outside': f'guns takes no new work: send it to {SID_B[:8]}.'}  # role and holder are private names


@pytest.mark.parametrize('place', REFUSALS)
def test_new_work_for_a_chat_whose_role_moved_on_is_refused(folder, tmp_path, capsys, place):
    sid, *argv = REFUSALS[place]
    number = make_job(folder, SID_B)
    with sessions._writing(folder) as conn:
        note = notes_store.add_note(conn, store.key_of(conn, SID_A), 'Sights', 'All of it.', 'label', 'handover', AT,
                                    origin_from=store.key_of(conn, SID_B), origin_name='ships')
    (folder / 'private-names.local.txt').write_text(f'{ROLE}\nships\n', encoding='utf-8')
    before = landed(folder)
    if place == 'queue, coordinator':  # the mod reads it before it files a message
        built = sessions.build_directory(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)}, NOW, alive)
        said = [reach._standby_refusal(folder, built, Who(NAMES[each][0], each)) for each in (SID_A, SID_B)]
        assert said[0].startswith(f'guns does not hold {ROLE}: ships (Claude) does.') and said[1] is None
    argv = [word.format(role=number, note=note) for word in argv]
    if place == 'land':
        env = {'CLAUDE_CONFIG_DIR': str(tmp_path), identity.SESSION_ENV: SID_A}
        with pytest.raises(LandError) as refused:
            land_run.land_power(folder, env, argv[1])
        said, code = str(refused.value), 2
        land_run.land_power(folder, env, 'moss')  # names no job
        land_run.land_power(folder, {**env, identity.SESSION_ENV: SID_B}, argv[1])  # the holder
        moved_on(folder, old=SID_C)
        land_run.land_power(folder, {**env, identity.SESSION_ENV: SID_C}, argv[1])  # the coordinator, a member too
    else:
        code = as_chat(tmp_path, sid, *argv)
        said = ''.join(capsys.readouterr())
    assert SAID.get(place, f'guns does not hold {ROLE}: ships (Claude) does.') in said
    assert place != 'send from outside' or ROLE not in said
    assert code == (1 if place == 'merge' else 2)  # a merge lists what stands against it
    assert landed(folder) == before


def test_after_a_takeover_from_a_silent_chat_its_old_name_takes_no_work(folder, tmp_path, monkeypatch, capsys):
    moved_on(folder, holder=SID_A, moved=False)
    number = make_job(folder, SID_A)
    with sessions._writing(folder) as conn:
        target = str(store.key_of(conn, SID_B))
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', Console)
    monkeypatch.setattr('role_facts._run', lambda argv, cwd: (0, '{}' if '--json' in argv else ''))
    monkeypatch.setattr('sessions_role_seat._main_tip', lambda project: None)
    assert run(tmp_path, 'claim', ROLE, '--takeover', '--to', target, sid=None) == 0
    capsys.readouterr()
    assert as_chat(tmp_path, SID_C, 'queue', 'guns', '--job', 'Sights', '--work') == 2
    assert 'ships (Claude) does' in ''.join(capsys.readouterr())
    with sessions._reading(folder) as conn:
        assert [row['id'] for row in conn.execute('SELECT id FROM jobs WHERE owner = ?', (int(target),))] == [number]


@pytest.mark.parametrize('held', [True, False])
def test_an_outside_chats_done_note_goes_where_the_role_is(harness, joined, tmp_path, capsys, held):  # noqa: F811
    number = _handover_started(harness, joined, tmp_path, capsys)  # filed by guns
    with sessions._writing(joined) as conn:
        store.party(conn, SID_B, 'ships')
        conn.execute("UPDATE sessions SET name = 'guns', has_file = 1 WHERE conversation_id = ?", (SID_A,))
    moved_on(joined, holder=SID_B if held else None)
    capsys.readouterr()
    assert ag(harness, tmp_path, 'status', '--stuck', 'the sights', '--on', 'guns') == 2
    assert 'guns takes no new work' in ''.join(capsys.readouterr())
    assert ag(harness, tmp_path, 'done', f'j{number}', '--note-file', note_file(tmp_path, 'Gun fitted.')) == 0
    with sessions._reading(joined) as conn:
        owner = conn.execute("SELECT owner FROM jobs WHERE origin = 'external'").fetchone()['owner']
        assert owner == (store.key_of(conn, SID_B) if held else work.shelf_row(conn, ROLE))


@pytest.mark.parametrize('moved', [True, False])
def test_a_chats_own_work_and_a_role_that_never_moved_go_on_as_before(folder, tmp_path, capsys, moved):
    own = make_job(folder, SID_A, 'Mine', current=1)
    closed = make_job(folder, SID_A, 'Closed one', closed_at=AT, closed_how='done')
    if not moved:  # as in a project whose role was never handed on: a member, and no work ever went with the seat
        with sessions._writing(folder) as conn:
            conn.execute('DELETE FROM sessions WHERE id = ?', (work.shelf_row(conn, ROLE),))
        assert as_chat(tmp_path, SID_C, 'queue', 'guns', '--job', 'Sights', '--work') == 0
        assert as_chat(tmp_path, SID_B, 'wait', '--on', 'guns', '--job', 'the sights', '--then', 'go on') == 0
    assert as_chat(tmp_path, SID_C, 'grant', 'guns', '--count', '1', '--tasks', f'j{own}') == 0
    assert as_chat(tmp_path, SID_C, 'ask', '--for', 'guns', '--why', 'Which colour?') == 0
    assert as_chat(tmp_path, SID_A, 'wait', '--on', 'ships', '--job', 'the sights', '--then', 'go on') == 0
    assert as_chat(tmp_path, SID_C, 'queue', 'guns', '--job', 'The second part too', '--into', f'j{own}') == 0
    assert as_chat(tmp_path, SID_A, 'job', 'new', 'Another of mine') == 0
    assert as_chat(tmp_path, SID_A, 'backlog', 'add', '--from', 'terrain', '--job', 'Seen', '--text', 'x', '--note') == 0
    capsys.readouterr()
    assert as_chat(tmp_path, SID_A, 'job', f'j{closed}', 'reopen') == 0
    assert (f'job j{closed} --owner ships' in capsys.readouterr().out) == moved
    nobody = f'{ROLE} (nobody holds it)' if moved else f'{ROLE} is a role nobody holds'
    for holder, said, takes in ((SID_B, f'{ROLE} (ships holds it)', True), (None, nobody, moved)):
        moved_on(folder, holder=holder, moved=False)
        given = make_job(folder, SID_A, 'To give')
        for argv, code in ((('queue', ROLE, '--job', 'Sights', '--work'), 0 if takes else 2),
                           (('job', f'j{given}', '--owner', ROLE), 0 if takes else 2),
                           (('wait', '--on', ROLE, '--job', 'the sights', '--then', 'go on'), 0 if holder else 2)):
            assert as_chat(tmp_path, SID_A, *argv) == code
            assert said in ''.join(capsys.readouterr())
