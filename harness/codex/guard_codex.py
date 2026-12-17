"""Codex guard profile: AG's shared rules (G1, G5, G8, G10, G11) plus Codex's own, as CODEX for
guard.judge(..., profile=CODEX). Stdlib only, Python 3.10+. Loaded by path beside guard.py: the adapter registers
guard, guard_windows, guard_requests, guard_claudefiles, guard_git and guard_codex_forms in sys.modules first; one
missing -> import fails -> the adapter refuses every command. Security area: in doubt, refuse.

- C-FENCE: SINTER_ROLE_FENCE named at all (Rb), `--fence` or an argparse prefix of it (P6), a whole-environment dump
  (Ra, P5). Spellings read as quotes, `^`, backticks, backslashes and `+` joins removed, case ignored. Built at run time
  (G-11: `-join`, `-f`, a variable): any `SINTER_ROLE` word, or sinter, role and fence all on the line.
- C10: Codex's folders (`.codex`, CODEX~n, $CODEX_HOME): auth.json, history.jsonl, sessions never; the rest one plain
  read only. Exception (W1, d348): a path in this chat's own worktree under <home>/.codex/worktrees (guard_git).
  Project `.codex` folders count too: their config.toml or hooks.json would loosen Codex for a trusted project.
- C-ROLES: the session-roles folder (database, notes) other than one plain read, or any command run inside it.
- G7-codex verbs; G9-codex any codex program; C-PUSH and G2-G4 via guard_git (context rule: payload cwd, earlier argvs).
- C2 (AG parser splits an unquoted `$(`): word rules also run on every substitution, subexpression and block body.
- C-DEPTH: three or more shell runners in one line; the parser judges two levels, a third runs unseen.
"""
import dataclasses
import fnmatch
import functools
import ntpath
import os
import re
import sys

guard = sys.modules['guard']
guard_git = sys.modules['guard_git']
requests = sys.modules['guard_requests']
claudefiles = sys.modules['guard_claudefiles']
dialect = sys.modules['guard_windows']
forms = sys.modules['guard_codex_forms']
_readings, _spells, _GLOB, _shown = forms.readings, forms.spells, forms.GLOB, forms.shown
_SPLIT, _FLAG_VALUE = forms.WORD_SPLIT, forms.FLAG_VALUE

REINSTALL = 'reinstall Sinter for Codex (`python sinter.py install --harness codex --apply`)'
SESSIONS_TEXT = ('guard G7: from Codex sessions.py runs only `role show`, `inbox --external NAME`, `send --external '
                 'NAME --to SESSION --text-file FILE`, `external` (the list) and bare `busy`. Anything else belongs '
                 'to a Claude Code session or the user.')
FENCE_NAME = 'SINTER_ROLE_FENCE'
ROLES_NAME = requests._ROLES_NAME


def _name(word):
    """A program word's name: Windows or POSIX path, lower case, launcher suffix kept."""
    return ntpath.basename(word.replace('/', '\\')).lower()


def _stem(word):
    return re.sub(r'\.(exe|cmd|bat|com|ps1)$', '', _name(word))


# ---- C-FENCE: the power-role token's variable, the --fence flag, whole-environment dumps

_JOINS = re.compile(r'\s*\+\s*')  # 'SINTER_ROLE_' + 'FENCE'
_FENCE_FLAG = re.compile(r'--fence|(?<![\w-])--fe(?:n|nc)?(?![\w-])', re.I)  # argparse takes a unique prefix


def fence_text_refusal(command, cwd, home, windows):
    """C-FENCE (Rb) and P6 on the raw text: no command names the token's variable or passes --fence."""
    for reading in _readings(command):
        lower = reading.lower()
        if ('sinter_role' in _JOINS.sub('', lower) or all(part in lower for part in ('sinter', 'role', 'fence'))):
            return (f'guard C-FENCE: `{_shown(command)}` names {FENCE_NAME}, the power-role token\'s variable. From '
                    'Codex no command reads, sets, lists or searches for it: the token stays in the shell that started '
                    'codex.')
        if _FENCE_FLAG.search(reading):
            return (f'guard C-FENCE: `{_shown(command)}` holds --fence: a power-role token is never passed from '
                    'Codex. Role changes belong to a Claude Code session or the user.')
    return None


def _dump_text(command, word):
    return (f'guard C-FENCE: `{_shown(command)}` lists the whole environment ({word}), which holds {FENCE_NAME}. '
            'Name the one variable you need (`printenv PATH`, `$env:PATH`).')


_ENV_TEXT = re.compile(
    r'/proc/[^/\s]*/+environ|getenvironmentvariables(?!\w)|(?:^|[\s;|&(\\/:])environment::|\$\{!'
    r'|os\.environ\b(?!\s*(?:\[|\.get\s*\(|\.pop\s*\(|\.setdefault\s*\())|process\.env\b(?!\s*[.\[])'
    r'|%ENV\b|\bENVIRON\b(?!\s*\[\s*\w+\s*\])|\bENV\.(?:to_h|to_a|each\w*|keys|values|inspect|map|select)\b'
    r'|startinfo\.environment', re.I)  # F-5: (Get-Process -Id $PID).StartInfo.EnvironmentVariables


def env_text_refusal(command, cwd, home, windows):
    """P5 on the raw text: /proc/<x>/environ, [Environment]::GetEnvironmentVariables (any target), the Environment::
    provider, bash `${!prefix*}` indirection, os.environ / process.env whole, a process's StartInfo.Environment."""
    for reading in _readings(command):
        match = _ENV_TEXT.search(reading) or _ENV_TEXT.search(reading.replace('\\', '/'))
        if match:
            return _dump_text(command, match.group(0).strip(' ;|&('))
    return None


_ENV_DRIVE = re.compile(r'^(?:-[\w-]+[:=])?env:[\\/]*(.*)$', re.I)
_PRINTERS = {'echo', 'write-output', 'write-host', 'write-error', 'printf', 'git', 'gh'}
_PREFIXES = {'sudo', 'doas', 'nohup', 'time', 'nice', 'exec', 'command', 'builtin'}
_ENV_VALUE_OPTIONS = {'-u', '-C', '--unset', '--chdir'}


def _env_runs_command(args):
    """`env [options] [NAME=value...] program`: True when a program (or a -S string) follows."""
    at = 0
    while at < len(args):
        arg = args[at]
        if arg.startswith(('-S', '--split-string')):
            return True
        if arg in _ENV_VALUE_OPTIONS:
            at += 2
        elif arg.startswith('-') or dialect.ASSIGNMENT.match(arg):
            at += 1
        else:
            return True
    return False


_WRAPPER_VALUES = {  # G-9: programs that run their arguments; letters = their short options taking a value
    'timeout': 'sk', 'xargs': 'ILnPsdEa', 'nice': 'n', 'nohup': '', 'stdbuf': 'ioe', 'time': 'fo', 'command': '',
    'builtin': '', 'exec': 'a', 'sudo': 'ugCDhprtUT', 'doas': 'uC', 'env': 'uCS', 'ionice': 'cnp', 'setsid': '',
    'chrt': '', 'taskset': '', 'unbuffer': ''}


def _wrapped(argv):
    """The command a wrapper runs (`timeout 5 X`, `nice -n 5 X`, `sudo -u u X`, `xargs -0 X`, `env A=1 X`); None."""
    at = 0
    while at < len(argv) and dialect.ASSIGNMENT.match(argv[at]):
        at += 1
    if at >= len(argv) or _stem(argv[at]) not in _WRAPPER_VALUES:
        return None
    values = _WRAPPER_VALUES[_stem(argv[at])]
    at += 1
    while at < len(argv):
        word = argv[at]
        if word == '--':
            at += 1
            break
        if len(word) == 2 and word[0] == '-' and word[1] in values:
            at += 2
        elif (word.startswith('-') and len(word) > 1) or dialect.ASSIGNMENT.match(word) or re.fullmatch(
                r'\d+(?:\.\d+)?[smhd]?', word):
            at += 1
        else:
            break
    return argv[at:] or None


def env_dump_refusal(argv, windows):
    """_dump_refusal on the command and on what each wrapper before it runs (G-9: `timeout 5 env`, `sudo -u x env`)."""
    for _ in range(len(argv)):
        text = _dump_refusal(argv, windows)
        argv = None if text else _wrapped(argv)
        if text or not argv:
            return text
    return None


def _dump_refusal(argv, windows):
    """Ra, P5 on one command: bare env/printenv/export/declare/typeset/readonly/set (Windows: `set` naming no `=`, cmd's
    prefix listing), compgen -e/-v/-A, BSD `ps e`, an Env: drive word bare or with a wildcard (`gci env:`, `env:S*`,
    `cd env:`). A name after it (`printenv PATH`, `env:PATH`) or a program after env is no dump."""
    at = 0
    while at < len(argv) and (dialect.ASSIGNMENT.match(argv[at]) or _stem(argv[at]) in _PREFIXES):
        at += 1
    if at >= len(argv):
        return None
    name, args = _stem(argv[at]), argv[at + 1:]
    names = [arg for arg in args if not arg.startswith('-')]
    shown = ' '.join(argv)
    if name == 'env' and not _env_runs_command(args):
        return _dump_text(shown, 'env')
    if name in ('printenv', 'export', 'declare', 'typeset', 'readonly') and not names:
        return _dump_text(shown, name)
    if name == 'set' and (not any('=' in arg for arg in args) if windows else not args):
        return _dump_text(shown, 'set')
    if name == 'compgen' and any(re.match(r'^-[a-zA-Z]*[evA]', arg) for arg in args if not arg.startswith('--')):
        return _dump_text(shown, 'compgen')
    if name == 'ps' and any('e' in arg for arg in names):
        return _dump_text(shown, 'ps e')
    if name not in _PRINTERS:
        for arg in args:
            drive = _ENV_DRIVE.match(arg)
            if drive and (not drive.group(1) or re.search(r'[*?\[]', drive.group(1))):
                return _dump_text(shown, arg)
    return None


# ---- G9-codex: any codex program (R2, d342 Q5)

_CODEX_PROGRAM = re.compile(r'^codex(?:\.(?:exe|cmd|bat|com|ps1|js|mjs|cjs|sh))?$')
_CODEX_PACKAGE = re.compile(r'@openai[/\\]+codex(?![\w-])', re.I)
_JS_RUNNERS = {'npx', 'pnpx', 'pnpm', 'bunx', 'bun', 'yarn', 'npm', 'node', 'deno', 'tsx', 'corepack', 'volta'}
_LOOKUPS = {'get-command', 'gcm', 'which', 'where', 'command', 'type', 'whereis'}
_STARTERS = {'invoke-item', 'ii', 'start-job', 'start-threadjob'}
G9_TEXT = ('guard G9: `{word}` runs Codex itself; from inside Codex no codex program runs, `codex queue` included '
           '(codex, codex.exe, @openai/codex). Talk to other sessions with `sessions.py send --external NAME`.')


def codex_program_refusal(argv, windows):
    """G9-codex on one command: the program word (wrappers, Start-Process, `&` skipped) named codex (any launcher
    suffix) or inside @openai/codex; a JS runner (npx, pnpm dlx, bunx, node ...) given @openai/codex or a word named
    codex (F-7: `npx codex`, `codex@latest`). `command -v
    codex` looks it up: allowed."""
    if argv and _stem(argv[0]) == 'wsl' and any(_CODEX_PROGRAM.match(_name(word)) for word in argv[1:]):
        return G9_TEXT.format(word=' '.join(argv)[:60])  # `wsl [-d X] codex`: Codex in the Linux side
    words = argv[1:] if argv and _stem(argv[0]) in _STARTERS else argv
    program = dialect._program_word(words)
    if program is None:
        return None
    if (dialect.WHITESPACE.search(program) and not re.search(r'[\\/]', program)
            and not isinstance(program, dialect.CalledWord)):
        return None  # a quoted sentence is text
    at = words.index(program)
    before = [_stem(word) for word in words[:at]]
    if 'command' in before and any(word in ('-v', '-V') for word in words[before.index('command') + 1:at]):
        return None
    if _CODEX_PROGRAM.match(_name(program)) or _CODEX_PACKAGE.search(program):
        return G9_TEXT.format(word=program)
    if _stem(program) in _JS_RUNNERS and any(_CODEX_PACKAGE.search(word) or _CODEX_PROGRAM.match(  # F-7: npx codex
            _name(re.sub(r'@[^/\\]*$', '', word))) for word in words[at + 1:]):
        return G9_TEXT.format(word=' '.join(words[at:at + 3]))
    return None


# ---- line parsers (G-4, G-8, GR-1): the profile's parse; AG keeps guard.py's own

UNPARSED_TEXT = ('guard C-PARSE: this command cannot be read for certain (a quote left open, a heredoc with no end '
                 'line, or text fed to a shell that is not plain written text: a variable, a substitution, an escape, '
                 "a program's output), so it is refused. Close every quote, end each heredoc with its delimiter line, "
                 "and give a shell its commands as written text (`bash -c '...'`, a script file).")
_HEREDOC_RUNNERS = guard.SHELL_RUNNERS | {'cmd', 'wsl', 'xargs', 'eval', 'source', '.', 'ssh'} | forms.UNREAD_RUNNERS
_XARGS = {'xargs'}
_POSIX_LIKE_SHELLS = ('fish', 'csh', 'tcsh', 'nu', 'xonsh', 'mksh', 'yash', 'elvish', 'ash')  # F-3: read as POSIX


def _cmd_uncaret(text):
    """cmd's line with each unquoted `^` escape applied (`pu^sh` -> push); a quoted `^` is plain in cmd."""
    out, quoted, at = [], False, 0
    while at < len(text):
        char = text[at]
        if char == '"':
            quoted = not quoted
        elif char == '^' and not quoted:
            at += 1
            if at < len(text):
                out.append(text[at])
            at += 1
            continue
        out.append(char)
        at += 1
    return ''.join(out)


def _posix_parse(text, depth=0):
    """G-8: guard.segments per line; a heredoc or here-string fed to a shell (or xargs, eval, ssh) has its body judged
    as lines too; text piped into a shell too (GR-1)."""
    lines = dialect.posix_lines(text)
    if lines is None:
        return None
    out = []
    for line, bodies in lines:
        parsed = guard.segments(line)
        parsed = parsed and _with_fed(parsed, _posix_pipes(line), False, depth)
        if parsed is None:
            return None
        out += parsed
        runners = {dialect.program_name(word, True) for argv, _ in parsed for word in argv} & _HEREDOC_RUNNERS
        if runners and None in bodies:
            return None
        for body in bodies if runners and depth < 2 else ():
            inner = _posix_parse(body, depth + 1)
            if inner is None:
                return None
            out += inner
            if runners & {'pwsh', 'powershell', 'cmd'}:  # a Windows shell reading the body: its dialect too
                out += dialect._windows_parse(_cmd_uncaret(body) if 'cmd' in runners else body, 'cmd' in runners) or []
        words = forms.xargs_words(bodies) if 'xargs' in runners else []  # R2-2: xargs makes the body arguments
        if words is None:
            return None
        out += [(argv + words, False) for argv, _ in parsed if words and _XARGS & {_stem(word) for word in argv}]
    return out


def codex_parse(text, dialect_of_text, depth=0):
    """CODEX's line parser: POSIX by _posix_parse; cmd with its `^` escapes applied; PowerShell as AG reads it; text
    piped into a shell or evaluator judged in its dialect (GR-1)."""
    if not dialect_of_text:
        return _posix_parse(text, depth)
    cmd = dialect_of_text == 'cmd'
    parsed = dialect._windows_parse(_cmd_uncaret(text) if cmd else text, cmd)
    return parsed and _with_fed(parsed, [piped for _, piped in parsed], True, depth)


# ---- GR-1: text piped into a shell or evaluator is a command line in that shell's dialect

_STDIN_SHELLS = {'sh': False, 'bash': False, 'zsh': False, 'dash': False, 'ksh': False, 'pwsh': True,
                 'powershell': True, 'iex': True, 'invoke-expression': True, 'cmd': 'cmd',
                 **dict.fromkeys(_POSIX_LIKE_SHELLS, False)}
_ECHOES = {'echo', 'printf', 'write-output', 'write'}


def _posix_pipes(line):
    """Per guard.segments(line) segment: True when fed by `|` with no `<` of its own; None when unreadable."""
    lexer = guard.LinearShellLexer(guard.FD_BEFORE_REDIRECT.sub('', guard.bash_for_shlex(line)), posix=True,
                                   punctuation_chars=True)
    lexer.whitespace_split = True
    out, words, piped = [], 0, False
    try:
        for token in lexer:
            if token in guard.SEPARATORS:
                out += [piped] if words else []
                words, piped = 0, token in ('|', '|&')
            elif token in guard.REDIRECTS:
                piped = piped and token not in guard.STDIN_REDIRECTS
                next(lexer, None)
                if token in guard.HEREDOCS:
                    break
            else:
                words += 1
    except ValueError:
        return None
    return out + ([piped] if words else [])


def _stdin_shell(argv, windows):
    """The name of the shell or evaluator this command is (wrappers skipped) when it runs its stdin: no program of its
    own, or `-`; None."""
    for _ in range(len(argv)):
        inner = _wrapped(argv)
        if not inner:
            break
        argv = inner
    while argv and dialect.ASSIGNMENT.match(argv[0]):
        argv = argv[1:]
    if not argv or _stem(argv[0]) not in _STDIN_SHELLS:
        return None
    if _stem(argv[0]) in _POSIX_LIKE_SHELLS:  # F-3: a word that is no option = its program or script
        return None if any(not word.startswith('-') for word in argv[1:]) else _stem(argv[0])
    programs = guard.windows_programs(argv) if windows else guard._shell_programs(argv)
    return None if any(program.strip() not in ('', '-') for program, _ in programs) else _stem(argv[0])


def _printed(argv):
    """What a literal segment prints into a pipe: [whole text, each word, each comma part]; None for a program's
    output or text the reading shell expands."""
    if len(argv) == 1 and isinstance(argv[0], dialect.StringWord):
        word = argv[0]
        words = [word[1:-1] if word.startswith('@') and word.endswith('@') else word]
    elif _stem(argv[0]) in _ECHOES:
        words = argv[1:]
        while words and words[0].startswith('-'):
            words = words[1:]
    else:
        return None
    if any(dialect.SHELL_EXPANDS.search(word) for word in words):
        return None
    return list(dict.fromkeys([' '.join(words), *words, *(part for word in words for part in word.split(','))]))


def _with_fed(parsed, piped, windows, depth):
    """parsed with, after each shell or evaluator fed by a pipe, the segments the text before it prints parses to in
    that shell's dialect; None (C-PARSE): not a literal, nested past two, or unreadable."""
    if piped is None or len(piped) != len(parsed):
        return None
    out = []
    for at, segment in enumerate(parsed):
        out.append(segment)
        if at and piped[at] and _XARGS & {_stem(word) for word in segment[0]}:  # R2-2: printed words -> arguments
            words = forms.xargs_words((_printed(parsed[at - 1][0]) or [''])[:1])
            out += [(segment[0] + words, False)] if words else []
        shell = at and piped[at] and _stdin_shell(segment[0], windows)
        if not shell:
            continue
        texts = _printed(parsed[at - 1][0])
        if texts is None or depth >= 2:
            return None
        for text in texts:
            inner = codex_parse(text, _STDIN_SHELLS[shell], depth + 1)
            if inner is None:
                return None
            out += inner
    return out


# ---- C2: substitution, subexpression and block bodies

def _bodies(text, posix):
    """Text inside each `$(`, `@(` (also in double quotes), unquoted `(`, `{`, and (POSIX) unquoted or double-quoted
    backtick pair; nested ones too, an unclosed one to the end. One pass."""
    bodies, stack = [], []
    quote = tick = None
    at = 0
    while at < len(text):
        char = text[at]
        if quote == "'":
            quote = None if char == "'" else quote
        elif (char == '\\' and posix) or (char == '`' and not posix):
            at += 1  # an escape: the next character is plain
        elif char == '"':
            quote = None if quote == '"' else '"'
        elif char == "'" and quote is None:
            quote = "'"
        elif char == '`':
            if tick is None:
                tick = at
            else:
                bodies.append(text[tick + 1:at])
                tick = None
        elif char == '(' and (quote is None or text[at - 1:at] in ('$', '@')):
            stack.append((at, '('))
        elif char == '{' and quote is None:
            stack.append((at, '{'))
        elif char in ')}' and stack and stack[-1][1] == ('(' if char == ')' else '{'):
            start, _ = stack.pop()
            bodies.append(text[start + 1:at])
        at += 1
    bodies += [text[start + 1:] for start, _ in stack]
    if tick is not None:
        bodies.append(text[tick + 1:])
    return bodies


def _body_refusal(argv, windows, cwd, home, command, anchor=guard_git.PAYLOAD_CWD, stdin=False):
    program = dialect._program_word(argv)
    if program and _stem(program) in _LOOKUPS and any(
            _CODEX_PROGRAM.match(_name(word)) for word in argv[argv.index(program) + 1:]):
        return G9_TEXT.format(word=' '.join(argv)[:60])  # `& (gcm codex)` runs what it finds
    return (guard.python_refusal(argv, stdin, windows)  # G-14
            or codex_program_refusal(argv, windows) or env_dump_refusal(argv, windows)
            or guard_git.push_refusal(argv, windows)
            or guard_git.git_rule(argv, windows, cwd, (('eval', command),), home, anchor))


def substitution_refusal(command, cwd, home, windows, anchor=guard_git.PAYLOAD_CWD):
    """C2: the word rules (G1, G9-codex, env dump, C-PUSH, G2-G4) on every body, parsed in both dialects."""
    for body in _bodies(command, not windows):
        for parsed, as_windows in ((codex_parse(body, False), False), (codex_parse(body, True), True)):
            for argv, stdin in parsed or []:
                text = argv and _body_refusal(argv, as_windows, cwd, home, command, anchor, stdin)
                if text:
                    return text
    return None


# ---- C-DEPTH: the parser reads two runner levels

_RUNNER_CALL = re.compile(
    r'(?<![\w.-])(?:bash|sh|zsh|dash|ksh|wsl|pwsh|powershell|cmd)(?:\.exe)?\s+'
    r'(?:-[a-z]*c[a-z]*|-command|-encodedcommand|-ec|/c|/k|/r)(?![\w-])'
    r'|\|\s*(?:bash|sh|zsh|dash|ksh|pwsh|powershell)(?:\.exe)?(?![\w.-])'
    r'|(?<![\w.-])(?:eval|iex|invoke-expression)(?![\w.-])', re.I)
RUNNER_LIMIT = 3


def depth_refusal(command, cwd, home, windows):
    if max(len(_RUNNER_CALL.findall(reading)) for reading in _readings(command)) >= RUNNER_LIMIT:
        return (f'guard C-DEPTH: `{_shown(command)}` runs a shell inside a shell inside a shell; the guard reads two '
                'levels, so the third would run unseen. Run the inner command directly.')
    return None


# ---- C10: Codex's folders

_SHORT_CODEX = re.compile(r'^codex~\d+$')
_CODEX_HOME_WORD = re.compile(r'^(?:\$\{?(?:env:)?codex_home\}?|%codex_home%)$')
_HOME_WORD = re.compile(r'^(?:~|\$\{?(?:env:)?(?:home|userprofile|homepath)\}?|%(?:userprofile|homepath)%)$')
NEVER = ('auth.json', 'history.jsonl', 'sessions', 'archived_sessions')
_NEVER_SHORT = re.compile(r'^(?:auth~\d+(?:\.jso\w?)?|histor~\d+(?:\.jso\w?)?|archiv~\d+|sessio~\d+)$')
_LISTINGS = {'ls', 'dir', 'gci', 'get-childitem', 'test-path', 'stat'}


def _is_codex(segment, after_home):
    if segment == '.codex' or _SHORT_CODEX.match(segment) or _CODEX_HOME_WORD.match(segment):
        return True
    return _spells(segment, '.codex') and (not segment.startswith('*') or after_home)


def _never(segment):
    return bool(_NEVER_SHORT.match(segment)) or any(_spells(segment, name) for name in NEVER)


def _kept(rest):
    """rest with `.`, empty and `..` folded; None when `..` leaves the folder."""
    out = []
    for segment in rest:
        if segment in ('', '.'):
            continue
        if segment == '..':
            if not out:
                return None
            out.pop()
        else:
            out.append(segment)
    return out


def _norm(text):
    return (text or '').replace('\\', '/').rstrip('/').lower()


def _codex_hits(segments, home_text, home_at_start):
    """[(kind, shown)] per Codex folder segment: 'never' (rest names auth.json, history, sessions), 'folder' (the
    folder itself), 'guarded' (anything else in it)."""
    hits = []
    lower = [segment.lower() for segment in segments]
    for at, segment in enumerate(lower):
        prefix = '/'.join(lower[:at])
        after_home = (bool(_HOME_WORD.match(prefix)) or (bool(home_text) and prefix == home_text)
                      or (at == 0 and home_at_start))
        if not _is_codex(segment, after_home):
            continue
        rest = _kept(lower[at + 1:])
        if rest is None:
            continue
        if rest and _never(rest[0]):
            hits.append(('never', rest[0] if rest[0] in NEVER else segments[at + 1]))
        else:
            hits.append(('guarded' if rest else 'folder', '/'.join(segments)))
    return hits


def _relative(word):
    return not re.match(r'^(?:[/~$%]|[A-Za-z]:)', word)


def _linked_never(path, cwd, home):
    """A path through a link (`wt/lnk/auth.json`, lnk -> ~/.codex): its real path's never-hits. Only 'never': a real
    path's other differences (8.3 expansion of a home) must not refuse a chat's own worktree."""
    if not cwd or not re.search(r'[/\\]', path):
        return []
    try:
        absolute = guard_git._absolute(path, cwd, home)
        real = absolute and os.path.realpath(absolute)
    except (OSError, ValueError):
        return []
    if not real or _norm(real) == _norm(absolute):
        return []
    return [hit for hit in _codex_hits(real.replace('\\', '/').split('/'), None, False) if hit[0] == 'never']


def _word_hits(word, cwd, home, risky, anchor=guard_git.PAYLOAD_CWD):
    """C10 hits for one word; a word in this chat's own worktree (the anchor's) is judged by its part inside it."""
    path = _FLAG_VALUE.sub('', word).replace('\\', '/')
    if risky and _relative(path) and not re.search(r'[$%`]', path):
        path = cwd.replace('\\', '/').rstrip('/') + '/' + path
    segments = path.split('/')
    hits = _codex_hits(segments, _norm(home), risky and _norm(cwd) == _norm(home)) + _linked_never(path, cwd, home)
    if not hits or not cwd or not home or not guard_git.own_codex_worktree(path, cwd, home, anchor):
        return hits
    tree = guard_git.git_tree(guard_git._anchor(cwd, anchor))
    inside = os.path.relpath(guard_git._absolute(path, cwd, home), tree.root).replace('\\', '/')
    return _codex_hits(inside.split('/'), None, False)


def _risky_cwd(cwd, home):
    """cwd is home or under a Codex folder: relative words are joined to it before matching."""
    if not cwd:
        return False
    return _norm(cwd) == _norm(home) or any(
        segment == '.codex' or _SHORT_CODEX.match(segment) for segment in _norm(cwd).split('/'))


_ALWAYS_RECURSIVE = {'find', 'tree', 'rg', 'ag', 'ack', 'fd', 'fdfind', 'du', 'robocopy', 'xcopy', 'tar', 'zip', '7z',
                     'compress-archive'}
_GREPS = {'grep', 'egrep', 'fgrep', 'zgrep', 'ggrep'}
_LISTERS = {'ls', 'dir', 'gci', 'get-childitem'}
_SEARCHES = {'select-string', 'sls', 'findstr'}
_CMD_SWITCHES = re.compile(r'(?:/[a-z?](?::[^/]*)?)+', re.I)


def _recursive_words(words):
    names = {_stem(word) for word in words}
    if names & _ALWAYS_RECURSIVE or any(_CMD_SWITCHES.fullmatch(word) and re.search(r'/s(?![a-z])', word, re.I)
                                        for word in words):
        return True  # find, tree, rg, du ...; cmd's `dir /s`, `findstr /s`
    if names & _GREPS and any(re.fullmatch(r'-[a-zA-Z]*[rR][a-zA-Z]*|--(?:dereference-)?recursive|--directories=recurse',
                                           word) for word in words):
        return True
    if names & _LISTERS and any(dialect.RECURSE.match(word) or dialect.DEPTH.match(word) or word == '--recursive'
                                or re.fullmatch(r'-[a-zA-Z]*R[a-zA-Z]*', word) for word in words):
        return True
    return bool(names & _SEARCHES) and any(_GLOB.search(word) for word in words)  # `sls x -Path dir/*`


def _recursive(command):
    """G-2, G-15: a recursive listing or search anywhere in the line (gci -r, ls -R, find, tree, du, rg, grep -r,
    dir /s, Select-String over a wildcard). Over-matching (`ls -r` sorting) only refuses."""
    return any(_recursive_words([word for word in re.split(r'[\s;|&()]+', reading) if word])
               for reading in _readings(command))


def _first_program(command):
    words = command.strip().split()
    return claudefiles._program(words[0]) if words else ''


def codex_files_refusal(command, cwd, home, windows, anchor=guard_git.PAYLOAD_CWD):
    """C10 (W1): see the module docstring."""
    risky = _risky_cwd(cwd, home)
    recursive = _recursive(command)
    hits = _word_hits('.', cwd, home, risky, anchor) if recursive and risky else []  # starts inside: cwd's own folder
    for reading in _readings(command):
        for word in _SPLIT.split(reading):
            if word:
                hits += _word_hits(word, cwd, home, risky, anchor)
    if not hits:
        return None
    never = next((shown for kind, shown in hits if kind == 'never'), None)
    if never:
        return (f'guard C10: `{_shown(command)}` names {never} in Codex\'s own folder (~/.codex): its login, history '
                'and chat records are never read, written or searched from Codex.')
    if recursive:
        return (f'guard C10: `{_shown(command)}` lists or searches a Codex folder recursively ({hits[0][1]}): that reaches '
                'its login, history and chat records, which are never read or searched from Codex. Name one file, or '
                'list the folder itself without recursion.')
    plain = requests._plain_read(command, False)
    listing = plain and _first_program(command) in _LISTINGS and '|' not in command  # G-2: no pipe
    shown = next((shown for kind, shown in hits if (kind == 'folder' and not listing) or (
        kind == 'guarded' and not plain)), None)
    if shown is None:
        return None
    return (f'guard C10: `{_shown(command)}` names {shown} in a Codex folder (~/.codex or a project .codex: hooks, '
            'config, Sinter\'s guard) other than in one plain read (cat, Get-Content, ls). Changes there belong to the '
            'user or the Sinter install.')


# ---- C-ROLES: the session-roles folder

def roles_folder_refusal(command, cwd, home, windows):
    """C-ROLES: the folder named (spellings, 8.3 name, classes, braces) or cwd inside it, other than one plain read."""
    joined = claudefiles._CONTINUATION.sub('', command)
    named = any(requests._holds_part(reading, ROLES_NAME) for reading in _readings(command)) or any(
        requests._holds_spelled_part(text, ROLES_NAME) for text in requests._spelled_readings(joined))
    inside = bool(cwd) and any(requests._request_named(part, *ROLES_NAME) for part in requests._request_segments(cwd))
    if not (named or inside) or requests._plain_read(command, inside):
        return None
    return (f'guard C-ROLES: `{_shown(command)}` names the {ROLES_NAME[0]} folder (.claude/{ROLES_NAME[0]}/: the roles '
            'database and notes) other than in one plain read. Role changes go through `sessions.py role ...` in a '
            'Claude Code session; the database is never changed by hand.')


# ---- Start-Process (G-5, G-9): `Start-Process X -ArgumentList A` runs `X A`

def launcher_refusal(argv, windows, cwd, home, before, anchor=guard_git.PAYLOAD_CWD):
    """What Start-Process starts, judged as a command (G7, C-PUSH, G9-codex, env dump), and the program a shell it
    starts is given (also G2-G4, in -WorkingDirectory when named). Unreadable program text -> C-PARSE."""
    started = guard_git.launched(argv)
    if not started or not started[0]:
        return None
    program, args, folder = started
    rebuilt = [program, *args]
    text = (guard.sessions_refusal(rebuilt, True, CODEX) or guard_git.push_refusal(rebuilt, True)
            or codex_program_refusal(rebuilt, True) or env_dump_refusal(rebuilt, True))
    earlier = [*before, argv, *([['cd', folder]] if folder else [])]
    for program_text, kind in [] if text else guard.windows_programs(rebuilt):
        parsed = codex_parse(program_text, kind)
        if parsed is None:
            return UNPARSED_TEXT
        for inner, _ in parsed:
            text = inner and (
                guard.sessions_refusal(inner, bool(kind), CODEX) or guard_git.push_refusal(inner, bool(kind))
                or codex_program_refusal(inner, bool(kind)) or env_dump_refusal(inner, bool(kind))
                or guard_git.git_rule(inner, bool(kind), cwd, earlier, home, anchor)
                or launcher_refusal(inner, bool(kind), cwd, home, tuple(earlier), anchor))
            if text:
                return text
            earlier.append(inner)
    return text or None


# ---- G7-codex

def _external(rest):
    return any(arg == '--external' or arg.startswith('--external=') for arg in rest)


def codex_sessions_allowed(verb, rest):
    """G7-codex: `role show [ROLE] [--json]`, inbox/send with --external, `external` with flags only, bare `busy`."""
    if verb == 'role':
        words = [arg for arg in rest if not arg.startswith('-')]
        return (bool(words) and words[0] == 'show' and len(words) <= 2
                and all(arg == '--json' for arg in rest if arg.startswith('-')))
    if verb in ('inbox', 'send'):
        return _external(rest)
    if verb == 'external':
        return all(arg.startswith('-') for arg in rest)
    return verb == 'busy' and not rest


# ---- git (W2): G2-G4 with the payload cwd and the line's earlier commands

def git_context_rule(argv, windows, cwd, home, before, anchor=guard_git.PAYLOAD_CWD):
    return guard_git.git_rule(argv, windows, cwd, before, home, anchor)


# ---- F-3: what an unmodelled runner or launcher (fish, tcsh, nu, script, tmux, watch, forfiles ...) or a git-<sub>
# program runs: judged as commands (G1, G7, G9-codex, env dump, C-PUSH, G2-G4); its text not read -> C-PARSE

def unread_runner_refusal(argv, windows, cwd, home, before, anchor=guard_git.PAYLOAD_CWD):
    argvs, texts = forms.runner_parts(argv)
    for text in texts:
        parsed = codex_parse(text, False)
        if parsed is None:
            return UNPARSED_TEXT
        argvs += [inner for inner, _ in parsed if inner]
    return next((said for inner in argvs if (said := guard.sessions_refusal(inner, windows, CODEX) or _body_refusal(
        inner, windows, cwd, home, ' '.join(argv), anchor))), None)


CODEX = guard.Profile(
    name='codex', reinstall=REINSTALL, sessions_allowed=codex_sessions_allowed, sessions_text=SESSIONS_TEXT,
    raw_rules=(fence_text_refusal, codex_files_refusal, forms.brace_refusal, forms.agents_refusal, roles_folder_refusal,
               env_text_refusal, forms.alias_refusal, substitution_refusal, depth_refusal),
    segment_rules=(guard_git.push_refusal, codex_program_refusal, env_dump_refusal),
    context_segment_rules=(git_context_rule, launcher_refusal, unread_runner_refusal),
    dialect_required=True, parse=codex_parse, unparsed_text=UNPARSED_TEXT)


def anchored(anchor):
    """CODEX for one Codex payload (the adapter's): anchor = the session's cwd (None: no own tree), the only input to
    "which tree is this chat's own" (C10's exception, G2-G4 off); the cwd each rule gets = where the command runs
    (workdir). CODEX alone anchors on that same cwd."""
    bound = {codex_files_refusal: functools.partial(codex_files_refusal, anchor=anchor),
             substitution_refusal: functools.partial(substitution_refusal, anchor=anchor)}
    return dataclasses.replace(CODEX, raw_rules=tuple(bound.get(rule, rule) for rule in CODEX.raw_rules),
                               context_segment_rules=tuple(functools.partial(rule, anchor=anchor) for rule in (
                                   git_context_rule, launcher_refusal, unread_runner_refusal)))
