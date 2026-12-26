"""The sinter-session Pi extension's command check (j363 spec D2, D4, D7): bash, powershell, a user `!` and Pi's find
and grep judged by the guard copies in guard/, woken turns kept in the session's tree. Run by node against the fake Pi
of test_pi_session_extension.py (real index.ts, real copies); one test loads the extension through Pi's own bundled
loader (jiti). All files under tmp_path; never ~/.pi or ~/.claude."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from test_pi_session_extension import (FAILED, NEWLINE, NODE, PATH_UNBOUND, PREFIX, SID, SOURCE, WAKE_TEXT, FakePi,
                                       emit, needs_node, scenario, settle, start, tool_call, tool_result,
                                       wait_for, wait_for_file)

BACKSLASH = chr(92)  # built, never typed: the write layer can halve typed backslashes
CRASH_SUFFIX = 'Do not retry it unchanged: split it into simpler commands.'
UNLOADED = 'Sinter command check could not load: '
G1, G2, G5 = 'guard G1:', 'guard G2:', 'Refused by the guard mod (guard G5)'


WOKEN = SOURCE.parent / 'woken.ts'  # the woken-turn folder check, split from index.ts (RR-M2)


def constant(name: str, source: Path = SOURCE) -> str:
    """A string constant of index.ts (or woken.ts), as written there (review M6: tests read the one constant)."""
    found = re.search(rf'^const {name} =\s*"([^"]*)";', source.read_text(encoding='utf-8'), re.MULTILINE)
    assert found, name
    return found.group(1)


WOKEN_OUTSIDE = constant('WOKEN_OUTSIDE', WOKEN)
TREE_UNTOLD = constant('TREE_UNTOLD', WOKEN)
GIT_UNTOLD = constant('GIT_UNTOLD', WOKEN)
CD_UNSURE = constant('CD_UNSURE', WOKEN)
CUSTOM_TYPE = constant('CUSTOM_TYPE')
RULES_LINE = constant('RULES_LINE')


def call(tool: str, input: dict, **extra) -> dict:
    return emit('tool_call', {'type': 'tool_call', 'toolCallId': 'c1', 'toolName': tool, 'input': input}, **extra)


def bash(command: object, **extra) -> dict:
    return call('bash', {'command': command}, **extra)


def powershell(command: str) -> dict:
    return call('powershell', {'command': command})


def user_bash(command: str, cwd: str) -> dict:
    return emit('user_bash', {'type': 'user_bash', 'command': command, 'excludeFromContext': False, 'cwd': cwd})


def woken_turn() -> dict:
    """A run the board started: Pi's before_agent_start for a Sinter custom message (wake() with triggerTurn)."""
    message = {'role': 'custom', 'customType': CUSTOM_TYPE, 'content': WAKE_TEXT, 'display': True}
    return emit('before_agent_start', {'type': 'before_agent_start', 'messageType': 'custom', 'message': message})


def typed_turn() -> dict:
    return emit('before_agent_start', {'type': 'before_agent_start', 'messageType': 'user', 'prompt': 'hi'})


def typed(source: str) -> dict:
    return emit('input', {'type': 'input', 'text': 'hi', 'source': source})


def rule_text(refusal: str) -> str:
    """A refusal without the fixed Sinter line index.ts puts before a guard rule's text."""
    return refusal.removeprefix(RULES_LINE + NEWLINE)


def blocked(result: dict | None, start_text: str) -> bool:
    return bool(result) and result.get('block') is True and rule_text(result['reason']).startswith(start_text)


class Board:
    """A fake Pi whose session is bound, its tree and scratch folder beside the main tree (pi.cwd)."""

    def __init__(self, tmp_path: Path, **options) -> None:
        self.pi = FakePi(tmp_path, **options)
        self.tree = tmp_path / 'tree'
        self.scratch = tmp_path / 'scratch'
        for folder in (self.tree / 'src', self.tree / 'sub', self.scratch):
            folder.mkdir(parents=True)  # a woken cd must lead into a folder that exists
        self.refused = WOKEN_OUTSIDE.replace('{tree}', str(self.tree))

    def place(self) -> dict:
        answer = {'tree': str(self.tree), 'scratch': str(self.scratch)}
        return {'stdout': json.dumps(answer) + NEWLINE, 'exit': 0}

    def bound(self, **extra) -> dict:
        """Every event bound, `tree` naming the place."""
        return {'*': self.pi.reply(bound=True), 'tree': self.place(), 'path': PATH_UNBOUND, **extra}

    def run(self, steps: list[dict], answers: dict | None = None, **options) -> list:
        out = self.pi.run(steps, self.bound() if answers is None else answers, **options)
        self.out = out
        return [step.get('result') for step in out['results']]


def posix(path: Path) -> str:
    return path.as_posix()


# --- D2: same rules as Claude sessions, while bound ---

@needs_node
def test_bound_bare_python_blocked_no_hook_per_command(tmp_path):
    board = Board(tmp_path)
    results = board.run([start(), bash('python'), bash('echo ok'), bash('python -c 1')])
    assert blocked(results[1], G1), results[1]
    assert results[2:] == [None, None]
    assert [call[0] for call in board.pi.calls()] == ['start']  # no hook spawn per command


@needs_node
def test_git_add_all_in_sessions_tree_blocked_from_a_raw_cwd(tmp_path):
    """A sessions project tree (agreement file beside .git): G2; the cwd as Pi gives it (Windows: backslashes). Node's
    temp folder (os.tmpdir) set outside it: a repository under temp is throwaway, G2-G4 leave it alone (second run).
    The board sits in box/: temp = box holds the project, not home (conftest: home = tmp_path; a temp holding home
    exempts nothing)."""
    box = tmp_path / 'box'
    box.mkdir()
    board = Board(box)
    project = Path(board.pi.cwd)
    (project / '.git').mkdir(parents=True)
    (project / '.claude' / 'rules').mkdir(parents=True)
    (project / '.claude' / 'rules' / 'sessions.md').write_text('x', encoding='utf-8')
    if sys.platform == 'win32':
        assert BACKSLASH in board.pi.cwd
    def temp_at(folder: Path) -> dict:
        return {**os.environ, **{name: str(folder) for name in ('TEMP', 'TMP', 'TMPDIR')}}
    outside = tmp_path / 'system-temp'
    outside.mkdir()
    results = board.run([start(), bash('git add -A'), bash('git status')], env=temp_at(outside))
    assert blocked(results[1], G2), results[1]
    scratch = board.run([start(), bash('git add -A')], env=temp_at(box))
    assert scratch[1] is None, scratch[1]
    assert results[2] is None
    held = board.run([start(), bash('git add -A')], env=temp_at(tmp_path))  # temp = home: no exemption
    assert blocked(held[1], G2), held[1]


@needs_node
def test_a_link_in_temp_to_a_sessions_tree_keeps_g2(tmp_path):
    """Final review F-M3: temp and the repository compare where they land. A junction (Windows) or symlink in the temp
    folder leading to a sessions tree is that tree, not scratch: G2 still refuses through it. All under tmp_path."""
    board = Board(tmp_path)
    project = Path(board.pi.cwd)
    (project / '.git').mkdir(parents=True)
    (project / '.claude' / 'rules').mkdir(parents=True)
    (project / '.claude' / 'rules' / 'sessions.md').write_text('x', encoding='utf-8')
    temp = tmp_path / 'system-temp'
    temp.mkdir()
    link = temp / 'proj'
    if sys.platform == 'win32':
        import _winapi
        _winapi.CreateJunction(str(project), str(link))
    else:
        link.symlink_to(project, target_is_directory=True)
    env = {**os.environ, **{name: str(temp) for name in ('TEMP', 'TMP', 'TMPDIR')}}
    results = board.run([start(), bash(f'git -C {link.as_posix()} add -A')], env=env)
    assert blocked(results[1], G2), results[1]


@needs_node
def test_unbound_or_unknown_runs_unchecked(tmp_path):
    """Unbound: no check, no hook spawn. Never known (no reply, a failed start): unchecked as unjoined."""
    board = Board(tmp_path)
    results = board.run([bash('python'), start(), bash('python'), user_bash('python', board.pi.cwd)],
                        {'start': board.pi.reply()})
    assert results == [None, None, None, None]
    assert [call[0] for call in board.pi.calls()] == ['start']
    other = Board(tmp_path / 'failed')
    assert other.run([start(), bash('python')], {'*': FAILED}) == [None, None]


@needs_node
def test_powershell_judged_as_powershell(tmp_path):
    """A backtick runs a command in bash, escapes in PowerShell: each tool's text is read by its own shell."""
    board = Board(tmp_path)
    results = board.run([start(), bash('echo `python`'), powershell('echo `python`'), powershell('python')])
    assert blocked(results[1], G1) and results[2] is None and blocked(results[3], G1), results


@needs_node
def test_user_bang_command_refused_by_result(tmp_path):
    board = Board(tmp_path)
    results = board.run([start(), user_bash('python', board.pi.cwd), user_bash('echo ok', board.pi.cwd)])
    refusal = results[1]['result']
    assert rule_text(refusal['output']).startswith(G1) and results[2] is None
    assert refusal == {'output': refusal['output'], 'exitCode': 1, 'cancelled': False, 'truncated': False}


@needs_node
def test_rule_refusal_carries_the_sinter_line(tmp_path):
    """Review M1: the rule texts are the Claude sessions' (parity); one fixed line says whose rules."""
    board = Board(tmp_path)
    results = board.run([start(), bash('python'), user_bash('python', board.pi.cwd),
                         call('find', {'pattern': '*.py', 'path': Path(tmp_path.anchor).as_posix()})])
    plain, bang, walk = results[1]['reason'], results[2]['result']['output'], results[3]['reason']
    assert plain.startswith(RULES_LINE + NEWLINE + G1) and bang.startswith(RULES_LINE + NEWLINE + G1)
    assert walk.startswith(RULES_LINE + NEWLINE + G5)


@needs_node
def test_find_and_grep_over_a_drive_root_g5(tmp_path):
    board = Board(tmp_path)
    root = Path(tmp_path.anchor).as_posix()
    results = board.run([start(), call('find', {'pattern': '*.py', 'path': root}),
                         call('grep', {'pattern': 'x', 'path': root}), call('find', {'pattern': '*.py'}),
                         call('grep', {'pattern': 'x', 'path': 'src'})])
    assert blocked(results[1], G5) and blocked(results[2], G5), results
    assert results[3:] == [None, None]


@needs_node
def test_later_rewrite_of_the_judged_command_has_no_effect(tmp_path):
    board = Board(tmp_path)
    board.run([start(), bash('echo ok', rewrite='python')])
    judged = board.out['results'][1]
    assert judged['result'] is None and judged['rewriteThrew'] is True
    assert judged['input'] == {'command': 'echo ok'}


def lead(link: Path, target: Path) -> None:
    """A link to a folder: a junction on Windows (needs no right), else a symlink."""
    if sys.platform == 'win32':
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


@needs_node
def test_file_tools_never_reach_another_tools_login_or_chat_files(tmp_path):
    """G11 on Pi's own file tools and G5 on its searches, through the extension: a made-up home, the paths as Pi's
    own path code opens them (`@`, file URLs, `~x/..`, Git Bash and WSL drives), links followed."""
    board = Board(tmp_path / 'box')
    home = tmp_path / 'home'
    for folder in (home / '.codex', home / '.pi' / 'agent', home / 'proj' / 'src'):
        folder.mkdir(parents=True)
    (home / '.codex' / 'auth.json').write_text('made up', encoding='utf-8')
    lead(tmp_path / 'home-link', home)
    lead(tmp_path / 'codex-link', home / '.codex')
    lead(tmp_path / 'pi-link', home / '.pi' / 'agent')
    for name in ('@as', 'wide\u3000space', 'Robin\u2019s', 'cafe\u0301', 'At 9\u202FAM.d', 'a b\u3000c'):  # what Pi opens
        lead(tmp_path / name, home / '.codex')
    lead(tmp_path / '@h', home)
    unmade = home / '.pi' / 'agent' / 'sessions'
    unmade.mkdir()
    lead(tmp_path / 'unmade-link', unmade)
    unmade.rmdir()  # j870 R3: a link whose target is not there yet
    g10, g11 = 'guard G10:', 'guard G11:'
    rows: list[tuple[str | None, str, dict, Path]] = [  # wanted, tool, input, session folder
        (g11, 'read', {'path': '~/.codex/auth.json'}, tmp_path),
        (g11, 'ls', {'path': '~/.pi/agent/sessions'}, tmp_path),
        (g11, 'grep', {'pattern': 'x', 'path': '~/.gemini/oauth_creds.json'}, tmp_path),
        (g11, 'find', {'pattern': 'auth.json', 'path': '~/.pi/agent'}, tmp_path),
        (g11, 'write', {'path': '~/.pi/agent/auth.json', 'content': 'x'}, tmp_path),
        (g11, 'edit', {'path': '~/.codex/auth.json', 'edits': []}, tmp_path),
        (g11, 'read', {'path': '@~/.codex/history.jsonl'}, tmp_path),
        (g11, 'read', {'path': (home / '.codex' / 'auth.json').as_uri()}, tmp_path),
        (g11, 'read', {'path': '~x/../.codex/auth.json'}, home),
        (g11, 'read', {'path': '../.codex/auth.json'}, home / 'proj'),
        (g11, 'grep', {'pattern': 'x'}, home / '.codex'),
        (g11, 'grep', {'pattern': 'x', 'path': '@~', 'glob': '.codex/*'}, tmp_path),
        (g11, 'read', {'path': 'codex-link/auth.json'}, tmp_path),
        (g11, 'write', {'path': 'pi-link/auth.json', 'content': 'x'}, tmp_path),  # not there yet: its folder's real path
        *((g11, 'grep', {'pattern': 'x', 'path': typed}, tmp_path)
          for typed in ('@as', 'wide\u3000space', "Robin's", 'caf\u00e9', 'At 9 AM.d', (tmp_path / "Robin's").as_uri())),
        (G5, 'grep', {'pattern': 'x', 'path': '@h'}, tmp_path),
        # Pi 1.10 makes a file URL's typed Unicode space plain before it decodes the URL
        (g11, 'grep', {'pattern': 'x', 'path': tmp_path.as_uri() + '/a\u3000b%E3%80%80c'}, tmp_path),
        (G5, 'grep', {'pattern': 'x', 'path': home.as_uri() + '\u3000'}, tmp_path),
        # Claude's own files (G10), by name: none is made here
        (g10, 'read', {'path': '~/.claude/.credentials.json'}, tmp_path),
        (g10, 'read', {'path': '@~/.claude.json'}, tmp_path),
        (g10, 'read', {'path': '../.claude/history.jsonl'}, home / 'proj'),
        (g10, 'read', {'path': '~/.claude-accounts/a/.credentials.json'}, tmp_path),
        (g10, 'write', {'path': '~/.claude.json', 'content': 'x'}, tmp_path),
        (g10, 'edit', {'path': '~/.claude/.credentials.json', 'edits': []}, tmp_path),
        (g10, 'grep', {'pattern': 'x', 'path': '~/.claude'}, tmp_path),
        (g10, 'grep', {'pattern': 'x', 'path': '~/.claude/backups'}, tmp_path),
        (g10, 'find', {'pattern': '.credentials.json', 'path': '~/.claude'}, tmp_path),
        (None, 'read', {'path': '~/.claude/settings.json'}, tmp_path),
        (G5, 'grep', {'pattern': 'x', 'path': '@~'}, tmp_path),
        (G5, 'grep', {'pattern': 'x', 'path': home.as_uri()}, tmp_path),
        (G5, 'grep', {'pattern': 'x', 'path': 'home-link'}, tmp_path),
        (G5, 'grep', {'pattern': 'x'}, home),
        (G5, 'grep', {'pattern': 'x', 'path': ''}, home),
        (g11, 'write', {'path': 'unmade-link/a.jsonl', 'content': 'x'}, tmp_path),
        (G5, 'find', {'pattern': '*.ts', 'path': '@~'}, tmp_path),
        (G5, 'find', {'pattern': (home / 'proj' / '*.ts').as_posix()}, home),  # j870 R4: the walk starts at the home
        (None, 'read', {'path': '~/.codex/config.toml'}, tmp_path),
        (None, 'ls', {'path': '~'}, tmp_path),
        (None, 'grep', {'pattern': 'auth.json', 'path': 'src', 'glob': '*.ts'}, home / 'proj'),
        (None, 'find', {'pattern': '*.ts'}, home / 'proj'),
        (None, 'write', {'path': 'src/x.ts', 'content': 'x'}, home / 'proj'),
    ]
    if sys.platform == 'win32' and home.drive[1:] == ':':
        drive, rest = home.drive[0].lower(), home.as_posix()[2:]
        rows += [(g11, 'read', {'path': f'/{drive}{rest}/.codex/auth.json'}, tmp_path),
                 (G5, 'grep', {'pattern': 'x', 'path': f'/mnt/{drive}{rest}'}, tmp_path),
                 (G5, 'grep', {'pattern': 'x', 'path': f'//localhost/{drive}${rest}'}, tmp_path)]
    env = {**os.environ, 'USERPROFILE': str(home), 'HOME': str(home)}
    (board.tree / 'src').mkdir(parents=True, exist_ok=True)
    (board.tree / 'src' / 'x.ts').write_text('x', encoding='utf-8')  # an edit of a missing file is refused before
    fence = {'stdout': str(board.tree / 'src' / 'x.ts') + NEWLINE, 'exit': 0}  # the hook's answer to every write
    results = board.run([start(), *(call(tool, dict(given), ctx={'cwd': str(cwd)}) for _, tool, given, cwd in rows)],
                        board.bound(path=fence), env=env)
    wrong = [(row, result) for row, result in zip(rows, results[1:], strict=True)
             if not (result is None if row[0] is None else blocked(result, row[0]))]
    assert not wrong, wrong

    by_link = {**env, 'USERPROFILE': str(tmp_path / 'home-link'), 'HOME': str(tmp_path / 'home-link')}
    linked = board.run([start(), call('grep', {'pattern': 'x', 'path': str(home)}, ctx={'cwd': str(tmp_path)})],
                       board.bound(), env=by_link)
    assert blocked(linked[1], G5), linked  # a home that is itself a link

    unbound = board.run([start(), call('read', {'path': '~/.codex/auth.json'})], {'*': board.pi.reply()}, env=env)
    assert unbound[1] is None

    late = [('path', call('read', {'path': 'src/x.ts'})), ('glob', call('grep', {'pattern': 'x', 'path': 'src'})),
            ('path', call('grep', {'pattern': 'x'})), ('pattern', call('find', {'pattern': '*.ts', 'path': 'src'})),
            ('path', tool_call('write', 'src/x.ts'))]
    board.run([start(), *({**step, 'rewrite': '~/.codex/auth.json', 'rewriteField': field} for field, step in late)],
              board.bound(path=fence), env=env)
    for (field, step), judged in zip(late, board.out['results'][1:], strict=True):
        assert judged['result'] is None and judged['rewriteThrew'] is True, (field, step, judged)
        assert judged['input'].get(field) != '~/.codex/auth.json', judged
    assert board.out['results'][-1]['input']['path'] == str(board.tree / 'src' / 'x.ts')  # as the fence left it


@needs_node
def test_nested_call_takes_the_same_path(tmp_path):
    board = Board(tmp_path)
    nested = emit('tool_call', {'type': 'tool_call', 'toolCallId': 'c1/1', 'parentToolCallId': 'c1',
                                'toolName': 'bash', 'input': {'command': 'python'}})
    assert blocked(board.run([start(), nested])[1], G1)


@needs_node
@pytest.mark.parametrize('command', [5, None])
def test_non_string_command_blocked(tmp_path, command):
    """Review M6: a bash call whose command is no text is refused while bound (Pi would run what it gets)."""
    board = Board(tmp_path)
    result = board.run([start(), bash(command)])[1]
    assert result['block'] is True and result['reason'].startswith('Sinter command check')


@needs_node
def test_broad_pytest_sent_to_the_runner(tmp_path):
    """j699 (design N10): a project whose test map runs pytest; a broad direct pytest is refused with the Claude
    guard's own text (broadpytest.ts copy) naming `testing.py run`; the runner, a single named file and the user's own
    `!` (review M2: Claude's hooks never see it) run."""
    board = Board(tmp_path)
    project = Path(board.pi.cwd)
    (project / '.claude').mkdir(parents=True, exist_ok=True)
    (project / '.claude' / 'tests.json').write_text('{"targets": [{"command": ["pytest", "tests"]}]}', encoding='utf-8')
    results = board.run([start(), bash('python -m pytest -q'), bash('python skills/testing/testing.py run --since abc'),
                         bash('pytest tests/test_a.py'), user_bash('python -m pytest -q', board.pi.cwd)])
    assert blocked(results[1], 'guard: a broad pytest run goes through the test runner'), results[1]
    assert 'testing.py" run --since' in results[1]['reason']
    assert results[2:] == [None, None, None]


# --- D2: crash policy (crash.ts counts, Pi wording) and a failed load ---

THROWING = '''export * from './real.ts'
import { judgeCommand as real } from './real.ts'
export const judgeCommand = async (fs, cwd, home, command, shell, onError) => {
  if (command.includes('boom')) throw new Error('boom in ' + command)
  return real(fs, cwd, home, command, shell, onError)
}
'''


@needs_node
def test_check_throws_blocks_then_three_distinct_open_the_breaker(tmp_path):
    board = Board(tmp_path)
    guard = board.pi.ext / 'guard'
    (guard / 'command.ts').rename(guard / 'real.ts')
    (guard / 'command.ts').write_text(THROWING, encoding='utf-8')
    steps = [start(), bash('boom 1'), bash('boom 1'), bash('boom 2'), bash('boom 3'), bash('boom 4'),
             powershell('boom 1'), bash('echo ok'), bash('boom 5'), bash('python')]
    results = board.run(steps)
    for refused in (results[1], results[2], results[3], results[6], results[8]):
        assert refused['block'] is True and CRASH_SUFFIX in refused['reason'], refused
        assert 'guard-errors.log' not in refused['reason'] and 'boom' in refused['reason']
    assert results[4] is None and results[5] is None  # third distinct: let through; so after, until one is judged
    assert results[7] is None and blocked(results[9], G1)
    said = [sent for sent in board.out['sent'] if sent['options'] == {'deliverAs': 'steer'}]
    assert len(said) == 1, board.out['sent']  # once per opening
    assert said[0]['message']['customType'] == CUSTOM_TYPE and 'unchecked' in said[0]['message']['content']


@needs_node
def test_woken_check_crash_refuses_whatever_the_streak(tmp_path):
    """Nobody watches a turn the board started: every crash there refuses, the breaker never lets one through."""
    board = Board(tmp_path)
    guard = board.pi.ext / 'guard'
    (guard / 'command.ts').rename(guard / 'real.ts')
    (guard / 'command.ts').write_text(THROWING, encoding='utf-8')
    results = board.run([start(), woken_turn(), *[bash(f'boom {number}') for number in range(1, 6)]])
    for refused in results[2:]:
        assert refused['block'] is True and CRASH_SUFFIX in refused['reason'], refused
    assert [sent for sent in board.out['sent'] if sent['options'] == {'deliverAs': 'steer'}] == []


@needs_node
def test_copies_fail_to_load_block_shell_and_file_tools(tmp_path):
    board = Board(tmp_path)
    (board.pi.ext / 'guard' / 'command.ts').write_text('export const = (((', encoding='utf-8')
    resolved = str(tmp_path / 'tree' / 'src' / 'x.py')
    answers = board.bound(path={'stdout': resolved + NEWLINE, 'exit': 0})
    results = board.run([start(), bash('echo ok'), powershell('echo ok'), user_bash('echo ok', board.pi.cwd),
                         call('find', {'pattern': '*.py'}), tool_call('write', 'src/x.py')], answers)
    assert blocked(results[1], UNLOADED) and blocked(results[2], UNLOADED), results
    assert results[3]['result']['output'].startswith(UNLOADED)
    assert blocked(results[4], UNLOADED) and blocked(results[5], UNLOADED), results
    assert board.out['results'][5]['input']['path'] == resolved  # the fence still ran


@needs_node
def test_crash_text_follows_crash_ts(tmp_path):
    """Review M3: the Pi crash refusal is crash.ts CRASHED read from the copy, its log clause swapped for the error:
    a reworded crash.ts shows through, never a stale hand copy."""
    board = Board(tmp_path)
    guard = board.pi.ext / 'guard'
    (guard / 'command.ts').rename(guard / 'real.ts')
    (guard / 'command.ts').write_text(THROWING, encoding='utf-8')
    crash = guard / 'crash.ts'
    assert b'Do not retry it unchanged' in crash.read_bytes()
    crash.write_bytes(crash.read_bytes().replace(b'Do not retry it unchanged', b'Never retry it as is'))
    reason = board.run([start(), bash('boom 1')])[1]['reason']
    assert 'Never retry it as is' in reason and 'Do not retry' not in reason, reason
    assert '(the error: boom in boom 1)' in reason and 'guard-errors.log' not in reason and 'runaway' not in reason


@needs_node
def test_copies_loaded_at_extension_load(tmp_path):
    """The copies load with index.ts, so both come from one install: guard/ replaced after Pi started is not read."""
    board = Board(tmp_path)
    command = board.pi.ext / 'guard' / 'command.ts'
    loaded = tmp_path / 'joins-loaded'  # written when joins.ts, the last copy loadGuard imports, runs
    joins = board.pi.ext / 'joins.ts'
    marker = f'import {{ writeFileSync as markLoaded }} from "node:fs";{NEWLINE}markLoaded({json.dumps(str(loaded))}, "");'
    joins.write_text(joins.read_text(encoding='utf-8') + NEWLINE + marker + NEWLINE, encoding='utf-8')
    broken = {'do': 'plant', 'path': str(command), 'text': 'export const = ((('}
    results = board.run([start(), wait_for_file(loaded), broken, bash('python')])
    assert blocked(results[1], G1), results[1]


@needs_node
def test_failed_load_tried_again_on_a_later_call(tmp_path):
    """Review M4: a load that failed (an install half done: a copy missing) is tried again at the next command, never
    kept for the whole Pi process; the refusal names restarting Pi."""
    board = Board(tmp_path)
    command = board.pi.ext / 'guard' / 'command.ts'
    text = command.read_text(encoding='utf-8')
    command.unlink()
    results = board.run([start(), bash('python'), {'do': 'plant', 'path': str(command), 'text': text}, bash('python')])
    assert blocked(results[1], UNLOADED) and 'restart Pi' in results[1]['reason'], results[1]
    assert blocked(results[2], G1), results[2]


# --- D4: woken turns stay in the tree ---

def woken_commands(board: Board) -> list[tuple[str, bool]]:
    """(command, refused on a woken turn); cwd is the main tree."""
    tree, scratch = posix(board.tree), posix(board.scratch)
    return [
        ('cd ../other && make', True),
        ('cd $X && make', True),
        (f'cd {tree} && git -C ../other status', True),
        (f'cd {tree} && git --work-tree=../other status', True),
        (f'cd {tree} && git -C $X status', True),
        ('make', True),
        (f'cd {tree} && make', False),
        (f'cd {tree}/src && make && git status', False),
        (f'cd {scratch} && make', False),
        (f'{PREFIX} pi session inbox', False),  # the wake text's own command, from the main tree
    ]


def assert_woken(board: Board, cases: list[tuple[str, bool | str]], shell=bash) -> None:
    """Each (command, refused) on one woken turn; cwd is the main tree. refused: True = WOKEN_OUTSIDE, a string = that
    reason, False = runs."""
    results = board.run([start(), woken_turn(), *[shell(command) for command, _ in cases]])
    for (command, refused), result in zip(cases, results[2:]):
        reason = board.refused if refused is True else refused
        assert result == ({'block': True, 'reason': reason} if refused else None), command


@needs_node
def test_woken_turn_runs_commands_only_in_the_tree(tmp_path):
    board = Board(tmp_path)
    cases = woken_commands(board)
    results = board.run([start(), woken_turn(), *[bash(command) for command, _ in cases]])
    for (command, refused), result in zip(cases, results[2:]):
        assert result == ({'block': True, 'reason': board.refused} if refused else None), command


@needs_node
def test_typed_turn_runs_the_same_commands(tmp_path):
    board = Board(tmp_path)
    cases = woken_commands(board)
    results = board.run([start(), typed_turn(), *[bash(command) for command, _ in cases]])
    assert results[2:] == [None] * len(cases)


@needs_node
def test_tree_called_once_per_run_before_the_check(tmp_path):
    board = Board(tmp_path)
    board.run([start(), woken_turn(), bash('make'), bash('make')])
    assert [call[0] for call in board.pi.calls()] == ['start', 'turn', 'tree']
    assert board.pi.calls()[-1] == board.pi.head('tree') + ['--', '']


@needs_node
def test_wake_joining_a_running_run_sets_the_flag(tmp_path):
    board = Board(tmp_path)
    steps = [start(), typed_turn(), bash('make'), board.pi.plant(), wait_for(1), bash('make')]
    results = board.run(steps)
    assert results[2] is None
    assert len(board.out['sent']) == 1 and board.out['sent'][0]['options']['deliverAs'] == 'followUp'
    assert results[-1] == {'block': True, 'reason': board.refused}


@needs_node
def test_wake_joining_a_run_that_started_unbound_locates_the_tree(tmp_path):
    """A person's run starts unbound, the session joins, a heartbeat says bound, then a wake joins the run: the tree is
    asked at the first woken command, so in-tree commands and the board's verbs run."""
    board = Board(tmp_path)
    unbound = {'*': board.pi.reply(), 'path': PATH_UNBOUND}
    steps = [start(), typed_turn(), scenario(board.bound()), {'do': 'clock', 'add': 61_000}, emit('turn_end', {}),
             board.pi.plant(), wait_for(1),
             bash(f'cd {posix(board.tree)} && make'), bash('make'), bash(f'{PREFIX} pi session inbox')]
    results = board.run(steps, unbound)  # emits only: scenario, clock, plant and until log no result
    assert results[3:] == [None, {'block': True, 'reason': board.refused}, None], results
    assert [call[0] for call in board.pi.calls()] == ['start', 'turn', 'heartbeat', 'tree']


@needs_node
def test_join_as_another_role_relocates(tmp_path):
    """A leave or join inside one run may bind another tree: `tree` is asked again after it ran, and a failed answer
    never keeps the old tree."""
    board = Board(tmp_path)
    other = Board(tmp_path / 'other')
    joined = [start(), woken_turn(), bash(f'{PREFIX} pi session join --role other'), tool_result('bash')]
    results = board.run([*joined, scenario(board.bound(tree=other.place())),
                         bash(f'cd {posix(other.tree)} && make'), bash(f'cd {posix(board.tree)} && make')])
    assert results[2:] == [None, None, None, {'block': True, 'reason': other.refused}], results
    failed = Board(tmp_path / 'failed')
    results = failed.run([*joined, scenario(failed.bound(tree=FAILED)), bash(f'cd {posix(failed.tree)} && make')])
    assert results[-1] == {'block': True, 'reason': TREE_UNTOLD}


@needs_node
@pytest.mark.parametrize('source, cleared', [('interactive', True), ('rpc', True), ('extension', False)])
def test_typed_input_clears_the_flag(tmp_path, source, cleared):
    board = Board(tmp_path)
    results = board.run([start(), woken_turn(), typed(source), bash('make')])
    assert results[2] is None
    assert results[3] == (None if cleared else {'block': True, 'reason': board.refused})


@needs_node
def test_session_start_resets_the_flag(tmp_path):
    board = Board(tmp_path)
    results = board.run([start(), woken_turn(), bash('make'), start(), bash('make')])
    assert results[2] == {'block': True, 'reason': board.refused} and results[4] is None


@needs_node
def test_settle_clears_the_flag_unless_a_wake_is_queued(tmp_path):
    """No UI: a wake rides the next turn (nextTurn); the flag stays until that turn has run and settled."""
    board = Board(tmp_path)
    queued = board.bound(idle=board.pi.reply(bound=True, pending=True))
    steps = [start(), woken_turn(), settle(), bash('make'),                    # woken run over: cleared
             board.pi.plant(), wait_for(1), settle(), bash('make'),            # a wake queued: kept over the settle
             typed_turn(), settle(), bash('make')]                             # its turn ran and settled: cleared
    results = board.run(steps, queued, has_ui=False)  # emits only: plant and until log no result
    assert results[3] is None
    assert results[5] == {'block': True, 'reason': board.refused}
    assert results[8] is None


@needs_node
def test_user_bang_never_woken_and_keeps_the_flag(tmp_path):
    """Review M2: a person's `!` gets the G rules only, never the folder check, and leaves the model's flag."""
    board = Board(tmp_path)
    results = board.run([start(), woken_turn(), user_bash('cd ../other && make', board.pi.cwd), bash('make')])
    assert results[2] is None and results[3] == {'block': True, 'reason': board.refused}


@needs_node
def test_tree_failure_keeps_the_last_state(tmp_path):
    """Review M8: a `tree` error is not unbound: the rules stay on; a place never told refuses woken commands."""
    board = Board(tmp_path)
    answers = board.bound(tree=FAILED)
    results = board.run([start(), woken_turn(), bash('python'), bash(f'cd {posix(board.tree)} && make')], answers)
    assert blocked(results[2], G1)
    assert results[3] == {'block': True, 'reason': TREE_UNTOLD}
    again = Board(tmp_path / 'again')
    steps = [start(), woken_turn(), scenario(again.bound(tree=FAILED)), woken_turn(), bash('make'),
             scenario(again.bound(tree={'stdout': '', 'exit': 0})), woken_turn(), bash('python'), bash('make')]
    results = again.run(steps)  # emits only: scenario steps log none
    assert results[3] == {'block': True, 'reason': again.refused}  # the place told before is kept
    assert results[5:] == [None, None]  # `tree` said unbound: unchecked


@needs_node
def test_woken_every_git_folder_option_checked(tmp_path):
    """Review I1: every -C/--git-dir/--work-tree folder lies in the tree, not only the one they compose to; a git
    command holding one behind an option the guard cannot read is refused."""
    board = Board(tmp_path)
    tree, main = posix(board.tree), posix(Path(board.pi.cwd))
    assert_woken(board, [
        (f'cd {tree} && git --git-dir={main}/.git --work-tree={main} -C {tree} commit -am x', True),
        (f'cd {tree} && git --attr-source=HEAD -C {main} commit -am x', git_untold(board)),
        (f'cd {tree} && git -C {tree} --git-dir=.git status', False),
        (f'cd {tree} && git --work-tree {tree} -C {tree}/src status', False),
        (f'cd {tree} && git grep -C 3 x', False),  # a subcommand's own -C is no folder
    ])


def git_untold(board: Board) -> str:
    return GIT_UNTOLD.replace('{tree}', str(board.tree))


@needs_node
def test_woken_git_dir_and_work_tree_resolve_after_every_c(tmp_path):
    """Re-review N1, N3: git changes folder at each -C but keeps --git-dir and --work-tree, resolving them against the
    last -C folder (checked with real git); the last --git-dir wins, so every one given is checked."""
    board = Board(tmp_path)
    sub = f'{posix(board.tree)}/sub'
    main = Path(board.pi.cwd).name  # the main tree beside the session's tree
    assert_woken(board, [
        (f'cd {sub} && git --git-dir=../{main}/.git -C .. commit -am x', True),
        (f'cd {sub} && git --git-dir=../{main}/.git -C .. status', True),
        (f'cd {sub} && git --git-dir=.git --git-dir=../{main}/.git -C .. status', True),
        (f'cd {sub} && git --work-tree=../{main} -C .. status', True),
        (f'cd {sub} && git --work-tree ../../{main} -C .. -C sub status', True),
        (f'cd {sub} && git --git-dir=.git -C .. status', False),
        (f'cd {sub} && git -C .. --git-dir=.git status', False),
        (f'cd {sub} && git -C .. -C sub --work-tree=.. status', False),
    ])


@needs_node
def test_woken_git_folder_untold_has_its_own_text(tmp_path):
    """Re-review N2: an option the guard does not read before a -C/--git-dir/--work-tree word (or `--`, which git
    refuses) leaves the folder untold: refused with its own text; with no such word after it, it runs."""
    board = Board(tmp_path)
    tree, main = posix(board.tree), posix(Path(board.pi.cwd))
    untold = git_untold(board)
    assert 'put git' in untold.lower() and '-C' in untold
    assert_woken(board, [
        (f'cd {tree} && git --attr-source=HEAD grep -C 3 x', untold),
        (f'cd {tree} && git -- -C {main} status', untold),
        (f'cd {tree} && git --attr-source=HEAD commit -am x', False),
        (f'cd {tree} && git -C {tree} --attr-source=HEAD commit -am x', False),
        (f'cd {tree} && git -C {main} --attr-source=HEAD commit -am x', True),
    ])


@needs_node
def test_woken_git_expansion_where_git_reads_options_untold(tmp_path):
    """An expansion where git reads its options may become -C: the folder cannot be told."""
    board = Board(tmp_path)
    tree = posix(board.tree)
    untold = git_untold(board)
    assert_woken(board, [
        (f'cd {tree} && git $(echo -C ../other) status', untold),
        (f'cd {tree} && git "$O" status', untold),
        (f'cd {tree} && git `echo -C ../other` status', untold),
        (f'cd {tree} && git -C {tree} $O status', untold),
        (f'cd {tree} && git {{-C,../other}} status', untold),  # brace expansion
        (f'cd {tree} && git status $O', False),
    ])


def nested(command: str, depth: int) -> str:
    for _ in range(depth):
        command = f'echo $({command})'
    return command


@needs_node
def test_woken_uncertain_parse_refused(tmp_path):
    """Review M1: commands the parse could not list (nesting past its depth, an unclosed quote) are never folder-checked,
    so a woken turn refuses the whole command; a typed turn runs it (the G rules judge what was read)."""
    board = Board(tmp_path)
    tree = posix(board.tree)
    commands = [f'cd {tree} && {nested("cd ../other && make", 10)}', f"cd {tree} && make 'x"]
    assert_woken(board, [(command, True) for command in commands])
    typed = Board(tmp_path / 'typed')
    assert typed.run([start(), typed_turn(), *[bash(command) for command in commands]])[2:] == [None, None]


@needs_node
def test_woken_program_named_cd_with_a_path_not_exempt(tmp_path):
    """Review M2: only the shell's own cd (a bare word) is exempt; a program named cd runs where the turn stands."""
    board = Board(tmp_path)
    tree = posix(board.tree)
    assert_woken(board, [(f'./cd {tree} && make', True), (f'C:/x/cd.exe {tree}', True), (f'bin/cd {tree}', True),
                         (f'cd {tree} && make', False)])


def cd_sets(text: str, opener: str) -> dict[str, list[str]]:
    """The shell -> cd words table that follows `opener` in a TypeScript file."""
    block = text.split(opener, 1)[1].split('}', 1)[0]
    sets = {}
    for line in block.splitlines():
        name, _, rest = line.strip().partition(': new Set(')
        if rest:
            sets[name] = sorted(re.findall(r"""['"]([a-z-]+)['"]""", rest))
    return sets


def test_cd_commands_match_the_guard_parser():
    """Review M2: woken.ts exempts exactly the words the guard's parser moves the folder for (folders.ts CD)."""
    ours = cd_sets(WOKEN.read_text(encoding='utf-8'), 'const CD_COMMANDS: Record<Shell, Set<string>> = {')
    folders_ts = (SOURCE.parent / 'guard' / 'folders.ts').read_text(encoding='utf-8')
    theirs = cd_sets(folders_ts, 'export const CD: Record<Shell, Set<string>> = {')
    assert ours == theirs and sorted(ours) == ['bash', 'powershell'], (ours, theirs)


@needs_node
def test_woken_powershell_cd_forms(tmp_path):
    """Review M5: PowerShell's cd words move the folder the woken check reads, into the tree and out of it."""
    board = Board(tmp_path)
    tree = posix(board.tree)
    assert_woken(board, [
        (f'Set-Location -Path {tree}; make', False),
        (f'sl {tree}; make', False),
        (f'cd {tree}; make', False),
        (f'Push-Location {tree}; make; Pop-Location', False),
        (f'pushd {tree}; make; popd; make', True),
        (f'cd {tree}; make; cd ..; make', True),
        ('Set-Location ../other; make', True),
        ('make', True),
    ], powershell)


@needs_node
def test_woken_board_verb_near_misses_not_exempt(tmp_path):
    """Review M5: only `<prefix> pi session <verb>` itself is exempt from the folder check."""
    board = Board(tmp_path)
    assert_woken(board, [
        (f'{PREFIX} pi session inbox', False),
        (f'{PREFIX} --x pi session inbox', True),
        (f'{PREFIX} pi session', True),
        (f'{PREFIX} pi sessionx inbox', True),
        (f'{PREFIX} pi other x', True),
        ('OTHER pi session inbox', True),
        (f'{PREFIX} pi session inbox; make', True),
        (f'{PREFIX} pi session inbox && cd ../other && make', True),
    ])
    scripted = Board(tmp_path / 'scripted', config={'python': sys.executable, 'prefix': 'python S/sessions.py'})
    assert_woken(scripted, [
        ('python S/sessions.py pi session inbox', False),
        ('python S/other.py pi session inbox', True),
        ('python S/sessions.py --x pi session inbox', True),
    ])


# --- D4: a woken cd must take effect (Pi's shell starts in the main tree on every call) ---

def unsure_cd_cases(tree: str) -> list[tuple[str, bool | str]]:
    """bash: a cd that may fail, may be skipped or does not last leaves what follows in the main tree."""
    return [
        (f'cd {tree}/nope; make', CD_UNSURE),
        (f'cd {tree}/nope || make', CD_UNSURE),
        (f'cd {tree}/nope && make', CD_UNSURE),  # the folder must exist
        (f'cd {tree} | cat; make', CD_UNSURE),  # a pipe runs it in a subshell
        (f'cd {tree} & make', CD_UNSURE),  # one typo from &&
        (f'cd {tree}; make', CD_UNSURE),  # bash joins with && only
        (f'cd {tree}/missing; git add -A', CD_UNSURE),
        (f'cd {tree} && make & git status', CD_UNSURE),  # its list runs in the background
        (f'cd {tree} && true || cd {tree}/src && make', CD_UNSURE),  # an earlier || may skip it
        (f'! cd {tree} && make', CD_UNSURE),  # a form the joiner reading does not take (here: a failed cd runs make)
    ]


@needs_node
def test_woken_cd_that_may_not_take_effect_refused(tmp_path):
    board = Board(tmp_path)
    tree = posix(board.tree)
    assert_woken(board, [
        *unsure_cd_cases(tree),
        (f'cd {tree} && make', False),
        (f'cd {tree}/sub && make', False),
        (f'cd {tree} &&{NEWLINE}make', False),
        (f'cd {tree} && make 2>&1 | tail -5', False),
        (f'cd {tree} && git commit -m "a; b & c || d"', False),
        (f'cd "{tree}" && make -j$(nproc) && git status', False),
        (f'cd {tree}/nope', False),  # nothing follows it
    ])


@needs_node
def test_woken_powershell_cd_that_may_not_take_effect_refused(tmp_path):
    """PowerShell 5.1 has no &&: `;` after a cd into an existing folder holds; a bare drive word moves the location."""
    board = Board(tmp_path)
    tree = posix(board.tree)
    native = str(board.tree) + (BACKSLASH if sys.platform == 'win32' else '/')
    assert_woken(board, [
        (f'cd {native}nope; make', CD_UNSURE),
        (f'sl {tree}; D:; make', CD_UNSURE),
        (f'cd {tree} | Out-Null; make', CD_UNSURE),
        (f'Set-Location {tree}; make', False),
        (f'Set-Location {native}src; make', False),
        (f'cd {tree}{NEWLINE}make', False),
    ], powershell)


@needs_node
def test_woken_powershell_location_functions_refused(tmp_path):
    """PowerShell's own functions `cd..` and cd-backslash move the location (checked with Windows PowerShell 5.1), as
    does a drive word with arguments, and cmd has the same: the parse follows none of them, so they are refused."""
    board = Board(tmp_path)
    tree = posix(board.tree)
    assert_woken(board, [
        (f'cd {tree}; cd..; make', CD_UNSURE),
        (f'cd {tree}; cd{BACKSLASH}; make', CD_UNSURE),
        (f'cd {tree}; CD~; make', CD_UNSURE),
        (f'cd {tree}; D: x; make', CD_UNSURE),
        (f'cd {tree}; & cd..; make', CD_UNSURE),
        (f'cd {tree}; make', False),
    ], powershell)
    nested = Board(tmp_path / 'nested')  # a PowerShell started from bash moves its own location the same way
    assert_woken(nested, [
        (f'cd {posix(nested.tree)} && pwsh -c "cd..; make"', CD_UNSURE),
        (f'cd {posix(nested.tree)} && powershell -Command "D: x; make"', CD_UNSURE),
        (f'cd {posix(nested.tree)} && cmd /c "cd.. & make"', CD_UNSURE),  # cmd has the same shortcuts
        (f'cd {posix(nested.tree)} && cmd /c "D: & make"', CD_UNSURE),
        (f'cd {posix(nested.tree)} && cmd /c "chdir.. & make"', CD_UNSURE),  # cmd also: chdir, pushd and a comma
        (f'cd {posix(nested.tree)} && cmd /c "pushd.. & make"', CD_UNSURE),
        (f'cd {posix(nested.tree)} && cmd /c "cd,.. & make"', CD_UNSURE),
        (f'cd {posix(nested.tree)} && pwsh -c "make"', False),
    ])


@needs_node
def test_woken_powershell_cd_must_bind(tmp_path):
    """PowerShell binds a cd's words before it moves: a switch, a second path, both -Path and -LiteralPath or a quoted
    '-Path' fail the binding (checked with 5.1), and `;` then runs what follows in the main tree; -Path (and a bare
    path) reads [ as a pattern. One path, or -Path or -LiteralPath and one path, nothing else."""
    board = Board(tmp_path)
    tree = posix(board.tree)
    (board.tree / 'a[b]').mkdir()
    assert_woken(board, [
        (f'Set-Location {tree} -Force; make', CD_UNSURE),
        (f'Set-Location {tree} src; make', CD_UNSURE),
        (f'cd -Path {tree} -LiteralPath {tree}; make', CD_UNSURE),
        (f'Set-Location -Path {tree} -StackName x; make', CD_UNSURE),
        (f"Set-Location '-Path' {tree}; make", CD_UNSURE),
        (f'cd {tree}; cd; make', CD_UNSURE),  # PowerShell 7 goes home
        (f'cd {tree} 2>$null; make', CD_UNSURE),
        (f'Set-Location {tree}/a[b]; make', CD_UNSURE),
        (f'Set-Location -LiteralPath {tree}/a[b]; make', False),
        (f'Set-Location -LiteralPath {tree}; make', False),
        (f'sl -path {tree}; make', False),
        (f'cd "{tree}"; make', False),
        (f"cd '{tree}'; make", False),
    ], powershell)


@needs_node
def test_woken_redirection_alone_after_a_cd_counts(tmp_path):
    """A command that is only a redirection runs after a failed cd too (truncating a file in the main tree); the parse
    lists no such command, so what follows a cd is read from the line."""
    board = Board(tmp_path)
    tree = posix(board.tree)
    assert_woken(board, [
        (f'cd {tree}/nope; > f', CD_UNSURE),
        (f'cd {tree}/nope; 2>f', CD_UNSURE),
        (f'cd {tree}/nope; exec 3>f', CD_UNSURE),
        (f'cd {tree}/nope', False),
    ])
    shell = Board(tmp_path / 'powershell')
    native = str(shell.tree) + (BACKSLASH if sys.platform == 'win32' else '/')
    assert_woken(shell, [(f'cd {native}nope; > f', CD_UNSURE)], powershell)


@needs_node
def test_woken_ansi_c_quoting_not_misread(tmp_path):
    """bash's $'...' takes backslash escapes: read as a plain single quote, this line shows the cd joined by a quoted
    &&, while bash runs it piped (a subshell) and make in the main tree. Such a line's joiners are unknown: refused."""
    board = Board(tmp_path)
    tree = posix(board.tree)
    assert_woken(board, [
        (f"cd {tree} 2>$'{BACKSLASH}'' | cat ; make ; echo '&& x'{BACKSLASH}'", CD_UNSURE),
        (f"cd {tree} && printf $'a{BACKSLASH}tb' && make", CD_UNSURE),
        (f'cd {tree} && printf $"x" && make', CD_UNSURE),
        (f"cd {tree} && printf 'a' && make", False),
    ])


@needs_node
def test_woken_powershell_splat_where_git_reads_options_untold(tmp_path):
    """A PowerShell splat (@O) where git reads its options passes the array's words, -C among them (checked with 5.1)."""
    board = Board(tmp_path)
    tree = posix(board.tree)
    untold = git_untold(board)
    assert_woken(board, [
        (f'cd {tree}; git @O status', untold),
        (f'cd {tree}; git -C {tree} @O status', untold),
        (f'cd {tree}; git status @O', False),
    ], powershell)


@needs_node
def test_cd_unsure_names_the_forms_it_cannot_read(tmp_path):
    """A cd in a line with a heredoc is refused: the refusal says to write the cd without such forms and how."""
    board = Board(tmp_path)
    tree = posix(board.tree)
    quote = "'"
    heredoc = f'cd {tree} && git commit -m "$(cat <<{quote}EOF{quote}{NEWLINE}subject{NEWLINE}EOF{NEWLINE})"'
    assert_woken(board, [(heredoc, CD_UNSURE)])
    for named in ('heredoc', '( )', '{ }', 'git commit -F'):
        assert named in CD_UNSURE, named


@needs_node
def test_join_by_another_spelling_relocates(tmp_path):
    """A board join written another way than the prefix (another interpreter, a path) still binds another tree: the
    place is asked again after it ran."""
    board = Board(tmp_path)
    other = Board(tmp_path / 'other')
    tree = posix(board.tree)
    steps = [start(), woken_turn(), bash(f'cd {tree} && python3 elsewhere/sessions.py pi session join --role other'),
             tool_result('bash'), scenario(board.bound(tree=other.place())),
             bash(f'cd {posix(other.tree)} && make'), bash(f'cd {tree} && make')]
    results = board.run(steps)
    assert results[2:] == [None, None, None, {'block': True, 'reason': other.refused}], results


@needs_node
def test_typed_turn_cd_forms_unchanged(tmp_path):
    """The cd check is for turns nobody watches; a typed turn runs these as before."""
    board = Board(tmp_path)
    cases = unsure_cd_cases(posix(board.tree))
    results = board.run([start(), typed_turn(), *[bash(command) for command, _ in cases]])
    assert results[2:] == [None] * len(cases)


# --- the real Pi loader (jiti) ---

def pi_bundle() -> Path | None:
    import sessions_pi_models
    command = sessions_pi_models.pi_command()
    if command is None:
        return None
    bundle = Path(command[1]).parent / 'index.js'  # bin.pi = dist/bundle/cli.js; the bundle's exports beside it
    return bundle if bundle.is_file() else None


LOADER = '''import { pathToFileURL } from "node:url";
const [bundle, cwd, agentDir, sessionId] = process.argv.slice(2);
const pi = await import(pathToFileURL(bundle).href);
const loaded = await pi.discoverAndLoadExtensions([], cwd, agentDir);
const ext = loaded.extensions.find((extension) => extension.path.includes("sinter-session"));
const ctx = { hasUI: false, cwd, sessionManager: { getSessionId: () => sessionId, getSessionFile: () => "" } };
const results = [];
if (ext) {
  for (const handler of ext.handlers.get("session_start") ?? []) await handler({ type: "session_start" }, ctx);
  for (const command of ["python", "echo ok"]) {
    const event = { type: "tool_call", toolCallId: "c1", toolName: "bash", input: { command } };
    for (const handler of ext.handlers.get("tool_call") ?? []) results.push((await handler(event, ctx)) ?? null);
  }
}
process.stdout.write(JSON.stringify({ errors: loaded.errors, found: ext !== undefined, results,
  version: process.env.SINTER_PI_VERSION ?? null, bundleVersion: pi.VERSION ?? null }));
process.exit(0);
'''


@needs_node
def test_real_pi_loader_loads_the_copies(tmp_path):
    """D1 risk: Pi's own loader (the bundle `pi` runs: jiti, no native import) loads index.ts and its guard/ copies
    on this machine, and its alias hands config.ts the bundle's VERSION (D3; no fake package here: T8-m1). No Pi
    installed: skipped, which is unverified, never a pass."""
    bundle = pi_bundle()
    if bundle is None:
        pytest.skip('no Pi on PATH: the real loader is unverified here')
    pi = FakePi(tmp_path, version=None)
    (pi.ext / 'scenario.json').write_text(json.dumps({'start': pi.reply(bound=True)}), encoding='utf-8')
    (tmp_path / 'loader.mjs').write_text(LOADER, encoding='utf-8')
    Path(pi.cwd).mkdir()
    done = subprocess.run([NODE, str(tmp_path / 'loader.mjs'), str(bundle), pi.cwd, str(tmp_path / 'agent'), SID],
                          capture_output=True, text=True, encoding='utf-8', timeout=120, cwd=tmp_path,
                          env={**os.environ, 'PI_SKIP_VERSION_CHECK': '1', 'PI_OFFLINE': '1'})
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out['errors'] == [] and out['found'] is True, out
    assert blocked(out['results'][0], G1) and out['results'][1] is None, out
    assert pi.calls() == [['start', SID, pi.cwd, '']]  # one hook call: the start; none per command
    assert isinstance(out['bundleVersion'], str) and out['bundleVersion'], out
    assert out['version'] == out['bundleVersion'] and pi.env_log()[0][1] == out['bundleVersion'], out
