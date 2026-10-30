"""check (j227): a read-only audit of a project's knowledge base. Notes (frontmatter, links, length), the glossary,
INDEX.md and the rule files, one line per problem; notes that may be out of date are listed apart, never failed.
Part of knowledge.py, one module per job."""

from __future__ import annotations

import os
import re
from datetime import date
from pathlib import Path
from urllib.parse import unquote

from knowledge_notes import (GLOSSARY, INDEX, NO_FRONTMATTER, UNCLOSED, Note, load_glossary, load_notes, load_rules,
                             prose, read_text)
from knowledge_search import STALE_DAYS, checked_date, local_sources, render_index, source_changes, stale, text_of

MAX_LINES = 150
STATUSES = ('current', 'superseded')
ORIGINS = ('hand', 'generated')
AREAS = '.claude/rules/areas/'
LINK = re.compile(r'\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+(?:"[^"]*"|\'[^\']*\'))?\s*\)')
INLINE_CODE = re.compile(r'`[^`]*`')
SCHEME = re.compile(r'[A-Za-z][A-Za-z0-9+.-]+:')  # two letters or more: `C:` is a drive, not a scheme


def _resolve(base: Path, target: str) -> tuple[bool, str | None]:
    """Walk `target` (`/`-separated) from `base`, each name compared with the folder's listing, so a difference in
    case fails on every system: (found, the name that differs only in case)."""
    current = base
    for part in target.split('/'):
        if part in ('', '.'):
            continue
        if part == '..':
            current = current.parent
            continue
        try:
            names = os.listdir(current)
        except OSError:
            return False, None
        if part not in names:
            return False, next((name for name in names if name.lower() == part.lower()), None)
        current = current / part
    return True, None


def _broken_link(folder: Path, target: str) -> str | None:
    """Why a markdown link `target` in a note of `folder` fails, else None. URLs, `mailto:` and bare `#fragments`
    are not checked; a `#fragment` is dropped; `/x` is from the project root."""
    path = unquote(target.split('#', 1)[0])
    if not path or path.startswith('//') or SCHEME.match(path):
        return None
    found, differs = _resolve(folder, path)
    return None if found else f'broken link: {target}' + (f' (case differs: {differs})' if differs else '')


def _links(body: str) -> list[str]:
    """The targets of the markdown links in a body, outside code fences and inline code."""
    return [target for line in prose(body) for target in LINK.findall(INLINE_CODE.sub('', line))]


def _note_errors(root: Path, note: Note) -> list[str]:
    path, fields = note.path, note.fields
    errors = [f'{path}: {problem}' for problem in note.problems]
    framed = NO_FRONTMATTER not in note.problems and UNCLOSED not in note.problems
    if framed and not any(problem.startswith('description:') for problem in note.problems):
        if isinstance(fields.get('description'), (list, dict)):
            errors.append(f'{path}: description: must be text, not a list or map')
        elif not text_of(fields.get('description')).strip():
            errors.append(f'{path}: no description')
    if 'checked' in fields and checked_date(note) is None:
        shown = fields['checked'] if isinstance(fields['checked'], str) else 'a list or map'
        errors.append(f'{path}: checked: not YYYY-MM-DD ({shown})')
    for key, allowed in (('status', STATUSES), ('source', ORIGINS)):
        if key in fields and fields[key] not in allowed:
            errors.append(f'{path}: {key}: "{text_of(fields[key])}" is not {" or ".join(allowed)}')
    if fields.get('status') == 'superseded':
        target = text_of(fields.get('superseded_by')).strip().replace('\\', '/')
        if not target:
            errors.append(f'{path}: superseded_by: missing (status is superseded)')
        elif not any(_resolve(base, target)[0] for base in (root, (root / path).parent)):
            errors.append(f'{path}: superseded_by: {target} does not exist')
    folder = (root / path).parent
    for target in _links(note.body):
        problem = _broken_link(root if target.startswith('/') else folder, target)
        if problem:
            errors.append(f'{path}: {problem}')
    if note.lines > MAX_LINES:
        errors.append(f'{path}: {note.lines} lines (max {MAX_LINES}); split it')
    return errors


def _index_errors(root: Path, notes: list[Note]) -> list[str]:
    path = root / INDEX
    if not path.is_file():
        return [f'{INDEX}: missing; run knowledge.py index']
    return [] if read_text(path)[0] == render_index(notes) else [f'{INDEX}: stale; run knowledge.py index']


def _rule_errors(root: Path) -> list[str]:
    """A rule file with a `paths:` key is an area file wherever it sits (`doctrine/` counts): its `paths:` must parse,
    or Claude Code loads it in every session. A file under `areas/` must have one. Others (sessions.md) need none."""
    errors: list[str] = []
    for rule in load_rules(root):
        errors += [f'{rule.path}: {problem}' for problem in rule.problems]
        if rule.path.startswith(AREAS) and rule.paths is None and not rule.problems:
            errors.append(f'{rule.path}: no paths: loads in every session')
    return errors


def check(root: Path, days: int = STALE_DAYS, today: date | None = None) -> tuple[list[str], list[str]]:
    """(errors, stale), each line `<path>: <problem>`: errors fail the check, stale notes are only listed. One `git log`
    serves the local sources of every note."""
    today = today or date.today()
    notes = load_notes(root)
    changes = source_changes(root, [path for note in notes for path in local_sources(note)])
    errors: list[str] = []
    old: list[str] = []
    for note in notes:
        errors += _note_errors(root, note)
        warning = stale(note, root, days, today, changes)
        if warning:
            old.append(f'{note.path}: {warning}')
    errors += _index_errors(root, notes)
    errors += [f'{GLOSSARY}: {problem}' for problem in load_glossary(root)[1]]
    errors += _rule_errors(root)
    return errors, old
