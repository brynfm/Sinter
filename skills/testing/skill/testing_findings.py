"""`testing.py findings`: every review finding ends fixed (an existing commit) or ruled (ruling/accept/reject/defer +
an existing commit or path). Line-based heuristic over markdown:
- Review files give ids: a line or heading opening with an id (`I1.`, `- M1 (Minor)`, `### I1`, `| T2-M1 |`), or a
  numbered item (`1.`) under a Critical/Important/Minor heading. A finding line with no id (`- Minor: ...`) is unread.
- Ledger files give fates: per run of ids (`I1, I2, M2-M6`, `T9-M1..M6`, `T2-M1/M2` expand) the word right after
  it (fixed / ruling, accepted, rejected, deferred, no action), else the last such word before it (`Fixes A: <sha>
  (I1)`, `Ruling: ...`); `not fixed`, `to fix`, `unfixed` never fix. Commits = 7-12 or 40 hex chars (digit and
  letter). Paths = names with a known extension, a trailing `/` or a drive; resolved from the ledger's folder, its
  repo root, the working repo, else as a tracked file's path end (a bare name: any folder). A named commit, or a
  path with a folder on a line with no existing commit, that resolves nowhere -> MISSING; a bare name is a word.
- A review line naming a severity but no id is unread: it counts as not closed.
Limits: refs are per line (every claim on a line shares them; the shown ref is the first); ids are not scoped (a
ledger reusing I1 for two reviews mixes them); a review's `M1` never matches a ledger's `T2-M1`."""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from testing_refs import DRIVE, paths_in

EN_DASH = chr(0x2013)
# Prefix (`T2-`, `RR-`) never an id itself: `M2-M6` is a range. En dash ranges too.
ID = re.compile(r'(?<![\w-])((?:(?![CIMN]\d)[A-Z]{1,3}\d*-)?)([CIMNm])(\d+)(?:(?:\.\.|-|' + EN_DASH +
                r')\1?\2?(\d+))?(?![\w-])')
RANGE_MAX = 50  # a wider range is a typo: its first id only
SEVERITY = {'critical': 'C', 'important': 'I', 'minor': 'M'}
HEADING = re.compile(r'^\s{0,3}#{1,6}\s+(.*)$')
LEAD = re.compile(r'^\s*(?:[-*+]\s+|\|\s*)?(?:\*\*)?')  # bullet or table cell, then bold
NUMBERED = re.compile(r'^\s{0,3}(\d+)[.)]\s')
UNNAMED = re.compile(r'^\s*(?:[-*+]\s+)?(?:\*\*)?(?:critical|important|minor)\b(?:\*\*)?\s*[:(]', re.IGNORECASE)
RULED = re.compile(r"\b(?:rul(?:ed|ing)|accept(?:ed|s)?|reject(?:ed|s)?|defer(?:red|s)?|no[ -](?:action|change)|"
                   r"won'?t fix)\b", re.IGNORECASE)
FIXED = re.compile(r'\bfix(?:ed|es)?\b', re.IGNORECASE)
FATE_WORD = re.compile(f'{FIXED.pattern}|{RULED.pattern}', re.IGNORECASE)
NEGATED = re.compile(r'\b(?:not|un)\s*$', re.IGNORECASE)  # `not fixed`: searched up to the fate word
NEGATIONS = frozenset({'not', 'unfixed', 'to', 'still', 'needs', 'pending', 'unruled'})
GROUP_GAP = re.compile(r'(?:[\s,/+&]|\band\b)*')
AFTER = re.compile(r"[\s:" + EN_DASH + chr(0x2014) + r"-]*([A-Za-z']+)(?:\s+([A-Za-z']+))?")
COMMIT = re.compile(r'(?<![\w/-])([0-9a-f]{7,40})(?![\w/-])')
COMMIT_LENGTHS = (*range(7, 13), 40)  # short or full sha; an agent id (17) is neither


@dataclass(frozen=True)
class ReviewIds:
    ids: list[str]
    unread: list[tuple[int, str]]  # (line number, text) of finding lines with no id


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
    state: str  # 'fixed' | 'ruled' | 'OPEN' | 'NO PROOF' | 'MISSING'
    detail: str
    fates: list[Fate] = field(default_factory=list)

    @property
    def closed(self) -> bool:
        return self.state in ('fixed', 'ruled')


def _testing() -> Any:
    import testing  # noqa: PLC0415 - testing.py registers itself under this name: no second copy, no import cycle
    return testing


def _expand(match: re.Match) -> list[str]:
    prefix, letter, first, last = match.group(1), match.group(2), int(match.group(3)), match.group(4)
    end = int(last) if last is not None else first
    if end < first or end - first > RANGE_MAX:
        end = first
    return [f'{prefix}{letter}{number}' for number in range(first, end + 1)]


def ids_in(text: str) -> list[str]:
    """Every id the text names, ranges expanded, first-seen order."""
    found: list[str] = []
    prefix, last_end = '', -1
    for match in ID.finditer(text):
        items = _expand(match)
        if match.group(1):
            prefix = match.group(1)
        elif prefix and text[last_end:match.start()] == '/':
            items = [prefix + item for item in items]  # `T2-M1/M2/M4`: M2 is T2-M2
        else:
            prefix = ''
        last_end = match.end()
        found.extend(item for item in items if item not in found)
    return found


def _opening_ids(line: str) -> list[str]:
    """Ids a line opens with (after a bullet, table bar or bold), else none."""
    rest = line[LEAD.match(line).end():]  # type: ignore[union-attr]  # LEAD matches every string
    match = ID.match(rest)
    return _expand(match) if match else []


def review_ids(text: str) -> ReviewIds:
    ids: list[str] = []
    unread: list[tuple[int, str]] = []
    letter = None
    for number, line in enumerate(text.splitlines(), 1):
        heading = HEADING.match(line)
        if heading:
            named = _opening_ids(heading.group(1))
            if not named:
                words = {SEVERITY[word] for word in re.findall(r'critical|important|minor', heading.group(1).lower())}
                letter = words.pop() if len(words) == 1 else None
            ids.extend(item for item in named if item not in ids)
            continue
        named = _opening_ids(line)
        numbered = NUMBERED.match(line)
        if not named and numbered and letter:
            named = [f'{letter}{numbered.group(1)}']
        if named:
            ids.extend(item for item in named if item not in ids)
        elif UNNAMED.match(line) and not re.search(r':\s*none\b', line, re.IGNORECASE):
            unread.append((number, line.strip()))
    return ReviewIds(ids, unread)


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
    return [sha for sha in COMMIT.findall(text)
            if len(sha) in COMMIT_LENGTHS and re.search(r'\d', sha) and re.search(r'[a-f]', sha)]


def ledger_fates(text: str, where: str, resolver: Resolver) -> tuple[dict[str, list[Fate]], list[str]]:
    """{id: fates in line order}, and the ids that open a ledger line (findings with no review entry)."""
    fates: dict[str, list[Fate]] = {}
    opening: list[str] = []
    for number, line in enumerate(text.splitlines(), 1):
        opening.extend(item for item in _opening_ids(line) if item not in opening)
        claims = []
        for start, end in _id_groups(line):
            after = AFTER.match(line, end)
            kind = _fate_after(*after.groups()) if after else None
            kind = _fate_before(line[:start]) if kind is None else kind
            if kind in ('fixed', 'ruled'):
                claims.append((ids_in(line[start:end]), kind))
        if not claims:
            continue
        commits = commits_in(line)
        existing = [sha for sha in commits if resolver.commit(sha)]
        missing = [sha for sha in commits if sha not in existing]
        named_paths = paths_in(line)
        paths = [path for path in named_paths if resolver.path(path)]
        if not existing:  # beside an existing commit an unresolved path is a word (a runtime file, another repo)
            # A bare name found nowhere (`live.json`) is a word; one with a folder must exist.
            missing += [path for path in named_paths if path not in paths and ('/' in path or DRIVE.match(path))]
        for named, kind in claims:
            fate = Fate(f'{where}:{number}', kind, existing, paths, missing)
            for item in named:
                fates.setdefault(item, []).append(fate)
    return fates, opening


def _id_groups(line: str) -> list[list[int]]:
    """[start, end] of each run of ids (`I1, I2, M2-M6`, `T2-M1/M2`)."""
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
    """The last fate word before the ids (`Fixes A: <sha> (I1)`, `Ruling: T2-M4 ...`), unless negated."""
    kind = None
    for match in FATE_WORD.finditer(head):
        negated = NEGATED.search(head, 0, match.start())
        kind = None if negated else 'fixed' if FIXED.fullmatch(match.group(0)) else 'ruled'
    return kind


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


def check(reviews: list[Path], ledgers: list[Path]) -> tuple[list[Verdict], list[tuple[str, int, str]]]:
    """(one verdict per finding id, unread review lines as (file, line, text))."""
    resolver = Resolver(_repos([*reviews, *ledgers]), sorted({path.parent for path in ledgers}))
    ids: list[str] = []
    unread: list[tuple[str, int, str]] = []
    for path in reviews:
        found = review_ids(path.read_text(encoding='utf-8', errors='replace'))
        ids.extend(item for item in found.ids if item not in ids)
        unread.extend((path.name, number, text) for number, text in found.unread)
    fates: dict[str, list[Fate]] = {}
    for path in ledgers:
        found_fates, opening = ledger_fates(path.read_text(encoding='utf-8', errors='replace'), path.name, resolver)
        for item, items in found_fates.items():
            fates.setdefault(item, []).extend(items)
        ids.extend(item for item in opening if item not in ids)
    return [verdict(item, fates.get(item, [])) for item in ids], unread


def add_parser(commands: Any) -> None:
    findings = commands.add_parser('findings', help='each review finding fixed (commit) or ruled (commit or path); '
                                   'exit 1 when any is OPEN or proves nothing')
    findings.add_argument('--review', nargs='*', default=[], metavar='R', help='review files: the finding ids')
    findings.add_argument('--ledger', nargs='+', required=True, metavar='L', help='ledger files: each finding\'s fate')


def command(args: argparse.Namespace) -> int:
    reviews, ledgers = [Path(path) for path in args.review], [Path(path) for path in args.ledger]
    absent = [str(path) for path in (*reviews, *ledgers) if not path.is_file()]
    if absent:
        print(f'findings: no such file: {", ".join(absent)}', file=sys.stderr)
        return 2
    verdicts, unread = check(reviews, ledgers)
    if not verdicts:
        print('findings: no finding ids found (a finding needs an id such as I1, M2, RR-m1)', file=sys.stderr)
        return 2
    for item in verdicts:
        print(f'{item.finding}  {item.state} {item.detail}' if item.closed else f'{item.finding}  {item.state}: {item.detail}')
    for name, number, text in unread:
        print(f'unread (no id, not checked): {name}:{number} {text[:120]}')
    if unread:
        print(f'findings: {len(unread)} review lines name no id: give these an id (I1, M2) and a ledger line each')
    still = [item for item in verdicts if not item.closed]
    print(f'findings: {len(verdicts) - len(still)} of {len(verdicts)} closed' +
          (f'; {len(still)} not: ' + ', '.join(item.finding for item in still) if still else '') +
          (f'; {len(unread)} unread' if unread else ''))
    return 1 if still or unread else 0
