"""Writes mods/coordinator/tests/fixtures/roles-board.json (j529 T7): `python skills/sessions/tests/write_roles_fixture.py`.
Runs itself under pytest, so the conftest confinement (temp config root, project, no real process list) holds while the
store is built. Only `coordinator` is joinable by a verb: every member and seat here (other roles, the Pi and
Antigravity members included) is written straight into the store. test_role_lines compares against the file; no
switch rewrites it."""
import sys
from pathlib import Path

import pytest

FIXTURE = Path(__file__).resolve().parents[3] / 'mods' / 'coordinator' / 'tests' / 'fixtures' / 'roles-board.json'
SCRIPT = Path('C:/x/sessions.py')
if __name__ == '__main__':
    sys.exit(pytest.main([f'{__file__}::test_write_roles_fixture', '-q', '-p', 'no:cacheprovider']))

import json  # noqa: E402
from datetime import datetime, timezone  # noqa: E402

import sessions_files  # noqa: E402
import sessions_role  # noqa: E402
import sessions_role_lines as lines  # noqa: E402
import sessions_role_store as roles  # noqa: E402
import sessions_role_work as work  # noqa: E402
import sessions_store  # noqa: E402
from helpers import NOW, SID_A, SID_B, START, alive, coordinator_file, me, project, put_file, write_record, \
    write_transcript  # noqa: E402
from sessions_directory import find_caller  # noqa: E402

CLOSED = '9c1f4e2a-7b3d-4c5e-8f6a-1b2c3d4e5f60'  # closed, transcript kept: resume
LOST = '4e8a2c6f-1b3d-4f5e-8a7b-9c0d1e2f3a4b'  # closed, transcript gone: recover
# Stamps as role verbs write them (`_stamp`: `+0000`, no colon), so every reader is tested on the real form.
JOINED = sessions_role._stamp(datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc))
SINCE = sessions_role._stamp(datetime(2026, 12, 14, 11, 0, tzinfo=timezone.utc))
LEFT = sessions_role._stamp(datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc))
FENCE_HASH = 'f3' * 32
CLAIM_TIP = 'c0ffee' + '0' * 34
MEMBER_PID = 987654
MEMBER_START = '133999999999999999'
HOSTILE_LABEL = 'weapons\n$(x)'
PATH_LABEL = 'C:/Users/someone/work'


def _row(folder, sid):
    with sessions_files._writing(folder) as conn:
        return sessions_store.key_of(conn, sid)


def add(folder, role, member_id, harness, row=None, label='x', left=None):
    with sessions_files._writing(folder) as conn:
        roles.add_member(conn, roles.Member(role, member_id, row, harness, MEMBER_PID, MEMBER_START, label, JOINED,
                                            'session', None))
        if left:
            roles.set_left(conn, role, member_id, left)
    return member_id


def seat(folder, role, holder=None, reserved=None):
    with sessions_files._writing(folder) as conn:
        roles.move_seat(conn, role, None, holder=holder, reserved_for=reserved, fence_hash=FENCE_HASH,
                        claim_tip=CLAIM_TIP, since=SINCE)


def build_store(tmp_path):
    """Every state, chat mode and how; a legacy holder; a holder with no member row; a left member; hostile and
    path labels. The agreement has no coordinator section: coordinator's other members get `setup`."""
    folder = project(tmp_path)
    write_record(tmp_path, 100, SID_A)
    write_record(tmp_path, 200, SID_B)
    put_file(tmp_path, SID_A, 'Guns.', name='guns')
    put_file(tmp_path, SID_B, 'Chief.')
    put_file(tmp_path, CLOSED, 'Weapons.', name='weapons')
    write_transcript(tmp_path, CLOSED, b'', folder='x')
    put_file(tmp_path, LOST, 'Lost.', name='lost')
    a, b, closed, lost = (str(_row(folder, sid)) for sid in (SID_A, SID_B, CLOSED, LOST))
    coordinator_file(tmp_path, SID_B, 200, START + 200)  # legacy holder, running
    add(folder, 'coordinator', b, 'claude', int(b))  # own legacy holder: claim
    add(folder, 'coordinator', closed, 'claude', int(closed), HOSTILE_LABEL)  # setup
    seat(folder, 'reviewer', holder=a)  # held
    add(folder, 'reviewer', a, 'claude', int(a))
    add(folder, 'reviewer', lost, 'claude', int(lost), PATH_LABEL)
    add(folder, 'reviewer', 'codex-0a1b2c3d', 'codex')
    add(folder, 'reviewer', 'pi-mapper', 'pi')
    seat(folder, 'tester', holder=closed)  # holder-gone
    add(folder, 'tester', closed, 'claude', int(closed))
    add(folder, 'tester', lost, 'claude', int(lost))
    add(folder, 'tester', a, 'claude', int(a), left=LEFT)
    seat(folder, 'builder', reserved=a)  # reserved
    add(folder, 'builder', a, 'claude', int(a))
    add(folder, 'builder', 'codex-0a1b2c3d', 'codex')
    add(folder, 'builder', '999', 'claude', 999)  # session row deleted: unknown
    seat(folder, 'planner')  # vacant, binding
    add(folder, 'planner', closed, 'claude', int(closed))
    add(folder, 'planner', 'ag-builder', 'antigravity')
    seat(folder, 'writer', holder='ghost-1')  # holder with no member row
    return folder


def roles_of(tmp_path, folder, env=None):
    env = env or me(tmp_path)
    records = list(find_caller(tmp_path, env).records)
    with sessions_files._reading(folder) as conn:
        return lines.role_lines(tmp_path, env, NOW, conn, records, alive)


def moved_on(folder):
    """reviewer's work moves with its seat: two jobs with its holder, so `lost` is on standby, with one of its own."""
    with sessions_files._writing(folder) as conn:
        work.make_shelf(conn, 'reviewer')
        for sid in (SID_A, SID_A, LOST):
            sessions_store.new_job(conn, sessions_store.key_of(conn, sid), 'Moss', 'build', SINCE, 'command', False)


def fixture_data(tmp_path):
    folder = build_store(tmp_path)
    moved_on(folder)
    board = roles_of(tmp_path, folder)
    return {'board': {'roles': board, 'rolesVersion': lines.ROLE_LINES_VERSION}, 'script': SCRIPT.as_posix(),
            'lines': {f"{entry['role']}:{member['member']}": lines.text_lines(entry, member, SCRIPT, 'python')
                      for entry in board for member in entry['members']}}


def test_write_roles_fixture(tmp_path):
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text(json.dumps(fixture_data(tmp_path), indent=1) + '\n', encoding='utf-8')
