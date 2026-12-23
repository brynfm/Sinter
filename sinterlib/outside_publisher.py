"""Who published each npm package of a source, as the registry records it: another one is security's to look at."""
from __future__ import annotations

import json
from typing import Any

from sinterlib.outside_scan import Flag, Tree, source_flag


def identity(record: Any) -> tuple[str, str, str] | None:
    """`_npmUser` of a version's record as (name, trusted publisher, its configuration), the last two '' for a person's own
    login; None where the record does not say it whole."""
    user = record.get('_npmUser') if isinstance(record, dict) else None
    if not isinstance(user, dict) or not _is_text(user.get('name')):
        return None
    if 'trustedPublisher' not in user:
        return user['name'], '', ''
    trusted = user['trustedPublisher']
    if not isinstance(trusted, dict) or not _is_text(trusted.get('id')) or not _is_text(trusted.get('oidcConfigId')):
        return None
    return user['name'], trusted['id'], trusted['oidcConfigId']


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def publisher_flags(old: Tree, new: Tree) -> list[Flag]:
    return [source_flag('owner', f'publisher of {name}: {json.dumps(before)} is now {json.dumps(after)}')
            for name, after in new.publishers.items() if after and (before := old.publishers.get(name)) and before != after]
