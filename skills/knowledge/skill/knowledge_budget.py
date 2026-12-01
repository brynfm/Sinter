"""budget (j278): what the project's rule files cost the context, as warnings `check` prints behind `budget: `.

Claude Code injects a `paths:` rule file whole when a session or agent reads, writes or edits a matching file, once per
context and again after every compaction; a rule file with no `paths:` (and CLAUDE.md) loads in every session.
Measured 2026-10-18 in a game project: one read of a large header pulled in 4 doctrine files (~48k tokens); an
agent took in ~370k tokens of the same 6 files over 4 compactions. No setting lets an agent skip path-scoped rules
(`omitClaudeMd` skips CLAUDE.md only), so size and `paths:` breadth are the levers. The injected text starts at the
body (frontmatter stripped; doctrine session, transcript 5e0612ba), so a rule file is priced by its body. Part of
knowledge.py.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from knowledge_notes import load_rules, parse_frontmatter, read_text

CHARS_PER_TOKEN = 3.5  # markdown thick with code names: shorter tokens than prose's ~4
RULE_FILE_TOKENS = 3_000  # one rule file
READ_TOKENS = 6_000  # every rule file one file read pulls in
ALWAYS_TOKENS = 5_000  # CLAUDE.md + rule files without paths:, in every session
CLAUDE_INDEX_LINES = 25  # CLAUDE.md lines pointing into rule files; one line per topic folder keeps far under it (j239)
WORST_READS = 5
WILD = re.compile(r'[*?{]')


def tokens(text: str) -> int:
    return round(len(text) / CHARS_PER_TOKEN)


def index_lines(root: Path, rules: list) -> int:
    """CLAUDE.md's index part (j239): its lines naming a `paths:` rule file or the folder holding one. Per-section
    indexes reached 120 lines (11.7 KB) loaded into every session; the area files load by `paths:` already."""
    claude_md = root / 'CLAUDE.md'
    if not claude_md.is_file():
        return 0
    needles: set[str] = set()
    for rule in rules:
        if rule.paths is not None:
            needles.add(rule.path)
            folder = rule.path.rsplit('/', 1)[0] + '/'
            if folder != '.claude/rules/':
                needles.add(folder)
    return sum(1 for line in read_text(claude_md)[0].splitlines() if any(needle in line for needle in needles))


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


def project_files(root: Path) -> list[str]:
    """The files a session could read: git's tracked and unignored ones; outside git, every file not under a dot
    folder."""
    try:
        listed = subprocess.run(['git', '-C', str(root), 'ls-files', '-co', '--exclude-standard'], capture_output=True,
                                text=True, encoding='utf-8', timeout=60)
        if listed.returncode == 0:
            return [line for line in listed.stdout.splitlines() if line]
    except (OSError, subprocess.SubprocessError):
        pass
    return sorted(path.relative_to(root).as_posix() for path in root.rglob('*')
                  if path.is_file() and not any(part.startswith('.') for part in path.relative_to(root).parts))


def report(root: Path, rule_tokens: int | None = None, read_tokens: int | None = None,
           always_tokens: int | None = None) -> list[str]:
    """One line per rule file over its budget, the worst file reads over theirs, then the always-loaded total."""
    rule_tokens = RULE_FILE_TOKENS if rule_tokens is None else rule_tokens
    read_tokens = READ_TOKENS if read_tokens is None else read_tokens
    always_tokens = ALWAYS_TOKENS if always_tokens is None else always_tokens
    rules = load_rules(root)
    cost = {rule.path: tokens(parse_frontmatter(read_text(root / rule.path)[0])[2]) for rule in rules}
    lines = [f'{path}: ~{size:,} tokens, over the {rule_tokens:,} one rule file may hold: rules only '
             '(history to docs/evidence/), split by subsystem' for path, size in cost.items() if size > rule_tokens]

    scoped = []
    for rule in rules:
        if rule.paths:
            literal = {pattern.strip().removeprefix('./') for pattern in rule.paths if not WILD.search(pattern)}
            globs = [pattern_regex(pattern) for pattern in rule.paths if WILD.search(pattern)]
            scoped.append((rule.path, literal, globs))
    reads = []
    for file in project_files(root):
        loaded = [path for path, literal, globs in scoped
                  if file in literal or any(glob.fullmatch(file) for glob in globs)]
        total = sum(cost[path] for path in loaded)
        if total > read_tokens:
            reads.append((total, file, loaded))
    reads.sort(key=lambda read: (-read[0], read[1]))
    for total, file, loaded in reads[:WORST_READS]:
        lines.append(f'{file}: reading it loads {len(loaded)} rule files ({", ".join(loaded)}), ~{total:,} tokens, '
                     f'over {read_tokens:,}: narrow their paths: or split them')
    if len(reads) > WORST_READS:
        lines.append(f'and {len(reads) - WORST_READS} more files whose read loads over {read_tokens:,} tokens')

    unscoped = [rule.path for rule in rules if rule.paths is None]
    claude_md = root / 'CLAUDE.md'
    always = sum(cost[path] for path in unscoped) + (tokens(read_text(claude_md)[0]) if claude_md.is_file() else 0)
    if always > always_tokens:
        noun = 'rule file' if len(unscoped) == 1 else 'rule files'
        lines.append(f'always loaded: CLAUDE.md + {len(unscoped)} {noun} without paths:, ~{always:,} tokens, '
                     f'over {always_tokens:,}')
    indexed = index_lines(root, rules)
    if indexed > CLAUDE_INDEX_LINES:
        lines.append(f'CLAUDE.md: {indexed} index lines pointing into rule files, over CLAUDE_INDEX_LINES '
                     f'({CLAUDE_INDEX_LINES}): one line per topic folder of .claude/rules/areas/, never one per '
                     'area file or section')
    return lines
