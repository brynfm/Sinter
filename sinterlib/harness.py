"""Harnesses Sinter installs into (claude, antigravity, codex): traits table, data folders, which one a command
picks. config re-exports every name. config is imported inside functions: it imports this module at its top."""
from dataclasses import dataclass
from pathlib import Path

from sinterlib.old_install import recorded

CLAUDE, ANTIGRAVITY, CODEX = 'claude', 'antigravity', 'codex'  # harness: what Sinter installs into (j56)
HARNESSES = (CLAUDE, ANTIGRAVITY, CODEX)  # parser choices and list validation only; loops walk SWEPT_HARNESSES
CODEX_PREFIXES = ('.codex/sinter/', '.agents/skills/')  # codex ids under home: only these folders (plus codex's ids)
SHARED_SKILL_RECORD = '.agents/sinter/installed.json'  # one more codex id: the shared skill record


@dataclass(frozen=True)
class HarnessTraits:
    """What a harness's install does; branch on these, not on its name."""
    swept: bool  # update, migrate, migrate --verify, doctor and select_harness walk it without --harness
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
                                     '.agents', '.agents/skills', '.agents/sinter'),
                         commands=('install', 'uninstall', 'profile')),
}


def traits(harness: str) -> HarnessTraits:
    return HARNESS_TRAITS[harness]


SWEPT_HARNESSES = tuple(harness for harness in HARNESSES if traits(harness).swept)  # the only list a loop walks
CODEX_RECORDED_NOTE = 'A Codex install is recorded here too ({path}): pass --harness codex for it.'
NOT_FOR_CODEX = '{what} is not built for Codex yet. Nothing was written.'
CLAUDE_ONLY = '{what} is for Claude Code only; this install is for Antigravity. Nothing was written.'
ONLY_ANTIGRAVITY = ('Only an Antigravity install is recorded here, so this plans for Antigravity. For Claude Code, '
                    'pass --harness claude; to update Antigravity, --harness antigravity.')
ONLY_ANTIGRAVITY_APPLY = ('Only an Antigravity install is recorded here, so an install with no --harness would go to '
                          'Antigravity. For Claude Code, pass --harness claude; to update Antigravity, --harness '
                          'antigravity. Nothing was written.')


@dataclass(frozen=True)
class HarnessChoice:
    name: str
    fixed: bool  # --harness or a record chose it: a list naming another harness refuses
    note: str | None = None  # a line for the user: both records here


def harness_dirs(env, harness: str) -> tuple[Path, Path]:
    """(write root, data parent): the planner writes under the first; the second holds sinter/ (record, local list,
    backups), so record_path, load_record and local_list take it unchanged."""
    from sinterlib import config  # here: config imports this module at its top
    if harness == ANTIGRAVITY:
        gemini = config.home_dir(env) / '.gemini'
        return gemini / 'config' / 'plugins' / 'sinter', gemini
    if harness == CODEX:  # write root home, fenced to CODEX_PREFIXES; record etc. under ~/.codex/sinter
        return config.home_dir(env), config.home_dir(env) / '.codex'
    return config.config_dir(env), config.config_dir(env)


def select_harness(flag: str | None, env) -> HarnessChoice:
    """--harness, else the one swept install recorded here (both: claude, with a line naming the other), else claude,
    which a list's `harness` key may still change (load). Never codex without the flag (P9): its record adds a note."""
    if flag:
        return HarnessChoice(flag, True)
    present = recorded([(name, harness_dirs(env, name)[1] / 'sinter' / 'installed.json') for name in SWEPT_HARNESSES])
    codex_record = harness_dirs(env, CODEX)[1] / 'sinter' / 'installed.json'
    codex_note = CODEX_RECORDED_NOTE.format(path=codex_record.as_posix()) if codex_record.is_file() else None
    if len(present) == 1:
        return HarnessChoice(present[0][0], True, codex_note)
    if present:
        other = present[1][1].as_posix()
        note = (f'An Antigravity install is recorded here too ({other}): pass --harness antigravity for it.')
        return HarnessChoice(CLAUDE, True, '\n'.join(filter(None, (note, codex_note))))
    return HarnessChoice(CLAUDE, False, codex_note)


def harness_flag(ctx) -> str:
    """' --harness <name>' under Antigravity or Codex, else '' (Claude's text as before): each command Sinter prints
    there carries it, since a bare command picks Claude where several installs are recorded."""
    return '' if ctx.harness == CLAUDE else f' --harness {ctx.harness}'
