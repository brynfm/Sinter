"""Rehearsal token file (spec install-from-link, Token; plan Task 10 M2): `%LOCALAPPDATA%\\sinter-rehearsal\\token`,
user-only ACL set while the file is still empty, content written after, then moved into place. The value is never
printed, logged or put in an exception message. Tools by System32 path, `run` and `env` injected (tests on any host).
"""
from __future__ import annotations

import getpass
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, Mapping

from acl import AclError, Run, restrict_to_user

TOKEN_FOLDER = 'sinter-rehearsal'
TOKEN_NAME = 'token'
STAGING_NAME = 'token.new'
PROMPT = 'Rehearsal token (input hidden): '


class TokenRefused(RuntimeError):
    """The token was not stored; the message never holds the value."""


def _stdin_is_console() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


def token_path(env: Mapping[str, str] = os.environ) -> Path:
    local = env.get('LOCALAPPDATA')
    if not local:
        raise TokenRefused('LOCALAPPDATA not set: no place for the token file')
    return Path(local) / TOKEN_FOLDER / TOKEN_NAME


def _restrict(path: Path, run: Run, env: Mapping[str, str], folder: bool) -> None:
    """Always the Windows ACL call (no platform branch): fakes in tests, icacls on the host."""
    restrict_to_user(path, run, env, platform='win32', folder=folder)


def store_token(read_secret: Callable[[str], str] = getpass.getpass, env: Mapping[str, str] = os.environ,
                run: Run = subprocess.run, isatty: Callable[[], bool] = _stdin_is_console) -> Path:
    """Hidden prompt -> token file. Order: empty `token.new` (O_EXCL) -> user-only ACL (failure deletes it) ->
    content -> replace `token`."""
    if not isatty():
        raise TokenRefused('no console: run store-token in a terminal (hidden prompt)')
    path = token_path(env)
    secret = read_secret(PROMPT).strip()
    if not secret:
        raise TokenRefused('empty token: nothing stored')
    content = _encode(secret)
    del secret
    folder = path.parent
    if not folder.exists():
        folder.mkdir(parents=True)
        try:
            _restrict(folder, run, env, folder=True)
        except (AclError, OSError) as error:
            folder.rmdir()
            raise TokenRefused(f'could not restrict {folder} to the current user: {error}') from None
    staging = folder / STAGING_NAME
    staging.unlink(missing_ok=True)  # left by an interrupted run; O_EXCL below makes a fresh one
    descriptor = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)
    os.close(descriptor)
    try:
        _restrict(staging, run, env, folder=False)
    except (AclError, OSError) as error:
        staging.unlink(missing_ok=True)
        raise TokenRefused(f'could not restrict {staging} to the current user: {error}') from None
    try:
        with open(staging, 'wb') as handle:
            handle.write(content)
        os.replace(staging, path)
    except OSError as error:
        staging.unlink(missing_ok=True)
        raise TokenRefused(f'could not write {path}: {error.strerror}') from None
    return path


def _encode(secret: str) -> bytes:
    """UTF-8 bytes. UnicodeError's `.object` holds the value: raised outside the handler, no __context__ carries it."""
    content = None
    try:
        content = secret.encode('utf-8')
    except UnicodeError:
        pass
    if content is None:
        raise TokenRefused('token holds characters UTF-8 cannot encode: nothing stored')
    return content


def read_token(env: Mapping[str, str] = os.environ) -> str | None:
    """Stored value, stripped; absent or empty -> None; not UTF-8 -> TokenRefused (no __context__: the decode
    error's `.object` holds the file bytes)."""
    try:
        data = token_path(env).read_bytes()
    except FileNotFoundError:
        return None
    text = None
    try:
        text = data.decode('utf-8')
    except UnicodeError:
        pass
    del data
    if text is None:
        raise TokenRefused('token file is not UTF-8: run store-token again')
    return text.strip() or None


def delete_token(env: Mapping[str, str] = os.environ) -> bool:
    """Token file (and any staging leftover) removed; the folder too when empty. True when a token was there."""
    path = token_path(env)
    existed = path.exists()
    path.unlink(missing_ok=True)
    path.with_name(STAGING_NAME).unlink(missing_ok=True)
    try:
        path.parent.rmdir()
    except OSError:
        pass
    return existed
