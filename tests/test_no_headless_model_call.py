"""j116 D6: no Sinter source starts claude's main command in a way that makes a model call. From a tool call there
is no terminal, so `claude` runs a model turn headless with or without -p, and headless Fable bills usage credits
without asking. Allowed: claude's subcommands that call no model, and the usage probe (one `get_usage` control
request, no prompt, no --model)."""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills' / 'sessions' / 'skill'))

import sessions_usage_probe as probe  # noqa: E402

CODE = ('.py', '.ts', '.mts', '.js', '.mjs', '.ps1', '.sh', '.cmd', '.bat')
SKIPPED = ('tests/', 'docs/', 'third-party/', 'benchmark/tests/')
# An argv list or tuple whose first element is a claude program: a quoted name, or a name holding `claude` or
# `program`, not a path join (`claude / 'x'`).
ARGV = re.compile(r"""\[\s*(?:str\(\s*)?(?:['"]claude(?:\.exe)?['"]|\w*(?:claude|program)\w*(?:\([^()\n]*\))?)\s*\)?\s*,"""
                  r"""\s*(?P<rest>[^\n]*)""", re.IGNORECASE)
# A command string: `"claude ...` or a shell line starting with claude.
COMMAND = re.compile(r"""(?:['"]|^\s*(?:&\s*)?)claude(?:\.exe)?\s+(?P<rest>\S[^\n]*)""", re.IGNORECASE | re.MULTILINE)
# j371: a JS/TS template string: `claude ...` (a backtick in a .py docstring or a // comment is prose).
TEMPLATE = re.compile(r'`\s*claude(?:\.exe)?\s+(?P<rest>[^`\n]*)', re.IGNORECASE)
SCRIPT = ('.ts', '.mts', '.js', '.mjs')
# claude's subcommands that call no model; `config` is none (guard G8 CLAUDE_SUBCOMMANDS: it runs as a prompt).
NO_MODEL = re.compile(r"""['"]?(?:plugin|mcp|doctor|update|auth|install|--version|-v|--help|-h)['"\s,]""")
PROBE = ('skills/sessions/skill/sessions_usage_probe.py', '*ARGUMENTS')
# j347 D2: restore's fallback starts claude --resume in a NEW console window (a terminal, no prompt): interactive, no
# model turn until the user types. j531 D4: its argv comes from the harness table: exactly one such call, no other start.
RESUME_FROM_TABLE = ('skills/sessions/skill/sessions_restore.py', "harness_table.resume_argv('claude'")
HARNESS_TABLE = ROOT / 'skills' / 'sessions' / 'skill' / 'harnesses.json'
MODEL_TURN_ITEMS = ('-p', '--print', '--model', '--')  # `--` ends options: what follows is a prompt
TABLE_WORD = re.compile(r'[0-9A-Za-z._-]+|\{id\}')  # one word or the id placeholder; anything else reads as a prompt
# j347 D3: the extension's fallback types claude --resume into a VS Code terminal (a real terminal, no prompt): no model
# turn until the user types. Exactly this sendText line, source and built; any other start still fails.
RESUME_TERMINAL = (('mods/sinter-extension/reopen.ts', "--resume ' + id)"),
                   ('mods/sinter-extension/reopen.js', "--resume ' + id)"))
# j310: the install rehearsal's live child is a model-calling `claude -p` by design: owner-run only (never in
# tests.json), budget-capped, --no-session-persistence. Exactly this argv line in child_argv; any other start fails.
LIVE_CHILD = ('rehearsal/child.py', "'-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',")
# j404: `sessions.py launch` starts an opened session in a real terminal (console window or VS Code terminal tab): first
# run with its name, id, model and one first prompt (no -p), the model checked against the rule (G8's, never Fable)
# before. Exactly this argv line in sessions_launch.py; any other start still fails.
OPEN_LAUNCH = ('skills/sessions/skill/sessions_launch.py',
               "'-n', name, '--session-id', uuid, '--model', model, '--', first_prompt]")
# j404: launch's resume of that session once its transcript exists: no prompt, no model turn until the user types (as
# restore's). Exactly this argv line in sessions_launch.py.
OPEN_RESUME = ('skills/sessions/skill/sessions_launch.py', "'--resume', uuid, '--model', model]")


def sources() -> list[str]:
    listed = subprocess.run(['git', 'ls-files'], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [rel for rel in listed.splitlines() if rel.endswith(CODE) and not rel.endswith('.d.ts')
            and not rel.startswith(SKIPPED) and '/tests/' not in rel and '/test/' not in rel
            and not rel.endswith(('.test.ts', '.test.js'))]


def starts(rel: str, text: str) -> list[str]:
    """Each claude main-command start in a file's text: `file:line: text`."""
    found = []
    for pattern in (ARGV, COMMAND, TEMPLATE):
        if pattern is TEMPLATE and not rel.endswith(SCRIPT):
            continue
        for match in pattern.finditer(text):
            rest = match.group('rest') + (' ' if pattern is TEMPLATE else '')  # the template's end closes a word
            if (NO_MODEL.match(rest) or (rel, rest.split(']')[0].strip()) == PROBE
                    or (rel, rest.strip()) in RESUME_TERMINAL or (rel, rest.strip()) in (LIVE_CHILD, OPEN_LAUNCH, OPEN_RESUME)):
                continue
            if pattern is COMMAND and not re.match(r"""-|['"]""", rest):
                continue  # prose ("claude did not start"), not a command
            if pattern is TEMPLATE:
                start = text.rfind('\n', 0, match.start()) + 1
                if text[start:match.start()].lstrip().startswith(('//', '*', '/*')):
                    continue  # a comment naming the command
                if not re.match(r"""-|['"$]""", rest):
                    continue  # prose, not a command
            if pattern is ARGV and 'claude' not in match.group(0).lower() and rel != PROBE[0]:
                continue  # a `program` that is no claude
            line = text.count('\n', 0, match.start()) + 1
            found.append(f'{rel}:{line}: {match.group(0).strip()[:100]}')
    return found


def test_no_sinter_source_starts_a_model_calling_claude():
    found = [hit for rel in sources() for hit in starts(rel, (ROOT / rel).read_text(encoding='utf-8', errors='replace'))]
    assert not found, 'headless claude bills Fable credits without asking: ' + '; '.join(found)


def test_the_scan_catches_a_start_with_or_without_print():
    for text in ("run(['claude', '-p', 'hi'])", 'run([claude_program(env), "do it"])', "os.system('claude -p hi')",
                 '& claude --model fable "go"', "subprocess.run(['claude.exe', '--print'])",
                 "run(['claude', 'config', 'x'])"):  # M4: `config` is no subcommand (G8): a prompt
        assert starts('x.py', text), text
    for text in ("run([claude, 'plugin', 'validate', x])", "run([str(local_bin), '--version'])", "[claude / 'CLAUDE.md']",
                 "f'claude did not start: {error}'", '`claude -p` in a docstring'):
        assert not starts('x.py', text), text


def test_the_scan_catches_a_start_in_a_template_string():
    # j371: JS/TS backtick template strings
    for text in ("execSync(`claude -p ${prompt}`)", "spawn(`claude --model fable ${x}`)", "exec(`claude ${prompt}`)"):
        assert starts('x.ts', text), text
        assert starts('x.js', text), text
    for text in ("// A headless `claude -p` run is screened in sessions.py", " * `claude -p` in a doc comment",
                 "exec(`claude --help`)", "`claude did not start`"):
        assert not starts('x.ts', text), text
    assert not starts('x.py', "execSync(`claude -p ${prompt}`)")  # a .py backtick: docstring prose


def test_each_resume_exception_matches_exactly_once_in_its_file():
    for rel, rest in (*RESUME_TERMINAL, LIVE_CHILD, OPEN_LAUNCH, OPEN_RESUME):
        text = (ROOT / rel).read_text(encoding='utf-8')
        hits = [m for pattern in (ARGV, COMMAND) for m in pattern.finditer(text) if m.group('rest').strip() == rest]
        assert len(hits) == 1, f'{rel}: {len(hits)} copies of the allowed resume line'


def test_restore_starts_claude_only_through_the_harness_table():
    rel, call = RESUME_FROM_TABLE
    text = (ROOT / rel).read_text(encoding='utf-8')
    assert text.count(call) == 1, f'{rel}: {text.count(call)} calls of {call}'
    assert not starts(rel, text)


def test_table_command_lines_start_no_model_turn():
    harnesses = json.loads(HARNESS_TABLE.read_text(encoding='utf-8'))['harnesses']
    lines = [(name, key, entry['resume'][key]) for name, entry in harnesses.items() for key in ('argv', 'picker')
             if entry['resume'][key] is not None]
    assert lines, 'no command line in the harness table'
    for name, key, line in lines:
        for item in line:
            assert item not in MODEL_TURN_ITEMS and not item.startswith(('--model=', '--print=')), (name, key, item)
            assert TABLE_WORD.fullmatch(item), f'{name} {key}: {item!r} reads as a prompt'


def test_the_terminal_resume_exception_is_that_one_line_in_that_one_file():
    allowed = "terminal.sendText('claude --resume ' + id)"
    assert not starts('mods/sinter-extension/reopen.ts', allowed)
    assert starts('mods/sinter-extension/board.ts', allowed)
    for text in ("terminal.sendText('claude --resume ' + id + ' -p hi')", "terminal.sendText('claude -p ' + id)"):
        assert starts('mods/sinter-extension/reopen.ts', text), text


def test_the_live_child_exception_keeps_no_session_persistence():
    text = (ROOT / LIVE_CHILD[0]).read_text(encoding='utf-8')
    body = text[text.index('def child_argv('):text.index('return argv', text.index('def child_argv('))]
    assert LIVE_CHILD[1] in body and "'--no-session-persistence'" in body
    assert starts('rehearsal/stage.py', '[str(claude), ' + LIVE_CHILD[1])  # that line elsewhere still fails


def test_open_launch_exception_with_dash_p_still_fails():
    for rel, rest in (OPEN_LAUNCH, OPEN_RESUME):
        assert not starts(rel, '[claude_program, ' + rest)
        assert starts('skills/sessions/skill/sessions_open.py', '[claude_program, ' + rest)  # that line elsewhere fails
    for text in ("[claude_program, '-p', '-n', name, '--session-id', uuid, '--model', model, '--', first_prompt]",
                 "[claude_program, '-n', name, '--session-id', uuid, '--model', model, '-p', '--', first_prompt]",
                 "[claude_program, '--resume', uuid, '--model', model, '-p', first_prompt]",
                 "[claude_program, '-p', first_prompt]"):
        assert starts(OPEN_LAUNCH[0], text), text


def test_the_usage_probe_makes_no_model_call():
    assert '--model' not in probe.ARGUMENTS
    request = json.loads(probe.REQUEST)
    assert request['type'] == 'control_request' and request['request']['subtype'] == 'get_usage'
