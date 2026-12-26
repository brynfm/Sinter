"""setup (j227): create a project's knowledge core, and bring the standard part of its rule file up to date. The rule
file is `.claude/rules/knowledge.md`, loaded in every session: a standard part from templates/knowledge-rule.md (this
module owns it) and a project part (the project owns it, byte for byte). Part of knowledge.py, one module per job."""

from __future__ import annotations

import os
import re
from pathlib import Path

from knowledge_budget_place import config_root, own_root
from knowledge_notes import GLOSSARY, INDEX, RULES, UnsafePath, load_notes, write_inside
from knowledge_search import render_index

STANDARD_VERSION = 4
KNOWLEDGE_RULE = f'{RULES}/knowledge.md'
TEMPLATE = Path(__file__).resolve().parent / 'templates' / 'knowledge-rule.md'
STANDARD_MARKER = (f'<!-- knowledge standard part v{STANDARD_VERSION}: refreshed by knowledge.py setup --refresh; '
                   'edit the project part below -->')
PROJECT_MARKER = '<!-- knowledge project part -->'
NEW_PROJECT_PART = '## This project\n\n(no other stores yet)\n'
RULES_IN_AGENTS = ("no rule file: a chat's rules here are Sinter's block in AGENTS.md, which the user writes from their own "
                   "terminal (the command: this skill's setup.md)")
REFUSED = 'refused: '  # a line starting so means setup did not do what was asked: the CLI exits 1
# group 1: the version; knowledge_check reads it too
STANDARD_LINE = re.compile(rb'^<!-- knowledge standard part v(\d+):[^\n]*-->[ \t]*\r?$', re.MULTILINE)
PROJECT_LINE = re.compile(rb'^<!-- knowledge project part -->[ \t]*\r?$', re.MULTILINE)


def standard_part() -> str:
    """The standard part as `setup` writes it: the marker line, then the template; LF, ends with a newline."""
    template = TEMPLATE.read_text(encoding='utf-8').replace('\r\n', '\n')
    return STANDARD_MARKER + '\n' + template.strip('\n') + '\n'


def _refresh(root: Path, dry_run: bool) -> list[str]:
    """Rewrite what lies between the standard marker and the project marker, in the line ending of the marker line (a
    CRLF checkout stays CRLF); everything else stays byte for byte. A file without both markers (in that order) is not
    ours to rewrite."""
    path = root / KNOWLEDGE_RULE
    data = path.read_bytes()
    standard = STANDARD_LINE.search(data)
    project = PROJECT_LINE.search(data, standard.end()) if standard else None
    if standard is None or project is None:
        return [f'{REFUSED}{KNOWLEDGE_RULE} lacks the knowledge markers (standard part, then project part), so it is '
                'not overwritten; add them around your text, or move the file aside and run setup']
    newline = b'\r\n' if standard.group().endswith(b'\r') else b'\n'  # the marker line's own ending is the file's
    fresh = standard_part().encode('utf-8').replace(b'\n', newline)
    if data[standard.start():project.start()] == fresh:
        return []
    if not dry_run:
        write_inside(root, path, data[:standard.start()] + fresh + data[project.start():])
    return [f'{"would refresh" if dry_run else "refreshed"} {KNOWLEDGE_RULE}']


def _own_kind() -> bool:
    """Sinter works from its own root: the tool here reads AGENTS.md, never a rule file."""
    return own_root(Path.home()) == config_root(os.environ)


def setup(root: Path, refresh: bool = False, dry_run: bool = False) -> list[str]:
    """Create what is missing of docs/knowledge/glossary.md, docs/knowledge/INDEX.md and .claude/rules/knowledge.md;
    with `refresh`, bring the standard part of an existing rule file up to date. One line per action, or `nothing to
    do`. Never creates areas/, never touches CLAUDE.md or any other rule file."""
    done: list[str] = []
    creations = {GLOSSARY: lambda: '# Glossary\n\n', INDEX: lambda: render_index(load_notes(root)),
                 KNOWLEDGE_RULE: lambda: standard_part() + PROJECT_MARKER + '\n' + NEW_PROJECT_PART}
    if own := _own_kind():
        del creations[KNOWLEDGE_RULE]
    for relative, text in creations.items():
        path = root / relative
        if path.exists():
            continue
        if not dry_run:
            try:
                write_inside(root, path, text().encode('utf-8'))
            except UnsafePath as refused:
                done.append(f'{REFUSED}{relative} not created: {refused}')
                continue
        done.append(f'{"would create" if dry_run else "created"} {relative}')
    if own and done:
        done.append(RULES_IN_AGENTS)
    if refresh and (root / KNOWLEDGE_RULE).is_file():
        try:
            done += _refresh(root, dry_run)
        except UnsafePath as refused:
            done.append(f'{REFUSED}{KNOWLEDGE_RULE} not refreshed: {refused}')
    return done or ['nothing to do']
