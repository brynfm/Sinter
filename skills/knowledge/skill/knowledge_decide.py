"""decide (j194): an owner decision recorded as a note in docs/knowledge/decisions/, and the note it supersedes or
amends marked, with no partial state (spec D1, D2). Both texts are computed and checked before either is written; the
old note is edited line-wise on its raw bytes, never through read_text, so its newline style, byte-order mark and
every byte outside the edited lines stay. Part of knowledge.py, one module per job."""

from __future__ import annotations

import contextlib
import re
import shutil
import subprocess
import sys
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from knowledge_check import note_errors
from knowledge_notes import (GLOSSARY, HEADING_LINE, INDEX, KEY_LINE, LIBRARY, Note, UnsafePath, blocks, classified,
                             is_decision, load_notes, note_from_text, read_note, reserve_inside, write_inside)
from knowledge_search import GIT_SECONDS, NO_WINDOW, render_index, text_of

NO_LIBRARY = 'no knowledge library here: run knowledge.py setup first'
NO_TRIGGER = 'deferred needs a reopen trigger (--reopen-when)'
DECISIONS = f'{LIBRARY}/decisions'
MAX_TITLE = 80
MAX_LINE = 160  # description, reopen_when: a find line stays near 300 bytes
MAX_BODY_LINES = 40  # the note's body, its H1 included (D1)
MAX_SLUG = 60
REQUIRED = ('Decision', 'Why')
DAY_FORMAT = re.compile(r'\d{4}-\d{2}-\d{2}')
BOM = chr(0xFEFF)  # a byte-order mark, decoded
MAIN_WORKTREE = 'the main worktree'  # its path unknown: a separate git dir or a bare repository


class DecideRefusal(Exception):
    """Nothing was written; the message is the one-line reason."""


class DecideFailed(Exception):
    """The notes are written but a later step failed (the index, or check on what was written): one line, no undo."""


# Each decision note names the chat that wrote it, so a forged owner note can be traced to its session.
# Read from the harness's own env: a trace, not proof (a command can set the variable). First found wins; Claude Code
# last: a Codex, Pi or Antigravity worker a Claude chat started inherits the dispatcher's id beside its own.
SESSION_ENVS = (('codex', 'CODEX_THREAD_ID'), ('pi', 'PI_SESSION_ID'), ('antigravity', 'ANTIGRAVITY_CONVERSATION_ID'),
                ('claude', 'CLAUDE_CODE_SESSION_ID'))
UNKNOWN_SESSION = 'unknown'
SESSION_VALUE = re.compile(r'[A-Za-z0-9._-]{1,100}')


def writing_session(env) -> str:
    """`<harness>:<id>` of the first harness env id set and well formed, else UNKNOWN_SESSION."""
    for harness, key in SESSION_ENVS:
        value = env.get(key, '')
        if SESSION_VALUE.fullmatch(value):
            return f'{harness}:{value}'
    return UNKNOWN_SESSION


@dataclass
class DecideRequest:
    title: str
    tags: list[str]
    body: str | None  # --body-file's text: the sections below the H1
    decision: str | None  # short form, with `why`
    why: str | None
    description: str | None  # None or blank: the title
    where: list[str]
    supersedes: str | None
    amends: str | None
    reopen_when: str | None  # not None = deferred
    by: str = 'owner'
    date: str | None = None  # YYYY-MM-DD; None: `decide`'s `today`
    session: str = UNKNOWN_SESSION  # `written_in`: writing_session(os.environ) from the CLI


def slug_of(title: str) -> str:
    """The file-name words of `title`: accents folded to ASCII, lower case, each run of anything else one `-`, at most
    MAX_SLUG characters, cut at a dash when one falls within them."""
    folded = unicodedata.normalize('NFKD', title).encode('ascii', 'ignore').decode('ascii')
    slug = re.sub(r'[^a-z0-9]+', '-', folded.lower()).strip('-')
    if len(slug) > MAX_SLUG:
        head = slug[:MAX_SLUG + 1]  # a dash just past the cap still ends a whole word
        cut = head.rfind('-')
        slug = head[:cut] if cut > 0 else slug[:MAX_SLUG]
    return slug


def quoted(text: str) -> str:
    """`text` as a double-quoted scalar of the frontmatter subset: only `\\` and `"` escaped (knowledge_notes._unquote
    reads exactly these back)."""
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"'


def _quoted_list(items: list[str]) -> str:
    return '[' + ', '.join(quoted(item) for item in items) + ']'


def project_path(root: Path, text: str) -> str | None:
    """`text` (`/` or `\\`, from the project root or absolute) as a POSIX path from `root`; None when it leaves the
    project or names a server. Lives here, not in knowledge.py (CLI side): no import cycle."""
    path = Path(text.strip().replace('\\', '/'))
    if str(path)[:2] in ('//', '\\\\') and str(root)[:2] != str(path)[:2]:  # resolving it would call that server
        return None
    try:
        return (path if path.is_absolute() else root / path).resolve().relative_to(root).as_posix()
    except (ValueError, OSError):
        return None


def _one_line(name: str, text: str, limit: int | None = None) -> str:
    text = text.strip()
    if '\n' in text or '\r' in text:
        raise DecideRefusal(f'{name}: must be one line')
    if limit is not None and len(text) > limit:
        raise DecideRefusal(f'{name}: {len(text)} characters (max {limit})')
    return text


def _git(root: Path, *args: str) -> subprocess.CompletedProcess | None:
    git = shutil.which('git')
    if git is None:
        return None
    try:
        return subprocess.run([git, *args], cwd=root, capture_output=True, timeout=GIT_SECONDS,
                              creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except (OSError, subprocess.SubprocessError):
        return None


def ignored_worktree_main(root: Path) -> str | None:
    """Where to run decide instead when `root` is a linked git worktree whose library path git ignores: notes written
    there are never seen from the main tree (D2). The main tree's path when the common git folder is its `.git`, else
    MAIN_WORKTREE. None otherwise, and when git is absent or fails (exit 128: not a repository)."""
    dirs = _git(root, 'rev-parse', '--git-dir', '--git-common-dir')
    if dirs is None or dirs.returncode != 0:
        return None
    found = dirs.stdout.decode('utf-8', errors='replace').splitlines()
    if len(found) != 2:
        return None
    git_dir, common = ((root / line.strip()).resolve() for line in found)
    if git_dir == common:  # the main tree; a submodule too (its .git file names its own git folder)
        return None
    ignored = _git(root, 'check-ignore', '-q', LIBRARY)
    if ignored is None or ignored.returncode != 0:
        return None
    return str(common.parent) if common.name == '.git' else MAIN_WORKTREE


def _where(root: Path, given: str) -> str:
    """A --where path from the project root (`./x` -> `x`, an absolute one inside the project made relative); one
    outside kept as given, `/` for `\\`, for check to refuse."""
    text = _one_line('where', given)
    return project_path(root, text) or text.replace('\\', '/')


def _day(given: str | None, today: date) -> str:
    if given is None:
        return today.isoformat()
    text = given.strip()
    if DAY_FORMAT.fullmatch(text):
        try:
            date.fromisoformat(text)
            return text
        except ValueError:  # 2026-13-01
            pass
    raise DecideRefusal(f'date: {text} is not YYYY-MM-DD')


def _body(title: str, request: DecideRequest, reopen_when: str | None) -> str:
    """The note below its frontmatter: the H1, then the body file's sections, or the short form's Decision and Why
    (and Reopen when, for a deferral) in D1's order."""
    short = request.decision is not None or request.why is not None
    if request.body is not None and short:
        raise DecideRefusal('give --body-file or --decision and --why, not both')
    if request.body is None and not short:
        raise DecideRefusal('no body: give --body-file, or --decision and --why')
    if request.body is not None:
        sections = request.body.replace('\r\n', '\n').removeprefix(BOM).strip('\n')
    else:
        decision, why = (request.decision or '').strip(), (request.why or '').strip()
        if not decision or not why:
            raise DecideRefusal('short form needs both --decision and --why')
        parts = [('Decision', decision), ('Why', why)] + ([('Reopen when', reopen_when)] if reopen_when else [])
        sections = '\n\n'.join(f'## {heading}\n\n{text}' for heading, text in parts)
    body = f'# {title}\n\n{sections}\n'
    found = blocks(body)
    for heading in REQUIRED:
        if not any(block.level == 2 and block.heading.strip().lower() == heading.lower()
                   and any(line.strip() for line in block.text) for block in found):
            raise DecideRefusal(f'body: no ## {heading} section (or nothing under it)')
    lines = body.count('\n')
    if lines > MAX_BODY_LINES:
        raise DecideRefusal(f'body: {lines} lines with the H1 (max {MAX_BODY_LINES})')
    return body


@dataclass
class _OldNote:
    """A note to supersede or amend, as read: its raw bytes split on `\\n` (a CRLF line keeps its `\\r`), and the
    same lines as note_from_text reads them, so an index means the same line in both."""
    path: str
    note: Note
    lines: list[bytes]
    texts: list[str]
    close: int  # the closing `---`
    h1: int

    def _ending(self, index: int) -> bytes:
        return b'\r' if self.lines[index].endswith(b'\r') else b''

    def _key_line(self, key: str) -> int | None:
        """The frontmatter line of `key`, as knowledge_notes._parse_block finds it."""
        for index in range(1, self.close):
            text = self.texts[index]
            match = KEY_LINE.fullmatch(text.rstrip())
            if match and text[:1] not in ' \t#' and match.group(1) == key:
                return index
        return None

    def edited(self, key: str, new_path: str, day: str) -> bytes:
        """The bytes with only the pointer lines (D1) set and one banner directly below the H1 (older banners move
        down); a changed line keeps its own ending, an added one takes that of the line it joins."""
        if key == 'supersedes':
            changes = [('status', quoted('superseded')), ('superseded_by', quoted(new_path))]
            banner = f'> Superseded by {new_path} ({day})'
        else:
            value = self.note.fields.get('amended_by')
            earlier = [value] if isinstance(value, str) else value if isinstance(value, list) else []
            changes = [('amended_by', _quoted_list([item.strip() for item in earlier if item.strip()] + [new_path]))]
            banner = f'> Amended by {new_path} ({day})'
        lines = list(self.lines)
        added: list[bytes] = []
        for name, value in changes:
            line = f'{name}: {value}'.encode('utf-8')
            index = self._key_line(name)
            if index is None:
                added.append(line + self._ending(self.close))
            else:
                lines[index] = line + self._ending(index)
        if self.h1 == len(lines) - 1:  # the H1 ends the file: it gains the file's line ending, the banner ends it now
            lines[self.h1] += self._ending(0)
            lines.append(banner.encode('utf-8'))
        else:
            lines.insert(self.h1 + 1, banner.encode('utf-8') + self._ending(self.h1))
        lines[self.close:self.close] = added  # above the body: the H1's index was used first
        return b'\n'.join(lines)


def _old_note(root: Path, key: str, given: str) -> _OldNote:
    """The note `given` names, read raw and checked for the edit; DecideRefusal on any read or parse problem."""
    relative = project_path(root, given)
    if (relative is None or not relative.startswith(f'{LIBRARY}/') or not relative.endswith('.md')
            or relative in (GLOSSARY, INDEX) or not (root / relative).is_file()):
        raise DecideRefusal(f'{key}: {given.strip()} is not a note in {LIBRARY}/')
    try:
        raw = (root / relative).read_bytes()
    except OSError as error:
        raise DecideRefusal(f'{key}: {relative} is unreadable ({error.strerror or error})') from None
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        raise DecideRefusal(f'{key}: {relative} is not valid UTF-8') from None
    note = note_from_text(relative, text)
    if note.problems:
        raise DecideRefusal(f'{key}: {relative}: frontmatter does not parse ({note.problems[0]})')
    if not is_decision(note):
        raise DecideRefusal(f'{key}: {relative} is not a decision note (no kind: decision)')
    successor = text_of(note.fields.get('superseded_by')).strip()
    if key == 'supersedes' and (successor or note.fields.get('status') == 'superseded'):
        raise DecideRefusal(f'{key}: {relative} is already superseded by {successor or "(none named)"}')
    if key == 'amends' and not isinstance(note.fields.get('amended_by', []), (str, list)):
        raise DecideRefusal(f'{key}: {relative}: amended_by is not a path or a list of paths')
    texts = text.replace('\r\n', '\n').removeprefix(BOM).split('\n')  # as note_from_text: same line count
    close = next(index for index in range(1, len(texts)) if texts[index].rstrip() == '---')
    body_start = close + 1
    body = classified('\n'.join(texts[body_start:]))  # code fences hold no heading, as in blocks()
    h1 = next((body_start + offset for offset, (line, in_code) in enumerate(body)
               if not in_code and (heading := HEADING_LINE.fullmatch(line)) and len(heading.group(1)) == 1), None)
    if h1 is None:
        raise DecideRefusal(f'{key}: {relative} has no H1 to put the banner under')
    return _OldNote(relative, note, raw.split(b'\n'), texts, close, h1)


def _remove_new(path: Path, relative: str, why: str) -> DecideRefusal:
    """The refusal once the new note is removed (D2 step 3: neither changes); DecideFailed when it cannot be."""
    try:
        path.unlink()
    except OSError as left:
        raise DecideFailed(f'{why}; {relative} is written and could not be removed ({left}): delete it by '
                           'hand') from None
    return DecideRefusal(f'{why}: removed {relative}; nothing changed')


def _write_old(root: Path, old: _OldNote, data: bytes, path: Path, relative: str) -> None:
    """Write the old note, its bytes read again first: changed since validation (a hand edit) -> refused. On any
    refusal or failure the new note is removed, so neither changes (D2 step 3)."""
    try:
        unchanged = (root / old.path).read_bytes() == b'\n'.join(old.lines)
    except OSError as error:
        raise _remove_new(path, relative, f'{old.path} not written ({error})') from None
    if not unchanged:
        raise _remove_new(path, relative, f'{old.path} changed since decide read it') from None
    try:
        write_inside(root, root / old.path, data)
    except (OSError, UnsafePath) as error:
        raise _remove_new(path, relative, f'{old.path} not written ({error})') from None


def decide(root: Path, request: DecideRequest, today: date) -> Path:
    """Write the decision note `request` describes, mark the note it supersedes or amends, regenerate INDEX.md; the
    new note's path. DecideRefusal: nothing written. DecideFailed: the notes are written, a later step failed."""
    root = root.resolve()
    main_tree = ignored_worktree_main(root)
    if main_tree is not None:
        raise DecideRefusal(f'a linked git worktree with {LIBRARY} gitignored: notes written here are never seen from '
                            f'the main tree; run decide there: {main_tree}')
    if not (root / LIBRARY).is_dir():
        raise DecideRefusal(NO_LIBRARY)
    title = _one_line('title', request.title, MAX_TITLE)
    if not title:
        raise DecideRefusal('title: empty')
    slug = slug_of(title)
    if not slug:
        raise DecideRefusal(f'title: "{title}" needs ASCII letters or digits for its file name')
    tags = [_one_line('tags', tag) for tag in request.tags if tag.strip()]
    if not tags:
        raise DecideRefusal('tags: none given (--tags a,b)')
    description = _one_line('description', request.description or '', MAX_LINE) or title
    reopen_when = None if request.reopen_when is None else _one_line('reopen_when', request.reopen_when, MAX_LINE)
    if reopen_when == '':
        raise DecideRefusal(NO_TRIGGER)
    day = _day(request.date, today)
    body = _body(title, request, reopen_when)
    pointers = [(key, given) for key, given in (('supersedes', request.supersedes), ('amends', request.amends))
                if given is not None]
    if len(pointers) > 1:
        raise DecideRefusal('give --supersedes or --amends, not both')
    where = [_where(root, item) for item in request.where if item.strip()]
    relative = f'{DECISIONS}/{day}-{slug}.md'
    path = root / relative
    if path.exists() or path.is_symlink():  # a dangling link takes the name too
        raise DecideRefusal(f'{relative} already exists: supersede or amend it, or pick another title')
    fields = [('description', quoted(description)), ('tags', _quoted_list(tags)), ('kind', quoted('decision')),
              ('decided', quoted(day)), ('decided_by', quoted(request.by)),
              ('written_in', quoted(request.session)),
              ('status', quoted('current' if reopen_when is None else 'deferred'))]
    fields += [('reopen_when', quoted(reopen_when))] if reopen_when is not None else []
    old = _old_note(root, *pointers[0]) if pointers else None
    fields += [(pointers[0][0], quoted(old.path))] if old else []
    fields += [('where', _quoted_list(where))] if where else []
    fields += [('source', quoted('hand')), ('checked', quoted(day))]
    text = '---\n' + ''.join(f'{key}: {value}\n' for key, value in fields) + '---\n' + body
    pending = {relative: note_from_text(relative, text)}
    edited = old.edited(pointers[0][0], relative, day) if old else b''
    if old:
        pending[old.path] = note_from_text(old.path, edited.decode('utf-8'))
    for note in pending.values():
        errors = note_errors(root, note, pending)
        if errors:
            raise DecideRefusal(f'not written: {errors[0]}')
    try:
        reserve_inside(root, path)  # the name is ours alone: another decide of this title today is refused
    except FileExistsError:
        raise DecideRefusal(f'{relative} already exists: supersede or amend it, or pick another title') from None
    except (OSError, UnsafePath) as error:
        raise DecideRefusal(f'{relative} not written ({error})') from None
    try:
        write_inside(root, path, text.encode('utf-8'))
    except (OSError, UnsafePath) as error:
        with contextlib.suppress(OSError):
            path.unlink()  # the empty reservation: nothing changed
        raise DecideRefusal(f'{relative} not written ({error})') from None
    if old:
        _write_old(root, old, edited, path, relative)
    written = [relative] + ([old.path] if old else [])
    try:
        write_inside(root, root / INDEX, render_index(load_notes(root)).encode('utf-8'))
    except (OSError, UnsafePath) as error:
        raise DecideFailed(f'wrote {" and ".join(written)}; {INDEX} not written ({error}): run knowledge.py '
                           'index') from None
    errors = [error for done in written for error in note_errors(root, read_note(root, done))]
    if errors:
        raise DecideFailed(f'wrote {relative}, but check fails on it (a decide bug): {errors[0]}')
    return path
