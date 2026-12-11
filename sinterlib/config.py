"""Sinter's inputs: a machine's list, the shared settings, placeholders, and the files and rules a machine gets."""
import json
import os
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from sinterlib.machine_tokens import map_old_tokens
from sinterlib.old_install import reading, recorded

UNMANAGED_SKILLS = ('synced', '.trash')  # claude.ai's sync and Claude Code's bin: never listed, never touched
IGNORED_DIRS = ('__pycache__', '.mypy_cache', '.pytest_cache')  # tool caches beside the code: never shipped
IGNORED_SUFFIXES = ('.pyc', '.tmp')
HOOK_SCRIPT_SUFFIXES = ('.py', '.ps1', '.sh', '.cmd', '.js', '.ts')
HEADING_LINE = re.compile(r'#{1,2} ')
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]*')
PATH_PLACEHOLDERS = ('claude', 'home', 'root', 'sinter')  # {sinter}: the Sinter folder, wherever it is (j786)
RETIRE_KEY = 'sinter:retire'
CLAUDE_MD = 'CLAUDE.md'
OWN_RULES_FILE = 'own.md'  # <claude>/sinter/own.md: the machine's own part of CLAUDE.md (E-F2)
OWN_PART = 'own'  # its name among rule_parts
SANDBOX_RULE = 'sandbox'  # rules/sandbox.md: how to work when Bash is sandboxed (CIDE #21)
# Review A-F9: rule `profile` = no rules/ file; rendered from the list's "profile" (who the user is, plan tier,
# languages), so no per-person text is tracked. A missing field -> its generic line; a missing tier -> standard.
PROFILE_RULE, PROFILE_HEADING = 'profile', '# Profile'
PROFILE_READERS = ('agents', 'working-with-the-user', 'languages')  # rules pointing at it: a list naming one gets it
TIERS = ('full', 'standard')  # rules/agents.md's row sets
AGENTS_RULE = 'agents'
# j394: a machine with a tier gets only its own row set; block = marker line .. line before the next block's marker
# (full), marker .. first blank line after its table's last row (standard)
TIER_MARKERS = {'full': b'`full` tier', 'standard': b'`standard` tier'}
PROFILE_SHAPE = '{"reviews_code": true or false, "tier": "full" or "standard", "languages": ["Python", ...]}'
REVIEWS_CODE_LINES = {
    False: ('The user does not write or review code, nor long technical documents. Done = proven by checks Claude ran '
            'and read\n  (tests, build, gates); anything else is reported as unverified. Never ask the user to review '
            'code, a spec or a plan.'),
    True: ("The user reads code. Done = proven by checks Claude ran and read; anything else is reported as unverified. "
           "At a\n  job's close, point them at the diff and the review file; never ask them to approve a spec or plan "
           "line by line:\n  its independent review stays."),
    None: ('Unknown whether the user reviews code: treat them as not reviewing it (Done = proven by checks Claude ran '
           'and\n  read; anything else is reported as unverified; never ask them to review code, a spec or a plan) '
           'until they\n  say they do.'),
}
GENERIC_LANGUAGES_LINE = 'Languages: those the project already uses; ask before a new one.'
MANAGED_FOLDERS = {'linux': ('/etc/claude-code',), 'darwin': ('/Library/Application Support/ClaudeCode',),
                   'win32': ('C:/Program Files/ClaudeCode',)}  # Claude Code's managed settings, by system
MARKETPLACE_POLICY = 'strictKnownMarketplaces'  # managed: the only marketplaces `marketplace add` accepts
LOCAL = 'local'  # the machine whose list is its own copy, <claude>/sinter/machine.json, never a repo list (j786)
LOCAL_LIST_DEFAULT = 'machine.local.json'  # <sinter>/machine.local.json: where the setup writes one; gitignored
INSTALL_KEY = 'install'  # a list's "install": absent = the full install
INSTALL_FILES = 'files'  # j131 cloud: skills, agents, CLAUDE.md only; no hooks, notice copy, settings, extensions
CANARY_KEY = 'canary'  # j172 D2: true = the machine that installs first and proves `good`; machine.local.json or a
                       # local copy only, never machines/*.json (test); absent = false
# j104/j106: repo lists are named by kind; an old name reads its kind while machines/<old>.json is gone (a kept one wins)
LIST_RENAMES = {'home': 'windows', 'work-windows': 'windows', 'macbook': 'macos', 'work-ubuntu': 'linux-sandbox'}
RENAMED = 'Machine list "{old}" is now "{new}".'
# Each old list's own bits, which its kind list dropped: an old name's refusal shows them as the local list to write
# (renamed_refusal). Frozen copy of the old tracked lists' own bits (in git history already): they no longer change.
_OLD_PROFILE = {'reviews_code': False, 'tier': 'full', 'languages': ['Python', 'TypeScript', 'C++', 'Rust']}
OLD_LISTS = {
    'home': {'root': 'C:/Dev', 'profile': _OLD_PROFILE,
             'vscode_extensions': ['anthropic.claude-code', 'cide.claude-board', 'cide.cide-look',
                                   'mechatroner.rainbow-csv', 'ms-vscode-remote.remote-wsl']},
    'work-windows': {'root': 'C:/Dev', 'profile': _OLD_PROFILE},
    'macbook': {'root': '{home}/dev', 'profile': _OLD_PROFILE},
    'work-ubuntu': {'root': '/data', 'profile': _OLD_PROFILE,
                    'settings': {'permissions': {'additionalDirectories': ['{claude}', '/data/.cache']}}},
}
ROOT_DEFAULT = '{home}/dev'
ROOT_FLAG, ROOT_RECORD = '--root', 'the install record'  # labels only: Context.root_from_flag is the flag
NO_GIT = 'no git'  # the record's version when Sinter has neither a clone's commit nor VERSION
CLAUDE, ANTIGRAVITY = 'claude', 'antigravity'  # harness: what Sinter installs into (j56)
HARNESSES = (CLAUDE, ANTIGRAVITY)
CLAUDE_ONLY = '{what} is for Claude Code only; this install is for Antigravity. Nothing was written.'
ONLY_ANTIGRAVITY = ('Only an Antigravity install is recorded here, so this plans for Antigravity. For Claude Code, '
                    'pass --harness claude; to update Antigravity, --harness antigravity.')
ONLY_ANTIGRAVITY_APPLY = ('Only an Antigravity install is recorded here, so an install with no --harness would go to '
                          'Antigravity. For Claude Code, pass --harness claude; to update Antigravity, --harness '
                          'antigravity. Nothing was written.')


class Refusal(Exception):
    """A plain-English reason a command will not go on: printed, exit 1."""


GENERATED = 'generated'  # Want.source of a file install makes from no Sinter file: adopt never takes it
AG_PREFIX_COPY = 'skills/sessions/ag-command.json'  # Antigravity's command prefix beside sessions.py (spec D1 m3)
PI_PREFIX_COPY = 'skills/sessions/pi-command.json'  # Pi sessions' command prefix beside sessions.py (Pi plan R6)


@dataclass(frozen=True)
class Want:
    data: bytes
    source: str  # Sinter-relative source path; 'rules' for CLAUDE.md; GENERATED


@dataclass(frozen=True)
class Context:
    sinter: Path
    claude: Path
    machine_name: str
    machine: dict
    shared: dict  # without sinter:retire
    retire: dict  # {'hooks': [commands], 'files': [paths], 'settings': [dotted key paths]}, unexpanded
    values: dict  # placeholder name -> text
    sandbox: str | None = None  # what added rules/sandbox.md to the machine's rules, when its list did not name it
    machine_path: Path | None = None  # the list's file (machine_source); None: machines/<machine_name>.json
    root_source: str = ''  # what named {root}, as the plan shows it: --root, the record, the list, or the default
    root_from_flag: bool = False  # install --root named it: --apply records it
    harness: str = CLAUDE
    data: Path | None = None  # folder holding sinter/ (record, local list, backups); load always sets it
    profile_added: bool = False  # with_profile_rule added the profile rule its list did not name
    renamed_from: str = ''  # the old list name asked for (LIST_RENAMES), shown as RENAMED
    overlay_path: Path | None = None  # <sinter>/machine.local.json laid over the repo list (overlay_source)
    tokens_mapped: str = ''  # the list file(s) whose old product tokens map_old_tokens replaced, comma-separated
    pi_agent: Path | None = None  # Claude: Pi's agent folder (pi_session.agent_dir), there or not; None: not known
    pi_agent_problem: str = ''  # Claude: why PI_CODING_AGENT_DIR gives no agent folder, as install's line


@dataclass(frozen=True)
class HarnessChoice:
    name: str
    fixed: bool  # --harness or a record chose it: a list naming another harness refuses
    note: str | None = None  # a line for the user: both records here


def posix(path) -> str:
    return Path(path).as_posix()


def home_dir(env) -> Path:
    value = env.get('USERPROFILE') or env.get('HOME')
    return Path(value) if value else Path.home()


def config_dir(env) -> Path:
    value = env.get('CLAUDE_CONFIG_DIR')
    return Path(value) if value else home_dir(env) / '.claude'


ABSOLUTE = re.compile(r'[/\\]|[A-Za-z]:[/\\]')  # POSIX root, UNC or drive root: absolute on any system


def require_absolute_config(env) -> None:
    """Claude Code uses CLAUDE_CONFIG_DIR as written: no `~` expansion, a relative value is relative to the folder
    it starts in (probed 2.1.345, j462). Sinter never expands it, so both agree; a relative value refuses."""
    value = env.get('CLAUDE_CONFIG_DIR')
    if value and not ABSOLUTE.match(value):  # callers: sinter.py CONFIG_COMMANDS, migrate plan/apply, doctor
        raise Refusal(f'CLAUDE_CONFIG_DIR is {value!r}, not an absolute path. Claude Code uses it as written and '
                      'does not expand ~, so each folder you start Claude in gets its own config. Set it to an '
                      f'absolute folder, for example {posix(home_dir(env) / ".claude")}. Nothing was written.')


def harness_dirs(env, harness: str) -> tuple[Path, Path]:
    """(write root, data parent): the planner writes under the first; the second holds sinter/ (record, local list,
    backups), so record_path, load_record and local_list take it unchanged."""
    if harness == ANTIGRAVITY:
        gemini = home_dir(env) / '.gemini'
        return gemini / 'config' / 'plugins' / 'sinter', gemini
    return config_dir(env), config_dir(env)


def select_harness(flag: str | None, env) -> HarnessChoice:
    """--harness, else the one install recorded here (both: claude, with a line naming the other), else claude, which
    a list's `harness` key may still change (load)."""
    if flag:
        return HarnessChoice(flag, True)
    present = recorded([(name, harness_dirs(env, name)[1] / 'sinter' / 'installed.json') for name in HARNESSES])
    if len(present) == 1:
        return HarnessChoice(present[0][0], True)
    if present:
        other = posix(present[1][1])
        return HarnessChoice(CLAUDE, True, f'An Antigravity install is recorded here too ({other}): pass --harness '
                                           'antigravity for it.')
    return HarnessChoice(CLAUDE, False)


def harness_flag(ctx) -> str:
    """' --harness antigravity' under Antigravity, else '' (Claude's text as before): each command Sinter prints there
    carries it, since a bare command picks Claude where both installs are recorded."""
    return f' --harness {ANTIGRAVITY}' if ctx.harness == ANTIGRAVITY else ''


def is_link(path: Path) -> bool:
    """A symbolic link or (Windows) a junction: is_symlink misses a junction, and os.path.isjunction is 3.12+."""
    try:
        if path.is_symlink():
            return True
        return getattr(os.lstat(path), 'st_reparse_tag', 0) == getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', -1)
    except OSError:
        return False


def refuse_links(ctx, paths: Iterable[str]) -> None:
    """Antigravity: no write or removal through a link under the plugin root (a hand-built setup links into the clone:
    a --discard or a removal would change tracked files there). The root, skills/, each folder down to a path's
    parent; the data dir's sinter/ and its backup/ (apply prunes old backups there)."""
    folders = dict.fromkeys([ctx.claude, ctx.claude / 'skills', ctx.data / 'sinter', ctx.data / 'sinter' / 'backup'])
    for item_id in paths:
        folder = ctx.claude
        for part in Path(item_id).parts[:-1]:
            folder = folder / part
            folders.setdefault(folder)
    for folder in folders:
        if is_link(folder):
            raise Refusal(f'{posix(folder)} is a symbolic link or junction: Sinter does not write through one. Move it '
                          'aside, then install.')


def plugin_folder(ctx) -> Path:
    """The Antigravity plugin's folder, whichever harness `ctx` installs."""
    return Path(ctx.values['home']) / '.gemini' / 'config' / 'plugins' / 'sinter'


def refuse_into_plugin(ctx, paths: Iterable[str]) -> None:
    """Claude: no write a link (a hand-built ~/.claude/skills -> the plugin's skills) carries into the Antigravity
    plugin: the two installs would overwrite each other. Each path's nearest existing folder, resolved."""
    plugin = plugin_folder(ctx)
    if not plugin.exists():
        return
    plugin = plugin.resolve()
    parents = {}
    for item_id in paths:
        parents.setdefault((ctx.claude / item_id).parent, item_id)
    for parent, item_id in parents.items():
        folder = parent
        while not folder.is_dir() and ctx.claude in folder.parents:
            folder = folder.parent
        if not folder.is_dir():
            continue
        resolved = folder.resolve()
        if resolved == plugin or plugin in resolved.parents:
            raise Refusal(f'{posix(ctx.claude / item_id)} leads into the Antigravity plugin {posix(plugin)} through a '
                          'link: remove the link, then install.')


def read_json(path: Path, what: str):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))  # -sig: PowerShell 5.1 writes a BOM
    except FileNotFoundError:
        raise Refusal(f'{what} is missing: {posix(path)}.') from None
    except (OSError, ValueError) as error:
        raise Refusal(f'{what} cannot be read: {posix(path)} ({error}).') from None


def expand(value, values: dict):
    """Each {name} placeholder in every string, through lists and objects."""
    if isinstance(value, str):
        for name, text in values.items():
            value = value.replace('{' + name + '}', text)
        return value
    if isinstance(value, list):
        return [expand(item, values) for item in value]
    if isinstance(value, dict):
        return {key: expand(item, values) for key, item in value.items()}
    return value


def unexpand(value, values: dict):
    """expand's inverse for adopt, path placeholders only, longest text first ({claude} before {home})."""
    if isinstance(value, str):
        for name in sorted(PATH_PLACEHOLDERS, key=lambda key: -len(values.get(key, ''))):
            if values.get(name):
                value = value.replace(values[name], '{' + name + '}')
        return value
    if isinstance(value, list):
        return [unexpand(item, values) for item in value]
    if isinstance(value, dict):
        return {key: unexpand(item, values) for key, item in value.items()}
    return value


def deep_merge(base: dict, over: dict) -> dict:
    """`over` wins; objects merge key by key, anything else replaces."""
    out = dict(base)
    for key, value in over.items():
        out[key] = deep_merge(out[key], value) if isinstance(out.get(key), dict) and isinstance(value, dict) else value
    return out


LIST_SUFFIXES = ('_add', '_remove')
SETTINGS_REMOVE = 'settings_remove'  # its own meaning (desired_settings), not a list edit


def _suffix_keys(data: dict) -> list[str]:
    return [key for key in data if key.endswith(LIST_SUFFIXES) and key != SETTINGS_REMOVE]


def refuse_list_suffixes(machine: dict, label: str) -> None:
    """j114: `<key>_add`/`<key>_remove` only in a local list laid over its kind; anywhere else a whole list."""
    for key in _suffix_keys(machine):
        raise Refusal(f'"{key}" in {label}: only a local list laid over its kind takes `<key>_add` / `<key>_remove`; '
                      'a list given whole names every item itself. To keep additive keys, put the list in '
                      'machine.local.json beside sinter.py (with its "base") and install with --machine <kind>.')


def _is_string_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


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
    return out


def managed_folders() -> list[Path]:
    return [Path(folder) for folder in MANAGED_FOLDERS.get('linux' if sys.platform.startswith('linux') else sys.platform,
                                                           ())]


def sandbox_source(env) -> str | None:
    """What says this machine's Bash is sandboxed: a sandboxed shell, or a managed settings file (or drop-in) that turns
    the sandbox on. None when nothing here does: a policy kept on the server (a Team plan's) leaves no file, so its
    machine list names the rule (`install --sandbox`)."""
    if env.get('SANDBOX_RUNTIME') == '1':
        return 'SANDBOX_RUNTIME=1'
    for path, data in _managed_settings():
        sandbox = data.get('sandbox')
        if isinstance(sandbox, dict) and sandbox.get('enabled') is True:
            return posix(path)
    return None


def managed_files(folder: Path) -> list[Path]:
    """A managed folder's managed-settings.json, then its managed-settings.d drop-ins in order. Claude Code ignores
    hidden files there, as it does any not ending in .json."""
    return [folder / 'managed-settings.json',
            *sorted(path for path in (folder / 'managed-settings.d').glob('*.json') if not path.name.startswith('.'))]


def _managed_settings() -> list[tuple[Path, dict]]:
    """Each managed settings file and drop-in that reads as a JSON object, with its data; the rest are skipped."""
    out = []
    for folder in managed_folders():
        for path in managed_files(folder):
            try:
                data = json.loads(path.read_text(encoding='utf-8-sig'))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                out.append((path, data))
    return out


def _same_folder(one: str, other: str) -> bool:
    one, other = one.replace('\\', '/').rstrip('/'), other.replace('\\', '/').rstrip('/')
    return one.casefold() == other.casefold() if sys.platform == 'win32' else one == other


def marketplace_policy(ctx) -> str | None:
    """One plan line when a managed file limits marketplaces and no such list has a `directory` entry for {sinter}/mods:
    every `marketplace add` then fails (F4), so the machine takes the plugins' skills as copies. Silent when the
    settings add no marketplace at {sinter}/mods: the list already took the copies path (review M13)."""
    mods = expand('{sinter}/mods', ctx.values)
    marketplaces = desired_settings(ctx).get('extraKnownMarketplaces')
    if not isinstance(marketplaces, dict) or not any(
            isinstance(entry, dict) and isinstance(entry.get('source'), dict)
            and isinstance(entry['source'].get('path'), str) and _same_folder(entry['source']['path'], mods)
            for entry in marketplaces.values()):
        return None
    limiting = []
    for path, data in _managed_settings():
        if MARKETPLACE_POLICY not in data:
            continue
        allowed = data[MARKETPLACE_POLICY]
        if isinstance(allowed, list) and any(
                isinstance(entry, dict) and entry.get('source') == 'directory' and isinstance(entry.get('path'), str)
                and _same_folder(entry['path'], mods) for entry in allowed):
            return None
        limiting.append(path)
    if not limiting:
        return None
    return (f'Marketplace policy ({posix(limiting[0])}): {MARKETPLACE_POLICY} has no directory entry for {mods}, so '
            "Sinter's mods and the plugins cannot be installed here: take the copies path (plugins off, their skills as "
            'third_party packs, as machines/linux-sandbox.json does).')


def worktree_of(sinter: Path) -> Path | None:
    """The main checkout when `sinter` is a linked git worktree (review M7): its `.git` is a file naming
    <main>/.git/worktrees/<name>. None for a main checkout (.git a folder), a zip (none), or a submodule (.git/modules)."""
    dot_git = sinter / '.git'
    if not dot_git.is_file():
        return None
    try:
        text = dot_git.read_text(encoding='utf-8-sig').strip()
    except (OSError, ValueError):
        return None
    if not text.startswith('gitdir:'):
        return None
    gitdir = Path(text[len('gitdir:'):].strip())
    gitdir = gitdir if gitdir.is_absolute() else sinter / gitdir
    return gitdir.parent.parent.parent if gitdir.parent.name == 'worktrees' else None


def worktree_text(sinter: Path, applying: bool) -> str | None:
    """The plan's line, or --apply's refusal, for a Sinter folder that is a git worktree: an apply there would point the
    live mods marketplace at it, dangling once the worktree goes."""
    main = worktree_of(sinter)
    if main is None:
        return None
    lead = f'Sinter {posix(sinter)} is a git worktree of {posix(main)}: '
    if applying:
        return (lead + 'install --apply runs only from the main checkout, so the live marketplace never points at a '
                'worktree. Nothing was written.')
    return (lead + 'this plan is for reading; --apply runs only from the main checkout, so the live marketplace never '
            'points at a worktree.')


def with_sandbox_rule(machine: dict, source: str | None) -> tuple[dict, str | None]:
    """The machine with rules/sandbox.md last when `source` found a sandbox its list does not name; the source then,
    else None."""
    rules = list(machine.get('rules', []))
    if source is None or SANDBOX_RULE in rules:
        return machine, None
    return {**machine, 'rules': [*rules, SANDBOX_RULE]}, source


def with_profile_rule(machine: dict) -> tuple[dict, bool]:
    """Review I1: a list from before A-F9 names rules that point at the profile, not the profile: it goes first, as
    the lists put it; (machine, whether added)."""
    rules = list(machine.get('rules', []))
    if PROFILE_RULE in rules or not set(PROFILE_READERS) & set(rules):
        return machine, False
    return {**machine, 'rules': [PROFILE_RULE, *rules]}, True


def local_list(claude: Path) -> Path:
    return reading(claude / 'sinter' / 'machine.json')  # an old install's copy: in its old folder


def is_canary(ctx: Context) -> bool:
    """D2: the list (machine.local.json laid over its kind, or the local copy) says `"canary": true`."""
    return ctx.machine.get(CANARY_KEY) is True


def machine_source(record, sinter: Path, claude: Path, machine_file=None, machine=None) -> tuple[Path, str]:
    """The one place a machine list is found (review I1), (file, machine name): the --machine-file given now (recorded
    `local` on --apply); `local`, named or recorded: this machine's own copy, <claude>/sinter/machine.json; else the repo
    list machines/<name>.json, an old name's kind (list_name). `machine`: the name given now, else the record's."""
    if machine_file is not None:
        return Path(machine_file).absolute(), LOCAL  # in full wherever it is shown (review M6)
    name = machine or getattr(record, 'machine', '')
    if name == LOCAL:
        return local_list(claude), LOCAL
    name = list_name(sinter, name)
    return sinter / 'machines' / f'{name}.json', name


def list_name(sinter: Path, name: str) -> str:
    """The repo list a name reads: an old one (LIST_RENAMES) -> its kind, unless machines/<name>.json still exists."""
    if name in LIST_RENAMES and not (sinter / 'machines' / f'{name}.json').exists():
        return LIST_RENAMES[name]
    return name


def overlay_source(sinter: Path, name: str) -> tuple[Path, dict] | None:
    """<sinter>/machine.local.json and its data when its `base` names the repo list `name` (an old name counts): this
    machine's own bits (profile, root, extensions) laid over its kind (j104); else None."""
    path = sinter / LOCAL_LIST_DEFAULT
    if name == LOCAL or not path.is_file():
        return None
    try:  # review M3: a file no kind install uses (unreadable, or no `base`) never stops one
        own = read_json(path, 'The local list')
    except Refusal:
        return None
    if not isinstance(own, dict):
        return None
    base = own.get('base')
    return (path, own) if isinstance(base, str) and list_name(sinter, base) == name else None


def renamed_refusal(ctx: Context, record) -> str | None:
    """j104 ruling: an old list name, given or recorded, never quietly changes a machine's projects folder or profile.
    The text to refuse with when no local list lies over its kind, or when the projects folder would move (the
    record's --root, else the old list's) without --root now; None: go on."""
    old, recorded = ctx.renamed_from, getattr(record, 'machine', '')
    if not old and recorded in LIST_RENAMES and list_name(ctx.sinter, recorded) == ctx.machine_name != recorded:
        old = recorded
    if not old:
        return None
    own = OLD_LISTS[old]
    path = posix(ctx.sinter / LOCAL_LIST_DEFAULT)
    example = json.dumps({'base': ctx.machine_name, **own}, indent=2)
    lead = f'Machine list "{old}" is now "{ctx.machine_name}", which holds no projects folder or profile'
    then = f'then: sinter.py install --machine {ctx.machine_name}'
    if ctx.overlay_path is None:
        return (f"{lead}: this machine's own (projects folder, profile, extra extensions) now live in {path}. Write "
                f'it as below, {then}. Nothing was written.\n{example}')
    if 'profile' in own and 'profile' not in ctx.machine:  # review M2: the profile rule would turn generic
        return (f'{lead}, and the local list {path} holds no "profile": the profile rule would lose this machine\'s. '
                f'Add it as below, {then}. Nothing was written.\n{example}')
    before = getattr(record, 'root', '') or expand(own['root'], ctx.values)
    if ctx.root_from_flag or _same_folder(ctx.values['root'], before):  # review M8: slashes, case on Windows
        return None
    return (f'{lead}, and this install would move the projects folder from {before} to {ctx.values["root"]} (from '
            f'{ctx.root_source}). Keep it: put its "root" in {path} as below, {then}; or pass --root "<folder>" to '
            f'change it. Nothing was written.\n{example}')


def list_holding(ctx: Context, holds) -> tuple[Path, dict, str]:
    """Where a write to the machine list goes, with that file's own data and label. A local list laid on top takes it
    when `holds(its data)`, else the repo list with its own data: never the merged view, so a tracked kind list never
    takes a machine's own bits (j104)."""
    if ctx.overlay_path is None:
        return list_path(ctx), dict(ctx.machine), context_list_label(ctx)
    own = read_json(ctx.overlay_path, 'The local list')
    if holds(own):
        return ctx.overlay_path, own, posix(ctx.overlay_path)
    return list_path(ctx), read_json(list_path(ctx), 'The machine list'), context_list_label(ctx)


def list_label(path: Path, name: str, sinter: Path) -> str:
    """A machine list as the user finds it: a repo list Sinter-relative (machines/windows.json), a local one in full."""
    if name != LOCAL:
        try:
            return posix(path.relative_to(sinter))
        except ValueError:
            pass
    return posix(path)


def list_path(ctx: Context) -> Path:
    """The machine list's file: what load found through machine_source (a Context built elsewhere: the repo list)."""
    return ctx.machine_path or ctx.sinter / 'machines' / f'{ctx.machine_name}.json'


def context_list_label(ctx: Context) -> str:
    return list_label(list_path(ctx), ctx.machine_name, ctx.sinter)


def list_line(ctx: Context) -> str:
    """A local list as the plan and status name it: its file, and its base when it names one; a repo list with the
    local list laid on top: both files."""
    if ctx.overlay_path is not None:
        return f'{context_list_label(ctx)} + {posix(ctx.overlay_path)}'
    base = ctx.machine.get('base')
    return context_list_label(ctx) + (f', base {base}' if base else '')


def _root(machine: dict, values: dict, record, root, label: str) -> tuple[str, str]:
    """{root}, the projects folder, and what named it: --root now (it must exist), else the record's (a past --root
    wins over the list's), else the list's `root`, else {home}/dev."""
    if root is not None:
        if not root.strip():  # Path('') is the working folder (review M3)
            raise Refusal('--root is empty: name your projects folder. Nothing was written.')
        typed = Path(os.path.abspath(root))
        folder = Path(root).resolve()  # no `..`, the folder's own case: unexpand is case-sensitive (review M2)
        if folder.drive.casefold() != typed.drive.casefold():  # a mapped drive -> UNC, a subst drive -> its target
            folder = Path(os.path.normpath(typed))
        if folder.exists() and not folder.is_dir():
            raise Refusal(f'The projects folder {posix(folder)} is not a folder: name a folder with --root. Nothing was '
                          'written.')
        if not folder.is_dir():
            raise Refusal(f'The projects folder {posix(folder)} does not exist: make it first, or name another with '
                          '--root. Nothing was written.')
        return posix(folder), ROOT_FLAG
    if getattr(record, 'root', ''):
        return record.root, ROOT_RECORD
    if 'root' in machine:
        return expand(machine['root'], values), label
    return expand(ROOT_DEFAULT, values), f'the default {ROOT_DEFAULT}'


def load(sinter: Path, env, machine_name: str, record=None, machine_file=None, root=None,
         harness: HarnessChoice | None = None) -> Context:
    """`record`: the install record (its `local` and `root`); `machine_file`: install --machine-file; `root`: install
    --root; `harness`: select_harness's choice (None: claude), which the list's `harness` key changes when not fixed."""
    if machine_file is None and not NAME.fullmatch(machine_name or ''):
        raise Refusal(f'"{machine_name}" is not a machine name: letters, digits, "-", "_" and ".".')
    choice = harness or HarnessChoice(CLAUDE, True)
    asked = machine_name or getattr(record, 'machine', '')
    path, machine_name = machine_source(record, sinter, harness_dirs(env, choice.name)[1], machine_file, machine_name)
    renamed_from = asked if machine_file is None and asked != machine_name else ''
    what = 'The machine file' if machine_file is not None else f'The machine list "{machine_name}"'
    if machine_file is None and machine_name == LOCAL and not path.exists():  # review M5: the way back
        flag = f' --harness {ANTIGRAVITY}' if choice.name == ANTIGRAVITY else ''
        raise Refusal(f'{what} is missing: {posix(path)}; restore it: install --machine-file PATH{flag} (your own '
                      'list, copied there again on --apply).')
    machine = read_json(path, what)
    if not isinstance(machine, dict):
        raise Refusal(f'{what} is not a JSON object: {posix(path)}.')
    machine, changed = map_old_tokens(machine)
    mapped = [posix(path)] if changed else []
    label = list_label(path, machine_name, sinter)
    overlay = overlay_source(sinter, machine_name) if machine_file is None else None
    if overlay is not None:
        found, changed = map_old_tokens(overlay[1])
        overlay = (overlay[0], found)
        mapped += [posix(overlay[0])] if changed else []
    root_label = label
    if overlay is not None:
        own_label = posix(overlay[0])
        if 'profile' in overlay[1]:
            check_profile(overlay[1]['profile'], own_label)
        root_label = own_label if 'root' in overlay[1] else label
        machine = apply_list_suffixes(machine, overlay[1], own_label)
    else:
        refuse_list_suffixes(machine, label)
    selected = choice.name
    if 'harness' in machine:
        listed = machine['harness']
        if listed not in HARNESSES:
            raise Refusal(f'"harness" in {label} must be "claude" or "antigravity".')
        if listed != choice.name and choice.fixed:
            raise Refusal(f'The machine list {label} says "harness": "{listed}", but this install is for '
                          f'{choice.name}: pass the matching --harness, or another list. Nothing was written.')
        selected = listed
    claude, data = harness_dirs(env, selected)
    sandbox = None
    if selected == CLAUDE:  # rules/sandbox.md is about Claude Code's sandboxed Bash
        machine, sandbox = with_sandbox_rule(machine, sandbox_source(env))
    if INSTALL_KEY in machine and machine[INSTALL_KEY] != INSTALL_FILES:
        raise Refusal(f'"{INSTALL_KEY}" in {label} must be "{INSTALL_FILES}", or left out for the full install.')
    if CANARY_KEY in machine and not isinstance(machine[CANARY_KEY], bool):
        named = posix(overlay[0]) if overlay is not None and CANARY_KEY in overlay[1] else label
        raise Refusal(f'"{CANARY_KEY}" in {named} must be true or false.')
    if machine.get(INSTALL_KEY) == INSTALL_FILES:  # j131 review: a setting there would be dropped without a word
        for key in ('settings', SETTINGS_REMOVE):
            if machine.get(key):
                named = posix(overlay[0]) if overlay is not None and key in overlay[1] else label
                raise Refusal(f'"{key}" in {named} does nothing in a files-only install ("{INSTALL_KEY}": '
                              f'"{INSTALL_FILES}"); remove it.')
    if 'profile' in machine:  # checked whether or not a rule renders it (review I1)
        check_profile(machine['profile'], label)
    machine, profile_added = with_profile_rule(machine)
    shared = read_json(sinter / 'settings' / 'shared.json', 'The shared settings')
    retire = shared.pop(RETIRE_KEY, {})
    listed = retire.get('settings', []) if isinstance(retire, dict) else []
    if not isinstance(listed, list) or not all(isinstance(each, str) for each in listed):
        raise Refusal(f'"{RETIRE_KEY}" "settings" in settings/shared.json must be a list of dotted key strings.')
    values = {'claude': posix(claude), 'home': posix(home_dir(env)), 'python': machine.get('python', 'python'),
              'sinter': posix(sinter)}
    if selected == ANTIGRAVITY:  # {claude} is the plugin there; the board commands run the Claude tree's sessions.py
        values['claude_config'] = posix(config_dir(env))
    values['root'], root_source = _root(machine, values, record, root, root_label)
    pi_agent, pi_agent_problem = None, ''
    if selected == CLAUDE:
        from sinterlib import pi_session  # here: pi_session imports config (a cycle at the top)
        pi_agent, pi_agent_problem = pi_session.agent_dir(env)
    return Context(sinter, claude, machine_name, machine, shared,
                   {'hooks': list(retire.get('hooks', [])), 'files': list(retire.get('files', [])),
                    'settings': list(retire.get('settings', []))}, values, sandbox,
                   path, root_source, root is not None, selected, data, profile_added, renamed_from,
                   overlay[0] if overlay is not None else None, ', '.join(mapped), pi_agent, pi_agent_problem)


def _without(node: dict, dotted: str) -> dict:
    """`node` less the key at a dotted path (a key with a dot in it matches whole). An object it empties goes too: Sinter
    would own an empty object as a value."""
    out = {}
    for key, value in node.items():
        if key == dotted:
            continue
        if dotted.startswith(key + '.') and isinstance(value, dict):
            inner = _without(value, dotted[len(key) + 1:])
            if not inner and inner != value:  # emptied here; one that was already empty stays (review M12)
                continue
            value = inner
        out[key] = value
    return out


def files_only(ctx: Context) -> bool:
    """`"install": "files"` (load checked the value): skills, agents and CLAUDE.md, nothing else."""
    return ctx.machine.get(INSTALL_KEY) == INSTALL_FILES


def desired_settings(ctx: Context) -> dict:
    """Shared, the machine's over it, then its `settings_remove`: a local list's way to drop a shared setting (a key
    naming nothing is passed over: shared.json may drop it first). A files-only install: none."""
    if files_only(ctx):
        return {}
    merged = deep_merge(expand(ctx.shared, ctx.values), expand(ctx.machine.get('settings', {}), ctx.values))
    remove = ctx.machine.get('settings_remove', [])
    if not isinstance(remove, list) or not all(isinstance(key, str) for key in remove):
        raise Refusal(f'"settings_remove" in {context_list_label(ctx)} must be a list of dotted keys.')
    for key in remove:
        merged = _without(merged, key)
    return _without_absent_skills(ctx, merged)


def skill_names(ctx: Context) -> set:
    """Skills the list installs: its `skills` and its third-party packs' skill folders (a listing, no file read)."""
    names = set(ctx.machine.get('skills', []))
    for pack in ctx.machine.get('third_party', []):
        folder = ctx.sinter / 'third-party' / str(pack)
        names |= {path.name for path in folder.iterdir() if path.is_dir()} if folder.is_dir() else set()
    return names


def _without_absent_skills(ctx: Context, merged: dict) -> dict:
    """E-F1: a hook whose command runs <claude>/skills/<name>/ goes when the list installs no <name>: its script is not
    there, and Python's exit 2 for a missing script blocks a PreToolUse call. A recorded one then plans `remove`."""
    hooks = merged.get('hooks')
    if not isinstance(hooks, dict):
        return merged
    names = skill_names(ctx)
    inside = re.compile(re.escape(ctx.values['claude'] + '/skills/') + r'([^/"\s]+)/')

    def wanted(hook) -> bool:
        command = hook.get('command') if isinstance(hook, dict) else None
        return not isinstance(command, str) or all(name in names for name in inside.findall(command))

    kept = {}
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            kept[event] = groups
            continue
        out = []
        for group in groups:
            inner = group.get('hooks') if isinstance(group, dict) else None
            if not isinstance(inner, list) or not inner:
                out.append(group)
                continue
            chosen = [hook for hook in inner if wanted(hook)]
            if chosen:
                out.append({**group, 'hooks': chosen})
        if out:
            kept[event] = out
    return {key: kept if key == 'hooks' else value for key, value in merged.items() if key != 'hooks' or kept}


SESSIONS_SCRIPT = b'sessions.py'
WORKTREE_HOOK = 'hooks/worktree-create.py'  # loads the sessions skill's room check (sessions_room.py, j353 R7)


def sessions_notes(ctx: Context) -> list[str]:
    """A-F2: each rule or skill (SKILL.md) of the list that names sessions.py while the list installs no sessions
    skill, as `rule <name>` / `skill <name>`; the WorktreeCreate hook too (`hook worktree-create`: without the skill
    it refuses every tree, T4b-M6). The Claude plan shows each as a note."""
    if ctx.harness != CLAUDE or 'sessions' in skill_names(ctx):
        return []
    found = [f'rule {name}' if name != OWN_PART else f'sinter/{OWN_RULES_FILE}'
             for name, data in rule_parts(ctx) if SESSIONS_SCRIPT in data]
    for path, want in skills_wanted(ctx).items():
        parts = path.split('/')
        if len(parts) == 3 and parts[2] == 'SKILL.md' and SESSIONS_SCRIPT in want.data:
            found.append(f'skill {parts[1]}')
    hooks = desired_settings(ctx).get('hooks')
    commands = [hook.get('command') for groups in (hooks.values() if isinstance(hooks, dict) else ())
                if isinstance(groups, list) for group in groups if isinstance(group, dict)
                for hook in group.get('hooks') or () if isinstance(hook, dict)]
    if any(isinstance(command, str) and WORKTREE_HOOK in command.replace('\\', '/') for command in commands):
        found.append('hook worktree-create')
    return found


def split_parts(text: str) -> list[tuple[str, str]]:
    """(heading line, section text) at each `#`/`##` heading outside a code fence; text before the first heading
    is a part with heading ''. Joining the texts gives `text` back."""
    parts, current, heading, fenced = [], [], '', False
    for line in text.splitlines(keepends=True):
        if line.startswith('```'):
            fenced = not fenced
        elif not fenced and HEADING_LINE.match(line):
            if current:
                parts.append((heading, ''.join(current)))
            heading, current = line.rstrip('\r\n'), []
        current.append(line)
    if current:
        parts.append((heading, ''.join(current)))
    return parts


def rule_parts(ctx: Context) -> list[tuple[str, bytes]]:
    """(rule name, its bytes with CRLF -> LF), in the list's order."""
    parts = []
    for name in ctx.machine.get('rules', []):
        if name == PROFILE_RULE:
            parts.append((name, render_profile(ctx)))
            continue
        path = ctx.sinter / 'rules' / f'{name}.md'
        try:
            data = path.read_bytes().replace(b'\r\n', b'\n')
        except OSError:
            raise Refusal(f'Rule part "{name}" is missing: {posix(path)}.') from None
        if name == AGENTS_RULE:
            data = agents_for_tier(data, machine_profile(ctx).get('tier'), path)
        parts.append((name, data))
    own = own_rules(ctx)
    if own is not None:
        if parts and not parts[-1][1].endswith(b'\n'):  # its first heading starts a line
            parts[-1] = (parts[-1][0], parts[-1][1] + b'\n')
        data = own.read_bytes().replace(b'\r\n', b'\n')
        check_own_rules(own, data.decode('utf-8'))
        parts.append((OWN_PART, data))
    return parts


def agents_for_tier(data: bytes, tier: str | None, path: Path | None = None) -> bytes:
    """The agents rule without the other tier's block; `tier` None -> unchanged. Refusal when a marker line is missing."""
    if tier is None:
        return data
    starts = {}
    for name, marker in TIER_MARKERS.items():
        at = data.find(b'\n' + marker)
        if at < 0:
            where = f' in {posix(path)}' if path else ''
            raise Refusal(f'The agents rule has no line starting "{marker.decode()}"{where}: cannot keep only the '
                          f'"{tier}" row set. Nothing was written.')
        starts[name] = at + 1
    full_start, standard_start = starts['full'], starts['standard']
    if standard_start < full_start:
        raise Refusal('The agents rule holds its `standard` row set before its `full` one: cannot keep only the '
                      f'"{tier}" row set. Nothing was written.')
    if tier == 'standard':
        return data[:full_start] + data[standard_start:]
    header_end = data.find(b'\n\n', standard_start)
    if header_end < 0 or not data.startswith(b'|', header_end + 2):  # else the cut would run on into the shared text
        raise Refusal('The agents rule has no table right after its `standard` tier line: cannot keep only the '
                      f'"{tier}" row set. Nothing was written.')
    blank = data.find(b'\n\n', header_end + 2)  # the newline ending the table's last row
    end = len(data) if blank < 0 else blank + 2
    return data[:standard_start] + data[end:]


def machine_profile(ctx: Context) -> dict:
    """The list's "profile", checked field by field; {} when it has none (every line generic)."""
    return check_profile(ctx.machine.get('profile', {}), context_list_label(ctx))


def check_profile(profile, label: str) -> dict:
    problem = None
    unknown = sorted(set(profile) - {'reviews_code', 'tier', 'languages'}) if isinstance(profile, dict) else []
    if not isinstance(profile, dict):
        problem = 'it must be an object'
    elif unknown:
        problem = f'"{unknown[0]}" is no profile field'
    elif 'reviews_code' in profile and not isinstance(profile['reviews_code'], bool):
        problem = '"reviews_code" must be true or false'
    elif 'tier' in profile and profile['tier'] not in TIERS:
        problem = '"tier" must be "full" or "standard"'
    elif 'languages' in profile and not (isinstance(profile['languages'], list) and profile['languages'] and all(
            isinstance(each, str) and each.strip() for each in profile['languages'])):
        problem = '"languages" must be a list of language names'
    if problem:
        raise Refusal(f'"profile" in {label}: {problem} ({PROFILE_SHAPE}). Nothing was written.')
    return profile


def render_profile(ctx: Context) -> bytes:
    """The profile rule's text; its tier line only where the list has the agents rule it points at."""
    profile = machine_profile(ctx)
    lines = [PROFILE_HEADING, '', f'- {REVIEWS_CODE_LINES[profile.get("reviews_code")]}']
    if 'agents' in ctx.machine.get('rules', []):
        lines.append(f'- Plan tier: {profile.get("tier", "standard")}: use that row set in the agents rule.')
    languages = profile.get('languages')
    lines.append(f'- Languages the user knows: {", ".join(languages)}. No other language from thin air.' if languages
                 else f'- {GENERIC_LANGUAGES_LINE}')
    return ('\n'.join(lines) + '\n\n').encode('utf-8')


def check_own_rules(own: Path, text: str) -> None:
    """Review I2: text above own.md's first heading would join the last rule's section in CLAUDE.md, so adopt would
    send it into Sinter's shared rules/ and drop it from own.md: refused where own.md is read."""
    if text.strip() and split_parts(text)[0][0] == '':
        raise Refusal(f'{posix(own)} has text before its first heading: start it with a "# " heading.')


def own_rules(ctx: Context) -> Path | None:
    """E-F2: <claude>/sinter/own.md, the machine's own global instructions, ending its CLAUDE.md; Claude Code only. Never
    in the record, never written or removed by install; None when absent (CLAUDE.md then as before, byte for byte)."""
    if ctx.harness != CLAUDE or ctx.data is None:
        return None
    path = reading(ctx.data / 'sinter' / OWN_RULES_FILE)
    return path if path.is_file() else None


def assemble_rules(ctx: Context) -> bytes:
    return b''.join(data for _, data in rule_parts(ctx))


def ignored(relative: Path) -> bool:
    return any(part in IGNORED_DIRS for part in relative.parts) or relative.suffix in IGNORED_SUFFIXES


def only_caches(folder: Path) -> bool:
    """`folder` holds no file but IGNORED_DIRS/IGNORED_SUFFIXES ones, and no link (a link's target is not ours)."""
    if not folder.is_dir() or is_link(folder):
        return False
    inside = list(folder.rglob('*'))
    return not any(is_link(path) or (path.is_file() and not ignored(path.relative_to(folder))) for path in inside)


def _tree(source: Path, target: str, sinter: Path) -> dict:
    files = [path for path in source.rglob('*') if path.is_file() and not ignored(path.relative_to(source))]
    files.sort(key=lambda path: (path.name == 'SKILL.md', path.relative_to(source).as_posix()))  # live last
    return {f'{target}/{path.relative_to(source).as_posix()}': Want(path.read_bytes(), posix(path.relative_to(sinter)))
            for path in files}


def _includes(sinter: Path, name: str) -> dict:
    """`skills/<name>/includes.json`: files from elsewhere in Sinter installed inside the skill, {path in the skill:
    Sinter-relative source} (j357: the board page, kept in the coordinator mod, ships with the sessions skill)."""
    path = sinter / 'skills' / name / 'includes.json'
    if not path.is_file():
        return {}
    includes = read_json(path, f'Skill "{name}"\'s includes.json')
    if not isinstance(includes, dict):
        raise Refusal(f'skills/{name}/includes.json must map paths in the skill to files in Sinter.')
    out = {}
    for inner, source in includes.items():
        parts = Path(str(inner)).parts
        if not isinstance(source, str) or not parts or Path(inner).is_absolute() or str(inner).startswith('/') \
                or '..' in parts:
            raise Refusal(f'skills/{name}/includes.json: {inner} is not a path inside the skill.')
        file = (sinter / source).resolve()
        if '..' in Path(source).parts or not file.is_file() or sinter.resolve() not in file.parents:
            raise Refusal(f'skills/{name}/includes.json: {source} is not a file in Sinter.')
        out[f'skills/{name}/{Path(inner).as_posix()}'] = Want(file.read_bytes(), posix(file.relative_to(sinter.resolve())))
    return out


def skills_wanted(ctx: Context) -> dict:
    """The list's skills and third-party packs' skills: installed path -> Want, in write order (SKILL.md last)."""
    out, origins = {}, {}

    def add_skill(name: str, source: Path, origin: str):
        if not NAME.fullmatch(name) or not source.is_dir():
            raise Refusal(f'{origin} is missing: {posix(source)}.')
        if name in origins:
            raise Refusal(f'Skill "{name}" comes from both {origins[name]} and {origin}.')
        origins[name] = origin
        out.update(_tree(source, f'skills/{name}', ctx.sinter))

    for name in ctx.machine.get('skills', []):
        add_skill(name, ctx.sinter / 'skills' / name / 'skill', f'Skill "{name}"')
        live = out.pop(f'skills/{name}/SKILL.md', None)  # stays last: includes land before the skill goes live
        out.update(_includes(ctx.sinter, name))
        if live is not None:
            out[f'skills/{name}/SKILL.md'] = live
    for pack in ctx.machine.get('third_party', []):
        folder = ctx.sinter / 'third-party' / pack
        if not NAME.fullmatch(pack) or not folder.is_dir():
            raise Refusal(f'Third-party pack "{pack}" is missing: {posix(folder)}.')
        for skill in sorted(path for path in folder.iterdir() if path.is_dir()):
            add_skill(skill.name, skill, f'third-party pack "{pack}"')
    return out


def desired(ctx: Context) -> dict:
    """Installed path (relative to {claude}, `/`) -> Want, in write order."""
    from sinterlib import antigravity, pi_session  # here: both import config (a cycle at the top)
    if ctx.harness == ANTIGRAVITY:
        return antigravity.desired(ctx)
    out = pi_session.with_prefix_copy(ctx, antigravity.with_claude_prefix_copy(ctx, skills_wanted(ctx)))
    # Before the hooks: sinter-notice.py runs this copy, never <sinter>'s (sandboxed Bash may write <sinter>; hooks run
    # outside the sandbox). A files-only install has neither.
    for module in [] if files_only(ctx) else sorted((ctx.sinter / 'sinterlib').glob('*.py')):
        out[f'sinter/notice/sinterlib/{module.name}'] = Want(module.read_bytes(), posix(module.relative_to(ctx.sinter)))
    hooks = ctx.sinter / 'hooks'
    for script in sorted(hooks.iterdir()) if hooks.is_dir() and not files_only(ctx) else []:
        if script.is_file() and script.suffix in HOOK_SCRIPT_SUFFIXES:
            out[f'hooks/{script.name}'] = Want(script.read_bytes(), posix(script.relative_to(ctx.sinter)))
    agents = ctx.sinter / 'agents'  # j623: subagent types, every machine
    for definition in sorted(agents.iterdir()) if agents.is_dir() else []:
        if definition.is_file() and definition.suffix == '.md':
            out[f'agents/{definition.name}'] = Want(definition.read_bytes(), posix(definition.relative_to(ctx.sinter)))
    out[CLAUDE_MD] = Want(assemble_rules(ctx), 'rules')
    return out
