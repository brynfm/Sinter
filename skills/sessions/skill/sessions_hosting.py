"""Hosting signs and the brief's platform lines (spec 2026-12-05-platform-role-spec, Detector): which repositories hold
deploy configs, infra as code, server configs or CI deploy jobs; `hosting.json`, their once-a-day cache; the
coordinator's `Hosting, no owner` and `Platform check due` lines. Part of sessions.py, one module per area.

Top-level imports: leaf modules only (repo walk and git come from sessions_spaces, lazily, inside the refresh)."""
from __future__ import annotations

import fnmatch
import json
import re
from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from sessions_agreement import declined_items
from sessions_base import AGREEMENT, FILES_DIR, _parse_stamp, _plural, _stamp
from sessions_files import write_atomic

if TYPE_CHECKING:
    from sessions_directory import Directory

# Planned stack roles: `decline` accepts them on any agreement (spec S1); CORE_ROLES and `register --role` unchanged.
PLANNED_ROLES = ('platform',)
PLATFORM = 'platform'

# One source for the detector (docs name it): label -> file-name patterns, lower case, matched on the name alone.
HOSTING_SIGNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ('vercel', ('vercel.json',)),
    ('netlify', ('netlify.toml',)),
    ('fly', ('fly.toml',)),
    ('cloudflare-workers', ('wrangler.toml', 'wrangler.json', 'wrangler.jsonc')),
    ('render', ('render.yaml',)),
    ('procfile', ('procfile',)),
    ('firebase', ('firebase.json',)),
    ('app-engine', ('app.yaml',)),
    ('serverless', ('serverless.yml', 'serverless.yaml')),
    ('terraform', ('*.tf', '*.tf.json')),
    ('pulumi', ('pulumi.yaml', 'pulumi.yml')),
    ('ansible', ('ansible.cfg',)),
    ('caddy', ('caddyfile',)),
    ('nginx', ('nginx.conf',)),
)
# CI files read for a deploy job or a non-publish environment (GitHub Actions, GitLab CI; others a non-goal for now).
CI_WORKFLOW_FOLDER = ('.github', 'workflows')
CI_WORKFLOW_SUFFIXES = ('.yml', '.yaml')
GITLAB_CI = '.gitlab-ci.yml'
CI_DEPLOY_LABEL = 'ci-deploy'
PAGES_LABEL = 'github-pages'
PUBLISH_WORDS = ('pypi', 'npm', 'crates', 'release', 'publish')  # an environment or job naming one = a package publish
DEPLOY_JOB = re.compile(r'(deploy[\w-]*):\s*(#.*)?')
# A sign file under one of these folders is a sample, not this project's hosting (P4).
NOT_HOSTING_FOLDERS = frozenset({'test', 'tests', 'fixtures', 'examples', 'templates', 'node_modules', 'vendor'})

HOSTING_FILE = 'hosting.json'
HOSTING_REFRESH_EVERY = timedelta(days=1)
BRIEF_GIT_SECONDS = 5  # per repository, in the brief's daily refresh
BRIEF_REPOS_MAX = 20  # repositories the brief's refresh reads, a window moved each day; the rest keep cached labels

# Estate record (T2's platform.md quotes these): whole days, as backup's record.
ESTATE_RECORD = Path('docs') / 'platform' / 'estate.md'
INTERVAL_LINE = re.compile(r'^\W*Interval:\s*(\d+)\s*days?\b', re.MULTILINE | re.IGNORECASE)
LAST_CHECKED_LINE = re.compile(r'^\W*Last checked:\s*(\d{4}-\d{2}-\d{2})\b', re.MULTILINE | re.IGNORECASE)
ESTATE_HEADING = re.compile(r'^# +(\S.*?)\s*$', re.MULTILINE)

NO_OWNER_LINE = 'Hosting, no owner: {repos} (platform.md)'
DUE_LINE = 'Platform check due: {estate} (platform.md)'
UNREADABLE_LINE = 'Platform check due: {estate} (record unreadable; platform.md)'


def _environment_value(lines: list[str], index: int) -> str:
    """An `environment:` line's value: inline, else its mapping's `name:` line below it."""
    inline = lines[index].split(':', 1)[1].strip()
    if inline:
        return inline
    indent = len(lines[index]) - len(lines[index].lstrip())
    for line in lines[index + 1:]:
        if not line.strip():
            continue
        if len(line) - len(line.lstrip()) <= indent:
            break
        key, _, value = line.strip().partition(':')
        if key == 'name':
            return value.strip()
    return ''


def _deploy_job(line: str) -> bool:
    """A job named deploy* that is no package publish (`deploy-npm` is one); a trailing comment allowed."""
    named = DEPLOY_JOB.fullmatch(line)
    return named is not None and not any(word in named.group(1).lower() for word in PUBLISH_WORDS)


def _ci_labels(text: str, gitlab: bool) -> set[str]:
    """A CI file's hosting labels: a deploy job (GitHub: under `jobs:` at the jobs' own indent; GitLab: a top-level
    key), or an `environment:` among a job's own keys whose value is not a package publish; a dispatch input or a
    step's `with:` named environment is no sign. Plain text, no YAML library (P4)."""
    lines = text.splitlines()
    found: set[str] = set()
    job_indent: int | None = None  # GitHub: the indent of the job names under `jobs:`
    key_indent: int | None = None  # the current job's own keys
    in_jobs = False  # GitHub: under `jobs:`; GitLab: under any top-level key
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith('#'):
            continue
        indent = len(line) - len(line.lstrip())
        if indent == 0:
            in_jobs = gitlab or re.fullmatch(r'jobs:\s*(#.*)?', line) is not None
            key_indent = None
            if gitlab and _deploy_job(line):
                found.add(CI_DEPLOY_LABEL)
            continue
        if not in_jobs:
            continue
        if not gitlab:
            job_indent = indent if job_indent is None else job_indent
            if indent <= job_indent:
                key_indent = None
                if _deploy_job(stripped):
                    found.add(CI_DEPLOY_LABEL)
                continue
        key_indent = indent if key_indent is None else key_indent
        if indent == key_indent and stripped.startswith('environment:'):
            value = _environment_value(lines, index).strip('\'"').lower()
            if PAGES_LABEL in value:
                found.add(PAGES_LABEL)
            elif value and not any(word in value for word in PUBLISH_WORDS):
                found.add(CI_DEPLOY_LABEL)
    if 'actions/deploy-pages' in text:
        found.add(PAGES_LABEL)
    return found


def signs(files: list[str], read: Callable[[str], str | None]) -> list[str]:
    """Hosting labels for a repository's files (paths from its root, with /): sign file names, and CI files `read`
    holds a deploy job or a non-publish environment in. Sorted, each once; [] = no sign."""
    found: set[str] = set()
    for path in files:
        parts = path.split('/')
        if any(part.lower() in NOT_HOSTING_FOLDERS for part in parts[:-1]):
            continue
        name = parts[-1].lower()
        found.update(label for label, patterns in HOSTING_SIGNS
                     if any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns))
        workflow = tuple(part.lower() for part in parts[-3:-1]) == CI_WORKFLOW_FOLDER and name.endswith(
            CI_WORKFLOW_SUFFIXES)
        if workflow or name == GITLAB_CI:
            text = read(path)
            if text is not None:
                found |= _ci_labels(text, gitlab=not workflow)
    return sorted(found)


def repo_file_reader(repo: Path) -> Callable[[str], str | None]:
    """Reads a repository's file by its path from the root; None when it cannot be read."""
    def read(path: str) -> str | None:
        try:
            return (repo / path).read_text(encoding='utf-8', errors='replace')
        except OSError:
            return None
    return read


def hosting_cache(state_dir: Path) -> Path:
    """`hosting.json` in a project's state folder: {at, repos: {repo path from the project: [labels]}}."""
    return state_dir / HOSTING_FILE


def read_hosting_cache(path: Path) -> dict:
    """The cache as written, else {} (missing, unreadable or not ours)."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or not isinstance(data.get('repos', {}), dict):
        return {}
    return data


def write_hosting_cache(path: Path, at: datetime, repos: dict[str, list[str]]) -> None:
    """Write the cache whole (temp file + replace); OSError passes to the caller."""
    write_atomic(path, json.dumps({'at': _stamp(at), 'repos': repos}, indent=1, sort_keys=True) + '\n')


def write_survey_cache(project: Path, at: datetime, repos: dict[str, list[str] | None]) -> None:
    """`survey`'s write: only when the state folder exists; a write error ignored (survey still prints the signs).
    A repository whose labels are None (git failed on it) keeps its cached ones."""
    path = hosting_cache(project / FILES_DIR)
    if not path.parent.is_dir():
        return
    old = read_hosting_cache(path).get('repos', {})
    try:
        write_hosting_cache(path, at, {key: list(old.get(key, [])) if labels is None else labels
                                       for key, labels in repos.items()})
    except OSError:
        pass


def _refresh_hosting(project: Path, path: Path, old: dict, now: datetime) -> dict | None:
    """The brief's daily refresh: `at` stamped before any git (a failure waits the day too; the write proves the
    folder writable), then `ls-files` for up to BRIEF_REPOS_MAX repositories, a window moved each day so every one is
    read in turn. A repository git fails on keeps its old labels; one the project's own repository ignores gets [].
    None: the folder is not writable (the brief stays silent)."""
    old_repos: dict = old.get('repos', {})
    if not path.parent.is_dir():
        return None
    try:
        write_hosting_cache(path, now, old_repos)
    except OSError:
        return None
    from sessions_spaces import _relative, _survey_git, find_repositories, ignored_repositories  # lazy: sits above
    repositories, _ = find_repositories(project)
    ignored = ignored_repositories(project, repositories, BRIEF_GIT_SECONDS)
    keys = [_relative(project, repo) for repo in repositories]
    readable = [number for number, key in enumerate(keys) if key not in ignored]
    start = now.date().toordinal() * BRIEF_REPOS_MAX
    window = {readable[(start + step) % len(readable)] for step in range(min(BRIEF_REPOS_MAX, len(readable)))}
    repos: dict[str, list[str]] = {}
    for number, (repo, key) in enumerate(zip(repositories, keys)):
        listed = None
        if number in window:
            listed, _ = _survey_git(repo, 'ls-files', timeout=BRIEF_GIT_SECONDS)
        repos[key] = ([] if key in ignored else list(old_repos.get(key, [])) if listed is None
                      else signs([name for name in listed.splitlines() if name], repo_file_reader(repo)))
    try:
        write_hosting_cache(path, now, repos)
    except OSError:
        pass
    return {'at': _stamp(now), 'repos': repos}


def _hosting_data(project: Path, now: datetime) -> dict | None:
    """The cache, refreshed when older than a day; None when it is stale and the folder is not writable."""
    path = hosting_cache(project / FILES_DIR)
    data = read_hosting_cache(path)
    at = _parse_stamp(str(data.get('at', '')))
    if at is not None and now - at < HOSTING_REFRESH_EVERY:
        return data
    return _refresh_hosting(project, path, data, now)


def _last_word(name: str | None) -> str:
    words = re.findall(r'[^\W_]+', name or '')
    return words[-1].lower() if words else ''


def platform_session(directory: Directory) -> bool:
    """Any registered session, live or closed, not forgotten, whose name's last word is `platform` (spec S2)."""
    rows: Iterable = (*directory.running, *directory.dormant, *directory.old)
    return any(_last_word(row.name) == PLATFORM for row in rows)


def _platform_declined(project: Path) -> bool:
    try:
        text = (project / AGREEMENT).read_text(encoding='utf-8')
    except OSError:
        return False
    return any(role == PLATFORM for role, _ in declined_items(text))


def _estate_line(record: Path, fallback: str, today: date) -> str | None:
    """The due line for one estate record, else None (not due yet)."""
    try:
        text = record.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None
    heading = ESTATE_HEADING.search(text)
    estate = heading.group(1) if heading else fallback
    interval, checked = INTERVAL_LINE.search(text), LAST_CHECKED_LINE.search(text)
    try:
        last = date.fromisoformat(checked.group(1)) if checked else None
    except ValueError:
        last = None
    if interval is None or last is None:
        return UNREADABLE_LINE.format(estate=estate)
    return DUE_LINE.format(estate=estate) if (today - last).days >= int(interval.group(1)) else None


def brief_lines(project: Path, directory: Directory, now: datetime) -> list[str]:
    """The coordinator brief's platform lines (each independent): `Hosting, no owner` when signs exist, no platform
    session and platform not declined; `Platform check due` per estate record past its interval. [] when the cache
    is stale and the state folder is not writable (no per-turn git)."""
    data = _hosting_data(project, now)
    if data is None:
        return []
    repos: dict = data.get('repos', {})
    lines = []
    hosted = sum(1 for labels in repos.values() if labels)
    if hosted and not platform_session(directory) and not _platform_declined(project):
        lines.append(NO_OWNER_LINE.format(repos=_plural(hosted, 'repo')))
    today = now.astimezone().date()
    for key in sorted({'.', *repos}):
        folder = project if key == '.' else project / key
        line = _estate_line(folder / ESTATE_RECORD, folder.name, today)
        if line is not None:
            lines.append(line)
    return lines
