"""merge's file planner (j219, spec 2026-11-30 M5, M6): how a merge changes the agreement's Spaces, the routing lines
of rule files, and the mentions and prompts it leaves. Computes only, writes nothing: apply writes each FileChange
while its file still holds `before`. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import dataclasses
import os
import re
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from instruction_files import NAMES, instruction_files
from sessions_base import AGREEMENT, CORE_ROLE_NAMES, NOTEBOOK, PROJECT_PART, Refusal, SPACES_PART, _real
from sessions_agreement import _part_starts, parse_spaces, render_spaces, Space
from sessions_adopt import handoff_folders
from sessions_land_state import LandError, run_git
from sessions_own_folder import outside_problem
from sessions_spaces import _find_space, _space_member, find_repositories

SPACE_EMPTIED = 'space {space} would keep folders {folders} and no session: --space NAME or merge the spaces first'
SPACE_IS_THE_ROLES = ("{name} is a role's name and stays in space {space}: choose that space, or another name for the "
                      'merged chat')
ROLE_NAME_STAYS = "{name} stays, it is a role's name: {places}"
MENTION = 'mention, left as is: {where}'
PLAIN_USES = '{name}: {count} plain-word {uses} in {files} {file_word} left as is'  # j238 fix 3: one line per name
NOT_TRACKED = '{path}: not tracked, nothing to commit'  # j238 fix 2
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
# CORE_ROLE_NAMES (sessions_base): common words in prose, so they route only as `<name> session(s)` and `-> <name>`.
# j238 fix 3: forms in which a hit refers to the session (per-line mention); any other whole-word hit is a plain word
# (VFX = visual effects), counted per name. `{name}` = the name's group; case-insensitive. A core-role name: the
# first two only (as its routing forms).
SESSION_REFERENCES = (r'->\s*{name}', r'{name}\s+sessions?' + _AFTER, _BEFORE + r'session\s+{name}',
                      _BEFORE + r'from\s+{name}', _BEFORE + r'to\s+{name}', r"{name}['’]s" + _AFTER, '`{name}`',
                      r'^\s*(?:[-*+]|\d+[.)])\s+{name}\s*$',
                      _BEFORE + r'(?:ask|tell|ping|hand\s+(?:it\s+)?to)\s+{name}')  # j238 review M7
_BULLET = re.compile(r'^(?P<indent>[ \t]*)(?:[-*+]|\d+[.)])[ \t]+')
# A stand in a path or file name (j238 review M2): a separator or `.`+word on either side, or a backticked path.
_PATH_BEFORE, _PATH_AFTER = re.compile(r'(?:[/\\]|\w\.)$'), re.compile(r'^(?:[/\\]|\.\w)')
_CODE_PATH = re.compile(r'`[^`]*[/\\][^`]*`')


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
    kept: list[str] = dataclasses.field(default_factory=list)  # ROLE_NAME_STAYS, one line for each name


class _RoleNames:
    """The parties' names and the new one that are a building role's too, and every place where one stays that would
    have changed."""

    def __init__(self, names: Iterable[str]) -> None:
        self.names = frozenset(name.casefold() for name in names)
        self._places: dict[str, tuple[str, list[str]]] = {}  # casefold name -> as first met, its places

    def stays(self, name: str, place: str) -> None:
        self._places.setdefault(name.casefold(), (name, []))[1].append(place)

    def lines(self) -> list[str]:
        return [ROLE_NAME_STAYS.format(name=name, places=', '.join(places)) for name, places in self._places.values()]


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


def _replaced(line: str, spans: list[tuple[int, int]], new_name: str) -> str:
    for start, end in sorted(spans, reverse=True):
        line = line[:start] + new_name + line[end:]
    return line


def _rewritten(line: str, parties: list[str], new_name: str) -> tuple[str, str] | None:
    """`rewrite_line`'s result and the one party it renamed."""
    named = _named(line, _distinct(parties), new_name)
    if len(named) != 1:
        return None
    covers = _spans(line, new_name)
    spans = [span for span in _routing_spans(line, named[0]) if not _inside(span, covers)]
    return (_replaced(line, spans, new_name), named[0]) if spans else None


def rewrite_line(line: str, parties: list[str], new_name: str) -> str | None:
    """The line with its one party's routing stands made `new_name`. None when it names no party or two or more,
    names its party in prose only, or holds the new name there already (a second pass changes nothing)."""
    found = _rewritten(line, parties, new_name)
    return found[0] if found is not None else None


def _in_path(line: str, span: tuple[int, int]) -> bool:
    return (bool(_PATH_BEFORE.search(line[:span[0]]) or _PATH_AFTER.match(line[span[1]:]))
            or _inside(span, [match.span() for match in _CODE_PATH.finditer(line)]))


def _continued(line: str, party: str, parties: list[str], new_name: str) -> str | None:
    """A rewritten bullet's continuation line with every stand of its party made `new_name`, prose too (j238 fix 1);
    a core-role party its routing forms only (a common word). Paths and file names stay. None when nothing is
    renamed, or the line names another party: never half renamed silently."""
    named = _named(line, _distinct(parties), new_name)
    if [name.casefold() for name in named] != [party.casefold()]:
        return None
    stands = _routing_spans(line, party) if party.casefold() in CORE_ROLE_NAMES else _spans(line, party)
    covers = _spans(line, new_name)
    spans = [span for span in stands if not _inside(span, covers) and not _in_path(line, span)]
    return _replaced(line, spans, new_name) if spans else None


def _refers(line: str, party: str, new_name: str | None) -> bool:
    """Whether `party` stands in a SESSION_REFERENCES form, outside the new name's own stands."""
    named = '(?P<name>' + _BEFORE + re.escape(party) + _AFTER + ')'
    forms = SESSION_REFERENCES[:2] if party.casefold() in CORE_ROLE_NAMES else SESSION_REFERENCES
    covers = _spans(line, new_name) if new_name else []
    return any(not _inside(match.span('name'), covers) for form in forms
               for match in re.finditer(form.replace('{name}', named), line, re.IGNORECASE))


@dataclasses.dataclass
class _Scan:
    """One text's lines after `_lines`: the per-line mentions, and the plain-word lines (j238 fix 3) by name."""
    text: str
    mentions: list[int]
    plain: list[tuple[int, list[str]]]
    kept: list[tuple[int, str]] = dataclasses.field(default_factory=list)  # not rewritten: names a role (line, name)

    def numbers(self) -> list[int]:
        """Every line still naming a party."""
        return sorted([*self.mentions, *(number for number, _ in self.plain)])


def _continues(line: str, bullet: tuple[str, int] | None, code: bool) -> bool:
    """Whether `line` continues `bullet` (its party, its indent): indented deeper, before the next bullet, blank line
    or fence. A heading stands at the bullet's indent or less, so the indent ends it; `#123` deeper goes on (j238
    review M3)."""
    return (bullet is not None and not code and bool(line.strip()) and not _BULLET.match(line)
            and len(line) - len(line.lstrip(' \t')) > bullet[1])


def _lines(text: str, parties: list[str], new_name: str | None, first: int, rewrite: bool,
           role_names: frozenset[str] = frozenset()) -> _Scan:
    """The text with its routing lines rewritten (when `rewrite`), a rewritten bullet's continuation lines with it,
    and the lines still naming a party: a session reference, fenced code or a rewritten bullet's line -> a per-line
    mention; else a plain word. Fenced code is never rewritten. `first`: the text's first line's number.
    `role_names`: parties (casefold) whose lines stay, in `kept` instead."""
    scan = _Scan('', [], [])
    out: list[str] = []
    fence = ''
    bullet: tuple[str, int] | None = None  # the rewritten bullet being continued: its party, its indent
    for number, line in enumerate(text.split('\n'), first):  # LF text: callers pass `_lf`'s
        marker = _FENCE.match(line)
        code = bool(fence or marker)
        if fence and marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence):
            fence = ''
        elif not fence and marker:
            fence = marker[1]
        bullet = bullet if _continues(line, bullet, code) else None
        renamed = False
        if rewrite and new_name and not code:
            new = _continued(line, bullet[0], parties, new_name) if bullet is not None else None
            found = _rewritten(line, parties, new_name) if new is None else None
            if found is not None:
                new = found[0]
                head = _BULLET.match(line)
                bullet = (found[1], len(head['indent'])) if head and bullet is None else bullet
            renamed = new is not None
            party = found[1] if found is not None else bullet[0] if renamed and bullet is not None else ''
            if party.casefold() in role_names:
                scan.kept.append((number, party))
                out.append(line)
                continue
            line = new if new is not None else line
        named = _named(line, parties, new_name)  # a rewritten line can still name a party in prose
        if named and (code or renamed or bullet is not None or any(_refers(line, party, new_name) for party in named)):
            scan.mentions.append(number)
        elif named:
            scan.plain.append((number, named))
        out.append(line)
    scan.text = '\n'.join(out)
    return scan


def _plain_lines(found: list[tuple[str, list[str]]]) -> list[str]:
    """PLAIN_USES per name, in first-seen order, from (file shown, names) per plain-word line."""
    uses: dict[str, list[str]] = {}
    for shown, names in found:
        for name in names:
            uses.setdefault(name, []).append(shown)
    return [PLAIN_USES.format(name=name, count=len(where), uses='use' if len(where) == 1 else 'uses',
                              files=len(set(where)), file_word='file' if len(set(where)) == 1 else 'files')
            for name, where in uses.items()]


def _scope(project: Path) -> list[Path]:
    """The board root, then every repository at or under it (a workspace's inner ones), each folder once."""
    roots: list[Path] = []
    seen: set[str] = set()
    for root in [project, *find_repositories(project)[0]]:
        if _real(root) not in seen:
            seen.add(_real(root))
            roots.append(root)
    return roots


def _in_scope(project: Path, with_decisions: bool = True) -> Iterator[tuple[Path, Path, bool]]:
    """Each file the merge reads, with its scope root and whether it may be rewritten: each instruction file present
    (AGENTS.md, CLAUDE.md; a linked pair once) and `.claude/rules/**/*.md` may; an AGENTS.md beside a CLAUDE.md is a guide
    shared with other tools: mentions only, as decision notes are (spec R21), a file a link outside the project names,
    and an agreement that is a link."""
    for root in _scope(project):
        rules = sorted(path for path in (root / '.claude' / 'rules').rglob('*.md') if path.is_file())
        instructions = instruction_files(root)
        for path in instructions + rules:
            may_rewrite = path.name != NAMES[0] or len(instructions) == 1
            yield root, path, may_rewrite and outside_problem(project, path, path == root / AGREEMENT) is None
        if not with_decisions:
            continue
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
    """Where the lines a merge may touch start: an agreement's `## This project` part (its other parts are Sinter's,
    its Spaces go by the Spaces path), or the whole file."""
    if path != root / AGREEMENT:
        return 0
    at = _part_starts(text).get(PROJECT_PART, -1)
    return at + 1 if at >= 0 else len(text)


def _under(root: Path, path: Path) -> str:
    """`path` under `root`, else whole."""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _shown(project: Path, path: Path, number: int) -> str:
    return f'{_under(project, path)}:{number}'


def scan_mentions(project: Path, names: list[str], new_name: str | None = None,
                  with_decisions: bool = True) -> list[str]:
    """Every line in the merge's scope still naming one of these names (merge --check: the old names left); a stand
    inside `new_name` is the new name, no leftover (`sound` in `sound design`). `with_decisions`: decision notes too,
    history nobody edits."""
    names = _distinct(names)
    found: list[str] = []
    plain: list[tuple[str, list[str]]] = []
    for root, path, _ in _in_scope(project, with_decisions):
        try:
            text = _lf(_read(path))
        except (OSError, UnicodeError):
            continue
        start = _project_start(root, path, text)
        scan = _lines(text[start:], names, new_name, text[:start].count('\n') + 1, rewrite=False)
        found += [MENTION.format(where=_shown(project, path, number)) for number in scan.mentions]
        plain += [(path.as_posix(), named) for _, named in scan.plain]
    return found + _plain_lines(plain)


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
                   space: str | None, refusals: list[str], emptied: list[str], roles: _RoleNames) -> list[Space]:
    """Sources out of every space; the new name in the receiving space where the target (or its first party) stood,
    its former names extended. A space left with no session is named in `emptied`; with folders it is refused unless
    `--space` was chosen. No space is removed. An entry that is a role's name too never moves: under such a new name
    the merged session goes where that entry stands."""
    new = new_name.casefold()
    source_keys = {name.casefold() for source in sources for name in source.names}
    target_keys = {target_name.casefold()} | ({new} if new not in source_keys else set())
    out = (source_keys | target_keys | {new}) - roles.names
    receiving = _receiver(spaces, space, target_keys, sources)
    for index, item in enumerate(spaces):
        for member in item.sessions:
            if member.casefold() in roles.names and (member.casefold() != new or index != receiving):
                roles.stays(member, f'space {item.name}')
    standing = [index for index, item in enumerate(spaces) if new in roles.names
                and new in {member.casefold() for member in item.sessions}]
    if standing and receiving not in standing:
        receiving = standing[0]
        if space is not None:
            refusals.append(SPACE_IS_THE_ROLES.format(name=new_name, space=spaces[receiving].name))
    retired = [name for name in _distinct([target_name, *(name for source in sources for name in source.names)])
               if name.casefold() != new]
    merged: list[Space] = []
    for index, item in enumerate(spaces):
        kept = [member for member in item.sessions if member.casefold() not in out]
        if index == receiving:
            if index not in standing:
                at = next((at for at, member in enumerate(item.sessions) if member.casefold() in out), len(kept))
                kept.insert(at, new_name)  # every member before `at` is kept: the same place in `kept`
            held = {name.casefold() for name in item.former}
            added = [name for name in retired if name.casefold() not in held]
            for name in added:
                if name.casefold() in roles.names:
                    roles.stays(name, f'not a former name of space {item.name}')
            item = dataclasses.replace(item, former=item.former + tuple(
                name for name in added if name.casefold() not in roles.names))
        elif item.sessions and not kept:
            emptied.append(item.name)
            if space is None and item.folders:
                refusals.append(SPACE_EMPTIED.format(space=item.name, folders=', '.join(item.folders)))
        merged.append(dataclasses.replace(item, sessions=tuple(kept)))
    return merged


def _plan_spaces(text: str, path: Path, target_name: str, sources: list[SourceNames], new_name: str,
                 space: str | None, refusals: list[str], emptied: list[str], roles: _RoleNames) -> str:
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
        spaces = _merged_spaces(list(parsed.spaces), target_name, sources, new_name, space, refusals, emptied, roles)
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


def _notebook_prompt(project: Path, parties: list[str], new_name: str | None = None) -> list[str]:
    """The coordinator's notebook lines naming a party (spec M6): the coordinator updates them, no command does."""
    try:
        text = _lf(_read(project / NOTEBOOK))
    except (OSError, UnicodeError):
        return []
    left = _lines(text, parties, new_name, 1, rewrite=False).numbers()  # every line, plain words too
    return [NOTEBOOK_PROMPT.format(path=NOTEBOOK.as_posix(), lines=', '.join(map(str, left)))] if left else []


def _handoff_prompts(config: Path, sources: list[SourceNames]) -> list[str]:
    """Each source's handoff note, by any of its conversation ids (spec M6, M8): the fresh window reads them. A
    source with no name left (untitled: the id-start filter took it) reads UNNAMED (T5-m8)."""
    prompts = []
    for source in sources:
        name = next(iter(_distinct(source.names)), UNNAMED)
        for conversation in source.ids:
            paths = [folder / 'handoff.md' for folder in handoff_folders(config, conversation)]
            path = next((found for found in paths if found.is_file()), None) if conversation.strip() else None
            if path is not None:
                prompts.append(HANDOFF_PROMPT.format(name=name, path=path.as_posix()))
    return prompts


def plan_files(project: Path, config: Path, target_name: str, sources: list[SourceNames], new_name: str,
               space: str | None, role_names: Iterable[str] = ()) -> FilePlan:
    """Every file change a merge into `target_name` under `new_name` makes, the mentions it leaves, the prompts it
    prints and the refusals that stop it (spec M5, M6). `role_names`: the parties' names and the new one that are a
    building role's too: they mean the role there, so they stay. Reads only."""
    plan = FilePlan([], [], [], [])
    roles = _RoleNames(role_names)
    refused = _refusal(lambda: _space_member(new_name))
    if refused:
        plan.refusals.append(refused)
        return plan
    retiring = [target_name] if target_name.strip().casefold() != new_name.strip().casefold() else []
    parties = _distinct(retiring + [name for source in sources for name in source.names])
    agreement = project / AGREEMENT
    plain: list[tuple[str, list[str]]] = []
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
            head = _plan_spaces(head, path, target_name, sources, new_name, space, plan.refusals, plan.emptied, roles)
        scan = _lines(text[start:], parties, new_name, text[:start].count('\n') + 1, may_rewrite, roles.names)
        for number, name in scan.kept:
            roles.stays(name, _shown(project, path, number))
        plan.mentions += [MENTION.format(where=_shown(project, path, number)) for number in scan.mentions]
        plain += [(path.as_posix(), named) for _, named in scan.plain]
        after, end = head + scan.text, _line_end(before)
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
    plan.mentions += _plain_lines(plain)
    plan.kept += roles.lines()
    plan.prompts += _notebook_prompt(project, parties, new_name) + _handoff_prompts(config, sources)
    return plan


def not_tracked(changes: Iterable[FileChange]) -> list[FileChange]:
    """The changes git does not track, untracked or ignored: nothing to commit (j238 fix 2). Reads only: `git
    ls-files --error-unmatch` in each change's repository, exit 1 = not in the index. No git, not a repository or
    any other answer: counted tracked, the commit advice as before."""
    found = []
    for change in changes:
        try:
            ran = run_git(change.repository, '--literal-pathspecs', 'ls-files', '--error-unmatch', '--',
                          _under(change.repository, change.path))
        except LandError:
            continue
        if ran.returncode == 1:
            found.append(change)
    return found


def not_tracked_lines(root: Path, untracked: Iterable[FileChange]) -> list[str]:
    """NOT_TRACKED per change of `not_tracked`'s, its path under the board `root`."""
    return [NOT_TRACKED.format(path=_under(root, change.path)) for change in untracked]
