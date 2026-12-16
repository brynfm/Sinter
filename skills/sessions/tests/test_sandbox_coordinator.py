"""Linux Bash sandbox (bubblewrap, a PID namespace per command): the caller's own record is this machine's from
another namespace, so its process cannot be checked from here. Coordinator verbs then take identity by environment,
the same rule `check` applies (one shared function), never a proof. The rule needs the kernel's word that this process
runs in a nested namespace: a record's pidDomain alone is writable by any same-user process. Another machine's
record proves nothing; the strict verbs (a proof, never env identity) stay refused."""
import json

import pytest

import sessions
import sessions_base
import sessions_coordination
import sessions_day
import sessions_external as external
import sessions_land_worktree
import sessions_process_chain
import sessions_work
import test_relay_proven as relay_proven
import test_relayed as relayed_tests
from helpers import (NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, jobs_of, me,
                     project, put_file, write_record)
from sessions_base import INITIAL_PID_NAMESPACE, Record, Refusal, State
from sessions_coordination import BY_PROCESS, Coordinator, UNAVAILABLE_LINE, own_process
from sessions_directory import Caller

HOST = 'linux:0f1e2d3c:pid:[4026531836]'  # the host's namespace, where Claude Code wrote every record
SANDBOX = 'linux:0f1e2d3c:pid:[4026532494]'  # this command's own namespace, same machine id
OTHER_MACHINE = 'linux:9a8b7c6d:pid:[4026531836]'  # another machine id: foreign, never out of view
COORDINATORS_ONLY = ("day and grant are the coordinator's, and terrain is the coordinator, not this session. "
                     + BY_PROCESS)
LISTING_REFUSED = ("Listing a queue and --drop are the coordinator's, and terrain is the coordinator, not this "
                   f'session. {BY_PROCESS} To file work for another session: queue SESSION --job "<one line>" '
                   '(--text-file for the rest).')
PEER_UNPROVEN = ('queue files work as a running session of this project: run it from that session (outside agents: '
                 'sessions.py send --external).')


@pytest.fixture(autouse=True)
def no_real_walk(monkeypatch):
    """A gate bypassing sessions_coordination.CHAIN would read this machine's processes: fail loudly instead."""
    def walked(*_args, **_kwargs):
        pytest.fail('the real process chain was read: a gate bypassed sessions_coordination.CHAIN')
    monkeypatch.setattr(sessions_process_chain, 'chain_state', walked)


def setting(root):
    """guns (A, 100), ships (B, 101), terrain (C, 102, the coordinator)."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102)


def viewed_from(root, monkeypatch, stamp, nested, domains=None):
    """Every record carries the host's namespace (`domains`: pid -> another); this command reads `stamp` as its own,
    and the kernel says `nested`. The chain walk never finds a host pid (False, as the real walk gives inside the
    sandbox's own /proc, and on a host for a pid outside the caller's chain)."""
    for path in (root / 'sessions').glob('*.json'):
        data = json.loads(path.read_text(encoding='utf-8'))
        domain = (domains or {}).get(data['pid'], HOST)
        path.write_text(json.dumps({**data, 'pidDomain': domain}), encoding='utf-8')
    monkeypatch.setattr(sessions_base, 'machine_stamp', lambda platform, hostname: stamp)
    monkeypatch.setattr(sessions_base, 'PID_NAMESPACE_NESTED', lambda: nested)
    monkeypatch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: False)


def sandboxed(root, monkeypatch, domains=None):
    setting(root)
    viewed_from(root, monkeypatch, SANDBOX, True, domains)


def terrain(root):
    return me(root, sid=SID_C, pid=102)


def grant(root, env):
    assert sessions_day.run_day(root, env, NOW, 'open', unlimited=True, state_of=alive) == 0
    return sessions_day.run_grant(root, env, NOW, 'guns', 1, 'attachments tasks 5-7', state_of=alive)


def refused_grant(root, env, words=COORDINATORS_ONLY):
    with pytest.raises(Refusal) as refused:
        sessions_day.run_grant(root, env, NOW, 'ships', 1, 'j1', state_of=alive)
    assert str(refused.value) == words
    assert not sessions.load_coordinator(project(root)).grants


# -- the shared rule ------------------------------------------------------------------------------------------------

def record(out_of_view):
    return Record(pid=100, session_id=SID_A, address=None, status='idle', waiting_for=None, cwd='.',
                  kind='interactive', proc_start=START, status_updated_at=None, out_of_view=out_of_view)


def test_process_out_of_view_needs_the_record_mark_and_a_nested_namespace(monkeypatch):
    monkeypatch.setattr(sessions_base, 'PID_NAMESPACE_NESTED', lambda: True)
    assert sessions_base.process_out_of_view(record(True)) is True
    assert sessions_base.process_out_of_view(record(False)) is False
    monkeypatch.setattr(sessions_base, 'PID_NAMESPACE_NESTED', lambda: False)
    assert sessions_base.process_out_of_view(record(True)) is False


def test_live_nested_reads_the_kernel(monkeypatch):
    other = 'pid:[4026532494]'
    monkeypatch.setattr(sessions_base, 'PID_ONE_COMM', lambda: 'bwrap', raising=False)
    assert sessions_base._live_nested('linux', lambda: 2, lambda path: INITIAL_PID_NAMESPACE) is True
    assert sessions_base._live_nested('linux', lambda: 1, lambda path: other) is True  # bubblewrap's own /proc
    assert sessions_base._live_nested('linux', lambda: 1, lambda path: INITIAL_PID_NAMESPACE) is False
    assert sessions_base._live_nested('win32', lambda: 2, lambda path: other) is False

    def unreadable(*_args):
        raise OSError('no /proc')
    assert sessions_base._live_nested('linux', unreadable, unreadable) is False


@pytest.mark.parametrize('pid_one, nested', [('bwrap', True), ('docker-init', False), ('systemd', False),
                                             ('init', False), ('bash', False), (None, False)])
def test_live_nested_needs_bubblewrap_as_pid_one(monkeypatch, pid_one, nested):
    # A container, devcontainer or WSL2 session is below the first namespace too: only bwrap as pid 1 is the sandbox.
    monkeypatch.setattr(sessions_base, 'PID_ONE_COMM', lambda: pid_one, raising=False)
    assert sessions_base._live_nested('linux', lambda: 1, lambda path: 'pid:[4026532494]') is nested


def test_pid_one_comm_reads_proc_one():
    read = []

    def comm(path):
        read.append(path)
        return 'bwrap\n'

    def unreadable(path):
        raise OSError('no /proc/1')
    assert sessions_base._pid_one_comm(comm) == 'bwrap' and read == ['/proc/1/comm']
    assert sessions_base._pid_one_comm(unreadable) is None


# Claude Code's sandbox runtime (Linux, managed sandbox; reading 2026-12-16, `ps -o pid,comm,args -p 1,2,3`):
#     1 3      /proc/self/fd/3 /bin/bash -c exec 3<&- || exit 126; source .../shell-snapshots/snapshot-bash-....sh ...
#     2 bash   /bin/bash -c exec 3<&- || exit 126; ...
# pid 1 is the runtime's fd exec, so the kernel names it '3'; SANDBOX_RUNTIME=1 is set.
RUNTIME_COMM = '3'
RUNTIME_ARGV = ['/proc/self/fd/3', '/bin/bash', '-c',
                'exec 3<&- || exit 126; source .../shell-snapshots/snapshot-bash-....sh ...']


def runtime(monkeypatch, comm=RUNTIME_COMM, argv=RUNTIME_ARGV, flag=True):
    monkeypatch.setattr(sessions_base, 'PID_ONE_COMM', lambda: comm, raising=False)
    monkeypatch.setattr(sessions_base, 'PID_ONE_ARGV', lambda: argv, raising=False)
    monkeypatch.setattr(sessions_base, 'SANDBOX_RUNTIME_SET', lambda: flag, raising=False)


def test_live_nested_knows_the_sandbox_runtime_fd_exec(monkeypatch):
    runtime(monkeypatch)
    assert sessions_base._live_nested('linux', lambda: 1, lambda path: 'pid:[4026532494]') is True
    assert sessions_base._live_nested('linux', lambda: 1, lambda path: INITIAL_PID_NAMESPACE) is False  # not nested


@pytest.mark.parametrize('argv, flag', [
    (RUNTIME_ARGV, False),  # the runtime's own flag missing: an fd exec alone is not enough
    (None, True),  # /proc/1/cmdline unreadable
    (['/proc/self/fd/3', '/usr/bin/python3', '-c', 'x'], True),  # pid 1 runs no shell
    (['/proc/self/fd/3', '/bin/bash', 'script.sh'], True),  # a shell, but no -c command
    (['/proc/self/fd/x', '/bin/bash', '-c', 'x'], True),  # not an fd number
    (['/proc/self/fd/3x', '/bin/bash', '-c', 'x'], True),  # the fd path must be the whole argv[0]
    (['/tmp/proc/self/fd/3', '/bin/bash', '-c', 'x'], True),  # nor found inside a longer path
    (['/proc/self/fd/٣', '/bin/bash', '-c', 'x'], True),  # a non-ASCII digit is no fd number
    (['/proc/self/fd/3', '/usr/bin/fish', '-c', 'x'], True),  # a shell outside the runtime's set
    (['/proc/self/fd/3', '/bin/ksh', '-c', 'x'], True),
    (['/proc/self/fd/3'], True),  # nothing after the fd
    (['/sbin/init', '/bin/bash', '-c', 'x'], True),  # a container's pid 1
])
def test_live_nested_refuses_what_is_not_the_runtime(monkeypatch, argv, flag):
    runtime(monkeypatch, argv=argv, flag=flag)
    assert sessions_base._live_nested('linux', lambda: 1, lambda path: 'pid:[4026532494]') is False


def test_runtime_flag_alone_is_not_the_sandbox(monkeypatch):
    # SANDBOX_RUNTIME=1 can be set by anyone: with pid 1 a container's init it proves nothing.
    runtime(monkeypatch, comm='docker-init', argv=['/sbin/docker-init', '--', 'bash'], flag=True)
    assert sessions_base._live_nested('linux', lambda: 1, lambda path: 'pid:[4026532494]') is False


def test_pid_one_argv_reads_proc_one_cmdline():
    read = []

    def cmdline(path):
        read.append(path)
        return '\0'.join(RUNTIME_ARGV) + '\0'

    def unreadable(path):
        raise OSError('no /proc/1')
    assert sessions_base._pid_one_argv(cmdline) == RUNTIME_ARGV and read == ['/proc/1/cmdline']
    assert sessions_base._pid_one_argv(unreadable) is None


def test_sandbox_runtime_flag_reads_the_environment():
    assert sessions_base._sandbox_runtime_set({'SANDBOX_RUNTIME': '1'}) is True
    assert sessions_base._sandbox_runtime_set({'SANDBOX_RUNTIME': '0'}) is False
    assert sessions_base._sandbox_runtime_set({}) is False


def test_host_judges_an_out_of_view_record_by_its_process(monkeypatch):
    seen = []

    def gone(pid, start):
        seen.append(pid)
        return State.GONE
    assert sessions_base.record_state(record(True), gone) is State.GONE and seen == [100]  # conftest: not nested


def test_own_process_out_of_view_is_env_identity_chain_not_read(tmp_path, monkeypatch):
    def read(pid, caller):
        pytest.fail('CHAIN read for a record from another PID namespace')
    monkeypatch.setattr(sessions_coordination, 'CHAIN', read)
    monkeypatch.setattr(sessions_base, 'PID_NAMESPACE_NESTED', lambda: True)
    own = record(True)
    caller = Caller(stamp=SANDBOX, records=(own,), unreadable=0, own=own, folder=tmp_path, root=tmp_path,
                    session_id=SID_A)
    assert own_process(caller, alive) == (own, True)  # unavailable, never proven


# -- (1) the coordinator's own session, sandboxed ------------------------------------------------------------------

def test_sandboxed_coordinator_grant_passes_with_line(tmp_path, monkeypatch, capsys):
    sandboxed(tmp_path, monkeypatch)
    assert grant(tmp_path, terrain(tmp_path)) == 0
    assert sessions.load_coordinator(project(tmp_path)).grants[0].session_id == SID_A
    assert capsys.readouterr().err.count(UNAVAILABLE_LINE) == 1


def test_sandboxed_coordinator_queue_files_with_line(tmp_path, monkeypatch, capsys):
    sandboxed(tmp_path, monkeypatch)
    assert sessions_work.run_queue(tmp_path, terrain(tmp_path), NOW, 'guns', job='Sights', state_of=alive,
                                   work=True) == 0
    [job] = jobs_of(tmp_path)
    assert job['owner_name'] == 'guns'
    assert capsys.readouterr().err.count(UNAVAILABLE_LINE) == 1


def test_sandboxed_coordinator_queue_listing_passes(tmp_path, monkeypatch, capsys):
    sandboxed(tmp_path, monkeypatch)
    assert sessions_work.run_queue(tmp_path, terrain(tmp_path), NOW, 'guns', state_of=alive) == 0
    assert capsys.readouterr().err.count(UNAVAILABLE_LINE) == 1


# -- (2) same sandbox, the caller is not the role holder -----------------------------------------------------------

def test_sandboxed_non_holder_grant_refused(tmp_path, monkeypatch):
    sandboxed(tmp_path, monkeypatch)
    refused_grant(tmp_path, me(tmp_path))


def test_sandboxed_non_holder_queue_listing_refused(tmp_path, monkeypatch):
    sandboxed(tmp_path, monkeypatch)
    with pytest.raises(Refusal) as refused:
        sessions_work.run_queue(tmp_path, me(tmp_path), NOW, 'ships', state_of=alive)
    assert str(refused.value) == LISTING_REFUSED


def test_accepted_risk_namespace_with_forged_claude_pid_is_env_identity(tmp_path, monkeypatch, capsys):
    """Accepted risk (process_out_of_view's docstring): a process in a PID namespace of its own, guns' conversation,
    CLAUDE_PID forged to the holder's: env identity, as the sandbox and the install before the process check gave.
    Chosen, not incidental: no stronger proof exists from inside a namespace."""
    sandboxed(tmp_path, monkeypatch)
    assert grant(tmp_path, me(tmp_path, sid=SID_A, pid=102)) == 0
    assert capsys.readouterr().err.count(UNAVAILABLE_LINE) == 1


# -- (3) the caller's record is another machine's: unchanged refusal -----------------------------------------------

def test_coordinator_record_from_another_machine_grant_refused(tmp_path, monkeypatch):
    sandboxed(tmp_path, monkeypatch, domains={102: OTHER_MACHINE})  # terrain's CLAUDE_PID names a foreign record
    with pytest.raises(Refusal):
        sessions_day.run_grant(tmp_path, terrain(tmp_path), NOW, 'guns', 1, 'j1', state_of=alive)
    assert not sessions.load_coordinator(project(tmp_path)).grants


def test_coordinator_record_from_another_machine_queue_refused(tmp_path, monkeypatch):
    sandboxed(tmp_path, monkeypatch, domains={102: OTHER_MACHINE})
    with pytest.raises(Refusal):
        sessions_work.run_queue(tmp_path, terrain(tmp_path), NOW, 'guns', job='Sights', state_of=alive, work=True)
    assert jobs_of(tmp_path) == []


# -- a normal host, no nesting: a crafted out-of-view record opens nothing -----------------------------------------

def crafted(root, number, sid, pid):
    """A record file a same-user process wrote: process `pid`, conversation `sid`, another namespace's pidDomain."""
    write_record(root, number, sid, pid=pid, procStart=str(START + pid), pidDomain=SANDBOX)


def test_host_crafted_out_of_view_holder_record_with_forged_pid_refused(tmp_path, monkeypatch):
    setting(tmp_path)
    viewed_from(tmp_path, monkeypatch, HOST, False)
    crafted(tmp_path, 0, SID_C, 102)  # sessions/0.json, read before the real 102.json
    forged = me(tmp_path, sid=SID_A, pid=102)
    with pytest.raises(Refusal) as refused:
        sessions_day.run_day(tmp_path, forged, NOW, 'open', unlimited=True, state_of=alive)
    assert str(refused.value) == COORDINATORS_ONLY
    refused_grant(tmp_path, forged)


def test_host_crafted_out_of_view_peer_record_files_nothing(tmp_path, monkeypatch):
    setting(tmp_path)
    viewed_from(tmp_path, monkeypatch, HOST, False)
    crafted(tmp_path, 500, SID_B, 500)  # a fresh pid under ships' conversation
    with pytest.raises(Refusal) as refused:
        sessions_work.run_queue(tmp_path, me(tmp_path, sid=SID_B, pid=500), NOW, 'guns', job='Sights',
                                state_of=alive, work=True)
    assert str(refused.value) == PEER_UNPROVEN
    assert jobs_of(tmp_path) == []


# -- the live read end to end: pid 1 tells the sandbox from a container ---------------------------------------------

CONTAINER = 'linux:0f1e2d3c:pid:[4026532777]'  # a devcontainer's namespace: its sessions' records carry it too


def live(monkeypatch, namespace, pid_one):
    """The nested switch through the real reader: below the first namespace (`namespace`'s link), pid 1 `pid_one`."""
    link = namespace.split(':', 2)[2]
    monkeypatch.setattr(sessions_base, 'PID_ONE_COMM', lambda: pid_one, raising=False)
    monkeypatch.setattr(sessions_base, 'PID_NAMESPACE_NESTED',
                        lambda: sessions_base._live_nested('linux', lambda: 1, lambda path: link))


def refused_day_and_grant(root, env):
    with pytest.raises(Refusal) as refused:
        sessions_day.run_day(root, env, NOW, 'open', unlimited=True, state_of=alive)
    assert str(refused.value) == COORDINATORS_ONLY
    refused_grant(root, env)


@pytest.mark.parametrize('pid_one', ['docker-init', 'systemd'])
def test_container_crafted_out_of_view_holder_record_with_forged_pid_refused(tmp_path, monkeypatch, pid_one):
    setting(tmp_path)
    viewed_from(tmp_path, monkeypatch, CONTAINER, False, domains={100: CONTAINER, 101: CONTAINER, 102: CONTAINER})
    live(monkeypatch, CONTAINER, pid_one)
    crafted(tmp_path, 0, SID_C, 102)  # sessions/0.json, another namespace's pidDomain, read before 102.json
    refused_day_and_grant(tmp_path, me(tmp_path, sid=SID_A, pid=102))


def test_live_sandbox_bwrap_pid_one_coordinator_grant_passes_with_line(tmp_path, monkeypatch, capsys):
    sandboxed(tmp_path, monkeypatch)
    live(monkeypatch, SANDBOX, 'bwrap')
    assert grant(tmp_path, terrain(tmp_path)) == 0
    assert capsys.readouterr().err.count(UNAVAILABLE_LINE) == 1


def test_live_sandbox_runtime_pid_one_coordinator_grant_passes_with_line(tmp_path, monkeypatch, capsys):
    sandboxed(tmp_path, monkeypatch)
    live(monkeypatch, SANDBOX, RUNTIME_COMM)
    runtime(monkeypatch)
    assert grant(tmp_path, terrain(tmp_path)) == 0
    assert capsys.readouterr().err.count(UNAVAILABLE_LINE) == 1


def test_live_sandbox_runtime_without_its_flag_refused(tmp_path, monkeypatch):
    sandboxed(tmp_path, monkeypatch)
    live(monkeypatch, SANDBOX, RUNTIME_COMM)
    runtime(monkeypatch, flag=False)
    refused_day_and_grant(tmp_path, terrain(tmp_path))


def test_live_sandbox_pid_one_unreadable_is_not_nested_refused(tmp_path, monkeypatch):
    sandboxed(tmp_path, monkeypatch)
    live(monkeypatch, SANDBOX, None)  # /proc/1/comm unreadable: fail closed
    refused_day_and_grant(tmp_path, terrain(tmp_path))


# -- strict verbs (a proof, never env identity) stay refused for a sandboxed holder ---------------------------------

def test_sandboxed_holder_external_add_refused(tmp_path, monkeypatch):
    sandboxed(tmp_path, monkeypatch)
    with pytest.raises(Refusal) as refused:
        external.run_external(tmp_path, terrain(tmp_path), NOW, 'add', 'antigravity:x', state_of=alive)
    assert str(refused.value) == external.ADMIN_ONLY


def test_sandboxed_holder_relay_answer_refused(tmp_path, monkeypatch):
    setting(tmp_path)
    put_file(tmp_path, SID_A, 'Guns.')
    put_file(tmp_path, SID_C, 'Terrain.')
    assert relay_proven.ask(tmp_path, why=relay_proven.QUESTION) == 0  # guns asks a1 from the host
    viewed_from(tmp_path, monkeypatch, SANDBOX, True)
    with pytest.raises(Refusal) as refused:
        relay_proven.relay(tmp_path)
    assert str(refused.value) == relay_proven.RELAY_UNAVAILABLE
    assert relay_proven.rows(tmp_path) == ([], [])


def test_sandboxed_holder_typed_marks_no_relayed_rows(tmp_path, monkeypatch):
    setting(tmp_path)
    monkeypatch.chdir(project(tmp_path))
    relayed_tests.relayed(tmp_path)  # relayed from the host, proven
    viewed_from(tmp_path, monkeypatch, SANDBOX, True)
    relayed_tests.typed(tmp_path)
    assert [row['typed_after'] for row in relayed_tests.logged(tmp_path)] == [None]


def test_sandboxed_coordinator_here_never_by_records(tmp_path, monkeypatch):
    sandboxed(tmp_path, monkeypatch)
    monkeypatch.setattr(sessions_land_worktree, 'process_state', alive)
    monkeypatch.setattr(sessions_process_chain, 'chain_state', lambda pid: False)  # the host pid, unseen inside
    held = Coordinator(holder=SID_C, pid=102, proc_start=START + 102, since='', data={})
    assert sessions_land_worktree.coordinator_here(held) is False
