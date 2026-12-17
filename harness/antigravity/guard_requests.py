"""Command guard G11 for Antigravity (j422, j437), split from guard.py (j436): only the user raises a paid cap.
guard.py loads this file by path after guard_claudefiles.py and re-exports its public names. Imports nothing of
guard.py's; guard_claudefiles.py's helpers come from sys.modules, where guard.py put it (never the cwd)."""
import bisect
import re

from guard_claudefiles import (
    _CONTINUATION, _HIDDEN, _WILDCARD, _class_ends, _folded, _glob_matches, _program, _tokens_match, _tokens_of,
    ansi_c, end_of_ansi_c)


# G11 (j422): only the user raises a paid cap. Port of mods/guard/hooks/requests.ts (its header holds the rule): same
# matching, same lists, same texts. The whole line, before any parse: a line naming a board's request folder
# (.claude/session-roles/dashboard/requests/) runs only as plain reads (chained with each other, no cd: the folder
# only; the budget file: one plain read); no `sessions.py pi models budget` or `apply`. The budget half reads a regex
# call's raw-string escapes first (`re.<fn>(r'...'` only); a heredoc body's `session-roles` glob counts only beside a dashboard or requests
# part.
# Accepted false refusals and blind spots: requests.ts header (j452: names spelled with classes or braces, _spells).
CAP_TAIL = ("A paid spending cap is raised only by the user, from the board's Set cap control or their own terminal; "
            "nothing to work around.")
REQUEST_LINE_TEXT = ("names a board's request folder (.claude/session-roles/dashboard/requests/) other than in plain "
                     "reads (readers such as cat, ls or Get-Content, piped only into filters, chained only with each "
                     "other; no redirect or cd); a Set cap request there raises a paid spending cap.")
BUDGET_TEXT = "runs `sessions.py pi models budget` or `pi models apply`, which set a paid spending cap."
# j437: Pi's budget file, {pi_state}/models.json (requests.ts header: what counts, what it is blind to). Antigravity has
# no file-tool hook: the shell half only. Blind, as the mod, to deleting or moving the whole state folder (`rm -rf
# <state>`, `Remove-Item -Recurse`, `mv <state> x`, `ls | xargs rm` from inside it).
BUDGET_FILE_LINE_TEXT = ("names Sinter's Pi budget file ({pi_state}/models.json, each provider's paid monthly cap) other "
                         "than in one plain read (one reader such as cat, ls or Get-Content, piped only into filters, no "
                         "redirect or chain).")
PI_CAP_TAIL = "A Pi cap is set from a terminal with `sessions.py pi models budget`, which the user runs; nothing to work around."
_NO_SHORT = re.compile(r'(?!)')  # `pi` and the state folders have no 8.3 name
_MODELS_NAME = ('models.json', re.compile(r'^models~\d+\.jso\Z'))
_PI_NAME = ('pi', _NO_SHORT)
_STATE_NAMES = (('sinter', _NO_SHORT), ('cide', _NO_SHORT))
_STATE_ROWS = tuple((state, _PI_NAME) for state in _STATE_NAMES)
_PI_STATE_WORD = re.compile(r'(?:SINTER|CIDE)_PI_STATE', re.I)
_ROLES_NAME = ('session-roles', re.compile(r'^sessio~\d+\Z'))
_REQUESTS_NAME = ('requests', re.compile(r'^reques~\d+\Z'))
_DASHBOARD_NAME = ('dashboard', re.compile(r'^dashbo~\d+\Z'))
_REQUEST_NAMES = (_ROLES_NAME, _DASHBOARD_NAME, _REQUESTS_NAME)  # each with its 8.3 name
_PATH_STOPS = re.compile(r'[/\\=:]+')
_BACKSLASH = chr(92)
_COMMAND_STOPS = re.compile(r'[;|&\r\n]+')
_WORD_CHAR = re.compile(r'\w', re.ASCII)
_SESSIONS_SHORT = re.compile(r'(?:^|[/\\])sessio~\d+\.py\Z')
_SHOWN_MAX = 200
_LINE_BREAK = re.compile(r'\r?\n')
_MAX_LINE = 64 * 1024
# JavaScript's whitespace (its `\s`, `trim()`), a regex class body: G11 splits and trims as requests.ts does (U5).
_JS_SPACE = r'\t\n\v\f\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff'
_JS_BLANK = re.compile(rf'[{_JS_SPACE}]')
_BLANKS = re.compile(rf'[{_JS_SPACE}\x85]+')
_G11_PIECE_STOPS = re.compile(rf'[{_JS_SPACE}\x85;|&<>(),+\[\]]+')  # requests.ts PIECE_STOPS; G10's stays
_BUDGET_WORD_STOPS = re.compile(rf'[{_JS_SPACE}\x85;|&<>()+]+')  # requests.ts BUDGET_WORD_STOPS: `[ ] { } ,` kept
_LIST_STOPS = re.compile(r'[\[\]{},]+')
_MAYBE_MODELS = re.compile(r'models|[*?\[{]', re.I)  # no unit can be `models.json` without one
_PARTS = re.compile(rf'''[{_JS_SPACE}\x85'"`=:/\\(),;|&<>{{}}+\[\]]+''')  # where a program's text or an option ends a path
# A path built at run time: a variable, a substitution, a brace, a join, a glob, a cmd `%VAR%` (V3: a lone `%` is not).
_RUN_TIME = re.compile(rf'[$`{{+*?[]|[@!]\(|%[^%{_JS_SPACE}]+%')  # G5: an extglob group too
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


def requests_refusal(shown):
    return f'guard G11: `{shown}` {REQUEST_LINE_TEXT} {CAP_TAIL}'


def _shown_line(command):
    first = _LINE_BREAK.split(command.strip(), 1)[0]
    return first[:_SHOWN_MAX] + '...' if len(first) > _SHOWN_MAX else first


def _line_refusal(command):
    return requests_refusal(_shown_line(command))


# j452 (requests.ts spells): a name spelled with classes or braces (`s[e]ssion-roles`, `[rR]equests`, `r{e,x}quests`).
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
    """requests.ts inClasses (review I1): the (start, close) of each closed class, as _glob_parts reads them."""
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
    """requests.ts braceRoles, by regex (a per-character loop is slow here): each `{` paired by one stack; a pair with a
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


def _request_segments(text):
    """Windows drops a name's trailing dots and spaces (`requests./a.json`)."""
    return [part for part in (piece.rstrip('. ') for piece in _PATH_STOPS.split(_folded(text))) if part]


def _mention_ends(segments_, names=_REQUEST_NAMES, spelled=False):
    """Where each run of names (the folder's three by default) ends in segments_."""
    size = len(names)
    return [at + size - 1 for at in range(len(segments_) - size + 1)
            if all(_request_named(segments_[at + offset], *names[offset], spelled) for offset in range(size))]


def _in_request_folder(path):
    return path is not None and bool(_mention_ends(_request_segments(path)))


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
    """`sessions.py`, then `pi`, `models` and at once `budget` or `apply`, in one command; linear."""
    for line in _COMMAND_STOPS.split(visible):
        wanted = -1  # no sessions.py yet; 0: wants pi; 1: wants models; 2: the next word decides
        for word in _G11_PIECE_STOPS.split(line):
            bare = _trimmed(word)
            if not bare:
                continue  # `--`, a lone mark: argparse reads on
            if wanted < 0:
                wanted = 0 if _sessions_script(bare) else -1
            elif wanted == 2:
                if bare in ('budget', 'apply'):
                    return f'guard G11: `{line.strip()}` {BUDGET_TEXT} {CAP_TAIL}'
                wanted = 1 if bare == 'pi' else 0  # any other word resets (R7: `pi models list --apply`)
            elif bare == ('pi' if wanted == 0 else 'models'):
                wanted += 1
    return None


def _push_segments(word, into):
    """A word's segments onto into, `.` and `..` folded within the word by a stack."""
    start = len(into)
    for raw in _PATH_STOPS.split(word):
        if raw == '..':
            if len(into) > start:
                into.pop()
            continue
        part = raw.rstrip('. ')
        if part:
            into.append(part)


_SPELLED_PIECE_STOPS = re.compile(rf'[{_JS_SPACE}\x85;|&<>()+]+')  # j452: `,` and brackets kept: classes, braces


_ITEM_MARKS = re.compile(r'[,\]]')


def _list_items(word):
    """requests.ts listItems (review M2): cut at commas outside brace pairs, a trailing unpaired `]` dropped."""
    items, start = [], 0
    splits = [at for at, role in _brace_roles(word)[1].items() if role == _SPLIT] if ',' in word else []
    for end in sorted(splits) + [len(word)]:
        item = word[start:end]
        items.append(item[:-1] if item.endswith(']') and item.count(']') > item.count('[') else item)
        start = end + 1
    return items


def _holds_run(visible, spelled=False):
    """U3: `dashboard` then `requests` alone (`session-roles` may be built at run time); M2: spelled, as list items too."""
    segments_ = []
    for word in (_SPELLED_PIECE_STOPS if spelled else _G11_PIECE_STOPS).split(visible):
        _push_segments(word, segments_)
    if _mention_ends(segments_, _REQUEST_NAMES[1:], spelled):
        return True
    if not spelled or not _ITEM_MARKS.search(visible):
        return False
    items = []
    for word in _SPELLED_PIECE_STOPS.split(visible):
        for item in _list_items(word):
            _push_segments(item, items)
    return bool(_mention_ends(items, _REQUEST_NAMES[1:], True))


# j472: requests.ts alternativeRun. Carry positions in one literal run through brace arms and simple @(a|b)
# choices. Merge only at a close, with no recursion or expansion.
_CHOICE = re.compile(rf'@\(([^(){{}}{_JS_SPACE}\x85;,&<>]+)\)')
_CHOSEN_NAME = re.compile(r'\{[^{}]*(?:dashboard|requests)')  # unrelated choices leave dot folding alone
_RUN = 'dashboard/requests'
_RUN_END = 1 << len(_RUN)
_RUN_SLASH = 1 << _RUN.index('/')
_RUN_MASKS = {ch: sum(1 << i for i, letter in enumerate(_RUN) if ch == letter) for ch in set(_RUN)}


def _alternative_run(visible):
    if '{' not in visible and '@(' not in visible:
        return False
    text = visible.lower()
    if 'dashboard' not in text or 'requests' not in text:
        return False

    def choice(match):
        group = match[1]
        return '{' + group.replace('|', ',') + '}' if '|' in group else match[0]

    for word in _SPELLED_PIECE_STOPS.split(_CHOICE.sub(choice, text)):
        if ',' not in word or 'dashboard' not in word or 'requests' not in word or not _CHOSEN_NAME.search(word):
            continue
        roles = _brace_roles(word)[1]
        if _OPEN not in roles.values():
            continue
        frames = []
        states = 1
        for at, char in enumerate(word):
            role = roles.get(at)
            if role == _OPEN:
                frames.append([states, 0])
            elif role == _COMMA:
                frames[-1][1] |= states
                states = frames[-1][0]
            elif role == _CLOSE:
                states |= frames.pop()[1]
            elif char in '/\\':
                if states & _RUN_END:
                    return True
                states = 1 | ((states & _RUN_SLASH) << 1) | (states & (_RUN_SLASH << 1))
            else:
                states = 1 if char in '=:' else (states & _RUN_MASKS.get(char, 0)) << 1
        if states & _RUN_END:
            return True
    return False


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
    """requests.ts nameIn: `plain`: a part holding `*` or `?` (a glob such as a regex's `\\s*`) is no name."""
    return not (plain and _GLOB_PART.search(part)) and _request_named(part.rstrip('. '), *name, spelled)


def _holds_part(text, name, plain=False):
    return any(_name_in(part, name, False, plain) for part in _PARTS.split(text))


_SPELLED_PARTS = re.compile(rf'''[{_JS_SPACE}\x85'"`=:/\\();|&<>+]+''')  # j452: _PARTS but `[ ] { } ,` kept whole


def _spelled_part_names(part, name, plain):
    return (_name_in(part, name, True, plain)
            or (bool(_ITEM_MARKS.search(part))
                and any(item != part and _name_in(item, name, True, plain) for item in _list_items(part))))


def _holds_spelled_part(text, name, plain=False):
    """j452: a part holding a glob, class or brace may name it, whole or as list items (M2)."""
    return bool(_SPELLED_GLOB_CHAR.search(text)) and any(
        _SPELLED_GLOB_CHAR.search(part) and _spelled_part_names(part, name, plain) for part in _SPELLED_PARTS.split(text))


_HEREDOC_WORD = re.compile(r'(?<!<)<<(?!<)-?[ \t]*\\?([A-Za-z0-9_][A-Za-z0-9_.-]*)')


def _heredoc_split(text):
    """requests.ts heredocSplit: Bash heredoc bodies by lines, (outside, bodies); a body ends at a line whose trimmed
    text is its word; unterminated: no body."""
    if '<<' not in text:
        return text, ''
    lines = text.split('\n')
    in_body = [False] * len(lines)
    words, start = [], 0
    for at, line in enumerate(lines):
        if not words:
            words = [match.group(1) for match in _HEREDOC_WORD.finditer(line)]
            start = at + 1
        elif _js_trimmed(line) == words[0]:
            in_body[start:at] = [True] * (at - start)
            words.pop(0)
            start = at + 1
    outside = [line for at, line in enumerate(lines) if not in_body[at]]
    bodies = [line for at, line in enumerate(lines) if in_body[at]]
    return '\n'.join(outside), '\n'.join(bodies)


# requests.ts globsBeforeStopsMarked (j449): a glob right before `=` or `:` names no folder (a regex's `\s*=`); marked
# with quotes kept, the mark first so _request_named turns it down unparsed. Linear: one split, skipped without both.
# A line stripping that `=`/`:` at run time (`tr -d =`, `${q%=}`): ruled blind spot, requests.ts header (j449 I1).
_NAME_ENDS = re.compile(rf'''([{_JS_SPACE}\x85'"`=:/\\(),;|&<>{{}}+\[\]^\u2018-\u201f]+)''')  # _PARTS, ^, smart quotes
_GLOB_CHAR = re.compile(r'[*?]')  # `[` is a stop: a piece holds no class
# j452: the same on parts keeping `[ ] { } ,` whole, for a glob, class or brace (`s[e]ssion-roles=`).
_SPELLED_NAME_ENDS = re.compile(rf'''((?:[{_JS_SPACE}\x85'"`=:/\\();|&<>+\u2018-\u201f]|(?<!\[)\^)+)''')  # M3: `[^` kept
_SPELLED_GLOB_CHAR = re.compile(r'[*?\[{]')
_SPELLED_HIDDEN = re.compile('[\'"`\u2018-\u201f]|(?<!\\[)\\^')  # _HIDDEN but a caret opening a class: negation
_NAME_END_CHAR = re.compile(r'[=:]')
_NOT_A_NAME = '\x00'


def _globs_before_stops_marked(joined, ends=_NAME_ENDS, glob=_GLOB_CHAR):
    if not glob.search(joined) or not _NAME_END_CHAR.search(joined):
        return joined
    pieces = ends.split(joined)
    for at in range(0, len(pieces) - 1, 2):
        if pieces[at + 1][:1] in ('=', ':') and glob.search(pieces[at]):
            pieces[at] = _NOT_A_NAME + pieces[at]
    return ''.join(pieces)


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


_CHAIN_BREAKS = re.compile(r'[<>`(){}\r\n]')
_CHAIN_STOPS = re.compile(r'&&|\|\||;')


def _read_only_chain(command, inside_folder):
    """requests.ts readOnlyChain (the request folder only): commands cut at `&&`, `||`, `;`, each a plain read; no
    other break, no lone `&`; no cd (a persisted cd would move later calls into the folder)."""
    line = _js_trimmed(command)
    if _CHAIN_BREAKS.search(line):
        return False
    commands = _CHAIN_STOPS.split(_HIDDEN.sub('', line))
    if any('&' in part for part in commands):
        return False
    return all(_pipeline_reads(part, inside_folder) for part in commands)


def _pipeline_reads(line, inside_folder):
    stages = line.split('|')
    if inside_folder and len(stages) > 1:
        return False
    for at, stage in enumerate(stages):
        words = _BLANKS.split(_js_trimmed(stage))  # U5: JavaScript's blanks and U+0085, as requests.ts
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


_MEMBER_KINDS = ':=.'


def _posix_classes_as_any(word):
    """j437 N1 (requests.ts posixClassesAsAny): each bracket class holding a POSIX member (`[:name:]`, `[=x=]`,
    `[.x.]`), negated or not, as `?`, before `:`/`=` cut the word; an unclosed class stays as is. Linear: member ends
    from one backward table per kind; a failed scan marks its plain positions, so a later scan reaching one fails."""
    if '[' not in word:
        return word
    length = len(word)
    member_ends = []
    for kind in _MEMBER_KINDS:
        following = [-1] * (length + 1)  # first `kind]` at or after each index
        for at in range(length - 2, -1, -1):
            following[at] = at if word[at] == kind and word[at + 1] == ']' else following[at + 1]
        member_ends.append(following)
    failed = bytearray(length)

    def class_end(start):
        """End (after `]`) of the class opening at start and whether it holds a member; -1 when unclosed."""
        at = start + 1
        if at < length and word[at] in '!^':
            at += 1
        if at < length and word[at] == ']':
            at += 1
        member = False
        visited = []
        while at < length and not failed[at]:
            visited.append(at)
            char = word[at]
            if char == ']':
                return at + 1, member
            kind = _MEMBER_KINDS.find(word[at + 1]) if char == '[' and at + 1 < length else -1
            close = member_ends[kind][at + 2] if kind >= 0 else -1
            if close >= 0:
                member = True
                at = close + 2
            else:
                at += 1
        for position in visited:
            failed[position] = 1
        return -1, False

    kept = []
    at = 0
    while at < length:
        end, member = class_end(at) if word[at] == '[' else (-1, False)
        if end < 0:
            kept.append(word[at])
            at += 1
        else:
            kept.append('?' if member else word[at:end])
            at = end
    return ''.join(kept)


def _braces_as_star(segment):
    """Bash's brace expansion (requests.ts bracesAsStar): each outermost `{...}` holding `,` or `..` as `*`. Linear."""
    if '{' not in segment:
        return segment
    size = len(segment)
    close_at = [-1] * size
    marks = [0] * (size + 1)  # `,` or `..` starting before each index
    opened = []
    for at, char in enumerate(segment):
        if char == '{':
            opened.append(at)
        elif char == '}' and opened:
            close_at[opened.pop()] = at
        mark = char == ',' or (char == '.' and segment[at + 1:at + 2] == '.')
        marks[at + 1] = marks[at] + (1 if mark else 0)
    kept = []
    at = 0
    while at < size:
        close = close_at[at]
        if close >= 0 and marks[close] > marks[at + 1]:
            kept.append('*')
            at = close + 1
        else:
            kept.append(segment[at])
            at += 1
    return ''.join(kept)


def _budget_unit(text, word, segment):
    """A unit and the names it can be (requests.ts unitOf): (word, wild, state, pi, models, segment); one glob parse.
    segment: its segment's place in the reading; a whole unit and its pieces share one."""
    lower = text.lower()
    wild = bool(_WILDCARD.search(lower))
    tokens = _tokens_of(lower) if wild else None

    def can(name, short):
        return lower == name or bool(short.match(lower)) or (tokens is not None and _tokens_match(tokens, name))
    return word, wild, any(can(*name) for name in _STATE_NAMES), can(*_PI_NAME), can(*_MODELS_NAME), segment


def _budget_units(visible):
    """A reading's units two ways (requests.ts unitsOf): each segment whole, braces as `*`; each cut at `[ ] { } ,`."""
    whole, pieces = [], []
    for word, text in enumerate(_BUDGET_WORD_STOPS.split(visible)):
        segments_ = []
        _push_segments(_posix_classes_as_any(text), segments_)
        for segment in segments_:
            place = len(whole)
            whole.append(_budget_unit(_braces_as_star(segment), word, place))
            for piece in _LIST_STOPS.split(segment):
                part = piece.rstrip('. ')
                if part:
                    pieces.append(_budget_unit(part, word, place))
    return whole, pieces


def _models_count(units, segments):
    """A list's units that can be `models.json` (requests.ts modelsCount): in all, and per segment."""
    by_segment = [0] * segments
    for unit in units:
        if unit[4]:
            by_segment[unit[5]] += 1
    return sum(by_segment), by_segment


def _list_run(units, own, other):
    """j509 F5 (requests.ts listRun): `sinter` or `cide` then `pi` (in one word, or across words when both are plain
    names), and a unit that can be `models.json` elsewhere in the reading: another unit of the run's list, or one of
    the other list in neither of the run's segments. A wildcard stands for one name. Linear."""
    own_all, _ = own
    other_all, other_by_segment = other
    for unit, following in zip(units, units[1:]):
        if not (unit[2] and following[3] and (following[0] == unit[0] or not (unit[1] or following[1]))):
            continue
        other_left = other_all - other_by_segment[unit[5]]
        if following[5] != unit[5]:
            other_left -= other_by_segment[following[5]]
        if own_all - unit[4] - following[4] > 0 or other_left > 0:
            return True
    return False


def _names_state_run(reading):
    whole, pieces = reading
    whole_count, pieces_count = _models_count(whole, len(whole)), _models_count(pieces, len(whole))
    return _list_run(whole, whole_count, pieces_count) or _list_run(pieces, pieces_count, whole_count)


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


def _names_budget_file(visible, unslashed, bash, cwd):
    """j437 (requests.ts namesBudgetFile): a unit that can be `models.json` and the state folder (a run, judged per
    reading, `\\` kept, dropped or as bash unescapes; a {pi_state} variable or the session's folder in a state
    folder, anywhere in the line). Linear."""
    texts = list(dict.fromkeys((visible, unslashed, bash)))
    if not any(_MAYBE_MODELS.search(text) for text in texts):
        return False
    readings = [_budget_units(text) for text in texts]
    if not any(unit[4] for reading in readings for units in reading for unit in units):
        return False
    if _PI_STATE_WORD.search(visible) or any(_names_state_run(reading) for reading in readings):
        return True
    return bool(cwd) and any(_mention_ends(_request_segments(cwd), row) for row in _STATE_ROWS)


_RAW_OPEN = re.compile(r'(?<![A-Za-z0-9_.])re\.[A-Za-z_]+\([ \t]*(?:[bBfF]?[rR]|[rR][bBfF])(?=[' + "'" + r'"])')
_REGEX_META = '*.+?()[]{}|^$' + _BACKSLASH
_ESCAPED = '\x01'


def _raw_escapes_read(text):
    r"""requests.ts rawEscapesRead: in a regex call's raw string (`re.<fn>(r'...'`) a `\` before a regex metachar, at
    the literal's start or right after another such escape, is no separator: the pair reads as _ESCAPED (no name, no
    wildcard). Every `\` of any other literal stays a separator."""
    if _BACKSLASH not in text:
        return text
    kept, start_from, search_at = [], 0, 0
    while True:
        opened = _RAW_OPEN.search(text, search_at)
        if opened is None:
            break
        quote_at = opened.end()
        quote = text[quote_at]
        closing = quote * 3 if text.startswith(quote * 3, quote_at) else quote
        body, at, leading = [], quote_at + len(closing), True
        while (at < len(text) and not text.startswith(closing, at)
               and (len(closing) == 3 or text[at] != '\n')):
            char, following = text[at], text[at + 1:at + 2]
            escape = char == _BACKSLASH and following != '' and leading and following in _REGEX_META
            body.append(_ESCAPED if escape else char + following if char == _BACKSLASH else char)
            leading = escape
            at += 2 if char == _BACKSLASH else 1
        if not text.startswith(closing, at):  # unterminated: read as is
            search_at = opened.end()
            continue
        kept += [text[start_from:quote_at + len(closing)], ''.join(body)]
        start_from = at
        search_at = at + len(closing)
    kept.append(text[start_from:])
    return ''.join(kept)


def _spelled_readings(joined):
    """requests.ts spelledReadings: parts keeping classes and braces, marked as j449's; again with each POSIX member
    class as `?` (review I1: `s[[:alpha:]]ssion-roles`, whose `:` would cut the part)."""
    texts = []
    posix = _posix_classes_as_any(joined)
    for source in [joined] if posix == joined else [joined, posix]:
        text = _SPELLED_HIDDEN.sub('', _globs_before_stops_marked(source, _SPELLED_NAME_ENDS, _SPELLED_GLOB_CHAR))
        unslashed = text.replace('\\', '')
        texts += [text] if unslashed == text else [text, unslashed]
    return texts


def _close_group(pieces, kind, at, bars):
    """requests.ts closeGroup: `!` -> `*`; else braces (`?`, `*`: an empty arm first; `+`, `*`: a `*` after)."""
    if kind == '!':
        del pieces[at:]
        pieces.append('*')
        return
    optional = kind in '?*'
    braced = optional or bool(bars)
    for bar in bars:
        pieces[bar] = ','
    pieces[at] = '{,' if optional else '{' if braced else ''
    pieces.append(('}' if braced else '') + ('*' if kind in '+*' else ''))


def _extglob_as_braces(text):
    """requests.ts extglobAsBraces (review part 2 G5): Bash's extglob groups as braces, nested too, one pass."""
    if '(' not in text:
        return text
    pieces, groups = [], []  # groups: [kind ('' = a plain paren), opening piece, bar pieces]
    at = 0
    while at < len(text):
        char = text[at]
        group = groups[-1] if groups else None
        if char == '(' or (char in '?*+@!' and text[at + 1:at + 2] == '('):
            kind = '' if char == '(' else char
            groups.append((kind, len(pieces), []))
            pieces.append('(' if kind == '' else kind + '(')
            at += 0 if kind == '' else 1
        elif char == '|' and group is not None and group[0] != '':
            group[2].append(len(pieces))
            pieces.append(char)
        elif char == ')' and group is not None:
            groups.pop()
            if group[0] == '':
                pieces.append(char)
            else:
                _close_group(pieces, *group)
        else:
            pieces.append(char)
        at += 1
    return ''.join(pieces)


# requests.ts fileTextHeader: `cat` writing a quoted heredoc to a plain file path, and nothing else in the call,
# is file text; the header line alone is judged. Bash only; the target rules are requests.ts DATA_TARGET's.
_DATA_TARGET = (r'>{1,2}[ \t]*(?![-&])(?![^ \t<]*(?:\.\.|//|/\./|[Mm][Oo][Dd][Ee][Ll][Ss]))'
                r'(?:[A-Za-z]:/|/[A-Za-z]/|/tmp/|~/)?(?![/~])[A-Za-z0-9_./:~-]+')
_DATA_MARK = r'''<<[ \t]*(['"])(?P<end>\w+)\1'''
_DATA_HEADERS = (re.compile(rf'[ \t]*cat[ \t]+{_DATA_MARK}[ \t]*{_DATA_TARGET}[ \t]*', re.ASCII),
                 re.compile(rf'[ \t]*cat[ \t]*{_DATA_TARGET}[ \t]*{_DATA_MARK}[ \t]*', re.ASCII))


def _file_text_header(command):
    if '\r' in command:
        return command
    lines = command.rstrip('\n').split('\n')
    header = lines[0]
    match = next(filter(None, (pattern.fullmatch(header) for pattern in _DATA_HEADERS)), None)
    # the first line that is the delimiter ends the heredoc: it must be the call's last
    if match and match['end'] in lines[1:] and lines.index(match['end'], 1) == len(lines) - 1:
        return header
    return command


def requests_line_refusal(command, cwd, bash=False):
    """G11 for a shell line (requests.ts requestsLine): needs no parse. cwd: the session's folder, None if unknown.
    G5: again with extglob groups as braces; only adds refusals. The budget half reads raw strings' regex escapes first."""
    if bash:
        command = _file_text_header(command)
    escaped = _raw_escapes_read(command)
    said = _line_verdict(command, command, escaped, cwd)
    if said is not None:
        return said
    braced, braced_escaped = _extglob_as_braces(command), _extglob_as_braces(escaped)
    if braced == command and braced_escaped == escaped:
        return None
    return _line_verdict(command, braced, braced_escaped, cwd)


def _line_verdict(command, text, budget_text, cwd):
    """`text`: the line as read (the command, or _extglob_as_braces's); `budget_text`: the same for the budget half.
    The refusal shows `command`, plain reads judge it."""
    joined = _CONTINUATION.sub('', text)
    visible = _HIDDEN.sub('', joined)
    budget = _budget_run(visible)
    if budget:
        return budget
    unslashed = visible.replace('\\', '')
    budget_joined = joined if budget_text == text else _CONTINUATION.sub('', budget_text)
    budget_visible = visible if budget_joined == joined else _HIDDEN.sub('', budget_joined)
    bash = _bash_unquoted(budget_joined.replace('\r', ''))  # Git Bash drops raw CRs; `$'\r'` decodes after
    if (_names_budget_file(budget_visible, budget_visible.replace('\\', ''), bash, cwd)
            and not _plain_read(command, False)):
        return f'guard G11: `{_shown_line(command)}` {BUDGET_FILE_LINE_TEXT} {PI_CAP_TAIL}'
    marked = _globs_before_stops_marked(joined)  # the folder's clauses (j449)
    names = visible if marked is joined else _HIDDEN.sub('', marked)
    names_unslashed = unslashed if marked is joined else names.replace('\\', '')
    # j452: names spelled with classes or braces, on parts keeping them whole, marked as j449's.
    spelled_texts = _spelled_readings(joined) if _SPELLING.search(visible) else []

    def spelled_part(name):
        return any(_holds_spelled_part(text, name) for text in spelled_texts)
    requests_part = (_holds_part(names, _REQUESTS_NAME) or _holds_part(names_unslashed, _REQUESTS_NAME)
                     or spelled_part(_REQUESTS_NAME))
    if requests_part and len(command) > _MAX_LINE:
        return _line_refusal(command)
    inside = _in_request_folder(cwd)

    def firm_roles(reading, spelled):
        r"""In a heredoc body a `session-roles` glob (a regex's `\s*`) counts only with a dashboard or requests part."""
        outside, bodies = _heredoc_split(reading)
        holds = _holds_spelled_part if spelled else _holds_part
        return holds(outside, _ROLES_NAME) or holds(bodies, _ROLES_NAME, True)
    roles = (firm_roles(names, False) or firm_roles(names_unslashed, False)
             or any(firm_roles(reading, True) for reading in spelled_texts)
             or (bool(cwd) and any(_request_named(part, *_ROLES_NAME) for part in _request_segments(cwd)))
             or ((_holds_part(names, _ROLES_NAME) or _holds_part(names_unslashed, _ROLES_NAME)
                  or spelled_part(_ROLES_NAME))
                 and (requests_part or _holds_part(names, _DASHBOARD_NAME) or _holds_part(names_unslashed, _DASHBOARD_NAME)
                      or spelled_part(_DASHBOARD_NAME))))
    mentioned = (inside or _holds_run(names) or _holds_run(names_unslashed)
                 or any(_holds_run(text, True) for text in spelled_texts)
                 or (roles and (requests_part or bool(_RUN_TIME.search(command))))
                 or _alternative_run(names))
    return _line_refusal(command) if mentioned and not _read_only_chain(command, inside) else None
