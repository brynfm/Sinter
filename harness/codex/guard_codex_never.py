"""Codex guard profile, never-read part (C10): how a word names Codex's own folder (`.codex`, CODEX~n, $CODEX_HOME)
and its login, history and chat records. Stdlib only, Python 3.10+; needs no other guard file (guard_names.py makes
it read more, guard_toolfiles.py holds Codex's whole list), so the adapter can load it by itself while the rest of the guard is broken (never_text_refusal,
beside G10's raw half). Loaded by path before guard_codex_forms; guard_codex judges C10 whole with these names.
Security area: in doubt, refuse."""
import fnmatch
import importlib.util
import ntpath
import re
import sys
from pathlib import Path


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


def _listed_part():
    """guard_toolfiles' test for the names directly in Codex's folder, from the part loaded or beside this file; missing
    or damaged: none of them, NEVER stands."""
    part = sys.modules.get('guard_toolfiles')
    try:
        if part is None:
            beside = Path(__file__).with_name('guard_toolfiles.py')
            spec = importlib.util.spec_from_file_location('guard_toolfiles_alone', beside)
            part = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(part)
        listed = part.names_in('Codex')
        listed('config.toml')
        return listed
    except (Exception, SystemExit):  # noqa: BLE001
        return lambda segment: False


_listed = _listed_part()
opened, names_on, line_named, then_names = _names_part()  # then_names: codex_guard.py's, when this file judges alone


GLOB = re.compile(r'[*?\[{]')
BRACE_LIMIT = 64
FOLDERS_MOST = 32  # Codex folders read in one path: each reads the rest of it
SHOWN_MAX = 200
WORD_SPLIT = re.compile(r'[\s;|&<>(),=\'"`]+')
FLAG_VALUE = re.compile(r'^-[A-Za-z][\w-]*:(?=.)')  # PowerShell -Path:value

# What stays refused without guard_toolfiles.py, whose Codex row is the whole list
NEVER = ('auth.json', 'history.jsonl', 'sessions', 'archived_sessions')
NEVER_TEXT = ('guard C10: `{shown}` names {never} in Codex\'s own folder (~/.codex): its login, history and chat '
              'records are never read, written or searched from Codex.')
FOLDER_TEXT = ('guard C10: `{shown}` names Codex\'s own folder ({folder}) other than in one plain listing: that '
               'reaches its login, history and chat records, which are never read, written or searched from Codex.')
SHORT_CODEX = re.compile(r'^codex~\d+$')
_CODEX_HOME_WORD = re.compile(r'^(?:\$\{?(?:env:)?codex_home\}?|%codex_home%)$')
_HOME_WORD = re.compile(r'^(?:~|\$\{?(?:env:)?(?:home|userprofile|homepath)\}?|%(?:userprofile|homepath)%)$')
_NEVER_SHORT = re.compile(r'^(?:auth~\d+(?:\.jso\w?)?|histor~\d+(?:\.jso\w?)?|archiv~\d+|sessio~\d+)$')
LISTINGS = {'ls', 'dir', 'gci', 'get-childitem', 'test-path', 'stat'}
_LISTING_FLAG = re.compile(r'-(?:[al1h]+|force|name)')  # never_text_refusal: any other flag may recurse
_CONTINUATION = re.compile(r'[\\`^]\r?\n')
_HIDDEN = re.compile(r'["\'`^]')


def shown(command):
    first = re.split(r'\r?\n', command.strip(), maxsplit=1)[0]
    return first[:SHOWN_MAX] + '...' if len(first) > SHOWN_MAX else first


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
    """A `[` that no `]` closes is itself, which no name holds: not asked, as fnmatch reads the rest once per `[`."""
    return segment == name or (bool(GLOB.search(segment)) and any(
        fnmatch.fnmatchcase(name, item) for item in alternatives(segment) if item.rfind('[') <= item.rfind(']')))


def _is_codex(segment, after_home):
    if segment == '.codex' or SHORT_CODEX.match(segment) or _CODEX_HOME_WORD.match(segment):
        return True
    return spells(segment, '.codex') and (not segment.startswith('*') or after_home)


def _never(segment):
    return bool(_NEVER_SHORT.match(segment)) or any(spells(segment, name) for name in NEVER) or _listed(segment)


def _kept(rest):
    """rest with `.`, empty and `..` folded; None when `..` leaves the folder."""
    out = []
    for segment in rest:
        if segment in ('', '.'):
            continue
        if segment == '..':
            if not out:
                return None
            out.pop()
        else:
            out.append(segment)
    return out


def norm(text):
    return (text or '').replace('\\', '/').rstrip('/').lower()


def codex_hits(segments, home_text, home_at_start):
    """[(kind, shown)] per Codex folder segment: 'never' (rest names auth.json, history, sessions), 'folder' (the
    folder itself), 'guarded' (anything else in it). Past FOLDERS_MOST such segments: 'never', the rest unread."""
    hits = []
    lower = [segment.lower() for segment in segments]
    home = home_text.split('/') if home_text else None
    for at, segment in enumerate(lower):
        after_home = ((at == 0 and home_at_start) or (at == 1 and bool(_HOME_WORD.match(lower[0])))
                      or (home is not None and at == len(home) and lower[:at] == home))
        if not _is_codex(segment, after_home):
            continue
        if len(hits) >= FOLDERS_MOST:
            return [*hits, ('never', segment)]
        rest = _kept(lower[at + 1:])
        if rest is None:
            continue
        if rest and _never(rest[0]):
            hits.append(('never', rest[0] if rest[0] in NEVER else segments[at + 1] or rest[0]))
        else:
            hits.append(('guarded' if rest else 'folder', '/'.join(segments)))
    return hits


def relative(word):
    return not re.match(r'^(?:[/~$%]|[A-Za-z]:)', word)


def risky_cwd(cwd, home):
    """cwd is home or under a Codex folder: relative words are joined to it before matching."""
    if not cwd:
        return False
    folders = {norm(name) for name in opened(cwd)}
    return norm(home) in folders or any(
        segment == '.codex' or SHORT_CODEX.match(segment) for folder in folders for segment in folder.split('/'))


def from_cwd(path, cwd):
    """A relative path in a risky cwd, joined to it; one holding a variable stays as written."""
    if relative(path) and not re.search(r'[$%`]', path):
        return cwd.replace('\\', '/').rstrip('/') + '/' + path
    return path


def path_readings(path, cwd, risky):
    """opened(path), `/` between segments; in a risky cwd the relative ones joined to it, as the cwd opens too."""
    names = [name.replace('\\', '/') for name in opened(path)]
    return list(dict.fromkeys([from_cwd(name, folder) for name in names for folder in opened(cwd)] if risky else names))


_WHOLE_WORD = re.compile(r"""(?:'[^']*'|"[^"]*"|[\\`^][ \t]|[^\s;|&<>()'"])+""")


def whole_words(command):
    """The words of a line that WORD_SPLIT cuts inside quotes or at an escaped blank (`'a /../x'`: Windows drops the
    blank, so the path leaves the folder), whole. Names off (guard_names.py): none."""
    if not names_on():
        return []
    words = (_HIDDEN.sub('', word) for word in _WHOLE_WORD.findall(command))
    return [word for word in words if WORD_SPLIT.search(word)]


# ---- the guard is off: this file alone

def _plain_listing(command):
    """One listing program with harmless flags only: no pipe or second command, nothing that may recurse."""
    words = command.strip().split()
    program = re.sub(r'\.exe$', '', ntpath.basename(words[0].replace('/', '\\')).lower()) if words else ''
    return program in LISTINGS and not re.search(r'[;|&<>()$\n]', command.strip()) and all(
        _LISTING_FLAG.fullmatch(word.lower()) and 'R' not in word for word in words[1:] if word.startswith('-'))


def never_text_refusal(command, home, cwd=None):
    """C10's never-list on the raw text, with no other guard file: a word naming Codex's login, history or chat
    records, or the folder itself outside one plain listing (`cd`, `cp -r`, `grep -r` reach them) -> refused. Not
    read here, unlike the whole rule: links, `$'\\x..'` spellings, wrapped listings."""
    joined = _CONTINUATION.sub('', line_named(command))
    visible = _HIDDEN.sub('', joined)
    risky, folder = risky_cwd(cwd, home), None
    texts = dict.fromkeys((visible, visible.replace('\\', '')))
    words = [word for reading in texts for word in WORD_SPLIT.split(reading)]
    for word in dict.fromkeys([*words, *whole_words(joined)]):
        written = FLAG_VALUE.sub('', word)
        for path in path_readings(written, cwd, risky) if written else ():
            for kind, name in codex_hits(path.split('/'), norm(home), risky and norm(cwd) == norm(home)):
                if kind == 'never':
                    return NEVER_TEXT.format(shown=shown(command), never=name)
                if kind == 'folder':
                    folder = folder or name
    if folder and not _plain_listing(command):
        return FOLDER_TEXT.format(shown=shown(command), folder=folder)
    return None
