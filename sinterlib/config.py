"""Sinter's inputs: a machine's list, the shared settings, placeholders, and the files and rules a machine gets."""
import json
import os
import re
import stat
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable

from sinterlib import cache_place
from sinterlib import contribute as contributing
from sinterlib import levels, on_demand
from sinterlib.machine_tokens import map_old_tokens
from sinterlib.harness import (  # noqa: F401 (config re-exports the harness API: callers unchanged)
    ANTIGRAVITY, CLAUDE, CODEX, CODEX_PREFIXES, HARNESS_TRAITS, HARNESSES, MAIN_COMMANDS, NOT_BUILT,
    NOT_FOR_ANTIGRAVITY, NOT_FOR_CODEX, NOT_FOR_PI, PI, RECORDED_NOTE, SWEPT_HARNESSES, TOOL_NAMES,
    UNINSTALL_ANTIGRAVITY, HarnessChoice, HarnessTraits, harness_dirs, harness_flag, select_harness, traits)
from sinterlib.old_install import reading
from sinterlib.placeholders import PATH_PLACEHOLDERS, PI_STATE_RULE, expand, pi_state_rule_value, rule_values, unexpand  # noqa: F401
from sinterlib.rule_assembly import (  # noqa: F401 (config also exports the rule and profile API)
    AGENTS_RULE, GENERIC_LANGUAGES_LINE, HEADING_LINE, OWN_PART, OWN_RULES_FILE, PROFILE_HEADING, PROFILE_READERS,
    PROFILE_RULE, PROFILE_SHAPE, REVIEWS_CODE_LINES, SANDBOX_RULE, TIER_MARKERS, TIERS, agents_for_tier,
    assemble_rules, check_own_rules, check_profile, machine_profile, own_rules, render_profile, rule_parts,
    split_parts, with_profile_rule, with_sandbox_rule,
)

UNMANAGED_SKILLS = ('synced', '.trash')  # claude.ai's sync and Claude Code's bin: never listed, never touched
IGNORED_DIRS = ('__pycache__', '.mypy_cache', '.pytest_cache')  # tool caches beside the code: never shipped
IGNORED_SUFFIXES = ('.pyc', '.tmp')
HOOK_SCRIPT_SUFFIXES = ('.py', '.ps1', '.sh', '.cmd', '.js', '.ts')
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]*')
RETIRE_KEY = 'sinter:retire'
CLAUDE_MD = 'CLAUDE.md'
MANAGED_FOLDERS = {'linux': ('/etc/claude-code',), 'darwin': ('/Library/Application Support/ClaudeCode',),
                   'win32': ('C:/Program Files/ClaudeCode',)}  # Claude Code's managed settings, by system
MARKETPLACE_POLICY = 'strictKnownMarketplaces'  # managed: the only marketplaces `marketplace add` accepts
LOCAL = 'local'  # the machine whose list is its own copy, <claude>/sinter/machine.json, never a repo list (j786)
LOCAL_LIST_DEFAULT = 'machine.local.json'  # <sinter>/machine.local.json: where the setup writes one; gitignored
# Sinter's own lists for a tool: machine-<system>.json in <folder>, named <tool>-<system>
TOOL_LISTS = {ANTIGRAVITY: 'harness/antigravity', CODEX: 'harness/codex', PI: 'harness/pi'}
INSTALL_KEY = 'install'  # a list's "install": absent = the full install
INSTALL_FILES = 'files'  # j131 cloud: skills, agents, CLAUDE.md only; no hooks, notice copy, settings, extensions
CANARY_KEY = 'canary'  # j172 D2: true = installs first, proves `good`; local lists only, never machines/*.json (test)
DEFENDER_OFFER_KEY = 'defender_offer'  # false = the plan's Windows Defender / Dev Drive offer stays silent (devmachine)
# j104/j106: repo lists are named by kind; an old name reads its kind while machines/<old>.json is gone (a kept one wins)
LIST_RENAMES = {'home': 'windows', 'work-windows': 'windows', 'macbook': 'macos', 'work-ubuntu': 'linux-sandbox'}
RENAMED = 'Machine list "{old}" is now "{new}".'
# Old list name -> its projects folder, roots only (renamed_refusal guards a silent move); absent name = ROOT_DEFAULT.
OLD_LISTS = {'home': {'root': 'C:/Dev'}, 'work-windows': {'root': 'C:/Dev'}}
ROOT_DEFAULT = '{home}/dev'
ROOT_FLAG, ROOT_RECORD = '--root', 'the install record'  # labels only: Context.root_from_flag is the flag
NO_GIT = 'no git'  # the record's version when Sinter has neither a clone's commit nor VERSION


class Refusal(Exception):
    """A plain-English reason a command will not go on: printed, exit 1."""


class OwnListRefusal(Refusal):
    """machine.local.json is there and cannot be used."""


GENERATED = 'generated'  # Want.source of a file install makes from no Sinter file: adopt never takes it
AG_PREFIX_COPY = 'skills/sessions/ag-command.json'  # Antigravity's command prefix beside sessions.py (spec D1 m3)
PI_PREFIX_COPY = 'skills/sessions/pi-command.json'  # Pi sessions' command prefix beside sessions.py (Pi plan R6)


NEVER_INSTALLED = 'docs/'  # no install reads it (_includes refuses it): a docs-only commit leaves a proof valid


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
    overlay_path: Path | None = None  # local list laid over its kind: machine.local.json, or a `local` list with a base
    tokens_mapped: str = ''  # the list file(s) whose old product tokens map_old_tokens replaced, comma-separated
    pi_agent: Path | None = None  # Claude, Pi: Pi's agent folder (pi_session.agent_dir), there or not; None: not known
    pi_agent_problem: str = ''  # Claude: why PI_CODING_AGENT_DIR gives no agent folder, as install's line
    contribute: str = ''  # j376: 'yes' | 'no' (install --contribute, else the record); '' = unanswered
    contribute_from_flag: bool = False  # install --contribute named it: --apply records it
    version: str = ''  # install: Sinter's commit as the run began (apply.sinter_version); '' = read it now
    level_settings: dict | None = None  # the level's own settings file (levels.settings_file), laid over `shared`
    kind: str = 'claude'  # Codex: whose root it works from, 'claude' or Sinter's 'own' (roots.install_root)
    packs_added: tuple[str, ...] = ()  # list_overlay.with_plugin_packs: packs the own third_party list lacked
    planned_level: str = ''  # `profile --tier` without --apply: the level this plan is for; no list names it yet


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
    parent; the data dir's sinter/ and its backup/ (apply prunes old backups there). Codex: codex.refuse_links (its
    seeds under home, never a walk of home or {claude}/skills). Pi: pi_harness.refuse_links."""
    if ctx.harness == CODEX:
        from sinterlib import codex  # here: codex imports config
        codex.refuse_links(ctx.claude, paths)
        return
    if ctx.harness == PI:
        from sinterlib import pi_harness  # here: pi_harness imports config
        pi_harness.refuse_links(Path(ctx.claude), paths)
        return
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


def read_if_there(path: Path) -> bytes | None:
    """The file's bytes; None only when there is no such file. One that cannot be read refuses: taken for "none", what
    it says would be left out without a word."""
    try:
        return path.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        raise Refusal(f'{posix(path)} is there but cannot be read ({error.strerror or error}): is another program using '
                      'it? Then run this again. Nothing was written.') from None


def deep_merge(base: dict, over: dict) -> dict:
    """`over` wins; objects merge key by key, anything else replaces."""
    out = dict(base)
    for key, value in over.items():
        out[key] = deep_merge(out[key], value) if isinstance(out.get(key), dict) and isinstance(value, dict) else value
    return out


SETTINGS_REMOVE = 'settings_remove'  # its own meaning (desired_settings), not a list edit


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


def _managed_settings(unread: list[str] | None = None) -> list[tuple[Path, dict]]:
    """Each managed settings file and drop-in that reads as a JSON object, with its data; `unread` takes the rest that
    are there, each with why."""
    out, unread = [], [] if unread is None else unread
    for folder in managed_folders():
        for path in managed_files(folder):
            try:
                data = json.loads(path.read_text(encoding='utf-8-sig'))
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as error:
                unread.append(f'{posix(path)} ({getattr(error, "strerror", None) or error})')
                continue
            if isinstance(data, dict):
                out.append((path, data))
            else:
                unread.append(f'{posix(path)} (not a JSON object)')
    return out


def managed_unread_line() -> str | None:
    """One line of install when a managed settings file is there and cannot be read: its policy is unknown, not none."""
    unread: list[str] = []
    _managed_settings(unread)
    return (f'Managed settings not read: {"; ".join(unread)}. What they say on the sandbox and on marketplaces is unknown '
            'here: if Bash is sandboxed on this machine, install with --sandbox.') if unread else None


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


def local_list(claude: Path) -> Path:
    return reading(claude / 'sinter' / 'machine.json')  # an old install's copy: in its old folder


def is_canary(ctx: Context) -> bool:
    """D2: the list (machine.local.json laid over its kind, or the local copy) says `"canary": true`."""
    return ctx.machine.get(CANARY_KEY) is True


def machine_source(record, sinter: Path, claude: Path, machine_file=None, machine=None) -> tuple[Path, str]:
    """(file, machine name) of the one machine list (review I1): --machine-file now (recorded `local` on --apply);
    `local`: the copy <claude>/sinter/machine.json; <tool>-<system> (TOOL_LISTS): that tool's folder; else machines/<list_name>.json.
    `machine`: given, else recorded."""
    if machine_file is not None:
        return Path(machine_file).absolute(), LOCAL  # in full wherever it is shown (review M6)
    name = machine or getattr(record, 'machine', '')
    if name == LOCAL:
        return local_list(claude), LOCAL
    name = list_name(sinter, name)
    return repo_list(sinter, name), name


def repo_list(sinter: Path, name: str) -> Path:
    """The file of repo list `name`: <tool>-<system> in that tool's folder, any other in machines/."""
    tool, _, system = name.partition('-')
    if system and tool in TOOL_LISTS:
        return sinter / TOOL_LISTS[tool] / f'machine-{system}.json'
    return sinter / 'machines' / f'{name}.json'


def list_name(sinter: Path, name: str) -> str:
    """The repo list a name reads: an old one (LIST_RENAMES) -> its kind, unless machines/<name>.json still exists."""
    if name in LIST_RENAMES and not (sinter / 'machines' / f'{name}.json').exists():
        return LIST_RENAMES[name]
    return name


def overlay_source(sinter: Path, name: str) -> tuple[Path, dict] | None:
    """<sinter>/machine.local.json, its data, when its `base` names repo list `name` (an old name counts); else None. One
    that cannot be read, or whose `base` names no list, refuses: its settings and deny lines would go without a word."""
    path = sinter / LOCAL_LIST_DEFAULT
    if name == LOCAL or not path.is_file():
        return None
    try:
        own = read_json(path, 'The local list')
    except Refusal as error:
        raise OwnListRefusal(f'Refused: {error} Correct it there, or move the file away if this machine does not use it. '
                             'Nothing was written.') from None
    if not isinstance(own, dict) or 'base' not in own:  # may be a whole list for --machine-file: own_list_unused says so
        return None
    base = own['base']
    if not isinstance(base, str) or not NAME.fullmatch(base) or not repo_list(sinter, list_name(sinter, base)).is_file():
        raise OwnListRefusal(f'Refused: "base" in {posix(path)} names no machine list: {json.dumps(base)}. This install '
                             f'reads "{name}". Correct it there. Nothing was written.')
    return (path, own) if list_name(sinter, base) == name else None


def own_list_unused(ctx: Context) -> str | None:
    """One line of install when machine.local.json is there with no `base`, so nothing of it is in this install."""
    path = ctx.sinter / LOCAL_LIST_DEFAULT
    if ctx.machine_name == LOCAL or ctx.overlay_path is not None or not path.is_file():
        return None
    own = read_json(path, 'The local list')
    if isinstance(own, dict) and 'base' in own:
        return None
    return (f'Not used here: {posix(path)}, which has no "base". To lay it over this machine\'s list, add '
            f'"base": "{ctx.machine_name}" to it.')


def base_list(sinter: Path, base, label: str) -> tuple[Path, dict]:
    """j493: the repo list a `local` list's `base` names (an old name counts, as overlay_source); else refused."""
    path = sinter / 'machines' / f'{list_name(sinter, str(base))}.json'
    if isinstance(base, str) and NAME.fullmatch(base) and base != LOCAL and path.is_file():
        kind = read_json(path, f'The machine list "{path.stem}"')
        if not isinstance(kind, dict):  # review M2: deep_merge would raise
            raise Refusal(f'The machine list {posix(path)} is not a JSON object. Nothing was written.')
        return path, kind
    kinds = ', '.join(sorted(each.stem for each in (sinter / 'machines').glob('*.json')))
    raise Refusal(f'"base" in {label} names no kind: {json.dumps(base)} (Sinter has {kinds}). Nothing was written.')


def renamed_refusal(ctx: Context, record) -> str | None:
    """j104: an old list name, given or recorded, never quietly moves a machine's projects folder or profile. Refusal
    text when no local list lies over its kind, or the folder (record's --root, else old list's) moves; None: go on."""
    old, recorded = ctx.renamed_from, getattr(record, 'machine', '')
    if not old and recorded in LIST_RENAMES and list_name(ctx.sinter, recorded) == ctx.machine_name != recorded:
        old = recorded
    if not old:
        return None
    own = OLD_LISTS.get(old, {'root': ROOT_DEFAULT})
    path = posix(ctx.sinter / LOCAL_LIST_DEFAULT)
    example = json.dumps({'base': ctx.machine_name, **own}, indent=2)
    lead = f'Machine list "{old}" is now "{ctx.machine_name}", which holds no projects folder or profile'
    then = f'then: sinter.py install --machine {ctx.machine_name}'
    if ctx.overlay_path is None:
        return (f"{lead}: this machine's own (projects folder, profile, extra extensions) now live in {path}. Write "
                f'it as below, {then}. Nothing was written.\n{example}')
    before = getattr(record, 'root', '') or expand(own['root'], ctx.values)
    if ctx.root_from_flag or _same_folder(ctx.values['root'], before):  # review M8: slashes, case on Windows
        return None
    return (f'{lead}, and this install would move the projects folder from {before} to {ctx.values["root"]} (from '
            f'{ctx.root_source}). Keep it: put its "root" in {path} as below, {then}; or pass --root "<folder>" to '
            f'change it. Nothing was written.\n{example}')


def list_holding(ctx: Context, holds) -> tuple[Path, dict, str]:
    """Where a machine-list write goes (file, its own data, label): the local list on top when `holds(its data)`, else
    the list file itself; never the merged view, so a tracked kind list never takes a machine's own bits (j104)."""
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
    """A local list as plan and status name it: its file (+ its base); a repo list with machine.local.json: both."""
    if ctx.overlay_path is not None and ctx.overlay_path != list_path(ctx):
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
         harness: HarnessChoice | None = None, contribute=None) -> Context:
    """`record`: the install record (its `local`, `root`, `contribute`); `machine_file`: install --machine-file; `root`:
    install --root; `harness`: select_harness's choice (None: claude), which the list's `harness` key changes when not
    fixed; `contribute`: install --contribute, over the record's answer."""
    if machine_file is None and not NAME.fullmatch(machine_name or ''):
        raise Refusal(f'"{machine_name}" is not a machine name: letters, digits, "-", "_" and ".".')
    choice = harness or HarnessChoice(CLAUDE, True)
    asked = machine_name or getattr(record, 'machine', '')
    path, machine_name = machine_source(record, sinter, harness_dirs(env, choice.name)[1], machine_file, machine_name)
    renamed_from = asked if machine_file is None and asked != machine_name else ''
    what = 'The machine file' if machine_file is not None else f'The machine list "{machine_name}"'
    if machine_file is None and machine_name == LOCAL and not path.exists():  # review M5: the way back
        flag = '' if choice.name == CLAUDE else f' --harness {choice.name}'
        raise Refusal(f'{what} is missing: {posix(path)}; restore it: install --machine-file PATH{flag} (your own '
                      'list, copied there again on --apply).')
    machine = read_json(path, what)
    if not isinstance(machine, dict):
        raise Refusal(f'{what} is not a JSON object: {posix(path)}.')
    label, kind_path = list_label(path, machine_name, sinter), path
    overlay = overlay_source(sinter, machine_name) if machine_file is None else None
    if machine_name == LOCAL and 'base' in machine:  # j493: laid over its kind as machine.local.json is (deny lines)
        overlay, (kind_path, machine) = (path, machine), base_list(sinter, machine['base'], label)
    machine, changed = map_old_tokens(machine)
    mapped = [posix(kind_path)] if changed else []
    kind_packs = machine.get('third_party', [])
    own, own_label = {}, label  # the local list laid on top (token-mapped), and its label
    from sinterlib import list_overlay  # here: list_overlay imports config (a cycle at the top)
    if overlay is not None:
        (own, changed), own_label = map_old_tokens(overlay[1]), posix(overlay[0])
        mapped += [own_label] if changed else []
        if 'profile' in own:
            check_profile(own['profile'], own_label)
        machine = list_overlay.apply_list_suffixes(machine, own, own_label)
    else:
        list_overlay.refuse_list_suffixes(machine, label)
    root_label = own_label if 'root' in own else label
    selected = choice.name
    if 'harness' in machine:
        listed = machine['harness']
        if listed not in HARNESSES:
            raise Refusal(f'"harness" in {label} must be "claude", "antigravity", "codex" or "pi".')
        if listed in (CODEX, PI) and choice.name != listed:  # M7: a list alone never sends an install to Codex or Pi
            raise Refusal(f'The machine list {label} says "harness": "{listed}": pass --harness {listed}. Nothing was '
                          'written.')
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
        raise Refusal(f'"{CANARY_KEY}" in {own_label if CANARY_KEY in own else label} must be true or false.')
    if DEFENDER_OFFER_KEY in machine and not isinstance(machine[DEFENDER_OFFER_KEY], bool):
        raise Refusal(f'"{DEFENDER_OFFER_KEY}" in {own_label if DEFENDER_OFFER_KEY in own else label} must be true or '
                      'false.')
    if machine.get(INSTALL_KEY) == INSTALL_FILES:  # j131 review: a setting there would be dropped without a word
        for key in ('settings', SETTINGS_REMOVE):
            if machine.get(key):
                named = own_label if key in own else label
                raise Refusal(f'"{key}" in {named} does nothing in a files-only install ("{INSTALL_KEY}": '
                              f'"{INSTALL_FILES}"); remove it.')
    if 'profile' in machine:  # checked whether or not a rule renders it (review I1)
        check_profile(machine['profile'], label)
    machine, profile_added = with_profile_rule(machine)
    named = own_label if contributing.CONTRIBUTE_RULE in [*own.get('rules', []), *own.get('rules_add', [])] else label
    answer = contributing.answer(contribute, record)
    machine = contributing.with_rule(machine, answer, named)
    shared = read_json(sinter / 'settings' / 'shared.json', 'The shared settings')
    machine, packs_added = list_overlay.with_plugin_packs(machine, kind_packs, own, shared)
    retire = shared.pop(RETIRE_KEY, {})
    listed = retire.get('settings', []) if isinstance(retire, dict) else []
    if not isinstance(listed, list) or not all(isinstance(each, str) for each in listed):
        raise Refusal(f'"{RETIRE_KEY}" "settings" in settings/shared.json must be a list of dotted key strings.')
    values = {'claude': posix(claude), 'home': posix(home_dir(env)), 'python': machine.get('python', 'python'),
              'sinter': posix(sinter), **rule_values(machine, claude, env)}
    if selected != CLAUDE:  # {claude} is the write root there; the board commands run the Claude tree's sessions.py
        values['claude_config'] = posix(config_dir(env))
    kind = 'claude'
    if selected in (CODEX, PI):
        from sinterlib import roots  # here: roots imports config
        root_folder, kind = roots.install_root(env)
        values['claude_config'] = posix(root_folder)
    values['root'], root_source = _root(machine, values, record, root, root_label)
    pi_agent, pi_agent_problem = None, ''
    if selected in (CLAUDE, PI):
        from sinterlib import pi_session  # here: pi_session imports config (a cycle at the top)
        pi_agent, pi_agent_problem = pi_session.agent_dir(env)
    return Context(sinter, claude, machine_name, machine, shared,
                   {'hooks': list(retire.get('hooks', [])), 'files': list(retire.get('files', [])),
                    'settings': list(retire.get('settings', []))}, values, sandbox,
                   path, root_source, root is not None, selected, data, profile_added, renamed_from,
                   overlay[0] if overlay is not None else None, ', '.join(mapped), pi_agent, pi_agent_problem,
                   answer, contribute is not None, level_settings=_level_settings(sinter, machine, selected), kind=kind,
                   packs_added=packs_added)


def _level_settings(sinter: Path, machine: dict, harness: str) -> dict | None:
    tier = machine.get('profile', {}).get('tier')  # load checked the profile
    own = levels.settings_file(tier) if traits(harness).owns_settings and \
        machine.get(INSTALL_KEY) != INSTALL_FILES else None
    return read_json(sinter / own, f'The settings file of level "{tier}"') if own else None


def with_level(ctx: Context, tier: str) -> Context:
    """The context as it is once the machine's list names `tier`; the list itself is not written."""
    machine = {**ctx.machine, 'profile': {**ctx.machine.get('profile', {}), 'tier': tier}}
    return replace(ctx, machine=machine, planned_level=tier,
                   level_settings=_level_settings(ctx.sinter, machine, ctx.harness))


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
    """Shared, the level's over it, the machine's over both, then its `settings_remove`: a local list's way to drop a
    shared setting (a key naming nothing is passed over: shared.json may drop it first). The cache folder's come
    before the removal, so it drops those too. A files-only install: none."""
    if files_only(ctx):
        return {}
    base = deep_merge(ctx.shared, ctx.level_settings or {})
    merged = deep_merge(expand(base, ctx.values), expand(ctx.machine.get('settings', {}), ctx.values))
    merged = cache_place.with_cache(ctx, merged)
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
    found += [f'rule {name}' for name in on_demand.named(ctx)
              if f'rule {name}' not in found and SESSIONS_SCRIPT in on_demand.text(ctx, name)]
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
        own = posix(file.relative_to(sinter.resolve()))
        if own.lower().startswith(NEVER_INSTALLED):
            raise Refusal(f'skills/{name}/includes.json: {source} is under {NEVER_INSTALLED}, which no install reads.')
        out[f'skills/{name}/{Path(inner).as_posix()}'] = Want(file.read_bytes(), own)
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
    if ctx.harness == CODEX:
        from sinterlib import codex  # here: codex imports config
        return codex.desired(ctx)
    if ctx.harness == PI:
        from sinterlib import pi_harness  # here: pi_harness imports config
        return pi_harness.desired(ctx)
    out = pi_session.with_prefix_copy(ctx, antigravity.with_claude_prefix_copy(ctx, skills_wanted(ctx)))
    # Before the hooks: sinter-notice.py runs this copy, never <sinter>'s (sandboxed Bash may write <sinter>; hooks run
    # outside the sandbox). A files-only install has neither.
    # j506: copy the new dependencies before apply.py and config.py. Rollback reverses this order, so even a
    # stopped update or rollback leaves the old or new notice able to import both modules.
    # The installed notice also resolves OS-backed deny paths. Keep the reader and its imports in
    # the notice's own trusted layout, before any importer, so it never imports from a project checkout.
    if not files_only(ctx) and (ctx.sinter / 'sinterlib/notice.py').is_file():
        for name in ('outside_hook_core.py', 'outside_hook_paths.py', 'outside_hook_privacy.py',
                     'outside_hook_high_water.py'):
            source = f'skills/sessions/skill/{name}'
            script = ctx.sinter / source
            if script.is_file():
                out[f'sinter/notice/{source}'] = Want(script.read_bytes(), source)
    modules = () if files_only(ctx) else (ctx.sinter / 'sinterlib').glob('*.py')
    first = ('adopt.py', 'cache_place.py', 'harness.py', 'levels.py', 'on_demand.py', 'rule_assembly.py')
    for module in sorted(modules, key=lambda path: (path.name not in first, path)):
        out[f'sinter/notice/sinterlib/{module.name}'] = Want(module.read_bytes(), posix(module.relative_to(ctx.sinter)))
    hooks = ctx.sinter / 'hooks'
    for script in sorted(hooks.iterdir()) if hooks.is_dir() and not files_only(ctx) else []:
        if script.is_file() and script.suffix in HOOK_SCRIPT_SUFFIXES:
            out[f'hooks/{script.name}'] = Want(script.read_bytes(), posix(script.relative_to(ctx.sinter)))
    agents = ctx.sinter / 'agents'  # j623: subagent types, every machine
    for definition in sorted(agents.iterdir()) if agents.is_dir() else []:
        if definition.is_file() and definition.suffix == '.md':
            out[f'agents/{definition.name}'] = Want(definition.read_bytes(), posix(definition.relative_to(ctx.sinter)))
    out.update(on_demand.files(ctx))
    out[CLAUDE_MD] = Want(assemble_rules(ctx), 'rules')
    return out

