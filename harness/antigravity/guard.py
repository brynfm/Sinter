"""CIDE's command guard for Antigravity: a PreToolUse hook on run_command (stdlib only, Python 3.10+).
Reads the hook payload on stdin. Objection -> prints {"decision": "deny", "reason": ...}; otherwise nothing (never
"allow": that could skip Antigravity's own approval prompt). Always exits 0. POSIX shell on Linux/macOS; on Windows
the agent's shell is PowerShell (cmd also parsed): windows_segments splits it, G5 does not run there.
Rules: G1 python with no program (its prompt prints errors without end on a console-less call), G5 recursive search
of a whole drive or home folder. Ported from mods/guard/hooks/rules.ts and drivesearch.ts; the mod is unchanged.
G7 sessions.py: only `ag <verb>` and the inbox verbs (inbox, send --external, external with no argument beyond
flags); G8 no change to the session-identity env (CLAUDE_CODE_SESSION_ID, CLAUDE_PID, any ANTIGRAVITY_ name, any
case) by assignment, export, unset, env -i/-u, $env:, set, Remove-Item/Set-Item Env:, SetEnvironmentVariable (D8: an
agent that drops its ANTIGRAVITY_ variables would pass the sessions.py caller check); G9 (D8) no agentapi, no agy
beyond --version/--help, on every platform: agentapi is reachable from the agent's shell.
Allow on doubt: anything unparsed, unknown or unreadable (variables, scripts' own walks, heredoc bodies) passes."""
import base64
import fnmatch
import json
import ntpath
import posixpath
import re
import shlex
import sys
from pathlib import Path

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
MAX_DEPTH = 3  # `find / -maxdepth 2`: a bounded look at the top of a drive stays allowed
HOME_VARIABLE = re.compile(r'^\$\{?(HOME|USERPROFILE)\}?$')
# A fd number glued to a redirect (`2>`, `1>>`) and starting a word: dropped before shlex, which splits it off and
# loses the adjacency; a spaced digit (`-maxdepth 2 > x`) is an argument and stays.
FD_BEFORE_REDIRECT = re.compile(r'(?<![^\s;&|()])\d+(?=[<>])')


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
    a longer quoted string holding one (`"a; b"`) stays one token."""
    lexer = shlex.shlex(FD_BEFORE_REDIRECT.sub('', command), posix=True, punctuation_chars=True)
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


PROGRAM_SUFFIX = re.compile(r'\.(exe|bat|cmd|com)$')


def program_name(arg, windows=False):
    """The command a path names: Windows paths split on backslash and slash, ignore case and the .exe/.bat/.cmd
    suffix."""
    if not windows:
        return posixpath.basename(arg)
    return PROGRAM_SUFFIX.sub('', ntpath.basename(arg).lower())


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


def _is_absolute(path):
    return path.startswith('/') or re.match(r'^[A-Za-z]:/', path) is not None  # drive form: a test's tmp home


def drive_path(path, cwd, home):
    """Whether path names the filesystem root, a drive, the home folder or its parent. Posix strings only: os.path
    would map `/` to a drive on Windows."""
    if path == '':
        return False
    text = re.sub(r'(/\*+)+$', '/', path)
    if HOME_VARIABLE.match(text.rstrip('/')):
        return True
    if re.match(r'^/+$', text) or re.match(r'^/mnt/[a-zA-Z]/*$', text):
        return True
    if re.search(r'[$`*?]', text):
        return False
    if text == '~' or text.startswith('~/'):
        text = home + text[1:]
    if not _is_absolute(text):
        if cwd is None or not _is_absolute(cwd):
            return False
        text = cwd + '/' + text
    target = posixpath.normpath(text).rstrip('/')
    if target == '' or re.match(r'^[A-Za-z]:$', target):
        return True
    home_folder = posixpath.normpath(home).rstrip('/')
    return target == home_folder or target == posixpath.dirname(home_folder)


def _flags(args):
    return [arg for arg in args if arg.startswith('-')]


def _words(args):
    return [arg for arg in args if not arg.startswith('-')]


def _or_here(roots):
    return roots if roots else ['.']


def _bounded(args, flag):
    for position, arg in enumerate(args):
        if arg == flag:
            try:
                return int(args[position + 1]) <= MAX_DEPTH
            except (IndexError, ValueError):
                return False
    return False


def _find_roots(args):
    if _bounded(args, '-maxdepth'):
        return None
    index = 0
    while index < len(args) and re.match(r'^-([HLP]|O[0-9]*|D)$', args[index]):
        index += 2 if args[index] == '-D' else 1
    roots = []
    while index < len(args) and not re.match(r'^[-(!]', args[index]):
        roots.append(args[index])
        index += 1
    return _or_here(roots)


def _past_pattern(args, named):
    """Words past the pattern: the first word is the pattern unless a flag gave it."""
    words = _words(args)
    return _or_here(words if any(re.match(named, flag) for flag in _flags(args)) else words[1:])


def _search_roots(name, args):
    """The folders a command searches through recursively, as typed; None when it is no recursive search."""
    if name == 'find':
        return _find_roots(args)
    if name in ('grep', 'egrep', 'fgrep', 'zgrep'):
        recursive = any(re.match(r'^-[a-zA-Z]*[rR]', arg) or re.match(r'^--(dereference-)?recursive$', arg)
                        for arg in args)
        return _past_pattern(args, r'^(-[a-zA-Z]*[ef]|--regexp(=.*)?|--file(=.*)?)$') if recursive else None
    if name in ('rg', 'fd', 'fdfind'):
        return _past_pattern(args, r'^(-e|-f|--regexp(=.*)?|--file(=.*)?|--files)$')
    if name in ('du', 'tree'):
        return _or_here(_words(args))
    return None


def search_refusal(argv, cwd, home):
    """G5: a recursive search over a whole drive or home folder."""
    name = posixpath.basename(argv[0])
    roots = _search_roots(name, argv[1:])
    if roots is None:
        return None
    root = next((path for path in roots if drive_path(path, cwd, home)), None)
    if root is None:
        return None
    return (
        f'guard G5: `{name} {root}` searches a whole drive or home folder. It can run for hours, slows everything '
        'on this machine, and keeps running after the agent that started it is gone. Search the folder the file is '
        "in. CIDE's skills are in ~/.gemini/config/plugins/cide/skills/<name>.")


ASSIGNMENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*=')
SHELL_RUNNERS = {'sh', 'bash', 'zsh', 'dash', 'ksh', 'pwsh', 'powershell', 'su'}
SHELL_COMMAND_FLAG = re.compile(r'^(-[a-zA-Z]*c[a-zA-Z]*|--command|-Command)$')
VERB_WORD = re.compile(r'^[a-z][a-z0-9-]*$')
WHITESPACE = re.compile(r'\s')


ENV_REFUSAL = ('guard G8: CLAUDE_CODE_SESSION_ID and CLAUDE_PID name a Claude Code session, and every ANTIGRAVITY_ '
               'variable marks an Antigravity chat; this harness never sets, clears, exports or unsets them (env -i '
               'clears them all). Name yourself with the --external flag of the inbox verbs.')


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


def sessions_refusal(argv, windows=False):
    """G7: this harness runs only `ag <verb>` and the inbox verbs of sessions.py: inbox; send with --external;
    external listing.
    The script is the first word ending in sessions.py, whatever precedes it (env assignments, env, python flags,
    sudo, xargs...); the verb is the next word that is not a flag. A word that is no verb (`tests/x.py`, `$VERB`)
    is doubt: allowed. No word after it: refused only when the script is run (first word, or after python)."""
    script = next((index for index, arg in enumerate(argv)
                   if (ntpath.basename(arg).lower() if windows else posixpath.basename(arg)) == SESSIONS_SCRIPT), None)
    if script is None:
        return None
    args = argv[script + 1:]
    verb_at = next((index for index, arg in enumerate(args) if not arg.startswith('-')), None)
    if verb_at is None:
        runs = script == 0 or bool(PYTHON_NAME.match(program_name(argv[script - 1], windows)))
        if args or not runs:
            return None
    else:
        verb, rest = args[verb_at], args[verb_at + 1:]
        if not VERB_WORD.match(verb) or verb in ('inbox', 'ag'):
            return None
        if verb == 'send' and any(arg == '--external' or arg.startswith('--external=') for arg in rest):
            return None
        if verb == 'external' and all(arg.startswith('-') for arg in rest):
            return None
    return ('guard G7: from this harness sessions.py runs only `ag <verb>`, `inbox --external NAME`, `send '
            '--external NAME --to SESSION --text-file FILE` and `external` (the list). Anything else belongs to a '
            'Claude Code session or the user.')


# --- Windows: the agent's shell is PowerShell; cmd and bash programs inside it are parsed too ---
WIN_NAME = r'(?:CLAUDE_CODE_SESSION_ID|CLAUDE_PID|ANTIGRAVITY_\w*)'
WIN_ASSIGN = re.compile(rf'\$\{{?env:{WIN_NAME}\}}?\s*[-+*/%]?=', re.I)
WIN_SET_ENV = re.compile(rf'SetEnvironmentVariable\(\s*[\'"]?{WIN_NAME}', re.I)
WIN_SET_ENV_DYNAMIC = re.compile(r'SetEnvironmentVariable\(\s*[\'"]?\$', re.I)
WIN_SET = re.compile(rf'^(?:set\s+(?:/\w+\s+)*{WIN_NAME}\s*=|setx\s+(?:/\w+\s+)*{WIN_NAME}\b)', re.I)
ENV_DRIVE_PATH = re.compile(r'^(?:-\w+[:=])?env:[\\/]?(.*)$', re.I)
IDENTITY_NAMES = ('claude_pid', 'claude_code_session_id')
WIN_WRITERS = {'set-content', 'sc', 'add-content', 'ac', 'clear-content', 'clc'}  # write a file, not the names
WIN_DYNAMIC = {'remove-item', 'ri', 'rm', 'del', 'erase', 'set-item', 'si', 'clear-item', 'cli'}
WIN_MUTATORS = WIN_WRITERS | WIN_DYNAMIC | {
    'rd', 'rmdir', 'new-item', 'ni', 'rename-item', 'rni', 'copy-item', 'cpi', 'cp', 'move-item', 'mi', 'mv',
    'remove-itemproperty', 'rp', 'set-itemproperty', 'sp', 'new-itemproperty', 'clear-itemproperty'}
WIN_LOCATION = {'cd', 'chdir', 'sl', 'set-location', 'pushd', 'push-location'}
TEXT_COMMANDS = {  # only print or search their arguments: a name in their text is no use of it
    'echo', 'write-host', 'write-output', 'write-error', 'git', 'gh', 'cat', 'type', 'get-content', 'gc', 'grep',
    'egrep', 'rg', 'findstr', 'select-string', 'sls', 'ls', 'dir', 'gci', 'get-childitem', 'where', 'which',
    'get-command', 'gcm', 'test-path', 'head', 'tail', 'get-help', 'man'}
AGENTAPI_CALL = re.compile(r'^[$%]?\{?(?:env:)?ANTIGRAVITY_AGENTAPI_EXE\}?%?$', re.I)
WRAPPERS = {'env', 'sudo', 'nohup', 'time', 'nice', 'xargs', 'command', 'exec', 'start-process', 'start', 'saps'}
POWERSHELL_VALUE_OPTIONS = ('executionpolicy', 'windowstyle', 'inputformat', 'outputformat', 'version',
                            'configurationname', 'workingdirectory', 'custompipename', 'settingsfile')
AGY_HARMLESS = {'--version', '-v', '--help', '-h'}
AGENTAPI_REFUSAL = ('guard G9: agentapi and `agy` start or drive Antigravity agents; this harness never runs them '
                    '(only `agy --version` and `agy --help`). Talk to other sessions with `sessions.py ag <verb>`.')


class CalledWord(str):
    """The first word of a command a call operator (`&`) opened: `& $env:X` runs it, `$env:X` alone prints it."""


def _windows_parse(command):
    """[(argv, piped)] per simple command of a PowerShell/cmd line; None when a quote is left open. Split on ; && ||
    | & and a newline; a leading `&` is dropped (the word is a CalledWord); piped = fed by `|` or `<`. Quotes: "" with
    backtick escape, '' ; backslash is plain; `#` and `<# #>` comment; redirects (`> f`, `2>&1`, `*>> f`, `a>f`) are
    dropped with their target; braces and parentheses stay in words."""
    result = []
    argv = []
    token = []
    started = quoted = skip_target = piped = reads_file = called = False

    def end_token():
        nonlocal token, started, quoted, skip_target, called
        if started:
            if skip_target:
                skip_target = False
            else:
                word = ''.join(token)
                argv.append(CalledWord(word) if called and not argv else word)
                called = False
        token, started, quoted = [], False, False

    def end_segment(next_piped):
        nonlocal argv, piped, skip_target, reads_file, called
        end_token()
        if argv:
            result.append((argv, piped or reads_file))
        argv = []
        piped = next_piped
        skip_target = reads_file = called = False

    index, size = 0, len(command)
    while index < size:
        char = command[index]
        following = command[index + 1:index + 2]
        if char == "'" or char == '"':
            quoted = started = True
            index += 1
            while True:
                if index >= size:
                    return None
                inner = command[index]
                if char == '"' and inner == '`':
                    if index + 1 >= size:
                        return None
                    token.append(command[index + 1])
                    index += 2
                elif inner == char and command[index + 1:index + 2] == char:
                    token.append(char)
                    index += 2
                elif inner == char:
                    break
                else:
                    token.append(inner)
                    index += 1
            index += 1
        elif char == '`':
            if following in ('\r', '\n'):  # line continuation
                index += 3 if command[index + 1:index + 3] == '\r\n' else 2
            elif following:
                token.append(following)
                started = True
                index += 2
            else:
                index += 1
        elif char == '#' and not started:
            while index < size and command[index] not in '\r\n':
                index += 1
        elif char == '<' and following == '#' and not started:
            close = command.find('#>', index + 2)
            index = size if close < 0 else close + 2
        elif char in '<>':
            if started and not quoted and re.fullmatch(r'[\d*]+', ''.join(token)):
                token, started = [], False  # the stream (`2>`, `*>`), not an argument
            else:
                end_token()
            reads_file = reads_file or char == '<'
            while index < size and command[index] in '<>':
                index += 1
            merge = re.match(r'&\d+', command[index:])  # `2>&1`: no target word
            index += merge.end() if merge else 0
            skip_target = not merge
        elif char in ' \t':
            end_token()
            index += 1
        elif char in '\r\n;':
            end_segment(False)
            index += 1
        elif char == '|':
            end_segment(following != '|')
            index += 2 if following == '|' else 1
        elif char == '&':
            end_token()
            if following == '&':
                end_segment(False)
                index += 2
            else:
                if argv:  # a call operator opening a command is dropped (marked); any other & separates
                    end_segment(False)
                else:
                    called = True
                index += 1
        else:
            token.append(char)
            started = True
            index += 1
    end_segment(False)
    return result


def windows_segments(command):
    """[argv] per simple command of a PowerShell/cmd line (_windows_parse); [] when unparsable = allowed."""
    parsed = _windows_parse(command)
    return [] if parsed is None else [argv for argv, _ in parsed]


def _env_refs(argv):
    """The names after `Env:` in the words of argv ('' for the drive itself); a comma list and a closing
    parenthesis (`Env:A,Env:B`, `(Get-Item Env:A)`) give one name each."""
    return [found.group(1) for arg in argv for piece in arg.split(',')
            for found in [ENV_DRIVE_PATH.match(piece.strip('()'))] if found]


def _env_name_hit(name, bare=False):
    """Whether an Env: name (wildcards allowed) is, or may match, an identity variable. bare: '' (the whole
    drive) counts."""
    lowered = name.lower()
    if lowered == '':
        return bare
    parts = re.split(r'[*?\[]', lowered)
    if len(parts) > 1:
        prefix = parts[0]
        return ('antigravity_'.startswith(prefix) or prefix.startswith('antigravity_')
                or any(fnmatch.fnmatchcase(known, lowered) for known in IDENTITY_NAMES))
    return lowered in IDENTITY_NAMES or lowered.startswith('antigravity_')


class WindowsScope:
    """What the segments of one Windows command have shown about the Env: drive so far."""

    def __init__(self):
        self.drive = False       # a cd / Set-Location into Env: ran: a bare name is an Env: name
        self.piped = False       # the segment being judged is fed by a pipe
        self.pipe_env = False    # an earlier segment of this pipeline named Env: variables (maybe identity ones)
        self.pipe_named = False  # an earlier segment of this pipeline named Env: at all

    def update(self, argv):
        refs = _env_refs(argv)
        self.pipe_named = self.pipe_named or bool(refs)
        if any(_env_name_hit(ref, bare=True) for ref in refs):
            self.pipe_env = True
        if '' in refs and any(program_name(arg, True) in WIN_LOCATION for arg in argv):
            self.drive = True


def windows_env_refusal(argv, scope):
    """G8 on a PowerShell/cmd command: `$env:X = ..`, `set X=`, `setx X`, SetEnvironmentVariable('X', ..), a mutating
    cmdlet on Env:X (wildcards, comma lists, a pipe from an Env: listing into a command naming no other path, a bare
    name after `cd Env:`) for an identity name. A non-literal name (`$_.Name`, `Env:$n`) in Remove-Item, Set-Item,
    Clear-Item or SetEnvironmentVariable beside an Env: in the segment or pipeline is refused; with no Env: in sight
    it is allowed on doubt (limit)."""
    words = [program_name(arg, True) for arg in argv]
    text = ' '.join(argv)
    if WIN_SET.match(text):
        return ENV_REFUSAL
    if words[0] not in TEXT_COMMANDS and (WIN_ASSIGN.search(text) or WIN_SET_ENV.search(text)):
        return ENV_REFUSAL
    refs = _env_refs(argv)
    if (refs or (scope.piped and scope.pipe_named)) and words[0] not in TEXT_COMMANDS:
        if WIN_SET_ENV_DYNAMIC.search(text):
            return ENV_REFUSAL
        for at, word in enumerate(words):
            loose = [arg for arg in argv[at + 1:] if not arg.startswith('-') and '$' in arg]
            if word in WIN_DYNAMIC and (any('$' in ref for ref in refs) or (not refs and loose)):
                return ENV_REFUSAL
    mutators = [at for at, word in enumerate(words) if word in WIN_MUTATORS]
    if not mutators:
        return None
    if any(_env_name_hit(ref) for ref in refs):
        return ENV_REFUSAL
    if scope.piped and scope.pipe_env:  # a listing of Env: into a mutator that names no other path
        for at in mutators:
            paths = [arg for arg in argv[at + 1:] if not arg.startswith('-') and arg not in '{}()'
                     and not ENV_DRIVE_PATH.match(arg)]
            if words[at] not in WIN_WRITERS and not paths:
                return ENV_REFUSAL
    if scope.drive or '' in refs:
        names = [arg for arg in argv[1:] if not arg.startswith('-') and not ENV_DRIVE_PATH.match(arg)]
        if any(_env_name_hit(arg) for arg in names):
            return ENV_REFUSAL
    return None


def _program_word(argv):
    """The word a command runs: the first one that is no wrapper (env, sudo, Start-Process...), option,
    assignment, number or call dot."""
    return next((arg for arg in argv if not (arg == '.' or program_name(arg, True) in WRAPPERS
                                             or arg.startswith('-') or ASSIGNMENT.match(arg) or arg.isdigit())), None)


def agentapi_refusal(argv):
    """G9 (D8): agentapi (reachable from the agent's shell: ANTIGRAVITY_AGENTAPI_EXE) and `agy` beyond --version /
    --help drive other agents. Judged on the program word only: a name starting `agentapi` (any extension), the
    variable in call position (`& $env:ANTIGRAVITY_AGENTAPI_EXE`, `. $env:..`, `$env:.. list`; `$env:..` alone
    prints it), `agy` with no argument or any beyond
    the harmless ones. The variable or `agy` as a plain argument (`echo $env:..`, `--target agy`) is no call."""
    program = _program_word(argv)
    if program is None:
        return None
    if WHITESPACE.search(program) and not re.search(r'[\\/]', program) and not isinstance(program, CalledWord):
        return None  # a quoted sentence (`"agentapi list" | Set-Content f`) is text, not a program
    name = program_name(program, True)
    at = argv.index(program)
    args = argv[at + 1:]
    called = isinstance(program, CalledWord) or argv[at - 1:at] == ['.']
    reads = re.match(r'^\$\{?env:', program, re.I) and not args and not called
    if name.startswith('agentapi') or (AGENTAPI_CALL.match(program) and not reads):
        return AGENTAPI_REFUSAL
    if name == 'agy' and not (args and all(arg.lower() in AGY_HARMLESS for arg in args)):
        return AGENTAPI_REFUSAL
    return None


def _joined(words):
    """The command line behind the words a shell was given: one word is the whole line; several are joined,
    those with a space put back in quotes (`cmd /c "a b.exe" list`)."""
    return words[0] if len(words) == 1 else ' '.join(f'"{word}"' if WHITESPACE.search(word) else word for word in words)


def _powershell_programs(rest):
    """The program text of a powershell/pwsh command line: after -Command (any prefix), the decoded -EncodedCommand,
    else from the first positional word on (the command, unless a .ps1 file); -File runs a script: none."""
    words = iter(enumerate(rest))
    for at, word in words:
        stem = word.lower()[1:] if word.startswith('-') else None
        if stem is None:
            if not word.lower().endswith('.ps1'):
                yield _joined(rest[at:])
            return
        if stem and 'command'.startswith(stem):
            yield _joined(rest[at + 1:])
            return
        if stem and ('encodedcommand'.startswith(stem) or stem == 'ec'):
            try:
                yield base64.b64decode(rest[at + 1]).decode('utf-16-le')
            except (IndexError, ValueError):
                pass
            return
        if stem and 'file'.startswith(stem):
            return
        if stem and any(option.startswith(stem) for option in POWERSHELL_VALUE_OPTIONS):
            next(words, None)


def _cmd_programs(rest):
    for at, word in enumerate(rest):
        if word.lower() in ('/c', '/k', '/r'):
            yield _joined(rest[at + 1:])
            return


def windows_programs(argv):
    """[(program text, windows dialect)] handed to another shell: powershell/pwsh, cmd /c, iex; bash -c (POSIX)."""
    for index, arg in enumerate(argv):
        name = program_name(arg, True)
        rest = argv[index + 1:]
        if name in ('powershell', 'pwsh'):
            yield from ((text, True) for text in _powershell_programs(rest))
        elif name == 'cmd':
            yield from ((text, True) for text in _cmd_programs(rest))
        elif name in ('iex', 'invoke-expression'):
            yield _joined(rest), True
        elif name in ('bash', 'sh', 'zsh', 'dash', 'ksh', 'wsl'):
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
            yield from ((text, True) for text in _cmd_programs(argv[index + 1:]))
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


def piped_shell_refusal(previous, argv):
    """A shell runner with no program of its own, fed by a pipe (`echo "..." | sh`, `| xargs -0 sh -c`), runs the
    text the segment before it printed: that segment's words are judged as a command line."""
    runs_stdin = any(posixpath.basename(arg) in SHELL_RUNNERS for arg in argv) and not list(_shell_programs(argv))
    if not runs_stdin:
        return None
    for program in [' '.join(previous[1:])] + [arg for arg in previous[1:] if WHITESPACE.search(arg)]:
        for inner, _ in segments(program) or []:
            text = inner and session_refusal(inner, 1)
            if text:
                return text
    return None


def session_refusal(argv, depth=0, windows=False, scope=None, piped=False):
    """G7, G8 and G9 on one command; a runner's program (`bash -c "..."`, `eval ...`, powershell -Command, cmd /c, iex)
    is one more command line, parsed in the runner's own dialect (twice deep at most) and judged with G1 too. Other
    quoted text is a message, never a command. windows: PowerShell/cmd rules; scope: Env: facts across segments."""
    scope = scope or WindowsScope()
    if windows:
        scope.piped = piped
        scope.pipe_env = scope.pipe_env and piped
        scope.pipe_named = scope.pipe_named and piped
        env_text = windows_env_refusal(argv, scope)
        scope.update(argv)
    else:
        env_text = env_refusal(argv)
    text = sessions_refusal(argv, windows) or env_text or agentapi_refusal(argv)
    if text or depth >= 2:
        return text
    if windows:
        if program_name(argv[0], True) in TEXT_COMMANDS:
            return None
        programs = windows_programs(argv)
    else:
        programs = _shell_programs(argv)
    for program, dialect in programs:  # each program judged in its own dialect, whatever the host
        inner_scope = WindowsScope()
        for inner, flag in (_windows_parse if dialect else segments)(program) or []:
            text = inner and (python_refusal(inner, flag, dialect)
                              or session_refusal(inner, depth + 1, dialect, inner_scope, flag and dialect))
            if text:
                return text
    return None


def judge(payload, home, platform='linux'):
    """Deny text for the payload's command, or None. home = posix string. platform 'win32' = PowerShell/cmd rules
    (G1, G7, G8, G9); anything else = POSIX shell rules (G1, G5, G7, G8, G9)."""
    found = command_of(payload)
    if found is None:
        return None
    command, cwd = found
    windows = platform == 'win32'
    parsed = _windows_parse(command) if windows else segments(command)
    if parsed is None:
        return None
    previous = []
    scope = WindowsScope()
    for argv, stdin in parsed:
        if not argv:
            continue
        if windows:
            text = python_refusal(argv, stdin, True) or session_refusal(argv, 0, True, scope, stdin)
        else:
            text = (python_refusal(argv, stdin) or search_refusal(argv, cwd, home) or session_refusal(argv)
                    or (stdin and piped_shell_refusal(previous, argv)))
        previous = argv
        if text:
            return text
    return None


def main(stdin_text, home, platform=sys.platform):
    """Hook output for one stdin payload: deny JSON or ''."""
    if (home / '.gemini' / 'cide' / 'guard-log').exists():  # opt-in: record raw payloads to learn Antigravity's shape
        try:
            with open(home / '.gemini' / 'cide' / 'guard-stdin.jsonl', 'a', encoding='utf-8', newline='\n') as log:
                log.write(stdin_text.replace('\r', '').replace('\n', '') + '\n')
        except OSError:
            pass
    try:
        payload = json.loads(stdin_text)
    except ValueError:
        return ''
    text = judge(payload, home.as_posix(), platform)
    return json.dumps({'decision': 'deny', 'reason': text}) if text else ''


def hook_output(raw, home, platform=sys.platform):
    """main() on stdin's bytes, never raising: undecodable bytes are replaced; any error (RecursionError from deep
    JSON) -> '' = allowed."""
    try:
        return main(raw.decode('utf-8', 'replace'), home, platform)
    except Exception:
        return ''


if __name__ == '__main__':
    output = hook_output(sys.stdin.buffer.read(), Path.home())
    if output:
        print(output)
    sys.exit(0)
