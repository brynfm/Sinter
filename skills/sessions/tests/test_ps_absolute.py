"""j260 I1: macOS `ps` runs by absolute path with a fixed environment, so a `ps` first on PATH never answers an
identity read (process chain, a record's start, a Pi server's argv). M1: a `ps` that runs but fails reads as unreadable
(chain None, D1a), never as a walk ended at the root (False)."""
# testing-select: reads skills/sessions/skill/*.py
import os
import subprocess
import sys
from pathlib import Path

import pytest

import sessions_base
import sessions_pi_identity
import sessions_pi_server_os as server_os
import sessions_process_chain as chain

PS_ENV = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}
PS_ARGV_ALLOWED = {'sessions_busy.py'}  # busy's program-name list: a load reading, no identity or authority


class Runs:
    """subprocess.run stand-in: records (argv, env), answers with one result."""
    def __init__(self, stdout='', returncode=0):
        self.calls, self.stdout, self.returncode = [], stdout, returncode

    def __call__(self, argv, **options):
        self.calls.append((list(argv), options.get('env')))
        return subprocess.CompletedProcess(argv, self.returncode, stdout=self.stdout, stderr='')


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """macOS with a fake `ps` first on PATH: a bare `ps` would run it."""
    (tmp_path / 'ps').write_text('#!/bin/sh\necho 1\n', encoding='utf-8')
    monkeypatch.setenv('PATH', str(tmp_path) + os.pathsep + os.environ.get('PATH', ''))
    monkeypatch.setattr(sys, 'platform', 'darwin')


def answering(monkeypatch, runs):
    monkeypatch.setattr(subprocess, 'run', runs)
    return runs


def test_chain_parent_read_by_absolute_ps(mac, monkeypatch):
    runs = answering(monkeypatch, Runs('20\n'))
    assert chain._posix_parent(30) == 20
    assert runs.calls == [(['/bin/ps', '-o', 'ppid=', '-p', '30'], PS_ENV)]


def test_markers_table_read_by_absolute_ps(mac, monkeypatch):
    runs = answering(monkeypatch, Runs(' 30 20 claude\n 20 1 agy\n'))
    hop, check_created = chain._ancestry()
    assert (hop(30), check_created) == ((20, 'claude', None), False)
    assert runs.calls == [(['/bin/ps', '-A', '-o', 'pid=,ppid=,comm='], PS_ENV)]


def test_server_argv_read_by_absolute_ps(mac, monkeypatch):
    monkeypatch.setattr(server_os, 'process_arguments', lambda pid: None)
    runs = answering(monkeypatch, Runs('python -m pi\n'))
    assert server_os.command_argv(77) == ['python', '-m', 'pi']
    assert runs.calls == [(['/bin/ps', '-ww', '-o', 'args=', '-p', '77'], PS_ENV)]


def test_one_ps_constant_and_no_bare_ps():
    assert sessions_base.PS == '/bin/ps' and sessions_pi_identity.PS is sessions_base.PS
    assert sessions_base.PS_ENV == PS_ENV
    found = [path.name for path in sorted(Path(chain.__file__).parent.glob('*.py'))
             if "['ps'" in path.read_text(encoding='utf-8') and path.name not in PS_ARGV_ALLOWED]
    assert found == []


@pytest.mark.parametrize('stdout, returncode', [('', 1), ('', 0), ('garbage\n', 0)],
                         ids=['exit-1', 'empty', 'unparsable'])
def test_ps_failing_reads_as_unreadable(mac, monkeypatch, stdout, returncode):
    answering(monkeypatch, Runs(stdout, returncode))
    assert chain.chain_state(10, start=30, ns_levels=lambda: 1) is None
