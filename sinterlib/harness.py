"""Harnesses Sinter installs into (claude, antigravity, codex, pi): traits table, data folders, which one a command
picks. config re-exports every name. config is imported inside functions: it imports this module at its top."""
from dataclasses import dataclass
from pathlib import Path

CLAUDE, ANTIGRAVITY, CODEX, PI = 'claude', 'antigravity', 'codex', 'pi'  # harness: what Sinter installs into
HARNESSES = (CLAUDE, ANTIGRAVITY, CODEX, PI)  # parser choices and list validation only; loops walk SWEPT_HARNESSES
CODEX_PREFIXES = ('.codex/sinter/', '.agents/skills/', '.agents/sinter/rules/', '.sinter/')  # codex ids under home: only these folders
# (plus codex's ids); under .sinter/ only what codex.inside_prefixes lets through
SHARED_SKILL_RECORD = '.agents/sinter/installed.json'  # one more codex id: the shared skill record
TOOL_NAMES = {CLAUDE: 'Claude Code', ANTIGRAVITY: 'Antigravity', CODEX: 'Codex', PI: 'Pi'}


@dataclass(frozen=True)
class HarnessTraits:
    """What a harness's install does; branch on these, not on its name."""
    swept: bool  # migrate, migrate --verify and doctor walk it
    owns_settings: bool  # install owns keys in settings.json
    settings_backup: bool  # backups hold the settings file
    retires_claude_files: bool  # shared.json retire list applies ({claude}/hooks/... removals)
    plugin_tree: bool  # write root is a plugin folder (Antigravity)
    write_prefixes: tuple[str, ...] | None  # ids allowed under the write root; None = any id inside it
    link_seeds: tuple[str, ...] | None  # folders (home-relative) checked for links; None = refuse_links' own seeds
    commands: tuple[str, ...] | None  # sinter.py commands --harness <it> may run; None = no gate here


HARNESS_TRAITS = {
    CLAUDE: HarnessTraits(swept=True, owns_settings=True, settings_backup=True, retires_claude_files=True,
                          plugin_tree=False, write_prefixes=None, link_seeds=None, commands=None),
    ANTIGRAVITY: HarnessTraits(swept=True, owns_settings=False, settings_backup=True, retires_claude_files=False,
                               plugin_tree=True, write_prefixes=None, link_seeds=None, commands=None),
    CODEX: HarnessTraits(swept=False, owns_settings=False, settings_backup=False, retires_claude_files=False,
                         plugin_tree=False, write_prefixes=CODEX_PREFIXES,
                         link_seeds=('.codex', '.codex/sinter', '.codex/sinter/backup', '.codex/sinter/guard',
                                     '.agents', '.agents/skills', '.agents/sinter',
                                     '.agents/sinter/rules',
                                     '.sinter', '.sinter/sinter', '.sinter/skills'),
                         commands=('install', 'status', 'uninstall', 'profile')),
    # Pi: its agent folder, fenced by pi_harness (inside, refuse_links): no prefix or seed here. Never the main tool:
    # its session extension runs Claude Code's sessions.py.
    PI: HarnessTraits(swept=False, owns_settings=False, settings_backup=False, retires_claude_files=False,
                      plugin_tree=False, write_prefixes=None, link_seeds=None, commands=('install', 'uninstall')),
}


def traits(harness: str) -> HarnessTraits:
    return HARNESS_TRAITS[harness]


SWEPT_HARNESSES = tuple(harness for harness in HARNESSES if traits(harness).swept)  # the only list a loop walks
MAIN_COMMANDS = ('install', 'status', 'uninstall')  # bare, these mean the main tool (update: every tool, it first)
RECORDED_NOTE = '{kind} install is recorded here too ({path}): pass --harness {tool} for it.'
ACCOUNT_NOTE = '{kind} install is recorded here too ({path}): set CLAUDE_CONFIG_DIR to {folder} for it.'
KINDS = {CLAUDE: 'A Claude Code', ANTIGRAVITY: 'An Antigravity', CODEX: 'A Codex', PI: 'A Pi'}
NOT_FOR_CODEX = ('{what} does not work for Codex yet; install, status, update, profile and uninstall do. Nothing was '
                 'written.')
NOT_FOR_PI = '{what} does not work for Pi yet; install, update and uninstall do. Nothing was written.'
NOT_BUILT = {CODEX: NOT_FOR_CODEX, PI: NOT_FOR_PI}  # tools whose traits gate commands: the refusal each prints
NOT_FOR_ANTIGRAVITY = '{what} does not work for Antigravity yet. Nothing was written.'
UNINSTALL_ANTIGRAVITY = ('uninstall does not work for Antigravity yet. To remove Sinter there, delete '
                         '~/.gemini/config/plugins/sinter and ~/.gemini/sinter, and ~/.sinter too when Sinter is '
                         'installed for no other tool here. Nothing was written.')


@dataclass(frozen=True)
class HarnessChoice:
    name: str
    fixed: bool  # --harness or a record chose it: a list naming another harness refuses
    note: str | None = None  # lines for the user: the other tools' records here


def harness_dirs(env, harness: str) -> tuple[Path, Path]:
    """(write root, data parent): the planner writes under the first; the second holds sinter/ (record, local list,
    backups), so record_path, load_record and local_list take it unchanged."""
    from sinterlib import config  # here: config imports this module at its top
    if harness == ANTIGRAVITY:
        gemini = config.home_dir(env) / '.gemini'
        return gemini / 'config' / 'plugins' / 'sinter', gemini
    if harness == CODEX:  # write root home, fenced to CODEX_PREFIXES; record etc. under ~/.codex/sinter
        return config.home_dir(env), config.home_dir(env) / '.codex'
    if harness == PI:  # write root and record parent: Pi's agent folder (pi_harness.inside)
        from sinterlib import pi_harness  # here: pi_harness imports config
        agent = pi_harness.agent_root(env)
        return agent, agent
    return config.config_dir(env), config.config_dir(env)


def select_harness(flag: str | None, env, command: str = 'install', asked: str | None = None) -> HarnessChoice:
    """--harness, else install's --main (`asked`; not installed here -> Refusal), else the main tool for MAIN_COMMANDS
    and the first tool recorded for any other command, else claude, which a list's `harness` key may still change
    (load)."""
    from sinterlib import main_tool  # here: it imports config, which imports this module at its top
    if flag:
        return HarnessChoice(flag, True)
    installs = main_tool.installs(env)
    account = main_tool.account_folder(env)  # Claude Code's, unnamed: a main command says so (refuse_unclear)
    if account is not None and command not in MAIN_COMMANDS:
        installs = [(tool, path) for tool, path in installs if tool != CLAUDE]
    here = [tool for tool, _ in installs]
    beside = _pi_note(env)
    if asked is not None:
        main_tool.refuse_absent(asked, here)
        chosen = asked
    else:
        chosen = main_tool.bare(env) if command in MAIN_COMMANDS else next(iter(here), None)
    if chosen is None:
        return HarnessChoice(CLAUDE, False, beside)
    notes = [ACCOUNT_NOTE.format(kind=KINDS[tool], path=path.as_posix(), folder=account.as_posix())
             if tool == CLAUDE and account is not None else
             RECORDED_NOTE.format(kind=KINDS[tool], path=path.as_posix(), tool=tool)
             for tool, path in installs if tool != chosen] + ([beside] if beside else [])
    return HarnessChoice(chosen, account is None or chosen != CLAUDE, '\n'.join(notes) or None)


def _pi_note(env) -> str | None:
    """Pi's record here, as the other tools': a bare command never means Pi. Its folder unknown: none."""
    from sinterlib import pi_harness  # here: pi_harness imports config
    record = pi_harness.record_file(env)
    return RECORDED_NOTE.format(kind=KINDS[PI], path=record.as_posix(), tool=PI) \
        if record is not None and record.is_file() else None


def harness_flag(ctx) -> str:
    """' --harness <name>' under Antigravity, Codex or Pi, else '' (Claude's text as before): each command Sinter prints
    there carries it, since a bare command picks Claude where several installs are recorded."""
    return '' if ctx.harness == CLAUDE else f' --harness {ctx.harness}'
