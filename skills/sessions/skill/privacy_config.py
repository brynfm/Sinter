"""privacy.json writer and commit identity checks (j277; spec D6, Q1; plan P8).

Stdlib plus git_start, outside_hook_privacy (read_config) and privacy_scan (Matcher, terms); never imports a sessions
module.
privacy.json holds a public project identity only (D2: no names); a real identity lives in the repo's local git
config, accepted only with the local `sinter.privacy.realIdentity` flag (Q1, I8). git runs read and write `--local`
only."""

from __future__ import annotations

import json
import os
import re
import secrets
import stat
import tempfile
import unicodedata
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import git_start
from outside_hook_privacy import CONFIG, read_config
from privacy_scan import GENERIC_TERMS, Matcher, ScanFailed, matcher_of, term_forms

RESERVED_EMAIL_DOMAIN = 'example.invalid'  # RFC 2606 reserved: the identity's email reaches no one
REAL_IDENTITY_FLAG = 'sinter.privacy.realIdentity'
FALLBACK_SLUG = 'project'  # a name with no ASCII letter or digit
_GIT_VAR_DATE = re.compile(r'^(.*>)\s+\d+\s+[+-]\d{4}$')  # `git var GIT_AUTHOR_IDENT` adds `<epoch> <zone>`
_TRUE = frozenset({'true', 'yes', 'on', '1'})  # git's boolean spellings; anything else = flag off
_GIT_REPO_VARIABLES = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR')  # a hook's env must not redirect `root`


class IdentityMissing(Exception):
    """No privacy.json, or no `identity` {name, email} of strings in it: privacy is not on for the repo."""


# -- privacy.json (P8) -----------------------------------------------------------------------------------------------

def slug(name: str) -> str:
    """`name` as an email local part: ASCII letters and digits, lower case, other runs -> `-`."""
    ascii_text = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode('ascii').lower()
    return re.sub(r'[^a-z0-9]+', '-', ascii_text).strip('-') or FALLBACK_SLUG


def new_config(identity_name: str) -> dict[str, Any]:
    """A fresh P8 privacy.json: mode off, a random project id (names the project list), the public identity."""
    return {
        'version': 1,
        'mode': False,
        'id': secrets.token_hex(16),
        'identity': {'name': identity_name, 'email': f'{slug(identity_name)}@{RESERVED_EMAIL_DOMAIN}'},
        'owner_only': [],
        'shared': False,
        'allow': {'emails': [], 'binaries': [], 'paths': []},
        'private': [],
    }


def config_bytes(data: dict[str, Any]) -> bytes:
    """privacy.json's bytes as write_config writes them (UTF-8, LF): a planned change compares against these."""
    return (json.dumps(data, indent=2, ensure_ascii=False) + '\n').encode('utf-8')


def write_config(root: Path, data: dict[str, Any]) -> bytes:
    """Write `<root>/.claude/privacy.json` whole: text computed first (UTF-8, LF), a temp file in the same folder
    given `file_mode`, then os.replace, so a reader never sees half a file. Returns the bytes written. No fsync: a
    power cut can leave it unreadable, and an unreadable privacy.json fails closed (T4 review M4 ruling)."""
    path = Path(root) / CONFIG
    content = config_bytes(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = file_mode(path)
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix='.privacy.', suffix='.tmp')
    try:
        with os.fdopen(handle, 'wb') as temp:
            temp.write(content)
        os.chmod(temp_name, mode)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise
    return content


def file_mode(path: Path) -> int:
    """Mode for a file written over `path`: the old file's, else 0644 less the umask (mkstemp alone gives 0600 on
    POSIX, which would hide a tracked privacy.json from other users of a shared checkout: T4 review M4)."""
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        mask = os.umask(0)
        os.umask(mask)
        return 0o644 & ~mask


def _identity_pair(root: Path) -> tuple[str, str]:
    """(name, email) from `root`'s privacy.json. Absent or malformed identity -> IdentityMissing; an unreadable
    file -> ConfigUnreadable (callers fail closed)."""
    identity = (read_config(root) or {}).get('identity')
    if not isinstance(identity, dict) or not all(isinstance(identity.get(key), str) and identity[key]
                                                 for key in ('name', 'email')):
        raise IdentityMissing(f'{Path(root) / CONFIG}: no identity: turn privacy on again')
    return identity['name'], identity['email']


def config_identity(root: Path) -> str:
    """`Name <email>` from `root`'s privacy.json (as `_identity_pair`)."""
    name, email = _identity_pair(root)
    return f'{name} <{email}>'


# -- git identity (D6, Q1) -------------------------------------------------------------------------------------------

def _git_local(root: Path, *args: str) -> str | None:
    """`git config --local <args>` in `root` (starts nothing the folder names: `own`): stdout stripped; None = key not set
    (exit 1). Other failures -> ScanFailed (fail closed)."""
    env = {key: value for key, value in os.environ.items() if key.upper() not in _GIT_REPO_VARIABLES}
    try:
        done = git_start.git(root, 'config', '--local', *args, seconds=None, env=env, own=True)
    except OSError as error:
        raise ScanFailed(f'git did not run: {error}') from error
    if done.returncode == 1:
        return None
    if done.returncode != 0:
        first = (done.stderr.decode('utf-8', 'replace').strip().splitlines() or [f'exit {done.returncode}'])[0]
        raise ScanFailed(f'git config failed: {first}')
    return done.stdout.decode('utf-8', 'surrogateescape').strip()


def set_identity(root: Path) -> None:
    """D6 `on`: local `user.name`/`user.email` = privacy.json identity."""
    name, email = _identity_pair(root)
    _git_local(root, 'user.name', name)
    _git_local(root, 'user.email', email)


def real_identity(root: Path) -> str | None:
    """`Name <email>` from local git config when the local flag is true (Q1); else None."""
    flag = _git_local(root, '--get', REAL_IDENTITY_FLAG)
    if flag is None or flag.lower() not in _TRUE:
        return None
    name, email = _git_local(root, '--get', 'user.name'), _git_local(root, '--get', 'user.email')
    return f'{name} <{email}>' if name and email else None


def bare_identity(ident: str) -> str:
    """`Name <email>`: a `git var` ident's trailing `<epoch> <zone>` dropped."""
    text = ident.strip()
    dated = _GIT_VAR_DATE.match(text)
    return dated.group(1) if dated else text


def identity_ok(root: Path, ident: str) -> bool:
    """pre-commit/commit-msg (D6): `ident` equals the privacy.json identity or, flag set, the real pair exactly."""
    shown = bare_identity(ident)
    try:
        if shown == config_identity(root):
            return True
    except IdentityMissing:
        pass
    return shown == real_identity(root)


def identity_refused(ident: str, matcher: Matcher, terms: Sequence[tuple[str, str]],
                     accepted: str | None = None) -> bool:
    """pre-push, gate, landing (D6): True = `ident` holds a user-list name or a run-time term (generic terms leak
    nothing). `accepted` (the real pair, `real_identity(root)`) passes on an exact match only."""
    shown = bare_identity(ident)
    if accepted is not None and shown == bare_identity(accepted):
        return False
    if matcher.hits(shown):
        return True
    kept = [(kind, value) for kind, value in terms if value.strip().lower() not in GENERIC_TERMS]
    forms = [form for texts in term_forms(kept).values() for form in texts]
    return bool(forms) and bool(matcher_of(forms).hits(shown))
