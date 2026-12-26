"""Command guard G10 for Antigravity (j415), split from guard.py (j436): a command naming Claude's login file,
history or account file. guard.py loads this file by path and re-exports its public names; guard_requests.py imports
its glob and fold helpers. Of guard.py's parts the raw half (claude_text_refusal) uses guard_names.py alone, and
judges without it; the words half imports guard_windows.py's path helpers at call time, so a missing dialect file
never stops the raw half (M4)."""
import importlib.util
import re
import sys
from pathlib import Path
from typing import NamedTuple


def _names_part():
    """guard_names' readers (opened, names_on, line_named, then_names): the part loaded before this file, else (this
    file judging alone, the guard broken) read from beside it; without it each path only as written."""
    part = sys.modules.get('guard_names')
    try:
        if part is None:
            beside = Path(__file__).with_name('guard_names.py')
            spec = importlib.util.spec_from_file_location('guard_names_alone', beside)
            part = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(part)
        return part.opened, part.names_on, part.line_named, part.then_names
    except Exception:
        return lambda path: [path], lambda: False, lambda command: command, lambda _, written, named: written()


opened, names_on, line_named, then_names = _names_part()  # then_names: codex_guard.py's, when this file judges alone


# G10 (j415): a command naming Claude's login file, history or account file. Port of mods/guard/hooks/claudefiles.ts
# (its header holds the rule): same matching, same texts (a test holds the texts to the mod's). Blind, as the mod:
# recursive readers outside the grep family (`find ~/.claude -exec cat`, `| xargs cat`, `gci ~\.claude | gc`,
# `tar cf - ~/.claude`, `git grep`, `grep -d recurse`), home globs reading the account file (`Get-Content ~\*.json`,
# `cat ~/.c*`), bash's brace form (`{.credentials.json,x}`), the accounts folder by its 8.3 name or a wildcard in its
# own name (`~/CLAUDE~2/a/*.json`, `~/.claude-acc*/a/x`), a config folder
# and the history name joined with no home named (`open('.claude' + '/history.jsonl')`). The raw half cuts a quoted
# home path holding a space (`"/home/robin smith/.claude.json"`); the words half refuses it on POSIX hosts.
CLAUDE_FILE_TEXTS = {
    'login': ("Claude's login file, which holds the account's sign-in token. The Read tool is denied this file on every "
              'Sinter machine and this guard refuses the shell the same way; nothing in Sinter needs it.'),
    'history': ("Claude's conversation history. The Read tool is denied this file on every Sinter machine and this guard "
                'refuses the shell the same way; nothing in Sinter needs it.'),
    'account': ("Claude's account file, which holds the account and MCP server settings, keys among them. This guard "
                'keeps it out of reach like the login file; nothing in Sinter needs it.'),
}
_CONTINUATION = re.compile(r'(?:\\|`)\r?\n')
_HIDDEN = re.compile('[\'"`^\u2018-\u201f]')  # quotes (smart: PowerShell's), backticks, caret (`.cred^entials`)
_PIECE_STOPS = re.compile(r'[\s;|&<>(),]+')
_CARET_CLASS = re.compile(r'\[\^')
_SEP = r'[/\\]+'
_SEGMENT = r'[^/\\]+'
_END = r'(?![^/\\])'  # the name ends its segment
_LAST = r'(?![^/\\]*[/\\])'  # no folder follows: a file
_FOLDER = r'(?:\.claude[\w.\-]*|claude~\d+)'  # a config folder's name; its 8.3 short name
_ACCOUNT_FOLDER = rf'\.claude-accounts{_SEP}{_SEGMENT}'  # `~/.claude-accounts/<name>`, a whole config folder
_CONFIG_VARIABLE = r'(?:\$\{?(?:env:)?CLAUDE_CONFIG_DIR\}?|%CLAUDE_CONFIG_DIR%)'
# R4: `/srv/home/x` is no home. S2: a drive or share may come first (`/mnt/c`, `/cygdrive/c`, `/var`, `\\wsl$\x`).
# T3, M1: macOS `/Volumes/<disk>`, `/System/Volumes/Data`, `/private/var`; Docker Desktop's `/host_mnt/c`, `/host_mnt`,
# `/mnt/host/c`, `/run/desktop/mnt/host/c`.
_DRIVE_OR_SHARE = (r'[/\\](?:(?:run[/\\]desktop[/\\])?mnt[/\\](?:host[/\\])?|cygdrive[/\\]|host_mnt[/\\])?[a-z](?=[/\\])'
                   r'|[/\\](?:private[/\\])?var(?=[/\\])|[/\\]host_mnt(?=[/\\])'
                   r'|[/\\]system[/\\]volumes[/\\]data(?=[/\\])|[/\\]volumes[/\\][^/\\]+'
                   r'|[/\\]{2}wsl(?:\$|\.localhost)[/\\][^/\\]+')
_PATH_START = rf'(?:^|[=:])(?:{_DRIVE_OR_SHARE})?'
_HOME = (r'(?:(?<![\w.\-~])~[\w.\-]*|\$\{?(?:env:)?(?:HOME|USERPROFILE|HOMEPATH)\}?|%(?:USERPROFILE|HOMEPATH)%'
         rf'|{_PATH_START}[/\\](?:users|home){_SEP}{_SEGMENT}|{_PATH_START}[/\\]root)')
_FOLD_TOKEN = re.compile(r'([^/\\]+)[/\\]*')  # a segment and the separators after it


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
# I1: their shapes, the stamp (Date.now(): 13 digits) as _ANY_DIGIT positions: a glob position fits one when it accepts
# a digit (`*2?`, `*.179*`).
_ANY_DIGIT = chr(0)  # no glob holds it
_STAMP = _ANY_DIGIT * 13
_ACCOUNT_COPIES = ('.claude.json.backup', f'.claude.json.backup.{_STAMP}', f'.claude.json.corrupted.{_STAMP}')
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
_FIRST_FOLDER = re.compile(r'^[^/\\]+[/\\]+')
_ACCOUNTS = re.compile(r'\.claude-accounts', re.I)
_BARE_ACCOUNTS = re.compile(rf'^\.claude-accounts(?:{_SEP}{_SEGMENT})?[/\\]*\Z', re.I)
_BESIDE_VARIABLE = re.compile(rf'{_CONFIG_VARIABLE}{_SEP}\.\.(?![^/\\])', re.I)
_BARE_WORD = re.compile(r'^[\w-]+\Z')  # no dot or slash: a verb or a filter (`git log -- history`), no path (M6)
_HOMES = {}  # by home: its _HomePatterns; a long command tests many pieces


class _HomePatterns(NamedTuple):
    account: re.Pattern  # the account file directly in a home
    accounts: re.Pattern  # a piece that is `.claude-accounts` or a folder in it
    backups: re.Pattern
    history: re.Pattern  # directly in the home config folder
    holds_account: re.Pattern  # a config folder the account file lies in
    main_root: re.Pattern  # a home config folder outside `.claude-accounts`
    root: re.Pattern  # any home config folder: an account's folder counts as one


def _home_patterns(home):
    """_HomePatterns for a home, the session's own too."""
    key = home or ''
    known = _HOMES.get(key)
    if known:
        return known
    parts = [part for part in re.split(r'[/\\]+', key) if part]
    own = (r'|(?<![^/\\:])' + _SEP.join(re.escape(part) for part in parts)) if parts else ''
    in_home = rf'(?:{_HOME}{own}){_SEP}'
    home_config = rf'(?:{in_home}(?:{_ACCOUNT_FOLDER}|{_FOLDER})|{_CONFIG_VARIABLE})'
    made = _HomePatterns(
        account=re.compile(rf'{in_home}{_ACCOUNT}', re.I),
        accounts=re.compile(rf'{in_home}\.claude-accounts(?:{_SEP}{_SEGMENT})?[/\\]*\Z', re.I),
        backups=re.compile(rf'{home_config}{_SEP}backups[/\\]*\Z', re.I),
        history=re.compile(rf'{home_config}{_SEP}{_HISTORY}', re.I),
        holds_account=re.compile(rf'(?:{in_home}{_ACCOUNT_FOLDER}|{_CONFIG_VARIABLE})[/\\]*\Z', re.I),
        main_root=re.compile(rf'(?:{in_home}{_FOLDER}|{_CONFIG_VARIABLE})[/\\]*\Z', re.I),
        root=re.compile(rf'{home_config}[/\\]*\Z', re.I))
    _HOMES[key] = made
    return made


def _folded(path):
    """`.` and `..` segments folded by a stack in one pass, separators kept: linear (S8: a crafted `a/../` run). T4: a
    segment holding more than dots and spaces loses its trailing ones, as Windows does (`.credentials.json.`)."""
    lead = len(path) - len(path.lstrip('/\\'))
    kept, names = [], []  # each kept item a segment with its trailing separators
    for match in _FOLD_TOKEN.finditer(path, lead):
        raw = match.group(1)
        name = raw.rstrip('. ') or raw
        token = name + match.group(0)[len(raw):]
        if name == '.':
            continue
        if name == '..' and names and names[-1] != '..':
            names.pop()
            kept.pop()
            continue
        names.append(name)
        kept.append(token)
    return path[:lead] + ''.join(kept)


def _read_as(path):
    """Every reading of path (guard_names.py), folded; `<variable>/..`, which folding would drop, as the accounts
    folder too."""
    readings = [name for reading in opened(path)
                for name in (reading, _BESIDE_VARIABLE.sub('~/.claude-accounts', reading, count=1))]
    return dict.fromkeys(_folded(reading) for reading in dict.fromkeys(readings))


def _under_config(name, text):
    """name (starting at a separator) under a config folder at any depth."""
    last = None
    for last in name.finditer(text):
        pass
    return last is not None and bool(_CONFIG_THEN_SEP.search(text[:last.start() + 1]))


_MEMBER_MARKS = ':.='  # `[:name:]`, `[.x.]`, `[=x=]`


def _class_ends(glob):
    """S1, T1: where a class whose members start at each index ends (-1: none), by one pass from the right: linear."""
    size = len(glob)
    marks = {}  # per mark: the nearest `X]` at or after each index
    for mark in _MEMBER_MARKS:
        if '[' + mark not in glob:
            continue  # I2: most globs hold no member mark
        nearest = [-1] * (size + 2)
        for at in range(size - 2, -1, -1):
            nearest[at] = at if glob[at] == mark and glob[at + 1] == ']' else nearest[at + 1]
        marks[mark] = nearest
    ends = [-1] * (size + 1)
    for at in range(size - 1, -1, -1):
        nearest = marks.get(glob[at + 1]) if glob[at] == '[' and at + 1 < size else None
        shut = nearest[at + 2] if nearest else -1  # a `[:name:]` member's own `:]`
        ends[at] = at if glob[at] == ']' else ends[shut + 2] if shut >= 0 else ends[at + 1]
    return ends


def _glob_parts(glob):
    """`*+` -> `*`; a `[` with no class end is literal."""
    parts = []
    ends = None  # built at the first `[`: most globs hold none
    at = 0
    while at < len(glob):
        char = glob[at]
        if char == '[':
            if ends is None:
                ends = _class_ends(glob)
            first = at + 1
            if glob[first:first + 1] in ('!', '^'):
                first += 1
            if glob[first:first + 1] == ']':
                first += 1
            close = ends[first] if first < len(glob) else -1
            if close >= 0:
                parts.append(glob[at:close + 1])
                at = close + 1
                continue
        if char != '*' or not parts or parts[-1] != '*':
            parts.append(char)
        at += 1
    return parts


# A named class asked of a lowercase name's character (the names held are ASCII); an unknown name matches any.
_NAMED_CLASSES = {
    'alpha': re.compile('[a-z]'), 'upper': re.compile('[a-z]'), 'lower': re.compile('[a-z]'),
    'alnum': re.compile('[a-z0-9]'), 'word': re.compile('[a-z0-9_]'), 'digit': re.compile('[0-9]'),
    'xdigit': re.compile('[0-9a-f]'), 'punct': re.compile(r'[!-/:-@\[-`{-~]'), 'graph': re.compile('[!-~]'),
    'print': re.compile('[ -~]'), 'space': re.compile(r'\s'), 'blank': re.compile('[ \t]'),
    'cntrl': re.compile('[\x00-\x1f\x7f]'),
}


def _class_members(chars):
    """A class's members in one pass; each mark's `X]` found once and kept, so a `[:` run costs O(n)."""
    members = []
    found = {}  # per mark: the last `X]` found (-1: none left)
    index = 0
    while index < len(chars):
        mark = chars[index + 1:index + 2]
        if chars[index] == '[' and mark and mark in _MEMBER_MARKS:
            shut = found.get(mark)
            if shut is None or 0 <= shut < index + 2:
                shut = chars.find(mark + ']', index + 2)
            found[mark] = shut
            if shut >= 0:
                name = chars[index + 2:shut]
                named = _NAMED_CLASSES.get(name)
                if mark != ':':
                    members.append(lambda char, name=name: len(name) != 1 or char == name)
                else:
                    members.append((lambda char, named=named: bool(named.search(char))) if named
                                   else (lambda char: True))
                index = shut + 2
                continue
        low = chars[index]
        if chars[index + 1:index + 2] == '-' and index + 2 < len(chars):
            members.append(lambda char, low=low, high=chars[index + 2]: low <= char <= high)
            index += 3
        else:
            members.append(lambda char, low=low: char == low)
            index += 1
    return members


def _glob_token(part):
    if part == '*':
        return '*'
    if part == '?':
        return lambda char: True
    if len(part) == 1:
        return lambda char: char == part
    inner = part[1:-1]
    negated = inner[:1] in ('!', '^')
    members = _class_members(inner[1:] if negated else inner)
    known = {}  # a long class is read once per character asked

    def test(char):
        if char not in known:
            known[char] = any(member(char) for member in members) != negated
        return known[char]
    return test


def _fits(token, char):
    """A glob position against a name's character; _ANY_DIGIT fits a position accepting any digit (I1)."""
    return any(token(digit) for digit in '0123456789') if char == _ANY_DIGIT else token(char)


def _tokens_of(glob):
    return [_glob_token(part) for part in _glob_parts(glob.lower())]


def _tokens_match(tokens, name):
    """One whole-name wildcard test, case-blind: `*` any run, `?` one character, `[...]` a class (`[!...]`, `[^...]`
    negated; a leading `]` a member; `[:name:]`, `[.x.]`, `[=x=]` members), the rest literal. Two pointers, no regex:
    a crafted glob cannot backtrack. M4: a multi-character `[.name.]`/`[=name=]` and an unknown `[:name:]` match any
    character: only false refusals."""
    text = name.lower()
    token = at = 0
    star, star_at = -1, 0
    while at < len(text):
        current = tokens[token] if token < len(tokens) else None
        if current == '*':
            star, token, star_at = token, token + 1, at
        elif current is not None and _fits(current, text[at]):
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


def _glob_matches(glob, name):
    return _tokens_match(_tokens_of(glob), name)


def _glob_matches_any(glob, names):
    """I2: the glob parsed once for every name."""
    tokens = _tokens_of(glob)
    return any(_tokens_match(tokens, name) for name in names)


def _globbed(text, patterns):
    """M2: a wildcard segment directly in the home config folder matching the login or history file whole; the account
    file too where it lies in that folder (`~/.claude`'s lies in the home itself)."""
    cut = max(text.rfind('/'), text.rfind('\\'))
    segment, folder = text[cut + 1:], text[:cut + 1]
    if cut < 0 or not _WILDCARD.search(segment) or not patterns.root.search(folder):
        return None
    tokens = _tokens_of(segment)
    if _tokens_match(tokens, '.credentials.json'):
        return 'login'
    if _tokens_match(tokens, 'history.jsonl'):
        return 'history'
    return 'account' if _tokens_match(tokens, '.claude.json') and patterns.holds_account.search(folder) else None


def _backed_up(text, backups):
    """R5, S3: a `.claude.json.*` copy (`.backup*`, `.corrupted*`) in a config folder's `backups`; a glob matching one
    whole in the home config folder's `backups`."""
    cut = max(text.rfind('/'), text.rfind('\\'))
    segment, folder = text[cut + 1:], text[:cut + 1]
    if cut < 0:
        return False
    if _WILDCARD.search(segment):
        return bool(backups.search(folder)) and _glob_matches_any(segment, _ACCOUNT_COPIES)
    return bool(_ACCOUNT_COPY.search(segment) and _BACKUPS.search(folder))


def claude_file(path, home=None):
    """Which Claude file path names ('login', 'history', 'account'), or None; home: the session's home folder."""
    return next((kind for text in _read_as(path) if (kind := _named_file(text, home))), None)


def _named_file(text, home):
    patterns = _home_patterns(home)
    if _under_config(_LOGIN_NAME, text):
        return 'login'
    if patterns.history.search(text) or _under_config(_HISTORY_NAME, text):
        return 'history'
    if patterns.account.search(text) or _under_config(_ACCOUNT_NAME, text) or _backed_up(text, patterns.backups):
        return 'account'
    return _globbed(text, patterns)


def claude_file_refusal(shown, kind):
    return f'guard G10: `{shown}` names {CLAUDE_FILE_TEXTS[kind]}'


# j510 (review P1): bash's own quoting, read as bash does. Port of mods/guard/hooks/ansic.ts (its header holds the
# rule): `$'...'` decoded as bash 5.2 does, `$"..."` its text as written, every CR dropped (Git Bash). Linear.
_BACKSLASH = chr(92)
_SIMPLE_ESCAPES = {'a': '\a', 'b': '\b', 'e': '\x1b', 'E': '\x1b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t',
                   'v': '\v', _BACKSLASH: _BACKSLASH, "'": "'", '"': '"', '?': '?'}
_HEX_DIGITS = frozenset('0123456789abcdefABCDEF')
_OCTAL_DIGITS = frozenset('01234567')
_HEX_WIDTHS = {'x': 2, 'u': 4, 'U': 8}


def _digit_run(body, at, most, accepted):
    """Up to `most` characters of body from `at` that `accepted` holds."""
    end = at
    while end < len(body) and end - at < most and body[end] in accepted:
        end += 1
    return body[at:end]


def ansi_c(body):
    """The text bash makes of a `$'...'` body (between the quotes). Kept as written: an unknown escape, `\\x`, `\\u`
    or `\\U` with no digit, a code point no character has (a surrogate, past U+10FFFF), a trailing `\\c`. A NUL ends
    the quoted part. A code point past ASCII as a UTF-8 locale reads it (ansic.ts)."""
    out = []
    at = 0
    while at < len(body):
        char = body[at]
        if char != _BACKSLASH or at + 1 >= len(body):
            out.append(char)
            at += 1
            continue
        kind = body[at + 1]
        code = None  # a character decoded from a number
        used = 2  # the escape's length
        if kind in _SIMPLE_ESCAPES:
            out.append(_SIMPLE_ESCAPES[kind])
            at += used
            continue
        if kind in _OCTAL_DIGITS:
            run = _digit_run(body, at + 1, 3, _OCTAL_DIGITS)
            code = int(run, 8) & 0xff
            used = 1 + len(run)
        elif kind in _HEX_WIDTHS:
            run = _digit_run(body, at + 2, _HEX_WIDTHS[kind], _HEX_DIGITS)
            value = int(run, 16) if run else None
            if value is not None and not (value > 0x10ffff or 0xd800 <= value <= 0xdfff):
                code = value
                used += len(run)
        elif kind == 'c' and at + 2 < len(body):
            target = body[at + 2]
            if target == _BACKSLASH:
                code = 0x1c
                used += 2 if body[at + 3:at + 4] == _BACKSLASH else 1
            else:
                code = 0x7f if target == '?' else ord(target) & 0x1f
                used += 1
        if code == 0:
            return ''.join(out)  # a NUL ends the quoted part
        out.append(body[at:at + used] if code is None else chr(code))
        at += used
    return ''.join(out)


def end_of_ansi_c(text, start):
    """Index of the quote closing a `$'...'` body that starts at `start` (a backslash escapes the next character),
    or -1."""
    at = start
    while at < len(text):
        if text[at] == "'":
            return at
        at += 2 if text[at] == _BACKSLASH else 1
    return -1


def bash_spelling(text):
    """G10's raw half reads this spelling too: CRs dropped, each `$'...'` decoded in place (an unclosed one to the
    end), `$"` read as `"`. Quotes not followed: a `$'` inside other quotes is decoded too, only ever a false
    refusal."""
    source = text.replace('\r', '')
    out = []
    start = 0
    at = source.find('$')
    while at >= 0:
        following = source[at + 1:at + 2]
        if following == "'":
            end = end_of_ansi_c(source, at + 2)
            out.append(source[start:at])
            out.append(ansi_c(source[at + 2:len(source) if end < 0 else end]))
            start = len(source) if end < 0 else end + 1
        else:
            out.append(source[start:at if following == '"' else at + 1])
            start = at + 1
        at = source.find('$', start)
    out.append(source[start:])
    return ''.join(out)


def _end_of_double(text, start):
    """Index after the `"` closing a double-quoted part whose text starts at `start` (a backslash escapes the next
    character, as shlex reads it); len(text) when none closes it."""
    at = start
    while at < len(text):
        if text[at] == '"':
            return at + 1
        at += 2 if text[at] == _BACKSLASH else 1
    return len(text)


def bash_for_shlex(command):
    """guard.py segments() reads this (j510): CRs dropped; each `$'...'` outside quotes as single-quoted decoded text;
    `$"` outside quotes read as `"`. Quotes, backslashes and `#` comments followed as shlex follows them. An unclosed
    `$'` stays as written (shlex fails on it, as before)."""
    source = command.replace('\r', '')
    out = []
    start = 0  # source[start:at] not copied yet
    at = 0
    while at < len(source):
        char = source[at]
        following = source[at + 1:at + 2]
        if char == _BACKSLASH:
            at += 2
        elif char == "'":
            end = source.find("'", at + 1)
            at = len(source) if end < 0 else end + 1
        elif char == '"':
            at = _end_of_double(source, at + 1)
        elif char == '#':  # shlex: a comment to the line's end, wherever outside quotes
            end = source.find('\n', at)
            at = len(source) if end < 0 else end
        elif char == '$' and following == "'":
            end = end_of_ansi_c(source, at + 2)
            if end < 0:
                break
            decoded = ansi_c(source[at + 2:end]).replace("'", "'" + _BACKSLASH + "''")
            out.append(source[start:at] + "'" + decoded + "'")
            at = start = end + 1
        elif char == '$' and following == '"':
            out.append(source[start:at])
            start = at + 1
            at = _end_of_double(source, at + 2)
        else:
            at += 1
    out.append(source[start:])
    return ''.join(out)


def claude_text_refusal(command, home):
    """G10's raw half: the text as written, then as bash spells it (j510: bash_spelling); either naming a file
    refuses. Needs no parse and no guard_windows.py: hook_output runs it first (M4)."""
    command = line_named(command)
    spelled = bash_spelling(command)
    return _text_refusal(command, home) or (None if spelled == command else _text_refusal(spelled, home))


def _text_refusal(command, home):
    """One spelling: the text in pieces (continuations joined; quotes, backticks, cmd's `^` deleted; cut at blanks
    and `;|&<>(),`), then across the pieces (I1: `Join-Path $HOME .claude .credentials.json`)."""
    visible = _HIDDEN.sub('', _CARET_CLASS.sub('[!', _CONTINUATION.sub('', command)))  # T1: `[^...]` kept as `[!...]`
    pieces = [piece for piece in _PIECE_STOPS.split(visible) if piece]
    for piece in pieces:
        kind = claude_file(piece, home)
        if kind:
            return claude_file_refusal(piece, kind)
    plain = [text for piece in pieces for text in _read_as(piece)]
    home_named = bool(_HOME_WORD.search(visible))
    patterns = _home_patterns(home)
    names = [_LEADING_SEPARATORS.sub('', piece) for piece in plain]  # R2: `'~/.claude' + '/.credentials.json'`
    accounts_named = any(patterns.accounts.search(piece) or (home_named and _BARE_ACCOUNTS.search(name))
                         for piece, name in zip(plain, names))
    config_named = accounts_named or any(patterns.root.search(piece) or (home_named and _BARE_FOLDER.search(name))
                                         for piece, name in zip(plain, names))
    for piece, written in zip(plain, names):
        # `Join-Path ~/.claude-accounts a/<name>`: the account's folder may come with the name
        name = _FIRST_FOLDER.sub('', written) if accounts_named else written
        if _SEPARATOR.search(name):
            continue
        if config_named and _BARE_LOGIN.search(name):
            return claude_file_refusal(piece, 'login')
        if config_named and _BARE_HISTORY.search(name):
            return claude_file_refusal(piece, 'history')
        if (home_named or accounts_named) and _BARE_ACCOUNT.search(name):
            return claude_file_refusal(piece, 'account')
    return None


_JOINED_MOST = 512  # the folder's length: a line's every word is joined to it


def _joined_in_accounts(cwd, word):
    """A wildcard folder is no one path; at or in the accounts folder a relative word is joined as written, so that
    `cd ~/.claude-accounts; cat */x` reads as `cat ~/.claude-accounts/*/x` does; else None."""
    if not cwd or len(cwd) > _JOINED_MOST or re.match(r'[/~]|[a-z]:', word, re.I):
        return None
    joined = f'{cwd}/{word}'
    return joined if _ACCOUNTS.search(joined) else None


def _resolved(word, cwd, home):
    """word as an absolute path (slashes), a wildcard in its last segment kept (`*.json` in the folder it runs in);
    None when unknown (a variable, a wildcard folder outside the accounts folder)."""
    from guard_windows import _rooted, _slashed  # words half only, after guard.py loaded it; never the raw half (M4)
    if re.search(r'[$`%]', word):
        return None
    text = _slashed(word)
    cut = text.rfind('/')
    last = text[cut + 1:]
    if not _WILDCARD.search(last):
        return _joined_in_accounts(cwd, text) if _WILDCARD.search(text) else _rooted(text, cwd, home)
    head = text[:cut + 1]
    if _WILDCARD.search(head):
        return _joined_in_accounts(cwd, text)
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


# What an option takes as its next word, per program. Short options: the first letter that takes a value has the rest of
# the word as its value (`-eTrue`), else the next word; ag's and ack's `-C` may go without, so a count is digits.
_COUNTED = 'ABCMjm'
_RG_LETTERS = re.compile(r'^-\w*?([ABCEMTdefgjmrt])(.*)\Z', re.S)
_GREP_LETTERS = re.compile(r'^-\w*?([ABCDdefm])(.*)\Z', re.S)
_ACK_LETTERS = re.compile(r'^-\w*?([ABCm])(.*)\Z', re.S)  # ag, ack
_COUNT_NEXT = re.compile(r'^--(?:(?:after-|before-)?context|max-(?:count|depth|columns)|threads)\Z')
_GREP_NEXT = re.compile(r'^--(?:regexp|file|include|exclude|exclude-dir)\Z')
_RG_NEXT = re.compile(r'^--(?:regexp|file|i?glob|type|type-(?:not|add|clear)|replace|encoding|sort|sortr|colors?|engine|'
                      r'max-filesize|ignore-file|pre|pre-glob)\Z')
_SELECT_NEXT = re.compile(r'^-(?:pattern|include|exclude|context|encoding)\Z', re.I)
_PATTERN_OPTION = re.compile(r'^(?:--(?:regexp|files?)(?:=.*)?|[/-][cg]:.*)\Z', re.S)
_SELECT_PATTERN = re.compile(r'^-pattern(?::|\Z)', re.I)
_PATH_OPTION = re.compile(r'^-(?:literal)?path(?=:|\Z)', re.I)
_OPTION = re.compile(r'^(?:-|/[a-z]\Z)', re.I)
_SELECT = ('select-string', 'sls')


def _letter_of(program, option):
    if program == 'findstr':  # its values are attached
        return None, None
    letters = _RG_LETTERS if program == 'rg' else _GREP_LETTERS if program.endswith('grep') else _ACK_LETTERS
    found = letters.search(option)
    return found.groups() if found else (None, None)


def _gives_pattern(program, option):
    if program in _SELECT:
        return bool(_SELECT_PATTERN.search(option))
    return bool(_PATTERN_OPTION.search(option)) or _letter_of(program, option)[0] in ('e', 'f')


def _takes_next(program, option, following):
    if program in _SELECT:
        return bool(_SELECT_NEXT.search(option))
    letter, attached = _letter_of(program, option)
    number = bool(re.match(r'[0-9]+\Z', following))
    if letter:
        return attached == '' and (letter not in _COUNTED or number)
    return bool((_RG_NEXT if program == 'rg' else _GREP_NEXT).search(option)) or (
        number and bool(_COUNT_NEXT.search(option)))


def _not_folders(program, words):
    """Where a search's words hold options, their values and its pattern, which are no folders: run in the accounts
    folder, `rg -t md token a/skills` would read `md` and `token` as accounts. A first word with no folder after it is
    judged as one: the search reads the folder it runs in."""
    found = set()
    end = words.index('--') if '--' in words else -1
    options = len(words) if end < 0 else end
    pattern_due = not any(_gives_pattern(program, word) for word in words[:options])
    pattern, folder_named, at = -1, False, 0
    while at < len(words):
        word = words[at]
        if at == end:
            pass
        elif at < options and _OPTION.search(word):
            if not _PATH_OPTION.search(word):
                found.add(at)
            else:
                folder_named = True
                at += ':' not in word  # past the folder
            if at + 1 < options and _takes_next(program, word, words[at + 1]):
                at += 1
                found.add(at)
        elif pattern_due:
            pattern, pattern_due = at, False
        else:
            folder_named = True
        at += 1
    if folder_named and pattern >= 0:
        found.add(pattern)
    return found


def _searched_root(argv, cwd, home, may_name):
    """M2: (word, kind) of the word naming the home config folder (login) or its `backups` (account) in a recursive
    search (grep -r, rg, findstr /s...), or None. may_name(word): False = word, its folder and home cannot form
    either (claude_words_refusal)."""
    program = _program(argv[0])
    if program not in _RECURSIVE_SEARCHES:
        return None
    flag = _RECURSIVE_SEARCHES[program]
    if flag and not any(flag.search(word) for word in argv[1:]):
        return None
    patterns = _home_patterns(home)
    skipped = _not_folders(program, argv[1:])
    # a folder added at the end: a pattern alone is no `backups` folder (`cd ~/.claude && ls | rg backups`)
    no_folder = _not_folders(program, [*argv[1:], '.'])
    for index, word in enumerate(argv[1:]):
        if not may_name(word):
            continue
        root = patterns.main_root if index in skipped and not _ACCOUNTS.search(word) else patterns.root
        paths = [word, *(_resolved(reading, cwd, home) for reading in opened(word))]
        texts = [text for path in paths if path is not None for text in _read_as(path)]
        if any(root.search(text) for text in texts):
            return word, 'login'
        if index not in no_folder and any(patterns.backups.search(text) for text in texts):
            return word, 'account'
    return None


_CLAUDE_NAMED = re.compile('claude', re.I)


def names_claude(text):
    """j441: every claude_file and root (_home_patterns) match needs _FOLDER, _CONFIG_VARIABLE or `.claude` in the
    text, so this match (same re.I folding). _rooted joins folder, word and home with a separator between; _folded
    only drops segments and trailing dots and spaces: none of the three naming 'claude' = no G10 refusal."""
    return bool(text) and bool(_CLAUDE_NAMED.search(text))


_FILE_HINT = re.compile(r'creden|histor|\.jso|[*?\[]', re.I)


def file_hint(text):
    """j477: every G10 file name contains one of these fragments or a wildcard."""
    return bool(text) and bool(_FILE_HINT.search(text))


def folder_named_after(argv, before, after, named, home, test=names_claude):
    """j441: carry a folder fact across windows_location in O(argv + home):
    the same folder keeps `named`; a short one (home, the target, a drive and the target) is scanned; a longer one is
    `before`, `/` and the target (_rooted never folds): `named` or an argv word. May say True extra, never False
    wrongly (`named` likewise)."""
    if after is before:
        return named
    if not after:
        return False
    if len(after) <= len(home or '') + sum(len(word) for word in argv) + 2:
        return test(after)
    return named or any(test(word) for word in argv)


def _word_readings(word):
    """opened(word), and of each part a `;` or `,` cuts (curl's `@file;type=x`)."""
    parts = re.split('[;,]', word) if names_on() else [word]
    return dict.fromkeys(name for part in ([word] if len(parts) == 1 else [word, *parts]) if part
                         for name in opened(part))


_REDIRECTED = re.compile(r"""[<>][&|]?[ \t]*((?:'[^']*'|"[^"]*"|[^\s;|&<>()'"])+)""")
_TARGET_NAMED = re.compile(r'creden|histor|\.claude|claude~', re.I)
TARGETS_MOST = 64  # each is resolved against every folder of the line


def redirect_targets(command):
    """The targets of a line's redirections (every parse drops them from the words) that may name a G10 file, the ones
    holding part of its name first, then TARGETS_MOST wildcards (a program's `-> list[str]` is one here)."""
    found = dict.fromkeys(re.sub('[\'"]', '', target) for target in _REDIRECTED.findall(command))
    named = [target for target in found if any(_TARGET_NAMED.search(name) for name in opened(target))]
    return named + [target for target in found if _WILDCARD.search(target) and target not in named][:TARGETS_MOST]


def claude_redirect_refusal(targets, cwd, home):
    """G10 on redirect_targets() from the folder a command runs in (cmd's `more < ..\\x`); too many: refused unread."""
    if len(targets) > 2 * TARGETS_MOST:
        return claude_file_refusal(targets[0], 'login')
    return claude_words_refusal(['<', *targets], cwd, home) if targets else None


def claude_words_refusal(argv, cwd, home, folder_named=None, folder_hint=None):
    """G10's words half: a command's words past its program, resolved against the folder it runs in (`cd ~/.claude;
    cat x`); a bare word is no path (M6); a recursive search of the home config folder names the login file (M2).
    folder_named: whether cwd holds 'claude' (judge carries it across cds, j441); None = scan cwd. A word whose
    folder, text and (`~` only) home hold no 'claude' is skipped (names_claude). The same segment argument
    applies to file fragments (j477), after checking recursive roots separately. Missing hint = use the old path."""
    if folder_named is None:
        folder_named = names_claude(cwd)
    home_named = names_claude(home)

    def odd(word):  # its ANSI spelling may name one
        return names_on() and not word.isascii()

    def may_name(word):
        return folder_named or names_claude(word) or (home_named and word.startswith('~')) or odd(word)

    searched = _searched_root(argv, cwd, home, may_name)
    if searched is not None:
        return claude_file_refusal(*searched)
    for word in argv[1:]:
        if _BARE_WORD.search(word) or not may_name(word):
            continue
        if folder_hint is False and not odd(word) and not file_hint(word) and not (
                word.startswith('~') and file_hint(home)):
            continue
        for reading in _word_readings(word):
            full = None if _BARE_WORD.search(reading) else _resolved(reading, cwd, home)
            kind = claude_file(full, home) if full else None
            if kind:
                return claude_file_refusal(word, kind)
    return None
