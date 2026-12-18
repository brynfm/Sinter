"""S2.2 Task 9, moved to j614 S2b T6 (messaging spec D3 Pi, T14): a Pi chat joined to a role is a msg member (member
id = its Pi row id): it sends and reads; a Pi session of another project is refused; a takeover moves its uncollected
messages; the hook's database read counts them from schema 24 only. test_pi_takeover's board (Acme coordinated,
`pi:mapper` listed, session OLD joined); the msg walk a Pi process above, never a real one."""
import sqlite3

import outside_hook_core as core
import role_identity as identity
import sessions
import sessions_msg_store as msg_store
import sessions_pi_caller as pi_caller
import sessions_sender_check as check
import sessions_user_view
from helpers import NOW, SID_A, store
from outside_cases import pi_env
from pi import pi_session_snapshot as snapshots
from sessions_files import _reading, _writing
from test_msg_gate import leveled
from test_pi_takeover import NEW, OLD, ROLE, board, mark, pi, row  # noqa: F401 -- board: the fixture

PI_WALK = [identity.Proc(10, 1, 'pi.exe', 5, '')]


def pi_msg(tmp_path, monkeypatch, *argv, chat=OLD, cwd=None):
    monkeypatch.setattr(sessions_user_view, 'process_walk', lambda: PI_WALK)
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'SINTER_AG_STATE': str(tmp_path / 'ag-state'),
           'PI_CODING_AGENT_DIR': str(tmp_path / 'pi-agent'), **pi_env(chat, cwd)}
    return sessions.main(['msg', *argv], env, NOW)


def put(folder, to_member, body, from_member='1', collected=None):
    with _writing(folder) as conn:
        return msg_store.insert_message(conn, msg_store.Message(
            0, from_member, 'claude', to_member, None, 'note', None, body, f'{body:0>64}'[-64:], '2026-10-06T19:00:00Z',
            collected, 'someone' if collected else None, None))


def claude_row(folder, name='Builder'):
    with _writing(folder) as conn:
        number = store.party(conn, SID_A, name)
        conn.execute('UPDATE sessions SET has_file = 1, name = ? WHERE id = ?', (name, number))
    return number


def messages(folder):
    with _reading(folder) as conn:
        return [msg_store.Message(*found) for found in conn.execute('SELECT * FROM messages ORDER BY id')]


def test_pi_row_sends_and_reads(board, tmp_path, monkeypatch, capsys):
    builder = claude_row(board)
    put(board, row(OLD), 'Please map the parser.')
    capsys.readouterr()
    assert pi_msg(tmp_path, monkeypatch, 'inbox') == 0
    assert 'Please map the parser.' in capsys.readouterr().out
    assert messages(board)[0].collected_by == row(OLD)
    assert pi_msg(tmp_path, monkeypatch, 'send', '--to', 'Builder', '--text', 'Mapped.') == 0
    sent = messages(board)[-1]
    assert (sent.from_member, sent.from_harness, sent.to_member) == (row(OLD), 'pi', str(builder))
    capsys.readouterr()
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), **pi_env(OLD)}
    assert sessions.main(['jobs'], env, NOW) != 0  # other non-`pi session` verbs: still refused
    assert pi_caller.PI_ONLY in capsys.readouterr().out


def test_pi_other_project_refused(board, tmp_path, monkeypatch, capsys):
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    capsys.readouterr()
    assert pi_msg(tmp_path, monkeypatch, 'inbox', chat='0c0c0c0c-elsewhere', cwd=elsewhere) != 0
    assert 'This Pi session belongs to' in capsys.readouterr().out


def test_pi_hook_count_at_24_none_at_23(board):
    put(board, row(OLD), 'One for Pi.')
    put(board, row(OLD), 'Read already.', collected='2026-10-06T19:05:00Z')
    found = snapshots.read(board, row(OLD), NOW)
    assert found is not None and found.name == 'pi:' + ROLE and found.unread == 1
    conn = sqlite3.connect(board / core.DATABASE)
    try:
        conn.execute('PRAGMA user_version = 23')
        conn.commit()
    finally:
        conn.close()
    found = snapshots.read(board, row(OLD), NOW)
    assert found is not None and found.unread is None


def test_leveled_pi_to_pi_judged_as_open_reader(board, tmp_path, monkeypatch, capsys):
    """Spec D4 (R23): a Pi reader is `open`; refused at rule machine, passes at rule open (review M4)."""
    with _writing(board) as conn:
        store.add_external(conn, 'pi:helper', '2026-10-06T19:00:00Z')
    assert pi(tmp_path, 'join', '--role', 'helper', chat=NEW) == 0
    leveled(monkeypatch)  # the sender read restricted data, its rule `machine`: an `open` Pi reader is below it
    assert pi_msg(tmp_path, monkeypatch, 'send', '--to', 'pi:helper', '--text', 'Counts: 3.') == 1
    assert messages(board) == []

    class OpenRule:  # the level's rule `open`: a Pi reader is `open`, below no rule (spec D4); a Claude one never passes
        trusted, reason = True, None

        def rule_for(self, level):
            return 'open'

    def store_of():
        return OpenRule()
    store_of.cache_clear = lambda: None
    monkeypatch.setattr(check, 'process_store', store_of)
    assert pi_msg(tmp_path, monkeypatch, 'send', '--to', 'pi:helper', '--text', 'Counts: 3.') == 0
    assert [(each.from_member, each.to_member) for each in messages(board)] == [(row(OLD), row(NEW))]


def test_pi_takeover_repoints_uncollected(board, tmp_path):
    put(board, row(OLD), 'Waiting.')
    put(board, row(OLD), 'Read by the old chat.', collected='2026-10-06T19:05:00Z')
    mark()
    assert pi(tmp_path, 'join', '--role', ROLE, chat=NEW) == 0
    assert [each.to_member for each in messages(board)] == [row(NEW), row(OLD)]
