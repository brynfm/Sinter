"""Select the managed evidence for a private Pi run (j456, D23).

Read each document once. A lower source cannot ask to merge itself into a higher policy.
Only the deny rules and the selection facts survive parsing. Do not cache or log a policy.
See docs/knowledge/claude-code-managed-settings.md.
"""
from __future__ import annotations

import json
import os
import plistlib
import stat
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from privacy_policy_native import read_policy
import privacy_sandbox

MANAGED_ONLY = 'allowManagedPermissionRulesOnly'
BEHAVIOR = 'managedSourcesBehavior'
INHERIT = 'wslInheritsWindowsSettings'
MAX_BYTES = 1024 * 1024
PLATFORM = sys.platform


class Uncertain(ValueError):
    """No policy values or machine paths in the error."""


@dataclass(frozen=True)
class Evidence:
    source: str
    policy: bool
    behavior: str | None
    locked: bool
    deny: tuple[str, ...]


class _Unique(dict):
    def __setitem__(self, key: str, value: Any) -> None:
        if key in self:
            raise Uncertain()
        super().__setitem__(key, value)


def _reject(_: str) -> None:
    raise Uncertain()


def _boolean(value: object) -> bool:
    if type(value) is bool:
        return bool(value)
    if value in ('true', 'false'):
        return value == 'true'
    raise Uncertain()


def _rules(settings: dict) -> tuple[str, ...]:
    permissions = settings.get('permissions', {})
    if not isinstance(permissions, dict):
        raise Uncertain()
    deny = permissions.get('deny', [])
    if not isinstance(deny, list) or not all(isinstance(rule, str) for rule in deny):
        raise Uncertain()
    return tuple(deny)


def _decode(raw: str | bytes, *, plist: bool = False) -> dict:
    if len(raw) > MAX_BYTES:
        raise Uncertain()
    if plist:
        if not isinstance(raw, bytes):
            raise Uncertain()
        data = plistlib.loads(raw, dict_type=_Unique)
    else:
        text = raw.decode('utf-8-sig') if isinstance(raw, bytes) else raw
        data = json.loads(text, object_pairs_hook=privacy_sandbox._unique_object, parse_constant=_reject)
    if not isinstance(data, dict):
        raise Uncertain()
    return data


def _file(path: Path) -> dict | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise Uncertain()
    with path.open('rb') as stream:
        return _decode(stream.read(MAX_BYTES + 1))


def user_rules(path: Path) -> tuple[str, ...]:
    """Invalid or missing user evidence never supplies a deny."""
    try:
        return _rules(_file(path) or {})
    except (OSError, ValueError, RecursionError):
        return ()


def _evidence(source: str, data: dict) -> Evidence:
    if data.get('policyHelper') is not None:
        raise Uncertain()  # dynamic rules can replace these settings. Never run a policy helper here.
    behavior = data.get(BEHAVIOR)
    if behavior not in (None, 'merge', 'first-wins'):
        raise Uncertain()
    # A null removes a key. Quoted Booleans count. Never infer false from a malformed restrictive value.
    lock = data.get(MANAGED_ONLY)
    policy = any(value is not None and key not in (BEHAVIOR, INHERIT) for key, value in data.items())
    return Evidence(source, policy, behavior, False if lock is None else _boolean(lock), _rules(data))


def _files(paths: list[Path]) -> list[Evidence]:
    result = []
    for path in paths:
        data = _file(path)
        if data is not None:
            result.append(_evidence(str(path), data))
    return result


def _native(scope: Literal['HKLM', 'HKCU', 'MDM']) -> list[Evidence]:
    raw = read_policy(scope)
    if raw is None:
        return []
    if scope != 'MDM' and not isinstance(raw, str):
        raise Uncertain()
    data = _decode(raw, plist=scope == 'MDM')
    if scope == 'MDM':
        # The file-based sandbox check cannot see macOS managed preferences.
        sandbox = data.get('sandbox', {})
        if not isinstance(sandbox, dict) or _boolean(sandbox.get('enabled', False)):
            raise Uncertain()
    return [_evidence(scope, data)]


def _select(tiers: list[list[Evidence]]) -> list[Evidence]:
    """First eligible admin source controls merging. File fragments together form one source."""
    mode = None
    selected: list[Evidence] = []
    for tier in tiers:
        policy = any(item.policy for item in tier)
        modes = {item.behavior for item in tier if item.behavior is not None}
        if len(modes) > 1:
            raise Uncertain()  # never use a disputed file-order decision to expand the accepted rules
        if mode is None and (modes or policy):
            mode = next(iter(modes), 'first-wins')
        if policy and (not selected or mode == 'merge'):
            selected.extend(tier)
    return selected


def _native_linux() -> bool:
    """WSL may inherit a Windows administrator policy that Linux paths cannot establish."""
    if any(os.environ.get(key) for key in ('WSL_DISTRO_NAME', 'WSL_INTEROP')):
        return False
    uname = getattr(os, 'uname', None)
    if uname is None:
        return False
    system = uname()
    kernel = (system.release + ' ' + system.version).lower()
    return system.sysname == 'Linux' and 'microsoft' not in kernel and 'wsl' not in kernel


def selections(settings: Path) -> Iterator[list[Evidence]]:
    """Prove both cases when the caller may or may not be using a cached server policy.
    No policy payloads are retained after the check. Never query a lower user registry to repair
    missing evidence in a higher policy.
    """
    try:
        if PLATFORM.startswith('linux') and not _native_linux():
            raise Uncertain()
        *files, remote = privacy_sandbox.managed_scope_files(settings.parent)
        server = _files([remote])
        fixed: list[list[Evidence]] = []
        if PLATFORM == 'win32':
            fixed.append(_native('HKLM'))
        elif PLATFORM == 'darwin':
            fixed.append(_native('MDM'))
        elif not PLATFORM.startswith('linux'):
            raise Uncertain()
        fixed.append(_files(files))
        if server and (server[0].policy or server[0].behavior):
            cached = _select([server, *fixed])
            uncached = _select(fixed)
            if cached != uncached:
                yield cached
        selected = _select(fixed)
        if not selected and PLATFORM == 'win32':
            # A host's restrictive parent policy can exclude HKCU. Never depend on that fallback alone.
            fallback = _select([_native('HKCU')])
            if fallback:
                yield fallback
        yield selected
        return
    except Exception:
        pass
    # OS and plist decoders can include payloads in their errors. Do not chain them.
    raise Uncertain()
