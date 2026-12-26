"""Sinter's guard for Antigravity: a PreToolUse hook on run_command and FILE_TOOLS (stdlib only, Python 3.10+).
Reads the hook payload on stdin. Objection -> prints {"decision": "deny", "reason": ...}; otherwise nothing (never
"allow": that could skip Antigravity's own approval prompt). Always exits 0. POSIX shell on Linux/macOS; on Windows
the agent's shell is PowerShell (cmd also parsed): windows_segments splits it; G5 there reads Get-ChildItem
-Recurse and its aliases, dir /s, where /r and Windows paths (guard_windows.py; G5's POSIX search there too).
Rules: G1 python with no program (its prompt prints errors without end on a console-less call), G5 recursive search
of a whole drive or home folder. Ported from mods/guard/hooks/rules.ts and drivesearch.ts; the mod is unchanged.
G7 sessions.py: only `ag <verb>` and the inbox verbs (inbox, send --external, external with no argument beyond
flags); G9 no agentapi, no agy beyond --version/--help, on every platform: agentapi is reachable from the agent's shell.
G10 (guard_claudefiles.py) no command naming Claude's login file, history or account file (port of
mods/guard/hooks/claudefiles.ts; its raw half needs no parse and no guard_windows.py, judged first in hook_output).
G11 (guard_toolfiles.py) no command naming another tool's login or chat records (port of mods/guard/hooks/toolfiles.ts),
beside G10; not a profile's own_records.
A file tool's path: G10 and G11 alone, judged as `cat`'s word is, a search's as `rg`'s (G5 too); a link is not followed,
as in a command.
G2-G4 (guard_git.py, shared with Codex): whole-tree add, commit without own paths, discard or shared-branch
move, in a tree set up for /sessions only (the mod's rule: `.claude/rules/sessions.md` at the tree's root or above),
from the payload's folder (none: only absolute -C or cd judged); scratch repos below the temp folder and every linked
worktree left alone (ref rules kept); Codex's security extras off. There too, G7: a push that skips the pre-push scan in
an autonomous project.
guard_requests.py: Codex's plain-read test and bash unquoting. guard_shell.py: the POSIX parse (newlines, heredocs,
comments, substitutions as bash reads them; every reading judged), on guard_lexer.py's shlex. The parts load by path at
import; one missing or broken -> every call denied, naming it.
Not here (owner 2026-12-17, the guard cut): the session-identity env check and the board request folder / Pi budget
rule; their text matching refused ordinary work, and a sandbox or sessions.py's own checks hold that line.
Profile: judge's per-harness policy (G7 verbs and text, reinstall text, extra raw and segment rules); AG =
the rules above, the default.
Allow on doubt: anything unparsed, unknown or unreadable (variables, scripts' own walks, heredoc bodies but the
substitutions an unquoted delimiter's body runs) passes."""
import importlib.util
import json
import ntpath
import os
import posixpath
import re
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


# Antigravity runs a command unchecked once its hook is past hooks.json's `timeout` (a test pins this below it). The rest
# is for Python's start and the answer. Blind where Python itself starts later (a stalled machine).
ANSWER_SECONDS = 4.0
LATE_TEXT = (f'guard: this line was not checked within {ANSWER_SECONDS:g} seconds, so it did not run. Split it into '
             'shorter commands; write a long file with the file tool. A short line refused this way: the computer is '
             'busy, try again. A file refused this way: the same.')


def _refuse_late(answered):
    """The refusal when the check is not done in time; answered: the lock whoever answers first keeps."""
    if answered.acquire(blocking=False):
        try:
            print(json.dumps({'decision': 'deny', 'reason': LATE_TEXT}), flush=True)
        finally:
            os._exit(0)  # the check is still running in the main thread


def _answer_in_time():
    """Starts the clock; the lock to take before answering. No thread to be had: judged without a clock."""
    answered = threading.Lock()
    late = threading.Timer(ANSWER_SECONDS, _refuse_late, (answered,))
    late.daemon = True
    try:
        late.start()
    except RuntimeError:
        pass
    return answered


if __name__ == '__main__':
    ANSWERED = _answer_in_time()  # before the parts load: that time counts too


def _load_sibling(name):
    """<name>.py beside this file, by path (never sys.path or the cwd), into sys.modules for the imports below."""
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f'{name}.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.modules[name] = module


# F1: a half-written plugin (no guard_windows.py yet) must not raise here: a hook that exits non-zero blocks every
# Antigravity command (Gate L1). Missing -> DIALECT_LOADED False -> hook_output prints nothing = allowed.
try:
    _load_sibling('guard_windows')
    from guard_windows import (  # noqa: F401 (windows_segments: the tests' entry point)
        TEXT_COMMANDS, WHITESPACE, WIN_LOCATION, _cmd_programs, _joined, _powershell_programs,
        _windows_parse, agentapi_refusal, program_name, windows_drive_path, windows_location,
        posix_recursive, windows_search_roots, windows_segments, WINDOWS_SEARCHES,
        MAX_DEPTH, drive_path, search_refusal)  # G5 (split out); _drive_search below calls search_refusal
    DIALECT_LOADED = True
except Exception:
    DIALECT_LOADED = False

# G10 in guard_claudefiles.py; guard_requests.py (Codex's plain-read test, bash unquoting) imports the first's glob and
# token helpers: loads second; guard_lexer.py (linear shlex) and guard_reader.py (the bash reader's text pass) before
# guard_shell.py (the POSIX parse), which imports the first's quoting helpers, the lexer and the text pass. Fail closed,
# unlike F1: one missing or broken -> PART_MISSING, and hook_output and judge deny every call with it, the raw half
# included. The install writes them before guard.py, removes them after. guard_git_tree, guard_git_refs, guard_git
# (G2-G4, shared with Codex) last, in that order: guard_git takes the other two from sys.modules.
PARTS = ('guard_names', 'guard_claudefiles', 'guard_toolfiles', 'guard_requests', 'guard_lexer', 'guard_reader',
         'guard_shell', 'guard_git_tree', 'guard_git_refs', 'guard_git')
REINSTALL = 'reinstall Sinter for Antigravity (`python sinter.py install --harness antigravity --apply`)'


def _part_text(name, reinstall=REINSTALL):
    return f'guard: {name}.py beside guard.py is missing or broken, so every call it checks is refused: {reinstall}.'


def _part_missing():
    """Loads PARTS in order: None, or the name of the first one missing or broken."""
    for name in PARTS:
        try:
            _load_sibling(name)
        except Exception:
            return name
    return None


# Re-exported for callers and tests; new code imports from the part itself. A part lacking one of these names (an
# older or renamed copy) is broken too: ImportError -> MISSING_PART, never a traceback and exit 1 (review M1).
# MISSING_PART = the part's name; the deny text is built per profile at call time (part_missing_text).
MISSING_PART = _part_missing()
if MISSING_PART is None:
    try:
        from guard_names import SIZE_TEXT, TIME_TEXT, line_named, then_names  # an old copy lacks them: broken
    except ImportError:
        MISSING_PART = 'guard_names'
if MISSING_PART is None:
    try:
        from guard_claudefiles import (  # noqa: F401
            CLAUDE_FILE_TEXTS, _tokens_of, claude_file, claude_file_refusal, claude_redirect_refusal,
            claude_text_refusal, claude_words_refusal, ansi_c, bash_for_shlex, bash_spelling, file_hint,
            folder_named_after, names_claude, names_on, redirect_targets)
    except ImportError:
        MISSING_PART = 'guard_claudefiles'
if MISSING_PART is None:
    try:
        from guard_toolfiles import (
            FOLDER_MOST, folders_at, growth_left, held_after, tool_redirect_refusal, tool_targets, tool_text_refusal,
            tool_words_refusal)
    except ImportError:
        MISSING_PART = 'guard_toolfiles'
if MISSING_PART is None:
    try:
        from guard_requests import _bash_unquoted, _plain_read  # noqa: F401 (what Codex uses: lacking one = broken)
    except ImportError:
        MISSING_PART = 'guard_requests'
if MISSING_PART is None:
    try:
        from guard_lexer import LinearShellLexer  # noqa: F401 (Codex's parse and the lexer tests read it here)
    except ImportError:
        MISSING_PART = 'guard_lexer'
if MISSING_PART is None:
    try:
        from guard_reader import read_bash  # noqa: F401 (guard_shell's text pass: lacking it = broken)
    except ImportError:
        MISSING_PART = 'guard_reader'
if MISSING_PART is None:
    try:
        from guard_shell import (  # noqa: F401 (Codex's parse reads the plain parse's names from here)
            FD_BEFORE_REDIRECT, REDIRECTS, SEPARATORS, STDIN_REDIRECTS, SUBSTITUTED, plain_segments, readings, segments)
    except ImportError:
        MISSING_PART = 'guard_shell'
if MISSING_PART is None:
    try:
        from guard_git_refs import (  # noqa: F401 (what guard_git calls at run time: lacking one = broken)
            Earlier, REF_SUBS, SWITCH_ROUTE, folded, g4_plumbing, private_index, read_tree_options, read_tree_rule,
            ref_rule, shared_head)
    except ImportError:
        MISSING_PART = 'guard_git_refs'
if MISSING_PART is None:
    try:
        from guard_git import git_rule  # G2-G4 (AG profile's context rule)
    except ImportError:
        MISSING_PART = 'guard_git'
PART_MISSING = _part_text(MISSING_PART) if MISSING_PART else None  # AG's text: hook_output's check

ARG_KEYS = ('command', 'CommandLine', 'commandLine', 'cmd')
CWD_KEYS = ('Cwd', 'cwd')
# hooks.json's matcher names these beside run_command (a test holds the two equal). read_file, write_file, edit_file:
# agy 1.6.4's; the rest are its docs' and 1.5's names. find_by_name and list_dir give names alone: not judged.
FILE_TOOLS = ('read_file', 'view_file', 'write_file', 'edit_file', 'write_to_file', 'replace_file_content',
              'multi_replace_file_content', 'grep_search')
FILE_SEARCH = 'grep_search'
FILE_KEYS = ('path', 'targetfile', 'absolutepath', 'filepath', 'searchpath')  # in small letters, without `_`
PYTHON_NAME = re.compile(r'^((python|pypy)[0-9.]*w?|py)$')
PYTHON_FLAGS = set('bBdEOPqsSuvxI')
SESSIONS_SCRIPT = 'sessions.py'
SCRIPTS_MOST = 64  # script words judged in one command: each reads the words after it
SESSIONS_SPELLED = re.compile(r'sessions\.py(?:[. :]+|:.*\$.*)\Z', re.S)  # what Windows opens as it (guard_names.py)
HEREDOCS = {'<<', '<<<'}  # Codex's parse reads it here, with the plain parse's other sets


def command_of(payload):
    """(command, cwd) from the hook payload; None for any other shape."""
    if not isinstance(payload, dict):
        return None
    call = payload.get('toolCall')
    args = call.get('args') if isinstance(call, dict) else None
    if not isinstance(args, dict):
        return None
    command = next((args[key] for key in ARG_KEYS if isinstance(args.get(key), str)), None)
    return None if command is None else (command, _folder_of(payload, args))


def file_call_of(payload):
    """(the paths, cwd, whether it searches) from a file tool's payload; None for any other call."""
    call = payload.get('toolCall') if isinstance(payload, dict) else None
    if not isinstance(call, dict) or call.get('name') not in FILE_TOOLS:
        return None
    args = call['args'] if isinstance(call.get('args'), dict) else {}
    named = [value for key, value in args.items()
             if key.replace('_', '').lower() in FILE_KEYS and isinstance(value, str)]
    paths = dict.fromkeys(path for value in named for path in (value, value.strip()) if path)
    return list(paths), _folder_of(payload, args), call['name'] == FILE_SEARCH


def _folder_of(payload, args):
    cwd = next((args[key] for key in CWD_KEYS if isinstance(args.get(key), str)), None)
    if cwd is None and isinstance(payload.get('cwd'), str):
        cwd = payload['cwd']
    if cwd is None:
        workspaces = payload.get('workspacePaths')
        if isinstance(workspaces, list) and workspaces and isinstance(workspaces[0], str):
            cwd = workspaces[0]
    return cwd


def python_refusal(argv, stdin, windows=False):
    """G1: an interpreter started with no program opens a prompt the call cannot answer."""
    name = program_name(argv[0], windows)
    if not PYTHON_NAME.match(name):
        return None
    index = 1
    if name == 'py':
        if any(arg in ('-0', '-0p', '--list', '--list-paths') for arg in argv[1:]):
            return None
        while index < len(argv) and (re.match(r'^-[0-9]', argv[index]) or argv[index].startswith('-V:')):
            index += 1
    program = False
    interactive = False
    while index < len(argv):
        arg = argv[index]
        if arg == '-':
            break
        if arg == '--':
            program = index + 1 < len(argv)
            break
        if arg.startswith('--'):
            if re.match(r'^--(version|help(-env|-xoptions|-all)?)$', arg):
                return None
            if arg == '--check-hash-based-pycs':
                index += 2
                continue
            return None
        if arg.startswith('-') and len(arg) > 1:
            done = False
            for position in range(1, len(arg)):
                letter = arg[position]
                if letter in 'cm':
                    program = True
                    done = True
                    break
                if letter in 'WX':
                    if position == len(arg) - 1:
                        index += 1
                    break
                if letter in 'hV?':
                    return None
                if letter == 'i':
                    interactive = True
                elif letter not in PYTHON_FLAGS:
                    return None
            if done:
                break
            index += 1
            continue
        program = True
        break
    if stdin or (program and not interactive):
        return None
    what = 'its interactive prompt (-i)' if program else 'no program'
    shown = ' '.join(argv)[:60]
    return (
        f'guard G1: `{shown}` starts Python with {what}. A tool call has no console, so Python\'s prompt prints '
        'errors without end (one such call wrote 266 GB). Give it a program: `python -c "..."`, '
        '`python -m <module>`, a script file, or a heredoc on stdin (`python - <<\'EOF\'`).')


def _drive_search(argv, cwd, home, dialect=False, host_windows=None):
    """G5 alone in a guard: a bug in it means no G5 refusal, never the other rules skipped (j396 M6)."""
    try:
        return search_refusal(argv, cwd, home, dialect, host_windows)
    except Exception:  # noqa: BLE001 -- any bug in G5 fails open for G5 only
        return None


SHELL_RUNNERS = {'sh', 'bash', 'zsh', 'dash', 'ksh', 'pwsh', 'powershell', 'su'}
SHELL_COMMAND_FLAG = re.compile(r'^(-[a-zA-Z]*c[a-zA-Z]*|--command|-Command)$')
VERB_WORD = re.compile(r'^[a-z][a-z0-9-]*$')


@dataclass(frozen=True)
class Profile:
    """One harness's policy on the shared rules. sessions_allowed(verb, rest) -> G7 lets the verb run, else
    sessions_text; reinstall names the harness's reinstall command in part/dialect deny texts; raw_rules(command, cwd,
    home, windows) run on the raw text after G10, before any parse; segment_rules(argv, windows) run on every
    command, runner programs included; context_segment_rules(argv, windows, cwd, home, before) too, cwd = the
    payload's, before = argvs run earlier on the line (inner: outer earlier, the runner, inner earlier; piped: none, cwd
    None); dialect_required: no guard_windows.py -> every call denied (fail closed). parse(text, dialect) replaces
    the line parsers (dialect False POSIX, True PowerShell, 'cmd'); unparsed_text: deny text for a line it cannot read
    (None: allowed, AG); agentapi: G9 (agentapi, agy) judged, AG's own rule (Codex: off); judge_seconds: the time
    judge() has for one line, below its hook's; own_records: (tool, name) of
    the chat records G11 leaves free, the harness working in them."""
    name: str
    reinstall: str
    sessions_allowed: Callable[[str, list[str]], bool]
    sessions_text: str
    raw_rules: tuple[Callable[[str, str, str, bool], str | None], ...] = ()
    segment_rules: tuple[Callable[[list[str], bool], str | None], ...] = ()
    dialect_required: bool = False
    context_segment_rules: tuple[Callable[..., str | None], ...] = ()
    parse: Callable[[str, bool | str], list | None] | None = None
    unparsed_text: str | None = None
    agentapi: bool = True
    judge_seconds: float = 3.0  # below ANSWER_SECONDS: the rest is for loading the parts
    own_records: tuple[tuple[str, str], ...] = ()


def parse_line(text, dialect, profile):
    """[(argv, stdin)] for one line in its dialect (False POSIX, True PowerShell, 'cmd'), by the profile's parser."""
    if profile.parse is not None:
        return profile.parse(text, dialect)
    return _windows_parse(text, dialect == 'cmd') if dialect else segments(text)


_memo = None  # within one judge() pass (FR-M2): a text's readings, a runner program's verdict; None outside judge()
_pass = None  # judge()'s pass: 'plain' = main's parse at every depth, 'reader' = every bash reading (None: same),
# 'stays' = the reader's again with a cd of too many operands not followed (J-M3)
_too_many_operands = False  # the reader pass met such a cd
_extras = True  # j590's additions: the j590 reader's readings, RR-M5, J-M3; off = aa6ff618's passes, exactly (RR-C1)
# within _judge(): the raw line's redirect_targets (G10) and tool_targets (G11), and the folders they were judged from
_targets = {'words': [], 'tool_words': []}
_g11 = None  # judge()'s passes: False = every rule but G11, True = G11 alone; None (outside judge()): all of them
_g11_free = set()  # what G11 let by in its passes before: most repeat the line's text and its commands' words
_parses = {}  # the line's parses _written_verdict() made, for G11's passes: a key's first word is one of PARSES
PARSES = ('plain', 'readings', 'readings j590', 'readings j668')
_deferred = None  # within judge(): RR-M5's first refusal in this pass, given only when main's rules refuse nothing (M1)
_deadline = None  # time.monotonic() past which judge()'s passes stop (R2-I2), by the profile's judge_seconds
_ran_out = False  # a pass stopped at _deadline, whoever caught it


class _BudgetSpent(Exception):
    """A pass of judge() ran past its deadline."""


def _check_budget():
    """Every pass but pass 1 (main's plain parse, extras off) and G11's plain one on the line as written stops at the
    deadline (RR-C1)."""
    whole = _pass == 'plain' and (not _extras or (_g11 and not names_on()))
    if _pass is not None and not whole and time.monotonic() > _deadline:
        global _ran_out
        _ran_out = True
        raise _BudgetSpent()


def _memoized(key, compute):
    """compute() once per key within one judge(): each outer reading meets the same runner program again."""
    if _memo is None:
        return compute()
    if key not in _memo:
        _memo[key] = compute()
    return _memo[key]


def line_readings(text, dialect, profile):
    """Each reading of one line, all judged (a refusal in any stands): bash's readings() (j524) for POSIX text under a
    profile with no parser of its own, once per text within one judge(): aa6ff618's, then (_extras) the j590 reader's
    after them; else parse_line's one (None: unparsed). The budget is checked before each reader parse (I1)."""
    if dialect or profile.parse is not None:
        return [parse_line(text, dialect, profile)]
    if _pass == 'plain':
        return _memoized(('plain', text), lambda: [plain_segments(text)])
    _check_budget()
    if _pass == 'j668':  # judge()'s j668 pass: the j668 reader's readings only (passes 2a and 2b judged the rest)
        return _memoized(('readings j668', text), lambda: readings(text, 'j668', _check_budget))
    found = _memoized(('readings', text), lambda: readings(text, check=_check_budget))
    if not _extras:
        return found
    return _memoized(('readings j590', text),
                     lambda: found + [each for each in readings(text, True, _check_budget) if each not in found])


def _ag_sessions_allowed(verb, rest):
    """G7 for Antigravity: `ag <verb>`, inbox (any args), send with --external, `external` with flags only, bare `busy`
    (owner 2026-12-16)."""
    if verb in ('inbox', 'ag'):
        return True
    if verb == 'send' and any(arg == '--external' or arg.startswith('--external=') for arg in rest):
        return True
    if verb == 'busy':
        return not rest
    return verb == 'external' and all(arg.startswith('-') for arg in rest)


def ag_git_rule(argv, windows, cwd, home, before):
    """G2-G4 for Antigravity: guard_git.git_rule from the payload's folder, the mod's accident rules only (security
    off). No folder (none given, piped text): only a target named absolutely is judged."""
    return git_rule(argv, windows, cwd, before, home, security=False)


AG = Profile(
    name='ag', reinstall=REINSTALL, sessions_allowed=_ag_sessions_allowed,
    sessions_text=('guard G7: from this harness sessions.py runs only `ag <verb>`, `inbox --external NAME`, `send '
                   '--external NAME --to SESSION --text-file FILE`, `external` (the list) and bare `busy`. Anything '
                   'else belongs to a Claude Code session or the user.'),
    context_segment_rules=(ag_git_rule,), own_records=(('Antigravity', 'brain'),))


def part_missing_text(profile):
    """Deny text for a missing or broken part (j436), naming the profile's reinstall command; None when all loaded."""
    return _part_text(MISSING_PART, profile.reinstall) if MISSING_PART else None


def broken_text(profile):
    return ('guard: guard_windows.py beside guard.py is missing or broken, so every command is refused: '
            + profile.reinstall + '.')


def segment_rule_refusal(argv, windows, profile):
    """The profile's segment rules on one command: the first deny text, or None."""
    return next((text for rule in profile.segment_rules if (text := rule(argv, bool(windows)))), None)


def context_rule_refusal(argv, windows, profile, context):
    """The profile's context rules on one command; context = (payload cwd, home, earlier argvs) or None."""
    cwd, home, before = context or (None, None, ())
    return next((text for rule in profile.context_segment_rules
                 if (text := rule(argv, bool(windows), cwd, home, before))), None)


def sessions_refusal(argv, windows=False, profile=AG):
    """G7: this harness runs only the sessions.py verbs its profile allows (AG: `ag <verb>`, inbox, send with
    --external, external listing).
    The script is each word ending in sessions.py, whatever precedes it (env assignments, env, python flags,
    sudo, xargs...); the verb is the next word that is not a flag. A word that is no verb (`tests/x.py`, `$VERB`)
    is doubt: allowed. No word after it: refused only when the script is run (first word, or after python). More
    than SCRIPTS_MOST such words: refused."""
    scripts = _sessions_scripts(argv, windows)
    if len(scripts) > SCRIPTS_MOST:
        return profile.sessions_text
    return next((text for script, runs in scripts for args in _passed_words(argv[script + 1:])
                 if (text := _verb_refusal(args, runs, profile))), None)


def _passed_words(args):
    """args, and as the script may get them: PowerShell splits at an unquoted comma, cmd and it drop empty words."""
    passed = [part for arg in args for part in ([arg] if WHITESPACE.search(arg) else arg.split(',')) if part]
    return [args, passed] if passed else [args]


def _verb_refusal(args, runs, profile):
    """sessions_refusal for the words after the script."""
    verb_at = next((index for index, arg in enumerate(args) if not arg.startswith('-')), None)
    if verb_at is None:
        if args or not runs or profile.sessions_allowed('', []):
            return None
    else:
        verb, rest = args[verb_at], args[verb_at + 1:]
        if not VERB_WORD.match(verb) or profile.sessions_allowed(verb, rest):
            return None
    return profile.sessions_text


def _sessions_scripts(argv, windows):
    """[(script word index, surely run)] for G7, each judged (`python -W sessions.py real/sessions.py land`): a word
    ending sessions.py (a Windows path in a POSIX program too, T3-N1); after python, F-4: `-m`/`-Im`/`-m<name>` naming
    a dotted module holding `sessions`, or a `-c` program importing it (-> the end: judged as no verb)."""
    found, python_at = [], None  # the first python word
    for index, arg in enumerate(argv):  # any case: a disk may ignore it (macOS too)
        if python_at is None and PYTHON_NAME.match(program_name(arg, windows)):
            python_at = index
        name = (ntpath if windows or ntpath.sep in arg else posixpath).basename(arg).lower()
        name = re.sub(r'^[a-z]:', '', name)  # `C:sessions.py` handed to a POSIX shell on Windows
        if name == SESSIONS_SCRIPT or SESSIONS_SPELLED.match(name):
            found.append((index, index == 0 or bool(PYTHON_NAME.match(program_name(argv[index - 1], windows)))))
            continue
        flag = re.match(r'^-[bBdEOPqsSuvxI]*([mc])(.*)$', arg, re.S)
        if not flag or python_at is None:
            continue
        value = flag.group(2) or (argv[index + 1] if index + 1 < len(argv) else '')
        if flag.group(1) == 'm' and 'sessions' in value.lower().split('.'):
            found.append((index + (not flag.group(2)), True))
        if flag.group(1) == 'c' and re.search(r'\bsessions\b', value) and re.search(r'import|runpy|exec', value):
            found.append((len(argv), True))
    return found


def windows_programs(argv):
    """[(program text, dialect)] handed to another shell or run as a script block: powershell/pwsh, iex, an unquoted
    `{ ... }` (`& { }`, `% { }`, ForEach-Object: T3-N3) -> True; cmd /c -> 'cmd'; bash -c -> False (POSIX). argv is
    sliced only at such a word (T3-N5). A word holding a space was quoted: text, never a block."""
    block = next((at for at, arg in enumerate(argv) if arg.startswith('{') and not WHITESPACE.search(arg)), None)
    if block is not None:
        yield ' '.join(argv[block:]).strip('{} '), True
    for index, arg in enumerate(argv):
        name = program_name(arg, True)
        if name in ('powershell', 'pwsh'):
            yield from ((text, True) for text in _powershell_programs(argv[index + 1:]))
        elif name == 'cmd':
            yield from ((text, 'cmd') for text in _cmd_programs(argv[index + 1:]))
        elif name in ('iex', 'invoke-expression'):
            yield _joined(argv[index + 1:]), True
        elif name in ('bash', 'sh', 'zsh', 'dash', 'ksh', 'wsl'):
            rest = argv[index + 1:]
            flag = next((at for at, word in enumerate(rest) if SHELL_COMMAND_FLAG.match(word)), None)
            program = _program_after(rest, flag) if flag is not None else None
            if program is not None:
                yield program, False


def _program_after(argv, flag):
    """The first word after argv[flag] that is no option: `bash -c -x "..."` runs the program behind -x."""
    return next((arg for arg in argv[flag + 1:] if not arg.startswith('-')), None)


def _shell_programs(argv):
    """[(program text, windows dialect)] handed to another shell: the word after a POSIX runner's -c flag (options may
    sit between), what eval gets, `env -S`'s string; powershell/pwsh and cmd /c programs are Windows dialect."""
    for index, arg in enumerate(argv):
        name = posixpath.basename(arg)
        if name == 'eval':
            yield ' '.join(argv[index + 1:]), False
        elif name in ('pwsh', 'powershell'):
            yield from ((text, True) for text in _powershell_programs(argv[index + 1:]))
        elif program_name(arg, True) == 'cmd':
            yield from ((text, 'cmd') for text in _cmd_programs(argv[index + 1:]))
        elif name in SHELL_RUNNERS:
            for flag in range(index + 1, len(argv) - 1):
                if SHELL_COMMAND_FLAG.match(argv[flag]):
                    program = _program_after(argv, flag)
                    if program is not None:
                        yield program, False
                    break
        elif name == 'env':
            for flag in range(index + 1, len(argv)):
                word = argv[flag]
                if word == '-S' and flag + 1 < len(argv):
                    yield argv[flag + 1], False
                elif word.startswith('--split-string='):
                    yield word.split('=', 1)[1], False
                elif word.startswith('-S') and not word.startswith('--'):
                    yield word[2:], False


def piped_shell_refusal(previous, argv, profile=AG):
    """A shell runner with no program of its own, fed by a pipe (`echo "..." | sh`, `| xargs -0 sh -c`), runs the
    text the segment before it printed: that segment's words are judged as a command line."""
    programs = [text for text, dialect in _shell_programs(argv)
                if not (_extras and dialect is True and text == '-')]  # RR-M2: `pwsh -Command -` reads stdin
    runs_stdin = any(posixpath.basename(arg) in SHELL_RUNNERS for arg in argv) and not programs
    if not runs_stdin:
        return None
    for program in [' '.join(previous[1:])] + [arg for arg in previous[1:] if WHITESPACE.search(arg)]:
        for parsed in line_readings(program, False, profile):
            for inner, _ in parsed or []:
                text = inner and session_refusal(inner, 1, profile=profile)
                if text:
                    return text
    return None


def session_refusal(argv, depth=0, windows=False, place=None, profile=AG, context=None):
    """G7, G9 and the profile's segment rules on one command; a runner's program (`bash -c "..."`, `eval ...`,
    powershell -Command, cmd /c, iex) is one more command line, parsed in the runner's own dialect (twice deep at most)
    and judged with G1 too (and G5 when place = (cwd, home, host is Windows)). Other quoted text is a message, never a
    command. windows: PowerShell/cmd rules. G11 alone (_g11): the program only, for its commands."""
    text = None if _g11 else (
        sessions_refusal(argv, windows, profile) or (agentapi_refusal(argv) if profile.agentapi else None)
        or segment_rule_refusal(argv, windows, profile)
        or (context_rule_refusal(argv, windows, profile, context) if profile.context_segment_rules else None))
    if text or depth >= 2:
        return text
    if windows:
        if program_name(argv[0], True) in TEXT_COMMANDS:
            return None
        programs = windows_programs(argv)
    else:
        programs = _shell_programs(argv)
    outer = context or (None, None, ())
    for program, dialect in programs:  # each program judged in its own dialect, whatever the host
        if profile.context_segment_rules and not _g11:  # its verdict reads the runner's surroundings: judged each time
            text = _runner_program_refusal(program, argv, depth, dialect, place, profile, outer)
        else:
            key = place if _extras or not place else place[:3]  # RR-C1: extras off -> aa6ff618's key, work and time
            text = _memoized(('program', _pass, _extras, program, dialect, depth, key),
                             lambda: _runner_program_refusal(program, argv, depth, dialect, place, profile, outer))
        if text:
            return text
    return None


def _runner_program_refusal(program, runner, depth, dialect, place, profile, outer):
    """Each reading of a runner's program judged (bash may give several, j524): deny text or None."""
    for parsed in line_readings(program, dialect, profile):
        if parsed is None and profile.unparsed_text:
            return profile.unparsed_text
        text = _program_refusal(parsed or [], runner, depth, dialect, place, profile, outer)
        if text:
            return text
    return None


CD_OPTION = re.compile(r'^-[LPe@]+$')


def _followed(argv, cwd, home, posix=False, git_bash=False, bash=False):
    """windows_location; bash (a POSIX text): a cd/pushd with more than one operand goes to its first (older bash) and,
    in judge()'s 'stays' pass, stays (bash 5: too many arguments, J-M3): both judged."""
    global _too_many_operands
    if bash and _pass in ('reader', 'stays', 'j668') and program_name(argv[0], True) in WIN_LOCATION:
        args = argv[1:]
        at = next((index for index, arg in enumerate(args) if not CD_OPTION.match(arg)), len(args))
        at += at < len(args) and args[at] == '--'
        if len(args) - at > 1:
            _too_many_operands = True
            if _pass == 'stays':
                return cwd
    return windows_location(argv, cwd, home, posix, git_bash)


def _context(profile, cwd, home, earlier):
    """Context rules' (cwd, home, earlier argvs: the list itself, a copy per command is quadratic in a long line); None
    when the profile has none, or G11 is judged alone."""
    return (cwd, home, earlier) if profile.context_segment_rules and not _g11 else None


def _program_refusal(parsed, runner, depth, dialect, place, profile, outer):
    """session_refusal on one reading of a runner's program: deny text or None. place = (G5's cwd, home, host is
    Windows, G10's folder): with _extras, G10's words half judges the program too, from G10's folder (RR-M5); within
    judge() its refusal goes to _deferred, after main's rules (M1), and it stops at the pass's first such refusal;
    extras passes are budgeted (RR-C1)."""
    global _deferred
    inner_place = place  # cd inside the program followed from the outer cwd (j396 M5)
    named = None  # j441: G10's folder facts, carried per cd; found when RR-M5 first judges here
    held = None  # G11: held_after()
    earlier = Earlier(outer[2], runner)  # context rules: the runner, then the program's own earlier commands
    outside = []  # the place outside each open subshell: a cd in one stays in it (j524)
    for inner, flag in parsed:
        _check_budget()
        if inner is None:  # SCOPE_OPEN / SCOPE_CLOSE
            if flag == 'open':
                outside.append((inner_place, named))
            elif outside:
                inner_place, named = outside.pop()
            continue
        text = inner and ((not _g11 and (python_refusal(inner, flag, dialect) or (inner_place and _drive_search(
            inner, inner_place[0], inner_place[1], dialect, inner_place[2]))))
                          or session_refusal(inner, depth + 1, dialect, inner_place, profile,
                                             _context(profile, outer[0], outer[1], earlier)))
        if text:
            return text
        if inner:
            earlier.append(inner)
        if inner and inner_place:
            cwd, home, host, folder = inner_place
            bash = not dialect
            after = folder
            if _extras and _deferred is None:  # RR-M5; once off, off for the pass. A bug here never costs main's
                try:  # rules their verdict: no refusal
                    named = named or (names_claude(folder), file_hint(folder))
                    late = _program_g10(inner, inner_place, named) or _tool_files_refusal(
                        inner, folder, held, home, profile)
                    if late and _pass is None:  # outside judge(): no later rule to wait for
                        return late
                    _deferred = late
                    held = held_after(inner, held)
                    after = _followed(inner, folder, home, bash, bash and host, bash)
                    named = (folder_named_after(inner, folder, after, named[0], home),
                             folder_named_after(inner, folder, after, named[1], home, file_hint))
                except Exception:  # noqa: BLE001
                    after = folder
            inner_place = (_followed(inner, cwd, home, bash, bash and host, bash), home, host, after)
    return None


def _program_g10(argv, place, named):
    """G10's words half on a runner program's command, from its followed folder (RR-M5)."""
    if _g11:
        return None
    folder, home = place[3], place[1]
    return (claude_words_refusal(argv, folder, home, named[0], named[1])
            or _unsubstituted_refusal(argv, folder, home, named[0], named[1])
            or _redirect_refusal(folder, home))


def _tool_refusal(rule, *args, key=None):
    """One G11 judgement: a bug in it costs that one alone, never another rule's verdict. key: what it judges, once."""
    if _g11 is False:
        return None
    try:
        key = key if _deadline is not None else None  # outside judge() nothing clears it
        if key is not None and key in _g11_free:
            return None
        said = rule(*args)
        if key is not None and not said:
            _g11_free.add(key)
        return said
    except Exception:  # noqa: BLE001
        return None


def _tool_files_refusal(argv, folder, held, home, profile):
    """G11's words half: one command and the line's redirect targets, from each folder it may run in (held:
    held_after())."""
    if _g11 is False:
        return None
    own, left = profile.own_records, _targets.get('growth')
    for each in folders_at(folder, held):
        said = _tool_refusal(tool_words_refusal, argv, each, home, own, left, key=(each, *argv))
        if not said and any(SUBSTITUTED in word for word in argv[1:]):
            bare = [argv[0], *(word.replace(SUBSTITUTED, '') or word for word in argv[1:])]
            said = _tool_refusal(tool_words_refusal, bare, each, home, own, left, key=(each, *bare))
        if not said and _targets['tool_words'] and each not in _targets['tool_folders']:
            _targets['tool_folders'].add(each)
            said = _tool_refusal(tool_redirect_refusal, _targets['tool_words'], each, home, own, left)
        if said:
            return said
    return None


def _short(folder):
    """folder, or None for one G11 does not follow: `cd x; cd ..` adds to it, and each command would copy it."""
    return None if folder and len(folder) > FOLDER_MOST else folder


def _redirect_refusal(folder, home):
    """G10 on the raw line's redirect targets from this folder, once per folder."""
    if not _targets['words'] or folder in _targets['folders']:
        return None
    _targets['folders'].add(folder)
    return claude_redirect_refusal(_targets['words'], folder, home)


def _unsubstituted_refusal(argv, cwd, home, folder_named, folder_hint):
    """G10's words half on each word with its substitutions dropped (J-M5): one may print nothing
    (`.credentials.json$(true)`). A word that is only substitutions stays as it is (no root, no folder)."""
    if not any(SUBSTITUTED in word for word in argv[1:]):
        return None
    bare = [argv[0]] + [word.replace(SUBSTITUTED, '') or word for word in argv[1:]]
    return None if bare == argv else claude_words_refusal(bare, cwd, home, folder_named, folder_hint)


def judge(payload, home, platform='linux', profile=AG):
    """Deny text or None: each path as written, then by the names it may open; G11 last and alone: its work costs no other
    rule its verdict. TIME_TEXT or SIZE_TEXT only where no rule refused the line."""
    global _ran_out
    if MISSING_PART:
        return _judge(payload, home, platform, profile)
    _ran_out, until = False, time.monotonic() + profile.judge_seconds
    try:
        text = (_written_verdict(payload, home, platform, profile, until)
                or _names_verdict(payload, home, platform, profile, until, False))
        unread = TIME_TEXT if _ran_out else text if text in (TIME_TEXT, SIZE_TEXT) else None
        if text and not unread:
            return text
        return _tool_verdict(payload, home, platform, profile, until) or unread or (TIME_TEXT if _ran_out else None)
    except Exception:  # another rule's bug hides no login
        text = _tool_verdict(payload, home, platform, profile, until) or (TIME_TEXT if _ran_out else None)
        if text:
            return text
        raise
    finally:
        _parses.clear()
        _g11_free.clear()


def _tool_verdict(payload, home, platform, profile, until):
    """G11 alone: on the line as written by every parse _written_verdict() uses, then by the names a path may open. The
    plain parse whole, whatever its time; what follows until `until`."""
    global _memo, _pass, _deadline, _deferred, _g11, _too_many_operands
    _memo, _deadline, _g11, _too_many_operands = dict(_parses), until, True, False
    try:
        for kind in ('plain',) if profile.parse else ('plain', 'reader', 'stays', 'j668'):
            if kind == 'stays' and not _too_many_operands:
                continue
            _pass, _deferred = kind, None
            _check_budget()
            text = _judge(payload, home, platform, profile) or _deferred
            if text:
                return text
    except Exception:  # noqa: BLE001 -- a bug: no refusal; the time up: judge()'s
        return None
    finally:
        _memo = _pass = _deadline = _deferred = _g11 = None
        _too_many_operands = False
    _g11_free.clear()  # read without the names
    return _names_verdict(payload, home, platform, profile, until, True)


def _names_verdict(payload, home, platform, profile, until, g11):
    """_names_passes() with the names on; none started past `until`: one parse may take 15 s."""
    left = until - time.monotonic()
    if left <= 0:
        return TIME_TEXT
    return then_names(left, lambda: None, lambda: _names_passes(payload, home, platform, profile, until, g11))


def _names_passes(payload, home, platform, profile, until, g11):
    """The line judged by the plain parse and by the bash readers', inside then_names(): raises when the time is up."""
    global _memo, _pass, _deadline, _extras, _deferred, _g11
    _deadline, _g11 = until, g11
    try:
        for kind in ('plain',) if profile.parse else ('plain', 'reader'):
            _memo, _pass, _extras, _deferred = {}, kind, True, None
            text = _judge(payload, home, platform, profile) or _deferred
            if text:
                return text
        return None
    finally:
        _memo = _pass = _deadline = _deferred = _g11 = None
        _extras = True


def _written_verdict(payload, home, platform, profile, until):
    """_judge() in passes, aa6ff618's first and exactly (extras off: same work, memo and time), so what it refuses
    stays refused with its text (C1, C2, M1, RR-C1). Pass 1: main's plain parse at every depth (runner programs, eval,
    piped text), no reader, unbudgeted: a refusal returns. Pass 2a: aa6ff618's bash readings and rules. Pass 1b: pass
    1 again with extras (RR-M5's G10 on runner programs, after main's rules). A profile with its own parser has one
    reading: passes 1 and 1b. Pass 2b: the j590 reader's readings after aa6ff618's, RR-M5; met a cd of too many
    operands and allowed: judged again with that cd not followed (J-M3). Pass j668, last: the j668 reader's readings
    (guard_shell._commands: function definitions), so it only adds refusals. Every pass after 1 runs until
    `until` (checked before each pass and reader parse: I1); an exception there -> the verdict so far (allowed), never
    less than pass 1's; the time up -> judge() refuses. Own memos for passes 1 and 2 (R2-I1,
    R2-I2); 1b reuses 1's plain parses, 2b 2a's readings."""
    global _memo, _pass, _deadline, _too_many_operands, _extras, _deferred, _g11
    _deadline, _g11 = until, False
    plain_memo, reader_memo = {}, {}
    try:
        _memo, _pass, _extras, _deferred = plain_memo, 'plain', False, None
        text = _judge(payload, home, platform, profile)
        if text:
            return text
        try:
            if profile.parse is None:
                _memo, _pass = reader_memo, 'reader'
                _check_budget()
                text = _judge(payload, home, platform, profile)
                if text:
                    return text
            _memo, _pass, _extras, _deferred = plain_memo, 'plain', True, None
            _check_budget()  # each _judge() repeats the raw text's rules before its first check
            text = _judge(payload, home, platform, profile) or _deferred
            if text or profile.parse is not None:
                return text
            _memo, _pass, _deferred, _too_many_operands = reader_memo, 'reader', None, False
            _check_budget()
            text = _judge(payload, home, platform, profile) or _deferred
            if text:
                return text
            if _too_many_operands:
                _pass, _deferred = 'stays', None  # the readings memo stays: one parse per text
                _check_budget()
                text = _judge(payload, home, platform, profile) or _deferred
                if text:
                    return text
            _pass, _deferred = 'j668', None  # j668: its reader's readings, after every reading before
            _check_budget()
            return _judge(payload, home, platform, profile) or _deferred
        except Exception:  # noqa: BLE001 -- a reader bug: pass 1's verdict stands
            return None
    finally:
        for memo in (plain_memo, reader_memo):
            _parses.update((key, value) for key, value in memo.items() if key[0] in PARSES)
        _memo = _pass = _deadline = _deferred = _g11 = None
        _too_many_operands = False
        _extras = True


def _judge(payload, home, platform, profile):
    """Deny text for the payload's command, or None. home = posix string. platform 'win32' = PowerShell/cmd rules,
    cd/Set-Location followed across segments (G10 follows cd on POSIX too); anything else = POSIX shell rules. Both:
    G1, G5, G7 (profile's verb policy), G9, G10, then the profile's raw and segment rules; or G11 alone (_g11). A
    missing part -> its deny text, whatever the payload; profile.dialect_required and no guard_windows.py ->
    denied too."""
    missing = part_missing_text(profile)
    if missing:
        return missing
    if profile.dialect_required and not DIALECT_LOADED:
        return broken_text(profile)
    found = command_of(payload)
    if found is None:
        return None
    command, cwd = line_named(found[0]), found[1]
    # G10: raw text, before any parse
    named = None if _g11 else claude_text_refusal(command, home)
    if named:
        return named
    global _targets
    _targets = {'words': redirect_targets(command) if names_on() and not _g11 else [], 'folders': set(),
                'tool_words': (_tool_refusal(tool_targets, command) or []) if names_on() else [], 'tool_folders': set(),
                'growth': _tool_refusal(growth_left)}
    windows = platform == 'win32'
    for rule in () if _g11 else profile.raw_rules:  # after G10, before the parse
        named = rule(command, cwd, home, windows)
        if named:
            return named
    named = _tool_refusal(tool_text_refusal, command, home, cwd, profile.own_records, key=(command,))  # G11, raw text too
    if named:
        return named
    for parsed in line_readings(command, windows, profile):  # each bash reading (j524)
        if parsed is None:
            if profile.unparsed_text:
                return profile.unparsed_text
            continue
        text = _segments_refusal(parsed, cwd, home, windows, profile)
        if text:
            return text
    return None


def _segments_refusal(parsed, cwd, home, windows, profile):
    """judge() on one reading's segments, from the payload's folder: deny text or None."""
    previous = []
    here = cwd  # G10's folder on POSIX: cd followed (G5 keeps the payload's cwd there)
    folder_named = names_claude(cwd)  # j441: G10's folder holds 'claude'; carried per cd, never rescanned whole
    folder_hint = file_hint(cwd)
    payload_cwd, earlier = cwd, Earlier()  # context rules: the payload's cwd always, never one a cd sets
    held = None  # G11: held_after()
    outside = []  # G10's folder state outside each open subshell: a cd in one stays in it (j524)
    for argv, stdin in parsed:
        _check_budget()
        if argv is None:  # SCOPE_OPEN / SCOPE_CLOSE
            if stdin == 'open':
                outside.append((here, folder_named, folder_hint, held))
            elif outside:
                here, folder_named, folder_hint, held = outside.pop()
            continue
        if not argv:
            continue
        context = _context(profile, payload_cwd, home, earlier)
        if _g11:  # past the others only a runner's program, which holds commands of its own
            text = (session_refusal(argv, 0, True, (cwd, home, True, cwd), profile, context) if windows else
                    session_refusal(argv, place=(cwd, home, False, here), profile=profile, context=context)
                    or (stdin and piped_shell_refusal(previous, argv, profile)))
            text = text or _tool_files_refusal(argv, cwd if windows else here, held, home, profile)
            if windows:
                cwd = _short(windows_location(argv, cwd, home))
            else:
                here = _short(_followed(argv, here, home, bash=True))
            held = _tool_refusal(held_after, argv, held)
        elif windows:
            text = (python_refusal(argv, stdin, True) or _drive_search(argv, cwd, home, True)
                    or session_refusal(argv, 0, True, (cwd, home, True, cwd), profile, context)
                    or claude_words_refusal(argv, cwd, home, folder_named, folder_hint)
                    or _redirect_refusal(cwd, home))
            before, cwd = cwd, windows_location(argv, cwd, home)
            folder_named = folder_named_after(argv, before, cwd, folder_named, home)
            folder_hint = folder_named_after(argv, before, cwd, folder_hint, home, file_hint)
        else:
            text = (python_refusal(argv, stdin) or _drive_search(argv, cwd, home)
                    or session_refusal(argv, place=(cwd, home, False, here), profile=profile, context=context)
                    or (stdin and piped_shell_refusal(previous, argv, profile))
                    or claude_words_refusal(argv, here, home, folder_named, folder_hint)
                    or _unsubstituted_refusal(argv, here, home, folder_named, folder_hint)
                    or _redirect_refusal(here, home))
            before, here = here, _followed(argv, here, home, bash=True)
            folder_named = folder_named_after(argv, before, here, folder_named, home)
            folder_hint = folder_named_after(argv, before, here, folder_hint, home, file_hint)
        previous = argv
        earlier.append(argv)
        if text:
            return text
    return None


STATE_NAME = 'sinter'  # the product's state folder name under <claude>, ~/.gemini, %LOCALAPPDATA%, ~/.local/state
OLD_STATE_NAME = 'cide'  # reader: an old install's folder, used until its state is moved
MIGRATED_MARK = '.migrated'  # in the new folder: the state move finished, the old folder is no longer read


def state_dir(parent: Path, name: str = STATE_NAME, old: str = OLD_STATE_NAME) -> Path:
    """The state folder under `parent`: `name` once it holds installed.json or MIGRATED_MARK (an install or the state
    move wrote it), else an old install's `old` while that folder exists, else `name` (a fresh machine). Copied into
    every script that needs it (a script runs alone); tests/test_sinter_data_dir.py keeps the copies equal."""
    current = parent / name
    if (current / 'installed.json').is_file() or (current / MIGRATED_MARK).exists():
        return current
    previous = parent / old
    return previous if previous.is_dir() else current


def main(stdin_text, home, platform=sys.platform):
    """Hook output for one stdin payload: deny JSON or ''."""
    folder = state_dir(home / '.gemini')
    if (folder / 'guard-log').exists():  # opt-in: record raw payloads to learn Antigravity's shape
        try:
            with open(folder / 'guard-stdin.jsonl', 'a', encoding='utf-8', newline='\n') as log:
                log.write(stdin_text.replace('\r', '').replace('\n', '') + '\n')
        except OSError:
            pass
    try:
        payload = json.loads(stdin_text)
    except ValueError:
        return ''
    text = judge(payload, home.as_posix(), platform)
    return json.dumps({'decision': 'deny', 'reason': text}) if text else ''


def _raw_claude_refusal(text, home):
    """M4: G10's raw half alone (json, command_of, re), so a missing guard_windows.py (F1) or a parse crash cannot
    hide the file; any error -> None."""
    try:
        found = command_of(json.loads(text))
        return claude_text_refusal(found[0], home.as_posix()) if found else None
    except Exception:
        return None


def _raw_tool_refusal(text, home):
    """G11's raw half alone, as _raw_claude_refusal."""
    try:
        found = command_of(json.loads(text))
        return tool_text_refusal(found[0], home.as_posix(), found[1], AG.own_records) if found else None
    except Exception:
        return None


def _file_refusal(text, home, platform):
    """The refusal of a file tool's call, its paths judged as written, then by the names they may open; '' for none, None
    for a call that is no file tool's. A bug in one rule costs that one alone; the first needs no guard_windows.py."""
    try:
        found = file_call_of(json.loads(text))
    except Exception:
        return None
    if found is None:
        return None
    (paths, cwd, searches), home_text = found, home.as_posix()

    def named(path):
        kind = claude_file(path, home_text)
        return claude_file_refusal(path, kind) if kind else None

    def words(path):
        return ['rg', 'x', path] if searches else ['cat', path]
    rules = (named, lambda path: claude_words_refusal(words(path), cwd, home_text),
             lambda path: tool_words_refusal(words(path), cwd, home_text, AG.own_records),
             lambda path: _drive_search(words(path), cwd, home_text, platform == 'win32') if searches else None)

    def judged():
        for path in paths:
            for rule in rules:
                try:
                    said = rule(path)
                except Exception:  # noqa: BLE001
                    continue
                if said:
                    return said
        return None
    return then_names(AG.judge_seconds, judged, judged) or ''


def hook_output(raw, home, platform=sys.platform):
    """main() on stdin's bytes, never raising: undecodable bytes are replaced; any error (RecursionError from deep
    JSON) or no guard_windows.py beside this file (F1) -> '' = allowed; a missing part -> denied (j436). G10's
    and G11's raw halves first, on their own (M4); a payload they refuse skips main's opt-in log, as does every file
    tool's: it holds what is written."""
    if PART_MISSING:
        return json.dumps({'decision': 'deny', 'reason': PART_MISSING})
    text = raw.decode('utf-8', 'replace')
    named = _raw_claude_refusal(text, home) or _raw_tool_refusal(text, home) or _file_refusal(text, home, platform)
    if named is not None:
        return json.dumps({'decision': 'deny', 'reason': named}) if named else ''
    if not DIALECT_LOADED:
        return ''
    try:
        return main(text, home, platform)
    except Exception:
        return ''


if __name__ == '__main__':
    verdict = hook_output(sys.stdin.buffer.read(), Path.home())
    ANSWERED.acquire()  # taken: the refusal is on its way out and ends the process
    if verdict:
        print(verdict)
    sys.exit(0)
