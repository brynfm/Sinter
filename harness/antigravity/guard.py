"""CIDE's command guard for Antigravity: a PreToolUse hook on run_command (stdlib only, Python 3.10+).
Reads the hook payload on stdin. Objection -> prints {"decision": "deny", "reason": ...}; otherwise nothing (never
"allow": that could skip Antigravity's own approval prompt). Always exits 0. POSIX shell only; Windows allows all.
Rules: G1 python with no program (its prompt prints errors without end on a console-less call), G5 recursive search
of a whole drive or home folder. Ported from mods/guard/hooks/rules.ts and drivesearch.ts; the mod is unchanged.
G7 sessions.py: only the inbox verbs (inbox, send --external, external with no argument beyond flags); G8 no change
to the Claude session-identity env (CLAUDE_CODE_SESSION_ID, CLAUDE_PID) by assignment, export, unset or env.
Allow on doubt: anything unparsed, unknown or unreadable (variables, scripts' own walks, heredoc bodies) passes."""
import json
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
SESSION_ENV = 'CLAUDE_CODE_SESSION_ID|CLAUDE_PID'
ENV_ASSIGNMENT = re.compile(rf'^({SESSION_ENV})=')
ENV_NAMING = re.compile(rf'^(?:-u|--unset=)?({SESSION_ENV})(?:=.*)?$')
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


def python_refusal(argv, stdin):
    """G1: an interpreter started with no program opens a prompt the call cannot answer."""
    name = posixpath.basename(argv[0])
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
    if not changes:
        return None
    return ('guard G8: CLAUDE_CODE_SESSION_ID and CLAUDE_PID name a Claude Code session; this harness never sets, '
            'exports or unsets them. Name yourself with the --external flag of the inbox verbs.')


def sessions_refusal(argv):
    """G7: this harness runs only the inbox verbs of sessions.py: inbox; send with --external; external listing.
    The script is the first word ending in sessions.py, whatever precedes it (env assignments, env, python flags,
    sudo, xargs...); the verb is the next word that is not a flag. A word that is no verb (`tests/x.py`, `$VERB`)
    is doubt: allowed. No word after it: refused only when the script is run (first word, or after python)."""
    script = next((index for index, arg in enumerate(argv) if posixpath.basename(arg) == SESSIONS_SCRIPT), None)
    if script is None:
        return None
    args = argv[script + 1:]
    verb_at = next((index for index, arg in enumerate(args) if not arg.startswith('-')), None)
    if verb_at is None:
        runs = script == 0 or bool(PYTHON_NAME.match(posixpath.basename(argv[script - 1])))
        if args or not runs:
            return None
    else:
        verb, rest = args[verb_at], args[verb_at + 1:]
        if not VERB_WORD.match(verb) or verb == 'inbox':
            return None
        if verb == 'send' and any(arg == '--external' or arg.startswith('--external=') for arg in rest):
            return None
        if verb == 'external' and all(arg.startswith('-') for arg in rest):
            return None
    return ('guard G7: from this harness sessions.py runs only `inbox --external NAME`, `send --external NAME '
            '--to SESSION --text-file FILE` and `external` (the list). Anything else belongs to a Claude Code '
            'session or the user.')


def _program_after(argv, flag):
    """The first word after argv[flag] that is no option: `bash -c -x "..."` runs the program behind -x."""
    return next((arg for arg in argv[flag + 1:] if not arg.startswith('-')), None)


def _shell_programs(argv):
    """The program texts a shell runner in argv is given: the word after its -c flag (options may sit between),
    what eval gets, the string of `env -S`."""
    for index, arg in enumerate(argv):
        name = posixpath.basename(arg)
        if name == 'eval':
            yield ' '.join(argv[index + 1:])
        elif name in SHELL_RUNNERS:
            for flag in range(index + 1, len(argv) - 1):
                if SHELL_COMMAND_FLAG.match(argv[flag]):
                    program = _program_after(argv, flag)
                    if program is not None:
                        yield program
                    break
        elif name == 'env':
            for flag in range(index + 1, len(argv)):
                word = argv[flag]
                if word == '-S' and flag + 1 < len(argv):
                    yield argv[flag + 1]
                elif word.startswith('--split-string='):
                    yield word.split('=', 1)[1]
                elif word.startswith('-S') and not word.startswith('--'):
                    yield word[2:]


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


def session_refusal(argv, depth=0):
    """G7 and G8 on one command; a shell runner's program (`bash -c "..."`, `eval ...`) is one more command line,
    parsed again (twice deep at most). Any other quoted text is a message, never a command."""
    text = env_refusal(argv) or sessions_refusal(argv)
    if text or depth >= 2:
        return text
    for program in _shell_programs(argv):
        for inner, _ in segments(program) or []:
            text = inner and session_refusal(inner, depth + 1)
            if text:
                return text
    return None


def judge(payload, home):
    """Deny text for the payload's command, or None. home = posix string."""
    found = command_of(payload)
    if found is None:
        return None
    command, cwd = found
    parsed = segments(command)
    if parsed is None:
        return None
    previous = []
    for argv, stdin in parsed:
        if not argv:
            continue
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
    if platform == 'win32':
        return ''
    try:
        payload = json.loads(stdin_text)
    except ValueError:
        return ''
    text = judge(payload, home.as_posix())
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
