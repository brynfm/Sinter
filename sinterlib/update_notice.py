"""Whether a Sinter update waits, from the cache `sinter.py update --check` writes in the state folder. File reads
only: no process, no git, no network (session-start line, `sinter.py update --notice`, the extension's status item).

The clone's HEAD is read from its `.git` files. Hidden (None) unless the cache says forward with new commits (a
same-commit branch switch is no update to announce) or replaced, the cache is for the clone installed.json names, and
that clone's HEAD is still the one the check saw (a hand `git pull` since hides it). Any read error hides it.
skills/sessions/skill/sessions_sinter_update.py holds a copy (the sessions skill installs apart from sinterlib):
everything but `_state_folder` and the imports, kept equal by tests/test_update_notice.py."""
from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from pathlib import Path

from sinterlib import config, plan

CACHE = 'update-check.json'  # written by sinter.py update --check, beside installed.json
RECORD_KEYS = ('sinter', 'cide')  # installed.json: the clone's path; 'cide' = an old install's key (reader)
FORWARD = 'Sinter update available: {count} new (python sinter.py update)'
REPLACED = 'Sinter update available: a new history (python sinter.py update keeps your old line)'
FORWARD_TITLE = 'Update Sinter: {count} new changes from its source.'
REPLACED_TITLE = 'Update Sinter: its source has a new history; your old one is kept.'
DETAIL = ('Reinstalls Sinter where this clone installed it. Open sessions keep the old files until you reload. '
          'Undo: python sinter.py rollback --apply.')
SHA = re.compile(r'[0-9a-f]{40}([0-9a-f]{24})?')
REF = re.compile(r'refs/[^\s]+')
REF_HOPS = 5  # a symbolic ref pointing at another: followed this far, then given up


def _state_folder(env: Mapping[str, str]) -> Path:
    """The install record's folder, where update --check writes its cache (update_check.cache_path)."""
    return plan.record_path(config.config_dir(env)).parent


def update_notice(env: Mapping[str, str]) -> dict | None:
    """`{'class', 'incoming', 'target', 'line', 'title', 'detail'}` while an update waits for the installed clone as it
    stands, else None. `line`: the board's (names the command); `title`/`detail`: the confirm's plain text."""
    try:
        state = _state_folder(env)
        installed = _installed(state)
        cache = json.loads((state / CACHE).read_text(encoding='utf-8'))
        if not isinstance(cache, dict) or installed is None or not _same(cache['clone'], installed):
            return None
        kind, incoming, target = cache['class'], cache['incoming'], cache['target']
        if not isinstance(target, str) or not SHA.fullmatch(target):
            return None
        if kind == 'forward' and isinstance(incoming, int) and not isinstance(incoming, bool) and incoming >= 1:
            line, title = FORWARD.format(count=incoming), FORWARD_TITLE.format(count=incoming)
        elif kind == 'replaced':
            line, title = REPLACED, REPLACED_TITLE
        else:
            return None
        head = _head(installed)
        if head is None or head != cache['head']:
            return None
        return {'class': kind, 'incoming': incoming, 'target': target, 'line': line, 'title': title, 'detail': DETAIL}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _installed(state: Path) -> Path | None:
    """The clone installed.json names; None without a record or a path in it."""
    record = json.loads((state / 'installed.json').read_text(encoding='utf-8'))
    if not isinstance(record, dict):
        return None
    value = next((record[key] for key in RECORD_KEYS if key in record), None)
    return Path(value) if isinstance(value, str) and value else None


def _same(one: str | Path, other: str | Path) -> bool:
    return os.path.normcase(str(Path(one).resolve())) == os.path.normcase(str(Path(other).resolve()))


def _git_dirs(clone: Path) -> tuple[Path, Path]:
    """(gitdir, common dir): `.git` as a folder, or a file `gitdir: <path>` (a worktree; its `commondir` file names the
    folder holding refs and packed-refs)."""
    dot_git = clone / '.git'
    if dot_git.is_dir():
        return dot_git, dot_git
    text = dot_git.read_text(encoding='utf-8').strip()
    if not text.startswith('gitdir:'):
        raise ValueError('no gitdir line')
    gitdir = Path(text[len('gitdir:'):].strip())
    gitdir = gitdir if gitdir.is_absolute() else clone / gitdir
    common_file = gitdir / 'commondir'
    if not common_file.is_file():
        return gitdir, gitdir
    common = Path(common_file.read_text(encoding='utf-8').strip())
    return gitdir, common if common.is_absolute() else gitdir / common


def _head(clone: Path) -> str | None:
    """The commit the clone's HEAD names, read from files: HEAD -> a loose ref (gitdir, then common) or packed-refs."""
    gitdir, common = _git_dirs(clone)
    value = (gitdir / 'HEAD').read_text(encoding='utf-8').strip()
    for _ in range(REF_HOPS):
        if SHA.fullmatch(value):
            return value
        if not value.startswith('ref:'):
            return None
        ref = value[len('ref:'):].strip()
        if not REF.fullmatch(ref) or '..' in ref:
            return None
        loose = next((folder / ref for folder in (gitdir, common) if (folder / ref).is_file()), None)
        value = loose.read_text(encoding='utf-8').strip() if loose is not None else _packed(common, ref)
    return None


def _packed(common: Path, ref: str) -> str:
    """The sha packed-refs records for `ref`; '' when it has none (or no packed-refs)."""
    packed = common / 'packed-refs'
    if not packed.is_file():
        return ''
    for line in packed.read_text(encoding='utf-8').splitlines():
        parts = line.split(' ', 1)
        if len(parts) == 2 and not line.startswith(('#', '^')) and parts[1].strip() == ref:
            return parts[0].strip()
    return ''
