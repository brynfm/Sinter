"""Sinter's command guard for Antigravity: a PreToolUse hook on run_command (stdlib only, Python 3.10+).
Reads the hook payload on stdin. Objection -> prints {"decision": "deny", "reason": ...}; otherwise nothing (never
"allow": that could skip Antigravity's own approval prompt). Always exits 0. POSIX shell on Linux/macOS; on Windows
the agent's shell is PowerShell (cmd also parsed): windows_segments splits it; G5 there reads Get-ChildItem
-Recurse and its aliases, dir /s, where /r and Windows paths (guard_windows.py; G5's POSIX search there too).
Rules: G1 python with no program (its prompt prints errors without end on a console-less call), G5 recursive search
of a whole drive or home folder. Ported from mods/guard/hooks/rules.ts and drivesearch.ts; the mod is unchanged.
G7 sessions.py: only `ag <verb>` and the inbox verbs (inbox, send --external, external with no argument beyond
flags); G8 no change to the session-identity env (CLAUDE_CODE_SESSION_ID, CLAUDE_PID, any ANTIGRAVITY_ name, any
case) by assignment, export, unset, env -i/-u, $env:, set, Remove-Item/Set-Item Env:, SetEnvironmentVariable (D8: an
agent that drops its ANTIGRAVITY_ variables would pass the sessions.py caller check); G9 (D8) no agentapi, no agy
beyond --version/--help, on every platform: agentapi is reachable from the agent's shell. G10 (j415,
guard_claudefiles.py) no command naming Claude's login file, history or account file (port of
mods/guard/hooks/claudefiles.ts; its raw half needs no parse and no guard_windows.py, judged first in hook_output).
G11 (j422, guard_requests.py) any line naming a board's request folder or (j437) Pi's budget file
{pi_state}/models.json but a plain read, and `sessions.py pi models budget` or `apply` (port of
mods/guard/hooks/requests.ts; raw half as G10's). Both parts load by path at import; one missing or broken -> every
call denied, naming it (j436).
Profile: judge's per-harness policy (G7 verbs and text, reinstall text, extra raw and segment rules); AG =
the rules above, the default.
Allow on doubt: anything unparsed, unknown or unreadable (variables, scripts' own walks, heredoc bodies) passes."""
import importlib.util
import json
import ntpath
import posixpath
import re
import shlex
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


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
        ASSIGNMENT, ENV_REFUSAL, TEXT_COMMANDS, WHITESPACE, WindowsScope, _cmd_programs, _joined, _powershell_programs,
        _windows_parse, agentapi_refusal, program_name, windows_drive_path, windows_env_refusal, windows_location,
        posix_recursive, windows_search_roots, windows_segments, WINDOWS_SEARCHES,
        MAX_DEPTH, drive_path, search_refusal)  # G5 (split out); _drive_search below calls search_refusal
    DIALECT_LOADED = True
except Exception:
    DIALECT_LOADED = False

# j436: G10 in guard_claudefiles.py, G11 in guard_requests.py (it imports the first's glob and fold helpers: loads
# second). Fail closed, unlike F1: one missing or broken -> PART_MISSING, and hook_output and judge deny every call
# with it, the raw half included. The install writes both before guard.py and removes them after it.
PARTS = ('guard_claudefiles', 'guard_requests')
REINSTALL = 'reinstall Sinter for Antigravity (`python sinter.py install --harness antigravity --apply`)'


def _part_text(name, reinstall=REINSTALL):
    return f'guard: {name}.py beside guard.py is missing or broken, so every command is refused: {reinstall}.'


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
        from guard_claudefiles import (  # noqa: F401
            CLAUDE_FILE_TEXTS, _tokens_of, claude_file, claude_file_refusal, claude_text_refusal, claude_words_refusal,
            ansi_c, bash_for_shlex, bash_spelling, file_hint, folder_named_after, names_claude)
    except ImportError:
        MISSING_PART = 'guard_claudefiles'
if MISSING_PART is None:
    try:
        from guard_requests import (  # noqa: F401
            BUDGET_FILE_LINE_TEXT, BUDGET_TEXT, CAP_TAIL, PI_CAP_TAIL, REQUEST_LINE_TEXT, _FILTERS, _READERS,
            requests_line_refusal, requests_refusal)
    except ImportError:
        MISSING_PART = 'guard_requests'
PART_MISSING = _part_text(MISSING_PART) if MISSING_PART else None  # AG's text: hook_output's check

ARG_KEYS = ('command', 'CommandLine', 'commandLine', 'cmd')
CWD_KEYS = ('Cwd', 'cwd')
SEPARATORS = {';', '&&', '||', '|', '|&', '&', '(', ')', ';;'}
REDIRECTS = {'<', '>', '>>', '>&', '&>', '&>>', '<&', '>|', '<>', '<<', '<<<'}
STDIN_REDIRECTS = {'<', '<<', '<<<'}
HEREDOCS = {'<<', '<<<'}
PYTHON_NAME = re.compile(r'^((python|pypy)[0-9.]*w?|py)$')
PYTHON_FLAGS = set('bBdEOPqsSuvxI')
SESSION_ENV = r'CLAUDE_CODE_SESSION_ID|CLAUDE_PID|ANTIGRAVITY_\w*'
ENV_ASSIGNMENT = re.compile(rf'^({SESSION_ENV})=', re.I)
ENV_NAMING = re.compile(rf'^(?:-u|--unset=)?({SESSION_ENV})(?:=.*)?$', re.I)
ENV_OPTIONS_WITH_VALUE = {'-u', '-C', '-S', '--unset', '--chdir', '--split-string'}
ENV_CLEARS = re.compile(r'^-[^SuC-]*i')  # `-i`, `-vi`: env with an empty environment
ENV_COMMANDS = {'export', 'unset', 'env', 'declare', 'typeset', 'readonly', 'local', 'set'}
SESSIONS_SCRIPT = 'sessions.py'
# A fd number glued to a redirect (`2>`, `1>>`) and starting a word: dropped before shlex, which splits it off and
# loses the adjacency; a spaced digit (`-maxdepth 2 > x`) is an argument and stays.
FD_BEFORE_REDIRECT = re.compile(r'(?<![^\s;&|()])\d+(?=[<>])')


class LinearShellLexer(shlex.shlex):
    """shlex.shlex in linear time (j452): stdlib read_token grows `self.token +=`, an attribute, which CPython copies
    whole each time (in-place append is for locals only): O(n^2) on a long word. Same tokens, errors and end state as
    stdlib on every input (tests/test_antigravity_guard_lexer.py); read_token's text checked identical on 3.8, 3.13
    and 3.14 only (2026-12, not 3.10-3.12)."""

    def read_token(self):
        # Copy of CPython 3.13.5 Lib/shlex.py shlex.read_token (PSF License); self.token gathered in `parts`.
        # Every piece appended is non-empty, so `parts` is truthy exactly when the stdlib's self.token is.
        parts = [self.token] if self.token else []
        quoted = False
        escapedstate = ' '
        try:
            while True:
                if self.punctuation_chars and self._pushback_chars:
                    nextchar = self._pushback_chars.pop()
                else:
                    nextchar = self.instream.read(1)
                if nextchar == '\n':
                    self.lineno += 1
                if self.debug >= 3:
                    print("shlex: in state %r I see character: %r" % (self.state, nextchar))
                if self.state is None:
                    parts.clear()  # past end of file
                    break
                elif self.state == ' ':
                    if not nextchar:
                        self.state = None  # end of file
                        break
                    elif nextchar in self.whitespace:
                        if self.debug >= 2:
                            print("shlex: I see whitespace in whitespace state")
                        if parts or (self.posix and quoted):
                            break  # emit current token
                        else:
                            continue
                    elif nextchar in self.commenters:
                        self.instream.readline()
                        self.lineno += 1
                    elif self.posix and nextchar in self.escape:
                        escapedstate = 'a'
                        self.state = nextchar
                    elif nextchar in self.wordchars:
                        parts[:] = [nextchar]
                        self.state = 'a'
                    elif nextchar in self.punctuation_chars:
                        parts[:] = [nextchar]
                        self.state = 'c'
                    elif nextchar in self.quotes:
                        if not self.posix:
                            parts[:] = [nextchar]
                        self.state = nextchar
                    elif self.whitespace_split:
                        parts[:] = [nextchar]
                        self.state = 'a'
                    else:
                        parts[:] = [nextchar]
                        if parts or (self.posix and quoted):
                            break  # emit current token
                        else:
                            continue
                elif self.state in self.quotes:
                    quoted = True
                    if not nextchar:  # end of file
                        if self.debug >= 2:
                            print("shlex: I see EOF in quotes state")
                        raise ValueError("No closing quotation")
                    if nextchar == self.state:
                        if not self.posix:
                            parts.append(nextchar)
                            self.state = ' '
                            break
                        else:
                            self.state = 'a'
                    elif self.posix and nextchar in self.escape and self.state in self.escapedquotes:
                        escapedstate = self.state
                        self.state = nextchar
                    else:
                        parts.append(nextchar)
                elif self.state in self.escape:
                    if not nextchar:  # end of file
                        if self.debug >= 2:
                            print("shlex: I see EOF in escape state")
                        raise ValueError("No escaped character")
                    # In posix shells, only the quote itself or the escape character may be escaped within quotes.
                    if escapedstate in self.quotes and nextchar != self.state and nextchar != escapedstate:
                        parts.append(self.state)
                    parts.append(nextchar)
                    self.state = escapedstate
                elif self.state in ('a', 'c'):
                    if not nextchar:
                        self.state = None  # end of file
                        break
                    elif nextchar in self.whitespace:
                        if self.debug >= 2:
                            print("shlex: I see whitespace in word state")
                        self.state = ' '
                        if parts or (self.posix and quoted):
                            break  # emit current token
                        else:
                            continue
                    elif nextchar in self.commenters:
                        self.instream.readline()
                        self.lineno += 1
                        if self.posix:
                            self.state = ' '
                            if parts or (self.posix and quoted):
                                break  # emit current token
                            else:
                                continue
                    elif self.state == 'c':
                        if nextchar in self.punctuation_chars:
                            parts.append(nextchar)
                        else:
                            if nextchar not in self.whitespace:
                                self._pushback_chars.append(nextchar)
                            self.state = ' '
                            break
                    elif self.posix and nextchar in self.quotes:
                        self.state = nextchar
                    elif self.posix and nextchar in self.escape:
                        escapedstate = 'a'
                        self.state = nextchar
                    elif (nextchar in self.wordchars or nextchar in self.quotes
                          or (self.whitespace_split and nextchar not in self.punctuation_chars)):
                        parts.append(nextchar)
                    else:
                        if self.punctuation_chars:
                            self._pushback_chars.append(nextchar)
                        else:
                            self.pushback.appendleft(nextchar)
                        if self.debug >= 2:
                            print("shlex: I see punctuation in word state")
                        self.state = ' '
                        if parts or (self.posix and quoted):
                            break  # emit current token
                        else:
                            continue
        finally:
            self.token = ''.join(parts)  # an error leaves the partial token, as stdlib's does
        result = self.token
        self.token = ''
        if self.posix and not quoted and result == '':
            result = None
        if self.debug > 1:
            if result:
                print("shlex: raw token=" + repr(result))
            else:
                print("shlex: raw token=EOF")
        return result


def command_of(payload):
    """(command, cwd) from the hook payload; None for any other shape."""
    if not isinstance(payload, dict):
        return None
    call = payload.get('toolCall')
    args = call.get('args') if isinstance(call, dict) else None
    if not isinstance(args, dict):
        return None
    command = next((args[key] for key in ARG_KEYS if isinstance(args.get(key), str)), None)
    if command is None:
        return None
    cwd = next((args[key] for key in CWD_KEYS if isinstance(args.get(key), str)), None)
    if cwd is None and isinstance(payload.get('cwd'), str):
        cwd = payload['cwd']
    if cwd is None:
        workspaces = payload.get('workspacePaths')
        if isinstance(workspaces, list) and workspaces and isinstance(workspaces[0], str):
            cwd = workspaces[0]
    return command, cwd


def segments(command):
    """[(argv, stdin)] per simple command, split on ; && || |; None when shlex cannot parse it.
    stdin = piped into, or `<`/`<<`/`<<<` in it. Redirect operators, their targets and a fd number glued to one
    (FD_BEFORE_REDIRECT) are dropped from argv. After the first heredoc/here-string delimiter judging stops: the rest
    is a body or unparsed = allowed. A newline is not a separator (`cd x\\npython` escapes G1): accepted under
    allow-on-doubt. A quoted token that is exactly an operator (`";"`, `"|"`) splits like the operator, harmlessly;
    a longer quoted string holding one (`"a; b"`) stays one token. j510: bash_for_shlex reads bash quoting first."""
    lexer = LinearShellLexer(FD_BEFORE_REDIRECT.sub('', bash_for_shlex(command)), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    result = []
    argv = []
    stdin = False

    def flush():
        nonlocal argv, stdin
        if argv:
            result.append((argv, stdin))
        argv = []
        stdin = False

    try:
        for token in lexer:
            if token in SEPARATORS:
                flush()
                stdin = token in ('|', '|&')
            elif token in REDIRECTS:
                if token in STDIN_REDIRECTS:
                    stdin = True
                next(lexer, None)  # the operator's target (or a heredoc delimiter)
                if token in HEREDOCS:
                    break
            else:
                argv.append(token)
    except ValueError:
        return None
    flush()
    return result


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


def env_refusal(argv):
    """G8: this harness must not set, export or unset the Claude session identity (a forged one reads or sends as
    another session). A name used only as an argument (`echo $CLAUDE_PID`) is not a change. An assignment-shaped word
    with a space in it is a message (`git commit -m "fix: CLAUDE_PID=1"`) unless it leads the command or follows a
    word that sets env (export, env, declare...): `export CLAUDE_PID="1 "` is a working id (int("1 ") is 1)."""
    leading = 0
    while leading < len(argv) and ASSIGNMENT.match(argv[leading]):
        leading += 1
    setter_at = next((index for index, arg in enumerate(argv) if posixpath.basename(arg) in ENV_COMMANDS), len(argv))

    def counts(index, arg):
        return index < leading or index > setter_at or not WHITESPACE.search(arg)

    changes = any(ENV_ASSIGNMENT.match(arg) and counts(index, arg) for index, arg in enumerate(argv))
    if not changes and setter_at < len(argv):
        changes = any(ENV_NAMING.match(arg) and counts(index, arg) for index, arg in enumerate(argv[setter_at + 1:],
                                                                                              start=setter_at + 1))
        changes = changes or (posixpath.basename(argv[setter_at]) == 'env' and _env_clears(argv[setter_at + 1:]))
    return ENV_REFUSAL if changes else None


def _env_clears(args):
    """`env -i ...` / `env - ...`: runs the command with an empty environment, the identity variables gone."""
    words = iter(args)
    for arg in words:
        if arg in ENV_OPTIONS_WITH_VALUE:
            next(words, None)
        elif (arg == '-' or ENV_CLEARS.match(arg)
              or (arg.startswith('--') and len(arg) > 3 and '--ignore-environment'.startswith(arg))):
            return True
        elif not arg.startswith('-') and not ASSIGNMENT.match(arg):
            return False
    return False


@dataclass(frozen=True)
class Profile:
    """One harness's policy on the shared rules. sessions_allowed(verb, rest) -> G7 lets the verb run, else
    sessions_text; reinstall names the harness's reinstall command in part/dialect deny texts; raw_rules(command, cwd,
    home, windows) run on the raw text after G10/G11, before any parse; segment_rules(argv, windows) run on every
    command, runner programs included; context_segment_rules(argv, windows, cwd, home, before) too, cwd = the
    payload's, before = argvs run earlier on the line (inner: outer earlier, the runner, inner earlier; piped: none, cwd
    None); dialect_required: no guard_windows.py -> every call denied (fail closed). parse(text, dialect) replaces
    the line parsers (dialect False POSIX, True PowerShell, 'cmd'); unparsed_text: deny text for a line it cannot read
    (None: allowed, AG)."""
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


def parse_line(text, dialect, profile):
    """[(argv, stdin)] for one line in its dialect (False POSIX, True PowerShell, 'cmd'), by the profile's parser."""
    if profile.parse is not None:
        return profile.parse(text, dialect)
    return _windows_parse(text, dialect == 'cmd') if dialect else segments(text)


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


AG = Profile(
    name='ag', reinstall=REINSTALL, sessions_allowed=_ag_sessions_allowed,
    sessions_text=('guard G7: from this harness sessions.py runs only `ag <verb>`, `inbox --external NAME`, `send '
                   '--external NAME --to SESSION --text-file FILE`, `external` (the list) and bare `busy`. Anything '
                   'else belongs to a Claude Code session or the user.'))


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
                 if (text := rule(argv, bool(windows), cwd, home, tuple(before)))), None)


def sessions_refusal(argv, windows=False, profile=AG):
    """G7: this harness runs only the sessions.py verbs its profile allows (AG: `ag <verb>`, inbox, send with
    --external, external listing).
    The script is the first word ending in sessions.py, whatever precedes it (env assignments, env, python flags,
    sudo, xargs...); the verb is the next word that is not a flag. A word that is no verb (`tests/x.py`, `$VERB`)
    is doubt: allowed. No word after it: refused only when the script is run (first word, or after python)."""
    found = _sessions_script(argv, windows)
    if found is None:
        return None
    script, runs = found
    args = argv[script + 1:]
    verb_at = next((index for index, arg in enumerate(args) if not arg.startswith('-')), None)
    if verb_at is None:
        if args or not runs:
            return None
    else:
        verb, rest = args[verb_at], args[verb_at + 1:]
        if not VERB_WORD.match(verb) or profile.sessions_allowed(verb, rest):
            return None
    return profile.sessions_text


def _sessions_script(argv, windows):
    """(script word index, surely run) for G7: a word ending sessions.py (a Windows path in a POSIX program too,
    T3-N1); after python, F-4: `-m`/`-Im`/`-m<name>` naming a dotted module holding `sessions`, or a `-c` program
    importing it (-> the end: judged as no verb); None."""
    for index, arg in enumerate(argv):
        name = ntpath.basename(arg).lower() if windows or ntpath.sep in arg else posixpath.basename(arg)
        if name == SESSIONS_SCRIPT:
            return index, index == 0 or bool(PYTHON_NAME.match(program_name(argv[index - 1], windows)))
        flag = re.match(r'^-[bBdEOPqsSuvxI]*([mc])(.*)$', arg, re.S)
        if not flag or not any(PYTHON_NAME.match(program_name(word, windows)) for word in argv[:index]):
            continue
        value = flag.group(2) or (argv[index + 1] if index + 1 < len(argv) else '')
        if flag.group(1) == 'm' and 'sessions' in value.lower().split('.'):
            return index + (not flag.group(2)), True
        if flag.group(1) == 'c' and re.search(r'\bsessions\b', value) and re.search(r'import|runpy|exec', value):
            return len(argv), True
    return None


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
    runs_stdin = any(posixpath.basename(arg) in SHELL_RUNNERS for arg in argv) and not list(_shell_programs(argv))
    if not runs_stdin:
        return None
    for program in [' '.join(previous[1:])] + [arg for arg in previous[1:] if WHITESPACE.search(arg)]:
        for inner, _ in parse_line(program, False, profile) or []:
            text = inner and session_refusal(inner, 1, profile=profile)
            if text:
                return text
    return None


def session_refusal(argv, depth=0, windows=False, scope=None, piped=False, place=None, profile=AG, context=None):
    """G7, G8, G9 and the profile's segment rules on one command; a runner's program (`bash -c "..."`, `eval ...`,
    powershell -Command, cmd /c, iex) is one more command line, parsed in the runner's own dialect (twice deep at most)
    and judged with G1 too (and G5 when place = (cwd, home, host is Windows)). Other quoted text is a message, never a
    command. windows: PowerShell/cmd rules; scope: Env: facts across segments."""
    scope = scope or WindowsScope()
    if windows:
        scope.piped = piped
        scope.pipe_env = scope.pipe_env and piped
        scope.pipe_named = scope.pipe_named and piped
        env_text = windows_env_refusal(argv, scope)
        scope.update(argv)
    else:
        env_text = env_refusal(argv)
    text = (sessions_refusal(argv, windows, profile) or env_text or agentapi_refusal(argv)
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
        inner_scope = WindowsScope()
        inner_place = place  # cd inside the program followed from the outer cwd (j396 M5)
        earlier = [*outer[2], argv]  # context rules: the runner, then the program's own earlier commands
        parsed = parse_line(program, dialect, profile)
        if parsed is None and profile.unparsed_text:
            return profile.unparsed_text
        for inner, flag in parsed or []:
            text = inner and (python_refusal(inner, flag, dialect)
                              or (inner_place and _drive_search(inner, inner_place[0], inner_place[1], dialect,
                                                                inner_place[2]))
                              or session_refusal(inner, depth + 1, dialect, inner_scope, flag and dialect, inner_place,
                                                 profile, (outer[0], outer[1], tuple(earlier))))
            if text:
                return text
            if inner:
                earlier.append(inner)
            if inner and inner_place:
                cwd = windows_location(inner, inner_place[0], inner_place[1], not dialect,
                                       not dialect and inner_place[2])
                inner_place = (cwd, inner_place[1], inner_place[2])
    return None


def judge(payload, home, platform='linux', profile=AG):
    """Deny text for the payload's command, or None. home = posix string. platform 'win32' = PowerShell/cmd rules,
    cd/Set-Location followed across segments (G10 follows cd on POSIX too); anything else = POSIX shell rules. Both:
    G1, G5, G7 (profile's verb policy), G8, G9, G10, G11, then the profile's raw and segment rules. A missing part
    (j436) -> its deny text, whatever the payload; profile.dialect_required and no guard_windows.py -> denied too."""
    missing = part_missing_text(profile)
    if missing:
        return missing
    if profile.dialect_required and not DIALECT_LOADED:
        return broken_text(profile)
    found = command_of(payload)
    if found is None:
        return None
    command, cwd = found
    # G10, G11: raw text, before any parse
    named = claude_text_refusal(command, home) or requests_line_refusal(command, cwd, platform != 'win32')
    if named:
        return named
    windows = platform == 'win32'
    for rule in profile.raw_rules:  # after G10/G11, before the parse
        named = rule(command, cwd, home, windows)
        if named:
            return named
    parsed = parse_line(command, windows, profile)
    if parsed is None:
        return profile.unparsed_text
    previous = []
    scope = WindowsScope()
    here = cwd  # G10's folder on POSIX: cd followed (G5 keeps the payload's cwd there)
    folder_named = names_claude(cwd)  # j441: G10's folder holds 'claude'; carried per cd, never rescanned whole
    folder_hint = file_hint(cwd)
    payload_cwd, earlier = cwd, []  # context rules: the payload's cwd always, never one a cd sets
    for argv, stdin in parsed:
        if not argv:
            continue
        context = (payload_cwd, home, tuple(earlier))
        if windows:
            text = (python_refusal(argv, stdin, True) or _drive_search(argv, cwd, home, True)
                    or session_refusal(argv, 0, True, scope, stdin, (cwd, home, True), profile, context)
                    or claude_words_refusal(argv, cwd, home, folder_named, folder_hint))
            before, cwd = cwd, windows_location(argv, cwd, home)
            folder_named = folder_named_after(argv, before, cwd, folder_named, home)
            folder_hint = folder_named_after(argv, before, cwd, folder_hint, home, file_hint)
        else:
            text = (python_refusal(argv, stdin) or _drive_search(argv, cwd, home)
                    or session_refusal(argv, place=(cwd, home, False), profile=profile, context=context)
                    or (stdin and piped_shell_refusal(previous, argv, profile))
                    or claude_words_refusal(argv, here, home, folder_named, folder_hint))
            before, here = here, windows_location(argv, here, home)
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
    """M4: G10's and G11's raw halves alone (json, command_of, re), so a missing guard_windows.py (F1) or a parse
    crash cannot hide the file, the request folder or pi models budget; any error -> None."""
    try:
        found = command_of(json.loads(text))
        return (claude_text_refusal(found[0], home.as_posix()) or requests_line_refusal(*found)) if found else None
    except Exception:
        return None


def hook_output(raw, home, platform=sys.platform):
    """main() on stdin's bytes, never raising: undecodable bytes are replaced; any error (RecursionError from deep
    JSON) or no guard_windows.py beside this file (F1) -> '' = allowed; a missing G10/G11 part -> denied (j436). G10's
    raw half first, on its own (M4); a payload it refuses skips main's opt-in log."""
    if PART_MISSING:
        return json.dumps({'decision': 'deny', 'reason': PART_MISSING})
    text = raw.decode('utf-8', 'replace')
    named = _raw_claude_refusal(text, home)
    if named:
        return json.dumps({'decision': 'deny', 'reason': named})
    if not DIALECT_LOADED:
        return ''
    try:
        return main(text, home, platform)
    except Exception:
        return ''


if __name__ == '__main__':
    output = hook_output(sys.stdin.buffer.read(), Path.home())
    if output:
        print(output)
    sys.exit(0)
