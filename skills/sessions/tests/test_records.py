"""Tests for reading Claude Code's session records, and for this machine's stamp on them."""
import dataclasses
from datetime import datetime, timezone

import pytest

import sessions
import sessions_base
import sessions_directory
from helpers import SID_A, SID_B, SID_C, SID_D, STAMP, START, State, project, write_record


def test_a_record_is_read_with_its_address_status_and_times(tmp_path):
    write_record(tmp_path, 100, SID_A, name='acme-57', status='busy', statusUpdatedAt=86_400_000)
    records, unreadable = sessions.load_records(tmp_path, STAMP)
    assert unreadable == 0
    [record] = records
    assert (record.pid, record.session_id, record.address, record.status) == (100, SID_A, 'acme-57', 'busy')
    assert (record.cwd, record.kind, record.proc_start) == (str(project(tmp_path)), 'interactive', START + 100)
    assert record.status_updated_at == datetime(1970, 1, 2, tzinfo=timezone.utc)


def test_a_missing_records_folder_is_unavailable(tmp_path):
    with pytest.raises(sessions.RecordsUnavailable):
        sessions.load_records(tmp_path, STAMP)


def test_an_empty_records_folder_lists_nothing(tmp_path):
    (tmp_path / 'sessions').mkdir()
    assert sessions.load_records(tmp_path, STAMP) == ([], 0)


def test_a_record_caught_mid_write_is_counted_and_the_rest_listed(tmp_path):
    write_record(tmp_path, 100, SID_A)
    (tmp_path / 'sessions' / '101.json').write_text('{"pid": 101, "sessionId": "73239255-55', encoding='utf-8')
    records, unreadable = sessions.load_records(tmp_path, STAMP)
    assert [r.pid for r in records] == [100]
    assert unreadable == 1


def test_records_none_of_which_can_be_read_are_unavailable(tmp_path):
    folder = tmp_path / 'sessions'
    folder.mkdir()
    (folder / '100.json').write_text('not json', encoding='utf-8')
    (folder / '101.json').write_text('[1, 2]', encoding='utf-8')
    with pytest.raises(sessions.RecordsUnavailable):
        sessions.load_records(tmp_path, STAMP)


@pytest.mark.parametrize('fields', [{'pid': None}, {'sessionId': None}, {'sessionId': '../escape'}, {'pid': 0}])
def test_a_record_without_a_usable_pid_or_conversation_id_is_unreadable(tmp_path, fields):
    write_record(tmp_path, 100, SID_A)
    write_record(tmp_path, 101, SID_B, **fields)
    records, unreadable = sessions.load_records(tmp_path, STAMP)
    assert [r.pid for r in records] == [100]
    assert unreadable == 1


def test_messaging_key_files_are_never_opened(tmp_path, monkeypatch):
    write_record(tmp_path, 100, SID_A)
    (tmp_path / 'sessions' / '100.5b92a56e.key').write_bytes(b'\x00credential')
    real_read_text = sessions.Path.read_text

    def guarded(self, *args, **kwargs):
        assert self.suffix != '.key', 'a messaging credential was opened'
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(sessions.Path, 'read_text', guarded)
    records, unreadable = sessions.load_records(tmp_path, STAMP)
    assert ([r.pid for r in records], unreadable) == ([100], 0)


def test_spare_and_daemon_records_are_skipped_and_background_ones_kept(tmp_path):
    write_record(tmp_path, 100, SID_A)
    write_record(tmp_path, 101, SID_B, spare=True, kind='bg')
    write_record(tmp_path, 102, SID_C, kind='daemon')
    write_record(tmp_path, 103, 'd1dfea3f-24d9-4f71-8be3-36e92995a7f5', kind='daemon-worker')
    write_record(tmp_path, 104, SID_D, kind='bg')
    records, unreadable = sessions.load_records(tmp_path, STAMP)
    assert [(r.pid, r.kind) for r in records] == [(100, 'interactive'), (104, 'bg')]
    assert unreadable == 0


def test_another_machines_records_are_skipped_and_case_does_not_matter(tmp_path):
    write_record(tmp_path, 100, SID_A, pidDomain=STAMP.upper())
    write_record(tmp_path, 101, SID_B, pidDomain='win32:some-other-pc')
    write_record(tmp_path, 102, SID_C, pidDomain=None)
    records, _ = sessions.load_records(tmp_path, STAMP)
    assert [r.pid for r in records] == [100, 102]


def test_records_none_of_which_carries_this_machines_stamp_are_foreign(tmp_path):
    # A stamp computed wrongly for a machine would otherwise list nothing at all, silently.
    write_record(tmp_path, 100, SID_A, pidDomain='win32:some-other-pc')
    write_record(tmp_path, 101, SID_B, pidDomain='win32:0f1e2d3c:pid:[4026531836]')
    with pytest.raises(sessions.RecordsForeign) as caught:
        sessions.load_records(tmp_path, STAMP)
    assert (caught.value.stamp, caught.value.foreign) == (STAMP, 2)


def test_a_record_without_a_name_has_no_address_rather_than_a_guess(tmp_path):
    write_record(tmp_path, 100, SID_A, name=None)
    [record], _ = sessions.load_records(tmp_path, STAMP)
    assert record.address is None


def test_waiting_keeps_what_it_waits_for(tmp_path):
    write_record(tmp_path, 100, SID_A, status='waiting', waitingFor='input needed')
    [record], _ = sessions.load_records(tmp_path, STAMP)
    assert (record.status, record.waiting_for) == ('waiting', 'input needed')


def test_the_machine_stamp_is_computed_as_claude_code_computes_it():
    # CIDE #1: the prefix is Claude Code's build platform (Windows build 2.1.291 `Tis`: win32; Linux build 2.1.299
    # `EDs`: linux, 14 records on one Ubuntu host); elsewhere the bare platform (darwin: inferred, not observed).
    files = {'/etc/machine-id': '0f1e2d3c4b5a69788796a5b4c3d2e1f0\n'}
    links = {'/proc/self/ns/pid': 'pid:[4026531836]'}
    read, readlink = files.__getitem__, links.__getitem__
    assert sessions.machine_stamp('win32', 'PC-07', read, readlink) == 'win32:pc-07'
    assert sessions.machine_stamp('linux', 'work', read, readlink) == LINUX_STAMP
    assert sessions.machine_stamp('darwin', 'mac', read, readlink) == 'darwin'


def test_an_unreadable_machine_id_or_namespace_leaves_its_part_empty():
    def missing(path):
        raise FileNotFoundError(path)

    assert sessions.machine_stamp('linux', 'work', missing, missing) == 'linux::'


# -- j360: off Windows and Linux the stamp is a guess (macOS never observed), so this session's own record, which
# Claude Code wrote, says what it is

def test_on_an_unobserved_platform_the_stamp_is_this_sessions_own_records(tmp_path):
    write_record(tmp_path, 100, SID_A, pidDomain='darwin:mac.local')
    assert sessions.this_machine_stamp(tmp_path, {'CLAUDE_PID': '100'}, platform='darwin', hostname='mac') == (
        'darwin:mac.local', "this session's record")


def test_with_no_own_record_an_unobserved_platform_keeps_its_guess(tmp_path):
    write_record(tmp_path, 100, SID_A, pidDomain=None)
    for env in ({}, {'CLAUDE_PID': '100'}, {'CLAUDE_PID': '101'}):
        assert sessions.this_machine_stamp(tmp_path, env, platform='darwin', hostname='mac') == ('darwin', 'computed')


def test_on_windows_and_linux_the_stamp_is_computed_whatever_the_own_record_says(tmp_path):
    # Linux: the Bash sandbox's own namespace is part of the stamp, and records outside it read as out of view (#5).
    write_record(tmp_path, 100, SID_A, pidDomain='win32:other')
    assert sessions.this_machine_stamp(tmp_path, {'CLAUDE_PID': '100'}, platform='win32', hostname='PC-07') == (
        'win32:pc-07', 'computed')
    assert sessions.this_machine_stamp(tmp_path, {'CLAUDE_PID': '100'}, platform='linux', hostname='work')[1] == (
        'computed')


def test_a_mac_session_finds_its_machines_records_by_its_own_stamp(tmp_path, monkeypatch):
    # Not sys.platform patched: on Windows the darwin liveness path would call os.kill(pid, 0), which terminates.
    monkeypatch.setattr(sessions_directory, 'this_machine_stamp', lambda root, env: sessions.this_machine_stamp(
        root, env, platform='darwin', hostname='mac'))
    write_record(tmp_path, 100, SID_A, pidDomain='darwin:mac.local')
    write_record(tmp_path, 101, SID_B, pidDomain='darwin:mac.local')
    write_record(tmp_path, 102, SID_C, pidDomain='darwin:other-mac.local')
    caller = sessions.find_caller(tmp_path, {'CLAUDE_PID': '100'})
    assert sorted(record.pid for record in caller.records) == [100, 101]


LINUX_STAMP = 'linux:0f1e2d3c4b5a69788796a5b4c3d2e1f0:pid:[4026531836]'
SANDBOXED = 'linux:0f1e2d3c4b5a69788796a5b4c3d2e1f0:pid:[4026532494]'  # the Bash sandbox's own namespace


def test_a_record_from_this_machine_in_another_pid_namespace_is_listed_out_of_view(tmp_path):
    # CIDE #5: bubblewrap runs each Bash command in a PID namespace of its own, so from inside it every record the
    # host's Claude Code wrote carries another namespace; another machine's record stays foreign.
    write_record(tmp_path, 100, SID_A, pidDomain=LINUX_STAMP)
    write_record(tmp_path, 101, SID_B, pidDomain=SANDBOXED)
    write_record(tmp_path, 102, SID_C, pidDomain='linux:aaaabbbbccccddddeeeeffff00001111:pid:[4026531836]')
    records, _ = sessions.load_records(tmp_path, SANDBOXED)
    assert [(record.pid, record.out_of_view) for record in records] == [(100, True), (101, False)]


def test_no_machine_id_never_counts_as_this_machine(tmp_path):
    # Containers often have an empty /etc/machine-id: their namespaces are not this machine's sandbox.
    write_record(tmp_path, 100, SID_A, pidDomain='linux::pid:[4026531836]')
    with pytest.raises(sessions.RecordsForeign):
        sessions.load_records(tmp_path, 'linux::pid:[4026532494]')


def test_a_record_out_of_view_is_unverified_whatever_its_pid_reads(monkeypatch):
    # The sandbox sees none of the host's processes, and `updatedAt` moves only on a status change, so an idle
    # session's age proves nothing: the record exists, its process cannot be checked.
    monkeypatch.setattr(sessions_base, 'PID_NAMESPACE_NESTED', lambda: True)  # this process runs inside one
    seen = []

    def gone(pid, start):
        seen.append(pid)
        return State.GONE

    record = sessions.Record(pid=100, session_id=SID_A, address=None, status='idle', waiting_for=None, cwd='',
                             kind='interactive', proc_start=None, status_updated_at=None)
    assert sessions.record_state(record, gone) is State.GONE and seen == [100]
    out_of_view = dataclasses.replace(record, out_of_view=True)
    assert sessions.record_state(out_of_view, gone) is State.UNVERIFIED and seen == [100]
