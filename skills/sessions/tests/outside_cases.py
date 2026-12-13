"""The outside verb tests' harness fixture (Pi plan T4a, T4b): each case one sessions_outside.Harness and how a test
reaches it (CLI words, env, row id, prefix file seam), with literal expected values (T4a-M3: never read from the record
under test). Pi's env writes the session file (Pi's file name; header `cwd` = the current folder) and the state file
(project + extensionSeenAt + extensionMark, as the extension's hook would) once, under the temp folder conftest gives
{pi_state}; the env carries the extension's mark (PI_MARK: one mark for every Pi caller here, spec D5);
Pi's tree is a fake path (no git): the git forms live in test_pi_session_verbs.py."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
from collections.abc import Callable
from pathlib import Path

import pytest

import outside_hook_core
import outside_hook_process
import sessions_ag
import sessions_directory
import sessions_external
import sessions_outside
import sessions_pi_caller
import sessions_pi_session

ROW_ID = outside_hook_core.row_id  # taken before any test spies it: the env's own lookups stay out of its calls
EXTENSION_SEEN = '2026-10-06T19:00:00Z'
PI_STARTED = '2026-10-06T19:00:00.000Z'  # a Pi header's timestamp (new Date().toISOString())
PI_ID = re.compile('[A-Za-z0-9](?:[A-Za-z0-9._-]{0,126}[A-Za-z0-9])?')  # Pi's assertValidSessionId, length capped
PI_MARK = 'ab' * 32  # the extension's env mark in every Pi env here (spec D5): pi_env's state keeps its digest


def ag_env(chat: str) -> dict[str, str]:
    return {'ANTIGRAVITY_CONVERSATION_ID': chat}


def pi_session_file(chat: str) -> Path:
    """Where Pi keeps session `chat`'s file: `<timestamp, ':' and '.' as '-'>_<session id>.jsonl` (Pi's
    SessionManager naming), under conftest's temp folder. Pi writes it only once the session holds a message. An id
    Pi never makes (a forged env's): a hashed name, never the id as given."""
    part = chat if PI_ID.fullmatch(chat) else hashlib.sha256(chat.encode('utf-8', 'surrogatepass')).hexdigest()[:16]
    name = PI_STARTED.replace(':', '-').replace('.', '-') + f'_{part}.jsonl'
    return Path(os.environ['SINTER_PI_STATE']).parent / 'pi-sessions' / name


def pi_env(chat: str, cwd: Path | None = None, extension_seen: bool = True) -> dict[str, str]:
    """A Pi bash shell's env for session `chat` started in `cwd` (default: here): a tool's shell runs after the first
    message, so Pi has written its session file (header line). Session file and state file written only when absent
    (a verb's later writes stay). The hook's tests call the hook without it: Pi writes the file lazily."""
    state_root = Path(os.environ['SINTER_PI_STATE'])  # conftest: <tmp_path>/pi-state
    started = os.path.realpath(Path.cwd() if cwd is None else cwd)
    file = pi_session_file(chat)
    if not file.exists():
        file.parent.mkdir(parents=True, exist_ok=True)
        header = {'type': 'session', 'version': 3, 'id': chat, 'timestamp': PI_STARTED, 'cwd': started}
        file.write_text(json.dumps(header) + '\n', encoding='utf-8')
    state = outside_hook_core.state_file(state_root, ROW_ID(chat, 'pi-'))
    if not state.exists():
        state.parent.mkdir(parents=True, exist_ok=True)
        data = {'project': started}
        if extension_seen:
            mark = outside_hook_core.mark_digest(PI_MARK)
            data.update(extensionSeenAt=EXTENSION_SEEN, extensionMark=mark,
                        selectionOwner={'mark': mark, 'generation': 'ef' * 16})
        state.write_text(json.dumps(data), encoding='utf-8')
    return {'PI_CODING_AGENT': 'true', 'PI_SESSION_ID': chat, 'PI_SESSION_FILE': str(file),
            outside_hook_core.PI_MARK_ENV: PI_MARK, outside_hook_core.PI_PID_ENV: str(os.getpid())}


def live_pi_owner(path):
    """Pacing tests run the extension and its shell in this test process. No unrelated PID is inspected."""
    data = json.loads(path.read_text(encoding='utf-8'))
    if 'processes' not in data and data.get('selectionOwner', {}).get('generation') == 'ef' * 16:
        pid = os.getpid()
        data['processes'] = [{'pid': pid, 'start': outside_hook_process.process_creation_time(pid),
                              'view': outside_hook_process.pid_view()}]
        assert outside_hook_core.write_atomic(path, data)


def go_env(env, now):
    """Model a new Pi shell on a joined fixture. AG callers and unbound sessions have no Pi observation."""
    chat = env.get('PI_SESSION_ID')
    if not chat:
        return env
    path = outside_hook_core.state_file(Path(os.environ['SINTER_PI_STATE']), ROW_ID(chat, 'pi-'))
    data = json.loads(path.read_text(encoding='utf-8'))
    if not data.get('bound'):
        return env
    # Older pacing fixtures have no transcript. Their fake shell uses an ordinary uncapped model.
    from pi import pi_session_hook
    live_pi_owner(path)
    revision = pi_session_hook._selection(chat, env['PI_SESSION_FILE'], data.get('model', 'anthropic/example'),
                                         {**env, 'SINTER_PI_STATE': os.environ['SINTER_PI_STATE']}, now)
    if 'endedAt' in data or 'successor' in data:
        assert not revision  # a previously retired instance can still ask about a job it already started
        return env
    assert revision
    return {**env, 'SINTER_PI_SELECTION': revision}


def fake_tree(project: Path, role: str, made: list[str] | None = None) -> Path:
    """make_tree without git: the path a real one returns, nothing made."""
    return project / '.claude' / 'worktrees' / f'pi-{role}'


@dataclasses.dataclass(frozen=True)
class Case:
    harness: sessions_outside.Harness
    prefix_seam: tuple[object, str]  # (module, attribute): the prefix file every verb reads at call time
    board_key: str  # board --json's list of the harness's rows
    row_prefix: str  # a row id's start, literal
    make_env: Callable[[str], dict[str, str]]
    no_coordinator: str  # what a project without a coordinator answers
    install_hint: str  # what the no-prefix line tells the user to run
    paste_follow: str  # a word the paste-once text names after the join line
    outside_verbs: str  # the gate's refusal of a Claude-only verb from the harness's session
    touched: tuple[str, ...] = ()  # tmp_path folders a verb may change besides the project (Pi: state, session files)
    under_claude: str | None = None  # a verb from the harness's shell with Claude Code markers too; None: texts.only

    @property
    def texts(self) -> sessions_outside.Texts:
        return self.harness.texts

    @property
    def verb(self) -> str:
        return self.harness.verb

    def row(self, chat: str) -> str:
        return sessions_outside.row_id(chat, self.harness)

    def name(self, role: str) -> str:
        return self.harness.name_prefix + role

    def argv(self, *argv: str) -> list[str]:
        return [*self.harness.verb.split(), *argv]

    def env(self, chat: str) -> dict[str, str]:
        return self.make_env(chat)

    def use_prefix(self, monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
        monkeypatch.setattr(*self.prefix_seam, path)

    def prefix_file(self) -> Path:
        return getattr(*self.prefix_seam)


AG_CASE = Case(sessions_outside.AG, (sessions_ag, 'PREFIX_FILE'), 'antigravity', 'ag-', ag_env,
               sessions_external.NO_COORDINATOR, 'plugin', 'sinter-inbox', sessions_directory.OUTSIDE_VERBS)
PI_CASE = Case(sessions_outside.PI, (sessions_pi_session, 'PREFIX_FILE'), 'piSessions', 'pi-', pi_env,
               sessions_pi_caller.PI_NO_COORDINATOR, 'sinter.py install', 'briefing', sessions_pi_caller.PI_ONLY,
               ('pi-state', 'pi-sessions'), sessions_pi_caller.PI_BOTH_MARKERS)  # Pi's gate answers first
CASES = (AG_CASE, PI_CASE)


@pytest.fixture(params=CASES, ids=[case.harness.key for case in CASES])
def harness(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Case:
    case: Case = request.param
    if case.harness.own_tree:
        monkeypatch.setattr(sessions_pi_session, 'make_tree', fake_tree)
    return case
