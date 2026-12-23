"""A text as an interpreter reads it: escaped and look-alike letters written out, comments and long blanks between two
tokens made one blank, a line that goes on joined to the next. The rules search this beside the text as written, so
nothing folded away here is lost.
"""
from __future__ import annotations

import re
import unicodedata
from typing import NamedTuple

LETTER = r'([3-7][0-9a-fA-F]|2[dD])'
ESCAPED = re.compile(rf'\\(?:u\{{0*{LETTER}\}}|u00{LETTER}|U000000{LETTER}|x{LETTER}|(1[0-7]{{2}}|0?55))')
WRITTEN_OUT = re.compile(r'[A-Za-z0-9_-]')  # a quote or a bracket would change what is text and what is code
COMMENT = re.compile(r'/\*|//|<!--')
LINE_END = re.compile('[\n\u2028\u2029]')
BLANKS = re.compile(r'\s{2,}')
FEW_BLANKS = 9  # what the rules step over themselves
NEAR = 3  # lines kept on each side of an added one, blank ones not counted: a call can be broken over lines


class Folded(NamedTuple):
    lines: list[str]
    places: list[range]  # of each of these lines: the indexes of the written lines it holds


def plain(line: str) -> str:
    """Full-width and other look-alike letters folded, escaped letters, digits, `_` and `-` written out."""
    if not line.isascii():
        line = unicodedata.normalize('NFKC', line)
    if '\\' in line:
        line = ESCAPED.sub(_letter, line)
    return line


def _letter(match: re.Match) -> str:
    letter = chr(int(match.group(5), 8) if match.group(5) else int(next(filter(None, match.groups())), 16))
    return letter if WRITTEN_OUT.fullmatch(letter) else match.group(0)


def without_comments(text: str) -> str:
    """Every comment as one blank, its line ends kept. A mark in a string counts as one too; what that hides is why a
    guarded name before a mark is a flag of its own."""
    parts, place, last_close = [], 0, text.rfind('*/')
    while match := COMMENT.search(text, place):
        parts.append(text[place:match.start()])
        if match.group() != '/*':
            ended = LINE_END.search(text, match.end())
            place = ended.start() if ended else len(text)
        elif match.end() <= last_close:
            place = text.index('*/', match.end()) + 2
        else:  # never closed, so none
            parts.append('/*')
            place = match.end()
            continue
        parts.append(' ' + '\n' * text.count('\n', match.start(), place))
    return ''.join((*parts, text[place:]))


def folded(lines: list[str], strip: bool, goes_on: str = '\\') -> tuple[Folded, set[int]]:
    """Every line with something on it, one blank before it where it had any, and which of them were folded; with
    `strip` without comments, and only what that changed counts. `goes_on`: the mark that joins the next line to one."""
    written = list(map(plain, lines))
    bare = without_comments('\n'.join(written)).split('\n') if strip else written
    found, changed, parts, start, blanks, touched = Folded([], []), set(), [], 0, 0, False
    for number, line in enumerate(bare):
        text = line.strip()
        lead = len(line) - len(line.lstrip())
        if strip:
            touched |= line != written[number]
        elif text:
            touched |= bool(BLANKS.search(text)) or line != lines[number] or blanks + lead > FEW_BLANKS
        if not text and not parts:
            blanks += len(line) + 1
            continue
        start = start if parts else number
        joins = text.endswith(goes_on) and not text.endswith(goes_on * 2) and number + 1 < len(bare)
        parts.append(' ' * bool(lead) + (text[:-1] if joins else text))
        touched |= joins and not strip
        if joins:
            continue
        if touched:
            changed.add(len(found.lines))
        found.lines.append(BLANKS.sub(' ', ''.join(parts)))
        found.places.append(range(start, number + 1))
        parts, blanks, touched = [], len(line) - len(line.rstrip()) + 1, False
    return found, changed
