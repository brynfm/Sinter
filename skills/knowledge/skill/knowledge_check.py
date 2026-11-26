"""check (j227): a read-only audit of a project's knowledge base. Notes (frontmatter, links, length), the glossary,
INDEX.md and the rule files, one line per problem; notes that may be out of date are listed apart, never failed.
Part of knowledge.py, one module per job."""

from __future__ import annotations

import os
import posixpath
import re
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from urllib.parse import unquote

from knowledge_notes import (GLOSSARY, INDEX, NO_FRONTMATTER, UNCLOSED, Note, is_decision, load_glossary, load_notes,
                             load_rules, prose, read_note, read_text)
from knowledge_search import (DRIVE, STALE_DAYS, checked_date, decided_date, local_sources, render_index,
                              source_changes, stale, text_of)
from knowledge_setup import KNOWLEDGE_RULE, STANDARD_LINE, STANDARD_VERSION

MAX_LINES = 150
STATUSES = ('current', 'superseded')
DECISION_STATUSES = ('current', 'deferred', 'superseded')  # `deferred` is a decision state only (j194)
ORIGINS = ('hand', 'generated')
KINDS = ('decision',)
DECIDERS = ('owner', 'coordinator')  # coordinator = the stand-in answering for the owner
BACK_POINTERS = (('supersedes', 'superseded_by'), ('amends', 'amended_by'))
NOT_RELATIVE = 'is not project-relative (absolute, drive, ~ or ..)'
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


def _candidates(note_path: str, target: str) -> list[str]:
    """The project paths a pointer `target` in the note `note_path` may name: from the project root, then from the
    note's folder; `\\` read as `/`, `.` and `..` folded, none above the root."""
    target = target.strip().replace('\\', '/')
    if not target:
        return []
    found = []
    for candidate in (target, posixpath.join(posixpath.dirname(note_path), target)):
        candidate = posixpath.normpath(candidate).lstrip('/')
        if candidate not in ('', '.', '..') and not candidate.startswith('../') and candidate not in found:
            found.append(candidate)
    return found


def _locate(root: Path, note_path: str, target: str, pending: Mapping[str, Note]) -> str | None:
    """The project path `target` names when that file exists (exact case) or is `pending`; else None."""
    return next((candidate for candidate in _candidates(note_path, target)
                 if candidate in pending or _resolve(root, candidate)[0]), None)


def _pointers(value: object) -> list[str]:
    """A pointer field's paths: one text value or a list of them, blanks dropped."""
    items = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return [item.strip() for item in items if isinstance(item, str) and item.strip()]


def _where_paths(note: Note) -> list[str]:
    return _pointers(note.fields.get('where')) if is_decision(note) else []


def _machine_path(where: str) -> bool:
    """An absolute, drive-letter, home or `..` path: a tracked note must not carry one."""
    path = where.replace('\\', '/')
    return path.startswith(('/', '~')) or bool(DRIVE.match(path)) or '..' in path.split('/')


def _decision_errors(root: Path, note: Note, pending: Mapping[str, Note]) -> list[str]:
    """The rules a `kind: decision` note adds (spec D1): decided, decided_by, reopen_when, back-pointers, where."""
    path, fields = note.path, note.fields
    errors: list[str] = []
    if 'decided' not in fields:
        errors.append(f'{path}: decided: missing (kind is decision)')
    elif decided_date(note) is None:
        shown = fields['decided'] if isinstance(fields['decided'], str) else 'a list or map'
        errors.append(f'{path}: decided: not YYYY-MM-DD ({shown})')
    if 'decided_by' not in fields:
        errors.append(f'{path}: decided_by: missing (kind is decision)')
    elif fields['decided_by'] not in DECIDERS:
        errors.append(f'{path}: decided_by: "{text_of(fields["decided_by"])}" is not {" or ".join(DECIDERS)}')
    if fields.get('status') == 'deferred' and not text_of(fields.get('reopen_when')).strip():
        errors.append(f'{path}: reopen_when: missing (status is deferred)')
    for key, back in BACK_POINTERS:
        if key not in fields:
            continue
        if isinstance(fields[key], (list, dict)):  # one note supersedes or amends one: never flattened
            errors.append(f'{path}: {key}: must be one path, not a list or map')
            continue
        target = text_of(fields[key]).strip()
        located = _locate(root, path, target, pending)
        if located is None:
            errors.append(f'{path}: {key}: {target or "(empty)"} does not exist')
            continue
        other = pending.get(located) or read_note(root, located)
        if not any(path in _candidates(other.path, pointer) for pointer in _pointers(other.fields.get(back))):
            lacks = f'is not {path}' if back == 'superseded_by' else f'lacks {path}'
            errors.append(f'{path}: {key}: {target} does not point back ({back} {lacks})')
    if isinstance(fields.get('where'), dict):
        errors.append(f'{path}: where: must be a path or a list of paths, not a map')
    errors += [f'{path}: where: {where} {NOT_RELATIVE}' for where in _where_paths(note) if _machine_path(where)]
    return errors


def note_errors(root: Path, note: Note, pending: Mapping[str, Note] | None = None) -> list[str]:
    """One note's errors, each `<path>: <problem>`. A path in `pending` (project-relative POSIX -> its Note) counts as
    written and its Note serves the back-pointer checks: decide validates two notes before writing either."""
    pending = pending or {}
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
    if isinstance(fields.get('kind'), (list, dict)):
        errors.append(f'{path}: kind: must be text, not a list or map')
    elif 'kind' in fields and fields['kind'] not in KINDS:
        errors.append(f'{path}: kind: "{text_of(fields["kind"])}" is not {" or ".join(KINDS)}')
    statuses = DECISION_STATUSES if is_decision(note) else STATUSES
    for key, allowed in (('status', statuses), ('source', ORIGINS)):
        if key in fields and fields[key] not in allowed:
            hint = ' (deferred: kind: decision only)' if fields[key] == 'deferred' and key == 'status' else ''
            errors.append(f'{path}: {key}: "{text_of(fields[key])}" is not {" or ".join(allowed)}{hint}')
    if fields.get('status') == 'superseded':
        target = text_of(fields.get('superseded_by')).strip().replace('\\', '/')
        if not target:
            errors.append(f'{path}: superseded_by: missing (status is superseded)')
        elif _locate(root, path, target, pending) is None:
            errors.append(f'{path}: superseded_by: {target} does not exist')
    if is_decision(note):
        errors += _decision_errors(root, note, pending)
    folder = (root / path).parent
    for target in _links(note.body):
        problem = _broken_link(root if target.startswith('/') else folder, target)
        if problem:
            errors.append(f'{path}: {problem}')
    if note.lines > MAX_LINES:
        errors.append(f'{path}: {note.lines} lines (max {MAX_LINES}); split it')
    return errors


_note_errors = note_errors  # the name before j194


def _note_warnings(root: Path, note: Note) -> list[str]:
    """A decision's `where` path missing here: listed, never failed (the artefact may live on another machine)."""
    return [f'{note.path}: where: {where} does not exist' for where in _where_paths(note)
            if not _machine_path(where) and not _resolve(root, where.replace('\\', '/'))[0]]


def _standard_part_warning(root: Path) -> list[str]:
    """The rule file's standard part older than this skill's: listed (`knowledge.py setup --refresh` fixes it), never
    failed. No rule file or no marker (a project that never ran setup) -> nothing."""
    try:
        found = STANDARD_LINE.search((root / KNOWLEDGE_RULE).read_bytes())
    except OSError:
        return []
    version = int(found.group(1)) if found else STANDARD_VERSION
    if version >= STANDARD_VERSION:
        return []
    return [f'standard part v{version} < v{STANDARD_VERSION}: run knowledge.py setup --refresh']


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


def check(root: Path, days: int = STALE_DAYS, today: date | None = None
          ) -> tuple[list[str], list[str], list[str]]:
    """(errors, stale, warnings), each line `<path>: <problem>`: errors fail the check, stale notes and warnings are
    only listed. One `git log` serves the local sources of every note."""
    today = today or date.today()
    notes = load_notes(root)
    changes = source_changes(root, [path for note in notes for path in local_sources(note)])
    errors: list[str] = []
    old: list[str] = []
    warnings: list[str] = []
    for note in notes:
        errors += note_errors(root, note)
        warnings += _note_warnings(root, note)
        warning = stale(note, root, days, today, changes)
        if warning:
            old.append(f'{note.path}: {warning}')
    errors += _index_errors(root, notes)
    errors += [f'{GLOSSARY}: {problem}' for problem in load_glossary(root)[1]]
    errors += _rule_errors(root)
    warnings += _standard_part_warning(root)
    return errors, old, warnings
