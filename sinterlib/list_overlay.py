"""A local list laid over its kind (j114, j493): machine.local.json under --machine <kind>, or a `local` list (a
--machine-file, its copy) naming a `base`. Objects merge, a given list replaces, `<key>_add` / `<key>_remove` edit the
kind's top-level lists; settings.permissions.deny adds to the kind's, a kind entry goes only by `deny_remove` (d201)."""
from sinterlib.config import SETTINGS_REMOVE, Refusal, deep_merge

LIST_SUFFIXES = ('_add', '_remove')
DENY_REMOVE = 'deny_remove'  # settings.permissions.deny_remove: the one way a local list drops a kind's deny entry


def _suffix_keys(data: dict) -> list[str]:
    return [key for key in data if key.endswith(LIST_SUFFIXES) and key != SETTINGS_REMOVE]


def _is_string_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _permissions(data: dict) -> dict:
    """`data`'s settings.permissions; {} when either is missing or no object."""
    settings = data.get('settings')
    found = settings.get('permissions') if isinstance(settings, dict) else None
    return found if isinstance(found, dict) else {}


def refuse_list_suffixes(machine: dict, label: str) -> None:
    """j114: list edits (`<key>_add`, `<key>_remove`, deny_remove) only in a local list laid over its kind."""
    nested = [f'settings.permissions.{DENY_REMOVE}'] if DENY_REMOVE in _permissions(machine) else []
    for key in _suffix_keys(machine) + nested:
        raise Refusal(f'"{key}" in {label}: only a local list laid over its kind takes `<key>_add` / `<key>_remove`; '
                      'a list given whole names every item itself. To keep additive keys, give this file a "base" '
                      'naming its kind, or put the list in machine.local.json beside sinter.py (with its "base") and '
                      'install with --machine <kind>.')


def apply_list_suffixes(kind: dict, own: dict, label: str) -> dict:
    """`own` (the local list) laid over `kind` (j114): objects merge, a list `own` gives replaces, then each
    `<key>_add` appends the items not yet there (kind order kept, added in given order), then `<key>_remove` drops
    the listed ones; the suffix keys are gone from the result. `<key>` must be a list of strings in `kind`."""
    plain = {key: value for key, value in own.items() if key not in _suffix_keys(own)}
    out = deep_merge(kind, plain)
    for suffix in LIST_SUFFIXES:  # all adds, then all removes: a remove wins over an add of the same item
        for key in _suffix_keys(own):
            if not key.endswith(suffix):
                continue
            target, items = key[:-len(suffix)], own[key]
            if not _is_string_list(items):
                raise Refusal(f'"{key}" in {label} must be a list of strings.')
            held = kind.get(target)
            if not _is_string_list(held):
                raise Refusal(f'"{key}" in {label}: "{target}" is not a list of strings in the machine list this one '
                              'lies over.')
            if not _is_string_list(out[target]):
                raise Refusal(f'"{target}" in {label} must be a list of strings to take "{key}".')
            if suffix == '_add':
                out[target] = [*out[target], *[item for item in dict.fromkeys(items) if item not in out[target]]]
            else:
                out[target] = [item for item in out[target] if item not in items]
    return _with_kind_deny(kind, own, out, label)


def _with_kind_deny(kind: dict, own: dict, out: dict, label: str) -> dict:
    """d201: own settings.permissions.deny adds to the kind's (kind order first, no duplicates), so a kind's deny line
    never goes quietly; settings.permissions.deny_remove drops the entries it names, and leaves the result."""
    mine = _permissions(own)
    if 'deny' not in mine and DENY_REMOVE not in mine:
        return out
    for key in ('deny', DENY_REMOVE):
        if not _is_string_list(mine.get(key, [])):
            raise Refusal(f'"settings.permissions.{key}" in {label} must be a list of strings.')
    held = _permissions(kind).get('deny', [])
    joined = dict.fromkeys([*(held if _is_string_list(held) else []), *mine.get('deny', [])])
    deny = [line for line in joined if line not in mine.get(DENY_REMOVE, [])]
    kept = {key: value for key, value in _permissions(out).items() if key != DENY_REMOVE}
    return {**out, 'settings': {**out['settings'], 'permissions': {**kept, 'deny': deny}}}
