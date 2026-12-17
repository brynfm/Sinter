"""POSIX command text -> simple commands, for guard.py (j524: split from it). Bash's reading first: guard_reader.py's
read_bash (the text pass), then shlex (LinearShellLexer), per level.
guard.py loads this file by path after guard_claudefiles.py, guard_lexer.py and guard_reader.py and re-exports its
public names; their helpers come from sys.modules, where guard.py put them (never the cwd)."""
import re

from guard_claudefiles import bash_for_shlex
import guard_lexer
import guard_reader
from guard_reader import (  # noqa: F401 (_CALLS: the tests read it here)
    _CALLS, KEYWORDS_BEFORE_COMMAND, NEWLINE_MARK, PAREN_CLOSE, PAREN_OPEN, SUB_MARK)

SEPARATORS = {';', '&&', '||', '|', '|&', '&', '(', ')', ';;'}
PIPES = {'|', '|&'}
CONTINUED = PIPES | {'&&', '||'}  # a newline after one goes on with the command
# FR-M1: `name=(` (`name[i]+=(` too) opens an array: its lines are words, never commands
ARRAY_ASSIGNMENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*(?:\[[^\]]*\])?\+?=\Z')
WORD_LIST_OPENERS = ('for', 'select')  # `for NAME in` + newline: bash reads no command before `do`
REDIRECTS = {'<', '>', '>>', '>&', '&>', '&>>', '<&', '>|', '<>', '<<', '<<<'}
STDIN_REDIRECTS = {'<', '<<', '<<<'}
# A fd number glued to a redirect (`2>`, `1>>`) and starting a word: dropped before shlex, which splits it off and
# loses the adjacency; a spaced digit (`-maxdepth 2 > x`) is an argument and stays.
FD_BEFORE_REDIRECT = re.compile(r'(?<![^\s;&|()])\d+(?=[<>])')
SUB_MARKS = re.compile(SUB_MARK + r'\d+\.\d+' + SUB_MARK)
# J-M2: never forged
SUBSTITUTED = '$(...)'  # a substitution's place in argv: its output is unknown; the command it runs is judged apart
SCOPE_OPEN = (None, 'open')  # segments(scopes=True): a subshell's commands start here (substitution, group, pipe)
SCOPE_CLOSE = (None, 'close')  # ... and end here: the folder before SCOPE_OPEN holds again
MAX_BODY_DEPTH = 3  # texts read anew (body substitutions, backtick spans) inside such texts judged this deep; deeper:
# allowed on doubt. `$(...)` levels are read in the one pass: no limit.
# R2-M1 (aa6ff618's reading): an unquoted `for`/`select` (a quoted or escaped one is no keyword) with `in` ending its
# line
_WORD_LIST_LINE = re.compile(r'(?:^|[ \t;&|])(?:for|select)[ \t]+[A-Za-z_][A-Za-z0-9_]*[ \t]+in[ \t]+'
                             + NEWLINE_MARK)
_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\Z')  # a `for`/`select` NAME bash takes (C1)
# J-M4, I2: a runner with no program of its own reads one from stdin (name: lower case, `.exe` dropped)
FED_SHELLS = frozenset({'sh', 'bash', 'zsh', 'dash', 'ksh', 'su', 'pwsh', 'powershell'})
POWERSHELLS = frozenset({'pwsh', 'powershell'})
# RR-M4: a command word that runs a later word as the program (its stdin passed on)
# (their options and operands skipped: the first shell name after one is the runner; R2-M1)
WRAPPERS = frozenset({'env', 'sudo', 'doas', 'exec', 'nohup', 'nice', 'timeout', 'stdbuf', 'setsid', 'winpty',
                      'command', 'builtin', 'ionice', 'taskset', 'flock', 'chroot', 'unshare', 'nsenter', 'strace',
                      'chronic'})
SHELL_VALUE_OPTIONS = frozenset({'-o', '+o', '-O', '+O', '--rcfile', '--init-file'})  # a POSIX shell's: value next
PASSES_STDIN = frozenset({'tee', 'cat'})  # RR-M3: with no file operand, stdin goes on down the pipe
_COMMAND_FLAG = re.compile(r'^(-[a-zA-Z]*c[a-zA-Z]*|--command)$')
_POWERSHELL_PROGRAMS = ('command', 'file', 'encodedcommand')  # a pwsh flag naming a prefix of one: a program given
COMPOUND_OPENERS = frozenset({'{', 'if', 'while', 'until', 'for', 'select', 'case'})  # I2: its redirect feeds its body
COMPOUND_CLOSERS = frozenset({'}', 'fi', 'done', 'esac'})
PREFIXES = frozenset({'command', 'builtin'})  # M2: run the command after them (`command cd`)
PREFIX_OPTIONS = frozenset({'-p', '--'})  # I3, M2: after `time`, `command`, `builtin`


def _lexer(text):
    """guard_lexer.LinearShellLexer on text as shlex reads it (a fd number glued to a redirect dropped), words split on
    blanks. Looked up at call time: a guard_lexer.py lacking it loads, and guard.py denies naming that part (FR-M5)."""
    lexer = guard_lexer.LinearShellLexer(FD_BEFORE_REDIRECT.sub('', bash_for_shlex(text)), posix=True,
                                         punctuation_chars=True)
    lexer.whitespace_split = True
    return lexer


def read_bash(command, j590=False):
    """guard_reader.read_bash, looked up at call time: a guard_reader.py lacking it loads, and guard.py denies naming
    that part (FR-M5)."""
    return guard_reader.read_bash(command, j590)


def _prefixes_dropped(argv):
    """M2, RR-M1: `command`/`builtin` (builtins: quoted or escaped alike) and their `-p`/`--` dropped, each level, when
    a command follows (`command -v x` runs none)."""
    while argv and argv[0] in PREFIXES:
        at = 1
        while at < len(argv) and argv[at] in PREFIX_OPTIONS:
            at += 1
        if at == len(argv) or argv[at].startswith('-'):
            return argv
        argv = argv[at:]
    return argv


def _word_list_open(argv, pipeline, unquoted):
    """`for NAME in` with no word yet: a newline there ends no command (bash reads none before `do`, FR-M1); unquoted:
    the level's text holds that keyword unquoted (R2-M1; j590: this command's first three words are, NAME a name)."""
    return unquoted and not pipeline and len(argv) == 3 and argv[0] in WORD_LIST_OPENERS and argv[2] == 'in'


def _shell_name(word):
    """A command word's program name: lower case, folder and `.exe` dropped."""
    name = re.split(r'[\\/]', word)[-1].lower()
    return name[:-4] if name.endswith('.exe') else name


def _stdin_runner(argv):
    """J-M4: 'bash' or 'pwsh' for a runner that reads its program from stdin, else None. RR-M4: the runner is the
    command word, or a word after a wrapper (`env`, `sudo`, `exec`...); a POSIX shell given a script operand and no
    `-s` reads none (stdin is the script's). RR-M2: pwsh's -Command/-File `-` reads the program from stdin."""
    names = [_shell_name(word) for word in argv]
    if names[0] in WRAPPERS:
        at = next((index for index, name in enumerate(names) if name in FED_SHELLS), None)
    else:
        at = 0 if names[0] in FED_SHELLS else None
    if at is None:
        return None
    rest = iter(argv[at + 1:])
    if names[at] in POWERSHELLS:
        for arg in rest:
            stem = arg.lower()[1:] if arg.startswith('-') else ''
            if stem and any(full.startswith(stem) for full in _POWERSHELL_PROGRAMS):
                return 'pwsh' if next(rest, None) == '-' else None
        return 'pwsh'
    from_stdin = False  # `-s`: the operands are arguments, the program comes from stdin
    for arg in rest:
        if _COMMAND_FLAG.match(arg):
            return None
        if names[at] == 'su':  # its operand is a user, not a script
            continue
        if arg in ('-', '--'):
            return 'bash' if from_stdin or next(rest, None) is None else None
        if arg in SHELL_VALUE_OPTIONS:
            next(rest, None)
        elif arg[:1] in ('-', '+'):
            from_stdin = from_stdin or (arg[:2] != '--' and arg[0] == '-' and 's' in arg)
        else:
            return 'bash' if from_stdin else None
    return 'bash'


def _passes_stdin(argv):
    """RR-M3: `tee` (any), `cat` with no file operand: what is piped in goes on down the pipe."""
    name = _shell_name(argv[0]) if argv else None
    return name in PASSES_STDIN and (name == 'tee' or all(arg.startswith('-') for arg in argv[1:]))


def _distinct(runners):
    """R2-I1: runner kinds once each ('bash', 'pwsh': at most two), so a function calling another twice per level
    keeps a list of two at most and the resolver's work stays linear in the text (no budget check needed in it)."""
    return list(dict.fromkeys(runners))


def _function_head(argv, leading_plain):
    """j668: NAME when argv so far is an unquoted `function NAME`: a definition whose body follows."""
    return argv[1] if len(argv) == 2 and argv[0] == 'function' and leading_plain[:2] == [True, True] else None


def _fed_program(runner, feed):
    """J-M4: the command a stdin runner runs, fed `feed`: `bash -c feed` / `pwsh -Command feed`."""
    if runner == 'pwsh':
        return ['pwsh', '-Command', feed]
    return ['bash', '-c', ' ' + feed if feed.startswith('-') else feed]


def _commands(text, bodies, spans, reads=False, lastpipe=False, j590=False):
    """One level's text -> [(kind, value)] in the order bash runs them: 'command' (argv, stdin); 'span' a substitution's
    marker (its commands come before the pipeline holding it: the command piped in stays the one before); 'body' a
    command text an unquoted heredoc body runs (before its command). A substitution's word in argv -> SUBSTITUTED.
    reads: each `<`/`<>` file -> a 'command' (['cat', file], True) before its pipeline (J-C3: G10's words half sees it).
    None when shlex cannot read the first line; a later line it cannot read ends the list. ('scope', 'open'/'close')
    around what bash runs in a subshell (J-I1): a `( ... )` group, a pipeline of two or more commands, one run with `&`.
    lastpipe: a `|` pipeline's last command (not a group, not run with `&`) outside its scope, as `shopt -s lastpipe`
    runs it (j524 fix C). No command (FR-M1): a case pattern (the words before an unmatched `)` inside a case), the
    lines of `name=( ... )` (words of the assignment), a newline right after an unquoted `for NAME in`.
    j590 False: aa6ff618's reading, exactly. j590: an unquoted reserved word a command follows (`do`, `then`, `{`...)
    dropped (RR-M6), `time`'s `-p`/`--` too (I3), `command`/`builtin` before a command (M2); a stdin runner's program as
    `bash -c program` after it, fed by its heredoc or here-string, by its compound's (`{ bash; } <<E`, `done <<E`) or
    by the command piping into it (`cat <<E | bash`) (J-M4, I2), through `tee`, into a compound or a function called
    there (RR-M3); a runner = the command word, no script operand (RR-M4); a case opened in a group ends its patterns
    there (F-B5); a quoted `case`, `esac`, `for`, `in` no keyword (R3-M1, R3-M2, C1).
    j590 'j668': the j590 reading plus j668's function definitions: `NAME ()`, `function NAME`, `function NAME ()`, then
    any compound body (`{`, `(`, `if`, `while`, `until`, `for`, `select`, `case`; newlines before it), so a call feeds
    its stdin runners; a definition's own feed feeds them at once (judged there). A body follows only a definition's
    `()` or head, never a case pattern's `)` (T1 C1); a head + newline + no body ends that command (T1 C2)."""
    j668 = j590 == 'j668'
    lexer = _lexer(text)
    found = []
    pipeline = []  # this pipeline's commands, held until it ends
    piped = False  # a pipe in this pipeline: each of its commands runs in a subshell
    groups = 0  # open `( ... )` groups
    argv = []
    stdin = False
    previous = None  # the last token but newlines
    complete = None  # (len(found), groups) at the last newline that ended a command
    array = False  # inside `name=( ... )`: each token a word of the assignment (FR-M1)
    cases = 0  # open `case ... esac`: an unmatched `)` there ends a pattern (R2-M1)
    word_list_keyword = not j590 and bool(_WORD_LIST_LINE.search(text))
    case_floors = []  # j590: cases open when each open group opened: a `)` past them ends a pattern (F-B5)
    leading_plain = []  # j590: this command's first three words unquoted (R3-M1, R3-M2, C1)
    dropped = None  # j590: the last reserved word dropped at this command's start (RR-M6, I3)
    feed = None  # j590: this command's heredoc body or here-string (J-M4)
    piped_feed = None  # j590: the feed of the command piping into this one (I2)
    runners = []  # j590: stdin runners in open compounds, not fed yet (I2)
    compounds = []  # j590: (len(runners), the pipe's feed, function name) when each open compound opened (RR-M3)
    closed = None  # j590: such an entry when this command closes its compound (its feed feeds the runners)
    naming = None  # j590: the word before the last `(`, a function's name when `()` and `{` follow (RR-M3)
    functions = {}  # j590: a function's stdin runners, fed where it is called (RR-M3)
    defining = None  # j668: the function whose body the next compound opener starts (after `NAME ()`/`function NAME`)
    head_newline = False  # j668: a newline after `function NAME`: a body opener may follow, else the newline ends it

    def reset():
        nonlocal argv, stdin, feed, piped_feed, closed, dropped, leading_plain
        argv, stdin, feed, piped_feed, closed, dropped, leading_plain = [], False, None, None, None, None, []

    def flush():
        nonlocal argv
        if j590:
            argv = _prefixes_dropped(argv)
        if argv:
            pipeline.append(('command', (argv, stdin)))
        if j590:
            fed = []  # (runner, program text)
            if closed is not None:
                start, piped_in, name = closed
                if name is not None and not j668:  # a definition runs nothing: its runners wait for a call
                    functions[name], runners[start:] = _distinct(runners[start:]), []
                given = feed if feed is not None else piped_in
                if name is not None and j668:  # its own feed (`f() ( bash ) <<E`) feeds them at once: judged here
                    functions[name] = _distinct(runners[start:])
                    runners[start:] = runners[start:] if given is not None else []
                if given is not None:  # I2, RR-M3: the compound's runners read its feed or the pipe's
                    fed, runners[start:] = [(runner, given) for runner in _distinct(runners[start:])], []
            given = feed if feed is not None else piped_feed
            found_runners = ([_stdin_runner(argv)] if argv else []) + (functions.get(argv[0], []) if argv else [])
            for runner in _distinct(filter(None, found_runners)):
                if given is not None:
                    fed.append((runner, given))
                elif not stdin and compounds:
                    runners.append(runner)
            pipeline.extend(('command', (_fed_program(runner, text), True)) for runner, text in _distinct(fed))
        reset()

    def end_pipeline(background=False, grouped=False):  # grouped: a `( ... )` group is the pipeline's last command
        nonlocal piped
        flush()
        here = [pipeline.pop()] if lastpipe and piped and pipeline and not (background or grouped) else []
        subshell = (piped or background) and pipeline
        found.extend([('scope', 'open'), *pipeline, ('scope', 'close')] if subshell else pipeline)
        found.extend(here)
        pipeline.clear()
        piped = False

    def marked(token):
        if SUB_MARK not in token:
            return token
        found.extend(('span', marker) for marker in SUB_MARKS.findall(token))
        return SUB_MARKS.sub(SUBSTITUTED, token)

    try:
        for token in lexer:
            plain = not lexer.last_quoted
            if array and token not in SEPARATORS and token not in REDIRECTS and token != PAREN_OPEN:
                array = token != PAREN_CLOSE
                if token == PAREN_CLOSE:
                    flush()  # R2-M1: words after the array's `)` are a command bash runs
                elif token != NEWLINE_MARK:
                    argv.append(marked(token))
                    previous = token
                continue
            array = False  # an operator inside the array: bash's syntax error; read on as before
            body_name = None  # j668: this token opens the body of this function
            if j668 and token != NEWLINE_MARK:
                head = _function_head(argv, leading_plain)
                opener = plain and token in COMPOUND_OPENERS
                if head and opener:  # `function f {`, `function f` + newline + `if`: the head runs nothing
                    reset()
                    defining = head
                elif head_newline and token != PAREN_OPEN:  # no body: the newline ended `function f` (dash)
                    end_pipeline()
                    complete = len(found), groups
                head_newline = False
                body_name = defining if opener or token == PAREN_OPEN else None
                defining = None
            if j668 and token == NEWLINE_MARK and previous not in CONTINUED and _function_head(argv, leading_plain):
                head_newline = True  # `function f` + newline: the body may start on the next line
                continue
            if token == NEWLINE_MARK:
                listing = (len(leading_plain) == 3 and all(leading_plain) and bool(_NAME.match(argv[1]))) if j590 \
                    else word_list_keyword
                if previous not in CONTINUED and not _word_list_open(argv, pipeline, listing):
                    end_pipeline()
                    complete = len(found), groups
                continue
            if token == PAREN_OPEN and argv and ARRAY_ASSIGNMENT.match(argv[-1]):
                array = True
            elif token == PAREN_OPEN:
                head = _function_head(argv, leading_plain) if j668 else None  # `function f (`: `()` or a body
                naming = argv[0] if len(argv) == 1 else head
                carried = None if argv else piped_feed  # `cat <<E | (bash)` (RR-M3)
                end_pipeline(grouped=True)  # commands piped into the group: each in a subshell
                found.append(('scope', 'open'))
                groups += 1
                case_floors.append(cases)
                compounds.append((len(runners), carried, body_name or head))
            elif j590 and token == PAREN_CLOSE and cases > (case_floors[-1] if case_floors else 0):  # F-B5
                pipeline.clear()  # an unmatched `)` in a case ends a pattern: its words run nothing
                reset()
                piped = False
            elif token == PAREN_CLOSE and groups:
                end_pipeline()
                found.append(('scope', 'close'))
                groups -= 1
                case_floors.pop()
                closed = compounds.pop() if j590 and compounds else None  # `( bash ) <<E` (I2)
                naming = naming if previous == PAREN_OPEN else None
                defining = naming if j668 else None  # j668: `NAME ()`: its body comes next
            elif token in PIPES:
                carried = feed if feed is not None else piped_feed if _passes_stdin(argv) else None  # RR-M3
                flush()
                piped = stdin = True
                piped_feed = carried  # `cat <<E | bash` (I2)
            elif token == PAREN_CLOSE and cases:  # an unmatched `)` in a case ends a pattern: its words run nothing
                pipeline.clear()
                argv, stdin, piped = [], False, False
            elif token in SEPARATORS or token == PAREN_CLOSE:  # elsewhere a separator (R2-M1)
                end_pipeline(token == '&')
            elif token in REDIRECTS:
                if token in STDIN_REDIRECTS:
                    stdin = True
                target = next(lexer, None)  # the operator's target (a heredoc's: its marker)
                if token == '<<':
                    body_commands, body = bodies.pop(target, ((), None))
                    found.extend(('body', body_command) for body_command in body_commands)
                    feed = body if j590 and body is not None else feed
                elif target:
                    target = marked(target)  # a target's substitutions run too (`> "$(...)"`)
                    feed = target if j590 and token == '<<<' else feed
                    if reads and token in ('<', '<>'):  # J-C3: a file read in: G10's words see it (RR-M4: the
                        found.append(('command', (['cat', target], True)))  # word without its substitutions too)
            elif j590 and not argv and plain and (token in KEYWORDS_BEFORE_COMMAND or (
                    dropped == 'time' and token in PREFIX_OPTIONS)):  # RR-M6, I3: dropped
                name = body_name if j668 else naming if token == '{' and previous == PAREN_CLOSE else None  # RR-M3
                compounds.extend([(len(runners), piped_feed, name)] if token in COMPOUND_OPENERS else [])
                dropped = dropped if token in PREFIX_OPTIONS else token
                previous = token
                continue
            else:
                if not argv and not j590:  # a command's first word: `case` opens, `esac` closes
                    cases += (token == 'case') - (token == 'esac' and cases > 0)
                elif not argv and plain:  # j590: unquoted only (R3-M1); a compound opens or closes (I2)
                    cases += (token == 'case') - (token == 'esac' and cases > 0)
                    compounds.extend([(len(runners), piped_feed, body_name)] if token in COMPOUND_OPENERS else [])
                    closed = compounds.pop() if token in COMPOUND_CLOSERS and compounds else None
                if j590 and len(leading_plain) < 3:
                    leading_plain.append(plain)
                argv.append(marked(token))
            previous = token
    except ValueError:
        if complete is None:
            return None
        found, groups = found[:complete[0]], complete[1]
    else:
        end_pipeline()
    return found + [('scope', 'close')] * groups  # a group never closed: bash runs none of it; judged, kept apart


def plain_segments(command):
    """a349adda's segments(), token for token: one of readings() always (fix pass D), segments() for a text read_bash
    cannot read (J-M6). shlex on bash_for_shlex's text, no pre-pass; split on SEPARATORS only (a newline is no
    separator, no scope); judging stops at the first `<<` or `<<<`; None when shlex cannot read it."""
    lexer = _lexer(command)
    result = []
    argv = []
    stdin = False
    try:
        for token in lexer:
            if token in SEPARATORS:
                result.extend([(argv, stdin)] if argv else [])
                argv = []
                stdin = token in PIPES
            elif token in REDIRECTS:
                stdin = stdin or token in STDIN_REDIRECTS
                next(lexer, None)  # the operator's target (a heredoc's delimiter)
                if token in ('<<', '<<<'):
                    break
            else:
                argv.append(token)
    except ValueError:
        return None
    return result + ([(argv, stdin)] if argv else [])


def readings(command, j590=False, check=None):
    """Each reading of a bash text, judged in this order; a refusal in any stands. j590 False: aa6ff618's readings:
    a349adda's plain_segments first and always (fix pass D: a reading the reader gets wrong never allows what a349adda
    refused; FR-I1: judged first, so a rule raising on a reader-only word comes after a base refusal); then
    segments(command, scopes=True) and the lastpipe reading when a `|` pipeline makes it differ (`shopt -s lastpipe` may
    be set where the guard cannot see it). j590: the j590 reader's two only; guard.py judges them after aa6ff618's, so
    what those refuse stays refused (C1, C2). A reader reading that raises is dropped, never the plain one (FR-I1).
    Equal readings once; each parse linear. check(): called before each segments() (guard.py's budget, I1); what it
    raises reaches the caller."""
    found = []
    if not j590:
        plain = plain_segments(command)
        found = [] if plain is None else [plain]
    for lastpipe in (False, True) if '|' in command else (False,):
        if check is not None:
            check()
        try:
            reading = segments(command, scopes=True, lastpipe=lastpipe, j590=j590)
        except Exception:  # noqa: BLE001 -- a reader bug drops its reading; the plain one still judges
            continue
        if reading is not None and reading not in found:
            found.append(reading)
    return found


def segments(command, depth=0, scopes=False, lastpipe=False, j590=False):
    """[(argv, stdin)] per simple command, split on ; && || | & ( ) and unquoted newlines; plain_segments' reading when
    shlex cannot read the first line (J-M6). stdin = piped into (a pipe across a newline too), or `<`/`<<`/`<<<` in it.
    Redirect operators, their targets and a fd number glued to one (FD_BEFORE_REDIRECT) are dropped from argv. read_bash
    first: a heredoc body is text, never a command; the substitutions an unquoted delimiter's body runs come before its
    command (j524 FR-I1). Each substitution (`$(...)`, backticks, `<(...)`, quoted or not) is a command line of its own,
    judged before the pipeline holding it (j524); its word stays whole in its command, as SUBSTITUTED. `$(` levels nest
    without limit (no recursion); texts read anew (bodies, backtick spans) MAX_BODY_DEPTH deep. A line shlex cannot read
    (an unclosed quote) ends the parse: the lines before it, which bash runs, are returned. scopes: the commands of
    each substitution, body, `( ... )` group, pipeline of two or more and `&` between SCOPE_OPEN and SCOPE_CLOSE (bash
    runs them in a subshell: a cd there never reaches the commands after, J-I1); each file read in (`<`) as a command
    `cat <file>` (J-C3). lastpipe: _commands' lastpipe reading at every level. j590: the j590 reader (read_bash,
    _commands; 'j668': with j668's function definitions); False: aa6ff618's, exactly."""
    text, bodies, spans = read_bash(command, j590)
    found = _commands(text, bodies, spans, scopes, lastpipe, j590)
    if found is None:  # J-M6: the reader cannot read line 1: a349adda's parse judges it, never a free pass
        return plain_segments(command)
    result = []
    queue = [iter(found)]  # one per open `$(` level, innermost last
    while queue:
        entry = next(queue[-1], None)
        if entry is None:
            queue.pop()
            if scopes and queue:
                result.append(SCOPE_CLOSE)
            continue
        kind, value = entry
        if kind == 'command':
            result.append(value)
            continue
        if kind == 'scope':
            result.extend([SCOPE_OPEN if value == 'open' else SCOPE_CLOSE] if scopes else [])
            continue
        if kind == 'span':
            value, fresh = spans.pop(value, (None, False))  # pop: a marker written into the command counts once
            if value is None:
                continue
            if not fresh:
                result.extend([SCOPE_OPEN] if scopes else [])
                queue.append(iter(_commands(value, bodies, spans, scopes, lastpipe, j590) or ()))
                continue
        if depth < MAX_BODY_DEPTH:
            inner = segments(value, depth + 1, scopes, lastpipe, j590) or []
            result.extend([SCOPE_OPEN, *inner, SCOPE_CLOSE] if scopes else inner)
    return result
