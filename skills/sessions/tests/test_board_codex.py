"""Codex chats on the board (j637 T9, spec j636 S1d): board --json `codexSessions`, one item per Codex role member not
left; the AgBoardRow keys + `holder`; the terminal board's projection reads them. Temp project only."""
import sys
from pathlib import Path

import board_contract as contract
import sessions_role_store as roles
from helpers import crew, project
from sessions_board_outside import codex_items
from sessions_files import _writing
from test_board_json import board_json

CODEX_ID = 'codex-0a1b2c3d'
SINCE = '2026-12-16T10:00'


def member(member_id=CODEX_ID, role='reviewer', harness='codex', label='chat, gpt', left_at=None):
    return roles.Member(role, member_id, None if harness == 'codex' else int(member_id), harness, None, None, label,
                        SINCE, 'join', left_at)


def test_codex_items_keys():
    keys = set(contract.board_types()['AgBoardRow'][1])
    assert set(codex_items([member()], {})[0]) == keys | {'holder'}


def test_left_members_excluded():
    assert codex_items([member(left_at='2026-12-16T11:00')], {}) == []


def test_claude_members_excluded():
    assert codex_items([member('7', harness='claude')], {}) == []


def test_holder_flag_and_status():
    held, other = codex_items([member(), member('codex-99999999')], {'reviewer': CODEX_ID})
    assert (held['holder'], held['status']) == (True, 'holder of reviewer')
    assert (other['holder'], other['status']) == (False, 'member of reviewer')
    assert held == {'name': 'chat, gpt', 'id': CODEX_ID, 'status': 'holder of reviewer', 'seenAt': None, 'busy': False,
                    'quietSeconds': None, 'open': 0, 'place': None, 'holder': True}


def test_one_item_per_member_id():
    items = codex_items([member(), member(role='builder', label='')], {'builder': CODEX_ID})
    assert [(item['id'], item['status'], item['holder']) for item in items] == [
        (CODEX_ID, 'member of reviewer, holder of builder', True)]


def test_name_falls_back_to_role():
    assert codex_items([member(label='')], {})[0]['name'] == 'codex:reviewer'


def seat_codex(root):
    with _writing(project(root)) as conn:
        roles.add_member(conn, member())
        roles.add_member(conn, member('codex-99999999', label='gone'))
        roles.set_left(conn, 'reviewer', 'codex-99999999', '2026-12-16T11:00')
        roles.move_seat(conn, 'reviewer', None, holder=CODEX_ID, reserved_for=None, fence_hash=None, claim_tip=None,
                        since=SINCE)


def test_board_json_has_codex_sessions(tmp_path):
    crew(tmp_path)
    assert board_json(tmp_path)['codexSessions'] == []
    seat_codex(tmp_path)
    assert [(row['id'], row['status']) for row in board_json(tmp_path)['codexSessions']] == [
        (CODEX_ID, 'holder of reviewer')]


def test_board_contract_passes(tmp_path):
    crew(tmp_path)
    seat_codex(tmp_path)
    assert contract.board_problems(board_json(tmp_path)) == []


def test_projection_reads_codex(tmp_path):
    crew(tmp_path)
    seat_codex(tmp_path)
    workspace = Path(__file__).resolve().parents[3] / 'mods' / 'sinter-extension' / 'workspace'
    sys.path.insert(0, str(workspace))
    try:
        from board_viewer.projection import project as projection
    finally:
        sys.path.remove(str(workspace))
    rows = [row for row in projection(board_json(tmp_path))['sessions'] if row['source'] == 'Codex']
    assert [(row['title'], row['state']) for row in rows] == [('chat, gpt', 'Never seen')]
