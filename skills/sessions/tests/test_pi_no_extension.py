"""A Pi started without Sinter's extension (spec D5): a bound row's caller carries the extension's env mark, its sha256
the state's extensionMark; absent or wrong -> PI_NO_EXTENSION for every verb, bare `external` too, and noExtensionAt
written; join needs the mark besides extensionSeenAt; the listing and board mark the row until a start with the
extension; inbox and go refused, so no work reaches it. Pi's tree is a fake path (no git). Temp roots only."""
import importlib.util
import json
import os
from datetime import timedelta
from pathlib import Path

import pytest

import outside_hook_core as core
import sessions
import sessions_outside
import sessions_outside_rows as outside_rows
import sessions_pi_caller as caller
import sessions_pi_session
from helpers import NOW, SID_A, SID_C, START, alive, coordinated, coordinator_file, crew, me, project, store, use_home
from outside_cases import PI_MARK, fake_tree, pi_env, pi_session_file

ROLE = 'mapper'
NAME = 'pi:mapper'
CHAT = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
SEEN = '2026-10-06T19:00:00Z'  # the extension's start, before NOW
STAMP = '2026-10-06T19:10:00Z'
PREFIX = 'python "C:/cfg/skills/sessions/sessions.py"'
HOOK_FILE = Path(__file__).resolve().parents[1] / 'skill' / 'pi' / 'pi_session_hook.py'
SPEC_TEXT = ("This Pi was started without Sinter's extension (or before it was installed): quit and start Pi again "
             "without -ne, then run this again.")
OTHER_MARK = 'cd' * 32
MARKED = '(no extension: restart Pi)'


def stamp(moment):
    return moment.strftime(core.STAMP_FORMAT)


def state_path(chat=CHAT):
    return core.state_file(Path(os.environ['SINTER_PI_STATE']), core.row_id(chat, core.PI_PREFIX))


def state(chat=CHAT):
    return json.loads(state_path(chat).read_text(encoding='utf-8'))


def started(chat=CHAT, mark=PI_MARK, seen=SEEN):
    """The state file the hook's `start` leaves (before pi_env, which writes one only when absent): extensionSeenAt,
    and the mark's digest when the extension had one."""
    path = state_path(chat)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {core.KEY_PROJECT: os.path.realpath(Path.cwd()), **({core.KEY_EXTENSION_SEEN_AT: seen} if seen else {}),
            **({core.KEY_EXTENSION_MARK: core.mark_digest(mark)} if mark is not None else {})}
    path.write_text(json.dumps(data), encoding='utf-8')


def env(tmp_path, chat=CHAT, mark=PI_MARK):
    """A Pi bash shell's env; `mark` None: none (a Pi run with -ne, or before the extension was installed)."""
    shell = {key: value for key, value in pi_env(chat).items() if key != core.PI_MARK_ENV}
    return {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'PI_CODING_AGENT_DIR': str(tmp_path / 'pi-agent'),
            **shell, **({core.PI_MARK_ENV: mark} if mark is not None else {})}


def pi(tmp_path, *argv, chat=CHAT, mark=PI_MARK, at=NOW):
    return sessions.main(['pi', 'session', *argv], env(tmp_path, chat, mark), at)


def named(folder, chat=CHAT):
    with sessions._reading(folder) as conn:
        found = conn.execute('SELECT name FROM sessions WHERE conversation_id = ?',
                             (core.row_id(chat, core.PI_PREFIX),)).fetchone()
    return found['name'] if found is not None else None


@pytest.fixture
def board(tmp_path, monkeypatch):
    """Acme coordinated, `pi:mapper` on its outside list, the prefix file a temp one, make_tree without git; nobody
    joined yet."""
    use_home(monkeypatch, tmp_path / 'home')
    monkeypatch.setenv('PI_CODING_AGENT_DIR', str(tmp_path / 'pi-agent'))
    crew(tmp_path)
    folder = project(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    with sessions._writing(folder) as conn:
        store.add_external(conn, NAME, STAMP)
    prefix = tmp_path / 'skill' / 'pi-command.json'
    prefix.parent.mkdir()
    prefix.write_text(json.dumps({'prefix': PREFIX}), encoding='utf-8')
    monkeypatch.setattr(sessions_pi_session, 'PREFIX_FILE', prefix)
    monkeypatch.setattr(sessions_pi_session, 'make_tree', fake_tree)
    return folder


@pytest.fixture
def joined(board, tmp_path):
    """CHAT joined as pi:mapper from a Pi with the extension (its mark in the env, its digest in the state)."""
    started()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert state()[core.KEY_BOUND][core.BOUND_NAME] == NAME
    return board


def test_refusal_text_is_the_specs():
    assert caller.PI_NO_EXTENSION == SPEC_TEXT


def test_matching_mark_runs_the_verb(joined, tmp_path, capsys):
    capsys.readouterr()
    assert pi(tmp_path, 'status', '--doing', 'Mapping the coast') == 0
    assert caller.PI_NO_EXTENSION not in capsys.readouterr().out
    assert core.KEY_NO_EXTENSION_AT not in state()
    assert sessions.main(['external'], env(tmp_path), NOW) == 0  # bare `external` too


@pytest.mark.parametrize('mark', [None, '', OTHER_MARK], ids=['absent', 'empty', 'other'])
def test_bound_row_without_its_mark_refused_and_recorded(joined, tmp_path, capsys, mark):
    capsys.readouterr()
    assert pi(tmp_path, 'status', '--doing', 'x', mark=mark) == 2
    assert caller.PI_NO_EXTENSION in capsys.readouterr().out
    assert state()[core.KEY_NO_EXTENSION_AT] == stamp(NOW)
    later = NOW + timedelta(minutes=3)
    assert sessions.main(['external'], env(tmp_path, mark=mark), later) == 2  # bare `external` included
    assert caller.PI_NO_EXTENSION in capsys.readouterr().out
    assert state()[core.KEY_NO_EXTENSION_AT] == stamp(later)
    assert named(joined) == NAME and state()[core.KEY_BOUND][core.BOUND_NAME] == NAME  # nothing else changed


def test_state_without_a_digest_refuses_any_mark(joined, tmp_path, capsys):
    """A state whose last start carried no mark (an extension copy older than the mark): no caller matches."""
    data = state()
    data.pop(core.KEY_EXTENSION_MARK)
    state_path().write_text(json.dumps(data), encoding='utf-8')
    capsys.readouterr()
    assert pi(tmp_path, 'status', '--doing', 'x') == 2
    assert caller.PI_NO_EXTENSION in capsys.readouterr().out


STATE_LOST = ('deleted', 'damaged', 'state folder elsewhere', 'LOCALAPPDATA dropped')


def lose_state(case, shell, tmp_path, monkeypatch):
    """The row's state file gone from where the command reads it: deleted, damaged, or {pi_state} moved (the command's
    SINTER_PI_STATE an empty folder; no SINTER_PI_STATE and no LOCALAPPDATA: the home fallback, temp here)."""
    if case == 'deleted':
        state_path().unlink()
    elif case == 'damaged':
        state_path().write_text('{damaged', encoding='utf-8')
    elif case == 'state folder elsewhere':
        elsewhere = tmp_path / 'elsewhere'
        elsewhere.mkdir()
        shell['SINTER_PI_STATE'] = str(elsewhere)
    else:
        assert Path.home().is_relative_to(tmp_path)  # the fallback {pi_state} stays under the test's folder
        for name in ('SINTER_PI_STATE', 'LOCALAPPDATA'):
            monkeypatch.delenv(name, raising=False)
            shell.pop(name, None)


@pytest.mark.parametrize('case', STATE_LOST)
def test_bound_in_database_refused_without_its_mark_whatever_the_state(joined, tmp_path, capsys, monkeypatch, case):
    """The database binds the row: a missing, damaged or moved state file never lets a caller without the mark in."""
    shell = env(tmp_path, mark=None)  # built first: pi_env writes a state file only when there is none
    lose_state(case, shell, tmp_path, monkeypatch)
    capsys.readouterr()
    assert sessions.main(['pi', 'session', 'status', '--doing', 'x'], shell, NOW) == 2
    assert caller.PI_NO_EXTENSION in capsys.readouterr().out
    shell[core.PI_MARK_ENV] = PI_MARK  # the right mark, but no digest to match where the command reads: refused too
    assert sessions.main(['pi', 'session', 'status', '--doing', 'x'], shell, NOW) == 2
    assert caller.PI_NO_EXTENSION in capsys.readouterr().out
    row = core.row_id(CHAT, core.PI_PREFIX)
    with sessions._reading(joined) as conn:
        found = next(each for each in store.read_sessions(conn) if each['sessionId'] == row)
    assert (found.get('status') or {}).get('doing') != 'x'  # nothing saved


def test_damaged_state_refuses_bare_external_without_the_mark(joined, tmp_path, capsys):
    """Bare `external` reads no database: a state file there but unreadable counts as bound."""
    state_path().write_text('{damaged', encoding='utf-8')
    capsys.readouterr()
    assert sessions.main(['external'], env(tmp_path, mark=None), NOW) == 2
    assert caller.PI_NO_EXTENSION in capsys.readouterr().out


def hook_event(tmp_path, event, mark, at):
    """One hook event from the extension, its env carrying `mark`."""
    hook_env = {'SINTER_PI_STATE': os.environ['SINTER_PI_STATE'], 'HOME': str(tmp_path / 'home'),
                'USERPROFILE': str(tmp_path / 'home'), 'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'),
                'PI_CODING_AGENT_DIR': str(tmp_path / 'pi-agent'), core.PI_MARK_ENV: mark}
    return load_hook().reply(event, CHAT, str(Path.cwd()), str(pi_session_file(CHAT)), None, hook_env, at,
                             prefix_files=(sessions_pi_session.PREFIX_FILE,), emit=lambda answer: None)


@pytest.mark.parametrize('case', ('deleted', 'damaged'))
def test_lost_state_restored_by_the_next_event_runs_the_marked_caller(joined, tmp_path, capsys, case):
    """The state lost, then the extension's next event (any, not only start) writes it again with its mark's digest:
    the caller with that mark runs its verbs again; one without it stays refused."""
    shell = env(tmp_path)
    if case == 'deleted':
        state_path().unlink()
    else:
        state_path().write_text('{damaged', encoding='utf-8')
    later = NOW + timedelta(minutes=2)
    assert hook_event(tmp_path, 'turn', PI_MARK, later)['bound'] is True
    assert state()[core.KEY_EXTENSION_MARK] == core.mark_digest(PI_MARK)
    capsys.readouterr()
    assert sessions.main(['pi', 'session', 'status', '--doing', 'x'], shell, later) == 0, capsys.readouterr().out
    assert pi(tmp_path, 'status', '--doing', 'x', mark=None, at=later) == 2


def test_start_lost_to_a_held_lock_heals_at_the_next_event(joined, tmp_path, capsys):
    """A start that found the state lock held wrote nothing: the next event with the new mark records its digest."""
    later, new_mark = NOW + timedelta(minutes=5), 'ef' * 32
    with core.locked(core.lock_file(state_path())):
        hook_event(tmp_path, 'start', new_mark, later)
    assert state()[core.KEY_EXTENSION_MARK] == core.mark_digest(PI_MARK)  # the start wrote nothing
    hook_event(tmp_path, 'turn', new_mark, later)
    assert state()[core.KEY_EXTENSION_MARK] == core.mark_digest(new_mark)
    assert state()[core.KEY_EXTENSION_SEEN_AT] == stamp(later)
    assert pi(tmp_path, 'status', '--doing', 'x', mark=new_mark, at=later) == 0
    assert pi(tmp_path, 'status', '--doing', 'x', mark=PI_MARK, at=later) == 2


def test_inbox_and_go_refused_so_no_work_reaches_it(joined, tmp_path, capsys):
    """Item 5: go and inbox need the mark like every verb: a row refused so is handed no message or job."""
    with sessions._writing(joined) as conn:
        store.post_outbox(conn, NAME, SID_A, 'guns', 'Map the reef next.', STAMP)
    capsys.readouterr()
    assert pi(tmp_path, 'inbox', mark=None) == 2
    assert pi(tmp_path, 'go', '--entry', 'j1', mark=None) == 2
    out = capsys.readouterr().out
    assert out.count(caller.PI_NO_EXTENSION) == 2 and 'Map the reef next.' not in out
    with sessions._reading(joined) as conn:
        assert len(store.unread_outbox(conn, NAME)) == 1
    assert pi(tmp_path, 'inbox') == 0
    assert 'Map the reef next.' in capsys.readouterr().out


def test_join_needs_the_mark_too(board, tmp_path, capsys):
    started(seen=None)  # no extensionSeenAt: today's refusal first
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert sessions_outside.NO_EXTENSION in capsys.readouterr().out
    started()
    for mark in (None, OTHER_MARK):
        assert pi(tmp_path, 'join', '--role', ROLE, mark=mark) == 2
        assert caller.PI_NO_EXTENSION in capsys.readouterr().out
        assert named(board) is None and core.KEY_BOUND not in state()
        assert state()[core.KEY_NO_EXTENSION_AT] == stamp(NOW)
    started(mark=None)  # the last start carried no mark
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert caller.PI_NO_EXTENSION in capsys.readouterr().out
    started()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert named(board) == NAME


def test_unbound_caller_lists_as_today(board, tmp_path, capsys):
    """Bare `external` from a never-joined Pi without the mark: the list, as before, nothing written."""
    started()
    assert sessions.main(['external'], env(tmp_path, mark=None), NOW) == 0
    assert caller.PI_NO_EXTENSION not in capsys.readouterr().out
    assert core.KEY_NO_EXTENSION_AT not in state()


def load_hook():
    spec = importlib.util.spec_from_file_location('pi_session_hook_for_no_extension', HOOK_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def board_view(tmp_path):
    """(the listing's Pi row line, board --json's piSessions item) as the coordinator sees them."""
    view = {**me(tmp_path, sid=SID_C, pid=102), 'SINTER_PI_STATE': os.environ['SINTER_PI_STATE'],
            'PI_CODING_AGENT_DIR': str(tmp_path / 'pi-agent')}
    found = sessions.find_caller(tmp_path, view)
    directory = sessions.build_directory(tmp_path, view, NOW, alive, caller=found)
    [line] = [line for line in sessions.format_directory(directory).splitlines() if NAME in line]
    data = sessions.board_data(tmp_path, found, directory, sessions.load_session_files(found.root), NOW, alive, view)
    [item] = data['piSessions']
    return line, item


def test_listing_marks_the_row_until_a_start_with_the_extension(joined, tmp_path, capsys):
    line, item = board_view(tmp_path)
    assert MARKED not in line and item['noExtension'] is False
    assert pi(tmp_path, 'status', '--doing', 'x', mark=None) == 2
    line, item = board_view(tmp_path)
    assert MARKED in line and item['noExtension'] is True
    assert outside_rows.NO_EXTENSION_SHOWN == MARKED
    later, new_mark = NOW + timedelta(minutes=5), 'ef' * 32  # Pi started again with the extension: a new mark
    hook_env = {'SINTER_PI_STATE': os.environ['SINTER_PI_STATE'], 'HOME': str(tmp_path / 'home'),
                'USERPROFILE': str(tmp_path / 'home'), 'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'),
                'PI_CODING_AGENT_DIR': str(tmp_path / 'pi-agent'), core.PI_MARK_ENV: new_mark}
    load_hook().reply('start', CHAT, str(Path.cwd()), str(pi_session_file(CHAT)), None, hook_env, later,
                      prefix_files=(sessions_pi_session.PREFIX_FILE,), emit=lambda answer: None)
    line, item = board_view(tmp_path)
    assert MARKED not in line and item['noExtension'] is False
    assert pi(tmp_path, 'status', '--doing', 'x', mark=PI_MARK, at=later) == 2  # the old mark no longer matches
    assert pi(tmp_path, 'status', '--doing', 'x', mark=new_mark, at=later) == 0
