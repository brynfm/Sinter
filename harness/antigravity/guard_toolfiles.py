"""Command guard G11 for Antigravity and Codex: a command naming the login or the chat records of another tool on this
machine (Codex, Pi, Gemini CLI, Antigravity). Port of mods/guard/hooks/toolfiles.ts (its header holds the rule and what
it is blind to): same table (a test keeps the two equal), same matching, same texts. own_records: (tool, name) of the
chat records the caller works in, left free.
guard.py loads this file by path after guard_names.py and guard_claudefiles.py. The raw half (tool_text_refusal) judges
without either, each path then only as written, so Codex's adapter can load it alone while the guard is broken;
guard_codex_never.py takes Codex's names from it (names_in)."""
import fnmatch
import functools
import importlib.util
import re
import sys
from pathlib import Path
from typing import NamedTuple


def _part(name):
    """<name>.py as guard.py loaded it, else read from beside this file; None when it cannot load."""
    if name in sys.modules:
        return sys.modules[name]
    try:
        spec = importlib.util.spec_from_file_location(f'{name}_alone', Path(__file__).with_name(f'{name}.py'))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except (Exception, SystemExit):  # noqa: BLE001 -- the raw half judges without it
        return None


def _names_part():
    """guard_names' readers (opened, names_on, line_named, then_names); without it each path only as written."""
    part = _part('guard_names')
    try:
        return part.opened, part.names_on, part.line_named, part.then_names
    except AttributeError:
        return lambda path: [path], lambda: False, lambda command: command, lambda _, written, named: written()


def _spelling_part():
    """(bash_spelling, a wildcard's test on a name) of guard_claudefiles; without it the text as written, fnmatch."""
    part = _part('guard_claudefiles')
    try:
        spelling, tokens_of, tokens_match = part.bash_spelling, part._tokens_of, part._tokens_match
        return spelling, lambda glob: functools.partial(tokens_match, tokens_of(glob))
    except AttributeError:
        return lambda text: text, lambda glob: lambda name: fnmatch.fnmatchcase(name.replace(ANY_DIGIT, '5'), glob)


opened, names_on, line_named, then_names = _names_part()  # then_names: codex_guard.py's, when this file judges alone
ANY_DIGIT = chr(0)  # guard_claudefiles._ANY_DIGIT: no glob holds it
_bash_spelling, _glob_test = _spelling_part()

# folders: below a home. moved: a variable and the place below a home it stands for. login, records: below each folder;
# a last `/`: a folder, everything in it counts; `<any>`: any one name; `*` in a name: samples holds real ones.
TOOLS = (
    {'tool': 'Codex',
     'folders': ['.codex'],
     'moved': {'CODEX_HOME': '.codex', 'CODEX_SQLITE_HOME': '.codex'},
     'login': ['auth.json', '.credentials.json', '.sandbox-secrets/'],
     'records': ['history.jsonl', 'sessions/', 'archived_sessions/', '*.sqlite*'],
     'samples': {'*.sqlite*': ['state_5.sqlite', 'logs_2.sqlite-wal', 'memories_1.sqlite-shm']}},
    {'tool': 'Pi',
     'folders': ['.pi/agent'],
     'moved': {'PI_CODING_AGENT_DIR': '.pi/agent', 'PI_CODING_AGENT_SESSION_DIR': '.pi/agent/sessions'},
     'login': ['auth.json'],
     'records': ['sessions/', 'pi-debug.log'],
     'samples': {}},
    {'tool': 'Gemini CLI',
     'folders': ['.gemini'],
     'moved': {'GEMINI_CLI_HOME': ''},
     'login': ['oauth_creds.json', 'mcp-oauth-tokens.json', 'a2a-oauth-tokens.json', 'google_accounts.json'],
     'records': ['tmp/<any>/chats/', 'tmp/<any>/shell_history'],
     'samples': {}},
    {'tool': 'Antigravity',
     'folders': ['.gemini/antigravity', '.gemini/antigravity-cli', '.gemini/antigravity-ide'],
     'moved': {},
     'login': ['antigravity-oauth-token', 'plugin_data/<any>/token.json'],
     'records': ['conversations/', 'brain/', 'conversation_summaries.db*'],
     'samples': {'conversation_summaries.db*': ['conversation_summaries.db', 'conversation_summaries.db-wal']}},
)


class _Name(NamedTuple):
    written: str
    around: list  # between its wildcards
    asked: list  # what a typed wildcard is matched against, a sample's digits standing for any
    stem: str  # of the 8.3 name
    ending: str


class _Listed(NamedTuple):
    tool: str
    kind: str  # 'login' or 'records'
    path: tuple  # of _Name, from the home
    folder: bool


_ANY = '<any>'


def _name(written, samples=None):
    first, last = re.fullmatch(r'\.?(.*?)(?:\.([^.]*))?', written).groups()
    asked = [re.sub('[0-9]', ANY_DIGIT, sample) for sample in samples] if samples else [written]
    return _Name(written, written.split('*'), asked, first.replace('.', ''), (last or '').replace('*', '')[:3])


def _listed_names():
    out = []
    for row in TOOLS:
        for folder in row['folders']:
            for kind in ('login', 'records'):
                for name in row[kind]:
                    parts = [part for part in f'{folder}/{name}'.split('/') if part]
                    out.append(_Listed(row['tool'], kind, tuple(
                        _name(part, row['samples'].get(part)) for part in parts), name.endswith('/')))
    return tuple(out)


_LISTED = _listed_names()
_DEEPEST = max(len(item.path) for item in _LISTED)
_LOGIN_WORDS = {name.written for item in _LISTED if item.kind == 'login' for name in item.path}
_FRAGMENTS = dict.fromkeys(name.ending if name.stem == '*' else name.stem[:5] for item in _LISTED for name in item.path)
_TARGET_NAMED = re.compile('|'.join(part for part in _FRAGMENTS if re.fullmatch(r'[\w-]{3,}', part)), re.I)

# The quick filter: text holding none of these names no tool's folder. A wildcard may.
_TOOL_NAMED = re.compile(r'codex|gemini|\.pi|pi~|PI_CODING_AGENT|[*?\[]', re.I)


def _worth_reading(text):
    return bool(_TOOL_NAMED.search(text)) or (names_on() and not text.isascii())


@functools.lru_cache(maxsize=8)
def _listed_for(own_records):
    """The names a caller is refused: all but its own records, a login never one."""
    return tuple(item for item in _LISTED
                 if item.kind == 'login' or (item.tool, item.path[-1].written) not in own_records)


_SHOWN_MOST = 200
_WHAT = {'login': 'login', 'records': 'chat records'}


def _quoted(text):
    return text[:_SHOWN_MOST] + '...' if len(text) > _SHOWN_MOST else text


def tool_file_refusal(shown, tool, kind):
    return (f"guard G11: `{_quoted(shown)}` names {tool}'s {_WHAT[kind]}. No Sinter work needs them, so no command "
            'reads, searches or changes them.')


def tool_search_refusal(shown, tool):
    return (f"guard G11: `{_quoted(shown)}` is searched with everything below it, {tool}'s login or chat records among "
            'it. No Sinter work needs those: search a named subfolder that holds none of them.')


# ---- one segment against one name

_WILDCARD = re.compile(r'[*?\[]')
_SHORT = re.compile(r'(.{1,6})~([0-9]+)(?:\.(.{1,4}))?', re.S)  # an 8.3 name


def _is_short(text, name):
    found = _SHORT.fullmatch(text)
    if not found:
        return False
    start, digits, end = found.groups()
    if name.stem == '*' if end is None else not name.ending or not end.startswith(name.ending):
        return False
    return name.stem == '*' or start == name.stem[:max(0, 7 - len(digits))]


def _spelled_whole(text, name):
    if len(name.around) == 1:
        return text == name.written
    at = 0  # each listed wildcard name ends in `*`
    for index, part in enumerate(name.around):
        found = text.find(part, at)
        if found < 0 or (index == 0 and found > 0):
            return False
        at = found + len(part)
    return True


class _Segment:
    """One typed segment, a wildcard parsed once for every name asked."""
    __slots__ = ('glob', 'text', '_test')

    def __init__(self, text):
        self.text, self.glob, self._test = text, bool(_WILDCARD.search(text)), None

    def names(self, name):
        if name.written == _ANY or _spelled_whole(self.text, name) or _is_short(self.text, name):
            return True
        if not self.glob:
            return False
        if self._test is None:
            self._test = _glob_test(self.text)
        return any(self._test(asked) for asked in name.asked)


def names_in(tool):
    """segment -> whether it names a login or record directly in tool's folder (guard_codex_never.py)."""
    found = [item.path[-1] for item in _LISTED if item.tool == tool]
    return lambda text: any(map(_Segment(text).names, found))


# ---- where a path leads

class _Place(NamedTuple):
    names: list  # the first segments from the root, lower case
    depth: int  # how many there are in all
    anchored: bool  # the root is known
    also: str | None = None  # a second place below the home its variable may stand for


_KEPT_MOST = 32  # segments kept: a home and the deepest name fit
_NOWHERE = _Place([], 0, False)
_HOME_PLACES = {'HOME': '', 'USERPROFILE': '', 'HOMEPATH': '', 'APPDATA': 'appdata/roaming',
                'LOCALAPPDATA': 'appdata/local'}
_MOVED = {name: (place, row['folders'][0]) for row in TOOLS for name, place in row['moved'].items()}
_DRIVES = ('HOMEDRIVE', 'SYSTEMDRIVE')  # a drive's letter: the root after it
_VARIABLES = '|'.join([*_DRIVES, *_HOME_PLACES, *_MOVED])  # _ASKED takes the first that fits
_SIGN = re.compile(r'[~$%]')
_SEPARATORS = re.compile(r'[/\\]+')
_SHARE = re.compile(r'(?:wsl|[a-z])?\$', re.I)
_TILDE = re.compile(r'(?:^|[^\w.\-~]|:-)~[\w.\-]*\Z')
_VARIABLE = re.compile(rf'(?:\$\{{?(?:env:)?({_VARIABLES})(?:\}}|:?[-=?+][^{{}}$]*\}}|)|%({_VARIABLES})%)\+?\Z', re.I)
_HERE_A_HOME = ['users', '~']  # `~` as a path: `..` and a name lead to another's home


def _home_place(below, also=None):
    names = [*_HERE_A_HOME, *filter(None, below.split('/'))]
    return _Place(names, len(names), True, also)


def _variable_place(name):
    if name in _DRIVES:
        return _Place([], 0, True)
    place, folder = _MOVED.get(name) or (_HOME_PLACES.get(name, ''), None)
    return _home_place(place, folder if place == '' else None)


def _start_of(segment):
    """The place a segment stands for by itself: a home, a drive or a tool's variable at its end; else None."""
    if not _SIGN.search(segment):
        return None
    if _TILDE.search(segment):
        return _home_place('')
    found = _VARIABLE.search(segment)
    return _variable_place((found.group(1) or found.group(2)).upper()) if found else None


_MOUNT_MODE = re.compile(r':(?:ro|rw|z)\Z', re.I)
_DRIVE = re.compile('[a-z]:', re.I | re.A)


def _walk(path, start, passed=None):
    """path followed from start (None: from a folder not known), one step a segment. A segment ending in `:`, `=` or
    `@` (a drive, `x=/home/a`) puts the root after it. passed: takes each place a `:` ends."""
    segments = _SEPARATORS.split(_MOUNT_MODE.sub('', path))
    if len(segments) > 1 and not segments[0]:
        names, depth, anchored, also = [], 0, True, None
    else:
        names, depth, anchored, also = start or _NOWHERE
        names = [*names]
    for at, segment in enumerate(segments):
        if segment in ('', '.'):
            continue
        if segment == '..':
            depth = max(0, depth - 1)
            if len(names) > depth:
                names.pop()
            continue
        home = _start_of(segment)
        if home:
            names, depth, anchored, also = home
        elif segment[-1] in ':=@':
            if passed is not None and segment[-1] == ':' and 0 < len(names) < _KEPT_MOST and not (
                    at == 0 and _DRIVE.fullmatch(segment)):
                name = segment.partition(':')[0]  # `auth.json:C:`
                passed.append(_Place([*names, (name.rstrip('. ') or name).lower()], depth + 1, anchored, also))
            names, depth, anchored, also = [], 0, True, None
        else:
            # `${CODEX_HOME:-~/.codex}`: the brace closes the variable
            name = segment[:-1] if segment[-1] == '}' and '{' not in segment else segment
            if name[-1:] == '$' and not _SHARE.fullmatch(name):
                name = name[:-1]  # `auth.json$(true)`, cut at the bracket
            if depth < _KEPT_MOST:
                names.append((name.rstrip('. ') or name).lower())
            depth += 1
    return _Place(names, depth, anchored, also)


def _places_of(path, start):
    """Where path leads, then each place it names before a `:` (`-v ~/a:/b`)."""
    passed = []
    return [_walk(path, start, passed), *passed]


# A drive or share before the root's own folders (guard_claudefiles.py _DRIVE_OR_SHARE)
_MOUNT = (r'(?:(?:(?:run/desktop/)?mnt/(?:host/)?|cygdrive/|host_mnt/)?[a-z]/|(?:private/)?var/|host_mnt/'
          r'|system/volumes/data/|volumes/[^/]+/|wsl(?:\$|\.localhost)/[^/]+/)')
_MOUNTED = re.compile(_MOUNT)
_A_HOME = re.compile(rf'{_MOUNT}?(?:(?:users|home|documents and settings|docume~[0-9]+)/[^/]+|root)/')


def _text_of(place):
    return ''.join(f'{name}/' for name in place.names)


@functools.lru_cache(maxsize=8)
def _own_home(home):
    text = _text_of(_walk(home, None))
    mounted = _MOUNTED.match(text)
    return text[mounted.end():] if mounted else text


def _below_homes(place, home):
    """What a place is called below each home it may lie in; none: it lies in no home."""
    if not place.anchored:
        return []
    text, own, starts = _text_of(place), _own_home(home or ''), {}
    found = _A_HOME.match(text)
    if found:
        starts[found.end()] = True
    mounted = _MOUNTED.match(text) if own else None
    for at in (0, mounted.end() if mounted else 0) if own else ():
        if text.startswith(own, at):
            starts[at + len(own)] = True
    below = [text[at:].split('/')[:-1] for at in starts]
    return below if place.also is None else below + [[*place.also.split('/'), *names] for names in below]


# `*` in a home: no dot folder to bash, a tool's folder to PowerShell. Counts when what follows is typed out.
_STAR_LED = ('*', '?')


def _listed_at(below, listed):
    """The first of listed that below, a path from a home, names or lies in."""
    typed = [_Segment(text) for text in below[:_DEEPEST]]
    for item in listed:
        size = len(item.path)
        if (len(below) == size or (item.folder and len(below) > size)) and all(
                segment.names(name) for segment, name in zip(typed, item.path)) and not (
                below[0].startswith(_STAR_LED) and any(segment.glob for segment in typed[1:size])):
            return item
    return None


def _listed_in(places, home, listed):
    return next(filter(None, (_listed_at(names, listed) for place in places for names in _below_homes(place, home)
                              if names)), None)


def _on_the_way(below, listed):
    """The first of listed that lies below the folder itself: what a recursive search of the folder reads."""
    if len(below) >= _DEEPEST or (below and below[0].startswith(_STAR_LED)):
        return None
    typed = [_Segment(text) for text in below]
    return next((item for item in listed if len(below) < len(item.path) and all(
        segment.names(name) for segment, name in zip(typed, item.path))), None)


# Past this a folder is one not known: no system opens a path that long, and each command would copy it
FOLDER_MOST = 4096
# The last two folders asked (a line may hold two at once, Held) and their places, the last one first: a long walk of
# cds is never read again from its start
_asked = []


def _folder_place(folder):
    """folder's place, stepped from one asked before; guard.py's folders grow at the end, `..` unfolded."""
    if len(folder) > FOLDER_MOST:
        return _NOWHERE
    for at, (before, place) in enumerate(_asked):
        if folder == before:
            break
        if before and folder.startswith(before) and folder[len(before)] in '/\\':
            # no separator left at the start: the rest would be read as a path from the root
            place = _walk(folder[len(before):].lstrip('/\\'), place)
            break
    else:
        at, place = 1, _walk(folder, None)
    del _asked[at:at + 1]
    _asked.insert(0, (folder, place))
    return place


# ---- the raw text

_CONTINUATION = re.compile(r'(?:\\|`)\r?\n')
_HIDDEN = re.compile('[\'"`^\u2018-\u201f]')  # quotes, backticks, caret
_PIECE_STOPS = re.compile(r'[\s;|&<>(),]+')
_HOME_ASKED = re.compile(r'expanduser|Path\.home|homedir|GetFolderPath', re.I)
_BUILT = re.compile('[$%{}+]')  # a first segment that may hold a home
_ASKED = re.compile(rf'(?:environ|process\.env|getenv)\W{{0,2}}(?:get\W{{1,2}})?({_VARIABLES})', re.I)


def _joined_login(roots, parts):
    """(piece, login) when every part of a login is named across the pieces: roots = folders below a home named by a
    piece of their own, parts = {names: piece} of the relative ones; else None."""
    if not roots or not parts:
        return None
    read = [([_Segment(text) for text in names], piece) for names, piece in parts.items()]
    rooted = [[_Segment(text) for text in root] for root in roots]
    for login in _LISTED:
        if login.kind != 'login':
            continue
        path, shown = login.path, ''
        reached = {len(root) for root in rooted if len(root) < len(path) and all(
            segment.names(name) for segment, name in zip(root, path))}
        for at in range(len(path) if reached else 0):
            if at not in reached:
                continue
            if path[at].written == _ANY:
                reached.add(at + 1)
            for typed, piece in read:
                end = at + len(typed)
                if end <= len(path) and all(segment.names(name) for segment, name in zip(typed, path[at:])):
                    reached.add(end)
                    shown = piece if end == len(path) else shown
        if len(path) in reached:
            return shown, login
    return None


def _text_refusal(command, home, here, listed):
    visible = _HIDDEN.sub('', _CONTINUATION.sub('', command).replace('[^', '[!'))
    if not any(here) and not _worth_reading(visible):
        return None
    logins = [item for item in listed if item.kind == 'login']
    roots, parts = [*here], {}
    homeless = None  # the first piece naming a listed file from its tool's folder on
    if _HOME_ASKED.search(visible):
        roots.append([])
    for name in _ASKED.findall(visible):
        roots += _below_homes(_variable_place(name.upper()), home)
    for piece in dict.fromkeys(_PIECE_STOPS.split(visible)):
        for reading in opened(piece) if piece else ():
            place, *passed = _places_of(reading, None)
            named = _listed_in(passed, home, listed)
            if named:
                return tool_file_refusal(piece, named.tool, named.kind)
            below = _below_homes(place, home)
            for names in below:
                named = _listed_at(names, listed) if names else None
                if named:
                    return tool_file_refusal(piece, named.tool, named.kind)
                if not names or _on_the_way(names, logins):
                    roots.append(names)
            names = place.names
            if below or not place.depth:
                continue
            # `$folder/auth.json`, `f'{home}/.pi/...`
            relative = tuple(names[1:] if not names[0] or _BUILT.search(names[0]) else names)
            if not homeless and relative and not relative[0].startswith(_STAR_LED) and _worth_reading(reading):
                named = _listed_at(relative, listed)
                homeless = named and (piece, named)
            if place.depth > _DEEPEST + 1 or not (names[-1] in _LOGIN_WORDS or '~' in names[-1]):
                continue
            if relative and not any(_WILDCARD.search(name) for name in relative):
                parts[relative] = piece
    joined = _joined_login(roots, parts) or (homeless if [] in roots else None)
    return tool_file_refusal(joined[0], joined[1].tool, joined[1].kind) if joined else None


def tool_text_refusal(command, home, cwd=None, own_records=()):
    """G11's raw half: the text as written, then as bash spells it. No parse needed. cwd, the folder the line starts
    in, names a tool's folder as a piece would."""
    command, listed = line_named(command), _listed_for(tuple(own_records))
    logins = [item for item in listed if item.kind == 'login']
    here = [below for below in (_below_homes(_folder_place(cwd), home) if cwd else ())
            if not below or _on_the_way(below, logins)]
    spelled = _bash_spelling(command)
    return _text_refusal(command, home, here, listed) or (
        None if spelled == command else _text_refusal(spelled, home, here, listed))


# ---- each command's words

_BARE_WORD = re.compile(r'[\w-]+')
_LOCATIONS = {'cd', 'chdir', 'sl', 'set-location', 'pushd', 'push-location', 'popd', 'pop-location'}
_HOMING = {'cd', 'chdir', 'sl', 'set-location'}
_HELD_MOST = 2048


def _program(word):
    return re.sub(r'\.exe\Z', '', re.sub(r'^.*[\\/]', '', word, flags=re.S).lower())


# `{a,b}` written out as bash does, a sequence `{1..3}` as `*`; the word itself first. Each group is `*` past
# _BRACES_MOST words or `left`, the characters the line may still grow by, and one past _LEVELS_MOST levels deep.
_BRACES_MOST = 64
_LEVELS_MOST = 8
_GROWTH_MOST = 65536
_GROUP = re.compile(r'\{([^{}]*)\}')


def growth_left():
    """One line's room for braces written out, which tool_words_refusal and tool_redirect_refusal use up."""
    return [_GROWTH_MOST]


def _choices_of(group):
    return group.split(',') if ',' in group else ['*' if '..' in group else group]


def _written_out(parts, each):
    made, run = [''], []
    for choices in parts:
        if len(choices) == 1:
            run.append(choices[0])
        elif not each:
            run.append('*')
        else:
            before, run = ''.join(run), []
            made = [start + before + choice for start in made for choice in choices]
    return [start + ''.join(run) for start in made]


def _expansions(word, left):
    if '{' not in word or not (',' in word or '..' in word):
        return [word]
    out = [word]
    for _ in range(_LEVELS_MOST):
        cut = [[_choices_of(part) if at % 2 else [part] for at, part in enumerate(_GROUP.split(item))] for item in out]
        if all(len(parts) == 1 for parts in cut):
            return list(dict.fromkeys([word, *out]))
        count = 0
        for parts in cut:
            product = 1
            for choices in parts:
                product = min(product * len(choices), _BRACES_MOST + 1)  # no number past the limit: it grows long
            count += product
        each = count <= _BRACES_MOST and count * len(word) <= left[0]
        if each:
            left[0] -= count * len(word)
        out = list(dict.fromkeys(text for parts in cut for text in _written_out(parts, each)))
    return [word, *(f"{item[:item.find('{')]}*{item[item.rfind('}') + 1:]}" if '}' in item else item for item in out)]


class _Folder:
    """The folder a command runs in. tool: in a tool's folder; near: a listed name can lie below it without `..`."""
    __slots__ = ('home', 'listed', 'near', 'place', 'tool')

    def __init__(self, folder, home, listed):
        self.home, self.listed = home, listed
        self.place = _folder_place(folder) if folder else None
        below = _below_homes(self.place, home) if self.place else []
        tops = [_Segment(names[0]) for names in below if names]
        self.tool = any(top.names(item.path[0]) for top in tops for item in _LISTED)
        self.near = self.tool and any(names and (_on_the_way(names, listed) or _listed_at(names, listed))
                                      for names in below)

    @staticmethod
    def readings(word):
        """Every reading of word, and of each part a `;` or `,` cuts."""
        parts = re.split('[;,]', word) if names_on() else [word]
        return dict.fromkeys(name for part in ([word] if len(parts) == 1 else [word, *parts]) if part
                             for name in opened(part))

    def below(self, word):
        """Each reading of word from this folder, below each home."""
        return [names for reading in self.readings(word)
                for names in _below_homes(_walk(reading, self.place), self.home) if names]

    def named_by(self, word, left):
        for spelled in _expansions(word, left):
            if not (self.near or _worth_reading(spelled) or (self.tool and '..' in spelled)):
                continue
            for reading in self.readings(spelled):
                named = _listed_in(_places_of(reading, self.place), self.home, self.listed)
                if named:
                    return named
        return None


@functools.lru_cache(maxsize=8)
def _folder_at(cwd, home, own_records):
    return _Folder(cwd, home, _listed_for(own_records))


_BY_ACTION = re.compile(r'(?:-\w*d|--di\w*)[= ]?recurse')  # grep's `-d recurse`, one word or two


def _is_recursive(words, flag):
    if not flag:
        return True
    grep = flag.search('-r')
    return any(flag.search(word) or (grep and word[:1] == '-' and any(
        map(_BY_ACTION.fullmatch, (word, ' '.join(words[at:at + 2]))))) for at, word in enumerate(words))


def _searched_folder(argv, folder, skips, flag, left):
    """G11's refusal for a recursive search of a folder with listed names below it; None: no such search."""
    words = argv[1:]
    if not _is_recursive(words, flag):
        return None
    folders = [word for index, word in enumerate(words) if word != '--' and index not in skips]
    for word in folders or ['.']:
        for spelled in _expansions(word, left):
            if not folder.tool and not _worth_reading(spelled):
                continue
            for names in folder.below(spelled):
                reached = _on_the_way(names, folder.listed) or _listed_at(names, folder.listed)
                if reached:
                    return tool_search_refusal(' '.join(argv) if word == '.' else word, reached.tool)
    return None


class Held(NamedTuple):
    """The folder a cd leads to that guard.py leaves unknown (`cd $CODEX_HOME`), and relative cds after it. beside:
    guard.py names another folder (it stays on a bare `cd`, and on a `builtin cd` in PowerShell), so both are judged."""
    folder: str
    beside: bool


def held_after(argv, held):
    """held (None: none) after one more command."""
    wrapped = len(argv) > 1 and _program(argv[0]) == 'builtin'
    argv = argv[1:] if wrapped else argv
    program = _program(argv[0])
    if program not in _LOCATIONS:
        return held
    if program in _HOMING and all(re.fullmatch('-[LPe@-]+', word) for word in argv[1:]):
        return Held('~', True)
    words = (re.sub(r'^-\w+:', '', word) for word in argv[1:])
    target = next((word for word in words if not re.match(r'-|/d\Z', word, re.I)), None)
    if target is None or len(target) > _HELD_MOST:
        return None
    if target[:1] in ('/', '\\') or _start_of(_SEPARATORS.split(target, maxsplit=1)[0]):
        return Held(target, wrapped)
    if held is None or re.match('[a-z]:', target, re.I) or re.search('[$%`]', target):
        return None
    return Held(f'{held.folder}/{target}', wrapped or held.beside) if len(held.folder) + len(target) <= _HELD_MOST else None


def folders_at(folder, held):
    """The folders a command is judged from: guard.py's, and held's where that one is unknown or may be wrong."""
    if folder and held and held.beside:
        return [folder, held.folder]
    return [folder or (held.folder if held else None)]


def _search_of(argv, searches):
    """argv from its search program on, past what runs it (`sudo rg`); argv itself when it is no search."""
    if _program(argv[0]) in searches:
        return argv
    from guard_shell import WRAPPERS
    if _program(argv[0]) not in WRAPPERS | {'time', 'xargs'}:
        return argv
    at = next((at for at, word in enumerate(argv) if _program(word) in searches), 0)
    return argv[at:]


def tool_words_refusal(argv, cwd, home, own_records=(), left=None):
    """G11's words half: a command's words past its program, bare ones too, from the folder it runs in."""
    from guard_claudefiles import _RECURSIVE_SEARCHES, _not_folders  # guard.py loaded it; the raw half needs none
    folder, left = _folder_at(cwd, home, tuple(own_records)), left or growth_left()
    search = _search_of(argv, _RECURSIVE_SEARCHES)
    before, program = len(argv) - len(search), _program(search[0])
    skips = ()
    if program in _RECURSIVE_SEARCHES:
        # A folder added at the end: _not_folders keeps a pattern with none after it, the folder it runs in counts here
        skips = _not_folders(program, [*search[1:], '.'])
        searched = _searched_folder(search, folder, skips, _RECURSIVE_SEARCHES[program], left)
        if searched:
            return searched
    for index, word in enumerate(argv[1:]):
        if index - before in skips and _BARE_WORD.fullmatch(word):
            continue  # `rg sessions docs`: the pattern
        named = folder.named_by(word, left)
        if named:
            return tool_file_refusal(word, named.tool, named.kind)
    return None


def tool_targets(command):
    """The targets of a line's redirections (every parse drops them from the words) that may hold a listed name, the
    ones with part of one first (a program's `-> list[str]` is a wildcard here)."""
    from guard_claudefiles import _REDIRECTED
    found = dict.fromkeys(re.sub('[\'"]', '', target) for target in _REDIRECTED.findall(command))
    named = [target for target in found if _TARGET_NAMED.search(target)]
    return named + [target for target in found if not _TARGET_NAMED.search(target) and _worth_reading(target)]


def tool_redirect_refusal(targets, cwd, home, own_records=(), left=None):
    """G11 on tool_targets() from the folder a command runs in; too many in a tool's folder: refused unread."""
    from guard_claudefiles import TARGETS_MOST
    if not targets:
        return None
    folder, left = _folder_at(cwd, home, tuple(own_records)), left or growth_left()
    if folder.tool and len(targets) > 2 * TARGETS_MOST:
        return tool_file_refusal(targets[0], 'another tool', 'login')
    for target in targets[:2 * TARGETS_MOST]:
        named = folder.named_by(target, left)
        if named:
            return tool_file_refusal(target, named.tool, named.kind)
    return None
