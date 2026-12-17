"""j325 S1 T22. Check refreshes the guard paths list. The text board only reads the caller's project and store."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path

import outside_hook_core as core
import outside_hook_privacy as privacy
import outside_hook_store as reader
import privacy_sandbox
import sessions_trust_change as change
import sessions_trust_floor as floor
from sessions_base import config_root


# Honour verdicts can contain absolute paths, SIDs, error messages and arbitrary store.json values.
# Only fixed descriptions belong on the board. Keep the store reader as the sole judge.
_ELEVATION_REASONS = ('UAC is off', 'admins elevate without a prompt', 'caller already elevated',
                      'built-in Administrator without admin approval mode', 'EnableLUA unreadable',
                      'ConsentPromptBehaviorAdmin unreadable', 'elevation settings unreadable', 'passwordless sudo',
                      'sudo ticket shared across terminals or unknown', 'store.json missing', 'no /usr/bin/sudo')


def _reason(why: str) -> str:
    for phrase in _ELEVATION_REASONS:
        if why.startswith(phrase):
            return phrase
    for phrase in ('reparse point', 'symlink', 'group or other may write', 'ACL unreadable', 'unknown ACE type',
                   'attributes unreadable', 'store folder ACL inherits from its parent', 'not an absolute path'):
        if phrase in why:
            return phrase
    if 'owner ' in why:
        return 'untrusted owner'
    if ' holds ' in why:
        return 'unsafe permissions'
    return 'store permissions or elevation could not be verified'


def _state() -> tuple[Path | None, str, str | None]:
    try:
        root = privacy.STORE_ROOT_OF(floor.PLATFORM)
    except Exception:  # as current_store: known-folder lookup failed, never fall back to a user-supplied path
        return None, 'untrusted', 'location unavailable'
    try:
        state, why = reader.store_state(root, floor.PLATFORM)
    except (OSError, ValueError, RecursionError):
        return root, 'untrusted', 'store check unavailable'
    return root, state, _reason(why or '') if state == 'untrusted' else None


def _helper(root: Path, config: Path) -> str:
    platform = floor.PLATFORM
    try:
        release = change.recorded_helper_hash(core.state_dir(config) / 'installed.json', platform)
    except RecursionError:
        return 'unreadable release record'
    if release is None:
        return 'no recorded release hash'
    helper, sidecar = root / change.helper_name(platform), root / 'helper.sha256'
    for path in (helper, sidecar):
        if not privacy.is_present(path):
            return 'helper or helper.sha256 missing'
        if reader.honour_verdict(path, 'file', platform) is not None:
            return 'file not trusted'
    try:
        digest = hashlib.sha256(helper.read_bytes()).hexdigest()
        recorded = sidecar.read_text(encoding='ascii').strip()
    except (OSError, ValueError):
        return 'unreadable'
    if digest != recorded:
        return 'hash differs from helper.sha256'
    return 'hash matches recorded release' if digest == release else 'hash differs from recorded release'


def store_check_lines(env: Mapping[str, str]) -> list[str]:
    """Advisories for check. The plugin setting cannot prove a running mod or its version."""
    config = config_root(env)
    root, state, why = _state()
    lines = [f'store: {state}' + (f' ({why})' if why else '')]
    if root is not None and state == 'trusted':
        lines.append('elevation: prompt required')
        lines.append('helper: ' + _helper(root, config))
    elif why and why in _ELEVATION_REASONS:
        lines.append('elevation: ' + why)
    else:
        lines.append('elevation: not checked')
    try:
        written = json.loads(floor.write_guard_paths(env).read_text(encoding='utf-8'))
    except (OSError, ValueError, RecursionError):
        lines.append('guard paths: refresh failed')
    else:
        lines.append('guard paths: refreshed')
        marked = written.get('marked') if isinstance(written, dict) else None
        if not isinstance(marked, list) or not marked:  # review part 2 G6: as written; Sinter state entries are no marks
            lines.append('guard paths have no entries: no path marked private')
    if not _guard_enabled(config):
        lines.append('guard off: guard mod not enabled')
    return lines


def _guard_enabled(config: Path) -> bool:
    """The first file naming the guard decides: managed settings (the admin kit enables it there) before the user's."""
    ids = ('guard@sinter-mods', 'guard@cide-mods')
    try:
        managed = privacy_sandbox.managed_scope_files(config)
    except OSError:  # a drop-in folder present but unreadable: its value unknown, the user file alone
        managed = []
    for path in [*managed, config / 'settings.json']:
        settings = reader._parsed(path)
        plugins = settings.get('enabledPlugins') if settings else None
        if isinstance(plugins, dict) and any(key in plugins for key in ids):
            return any(plugins.get(key) is True for key in ids)
    return False


def board_store_lines(env: Mapping[str, str], *, project: Path | None = None) -> list[str]:
    """One local count or warning. Never refresh the guard list or enumerate other projects' configs."""
    root, state, why = _state()
    if state == 'untrusted':
        return ['store ignored: ' + (why or 'store check unavailable')]
    view: privacy.StoreView = (reader.open_store(root, floor.PLATFORM) if root is not None and state == 'trusted'
                               else privacy.NoTrustedStore('absent'))
    try:
        count = len(floor.unconfirmed(project if project is not None else Path.cwd(), view))
    except (privacy.ConfigUnreadable, OSError, ValueError, RecursionError):
        return ['marks unreadable: treated as restricted']
    plural = 's' if count != 1 else ''
    if count and state != 'trusted' and floor.helper_not_built():  # no verb can confirm them: say why, once
        return [f'{count} mark{plural} restricted: {change.HELPER_ABSENT}']
    return [f'{count} mark{plural} unconfirmed'] if count else []
