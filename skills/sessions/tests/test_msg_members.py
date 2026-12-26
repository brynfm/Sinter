"""Codex chat identity and owner-code admission (S2 task 3, spec docs/s2/2026-12-14-s2-messaging-spec.md D2, D10 T2,
T3): msg join, admit, revoke, leave, members and `speaker`. Walks are fixture Proc lists through sessions_user_view's
seam, the console a fake (conftest makes the real ones raise); clocks fixed; one project store per temp folder."""
import argparse
import hashlib
import json
import re
import sqlite3
from datetime import timedelta

import pytest

import role_identity as identity
import sessions
import sessions_files
import sessions_join_pressed as join_pressed
import sessions_msg
import sessions_msg_members as members
import sessions_msg_ring as msg_ring
import sessions_msg_store as msg_store
import sessions_pi_caller as pi_caller
import sessions_press
import sessions_role_store as roles
import sessions_sender_verbs
import sessions_store as store
import sessions_user_view
from helpers import (NOW, SID_A, SID_B, SID_C, alive, jsonl, patch_all, project, put_file, title, write_record,
                     write_transcript)
from sessions_base import BUSY, DATABASE, Refusal, _stamp
from sessions_role_codex import KEPT_FOR_NONE
from test_role_commands import SHELL_WALK, run as run_role
from test_role_identity import MARKER_ROWS, here, proc

THREAD = 'thread-0001-fixture'
OTHER = 'thread-0002-fixture'
STAMP = _stamp(NOW)
CODE_LINE = re.compile(r'admission code ([A-Z]{6})')


def walk_of(*names):
    """A walk nearest first: pids 10, 11, ... each the next one's child."""
    return [identity.Proc(pid=10 + index, parent=11 + index, name=name, created=1000 - index, command='')
            for index, name in enumerate(names)]


CODEX = walk_of('python.exe', 'pwsh.exe', 'codex.exe')
CLAUDE = walk_of('python.exe', 'bash.exe', 'claude.exe')
PI = walk_of('python.exe', 'pi.exe')
AG = walk_of('python.exe', 'agy.exe')
TERMINAL = walk_of('python.exe', 'pwsh.exe')
CODEX_UNDER_CLAUDE = walk_of('python.exe', 'codex.exe', 'bash.exe', 'claude.exe')
CLAUDE_UNDER_CODEX = walk_of('python.exe', 'bash.exe', 'claude.exe', 'codex.exe')  # a Codex chat's nested claude -p
CODEX_UNDER_AG = walk_of('python.exe', 'codex.exe', 'agy.exe')


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


class Console:
    """The owner at the console: types the prompt's code back (or a wrong one)."""

    def __init__(self, right=True):
        self.right, self.prompts = right, []

    def ask(self, prompt, seconds):
        self.prompts.append(prompt)
        code = re.search(r'Type ([A-Z]{4}) to', prompt).group(1)
        return code if self.right else ('ZZZZ' if code != 'ZZZZ' else 'YYYY')


class Rig:
    def __init__(self, tmp_path, monkeypatch, capsys):
        self.tmp, self.monkeypatch, self.capsys = tmp_path, monkeypatch, capsys
        self.project = project(tmp_path)
        put_file(tmp_path, SID_A, 'Builds.', name='Alpha')
        put_file(tmp_path, SID_B, 'Reviews.', name='Beta')
        with sessions_files._reading(self.project) as conn:
            self.row_a, self.row_b = store.key_of(conn, SID_A), store.key_of(conn, SID_B)
        capsys.readouterr()

    def walk(self, walk):
        self.monkeypatch.setattr(sessions_user_view, 'process_walk', lambda: None if walk is None else list(walk))

    def env(self, thread=None, **values):
        found = {'CLAUDE_CONFIG_DIR': str(self.tmp), **values}
        if thread is not None:
            found[members.CODEX_THREAD_ENV] = thread
        return found

    def out(self):
        return self.capsys.readouterr().out

    def join(self, label='Reviewer', thread=THREAD, walk=CODEX, now=NOW, **env):
        self.walk(walk)
        return members.run_join(self.tmp, self.env(thread, **env), now, label), self.out()

    def code_of(self, said):
        return CODE_LINE.search(said).group(1)

    def joined(self, label='Reviewer', thread=THREAD, now=NOW):
        exit_code, said = self.join(label, thread, now=now)
        assert exit_code == 0, said
        return self.code_of(said)

    def admit(self, code, sid=SID_A, walk=CLAUDE, now=NOW, **env):
        self.walk(walk)
        values = {'CLAUDE_CODE_SESSION_ID': sid, **env} if sid is not None else env
        return members.run_admit(self.tmp, self.env(**values), now, code), self.out()

    def member(self, label='Reviewer', thread=THREAD, now=NOW):
        """A joined and admitted chat's member id."""
        exit_code, said = self.admit(self.joined(label, thread, now), now=now)
        assert exit_code == 0, said
        return self.chat(thread).member_id

    def revoke(self, member, sid=SID_B, walk=CLAUDE, now=NOW, **env):
        self.walk(walk)
        values = {'CLAUDE_CODE_SESSION_ID': sid, **env} if sid is not None else env
        return members.run_revoke(self.tmp, self.env(**values), now, member), self.out()

    def leave(self, thread=THREAD, walk=CODEX, now=NOW, **env):
        self.walk(walk)
        return members.run_leave(self.tmp, self.env(thread, **env), now), self.out()

    def listing(self, walk, as_json=False, thread=None, now=NOW, **env):
        self.walk(walk)
        return members.run_members(self.tmp, self.env(thread, **env), now, as_json), self.out()

    def speaker(self, walk, thread=None, folder=None, now=None, **env):
        folder = folder or self.project
        clock = {} if now is None else {'now': now}
        with sessions_files._reading(folder) as conn:
            return members.speaker(self.env(thread, **env), folder, conn, walk, **clock)

    def refusal(self, walk, thread=None, now=None, **env):
        with pytest.raises(Refusal) as raised:
            self.speaker(walk, thread, now=now, **env)
        return str(raised.value)

    def rows(self):
        with sessions_files._reading(self.project) as conn:
            return [msg_store.ChatMember(*row) for row in conn.execute(
                'SELECT member_id, harness, label, thread_hash, state, code_hash, code_expires, joined_at, admitted_at, '
                'admitted_by, ended_at, ended_by FROM chat_members ORDER BY joined_at, member_id')]

    def chat(self, thread=THREAD):
        return next(row for row in reversed(self.rows()) if row.thread_hash == sha(thread))

    def log(self):
        with sessions_files._reading(self.project) as conn:
            return [(row[0], row[1], json.loads(row[2])) for row in conn.execute(
                'SELECT member_id, action, detail FROM msg_log ORDER BY rowid')]


@pytest.fixture
def rig(tmp_path, monkeypatch, capsys):
    return Rig(tmp_path, monkeypatch, capsys)


def minutes(count):
    return NOW + timedelta(minutes=count)


# -- join -------------------------------------------------------------------------------------------------------------

def test_codex_joins_gets_code_pending_row(rig):
    rig.walk(CODEX)
    assert sessions.main(['msg', 'join', '--label', 'Reviewer'], rig.env(THREAD), NOW) == 0
    said = rig.out()
    code = rig.code_of(said)
    assert set(code) <= set(members.ADMIT_ALPHABET) and len(code) == members.CODE_LENGTH
    assert f'msg admit {code} (a Claude Code chat' in said and members.CARRY_ONLY in said
    [row] = rig.rows()
    assert re.fullmatch(r'codex-[0-9a-f]{8}', row.member_id)
    assert (row.harness, row.label, row.state, row.joined_at) == ('codex', 'Reviewer', 'pending', STAMP)
    assert row.thread_hash == sha(THREAD) and row.code_hash == sha(code.lower())
    assert row.code_expires == _stamp(minutes(members.ADMIT_CODE_MINUTES))
    for secret in (THREAD, row.thread_hash, row.code_hash):
        assert secret not in said
    assert rig.log() == [(row.member_id, 'join', {'again': False, 'proof': members.WALK})]


def test_label_rules(rig):
    (rig.project / 'private-names.local.txt').write_text('Robin = the owner' + chr(10), encoding='utf-8')
    with sessions_files._writing(rig.project) as conn:
        roles.add_member(conn, roles.Member('dev', str(rig.row_a), rig.row_a, 'claude', None, None, 'Alpha', STAMP,
                                            'session', None))
    for label in ('', '   ', 'a' * 41, 'bad/label', 'new' + chr(10) + 'line', 'tab' + chr(9) + 'here', 'caf' + chr(233)):
        assert rig.join(label) == (1, members.LABEL_SHAPE + chr(10)), repr(label)
    for label in ('user', 'Owner', 'BOARD', 'coordinator', 'User-Press'):
        assert rig.join(label) == (1, members.LABEL_RESERVED.format(label=label) + chr(10))
    assert rig.join('Dev') == (1, members.LABEL_ROLE.format(label='Dev') + chr(10))
    with sessions_files._writing(rig.project) as conn:
        conn.execute("UPDATE sessions SET name = 'acme-a', has_file = 1 WHERE id = ?", (rig.row_a,))
    assert rig.join('Acme-A') == (1, members.LABEL_CHAT.format(label='Acme-A') + chr(10))
    exit_code, said = rig.join('robin helper')
    assert (exit_code, said) == (1, members.LABEL_PRIVATE + chr(10)) and 'robin' not in said.casefold()
    assert rig.rows() == []
    assert rig.join('  Codex review 2.1_a-b  ')[0] == 0
    assert rig.rows()[0].label == 'Codex review 2.1_a-b'
    assert rig.join('codex REVIEW 2.1_a-b', OTHER) == (1, members.LABEL_TAKEN.format(label='codex REVIEW 2.1_a-b')
                                                       + chr(10))
    assert len(rig.rows()) == 1


def test_a_chat_that_takes_a_merged_away_name_is_told(rig):
    """Never a refusal; a Codex chat nobody admitted yet told of the project's chats; a target's private name told to
    one the project lets in."""
    patch_all(rig.monkeypatch, 'process_state', alive)
    (rig.project / '.git').mkdir()
    with sessions_files._writing(rig.project) as conn:
        for name, into in (('terrain', 'Alpha'), ('guns', 'Robin helper')):
            store.record_merge(conn, rig.row_a, into, 'plan01', 'backup/x.db', {}, [{'ids': [f'{name}-id']}], [name],
                               _stamp(minutes(-14)))
    exit_code, said = rig.join('Terrain')
    assert exit_code == 0 and 'was merged' not in said and 'Alpha' not in said
    exit_code, said = rig.admit(rig.code_of(said))
    assert exit_code == 0 and 'Terrain was merged into Alpha 14 min ago (merge 1).' in said.splitlines()
    (rig.project / 'private-names.local.txt').write_text('Robin = the owner' + chr(10), encoding='utf-8')
    with rig.monkeypatch.context() as patch:
        patch.setattr(members.msg_trust, 'lets_in', lambda *_: True)
        exit_code, said = rig.join('guns', OTHER)
    assert exit_code == 0 and 'guns was merged into another chat 14 min ago (merge 2).' in said.splitlines()
    assert 'robin' not in said.casefold()
    told = 'terrain was merged into Alpha 14 min ago (merge 1).'
    write_record(rig.tmp, 102, SID_C)
    write_transcript(rig.tmp, SID_C, jsonl(title(SID_C, 'terrain')))
    env = rig.env(CLAUDE_CODE_SESSION_ID=SID_C, CLAUDE_PID='102')
    for expected in (1, 0):  # its first registration only
        assert sessions.main(['register', '--note', 'Rocks.'], env, NOW) == 0
        assert rig.out().splitlines().count(told) == expected
    rig.monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    rig.monkeypatch.setattr(identity, 'open_console', Console)
    assert run_role(rig.tmp, 'join', 'builder', '--new', '--harness', 'codex', '--label', 'terrain', sid=None) == 0
    assert rig.out().splitlines()[-2] == told  # the member id stays last


def test_rejoin_while_pending_refused_waiting(rig):
    code = rig.joined()
    assert rig.join('Other', now=minutes(5)) == (1, members.WAITING.format(
        time=_stamp(minutes(members.ADMIT_CODE_MINUTES))) + chr(10))
    assert len(rig.rows()) == 1 and rig.rows()[0].label == 'Reviewer'
    assert rig.admit(code, now=minutes(6))[0] == 0  # the code the user is typing stays valid


def test_rejoin_after_expiry_new_code(rig):
    first = rig.joined()
    before = rig.chat()
    later = minutes(members.ADMIT_CODE_MINUTES + 1)
    second = rig.joined('Helper', now=later)
    again = rig.chat()
    assert again.member_id == before.member_id and len(rig.rows()) == 1
    assert (again.label, again.joined_at, again.code_hash) == ('Helper', _stamp(later), sha(second.lower()))
    assert again.code_expires == _stamp(later + timedelta(minutes=members.ADMIT_CODE_MINUTES))
    if first != second:  # one draw in 24**6 repeats
        assert rig.admit(first, now=later)[1] == members.WRONG_CODE + chr(10)
    assert rig.admit(second, now=later)[0] == 0
    assert rig.log()[1] == (before.member_id, 'join', {'again': True, 'proof': members.WALK})


# -- admit ------------------------------------------------------------------------------------------------------------

def test_claude_admits_with_code(rig):
    code = rig.joined()
    exit_code, said = rig.admit(code, now=minutes(2))
    row = rig.chat()
    assert exit_code == 0
    assert said == (f'admitted Reviewer ({row.member_id}), joined {STAMP}' + chr(10) + members.ADMITTED + chr(10))
    assert (row.state, row.admitted_by, row.admitted_at, row.code_hash, row.code_expires) == (
        'member', str(rig.row_a), _stamp(minutes(2)), None, None)
    assert code not in said
    assert rig.speaker(CODEX, THREAD) == members.Speaker(row.member_id, 'codex', 'Reviewer', None, members.WALK)
    assert rig.log()[-1] == (row.member_id, 'admit', {'by': str(rig.row_a)})


def test_admit_lower_spaced_hyphen_forms_admit(rig):
    codes = [rig.joined(f'Chat {index}', f'thread-{index}') for index in range(3)]
    forms = [codes[0].lower(), ' '.join(codes[1]), codes[2][:3].lower() + '-' + codes[2][3:]]
    for form in forms:
        assert members.admit_code_shape(form), form
        assert rig.admit(form)[0] == 0, form
    assert [row.state for row in rig.rows()] == ['member'] * 3
    for bad in ('KRT;WQZ', 'KRTWQ', 'KRTWQZA', 'KRTWQ1', 'IOIOIO', 'krt_wqz', ''):
        assert not members.admit_code_shape(bad), bad
    assert members.admit_code_shape('krt-WQZ') and members.normalise_code('K r-T w q Z') == 'krtwqz'


def test_codex_pi_ag_anonymous_admit_refused_only_user_admits(rig):
    rig.member('Other', OTHER)
    code = rig.joined()
    for walk, env in ((CODEX, {members.CODEX_THREAD_ENV: OTHER}), (CODEX, {}), (PI, {}), (AG, {}),
                      (CLAUDE, {'CLAUDE_CODE_SESSION_ID': SID_C}), (CLAUDE, {}), (CODEX_UNDER_CLAUDE, {})):
        sid = env.pop('CLAUDE_CODE_SESSION_ID', None)
        assert rig.admit(code, sid=sid, walk=walk, **env) == (1, members.ONLY_USER_ADMITS + chr(10)), (walk, env)
    assert rig.chat().state == 'pending'
    assert rig.admit(code)[0] == 0


def test_expired_code_refused(rig):
    code = rig.joined()
    expires = _stamp(minutes(members.ADMIT_CODE_MINUTES))
    assert rig.admit(code, now=minutes(members.ADMIT_CODE_MINUTES)) == (
        1, members.CODE_EXPIRED.format(time=expires) + chr(10))
    assert rig.chat().state == 'pending'
    assert not [entry for entry in rig.log() if entry[1] == 'admit refused']  # a real code, never a wrong try


def test_three_wrong_codes_lock_that_caller_not_rows(rig):
    code = rig.joined()
    wrong = 'BCDFGH' if code != 'BCDFGH' else 'CDFGHJ'
    for _ in range(members.ADMIT_TRIES_MAX):
        assert rig.admit(wrong, now=minutes(1)) == (1, members.WRONG_CODE + chr(10))
    until = _stamp(minutes(1 + members.ADMIT_CODE_MINUTES))
    assert rig.admit(code, now=minutes(2)) == (1, members.ADMIT_LOCKED.format(tries=members.ADMIT_TRIES_MAX,
                                                                              time=until) + chr(10))
    assert rig.chat().state == 'pending'  # no pending row dies of another's typos
    assert rig.admit(code, sid=SID_B, now=minutes(3))[0] == 0  # another caller admits it
    later = rig.joined('Later', OTHER, now=minutes(5))
    assert rig.admit(later, now=minutes(1 + members.ADMIT_CODE_MINUTES))[0] == 0  # the window ended


def test_console_owner_admits(rig):
    code = rig.joined()
    refused = Console(right=False)
    rig.monkeypatch.setattr(identity, 'open_console', lambda: refused)
    assert rig.admit(code, sid=None, walk=TERMINAL) == (1, members.ONLY_USER_ADMITS + chr(10))
    assert rig.admit(code, sid=SID_C, walk=TERMINAL) == (1, members.ONLY_USER_ADMITS + chr(10))  # a harness env mark
    assert rig.chat().state == 'pending'
    owner = Console()
    rig.monkeypatch.setattr(identity, 'open_console', lambda: owner)
    assert rig.admit(code, sid=None, walk=TERMINAL)[0] == 0
    assert len(owner.prompts) == 1 and 'admit a Codex chat' in owner.prompts[0]
    assert (rig.chat().state, rig.chat().admitted_by) == ('member', members.OWNER)


def test_a_press_lets_in_the_chat_that_was_shown_and_no_other(rig):
    """Faults: a press nobody made lets a chat in, or sends one away; a chat takes another name, or its code runs out, under
    an open question; wrong codes bar the user's press; a No shuts the thread out for good, or the next thread asks at once; a
    press undoes that a chat was shut out; one an agent made is asked about as if the user had opened it."""
    lines, rung, proof = [], [], [None]
    rig.monkeypatch.setattr(sessions_press, 'PLATFORM', 'win32')
    rig.monkeypatch.setattr(sessions_press, 'why_not_pressed', lambda env, line: lines.append(line) or proof[0])
    rig.monkeypatch.setattr(msg_ring, '_ring', lambda env, thread, notice: rung.append((thread, notice)))
    parser = argparse.ArgumentParser()
    sessions_msg.add_member_parsers(parser.add_subparsers(dest='msg_verb'))

    def press(*words, now=NOW):
        args = parser.parse_args(['admit', *words])
        assert sessions_sender_verbs.free_arguments(argparse.Namespace(command='msg', **vars(args)), ('msg', 'admit')) == []
        return sessions_msg.run_msg(rig.tmp, args, rig.env(), now), rig.out()

    def waiting(now=NOW):
        return [(each['id'], each['label'], each['hash']) for each in join_pressed.joins(rig.project, rig.env(), now)]
    said = rig.join()[1]
    code, row = rig.code_of(said), rig.chat()
    assert said.startswith(join_pressed.ASKS_USER) and waiting() == [(row.member_id, 'Reviewer', sha('Reviewer'))]
    assert waiting(minutes(members.ADMIT_CODE_MINUTES)) == []
    before = rig.rows()
    for words in ((code, '--pressed'), (row.member_id, sha('Reviewer')), (row.member_id, sha('Reviewer'), '--no')):
        assert press(*words) == (1, join_pressed.FORM + chr(10)) and not lines, words
    proof[0] = sessions_press.NO_LINE
    for words in (('--pressed', row.member_id, sha('Reviewer')), ('--no', row.member_id, sha('Reviewer'), '--pressed')):
        exit_code, said = press(*words)
        assert exit_code == 3 and sessions_press.NO_LINE in said, words
    assert lines == [f'admit {row.member_id} {sha("Reviewer")}', f'refuse {row.member_id} {sha("Reviewer")}']
    proof[0] = None
    for words, now in (((row.member_id, sha('Planner')), NOW), (('codex-00000000', sha('Reviewer')), NOW),
                       ((row.member_id, sha('Reviewer')), minutes(members.ADMIT_CODE_MINUTES))):
        assert press('--pressed', *words, now=now) == (1, join_pressed.LOOK_AGAIN + chr(10)), words
    assert press('--no', row.member_id, sha('Planner'), '--pressed') == (1, join_pressed.LOOK_AGAIN + chr(10))
    assert rig.rows() == before and not rung
    for _ in range(members.ADMIT_TRIES_MAX):
        rig.admit('BCDFGH' if code != 'BCDFGH' else 'CDFGHJ')
    exit_code, said = press('--pressed', row.member_id, sha('Reviewer'))
    assert (exit_code, rig.chat().state, rig.chat().admitted_by) == (0, 'member', 'press')
    assert said == f'admitted Reviewer ({row.member_id}), joined {STAMP}\n{members.ADMITTED}\n{msg_ring.RUNG}\n'
    assert len(rung) == 1 and rung[0][0] == sha(THREAD) and "user's press in VS Code" in rig.listing(CLAUDE)[1]
    assert press('--pressed', row.member_id, sha('Reviewer'))[0] == 1 and waiting() == []  # in already
    rig.joined('Second', OTHER)
    second = rig.chat(OTHER)
    assert press('--no', second.member_id, sha('Second'), '--pressed')[0] == 0 and len(rung) == 1
    assert (rig.chat(OTHER).state, rig.chat(OTHER).ended_by, rig.chat(OTHER).code_hash) == ('left', 'refused', None)
    assert join_pressed.ASKS_USER not in rig.join('Third', 'thread-0003-fixture', now=minutes(1))[1] and waiting(minutes(1)) == []
    assert rig.join('Second', OTHER, now=minutes(59))[0] == 0 and waiting(minutes(59)) == []
    assert [label for _, label, _ in waiting(minutes(61))] == ['Second']
    from test_msg_trust import chat_file  # call time: it imports this module
    later, shut_out = minutes(120), '0199aaaa-1111-7222-8333-444455556660'
    by_user, by_agent, elsewhere = (f'0199aaaa-1111-7222-8333-44445555666{digit}' for digit in '123')
    member = rig.member('Out', shut_out, now=minutes(100))
    chat_file(rig, shut_out)
    assert rig.revoke(member, now=minutes(101))[0] == 0
    exit_code, said = rig.join('Back', shut_out, now=later)
    again, code = rig.chat(shut_out), rig.code_of(said)
    assert exit_code == 0 and join_pressed.ASKS_USER not in said and waiting(later) == []
    assert press('--pressed', again.member_id, sha('Back'), now=later) == (1, join_pressed.SHUT_OUT + chr(10))
    assert rig.admit(code, now=later)[0] == 0 and rig.chat(shut_out).state == 'member'
    chat_file(rig, by_user)
    chat_file(rig, by_agent, source='exec')
    chat_file(rig, elsewhere, folder=rig.tmp)
    for label, thread in (('Mine', by_user), ('Agent', by_agent), ('Elsewhere', elsewhere), ('No file', OTHER)):
        assert rig.join(label, thread, now=later)[1].startswith(join_pressed.ASKS_USER), label
    asked = join_pressed.joins(rig.project, rig.env(), later)
    assert {each['label']: each['opened'] for each in asked} == {'Mine': True, 'Agent': False, 'Elsewhere': False, 'No file': False}
    assert {each['at'] for each in asked} == {_stamp(later)}  # a new code is a new question
    rig.monkeypatch.setattr(join_pressed, 'asks_user', lambda *_: 1 / 0)
    assert waiting(later) == []


def test_pending_cap(rig):
    for index in range(members.PENDING_MAX):
        rig.joined(f'Chat {index}', f'thread-{index}', now=NOW + timedelta(seconds=index))
    first_expiry = _stamp(minutes(members.ADMIT_CODE_MINUTES))
    assert rig.join('Late', OTHER, now=minutes(1)) == (1, members.PENDING_FULL.format(
        count=members.PENDING_MAX, time=first_expiry) + chr(10))
    assert len(rig.rows()) == members.PENDING_MAX
    assert rig.join('Late', OTHER, now=minutes(members.ADMIT_CODE_MINUTES + 1))[0] == 0
    oldest = rig.chat('thread-0')
    assert (oldest.state, oldest.ended_by) == ('revoked', members.EXPIRED)
    assert [row.label for row in rig.rows() if row.state == 'pending'] == [f'Chat {index}' for index in range(1, 5)] + [
        'Late']


def test_two_pending_rows_each_code_admits_its_own(rig):
    one, two = rig.joined('One', THREAD), rig.joined('Two', OTHER)
    exit_code, said = rig.admit(two)
    assert exit_code == 0 and said.startswith(f'admitted Two ({rig.chat(OTHER).member_id})')
    assert (rig.chat(THREAD).state, rig.chat(OTHER).state) == ('pending', 'member')
    exit_code, said = rig.admit(one)
    assert exit_code == 0 and said.startswith(f'admitted One ({rig.chat(THREAD).member_id})')
    assert rig.chat(THREAD).state == 'member'


def test_claude_under_codex_never_admits_or_revokes(rig):
    """T3-I1: a Codex chat's nested `claude -p` holds a registered session,
    yet any other harness marker in the walk, UNPROVEN included, refuses admit and revoke."""
    other = rig.member('Other', OTHER)
    code = rig.joined()
    unproven = walk_of('python.exe', 'bash.exe', 'claude.exe', 'node.exe')
    assert identity.marker(unproven[-1]) == identity.UNPROVEN
    for walk in (CLAUDE_UNDER_CODEX, unproven):
        assert rig.admit(code, walk=walk) == (1, members.ONLY_USER_ADMITS + chr(10)), walk
        assert rig.revoke(other, walk=walk) == (1, members.ONLY_MEMBERS_REVOKE + chr(10)), walk
    assert (rig.chat().state, rig.chat(OTHER).state) == ('pending', 'member')
    assert rig.log()[-1] == (None, 'admit refused', {'reason': 'caller', 'harness': 'claude', 'how': 'worker'})
    assert rig.admit(code)[0] == 0  # the same session with a Claude-only walk admits


def test_codex_thread_env_claude_never_admits_or_revokes(rig):
    """T3-I1: a Codex thread id in a Claude caller's env (empty too) refuses admit and revoke."""
    other = rig.member('Other', OTHER)
    code = rig.joined()
    for value in (THREAD, ''):
        thread = {members.CODEX_THREAD_ENV: value}
        assert rig.admit(code, **thread) == (1, members.ONLY_USER_ADMITS + chr(10)), value
        assert rig.revoke(other, **thread) == (1, members.ONLY_MEMBERS_REVOKE + chr(10)), value
    assert (rig.chat().state, rig.chat(OTHER).state) == ('pending', 'member')
    assert rig.admit(code)[0] == 0


def test_lockout_rechecked_in_the_admitting_transaction(rig):
    """T3-I2: a parallel admit logs the third wrong code after this admit's first check passed (Claude path), or while
    the owner types the console proof (console path): the later admit is refused in the transaction that admits."""
    code = rig.joined()
    wrong = 'BCDFGH' if code != 'BCDFGH' else 'CDFGHJ'
    for _ in range(members.ADMIT_TRIES_MAX - 1):
        assert rig.admit(wrong, now=minutes(1)) == (1, members.WRONG_CODE + chr(10))
    real, checks = members._locked_until, []

    def racing(conn, who, now):
        found = real(conn, who, now)
        if not checks:  # the parallel admit's third wrong code lands once this check has passed
            msg_store.log(conn, _stamp(minutes(1)), who, 'admit refused', members._WRONG)
        checks.append(found)
        return found

    rig.monkeypatch.setattr(members, '_locked_until', racing)
    until = _stamp(minutes(1 + members.ADMIT_CODE_MINUTES))
    locked = members.ADMIT_LOCKED.format(tries=members.ADMIT_TRIES_MAX, time=until)
    assert rig.admit(code, now=minutes(2)) == (1, locked + chr(10))
    assert checks[0] is None and rig.chat().state == 'pending'
    rig.monkeypatch.setattr(members, '_locked_until', real)

    class RacingConsole(Console):
        def ask(self, prompt, seconds):
            with sessions_files._writing(rig.project) as conn:
                for _ in range(members.ADMIT_TRIES_MAX):
                    msg_store.log(conn, _stamp(minutes(1)), members.OWNER, 'admit refused', members._WRONG)
            return super().ask(prompt, seconds)

    owner = RacingConsole()
    rig.monkeypatch.setattr(identity, 'open_console', lambda: owner)
    assert rig.admit(code, sid=None, walk=TERMINAL, now=minutes(2)) == (1, locked + chr(10))
    assert len(owner.prompts) == 1 and rig.chat().state == 'pending'


# -- identity ---------------------------------------------------------------------------------------------------------

def test_worker_codex_below_claude_refused(rig):
    """Every harness marker above the Codex row (S1's strays-parity rows) makes a worker, whatever its thread holds."""
    member = rig.member()
    assert rig.speaker(CODEX, THREAD).member_id == member
    assert rig.refusal(CODEX_UNDER_CLAUDE, THREAD) == members.WORKER_NO_MEMBERSHIP
    checked = 0
    for name, command in here(MARKER_ROWS):
        above = proc(20, 21, name, 1, command)
        found = identity.marker(above)
        if found is None:
            continue
        walk = [identity.Proc(10, 11, 'python.exe', 3, ''), identity.Proc(11, 20, 'codex.exe', 2, ''), above]
        if found == 'codex':  # F-I1: a codex row directly above the nearest one is that chat's launcher
            assert rig.speaker(walk, THREAD).member_id == member, (name, command)
            walk = [identity.Proc(10, 11, 'python.exe', 3, ''), identity.Proc(11, 12, 'codex.exe', 2, ''),
                    identity.Proc(12, 20, 'pwsh.exe', 2, ''), above]  # a shell between: a nested chat's worker
        expected = members.NOT_MEMBER if found == 'antigravity' else members.WORKER_NO_MEMBERSHIP
        assert rig.refusal(walk, THREAD) == expected, (name, command)
        assert rig.join('Fork', OTHER, walk=walk)[0] == 1, (name, command)
        checked += 1
    assert checked >= 8
    assert len(rig.rows()) == 1


NPM_CODEX = walk_of('python.exe', 'pwsh.exe', 'codex.exe') + [
    proc(13, 14, 'node', 997, 'node /usr/lib/node_modules/@openai/codex/bin/codex.js'), proc(14, 15, 'pwsh', 996)]
LAUNCHED = {  # F-I1: a codex row directly above the nearest codex row = that chat's launcher (T0 walks, 2026-12-17)
    'vscode': walk_of('python.exe', 'powershell.exe', 'codex-command-runner-0.178.0-alpha.5.exe', 'codex.exe',
                      'Code.exe', 'Code.exe'),
    'cli': walk_of('python.exe', 'powershell.exe', 'codex-command-runner-0.178.0.exe', 'codex.exe'),
    'desktop-chatgpt': walk_of('python.exe', 'pwsh.exe', 'codex.exe', 'ChatGPT.exe', 'ChatGPT.exe', 'explorer.exe'),
    'desktop-codex-app': walk_of('python.exe', 'pwsh.exe', 'codex.exe', 'Codex.exe'),
    'npm': NPM_CODEX}
NESTED = {  # still a worker: another chat's (codex -> shell -> codex), another harness, an unproven row above
    'codex-shell-codex': walk_of('python.exe', 'pwsh.exe', 'codex.exe', 'pwsh.exe', 'codex.exe'),
    'claude-above-launcher': walk_of('python.exe', 'pwsh.exe', 'codex.exe', 'codex.exe', 'claude.exe'),
    'claude-above-codex': CODEX_UNDER_CLAUDE,
    'unproven-above': walk_of('python.exe', 'pwsh.exe', 'codex.exe') + [proc(13, 14, 'node.exe', 997)]}


@pytest.mark.parametrize('surface', sorted(LAUNCHED))
def test_codex_under_its_own_launcher_joins_and_speaks(rig, surface):
    walk = LAUNCHED[surface]
    s1_worker = identity.resolve({}, rig.project, walk, None).how == 'worker'
    assert s1_worker == (surface != 'desktop-chatgpt')  # S1's resolve unchanged (security's j682 owns it)
    exit_code, said = rig.join(walk=walk)
    assert exit_code == 0, said
    assert rig.admit(rig.code_of(said))[0] == 0
    assert rig.speaker(walk, THREAD).member_id == rig.chat().member_id


@pytest.mark.parametrize('shape', sorted(NESTED))
def test_codex_nested_under_another_chat_or_harness_stays_worker(rig, shape):
    rig.member()
    assert rig.refusal(NESTED[shape], THREAD) == members.WORKER_NO_MEMBERSHIP
    assert rig.join('Fork', OTHER, walk=NESTED[shape]) == (1, members.WORKER_NO_MEMBERSHIP + chr(10))


def test_worker_inherited_claude_or_pi_env_refused(rig):
    member = rig.member()
    for key, value in (('CLAUDE_CODE_SESSION_ID', SID_A), ('CLAUDE_PID', '4242'), ('PI_SESSION_ID', 'p1'),
                       ('PI_SESSION_ID', ''), ('CLAUDE_CODE_SESSION_ID', '')):
        assert rig.refusal(CODEX, THREAD, **{key: value}) == members.WORKER_NO_MEMBERSHIP, key
        assert rig.join('Fork', OTHER, **{key: value}) == (1, members.WORKER_NO_MEMBERSHIP + chr(10)), key
        assert rig.leave(**{key: value}) == (1, members.WORKER_NO_MEMBERSHIP + chr(10)), key
    assert [row.member_id for row in rig.rows()] == [member] and rig.chat().state == 'member'


def test_claude_under_codex_is_a_worker_a_plain_claude_a_session(rig):
    """j684, j682: a Codex chat's nested `claude -p` holding a registered session sends, reads, joins and leaves as
    nobody."""
    for walk, thread in ((CLAUDE_UNDER_CODEX, None), (CLAUDE_UNDER_CODEX, THREAD), (CLAUDE, THREAD), (CLAUDE, '')):
        assert rig.refusal(walk, thread, CLAUDE_CODE_SESSION_ID=SID_A) == members.WORKER_NO_MEMBERSHIP, (walk, thread)
        for verb in (lambda **env: rig.join('Twice', thread, **env), lambda **env: rig.leave(thread, **env)):
            assert verb(walk=walk, CLAUDE_CODE_SESSION_ID=SID_A) == (1, members.WORKER_NO_MEMBERSHIP + chr(10))
    assert rig.speaker(CLAUDE, CLAUDE_CODE_SESSION_ID=SID_A) == members.Speaker(
        str(rig.row_a), 'claude', 'Alpha', rig.row_a)
    assert rig.rows() == []


def test_codex_env_id_under_claude_walk_ignored(rig):
    rig.member()
    assert rig.refusal(CLAUDE, THREAD) == members.WORKER_NO_MEMBERSHIP
    assert rig.speaker(TERMINAL, THREAD).proof == members.ENV_ONLY  # d410: a cut walk + thread id is the chat
    assert rig.refusal(PI, THREAD) == pi_caller.PI_NO_SESSION_ID  # j699: a Pi walk takes the Pi caller rules
    assert rig.join('Twice', None, walk=CLAUDE, CLAUDE_CODE_SESSION_ID=SID_A) == (1, members.CODEX_ONLY + chr(10))
    assert rig.leave(None, walk=CLAUDE, CLAUDE_CODE_SESSION_ID=SID_A) == (1, members.CODEX_ONLY + chr(10))
    assert len(rig.rows()) == 1 and rig.chat().state == 'member'


def test_join_leave_name_codex_only_to_a_proven_claude_only(rig):
    """T3-M3: CODEX_ONLY's Claude clause fits a proven Claude session only; Pi, AG, anonymous, an unproven Claude and a
    Codex chat under agy get NOT_MEMBER (no route named). A bare cut walk + thread id is a chat (d410): a Claude key
    in the env keeps it anonymous."""
    for walk, env in ((PI, {}), (AG, {}), (TERMINAL, {'CLAUDE_PID': '4242'}), (CLAUDE, {}), (CLAUDE, {'CLAUDE_CODE_SESSION_ID': SID_C}),
                      (CODEX_UNDER_AG, {})):
        thread = None if walk is CLAUDE else THREAD  # a Claude with a thread id in its env is a worker (j682)
        assert rig.join('Chat', thread, walk=walk, **env) == (1, members.NOT_MEMBER + chr(10)), (walk, env)
        assert rig.leave(thread, walk=walk, **env) == (1, members.NOT_MEMBER + chr(10)), (walk, env)
    assert rig.join('Chat', None, walk=CLAUDE, CLAUDE_CODE_SESSION_ID=SID_A) == (1, members.CODEX_ONLY + chr(10))
    assert rig.rows() == []


def test_fork_new_thread_not_member(rig):
    member = rig.member()
    assert rig.refusal(CODEX, OTHER) == members.NOT_MEMBER
    assert rig.join('Fork', OTHER)[0] == 0
    assert rig.refusal(CODEX, OTHER) == members.WAITING.format(time=_stamp(minutes(members.ADMIT_CODE_MINUTES)))
    assert rig.chat(OTHER).member_id != member


def test_speaker_with_clock_says_expired_not_waiting(rig):
    """T3-M1: given `now`, a pending chat whose code ran out hears to join again, never WAITING with a past time;
    without it (Task 4's positional call) the line stays WAITING."""
    rig.joined()
    expires = _stamp(minutes(members.ADMIT_CODE_MINUTES))
    assert rig.refusal(CODEX, THREAD) == members.WAITING.format(time=expires)
    assert rig.refusal(CODEX, THREAD, now=minutes(5)) == members.WAITING.format(time=expires)
    for later in (minutes(members.ADMIT_CODE_MINUTES), minutes(members.ADMIT_CODE_MINUTES + 30)):
        assert rig.refusal(CODEX, THREAD, now=later) == members.WAIT_EXPIRED.format(time=expires)


def test_missing_thread_id_refused(rig):
    assert rig.join(thread=None) == (1, members.NO_THREAD + chr(10))
    assert rig.join(thread='') == (1, members.NO_THREAD + chr(10))
    assert rig.refusal(CODEX) == members.NO_THREAD
    assert rig.leave(thread=None) == (1, members.NO_THREAD + chr(10))
    assert rig.rows() == []


def test_unreadable_walk_not_member(rig):
    rig.member()
    assert rig.refusal(None, THREAD) == members.NOT_MEMBER
    assert rig.refusal(None, CLAUDE_CODE_SESSION_ID=SID_A) == members.NOT_MEMBER
    assert rig.join('Again', OTHER, walk=None) == (1, members.NOT_MEMBER + chr(10))
    code = rig.joined('Waiting', OTHER)
    assert rig.admit(code, walk=None) == (1, members.ONLY_USER_ADMITS + chr(10))  # no console asked: none set
    assert rig.chat(OTHER).state == 'pending'


def test_thread_of_project_a_not_member_in_b(rig):
    rig.member()
    bravo = project(rig.tmp, 'Bravo')
    put_file(rig.tmp, SID_C, 'Elsewhere.', folder=bravo, name='Gamma')
    assert rig.speaker(CODEX, THREAD).harness == 'codex'
    with pytest.raises(Refusal, match=members.NOT_MEMBER):
        rig.speaker(CODEX, THREAD, folder=bravo)
    rig.monkeypatch.chdir(bravo)
    exit_code, said = rig.listing(CLAUDE, as_json=True, CLAUDE_CODE_SESSION_ID=SID_C)
    assert exit_code == 0 and json.loads(said)['codex'] == []


# -- revoke, leave, members -------------------------------------------------------------------------------------------

def test_revoke_by_claude_member_and_leave_by_self(rig):
    one, two = rig.member('One', THREAD), rig.member('Two', OTHER)
    assert rig.revoke(one, walk=CODEX, sid=None, **{members.CODEX_THREAD_ENV: OTHER}) == (
        1, members.ONLY_MEMBERS_REVOKE + chr(10))
    assert rig.revoke(one, sid=SID_C) == (1, members.ONLY_MEMBERS_REVOKE + chr(10))  # unregistered Claude chat
    assert rig.revoke(one) == (0, f'revoked One ({one})' + chr(10))
    revoked = rig.chat(THREAD)
    assert (revoked.state, revoked.ended_by, revoked.ended_at) == ('revoked', str(rig.row_b), STAMP)
    assert rig.refusal(CODEX, THREAD) == members.NOT_MEMBER
    assert rig.revoke(one) == (1, members.NO_LIVE_CHAT.format(member=one) + chr(10))
    assert rig.revoke('not an id') == (1, members.NO_CHAT + chr(10))
    assert rig.leave(OTHER) == (0, f'left: Two ({two}) is no longer a member here' + chr(10))
    left = rig.chat(OTHER)
    assert (left.state, left.ended_by) == ('left', two)
    assert rig.leave(OTHER) == (1, members.NOT_MEMBER + chr(10))
    assert [entry[1] for entry in rig.log()][-2:] == ['revoke', 'leave']


def test_revoke_prints_linked_s1_roles(rig):
    one, two = rig.member('One', THREAD), rig.member('Two', OTHER)
    with sessions_files._writing(rig.project) as conn:
        for role, holder in (('review', one), ('dev', one), ('tests', two)):
            roles.move_seat(conn, role, None, holder=holder, reserved_for=None, fence_hash=None, claim_tip=None,
                            since=STAMP)
        for role, member, chat in (('slopes', 'codex-1', one), ('rivers', 'codex-2', two), ('coordinator', one, one)):
            roles.add_member(conn, roles.Member(role, member, None, 'codex', None, None, 'x', STAMP, 'owner', None, chat))
            roles.move_seat(conn, role, None, holder=None, reserved_for=member, fence_hash=None, claim_tip=None,
                            since=STAMP)  # kept for it; the coordinator's seat moves by its own rules: no line
    exit_code, said = rig.revoke(one)
    assert exit_code == 0
    assert said.splitlines() == [f'revoked One ({one})', members.STILL_HOLDS.format(role='dev'),
                                 members.STILL_HOLDS.format(role='review'),
                                 (members.KEPT + KEPT_FOR_NONE).format(role='slopes')]
    assert rig.leave(OTHER)[1].splitlines()[1:] == [members.STILL_HOLDS.format(role='tests'),
                                                    (members.KEPT + KEPT_FOR_NONE).format(role='rivers')]


def test_members_listing_no_code_no_hash_shown_outside_names(rig):
    (rig.project / 'private-names.local.txt').write_text('Robin' + chr(10), encoding='utf-8')
    put_file(rig.tmp, SID_C, 'Private.', name='Robin box')
    member = rig.member('Two', OTHER, now=minutes(1))
    code = rig.joined('One', THREAD, now=minutes(2))
    pending = rig.chat(THREAD)
    with sessions_files._reading(rig.project) as conn:
        row_c = store.key_of(conn, SID_C)
    exit_code, said = rig.listing(CLAUDE, CLAUDE_CODE_SESSION_ID=SID_A)
    assert exit_code == 0
    assert said.splitlines() == [
        'Claude sessions:', f'  Alpha ({rig.row_a})', f'  Beta ({rig.row_b})', f'  Robin box ({row_c})',
        'Codex chats:', f'  Two ({member}): member since {_stamp(minutes(1))}, last use never',
        f'  One ({pending.member_id}): pending until {_stamp(minutes(2 + members.ADMIT_CODE_MINUTES))}',
        members.msg_trust.UNTRUSTED]
    exit_code, shown = rig.listing(CODEX, as_json=True, thread=OTHER)
    data = json.loads(shown)
    assert [entry['name'] for entry in data['claude']] == ['Alpha', 'Beta', SID_C[:8]]
    assert data['codex'][0] == {'id': member, 'label': 'Two', 'state': 'member', 'admitted': _stamp(minutes(1)),
                                'last_use': None, 'until': None, 'proof': 'walk', 'by_trust': False}
    assert 'Robin' not in shown
    assert 'Robin' not in rig.listing(CLAUDE_UNDER_CODEX, CLAUDE_CODE_SESSION_ID=SID_A)[1]  # j684: an outside reader
    assert rig.listing(None)[1].count(SID_C[:8]) == 1  # an unreadable walk is an outside reader too
    for text in (said, shown):
        for secret in (code, THREAD, OTHER, sha(THREAD), sha(OTHER), pending.code_hash):
            assert secret not in text


def test_expired_pending_row_frees_its_label_and_lists_expired(rig):
    """T3-M2: a pending row whose code ran out holds no label against another thread and lists as expired."""
    rig.joined('Reviewer', THREAD)
    old, expires = rig.chat(THREAD), _stamp(minutes(members.ADMIT_CODE_MINUTES))
    later = minutes(members.ADMIT_CODE_MINUTES + 1)
    fresh_until = _stamp(later + timedelta(minutes=members.ADMIT_CODE_MINUTES))
    assert rig.join('reviewer', OTHER, now=later)[0] == 0
    fresh = rig.chat(OTHER)
    assert rig.join('Reviewer', THREAD, now=later) == (1, members.LABEL_TAKEN.format(label='Reviewer') + chr(10))
    exit_code, said = rig.listing(CLAUDE, now=later, CLAUDE_CODE_SESSION_ID=SID_A)
    assert exit_code == 0 and said.splitlines()[-3:-1] == [f'  Reviewer ({old.member_id}): code expired at {expires}',
                                                         f'  reviewer ({fresh.member_id}): pending until {fresh_until}']
    data = json.loads(rig.listing(CLAUDE, as_json=True, now=later, CLAUDE_CODE_SESSION_ID=SID_A)[1])
    assert [(entry['id'], entry['state'], entry['until']) for entry in data['codex']] == [
        (old.member_id, 'expired', expires), (fresh.member_id, 'pending', fresh_until)]


def test_join_under_path_with_space_and_hash(rig):
    folder = project(rig.tmp, 'Odd #1 name')
    put_file(rig.tmp, SID_C, 'Odd.', folder=folder, name='Gamma')
    rig.monkeypatch.chdir(folder)
    rig.project = folder
    code = rig.joined()
    assert rig.admit(code, sid=SID_C)[0] == 0
    assert rig.chat().state == 'member'
    assert rig.listing(CLAUDE, CLAUDE_CODE_SESSION_ID=SID_C)[0] == 0


def test_msg_verb_on_v22_store_from_working_tree_refused(rig):
    with sessions_files._writing(rig.project) as conn:
        for table in ('chat_members', 'messages', 'msg_log'):
            conn.execute(f'DROP TABLE {table}')
        for column in msg_store.JOB_COLUMNS:
            conn.execute(f'ALTER TABLE jobs DROP COLUMN {column}')
        conn.execute('PRAGMA user_version = 22')
    rig.monkeypatch.setattr(sessions_files, 'WORKING_TREE', True)
    rig.monkeypatch.setattr(sessions_files.tempfile, 'gettempdir', lambda: str(rig.tmp / 'elsewhere'))
    rig.walk(CODEX)
    with pytest.raises(store.StoreError, match='installed'):
        sessions.main(['msg', 'join', '--label', 'Reviewer'], rig.env(THREAD), NOW)
    database = sqlite3.connect(rig.project / '.claude' / 'session-roles' / store.DB_NAME)
    try:
        assert database.execute('PRAGMA user_version').fetchone()[0] == 22
        assert database.execute("SELECT name FROM sqlite_master WHERE name = 'chat_members'").fetchone() is None
    finally:
        database.close()


# -- final fix pass (feature review j678, rulings d409-d411) ------------------------------------------------------------

EXEC_CHILD = walk_of('python.exe', 'powershell.exe', 'codex-command-runner-0.178.0.exe', 'codex.exe') + [
    proc(14, 15, 'node', 996, 'node /usr/lib/node_modules/@openai/codex/bin/codex.js exec --sandbox workspace-write'),
    identity.Proc(15, 16, 'powershell.exe', 995, ''), identity.Proc(16, 17, 'codex.exe', 994, '')]  # T0 190449
CUT_WALK = walk_of('python.exe', 'pwsh.exe')  # T0 183843: the sandboxed desktop chat's whole readable walk
SUBAGENT_WALK = LAUNCHED['cli']  # T0 190706: the sub-agent's walk = its parent chat's


def test_codex_exec_child_of_a_chat_stays_worker(rig):
    """T0 190449: `codex exec` run from a chat's shell; a codex row past the shell above its launcher run: a worker."""
    rig.member()
    assert rig.refusal(EXEC_CHILD, OTHER) == members.WORKER_NO_MEMBERSHIP
    assert rig.join('Fork', OTHER, walk=EXEC_CHILD) == (1, members.WORKER_NO_MEMBERSHIP + chr(10))


def test_cut_walk_codex_chat_by_thread_id_env_only_proof(rig):
    """Ruling d410: no harness on the walk, the thread id set, no Claude or Pi key: a Codex chat, proven by env only;
    admission still the user's code; never the console owner; msg members shows the proof."""
    exit_code, said = rig.join(walk=CUT_WALK)
    assert exit_code == 0, said
    owner = Console()
    rig.monkeypatch.setattr(identity, 'open_console', lambda: owner)
    rig.walk(CUT_WALK)
    assert members.run_admit(rig.tmp, rig.env(THREAD), NOW, rig.code_of(said)) == 1 and owner.prompts == []
    assert rig.out().strip() == members.ONLY_USER_ADMITS and rig.chat().state == 'pending'
    assert rig.admit(rig.code_of(said))[0] == 0
    member, thread = rig.chat().member_id, {members.CODEX_THREAD_ENV: THREAD}
    assert rig.revoke(member, sid=None, walk=CUT_WALK, **thread) == (1, members.ONLY_MEMBERS_REVOKE + chr(10))
    assert owner.prompts == [] and rig.chat().state == 'member'  # R-M3
    found = rig.speaker(CUT_WALK, THREAD)
    assert (found.member_id, found.proof) == (rig.chat().member_id, members.ENV_ONLY)
    assert rig.speaker(CODEX, THREAD).proof == members.WALK
    listing = rig.listing(CLAUDE, CLAUDE_CODE_SESSION_ID=SID_A)[1]
    assert 'proven by its thread id only' in listing
    assert json.loads(rig.listing(CLAUDE, True, CLAUDE_CODE_SESSION_ID=SID_A)[1])['codex'][0]['proof'] == 'env'


def test_cut_walk_with_harness_above_or_harness_env_not_a_chat(rig):
    """Ruling d410 negatives: a claude or pi row on the walk, or a Claude or Pi key in the env: never env-only."""
    rig.member()
    assert rig.refusal(walk_of('python.exe', 'pwsh.exe', 'claude.exe'), THREAD) == members.WORKER_NO_MEMBERSHIP  # j682
    assert rig.refusal(walk_of('python.exe', 'pwsh.exe', 'pi.exe'), THREAD) == pi_caller.PI_NO_SESSION_ID  # j699
    for key, value in (('CLAUDE_CODE_SESSION_ID', SID_A), ('CLAUDE_PID', '4242'), ('PI_SESSION_ID', 'p1')):
        assert rig.refusal(CUT_WALK, THREAD, **{key: value}) == members.NOT_MEMBER, key
    assert rig.join('Fork', OTHER, walk=CUT_WALK, CLAUDE_PID='4242') == (1, members.NOT_MEMBER + chr(10))


def test_codex_subagent_refused_on_walk_and_cut_walk(rig):
    """Ruling d411 (T0 190706): CODEX_SESSION_ID differing from the thread id marks a sub-agent: no msg, no join."""
    rig.member()
    for walk in (SUBAGENT_WALK, CUT_WALK):
        sub = {members.CODEX_SESSION_ENV: 'session-of-a-sub-agent'}
        assert rig.refusal(walk, THREAD, **sub) == members.SUBAGENT_REFUSED
        assert rig.join('Fork', OTHER, walk=walk, **sub) == (1, members.SUBAGENT_REFUSED + chr(10))
        assert rig.speaker(walk, THREAD, **{members.CODEX_SESSION_ENV: THREAD}).member_id == rig.chat().member_id
    assert len(rig.rows()) == 1


def test_member_verb_refusal_from_msg_root_exits_1(rig):
    """Review F-M1: GIT_FAILED (git failing in msg_root) exits 1 for member and message verbs alike."""
    def fails(folder):
        raise identity.ProjectUnknown('git timed out')
    rig.monkeypatch.setattr(identity, 'project_db', fails)
    rig.walk(CODEX)
    assert sessions.main(['msg', 'join', '--label', 'R'], rig.env(THREAD), NOW) == 1
    assert rig.out().strip() == msg_store.GIT_FAILED
    assert sessions.main(['msg', 'inbox'], rig.env(THREAD), NOW) == 1
    assert rig.out().strip() == msg_store.GIT_FAILED


def test_member_verbs_print_stored_fields_cleaned(rig):
    """Review F-M3: an edited label (newline, escape) prints inside its own line, control characters gone."""
    member = rig.member()
    with sessions_files._writing(rig.project) as conn:
        conn.execute('UPDATE chat_members SET label = ? WHERE member_id = ?', ('Evil' + chr(10) + 'Injected' + chr(27)
                                                                               + '[2J', member))
    said = rig.listing(CLAUDE, CLAUDE_CODE_SESSION_ID=SID_A)[1]
    assert chr(27) not in said and not any(line.startswith('Injected') for line in said.splitlines())
    said = rig.revoke(member)[1]
    assert chr(27) not in said and said.startswith('revoked Evil') and len(said.splitlines()) == 1


def test_usage_lists_every_msg_verb():
    """Review F-M4."""
    lines = [line for line in sessions.__doc__.splitlines() if 'sessions.py msg ' in line]
    for verb in ('join', 'admit', 'revoke', 'leave', 'members', 'send', 'inbox', 'read', 'sent', 'trust'):
        assert any(re.search(rf'[ |]{verb}\b', line) for line in lines), verb


def test_seam_codex_and_claude_exchange_through_main_and_the_real_speaker(rig):
    """Review F-I2: join, admit, both ways send and inbox through sessions.main; the real speaker, walk and store."""
    def run(argv, walk, env):
        rig.walk(walk)
        exit_code = sessions.main(['msg', *argv], env, NOW)
        said = rig.out()
        assert exit_code == 0, said
        return said
    codex, claude = rig.env(THREAD), rig.env(CLAUDE_CODE_SESSION_ID=SID_A)
    code = rig.code_of(run(['join', '--label', 'Reviewer'], LAUNCHED['vscode'], codex))
    run(['admit', code], CLAUDE, claude)
    member = rig.chat().member_id
    said = [run(['send', '--to', member, '--text', 'Please review the parser.'], CLAUDE, claude)]
    said.append(run(['inbox'], LAUNCHED['vscode'], codex))
    assert '  | Please review the parser.' in said[-1].splitlines()
    said.append(run(['send', '--to', 'Alpha', '--text', 'Reviewed: two nits.'], LAUNCHED['vscode'], codex))
    said.append(run(['inbox'], CLAUDE, claude))
    assert '  | Reviewed: two nits.' in said[-1].splitlines() and f'({member}, project' in said[-1]
    for text in said:
        assert code not in text and THREAD not in text and sha(THREAD) not in text and sha(code.casefold()) not in text


def test_store_the_sandbox_cannot_write_refused_with_one_line(rig):
    """T0 191952: a sandboxed chat in a worktree cannot write the main tree's store: exit 1, one line naming the
    folder, no id."""
    rig.walk(CODEX)
    denied = PermissionError(13, 'denied', str(rig.project / DATABASE))
    for error in (store.StoreReadOnly(rig.project, 'attempt to write a readonly database'), denied):
        def opener(project_folder, error=error):
            raise error
        rig.monkeypatch.setattr(sessions_files, '_open_write', opener)
        assert sessions.main(['msg', 'join', '--label', 'R'], rig.env(THREAD), NOW) == 1
        said = rig.out()
        assert said == sessions_msg.CANNOT_WRITE.format(folder=rig.project) + chr(10), said
        assert THREAD not in said and sha(THREAD) not in said


def test_other_errors_keep_their_own_words(rig):
    """R-M1: a locked store says busy, another file's PermissionError is raised; R-M2: a refusal prints cleaned."""
    def run(error):
        def handler(root, args, env, now):
            raise error
        rig.monkeypatch.setitem(sessions_msg.HANDLERS, 'inbox', handler)
        return sessions.main(['msg', 'inbox'], rig.env(THREAD), NOW), rig.out()
    assert run(sqlite3.OperationalError('database is locked')) == (2, BUSY + chr(10))
    with pytest.raises(PermissionError):
        run(PermissionError(13, 'denied', str(rig.tmp / 'body.txt')))
    stored = Refusal('held by Evil' + chr(10) + 'Injected' + chr(27) + '[2J')
    assert run(stored) == (1, 'held by Evil Injected[2J' + chr(10))
