"""Codex's config.toml as a tree, with tomllib or, on Python 3.10, a reader of its own. Reads only: Codex writes it."""
import json
import os
import re
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python 3.10
    tomllib = None

HAS_TOMLLIB = tomllib is not None
CONFIG_ID = '.codex/config.toml'
NETWORK_PREFIXES = ('\\\\', '//')  # as codex.NETWORK_PREFIXES: opening one can send the user's login there
LONG_PATH = re.compile(r'^[\\/]{2}\?[\\/](?=[A-Za-z]:)')  # Windows' `\\?\C:\...`, no network place
UNREAD = object()  # a value the reader below does not know: never taken for one that is absent
_NEVER = re.compile(r'[\x00-\x08\x0b-\x1f\x7f]')  # characters TOML knows nowhere, a lone return among them
_ESCAPED = r'\\(?:["\\bfnrt]|u(?![dD][89a-fA-F])[0-9A-Fa-f]{4}|U(?!0000[dD][89a-fA-F])[0-9A-Fa-f]{8})'
_BASIC, _LITERAL = rf'"(?:[^"\\\n]|{_ESCAPED})*"', r"'[^'\n]*'"
_KEY = re.compile(rf'({_BASIC}|{_LITERAL}|[A-Za-z0-9_-]+)[ \t]*')
_ONE_LINE = re.compile(f'{_BASIC}|{_LITERAL}')
_MANY_LINES = re.compile(rf'"""(?:[^\\]|{_ESCAPED}|\\[ \t]*\n)*?"{{3,5}}|' + r"'''.*?'{3,5}", re.DOTALL)
_ESCAPE = re.compile(r'\\(?:U([0-9A-Fa-f]{8})|.)')
_BLANK = re.compile(r'[ \t]*')
_BETWEEN = re.compile(r'(?:[ \t\n]|#[^\n]*)*')
_LINE_END = re.compile(r'[ \t]*(?:#[^\n]*)?(?:\n|$)')
_LIST_END, _TABLE_END = re.compile(r'\]'), re.compile(r'\}')
_DIGITS, _DATE = r'\d(?:_?\d)*', r'\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])'
_TIME = r'(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?'
_BARE = re.compile(rf'(true|false)|{_DATE}(?:[Tt ]{_TIME}(?:[Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d)?)?|{_TIME}|'
                   r'0x[0-9A-Fa-f](?:_?[0-9A-Fa-f])*|0o[0-7](?:_?[0-7])*|0b[01](?:_?[01])*|'
                   rf'[+-]?(?:inf|nan|(?:0|[1-9](?:_?\d)*)(?:\.{_DIGITS})?(?:[eE][+-]?{_DIGITS})?)')


def text(home: Path) -> str | None:
    """None: there is no such file. OSError: it cannot be read."""
    try:
        return (Path(home) / CONFIG_ID).read_bytes().decode('utf-8', errors='replace').removeprefix('\ufeff')
    except (FileNotFoundError, NotADirectoryError):
        return None


def tree(config_text: str, has_tomllib: bool = HAS_TOMLLIB) -> dict:
    """Its tables, nested. ValueError: it does not parse, or, without tomllib, the reader here is not sure of it: it is
    stricter, and never leaves a table out."""
    if has_tomllib and tomllib is not None:
        try:
            return tomllib.loads(config_text)
        except RecursionError as error:
            raise ValueError('nested too deep') from error
    try:
        return _Reader(config_text.replace('\r\n', '\n')).tables()
    except RecursionError as error:
        raise ValueError('nested too deep') from error


def _unquoted(written: str) -> str:
    """Of a text _BASIC or _LITERAL took. ValueError: a character number past the last one."""
    if written.startswith("'"):
        return written[1:-1]
    return json.loads(_ESCAPE.sub(lambda match: json.dumps(chr(int(match.group(1), 16)))[1:-1] if match.group(1)
                                  else match.group(), written), strict=False)


class _Tables(list):
    """What `[[name]]` headers make; a list written as a value is a plain one."""


def _inner(table: dict, key: str) -> dict:
    """The table `key` names, made where there is none; of a list of tables its last."""
    found = table.setdefault(key, {})
    if isinstance(found, _Tables):
        found = found[-1]
    if not isinstance(found, dict):
        raise ValueError('a value taken for a table')
    return found


class _Reader:
    """TOML from its start to its end; ValueError at the first thing it does not know."""

    def __init__(self, config_text: str) -> None:
        if _NEVER.search(config_text):
            raise ValueError('a character TOML does not know')
        self.text, self.at = config_text, 0
        self.found: dict = {}
        # As tomllib keeps them, so both give one verdict:
        self.named: set[tuple[str, ...]] = set()  # tables a header or an earlier section's dotted key made: opened once
        self.dotted: set[tuple[str, ...]] = set()  # this section's dotted tables; named from the next header on
        self.values: set[tuple[str, ...]] = set()  # tables and lists written as a value: nothing is added below one

    def _take(self, pattern: re.Pattern[str]) -> re.Match[str]:
        match = pattern.match(self.text, self.at)
        if match is None:
            raise ValueError(f'not understood at character {self.at}')
        self.at = match.end()
        return match

    def _skip(self, mark: str) -> bool:
        if not self.text.startswith(mark, self.at):
            return False
        self.at += len(mark)
        return True

    def tables(self) -> dict:
        scope: tuple[str, ...] = ()
        while self._take(_BETWEEN) and self.at < len(self.text):
            if self._skip('[['):
                scope = self._keys(']]')
                self._open(scope, is_list=True)
            elif self._skip('['):
                scope = self._keys(']')
                self._open(scope, is_list=False)
            else:
                keys = self._keys('=')
                self._put(self.found, scope, keys, self._value())
            self._take(_LINE_END)
        return self.found

    def _keys(self, end: str) -> tuple[str, ...]:
        found = []
        while self._take(_BLANK):
            word = self._take(_KEY).group(1)
            found.append(_unquoted(word) if word[0] in '"\'' else word)
            if self._skip(end):
                return tuple(found)
            if not self._skip('.'):
                raise ValueError('a key without its end')
        raise ValueError('no key')

    def _refuse_in_value(self, place: tuple[str, ...]) -> None:
        if any(place[:length] in self.values for length in range(1, len(place) + 1)):
            raise ValueError('a value taken for a table')

    def _open(self, keys: tuple[str, ...], is_list: bool) -> None:
        self.named |= self.dotted
        self.dotted = set()
        self._refuse_in_value(keys)
        if is_list:  # a new table: what stood in the one before may come again
            self.named, self.values = ({each for each in seen if each[:len(keys)] != keys}
                                       for seen in (self.named, self.values))
        elif keys in self.named:
            raise ValueError('a table opened twice')
        self.named.add(keys)
        table = self.found
        for key in keys[:-1]:
            table = _inner(table, key)
        if not is_list:
            _inner(table, keys[-1])
            return
        listed = table.setdefault(keys[-1], _Tables())
        if not isinstance(listed, _Tables):
            raise ValueError('a table taken for a list')
        listed.append({})

    def _put(self, root: dict, scope: tuple[str, ...], keys: tuple[str, ...], value: object) -> None:
        for length in range(1, len(keys)):
            place = (*scope, *keys[:length])
            if place in self.named:
                raise ValueError('a table opened twice')
            self.dotted.add(place)
        self._refuse_in_value((*scope, *keys))
        table = root
        for key in (*scope, *keys[:-1]):
            table = _inner(table, key)
        if keys[-1] in table:
            raise ValueError('a key given twice')
        table[keys[-1]] = value
        if isinstance(value, (dict, list)):
            self.values.add((*scope, *keys))

    def _value(self) -> object:
        self._take(_BLANK)
        if self.text.startswith(('"""', "'''"), self.at):
            self._take(_MANY_LINES)
            return UNREAD
        if self.text.startswith(('"', "'"), self.at):
            return _unquoted(self._take(_ONE_LINE).group())
        if self._skip('['):
            return self._list()
        if self._skip('{'):
            return self._table()
        word = self._take(_BARE).group(1)
        return UNREAD if word is None else word == 'true'

    def _list(self) -> list:
        found = []
        while self._take(_BETWEEN) and not self._skip(']'):
            found.append(self._value())
            self._take(_BETWEEN)
            if not self._skip(','):
                self._take(_LIST_END)
                break
        return found

    def _table(self) -> dict:
        inner = _Reader('')
        self._take(_BLANK)
        if self._skip('}'):
            return inner.found
        while True:
            keys = self._keys('=')
            inner._put(inner.found, (), keys, self._value())
            self._take(_BLANK)
            if not self._skip(','):
                self._take(_TABLE_END)
                return inner.found


def same_place(written: object, place: Path) -> bool:
    """Whether a path written in the file means `place`; a relative or a network one is never looked up."""
    if not isinstance(written, str):
        return False
    path = LONG_PATH.sub('', written)
    if path.startswith(NETWORK_PREFIXES) and not str(place).startswith(NETWORK_PREFIXES) or not os.path.isabs(path):
        return False
    try:
        return os.path.normcase(os.path.realpath(path)) == os.path.normcase(os.path.realpath(place))
    except (OSError, ValueError):
        return False
