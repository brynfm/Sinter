"""A local list laid over its kind (j114, j493): machine.local.json under --machine <kind>, or a `local` list (a
--machine-file, its copy) naming a `base`. Objects merge, a given list replaces, `<key>_add` / `<key>_remove` edit the
kind's top-level lists; settings.permissions.deny adds to the kind's, a kind entry goes only by `deny_remove` (d201)."""
import json

from sinterlib.config import SETTINGS_REMOVE, Refusal, base_list, deep_merge, list_path, read_json
from sinterlib.machine_tokens import map_old_tokens
from sinterlib.placeholders import expand
from sinterlib.plugin_copies import PACKS

LIST_SUFFIXES = ('_add', '_remove')
DENY_REMOVE = 'deny_remove'  # settings.permissions.deny_remove: the one way a local list drops a kind's deny entry
DENY_WHOLE = ('permissions', 'permissions.deny')  # settings_remove keys that would drop a kind's deny lines at once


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
    _refuse_odd_settings(own, label)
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



def with_plugin_packs(machine: dict, kind_packs: list, own: dict, shared: dict) -> tuple[dict, tuple[str, ...]]:
    """An own `third_party` replaces the kind's, while the kind's plugin `false` still merges in: each pack the kind
    pairs with a plugin that ends up off, and the own list neither names nor drops (`third_party_remove`), comes along."""
    if 'third_party' not in own:
        return machine, ()
    enabled = deep_merge(shared, machine.get('settings', {})).get('enabledPlugins', {})
    dropped = [*own.get('third_party_remove', []), *machine['third_party']]
    added = tuple(pack for pack in kind_packs if pack in PACKS and pack not in dropped
                  and enabled.get(PACKS[pack]) is False
                  and f'enabledPlugins.{PACKS[pack]}' not in machine.get(SETTINGS_REMOVE, []))
    return ({**machine, 'third_party': [*machine['third_party'], *added]}, added) if added else (machine, ())


def _refuse_odd_settings(own: dict, label: str) -> None:
    """j493 N1, N2 (d203): own settings / settings.permissions no object would replace the kind's whole and its deny
    lines with it; settings_remove of permissions(.deny) would drop them all. Both refused: deny_remove drops a line."""
    settings = own.get('settings', {})
    permissions = settings.get('permissions', {}) if isinstance(settings, dict) else {}
    for key, value in (('settings', settings), ('settings.permissions', permissions)):
        if not isinstance(value, dict):
            raise Refusal(f'"{key}" in {label} is not a JSON object. Nothing was written.')
    remove = own.get(SETTINGS_REMOVE, [])
    for key in remove if isinstance(remove, list) else []:
        if key in DENY_WHOLE:
            raise Refusal(f'"{SETTINGS_REMOVE}" in {label} names "{key}": over a kind its deny lines go one by one, '
                          f'listed in "settings.permissions.{DENY_REMOVE}" (other permissions keys: name each in '
                          f'"{SETTINGS_REMOVE}"). Nothing was written.')


def refuse_kind_deny_dropped(ctx, own: dict, live, label: str) -> None:
    """j493 N3: adopt of settings.json's deny list `live` into `own` (the local list on top, `label`) refused while it
    lacks a kind line `own` does not drop by deny_remove: the merge would add it back, so the adopt never sticks."""
    if ctx.overlay_path != list_path(ctx):  # machine.local.json over machines/<kind>.json
        kind = read_json(list_path(ctx), 'The machine list')
    else:  # a based --machine-file's copy: its kind by its base
        kind = base_list(ctx.sinter, own.get('base'), label)[1]
    held = _permissions(map_old_tokens(kind)[0]).get('deny', [])
    removed = _permissions(own).get(DENY_REMOVE, [])
    lines = live if isinstance(live, list) else []
    dropped = [line for line in (held if _is_string_list(held) else [])
               if expand(line, ctx.values) not in lines and line not in removed]
    if dropped:
        raise Refusal(f'{label} lies over its kind, which adds back the deny line(s) '
                      f'{", ".join(json.dumps(line) for line in dropped)}: list them in "settings.permissions.'
                      f'{DENY_REMOVE}" there, then adopt again. Nothing was written.')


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
