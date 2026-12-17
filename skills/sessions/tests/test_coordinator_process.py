"""j260 D1, D1a, D7: the caller's process chain as a tri-state, and the one coordinator check built on it."""
import ast
import inspect
import os
import subprocess
import sys
from pathlib import Path

import pytest

import role_identity
import sessions_base
import sessions_coordination as coordination
import sessions_external as external
import sessions_process_chain as chain
from helpers import SID_A, SID_B, SID_C, START
from sessions_base import FILETIME_PER_SECOND, Record, State
from sessions_coordination import Coordinator, coordinator_process, own_process, say_unavailable, UNAVAILABLE_LINE
from sessions_directory import Caller

PARENTS = {30: 20, 20: 10, 10: 0}  # 30 = the walk's start, 10 the root's child: its parent 0 ends the walk
LATER = 5 * FILETIME_PER_SECOND  # past the start-time tolerance: another process on a reused pid


def record(pid, session_id, start=START, out_of_view=False):
    return Record(pid=pid, session_id=session_id, address=None, status='idle', waiting_for=None, cwd='.',
                  kind='interactive', proc_start=start, status_updated_at=None, out_of_view=out_of_view)


def caller(tmp_path, own, *others):
    return Caller(stamp='stamp', records=tuple(([own] if own else []) + list(others)), unreadable=0, own=own,
                  folder=tmp_path, root=tmp_path, session_id=own.session_id if own else '')


def holding(pid=100, start=START, holder=SID_A):
    return Coordinator(holder=holder, pid=pid, proc_start=start, since='', data={})


def judged(state):
    return lambda pid, start: state


def raising(error):
    def hop(*_args):
        raise error
    return hop


# -- chain_state (D1a) --------------------------------------------------------------------------------------------

def test_chain_state_read_error_is_none(monkeypatch):
    assert chain.chain_state(10, start=30, parent_of=raising(OSError('no /proc')), ns_levels=lambda: 1) is None
    monkeypatch.setattr(chain, '_windows_parents', raising(OSError('no process snapshot')))
    monkeypatch.setattr(chain, '_posix_parent', raising(OSError('no /proc')))
    assert chain.chain_state(10) is None  # the platform's own table read


def test_chain_state_walk_to_root_without_pid_is_false():
    assert chain.chain_state(99, start=30, parent_of=PARENTS.get, ns_levels=lambda: 1) is False


def test_chain_state_finds_an_ancestor():
    assert chain.chain_state(10, start=30, parent_of=PARENTS.get, ns_levels=lambda: 1) is True


def test_chain_state_nspid_two_values_at_ns_root_is_none():
    assert chain.chain_state(99, start=30, parent_of=PARENTS.get, ns_levels=lambda: 2) is None
    # a walk that broke short of the namespace root stays False: the chain was readable
    assert chain.chain_state(99, start=1, parent_of={1: 2, 2: 1}.get, ns_levels=lambda: 2) is False


def test_chain_state_hop_timeout_is_none():
    timeout = subprocess.TimeoutExpired(['ps'], 10)
    assert chain.chain_state(10, start=30, parent_of=raising(timeout), ns_levels=lambda: 1) is None


def test_chain_state_other_error_is_false():
    assert chain.chain_state(10, start=30, parent_of=raising(ValueError('odd stat')), ns_levels=lambda: 1) is False


@pytest.mark.parametrize('platform', ['win32', 'linux', 'darwin'])
@pytest.mark.parametrize('created, expected', [({10: 100, 20: 200, 30: 300}, True), ({10: 100, 20: 400, 30: 300}, False)],
                         ids=['in-order', 'reused'])
def test_chain_state_keeps_a_given_created_of_with_the_platform_hops(monkeypatch, platform, created, expected):
    # T2-m3: a parent_of left to the platform's readers must not replace (win32) or drop (POSIX) the caller's created_of
    monkeypatch.setattr(sys, 'platform', platform)
    monkeypatch.setattr(chain, '_windows_parents', lambda: PARENTS)
    monkeypatch.setattr(chain, '_windows_created', lambda pid: None)  # the platform's own times: unreadable
    monkeypatch.setattr(chain, '_posix_parent', PARENTS.get)
    assert chain.chain_state(10, start=30, created_of=created.get, ns_levels=lambda: 1) is expected


def test_chain_state_pid_not_positive_is_false():
    assert chain.chain_state(0, start=30, parent_of=raising(OSError('never read'))) is False


def test_in_process_chain_never_raises(monkeypatch):
    monkeypatch.setattr(chain, '_windows_parents', raising(ValueError('odd table')))
    monkeypatch.setattr(chain, '_posix_parent', raising(ValueError('odd stat')))
    assert chain.in_process_chain(10) is False
    monkeypatch.setattr(chain, 'chain_state', raising(RuntimeError('broken')))
    assert chain.in_process_chain(10) is False


def test_in_process_chain_is_chain_state_true_only(monkeypatch):
    for state, expected in ((True, True), (None, False), (False, False)):
        monkeypatch.setattr(chain, 'chain_state', lambda pid, state=state: state)
        assert chain.in_process_chain(10) is expected


# -- coordinator_process (D1) -------------------------------------------------------------------------------------

def test_honest_holder_is_coordinator(tmp_path):
    own = record(100, SID_A)
    assert coordinator_process(caller(tmp_path, own), holding(), judged(State.RUNNING)) is True


REAL_NESTED = coordination.NESTED  # bound before the conftest seam


def test_holder_process_under_another_harness_is_not(tmp_path, monkeypatch):
    """j682: a Codex chat's `claude -p --resume` of the holder's conversation runs as the holder's record."""
    monkeypatch.setattr(coordination, 'NESTED', REAL_NESTED)
    claude, codex, shell, npm = (role_identity.Proc(pid, pid + 1, name, 1000 - pid, '') for pid, name in (
        (100, 'claude.exe'), (101, 'codex.exe'), (99, 'bash.exe'), (100, 'node')))  # npm: no exact argv (macOS)
    assert role_identity.marker(npm) == role_identity.UNPROVEN
    own = record(100, SID_A)
    for walk, expected in (([shell, claude, codex], False), ([shell, claude], True), (None, True),
                           ([shell, npm], True), ([shell, npm, codex], False)):
        monkeypatch.setattr(role_identity, 'read_walk', lambda walk=walk: walk)
        assert coordinator_process(caller(tmp_path, own), holding(), judged(State.RUNNING)) is expected, walk
    monkeypatch.setattr(role_identity, 'read_walk', lambda: [shell, claude])
    monkeypatch.setenv(role_identity.CODEX_THREAD_ENV, 'thread-1')
    assert coordinator_process(caller(tmp_path, own), holding(), judged(State.RUNNING)) is False


def test_forged_pid_chain_false_is_not(tmp_path, monkeypatch):
    monkeypatch.setattr(coordination, 'CHAIN', lambda pid, caller: False)  # env pid = holder's, process is not
    own = record(100, SID_A)
    assert coordinator_process(caller(tmp_path, own), holding(), judged(State.RUNNING)) is False


def test_unverified_holder_chain_true_is_not(tmp_path, monkeypatch):
    monkeypatch.setattr(coordination, 'CHAIN', lambda pid, caller: True)
    own = record(100, SID_A)
    assert coordinator_process(caller(tmp_path, own), holding(), judged(State.UNVERIFIED)) is False


def test_sandboxed_coordinator_unverified_holder_chain_none_is_none(tmp_path, monkeypatch):
    monkeypatch.setattr(coordination, 'CHAIN', lambda pid, caller: None)
    monkeypatch.setattr(sessions_base, 'PID_NAMESPACE_NESTED', lambda: True)  # the kernel: this process is nested
    own = record(100, SID_A, out_of_view=True)  # the sandbox sees no host process: UNVERIFIED (I1)
    assert coordinator_process(caller(tmp_path, own), holding(), judged(State.RUNNING)) is None


def test_holder_running_clause_out_of_view_holder_beside_running_own_is_not(tmp_path, monkeypatch):
    # T2-m4a: own record RUNNING, so own_process proves; the refusal comes from the holder's UNVERIFIED state alone
    monkeypatch.setattr(coordination, 'CHAIN', lambda pid, caller: True)
    monkeypatch.setattr(sessions_base, 'PID_NAMESPACE_NESTED', lambda: True)  # out of view needs a nested caller
    own = record(100, SID_B)
    held = record(100, SID_A, out_of_view=True)
    assert coordinator_process(caller(tmp_path, own, held), holding(start=START + LATER), judged(State.RUNNING)) is False


def test_own_record_without_start_time_is_not_the_coordinator(tmp_path, monkeypatch):
    # T2-m4b: same pid as the held record, which runs; own start unknown, so the pair cannot be matched
    monkeypatch.setattr(coordination, 'CHAIN', lambda pid, caller: True)
    own = record(100, SID_B, start=None)
    assert coordinator_process(caller(tmp_path, own, record(100, SID_A)), holding(), judged(State.RUNNING)) is False


def test_real_chain_is_this_process_chain_state(tmp_path):
    # T2-m2: CHAIN's production default (conftest swaps the seam in every other test)
    own = record(os.getpid(), SID_A)
    assert coordination._real_chain(os.getpid(), caller(tmp_path, own)) is True
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(5)'])
    try:
        assert coordination._real_chain(child.pid, caller(tmp_path, own)) is False
    finally:
        child.terminate()
        child.wait(timeout=10)


def test_chain_none_env_mismatch_is_false(tmp_path, monkeypatch):
    monkeypatch.setattr(coordination, 'CHAIN', lambda pid, caller: None)
    own = record(200, SID_B)
    assert coordinator_process(caller(tmp_path, own, record(100, SID_A)), holding(), judged(State.RUNNING)) is False


def test_reused_holder_pid_is_not(tmp_path):
    ended = record(100, SID_A)  # the holder's process ended; its pid now runs the caller
    own = record(100, SID_B, start=START + LATER)

    def state_of(pid, start):
        return State.GONE if start == START else State.RUNNING
    assert coordinator_process(caller(tmp_path, own, ended), holding(), state_of) is False


def test_closed_holder_is_not(tmp_path):
    own = record(300, SID_C)  # the holder's session closed: no record of it is left
    assert coordinator_process(caller(tmp_path, own), holding(), judged(State.RUNNING)) is False


def test_own_none_is_false_chain_not_called(tmp_path, monkeypatch):
    monkeypatch.setattr(coordination, 'CHAIN', raising(AssertionError('CHAIN called without an own record')))
    assert coordinator_process(caller(tmp_path, None, record(100, SID_A)), holding(), judged(State.RUNNING)) is False


def test_chain_argument_overrides_the_seam(tmp_path, monkeypatch):
    monkeypatch.setattr(coordination, 'CHAIN', raising(AssertionError('the seam read despite chain=')))
    own = record(100, SID_A)
    assert coordinator_process(caller(tmp_path, own), holding(), judged(State.RUNNING),
                               chain=lambda pid, caller: False) is False


# -- own_process (D1) ---------------------------------------------------------------------------------------------

def test_own_process_needs_running_and_chain(tmp_path, monkeypatch):
    own = record(100, SID_A)
    assert own_process(caller(tmp_path, own), judged(State.RUNNING)) == (own, False)
    assert own_process(caller(tmp_path, own), judged(State.GONE)) == (None, False)
    assert own_process(caller(tmp_path, own), judged(State.UNVERIFIED)) == (None, False)
    monkeypatch.setattr(coordination, 'CHAIN', lambda pid, caller: False)
    assert own_process(caller(tmp_path, own), judged(State.RUNNING)) == (None, False)


def test_own_process_chain_none_is_env_record_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr(coordination, 'CHAIN', lambda pid, caller: None)
    own = record(100, SID_A)
    assert own_process(caller(tmp_path, own), judged(State.GONE)) == (own, True)


# -- the unavailable line, the seam (D1a, D7) ---------------------------------------------------------------------

def test_unavailable_line_once_on_stderr(capsys):
    assert UNAVAILABLE_LINE == '(process check unavailable here: identity by environment)'
    say_unavailable()
    say_unavailable()
    printed = capsys.readouterr()
    assert (printed.out, printed.err) == ('', UNAVAILABLE_LINE + '\n')


def test_chain_seam_never_imported_by_name():
    # a by-name copy escapes conftest's patch: code reads sessions_coordination.CHAIN at call time
    found = []
    for path in sorted(Path(coordination.__file__).parent.glob('*.py')):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.ImportFrom) and any(
                    alias.name == 'CHAIN' or (alias.name == '*' and node.module == 'sessions_coordination')
                    for alias in node.names):
                found.append(f'{path.name}:{node.lineno}')
    assert found == []
    # I1: a default bound to a real walker at def time would bypass the seam too
    for function in (external.run_external, external.run_release, external._coordinator_caller):
        assert inspect.signature(function).parameters['in_chain'].default is None, function.__name__


@pytest.mark.parametrize('pid', [100, 200])
def test_conftest_chain_is_honest(tmp_path, pid):
    own = record(100, SID_A)
    assert coordination.CHAIN(pid, caller(tmp_path, own)) is (pid == 100)
    assert coordination.CHAIN(pid, caller(tmp_path, None)) is False
