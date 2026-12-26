"""Codex guard profile, part 2: path spellings and forms the main rules do not model. Stdlib only,
Python 3.10+. Loaded by path after guard_git and guard_codex_never, before guard_codex (which takes it from
sys.modules); missing -> the adapter's broken-guard path. Security area: in doubt, refuse.

- Spellings: a line's readings (quotes, escapes dropped), its path words, brace expansion, one segment's glob match.
- F-3: runners and launchers the parser does not model (fish, tcsh, nu, script, tmux, watch, forfiles ...) and
  `git-<sub>` programs: their words handed to guard_codex's rule; git given another name (alias, function,
  doskey, script block) or run from a lookup (`& (gcm git)`) -> C-PARSE.
- G-9: what a wrapper (timeout, nice, sudo, env, xargs ...) runs; guard_codex and guard_codex_fable read it.
- C10's one exception: a line that is one plain command running Sinter's run.py, start to end.
- F-6 (C10): a brace group that can expand to `.codex`, or any brace group in a word naming the home folder.
- F-9 (C10): `.agents` (home or project; Codex loads both) itself, its `skills` or its `sinter` (rules, the shared
  skill record) other than in one plain read.
"""
import ntpath
import re
import shlex
import sys

claudefiles = sys.modules['guard_claudefiles']
dialect = sys.modules['guard_windows']
requests = sys.modules['guard_requests']
guard_git = sys.modules['guard_git']

never = sys.modules['guard_codex_never']  # path spelling, shared with C10
GLOB, WORD_SPLIT, FLAG_VALUE = never.GLOB, never.WORD_SPLIT, never.FLAG_VALUE
shown, alternatives, spells = never.shown, never.alternatives, never.spells
BRACE_SPLIT = re.compile(r'[\s;|&<>()=\'"`]+')  # WORD_SPLIT without `,`: a brace group stays one word


def readings(command):
    """The line as a shell may read it: quotes, `^`, backticks, continuations dropped; again without backslashes;
    again as bash unquotes it (`$'\\x..'` decoded). Matching on all three only adds refusals."""
    joined = claudefiles._CONTINUATION.sub('', command)
    visible = claudefiles._HIDDEN.sub('', joined)
    bash = claudefiles._HIDDEN.sub('', requests._bash_unquoted(joined))
    return list(dict.fromkeys((visible, visible.replace('\\', ''), bash)))


def whole_words(command):
    """never.whole_words of the line as written and with bash's `$'...'` decoded."""
    joined = claudefiles._CONTINUATION.sub('', command)
    texts = dict.fromkeys((joined, claudefiles.bash_for_shlex(joined)))
    return [word for text in texts for word in never.whole_words(text)]


def path_words(command):
    """Every word of the raw line and its readings, split as C10 splits, again keeping brace groups whole, and quoted
    ones whole."""
    texts = dict.fromkeys([command, *readings(command)])
    split_words = [word for reading in texts for split in (WORD_SPLIT, BRACE_SPLIT)
                   for word in split.split(reading) if word]
    return list(dict.fromkeys([*split_words, *whole_words(command)]))


# ---- F-3: unmodelled runners, git-<sub>, renamed git

UNREAD_RUNNERS = frozenset({
    'fish', 'csh', 'tcsh', 'nu', 'xonsh', 'ksh', 'mksh', 'yash', 'elvish', 'ash', 'busybox', 'script', 'tmux',
    'screen', 'watch', 'forfiles', 'parallel', 'flock', 'chroot', 'unshare', 'nsenter', 'firejail', 'systemd-run',
    'runuser', 'ssh', 'conhost', 'runas', 'entr'})
_GIT_DASH = re.compile(r'^git-([a-z][a-z0-9-]*)$')


def runner_parts(argv):
    """(argvs, texts) an unmodelled runner or launcher may run: every tail of the words after it (`watch -n 5 git
    push`), `git <sub> ...` for a `git-<sub>` program; texts = each word after a runner holding a blank or separator
    (`fish -c "git push"`), to parse as a line."""
    argvs, texts = [], []
    for at, word in enumerate(argv):
        name = guard_git.program_name(word)
        dash = _GIT_DASH.match(name)
        if dash:
            argvs.append(['git', dash.group(1), *argv[at + 1:]])
        elif name in UNREAD_RUNNERS:
            rest = argv[at + 1:]
            argvs += [rest[start:] for start in range(len(rest))]
            texts += [part for part in rest if re.search(r'[\s;|&]', part)]
    return argvs, texts


WRAPPER_VALUES = {  # G-9: programs that run their arguments; letters = their short options taking a value
    'timeout': 'sk', 'xargs': 'ILnPsdEa', 'nice': 'n', 'nohup': '', 'stdbuf': 'ioe', 'time': 'fo', 'command': '',
    'builtin': '', 'exec': 'a', 'sudo': 'ugCDhprtUT', 'doas': 'uC', 'env': 'uCS', 'ionice': 'cnp', 'setsid': '',
    'chrt': '', 'taskset': '', 'unbuffer': '', 'wsl': 'du'}
WRAPPER_LONG_VALUES = {'wsl': ('--cd', '--distribution', '--user', '--shell-type')}  # long options taking a value


def stem(word):
    """A program word's name: Windows or POSIX path, lower case, .exe/.cmd/.bat/.com/.ps1 dropped."""
    return re.sub(r'\.(exe|cmd|bat|com|ps1)$', '', ntpath.basename(word.replace('/', '\\')).lower())


def wrapped(argv):
    """The command a wrapper runs (`timeout 5 X`, `nice -n 5 X`, `sudo -u u X`, `xargs -0 X`, `env A=1 X`); None."""
    at = 0
    while at < len(argv) and dialect.ASSIGNMENT.match(argv[at]):
        at += 1
    if at >= len(argv) or stem(argv[at]) not in WRAPPER_VALUES:
        return None
    values, long_values = WRAPPER_VALUES[stem(argv[at])], WRAPPER_LONG_VALUES.get(stem(argv[at]), ())
    at += 1
    while at < len(argv):
        word = argv[at]
        if word == '--':
            at += 1
            break
        if (len(word) == 2 and word[0] == '-' and word[1] in values) or word.lower() in long_values:
            at += 2
        elif (word.startswith('-') and len(word) > 1) or dialect.ASSIGNMENT.match(word) or re.fullmatch(
                r'\d+(?:\.\d+)?[smhd]?', word):
            at += 1
        else:
            break
    return argv[at:] or None


# A name read from its start only: from every letter, one long word (70 KB of hex) took 40 s, and a regex lets no timer run.
_RENAMES = re.compile(
    r'(?<![\w-])(?:set-alias|new-alias|sal|nal)(?![\w-])|(?<![\w.$-])(?:alias|doskey)\s+(?:-\S+\s+)*[^\s=]+='
    r'|(?<![\w-])(?:function|filter)\s+[\w:.-]+\s*(?:\([^)]*\)\s*)?\{|function:|(?<![\w.-])[\w.-]+\s*\(\s*\)\s*[{(]'
    r'|\[scriptblock\]', re.I)
_GIT_NAMED = re.compile(r'(?<![\w.-])git(?![\w-])|(?<![\w.-])git-[a-z]', re.I)
_LOOKED_UP = re.compile(r'(?:\(|`)\s*(?:get-command|gcm|which|where(?:\.exe)?|command\s+-v|type\s+-p|whereis|'
                        r'get-item|gi)\s+(?:-\S+\s+)*git(?:\.exe|\.cmd)?(?![\w-])', re.I)


def alias_refusal(command, cwd, home, windows):
    """F-3: a line that renames git (Set-Alias, alias, function, doskey, a script block naming it) or runs one found
    by a lookup: what runs under the new name is not read."""
    for reading in dict.fromkeys([command, *readings(command)]):
        if _LOOKED_UP.search(reading) or (_RENAMES.search(reading) and _GIT_NAMED.search(reading)):
            return (f'guard C-PARSE: `{shown(command)}` gives git another name (an alias, a function, doskey, '
                    'a script block) or runs one found by a lookup; the guard cannot follow a renamed program, so it '
                    'is refused. Run git by its own name.')
    return None


def xargs_words(texts):
    """R2-2: the words xargs reads from texts (heredoc bodies, printed text); None when not readable."""
    try:
        return [word for text in texts for word in shlex.split(text)]
    except ValueError:
        return None


# ---- C10's exception: Sinter's run.py

RUN_FILE = '/.codex/sinter/run.py'
_SKILL_SCRIPT = re.compile(r'[A-Za-z0-9_-]+/[A-Za-z0-9_]+\.py')  # run.py's SKILL_SCRIPT, kept equal by a test
_PYTHON = r'(?:python(?:3(?:\.\d+)?)?|py)(?:\.exe)?'
_BARE = 'A-Za-z0-9_./:=,+'  # `-` goes last in a set: before a backslash it would span a range
_NO = r'"`$\r\n\x00-\x08\x0b-\x1f\x7f\x85\u2018-\u201f\u2028\u2029'  # in no quoted text: PowerShell's curly quotes too


def _run_file_line(home, windows):
    """The whole line `<python> <home>/.codex/sinter/run.py <skill>/<file>.py <argument>*`, every character outside
    quotes from a short list: no shell reads such a line in two ways. Python by its bare name: a program at a
    path may be the chat's own. Windows: no `~` (cmd, PowerShell 5.1 pass it as text); in quotes nothing cmd acts on
    (it knows no single quotes, and expands `%` in double ones)."""
    slash, backslash = r'[\\/]' if windows else '/', r'\\'
    bare = f'[{_BARE}{backslash if windows else ""}-]'
    unquoted = _NO + ('&|<>^%' if windows else '')
    named = [r'\$HOME', r'\$\{HOME\}', *([r'\$env:USERPROFILE'] if windows else [])]
    home = (home or '').replace('\\', '/').rstrip('/') if windows else (home or '').rstrip('/')
    spelled = slash.join(map(re.escape, home.split('/')))
    quoted = '|'.join([*named, *([spelled] if home and re.fullmatch(f"[^'{unquoted}!\\\\]+", home) else [])])
    named = named if windows else ['~', *named]
    plain = '|'.join([*named, *([spelled] if home and re.fullmatch(f'[{_BARE}-]+', home) else [])])
    tail = slash.join(map(re.escape, RUN_FILE.split('/')))
    path = f'(?{"ai" if windows else "a"}:(?:{plain}){tail}|"(?:{quoted}){tail}")'
    program = f'(?P<program>{f"(?ai:{_PYTHON})" if windows else _PYTHON})'
    argument = f"(?:{bare}+|'[^'{unquoted}\\\\]*'|\"[^'{unquoted}!\\\\]*\")"
    rest = f'[ \t]+{_SKILL_SCRIPT.pattern}(?:[ \t]+{argument})*'
    return re.compile(f'[ \t]*{program}[ \t]+{path}(?P<rest>{rest})[ \t]*')


def run_file_words(command, home, windows):
    """The program and the arguments, for C10 to judge without the word naming run.py, when the whole line is that one
    plain command; None: no exception."""
    match = _run_file_line(home, windows).fullmatch(command)
    return match and match['program'] + match['rest']


# ---- C10 additions: braces (F-6), .agents (F-9)

_BRACE_GROUP = re.compile(r'(?<!\$)\{[^{}]*\}')  # `${HOME}` is a variable, no group
_HOME_START = re.compile(r'^(?:~|\$\{?(?:env:)?(?:home|userprofile|homepath)\}?|%(?:userprofile|homepath)%)(?:/|$)')


def brace_refusal(command, cwd, home, windows):
    """F-6: a brace group in a word that can expand to `.codex` (`~/.co{d,}ex`), or any brace group in a word naming
    the home folder (`~/{a,b}`): what it reaches is not read for certain."""
    home_text = (home or '').replace('\\', '/').rstrip('/').lower()
    for word in path_words(command):
        if not _BRACE_GROUP.search(word):
            continue
        for name in never.opened(FLAG_VALUE.sub('', word)):
            path = name.replace('\\', '/').lower()
            at_home = _HOME_START.match(path) or (home_text and (path + '/').startswith(home_text + '/'))
            if not at_home and not any(spells(segment, '.codex') for segment in path.split('/') if '{' in segment):
                continue
            return (f'guard C10: `{shown(command)}` spells a path with braces ({word}) in your home folder or a Codex '
                    "folder's name; what it expands to is not read for certain. Write the path out.")
    return None


_AGENTS_SHORT = re.compile(r'^agents~\d+$')
_AGENTS_KEPT = ('skills', 'sinter')


def _agents_named(word):
    return any(_names_agents(path) for path in never.opened(FLAG_VALUE.sub('', word)))


def _names_agents(path):
    segments = path.replace('\\', '/').lower().split('/')
    for at, segment in enumerate(segments):
        if segment.startswith('*') or not (_AGENTS_SHORT.match(segment) or spells(segment, '.agents')):
            continue
        rest = [part for part in segments[at + 1:] if part not in ('', '.')]
        if not rest or rest[0] == '..' or any(spells(rest[0], kept) for kept in _AGENTS_KEPT):
            return True
    return False


def agents_refusal(command, cwd, home, windows):
    """F-9: a `.agents` folder itself or a kept folder in it named (spellings, braces, 8.3 name), or the command run
    inside one, other than in one plain read."""
    inside = any(part == '.agents' or _AGENTS_SHORT.match(part)
                 for path in never.opened(cwd or '') for part in never.norm(path).split('/'))
    named = next((word for word in path_words(command) if _agents_named(word)), None)
    if not (named or inside) or requests._plain_read(command, inside):
        return None
    return (f'guard C10: `{shown(command)}` names {named or cwd} (.agents/skills, .agents/sinter: the skills and '
            'rules every Codex chat reads) other than in one plain read (cat, Get-Content, ls). Changes there belong '
            'to the user or the Sinter install.')
