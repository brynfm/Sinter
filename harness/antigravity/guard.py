"""Sinter's command guard for Antigravity: a PreToolUse hook on run_command (stdlib only, Python 3.10+).
Reads the hook payload on stdin. Objection -> prints {"decision": "deny", "reason": ...}; otherwise nothing (never
"allow": that could skip Antigravity's own approval prompt). Always exits 0. POSIX shell on Linux/macOS; on Windows
the agent's shell is PowerShell (cmd also parsed): windows_segments splits it; G5 there reads Get-ChildItem
-Recurse and its aliases, dir /s, where /r and Windows paths (guard_windows.py).
Rules: G1 python with no program (its prompt prints errors without end on a console-less call), G5 recursive search
of a whole drive or home folder. Ported from mods/guard/hooks/rules.ts and drivesearch.ts; the mod is unchanged.
G7 sessions.py: only `ag <verb>` and the inbox verbs (inbox, send --external, external with no argument beyond
flags); G8 no change to the session-identity env (CLAUDE_CODE_SESSION_ID, CLAUDE_PID, any ANTIGRAVITY_ name, any
case) by assignment, export, unset, env -i/-u, $env:, set, Remove-Item/Set-Item Env:, SetEnvironmentVariable (D8: an
agent that drops its ANTIGRAVITY_ variables would pass the sessions.py caller check); G9 (D8) no agentapi, no agy
beyond --version/--help, on every platform: agentapi is reachable from the agent's shell. G10 (j415) no command
naming Claude's login file, history or account file (port of mods/guard/hooks/claudefiles.ts; its raw half needs
no parse and no guard_windows.py, judged first in hook_output). G11 (j422) no write into a board's request folder, no
`sessions.py pi models budget` (port of mods/guard/hooks/requests.ts; raw half as G10's).
Allow on doubt: anything unparsed, unknown or unreadable (variables, scripts' own walks, heredoc bodies) passes."""
import importlib.util
import json
import ntpath
import posixpath
import re
import shlex
import sys
from pathlib import Path


def _load_windows_dialect():
    """guard_windows.py beside this file, by path (never sys.path or the cwd), into sys.modules for the import below."""
    spec = importlib.util.spec_from_file_location('guard_windows', Path(__file__).with_name('guard_windows.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.modules['guard_windows'] = module


# F1: a half-written plugin (no guard_windows.py yet) must not raise here: a hook that exits non-zero blocks every
# Antigravity command (Gate L1). Missing -> DIALECT_LOADED False -> hook_output prints nothing = allowed.
try:
    _load_windows_dialect()
    from guard_windows import (  # noqa: F401 (windows_segments: the tests' entry point)
        ASSIGNMENT, ENV_REFUSAL, TEXT_COMMANDS, WHITESPACE, WindowsScope, _cmd_programs, _joined, _powershell_programs,
        _rooted, _slashed, _windows_parse, agentapi_refusal, program_name, windows_drive_path, windows_env_refusal,
        windows_location, windows_search_roots, windows_segments, WINDOWS_SEARCHES)
    DIALECT_LOADED = True
except Exception:
    DIALECT_LOADED = False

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


def segments(command, writes=None):
    """[(argv, stdin)] per simple command, split on ; && || |; None when shlex cannot parse it.
    stdin = piped into, or `<`/`<<`/`<<<` in it. Redirect operators, their targets and a fd number glued to one
    (FD_BEFORE_REDIRECT) are dropped from argv; writes (a list) gets (index, target) per output redirect, index its
    command's place in the result (one with no command: the next one's). After the first heredoc/here-string
    delimiter judging stops: the rest is a body or unparsed = allowed. A newline is not a separator (`cd x\\npython` escapes G1): accepted under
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
                target = next(lexer, None)  # the operator's target (or a heredoc delimiter)
                if token in HEREDOCS:
                    break
                if writes is not None and target is not None and token not in ('<', '<&'):
                    writes.append((len(result), target))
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
    return None


def search_refusal(argv, cwd, home, dialect=False, host_windows=None):
    """G5: a recursive search over a whole drive or home folder. dialect: the command's (True PowerShell, 'cmd',
    False POSIX); host_windows (default: dialect is Windows): paths judged as Windows paths (a Git Bash program on
    Windows too)."""
    name = program_name(argv[0], bool(dialect))
    roots = _search_roots(name, argv[1:], dialect)
    if roots is None:
        return None
    whole = windows_drive_path if (bool(dialect) if host_windows is None else host_windows) else drive_path
    root = next((path for path in roots if whole(path, cwd, home)), None)
    if root is None:
        return None
    return (
        f'guard G5: `{name} {root}` searches a whole drive or home folder. It can run for hours, slows everything '
        'on this machine, and keeps running after the agent that started it is gone. Search the folder the file is '
        "in. Sinter's skills are in ~/.gemini/config/plugins/sinter/skills/<name>.")


# G10 (j415): a command naming Claude's login file, history or account file. Port of mods/guard/hooks/claudefiles.ts
# (its header holds the rule): same matching, same texts (a test holds the texts to the mod's). Blind, as the mod:
# recursive readers outside the grep family (`find ~/.claude -exec cat`, `| xargs cat`, `gci ~\.claude | gc`,
# `tar cf - ~/.claude`, `git grep`, `grep -d recurse`), home globs reading the account file (`Get-Content ~\*.json`,
# `cat ~/.c*`), Windows trailing-dot and `::$DATA` names, bash's brace form (`{.credentials.json,x}`), a config folder
# and the history name joined with no home named (`open('.claude' + '/history.jsonl')`).
CLAUDE_FILE_TEXTS = {
    'login': ("Claude's login file, which holds the account's sign-in token. The Read tool is denied this file on every "
              'Sinter machine and this guard refuses the shell the same way; nothing in Sinter needs it.'),
    'history': ("Claude's conversation history. The Read tool is denied this file on every Sinter machine and this guard "
                'refuses the shell the same way; nothing in Sinter needs it.'),
    'account': ("Claude's account file, which holds the account and MCP server settings, keys among them. This guard "
                'keeps it out of reach like the login file; nothing in Sinter needs it.'),
}
_CONTINUATION = re.compile(r'(?:\\|`)\r?\n')
_HIDDEN = re.compile('[\'"`^]')  # quotes, backticks, cmd's caret escape (`.cred^entials`)
_PIECE_STOPS = re.compile(r'[\s;|&<>(),]+')
_SEP = r'[/\\]+'
_SEGMENT = r'[^/\\]+'
_END = r'(?![^/\\])'  # the name ends its segment
_LAST = r'(?![^/\\]*[/\\])'  # no folder follows: a file
_FOLDER = r'(?:\.claude[\w.\-]*|claude~\d+)'  # a config folder's name; its 8.3 short name
_CONFIG_VARIABLE = r'(?:\$\{?(?:env:)?CLAUDE_CONFIG_DIR\}?|%CLAUDE_CONFIG_DIR%)'
# R4: `/srv/home/x` is no home. S2: a drive or share may come first (`/mnt/c`, `/cygdrive/c`, `/var`, `\\wsl$\x`).
_DRIVE_OR_SHARE = (r'[/\\](?:mnt[/\\]|cygdrive[/\\])?[a-z](?=[/\\])|[/\\]var(?=[/\\])'
                   r'|[/\\]{2}wsl(?:\$|\.localhost)[/\\][^/\\]+')
_PATH_START = rf'(?:^|[=:])(?:{_DRIVE_OR_SHARE})?'
_HOME = (r'(?:(?<![\w.\-~])~[\w.\-]*|\$\{?(?:env:)?(?:HOME|USERPROFILE|HOMEPATH)\}?|%(?:USERPROFILE|HOMEPATH)%'
         rf'|{_PATH_START}[/\\](?:users|home){_SEP}{_SEGMENT}|{_PATH_START}[/\\]root)')
_DOT = re.compile(r'(?:^|(?<=[/\\]))\.(?:[/\\]+|$)')
_PARENT = re.compile(r'(?:^|(?<=[/\\]))(?!\.\.(?:[/\\]|$))[^/\\]+[/\\]+\.\.(?:[/\\]+|$)')


def _spelled(name, shortest):
    """name's prefixes from `shortest` characters on, each before a wildcard: a glob that starts spelling the name."""
    prefixes = '|'.join(re.escape(name[:length]) for length in range(len(name), shortest - 1, -1))
    return rf'(?:{prefixes})[*?\[]'


_CREDENTIALS = (rf'(?:(?:\.credentials\.json|creden~\d+(?:\.jso\w?)?){_END}'
                rf'|{_spelled(".credentials.json", 2)}{_LAST})')
_ACCOUNT = (rf'(?:(?:\.claude\.json(?:\.backup[\w.\-]*)?|claude~\d+\.jso\w?){_END}'
            rf'|{_spelled(".claude.json.backup", 8)}{_LAST})')
_HISTORY = rf'(?:history|histor~\d+|{_spelled("history", 1)}){_LAST}'
_HISTORY_FILE = rf'(?:history\.jsonl|histor~\d+(?:\.jso\w?)?){_END}'  # S4: no glob outside the home one
# M3: names found by one scan each, the folder looked for once in the text before the last: linear in the piece.
_LOGIN_NAME = re.compile(rf'[/\\]{_CREDENTIALS}', re.I)
_ACCOUNT_NAME = re.compile(rf'[/\\]{_ACCOUNT}', re.I)
_HISTORY_NAME = re.compile(rf'[/\\]{_HISTORY_FILE}', re.I)  # R3: any config folder, home or not
_CONFIG_THEN_SEP = re.compile(rf'(?:(?<![\w.\-]){_FOLDER}|{_CONFIG_VARIABLE})[/\\]', re.I)
_BACKUPS = re.compile(rf'(?:(?<![\w.\-]){_FOLDER}|{_CONFIG_VARIABLE})[/\\]+backups[/\\]*\Z', re.I)
_ACCOUNT_COPY = re.compile(r'^\.claude\.json\.', re.I)
# S3: the copies Claude Code writes in `backups`; a glob there counts when it matches one whole (`*`, not `*.tmp`).
_ACCOUNT_COPIES = ('.claude.json.backup', '.claude.json.backup.1765432100000', '.claude.json.corrupted.1765432100000')
# Bare pieces (no separator) for the across-pieces read.
_BARE_FOLDER = re.compile(rf'^{_FOLDER}[/\\]*\Z', re.I)
_BARE_LOGIN = re.compile(rf'^{_CREDENTIALS}', re.I)
_BARE_HISTORY = re.compile(rf'^(?:(?:history\.jsonl|histor~\d+(?:\.jso\w?)?){_END}|{_spelled("history", 4)})', re.I)
_BARE_ACCOUNT = re.compile(rf'^\.claude\.json(?:\.backup[\w.\-]*)?{_END}', re.I)
_HOME_WORD = re.compile(r'(?<![\w.\-~])~(?![\w.\-~])|\$\{?(?:env:)?(?:HOME|USERPROFILE|HOMEPATH)\}?'
                        r'|%(?:USERPROFILE|HOMEPATH)%|expanduser|Path\.home|homedir|GetFolderPath', re.I)
_WILDCARD = re.compile(r'[*?\[]')
_SEPARATOR = re.compile(r'[/\\]')
_LEADING_SEPARATORS = re.compile(r'^[/\\]+')
_BARE_WORD = re.compile(r'^[\w-]+\Z')  # no dot or slash: a verb or a filter (`git log -- history`), no path (M6)
_HOMES = {}  # by home: (account, history, root, backups); a long command tests many pieces


def _home_patterns(home):
    """(account, history, root, backups) for a home, the session's own too: the account file directly in a home,
    history directly in the home config folder, a piece that is that folder, its `backups` folder."""
    key = home or ''
    known = _HOMES.get(key)
    if known:
        return known
    parts = [part for part in re.split(r'[/\\]+', key) if part]
    own = (r'|(?<![^/\\:])' + _SEP.join(re.escape(part) for part in parts)) if parts else ''
    home_config = rf'(?:(?:{_HOME}{own}){_SEP}{_FOLDER}|{_CONFIG_VARIABLE})'
    made = (re.compile(rf'(?:{_HOME}{own}){_SEP}{_ACCOUNT}', re.I), re.compile(rf'{home_config}{_SEP}{_HISTORY}', re.I),
            re.compile(rf'{home_config}[/\\]*\Z', re.I), re.compile(rf'{home_config}{_SEP}backups[/\\]*\Z', re.I))
    _HOMES[key] = made
    return made


def _folded(path):
    text = _DOT.sub('', path)
    while True:
        folded = _PARENT.sub('', text, count=1)
        if folded == text:
            return text
        text = folded


def _under_config(name, text):
    """name (starting at a separator) under a config folder at any depth."""
    last = None
    for last in name.finditer(text):
        pass
    return last is not None and bool(_CONFIG_THEN_SEP.search(text[:last.start() + 1]))


def _glob_parts(glob):
    """S1: one pass: the next `]` found once and kept (none left: remembered), so a `[` run costs O(n); `*+` -> `*`."""
    parts = []
    close, none_left, at = -1, False, 0
    while at < len(glob):
        char = glob[at]
        if char == '[' and not none_left:
            if close < at + 1:
                close = glob.find(']', at + 1)
            if close < 0:
                none_left = True
            elif close > at + 1:
                parts.append(glob[at:close + 1])
                at = close + 1
                continue
        if char != '*' or not parts or parts[-1] != '*':
            parts.append(char)
        at += 1
    return parts


def _glob_token(part):
    if part == '*':
        return '*'
    if part == '?':
        return lambda char: True
    if len(part) == 1:
        return lambda char: char == part
    inner = part[1:-1]
    negated = len(inner) > 1 and inner.startswith('!')
    chars = inner[1:] if negated else inner
    known = {}  # a long class is read once per character asked

    def test(char):
        if char in known:
            return known[char]
        hit = False
        index = 0
        while index < len(chars) and not hit:
            ranged = index + 2 < len(chars) and chars[index + 1] == '-'
            hit = chars[index] <= char <= chars[index + 2] if ranged else chars[index] == char
            index += 3 if ranged else 1
        known[char] = hit != negated
        return known[char]
    return test


def _glob_matches(glob, name):
    """One whole-name wildcard test, case-blind: `*` any run, `?` one character, `[...]` a class (`[!...]` negated),
    the rest literal. Two pointers, no regex: a crafted glob cannot backtrack."""
    tokens = [_glob_token(part) for part in _glob_parts(glob.lower())]
    text = name.lower()
    token = at = 0
    star, star_at = -1, 0
    while at < len(text):
        current = tokens[token] if token < len(tokens) else None
        if current == '*':
            star, token, star_at = token, token + 1, at
        elif current is not None and current(text[at]):
            token, at = token + 1, at + 1
        elif star >= 0:
            token = star + 1
            star_at += 1
            at = star_at
        else:
            return False
    while token < len(tokens) and tokens[token] == '*':
        token += 1
    return token == len(tokens)


def _globbed(text, root):
    """M2: a wildcard segment directly in the home config folder matching the login or history file whole."""
    cut = max(text.rfind('/'), text.rfind('\\'))
    segment = text[cut + 1:]
    if cut < 0 or not _WILDCARD.search(segment) or not root.search(text[:cut + 1]):
        return None
    if _glob_matches(segment, '.credentials.json'):
        return 'login'
    return 'history' if _glob_matches(segment, 'history.jsonl') else None


def _backed_up(text, backups):
    """R5, S3: a `.claude.json.*` copy (`.backup*`, `.corrupted*`) in a config folder's `backups`; a glob matching one
    whole in the home config folder's `backups`."""
    cut = max(text.rfind('/'), text.rfind('\\'))
    segment, folder = text[cut + 1:], text[:cut + 1]
    if cut < 0:
        return False
    if _WILDCARD.search(segment):
        return bool(backups.search(folder)) and any(_glob_matches(segment, name) for name in _ACCOUNT_COPIES)
    return bool(_ACCOUNT_COPY.search(segment) and _BACKUPS.search(folder))


def claude_file(path, home=None):
    """Which Claude file path names ('login', 'history', 'account'), or None; home: the session's home folder."""
    text = _folded(path)
    account, history, root, backups = _home_patterns(home)
    if _under_config(_LOGIN_NAME, text):
        return 'login'
    if history.search(text) or _under_config(_HISTORY_NAME, text):
        return 'history'
    if account.search(text) or _under_config(_ACCOUNT_NAME, text) or _backed_up(text, backups):
        return 'account'
    return _globbed(text, root)


def claude_file_refusal(shown, kind):
    return f'guard G10: `{shown}` names {CLAUDE_FILE_TEXTS[kind]}'


def claude_text_refusal(command, home):
    """G10's raw half: the text in pieces (continuations joined; quotes, backticks, cmd's `^` deleted; cut at blanks
    and `;|&<>(),`), then across the pieces (I1: `Join-Path $HOME .claude .credentials.json`). Needs no parse and no
    guard_windows.py: hook_output runs it first (M4)."""
    visible = _HIDDEN.sub('', _CONTINUATION.sub('', command))
    pieces = [piece for piece in _PIECE_STOPS.split(visible) if piece]
    for piece in pieces:
        kind = claude_file(piece, home)
        if kind:
            return claude_file_refusal(piece, kind)
    plain = [_folded(piece) for piece in pieces]
    home_named = bool(_HOME_WORD.search(visible))
    root = _home_patterns(home)[2]
    names = [_LEADING_SEPARATORS.sub('', piece) for piece in plain]  # R2: `'~/.claude' + '/.credentials.json'`
    config_named = any(root.search(piece) or (home_named and _BARE_FOLDER.search(name))
                       for piece, name in zip(plain, names))
    for piece, name in zip(plain, names):
        if _SEPARATOR.search(name):
            continue
        if config_named and _BARE_LOGIN.search(name):
            return claude_file_refusal(piece, 'login')
        if config_named and _BARE_HISTORY.search(name):
            return claude_file_refusal(piece, 'history')
        if home_named and _BARE_ACCOUNT.search(name):
            return claude_file_refusal(piece, 'account')
    return None


def _resolved(word, cwd, home):
    """word as an absolute path (slashes), a wildcard in its last segment kept (`*.json` in the folder it runs in);
    None when unknown (a variable, a wildcard folder)."""
    if re.search(r'[$`%]', word):
        return None
    text = _slashed(word)
    cut = text.rfind('/')
    last = text[cut + 1:]
    if not _WILDCARD.search(last):
        return None if _WILDCARD.search(text) else _rooted(text, cwd, home)
    head = text[:cut + 1]
    if _WILDCARD.search(head):
        return None
    folder = _rooted(head or '.', cwd, home)
    return None if folder is None else folder.rstrip('/') + '/' + last


# M2: a recursive search reads every file under its folder. Value: the recursive flag; None = always recursive.
_GREP_RECURSIVE = re.compile(r'^(?:-[a-zA-Z]*[rR][a-zA-Z]*|--(?:dereference-)?recursive|--directories=recurse)\Z')
_RECURSE = re.compile(r'^-recurse\Z', re.I)
_RECURSIVE_SEARCHES = {'grep': _GREP_RECURSIVE, 'egrep': _GREP_RECURSIVE, 'fgrep': _GREP_RECURSIVE,
                       'zgrep': _GREP_RECURSIVE, 'rg': None, 'ag': None, 'ack': None, 'select-string': _RECURSE,
                       'sls': _RECURSE, 'findstr': re.compile(r'^[/-]s\Z', re.I)}


def _program(word):
    """The command word as the mod's cmdName reads it: basename, lower case, `.exe` dropped."""
    return re.sub(r'\.exe\Z', '', re.sub(r'^.*[\\/]', '', word).lower())


def _searched_root(argv, cwd, home):
    """M2: the word naming the home config folder in a recursive search (grep -r, rg, findstr /s...), or None."""
    program = _program(argv[0])
    if program not in _RECURSIVE_SEARCHES:
        return None
    flag = _RECURSIVE_SEARCHES[program]
    if flag and not any(flag.search(word) for word in argv[1:]):
        return None
    root = _home_patterns(home)[2]
    for word in argv[1:]:
        full = _resolved(word, cwd, home)
        if root.search(_folded(word)) or (full is not None and root.search(_folded(full))):
            return word
    return None


def claude_words_refusal(argv, cwd, home):
    """G10's words half: a command's words past its program, resolved against the folder it runs in (`cd ~/.claude;
    cat x`); a bare word is no path (M6); a recursive search of the home config folder names the login file (M2)."""
    searched = _searched_root(argv, cwd, home)
    if searched is not None:
        return claude_file_refusal(searched, 'login')
    for word in argv[1:]:
        if _BARE_WORD.search(word):
            continue
        full = _resolved(word, cwd, home)
        kind = claude_file(full, home) if full else None
        if kind:
            return claude_file_refusal(word, kind)
    return None


# G11 (j422): only the user raises a paid cap. Port of mods/guard/hooks/requests.ts: same matching, same text. No write
# into a board's request folder (.claude/session-roles/dashboard/requests/), no `sessions.py pi models budget` or
# `apply`; reading the folder stays allowed. Not allow-on-doubt: a mention of the folder no reader accounts for refuses, an unparsed line
# included.
CAP_TAIL = ("A paid spending cap is raised only by the user, from the board's Set cap control or their own terminal; "
            "nothing to work around.")
REQUEST_FOLDER_TEXT = ("writes into a board's request folder (.claude/session-roles/dashboard/requests/), where a Set cap "
                       "request raises a paid spending cap.")
BUDGET_TEXT = "runs `sessions.py pi models budget` or `pi models apply`, which set a paid spending cap."
_REQUEST_NAMES = (('session-roles', re.compile(r'^sessio~\d+\Z')), ('dashboard', re.compile(r'^dashbo~\d+\Z')),
                  ('requests', re.compile(r'^reques~\d+\Z')))  # the folder's last names, each with its 8.3 name
_PATH_STOPS = re.compile(r'[/\\=:]+')
_STOPS_KEPT = re.compile(f'({_PIECE_STOPS.pattern})')
_COMMAND_STOPS = re.compile(r'[;|&\r\n]+')
_BUDGET_WORDS = (('pi',), ('models',), ('budget', 'apply'))  # apply sets budgets from a file
_WORD_CHAR = re.compile(r'\w', re.ASCII)
_SESSIONS_SHORT = re.compile(r'(?:^|[/\\])sessio~\d+\.py\Z')
_READERS = frozenset({
    'cat', 'head', 'tail', 'less', 'more', 'ls', 'dir', 'wc', 'stat', 'du', 'grep', 'egrep', 'fgrep', 'zgrep', 'ag',
    'ack', 'jq', 'diff', 'cmp', 'md5sum', 'sha1sum', 'sha256sum', 'type', 'findstr', 'get-content', 'gc',
    'get-childitem', 'gci', 'get-item', 'gi', 'test-path', 'select-string', 'sls', 'get-filehash', 'format-hex'})
_FIND_ACTIONS = re.compile(r'^-(?:exec|execdir|ok|okdir|delete|fprint0?|fprintf|fls)\Z')
_NAVIGATION = frozenset({'cd', 'chdir', 'pushd', 'popd', 'sl', 'set-location', 'push-location', 'pop-location'})
_RUNNERS = frozenset({'bash', 'sh', 'zsh', 'dash', 'ksh', 'cmd', 'eval', 'powershell', 'pwsh', 'invoke-expression',
                      'iex', 'start-process', 'saps', 'start', 'wsl', 'su', 'env'})  # their programs: own commands
# Shape what a pipe hands them: a reader feeding one still only reads. No readers themselves (`sort -o file` writes).
_FILTERS = frozenset({
    'sort', 'uniq', 'sort-object', 'select-object', 'select', 'format-table', 'ft', 'format-list', 'fl', 'format-wide',
    'fw', 'measure-object', 'measure', 'convertfrom-json', 'out-string'})
_PARTS = re.compile(r"""[\s;|&<>(),'"`]+""")  # where a program's text would end a path: open('requests/a.json')


def requests_refusal(shown):
    return f'guard G11: `{shown}` {REQUEST_FOLDER_TEXT} {CAP_TAIL}'


def _request_named(segment, name, short):
    lower = segment.lower()
    return (lower == name or bool(short.match(lower))
            or (bool(_WILDCARD.search(lower)) and lower[:1] == name[0] and _glob_matches(lower, name)))


def _request_segments(text):
    """Windows drops a name's trailing dots and spaces (`requests./a.json`)."""
    return [part for part in (piece.rstrip('. ') for piece in _PATH_STOPS.split(_folded(text))) if part]


def _mention_ends(segments_):
    """Where each run of the folder's three names ends in segments_."""
    size = len(_REQUEST_NAMES)
    return [at + size - 1 for at in range(len(segments_) - size + 1)
            if all(_request_named(segments_[at + offset], *_REQUEST_NAMES[offset]) for offset in range(size))]


def _in_request_folder(path):
    return path is not None and bool(_mention_ends(_request_segments(path)))


def _names_requests(text):
    return any(_request_named(segment, *_REQUEST_NAMES[2]) for segment in _request_segments(text))


def _visible(command):
    return _HIDDEN.sub('', _CONTINUATION.sub('', command))


def _pieces_of(visible):
    """G10's pieces, each with whether the stop before it holds `>` (a redirect target)."""
    parts = _STOPS_KEPT.split(visible)
    return [(parts[at], at > 0 and '>' in parts[at - 1]) for at in range(0, len(parts), 2) if parts[at]]


def _request_mentions(visible):
    """The mentions of the folder in visible's pieces, each as the piece holding its last name."""
    pieces = _pieces_of(visible)
    owners, segments_ = [], []
    for index, (text, _) in enumerate(pieces):
        for segment in _request_segments(text):
            segments_.append(segment)
            owners.append(index)
    return [pieces[owners[end]][0] for end in _mention_ends(segments_)]


def _trimmed(word):
    start, end = 0, len(word)
    while start < end and not _WORD_CHAR.match(word[start]):
        start += 1
    while end > start and not _WORD_CHAR.match(word[end - 1]):
        end -= 1
    return word[start:end].lower()


def _sessions_script(word):
    if not word.endswith('sessions.py'):
        return bool(_SESSIONS_SHORT.search(word))
    before = len(word) - len('sessions.py')
    return before == 0 or word[before - 1] in '/\\'


def _budget_run(visible):
    """`pi models budget` after `sessions.py`, in one command (up to `;`, `|`, `&` or a line end); linear."""
    for line in _COMMAND_STOPS.split(visible):
        wanted = -1  # no sessions.py yet; then the index of the next budget word
        for word in _PIECE_STOPS.split(line):
            bare = _trimmed(word)
            if wanted < 0:
                wanted = 0 if _sessions_script(bare) else -1
            elif bare in _BUDGET_WORDS[wanted]:
                wanted += 1
                if wanted == len(_BUDGET_WORDS):
                    return f'guard G11: `{line.strip()}` {BUDGET_TEXT} {CAP_TAIL}'
    return None


def requests_text_refusal(command):
    """G11's raw half: pi models budget; a redirect whose target names the folder. Needs no parse."""
    budget = _budget_run(_visible(command))
    if budget:
        return budget
    return next((requests_refusal(text) for text, redirected in _pieces_of(_visible(command))
                 if redirected and _in_request_folder(text)), None)


def _reads(program, words):
    if program == 'find':
        return not any(_FIND_ACTIONS.search(word) for word in words)
    if program == 'rg':
        return not any(word.startswith('--pre') for word in words)
    return program in _READERS


def _request_commands(parsed, cwd, home, windows, writes=(), depth=0):
    """([(argv, folder, stdin)], [(target, folder)]): each command with the folder it runs in (cd, Set-Location
    followed) and whether it takes stdin; each output redirect's target (writes: the parse's (index, target)) with its
    command's folder. A runner's program parsed in its own dialect, twice deep at most, as session_refusal does."""
    found, targets, pending = [], [], {}
    for index, target in writes:
        pending.setdefault(index, []).append(target)
    commands = parsed or []
    for index, (argv, stdin) in enumerate(commands):
        targets.extend((target, cwd) for target in pending.get(index, ()))
        if not argv:
            continue
        found.append((argv, cwd, stdin))
        if depth < 2 and not (windows and program_name(argv[0], True) in TEXT_COMMANDS):
            for program, dialect in (windows_programs(argv) if windows else _shell_programs(argv)):
                inner_writes = []
                inner = (_windows_parse(program, dialect == 'cmd', inner_writes) if dialect
                         else segments(program, inner_writes))
                more, more_targets = _request_commands(inner, cwd, home, bool(dialect), inner_writes, depth + 1)
                found.extend(more)
                targets.extend(more_targets)
        cwd = windows_location(argv, cwd, home)
    targets.extend((target, cwd) for target in pending.get(len(commands), ()))
    return found, targets


def _feeds_writer(following):
    """The next command takes a reader's output on stdin and may write it anywhere (`| xargs rm`)."""
    if following is None or not following[2]:
        return False
    program = _program(following[0][0])
    return not _reads(program, following[0][1:]) and program not in _FILTERS


def requests_words_refusal(command, parsed, cwd, home, windows, writes=()):
    """G11's words half: each mention of the folder in the raw text (across pieces too; counted with a backslash a
    separator and with backslashes dropped, the larger) must be a word of a reader not piped into a writer, or of a
    cd; any other command naming it (each word, and each part of one naming `requests`, resolved against its folder)
    or run inside it refuses; each redirect target is resolved against its own command's folder, a raw one also against the session's
    folder and the last command's. parsed None (unparsed): nothing accounted."""
    visible = _visible(command)
    split, joined = _request_mentions(visible), _request_mentions(visible.replace('\\', ''))
    mentioned = joined if len(joined) > len(split) else split
    found, targets = _request_commands(parsed, cwd, home, windows, writes)
    accounted = 0
    for at, (argv, folder, _) in enumerate(found):
        program, words = _program(argv[0]), argv[1:]
        if program in _NAVIGATION or _reads(program, words):
            if program in _NAVIGATION or not _feeds_writer(found[at + 1] if at + 1 < len(found) else None):
                accounted += len(_mention_ends([segment for word in words for segment in _request_segments(word)]))
            continue
        if _in_request_folder(folder):
            return requests_refusal(' '.join(argv))
        if program in _RUNNERS:
            continue
        for word in words:
            if _in_request_folder(word) or _in_request_folder(_resolved(word, folder, home)):
                return requests_refusal(word)
            if any(part != word and _names_requests(part) and _in_request_folder(_resolved(part, folder, home))
                   for part in _PARTS.split(word)):
                return requests_refusal(word)
    for target, folder in targets:
        if _in_request_folder(target) or (folder and _in_request_folder(_resolved(target, folder, home))):
            return requests_refusal(target)
    folders = [folder for folder in (cwd, found[-1][1] if found else None) if folder]
    for text, redirected in _pieces_of(visible):
        if redirected and any(_in_request_folder(_resolved(text, folder, home)) for folder in folders):
            return requests_refusal(text)
    return requests_refusal(mentioned[0]) if len(mentioned) > accounted else None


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


def sessions_refusal(argv, windows=False):
    """G7: this harness runs only `ag <verb>` and the inbox verbs of sessions.py: inbox; send with --external;
    external listing.
    The script is the first word ending in sessions.py, whatever precedes it (env assignments, env, python flags,
    sudo, xargs...); the verb is the next word that is not a flag. A word that is no verb (`tests/x.py`, `$VERB`)
    is doubt: allowed. No word after it: refused only when the script is run (first word, or after python)."""
    script = next((index for index, arg in enumerate(argv)
                   if (ntpath.basename(arg).lower() if windows or ntpath.sep in arg else posixpath.basename(arg))
                   == SESSIONS_SCRIPT), None)  # a Windows path in a POSIX program too (T3-N1)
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


def session_refusal(argv, depth=0, windows=False, scope=None, piped=False, place=None):
    """G7, G8 and G9 on one command; a runner's program (`bash -c "..."`, `eval ...`, powershell -Command, cmd /c, iex)
    is one more command line, parsed in the runner's own dialect (twice deep at most) and judged with G1 too (and G5
    when place = (cwd, home, host is Windows)). Other quoted text is a message, never a command. windows:
    PowerShell/cmd rules; scope: Env: facts across segments."""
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
        for inner, flag in (_windows_parse(program, dialect == 'cmd') if dialect else segments(program)) or []:
            text = inner and (python_refusal(inner, flag, dialect)
                              or (place and search_refusal(inner, place[0], place[1], dialect, place[2]))
                              or session_refusal(inner, depth + 1, dialect, inner_scope, flag and dialect, place))
            if text:
                return text
    return None


def judge(payload, home, platform='linux'):
    """Deny text for the payload's command, or None. home = posix string. platform 'win32' = PowerShell/cmd rules,
    cd/Set-Location followed across segments (G10 follows cd on POSIX too); anything else = POSIX shell rules. Both:
    G1, G5, G7, G8, G9, G10, G11."""
    found = command_of(payload)
    if found is None:
        return None
    command, cwd = found
    named = claude_text_refusal(command, home) or requests_text_refusal(command)  # G10, G11: raw text, before any parse
    if named:
        return named
    windows = platform == 'win32'
    writes = []  # G11: each output redirect's target, by its command
    parsed = _windows_parse(command, writes=writes) if windows else segments(command, writes)
    origin = cwd  # G11 follows cd itself
    if parsed is None:
        return requests_words_refusal(command, None, origin, home, windows)
    previous = []
    scope = WindowsScope()
    here = cwd  # G10's folder on POSIX: cd followed (G5 keeps the payload's cwd there)
    for argv, stdin in parsed:
        if not argv:
            continue
        if windows:
            text = (python_refusal(argv, stdin, True) or search_refusal(argv, cwd, home, True)
                    or session_refusal(argv, 0, True, scope, stdin, (cwd, home, True))
                    or claude_words_refusal(argv, cwd, home))
            cwd = windows_location(argv, cwd, home)
        else:
            text = (python_refusal(argv, stdin) or search_refusal(argv, cwd, home)
                    or session_refusal(argv, place=(cwd, home, False))
                    or (stdin and piped_shell_refusal(previous, argv))
                    or claude_words_refusal(argv, here, home))
            here = windows_location(argv, here, home)
        previous = argv
        if text:
            return text
    return requests_words_refusal(command, parsed, origin, home, windows, writes)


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
        return (claude_text_refusal(found[0], home.as_posix()) or requests_text_refusal(found[0])) if found else None
    except Exception:
        return None


def hook_output(raw, home, platform=sys.platform):
    """main() on stdin's bytes, never raising: undecodable bytes are replaced; any error (RecursionError from deep
    JSON) or no guard_windows.py beside this file (F1) -> '' = allowed. G10's raw half first, on its own (M4); a
    payload it refuses skips main's opt-in log."""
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
