"""Which settings an outside repository's `.gitattributes` may hold.

A list of the harmless ones: any other can make a checkout or an archive hold other bytes than the commit, and git learns new
ones. Harmless = other line ends (carriage returns only in a Windows script), a file left out of an archive, how a difference or a language is shown.
"""
from __future__ import annotations

import re

from sinterlib.outside_names import SHOWN_NAME, shown

ATTRIBUTES = '.gitattributes'
# `lingust-generated`: a misspelling one source holds; git knows no such setting.
HARMLESS = re.compile(rb'[-!]?(?:text|eol|binary|diff|merge|whitespace|export-ignore|linguist-[\w-]+|lingust-generated)(?:=.*)?', re.DOTALL)
# A quoted pattern only with the escapes git knows: with another one git reads the line in a different way.
PATTERN = re.compile(rb'"(?:[^"\\]|\\(?:[abfnrtv"\\]|[0-3][0-7]{2}))*"|[^ \t\r"][^ \t\r]*')
CARRIAGE_RETURNS = b'eol=crlf'  # in a shell script they end a line that was to go on
WINDOWS_SCRIPTS = (b'.bat', b'.cmd', b'.ps1')
MACRO = re.compile(rb'"?\[attr\]')
BLANKS = re.compile(rb'[ \t\r]+')
LONGEST_LINE = 2000  # bytes; an older git cuts a longer one and reads its rest as a line of its own
NOT_READ = 'a line that cannot be read'


def unknown_setting(text: bytes) -> str:
    """The first setting that is not on the list, in plain ASCII; '' = none."""
    for line in text.removeprefix(b'\xef\xbb\xbf').split(b'\n'):
        if len(line) > LONGEST_LINE:
            return NOT_READ
        line = line.strip(b' \t\r')
        if not line or line.startswith(b'#'):
            continue
        pattern = PATTERN.match(line)
        if pattern is None:
            return NOT_READ
        if MACRO.match(line):
            return f'the macro {_named(pattern.group())}'
        for setting in BLANKS.split(line[pattern.end():]):
            if setting == CARRIAGE_RETURNS and not pattern.group().strip(b'"').lower().endswith(WINDOWS_SCRIPTS):
                return _named(setting)
            if setting and not HARMLESS.fullmatch(setting):
                return _named(setting.lstrip(b'-!').partition(b'=')[0])
    return ''


def _named(setting: bytes) -> str:
    return shown(setting.decode('utf-8', 'surrogateescape'))[:SHOWN_NAME] or 'a setting without a name'
