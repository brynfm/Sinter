"""j686 B: the project's trust switch. On: a Codex chat the user opened in the project's main folder joins without a
code; anyone else still needs one. Codex's chat files are temp files (conftest codex_seams)."""
import json

import pytest

import sessions_msg_members as members
import sessions_msg_trust as trust
from helpers import SID_A
from test_msg_members import (CLAUDE, CLAUDE_UNDER_CODEX, CODEX, CODEX_UNDER_CLAUDE, minutes, NOW, OTHER,  # noqa: F401
                              rig, TERMINAL)

CHAT = '01a2808f-d1b5-7f60-a786-fa8fe0bf2a73'


def chat_file(rig, thread=CHAT, folder=None, **header):
    place = rig.tmp / 'codex-sessions' / '2026'
    place.mkdir(parents=True, exist_ok=True)
    payload = {'id': thread, 'cwd': str(folder or rig.project), 'source': 'vscode', 'thread_source': 'user', **header}
    (place / f'rollout-2026-12-14T10-00-00-{thread}.jsonl').write_text(
        json.dumps({'type': 'session_meta', 'payload': payload}) + '\n', encoding='utf-8')


def switch(rig, state, walk=CLAUDE, **env):
    rig.walk(walk)
    values = env or {'CLAUDE_CODE_SESSION_ID': SID_A}
    return members.run_trust(rig.tmp, rig.env(**values), NOW, state), rig.out()


def test_off_by_default_and_on_lets_the_users_chat_join_without_a_code(rig):
    chat_file(rig)
    exit_code, said = rig.join('Ships', CHAT)
    assert exit_code == 0 and 'admission code' in said and rig.chat(CHAT).state == 'pending'
    assert switch(rig, 'on')[0] == 0
    exit_code, said = rig.join('Ships', CHAT)  # its code still waits: the switch stands in for it
    assert exit_code == 0 and 'admission code' not in said and said.splitlines()[1] == members.ADMITTED
    row = rig.chat(CHAT)
    assert (row.state, row.admitted_by, row.code_hash) == ('member', trust.BY_TRUST, None)
    listed = rig.listing(CLAUDE, CLAUDE_CODE_SESSION_ID=SID_A)[1]
    assert '(joined by trust)' in listed and 'Codex trust on since' in listed
    assert trust.board_lines(rig.project)[0].startswith('Codex trust on since')


@pytest.mark.parametrize('header', [
    {'source': {'subagent': 'review'}, 'thread_source': 'subagent'}, {'thread_source': 'agent_created_thread'},
    {'source': 'exec'}, {'parent_thread_id': OTHER}, {'id': OTHER}, {'cwd': None}])
def test_a_chat_the_user_did_not_open_still_needs_a_code(rig, header):
    switch(rig, 'on')
    chat_file(rig, **header)
    assert 'admission code' in rig.join('Ships', CHAT)[1] and rig.chat(CHAT).state == 'pending'


def test_another_folder_no_file_a_worker_and_a_revoked_chat_stay_out(rig, tmp_path):
    switch(rig, 'on')
    assert 'admission code' in rig.join('No file', OTHER)[1]
    chat_file(rig, folder=rig.project / 'sub')
    assert 'admission code' in rig.join('Below', CHAT)[1]
    chat_file(rig)
    assert rig.join('Worker', CHAT, walk=CODEX_UNDER_CLAUDE) == (1, members.WORKER_NO_MEMBERSHIP + chr(10))
    assert rig.join('Ships', CHAT)[0] == 0
    assert rig.revoke(rig.chat(CHAT).member_id)[0] == 0
    later = minutes(1)  # rig.chat takes the newest join
    assert 'admission code' in rig.join('Ships', CHAT, now=later)[1] and rig.chat(CHAT).state == 'pending'


def test_only_the_users_claude_chat_switches_it_and_off_stops_new_joins(rig):
    for walk, env in ((CODEX, {members.CODEX_THREAD_ENV: CHAT}), (CLAUDE_UNDER_CODEX, {'CLAUDE_CODE_SESSION_ID': SID_A}),
                      (CLAUDE, {'CLAUDE_CODE_SESSION_ID': SID_A, members.CODEX_THREAD_ENV: CHAT}),
                      (TERMINAL, {members.CODEX_THREAD_ENV: CHAT}), (None, {'CLAUDE_CODE_SESSION_ID': SID_A})):
        assert switch(rig, 'on', walk, **env) == (1, members.ONLY_USER_TRUSTS + chr(10)), (walk, env)
    assert switch(rig, None, CODEX, **{members.CODEX_THREAD_ENV: CHAT}) == (0, trust.UNTRUSTED + chr(10))
    switch(rig, 'on')
    chat_file(rig)
    assert rig.join('Ships', CHAT)[0] == 0
    assert switch(rig, 'off') == (0, f'{trust.UNTRUSTED}\n{trust.STAYS}\n')
    assert rig.chat(CHAT).state == 'member' and trust.board_lines(rig.project) == []
    chat_file(rig, OTHER)
    assert 'admission code' in rig.join('Guns', OTHER)[1]
