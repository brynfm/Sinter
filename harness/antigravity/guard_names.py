"""The names a path as written may open: Windows opens one file by many spellings, a guard matching text must know them.
Shared by G10 (guard_claudefiles.py), C10 and F-9 (guard_codex_never.py, guard_codex_forms.py) and G7 (guard.py);
mods/guard/hooks/names.ts ports it, mods/guard/tests/windows_names.ts holds the cases of both. Measured on Windows 11,
NTFS. Every reading is one more beside the path as written, never instead of it: it only adds refusals. Loaded by path
before the files that use it. Imports nothing of the guard's; stdlib only, Python 3.10+. Linear in the path.
The names are off (each path only as written) but inside then_names(), after the verdict on the line as written and with
a time limit, a refusal once it is up: so no reading here can cost a refusal or the hook's time. Blind to `cd C:x`,
curl's `{a,b}`, a path a program's own text puts together."""
import re
import time
import unicodedata
from urllib.parse import unquote

# What a program strips before the path: `-Path:x`, `-T//host/x`, `/G:x`, `if=x`, `file:`, PowerShell's provider,
# curl's `@x`, `any name=@ x`, `any name@x`, cmd's `copy a+x` (these three open no wildcard: `s/ +.*//` is a pattern).
# `(?![ \t])`: a run of blanks is given back at once, never blank by blank
_LEAD = re.compile(r'[-\u2013-\u2015]+\w[\w-]*?(?:[:=]|(?=[@.~$%/\\]))|/\w+:|file:|(?:[\w.]+[/\\])?filesystem::'
                   r'|(?:[^=]*?=[@<][ \t]*(?![ \t])|[^@=]*@[ \t]*(?![ \t])|[^+]*\+)(?=[^*?\[{]*\Z)|[\w.-]*=', re.I | re.A)
_FLAGS = re.compile(r'[-\u2013-\u2015](\w{1,3})(?=.)', re.A | re.S)  # one-letter flags, the value joined: `-sTname`
_PATH_MOST = 131072  # Linux hands a program no longer word, Windows none over 32,767
_STARTS_MOST = 16  # `-Fx=@file:` gives half as many
_URL_END = re.compile('[?#].*', re.S)  # of a `file:` address
_HERE = re.compile(r'(?:\$\{?(?:env:)?PWD\}?|%CD%|~\+)(?=[/\\])', re.I)  # the folder the command runs in
# On a whole line, before a parse cuts it: that folder asked of a command; cmd's own verb joined to its path
_HERE_ASKED = re.compile(r'(?:\$\(\s*(?:pwd(?:\s+-[a-z])?|gl|\(?get-location\)?(?:\.path)?'
                         r'|\$pwd(?:\.path)?)\s*\)|`pwd`|%cd:~[-\d,]*%)'
                         r'(?=["\']?[/\\])', re.I)
_ASKS_MOST = 256  # a parse's time grows with their square, and a changed line may bring in ones that quotes hid
_VERB_JOINED = re.compile(r'(?<![\w./\\-])(?:type|copy|move|ren|rename|del|erase|cd|chdir|pushd)(?="|\.\.?[/\\])', re.I)
# Past _ASKS_MOST: a name in the quotes (JSON's `"type": "x"` has none)
_VERB_PATH = re.compile(r'(?<![\w./\\-])(?:type|copy|move|ren|rename|del|erase|cd|chdir|pushd)'
                        r'(?="[\w.~$%*/\\-][^"\n]*"|\.\.?[/\\])', re.I | re.A)
_QUOTES = re.compile('[\'"]')  # inside a word: curl's `x=@"name"`
_OTHER_ROOT = re.compile(r'[/\\]{2}|[/\\]\?\?[/\\]|[/\\]proc[/\\]', re.I | re.A)  # a share, a device, Git Bash's /proc
_DISK = re.compile(r'([a-z])(?::[. ]*|\$.*)', re.I | re.A | re.S)  # there: `C:`, the administrative share `C$`
_HOMES_LINK = re.compile(r'documents and settings|docume~\d+', re.I | re.A)  # on every Windows, to Users
_HOMES = re.compile(r'users|home|' + _HOMES_LINK.pattern, re.I | re.A)
_VARIABLE = re.compile(r'\$\{?env:\w+\}?', re.I | re.A)  # its colon starts no stream
_SEPARATORS = re.compile(r'[/\\]+')
# Programs reading their arguments in the ANSI code page (findstr, sort, tar) get the nearest ASCII character: NFKD
# gives most, this table the rest that Windows' code pages 125x, 874, 932-950, 437, 850-866 map to a character of a path
_ANSI = str.maketrans({char: plain for plain, chars in {
    '-': '\xad\u2010\u2011\u2012\u2013\u2014\u2015\u2194\u2212\u2213\u2500\u2502\u250c\u2518\u252c'
         '\u2534\u2550\u2552\u2554\u255b\u255c\u255d\u2564\u2565\u2566\u2567\u2568\u2569\u2580\u2588'
         '\u2591\u2592\u2593\u25ac',
    '.': '\u2026', '/': '\xb4\u2044\u2215', '0': '\u0660\u2081\u25cb\u25d9\u263c', '1': '\xbc\xbd\u0661',
    '2': '\u0662', '3': '\xbe\u0663', '4': '\u0664', '5': '\u0665', '6': '\u0666', '7': '\u0667', '8': '\u0668\u221e',
    '9': '\u0669\u2078', ':': '\u0589\u2236', '\\': '\u20a9\u2216', '_': '\xaf\u02cd\u0331\u0332\u2017\u2584\u30fc',
    'a': '\xc6\xe6\u03b1', 'b': '\u0180', 'c': '\xa2\xa9', 'd': '\xd0\xf0\u0110\u0111\u0189\u03b4\u266a\u266b',
    'e': '\u03b5\u2107\u212e', 'f': '\u0191\u0192\u03a6\u03c6', 'g': '\u01e4\u01e5\u0261\u0393',
    'h': '\u0126\u0127\u04bb', 'i': '\u0131\u0197', 'l': '\xa3\u0141\u0142\u019a\u20a4\u221f\u2514\u2558\u2559\u255a',
    'n': '\u2229', 'o': '\xd8\xf8\u0152\u0153\u019f\u03a9\u20dd\u2126\u2205\u263a\u263b\u3007',
    'p': '\u03c0\u20a7\u2118', 'r': '\xae', 's': '\xdf\u01a9\u03a3\u03c3\u2211',
    't': '\xde\xfe\u0166\u0167\u01ab\u01ae\u0398\u03c4\u2122', 'u': '\xb5\u03bc', 'v': '\u2193\u221a\u2713',
    'x': '\xd7', 'y': '\xa5', 'z': '\u01b6', '~': '\u02dc\u0303\u223c\u2248',
}.items() for char in chars})


# The answer when a check ran out of time (guard.py's judge() too): what was not read may name a login file
TIME_TEXT = ('guard: the time for checking this line ran out before the check was done, so it did not run. Split it into '
             'shorter commands; write a long file with the file tool. A short line refused this way: the computer is '
             'busy, try again.')
SIZE_TEXT = (f'guard: this line holds more than the guard reads (a word over {_PATH_MOST} characters, or over '
             f'{_ASKS_MOST} command substitutions and a path beside $(pwd) or a joined command), so it did not run. '
             'Split it into shorter commands; write a long text with the file tool.')


class NamesSpent(Exception):
    """opened() called past then_names' time."""


_on, _until, _spent = False, 0.0, False  # _spent: opened() raised, whoever caught it
_unread = False  # a part was past _PATH_MOST or _ASKS_MOST


def then_names(seconds, written, named):
    """written(), the verdict with the names off; none -> named() with them on, for seconds: TIME_TEXT once they are up,
    SIZE_TEXT where a part was not read, None on a bug in a reading. A written() that took longer itself: TIME_TEXT at
    once (named() parses the line again).
    The one way to turn the names on: off is the state everywhere else."""
    global _on, _until, _spent, _unread
    start = time.monotonic()
    text = written()
    if text:
        return text
    if time.monotonic() - start > seconds:
        return TIME_TEXT
    _on, _until, _spent, _unread = True, time.monotonic() + seconds, False, False
    try:
        text = named()
    except Exception:  # noqa: BLE001 -- the verdict on the line as written stands
        text = None
    finally:
        _on = False
    return text or (TIME_TEXT if _spent else SIZE_TEXT if _unread else None)


def names_on():
    return _on


def line_named(command):
    """command with the folder it runs in as `.` where it asks for it (`$(pwd)/x`), and cmd's verbs cut from a path
    joined to them (`type..\\x`). Names off or past _ASKS_MOST: command."""
    global _unread
    if not _on:
        return command
    if command.count('$(') + command.count('`') > _ASKS_MOST:
        _unread = _unread or bool(_HERE_ASKED.search(command) or _VERB_PATH.search(command))
        return command
    return _VERB_JOINED.sub(r'\g<0> ', _HERE_ASKED.sub('.', command))


def ansi_text(text):
    """text as a program reading ANSI arguments gets it: each character's nearest ASCII one, where there is one."""
    if text.isascii():
        return text
    out = []
    for char in text.translate(_ANSI):
        plain = char if char.isascii() else ''.join(
            part for part in unicodedata.normalize('NFKD', char) if not unicodedata.combining(part)).translate(_ANSI)
        out.append(plain if plain.isascii() and plain else char)
    return ''.join(out)


def segment_name(segment):
    """The name one segment opens: a stream suffix cut, trailing dots and blanks dropped (`.` and `..` stay)."""
    variable = _VARIABLE.match(segment)
    kept = variable.end() if variable else 0
    name = segment[:kept] + segment[kept:].split(':', 1)[0]
    return name.rstrip('. ') or name


def _joined(root, segments):
    names = [name for name in map(segment_name, segments) if name]
    return root + '/'.join('Users' if _HOMES_LINK.fullmatch(name) else name for name in names)


def _stepped(name):
    """name with every folder a `..` leaves again dropped, `.` too: such a folder need not exist, and may be spelled
    like a variable (`a%/../x`)."""
    lead = re.match(r'(?:[a-z]:)?/|', name, re.I).group(0)
    kept = []
    for part in name[len(lead):].split('/'):
        if part == '..' and kept and kept[-1] != '..':
            kept.pop()
        elif part != '.' and not (part == '..' and lead):
            kept.append(part)
    return lead + '/'.join(kept)


def _windows_names(path):
    """path's readings by Windows' own rules, `/` between segments."""
    segments = _SEPARATORS.split(path)
    if _OTHER_ROOT.match(path):
        found = [(at, disk.group(1)) for at, segment in enumerate(segments) if (disk := _DISK.fullmatch(segment))][:1]
        out = [_joined(f'{letter}:/', segments[at + 1:]) for at, letter in found]
        homes = next((at for at, segment in enumerate(segments) if _HOMES.fullmatch(segment_name(segment))), None)
        return [*out, _joined('C:/', segments[homes:])] if homes is not None else [*out, _joined('/', segments)]
    if re.match(r'[a-z]:', path, re.I | re.A):
        rest = _SEPARATORS.split(path[2:])
        absolute = _joined(path[:2] + '/', rest)
        return [absolute] if not rest[0] else [_joined('', rest), absolute]  # `C:x`: x in the drive's current folder
    return [_joined('/' if path[:1] in ('/', chr(92)) else '', segments)]


def opened(path):
    """Every reading of path, itself first: what a program strips before it dropped, its ANSI spelling, each as Windows
    opens it. A relative reading is relative to the folder the command runs in. Names off or past _PATH_MOST: path alone."""
    global _spent, _unread
    if not _on:
        return [path]
    if len(path) > _PATH_MOST:
        _unread = True
        return [path]
    if time.monotonic() > _until:
        _spent = True
        raise NamesSpent()
    starts = list(dict.fromkeys((path, _QUOTES.sub('', path))))
    for start in starts:
        if len(starts) >= _STARTS_MOST:
            break
        lead, flags = _LEAD.match(start), _FLAGS.match(start)
        found = [start[lead.end():]] if lead else []
        if lead and lead.group(0).lower() == 'file:':
            found.append(unquote(_URL_END.sub('', found[0])))
        found += [start[at:] for at in range(2, flags.end() + 1)] if flags else []
        if _HERE.match(start):
            found.append(_HERE.sub('.', start, count=1))
        starts += [rest for rest in dict.fromkeys(found) if rest and rest not in starts]
    starts += [ansi_text(start) for start in starts if not start.isascii()]
    names = [name for start in starts for name in _windows_names(start)]
    return [name for name in dict.fromkeys([*starts, *names, *map(_stepped, names)]) if name]
