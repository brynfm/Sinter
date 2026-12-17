"""The plain-read test (one reader piped only into filters; a filter word naming the requests folder, however spelled:
8.3 name, glob, class, brace, is no plain read) and bash unquoting: Codex's C10 and its forms use them
(guard_codex.py, guard_codex_forms.py). guard.py loads this file by path after guard_claudefiles.py: a copy missing
or lacking _plain_read or _bash_unquoted refuses every call. Imports nothing of guard.py's; guard_claudefiles.py's helpers come from
sys.modules, where guard.py put it (never the cwd)."""
import bisect
import re

from guard_claudefiles import (
    _HIDDEN, _WILDCARD, _class_ends, _glob_matches, _program, _tokens_of, ansi_c, end_of_ansi_c)


_REQUESTS_NAME = ('requests', re.compile(r'^reques~\d+\Z'))
_BACKSLASH = chr(92)
# JavaScript's whitespace (its `\s`, `trim()`), a regex class body: splits and trims as the Claude mod's port does (U5).
_JS_SPACE = r'\t\n\v\f\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff'
_JS_BLANK = re.compile(rf'[{_JS_SPACE}]')
_BLANKS = re.compile(rf'[{_JS_SPACE}\x85]+')
_PARTS = re.compile(rf'''[{_JS_SPACE}\x85'"`=:/\\(),;|&<>{{}}+\[\]]+''')  # where a program's text or an option ends a path
_PATH_WORD = re.compile(r'[/\\]|[A-Za-z]:')  # a separator or a drive colon (V1, V2)
_READERS = frozenset({
    'cat', 'head', 'tail', 'less', 'more', 'ls', 'dir', 'wc', 'stat', 'du', 'grep', 'egrep', 'fgrep', 'zgrep', 'jq',
    'diff', 'cmp', 'md5sum', 'sha1sum', 'sha256sum', 'type', 'findstr', 'get-content', 'gc', 'get-childitem', 'gci',
    'get-item', 'gi', 'test-path', 'select-string', 'sls', 'get-filehash', 'format-hex'})
_FIND_ACTIONS = re.compile(r'^-(?:exec|execdir|ok|okdir|delete|fprint0?|fprintf|fls)\Z')
# Only shape what a pipe hands them; with no script block (_BREAKS) or output option none writes.
_FILTERS = frozenset({
    'sort', 'uniq', 'sort-object', 'select-object', 'select', 'format-table', 'ft', 'format-list', 'fl', 'format-wide',
    'fw', 'measure-object', 'measure', 'convertfrom-json', 'out-string', 'where-object', 'where', '?', 'cut', 'tr', 'nl',
    'rev', 'fold', 'column', 'wc', 'head', 'tail', 'jq', 'grep', 'egrep', 'fgrep', 'findstr', 'select-string', 'sls'})
_BREAKS = re.compile(r'[;&<>`(){}\r\n]')
_OUTPUT_OPTION = re.compile(r'^(?:-[a-z]*o|-O|--(?:o|l|pa|pr))')  # -o in a cluster (`-ro`), -Out*, --o=; not -Force


# A name spelled with classes or braces (`s[e]ssion-roles`, `[rR]equests`, `r{e,x}quests`).
# Matched on the set of the name's positions reached (bits), each brace alternative from its group's start set: never
# expanded, linear. The first letter pinned: a literal or a class holding no other letter; a `*` there matches only
# empty. Called on a lowercase part.
_SPELLING = re.compile(r'[\[{]')
_LETTERS = 'abcdefghijklmnopqrstuvwxyz'
_LITERAL, _OPEN, _COMMA, _CLOSE, _RANGE, _ANY, _SPLIT = range(7)


def _pins(token, letter):
    return all(token(other) == (other == letter) for other in _LETTERS)


def _advanced(states, token, name, pinned=True):
    """pinned False: a brace range at the first letter (review M1: Bash expands it to words)."""
    if token == '*':
        later = states & ~1
        return states if later == 0 else (states & 1) | ((1 << (len(name) + 1)) - (later & -later))
    following = 0
    bits = states & ((1 << len(name)) - 1)
    while bits:  # the set positions only
        low = bits & -bits
        bits ^= low
        at = low.bit_length() - 1
        if token(name[at]) and (at > 0 or not pinned or _pins(token, name[0])):
            following |= low << 1
    return following


_BRACE_MARKS = re.compile(r'[{},]')
_DOUBLE_DOTS = re.compile(r'(?=\.\.)')


def _in_classes(part):
    """The (start, close) of each closed class, as _glob_parts reads them."""
    spans, ends, at = [], _class_ends(part), part.find('[')
    while at >= 0:
        first = at + 1
        if part[first:first + 1] in ('!', '^'):
            first += 1
        if part[first:first + 1] == ']':
            first += 1
        close = ends[first] if first < len(part) else -1
        if close < 0:
            at = part.find('[', at + 1)
        else:
            spans.append((at, close))
            at = part.find('[', close + 1)
    return spans


def _brace_roles(part, classes=False):
    """Brace roles, by regex (a per-character loop is slow here): each `{` paired by one stack; a pair with a
    comma of its own alternates (_OPEN, _COMMA, _CLOSE), one holding `..` is a range (`{a..e}`: a class) or else `*`
    (_ANY); any other brace is literal; a comma outside every pair ends a list item (_SPLIT). Returns (marks in order,
    roles by index, close_at by index)."""
    marks = [match.start() for match in _BRACE_MARKS.finditer(part)]
    if classes:  # `{ } ,` inside a closed class are members, literal (`[s,]ession-roles`)
        spans = _in_classes(part)
        starts = [start for start, _ in spans]
        marks = [at for at in marks
                 if not ((index := bisect.bisect_right(starts, at) - 1) >= 0 and spans[index][1] >= at)]
    close_at, owner, commas, opened = {}, {}, {}, []
    for at in marks:
        char = part[at]
        if char == '{':
            opened.append(at)
        elif char == '}':
            if opened:
                close_at[opened.pop()] = at
        elif opened:
            owner[at] = opened[-1]
            commas[opened[-1]] = commas.get(opened[-1], 0) + 1
        else:
            owner[at] = -1
    roles = {}
    for at, group in owner.items():
        roles[at] = _COMMA if group in close_at else _SPLIT  # no pair encloses a split (none holds an unpaired `{`)
    dots = [match.start() for match in _DOUBLE_DOTS.finditer(part)] if '..' in part else []
    for at, close in close_at.items():
        if commas.get(at):
            roles[at], roles[close] = _OPEN, _CLOSE
            continue
        first = bisect.bisect_left(dots, at + 1)
        if first < len(dots) and dots[first] <= close - 2:  # a `..` inside
            roles[at] = _RANGE if close == at + 5 and part[at + 2:at + 4] == '..' else _ANY
    return marks, roles, close_at


def _range_token(start, end):
    low, high = min(start, end), max(start, end)
    return lambda char: low <= char <= high


def _spells(part, name):
    if name[0] not in part and '..' not in part:
        return False  # a pinned first letter is written out or a range: most parts unparsed
    if _spells_by(part, name, _brace_roles(part)):
        return True
    return '[' in part and bool(_BRACE_MARKS.search(part)) and _spells_by(part, name, _brace_roles(part, True))


def _spells_by(part, name, brace_roles):
    marks, roles, close_at = brace_roles
    frames = []  # per open group: its start set, then the set its finished alternatives reach
    whole = 1 << len(name)
    states, run_start, skip_to = 1, 0, -1

    def run(states, end):
        if end <= run_start or states == 0:
            return states
        for token in _tokens_of(part[run_start:end]):
            states = _advanced(states, token, name)
            if states == 0:
                break
        return states
    for at in marks:
        role = roles.get(at, _LITERAL)
        if role == _LITERAL or at <= skip_to:
            continue
        states = run(states, at)
        run_start = at + 1
        if role == _SPLIT:
            if states & whole:
                return True
            states = 1  # frames are empty here
        elif role == _OPEN:
            frames += [states, 0]
        elif role == _COMMA:
            frames[-1] |= states
            states = frames[-2]
        elif role == _CLOSE:
            states |= frames.pop()
            frames.pop()
        else:
            token = _range_token(part[at + 1], part[at + 4]) if role == _RANGE else '*'
            states = _advanced(states, token, name, role != _RANGE)
            skip_to = close_at[at]
            run_start = skip_to + 1
    return bool(run(states, len(part)) & whole)


def _spells_short(lower, name, short):
    """G5: an 8.3 name spelled with classes or braces (`{dashbo~1,x}`), any `~digits` read as `~1`."""
    short_name = name[:6] + '~1'
    return '~' in lower and bool(short.match(short_name)) and _spells(re.sub(r'~\d+', '~1', lower), short_name)


def _request_named(segment, name, short, spelled=False):
    """spelled (j452): a segment holding a class or brace may spell the name."""
    lower = segment.lower()
    return (lower == name or bool(short.match(lower))
            or (spelled and bool(_SPELLING.search(lower))
                and (_spells(lower, name) or _spells_short(lower, name, short)))
            or (bool(_WILDCARD.search(lower)) and lower[:1] == name[0] and _glob_matches(lower, name)))


_ITEM_MARKS = re.compile(r'[,\]]')


def _list_items(word):
    """A word cut into list items at commas outside brace pairs, a trailing unpaired `]` dropped."""
    items, start = [], 0
    splits = [at for at, role in _brace_roles(word)[1].items() if role == _SPLIT] if ',' in word else []
    for end in sorted(splits) + [len(word)]:
        item = word[start:end]
        items.append(item[:-1] if item.endswith(']') and item.count(']') > item.count('[') else item)
        start = end + 1
    return items


def _js_trimmed(text):
    """JavaScript's trim(), by hand: a regex end anchor is quadratic."""
    start, end = 0, len(text)
    while start < end and _JS_BLANK.match(text[start]):
        start += 1
    while end > start and _JS_BLANK.match(text[end - 1]):
        end -= 1
    return text[start:end]


_GLOB_PART = re.compile(r'[*?]')


def _name_in(part, name, spelled, plain):
    """Whether a part names the folder; `plain`: a part holding `*` or `?` (a glob such as a regex's `\\s*`) is no name."""
    return not (plain and _GLOB_PART.search(part)) and _request_named(part.rstrip('. '), *name, spelled)


def _holds_part(text, name, plain=False):
    return any(_name_in(part, name, False, plain) for part in _PARTS.split(text))


_SPELLED_PARTS = re.compile(rf'''[{_JS_SPACE}\x85'"`=:/\\();|&<>+]+''')  # j452: _PARTS but `[ ] { } ,` kept whole
_SPELLED_GLOB_CHAR = re.compile(r'[*?\[{]')


def _spelled_part_names(part, name, plain):
    return (_name_in(part, name, True, plain)
            or (bool(_ITEM_MARKS.search(part))
                and any(item != part and _name_in(item, name, True, plain) for item in _list_items(part))))


def _holds_spelled_part(text, name, plain=False):
    """j452: a part holding a glob, class or brace may name it, whole or as list items (M2)."""
    return bool(_SPELLED_GLOB_CHAR.search(text)) and any(
        _SPELLED_GLOB_CHAR.search(part) and _spelled_part_names(part, name, plain) for part in _SPELLED_PARTS.split(text))


def _reads(program, words):
    if program == 'find':
        return not any(_FIND_ACTIONS.search(word) for word in words)
    if program == 'rg':
        return not any(word.startswith('--pre') for word in words)
    return program in _READERS


def _plain_read(command, inside_folder):
    """One reader piped only into filters. U1: no continuation joined, whatever the shell: an inner line end refuses."""
    line = _js_trimmed(command)  # S6: a trailing line end is no second line
    return not _BREAKS.search(line) and _pipeline_reads(_HIDDEN.sub('', line), inside_folder)


def _pipeline_reads(line, inside_folder):
    stages = line.split('|')
    if inside_folder and len(stages) > 1:
        return False
    for at, stage in enumerate(stages):
        words = _BLANKS.split(_js_trimmed(stage))  # JavaScript's blanks and U+0085, as the Claude mod splits
        program = _program(words[0]) if words[0] else ''
        if not program or any(_OUTPUT_OPTION.match(word) for word in words[1:]):
            return False
        if at == 0 and not _reads(program, words[1:]):
            return False
        if at > 0 and (program not in _FILTERS or any(
                _PATH_WORD.search(word) or _holds_part(word, _REQUESTS_NAME)
                or _holds_spelled_part(word, _REQUESTS_NAME) for word in words[1:])):
            return False
    return True


def _bash_unquoted(text):
    """ansic.ts unquoted (j509 FR-I3): quotes removed as bash does, `$'...'` decoded; outside quotes `\\x` -> `x`;
    in `"..."` only `\\$ \\` \\" \\\\` lose the backslash."""
    out = []
    at = 0
    while at < len(text):
        char, following = text[at], text[at + 1:at + 2]
        if char == "'" or (char == '$' and following == "'"):
            end = text.find("'", at + 1) if char == "'" else end_of_ansi_c(text, at + 2)
            stop = len(text) if end < 0 else end
            body = text[at + 1 if char == "'" else at + 2:stop]
            out.append(body if char == "'" else ansi_c(body))
            at = stop + 1
        elif char == '"' or (char == '$' and following == '"'):
            at += 1 if char == '"' else 2
            while at < len(text) and text[at] != '"':
                pair = text[at] == _BACKSLASH and text[at + 1:at + 2] in ('$', '`', '"', _BACKSLASH)
                out.append(text[at + 1 if pair else at])
                at += 2 if pair else 1
            at += 1
        else:
            out.append(following if char == _BACKSLASH else char)
            at += 2 if char == _BACKSLASH else 1
    return ''.join(out)
