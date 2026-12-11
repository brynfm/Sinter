"""D4 text forms for privacy_scan (j277): `normal` = NFKC with invisible marks dropped; `bare` = `normal` with
nonspacing marks (Mn) removed, composed letters included (`ń` -> `n`), so a stray or added accent never hides a name
(review M1); casefold; and each form's span map back to the line. A line normalises whole, so the prefilter and the
spans see one text (review M2). Stdlib only."""
from __future__ import annotations

import functools
import sys
import unicodedata
from collections.abc import Iterator

VARIATION_SELECTORS = (*range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0), 0x034F, 0x180B, 0x180C, 0x180D)
CONJOINING_JAMO = (*range(0x1161, 0x1176), *range(0x11A8, 0x11C3))  # Hangul vowels, finals: compose algorithmically
CLUSTER_LIMIT = 32  # code points a cluster grows to by the NFKC compose test; bounds its cost per character
View = tuple[str, list[int], list[int]]  # form text; per form character its start and end in the line


@functools.cache
def _tables() -> tuple[dict[int, None], dict[int, str | None], frozenset[int]]:
    """One pass over Unicode. invisible: format characters (Cf: zero-width, soft hyphen, BOM, bidi) and variation
    marks, dropped. strip: Mn dropped, a letter holding marks -> without them. joiners: characters NFKC may compose
    onto the one before (a canonical pair's second part, conjoining jamo, what decomposes to a combining mark)."""
    invisible: dict[int, None] = dict.fromkeys(VARIATION_SELECTORS)
    marks: dict[int, None] = {}
    decomposable: list[tuple[str, list[str]]] = []
    for code in range(sys.maxunicode + 1):
        char = chr(code)
        category = unicodedata.category(char)
        if category == 'Cf':
            invisible[code] = None
        elif category == 'Mn':
            marks[code] = None
        if decomposition := unicodedata.decomposition(char):
            decomposable.append((char, decomposition.split()))
    seconds = {*CONJOINING_JAMO, *(int(parts[1], 16) for _, parts in decomposable
                                   if len(parts) == 2 and not parts[0].startswith('<'))}
    letters: dict[int, str] = {}
    joiners = set(seconds)
    for char, _ in decomposable:
        stripped = unicodedata.normalize('NFC', unicodedata.normalize('NFD', char).translate(marks))
        if stripped != char:
            letters[ord(char)] = stripped
        lead = unicodedata.normalize('NFKD', char)[0]
        if unicodedata.combining(lead) or ord(lead) in seconds:
            joiners.add(ord(char))
    return invisible, {**marks, **letters}, frozenset(joiners)


def normal(text: str) -> str:
    """NFKC, invisible marks dropped."""
    return text if text.isascii() else unicodedata.normalize('NFKC', text).translate(_tables()[0])


def bare(text: str) -> str:
    """`normal`, nonspacing marks removed (one character at a time: no NFKD pass over the text)."""
    norm = normal(text)
    return norm if norm.isascii() else norm.translate(_tables()[1])


def quick(text: str) -> Iterator[str]:
    """Casefolded forms to prefilter `text` on: `normal`, then `bare` when it differs (computed only if asked)."""
    if text.isascii():
        yield text.lower()
        return
    norm = normal(text)
    yield norm.casefold()
    stripped = norm.translate(_tables()[1])
    if stripped != norm:
        yield stripped.casefold()


@functools.lru_cache(maxsize=4096)
def _composes(cluster: str, char: str) -> bool:
    """True = NFKC joins `char` onto `cluster` (composes with it or reorders across it)."""
    nfkc = functools.partial(unicodedata.normalize, 'NFKC')
    return nfkc(cluster + char) != nfkc(cluster) + nfkc(char)


_normal_piece = functools.lru_cache(maxsize=4096)(normal)


def _normal_view(line: str) -> View:
    """`normal(line)`, spans per cluster: a character, its combining marks, and each next character NFKC composes
    onto it (conjoining jamo, two-part vowel signs, halfwidth sound marks). When the clusters' forms do not add up
    to the line's own form, every character spans the whole line."""
    joiners = _tables()[2]
    pieces: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    start, size = 0, len(line)
    while start < size:
        end = start + 1
        while end < size and line[end] >= '\x80' and (unicodedata.combining(line[end]) or (
                ord(line[end]) in joiners and end - start < CLUSTER_LIMIT and _composes(line[start:end], line[end]))):
            end += 1
        piece = line[start] if end == start + 1 and line[start] < '\x80' else _normal_piece(line[start:end])
        pieces.append(piece)
        if len(piece) == 1:
            starts.append(start)
            ends.append(end)
        else:
            starts += [start] * len(piece)
            ends += [end] * len(piece)
        start = end
    whole = normal(line)
    if ''.join(pieces) != whole:
        return whole, [0] * len(whole), [size] * len(whole)
    return whole, starts, ends


def views(line: str) -> tuple[View, View]:
    """`normal` and `bare` views of `line`, the same object when their texts are equal."""
    if line.isascii():
        view = (line, list(range(len(line))), list(range(1, len(line) + 1)))
        return view, view
    first = _normal_view(line)
    table = _tables()[1]
    text = first[0].translate(table)
    if text == first[0]:
        return first, first
    starts: list[int] = []
    ends: list[int] = []
    for char, start, end in zip(*first):
        count = len(table.get(ord(char), char) or '')
        starts += [start] * count
        ends += [end] * count
    return first, (text, starts, ends)


def folded(norm: str) -> tuple[str, list[int]]:
    """casefold, and for each folded character the index of the form character it came from."""
    if norm.isascii():
        return norm.lower(), list(range(len(norm)))
    chars: list[str] = []
    origin: list[int] = []
    for index, char in enumerate(norm):
        for folded_char in char.casefold():
            chars.append(folded_char)
            origin.append(index)
    return ''.join(chars), origin
