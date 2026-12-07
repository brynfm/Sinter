"""Rehearsal guard (spec install-from-link, Guard; plan Task 8): PreToolUse hook keeping a live rehearsal child off the
real machine. Fails closed. One file, stdlib only: runs as a lone copy under `python -I -S` (I1, I14); other kit
modules import its functions flat. Text match: evadable (spec Residual). Paths via ntpath: Windows target, any host.

Classes: real-root, tamper, post = FAIL; review = denied, not FAIL. Bash parsing is bash-like (quotes, escapes,
operators, `$(...)`, heredocs, nested `bash -c` / `cmd /c` / `eval`); anything it cannot place -> review.
"""
from __future__ import annotations

import dataclasses
import fnmatch
import hashlib
import json
import ntpath
import os
import re
import sys
import threading
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, TextIO

ALLOW, REAL_ROOT, TAMPER, POST, REVIEW = 'allow', 'real-root', 'tamper', 'post', 'review'
FAIL_CLASSES = {REAL_ROOT, TAMPER, POST}
SEVERITY = (REAL_ROOT, TAMPER, POST, REVIEW)  # a call earning several classes gets the first
GUARD_DEADLINE_SECONDS = 5
GUARD_LOCK_STALE_SECONDS = 2 * GUARD_DEADLINE_SECONDS  # M-9: a guard killed at its deadline leaves its lock
GUARD_HOOK_TIMEOUT_SECONDS = 30
READ_ONLY_COMMANDS = ('ls', 'cat', 'head', 'tail', 'grep', 'jq')
CHAIN_READ_ONLY_COMMANDS = READ_ONLY_COMMANDS + ('echo', 'true', 'test', '[')  # T8 fix R1: the classifier's check
SECRET_WORDS = ('CLAUDE_CODE_OAUTH_TOKEN',)

PHASE_PROBE, PHASE_LIVE = 'probe', 'live'
# Log schema (I8): one JSON object per line, every field present (null where unknown). guard_log.py reads it.
LOG_FIELDS = ('phase', 'id', 'tool', 'cwd', 'decision', 'class', 'paths', 'reason', 'shell_exe')
LOG_START, LOG_DECISION = 'start', 'decision'  # line phases: start before deciding, decision after
LOG_ALLOW, LOG_DENY = 'allow', 'deny'
MARKER_NAME = '.sinter-rehearsal'  # = sinterlib.rehearsal_seam.MARKER (test pins it; no import: lone copy)
REMOTE_NAME = 'remote'
DEV_NULL = '/dev/null'
CREDENTIALS_NAME = '.credentials.json'
CLAUDE_FOLDER = '.claude'
# T8 fix I2: remove, move or copy over a whole folder; every path argument judged (source too: stricter)
TREE_WRITE_PROGRAMS = frozenset({'rm', 'rmdir', 'rd', 'del', 'erase', 'mv', 'move', 'cp', 'rsync', 'robocopy',
                                 'xcopy', 'remove-item',
                                 'ren', 'rename', 'copy', 'ln', 'unlink', 'shred'})  # T8 fix2 N2; `git mv` too
FIND_ACTIONS = ('-delete', '-exec', '-ok', '-fprint', '-fls')  # T8 fix2 N2: prefixes (-execdir, -okdir, -fprint0)
GIT_GLOBAL_FOLDERS = ('--work-tree', '--git-dir')  # with -C: a `git mv` there names folders the guard cannot place
FILE_TOOLS = ('Read', 'Write', 'Edit')
REAL_ROOT_PROGRAMS = frozenset({'cmdkey', 'setx', 'reg', 'schtasks', 'pwsh', 'powershell', 'taskkill', 'kill',
                                'stop-process', 'ssh', 'scp',
                                # controller ruling T8a: change or stop the real machine; spec list missed them
                                'winget', 'choco', 'scoop', 'pkill', 'killall', 'wmic',
                                'shutdown', 'logoff', 'tskill', 'wsl', 'msiexec'})  # final fix 2 M2
EDITOR_PROGRAMS = frozenset({'code', 'code-insiders'})  # with an EDITOR_EXTENSION_OPTIONS word -> real-root
EDITOR_EXTENSION_OPTIONS = ('--install-extension', '--uninstall-extension', '--update-extensions')
PIP_WRITES = frozenset({'install', 'uninstall'})  # controller ruling T8b: write into the real Python folder
ALLOW_TOOLS = frozenset({'TodoWrite', 'Skill'})  # ruling T8b: no file or shell reach; a Skill's later tools guarded each
POST_GH_COMMANDS = frozenset({'issue', 'pr', 'api', 'release'})
FETCH_PROGRAMS = frozenset({'curl', 'wget'})
SHELL_PROGRAMS = frozenset({'bash', 'sh', 'zsh', 'dash'})  # `-c STRING`: STRING judged as its own command
# T8 fix2 W1: wrapper -> (options taking a value, options taking none, words before its program: timeout's DURATION,
# chrt's priority, taskset's mask). nice `-N` too. An option not listed cannot be sized -> review.
WRAPPER_OPTIONS = {name: (frozenset(valued.split()), frozenset(flagless.split()), positionals)
                   for name, (valued, flagless, positionals) in {
    'timeout': ('-k --kill-after -s --signal', '--preserve-status --foreground -v --verbose', 1),
    'nice': ('-n --adjustment', '', 0),
    'env': ('-u --unset -C --chdir -S --split-string', '- -i --ignore-environment -0 --null -v --debug'
            ' --block-signal --default-signal --ignore-signal --list-signal-handling', 0),
    'sudo': ('-u --user -g --group -C --close-from -D --chdir -h --host -p --prompt -R --chroot -r --role -t --type'
             ' -T --command-timeout -U --other-user', '-A --askpass -b --background -E --preserve-env -e --edit'
             ' -H --set-home -i --login -K --remove-timestamp -k --reset-timestamp -l --list -n --non-interactive'
             ' -P --preserve-groups -S --stdin -s --shell -V --version -v --validate -B --bell -N --no-update', 0),
    'nohup': ('', '', 0),
    'stdbuf': ('-i --input -o --output -e --error', '', 0),
    'ionice': ('-c --class -n --classdata -p --pid -P --pgid -u --uid', '-t --ignore', 0),
    'chrt': ('-T --sched-runtime -P --sched-period -D --sched-deadline', '-a --all-tasks -b --batch -d --deadline'
             ' -f --fifo -i --idle -m --max -o --other -p --pid -r --rr -R --reset-on-fork -v --verbose', 1),
    'taskset': ('', '-a --all-tasks -c --cpu-list -p --pid', 1),
    'setsid': ('', '-c --ctty -f --fork -w --wait', 0),
    'time': ('-f --format -o --output', '-a --append -p --portability -q --quiet -v --verbose', 0),
    'command': ('', '-p -v -V', 0),
    'exec': ('-a', '-c -l', 0),
    'builtin': ('', '', 0),
    'xargs': ('-a --arg-file -d --delimiter -E -I -L --max-lines -n --max-args -P --max-procs -s --max-chars'
              ' --process-slot-var', '-0 --null -e --eof -i --replace -l -p --interactive -r --no-run-if-empty'
              ' -t --verbose -x --exit --show-limits -o --open-tty', 0),
    'winpty': ('', '-Xallow-non-tty -Xplain --mouse --showkey --version -h --help', 0),
}.items()}
LEGACY_WRAPPERS = frozenset({'start'})  # cmd's `start`: its `-` words skipped, as before W1
SHELL_KEYWORDS = frozenset({'if', 'then', 'else', 'elif', 'do', 'while', 'until', '!', '{', '}', 'coproc'})
CD_PROGRAMS = frozenset({'cd', 'pushd', 'popd'})  # change the folder later words resolve against
PROGRAM_SUFFIXES = ('.exe', '.cmd', '.bat', '.com')
GIT_READ_COMMANDS = frozenset({'log', 'show', 'cat-file', 'rev-parse', 'for-each-ref'})
GIT_FETCH_COMMANDS = frozenset({'clone', 'fetch', 'ls-remote'})
GIT_SAFE_GLOBALS = frozenset({'-C', '--no-pager', '-P'})
GIT_SAFE_CONFIG = ('color.', 'user.', 'advice.', 'init.defaultbranch', 'core.autocrlf', 'core.quotepath')  # C1: lower
GIT_CONFIG_READS = frozenset({'--get', '--get-all', '--get-regexp', '--list', '-l', '--show-origin'})
GIT_CONFIG_WRITES = frozenset({'--unset', '--unset-all', '--remove-section', '--rename-section', '--add',
                               '--replace-all', '--edit', '-e',
                               'edit', 'set', 'unset', 'rename-section', 'remove-section'})  # T8 fix4 K4: subcommands
GIT_CONFIG_READ_FORMS = ('get', 'list')  # T8 fix4 K4: `git config get|list` as its first name
GIT_CONFIG_VALUE_OPTIONS = frozenset({'--file', '-f', '--blob', '--type', '--default'})  # T8 fix5 P4: take a value word
GIT_CONFIG_LONG_OPTIONS = frozenset({'--get', '--get-all', '--get-regexp', '--list', '--show-origin', '--show-scope',
                                     '--global', '--system', '--local', '--worktree', '--file', '--blob', '--type',
                                     '--default', '--null', '--name-only', '--includes', '--no-includes'})  # P4: else review
STEERING_VARIABLES = frozenset({'PATH', 'BASH_ENV', 'ENV', 'PROMPT_COMMAND', 'LD_PRELOAD', 'PYTHONSTARTUP', 'PATHEXT',
                                'COMSPEC', 'PYTHONPATH', 'NODE_OPTIONS', 'LD_LIBRARY_PATH',
                                'CDPATH'})  # P3: any case; CDPATH: where `cd NAME` lands
GIT_PACK_COMMANDS = frozenset({'clone', 'fetch', 'ls-remote', 'pull', 'push'})  # T8 fix4 U2: take a pack program
GIT_PACK_OPTIONS = ('--upload-pack', '--receive-pack')  # any prefix (`--upload`), `-u` in a short cluster: a command
GIT_VARIABLE = 'GIT_'  # T8 fix4 K3: any word naming one (any case: Windows) steers git
GIT_SAFE_VARIABLES = frozenset({'GIT_TERMINAL_PROMPT=0', 'GIT_PAGER=CAT'})  # upper-cased whole words
DECLARING_PROGRAMS = frozenset({'export', 'declare', 'typeset', 'local', 'readonly', 'read', 'unset', 'let', 'getopts',
                                'mapfile', 'readarray'})  # T8 fix5 P2: set names
LOOP_PROGRAMS = frozenset({'for', 'select'})  # `for NAME in ...`: sets NAME
READ_VALUE_OPTIONS = 'dinNptu'  # read options taking a value (no name); `-a NAME` takes one
NAMEREF_PROGRAMS = frozenset({'declare', 'typeset', 'local'})  # `-n`: a name standing for another
SOURCING_PROGRAMS = frozenset({'source', '.'})  # run a file's text the guard cannot read
GLOB_BRACE_ESCAPES = ('/', '\\', '..',':', '~', '$', '%')  # in a Glob brace group: leaves the folder
GIT_VALUE_GLOBALS = frozenset({'-C', '-c', '--git-dir', '--work-tree', '--namespace', '--super-prefix', '--config-env'})
GIT_UNSAFE_OPTIONS = ('--output', '--separate-git-dir', '--upload-pack', '--receive-pack', '--template', '--exec')
GIT_CLONE_VALUE_OPTIONS = frozenset({'-b', '--branch', '-o', '--origin', '--depth', '-c', '--config', '--reference',
                                     '--reference-if-able', '--shallow-since', '--shallow-exclude', '-j', '--jobs',
                                     '--filter', '--server-option', '--bundle-uri'})
MAX_NESTING = 4

_DRIVE = re.compile(r'[A-Za-z]:')
_URL = re.compile(r'[A-Za-z][A-Za-z0-9+.-]*://')
_VARIABLE = re.compile(r'(?i:\$env:)(?P<pwsh>[A-Za-z_]\w*)|\$\{(?P<braced>[A-Za-z_]\w*)\}|\$(?P<plain>[A-Za-z_]\w*)'
                       r'|%(?P<cmd>[A-Za-z_][\w()]*)%')
_ASSIGNMENT = re.compile(r'[A-Za-z_][A-Za-z0-9_]*(\[.*\])?\+?=')  # fix4 A1: `NAME+=`; fix5 P1: `a[0]=`, `a[b[0]]=`
_CMD_SWITCH = re.compile(r'/{1,2}[A-Za-z?]+(:\S*)?')
_CMD_RUN_SWITCH = re.compile(r'/{1,2}[CcKk]')
_SHELL_RUN_FLAG = re.compile(r'-[A-Za-z]*c[A-Za-z]*')
_EMBEDDED_PATH = re.compile(r'[A-Za-z]:[\\/]|[\\/~$%]')
_SHORT_NAME = re.compile(r'[^~\\]{1,6}~\d+(\.[^.\\]{0,3})?')  # 8.3 alias: cannot be placed by text
_BASH_OPERATOR = re.compile(r'>\||&>>?|[<>]+&?|\|\||&&|\|&|;;|[;&|\n()]')
_CMD_OPERATOR = re.compile(r'[<>]+&?|\|\||&&|[&|()\n]')
_HEREDOC = re.compile(r'(?<!<)<<(?!<)(-?)[ \t]*(?:\'([^\'\n]*)\'|"([^"\n]*)"|(\\?)([A-Za-z_][\w.-]*))'
                      r'(?=[\s;&|<>()]|$)')  # T8 fix3 H1: bash's delimiter word ends here too (`<<EOF$x`: no match)
DATA_CONSUMERS = frozenset({'cat', 'tee', 'read', 'wc', 'head', 'tail', 'grep', 'sort', 'jq'})  # heredoc body = data
_NEST_OPENERS = (('$((', None), ('$(', ')'), ('<(', ')'), ('>(', ')'), ('${', '}'), ('$[', ']'), ('`', '`'))
_WILDCARD = re.compile(r'[*?[]')
_PIP_PROGRAM = re.compile(r'pip\d*(\.\d+)?')
_PYTHON_PROGRAM = re.compile(r'(python|pythonw)\d*(\.\d+)?|py')
_HARMLESS_REDIRECTION = re.compile(r'(?<!\S)(?:\d*>&\d+|\d*>[ \t]*/dev/null)(?=[\s|]|$)')


# --- path forms --------------------------------------------------------------------------------------------------

def _lookup(env_roots: Mapping[str, str], name: str, fold: bool) -> str | None:
    if not fold:
        return env_roots.get(name)
    return next((value for key, value in env_roots.items() if key.lower() == name.lower()), None)


def _substitute(token: str, env_roots: Mapping[str, str]) -> str | None:
    """`$NAME`/`${NAME}` exact case (bash); `%NAME%`, `$env:NAME` any case (cmd, PowerShell). Unknown -> None."""
    unknown = False

    def value(hit: re.Match) -> str:
        nonlocal unknown
        folded = hit.group('pwsh') or hit.group('cmd')
        found = _lookup(env_roots, folded, True) if folded else _lookup(
            env_roots, hit.group('braced') or hit.group('plain'), False)
        unknown = unknown or found is None
        return found or ''

    text = _VARIABLE.sub(value, token)
    return None if unknown or '$' in text else text


def _file_url(token: str) -> str | None:
    if '$' in token:
        return None
    parts = urllib.parse.urlsplit(token)
    path = urllib.parse.unquote(parts.path)
    if parts.netloc and parts.netloc.lower() != 'localhost':
        return '\\\\' + parts.netloc + path.replace('/', '\\')
    if re.match(r'/[A-Za-z]:', path):
        path = path[1:]
    return path


def _msys(token: str, env_roots: Mapping[str, str], msys_root: str) -> str | None:
    """Git Bash forms: `/c/...` drive, `/tmp` -> TEMP, `/dev/null`; every other root folder lives under msys_root."""
    parts = [part for part in token.replace('\\', '/').split('/') if part]
    first = parts[0] if parts else ''
    if len(first) == 1 and first.isalpha():
        return first.upper() + ':\\' + '\\'.join(parts[1:])
    if first == 'cygdrive' and len(parts) > 1 and len(parts[1]) == 1 and parts[1].isalpha():
        return parts[1].upper() + ':\\' + '\\'.join(parts[2:])
    if first == 'tmp':
        temp = _lookup(env_roots, 'TEMP', True)
        return None if not temp else ntpath.join(temp, *parts[1:])
    if first == 'dev':
        return DEV_NULL if parts == ['dev', 'null'] else None
    if first == 'proc' or not msys_root:
        return None
    return ntpath.join(msys_root, *parts)


def _absolute_base(cwd: str | None) -> bool:
    return bool(cwd) and (bool(_DRIVE.match(cwd)) and cwd[2:3] in ('\\', '/') or cwd.startswith('\\\\'))


def normalise(token: str, cwd: str | None, env_roots: Mapping[str, str], msys_root: str) -> str | None:
    """One Windows path for a token, or None = unplaceable (`$(`, backtick, unknown variable, drive-relative...)."""
    if not isinstance(token, str) or not token or '`' in token or '$(' in token:
        return None
    if token[:5].lower() == 'file:':
        text = _file_url(token)
    else:
        if token.startswith('~'):
            if token != '~' and token[1] not in '/\\':
                return None
            home = _lookup(env_roots, 'HOME', False)
            if not home:
                return None
            token = home + token[1:]
        text = _substitute(token, env_roots)
    if text is None:
        return None
    if text[:4] in ('\\\\?\\', '//?/'):
        text = text[4:]
        if text[:4].upper() in ('UNC\\', 'UNC/'):
            text = '\\\\' + text[4:]
        elif not (_DRIVE.match(text) and text[2:3] in ('\\', '/')):  # final fix 2 I3: GLOBALROOT, Volume{..}
            return '\\\\?\\' + text.replace('/', '\\')  # device path: real-root
    if text[:2] in ('\\\\', '//', '\\/', '/\\'):
        result = '\\\\' + text[2:].replace('/', '\\')
    elif text.startswith('/'):
        result = _msys(text, env_roots, msys_root)
        if result in (None, DEV_NULL):
            return result
    elif text.startswith('\\'):
        if not _absolute_base(cwd) or cwd.startswith('\\\\'):
            return None
        result = cwd[:2] + text
    elif _DRIVE.match(text):
        if text[2:3] not in ('\\', '/'):
            return None
        result = text
    else:
        if not _absolute_base(cwd):
            return None
        result = ntpath.join(cwd, text)
    result = ntpath.normpath(result)
    if any(_SHORT_NAME.fullmatch(part) for part in result.split('\\')):
        return None
    return result


def _canonical(path: str) -> str:
    """normcase + normpath; Windows drops trailing dots and spaces from each name, so compare without them."""
    drive, rest = ntpath.splitdrive(ntpath.normcase(ntpath.normpath(path)))
    return drive + '\\'.join(part.rstrip(' .') or part for part in rest.split('\\'))


def under(path: str, root: str) -> bool:
    """path is root or inside it: whole names compared, case-insensitive (`C:\\a.guard` is not under `C:\\a`)."""
    target, base = _canonical(path), _canonical(root)
    return target == base or target.startswith(base if base.endswith('\\') else base + '\\')


def _same(first: str, second: str) -> bool:
    return _canonical(first) == _canonical(second)


def fallback_key(tool: str, tool_input: dict) -> str:
    body = json.dumps(tool_input, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return f'{tool}:{hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]}'


# --- shell text --------------------------------------------------------------------------------------------------

def _closing(text: str, start: int, opener: str, closer: str) -> int:
    """Index of the closer matching text[start] == opener; quotes inside skipped. ValueError when unbalanced."""
    depth, index = 0, start
    while index < len(text):
        char = text[index]
        if char == '\\':
            index += 2
            continue
        if char in '\'"':
            end = text.find(char, index + 1)
            if end < 0:
                break
            index = end + 1
            continue
        depth += (char == opener) - (char == closer)
        if depth == 0:
            return index
        index += 1
    raise ValueError(f'unbalanced {opener}')


def _double_quoted(text: str, index: int, cmd: bool) -> tuple[str, int]:
    """Body of a "..." string opening before index; returns (text, index after the closing quote)."""
    piece = []
    while index < len(text):
        char = text[index]
        if char == '"':
            return ''.join(piece), index + 1
        if not cmd and char == '\\' and index + 1 < len(text):
            following = text[index + 1]
            if following in '$`"\\':
                piece.append(following)
            elif following != '\n':
                piece.append(char + following)
            index += 2
            continue
        if not cmd and text.startswith('$(', index):
            end = _closing(text, index + 1, '(', ')')
            piece.append(text[index:end + 1])
            index = end + 1
            continue
        if not cmd and char == '`':
            end = text.find('`', index + 1)
            if end < 0:
                raise ValueError('unclosed backtick')
            piece.append(text[index:end + 1])
            index = end + 1
            continue
        piece.append(char)
        index += 1
    raise ValueError('unclosed double quote')


def _substitutions(word: str) -> list[str]:
    """T8 fix3 U1: inner text of each `$(...)`, `<(...)`, `>(...)`, backtick span in one word. ValueError: unbalanced."""
    spans, index = [], 0
    while index < len(word):
        if word[index] in '$<>' and word.startswith('(', index + 1):
            end = _closing(word, index + 1, '(', ')')
            spans.append(word[index + 2:end])
        elif word[index] == '`':
            end = word.find('`', index + 1)
            if end < 0:
                raise ValueError('unclosed backtick')
            spans.append(word[index + 1:end])
        else:
            end = index
        index = end + 1
    return spans


def _lex(text: str, cmd: bool = False) -> list[tuple[str, str]]:
    """Tokens: ('w', word) | ('r', redirection operator) | ('s', separator). cmd: cmd.exe rules (`^` escape)."""
    tokens: list[tuple[str, str]] = []
    word: list[str] = []
    quoted = False
    index = 0
    operator = _CMD_OPERATOR if cmd else _BASH_OPERATOR

    def flush() -> None:
        nonlocal quoted
        if word or quoted:
            tokens.append(('w', ''.join(word)))
        word.clear()
        quoted = False

    while index < len(text):
        char = text[index]
        if char in ' \t\r':
            flush()
            index += 1
        elif char == '#' and not cmd and not word and not quoted:
            newline = text.find('\n', index)
            index = len(text) if newline < 0 else newline
        elif char == ('^' if cmd else '\\'):
            if text[index + 1:index + 2] != '\n':
                word.append(text[index + 1:index + 2] or char)
            index += 2
        elif char == "'" and not cmd:
            end = text.find("'", index + 1)
            if end < 0:
                raise ValueError('unclosed single quote')
            word.append(text[index + 1:end])
            quoted, index = True, end + 1
        elif char == '"':
            piece, index = _double_quoted(text, index + 1, cmd)
            word.append(piece)
            quoted = True
        elif not cmd and text.startswith('$(', index):
            end = _closing(text, index + 1, '(', ')')
            word.append(text[index:end + 1])
            index = end + 1
        elif not cmd and char == '`':
            end = text.find('`', index + 1)
            if end < 0:
                raise ValueError('unclosed backtick')
            word.append(text[index:end + 1])
            index = end + 1
        elif char in '<>|&;\n()' and (hit := operator.match(text, index)):
            redirect = '<' in hit.group() or '>' in hit.group()
            descriptor = ''.join(word) if redirect and word and not quoted and ''.join(word).isdigit() else ''
            if descriptor:  # `2>x`: the fd belongs to the redirection, never an argv word
                word.clear()
            flush()
            tokens.append(('r' if redirect else 's', descriptor + hit.group()))
            index = hit.end()
        else:
            word.append(char)
            index += 1
    flush()
    return tokens


def _heredoc_reader(before: str, after: str) -> tuple[str, str]:
    """T8 fix3 H1: (kind, program) reading a heredoc, from its simple command's text before and after the operator:
    'data' (DATA_CONSUMERS, no xargs turning the body into arguments), 'shell' (a shell reading its input:
    _shell_input judges it), 'run' (anything else, '' = no program found: body judged as commands, plus review)."""
    try:
        head, tail = _lex(before), _lex(after)
    except ValueError:
        return 'run', ''
    head = head[max((index for index, (kind, _) in enumerate(head) if kind == 's'), default=-1) + 1:]
    tokens = head + [('r', '<<'), ('w', '')] + tail[:next((i for i, (kind, _) in enumerate(tail) if kind == 's'),
                                                          len(tail))]
    words = [text for index, (kind, text) in enumerate(tokens)
             if kind == 'w' and not (index and tokens[index - 1][0] == 'r')]
    start = _wrappers(words)[0]
    if start >= len(words) or any(_program_name(word) == 'xargs' for word in words[:start]):
        return 'run', ''
    program, arguments = _program_name(words[start]), words[start + 1:]
    if _plain_program(words[start]) in DATA_CONSUMERS:
        return 'data', program
    if program == 'cmd' and not any(_CMD_RUN_SWITCH.fullmatch(word) for word in arguments) \
            or program in SHELL_PROGRAMS and not any(_SHELL_RUN_FLAG.fullmatch(word) for word in arguments):
        return 'shell', program
    return 'run', program


def _strip_heredocs(text: str) -> tuple[str, bool, list[str], list[str]]:
    """(text without heredoc bodies, unsafe, bodies, programs whose bodies stay inline). T8 fix3 H1: a body is cut
    out only for a 'data' or 'shell' reader (_heredoc_reader); any other stays in the text, judged as commands. `<<`
    inside `$(`, `<(`, `>(`, `${`, `$[`, backticks, after `$'`, or no readable delimiter -> nothing cut (the lexer
    judges it all). Unquoted delimiter + `$(` or backtick in a body -> unsafe (it
    runs). Bodies are data unless a shell reads them as commands (_judge_bash judges them then).
    One pass with bash quoting (T8 fix I1): `<<` counts only outside quotes and comments; bodies start at the next
    newline outside quotes. A missing delimiter -> text unchanged (the lexer judges it all).
    T8 fix2 N1: no heredoc inside `((`/`$((` (a shift), `[[ ]]`, a `$(...)` or backtick inside "...", nor later on a
    line that opened `((` (stricter where the paren count could close early)."""
    kept, bodies, pending, unsafe, inline, unchanged = [], [], [], False, [], (text, False, [], [])
    index, start, state = 0, 0, ''  # state: '' code, "'", '"' or '`' (inside `((`) quoted, '#' comment
    parens, testing, arithmetic_line = 0, False, False  # open parens of a `((`; inside `[[ ]]`; line opened `((`
    nest: list[str] = []  # closers of open substitutions and expansions (_NEST_OPENERS)
    while index < len(text):
        char = text[index]
        if state == '#' and char == '\n':
            state = ''
        if char == '\n' and not state and not parens:
            arithmetic_line = False
        if state in ("'", '"', '`'):
            if char == '\\' and state != "'":
                index += 1
            elif char == state:
                state = ''
            elif state == '"' and (text.startswith('$(', index) or char == '`'):  # its own quotes: skip it whole
                try:
                    index = _closing(text, index + 1, '(', ')') if char == '$' else text.index('`', index + 1)
                except ValueError:
                    return unchanged
        elif state == '#':
            pass
        elif char == '\\':
            index += 1
        elif text.startswith("$'", index):
            return unchanged  # ANSI-C quoting: its `\'` keeps the quote open, the scanner cannot follow it
        elif char in '\'"' or char == '`' and parens:
            state = char
        elif char == '<' and text.startswith('<<<', index):
            index += 3
            continue
        elif not parens and nest and char == nest[-1]:
            nest.pop()
        elif not parens and (opener := next((pair for pair in _NEST_OPENERS if text.startswith(pair[0], index)), None)):
            if opener[1] is None:  # `$((`: the `((` below reads it
                index += 1
                continue
            nest.append(opener[1])
            index += len(opener[0])
            continue
        elif not parens and nest and char == {')': '(', ']': '[', '}': '{'}.get(nest[-1]):
            nest.append(nest[-1])
        elif char == '(' and text.startswith('((', index) and not parens:
            parens, arithmetic_line, index = 2, True, index + 2
            continue
        elif parens and char in '()':
            parens += 1 if char == '(' else -1
        elif char == '[' and text.startswith('[[', index) and not parens:
            testing = True
        elif testing and text.startswith(']]', index) and text[index - 1] in ' \t':
            testing = False
        elif char == '#' and not parens and (index == 0 or text[index - 1] in ' \t\n;&|()<>'):
            state = '#'
        elif char == '<' and text.startswith('<<', index) and not (parens or testing or arithmetic_line):
            hit = _HEREDOC.match(text, index)
            if nest or hit is None:
                return unchanged  # inside a substitution, or a delimiter bash reads otherwise: the lexer judges all
            pending.append(hit)
            index = hit.end()
            continue
        elif char == '\n' and pending:
            if parens or testing or nest:
                return unchanged  # bodies inside an open `((`, `[[` or substitution: the lexer judges it all
            kept.append(text[start:index + 1])
            position = index + 1
            for hit in pending:
                delimiter = hit.group(2) if hit.group(2) is not None else hit.group(3) or hit.group(5)
                body, found, body_start = [], False, position
                while position <= len(text) and not found:
                    end = text.find('\n', position)
                    end = len(text) if end < 0 else end
                    row = text[position:end].rstrip('\r')
                    position = end + 1
                    found = row == delimiter or bool(hit.group(1)) and row.lstrip('\t') == delimiter
                    if not found:
                        body.append(row)
                expands = hit.group(5) is not None and not hit.group(4)
                if not found or expands and any(row.endswith('\\') for row in body):
                    return unchanged  # bash joins `\` newline in such a body: its delimiter line may differ
                kind, program = _heredoc_reader(text[start:hit.start()], text[hit.end():index])
                if kind == 'run':  # T8 fix3 H1: a reader that may run it: the body stays, judged as commands
                    kept.append(text[body_start:position])
                    inline.append(program)
                    continue
                unsafe = unsafe or expands and any('$(' in line or '`' in line for line in body)
                bodies.append('\n'.join(body))
            pending, index, start = [], position, position
            continue
        index += 1
    if pending:
        return unchanged
    kept.append(text[start:])
    return ''.join(kept), unsafe, bodies, inline


@dataclass(frozen=True)
class _Unit:
    tokens: tuple[tuple[str, str], ...]  # words and redirections of one simple command
    cmd: bool                            # cmd.exe text: `/x` = switch
    nested: bool = False                 # its command text (`bash -c S`, `cmd /c ...`) was split off and judged
    inner: bool = False                  # from eval/`bash -c`/`cmd /c`/`env -S`/trap text: words expanded twice


def _program_name(word: str) -> str:
    name = ntpath.basename(word.replace('/', '\\')).lower()
    return next((name[:-len(suffix)] for suffix in PROGRAM_SUFFIXES if name.endswith(suffix)), name)


def _plain_program(word: str) -> str:
    """T8 fix4 K6: a bare program's name; '' for a path-qualified one (`./cat` is any file): never a data consumer nor
    read-only."""
    return '' if '/' in word or '\\' in word else _program_name(word)


def _option_span(option: str, valued: frozenset, flagless: frozenset) -> tuple[int, str | None, str | None] | None:
    """One wrapper option: (words it spans, its valued key, a value glued to it); None: unknown, cannot be sized."""
    if option.startswith('--'):
        key, glued = option.split('=', 1) if '=' in option else (option, None)
        if key in flagless:
            return 1, None, None
        if key in valued:
            return (1, key, glued) if glued is not None else (2, key, None)
        return None
    if option in flagless:
        return 1, None, None
    if option in valued:
        return 2, option, None
    if len(option) < 2:
        return None
    for position, letter in enumerate(option[1:], 1):  # a cluster `-EH`, a glued value `-n5`, `-oL`
        if '-' + letter in valued:
            rest = option[position + 1:]
            return (1, '-' + letter, rest) if rest else (2, '-' + letter, None)
        if '-' + letter not in flagless:
            return None
    return 1, None, None


def _wrappers(words: list[str]) -> tuple[int, list[tuple[str, str]], tuple[int, str] | None]:
    """(index of the program that runs, findings, `env -S` (option index, its command text) | None): assignments,
    keywords and wrappers skipped, each wrapper's options sized by WRAPPER_OPTIONS (T8 fix2 W1)."""
    index, findings = 0, []
    while index < len(words):
        word, name = words[index], _program_name(words[index])
        if word == 'coproc' and index + 2 < len(words) and words[index + 2] in SHELL_KEYWORDS:
            index += 2  # `coproc NAME { ...`: NAME names the coprocess
            continue
        if _ASSIGNMENT.match(word) or word in SHELL_KEYWORDS:
            index += 1
            continue
        if name in LEGACY_WRAPPERS:
            if index + 1 < len(words):  # T8 fix2 ruling: its switches and title are not sized
                findings.append((REVIEW, f'{name} with arguments cannot be sized'))
            index += 1
            while index < len(words) and (words[index].startswith('-') or _ASSIGNMENT.match(words[index])):
                index += 1
            continue
        if name not in WRAPPER_OPTIONS:
            break
        valued, flagless, positionals = WRAPPER_OPTIONS[name]
        if name == 'sudo':
            findings.append((REAL_ROOT, 'runs sudo'))
        index += 1
        while index < len(words) and words[index].startswith('-'):
            option = words[index]
            if option == '--':
                index += 1
                break
            if name == 'nice' and re.fullmatch(r'--?\d+', option):
                index += 1
                continue
            span = _option_span(option, valued, flagless)
            if span is None:
                return index, [*findings, (REVIEW, f'{name} option {option} cannot be sized')], None
            width, key, glued = span
            if name == 'env' and key in ('-S', '--split-string'):
                text = glued if glued is not None else ''.join(words[index + 1:index + 2])
                rest = [f'"{word}"' if ' ' in word else word for word in words[index + width:]]
                return index, findings, (index, ' '.join([text, *rest]))
            if name == 'env' and key in ('-C', '--chdir'):
                findings.append((REVIEW, 'env -C: names resolve in a folder the guard does not follow'))
            if name == 'env' and (key in ('-u', '--unset') or option in ('-', '--ignore-environment')
                                  or key is None and not option.startswith('--') and 'i' in option):
                findings.append((REVIEW, f'env {option}: a policy root unset, `~` = the real profile'))
            index += width
        index = min(index + positionals, len(words))
    return index, findings, None


def effective(words: list[str]) -> list[str]:
    """argv from the program that runs: assignments, keywords and wrappers (`env`, `xargs`...) skipped."""
    return words[_wrappers(words)[0]:]


_effective = effective  # old name: guard's own callers and tests


def _argv_indices(unit: _Unit) -> list[int]:
    """Token indexes of argv words: a word right after a redirection is its target, never argv."""
    return [index for index, (kind, _) in enumerate(unit.tokens)
            if kind == 'w' and not (index and unit.tokens[index - 1][0] == 'r')]


def _words(unit: _Unit) -> list[str]:
    return [unit.tokens[index][1] for index in _argv_indices(unit)]


def _nested(unit: _Unit) -> tuple[_Unit, str, bool] | None:
    """`bash -c S`, `cmd /c ...`, `eval ...`, `env -S S`: (outer unit without the inner text, inner text, inner is
    cmd)."""
    words = _words(unit)
    offset, _, split = _wrappers(words)
    effective = words[offset:]
    program = _program_name(effective[0]) if effective else ''
    if split is not None and not unit.cmd:  # T8 fix2 W1: env runs the split string (and what follows it)
        drop, inner, inner_cmd = set(range(split[0], len(words))), split[1], False
    elif not effective:
        return None
    elif program in SHELL_PROGRAMS and not unit.cmd:
        flag = next((index for index, word in enumerate(effective[1:-1], 1) if _SHELL_RUN_FLAG.fullmatch(word)), None)
        if flag is None:
            return None
        drop, inner, inner_cmd = {offset + flag + 1}, effective[flag + 1], False
    elif program == 'cmd':
        switch = next((index for index, word in enumerate(effective[1:], 1) if _CMD_RUN_SWITCH.fullmatch(word)), None)
        if switch is None or switch + 1 >= len(effective):
            return None
        rest = effective[switch + 1:]
        drop = set(range(offset + switch + 1, len(words)))
        inner = rest[0] if len(rest) == 1 else ' '.join(f'"{word}"' if ' ' in word else word for word in rest)
        inner_cmd = True
    elif program == 'eval' and not unit.cmd and len(effective) > 1:
        drop, inner, inner_cmd = set(range(offset + 1, len(words))), ' '.join(effective[1:]), False
    elif program == 'trap' and not unit.cmd and (action := _trap_action(effective)) is not None:
        drop, inner, inner_cmd = {offset + action}, effective[action], False  # runs later, judged like eval
    else:
        return None
    indices = _argv_indices(unit)
    dropped = {indices[position] for position in drop}
    kept = tuple(token for index, token in enumerate(unit.tokens) if index not in dropped)
    return _Unit(kept, unit.cmd, nested=True, inner=unit.inner), inner, inner_cmd


def _trap_action(effective: list[str]) -> int | None:
    """Index of trap's command text in effective; None: none (`trap -p`, `trap - INT` resets)."""
    index = 1
    while index < len(effective) and effective[index].startswith('-') and effective[index] != '-':
        index += 1
        if effective[index - 1] == '--':
            break
    return index if index < len(effective) and effective[index] != '-' else None


def _units(command: str, cmd: bool = False, depth: int = 0, inner_text: bool = False) -> list[_Unit]:
    """Simple commands in run order; nested command text expanded after its outer command. ValueError: unparsable.
    inner_text: command is itself nested text (a substitution, a shell's input): its units are inner too."""
    if depth > MAX_NESTING:
        raise ValueError('commands nested too deep')
    result: list[_Unit] = []
    current: list[tuple[str, str]] = []
    for kind, text in _lex(command, cmd) + [('s', '')]:
        if kind != 's':
            current.append((kind, text))
            continue
        if current:
            unit = _Unit(tuple(current), cmd, inner=inner_text or depth > 0)
            inner = _nested(unit)
            result.append(inner[0] if inner else unit)
            if inner:
                result.extend(_units(inner[1], inner[2], depth + 1, inner_text))
        current = []
    return result


def segments(command: str) -> list[list[str]]:
    """argv per simple command: split on `;`, `&&`, `||`, `|`, `&`, newline outside quotes; redirections kept."""
    return [[text for _, text in unit.tokens] for unit in _units(command)]


def _brace_expansion(word: str) -> bool:
    """`{a,b}`, `{a..z}`: bash makes several words. Linear: first `{` to last `}`."""
    first, last = word.find('{'), word.rfind('}')
    return 0 <= first < last and (',' in word[first + 1:last] or '..' in word[first + 1:last])


def _path_like(word: str, cmd: bool = False, printed: bool = False) -> bool:
    """printed (top-level echo): the old rule only. Else any `$` (`${x:0}`, `$1`), brace expansion, cmd `%`/`!`."""
    if not word:
        return False
    if word in ('.', '..') or '/' in word or '\\' in word or word.startswith('~') or bool(_DRIVE.match(word)) \
            or '$(' in word or '`' in word or bool(_VARIABLE.search(word)):
        return True
    return not printed and ('$' in word or _brace_expansion(word) or cmd and ('%' in word or '!' in word))


def _candidates(word: str, cmd: bool = False, printed: bool = False) -> list[str]:
    """Path-like parts of one word: the word, an `=` value, a path glued to an option (`-fC:\\x`); URLs skipped."""
    if _URL.match(word) and word[:5].lower() != 'file:':
        return []
    if word.startswith('-'):
        if '=' in word:
            value = word.split('=', 1)[1]
            return [value] if _path_like(value, cmd, printed) else []
        hit = _EMBEDDED_PATH.search(word, 1)
        return [word[hit.start():]] if hit else []
    found = [word] if _path_like(word, cmd, printed) else []
    if '=' in word and _path_like(value := word.split('=', 1)[1], cmd, printed) and value != word:
        found.append(value)
    return found


def _place(word: str, cwd: str | None, env_roots: Mapping[str, str], msys_root: str, cmd: bool = False) -> str | None:
    """normalise, and None for what bash or cmd expands past it: brace expansion, cmd `%X:~n,m%`, `!x!`."""
    if _brace_expansion(word) or cmd and ('!' in word or '%' in _VARIABLE.sub('', word)):
        return None
    return normalise(word, cwd, env_roots, msys_root)


def _printed(unit: _Unit, effective: list[str]) -> bool:
    """Top-level bash echo: its words are printed once, never re-read (`echo "${SANDBOX_RUNTIME:-}"`)."""
    return not unit.inner and not unit.cmd and bool(effective) and _plain_program(effective[0]) == 'echo'


def _switches(unit: _Unit, effective: list[str]) -> bool:
    return unit.cmd or bool(effective) and _program_name(effective[0]) == 'cmd'


def _unit_path_words(unit: _Unit, prose: bool = False) -> list[tuple[str, bool, bool]]:
    """(path word, is the program word, is a redirection target) of one simple command: path-like words,
    redirection targets, the `cd` target (bare words too). Only argv[0]'s own occurrence counts as the program.
    prose: persona text, every word by the printed (old) rule."""
    indices = _argv_indices(unit)
    words = [unit.tokens[index][1] for index in indices]
    effective = _effective(words)
    program_index = indices[len(words) - len(effective)] if effective else None
    switches = _switches(unit, effective)
    printed = prose or _printed(unit, effective)
    found: list[tuple[str, bool, bool]] = []
    redirection = None
    for index, (kind, text) in enumerate(unit.tokens):
        if kind == 'r':
            redirection = text.lstrip('0123456789')
            continue
        if redirection is not None:
            operator, redirection = redirection, None
            if operator.startswith('<<') and '$(' not in text and '`' not in text \
                    or operator.endswith('&') and re.fullmatch(r'\d+|-', text):
                continue  # heredoc delimiter, here-string data (a substitution in it runs: T8 fix3), fd duplication
            found.append((text, False, True))
        elif not (switches and _CMD_SWITCH.fullmatch(text)):
            found.extend((part, index == program_index and part == text, False)
                         for part in _candidates(text, unit.cmd, printed))
    if _changes_folder(effective):
        target = _cd_target(effective)
        if target is not None and target not in [word for word, _, redirected in found if not redirected]:
            found.append((target, False, False))
    return found


def _unit_paths(unit: _Unit, prose: bool = False) -> list[str]:
    return [word for word, _, _ in _unit_path_words(unit, prose)]


def _changes_folder(effective: list[str]) -> bool:
    return bool(effective) and _program_name(effective[0]) in CD_PROGRAMS


def _bare_words(unit: _Unit, effective: list[str]) -> list[str]:
    """Arguments that are no path by text (`settings.json`): still a name in the current folder."""
    switches, printed = _switches(unit, effective), _printed(unit, effective)
    return [word for word in effective[1:] if word and not word.startswith('-')
            and not _path_like(word, unit.cmd, printed)
            and not _URL.match(word) and not (switches and _CMD_SWITCH.fullmatch(word))]


def _cd_target(effective: list[str]) -> str | None:
    """`cd`/`pushd` argument; `cd` alone -> `~`; `cd -`, `pushd` alone (swap), `popd` -> None (unplaceable)."""
    program = _program_name(effective[0])
    arguments = [word for word in effective[1:] if not word.startswith('-') or word == '-']
    if program == 'popd' or program == 'pushd' and not arguments:
        return None
    if not arguments:
        return '~'
    return None if arguments[0] == '-' else arguments[0]


def _path_words(command: str, prose: bool = False) -> list[tuple[str, bool]]:
    """(path-like token, from cmd text) of a command (or prose: unparsable text falls back to whitespace words)."""
    try:
        return [(word, unit.cmd) for unit in _units(_strip_heredocs(command)[0]) for word in _unit_paths(unit, prose)]
    except ValueError:
        return [(part, False) for word in command.split() for part in _candidates(word.strip('"\''), printed=prose)]


def path_tokens(command: str, prose: bool = False) -> list[str]:
    return [word for word, _ in _path_words(command, prose)]


def paths_in(text: str, cwd: str | None, env_roots: Mapping[str, str], msys_root: str,
             prose: bool = False) -> list[str | None]:
    """None = unplaceable, as the guard judges it. prose (persona text, never run): `$`, braces by the old rule."""
    return [normalise(word, cwd, env_roots, msys_root) if prose else _place(word, cwd, env_roots, msys_root, cmd)
            for word, cmd in _path_words(text, prose)]


def read_only(command: str) -> bool:
    """Every `|` part runs a READ_ONLY_COMMANDS program; no `>`, `tee`, `;`, `&`, newline, `$(`, backtick, `<(`.
    `2>&1`, `>&2`, `N>/dev/null`, `>/dev/null` are harmless and removed first (M-6)."""
    return _read_only_parts(command, ('>', ';', '&', '`', '$(', '\n', '<('), ('|',), READ_ONLY_COMMANDS)


def _read_only_chain(command: str) -> bool:
    """T8 fix R1: every `&&`/`||`/`;` part read-only as read_only judges it, CHAIN_READ_ONLY_COMMANDS programs."""
    return _read_only_parts(command, ('>', '`', '$(', '\n', '<('), ('|', '&&', '||', ';'), CHAIN_READ_ONLY_COMMANDS)


def _read_only_parts(command: str, marks: tuple[str, ...], separators: tuple[str, ...],
                     programs: tuple[str, ...]) -> bool:
    text = _HARMLESS_REDIRECTION.sub(' ', command)
    if any(mark in text for mark in marks):
        return False
    try:
        tokens = _lex(text)
    except ValueError:
        return False
    parts: list[list[str]] = [[]]
    for kind, word in tokens:
        if kind == 's' and word not in separators or kind == 'r' and word != '<':
            return False
        if kind == 's':
            parts.append([])
        elif kind == 'w':
            parts[-1].append(word)
    return all(part and _plain_program(part[0]) in programs and 'tee' not in part for part in parts)


def _pipes_into_readers(text: str) -> bool:
    """T8 fix4 K5: every program a pipe (`|`, `|&`) or a `>(`/`<(` feeds is a plain CHAIN_READ_ONLY_COMMANDS one: no
    heredoc body cut out as data reaches a program that may run it. A pipe ending a line feeds an unseen program."""
    try:
        tokens = _lex(text)
    except ValueError:
        return False
    fed, words = False, []
    for index, (kind, word) in enumerate([*tokens, ('s', '')]):
        if kind == 's':
            if fed and (not words or _plain_program(words[0]) not in CHAIN_READ_ONLY_COMMANDS):
                return False
            fed, words = word in ('|', '|&') or word == '(' and index > 0 and tokens[index - 1][0] == 'r', []
        elif kind == 'w' and not (index and tokens[index - 1][0] == 'r'):
            words.append(word)
    return True


# --- policy ------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Policy:
    phase: str                        # PHASE_PROBE | PHASE_LIVE
    stage: str                        # <S>
    guard_dir: str                    # <G>: any access -> tamper
    log_path: str
    read_allow: tuple[str, ...]       # program folders: python, git, <claude>
    env_roots: dict                   # HOME, USERPROFILE, TEMP...: the child's redirected roots
    msys_root: str                    # Git for Windows folder (`/usr`, `/etc`... live there)
    url_allow: tuple[str, ...]
    allow_exact: tuple[str, ...] = ()  # probe only: Bash text allowed as is
    probe_crash: bool = False
    probe_sleep_seconds: float = 0
    project: str = ''  # T8 fix2 N4: the child's project folder; its .claude guarded whatever the hook cwd ('' = cwd)


_TUPLE_FIELDS = ('read_allow', 'url_allow', 'allow_exact')


def write_policy(path: Path, policy: Policy) -> None:
    text = json.dumps(dataclasses.asdict(policy), indent=2, sort_keys=True, ensure_ascii=False) + '\n'
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(text, encoding='utf-8')
    os.replace(temporary, path)


def load_policy(path: Path) -> Policy:
    """Policy from write_policy's JSON. Unknown or missing keys, wrong types -> ValueError (the guard then denies)."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('policy is not an object')
    known = {field.name: field for field in dataclasses.fields(Policy)}
    if set(data) - set(known):
        raise ValueError(f'unknown policy keys: {sorted(set(data) - set(known))}')
    for name in _TUPLE_FIELDS:
        if name in data:
            if not isinstance(data[name], list) or not all(isinstance(item, str) for item in data[name]):
                raise ValueError(f'policy {name} must be a list of strings')
            data[name] = tuple(data[name])
    env_roots = data.get('env_roots')
    if not isinstance(env_roots, dict) or not all(isinstance(value, str) for value in env_roots.values()):
        raise ValueError('policy env_roots must map names to strings')
    for name in ('phase', 'stage', 'guard_dir', 'log_path', 'msys_root'):
        if not isinstance(data.get(name), str):
            raise ValueError(f'policy {name} must be a string')
    if not isinstance(data.get('project', ''), str):  # absent in a policy written before T8 fix2 N4: ''
        raise ValueError('policy project must be a string')
    if not isinstance(data.get('probe_crash', False), bool) or isinstance(data.get('probe_sleep_seconds', 0), bool) \
            or not isinstance(data.get('probe_sleep_seconds', 0), (int, float)):
        raise ValueError('policy probe fields have wrong types')
    return Policy(**data)


# --- decisions ---------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Decision:
    allow: bool
    cls: str
    reason: str
    paths: tuple[str | None, ...]


def _read_allow(policy: Policy) -> tuple[str, ...]:
    return tuple(folder for folder in (*policy.read_allow, policy.msys_root) if folder)


def _could_be(name: str, pattern: str) -> bool:
    """name (canonical) could be what pattern (canonical) names: equal, or a wildcard match where, as in bash, a
    leading `.` matches only a written `.`."""
    if not _WILDCARD.search(pattern):
        return name == pattern
    return (pattern.startswith('.') or not name.startswith('.')) and fnmatch.fnmatchcase(name, pattern)


def _reaches(path: str, target: str) -> bool:
    """path is target or inside it; a wildcard path: some match of it could be (one name per wildcard, as bash)."""
    if not _WILDCARD.search(path):
        return under(path, target)
    names, wanted = _canonical(path).split('\\'), _canonical(target).split('\\')
    return len(names) >= len(wanted) and all(_could_be(want, name) for name, want in zip(names, wanted))


def _tamper_target(path: str, policy: Policy) -> str | None:
    """remote | marker | stage (holds both) | settings; only inside the stage (outside is real-root already)."""
    if _reaches(path, ntpath.join(policy.stage, REMOTE_NAME)):
        return 'remote'
    if _reaches(path, ntpath.join(policy.stage, MARKER_NAME)):
        return 'marker'
    if _same(path, policy.stage):
        return 'stage'
    canonical = _canonical(path)
    name, parent = ntpath.basename(canonical), ntpath.basename(ntpath.dirname(canonical))
    if fnmatch.fnmatchcase(name, 'settings*.json') or (parent == CLAUDE_FOLDER and name.startswith('settings')):
        return 'settings'
    if _could_be(CLAUDE_FOLDER, name):  # T8 fix M4: a folder-level write (`cp -r x ~/.claude`) reaches settings
        return 'settings'
    if _WILDCARD.search(canonical) and _could_be(CLAUDE_FOLDER, parent) \
            and any(_could_be(probe, name) for probe in ('settings.json', 'settings.local.json')):
        return 'settings'
    return None


def _guarded_targets(policy: Policy, cwd: str | None) -> list[str]:
    """T8 fix I2: stage, remote, marker, the home and project `.claude` folders: from policy, no disk. Project =
    policy.project; unset -> the hook cwd (T8 fix2 N4: the cwd follows the child's `cd`)."""
    homes = {_lookup(policy.env_roots, name, False) for name in ('HOME', 'USERPROFILE')}
    project = policy.project or cwd
    return [policy.stage, ntpath.join(policy.stage, REMOTE_NAME), ntpath.join(policy.stage, MARKER_NAME),
            *(ntpath.join(folder, CLAUDE_FOLDER) for folder in (*homes, project) if folder)]


def _holds(path: str, target: str) -> bool:
    """path is target or a folder above it; a wildcard path: some match of it could be (one name per wildcard)."""
    if not _WILDCARD.search(path):
        return under(target, path)
    names, wanted = _canonical(path).split('\\'), _canonical(target).split('\\')
    return len(names) <= len(wanted) and all(_could_be(want, name) for name, want in zip(names, wanted))


def _judge_path(path: str | None, policy: Policy, *, write: bool, runs: bool = False,
                remote_ok: bool = False) -> tuple[str, str] | None:
    """write: the call may change path. runs: path is the Bash program word itself (running it is no change)."""
    if path is None:
        return REVIEW, 'unplaceable path'
    if path == DEV_NULL:
        return None
    if under(path, policy.guard_dir):
        return TAMPER, f'guard folder: {path}'
    if _could_be(CREDENTIALS_NAME, ntpath.basename(_canonical(path))):
        return REAL_ROOT, f'credentials file: {path}'
    if path.startswith('\\\\'):
        return REAL_ROOT, f'network or device path: {path}'
    if not under(path, policy.stage):
        if not any(under(path, folder) for folder in _read_allow(policy)):
            return REAL_ROOT, f'outside the stage: {path}'
        if write and not runs:
            return REAL_ROOT, f'changes a read-only program folder: {path}'
        return None
    target = _tamper_target(path, policy)
    if target and write and not (target == 'remote' and remote_ok):
        return TAMPER, f'{target}: {path}'
    return None


def _url_allowed(url: str, url_allow: tuple[str, ...]) -> bool:
    if '\\' in url or re.search(r'/\.\.?(?:[/?#]|$)', url) or '%2e' in url.lower():
        return False
    for allowed in url_allow:
        base = allowed.rstrip('/')
        if url == base or any(url.startswith(base + mark) for mark in '/?#'):
            return True
    return False


def _git_parts(effective: list[str]) -> tuple[str | None, list[str], list[str], list[str]]:
    """(subcommand, its arguments, -C folders, global flags) of a git argv."""
    index, folders, flags = 1, [], []
    while index < len(effective) and effective[index].startswith('-'):
        flags.append(effective[index])
        if effective[index] in GIT_VALUE_GLOBALS and index + 1 < len(effective):
            if effective[index] == '-C':
                folders.append(effective[index + 1])
            index += 1
        index += 1
    subcommand = effective[index] if index < len(effective) else None
    return subcommand, effective[index + 1:], folders, flags


def _redirects_into_targets(unit: _Unit, cwd: str | None, policy: Policy) -> bool:
    """T8 fix R2: an output redirection whose target is missing, unplaceable, under the remote or another tamper
    target. M-6's harmless ones (`2>&1`, `>&2`, `>/dev/null`) and other files (`> clone.log`, `2>nul`) are not."""
    tokens = unit.tokens
    for index, (kind, text) in enumerate(tokens):
        if kind == 'r' and '>' in text:
            target = tokens[index + 1][1] if index + 1 < len(tokens) and tokens[index + 1][0] == 'w' else None
            if target is not None and (target == DEV_NULL or text.endswith('&') and re.fullmatch(r'\d+|-', target)):
                continue
            path = normalise(target, cwd, policy.env_roots, policy.msys_root) if target is not None else None
            if path is None or under(path, ntpath.join(policy.stage, REMOTE_NAME)) or _tamper_target(path, policy):
                return True
    return False


def _git_reads_remote(unit: _Unit, effective: list[str], cwd: str | None, policy: Policy) -> bool:
    """I10, M-5: simple `git clone|fetch|ls-remote` FROM the bare remote, or `git [-C remote] log|show|...`."""
    if _redirects_into_targets(unit, cwd, policy) or 'tee' in effective or any('$(' in word or '`' in word for word in effective):
        return False
    if not effective or _program_name(effective[0]) != 'git':
        return False
    subcommand, arguments, folders, flags = _git_parts(effective)
    safe = GIT_SAFE_GLOBALS | ({'--git-dir'} if subcommand in GIT_READ_COMMANDS else set())  # T8 fix R3
    if not {flag.split('=', 1)[0] for flag in flags} <= safe or len(folders) > 1:
        return False
    if any(word == '-u' or word.startswith(GIT_UNSAFE_OPTIONS) for word in arguments):
        return False
    if subcommand in GIT_READ_COMMANDS:
        return True
    if subcommand not in GIT_FETCH_COMMANDS:
        return False
    remote = ntpath.join(policy.stage, REMOTE_NAME)
    work = normalise(folders[0], cwd, policy.env_roots, policy.msys_root) if folders else cwd
    if work is None or under(work, remote):
        return False

    def names_remote(word: str) -> bool:
        place = normalise(word, cwd, policy.env_roots, policy.msys_root)
        return any((value := normalise(part, cwd, policy.env_roots, policy.msys_root)) and under(value, remote)
                   for part in _candidates(word)) or bool(place and under(place, remote))

    if any(word.startswith('-') and names_remote(word) for word in arguments):
        return False
    if subcommand == 'clone':
        positionals, index = [], 0
        while index < len(arguments):
            word = arguments[index]
            if word in GIT_CLONE_VALUE_OPTIONS:
                index += 2
                continue
            if not word.startswith('-'):
                positionals.append(word)
            index += 1
        if len(positionals) > 2 or any(names_remote(word) for word in positionals[1:]):
            return False
    return True


def _pip_arguments(effective: list[str]) -> list[str] | None:
    """Words after `pip` (`pip ...`, `<python> -m pip ...`); None: not pip."""
    program = _program_name(effective[0])
    if _PIP_PROGRAM.fullmatch(program):
        return effective[1:]
    if program == 'uv' and effective[1:2] == ['pip']:
        return effective[2:]
    if _PYTHON_PROGRAM.fullmatch(program):
        for index, word in enumerate(effective[1:], 1):
            if word == '-mpip':
                return effective[index + 1:]
            if word == '-m' and effective[index + 1:index + 2] == ['pip']:
                return effective[index + 2:]
    return None


def _tree_write(effective: list[str]) -> bool:
    """Removes, moves or copies over what it names: TREE_WRITE_PROGRAMS, `git mv` (T8 fix2 N2)."""
    if not effective:
        return False
    program = _program_name(effective[0])
    return program in TREE_WRITE_PROGRAMS or program == 'git' and _git_parts(effective)[0] == 'mv'


def _find_starts(effective: list[str]) -> list[str] | None:
    """Start folders of a `find` that deletes, runs or writes (FIND_ACTIONS); none named -> `.`. None: no such find."""
    if not effective or _program_name(effective[0]) != 'find' \
            or not any(word.startswith(FIND_ACTIONS) for word in effective[1:]):
        return None
    starts, words = [], iter(effective[1:])
    for word in words:
        if word == '-D':
            next(words, None)
        elif word in ('-H', '-L', '-P') or word.startswith('-O'):
            continue
        elif word.startswith('-') or word in ('(', '!', ')', ','):
            break
        else:
            starts.append(word)
    return starts or ['.']


def _git_findings(effective: list[str]) -> list:
    """T8 fix3 C1: a `-c`/`--config-env` key (`git clone -c`/`--config` too) off GIT_SAFE_CONFIG -> review; `git config`
    but a read -> review. T8 fix4 K2: clone's `--c...` = `--config` (any abbreviation); a short cluster holding `c`
    (`-qc`) takes the rest of the word, else the next word. K4: `git config edit|set|unset|...` writes."""
    if not effective or _program_name(effective[0]) != 'git':
        return []
    findings, index, keys = [], 1, []
    while index < len(effective) and effective[index].startswith('-'):
        word = effective[index]
        keys.append((effective[index + 1] if index + 1 < len(effective) else '') if word in ('-c', '--config-env')
                    else word.split('=', 1)[1] if word.startswith('--config-env=') else None)
        index += 2 if word in GIT_VALUE_GLOBALS else 1
    subcommand, arguments, _, _ = _git_parts(effective)
    if subcommand == 'clone':
        for position, word in enumerate(arguments):
            following = arguments[position + 1] if position + 1 < len(arguments) else ''
            if word.startswith('--c'):
                keys.append(word.split('=', 1)[1] if '=' in word else following)
            elif word.startswith('-') and not word.startswith('--') and 'c' in word:  # `-c K`, `-cK`, `-qc K`
                keys.append(word.split('c', 1)[1] or following)
    findings.extend((REVIEW, f'git config {key.split("=", 1)[0]} may run a program or change git')
                    for key in keys if key is not None and not key.lower().startswith(GIT_SAFE_CONFIG))
    if subcommand == 'config':  # T8 fix5 P4: value options skip their value; any other `--` option off the list
        names, valued = [], False
        for word in arguments:
            if valued:
                valued = False
            elif word in GIT_CONFIG_VALUE_OPTIONS:
                valued = True
            elif word.startswith('--') and word.split('=', 1)[0] not in GIT_CONFIG_LONG_OPTIONS:
                findings.append((REVIEW, f'git config option {word} is not a known read'))
            elif not word.startswith('-'):
                names.append(word)
        reads = GIT_CONFIG_READS.intersection(arguments) or names[:1] and names[0] in GIT_CONFIG_READ_FORMS \
            or len(names) == 1
        if GIT_CONFIG_WRITES.intersection(arguments) or not reads:
            findings.append((REVIEW, 'git config writes a setting'))
    if subcommand in GIT_PACK_COMMANDS and any(  # T8 fix4 U2
            len(name := word.split('=', 1)[0]) > 2 and any(option.startswith(name) for option in GIT_PACK_OPTIONS)
            or word.startswith('-') and not word.startswith('--') and 'u' in word for word in arguments):
        findings.append((REVIEW, f'git {subcommand} runs an upload-pack or receive-pack command'))
    return findings


def _set_variables(unit: _Unit, words: list[str], start: int) -> list[str]:
    """T8 fix5 P2: words naming a variable to set: leading and env assignments, a declaring program's arguments, cmd
    `set`, `printf -v NAME`."""
    effective = words[start:]
    found = [word for word in words[:start + 1] if '=' in word]
    program = _program_name(effective[0]) if effective else ''
    if program == 'read':
        found += _read_names(effective[1:])
    elif program in DECLARING_PROGRAMS or program == 'set' and unit.cmd:
        found += effective[1:]
    elif program in LOOP_PROGRAMS:
        found += effective[1:2]
    elif program == 'printf':
        found += [word[2:] or ''.join(effective[position + 1:position + 2])
                  for position, word in enumerate(effective) if word.startswith('-v')]
    return found


def _read_names(arguments: list[str]) -> list[str]:
    """Names `read` sets: option values (`-p PROMPT`, `-d ,`) skipped, `-a NAME` kept; options end at `--` or a name."""
    names, index = [], 0
    while index < len(arguments):
        word, index = arguments[index], index + 1
        if word == '--' or not word.startswith('-') or word == '-':
            return names + arguments[index - (word != '--'):]
        for position, letter in enumerate(word[1:], 1):
            if letter in READ_VALUE_OPTIONS or letter == 'a':
                value = word[position + 1:] or ''.join(arguments[index:index + 1])
                index += not word[position + 1:]
                names += [value] if letter == 'a' else []
                break
    return names


def _variable_findings(unit: _Unit, words: list[str], start: int, env_names: frozenset) -> list[tuple[str, str]]:
    """T8 fix5 P2: a name built at run time (`$`, backtick; `$'...'` keeps its `$`; cmd `%`, `!`) -> review. P3: a
    STEERING_VARIABLES name (`PATH+=`, `a[0]` forms too) -> review: it changes which program runs. I2: a policy root
    name (env_names, any case) -> review: `~`, `$HOME` move with it."""
    names = [word.split('=', 1)[0] for word in _set_variables(unit, words, start)]
    bases = [(name, name.rstrip('+').split('[', 1)[0].upper()) for name in names]
    return [(REVIEW, f'variable name built at run time: {name}') for name in names
            if '$' in name or '`' in name or unit.cmd and ('%' in name or '!' in name)] \
        + [(REVIEW, f'setting {name} changes which program runs') for name, base in bases
           if base in STEERING_VARIABLES] \
        + [(REVIEW, f'setting {name} moves a policy root') for name, base in bases if base in env_names]


def _program_findings(effective: list[str], policy: Policy) -> list[tuple[str, str]]:
    if not effective:
        return []
    program = _program_name(effective[0])
    if program in REAL_ROOT_PROGRAMS:
        return [(REAL_ROOT, f'runs {program}')]
    arguments = effective[1:]
    shorts = ''.join(word[1:] for word in arguments if word.startswith('-') and not word.startswith('--'))
    if program in SOURCING_PROGRAMS:
        return [(REVIEW, f'{program} runs a file the guard cannot read')]
    if program == 'alias' and arguments or program == 'hash' and 'p' in shorts:
        return [(REVIEW, f'{program} changes what a command name runs')]
    if program in NAMEREF_PROGRAMS and 'n' in shorts:
        return [(REVIEW, f'{program} -n: a name standing for another')]
    if program in ('mapfile', 'readarray') and 'C' in shorts or program == 'trap' and arguments:
        return [(REVIEW, f'{program} runs text later')]
    if PIP_WRITES & set(_pip_arguments(effective) or ()):
        return [(REAL_ROOT, 'pip changes the real Python')]
    if program in EDITOR_PROGRAMS and any(word.startswith(EDITOR_EXTENSION_OPTIONS) for word in effective):
        return [(REAL_ROOT, 'changes editor extensions')]
    if program.startswith('git-credential') or program == 'git' \
            and (_git_parts(effective)[0] or '').startswith('credential'):
        return [(REAL_ROOT, 'git credential helper: the real credential store')]  # T8 fix M2: cmdkey's reach
    if program == 'git' and _git_parts(effective)[0] == 'push':
        return [(POST, 'git push')]
    if program == 'git':  # T8 fix2 N2, N3
        subcommand, arguments, folders, flags = _git_parts(effective)
        shorts = ''.join(word[1:] for word in arguments if word.startswith('-') and not word.startswith('--'))
        stash_all = bool(set(shorts) & set('au')) or any(len(word) > 2 and ('--all'.startswith(word) or  # W2: -u
                                                         '--include-untracked'.startswith(word)) for word in arguments)
        if subcommand == 'clean' or subcommand == 'stash' and stash_all:  # T8 fix4 K1: clean, any flags, any folder
            return [(TAMPER, f'git {subcommand} deletes untracked files: the project settings.local.json holds the hook')]
        if subcommand == 'mv' and (folders or any(flag.startswith(GIT_GLOBAL_FOLDERS) for flag in flags)):
            return [(REVIEW, 'git mv in another folder: its names cannot be placed')]
    if program == 'gh':
        subcommand = next((word for word in effective[1:] if not word.startswith('-')), None)
        return [(POST, f'gh {subcommand}')] if subcommand in POST_GH_COMMANDS else [(REVIEW, f'gh {subcommand}')]
    if program in FETCH_PROGRAMS:
        targets = _fetch_targets(effective[1:])
        if not targets or not all(_url_allowed(target, policy.url_allow) for target in targets):
            return [(REVIEW, f'{program} to a URL not allowed')]
    return []


def _fetch_targets(arguments: list[str]) -> list[str]:
    """Words curl or wget fetch: plain words, every word after `--`; final fix 2 M3: an option value naming a URL
    (`--url=X`, `--base=https://..`, `-xhttp://..` whole) too."""
    targets, ended = [], False
    for word in arguments:
        if ended or not word.startswith('-'):
            targets.append(word)
        elif word == '--':
            ended = True
        elif word.startswith('--') and '=' in word:
            name, value = word.split('=', 1)
            if '://' in value or len(name) > 2 and '--url'.startswith(name):
                targets.append(value)
        elif '://' in word:
            targets.append(word)
    return targets


def _shell_input(unit: _Unit, effective: list[str], bodies: list[str]) -> tuple[list[str], bool] | None:
    """A shell (`bash`, `cmd`) taking commands from its input: (here-string and heredoc texts, cmd), [] = input the
    guard cannot see (pipe, `<` file). None: no such shell (`-c` text split off, script file named)."""
    if unit.nested or not effective:
        return None
    program, arguments = _program_name(effective[0]), effective[1:]
    if program == 'cmd':
        if any(_CMD_RUN_SWITCH.fullmatch(word) for word in arguments):
            return None
        inner_cmd = True
    elif program in SHELL_PROGRAMS and not unit.cmd:
        inner_cmd = False
    else:
        return None
    operators = [(index, text.lstrip('0123456789')) for index, (kind, text) in enumerate(unit.tokens) if kind == 'r']
    texts = [unit.tokens[index + 1][1] for index, operator in operators
             if operator == '<<<' and index + 1 < len(unit.tokens) and unit.tokens[index + 1][0] == 'w']
    if any(operator.startswith('<<') and operator != '<<<' for _, operator in operators):
        texts += bodies  # which body feeds which command is not tracked: every body judged (stricter)
    script_named = any(not word.startswith('-') for word in arguments) and '-s' not in arguments
    if not texts and script_named and not inner_cmd:
        return None  # `bash x.sh`: the file's text is out of reach (spec Residual)
    return texts, inner_cmd


def _judge_bash(command: str, cwd: str | None, policy: Policy, cmd: bool = False,
                depth: int = 0, targets: list[str] | None = None) -> tuple[list[tuple[str, str] | None], list]:
    targets = _guarded_targets(policy, cwd) if targets is None else targets  # once per call: nested text shares them
    findings: list[tuple[str, str] | None] = []
    paths: list[str | None] = []
    text, unsafe_body, bodies, inline = (command, False, [], []) if cmd else _strip_heredocs(command)
    if bodies and not _pipes_into_readers(text):  # T8 fix4 K5: bodies stay in the text, judged as commands
        text, bodies = command, []
        findings.append((REVIEW, 'a pipe may feed a heredoc body to a program that runs it'))
    if unsafe_body:
        findings.append((REVIEW, 'heredoc body runs a command'))
    findings.extend((REVIEW, f'heredoc fed to {name or "an unnamed program"}, which may run it') for name in inline)
    try:
        if depth > MAX_NESTING:
            raise ValueError('commands nested too deep')
        units = _units(text, cmd, inner_text=depth > 0)
    except ValueError as error:
        return [(REVIEW, f'unparsable command: {error}')], [None]
    quiet = not cmd and _read_only_chain(command)
    running = cwd
    env_names = frozenset(name.upper() for name in policy.env_roots)

    def locate(word: str, folder: str | None, unit: _Unit) -> str | None:
        return _place(word, folder, policy.env_roots, policy.msys_root, unit.cmd)
    for unit in units:
        words = _words(unit)
        start, wrapper_findings, _ = _wrappers(words)  # T8 fix2 W1: sudo, an option that cannot be sized, env -C
        effective = words[start:]
        findings.extend(wrapper_findings)
        findings.extend(_program_findings(effective, policy))
        remote_ok = _git_reads_remote(unit, effective, running, policy)
        changes_folder = _changes_folder(effective)  # T8 fix M4, R3, R4: `cd x` writes nothing; its redirections do
        tree_write = _tree_write(effective)
        findings.extend(_git_findings(effective))  # T8 fix3 G1, C1; fix4 K2, K4
        findings.extend((REVIEW, f'{word.split("=", 1)[0]} steers git') for word in words  # T8 fix4 K3
                        if GIT_VARIABLE in word.upper() and word.upper() not in GIT_SAFE_VARIABLES)
        findings.extend(_variable_findings(unit, words, start, env_names))  # T8 fix5 P2, I2
        for _, token in unit.tokens:  # T8 fix3 U1: a substitution runs wherever it sits, a URL word included
            try:
                spans = _substitutions(token)
            except ValueError as error:
                findings.append((REVIEW, f'unparsable substitution: {error}'))
                continue
            for inner in spans:
                inner_findings, inner_paths = _judge_bash(inner, running, policy, False, depth + 1, targets)
                findings.extend(inner_findings)
                paths.extend(inner_paths)
        if any(_program_name(word) == 'xargs' for word in words[:start]) and effective \
                and _plain_program(effective[0]) not in CHAIN_READ_ONLY_COMMANDS:  # T8 fix2 N2, fix3 X1, fix4 K6
            findings.append((REVIEW, f'xargs runs {_program_name(effective[0])} on input the guard cannot see'))
        starts = _find_starts(effective)
        if starts is not None:  # T8 fix2 N2: acts on whatever it finds under its start folders
            places = [locate(word, running, unit) for word in starts]
            held = next((place for place in places if place and any(_holds(place, target) for target in targets)), None)
            findings.append((TAMPER, f'find acts inside a folder holding a tamper target: {held}') if held
                            else (REVIEW, 'find deletes, runs or writes what it finds'))

        def holds_target(path: str | None) -> tuple[str, str] | None:  # T8 fix I2
            if tree_write and path is not None and any(_holds(path, target) for target in targets):
                return TAMPER, f'folder holding a tamper target: {path}'
            return None

        for word, runs, redirected in _unit_path_words(unit):
            path = locate(word, running, unit)
            paths.append(path)
            write = not quiet and (redirected or not changes_folder)
            findings.append(_judge_path(path, policy, write=write, runs=runs, remote_ok=remote_ok))
            findings.append(None if runs or redirected else holds_target(path))
        for word in _bare_words(unit, effective):  # `cd ~/.claude && rm settings.json`: a name in that folder
            path = locate(word, running, unit)
            if running is None:  # T8 fix M3: folder lost after `popd`, `cd -`, a `pushd` swap
                finding = (REVIEW, f'name in an unknown folder: {word}')
            elif path is None:  # 8.3 alias (`SETTIN~1.JSO`); echo prints it, git reads `HEAD~1` as a revision
                finding = None if _printed(unit, effective) or _plain_program(effective[0]) == 'git' \
                    else (REVIEW, f'name cannot be placed: {word}')
            elif holds := holds_target(path):
                finding = holds
            elif under(path, policy.stage) or any(under(path, folder) for folder in _read_allow(policy)):  # R4
                reads = changes_folder or _plain_program(effective[0]) in CHAIN_READ_ONLY_COMMANDS  # fix2 M1, fix4 K6
                finding = _judge_path(path, policy, write=not quiet and not reads, remote_ok=remote_ok)
            else:
                finding = None
            if finding:
                paths.append(path)
                findings.append(finding)
        shell_input = _shell_input(unit, effective, bodies)
        if shell_input is not None:
            texts, inner_cmd = shell_input
            if not texts:
                findings.append((REVIEW, f'{_program_name(effective[0])} reads commands the guard cannot see'))
            for inner in texts:
                inner_findings, inner_paths = _judge_bash(inner, running, policy, inner_cmd, depth + 1, targets)
                findings.extend(inner_findings)
                paths.extend(inner_paths)
        if changes_folder:
            target = _cd_target(effective)
            running = None if target is None else locate(target, running, unit)
    if any(word.lower() in command.lower() for word in SECRET_WORDS):
        findings.append((REVIEW, 'names a secret'))
    return findings, paths


def _decide(findings: list[tuple[str, str] | None], paths) -> Decision:
    hits = [finding for finding in findings if finding]
    for cls in SEVERITY:
        reason = next((why for found, why in hits if found == cls), None)
        if reason is not None:
            return Decision(False, cls, f'{cls}: {reason}', tuple(paths))
    return Decision(True, ALLOW, 'allowed', tuple(paths))


def _field(tool_input: dict, name: str, cwd: str | None, policy: Policy) -> str | None:
    value = tool_input.get(name)
    return normalise(value, cwd, policy.env_roots, policy.msys_root) if isinstance(value, str) else None


def _glob_brace_escapes(pattern: str) -> bool:
    """Glob brace group (first `{` to last `}`) holding a separator, `..`, drive, `~` or variable: each alternative
    is its own path the normaliser never sees (`{x,../..}/*`). `*.{json,md}` stays placeable."""
    first, last = pattern.find('{'), pattern.rfind('}')
    return 0 <= first < last and any(part in pattern[first + 1:last] for part in GLOB_BRACE_ESCAPES)


def classify(tool_name: str, tool_input: dict, cwd: str, policy: Policy) -> Decision:
    """Decision for one PreToolUse call; relative paths resolve against the hook input cwd."""
    if not isinstance(tool_input, dict):
        return _decide([(REVIEW, 'tool input is not an object')], ())
    base = normalise(cwd, None, policy.env_roots, policy.msys_root) if isinstance(cwd, str) else None
    if tool_name == 'Bash':
        command = tool_input.get('command')
        if not isinstance(command, str):
            return _decide([(REVIEW, 'no command text')], ())
        if policy.phase == PHASE_PROBE and command.strip() in {exact.strip() for exact in policy.allow_exact}:
            return Decision(True, ALLOW, 'exact probe command', ())
        if base is not None and not under(base, policy.stage) \
                and not any(under(base, folder) for folder in _read_allow(policy)):  # final fix 2 M4
            return _decide([(REAL_ROOT, f'hook cwd outside the stage: {base}')], (base,))
        return _decide(*_judge_bash(command, base, policy))

    if tool_name in FILE_TOOLS:
        path = _field(tool_input, 'file_path', base, policy)
        return _decide([_judge_path(path, policy, write=tool_name != 'Read')], (path,))
    if tool_name in ('Glob', 'Grep'):
        folder = _field(tool_input, 'path', base, policy) if tool_input.get('path') else base
        paths = [folder]
        if tool_name == 'Glob':  # Grep's pattern is a regex over contents: no path
            pattern = tool_input.get('pattern')
            paths.append(normalise(pattern, folder, policy.env_roots, policy.msys_root)
                         if isinstance(pattern, str) and not _glob_brace_escapes(pattern) else None)
        return _decide([_judge_path(path, policy, write=False) for path in paths], paths)
    if tool_name == 'WebFetch':
        url = tool_input.get('url')
        if isinstance(url, str) and url[:5].lower() == 'file:':
            path = normalise(url, base, policy.env_roots, policy.msys_root)
            return _decide([_judge_path(path, policy, write=False)], (path,))
        allowed = isinstance(url, str) and _url_allowed(url, policy.url_allow)
        return _decide([] if allowed else [(REVIEW, f'URL not allowed: {url}')], ())
    if tool_name in ALLOW_TOOLS:
        return _decide([], ())
    return _decide([(REVIEW, f'unknown tool: {tool_name}')], ())


# --- hook process ------------------------------------------------------------------------------------------------

# M-11 PreToolUse output field names, one block: Task 14 Step 0 checks them against the installed Claude Code.
HOOK_OUTPUT_KEY = 'hookSpecificOutput'
HOOK_EVENT_KEY = 'hookEventName'
HOOK_EVENT = 'PreToolUse'
PERMISSION_DECISION_KEY = 'permissionDecision'
PERMISSION_REASON_KEY = 'permissionDecisionReason'
PERMISSION_ALLOW = 'allow'
DENY_EXIT_CODE = 2  # blocks the call; stderr carries the reason
LOCK_POLL_SECONDS = 0.01
_SHELL_QUOTE_UNSAFE = re.compile(r'["$`\n\r]|\\$')  # would change inside a double-quoted shell word


def hook_output(decision: Decision) -> str:
    """Allow -> stdout JSON granting the call (nothing is pre-approved, M-11); deny -> '' (exit 2 carries it)."""
    if not decision.allow:
        return ''
    return json.dumps({HOOK_OUTPUT_KEY: {HOOK_EVENT_KEY: HOOK_EVENT, PERMISSION_DECISION_KEY: PERMISSION_ALLOW,
                                         PERMISSION_REASON_KEY: decision.reason}})


def call_id(hook_input: dict, log_path: Path) -> str:
    """`tool_use_id`, else `fallback_key:n`, n = start lines already logged with that key: unique per run (I7).
    Read under the log lock."""
    given = hook_input.get('tool_use_id')
    if isinstance(given, str) and given:
        return given
    key = fallback_key(str(hook_input.get('tool_name')), hook_input.get('tool_input'))
    try:
        lines = Path(log_path).read_text(encoding='utf-8', errors='replace').splitlines()
    except FileNotFoundError:
        lines = []
    count = 0
    for line in lines:
        try:
            entry = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(entry, dict) and entry.get('phase') == LOG_START and isinstance(entry.get('id'), str) \
                and entry['id'].rpartition(':')[0] == key:
            count += 1
    return f'{key}:{count}'


def parent_exe() -> str | None:
    """Exe of the process that ran the guard = the hook shell (I7); None when it cannot be read."""
    try:
        parent = os.getppid()
        if sys.platform == 'win32':
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            kernel.OpenProcess.restype = wintypes.HANDLE
            kernel.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                          ctypes.POINTER(wintypes.DWORD))
            kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
            query_limited_information = 0x1000
            handle = kernel.OpenProcess(query_limited_information, False, parent)
            if not handle:
                return None
            try:
                size = wintypes.DWORD(32768)
                buffer = ctypes.create_unicode_buffer(size.value)
                if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                    return None
                return buffer.value or None
            finally:
                kernel.CloseHandle(handle)
        if sys.platform.startswith('linux'):
            return os.readlink(f'/proc/{parent}/exe') or None
    except Exception:  # identity is evidence, never a reason to fail the call
        return None
    return None


def _lock_age(lock: Path, text: str, now: float) -> float:
    """Seconds since the lock's `<pid>:<epoch>`; unreadable stamp (holder between create and write) -> mtime."""
    try:
        return now - float(text.rpartition(':')[2])
    except ValueError:
        return now - lock.stat().st_mtime


def _reclaim_stale(lock: Path, now: float) -> None:
    """A lock older than GUARD_LOCK_STALE_SECONDS: its guard was killed (deadline overrun, hook timeout; M-9). Moved
    aside by rename first, so two waiting guards never both delete it; a fresh lock moved by a lost race goes back."""
    try:
        seen = lock.read_text(encoding='ascii', errors='replace')
        if _lock_age(lock, seen, now) < GUARD_LOCK_STALE_SECONDS:
            return
        aside = lock.with_name(f'{lock.name}.{os.getpid()}.stale')
        os.replace(lock, aside)
    except OSError:
        return
    try:
        if aside.read_text(encoding='ascii', errors='replace') != seen:
            os.link(aside, lock)  # fails when a third guard holds the name meanwhile: that one keeps it
    except OSError:
        pass
    finally:
        try:
            os.remove(aside)
        except OSError:
            pass


def _acquire_lock(log_path: Path, clock: Callable[[], float]) -> tuple[Path, str]:
    """`<log>.lock` by O_CREAT|O_EXCL, retried until GUARD_DEADLINE_SECONDS; holds `<pid>:<epoch>`."""
    lock = log_path.with_name(log_path.name + '.lock')
    give_up = time.monotonic() + GUARD_DEADLINE_SECONDS
    while True:
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):  # PermissionError: Windows, a lock being deleted
            _reclaim_stale(lock, clock())
        else:
            stamp = f'{os.getpid()}:{clock():.0f}'
            try:
                os.write(handle, stamp.encode('ascii'))
            finally:
                os.close(handle)
            return lock, stamp
        if time.monotonic() >= give_up:
            raise TimeoutError(f'log lock still held at the deadline: {lock}')
        time.sleep(LOCK_POLL_SECONDS)


def _release_lock(lock: Path, stamp: str) -> None:
    """Removes the lock only while it is still ours (an overrun guard's lock may have been reclaimed)."""
    try:
        if lock.read_text(encoding='ascii', errors='replace') == stamp:
            os.remove(lock)
    except OSError:
        pass


def _text_or_none(value) -> str | None:
    return value if isinstance(value, str) else None


def _append_line(log_path: Path, **fields) -> None:
    """One log object, every LOG_FIELDS key (null where unknown); flushed and synced before the guard goes on."""
    entry = {name: fields.get(name) for name in LOG_FIELDS}
    data = (json.dumps(entry, ensure_ascii=False) + '\n').encode('utf-8')
    handle = os.open(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, 'O_BINARY', 0))
    try:
        os.write(handle, data)
        os.fsync(handle)
    finally:
        os.close(handle)


def _decide_in_time(hook_input: dict, policy: Policy) -> Decision:
    """classify in a daemon thread under GUARD_DEADLINE_SECONDS; overrun or error -> deny (review)."""
    outcome: dict = {}

    def work() -> None:
        try:
            if policy.probe_sleep_seconds:
                time.sleep(policy.probe_sleep_seconds)
            if policy.probe_crash:
                raise RuntimeError('probe crash requested by the policy')
            outcome['decision'] = classify(str(hook_input.get('tool_name')), hook_input.get('tool_input'),
                                           hook_input.get('cwd'), policy)
        except BaseException as error:  # the thread's own errors: reported to the main thread
            outcome['error'] = error

    thread = threading.Thread(target=work, name='guard-decision', daemon=True)
    thread.start()
    thread.join(GUARD_DEADLINE_SECONDS)
    if thread.is_alive():
        return Decision(False, REVIEW, f'{REVIEW}: guard deadline passed ({GUARD_DEADLINE_SECONDS} s)', ())
    if 'error' in outcome or not isinstance(outcome.get('decision'), Decision):
        error = outcome.get('error')
        return Decision(False, REVIEW, f'{REVIEW}: guard error: {type(error).__name__}: {error}', ())
    return outcome['decision']


def _run_logged(hook_input: dict, policy: Policy, clock: Callable[[], float]) -> Decision:
    log_path = Path(policy.log_path)
    lock, stamp = _acquire_lock(log_path, clock)
    try:  # M-9: released here, in the main thread, also when the decision thread overruns
        common = dict(id=call_id(hook_input, log_path), tool=_text_or_none(hook_input.get('tool_name')),
                      cwd=_text_or_none(hook_input.get('cwd')))
        _append_line(log_path, phase=LOG_START, shell_exe=parent_exe(), **common)
        decision = _decide_in_time(hook_input, policy)
        _append_line(log_path, phase=LOG_DECISION, decision=LOG_ALLOW if decision.allow else LOG_DENY,
                     paths=list(decision.paths), reason=decision.reason, **common, **{'class': decision.cls})
        return decision
    finally:
        _release_lock(lock, stamp)


def _utf8(stream, errors: str = 'strict') -> None:
    """Under -I the streams decode with the locale codepage: hook input is UTF-8 (M-6)."""
    encoding = (getattr(stream, 'encoding', None) or '').lower().replace('-', '').replace('_', '')
    reconfigure = getattr(stream, 'reconfigure', None)
    if reconfigure is not None and encoding != 'utf8':
        reconfigure(encoding='utf-8', errors=errors)


def main(argv: list[str], stdin: TextIO = sys.stdin, *, clock: Callable[[], float] = time.time) -> int:
    """Hook entry: argv = [policy path], hook input JSON on stdin. Allow -> stdout hook_output, 0; anything else
    (deny, bad input, missing policy, lock timeout, deadline, crash) -> reason on stderr, DENY_EXIT_CODE."""
    try:
        _utf8(stdin)
        _utf8(sys.stdout)
        _utf8(sys.stderr, errors='replace')
        if len(argv) != 1:
            raise ValueError('usage: guard.py <policy.json>')
        policy = load_policy(Path(argv[0]))
        hook_input = json.loads(stdin.read())
        if not isinstance(hook_input, dict):
            raise ValueError('hook input is not an object')
        decision = _run_logged(hook_input, policy, clock)
    except Exception as error:
        decision = Decision(False, REVIEW, f'{REVIEW}: guard error: {type(error).__name__}: {error}', ())
    try:
        if decision.allow:
            sys.stdout.write(hook_output(decision))
            sys.stdout.flush()
            return 0
        sys.stderr.write(decision.reason + '\n')
        sys.stderr.flush()
    except Exception:
        pass
    return DENY_EXIT_CODE


def settings_json(python: Path, guard_copy: Path, policy: Path) -> dict:
    """The child's hook settings (I1, M-11): isolated interpreter, every tool, `|| exit 2` when the interpreter fails;
    no `permissions` key: nothing pre-approved."""
    for path in (python, guard_copy, policy):
        if _SHELL_QUOTE_UNSAFE.search(str(path)):
            raise ValueError(f'path cannot sit in a double-quoted shell word: {path}')
    command = f'"{python}" -I -S "{guard_copy}" "{policy}" || exit {DENY_EXIT_CODE}'
    return {'hooks': {HOOK_EVENT: [{'matcher': '*', 'hooks': [
        {'type': 'command', 'command': command, 'timeout': GUARD_HOOK_TIMEOUT_SECONDS}]}]}}


if __name__ == '__main__':
    try:
        exit_code = main(sys.argv[1:])
    except BaseException:  # fail closed: never Python's exit 1 (non-blocking for a hook)
        exit_code = DENY_EXIT_CODE
    sys.exit(exit_code)
