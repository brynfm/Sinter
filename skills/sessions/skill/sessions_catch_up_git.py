"""catch-up's git evidence (j703, design docs/2026-12-17-j703-catch-up-design.md): a job's own commits on the main
branch, their paths, other jobs' commits on those paths since, the branches carrying it (ahead, behind, merge-tree),
its agent worktrees judged unnamed and its Pi role trees. Reads only: the drop removes through
sessions_worktrees.clean_judged. Part of sessions.py, one module per area."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import sessions_worktrees_pi as worktrees_pi
from sessions_worktrees import (AGENT_PREFIX, AgentWorktree, BRANCH_PREFIX, _blocks, _cherry, _git, _short, _verdict,
                                scan)

JOB_IN_SUBJECT = r'(?<![\w])j{number}(?!\d)'  # anywhere in a subject, digit-bounded: j7 never matches j70 or xj7
ANY_JOB = re.compile(r'(?<![\w])j(\d+)(?!\d)')  # every job id a subject names, bounded as JOB_IN_SUBJECT
# Files nearly every job touches: never a job's own path (design C3)
HUB_FILES = frozenset({'skills/sessions/skill/sessions_parser.py', 'skills/sessions/skill/sessions.py',
                       '.claude/tests.json', 'docs/knowledge/INDEX.md'})
CATCH_UP_COMMITS_MOST = 12  # other jobs' commits on the job's paths, and own commits, shown
UNBOUNDED_LOG_MOST = 500  # a job row with no created_at (old rows): only the main branch's newest commits are read
PATHS_CHARS_MOST = 24000  # characters of paths on one git log: a Windows command line stops at 32k
QUOTE_OFF = ('-c', 'core.quotePath=false')  # paths as they are: non-ASCII ones never come back quoted ("\303...")
PLAN_BYTES_MOST = 512 * 1024
FIELD = '\x1f'


def job_pattern(number: int) -> re.Pattern[str]:
    return re.compile(JOB_IN_SUBJECT.format(number=number))


@dataclass
class Repo:
    main: Path  # the main tree
    into: str  # its branch: the main branch


@dataclass
class Branch:
    name: str
    ahead: int | None  # commits whose change is not on the main branch (git cherry +); None: git could not tell
    behind: int | None
    conflicts: list[str] | None  # [] = merges clean; None = merge-tree could not tell (git < 2.38)
    shared_by: str = ''  # a session's own branch: that session's name (its other jobs ride it too)


@dataclass
class GitEvidence:
    own: list[tuple[str, str]] = field(default_factory=list)  # (sha, subject), oldest first
    paths: list[str] = field(default_factory=list)
    paths_from: str = 'none'  # commits | plan | none
    paths_searched: int = 0  # paths since_then passed to git log: fewer than `paths` = capped
    since: list[str] = field(default_factory=list)  # `sha subject` of other jobs' commits on the paths
    branches: list[Branch] = field(default_factory=list)
    trees: list[AgentWorktree] = field(default_factory=list)  # agent worktrees of the counted branches, unnamed
    pi_trees: list[str] = field(default_factory=list)  # `pi-<role> <branch>: <verdict>`, listed only


def _said(ran: subprocess.CompletedProcess) -> str:
    lines = (ran.stderr or '').strip().splitlines()
    return lines[0][:160] if lines else f'exit {ran.returncode}'


def repo_or_why(folder: Path) -> tuple[Repo | None, str]:
    """The repository holding `folder`: its main tree and that tree's branch; else None and why."""
    listed = _git(folder, 'worktree', 'list', '--porcelain')
    if listed.returncode != 0:
        return None, f'git worktree list failed ({_said(listed)})'
    blocks = _blocks(listed.stdout)
    into = _short(blocks[0].get('branch')) if blocks else None
    if not into:
        return None, 'the main tree is on no branch: leftovers not judged'
    return Repo(Path(blocks[0]['worktree']), into), ''


def repo_of(folder: Path) -> Repo | None:
    return repo_or_why(folder)[0]


def _bound(since: str) -> list[str]:
    """git log's lower bound: committer date (a landing rebase re-dates a commit), else the newest commits only."""
    return [f'--since={since}'] if since else [f'-n{UNBOUNDED_LOG_MOST}']


def own_commits(repo: Repo, number: int, since: str) -> list[tuple[str, str]]:
    """Main-branch commits since `since` whose subject names the job, oldest first."""
    ran = _git(repo.main, 'log', f'--format=%H{FIELD}%s', *_bound(since), f'refs/heads/{repo.into}')
    pattern = job_pattern(number)
    found = [line.split(FIELD, 1) for line in ran.stdout.splitlines() if FIELD in line]
    return [(parts[0], parts[1]) for parts in reversed(found) if pattern.search(parts[1])]


def commit_paths(repo: Repo, shas: list[str]) -> list[str]:
    """The commits' paths. A merge commit gives none: diff-tree's -m lists every parent's diff (--first-parent is not
    honoured there, git 2.51), so a merge would bring in the main branch's own paths."""
    found: dict[str, None] = {}
    for sha in shas:
        ran = _git(repo.main, *QUOTE_OFF, 'diff-tree', '--no-commit-id', '--name-only', '-r', '--root', sha)
        found.update(dict.fromkeys(path for path in ran.stdout.splitlines() if path and path not in HUB_FILES))
    return list(found)


def plan_paths(repo: Repo, plan: Path | None) -> list[str]:
    """The plan's backticked paths that are files in the main tree, less the hub files."""
    try:
        text = plan.read_bytes()[:PLAN_BYTES_MOST].decode('utf-8', 'replace') if plan is not None else ''
    except OSError:
        return []
    top = os.path.normcase(os.path.normpath(repo.main))
    found: dict[str, None] = {}
    for word in re.findall(r'`([^`\s]+)`', text):
        path = os.path.normpath(repo.main / word)
        try:
            inside = os.path.commonpath([os.path.normcase(path), top]) == top
        except ValueError:  # another drive
            inside = False
        if not inside or not os.path.isfile(path):
            continue  # outside the tree, or no such file
        relative = Path(os.path.relpath(path, repo.main)).as_posix()
        if relative not in HUB_FILES:
            found[relative] = None
    return list(found)


def _capped(paths: list[str]) -> list[str]:
    """The leading paths whose characters fit PATHS_CHARS_MOST."""
    total = 0
    kept: list[str] = []
    for path in paths:
        total += len(path) + 3  # a space and quotes a Windows command line may add
        if total > PATHS_CHARS_MOST:
            break
        kept.append(path)
    return kept


def since_then(repo: Repo, number: int, paths: list[str], start: str, since: str) -> tuple[list[str], int]:
    """Other jobs' main-branch commits on `paths` after `start` (the first own commit), else since `since`; newest
    first, at most CATCH_UP_COMMITS_MOST; and how many paths were searched (capped by characters). Paths are literal,
    never glob patterns."""
    searched = _capped(paths)
    if not searched:
        return [], 0
    bound = [f'{start}..refs/heads/{repo.into}'] if start else [*_bound(since), f'refs/heads/{repo.into}']
    ran = _git(repo.main, '--literal-pathspecs', *QUOTE_OFF, 'log', f'--format=%h{FIELD}%s', *bound, '--', *searched)
    pattern = job_pattern(number)
    lines = [line.split(FIELD, 1) for line in ran.stdout.splitlines() if FIELD in line]
    found = [f'{sha} {subject}' for sha, subject in lines if not pattern.search(subject)][:CATCH_UP_COMMITS_MOST]
    return found, len(searched)


def _merge_tree(repo: Repo, branch: str) -> list[str] | None:
    """Files a merge of `branch` into the main branch would conflict on; None when git cannot tell. Writes loose
    objects (gc removes them): the evidence is read-only on files and refs, not on the object store."""
    ran = _git(repo.main, *QUOTE_OFF, 'merge-tree', '--write-tree', '--name-only', '--no-messages',
               f'refs/heads/{repo.into}', f'refs/heads/{branch}')
    if ran.returncode == 0:
        return []
    if ran.returncode != 1:
        return None
    return list(dict.fromkeys(line for line in ran.stdout.splitlines()[1:] if line))


def _count(repo: Repo, *revs: str) -> int | None:
    ran = _git(repo.main, 'rev-list', '--count', *revs)
    return int(ran.stdout) if ran.returncode == 0 and ran.stdout.strip().isdigit() else None


def _subjects(repo: Repo, branch: str) -> list[str] | None:
    """Subjects of the branch's commits beyond the main branch; None: git failed."""
    ran = _git(repo.main, 'log', '--format=%s', f'refs/heads/{repo.into}..refs/heads/{branch}')
    return ran.stdout.splitlines() if ran.returncode == 0 else None


def _names_job(repo: Repo, branch: str, pattern: re.Pattern[str]) -> bool:
    return any(pattern.search(subject) for subject in _subjects(repo, branch) or [])


def only_this_job(repo: Repo, branch: str, number: int) -> bool | None:
    """Every commit beyond the main branch names the job and no other job id: only such a tree is the drop's to clean
    (a mention elsewhere is no ownership). None: git failed."""
    subjects = _subjects(repo, branch)
    if subjects is None:
        return None
    pattern = job_pattern(number)
    return all(pattern.search(subject) and all(int(other) == number for other in ANY_JOB.findall(subject))
               for subject in subjects)


def session_branch(repo: Repo, cwd: str) -> str:
    """The branch of the worktree a session's folder lies in, other than the main one. Asked in the main tree: git started
    in that folder would follow the settings it finds there, and any chat may be the one that asks."""
    if not cwd:
        return ''
    folder = Path(os.path.realpath(cwd))
    around = [(Path(os.path.realpath(block['worktree'])), _short(block.get('branch')))
              for block in _blocks(_git(repo.main, 'worktree', 'list', '--porcelain').stdout) if 'worktree' in block]
    holding = [each for each in around if folder.is_relative_to(each[0])]
    name = max(holding, key=lambda each: len(each[0].parts))[1] if holding else ''  # one worktree may lie in another
    return name if name and name != repo.into else ''


def counted(repo: Repo, number: int, owner_branch: str = '') -> tuple[list[str], list[str]]:
    """One rule (design C6): local agent heads plus the owner session's own branch; a branch counts when a commit on it
    beyond the main branch names the job. A branch landed by fast-forward or merge has none beyond: never counted
    (`sessions.py worktrees` judges those). (counted names, git failures)."""
    refs = _git(repo.main, 'for-each-ref', '--format=%(refname)', f'refs/heads/{BRANCH_PREFIX}{AGENT_PREFIX}*')
    if refs.returncode != 0:
        return [], [f'git for-each-ref failed ({_said(refs)})']
    names = [name for ref in refs.stdout.split() if (name := _short(ref))]
    if owner_branch and owner_branch not in names:
        names.append(owner_branch)
    pattern = job_pattern(number)
    found: list[str] = []
    failed: list[str] = []
    for name in names:
        subjects = _subjects(repo, name)
        if subjects is None:
            failed.append(f'git log of {name} failed')
        elif any(pattern.search(subject) for subject in subjects):
            found.append(name)
    return found, failed


def branches(repo: Repo, number: int, owner_branch: str, owner: str) -> list[Branch]:
    """The counted branches (read path: a git failure counts none), each with ahead, behind and merge-tree."""
    found = []
    for name in counted(repo, number, owner_branch)[0]:
        unmerged = _cherry(repo.main, repo.into, f'refs/heads/{name}')
        found.append(Branch(name, None if unmerged is None else len(unmerged),
                            _count(repo, f'refs/heads/{name}..refs/heads/{repo.into}'), _merge_tree(repo, name),
                            owner if name == owner_branch else ''))
    return found


def agent_trees(repo: Repo, counted_names: list[str], now: float) -> list[AgentWorktree]:
    """The counted branches' agent worktrees, judged unnamed: the day-idle and loose-files rules apply. Refusal when
    the scan cannot run."""
    names = set(counted_names)
    if not names:
        return []
    _, _, trees, _ = scan(repo.main, now, repo.into)
    return [tree for tree in trees if tree.branch in names]


def pi_trees(repo: Repo, number: int, places: list[Path]) -> list[str]:
    """Pi role trees whose commits beyond the main branch name the job, a left role's with the listing's verdict;
    never cleaned here (a role's tree serves many jobs). `places`: databases holding the externals list."""
    pattern = job_pattern(number)
    return worktrees_pi.carrying_lines(repo.main, repo.into, places, lambda branch: _names_job(repo, branch, pattern))


def gather(repo: Repo, number: int, since: str, plan: Path | None, owner_cwd: str, owner: str, now: float,
           project: Path) -> GitEvidence:
    found = GitEvidence(own=own_commits(repo, number, since))
    if found.own:
        found.paths, found.paths_from = commit_paths(repo, [sha for sha, _ in found.own]), 'commits'
    elif plan_listed := plan_paths(repo, plan):
        found.paths, found.paths_from = plan_listed, 'plan'
    found.since, found.paths_searched = since_then(repo, number, found.paths, found.own[0][0] if found.own else '',
                                                   since)
    found.branches = branches(repo, number, session_branch(repo, owner_cwd), owner)
    found.trees = agent_trees(repo, [branch.name for branch in found.branches], now)
    found.pi_trees = pi_trees(repo, number, [repo.main, project])
    return found


def tree_line(tree: AgentWorktree, now: float) -> str:
    return f'{tree.name} ({tree.branch}): {_verdict(tree, now)}'
