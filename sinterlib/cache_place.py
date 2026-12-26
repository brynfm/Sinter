"""One folder for tool caches where Claude Code sandboxes Bash: a list's `cache`, turned into user settings.

The sandbox hides or locks the home folder, so uv, pip and npm fail on `~/.cache` and each retry asks. Only user or
managed settings may set XDG_*, hence no project file."""
import json
import os
from pathlib import Path

from sinterlib.placeholders import expand
from sinterlib.rule_assembly import SANDBOX_RULE

KEY = 'cache'  # a list's cache folder; false = Sinter sets none
ACCESS_KEY = 'cache_access'
# commands: sandboxed commands alone may write there; folder: Claude's file tools too (additionalDirectories). Wider
# only where `commands` leaves the folder unreadable under blockReadsOutsideWorkingDirectories.
ACCESS = {'commands': ('sandbox', 'filesystem', 'allowWrite'), 'folder': ('permissions', 'additionalDirectories')}
ACCESS_DEFAULT = 'commands'
VARIABLE = 'XDG_CACHE_HOME'
NO_ROOT = ('Tool caches: no folder set, since no projects folder is named; sandboxed commands then keep them in your '
           'home folder, where they fail or ask. Install with --root "<your projects folder>", or put "cache": false in '
           'your machine list.')


def _mapping(value) -> dict:
    return value if isinstance(value, dict) else {}


def _sandboxed(ctx) -> bool:
    """A full Claude install with the sandbox rule: where a cache folder is Sinter's to set."""
    from sinterlib import config  # here: config imports this module
    return ctx.harness == config.CLAUDE and not config.files_only(ctx) and SANDBOX_RULE in ctx.machine.get('rules', [])


def _switched_off(ctx) -> bool:
    """`cache` false, or the variable, its access or an object around either in `settings_remove`: one without the other
    serves nothing."""
    removed = ctx.machine.get('settings_remove', [])
    parts = [f'env.{VARIABLE}.', '.'.join(ACCESS.get(ctx.machine.get(ACCESS_KEY), ACCESS[ACCESS_DEFAULT])) + '.']
    return ctx.machine.get(KEY) is False or isinstance(removed, list) and any(
        part.startswith(f'{key}.') for part in parts for key in removed)


def _named_root(ctx) -> bool:
    from sinterlib import config  # here: config imports this module
    return ctx.root_source != f'the default {config.ROOT_DEFAULT}'


def _persons_env(ctx) -> dict:
    """The person's own variables, those Sinter recorded left out: they stay theirs, never written or removed."""
    from sinterlib import plan  # here: plan imports config, config this module
    try:
        live = _mapping(json.loads((ctx.claude / 'settings.json').read_text(encoding='utf-8-sig'))).get('env')
    except (OSError, ValueError):
        return {}
    recorded = _mapping(plan.load_record(ctx.data).settings)
    return {name: value for name, value in _mapping(live).items() if f'env.{name}' not in recorded}


def _default(ctx) -> str | None:
    """The folder where nobody names one: none without a named projects folder (the default one lies in home)."""
    return f'{ctx.values["root"].rstrip("/")}/.cache' if _named_root(ctx) else None


def _listed(ctx):
    return ctx.machine.get(KEY, _mapping(_mapping(ctx.machine.get('settings')).get('env')).get(VARIABLE))


def _theirs(ctx) -> str | None:
    """The cache place in the person's own settings, where no list names one. One equal to the default is taken as
    Sinter's: a stopped install wrote it before its record."""
    live = _persons_env(ctx).get(VARIABLE)
    return live if _listed(ctx) is None and live != _default(ctx) else None


def folder(ctx) -> str | None:
    """The cache folder this install sets, or None. First of: the list's `cache`, its own XDG_CACHE_HOME, the one
    already in the person's settings, `<projects folder>/.cache`."""
    from sinterlib import config  # here: config imports this module
    if not _sandboxed(ctx) or _switched_off(ctx):
        return None
    own, theirs = _listed(ctx), _theirs(ctx)
    if theirs is not None:
        return theirs if isinstance(theirs, str) and config.ABSOLUTE.match(theirs) and not _too_wide(ctx, theirs) \
            else None
    if own is None:
        return _default(ctx)
    path = expand(own, ctx.values).replace('\\', '/').rstrip('/') if isinstance(own, str) else ''
    if not config.ABSOLUTE.match(path + '/') or _too_wide(ctx, path):
        raise config.Refusal(f'"{KEY}" (or {VARIABLE}) in {config.context_list_label(ctx)} must be the whole path of a '
                             'folder for caches alone, or false: not a disk, nor your home, projects or Claude folder or '
                             'one above them. Nothing was written.')
    return path


def _too_wide(ctx, path: str) -> bool:
    """Every sandboxed command may write there: a disk's root, or a folder holding home, the projects or the config."""
    from sinterlib import config  # here: config imports this module
    path = path.replace('\\', '/').rstrip('/')
    if not path or path.endswith(':'):
        return True
    kept = [ctx.values['home'], ctx.values['root'], config.posix(ctx.claude), _token_folder(ctx)]
    return any(f'{each.rstrip("/")}/'.casefold().startswith(f'{path}/'.casefold()) for each in kept)


def _token_folder(ctx) -> str:
    return f'{ctx.values["home"]}/.cache/huggingface'


def variables(ctx, place: str) -> dict:
    """npm reads no XDG_*. Hugging Face keeps its login token under the cache folder: pinned where it is without one,
    so no login moves into a folder every sandboxed command can read (HF_HOME names its place already). What the person
    set otherwise is left out."""
    live = _persons_env(ctx)
    wanted = {VARIABLE: place, 'npm_config_cache': f'{place}/npm',
              'HF_TOKEN_PATH': f'{_token_folder(ctx)}/token'}
    if 'HF_HOME' in live:
        del wanted['HF_TOKEN_PATH']
    if _theirs(ctx) is not None:
        del wanted[VARIABLE]
    return {name: value for name, value in wanted.items() if name == VARIABLE or live.get(name) in (None, value)}


def with_cache(ctx, settings: dict) -> dict:
    """`settings` with the cache folder's variables and access; a variable the list sets itself stays. The access is an
    entry of its own (`allowWrite[<folder>]`, sinterlib/settings.py), so a person's own paths beside it are never
    Sinter's; a list Sinter's lists name already is Sinter's whole, and takes the folder."""
    from sinterlib import config  # here: config imports this module
    place = folder(ctx)
    if place is None:
        return settings
    access = ctx.machine.get(ACCESS_KEY, ACCESS_DEFAULT)
    if access not in ACCESS:
        raise config.Refusal(f'"{ACCESS_KEY}" in {config.context_list_label(ctx)} must be "commands" or "folder". '
                             'Nothing was written.')
    held = settings
    for key in ACCESS[access]:
        held = _mapping(held).get(key)
    *outer, last = ACCESS[access]
    added: object = {last: held if place in held else [*held, place]} if isinstance(held, list) else \
        {f'{last}[{place}]': place}
    for key in reversed(outer):
        added = {key: added}
    out = config.deep_merge(settings, added) if held is None or isinstance(held, list) else settings
    own = settings.get('env', {})
    return {**out, 'env': {**variables(ctx, place), **own}} if isinstance(own, dict) else out  # else: owned() refuses


def derives(ctx, entry_id: str) -> bool:
    """Whether a settings entry comes from here: adopt never writes such a path into a tracked file."""
    place = folder(ctx)
    return place is not None and (entry_id in {f'env.{name}' for name in (VARIABLE, *variables(ctx, place))}
                                  or any(entry_id.startswith('.'.join(path) + '[') for path in ACCESS.values()))


def without_folder(ctx, entry_id: str, value):
    """A list as adopt may write it down: the folder is this machine's own path, derived again at each install."""
    if isinstance(value, list) and entry_id in {'.'.join(path) for path in ACCESS.values()}:
        return [item for item in value if item != folder(ctx)]
    return value


def stays_line(record) -> str | None:
    """After an uninstall or a switch-off: the folder an earlier install set is the person's to delete."""
    before = _mapping(getattr(record, 'settings', None)).get(f'env.{VARIABLE}')
    return before and f'Tool caches no longer go to {before["value"]}: delete that folder yourself when you want its space.'


def lines(ctx, record=None) -> list[str]:
    """What the plan and the apply say: the folder and whether it lies on the home folder's disk, why there is none, or
    the folder an earlier install set and this one leaves."""
    place = folder(ctx)
    if place is not None:
        return [f'Tool caches (uv, pip, npm) go to {place}'
                f'{", on the same disk as your home folder" if _home_disk(ctx, place) else ""}.']
    if stays := stays_line(record):
        return [stays]
    if not _sandboxed(ctx) or _switched_off(ctx):
        return []
    theirs = _theirs(ctx)
    return [f'Tool caches: your settings name {theirs}, which is left as it is but not opened to sandboxed commands: it is '
            'no whole path, or holds more than caches.' if theirs is not None else NO_ROOT]


def _home_disk(ctx, place: str) -> bool:
    there = Path(place)
    while not there.exists() and there != there.parent:
        there = there.parent
    try:
        return os.stat(there).st_dev == os.stat(ctx.values['home']).st_dev
    except OSError:
        return False


def make(ctx) -> str | None:
    """The folder, made by an apply: on Linux the sandbox ignores a listed folder that does not exist. A problem as a
    line, else None."""
    place = folder(ctx)
    if place is None:
        return None
    try:
        Path(place).mkdir(parents=True, exist_ok=True)
    except OSError as error:
        return f'The tool cache folder {place} could not be made ({error}): make it, then install again.'
    return None
