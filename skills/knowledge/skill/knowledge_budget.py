"""budget (j278): what the project's rule files cost the context, as warnings `check` prints behind `budget: `.

Claude Code injects a `paths:` rule file whole when a session or agent reads, writes or edits a matching file, once per
context and again after every compaction; a rule file with no `paths:` (and CLAUDE.md) loads in every session.
Measured 2026-10-18 in a game project: one read of a large header pulled in 4 doctrine files (~48k tokens); an
agent took in ~370k tokens of the same 6 files over 4 compactions. No setting lets an agent skip path-scoped rules
(`omitClaudeMd` skips CLAUDE.md only), so size and `paths:` breadth are the levers. The injected text starts at the
body (frontmatter stripped; doctrine session, transcript 5e0612ba), so a rule file is priced by its body. Part of
knowledge.py.

`items()` prices the widened set as a Verdict: CLAUDE.md-family files and their `@` imports, the AGENTS.md fallback,
guides (AGENTS.md, AGENTS.override.md; harness-blind, against ALWAYS_TOKENS), start folders (nested CLAUDE.md or
`.claude/rules/`). Every file through knowledge_budget_files.read_inside (confined, regular, capped). `report()` keeps
check's narrow set and lines. What Claude Code loads where: Sinter's rule-budget evidence, start-folders.md.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from knowledge_budget_files import BudgetFilesError, NoGit, NotUtf8, Unreadable, file_list, ignored_start_files, \
    inside, read_inside
from knowledge_budget_imports import resolve
from knowledge_links import leads_to_network
from knowledge_notes import classified, load_rules, parse_frontmatter, read_text, rule_from_text

CHARS_PER_TOKEN = 3.5  # markdown thick with code names: shorter tokens than prose's ~4
RULE_FILE_TOKENS = 3_000  # one rule file
READ_TOKENS = 6_000  # every rule file one file read pulls in
ALWAYS_TOKENS = 5_000  # CLAUDE.md + rule files without paths:, in every session
CLAUDE_INDEX_LINES = 25  # CLAUDE.md lines pointing into rule files; one line per topic folder keeps far under it
WORST_READS = 5
GIT_SECONDS = 60  # one gate-time git call (`budget`, `fits`, check's file list); the session-start line runs no git
READ_BYTES_CAP = 1 << 20  # bytes read from one file, far above every budget; a larger one is priced from st_size
IMPORT_DEPTH = 4  # Claude Code: "a maximum depth of four hops", code.claude.com/docs/en/memory (read 2026-12-19)
START_FOLDERS_GATE = True  # rule-budget evidence start-folders.md: Claude Code loads a start folder's .claude/rules/
START_FOLDER_SKIP = ('node_modules', 'vendor', 'third_party', 'third-party', 'fixtures', 'testdata')
START_FOLDERS_MAX = 20  # start folders priced per run, shallowest first; the rest `start folder not priced`
SINTER_ALWAYS_SHARE = 0.5  # Sinter-written standard parts' share of ALWAYS_TOKENS (Sinter's own test); ~0.45 2026-12-19
CACHE_MAX_DAYS = 7  # a cached entry older than this is not used (spec proposal; knowledge_budget_cache)
CACHE_FOLDER = ('knowledge', 'budget')  # under Sinter's data folder: <project key>/<tree key>.json
START_KINDS = frozenset({'rule-file', 'always', 'index'})  # ruling R2: priced live at session start; the rest cached
START_WORST = 3  # items the session-start line names
START_LINE_CHARS = 600  # whole start line; paths cut from the left past it
# Spec C3; {worst}: the worst items joined by '; ', then the `+m more reads over` and cache date parts.
START_LINE = ("Sinter: this project's rule files are over budget, {N} items; worst: {worst}. Fix: python \"{knowledge}\" "
              'budget (knowledge skill, check mode). Fixing is a job of its own, not this task; mention it to the user '
              'once.')
WILD = re.compile(r'[*?{]')
COMMENT_OPEN = re.compile(r' {0,3}<!--')  # a block-level HTML comment's first line

KINDS = frozenset({'rule-file', 'read', 'always', 'index', 'guide'})
MEMORY_FILES = ('CLAUDE.md', '.claude/CLAUDE.md', 'CLAUDE.local.md')  # per folder; any at root or above: no fallback
FALLBACK_FILES = ('AGENTS.md', '.claude/AGENTS.md')  # Claude reads these when no MEMORY_FILES at the root or above
GUIDE_FILE = 'AGENTS.md'
GUIDE_OVERRIDE = 'AGENTS.override.md'  # read in place of AGENTS.md where present
LINK_LINE = '@AGENTS.md'  # a CLAUDE.md holding nothing else has no text of its own


def tokens(text: str) -> int:
    return round(len(text) / CHARS_PER_TOKEN)


@dataclass(frozen=True)
class Item:
    """One priced thing. `root`: `.` or the start folder it was priced from. `rule_files`: rule-file -> itself; read
    -> every file the read loads; always -> the rule files without paths:. `detail`, one tab-separated line each:
    read -> file, matched pattern, project files the pattern matches, per loaded file; always and guide -> file,
    tokens, its paths: problem or empty, per part; rule-file -> heading, tokens, for its 3 largest sections."""
    kind: str
    subject: str
    size: int
    limit: int
    limit_name: str
    rule_files: tuple[str, ...]
    detail: str
    root: str

    @property
    def over(self) -> bool:
        return self.size > self.limit


def read_group(item: Item) -> tuple[str, tuple[str, ...]]:
    """A read's group: the reads under one root loading the same rule-file set. Fix blocks, the cache writer, the
    start line and its key all group by this one definition."""
    return item.root, tuple(sorted(set(item.rule_files)))


@dataclass(frozen=True)
class Verdict:
    """`items`: every cheap item, over or not, and the over reads. `unpriced`: exit-2 lines (the first is printed).
    `notes`: lines that never change the exit. `outside_imports`: `@` imports as written, never opened.
    `outside_rules`: rule files or rules folders linked out of the root, never opened (Claude Code may still load
    them)."""
    items: tuple[Item, ...]
    reads_complete: bool
    unpriced: tuple[str, ...]
    notes: tuple[str, ...]
    outside_imports: tuple[str, ...]
    outside_rules: tuple[str, ...] = ()


@dataclass(frozen=True)
class Limits:
    rule: int
    read: int
    always: int
    index: int
    start_folders: int
    import_depth: int
    cap: int


def limits(**overrides: int) -> Limits:
    """The constants as read now, `overrides` by field name (tests pass their own limits)."""
    values = dict(rule=RULE_FILE_TOKENS, read=READ_TOKENS, always=ALWAYS_TOKENS, index=CLAUDE_INDEX_LINES,
                  start_folders=START_FOLDERS_MAX, import_depth=IMPORT_DEPTH, cap=READ_BYTES_CAP)
    values.update(overrides)
    return Limits(**values)


class _Unpriced(Exception):
    """Its text is the exit-2 line."""


def _below(file: str, folder: str) -> str | None:
    """`file` relative to `folder` (both root-relative posix; '' = root); None when not under it."""
    if not folder:
        return file
    return file[len(folder) + 1:] if file.startswith(folder + '/') else None


def _convert(pattern: str) -> str:
    out: list[str] = []
    index = 0
    while index < len(pattern):
        if pattern.startswith('**/', index):
            out.append('(?:.*/)?')
            index += 3
        elif pattern.startswith('**', index):
            out.append('.*')
            index += 2
        elif pattern[index] == '*':
            out.append('[^/]*')
            index += 1
        elif pattern[index] == '?':
            out.append('[^/]')
            index += 1
        elif pattern[index] == '{' and '}' in pattern[index:]:
            close = pattern.index('}', index)
            out.append('(?:' + '|'.join(_convert(part) for part in pattern[index + 1:close].split(',')) + ')')
            index = close + 1
        else:
            out.append(re.escape(pattern[index]))
            index += 1
    return ''.join(out)


def pattern_regex(pattern: str) -> re.Pattern[str]:
    """A `paths:` glob as Claude Code reads it, from the project root: `**` crosses folders, `*` and `?` do not,
    `{a,b}` is either."""
    return re.compile(_convert(pattern.strip().removeprefix('./')))


@dataclass
class _Rule:
    path: str  # root-relative posix
    base: str  # folder holding its .claude/ ('' = root); its `paths:` patterns start here
    paths: list[str] | None  # None: loads in every session at or below `base`
    problems: list[str]
    size: int
    sections: list[tuple[str, int]]
    _patterns: list[tuple[str, re.Pattern[str] | None, str]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._patterns = [(pattern, pattern_regex(pattern) if WILD.search(pattern) else None,
                           pattern.strip().removeprefix('./')) for pattern in self.paths or []]

    def matched(self, file: str) -> str | None:
        """The first `paths:` pattern, as written, matching root-relative `file`."""
        relative = _below(file, self.base)
        if relative is None:
            return None
        for pattern, glob, literal in self._patterns:
            if glob.fullmatch(relative) if glob else relative == literal:
                return pattern
        return None


def _rule(path: str, base: str, text: str, st_size: int | None = None, cap: int = READ_BYTES_CAP) -> _Rule:
    """A rule file priced by its body (Claude Code strips the frontmatter); past `cap` bytes, by st_size."""
    parsed = rule_from_text(path, text)
    return _Rule(path, base, parsed.paths, parsed.problems, rule_tokens(text, st_size, cap),
                 [(heading, tokens(section)) for heading, section in parsed.sections])


def rule_tokens(text: str, st_size: int | None = None, cap: int = READ_BYTES_CAP) -> int:
    """A rule file's price, the gate's and `fits`' alike: its body; a read cut at `cap` bytes, from st_size."""
    body = parse_frontmatter(text)[2]
    if st_size is not None and st_size > cap:
        return round(max(st_size - len(text.encode('utf-8')) + len(body.encode('utf-8')), 0) / CHARS_PER_TOKEN)
    return tokens(body)


@dataclass
class _Scope:
    """A folder Claude loads instructions from: the root or a start folder."""
    folder: str  # root-relative; '' = root
    rules: list[_Rule]
    memory: list[tuple[str, int]]  # CLAUDE.md-family files and their in-root imports: (path, tokens)
    guide: tuple[str, str] = ('CLAUDE.md', '')  # (name in the folder, text), for the index: _guide
    own_memory: bool = True  # a MEMORY_FILES name exists here: no chain through this folder falls back
    fallback: list[tuple[str, int]] = field(default_factory=list)  # FALLBACK_FILES + imports, when it may fall back


def _chain_memory(chain: list[_Scope]) -> list[tuple[str, int]]:
    """What a session started in the chain's last folder loads as memory: the chain's MEMORY_FILES, or under the
    AGENTS.md fallback (no MEMORY_FILES in any chain folder, none above the root) the chain's FALLBACK_FILES."""
    fallback = not any(scope.own_memory for scope in chain)
    return [part for scope in chain for part in (scope.fallback if fallback else scope.memory)]


def _guide(names: list[str], read: Callable[[str], str | None], may_fall_back: Callable[[], bool]) -> tuple[str, str]:
    """(name, text) of a folder's guide: its CLAUDE.md, else `.claude/CLAUDE.md`, the first with text of its own;
    AGENTS.md when CLAUDE.md is only the link line, or under the fallback. `names`: the MEMORY_FILES present. None of
    them: ('CLAUDE.md', '')."""
    claude, text, only_links = None, '', False
    for name in MEMORY_FILES[:2]:
        if name not in names:
            continue
        found = read(name) or ''
        # Twin of only_links in the sessions skill's instruction_files: this skill runs alone, so no import.
        if name == 'CLAUDE.md' and found.strip() == LINK_LINE:
            only_links = True
        elif found.strip():
            return name, found
        if claude is None:
            claude, text = name, found
    if only_links or (not names and may_fall_back()):
        agents = read(GUIDE_FILE)
        if agents is not None:
            return GUIDE_FILE, agents
    return claude or 'CLAUDE.md', text


def _root_guide(root: Path) -> tuple[str, str]:
    """The project's guide as check reads it: whole, comments kept. A link to another host is never followed: Windows
    would offer it the login."""
    def there(name: str) -> bool:
        return not leads_to_network(root / name, root) and (root / name).is_file()
    return _guide([name for name in MEMORY_FILES if there(name)],
                  lambda name: read_text(root / name)[0] if there(name) else None,
                  lambda: _no_memory_above(root))


def _field(text: str) -> str:
    """One tab-separated detail field: its own tabs and newlines become spaces."""
    return text.replace('\t', ' ').replace('\r', ' ').replace('\n', ' ')


def _index_count(text: str, rules: Iterable) -> int:
    needles: set[str] = set()
    for rule in rules:
        if rule.paths is not None:
            needles.add(rule.path)
            folder = rule.path.rsplit('/', 1)[0] + '/'
            if folder != '.claude/rules/':
                needles.add(folder)
    return sum(1 for line in text.splitlines() if any(needle in line for needle in needles))


def index_lines(root: Path, rules: list) -> int:
    """The guide's index part: its lines naming a `paths:` rule file or the folder holding one. Per-section
    indexes reached 120 lines (11.7 KB) loaded into every session; the area files load by `paths:` already."""
    return _index_count(_root_guide(root)[1], rules)


# --- pricing shared by report() and items() ----------------------------------------------------------------------

def _label(folder: str) -> str:
    return folder or '.'


def _key(item: Item) -> tuple[str, str, int, tuple[str, ...]]:
    return item.kind, item.subject, item.size, item.rule_files


def _cheap_items(chain: list[_Scope], kinds: Iterable[str], limit: Limits) -> list[Item]:
    """rule-file items of the last scope's own rules, its always item, and (root only) the index item."""
    scope = chain[-1]
    label = _label(scope.folder)
    found: list[Item] = []
    if 'rule-file' in kinds:
        for rule in scope.rules:
            largest = sorted(rule.sections, key=lambda section: (-section[1], section[0]))[:3]
            found.append(Item('rule-file', rule.path, rule.size, limit.rule, 'RULE_FILE_TOKENS', (rule.path,),
                              '\n'.join(f'{_field(heading)}\t{size}' for heading, size in largest), label))
    if 'always' in kinds:
        parts: list[tuple[str, int, str]] = []
        seen: set[str] = set()
        for path, size in _chain_memory(chain):
            if path not in seen:
                parts.append((path, size, ''))
                seen.add(path)
        unscoped = [rule for each in chain for rule in each.rules if rule.paths is None]
        parts += [(rule.path, rule.size, '; '.join(rule.problems)) for rule in unscoped]
        found.append(Item('always', label, sum(size for _, size, _ in parts), limit.always, 'ALWAYS_TOKENS',
                          tuple(rule.path for rule in unscoped),
                          '\n'.join(f'{_field(path)}\t{size}\t{_field(problem)}' for path, size, problem in parts),
                          label))
    if 'index' in kinds and not scope.folder:
        name, text = scope.guide
        found.append(Item('index', name, _index_count(text, scope.rules), limit.index, 'CLAUDE_INDEX_LINES', (), '',
                          label))
    return found


def _loads(file: str, chain: list[_Scope], nested: list[_Scope]) -> list[tuple[str, str, str, int]]:
    """What reading `file` loads on demand, (path, base, pattern, tokens): the chain's scoped rules that match; per
    nested start folder holding `file`, its CLAUDE.md files, its rules without paths: and its matching scoped rules."""
    loaded: list[tuple[str, str, str, int]] = []
    for scope in chain:
        for rule in scope.rules:
            pattern = rule.matched(file) if rule.paths else None
            if pattern is not None:
                loaded.append((rule.path, rule.base, pattern, rule.size))
    for scope in nested:
        if _below(file, scope.folder) is None:
            continue
        everything = f'{scope.folder}/**'
        loaded += [(path, '', everything, size) for path, size in scope.memory]
        for rule in scope.rules:
            if rule.paths is None:
                loaded.append((rule.path, '', everything, rule.size))
            else:
                pattern = rule.matched(file)
                if pattern is not None:
                    loaded.append((rule.path, rule.base, pattern, rule.size))
    unique: dict[str, tuple[str, str, str, int]] = {}
    for entry in loaded:
        unique.setdefault(entry[0], entry)
    return list(unique.values())


def _read_items(files: list[str], chain: list[_Scope], nested: list[_Scope], limit: int,
                deadline: float | None, clock: Callable[[], float]) -> tuple[list[Item], bool]:
    """Over reads of the files under the chain's last folder, worst first; (items, complete)."""
    folder = chain[-1].folder
    over: list[tuple[int, str, list[tuple[str, str, str, int]]]] = []
    complete = True
    for file in files:
        if deadline is not None and clock() >= deadline:
            complete = False
            break
        if _below(file, folder) is None:
            continue
        loaded = _loads(file, chain, nested)
        total = sum(entry[3] for entry in loaded)
        if total > limit:
            over.append((total, file, loaded))
    over.sort(key=lambda read: (-read[0], read[1]))
    counts: dict[tuple[str, str], int] = {}

    def count(base: str, pattern: str) -> int:
        if (base, pattern) not in counts:
            probe = _Rule('', base, [pattern], [], 0, [])
            counts[base, pattern] = sum(1 for each in files if probe.matched(each) is not None)
        return counts[base, pattern]

    found = [Item('read', file, total, limit, 'READ_TOKENS', tuple(entry[0] for entry in loaded),
                  '\n'.join(f'{_field(path)}\t{_field(pattern)}\t{count(base, pattern)}'
                            for path, base, pattern, _ in loaded),
                  _label(folder)) for total, file, loaded in over]
    return found, complete


# --- check's report ----------------------------------------------------------------------------------------------

def project_files(root: Path) -> list[str]:
    """The files a session could read: git's tracked and unignored ones (through the hardened `file_list`: a checked
    project's planted fsmonitor never runs); git missing, failing or not a work tree -> every file not under a dot
    folder."""
    try:
        return file_list(root, GIT_SECONDS)
    except BudgetFilesError:
        pass
    return sorted(path.relative_to(root).as_posix() for path in root.rglob('*')
                  if path.is_file() and not any(part.startswith('.') for part in path.relative_to(root).parts))


def report(root: Path, rule_tokens: int | None = None, read_tokens: int | None = None,
           always_tokens: int | None = None) -> list[str]:
    """One line per rule file over its budget, the worst file reads over theirs, then the always-loaded total.
    check's narrow set: the root guide and `.claude/rules/` as knowledge_notes loads them; `budget` prices more."""
    limit = limits(rule=RULE_FILE_TOKENS if rule_tokens is None else rule_tokens,
                   read=READ_TOKENS if read_tokens is None else read_tokens,
                   always=ALWAYS_TOKENS if always_tokens is None else always_tokens)
    rules = [_rule(rule.path, '', read_text(root / rule.path)[0]) for rule in load_rules(root)]
    guide, guide_text = _root_guide(root)
    scope = _Scope('', rules, [(guide, tokens(guide_text))], (guide, guide_text))
    cheap = _cheap_items([scope], KINDS, limit)
    lines = [f'{item.subject}: ~{item.size:,} tokens, over the {item.limit:,} one rule file may hold: rules only '
             '(history to docs/evidence/), split by subsystem' for item in cheap if item.kind == 'rule-file' and item.over]
    reads = _read_items(project_files(root), [scope], [], limit.read, None, time.monotonic)[0]
    for read in reads[:WORST_READS]:
        lines.append(f'{read.subject}: reading it loads {len(read.rule_files)} rule files '
                     f'({", ".join(read.rule_files)}), ~{read.size:,} tokens, over {read.limit:,}: narrow their paths: '
                     'or split them')
    if len(reads) > WORST_READS:
        lines.append(f'and {len(reads) - WORST_READS} more files whose read loads over {limit.read:,} tokens')
    for item in cheap:
        if item.kind == 'always' and item.over:
            noun = 'rule file' if len(item.rule_files) == 1 else 'rule files'
            lines.append(f'always loaded: {guide} + {len(item.rule_files)} {noun} without paths:, '
                         f'~{item.size:,} tokens, over {item.limit:,}')
        if item.kind == 'index' and item.size > CLAUDE_INDEX_LINES:
            lines.append(f'{item.subject}: {item.size} index lines pointing into rule files, over CLAUDE_INDEX_LINES '
                         f'({CLAUDE_INDEX_LINES}): one line per topic folder of .claude/rules/areas/, never one per '
                         'area file or section')
    return lines


# --- budget's items ----------------------------------------------------------------------------------------------

def _relative(root: Path, path: str | Path) -> str:
    return os.path.relpath(os.path.abspath(path), os.path.abspath(root)).replace(os.sep, '/')


def _read(root: Path, relative: str, cap: int) -> tuple[str, int, int] | None:
    """(text, st_size, tokens) of an in-root regular file; None when absent, a link out or not regular."""
    try:
        got = read_inside(root / relative, root, cap)
    except NotUtf8:
        raise _Unpriced(f'not UTF-8: {relative}') from None
    except Unreadable:
        raise _Unpriced(f'unreadable: {relative}') from None
    if got is None:
        return None
    text, size = got
    return text, size, tokens(text) if size <= cap else round(size / CHARS_PER_TOKEN)


def _rule_paths(root: Path, folder: str, linked_out: list[str]) -> list[str]:
    """`<folder>/.claude/rules/**/*.md`, root-relative, sorted; a confined walk: folders linked out never entered,
    named in `linked_out`."""
    rules_folder = root / folder / '.claude' / 'rules'
    if not leads_to_network(rules_folder, root) and not rules_folder.is_dir():
        return []
    if not inside(rules_folder, root):
        linked_out.append(_relative(root, rules_folder))
        return []
    found: list[str] = []
    seen = {os.path.normcase(os.path.realpath(rules_folder))}
    stack = [str(rules_folder)]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as listing:
                entries = list(listing)
        except OSError:
            raise _Unpriced(f'rules folder unreadable: {_relative(root, current)}') from None
        for entry in entries:
            if leads_to_network(entry.path, root):  # is_dir and is_file follow a link
                linked_out.append(_relative(root, entry.path))
                continue
            try:
                is_folder, is_file = entry.is_dir(), entry.is_file()
            except OSError:
                continue
            if is_folder:
                key = os.path.normcase(os.path.realpath(entry.path))
                if key in seen:
                    continue
                if inside(Path(entry.path), root):
                    seen.add(key)
                    stack.append(entry.path)
                else:
                    linked_out.append(_relative(root, entry.path))
            elif is_file and entry.name.endswith('.md'):
                found.append(_relative(root, entry.path))
    return sorted(found)


def _imports(root: Path, relative: str, limit: Limits, seen: set[str], outside: list[str]) -> list[tuple[str, int]]:
    """`relative`'s in-root imports not in `seen`, as (path, tokens); outside ones join `outside`."""
    try:
        found, out = resolve(root / relative, root, limit.import_depth, limit.cap)
    except Unreadable as error:
        raise _Unpriced(f'unreadable: {_relative(root, error.args[0])}') from None
    outside += [written for written in out if written not in outside]
    parts: list[tuple[str, int]] = []
    for path in found:
        imported = _relative(root, path)
        if imported in seen:
            continue
        try:
            got = _read(root, imported, limit.cap)
        except _Unpriced as error:
            if str(error).startswith('not UTF-8'):  # no text file: Claude Code imports none
                continue
            raise
        if got is not None:
            seen.add(imported)
            parts.append((imported, got[2]))
    return parts


def _no_memory_above(root: Path) -> bool:
    """No CLAUDE.md, CLAUDE.local.md or .claude/CLAUDE.md in a folder above the root (stat only, never opened). The
    filesystem root and the home folder's .claude/CLAUDE.md (user memory) do not count, as in Claude Code."""
    home = os.path.normcase(os.path.realpath(Path.home()))
    current = Path(os.path.realpath(root))
    while current.parent != current:
        current = current.parent
        if current.parent == current:
            break
        names = ['CLAUDE.md', 'CLAUDE.local.md']
        if os.path.normcase(str(current)) != home:
            names.append('.claude/CLAUDE.md')
        if any(not leads_to_network(current / name, root) and os.path.isfile(current / name) for name in names):
            return False
    return True


def without_block_comments(text: str) -> str:
    """A CLAUDE.md file's text as Claude Code injects it: "Block-level HTML comments ... are stripped ... Comments
    inside code blocks are preserved" (code.claude.com/docs/en/memory, read 2026-12-19). A line opening with `<!--`
    outside a fence is cut through the first `-->`; text after it stays. Never closed -> kept: priced, never under."""
    lines = list(classified(text))
    kept: list[str] = []
    index = 0
    while index < len(lines):
        line, in_code = lines[index]
        opened = None if in_code else COMMENT_OPEN.match(line)
        if opened is None:
            kept.append(line)
            index += 1
            continue
        end, close = index, line.find('-->', opened.end())
        while close < 0 and end + 1 < len(lines):
            end += 1
            close = lines[end][0].find('-->')
        if close < 0:
            kept.append(line)
            index += 1
            continue
        rest = lines[end][0][close + len('-->'):]
        if rest.strip():
            kept.append(rest)
        index = end + 1
    return '\n'.join(kept)


def _memory_parts(root: Path, prefix: str, names: Iterable[str], limit: Limits,
                  outside: list[str], comments_stripped: bool = True) -> list[tuple[str, int]]:
    """The named files present + their in-root imports as (path, tokens). `comments_stripped`: CLAUDE.md-family files
    lose their block-level HTML comments before pricing (AGENTS.md fallback: not stated, kept; imports: kept)."""
    parts: list[tuple[str, int]] = []
    seen: set[str] = set()
    for name in names:
        got = _read(root, prefix + name, limit.cap)
        if got is None:
            continue
        text, size, priced = got
        if comments_stripped and size <= limit.cap:
            priced = tokens(without_block_comments(text))
        seen.add(prefix + name)
        parts.append((prefix + name, priced))
    for path, _ in list(parts):
        parts += _imports(root, path, limit, seen, outside)
    return parts


def _scope(root: Path, folder: str, limit: Limits, outside: list[str], linked_out: list[str],
           may_fall_back: Callable[[], bool]) -> _Scope:
    """`may_fall_back`: no MEMORY_FILES at the root or above (asked only when this folder has none either)."""
    rules: list[_Rule] = []
    for path in _rule_paths(root, folder, linked_out):
        got = _read(root, path, limit.cap)
        if got is None:
            linked_out.append(path)  # listed, yet not a regular file inside the root: a link out
            continue
        rules.append(_rule(path, folder, got[0], got[1], limit.cap))
    prefix = f'{folder}/' if folder else ''
    names = [name for name in MEMORY_FILES
             if not leads_to_network(root / folder / name, root) and os.path.isfile(root / folder / name)]
    memory = _memory_parts(root, prefix, names, limit, outside)
    fallback: list[tuple[str, int]] = []
    if not names and may_fall_back():
        fallback = _memory_parts(root, prefix, FALLBACK_FILES, limit, outside, comments_stripped=False)
    sizes: dict[str, int] = {}

    def read(name: str) -> str | None:
        got = _read(root, prefix + name, limit.cap)
        if got is None:
            return None
        sizes[name] = got[1]
        return got[0]
    name, text = _guide(names, read, may_fall_back)
    if name != GUIDE_FILE and sizes.get(name, 0) <= limit.cap:
        text = without_block_comments(text)
    return _Scope(folder, rules, memory, (name, text), bool(names), fallback)


def _folders_of(paths: Iterable[str]) -> set[str]:
    """Start folders the paths show: below the root, holding CLAUDE.md, CLAUDE.local.md, AGENTS.md or
    `.claude/rules/`."""
    found: set[str] = set()
    for path in paths:
        parts = path.split('/')
        folder: list[str] | None = None
        if parts[-1] in ('CLAUDE.md', 'CLAUDE.local.md', GUIDE_FILE):
            folder = parts[:-1]
            if folder and folder[-1] == '.claude':
                folder = folder[:-1]
        else:
            for index in range(len(parts) - 2):
                if parts[index] == '.claude' and parts[index + 1] == 'rules':
                    folder = parts[:index]
                    break
        if folder:
            found.add('/'.join(folder))
    return found


def _skipped(folder: str) -> bool:
    return bool(set(folder.split('/')) & set(START_FOLDER_SKIP))


def _guide_items(root: Path, files: list[str], in_always: set[str], limit: Limits, outside: list[str]) -> list[Item]:
    """One guide per folder: AGENTS.override.md where present, else AGENTS.md, with its in-root imports. An AGENTS.md
    already in an `always` item (Claude's fallback for a session started there) is not also a guide."""
    folders: dict[str, set[str]] = {}
    for file in files:
        folder, _, name = file.rpartition('/')
        if name in (GUIDE_FILE, GUIDE_OVERRIDE) and folder.rpartition('/')[2] != '.claude' and not _skipped(folder):
            folders.setdefault(folder, set()).add(name)
    found: list[Item] = []
    for folder in sorted(folders):
        name = GUIDE_OVERRIDE if GUIDE_OVERRIDE in folders[folder] else GUIDE_FILE
        path = f'{folder}/{name}' if folder else name
        if name == GUIDE_FILE and path in in_always:
            continue
        got = _read(root, path, limit.cap)
        if got is None:
            continue
        parts = [(path, got[2])] + _imports(root, path, limit, {path}, outside)
        found.append(Item('guide', path, sum(size for _, size in parts), limit.always, 'ALWAYS_TOKENS', (),
                          '\n'.join(f'{_field(part)}\t{size}\t' for part, size in parts), '.'))
    return found


def _start_scopes(root: Path, files: list[str], limit: Limits, outside: list[str], linked_out: list[str],
                  may_fall_back: Callable[[], bool], notes: list[str], not_priced: list[str]) -> dict[str, _Scope]:
    """Priced start folders, shallowest first. Skip-list and git-ignored ones counted in a note; past the cap a counted
    note (ruling R3: a pricing limit, gate on or off); one that cannot be priced goes to `not_priced` (unpriced under
    the gate, else notes)."""
    ignored: list[str] | None
    try:
        ignored = ignored_start_files(root, GIT_SECONDS)
    except NoGit:  # not a work tree: nothing is git-ignored
        ignored = []
    except BudgetFilesError:
        ignored = None
    with_memory = _folders_of(path for path in [*files, *(ignored or [])]
                              if path.rpartition('/')[2] in ('CLAUDE.md', 'CLAUDE.local.md'))

    def loadable(paths: list[str]) -> list[str]:
        # A CLAUDE.md in the folder or any above it: Claude Code reads no AGENTS.md there, so one alone starts nothing.
        def shadowed(path: str) -> bool:
            above = path.split('/')[:-1]
            return not may_fall_back() or any('/'.join(above[:end + 1]) in with_memory for end in range(len(above)))
        return [path for path in paths if path.rpartition('/')[2] != GUIDE_FILE or not shadowed(path)]
    candidates = _folders_of(loadable(files))
    skipped = {folder for folder in candidates if _skipped(folder)}
    skipped |= _folders_of(loadable(ignored or [])) - candidates
    if skipped or ignored is None:
        notes.append(f'start folders skipped: {len(skipped)}' + (', git-ignored ones unknown' if ignored is None else ''))
    scopes: dict[str, _Scope] = {}
    for position, folder in enumerate(sorted(candidates - skipped, key=lambda path: (path.count('/'), path))):
        if position >= limit.start_folders:
            notes.append(f'start folder not priced: {folder}: past START_FOLDERS_MAX')
            continue
        try:
            scopes[folder] = _scope(root, folder, limit, outside, linked_out, may_fall_back)
        except _Unpriced as error:
            not_priced.append(f'start folder not priced: {folder} ({error})')
    return scopes


def items(root: Path, kinds: frozenset[str], files: list[str] | None, deadline: float | None = None,
          clock: Callable[[], float] = time.monotonic, start_folders_gate: bool = START_FOLDERS_GATE, *,
          limit: Limits | None = None) -> Verdict:
    """The project's priced items of `kinds`: cheap kinds first, reads last, `deadline` (a `clock` value) checked
    before each read. `files` (root-relative posix, git's list) None = start-line mode: no reads, guides or start
    folders, no subprocess. Start folders: own items (`root` = the folder; one equal to the root's dropped), memory
    and the AGENTS.md fallback decided per chain; one not priced -> an unpriced line under the gate, else a note; past
    START_FOLDERS_MAX -> a note either way. Past the deadline: reads_complete False."""
    limit = limit or limits()
    outside: list[str] = []
    linked_out: list[str] = []
    unpriced: list[str] = []
    notes: list[str] = []
    above: list[bool] = []

    def above_free() -> bool:
        if not above:
            above.append(_no_memory_above(root))
        return above[0]
    try:
        root_scope = _scope(root, '', limit, outside, linked_out, above_free)
    except _Unpriced as error:
        return Verdict((), False, (str(error),), (), tuple(outside))
    scopes: dict[str, _Scope] = {}
    if files is not None:
        scopes = _start_scopes(root, files, limit, outside, linked_out,
                               lambda: not root_scope.own_memory and above_free(), notes,
                               unpriced if start_folders_gate else notes)
    chains = {folder: [root_scope] + [scopes[other] for other in scopes
                                      if _below(folder, other) not in (None, '')] + [scope]
              for folder, scope in scopes.items()}
    found = _cheap_items([root_scope], kinds, limit)
    if files is not None and 'guide' in kinds:
        in_always = {path for chain in [[root_scope]] + list(chains.values())
                     if not any(scope.own_memory for scope in chain) for path, _ in _chain_memory(chain)}
        # A CLAUDE.md that only links its AGENTS.md: the always item prices it as the import.
        in_always |= {f'{scope.folder}/{GUIDE_FILE}' if scope.folder else GUIDE_FILE
                      for scope in [root_scope, *scopes.values()] if scope.own_memory and scope.guide[0] == GUIDE_FILE}
        try:
            found += _guide_items(root, files, in_always, limit, outside)
        except _Unpriced as error:
            return Verdict((), False, (str(error),), (), tuple(outside))
    keys = {_key(item) for item in found}
    for folder in scopes:
        found += [item for item in _cheap_items(chains[folder], kinds, limit) if _key(item) not in keys]
    complete = files is not None and 'read' in kinds
    if files is not None and complete:
        reads, complete = _read_items(files, [root_scope], list(scopes.values()), limit.read, deadline, clock)
        found += reads
        keys |= {_key(item) for item in reads}
        for folder in scopes:
            if not complete:
                break
            nested = [other for other in scopes.values() if _below(other.folder, folder) not in (None, '')]
            reads, complete = _read_items(files, chains[folder], nested, limit.read, deadline, clock)
            found += [item for item in reads if _key(item) not in keys]
    return Verdict(tuple(found), complete, tuple(unpriced), tuple(notes), tuple(outside), tuple(linked_out))
