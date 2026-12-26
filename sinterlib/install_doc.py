"""INSTALL.md "What the install writes": rendered from settings/shared.json, settings/levels/, the kind lists
machines/*.json and the hooks/ and agents/ folders, so the doc never holds a hand-copied value. `sinter.py install-doc`
rewrites the block between START and END; `--check` reports drift. Raw lists, never config.load: a machine.local.json
overlay would make the text differ by machine."""
import difflib
import json
import re
from pathlib import Path

from sinterlib import config, core_pieces, levels

START = '<!-- generated: sinter.py install-doc; edit sinterlib/install_doc.py -->'
END = '<!-- end generated -->'
DOC = 'INSTALL.md'
DRIFT_LINES = 14  # diff lines `--check` prints
NESTED = ('env', 'permissions', 'hooks')  # one line per inner key; every other settings key is one line whole
SECTIONS = ('hooks', 'enabledPlugins', 'extraKnownMarketplaces')  # rendered in their own subsections

# Why each settings key is set: keyed by dotted key (NESTED keys one level in). A key with no entry refuses render.
REASONS = {
    'env.PYTHON_BASIC_REPL': 'a `python` started with no script exits at once, instead of printing an error without '
                             'end when no console is attached',
    'env.SINTER_FABLE_SHARE': "the share of the week's Fable allowance after which Sinter moves work off Fable; put "
                              "your own value in your list's `settings` `env`",
    'env.CLAUDE_CODE_SUBAGENT_EFFORT': 'the effort a subagent runs at when its caller names none',
    'attribution': 'no AI credit line or session link in commits and pull requests',
    'permissions.allow': 'sessions write their handoff notes and record decision notes (knowledge.py decide) without a '
                         'prompt',
    'permissions.additionalDirectories': 'sessions may edit the Claude config folder, where handoff notes and '
                                         "Sinter's state live",
    'permissions.deny': 'protect login files, prompt history (account folders too), Pi sessions, private runs, handoffs '
                        "and high-water records. Windows also denies reads of other tools' logins and chat records and "
                        "of high-water records, and edits to privacy metadata and the guard's path list",
    'modelSettings': 'the conversation size at which a session compacts, per model',
    'outputStyle': 'shorter answers, so fewer output tokens',
    'skillOverrides': 'off: a skill another installed skill duplicates; name-only: a skill used now and then, listed '
                      'by name only so its description stays out of every session',
    'extraKnownMarketplaces': 'the `sinter-mods` marketplace: the mods, from your own clone',
    'enabledPlugins': 'which plugins and mods are on: below',
    'hooks.SessionStart': 'after a compaction or `/clear`, feeds the session its handoff note back; at startup and '
                          'resume, tells it where that note lives; at startup, also one line when this machine '
                          'differs from Sinter',
    'hooks.SessionEnd': 'on `/clear`, records the old conversation, so its handoff note and its session file carry '
                        'over to the next one',
    'hooks.Stop': 'after web research with nothing recorded, the turn end asks for a record (projects with a '
                  'knowledge rule only); records whether the turn left background work running, so the board does '
                  'not read the session as idle',
    'hooks.PreToolUse': 'while you are away with Remote Control, a question goes to the board instead of a dialog',
    'hooks.PreModelSwitch': "refuses a switch to Fable past the week's Fable share",
    'hooks.PermissionRequest': 'in a project switched to autonomous, refuses a step that would wait on a permission '
                               'prompt; elsewhere it does nothing',
    'hooks.WorktreeCreate': 'makes agent worktrees with the path spelled as git spells it (a Windows drive-letter '
                            'case mismatch made Claude Code refuse them)',
    'hooks.WorktreeRemove': 'removes such a worktree only when nothing in it would be lost',
}
# Marketplaces a plugin key names that settings do not declare (extraKnownMarketplaces does the rest).
MARKETPLACES = {'claude-plugins-official': "Anthropic's official marketplace, `anthropics/claude-plugins-official`"}
# Settings the guided setup offers to drop (the setup skill's step 4e puts each in `settings_remove`; a test checks).
DROPPABLE_AT_SETUP = ('attribution', 'modelSettings')
BY_LEVEL = ('env.SINTER_FABLE_SHARE', 'modelSettings')  # their values stand in the Levels table alone
HOOK_PATH = re.compile(r'"\{claude\}/([^"]+)"(.*)')


def _lists(sinter: Path) -> dict:
    """Kind list name -> its JSON, by name."""
    return {path.stem: config.read_json(path, f'The machine list "{path.stem}"')
            for path in sorted((sinter / 'machines').glob('*.json'))}


def _keys(settings: dict) -> list[str]:
    return [f'{key}.{inner}' if key in NESTED and isinstance(value, dict) else key
            for key, value in settings.items() for inner in (value if key in NESTED and isinstance(value, dict) else [None])]


def _value(settings: dict, dotted: str):
    key, _, inner = dotted.partition('.')
    return settings[key][inner] if inner else settings[key]


def _reason(dotted: str) -> str:
    if dotted not in REASONS:
        raise config.Refusal(f'Settings key "{dotted}" has no reason in sinterlib/install_doc.py REASONS: add one, then '
                             'run sinter.py install-doc. Nothing was written.')
    return REASONS[dotted]


def _shown(dotted: str, value) -> str:
    if dotted in BY_LEVEL:
        return 'by level (Levels, below)'
    if dotted == 'skillOverrides':
        return '; '.join(f'{state}: {", ".join(names)}' for state, names in _grouped(value).items())
    return f'`{json.dumps(value, ensure_ascii=False, separators=(", ", ": "))}`'


def _grouped(mapping: dict) -> dict:
    out: dict = {}
    for name, value in mapping.items():
        out.setdefault(value, []).append(name)
    return out


def _where(dotted: str, shared: dict, lists: dict) -> str:
    """Which kind lists set the key: shared.json's reach every list but a files-only one."""
    full = [name for name, data in lists.items() if data.get(config.INSTALL_KEY) != config.INSTALL_FILES]
    named = full if dotted in _keys(shared) else [name for name in full if dotted in _keys(data_settings(lists[name]))]
    if named == full:
        rest = [f'`{name}`' for name in lists if name not in full]
        return f'all but {", ".join(rest)}' if rest else 'all'
    return ', '.join(f'`{name}`' for name in named)


def data_settings(machine: dict) -> dict:
    settings = machine.get('settings', {})
    return settings if isinstance(settings, dict) else {}


def _files(sinter: Path, lists: dict) -> list[str]:
    hooks = sorted(path.name for path in (sinter / 'hooks').iterdir()
                   if path.is_file() and path.suffix in config.HOOK_SCRIPT_SUFFIXES)
    agents = sorted(path.name for path in (sinter / 'agents').iterdir() if path.is_file() and path.suffix == '.md')
    files_only = [f'`{name}`' for name, data in lists.items() if data.get(config.INSTALL_KEY) == config.INSTALL_FILES]
    out = [
        '### Files',
        '',
        'Into the Claude config folder (`~/.claude`, or the folder `CLAUDE_CONFIG_DIR` names). Each file it replaces is '
        'backed up first under `sinter/backup/`.',
        '',
        f'- `{config.CLAUDE_MD}`: the rules the machine list names (`rules/<name>.md`), joined. The part you write '
        f'yourself lives in `sinter/{config.OWN_RULES_FILE}` and is kept. On a contribute yes it also takes '
        '`rules/contribute.md`.',
        '- `sinter/rules/`: the full text of the rules that `CLAUDE.md` holds in short form '
        '(`rules/on-demand/<name>.md`). Claude reads one when it needs it.',
        '- `skills/<name>/`: the Sinter skills the list names (`skills/<name>/skill/`) and the skills in its '
        'third-party packs (`third-party/<pack>/`).',
        f'- `hooks/`: {", ".join(f"`{name}`" for name in hooks)}. They run only from the hook entries below.',
        f'- `agents/`: {", ".join(f"`{name}`" for name in agents)}.',
        '- `sinter/notice/sinterlib/`: a copy of `sinterlib/` that the startup notice runs.',
        '- `sinter/installed.json`: the record of what Sinter wrote, and your contribute answer. `status`, `rollback` '
        'and `uninstall` read it.',
        '- `settings.json`: the keys below, merged into yours. Keys Sinter did not write stay as they are.',
        '',
        f'A files-only list ({", ".join(files_only)}) writes `{config.CLAUDE_MD}`, skills, agents and '
        '`sinter/installed.json`, and nothing else.',
        '',
        '| List | Sinter skills | Third-party packs | Rules | Settings on top of `settings/shared.json` |',
        '|---|---|---|---|---|',
    ]
    for name, data in lists.items():
        if data.get(config.INSTALL_KEY) == config.INSTALL_FILES:
            extra = 'none (files only)'
        else:
            extra = ', '.join(f'`{key}`' for key in _keys(data_settings(data))) or 'none'
        packs = ', '.join(data.get('third_party', [])) or 'none'
        out.append(f'| `{name}` | {len(data.get("skills", []))} | {packs} | {len(data.get("rules", []))} | {extra} |')
    return out


def _settings(shared: dict, lists: dict) -> list[str]:
    out = ['', '### Settings', '',
           '`{claude}` and `{sinter}` are the Claude config and Sinter folders. The rules use `{pi_state_rule}` '
           'for Pi state, `{handoff_rule}` for Pi handoffs, `{high_water_rule}` for OS-backed high-water '
           'records and `{claude_rule}` for the Claude config folder. Install uses `~/...` under the home folder '
           'and `//...` elsewhere.',
           '',
           '| Key | Value | Lists | Why |', '|---|---|---|---|']
    seen: dict = {}
    for source in [shared] + [data_settings(data) for data in lists.values()]:
        for dotted in _keys(source):
            if dotted.split('.')[0] not in SECTIONS:
                seen.setdefault(dotted, _value(source, dotted))
    for dotted, value in seen.items():
        if dotted == 'permissions.deny' and dotted not in _keys(shared):
            shown = {name: _shown(dotted, _value(data_settings(data), dotted)) for name, data in lists.items()
                     if dotted in _keys(data_settings(data))}
            if len(set(shown.values())) > 1:
                for lines, names in _grouped(shown).items():
                    where = ', '.join(f'`{name}`' for name in names)
                    out.append(f'| `{dotted}` | {lines} | {where} | {_reason(dotted)} |')
                continue
        out.append(f'| `{dotted}` | {_shown(dotted, value)} | {_where(dotted, shared, lists)} | {_reason(dotted)} |')
    return out


def _levels(sinter: Path, shared: dict) -> list[str]:
    out = ['', '### Levels', '',
           "The level is the `tier` in your list's `profile`. It decides how large a conversation grows before Claude "
           "Code compacts it, and how much of the week's Fable allowance is used before Sinter moves work off Fable: "
           'with a share of 0, Sinter sends nothing to Fable. A list that names no level gets the values of `full`. A '
           'files-only list gets neither setting.', '',
           '| Level | Compacts at (tokens) | Fable share (percent) | Values from |', '|---|---|---|---|']
    for level in levels.LEVELS:
        name = levels.settings_file(level)
        own = config.read_json(sinter / name, f'The settings file of level "{level}"') if name else {}
        merged = config.deep_merge(shared, own)
        sizes = _grouped({alias: inner['autoCompactWindow'] for alias, inner in merged['modelSettings'].items()})
        window = str(*sizes) if len(sizes) == 1 else '; '.join(f'{size} for {", ".join(names)}'
                                                               for size, names in sizes.items())
        files = ', '.join(f'`{each}`' for each in filter(None, (name, None if set(BY_LEVEL) <= set(_keys(own)) else
                                                               'settings/shared.json')))
        out.append(f'| {levels.number(level)} `{level}` | {window} | {merged["env"]["SINTER_FABLE_SHARE"]} | {files} |')
    return out


def _hooks(shared: dict, lists: dict) -> list[str]:
    out = ['', '### Hooks', '', 'Each runs a script Sinter installed, with the Python the machine list names.', '',
           '| Event | When (matcher): what runs | Lists | Why |', '|---|---|---|---|']
    events: dict = {}
    for source in [shared] + [data_settings(data) for data in lists.values()]:
        for event, groups in (source.get('hooks') or {}).items():
            events.setdefault(event, groups)
    for event, groups in events.items():
        by_runs: dict = {}  # one cell per event: matchers that run the same scripts share a part
        for group in groups:
            runs = []
            for hook in group.get('hooks', []):
                found = HOOK_PATH.search(hook.get('command', ''))
                runs.append(f'`{found.group(1)}{found.group(2)}`' if found else f'`{hook.get("command", "")}`')
            by_runs.setdefault(', '.join(runs), []).append(f'`{group["matcher"]}`' if 'matcher' in group else 'always')
        cell = '; '.join(f'{", ".join(matchers)}: {runs}' for runs, matchers in by_runs.items())
        out.append(f'| {event} | {cell} | {_where(f"hooks.{event}", shared, lists)} | {_reason(f"hooks.{event}")} |')
    return out


def _plugins(shared: dict, lists: dict) -> list[str]:
    declared = shared.get('extraKnownMarketplaces', {})
    plugins: dict = {}
    for name, data in [('', {'settings': shared})] + list(lists.items()):
        for plugin, on in (data_settings(data).get('enabledPlugins') or {}).items():
            plugins.setdefault(plugin, {})[name] = on
    marketplaces = sorted({plugin.split('@', 1)[1] for plugin in plugins})
    out = ['', '### Marketplaces and plugins', '', 'Marketplaces added: these and no others.', '']
    for market in marketplaces:
        if market in declared:
            source = declared[market].get('source', {})
            out.append(f'- `{market}`: a `{source.get("source")}` marketplace at `{source.get("path")}`.')
        elif market in MARKETPLACES:
            out.append(f'- `{market}`: {MARKETPLACES[market]}.')
        else:
            raise config.Refusal(f'Marketplace "{market}" has no line in sinterlib/install_doc.py MARKETPLACES: add '
                                 'one. Nothing was written.')
    out += ['', '| Plugin | Default (`settings/shared.json`) | Lists that change it |', '|---|---|---|']
    for plugin, states in plugins.items():
        default = {True: 'on', False: 'off'}.get(states.get(''), 'not set')
        changes = [f'`{name}` {"on" if on else "off"}' for name, on in states.items() if name and on != states.get('')]
        out.append(f'| `{plugin}` | {default} | {", ".join(changes) or "none"} |')
    extensions = sorted({name for data in lists.values() for name in data.get('vscode_extensions', [])})
    out += ['', f'VS Code extensions: {", ".join(f"`{name}`" for name in extensions)}. Others you have are left alone.']
    return out


def _choices() -> list[str]:
    skills = ', '.join(f'`{name}`' for name in core_pieces.SKILLS)
    mods = ', '.join(f'`{name}`' for name in core_pieces.MODS)
    return ['', '### What you can leave out', '',
            f'Core pieces (skills {skills}; mods {mods}; the extension `{core_pieces.EXTENSION}`): keep them. The '
            'session team, its checks and the board rest on them. An install that leaves one out warns once and '
            'records it.', '',
            f'Guided setup asks about {" and ".join(f"`{key}`" for key in DROPPABLE_AT_SETUP)}. Any other setting '
            'leaves with `settings_remove` in your own list, and any list item with `<key>_remove` (Machine lists, '
            'below).']


def render(sinter_dir: Path) -> str:
    """The block's text, markers excluded: files, settings with their reasons, levels, hooks by event, marketplaces and
    plugins, the core pieces."""
    shared = config.read_json(sinter_dir / 'settings' / 'shared.json', 'The shared settings')
    shared.pop(config.RETIRE_KEY, None)
    lists = _lists(sinter_dir)
    for source in [shared] + [data_settings(data) for data in lists.values()]:  # every key needs a reason
        for dotted in _keys(source):
            _reason(dotted)
    lines = (['Generated from `settings/shared.json`, `settings/levels/`, `machines/*.json`, `hooks/` and `agents/`.',
              ''] + _files(sinter_dir, lists) + _settings(shared, lists) + _levels(sinter_dir, shared)
             + _hooks(shared, lists)
             + _plugins(shared, lists) + _choices())
    return '\n'.join(lines) + '\n'


def current_block(text: str) -> str:
    """The text between the markers; refuses unless each marker is there once, START first and on its own line."""
    if (text.count(START) != 1 or text.count(END) != 1 or text.count(START + '\n') != 1
            or text.index(START) > text.index(END)):
        raise config.Refusal(f'{DOC} must hold each generated-block marker once, start before end, start on a line '
                             f'of its own: "{START}" and "{END}". Nothing was written.')
    return text.split(START + '\n', 1)[1].split(END, 1)[0]


def _drift(old: str, new: str) -> str:
    """First changed lines as a diff: order changes and repeated lines show too."""
    lines = difflib.unified_diff(old.splitlines(), new.splitlines(), 'INSTALL.md', 'rendered', n=0, lineterm='')
    return '\n'.join(list(lines)[:DRIFT_LINES])


def run(sinter_dir: Path, check: bool) -> tuple[int, str]:
    """install-doc: rewrite the block (whole new text, markers checked, then one write), or with `check` report drift."""
    path = sinter_dir / DOC
    text = path.read_bytes().decode('utf-8').replace('\r\n', '\n')  # the repo keeps LF (.gitattributes eol=lf)
    old = current_block(text)
    new = render(sinter_dir)
    if old == new:
        return 0, f'{DOC}: the generated block is current.'
    if check:
        return 1, f'{DOC}: the generated block is out of date; run sinter.py install-doc.\n{_drift(old, new)}'
    before, rest = text.split(START + '\n', 1)
    after = rest.split(END, 1)[1]
    updated = f'{before}{START}\n{new}{END}{after}'
    if updated.count(START) != 1 or updated.count(END) != 1:
        raise config.Refusal(f'{DOC}: the rewrite would break its markers. Nothing was written.')
    path.write_bytes(updated.encode('utf-8'))
    return 0, f'{DOC}: the generated block was rewritten.'
