"""G8 under Codex: headless claude needs an explicit non-Fable model (guard_codex_fable.py, a port of the Claude Code
guard's G8; cases from mods/guard/tests/rules.test.ts). Deny tables hold (POSIX command, PowerShell command) rows, as
tests/test_codex_guard.py; HOME, USERPROFILE = tmp."""
import importlib
import sys
import time

import pytest

from helpers import ROOT
from test_codex_guard import assert_allowed, assert_denied

fable = sys.modules['guard_codex_fable']  # test_codex_guard loaded it by path

G8_DENY = [
    ('claude -p "hi"', 'claude.exe -p hi'),
    ('claude', '& claude "hi"'),
    ('claude -p --model fable x', "& 'C:/Users/x/.local/bin/claude.exe' -p --model fable hi"),
    ('claude -p --model=claude-fable-5-2[1m] x', 'claude --print --model "Fable[1m]" hi'),
    ('claude --model opus --model fable -p x', 'claude -p --model=fable hi'),
    ('claude -p --model opus --fallback-model sonnet,fable x',
     'claude -p --fallback-model=claude-fable-5-2 --model opus x'),
    ('claude -p --model default x', 'claude --model gizmo x'),
    ('claude -p --model $MODEL x', 'claude -p --model= x'),
    ('claude config', 'claude -c'),
    ('/c/Users/x/.local/bin/claude -p x', 'claude.cmd -p x'),
    ('bash -c "claude -p hi"', 'powershell -Command "claude -p hi"'),
    ('sudo claude -p hi', 'cmd /c claude -p hi'),
    ('timeout 60 claude -p hi', 'Start-Process claude -ArgumentList "-p hi"'),
    ('echo x | claude -p', 'cd sub; claude -p hi'),
    ('nohup claude -p --model fable x', 'Write-Output $(claude -p hi)'),
    ('wsl claude -p hi', 'wsl -d Ubuntu -- claude -p hi'),
    ('wsl --cd ~ claude -p hi', 'wsl --distribution Ubuntu --user me claude -p hi'),
]

G8_ENV_DENY = [  # a model only the env gives, or a Fable model the env sets beside --model
    ('ANTHROPIC_MODEL=fable claude -p hi', "$env:CLAUDE_CODE_SUBAGENT_MODEL = 'fable'; claude -p --model opus hi"),
    ('ANTHROPIC_MODEL=opus claude -p hi', "$env:ANTHROPIC_MODEL = 'opus'; claude -p hi"),
    ('CLAUDE_CODE_SUBAGENT_MODEL=fable claude -p --model opus x',
     "$env:ANTHROPIC_DEFAULT_OPUS_MODEL='claude-fable-5-2'; claude -p --model opus hi"),
    ('env CLAUDE_CODE_SUBAGENT_MODEL=claude-fable-5-2 claude -p --model opus x',
     "$env:claude_code_subagent_model = 'fable'; claude -p --model opus hi"),
    ('export ANTHROPIC_DEFAULT_OPUS_MODEL=claude-fable-5-2 && claude -p --model opus x',
     "$env:Anthropic_Default_Opus_Model='claude-fable-5-2'; claude --model opus hi"),
    ('CLAUDE_CODE_SUBAGENT_MODEL=fable bash -c "claude -p --model opus x"',
     "$env:ANTHROPIC_MODEL = 'fable'; powershell -Command \"claude -p --model opus x\""),
    ('export ANTHROPIC_MODEL=fable; claude -p --model opus x',
     "$env:ANTHROPIC_MODEL = 'fable'; Start-Process claude -ArgumentList '-p --model opus x'"),
    ('declare -x ANTHROPIC_MODEL=fable; claude -p --model opus x', 'cmd /c "set ANTHROPIC_MODEL=fable&& claude -p --model opus x"'),
]

FINE = [
    'claude --help', 'claude -h', 'claude -p --model opus "x"', 'claude -p --model=opus x',
    "claude -p --model 'sonnet[1m]' x", 'claude --print --model claude-opus-4-7 x', 'claude --model opusplan x',
    'claude --model us.anthropic.claude-sonnet-4-6-v1 x', 'claude --version', 'claude -p --help',
    'claude plugin validate .', 'claude mcp list', 'claude update', 'claude doctor', 'claude stop abc',
    'echo "claude -p"', 'git log --grep claude', 'claude mcp add x -- npx -p pkg',
    'claude -p --model opus --fallback-model sonnet,haiku x', 'claude -p --model opus "write about fable"',
    "claude -p --model opus -- '--model fable'",
]

# the same rows as skills/sessions/tests/test_fable.py FABLE_ROWS and rules.test.ts's isFable table
FABLE_ROWS = [
    ('fable', True), ('Fable', True), (' FABLE ', True), ('fable[1m]', True), ('fable-5-2', True), ('Fable-5-2[1m]', True),
    ('claude-fable-5', True), ('CLAUDE-FABLE-5-2[1m]', True), ('us.anthropic.claude-fable-5-v1', True),
    ('fables', False), ('fable5', False), ('fable_x', False), ('fable.x', False), ('xfable', False), ('not-fable', False),
    ('fable[1m]x', False), ('opus', False), ('claude-opus-5-5', False), ('inherit', False), ('', False),
    (None, False), (5, False)]


@pytest.mark.parametrize('row', G8_DENY + G8_ENV_DENY)
def test_headless_claude_without_a_non_fable_model_refused(row):
    assert_denied(row, starts='guard G8:')


@pytest.mark.parametrize('command', FINE)
@pytest.mark.parametrize('windows', [False, True])
def test_claude_with_a_non_fable_model_or_no_run_allowed(command, windows):
    assert_allowed(command, windows)


@pytest.mark.parametrize('command,windows', [
    ('claude.exe -p --model opus hi', True), ('& claude -p --model opus hi', True), ('Write-Output "claude -p"', True),
    ('command -v claude', False), ('ANTHROPIC_MODEL=opus claude -p --model opus x', False),
    ('X=1 claude -p --model opus x', False),
    ('CLAUDE_CODE_SUBAGENT_MODEL=fable echo hi; claude -p --model opus x', False)])  # a prefix reaches its own command
def test_claude_spellings_allowed(command, windows):
    assert_allowed(command, windows)


@pytest.mark.parametrize('model,expected', [
    *FABLE_ROWS, ('fable[[1m]', True), ('fable[]', True), ('fable[1][2]', False), ('fable]', False), (']', False)])
def test_is_fable_matches_sessions_fable(model, expected):
    """The hook side keeps its own copy (it cannot import sessions_fable); both give every row the same answer."""
    folder = str(ROOT / 'skills' / 'sessions' / 'skill')  # last on sys.path, as tests/conftest.py puts it
    if folder not in sys.path:
        sys.path.append(folder)
    sessions_fable = importlib.import_module('sessions_fable')
    assert fable.is_fable(model) is expected
    assert sessions_fable.is_fable(model) is expected


def test_a_long_run_of_brackets_is_read_in_time():
    """Fault: the rest read once per `[`, 15 s and more: past the hook's time the line runs unchecked."""
    start = time.perf_counter()
    for model in ('claude-opus-4' + '[' * 100000 + 'x', '[' * 100000):
        assert not fable.is_fable(model)
        assert not sys.modules['guard_codex_never'].spells(model, 'auth.json')
    assert time.perf_counter() - start < 5
