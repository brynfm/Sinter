"""`testing.py findings`: every review finding ends fixed (an existing commit) or ruled (ruling/accept/reject/defer +
an existing commit or path). Line-based heuristic over markdown; never a false close: what it cannot read fails.
- Ids: one to three capitals, optional `-`, digits (`I1`, `I-1` = `I1`, `F9`), a lowercase `m` (`RR-m1`), a capital
  and lowercase letter (`M-a`, literal); ranges `M2-M6`, `T9-M1..M6`; a task prefix `T2-M1`, `T3B-M1`.
- Review files give ids: a line or heading opening with an id run (`I1.`, `- M1 (Minor)`, `### I1`, `| T2-M1 |`, `1. I1`,
  `- I1/I2:`; after quote, emphasis, code or bracket: `*I1*`, `> I1.`), or a numbered item (`1.`) under a
  Critical/Important/Minor heading. Unread (not closed): a finding line with no id (`- Minor: ...`, `### Important:
  ...`), opening with an id-shaped token no id rule reads (`I-1a`), or an item line (bullet, table, numbered, bold)
  with an id in its first NEAR_START chars yet none read (`- Finding I1: bug`).
  `## Important: findings below` reads as unread too: fails safe, reword the heading.
- A review giving no id is clean only by a line of its own `Findings: none` (any case, bold, full stop; no code fence):
  prose is never read for it. Not UTF-8 or UTF-16 text, or an empty review: exit 2.
- A review's tag = last `T2`-shaped token of its file name (`review-t2.md`). A ledger's `T2 M1` (any non-C/I/M/N id,
  spaces, a C/I/M/N id; `T3 M1, M2` keeps it) or `T2-M1` closes M1 only of the review tagged T2; an id two reviews
  share closes only so (an unprefixed claim, or two reviews with one tag = AMBIGUOUS).
- Ledger files give fates: per run of ids (`I1, I2, M2-M6`, `T2-M1/M2` expand) the word right after it (fixed /
  ruling, accepted, rejected, deferred, no action); the line's first run only, else the last such word before it with
  only labels, shas, paths or punctuation between, never a `;` (`Fixes A: <sha> (I1)`); `not fixed`, `to fix`,
  `unfixed` never fix. A line opening with ids (`- M1, M2: FIXED`): only
  those claim; ids in its prose (`M1 scope = writers`) never do. Commits = 7-40 hex chars that resolve; one that does
  not and looks like a sha (7-12 or 40, digit and letter) -> MISSING, else a word. Paths = names with a known
  extension, a trailing `/` or a drive; resolved from the ledger's folder, its repo root, the working repo, else as a
  tracked file's path end (a bare name: any folder). A path with a folder on a line with no existing commit that
  resolves nowhere -> MISSING; a bare name is a word.
Limits: refs are per line (every claim on a line shares them; the shown ref is the first)."""
from __future__ import annotations

import argparse
import codecs
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from testing_refs import DRIVE, paths_in

EN_DASH = chr(0x2013)
RANGE_DASH = r'(?:\.\.|-|' + EN_DASH + ')'
# A zero is no finding number (`M0` heads a milestone). Prefix (`T2-`, `RR-`) never an id itself: `M2-M6`, `F1-F3` are ranges. `I-1` = `I1`; `M-a` is literal.
ID = re.compile(
    r'(?<![\w-])(?:'
    r'(?P<prefix>(?:(?![CIMN]\d)(?!(?P<range_letters>[A-Z]{1,3})\d+' + RANGE_DASH + r'(?P=range_letters)-?\d)'
    r'[A-Z]{1,3}(?:\d+[A-Z]?)?-)?)'
    r'(?P<letters>[A-Z]{1,3}|m)(?P<dash>-?)(?P<first>(?!0+(?!\d))\d+)'
    r'(?:' + RANGE_DASH + r'(?P=prefix)?(?P=letters)?(?P=dash)?(?P<last>\d+))?'
    r'|(?P<lettered>[A-Z]{1,3}-[a-z])'
    r')(?![\w-])')
# Opens a line yet no ID reads it (`I-1a`, `I_1`, `M-ab`, `M-A`, `Minor-1`, `#I2`): unread
ID_SHAPED = re.compile(r'#?[A-Z]{1,3}(?:[-_.]?(?!0+(?!\d))\d|-[A-Za-z\d])|(?i:critical|important|minor)-\d')
RANGE_MAX = 50  # a wider range is a typo: its first id only
SEVERITY = {'critical': 'C', 'important': 'I', 'minor': 'M'}
SEVERITY_LETTERS = frozenset('CIMN')
HEADING = re.compile(r'^\s{0,3}#{1,6}\s+(.*)$')
LEAD = re.compile(r'^\s*(?:>\s*)*(?:[-*+]\s+|\|\s*)?[*_`\[(]*')  # quote, bullet or table cell, then emphasis, code, bracket
DETAIL = re.compile(r'^\s+[-*+]\s+[*_`]*(?:test|fix)[*_`]*\s*:', re.IGNORECASE)  # sub-bullet of a finding
NEAR_START = 30  # an item line holding an id this early yet reading none is unread (`- Finding I1: bug`)
ITEM = re.compile(r'^\s*(?:>\s*)*(?:[-*+]\s|\||\d+[.)]\s|\*\*)')  # bullet, table, numbered, bold: never wrapped prose
LABEL = re.compile(r"[A-Z0-9][A-Za-z0-9]{0,2}")  # `Fixes A: <sha> (I1)`: a word allowed between fate word and ids
NUMBERED = re.compile(r'^\s{0,3}(\d+)[.)]\s+')
DASH = '[' + EN_DASH + chr(0x2014) + ']'
UNNAMED = re.compile(r'^\s*(?:[-*+]\s+)?(?:\*\*)?(?:critical|important|minor)\b(?:\*\*)?(?:\s*[:(]|\s+-+\s|\s*' +
                     DASH + ')', re.IGNORECASE)
SAYS_NONE = re.compile(r'(?::|\s-+|' + DASH + r')\s*none\b', re.IGNORECASE)
UNNAMED_HEADING = re.compile(r'^(?:\*\*)?(?:critical|important|minor)\b(?:\*\*)?\s*[:' + EN_DASH + chr(0x2014) +
                             r'-]\s*(?!none\b)[^\d\s]', re.IGNORECASE)  # `### Important: X breaks`; not `: 2`
NO_FINDINGS = re.compile(r' {0,3}findings: *none\.?\s*', re.IGNORECASE)  # matched with bold marks taken out
FENCE = re.compile(r'\s*(`{3,}(?!.*`)|~{3,})(.*)')
TAG = re.compile(r'[A-Za-z]{1,3}\d+[A-Za-z]?')
TASK_RECORD = re.compile(r'T\d+(?:-T?\d+)?\s+[`(]?([0-9a-f]{7,40})\b')  # `- T9 <commit>: ...`: a plan task, no finding
RULED = re.compile(r"\b(?:rul(?:ed|ing)|accept(?:ed|s)?|reject(?:ed|s)?|defer(?:red|s)?|no[ -](?:action|change)|"
                   r"won'?t fix)\b", re.IGNORECASE)
FIXED = re.compile(r'\bfix(?:ed|es)?\b', re.IGNORECASE)
FATE_WORD = re.compile(f'{FIXED.pattern}|{RULED.pattern}', re.IGNORECASE)
NEGATED = re.compile(r'\b(?:not|un)\s*$', re.IGNORECASE)  # `not fixed`: searched up to the fate word
NEGATIONS = frozenset({'not', 'unfixed', 'to', 'still', 'needs', 'pending', 'unruled'})
GROUP_GAP = re.compile(r'(?:[\s,/+&]|\band\b)*')
AFTER = re.compile(r"[\s:" + EN_DASH + chr(0x2014) + r"-]*([A-Za-z']+)(?:\s+([A-Za-z']+))?")
COMMIT = re.compile(r'(?<![\w/-])([0-9a-f]{7,40})(?![\w/-])')
SHA_LENGTHS = (*range(7, 13), 40)  # unresolved, only these look like a sha; an agent id (17) is neither


@dataclass(frozen=True)
class Ref:
    """An id a ledger names: `T2-M1` and `T2 M1` -> prefix 'T2', base 'M1'."""
    full: str
    prefix: str
    base: str


@dataclass(frozen=True)
class ReviewIds:
    ids: list[str]
    unread: list[tuple[int, str]]  # (line number, text) of finding lines with no id


class Unreadable(Exception):
    pass


@dataclass
class Fate:
    """One ledger line's claim about a finding."""
    where: str
    kind: str  # 'fixed' | 'ruled'
    commits: list[str]
    paths: list[str]
    missing: list[str]


@dataclass
class Verdict:
    finding: str
    state: str  # 'fixed' | 'ruled' | 'OPEN' | 'NO PROOF' | 'MISSING' | 'AMBIGUOUS'
    detail: str
    fates: list[Fate] = field(default_factory=list)

    @property
    def closed(self) -> bool:
        return self.state in ('fixed', 'ruled')


def _testing() -> Any:
    import testing  # noqa: PLC0415 - testing.py registers itself under this name: no second copy, no import cycle
    return testing


def _expand(match: re.Match) -> list[Ref]:
    if match.group('lettered'):
        return [Ref(match.group('lettered'), '', match.group('lettered'))]
    prefix, letters = match.group('prefix'), match.group('letters')
    first, last = int(match.group('first')), match.group('last')
    end = int(last) if last is not None else first
    if end < first or end - first > RANGE_MAX:
        end = first
    return [Ref(f'{prefix}{letters}{number}', prefix[:-1], f'{letters}{number}') for number in range(first, end + 1)]


def _prefixed(ref: Ref, prefix: str) -> Ref:
    return Ref(f'{prefix}-{ref.base}', prefix, ref.base)


def _bare(match: re.Match) -> bool:
    return not match.group('lettered') and not match.group('prefix')


def _task_prefix(match: re.Match, following: re.Match | None, text: str) -> bool:
    """`T3 M1`: a single non-C/I/M/N id, spaces, then a C/I/M/N id = task prefix + id."""
    return (following is not None and _bare(match) and match.group('last') is None
            and match.group('letters') not in SEVERITY_LETTERS and _bare(following)
            and following.group('letters').upper() in SEVERITY_LETTERS
            and re.fullmatch(r'[ \t]+', text[match.end():following.start()]) is not None)


def refs_in(text: str) -> list[Ref]:
    """Every id the text names, ranges expanded. `T2-M1/M2`: M2 is T2-M2; `T3 M1, M2`: T3-M1, T3-M2."""
    found: list[Ref] = []
    matches = list(ID.finditer(text))
    carry, last_end, spaced = '', -1, False  # spaced: a `T3 M1` prefix, kept across the run's commas
    for index, match in enumerate(matches):
        following = matches[index + 1] if index + 1 < len(matches) else None
        if _task_prefix(match, following, text):
            carry, spaced, last_end = match.group(0), True, match.end()
            continue
        refs = _expand(match)
        gap = text[last_end:match.start()]
        if match.group('prefix'):
            carry, spaced = match.group('prefix')[:-1], False
        elif carry and (gap == '/' or (spaced and GROUP_GAP.fullmatch(gap))):
            refs = [_prefixed(ref, carry) for ref in refs]
        else:
            carry, spaced = '', False
        last_end = match.end()
        found.extend(ref for ref in refs if ref not in found)
    return found


def ids_in(text: str) -> list[str]:
    """Every id the text names, ranges expanded, first-seen order."""
    return [ref.full for ref in refs_in(text)]


def _opening(line: str) -> tuple[list[str], str]:
    """(every id of the run a line opens with after its lead (`- I1/I2:`, `*I1*`), else none; the rest after the lead)."""
    rest = line[LEAD.match(line).end():]  # type: ignore[union-attr]  # LEAD matches every string
    plain = rest.replace('_', ' ')  # `_I1_` emphasis: an underscore is never part of an id
    groups = _id_groups(plain)
    if not groups or groups[0][0] != 0:
        return [], rest
    return [ref.full for ref in refs_in(plain[:groups[0][1]])], rest


def review_ids(text: str) -> ReviewIds:
    ids: list[str] = []
    unread: list[tuple[int, str]] = []
    letter = None
    finding_indent: int | None = None  # indent of the last line that named ids: a `Test:`/`Fix:` bullet deeper is its detail
    for number, line in enumerate(text.splitlines(), 1):
        indent = len(line) - len(line.lstrip())
        if finding_indent is not None and indent > finding_indent and DETAIL.match(line):
            continue
        heading = HEADING.match(line)
        finding_indent = None
        if heading:
            named, rest = _opening(heading.group(1))
            if not named:
                words = {SEVERITY[word] for word in re.findall(r'critical|important|minor', heading.group(1).lower())}
                letter = words.pop() if len(words) == 1 else None
                if UNNAMED_HEADING.match(heading.group(1)) or ID_SHAPED.match(rest):
                    unread.append((number, line.strip()))
            ids.extend(item for item in named if item not in ids)
            continue
        named, rest = _opening(line)
        numbered = NUMBERED.match(line)
        if not named and numbered:
            if letter:
                named = [f'{letter}{numbered.group(1)}']
            else:
                named, rest = _opening(line[numbered.end():])
        if named:
            ids.extend(item for item in named if item not in ids)
            finding_indent = indent
        elif ((UNNAMED.match(line) and not SAYS_NONE.search(line))
              or ID_SHAPED.match(rest) or (ITEM.match(line) and ID.search(line[:NEAR_START]))):
            unread.append((number, line.strip()))
    return ReviewIds(ids, unread)


def says_none(text: str) -> bool:
    """A line `Findings: none` outside code fences (a fence ends at its own mark, at least as long)."""
    fence = ''
    for line in text.splitlines():
        mark = FENCE.match(line)
        if fence:
            if mark and mark[1].startswith(fence) and not mark[2].strip():
                fence = ''
        elif mark:
            fence = mark[1]
        elif NO_FINDINGS.fullmatch(line.replace('**', '')):
            return True
    return False


def read_text(path: Path) -> str:
    """By its byte-order mark, else UTF-8. A NUL = UTF-16 without a mark, or no text at all."""
    raw = path.read_bytes()
    wide = raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    try:
        text = raw.decode('utf-16' if wide else 'utf-8-sig')
    except UnicodeDecodeError as err:
        raise Unreadable(f'{path}: not UTF-8 or UTF-16 text ({err.reason} at byte {err.start})') from None
    if '\0' in text:
        raise Unreadable(f'{path}: not UTF-8 or UTF-16 text (it holds NUL characters)')
    return text


def review_tag(path: Path) -> str | None:
    """`review-t2.md` -> 'T2': the last letters-then-digits token of the file name."""
    tokens = [token for token in re.split(r'[^A-Za-z0-9]+', path.stem) if TAG.fullmatch(token)]
    return tokens[-1].upper() if tokens else None


class Resolver:
    """Commit and path existence, against every repo the inputs sit in (cached)."""

    def __init__(self, repos: list[Path], folders: list[Path]):
        self.repos = repos
        self.folders = folders
        self._commits: dict[str, bool] = {}
        self._tracked: list[str] | None = None

    def commit(self, sha: str) -> bool:
        if sha not in self._commits:
            git = _testing()._git
            self._commits[sha] = any(git(repo, 'cat-file', '-e', f'{sha}^{{commit}}') is not None for repo in self.repos)
        return self._commits[sha]

    def tracked(self) -> list[str]:
        if self._tracked is None:
            testing = _testing()
            self._tracked = [path for repo in self.repos
                             for path in testing._nul_split(testing._git(repo, 'ls-files', '-z') or '')]
        return self._tracked

    def path(self, token: str) -> bool:
        if DRIVE.match(token) or token.startswith('/'):
            return Path(token).exists()
        relative = token[2:] if token.startswith('./') else token
        if any((base / relative).exists() for base in (*self.folders, *self.repos)):
            return True
        if relative.endswith('/'):  # a folder: some tracked file sits in a folder of that path end
            return any(('/' + path).find('/' + relative) >= 0 for path in self.tracked())
        bare = '/' not in relative  # a name alone may match any folder; a token with a folder must match its path end
        return any(path == relative or path.endswith('/' + relative) or (bare and path.rsplit('/', 1)[-1] == relative)
                   for path in self.tracked())


def commits_in(text: str) -> list[str]:
    """Every hex token a commit could be (7-40 chars, digits-only and letters-only included)."""
    return COMMIT.findall(text)


def _looks_like_sha(token: str) -> bool:
    return len(token) in SHA_LENGTHS and bool(re.search(r'\d', token)) and bool(re.search(r'[a-f]', token))


def ledger_fates(text: str, where: str, resolver: Resolver) -> tuple[list[tuple[Ref, Fate]], list[Ref]]:
    """(each (ref, fate) claim in line order, the refs that open a ledger line: findings maybe with no review entry)."""
    claims_all: list[tuple[Ref, Fate]] = []
    opening: list[Ref] = []
    for number, line in enumerate(text.splitlines(), 1):
        lead_end = LEAD.match(line).end()  # type: ignore[union-attr]  # LEAD matches every string
        groups = _id_groups(line)
        headed = bool(groups) and groups[0][0] == lead_end
        task = TASK_RECORD.match(line, lead_end)
        if headed and not (task and resolver.commit(task.group(1))):
            first = refs_in(line[groups[0][0]:groups[0][1]])[:1]
            opening.extend(ref for ref in first if ref not in opening)
        claims = []
        # A line opening with ids: only they claim. Else a run claims by the word right after it; only the first run
        # by a fate word before it, and only across labels, shas, paths and punctuation (`Fixes A: <sha> (I1)`).
        for index, (start, end) in enumerate(groups[:1] if headed else groups):
            after = AFTER.match(line, end)
            kind = _fate_after(*after.groups()) if after else None
            kind = _fate_before(line[:start]) if kind is None and index == 0 else kind
            if kind in ('fixed', 'ruled'):
                claims.append((refs_in(line[start:end]), kind))
        if not claims:
            continue
        commits = commits_in(line)
        existing = [sha for sha in commits if resolver.commit(sha)]
        missing = [sha for sha in commits if sha not in existing and _looks_like_sha(sha)]
        named_paths = paths_in(line)
        paths = [path for path in named_paths if resolver.path(path)]
        if not existing:  # beside an existing commit an unresolved path is a word (a runtime file, another repo)
            # A bare name found nowhere (`live.json`) is a word; one with a folder must exist.
            missing += [path for path in named_paths if path not in paths and ('/' in path or DRIVE.match(path))]
        for refs, kind in claims:
            fate = Fate(f'{where}:{number}', kind, existing, paths, missing)
            claims_all.extend((ref, fate) for ref in refs)
    return claims_all, opening


def _id_groups(line: str) -> list[list[int]]:
    """[start, end] of each run of ids (`I1, I2, M2-M6`, `T2-M1/M2`, `T2 M1`)."""
    groups: list[list[int]] = []
    for match in ID.finditer(line):
        if groups and GROUP_GAP.fullmatch(line, groups[-1][1], match.start()):
            groups[-1][1] = match.end()
        else:
            groups.append([match.start(), match.end()])
    return groups


def _fate_after(first: str, second: str | None) -> str | None:
    """The fate the word right after the ids gives: 'fixed', 'ruled', 'none' (negated), None (no fate word)."""
    word = first.lower()
    if word == 'no':
        return 'ruled' if (second or '').lower() in ('action', 'change') else 'none'
    if word in NEGATIONS:
        return 'none'
    return 'fixed' if FIXED.fullmatch(word) else 'ruled' if RULED.fullmatch(word) else None


def _fate_before(head: str) -> str | None:
    """The last fate word before the ids (`Fixes A: <sha> (I1)`, `Ruling: T2-M4 ...`), unless negated or prose
    (a `;` or any word but a label, sha or path) stands between them."""
    last = None
    for last in FATE_WORD.finditer(head):
        pass
    if last is None or NEGATED.search(head, 0, last.start()):
        return None
    between = head[last.end():]
    if ';' in between:
        return None
    for token in (*paths_in(between), *commits_in(between)):
        between = between.replace(token, ' ')
    if any(not LABEL.fullmatch(word) for word in re.findall(r"[A-Za-z0-9']+", between)):
        return None
    return 'fixed' if FIXED.fullmatch(last.group(0)) else 'ruled'


def verdict(finding: str, fates: list[Fate]) -> Verdict:
    if not fates:
        return Verdict(finding, 'OPEN', 'no ledger line fixes or rules it')
    broken = [fate for fate in fates if fate.missing]
    if broken:
        return Verdict(finding, 'MISSING', '; '.join(f'{fate.kind} names {", ".join(fate.missing)} ({fate.where})'
                                                     for fate in broken), fates)
    proven = [fate for fate in fates if fate.commits or (fate.kind == 'ruled' and fate.paths)]
    if not proven:
        last = fates[-1]
        need = 'no commit' if last.kind == 'fixed' else 'no commit or path'
        return Verdict(finding, 'NO PROOF', f'{last.kind}, names {need} ({last.where})', fates)
    fate = proven[-1]  # a later line supersedes
    return Verdict(finding, fate.kind, f'{(fate.commits or fate.paths)[0]}  ({fate.where})', fates)


def _repos(files: Iterable[Path]) -> list[Path]:
    testing = _testing()
    repos: list[Path] = []
    for start in (*files, Path.cwd()):
        root = testing.repo_root(start if start.is_dir() else start.parent)
        if root is not None and root not in repos:
            repos.append(root)
    return repos


def _claims_on(finding: str, tag: str | None, owners: list[str | None],
               claims: list[tuple[Ref, Fate]]) -> tuple[list[Fate], list[Fate]]:
    """(fates closing one review's finding, claims that cannot tell its review: AMBIGUOUS). A prefixed claim closes
    only the review of that tag (when no other review holding the id has it) or a literal `T2-M1`; an unprefixed one
    only an id one review holds."""
    fates: list[Fate] = []
    ambiguous: list[Fate] = []
    for ref, fate in claims:
        if ref.prefix:
            if tag is not None and ref.prefix.upper() == tag and ref.base == finding:
                (ambiguous if owners.count(tag) > 1 else fates).append(fate)
            elif ref.full == finding:
                fates.append(fate)
        elif ref.full == finding:
            (ambiguous if len(owners) > 1 else fates).append(fate)
    return fates, ambiguous


def check(reviews: list[Path], ledgers: list[Path]) -> tuple[list[Verdict], list[tuple[str, int, str]], list[str]]:
    """(one verdict per finding, unread review lines as (file, line, text), reviews with neither id nor clean line)."""
    resolver = Resolver(_repos([*reviews, *ledgers]), sorted({path.parent for path in ledgers}))
    read: list[tuple[Path, str | None, list[str]]] = []
    unread: list[tuple[str, int, str]] = []
    silent: list[str] = []
    for path in dict.fromkeys(path.resolve() for path in reviews):  # one file named twice is read once
        text = read_text(path)
        if not text.strip():
            raise Unreadable(f'{path}: the review is empty')
        found = review_ids(text)
        if not found.ids and not says_none(text):
            silent.append(path.name)
        read.append((path, review_tag(path), found.ids))
        unread.extend((path.name, number, text) for number, text in found.unread)
    claims: list[tuple[Ref, Fate]] = []
    opening: list[Ref] = []
    for path in ledgers:
        found_claims, found_opening = ledger_fates(read_text(path), path.name, resolver)
        claims.extend(found_claims)
        opening.extend(ref for ref in found_opening if ref not in opening)
    owners: dict[str, list[str | None]] = {}
    for _, tag, ids in read:
        for item in ids:
            owners.setdefault(item, []).append(tag)
    verdicts: list[Verdict] = []
    for path, tag, ids in read:
        for item in ids:
            shared, tag_shared = len(owners[item]) > 1, tag is not None and owners[item].count(tag) > 1
            fates, ambiguous = _claims_on(item, tag, owners[item], claims)
            label = item if not shared else f'{tag} {item}' if tag and not tag_shared else f'{path.name}:{item}'
            if ambiguous:
                where = ', '.join(fate.where for fate in ambiguous)
                fix = (f'give each review its own tag (file name token like review-t2.md)' if tag_shared else
                       f"prefix the ledger id with its review's tag (T2 {item}; tag = file name token like "
                       f'review-t2.md)')
                verdicts.append(Verdict(label, 'AMBIGUOUS', f'{item} is in {len(owners[item])} reviews; {fix} '
                                        f'({where})', fates))
            else:
                verdicts.append(verdict(label, fates))
    placed = {(tag, item) for _, tag, ids in read for item in ids}
    for ref in opening:  # a ledger id with no review entry is a finding of its own
        if (ref.prefix.upper() or None, ref.base) in placed or any(ref.full == item for _, item in placed):
            continue
        if any(verdict_.finding == ref.full for verdict_ in verdicts):
            continue
        verdicts.append(verdict(ref.full, [fate for claim, fate in claims if claim.full == ref.full]))
    return verdicts, unread, silent


def add_parser(commands: Any) -> None:
    findings = commands.add_parser('findings', help='each review finding fixed (commit) or ruled (commit or path); '
                                   'exit 1 when any is OPEN, AMBIGUOUS, unread or proves nothing, '
                                   'or a review has no finding id and no line `Findings: none`; 2: cannot read a file')
    findings.add_argument('--review', nargs='*', action='extend', default=[], metavar='R',
                          help='review files: the finding ids (repeat or list)')
    findings.add_argument('--ledger', nargs='+', action='extend', required=True, metavar='L',
                          help='ledger files: each finding\'s fate (repeat or list)')


def command(args: argparse.Namespace) -> int:
    reviews, ledgers = [Path(path) for path in args.review], [Path(path) for path in args.ledger]
    absent = [str(path) for path in (*reviews, *ledgers) if not path.is_file()]
    if absent:
        print(f'findings: no such file: {", ".join(absent)}', file=sys.stderr)
        return 2
    try:
        verdicts, unread, silent = check(reviews, ledgers)
    except (Unreadable, OSError) as err:
        print(f'findings: cannot read {err}', file=sys.stderr)
        return 2
    if reviews and not verdicts and not unread and not silent:
        print('findings: no findings in the review(s): nothing to close')  # every review has the clean line
        return 0
    if not reviews and not verdicts:
        print('findings: no finding ids found (a finding needs an id such as I1, M2, F9, RR-m1)', file=sys.stderr)
        return 2
    for item in verdicts:
        print(f'{item.finding}  {item.state} {item.detail}' if item.closed else f'{item.finding}  {item.state}: {item.detail}')
    for name, number, text in unread:
        print(f'unread (no id, not checked): {name}:{number} {text[:120]}')
    if unread:
        print(f'findings: {len(unread)} review lines name no id: give these an id (I1, M2) and a ledger line each, '
              'or reword the heading above text that is no finding')
    for name in silent:
        print(f'not checked: {name} names no finding id: give each finding an id (I1, M2), or, when there is none, '
              'write the line `Findings: none`')
    still = [item for item in verdicts if not item.closed]
    print(f'findings: {len(verdicts) - len(still)} of {len(verdicts)} closed' +
          (f'; {len(still)} not: ' + ', '.join(item.finding for item in still) if still else '') +
          (f'; {len(unread)} unread' if unread else '') +
          (f'; {len(silent)} review(s) not checked' if silent else ''))
    return 1 if still or unread or silent else 0
