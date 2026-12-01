"""The command guard's Windows dialect (PowerShell, cmd): split from guard.py (plan B Global Constraints), and the
word helpers both dialects share. Imports nothing of guard.py's: guard.py loads this file by path and imports from it.
Stdlib only, Python 3.10+."""
import base64
import fnmatch
import ntpath
import posixpath
import re

PROGRAM_SUFFIX = re.compile(r'\.(exe|bat|cmd|com)$')


def program_name(arg, windows=False):
    """The command a path names: Windows paths split on backslash and slash, ignore case and the .exe/.bat/.cmd
    suffix."""
    if not windows:
        return posixpath.basename(arg)
    return PROGRAM_SUFFIX.sub('', ntpath.basename(arg).lower())


ASSIGNMENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*=')
WHITESPACE = re.compile(r'\s')


ENV_REFUSAL = ('guard G8: CLAUDE_CODE_SESSION_ID and CLAUDE_PID name a Claude Code session, and every ANTIGRAVITY_ '
               'variable marks an Antigravity chat; this harness never sets, clears, exports or unsets them (env -i '
               'clears them all). Name yourself with the --external flag of the inbox verbs.')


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


def _windows_parse(command, cmd=False):
    """[(argv, piped)] per simple command of a PowerShell/cmd line; None when a quote is left open. Split on ; && ||
    | & and a newline; a leading `&` is dropped (the word is a CalledWord); piped = fed by `|` or `<`. Quotes: "" with
    backtick escape, '' ; backslash is plain; `#` and `<# #>` comment; redirects (`> f`, `2>&1`, `*>> f`, `a>f`) are
    dropped with their target; braces and parentheses stay in words. cmd: cmd's line, where `#` and `<#` are plain
    (T3-N4)."""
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
        elif char == '#' and not started and not cmd:
            while index < size and command[index] not in '\r\n':
                index += 1
        elif char == '<' and following == '#' and not started and not cmd:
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
    prints it; a wrapper before it runs it: `Start-Process [-FilePath] $env:..`), `agy` with no argument or any beyond
    the harmless ones. The variable or `agy` as a plain argument (`echo $env:..`, `--target agy`) is no call, nor a
    `command -v` lookup (T3-N2)."""
    program = _program_word(argv)
    if program is None:
        return None
    if WHITESPACE.search(program) and not re.search(r'[\\/]', program) and not isinstance(program, CalledWord):
        return None  # a quoted sentence (`"agentapi list" | Set-Content f`) is text, not a program
    name = program_name(program, True)
    at = argv.index(program)
    before = [program_name(word, True) for word in argv[:at]]
    if 'command' in before and any(word in ('-v', '-V') for word in argv[before.index('command') + 1:at]):
        return None  # `command -v agy` looks the name up and runs nothing (T3-N2)
    args = argv[at + 1:]
    called = isinstance(program, CalledWord) or at > 0  # after `.` or a wrapper: run (T3-N3)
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
