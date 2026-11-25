"""j189: a run ask for `gh issue close N` clears itself once GitHub shows #N closed (the user closed it elsewhere).

Called by `board` (the coordinator mod's timer, never fails it) and by `ask --check-closed` (the no-mod path). Clears
exactly as `ask --ran "<command>"` would: every copy of the command in the project. Any gh failure changes nothing."""
from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path

from sessions_base import FILES_DIR, NO_WINDOW, NOT_SET_UP, Refusal
from sessions_files import load_session_files, write_atomic
from sessions_raised import gh_path

MAX_CHECKS = 5  # gh calls per invocation: the board's timer must stay cheap
RECHECK_MINUTES = 15  # per (repo, issue): no sooner than this after the last check, failed or not
GH_SECONDS = 10
GIT_SECONDS = 5
CACHE_FILE = '_closed_issue_checks.json'  # `_` prefix: never read as a session's file; {"owner/name#N": ISO stamp}
CACHE_KEEP = timedelta(days=1)

Gh = Callable[[list[str]], str | None]  # gh's arguments -> its stdout, None on any failure
Origin = Callable[[Path], str | None]  # the project's `origin` remote URL

_TOKEN = r'(?:"[^"]*"|\'[^\']*\'|[^\s"\'])+'
_QUOTED = re.compile(r'"([^"]*)"|\'([^\']*)\'')
_REPO = re.compile(r'[\w.-]+/[\w.-]+')
_ORIGIN = re.compile(r'github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$')


def _words(command: str) -> list[str] | None:
    """Shell-like words, quotes dropped; backslashes stay (a Windows path). None: an unbalanced quote."""
    if re.fullmatch(rf'\s*(?:{_TOKEN}\s*)*', command) is None:
        return None
    return [_QUOTED.sub(lambda found: found.group(1) or found.group(2) or '', word)
            for word in re.findall(_TOKEN, command)]


def parse_close(command: str) -> tuple[int, str | None] | None:
    """(issue number, --repo value or None) when the command is only `gh issue close N` with --repo/-R and
    --comment/-c options; else None."""
    words = _words(command)
    if words and words[0] == '&':  # PowerShell call operator before a quoted path
        words = words[1:]
    if not words or re.split(r'[\\/]', words[0])[-1].lower() not in ('gh', 'gh.exe') or words[1:3] != ['issue', 'close']:
        return None
    if len(words) < 4 or re.fullmatch(r'[0-9]+', words[3]) is None or int(words[3]) < 1:
        return None
    repo, rest = None, words[4:]
    while rest:
        flag, _, glued = rest[0].partition('=')
        if flag not in ('--repo', '-R', '--comment', '-c'):
            return None
        if glued or '=' in rest[0]:
            value, rest = glued, rest[1:]
        elif len(rest) > 1:
            value, rest = rest[1], rest[2:]
        else:
            return None
        if flag in ('--repo', '-R'):
            if _REPO.fullmatch(value) is None:
                return None
            repo = value
    return int(words[3]), repo


def parse_origin(url: str) -> str | None:
    """OWNER/NAME from a github.com https or ssh remote URL."""
    found = _ORIGIN.search(url.strip())
    return f'{found.group(1)}/{found.group(2)}' if found else None


def _git_origin(project: Path) -> str | None:
    try:
        done = subprocess.run(['git', '-C', str(project), 'remote', 'get-url', 'origin'], capture_output=True,
                              text=True, encoding='utf-8', errors='replace', timeout=GIT_SECONDS,
                              stdin=subprocess.DEVNULL, creationflags=NO_WINDOW if os.name == 'nt' else 0)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _run_gh(env: Mapping[str, str]) -> Gh:
    def run(arguments: list[str]) -> str | None:
        path = gh_path(env)
        if path is None:
            return None
        try:
            done = subprocess.run([path, *arguments], capture_output=True, text=True, encoding='utf-8',
                                  errors='replace', timeout=GH_SECONDS, stdin=subprocess.DEVNULL,
                                  creationflags=NO_WINDOW if os.name == 'nt' else 0)
        except (OSError, subprocess.SubprocessError):
            return None
        return done.stdout.strip() if done.returncode == 0 else None
    return run


def _read_cache(project: Path) -> dict[str, str]:
    try:
        data = json.loads((project / FILES_DIR / CACHE_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return {key: value for key, value in data.items() if isinstance(value, str)} if isinstance(data, dict) else {}


def _stamp(text: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(text) if text else None
    except ValueError:
        return None


def _due(stamp: str | None, now: datetime) -> bool:
    seen = _stamp(stamp)
    try:
        return seen is None or seen > now or now - seen >= timedelta(minutes=RECHECK_MINUTES)
    except TypeError:  # naive against aware
        return True


def clear_closed_issue_asks(root: Path, env: Mapping[str, str], now: datetime, gh: Gh | None = None,
                            origin: Origin | None = None, note: Callable[[str], None] | None = None) -> list[str]:
    """In the project of `root`/`env` (as every run_*): run asks `gh issue close N` whose issue GitHub shows CLOSED
    are cleared like `ask --ran`; what went, as `guns a1 (#44 closed)`. At most MAX_CHECKS gh calls, a (repo, N) rechecked after RECHECK_MINUTES. `note`: one
    line per ask left as it was and why."""
    from sessions_directory import find_caller  # lazy: these import half the skill
    from sessions_handover import _copies, _drop_copies
    say, origin = note or (lambda _line: None), origin or _git_origin
    caller = find_caller(root, env, need_records=False)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    project = caller.root
    files = load_session_files(project)
    wanted: dict[str, dict[str, str]] = {}  # "repo#N" -> its commands (spacing and case folded -> as asked)
    remote: list[str | None] = []  # the origin repository, read once, only when an ask names none
    for file in files.values():
        for item in file.asks:
            parsed = parse_close(item.run) if item.run else None
            if parsed is None:
                continue
            number, repo = parsed
            if repo is None:
                if not remote:
                    url = origin(project)
                    remote.append(parse_origin(url) if url else None)
                repo = remote[0]
            if repo is None:
                say(f'#{number}: no repository known')
                continue
            wanted.setdefault(f'{repo}#{number}', {}).setdefault(' '.join(item.run.split()).lower(), item.run)
    if not wanted:
        return []
    cache, run, checks, cleared = _read_cache(project), gh or _run_gh(env), 0, []
    for key, commands in wanted.items():
        slug, _, issue = key.partition('#')
        if not _due(cache.get(key), now):
            say(f'{key}: checked lately')
            continue
        if checks >= MAX_CHECKS:
            say(f'{key}: left for the next time')
            continue
        checks += 1
        cache[key] = now.isoformat()
        state = run(['issue', 'view', issue, '--repo', slug, '--json', 'state', '--jq', '.state'])
        if state != 'CLOSED':
            say(f'{key}: {state.lower() if state else "not read"}')
            continue
        for command in commands.values():
            copies = _copies(files, '', command)
            if copies:
                cleared.append(f'{_drop_copies(root, project, copies)} (#{issue} closed)')
    if checks:
        fresh = {key: stamp for key, stamp in cache.items() if (seen := _stamp(stamp)) is not None
                 and not _stale(seen, now)}
        try:
            write_atomic(project / FILES_DIR / CACHE_FILE, json.dumps(fresh))
        except OSError:
            pass
    return cleared


def _stale(seen: datetime, now: datetime) -> bool:
    try:
        return now - seen > CACHE_KEEP
    except TypeError:
        return True


def clear_closed_quietly(root: Path, env: Mapping[str, str], now: datetime, gh: Gh | None = None) -> list[str]:
    """For the board: the same, and never an error from it (a board that fails over a GitHub read helps nobody)."""
    try:
        return clear_closed_issue_asks(root, env, now, gh=gh)
    except Exception:  # noqa: BLE001 - by design: nothing here may fail the board
        return []


def run_check_closed(root: Path, env: Mapping[str, str], now: datetime, gh: Gh | None = None,
                     origin: Origin | None = None) -> int:
    """`ask --check-closed`: the no-mod path, once. Why an ask stayed goes to stderr."""
    import sys
    cleared = clear_closed_issue_asks(root, env, now, gh=gh, origin=origin,
                                      note=lambda line: print(f'  {line}', file=sys.stderr))
    print('Cleared: ' + '; '.join(cleared) + '.' if cleared else 'No closed-issue ask.')
    return 0
