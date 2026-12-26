"""The entries Sinter owns in settings.json: found, read, written and removed, all else left alone."""
import json
import re
from dataclasses import dataclass
from pathlib import Path

from sinterlib.config import Refusal, posix

MISSING = object()

# CIDE #20: Claude Code lists each session's scratchpad here (<temp>/claude[-uid]/<project>/<session>/scratchpad).
# Per session and temporary, never machine configuration: not read (never drift, never adopted), kept on a write.
SESSION_PATHS = {('permissions', 'additionalDirectories')}
_SCRATCHPAD = re.compile(r'(^|/)claude(-\d+)?/[^/]+/[^/]+/scratchpad/?$')


# Lists a person fills too: `<name>[<item>]` as the last key is one item of Sinter's there, the rest is never touched.
ITEM_LISTS = {('sandbox', 'filesystem', 'allowWrite'), ('permissions', 'additionalDirectories')}


def _listed_item(path: tuple) -> tuple[tuple, str] | None:
    """(the list's own path, Sinter's item) of a `<name>[<item>]` path, else None."""
    name, bracket, item = str(path[-1]).partition('[')
    listed = (*path[:-1], name)
    return (listed, item[:-1]) if bracket and item.endswith(']') and listed in ITEM_LISTS else None


def is_shared_list(path: tuple) -> bool:
    return tuple(path) in ITEM_LISTS


def whole_list(path: tuple) -> str | None:
    """The entry id of the list a `<name>[<item>]` path is one item of, else None."""
    one = _listed_item(tuple(path))
    return '.'.join(one[0]) if one else None


def _scratchpad(item) -> bool:
    return isinstance(item, str) and bool(_SCRATCHPAD.search(item.replace('\\', '/')))


@dataclass(frozen=True)
class Entry:
    id: str
    path: tuple  # key path; a hook: ('hooks', event, matcher, command)
    value: object
    hook: bool = False


def owned(desired: dict) -> dict:
    """Entry id -> Entry: each leaf Sinter names, and each of its hook entries (identified by command)."""
    out = {}

    def walk(node: dict, path: tuple):
        for key, value in node.items():
            if not path and key == 'hooks':
                for event, groups in value.items():
                    for group in groups:
                        for hook in group.get('hooks', []):
                            matcher = group.get('matcher', '')
                            entry = Entry(f'hooks.{event}.{matcher}:{hook["command"]}',
                                          ('hooks', event, matcher, hook['command']), hook, True)
                            out[entry.id] = entry
            elif isinstance(value, dict) and value:
                walk(value, path + (key,))
            elif value is None:  # None means "absent" to plan and apply: a null leaf would add, or remove, forever
                raise Refusal(f'Settings entry {".".join(path + (key,))} is null: Sinter cannot own a null. '
                              'Give it a value or remove the key.')
            else:
                entry = Entry('.'.join(path + (key,)), path + (key,), value)
                out[entry.id] = entry

    walk(desired, ())
    return out


def _group(settings: dict, event: str, matcher: str, create: bool):
    groups = settings.setdefault('hooks', {}).setdefault(event, []) if create else \
        settings.get('hooks', {}).get(event, [])
    for group in groups:
        if group.get('matcher', '') == matcher:
            return group
    if not create:
        return None
    group = ({'matcher': matcher} if matcher else {}) | {'hooks': []}
    groups.append(group)
    return group


def read(settings: dict, entry: Entry):
    if entry.hook:
        group = _group(settings, entry.path[1], entry.path[2], False)
        hooks = group.get('hooks', []) if group else []
        return next((hook for hook in hooks if hook.get('command') == entry.path[3]), MISSING)
    one = _listed_item(entry.path)
    node = settings
    for key in one[0] if one else entry.path:
        if not isinstance(node, dict) or key not in node:
            return MISSING
        node = node[key]
    if one:
        return one[1] if isinstance(node, list) and one[1] in node else MISSING
    if entry.path in SESSION_PATHS and isinstance(node, list):
        return [item for item in node if not _scratchpad(item)]
    return node


def write(settings: dict, entry: Entry, value):
    if entry.hook:
        hooks = _group(settings, entry.path[1], entry.path[2], True).setdefault('hooks', [])
        for index, hook in enumerate(hooks):
            if hook.get('command') == entry.path[3]:
                hooks[index] = value
                return
        hooks.append(value)
        return
    node = settings
    for key in entry.path[:-1]:
        if not isinstance(node.get(key), dict):
            node[key] = {}
        node = node[key]
    if one := _listed_item(entry.path):
        held = node.get(one[0][-1])
        held = held if isinstance(held, list) else []
        node[one[0][-1]] = held if one[1] in held else [*held, one[1]]
        return
    if entry.path in SESSION_PATHS and isinstance(value, list) and isinstance(node.get(entry.path[-1]), list):
        value = value + [item for item in node[entry.path[-1]] if _scratchpad(item) and item not in value]
    node[entry.path[-1]] = value


def remove(settings: dict, entry: Entry):
    if entry.hook:
        event = entry.path[1]
        group = _group(settings, event, entry.path[2], False)
        if group is None:
            return
        group['hooks'] = [hook for hook in group.get('hooks', []) if hook.get('command') != entry.path[3]]
        settings['hooks'][event] = [each for each in settings['hooks'][event] if each.get('hooks')]
        if not settings['hooks'][event]:
            del settings['hooks'][event]
        if not settings['hooks']:
            del settings['hooks']
        return
    chain = [settings]
    for key in entry.path[:-1]:
        node = chain[-1].get(key)
        if not isinstance(node, dict):
            return
        chain.append(node)
    one = _listed_item(entry.path)
    if one is None:
        chain[-1].pop(entry.path[-1], None)
    elif isinstance(held := chain[-1].get(one[0][-1]), list):
        chain[-1][one[0][-1]] = [item for item in held if item != one[1]]
        if not chain[-1][one[0][-1]]:
            del chain[-1][one[0][-1]]
    for depth in range(len(chain) - 1, 0, -1):  # prune objects left empty
        if not chain[depth]:
            del chain[depth - 1][entry.path[depth - 1]]


def retired(settings: dict, commands: list) -> list:
    found = []
    for event, groups in settings.get('hooks', {}).items():
        for group in groups:
            for hook in group.get('hooks', []):
                if hook.get('command') in commands:
                    matcher = group.get('matcher', '')
                    found.append(Entry(f'hooks.{event}.{matcher}:{hook["command"]}',
                                       ('hooks', event, matcher, hook['command']), hook, True))
    return found


def load(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as error:
        raise Refusal(f'The settings file cannot be read: {posix(path)} ({error}). Nothing was written.') from None
    if not isinstance(data, dict):
        raise Refusal(f'The settings file is not a JSON object: {posix(path)}. Nothing was written.')
    return data


def dump(settings: dict) -> bytes:
    return (json.dumps(settings, indent=2, ensure_ascii=False) + '\n').encode('utf-8')
