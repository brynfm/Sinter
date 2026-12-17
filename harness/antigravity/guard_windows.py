"""The command guard's Windows dialect (PowerShell, cmd): split from guard.py (plan B Global Constraints), and the
word helpers both dialects share, and G5's drive search (both dialects).
Imports nothing of guard.py's: guard.py loads this file by path and imports from it.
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


class StringWord(str):
    """The first word of a command opened by a quote or `@'`/`@"`: a string PowerShell prints, never a program (GR-1)."""


def _windows_parse(command, cmd=False):
    """[(argv, piped)] per simple command of a PowerShell/cmd line; None when a quote is left open. Split on ; && ||
    | & and a newline; a leading `&` is dropped (the word is a CalledWord); piped = fed by `|` or `<`. Quotes: "" with
    backtick escape, '' ; backslash is plain; `#` and `<# #>` comment; redirects (`> f`, `2>&1`, `*>> f`, `a>f`) are
    dropped with their target; braces and parentheses stay in words. cmd: cmd's line, where `#` and `<#` are plain
    (T3-N4)."""
    result = []
    argv = []
    token = []
    started = quoted = skip_target = piped = reads_file = called = string = False

    def end_token():
        nonlocal token, started, quoted, skip_target, called, string
        if started:
            if skip_target:
                skip_target = False
            else:
                word = ''.join(token)
                argv.append(CalledWord(word) if called and not argv else StringWord(word) if string and not argv
                            else word)
                called = False
        token, started, quoted, string = [], False, False, False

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
            string = string or not started or token == ['@']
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


# --- POSIX line reader for the Codex profile (G-8, GR-1); AG reads POSIX lines with guard.segments alone ---

_DELIMITER_STOPS = ' \t\r\n;|&<>()'
SHELL_EXPANDS = re.compile(r'[$`\\%]')  # a shell reading this text expands or escapes it: what runs is unknown


def _delimiter(text, at):
    """(heredoc delimiter word with its quotes removed, index after it); '' when none."""
    while at < len(text) and text[at] in ' \t':
        at += 1
    word = []
    while at < len(text) and text[at] not in _DELIMITER_STOPS:
        char = text[at]
        if char in '\'"':
            close = text.find(char, at + 1)
            if close < 0:
                return '', len(text)
            word.append(text[at + 1:close])
            at = close + 1
        elif char == '\\' and at + 1 < len(text):
            word.append(text[at + 1])
            at += 2
        else:
            word.append(char)
            at += 1
    return ''.join(word), at


def _here_word(text, at):
    """GR-1: `<<<`'s word from at -> (its text, None when the shell expands it: $, backtick, backslash; index after
    it); None: a quote left open."""
    while at < len(text) and text[at] in ' \t':
        at += 1
    start, parts = at, []
    while at < len(text) and text[at] not in _DELIMITER_STOPS:
        if text[at] in '\'"':
            close = text.find(text[at], at + 1)
            if close < 0:
                return None
            parts.append(text[at + 1:close])
            at = close + 1
        else:
            parts.append(text[at:at + 2] if text[at] == '\\' else text[at])
            at += len(parts[-1])
    return (None if SHELL_EXPANDS.search(text[start:at]) else ''.join(parts)), at


def posix_lines(text):
    """[(line, [here-string words, heredoc bodies])] split on unquoted newlines; each `<<`/`<<-`/`<<<` rewritten as a
    plain `<` (the rest of its line judged); bodies taken out (None: a word the shell expands). None: left open."""
    lines, line, pending, here = [], [], [], []
    quote, word_start, at = None, True, 0
    while at < len(text):
        char = text[at]
        if quote == "'" or (quote == '"' and char not in '"\\'):
            quote = None if char == quote else quote
            line.append(char)
            at += 1
        elif char == '\\':
            line.append(text[at:at + 2])
            at += 2
        elif char in '\'"':
            quote = None if quote == char else char
            line.append(char)
            at += 1
        elif char == '#' and word_start:
            end = text.find('\n', at)
            at = len(text) if end < 0 else end
        elif char == '\n':
            at += 1
            bodies = []
            for delimiter, tabs in pending:
                body = []
                while True:
                    if at >= len(text):
                        return None
                    end = text.find('\n', at)
                    end = len(text) if end < 0 else end
                    raw, at = text[at:end], end + 1
                    if (raw.rstrip('\r').lstrip('\t') if tabs else raw.rstrip('\r')) == delimiter:
                        break
                    body.append(raw)
                bodies.append('\n'.join(body))
            lines.append((''.join(line), here + bodies))
            line, pending, here, word_start = [], [], [], True
            continue
        elif text.startswith('<<<', at):
            found = _here_word(text, at + 3)
            if found is None:
                return None
            here.append(found[0])
            at = found[1]
            line.append(' < _heredoc_ ')
        elif text.startswith('<<', at):
            tabs = text.startswith('<<-', at)
            delimiter, at = _delimiter(text, at + (3 if tabs else 2))
            if not delimiter:
                return None
            pending.append((delimiter, tabs))
            line.append(' < _heredoc_ ')
        else:
            line.append(char)
            at += 1
        word_start = char in ' \t;|&(' or (char == '\n')
    if quote or pending:
        return None
    lines.append((''.join(line), here))
    return lines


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


# --- G5 on Windows: recursive listings and Windows paths (ported from mods/guard/hooks/drivesearch.ts) ---
# Blind, as the mod (drivesearch.ts header): commands built at run time, aliases or functions set in a profile,
# PowerShell splatting (`gci @options`).
WINDOWS_SEARCHES = {'ls', 'dir', 'gci', 'get-childitem', 'where', 'tree', 'find'}
HOME_OR_DRIVE_VARIABLE = re.compile(
    r'^(\$\{?(env:)?(HOME|USERPROFILE|HOMEDRIVE|SYSTEMDRIVE)\}?|%(USERPROFILE|HOMEDRIVE|SYSTEMDRIVE)%)$', re.I)
GIT_BASH_DRIVE = re.compile(r'^/(cygdrive/|mnt/)?[a-z]/*$', re.I)  # /c, /cygdrive/c, /mnt/c: a whole drive
RECURSE = re.compile(r'^-r(e(c(u(r(s(e)?)?)?)?)?)?(:\$true)?$', re.I)  # -Recurse:$true too (j396 M2)
DEPTH = re.compile(r'^-de(p(t(h)?)?)?(:.*)?$', re.I)  # `-Depth:N` too (j439 M1)
# Every prefix of -Path, -PSPath, -LiteralPath; ambiguous -p, -l count too: over-refusing is safe (j439 R1)
POWERSHELL_PATH = re.compile(r'^-(p(a(t(h)?)?)?|ps(p(a(t(h)?)?)?)?|l(i(t(e(r(a(l(p(a(t(h)?)?)?)?)?)?)?)?)?)?|lp)$', re.I)
POWERSHELL_VALUE = re.compile(r'^-(filter|include|exclude|attributes|depth|de|dep|dept|fi|in|ex|at)$', re.I)
CMD_SWITCH = re.compile(r'^//?[a-z?](:.*)?$', re.I)  # `/?` = help, never a root (M4)
GLUED_SWITCHES = re.compile(r'^(//?[a-z?](:[^/]*)?){2,}$', re.I)  # cmd's `/s/b` = `/s /b` (M2)
# tree/where split glued text only into their own switches: Git Bash's `tree /c/d` is a path (j439 M3)
KNOWN_SWITCHES = {'tree': 'fa?', 'where': 'rqft?'}
HELP = re.compile(r'^//?\?$')
# Git Bash's ls/dir recursion: -R alone or combined (-lR, -1R), --recursive down to --rec (j439 review M3)
POSIX_RECURSIVE = re.compile(r'^(-[a-zA-Z0-9]*R|--rec(u(r(s(i(v(e)?)?)?)?)?)?$)')


def _colon(arg):
    """`-Name:value` -> (`-Name`, value); no colon -> (arg, '')."""
    flag, _, value = arg.partition(':')
    return flag, value.strip()


def _flag_value(args, at):
    """(value, index past it) of the flag at args[at]: after its colon, else the next word unless that word is a flag
    (then none: N1)."""
    value = _colon(args[at])[1]
    if value:
        return value, at + 1
    if at + 1 < len(args) and not args[at + 1].startswith('-'):
        return args[at + 1], at + 2
    return None, at + 1


ABSOLUTE = re.compile(r'^([A-Za-z]:|[/\\~$%])')  # drive, root, home or a variable: its meaning needs no cwd


def _listed(text):
    """PowerShell's comma list `C:/,C:/Dev`: each item a root (j439 (b))."""
    return [part for part in text.split(',') if part]


def _depth(args):
    """The number after `-Depth`, `-Depth:N` or `-Depth: N` (any prefix down to -de); None when absent. Unreadable
    (`0x32`, `5kb`, none) = past any bound: fails closed (j439 (a))."""
    at = next((index for index, arg in enumerate(args) if DEPTH.match(arg)), None)
    if at is None:
        return None
    try:
        return int(_flag_value(args, at)[0])
    except (TypeError, ValueError):
        return float('inf')


def _cmd_switches(args, known=None):
    """Glued switches split; known: the letters a split may yield, else the text stays one word."""
    out = []
    for arg in args:
        parts = re.findall(r'//?[^/]+', arg) if GLUED_SWITCHES.match(arg) else [arg]
        if known is not None and not all(part.lstrip('/')[:1].lower() in known for part in parts):
            parts = [arg]
        out.extend(parts)
    return out


def windows_search_roots(name, args, powershell, max_depth, posix=False):
    """The folders a Windows command walks recursively, as typed; None when it is no recursive search. `dir /s` in
    either dialect; PowerShell: Get-ChildItem and its aliases with -Recurse (any prefix) unless -Depth is bounded;
    `where /r ROOT`; `tree`; Windows `find` is a text search of named files: none. `-Depth N` past max_depth recurses
    alone; glued cmd switches split (tree/where: only into their own); `/?` = help only, no root (j439 M2), for dir
    only when no other reading recurses (PowerShell: a value; Git Bash: a path). posix: Git Bash's dir (ls -R rule)."""
    if name in ('dir', 'where', 'tree'):
        args = _cmd_switches(args, KNOWN_SWITCHES.get(name))
        help_asked = any(HELP.match(arg) for arg in args)
        if help_asked and name != 'dir':
            return None
        if help_asked and not _other_recursion(args, max_depth):
            return None
    if name == 'dir' and any(re.match(r'^//?s$', arg, re.I) for arg in args):
        return [arg for arg in args if not CMD_SWITCH.match(arg)] or ['.']
    if name == 'dir' and posix:
        return ([arg for arg in args if not arg.startswith('-')] or ['.']) if posix_recursive(args) else None
    if name == 'where':
        at = next((index for index, arg in enumerate(args) if re.match(r'^//?r$', arg, re.I)), None)
        root = None if at is None else next((arg for arg in args[at + 1:] if not arg.startswith('/')), None)
        return None if root is None else [root]  # the first word past /r that is no switch (j439 (c))
    if name == 'tree':
        return [arg for arg in args if not arg.startswith('-') and not re.match(r'^/[fa?]$', arg, re.I)] or ['.']
    if name == 'find' or not powershell:
        return None
    depth = _depth(args)
    if depth is not None and depth <= max_depth:
        return None
    if depth is None and not any(RECURSE.match(arg) for arg in args):
        return None
    roots, values = [], []  # values: a flag's value typed absolute, also a root (j439 R2: `-Filter "-in" C:/`)
    at = 0
    while at < len(args):
        arg = args[at]
        flag = _colon(arg)[0] if arg.startswith('-') else ''
        if POWERSHELL_PATH.match(flag):  # `-Path:X` too (j439 review M1)
            value, at = _flag_value(args, at)
            roots.extend(_listed(value or ''))
        elif POWERSHELL_VALUE.match(flag):
            value, at = _flag_value(args, at)
            if value and ABSOLUTE.match(value):
                values.extend(_listed(value))
        else:
            if not arg.startswith('-'):
                roots.extend(_listed(arg))
            at += 1
    return (roots or ['.']) + values


def posix_recursive(args):
    return any(POSIX_RECURSIVE.match(arg) for arg in args)


def _other_recursion(args, max_depth):
    """Recursion by PowerShell's or Git Bash's reading of dir: then `/?` is a value or a path, not help (j439 I1)."""
    depth = _depth(args)
    return (depth is not None and depth > max_depth) or any(RECURSE.match(arg) for arg in args) or posix_recursive(args)


def _slashed(path):
    return path.replace(ntpath.sep, '/')


def _rooted(text, cwd, home):
    """text (slashes) as an absolute path, or None when unknown: `~` = home; `/x` (either slash) = on the cwd's drive; relative =
    under the cwd."""
    if text == '~' or text.startswith('~/'):
        return home + text[1:]
    if re.match(r'^[A-Za-z]:', text):
        return text
    base = _slashed(cwd) if cwd else None
    if text.startswith('/'):
        drive = re.match(r'^[A-Za-z]:', base or '')
        return (drive.group(0) if drive else '') + text
    if base is None or not (base.startswith('/') or re.match(r'^[A-Za-z]:/', base)):
        return None
    return base + '/' + text


def _comparable(path):
    return ntpath.normpath(path).replace(ntpath.sep, '/').rstrip('/').lower()


def windows_drive_path(path, cwd, home, posix=True):
    """Whether a Windows path names a drive, the root, the home folder or the folder holding the homes. Backslash =
    slash, case ignored; cut from the first segment holding a wildcard (`C:/*.sln` walks C:/); $HOME,
    $env:USERPROFILE, %USERPROFILE%, ~ = home; Git Bash drives (/c, /cygdrive/c, /mnt/c) count when posix (Git Bash's
    dialect); PowerShell/cmd read `/d` as the folder `/d` on the cwd's drive (M3). Other variables: unknown, allowed."""
    if path == '':
        return False
    text = re.sub(r'/[^/]*[*?].*$', '/', _slashed(path))
    if HOME_OR_DRIVE_VARIABLE.match(text.rstrip('/')):
        return True
    if re.match(r'^/+$', text) or (posix and GIT_BASH_DRIVE.match(text)):
        return True
    if re.search(r'[$`*?%]', text):
        return False
    full = _rooted(text, cwd, home)
    if full is None:
        return False
    target = _comparable(full)
    if target == '' or re.match(r'^[a-z]:$', target):
        return True
    home_folder = _comparable(home)
    return target == home_folder or target == posixpath.dirname(home_folder)


# G5 POSIX (and the search dispatch for both dialects): moved from guard.py (size split); guard.py keeps the
# fail-open wrapper _drive_search, which calls search_refusal through guard.py's own name.
MAX_DEPTH = 3  # `find / -maxdepth 2`: a bounded look at the top of a drive stays allowed
HOME_VARIABLE = re.compile(r'^\$\{?(HOME|USERPROFILE)\}?$')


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


def _search_roots(name, args, dialect=False):
    """The folders a command searches through recursively, as typed; None when it is no recursive search. dialect:
    True = PowerShell, 'cmd' = cmd, False = POSIX."""
    if dialect and name in WINDOWS_SEARCHES:
        return windows_search_roots(name, args, dialect is True, MAX_DEPTH)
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
    if name == 'ls':  # -R, also combined (-lR, -1R), or --recursive down to --rec (j439 M4, review M3)
        return _or_here(_words(args)) if posix_recursive(args) else None
    if name == 'dir':  # Git Bash's dir: the mod's rule (/s, /?, -R)
        return windows_search_roots('dir', args, False, MAX_DEPTH, posix=True)
    return None


def search_refusal(argv, cwd, home, dialect=False, host_windows=None):
    """G5: a recursive search over a whole drive or home folder. dialect: the command's (True PowerShell, 'cmd',
    False POSIX); host_windows (default: dialect is Windows): paths judged as Windows paths (a Git Bash program on
    Windows too)."""
    name = program_name(argv[0], bool(dialect))
    roots = _search_roots(name, argv[1:], dialect)
    if roots is None:
        return None
    if bool(dialect) if host_windows is None else host_windows:
        root = next((path for path in roots if windows_drive_path(path, cwd, home, not dialect)), None)
    else:
        root = next((path for path in roots if drive_path(path, cwd, home)), None)
    if root is None:
        return None
    return (
        f'guard G5: `{name} {root}` searches a whole drive or home folder. It can run for hours, slows everything '
        'on this machine, and keeps running after the agent that started it is gone. Search the folder the file is '
        "in. Sinter's skills are in ~/.gemini/config/plugins/sinter/skills/<name>.")


def windows_location(argv, cwd, home, posix=False, git_bash=False):
    """The cwd after a PowerShell/cmd segment: cd, Set-Location, pushd... move it (`cd /d X` too); a target that
    cannot be read (a variable) makes it unknown (None); any other command leaves it. posix: `/x` is a path, no
    switch; git_bash (posix on Windows): `/c/x`, `/cygdrive/c/x`, `/mnt/c/x` = `c:/x`."""
    if program_name(argv[0], True) not in WIN_LOCATION:
        return cwd
    args = argv[1:]
    target = None
    at = 0
    while at < len(args):
        arg = args[at]
        if re.match(r'^-stackname$', arg, re.I):  # its value names a stack, never the target (as the mod)
            at += 2
            continue
        if arg.startswith('-') and POWERSHELL_PATH.match(_colon(arg)[0]):  # `-Path:X` too (j439 R1)
            target, at = _flag_value(args, at)
            if target is not None:
                break
            continue
        if not arg.startswith('-') and (posix or not CMD_SWITCH.match(arg)):
            target = arg
            break
        at += 1
    if target is None:
        return cwd
    text = _slashed(target)
    if HOME_OR_DRIVE_VARIABLE.match(text.rstrip('/')):
        return home if re.search(r'HOME\}?/*$|USERPROFILE', text, re.I) else None  # `${HOME}` too (M5)
    if re.search(r'[$`*?%]', text):
        return None
    drive = re.match(r'^/(?:cygdrive/|mnt/)?([a-z])(?=/|$)', text, re.I) if git_bash else None
    if drive:
        text = drive.group(1) + ':' + (text[drive.end():] or '/')
    return _rooted(text, cwd, home)
