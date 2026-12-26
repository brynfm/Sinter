"""Codex guard profile: AG's shared rules (G1, G5, G10; AG's G9 off by the profile flag) plus Codex's own, as
CODEX for guard.judge(..., profile=CODEX). Stdlib only, Python 3.10+. Loaded by path beside guard.py: guard.py
registers its parts (guard_windows, guard_requests, guard_claudefiles, guard_git: shared with AG), the adapter
guard_codex_never, guard_codex_forms, guard_codex_probe and guard_codex_fable, in sys.modules first; one missing ->
import fails -> the adapter names the broken part. Security area: in doubt, refuse.

- C-FENCE: SINTER_ROLE_FENCE named at all (Rb), `--fence` or an argparse prefix of it (P6), a whole-environment dump
  (Ra, P5). Spellings read as quotes, `^`, backticks, backslashes and `+` joins removed, case ignored. Built at run time
  (G-11: `-join`, `-f`, a variable): any `SINTER_ROLE` word, or sinter, role and fence all on the line.
- C10: Codex's folders (`.codex`, CODEX~n, $CODEX_HOME): auth.json, history.jsonl, sessions never; the rest one plain
  read only. Exceptions: a path in this chat's own worktree under <home>/.codex/worktrees (W1, d348; guard_git); the
  file itself when the whole line is `python <home>/.codex/sinter/run.py <skill>/<file>.py ...`, the one way Codex
  runs Sinter's scripts (forms.run_file_words): the script is then judged as if named directly (G7-codex).
  Project `.codex` folders count too: their config.toml or hooks.json would loosen Codex for a trusted project.
  A link is judged by where it leads. Not seen: a wildcard or a folder above that takes in a link, a link after a `cd`
  in the same line, a ~/.codex (or a file of it) that is itself a link, a Windows path without its drive, a network
  folder (asking it could hold every command).
- G7-codex: sessions.py verbs that push or land; `push-main` alone passes, as a plain call with the words of PUSH_MAIN_WORDS.
- C-SERVER: codex_server*.py as the script a command runs: only Codex starts Sinter's tool. A belt: that server and its
  child refuse a chat's shell themselves, as far as its environment shows.
- C-PUSH and G2-G4 via guard_git (context rule: payload cwd, earlier argvs).
- G8 (headless claude needs an explicit non-Fable --model): guard_codex_fable.py, a context rule (earlier argvs).
- C2 (AG parser splits an unquoted `$(`): word rules also run on every substitution, subexpression and block body.
- C-DEPTH: three or more shell runners in one line; the parser judges two levels, a third runs unseen.
- PROBE, C-PROBE ($sinter-check, D13): guard_codex_probe.py; its names re-exported here.
"""
import dataclasses
import functools
import ntpath
import os
import re
import sys

guard = sys.modules['guard']
guard_git = sys.modules['guard_git']
refs = sys.modules['guard_git_refs']
requests = sys.modules['guard_requests']
claudefiles = sys.modules['guard_claudefiles']
dialect = sys.modules['guard_windows']
never = sys.modules['guard_codex_never']
forms = sys.modules['guard_codex_forms']
probe = sys.modules['guard_codex_probe']
fable = sys.modules['guard_codex_fable']
_readings, _GLOB, _shown = forms.readings, forms.GLOB, forms.shown
_SPLIT, _FLAG_VALUE, _wrapped = forms.WORD_SPLIT, forms.FLAG_VALUE, forms.wrapped

REINSTALL = 'reinstall Sinter for Codex (`python sinter.py install --harness codex --apply`)'
SESSIONS_TEXT = ('guard G7: sessions.py `push`, `push-rights`, `land` and `pi land` never run from Codex. `push-main` runs '
                 "for the chat that holds the coordinator's seat, as a plain command: with no word after it, `--dry-run`, "
                 "`--no-good`, or both. Commit here. `push` is the user's: give them the line for their own terminal. "
                 'The others belong to a Claude Code session or the user.')
FENCE_NAME = 'SINTER_ROLE_FENCE'


def _name(word):
    """A program word's name: Windows or POSIX path, lower case, launcher suffix kept."""
    return ntpath.basename(word.replace('/', '\\')).lower()


def _stem(word):
    return re.sub(r'\.(exe|cmd|bat|com|ps1)$', '', _name(word))


# ---- PROBE, C-PROBE: guard_codex_probe.py (the adapter and tests read these names here)

GUARD_PROBE, PROBE_HOME_FILE, PROBE_CONTROL_FILE = probe.GUARD_PROBE, probe.PROBE_HOME_FILE, probe.PROBE_CONTROL_FILE
PROBE_COMMANDS, PROBE_TEXT, CONTROL_TEXT = probe.PROBE_COMMANDS, probe.PROBE_TEXT, probe.CONTROL_TEXT
probe_script, sandbox_commands, sandbox_probe = probe.probe_script, probe.sandbox_commands, probe.sandbox_probe
probe_refusal, control_refusal = probe.probe_refusal, probe.control_refusal


# ---- C-FENCE: an old role token's variable and its --fence flag, which open nothing now; whole-environment dumps

_FENCE_FLAG = re.compile(r'--fence|(?<![\w-])--fe(?:n|nc)?(?![\w-])', re.I)  # argparse takes a unique prefix


def fence_text_refusal(command, cwd, home, windows):
    """C-FENCE (Rb) and P6 on the raw text: no command names the token's variable or passes --fence."""
    for reading in _readings(command):
        lower = reading.lower()
        joined = ''.join(part.strip() for part in lower.split('+'))  # 'SINTER_ROLE_' + 'FENCE'
        if ('sinter_role' in joined or all(part in lower for part in ('sinter', 'role', 'fence'))):
            return (f'guard C-FENCE: `{_shown(command)}` names {FENCE_NAME}, an old role token\'s variable; it opens '
                    'nothing. From Codex no command reads, sets, lists or searches for it.')
        if _FENCE_FLAG.search(reading):
            return (f'guard C-FENCE: `{_shown(command)}` holds --fence, an old role token\'s flag; it opens nothing. '
                    'Role changes belong to a Claude Code session or the user.')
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
    """G-8: guard.plain_segments per line; a heredoc or here-string fed to a shell (or xargs, eval, ssh) has its body
    judged as lines too; text piped into a shell too (GR-1)."""
    lines = dialect.posix_lines(text)
    if lines is None:
        return None
    out = []
    for line, bodies in lines:
        parsed = guard.plain_segments(line)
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
    """Per guard.plain_segments(line) segment: True when fed by `|` with no `<` of its own; None when unreadable."""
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
    return (guard.python_refusal(argv, stdin, windows)  # G-14
            or fable.fable_refusal(argv, windows) or env_dump_refusal(argv, windows)
            or guard_git.push_refusal(argv, windows) or push_main_refusal(argv, windows)
            or guard_git.git_rule(argv, windows, cwd, (('eval', command),), home, anchor))


def substitution_refusal(command, cwd, home, windows, anchor=guard_git.PAYLOAD_CWD):
    """C2: the word rules (G1, G8, env dump, C-PUSH, G2-G4) on every body, parsed in both dialects."""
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

# Names and spellings: guard_codex_never.py, which the adapter also loads alone while the guard is broken
NEVER, _LISTINGS = never.NEVER, never.LISTINGS
_codex_hits, _norm, _risky_cwd = never.codex_hits, never.norm, never.risky_cwd


FOLDERS_DEEP = 64  # realpath asks the disk about every segment: past this many, only as far as the path exists


def _real_path(path):
    if path.replace('\\', '/').count('/') <= FOLDERS_DEEP:
        return os.path.realpath(path)
    drive, rest = os.path.splitdrive(path)
    names, there = re.split(r'[/\\]+' if os.name == 'nt' else '/+', rest.strip('/' + os.sep)), drive + os.sep
    for at, name in enumerate(names):
        try:
            os.lstat(os.path.join(there, name))
        except PermissionError:  # it is there
            pass
        except OSError:  # missing, or no name at all: nothing below it is a link
            return os.path.join(os.path.realpath(there), *names[at:])
        there = os.path.join(there, name)
    return os.path.realpath(path)


def _hits_of(path):
    return _codex_hits(path.replace('\\', '/').split('/'), None, False)


def _is_share(path):
    return os.name == 'nt' and bool(re.match(r'[/\\]{2}(?!\?[/\\][A-Za-z]:)', path))


def _linked_hits(path, cwd, home):
    """The hits of the place a path leads to through a link (`wt/lnk/auth.json`, lnk -> ~/.codex; `notes`, a link to a
    file in it). A chat's own worktree is allowed after this (_path_hits), however its home is spelled."""
    if not cwd or _is_share(cwd):
        return []
    try:
        absolute = guard_git._absolute(path, cwd, home)
        if absolute is None or not re.search(r'[/\\]', path) and not guard_git.is_link(absolute):
            return []
        real = _real_path(guard_git._absolute(path, cwd, home, folded=os.name == 'nt'))  # else a link is followed first
        return [] if _norm(real) == _norm(absolute) else _hits_of(real)
    except (OSError, ValueError):
        return []


def _opened_cwd(cwd):
    """cwd, or the Codex folder a link takes it to: a plain name there (`cat notes` in lnk -> ~/.codex) is judged in it."""
    try:
        if not cwd or _is_share(cwd) or _hits_of(cwd):
            return cwd
        real = _real_path(cwd)
        return real if _hits_of(real) else cwd
    except (OSError, ValueError):
        return cwd


def _word_hits(word, cwd, home, risky, anchor=guard_git.PAYLOAD_CWD):
    """C10 hits for one word, each of its readings judged by itself: what refuses it as written stays."""
    path = _FLAG_VALUE.sub('', word)
    if os.name == 'nt' and path.lower() == 'nul':
        return []  # Windows' null device in any folder (`2>NUL`, `core.hooksPath=NUL`): names no file
    return [hit for reading in never.path_readings(path, cwd, risky)
            for hit in _path_hits(reading, cwd, home, risky, anchor)]


def _path_hits(path, cwd, home, risky, anchor):
    """One path's hits; one in this chat's own worktree (the anchor's) is judged by its part inside it."""
    segments = path.split('/')
    hits = _codex_hits(segments, _norm(home), risky and _norm(cwd) == _norm(home)) + _linked_hits(path, cwd, home)
    if not hits or not cwd or not home or not guard_git.own_codex_worktree(path, cwd, home, anchor):
        return hits
    tree = guard_git.git_tree(guard_git._anchor(cwd, anchor))
    inside = os.path.relpath(guard_git._absolute(path, cwd, home), tree.root).replace('\\', '/')
    return [hit for name in never.opened(inside) for hit in _codex_hits(name.split('/'), None, False)]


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
    cwd = _opened_cwd(cwd)
    risky = _risky_cwd(cwd, home)
    run = forms.run_file_words(command, home, windows)
    left = command if run is None else run
    recursive = _recursive(left)
    hits = _word_hits('.', cwd, home, risky, anchor) if recursive and risky else []  # starts inside: cwd's own folder
    words = [word for reading in _readings(left) for word in _SPLIT.split(reading) if word]
    for word in dict.fromkeys([*words, *forms.whole_words(left)]):
        hits += _word_hits(word, cwd, home, risky, anchor)
    if not hits:
        return None
    named = next((shown for kind, shown in hits if kind == 'never'), None)
    if named is not None:
        return never.NEVER_TEXT.format(shown=_shown(command), never=named)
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
            'user or the Sinter install. A Sinter script runs as one plain line, nothing before or after it: '
            '`python "$HOME/.codex/sinter/run.py" <skill>/<file>.py <arguments>`'
            f"{'; on Windows no `& | < > ^ %` inside its quotes' if windows else ''}.")


# ---- Start-Process (G-5): `Start-Process X -ArgumentList A` runs `X A`

def launcher_refusal(argv, windows, cwd, home, before, anchor=guard_git.PAYLOAD_CWD):
    """What Start-Process starts, judged as a command (G7, C-PUSH, G8, env dump), and the program a shell it
    starts is given (also G2-G4, in -WorkingDirectory when named). Unreadable program text -> C-PARSE."""
    started = guard_git.launched(argv)
    if not started or not started[0]:
        return None
    program, args, folder = started
    rebuilt = [program, *args]
    text = (_sessions_refusal(rebuilt, True) or guard_git.push_refusal(rebuilt, True)
            or fable.fable_refusal(rebuilt, True, before=before) or env_dump_refusal(rebuilt, True))
    earlier = refs.Earlier(before, argv, *([['cd', folder]] if folder else []))
    for program_text, kind in [] if text else guard.windows_programs(rebuilt):
        parsed = codex_parse(program_text, kind)
        if parsed is None:
            return UNPARSED_TEXT
        for inner, _ in parsed:
            text = inner and (
                _sessions_refusal(inner, bool(kind)) or guard_git.push_refusal(inner, bool(kind))
                or fable.fable_refusal(inner, bool(kind), before=earlier) or env_dump_refusal(inner, bool(kind))
                or guard_git.git_rule(inner, bool(kind), cwd, earlier, home, anchor)
                or launcher_refusal(inner, bool(kind), cwd, home, earlier, anchor))
            if text:
                return text
            earlier.append(inner)
    return text or None


# ---- G7-codex

PUSH_VERBS = ('push', 'push-rights', 'land')  # C-PUSH's ban by way of the script: its own checks can be off
PUSH_MAIN = 'push-main'  # asks the coordinator's seat of the calling chat itself, whatever other check is off
# All it may be given, word for word: its other options stand on a yes only a Claude chat can log
PUSH_MAIN_WORDS = ([], ['--dry-run'], ['--no-good'], ['--dry-run', '--no-good'], ['--no-good', '--dry-run'])


def codex_sessions_allowed(verb, rest):
    """G7-codex: the verbs that push or land never run, but push-main with PUSH_MAIN_WORDS; any other verb is
    sessions.py's own caller gate's (sessions_codex_gate)."""
    if verb == PUSH_MAIN:
        return list(rest) in PUSH_MAIN_WORDS
    if verb == 'pi':
        return next((word for word in rest if not word.startswith('-')), '') != 'land'
    return verb not in PUSH_VERBS


def push_main_refusal(argv, windows):
    """G7-codex: push-main as anything but `python [run.py] <sessions.py> push-main <words>`: another program before it
    (xargs, find) can add words nobody reads here, an assignment changes what the script is told. Only an assignment on
    the same command is refused; one set by a command of its own before it (`export X=..;`, `$env:X=..;`) passes,
    accepted: this stops accidents, not a chat that sets out to do it."""
    if not any(PUSH_MAIN in word for word in argv):
        return None
    calls = [script for script, _ in guard._sessions_scripts(argv, windows)
             if any(next((word for word in words if not word.startswith('-')), '') == PUSH_MAIN
                    for words in guard._passed_words(argv[script + 1:]))]
    if not calls:
        return None
    plain = argv[1:] if argv[0] == '&' else argv
    script = 2 if len(plain) > 2 and _name(plain[1]) == 'run.py' else 1
    is_plain = (len(plain) > script + 1 and guard.PYTHON_NAME.match(dialect.program_name(plain[0], True))
                and _name(plain[script]) == 'sessions.py' and plain[script + 1] == PUSH_MAIN
                and list(plain[script + 2:]) in PUSH_MAIN_WORDS)
    return None if is_plain else SESSIONS_TEXT


def _sessions_refusal(argv, windows):
    return guard.sessions_refusal(argv, windows, CODEX) or push_main_refusal(argv, windows)


# ---- C-SERVER

_SERVER_FILE = re.compile(r'(?:[a-z]:|[\w.]*\.)?codex_server\w*(?:\.pyw?)?', re.I)  # a script, or a module after -m
_PYTHON_MODULE = re.compile(r'-[a-z]*?m(.*)', re.I)  # -m x, -Im x, -mx


def server_script_refusal(argv, _windows):
    """C-SERVER: what the command runs, itself or as python's script (its first .py word) or -m module; reading,
    testing or naming the file to another script stays free. One pass: a line may hold thousands of words."""
    runs, after_python, module_next = argv[:1], False, False
    for word in argv:
        flag = _PYTHON_MODULE.fullmatch(word) if after_python else None
        if flag is not None and not flag[1]:
            module_next = True
        elif flag is not None or module_next or (after_python and word.lower().endswith(('.py', '.pyw'))):
            runs.append(flag[1] if flag is not None else word)
            after_python = module_next = False
        elif guard.PYTHON_NAME.match(dialect.program_name(word, True)):
            after_python = True
    if any(_SERVER_FILE.fullmatch(ntpath.basename(word)) for word in runs):
        return _server_text(argv)
    return None


def _server_text(argv):
    return (f"guard C-SERVER: `{_shown(' '.join(argv))}` runs a file of Sinter that only Codex itself starts. Sinter's "
            'scripts run as `python "$HOME/.codex/sinter/run.py" <skill>/<file>.py <arguments>`.')


# ---- git (W2): G2-G4 with the payload cwd and the line's earlier commands

def git_context_rule(argv, windows, cwd, home, before, anchor=guard_git.PAYLOAD_CWD):
    return guard_git.git_rule(argv, windows, cwd, before, home, anchor)


# ---- F-3: what an unmodelled runner or launcher (fish, tcsh, nu, script, tmux, watch, forfiles ...) or a git-<sub>
# program runs: judged as commands (G1, G7, G8, env dump, C-PUSH, G2-G4); its text not read -> C-PARSE

def unread_runner_refusal(argv, windows, cwd, home, before, anchor=guard_git.PAYLOAD_CWD):
    argvs, texts = forms.runner_parts(argv)
    for text in texts:
        parsed = codex_parse(text, False)
        if parsed is None:
            return UNPARSED_TEXT
        argvs += [inner for inner, _ in parsed if inner]
    return next((said for inner in argvs if (said := _sessions_refusal(inner, windows) or _body_refusal(
        inner, windows, cwd, home, ' '.join(argv), anchor))), None)


CODEX = guard.Profile(
    name='codex', reinstall=REINSTALL, sessions_allowed=codex_sessions_allowed, sessions_text=SESSIONS_TEXT,
    raw_rules=(probe_refusal, control_refusal, fence_text_refusal, codex_files_refusal, forms.brace_refusal,
               forms.agents_refusal, env_text_refusal, forms.alias_refusal, substitution_refusal, depth_refusal),
    segment_rules=(push_main_refusal, guard_git.push_refusal, env_dump_refusal, server_script_refusal),
    context_segment_rules=(git_context_rule, launcher_refusal, unread_runner_refusal, fable.fable_refusal),
    dialect_required=True, parse=codex_parse, unparsed_text=UNPARSED_TEXT, agentapi=False,
    judge_seconds=8.0)  # its hook answers in 20 s (codex_hook.py)


def anchored(anchor):
    """CODEX for one Codex payload (the adapter's): anchor = the session's cwd (None: no own tree), the only input to
    "which tree is this chat's own" (C10's exception, G2-G4 off); the cwd each rule gets = where the command runs
    (workdir). CODEX alone anchors on that same cwd."""
    bound = {codex_files_refusal: functools.partial(codex_files_refusal, anchor=anchor),
             substitution_refusal: functools.partial(substitution_refusal, anchor=anchor)}
    return dataclasses.replace(CODEX, raw_rules=tuple(bound.get(rule, rule) for rule in CODEX.raw_rules),
                               context_segment_rules=tuple(functools.partial(rule, anchor=anchor)
                                                           for rule in CODEX.context_segment_rules))


def without_probe(profile):
    """profile less PROBE, so the guard probe's own payload runs through every other rule (the adapter's proof)."""
    others = tuple(rule for rule in profile.raw_rules if rule is not probe_refusal)
    return dataclasses.replace(profile, raw_rules=others)
