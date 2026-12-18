"""Every harness list in the code pinned to `SK/harnesses.json` (j530 spec D4, test T6); the ratchet on hard-coded
harness comparisons; truth cases. Each pin is a plain check function: the drift test patches one table cell and expects
its AssertionError, the rename test deletes the pinned object and expects an AttributeError (no skip, no default).
Process rows are fabricated here: no real process list, home or database outside the test's temp folder."""
from __future__ import annotations

import argparse
import ast
import contextlib
import importlib.util
import io
import json
import re
import warnings
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest

import harness_table
import outside_hook_core
import role_identity
import sessions
import sessions_directory
import sessions_open
import sessions_outside_rows
import sessions_placement
import sessions_process_chain
import sessions_restore
import sessions_role
import sessions_strays
import sessions_wake_file
from helpers import NOW, SID_A, project
from sessions_base import Refusal
from test_restore import Calls, gone, put_list, restore, set_mode

SKILL = Path(harness_table.__file__).resolve().parent
REPO = SKILL.parents[2]
PIN_FILE = Path(__file__).with_name('harness_comparisons.json')
RATCHET_SKIPS = ('harness_table.py', 'sessions_harness_verb.py')  # the table's own reader and verb
WORKSPACE_TOOLS = REPO / 'mods' / 'sinter-extension' / 'workspace' / 'tools.py'
RUNTIME = REPO / 'mods' / 'sinter-extension' / 'workspaceRuntime.ts'
ZED = REPO / 'scripts' / 'sinter_zed.py'
SETTINGS = REPO / 'settings' / 'shared.json'
UNKNOWN = 'nonharness'  # a process and harness name no table row holds
ANY = '*'  # the harness part of a message when the code holds an entry no table row has
CLAUDE = 'claude'  # settings/shared.json is Claude Code's settings; restore resumes Claude Code
PROCESS_CHAIN_GAP = frozenset({'codex'})  # _marker does not see Codex (spec F2, stated gap): recorded, no code edit
PREFIXED_ID = 'a1b2c3d4'  # a harness id after a row prefix
# Claude Code's hook events -> Sinter's hook names (harness_table.HOOK_NAMES); None: no Sinter name
CLAUDE_EVENTS = {'SessionStart': 'session_start', 'SessionEnd': 'session_end', 'UserPromptSubmit': 'turn_start',
                 'Stop': 'turn_end', 'PreToolUse': 'tool_call', 'PostToolUse': 'tool_call',
                 'PermissionRequest': 'permission_request', 'PreCompact': 'compact', 'PreModelSwitch': None}
CLAUDE_MATCHED = {('SessionStart', 'compact'): 'compact'}  # (event, matcher) -> Sinter's name
PI = 'pi'
PI_EXTENSION = (SKILL / 'pi' / 'sinter-session' / 'board.ts', SKILL / 'pi' / 'sinter-session' / 'index.ts')
PI_LISTENER = re.compile('^ *pi[.]on[(]"([a-z_]+)"', re.MULTILINE)
# the Pi extension's events -> Sinter's hook names; None: no Sinter name
PI_EVENTS = {'session_start': 'session_start', 'session_shutdown': 'session_end', 'before_agent_start': 'turn_start',
             'input': 'turn_start', 'turn_end': 'turn_end', 'agent_settled': 'turn_end', 'tool_call': 'tool_call',
             'session_compact': 'compact', 'tool_result': None, 'user_bash': None, 'model_select': None}
ANTIGRAVITY = 'antigravity'
AG_HOOKS = REPO / 'harness' / 'antigravity' / 'hooks.json'
AG_EVENTS = {'PreInvocation': 'turn_start', 'Stop': 'turn_end', 'PreToolUse': 'tool_call'}  # hooks.json event -> name
PLACEMENT_PROJECT = 'git:' + 'a' * 40
PLACEMENT_TREE = 'C:/build/project'
PLACEMENT_REFUSALS = ('Unknown harness', 'Harness and conversation disagree')
NAMES_LINE = re.compile("^const names = [{]([^}]*)[}] as const$", re.MULTILINE)
NAME_PAIR = re.compile("([A-Za-z_]+): '([^']*)'")
RESUME_LINE = 'data.resume.every('
RESUME_EXCLUDED = re.compile("k !== '([^']*)'")


def disagree(harness: str, key: str, where: str) -> str:
    return f'harnesses.json {harness}.{key} and {where} disagree: update the one that is wrong.'


def moved(where: str) -> str:
    return f'{where} not found: the source moved; update the parse in this pin.'


def harnesses() -> Mapping[str, harness_table.Harness]:
    return harness_table.load().harnesses


# -- by import of a constant ------------------------------------------------------------------------------------------

def check_outside_rows_prefix() -> None:
    """sessions_outside_rows.HARNESS_PREFIX: row prefix -> harness, each non-empty row_prefix."""
    where = 'sessions_outside_rows.py:HARNESS_PREFIX'
    code = dict(sessions_outside_rows.HARNESS_PREFIX)
    for name, harness in harnesses().items():
        if harness.row_prefix:
            assert code.pop(harness.row_prefix, None) == name, disagree(name, 'row_prefix', where)
    assert not code, disagree(ANY, 'row_prefix', where)


def check_core_row_prefixes() -> None:
    """outside_hook_core.ROW_PREFIXES: every non-empty row_prefix, once."""
    where = 'outside_hook_core.py:ROW_PREFIXES'
    code = list(outside_hook_core.ROW_PREFIXES)
    for name, harness in harnesses().items():
        if harness.row_prefix:
            assert harness.row_prefix in code, disagree(name, 'row_prefix', where)
            code.remove(harness.row_prefix)
    assert not code, disagree(ANY, 'row_prefix', where)


def check_open_harnesses() -> None:
    """sessions_open.HARNESSES (what `open` starts): each a harness whose membership is `session`."""
    where = 'sessions_open.py:HARNESSES'
    table = harnesses()
    for name in sessions_open.HARNESSES:
        assert name in table and table[name].membership == 'session', disagree(name, 'membership', where)


def check_identity_harnesses() -> None:
    """role_identity.HARNESSES: the table's names (referenced by no code, spec F1)."""
    where = 'role_identity.py:HARNESSES'
    code = list(role_identity.HARNESSES)
    for name in harnesses():
        assert name in code, disagree(name, 'name', where)
        code.remove(name)
    assert not code, disagree(ANY, 'name', where)


def workspace_tools():
    """The extension's workspace/tools.py, loaded from its file (stdlib imports only; not on the import path)."""
    spec = importlib.util.spec_from_file_location('harness_pin_workspace_tools', WORKSPACE_TOOLS)
    assert spec is not None and spec.loader is not None, moved('workspace/tools.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_workspace_pickers() -> None:
    """workspace/tools.py _PICKERS: picker command -> the picker's argument, each harness with a picker."""
    where = 'workspace/tools.py:_PICKERS'
    code = dict(workspace_tools()._PICKERS)
    for name, harness in harnesses().items():
        picker = harness.resume.picker
        if picker is not None:
            assert [code.pop(picker[0], None)] == list(picker[1:]), disagree(name, 'resume.picker', where)
    assert not code, disagree(ANY, 'resume.picker', where)


def check_workspace_tools() -> None:
    """workspace/tools.py _TOOLS: every process name, once."""
    where = 'workspace/tools.py:_TOOLS'
    code = list(workspace_tools()._TOOLS)
    for name, harness in harnesses().items():
        for process in harness.process_names:
            assert process in code, disagree(name, 'process_names', where)
            code.remove(process)
    assert not code, disagree(ANY, 'process_names', where)


# -- by calling the function with fabricated process rows --------------------------------------------------------------

def check_identity_marker() -> None:
    """role_identity.marker(Proc): each process name -> its harness's name; an unknown name -> None."""
    where = 'role_identity.py:marker'
    for name, harness in harnesses().items():
        for process in harness.process_names:
            assert role_identity.marker(role_identity.Proc(2, 1, process, 1, '')) == name, \
                disagree(name, 'process_names', where)
    assert role_identity.marker(role_identity.Proc(2, 1, UNKNOWN, 1, '')) is None, disagree(ANY, 'process_names', where)


def check_process_chain_marker() -> None:
    """sessions_process_chain._marker(name, pid, arguments): each process name -> itself, Codex None (the gap)."""
    where = 'sessions_process_chain.py:_marker'
    for name, harness in harnesses().items():
        for process in harness.process_names:
            expected = None if name in PROCESS_CHAIN_GAP else process
            assert sessions_process_chain._marker(process, 2, None) == expected, disagree(name, 'process_names', where)
    assert sessions_process_chain._marker(UNKNOWN, 2, None) is None, disagree(ANY, 'process_names', where)


def strays_rows(process: str) -> list[sessions_strays.Process]:
    """`process` above the caller (pid 2), the parent older than its child."""
    return [sessions_strays.Process(1, 0, process, 100.0, None, process),
            sessions_strays.Process(2, 1, 'python.exe', 1.0, None, 'python.exe sessions.py')]


def check_strays_markers() -> None:
    """sessions_strays.harness_markers(pid, rows): each process name above the caller -> {that name}."""
    where = 'sessions_strays.py:harness_markers'
    for name, harness in harnesses().items():
        for process in harness.process_names:
            assert sessions_strays.harness_markers(2, strays_rows(process)) == {process}, \
                disagree(name, 'process_names', where)
    assert sessions_strays.harness_markers(2, strays_rows(UNKNOWN)) == set(), disagree(ANY, 'process_names', where)


def terminal_only_refuses(process: str) -> bool:
    try:
        sessions_directory._terminal_only({}, lambda: strays_rows(process), 2)
    except Refusal:
        return True
    return False


def check_terminal_only() -> None:
    """sessions_directory._terminal_only (its set literal, and `agy` by antigravity_decision): any harness process
    above the caller refuses a terminal-only verb; an unknown process does not."""
    where = 'sessions_directory.py:_terminal_only'
    for name, harness in harnesses().items():
        for process in harness.process_names:
            assert terminal_only_refuses(process), disagree(name, 'process_names', where)
    assert not terminal_only_refuses(UNKNOWN), disagree(ANY, 'process_names', where)


# -- by calling its function -------------------------------------------------------------------------------------------

def placement_fits(harness: str, conversation: str) -> bool:
    """sessions_placement.preview on a binding that passes every other test."""
    binding = sessions_placement.Binding(PLACEMENT_PROJECT, 7, 7, conversation, harness, 'host', PLACEMENT_TREE, 1)
    local = sessions_placement.Local(PLACEMENT_PROJECT, PLACEMENT_TREE, 'host', 7, binding,
                                     {'os': 'windows', 'gpu': False, 'tools': []}, 1)
    job = {'id': 42, 'owner': 7, 'owner_id': conversation, 'closed_at': None, 'set_aside': None,
           'project_id': PLACEMENT_PROJECT, 'logical_id': 7, 'generation': 1, 'requires': {'os': 'windows'}}
    result = sessions_placement.preview(local, job)
    assert result.fits or result.reason in PLACEMENT_REFUSALS, f'placement fixture out of date: {result.reason}'
    return result.fits


def check_placement_prefix() -> None:
    """sessions_placement.preview's prefix per harness (a dict local to it) == row_prefix or ''."""
    where = 'sessions_placement.py:preview'
    table = harnesses()
    owners = {harness.row_prefix: name for name, harness in table.items() if harness.row_prefix}
    for name, harness in table.items():
        own = harness.row_prefix or ''
        for prefix in sorted({''} | set(owners)):
            fits = placement_fits(name, prefix + PREFIXED_ID)
            # code taking another harness's prefix as this one's: name the cell that holds that prefix
            blamed = owners[prefix] if fits and prefix != own and prefix in owners else name
            assert fits == (prefix == own), disagree(blamed, 'row_prefix', where)
    assert not placement_fits(UNKNOWN, PREFIXED_ID), disagree(ANY, 'row_prefix', where)


def join_accepts(harness: str) -> bool:
    """`role join <role> --harness <harness>` passes the verb's argument parser."""
    parser = argparse.ArgumentParser(prog='sessions.py')
    sessions_role.add_role_parser(parser.add_subparsers(dest='command'))
    role = next(iter(sessions_role.ROLE_POWERS))
    with contextlib.redirect_stderr(io.StringIO()):
        try:
            parser.parse_args(['role', 'join', role, '--harness', harness])
        except SystemExit:
            return False
    return True


def check_role_write() -> None:
    """Role member writes (spec D3, D5): each table name passes _checked_harness, an unknown one gets its refusal;
    membership `owner-join` = `role join --harness` choices; `extension-join` = refused as EXTENSION_JOIN_ONLY and
    `later` as LATER_JOIN by _join_refusal."""
    table = harnesses()
    for name in table:
        try:
            sessions_role._checked_harness(name)
        except Refusal:
            raise AssertionError(disagree(name, 'name', 'sessions_role.py:_checked_harness')) from None
    try:
        sessions_role._checked_harness(UNKNOWN)
    except Refusal as refusal:
        expected = sessions_role.UNKNOWN_HARNESS.format(name=UNKNOWN, names=', '.join(table))
        assert str(refusal) == expected, disagree(ANY, 'name', 'sessions_role.py:_checked_harness')
    else:
        raise AssertionError(disagree(ANY, 'name', 'sessions_role.py:_checked_harness'))
    for name, harness in table.items():
        assert join_accepts(name) == (harness.membership == 'owner-join'), \
            disagree(name, 'membership', 'sessions_role.py:add_role_parser join --harness')
        caller = role_identity.Caller(name, 'env', (1,), True)
        refusal = sessions_role._join_refusal(caller, None)
        assert (refusal == sessions_role.LATER_JOIN) == (harness.membership == 'later'), \
            disagree(name, 'membership', 'sessions_role.py:_join_refusal')
        assert (refusal == sessions_role.EXTENSION_JOIN_ONLY) == (harness.membership == 'extension-join'), \
            disagree(name, 'membership', 'sessions_role.py:_join_refusal')


# -- by parsing source -------------------------------------------------------------------------------------------------

def check_runtime_names() -> None:
    """workspaceRuntime.ts `names` (tool -> label): every process name with its harness's label; `resume` excludes
    exactly the tools of harnesses with no picker."""
    where = 'workspaceRuntime.ts:names'
    text = RUNTIME.read_text(encoding='utf-8')
    found = NAMES_LINE.search(text)
    assert found is not None, moved(where)
    code = dict(NAME_PAIR.findall(found.group(1)))
    for name, harness in harnesses().items():
        for process in harness.process_names:
            assert process in code, disagree(name, 'process_names', where)
            assert code.pop(process) == harness.label, disagree(name, 'label', where)
    assert not code, disagree(ANY, 'process_names', where)
    resume_where = 'workspaceRuntime.ts:parse data.resume'
    lines = [line for line in text.splitlines() if RESUME_LINE in line]
    assert len(lines) == 1, moved(resume_where)
    excluded = set(RESUME_EXCLUDED.findall(lines[0]))
    for name, harness in harnesses().items():
        for process in harness.process_names:
            assert (process not in excluded) == (harness.resume.picker is not None), \
                disagree(name, 'resume.picker', resume_where)


def zed_tasks() -> tuple[tuple[str, str], ...]:
    for node in ast.parse(ZED.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == '_TASKS'
                                                for target in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(moved('sinter_zed.py:_TASKS'))


def check_zed_tasks() -> None:
    """scripts/sinter_zed.py _TASKS: `launch <tool>` per process name ('New <label>'); `launch <tool> --resume` per
    harness with a picker ('Resume <label>')."""
    where = 'sinter_zed.py:_TASKS'
    new: dict[str, str] = {}
    resume: dict[str, str] = {}
    for title, command in zed_tasks():
        words = command.split()
        if words[:1] == ['launch'] and len(words) == 2:
            new[words[1]] = title
        elif words[:1] == ['launch'] and words[2:] == ['--resume']:
            resume[words[1]] = title
    for name, harness in harnesses().items():
        for process in harness.process_names:
            assert process in new, disagree(name, 'process_names', where)
            assert new.pop(process) == f'New {harness.label}', disagree(name, 'label', where)
        picker = harness.resume.picker
        if picker is not None:
            assert picker[0] in resume, disagree(name, 'resume.picker', where)
            assert resume.pop(picker[0]) == f'Resume {harness.label}', disagree(name, 'label', where)
    assert not new, disagree(ANY, 'process_names', where)
    assert not resume, disagree(ANY, 'resume.picker', where)


# -- truth cases: one per capability (spec D4 last bullet) ---------------------------------------------------------

def check_wake_file(folder: Path) -> None:
    """write_wake (folder given: writes stay in it) makes a wake file for, and only for, harnesses with wake `file`."""
    where = 'sessions_wake_file.py:write_wake'
    for name, harness in harnesses().items():
        row = harness.row_prefix + PREFIXED_ID if harness.row_prefix else SID_A
        if outside_hook_core.ROW_ID.fullmatch(row):
            state = outside_hook_core.state_file(folder, row)
            state.parent.mkdir(parents=True, exist_ok=True)
            state.write_text('{}', encoding='utf-8')
        made = sessions_wake_file.write_wake({}, row, NOW, folder=folder)
        assert made == (harness.wake == 'file'), disagree(name, 'wake', where)


def check_state_files() -> None:
    """status `state-file` = the harnesses sessions_outside_rows reads a state folder for: BUSY_STALE_S keys and
    HARNESS_PREFIX values (not state_folder, which answers Pi's folder for any name)."""
    table = harnesses()
    for source, code in (('BUSY_STALE_S', set(sessions_outside_rows.BUSY_STALE_S)),
                         ('HARNESS_PREFIX', set(sessions_outside_rows.HARNESS_PREFIX.values()))):
        where = f'sessions_outside_rows.py:{source}'
        for name, harness in table.items():
            assert (name in code) == (harness.status == 'state-file'), disagree(name, 'status', where)
        assert code <= set(table), disagree(ANY, 'status', where)


def settings_hooks() -> dict:
    return json.loads(SETTINGS.read_text(encoding='utf-8'))['hooks']


def check_permission_request() -> None:
    """approvals `live-deny` = Claude Code, and only while settings/shared.json registers a PermissionRequest hook."""
    where = 'settings/shared.json:hooks.PermissionRequest'
    registered = 'PermissionRequest' in settings_hooks()
    for name, harness in harnesses().items():
        assert (harness.approvals == 'live-deny') == (registered and name == CLAUDE), disagree(name, 'approvals', where)


def check_claude_hooks() -> None:
    """Claude Code's hooks = the events settings/shared.json registers, by CLAUDE_EVENTS and CLAUDE_MATCHED."""
    found: set[str] = set()
    for event, entries in settings_hooks().items():
        assert event in CLAUDE_EVENTS, f'settings/shared.json registers {event}: add it to CLAUDE_EVENTS in this test.'
        if CLAUDE_EVENTS[event] is not None:
            found.add(CLAUDE_EVENTS[event])
        found.update(CLAUDE_MATCHED[(event, entry.get('matcher'))] for entry in entries
                     if (event, entry.get('matcher')) in CLAUDE_MATCHED)
    assert set(harness_table.get(CLAUDE).hooks) == found, disagree(CLAUDE, 'hooks', 'settings/shared.json:hooks')


def check_pi_hooks() -> None:
    """Pi's hooks = the events the Sinter Pi extension listens to (`pi.on("<event>"` in PI_EXTENSION), by PI_EVENTS."""
    where = 'pi/sinter-session board.ts, index.ts:pi.on'
    events = [event for path in PI_EXTENSION for event in PI_LISTENER.findall(path.read_text(encoding='utf-8'))]
    assert events, moved(where)
    found: set[str] = set()
    for event in events:
        assert event in PI_EVENTS, f'the Pi extension listens to {event}: add it to PI_EVENTS in this test.'
        if PI_EVENTS[event] is not None:
            found.add(PI_EVENTS[event])
    assert set(harness_table.get(PI).hooks) == found, disagree(PI, 'hooks', where)


def check_antigravity_hooks() -> None:
    """Antigravity's hooks = the events harness/antigravity/hooks.json registers in any of its groups, by AG_EVENTS."""
    where = 'harness/antigravity/hooks.json'
    groups = json.loads(AG_HOOKS.read_text(encoding='utf-8'))
    events = {event for group in groups.values() if isinstance(group, dict) for event in group if event != 'enabled'}
    assert events, moved(where)
    for event in events:
        assert event in AG_EVENTS, f'{where} registers {event}: add it to AG_EVENTS in this test.'
    found = {AG_EVENTS[event] for event in events}
    assert set(harness_table.get(ANTIGRAVITY).hooks) == found, disagree(ANTIGRAVITY, 'hooks', where)


def check_restore_resume(started: list[list[str]]) -> None:
    """Claude's resume.argv for an id = the command restore starts for that session (`started`, recorded)."""
    assert started == [harness_table.resume_argv(CLAUDE, SID_A)], \
        disagree(CLAUDE, 'resume.argv', 'sessions_restore.py:run_restore')


@pytest.fixture
def restore_started(tmp_path, monkeypatch):
    """What restore starts for one listed session when the extension has no open link (a console, Windows): the
    resumer is a recorder (test_restore's Calls), nothing runs."""
    folder = project(tmp_path)
    monkeypatch.setattr(sessions_restore, '_is_windows', lambda: True)
    set_mode(folder, 'autonomous')
    put_list(folder, [{'id': SID_A, 'name': 'guns', 'coordinator': False}])
    calls = Calls()
    assert restore(tmp_path, calls, routes=gone()) == 0
    return [entry[1] for entry in calls.seen if entry[0] == 'resume']


# -- the pins, each held today ----------------------------------------------------------------------------------------

def test_outside_rows_prefix():
    check_outside_rows_prefix()


def test_core_row_prefixes():
    check_core_row_prefixes()


def test_open_harnesses():
    check_open_harnesses()


def test_identity_harnesses():
    check_identity_harnesses()


def test_workspace_pickers():
    check_workspace_pickers()


def test_workspace_tools():
    check_workspace_tools()


def test_identity_marker():
    check_identity_marker()


def test_process_chain_marker():
    check_process_chain_marker()


def test_strays_markers():
    check_strays_markers()


def test_terminal_only():
    check_terminal_only()


def test_placement_prefix():
    check_placement_prefix()


def test_role_write():
    check_role_write()


def test_runtime_names():
    check_runtime_names()


def test_zed_tasks():
    check_zed_tasks()


def test_wake_file(tmp_path):
    check_wake_file(tmp_path / 'pi-state-truth')


def test_state_files():
    check_state_files()


def test_permission_request():
    check_permission_request()


def test_claude_hooks():
    check_claude_hooks()


def test_pi_hooks():
    check_pi_hooks()


def test_antigravity_hooks():
    check_antigravity_hooks()


def test_restore_resume(restore_started):
    check_restore_resume(restore_started)


# -- each pin fails on drift --------------------------------------------------------------------------------------------

Drift = tuple[Callable[[dict], None], str]  # (change the table data, the cell the failure must name)


def cell(harness: str, key: str, value: object) -> Drift:
    """Change one cell: `key` dotted below the harness's entry (resume.argv)."""
    def change(data: dict) -> None:
        entry = data['harnesses'][harness]
        *parents, last = key.split('.')
        for parent in parents:
            entry = entry[parent]
        entry[last] = value
    return change, f'{harness}.{key}'


def rename(harness: str, new_name: str) -> Drift:
    def change(data: dict) -> None:
        data['harnesses'] = {new_name if name == harness else name: entry for name, entry in data['harnesses'].items()}
    return change, f'{new_name}.name'


CLAUDE_HOOKS_BUT_COMPACT = ['session_start', 'session_end', 'turn_end', 'tool_call', 'permission_request']
PI_HOOKS_BUT_COMPACT = ['session_start', 'session_end', 'turn_start', 'turn_end', 'tool_call']
PINS: dict[str, tuple[Callable[[pytest.FixtureRequest], None], Drift]] = {
    'outside_rows_prefix': (lambda request: check_outside_rows_prefix(), cell('pi', 'row_prefix', 'px-')),
    'core_row_prefixes': (lambda request: check_core_row_prefixes(), cell('antigravity', 'row_prefix', 'ax-')),
    'open_harnesses': (lambda request: check_open_harnesses(), cell('claude', 'membership', 'owner-join')),
    'identity_harnesses': (lambda request: check_identity_harnesses(), rename('codex', 'codex-cli')),
    'workspace_pickers': (lambda request: check_workspace_pickers(),
                          cell('codex', 'resume.picker', ['codex', '--resume'])),
    'workspace_tools': (lambda request: check_workspace_tools(), cell('antigravity', 'process_names', ['agy-cli'])),
    'identity_marker': (lambda request: check_identity_marker(), cell('antigravity', 'process_names', ['agy-cli'])),
    'process_chain_marker': (lambda request: check_process_chain_marker(),
                             cell('claude', 'process_names', ['claude-cli'])),
    'strays_markers': (lambda request: check_strays_markers(), cell('codex', 'process_names', ['codex-cli'])),
    'terminal_only': (lambda request: check_terminal_only(), cell('pi', 'process_names', ['pi-agent'])),
    'placement_prefix': (lambda request: check_placement_prefix(), cell('pi', 'row_prefix', None)),
    'placement_prefix_owner': (lambda request: check_placement_prefix(), cell('codex', 'row_prefix', 'cx-')),
    'role_write': (lambda request: check_role_write(), cell('codex', 'membership', 'later')),
    'runtime_names': (lambda request: check_runtime_names(), cell('pi', 'process_names', ['pi-agent'])),
    'zed_tasks': (lambda request: check_zed_tasks(), cell('antigravity', 'resume.picker', ['agy', '--resume'])),
    'wake_file': (lambda request: check_wake_file(request.getfixturevalue('tmp_path') / 'pi-state-truth'),
                  cell('antigravity', 'wake', 'file')),
    'state_files': (lambda request: check_state_files(), cell('codex', 'status', 'state-file')),
    'permission_request': (lambda request: check_permission_request(), cell('pi', 'approvals', 'live-deny')),
    'claude_hooks': (lambda request: check_claude_hooks(), cell('claude', 'hooks', CLAUDE_HOOKS_BUT_COMPACT)),
    'pi_hooks': (lambda request: check_pi_hooks(), cell('pi', 'hooks', PI_HOOKS_BUT_COMPACT)),
    'antigravity_hooks': (lambda request: check_antigravity_hooks(), cell('antigravity', 'hooks', ['turn_start'])),
    # restore_resume has no drift case: restore's argv comes from the table (j531 D4), so a changed cell moves both
}


@pytest.mark.parametrize('name', list(PINS))
def test_each_pin_fails_on_drift(name, request, monkeypatch, tmp_path):
    run, (change, changed) = PINS[name]
    data = json.loads(harness_table.TABLE_FILE.read_text(encoding='utf-8'))
    change(data)
    path = tmp_path / 'harnesses-drift.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    monkeypatch.setattr(harness_table, 'TABLE_FILE', path)
    harness_table.load()  # the changed table still validates: the pin, not the reader, catches the drift
    with pytest.raises(AssertionError) as failed:
        run(request)
    message = str(failed.value).splitlines()[0]  # pytest appends its own explanation below
    assert message.startswith(f'harnesses.json {changed} and ')
    assert message.endswith(' disagree: update the one that is wrong.')


RENAMES = [  # (module, pinned object, pin): the object gone -> the pin errors
    (sessions_outside_rows, 'HARNESS_PREFIX', 'outside_rows_prefix'),
    (outside_hook_core, 'ROW_PREFIXES', 'core_row_prefixes'),
    (sessions_open, 'HARNESSES', 'open_harnesses'),
    (role_identity, 'HARNESSES', 'identity_harnesses'),
    (role_identity, 'marker', 'identity_marker'),
    (sessions_process_chain, '_marker', 'process_chain_marker'),
    (sessions_strays, 'harness_markers', 'strays_markers'),
    (sessions_directory, '_terminal_only', 'terminal_only'),
    (sessions_placement, 'preview', 'placement_prefix'),
    (sessions_role, '_checked_harness', 'role_write'),
    (sessions_role, '_join_refusal', 'role_write'),
    (sessions_wake_file, 'write_wake', 'wake_file'),
    (sessions_outside_rows, 'BUSY_STALE_S', 'state_files'),
]


@pytest.mark.parametrize('module, attribute, name', RENAMES,
                         ids=[f'{module.__name__}.{attribute}' for module, attribute, _ in RENAMES])
def test_a_renamed_pinned_function_errors(module, attribute, name, request, monkeypatch):
    monkeypatch.delattr(module, attribute)
    with pytest.raises(AttributeError):
        PINS[name][0](request)


def test_a_renamed_run_restore_errors(request, monkeypatch):
    """restore_started reaches sessions_restore.run_restore through sessions (its import, then its __getattr__)."""
    monkeypatch.delattr(sessions, 'run_restore')
    monkeypatch.delattr(sessions_restore, 'run_restore')
    with pytest.raises(AttributeError):
        check_restore_resume(request.getfixturevalue('restore_started'))


@pytest.mark.parametrize('attribute, name', [('_PICKERS', 'workspace_pickers'), ('_TOOLS', 'workspace_tools')])
def test_a_renamed_workspace_tools_name_errors(attribute, name, request, monkeypatch):
    """workspace/tools.py is loaded from its file per call: one loaded copy, the name deleted, stands in."""
    loaded = workspace_tools()
    monkeypatch.delattr(loaded, attribute)
    monkeypatch.setitem(globals(), 'workspace_tools', lambda: loaded)
    with pytest.raises(AttributeError):
        PINS[name][0](request)


def without_lines(text: str, marker: str) -> str:
    return chr(10).join(line for line in text.splitlines() if marker not in line)


MOVES = {  # (pinned source global, its text with the parsed line gone, pin, what the message names)
    'runtime_names': ('RUNTIME', lambda text: NAMES_LINE.sub('', text), 'runtime_names', 'workspaceRuntime.ts:names'),
    'runtime_resume': ('RUNTIME', lambda text: without_lines(text, RESUME_LINE), 'runtime_names',
                       'workspaceRuntime.ts:parse data.resume'),
    'zed_tasks': ('ZED', lambda text: text.replace(chr(10) + '_TASKS = ', chr(10) + '_TASK_LIST = '), 'zed_tasks',
                  'sinter_zed.py:_TASKS'),
}


@pytest.mark.parametrize('case', list(MOVES))
def test_a_moved_source_line_says_so(case, request, monkeypatch, tmp_path):
    source, remove, name, where = MOVES[case]
    text = globals()[source].read_text(encoding='utf-8')
    changed = remove(text)
    assert changed != text, f'{case}: the parsed line is not in the source'
    path = tmp_path / globals()[source].name
    path.write_text(changed, encoding='utf-8')
    monkeypatch.setitem(globals(), source, path)
    with pytest.raises(AssertionError) as failed:
        PINS[name][0](request)
    assert str(failed.value).splitlines()[0] == moved(where)


# -- ratchet: no new hard-coded harness comparison in SK/*.py --------------------------------------------------------

def harness_strings() -> frozenset[str]:
    """Table names, non-empty row prefixes, process names: what a hard-coded harness comparison holds."""
    found: set[str] = set()
    for name, harness in harnesses().items():
        found.add(name)
        found.update(harness.process_names)
        if harness.row_prefix:
            found.add(harness.row_prefix)
    return frozenset(found)


def holds_harness_string(node: ast.expr, strings: frozenset[str]) -> bool:
    """A string constant in `strings`, or a tuple, set or list literal holding one."""
    items = node.elts if isinstance(node, (ast.Tuple, ast.Set, ast.List)) else [node]
    return any(isinstance(item, ast.Constant) and isinstance(item.value, str) and item.value in strings
               for item in items)


def count_harness_comparisons(path: Path) -> int:
    """`Compare` nodes where one operand holds a harness string and another is a Name or Attribute."""
    strings = harness_strings()
    count = 0
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'), filename=str(path))):
        if not isinstance(node, ast.Compare):
            continue
        operands = [node.left, *node.comparators]
        if any(holds_harness_string(operand, strings)
               and any(isinstance(other, (ast.Name, ast.Attribute)) for other in operands if other is not operand)
               for operand in operands):
            count += 1
    return count


def check_comparison_ratchet(folder: Path, pinned: Mapping[str, int]) -> list[str]:
    """Each folder/*.py (RATCHET_SKIPS aside) at or under its pinned count (absent = 0): a rise -> AssertionError;
    returns a line per fall, to lower the pin file by hand."""
    counts = {path.name: count_harness_comparisons(path) for path in sorted(folder.glob('*.py'))
              if path.name not in RATCHET_SKIPS}
    rises = [f'{name}: {count} harness comparisons, pinned {pinned.get(name, 0)}: read harness_table instead'
             for name, count in counts.items() if count > pinned.get(name, 0)]
    assert not rises, '; '.join(rises)
    return [f'lower {name} to {counts.get(name, 0)} in harness_comparisons.json'
            for name in sorted(pinned) if counts.get(name, 0) < pinned[name]]


def report_ratchet(folder: Path, pinned: Mapping[str, int]) -> None:
    """A fall passes (spec D4) and warns: the run summary shows a warning; print is captured on a pass."""
    for line in check_comparison_ratchet(folder, pinned):
        warnings.warn(UserWarning(line))


def test_no_new_harness_comparisons():
    report_ratchet(SKILL, json.loads(PIN_FILE.read_text(encoding='utf-8')))


@pytest.mark.parametrize('source, count', [
    ('harness == "pi"', 1), ('"claude" in name', 1), ('row.kind in ("claude", "agy")', 1),
    ('first < "ag-" < last', 1), ('row.id.startswith("pi-")', 0), ('kind(row) == "codex"', 0), ('"pi" == "pi"', 0),
    ('harness == other', 0), ('harness == "gemini"', 0),
])
def test_count_harness_comparisons_forms(tmp_path, source, count):
    path = tmp_path / 'sample.py'
    path.write_text(f'value = {source}', encoding='utf-8')
    assert count_harness_comparisons(path) == count


SAMPLE = chr(10).join(['def sample(harness, row):', '    if harness == "pi":', '        return 1',
                       '    return row.kind in ("claude", "agy")', ''])  # two comparisons


def test_the_ratchet_fails_on_one_more_and_passes_on_one_fewer(tmp_path):
    (tmp_path / 'sample.py').write_text(SAMPLE, encoding='utf-8')
    with pytest.raises(AssertionError, match='sample.py: 2 harness comparisons, pinned 1: read harness_table instead'):
        check_comparison_ratchet(tmp_path, {'sample.py': 1})
    with pytest.raises(AssertionError, match='pinned 0: read harness_table instead'):
        check_comparison_ratchet(tmp_path, {})  # a file absent from the pin file counts 0
    assert check_comparison_ratchet(tmp_path, {'sample.py': 3}) == ['lower sample.py to 2 in harness_comparisons.json']
    assert check_comparison_ratchet(tmp_path, {'sample.py': 2}) == []


def test_a_ratchet_fall_shows_as_a_warning(tmp_path):
    (tmp_path / 'sample.py').write_text(SAMPLE, encoding='utf-8')
    with pytest.warns(UserWarning, match='lower sample.py to 2 in harness_comparisons.json'):
        report_ratchet(tmp_path, {'sample.py': 3})
