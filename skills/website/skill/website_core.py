"""Website checker core: findings, check registry, discovery, page model, waivers, output, exit codes."""
from __future__ import annotations

import fnmatch
import importlib
import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Iterator
from urllib.parse import unquote, urlsplit

from website_css import Declaration, KeyframesRule, Rule, Stylesheet, parse_css
from website_html import Document, Element, find_all, iter_elements, parse_html, visible_text

KINDS = ('hard', 'taste', 'warn', 'seo')
SEVERITIES = ('FAIL', 'WARN')
SCOPES = ('page', 'component')
COMMANDS = ('design', 'seo')
# Kind -> severity when a check's hit names none; seo checks name theirs (most are WARN).
DEFAULT_SEVERITY = {'hard': 'FAIL', 'taste': 'FAIL', 'warn': 'WARN', 'seo': 'WARN'}
COMMAND_MODULES = {'design': ('website_design', 'website_render'), 'seo': ('website_seo',)}

SKIPPED_DIRECTORIES = frozenset({'node_modules', 'vendor', '.venv', 'coverage', '.git'})
HTML_SUFFIXES = ('.html', '.htm')
CSS_SUFFIXES = ('.css',)
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_OUTPUT_LINES = 40
MAX_EVIDENCE_CHARS = 160
MAX_LINES_PER_GROUP = 3
MIN_REASON_CHARS = 24
MAX_PAGE_WAIVERS = 3
WAIVERS_FILE_NAME = 'website-waivers.txt'

SEVERITY_ORDER = {'FAIL': 0, 'WARN': 1}
KIND_ORDER = {'hard': 0, 'taste': 1, 'seo': 2, 'warn': 3}


class UsageError(Exception):
    """Bad arguments or paths: exit 2."""


# Findings and registry -------------------------------------------------------------------------

@dataclass
class Finding:
    id: str
    kind: str
    severity: str
    file: str
    line: int
    evidence: str
    status: str = 'open'  # open | waived | confirmed

    def key(self) -> tuple:
        return (self.id, self.file, self.line, self.evidence)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Hit:
    """What a check yields; the core adds id and kind."""
    file: str
    line: int
    evidence: str
    severity: str | None = None


@dataclass
class CheckInfo:
    id: str
    kind: str
    scopes: tuple[str, ...]
    command: str
    function: Callable[['Page'], Iterable[Hit]]
    content: bool = False  # reads page content: skipped on a JS-shell page
    css_only: bool = False  # reads page.styles only: hits memoised per stylesheet set
    render: bool = False   # browser check (website_render): never run by run_checks


_REGISTRY: dict[tuple[str, str], CheckInfo] = {}


def check(check_id: str, kind: str, scopes: tuple[str, ...] = SCOPES, command: str = 'design',
          content: bool = False, css_only: bool = False, render: bool = False):
    """Register a check. The same function may be registered under several commands (img-alt, lang)."""
    if kind not in KINDS:
        raise ValueError(f'unknown kind {kind}')
    if command not in COMMANDS:
        raise ValueError(f'unknown command {command}')
    if not scopes or any(scope not in SCOPES for scope in scopes):
        raise ValueError(f'bad scopes {scopes}')

    def register(function):
        key = (command, check_id)
        existing = _REGISTRY.get(key)
        if existing and (existing.function.__module__, existing.function.__qualname__) != (
                function.__module__, function.__qualname__):
            raise ValueError(f'check {check_id} registered twice for {command}')
        _REGISTRY[key] = CheckInfo(check_id, kind, tuple(scopes), command, function, content, css_only, render)
        return function
    return register


def _load_command_modules(command: str) -> None:
    for name in COMMAND_MODULES[command]:
        try:
            importlib.import_module(name)
        except ModuleNotFoundError as error:
            if error.name != name:  # a module that exists but fails inside is a crash, not "not built"
                raise


def registry(command: str) -> list[CheckInfo]:
    """The checks of a command, in registration order: the list the reference docs must match."""
    _load_command_modules(command)
    return [info for (owner, _), info in _REGISTRY.items() if owner == command]


def known_kinds() -> dict[str, str]:
    """id -> kind over every command (waiver validation)."""
    kinds: dict[str, str] = {}
    for command in COMMANDS:
        for info in registry(command):
            kinds.setdefault(info.id, info.kind)
    return kinds


def clip(text: str, limit: int = MAX_EVIDENCE_CHARS) -> str:
    text = ' '.join(text.split())
    return text if len(text) <= limit else text[:limit - 3] + '...'


# JS-shell detector (shared with SEO server-rendered) -------------------------------------------

JS_SHELL_IDS = ('root', 'app', '__next', '__nuxt')
JS_SHELL_WORDS = 50


@dataclass
class ShellFacts:
    words: int
    marker: str | None


def js_shell_facts(document: Document) -> ShellFacts:
    words = len(visible_text(document).split())
    marker = None
    for element in iter_elements(document):
        if (element.tag == 'div' and element.attrs.get('id') in JS_SHELL_IDS
                and not visible_text(element)):
            marker = f'empty div#{element.attrs["id"]}'
            break
    if marker is None and 'enable javascript' in ' '.join(document.root.text_content().lower().split()):
        marker = '"enable javascript"'
    return ShellFacts(words, marker)


def is_js_shell(document: Document) -> bool:
    facts = js_shell_facts(document)
    return facts.words < JS_SHELL_WORDS and facts.marker is not None


# Page model ------------------------------------------------------------------------------------

def print_only(media: str) -> bool:
    """A media query list that matches print alone (`print`, `only print`, `print and (...)`); never
    `screen, print`, `not print` or an empty list."""
    queries = [query.split() for query in media.lower().split(',')]
    for words in queries:
        if words[:1] == ['only']:
            words = words[1:]
        if words[:1] != ['print']:
            return False
    return True


def rule_print_only(rule: Rule) -> bool:
    return any(at_rule.lower().startswith('@media') and print_only(at_rule[len('@media'):])
               for at_rule in rule.at_rules)


@dataclass
class StyleSource:
    sheet: Stylesheet
    file: str        # display path of the file the CSS text sits in
    first_line: int  # line of the CSS text's first character in that file
    origin: str      # link | import | style | file
    text: str
    media: str = ''  # <link media> / <style media> it came in under, inherited by its @imports

    @property
    def print_only(self) -> bool:
        return print_only(self.media)


@dataclass
class ScriptSource:
    file: str
    first_line: int
    text: str
    element: Element | None


@dataclass
class DeclarationSite:
    file: str
    selector: str | None     # None for a style="" attribute
    declaration: Declaration
    rule: Rule | None
    element: Element | None  # set for a style="" attribute
    sheet_print_only: bool = False  # its stylesheet is linked for print alone

    @property
    def print_only(self) -> bool:
        """Applies in print alone: a print-only sheet or an @media print rule."""
        return self.sheet_print_only or (self.rule is not None and rule_print_only(self.rule))

    @property
    def line(self) -> int:
        return self.declaration.line

    def evidence(self) -> str:
        text = f'{self.declaration.property}: {self.declaration.value}'
        if self.element is not None:
            return f'<{self.element.tag}> style="{text}"'
        return f'{self.selector} {{ {text} }}'


@dataclass(eq=False)
class Page:
    file: str
    scope: str
    root: Path
    path: Path | None = None
    document: Document | None = None
    styles: list[StyleSource] = field(default_factory=list)
    scripts: list[ScriptSource] = field(default_factory=list)
    is_landing: bool = False
    # (name, style_key) -> value; run_design shares one dict across pages so a stylesheet set is scanned once
    cache: dict = field(default_factory=dict, repr=False)

    @property
    def style_key(self) -> tuple:
        """Identity of the page's stylesheet set: Loader shares one Stylesheet object per file; media too (a
        sheet linked for print on one page and for screen on another checks apart)."""
        return tuple((id(source.sheet), source.media) for source in self.styles)

    def memo(self, name, compute: Callable[[], object]):
        """compute() once per name and stylesheet set; only for work that reads page.styles alone."""
        key = (name, self.style_key)
        if key not in self.cache:
            self.cache[key] = compute()
        return self.cache[key]

    @property
    def sheets(self) -> list[Stylesheet]:
        return [source.sheet for source in self.styles]

    @property
    def files(self) -> list[str]:
        """The page's own file then each stylesheet file, once each."""
        seen = [self.file]
        for source in self.styles:
            if source.file not in seen:
                seen.append(source.file)
        return seen

    def rules(self) -> Iterator[tuple[StyleSource, Rule]]:
        for source in self.styles:
            for rule in source.sheet.rules:
                yield source, rule

    def declarations(self, include_inline: bool = True) -> Iterator[DeclarationSite]:
        for source, rule in self.rules():
            for declaration in rule.declarations:
                yield DeclarationSite(source.file, rule.selector, declaration, rule, None, source.print_only)
        if include_inline:
            yield from self.inline_declarations()

    def inline_declarations(self) -> Iterator[DeclarationSite]:
        if self.document is not None:
            for element, _, declarations in self.document.inline_styles:
                for declaration in declarations:
                    yield DeclarationSite(self.file, None, declaration, None, element)

    def keyframes(self) -> dict[str, list[KeyframesRule]]:
        """name -> every @keyframes variant of that name across the page's sheets, source order."""
        merged: dict[str, list[KeyframesRule]] = {}
        for sheet in self.sheets:
            for name, variants in sheet.keyframes.items():
                merged.setdefault(name, []).extend(variants)
        return merged


# Discovery and loading -------------------------------------------------------------------------

@dataclass
class DesignOptions:
    paths: list[str]
    root: str | None = None
    waivers: str | None = None
    excludes: list[str] = field(default_factory=list)
    scope: str | None = None    # forces every file's scope; None = HTML page, lone CSS component
    landing: str | None = None


def display_path(path: Path, root: Path) -> str:
    """Path relative to the root (posix) when under it, else absolute posix."""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _is_external(href: str) -> bool:
    parts = urlsplit(href)
    return bool(parts.scheme or parts.netloc) or href.startswith('//')


class Loader:
    def __init__(self, root: Path, excludes: list[str]):
        self.root = root
        self.excludes = list(excludes)
        self.texts: dict[Path, str | None] = {}
        self.sheets: dict[Path, Stylesheet] = {}
        self.excluded: set[Path] = set()
        self.findings: list[Finding] = []
        self.listings: dict[Path, list[str]] = {}

    def display(self, path: Path) -> str:
        return display_path(path, self.root)

    def is_excluded(self, path: Path) -> bool:
        relative = self.display(path)
        if any(part in SKIPPED_DIRECTORIES for part in Path(relative).parts[:-1]):
            return True
        for pattern in self.excludes:
            candidates = [pattern] + ([pattern[3:]] if pattern.startswith('**/') else [])
            for candidate in candidates:
                if fnmatch.fnmatch(relative, candidate) or fnmatch.fnmatch(path.name, candidate):
                    return True
        return False

    def note_excluded(self, path: Path) -> None:
        self.excluded.add(path)

    def read(self, path: Path) -> str | None:
        if path in self.texts:
            return self.texts[path]
        text = None
        try:
            size = path.stat().st_size
            if size > MAX_FILE_BYTES:
                self.findings.append(Finding(
                    'file-too-large', 'warn', 'WARN', self.display(path), 1,
                    f'{size} bytes, over {MAX_FILE_BYTES // (1024 * 1024)} MB: not checked'))
            else:
                text = path.read_text(encoding='utf-8-sig', errors='replace')
        except OSError:
            text = None
        self.texts[path] = text
        return text

    def resolve(self, href: str, base_file: Path) -> Path | None:
        """Local file a link points at; None when external or empty."""
        href = href.strip()
        if not href or _is_external(href):
            return None
        path_part = unquote(urlsplit(href).path)
        if not path_part:
            return None
        if path_part.startswith('/'):
            return Path(os.path.normpath(self.root / path_part.lstrip('/')))
        return Path(os.path.normpath(base_file.parent / path_part))

    def disk_spelling(self, path: Path) -> Path | None:
        """path as the disk spells it, each part under the root matched case-insensitively; None: no such file."""
        try:
            parts = path.relative_to(self.root).parts
            current = self.root
        except ValueError:
            parts, current = (path.name,), path.parent
        for part in parts:
            if current not in self.listings:
                try:
                    self.listings[current] = sorted(os.listdir(current))
                except OSError:
                    self.listings[current] = []
            names = self.listings[current]
            if part not in names:
                folded = [name for name in names if name.casefold() == part.casefold()]
                if not folded:
                    return None
                part = folded[0]
            current = current / part
        return current if current.is_file() else None

    def stylesheet(self, path: Path, origin: str, seen: set[Path], media: str = '') -> list[StyleSource]:
        """The sheet at path with its @imports first (cascade order); each file once per page."""
        if path in seen:
            return []
        seen.add(path)
        if path not in self.sheets:
            text = self.read(path)
            if text is None:
                return []
            self.sheets[path] = parse_css(text, self.display(path))
        sheet = self.sheets[path]
        sources = self.imports(sheet, path, seen, media)
        sources.append(StyleSource(sheet, self.display(path), 1, origin, self.texts[path] or '', media))
        return sources

    def imports(self, sheet: Stylesheet, base_file: Path, seen: set[Path], media: str = '') -> list[StyleSource]:
        sources: list[StyleSource] = []
        for line, href in sheet.imports:
            target = self.resolve(href, base_file)
            if target is None:
                continue
            if self.is_excluded(target):
                self.note_excluded(target)
                continue
            if not target.is_file():
                self.findings.append(Finding(
                    'stylesheet-missing', 'warn', 'WARN', sheet.source, line, f'@import {href}: no such file'))
                continue
            sources.extend(self.stylesheet(target, 'import', seen, media))
        return sources


def _site_files(folder: Path) -> Iterator[Path]:
    for current, _, files in os.walk(folder):
        for name in files:
            if name.lower().endswith(HTML_SUFFIXES + CSS_SUFFIXES):
                yield Path(current) / name


def _walk(folder: Path, loader: Loader) -> Iterator[Path]:
    """Files under folder; library folders pruned, their HTML/CSS files noted excluded (Summary count)."""
    for current, directories, files in os.walk(folder):
        kept = []
        for name in sorted(directories):
            if name not in SKIPPED_DIRECTORIES:
                kept.append(name)
            elif name != '.git':  # .git: no site files, often huge: pruned uncounted
                for path in _site_files(Path(current) / name):
                    loader.note_excluded(path)
        directories[:] = kept
        for name in sorted(files):
            yield Path(current) / name


def discover(paths: list[Path], loader: Loader) -> tuple[list[Path], list[Path]]:
    """(html files, css files) under the given paths, excludes applied, each once."""
    html_files: list[Path] = []
    css_files: list[Path] = []
    seen: set[Path] = set()
    for given in paths:
        if given.is_file():
            candidates: Iterable[Path] = [given]
        elif given.is_dir():
            candidates = _walk(given, loader)
        else:
            raise UsageError(f'no such file or folder: {given}')
        for path in candidates:
            suffix = path.suffix.lower()
            if suffix not in HTML_SUFFIXES + CSS_SUFFIXES or path in seen:
                continue
            seen.add(path)
            if loader.is_excluded(path):
                loader.note_excluded(path)
                continue
            (html_files if suffix in HTML_SUFFIXES else css_files).append(path)
    return html_files, css_files


def build_page(path: Path, loader: Loader, scope: str, is_landing: bool, text: str | None = None,
               require_page: bool = False) -> Page | None:
    """text: the markup to parse instead of the file (the rendered DOM). require_page: None for a fragment."""
    if text is None:
        text = loader.read(path)
    if text is None:
        return None
    display = loader.display(path)
    document = parse_html(text, display)
    if require_page and not is_page(document):
        return None
    page = Page(display, scope, loader.root, path, document, is_landing=is_landing)
    for line, message in getattr(document, 'errors', ()):
        loader.findings.append(Finding('parse-error', 'warn', 'WARN', display, line, message))
    seen: set[Path] = set()
    for line, href, *rest in document.stylesheet_links:  # (line, href[, media])
        target = loader.resolve(href, path)
        if target is None:
            continue
        if loader.is_excluded(target):
            loader.note_excluded(target)
            continue
        spelled = loader.disk_spelling(target)
        if spelled is None:
            loader.findings.append(Finding(
                'stylesheet-missing', 'warn', 'WARN', display, line, f'<link href="{href}">: no such file'))
            continue
        if str(spelled) != str(target):  # loads on Windows and macOS, 404 on a Linux host
            loader.findings.append(Finding(
                'stylesheet-missing', 'warn', 'WARN', display, line,
                f'<link href="{href}">: the file is {loader.display(spelled)}, case differs (404 on Linux hosts)'))
            if not target.is_file():
                continue
            target = spelled
        page.styles.extend(loader.stylesheet(target, 'link', seen, rest[0] if rest else ''))
    for line, css, *rest in document.style_blocks:  # (line, css[, media])
        media = rest[0] if rest else ''
        sheet = parse_css(css, display, first_line=line)
        page.styles.extend(loader.imports(sheet, path, seen, media))
        page.styles.append(StyleSource(sheet, display, line, 'style', css, media))
    for element in iter_elements(document):
        if element.tag != 'script':
            continue
        source = element.attrs.get('src')
        if source is None:
            page.scripts.append(ScriptSource(display, element.line, element.text_content(), element))
            continue
        target = loader.resolve(source, path)
        if target is None:
            continue
        if loader.is_excluded(target):
            loader.note_excluded(target)
            continue
        if not target.is_file():
            continue
        script_text = loader.read(target)
        if script_text is not None:
            page.scripts.append(ScriptSource(loader.display(target), 1, script_text, element))
    return page


_DOCTYPE_START = re.compile(r'\s*<!doctype', re.IGNORECASE)
PAGE_MARKERS = ('html', 'head', 'title', 'body', 'meta', 'h1')


def is_page(document: Document) -> bool:
    """A page has a doctype, <html> or <head> (HTML5 may omit both tags) or <title>, <body>, <meta>, <h1>; a bare
    fragment (a nav partial, a google<hex>.html verification file) has none."""
    if _DOCTYPE_START.match(document.source.lstrip('\ufeff')):
        return True
    return any(find_all(document, tag) for tag in PAGE_MARKERS)


def component_page(path: Path, loader: Loader, scope: str) -> Page | None:
    sources = loader.stylesheet(path, 'file', set())
    if not sources:
        return None
    return Page(loader.display(path), scope, loader.root, path, None, sources)


# Waivers ---------------------------------------------------------------------------------------

IN_FILE_PATTERN = re.compile(r'website:\s*(waive|confirm)\b[ \t]*(\S*)[ \t]*(.*)', re.IGNORECASE)
WAIVERS_LINE_PATTERN = re.compile(r'^(?:website:\s*)?(waive|confirm|exclude)\b\s*(\S*)\s*(.*)$', re.IGNORECASE)


@dataclass
class Waiver:
    action: str  # waive | confirm
    id: str
    reason: str
    file: str
    line: int
    project: bool = False  # from the waivers file
    text: str | None = None  # confirm "<text>": silences hits whose evidence contains it


def _normal_reason(reason: str) -> str:
    return ' '.join(reason.casefold().split())


def _clean_reason(reason: str) -> str:
    reason = reason.strip()
    for closer in ('*/', '-->'):
        if reason.endswith(closer):
            reason = reason[:-len(closer)].rstrip()
    return reason


def _clean_id(raw: str) -> str:
    return raw.rstrip(':')


_QUOTED = re.compile(r'"([^"]*)"\s*(.*)', re.DOTALL)


def _split_confirm_text(reason: str) -> tuple[str | None, str]:
    """confirm <id> "<text>" <reason> -> (text, reason); no leading quote -> (None, reason)."""
    match = _QUOTED.match(reason)
    if not match:
        return None, reason
    return match.group(1), match.group(2).strip()


def _refusal(waiver: Waiver, kinds: dict[str, str], seen_reasons: set[str]) -> str | None:
    kind = kinds.get(waiver.id)
    if kind is None:
        return f'unknown id {waiver.id or "(none)"}'
    if waiver.action == 'waive' and kind == 'hard':
        return f'{waiver.id} is hard: fix it, a hard check is never waived'
    if waiver.action == 'waive' and kind != 'taste':
        return f'{waiver.id} is {kind}: waivers are for taste checks; a WARN takes confirm'
    if waiver.text is not None and not waiver.text.strip():
        return 'empty quoted text: quote words from the hit evidence'
    if len(waiver.reason) < MIN_REASON_CHARS:
        return f'reason under {MIN_REASON_CHARS} chars: say why'
    normal = _normal_reason(waiver.reason)
    if normal in seen_reasons:
        return 'same reason twice in one file: give each its own why'
    seen_reasons.add(normal)
    return None


def _refused(waiver: Waiver, why: str) -> Finding:
    return Finding('waiver-refused', 'warn', 'WARN', waiver.file, waiver.line,
                   f'{waiver.action} {waiver.id}: {why}')


def unmatched_confirm(waiver: Waiver) -> Finding:
    quoted = f' holding "{waiver.text}"' if waiver.text is not None else ''
    return _refused(waiver, f'matched no hit{quoted}')


def comments_of(file: str, page: Page) -> list[tuple[int, str]]:
    """(line, text) of every comment in one of the page's files."""
    comments: list[tuple[int, str]] = []
    if file == page.file and page.document is not None:
        comments.extend(page.document.comments)
    for source in page.styles:
        if source.file == file:
            comments.extend(source.sheet.comments)
    return sorted(comments)


def parse_in_file(file: str, comments: list[tuple[int, str]], kinds: dict[str, str]
                  ) -> tuple[list[Waiver], list[Finding]]:
    accepted: list[Waiver] = []
    refusals: list[Finding] = []
    seen_reasons: set[str] = set()
    for line, text in comments:
        pieces = text.splitlines()
        index = 0
        while index < len(pieces):
            match = IN_FILE_PATTERN.search(pieces[index])
            if not match:
                index += 1
                continue
            # the reason runs on over following lines of the comment until a blank line or the next directive
            parts = [match.group(3)]
            follow = index + 1
            while follow < len(pieces) and pieces[follow].strip(' \t*') \
                    and not IN_FILE_PATTERN.search(pieces[follow]):
                parts.append(pieces[follow].strip().lstrip('*').strip())
                follow += 1
            action = match.group(1).lower()
            reason = _clean_reason(' '.join(parts))
            quoted = None
            if action == 'confirm':
                quoted, reason = _split_confirm_text(reason)
            waiver = Waiver(action, _clean_id(match.group(2)), reason, file, line + index, text=quoted)
            index = follow
            why = _refusal(waiver, kinds, seen_reasons)
            if why:
                refusals.append(_refused(waiver, why))
            else:
                accepted.append(waiver)
    return accepted, refusals


@dataclass
class ProjectWaivers:
    waivers: list[Waiver] = field(default_factory=list)
    excludes: list[str] = field(default_factory=list)
    refusals: list[Finding] = field(default_factory=list)


def parse_waivers_file(path: Path, display: str, kinds: dict[str, str], into: ProjectWaivers) -> None:
    text = path.read_text(encoding='utf-8-sig', errors='replace')
    seen_reasons: set[str] = set()
    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith('#'):
            continue
        match = WAIVERS_LINE_PATTERN.match(stripped)
        if not match:
            into.refusals.append(Finding('waiver-refused', 'warn', 'WARN', display, number,
                                         f'unreadable line: {stripped}'))
            continue
        action = match.group(1).lower()
        if action == 'exclude':
            if match.group(2):
                into.excludes.append(match.group(2))
            continue
        waiver = Waiver(action, _clean_id(match.group(2)), _clean_reason(match.group(3)), display, number, True)
        if action == 'confirm':
            why = 'confirm belongs in the page it covers, never project-wide'
        else:
            why = _refusal(waiver, kinds, seen_reasons)
        if why:
            into.refusals.append(_refused(waiver, why))
        else:
            into.waivers.append(waiver)


def house_style_findings(in_file: dict[str, list[Waiver]], pages: list[Page]) -> list[Finding]:
    findings: list[Finding] = []
    by_reason: dict[str, list[Waiver]] = {}
    for waivers in in_file.values():
        for waiver in waivers:
            if waiver.action == 'waive':
                by_reason.setdefault(_normal_reason(waiver.reason), []).append(waiver)
    for waivers in by_reason.values():
        files = sorted({waiver.file for waiver in waivers})
        if len(files) >= 2:
            first = waivers[0]
            findings.append(Finding('house-style', 'warn', 'WARN', first.file, first.line,
                                    f'reason "{first.reason}" in {len(files)} files: move to {WAIVERS_FILE_NAME}'))
    for page in pages:
        count = sum(1 for file in page.files for waiver in in_file.get(file, ())
                    if waiver.action == 'waive')
        if count > MAX_PAGE_WAIVERS:
            findings.append(Finding('house-style', 'warn', 'WARN', page.file, 1,
                                    f'{count} waivers on this page: move house style to {WAIVERS_FILE_NAME}'))
    return findings


# Running ---------------------------------------------------------------------------------------

@dataclass
class Result:
    findings: list[Finding]
    excluded: int = 0
    notes: list[str] = field(default_factory=list)
    pages: list[Page] = field(default_factory=list)
    # render hooks, set by run_design: late(page, findings) waives and merges findings found after the
    # static pass; rendered(page, html) = the content checks on the rendered DOM of a JS-shell page
    late: Callable[[Page, Iterable[Finding]], None] | None = None
    rendered: Callable[[Page, str], list[Finding]] | None = None
    render_done: Callable[[], None] | None = None  # after a full render pass: unmatched render-check confirms

    def open_findings(self) -> list[Finding]:
        return [finding for finding in self.findings if finding.status == 'open']

    def exit_code(self) -> int:
        return 1 if any(finding.severity == 'FAIL' for finding in self.open_findings()) else 0


def run_checks(page: Page, checks: list[CheckInfo]) -> Iterator[Finding]:
    shell = page.document is not None and page.scope == 'page' and is_js_shell(page.document)
    for info in checks:
        if page.scope not in info.scopes or info.render or (shell and info.content):
            continue
        if info.css_only:
            hits = page.memo(('check', info.id), lambda: list(info.function(page) or ()))
        else:
            hits = info.function(page) or ()
        for hit in hits:
            severity = hit.severity or DEFAULT_SEVERITY[info.kind]
            yield Finding(info.id, info.kind, severity, hit.file, hit.line, clip(hit.evidence))


def _merge(findings: dict[tuple, Finding], finding: Finding) -> None:
    existing = findings.get(finding.key())
    if existing is None:
        findings[finding.key()] = finding
    elif finding.status == 'open':  # open on any page wins over waived on another
        existing.status = 'open'


def _default_root(paths: list[Path]) -> Path:
    first = paths[0]
    return first if first.is_dir() else first.parent


def run_design(options: DesignOptions) -> Result:
    if not options.paths:
        raise UsageError('give at least one path')
    paths = [Path(os.path.abspath(path)) for path in options.paths]
    for path in paths:
        if not path.exists():
            raise UsageError(f'no such file or folder: {path}')
    if options.root:
        root = Path(os.path.abspath(options.root))
        if not root.is_dir():
            raise UsageError(f'--root is not a folder: {options.root}')
    else:
        root = _default_root(paths)
    kinds = known_kinds()
    project = ProjectWaivers()
    default_waivers = root / WAIVERS_FILE_NAME
    if default_waivers.is_file():
        parse_waivers_file(default_waivers, WAIVERS_FILE_NAME, kinds, project)
    if options.waivers:
        waivers_path = Path(os.path.abspath(options.waivers))
        if not waivers_path.is_file():
            raise UsageError(f'--waivers: no such file: {options.waivers}')
        if waivers_path != default_waivers:
            parse_waivers_file(waivers_path, display_path(waivers_path, root), kinds, project)
    landing = Path(os.path.abspath(options.landing)) if options.landing else None
    if landing is not None and not landing.is_file():
        raise UsageError(f'--landing: no such file: {options.landing}')

    loader = Loader(root, options.excludes + project.excludes)
    html_files, css_files = discover(paths, loader)
    if not html_files and not css_files and not loader.excluded:
        raise UsageError(f'no HTML or CSS under {", ".join(options.paths)}: give the built output folder')
    pages: list[Page] = []
    fragments = 0
    for path in html_files:
        is_landing = path == (landing or root / 'index.html')
        # no --scope: an HTML file without page markers is a fragment (a partial, a verification file): skipped
        page = build_page(path, loader, options.scope or 'page', is_landing, require_page=options.scope is None)
        if page:
            pages.append(page)
        elif loader.read(path) is not None:
            fragments += 1
    linked = {os.path.normcase(source.file) for page in pages for source in page.styles}
    for path in css_files:
        if os.path.normcase(loader.display(path)) not in linked:
            page = component_page(path, loader, options.scope or 'component')
            if page:
                pages.append(page)

    shared_cache: dict = {}
    for page in pages:
        page.cache = shared_cache
    checks = registry('design')
    findings: dict[tuple, Finding] = {}
    for finding in loader.findings + project.refusals:
        _merge(findings, finding)
    in_file: dict[str, list[Waiver]] = {}
    project_waived = {waiver.id for waiver in project.waivers}
    waiver_sets: dict[str, tuple[set[str], list[Waiver]]] = {}
    every_confirm: dict[int, Waiver] = {}  # id(waiver) -> waiver
    matched: set[int] = set()              # id() of each confirm that silenced a hit on some page
    no_hit_keys: dict[int, tuple] = {}     # id(waiver) -> key of its "matched no hit" finding
    render_ids = {info.id for info in checks if info.render}
    for page in pages:
        page_waivers: list[Waiver] = []
        for file in page.files:
            if file not in in_file:
                accepted, refusals = parse_in_file(file, comments_of(file, page), kinds)
                in_file[file] = accepted
                for refusal in refusals:
                    _merge(findings, refusal)
            page_waivers.extend(in_file[file])
        waived = project_waived | {waiver.id for waiver in page_waivers if waiver.action == 'waive'}
        confirms = [waiver for waiver in page_waivers if waiver.action == 'confirm']
        every_confirm.update((id(waiver), waiver) for waiver in confirms)
        waiver_sets[page.file] = (waived, confirms)
        page_findings = list(run_checks(page, checks))
        matched.update(_apply_waivers(page_findings, waived, confirms))
        for finding in page_findings:
            _merge(findings, finding)
    for finding in house_style_findings(in_file, pages):
        _merge(findings, finding)

    def report_unmatched(wanted: Callable[[str], bool]) -> None:
        """A confirm that silenced nothing on any page: WARN on its line (stale, or its quote is off)."""
        for key, waiver in every_confirm.items():
            if key not in matched and key not in no_hit_keys and wanted(waiver.id):
                finding = unmatched_confirm(waiver)
                no_hit_keys[key] = finding.key()
                _merge(findings, finding)
    report_unmatched(lambda check_id: check_id not in render_ids)  # render ids: once a render pass ran
    notes = [f'{fragments} fragments skipped (no doctype, html, head, title, body, meta or h1)'] if fragments else []
    result = Result(sort_findings(list(findings.values())), len(loader.excluded), notes, pages)

    def late(page: Page, found: Iterable[Finding]) -> None:
        waived, confirms = waiver_sets.get(page.file, (project_waived, []))
        found = list(found)
        for key in _apply_waivers(found, waived, confirms):
            matched.add(key)
            stale = no_hit_keys.pop(key, None)
            if stale is not None:  # a content check on the rendered DOM found its hit after all
                findings.pop(stale, None)
        for finding in found:
            _merge(findings, finding)
        result.findings = sort_findings(list(findings.values()))

    def render_done() -> None:
        report_unmatched(lambda check_id: check_id in render_ids)
        result.findings = sort_findings(list(findings.values()))

    def rendered(page: Page, html: str) -> list[Finding]:
        start = len(loader.findings)
        rebuilt = build_page(page.path, loader, page.scope, page.is_landing, text=html)
        for finding in loader.findings[start:]:  # parse-error, stylesheet-missing of the rendered DOM
            finding.evidence = clip(f'(rendered DOM) {finding.evidence}')
            _merge(findings, finding)
        result.findings = sort_findings(list(findings.values()))
        if rebuilt is None:
            return []
        for key in [key for key in findings if key[0] == 'js-rendered' and key[1] == page.file]:
            del findings[key]  # the rendered DOM is now checked
        found = list(run_checks(rebuilt, [info for info in checks if info.content]))
        for finding in found:  # lines count in the rendered markup, not in the file
            finding.evidence = clip(f'(rendered DOM) {finding.evidence}')
        return found
    result.late, result.rendered, result.render_done = late, rendered, render_done
    return result


def _apply_waivers(page_findings: list[Finding], waived: set[str], confirms: list[Waiver]) -> set[int]:
    for finding in page_findings:
        if finding.kind == 'taste' and finding.id in waived:
            finding.status = 'waived'
    return apply_confirms(confirms, page_findings)


def apply_confirms(confirms: list[Waiver], page_findings: list[Finding]) -> set[int]:
    """Quoted text: confirms the page's WARN hits of the id whose evidence contains it. No text: the nearest
    hit of the id at or after the comment's line in its file, else the nearest before it (page-level hits sit
    on line 1). Never every hit of the id; any kind's WARN, never a FAIL. Returns id() of each confirm that matched."""
    matched: set[int] = set()
    for waiver in confirms:
        candidates = [finding for finding in page_findings
                      if finding.id == waiver.id and finding.severity == 'WARN']
        if waiver.text is not None:
            chosen = [finding for finding in candidates if waiver.text in finding.evidence]
        else:
            same_file = [finding for finding in candidates if finding.file == waiver.file]
            after = [finding for finding in same_file if finding.line >= waiver.line]
            before = [finding for finding in same_file if finding.line < waiver.line]
            if after:
                chosen = [min(after, key=lambda finding: finding.line)]
            else:
                chosen = [max(before, key=lambda finding: finding.line)] if before else []
        for finding in chosen:
            finding.status = 'confirmed'
        if chosen:
            matched.add(id(waiver))
    return matched


# Output ----------------------------------------------------------------------------------------

def sort_findings(findings: list[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda finding: (
        SEVERITY_ORDER.get(finding.severity, 9), KIND_ORDER.get(finding.kind, 9),
        finding.id, finding.file, finding.line))


# Findings about the run itself: each cause (evidence) prints apart, never folded into one group.
META_IDS = frozenset({'waiver-refused', 'house-style', 'parse-error', 'stylesheet-missing', 'file-too-large'})


def finding_lines(findings: list[Finding]) -> list[str]:
    """One line per id + file group (+ evidence for META_IDS): its count and first lines when grouped."""
    groups: dict[tuple, list[Finding]] = {}
    for finding in sort_findings(findings):
        cause = finding.evidence if finding.id in META_IDS else None
        groups.setdefault((finding.severity, finding.id, finding.file, cause), []).append(finding)
    lines = []
    for (severity, check_id, file, _), members in groups.items():
        first = members[0]
        if len(members) == 1:
            lines.append(f'{severity} {check_id} {file}:{first.line} {first.evidence}')
        else:
            numbers = ','.join(str(member.line) for member in members[:MAX_LINES_PER_GROUP])
            lines.append(f'{severity} {check_id} {file}:{numbers} ({len(members)} hits) {first.evidence}')
    return lines


def summary_counts(result: Result) -> dict[str, int]:
    open_findings = result.open_findings()

    def failures(kind: str) -> int:
        return sum(1 for finding in open_findings if finding.kind == kind and finding.severity == 'FAIL')
    return {
        'hard_fail': failures('hard'),
        'taste_fail': failures('taste'),
        'taste_waived': sum(1 for finding in result.findings if finding.status == 'waived'),
        'seo_fail': failures('seo'),
        'warn': sum(1 for finding in open_findings if finding.severity == 'WARN'),
        'excluded': result.excluded,
    }


def summary_line(result: Result) -> str:
    counts = summary_counts(result)
    return (f'Summary: hard {counts["hard_fail"]} FAIL, taste {counts["taste_fail"]} FAIL '
            f'({counts["taste_waived"]} waived), seo {counts["seo_fail"]} FAIL, {counts["warn"]} WARN, '
            f'{counts["excluded"]} excluded')


def format_text(result: Result) -> str:
    lines = finding_lines(result.open_findings())
    if len(lines) > MAX_OUTPUT_LINES:
        lines = lines[:MAX_OUTPUT_LINES] + [f'+{len(lines) - MAX_OUTPUT_LINES} more (--json)']
    lines.extend(result.notes)
    lines.append(summary_line(result))
    return '\n'.join(lines)


def format_json(result: Result) -> str:
    return json.dumps({
        'findings': [finding.to_dict() for finding in result.findings],
        'summary': summary_counts(result),
        'notes': result.notes,
        'exit': result.exit_code(),
    }, indent=1, ensure_ascii=False)
