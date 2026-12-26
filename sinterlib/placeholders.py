"""{name} placeholders in machine lists and shared settings: expand, adopt's unexpand, and {pi_state_rule}'s value.
config re-exports expand, unexpand and PATH_PLACEHOLDERS."""
import os
import sys
from pathlib import Path

PATH_PLACEHOLDERS = ('claude', 'home', 'root', 'sinter')  # {sinter}: the Sinter folder, wherever it is (j786)
# {pi_state_rule} (j277 T18, PF15): Pi's state folder in Claude Code's permission-rule form. Expand-only, never in
# PATH_PLACEHOLDERS: a rule form is no path (`~` alone when pi state is the home folder) and adopt must not write it.
PI_STATE_RULE = 'pi_state_rule'
RUN_FOLDER_DENY = 'Read({pi_state_rule}/private/**)'  # machines/*.json line; == sessions_pi_private's (a test pins)


CLAUDE_RULE = 'claude_rule'
HANDOFF_RULE = 'handoff_rule'
HIGH_WATER_RULE = 'high_water_rule'
HIGH_WATER_EDIT = 'Edit({high_water_rule}/**)'
GUARD_PATHS_EDIT = 'Edit({claude_rule}/sinter/guard-paths.json)'  # the guard paths list, out of the file tools' reach
PROPOSALS_EDIT = 'Edit({claude_rule}/sinter/pi-proposals/**)'  # j299 T7b (R23): Pi proposals, written by code only
# `//**/` = anywhere on disk; bare `**/` matches below the session's folder only (review 12-14 F1); the bare pair
# stays until a live check proves `//**/` (review M1). Windows only (R18): sandbox-on machines merge Edit denies into
# the sandbox write deny, which stops sandboxed privacy verbs.
WINDOWS_DENIES = ('Read({high_water_rule}/**)', GUARD_PATHS_EDIT, 'Edit(//**/.claude/privacy.json)',
                  'Edit(//**/.sinter-project)', 'Edit(**/.claude/privacy.json)', 'Edit(**/.sinter-project)', PROPOSALS_EDIT)
RULE_LINES = (RUN_FOLDER_DENY, 'Read({claude_rule}/.credentials.json)', 'Read({claude_rule}/history*)',
              'Read({handoff_rule}/**)', HIGH_WATER_EDIT, GUARD_PATHS_EDIT, WINDOWS_DENIES[0], PROPOSALS_EDIT)


def _profile_dir() -> Path:
    from sinterlib.publish_checks import _skill_module
    return _skill_module('outside_hook_high_water').PROFILE_DIR()


def _passwd_home() -> Path:
    from sinterlib.publish_checks import _skill_module
    return _skill_module('outside_hook_high_water').PASSWD_HOME()


PROFILE_DIR = _profile_dir
PASSWD_HOME = _passwd_home


def state_base() -> Path:
    """The user's state folder by the OS lookup, never by an environment variable. OSError: no profile entry."""
    return PROFILE_DIR() / 'AppData' / 'Local' if sys.platform == 'win32' else PASSWD_HOME() / '.local' / 'state'


def high_water_rule_value(env) -> str:
    """Use the reader's OS lookup. The install home only controls how the resulting absolute path is spelled."""
    from sinterlib import config
    try:
        base = state_base()
    except OSError as error:  # kept a refusal (final review M3 ruling): a deny list without high-water is weaker
        raise config.Refusal(f'Cannot locate the OS profile for high-water protection ({error}): this user has no '
                             'OS profile entry (on Linux, no passwd line, as in a container run with --user N). Add '
                             'one, or install as a user that has one.') from error
    if not base.is_absolute():
        raise config.Refusal('High-water protection requires an absolute OS profile path.')
    return rule_form(base / 'sinter' / 'high-water', config.home_dir(env))


def rule_values(machine: dict, claude: Path, env) -> dict:
    """Only resolve the extra rule roots requested by this machine's deny list."""
    from sinterlib import config
    settings = machine.get('settings')
    permissions = settings.get('permissions') if isinstance(settings, dict) else None
    deny = permissions.get('deny') if isinstance(permissions, dict) else None
    lines = [line for line in deny if isinstance(line, str)] if isinstance(deny, list) else []
    values = {PI_STATE_RULE: pi_state_rule_value(env)}
    if any('{claude_rule}' in line for line in lines):
        values[CLAUDE_RULE] = rule_form(claude, config.home_dir(env))
    if any('{handoff_rule}' in line for line in lines):
        values[HANDOFF_RULE] = rule_form(claude / 'sinter' / 'pi-handoffs', config.home_dir(env))
    if any('{high_water_rule}' in line for line in lines):
        values[HIGH_WATER_RULE] = high_water_rule_value(env)
    return values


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


def unexpand(value, values: dict, keep=frozenset()):
    """expand's inverse for adopt, path placeholders only, longest text first ({claude} before {home}). Map rule forms
    back only for whole managed lines. A rule root may be '~' and is never a path substitution. A string in `keep`
    (the target list's own lines) stays as spelled: `Read(~/.claude/...)` never turns into a {claude_rule} form."""
    if isinstance(value, str):
        if value in keep:
            return value
        for line in RULE_LINES:
            if value == expand(line, values):
                return line
        for name in sorted(PATH_PLACEHOLDERS, key=lambda key: -len(values.get(key, ''))):
            if values.get(name):
                value = value.replace(values[name], '{' + name + '}')
        return value
    if isinstance(value, list):
        return [unexpand(item, values, keep) for item in value]
    if isinstance(value, dict):
        return {key: unexpand(item, values, keep) for key, item in value.items()}
    return value


def rule_form(state: Path, home: Path) -> str:
    """Claude Code's rule form of `state`: `~/<rel>` under `home`, else `//<posix>` (win32: drive lower-case, colon
    dropped; UNC `//host/share`). Same text as sessions_pi_private.pi_state_rule (pinned by a test)."""
    path, home_path = os.path.abspath(state), os.path.abspath(home)
    folded_home = os.path.normcase(home_path)
    try:
        inside = os.path.commonpath([os.path.normcase(path), folded_home]) == folded_home
    except ValueError:  # another drive
        inside = False
    if inside:
        relative = os.path.relpath(path, home_path).replace('\\', '/')
        return '~' if relative == '.' else '~/' + relative
    if sys.platform != 'win32':
        return '/' + path
    drive, rest = os.path.splitdrive(path)
    rest = rest.replace('\\', '/')
    if len(drive) == 2 and drive[1] == ':':
        return '//' + drive[0].lower() + rest
    return '//' + (drive.replace('\\', '/') + rest).lstrip('/')


def pi_state_rule_value(env) -> str:
    """{pi_state_rule} for this install's env: migrate_plan.pi_state in rule form against the install's home."""
    from sinterlib import config, migrate_plan  # here: both import this module (config re-exports it)
    return rule_form(migrate_plan.pi_state(env), config.home_dir(env))
