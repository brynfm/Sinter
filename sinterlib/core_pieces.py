"""Core pieces (j387 R14): skills, mods and the extension the session team, its checks and the board rest on. An
install whose machine list leaves one out warns once and records the set in installed.json `declined_pieces`; never
refuses. Warned again only when the set changes. Names as INSTALL.md lists them."""
from sinterlib import config
from sinterlib.extensions import RETIRED, SINTER_EXTENSION

SKILLS = ('sessions', 'new-project', 'knowledge', 'testing', 'backup')
MODS = ('guard', 'coordinator')
MODS_MARKETPLACE = 'sinter-mods'
EXTENSION = SINTER_EXTENSION


def declined(ctx) -> list | None:
    """Core pieces this install leaves out, in fixed order; None = Antigravity (no such pieces there). A files-only
    install carries no mods or extensions by its kind: only its skills count."""
    if ctx.harness != config.CLAUDE:
        return None
    skills = set(ctx.machine.get('skills', []))
    out = [name for name in SKILLS if name not in skills]
    if config.files_only(ctx):
        return out
    plugins = config.desired_settings(ctx).get('enabledPlugins', {})
    out += [name for name in MODS if not isinstance(plugins, dict)
            or plugins.get(f'{name}@{MODS_MARKETPLACE}') is not True]
    needed = ctx.machine.get('vscode_extensions') or []
    named = {name.casefold() for name in needed if isinstance(name, str)}
    if EXTENSION not in named and not named & set(RETIRED):
        out.append(EXTENSION)
    return out


def warning(now: list, recorded: list) -> list:
    """One line when pieces are left out and the set differs from the recorded one; else none."""
    if not now or set(now) == set(recorded):
        return []
    return [f'Core pieces left out of this install: {", ".join(now)}. The session team, its checks and the board '
            f'rest on them; to add one back, name it in the machine list. Recorded in installed.json '
            f'(declined_pieces); said again only when this set changes.']
