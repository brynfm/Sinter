"""Codex guard profile, part 2: path spellings and forms the main rules do not model. Stdlib only,
Python 3.10+. Loaded by path after guard_git, before guard_codex (which takes it from sys.modules); missing -> the
adapter refuses every command. Security area: in doubt, refuse.

- Spellings: a line's readings (quotes, escapes dropped), its path words, brace expansion, one segment's glob match.
- F-3: runners and launchers the parser does not model (fish, tcsh, nu, script, tmux, watch, forfiles ...) and
  `git-<sub>` programs: their words handed to guard_codex's rule; git or codex given another name (alias, function,
  doskey, script block) or run from a lookup (`& (gcm git)`) -> C-PARSE.
- F-6 (C10): a brace group that can expand to `.codex`, or any brace group in a word naming the home folder.
- F-9 (C10): `.agents` (home or project; Codex loads both) itself or its `skills` other than in one plain read.
"""
import fnmatch
import re
import shlex
import sys

claudefiles = sys.modules['guard_claudefiles']
requests = sys.modules['guard_requests']
guard_git = sys.modules['guard_git']

GLOB = re.compile(r'[*?\[{]')
BRACE_LIMIT = 64
SHOWN_MAX = 200
WORD_SPLIT = re.compile(r'[\s;|&<>(),=\'"`]+')
BRACE_SPLIT = re.compile(r'[\s;|&<>()=\'"`]+')  # WORD_SPLIT without `,`: a brace group stays one word
FLAG_VALUE = re.compile(r'^-[A-Za-z][\w-]*:(?=.)')  # PowerShell -Path:value


def shown(command):
    first = re.split(r'\r?\n', command.strip(), maxsplit=1)[0]
    return first[:SHOWN_MAX] + '...' if len(first) > SHOWN_MAX else first


def readings(command):
    """The line as a shell may read it: quotes, `^`, backticks, continuations dropped; again without backslashes;
    again as bash unquotes it (`$'\\x..'` decoded). Matching on all three only adds refusals."""
    joined = claudefiles._CONTINUATION.sub('', command)
    visible = claudefiles._HIDDEN.sub('', joined)
    bash = claudefiles._HIDDEN.sub('', requests._bash_unquoted(joined))
    return list(dict.fromkeys((visible, visible.replace('\\', ''), bash)))


def path_words(command):
    """Every word of the raw line and its readings, split as C10 splits and again keeping brace groups whole."""
    return [word for reading in dict.fromkeys([command, *readings(command)]) for split in (WORD_SPLIT, BRACE_SPLIT)
            for word in split.split(reading) if word]


def alternatives(segment):
    """A segment's brace expansions (`.{codex,x}`; a sequence `{c..e}` reads as `*`); an unbalanced brace is literal
    (bash, a script block's `{`); past BRACE_LIMIT each group reads as `*`."""
    out = [segment]
    while True:
        grown = []
        for item in out:
            match = re.search(r'\{([^{}]*)\}', item)
            if not match:
                grown.append(item)
                continue
            group = match.group(1)
            choices = group.split(',') if ',' in group else ['*' if '..' in group else group]
            grown += [item[:match.start()] + choice + item[match.end():] for choice in choices]
        if grown == out:
            return out
        if len(grown) > BRACE_LIMIT:
            return [re.sub(r'\{[^{}]*\}', '*', segment)]
        out = grown


def spells(segment, name):
    return segment == name or (bool(GLOB.search(segment)) and any(
        fnmatch.fnmatchcase(name, item) for item in alternatives(segment)))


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


_RENAMES = re.compile(
    r'(?<![\w-])(?:set-alias|new-alias|sal|nal)(?![\w-])|(?<![\w.$-])(?:alias|doskey)\s+(?:-\S+\s+)*[^\s=]+='
    r'|(?<![\w-])(?:function|filter)\s+[\w:.-]+\s*(?:\([^)]*\)\s*)?\{|function:|[\w.-]+\s*\(\s*\)\s*[{(]'
    r'|\[scriptblock\]', re.I)
_GIT_NAMED = re.compile(r'(?<![\w.-])(?:git|codex)(?![\w-])|(?<![\w.-])git-[a-z]|@openai', re.I)
_LOOKED_UP = re.compile(r'(?:\(|`)\s*(?:get-command|gcm|which|where(?:\.exe)?|command\s+-v|type\s+-p|whereis|'
                        r'get-item|gi)\s+(?:-\S+\s+)*git(?:\.exe|\.cmd)?(?![\w-])', re.I)  # codex: G9's own


def alias_refusal(command, cwd, home, windows):
    """F-3: a line that renames git or codex (Set-Alias, alias, function, doskey, a script block naming it) or runs
    one found by a lookup: what runs under the new name is not read."""
    for reading in dict.fromkeys([command, *readings(command)]):
        if _LOOKED_UP.search(reading) or (_RENAMES.search(reading) and _GIT_NAMED.search(reading)):
            return (f'guard C-PARSE: `{shown(command)}` gives git or codex another name (an alias, a function, doskey, '
                    'a script block) or runs one found by a lookup; the guard cannot follow a renamed program, so it '
                    'is refused. Run git by its own name.')
    return None


def xargs_words(texts):
    """R2-2: the words xargs reads from texts (heredoc bodies, printed text); None when not readable."""
    try:
        return [word for text in texts for word in shlex.split(text)]
    except ValueError:
        return None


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
        path = FLAG_VALUE.sub('', word).replace('\\', '/').lower()
        at_home = _HOME_START.match(path) or (home_text and (path + '/').startswith(home_text + '/'))
        if at_home or any(spells(segment, '.codex') for segment in path.split('/') if '{' in segment):
            return (f'guard C10: `{shown(command)}` spells a path with braces ({word}) in your home folder or a Codex '
                    "folder's name; what it expands to is not read for certain. Write the path out.")
    return None


_AGENTS_SHORT = re.compile(r'^agents~\d+$')


def _agents_named(word):
    segments = FLAG_VALUE.sub('', word).replace('\\', '/').lower().split('/')
    for at, segment in enumerate(segments):
        if segment.startswith('*') or not (_AGENTS_SHORT.match(segment) or spells(segment, '.agents')):
            continue
        rest = [part for part in segments[at + 1:] if part not in ('', '.')]
        if not rest or rest[0] == '..' or spells(rest[0], 'skills'):
            return True
    return False


def agents_refusal(command, cwd, home, windows):
    """F-9: a `.agents` folder itself or its skills named (spellings, braces, 8.3 name), or the command run inside
    one, other than in one plain read."""
    inside = any(part == '.agents' or _AGENTS_SHORT.match(part)
                 for part in (cwd or '').replace('\\', '/').lower().split('/'))
    named = next((word for word in path_words(command) if _agents_named(word)), None)
    if not (named or inside) or requests._plain_read(command, inside):
        return None
    return (f'guard C10: `{shown(command)}` names {named or cwd} (.agents/skills: the skills every Codex chat loads) '
            'other than in one plain read (cat, Get-Content, ls). Changes there belong to the user or the Sinter '
            'install.')
