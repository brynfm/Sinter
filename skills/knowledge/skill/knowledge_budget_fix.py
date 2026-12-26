"""budget's gate output (spec C1): `budget: <item>` lines in check's wording, `fix:` blocks per kind, the last line and
the exit code (0 within or every over item exempt, 1 failing, 2 not priced: one line, nothing else). `--warn-only`
(D2, per project): every over item exempt. START_FOLDERS_GATE off: start-folder outcomes print as `budget: note`.
Print only: nothing here writes. Part of knowledge.py."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import knowledge_budget as budget
from knowledge_budget import Item, Limits, Verdict
from knowledge_budget_files import BudgetFilesError, file_list, read_inside
from knowledge_setup import KNOWLEDGE_RULE, PROJECT_LINE, STANDARD_LINE

SINTER_WRITTEN = 'Sinter-written: raise it to Sinter (`sessions.py raise`)'
RULE_FILE_FIX = ("rules only: story and measurements -> docs/evidence/; split by subsystem, each part's `paths:` "
                 'naming only files it governs')
READ_FIX = 'a split without narrower `paths:` does not lower a read'
ALWAYS_FIX = "give each rule file `paths:` naming only files it governs; story and measurements -> docs/evidence/"
GUIDE_FIX = 'every session of a harness reading it loads it whole: story and measurements -> docs/evidence/'
AGREEMENT_RULE = '.claude/rules/sessions.md'
# Copies of sessions_base.AGREEMENT_MARK and PROJECT_PART (the sessions skill installs apart from this one); a test
# pins them equal. The agreement's project part starts at that heading; all above it is Sinter-written.
AGREEMENT_MARK = re.compile(r'^<!-- /sessions agreement for: (.+?) -->$', re.MULTILINE)
PROJECT_PART = '## This project'
AGREEMENT_PROJECT_LINE = re.compile(rb'^' + re.escape(PROJECT_PART.encode()) + rb'[ \t]*\r?$', re.MULTILINE)


# --- item lines (check's wording) --------------------------------------------------------------------------------

def _parts(item: Item) -> list[list[str]]:
    return [line.split('\t') for line in item.detail.splitlines() if line]


def _number(part: list[str], index: int) -> int:
    """A detail's numeric field; 0 when absent or malformed (a cached detail from an older build)."""
    try:
        return int(part[index])
    except (IndexError, ValueError):
        return 0


def item_line(item: Item) -> str:
    """One over item, in check's words for the kinds check has."""
    if item.kind == 'rule-file':
        return (f'{item.subject}: ~{item.size:,} tokens, over the {item.limit:,} one rule file may hold: rules only '
                '(history to docs/evidence/), split by subsystem')
    if item.kind == 'read':
        noun = 'rule files' if all('.claude/rules/' in path for path in item.rule_files) else 'files'
        return (f'{item.subject}: reading it loads {len(item.rule_files)} {noun} ({", ".join(item.rule_files)}), '
                f'~{item.size:,} tokens, over {item.limit:,}: narrow their paths: or split them')
    if item.kind == 'always':
        memory = [part[0] for part in _parts(item) if part[0] not in item.rule_files]
        names = memory[:3] + ([f'{len(memory) - 3} more files'] if len(memory) > 3 else [])
        count = len(item.rule_files)
        if count:
            names.append(f'{count} rule file{"" if count == 1 else "s"} without paths:')
        where = '' if item.root == '.' else f' in {item.root}'
        return f'always loaded{where}: {" + ".join(names) or "nothing"}, ~{item.size:,} tokens, over {item.limit:,}'
    if item.kind == 'index':
        return (f'{item.subject}: {item.size} index lines pointing into rule files, over {item.limit_name} '
                f'({item.limit}): one line per topic folder of .claude/rules/areas/, never one per area file or section')
    return (f'{item.subject}: guide ~{item.size:,} tokens with its imports, over the {item.limit:,} {item.limit_name} '
            'a guide may hold')


def _item_lines(over: list[Item], prefix: str, worst_reads: int) -> list[str]:
    """Cheap items first, then the worst reads and a count of the rest, as check prints them."""
    reads = sorted((item for item in over if item.kind == 'read'), key=lambda item: (-item.size, item.subject))
    lines = [prefix + item_line(item) for item in over if item.kind != 'read']
    lines += [prefix + item_line(item) for item in reads[:worst_reads]]
    if len(reads) > worst_reads:
        lines.append(f'{prefix}and {len(reads) - worst_reads} more files whose read loads over {reads[0].limit:,} '
                     'tokens')
    return lines


# --- fix blocks --------------------------------------------------------------------------------------------------

def sinter_split(root: Path, path: str) -> tuple[int, int] | None:
    """(Sinter-written tokens, the project's tokens) of the knowledge rule (standard part between its markers) or the
    sessions agreement (all above `## This project`); None for any other file or one without the markers."""
    folder, _, name = path.rpartition('.claude/rules/')
    relative = '.claude/rules/' + name
    if (folder and not folder.endswith('/')) or relative not in (KNOWLEDGE_RULE, AGREEMENT_RULE):
        return None
    try:
        got = read_inside(root / path, root, budget.READ_BYTES_CAP)
    except BudgetFilesError:
        return None
    if got is None:
        return None
    data = got[0].encode('utf-8')
    if relative == KNOWLEDGE_RULE:
        standard = STANDARD_LINE.search(data)
        project = PROJECT_LINE.search(data, standard.end()) if standard else None
        if standard is None or project is None:
            return None
        start, end = standard.start(), project.start()
    else:
        if AGREEMENT_MARK.match(got[0].split('\n', 1)[0]) is None:
            return None
        found = AGREEMENT_PROJECT_LINE.search(data)
        start, end = 0, found.start() if found else len(data)
    sinter = data[start:end].decode('utf-8', 'replace')
    return budget.tokens(sinter), budget.tokens(got[0]) - budget.tokens(sinter)


def _owner_lines(root: Path, paths: list[str], excess: int | None = None) -> list[str]:
    """Sinter as the fix owner, else the project's part named as the cut. One rule file over its cap (`excess` = its
    tokens over RULE_FILE_TOKENS): Sinter only when its part exceeds that, so cutting it alone brings the file within.
    A read or always group (`excess` None): no one file's cut is the group's; Sinter when its part is the bigger share
    of the file."""
    lines: list[str] = []
    for path in paths:
        split = sinter_split(root, path)
        if split is None:
            continue
        sinter, project = split
        if (sinter >= project) if excess is None else (sinter > excess):
            lines.append(f"  {path}: {SINTER_WRITTEN} (its Sinter-written part ~{sinter:,} tokens; this project's "
                         f'part ~{project:,})')
        else:
            lines.append(f"  {path}: cut this project's part (~{project:,} tokens); the Sinter-written part "
                         f'(~{sinter:,}) is not the cut')
    return lines


def _rule_file_block(item: Item, root: Path) -> list[str]:
    lines = [f'fix: {item.subject} (~{item.size:,} tokens, {item.limit_name} {item.limit:,}), largest sections:']
    for part in _parts(item):
        lines.append(f'  {part[0] or "(before the first heading)"}: ~{_number(part, 1):,} tokens')
    if not item.detail:
        lines.append('  (no headings)')
    return lines + [f'  {RULE_FILE_FIX}'] + _owner_lines(root, [item.subject], item.size - item.limit)


def _read_blocks(reads: list[Item], root: Path, worst_reads: int) -> list[str]:
    """One block per group of reads loading the same rule-file set, worst group first."""
    groups: dict[tuple[str, tuple[str, ...]], list[Item]] = {}
    for item in sorted(reads, key=lambda item: (-item.size, item.subject)):
        groups.setdefault(budget.read_group(item), []).append(item)
    lines: list[str] = []
    for members in list(groups.values())[:worst_reads]:
        worst = members[0]
        files = 'file' if len(members) == 1 else 'files'
        lines.append(f'fix: read group, {len(members)} {files} over {worst.limit_name} {worst.limit:,} (worst '
                     f'{worst.subject}, ~{worst.size:,} tokens), loading:')
        for part in _parts(worst):
            path, pattern, count = (part + ['', ''])[:3]
            lines.append(f'  {path}: `{pattern}` matches {count} project files')
        lines.append(f'  {READ_FIX}')
        lines += _owner_lines(root, list(worst.rule_files))
    if len(groups) > worst_reads:
        lines.append(f'+{len(groups) - worst_reads} more read groups over')
    return lines


def _always_block(item: Item, root: Path) -> list[str]:
    parts = _parts(item)
    rules = sorted((part for part in parts if part[0] in item.rule_files), key=lambda part: (-_number(part, 1), part[0]))
    memory = [part for part in parts if part[0] not in item.rule_files]
    lines = [f'fix: always loaded in {item.root} (~{item.size:,} tokens, {item.limit_name} {item.limit:,})']
    if rules:
        lines.append('  rule files without paths:, largest first:')
        for part in rules:
            problem = part[2] if len(part) > 2 and part[2] else ''
            lines.append(f'    {part[0]}: ~{_number(part, 1):,} tokens' + (f' ({problem})' if problem else ''))
    if memory:
        lines.append('  instruction files and their imports:')
        lines += [f'    {part[0]}: ~{_number(part, 1):,} tokens' for part in memory]
    return lines + [f'  {ALWAYS_FIX}'] + _owner_lines(root, [part[0] for part in rules])


def _guide_block(item: Item) -> list[str]:
    lines = [f'fix: guide {item.subject} (~{item.size:,} tokens, {item.limit_name} {item.limit:,}), with its imports:']
    lines += [f'  {part[0]}: ~{_number(part, 1):,} tokens' for part in _parts(item)]
    return lines + [f'  {GUIDE_FIX}']


def blocks(verdict: Verdict, root: Path, worst_reads: int) -> list[str]:
    """`fix:` blocks for the verdict's over items, by kind; the index item's own line is its fix."""
    over = [item for item in verdict.items if item.over]
    lines: list[str] = []
    for item in over:
        if item.kind == 'rule-file':
            lines += _rule_file_block(item, root)
        elif item.kind == 'always':
            lines += _always_block(item, root)
        elif item.kind == 'guide':
            lines += _guide_block(item)
    return lines + _read_blocks([item for item in over if item.kind == 'read'], root, worst_reads)


# --- the gate ----------------------------------------------------------------------------------------------------

def gate_verdict(root: Path, *, start_folders_gate: bool | None = None, limit: Limits | None = None,
                 list_files: Callable[[Path], list[str]] | None = None) -> Verdict:
    """Every kind over git's file list. The list failing -> an unpriced `cannot list files: <reason>` verdict."""
    try:
        files = (list_files or (lambda top: file_list(top, budget.GIT_SECONDS)))(root)
    except BudgetFilesError as error:
        return Verdict((), False, (f'cannot list files: {error}',), (), ())
    gate = budget.START_FOLDERS_GATE if start_folders_gate is None else start_folders_gate
    return budget.items(root, budget.KINDS, files, start_folders_gate=gate, limit=limit)


def outcome(verdict: Verdict, root: Path, *, warn_only: bool = False, start_folders_gate: bool | None = None,
            worst_reads: int | None = None) -> tuple[list[str], int]:
    """(stdout lines, exit code) per the spec's exit table."""
    if verdict.unpriced:
        return [verdict.unpriced[0]], 2
    gate = budget.START_FOLDERS_GATE if start_folders_gate is None else start_folders_gate
    worst = budget.WORST_READS if worst_reads is None else worst_reads
    over = [item for item in verdict.items if item.over]
    noted = [item for item in over if not gate and item.root != '.']
    counted = [item for item in over if gate or item.root == '.']
    failing: list[Item] = [] if warn_only else counted
    warned: list[Item] = counted if warn_only else []
    not_priced = [note for note in verdict.notes if note.startswith('start folder not priced: ')]
    lines = _item_lines(failing, 'budget: ', worst) + _item_lines(warned, 'budget: ', worst)
    lines += _item_lines(noted, 'budget: note ', worst) + [f'budget: note {note}' for note in verdict.notes]
    lines += [f'budget: import outside the project, not priced: {written}' for written in verdict.outside_imports]
    lines += [f'budget: rule file outside the project, not priced: {path}' for path in verdict.outside_rules]
    if failing:
        lines += blocks(replace(verdict, items=tuple(failing)), root, worst)
    count = len(over) + len(not_priced)
    lines.append(f'budget: over, {count} items, {len(failing)} failing' if count else 'budget: within')
    return lines, 1 if failing else 0
