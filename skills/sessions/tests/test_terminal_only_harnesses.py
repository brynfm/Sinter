"""`_terminal_only` (every store, trust and floor verb) refuses Pi by its env marks and Codex by an ancestor (j248 S1
T12, spec D4). Rows and env are fakes built here: no real process list, no real env."""
from __future__ import annotations

import sys

import pytest

from sessions_base import Refusal
from sessions_directory import TERMINAL_ONLY, _terminal_only
from sessions_pi_caller import pi_env_marked
from sessions_strays import Process, codex_above, harness_markers

OWN = 9  # the caller's pid in the fake rows


def chain(top: str, command: str | None = None) -> list[Process]:
    """`top` <- cmd <- python (pid OWN), each parent older than its child."""
    return [Process(7, 1, top, 100.0, None, command or top), Process(8, 7, 'cmd.exe', 50.0, None, 'cmd.exe /c python'),
            Process(OWN, 8, 'python.exe', 1.0, None, 'python.exe sessions.py')]


PLAIN = chain('explorer.exe')


def refused(env: dict[str, str], rows: list[Process] = PLAIN) -> None:
    with pytest.raises(Refusal) as caught:
        _terminal_only(env, processes=lambda: rows, pid=OWN)
    assert str(caught.value) == TERMINAL_ONLY


def test_refuses_pi_coding_agent_env():
    refused({'PI_CODING_AGENT': 'true'})
    refused({'PI_SESSION_ID': ''})  # present-but-empty still a Pi shell


def test_refuses_pi_mark_env():
    refused({'SINTER_PI_MARK': 'ab12'})


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows env keys match in any case')
def test_refuses_pi_marks_in_any_case_on_windows():
    refused({'Sinter_Pi_Mark': 'ab12'})
    refused({'pi_coding_agent': 'true'})


def test_refuses_ai_agent_pi_only():
    refused({'AI_AGENT': 'pi'})
    _terminal_only({'AI_AGENT': 'other'}, processes=lambda: PLAIN, pid=OWN)
    assert pi_env_marked({'AI_AGENT': 'pi'}) and not pi_env_marked({'AI_AGENT': 'other'})


def test_ai_agent_value_ignores_case_and_padding():
    refused({'AI_AGENT': ' Pi \n'})
    assert not pi_env_marked({'AI_AGENT': 'pipe'}) and not pi_env_marked({'AI_AGENT': ''})


def test_env_keys_exact_case_off_windows(monkeypatch):
    import sessions_pi_caller
    monkeypatch.setattr(sessions_pi_caller.sys, 'platform', 'linux')
    assert not pi_env_marked({'pi_coding_agent': 'true', 'Sinter_Pi_Mark': 'ab12', 'ai_agent': 'pi'})
    assert pi_env_marked({'PI_CODING_AGENT': 'true'}) and pi_env_marked({'AI_AGENT': 'pi'})


def test_refuses_codex_ancestor():
    refused({}, chain('codex.exe'))
    refused({}, chain('codex'))
    npm = 'node.exe C:\\npm\\node_modules\\@openai\\codex\\bin\\codex.js'
    refused({}, chain('node.exe', npm))
    refused({}, chain('node', 'node /usr/lib/node_modules/@openai/codex/bin/codex.js exec'))
    assert codex_above(OWN, chain('codex.exe')) == 7
    assert codex_above(OWN, PLAIN) is None
    assert codex_above(OWN, chain('node.exe', 'node.exe C:/tools/codexlike/cli.js')) is None


def test_refuses_codex_env():
    """The process list can be unreadable in Codex's sandbox: its variables alone refuse, empty too."""
    for name in ('CODEX_THREAD_ID', 'CODEX_SESSION_ID'):
        refused({name: 't1'})
        refused({name: ''})
        with pytest.raises(Refusal):
            _terminal_only({name: ''}, processes=lambda: None, pid=OWN)


def test_harness_markers_names_each_harness_above():
    assert harness_markers(OWN, chain('codex.exe')) == {'codex'}
    assert harness_markers(OWN, chain('agy.exe')) == {'agy'}
    assert harness_markers(OWN, chain('claude.exe')) == {'claude'}
    assert harness_markers(OWN, chain('pi')) == {'pi'}
    assert harness_markers(OWN, PLAIN) == set()
    assert harness_markers(42, PLAIN) == set()  # pid unlisted


def test_pi_agent_dir_alone_passes():
    _terminal_only({'PI_CODING_AGENT_DIR': 'C:/pi'}, processes=lambda: PLAIN, pid=OWN)
    assert not pi_env_marked({'PI_CODING_AGENT_DIR': 'C:/pi'})


def test_plain_terminal_passes():
    _terminal_only({'PATH': 'C:/Windows'}, processes=lambda: PLAIN, pid=OWN)
    _terminal_only({}, processes=lambda: None, pid=OWN)  # list unreadable: the env alone
