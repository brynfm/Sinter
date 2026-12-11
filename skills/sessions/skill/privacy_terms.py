"""Run-time terms for the privacy scanner (j277; spec D11): this machine's user, host, home, global git identity,
remote URLs and (publish only) their owners. Stdlib only; privacy_scan re-exports every public name."""
from __future__ import annotations

import os
import re
import socket
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

GENERIC_TERMS = frozenset({'root', 'user', 'admin', 'administrator', 'localhost', 'runner'})  # leak nothing
# Mail hosts anyone uses, and reserved names (RFC 2606): their domain says nothing about the owner.
PUBLIC_MAIL_HOSTS = frozenset({'gmail.com', 'googlemail.com', 'outlook.com', 'hotmail.com', 'live.com', 'msn.com',
                               'yahoo.com', 'icloud.com', 'me.com', 'mac.com', 'aol.com', 'proton.me',
                               'protonmail.com', 'pm.me', 'gmx.com', 'gmx.net', 'gmx.de', 'web.de', 'mail.com',
                               'yandex.com', 'yandex.ru', 'zoho.com', 'fastmail.com', 'hey.com',
                               'users.noreply.github.com', 'example.com', 'example.net', 'example.org'})
RESERVED_SUFFIXES = ('.invalid', '.example', '.test', '.localhost')
_SCHEME = re.compile(r'[a-z][a-z0-9+.-]*://')
_SCP = re.compile(r'(?:[^/@:]+@)?([^/:]{2,}):')  # git@host:path; one letter before `:` is a Windows drive


class ScanFailed(Exception):
    """git could not be read: callers refuse (fail closed)."""


def normalise_url(url: str) -> str:
    """One form per remote (j205), so two spellings of one repo compare equal: lowercase; no scheme, no user info
    (`git@`, `user:token@`); scp form `git@host:path` -> `host/path`; no trailing `/` or `.git`."""
    text = url.strip().lower()
    scheme = _SCHEME.match(text)
    if scheme:
        text = re.sub(r'^[^/]*@', '', text[scheme.end():])
    else:
        scp = _SCP.match(text)
        if scp:
            text = f'{scp.group(1)}/{text[scp.end():]}'
    return text.rstrip('/').removesuffix('.git').rstrip('/')


def _url_owner(normalised: str) -> str:
    """The owner login of a host URL (`github.com/<owner>/<repo>`); none for a local path."""
    parts = normalised.split('/')
    host_like = re.fullmatch(r'[a-z0-9.-]+\.[a-z0-9-]+(:[0-9]+)?', parts[0]) is not None
    return parts[1] if host_like and len(parts) >= 3 else ''


def _global_config(repo: Path, key: str) -> list[str]:
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_EXTERNAL_DIFF')}
    try:
        done = subprocess.run(['git', 'config', '--global', '--includes', '--get-all', key], cwd=repo,
                              capture_output=True, env=env)
    except OSError as error:
        raise ScanFailed(f'git did not run: {error}') from error
    if done.returncode not in (0, 1):
        first = (done.stderr.decode('utf-8', 'replace').strip().splitlines() or [f'exit {done.returncode}'])[0]
        raise ScanFailed(f'git config failed: {first}')
    return [line.strip() for line in done.stdout.decode('utf-8', 'surrogateescape').splitlines()]


def run_time_terms(env: Mapping[str, str], repo: Path, urls: list[str], *,
                   owner_terms: bool) -> list[tuple[str, str]]:
    """(kind, text): this machine's user, host, home (both slash forms), global git name, email and the email's
    domain (not a public mail host), each URL and, with `owner_terms` (publish only, D4), its owner. Empty values
    dropped; GENERIC_TERMS and a publish identity are the caller's to drop."""
    found: list[tuple[str, str]] = []
    backslash = chr(92)

    def add(kind: str, value: str) -> None:
        value = value.strip()
        if value and (kind, value.lower()) not in {(known, text.lower()) for known, text in found}:
            found.append((kind, value))

    for key in ('USERNAME', 'USER'):
        add('user name', env.get(key, ''))
    for key in ('COMPUTERNAME', 'HOSTNAME'):
        add('host name', env.get(key, ''))
    add('host name', socket.gethostname())  # HOSTNAME is seldom exported on Linux
    for key in ('USERPROFILE', 'HOME'):
        home = env.get(key, '').rstrip('/' + backslash)
        if home and not re.fullmatch(r'[A-Za-z]:', home):  # a bare root or drive is no one's home
            add('home path', home.replace(backslash, '/'))
            add('home path', home.replace('/', backslash))
    for value in _global_config(repo, 'user.name'):
        add('git name', value)
    for value in _global_config(repo, 'user.email'):
        add('git email', value)
        domain = value.strip().rpartition('@')[2].lower()
        if '@' in value and domain not in PUBLIC_MAIL_HOSTS and not domain.endswith(RESERVED_SUFFIXES):
            add('git email domain', domain)  # the domain alone (a work domain) is the owner's too
    for url in urls:
        normalised = normalise_url(url)
        add('url', normalised)
        if owner_terms:
            add('url owner', _url_owner(normalised))
    return found


def term_forms(terms: Sequence[tuple[str, str]]) -> dict[str, list[str]]:
    """kind -> entry texts: 6+ chars (or a leading `!`/`~`/`-`) a substring (`~`), inside longer words too; shorter
    a token."""
    by_kind: dict[str, list[str]] = {}
    for kind, value in terms:
        if value:
            by_kind.setdefault(kind, []).append(f'~{value}' if len(value) >= 6 or value[0] in '!~-' else value)
    return by_kind
