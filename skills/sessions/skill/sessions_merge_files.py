"""merge's file planner (j219, spec 2026-11-30 M5, M6): how a merge changes the agreement's Spaces, the routing lines
of rule files, and the mentions and prompts it leaves. Computes only, writes nothing: apply writes each FileChange
while its file still holds `before`. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import dataclasses
import os
import re
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from sessions_base import AGREEMENT, NOTEBOOK, PROJECT_PART, Refusal, SPACES_PART, _real
from sessions_agreement import _part_starts, parse_spaces, render_spaces, Space
from sessions_adopt import HANDOFFS
from sessions_spaces import _find_space, _space_member, find_repositories

SPACE_EMPTIED = 'space {space} would keep folders {folders} and no session: --space NAME or merge the spaces first'
MENTION = 'mention, left as is: {where}'
NOTEBOOK_PROMPT = 'coordinator: update these lines: {path} lines {lines}'
HANDOFF_PROMPT = 'handoff note of {name}: {path}'
UNNAMED = 'an unnamed session'  # a source with no name left (handoff prompt, history notes): never an id's start
SPACES_LOST = ('{path}: its ## Spaces section has lines a write would drop ({lines}): fix them by hand, then run it '
               'again.')
READ_ONLY = '{path} is read-only: make it writable, then run it again.'
UNREADABLE = '{path} cannot be read as UTF-8 text ({error}): fix it, then run it again.'
MIXED_ENDS = '{path} mixes CRLF and LF line ends: make them one kind, then run it again.'
DECISION_NOTES = Path('docs') / 'knowledge' / 'decisions'  # the knowledge skill's DECISIONS (knowledge_decide.py)
_FENCE = re.compile(r'^\s*(`{3,}|~{3,})')
_BEFORE, _AFTER = r'(?<![\w-])', r'(?![\w-])'  # a whole name: `-` counts as part of a word; works for C++, UI/UX
# suggest.md's core roles: common words in prose, so they route only as `<name> session(s)` and `-> <name>`.
CORE_ROLE_NAMES = frozenset({'coordinator', 'project manager', 'tests', 'security', 'backup'})


@dataclasses.dataclass(frozen=True)
class FileChange:
    """One file's whole text: `before` exactly as read (line ends, a BOM), `after` as the merge leaves it, in the
    file's own line ends."""
    path: Path
    repository: Path  # the scope root it belongs to: the board root or an inner repository
    before: str
    after: str


@dataclasses.dataclass(frozen=True)
class SourceNames:
    names: tuple[str, ...]  # every name the source goes by (title, registered name), the shown one first
    ids: tuple[str, ...]  # its conversation ids, current first


@dataclasses.dataclass
class FilePlan:
    changes: list[FileChange]
    mentions: list[str]
    prompts: list[str]
    refusals: list[str]
    emptied: list[str] = dataclasses.field(default_factory=list)  # spaces left with no session (spec M1 5)


def _distinct(names: Iterable[str]) -> list[str]:
    """Names trimmed, blanks and repeats (casefold) dropped, first kept."""
    kept: dict[str, str] = {}
    for name in names:
        if name.strip():
            kept.setdefault(name.strip().casefold(), name.strip())
    return list(kept.values())


def _spans(line: str, name: str) -> list[tuple[int, int]]:
    """Where `name` stands as a whole name, case-insensitive."""
    return [match.span() for match in re.finditer(_BEFORE + re.escape(name) + _AFTER, line, re.IGNORECASE)]


def _inside(span: tuple[int, int], covers: list[tuple[int, int]]) -> bool:
    return any(start <= span[0] and span[1] <= end for start, end in covers)


def _named(line: str, parties: list[str], new_name: str | None) -> list[str]:
    """The parties the line names, outside the new name's own stands (`sound` inside `sound design` is the new
    name)."""
    covers = _spans(line, new_name) if new_name else []
    return [party for party in parties if any(not _inside(span, covers) for span in _spans(line, party))]


def _routing_spans(line: str, name: str) -> set[tuple[int, int]]:
    """Where `name` stands in a routing form (spec M5, adjacency only): `<name> session(s)`, `session <name>`,
    `-> <name>` at the line end, `` `<name>` ``; a core-role name the first and third only. Each span is the name's
    alone."""
    named = '(?P<name>' + _BEFORE + re.escape(name) + _AFTER + ')'
    forms = [named + r'\s+sessions?' + _AFTER, r'->\s*' + named + r'[ \t]*$']
    if name.casefold() not in CORE_ROLE_NAMES:  # `session tests ...`, `` `tests` `` are prose
        forms += [_BEFORE + r'session\s+' + named, '`' + named + '`']
    return {match.span('name') for form in forms for match in re.finditer(form, line, re.IGNORECASE)}


def rewrite_line(line: str, parties: list[str], new_name: str) -> str | None:
    """The line with its one party's routing stands made `new_name`. None when it names no party or two or more,
    names its party in prose only, or holds the new name there already (a second pass changes nothing)."""
    named = _named(line, _distinct(parties), new_name)
    if len(named) != 1:
        return None
    covers = _spans(line, new_name)
    spans = sorted(span for span in _routing_spans(line, named[0]) if not _inside(span, covers))
    for start, end in reversed(spans):
        line = line[:start] + new_name + line[end:]
    return line if spans else None


def _lines(text: str, parties: list[str], new_name: str | None, first: int,
           rewrite: bool) -> tuple[str, list[int]]:
    """The text with its routing lines rewritten (when `rewrite`), and the numbers of the lines still naming a
    party: the mentions. Fenced code is never rewritten. `first`: the text's first line's number."""
    out: list[str] = []
    left: list[int] = []
    fence = ''
    for number, line in enumerate(text.split('\n'), first):  # LF text: callers pass `_lf`'s
        marker = _FENCE.match(line)
        code = bool(fence or marker)
        if fence and marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence):
            fence = ''
        elif not fence and marker:
            fence = marker[1]
        new = rewrite_line(line, parties, new_name) if rewrite and new_name and not code else None
        if new is not None:
            line = new
        if _named(line, parties, new_name):  # a rewritten line can still name a party in prose
            left.append(number)
        out.append(line)
    return '\n'.join(out), left


def _scope(project: Path) -> list[Path]:
    """The board root, then every repository at or under it (a workspace's inner ones), each folder once."""
    roots: list[Path] = []
    seen: set[str] = set()
    for root in [project, *find_repositories(project)[0]]:
        if _real(root) not in seen:
            seen.add(_real(root))
            roots.append(root)
    return roots


def _in_scope(project: Path) -> Iterator[tuple[Path, Path, bool]]:
    """Each file the merge reads, with its scope root and whether it may be rewritten: CLAUDE.md and
    `.claude/rules/**/*.md` may; decision notes are mentions only (spec R21)."""
    for root in _scope(project):
        rules = sorted(path for path in (root / '.claude' / 'rules').rglob('*.md') if path.is_file())
        for path in ([root / 'CLAUDE.md'] if (root / 'CLAUDE.md').is_file() else []) + rules:
            yield root, path, True
        for path in sorted(path for path in (root / DECISION_NOTES).rglob('*.md') if path.is_file()):
            yield root, path, False


def _read(path: Path) -> str:
    return path.read_bytes().decode('utf-8')  # exact: apply compares the file with this text before it writes


def _lf(text: str) -> str:
    """The text with CRLF ends made LF: what the section finder and the line forms read (both match `\\n` only)."""
    return text.replace('\r\n', '\n')


def _line_end(text: str) -> str | None:
    """The end every line break in `text` has, CRLF or LF (LF when it has none); None when it mixes them: a rewrite
    could not keep the file's own ends. A lone CR is no line break (the line forms split on `\\n` only): text,
    kept as is (T5-m7)."""
    crlf = text.count('\r\n')
    if crlf and text.count('\n') != crlf:
        return None
    return '\r\n' if crlf else '\n'


def _project_start(root: Path, path: Path, text: str) -> int:
    """Where the lines a merge may touch start: an agreement's `## This project` part (its other parts are CIDE's,
    its Spaces go by the Spaces path), or the whole file."""
    if path != root / AGREEMENT:
        return 0
    at = _part_starts(text).get(PROJECT_PART, -1)
    return at + 1 if at >= 0 else len(text)


def _shown(project: Path, path: Path, number: int) -> str:
    try:
        return f'{path.relative_to(project).as_posix()}:{number}'
    except ValueError:
        return f'{path.as_posix()}:{number}'


def scan_mentions(project: Path, names: list[str], new_name: str | None = None) -> list[str]:
    """Every line in the merge's scope still naming one of these names (merge --check: the old names left); a stand
    inside `new_name` is the new name, no leftover (`sound` in `sound design`)."""
    names = _distinct(names)
    found: list[str] = []
    for root, path, _ in _in_scope(project):
        try:
            text = _lf(_read(path))
        except (OSError, UnicodeError):
            continue
        start = _project_start(root, path, text)
        _, left = _lines(text[start:], names, new_name, text[:start].count('\n') + 1, rewrite=False)
        found += [MENTION.format(where=_shown(project, path, number)) for number in left]
    return found


def _receiver(spaces: list[Space], space: str | None, target: set[str], sources: list[SourceNames]) -> int | None:
    """The space the merged session goes into: `--space`, else the target's, else the first source's in one."""
    if space is not None:
        return _find_space(spaces, space)
    for keys in [target, *({name.casefold() for name in source.names} for source in sources)]:
        for index, item in enumerate(spaces):
            if any(member.casefold() in keys for member in item.sessions):
                return index
    return None


def _merged_spaces(spaces: list[Space], target_name: str, sources: list[SourceNames], new_name: str,
                   space: str | None, refusals: list[str], emptied: list[str]) -> list[Space]:
    """Sources out of every space; the new name in the receiving space where the target (or its first party) stood,
    its former names extended. A space left with no session is named in `emptied`; with folders it is refused unless
    `--space` was chosen. No space is removed."""
    new = new_name.casefold()
    source_keys = {name.casefold() for source in sources for name in source.names}
    target_keys = {target_name.casefold()} | ({new} if new not in source_keys else set())
    out = source_keys | target_keys | {new}
    receiving = _receiver(spaces, space, target_keys, sources)
    retired = [name for name in _distinct([target_name, *(name for source in sources for name in source.names)])
               if name.casefold() != new]
    merged: list[Space] = []
    for index, item in enumerate(spaces):
        kept = [member for member in item.sessions if member.casefold() not in out]
        if index == receiving:
            at = next((at for at, member in enumerate(item.sessions) if member.casefold() in out), len(kept))
            kept.insert(at, new_name)  # every member before `at` is kept: the same place in `kept`
            held = {name.casefold() for name in item.former}
            item = dataclasses.replace(item, former=item.former + tuple(
                name for name in retired if name.casefold() not in held))
        elif item.sessions and not kept:
            emptied.append(item.name)
            if space is None and item.folders:
                refusals.append(SPACE_EMPTIED.format(space=item.name, folders=', '.join(item.folders)))
        merged.append(dataclasses.replace(item, sessions=tuple(kept)))
    return merged


def _plan_spaces(text: str, path: Path, target_name: str, sources: list[SourceNames], new_name: str,
                 space: str | None, refusals: list[str], emptied: list[str]) -> str:
    """The agreement's text with its `## Spaces` section changed for the merge; the rest byte for byte as it was."""
    starts = _part_starts(text)
    at = starts.get(SPACES_PART, -1)
    if at < 0:
        if space is not None:
            refusals.append(_refusal(lambda: _find_space([], space)))
        return text
    end = min((other for other in starts.values() if other > at), default=len(text))
    region = text[at + 1:end]
    parsed = parse_spaces(region)
    if parsed.lost:
        refusals.append(SPACES_LOST.format(path=path.as_posix(), lines='; '.join(f'"{line}"' for line in parsed.lost)))
        return text
    try:
        spaces = _merged_spaces(list(parsed.spaces), target_name, sources, new_name, space, refusals, emptied)
    except Refusal as refusal:  # --space names no space
        refusals.append(str(refusal))
        return text
    if tuple(spaces) == parsed.spaces:
        return text
    return text[:at + 1] + render_spaces(spaces) + region[len(region.rstrip()):] + text[end:]


def _refusal(check: Callable[[], object]) -> str:
    """The refusal this check raises, as text; '' when it passes."""
    try:
        check()
    except Refusal as refusal:
        return str(refusal)
    return ''


def _notebook_prompt(project: Path, parties: list[str], new_name: str) -> list[str]:
    """The coordinator's notebook lines naming a party (spec M6): the coordinator updates them, the merge never."""
    try:
        text = _lf(_read(project / NOTEBOOK))
    except (OSError, UnicodeError):
        return []
    _, left = _lines(text, parties, new_name, 1, rewrite=False)
    return [NOTEBOOK_PROMPT.format(path=NOTEBOOK.as_posix(), lines=', '.join(map(str, left)))] if left else []


def _handoff_prompts(config: Path, sources: list[SourceNames]) -> list[str]:
    """Each source's handoff note, by any of its conversation ids (spec M6, M8): the fresh window reads them. A
    source with no name left (untitled: the id-start filter took it) reads UNNAMED (T5-m8)."""
    prompts = []
    for source in sources:
        name = next(iter(_distinct(source.names)), UNNAMED)
        for conversation in source.ids:
            path = config.joinpath(*HANDOFFS, conversation, 'handoff.md')
            if conversation.strip() and path.is_file():
                prompts.append(HANDOFF_PROMPT.format(name=name, path=path.as_posix()))
    return prompts


def plan_files(project: Path, config: Path, target_name: str, sources: list[SourceNames], new_name: str,
               space: str | None) -> FilePlan:
    """Every file change a merge into `target_name` under `new_name` makes, the mentions it leaves, the prompts it
    prints and the refusals that stop it (spec M5, M6). Reads only."""
    plan = FilePlan([], [], [], [])
    refused = _refusal(lambda: _space_member(new_name))
    if refused:
        plan.refusals.append(refused)
        return plan
    retiring = [target_name] if target_name.strip().casefold() != new_name.strip().casefold() else []
    parties = _distinct(retiring + [name for source in sources for name in source.names])
    agreement = project / AGREEMENT
    for root, path, may_rewrite in _in_scope(project):
        try:
            before = _read(path)
        except (OSError, UnicodeError) as error:
            if may_rewrite:
                plan.refusals.append(UNREADABLE.format(path=path.as_posix(), error=error))
            continue
        text = _lf(before)  # planned on LF ends, written back in the file's own (a CRLF file stays CRLF)
        start = _project_start(root, path, text)
        head = text[:start]
        if path == agreement:
            head = _plan_spaces(head, path, target_name, sources, new_name, space, plan.refusals, plan.emptied)
        body, left = _lines(text[start:], parties, new_name, text[:start].count('\n') + 1, may_rewrite)
        plan.mentions += [MENTION.format(where=_shown(project, path, number)) for number in left]
        after, end = head + body, _line_end(before)
        if after == text:
            continue
        if end is None:
            plan.refusals.append(MIXED_ENDS.format(path=path.as_posix()))
            continue
        if not os.access(path, os.W_OK):
            plan.refusals.append(READ_ONLY.format(path=path.as_posix()))
        plan.changes.append(FileChange(path, root, before, after.replace('\n', end)))
    if space is not None and not agreement.is_file():
        plan.refusals.append(_refusal(lambda: _find_space([], space)))
    plan.prompts += _notebook_prompt(project, parties, new_name) + _handoff_prompts(config, sources)
    return plan
