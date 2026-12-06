"""sinter.py clear-allow (j38): drop permissions.allow entries left from accepting prompts; stale ones take effect if a
managed-rules-only policy is ever lifted. Keeps what the machine list names. Plan first; --apply backs up, then writes."""
from datetime import datetime

from sinterlib import config, settings
from sinterlib.apply import write_bytes
from sinterlib.config import Refusal, posix


def clear(ctx, apply: bool, now: datetime) -> list[str]:
    path = ctx.claude / 'settings.json'
    live = settings.load(path)
    permissions = live.get('permissions', {})
    allow = permissions.get('allow', []) if isinstance(permissions, dict) else None
    named = config.desired_settings(ctx).get('permissions', {}).get('allow', [])
    if not isinstance(allow, list) or not isinstance(named, list):
        raise Refusal(f'permissions.allow is not a list: {posix(path)}. Nothing was written.')
    gone = [rule for rule in allow if rule not in named]
    if not gone:
        return [f'Nothing to clear: {len(allow)} allow rules, all named by the machine list.']
    lines = [f'  {rule}' for rule in gone]
    if not apply:
        return [f'Would remove {len(gone)} of {len(allow)} allow rules (--apply removes them, after a backup):', *lines]
    backup = path.with_name(f'settings.json.allow-backup-{now.strftime("%Y%m%d-%H%M%S")}')
    if backup.exists():
        raise Refusal(f'The backup already exists: {posix(backup)}. Nothing was written.')
    original = path.read_bytes()
    kept = [rule for rule in allow if rule in named]
    if kept:
        permissions['allow'] = kept
    else:
        del permissions['allow']
    text = settings.dump(live)
    write_bytes(backup, original)
    write_bytes(path, text)
    return [f'Removed {len(gone)} of {len(allow)} allow rules. Backup: {posix(backup)}', *lines]
