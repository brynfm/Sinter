"""Token redaction, path scrub and keep check for everything the rehearsal driver writes (spec install-from-link §5
Token; plan Task 9, I5, I6, M-1..M-3). Kept text order: redact token -> scrub paths -> keep check."""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import threading
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, TextIO
from urllib.parse import quote, quote_plus

WINDOW = 12
MARK = '[REDACTED]'
SK_ANT = re.compile(r'sk-ant-[A-Za-z0-9_-]{8,}')  # masked by redact, never a hit: other keys' shape, no leak
PUBLIC_PREFIX = 'sk-' + 'ant-oat01-'  # every OAuth token's public start; split: no tracked token-shaped literal
PUBLIC_PREFIX_FORM = re.compile(re.escape('sk-' + 'ant-') + '[a-z]+[0-9]+-')  # any key kind's start (oat01, api03)
LABELS = ('exact', 'window', 'base64-0', 'base64-1', 'base64-2', 'url')
_MASK_ONLY = ('public-window', 'sk-ant')
FIXED_NAMES = ('dev', 'home dir', 'some-project', 'sinter-rehearsal', 'rehearsal', 'rehearsal-pc', 'sinter', 'users')
GUARD_PLACEHOLDER = '<G>'
STAGE_PLACEHOLDER = '<S>'
HOME_PLACEHOLDER = '<home-folder>'
USER_PLACEHOLDER = '<user-name>'
MACHINE_PLACEHOLDER = '<machine-name>'
OUTSIDE_PLACEHOLDER = '<outside-path>'
UNPRINTABLE = '<unprintable>'
_BASE64_CORE_MIN = 8  # shorter cores match by chance
_BASE64_WINDOW = 16  # final fix 2 M1: windows over each encoded form; 12 token bytes
# a run of base64 characters, line breaks (raw or JSON-escaped) between: 76-col wrapped output reads as one run
_BASE64_RUN = re.compile(r'[A-Za-z0-9+/_-]+(?:(?:\r?\n|\\r\\n|\\n)[A-Za-z0-9+/_-]+)*')
_BASE64_BREAK = re.compile(r'\r|\n|\\r|\\n')
_NUL = re.compile('\x00+')
_PATH_CHAR = r'[^\s"\'<>|`]'  # a path runs to whitespace, a quote, `<>|` or a backtick
# continues over one space when the next word holds a separator (`D:\quux dir\x`); never ends on `\`: a JSON
# escape (`\"`, `\\`) is never cut in half
_PATH_TAIL = rf'{_PATH_CHAR}*(?:[ \t](?={_PATH_CHAR}*[\\/]){_PATH_CHAR}+)*(?<!\\)'
_OUTSIDE_PATH = re.compile(rf'(?:(?<![A-Za-z0-9])[A-Za-z]:[\\/]|(?<![\w/.:~$>\]\\-])/[A-Za-z]/){_PATH_TAIL}')


class SpawnFailed(Exception):
    """The spawner raised; message = redacted `<type>: <message>`, never the env."""


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _kept(text: str, start: int, end: int, dropped: re.Pattern[str]) -> tuple[str, list[int]]:
    """text[start:end] without `dropped` matches; positions[k] = index in text of kept char k."""
    pieces, positions, position = [], [], start
    for match in dropped.finditer(text, start, end):
        pieces.append(text[position:match.start()])
        positions.extend(range(position, match.start()))
        position = match.end()
    pieces.append(text[position:end])
    positions.extend(range(position, end))
    return ''.join(pieces), positions


def _literal_pattern(forms: list[str]) -> re.Pattern[str] | None:
    unique = sorted(set(form for form in forms if form), key=len, reverse=True)
    return re.compile('|'.join(re.escape(form) for form in unique)) if unique else None


class Redactor:
    """Redaction rule (I-5): exact value, every WINDOW-char window, every _BASE64_WINDOW-char window of base64 at 3
    byte offsets (standard and URL-safe alphabets; line breaks inside ignored), URL-encoded forms, `sk-ant-` + 8 or
    more token chars -> MARK; text with NULs (UTF-16) is checked NUL-stripped too. `hits` labels LABELS only: a window
    wholly inside the secret's PUBLIC_PREFIX_FORM start and the `sk-ant-` shape are masked but never a hit."""

    def __init__(self, secret: str) -> None:
        if not secret:
            raise ValueError('empty secret')
        width = min(WINDOW, len(secret))
        self._window_width = width
        self._exact = re.compile(re.escape(secret))
        windows = {secret[index:index + width] for index in range(len(secret) - width + 1)}
        public = prefix.group(0) if (prefix := PUBLIC_PREFIX_FORM.match(secret)) else ''
        self._public_windows = {public[index:index + width] for index in range(len(public) - width + 1)}
        # lookahead: overlapping windows all found, so a run of them merges into one span
        self._windows = re.compile('(?=(' + '|'.join(re.escape(window) for window in sorted(windows)) + '))')
        raw = secret.encode('utf-8')
        public_bytes = len(public.encode('utf-8'))
        self._base64: dict[int, dict[str, str]] = {}  # width -> window -> label ('public-window': mask only)
        for offset in range(3):
            first = (3 - offset) % 3  # secret starting at byte offset mod 3 -> its core starts a 3-byte group
            core = raw[first:]
            core = core[:len(core) - len(core) % 3]
            for form in (base64.b64encode(core).decode(), base64.urlsafe_b64encode(core).decode()):
                if len(form) < _BASE64_CORE_MIN:
                    continue
                width = min(_BASE64_WINDOW, len(form))
                windows = self._base64.setdefault(width, {})
                for index in range(len(form) - width + 1):
                    last_byte = first + (6 * (index + width) - 1) // 8
                    label = 'public-window' if last_byte < public_bytes else f'base64-{offset}'
                    if windows.get(form[index:index + width]) in (None, 'public-window'):
                        windows[form[index:index + width]] = label
        every = ''.join(f'%{byte:02X}' for byte in raw)
        url_forms = [quote(secret, safe=''), quote_plus(secret, safe=''), every]
        url_forms += [re.sub(r'%[0-9A-F]{2}', lambda match: match.group(0).lower(), form) for form in url_forms]
        self._url = _literal_pattern([form for form in url_forms if form != secret])

    def _spans(self, text: str) -> dict[str, list[tuple[int, int]]]:
        found: dict[str, list[tuple[int, int]]] = {label: [] for label in (*LABELS, *_MASK_ONLY)}
        found['exact'] = [match.span() for match in self._exact.finditer(text)]
        exact = found['exact']
        for match in self._windows.finditer(text):
            span = (match.start(), match.start() + self._window_width)
            if match.group(1) in self._public_windows:
                found['public-window'].append(span)
            elif not any(start <= span[0] and span[1] <= end for start, end in exact):  # inside exact = that hit
                found['window'].append(span)
        found['window'] = _merge(found['window'])
        for label, spans in self._base64_spans(text).items():
            found[label] += _merge(spans)
        if self._url is not None:
            found['url'] = [match.span() for match in self._url.finditer(text)]
        found['sk-ant'] = [match.span() for match in SK_ANT.finditer(text)]
        return found

    def _base64_spans(self, text: str) -> dict[str, list[tuple[int, int]]]:
        found: dict[str, list[tuple[int, int]]] = {}
        least = min(self._base64, default=0)
        for run in _BASE64_RUN.finditer(text):
            if not least or run.end() - run.start() < least:
                continue
            kept, positions = _kept(text, run.start(), run.end(), _BASE64_BREAK)
            for width, windows in self._base64.items():
                for index in range(len(kept) - width + 1):
                    if label := windows.get(kept[index:index + width]):
                        found.setdefault(label, []).append((positions[index], positions[index + width - 1] + 1))
        return found

    def _all_spans(self, text: str) -> dict[str, list[tuple[int, int]]]:
        found = self._spans(text)
        if '\x00' in text:  # final fix 2 M5: UTF-16 / NUL-interleaved text, spans mapped back
            kept, positions = _kept(text, 0, len(text), _NUL)
            for label, spans in self._spans(kept).items():
                found[label] += [(positions[start], positions[end - 1] + 1) for start, end in spans if end > start]
        return found

    def hits(self, text: str) -> list[str]:
        found = self._all_spans(text)
        return [label for label in LABELS if found[label]]

    def redact(self, text: str) -> str:
        spans = _merge([span for spans in self._all_spans(text).values() for span in spans])
        pieces, position = [], 0
        for start, end in spans:
            pieces += [text[position:start], MARK]
            position = end
        pieces.append(text[position:])
        return ''.join(pieces)


@dataclass(frozen=True)
class ScrubRoots:
    stage: str
    guard: str
    real_home: str
    programs: Mapping[str, str]  # placeholder -> folder: the named allowlist for program paths under the real home (I6)
    user: str
    machine: str


def path_forms(path: str) -> list[str]:
    """As given, `/`-separated, MSYS `/c/...`, JSON-escaped (each `\\` doubled), JSON inside JSON (each `\\` four
    times); duplicates dropped."""
    trimmed = path.rstrip('\\/') if len(path.rstrip('\\/')) > 2 else path
    slashed = trimmed.replace('\\', '/')
    forms = [trimmed, slashed]
    drive = re.match(r'^([A-Za-z]):/', slashed + '/')
    if drive:
        forms.append('/' + drive.group(1).lower() + slashed[2:])
    if '\\' in trimmed:
        forms += [trimmed.replace('\\', '\\\\'), trimmed.replace('\\', '\\\\\\\\')]
    unique: list[str] = []
    for form in forms:
        if form and form not in unique:
            unique.append(form)
    return unique


def path_pattern(path: str) -> re.Pattern[str] | None:
    """Any path form of `path`, any case, no letter or digit right after; None for an empty path."""
    if not path:
        return None
    forms = sorted(path_forms(path), key=len, reverse=True)
    # IGNORECASE per form (M-1), never a casefolded index; no letter or digit right after (`C:\Users\zor` != `...\zorbo`)
    return re.compile('(?:' + '|'.join(re.escape(form) for form in forms) + ')(?![A-Za-z0-9])', re.IGNORECASE)


def _word_pattern(name: str) -> re.Pattern[str] | None:
    if not name:
        return None
    return re.compile(r'(?<![A-Za-z0-9])' + re.escape(name) + r'(?![A-Za-z0-9])', re.IGNORECASE)


def scrub_paths(text: str, roots: ScrubRoots) -> str:
    """Order (M-1): programs -> `<G>` -> `<S>` -> real home -> any other drive path (`X:\\`, `X:/`, MSYS `/x/`,
    escaped forms) -> `<outside-path>` -> user and machine; `<G>` = `<S>` + `.guard`. Outside step before names:
    `D:\\zorbo\\x` goes whole, never `D:\\<user-name>`. User and machine longest first: machine `ZORBO-X` with user
    `zorbo` never leaves `<user-name>-X`. Residual (stated): 8.3 short names (`C:\\SINTER~1`, `LONGNA~1`) are not
    covered; UNC (`\\\\server\\share`) and POSIX paths (`/home/x`) stay."""
    steps: list[tuple[re.Pattern[str] | None, str]] = []
    for placeholder, folder in sorted(roots.programs.items(), key=lambda item: len(item[1]), reverse=True):
        steps.append((path_pattern(folder), placeholder))
    steps += [(path_pattern(roots.guard), GUARD_PLACEHOLDER), (path_pattern(roots.stage), STAGE_PLACEHOLDER),
              (path_pattern(roots.real_home), HOME_PLACEHOLDER), (_OUTSIDE_PATH, OUTSIDE_PLACEHOLDER)]
    names = sorted([(roots.user, USER_PLACEHOLDER), (roots.machine, MACHINE_PLACEHOLDER)],
                   key=lambda item: len(item[0]), reverse=True)
    steps += [(_word_pattern(name), placeholder) for name, placeholder in names]
    for pattern, placeholder in steps:
        if pattern is not None:
            text = pattern.sub(lambda _match, value=placeholder: value, text)
    return text


def scrub(text: str, redactor: Redactor, roots: ScrubRoots) -> str:
    return scrub_paths(redactor.redact(text), roots)


def _escaped(value: str) -> list[str]:
    """M5: JSON's ASCII escapes of a non-ASCII value (`\\u00f8`), once and twice, either case; [] for ASCII."""
    if not value or value.isascii():
        return []
    forms = [json.dumps(each)[1:-1] for each in dict.fromkeys([value, value.lower(), value.upper()])]
    return forms + [json.dumps(form)[1:-1] for form in forms]


def keep_hits(text: str, redactor: Redactor, roots: ScrubRoots) -> list[str]:
    """Token rule + any form of real home, user, machine (whole words, M-2); run on scrubbed text."""
    labels = redactor.hits(text)
    lowered = text.lower()
    home = path_forms(roots.real_home) if roots.real_home else []
    if any(form.lower() in lowered for form in home + [each for form in home for each in _escaped(form)]):
        labels.append('real-home')
    for label, name in (('user', roots.user), ('machine', roots.machine)):
        pattern = _word_pattern(name)
        if pattern is not None and (pattern.search(text) or any(form.lower() in lowered for form in _escaped(name))):
            labels.append(label)
    return labels


def _vocabulary(roots: ScrubRoots) -> list[str]:
    placeholders = [*roots.programs, GUARD_PLACEHOLDER, STAGE_PLACEHOLDER, HOME_PLACEHOLDER, OUTSIDE_PLACEHOLDER,
                    USER_PLACEHOLDER, MACHINE_PLACEHOLDER, MARK]
    return [*FIXED_NAMES, *(placeholder.strip('<>[]') for placeholder in placeholders)]


def name_collisions(roots: ScrubRoots) -> list[str]:
    """User or machine name as a whole word inside FIXED_NAMES or a placeholder: every kept file would hit (M-2)."""
    collisions: list[str] = []
    vocabulary = _vocabulary(roots)
    for name in (roots.user, roots.machine):
        pattern = _word_pattern(name)
        if pattern is not None and name not in collisions and any(pattern.search(item) for item in vocabulary):
            collisions.append(name)
    return collisions


def _file_texts(data: bytes) -> list[str]:
    texts = [data.decode('latin-1')]  # ASCII token bytes map 1:1 whatever the encoding around them
    if b'\x00' in data:
        texts += [data.decode('utf-16-le', errors='ignore'), data[1:].decode('utf-16-le', errors='ignore')]
    return texts


def scan_tree(root: Path, redactor: Redactor) -> list[Path]:
    """Files under `root` holding the token by the token rule only (`<S>`/`<G>` hold real program paths, I6).
    Fail closed: an unreadable file, a folder it cannot list, a root that is not a folder -> that path is a hit.
    Residual (stated): compressed content (git objects, packs, zip) is not inflated: a token inside is unseen."""
    if not root.is_dir():
        return [root]
    found: list[Path] = []

    def listing_failed(error: OSError) -> None:
        found.append(Path(error.filename) if error.filename else root)

    for folder, dirs, files in os.walk(root, onerror=listing_failed):
        for name in list(dirs):  # ledger T9: a folder link leads outside the tree: a hit, never followed
            if (link := Path(folder) / name).is_symlink() or link.is_junction():
                found.append(link)
                dirs.remove(name)
        for name in files:
            path = Path(folder) / name
            try:
                data = path.read_bytes()
            except OSError:
                found.append(path)
                continue
            if any(redactor.hits(text) for text in _file_texts(data)):
                found.append(path)
    return sorted(found)


def _message(value: object) -> str:
    try:
        return str(value)
    except BaseException:
        return UNPRINTABLE


def _type_name(kind: object) -> str:
    name = getattr(kind, '__name__', None)
    return name if isinstance(name, str) else UNPRINTABLE


def _line(redactor: Redactor, kind: object, value: object) -> str:
    return redactor.redact(f'{_type_name(kind)}: {_message(value)}')


def safe_spawn(spawner: Callable, argv: list[str], env: dict[str, str], cwd, redactor: Redactor):
    """spawner(argv, env, cwd); any exception -> SpawnFailed(redacted type + message), chain cut (never env)."""
    failure = None
    try:
        return spawner(argv, env, cwd)
    except Exception as exc:
        failure = _line(redactor, type(exc), exc)
    raise SpawnFailed(failure)  # outside the except block: no __context__ holding the original


def install_redacting_hooks(redactor: Redactor, stream: TextIO | None = None) -> None:
    """sys.excepthook, threading.excepthook, sys.unraisablehook, warnings.showwarning -> `<type>: <redacted message>`
    only, no traceback (I5, M-3). `stream` None = sys.stderr at write time. A hook never raises."""

    def write(line: str) -> None:
        try:
            (stream if stream is not None else sys.stderr).write(line + '\n')
        except BaseException:
            pass

    def exception_hook(kind, value, _traceback) -> None:
        try:
            write(_line(redactor, kind, value))
        except BaseException:
            pass

    def thread_hook(args) -> None:
        try:
            if args.exc_type is SystemExit:
                return
            write(_line(redactor, args.exc_type, args.exc_value))
        except BaseException:
            pass

    def unraisable_hook(unraisable) -> None:
        try:
            write(_line(redactor, unraisable.exc_type, unraisable.exc_value))
        except BaseException:
            pass

    def show_warning(message, category, _filename, _lineno, file=None, line=None) -> None:
        try:
            write(_line(redactor, category, message))
        except BaseException:
            pass

    sys.excepthook = exception_hook
    threading.excepthook = thread_hook
    sys.unraisablehook = unraisable_hook
    warnings.showwarning = show_warning
